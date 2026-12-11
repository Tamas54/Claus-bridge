# -*- coding: utf-8 -*-
"""Geo-ár kutatás (12-10): Google Flights — számít-e a KÉRDEZŐ IP-címének országa és a `gl` piacparaméter?

Ugyanaz a URL (curr=EUR, hl=en, SOCS-süti — a 12-07-i Engine-út mintája), különböző kijáratokról:
  * a gép saját kijárata (HU), kérésenkénti proxyk nélkül;
  * ellenőrzött ország-proxyk (kijarat.py) — minden mérés előtt és után Cloudflare-trace ugyanazon a proxyn;
  * a HU kijáratról `gl=XX` paraméterrel (a paraméteres piac, elválasztva az IP-hatástól).
A Google a lapon kiírja, melyik országnak vette a kérdezőt („Location …”) — ez is a sorba kerül.
Egy sor = egy járat-ajánlat (légitársaság + indulás + érkezés + átszállás) ára EUR-ban, oda-vissza, 1 felnőtt.

Futtatás: ~/Hirmagnetmcp/.venv/bin/python gf_meres.py kijaratok.json kimenet.csv [orszagonkent_proxy=2]
"""
from __future__ import annotations

import csv
import html as H
import json
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import quote

from curl_cffi import requests as R

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from kijarat import trace  # noqa: E402

UTAK = [  # (azonosító, honnan, hova, oda, vissza)
    ("BUD-CMB 02-03/02-17", "BUD", "CMB", "2027-02-03", "2027-02-17"),
    ("BUD-TLS 05-16/05-20", "BUD", "TLS", "2027-05-16", "2027-05-20"),
]
CIMKE = re.compile(r'aria-label="From (\d[\d,]*) euros round trip total\.\s*([^"]*?)Select flight"')
HELY = re.compile(r"<span>Location</span>&#8203;<span class=\"\w+\">([^<]+)</span>")
MEZOK = ["ido_utc", "forras", "ut", "kijarat", "ip_orszag_trace", "colo", "gl_param", "google_location",
         "legitarsasag", "indul", "erkezik", "atszallas", "ar", "penznem", "megjegyzes", "idotartam", "atszallas_helyek"]


def url(honnan, hova, oda, vissza, gl=""):
    q = f"Flights to {hova} from {honnan} on {oda} through {vissza}"
    return f"https://www.google.com/travel/flights?q={quote(q)}&curr=EUR&hl=en" + (f"&gl={gl}" if gl else "")


def elemez(h: str) -> tuple[str, list[dict]]:
    hely = HELY.search(h)
    ki, latott = [], set()
    for m in CIMKE.finditer(h):
        ar = int(m.group(1).replace(",", ""))
        t = H.unescape(m.group(2))
        legi = re.search(r"flight with ([^.]+)\.", t)
        atsz = re.search(r"(Nonstop|\d+ stops?) flight", t)
        ind = re.search(r"Leaves .*? at (\d{1,2}:\d{2}\s?[AP]M)", t)
        erk = re.search(r"arrives at .*? at (\d{1,2}:\d{2}\s?[AP]M)", t)
        ido = re.search(r"Total duration ([^.]+)\.", t)
        helyek = "+".join(re.findall(r"layover at (.+?) in ", t))
        k = (legi and legi.group(1), ind and ind.group(1), erk and erk.group(1), ido and ido.group(1), helyek, ar)
        if k in latott:
            continue
        latott.add(k)
        ki.append({"legitarsasag": legi.group(1) if legi else "", "indul": ind.group(1) if ind else "",
                   "erkezik": erk.group(1) if erk else "", "atszallas": atsz.group(1) if atsz else "", "ar": ar,
                   "megjegyzes": "kézipoggyász (bin) nincs benne" if "overhead bin" in t else "",
                   "idotartam": ido.group(1) if ido else "", "atszallas_helyek": helyek})
    return (hely.group(1) if hely else ""), ki


def lap(u: str, proxy: str | None) -> str:
    for proba in range(2):
        try:
            r = R.get(u, proxy=proxy, impersonate="chrome", timeout=45,
                      headers={"Cookie": "SOCS=CAI", "Accept-Language": "en-US,en;q=0.9"})
            if r.status_code == 200 and "round trip total" in r.text:
                return r.text
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
    return ""


def meres(w, kijarat: str, proxy: str | None, gl: str = "", varhato: str = "") -> int:
    elotte = trace(proxy)
    if not elotte or (varhato and elotte["loc"] != varhato):
        print(f"  {kijarat}: a kijárat nem ellenőrizhető ({elotte and elotte['loc']})", flush=True)
        return 0
    n = 0
    for azon, a, b, oda, vissza in UTAK:
        h = lap(url(a, b, oda, vissza, gl), proxy)
        hely, jaratok = elemez(h) if h else ("", [])
        most = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        if not jaratok:
            w.writerow({"ido_utc": most, "forras": "Google Flights", "ut": azon, "kijarat": kijarat,
                        "ip_orszag_trace": elotte["loc"], "colo": elotte["colo"], "gl_param": gl,
                        "google_location": hely, "megjegyzes": "nincs járat a lapon / hiba"})
            continue
        for j in jaratok:
            w.writerow({"ido_utc": most, "forras": "Google Flights", "ut": azon, "kijarat": kijarat,
                        "ip_orszag_trace": elotte["loc"], "colo": elotte["colo"], "gl_param": gl,
                        "google_location": hely, **j, "penznem": "EUR"})
            n += 1
        print(f"  {kijarat} gl={gl or '-'} {azon}: {len(jaratok)} ajánlat, Location={hely}, "
              f"legolcsóbb {min(j['ar'] for j in jaratok)} EUR", flush=True)
    utana = trace(proxy)
    if varhato and (not utana or utana["loc"] != varhato):
        print(f"  {kijarat}: UTÁNA más ország/nem válaszol ({utana and utana['loc']}) — a sorai gyanúsak", flush=True)
    return n


if __name__ == "__main__":
    kij = json.load(open(sys.argv[1]))
    db = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    uj = not __import__("os").path.exists(sys.argv[2])
    with open(sys.argv[2], "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MEZOK)
        if uj:
            w.writeheader()
        print("HU (a gép saját kijárata), gl nélkül", flush=True)
        meres(w, "gep-sajat", None, "", "HU")
        for cc, lista in kij.items():
            ok = 0
            for p in lista:
                if ok >= db:
                    break
                if meres(w, f"proxy-{cc}#{ok + 1}", p["proxy"], "", cc):
                    ok += 1
                f.flush()
        print("HU kijárat, gl=XX paraméterrel", flush=True)
        for cc in ["HU", "DE", "US", "TR", "IN", "TH", "AE", "PL", "LK"]:
            meres(w, "gep-sajat", None, cc, "HU")
            f.flush()
            time.sleep(2)
