# -*- coding: utf-8 -*-
"""Geo-ár kutatás (12-10): a Google Flights mérése FRISSEN ellenőrzött ország-proxyn.

Az ingyenes proxyk perceken belül kihalnak (12-10 mérve: a 10 perce ellenőrzöttek többsége már nem válaszolt), ezért
itt jelöltenként: Cloudflare-trace → ha az ország stimmel, AZONNAL a mérés ugyanazon a proxyn (gf_meres.meres, ami
előtte és utána is trace-el). Országonként `db` sikeres kijáratig.

Futtatás: ~/Hirmagnetmcp/.venv/bin/python gf_elo.py kimenet.csv db ORSZÁG...
"""
from __future__ import annotations

import csv
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gf_meres as G  # noqa: E402
from kijarat import jeloltek, trace  # noqa: E402


def orszag(w, f, cc: str, db: int) -> int:
    js = jeloltek(cc)
    ok = 0
    # 20-asával párhuzamos előszűrés, a jók azonnal mennek mérésre (sorban, hogy a Google-t ne terheljük)
    for i in range(0, len(js), 20):
        with ThreadPoolExecutor(20) as ex:
            res = list(ex.map(trace, js[i:i + 20]))
        for p, t in zip(js[i:i + 20], res):
            if not t or t["loc"] != cc:
                continue
            if G.meres(w, f"proxy-{cc}#{ok + 1}", p, "", cc):
                ok += 1
                f.flush()
            if ok >= db:
                return ok
    return ok


if __name__ == "__main__":
    ki, db = sys.argv[1], int(sys.argv[2])
    uj = not os.path.exists(ki)
    with open(ki, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=G.MEZOK)
        if uj:
            w.writeheader()
        G.meres(w, "gep-sajat", None, "", "HU")  # alapvonal elöl és hátul: a két HU-mérés közti eltérés = időbeli zaj
        f.flush()
        for cc in sys.argv[3:]:
            n = orszag(w, f, cc.upper(), db)
            print(f"{cc}: {n} sikeres kijárat", flush=True)
        G.meres(w, "gep-sajat", None, "", "HU")
