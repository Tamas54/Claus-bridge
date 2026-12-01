"""SZÁLLÁSKÉPEK A JELENTÉSBEN (12-01 este, Bari-próba).

A Kommandant: „na meg látni kéne képeket” — és a Telegramra ment ügynök-üzenetről: „értékelhetetlen”. A jelentésben az
ügynök Markdown-képet ír (`[![név · értékelés · ár](kép)](foglalási link)`, a Trivago `kep` mezőjéből); ebből
- a kabin mutatja (a CSP csak saját forrást enged: a kép a `/api/ui/kep` továbbítón jön, itt engedett kép-CDN-ről);
- a Telegram fotóalbumot kap, felirattal és linkkel.

Csak az itt felsorolt szállás-/utazási kép-CDN-ről tölt le (a továbbító nem nyitott proxy: nincs SSRF), átirányítás
nélkül, méretkorláttal.
"""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: kép-CDN-ek: Trivago, Booking, Airbnb, Expedia/Hotels.com, Tripadvisor
ENGEDETT_HOSTOK = ("imgcy.trivago.com", "img.trivago.com", "bstatic.com", "muscache.com", "trvl-media.com",
                   "tripadvisor.com")
MAX_BAJT = 5_000_000
MAX_KEP = 6
LETOLT_TIMEOUT_S = 15.0

#: [![alt](kép)](link)  vagy  ![alt](kép)
KEP_MINTA = re.compile(r"\[!\[(?P<alt1>[^\]\n]{0,300})\]\((?P<kep1>https://[^\s)]+)\)\]\((?P<link>https?://[^\s)]+)\)"
                       r"|!\[(?P<alt2>[^\]\n]{0,300})\]\((?P<kep2>https://[^\s)]+)\)")


def engedett(url: str) -> bool:
    try:
        r = urlsplit(str(url))
    except ValueError:
        return False
    host = (r.hostname or "").lower()
    if r.scheme != "https" or not host or r.port not in (None, 443) or r.username or r.password:
        return False
    return any(host == h or host.endswith("." + h) for h in ENGEDETT_HOSTOK)


def kepek_ki(szoveg: str, max_db: int = MAX_KEP) -> list[dict]:
    """A jelentés Markdown-képei (csak engedett CDN-ről), sorrendben, ismétlés nélkül: [{alt, kep, link}]."""
    ki, latott = [], set()
    for m in KEP_MINTA.finditer(szoveg or ""):
        kep = m.group("kep1") or m.group("kep2")
        if not engedett(kep) or kep in latott:
            continue
        latott.add(kep)
        ki.append({"alt": (m.group("alt1") or m.group("alt2") or "").strip(), "kep": kep, "link": m.group("link") or ""})
        if len(ki) >= max_db:
            break
    return ki


def felirat(k: dict) -> str:
    """Telegram-felirat (HTML): a kép alt-szövege, linkként, ha van foglalási link."""
    alt = html.escape(k.get("alt") or "szállás")[:900]
    link = k.get("link") or ""
    if link.startswith(("https://", "http://")):
        return f'<a href="{html.escape(link, quote=True)}">{alt}</a>'
    return alt


async def letolt(url: str) -> tuple[bytes, str] | None:
    """A kép bájtjai és típusa — csak engedett CDN-ről, átirányítás nélkül, legfeljebb 5 MB; None, ha nem sikerült."""
    if not engedett(url):
        return None
    import httpx
    try:
        async with httpx.AsyncClient(timeout=LETOLT_TIMEOUT_S, follow_redirects=False) as c:
            async with c.stream("GET", url, headers={"User-Agent": "Mozilla/5.0 (claus-bridge kepek)",
                                                     "Accept": "image/jpeg,image/png;q=0.9,image/*;q=0.5"}) as r:
                tipus = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if r.status_code != 200 or not tipus.startswith("image/") or tipus == "image/svg+xml":
                    return None
                adat = bytearray()
                async for darab in r.aiter_bytes():
                    adat.extend(darab)
                    if len(adat) > MAX_BAJT:
                        return None
        return bytes(adat), tipus
    except Exception as e:  # noqa: BLE001
        logger.info("kepek: letöltés hiba (%s): %s", urlsplit(url).hostname, type(e).__name__)
        return None
