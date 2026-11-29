"""TANULÓ-BEKÖTÉS (2026-11-29) — a tanuló éjszakai lépése, a heti jelentés szakasza, a kabin „Tanuló” kártyája és a
tanuló jelei a Fabernek. A számolás a `tanulo.py`-ban van; ez a modul a Bridge felé néző, SOHA nem dobó kapcsolódás.

MIÉRT
-----
A Kommandant (11-29): a tanulónak nincs saját ügynöke — a számolás a Bridge-ben fut (kód, modell nélkül), a cselekvés
Faberé. A `tanulo.py` megmondja, hol térne el a kézi szinttáblától, és melyik osztályban nem a modell a szűk
keresztmetszet; eddig ezt senki nem futtatta, nem jelentette, és nem vitte el a Fabernek (01/6–9, 09).

MIT AD (a szerződés: a `server.py` és a kabin erre kódol)
---------------------------------------------------------
Minden függvény SOHA nem dob: hibánál figyelmeztetés a naplóba és értelmes üres eredmény. Paraméterek (a teszthez):
`nyomtar=None` (alap: `nyom.nyomtar()`), `tar=None` (alap: `pgtar.kv()`), `most=None` (unix mp).

* `ejszakai()` — a 03:30-as cron-lépés: `tanulo.frissit`, aztán a „nem a modell a szűk keresztmetszet” ítéletű
  osztályokból (a `tanulo.dont` indoka; a `tanulo.jelentes` is így szűr) EGY-EGY kérelem a Fabernek a HOPSZ kapuján
  át (`hopsz.jelez`, `forras="tanulo"`): ismétlés-tiltás 7 napig (aláírás: `tanulo|<osztály>|<táblaszint>`), közös
  napi plafon (`HOPSZ_NAPI_MAX`), `HOPSZ_AUTO`, aláírt relay (`faber_relay.tovabbit`). Vissza:
  `{"nyomok", "osztalyok", "elteresek", "kerelmek": [Bridge-üzenet id], "kihagyva": ["<osztály>: <ok>"]}`.
* `heti_jelentes()` — a hétfő reggeli jelentés szakasza: `tanulo.jelentes` (a havi hatással) + az első 5
  eljárás-jelölt (eszközsor nyíllal, gyakoriság, átlagos siker, osztályok). Eltérés és jelölt nélkül EGY mondat.
  A tábla a tárolt; ha még nincs, a nyomokból számolva, mentés nélkül.
* `havi_korok(nyomok)` — osztály → körszám az utolsó 30 napból (a havi megtakarítás szorzója).
* `kabin_allapot()` — a kabin „Tanuló” kártyájának adata, csak olvasás, 60 mp-es gyorstárral (a kabin 5–10
  mp-enként kérdez; ne menjen minden lekérdezés a Postgresre). `gyorstar_urit()` a tesztnek és az éjszakai lépésnek.

ADATVÉDELEM
-----------
A Fabernek menő kérelem ÖSSZESÍTÉS: osztály, szintenként n és sikerarány, a leggyakrabban hibázó eszközök NEVE és
száma, a jelek gyakorisága, a Kommandant −1-es jeleinek száma. A Kommandant nyers kérdésszövege (`Nyom.kerdes`) SEHOL
nem kerül bele — se a kérelembe, se a heti jelentésbe (az eljárás-jelöltek példakérdései sem), se a kabin adatába.
A szöveg a `hopsz.kitakar`-on is átmegy. A nyomot LLM nem olvassa: minden lépés determinisztikus.

BEKÖTÉS
-------
* `server._cron_loop`: naponta egyszer 03:30 (Budapest) → `tanulo_bekotes.ejszakai()`; a HOPSZ-ot előbb a
  `hopsz.beallit(...)` köti be — ha nincs bekötve, a kérelem kimarad, és a `kihagyva` kimondja.
* a hétfő reggeli jelentés (a Nachtschicht-jelentés mintájára) → `tanulo_bekotes.heti_jelentes()`.
* `/api/ui/allapot` → `tanulo_bekotes.kabin_allapot()` (szinkron, Postgres-olvasás: async útról `asyncio.to_thread`).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from datetime import datetime, timezone

import nyom
import pgtar
import tanulo

logger = logging.getLogger("tanulo_bekotes")

NAP_S = 86400
HAVI_NAP = 30
SZUK_JEL = "szűk keresztmetszet"         # a `tanulo.dont` indokában; a `tanulo.jelentes` is ezzel szűr
JELEK = ("ures", "hiany", "csonka", "korplafon", "tartalek", "eszkozhiba")
HIBAZO_MAX = 5
JELOLT_MAX = 5
KABIN_GYORSTAR_S = 60                    # 0 = kikapcsolva
URES_JELENTES = "Tanuló: még nincs elég nyom."
FELADAT = "Derítsd ki, eszköz, prompt vagy adat hibája-e, és javítsd; teszt a hibára."


# ══ SEGÉDEK ═════════════════════════════════════════════════════════════════════════════════════════════════════

def _nyomtar(nyomtar):
    return nyomtar if nyomtar is not None else nyom.nyomtar()


def _iso(ts: float) -> str | None:
    if not ts:
        return None
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo("Europe/Budapest")).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _eszkoznev(s) -> str:
    """Az eszköz neve a kérelembe: csak névkarakterek, legfeljebb 40 (a modell kitalált eszköznevébe se kerüljön
    szöveg)."""
    nev = "".join(c for c in str(s or "") if c.isalnum() or c in "_.:/-")[:40]
    return nev or "?"


def _nevelo(s: str) -> str:
    return "az" if (s[:1].lower() in "aáeéiíoóöőuúüű") else "a"


def _szazalek(x: float) -> str:
    return f"{x:.0%}"


def gyanus_dontesek(t: tanulo.Tabla) -> list[tanulo.Dontes]:
    """A „nem a modell a szűk keresztmetszet” ítéletű osztályok (ugyanaz a szűrő, mint a `tanulo.jelentes`-ben),
    a legtöbb minősített körrel bíró elöl (a napi plafonnál az a fontosabb)."""
    ki = [d for d in t.dontesek.values() if d.javasolt == d.tabla_szint and SZUK_JEL in (d.indok or "")]
    return sorted(ki, key=lambda d: (-sum(int(b.get("n") or 0) for b in (d.bizonyitek or {}).values()), d.osztaly))


def elteresek(t: tanulo.Tabla) -> list[tanulo.Dontes]:
    return list(tanulo.sorok_rendez([d for d in t.dontesek.values() if d.javasolt != d.tabla_szint]))


# ══ A FABER-KÉRELEM (összesítés, nyers kérdésszöveg nélkül) ═════════════════════════════════════════════════════

def osszesites(d: tanulo.Dontes, nyomok) -> dict:
    """Egy gyanús osztály összesítése a nyomaiból. Kérdésszöveget nem olvas ki."""
    sajat = [n for n in nyomok if n.osztaly == d.osztaly]
    hibak = Counter(_eszkoznev(e) for n in sajat for e in (n.eszkoz_hibak or []))
    jelek = {k: sum(1 for n in sajat if (n.jelek or {}).get(k)) for k in JELEK}
    return {
        "osztaly": d.osztaly,
        "tabla_szint": d.tabla_szint,
        "szintek": {sz: {"n": int(b.get("n") or 0), "arany": float(b.get("arany") or 0.0)}
                    for sz, b in sorted((d.bizonyitek or {}).items(),
                                        key=lambda kv: tanulo.SZINTEK.index(kv[0]) if kv[0] in tanulo.SZINTEK else 9)},
        "hibazo_eszkozok": hibak.most_common(HIBAZO_MAX),
        "jelek": {k: v for k, v in jelek.items() if v},
        "minusz": sum(1 for n in sajat if n.visszajelzes is not None and n.visszajelzes < 0),
        "korok": len(sajat),
        "nap": tanulo.ABLAK_NAP,
    }


def osszesites_szoveg(o: dict) -> str:
    szintek = " · ".join(f"{sz} n={b['n']}, {_szazalek(b['arany'])}" for sz, b in o["szintek"].items()) or "—"
    hibazo = ", ".join(f"{nev} {db}×" for nev, db in o["hibazo_eszkozok"]) or "nincs"
    jelek = ", ".join(f"{k} {v}" for k, v in o["jelek"].items()) or "nincs"
    return (f"Szintenként: {szintek} (a kézi tábla: {o['tabla_szint']}). Leggyakrabban hibázó eszközök: {hibazo}. "
            f"Jelek a körökben: {jelek}. A Kommandant −1-es jele: {o['minusz']} körön. "
            f"Az utolsó {o['nap']} nap {o['korok']} köréből.")


def kerelem_szoveg(o: dict) -> str:
    osztaly = o["osztaly"]
    return (f"TANULÓ (automatikus): {_nevelo(osztaly)} {osztaly} osztály mérten rossz, és az erősebb szint sem javít "
            f"rajta — nem a modell a szűk keresztmetszet. {osszesites_szoveg(o)} {FELADAT}")


def _kihagyas_oka(lelet, most: float) -> str:
    """Miért nem ment a kérelem (a `hopsz.jelez` None-ja mögül, csak a jelentéshez)."""
    import hopsz
    if not hopsz.aktiv():
        return "HOPSZ_AUTO=0 — a Faber-kérelmek kikapcsolva"
    get_db = hopsz._DEPS.get("get_db")
    if not (get_db and hopsz._DEPS.get("memoria_ir")):
        return "a HOPSZ nincs bekötve (hopsz.beallit)"
    try:
        d = hopsz._allapot_olvas(get_db)
        ido = d.get("alairasok", {}).get(lelet.alairas)
        if ido is not None and most - float(ido) < hopsz.DUPLA_TILTAS_S:
            return "ugyanerre az osztályra 7 napon belül már ment kérelem"
        if d.get("nap") == hopsz._bp_nap(most) and int(d.get("db") or 0) >= hopsz.napi_max():
            return f"a napi plafon ({hopsz.napi_max()}) betelt"
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a HOPSZ-állapot nem olvasható (%s)", type(e).__name__)
    return "a HOPSZ kapuja nem engedte (nincs Telegram-token, vagy a relay nem írt)"


def _kerelem(d: tanulo.Dontes, nyomok, most: float) -> tuple[int | None, str]:
    import hopsz
    o = osszesites(d, nyomok)
    lelet = hopsz.Lelet(tipus="hiany", eszkoz=f"tanuló · {d.osztaly}", hibatipus="szuk_keresztmetszet",
                        hiba=hopsz._vag(osszesites_szoveg(o), hopsz.HIBA_MAX),
                        ok="a tanuló: az osztály rossz, és az erősebb szint sem javít",
                        kulcs=f"tanulo|{d.osztaly}|{d.tabla_szint}")
    mid = hopsz.jelez(lelet, feladat=f"a tanuló éjszakai lépése ({d.osztaly})", probalt="—", most=most,
                      forras="tanulo", szoveg=kerelem_szoveg(o))
    return mid, ("" if mid else _kihagyas_oka(lelet, most))


# ══ 1. AZ ÉJSZAKAI LÉPÉS ════════════════════════════════════════════════════════════════════════════════════════

def ejszakai(*, nyomtar=None, tar=None, most: float | None = None) -> dict:
    """A 03:30-as cron-lépés: a tábla frissítése, aztán a gyanús osztályokból kérelem a Fabernek. SOHA nem dob."""
    ki = {"nyomok": 0, "osztalyok": 0, "elteresek": 0, "kerelmek": [], "kihagyva": []}
    most = time.time() if most is None else most
    try:
        nt = _nyomtar(nyomtar)
        t = tanulo.frissit(nt, tar if tar is not None else pgtar.kv(), most=most)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: az éjszakai frissítés nem sikerült (%s: %s)", type(e).__name__, str(e)[:200])
        ki["kihagyva"].append(f"tábla: a frissítés nem sikerült ({type(e).__name__})")
        return ki
    gyorstar_urit()
    ki.update(nyomok=t.nyomok, osztalyok=len(t.dontesek), elteresek=len(elteresek(t)))
    gyanus = gyanus_dontesek(t)
    if not gyanus:
        logger.info("tanulo_bekotes: %d nyom, %d osztály, %d eltérés; nincs gyanús osztály", t.nyomok,
                    len(t.dontesek), ki["elteresek"])
        return ki
    try:
        nyomok = nt.listaz(tol=most - tanulo.ABLAK_NAP * NAP_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a nyomok nem olvashatók az összesítéshez (%s)", type(e).__name__)
        ki["kihagyva"] += [f"{d.osztaly}: a nyomok nem olvashatók az összesítéshez" for d in gyanus]
        return ki
    for d in gyanus:
        try:
            mid, ok = _kerelem(d, nyomok, most)
        except Exception as e:  # noqa: BLE001
            mid, ok = None, f"hiba a kérelemben ({type(e).__name__})"
            logger.warning("tanulo_bekotes: a(z) %s kérelme hibával (%s: %s)", d.osztaly, type(e).__name__,
                           str(e)[:200])
        if mid:
            ki["kerelmek"].append(mid)
        else:
            ki["kihagyva"].append(f"{d.osztaly}: {ok}")
    logger.info("tanulo_bekotes: %d nyom, %d osztály, %d eltérés; Faber-kérelem: %d, kihagyva: %d", t.nyomok,
                len(t.dontesek), ki["elteresek"], len(ki["kerelmek"]), len(ki["kihagyva"]))
    return ki


# ══ 2. A HETI JELENTÉS SZAKASZA ═════════════════════════════════════════════════════════════════════════════════

def havi_korok(nyomok, *, most: float | None = None) -> dict[str, int]:
    """osztály → körszám az utolsó 30 napból (a minősítetlen is: a megtakarítás minden körre áll). Csak a modellt
    hívó körök számítanak (van `szint`): az LLM nélküli kör (nyugta, gomb, `llm_nelkul`) a szintváltásból nem spórol."""
    try:
        tol = (time.time() if most is None else most) - HAVI_NAP * NAP_S
        return dict(Counter(n.osztaly for n in nyomok
                            if n.osztaly and n.kezdet >= tol and n.szint in tanulo.SZINTEK
                            and not n.jelek.get("llm_nelkul")))
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes.havi_korok: %s", e)
        return {}


def automatizmus_koltes(nev: str | None = None, *, nap: int = HAVI_NAP, nyomtar=None,
                       most: float | None = None) -> dict:
    """A modell nélküli lépések (automatizmus.py, 07/D) futásai a nyomból, csak összesítve (kérdésszöveg nélkül): futás,
    modellhívás, költség, és a havi vetítés (30 napra arányosítva az első futás óta). Sosem dob."""
    most = time.time() if most is None else most
    cel = f"automatizmus/{nev}" if nev else "automatizmus/"
    try:
        sorok = [n for n in _nyomtar(nyomtar).listaz(tol=most - nap * NAP_S, cel_elotag=cel)
                 if not nev or n.cel == cel]
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes.automatizmus_koltes: %s", e)
        sorok = []
    usd = sum(float(n.usd or 0.0) for n in sorok)
    elso = min((n.kezdet for n in sorok), default=None)
    napok = min(float(nap), max(1.0, (most - elso) / NAP_S)) if elso else float(nap)
    return {"futas": len(sorok), "modell_hivasok": sum(int(n.hivasok or 0) for n in sorok), "usd": round(usd, 6),
            "havi_vetites_usd": round(usd / napok * 30, 4) if sorok else 0.0, "nap": nap}


def _jelolt_sor(j: tanulo.EljarasJelolt) -> str:
    osztalyok = list(j.osztalyok or [])
    o = ", ".join(osztalyok[:3]) + (f" (+{len(osztalyok) - 3})" if len(osztalyok) > 3 else "")
    return (f"• {' → '.join(_eszkoznev(e) for e in j.eszkozsor)}: {j.gyakorisag} kör, átlagos siker "
            f"{_szazalek(j.atlag_siker)}" + (f", osztály: {o}" if o else "") + ".")


def heti_jelentes(*, nyomtar=None, tar=None, most: float | None = None) -> str:
    """A hétfő reggeli jelentés tanuló-szakasza. Eltérés és jelölt nélkül EGY mondat. SOHA nem dob."""
    most = time.time() if most is None else most
    try:
        nyomok = _nyomtar(nyomtar).listaz(tol=most - tanulo.ABLAK_NAP * NAP_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a nyomok nem olvashatók a heti jelentéshez (%s)", type(e).__name__)
        nyomok = []
    try:
        t = tanulo.tabla(tar)
        if not t.keszult:                       # még nem készült éjszakai tábla: a nyomokból, mentés nélkül
            t = tanulo.tabla_keszit(nyomok, most=most)
        try:
            jeloltek = tanulo.eljaras_jeloltek(nyomok)[:JELOLT_MAX]
        except Exception as e:  # noqa: BLE001
            logger.warning("tanulo_bekotes: az eljárás-jelöltek hibával (%s)", type(e).__name__)
            jeloltek = []
        if not t.dontesek and not jeloltek:
            return URES_JELENTES
        if t.dontesek and not elteresek(t) and not jeloltek:
            gyanus = gyanus_dontesek(t)
            return (f"Tanuló ({tanulo.mod_nev()}): {t.nyomok} nyom, {len(t.dontesek)} osztály, nincs eltérés a kézi "
                    f"táblától, és nincs eljárás-jelölt"
                    + (f"; ⚠ nem a modell a szűk keresztmetszet: {', '.join(d.osztaly for d in gyanus)}" if gyanus
                       else "") + ".")
        sorok = [tanulo.jelentes(t, havi_korok=havi_korok(nyomok, most=most))]
        if jeloltek:
            sorok.append("Eljárás-jelöltek (ismétlődő, sikeres eszközsorok):")
            sorok += [_jelolt_sor(j) for j in jeloltek]
        return "\n".join(sorok)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a heti jelentés hibával (%s: %s)", type(e).__name__, str(e)[:200])
        return URES_JELENTES


def eljaras_jeloltek(*, nyomtar=None, most: float | None = None) -> list:
    """A heti eljárás-felfedezés bemenete (11-29, Opus-prompt 04: `eljaras_bekotes.heti_jeloltek`): az utolsó
    `tanulo.ABLAK_NAP` nap ismétlődő, sikeres eszközsorai (`tanulo.eljaras_jeloltek`), a példakérdésekkel. A példák
    CSAK a Sonnet-kitöltőhöz mennek (Claude, a vázlat kitöltéséhez); a kabin kártyájába és a jelentésbe nem kerülnek.
    Hibánál üres lista. SOHA nem dob."""
    most = time.time() if most is None else most
    try:
        return tanulo.eljaras_jeloltek(_nyomtar(nyomtar).listaz(tol=most - tanulo.ABLAK_NAP * NAP_S))
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: az eljárás-jelöltek nem olvashatók (%s)", type(e).__name__)
        return []


# ══ 3. A KABIN „TANULÓ” KÁRTYÁJA ════════════════════════════════════════════════════════════════════════════════

_GYORSTAR: dict = {}            # (nyomtár, tár) azonosító → (idő, állapot)
_GYORSTAR_ZAR = threading.Lock()


def gyorstar_urit() -> None:
    with _GYORSTAR_ZAR:
        _GYORSTAR.clear()


def _ures_allapot() -> dict:
    return {"mod": "arnyek", "felfedezes": 0, "pg": False, "nyomok": 0, "nyomok_30nap": 0, "minositett_30nap": 0,
            "visszajelzes_30nap": {"plusz": 0, "minusz": 0}, "osztalyok": 0, "keszult": None, "elteresek": [],
            "gyanus": [], "jelentes": URES_JELENTES}


def _allapot(nyomtar, tar, most: float) -> dict:
    ki = _ures_allapot()
    try:
        ki.update(mod=tanulo.mod(), felfedezes=tanulo.felfedezes_szazalek(), pg=bool(pgtar.van()))
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a mód nem olvasható (%s)", type(e).__name__)
    nyomok = []
    try:
        nyomok = list(_nyomtar(nyomtar).listaz(tol=most - HAVI_NAP * NAP_S))
        ki.update(nyomok_30nap=len(nyomok), minositett_30nap=sum(1 for n in nyomok if n.siker() is not None),
                  visszajelzes_30nap={
                      "plusz": sum(1 for n in nyomok if n.visszajelzes is not None and n.visszajelzes > 0),
                      "minusz": sum(1 for n in nyomok if n.visszajelzes is not None and n.visszajelzes < 0)})
    except Exception as e:  # noqa: BLE001 — a nyomtár kiesése a kártyát nem viszi el
        logger.warning("tanulo_bekotes: a nyomtár nem olvasható a kabinnak (%s: %s)", type(e).__name__, str(e)[:200])
        nyomok = []
    try:
        t = tanulo.tabla(tar)
        ki.update(
            nyomok=int(t.nyomok), osztalyok=len(t.dontesek), keszult=_iso(t.keszult),
            elteresek=[{"osztaly": d.osztaly, "tabla_szint": d.tabla_szint, "javasolt": d.javasolt, "irany": d.irany,
                        "indok": d.indok, "megtakaritas_usd": d.megtakaritas_usd} for d in elteresek(t)],
            gyanus=[{"osztaly": d.osztaly, "indok": d.indok} for d in gyanus_dontesek(t)],
            jelentes=tanulo.jelentes(t, havi_korok=havi_korok(nyomok, most=most)) if t.dontesek else URES_JELENTES)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes: a tábla nem olvasható a kabinnak (%s: %s)", type(e).__name__, str(e)[:200])
    return ki


def kabin_allapot(*, nyomtar=None, tar=None, most: float | None = None) -> dict:
    """A kabin „Tanuló” kártyájának adata (csak olvasás). 60 mp-en belül a gyorstárból. SOHA nem dob."""
    most = time.time() if most is None else most
    kulcs = (id(nyomtar) if nyomtar is not None else 0, id(tar) if tar is not None else 0)
    try:
        with _GYORSTAR_ZAR:
            volt = _GYORSTAR.get(kulcs)
        if volt is not None and KABIN_GYORSTAR_S > 0 and 0 <= most - volt[0] < KABIN_GYORSTAR_S:
            return _masolat(volt[1])
        ertek = _allapot(nyomtar, tar, most)
        with _GYORSTAR_ZAR:
            _GYORSTAR[kulcs] = (most, ertek)
        return _masolat(ertek)
    except Exception as e:  # noqa: BLE001
        logger.warning("tanulo_bekotes.kabin_allapot: %s", e)
        return _ures_allapot()


def _masolat(d: dict) -> dict:
    """A hívó a gyorstárban levő példányt ne írhassa át."""
    return {**d, "visszajelzes_30nap": dict(d["visszajelzes_30nap"]), "elteresek": [dict(x) for x in d["elteresek"]],
            "gyanus": [dict(x) for x in d["gyanus"]]}
