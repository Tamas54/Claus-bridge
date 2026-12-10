# -*- coding: utf-8 -*-
"""Geo-ár kutatás (12-10/11): a nyers CSV-kből a jelentés táblázatai (markdown a stdout-ra).

  * booking_mcp_nyers.csv — Booking.com: ugyanaz a szálloda, szoba, ellátás és lemondási feltétel, csak a látogató
    országa (`user_country_code`) más; egy NL-IP-s weboldal-mérés (brave-mcp) is benne.
  * gf_nyers.csv — Google Flights: ugyanaz a járat (légitársaság + indulás + érkezés [+ időtartam, átszállóhely]),
    különböző kijáratokról (gép = HU, ország-proxy, Echolot Engine = DE) és `gl` paraméterrel a HU kijáratról.

Futtatás: python3 osszegzes.py  (csak a standard könyvtár kell)
"""
from __future__ import annotations

import csv
import os
from collections import defaultdict

ITT = os.path.dirname(os.path.abspath(__file__))
ORSZAGOK = ["hu", "de", "nl", "NL-IP", "us", "tr", "in", "th", "ae", "pl", "lk"]


def _f(x: str) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def booking(kartya: bool) -> None:
    """kartya=False: szobaszint (room_search price_total + az NL-IP weboldal) — ez a foglalható végösszeg, ezt vetjük
    össze. kartya=True: a kereső-kártya „book” ára — 12-10 mérve: piaconként más adótartalommal (Fin Mirissa: us-ra a
    kártyán 452.67 = 534.15/1.18, a szobaszinten 534.15), ezért csak tájékoztató."""
    sorok = list(csv.DictReader(open(os.path.join(ITT, "booking_mcp_nyers.csv"), encoding="utf-8")))
    # kulcs: eset + szálloda + tétel + lemondás; értékenként országonként a LEGFRISSEBB mérés
    t: dict[tuple, dict[str, tuple[str, float]]] = defaultdict(dict)
    for r in sorok:
        ar = _f(r["ar"])
        if ar is None or ("accommodations_search" in r["forras"]) != kartya:
            continue
        k = (r["eset"].split(" 20")[0], r["szallas"], r["szoba_vagy_tetel"], r["lemondas"])
        c = r["orszag_param"]
        if c not in t[k] or r["ido_utc"] >= t[k][c][0]:
            t[k][c] = (r["ido_utc"], ar)
    cs = [c for c in ORSZAGOK if any(c in v for v in t.values())]
    print("| eset | szállás | tétel | lemondás | " + " | ".join(cs) + " | a HU-hoz képest |")
    print("|" + "---|" * (5 + len(cs)))
    for k in sorted(t):
        v = t[k]
        if len(v) < 2:
            continue
        hu = v.get("hu", (None, None))[1]
        lo_c = min(v, key=lambda c: v[c][1])
        hi_c = max(v, key=lambda c: v[c][1])
        lo, hi = v[lo_c][1], v[hi_c][1]
        if not hu:
            elt = ""
        elif lo < hu - 0.6:  # a weboldal egész euróra kerekít
            elt = f"{lo_c}: {(lo - hu) / hu * 100:+.1f}%"
        elif hi > hu + 0.6:
            elt = f"a HU a legolcsóbb ({hi_c}: {(hi - hu) / hu * 100:+.1f}%)"
        else:
            elt = "mind azonos"
        print("| " + " | ".join(k) + " | " + " | ".join(f"{v[c][1]:.0f}" if c in v else "" for c in cs)
              + f" | {elt} |")


def gf() -> None:
    """Minden nem-HU mérést a HU kijárat IDŐBEN LEGKÖZELEBBI mérésével vetünk össze (ugyanaz a járat), mert a GF-ár
    óráról órára mozog (12-10: 964 → 963 EUR egy óra alatt)."""
    from datetime import datetime

    sorok = [r for r in csv.DictReader(open(os.path.join(ITT, "gf_nyers.csv"), encoding="utf-8")) if r["ar"]]

    def ido(r: dict) -> datetime:
        return datetime.strptime(r["ido_utc"], "%Y-%m-%dT%H:%MZ")

    def kulcs(r: dict) -> tuple:
        return (r["ut"].split()[0], r["legitarsasag"], r["indul"].replace("\u202f", " "), r["erkezik"].replace("\u202f", " "))

    def kijarat(r: dict) -> str | None:
        if r["kijarat"] == "gep-sajat":
            return f"HU-IP, gl={r['gl_param']}" if r["gl_param"] else None
        if r["gl_param"]:
            return None
        if r["kijarat"].startswith("proxy-"):
            return f"{r['ip_orszag_trace']}-IP (proxy; Google: {r['google_location'] or '?'})"
        if r["kijarat"].startswith("echolot-engine") and r["ip_orszag_trace"] not in ("", "?"):
            return f"{r['ip_orszag_trace']}-IP (Echolot Engine)"
        return None

    hu = defaultdict(list)
    for r in sorok:
        if r["kijarat"] == "gep-sajat" and not r["gl_param"]:
            hu[kulcs(r)].append(r)
    stat: dict[str, dict] = defaultdict(lambda: {"par": 0, "egyezik": 0, "elter": [], "csak_itt": set(), "ido": set()})
    for r in sorok:
        k_ = kijarat(r)
        if not k_:
            continue
        s_ = stat[k_]
        s_["ido"].add(r["ido_utc"][11:16])
        jel = hu.get(kulcs(r))
        if not jel:
            s_["csak_itt"].add(f"{kulcs(r)[1]} {kulcs(r)[2]}")
            continue
        h = min(jel, key=lambda x: abs((ido(x) - ido(r)).total_seconds()))
        s_["par"] += 1
        d = int(r["ar"]) - int(h["ar"])
        if abs(d) <= 2:
            s_["egyezik"] += 1
        else:
            s_["elter"].append(f"{kulcs(r)[0]} {kulcs(r)[1]} {kulcs(r)[2]}→{kulcs(r)[3]}: {r['ar']} vs HU {h['ar']}"
                               + (f" ({r['idotartam']}, {r['atszallas_helyek']} | HU: {h['idotartam']}, "
                                  f"{h['atszallas_helyek']})" if r.get("idotartam") or h.get("idotartam") else ""))
    print("| kijárat | mérés (UTC) | párosított ajánlat | azonos ár (±2 EUR) | eltérő ár | csak itt látszó járat |")
    print("|---|---|---|---|---|---|")
    for k_ in sorted(stat, key=lambda x: ("gl=" in x, x)):
        s_ = stat[k_]
        print(f"| {k_} | {', '.join(sorted(s_['ido']))} | {s_['par']} | {s_['egyezik']} | "
              f"{'<br>'.join(s_['elter']) or '–'} | {', '.join(sorted(s_['csak_itt'])) or '–'} |")


if __name__ == "__main__":
    print("## Booking.com — látogatói ország, SZOBASZINT (EUR, foglalható végösszeg, teljes tartózkodás, 2 fő)\n")
    booking(False)
    print("\n## Booking.com — kereső-kártya ára (csak tájékoztató: a kártya adótartalma piaconként eltér)\n")
    booking(True)
    print("\n## Google Flights — kijárat országa vs a legközelebbi HU-mérés (EUR, oda-vissza, 1 felnőtt)\n")
    gf()
