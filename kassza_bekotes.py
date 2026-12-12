"""KASSZA — AZ EGYENLEG-ŐR A BRIDGE-BEN (Opus-prompt 10, Fázis 0, 2026-11-30).

A Bridge tudja, mennyi pénz van hol, milyen ütemben fogy — és szól, mielőtt elfogy. Az ok: a SiliconFlow 11-20-án és
11-25-én is 402-re futott, mert senki nem figyelte az egyenleget. A számolás a `kassza.py`-é, a szolgáltatók a
`kassza_adapter.py`-é; ez a modul a tárolás, a kör, a riasztás, az eszközök, a kabin és az önvizsgálat.

HOL ÉL (a Kommandant döntése, 11-30): a Bridge-ben, modulként, a `pgtar`-on — kiemelhetően. A Bridge többi része csak
a három eszközön (`kassza_status`, `kassza_forecast`, `kassza_set_balance`), a kabin-állapoton és az önvizsgálat
próbáján át olvassa; befelé csak két jel jön: a költés (`koltes`) és a fizetési hiba (`fizetesi_hiba` /
`fizetes_rendben`). A külön szolgáltatás (Railway vagy Hostman, saját Postgres) a Kommandant döntése lesz.

TÁROLÁS (Postgres a `pgtar`-on; DSN nélkül és teszt alatt memória, és ezt a kabin kimondja)
* `kassza_meres` tábla: minden mérés (api / kezi / becsles), `osszeg` NULL = ismeretlen, soha nem 0.
* `bridge_kv`: a `RiasztasNaplo` (`kassza_naplo`), az óránkénti költés-könyv (`kassza_koltes`), a 402-ek
  (`kassza_402`), a szorzó (`kassza_szorzo`), a szonda-eredmények (`kassza_szonda`), a domain-lejáratok
  (`kassza_lejarat`), az Admin API napi költése (`kassza_api_koltes`), a napi kör napja (`kassza_kor`) és a
  feltöltés-napló (`kassza_feltoltes`, Faber #28: mikor, mennyi, hány napot bírt — a 4b. szakasz).

A KÖR (`cron_lepes`, naponta egyszer `KASSZA_KOR_ORA` (alap 9, Budapest) után, a csendes órákon kívül): minden
szolgáltató megmérve → ahol nincs egyenleg-API, a kézi egyenleg mínusz a mért költés (× szorzó) → `kassza.riasztasok`
→ az új riasztások a Kommandant meglévő csatornáján (`csatorna_bekotes.ertesit`). A 402 a kaputól jön
(`llm_kapu.SfMegszakito` 402-es ága és az Anthropic „credit balance” hibája): AZONNAL, a napi kört nem várja meg, és a
csendes órákban is megy (sürgős); ugyanaz a 402 naponta legfeljebb egyszer (`kassza.riasztasok`).

A KÖLTÉS-MÉRCE (a Kommandant, 11-30): „HAVI 10 körüli dollárral nincs baj.” A riasztás a KIFOGYÁSRÓL szól (7 és 3
nap, 402, a Railway kemény limitje), nem az apró költésről.

A MÉRT KÖLTÉS a Bridge saját könyve (`llm_kapu._konyvel` és a SiliconFlow-ág `_sf_szamlara`-ja). Ha a fiók közös (a
tudásbázis szerint a SiliconFlow-fiókot az Echolot is használja), a saját könyv kevesebbet lát: a SZORZÓ ezt pótolja.
Önkalibráló: a 402-kor a kézi egyenleg óta elfogyott a teljes kézi összeg, két egymás utáni kézi egyenleg között pedig a
különbség — a szorzó = valódi ÷ mért (0,5–20 közé szorítva). Kézi felülírás: `KASSZA_SZORZO_<SZOLGÁLTATÓ>`.

KAPCSOLÓK: `KASSZA=0` leállítja; `KASSZA_AZONNALI=0` csak a 402-riasztást (a tesztsor így fut); `KASSZA_DOMAINEK`
(vesszővel; alap: echolotnews.com); `KASSZA_KOR_ORA`. Kulcsok (csak környezeti változóból, soha naplóba):
`SILICONFLOW_API_KEY`, `VENICE_API_KEY`, `ANTHROPIC_ADMIN_KEY`, `RAILWAY_API_TOKEN` (+ `RAILWAY_WORKSPACE_ID`),
`HOSTMAN_API_TOKEN`. Az aktív LLM-szolgáltató: `LLM_SZOLGALTATO` (siliconflow | venice; alap siliconflow).

ADATVÉDELEM: a Kommandant pénze saját adat — az eszközök csak Claude-körben élnek (mint a `sajat_adat`), és az
eredményük után a kör védett.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import kassza
import kassza_adapter as ad
import pgtar
from kassza import Meres, RiasztasNaplo

logger = logging.getLogger("kassza_bekotes")

NAP = kassza.NAP
ABLAK_NAP = 30                        # az állapot ennyi nap méréseiből készül
KONYV_MEGORZES_NAP = 45
KONYV_MENTES_S = 600                  # a memóriabeli költés-könyv legfeljebb ennyi időnként kerül a kv-ba
AKTIV_402_S = 24 * 3600               # ennyi ideig számít élőnek egy 402 (a megszakító és a 6 óránkénti önvizsgálat
                                      # újra jelzi, amíg tart; a helyreállás vagy egy kézi egyenleg lezárja)
SZORZO_MIN, SZORZO_MAX = 0.5, 20.0
KALIBRALAS_MIN_USD = 0.5              # ennél kisebb mért költésből nem kalibrálunk (a zaj nagyobb, mint a jel)
KOR_ORA_ALAP = 9
DOMAINEK_ALAP = "echolotnews.com"

KV_NAPLO, KV_KONYV, KV_402, KV_SZORZO = "kassza_naplo", "kassza_koltes", "kassza_402", "kassza_szorzo"
KV_SZONDA, KV_LEJARAT, KV_API_KOLTES, KV_KOR = "kassza_szonda", "kassza_lejarat", "kassza_api_koltes", "kassza_kor"

#: A figyelt szolgáltatók, állandó sorrendben. `fajta`: egyenleg (elfogyhat) | koltes (utólag fizetett).
SZOLGALTATOK: dict[str, dict] = {
    "SiliconFlow": {"fajta": "egyenleg", "kulcs": "SILICONFLOW_API_KEY", "feltoltes": "https://cloud.siliconflow.com/"},
    "Venice": {"fajta": "egyenleg", "kulcs": "VENICE_API_KEY", "feltoltes": "https://venice.ai/settings/api"},
    "Anthropic": {"fajta": "egyenleg", "kulcs": "ANTHROPIC_ADMIN_KEY",
                  "feltoltes": "https://console.anthropic.com/settings/billing"},
    "Railway": {"fajta": "koltes", "kulcs": "RAILWAY_API_TOKEN", "feltoltes": "https://railway.com/account/billing"},
    "Hostman": {"fajta": "egyenleg", "kulcs": "HOSTMAN_API_TOKEN", "feltoltes": "https://hostman.com/my/billing"},
}
#: a kimondott nevek (ékezet nélkül, kisbetűvel) → a szolgáltató
NEVEK = {"siliconflow": "SiliconFlow", "silicon flow": "SiliconFlow", "sf": "SiliconFlow", "szilikon": "SiliconFlow",
         "venice": "Venice", "anthropic": "Anthropic", "claude": "Anthropic", "railway": "Railway",
         "hostman": "Hostman"}

_ZAR = threading.Lock()
#: a riasztási napló olvasás–írása (a napi kör, a 402 és a kézi egyenleg ugyanazt a sort írja)
_ZAR_NAPLO = threading.Lock()
_DEPS: dict = {"ertesit": None}


def _env(nev: str) -> str:
    return (os.environ.get(nev) or "").strip()


def bekapcsolva() -> bool:
    return _env("KASSZA").lower() not in ("0", "ki", "off", "false")


def azonnali_bekapcsolva() -> bool:
    return bekapcsolva() and _env("KASSZA_AZONNALI").lower() not in ("0", "ki", "off", "false")


def beallit(*, ertesit) -> None:
    """A szerver köti be: a Kommandant meglévő csatornája (`csatorna_bekotes.ertesit`)."""
    _DEPS["ertesit"] = ertesit


def llm_szolgaltato() -> str:
    """Az aktív LLM-szolgáltató neve (a 11-30-i csere kapcsolója: `LLM_SZOLGALTATO=venice`)."""
    import szolgaltato
    return szolgaltato.nev()


def nev(kulcs: str) -> str:
    """A jelzők nevéből (`llm`, `anthropic`, `siliconflow`, …) vagy a kimondott névből a szolgáltató; domainnél a domain."""
    k = _ekezet_nelkul(kulcs).strip()
    if k in ("llm", "rizsraketa"):
        return llm_szolgaltato()
    if k in NEVEK:
        return NEVEK[k]
    for kimondott, n in NEVEK.items():
        if len(kimondott) > 2 and kimondott in k:
            return n
    return k if "." in k else ""


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def kivezetett() -> set[str]:
    """A már nem használt LLM-szolgáltató (11-30: a Venice váltotta a SiliconFlow-t) — a Kassza nem figyeli, és nem riaszt
    rá. A web-Claus 11-30-i ellenőrzése: „a Kassza a kivezetett SiliconFlow miatt riaszt, a Venice-t nem látja”."""
    import szolgaltato
    return {"SiliconFlow"} if szolgaltato.venice() else set()


def figyelt(tar_nevek: set[str] | None = None) -> list[str]:
    """Kiket mutat a Kassza: akinek kulcsa van, aki az aktív LLM-szolgáltató, akinek már van mérése; a Railway és a
    Hostman mindig (a Bridge a Railway-n, a Lexonomics a Hostmanon fut) — kulcs nélkül is látszik, mi hiányzik."""
    if tar_nevek is None:
        try:
            tar_nevek = set(meres_tar().nevek())
        except Exception as e:  # noqa: BLE001
            logger.warning("kassza: a mérések nem olvashatók: %s", e)
            tar_nevek = set()
    ki = []
    for n, sz in SZOLGALTATOK.items():
        if n in kivezetett():
            continue
        if (n in ("Railway", "Hostman") or _env(sz["kulcs"]) or n in tar_nevek or n == llm_szolgaltato()
                or (n == "Anthropic" and _env("ANTHROPIC_API_KEY"))):
            ki.append(n)
    return ki


def domainek() -> list[str]:
    return [d.strip().lower() for d in (os.environ.get("KASSZA_DOMAINEK", DOMAINEK_ALAP) or "").split(",")
            if d.strip()]


def kor_ora() -> int:
    try:
        return min(23, max(0, int(_env("KASSZA_KOR_ORA") or KOR_ORA_ALAP)))
    except ValueError:
        return KOR_ORA_ALAP


def _bp():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Budapest")
    except Exception:  # noqa: BLE001
        return timezone(timedelta(hours=1))


def _bp_ido(t: float | None, forma: str = "%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(t, _bp()).strftime(forma) if t else "—"


def csendes_most(most_bp: datetime | None = None) -> bool:
    """A Kommandant csendes órái (az előkészítéséi, alap 02:00–06:00) — egy helyen, az `elokeszites`-ben."""
    try:
        import elokeszites
        return elokeszites.csendes_most(most_bp or datetime.now(_bp()), elokeszites.csendes_orak())
    except Exception as e:  # noqa: BLE001 — az alap (02–06) él
        logger.warning("kassza: a csendes órák nem olvashatók (%s) — az alap 02:00–06:00 él", e)
        b = (most_bp or datetime.now(_bp())).astimezone(_bp())
        return 2 <= b.hour < 6


# ══ 1. TÁROLÁS ═════════════════════════════════════════════════════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS kassza_meres (
    id          bigserial PRIMARY KEY,
    szolgaltato text NOT NULL,
    ido         timestamptz NOT NULL,
    osszeg      double precision,
    penznem     text NOT NULL DEFAULT 'USD',
    forras      text NOT NULL DEFAULT '',
    hiba        text NOT NULL DEFAULT '',
    adat        jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS kassza_meres_szolg ON kassza_meres (szolgaltato, ido DESC)"""


class MemMeresTar:
    def __init__(self):
        self._sorok: list[dict] = []

    def rogzit(self, szolgaltato: str, m: Meres, *, penznem: str = "USD", adat: dict | None = None) -> None:
        self._sorok.append({"szolgaltato": szolgaltato, "ido": m.ido, "osszeg": m.osszeg, "penznem": penznem,
                            "forras": m.forras, "hiba": m.hiba, "adat": json.loads(json.dumps(adat or {}))})

    def listaz(self, szolgaltato: str, *, tol: float = 0.0) -> list[dict]:
        return sorted((dict(s) for s in self._sorok if s["szolgaltato"] == szolgaltato and s["ido"] >= tol),
                      key=lambda s: s["ido"])

    def nevek(self) -> list[str]:
        return sorted({s["szolgaltato"] for s in self._sorok})

    def listaz_mind(self, *, tol: float = 0.0) -> dict[str, list[dict]]:
        ki: dict[str, list[dict]] = {}
        for s in sorted((dict(s) for s in self._sorok if s["ido"] >= tol), key=lambda s: s["ido"]):
            ki.setdefault(s["szolgaltato"], []).append(s)
        return ki


class PgMeresTar:
    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def rogzit(self, szolgaltato: str, m: Meres, *, penznem: str = "USD", adat: dict | None = None) -> None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "kassza_meres", SEMA)
            k.execute("INSERT INTO kassza_meres (szolgaltato, ido, osszeg, penznem, forras, hiba, adat) "
                      "VALUES (%s, to_timestamp(%s), %s, %s, %s, %s, %s)",
                      [szolgaltato, m.ido, m.osszeg, penznem, m.forras, m.hiba, pgtar.jsonb(adat or {})])

    def listaz(self, szolgaltato: str, *, tol: float = 0.0) -> list[dict]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "kassza_meres", SEMA)
            sorok = k.execute("SELECT szolgaltato, extract(epoch FROM ido)::float8 AS ido, osszeg, penznem, forras, "
                              "hiba, adat FROM kassza_meres WHERE szolgaltato = %s AND ido >= to_timestamp(%s) "
                              "ORDER BY ido", [szolgaltato, tol]).fetchall()
        return [dict(s) for s in sorok]

    def nevek(self) -> list[str]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "kassza_meres", SEMA)
            return [r["szolgaltato"] for r in k.execute(
                "SELECT DISTINCT szolgaltato FROM kassza_meres ORDER BY szolgaltato").fetchall()]

    def listaz_mind(self, *, tol: float = 0.0) -> dict[str, list[dict]]:
        """Minden szolgáltató mérése egy lekérdezéssel (a kabin 30 mp-enként kéri)."""
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "kassza_meres", SEMA)
            sorok = k.execute("SELECT szolgaltato, extract(epoch FROM ido)::float8 AS ido, osszeg, penznem, forras, "
                              "hiba, adat FROM kassza_meres WHERE ido >= to_timestamp(%s) ORDER BY ido",
                              [tol]).fetchall()
        ki: dict[str, list[dict]] = {}
        for s in sorok:
            ki.setdefault(s["szolgaltato"], []).append(dict(s))
        return ki


_MEM_TAR = MemMeresTar()


def meres_tar():
    return PgMeresTar() if pgtar.van() else _MEM_TAR


def _kv():
    return pgtar.kv()


#: az állapothoz kellő kv-kulcsok — egy olvasással (`_kep`), nem szolgáltatónként külön kapcsolattal
KEP_KULCSOK = (KV_SZONDA, KV_402, KV_SZORZO, KV_API_KOLTES, KV_KONYV, KV_LEJARAT, KV_NAPLO, KV_KOR)


def _kep() -> dict:
    """A kv egy pillanatképe (Postgresben egy lekérdezés). Hibánál üres: az olvasók maguk olvasnak."""
    kv = _kv()
    try:
        if isinstance(kv, pgtar.PgKv):
            with pgtar.kapcsolat(kv.dsn) as k:
                pgtar.sema(k, "bridge_kv", pgtar.KV_SEMA)
                d = {r["kulcs"]: r["ertek"] for r in k.execute(
                    "SELECT kulcs, ertek FROM bridge_kv WHERE kulcs = ANY(%s)", [list(KEP_KULCSOK)]).fetchall()}
            return {kk: d.get(kk) for kk in KEP_KULCSOK}
        return {kk: kv.olvas(kk) for kk in KEP_KULCSOK}
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a kv-pillanatkép nem olvasható: %s", e)
        return {}


def _olvas(kulcs: str, kep: dict | None = None):
    """A kv egy kulcsa: a pillanatképből, ha van benne, különben frissen. Hibánál None."""
    if kep is not None and kulcs in kep:
        return kep[kulcs]
    try:
        return _kv().olvas(kulcs)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a(z) %s nem olvasható: %s", kulcs, e)
        return None


def _meresek(sorok: list[dict]) -> list[Meres]:
    return [Meres(float(s["ido"]), None if s["osszeg"] is None else float(s["osszeg"]), s["forras"], s["hiba"])
            for s in sorok]


# ══ 2. A KÖLTÉS-KÖNYV (óránként, szolgáltatónként; a memóriából legfeljebb 10 percenként a kv-ba) ═════════════════

_KONYV: dict[tuple[str, str], float] = {}
_KONYV_MENTVE = {"ido": time.time()}


def _ora_kulcs(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H")


def _ora_vege(kulcs: str) -> float:
    return datetime.strptime(kulcs, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp() + 3600


def koltes(szolgaltato: str, usd: float, *, most: float | None = None) -> None:
    """A kapu jelzése: egy fizetett hívás ára. Memóriában gyűlik (O(1)); SOHA nem dob."""
    try:
        if not usd or usd <= 0:
            return
        n = nev(szolgaltato)
        if not n:
            return
        k = (_ora_kulcs(most or time.time()), n)
        with _ZAR:
            _KONYV[k] = _KONYV.get(k, 0.0) + float(usd)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a költés nem könyvelhető: %s", e)


def koltes_ment(*, most: float | None = None) -> bool:
    """A memóriabeli könyv a kv-ba (összeadva a meglévőhöz); a 45 napnál régebbi órák kiesnek."""
    most = most or time.time()
    with _ZAR:
        if not _KONYV:
            _KONYV_MENTVE["ido"] = most
            return False
        uj = dict(_KONYV)
        _KONYV.clear()
    try:
        kv = _kv()
        k = kv.olvas(KV_KONYV) or {}
        for (ora, n), usd in uj.items():
            sor = k.setdefault(ora, {})
            sor[n] = round(float(sor.get(n) or 0.0) + usd, 6)
        hatar = _ora_kulcs(most - KONYV_MEGORZES_NAP * NAP)
        kv.ir(KV_KONYV, {o: v for o, v in k.items() if o >= hatar})
        _KONYV_MENTVE["ido"] = most
        return True
    except Exception as e:  # noqa: BLE001 — a következő mentés újra próbálja
        logger.warning("kassza: a költés-könyv nem menthető: %s", e)
        with _ZAR:
            for kulcs, usd in uj.items():
                _KONYV[kulcs] = _KONYV.get(kulcs, 0.0) + usd
        return False


def napi_koltesek(szolgaltato: str, *, tol: float, most: float, kep: dict | None = None
                  ) -> tuple[list[tuple[float, float]], str]:
    """(időpont, USD) a `tol` és a `most` között → és a forrása. Az Admin API napi költése (ha van) megelőzi a saját
    könyvet; a saját könyvhöz a még nem mentett memóriabeli rész is hozzájön."""
    api = (_olvas(KV_API_KOLTES, kep) or {}).get(szolgaltato) or []
    if api:
        return [(float(t), float(u)) for t, u in api if tol < float(t) <= most], "Admin API"
    ki: dict[str, float] = {}
    for ora, sor in (_olvas(KV_KONYV, kep) or {}).items():
        if sor.get(szolgaltato):
            ki[ora] = ki.get(ora, 0.0) + float(sor[szolgaltato])
    with _ZAR:
        for (ora, n), usd in _KONYV.items():
            if n == szolgaltato:
                ki[ora] = ki.get(ora, 0.0) + usd
    # az óra a vége szerint számít (a `most`-ra vágva); a `most` UTÁN kezdődő óra nem tartozik ide
    return [(min(_ora_vege(o), most), u) for o, u in sorted(ki.items())
            if _ora_vege(o) - 3600 < most and tol < min(_ora_vege(o), most)], "a Bridge saját könyve"


# ══ 3. SZORZÓ (a saját könyv a közös fiók költésének csak egy része) ══════════════════════════════════════════════

def szorzo(szolgaltato: str, kep: dict | None = None) -> tuple[float, str]:
    kezi = _env(f"KASSZA_SZORZO_{_ekezet_nelkul(szolgaltato).upper()}")
    if kezi:
        try:
            return min(SZORZO_MAX, max(SZORZO_MIN, float(kezi.replace(",", ".")))), "kézi beállítás"
        except ValueError:
            logger.warning("kassza: a KASSZA_SZORZO_%s nem szám — kalibrált/alap él", szolgaltato.upper())
    d = (_olvas(KV_SZORZO, kep) or {}).get(szolgaltato) or {}
    if d.get("ertek"):
        return float(d["ertek"]), str(d.get("forras") or "kalibrált")
    return 1.0, "alap (nincs kalibrálva)"


def _kalibral(szolgaltato: str, valodi: float, *, tol: float, most: float, miert: str) -> float | None:
    mert = sum(u for _, u in napi_koltesek(szolgaltato, tol=tol, most=most)[0])
    if mert < KALIBRALAS_MIN_USD or valodi <= 0:
        return None
    sz = round(min(SZORZO_MAX, max(SZORZO_MIN, valodi / mert)), 2)
    try:
        kv = _kv()
        d = kv.olvas(KV_SZORZO) or {}
        d[szolgaltato] = {"ertek": sz, "forras": f"kalibrálva ({miert}, {_bp_ido(most)})", "ido": most,
                          "valodi": round(valodi, 4), "mert": round(mert, 4)}
        kv.ir(KV_SZORZO, d)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a szorzó nem menthető: %s", e)
        return None
    logger.info("kassza: %s szorzó %.2f (valódi %.2f / mért %.2f, %s)", szolgaltato, sz, valodi, mert, miert)
    return sz


# ══ 4. ÁLLAPOT ═════════════════════════════════════════════════════════════════════════════════════════════════════

def _utolso_kezi(sorok: list[dict]) -> dict | None:
    return next((s for s in reversed(sorok) if s["forras"] == "kezi" and s["osszeg"] is not None), None)


def _aktiv_402(most: float, kep: dict | None = None) -> dict:
    d = _olvas(KV_402, kep) or {}
    return {n: v for n, v in d.items() if most - float(v.get("utolso") or 0) < AKTIV_402_S and not v.get("helyreallt")}


def allapot(szolgaltato: str, *, most: float, sorok: list[dict] | None = None, kep: dict | None = None
            ) -> tuple[kassza.Allapot, dict]:
    """A szolgáltató állapota + a kiegészítők (mód, mi hiányzik, 402, szorzó, adat)."""
    sorok = meres_tar().listaz(szolgaltato, tol=most - ABLAK_NAP * NAP) if sorok is None else sorok
    penznem = next((s["penznem"] for s in reversed(sorok) if s.get("penznem")), "USD")
    a = kassza.allapot(szolgaltato, _meresek(sorok), most=most, penznem=penznem)
    sz = SZOLGALTATOK.get(szolgaltato, {})
    extra: dict = {"fajta": sz.get("fajta", "egyenleg"), "adat": (sorok[-1]["adat"] if sorok else {}) or {}}
    szonda = (_olvas(KV_SZONDA, kep) or {}).get(szolgaltato) or {}
    kezi = _utolso_kezi(sorok)
    van_api = any(s["forras"] == "api" and s["osszeg"] is not None for s in sorok)
    extra["mod"] = "api" if van_api else "kezi" if kezi else "nincs"
    if not sorok:
        if sz.get("fajta") == "koltes":
            a.megjegyzes = szonda.get("hiba") or "még nincs mérés"
        else:
            ok = szonda.get("hiba") or (f"nincs kulcs ({sz['kulcs']})" if sz and not _env(sz.get("kulcs", ""))
                                        else "még nincs mérés")
            a.megjegyzes = f"{ok} — nincs kézi egyenleg sem"
            extra["kell"] = (f"Add meg a kézi egyenleget (pl. „{_nevelo(szolgaltato)} {szolgaltato}-egyenleg 12 dollár”)"
                             + (f", vagy a kulcsot: {sz['kulcs']}" if sz and not _env(sz.get("kulcs", "")) else ""))
    if extra["mod"] == "kezi":
        extra["kezi"] = {"osszeg": kezi["osszeg"], "ido": kezi["ido"]}
        extra["szorzo"], extra["szorzo_forras"] = szorzo(szolgaltato, kep)
        extra["koltes_forras"] = napi_koltesek(szolgaltato, tol=kezi["ido"], most=most, kep=kep)[1]
    n402 = _aktiv_402(most, kep).get(szolgaltato)
    if n402:
        extra["402"] = n402
    if szonda:
        extra["szonda"] = szonda
    if a.egyenleg is None and sorok and sorok[-1].get("forras") == "becsles":
        extra["kell"] = f"Add meg a {szolgaltato} mostani egyenlegét kézzel (a feltöltés óta nincs kézi szám)"
    return a, extra


def _nevelo(szo: str) -> str:
    return "az" if _ekezet_nelkul(szo)[:1] in "aeiou" else "a"


def _szint(a: kassza.Allapot, extra: dict) -> str:
    """ok | figy | veszely | ismeretlen | nincs | koltes — a kabin színe és a próba ítélete ebből."""
    if extra.get("402"):
        return "veszely"
    if extra.get("fajta") == "koltes" and a.egyenleg is None:
        return "koltes" if extra.get("adat", {}).get("havi_eddig") is not None else "nincs"
    if a.egyenleg is None:
        return "ismeretlen" if a.as_of is None and a.ismeretlen_ota_ora is not None else "nincs"
    if a.napok_hatra is not None and a.napok_hatra <= min(kassza.KUSZOBOK_NAP):
        return "veszely"
    if a.napok_hatra is not None and a.napok_hatra <= max(kassza.KUSZOBOK_NAP):
        return "figy"
    return "ok"


def allapotok(*, most: float | None = None, kep: dict | None = None) -> list[tuple[kassza.Allapot, dict]]:
    """Minden figyelt szolgáltató állapota — két olvasással (a mérések és a kv pillanatképe), nem szolgáltatónként."""
    most = most or time.time()
    kep = _kep() if kep is None else kep
    try:
        mind = meres_tar().listaz_mind(tol=most - ABLAK_NAP * NAP)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a mérések nem olvashatók: %s", e)
        mind = {}
    return [allapot(n, most=most, sorok=mind.get(n, []), kep=kep) for n in figyelt(set(mind))]


def lejaratok(kep: dict | None = None) -> dict:
    return _olvas(KV_LEJARAT, kep) or {}


# ══ 4b. FELTÖLTÉS-NAPLÓ (Faber #28, 12-05) ═════════════════════════════════════════════════════════════════════════
# MIÉRT: a Kommandant megkérdezte, hány napot bírt a Venice; a Kassza csak a mostani egyenleget és a 7 napos fogyást
# ismerte, a memóriakeresés üres lett. HOGYAN: a napló a `bridge_kv` `kassza_feltoltes` kulcsán él (séma nélkül),
# szolgáltatónként időrendben, három forrásból:
# * „kimondott”: a Kommandant mondta (`kassza_set_balance` `feltoltes`, `datum`): az összeg pontos;
# * „api-ugras”: két egymás utáni API-egyenleg között az egyenleg FELFELÉ ugrott (a pénz magától nem nő). Az összeg az
#   ugrás + a közben mért költés (× szorzó), ezért becsült; az időpont a mérésé, amely látta (a napi kör: ±1 nap);
# * „kezi-ugras”: ugyanez két kézi egyenleg között.
# Egy feltöltés egyszer: ha két bejegyzés időszaka (`tol`–`ido`) átfed, az egy feltöltés. A kimondott összeg nyer, a
# mért ugrás `merve`-ként mellé kerül: így a kimondott szám visszaellenőrzött. A 402 lezárja az utolsó feltöltést
# (`elfogyott`). MIT AD: `kassza_forecast` egy hívásból: mikor, mennyi, hány napot bírt (vagy bír még).

KV_FELTOLTES = "kassza_feltoltes"
FELTOLTES_MIN_USD = 0.5               # ennél kisebb ugrás kerekítés vagy visszatérítés, nem feltöltés
FELTOLTES_MEGORZES = 60               # szolgáltatónként ennyi bejegyzés marad
FELTOLTES_EGYEZES_S = NAP             # a kimondott feltöltés az ennyivel korábban kezdődő mért ugrással egy (napi kör)
_ZAR_FELTOLTES = threading.Lock()
_FELTOLTES_HONNAN = {"kimondott": "a Kommandant száma", "api-ugras": "az API-egyenleg ugrásából",
                     "kezi-ugras": "két kézi egyenleg különbségéből"}


def feltoltesek(szolgaltato: str) -> list[dict]:
    """A szolgáltató feltöltés-naplója időrendben (olvasási hibánál üres; a hibát az `_olvas` naplózza)."""
    return sorted((dict(f) for f in (_olvas(KV_FELTOLTES) or {}).get(szolgaltato) or []), key=lambda f: float(f["ido"]))


def _feltoltes_ir(szolgaltato: str, valtoztat) -> list[dict] | None:
    """A napló EGYETLEN írási útja: zár alatt olvas → `valtoztat(lista)` (igazat ad, ha változtatott) → ír →
    visszaolvas. A visszaolvasott lista jön vissza; a „rögzítve” csak erre mondható. Változás nélkül None."""
    with _ZAR_FELTOLTES:
        kv = _kv()
        d = kv.olvas(KV_FELTOLTES) or {}
        lista = [dict(f) for f in d.get(szolgaltato) or []]
        if not valtoztat(lista):
            return None
        d[szolgaltato] = sorted(lista, key=lambda f: float(f["ido"]))[-FELTOLTES_MEGORZES:]
        kv.ir(KV_FELTOLTES, d)
        return (kv.olvas(KV_FELTOLTES) or {}).get(szolgaltato) or []


def _atfed(a: dict, b: dict) -> bool:
    """Két bejegyzés időszaka (`tol`, `ido`] átfed-e: akkor ugyanaz a feltöltés."""
    return float(a["tol"]) < float(b["ido"]) and float(b["tol"]) < float(a["ido"])


def _merve(j: dict) -> dict:
    return {k: j.get(k) for k in ("forras", "osszeg", "ugras", "koltes_kozben", "elotte", "utana", "tol", "ido")}


def _ugrasok(sorok: list[dict], forras: str) -> list[tuple[dict, dict]]:
    """Az azonos forrású (api | kezi) ismert mérések egymás utáni párjai, ahol az egyenleg felfelé ugrott."""
    ismert = [s for s in sorted(sorok, key=lambda s: float(s["ido"]))
              if s["forras"] == forras and s["osszeg"] is not None]
    return [(e, k) for e, k in zip(ismert, ismert[1:]) if float(k["osszeg"]) - float(e["osszeg"]) >= FELTOLTES_MIN_USD]


def feltoltes_eszlel(szolgaltato: str, *, most: float | None = None, sorok: list[dict] | None = None) -> list[dict]:
    """A mérések felfelé ugrásaiból a még naplózatlan feltöltések a naplóba. Idempotens: a már naplózott időszakot
    kihagyja, így az első futás a tárolt mérések egészét visszamenőleg bejárja. Az új (vagy a mért ugrással kiegészített
    kimondott) bejegyzések jönnek vissza."""
    most = most or time.time()
    sorok = meres_tar().listaz(szolgaltato, tol=0.0) if sorok is None else sorok
    naplo = feltoltesek(szolgaltato)
    jeloltek: list[dict] = []
    for forras in ("api", "kezi"):                       # az API előbb: a kézi pár hosszabb időszakot fog át
        for e, k in _ugrasok(sorok, forras):
            j = {"tol": float(e["ido"]), "ido": float(k["ido"])}
            if any(_atfed(f, j) and (f.get("forras") != "kimondott" or f.get("merve")) for f in naplo + jeloltek):
                continue                                 # már a naplóban
            ugras = float(k["osszeg"]) - float(e["osszeg"])
            koltesek, honnan = napi_koltesek(szolgaltato, tol=j["tol"], most=j["ido"])
            sz = szorzo(szolgaltato)[0]
            kozben = round(sum(u for _, u in koltesek) * sz, 4)
            j.update({"osszeg": round(ugras + kozben, 2), "penznem": k.get("penznem") or "USD", "becsult": True,
                      "forras": f"{forras}-ugras", "elotte": float(e["osszeg"]), "utana": float(k["osszeg"]),
                      "ugras": round(ugras, 4), "koltes_kozben": kozben, "koltes_forras": honnan, "szorzo": sz,
                      "rogzitve": most, "kulcs": f"{forras}-ugras:{float(k['ido']):.0f}"})
            jeloltek.append(j)
    if not jeloltek:
        return []
    uj: list[dict] = []

    def valtoztat(lista: list[dict]) -> bool:
        for j in jeloltek:
            masik = next((f for f in lista if _atfed(f, j)), None)
            if masik is None:
                lista.append(j)
                uj.append(j)
            elif masik.get("forras") == "kimondott" and not masik.get("merve"):
                masik["merve"] = _merve(j)
                masik["ido"], masik["tol"] = min(float(masik["ido"]), j["ido"]), min(float(masik["tol"]), j["tol"])
                uj.append(masik)
        return bool(uj)

    _feltoltes_ir(szolgaltato, valtoztat)
    return uj


def feltoltes_rogzit(szolgaltato: str, osszeg: float, *, ido: float, most: float, penznem: str = "USD",
                     utana: float | None = None) -> dict:
    """A Kommandant kimondott feltöltése. Ha egy mért ugrás ugyanazt az időszakot fedi, az a `merve` alá kerül, a
    kimondott összeg marad. Visszaolvasással: ha a bejegyzés nincs a naplóban, dob (a hívó kimondja)."""
    rec = {"ido": float(ido), "tol": float(ido) - FELTOLTES_EGYEZES_S, "osszeg": round(float(osszeg), 2),
           "penznem": penznem, "becsult": False, "forras": "kimondott", "rogzitve": most,
           "kulcs": f"kimondott:{most:.3f}", **({"utana": float(utana)} if utana is not None else {})}

    def valtoztat(lista: list[dict]) -> bool:
        masik = next((f for f in lista if f.get("forras") != "kimondott" and _atfed(f, rec)), None)
        if masik is not None:
            rec["merve"] = _merve(masik)
            rec["ido"], rec["tol"] = min(rec["ido"], float(masik["ido"])), min(rec["tol"], float(masik["tol"]))
            rec.setdefault("elotte", masik.get("elotte"))
            if masik.get("elfogyott"):
                rec["elfogyott"] = masik["elfogyott"]
            lista.remove(masik)
        lista.append(rec)
        return True

    vissza = _feltoltes_ir(szolgaltato, valtoztat) or []
    if not any(f.get("kulcs") == rec["kulcs"] for f in vissza):
        raise RuntimeError("a feltöltés visszaolvasva nincs a naplóban")
    return rec


def _feltoltes_elfogyott(szolgaltato: str, most: float) -> None:
    """A 402 lezárja az utolsó feltöltést: eddig bírta. SOHA nem dob (a 402-riasztást nem állíthatja meg)."""
    def valtoztat(lista: list[dict]) -> bool:
        if not lista:
            return False
        utolso = max(lista, key=lambda f: float(f["ido"]))
        if utolso.get("elfogyott") or float(utolso["ido"]) >= most:
            return False
        utolso["elfogyott"] = most
        return True
    try:
        _feltoltes_ir(szolgaltato, valtoztat)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a feltöltés vége nem jegyezhető fel (%s): %s", szolgaltato, e)


def _feltoltes_horog(szolgaltato: str, most: float) -> None:
    """A napi kör és a kézi egyenleg horga: a mért ugrások a naplóba. SOHA nem dob."""
    try:
        uj = feltoltes_eszlel(szolgaltato, most=most)
        if uj:
            logger.info("kassza: %s — %d feltöltés a naplóba (mért ugrás)", szolgaltato, len(uj))
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a feltöltések nem észlelhetők (%s): %s", szolgaltato, e)


def feltoltes_tartamok(szolgaltato: str, *, most: float, n402: dict | None = None,
                       napok_hatra: float | None = None) -> list[dict]:
    """Minden feltöltéshez a `tartam`: elfogyott (402-ig, ennyi napot bírt) | kovetkezoig (a következő feltöltésig) |
    tart (eddig ennyi nap, és a mostani ütemmel még ennyi)."""
    lista = feltoltesek(szolgaltato)
    ki = []
    for i, f in enumerate(lista):
        kezd, kov = float(f["ido"]), (lista[i + 1] if i + 1 < len(lista) else None)
        vege = f.get("elfogyott")
        if vege is None and kov is None and n402 and float(n402.get("elso") or 0) > kezd:
            vege = n402["elso"]
        if vege is not None and (kov is None or float(vege) <= float(kov["ido"])):
            t = {"allapot": "elfogyott", "napok": (float(vege) - kezd) / NAP, "vege": float(vege)}
        elif kov is not None:
            maradt = kov.get("elotte") if kov.get("elotte") is not None else (kov.get("merve") or {}).get("elotte")
            t = {"allapot": "kovetkezoig", "napok": (float(kov["ido"]) - kezd) / NAP, "vege": float(kov["ido"]),
                 "maradt": maradt}
        else:
            t = {"allapot": "tart", "napok": (most - kezd) / NAP, "hatra": napok_hatra}
        ki.append({**f, "tartam": t})
    return ki


def _feltoltes_sor(f: dict) -> str:
    penznem = f.get("penznem") or "USD"
    osszeg = f.get("osszeg")
    mennyi = "összeg ismeretlen" if osszeg is None else \
        f"{'~' if f.get('becsult') else ''}+{float(osszeg):.2f} {penznem}"
    honnan = _FELTOLTES_HONNAN.get(f.get("forras"), f.get("forras") or "")
    if f.get("becsult") and f.get("ugras") is not None:
        honnan += f": ugrás {float(f['ugras']):.2f} + közben mért költés {float(f.get('koltes_kozben') or 0):.2f}"
    m = f.get("merve") or {}
    if m.get("osszeg") is not None:
        honnan += f"; a mérés ~{float(m['osszeg']):.2f}-et látott"
    t = f["tartam"]
    if t["allapot"] == "elfogyott":
        napi = f", napi ~{float(osszeg) / t['napok']:.2f}" if osszeg and t["napok"] >= 0.1 else ""
        mi = f"{t['napok']:.1f} napot bírt (elfogyott: {_bp_ido(t['vege'])}{napi})"
    elif t["allapot"] == "kovetkezoig":
        mi = f"a következő feltöltésig {t['napok']:.1f} nap" + (
            f" (akkor még {float(t['maradt']):.2f} {penznem} volt rajta)" if t.get("maradt") is not None else "")
    elif t.get("hatra") is not None:
        mi = (f"még tart: eddig {t['napok']:.1f} nap, a mostani ütemmel még ~{t['hatra']:.0f} nap → összesen "
              f"~{t['napok'] + t['hatra']:.0f} nap")
    else:
        mi = f"még tart: eddig {t['napok']:.1f} nap (a hátralévő napok fogyási ütem nélkül nem becsülhetők)"
    jel = "~" if f.get("forras") != "kimondott" else ""
    return f"{jel}{_bp_ido(float(f['ido']), '%Y-%m-%d %H:%M')}, {mennyi} ({honnan}) → {mi}"


def feltoltes_szoveg(szolgaltato: str, *, most: float, n402: dict | None = None, napok_hatra: float | None = None,
                     teljes: bool = True) -> str:
    """A napló szövege a `kassza_forecast`-hoz. `teljes`: az utolsó + a korábbi négy; különben csak az utolsó, és üres
    napló esetén semmi (a mindenkiről szóló áttekintést nem terheli)."""
    lista = feltoltes_tartamok(szolgaltato, most=most, n402=n402, napok_hatra=napok_hatra)
    if not lista:
        return ("  Feltöltés-napló: még üres (a napi kör az API-egyenleg ugrásából magától felveszi; a Kommandant "
                "feltöltése: kassza_set_balance feltoltes)." if teljes else "")
    sorok = [f"  Utolsó feltöltés: {_feltoltes_sor(lista[-1])}."]
    if teljes and len(lista) > 1:
        sorok.append("  Korábban: " + " | ".join(_feltoltes_sor(f) for f in reversed(lista[-5:-1])) + ".")
    return "\n".join(sorok)


# ══ 5. A KÖR ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def _szonda(szolgaltato: str, e: ad.Eredmeny) -> None:
    try:
        kv = _kv()
        d = kv.olvas(KV_SZONDA) or {}
        d[szolgaltato] = {"ido": e.meres.ido, "hiba": e.meres.hiba, "ok": e.meres.osszeg is not None or
                          bool(e.napi_koltes) or bool(e.adat.get("havi_eddig") is not None),
                          **{k: True for k in ("nincs_api", "nincs_kulcs") if e.adat.get(k)}}
        kv.ir(KV_SZONDA, d)
    except Exception as ex:  # noqa: BLE001
        logger.warning("kassza: a szonda nem menthető: %s", ex)


def _merj(http, most: float, csak: tuple[str, ...] | None = None) -> list[ad.Eredmeny]:
    """Minden figyelt szolgáltató egy mérése (szinkron; a hívó szálon futtatja). Egy adapter hibája a többit nem viszi.
    `csak`: csak ezek a szolgáltatók (a helyreállás utáni azonnali mérés, `_ujramer`)."""
    ki = []
    for n in figyelt():
        if csak is not None and n not in csak:
            continue
        try:
            if n == "SiliconFlow":
                e = ad.siliconflow(http, _env("SILICONFLOW_API_KEY"), most=most,
                                   alap_url=_env("SILICONFLOW_BASE_URL") or ad.SF_ALAP_URL)
            elif n == "Venice":
                e = ad.venice(http, _env("VENICE_API_KEY"), most=most)
            elif n == "Anthropic":
                e = ad.anthropic_koltes(http, _env("ANTHROPIC_ADMIN_KEY"), most=most)
            elif n == "Railway":
                e = ad.railway(http, _env("RAILWAY_API_TOKEN"), most=most, munkaterulet=_env("RAILWAY_WORKSPACE_ID"))
            elif n == "Hostman":
                e = ad.hostman(http, _env("HOSTMAN_API_TOKEN"), most=most)
            else:
                continue
        except Exception as ex:  # noqa: BLE001 — az adapter maga sem dob; ez a végső háló
            e = ad.Eredmeny(n, Meres(most, None, forras="api", hiba=f"adapter-hiba: {type(ex).__name__}"))
        ki.append(e)
    return ki


def _tarol(e: ad.Eredmeny, most: float) -> None:
    """Egy mérés a tárba. A sikertelen lekérdezés csak ott lesz „ismeretlen” mérés, ahol az API az élő út (volt már
    API-ból egyenleg); ahol nincs API vagy kulcs, csak a szonda jegyzi fel — a kézi út így nem romlik el."""
    tar = meres_tar()
    _szonda(e.szolgaltato, e)
    if e.napi_koltes:
        try:      # napokra összefésülve (az API 8 napot ad, a kézi egyenleg régebbi is lehet), 45 napig
            kv = _kv()
            d = kv.olvas(KV_API_KOLTES) or {}
            napok = {round(float(t)): float(u) for t, u in (d.get(e.szolgaltato) or [])}
            napok.update({round(float(t)): float(u) for t, u in e.napi_koltes})
            d[e.szolgaltato] = [[t, u] for t, u in sorted(napok.items()) if t >= most - KONYV_MEGORZES_NAP * NAP]
            kv.ir(KV_API_KOLTES, d)
        except Exception as ex:  # noqa: BLE001
            logger.warning("kassza: az Admin API költése nem menthető: %s", ex)
    if e.fajta == "koltes" and e.meres.osszeg is None:
        if e.adat.get("havi_eddig") is not None:            # Railway: utólag fizetett — a költés látszik, egyenleg nincs
            tar.rogzit(e.szolgaltato, Meres(most, None, forras="koltes", hiba=e.meres.hiba), penznem=e.penznem,
                       adat=ad.szotar(e))
        return
    if e.meres.osszeg is not None:
        tar.rogzit(e.szolgaltato, e.meres, penznem=e.penznem, adat=ad.szotar(e))
        return
    elozo = tar.listaz(e.szolgaltato, tol=most - ABLAK_NAP * NAP)
    if any(s["forras"] == "api" and s["osszeg"] is not None for s in elozo) and not _utolso_kezi_utana_api(elozo):
        tar.rogzit(e.szolgaltato, e.meres, penznem=e.penznem, adat=ad.szotar(e))


def _utolso_kezi_utana_api(sorok: list[dict]) -> bool:
    """A kézi egyenleg későbbi-e az utolsó API-mérésnél (akkor a kézi út él, a bukott API nem írja felül)."""
    api = max((s["ido"] for s in sorok if s["forras"] == "api" and s["osszeg"] is not None), default=None)
    kezi = _utolso_kezi(sorok)
    return bool(kezi and api is not None and kezi["ido"] > api)


def _becsul(szolgaltato: str, most: float) -> None:
    """Kézi út: ha ma nem jött API-egyenleg, de van kézi szám → becslés (kézi − szorzó × mért költés azóta)."""
    tar = meres_tar()
    sorok = tar.listaz(szolgaltato, tol=most - ABLAK_NAP * NAP)
    kezi = _utolso_kezi(sorok)
    if not kezi:
        return
    if sorok and sorok[-1]["forras"] == "api" and sorok[-1]["osszeg"] is not None and sorok[-1]["ido"] > kezi["ido"]:
        return                                              # az API él és frissebb: nincs mit becsülni
    penznem = kezi.get("penznem") or "USD"
    n402 = (_kv().olvas(KV_402) or {}).get(szolgaltato) or {}
    if n402.get("helyreallt") and float(n402["helyreallt"]) > kezi["ido"]:
        tar.rogzit(szolgaltato, Meres(most, None, forras="becsles", hiba="a 402 után feltöltés történt, az új "
                                      "egyenleg nincs megadva"), penznem=penznem)
        return
    koltesek, honnan = napi_koltesek(szolgaltato, tol=kezi["ido"], most=most)
    sz, sz_forras = szorzo(szolgaltato)
    nyers = kassza.becsult_egyenleg(Meres(kezi["ido"], kezi["osszeg"], "kezi"),
                                    [(t, u * sz) for t, u in koltesek], most=most)
    tar.rogzit(szolgaltato, Meres(most, round(max(0.0, nyers), 4), forras="becsles"), penznem=penznem,
               adat={"kezi": kezi["osszeg"], "kezi_ido": kezi["ido"], "mert_koltes": round(sum(u for _, u in koltesek), 4),
                     "szorzo": sz, "szorzo_forras": sz_forras, "koltes_forras": honnan,
                     **({"negativ": round(nyers, 4)} if nyers < 0 else {})})


def _lejarat_frissit(http, most: float) -> None:
    kv = _kv()
    d = kv.olvas(KV_LEJARAT) or {}
    for dom in domainek():
        e = ad.rdap(http, dom, most=most)
        sor = d.get(dom) or {}
        if e.lejar is not None:
            sor.update({"lejar": e.lejar, "forras": "rdap", "ido": most, "hiba": ""})
        else:
            sor.update({"hiba": e.meres.hiba, "ido": most})
            sor.setdefault("forras", "")
        d[dom] = sor
    kv.ir(KV_LEJARAT, {k: v for k, v in d.items() if k in domainek() or v.get("forras") == "kezi"})


def limit_riasztas(nev_: str, adat: dict, naplo: RiasztasNaplo, *, most: float) -> kassza.Riasztas | None:
    """Utólag fizetett szolgáltatás (Railway): ha a költés az időszak végére eléri a kemény limitet, a szolgáltatások
    leállnak — ez a „kifogyás”. Időszakonként egyszer; az új időszak újraélesít."""
    limit, eddig = adat.get("kemeny_limit"), adat.get("havi_eddig")
    kezd, vege = adat.get("idoszak_kezdet"), adat.get("idoszak_vege")
    kulcs = f"limit:{nev_}"
    if not limit or eddig is None or not kezd or not vege or vege <= kezd:
        return None
    eltelt = min(1.0, max(0.05, (most - kezd) / (vege - kezd)))
    varhato = eddig / eltelt
    if varhato < limit * 0.9 and not adat.get("limit_felett"):
        return None
    if naplo.kuszob.get(kulcs) == int(vege):
        return None
    naplo.kuszob[kulcs] = int(vege)
    mikor = "MÁR a limit felett" if adat.get("limit_felett") or eddig >= limit else \
        f"az időszak végére (~{_bp_ido(vege, '%m-%d')}) várhatóan {varhato:.0f} $"
    return kassza.Riasztas(nev_, "limit", f"⛔ {nev_}: a költés {mikor}; a kemény limit {limit:.0f} $ — ott a "
                                          f"szolgáltatások leállnak. Eddig {eddig:.2f} $.")


def ertekel(*, most: float | None = None, hibak_402: set[str] = frozenset()) -> list[kassza.Riasztas]:
    """A tárolt mérésekből az új riasztások (mérés nélkül; a napló menve). A napi kör és a kézi egyenleg is ezt hívja."""
    most = most or time.time()
    kv = _kv()
    with _ZAR_NAPLO:
        naplo = RiasztasNaplo.szotarbol(kv.olvas(KV_NAPLO))
        allok = allapotok(most=most, kep={kk: v for kk, v in _kep().items() if kk != KV_NAPLO})
        egyenleges = [a for a, x in allok if x["fajta"] == "egyenleg" or a.egyenleg is not None]
        uj = kassza.riasztasok(egyenleges, naplo, most=most, hibak_402=set(hibak_402))
        for a, x in allok:
            if x["fajta"] == "koltes":
                r = limit_riasztas(a.szolgaltato, x.get("adat") or {}, naplo, most=most)
                if r:
                    uj.append(r)
        for dom, sor in lejaratok().items():
            if sor.get("lejar"):
                r = kassza.lejarat_riasztas(dom, float(sor["lejar"]), naplo, most=most)
                if r:
                    uj.append(r)
        kv.ir(KV_NAPLO, naplo.szotar())
    return uj


def _riasztas_szoveg(r: kassza.Riasztas) -> str:
    sz = SZOLGALTATOK.get(r.szolgaltato, {})
    tovabb = f"\nFeltöltés: {sz['feltoltes']}" if sz.get("feltoltes") and r.fajta in ("kuszob", "402") else ""
    if r.fajta == "402" and r.szolgaltato == llm_szolgaltato():
        tovabb += "\nA Bridge addig az Anthropic-kapun megy tovább; a DELPHOI és a rizsrakéták állnak."
    return f"💰 <b>Kassza</b>\n\n{r.szoveg}{tovabb}"


async def _kuld(riasztasok: list[kassza.Riasztas], *, surgos: bool = False) -> int:
    fv = _DEPS.get("ertesit")
    if fv is None:
        logger.warning("kassza: nincs bekötött értesítő — %d riasztás csak a naplóba: %s", len(riasztasok),
                       "; ".join(r.szoveg for r in riasztasok)[:400])
        return 0
    db = 0
    for r in riasztasok:
        try:
            await fv(_riasztas_szoveg(r), surgos=surgos)
            db += 1
        except Exception as e:  # noqa: BLE001 — egy csatorna-hiba a többit nem viszi
            logger.warning("kassza: a riasztás nem ment ki (%s): %s", r.szolgaltato, e)
    return db


def kor_szinkron(*, most: float | None = None, http=None) -> list[kassza.Riasztas]:
    """A napi kör mérő és értékelő része (szinkron; hálózat a `http`-n). A küldés az aszinkron `kor`-é."""
    import httpx
    most = most or time.time()
    koltes_ment(most=most)
    sajat = http is None
    http = http or httpx.Client(timeout=ad.IDOKORLAT_S)
    try:
        for e in _merj(http, most):
            _tarol(e, most)
        for n in figyelt():
            if SZOLGALTATOK.get(n, {}).get("fajta") == "egyenleg":
                _becsul(n, most)
                _feltoltes_horog(n, most)                  # Faber #28: a mért ugrás feltöltés-napló lesz
        try:
            _lejarat_frissit(http, most)
        except Exception as e:  # noqa: BLE001
            logger.warning("kassza: a domain-lejáratok nem frissíthetők: %s", e)
    finally:
        if sajat:
            http.close()
    _402_lejart_torol(most)
    uj = ertekel(most=most)
    _kv().ir(KV_KOR, {"nap": datetime.fromtimestamp(most, _bp()).date().isoformat(), "ido": most,
                      "riasztasok": len(uj)})
    return uj


async def kor(*, most: float | None = None, http=None) -> dict:
    uj = await asyncio.to_thread(kor_szinkron, most=most, http=http)
    kiment = await _kuld(uj)
    logger.info("kassza: napi kör kész — %d új riasztás, %d kiment", len(uj), kiment)
    return {"riasztasok": [r.szoveg for r in uj], "kiment": kiment}


_UTOLSO_KOR: dict = {}
_FUTO: set = set()


def _futtat(loop, coro) -> None:
    t = loop.create_task(coro)
    _FUTO.add(t)
    t.add_done_callback(_FUTO.discard)


async def _napi(nap: str) -> None:
    """A napi kör, ha ma még nem futott (a `kassza_kor` újraindulás után is tudja) — a tár-olvasás szálon."""
    if await asyncio.to_thread(lambda: (_olvas(KV_KOR) or {}).get("nap") == nap):
        logger.info("kassza: a mai kör már lefutott (%s)", nap)
        return
    try:
        await kor()
    except Exception as e:  # noqa: BLE001
        logger.error("kassza: a napi kör elbukott: %s", e)


def cron_lepes(most_bp: datetime) -> bool:
    """Percenként a `server._cron_loop`-ból: a költés-könyv mentése (10 percenként, szálon), és naponta egyszer a kör
    `KASSZA_KOR_ORA` után, a csendes órákon kívül. A cron-hurkot nem tartja fel: a tár-munka háttérfeladat."""
    try:
        if not bekapcsolva():
            return False
        loop = asyncio.get_running_loop()
        if time.time() - _KONYV_MENTVE["ido"] >= KONYV_MENTES_S:
            _KONYV_MENTVE["ido"] = time.time()            # kétszer ne induljon, amíg az első ír
            _futtat(loop, asyncio.to_thread(koltes_ment))
        nap = most_bp.date().isoformat()
        if most_bp.hour < kor_ora() or _UTOLSO_KOR.get("nap") == nap or csendes_most(most_bp):
            return False
        _UTOLSO_KOR["nap"] = nap
        _futtat(loop, _napi(nap))
        return True
    except Exception as e:  # noqa: BLE001 — az ütemező hibája ne állítsa meg a cront
        logger.error("kassza: ütemezési hiba: %s", e)
        return False


# ══ 6. A 402: AZONNAL, A KAPUBÓL ═══════════════════════════════════════════════════════════════════════════════════

_UTOLSO_402: dict[str, float] = {}
JELZES_RITKITAS_S = 60.0


def _hatter(coro) -> None:
    """Az aszinkron munka a futó eseményhurkon (ha van), különben egy háttérszálon — a hívót nem tartja fel."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        try:      # friss környezet: a riasztás ne a futó webes kör kimenetébe (kimenet.AKTUALIS) és nyomába kerüljön
            t = loop.create_task(coro, context=contextvars.Context())
        except TypeError:                                    # Python < 3.11
            t = loop.create_task(coro)
        _FUTO.add(t)
        t.add_done_callback(_FUTO.discard)
        return
    threading.Thread(target=asyncio.run, args=(coro,), name="kassza-402", daemon=True).start()


def fizetesi_hiba(szolgaltato: str, uzenet: str = "", *, most: float | None = None) -> None:
    """A kapu jelzése: elfogyott a pénz (SiliconFlow / Venice 402, Anthropic „credit balance”). Nem blokkol, SOHA nem
    dob. Folyamaton belül percenként legfeljebb egyszer dolgozik (a megszakító ~10 percenként újrapróbál)."""
    try:
        if not azonnali_bekapcsolva():
            return
        n = nev(szolgaltato)
        if not n:
            return
        most = most or time.time()
        with _ZAR:
            if most - _UTOLSO_402.get(n, 0.0) < JELZES_RITKITAS_S:
                return
            _UTOLSO_402[n] = most
        _hatter(riaszt_402(n, uzenet, most=most))
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a 402-jelzés nem dolgozható fel: %s", e)


async def riaszt_402(n: str, uzenet: str = "", *, most: float | None = None) -> list[kassza.Riasztas]:
    most = most or time.time()

    def _munka():
        kv = _kv()
        d = kv.olvas(KV_402) or {}
        sor = d.get(n) or {}
        uj_sorozat = not sor or bool(sor.get("helyreallt")) or most - float(sor.get("utolso") or 0) > AKTIV_402_S
        if uj_sorozat:
            sorok = meres_tar().listaz(n, tol=most - ABLAK_NAP * NAP)
            kezi = _utolso_kezi(sorok)
            # a kézi egyenleg óta a teljes összeg elfogyott → a szorzó mérhető; ha közben egy 402 után feltöltés
            # történt (helyreállás a kézi szám után), az ismeretlen összeg miatt nem
            if kezi and kezi["ido"] < most and float(sor.get("helyreallt") or 0) <= kezi["ido"]:
                _kalibral(n, float(kezi["osszeg"]), tol=kezi["ido"], most=most, miert="402")
            _feltoltes_elfogyott(n, most)                 # Faber #28: az utolsó feltöltés eddig bírta
            sor = {"elso": most}
        sor.update({"utolso": most, "uzenet": ad._tiszta(uzenet)[:160]})
        sor.pop("helyreallt", None)
        d[n] = sor
        kv.ir(KV_402, d)
        ismetles = n in RiasztasNaplo.szotarbol(kv.olvas(KV_NAPLO)).negyszazketto
        if ismetles and csendes_most():
            return []                            # az első 402 sürgős; a napi emlékeztető a csendes órákat kivárja
        a, _ = allapot(n, most=most)
        with _ZAR_NAPLO:
            naplo = RiasztasNaplo.szotarbol(kv.olvas(KV_NAPLO))
            uj = kassza.riasztasok([a], naplo, most=most, hibak_402={n})
            kv.ir(KV_NAPLO, naplo.szotar())
        return [r for r in uj if r.fajta == "402"]

    try:
        uj = await asyncio.to_thread(_munka)
        if uj:
            await _kuld(uj, surgos=True)
        return uj
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a 402-riasztás elbukott (%s): %s", n, e)
        return []


def fizetes_rendben(szolgaltato: str, *, most: float | None = None) -> None:
    """A kapu jelzése: a 402 után a szolgáltató újra kiszolgál (feltöltés történt). Ritka (a megszakító csak a 402-es
    nyitás utáni első sikernél hívja), ezért mindig a tárba ír; nem blokkol, SOHA nem dob."""
    try:
        n = nev(szolgaltato)
        if not n:
            return
        with _ZAR:
            _UTOLSO_402.pop(n, None)
        _hatter(_helyreallt(n, most or time.time()))
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a helyreállás nem jegyezhető fel: %s", e)


def _ujramer(n: str, most: float, http=None) -> None:
    """12-12: a 402 utáni helyreálláskor (feltöltés) AZONNAL új mérés annál, akinek az egyenlegét API adja (Venice,
    Hostman). Enélkül a Kassza a feltöltés ELŐTTI utolsó API-számot mutatta a következő napi körig (12-12: a Venice
    09:00-kor mért 1,92 USD-je, „2 napra elég”), és az önvizsgálat `kassza` szerve a feltöltés után is akár egy napig
    piros maradt. Csak ott mér, ahol az ablakban már volt API-egyenleg; a kézi út (SiliconFlow: 410) érintetlen. SOHA
    nem dob: a helyreállás jegyzése nem múlhat a mérésen."""
    sz = SZOLGALTATOK.get(n) or {}
    if sz.get("fajta") != "egyenleg" or not _env(sz.get("kulcs", "")):
        return
    import httpx
    sajat = http is None
    try:
        sorok = meres_tar().listaz(n, tol=most - ABLAK_NAP * NAP)
        if not any(s["forras"] == "api" and s["osszeg"] is not None for s in sorok):
            return                                     # nincs élő egyenleg-API (kézi út): nincs mit mérni
        http = http or httpx.Client(timeout=ad.IDOKORLAT_S)
        for e in _merj(http, most, csak=(n,)):
            _tarol(e, most)
        _becsul(n, most)
        _feltoltes_horog(n, most)                      # a mért ugrás a feltöltés-naplóba (Faber #28)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a helyreállás utáni mérés elmaradt (%s): %s", n, e)
    finally:
        if sajat and http is not None:
            http.close()


async def _helyreallt(n: str, most: float, http=None) -> None:
    def _munka():
        kv = _kv()
        d = kv.olvas(KV_402) or {}
        if n in d:
            d[n]["helyreallt"] = most
            kv.ir(KV_402, d)
        with _ZAR_NAPLO:
            naplo = RiasztasNaplo.szotarbol(kv.olvas(KV_NAPLO))
            naplo.negyszazketto.pop(n, None)
            naplo.kuszob.pop(n, None)
            kv.ir(KV_NAPLO, naplo.szotar())
        _ujramer(n, most, http)
    try:
        await asyncio.to_thread(_munka)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a helyreállás nem menthető: %s", e)


def _402_lejart_torol(most: float) -> None:
    """A régi (6 óránál régebbi, helyreállás nélküli) 402-sorozat lezárul: újraindulás után a memóriajel elveszhet."""
    try:
        kv = _kv()
        d = kv.olvas(KV_402) or {}
        valt = False
        for n, sor in d.items():
            if not sor.get("helyreallt") and most - float(sor.get("utolso") or 0) > 4 * AKTIV_402_S:
                sor["lezarva"] = most
                valt = True
        if valt:
            kv.ir(KV_402, {n: s for n, s in d.items() if not s.get("lezarva") or most - s["lezarva"] < 30 * NAP})
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a 402-ek nem tisztíthatók: %s", e)


def fogyas_mondat(szolgaltato: str, *, most: float | None = None) -> str:
    """Az önvizsgálat SiliconFlow-hibája mellé: hány napja fogyott el, és mennyi kellene."""
    try:
        most = most or time.time()
        n = nev(szolgaltato)
        a, x = allapot(n, most=most)
        reszek = []
        n402 = x.get("402")
        if n402:
            reszek.append(f"a Kassza szerint {(most - float(n402['elso'])) / NAP:.1f} napja fogyott el "
                          f"(első 402: {_bp_ido(float(n402['elso']))} Budapest)")
        if a.egyenleg is not None:
            reszek.append(f"utolsó ismert egyenleg {'~' if a.becsult else ''}{a.egyenleg:.2f} {a.penznem} "
                          f"({_bp_ido(a.as_of)}, {a.forras})")
        if a.napi_fogyas:
            reszek.append(f"napi fogyás ~{a.napi_fogyas:.2f} {a.penznem}, egy hétre ~{7 * a.napi_fogyas:.0f} kell")
        return ("Kassza: " + "; ".join(reszek) + ".") if reszek else ""
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a fogyás-mondat nem készült el: %s", e)
        return ""


# ══ 7. ESZKÖZÖK (a Feldwebelnek; rejtett kategória, halasztva; csak Claude-körben) ═════════════════════════════════

ESZKOZ_STATUS, ESZKOZ_FORECAST, ESZKOZ_SET = "kassza_status", "kassza_forecast", "kassza_set_balance"
ESZKOZOK = (ESZKOZ_STATUS, ESZKOZ_FORECAST, ESZKOZ_SET)
KATEGORIA = "kassza"

_NEV_LEIRAS = "SiliconFlow | Venice | Anthropic | Railway | Hostman, vagy egy domain (pl. echolotnews.com)"
ESZKOZ_DEFS = [
    {"type": "function", "function": {
        "name": ESZKOZ_STATUS,
        "description": ("KASSZA: a Kommandant egyenlegei a szolgáltatóknál egy táblában (egyenleg, hány napra elég, "
                        "honnan és mikori a szám; az ismeretlen kimondva, nem nulla), 402-ek, domain-lejáratok."),
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": ESZKOZ_FORECAST,
        "description": ("KASSZA: mikor fogy el — napi fogyás (7 nap), napok hátra, várható dátum, a becslés alapja; "
                        "és a feltöltés-napló: mikor, mennyit töltöttek fel, hány napot bírt (bír még) egy feltöltés."),
        "parameters": {"type": "object", "properties": {
            "szolgaltato": {"type": "string", "description": f"Elhagyható; {_NEV_LEIRAS}."}}}}},
    {"type": "function", "function": {
        "name": ESZKOZ_SET,
        "description": ("KASSZA: kézi egyenleg rögzítése (ahol nincs egyenleg-API), a Kommandant feltöltése (összeg, "
                        "nap), vagy egy domain lejárata. CSAK a Kommandant kimondott számával; becsülni, kitalálni tilos."),
        "parameters": {"type": "object", "properties": {
            "szolgaltato": {"type": "string", "description": _NEV_LEIRAS},
            "osszeg": {"type": "number", "description": "Az egyenleg (a Kommandant száma)."},
            "feltoltes": {"type": "number", "description": ("A feltöltött összeg (a Kommandant száma) — a "
                                                             "feltöltés-naplóba; egyenleg nélkül is megadható.")},
            "datum": {"type": "string", "description": "A feltöltés napja (ÉÉÉÉ-HH-NN), ha nem ma volt."},
            "penznem": {"type": "string", "description": "Elhagyható; alap USD."},
            "lejarat": {"type": "string", "description": "Domainnél: a lejárat napja (ÉÉÉÉ-HH-NN)."},
        }, "required": ["szolgaltato"]}}},
]

def eszkoz_definiciok() -> list:
    """Csak Claude-elsődlegességnél (a Kommandant pénze saját adat, mint a `sajat_adat`)."""
    try:
        import futar_kliens
        return list(ESZKOZ_DEFS) if futar_kliens.claude_elerheto() else []
    except Exception:  # noqa: BLE001
        return []


def sajat_e(nev_: str) -> bool:
    return nev_ in ESZKOZOK


def tartalom(nev_: str, eredmeny) -> bool:
    """A Kassza valódi adatot adott-e — ettől a kör védett (csak Claude-dal megy tovább)."""
    return nev_ in ESZKOZOK and isinstance(eredmeny, str) and not eredmeny.lstrip().startswith('{"error"')


_SZANDEK = re.compile(
    r"\bkassz|egyenleg|\bfeltolt(es|eni|ott|ottem|tem|som|od)?\b|\bkifogy|\bmeddig\s+eleg|\bhany\s+napra|"
    r"\bnapra\s+eleg|siliconflow|silicon\s+flow|\bvenice\b|\bhostman|\b402\b|domain\w*\s+lejar|lejar\w*\s+(a\s+)?domain|"
    r"\bmennyi\s+penz")


def szandek(szoveg: str) -> bool:
    """A Kassza kimondott szándéka (egyenleg, feltöltés, kifogyás, a szolgáltató neve) — LLM nélkül."""
    return bool(_SZANDEK.search(_ekezet_nelkul(szoveg)))


def _hiba(s: str) -> str:
    return json.dumps({"error": s}, ensure_ascii=False)


def _sor(a: kassza.Allapot, x: dict) -> str:
    s = a.sor()
    if x.get("fajta") == "koltes" and a.egyenleg is None:
        d = x.get("adat") or {}
        if d.get("havi_eddig") is not None:
            s = f"{a.szolgaltato}: e havi költés {d['havi_eddig']:.2f} $" + (
                f", kemény limit {d['kemeny_limit']:.0f} $" if d.get("kemeny_limit") else ", kemény limit nincs")
        else:
            s = f"{a.szolgaltato}: {a.megjegyzes or 'nincs mérés'}"
    elif a.egyenleg is not None:
        s += f" ({_bp_ido(a.as_of)}, {'kézi' if a.forras == 'kezi' else 'becslés' if a.forras == 'becsles' else 'API'})"
        if x.get("mod") == "kezi":
            s += f" — kézi {x['kezi']['osszeg']:.2f} ({_bp_ido(x['kezi']['ido'], '%m-%d')}) − mért költés × {x['szorzo']:.2f}"
    if x.get("402"):
        s += f" — ⛔ 402 ({_bp_ido(float(x['402']['elso']))} óta)"
    if x.get("kell"):
        s += f" → {x['kell']}"
    return s


def status_szoveg(*, most: float | None = None) -> str:
    most = most or time.time()
    kep = _kep()
    sorok = [_sor(a, x) for a, x in sorted(allapotok(most=most, kep=kep), key=_rang)]
    for dom, sor in sorted(lejaratok(kep).items()):
        if sor.get("lejar"):
            hatra = (float(sor["lejar"]) - most) / NAP
            sorok.append(f"{dom}: lejár {_bp_ido(float(sor['lejar']), '%Y-%m-%d')} ({hatra:.0f} nap"
                         f"{', kézi' if sor.get('forras') == 'kezi' else ''})")
        else:
            sorok.append(f"{dom}: a lejárat ismeretlen ({sor.get('hiba') or 'még nincs mérés'})")
    if not pgtar.van():
        sorok.append("⚠ Nincs Postgres: a Kassza csak memóriában él — újraindításkor elvész.")
    return f"Kassza — {_bp_ido(most, '%Y-%m-%d %H:%M')} (Budapest)\n" + ("\n".join(sorok) or "Nincs figyelt szolgáltató.")


_RANG = {"veszely": 0, "figy": 1, "ismeretlen": 2, "ok": 3, "koltes": 4, "nincs": 5}


def _rang(par: tuple[kassza.Allapot, dict]):
    """A legsürgősebb elöl: 402 / 3 napon belül → 7 napon belül → a lekérdezés bukott → rendben → utólag fizetett →
    nincs adat; azon belül a kevesebb nap hátra."""
    a, x = par
    rang = _RANG.get(_szint(a, x), 9)
    if x.get("kell"):                                    # a Kommandant lépésére vár: a rendben lévők elé
        rang = min(rang, _RANG["ismeretlen"])
    return (rang, a.napok_hatra if a.napok_hatra is not None else 10 ** 6, a.szolgaltato)


def forecast_szoveg(szolgaltato: str = "", *, most: float | None = None) -> str:
    most = most or time.time()
    nevek = [nev(szolgaltato)] if szolgaltato else figyelt()
    if szolgaltato and not nevek[0]:
        return _hiba(f"ismeretlen szolgáltató: {szolgaltato!r}; lehet: {_NEV_LEIRAS}")
    ki = []
    for n in nevek:
        a, x = allapot(n, most=most)
        ki.append(_elorejelzes(n, a, x, most))
        try:                                              # Faber #28: a feltöltés-napló, hány napot bírt
            fs = feltoltes_szoveg(n, most=most, n402=x.get("402"), napok_hatra=a.napok_hatra, teljes=bool(szolgaltato))
        except Exception as e:  # noqa: BLE001 — a napló hibája az előrejelzést nem viszi
            logger.warning("kassza: a feltöltés-napló nem olvasható (%s): %s", n, e)
            fs = "  Feltöltés-napló: most nem olvasható." if szolgaltato else ""
        if fs:
            ki.append(fs)
    return "\n".join(ki) or "Nincs figyelt szolgáltató."


def _elorejelzes(n: str, a: kassza.Allapot, x: dict, most: float) -> str:
    if a.egyenleg is None:
        return (f"{n}: nincs előrejelzés — {a.megjegyzes or 'ismeretlen egyenleg'}"
                + (f" ({x['kell']})" if x.get("kell") else ""))
    if not a.napi_fogyas:
        return (f"{n}: {'~' if a.becsult else ''}{a.egyenleg:.2f} {a.penznem}; fogyási ütem még nincs "
                f"({a.megjegyzes or 'két mérés kell legalább egy nap különbséggel'})")
    elfogy = most + (a.napok_hatra or 0) * NAP
    kuszob = (RiasztasNaplo.szotarbol(_kv().olvas(KV_NAPLO)).kuszob.get(n))
    alap = (f"kézi {x['kezi']['osszeg']:.2f} ({_bp_ido(x['kezi']['ido'])}) − {x['koltes_forras']} × "
            f"{x['szorzo']:.2f} ({x['szorzo_forras']})" if x.get("mod") == "kezi" else "API-mérések")
    return (f"{n}: {'~' if a.becsult else ''}{a.egyenleg:.2f} {a.penznem}, napi ~{a.napi_fogyas:.2f} "
            f"(7 nap) → kb. {a.napok_hatra:.0f} nap, várhatóan {_bp_ido(elfogy, '%Y-%m-%d')} körül fogy el. "
            f"Alap: {alap}. Riasztás 7 és 3 napnál" + (f" (a {kuszob} napos már kiment)" if kuszob else "") + ".")


def _datum(s: str) -> float | None:
    try:
        return datetime.strptime(str(s).strip()[:10], "%Y-%m-%d").replace(tzinfo=_bp()).timestamp()
    except ValueError:
        return None


def set_balance(args: dict, *, most: float | None = None) -> str:
    """Kézi egyenleg (vagy domain-lejárat). A kalibráció: két kézi szám között (feltöltés nélkül) a valódi költés."""
    most = most or time.time()
    a = args if isinstance(args, dict) else {}
    n = nev(str(a.get("szolgaltato") or ""))
    if not n:
        return _hiba(f"ismeretlen szolgáltató: {a.get('szolgaltato')!r}; lehet: {_NEV_LEIRAS}")
    if "." in n and n not in SZOLGALTATOK:
        lejar = _datum(a.get("lejarat") or "")
        if lejar is None:
            return _hiba("domainnél a lejárat napja kell (ÉÉÉÉ-HH-NN)")
        kv = _kv()
        d = kv.olvas(KV_LEJARAT) or {}
        d[n] = {"lejar": lejar, "forras": "kezi", "ido": most, "hiba": ""}
        kv.ir(KV_LEJARAT, d)
        uj = ertekel(most=most)
        return f"Rögzítve: {n} lejár {_bp_ido(lejar, '%Y-%m-%d')} (kézi)." + _uj_szoveg(uj)
    try:
        osszeg = _szam_arg(a.get("osszeg"))
        feltoltes = _szam_arg(a.get("feltoltes"))
    except ValueError:
        return _hiba("az összeg és a feltöltés szám legyen (a Kommandant kimondott száma)")
    if osszeg is None and feltoltes is None:
        return _hiba("az összeg szám legyen (a Kommandant kimondott száma)")
    if osszeg is not None and not 0 <= osszeg < 1_000_000:
        return _hiba("az összeg 0 és 1 000 000 között legyen")
    if feltoltes is not None and not 0 < feltoltes < 1_000_000:
        return _hiba("a feltöltés 0 és 1 000 000 között legyen (pozitív)")
    ido_f = most                                         # a feltöltés ideje: ma, vagy a kimondott nap dele
    if a.get("datum"):
        nap = _datum(a.get("datum") or "")
        if feltoltes is None or nap is None or nap > most or most - nap > 366 * NAP:
            return _hiba("a `datum` a feltöltés napja (ÉÉÉÉ-HH-NN, az elmúlt egy évből), `feltoltes`-sel együtt")
        ido_f = min(most, nap + 12 * 3600)
    penznem = (str(a.get("penznem") or "").strip().upper()[:8]) or "USD"
    jegyzet = ""
    if osszeg is not None:
        tar = meres_tar()
        sorok = tar.listaz(n, tol=most - ABLAK_NAP * NAP)
        elozo = _utolso_kezi(sorok)
        tar.rogzit(n, Meres(most, osszeg, forras="kezi"), penznem=penznem, adat={"kezi": True})
        if elozo:            # a valódi költés a két kézi szám között; a közbeni kimondott feltöltés hozzájön
            valodi = float(elozo["osszeg"]) - osszeg + (feltoltes if feltoltes and ido_f > elozo["ido"] else 0.0)
            sz = _kalibral(n, valodi, tol=elozo["ido"], most=most, miert="két kézi egyenleg") if valodi > 0 else None
            if sz:
                jegyzet = f" A szorzó: {sz:.2f} (a valódi költés ennyiszerese a Bridge könyvének)."
    try:
        kv = _kv()
        d = kv.olvas(KV_402) or {}
        van_penz = osszeg > 0.5 if osszeg is not None else \
            bool(feltoltes and feltoltes > 0.5 and n in d and ido_f >= float(d[n].get("elso") or 0))
        if n in d and d[n].get("helyreallt") is None and van_penz:
            d[n]["helyreallt"] = most                    # a Kommandant száma szerint van pénz: a 402-sorozat lezárul
            kv.ir(KV_402, d)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: a 402-jel nem zárható: %s", e)
    reszek = [f"Rögzítve: {n} {osszeg:.2f} {penznem} (kézi, {_bp_ido(most)}).{jegyzet}"] if osszeg is not None else []
    if feltoltes is not None:
        try:
            rec = feltoltes_rogzit(n, feltoltes, ido=ido_f, most=most, penznem=penznem, utana=osszeg)
        except Exception as e:  # noqa: BLE001 — kimondva, nem „rögzítve”
            logger.warning("kassza: a feltöltés nem került a naplóba (%s): %s", n, e)
            rec = None
            reszek.append(f"A feltöltés NEM került a naplóba ({type(e).__name__}).")
    if osszeg is not None:
        _feltoltes_horog(n, most)                        # két kézi szám közti ugrás (a kimondotthoz `merve`-ként)
    if feltoltes is not None and rec is not None:
        rec = next((f for f in feltoltesek(n) if f.get("kulcs") == rec["kulcs"]), None)   # visszaolvasás
        if rec is None:
            reszek.append("A feltöltés visszaolvasva nincs a naplóban.")
        else:
            m = rec.get("merve") or {}
            reszek.append(f"Feltöltés a naplóban: {n} +{feltoltes:.2f} {penznem} ({_bp_ido(rec['ido'])}"
                          + (f"; a mért ugrás ~{float(m['osszeg']):.2f}" if m.get("osszeg") is not None else "")
                          + ").")
    uj = ertekel(most=most)
    allap, x = allapot(n, most=most)
    reszek.append(f"Most: {allap.sor()}.")
    if osszeg is None and x.get("mod") == "kezi":
        reszek.append("Kézi úton a feltöltés az egyenleget nem írja át: az új egyenleget is add meg.")
    return " ".join(reszek) + _uj_szoveg(uj)


def _szam_arg(v) -> float | None:
    """Az eszköz-argumentum száma: hiányzó → None; nem szám → ValueError."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        return float(str(v).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError) as e:
        raise ValueError(str(v)) from e


def _uj_szoveg(uj: list[kassza.Riasztas]) -> str:
    return ("\nRIASZTÁS: " + " | ".join(r.szoveg for r in uj)) if uj else ""


def eszkoz(nev_: str, args: dict | None, *, modell: str = "") -> str:
    """A három eszköz végrehajtása (szinkron; a hívó szálon futtatja). Nem Claude-modell: kimondott hiba."""
    try:
        import futar_kliens
        if modell and not futar_kliens.claude_modell(modell):
            return _hiba("a Kassza csak Claude-modellnek nyílik (a Kommandant pénze saját adat)")
    except Exception:  # noqa: BLE001
        pass
    a = args if isinstance(args, dict) else {}
    try:
        if nev_ == ESZKOZ_STATUS:
            return status_szoveg()
        if nev_ == ESZKOZ_FORECAST:
            return forecast_szoveg(str(a.get("szolgaltato") or ""))
        if nev_ == ESZKOZ_SET:
            return set_balance(a)
    except Exception as e:  # noqa: BLE001
        logger.warning("kassza: %s hiba: %s", nev_, e)
        return _hiba(f"a Kassza most nem olvasható: {type(e).__name__}")
    return _hiba(f"ismeretlen Kassza-eszköz: {nev_}")


# ══ 8. KABIN ÉS ÖNVIZSGÁLAT ════════════════════════════════════════════════════════════════════════════════════════

def kabin_allapot(*, most: float | None = None) -> dict:
    """A munkapad „Kassza” kártyája (az LLM-költés alatt). Ami a Kommandant számára vár, `kell`-lel jön (bíbor)."""
    most = most or time.time()
    kep = _kep()
    sorok = []
    for a, x in sorted(allapotok(most=most, kep=kep), key=_rang):
        d = x.get("adat") or {}
        sorok.append({"nev": a.szolgaltato, "egyenleg": a.egyenleg, "penznem": a.penznem, "becsult": a.becsult,
                      "napok_hatra": a.napok_hatra, "napi_fogyas": a.napi_fogyas, "as_of": a.as_of,
                      "forras": a.forras, "szint": _szint(a, x), "megjegyzes": a.megjegyzes, "kell": x.get("kell"),
                      "mod": x.get("mod"), "szorzo": x.get("szorzo"), "fajta": x.get("fajta"),
                      "havi_eddig": d.get("havi_eddig"), "kemeny_limit": d.get("kemeny_limit"),
                      "orak_hatra": d.get("orak_hatra"),
                      "n402": ({"elso": x["402"].get("elso"), "utolso": x["402"].get("utolso")} if x.get("402")
                               else None)})
    dom = []
    for d_, sor in sorted(lejaratok(kep).items()):
        lejar = sor.get("lejar")
        hatra = (float(lejar) - most) / NAP if lejar else None
        dom.append({"nev": d_, "lejar": lejar, "napok_hatra": None if hatra is None else round(hatra, 1),
                    "forras": sor.get("forras"), "hiba": sor.get("hiba"),
                    "szint": "nincs" if hatra is None else "veszely" if hatra <= 7 else "figy" if hatra <= 30 else "ok"})
    kor_ = _olvas(KV_KOR, kep) or {}
    return {"sorok": sorok, "domainek": dom, "utolso_kor": kor_.get("ido"), "pg": pgtar.van(),
            "bekapcsolva": bekapcsolva(), "kor_ora": kor_ora(), "kuszobok": list(kassza.KUSZOBOK_NAP),
            "var": sum(1 for s in sorok if s["kell"] or s["szint"] == "veszely")}


def onvizsgalat():
    """A `selfdiag` „kassza” szervének próbája: piros, ha él egy 402 vagy valami 3 napon belül fogy el; bizonytalan, ha
    semmi nincs mérve; különben zöld. A riasztást a Kassza maga küldi (az önjavítás ezt a szervet nem jelzi újra)."""
    import selfdiag
    most = time.time()
    allok = allapotok(most=most)
    rossz = [a.szolgaltato + (" (402)" if x.get("402") else f" ({a.napok_hatra:.0f} nap)")
             for a, x in allok if _szint(a, x) == "veszely"]
    mert = [a for a, x in allok if a.egyenleg is not None or (x.get("adat") or {}).get("havi_eddig") is not None]
    hiany = [a.szolgaltato for a, x in allok if _szint(a, x) in ("nincs", "ismeretlen")]
    # 11-30 (web-Claus): a „nincs adat” két különböző dolog — nincs mérőeszköz (kulcs), vagy van, de még nem mért
    kulcs_nelkul = [f"{n} ({SZOLGALTATOK[n]['kulcs']})" for n in hiany
                    if n in SZOLGALTATOK and not _env(SZOLGALTATOK[n]["kulcs"])]
    meg_nem = [n for n in hiany if n in SZOLGALTATOK and _env(SZOLGALTATOK[n]["kulcs"])]
    reszlet = (f"{len(mert)}/{len(allok)} szolgáltató mérve"
               + (f"; nincs mérőeszköz (kulcs): {', '.join(kulcs_nelkul)}" if kulcs_nelkul else "")
               + (f"; még nem mérve (a következő napi körben): {', '.join(meg_nem)}" if meg_nem else "")
               + (f"; kivezetve: {', '.join(sorted(kivezetett()))}" if kivezetett() else ""))
    if rossz:
        return selfdiag.ProbeResult("egyenlegek", False, f"KIFOGYÓBAN: {', '.join(rossz)}; {reszlet}")
    if not mert:
        return selfdiag.ProbeResult("egyenlegek", None, f"nincs mért egyenleg; {reszlet}")
    return selfdiag.ProbeResult("egyenlegek", True, reszlet)
