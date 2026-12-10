# -*- coding: utf-8 -*-
"""Geo-ár kutatás (12-10): ország szerinti kijáratok keresése és ELLENŐRZÉSE.

Forrás: a nyilvános, országcímkés ingyenes proxylisták (proxifly/free-proxy-list, iplocate/free-proxy-list).
Minden jelöltet ugyanazon a kijáraton ellenőrzünk (Cloudflare /cdn-cgi/trace: loc=, ip=), és csak az marad, ahol a
ténylegesen látott ország = a kért ország. A gép saját hálózatához nem nyúl: a proxy kérésenként megy (curl_cffi).
Kimenet: JSON a megadott fájlba (ország → [{proxy, loc, colo, ms}]) — a kimenet NEM kerül a repóba (rövid életű címek).

Futtatás: ~/Hirmagnetmcp/.venv/bin/python kijarat.py ki.json DE US TR IN TH AE PL LK HU
"""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from curl_cffi import requests as R

LISTAK = [
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/{cc}/data.txt",
    "https://raw.githubusercontent.com/iplocate/free-proxy-list/main/countries/{cc}/proxies.txt",
]
TRACE = "https://www.cloudflare.com/cdn-cgi/trace"
MAX_JELOLT = 160      # országonként legfeljebb ennyit próbálunk
CEL_JO = 4            # országonként ennyi jó kijárat elég
TIMEOUT = 12


def jeloltek(cc: str) -> list[str]:
    ki: list[str] = []
    for minta in LISTAK:
        try:
            r = R.get(minta.format(cc=cc), timeout=20)
            if r.status_code == 200:
                for ln in r.text.splitlines():
                    ln = ln.strip()
                    if "://" in ln and not ln.startswith("#") and ln.split("://")[0] in ("http", "https", "socks5"):
                        ki.append(ln.replace("socks5://", "socks5h://"))
        except Exception:  # noqa: BLE001
            pass
    # http(s) előre (gyorsabb), duplikátum ki
    latott, rend = set(), []
    for p in sorted(ki, key=lambda s: (not s.startswith("http"), s)):
        if p not in latott:
            latott.add(p)
            rend.append(p)
    return rend[:MAX_JELOLT]


def trace(proxy: str | None) -> dict | None:
    t0 = time.time()
    try:
        r = R.get(TRACE, proxy=proxy, timeout=TIMEOUT, impersonate="chrome")
        if r.status_code != 200:
            return None
        loc = re.search(r"^loc=(\w\w)$", r.text, re.M)
        colo = re.search(r"^colo=(\w+)$", r.text, re.M)
        ip = re.search(r"^ip=(\S+)$", r.text, re.M)
        return {"loc": loc and loc.group(1), "colo": colo and colo.group(1), "ip": ip and ip.group(1),
                "ms": int((time.time() - t0) * 1000)}
    except Exception:  # noqa: BLE001
        return None


def keres(cc: str) -> list[dict]:
    jo: list[dict] = []
    js = jeloltek(cc)
    with ThreadPoolExecutor(40) as ex:
        fut = {ex.submit(trace, p): p for p in js}
        for f in as_completed(fut):
            t = f.result()
            if t and t["loc"] == cc:
                jo.append({"proxy": fut[f], **t})
    jo.sort(key=lambda x: x["ms"])
    print(f"{cc}: {len(js)} jelölt → {len(jo)} ellenőrzött ({', '.join(str(x['ms']) for x in jo[:6])} ms)",
          flush=True)
    return jo


if __name__ == "__main__":
    ki = {}
    for cc in sys.argv[2:]:
        ki[cc] = keres(cc.upper())
    json.dump(ki, open(sys.argv[1], "w"), indent=1)
