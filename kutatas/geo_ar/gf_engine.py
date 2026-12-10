# -*- coding: utf-8 -*-
"""Geo-ár kutatás (12-10): Google Flights az Echolot Engine http-kijáratán (Hostman, DE) — ugyanaz a URL, mint a
gf_meres.py-ban (curr=EUR, hl=en, SOCS-süti). A kijárat országa előtte Cloudflare-trace-szel, ugyanazon az úton.
Futtatás: ~/Hirmagnetmcp/.venv/bin/python gf_engine.py kimenet.csv (curl_cffi + httpx kell; az engine_client a repóból)
A kulcsot a Bridge .env-jéből olvassa (a folyamat környezetébe), kiírás nélkül."""
from __future__ import annotations

import asyncio
import csv
import os
import re
import sys
from datetime import datetime, timezone

ITT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(ITT, "..", ".."))
sys.path.insert(0, ITT)
sys.path.insert(0, REPO)
for ln in open(os.path.expanduser("~/Claus/claus-bridge-mcp/.env")):
    ln = ln.strip()
    if ln and not ln.startswith("#") and "=" in ln:
        k, v = ln.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
import engine_client as E  # noqa: E402

from gf_meres import MEZOK, UTAK, elemez, url  # noqa: E402


async def scrape(u: str, fmt: str = "html") -> tuple[str, dict]:
    # 12-11: a rawHtml-t az Engine 1 000 000 karakternél levágja (a GF-lap 2,2 MB, az ajánlatok a végén) → "html" formátum
    d = await E.hivas("scrape", {"url": u, "formats": [fmt], "proxy": "basic", "onlyMainContent": False,
                                 "maxAge": 0, "headers": {"Cookie": "SOCS=CAI", "Accept-Language": "en-US,en;q=0.9"}},
                      max_chars=6_000_000)
    data = d.get("data") or {}
    return data.get(fmt) or "", data.get("metadata") or {}


async def main(ki: str) -> None:
    tr, meta = await scrape("https://www.cloudflare.com/cdn-cgi/trace", "markdown")
    loc = re.search(r"loc=(\w\w)", tr)
    colo = re.search(r"colo=(\w+)", tr)
    print("Engine kijárat:", loc and loc.group(1), colo and colo.group(1), meta.get("servedBy"))
    uj = not os.path.exists(ki)
    with open(ki, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MEZOK)
        if uj:
            w.writeheader()
        for azon, a, b, oda, vissza in UTAK:
            for gl in ("", "LK"):
                for _ in range(3):  # ha az Engine chrome-ra eszkalál (más kijárat, üres lap), újrapróba
                    h, m = await scrape(url(a, b, oda, vissza, gl))
                    hely, jaratok = elemez(h)
                    if jaratok and m.get("servedBy") == "http@direct":
                        break
                most = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
                print(f"  engine gl={gl or '-'} {azon}: {len(jaratok)} ajánlat, Location={hely}, {m.get('servedBy')}")
                kozvetlen = m.get("servedBy") == "http@direct"  # csak ez a trace-elt (Hostman) kijárat; a chrome@brave más IP
                for j in jaratok or [{}]:
                    w.writerow({"ido_utc": most, "forras": "Google Flights", "ut": azon,
                                "kijarat": f"echolot-engine ({m.get('servedBy')})",
                                "ip_orszag_trace": (loc and loc.group(1)) if kozvetlen else "?",
                                "colo": (colo and colo.group(1)) if kozvetlen else "",
                                "gl_param": gl, "google_location": hely, "penznem": "EUR" if j else "", **j})


asyncio.run(main(sys.argv[1]))
