"""MUNKANAPTÁR (2026-11-30, Opus-prompt 14) — melyik nap munkanap, és hova esik egy N napos határidő. Becslés nélkül.

HONNAN: a saját `~/Claus/ai-conversioneditor/app/tools/workcalendar.py` (2026-10-18, a jelenléti ív sablonjához) —
ÁTMÁSOLVA, nem újraírva; az adatfájlok is onnan jönnek (`munkanaptar_adat/hu/ÉÉÉÉ.json`, a forrásukkal).

  munkaszüneti nap  az Mt. 102. § (1) szerint (2012. évi I. törvény): január 1., március 15., nagypéntek,
                    húsvéthétfő, május 1., pünkösdhétfő, augusztus 20., október 23., november 1., december 25–26. —
                    a húsvéthoz kötötteket a Gergely-naptári húsvétból számoljuk
  áthelyezés        az adott évi munkarend-rendelet áthelyezett munkanapjai (szombat) és pihenőnapjai, évenként egy
                    adatfájlban, a forrással (NJT-hivatkozás, lekérés napja)

Amelyik évre nincs adatfájl, arra `NincsEv` jön — a naptár nem találgat, és a hívó (az ügyvivő jogi lapja) a mezőt
üresen hagyja, kimondva. Új év: az NJT-ről a „…évi munkaszüneti napok körüli munkarendről” rendelet 2. §-a egy új fájlba.

HATÁRIDŐ (`hatarido`): a kezdőnaphoz N naptári nap, N munkanap, N hónap vagy N év — a kód számol, a SZABÁLY (melyik
egység, honnan indul) a forrásolt jogszabályhelyből jön (ugy_jog.py). Azt, hogy a munkaszüneti napra eső utolsó nap
eltolódik-e, ez a modul NEM dönti el: kimondja (`utolso_nap_munkaszuneti`), és a hívó a jogszabály szerint jár el.
"""
from __future__ import annotations

import datetime as dt
import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

ADAT = Path(__file__).resolve().parent / "munkanaptar_adat"
MT = {"cim": "2012. évi I. törvény a munka törvénykönyvéről (Mt.) 102. § (1)", "url": "https://njt.jog.gov.hu/eli/TV/2012/1"}
_FIX = {(1, 1): "Újév", (3, 15): "Nemzeti ünnep", (5, 1): "A munka ünnepe", (8, 20): "Az államalapítás ünnepe",
        (10, 23): "Nemzeti ünnep", (11, 1): "Mindenszentek", (12, 25): "Karácsony", (12, 26): "Karácsony"}
NAPOK = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")
EGYSEGEK = ("nap", "munkanap", "honap", "ev")
EGYSEG_NEV = {"nap": "naptári nap", "munkanap": "munkanap", "honap": "hónap", "ev": "év"}


class NincsEv(ValueError):
    pass


def husvet(ev: int) -> dt.date:
    """Húsvétvasárnap (Gergely-naptár, anonim algoritmus)."""
    a, b, c = ev % 19, ev // 100, ev % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    honap = (h + l_ - 7 * m + 114) // 31
    nap = (h + l_ - 7 * m + 114) % 31 + 1
    return dt.date(ev, honap, nap)


def unnepek(ev: int) -> dict[dt.date, str]:
    """Az Mt. 102. § (1) munkaszüneti napjai az adott évben."""
    ki = {dt.date(ev, m, d): nev for (m, d), nev in _FIX.items()}
    h = husvet(ev)
    ki[h - dt.timedelta(days=2)] = "Nagypéntek"
    ki[h + dt.timedelta(days=1)] = "Húsvéthétfő"
    ki[h + dt.timedelta(days=50)] = "Pünkösdhétfő"
    return ki


@functools.lru_cache(maxsize=32)
def ev_adat(ev: int, orszag: str = "HU") -> dict[str, Any]:
    p = ADAT / orszag.lower() / f"{ev}.json"
    if not p.exists():
        ismert = sorted(int(f.stem) for f in (ADAT / orszag.lower()).glob("*.json"))
        raise NincsEv(f"a(z) {ev}. évi munkarend nincs betöltve (a rendelet adata hiányzik) — ismert évek: "
                      f"{', '.join(map(str, ismert)) or 'nincs'}. Nem találgatom.")
    d = json.loads(p.read_text("utf-8"))
    return {"munkanapok": {dt.date.fromisoformat(x) for x in d.get("workdays", [])},
            "pihenonapok": {dt.date.fromisoformat(x) for x in d.get("restdays", [])}, "forras": d.get("source") or {}}


@dataclass
class Nap:
    datum: dt.date
    fajta: str                       # munkanap | athelyezett_munkanap | hetvege | unnep | pihenonap
    nev: Optional[str] = None        # a munkaszüneti nap neve
    hetnap: str = ""

    @property
    def munkanap(self) -> bool:
        return self.fajta in ("munkanap", "athelyezett_munkanap")


def nap(d: dt.date, orszag: str = "HU") -> Nap:
    ea = ev_adat(d.year, orszag)
    hn = NAPOK[d.weekday()]
    u = unnepek(d.year)
    if d in u:
        return Nap(d, "unnep", u[d], hn)
    if d in ea["munkanapok"]:
        return Nap(d, "athelyezett_munkanap", None, hn)
    if d in ea["pihenonapok"]:
        return Nap(d, "pihenonap", None, hn)
    return Nap(d, "hetvege" if d.weekday() >= 5 else "munkanap", None, hn)


def forrasok(ev: int, orszag: str = "HU") -> list[dict[str, str]]:
    f = ev_adat(ev, orszag)["forras"]
    return [MT, {"cim": f.get("title") or "", "url": f.get("url") or "", "lekerve": f.get("retrieved") or ""}]


def _honap_hozzaad(d: dt.date, n: int) -> dt.date:
    """N hónap: ugyanaz a naptári nap; ha az a hónapban nincs (jan. 31. + 1 hónap), a hónap utolsó napja."""
    h = d.month - 1 + n
    ev, ho = d.year + h // 12, h % 12 + 1
    utolso = (dt.date(ev + (ho == 12), ho % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(ev, ho, min(d.day, utolso))


def hatarido(kezd: dt.date, n: int, egyseg: str) -> dict:
    """A kezdőnaptól N `egyseg` → {datum, egyseg, n, forrasok, utolso_nap_munkaszuneti, ok}. A `datum` None, ha a
    számításhoz hiányzik a munkarend (munkanapnál), és az `ok` kimondja. A kezdőnap nem számít bele (a következő nap az
    első); munkanapnál csak a munkanap számít."""
    if egyseg not in EGYSEGEK or int(n) < 0:
        raise ValueError(f"egység: {' | '.join(EGYSEGEK)}, és n ≥ 0")
    n = int(n)
    ki: dict = {"n": n, "egyseg": egyseg, "egyseg_nev": EGYSEG_NEV[egyseg], "kezd": kezd.isoformat(), "datum": None,
                "forrasok": [], "utolso_nap_munkaszuneti": None, "ok": ""}
    try:
        if egyseg == "nap":
            d = kezd + dt.timedelta(days=n)
        elif egyseg == "honap":
            d = _honap_hozzaad(kezd, n)
        elif egyseg == "ev":
            d = _honap_hozzaad(kezd, 12 * n)
        else:
            d, maradt = kezd, n
            while maradt > 0:
                d += dt.timedelta(days=1)
                if nap(d).munkanap:
                    maradt -= 1
            ki["forrasok"] = forrasok(kezd.year) + ([] if d.year == kezd.year else forrasok(d.year)[1:])
        ki["datum"] = d.isoformat()
        try:
            utolso = nap(d)
            ki["utolso_nap_munkaszuneti"] = not utolso.munkanap
            if not utolso.munkanap:
                ki["ok"] = (f"az utolsó nap ({d.isoformat()}, {utolso.hetnap}) nem munkanap — hogy eltolódik-e, azt a "
                            f"jogszabály mondja meg, nem toltam el")
        except NincsEv as e:
            ki["ok"] = f"az utolsó napról nem tudom, munkanap-e: {e}"
    except NincsEv as e:
        ki["ok"] = str(e)
    return ki
