"""UTAZÁS — repülőjegy, szállás és csomagút ÁRA, nemzetközi forrásból, dátummal és létszámmal (2026-12-01).

A Kommandant (12-01), a #30-as Utazás-összevető hurghadai próbája után: „Ráadásul csak magyar forrásokat vetett
össze. NAMOST!” Az ügynök a repülőjegyárat sehol nem kapta meg (a Wizz, a Kiwi és a Skyscanner JavaScriptből tölt),
a Booking-oldalt dátum nélkül nyitotta, és csak magyar irodákat nézett. A régi ötlet (2025-07, TravelAI: `~/utazo`,
`~/travel-search-mvp`, a régi SSD-ről visszamásolva) az Amadeus self-service API-ra épült — az 2026-07-17 óta
megszűnt, a kulcs halott. Ez a modul kulcs nélkül, a Brave-renderre épül (a lapot a böngésző tölti be, mi a szövegét
elemezzük):

  repulo  — Google Flights: MINDEN légitársaság és jegyiroda egy lapon, több indulási repülőtérrel (BUD mellett VIE,
            BTS, DEB …), oda-vissza vagy csak oda, 1 felnőttre számolt árral (a létszámmal szorozva is)
  szallas — Booking.com dátumos szállodaoldala: szobánként a végösszeg, az ellátás és a lemondási feltétel
  csomag  — utazásközvetítő szállodaoldala (az Invia-hálózat: invia.hu, invia.cz, invia.sk, travelplanet.pl;
            és bármely más iroda lapja): „-tól” ár, havi ártrend, dátumos ajánlatok — bármely pénznemben

Minden ár mellett a forrás URL-je és a lekérdezés ideje; a nem forintos árat az MNB mai árfolyamán forintra is
átszámolja. Kapcsolódó memória: feedback_ajanlasi_szabaly (5. pont: „kié a polc” — ne csak magyar forrás)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import date, datetime, timezone
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

logger = logging.getLogger("utazas")

#: Ennyi indulási repülőtér egy hívásban (párhuzamos renderek; egy render ~10–20 mp).
MAX_REPTER = 4
#: A Brave-render várakozása: a Google Flights és a Booking az árat a betöltés után tölti.
VARAKOZAS_MS = 7_000
#: 12-01: a brave-mcp a sima hívást 25 mp-nél levágja (terhelés alatt a Google Flights ennél tovább tölt — a #30-as
#: ügynök BUD-lapja és a Booking így bukott); az `auto_fallback` útja 160 mp-et kap, és az első szintje ugyanaz a
#: render a megadott várakozással — csak használhatatlan lapnál lép tovább (stealth, TLS-utánzás, FlareSolverr …).
RENDER_TIMEOUT_S = 170.0
#: Egy forrásból legfeljebb ennyi tétel megy vissza (a legolcsóbbak).
MAX_TETEL = 8
#: A közeli indulási repülőterek Budapestről nézve (az ügynök bármelyiket kérheti; ez csak a javaslat).
KOZELI_REPTEREK = ("BUD", "VIE", "BTS", "DEB")

PENZNEM = {"Ft": "HUF", "HUF": "HUF", "Kč": "CZK", "CZK": "CZK", "€": "EUR", "EUR": "EUR", "zł": "PLN",
           "PLN": "PLN", "$": "USD", "USD": "USD"}
_SZAM = r"\d{1,3}(?:[   .]\d{3})+|\d+"


def _int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s or "0") or 0)


def _most() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _datum(s: str) -> str:
    """ÉÉÉÉ-HH-NN ellenőrizve; hibásnál ValueError."""
    return date.fromisoformat(str(s).strip()[:10]).isoformat()


# ══ RENDER ════════════════════════════════════════════════════════════════

#: Egyszerre ennyi böngésző-render: a brave-mcp egy hívásra 25 mp-et ad, és öt párhuzamos Google Flights-lap
#: (földrajzi arbitrázs, 12-01) mind időtúllépésbe futott. Sorban állás + egy újrapróba.
PARHUZAM_RENDER = 3          # 12-01 este: a brave-mcp 4 lapot visz (BRAVE_MAX_CONCURRENCY=4), egy hely marad másnak
_SOR: dict = {}


def _sor() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if _SOR.get("loop") is not loop:
        _SOR.update(loop=loop, sem=asyncio.Semaphore(PARHUZAM_RENDER))
    return _SOR["sem"]


#: A Google Flights néha a saját hibaoldalát adja („Hoppá! Hiba történt”, 12-01, Bari-próba): az nem „nincs járat”,
#: hanem újrapróbálandó render.
#: 12-07 (Faber #31): a Google a renderelő (Railway) IP-jét „szokatlan forgalom” miatt blokkolta — a Flights minden
#: keresésre a hibaoldalát adta, stealth-módban a /sorry/ CAPTCHA-lapot („unusual traffic from your computer network”).
#: Ez a külvilág, nem a mi hibánk; a kopogtatás a blokkot csak nyújtja. Két hibaoldal után GF_SZUNET_S-ig nem kérdezzük
#: (a többi forrás — Ryanair saját árkeresője — megy tovább), és a link a Kommandant saját böngészőjében működik.
GF_HIBALAP = re.compile(r"Hoppá! Hiba történt|Oops, something went wrong|unusual traffic from your computer network"
                        r"|szokatlan forgalm|google\.com/sorry/")
GF_SZUNET_S = 15 * 60
_GF_SZUNET: dict = {"ig": 0.0}
GF_BLOKK = ("a Google Flights a hibaoldalát adta — jellemzően a szerverünk IP-jének blokkja („szokatlan forgalom”); "
            "a link a saját böngésződben működik")


def gf_szunetel() -> int:
    """Hány másodpercig nem kérdezzük még a Google Flightsot (0: kérdezhető)."""
    import time
    return max(0, int(_GF_SZUNET["ig"] - time.time()))


async def _render(url: str, varakozas_ms: int = VARAKOZAS_MS, hibalap: re.Pattern | None = None) -> tuple[str, str]:
    """(szöveg, markdown) a Brave-renderből, NYERSEN — a `_brave_mcp_scrape` cikktörzs-vágása itt az árakat dobná el.
    `hibalap`: ha a lap szövege erre illeszkedik (a forrás hibaoldala), az is bukott próbának számít."""
    import server
    if not server.BRAVE_MCP_ENABLED:
        raise RuntimeError("a böngésző (brave-mcp) nincs bekötve")
    gf = hibalap is GF_HIBALAP
    if gf and gf_szunetel():
        raise RuntimeError(f"{GF_BLOKK} — még ~{max(1, gf_szunetel() // 60)} percig nem kérdezem újra")
    r, ok, ok_szoveg = None, False, "a böngésző nem adott választ"
    for proba in range(2):
        async with _sor():
            r = await server._brave_mcp_call("brave_scrape", {"url": url, "waitTime": varakozas_ms,
                                                              "auto_fallback": True}, timeout=RENDER_TIMEOUT_S)
        if isinstance(r, dict):
            if hibalap is not None and hibalap.search(str(r.get("text") or "")):
                ok_szoveg = "a forrás a hibaoldalát adta"
            else:
                ok = True
                break
        await asyncio.sleep(2 + 3 * proba)
    if not ok:
        if gf and ok_szoveg != "a böngésző nem adott választ":
            import time
            _GF_SZUNET["ig"] = time.time() + GF_SZUNET_S
            logger.warning("utazas: a Google Flights kétszer a hibaoldalát adta — %d percig szünetel", GF_SZUNET_S // 60)
            raise RuntimeError(f"{GF_BLOKK} (kétszer próbálva; {GF_SZUNET_S // 60} percig nem kérdezem újra)")
        raise RuntimeError(f"{ok_szoveg} (kétszer próbálva)")
    return str(r.get("text") or ""), str(r.get("markdown") or "")


# ══ GOOGLE FLIGHTS KÉT KIJÁRATON: ECHOLOT ENGINE (http) → BRAVE-BÖNGÉSZŐ ═══
# 12-07, a Kommandant: „az echo crawl és az echo engine-nek volt ip rotációs eljárása … dobjuk össze”. Mérve: a Google
# Flights a találatokat a SZERVEREN is kirendereli, ha a kérés hozza az EU-hozzájárulás sütijét (SOCS=CAI) — így az
# Echolot Engine sima http-útja (a Hostman-IP, nem a Railway-é) 2–4 mp alatt adja a járatokat (BUD–BRI 2,0 mp, 5 járat;
# VIE–HRG 3,9 mp), böngésző és 2 MB-os HTML-vágás nélkül. Ahol a Google csak „Találatok betöltése”-t ad (BUD–HRG oda-
# vissza), ott a brave-böngésző jön (a Railway-IP-ről, a hibaoldal-felismeréssel és a szünettel). Két kijárat, két IP.
#: a Google EU-hozzájárulás lapja nélkül (a Hostman-kijáraton enélkül a consent.google.com jön)
GF_ENGINE_FEJLEC = {"Cookie": "SOCS=CAI"}
GF_ENGINE_TIMEOUT_S = 25.0
_MD_KEP = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def gf_md_szoveg(md: str) -> str:
    """Az Engine markdownja → a böngészős szöveg alakja, amit a JARAT ért: képek és linkcélok ki, egy listatétel sorai
    összefűzve („18:25” „BUD” „19:55” „BRI” „18 091 Ft” → „18:25BUD19:55BRI18 091 Ft…”), a tételek külön sorban."""
    md = re.sub(r"^[ \t]*!\[[^\]]*\]\([^)]*\)[ \t]*\n", "", md or "", flags=re.M)    # a csak-kép sor egészen ki
    md = _MD_LINK.sub(r"\1", _MD_KEP.sub("", md)).replace("**", "")
    ki = []
    for blokk in re.split(r"\n\s*\n", md):                     # üres sor: új blokk (bekezdés vagy lista)
        if blokk.lstrip().startswith("- "):
            for t in re.split(r"\n(?=- )", blokk.strip()):
                ki.append("".join(sor.strip() for sor in t.splitlines()))
        else:
            ki.append(" ".join(sor.strip() for sor in blokk.splitlines() if sor.strip()))
    return "\n".join(x for x in ki if x)


#: az utolsó Engine-próbák kimenete URL-enként (a válaszba és a naplóba: miért jött mégis a böngésző)
_GF_ENGINE_OK: dict = {}


#: 12-07 este (éles `osszevet`, Olaszország + Görögország): az Engine-kulcs egyszerre 2 kérést enged („this key
#: already has 2 requests in flight”) — a párhuzamos ablakok (2 város × 4 ablak) a böngészőre estek, 15–45 mp-cel
#: ablakonként a ~2 helyett, és a Google-blokk kockázatával. Most a 2 helyért sorban állnak, és a „foglalt” válaszra
#: (a kulcsot más is használhatja) rövid várakozás után újra próbál, mielőtt a böngésző jön.
GF_ENGINE_PARHUZAM = 2
GF_ENGINE_FOGLALT = re.compile(r"requests? in flight|too many (concurrent|requests)|rate.?limit", re.I)
GF_ENGINE_UJRA_S = (1.5, 3.0)
_GF_ENGINE_SOR: dict = {}


def _gf_engine_sor() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if _GF_ENGINE_SOR.get("loop") is not loop:
        _GF_ENGINE_SOR.update(loop=loop, sem=asyncio.Semaphore(GF_ENGINE_PARHUZAM))
    return _GF_ENGINE_SOR["sem"]


async def _gf_engine(url: str) -> str:
    """A Google Flights lap az Echolot Engine sima http-útján (SOCS-sütivel), a JARAT-nak való szövegként; "" ha az
    Engine nincs bekötve, hibázott, vagy a lap nem adott járatot (az ok: `_GF_ENGINE_OK[url]`). Sosem dob."""
    ok = ""
    try:
        import engine_client as E
        if not E.enabled():
            ok = "nincs bekötve"
            return ""
        async with _gf_engine_sor():
            for varj in (0.0, *GF_ENGINE_UJRA_S):
                if varj:
                    await asyncio.sleep(varj)
                d = await asyncio.wait_for(E.hivas("scrape", {"url": url, "formats": ["markdown"],
                                                              "onlyMainContent": False, "proxy": "basic",
                                                              "headers": dict(GF_ENGINE_FEJLEC)},
                                                   max_chars=300_000), GF_ENGINE_TIMEOUT_S)
                if not (isinstance(d, dict) and GF_ENGINE_FOGLALT.search(str(d.get("error") or ""))):
                    break
        if not isinstance(d, dict) or d.get("error"):
            ok = f"hiba: {(d or {}).get('error') if isinstance(d, dict) else '?'}"
            return ""
        md = ((d.get("data") or {}).get("markdown")) or ""
        szoveg = gf_md_szoveg(md)
        if not jaratok_elemez(szoveg)["jaratok"]:
            meta = (d.get("data") or {}).get("metadata") or {}
            ok = (f"nincs járat a lapon ({len(md)} jel, {meta.get('servedBy') or '?'}, "
                  f"{'hibaoldal' if GF_HIBALAP.search(md) else 'cache ' + str(meta.get('cacheState') or '?')})")
        return szoveg
    except Exception as e:  # noqa: BLE001
        ok = f"kivétel: {type(e).__name__}"
        return ""
    finally:
        _GF_ENGINE_OK[url] = ok
        if ok and ok != "nincs bekötve":
            logger.warning("utazas: Engine-GF %s — a böngésző jön (%s)", ok, url[-80:])


async def _gf_lap(url: str, varakozas_ms: int = VARAKOZAS_MS) -> tuple[str, str]:
    """A Google Flights lap szövege két kijáraton: előbb az Engine (http, Hostman), ha az nem adott járatot, a brave-
    böngésző (Railway; a hibaoldalnál dob, lásd _render — a hibában az Engine-út oka is). → (szöveg, kijárat)."""
    szoveg = await _gf_engine(url)
    if szoveg and jaratok_elemez(szoveg)["jaratok"]:
        return szoveg, "engine"
    try:
        return (await _render(url, varakozas_ms, hibalap=GF_HIBALAP))[0], "bongeszo"
    except RuntimeError as e:
        ok = _GF_ENGINE_OK.get(url)
        raise RuntimeError(f"{e}" + (f" [Engine-út: {ok}]" if ok and ok != "nincs bekötve" else "")) from None


GF_ENGINE_MEGJEGYZES = ("a Google Flights gyors (böngésző nélküli) útján a kézipoggyász-jelzés nem látszik — "
                        "fapadosnál (Ryanair, Wizz Air) a fedélzeti bőrönd jellemzően külön díj")


# ══ ÁRFOLYAM ══════════════════════════════════════════════════════════════

async def arfolyamok(penznemek=("EUR", "CZK", "PLN", "USD")) -> dict:
    """{"EUR": 368.44, …, "_datum": "2026-12-01", "_forras": "MNB"} — az MNB hivatalos árfolyama (StatData)."""
    ki: dict = {"HUF": 1.0}
    try:
        import _statdata_client as sd
        d = await asyncio.wait_for(sd.mnb_rates(mode="current", currencies=",".join(penznemek)), 20)
        if isinstance(d, str):
            d = json.loads(d)
        for x in (d or {}).get("rates") or []:
            try:
                ki[str(x.get("currency")).upper()] = float(x.get("rate"))
            except (TypeError, ValueError):
                continue
        ki["_datum"], ki["_forras"] = str((d or {}).get("date") or ""), "MNB"
    except Exception as e:  # noqa: BLE001 — árfolyam nélkül az eredeti pénznem marad, kimondva
        logger.info("utazas: MNB-árfolyam nem elérhető (%s)", type(e).__name__)
    return ki


def forintban(osszeg: int | float, penznem: str, arf: dict) -> int | None:
    r = arf.get(penznem)
    return int(round(float(osszeg) * r)) if isinstance(r, (int, float)) else None


# ══ REPÜLŐ: GOOGLE FLIGHTS ════════════════════════════════════════════════

def gflights_url(honnan: str, hova: str, oda: str, vissza: str = "") -> str:
    q = f"Flights to {hova} from {honnan} on {oda}" + (f" through {vissza}" if vissza else " one way")
    return f"https://www.google.com/travel/flights?q={quote(q)}&curr=HUF&hl=hu"


JARAT = re.compile(
    r"(?P<ind>\d{1,2}:\d{2})(?P<honnan>[A-Z]{3})(?P<erk>\d{1,2}:\d{2}(?:\+\d)?)(?P<hova>[A-Z]{3})"
    r"(?P<megj>[^\d]{0,320}?)"
    rf"(?P<ar>{_SZAM})\s?Ft(?:oda-vissza út|egyirányú út|egy irányban)?"
    r"(?:Átszállás nélkül)?"
    r"(?:\d átszállás eze(?:ke)?n a repülőt[ée]re(?:ke)?n: (?P<via>[A-Z]{3}(?:, [A-Z]{3})*))?"
    r"(?P<atsz>Közvetlen járat|Közvetlen|\d átszállás)"
    r"(?P<ido>\d+ ó(?:ra)?(?: \d+ p(?:erc)?)?|\d+ p(?:erc)?)"            # 12-07: a sima http-lapon „1 ó 30 p”
    r"(?P<legi>.*?)(?=Üzemeltető:|\d+ kg CO2e|Annyival|\n|$)")             # 12-07: „Annyival csökkenti a CO2e…”
LEGOLCSOBB = re.compile(rf"Legolcsóbb\s*akár\s*(?P<ar>{_SZAM})\s?Ft")


def _menetido(s: str) -> str:
    """„1 ó 30 p” (a sima http-lap rövid alakja) → „1 óra 30 perc”, mint a böngészős lapon."""
    return re.sub(r"(\d+) p(?!erc)", r"\1 perc", re.sub(r"(\d+) ó(?!ra)", r"\1 óra", s or ""))


def jaratok_elemez(szoveg: str) -> dict:
    """A Google Flights lap szövegéből a járatok (ár szerint), a „legolcsóbb akár” és a poggyász-megjegyzés."""
    lista, latott = [], set()
    for m in JARAT.finditer(szoveg or ""):
        kulcs = (m["ind"], m["honnan"], m["erk"], m["hova"], m["ar"])
        if kulcs in latott:
            continue
        latott.add(kulcs)
        atsz = 0 if m["atsz"].startswith("Közvetlen") else int(m["atsz"][0])
        lista.append({"ar_fo_huf": _int(m["ar"]), "indul": m["ind"], "erkezik": m["erk"], "honnan": m["honnan"],
                      "hova": m["hova"], "atszallas": atsz, "via": (m["via"] or "").split(", ") if m["via"] else [],
                      "menetido": _menetido(m["ido"]), "legitarsasag": m["legi"].strip(" ,"),
                      "kezipoggyasz_nincs_benne": "poggyásztartó" in (m["megj"] or "")})
    lista.sort(key=lambda j: j["ar_fo_huf"])
    lo = LEGOLCSOBB.search(szoveg or "")
    return {"jaratok": lista, "legolcsobb_akar_huf": _int(lo["ar"]) if lo else None,
            "oda_vissza": "oda-vissza út" in (szoveg or "")}


#: A Ryanair saját, nyilvános árkeresője (kulcs nélkül): napi legolcsóbb egyirányú ár egy hónapra. A Ryanair az árait
#: nem mindig adja át a Google-nek (a Kommandant, 12-01: „Nem csak Wizz van ugye, hanem Ryan, meg az összes többi”).
RYANAIR_NAPI = "https://www.ryanair.com/api/farfnd/v4/oneWayFares/{honnan}/{hova}/cheapestPerDay"


async def _ryanair_honap(honnan: str, hova: str, honap: str) -> dict:
    """A Ryanair napi legolcsóbb egyirányú ára egy HÓNAPRA (`honap` = ÉÉÉÉ-HH): {nap: {ar_fo_huf, indul}}; üres, ha
    ezen az útvonalon nem repül, vagy a lekérés nem sikerült."""
    import httpx
    url = RYANAIR_NAPI.format(honnan=honnan, hova=hova)
    ki: dict = {}
    try:
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}) as c:
            r = await c.get(url, params={"outboundMonthOfDate": honap[:7] + "-01", "currency": "HUF"})
        if r.status_code != 200:
            return ki
        for f in ((r.json() or {}).get("outbound") or {}).get("fares") or []:
            if f.get("day") and not f.get("unavailable") and not f.get("soldOut") and f.get("price"):
                ki[str(f["day"])] = {"ar_fo_huf": int(round(float(f["price"]["value"]))),
                                     "indul": str(f.get("departureDate") or "")[11:16]}
    except Exception as e:  # noqa: BLE001
        logger.info("utazas: Ryanair %s-%s %s: %s", honnan, hova, honap, type(e).__name__)
    return ki


async def _ryanair_nap(honnan: str, hova: str, nap: str) -> dict | None:
    """A Ryanair legolcsóbb egyirányú ára egy napra: {ar_fo_huf, indul} vagy None (nincs útvonal / aznap nincs)."""
    return (await _ryanair_honap(honnan, hova, nap[:7])).get(nap)


def ryanair_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott: int = 1) -> str:
    """A Ryanair járatválasztó oldala a PONTOS dátummal és létszámmal. 12-01, a Kommandant képernyőképe: a dátum
    nélküli árkereső-link a Ryanairen „2–7 éjszaka január”-t mutatott — az
    ügynökök ezt a linket adták tovább."""
    from urllib.parse import urlencode
    f, v = max(1, int(felnott or 1)), (vissza or "")
    return "https://www.ryanair.com/hu/hu/trip/flights/select?" + urlencode({
        "adults": f, "teens": 0, "children": 0, "infants": 0, "dateOut": oda, "dateIn": v,
        "isConnectedFlight": "false", "discount": 0, "promoCode": "", "isReturn": "true" if v else "false",
        "originIata": honnan, "destinationIata": hova, "tpAdults": f, "tpTeens": 0, "tpChildren": 0, "tpInfants": 0,
        "tpStartDate": oda, "tpEndDate": v, "tpDiscount": 0, "tpPromoCode": "", "tpOriginIata": honnan,
        "tpDestinationIata": hova})


async def ryanair(honnan: str, hova: str, oda: str, vissza: str = "") -> dict | None:
    """A Ryanair közvetlen ára (oda, és ha van, vissza) — None, ha ezen az útvonalon aznap nem repül."""
    ki = await _ryanair_nap(honnan, hova, oda)
    if not ki:
        return None
    out = {"legitarsasag": "Ryanair (saját árkereső)", "oda": {**ki, "nap": oda},
           "forras": ryanair_url(honnan, hova, oda, vissza)}
    if vissza:
        vi = await _ryanair_nap(hova, honnan, vissza)
        if not vi:
            out["vissza"] = None
            out["megjegyzes"] = "visszafelé aznap nincs Ryanair-járat"
            return out
        out["vissza"] = {**vi, "nap": vissza}
    out["ar_fo_huf"] = out["oda"]["ar_fo_huf"] + ((out.get("vissza") or {}).get("ar_fo_huf") or 0)
    return out


async def repulo(honnan, hova: str, oda: str, vissza: str = "", felnott: int = 1) -> dict:
    """Járatok a Google Flightsról és a Ryanair saját árkeresőjéből, indulási repülőterenként párhuzamosan; az ár 1
    felnőttre és a létszámra."""
    reptek = [h.strip().upper() for h in (honnan if isinstance(honnan, (list, tuple)) else str(honnan).split(","))
              if h.strip()][:MAX_REPTER] or ["BUD"]
    hova, oda = str(hova).strip().upper(), _datum(oda)
    vissza = _datum(vissza) if vissza else ""
    felnott = max(1, int(felnott or 1))

    async def egy(h):
        url = gflights_url(h, hova, oda, vissza)
        lap, ryan = await asyncio.gather(_gf_lap(url), ryanair(h, hova, oda, vissza), return_exceptions=True)
        jaratok, hiba, legolcsobb, kijarat = [], "", None, ""
        if isinstance(lap, BaseException):
            hiba = f"{type(lap).__name__}: {str(lap)[:320]}"                # 12-07: az Engine-út oka is beleférjen
        else:
            kijarat = lap[1]
            e = jaratok_elemez(lap[0])
            if not e["jaratok"]:            # félig betöltött lap → még egy próba, hosszabb várakozással
                try:
                    e = jaratok_elemez((await _render(url, GF_UJRA_VARAKOZAS_MS, hibalap=GF_HIBALAP))[0])
                except Exception as ex:  # noqa: BLE001
                    hiba = f"{type(ex).__name__}: {str(ex)[:150]}"
            jaratok, legolcsobb = e["jaratok"], e["legolcsobb_akar_huf"]
        # 12-01: a Ryanair saját ára is a járatok közé (a Google nem mindig mutatja) — csak ha oda ÉS (ha kell) vissza van
        if isinstance(ryan, dict) and ryan.get("ar_fo_huf") and (not vissza or ryan.get("vissza")):
            jaratok.append({"ar_fo_huf": ryan["ar_fo_huf"], "indul": ryan["oda"].get("indul") or "", "erkezik": "",
                            "honnan": h, "hova": hova, "atszallas": 0, "via": [], "menetido": "",
                            "legitarsasag": "Ryanair (saját árkereső)", "kezipoggyasz_nincs_benne": True,
                            "forras": ryanair_url(h, hova, oda, vissza, felnott)})
        jaratok.sort(key=lambda j: j["ar_fo_huf"])
        for j in jaratok:
            j["ar_osszes_huf"] = j["ar_fo_huf"] * felnott
        ki = {"honnan": h, "forras": url, "jaratok": jaratok[:MAX_TETEL], "talalat": len(jaratok),
              "legolcsobb_akar_huf": legolcsobb}
        if kijarat == "engine":
            ki["google_flights_ut"] = "Echolot Engine (http, Hostman-kijárat)"
            ki["poggyasz"] = GF_ENGINE_MEGJEGYZES
        if not jaratok:
            ki["hiba"] = hiba or "a lapon nem volt értelmezhető járat (nincs járat, vagy a lap nem töltött be)"
        elif hiba:
            ki["megjegyzes"] = f"a Google Flights nem töltött be ({hiba}); csak a Ryanair ára"
        return ki

    reszek = await asyncio.gather(*(egy(h) for h in reptek))
    mind = sorted((j for r in reszek for j in r.get("jaratok") or []), key=lambda j: j["ar_fo_huf"])
    ki = {"muvelet": "repulo", "hova": hova, "oda": oda, "vissza": vissza, "felnott": felnott,
          "lekerdezve": _most(), "forras_neve": "Google Flights (minden légitársaság és jegyiroda)",
          "megjegyzes": "Az ár 1 felnőttre, adóval, a feladott poggyász nélkül; ahol `kezipoggyasz_nincs_benne`, a "
                        "fedélzeti bőrönd is külön díj. A pontos ár a foglalásnál változhat.",
          "legolcsobb": mind[0] if mind else None, "repterenkent": reszek}
    blokk = [r for r in reszek if "Google Flights a hibaoldalát" in str(r.get("hiba") or r.get("megjegyzes") or "")]
    if blokk:
        # 12-07: a blokk nem „nincs járat” — kimondva, CSAK a blokkolt reptereknél, a Kommandant saját böngészőjében
        # működő linkekkel; ha más reptérnél a Google-adat megjött (Engine-út), „részben”
        ki["google_flights"] = {"allapot": "részben blokkolva" if len(blokk) < len(reszek) else "blokkolva",
                                "miert": GF_BLOKK, "blokkolt_repterek": [r["honnan"] for r in blokk],
                                "nyisd_meg_magad": [r["forras"] for r in blokk],
                                "addig": "a Ryanair saját árkeresője fut; rugalmas dátumhoz muvelet=rugalmas"}
    return ki


# ══ RUGALMAS DÁTUM: A LEGOLCSÓBB ODA-VISSZA EGY IDŐSZAKBAN ══════════════

#: 12-01 este, Bari-próba: a #30-as ügynök „valamikor márciusban vagy áprilisban, 4–7 napra” kérésre EGY dátumot nézett
#: meg (márc. 16–20., 24 668 Ft/fő), a Ryanair-naptárban pedig márc. 5–9. 17 755 Ft/fő volt. Rugalmas dátumhoz előbb a
#: teljes naptár kell, és csak a legjobb 1–2 dátum megy a (lassú) Google Flights-renderre.
HET_NAPJAI = ("H", "K", "Sze", "Cs", "P", "Szo", "V")
MAX_RUGALMAS_NAP = 92


def _honapok(tol: str, ig: str) -> list[str]:
    import datetime as dt
    a, b = dt.date.fromisoformat(tol).replace(day=1), dt.date.fromisoformat(ig)
    ki = []
    while a <= b:
        ki.append(a.isoformat()[:7])
        a = (a.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return ki


#: 12-01 este, a Kommandant: „A repjegyeket is megtalálja, jól?” — a rugalmas keresés csak a Ryanair naptárát látta
#: (BUD–HRG: üres, ott csak a Wizz repül). Most a Ryanair legjobb ablakai a Google Flightson is (minden légitársaság),
#: és ahol a Ryanair nem repül, a Google Flights mintavétellel az időszakból.
GF_ABLAK = 4
#: városkód → a Ryanair repülőtere (a Google Flights a városkódot érti, a Ryanair-naptár csak a repülőteret)
RYANAIR_VAROS = {"PAR": "BVA", "LON": "STN", "MIL": "BGY", "ROM": "CIA", "BRU": "CRL", "STO": "NYO", "OSL": "TRF",
                 "BER": "BER", "FRA": "HHN", "BCN": "BCN", "VCE": "TSF"}
GF_UJRA_VARAKOZAS_MS = 12_000
GF_HIDEG_VARAKOZAS_S = 30


def _mintaablakok(reptek: list[str], tol: str, ig: str, min_ej: int, max_ej: int, db: int) -> list[tuple]:
    """Az időszakból egyenletesen `db` indulási nap (az első repülőtérről), az éjszaka a tartomány közepe."""
    import datetime as dt
    a, b = dt.date.fromisoformat(tol), dt.date.fromisoformat(ig)
    napok = max(0, (b - a).days)
    ej = (min_ej + max_ej) // 2
    lepes = napok / max(1, db - 1) if db > 1 else 0
    ki = []
    for i in range(db):
        d = a + dt.timedelta(days=round(i * lepes))
        t = (reptek[0], d.isoformat(), (d + dt.timedelta(days=ej)).isoformat())
        if t not in ki:
            ki.append(t)
    return ki


def _het_napjai_ablakok(gf: list[dict], tol: str, ig: str, min_ej: int, max_ej: int, volt: list[tuple],
                        db: int) -> list[tuple]:
    """A mintában közvetlen járatot adó indulási napok hét-napjain a többi indulás az időszakban (legfeljebb `db`,
    egyenletesen), ugyanazzal az éjszakaszámmal."""
    import datetime as dt
    kozv = [g for g in gf if g.get("legolcsobb_kozvetlen")]
    if not kozv:
        return []
    honnan = kozv[0]["honnan"]
    hetnap = {dt.date.fromisoformat(g["oda"]).weekday() for g in kozv}
    ej = (min_ej + max_ej) // 2
    voltnap = {o for _, o, _ in volt}
    a, b = dt.date.fromisoformat(tol), dt.date.fromisoformat(ig)
    jelolt = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
    jelolt = [d for d in jelolt if d.weekday() in hetnap and d.isoformat() not in voltnap]
    if len(jelolt) > db:
        lepes = (len(jelolt) - 1) / max(1, db - 1)
        jelolt = [jelolt[round(i * lepes)] for i in range(db)]
    return [(honnan, d.isoformat(), (d + dt.timedelta(days=ej)).isoformat()) for d in jelolt]


async def _gf_ablak(honnan: str, hova: str, oda: str, vissza: str, felnott: int) -> dict:
    """Egy oda-vissza ablak a Google Flightson, minden légitársasággal: a legolcsóbb és a legolcsóbb közvetlen."""
    url = gflights_url(honnan, hova, oda, vissza)
    ki = {"honnan": honnan, "oda": oda, "vissza": vissza, "forras": url}
    jar: list = []
    # 12-01 élő mérés: ugyanaz az ablak (BUD–HRG ápr. 1–8.) egyszer 93 080 Ft-os Wizz-járatot, egyszer üres lapot adott
    # — a félig betöltött lap nem „nincs járat”: egy újrapróba hosszabb várakozással
    for proba, varakozas in enumerate((VARAKOZAS_MS, GF_UJRA_VARAKOZAS_MS)):
        try:
            # 12-07: az első próba két kijáraton (Engine → böngésző), az újrapróba a böngészőn, hosszabb várakozással
            szoveg = (await _gf_lap(url, varakozas))[0] if proba == 0 else \
                (await _render(url, varakozas, hibalap=GF_HIBALAP))[0]
        except Exception as e:  # noqa: BLE001
            if proba:
                return {**ki, "hiba": f"{type(e).__name__}: {str(e)[:120]}"}
            continue
        jar = sorted(jaratok_elemez(szoveg)["jaratok"], key=lambda j: j["ar_fo_huf"])
        if jar:
            break
    if not jar:
        return {**ki, "hiba": "a Google Flights erre a napra két próbára sem adott járatot"}
    kozv = next((j for j in jar if j.get("atszallas") == 0), None)
    for j in (jar[0], kozv):
        if j:
            j["ar_osszes_huf"] = j["ar_fo_huf"] * felnott
    return {**ki, "legolcsobb": jar[0], "legolcsobb_kozvetlen": kozv,
            "legitarsasagok": sorted({j["legitarsasag"] for j in jar})[:8]}


async def rugalmas(honnan, hova: str, tol: str, ig: str, min_ej: int = 3, max_ej: int = 7, felnott: int = 1,
                   minden_legitarsasag: bool = True) -> dict:
    """A legolcsóbb oda-vissza egy időszakban: az indulás `tol`..`ig` közé esik, az út `min_ej`..`max_ej` éjszaka.
    A Ryanair teljes havi naptárából (mindkét irány, indulási repülőterenként); `minden_legitarsasag`: a legjobb
    ablakok a Google Flightson is, és ha a Ryanair nem repül, Google Flights-mintavétel az időszakból."""
    import datetime as dt
    reptek = [h.strip().upper() for h in (honnan if isinstance(honnan, (list, tuple)) else str(honnan).split(","))
              if h.strip()][:MAX_REPTER] or ["BUD"]
    hova, tol, ig = str(hova).strip().upper(), _datum(tol), _datum(ig)
    ryan_cel = RYANAIR_VAROS.get(hova, hova)      # városkód (PAR) → a Ryanair repülőtere (BVA)
    min_ej, max_ej, felnott = max(1, int(min_ej)), max(1, int(max_ej)), max(1, int(felnott or 1))
    if max_ej < min_ej:
        min_ej, max_ej = max_ej, min_ej
    d_tol, d_ig = dt.date.fromisoformat(tol), dt.date.fromisoformat(ig)
    if d_ig < d_tol or (d_ig - d_tol).days > MAX_RUGALMAS_NAP:
        raise ValueError(f"az időszak (tol–ig) 0–{MAX_RUGALMAS_NAP} nap lehet")
    honap_oda = _honapok(tol, ig)
    honap_vissza = _honapok(tol, (d_ig + dt.timedelta(days=max_ej)).isoformat())

    async def egy(h):
        odak = await asyncio.gather(*(_ryanair_honap(h, ryan_cel, m) for m in honap_oda))
        visszak = await asyncio.gather(*(_ryanair_honap(ryan_cel, h, m) for m in honap_vissza))
        oda = {k: v for d in odak for k, v in d.items() if tol <= k <= ig}
        vissza = {k: v for d in visszak for k, v in d.items()}
        utak = []
        for nap, o in oda.items():
            d0 = dt.date.fromisoformat(nap)
            for ej in range(min_ej, max_ej + 1):
                vnap = (d0 + dt.timedelta(days=ej)).isoformat()
                v = vissza.get(vnap)
                if v:
                    ar = o["ar_fo_huf"] + v["ar_fo_huf"]
                    utak.append({"honnan": h, "oda": nap, "oda_nap": HET_NAPJAI[d0.weekday()], "oda_indul": o["indul"],
                                 "vissza": vnap, "vissza_nap": HET_NAPJAI[(d0 + dt.timedelta(days=ej)).weekday()],
                                 "vissza_indul": v["indul"], "ejszaka": ej, "ar_fo_huf": ar,
                                 "ar_osszes_huf": ar * felnott,
                                 "foglalas": ryanair_url(h, ryan_cel, nap, vnap, felnott)})
        return h, oda, utak

    reszek = await asyncio.gather(*(egy(h) for h in reptek))
    mind = sorted((u for _, _, ut in reszek for u in ut), key=lambda u: (u["ar_fo_huf"], u["oda"]))
    ejenkent = {}
    for u in mind:
        ejenkent.setdefault(str(u["ejszaka"]), u)
    repterenkent = []
    for h, oda, ut in reszek:
        sor = {"honnan": h, "jaratnap_oda": len(oda),
               "legolcsobb": min(ut, key=lambda u: u["ar_fo_huf"]) if ut else None,
               "legolcsobb_odanapok": [{"nap": k, "ar_fo_huf": v["ar_fo_huf"]}
                                       for k, v in sorted(oda.items(), key=lambda kv: kv[1]["ar_fo_huf"])[:5]]}
        if not oda:
            sor["hiba"] = "a Ryanair ezen az útvonalon ebben az időszakban nem repül (vagy a naptár nem jött le)"
        repterenkent.append(sor)
    ki = {"muvelet": "rugalmas", "hova": hova, "tol": tol, "ig": ig, "min_ej": min_ej, "max_ej": max_ej,
          "felnott": felnott, "lekerdezve": _most(), "forras_neve": "Ryanair saját árnaptára (mindkét irány)",
          "legjobb": mind[:MAX_TETEL + 2], "ejszakankent_legjobb": ejenkent, "repterenkent": repterenkent,
          "megjegyzes": "A `legjobb` lista a Ryanair teljes naptára; a `minden_legitarsasag` a Google Flights "
                        "(Wizz és a többiek is) a legjobb ablakokra, vagy — ahol a Ryanair nem repül — mintavétellel "
                        "az időszakból (ez nem teljes naptár: mondd ki). Minden útnak DÁTUMOS foglalási linkje van — "
                        "ezt add tovább. Az ár 1 felnőttre (az `ar_osszes_huf` a létszámra), csak kis személyes "
                        "táskával; a kabinbőrönd felár."}
    if minden_legitarsasag:
        if mind:
            ablakok = list(dict.fromkeys((u["honnan"], u["oda"], u["vissza"]) for u in mind))[:GF_ABLAK]
            mod = "a Ryanair legjobb ablakai, minden légitársasággal"
        else:
            ablakok = _mintaablakok(reptek, tol, ig, min_ej, max_ej, GF_ABLAK + 2)
            mod = "mintavétel az időszakból (a Ryanair itt nem repül) — nem teljes naptár"
        gf = list(await asyncio.gather(*(_gf_ablak(h, hova, o, v, felnott) for h, o, v in ablakok)))
        if not mind:
            # 2. kör: a közvetlen járat (pl. a Wizz Hurghadára csütörtökön és kedden) a hét adott napjain repül —
            # azokon a napokon a többi hetet is megnézi (élő mérés, 12-01: ápr. 1. csüt. 93 080 Ft/fő, a köztes minták
            # csak átszállásosat adtak)
            ablakok2 = _het_napjai_ablakok(gf, tol, ig, min_ej, max_ej, ablakok, GF_ABLAK)
            if ablakok2:
                gf += await asyncio.gather(*(_gf_ablak(h, hova, o, v, felnott) for h, o, v in ablakok2))
                mod += f"; a közvetlen járat napjain (+{len(ablakok2)} ablak)"
        if not mind and len(gf) >= 3 and not any(g.get("legolcsobb") for g in gf):
            # 12-01 este: Bali után Dubaj és Zanzibár minden ablaka üres lap volt — a Google a sűrű kérések után
            # átmenetileg nem ad találatot (10 perccel később ugyanaz 10/10 ablakot adott). Szünet, egy újrapróba.
            # 12-07: ha a Google a szerverünket blokkolja (gf_szunetel), a várakozás és az újrapróba csak idő.
            if not gf_szunetel():
                await asyncio.sleep(GF_HIDEG_VARAKOZAS_S)
                gf = list(await asyncio.gather(*(_gf_ablak(g["honnan"], hova, g["oda"], g["vissza"], felnott)
                                                 for g in gf[:3])))
            if not any(g.get("legolcsobb") for g in gf):
                ki["gf_atmeneti_hiba"] = True
                if gf_szunetel():
                    ki["google_flights"] = {"allapot": "blokkolva", "miert": GF_BLOKK,
                                            "nyisd_meg_magad": [g["forras"] for g in gf[:4]]}
        jo = sorted((g for g in gf if g.get("legolcsobb")), key=lambda g: g["legolcsobb"]["ar_fo_huf"])
        ki["minden_legitarsasag"] = {"mod": mod, "ablakok": jo + [g for g in gf if not g.get("legolcsobb")],
                                     "legjobb": jo[0] if jo else None}
        if jo and (not mind or jo[0]["legolcsobb"]["ar_fo_huf"] < mind[0]["ar_fo_huf"]):
            ki["legolcsobb_osszesen"] = {**jo[0], "adatforras": "Google Flights (minden légitársaság)"}
        elif mind:
            ki["legolcsobb_osszesen"] = {**mind[0], "adatforras": "Ryanair-naptár"}
    if not mind and not (ki.get("minden_legitarsasag") or {}).get("legjobb"):
        ki["hiba"] = ("a Google Flights most egyik ablakra sem adott eredményt (szünet és újrapróba után sem) — ez "
                      "átmeneti korlátozás, NEM azt jelenti, hogy nincs járat: néhány perc múlva futtasd újra"
                      if ki.get("gf_atmeneti_hiba") else
                      "erre az időszakra és hosszra sem a Ryanair-naptár, sem a Google Flights nem adott utat")
    elif not mind:
        ki["megjegyzes_ryanair"] = "a Ryanair ezen az útvonalon ebben az időszakban nem repül"
    return ki


# ══ SZÁLLÁS: BOOKING ══════════════════════════════════════════════════════

def booking_url(url: str, checkin: str, checkout: str, felnott: int = 2) -> str:
    """A szállodaoldal címe dátummal, létszámmal, forintban (a meglévő paramétereket lecseréli)."""
    p = urlsplit(url)
    q = urlencode({"checkin": _datum(checkin), "checkout": _datum(checkout), "group_adults": max(1, int(felnott)),
                   "group_children": 0, "no_rooms": 1, "selected_currency": "HUF"})
    return urlunsplit((p.scheme or "https", p.netloc or "www.booking.com", p.path, q, ""))


def booking_kereso_url(nev: str, checkin: str, checkout: str, felnott: int = 2) -> str:
    return "https://www.booking.com/searchresults.hu.html?" + urlencode(
        {"ss": nev, "checkin": _datum(checkin), "checkout": _datum(checkout), "group_adults": max(1, int(felnott)),
         "no_rooms": 1, "selected_currency": "HUF"})


SZOBA = re.compile(r"\[([^\]\n]{2,80})\]\(#RD\d+\)")
ARBLOKK = re.compile(r"Vendégek maximális száma:\s*(?P<fo>\d+)")
OSSZESEN = re.compile(rf"Összesen\s+HUF[\s ]*(?P<ar>{_SZAM})")
JELENLEGI = re.compile(rf"Jelenlegi ár HUF[\s ]*(?P<ar>{_SZAM})")
#: kedvezmény nélküli ajánlat (12-01, The Nicolaus): csak „Ár HUF 229 985” — nincs „Összesen”, nincs „Jelenlegi ár”
AR_ALAP = re.compile(rf"(?<![\wáéíóöőúüű])Ár HUF[\s ]*(?P<ar>{_SZAM})")
ELLATAS = re.compile(r"All-inclusive|All inclusive|Félpanzió|Teljes ellátás|Reggeli(?: az árban| benne)?|"
                     r"Kiváló reggeli|Önellátás", re.I)
REGGELI_ARBAN = re.compile(r"reggelivel az árban|reggeli az árban|reggeli benne van", re.I)
REGGELI_FELAR = re.compile(r"reggeli[^\n]{0,10}HUF[^\n]{0,25}-ért", re.I)
LEMONDAS = re.compile(r"\*\*Ingyenes lemondás\*\*\s*([^\n]{0,40})|\*\*Vissza nem térítendő\*\*")


def szobak_elemez(md: str) -> list[dict]:
    """A Booking szállodaoldal markdownjából az ártételek: szoba, max. fő, végösszeg, ellátás, lemondás."""
    md = md or ""
    szobak = [(m.start(), m.group(1).strip()) for m in SZOBA.finditer(md)]
    blokkok = list(ARBLOKK.finditer(md))
    ki = []
    for i, b in enumerate(blokkok):
        veg = blokkok[i + 1].start() if i + 1 < len(blokkok) else len(md)
        resz = md[b.start():veg]
        ar = OSSZESEN.search(resz) or JELENLEGI.search(resz) or AR_ALAP.search(resz)
        if not ar:
            continue
        szoba = next((n for pos, n in reversed(szobak) if pos < b.start()), "")
        ell = ELLATAS.search(resz)
        lem = LEMONDAS.search(resz)
        ellatas = ell.group(0) if ell else ""
        # 12-01: „Rendkívüli reggeli HUF 5 545-ért” FELÁR, nem árban foglalt reggeli (The Nicolaus)
        if REGGELI_ARBAN.search(resz):
            ellatas = "reggeli az árban"
        elif REGGELI_FELAR.search(resz):
            ellatas = "reggeli felárért"
        ki.append({"szoba": szoba, "max_fo": int(b["fo"]), "osszesen_huf": _int(ar["ar"]),
                   "ellatas": ellatas,
                   "lemondas": ("ingyenes " + lem.group(1).strip()).strip() if lem and lem.group(1) is not None
                   else ("vissza nem térítendő" if lem else "")})
    return ki


NEM_FOGLALHATO = re.compile(r"nem foglalható az oldalunkon|nem elérhető oldalunkon|not available on our site",
                            re.I)


def nem_foglalhato(md: str, url: str) -> bool:
    """A Booking-KERESŐ kártyáján „a megadott időszakban nem foglalható” áll-e (a kártya az első saját linkjétől a
    következő MÁSIK szálloda linkjéig tart). ⚠ 12-01 este mérve: ez a jelzés a névre keresésnél HAMIS lehet (a Hotel
    Moderno és a The Nicolaus kártyáján ott állt, a szállodaoldaluk ugyanarra a napra árat adott) — döntést csak a
    szállodaoldal hoz; ez csak napló-jel."""
    sajat = url.split("?")[0]
    i = md.find(sajat)
    if i < 0:
        return False
    vege = len(md)
    for m in re.finditer(r"https://www\.booking\.com/hotel/[a-z]{2}/[\w\-]+(?:\.[a-z\-]+)?\.html", md[i:]):
        if m.group(0) != sajat:
            vege = i + m.start()
            break
    return bool(NEM_FOGLALHATO.search(md[i:vege]))


async def szallas(checkin: str, checkout: str, felnott: int = 2, url: str = "", nev: str = "",
                  ellatas: str = "") -> dict:
    """Booking-árak egy szállodára: a szállodaoldal címe (`url`) vagy a neve (`nev`, a kereső első találata)."""
    if not url and not nev:
        return {"muvelet": "szallas", "hiba": "kell a szálloda Booking-címe (url) vagy a neve (nev)"}
    kereso = ""
    if not url:
        kereso = booking_kereso_url(nev, checkin, checkout, felnott)
        szoveg, md = await _render(kereso)
        m = re.search(r"https://www\.booking\.com/hotel/[a-z]{2}/[\w\-]+(?:\.[a-z\-]+)?\.html", md)
        if not m:
            return {"muvelet": "szallas", "forras": kereso, "lekerdezve": _most(),
                    "hiba": "a Booking keresője nem adott szállodát erre a névre"}
        url = _legjobb_booking_url(nev, md) or m.group(0)
    cel = booking_url(url, checkin, checkout, felnott)
    _, md = await _render(cel)
    tetelek = szobak_elemez(md)
    if ellatas:
        tetelek = [t for t in tetelek if ellatas.lower().replace("-", " ") in t["ellatas"].lower().replace("-", " ")]
    tetelek = [t for t in tetelek if t["max_fo"] >= int(felnott)] or tetelek
    tetelek.sort(key=lambda t: t["osszesen_huf"])
    ki = {"muvelet": "szallas", "forras": cel, "lekerdezve": _most(), "checkin": _datum(checkin),
          "checkout": _datum(checkout), "felnott": int(felnott), "forras_neve": "Booking.com",
          "arak": tetelek[:MAX_TETEL], "legolcsobb": tetelek[0] if tetelek else None,
          "megjegyzes": "A végösszeg a teljes tartózkodásra, adóval; a Booking-kedvezmény belépés nélkül."}
    if kereso:
        ki["kereso"] = kereso
    if not tetelek:
        nincs = "nem elérhető" in md or "nem foglalható" in md
        ki["hiba"] = ("a Booking szerint a választott dátumokon nem foglalható" if nincs else
                      "a lapon nem volt ár erre a dátumra és létszámra (telt ház, vagy a lap nem töltött be)")
        if nincs:
            ki["elerheto"] = False
    return ki


# ══ SZÁLLÁSKERESÉS BOOKING-ELLENŐRZÉSSEL ══════════════════════════════════

#: 12-01 este, Bari: a Trivago két „legjobb” ajánlata (Apartment Andromeda 134 699 Ft, Barirooms – Crisanzio Suites
#: 117 503 Ft) a Bookingon „a megadott időszakban nem foglalható” volt — az ügynökök a szabály ellenére nem
#: ellenőriztek. Itt az eszköz ellenőriz: a Trivago jól értékelt, legolcsóbb jelöltjei a Booking keresőjén és
#: szállodaoldalán; ami nem foglalható, kiesik, a foglalhatónál a valódi Booking-ár.
MIN_ERTEKELES_DB = 30
MAX_ELLENORIZ = 6            # egy körben ennyit néz meg párhuzamosan
MAX_ELLENORIZ_OSSZES = 12    # összesen legfeljebb ennyit (élő Bari-próba: az 5 legolcsóbb közül egy sem volt foglalható)
CEL_FOGLALHATO = 2           # addig ellenőriz, amíg ennyi foglalható nincs
OLCSO_SAV_ARANY = 0.6        # az olcsó sáv plafonja: a népszerű találatok éjszakai mediánjának ennyiszerese
_ALTALANOS_SZO = {"hotel", "hotels", "apartment", "apartments", "apartman", "suite", "suites", "rooms", "room", "the",
                  "and", "b&b", "bed", "breakfast", "luxury", "house", "home", "casa", "dimora", "stays", "city",
                  "center", "centre", "centro", "old", "town", "with", "near", "residence"}


def _szavak(s: str) -> set[str]:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(s or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) >= 3}


def _tokenek(s: str, min_hossz: int = 3) -> set[str]:
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFKD", str(s or "").lower()) if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) >= min_hossz}


def nev_egyezik(nev: str, booking_url: str, hely: str = "", cim: str = "") -> bool:
    """A Booking-találat ugyanaz a szállás-e: a név MINDEN jellegzetes szava benne van a cím slugjában VAGY a
    találati kártya címében (12-01: a laza egyeztetés a „Don Carlos”-t egy bariloche-i szállással, a „Hi Hotel Bari”-t
    a Mövenpickkel párosította; a Hi Hotel Bari slugja viszont a régi „hilton-garden-inn-bari” — a kártya címe a
    jó név). Ha a névnek nincs jellegzetes szava, a teljes név minden, legalább kétbetűs szava kell."""
    slug = booking_url.split("?")[0].rsplit("/", 1)[-1].split(".")[0]
    van = _tokenek(slug.replace("-", " "), 2) | _tokenek(cim, 2)
    jel = _szavak(nev) - _ALTALANOS_SZO - _szavak(hely)
    if jel:
        return jel <= van
    teljes = _tokenek(nev, 2)
    return bool(teljes) and teljes <= van


_BOOKING_HOTEL = re.compile(r"https://www\.booking\.com/hotel/[a-z]{2}/[\w\-]+(?:\.[a-z\-]+)?\.html")
#: a találati kártya: [![CÍM](kép)](szálloda-cím)
_BOOKING_KARTYA = re.compile(r"\[!\[(?P<cim>[^\]\n]{1,200})\]\([^)\s]*\)\]\((?P<url>https://www\.booking\.com/hotel/"
                             r"[a-z]{2}/[\w\-]+(?:\.[a-z\-]+)?\.html)")


def _legjobb_booking_url(nev: str, md: str, hely: str = "") -> str:
    """A kereső találatai (kártyacím + cím) közül az, amelyik a névvel egyezik, és a legjobban fedi (Jaccard)."""
    cimek: dict[str, str] = {}
    for m in _BOOKING_KARTYA.finditer(md or ""):
        cimek.setdefault(m.group("url"), m.group("cim"))
    for m in _BOOKING_HOTEL.finditer(md or ""):
        cimek.setdefault(m.group(0), "")
    cel = _tokenek(nev, 2) | _tokenek(hely, 2)
    legjobb, pont = "", -1.0
    for u, cim in cimek.items():
        if not nev_egyezik(nev, u, hely, cim):
            continue
        van = _tokenek(cim, 2) or _tokenek(u.rsplit("/", 1)[-1].split(".")[0].replace("-", " "), 2)
        p = len(cel & van) / max(1, len(cel | van))
        if p > pont:
            legjobb, pont = u, p
    return legjobb


async def booking_ellenoriz(nev: str, hely: str, checkin: str, checkout: str, felnott: int = 2) -> dict:
    """Egy szállás a Bookingon: {allapot: foglalhato | nem_foglalhato | nincs_a_bookingon | hiba, …}. A kereső csak a
    szálloda CÍMÉT adja (szigorú név-egyezéssel); hogy foglalható-e, azt a SZÁLLODAOLDAL dönti el, a dátummal (a
    kereső „nem foglalható” kártyája 12-01-én hamisnak bizonyult)."""
    kereso = booking_kereso_url(f"{nev} {hely}".strip(), checkin, checkout, felnott)
    try:
        _, md = await _render(kereso)
    except Exception as e:  # noqa: BLE001
        return {"allapot": "hiba", "hiba": f"{type(e).__name__}: {str(e)[:120]}", "kereso": kereso}
    url = _legjobb_booking_url(nev, md, hely)
    if not url:
        return {"allapot": "nincs_a_bookingon", "kereso": kereso}
    cel = booking_url(url, checkin, checkout, felnott)
    try:
        _, md2 = await _render(cel)
    except Exception as e:  # noqa: BLE001
        return {"allapot": "hiba", "hiba": f"{type(e).__name__}: {str(e)[:120]}", "booking": cel}
    tetelek = sorted((t for t in szobak_elemez(md2) if t["max_fo"] >= int(felnott)), key=lambda t: t["osszesen_huf"])
    if not tetelek:
        nincs = bool(re.search(r"nem foglalható|nem elérhető|[Nn]incs szabad", md2))
        return {"allapot": "nem_foglalhato" if nincs else "hiba", "booking": cel,
                **({} if nincs else {"hiba": "a szállodaoldalon nem volt ár (a lap nem töltött be?)"})}
    t = tetelek[0]
    return {"allapot": "foglalhato", "booking": cel, "booking_ar_huf": t["osszesen_huf"], "szoba": t["szoba"],
            "ellatas": t["ellatas"], "lemondas": t["lemondas"]}


# ══ ÁRSZINTEK (12-07) ═════════════════════════════════════════════════════
# A Kommandant (12-07, a 6 úti célos próba után): „azért túlzásba se kell esni az olcsó szállásoknál — lehet, hogy
# alternatívákat kellene adnia”. A legolcsóbbak közt hostel-jellegű is volt (Casa Verdi „House of Travelers”, Athens
# Hawks — Hostelworldön is). Ezért a jelöltek éjszakai ár szerinti harmadokra oszlanak: TAKARÉKOS (alsó), KÖZÉP,
# KÉNYELMES (felső; a 4–5* vagy a 9,2 fölötti előre) — szintenként a legjobban értékelt SZINT_DB darab, a Bookingon
# ellenőrizve. A hostel-jellegű egyik szintbe sem kerül, csak külön listán, kimondva.
SZINTEK = ("takarekos", "kozep", "kenyelmes")
SZINT_NEV = {"takarekos": "takarékos", "kozep": "közép", "kenyelmes": "kényelmes"}
SZINT_DB = 2
_HOSTEL_RE = re.compile(r"hostel|backpack|dormitor|youth hostel|house of travel", re.I)


def hostel_jellegu(acc: dict) -> bool:
    """Hostel-jellegű-e a Trivago-szállás: a neve, vagy a Hostelworld árulja, vagy a Trivago-link típusa hostel."""
    if _HOSTEL_RE.search(str(acc.get("accommodation_name") or "")):
        return True
    for d in acc.get("deals") or []:
        if "hostelworld" in str(d.get("advertiser") or "").lower() or "/lm/hostel" in str(d.get("deal_url") or ""):
            return True
    return False


#: ÁR/ÉRTÉK (12-07, a Kommandant: „Mit keresünk: legyen jó szállás, lehet apartman vagy hotel, tehát itt ár/érték arány
#: dönt. Aztán jön a második kérdés, honnan keressük: … az olcsóbb helyről érdemes lefoglalni.”) A minőség az értékelés,
#: a kevés értékelésű a 8,0-hoz húzva (bayesi átlag, 50 értékelés súllyal); a pontszám a 7,5 fölötti rész 10 000 Ft
#: éjszakai áranként — így egy 9,5-ös kétszeres áron ugyanannyit ér, mint egy 8,5-ös: a jobb szállást a minőség viszi
#: előre, nem a puszta olcsóság. A „honnan” a piaconkénti ár (arbitrazs_szallas), ugyanarra a szállásra.
AE_PRIOR, AE_SULY, AE_ALJ = 8.0, 50, 7.5
#: a központtól 3 km-en túl km-enként ennyi levonás a minőségből, legfeljebb AE_TAV_MAX (12-07: Thalassa Bari 11,7 km,
#: a két athéni Neo Iraklio-apartman 8,2 km — városlátogatásnál ez nem jó érték)
AE_TAV_KUSZOB, AE_TAV_PONT, AE_TAV_MAX = 3.0, 0.08, 0.8
_TAV_KM = re.compile(r"(\d+(?:[.,]\d+)?)\s*km")


def tavolsag_km(fekves: str | None) -> float | None:
    """„Bari, 11,7 km-re innen: Városközpont” → 11.7; ha nincs benne, None."""
    m = _TAV_KM.search(str(fekves or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def ar_ertek(ertekeles: float, db: int, ar_huf: int, ej: int = 1, tav_km: float | None = None) -> float:
    """Ár/érték pontszám: (a súlyozott, a távolsággal csökkentett minőség − 7,5) / (az éjszakai ár / 10 000 Ft).
    Nagyobb = jobb."""
    n, r = max(0, int(db or 0)), float(ertekeles or 0)
    q = (n * r + AE_SULY * AE_PRIOR) / (n + AE_SULY)
    if tav_km and tav_km > AE_TAV_KUSZOB:
        q -= min(AE_TAV_MAX, (tav_km - AE_TAV_KUSZOB) * AE_TAV_PONT)
    ejar = max(1.0, float(ar_huf or 0) / max(1, int(ej or 1)))
    return round(max(0.0, q - AE_ALJ) / (ejar / 10_000), 3)


def szint_jeloltek(jeloltek: list[dict], db: int = SZINT_DB) -> dict[str, list[dict]]:
    """A (nem hostel) jelöltek ár szerinti harmadai (takarékos, közép, kényelmes), szintenként a `db` legjobb
    ÁR/ÉRTÉK szerint (`ar_ertek`)."""
    alap = sorted((j for j in jeloltek if not j.get("hostel")), key=lambda j: j["trivago_ar_huf"])
    n = len(alap)
    if not n:
        return {}
    h1, h2 = n // 3, (2 * n) // 3
    savok = {"takarekos": alap[:max(1, h1)], "kozep": alap[h1:max(h1 + 1, h2)], "kenyelmes": alap[max(h1 + 1, h2):]}
    ae = lambda j: -ar_ertek(j["ertekeles"], j["ertekelesek_szama"], j["trivago_ar_huf"],  # noqa: E731
                             tav_km=tavolsag_km(j.get("fekves")))
    kulcs = {sz: ae for sz in SZINTEK}           # 12-07: minden szinten az ár/érték dönt
    ki, volt = {}, set()
    for sz in SZINTEK:
        lista = [j for j in sorted(savok[sz], key=kulcs[sz]) if j["nev"] not in volt]
        ki[sz] = lista
        volt.update(j["nev"] for j in lista[:db])
    return ki


async def szallasok(hely: str, checkin: str, checkout: str, felnott: int = 2, min_ertekeles: float = 8.5,
                    max_ar_ej: int = 0, ellenoriz: int = 4, szintek: bool = False) -> dict:
    """Jól értékelt, olcsó szállások egy helyen (Trivago), a legolcsóbb `ellenoriz` darab a Bookingon ellenőrizve.
    `szintek=True` (12-07): árszintenként (takarékos, közép, kényelmes) a legjobb SZINT_DB, a Bookingon ellenőrizve;
    a hostel-jellegű külön (`hostel_jellegu`)."""
    import datetime as dt
    ci, co = _datum(checkin), _datum(checkout)
    ej = (dt.date.fromisoformat(co) - dt.date.fromisoformat(ci)).days
    if ej <= 0:
        raise ValueError("a checkout a checkin utáni nap legyen")
    felnott, ellenoriz = max(1, int(felnott or 2)), max(0, min(int(ellenoriz), MAX_ELLENORIZ))
    args = {"query": str(hely), "arrival": ci, "departure": co, "adults": felnott, "rooms": 1, "currency": "HUF",
            "language": "HU_HU", "country": "HU"}
    if min_ertekeles >= 8.5:
        args["review_rating"] = {"rating85": True}
    elif min_ertekeles >= 8:
        args["review_rating"] = {"rating80": True}
    if max_ar_ej:
        args["price_range"] = {"budgetType": "PRICE_PER_NIGHT", "maxPrice": int(max_ar_ej)}
    sc = await _trivago(args)
    accs = list(sc.get("accommodations") or [])
    if not max_ar_ej:
        # OLCSÓ SÁV (12-01, Dubaj): a névkeresés a 25 legnépszerűbbet adja (ott csak 4–5*-ok jöttek); egy második
        # lekérdezés a talált éjszakai árak mediánjának 60%-a alatt — a jól értékelt olcsóbbak is a jelöltek közé
        ejarak = sorted(d["ar_huf"] / ej for d in (_legjobb_deal(a) for a in accs) if d)
        if ejarak:
            plafon = int(ejarak[len(ejarak) // 2] * OLCSO_SAV_ARANY)
            try:
                sc2 = await _trivago({**args, "price_range": {"budgetType": "PRICE_PER_NIGHT", "maxPrice": plafon}})
                nevek = {a.get("accommodation_name") for a in accs}
                accs += [a for a in sc2.get("accommodations") or [] if a.get("accommodation_name") not in nevek]
            except Exception as e:  # noqa: BLE001 — az olcsó sáv kiegészítés; nélküle is van eredmény
                logger.info("utazas: olcsó sáv kimaradt (%s)", type(e).__name__)
    jeloltek = []
    for a in accs:
        d = _legjobb_deal(a)
        try:
            ert, db = float(str(a.get("review_rating") or 0).replace(",", ".")), _int(str(a.get("review_count") or 0))
        except ValueError:
            continue
        if not d or ert < min_ertekeles or db < MIN_ERTEKELES_DB:
            continue
        jeloltek.append({"nev": a.get("accommodation_name"), "trivago_id": a.get("accommodation_id"),
                         "hostel": hostel_jellegu(a), "ertekeles": ert, "ertekelesek_szama": db,
                         "csillag": a.get("hotel_rating") or None, "fekves": a.get("distance"),
                         "kep": str(a.get("main_image") or "").replace("h_267,q_40,w_400", "h_533,q_70,w_800") or None,
                         "trivago_ar_huf": d["ar_huf"], "trivago_elado": d["elado"],
                         "trivago_feltetelek": d["feltetelek"], "trivago_link": d["link"]})
    jeloltek.sort(key=lambda j: j["trivago_ar_huf"])
    if szintek:
        return await _szallas_szintek(hely, ci, co, ej, felnott, jeloltek)
    # ár szerint, körönként `ellenoriz` darab, amíg CEL_FOGLALHATO foglalható nincs (legfeljebb MAX_ELLENORIZ_OSSZES)
    nezett = 0
    while ellenoriz and nezett < min(len(jeloltek), MAX_ELLENORIZ_OSSZES):
        kor = jeloltek[nezett:min(nezett + ellenoriz, MAX_ELLENORIZ_OSSZES)]
        ell = await asyncio.gather(*(booking_ellenoriz(j["nev"], hely, ci, co, felnott) for j in kor))
        for j, e in zip(kor, ell):
            j["booking_ellenorzes"] = e
        nezett += len(kor)
        if sum(1 for j in jeloltek[:nezett] if j["booking_ellenorzes"]["allapot"] == "foglalhato") >= CEL_FOGLALHATO:
            break
    ellenoriz = nezett
    foglalhato = sorted((j for j in jeloltek[:ellenoriz] if j["booking_ellenorzes"]["allapot"] == "foglalhato"),
                        key=lambda j: j["booking_ellenorzes"]["booking_ar_huf"])
    kiesett = [j for j in jeloltek[:ellenoriz] if j["booking_ellenorzes"]["allapot"] == "nem_foglalhato"]
    nem_ell = [j for j in jeloltek[:ellenoriz] if j["booking_ellenorzes"]["allapot"] in ("nincs_a_bookingon", "hiba")]
    return {"muvelet": "szallasok", "hely": hely, "checkin": ci, "checkout": co, "ejszaka": ej, "felnott": felnott,
            "lekerdezve": _most(), "forras_neve": "Trivago (jelöltek) + Booking.com (ellenőrzés)",
            "ellenorizve": ellenoriz,
            "foglalhato": foglalhato, "nem_ellenorizheto": nem_ell, "kiesett_nem_foglalhato": kiesett,
            "tovabbi_jeloltek": jeloltek[ellenoriz:ellenoriz + 8],
            "megjegyzes": "A `foglalhato` lista a Bookingon ellenőrzött, valódi végösszeggel (teljes tartózkodás, "
                          "adóval) — ajánlani ebből. A `nem_ellenorizheto` (pl. csak Airbnb) a Trivago ára, "
                          "ellenőrzés nélkül: így is mondd ki. A `kiesett_nem_foglalhato` a Bookingon nem "
                          "foglalható: NE ajánld. A szállás képpel menjen a jelentésbe: [![név · értékelés (db) · "
                          "ár](kep)](booking vagy trivago_link)."}


async def _szallas_szintek(hely: str, ci: str, co: str, ej: int, felnott: int, jeloltek: list[dict]) -> dict:
    """Szintenként a legjobb SZINT_DB a Bookingon ellenőrizve (párhuzamosan); ami ott nem foglalható, kiesik, és a
    szint következő jelöltje jön (egy pótkör)."""
    savok = szint_jeloltek(jeloltek)
    valasztott: dict[str, list] = {sz: list(savok.get(sz, [])[:SZINT_DB]) for sz in SZINTEK}
    tartalek: dict[str, list] = {sz: list(savok.get(sz, [])[SZINT_DB:]) for sz in SZINTEK}
    kiesett: list[str] = []

    async def ellenoriz(lista):
        ell = await asyncio.gather(*(booking_ellenoriz(j["nev"], hely, ci, co, felnott) for j in lista))
        for j, e in zip(lista, ell):
            j["booking_ellenorzes"] = e

    await ellenoriz([j for sz in SZINTEK for j in valasztott[sz]])
    potlas = []
    for sz in SZINTEK:
        jo = [j for j in valasztott[sz] if j["booking_ellenorzes"]["allapot"] != "nem_foglalhato"]
        kiesett += [j["nev"] for j in valasztott[sz] if j not in jo]
        hiany = SZINT_DB - len(jo)
        uj = tartalek[sz][:max(0, hiany)]
        valasztott[sz] = jo + uj
        potlas += uj
    if potlas:
        await ellenoriz(potlas)
        for sz in SZINTEK:
            kiesett += [j["nev"] for j in valasztott[sz] if j["booking_ellenorzes"]["allapot"] == "nem_foglalhato"]
            valasztott[sz] = [j for j in valasztott[sz] if j["booking_ellenorzes"]["allapot"] != "nem_foglalhato"]
    for sz in SZINTEK:
        for j in valasztott[sz]:
            j["szint"] = SZINT_NEV[sz]
            j["ej_ar_huf"] = round((j["booking_ellenorzes"].get("booking_ar_huf") or j["trivago_ar_huf"]) / ej)
    return {"muvelet": "szallasok", "hely": hely, "checkin": ci, "checkout": co, "ejszaka": ej, "felnott": felnott,
            "lekerdezve": _most(), "forras_neve": "Trivago (jelöltek, árszintenként) + Booking.com (ellenőrzés)",
            "szintek": {SZINT_NEV[sz]: valasztott[sz] for sz in SZINTEK},
            "hostel_jellegu": [{"nev": j["nev"], "ertekeles": j["ertekeles"], "trivago_ar_huf": j["trivago_ar_huf"],
                                "trivago_link": j["trivago_link"]} for j in jeloltek if j.get("hostel")][:4],
            "kiesett_nem_foglalhato": kiesett}


# ══ ÚT-TERV EGY HÍVÁSBAN: REPÜLŐ + SZÁLLÁS + FÖLDRAJZI ARBITRÁZS ═══════════

#: 12-01 este, a Kommandant: „keresse ki kevés és olcsó tokennel a lehető legjobb ajánlatokat, és spóroljon nekem
#: pénzt … ha én mondjuk el akarok utazni párizsba, akkor a legolcsóbb és legjobb ajánlatokat kapjam, szépen
#: felsorolva.” Az ügynök EGY hívást tesz, a munka gépi (nincs LLM-token): a legolcsóbb repülőablak (Ryanair-naptár +
#: Google Flights, minden légitársaság), a jól értékelt, a Bookingon foglalható szállások, és a legjobbak ára 20
#: ország piacán (Trivago `country`) — a csomagok végösszeg szerint.
UT_ARBITRAZS_DB = 4
#: ahol a szállásár jellemzően ADÓ NÉLKÜL jelenik meg (12-01, Párizs: az amerikai piac 201 616 Ft, a magyar 273 311) —
#: a „megtakarítás” egy része ott az adó; a foglalási oldal végösszege dönt
ADO_NELKULI_PIAC = {"US": "az amerikai piacon az ár jellemzően adók és díjak NÉLKÜL jelenik meg — a foglalási oldal "
                          "végösszege dönt",
                    "CA": "a kanadai piacon az ár jellemzően adók NÉLKÜL jelenik meg — a foglalási oldal végösszege dönt"}


UT_PIAC_DB = 6


def _piac_arak(ab: dict, db: int = UT_PIAC_DB) -> list[dict]:
    """Az arbitrázs piacai röviden, ár szerint: [{piac, ar_huf}] — a legolcsóbb `db`, és a magyar mindig."""
    arasok = [{"piac": s["piac"], "ar_huf": s["legolcsobb"]["ar_huf"]} for s in ab.get("piacok") or []
              if s.get("legolcsobb")]
    arasok.sort(key=lambda x: x["ar_huf"])
    ki = arasok[:db]
    hu = next((x for x in arasok if x["piac"] == "HU"), None)
    if hu and hu not in ki:
        ki.append(hu)
    return ki


async def ut(hova: str, hely: str, tol: str, ig: str, min_ej: int = 3, max_ej: int = 7, felnott: int = 2,
             honnan="BUD", min_ertekeles: float = 8.5, piacok=None) -> dict:
    import datetime as dt
    import unnep
    t0 = asyncio.get_running_loop().time()
    felnott = max(1, int(felnott or 2))
    # ÜNNEP (12-02, mérve): a hazai hosszú hétvégén a hazai repülőtérről indulás drágul, a szomszédéról nem — ilyenkor
    # a szomszéd repülőtereket is megnézzük (BUD → VIE, BTS), és minden ablakra ráírjuk, milyen ünnep esik bele
    reptek = [h.strip().upper() for h in str(honnan or "BUD").split(",") if h.strip()] or ["BUD"]
    try:
        kep = await unnep.ut_kep(reptek[0], hova, _datum(tol),
                                 (dt.date.fromisoformat(_datum(ig)) + dt.timedelta(days=max(1, int(max_ej)))).isoformat())
    except Exception as e:  # noqa: BLE001 — az ünnep-rész hibája ne vigye el az utat
        logger.warning("ut: az ünnep-rész nem készült el: %s", e)
        kep = {"hazai_hosszu_hetvegek": [], "celorszag_hosszu_hetvegek": [], "szomszed_repterek": [],
               "hianyok": [f"az ünnep-figyelés nem futott: {type(e).__name__}"]}
    kereses = reptek + [x for x in kep.get("szomszed_repterek") or [] if x not in reptek] if len(reptek) == 1 else reptek
    r = await rugalmas(",".join(kereses), hova, tol, ig, min_ej, max_ej, felnott, True)
    # 12-07 (a Kommandant: „látni kéne az ui-n … mikor repül a repcsi … megnyomhatóan linknek kéne vezetnie”): a
    # Ryanair-naptár a visszaút indulását és a dátumos Ryanair-oldalt is tudja — ha az ablak legolcsóbbja Ryanair,
    # ezek is mennek
    ryan = {(u["honnan"], u["oda"], u["vissza"]): u for u in r.get("legjobb") or []}
    ablakok = []
    for g in ((r.get("minden_legitarsasag") or {}).get("ablakok") or []):
        if g.get("legolcsobb"):
            ru = ryan.get((g["honnan"], g["oda"], g["vissza"]))
            ru = ru if ru and "ryanair" in str(g["legolcsobb"].get("legitarsasag") or "").lower() else None
            ablakok.append({"honnan": g["honnan"], "oda": g["oda"], "vissza": g["vissza"],
                            "ar_fo_huf": g["legolcsobb"]["ar_fo_huf"],
                            "legitarsasag": g["legolcsobb"]["legitarsasag"],
                            "atszallas": g["legolcsobb"].get("atszallas"),
                            "menetido": g["legolcsobb"].get("menetido", ""), "indul": g["legolcsobb"].get("indul", ""),
                            "erkezik": g["legolcsobb"].get("erkezik", ""),
                            **({"vissza_indul": ru.get("vissza_indul", ""), "legitarsasag_link": ru.get("foglalas")}
                               if ru else {}),
                            "kozvetlen": ({"ar_fo_huf": g["legolcsobb_kozvetlen"]["ar_fo_huf"],
                                           "legitarsasag": g["legolcsobb_kozvetlen"]["legitarsasag"]}
                                          if g.get("legolcsobb_kozvetlen") else None),
                            "foglalas": g["forras"]})
    for u in r.get("legjobb") or []:            # a Ryanair-naptár (ha a Google Flights-ablak hiányzik)
        if not any((a["oda"], a["vissza"]) == (u["oda"], u["vissza"]) for a in ablakok):
            ablakok.append({"honnan": u["honnan"], "oda": u["oda"], "vissza": u["vissza"], "ar_fo_huf": u["ar_fo_huf"],
                            "legitarsasag": "Ryanair", "atszallas": 0, "indul": u.get("oda_indul", ""),
                            "vissza_indul": u.get("vissza_indul", ""), "legitarsasag_link": u.get("foglalas"),
                            "foglalas": u.get("foglalas")})
    ablakok.sort(key=lambda a: a["ar_fo_huf"])
    for a in ablakok:
        a["ar_osszes_huf"] = a["ar_fo_huf"] * felnott
        d_oda, d_vissza = dt.date.fromisoformat(a["oda"]), dt.date.fromisoformat(a["vissza"])
        cimke = {"hazai": unnep.erinti(kep.get("hazai_hosszu_hetvegek") or [], d_oda - dt.timedelta(days=2),
                                       d_vissza + dt.timedelta(days=1)),
                 "celorszag": unnep.erinti(kep.get("celorszag_hosszu_hetvegek") or [], d_oda, d_vissza)}
        if any(cimke.values()):
            a["unnep"] = {k: v for k, v in cimke.items() if v}
    if not ablakok:
        return {"muvelet": "ut", "hova": hova, "hely": hely, "lekerdezve": _most(),
                "hiba": r.get("hiba") or "erre az időszakra nem találtam repülőt", "repulo": r, "unnep": kep}
    hazai = [a for a in ablakok if a["honnan"] in reptek]
    a1 = hazai[0] if hazai else ablakok[0]
    szomszed = [a for a in ablakok if a["honnan"] not in reptek]
    if szomszed and szomszed[0]["ar_fo_huf"] < a1["ar_fo_huf"]:
        s1 = szomszed[0]
        kep["alternativ_indulas"] = {
            **{k: s1.get(k) for k in ("honnan", "oda", "vissza", "legitarsasag", "ar_fo_huf", "ar_osszes_huf",
                                      "foglalas")},
            "megtakaritas_fo_huf": a1["ar_fo_huf"] - s1["ar_fo_huf"],
            "megtakaritas_osszes_huf": (a1["ar_fo_huf"] - s1["ar_fo_huf"]) * felnott,
            "megjegyzes": f"A(z) {s1['honnan']} repülőtérre jutás ideje és költsége NINCS benne — azt add hozzá, "
                          f"mielőtt ajánlod."}
    sz = await szallasok(hely, a1["oda"], a1["vissza"], felnott, min_ertekeles, 0, 4, szintek=True)
    if sz.get("szintek"):
        # 12-07: árszintenként (takarékos, közép, kényelmes), nem csak a legolcsóbbak
        jeloltek = [j for lista in sz["szintek"].values() for j in lista]
    else:
        jeloltek = (sz.get("foglalhato") or []) + sorted(sz.get("nem_ellenorizheto") or [],
                                                          key=lambda j: j["trivago_ar_huf"])
        jeloltek = jeloltek[:UT_ARBITRAZS_DB]
    arb = await asyncio.gather(*(arbitrazs_szallas(j["nev"], a1["oda"], a1["vissza"], felnott,
                                                   piacok or SZELES_SZALLAS_PIACOK, trivago_id=j.get("trivago_id"))
                                 for j in jeloltek))
    ej_szam = max(1, (dt.date.fromisoformat(a1["vissza"]) - dt.date.fromisoformat(a1["oda"])).days)
    csomagok = []
    for j, ab in zip(jeloltek, arb):
        e = j.get("booking_ellenorzes") or {}
        arak = []
        if e.get("booking_ar_huf"):
            arak.append({"hol": "Booking.com (ellenőrizve)", "ar_huf": e["booking_ar_huf"], "link": e.get("booking"),
                         "feltetelek": [x for x in (e.get("ellatas"), e.get("lemondas")) if x]})
        lp = (ab.get("piacok") or [{}])[0]
        # 12-07 este (Chania, Splanzia): ha a legolcsóbb piac az adó nélküli (US, CA), a legolcsóbb ADÓVAL mutatott
        # külföldi piac is kell (ott a török 262 367 Ft volt, a magyar 307 973) — különben a csomag a magyar árra esik
        lp2 = next((x for x in ab.get("piacok") or [] if x.get("legolcsobb") and x["piac"] not in ADO_NELKULI_PIAC
                    and x["piac"] != "HU"), None) if lp.get("piac") in ADO_NELKULI_PIAC else None
        for p_ in (lp, lp2):
            if p_ and p_.get("legolcsobb"):
                arak.append({"hol": f"{p_['legolcsobb'].get('elado')} — {p_['piac']} piac (Trivago)",
                             "ar_huf": p_["legolcsobb"]["ar_huf"], "link": p_["legolcsobb"].get("link"),
                             "feltetelek": p_["legolcsobb"].get("feltetelek") or [], "piac": p_["piac"],
                             **({"figyelem": ADO_NELKULI_PIAC[p_["piac"]]} if p_["piac"] in ADO_NELKULI_PIAC else {})})
        arak.append({"hol": f"{j['trivago_elado']} (Trivago, magyar piac)", "ar_huf": j["trivago_ar_huf"],
                     "link": j["trivago_link"], "feltetelek": j.get("trivago_feltetelek") or []})
        arak.sort(key=lambda x: x["ar_huf"])
        legjobb = arak[0]
        # 12-07: az ár/érték az ADÓVAL mutatott legjobb árból (az amerikai/kanadai ár adó nélküli lehet — Thalassa Bari:
        # US 75 021, Booking 120 350); ha csak ilyen van, abból, kimondva a `figyelem`-ben
        ae_ar = next((x["ar_huf"] for x in arak if not x.get("figyelem")), legjobb["ar_huf"])
        csomagok.append({
            **({"szint": j["szint"]} if j.get("szint") else {}),
            "szallas": j["nev"], "ertekeles": j["ertekeles"], "ertekelesek_szama": j["ertekelesek_szama"],
            "csillag": j.get("csillag"), "fekves": j.get("fekves"), "kep": j.get("kep"),
            "booking_foglalhato": e.get("allapot") == "foglalhato",
            "szallas_legjobb_ar": legjobb, "szallas_arak": arak[:4],
            "megtakaritas_a_magyar_piachoz_huf": ab.get("megtakaritas_a_magyar_piachoz_huf"),
            # 12-07: a piaconkénti ár röviden (a kabin sávjaihoz) — a link csak a legjobbnál (`szallas_arak`)
            "piac_arak": _piac_arak(ab),
            "repulo": {**{k: a1.get(k) for k in ("honnan", "oda", "vissza", "legitarsasag", "ar_fo_huf",
                                                  "ar_osszes_huf", "indul", "atszallas", "menetido", "foglalas")},
                       **{k: a1[k] for k in ("erkezik", "vissza_indul", "legitarsasag_link") if a1.get(k)}},
            "osszesen_huf": a1["ar_osszes_huf"] + legjobb["ar_huf"],
            "ej_ar_huf": round(ae_ar / ej_szam),
            "ar_ertek": ar_ertek(j["ertekeles"], j["ertekelesek_szama"], ae_ar, ej_szam,
                                 tav_km=tavolsag_km(j.get("fekves")))})
    csomagok.sort(key=lambda c: c["osszesen_huf"])
    szintenkent = {}
    for c in sorted(csomagok, key=lambda c: -c["ar_ertek"]):
        if c.get("szint"):
            szintenkent.setdefault(c["szint"], []).append(c)
    ae_legjobb = max(csomagok, key=lambda c: c["ar_ertek"]) if csomagok else None
    return {"muvelet": "ut", "hova": hova, "hely": hely, "tol": _datum(tol), "ig": _datum(ig), "felnott": felnott,
            "min_ej": int(min_ej), "max_ej": int(max_ej),
            "lekerdezve": _most(), "ido_mp": round(asyncio.get_running_loop().time() - t0),
            "csomagok": csomagok,
            # 12-07: rövid hivatkozás (a teljes csomag a `csomagok`-ban — a duplázás az ügynöknek csak tokenköltség)
            **({"csomagok_szintenkent": {SZINT_NEV[sz]: [{k: c.get(k) for k in ("szallas", "osszesen_huf", "ej_ar_huf",
                                                                                 "ar_ertek")}
                                                         for c in szintenkent[SZINT_NEV[sz]]]
                                         for sz in SZINTEK if SZINT_NEV[sz] in szintenkent}} if szintenkent else {}),
            **({"legjobb_ar_ertek": {k: ae_legjobb.get(k) for k in ("szallas", "szint", "ertekeles",
                                                                  "ertekelesek_szama", "ej_ar_huf", "osszesen_huf",
                                                                  "ar_ertek")}} if ae_legjobb else {}),
            **({"hostel_jellegu_kihagyva": sz["hostel_jellegu"]} if sz.get("hostel_jellegu") else {}),
            "repulo_ablakok": (hazai[:5] + szomszed[:3]) if szomszed else ablakok[:5],
            "unnep": kep,
            "repulo_mod": (r.get("minden_legitarsasag") or {}).get("mod"),
            "szallas_kiesett_nem_foglalhato": [j["nev"] for j in sz.get("kiesett_nem_foglalhato") or []],
            "megjegyzes": "AZ AJÁNLÁS az `ajanlott_csomag` (a kiegészítés után): repülő a légitársaság "
                          "foglalóoldalára (`repulo.foglalas_link`), szállás a foglalási oldalra "
                          "(`szallas_foglalas.link`), végösszeg, megtakarítás — ezt add ELŐSZÖR, a két linkkel. "
                          "KÉT KÉRDÉS (a Kommandant, 12-07): MIT — jó szállás, apartman vagy hotel, az ÁR/ÉRTÉK dönt "
                          "(`ar_ertek`, a `legjobb_ar_ertek` az ajánlás), nem a puszta olcsóság; HONNAN — ugyanaz a "
                          "szállás azon a piacon, ahol a legolcsóbb (`szallas_legjobb_ar.piac`). ÁRSZINTEK: a "
                          "`csomagok_szintenkent` takarékos / közép / kényelmes, szintenként ár/érték szerint — "
                          "mutasd mindhármat alternatívaként; a `hostel_jellegu_kihagyva` csak kérésre. "
                          "A csomagok végösszeg szerint (repülő a létszámra + a szállás legjobb ára a teljes "
                          "tartózkodásra). A szállás legjobb ára lehet MÁS ORSZÁG PIACÁN (Trivago): a foglaláshoz az "
                          "ottani link kell, a pénznemváltás és a kártyadíj külön; ahol `figyelem` áll (pl. US), az ár "
                          "adó nélküli lehet — ezt mondd ki. A Booking-ár ellenőrzött; a többi "
                          "metakereső-ár. A repülő csak kis személyes táskával; a kabinbőrönd felár. Mutasd a csomagokat "
                          "képpel ([![név · értékelés · ár](kep)](link)), a linkekkel, és mondd ki a megtakarítást. "
                          "ÜNNEP: ha egy repülőablakon `unnep` áll (hazai vagy célországi hosszú hétvége), mondd ki; "
                          "ha az `unnep.alternativ_indulas` olcsóbb (pl. Bécsből), mondd ki a megtakarítást ÉS hogy az "
                          "odajutás költsége nincs benne; az `unnep.tapasztalat` a MÉRT hatás (nem becslés), az "
                          "`unnep.hianyok` a hiányzó adat — azt is mondd ki."}


# ══ CSOMAG: UTAZÁSKÖZVETÍTŐ SZÁLLODAOLDALA ═══════════════════════════════

TOL_AR = re.compile(rf"(?:Már|Už od|Již od|Uz od|Od|Już od|ab)\s*\**\s*(?P<ar>{_SZAM})\s*\**\s*"
                    r"(?P<pn>Ft|Kč|€|zł|EUR|CZK|PLN)\s*/\s*(?:fő|os|osoba|osobę|Person|P\.)", re.I)
HONAPOK = ("jan", "febr", "márc", "ápr", "máj", "jún", "júl", "aug", "szept", "okt", "nov", "dec")
TREND = re.compile(rf"(?P<ho>jan|febr|márc|ápr|máj|jún|júl|aug|szept|okt|nov|dec)\.\s*\n+\s*(?P<ar>{_SZAM})\s*Ft")
AJANLAT = re.compile(rf"(?P<tol>\d{{4}}\.\d{{2}}\.\d{{2}})\.\s*\([^)]*\)\s*-\s*(?P<ig>\d{{2}}\.\d{{2}})\.\s*\([^)]*\)\s*"
                     rf"\((?P<nap>\d+)\s*nap\)\s*(?P<ell>[^\n/]*?)\s*(?:/\s*(?P<repter>[^\n]+?))?\s*\n"
                     rf"(?:.|\n){{0,400}}?Már\s*\**(?P<ar>{_SZAM})\**\s*Ft\s*/fő", re.I)
ARAK_ALT = re.compile(rf"(?P<ar>{_SZAM})\s?(?P<pn>Ft|Kč|€|zł)(?![\w])")


def csomag_elemez(md: str, szoveg: str = "") -> dict:
    """Utazásközvetítő szállodaoldala: „-tól” ár (pénznemmel), havi trend (Ft/fő), dátumos ajánlatok."""
    md = md or ""
    tol = TOL_AR.search(md) or TOL_AR.search(szoveg or "")
    trend = {}
    for m in TREND.finditer(md):
        trend.setdefault(m["ho"], _int(m["ar"]))
    ajanlatok = []
    for m in AJANLAT.finditer(md):
        ev = m["tol"][:4]
        ajanlatok.append({"tol": m["tol"].replace(".", "-"), "ig": f"{ev}-{m['ig'].replace('.', '-')}",
                          "nap": int(m["nap"]), "ellatas": (m["ell"] or "").strip(),
                          "indulas": (m["repter"] or "").strip(), "ar_fo": _int(m["ar"]), "penznem": "HUF"})
    ki = {"tol_ar_fo": _int(tol["ar"]) if tol else None, "penznem": PENZNEM.get(tol["pn"], tol["pn"]) if tol else None,
          "havi_trend_fo_huf": trend, "ajanlatok": ajanlatok[:MAX_TETEL]}
    if not tol and not trend and not ajanlatok:      # ismeretlen iroda: a lap első árai, pénznemmel
        ki["arak_a_lapon"] = [{"ar": _int(m["ar"]), "penznem": PENZNEM.get(m["pn"], m["pn"])}
                              for m in list(ARAK_ALT.finditer(md or szoveg))[:MAX_TETEL]]
    return ki


async def csomag(url: str, oda: str = "", ejszaka: int = 0, felnott: int = 2, indulas: str = "") -> dict:
    """Egy utazásközvetítő szállodaoldala. Az Invia-hálózatnál (invia.hu/.cz/.sk, travelplanet.pl) a dátumot, az
    éjszakák számát, a létszámot és az indulási repülőteret a címbe teszi (d_start, nights, adults, departureCity)."""
    if not url:
        return {"muvelet": "csomag", "hiba": "kell az iroda szállodaoldalának címe (url)"}
    p = urlsplit(url)
    cel = url
    if re.search(r"invia\.(hu|cz|sk)|travelplanet\.pl", p.netloc) and (oda or ejszaka or indulas):
        param = {k: v for k, v in (("d_start", _datum(oda) if oda else ""), ("nights", ejszaka or ""),
                                   ("adults", felnott or ""), ("departureCity", indulas.upper())) if v}
        cel = urlunsplit((p.scheme or "https", p.netloc, p.path, urlencode(param), ""))
    szoveg, md = await _render(cel)
    e = csomag_elemez(md, szoveg)
    arf = await arfolyamok()
    if e.get("tol_ar_fo") and e.get("penznem") and e["penznem"] != "HUF":
        e["tol_ar_fo_huf"] = forintban(e["tol_ar_fo"], e["penznem"], arf)
    for a in e.get("arak_a_lapon") or []:
        if a["penznem"] != "HUF":
            a["huf"] = forintban(a["ar"], a["penznem"], arf)
    return {"muvelet": "csomag", "forras": cel, "lekerdezve": _most(), "felnott": felnott, **e,
            "arfolyam": {k: v for k, v in arf.items() if k in ("EUR", "CZK", "PLN", "_datum", "_forras")},
            "megjegyzes": "A „-tól” ár és a havi trend fejenként, a legolcsóbb időpontra és szobára; a lap címében "
                          "lévő ár NEM igazolt dátumos ár. Dátumos ár az `ajanlatok`-ban, vagy a turnus saját oldalán.",
            **({} if (e.get("tol_ar_fo") or e.get("havi_trend_fo_huf") or e.get("ajanlatok") or
                      e.get("arak_a_lapon")) else {"hiba": "a lapon nem volt értelmezhető ár"})}


# ══ FÖLDRAJZI ARBITRÁZS ═══════════════════════════════════════════════════
#
# A Kommandant (12-01): „De építsük csak be a földrajzi arbitrázs metódust!” — a régi TravelAI ötlete (2025-08:
# lagosi / isztambuli átjáró, `~/utazo/travelai-dev-summary.md`): ugyanaz a szoba és járat más ország PIACÁN (point
# of sale) más áron megy. Átjáró nem kell: a Trivago a piacot paraméterként veszi (`country`), a Google Flights is
# (`gl`). Mérve 12-01, The Grand Resort Hurghada, ápr. 9–16., 2 fő, all inclusive: CZ 279 646, HU 279 650, PL 279 722,
# TR 279 898, IN 281 216, GB 361 446, DE 362 958–397 437 Ft — a német piac 83–117 ezerrel drágább ugyanarra a szobára.
# Repülőnél (Google Flights `gl`, BUD–HRG ápr. 20–27., HU/DE/GB/TR/IN) mind az öt piac 139 680 Ft-ot adott a Wizzre:
# ott a nyereség az indulási repülőtér (a #30-as ügynök: VIE SunExpress 125 509 Ft/fő).

TRIVAGO_URL = "https://mcp.trivago.com/mcp"
#: piac (ISO) → a Trivago nyelvi változata. Az alap lista: szomszédok, nagy EU-piacok, és ahol olcsóbb lehet.
TRIVAGO_PIACOK = {"HU": "HU_HU", "CZ": "CS_CZ", "PL": "PL_PL", "AT": "DE_AT", "DE": "DE_DE", "GB": "EN_GB",
                  "TR": "TR_TR", "IN": "EN_IN", "AE": "AR145", "US": "EN_US", "RO": "RO_RO", "ES": "ES_ES",
                  "IT": "IT_IT", "NL": "NL_NL", "TH": "TH_TH", "BR": "PT_BR"}
ALAP_SZALLAS_PIACOK = ("HU", "CZ", "PL", "AT", "DE", "GB", "TR", "IN", "AE", "US")
#: 12-01 este, a Kommandant: „a szállást törököknek (vagy akiknek a legolcsóbb, felőlem ha a marokkóiaknak, vagy az
#: urduknak, vagy a pirézeknek …) szóló áron foglalja” — a Trivago 234 ország piacán ad árat; az út-terv ezt a 20-at
#: nézi (olcsó és drága piacok vegyesen, hogy a különbség kiderüljön)
SZELES_SZALLAS_PIACOK = ("HU", "TR", "IN", "PK", "MA", "EG", "PE", "BR", "MX", "ID", "TH", "VN", "PH", "AE", "PL", "CZ",
                         "RO", "GB", "US", "DE")
PARHUZAM_TRIVAGO = 6
ALAP_REPULO_PIACOK = ("HU", "DE", "GB", "TR", "IN", "US")
MAX_PIAC = 20


_TRIVAGO_SOR: dict = {}


def _trivago_nyelv(piac: str) -> str:
    """A piac nyelve a Trivago-hívásban; ahol nincs saját (pl. MA, PK, PE), angol — az ár a `country`-n múlik."""
    return TRIVAGO_PIACOK.get(piac, "EN_US")


async def _trivago(args: dict) -> dict:
    """Egy Trivago-keresés a nyilvános MCP-n (kulcs nélkül), legfeljebb PARHUZAM_TRIVAGO egyszerre."""
    loop = asyncio.get_running_loop()
    if _TRIVAGO_SOR.get("loop") is not loop:
        _TRIVAGO_SOR.update(loop=loop, sem=asyncio.Semaphore(PARHUZAM_TRIVAGO))
    async with _TRIVAGO_SOR["sem"]:
        return await _trivago_hiv(args)


async def _trivago_hiv(args: dict) -> dict:
    """Egy Trivago-keresés a nyilvános MCP-n (kulcs nélkül): a `structuredContent` (accommodations + deals)."""
    import httpx
    fej = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

    def _json(t: str) -> dict:
        if t.startswith("event") or t.startswith("data:"):
            t = "\n".join(s[5:] for s in t.splitlines() if s.startswith("data:"))
        return json.loads(t) if t.strip() else {}
    async with httpx.AsyncClient(timeout=90) as c:
        r = await c.post(TRIVAGO_URL, headers=fej, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "claus-bridge", "version": "1.0"}}})
        sid = r.headers.get("mcp-session-id")
        fej2 = {**fej, **({"mcp-session-id": sid} if sid else {})}
        await c.post(TRIVAGO_URL, headers=fej2, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        r = await c.post(TRIVAGO_URL, headers=fej2, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "trivago-accommodation-search", "arguments": args}})
    d = _json(r.text)
    res = d.get("result") or {}
    if res.get("isError"):
        raise RuntimeError(" ".join(str(x.get("text") or "") for x in res.get("content") or [])[:200])
    return res.get("structuredContent") or {}


def _legjobb_deal(acc: dict) -> dict | None:
    deals = []
    for x in acc.get("deals") or []:
        ar = _int(str(x.get("price_per_stay") or ""))
        if ar:
            deals.append({"elado": x.get("advertiser"), "ar_huf": ar,
                          "feltetelek": [p.get("name") for p in x.get("price_attributes") or [] if p.get("name")],
                          "link": x.get("deal_url")})
    return min(deals, key=lambda d: d["ar_huf"]) if deals else None


async def arbitrazs_szallas(nev: str, checkin: str, checkout: str, felnott: int = 2, piacok=None,
                            trivago_id: str | None = None) -> dict:
    """Ugyanaz a szálloda több ország piacán (Trivago `country`), forintban: piaconként a legolcsóbb eladó.

    12-07 (élő próba, 6 úti cél): más piacon a névkeresés néha NÉVROKONT ad — „Beyond Me” (Bari) helyett a vietnámi
    „Beyond Mekong”, „Toki Apartment” (Catania) helyett egy tokiói, „Casa Del Sole” (Nápoly) helyett egy nouméai,
    „Peters Flat” (Nápoly) helyett egy krétai szállás; Barinál ebből lett az első csomag. A Trivago `accommodation_id`-je
    piacokon át ugyanaz (Barirooms Piccinni: 100-33798594 a magyar és az amerikai piacon is) — csak az egyező
    azonosítójú ár számít: a `trivago_id` (a jelöltből), különben a magyar piac találatáé, különben a leggyakoribb."""
    piacok = list(dict.fromkeys(p.strip().upper() for p in (piacok or ALAP_SZALLAS_PIACOK)
                                if re.fullmatch(r"[A-Za-z]{2}", str(p).strip())))[:MAX_PIAC]
    ci, co = _datum(checkin), _datum(checkout)

    async def egy(piac):
        try:
            sc = await _trivago({"query": nev, "arrival": ci, "departure": co, "adults": max(1, int(felnott)),
                                 "rooms": 1, "currency": "HUF", "language": _trivago_nyelv(piac), "country": piac})
        except Exception as e:  # noqa: BLE001
            return {"piac": piac, "hiba": f"{type(e).__name__}: {str(e)[:120]}"}
        accs = sc.get("accommodations") or []
        # ugyanaz a szállás minden piacon: a név jellegzetes szavai (12-01: más piacon más szálloda jöhet elsőnek)
        cel = _szavak(nev) - _ALTALANOS_SZO
        acc = (next((a for a in accs if cel <= _tokenek(a.get("accommodation_name"), 2)), None) if cel
               else (accs[0] if accs else None))
        if not acc:
            return {"piac": piac, "hiba": "ezen a piacon nincs ajánlat erre a szállásra"}
        d = _legjobb_deal(acc)
        return {"piac": piac, "szallas": acc.get("accommodation_name"), "trivago_id": acc.get("accommodation_id"),
                **({"legolcsobb": d} if d else {"hiba": "nincs ár"})}

    sorok = list(await asyncio.gather(*(egy(p) for p in piacok)))
    idk = [s.get("trivago_id") for s in sorok if s.get("trivago_id")]
    ref = trivago_id or next((s.get("trivago_id") for s in sorok if s["piac"] == "HU" and s.get("trivago_id")), None) \
        or (max(set(idk), key=idk.count) if idk else None)
    if ref:
        for s in sorok:
            if s.get("trivago_id") and s["trivago_id"] != ref:
                masik = s.pop("szallas", None)
                s.pop("legolcsobb", None)
                s["hiba"] = f"ezen a piacon névrokon jött („{masik}”, {s['trivago_id']}) — kihagyva"
    arasok = sorted((s for s in sorok if s.get("legolcsobb")), key=lambda s: s["legolcsobb"]["ar_huf"])
    hazai = next((s["legolcsobb"]["ar_huf"] for s in arasok if s["piac"] == "HU"), None)
    if hazai:
        for s in arasok:
            s["elteres_a_magyar_piactol_huf"] = s["legolcsobb"]["ar_huf"] - hazai
    return {"muvelet": "arbitrazs", "tipus": "szallas", "szallas": nev, "checkin": ci, "checkout": co,
            "felnott": felnott, "lekerdezve": _most(), "forras_neve": "Trivago (piaconként, forintban)",
            "legolcsobb_piac": arasok[0]["piac"] if arasok else None,
            "megtakaritas_a_magyar_piachoz_huf": (hazai - arasok[0]["legolcsobb"]["ar_huf"]) if hazai and arasok
            else None,
            "piacok": arasok + [s for s in sorok if not s.get("legolcsobb")],
            "megjegyzes": "Ugyanaz a szoba más ország piacán: a foglaláshoz az ottani oldal (nyelv, pénznem) kell; "
                          "nézd meg az eladó feltételeit és a kártyás devizaváltás díját."}


async def arbitrazs_repulo(honnan: str, hova: str, oda: str, vissza: str = "", felnott: int = 1,
                           piacok=None) -> dict:
    """Ugyanaz az útvonal több ország piacán (Google Flights `gl`), forintban: piaconként a legolcsóbb járat."""
    piacok = [p.upper() for p in (piacok or ALAP_REPULO_PIACOK) if re.fullmatch(r"[A-Za-z]{2}", p)][:MAX_PIAC]
    h, cel, oda = str(honnan).strip().upper(), str(hova).strip().upper(), _datum(oda)
    vissza = _datum(vissza) if vissza else ""

    async def egy(piac):
        url = gflights_url(h, cel, oda, vissza) + f"&gl={piac}"
        try:
            szoveg, _ = await _gf_lap(url)
        except Exception as e:  # noqa: BLE001
            return {"piac": piac, "forras": url, "hiba": f"{type(e).__name__}: {str(e)[:120]}"}
        jaratok = jaratok_elemez(szoveg)["jaratok"]
        if not jaratok:
            return {"piac": piac, "forras": url, "hiba": "nincs értelmezhető járat"}
        j = jaratok[0]
        return {"piac": piac, "forras": url, "legolcsobb": {**j, "ar_osszes_huf": j["ar_fo_huf"] * max(1, felnott)}}

    sorok = await asyncio.gather(*(egy(p) for p in piacok))
    arasok = sorted((s for s in sorok if s.get("legolcsobb")), key=lambda s: s["legolcsobb"]["ar_fo_huf"])
    hazai = next((s["legolcsobb"]["ar_fo_huf"] for s in arasok if s["piac"] == "HU"), None)
    if hazai:
        for s in arasok:
            s["elteres_a_magyar_piactol_fo_huf"] = s["legolcsobb"]["ar_fo_huf"] - hazai
    return {"muvelet": "arbitrazs", "tipus": "repulo", "honnan": h, "hova": cel, "oda": oda, "vissza": vissza,
            "felnott": felnott, "lekerdezve": _most(), "forras_neve": "Google Flights (piaconként, forintban)",
            "legolcsobb_piac": arasok[0]["piac"] if arasok else None,
            "piacok": arasok + [s for s in sorok if not s.get("legolcsobb")],
            "megjegyzes": "Az ár 1 felnőttre, poggyász nélkül. Más piacon a jegyiroda / légitársaság ottani oldalán "
                          "kell foglalni (pénznem, kártyadíj)."}


# ══ AZ ESZKÖZ ═════════════════════════════════════════════════════════════

# ══ EGYSÉGES CSOMAG: FOGLALÓOLDAL-LINKEK, MEGTAKARÍTÁS (12-07 este) ═══════════════════════════════════════════
# A Kommandant: „a google flights linkkel a user nem tud mit csinálni: az alapvetően a légitársaság foglalóoldalára
# kéne vigyen. Vagy még jobb lenne, ha már kiválogattad, utána adna egy egységes csomagot, és onnan vinne linkekkel
# egyenesen a foglalóoldalakra. Feltüntethetné azt is mennyit spórol.”

def _wizz_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott: int = 1) -> str:
    """A Wizz Air járatválasztója dátummal és létszámmal (élőben kipróbálva 12-07: BUD–ATH ápr. 6.)."""
    return f"https://wizzair.com/hu-hu/booking/select-flight/{honnan}/{hova}/{oda}/{vissza or 'null'}/{max(1, int(felnott))}/0/0/null"


def _easyjet_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott: int = 1) -> str:
    """Az easyJet járatválasztója dátummal és létszámmal (élőben kipróbálva 12-07: a `deeplink` a járatválasztóra visz)."""
    return "https://www.easyjet.com/deeplink?" + urlencode({"lang": "HU", "dep": honnan, "dest": hova, "dd": oda,
                                                             "rd": vissza or "", "apax": max(1, int(felnott)),
                                                             "cpax": 0, "ipax": 0})


#: a légitársaság neve (kisbetűs szó) → megjelenő név, dátumos foglalóoldal
LEGI_DATUMOS = {"ryanair": ("Ryanair", lambda h, c, o, v, n: ryanair_url(h, RYANAIR_VAROS.get(c, c), o, v, n)),
                "wizz": ("Wizz Air", _wizz_url), "easyjet": ("easyJet", _easyjet_url)}
#: ahol a dátumos cím nem ismert: a légitársaság foglalási kezdőlapja (a dátumot ott kell megadni — a válasz kimondja)
LEGI_KEZDOLAP = {"aegean": ("Aegean", "https://en.aegeanair.com/"), "sunexpress": ("SunExpress", "https://www.sunexpress.com/"),
                 "pegasus": ("Pegasus", "https://www.flypgs.com/en"), "eurowings": ("Eurowings", "https://www.eurowings.com/"),
                 "transavia": ("Transavia", "https://www.transavia.com/"), "vueling": ("Vueling", "https://www.vueling.com/"),
                 "volotea": ("Volotea", "https://www.volotea.com/"), "lot": ("LOT", "https://www.lot.com/"),
                 "lufthansa": ("Lufthansa", "https://www.lufthansa.com/"), "austrian": ("Austrian", "https://www.austrian.com/"),
                 "ita": ("ITA Airways", "https://www.ita-airways.com/"),
                 "turkish": ("Turkish Airlines", "https://www.turkishairlines.com/"), "swiss": ("Swiss", "https://www.swiss.com/"),
                 "klm": ("KLM", "https://www.klm.com/"), "air france": ("Air France", "https://www.airfrance.com/"),
                 "condor": ("Condor", "https://www.condor.com/"), "jet2": ("Jet2", "https://www.jet2.com/"),
                 "smartwings": ("Smartwings", "https://www.smartwings.com/"), "tap": ("TAP Air Portugal", "https://www.flytap.com/")}


def legitarsasag_foglalas(legi: str, honnan: str, hova: str, oda: str, vissza: str = "", felnott: int = 1) -> dict | None:
    """A légitársaság saját foglalóoldala: {link, hol, datumos}. None, ha a név ismeretlen, vagy két légitársaság
    (oda és vissza más-más jegy) — akkor marad a Google Flights."""
    s = str(legi or "").lower()
    talalt = {nev: ("d", fv) for k, (nev, fv) in LEGI_DATUMOS.items() if re.search(rf"\b{re.escape(k)}\b", s)}
    talalt.update({nev: ("k", url) for k, (nev, url) in LEGI_KEZDOLAP.items()
                   if re.search(rf"\b{re.escape(k)}\b", s) and nev not in talalt})
    if len(talalt) != 1:
        return None
    nev, (fajta, x) = next(iter(talalt.items()))
    if fajta == "d":
        return {"link": x(honnan, hova, oda, vissza, felnott), "hol": nev, "datumos": True}
    return {"link": x, "hol": nev, "datumos": False}


def _repulo_foglalas(a: dict | None, hova: str, felnott: int) -> None:
    """Az ablakra/csomagra a légitársaság foglalóoldala (`legitarsasag_link`, `foglalas_hol`) — idempotens."""
    if not a or a.get("foglalas_hol"):
        return
    lf = legitarsasag_foglalas(a.get("legitarsasag") or "", a.get("honnan") or "", hova, a.get("oda") or "",
                               a.get("vissza") or "", felnott)
    if lf:
        a.setdefault("legitarsasag_link", lf["link"])
        a["foglalas_hol"] = lf["hol"]
        if not lf["datumos"]:
            a["foglalas_datum_nelkul"] = True


def _nap(iso: str | None) -> str:
    """„2027-04-02” → „ápr. 2. (P)”."""
    try:
        d = date.fromisoformat(str(iso))
    except ValueError:
        return str(iso or "?")
    return f"{HONAPOK[d.month - 1]}. {d.day}. ({HET_NAPJAI[d.weekday()]})"


#: a magyar piac ezen belül (vagy 1000 Ft-on belül) „ugyanannyi” — akkor a magyar oldalon foglaljon
MAGYAR_TURES = 0.01
#: a Booking-„ellenőrzött” ár ennél többszöröse a magyar piacinak: más szállás vagy szoba — nem mérünk hozzá
BOOKING_GYANUS_SZOROS = 2.0


def ut_kiegeszit(r: dict) -> dict:
    """Az `ut` eredménye a foglaláshoz: a repülő a légitársaság foglalóoldalára, csomagonként a foglalandó szállás-ajánlat
    (az ADÓVAL mutatott legolcsóbb — az amerikai ár adó nélküli lehet), a csomag ára, a megtakarítás (a Booking.com
    vagy a magyar piac árához), és az `ajanlott_csomag` (a legjobb ár/érték). Idempotens: a régi mentett
    eredményre is fut (ut_egy)."""
    if not isinstance(r, dict) or not r.get("csomagok"):
        return r
    hova, n = str(r.get("hova") or ""), max(1, int(r.get("felnott") or 2))
    for a in r.get("repulo_ablakok") or []:
        _repulo_foglalas(a, hova, n)
    for c in r["csomagok"]:
        _repulo_foglalas(c.get("repulo"), hova, n)
        arak = c.get("szallas_arak") or []
        f = next((x for x in arak if not x.get("figyelem")), arak[0] if arak else None)
        if not f:
            continue
        hu = next((x for x in arak if "magyar piac" in str(x.get("hol", ""))), None)
        # 12-07 este (Leutnant, Athén): az indonéz piac 31 Ft-tal volt olcsóbb a magyarnál — ilyenkor a magyar oldal
        if hu and f is not hu and hu["ar_huf"] - f["ar_huf"] <= max(1000, hu["ar_huf"] * MAGYAR_TURES):
            f = hu
        c["foglalas"] = f
        c["csomag_ar_huf"] = int((c.get("repulo") or {}).get("ar_osszes_huf") or 0) + int(f["ar_huf"])
        bk = next((x for x in arak if str(x.get("hol", "")).startswith("Booking.com (ellenőrizve)")), None)
        # 12-07 este (Athén, NOOS Acropolis): Airbnb 113 695 Ft, a Booking-„találat” 499 960 — más szállás vagy szoba;
        # ebből lett egy hamis 386 ezres megtakarítás. A Booking ára a magyar piacinak rendesen 0,9–1,7-szerese.
        if bk and bk["ar_huf"] > BOOKING_GYANUS_SZOROS * (hu or f)["ar_huf"]:
            bk = None
        alap = bk or hu
        if alap and alap["ar_huf"] > f["ar_huf"]:
            c["megtakaritas"] = {"huf": alap["ar_huf"] - f["ar_huf"], "mihez": alap["hol"], "alap_huf": alap["ar_huf"]}
        else:
            c.pop("megtakaritas", None)
    nev = (r.get("legjobb_ar_ertek") or {}).get("szallas")
    jok = [c for c in r["csomagok"] if c.get("foglalas")]
    c = next((x for x in jok if x.get("szallas") == nev), None) or (min(jok, key=lambda x: x["csomag_ar_huf"]) if jok else None)
    if not c:
        return r
    rep, f = c.get("repulo") or {}, c["foglalas"]
    try:
        ej = max(1, (date.fromisoformat(rep["vissza"]) - date.fromisoformat(rep["oda"])).days)
    except (KeyError, TypeError, ValueError):
        ej = 1
    olcsobb = next((x for x in (c.get("szallas_arak") or []) if x.get("figyelem") and x["ar_huf"] < f["ar_huf"]), None)
    r["ajanlott_csomag"] = {
        "szallas": c.get("szallas"), "szint": c.get("szint"), "ertekeles": c.get("ertekeles"),
        "ertekelesek_szama": c.get("ertekelesek_szama"), "fekves": c.get("fekves"), "kep": c.get("kep"), "ej": ej,
        "repulo": {**{k: rep.get(k) for k in ("honnan", "oda", "vissza", "indul", "erkezik", "vissza_indul",
                                              "legitarsasag", "ar_fo_huf", "ar_osszes_huf")},
                   "foglalas_link": rep.get("legitarsasag_link") or rep.get("foglalas"),
                   "foglalas_hol": rep.get("foglalas_hol") or ("Google Flights" if not rep.get("legitarsasag_link")
                                                               else rep.get("legitarsasag")),
                   **({"datum_nelkul": True} if rep.get("foglalas_datum_nelkul") else {})},
        "szallas_foglalas": {k: f.get(k) for k in ("hol", "ar_huf", "link", "feltetelek", "piac") if f.get(k) is not None},
        "osszesen_huf": c["csomag_ar_huf"],
        "ar_ertek_repulovel": ar_ertek(c.get("ertekeles") or 0, c.get("ertekelesek_szama") or 0, c["csomag_ar_huf"], ej,
                                       tav_km=tavolsag_km(c.get("fekves"))),
        **({"megtakaritas": c["megtakaritas"]} if c.get("megtakaritas") else {}),
        **({"meg_olcsobb_lehet": {k: olcsobb.get(k) for k in ("hol", "ar_huf", "link", "figyelem")}} if olcsobb else {})}
    return r


# ══ ÖSSZEVETÉS: TÖBB CÉL VAGY ORSZÁG EGY HÍVÁSBAN (12-07 este) ═════════════════════════════════════════════════
# A Kommandant (12-07): „Nézzük meg a szállás-repülő Olaszország/görögország, stb keresést — alapvetően nyilván
# március végétől”, majd: „már csak az utazó ügynökünknek kéne ugyanazt tudnia mint neked”. cli-Claus ezt hat külön
# `ut`-tal csinálta (Bari, Catania, Athén, Palermo, Nápoly, Chania), és egy városonkénti táblázatot adott: ez most egy
# hívás, rövid rangsorral (a részletek a mentett keresésben, a kabinban).

#: országonként a budapesti/bécsi/pozsonyi fapados járatok fő céljai (IATA, a szállás-keresés helyneve)
OSSZEVET_CELOK = {
    "IT": (("BRI", "Bari"), ("CTA", "Catania"), ("PMO", "Palermo"), ("NAP", "Naples")),
    "GR": (("ATH", "Athens"), ("CHQ", "Chania"), ("HER", "Heraklion"), ("RHO", "Rhodes")),
    "ES": (("BCN", "Barcelona"), ("PMI", "Palma de Mallorca"), ("AGP", "Malaga"), ("VLC", "Valencia")),
    "PT": (("LIS", "Lisbon"), ("OPO", "Porto"), ("FAO", "Faro")),
    "HR": (("SPU", "Split"), ("DBV", "Dubrovnik"), ("ZAD", "Zadar")),
    "FR": (("NCE", "Nice"), ("PAR", "Paris"), ("MRS", "Marseille")),
    "MT": (("MLA", "Malta"),), "CY": (("LCA", "Larnaca"), ("PFO", "Paphos")),
    "TR": (("AYT", "Antalya"), ("IST", "Istanbul")), "EG": (("HRG", "Hurghada"), ("SSH", "Sharm el-Sheikh")),
    "ME": (("TGD", "Podgorica"),), "AL": (("TIA", "Tirana"),)}
HELYNEV = {kod: nev for lista in OSSZEVET_CELOK.values() for kod, nev in lista}
OSSZEVET_MAX = 8
OSSZEVET_PARHUZAM = 2          # egy `ut` ~100 mp és sok böngésző-lap: kettő egyszerre (8 cél ~7 perc)


def osszevet_celok(celok: str = "", orszag: str = "") -> list[tuple[str, str]]:
    """`celok` („PMO,NAP” vagy „PMO:Palermo”) és `orszag` („IT,GR”) → [(IATA, hely)], legfeljebb OSSZEVET_MAX; több
    ország céljai felváltva (a plafon így minden országból hagy)."""
    ki = []
    for t in str(celok or "").split(","):
        t = t.strip()
        if not t:
            continue
        kod, _, hely = t.partition(":")
        kod = kod.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", kod):
            raise ValueError(f"ismeretlen cél: {t!r} (IATA-kód kell, pl. PMO vagy PMO:Palermo)")
        hely = hely.strip() or HELYNEV.get(kod, "")
        if not hely:
            raise ValueError(f"a(z) {kod} célhoz add meg a helyet is: \"{kod}:Városnév\"")
        ki.append((kod, hely))
    orszagok = [o.strip().upper() for o in str(orszag or "").split(",") if o.strip()]
    for o in orszagok:
        if o not in OSSZEVET_CELOK:
            raise ValueError(f"ismeretlen ország: {o} (ismert: {', '.join(OSSZEVET_CELOK)})")
    for i in range(max((len(OSSZEVET_CELOK[o]) for o in orszagok), default=0)):
        ki += [OSSZEVET_CELOK[o][i] for o in orszagok if i < len(OSSZEVET_CELOK[o])]
    return list(dict.fromkeys(ki))[:OSSZEVET_MAX]


def _ut_rovid(r: dict) -> dict:
    """Egy város `ut`-ja röviden (az összevetéshez): az ajánlott csomag linkekkel, szintenként egy-egy alternatíva."""
    ki = {k: r.get(k) for k in ("hova", "hely", "kereses_id", "kabin_link") if r.get(k) is not None}
    if r.get("hiba") or r.get("error"):
        ki["hiba"] = r.get("hiba") or r.get("error")
    a = r.get("ajanlott_csomag")
    if not a:
        ki.setdefault("hiba", "nincs repülő + szállás ajánlat")
        return ki
    rep = a["repulo"]
    ki["ajanlott"] = {
        "szallas": a["szallas"], "szint": a.get("szint"), "ertekeles": a.get("ertekeles"),
        "ertekelesek_szama": a.get("ertekelesek_szama"), "ej": a["ej"], "osszesen_huf": a["osszesen_huf"],
        "ar_ertek_repulovel": a["ar_ertek_repulovel"],
        "repulo": (f"{rep.get('honnan')} → {r.get('hova')} {_nap(rep.get('oda'))}"
                   f"{' ' + rep['indul'] if rep.get('indul') else ''}{'–' + rep['erkezik'] if rep.get('erkezik') else ''}, "
                   f"vissza {_nap(rep.get('vissza'))}{' ' + rep['vissza_indul'] if rep.get('vissza_indul') else ''} · "
                   f"{rep.get('legitarsasag')} · {rep.get('ar_osszes_huf')} Ft ({r.get('felnott') or 2} főre, oda-vissza)"),
        "repulo_foglalas": rep.get("foglalas_link"), "repulo_hol": rep.get("foglalas_hol"),
        "szallas_hol": a["szallas_foglalas"].get("hol"), "szallas_ar_huf": a["szallas_foglalas"].get("ar_huf"),
        "szallas_foglalas": a["szallas_foglalas"].get("link"),
        **({"megtakaritas_huf": a["megtakaritas"]["huf"], "megtakaritas_mihez": a["megtakaritas"]["mihez"]}
           if a.get("megtakaritas") else {})}
    alt = {}
    for c in sorted(r.get("csomagok") or [], key=lambda c: -(c.get("ar_ertek") or 0)):
        if c.get("szint") and c.get("szallas") != a["szallas"] and c.get("szint") not in alt and c.get("csomag_ar_huf"):
            alt[c["szint"]] = f"{c['szallas']} ({c.get('ertekeles')}, {c.get('ertekelesek_szama')} ért.) — {c['csomag_ar_huf']} Ft"
    if alt:
        ki["alternativak"] = alt
    return ki


async def _megoriz(ki: dict, forras: str) -> dict:
    """Az `ut` eredménye a táblába; a válaszba a `kereses_id` és a `kabin_link` (a mentés hibája nem viszi el)."""
    try:
        kid = await asyncio.to_thread(ut_ment, ki, forras or "ügynök")
    except Exception as e:  # noqa: BLE001
        logger.warning("utazas ut: a mentés nem sikerült: %s", e)
        return ki
    ki = {"kereses_id": kid, "kabin_link": kabin_link(kid), **ki}
    if isinstance(ki.get("megjegyzes"), str):
        ki["megjegyzes"] += (" KABIN: a `kabin_link` a Kommandant felülete — ott kattintható kártyákon látja a "
                             "csomagot, a repülőt (időpontok), a szállásokat szintenként és a foglalási linkeket: add "
                             "tovább.")
    return ki


async def osszevet(celok: list[tuple[str, str]], tol: str, ig: str, min_ej: int = 3, max_ej: int = 7,
                   felnott: int = 2, honnan="BUD", min_ertekeles: float = 8.5, forras: str = "ügynök") -> dict:
    t0 = asyncio.get_running_loop().time()
    sor = asyncio.Semaphore(OSSZEVET_PARHUZAM)

    async def egy(kod: str, hely: str) -> dict:
        async with sor:
            try:
                r = await ut(kod, hely, tol, ig, min_ej, max_ej, felnott, honnan, min_ertekeles)
            except Exception as e:  # noqa: BLE001 — egy város hibája ne vigye el a többit
                logger.warning("utazas osszevet %s: %s", kod, e)
                return {"hova": kod, "hely": hely, "hiba": f"{type(e).__name__}: {str(e)[:160]}"}
        r = ut_kiegeszit(r)
        if r.get("csomagok"):
            r = await _megoriz(r, forras)
        return _ut_rovid(r)

    sorok = list(await asyncio.gather(*(egy(k, h) for k, h in celok)))
    jo = sorted((x for x in sorok if x.get("ajanlott")), key=lambda x: -x["ajanlott"]["ar_ertek_repulovel"])
    return {"muvelet": "osszevet", "tol": _datum(tol), "ig": _datum(ig), "felnott": felnott, "lekerdezve": _most(),
            "ido_mp": round(asyncio.get_running_loop().time() - t0),
            "rangsor": jo + [x for x in sorok if not x.get("ajanlott")],
            # 12-07 este: csak hivatkozás — a teljes sor a `rangsor` elején (a duplázás az ügynöknek ~2500 karakter)
            "legjobb": {k: jo[0].get(k) for k in ("hova", "hely", "kereses_id")} if jo else None,
            "megjegyzes": "RANGSOR ár/érték szerint, a repülővel együtt (`ar_ertek_repulovel`: értékelés, távolság, a "
                          "csomag éjszakai ára). Így add át: egy táblázat városonként — mikor (repülő: nap, óra, "
                          "légitársaság), ajánlott szállás (értékelés), összesen, megtakarítás —, a nyerő kiemelve, "
                          "és a két foglalóoldal-link (repülő: `repulo_foglalas`, szállás: `szallas_foglalas`); "
                          "városonként a `kabin_link` (ott a teljes csomag, a többi szállás szintenként, képekkel). "
                          "Bécsből/Pozsonyból indulásnál az odajutás nincs benne; a repülő kis személyes táskával. "
                          "Semmit nem foglaltál: a linkek a foglalási oldalra visznek."}


UTAZAS_DEF = {"type": "function", "function": {
    "name": "utazas",
    "description": (
        "Utazási ÁRAK dátummal és létszámmal, NEMZETKÖZI forrásból (kulcs nélkül, böngészővel betöltve; ~15–40 mp). "
        "UTAZÁSI KÉRÉSNÉL („utazni akarok X-be, valamikor …”) ELŐSZÖR muvelet=ut — EGY hívás, a teljes legjobb "
        "üzlet gépileg (2–4 perc, LLM-token nélkül): `hova` (a cél IATA-kódja), `hely` (város a szálláshoz, pl. "
        "\"Paris\"), az indulás `tol`–`ig` napja, `min_ej`–`max_ej` éjszaka, `felnott`, `honnan` (alap BUD): a "
        "legolcsóbb repülőablak minden légitársasággal, a jól értékelt, a Bookingon foglalható szállások, és azok ára "
        "20 ország piacán (a legolcsóbb piac, pl. török vagy indiai ár) → csomagok ÁRSZINTENKÉNT (takarékos, közép, "
        "kényelmes; a hostel-jellegű külön), végösszeg szerint, képpel, linkkel. "
        "A válasz `ajanlott_csomag`-ja a kész ajánlás: repülő a LÉGITÁRSASÁG foglalóoldalára, szállás a foglalási "
        "oldalra, végösszeg, megtakarítás — ezt add először, a két linkkel és a `kabin_link`-kel (ott a Kommandant "
        "kártyákon látja). TÖBB CÉL VAGY ORSZÁG („Olaszország vagy Görögország, március végétől”): muvelet=osszevet — "
        "`celok` (IATA vesszővel, pl. \"PMO,NAP,ATH\"; ismeretlen helynél \"KÓD:Város\") és/vagy `orszag` (pl. "
        "\"IT,GR\": országonként a fő fapados célok), `tol`, `ig`, `min_ej`, `max_ej`, `felnott`, `honnan`: városonként "
        "a teljes `ut`, rövid rangsorral ár/érték szerint (5–8 perc; legfeljebb 8 cél). "
        "A többi művelet ennek a részei, külön kérdéshez. "
        "muvelet=repulo: Google Flights — minden légitársaság és jegyiroda; `honnan` több repülőtér is lehet vesszővel "
        "(Budapest mellett nézd meg Bécset és Pozsonyt is: \"BUD,VIE,BTS\"), `hova` IATA-kód, `oda`/`vissza` "
        "ÉÉÉÉ-HH-NN; az ár 1 felnőttre, poggyász nélkül. muvelet=rugalmas (RUGALMAS DÁTUM — „valamikor márciusban, "
        "4–7 napra”): a Ryanair teljes árnaptárából a legolcsóbb oda-vissza utak, `honnan` (több is), `hova`, az "
        "indulás `tol`–`ig` napja, `min_ej`–`max_ej` ÉJSZAKA (a „4–7 napos út” 3–6 éjszaka: N nap = N−1 éj); "
        "a legjobb ablakokat a Google Flightson is lefuttatja (Wizz és minden légitársaság; ahol a Ryanair nem repül, "
        "mintavétellel), ~30–60 mp. Rugalmas kérésnél "
        "EZZEL kezdj, ne egy kiválasztott nappal; utána a legjobb 1–2 dátumot `repulo`-val (Google Flights, a Wizz és "
        "a többi légitársaság is) nézd meg, és a szállást ezekre a napokra keresd. muvelet=szallasok (SZÁLLÁSAJÁNLÁSHOZ EZT "
        "használd): `hely` (pl. \"Bari\"), `checkin`/`checkout`, `felnott`, opcionális `min_ertekeles` (alap 8,5), "
        "`max_ar_ej` (Ft/éj), `ellenoriz` (hány jelöltet nézzen meg a Bookingon, alap 4): a Trivago jól értékelt, "
        "legolcsóbb szállásai KÉPPEL, a legolcsóbbak a Bookingon ellenőrizve — ami ott nem foglalható, kiesik, a "
        "foglalhatónál a valódi Booking-végösszeg (~1–2 perc). muvelet=szallas: Booking — szálloda `url` vagy `nev`, "
        "`checkin`/`checkout`, `felnott`, opcionális `ellatas` (pl. \"all inclusive\"); szobánként végösszeg, "
        "lemondási feltétel. muvelet=csomag: utazásközvetítő szállodaoldala (`url`; az Invia-hálózatnál — invia.hu, "
        "invia.cz, invia.sk, travelplanet.pl — `oda`, `ejszaka`, `felnott`, `indulas` repülőtér is): „-tól” ár, havi "
        "ártrend, dátumos ajánlatok, más pénznemben forintra is átszámolva (MNB). muvelet=arbitrazs (FÖLDRAJZI "
        "ARBITRÁZS): ugyanaz a szoba vagy járat több ország PIACÁN, forintban — `tipus`=szallas (Trivago: `nev`, "
        "`checkin`, `checkout`) vagy repulo (Google Flights: `honnan` egy repülőtér, `hova`, `oda`, `vissza`); "
        "`piacok` vesszővel (pl. \"HU,CZ,PL,DE,GB,TR,IN\"), üresen az alap lista; a végén a legolcsóbb piac és a "
        "megtakarítás a magyarhoz képest. SZÁLLÁSNÁL a piac számít (mérve: ugyanaz a szoba a német piacon 83–117 ezer "
        "Ft-tal drágább, mint a magyaron); REPÜLŐNÉL a Google Flights a légitársaság árát mutatja, a piac alig mozdítja — "
        "ott a nyereség az indulási repülőtér (repulo honnan=\"BUD,VIE,BTS\"). Csomag vs. külön foglalás "
        "összevetéséhez mindhárom kell, és ne csak magyar irodát nézz. A Trivago (és más összehasonlító) ára "
        "gyorsítótárból is jöhet: a JAVASOLT szállást muvelet=szallas-szal (Booking, `nev` + dátumok) ellenőrizd, "
        "mielőtt végösszeget mondasz — ha „nem foglalható”, azt ne ajánld. "
        "muvelet=unnep (ÜNNEP-HATÁS): `honnan`, `hova`, `tol`, `ig` → a hazai és a célországi hosszú hétvégék, iskolai "
        "szünetek az időszakban, és a MÉRT hatás (a hosszú hétvége előtti indulás Budapestről drágul, Bécsből nem — "
        "hetente újramérve). Az `ut` ezt magától hozza, és hazai ünnepen a szomszéd repülőteret (VIE, BTS) is nézi."),
    "parameters": {"type": "object", "properties": {
        "muvelet": {"type": "string", "enum": ["ut", "osszevet", "repulo", "rugalmas", "szallasok", "szallas", "csomag",
                                               "arbitrazs", "unnep"]},
        "celok": {"type": "string", "description": "osszevet: cél IATA-kódok vesszővel (pl. \"PMO,NAP\" vagy \"PMO:Palermo\")"},
        "orszag": {"type": "string", "description": "osszevet: országkódok vesszővel (pl. \"IT,GR\") — a fő fapados célok"},
        "tipus": {"type": "string", "enum": ["szallas", "repulo"], "description": "arbitrazs: szállás vagy repülő"},
        "piacok": {"type": "string", "description": "arbitrazs: ország-kódok vesszővel (üres = alap lista)"},
        "honnan": {"type": "string", "description": "repulo: indulási IATA-kód(ok), vesszővel (pl. \"BUD,VIE,BTS\")"},
        "hova": {"type": "string", "description": "repulo: érkezési IATA-kód (pl. \"HRG\")"},
        "oda": {"type": "string", "description": "repulo/csomag: indulás napja, ÉÉÉÉ-HH-NN"},
        "vissza": {"type": "string", "description": "repulo: visszaút napja (üres = csak oda)"},
        "tol": {"type": "string", "description": "rugalmas: az indulás legkorábbi napja, ÉÉÉÉ-HH-NN"},
        "ig": {"type": "string", "description": "rugalmas: az indulás legkésőbbi napja (legfeljebb 92 nappal később)"},
        "min_ej": {"type": "integer", "description": "rugalmas: legkevesebb éjszaka (alap 3)"},
        "max_ej": {"type": "integer", "description": "rugalmas: legtöbb éjszaka (alap 7)"},
        "hely": {"type": "string", "description": "szallasok: város vagy környék (pl. \"Bari\")"},
        "min_ertekeles": {"type": "number", "description": "szallasok: legkisebb vendégértékelés (alap 8,5)"},
        "max_ar_ej": {"type": "integer", "description": "szallasok: legfeljebb ennyi Ft/éj (üres = nincs korlát)"},
        "ellenoriz": {"type": "integer", "description": "szallasok: ennyi jelöltet ellenőriz a Bookingon (0–6, alap 4)"},
        "checkin": {"type": "string", "description": "szallas: érkezés, ÉÉÉÉ-HH-NN"},
        "checkout": {"type": "string", "description": "szallas: távozás, ÉÉÉÉ-HH-NN"},
        "felnott": {"type": "integer", "description": "felnőttek száma (alap: repulo 1, szallas/csomag 2)"},
        "url": {"type": "string", "description": "szallas: a Booking-szállodaoldal címe; csomag: az iroda lapja"},
        "nev": {"type": "string", "description": "szallas: a szálloda neve (ha nincs url)"},
        "ellatas": {"type": "string", "description": "szallas: ellátás szűrő (pl. \"all inclusive\")"},
        "ejszaka": {"type": "integer", "description": "csomag: éjszakák száma"},
        "indulas": {"type": "string", "description": "csomag: indulási repülőtér/város kódja (pl. \"BUD\", \"VIE\")"},
    }, "required": ["muvelet"]}}}


# ══ AZ ÚT-KERESÉSEK MEGŐRZÉSE + HÁTTÉRFUTÁS (12-07) ══════════════════════════════════════════════════════════
# A Kommandant: „az alternatívák megjelenítésekor kellene látni az ui-n mi hol, hogyan elérhető, mikor repül a repcsi,
# mely szállásokat javasol, ezekre megnyomhatóan linknek kéne vezetnie … valamilyen »megfoghatóvá« kéne válnia ennek a
# workflownak.” Minden `ut` eredménye Postgresbe kerül (bárki indította: kabin, MCP, ügynök), és a kabin Utazás
# nézete kártyákon mutatja; a válasz `kabin_link`-je oda visz.

UT_SEMA = """
CREATE TABLE IF NOT EXISTS utazas_ut_kereses (
    id             bigserial PRIMARY KEY,
    keresve        timestamptz NOT NULL DEFAULT now(),
    forras         text NOT NULL,
    hova           text NOT NULL,
    hely           text NOT NULL,
    tol            text,
    ig             text,
    felnott        integer,
    honnan         text,
    legolcsobb_huf integer,
    eredmeny       jsonb NOT NULL
)"""
UT_LISTA_DB = 30
#: DSN nélkül (teszt, helyi futás) memóriában
_UT_MEM: list[dict] = []


def kabin_link(kid: int) -> str:
    """A kabin Utazás nézete egy mentett kereséssel — abszolút cím, hogy a Telegramban is kattintható legyen
    (élesben 12-07: csak relatív lett, mert BRIDGE_PUBLIC_URL nincs; a Railway a saját domainjét adja)."""
    alap = (os.environ.get("BRIDGE_PUBLIC_URL") or "").strip().rstrip("/")
    if not alap and (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip():
        alap = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().strip("/")
    return f"{alap}/app/?nezet=utazas&ut={int(kid)}"


def _ut_sor(ki: dict, forras: str) -> dict:
    rep = ((ki.get("csomagok") or [{}])[0].get("repulo") or {})
    osszegek = [c["osszesen_huf"] for c in ki.get("csomagok") or [] if c.get("osszesen_huf")]
    return {"forras": (forras or "ügynök")[:40], "hova": str(ki.get("hova") or "")[:8],
            "hely": str(ki.get("hely") or "")[:120], "tol": ki.get("tol"), "ig": ki.get("ig"),
            "felnott": ki.get("felnott"), "honnan": rep.get("honnan"),
            "legolcsobb_huf": min(osszegek) if osszegek else None}


def ut_ment(ki: dict, forras: str = "ügynök") -> int:
    """Az `ut` eredménye a táblába (DSN nélkül memóriába) → az azonosító."""
    import pgtar
    sor = _ut_sor(ki, forras)
    if not pgtar.van():
        kid = len(_UT_MEM) + 1
        _UT_MEM.append({"id": kid, "keresve": datetime.now(timezone.utc).isoformat(timespec="seconds"), **sor,
                        "eredmeny": json.loads(json.dumps(ki, default=str))})
        return kid
    oszl = list(sor)
    with pgtar.kapcsolat() as k:
        pgtar.sema(k, "utazas_ut_kereses", UT_SEMA)
        r = k.execute(f"INSERT INTO utazas_ut_kereses ({', '.join(oszl)}, eredmeny) "
                      f"VALUES ({', '.join(['%s'] * len(oszl))}, %s) RETURNING id",
                      [sor[o] for o in oszl] + [pgtar.jsonb(json.loads(json.dumps(ki, default=str)))]).fetchone()
    return int(r["id"])


def _rovid(sor: dict, legjobb, repulo) -> dict:
    ki = {k: sor.get(k) for k in ("id", "forras", "hova", "hely", "tol", "ig", "felnott", "honnan", "legolcsobb_huf")}
    ki["keresve"] = sor["keresve"].isoformat() if hasattr(sor.get("keresve"), "isoformat") else sor.get("keresve")
    ki["legjobb"] = {k: (legjobb or {}).get(k) for k in ("szallas", "szint", "ertekeles", "osszesen_huf")} \
        if legjobb else None
    ki["repulo"] = {k: (repulo or {}).get(k) for k in ("honnan", "oda", "vissza", "legitarsasag", "ar_fo_huf")} \
        if repulo else None
    return ki


def ut_lista(db: int = UT_LISTA_DB) -> list[dict]:
    """A legutóbbi út-keresések röviden (a legújabb elöl)."""
    import pgtar
    db = max(1, min(int(db), 100))
    if not pgtar.van():
        return [_rovid(s, s["eredmeny"].get("legjobb_ar_ertek"), ((s["eredmeny"].get("csomagok") or [{}])[0])
                       .get("repulo")) for s in reversed(_UT_MEM[-db:])]
    with pgtar.kapcsolat() as k:
        pgtar.sema(k, "utazas_ut_kereses", UT_SEMA)
        sorok = k.execute("SELECT id, keresve, forras, hova, hely, tol, ig, felnott, honnan, legolcsobb_huf, "
                          "eredmeny->'legjobb_ar_ertek' AS legjobb, eredmeny->'csomagok'->0->'repulo' AS repulo "
                          "FROM utazas_ut_kereses ORDER BY id DESC LIMIT %s", (db,)).fetchall()
    return [_rovid(s, s.get("legjobb"), s.get("repulo")) for s in sorok]


def ut_egy(kid: int) -> dict | None:
    """Egy mentett út-keresés teljes eredménye, a mentés adataival (`kereses`)."""
    import pgtar
    if not pgtar.van():
        s = next((x for x in _UT_MEM if x["id"] == int(kid)), None)
    else:
        with pgtar.kapcsolat() as k:
            pgtar.sema(k, "utazas_ut_kereses", UT_SEMA)
            s = k.execute("SELECT * FROM utazas_ut_kereses WHERE id = %s", (int(kid),)).fetchone()
    if not s:
        return None
    return {**ut_kiegeszit(dict(s["eredmeny"] or {})), "kereses": _rovid(s, None, None)}


#: HÁTTÉRFUTÁS (12-01 óta a server.py MCP-eszközében; 12-07: a kabin is ezt használja). A teljes `ut` 2–4 perc: a hívó
#: egy futás-azonosítót kap, és azzal kérdez rá. Egy folyamat fut (Procfile: `python server.py`), így a memóriabeli
#: lista elég; újraindulás után a futás elveszik, és ezt a válasz ki is mondja (az eredmény addigra már a táblában van).
FUTAS_MEGORZES_S = 3 * 3600
FUTASOK: dict[str, dict] = {}


def _futas_takarit() -> None:
    most = time.time()
    for fid, f in list(FUTASOK.items()):
        if f["task"].done() and most - f["indult"] > FUTAS_MEGORZES_S:
            FUTASOK.pop(fid, None)


def futas_indit(args: dict) -> str:
    """Háttérben indítja az eszközt (vagy a már futó azonos kérést adja vissza) → a futás azonosítója."""
    _futas_takarit()
    kulcs = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    for fid, f in FUTASOK.items():
        if f["kulcs"] == kulcs and not f["task"].done():
            return fid                     # a türelmetlen újrahívás ne terhelje kétszer a böngészőt
    fid = f"ut-{os.urandom(4).hex()}"
    FUTASOK[fid] = {"kulcs": kulcs, "muvelet": args.get("muvelet"), "indult": time.time(),
                    "task": asyncio.create_task(vegrehajt(args))}
    return fid


async def futas_var(fid: str, var_s: float) -> dict:
    """Legfeljebb `var_s` mp-ig vár. → az eredmény (`futas`, `ido_mp` mezővel), vagy {allapot: "fut"}, vagy
    {error}, ha nincs ilyen futás."""
    _futas_takarit()
    f = FUTASOK.get(fid)
    if f is None:
        return {"futas": fid, "error": "nincs ilyen futás (lejárt, vagy a Bridge közben újraindult) — indítsd újra "
                                       "a keresést"}
    t = f["task"]
    if not t.done() and var_s > 0:
        await asyncio.wait({t}, timeout=var_s)
    if not t.done():
        return {"futas": fid, "allapot": "fut", "muvelet": f["muvelet"], "eltelt_mp": round(time.time() - f["indult"])}
    if t.cancelled():
        return {"futas": fid, "error": "a futás megszakadt — indítsd újra"}
    if t.exception() is not None:
        e = t.exception()
        return {"futas": fid, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    try:
        adat = json.loads(t.result())
    except ValueError:
        return {"futas": fid, "error": "az eszköz nem JSON-t adott"}
    return {"futas": fid, "ido_mp": round(time.time() - f["indult"]), **adat} if isinstance(adat, dict) \
        else {"futas": fid, "eredmeny": adat}


async def vegrehajt(args: dict) -> str:
    """Az `utazas` eszköz. Sosem dob: a hibát JSON-ban mondja ki."""
    a = args if isinstance(args, dict) else {}
    m = str(a.get("muvelet") or "")
    try:
        if m == "repulo":
            if not a.get("hova") or not a.get("oda"):
                return json.dumps({"error": "repulo: kell `hova` (IATA) és `oda` (ÉÉÉÉ-HH-NN)"}, ensure_ascii=False)
            ki = await repulo(a.get("honnan") or "BUD", a["hova"], a["oda"], a.get("vissza") or "",
                              int(a.get("felnott") or 1))
        elif m == "rugalmas":
            if not a.get("hova") or not a.get("tol") or not a.get("ig"):
                return json.dumps({"error": "rugalmas: kell `hova` (IATA), `tol` és `ig` (az indulás legkorábbi és "
                                            "legkésőbbi napja, ÉÉÉÉ-HH-NN)"}, ensure_ascii=False)
            ki = await rugalmas(a.get("honnan") or "BUD", a["hova"], a["tol"], a["ig"], int(a.get("min_ej") or 3),
                                int(a.get("max_ej") or 7), int(a.get("felnott") or 1),
                                str(a.get("minden_legitarsasag", True)).lower() not in ("false", "0", "nem"))
        elif m == "ut":
            if not a.get("hova") or not a.get("hely") or not a.get("tol") or not a.get("ig"):
                return json.dumps({"error": "ut: kell `hova` (IATA), `hely` (város a szálláshoz), `tol` és `ig` (az "
                                            "indulás legkorábbi és legkésőbbi napja)"}, ensure_ascii=False)
            piacok = [x.strip() for x in str(a.get("piacok") or "").split(",") if x.strip()] or None
            ki = await ut(a["hova"], str(a["hely"]), a["tol"], a["ig"], int(a.get("min_ej") or 3),
                          int(a.get("max_ej") or 7), int(a.get("felnott") or 2), a.get("honnan") or "BUD",
                          float(a.get("min_ertekeles") or 8.5), piacok)
            ki = ut_kiegeszit(ki)           # 12-07 este: egységes csomag, foglalóoldal-linkek, megtakarítás
            if ki.get("csomagok"):          # 12-07: megőrizve, a kabinban kártyákon (`kabin_link`)
                ki = await _megoriz(ki, str(a.get("_forras") or "ügynök"))
        elif m == "osszevet":
            if not a.get("tol") or not a.get("ig") or not (a.get("celok") or a.get("orszag")):
                return json.dumps({"error": "osszevet: kell `celok` (pl. \"PMO,NAP\") vagy `orszag` (pl. \"IT,GR\"), "
                                            "és `tol`, `ig` (az indulás legkorábbi és legkésőbbi napja)"},
                                  ensure_ascii=False)
            ki = await osszevet(osszevet_celok(a.get("celok") or "", a.get("orszag") or ""), a["tol"], a["ig"],
                                int(a.get("min_ej") or 3), int(a.get("max_ej") or 7), int(a.get("felnott") or 2),
                                a.get("honnan") or "BUD", float(a.get("min_ertekeles") or 8.5),
                                str(a.get("_forras") or "ügynök"))
        elif m == "szallasok":
            if not a.get("hely") or not a.get("checkin") or not a.get("checkout"):
                return json.dumps({"error": "szallasok: kell `hely` (város/környék), `checkin` és `checkout`"},
                                  ensure_ascii=False)
            ki = await szallasok(str(a["hely"]), a["checkin"], a["checkout"], int(a.get("felnott") or 2),
                                 float(a.get("min_ertekeles") or 8.5), int(a.get("max_ar_ej") or 0),
                                 int(a.get("ellenoriz") if a.get("ellenoriz") not in (None, "") else 4))
        elif m == "szallas":
            if not a.get("checkin") or not a.get("checkout"):
                return json.dumps({"error": "szallas: kell `checkin` és `checkout`"}, ensure_ascii=False)
            ki = await szallas(a["checkin"], a["checkout"], int(a.get("felnott") or 2), str(a.get("url") or ""),
                               str(a.get("nev") or ""), str(a.get("ellatas") or ""))
        elif m == "csomag":
            ki = await csomag(str(a.get("url") or ""), str(a.get("oda") or ""), int(a.get("ejszaka") or 0),
                              int(a.get("felnott") or 2), str(a.get("indulas") or ""))
        elif m == "arbitrazs":
            piacok = [x.strip() for x in str(a.get("piacok") or "").split(",") if x.strip()] or None
            if str(a.get("tipus") or "") == "repulo":
                if not a.get("hova") or not a.get("oda"):
                    return json.dumps({"error": "arbitrazs/repulo: kell `hova` és `oda`"}, ensure_ascii=False)
                ki = await arbitrazs_repulo(str(a.get("honnan") or "BUD").split(",")[0], a["hova"], a["oda"],
                                            a.get("vissza") or "", int(a.get("felnott") or 1), piacok)
            else:
                if not a.get("nev") or not a.get("checkin") or not a.get("checkout"):
                    return json.dumps({"error": "arbitrazs/szallas: kell `nev`, `checkin`, `checkout`"},
                                      ensure_ascii=False)
                ki = await arbitrazs_szallas(str(a["nev"]), a["checkin"], a["checkout"], int(a.get("felnott") or 2),
                                             piacok)
        elif m == "unnep":
            if not a.get("tol") or not a.get("ig"):
                return json.dumps({"error": "unnep: kell `tol` és `ig` (ÉÉÉÉ-HH-NN), és a `honnan`/`hova` IATA-kód"},
                                  ensure_ascii=False)
            import unnep
            ki = {"muvelet": "unnep", **await unnep.ut_kep(a.get("honnan") or "BUD", str(a.get("hova") or ""),
                                                          _datum(a["tol"]), _datum(a["ig"]))}
        else:
            return json.dumps({"error": "ismeretlen muvelet (ut | osszevet | repulo | rugalmas | szallasok | szallas | "
                                        "csomag | arbitrazs | unnep)"}, ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": f"hibás paraméter: {e}"}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("utazas %s: %s", m, e, exc_info=True)
        return json.dumps({"error": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False)
    if isinstance(ki, dict):  # web-Claus #3308 C3: minden árnál látsszon, mikor kérdeztük le
        ki.setdefault("as_of", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return json.dumps(ki, ensure_ascii=False, default=str)
