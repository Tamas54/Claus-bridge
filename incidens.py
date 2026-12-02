# Forrás: hermes-agent cron/incidents.py + cron/missed_runs.py + cron/inbox.py @ 90f5ed2 (MIT) — Postgres-tár (pgtar) a SQLite helyett, magyar állapotnevek, a futásnapló „kimaradt ×N” sora, a postaláda a Bridge messages-tábláján.
"""INCIDENS (2026-12-02, Hermes 3. hullám) — a hibák incidensbe csoportosítva, nyugtázással; a futásnapló a kimaradt
futással; a kész futás postaládája.

MIÉRT
-----
A Bridge hibajelei ma egyenként csörögnek: az ütemezett recept HIBÁS FUTÁS-a minden reggel ugyanazzal a szöveggel jön,
az önjavítás és a HOPSZ a saját 24 órás / 7 napos tiltásával dolgozik, a DELPHOI üres heti köre (11-30: 0/12
ledger-sor, mert a SiliconFlow 402-t adott) Telegram-mondat, amit semmi nem köt a múlt heti ugyanilyenhez. A Hermes
`cron/incidents.py` mintája: a hiba INCIDENS (feladat + hibaaláírás); ugyanaz a feladat ugyanazzal a (normalizált)
hibával UGYANAZ az incidens, és amit a Kommandant nyugtázott, az nem csörög újra, amíg a hiba szövege nem változik.

HOGYAN (a Hermes szerint, szó szerint ahol lehet)
------------------------------------------------
* ALÁÍRÁS: a hibaszöveg kisbetűs, egyterű változata; a mért időtartam („600s után”, „12,5 mp”) maszkolva — futásról
  futásra más, ugyanarra a hibára; a státuszkód és más szám számít. Az első 200 karakterből sha256, 12 jegy.
* ÉLETCIKLUS: `eszlelt` → `riasztva` → `megoldva` (a feladat utána jól futott, magától) / `lezarva` (a Kommandant
  nyugtázta). Csak a `lezarva` végleges; a `megoldva` ugyanazzal a hibával újra `eszlelt` lesz, és újra szól.
* A RIASZTÁS DÖNTÉSE (`riasszon`): lezárt aláírásra NEM; új vagy újranyílt incidensre IGEN; a már riasztottra az
  `INCIDENS_ISMETLES_ORA` (alap 0 = minden alkalommal, mint ma) dönt — a Hermes `failure_repeat_alert_hours`-a.
* NEM DUPLIKÁL: az önjavítás Faber-kérelme, a HOPSZ kívánsága, a recept-egészség kihagyás-sora marad, ahol volt;
  az incidens a CSOPORTOSÍTÁS és a NYUGTÁZÁS. A hívó (cron, DELPHOI, önjavítás) az üzenete ELŐTT kérdez.
* ÜRES FUTÁS (`ures_futas`): a „sikeres, de üres kimenet” is incidens (`hibafajta = ures`) — a DELPHOI 0/12-je, a
  recept üres tartalma.
* FUTÁSNAPLÓ (`cron_futas`): futásonként egy sor (kesz / hiba / ures / nincs_valtozas / kimaradt). A kimaradt
  futások EGY sorban: „kimaradt ×N” (a Hermes `missed_runs`: soha ne tűnjön el egy slot csendben).
* POSTALÁDA (`postaladaba`): a kész futás a Bridge `messages` táblájába (küldő `cron:<feladat>`, címzett
  `kommandant`, olvasatlan) — a kabin postaládájában jelenik meg, a meglévő csatornán. A sor a SiliconFlow-ügynökök
  kontextusából kizárt (`futar_kliens.SF_KIZARAS_SQL`): levelet, naptárt hordozhat. A cron a műszerfalra kért
  (`cron_delivery = dashboard`) recept futását háttérben kivárja (`postalada_hatter`) — eddig ezek csendben értek véget.

TÁR: Postgres (`pgtar`), két új tábla (`cron_incidens`, `cron_futas`) — a `pgtar.sema` magától létrehozza. DSN nélkül
és teszt alatt memória-tár ugyanazzal a felülettel (`van()` hamis — kimondva).

KAPCSOLÓ: `INCIDENS` (alap: be). `ki` → a `riasszon` mindig igaz és semmit nem ír (a régi viselkedés, pontosan).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable

import pgtar

logger = logging.getLogger("incidens")

# ``megoldva``: a feladat utána jól futott (magától); ``lezarva``: a Kommandant nyugtázta, és csendet kér. Csak a
# ``lezarva`` végleges; a megoldott hiba ismétlődése újranyitja.
ALLAPOTOK = ("eszlelt", "riasztva", "megoldva", "lezarva")
_HIBAFAJTA_SORREND = (
    ("rate_limit", (r"\b429\b", "rate limit", "usage limit", "quota", "kvota")),
    ("timeout", ("timeout", "timed out", "idotullepes", "tetlenseg")),
    ("auth", (r"\b401\b", "unauthorized", "authentication", "auth", "invalid_grant")),
    ("penz", (r"\b402\b", "insufficient", "egyenleg", "keret elfogyott")),
    ("delivery", ("delivery", "deliver", "delivering", "kezbesit")),
    ("config", ("config", "configuration", "validation")),
    ("script", ("script", "no_agent", "szkript")),
    ("agent", ("agent", "model", "provider", "inference", "modell")),
)
MAX_HIBA_KAR = 500
_MAX_ALAIRAS_KAR = 200
# A mért időtartam („idle for 603s”, „retry in 12.5 seconds”, „600 mp után”) futásról futásra más ugyanarra a hibára,
# ezért az aláírásból maszkolva. A státuszkód és más szám számít.
_IDOTARTAM_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:ms|s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|mp|perc|percig|ora|oras|orat)\b"
)
FUTAS_ALLAPOTOK = ("kesz", "hiba", "ures", "nincs_valtozas", "kimaradt", "kihagyva")
POSTALADA_ELOTAG = "cron:"
POSTALADA_MAX = 3_800

_KI = ("0", "ki", "off", "false", "nem", "no")


def bekapcsolva() -> bool:
    return (os.environ.get("INCIDENS") or "").strip().lower() not in _KI


def ismetles_s() -> float:
    """A már riasztott incidens ennyi idő után szól újra (INCIDENS_ISMETLES_ORA; alap 0 = minden alkalommal)."""
    try:
        return max(0.0, float((os.environ.get("INCIDENS_ISMETLES_ORA") or "0").strip()) * 3600)
    except ValueError:
        return 0.0


def _most() -> datetime:
    return datetime.now(timezone.utc)


def _ekezet_nelkul(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


# ══ 1. ALÁÍRÁS ÉS OSZTÁLYOZÁS (a Hermes szerint) ════════════════════════════════════════════════════════════════

def _normalizal(hiba: str) -> str:
    """Szóköz-egységesítés és kisbetű az aláírás előtt (dedup-normalizálás)."""
    return re.sub(r"\s+", " ", str(hiba or "")).strip().lower()


def _kitakar(hiba: str) -> str:
    """Titok ki (a HOPSZ kitakarója — kulcs, token, e-mail), aztán hosszkorlát. Sosem dob."""
    szoveg = str(hiba or "")
    try:
        import hopsz
        szoveg = hopsz.kitakar(szoveg)
    except Exception:  # noqa: BLE001
        pass
    return szoveg[:MAX_HIBA_KAR]


def alairas(feladat: str, hiba: str) -> str:
    """Dedup-kulcs: ugyanarra a feladatra és ugyanarra a normalizált hiba-előtagra azonos."""
    norm = _IDOTARTAM_RE.sub("#s", _ekezet_nelkul(_normalizal(hiba)))[:_MAX_ALAIRAS_KAR]
    return hashlib.sha256(str(feladat).encode() + norm.encode()).hexdigest()[:12]


def incidens_id(feladat: str, sig: str) -> str:
    return f"{re.sub(r'[^0-9A-Za-z]', '', str(feladat))[:6]}_{sig}"


def hibafajta(hiba: str) -> str:
    """A hiba fajtája a szövegéből (kulcsszavak); az alap `ismeretlen`."""
    szoveg = _ekezet_nelkul(_normalizal(hiba))
    if not szoveg:
        return "ismeretlen"
    for fajta, mintak in _HIBAFAJTA_SORREND:
        for minta in mintak:
            if minta.startswith("\\b") and minta.endswith("\\b"):
                if re.search(minta, szoveg):
                    return fajta
            elif minta in szoveg:
                return fajta
    return "ismeretlen"


# ══ 2. A TÁR (Postgres; teszt alatt és DSN nélkül memória) ═════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS cron_incidens (
    id         text PRIMARY KEY,
    feladat    text NOT NULL,
    alairas    text NOT NULL,
    allapot    text NOT NULL,
    hibafajta  text NOT NULL DEFAULT 'ismeretlen',
    forras     text NOT NULL DEFAULT '',
    elso       timestamptz NOT NULL,
    utolso     timestamptz NOT NULL,
    darab      integer NOT NULL DEFAULT 1,
    nyugtazva  timestamptz,
    riasztva   timestamptz,
    lezarva    timestamptz,
    hiba       text NOT NULL
);
CREATE INDEX IF NOT EXISTS cron_incidens_feladat ON cron_incidens (feladat);
CREATE INDEX IF NOT EXISTS cron_incidens_allapot ON cron_incidens (allapot);
CREATE TABLE IF NOT EXISTS cron_futas (
    id           bigserial PRIMARY KEY,
    feladat      text NOT NULL,
    allapot      text NOT NULL,
    utemezett    timestamptz,
    ido          timestamptz NOT NULL DEFAULT now(),
    darab        integer NOT NULL DEFAULT 1,
    reszlet      text NOT NULL DEFAULT '',
    modell_hivas integer NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS cron_futas_feladat ON cron_futas (feladat, ido DESC);
"""
_INC_MEZOK = ("id", "feladat", "alairas", "allapot", "hibafajta", "forras", "elso", "utolso", "darab", "nyugtazva",
              "riasztva", "lezarva", "hiba")


class MemTar:
    """A Postgres-tár memória-párja (teszt, DSN nélküli futás)."""
    pg = False

    def __init__(self):
        self.inc: dict[str, dict] = {}
        self.futas: list[dict] = []
        self._zar = threading.RLock()
        self._id = 0

    @contextmanager
    def tr(self):
        with self._zar:
            yield self

    def olvas(self, iid: str) -> dict | None:
        r = self.inc.get(iid)
        return dict(r) if r else None

    def ir(self, rec: dict) -> None:
        self.inc[rec["id"]] = dict(rec)

    def lista(self, allapot: str | None = None, feladat: str | None = None) -> list[dict]:
        sorok = [dict(r) for r in self.inc.values() if (allapot is None or r["allapot"] == allapot)
                 and (feladat is None or r["feladat"] == feladat)]
        return sorted(sorok, key=lambda r: (r["utolso"], r["id"]), reverse=True)

    def futas_ir(self, rec: dict) -> int:
        with self._zar:
            self._id += 1
            self.futas.append({**rec, "id": self._id})
            return self._id

    def futas_lista(self, feladat: str | None = None, limit: int = 50) -> list[dict]:
        sorok = [dict(r) for r in self.futas if feladat is None or r["feladat"] == feladat]
        return sorted(sorok, key=lambda r: (r["ido"], r["id"]), reverse=True)[:limit]


class _PgTr:
    def __init__(self, k):
        self.k = k

    def olvas(self, iid: str) -> dict | None:
        r = self.k.execute("SELECT * FROM cron_incidens WHERE id = %s FOR UPDATE", [iid]).fetchone()
        return dict(r) if r else None

    def ir(self, rec: dict) -> None:
        mezok = ", ".join(_INC_MEZOK)
        hely = ", ".join(["%s"] * len(_INC_MEZOK))
        frissit = ", ".join(f"{m} = EXCLUDED.{m}" for m in _INC_MEZOK if m != "id")
        self.k.execute(f"INSERT INTO cron_incidens ({mezok}) VALUES ({hely}) ON CONFLICT (id) DO UPDATE SET {frissit}",
                       [rec.get(m) for m in _INC_MEZOK])

    def lista(self, allapot: str | None = None, feladat: str | None = None) -> list[dict]:
        felt, p = [], []
        if allapot is not None:
            felt.append("allapot = %s")
            p.append(allapot)
        if feladat is not None:
            felt.append("feladat = %s")
            p.append(feladat)
        where = (" WHERE " + " AND ".join(felt)) if felt else ""
        return [dict(r) for r in self.k.execute(f"SELECT * FROM cron_incidens{where} ORDER BY utolso DESC, id DESC "
                                                f"LIMIT 500", p).fetchall()]


class PgTar:
    pg = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    @contextmanager
    def tr(self):
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "cron_incidens", SEMA)
            k.execute("SELECT pg_advisory_xact_lock(hashtext('cron_incidens'))")
            yield _PgTr(k)

    def lista(self, allapot: str | None = None, feladat: str | None = None) -> list[dict]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "cron_incidens", SEMA)
            return _PgTr(k).lista(allapot, feladat)

    def futas_ir(self, rec: dict) -> int:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "cron_incidens", SEMA)
            r = k.execute("INSERT INTO cron_futas (feladat, allapot, utemezett, ido, darab, reszlet, modell_hivas) "
                          "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                          [rec["feladat"], rec["allapot"], rec.get("utemezett"), rec["ido"], rec.get("darab", 1),
                           rec.get("reszlet", ""), rec.get("modell_hivas", 0)]).fetchone()
            return int(r["id"])

    def futas_lista(self, feladat: str | None = None, limit: int = 50) -> list[dict]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "cron_incidens", SEMA)
            if feladat is None:
                sorok = k.execute("SELECT * FROM cron_futas ORDER BY ido DESC, id DESC LIMIT %s", [limit]).fetchall()
            else:
                sorok = k.execute("SELECT * FROM cron_futas WHERE feladat = %s ORDER BY ido DESC, id DESC LIMIT %s",
                                  [feladat, limit]).fetchall()
            return [dict(r) for r in sorok]


_MEM = MemTar()
_TAR: dict[str, Any] = {}


def tar():
    """A folyamat tára: Postgres, ha van; különben memória (újraindulásig él — kimondva a `van()`-nal)."""
    if "kenyszer" in _TAR:
        return _TAR["kenyszer"]
    return PgTar() if pgtar.van() else _MEM


def van() -> bool:
    return bool(getattr(tar(), "pg", False))


def _teszt_tar(t=None) -> MemTar:
    """Teszthez: friss memória-tár (vagy a megadott)."""
    t = t if t is not None else MemTar()
    _TAR["kenyszer"] = t
    return t


def _alaphelyzet() -> None:
    _TAR.clear()
    global _MEM
    _MEM = MemTar()


# ══ 3. INCIDENSEK ══════════════════════════════════════════════════════════════════════════════════════════════

def felvesz(feladat: str, hiba: str, *, forras: str = "", fajta: str | None = None,
            most: datetime | None = None) -> tuple[str, bool, dict]:
    """Az incidens felvétele vagy frissítése → (id, uj_e, rekord). A meglévő sor `utolso`/`hiba`/`hibafajta`/`darab`
    frissül, az állapota marad — a `lezarva` lezárva marad, a `megoldva` (a feladat helyreállt, aztán ugyanúgy
    elromlott) újra `eszlelt`, és újra szól. Más hibaszöveg új incidens."""
    feladat = str(feladat or "")
    sig = alairas(feladat, hiba)
    iid = incidens_id(feladat, sig)
    most = most or _most()
    fajta = fajta or hibafajta(hiba)
    with tar().tr() as t:
        r = t.olvas(iid)
        if r is not None:
            ujranyilt = r["allapot"] == "megoldva"
            r.update(utolso=most, hiba=_kitakar(hiba), hibafajta=fajta, darab=int(r.get("darab") or 0) + 1,
                     forras=forras or r.get("forras") or "")
            if ujranyilt:
                r.update(allapot="eszlelt", riasztva=None, lezarva=None)
            t.ir(r)
            return iid, ujranyilt, r
        r = {"id": iid, "feladat": feladat, "alairas": sig, "allapot": "eszlelt", "hibafajta": fajta,
             "forras": forras or "", "elso": most, "utolso": most, "darab": 1, "nyugtazva": None, "riasztva": None,
             "lezarva": None, "hiba": _kitakar(hiba)}
        t.ir(r)
        return iid, True, r


def _kor_s(t: datetime | None, most: datetime) -> float | None:
    if t is None:
        return None
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (most - t).total_seconds()


def riasszon(feladat: str, hiba: str, *, forras: str = "", fajta: str | None = None,
             most: datetime | None = None) -> bool:
    """A hívó üzenete ELŐTT: szóljon-e. Felveszi / frissíti az incidenst, és dönt: lezárt aláírásra NEM; új vagy
    újranyílt incidensre IGEN (és `riasztva`); a már riasztottra az `ismetles_s()` dönt (alap 0: igen, mint ma).
    Kikapcsolva (`INCIDENS=ki`) és bármilyen belső hibánál IGEN — a hallgatás a legrosszabb hibajelzés. Sosem dob."""
    if not bekapcsolva():
        return True
    try:
        most = most or _most()
        iid, uj, r = felvesz(feladat, hiba, forras=forras, fajta=fajta, most=most)
        if r["allapot"] == "lezarva":
            logger.info("incidens %s (%s): nyugtázva — nem szól újra", iid, feladat)
            return False
        if not uj and r["allapot"] == "riasztva":
            kor = _kor_s(r.get("riasztva"), most)
            if kor is not None and kor < ismetles_s():
                return False
        with tar().tr() as t:
            r2 = t.olvas(iid) or r
            if r2["allapot"] == "lezarva":
                return False
            r2.update(allapot="riasztva", riasztva=most)
            t.ir(r2)
        return True
    except Exception as e:  # noqa: BLE001 — az incidens hibája nem némíthat el egy riasztást
        logger.warning("incidens: a döntés nem ment (%s) — riasztok", e)
        return True


def ures_futas(feladat: str, reszlet: str, *, forras: str = "", most: datetime | None = None) -> bool:
    """A „sikeres, de üres kimenet” incidense (a DELPHOI 0/12 ledger-sora, a recept üres tartalma) → szóljon-e."""
    return riasszon(feladat, f"üres futás: {reszlet}", forras=forras, fajta="ures", most=most)


def nyugtaz(iid: str, *, most: datetime | None = None) -> bool:
    """A Kommandant nyugtázza (lezárja) — ugyanez az aláírás nem csörög újra. Hamis, ha nincs ilyen vagy már lezárt."""
    most = most or _most()
    with tar().tr() as t:
        r = t.olvas(str(iid))
        if r is None or r["allapot"] == "lezarva":
            return False
        r.update(allapot="lezarva", lezarva=most, nyugtazva=most)
        t.ir(r)
    return True


def megoldva(feladat: str, *, most: datetime | None = None) -> int:
    """A feladat jól futott: a nyitott incidensei `megoldva` (a Hermes `close_incidents_for_recovered_job`-ja: e
    nélkül a napló csak nő, és a hetek óta zöld feladat „nyitott” incidensei elfednék az igazit). Sosem dob."""
    if not bekapcsolva():
        return 0
    try:
        most = most or _most()
        n = 0
        with tar().tr() as t:
            for r in t.lista(feladat=str(feladat or "")):
                if r["allapot"] in ("eszlelt", "riasztva"):
                    r.update(allapot="megoldva", lezarva=most)
                    t.ir(r)
                    n += 1
        return n
    except Exception as e:  # noqa: BLE001
        logger.warning("incidens: a megoldott jelölés nem ment (%s): %s", feladat, e)
        return 0


def lista(allapot: str | None = None) -> list[dict]:
    if allapot is not None and allapot not in ALLAPOTOK:
        return []
    return tar().lista(allapot)


def nyitottak() -> list[dict]:
    return [r for r in tar().lista() if r["allapot"] in ("eszlelt", "riasztva")]


# ══ 4. FUTÁSNAPLÓ ÉS A KIMARADT FUTÁS ══════════════════════════════════════════════════════════════════════════

def futas_konyvel(feladat: str, allapot: str, *, utemezett: datetime | None = None, darab: int = 1,
                  reszlet: str = "", modell_hivas: int = 0, most: datetime | None = None) -> int | None:
    """Egy sor a futásnaplóba. Sosem dob (a napló hibája nem állíthatja meg a cront)."""
    if allapot not in FUTAS_ALLAPOTOK:
        raise ValueError(f"ismeretlen futás-állapot: {allapot!r}")
    try:
        return tar().futas_ir({"feladat": str(feladat), "allapot": allapot, "utemezett": utemezett,
                               "ido": most or _most(), "darab": max(1, int(darab)), "reszlet": str(reszlet)[:500],
                               "modell_hivas": int(modell_hivas)})
    except Exception as e:  # noqa: BLE001
        logger.warning("incidens: a futásnapló nem íródott (%s, %s): %s", feladat, allapot, e)
        return None


def kimaradt(feladat: str, darab: int, *, elso: datetime | None = None, reszlet: str = "",
             most: datetime | None = None) -> int | None:
    """A kimaradt futások EGY sorban: „kimaradt ×N” (a gép állt, újraindult, vagy a pótlás ki van kapcsolva)."""
    if darab <= 0:
        return None
    logger.warning("cron: %s — kimaradt ×%d (%s)", feladat, darab, reszlet)
    return futas_konyvel(feladat, "kimaradt", utemezett=elso, darab=darab, reszlet=reszlet, most=most)


def futasok(feladat: str | None = None, limit: int = 50) -> list[dict]:
    return tar().futas_lista(feladat, limit)


def futas_szoveg(r: dict) -> str:
    """A napló sora emberi nyelven: „kimaradt ×3 (…)”, „kész”, „nem változott — nem indult”."""
    nev = {"kesz": "kész", "hiba": "hiba", "ures": "üres kimenet", "nincs_valtozas": "nem változott — nem indult",
           "kimaradt": "kimaradt", "kihagyva": "kihagyva"}.get(r.get("allapot"), str(r.get("allapot")))
    if r.get("allapot") == "kimaradt":
        nev += f" ×{int(r.get('darab') or 1)}"
    return nev + (f" ({r['reszlet']})" if r.get("reszlet") else "")


# ══ 5. POSTALÁDA (a kész futás a kabinba, a meglévő messages-csatornán) ═══════════════════════════════════════

def postaladaba(feladat: str, szoveg: str, *, get_db: Callable, cim: str = "") -> int | None:
    """A kész futás a postaládába: egy olvasatlan `messages`-sor (küldő `cron:<feladat>`, címzett `kommandant`). A
    kabin postaládája mutatja; a SiliconFlow-ügynökök kontextusa kizárja. → a sor azonosítója, vagy None. Sosem dob."""
    try:
        conn = get_db()
        try:
            cur = conn.execute(
                "INSERT INTO messages (timestamp, sender, recipient, subject, message, priority) "
                "VALUES (?, ?, 'kommandant', ?, ?, 'normal')",
                (_most().isoformat(), f"{POSTALADA_ELOTAG}{feladat}", (cim or f"✓ {feladat} — kész futás")[:200],
                 str(szoveg or "")[:POSTALADA_MAX]))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("incidens: a postaládába nem került (%s): %s", feladat, e)
        return None


POSTALADA_POLL_S = 15.0
POSTALADA_VAR_S = 2 * 3600.0
_POSTALADA_FUT: set = set()


def _feladat_eredmeny(get_db: Callable, task_id: int) -> tuple[str | None, str]:
    """(az ai_task állapota, a legutolsó tartalom). Sosem dob."""
    try:
        conn = get_db()
        try:
            t = conn.execute("SELECT status FROM ai_tasks WHERE id = ?", (int(task_id),)).fetchone()
            r = conn.execute("SELECT content FROM ai_task_results WHERE task_id = ? ORDER BY id DESC LIMIT 1",
                             (int(task_id),)).fetchone()
        finally:
            conn.close()
        return (t["status"] if t else None), (str(r["content"] or "") if r else "")
    except Exception as e:  # noqa: BLE001
        logger.warning("incidens: a #%s feladat nem olvasható: %s", task_id, e)
        return None, ""


async def postalada_var(get_db: Callable, task_id: int, feladat: str, *, poll_s: float = POSTALADA_POLL_S,
                        var_s: float = POSTALADA_VAR_S, alszik=None) -> str:
    """A műszerfalra kért ütemezett futás (`cron_delivery = dashboard`) a kész eredményével a postaládába (a
    Hermes inbox-a: eddig ezek a futások csendben értek véget). A háttérben vár, amíg a feladat dolgozik; a hibás és
    az üres futás incidens. → mi lett: „postalada” | „ures” | „hiba” | „lejart”. Sosem dob."""
    import asyncio
    alszik = alszik or asyncio.sleep
    eltelt = 0.0
    while eltelt <= var_s:
        allapot, tartalom = await asyncio.to_thread(_feladat_eredmeny, get_db, task_id)
        if allapot in ("completed", "failed"):
            if allapot == "failed":
                riasszon(feladat, "hibás futás (a postaládás kézbesítésnél)", forras="cron")
                futas_konyvel(feladat, "hiba", reszlet=f"task #{task_id}")
                return "hiba"
            if not tartalom.strip():
                ures_futas(feladat, "a futás nem adott tartalmat", forras="cron")
                futas_konyvel(feladat, "ures", reszlet=f"task #{task_id}")
                return "ures"
            await asyncio.to_thread(postaladaba, feladat, tartalom, get_db=get_db,
                                    cim=f"✓ {feladat} — kész futás (task #{task_id})")
            futas_konyvel(feladat, "kesz", reszlet=f"task #{task_id}, postaládába")
            megoldva(feladat)
            return "postalada"
        await alszik(poll_s)
        eltelt += poll_s
    logger.warning("incidens: a(z) %s (task #%s) %d mp alatt nem ért véget — a postaládába nem került", feladat,
                   task_id, var_s)
    return "lejart"


def postalada_hatter(get_db: Callable, task_id, feladat: str) -> None:
    """A cron-szál hívása: a várakozás háttérfeladatként (a percre pontos cront nem tartja fel). Sosem dob."""
    try:
        if not task_id or not bekapcsolva():
            return
        import asyncio
        t = asyncio.get_running_loop().create_task(postalada_var(get_db, int(task_id), str(feladat)))
        _POSTALADA_FUT.add(t)
        t.add_done_callback(_POSTALADA_FUT.discard)
    except Exception as e:  # noqa: BLE001
        logger.warning("incidens: a postaládás várakozás nem indult (%s): %s", feladat, e)


# ══ 6. A KABINNAK ══════════════════════════════════════════════════════════════════════════════════════════════

def _iso(t) -> str | None:
    if t is None:
        return None
    return t.isoformat() if isinstance(t, datetime) else str(t)


def kabin_allapot(limit: int = 20) -> dict:
    """A munkapad „Incidensek” része: a nyitottak (nyugtázható), a legutóbbi lezártak, és a futásnapló friss sorai."""
    sorok = tar().lista()
    def _ki(r):
        return {"id": r["id"], "feladat": r["feladat"], "allapot": r["allapot"], "hibafajta": r["hibafajta"],
                "forras": r.get("forras") or "", "darab": int(r.get("darab") or 1), "hiba": r["hiba"],
                "elso": _iso(r.get("elso")), "utolso": _iso(r.get("utolso"))}
    return {"nyitott": [_ki(r) for r in sorok if r["allapot"] in ("eszlelt", "riasztva")][:limit],
            "lezart": [_ki(r) for r in sorok if r["allapot"] == "lezarva"][:5],
            "futasok": [{"feladat": r["feladat"], "allapot": r["allapot"], "szoveg": futas_szoveg(r),
                         "ido": _iso(r.get("ido"))} for r in futasok(limit=limit)],
            "pg": van()}
