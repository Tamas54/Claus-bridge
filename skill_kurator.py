# Forrás: hermes-agent agent/curator.py, agent/curator_backup.py, hermes_cli/curator.py @ 90f5ed2 (MIT) — a determinisztikus életciklus-lépés, a futás előtti mentés és a visszaállítás Postgres-sorokon; a CLI helyett függvények; a modelles összevonó kör (Hermesnél is alapból KI) nincs bekötve.
"""SKILL-KURÁTOR (2026-12-02, Hermes-átvétel 1. hullám, web-Claus #3382) — a skillek éjszakai karbantartása.

MIÉRT
-----
A tanulókör szabadon ír skillt (a Kommandant 12-02-i döntése). A Hermes tapasztalata: ha senki nem gondozza, a tár tele
lesz egyszer használt, elfelejtett skillekkel, és a keresés romlik. A kurátor a HASZNÁLAT alapján rendez: amit N napig
senki nem használt, az ELAVULT (stale), amit még tovább, az ARCHIVÁLT (a katalógusból kikerül, de megmarad és
visszahozható). SOHA NEM TÖRÖL. A kitűzött (pinned) és a zárolt (locked) skill kimarad; csak a kurátor-kezelt
(`created_by == "agent"`: ügynök vagy tanulókör írta) skillhez nyúl — a Kommandant által írt, a telepített és az útmutató
nem az övé.

HOGYAN
------
* ÉJJEL: a `server.py` 03:30-as éjszakai lépése (a tanuló mellett) hívja: `ejszakai()`. Kapcsoló: `SKILL_KURATOR` =
  `el` (alap — a Kommandant döntése: a kurátor archivál), `arnyek` (csak számol és naplóz, nem változtat), `ki`.
* Az első alkalommal csak elveti a magot (`last_run_at` = most) és egy intervallumot vár (a Hermes szabálya: egy friss
  telepítés vagy átvétel az első éjszakán ne nyúljon a tárhoz). Utána legfeljebb intervallumonként egyszer fut
  (`SKILL_KURATOR_INTERVALLUM_ORA`, alap 24).
* A lépés (Hermes `apply_automatic_transitions`, modell nélkül): a horgony a legutóbbi valódi használat (olvasás, nézés,
  javítás), ennek híján a létrehozás. Soha nem használt skill a `stale` határ előtt nem mozdul („a 0 használat a
  bizonyíték hiánya, nem az elavulásé”). `SKILL_KURATOR_ELAVULT_NAP` (14) után stale, `SKILL_KURATOR_ARCHIVAL_NAP` (30)
  után archivált; ha újra használják, visszaáll aktívra.
* FUTÁS ELŐTTI MENTÉS (Hermes `curator_backup.snapshot_skills`): minden skill-sor és állapot egy `skill_mentes` sorba; a
  legújabb `SKILL_KURATOR_MENTES_DB` (7) marad. A visszaállítás (`visszaallit`) előbb a mostani állapotot menti (így
  maga is visszavonható), aztán a mentést teszi a helyére.
* Az állapot (utolsó futás, összegzés, futások száma, szünet) a `pgtar.kv` kulcs–érték tárban (`skill_kurator_allapot`).

MIT AD
------
`ejszakai()` (a szerver hívja), `futtat()` (egy menet, akár próbaként: `proba=True`), `atmenetek()`, `mentes()`,
`mentesek()`, `visszaallit()`, `atad()` (Hermes `adopt`: a Kommandant a kurátorra bíz egy skillt), `kezi_archival()`
(Hermes `prune`), `allapot_jelentes()`, `utolso_sor()` (egy magyar mondat a napi összegzéshez). A kitűzés, a zár, az
archiválás és a visszahozás egy skillre: `skill_kezelo.Konyvtar.kituz / zarol / archival / visszahoz`.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import UTC, datetime, timedelta

import skill_kezelo as SK

logger = logging.getLogger("skill_kurator")

DEFAULT_INTERVAL_HOURS = 24            # Hermes: 7 nap (tétlen gépen); nálunk az éjszakai lépés hívja, naponta
DEFAULT_STALE_AFTER_DAYS, DEFAULT_ARCHIVE_AFTER_DAYS = 14, 30
DEFAULT_KEEP = 7                       # Hermes: 2; nálunk éjjelente fut, egy hét mentése marad
ALLAPOT_KULCS = "skill_kurator_allapot"


def mod() -> str:
    """`SKILL_KURATOR`: el (alap) | arnyek | ki."""
    m = os.environ.get("SKILL_KURATOR", "el").strip().lower()
    return m if m in ("el", "arnyek", "ki") else "el"


_FIGYELMEZTETVE: set = set()


def _szam(nev: str, alap: int) -> int:
    """Hermes `_bounded_count`: 1-nél kisebb (vagy hibás) érték helyett az alapérték — egy 0 minden skillt egy menetben
    archiválna."""
    try:
        v = int(os.environ.get(nev, "") or alap)
    except ValueError:
        v = alap
    if v < 1:
        if (nev, v) not in _FIGYELMEZTETVE:
            _FIGYELMEZTETVE.add((nev, v))
            logger.warning("kurátor: %s legalább 1 legyen (%d); az alapérték marad: %d", nev, v, alap)
        return alap
    return v


def elavult_nap() -> int:
    return _szam("SKILL_KURATOR_ELAVULT_NAP", DEFAULT_STALE_AFTER_DAYS)


def archival_nap() -> int:
    return _szam("SKILL_KURATOR_ARCHIVAL_NAP", DEFAULT_ARCHIVE_AFTER_DAYS)


def intervallum_ora() -> int:
    return _szam("SKILL_KURATOR_INTERVALLUM_ORA", DEFAULT_INTERVAL_HOURS)


def mentes_db() -> int:
    return _szam("SKILL_KURATOR_MENTES_DB", DEFAULT_KEEP)


def _kv(kv=None):
    if kv is not None:
        return kv
    import pgtar
    return pgtar.kv()


def load_state(kv=None) -> dict:
    alap = {"last_run_at": None, "last_run_duration_seconds": None, "last_run_summary": None, "paused": False,
            "run_count": 0, "utolso_sor": "", "utolso_mentes": None}
    try:
        d = _kv(kv).olvas(ALLAPOT_KULCS) or {}
    except Exception as e:  # noqa: BLE001
        logger.debug("kurátor: az állapot nem olvasható: %s", e)
        return alap
    return {**alap, **{k: v for k, v in d.items() if k in alap}} if isinstance(d, dict) else alap


def save_state(d: dict, kv=None) -> None:
    try:
        _kv(kv).ir(ALLAPOT_KULCS, d)
    except Exception as e:  # noqa: BLE001
        logger.debug("kurátor: az állapot nem írható: %s", e)


def set_paused(paused: bool, kv=None) -> None:
    save_state({**load_state(kv), "paused": bool(paused)}, kv)


def kell_futnia(most: datetime | None = None, kv=None) -> bool:
    """Hermes `should_run_now` + `idle_schedule.interval_due`: kapcsoló, szünet, és az intervallum. Az ELSŐ alkalommal
    csak a magot veti el (`last_run_at` = most), és egy intervallumot vár."""
    if mod() == "ki":
        return False
    st = load_state(kv)
    if st.get("paused"):
        return False
    most = most or datetime.now(UTC)
    utolso = SK.iso_epoch(st.get("last_run_at"))
    if not utolso:
        save_state({**st, "last_run_at": most.isoformat(),
                    "last_run_summary": "az első futás elhalasztva — a kurátor magot vetett, egy intervallum múlva fut"},
                   kv)
        return False
    return most.timestamp() - utolso >= intervallum_ora() * 3600


# ══ AZ ÉLETCIKLUS-LÉPÉS (Hermes apply_automatic_transitions — modell nélkül) ══════════════════════════════════════

def _kezelt_sorok(t) -> list[tuple[str, str, dict]]:
    """A kurátor-kezelt skillek minden hatókörből: (hatókör, név, rekord)."""
    sor = []
    for (h, n), rec in t.allapotok(None).items():
        if h == SK.UTMUTATO_TELEMETRIA or t.fajl(h, n, "SKILL.md") is None:
            continue
        if SK._is_curator_managed_record(rec):
            sor.append((h, n, SK._backfilled(rec)))
    return sorted(sor)


def atmenetek(konyvtar: SK.Konyvtar | None = None, *, most: datetime | None = None, proba: bool = False) -> dict:
    """Minden kurátor-kezelt skill aktív / stale / archivált állapota a legutóbbi valódi használat szerint; a
    kitűzött és a zárolt kimarad. `proba`: csak számol (semmi nem változik). → a számlálók."""
    kv = konyvtar or SK.konyvtar()
    most = most or datetime.now(UTC)
    stale_hatar = most - timedelta(days=elavult_nap())
    arch_hatar = most - timedelta(days=archival_nap())
    db = {"checked": 0, "marked_stale": 0, "archived": 0, "reactivated": 0, "seeded": 0, "kimaradt": 0}
    with kv.tar.tranzakcio(ir=not proba) as t:
        for h, n, rec in _kezelt_sorok(t):
            db["checked"] += 1
            if rec.get("pinned") or rec.get("locked"):
                db["kimaradt"] += 1
                continue
            if not rec.get("first_seen_at"):
                if not proba:
                    rec["first_seen_at"] = most.isoformat()
                    t.allapot_ir(h, n, rec)
                db["seeded"] += 1
                continue
            horgony_s = SK.iso_epoch(SK.latest_activity_at(rec)) or SK.iso_epoch(rec.get("created_at")) \
                or most.timestamp()
            horgony = datetime.fromtimestamp(horgony_s, UTC)
            jelen = rec.get("state") or SK.STATE_ACTIVE
            if jelen == SK.STATE_ARCHIVED:
                continue

            def allit(allapot: str, kulcs: str) -> None:
                db[kulcs] += 1
                if not proba:
                    rec["state"] = allapot
                    t.allapot_ir(h, n, rec)
            if int(rec.get("use_count") or 0) == 0 and horgony > stale_hatar:
                if jelen == SK.STATE_STALE:
                    allit(SK.STATE_ACTIVE, "reactivated")
                continue
            if horgony <= arch_hatar:
                db["archived"] += 1
                if not proba:
                    k = SK.IrasKor(forras=SK.FORRAS_KURATOR, hatokor=h, irhat=True)
                    kv._archival_tx(t, h, n, k, evidence={"ok": f"{archival_nap()} napja nem használta senki",
                                                          "horgony": horgony.isoformat()})
            elif horgony <= stale_hatar and jelen == SK.STATE_ACTIVE:
                allit(SK.STATE_STALE, "marked_stale")
            elif horgony > stale_hatar and jelen == SK.STATE_STALE:
                allit(SK.STATE_ACTIVE, "reactivated")
    return db


# ══ MENTÉS ÉS VISSZAÁLLÍTÁS (Hermes agent/curator_backup.py) ═════════════════════════════════════════════════════

def _utc_id(most: datetime | None = None) -> str:
    s = (most or datetime.now(UTC)).replace(microsecond=0).isoformat()
    return s.removesuffix("+00:00").replace(":", "-") + "Z"


def _mentes_tx(t, ok: str, most: datetime | None = None) -> str:
    alap = _utc_id(most)
    letezo = {m["id"] for m in t.mentesek()}
    azon, i = alap, 1
    while azon in letezo:
        azon, i = f"{alap}-{i:02d}", i + 1
    fajlok = [[h, n, ut, c] for h, n in t.skillek(None) for ut, c in t.fajlok(h, n).items()]
    allapotok = [[h, n, r] for (h, n), r in t.allapotok(None).items()]
    t.mentes_ir(azon, ok, {"fajlok": fajlok, "allapotok": allapotok})
    return azon


def _regiek_torlese(t, keep: int, vedett: set | None = None) -> list[str]:
    torolt = []
    for m in t.mentesek()[keep:]:
        if m["id"] in (vedett or set()):
            continue
        t.mentes_torol(m["id"])
        torolt.append(m["id"])
    return torolt


def mentes(konyvtar: SK.Konyvtar | None = None, *, ok: str = "kezi", most: datetime | None = None) -> str:
    """Az egész skill-tár (minden hatókör, a sorok és az állapotok) egy mentésbe; a régiek közül `mentes_db()` marad."""
    kv = konyvtar or SK.konyvtar()
    with kv.tar.tranzakcio(ir=True) as t:
        azon = _mentes_tx(t, ok, most)
        _regiek_torlese(t, mentes_db(), {azon})
    return azon


def mentesek(konyvtar: SK.Konyvtar | None = None) -> list[dict]:
    kv = konyvtar or SK.konyvtar()
    with kv.tar.tranzakcio() as t:
        return t.mentesek()


def visszaallit(mentes_id: str | None = None, konyvtar: SK.Konyvtar | None = None) -> tuple[bool, str]:
    """Hermes `curator_backup.rollback`: előbb a MOSTANI állapot mentése (így a visszaállítás is visszavonható), aztán
    a választott (alapból a legújabb) mentés a helyére — egy tranzakcióban."""
    kv = konyvtar or SK.konyvtar()
    with kv.tar.tranzakcio(ir=True) as t:
        lista = t.mentesek()
        if not lista:
            return False, "nincs mentés"
        azon = mentes_id or lista[0]["id"]
        m = t.mentes(azon)
        if m is None:
            return False, f"nincs ilyen mentés: {azon}"
        biztonsagi = _mentes_tx(t, f"visszaállítás előtt ({azon})")
        for h, n in t.skillek(None):
            t.skill_fajlok_torol(h, n)
        for (h, n) in list(t.allapotok(None)):
            t.allapot_torol(h, n)
        for h, n, ut, c in m["adat"].get("fajlok") or []:
            t.fajl_ir(h, n, ut, c)
        for h, n, r in m["adat"].get("allapotok") or []:
            t.allapot_ir(h, n, r)
        kv._naploz(t, "curator-restore", "*", "*", [], [], k=SK.IrasKor(forras=SK.FORRAS_KOMMANDANT, irhat=True),
                   evidence={"mentes": azon, "biztonsagi_mentes": biztonsagi})
    return True, f"a(z) {azon} mentés visszaállítva; az előző állapot a {biztonsagi} mentésben"


# ══ EGY MENET ════════════════════════════════════════════════════════════════════════════════════════════════════

def _sor(db: dict, azon: str | None) -> str:
    """Egy magyar, kijelentő mondat a Kommandantnak (a napi összegzéshez) — csak ha történt valami."""
    reszek = []
    if db.get("archived"):
        reszek.append(f"{db['archived']} skillt archivált ({archival_nap()} napja nem használta senki; visszahozható)")
    if db.get("marked_stale"):
        reszek.append(f"{db['marked_stale']} skill elavult ({elavult_nap()} napja nem használta senki)")
    if db.get("reactivated"):
        reszek.append(f"{db['reactivated']} skill újra aktív")
    if not reszek:
        return ""
    return "Kurátor: " + ", ".join(reszek) + (f". Mentés előtte: {azon}." if azon else ".")


def futtat(konyvtar: SK.Konyvtar | None = None, *, most: datetime | None = None, proba: bool = False,
           kv=None) -> dict:
    """Egy kurátor-menet (Hermes `run_curator_review`, a modelles összevonás nélkül): futás előtti mentés (próbánál
    nincs), az életciklus-lépés, az állapot. `proba`: csak számol, a `last_run_at` nem mozdul."""
    kvt = konyvtar or SK.konyvtar()
    most = most or datetime.now(UTC)
    t0 = time.time()
    azon = None
    if not proba:
        try:
            azon = mentes(kvt, ok="kurátor-futás előtt", most=most)
        except Exception as e:  # noqa: BLE001 — a mentés hibája ne kapcsolja ki a kurátort örökre (Hermes)
            logger.warning("kurátor: a futás előtti mentés nem sikerült: %s — a menet mentés nélkül fut", e)
    db = atmenetek(kvt, most=most, proba=proba)
    osszeg = ", ".join(f"{db[k]} {c}" for k, c in (("marked_stale", "elavult"), ("archived", "archivált"),
                                                   ("reactivated", "újra aktív")) if db[k]) or "nincs változás"
    st = load_state(kv)
    elotag = "próba: " if proba else ""
    st["last_run_summary"] = f"{elotag}{osszeg}"
    if not proba:
        st.update(last_run_at=most.isoformat(), run_count=int(st.get("run_count") or 0) + 1,
                  last_run_duration_seconds=round(time.time() - t0, 3), utolso_sor=_sor(db, azon),
                  utolso_mentes=azon)
    save_state(st, kv)
    return {"started_at": most.isoformat(), "auto_transitions": db, "summary": f"{elotag}{osszeg}", "mentes": azon,
            "sor": "" if proba else _sor(db, azon)}


def ejszakai(*, most: datetime | None = None, kv=None, konyvtar: SK.Konyvtar | None = None) -> dict:
    """Az éjszakai lépés (a `server.py` 03:30-as hívása, szálon). SOHA nem dob. `arnyek` módban csak számol."""
    try:
        m = mod()
        if m == "ki":
            return {"kihagyva": "SKILL_KURATOR=ki"}
        if not kell_futnia(most, kv):
            return {"kihagyva": "nem esedékes"}
        r = futtat(konyvtar, most=most, proba=(m == "arnyek"), kv=kv)
        logger.info("kurátor: %s (%s)", r["summary"], m)
        return r
    except Exception as e:  # noqa: BLE001 — a cron-szál menjen tovább
        logger.warning("kurátor: az éjszakai lépés hibával (%s: %s)", type(e).__name__, str(e)[:200])
        return {"hiba": type(e).__name__}


def utolso_sor(kv=None) -> str:
    """Az utolsó éles menet egy mondata (üres, ha nem történt semmi) — a tanulókör napi sorához."""
    return str(load_state(kv).get("utolso_sor") or "")


# ══ A KOMMANDANT MŰVELETEI (Hermes hermes_cli/curator.py — CLI nélkül) ═══════════════════════════════════════════

def atad(nev: str, hatokor: str = SK.KOMMANDANT, konyvtar: SK.Konyvtar | None = None) -> tuple[bool, str]:
    """Hermes `adopt_skill`: a Kommandant a kurátorra bíz egy skillt (`created_by: agent`). A telepített, az
    útmutató és a nem létező nem adható át; az óra nem indul újra."""
    kv = konyvtar or SK.konyvtar()
    with kv.tar.tranzakcio(ir=True) as t:
        if t.fajl(hatokor, nev, "SKILL.md") is None:
            if nev in kv.utmutatok():
                return False, f"'{nev}' útmutató (a repó része) — a kurátor nem kezeli"
            return False, f"nincs ilyen skill: '{nev}'"
        rec = SK._backfilled(t.allapot(hatokor, nev))
        if rec.get("created_by") == "installed":
            return False, f"'{nev}' telepített skill; a forrása gondozza"
        if SK._is_curator_managed_record(rec):
            return True, f"'{nev}' már a kurátor kezelésében van"
        rec["created_by"] = "agent"
        t.allapot_ir(hatokor, nev, rec)
    return True, f"'{nev}' átadva a kurátornak (ezentúl az életciklusát ő viszi; visszahozható)"


def kezi_archival(napok: int | None = None, *, proba: bool = False, most: datetime | None = None,
                  konyvtar: SK.Konyvtar | None = None) -> list[str]:
    """Hermes `curator prune`: a legalább `napok` napja tétlen kurátor-kezelt skillek archiválása (a kitűzött és a
    zárolt kimarad). `proba`: csak a lista. → a nevek (`hatókör/név`)."""
    kv = konyvtar or SK.konyvtar()
    napok = max(1, int(napok or archival_nap()))
    most = most or datetime.now(UTC)
    hatar = (most - timedelta(days=napok)).timestamp()
    ki = []
    with kv.tar.tranzakcio(ir=not proba) as t:
        for h, n, rec in _kezelt_sorok(t):
            if rec.get("pinned") or rec.get("locked") or rec.get("state") == SK.STATE_ARCHIVED:
                continue
            horgony = SK.iso_epoch(SK.latest_activity_at(rec)) or SK.iso_epoch(rec.get("created_at"))
            if horgony and horgony <= hatar:
                ki.append(f"{h}/{n}")
                if not proba:
                    kv._archival_tx(t, h, n, SK.IrasKor(forras=SK.FORRAS_KOMMANDANT, hatokor=h, irhat=True),
                                    evidence={"ok": f"kézi archiválás: {napok} napja tétlen"})
    return ki


def allapot_jelentes(konyvtar: SK.Konyvtar | None = None, kv=None) -> dict:
    """Hermes `curator status`: a kapcsoló, az utolsó futás, és a kezelt skillek állapot szerint."""
    kvt = konyvtar or SK.konyvtar()
    with kvt.tar.tranzakcio() as t:
        sor = _kezelt_sorok(t)
    st = load_state(kv)
    return {"mod": mod(), "elavult_nap": elavult_nap(), "archival_nap": archival_nap(),
            "intervallum_ora": intervallum_ora(), "utolso_futas": st.get("last_run_at"),
            "osszegzes": st.get("last_run_summary"), "futasok": st.get("run_count"), "szunet": st.get("paused"),
            "kezelt": len(sor),
            "allapot": {a: sum(1 for *_, r in sor if (r.get("state") or SK.STATE_ACTIVE) == a)
                        for a in (SK.STATE_ACTIVE, SK.STATE_STALE, SK.STATE_ARCHIVED)},
            "kituzott": [f"{h}/{n}" for h, n, r in sor if r.get("pinned")],
            "zarolt": [f"{h}/{n}" for h, n, r in sor if r.get("locked")]}
