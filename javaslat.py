# Forrás: hermes-agent cron/suggestions.py + cron/suggestion_catalog.py @ 90f5ed2 (MIT) — a tár Postgresen (pgtar), a források a Bridge-é (+ faber), az elfogadás a feladat-ügynökön át, a Telegram-gomb HMAC-aláírással.
"""JAVASLATOK (2026-12-02, Hermes 3. hullám) — JAVASOLT automatizmus, amit a Kommandant egy koppintással elfogad vagy
elvet; az elvetett SOHA nem jön újra.

MIÉRT
-----
A „kezdeményezés a tervezetig” doktrína kész gépezete (web-Claus #3382, 3. hullám): a Bridge magától észreveszi, mi
lenne hasznos ütemezve (a bekötött fiókokból, a katalógusból, a skillek tervrajzából, a tanulókör megfigyeléséből, a
Faber fejlesztési ötletéből), és FELAJÁNLJA — de semmi nem indul magától (a Hermes: „nothing auto-creates
(consent-first)”). A Kommandant egy koppintással dönt; amit elvet, az a dedup-kulcsa alatt örökre tiltva marad.

HOGYAN (a Hermes szerint)
-------------------------
* EGY TÁR minden forrásnak (`FORRASOK`): `katalogus` (a kurált kezdőcsomag), `tervrajz` (a skillek `blueprint`-blokkja),
  `hasznalat` (a tanulókör — horog: `javaslat_felvesz(forras="hasznalat", …)`), `fiok` (a bekötött fiók: Gmail,
  Naptár, Echolot), `faber` (a Faber fejlesztési ötlete — az első kapu, #3384).
* DEDUP: ugyanaz a `dedup_kulcs` — függő, elfogadott vagy ELVETETT — nem jön újra (a Hermes latch-e). Az elfogadott
  sor törölhető (`elfogadottak_torlese`), az elvetett SOHA (az őrzi a tiltást).
* PLAFON: legfeljebb `MAX_FUGGO` (5) függő javaslat — a lista nem lehet noszogató fal; ha tele, az új eldobódik.
* ELFOGADÁS: a terv típusa szerint (`ELFOGADOK`): `tervrajz` → `tervrajz.letrehoz` (feladat-ügynök), `ugynok` → a
  feladat-ügynök közvetlenül, `faber` → a Faber első kapuja (a kívánság aláírva a relayen; a Faber-csomag a saját
  kezelőjét köti be: `elfogado_beallit("faber", fv)`). Ha a létrehozás elbukik, a javaslat FÜGGŐ marad (újra
  próbálható); ha sikerült, elfogadott — a második koppintás semmit nem hoz létre kétszer.
* AJÁNLÁSI SZABÁLY (a SIABOT alapelve, `prompts/ajanlasi_szabaly.md` — a Hermesen FELÜL): minden javaslat terve
  `meres`-t hordoz: CÉL (egy mondat), ADAT (mért szám a Bridge saját adatából: hány levél, naptár-esemény, kérdés jött),
  NETTÓ (a megtakarított idő és a TELJES költség: a futások mért átlagára vagy a futás keretére, mint felső határra),
  ETALON (kézzel csinálod: 0 $, ennyi perc), FELTEVÉS (ami nem mért, külön kimondva). ADAT NÉLKÜL NINCS JAVASLAT: a
  `javaslat_felvesz` elutasítja a mérés nélküli tervet, a katalógus-elem adat nélkül kimarad. (A Hermes a katalógust
  feltétel nélkül ajánlja — ezt írtuk felül.)
* FELÜLET: a kabin „Javaslatok” kártyája (`kabin_allapot`, `dont`), a Telegram-kártya [✅ Kérem] [✖ Nem kell]
  gombokkal (`kartya`, `gomb_e`, `gomb_kezel`: HMAC-aláírt gomb-adat, kulcs = sha256("javaslat:" + bot-token), mint a
  Faber-relayé — új titok nem kell), és szóban: „#J3 kérem”, „#J3 nem kell” (`szobeli`).

TÁR: Postgres (`javaslat` tábla; a `pgtar.sema` magától létrehozza); DSN nélkül és teszt alatt memória.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import logging
import re
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable

import pgtar

logger = logging.getLogger("javaslat")

MAX_FUGGO = 5
FORRASOK = frozenset({"katalogus", "tervrajz", "hasznalat", "fiok", "faber"})
FUGGO, ELFOGADVA, ELVETVE = "fuggo", "elfogadva", "elvetve"
JEL = "#J"
FORRAS_NEV = {"katalogus": "kezdőcsomag", "tervrajz": "skill-tervrajz", "hasznalat": "a használatodból",
              "fiok": "a bekötött fiókodból", "faber": "Faber fejlesztési ötlete"}

SEMA = """
CREATE TABLE IF NOT EXISTS javaslat (
    id           text PRIMARY KEY,
    szam         bigserial,
    cim          text NOT NULL,
    leiras       text NOT NULL DEFAULT '',
    forras       text NOT NULL,
    terv         jsonb NOT NULL,
    dedup_kulcs  text NOT NULL UNIQUE,
    allapot      text NOT NULL DEFAULT 'fuggo',
    letrehozva   timestamptz NOT NULL DEFAULT now(),
    eldontve     timestamptz,
    eredmeny     jsonb
);
CREATE INDEX IF NOT EXISTS javaslat_allapot ON javaslat (allapot);
"""
_MEZOK = ("id", "cim", "leiras", "forras", "terv", "dedup_kulcs", "allapot", "letrehozva", "eldontve", "eredmeny")


def _most() -> datetime:
    return datetime.now(timezone.utc)


# ══ 1. A TÁR ═══════════════════════════════════════════════════════════════════════════════════════════════════

class MemTar:
    pg = False

    def __init__(self):
        self.d: dict[str, dict] = {}
        self._zar = threading.RLock()
        self._szam = 0

    def osszes(self) -> list[dict]:
        return sorted((dict(r) for r in self.d.values()), key=lambda r: r["szam"])

    def felvesz(self, rec: dict, max_fuggo: int) -> dict | None:
        with self._zar:
            if any(r["dedup_kulcs"] == rec["dedup_kulcs"] for r in self.d.values()):
                return None
            if sum(1 for r in self.d.values() if r["allapot"] == FUGGO) >= max_fuggo:
                return "tele"
            self._szam += 1
            rec = {**rec, "szam": self._szam}
            self.d[rec["id"]] = rec
            return dict(rec)

    def allapot_ir(self, jid: str, allapot: str, eredmeny: dict | None, *, csak_fuggo: bool) -> bool:
        with self._zar:
            r = self.d.get(jid)
            if r is None or (csak_fuggo and r["allapot"] != FUGGO):
                return False
            r.update(allapot=allapot, eldontve=_most(), eredmeny=eredmeny)
            return True

    def torol_elfogadott(self) -> int:
        with self._zar:
            ki = [k for k, r in self.d.items() if r["allapot"] == ELFOGADVA]
            for k in ki:
                del self.d[k]
            return len(ki)


class PgTar:
    pg = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    @contextmanager
    def _k(self):
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "javaslat", SEMA)
            yield k

    def osszes(self) -> list[dict]:
        with self._k() as k:
            return [dict(r) for r in k.execute("SELECT * FROM javaslat ORDER BY szam").fetchall()]

    def felvesz(self, rec: dict, max_fuggo: int) -> dict | None:
        with self._k() as k:
            k.execute("SELECT pg_advisory_xact_lock(hashtext('javaslat'))")
            if k.execute("SELECT 1 FROM javaslat WHERE dedup_kulcs = %s", [rec["dedup_kulcs"]]).fetchone():
                return None
            n = k.execute("SELECT count(*) AS n FROM javaslat WHERE allapot = 'fuggo'").fetchone()["n"]
            if int(n) >= max_fuggo:
                return "tele"
            r = k.execute("INSERT INTO javaslat (id, cim, leiras, forras, terv, dedup_kulcs, allapot, letrehozva) "
                          "VALUES (%s, %s, %s, %s, %s, %s, 'fuggo', %s) ON CONFLICT (dedup_kulcs) DO NOTHING "
                          "RETURNING *", [rec["id"], rec["cim"], rec["leiras"], rec["forras"], pgtar.jsonb(rec["terv"]),
                                          rec["dedup_kulcs"], rec["letrehozva"]]).fetchone()
            return dict(r) if r else None

    def allapot_ir(self, jid: str, allapot: str, eredmeny: dict | None, *, csak_fuggo: bool) -> bool:
        with self._k() as k:
            felt = " AND allapot = 'fuggo'" if csak_fuggo else ""
            return k.execute(f"UPDATE javaslat SET allapot = %s, eldontve = now(), eredmeny = %s WHERE id = %s{felt}",
                             [allapot, pgtar.jsonb(eredmeny) if eredmeny is not None else None, jid]).rowcount > 0

    def torol_elfogadott(self) -> int:
        with self._k() as k:
            return k.execute("DELETE FROM javaslat WHERE allapot = 'elfogadva'").rowcount


_MEM = MemTar()
_TAR: dict[str, Any] = {}
_DEPS: dict[str, Any] = {}


def tar():
    if "kenyszer" in _TAR:
        return _TAR["kenyszer"]
    return PgTar() if pgtar.van() else _MEM


def van() -> bool:
    return bool(getattr(tar(), "pg", False))


def _teszt_tar(t=None):
    t = t if t is not None else MemTar()
    _TAR["kenyszer"] = t
    return t


def _alaphelyzet() -> None:
    _TAR.clear()
    _DEPS.clear()
    global _MEM
    _MEM = MemTar()
    ELFOGADOK.clear()
    ELFOGADOK.update(_ALAP_ELFOGADOK)
    ELVETOK.clear()


def beallit(**deps) -> None:
    """A Bridge bekötése: get_db, bot_token(), chat_id(), fiokok() → a bekötött fiókok halmaza, telegram_gombos(szoveg,
    gombok) [async]; tesztben bármelyik hamis."""
    _DEPS.update({k: v for k, v in deps.items() if v is not None})


# ══ 1/b. AZ AJÁNLÁSI SZABÁLY: a javaslat mérése ══════════════════════════════════════════════════════════════════

MERES_KELL = ("cel", "adat", "netto", "etalon")


def meres_hiany(meres) -> str:
    """A kötelező mérés-mezők közül ami hiányzik (vesszővel), vagy "" ha megvan mind."""
    if not isinstance(meres, dict):
        return ", ".join(MERES_KELL)
    return ", ".join(k for k in MERES_KELL if not str(meres.get(k) or "").strip())


def meres_sorok(meres: dict | None) -> list[tuple[str, str]]:
    """A kártya sorai, a szabály sorrendjében: cél, adat, nettó, etalon, (feltevés)."""
    m = meres or {}
    nevek = (("cel", "Cél"), ("adat", "Adat"), ("netto", "Nettó"), ("etalon", "Etalon"), ("felteves", "Feltevés"))
    return [(cim, str(m[k]).strip()) for k, cim in nevek if str(m.get(k) or "").strip()]


# ══ 2. A JAVASLATOK (a Hermes add / list / get / dismiss / accept / clear) ════════════════════════════════════════

def javaslat_felvesz(*, forras: str, cim: str, leiras: str, terv: dict, dedup_kulcs: str) -> dict | None:
    """Egy függő javaslat. → a rekord, vagy None, ha kimaradt: ugyanez a `dedup_kulcs` már eldőlt vagy függ (soha nem
    ajánljuk újra, soha nem duplikáljuk), vagy a függő lista tele (`MAX_FUGGO`). A `terv` az elfogadáskor fut
    (`ELFOGADOK[terv["tipus"]]`).

    A MÁSIK CSOMAGOKNAK (ez az API):
      * tanulókör: `javaslat_felvesz(forras="hasznalat", cim=…, leiras=…, terv={"tipus": "ugynok", "nev": …,
        "feladat": …, "utemezes": "0 7 * * 1-5", "ertesites": "mindig"|"ha_van", "meres": MERES},
        dedup_kulcs="hasznalat:<…>")`;
      * Faber (#3384, első kapu): `javaslat_felvesz(forras="faber", cim=…, leiras=…, terv={"tipus": "faber",
        "hiany": …, "mit_epit": …, "letrafok": "skill"|"eszkoz"|"szolgaltatas"|"mag", "koltseg_usd": …, "repo": …,
        "meres": MERES}, dedup_kulcs="faber:<…>")`; elfogadáskor a `ELFOGADOK["faber"]` fut (a Faber-csomag köti be).
      * MERES (kötelező, az ajánlási szabály): {"cel": egy mondat, "adat": a mért szám és forrása, "netto": megtakarítás
        és teljes költség, "etalon": a kézi / semmit-nem-csinálok alternatíva; nem kötelező: "felteves"}."""
    if forras not in FORRASOK:
        raise ValueError(f"ismeretlen javaslat-forrás: {forras!r} (lehet: {', '.join(sorted(FORRASOK))})")
    if not str(cim or "").strip() or not str(dedup_kulcs or "").strip():
        raise ValueError("a cím és a dedup_kulcs kötelező")
    if not isinstance(terv, dict) or not terv.get("tipus"):
        raise ValueError("a tervnek típus kell (tervrajz / ugynok / faber)")
    hiany = meres_hiany(terv.get("meres"))
    if hiany:
        raise ValueError(f"adat nélkül nincs javaslat (ajánlási szabály): a terv `meres`-éből hiányzik: {hiany}")
    rec = {"id": uuid.uuid4().hex[:12], "cim": str(cim).strip()[:200], "leiras": str(leiras or "").strip()[:1000],
           "forras": forras, "terv": terv, "dedup_kulcs": str(dedup_kulcs).strip(), "allapot": FUGGO,
           "letrehozva": _most(), "eldontve": None, "eredmeny": None}
    ki = tar().felvesz(rec, MAX_FUGGO)
    if ki == "tele":
        logger.info("javaslat: a függő lista tele (%d) — kimarad: %s", MAX_FUGGO, cim)
        return None
    return ki


def osszes() -> list[dict]:
    return tar().osszes()


def fuggok() -> list[dict]:
    """A függő javaslatok, a felvétel sorrendjében."""
    return [r for r in osszes() if r["allapot"] == FUGGO]


def keres(ref) -> dict | None:
    """Azonosító, „#J3” / „J3” / „3” (a javaslat száma), vagy pontos (kis-nagybetű-független) cím."""
    ref = str(ref or "").strip()
    if not ref:
        return None
    mind = osszes()
    for r in mind:
        if r["id"] == ref:
            return r
    m = re.fullmatch(r"(?:#?j)?\s*(\d+)", ref, re.IGNORECASE)
    if m:
        szam = int(m.group(1))
        for r in mind:
            if int(r["szam"]) == szam:
                return r
    for r in mind:
        if r["cim"].lower() == ref.lower():
            return r
    return None


def elvet(ref, *, ki: str = "kommandant") -> bool:
    """Elvetés — a dedup-kulcs alatt soha nem jön újra. Ha a terv-típusnak van elvetéskori teendője (`ELVETOK`, pl. a
    Faber „Nem kell”-je), az is lefut; a hibája az elvetést nem vonja vissza."""
    r = keres(ref)
    ok = bool(r) and r["allapot"] == FUGGO and tar().allapot_ir(r["id"], ELVETVE, None, csak_fuggo=True)
    if ok:
        fv = ELVETOK.get(str((r.get("terv") or {}).get("tipus") or ""))
        if fv is not None:
            try:
                fv(r, ki=ki)
            except Exception as e:  # noqa: BLE001 — a horog sosem dob
                logger.warning("javaslat: a(z) %s elvetéskori teendője hibás: %s", r.get("id"), e)
    return ok


def kulso_dontes(dedup_kulcs: str, *, elfogadva: bool, ok: str) -> bool:
    """A javaslat MÁSHOL dőlt el (pl. a Faber saját Telegram-gombján): a függő javaslat lezárul, a terv NEM fut újra.
    → igaz, ha volt ilyen függő javaslat. Egyesítés (12-02): így nincs két nyitott kártya ugyanarról a döntésről."""
    for r in fuggok():
        if r.get("dedup_kulcs") == str(dedup_kulcs):
            return tar().allapot_ir(r["id"], ELFOGADVA if elfogadva else ELVETVE, {"kulso": str(ok)[:200]},
                                    csak_fuggo=True)
    return False


def elfogad(ref, *, ki: str = "kommandant") -> dict:
    """Elfogadás: a terv végrehajtása (`ELFOGADOK`). → {ok, uzenet, …} vagy {error}. Ha a végrehajtás elbukik, a
    javaslat függő marad (újra próbálható); ha sikerült, elfogadott, és a második koppintás nem hoz létre semmit."""
    r = keres(ref)
    if r is None:
        return {"error": f"nincs ilyen javaslat: {ref}"}
    if r["allapot"] != FUGGO:
        return {"error": f"{JEL}{r['szam']} már eldőlt ({'elfogadva' if r['allapot'] == ELFOGADVA else 'elvetve'})"}
    tipus = str((r.get("terv") or {}).get("tipus") or "")
    fv = ELFOGADOK.get(tipus)
    if fv is None:
        return {"error": f"a(z) {tipus!r} típusú javaslatnak nincs végrehajtója"}
    try:
        out = fv(r, ki=ki)
    except Exception as e:  # noqa: BLE001 — a végrehajtás hibája: a javaslat függő marad, a hiba kimondva
        logger.exception("javaslat %s: az elfogadás végrehajtása hibás", r["id"])
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}
    if not out or not out.get("ok"):
        return {"error": (out or {}).get("error") or "a végrehajtás nem sikerült"}
    if not tar().allapot_ir(r["id"], ELFOGADVA, {k: v for k, v in out.items() if k in ("recept", "uzenet", "mid")},
                            csak_fuggo=True):
        logger.warning("javaslat %s: közben már eldőlt — a végrehajtás megtörtént", r["id"])
    return out


def elfogadottak_torlese() -> int:
    """Az elfogadott sorok törlése (a feladat már él); az elvetett MARAD — az őrzi a tiltást."""
    return tar().torol_elfogadott()


# ══ 3. A VÉGREHAJTÓK (terv-típusonként) ════════════════════════════════════════════════════════════════════════

def _get_db():
    fv = _DEPS.get("get_db")
    if fv is None:
        raise RuntimeError("a javaslatok nincsenek bekötve (get_db)")
    return fv


def _tervrajz_elfogad(r: dict, *, ki: str) -> dict:
    import tervrajz
    t = r["terv"]
    return tervrajz.letrehoz(t.get("kulcs"), t.get("ertekek") or {}, get_db=_get_db(), ki=ki,
                             nev=str(t.get("nev") or ""))


def _ugynok_elfogad(r: dict, *, ki: str) -> dict:
    import feladat_ugynok
    t = r["terv"]
    from tervrajz import prompt_szures
    hiba = prompt_szures(str(t.get("feladat") or ""))
    if hiba:
        return {"error": hiba}
    out = feladat_ugynok.vegrehajt("indit", {"nev": t.get("nev"), "feladat": t.get("feladat"),
                                            "utemezes": t.get("utemezes") or "",
                                            "ertesites": t.get("ertesites") or ""}, get_db=_get_db(), ki=ki)
    if not out.get("ok"):
        return {"error": out.get("error") or "a feladat-ügynök nem jött létre"}
    return {"ok": True, "uzenet": out.get("uzenet") or f"„{t.get('nev')}” elindult.",
            "recept": feladat_ugynok.ELOTAG + feladat_ugynok.slug(str(t.get("nev") or ""))}


def _faber_elfogad(r: dict, *, ki: str) -> dict:
    """A Faber első kapuja (#3384): a jóváhagyott ötlet aláírva a Fabernek — innen árnyékban dolgozhat, BEÉPÍTÉS előtt
    újra kérdez ([Mehet]). A Faber-csomag a saját kezelőjét köti be (`elfogado_beallit("faber", fv)`); ez a tartalék."""
    import faber_relay
    t = r["terv"]
    tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
    szoveg = (f"[JÓVÁHAGYOTT ÖTLET — első kapu, {JEL}{r['szam']}] {t.get('mit_epit') or r['cim']}. Hiány: "
              f"{t.get('hiany') or '—'}. Létrafok: {t.get('letrafok') or '—'}. Árnyékban dolgozhatsz; beépítés előtt "
              f"kérdezz újra.")
    conn = _get_db()()
    try:
        mid = faber_relay.tovabbit(conn, tok, "szandek", faber_relay.szandek_adat(
            {"szandek": "kivansag", "szoveg": szoveg, "repo": t.get("repo") or "bridge", "kerelem": None,
             "forras": "faber_javaslat"}), _most().isoformat())
    finally:
        conn.close()
    if not mid:
        return {"error": "a Faber-relay nem érhető el (nincs bot-token)"}
    return {"ok": True, "mid": mid, "uzenet": f"Rendben, a Faber nekiállhat ({JEL}{r['szam']}): árnyékban dolgozik, "
                                              "és beépítés előtt újra megkérdez."}


_ALAP_ELFOGADOK: dict[str, Callable] = {"tervrajz": _tervrajz_elfogad, "ugynok": _ugynok_elfogad,
                                        "faber": _faber_elfogad}
ELFOGADOK: dict[str, Callable] = dict(_ALAP_ELFOGADOK)


def elfogado_beallit(tipus: str, fv: Callable) -> None:
    """Egy terv-típus végrehajtója (pl. a Faber-csomag: `elfogado_beallit("faber", fv)`, `fv(rekord, ki=…)` →
    {ok, uzenet} vagy {error})."""
    ELFOGADOK[str(tipus)] = fv


#: egy terv-típus elvetéskori teendője (`fv(rekord, ki=…)`, a visszatérési értéke nem számít) — pl. a Faber első
#: kapujának „Nem kell”-je a Fabernek is szól (egyesítés, 12-02)
ELVETOK: dict[str, Callable] = {}


def elveto_beallit(tipus: str, fv: Callable) -> None:
    ELVETOK[str(tipus)] = fv


# ══ 4. A KEZDEMÉNYEZÉS: katalógus, bekötött fiók, skill-tervrajz ═════════════════════════════════════════════════
# Előbb ADAT (a Bridge saját tábláiból, kóddal), aztán determinisztikus döntés (van-e elég adat, fut-e már ilyen) —
# modellhívás a kezdeményezésben nincs.

#: A Hermes `suggestion_catalog`-ja a mi világunkra, az ajánlási szabállyal. `adat`: melyik mérés kell hozzá (ha a
#: mérés üres, a javaslat NEM jön — adat nélkül nincs javaslat); `perc`: a kézi ráfordítás futásonként (FELTEVÉS,
#: kimondva a kártyán); `cel`: egy mondat.
KATALOGUS: list[dict] = [
    {"kulcs": "katalogus:reggeli-osszefoglalo", "tervrajz": "reggeli-osszefoglalo",
     "ertekek": {"time": "07:00", "recurrence": "weekdays"}, "forras": "katalogus", "fiok": (),
     "adat": "level_naptar", "perc": 10,
     "cel": "Hétköznap 7:00-kor egy üzenetben a napod: naptár, válaszra váró levél, időjárás, hírek."},
    {"kulcs": "fiok:gmail:fontos-level", "tervrajz": "fontos-level", "ertekek": {"interval_min": "60"},
     "forras": "fiok", "fiok": ("gmail",), "adat": "levelek", "perc": 2, "figyelo": True,
     "cel": "Csak a tényleg fontos levélről szólok, hírlevélről soha; csak új levélnél fut (figyelő)."},
    {"kulcs": "katalogus:heti-attekintes", "tervrajz": "heti-attekintes",
     "ertekek": {"time": "18:00", "day": "sunday"}, "forras": "katalogus", "fiok": (), "adat": "level_naptar",
     "perc": 30, "cel": "Vasárnap 18:00-kor a hét mérlege és a jövő heti terv egy üzenetben."},
    {"kulcs": "fiok:naptar:esti-lezaras", "tervrajz": "esti-lezaras", "ertekek": {"time": "21:00"},
     "forras": "fiok", "fiok": ("naptar",), "adat": "naptar", "perc": 5,
     "cel": "Este 21:00-kor a holnapi naptár és amire ma este készülni kell."},
    {"kulcs": "fiok:echolot:hirosszefoglalo", "tervrajz": "hirosszefoglalo",
     "ertekek": {"topic": "a magyar gazdaság és közélet", "time": "18:00", "recurrence": "weekdays"},
     "forras": "fiok", "fiok": ("echolot",), "adat": "hir_kerdes", "perc": 10,
     "cel": "Hétköznap 18:00-kor a nap új fejleményei egy témáról, csak az új, forrással."},
]
MERES_NAP = 7
HIR_KERDES_NAP, HIR_KERDES_MIN = 30, 3


def _szam(conn, sql: str, params: tuple) -> int:
    try:
        r = conn.execute(sql, params).fetchone()
        return int((r[0] if r is not None else 0) or 0)
    except Exception as e:  # noqa: BLE001 — régi DB / hiányzó tábla: nincs adat
        logger.warning("javaslat: a mérés nem futott (%s): %s", sql[:60], e)
        return 0


def meres_adat(fajta: str, *, get_db: Callable | None = None, most: datetime | None = None) -> tuple[str, int] | None:
    """A javaslat ADATA a Bridge saját tábláiból (kód, modell nélkül). → (a mondat a számmal, a szám), vagy None, ha
    nincs elég adat (akkor a javaslat nem jön). A levél és a naptár a capture-daemon soraiból (`messages`), a
    hír-kérdés a Kommandant üzeneteiből."""
    get_db = get_db or _DEPS.get("get_db")
    if get_db is None:
        return None
    from datetime import timedelta
    most = most or _most()
    tol = (most - timedelta(days=MERES_NAP)).isoformat()
    conn = get_db()
    try:
        level = naptar = 0
        if fajta in ("levelek", "level_naptar"):
            level = _szam(conn, "SELECT COUNT(*) FROM messages WHERE sender = 'capture-daemon' AND subject LIKE ? "
                                "AND timestamp >= ?", ("📧%", tol))
        if fajta in ("naptar", "level_naptar"):
            naptar = _szam(conn, "SELECT COUNT(DISTINCT subject) FROM messages WHERE sender = 'capture-daemon' AND "
                                 "subject LIKE ? AND timestamp >= ?", ("📅%", tol))
        if fajta == "levelek":
            return (f"az elmúlt {MERES_NAP} napban {level} levél jött a postafiókodba", level) if level else None
        if fajta == "naptar":
            return (f"az elmúlt {MERES_NAP} napban {naptar} naptár-esemény volt", naptar) if naptar else None
        if fajta == "level_naptar":
            if not (level or naptar):
                return None
            return f"az elmúlt {MERES_NAP} napban {level} levél és {naptar} naptár-esemény", level + naptar
        if fajta == "hir_kerdes":
            tol30 = (most - timedelta(days=HIR_KERDES_NAP)).isoformat()
            n = _szam(conn, "SELECT COUNT(*) FROM messages WHERE sender = 'kommandant' AND recipient = 'bridge' AND "
                            "timestamp >= ? AND (lower(message) LIKE '%hír%' OR lower(message) LIKE '%hirek%' OR "
                            "lower(message) LIKE '%echolot%')", (tol30,))
            return ((f"az elmúlt {HIR_KERDES_NAP} napban {n} alkalommal kérdeztél hírt", n)
                    if n >= HIR_KERDES_MIN else None)
        return None
    finally:
        conn.close()


def futas_koltes(get_db: Callable | None = None) -> tuple[float, str]:
    """Egy feladat-ügynök futás költsége: a Claude-modellű ügynökök MÉRT átlaga (legalább 5 futásból), különben a
    futás kerete mint FELSŐ HATÁR. → (USD, a szám eredete)."""
    import feladat_ugynok
    get_db = get_db or _DEPS.get("get_db")
    usd = futas = 0.0
    if get_db is not None:
        conn = get_db()
        try:
            for u in feladat_ugynok.lista(conn):
                if feladat_ugynok.sf_modell(u.get("modell") or ""):
                    continue
                k = u.get("koltes") or {}
                usd += float(k.get("osszes_usd") or 0.0)
                futas += float(k.get("futasok") or 0)
        except Exception as e:  # noqa: BLE001
            logger.warning("javaslat: a feladat-ügynökök költése nem olvasható: %s", e)
        finally:
            conn.close()
    if futas >= 5:
        return usd / futas, f"a Claude-ügynökeid mért átlaga ({int(futas)} futásból)"
    return feladat_ugynok.KERET_FUTAS_ALAP, "a futás kerete, felső határ"


def heti_futas(cron: str, most: datetime | None = None) -> int:
    """Hányszor fut egy hét alatt (a cron-rend slot-számolójával)."""
    import cron_rend
    from datetime import timedelta
    most = most or _most()
    z = cron_rend.zona(None)
    elso = cron_rend.kovetkezo_slot(cron, most, z)
    if elso is None:
        return 0
    return cron_rend.kimaradt_szam(cron, elso, most + timedelta(days=7), z)


def meres(e: dict, cron: str, *, get_db: Callable | None = None, most: datetime | None = None) -> dict | None:
    """Egy katalógus-elem mérése az ajánlási szabály szerint → {cel, adat, netto, etalon, felteves}, vagy None, ha
    nincs adat (akkor nincs javaslat)."""
    mert = meres_adat(e["adat"], get_db=get_db, most=most)
    if not mert:
        return None
    adat, szam = mert
    usd, eredet = futas_koltes(get_db)
    het = heti_futas(cron, most)
    if e.get("figyelo"):
        # a figyelő csak változáskor indítja az ügynököt: hetente legfeljebb annyi futás, ahány új tétel jött (mérve)
        het = min(het, max(1, szam))
    perc = int(e["perc"])
    netto = (f"~{perc * het} perc megtakarítás hetente ({het} futás"
             + (", csak változáskor" if e.get("figyelo") else "") + f"), költség legfeljebb {usd * het:.2f} $/hét "
             f"({usd:.2f} $/futás: {eredet}); beállítás: egy koppintás")
    return {"cel": e["cel"], "adat": adat[0].upper() + adat[1:] + ".", "netto": netto + ".",
            "etalon": f"Kézzel csinálod: 0 $, ~{perc} perc alkalmanként.",
            "felteves": f"A kézi ráfordítás ~{perc} perc alkalmanként (nem mért)."}


def fiokok() -> set[str]:
    """A bekötött fiókok: a bekötés adja (`beallit(fiokok=…)`); alapból a környezetből (Google-token → Gmail és
    Naptár, ECHOLOT_URL → Echolot) — hálózat nélkül."""
    fv = _DEPS.get("fiokok")
    if fv is not None:
        try:
            return set(fv())
        except Exception as e:  # noqa: BLE001
            logger.warning("javaslat: a fiókok nem olvashatók: %s", e)
            return set()
    import os
    ki = set()
    if os.environ.get("GOOGLE_TOKEN_JSON"):
        ki |= {"gmail", "naptar"}
    if os.environ.get("ECHOLOT_URL"):
        ki.add("echolot")
    return ki


def _meglevo_nevek() -> tuple[set[str], set[str]]:
    """(aktív receptnevek, feladat-ügynökök nevei kisbetűvel) — hogy ne ajánljunk olyat, ami már fut."""
    get_db = _DEPS.get("get_db")
    if get_db is None:
        return set(), set()
    import feladat_ugynok
    conn = get_db()
    try:
        receptek = {r["name"] for r in conn.execute(
            "SELECT name FROM pyramid_recipes WHERE cron_enabled = 1 AND enabled = 1").fetchall()}
        ugynokok = {str(u.get("nev") or "").lower() for u in feladat_ugynok.lista(conn)}
        return receptek, ugynokok
    except Exception as e:  # noqa: BLE001
        logger.warning("javaslat: a meglévő automatizmusok nem olvashatók: %s", e)
        return set(), set()
    finally:
        conn.close()


def katalogus_magvetes(*, kulcsok: list[str] | None = None, most: datetime | None = None) -> list[dict]:
    """A katalógus és a bekötött fiókok javaslatai (idempotens: a tár a dedup-kulcson és a plafonon kiszűr). Ami már
    fut (a régi recept, vagy azonos nevű ügynök), azt nem ajánlja; amihez nincs adat, azt sem. → az új javaslatok."""
    import tervrajz
    van_fiok = fiokok()
    receptek, ugynokok = _meglevo_nevek()
    kesz = []
    for e in KATALOGUS:
        if kulcsok is not None and e["kulcs"] not in kulcsok:
            continue
        if any(f not in van_fiok for f in e["fiok"]):
            continue
        b = tervrajz.tervrajz(e["tervrajz"])
        if b is None or b.title.lower() in ugynokok or set(tervrajz.MEGLEVO.get(b.key, ())) & receptek:
            continue
        try:
            spec = tervrajz.kitolt(b.key, e["ertekek"])
            m = meres(e, spec["schedule"], most=most)
        except Exception as ex:  # noqa: BLE001 — egy rossz katalógus-elem ne vigye el a többit
            logger.warning("javaslat: a(z) %s katalógus-elem nem mérhető: %s", e["kulcs"], ex)
            continue
        if m is None:
            logger.info("javaslat: a(z) %s kimarad — nincs hozzá adat (ajánlási szabály)", e["kulcs"])
            continue
        leiras = f"{m['cel']} Ütemezés: {tervrajz.utemezes_szoveg(spec['schedule'])}."
        rec = javaslat_felvesz(forras=e["forras"], cim=b.title, leiras=leiras,
                               terv={"tipus": "tervrajz", "kulcs": b.key, "ertekek": dict(e["ertekek"]), "meres": m},
                               dedup_kulcs=e["kulcs"])
        if rec is not None:
            kesz.append(rec)
    return kesz


#: a skill használati számlálója (a skill-gépezet, 1. hullám: `tools/skill_usage.py` átvétele) — `fv(skill) → int`.
#: Nélküle a skill-tervrajzból NINCS javaslat (adat nélkül nincs javaslat).
_SKILL_HASZNALAT: dict[str, Callable] = {}


def skill_hasznalat_beallit(fv: Callable[[str], int]) -> None:
    _SKILL_HASZNALAT["fv"] = fv


def skill_magvetes() -> list[dict]:
    """A skillek tervrajz-blokkjaiból javaslat — csak használati adattal (a skill legalább 3-szor futott), soha nem
    ütemez magától."""
    import tervrajz
    fv = _SKILL_HASZNALAT.get("fv")
    if fv is None:
        return []
    kesz = []
    for spec in tervrajz.skill_tervrajzok():
        terv = tervrajz.skill_spec(spec)
        if terv is None:
            continue
        try:
            n = int(fv(spec.skill_name) or 0)
        except Exception:  # noqa: BLE001
            n = 0
        if n < 3:
            continue
        usd, eredet = futas_koltes()
        het = heti_futas(terv["utemezes"])
        terv["meres"] = {"cel": f"A(z) „{spec.skill_name}” skill ütemezve fut: "
                                f"{tervrajz.utemezes_szoveg(terv['utemezes'])}.",
                         "adat": f"A skillt eddig {n} alkalommal futtattad kézzel.",
                         "netto": f"{het} futás hetente, költség legfeljebb {usd * het:.2f} $/hét ({eredet}).",
                         "etalon": "Kézzel indítod, amikor eszedbe jut: 0 $."}
        rec = javaslat_felvesz(forras="tervrajz", cim=f"„{spec.skill_name}” ütemezve", leiras=terv["meres"]["cel"],
                               terv=terv, dedup_kulcs=f"tervrajz:{spec.skill_name}:{terv['utemezes']}")
        if rec is not None:
            kesz.append(rec)
    return kesz


def kezdemenyez(*, most: datetime | None = None) -> list[dict]:
    """A napi kezdeményezés: katalógus + bekötött fiók + skill-tervrajz. → az ÚJ javaslatok (a függő plafonig)."""
    return katalogus_magvetes(most=most) + skill_magvetes()


# ══ 5. FELÜLET: kártya, Telegram-gomb, szóbeli válasz, kabin ════════════════════════════════════════════════════

_GOMB = re.compile(r"^jav:([ev]):([0-9a-f]{12}):([0-9a-f]{10})$")


def _kulcs(token: str) -> bytes | None:
    return hashlib.sha256(("javaslat:" + token).encode()).digest() if token else None


def _alair(k: bytes, akcio: str, jid: str) -> str:
    return hmac.new(k, f"{akcio}:{jid}".encode(), hashlib.sha256).hexdigest()[:10]


def gomb_adat(akcio: str, jid: str, token: str) -> str:
    k = _kulcs(token)
    if not k:
        raise ValueError("nincs bot-token a gomb aláírásához")
    return f"jav:{akcio}:{jid}:{_alair(k, akcio, jid)}"


def gomb_e(adat: str) -> bool:
    return bool(_GOMB.match(str(adat or "")))


def kartya(r: dict, token: str) -> tuple[str, list[dict]]:
    """A Telegram-kártya (HTML) és a két gomb."""
    sorok = "\n".join(f"<b>{c}:</b> {html.escape(t)}" for c, t in meres_sorok((r.get("terv") or {}).get("meres")))
    szoveg = (f"💡 <b>Javaslat {JEL}{r['szam']}: {html.escape(r['cim'])}</b>\n\n{sorok}\n\n"
              f"<i>Forrás: {FORRAS_NEV.get(r['forras'], r['forras'])}. Szóban is: „{JEL}{r['szam']} kérem” / "
              f"„{JEL}{r['szam']} nem kell”. Amit elvetsz, nem jön újra.</i>")
    return szoveg, [{"text": "✅ Kérem", "callback_data": gomb_adat("e", r["id"], token)},
                    {"text": "✖ Nem kell", "callback_data": gomb_adat("v", r["id"], token)}]


def gomb_kezel(adat: str, *, token: str, ki: str = "kommandant") -> str:
    """Egy gombnyomás. Az aláírás a bot-tokenből; hamis aláírásra semmi nem történik. → a válasz szövege."""
    m = _GOMB.match(str(adat or ""))
    k = _kulcs(token)
    if not m or not k or not hmac.compare_digest(_alair(k, m.group(1), m.group(2)), m.group(3)):
        return "Ismeretlen vagy hamis javaslat-gomb — nem tettem semmit."
    return dont(m.group(2), "elfogad" if m.group(1) == "e" else "elvet", ki=ki).get("uzenet") or ""


def kabin_link() -> str:
    """A kabin címe (a válasz innen visz tovább: minden gomb vigyen valahova)."""
    import os
    alap = (os.environ.get("BRIDGE_PUBLIC_URL") or "").strip().rstrip("/")
    if not alap and os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        alap = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().strip("/")
    return f"{alap}/app/" if alap else "/app/"


def dont(ref, muvelet: str, *, ki: str = "kommandant") -> dict:
    """A kabin és a gomb közös útja: `elfogad` / `elvet`. → {ok, uzenet} vagy {hiba, uzenet}."""
    r = keres(ref)
    if r is None:
        return {"hiba": "nincs ilyen javaslat", "uzenet": "Nincs ilyen javaslat."}
    if muvelet == "elvet":
        if elvet(r["id"], ki=ki):
            return {"ok": True, "uzenet": f"Rendben, {JEL}{r['szam']} („{r['cim']}”) nem kell — nem ajánlom újra. "
                                          f"A többi javaslat: {kabin_link()}"}
        return {"hiba": "már eldőlt", "uzenet": f"{JEL}{r['szam']} már eldőlt."}
    if muvelet == "elfogad":
        out = elfogad(r["id"], ki=ki)
        if out.get("ok"):
            return {"ok": True, "uzenet": (out.get("uzenet") or f"{JEL}{r['szam']} elfogadva.")
                    + f" A kabinban: {kabin_link()}"}
        return {"hiba": out.get("error"), "uzenet": f"{JEL}{r['szam']}: nem sikerült — {out.get('error')}"}
    return {"hiba": f"ismeretlen művelet: {muvelet}", "uzenet": "Ismeretlen művelet."}


_IGEN = re.compile(r"^(kerem|kerjuk|igen|mehet|elfogad\w*|johet|csinald|jo|ok[e]?|legyen)\b")
_NEM = re.compile(r"^(nem\s+kell|nem|elvet\w*|ne|megse|torold|dobd)\b")
_SZOBELI = re.compile(r"#\s?j\s?(\d+)\s*[:,.-]?\s*(.*)$", re.IGNORECASE)
_LISTA = re.compile(r"^\W*(milyen\s+|mutasd\s+a\s+|vannak\s+)?(automatizmus[- ]?)?javaslat(ok|aid|aim)?"
                    r"(\s+vannak)?\W*$")


def _ekezet_nelkul(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).lower()


def lista_szoveg() -> str:
    f = fuggok()
    if not f:
        return "Nincs függő automatizmus-javaslat."
    return "Függő javaslatok:\n" + "\n".join(f"• {JEL}{r['szam']} {r['cim']} — {r['leiras'][:160]}" for r in f) + \
        f"\n\nSzóban: „{JEL}<szám> kérem” / „{JEL}<szám> nem kell”."


def szobeli_szandek(szoveg: str) -> str | None:
    """A szóbeli javaslat-válasz felismerése, MELLÉKHATÁS NÉLKÜL (a `szandekok` jegyzéke és a próbák ezt hívják):
    "elfogad" | "elvet" | "lista" | None."""
    t = str(szoveg or "").strip()
    m = _SZOBELI.search(t) if t else None
    if m:
        maradek = _ekezet_nelkul(m.group(2)).strip()
        if _NEM.match(maradek):
            return "elvet"
        return "elfogad" if (_IGEN.match(maradek) or not maradek) else None
    return "lista" if t and _LISTA.match(_ekezet_nelkul(t)) else None


def szobeli(szoveg: str, *, ki: str = "kommandant") -> str | None:
    """„#J3 kérem”, „#J3 nem kell”, „javaslatok?” — LLM nélkül. Ami nem ilyen: None (a Feldwebel rendes köre)."""
    t = str(szoveg or "").strip()
    if not t:
        return None
    m = _SZOBELI.search(t)
    if m:
        maradek = _ekezet_nelkul(m.group(2)).strip()
        if _NEM.match(maradek):
            return dont(m.group(1), "elvet", ki=ki)["uzenet"]
        if _IGEN.match(maradek) or not maradek:
            return dont(m.group(1), "elfogad", ki=ki)["uzenet"]
        return None
    if _LISTA.match(_ekezet_nelkul(t)):
        return lista_szoveg()
    return None


def _kifele(r: dict) -> dict:
    d = r.get("letrehozva")
    return {"id": r["id"], "szam": r["szam"], "jel": f"{JEL}{r['szam']}", "cim": r["cim"], "leiras": r["leiras"],
            "forras": r["forras"], "forras_nev": FORRAS_NEV.get(r["forras"], r["forras"]), "allapot": r["allapot"],
            "tipus": (r.get("terv") or {}).get("tipus"),
            "meres": [{"cim": c, "szoveg": t} for c, t in meres_sorok((r.get("terv") or {}).get("meres"))],
            "letrehozva": d.isoformat() if isinstance(d, datetime) else d}


def kabin_allapot() -> dict:
    """A kabin „Javaslatok” kártyája: a függők (Kérem / Nem kell), és hány dőlt el eddig."""
    mind = osszes()
    return {"fuggo": [_kifele(r) for r in mind if r["allapot"] == FUGGO],
            "elfogadva": sum(1 for r in mind if r["allapot"] == ELFOGADVA),
            "elvetve": sum(1 for r in mind if r["allapot"] == ELVETVE), "pg": van()}
