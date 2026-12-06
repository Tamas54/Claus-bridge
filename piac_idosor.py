"""Piaci idősor és összefüggés — determinisztikusan, LLM nélkül (12-06).

A Kommandant (Telegram, 12-06 17:07): „Hogy áll a bitcoin árfolyam? Mik a tendenciák? Van összefüggésben az arannyal?”
A Feldwebel csak a pillanatnyi árat kérhette le (`market_quote`), idősort nem: a tendenciát és a korrelációt egy
harmadik fél cikkéből idézte, és a végén felajánlotta, hogy „ha kéred, kiszámolom”. Most a `market_quote` a `period`
paraméterrel napi záróárakból összegez, a `compare`-rel a két eszköz napi hozamainak korrelációját is kiszámolja.

Az adat a StatData `yfinance` (action=history) válasza: {"symbol", "data": [{"date", "close", …}, …]}.
A kripto hétvégén is kereskedik, az arany és a részvény nem: a korreláció csak a KÖZÖS napokon számol, a hozam két
egymást követő közös nap között értendő.
"""
from __future__ import annotations

import math

#: a megengedett időszakok (a StatData yfinance `period`-je); más érték helyett az alapértelmezett megy
IDOSZAKOK = ("1mo", "3mo", "6mo", "1y", "2y", "5y")
ALAP_IDOSZAK = "6mo"
#: legalább ennyi közös hozam kell egy korrelációhoz (ennél kevesebből nem mondunk számot)
MIN_HOZAM = 10
#: a trendhez ennyi mintapont (egyenletesen a sorból, az utolsó mindig benne)
MINTAPONT = 8


def idoszak(ertek) -> str:
    s = str(ertek or "").strip().lower()
    return s if s in IDOSZAKOK else ALAP_IDOSZAK


def zaroarak(valasz) -> list[tuple[str, float]]:
    """A StatData history-válaszából [(dátum, záróár)], dátum szerint, a hiányos sorok nélkül."""
    sorok = (valasz or {}).get("data") if isinstance(valasz, dict) else None
    ki: dict[str, float] = {}
    for s in sorok or []:
        try:
            d, c = str(s.get("date") or "")[:10], float(s.get("close"))
        except (TypeError, ValueError, AttributeError):
            continue
        if d and math.isfinite(c) and c > 0:
            ki[d] = c
    return sorted(ki.items())


def _szazalek(uj: float, regi: float) -> float:
    return round((uj / regi - 1) * 100, 2)


def _hozamok(arak: list[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(arak, arak[1:])]


def _szoras(x: list[float]) -> float:
    if len(x) < 2:
        return 0.0
    m = sum(x) / len(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1))


def _pearson(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < MIN_HOZAM or n != len(y):
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return round(sxy / math.sqrt(sxx * syy), 2)


def _valtozas_napra(sor: list[tuple[str, float]], nap: int) -> float | None:
    """Változás % az utolsó záróárhoz képest `nap` naptári nappal korábbi (vagy az előtte lévő utolsó) záráshoz."""
    from datetime import date, timedelta
    if len(sor) < 2:
        return None
    utolso = date.fromisoformat(sor[-1][0])
    hatar = (utolso - timedelta(days=nap)).isoformat()
    korabbi = [c for d, c in sor if d <= hatar]
    return _szazalek(sor[-1][1], korabbi[-1]) if korabbi else None


def osszegez(symbol: str, sor: list[tuple[str, float]]) -> dict:
    """Egy eszköz idősorának összegzése: változás, csúcs, mélypont, ingadozás, trend-mintapontok."""
    if len(sor) < 2:
        return {"symbol": symbol, "hiba": "nincs elég napi adat az idősorhoz"}
    arak = [c for _, c in sor]
    csucs = max(sor, key=lambda t: t[1])
    melypont = min(sor, key=lambda t: t[1])
    hozam = _hozamok(arak)
    # a hétvégén is kereskedő eszköz (kripto) évente ~365 napot, a tőzsdei ~252-t ad
    hetvege = any(__import__("datetime").date.fromisoformat(d).weekday() >= 5 for d, _ in sor)
    evesito = math.sqrt(365 if hetvege else 252)
    lepes = max(1, (len(sor) - 1) // (MINTAPONT - 1))
    minta = sor[::lepes]
    if minta[-1] != sor[-1]:
        minta.append(sor[-1])
    return {
        "symbol": symbol,
        "idoszak": f"{sor[0][0]} – {sor[-1][0]}",
        "napok": len(sor),
        "elso_zaro": round(arak[0], 4),
        "utolso_zaro": round(arak[-1], 4),
        "valtozas_szazalek": _szazalek(arak[-1], arak[0]),
        "valtozas_30_nap_szazalek": _valtozas_napra(sor, 30),
        "valtozas_7_nap_szazalek": _valtozas_napra(sor, 7),
        "csucs": {"datum": csucs[0], "zaro": round(csucs[1], 4),
                  "tavolsag_szazalek": _szazalek(arak[-1], csucs[1])},
        "melypont": {"datum": melypont[0], "zaro": round(melypont[1], 4),
                     "tavolsag_szazalek": _szazalek(arak[-1], melypont[1])},
        "evesitett_volatilitas_szazalek": round(_szoras(hozam) * evesito * 100, 1),
        "trend_mintapontok": [{"datum": d, "zaro": round(c, 4)} for d, c in minta],
    }


def korrelacio(a_symbol: str, a: list[tuple[str, float]], b_symbol: str, b: list[tuple[str, float]]) -> dict:
    """A két eszköz napi (log)hozamainak Pearson-korrelációja a közös napokon: a teljes időszakra, az utolsó 90 és
    30 közös hozamra. Kevés közös adatnál nincs szám, csak az ok."""
    bd = dict(b)
    kozos = [(d, c, bd[d]) for d, c in a if d in bd]
    ha = _hozamok([c for _, c, _ in kozos])
    hb = _hozamok([c for _, _, c in kozos])
    ki = {"par": f"{a_symbol} ~ {b_symbol}", "modszer": "napi loghozamok Pearson-korrelációja, a közös napokon",
          "kozos_napok": len(kozos)}
    if len(ha) < MIN_HOZAM:
        ki["hiba"] = f"kevés közös nap ({len(kozos)}) — legalább {MIN_HOZAM + 1} kell"
        return ki
    ki["korrelacio_teljes"] = _pearson(ha, hb)
    if len(ha) >= 90:
        ki["korrelacio_utolso_90"] = _pearson(ha[-90:], hb[-90:])
    ki["korrelacio_utolso_30"] = _pearson(ha[-30:], hb[-30:])
    ki["idoszak"] = f"{kozos[0][0]} – {kozos[-1][0]}"
    ki["ertelmezes"] = ("|r| < 0,2: gyakorlatilag nincs együttmozgás; 0,2–0,5: gyenge; 0,5–0,7: közepes; "
                        "> 0,7: erős. Előjel: + együtt, − ellentétesen mozognak. A korreláció nem ok-okozat.")
    return ki
