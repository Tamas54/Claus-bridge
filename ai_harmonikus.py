"""AI-FELKÉSZÜLTSÉG ÉS HARMONIKUS NÖVEKEDÉS (Faber #48, 2026-12-16) — az EU-országok összevetése: ahol az AI-ra
felkészültebbek, ott együtt jár-e a termelékenység javulása a foglalkoztatás és az életminőség javulásával?

MIÉRT
-----
A Kommandant (12-16, válasz Éva — Harmonikus Növekedésért Alapítvány — dec. 15-i kutatástervező táblázatára): „Én az AI-t
nem új súlyként építeném be az indexbe, hanem azt vizsgálnám, hogy az AI-ra felkészültebb országokban milyen társadalmi
eredményekkel jár együtt a termelékenység növekedése.” Külön a felkészültség (digitális készség) és a tényleges használat
(a vállalatok AI-használata); a korábbi súlyozási ötlet ellenőrzés marad: ugyanazt látjuk-e más társadalmi súlyokkal?
Nem az AI hatását bizonyítjuk: azt mutatjuk meg, hol társul a technológiai előny szélesebb társadalmi javulással, és
hol nem. Az ábra az országjelentések közös összehasonlító ábrája.

HOGYAN
------
* ADAT (előbb adat): hat Eurostat-mutató az EU27-re (`MUTATOK`), a StatData-rétegen át (`_statdata_client`); ha az
  nincs bekötve (`STATDATA_URL`) vagy hibázik, az Eurostat nyilvános JSON-stat API-ja közvetlenül (kulcs nélkül).
  Mutatónként rögzítve, melyik út adta és melyik évet. A nem egyértelmű válasz (egy országra és évre két érték, csonka
  válasz) hangos hiba, nem csendes felülírás.
* AZONOS ABLAK: a változás minden országnál ugyanarra a két évre szól (a `tol`-tól az első, a végén a legutóbbi év,
  amelyre az EU27 legalább kétharmada közölt). Akinél valamelyik év hiányzik, az abból a mutatóból kimarad (kimondva).
* DETERMINISZTIKUS SZÁMÍTÁS, LLM nélkül: Spearman-féle rangkorreláció, permutációs p-érték rögzített maggal; a
  társadalmi javulás a társadalmi mutatók változásának z-pontszámából súlyozott átlag (a szegénységi kockázatnál a
  csökkenés a javulás). Négy csoport a mediánoknál (harmonikus / termelékenység társadalmi javulás nélkül / társadalmi
  javulás termelékenység nélkül / lemaradó), külön az AI-használatban és a felkészültségben élen állókra.
* FELZÁRKÓZÁS SZŰRVE: a szegényebb országok gyorsabban javulnak, és náluk kevesebb a vállalati AI (12-16, az első éles
  próba: RO, PL, CY, HR, BG). Ezért a fő párok a kiinduló fejlettséggel (GDP/fő, PPS, a bázisévben) szűrt parciális
  rangkorrelációval is szerepelnek.
* SÚLYÉRZÉKENYSÉG: egyenlő súly, minden társadalmi mutató 50%-kal kiemelve, és 200 véletlen súlyrend (Dirichlet,
  rögzített mag): a korrelációk tartománya, az előjel tartóssága, és országonként, hogy a súlyrendek hány százalékában
  marad ugyanabban a csoportban.
* ÁBRA (matplotlib, PNG): két panel — AI-használat → termelékenység, termelékenység → társadalmi javulás; a pont színe a
  digitális készség (egy kék skála), a kiemelt ország (alapból HU) sötét körrel és névvel. A szaggatott vonal az EU-medián.

MIT AD
------
`gyujt()` (async, sosem dob) → nyers adat; `elemez()` → eredmény; `jelentes()` → magyar Markdown, számmal és forrással;
`abra_png()` → PNG vagy None; `futtat()` → a három együtt. Parancssor (a repó gyökeréből):
    ~/Claus/claus-bridge-mcp/.venv/bin/python ai_harmonikus.py --kiemelt HU --tol 2021 --ki ~/Documents/hna
→ `ai_harmonikus_<kezdőév>_<záróév>.md`, `.png` és `.json` (az adat és az eredmény; `--adat` újraszámolja hálózat
nélkül, más súllyal: `--suly foglalkoztatas=0.5,szegenyseg=0.25,realjovedelem=0.25`). Adatbázist nem ír.

KORLÁT (a jelentés is kimondja)
* Legfeljebb 27 ország: a korreláció együttjárás, nem ok; a p-érték tájékoztató.
* A társadalmi mutatók a HNA-index helyettesítői, amíg az index összetevői nincsenek itt; a `MUTATOK` listába a valódi
  összetevők beírhatók (Eurostat-kód + szűrő + irány), a számítás változatlan.
* A Feldwebel még nem hívja: új eszközhöz a bizalmi kapu (`bizalom.py`, védett fájl) egy sora kell
  (`"ai_harmonikus": "olvas"`), azt a Faber nem írhatja.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import logging
import math
import os
import random
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

logger = logging.getLogger("ai_harmonikus")

EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
EUROSTAT_LINK = "https://ec.europa.eu/eurostat/databrowser/view/{tabla}/default/table"
FORRAS_STATDATA = "StatData (Eurostat)"
FORRAS_EUROSTAT = "Eurostat (közvetlen)"

#: a bázisév alapja: 2021 az első év, amelyre a vállalati AI-használat és az új digitáliskészség-felmérés is van
ALAP_TOL = 2021
#: a záróév az a legutóbbi év, amelyre az EU27 legalább ekkora része közölt (a kezdőév ugyanígy)
LEFEDETTSEG = 2 / 3
#: ennél kevesebb ország mellett nincs korreláció (a felezett minta is legalább ennyi)
MIN_N = 8
PERMUTACIO = 2000
VELETLEN_SULYREND = 200
MAG = 48
#: a csoport akkor „stabil”, ha a súlyrendek legalább ekkora részében ugyanaz
STABIL_KUSZOB = 0.8

#: EU27: kód → (magyar név, az Eurostat angol címkéje — a StatData címkével adja vissza az országot)
EU27: dict[str, tuple[str, str]] = {
    "BE": ("Belgium", "Belgium"), "BG": ("Bulgária", "Bulgaria"), "CZ": ("Csehország", "Czechia"),
    "DK": ("Dánia", "Denmark"), "DE": ("Németország", "Germany"), "EE": ("Észtország", "Estonia"),
    "IE": ("Írország", "Ireland"), "EL": ("Görögország", "Greece"), "ES": ("Spanyolország", "Spain"),
    "FR": ("Franciaország", "France"), "HR": ("Horvátország", "Croatia"), "IT": ("Olaszország", "Italy"),
    "CY": ("Ciprus", "Cyprus"), "LV": ("Lettország", "Latvia"), "LT": ("Litvánia", "Lithuania"),
    "LU": ("Luxemburg", "Luxembourg"), "HU": ("Magyarország", "Hungary"), "MT": ("Málta", "Malta"),
    "NL": ("Hollandia", "Netherlands"), "AT": ("Ausztria", "Austria"), "PL": ("Lengyelország", "Poland"),
    "PT": ("Portugália", "Portugal"), "RO": ("Románia", "Romania"), "SI": ("Szlovénia", "Slovenia"),
    "SK": ("Szlovákia", "Slovakia"), "FI": ("Finnország", "Finland"), "SE": ("Svédország", "Sweden"),
}
_ANGOL = {angol.lower(): kod for kod, (_, angol) in EU27.items()}


@dataclass
class Mutato:
    kulcs: str
    nev: str
    rovid: str
    csoport: str              # felkeszultseg | hasznalat | termelekenyseg | tarsadalmi | kiindulas
    tabla: str                # Eurostat-kód
    szuro: dict = field(default_factory=dict)
    mertek: str = "szint"     # szint (a záróévben) | kezdo (a kezdőévben) | pp (változás százalékpontban) |
    #                           szazalek (változás %-ban)
    irany: int = 1            # +1: a növekedés a jó; -1: a csökkenés
    egyseg: str = ""


MUTATOK: tuple[Mutato, ...] = (
    Mutato("digitalis_keszseg", "Legalább alapszintű digitális készség", "digitális készség", "felkeszultseg",
           "isoc_sk_dskl_i21", {"indic_is": "I_DSK2_BAB", "ind_type": "IND_TOTAL", "unit": "PC_IND"},
           egyseg="a 16–74 évesek %-a"),
    Mutato("ai_vallalat", "AI-t használó vállalatok", "AI-használat", "hasznalat",
           "isoc_eb_ai", {"indic_is": "E_AI_TANY", "size_emp": "GE10", "unit": "PC_ENT", "nace_r2": "C10-S951_X_K"},
           egyseg="a legalább 10 fős vállalatok %-a"),
    Mutato("termelekenyseg", "Reál munkatermelékenység ledolgozott óránként", "termelékenység", "termelekenyseg",
           "nama_10_lp_ulc", {"na_item": "RLPR_HW", "unit": "I20"}, mertek="szazalek", egyseg="változás, %"),
    Mutato("foglalkoztatas", "Foglalkoztatási ráta (20–64 évesek)", "foglalkoztatás", "tarsadalmi",
           "lfsi_emp_a", {"indic_em": "EMP_LFS", "age": "Y20-64", "sex": "T", "unit": "PC_POP"}, mertek="pp",
           egyseg="változás, százalékpont"),
    Mutato("szegenyseg", "Szegénység vagy társadalmi kirekesztődés kockázata", "szegénységi kockázat", "tarsadalmi",
           "ilc_peps01n", {"unit": "PC", "age": "TOTAL", "sex": "T"}, mertek="pp", irany=-1,
           egyseg="változás, százalékpont (a csökkenés a javulás)"),
    Mutato("realjovedelem", "A háztartások egy főre jutó reál rendelkezésre álló jövedelme", "reáljövedelem",
           "tarsadalmi", "tepsr_wc310", {"na_item": "B6G_R_HAB_2008"}, mertek="szazalek", egyseg="változás, %"),
    # 12-16, az első éles próba: a felzárkózó országok (RO, PL, CY, HR, BG) gyorsabban javulnak, és náluk kevesebb a
    # vállalati AI — a kiinduló fejlettség nélkül az AI-használat és a társadalmi javulás negatív kapcsolata félrevezet.
    # Ezért szűrő (parciális korreláció), nem a kérdés része; ha hiányzik, a szűrt rész kimarad (kimondva).
    Mutato("fejlettseg", "Egy főre jutó GDP vásárlóerő-paritáson", "kiinduló fejlettség", "kiindulas",
           "tec00114", {"indic_ppp": "VI_PPS_EU27_2020_HAB", "ppp_cat18": "GDP"}, mertek="kezdo",
           egyseg="EU27 = 100, a bázisévben"),
)
TARSADALMI: tuple[str, ...] = tuple(m.kulcs for m in MUTATOK if m.csoport == "tarsadalmi")

CSOPORTOK: dict[str, str] = {
    "harmonikus": "harmonikus: a termelékenység és a társadalmi javulás is a medián felett",
    "csak_termelekenyseg": "a termelékenység a medián felett, a társadalmi javulás alatta",
    "csak_tarsadalmi": "a társadalmi javulás a medián felett, a termelékenység alatta",
    "lemarado": "mindkettő a medián alatt",
}
CSOPORT_ROVID = {"harmonikus": "harmonikus", "csak_termelekenyseg": "csak termelékenység",
                 "csak_tarsadalmi": "csak társadalmi", "lemarado": "lemaradó"}


def mutato(kulcs: str) -> Mutato:
    for m in MUTATOK:
        if m.kulcs == kulcs:
            return m
    raise KeyError(kulcs)


# ══ 1. ADAT ══════════════════════════════════════════════════════════════════════════════════════════════════════

def _ev(v) -> int | None:
    s = str(v or "").strip()[:4]
    return int(s) if len(s) == 4 and s.isdigit() else None


def orszagkod(cimke: str) -> str | None:
    """Az Eurostat országkódja vagy angol címkéje („Germany (until 1990 former territory of the FRG)”) → EU27-kód."""
    s = str(cimke or "").strip()
    if s in EU27:
        return s
    return _ANGOL.get(s.split("(")[0].strip().lower())


def _beir(ki: dict, kod: str | None, ev: int | None, ertek) -> None:
    if kod not in EU27 or ev is None or not isinstance(ertek, (int, float)) or isinstance(ertek, bool):
        return
    regi = ki.setdefault(kod, {}).get(ev)
    if regi is not None and abs(regi - float(ertek)) > 1e-9:
        raise ValueError(f"nem egyértelmű válasz: {kod} {ev} két értékkel ({regi}, {ertek}) — a szűrő nem elég szűk")
    ki[kod][ev] = float(ertek)


def statdata_sorok(nyers) -> dict[str, dict[int, float]]:
    """A StatData `get_eurostat_data` válasza (címkés sorok) → {országkód: {év: érték}}. Hibás, csonka vagy nem
    egyértelmű válasz: ValueError."""
    d = json.loads(nyers) if isinstance(nyers, (str, bytes)) else nyers
    if not isinstance(d, dict):
        raise ValueError("StatData: nem értelmezhető válasz")
    if d.get("error"):
        raise ValueError(f"StatData: {str(d.get('error'))[:200]}")
    if d.get("truncated"):
        raise ValueError("StatData: a válasz csonka (500 sor) — szűkebb szűrő kell")
    dims = d.get("dimensions") or {}
    geo_cimke, ido_cimke = dims.get("geo"), dims.get("time")
    ki: dict[str, dict[int, float]] = {}
    for sor in d.get("data") or []:
        if not isinstance(sor, dict):
            continue
        geo = sor.get(geo_cimke) if geo_cimke else None
        ido = sor.get(ido_cimke) if ido_cimke else None
        if geo is None or ido is None:            # régebbi alak: a címkéből ismerjük fel
            for k, v in sor.items():
                kl = str(k).lower()
                if geo is None and ("geopolitical" in kl or kl == "geo"):
                    geo = v
                elif ido is None and kl.startswith("time") and "frequen" not in kl:
                    ido = v
        _beir(ki, orszagkod(geo), _ev(ido), sor.get("value"))
    if not ki:
        raise ValueError("StatData: nincs EU-országsor a válaszban")
    return ki


def jsonstat_sorok(d: dict) -> dict[str, dict[int, float]]:
    """Az Eurostat JSON-stat 2.0 válasza → {országkód: {év: érték}}. Ha a geón és az időn kívül más dimenziónak is több
    értéke van, a válasz nem egyértelmű: ValueError."""
    ids, meret, dims, ertekek = d.get("id") or [], d.get("size") or [], d.get("dimension") or {}, d.get("value")
    if not ids or not ertekek or "geo" not in ids or "time" not in ids:
        raise ValueError("Eurostat: üres vagy ismeretlen válasz")
    for k, s in zip(ids, meret):
        if k not in ("geo", "time") and s > 1:
            raise ValueError(f"Eurostat: a szűrő nem egyértelmű ({k}: {s} érték)")
    kodok = []
    for k in ids:
        idx = ((dims.get(k) or {}).get("category") or {}).get("index") or {}
        kodok.append({v: c for c, v in idx.items()} if isinstance(idx, dict) else dict(enumerate(idx)))
    gi, ti = ids.index("geo"), ids.index("time")
    parok = ertekek.items() if isinstance(ertekek, dict) else enumerate(ertekek)
    ki: dict[str, dict[int, float]] = {}
    for lap, ertek in parok:
        i, poz = int(lap), []
        for s in reversed(meret):
            poz.append(i % s)
            i //= s
        poz.reverse()
        _beir(ki, kodok[gi].get(poz[gi]), _ev(kodok[ti].get(poz[ti])), ertek)
    if not ki:
        raise ValueError("Eurostat: nincs EU-országsor a válaszban")
    return ki


def _szuro_szoveg(szuro: dict) -> str:
    return "&".join(f"{k}={v}" for k, v in szuro.items())


async def _statdata_hiv(m: Mutato, tol: int, ig: int | None) -> dict:
    import _statdata_client as sd
    if not sd.STATDATA_URL:
        raise RuntimeError("a StatData nincs bekötve (STATDATA_URL)")
    nyers = await sd.get_eurostat_data(dataset_code=m.tabla, geo=",".join(EU27), sinceTimePeriod=str(tol),
                                       untilTimePeriod=str(ig) if ig else "", filters=_szuro_szoveg(m.szuro))
    return statdata_sorok(nyers)


#: az Eurostat API néha átmeneti 5xx-et ad (12-16 mérve: a nama_10_lp_ulc egyszer 500, utána kétszer jó)
EUROSTAT_PROBA = 3


async def _eurostat_hiv(m: Mutato, tol: int, ig: int | None, *, varakozas: float = 2.0) -> dict:
    import httpx
    params = [("lang", "EN"), ("sinceTimePeriod", str(tol))] + [("geo", g) for g in EU27] + list(m.szuro.items())
    if ig:
        params.append(("untilTimePeriod", str(ig)))
    hiba = ""
    for proba in range(EUROSTAT_PROBA):
        if proba:
            await asyncio.sleep(varakozas * proba)
        try:
            async with httpx.AsyncClient(timeout=90) as c:
                r = await c.get(f"{EUROSTAT_API}/{m.tabla}", params=params)
        except (httpx.TransportError, httpx.TimeoutException) as e:
            hiba = f"hálózati hiba ({type(e).__name__})"
            continue
        if r.status_code == 200:
            return jsonstat_sorok(r.json())
        hiba = f"HTTP {r.status_code}"
        if r.status_code < 500:
            break
    raise ValueError(f"Eurostat: {hiba} ({EUROSTAT_PROBA if hiba.startswith(('HTTP 5', 'hál')) else 1} próba)")


async def gyujt(tol: int = ALAP_TOL, ig: int | None = None, *, forras: str = "auto",
                statdata_hiv=None, eurostat_hiv=None) -> dict:
    """Mutatónként {"sorok": {kód: {év: érték}}, "forras": út vagy None, "hiba": szöveg vagy None}. Sosem dob: a
    StatData hibája után az Eurostat közvetlenül jön (`forras="auto"`), és minden bukás szövegesen megmarad."""
    utak = []
    if forras in ("auto", "statdata"):
        utak.append((FORRAS_STATDATA, statdata_hiv or _statdata_hiv))
    if forras in ("auto", "eurostat"):
        utak.append((FORRAS_EUROSTAT, eurostat_hiv or _eurostat_hiv))

    async def egy(m: Mutato) -> dict:
        hibak = []
        for nev, hiv in utak:
            try:
                return {"sorok": await hiv(m, tol, ig), "forras": nev, "hiba": None, "kerulo": hibak}
            except Exception as e:  # noqa: BLE001 — a következő út jön, a hiba szövege megmarad
                hibak.append(f"{nev}: {str(e)[:200]}")
        return {"sorok": {}, "forras": None, "hiba": "; ".join(hibak) or "nincs adatút", "kerulo": hibak}

    try:
        eredmenyek = await asyncio.gather(*(egy(m) for m in MUTATOK))
    except Exception as e:  # noqa: BLE001
        return {m.kulcs: {"sorok": {}, "forras": None, "hiba": str(e)[:200]} for m in MUTATOK}
    return {m.kulcs: e for m, e in zip(MUTATOK, eredmenyek)}


# ══ 2. SZÁMÍTÁS (determinisztikus) ════════════════════════════════════════════════════════════════════════════════

def _lefedett_evek(sorok: dict, tol: int, ig: int | None) -> list[int]:
    db = Counter(ev for o in sorok.values() for ev in o if ev >= tol and (ig is None or ev <= ig))
    return sorted(ev for ev, n in db.items() if n >= LEFEDETTSEG * len(EU27))


def mutato_ertekek(m: Mutato, sorok: dict, tol: int, ig: int | None = None) -> tuple[dict[str, float], dict]:
    """Egy mutató országonkénti értéke az azonos ablakban + az ablak leírása (évek, n, kimaradt országok)."""
    evek = _lefedett_evek(sorok, tol, ig)
    if not evek or (m.mertek in ("pp", "szazalek") and len(evek) < 2):
        return {}, {"hiba": "nincs elég lefedett év (az EU27 kétharmada)", "n": 0, "hianyzik": sorted(EU27)}
    zaro = evek[-1]
    vals: dict[str, float] = {}
    if m.mertek in ("szint", "kezdo"):
        ev = zaro if m.mertek == "szint" else evek[0]
        info = {"ev": ev}
        for k, o in sorok.items():
            if ev in o:
                vals[k] = o[ev]
    else:
        kezdo = evek[0]
        info = {"kezdo": kezdo, "zaro": zaro}
        for k, o in sorok.items():
            if kezdo in o and zaro in o:
                if m.mertek == "pp":
                    vals[k] = o[zaro] - o[kezdo]
                elif o[kezdo]:
                    vals[k] = (o[zaro] / o[kezdo] - 1) * 100
    info["n"] = len(vals)
    info["hianyzik"] = sorted(set(EU27) - set(vals))
    return vals, info


def _rangok(x: list[float]) -> list[float]:
    sorrend = sorted(range(len(x)), key=lambda i: x[i])
    r = [0.0] * len(x)
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and x[sorrend[j + 1]] == x[sorrend[i]]:
            j += 1
        for k in range(i, j + 1):
            r[sorrend[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def _pearson(a: list[float], b: list[float]) -> float | None:
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    sa = sum((x - ma) ** 2 for x in a)
    sb = sum((y - mb) ** 2 for y in b)
    if sa <= 1e-9 or sb <= 1e-9:          # a rang-maradék lebegőpontos zaja (1e-26) nem szórás
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(sa * sb)


def spearman(x: list[float], y: list[float], *, permutacio: int = PERMUTACIO, mag: int = MAG) -> dict:
    """Spearman-féle ρ és kétoldali permutációs p (rögzített mag: ugyanarra az adatra ugyanaz a szám)."""
    n = len(x)
    if n < MIN_N or len(y) != n:
        return {"rho": None, "p": None, "n": n}
    rx, ry = _rangok(x), _rangok(y)
    rho = _pearson(rx, ry)
    if rho is None:
        return {"rho": None, "p": None, "n": n}
    p = None
    if permutacio:
        rnd, kevert, tobb = random.Random(mag), list(ry), 0
        for _ in range(permutacio):
            rnd.shuffle(kevert)
            r = _pearson(rx, kevert)
            if r is not None and abs(r) >= abs(rho) - 1e-12:
                tobb += 1
        p = (tobb + 1) / (permutacio + 1)
    return {"rho": rho, "p": p, "n": n}


def _par(a: dict, b: dict, *, permutacio: int = PERMUTACIO, mag: int = MAG) -> dict:
    kozos = sorted(set(a) & set(b))
    v = spearman([a[o] for o in kozos], [b[o] for o in kozos], permutacio=permutacio, mag=mag)
    v["orszagok"] = kozos
    return v


def _maradek(a: list[float], z: list[float]) -> list[float]:
    """`a` lineáris regressziójának maradéka `z`-re (a parciális korreláció rangokon)."""
    ma, mz = statistics.fmean(a), statistics.fmean(z)
    vz = sum((v - mz) ** 2 for v in z)
    b = sum((x - ma) * (v - mz) for x, v in zip(a, z)) / vz if vz > 0 else 0.0
    return [x - ma - b * (v - mz) for x, v in zip(a, z)]


def parcialis_spearman(x: list[float], y: list[float], z: list[float], *, permutacio: int = PERMUTACIO,
                       mag: int = MAG) -> dict:
    """Spearman-féle parciális ρ (x és y, a z-vel szűrve): a rangok z-re vett maradékainak korrelációja; a p a maradék
    permutációjából, rögzített maggal."""
    n = len(x)
    if n < MIN_N + 1 or not (len(y) == len(z) == n):
        return {"rho": None, "p": None, "n": n}
    ex, ey = _maradek(_rangok(x), _rangok(z)), _maradek(_rangok(y), _rangok(z))
    rho = _pearson(ex, ey)
    if rho is None:
        return {"rho": None, "p": None, "n": n}
    p = None
    if permutacio:
        rnd, kevert, tobb = random.Random(mag), list(ey), 0
        for _ in range(permutacio):
            rnd.shuffle(kevert)
            r = _pearson(ex, kevert)
            if r is not None and abs(r) >= abs(rho) - 1e-12:
                tobb += 1
        p = (tobb + 1) / (permutacio + 1)
    return {"rho": rho, "p": p, "n": n}


def _par_szurt(a: dict, b: dict, z: dict, *, permutacio: int = PERMUTACIO, mag: int = MAG) -> dict:
    kozos = sorted(set(a) & set(b) & set(z))
    v = parcialis_spearman([a[o] for o in kozos], [b[o] for o in kozos], [z[o] for o in kozos],
                           permutacio=permutacio, mag=mag)
    v["orszagok"] = kozos
    return v


def tarsadalmi_osszetett(valtozasok: dict[str, dict[str, float]], sulyok: dict[str, float]) -> dict[str, float]:
    """A társadalmi mutatók változásának z-pontszáma (a mutató iránya szerint), súlyozott átlagban. Akinél egy mutató
    hiányzik, annál a többi súlya arányosan nő; a pozitív súlyú mutatók közül legalább kettő (vagy mind, ha egy) kell."""
    z: dict[str, dict[str, float]] = {}
    for kulcs, vals in valtozasok.items():
        if len(vals) < 3 or sulyok.get(kulcs, 0) <= 0:
            continue
        atl, sd = statistics.fmean(vals.values()), statistics.pstdev(vals.values())
        z[kulcs] = {o: (mutato(kulcs).irany * (v - atl) / sd if sd > 0 else 0.0) for o, v in vals.items()}
    kell = min(2, len(z))
    ki: dict[str, float] = {}
    for o in EU27:
        van = [(sulyok[k], zz[o]) for k, zz in z.items() if o in zz]
        if kell and len(van) >= kell:
            ki[o] = sum(s * v for s, v in van) / sum(s for s, _ in van)
    return ki


def csoportok(termelekenyseg: dict[str, float], tarsadalmi: dict[str, float]) -> dict[str, str]:
    """Négy csoport a két medián mentén (a medián országa a felső félbe kerül)."""
    kozos = sorted(set(termelekenyseg) & set(tarsadalmi))
    if len(kozos) < MIN_N:
        return {}
    mt = statistics.median(termelekenyseg[o] for o in kozos)
    ms = statistics.median(tarsadalmi[o] for o in kozos)
    ki = {}
    for o in kozos:
        t, s = termelekenyseg[o] >= mt, tarsadalmi[o] >= ms
        ki[o] = ("harmonikus" if s else "csak_termelekenyseg") if t else ("csak_tarsadalmi" if s else "lemarado")
    return ki


def _kereszt(tech: dict[str, float], csop: dict[str, str]) -> dict:
    """A technológiai mutató mediánja felett (élen) és alatta (mögötte) álló országok csoportonként."""
    kozos = sorted(set(tech) & set(csop))
    if not kozos:
        return {}
    med = statistics.median(tech[o] for o in kozos)
    ki = {"elen": {c: [] for c in CSOPORTOK}, "mogotte": {c: [] for c in CSOPORTOK}, "median": med}
    for o in kozos:
        ki["elen" if tech[o] >= med else "mogotte"][csop[o]].append(o)
    return ki


def sulyrendek(kulcsok: list[str], *, veletlen: int = VELETLEN_SULYREND, mag: int = MAG) -> list[tuple[str, dict]]:
    """Egyenlő súly, minden mutató 50%-kal kiemelve, és `veletlen` darab véletlen súlyrend (Dirichlet(1), rögzített mag)."""
    n = len(kulcsok)
    if not n:
        return []
    rendek = [("egyenlő súly", {k: 1 / n for k in kulcsok})]
    if n > 1:
        for k in kulcsok:
            rendek.append((f"{mutato(k).rovid} kiemelve (50%)",
                           {j: (0.5 if j == k else 0.5 / (n - 1)) for j in kulcsok}))
    rnd = random.Random(mag)
    for i in range(veletlen):
        g = [rnd.gammavariate(1.0, 1.0) for _ in kulcsok]
        s = sum(g)
        rendek.append((f"véletlen #{i + 1}", {k: v / s for k, v in zip(kulcsok, g)}))
    return rendek


def _sulyok_normal(sulyok: dict | None, kulcsok: list[str]) -> dict[str, float]:
    if not sulyok:
        return {k: 1 / len(kulcsok) for k in kulcsok} if kulcsok else {}
    tiszta = {k: float(sulyok.get(k, 0) or 0) for k in kulcsok}
    if any(v < 0 for v in tiszta.values()) or sum(tiszta.values()) <= 0:
        raise ValueError("a súly nem lehet negatív, és legalább egy társadalmi mutató súlya legyen pozitív")
    s = sum(tiszta.values())
    return {k: v / s for k, v in tiszta.items()}


def sulyerzekenyseg(ertekek: dict, kulcsok: list[str], alap: dict, alap_csop: dict, *,
                    veletlen: int = VELETLEN_SULYREND, mag: int = MAG) -> dict:
    """Ugyanazt látjuk-e más társadalmi súlyokkal? A korrelációk tartománya és előjel-tartóssága, és a csoportok
    stabilitása országonként."""
    term, felk, hasz = ertekek["termelekenyseg"], ertekek["digitalis_keszseg"], ertekek["ai_vallalat"]
    celok = (("termelekenyseg", term), ("felkeszultseg", felk), ("hasznalat", hasz))
    alap_tars = tarsadalmi_osszetett({k: ertekek[k] for k in kulcsok}, alap)
    alap_rho = {c: _par(x, alap_tars, permutacio=0)["rho"] for c, x in celok}
    rendek = sulyrendek(kulcsok, veletlen=veletlen, mag=mag)
    sorok, marad = [], Counter()
    for nev, s in rendek:
        tars = tarsadalmi_osszetett({k: ertekek[k] for k in kulcsok}, s)
        sorok.append({"nev": nev, "sulyok": s, "rho": {c: _par(x, tars, permutacio=0)["rho"] for c, x in celok}})
        for o, c in csoportok(term, tars).items():
            if alap_csop.get(o) == c:
                marad[o] += 1
    osszegzes = {}
    for c, _ in celok:
        rk = [r["rho"][c] for r in sorok if r["rho"][c] is not None]
        if not rk or alap_rho[c] is None:
            osszegzes[c] = None
            continue
        azonos = sum(1 for r in rk if (r > 0) == (alap_rho[c] > 0) and r != 0)
        osszegzes[c] = {"min": min(rk), "median": statistics.median(rk), "max": max(rk), "alap": alap_rho[c],
                        "azonos_elojel": azonos / len(rk)}
    n = len(rendek)
    return {"db": n, "veletlen": veletlen, "mag": mag, "osszegzes": osszegzes,
            "nevezett": [r for r in sorok if not r["nev"].startswith("véletlen")],
            "stabilitas": {o: marad[o] / n for o in alap_csop} if n else {}}


def _rang(ertekek: dict[str, float], o: str) -> tuple[int, int] | None:
    """Az ország helye (1 = a legnagyobb érték) és a rangsor hossza."""
    if o not in ertekek:
        return None
    sor = sorted(ertekek, key=lambda k: (-ertekek[k], k))
    return sor.index(o) + 1, len(sor)


def elemez(adat: dict, *, tol: int = ALAP_TOL, ig: int | None = None, kiemelt: str = "HU",
           sulyok: dict | None = None, permutacio: int = PERMUTACIO, veletlen: int = VELETLEN_SULYREND,
           mag: int = MAG) -> dict:
    """A teljes összevetés LLM nélkül. Ha egy alapmutató (felkészültség, használat, termelékenység) vagy minden
    társadalmi mutató hiányzik, `{"hiba": …}` — a hiányos futás hiba, nem eredmény."""
    ertekek, ablak = {}, {}
    for m in MUTATOK:
        a = (adat or {}).get(m.kulcs) or {}
        vals, info = mutato_ertekek(m, a.get("sorok") or {}, tol, ig)
        info["forras"] = a.get("forras")
        if a.get("hiba"):
            info["hiba"] = a["hiba"]
        ertekek[m.kulcs], ablak[m.kulcs] = vals, info
    kiemelt = (kiemelt or "").upper()
    alapok = ("digitalis_keszseg", "ai_vallalat", "termelekenyseg")
    tars_kulcsok = [k for k in TARSADALMI if len(ertekek[k]) >= MIN_N]
    hiany = [mutato(k).rovid for k in alapok if len(ertekek[k]) < MIN_N]
    if hiany or not tars_kulcsok:
        return {"hiba": "hiányzó adat: " + ", ".join(hiany or ["minden társadalmi mutató"]), "ablak": ablak}
    alap = _sulyok_normal(sulyok, tars_kulcsok)
    tars = tarsadalmi_osszetett({k: ertekek[k] for k in tars_kulcsok}, alap)
    felk, hasz, term = ertekek["digitalis_keszseg"], ertekek["ai_vallalat"], ertekek["termelekenyseg"]
    kw = {"permutacio": permutacio, "mag": mag}
    korr = {
        "felkeszultseg_hasznalat": _par(felk, hasz, **kw),
        "felkeszultseg_termelekenyseg": _par(felk, term, **kw),
        "hasznalat_termelekenyseg": _par(hasz, term, **kw),
        "termelekenyseg_tarsadalmi": _par(term, tars, **kw),
        "felkeszultseg_tarsadalmi": _par(felk, tars, **kw),
        "hasznalat_tarsadalmi": _par(hasz, tars, **kw),
    }
    # a Kommandant kérdése szó szerint: a felkészültebb országokban együtt jár-e a termelékenység a társadalmi javulással?
    med_f = statistics.median(felk.values())
    felso = {o for o, v in felk.items() if v >= med_f}
    kettebontva = {
        "felkeszultebb": _par({o: v for o, v in term.items() if o in felso}, tars, **kw),
        "kevesbe_felkeszult": _par({o: v for o, v in term.items() if o in felk and o not in felso}, tars, **kw),
        "median": med_f,
    }
    # a felzárkózás szűrve: a kiinduló fejlettség (GDP/fő, PPS) kapcsolata, és a fő párok parciális korrelációja
    fejl = ertekek["fejlettseg"]
    felzarkozas = None
    if len(fejl) >= MIN_N + 1:
        felzarkozas = {
            "fejlettseg": {"termelekenyseg": _par(fejl, term, **kw), "tarsadalmi": _par(fejl, tars, **kw),
                           "hasznalat": _par(fejl, hasz, **kw), "felkeszultseg": _par(fejl, felk, **kw)},
            "szurt": {"felkeszultseg_termelekenyseg": _par_szurt(felk, term, fejl, **kw),
                      "hasznalat_termelekenyseg": _par_szurt(hasz, term, fejl, **kw),
                      "termelekenyseg_tarsadalmi": _par_szurt(term, tars, fejl, **kw),
                      "felkeszultseg_tarsadalmi": _par_szurt(felk, tars, fejl, **kw),
                      "hasznalat_tarsadalmi": _par_szurt(hasz, tars, fejl, **kw)},
        }
    csop = csoportok(term, tars)
    kereszt = {"hasznalat": _kereszt(hasz, csop), "felkeszultseg": _kereszt(felk, csop)}
    erz = sulyerzekenyseg(ertekek, tars_kulcsok, alap, csop, veletlen=veletlen, mag=mag)
    elen_h = set(sum((kereszt["hasznalat"].get("elen") or {}).values(), []))
    elen_f = set(sum((kereszt["felkeszultseg"].get("elen") or {}).values(), []))
    orszagok = []
    for o, (nev, _) in EU27.items():
        sor = {"kod": o, "nev": nev, "felkeszultseg": felk.get(o), "hasznalat": hasz.get(o),
               "termelekenyseg": term.get(o), "tarsadalmi": tars.get(o), "fejlettseg": fejl.get(o),
               "csoport": csop.get(o),
               "hasznalat_elen": o in elen_h if o in csop else None,
               "felkeszultseg_elen": o in elen_f if o in csop else None,
               "stabil": erz["stabilitas"].get(o)}
        for k in TARSADALMI:
            sor[k] = ertekek[k].get(o)
        orszagok.append(sor)
    orszagok.sort(key=lambda s: (s["hasznalat"] is None, -(s["hasznalat"] or 0), s["kod"]))
    kiemelt_adat = None
    if kiemelt in EU27:
        sorok = {"felkeszultseg": felk, "hasznalat": hasz, "termelekenyseg": term, "tarsadalmi": tars}
        kiemelt_adat = {"kod": kiemelt, "nev": EU27[kiemelt][0],
                        "rang": {k: _rang(v, kiemelt) for k, v in sorok.items()},
                        "sor": next(s for s in orszagok if s["kod"] == kiemelt)}
    return {"ablak": ablak, "sulyok": alap, "tarsadalmi_mutatok": tars_kulcsok, "korrelaciok": korr,
            "kettebontva": kettebontva, "felzarkozas": felzarkozas, "csoportok": csop, "kereszt": kereszt,
            "erzekenyseg": erz,
            "orszagok": orszagok, "kiemelt": kiemelt_adat, "tol": tol, "ig": ig,
            "beallitas": {"permutacio": permutacio, "veletlen": veletlen, "mag": mag, "lefedettseg": LEFEDETTSEG}}


# ══ 3. JELENTÉS (magyarul, számmal és forrással) ═════════════════════════════════════════════════════════════════

def _sz(x, tized: int = 1, elojel: bool = False) -> str:
    if x is None:
        return "–"
    s = f"{x:+.{tized}f}" if elojel else f"{x:.{tized}f}"
    return s.replace("-", "−").replace(".", ",")


def _rho_szoveg(k: dict) -> str:
    if not k or k.get("rho") is None:
        return f"nem számolható (n = {k.get('n', 0) if k else 0})"
    r = k["rho"]
    erosseg = ("nincs érdemi együttjárás" if abs(r) < 0.2 else
               ("gyenge" if abs(r) < 0.4 else "közepes" if abs(r) < 0.6 else "erős")
               + (" pozitív" if r > 0 else " negatív") + " együttjárás")
    p = f", p = {_sz(k['p'], 3)}" if k.get("p") is not None else ""
    return f"{erosseg}, ρ = {_sz(r, 2)} (n = {k['n']}{p})"


def _ablak_szoveg(e: dict) -> str:
    a = e["ablak"]["termelekenyseg"]
    return f"{a.get('kezdo')}→{a.get('zaro')}"


def jelentes(e: dict) -> str:
    """Az eredmény a Kommandantnak és az országjelentésekhez: kijelentő mód, számmal és forrással, rövid mondatokkal."""
    if e.get("hiba"):
        sorok = ["# AI-felkészültség és harmonikus növekedés — nem készült el", "", f"Ok: {e['hiba']}.", ""]
        for k, a in (e.get("ablak") or {}).items():
            sorok.append(f"- {mutato(k).nev}: {a.get('n', 0)} ország" + (f"; hiba: {a['hiba']}" if a.get("hiba") else ""))
        return "\n".join(sorok) + "\n"
    k, ab = e["korrelaciok"], e["ablak"]
    ki = [f"# AI-felkészültség és harmonikus növekedés — EU27, {_ablak_szoveg(e)}", "",
          "Kérdés: ahol az AI-ra felkészültebbek, ott együtt jár-e a termelékenység javulása a foglalkoztatás és az "
          "életminőség javulásával? A számítás együttjárást mér, nem okot.", "",
          "## Fő eredmények", "",
          f"- Felkészültség és használat: a digitális készség és a vállalati AI-használat között "
          f"{_rho_szoveg(k['felkeszultseg_hasznalat'])}.",
          f"- Felkészültség és termelékenység: {_rho_szoveg(k['felkeszultseg_termelekenyseg'])}.",
          f"- Használat és termelékenység: {_rho_szoveg(k['hasznalat_termelekenyseg'])}.",
          f"- Termelékenység és társadalmi javulás: {_rho_szoveg(k['termelekenyseg_tarsadalmi'])}.",
          f"- Felkészültség és társadalmi javulás: {_rho_szoveg(k['felkeszultseg_tarsadalmi'])}.",
          f"- Használat és társadalmi javulás: {_rho_szoveg(k['hasznalat_tarsadalmi'])}."]
    kb = e["kettebontva"]
    ki.append(f"- A felkészültebb {kb['felkeszultebb']['n']} országban (digitális készség ≥ "
              f"{_sz(kb['median'])}%) a termelékenység és a társadalmi javulás között "
              f"{_rho_szoveg(kb['felkeszultebb'])}; a kevésbé felkészült {kb['kevesbe_felkeszult']['n']} országban "
              f"{_rho_szoveg(kb['kevesbe_felkeszult'])}.")
    for cel, nev in (("hasznalat", "az AI-használatban"), ("felkeszultseg", "a digitális készségben")):
        kr = e["kereszt"].get(cel) or {}
        if not kr:
            continue
        elen = kr["elen"]
        n = sum(len(v) for v in elen.values())
        reszek = [f"{len(elen[c])} {CSOPORT_ROVID[c]} ({', '.join(elen[c]) or '–'})" for c in CSOPORTOK]
        moge = kr["mogotte"]
        ki.append(f"- {nev[0].upper() + nev[1:]} élen álló {n} ország: " + "; ".join(reszek) +
                  f". A mögöttük állók közül {len(moge['harmonikus'])} harmonikus.")
    ki += ["", "A csoportok: " + "; ".join(f"**{CSOPORT_ROVID[c]}** — {v}" for c, v in CSOPORTOK.items()) + ".", ""]

    fz = e.get("felzarkozas")
    ki += ["## Felzárkózás szűrve (kiinduló fejlettség)", ""]
    if fz:
        f, s = fz["fejlettseg"], fz["szurt"]
        ev = ab["fejlettseg"].get("ev")
        ki += [f"A szegényebb országok gyorsabban javulnak, és náluk kevesebb a vállalati AI. Ezért a fő párok a "
               f"kiinduló fejlettséggel (egy főre jutó GDP vásárlóerő-paritáson, {ev}) szűrve is szerepelnek.", "",
               f"- A kiinduló fejlettség és a termelékenység változása: {_rho_szoveg(f['termelekenyseg'])}.",
               f"- A kiinduló fejlettség és a társadalmi javulás: {_rho_szoveg(f['tarsadalmi'])}.",
               f"- A kiinduló fejlettség és az AI-használat: {_rho_szoveg(f['hasznalat'])}.",
               f"- Szűrve — felkészültség és termelékenység: {_rho_szoveg(s['felkeszultseg_termelekenyseg'])}.",
               f"- Szűrve — használat és termelékenység: {_rho_szoveg(s['hasznalat_termelekenyseg'])}.",
               f"- Szűrve — termelékenység és társadalmi javulás: {_rho_szoveg(s['termelekenyseg_tarsadalmi'])}.",
               f"- Szűrve — felkészültség és társadalmi javulás: {_rho_szoveg(s['felkeszultseg_tarsadalmi'])}.",
               f"- Szűrve — használat és társadalmi javulás: {_rho_szoveg(s['hasznalat_tarsadalmi'])}.", ""]
    else:
        hiba = ab.get("fejlettseg", {}).get("hiba") or "kevés ország"
        ki += [f"- A kiinduló fejlettség adata nem jött meg ({hiba}); a szűrt korreláció kimaradt. A nyers "
               "korrelációkban a felzárkózás hatása benne van.", ""]

    km = e.get("kiemelt")
    if km:
        s, r = km["sor"], km["rang"]

        def _hely(kulcs):
            return f" ({r[kulcs][0]}./{r[kulcs][1]})" if r.get(kulcs) else ""
        stabil = f"a súlyrendek {_sz((s['stabil'] or 0) * 100, 0)}%-ában ugyanitt marad" if s["stabil"] is not None else ""
        ki += [f"## {km['nev']}", "",
               f"- Digitális készség: {_sz(s['felkeszultseg'])}%{_hely('felkeszultseg')}. "
               f"AI-t használó vállalatok: {_sz(s['hasznalat'])}%{_hely('hasznalat')}.",
               f"- Termelékenység: {_sz(s['termelekenyseg'], elojel=True)}%{_hely('termelekenyseg')}. "
               f"Társadalmi javulás: {_sz(s['tarsadalmi'], 2, elojel=True)} z-pont{_hely('tarsadalmi')}.",
               f"- Foglalkoztatás {_sz(s['foglalkoztatas'], elojel=True)} százalékpont, szegénységi kockázat "
               f"{_sz(s['szegenyseg'], elojel=True)} százalékpont, reáljövedelem {_sz(s['realjovedelem'], elojel=True)}%.",
               f"- Csoport: {CSOPORT_ROVID.get(s['csoport'], '–')}" + (f"; {stabil}." if stabil else "."), ""]

    erz = e["erzekenyseg"]
    ki += ["## Súlyérzékenység (a korábbi súlyozási ötlet mint ellenőrzés)", "",
           f"- {erz['db']} súlyrend: egyenlő súly, minden társadalmi mutató 50%-kal kiemelve, és {erz['veletlen']} "
           f"véletlen súlyrend (rögzített mag: {erz['mag']}). Alapsúly: "
           + ", ".join(f"{mutato(k).rovid} {_sz(v * 100, 0)}%" for k, v in e["sulyok"].items()) + "."]
    for cel, nev in (("termelekenyseg", "Termelékenység"), ("felkeszultseg", "Felkészültség"),
                     ("hasznalat", "Használat")):
        o = erz["osszegzes"].get(cel)
        if o:
            ki.append(f"- {nev} és társadalmi javulás: ρ {_sz(o['min'], 2)} és {_sz(o['max'], 2)} között (medián "
                      f"{_sz(o['median'], 2)}); az előjel a súlyrendek {_sz(o['azonos_elojel'] * 100, 0)}%-ában "
                      f"ugyanaz, mint az alapsúllyal.")
    stab = erz["stabilitas"]
    if stab:
        stabilak = [o for o, v in stab.items() if v >= STABIL_KUSZOB]
        ingatag = sorted(stab, key=lambda o: (stab[o], o))[:5]
        ki.append(f"- A {len(stab)} országból {len(stabilak)} a súlyrendek legalább {_sz(STABIL_KUSZOB * 100, 0)}%-ában "
                  f"ugyanabban a csoportban marad. A legingatagabbak: "
                  + ", ".join(f"{o} ({_sz(stab[o] * 100, 0)}%)" for o in ingatag) + ".")
    ki += ["", "| Súlyrend | ρ termelékenység | ρ felkészültség | ρ használat |", "|---|---:|---:|---:|"]
    for r in erz["nevezett"]:
        ki.append(f"| {r['nev']} | {_sz(r['rho']['termelekenyseg'], 2)} | {_sz(r['rho']['felkeszultseg'], 2)} | "
                  f"{_sz(r['rho']['hasznalat'], 2)} |")

    ki += ["", "## Országtábla", "",
           "| Ország | GDP/fő, PPS (EU = 100) | Digitális készség, % | AI-használat, % | Termelékenység, % | "
           "Foglalkoztatás, pp | Szegénységi kockázat, pp | Reáljövedelem, % | Társadalmi javulás, z | Csoport | Stabil |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|"]
    for s in e["orszagok"]:
        nev = f"**{s['nev']}**" if km and s["kod"] == km["kod"] else s["nev"]
        ki.append(f"| {nev} ({s['kod']}) | {_sz(s.get('fejlettseg'), 0)} | {_sz(s['felkeszultseg'])} | "
                  f"{_sz(s['hasznalat'])} | "
                  f"{_sz(s['termelekenyseg'], elojel=True)} | {_sz(s['foglalkoztatas'], elojel=True)} | "
                  f"{_sz(s['szegenyseg'], elojel=True)} | {_sz(s['realjovedelem'], elojel=True)} | "
                  f"{_sz(s['tarsadalmi'], 2, elojel=True)} | {CSOPORT_ROVID.get(s['csoport'], '–')} | "
                  f"{_sz((s['stabil'] or 0) * 100, 0) + '%' if s['stabil'] is not None else '–'} |")

    ki += ["", "## Források és ablak", ""]
    for m in MUTATOK:
        a = ab[m.kulcs]
        ev = f"{a['ev']}" if "ev" in a else (f"{a.get('kezdo')}→{a.get('zaro')}" if a.get("zaro") else "–")
        hiany = f"; kimaradt: {', '.join(a['hianyzik'])}" if a.get("hianyzik") else ""
        ki.append(f"- {m.nev} ({m.egyseg}): Eurostat `{m.tabla}`, {ev}, {a.get('n', 0)} ország, út: "
                  f"{a.get('forras') or '–'}{hiany}. {EUROSTAT_LINK.format(tabla=m.tabla)}")
    ki += ["", "## Korlátok", "",
           f"- Legfeljebb 27 ország: a korreláció együttjárás, nem ok. A p-érték {e['beallitas']['permutacio']} "
           "véletlen permutációból jön, tájékoztató.",
           "- A társadalmi mutatók (foglalkoztatás, szegénységi kockázat, reáljövedelem) a Harmonikus Növekedés "
           "index helyettesítői; az index valódi összetevőivel ugyanez a számítás fut.",
           f"- A bázisév ({ab['termelekenyseg'].get('kezdo')}) hatása: más bázisévvel (`--tol`) újraszámolható.",
           "- Az azonos ablak miatt az az ország, amelynél az egyik év hiányzik, abból a mutatóból kimarad.", ""]
    return "\n".join(ki)


# ══ 4. ÁBRA (az országjelentések közös ábrája) ════════════════════════════════════════════════════════════════════

#: a dataviz-skill alap palettája (világos felület): egy kék skála a nagysághoz, a szöveg tintaszínben
SKALA = ("#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e")
INK, INK2, RACS, FELULET = "#191919", "#666666", "#d9d9d9", "#ffffff"
#: a felirat helye a ponthoz képest (pont-egységben), a jobb felső a kedvenc
_IRANYOK = ((5, 4, "left", "bottom"), (-5, 4, "right", "bottom"), (5, -4, "left", "top"), (-5, -4, "right", "top"),
            (8, 0, "left", "center"), (-8, 0, "right", "center"), (0, 8, "center", "bottom"), (0, -8, "center", "top"))


def _metszet(a: tuple, b: tuple) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _cimkez(ax, cimkek: list[tuple]) -> None:
    """Mohó elhelyezés: minden felirat a nyolc irány közül oda kerül, ahol a legkevésbé fed más feliratot vagy pontot
    (a kiemelt ország elsőként). `cimkek`: (x, y, szöveg, betűméret, szín, félkövér)."""
    ax.figure.canvas.draw()
    pt = ax.figure.dpi / 72
    pontok = [tuple(ax.transData.transform((c[0], c[1]))) for c in cimkek]
    r = 6 * pt
    foglalt = [(px - r, py - r, px + r, py + r) for px, py in pontok]
    for i, ((x, y, szoveg, meret, szin, felkover), (px, py)) in enumerate(zip(cimkek, pontok)):
        w, h = len(szoveg) * meret * (0.66 if felkover else 0.6) * pt, meret * 1.15 * pt
        legjobb = None
        for dx, dy, ha, va in _IRANYOK:
            ox, oy = px + dx * pt, py + dy * pt
            x0 = ox if ha == "left" else (ox - w if ha == "right" else ox - w / 2)
            y0 = oy if va == "bottom" else (oy - h if va == "top" else oy - h / 2)
            doboz = (x0, y0, x0 + w, y0 + h)
            fed = sum(_metszet(doboz, f) for j, f in enumerate(foglalt) if j != i)
            if legjobb is None or fed < legjobb[0] - 1e-9:
                legjobb = (fed, dx, dy, ha, va, doboz)
            if fed == 0:
                break
        _, dx, dy, ha, va, doboz = legjobb
        foglalt.append(doboz)
        ax.annotate(szoveg, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va=va, fontsize=meret,
                    color=szin, fontweight="bold" if felkover else "normal", zorder=5)


def abra_png(e: dict) -> bytes | None:
    """Két panel: AI-használat → termelékenység, termelékenység → társadalmi javulás; a szín a digitális készség. Hiba
    vagy matplotlib nélkül None (a jelentés ábra nélkül is kész)."""
    if e.get("hiba"):
        return None
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.cm import ScalarMappable
        from matplotlib.colors import LinearSegmentedColormap, Normalize
    except Exception:  # noqa: BLE001
        return None
    try:
        teljes = [s for s in e["orszagok"]
                  if all(s.get(k) is not None for k in ("felkeszultseg", "hasznalat", "termelekenyseg", "tarsadalmi"))]
        if len(teljes) < MIN_N:
            return None
        km = (e.get("kiemelt") or {}).get("kod")
        cmap = LinearSegmentedColormap.from_list("kek", SKALA)
        norm = Normalize(min(s["felkeszultseg"] for s in teljes), max(s["felkeszultseg"] for s in teljes))
        fig, tengelyek = plt.subplots(1, 2, figsize=(12.5, 5.4), dpi=130, layout="constrained")
        fig.patch.set_facecolor(FELULET)
        ab = _ablak_szoveg(e)
        panelek = (("hasznalat", "termelekenyseg", "AI-használat és termelékenység",
                    "A pont színe a digitális készség.",
                    f"AI-t használó vállalatok, % ({e['ablak']['ai_vallalat'].get('ev')})",
                    f"Reál munkatermelékenység óránként, változás % ({ab})"),
                   ("termelekenyseg", "tarsadalmi", "Termelékenység és társadalmi javulás",
                    "A jobb felső negyed a harmonikus: mindkettő az EU-medián felett.",
                    f"Reál munkatermelékenység óránként, változás % ({ab})",
                    "Társadalmi javulás, z-pont (foglalkoztatás, szegénység, reáljövedelem)"))
        sav = fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=list(tengelyek), shrink=0.85, pad=0.015)
        sav.set_label(f"Digitális alapkészség, a 16–74 évesek %-a ({e['ablak']['digitalis_keszseg'].get('ev')})",
                      fontsize=9, color=INK2)
        sav.ax.tick_params(colors=INK2, labelsize=8)
        sav.outline.set_visible(False)
        fig.suptitle(f"AI-felkészültség és harmonikus növekedés az EU-ban, {ab}", x=0.01, ha="left", fontsize=13.5,
                     color=INK)
        tablak = ", ".join(m.tabla for m in MUTATOK if m.csoport != "kiindulas")
        fig.text(0.01, -0.02, f"Forrás: Eurostat ({tablak}); számítás: Claus-Bridge ai_harmonikus.py. A szaggatott "
                 "vonal az EU-medián. Együttjárás, nem ok-okozat.", fontsize=7.5, color=INK2)
        for ax, (xk, yk, cim, alcim, xc, yc) in zip(tengelyek, panelek):
            x = [s[xk] for s in teljes]
            y = [s[yk] for s in teljes]
            ax.set_facecolor(FELULET)
            ax.axvline(statistics.median(x), color=RACS, lw=1, ls=(0, (4, 3)), zorder=1)
            ax.axhline(statistics.median(y), color=RACS, lw=1, ls=(0, (4, 3)), zorder=1)
            ax.scatter(x, y, c=[s["felkeszultseg"] for s in teljes], cmap=cmap, norm=norm, s=70,
                       edgecolors=FELULET, linewidths=2, zorder=3)
            for s in teljes:
                if s["kod"] == km:
                    ax.scatter([s[xk]], [s[yk]], s=210, facecolors="none", edgecolors=INK, linewidths=2, zorder=4)
            ax.set_title(cim, loc="left", fontsize=11.5, color=INK, pad=22)
            ax.text(0, 1.02, alcim, transform=ax.transAxes, ha="left", va="bottom", fontsize=8.5, color=INK2)
            ax.set_xlabel(xc, fontsize=9, color=INK2)
            ax.set_ylabel(yc, fontsize=9, color=INK2)
            ax.tick_params(colors=INK2, labelsize=8.5)
            for oldal in ("top", "right"):
                ax.spines[oldal].set_visible(False)
            for oldal in ("left", "bottom"):
                ax.spines[oldal].set_color(RACS)
        for ax, (xk, yk, *_) in zip(tengelyek, panelek):
            sorrend = sorted(teljes, key=lambda s: s["kod"] != km)          # a kiemelt ország választ elsőként
            _cimkez(ax, [(s[xk], s[yk], s["nev"] if s["kod"] == km else s["kod"], 9.5 if s["kod"] == km else 7.5,
                          INK if s["kod"] == km else INK2, s["kod"] == km) for s in sorrend])
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight", facecolor=FELULET)
        plt.close(fig)
        return buf.getvalue()
    except Exception as ex:  # noqa: BLE001 — az ábra hibája nem viszi el a jelentést
        logger.warning("ai_harmonikus: az ábra nem készült el: %s", str(ex)[:200])
        return None


async def futtat(*, tol: int = ALAP_TOL, ig: int | None = None, kiemelt: str = "HU", sulyok: dict | None = None,
                 forras: str = "auto", **gyujto) -> dict:
    """Gyűjtés + elemzés + jelentés + ábra egy hívásban (egy későbbi eszköz és a parancssor ezt hívja). Sosem dob."""
    adat = await gyujt(tol, ig, forras=forras, **gyujto)
    try:
        e = elemez(adat, tol=tol, ig=ig, kiemelt=kiemelt, sulyok=sulyok)
    except Exception as ex:  # noqa: BLE001
        e = {"hiba": str(ex)[:200], "ablak": {}}
    return {"adat": adat, "eredmeny": e, "jelentes": jelentes(e), "png": abra_png(e)}


# ══ 5. PARANCSSOR ════════════════════════════════════════════════════════════════════════════════════════════════

def sulyok_szovegbol(s: str) -> dict[str, float] | None:
    """„foglalkoztatas=0.5,szegenyseg=0.25” → dict; ismeretlen mutató vagy rossz szám: ValueError."""
    if not (s or "").strip():
        return None
    ki = {}
    for resz in s.split(","):
        k, _, v = resz.partition("=")
        k = k.strip()
        if k not in TARSADALMI:
            raise ValueError(f"ismeretlen társadalmi mutató: {k!r} (lehet: {', '.join(TARSADALMI)})")
        ki[k] = float(v)
    return ki


def adat_betolt(ut: str) -> dict:
    """Egy korábbi `.json` adatrésze (az évek kulcsa a JSON-ban szöveg — itt újra szám)."""
    with open(ut, encoding="utf-8") as f:
        d = json.load(f)
    adat = d.get("adat", d)
    for a in adat.values():
        a["sorok"] = {o: {int(ev): float(v) for ev, v in evek.items()} for o, evek in (a.get("sorok") or {}).items()}
    return adat


def _ir_es_ellenoriz(ut: str, tartalom: bytes) -> None:
    with open(ut, "wb") as f:
        f.write(tartalom)
    with open(ut, "rb") as f:
        if f.read() != tartalom:
            raise OSError(f"a visszaolvasás eltér: {ut}")


def fo(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="AI-felkészültség és harmonikus növekedés — EU27-összevetés (Faber #48)")
    p.add_argument("--tol", type=int, default=ALAP_TOL, help="a bázisév (alap: 2021)")
    p.add_argument("--ig", type=int, default=None, help="a záróév felső határa (alap: a legutóbbi lefedett év)")
    p.add_argument("--kiemelt", default="HU", help="a kiemelt ország EU-kódja (alap: HU)")
    p.add_argument("--suly", default="", help="társadalmi súlyok, pl. foglalkoztatas=0.5,szegenyseg=0.25,realjovedelem=0.25")
    p.add_argument("--forras", choices=("auto", "statdata", "eurostat"), default="auto")
    p.add_argument("--adat", default="", help="egy korábbi .json: újraszámolás hálózat nélkül")
    p.add_argument("--ki", default=".", help="a kimeneti mappa")
    a = p.parse_args(argv)
    try:
        sulyok = sulyok_szovegbol(a.suly)
    except ValueError as ex:
        print(f"Hibás súly: {ex}", file=sys.stderr)
        return 2
    adat = adat_betolt(a.adat) if a.adat else asyncio.run(gyujt(a.tol, a.ig, forras=a.forras))
    try:
        e = elemez(adat, tol=a.tol, ig=a.ig, kiemelt=a.kiemelt, sulyok=sulyok)
    except ValueError as ex:
        print(f"Hibás beállítás: {ex}", file=sys.stderr)
        return 2
    szoveg = jelentes(e)
    os.makedirs(os.path.expanduser(a.ki), exist_ok=True)
    zaro = ((e.get("ablak") or {}).get("termelekenyseg") or {}).get("zaro") or "x"
    alap = os.path.join(os.path.expanduser(a.ki), f"ai_harmonikus_{a.tol}_{zaro}")
    _ir_es_ellenoriz(alap + ".md", szoveg.encode("utf-8"))
    _ir_es_ellenoriz(alap + ".json", json.dumps(
        {"keszult": datetime.now(timezone.utc).isoformat(timespec="seconds"), "adat": adat, "eredmeny": e},
        ensure_ascii=False, indent=1, default=str).encode("utf-8"))
    png = abra_png(e)
    if png:
        _ir_es_ellenoriz(alap + ".png", png)
    print(f"Kész (visszaolvasva): {alap}.md, {alap}.json" + (f", {alap}.png" if png else " — ábra nélkül"))
    if e.get("hiba"):
        print(f"Az elemzés nem készült el: {e['hiba']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(fo())
