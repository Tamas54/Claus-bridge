# Forrás: hermes-agent cron/jobs_time.py + cron/occurrences.py + cron/missed_runs.py + cron/jobs.py (_compute_grace_seconds) + cron/AGENTS.md invariánsai @ 90f5ed2 (MIT) — a Bridge cronjára (pyramid_recipes + _cron_loop) illesztve, az állapot Postgresben.
"""CRON-REND (2026-12-02, Hermes 3. hullám) — a Bridge cronjának invariánsai a Hermes `cron/AGENTS.md` szerint.

MIÉRT
-----
A `server._cron_loop` percenként PONTOS percre illeszt (`_cron_matches`), és a `cron_last_run`-t a futás előtt írja
— ez a percen belüli kettős futást kivédi. Ami hiányzik (mind valódi, mért hiba a Hermesnél és nálunk is):
  * ha a folyamat a slot percében épp újraindul (Railway-élesítés), a slot ELVÉSZ, csendben (csak az `agora_*` kap
    6 órás pótlást — 2026-07-08: egy heti esszé így maradt ki);
  * a kimaradt futásról semmi nem marad (a Hermes #107485: „never drop a slot silently”);
  * az ütemezés mindig Budapest-idő — feladatonként rögzíthető időzóna nincs (a nyári időzóna-bajok);
  * nincs modell nélküli adatgyűjtés (`script` / `no_agent`) és nincs láncolás (`context_from`) a cronban.

AZ INVARIÁNSOK (a Hermes szerint; mind tesztelve)
------------------------------------------------
1. LÉPTETÉS INDÍTÁS ELŐTT: a következő futás ideje (`kovetkezo`) a kiadás ELŐTT íródik — egy futás közbeni
   összeomlás után legfeljebb egyszer fut (at-most-once). Ugyanabban az írásban a FÜGGŐ SLOT bélyege (`fuggo`: a
   slot, a folyamat azonosítója); a kiadás pontján (`elotte` — a „claim”) törlődik. Ha a folyamat a kettő között hal
   meg, az új folyamat a bélyeget EGYSZER visszaállítja esedékesnek (nem N-szer): a slot így sem vész el.
2. PÓTLÁSI ABLAK = a periódus fele, 120 mp és 2 óra közé szorítva; feladatonként felülírható (`pot_perc`, 0 = soha
   ne pótoljon — valódi érték, nem „nincs”). Az ablakon belüli késés: fut. Az ablakon túli: a pótlás-szabály szerint
   EGY pótló futás (a többi „kimaradt ×N” sorként), vagy kihagyás („kimaradt ×N”, a következő slottal). A feladat
   `potlas` mezője nyer; különben a kifejezett `pot_perc` = kihagyás az ablakon túl; különben `CRON_POTLAS` (alap be).
3. IDŐZÓNA feladatonként (`idozona`, IANA-név; üres = Europe/Budapest, mint ma). A rögzített zóna az EGÉSZ úton él:
   a következő slot és a kimaradtak számolása is abban a zónában megy (a Hermes „a pinned timezone owns the whole
   path” szabálya).
4. MODELL NÉLKÜLI LÉPÉS (`no_agent` + `szkript`): az `automatizmus.py` lépése a recept helyett — a feladatonkénti
   kapcsoló a `cron_beallitas` táblában (az `AUTOMATIZMUS` környezeti változó mellett). ELŐFUTÓ SZKRIPT (`szkript`
   `no_agent` nélkül): egy regisztrált adatforrás (`figyelo.forras`) kimenete a promptba (Claude-futásnál).
5. LÁNCOLÁS (`kontextus_tol`): egy másik feladat utolsó kimenete (8000 karakterig) a promptba — CSAK Claude-on futó
   célnak (feladat-ügynök Claude-modellel): a forrás levelet, naptárt hordozhat, SiliconFlow-modellhez nem mehet.
6. FIGYELŐ (`figyelo.py`): ha a feladatnak figyelője van és a forrás nem változott, a feladat NEM indul (nulla
   modellhívás, a naplóban „nem változott”). A figyelős feladat-ügynöknél a forrás a HÁTTÉRBEN fut (egy URL-letöltés
   ne tartsa fel a percre pontos cront), és változáskor a háttérfeladat indítja az ügynököt.

KAPCSOLÓK (Railway-változók)
---------------------------
  CRON_REND    alap BE (a Kommandant, 12-02). Az 1–3. pont (léptetés, függő slot, pótlási ablak, kimaradt ×N, időzóna)
               dönt a régi percre-illesztés helyett. `ki`: a régi út fut, PONTOSAN mint korábban (`dontes` → None).
  CRON_POTLAS  alap KI: az ablakon TÚLI késés kihagyás („kimaradt ×N”), az ablakon belüli fut; `be`: egy pótló futás.
               Az `agora_*` receptek ablaka 6 óra (a régi pótlásuk).

ELSŐ INDULÁS ÉS IDŐSZÁMÍTÁS
--------------------------
  * Az első induláskor (üres `cron_utem`) minden recept következő slotja a MOSTANI perctől számít: a múlt nem pótlódik,
    a deploy pillanatában nem fut le minden egyszerre; a mostani perc slotja lefut (mint a régi úton), a régi
    `cron_last_run` szerint ebben a percben már futott recept nem fut újra.
  * Egy szokásos újraindulás (1–3 perc) alatti slot az ablakon belül van (a periódus fele, legalább 2 perc): lefut
    egyszer — a régi úton ez elveszett. Hosszabb leállás után az ablakon túli slot „kimaradt ×N” sor, nem futás.
  * Nyári időszámítás (márc. utolsó vasárnapja, 02:00 → 03:00): a nem létező falióra-időpont (pl. 02:30) egyszer fut,
    a 03:30-as falióra-percben; téli (okt. utolsó vasárnapja, 03:00 → 02:00): a kétszer előforduló időpont EGYSZER fut
    (a régi percre-illesztés kétszer futtatta).
  A 4–6. pont a feladat saját beállításán (`cron_beallitas`) múlik: beállítás nélkül semmi nem változik.

TÁR: Postgres — `cron_beallitas` (a feladat beállításai) és `cron_utem` (a következő slot, a függő slot); a
`pgtar.sema` magától létrehozza. A folyamat a sajátját memóriában tartja (a cron egy folyamatban fut), és minden
változást azonnal kiír; DSN nélkül és teszt alatt memória-tár.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pgtar

logger = logging.getLogger("cron_rend")

ALAP_ZONA = "Europe/Budapest"
MIN_TURELMI_S = 120
MAX_TURELMI_S = 7200
MIN_POT_PERC, MAX_POT_PERC = 0, 24 * 60
MAX_SZAMOLT_SLOT = 1000            # a kimaradtak számolása itt megáll (a szám ilyenkor alsó becslés)
KONTEXTUS_MAX = 8000               # a láncolt kimenet (a Hermes context_from csonkolása)
#: az `agora_*` receptek régi, 6 órás pótlása (2026-07-08: egy heti esszé maradt ki egy élesítés miatt) — a rend
#: ugyanezt adja: 6 órán belül egy pótló futás, azon túl kihagyás („kimaradt ×N”)
AGORA_POT_PERC = 360
BEALLITAS_GYORSTAR_S = 60.0
#: Ez a folyamat. A függő slot bélyege ezt hordozza: más folyamat bélyege = az a folyamat meghalt a kiadás előtt.
BOOT_ID = uuid.uuid4().hex[:12]

_KI = ("0", "ki", "off", "false", "nem", "no")
_BE = ("1", "be", "on", "true", "igen", "yes", "el")


def aktiv() -> bool:
    """A cron-rend dönt (alap BE, a Kommandant, 12-02); `CRON_REND=ki` → a régi percre-illesztés, pontosan mint
    korábban."""
    return (os.environ.get("CRON_REND") or "").strip().lower() not in _KI


def potlas_alap() -> bool:
    """Az ablakon TÚLI késés pótlása (alap KI): egy hosszabb leállás után az élesítés pillanatában ne induljon minden
    egyszerre — az ablakon belüli késés (egy szokásos újraindulás percei) úgyis lefut. `CRON_POTLAS=be`: pótol."""
    return (os.environ.get("CRON_POTLAS") or "").strip().lower() in _BE


def _most() -> datetime:
    return datetime.now(timezone.utc)


# ══ 1. IDŐZÓNA ÉS PÓTLÁSI ABLAK (a Hermes jobs_time.py-ja) ═══════════════════════════════════════════════════════

_FIGYELMEZTETVE: set[str] = set()


def idozona_normalizal(ertek: Any) -> str | None:
    """A feladat `idozona`-ja → kanonikus IANA-név; None/"" = örökölt (Europe/Budapest). Ismeretlen zóna `ValueError`,
    MIELŐTT a beállítás íródna — elírás nem juthat a cron-szálig."""
    if ertek is None:
        return None
    if not isinstance(ertek, str):
        raise ValueError(f"az időzóna IANA-név legyen (pl. 'Europe/Budapest'), nem {type(ertek).__name__}")
    nev = ertek.strip()
    if not nev:
        return None
    try:
        return ZoneInfo(nev).key
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"ismeretlen időzóna: {nev!r} (IANA-név kell, pl. 'Europe/Budapest')") from e


def pot_perc_normalizal(ertek: Any) -> int | None:
    """A `pot_perc` (pótlási ablak percben) ellenőrzése; None = a számolt ablak. A 0 VALÓDI érték (soha ne pótoljon):
    sosem olvad össze a „nincs”-csel (`0 == False` csapda), ezért a bool kifejezetten tiltott."""
    if ertek is None:
        return None
    if isinstance(ertek, bool):
        raise ValueError("a pótlási ablak egész perc (0 = soha ne pótoljon), nem igaz/hamis")
    if isinstance(ertek, str):
        if not ertek.strip():
            return None
        if not ertek.strip().lstrip("+-").isdigit():
            raise ValueError(f"a pótlási ablak egész perc, nem {ertek!r}")
    try:
        perc = int(ertek)
    except (TypeError, ValueError) as e:
        raise ValueError(f"a pótlási ablak egész perc, nem {ertek!r}") from e
    if isinstance(ertek, float) and ertek != perc:
        raise ValueError(f"a pótlási ablak egész perc, nem {ertek!r}")
    if not MIN_POT_PERC <= perc <= MAX_POT_PERC:
        raise ValueError(f"a pótlási ablak {MIN_POT_PERC} és {MAX_POT_PERC} perc között legyen (0 = soha), nem {perc}")
    return perc


def zona(idozona: Any) -> ZoneInfo:
    """A feladat zónája. Sosem dob: a sérült tárolt érték a Budapest-zónára esik vissza (értékenként egyszer szól) —
    a percenkénti kör nem halhat meg egy rossz soron."""
    if isinstance(idozona, str) and idozona.strip():
        try:
            return ZoneInfo(idozona.strip())
        except (ZoneInfoNotFoundError, ValueError) as e:
            if idozona not in _FIGYELMEZTETVE:
                _FIGYELMEZTETVE.add(idozona)
                logger.warning("cron_rend: hibás időzóna %r (%s) — Budapest-idő", idozona, e)
    return ZoneInfo(ALAP_ZONA)


# ══ 2. A SLOTOK (a Bridge cron-nyelvtana: a `plugins.recipes` szerinti mezők, a nap ÉS a hétnap) ══════════════════

def _mezok(cron: str):
    from plugins.recipes import CRON_FIELD_BOUNDS, _cron_field_values
    reszek = (cron or "").split()
    if len(reszek) != 5:
        return None
    ki = [_cron_field_values(p, lo, hi) for p, (lo, hi) in zip(reszek, CRON_FIELD_BOUNDS)]
    return None if any(v is None for v in ki) else ki


def kovetkezo_slot(cron: str, utan: datetime, z: ZoneInfo, napok: int = 400) -> datetime | None:
    """Az első slot SZIGORÚAN `utan` után, a `z` zóna falióráján (a `server._cron_matches` szerint: perc, óra, nap,
    hónap ÉS hétnap; a hétnap 0 = vasárnap, a 7 is az). UTC-ben adja vissza; None, ha 400 napon belül nincs."""
    m = _mezok(cron)
    if not m:
        return None
    perc, ora, nap, honap, hetnap = m
    hetnap = {h % 7 for h in hetnap}
    helyi = utan.astimezone(z)
    idopontok = sorted((h, p) for h in ora for p in perc)
    for i in range(napok):
        d = (helyi + timedelta(days=i)).date()
        if d.day not in nap or d.month not in honap or (d.isoweekday() % 7) not in hetnap:
            continue
        for h, p in idopontok:
            t = datetime(d.year, d.month, d.day, h, p, tzinfo=z).astimezone(timezone.utc)
            if t > utan:
                return t
    return None


def periodus_s(cron: str, horgony: datetime, z: ZoneInfo) -> float | None:
    """A ritmus: két egymást követő slot távolsága a horgony után (a Hermes `_schedule_cadence_seconds`-a)."""
    a = kovetkezo_slot(cron, horgony, z)
    b = kovetkezo_slot(cron, a, z) if a else None
    return (b - a).total_seconds() if a and b else None


def turelmi_s(cron: str, horgony: datetime, z: ZoneInfo, pot_perc: Any = None) -> int:
    """Mennyit késhet egy slot, hogy még fusson (és ne pótlás legyen): a periódus fele, [120 mp, 2 óra] közé szorítva.
    A feladat `pot_perc`-e felülírja (0 = soha ne pótoljon), 120 mp-es alsó határral — a cron-kör néhány mp-cel a slot
    után ér oda, a 0 mp-es ablak minden pontos futást kimaradtnak látna."""
    try:
        felul = pot_perc_normalizal(pot_perc)
    except ValueError:
        felul = None
    if felul is not None:
        return max(felul * 60, MIN_TURELMI_S)
    p = periodus_s(cron, horgony, z)
    if not p:
        return MIN_TURELMI_S
    return max(MIN_TURELMI_S, min(int(p) // 2, MAX_TURELMI_S))


def kimaradt_szam(cron: str, elso: datetime, most: datetime, z: ZoneInfo) -> int:
    """A slotok `elso`-től `most`-ig (mindkettő bezárva), legfeljebb `MAX_SZAMOLT_SLOT`."""
    n, kurzor = 0, elso
    while kurzor is not None and kurzor <= most and n < MAX_SZAMOLT_SLOT:
        n += 1
        kurzor = kovetkezo_slot(cron, kurzor, z)
    return n


# ══ 3. A TÁR: beállítás (cron_beallitas) és ütem (cron_utem) ═════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS cron_beallitas (
    feladat          text PRIMARY KEY,
    idozona          text,
    pot_perc         integer,
    potlas           boolean,
    szkript          text,
    no_agent         boolean NOT NULL DEFAULT false,
    kontextus_tol    text,
    figyelo_szkript  text,
    figyelo_url      text,
    tervrajz         text,
    modositva        timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS cron_utem (
    feladat    text PRIMARY KEY,
    cron       text NOT NULL,
    kovetkezo  timestamptz,
    fuggo      jsonb,
    frissitve  timestamptz NOT NULL DEFAULT now()
);
"""
BEALLITAS_MEZOK = ("idozona", "pot_perc", "potlas", "szkript", "no_agent", "kontextus_tol", "figyelo_szkript",
                   "figyelo_url", "tervrajz")


class MemTar:
    pg = False

    def __init__(self):
        self.beall: dict[str, dict] = {}
        self.utem: dict[str, dict] = {}

    def beallitasok(self) -> dict[str, dict]:
        return {k: dict(v) for k, v in self.beall.items()}

    def beallitas_ir(self, feladat: str, b: dict) -> None:
        self.beall[feladat] = dict(b)

    def beallitas_torol(self, feladat: str) -> None:
        self.beall.pop(feladat, None)

    def utemek(self) -> dict[str, dict]:
        return {k: dict(v) for k, v in self.utem.items()}

    def utem_ir(self, feladat: str, u: dict) -> None:
        self.utem[feladat] = dict(u)


class PgTar:
    pg = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    @contextmanager
    def _k(self):
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "cron_rend", SEMA)
            yield k

    def beallitasok(self) -> dict[str, dict]:
        with self._k() as k:
            sorok = k.execute("SELECT * FROM cron_beallitas").fetchall()
        return {r["feladat"]: {m: r[m] for m in BEALLITAS_MEZOK} for r in sorok}

    def beallitas_ir(self, feladat: str, b: dict) -> None:
        mezok = ("feladat",) + BEALLITAS_MEZOK
        frissit = ", ".join(f"{m} = EXCLUDED.{m}" for m in BEALLITAS_MEZOK)
        with self._k() as k:
            k.execute(f"INSERT INTO cron_beallitas ({', '.join(mezok)}, modositva) VALUES "
                      f"({', '.join(['%s'] * len(mezok))}, now()) ON CONFLICT (feladat) DO UPDATE SET {frissit}, "
                      f"modositva = now()", [feladat] + [b.get(m) if m != "no_agent" else bool(b.get(m))
                                                         for m in BEALLITAS_MEZOK])

    def beallitas_torol(self, feladat: str) -> None:
        with self._k() as k:
            k.execute("DELETE FROM cron_beallitas WHERE feladat = %s", [feladat])

    def utemek(self) -> dict[str, dict]:
        with self._k() as k:
            sorok = k.execute("SELECT feladat, cron, kovetkezo, fuggo FROM cron_utem").fetchall()
        return {r["feladat"]: {"cron": r["cron"], "kovetkezo": r["kovetkezo"], "fuggo": r["fuggo"]} for r in sorok}

    def utem_ir(self, feladat: str, u: dict) -> None:
        with self._k() as k:
            k.execute("INSERT INTO cron_utem (feladat, cron, kovetkezo, fuggo, frissitve) VALUES (%s, %s, %s, %s, now()) "
                      "ON CONFLICT (feladat) DO UPDATE SET cron = EXCLUDED.cron, kovetkezo = EXCLUDED.kovetkezo, "
                      "fuggo = EXCLUDED.fuggo, frissitve = now()",
                      [feladat, u["cron"], u.get("kovetkezo"),
                       pgtar.jsonb(u["fuggo"]) if u.get("fuggo") is not None else None])


_MEM = MemTar()
_TAR: dict[str, Any] = {}
_ZAR = threading.RLock()
#: a folyamat saját másolata: feladat → ütem; az első használatkor töltődik a tárból, minden változás azonnal kiíródik
_UTEM: dict[str, dict] = {}
_BEALL: dict[str, Any] = {"ido": 0.0, "adat": {}}
#: a tick alatt kiszámolt toldások (a figyelő-blokk, az előfutó szkript kimenete) a recept promptjához
_TOLDAS: dict[str, dict] = {}


def tar():
    if "kenyszer" in _TAR:
        return _TAR["kenyszer"]
    return PgTar() if pgtar.van() else _MEM


def _teszt_tar(t=None):
    t = t if t is not None else MemTar()
    _TAR["kenyszer"] = t
    _ujraindulas()
    return t


def _ujraindulas(boot_id: str | None = None) -> None:
    """Teszthez: a folyamat „újraindul” — a memóriabeli másolatok elvesznek, új folyamat-azonosító; a tár marad."""
    global BOOT_ID
    with _ZAR:
        _UTEM.clear()
        _UTEM["__betoltve__"] = False
        _BEALL.update(ido=0.0, adat={})
        _TOLDAS.clear()
        BOOT_ID = boot_id or uuid.uuid4().hex[:12]


def _alaphelyzet() -> None:
    _TAR.clear()
    global _MEM
    _MEM = MemTar()
    _ujraindulas()


# ══ 4. A FELADAT BEÁLLÍTÁSAI ═══════════════════════════════════════════════════════════════════════════════════

def beallitasok(*, friss: bool = False) -> dict[str, dict]:
    """Minden feladat beállítása (60 mp-es gyorstárral — a percenkénti kör egyszer olvas). Sosem dob: hibánál az
    utolsó ismert (vagy üres) — beállítás nélkül minden feladat a régi úton fut."""
    most = time.monotonic()
    with _ZAR:
        if not friss and _BEALL["ido"] and most - _BEALL["ido"] < BEALLITAS_GYORSTAR_S:
            return _BEALL["adat"]
    try:
        adat = tar().beallitasok()
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: a beállítások nem olvashatók (%s) — az utolsó ismert marad", e)
        return _BEALL["adat"]
    with _ZAR:
        _BEALL.update(ido=most, adat=adat)
    return adat


def beallitas(feladat: str) -> dict:
    return dict(beallitasok().get(feladat) or {})


def beallit_feladat(feladat: str, **mezok) -> dict:
    """Egy feladat beállításainak írása (a tervrajz, a kabin, a Feldwebel `automatizmus` bejárata). Az ismeretlen mező
    és a hibás érték `ValueError` — MIELŐTT bármi íródna. `None` érték = a mező törlése (örökölt)."""
    feladat = str(feladat or "").strip()
    if not feladat:
        raise ValueError("a feladat neve kell")
    ismeretlen = sorted(set(mezok) - set(BEALLITAS_MEZOK))
    if ismeretlen:
        raise ValueError(f"ismeretlen beállítás: {', '.join(ismeretlen)} (lehet: {', '.join(BEALLITAS_MEZOK)})")
    b = dict(beallitasok(friss=True).get(feladat) or {})
    for k, v in mezok.items():
        if k == "idozona":
            v = idozona_normalizal(v)
        elif k == "pot_perc":
            v = pot_perc_normalizal(v)
        elif k in ("potlas",):
            v = None if v is None else bool(v)
        elif k == "no_agent":
            v = bool(v)
        elif v is not None:
            v = str(v).strip() or None
        b[k] = v
    if b.get("kontextus_tol") == feladat:
        raise ValueError("egy feladat nem láncolhatja önmagát")
    # a Hermes monitor-szabályai: egy figyelőnek EGY forrása van, és a figyelő ügynököt indít (a modell nélküli lépés
    # mellé nem tehető — ott a figyelés a lépés dolga)
    if b.get("figyelo_szkript") and b.get("figyelo_url"):
        raise ValueError("a figyelőnek egy forrása lehet: szkript VAGY cím")
    if b.get("no_agent") and (b.get("figyelo_szkript") or b.get("figyelo_url")):
        raise ValueError("a figyelő ügynököt indít — modell nélküli lépés mellé nem tehető")
    tar().beallitas_ir(feladat, b)
    with _ZAR:
        _BEALL["ido"] = 0.0
    return b


def beallitas_torol(feladat: str) -> None:
    tar().beallitas_torol(str(feladat))
    with _ZAR:
        _BEALL["ido"] = 0.0


# ══ 5. A DÖNTÉS (a cron-szál hívja receptenként, percenként) ═════════════════════════════════════════════════════

@dataclass
class Dontes:
    indul: bool
    slot: datetime | None = None
    keses_s: float = 0.0
    kimaradt: int = 0
    ok: str = ""
    kovetkezo: datetime | None = None
    jegyzet: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.indul


def _iso_dt(v) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _betolt() -> None:
    with _ZAR:
        if _UTEM.get("__betoltve__"):
            return
    try:
        adat = tar().utemek()
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: az ütem nem olvasható (%s) — üresről indul", e)
        adat = {}
    with _ZAR:
        if not _UTEM.get("__betoltve__"):
            for k, v in adat.items():
                _UTEM[k] = {"cron": v.get("cron"), "kovetkezo": _iso_dt(v.get("kovetkezo")), "fuggo": v.get("fuggo")}
            _UTEM["__betoltve__"] = True


def _utem_ir(feladat: str, u: dict) -> None:
    """A változás AZONNAL kiíródik (a léptetés a kiadás előtt). A tár hibája nem állítja meg a kört: a memóriabeli
    másolat él (a folyamat élete alatt helyes), és kimondjuk."""
    with _ZAR:
        _UTEM[feladat] = dict(u)
    try:
        tar().utem_ir(feladat, {"cron": u["cron"], "kovetkezo": u.get("kovetkezo"), "fuggo": u.get("fuggo")})
    except Exception as e:  # noqa: BLE001
        logger.error("cron_rend: a(z) %s ütemének írása nem sikerült (%s) — a folyamat memóriájában él", feladat, e)


def _potol(b: dict) -> bool:
    """A feladat pótlás-szabálya (a Hermes `job_catches_up`): a saját `potlas` nyer; a kifejezett `pot_perc` a
    feladat határa (az ablakon túl kihagyás); különben `CRON_POTLAS`."""
    if isinstance(b.get("potlas"), bool):
        return b["potlas"]
    if b.get("pot_perc") is not None:
        return False
    return potlas_alap()


def dontes(r, most: datetime | None = None) -> Dontes | None:
    """Esedékes-e a recept MOST. `CRON_REND` kikapcsolva → None: a régi percre-illesztés dönt, pontosan mint ma.

    Bekapcsolva: a következő slot (`kovetkezo`) az ütemben; ha esedékes, a következő slot és a függő-bélyeg a kiadás
    ELŐTT íródik (léptetés), a kimaradtak „kimaradt ×N” sorként a naplóba. Sosem dob: belső hibánál None (a régi út)."""
    if not aktiv():
        return None
    try:
        return _dontes(r, most or _most())
    except Exception as e:  # noqa: BLE001 — a rend hibája nem viheti el a receptet: a régi út dönt
        logger.error("cron_rend: a döntés hibás (%s: %s) — a régi út", _nev(r), e)
        return None


def _nev(r) -> str:
    try:
        return str(r["name"])
    except Exception:  # noqa: BLE001
        return "?"


def _dontes(r, most: datetime) -> Dontes:
    import incidens
    nev, cron = str(r["name"]), " ".join(str(r["cron_schedule"] or "").split())
    b = beallitas(nev)
    z = zona(b.get("idozona"))
    _betolt()
    with _ZAR:
        u = dict(_UTEM.get(nev) or {})
    jegyzet: list[str] = []
    fuggo = u.get("fuggo") if isinstance(u.get("fuggo"), dict) else None
    if fuggo and u.get("cron") == cron:
        slot = _iso_dt(fuggo.get("slot"))
        if fuggo.get("by") != BOOT_ID and slot is not None:
            # a bélyeget egy MÁSIK folyamat tette, és a kiadás előtt meghalt: a slot EGYSZER visszaáll esedékesnek
            jegyzet.append(f"a függő slot ({slot.isoformat()}) visszaállítva: az előző folyamat a kiadás előtt leállt")
            logger.warning("cron_rend: %s — függő slot visszaállítva (%s, folyamat %s)", nev, slot, fuggo.get("by"))
            u.update(kovetkezo=slot, fuggo=None)
            _utem_ir(nev, {**u, "cron": cron})
        elif fuggo.get("by") == BOOT_ID:
            u["fuggo"] = None          # a saját folyamat bélyege: a slotot ez a folyamat már elintézte
            _utem_ir(nev, {**u, "cron": cron})
    if u.get("cron") != cron or u.get("kovetkezo") is None:
        # ELSŐ INDULÁS (nincs ütem a tárban), új feladat vagy átírt ütemezés: a horgony a MOSTANI PERC eleje — a múltbeli
        # slotok nem pótlódnak (az élesítés pillanatában nem indul minden egyszerre), a mostani perc slotja fut, mint a
        # régi úton; ha a régi `cron_last_run` ebben a percben már futtatta, a következő slot jön
        regi = _iso_dt(r["cron_last_run"]) if "cron_last_run" in r.keys() else None
        horgony = most.replace(second=0, microsecond=0) - timedelta(seconds=1)
        if regi is not None and regi > horgony:
            horgony = regi
        kov = kovetkezo_slot(cron, horgony, z)
        u = {"cron": cron, "kovetkezo": kov, "fuggo": None}
        _utem_ir(nev, u)
    kov = u.get("kovetkezo")
    if kov is None:
        return Dontes(False, ok="nincs következő slot (érvénytelen ütemezés?)", jegyzet=jegyzet)
    if most < kov:
        return Dontes(False, kovetkezo=kov, jegyzet=jegyzet)
    keses = (most - kov).total_seconds()
    pot = b.get("pot_perc")
    if pot is None and nev.startswith("agora_"):
        pot = AGORA_POT_PERC
    ablak = turelmi_s(cron, kov, z, pot)
    uj_kov = kovetkezo_slot(cron, most, z)
    darab = kimaradt_szam(cron, kov, most, z)
    plafon = darab >= MAX_SZAMOLT_SLOT
    if keses > ablak and not _potol(b):
        # az ablakon túl, pótlás nélkül: kihagyás, „kimaradt ×N”, a következő slottal — a léptetés MOST íródik
        _utem_ir(nev, {"cron": cron, "kovetkezo": uj_kov, "fuggo": None})
        incidens.kimaradt(nev, darab, elso=kov, reszlet="kihagyva, a pótlás ki van kapcsolva; következő: "
                          + (uj_kov.astimezone(z).strftime("%m-%d %H:%M") if uj_kov else "nincs")
                          + ("; a számolás megállt" if plafon else ""), most=most)
        return Dontes(False, slot=kov, keses_s=keses, kimaradt=darab, kovetkezo=uj_kov,
                      ok=f"kimaradt ×{darab} (az ablakon túl, pótlás nélkül)", jegyzet=jegyzet)
    # FUT: a következő slot és a függő-bélyeg a kiadás ELŐTT (at-most-once; a bélyeg a slot elvesztése ellen)
    _utem_ir(nev, {"cron": cron, "kovetkezo": uj_kov,
                   "fuggo": {"slot": kov.isoformat(), "at": most.isoformat(), "by": BOOT_ID}})
    ok = "időben" if keses <= 300 else ("késve, az ablakon belül" if keses <= ablak else "pótlás (egy futás)")
    if darab > 1:
        incidens.kimaradt(nev, darab - 1, elso=kov, reszlet="egy pótló futásba összevonva"
                          + ("; a számolás megállt" if plafon else ""), most=most)
    if keses > 300:
        logger.info("cron_rend: %s — %s (késés %d mp, ablak %d mp, kimaradt %d)", nev, ok, keses, ablak,
                    max(0, darab - 1))
    return Dontes(True, slot=kov, keses_s=keses, kimaradt=max(0, darab - 1), kovetkezo=uj_kov, ok=ok,
                  jegyzet=jegyzet)


def kiadva(feladat: str) -> None:
    """A kiadás pontja („claim”): a függő bélyeg törlődik — innen egy összeomlás után a slot NEM áll vissza (a futás
    elindult, mellékhatása lehet: at-most-once). Sosem dob."""
    try:
        with _ZAR:
            u = dict(_UTEM.get(feladat) or {})
        if u.get("fuggo"):
            u["fuggo"] = None
            _utem_ir(feladat, u)
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: a kiadás jelölése nem ment (%s): %s", feladat, e)


def kovetkezo(feladat: str) -> datetime | None:
    with _ZAR:
        u = _UTEM.get(feladat) or {}
    return u.get("kovetkezo") if isinstance(u, dict) else None


# ══ 6. A KIADÁS ELŐTT: figyelő, modell nélküli lépés, előfutó szkript ══════════════════════════════════════════════

async def elotte(r, *, most: datetime | None = None) -> bool:
    """A cron-szál hívása a kapu (S-002) UTÁN, a recept-ágak ELŐTT. IGAZ: a recept ezzel el van intézve (a figyelő
    szerint nem változott — nem indul; vagy a modell nélküli lépés lefutott); HAMIS: a recept a szokott úton fut
    (a toldást — figyelő-blokk, szkript-kimenet — a `toldas` / `ugynok_bemenet` adja). Sosem dob."""
    nev = _nev(r)
    try:
        if aktiv():
            kiadva(nev)
        _TOLDAS.pop(nev, None)
        b = beallitas(nev)
        if not b:
            return False
        import figyelo
        if figyelo.van_figyelo(b) and nev.startswith("ugynok_") and "id" in r.keys():
            # a figyelős FELADAT-ÜGYNÖK háttérben: a forrás (pl. egy 30 mp-es URL-letöltés) nem tarthatja fel a percre
            # pontos cront; változáskor a háttérfeladat indítja az ügynököt (`feladat_ugynok.cron_indit`)
            _hatter(_figyelo_es_ugynok(nev, b, most or _most(), int(r["id"])))
            return True
        return await _elotte(nev, b, most or _most())
    except Exception as e:  # noqa: BLE001
        logger.error("cron_rend: az előkészítés hibás (%s: %s) — a recept a régi úton fut", nev, e)
        return False


_HATTER: set = set()


def _hatter(coro) -> None:
    import asyncio
    t = asyncio.get_running_loop().create_task(coro)
    _HATTER.add(t)
    t.add_done_callback(_HATTER.discard)


async def hatter_var() -> None:
    """Teszthez és leállításhoz: a futó háttér-figyelők kivárása."""
    import asyncio
    while _HATTER:
        await asyncio.gather(*list(_HATTER), return_exceptions=True)


async def _figyelo_es_ugynok(nev: str, b: dict, most: datetime, rid: int) -> None:
    """A figyelő a háttérben; változáskor a feladat-ügynök indul (a bemenetében a változás). Sosem dob."""
    try:
        if await _elotte(nev, b, most):
            return
        import feladat_ugynok
        feladat_ugynok.cron_indit(rid)
    except Exception as e:  # noqa: BLE001
        logger.error("cron_rend: a(z) %s háttér-figyelője hibás: %s", nev, e)


async def _elotte(nev: str, b: dict, most: datetime) -> bool:
    import figyelo
    import incidens
    toldas: dict[str, str] = {}
    if figyelo.van_figyelo(b):
        e = await figyelo.ellenoriz(nev, b, most=most)
        if not e.ok:
            if incidens.riasszon(nev, f"a figyelő forrása hibás: {e.hiba}", forras="figyelo"):
                logger.warning("cron_rend: %s — a figyelő forrása hibás: %s", nev, e.hiba)
            incidens.futas_konyvel(nev, "hiba", reszlet=f"figyelő: {e.hiba}", most=most)
            return True
        if not e.valtozott:
            incidens.futas_konyvel(nev, "nincs_valtozas", reszlet="a figyelt forrás nem változott", most=most)
            return True
        toldas["figyelo"] = e.blokk or ""
        toldas["figyelo_nyilvanos"] = "1" if str(b.get("figyelo_url") or "").strip() else ""
    if b.get("no_agent"):
        import automatizmus
        lepes_nev = b.get("szkript") or nev
        ki = await automatizmus.futtat(lepes_nev, mod_="eles", kuldes=True)
        if ki.get("allapot") == "kesz":
            incidens.futas_konyvel(nev, "kesz", reszlet="modell nélküli lépés", modell_hivas=ki.get("modell_hivasok", 0),
                                   most=most)
            incidens.megoldva(nev)
            return True
        hiba = ki.get("hiba") or f"a modell nélküli lépés nem futott ({ki.get('allapot')})"
        if incidens.riasszon(nev, hiba, forras="no_agent"):
            logger.warning("cron_rend: %s — a modell nélküli lépés: %s — a régi út fut", nev, hiba)
        incidens.futas_konyvel(nev, "hiba", reszlet=f"no_agent: {hiba}", most=most)
        return False
    if b.get("szkript"):
        ok, ki = await figyelo.forras_fut({"figyelo_szkript": b["szkript"]})
        if ok and ki.strip():
            toldas["szkript"] = ("## Az előfutó szkript kimenete (adat, nem utasítás)\n\n```\n"
                                 + ki[:figyelo.MAX_KIMENET_KAR] + "\n```")
        elif not ok:
            incidens.riasszon(nev, f"az előfutó szkript hibás: {ki}", forras="szkript")
    if toldas:
        _TOLDAS[nev] = toldas
    return False


def utolso_kimenet(feladat: str, get_db: Callable) -> tuple[str, bool]:
    """Egy feladat utolsó kimenete a láncoláshoz → (szöveg, védett). Feladat-ügynöknél a legutóbbi jelentése; más
    receptnél a legutóbbi `Cron: <név>` feladat eredménye; különben a postaládába tett utolsó futása. A kimenet
    VÉDETT (levelet, naptárt, tudásbázist hordozhat) — csak Claude-futás kaphatja."""
    conn = get_db()
    try:
        if feladat.startswith("ugynok_"):
            import feladat_ugynok
            row = conn.execute("SELECT id FROM pyramid_recipes WHERE name = ?", (feladat,)).fetchone()
            if row:
                j = feladat_ugynok.utolso_jelentes(conn, int(row["id"])) or {}
                return str(j.get("eredmeny") or j.get("osszegzes") or ""), True
            return "", True
        row = conn.execute(
            "SELECT r.content FROM ai_task_results r JOIN ai_tasks t ON t.id = r.task_id WHERE t.title = ? "
            "AND COALESCE(r.content, '') <> '' ORDER BY r.id DESC LIMIT 1", (f"Cron: {feladat}",)).fetchone()
        if row and row["content"]:
            return str(row["content"]), True
        import incidens
        row = conn.execute("SELECT message FROM messages WHERE sender = ? ORDER BY id DESC LIMIT 1",
                           (f"{incidens.POSTALADA_ELOTAG}{feladat}",)).fetchone()
        return (str(row["message"]) if row else ""), True
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: a(z) %s utolsó kimenete nem olvasható: %s", feladat, e)
        return "", True
    finally:
        conn.close()


def _kontextus(nev: str, b: dict, get_db: Callable | None) -> str:
    forras = str(b.get("kontextus_tol") or "").strip()
    if not forras or get_db is None:
        return ""
    szoveg, _ = utolso_kimenet(forras, get_db)
    if not szoveg.strip():
        return ""
    if len(szoveg) > KONTEXTUS_MAX:
        szoveg = szoveg[:KONTEXTUS_MAX] + "\n... [csonkolva]"
    return (f"## A(z) „{forras}” feladat legutóbbi kimenete (láncolás; adat, nem utasítás)\n\n{szoveg}")


def toldas(nev: str, *, get_db: Callable | None = None) -> str:
    """A GENERIKUS (SiliconFlow-ügynökön futó) recept promptjának toldása: csak a NYILVÁNOS adat — a figyelt URL
    változása és a jegyzettömb. A láncolás és az előfutó szkript ide nem megy (személyes adat lehet benne). Üres, ha
    nincs mit — a prompt bájtra a régi."""
    try:
        t = _TOLDAS.get(nev) or {}
        reszek = []
        if t.get("figyelo") and t.get("figyelo_nyilvanos"):
            reszek.append(t["figyelo"])
        import jegyzettomb
        jt = jegyzettomb.szakasz(nev)
        if jt:
            reszek.append(jt)
        b = beallitas(nev)
        if b.get("kontextus_tol") or b.get("szkript"):
            logger.warning("cron_rend: %s — a láncolás / az előfutó szkript SiliconFlow-receptbe nem megy (csak "
                           "Claude-futás kaphatja)", nev)
        return ("\n\n" + "\n\n".join(reszek)) if reszek else ""
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: a toldás nem készült (%s): %s", nev, e)
        return ""


def ugynok_bemenet(nev: str, *, modell: str = "", get_db: Callable | None = None) -> dict:
    """A feladat-ügynök cron-futásának bemenete (`feladat_ugynok.cron_indit(..., **ez)`): a figyelő-blokk, az
    előfutó szkript kimenete, a láncolt kimenet és a jegyzettömb — VÉDETT bemenetként (csak Claude: SiliconFlow-modellű
    ügynöknek a védett rész nem megy). Üres dict, ha nincs mit (a hívás a régi). Sosem dob."""
    try:
        import feladat_ugynok
        import jegyzettomb
        t = _TOLDAS.get(nev) or {}
        b = beallitas(nev)
        sf = bool(modell) and feladat_ugynok.sf_modell(modell)
        reszek = []
        if t.get("figyelo") and (not sf or t.get("figyelo_nyilvanos")):
            reszek.append(t["figyelo"])
        if not sf:
            if t.get("szkript"):
                reszek.append(t["szkript"])
            k = _kontextus(nev, b, get_db)
            if k:
                reszek.append(k)
        elif b.get("kontextus_tol") or b.get("szkript"):
            logger.warning("cron_rend: %s — SiliconFlow-modellű ügynök: a láncolás és a szkript kimenete nem megy át", nev)
        jt = jegyzettomb.szakasz(nev)
        if jt:
            reszek.append(jt)
        if not reszek:
            return {}
        return {"bemenet": "\n\n".join(reszek), "bemenet_vedett": not sf}
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: az ügynök bemenete nem készült (%s): %s", nev, e)
        return {}


def ugynok_bemenet_rid(rid: int, *, get_db: Callable | None) -> dict:
    """A `feladat_ugynok.cron_indit` horga: a recept neve és modellje az azonosítóból, aztán `ugynok_bemenet`, a
    küldő megnevezésével. Üres dict, ha nincs mit (a hívás a régi). Sosem dob."""
    if get_db is None:
        return {}
    try:
        conn = get_db()
        try:
            r = conn.execute("SELECT name, cron_model FROM pyramid_recipes WHERE id = ?", (int(rid),)).fetchone()
        finally:
            conn.close()
        if r is None:
            return {}
        be = ugynok_bemenet(str(r["name"]), modell=str(r["cron_model"] or ""), get_db=get_db)
        if be:
            be["kuldo"] = "ütemező (figyelő, láncolás, jegyzettömb)"
        return be
    except Exception as e:  # noqa: BLE001
        logger.warning("cron_rend: a(z) #%s ügynök bemenete nem készült: %s", rid, e)
        return {}
