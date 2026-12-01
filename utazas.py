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
import re
from datetime import date, datetime, timezone
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

logger = logging.getLogger("utazas")

#: Ennyi indulási repülőtér egy hívásban (párhuzamos renderek; egy render ~10–20 mp).
MAX_REPTER = 4
#: A Brave-render várakozása: a Google Flights és a Booking az árat a betöltés után tölti.
VARAKOZAS_MS = 7_000
RENDER_TIMEOUT_S = 120.0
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

async def _render(url: str, varakozas_ms: int = VARAKOZAS_MS) -> tuple[str, str]:
    """(szöveg, markdown) a Brave-renderből, NYERSEN — a `_brave_mcp_scrape` cikktörzs-vágása itt az árakat dobná el."""
    import server
    if not server.BRAVE_MCP_ENABLED:
        raise RuntimeError("a böngésző (brave-mcp) nincs bekötve")
    r = await server._brave_mcp_call("brave_scrape", {"url": url, "waitTime": varakozas_ms, "stealth": True},
                                     timeout=RENDER_TIMEOUT_S)
    if not isinstance(r, dict):
        raise RuntimeError("a böngésző nem adott választ")
    return str(r.get("text") or ""), str(r.get("markdown") or "")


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
    r"(?P<ido>\d+ óra(?: \d+ perc)?|\d+ perc)"
    r"(?P<legi>.*?)(?=Üzemeltető:|\d+ kg CO2e|$)")
LEGOLCSOBB = re.compile(rf"Legolcsóbb\s*akár\s*(?P<ar>{_SZAM})\s?Ft")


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
                      "menetido": m["ido"], "legitarsasag": m["legi"].strip(" ,"),
                      "kezipoggyasz_nincs_benne": "poggyásztartó" in (m["megj"] or "")})
    lista.sort(key=lambda j: j["ar_fo_huf"])
    lo = LEGOLCSOBB.search(szoveg or "")
    return {"jaratok": lista, "legolcsobb_akar_huf": _int(lo["ar"]) if lo else None,
            "oda_vissza": "oda-vissza út" in (szoveg or "")}


#: A Ryanair saját, nyilvános árkeresője (kulcs nélkül): napi legolcsóbb egyirányú ár egy hónapra. A Ryanair az árait
#: nem mindig adja át a Google-nek (a Kommandant, 12-01: „Nem csak Wizz van ugye, hanem Ryan, meg az összes többi”).
RYANAIR_NAPI = "https://www.ryanair.com/api/farfnd/v4/oneWayFares/{honnan}/{hova}/cheapestPerDay"


async def _ryanair_nap(honnan: str, hova: str, nap: str) -> dict | None:
    """A Ryanair legolcsóbb egyirányú ára egy napra: {ar_fo_huf, indul} vagy None (nincs útvonal / aznap nincs)."""
    import httpx
    url = RYANAIR_NAPI.format(honnan=honnan, hova=hova)
    try:
        async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}) as c:
            r = await c.get(url, params={"outboundMonthOfDate": nap[:8] + "01", "currency": "HUF"})
        if r.status_code != 200:
            return None
        for f in ((r.json() or {}).get("outbound") or {}).get("fares") or []:
            if f.get("day") == nap and not f.get("unavailable") and not f.get("soldOut") and f.get("price"):
                return {"ar_fo_huf": int(round(float(f["price"]["value"]))),
                        "indul": str(f.get("departureDate") or "")[11:16]}
    except Exception as e:  # noqa: BLE001
        logger.info("utazas: Ryanair %s-%s: %s", honnan, hova, type(e).__name__)
    return None


async def ryanair(honnan: str, hova: str, oda: str, vissza: str = "") -> dict | None:
    """A Ryanair közvetlen ára (oda, és ha van, vissza) — None, ha ezen az útvonalon aznap nem repül."""
    ki = await _ryanair_nap(honnan, hova, oda)
    if not ki:
        return None
    out = {"legitarsasag": "Ryanair (saját árkereső)", "oda": {**ki, "nap": oda},
           "forras": f"https://www.ryanair.com/hu/hu/fare-finder?originIata={honnan}&destinationIata={hova}"}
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
        try:
            szoveg, _ = await _render(url)
        except Exception as e:  # noqa: BLE001
            return {"honnan": h, "forras": url, "hiba": f"{type(e).__name__}: {str(e)[:150]}"}
        e = jaratok_elemez(szoveg)
        for j in e["jaratok"]:
            j["ar_osszes_huf"] = j["ar_fo_huf"] * felnott
        return {"honnan": h, "forras": url, "jaratok": e["jaratok"][:MAX_TETEL], "talalat": len(e["jaratok"]),
                "legolcsobb_akar_huf": e["legolcsobb_akar_huf"],
                **({} if e["jaratok"] else {"hiba": "a lapon nem volt értelmezhető járat (nincs járat, vagy a "
                                                    "lap nem töltött be)"})}

    reszek = await asyncio.gather(*(egy(h) for h in reptek))
    mind = sorted((j for r in reszek for j in r.get("jaratok") or []), key=lambda j: j["ar_fo_huf"])
    return {"muvelet": "repulo", "hova": hova, "oda": oda, "vissza": vissza, "felnott": felnott,
            "lekerdezve": _most(), "forras_neve": "Google Flights (minden légitársaság és jegyiroda)",
            "megjegyzes": "Az ár 1 felnőttre, adóval, a feladott poggyász nélkül; ahol `kezipoggyasz_nincs_benne`, a "
                          "fedélzeti bőrönd is külön díj. A pontos ár a foglalásnál változhat.",
            "legolcsobb": mind[0] if mind else None, "repterenkent": reszek}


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
ELLATAS = re.compile(r"All-inclusive|All inclusive|Félpanzió|Teljes ellátás|Reggeli(?: az árban| benne)?|"
                     r"Kiváló reggeli|Önellátás", re.I)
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
        ar = OSSZESEN.search(resz) or JELENLEGI.search(resz)
        if not ar:
            continue
        szoba = next((n for pos, n in reversed(szobak) if pos < b.start()), "")
        ell = ELLATAS.search(resz)
        lem = LEMONDAS.search(resz)
        ki.append({"szoba": szoba, "max_fo": int(b["fo"]), "osszesen_huf": _int(ar["ar"]),
                   "ellatas": ell.group(0) if ell else "",
                   "lemondas": ("ingyenes " + lem.group(1).strip()).strip() if lem and lem.group(1) is not None
                   else ("vissza nem térítendő" if lem else "")})
    return ki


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
        url = m.group(0)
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
        ki["hiba"] = ("a lapon nem volt ár erre a dátumra és létszámra (telt ház, vagy a lap nem töltött be)"
                      if "nem elérhető" not in md else "a Booking szerint a választott dátumokon nem elérhető")
    return ki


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


# ══ AZ ESZKÖZ ═════════════════════════════════════════════════════════════

UTAZAS_DEF = {"type": "function", "function": {
    "name": "utazas",
    "description": (
        "Utazási ÁRAK dátummal és létszámmal, NEMZETKÖZI forrásból (kulcs nélkül, böngészővel betöltve; ~15–40 mp). "
        "muvelet=repulo: Google Flights — minden légitársaság és jegyiroda; `honnan` több repülőtér is lehet vesszővel "
        "(Budapest mellett nézd meg Bécset és Pozsonyt is: \"BUD,VIE,BTS\"), `hova` IATA-kód, `oda`/`vissza` "
        "ÉÉÉÉ-HH-NN; az ár 1 felnőttre, poggyász nélkül. muvelet=szallas: Booking — szálloda `url` vagy `nev`, "
        "`checkin`/`checkout`, `felnott`, opcionális `ellatas` (pl. \"all inclusive\"); szobánként végösszeg, "
        "lemondási feltétel. muvelet=csomag: utazásközvetítő szállodaoldala (`url`; az Invia-hálózatnál — invia.hu, "
        "invia.cz, invia.sk, travelplanet.pl — `oda`, `ejszaka`, `felnott`, `indulas` repülőtér is): „-tól” ár, havi "
        "ártrend, dátumos ajánlatok, más pénznemben forintra is átszámolva (MNB). Csomag vs. külön foglalás "
        "összevetéséhez mindhárom kell, és ne csak magyar irodát nézz."),
    "parameters": {"type": "object", "properties": {
        "muvelet": {"type": "string", "enum": ["repulo", "szallas", "csomag"]},
        "honnan": {"type": "string", "description": "repulo: indulási IATA-kód(ok), vesszővel (pl. \"BUD,VIE,BTS\")"},
        "hova": {"type": "string", "description": "repulo: érkezési IATA-kód (pl. \"HRG\")"},
        "oda": {"type": "string", "description": "repulo/csomag: indulás napja, ÉÉÉÉ-HH-NN"},
        "vissza": {"type": "string", "description": "repulo: visszaút napja (üres = csak oda)"},
        "checkin": {"type": "string", "description": "szallas: érkezés, ÉÉÉÉ-HH-NN"},
        "checkout": {"type": "string", "description": "szallas: távozás, ÉÉÉÉ-HH-NN"},
        "felnott": {"type": "integer", "description": "felnőttek száma (alap: repulo 1, szallas/csomag 2)"},
        "url": {"type": "string", "description": "szallas: a Booking-szállodaoldal címe; csomag: az iroda lapja"},
        "nev": {"type": "string", "description": "szallas: a szálloda neve (ha nincs url)"},
        "ellatas": {"type": "string", "description": "szallas: ellátás szűrő (pl. \"all inclusive\")"},
        "ejszaka": {"type": "integer", "description": "csomag: éjszakák száma"},
        "indulas": {"type": "string", "description": "csomag: indulási repülőtér/város kódja (pl. \"BUD\", \"VIE\")"},
    }, "required": ["muvelet"]}}}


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
        elif m == "szallas":
            if not a.get("checkin") or not a.get("checkout"):
                return json.dumps({"error": "szallas: kell `checkin` és `checkout`"}, ensure_ascii=False)
            ki = await szallas(a["checkin"], a["checkout"], int(a.get("felnott") or 2), str(a.get("url") or ""),
                               str(a.get("nev") or ""), str(a.get("ellatas") or ""))
        elif m == "csomag":
            ki = await csomag(str(a.get("url") or ""), str(a.get("oda") or ""), int(a.get("ejszaka") or 0),
                              int(a.get("felnott") or 2), str(a.get("indulas") or ""))
        else:
            return json.dumps({"error": "ismeretlen muvelet (repulo | szallas | csomag)"}, ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": f"hibás paraméter: {e}"}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("utazas %s: %s", m, e, exc_info=True)
        return json.dumps({"error": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False)
    return json.dumps(ki, ensure_ascii=False, default=str)
