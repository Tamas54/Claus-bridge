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
    sorok = list(csv.DictReader(open(os.path.join(ITT, "gf_nyers.csv"), encoding="utf-8")))

    def oszlop(r: dict) -> str | None:
        if r["gl_param"] and r["kijarat"] == "gep-sajat":
            return f"HU-IP gl={r['gl_param']}"
        if r["kijarat"] == "gep-sajat":
            return "HU-IP"
        if r["kijarat"].startswith("proxy-"):
            return f"{r['ip_orszag_trace']}-IP" + (f" (Google: {r['google_location']})" if r["google_location"] else "")
        if r["kijarat"].startswith("echolot-engine") and r["ip_orszag_trace"] not in ("", "?") and not r["gl_param"]:
            return f"{r['ip_orszag_trace']}-IP (Engine)"
        return None

    t: dict[tuple, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    for r in sorok:
        if not r["ar"] or not r["ido_utc"].startswith("2026-12-1"):
            continue
        o = oszlop(r)
        if not o:
            continue
        k = (r["ut"].split()[0], r["legitarsasag"], r["indul"].replace(" ", " "), r["erkezik"].replace(" ", " "))
        t[k][o].add(int(r["ar"]))
    oszl = sorted({o for v in t.values() for o in v}, key=lambda o: (not o.startswith("HU-IP"), "gl=" in o, o))
    ip_oszl = [o for o in oszl if "gl=" not in o]
    print("| út | légitársaság | indul → érkezik | " + " | ".join(ip_oszl) + " |")
    print("|" + "---|" * (3 + len(ip_oszl)))
    for k in sorted(t, key=lambda k: (k[0], min(min(s) for s in t[k].values()))):
        v = t[k]
        if sum(1 for o in ip_oszl if o in v) < 2:
            continue
        print(f"| {k[0]} | {k[1]} | {k[2]} → {k[3]} | "
              + " | ".join("/".join(str(x) for x in sorted(v[o])) if o in v else "" for o in ip_oszl) + " |")
    gl = [o for o in oszl if "gl=" in o]
    egyezik = sum(1 for k, v in t.items() if "HU-IP" in v and all(v[o] <= v["HU-IP"] | v[o] for o in gl if o in v))
    elter = [(k, {o: v[o] for o in gl if o in v and not (v[o] & v["HU-IP"])}) for k, v in t.items() if "HU-IP" in v]
    elter = [(k, d) for k, d in elter if d]
    print(f"\n`gl` piacparaméter a HU kijáratról ({len(gl)} piac): {egyezik} járat; eltérő ár: "
          + ("nincs" if not elter else "; ".join(f"{k[1]} {k[2]}: {d}" for k, d in elter)))


if __name__ == "__main__":
    print("## Booking.com — látogatói ország, SZOBASZINT (EUR, foglalható végösszeg, teljes tartózkodás, 2 fő)\n")
    booking(False)
    print("\n## Booking.com — kereső-kártya ára (csak tájékoztató: a kártya adótartalma piaconként eltér)\n")
    booking(True)
    print("\n## Google Flights — kijárat országa (EUR, oda-vissza, 1 felnőtt)\n")
    gf()
