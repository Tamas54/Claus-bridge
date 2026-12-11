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
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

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


# ══ UTAZÓK: CSALÁD, TÁRSASÁG, CSOPORT (12-07 este) ═══════════════════════
# A Kommandant (12-07): „képes legyen 3-4 vagy több fős családnak is találni valamit, kisgyerek, gyerekágy, esetleg
# mozgásában korlátozott személy. Továbbá … társaságoknak - tehát mondjuk egy baráti társaság, esetleg turistacsoport.”
# A gyerek az ÉLETKORÁVAL számít: a repülőn 2 év alatt ölben utazik (csecsemődíj), fölötte saját ülésen, felnőttárban;
# a szállást a Booking és a Trivago az életkorral árazza. Mérve 12-07, Booking-kereső, Haniá, 2 felnőtt + 6 és 1 éves:
# a találati kártya a csoportra JAVASOLT egységet és a végösszeget adja („Ezt javasoljuk csoportjának … 6 éjszaka,
# 2 felnőtt és 2 gyerek HUF 208 485”), 8 felnőttnél villát vagy „2× … 2× …” szobákat; az „Akadálymentesített” szűrő
# (nflt=hotelfacility=25) Haniában 29 szállást hagyott.
CSECSEMO_KOR = 2              # ez alatt ölben, csecsemődíjjal (Ryanair, Wizz, easyJet)
KISAGY_KOR = 3                # ennél fiatalabb gyereknél a kiságy alapból kell (a Booking kiságy-szabálya 0–2 év)
CSOPORT_FO = 10               # ettől csoport: a csoportos foglalás útja is kell (légitársaság, szállás)
BOOKING_MAX_FO = 30           # a Booking keresője legfeljebb 30 felnőttet és 30 szobát vesz
MAX_GYEREK = 12
_IGEN = {"1", "true", "igen", "yes", "i", "on"}


def _igen(x) -> bool:
    return x is True or str(x).strip().lower() in _IGEN


def _korok(gyerekek) -> list[int]:
    """„6, 1” / „6 és 1” / [6, 1] → [6, 1]; 0–17 év."""
    if gyerekek in (None, "") or gyerekek == []:
        return []
    elemek = list(gyerekek) if isinstance(gyerekek, (list, tuple)) else re.findall(r"-?\d+", str(gyerekek))
    try:
        korok = [int(x) for x in elemek]
    except (TypeError, ValueError):
        raise ValueError("a `gyerekek` az életkoruk, vesszővel (pl. \"6,1\")") from None
    if any(k < 0 or k > 17 for k in korok):
        raise ValueError("a gyerek életkora 0–17 év (18 évtől felnőtt)")
    if len(korok) > MAX_GYEREK:
        raise ValueError(f"legfeljebb {MAX_GYEREK} gyerek")
    return korok


def utazok_norm(felnott=2, gyerekek=None, kisagy=None, akadalymentes=False, szobak=0) -> dict:
    """Kik utaznak: {felnott, gyerekek (életkor, csökkenő), csecsemo (2 év alatt), ules (fizetős ülés), fo, kisagy,
    akadalymentes, szobak, tipus}. A szoba alapból 1 (legfeljebb 4 főig), fölötte felnőtt-páronként egy."""
    f = max(1, int(felnott or 1))
    gy = sorted(_korok(gyerekek), reverse=True)
    cs = sum(1 for k in gy if k < CSECSEMO_KOR)
    if cs > f:
        raise ValueError(f"{cs} csecsemőhöz legalább {cs} felnőtt kell (egy felnőtt ölében egy csecsemő utazhat)")
    fo = f + len(gy)
    kis = any(k < KISAGY_KOR for k in gy) if kisagy in (None, "") else _igen(kisagy)
    sz = int(szobak or 0)
    if sz <= 0:
        sz = 1 if fo <= 4 else -(-f // 2)
    sz = max(1, min(sz, f, BOOKING_MAX_FO))
    tipus = ("csoport" if fo >= CSOPORT_FO else "család" if gy else "társaság" if fo >= 3 else
             "pár" if fo == 2 else "egyedül")
    return {"felnott": f, "gyerekek": gy, "csecsemo": cs, "ules": fo - cs, "fo": fo, "kisagy": kis,
            "akadalymentes": _igen(akadalymentes), "szobak": sz, "tipus": tipus,
            **({"szobak_megadva": True} if int(szobak or 0) > 0 else {})}


def _es_lista(xs: list) -> str:
    xs = [str(x) for x in xs]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " és " + xs[-1]


def utazok_szoveg(u: dict | None, reszlet: bool = True) -> str:
    """„2 felnőtt + 2 gyerek (6 és 1 éves) · kiságy · akadálymentes · 1 szoba”."""
    if not isinstance(u, dict):
        return ""
    s = f"{u['felnott']} felnőtt"
    if u.get("gyerekek"):
        s += f" + {len(u['gyerekek'])} gyerek ({_es_lista(u['gyerekek'])} éves)"
    if reszlet:
        s += "".join(x for x, ok in ((" · kiságy", u.get("kisagy")), (" · akadálymentes", u.get("akadalymentes")),
                                     (f" · {u.get('szobak')} szoba", u.get("szobak_megadva"))) if ok)
    return s


def kulonleges(u: dict | None) -> bool:
    """Nem egy-két felnőtt: a szállás a Booking csoportos keresőjéből jön (javasolt egység a létszámra)."""
    return isinstance(u, dict) and bool(u.get("gyerekek") or u.get("akadalymentes") or u.get("fo", 0) > 2
                                        or u.get("szobak", 1) > 1)


#: a foglalóoldalak utastípusai: (felnőtt ettől, tini ettől) — Ryanair: felnőtt 16+, tini 12–15, gyerek 2–11; Wizz:
#: gyerek 2–13 (a 14 évtől felnőttár, help centre); easyJet: gyerek 2–15; mindenhol 2 év alatt csecsemő
LEGI_KOROK = {"ryanair": (16, 12), "wizz": (14, None), "easyjet": (16, None)}


def legi_utasok(u, legi: str = "ryanair") -> dict:
    """{felnott, tini, gyerek, csecsemo} a légitársaság korhatárai szerint (`u` szám is lehet: csak felnőtt)."""
    if not isinstance(u, dict):
        return {"felnott": max(1, int(u or 1)), "tini": 0, "gyerek": 0, "csecsemo": 0}
    fk, tk = LEGI_KOROK.get(legi, (16, None))
    ki = {"felnott": u["felnott"], "tini": 0, "gyerek": 0, "csecsemo": 0}
    for k in u.get("gyerekek") or []:
        ki["csecsemo" if k < CSECSEMO_KOR else "felnott" if k >= fk else
           "tini" if tk is not None and k >= tk else "gyerek"] += 1
    return ki


#: csecsemődíj útirányonként, csecsemőnként: (összeg, pénznem, forrás). A foglalóoldal végösszege dönt.
CSECSEMO_DIJ = {"ryanair": (25, "EUR", "a Ryanair díjtáblája: 25 €/út"),
                "wizz": (27, "EUR", "becslés: a Wizz nem közöl számot, harmadik fél (2026) ~25–30 €/út"),
                "easyjet": (25, "GBP", "Which?: az easyJet 25 £/út")}
CSECSEMO_DIJ_ALAP = (25, "EUR", "becslés: a Ryanair díja (25 €/út), a pontos díj a foglalóoldalon")


def _legi_kulcs(legi: str) -> str:
    s = str(legi or "").lower()
    return next((k for k in ("ryanair", "wizz", "easyjet") if k in s), "")


async def csecsemo_dijak(u: dict) -> None:
    """A csecsemődíj forintban (MNB) az `u`-ba: u["csecsemo_dij_huf"] = {légitársaság: Ft/út/csecsemő, "_alap": …}."""
    if not u.get("csecsemo") or u.get("csecsemo_dij_huf"):
        return
    arf = await arfolyamok(("EUR", "GBP"))
    d = {k: forintban(o, pn, arf) for k, (o, pn, _) in {**CSECSEMO_DIJ, "_alap": CSECSEMO_DIJ_ALAP}.items()}
    u["csecsemo_dij_huf"] = {k: v for k, v in d.items() if v}
    if arf.get("_datum"):
        u["csecsemo_dij_arfolyam"] = f"MNB {arf['_datum']}"


def repulo_osszeg(ar_fo_huf, u, legi: str = "", ut_db: int = 2) -> int:
    """A repülő végösszege: a fejenkénti ár × a fizetős ülések + csecsemődíj × csecsemők × utak (`u` szám is lehet)."""
    ar = int(ar_fo_huf or 0)
    if not isinstance(u, dict):
        return ar * max(1, int(u or 1))
    ossz = ar * u["ules"]
    if u.get("csecsemo"):
        d = u.get("csecsemo_dij_huf") or {}
        ossz += int(d.get(_legi_kulcs(legi)) or d.get("_alap") or 0) * u["csecsemo"] * ut_db
    return ossz


#: mozgásában korlátozott utas: az EU-ban a segítség ingyenes (1107/2006/EK), legkésőbb 48 órával indulás előtt kérve
SEGITSEG_OLDAL = {"ryanair": ("Ryanair", "https://help.ryanair.com/hc/en-us/categories/12489466690833"),
                  "wizz": ("Wizz Air", "https://wizzair.com/en-gb/information-and-services/travel-information/"
                                       "special-assistance"),
                  "easyjet": ("easyJet", "https://www.easyjet.com/en/help/boarding-and-flying/special-assistance")}
#: csoportos repülőjegy: Ryanair 15 fő fölött (group travel oldal), easyJet saját csoportoldal, Wizz ügyfélszolgálat
CSOPORT_OLDAL = {"ryanair": ("Ryanair (15 fő fölött)", "https://www.ryanair.com/gb/en/lp/explore/group-travel"),
                 "easyjet": ("easyJet", "https://www.easyjet.com/en/book/groups"),
                 "wizz": ("Wizz Air (ügyfélszolgálat)", "https://wizzair.com/en-gb/help-centre/contact-us")}


def tudnivalok(u: dict | None, legi: str = "") -> list[str]:
    """A létszámhoz tartozó, a foglaláskor fontos tudnivalók (csecsemődíj, segítség, csoportos foglalás)."""
    if not isinstance(u, dict):
        return []
    k, ki = _legi_kulcs(legi), []
    if u.get("csecsemo"):
        o, pn, forras = CSECSEMO_DIJ.get(k, CSECSEMO_DIJ_ALAP)
        huf = (u.get("csecsemo_dij_huf") or {}).get(k) or (u.get("csecsemo_dij_huf") or {}).get("_alap")
        ki.append(f"Csecsemő (2 év alatt): egy felnőtt ölében utazik, saját ülés nélkül; csecsemődíj {o} {pn}/út "
                  f"({forras}) — " + (f"~{huf:,}".replace(",", " ") + " Ft/út, a végösszegben benne van" if huf else
                                      "a végösszegben NINCS benne (az MNB-árfolyam nem jött le): add hozzá") +
                  ". Ha a visszaútig betölti a 2 évet, arra az útra saját jegy kell.")
    if k == "ryanair" and any(CSECSEMO_KOR <= x < 12 for x in u.get("gyerekek") or []):
        ki.append("Ryanair: 12 év alatti gyerekkel legalább egy felnőttnek fizetős helyfoglalás kell — a díja a "
                  "foglalóoldalon jön (2026 júniusában az ír felügyelet vizsgálta ezt a szabályt).")
    if u.get("akadalymentes"):
        nev, link = SEGITSEG_OLDAL.get(k, ("a légitársaság", ""))
        ki.append(f"Mozgásában korlátozott utas: a reptéri és a fedélzeti segítség az EU-ban ingyenes (1107/2006/EK "
                  f"rendelet) — legkésőbb 48 órával indulás előtt kérd {nev} oldalán"
                  + (f" ({link})" if link else "") + "; a reptéren 2 órával indulás előtt a segítségnyújtó pultnál."
                  + (" A Ryanairen a nem önellátó utassal 18 év fölötti kísérő utazik." if k == "ryanair" else ""))
        ki.append("Szállás: a Booking „Akadálymentesített” szűrője a szállás saját megadása — a szobát (földszint vagy "
                  "lift, küszöb nélküli zuhany) foglalás előtt kérd meg a szállástól.")
    if u.get("fo", 0) >= CSOPORT_FO:
        nev, link = CSOPORT_OLDAL.get(k, ("a légitársaság", ""))
        ki.append(f"Csoport ({u['fo']} fő): a repülőt a csoportos foglalással érdemes kérni ({nev}"
                  + (f": {link}" if link else "") + ") — a csoportár ajánlatkérésre jön, és a legolcsóbb árkategóriában "
                  "ritkán van ennyi hely; a mutatott ár a mai egyéni ár.")
    if u.get("fo", 0) > BOOKING_MAX_FO:
        ki.append(f"{u['fo']} fő a Booking keresőjének határa (30) fölött van: a szállásár egy kétágyas szoba ára × "
                  f"{-(-u['fo'] // 2)} szoba — BECSLÉS; ennyi szabad szobát a szállás csoportajánlata igazol.")
    return ki


def ryanair_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott=1) -> str:
    """A Ryanair járatválasztó oldala a PONTOS dátummal és létszámmal. 12-01, a Kommandant képernyőképe: a dátum
    nélküli árkereső-link a Ryanairen „2–7 éjszaka január”-t mutatott — az
    ügynökök ezt a linket adták tovább. `felnott` szám, vagy az utazók (`utazok_norm`): akkor tini, gyerek, csecsemő
    is."""
    from urllib.parse import urlencode
    p, v = legi_utasok(felnott, "ryanair"), (vissza or "")
    return "https://www.ryanair.com/hu/hu/trip/flights/select?" + urlencode({
        "adults": p["felnott"], "teens": p["tini"], "children": p["gyerek"], "infants": p["csecsemo"],
        "dateOut": oda, "dateIn": v,
        "isConnectedFlight": "false", "discount": 0, "promoCode": "", "isReturn": "true" if v else "false",
        "originIata": honnan, "destinationIata": hova, "tpAdults": p["felnott"], "tpTeens": p["tini"],
        "tpChildren": p["gyerek"], "tpInfants": p["csecsemo"],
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
#: 12-08, a Kommandant: „a chatgpt minden eszköz nélkül jobb repjegyet talált 3 ezer forinttal”. BUD–ATH: a mi
#: ajánlatunk ápr. 6–11. volt (Wizz, 25 164 Ft/fő), a ChatGPT-é ápr. 6–12. (Wizz, 23 680 Ft/fő). A 6–12-es ablak a
#: Ryanairnél drága (37 973 Ft/fő), ezért a Ryanair-naptár legjobb ablakai közé be sem került, így a Google Flightson
#: sem néztük meg. Most a legjobb Google-ablak ±1 napos szomszédai is mennek (körönként legfeljebb ennyi, legfeljebb
#: `GF_SZOMSZED_KOR` kör, és csak akkor tovább, ha a kör javított).
GF_SZOMSZED = 4
GF_SZOMSZED_KOR = 2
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


def _szomszed_ablakok(legjobb: dict, tol: str, ig: str, min_ej: int, max_ej: int, volt: set, db: int) -> list[tuple]:
    """A legjobb ablak ±1 napos szomszédai: előbb a hossz változik (vissza +1, oda −1, vissza −1, oda +1), aztán az
    egész út csúszik egy nappal. Csak az időszakon és az éjszakaszám-határon belül, és ami még nem volt."""
    import datetime as dt
    h, o, v = legjobb["honnan"], dt.date.fromisoformat(legjobb["oda"]), dt.date.fromisoformat(legjobb["vissza"])
    a, b = dt.date.fromisoformat(tol), dt.date.fromisoformat(ig)
    nap = dt.timedelta(days=1)
    ki = []
    for oo, vv in ((o, v + nap), (o - nap, v), (o, v - nap), (o + nap, v), (o - nap, v - nap), (o + nap, v + nap)):
        t = (h, oo.isoformat(), vv.isoformat())
        if a <= oo <= b and min_ej <= (vv - oo).days <= max_ej and t not in volt and t not in ki:
            ki.append(t)
    return ki[:db]


async def _gf_ablak(honnan: str, hova: str, oda: str, vissza: str, felnott) -> dict:
    """Egy oda-vissza ablak a Google Flightson, minden légitársasággal: a legolcsóbb és a legolcsóbb közvetlen.
    `felnott` szám, vagy az utazók (a végösszeg a fizetős ülésekre + csecsemődíj)."""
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
            j["ar_osszes_huf"] = repulo_osszeg(j["ar_fo_huf"], felnott, j.get("legitarsasag") or "", 2 if vissza else 1)
    return {**ki, "legolcsobb": jar[0], "legolcsobb_kozvetlen": kozv,
            "legitarsasagok": sorted({j["legitarsasag"] for j in jar})[:8]}


async def rugalmas(honnan, hova: str, tol: str, ig: str, min_ej: int = 3, max_ej: int = 7, felnott: int = 1,
                   minden_legitarsasag: bool = True, utazok: dict | None = None) -> dict:
    """A legolcsóbb oda-vissza egy időszakban: az indulás `tol`..`ig` közé esik, az út `min_ej`..`max_ej` éjszaka.
    A Ryanair teljes havi naptárából (mindkét irány, indulási repülőterenként); `minden_legitarsasag`: a legjobb
    ablakok a Google Flightson is, és ha a Ryanair nem repül, Google Flights-mintavétel az időszakból. `utazok`
    (`utazok_norm`): gyerekkel a végösszeg a fizetős ülésekre + csecsemődíj, és a foglalólink a teljes létszámmal."""
    import datetime as dt
    reptek = [h.strip().upper() for h in (honnan if isinstance(honnan, (list, tuple)) else str(honnan).split(","))
              if h.strip()][:MAX_REPTER] or ["BUD"]
    hova, tol, ig = str(hova).strip().upper(), _datum(tol), _datum(ig)
    ryan_cel = RYANAIR_VAROS.get(hova, hova)      # városkód (PAR) → a Ryanair repülőtere (BVA)
    min_ej, max_ej, felnott = max(1, int(min_ej)), max(1, int(max_ej)), max(1, int(felnott or 1))
    n = utazok if isinstance(utazok, dict) else felnott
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
                                 "ar_osszes_huf": repulo_osszeg(ar, n, "ryanair"),
                                 "foglalas": ryanair_url(h, ryan_cel, nap, vnap, n)})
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
        gf = list(await asyncio.gather(*(_gf_ablak(h, hova, o, v, n) for h, o, v in ablakok)))
        if not mind:
            # 2. kör: a közvetlen járat (pl. a Wizz Hurghadára csütörtökön és kedden) a hét adott napjain repül —
            # azokon a napokon a többi hetet is megnézi (élő mérés, 12-01: ápr. 1. csüt. 93 080 Ft/fő, a köztes minták
            # csak átszállásosat adtak)
            ablakok2 = _het_napjai_ablakok(gf, tol, ig, min_ej, max_ej, ablakok, GF_ABLAK)
            if ablakok2:
                gf += await asyncio.gather(*(_gf_ablak(h, hova, o, v, n) for h, o, v in ablakok2))
                mod += f"; a közvetlen járat napjain (+{len(ablakok2)} ablak)"
        if not mind and len(gf) >= 3 and not any(g.get("legolcsobb") for g in gf):
            # 12-01 este: Bali után Dubaj és Zanzibár minden ablaka üres lap volt — a Google a sűrű kérések után
            # átmenetileg nem ad találatot (10 perccel később ugyanaz 10/10 ablakot adott). Szünet, egy újrapróba.
            # 12-07: ha a Google a szerverünket blokkolja (gf_szunetel), a várakozás és az újrapróba csak idő.
            if not gf_szunetel():
                await asyncio.sleep(GF_HIDEG_VARAKOZAS_S)
                gf = list(await asyncio.gather(*(_gf_ablak(g["honnan"], hova, g["oda"], g["vissza"], n)
                                                 for g in gf[:3])))
            if not any(g.get("legolcsobb") for g in gf):
                ki["gf_atmeneti_hiba"] = True
                if gf_szunetel():
                    ki["google_flights"] = {"allapot": "blokkolva", "miert": GF_BLOKK,
                                            "nyisd_meg_magad": [g["forras"] for g in gf[:4]]}
        jo = sorted((g for g in gf if g.get("legolcsobb")), key=lambda g: g["legolcsobb"]["ar_fo_huf"])
        # a legjobb Google-ablak szomszédai (lásd GF_SZOMSZED): a Ryanair-naptár nem látja a Wizz olcsó napjait
        szomszed_db = 0
        for _kor in range(GF_SZOMSZED_KOR):
            if not jo or gf_szunetel():
                break
            volt = {(g["honnan"], g["oda"], g["vissza"]) for g in gf}
            uj = _szomszed_ablakok(jo[0], tol, ig, min_ej, max_ej, volt, GF_SZOMSZED)
            if not uj:
                break
            gf += await asyncio.gather(*(_gf_ablak(h, hova, o, v, n) for h, o, v in uj))
            szomszed_db += len(uj)
            elozo = jo[0]["legolcsobb"]["ar_fo_huf"]
            jo = sorted((g for g in gf if g.get("legolcsobb")), key=lambda g: g["legolcsobb"]["ar_fo_huf"])
            if jo[0]["legolcsobb"]["ar_fo_huf"] >= elozo:
                break
        if szomszed_db:
            mod += f"; a legjobb ablak ±1 napos szomszédai (+{szomszed_db} ablak)"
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

def _booking_letszam(utazok: dict) -> list[tuple]:
    """A Booking létszám-paraméterei: felnőtt, gyerek + életkoronként `age`, szobák."""
    return [("group_adults", utazok["felnott"]), ("group_children", len(utazok["gyerekek"])),
            *(("age", k) for k in utazok["gyerekek"]), ("no_rooms", utazok["szobak"])]


def booking_url(url: str, checkin: str, checkout: str, felnott: int = 2, utazok: dict | None = None,
                extra: dict | None = None) -> str:
    """A szállodaoldal címe dátummal, létszámmal, forintban (a meglévő paramétereket lecseréli). `utazok`
    (`utazok_norm`): gyerekek életkorral, szobák; `extra`: pl. a kereső által javasolt szobák (`highlighted_blocks`)."""
    p = urlsplit(url)
    if isinstance(utazok, dict):
        q = urlencode([("checkin", _datum(checkin)), ("checkout", _datum(checkout)), *_booking_letszam(utazok),
                       ("selected_currency", "HUF"), *(extra or {}).items()])
    else:
        q = urlencode({"checkin": _datum(checkin), "checkout": _datum(checkout), "group_adults": max(1, int(felnott)),
                       "group_children": 0, "no_rooms": 1, "selected_currency": "HUF"})
    return urlunsplit((p.scheme or "https", p.netloc or "www.booking.com", p.path, q, ""))


def booking_kereso_url(nev: str, checkin: str, checkout: str, felnott: int = 2, utazok: dict | None = None,
                       nflt: str = "", order: str = "") -> str:
    """A Booking keresője. `utazok`: a teljes létszám (gyerek életkorral, szobák); `nflt`: szűrők („;”-vel, pl.
    hotelfacility=25;review_score=80); `order`: rendezés (pl. price)."""
    if not isinstance(utazok, dict):
        return "https://www.booking.com/searchresults.hu.html?" + urlencode(
            {"ss": nev, "checkin": _datum(checkin), "checkout": _datum(checkout), "group_adults": max(1, int(felnott)),
             "no_rooms": 1, "selected_currency": "HUF"})
    return "https://www.booking.com/searchresults.hu.html?" + urlencode(
        [("ss", nev), ("checkin", _datum(checkin)), ("checkout", _datum(checkout)), *_booking_letszam(utazok),
         ("selected_currency", "HUF"), *((("nflt", nflt),) if nflt else ()), *((("order", order),) if order else ())])


SZOBA = re.compile(r"\[([^\]\n]{2,80})\]\(#RD\d+\)")
#: 12-07 este (Haniá, 2 felnőtt + 2 gyerek): gyerekkel a szobák egy része „Felnőttek maximális száma: 2 <br> Gyerekek
#: maximális száma: 2” alakban áll — ezek eddig kimaradtak
ARBLOKK = re.compile(r"Vendégek maximális száma:\s*(?P<fo>\d+)|Felnőttek maximális száma:\s*(?P<f>\d+)"
                     r"(?:\s*(?:<br>)?\s*Gyerekek maximális száma:\s*(?P<gy>\d+))?")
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
        ki.append({"szoba": szoba, "max_fo": int(b["fo"]) if b["fo"] else int(b["f"]) + int(b["gy"] or 0),
                   **({"max_felnott": int(b["f"])} if b["f"] else {}), "osszesen_huf": _int(ar["ar"]),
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


def befer(t: dict, felnott: int, utazok: dict | None = None) -> bool:
    """Elfér-e a létszám a szobában (egy szobás foglalásnál): a 2 év alatti a kiságyban nem számít, a felnőttek
    száma a „Felnőttek maximális száma” alá esik."""
    if not isinstance(utazok, dict):
        return t["max_fo"] >= int(felnott)
    sz = max(1, utazok["szobak"])
    kell = utazok["fo"] - (utazok["csecsemo"] if utazok["kisagy"] else 0)
    if t.get("max_felnott") is not None and t["max_felnott"] < -(-utazok["felnott"] // sz):
        return False
    return t["max_fo"] >= -(-kell // sz)


async def booking_ellenoriz(nev: str, hely: str, checkin: str, checkout: str, felnott: int = 2,
                            utazok: dict | None = None) -> dict:
    """Egy szállás a Bookingon: {allapot: foglalhato | nem_foglalhato | nincs_a_bookingon | hiba, …}. A kereső csak a
    szálloda CÍMÉT adja (szigorú név-egyezéssel); hogy foglalható-e, azt a SZÁLLODAOLDAL dönti el, a dátummal (a
    kereső „nem foglalható” kártyája 12-01-én hamisnak bizonyult). `utazok`: a teljes létszám (gyerek életkorral)."""
    kereso = booking_kereso_url(f"{nev} {hely}".strip(), checkin, checkout, felnott, utazok)
    try:
        _, md = await _render(kereso)
    except Exception as e:  # noqa: BLE001
        return {"allapot": "hiba", "hiba": f"{type(e).__name__}: {str(e)[:120]}", "kereso": kereso}
    url = _legjobb_booking_url(nev, md, hely)
    if not url:
        return {"allapot": "nincs_a_bookingon", "kereso": kereso}
    cel = booking_url(url, checkin, checkout, felnott, utazok)
    try:
        _, md2 = await _render(cel)
    except Exception as e:  # noqa: BLE001
        return {"allapot": "hiba", "hiba": f"{type(e).__name__}: {str(e)[:120]}", "booking": cel}
    tetelek = sorted((t for t in szobak_elemez(md2) if befer(t, felnott, utazok)), key=lambda t: t["osszesen_huf"])
    if not tetelek:
        nincs = bool(re.search(r"nem foglalható|nem elérhető|[Nn]incs szabad", md2))
        return {"allapot": "nem_foglalhato" if nincs else "hiba", "booking": cel,
                **({} if nincs else {"hiba": "a szállodaoldalon nem volt ár (a lap nem töltött be?)"})}
    t = tetelek[0]
    return {"allapot": "foglalhato", "booking": cel, "booking_ar_huf": t["osszesen_huf"], "szoba": t["szoba"],
            "ellatas": t["ellatas"], "lemondas": t["lemondas"],
            **({"kisagy": kisagy_elemez(md2)} if isinstance(utazok, dict) and utazok.get("kisagy") else {})}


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


def _jelolt_ar(j: dict) -> int:
    """A jelölt ára a sávokhoz: a Trivago-ár; a Booking-kártyás jelöltnél (család, csoport) a Booking-végösszeg."""
    return int(j.get("trivago_ar_huf") or (j.get("booking_ellenorzes") or {}).get("booking_ar_huf") or 0)


def szint_jeloltek(jeloltek: list[dict], db: int = SZINT_DB) -> dict[str, list[dict]]:
    """A (nem hostel) jelöltek ár szerinti harmadai (takarékos, közép, kényelmes), szintenként a `db` legjobb
    ÁR/ÉRTÉK szerint (`ar_ertek`)."""
    alap = sorted((j for j in jeloltek if not j.get("hostel")), key=_jelolt_ar)
    n = len(alap)
    if not n:
        return {}
    h1, h2 = n // 3, (2 * n) // 3
    savok = {"takarekos": alap[:max(1, h1)], "kozep": alap[h1:max(h1 + 1, h2)], "kenyelmes": alap[max(h1 + 1, h2):]}
    ae = lambda j: -ar_ertek(j["ertekeles"], j["ertekelesek_szama"], _jelolt_ar(j),  # noqa: E731
                             tav_km=tavolsag_km(j.get("fekves")))
    kulcs = {sz: ae for sz in SZINTEK}           # 12-07: minden szinten az ár/érték dönt
    ki, volt = {}, set()
    for sz in SZINTEK:
        lista = [j for j in sorted(savok[sz], key=kulcs[sz]) if j["nev"] not in volt]
        ki[sz] = lista
        volt.update(j["nev"] for j in lista[:db])
    return ki


async def szallasok(hely: str, checkin: str, checkout: str, felnott: int = 2, min_ertekeles: float = 8.5,
                    max_ar_ej: int = 0, ellenoriz: int = 4, szintek: bool = False, utazok: dict | None = None) -> dict:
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
            "language": "HU_HU", "country": "HU", **_trivago_letszam(utazok)}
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
        return await _szallas_szintek(hely, ci, co, ej, felnott, jeloltek, utazok)
    # ár szerint, körönként `ellenoriz` darab, amíg CEL_FOGLALHATO foglalható nincs (legfeljebb MAX_ELLENORIZ_OSSZES)
    nezett = 0
    while ellenoriz and nezett < min(len(jeloltek), MAX_ELLENORIZ_OSSZES):
        kor = jeloltek[nezett:min(nezett + ellenoriz, MAX_ELLENORIZ_OSSZES)]
        ell = await asyncio.gather(*(booking_ellenoriz(j["nev"], hely, ci, co, felnott,
                                                       **({"utazok": utazok} if utazok else {})) for j in kor))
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


async def _szallas_szintek(hely: str, ci: str, co: str, ej: int, felnott: int, jeloltek: list[dict],
                           utazok: dict | None = None) -> dict:
    """Szintenként a legjobb SZINT_DB a Bookingon ellenőrizve (párhuzamosan); ami ott nem foglalható, kiesik, és a
    szint következő jelöltje jön (egy pótkör)."""
    savok = szint_jeloltek(jeloltek)
    valasztott: dict[str, list] = {sz: list(savok.get(sz, [])[:SZINT_DB]) for sz in SZINTEK}
    tartalek: dict[str, list] = {sz: list(savok.get(sz, [])[SZINT_DB:]) for sz in SZINTEK}
    kiesett: list[str] = []

    async def ellenoriz(lista):
        ell = await asyncio.gather(*(booking_ellenoriz(j["nev"], hely, ci, co, felnott,
                                                       **({"utazok": utazok} if utazok else {})) for j in lista))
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


# ══ CSALÁD, TÁRSASÁG, CSOPORT: A BOOKING CSOPORTOS KERESŐJE (12-07 este) ═══════════════════════════════════════
# Egy-két felnőttnél a Trivago adja a jelölteket, a Booking ellenőriz. Gyerekkel, akadálymentes igénnyel, 3 főtől
# a Booking keresője a jobb forrás: a létszámra JAVASOLT egységet (családi szoba, apartman, villa, „2× … 2× …”) és a
# teljes végösszeget adja a kártyán, és az akadálymentességet szűrőként tudja.
BOOKING_AKADALYMENTES = "hotelfacility=25"     # „Akadálymentesített” (12-07, Haniá: az aktív szűrő-címke ezt mutatta)
#: közös fürdőszobás vagy hálótermi egység: hostel-jellegű (12-07 este, élő próba, akadálymentes Barcelona: „The Central
#: House … Szoba 2 külön ággyal - közös használatú fürdőszobával” lett a takarékos ajánlat)
_KOZOS_EGYSEG = re.compile(r"közös használatú fürdő|közös fürdő|hálóterem|hálótermi|shared bathroom|dormitory", re.I)
#: a piaci (Trivago) ár ennél kisebb hányada a Booking csoportárának: más egység vagy létszám — nem ajánljuk
CSOPORT_PIAC_GYANUS = 0.5

_KARTYA = re.compile(r"\[!\[(?P<cim>[^\]\n]{1,200})\]\((?P<kep>[^)\s]*)\)\]\((?P<url>https://www\.booking\.com/hotel/"
                     r"[a-z]{2}/[\w\-]+(?:\.[a-z\-]+)?\.html)(?P<q>\?[^)\s]*)?\)")
_KARTYA_TAV = re.compile(r"(?P<n>\d+(?:[.,]\d+)?)\s*(?P<e>km|m)-re a központtól")
_KARTYA_TERULET = re.compile(r"\[(?P<t>[^\[\]\n]{0,120}?)Lássam a térképen\]")
_KARTYA_PONT = re.compile(r"(?<![\d,])(?P<p>10|\d,\d|\d)\s+pontos")
_KARTYA_DB = re.compile(rf"(?P<db>{_SZAM})\s+értékelés")
_KARTYA_EGYSEG = re.compile(r"(?:(?P<db>\d+)×\s*\n+\s*)?#### (?P<nev>[^\n]+)")
#: 12-07 este, élő próba: 7 éjszakánál a kártyán „1 hét, 2 felnőtt és 2 gyerek” áll, nem „7 éjszaka”
_KARTYA_LETSZAM = re.compile(r"(?P<ej>\d+ (?:éjszaka|hét)), (?P<kik>[^\n]+)")
_KARTYA_AR = re.compile(rf"Jelenlegi ár:\s*HUF[\s  ]*(?P<ar>{_SZAM})|(?<![\wáé])Ár:\s*HUF[\s  ]*(?P<ar2>{_SZAM})")
_KARTYA_HUF = re.compile(rf"HUF[\s  ]*(?P<ar>{_SZAM})")
_KARTYA_ELLATAS = re.compile(r"All[ -]inclusive|Reggeli és vacsora az árban|Félpanzió|Teljes ellátás|Reggeli az árban",
                             re.I)
_KARTYA_AGY = re.compile(r"\d+ ágy \([^)\n]*\)|\d+ (?:egyszemélyes|kétszemélyes|nagy franciaágy|franciaágy|kanapéágy)"
                         r"[^\n]*")


def booking_kartyak(md: str) -> list[dict]:
    """A Booking keresőjének találati kártyái: név, kép, fekvés, értékelés, a létszámra javasolt egység(ek), ágyak,
    gyerek- és kiságy-info, ellátás, lemondás, a végösszeg (a teljes tartózkodás, a teljes létszám, adóval)."""
    md = md or ""
    kezd = [m for m in _KARTYA.finditer(md)]
    ki = []
    for i, m in enumerate(kezd):
        resz = md[m.end():kezd[i + 1].start() if i + 1 < len(kezd) else len(md)]
        lsz = _KARTYA_LETSZAM.search(resz)
        if not lsz:
            continue                                   # ár nélküli kártya (a dátumra nem foglalható)
        utana = resz[lsz.end():lsz.end() + 600]
        a = _KARTYA_AR.search(utana)
        ar = _int(a.group("ar") or a.group("ar2")) if a else 0
        if not ar:
            hufok = [_int(x.group("ar")) for x in _KARTYA_HUF.finditer(utana.split("Tartalmazza")[0])]
            ar = hufok[-1] if hufok else 0
        if not ar:
            continue
        javas = resz[:lsz.start()]
        j0 = javas.find("Ezt javasoljuk csoportjának")
        jav = javas[j0:] if j0 >= 0 else javas
        egysegek = [{"db": int(e.group("db") or 1), "nev": e.group("nev").strip().rstrip(".")}
                    for e in _KARTYA_EGYSEG.finditer(jav)]
        tav = _KARTYA_TAV.search(resz)
        tav_km = (float(tav["n"].replace(",", ".")) / (1000 if tav["e"] == "m" else 1)) if tav else None
        ter = _KARTYA_TERULET.search(resz)
        pont, db = _KARTYA_PONT.search(resz), _KARTYA_DB.search(resz)
        q = dict(parse_qsl((m.group("q") or "?")[1:]))
        gy = re.search(r"Ingyenes szállás[^\n]*gyermek[^\n]*", jav)
        kis = re.search(r"[^\n]*[Kk]iságy[^\n]*", jav)
        ell = _KARTYA_ELLATAS.search(jav)
        agy = _KARTYA_AGY.search(jav)
        ki.append({
            "nev": m.group("cim").strip(), "url": m.group("url"), "kep": m.group("kep") or None,
            "terulet": (ter.group("t").strip() if ter else "") or None, "tav_km": tav_km,
            "fekves": ", ".join(x for x in ((ter.group("t").strip() if ter else ""),
                                            (f"{tav_km:.1f}".replace(".", ",") + " km-re a központtól")
                                            if tav_km is not None else "") if x) or None,
            "ertekeles": float(pont["p"].replace(",", ".")) if pont else 0.0,
            "ertekelesek_szama": _int(db["db"]) if db else 0,
            "egysegek": egysegek, "egyseg_db": sum(e["db"] for e in egysegek) or 1,
            "javaslat": "; ".join((f"{e['db']}× " if e["db"] > 1 else "") + e["nev"] for e in egysegek) or None,
            "reszletek": next((s.strip(" -") for s in jav.splitlines() if " • " in s), None),
            "agyak": agy.group(0).strip() if agy else None,
            "gyerek_info": gy.group(0).strip(" -") if gy else None,
            "kisagy_kartya": kis.group(0).strip(" -") if kis else None,
            "ellatas": ell.group(0) if ell else "",
            "lemondas": "ingyenes lemondás" if "Ingyenes lemondás" in jav else
                        ("előrefizetés nélkül" if "Előrefizetés nélkül" in jav else ""),
            "letszam": f"{lsz['ej']}, {lsz['kik'].strip()}", "ar_huf": ar,
            "blokkok": {k: q[k] for k in ("highlighted_blocks", "all_sr_blocks") if q.get(k)}})
    return ki


KISAGY_NINCS = re.compile(r"nem kérhető kiságy|kiságy nem kérhető|kiságy nem áll rendelkezésre|kiságy nem elérhető|"
                          r"nem biztosít(?:anak)? kiságyat", re.I)
KISAGY_VAN = re.compile(r"Kiságy kérhető|kiságy elérhető kérésre|kiságy mindig rendelkezésre áll|ingyenes kiságy", re.I)


def kisagy_elemez(md: str) -> dict:
    """A Booking-szállodaoldal kiságy-szabálya: {allapot: kérhető | nincs | ismeretlen, dij, gyerek_felnottar_tol}.
    Mérve 12-07 (Kydon, Haniá): „Kiságyra és pótágyakra vonatkozó szabályzatok … 0 és 2 év közöttiek / Kiságy
    kérhető / Ingyenes”, szobánként „Ingyenes kiságy elérhető kérésre”."""
    md = md or ""
    ki: dict = {}
    m = re.search(r"(\d+) éves vagy idősebb gyermekek esetén a felnőttek utáni árat", md)
    if m:
        ki["gyerek_felnottar_tol"] = int(m.group(1))
    van, nincs = KISAGY_VAN.search(md), KISAGY_NINCS.search(md)
    if nincs and not van:
        return {"allapot": "nincs", **ki}
    if not van:
        return {"allapot": "ismeretlen", **ki}
    d = re.search(r"Kiságy kérhető\s*\n+\s*([^\n]{1,60})", md)
    dij = d.group(1).strip() if d else ("Ingyenes" if re.search(r"[Ii]ngyenes kiságy", md) else "")
    return {"allapot": "kérhető", "dij": "ingyenes" if dij.lower().startswith("ingyenes") else dij, **ki}


def _trivago_letszam(utazok: dict | None) -> dict:
    """A Trivago létszám-paraméterei (gyerek életkorral, szobák — a Trivago legfeljebb 6 szobát vesz)."""
    if not isinstance(utazok, dict):
        return {}
    ki = {"adults": utazok["felnott"], "rooms": max(1, min(utazok["szobak"], 6, utazok["felnott"]))}
    if utazok["gyerekek"]:
        ki.update(children=len(utazok["gyerekek"]), children_ages="-".join(str(k) for k in utazok["gyerekek"]))
    return ki


def _booking_ertekeles_szuro(min_ertekeles: float) -> str:
    return ("review_score=90" if min_ertekeles >= 9 else "review_score=80" if min_ertekeles >= 8 else
            "review_score=70" if min_ertekeles >= 7 else "")


async def _kisagy_nez(j: dict) -> dict:
    """A jelölt szállodaoldala (a létszámmal) → a kiságy-szabály; a kártyán álló kiságy elég."""
    if j.get("kisagy_kartya"):
        return {"allapot": "kérhető", "dij": "ingyenes" if "ngyenes" in j["kisagy_kartya"] else "",
                "forras": j["kisagy_kartya"]}
    try:
        _, md = await _render(j["booking_ellenorzes"]["booking"])
    except Exception as e:  # noqa: BLE001
        return {"allapot": "ismeretlen", "hiba": f"{type(e).__name__}: {str(e)[:100]}"}
    return kisagy_elemez(md)


async def szallasok_csoport(hely: str, checkin: str, checkout: str, utazok: dict,
                            min_ertekeles: float = 8.5) -> dict:
    """Szállás családnak, társaságnak, csoportnak: a Booking keresője a teljes létszámmal (gyerek életkorral,
    szobák; akadálymentesnél az „Akadálymentesített” szűrővel), két rendezéssel (népszerű + ár), a kártyák javasolt
    egységével és végösszegével; árszintenként a legjobb SZINT_DB ár/érték szerint. Kiságy-igénynél a szállodaoldal
    kiságy-szabálya dönt: ahol nincs, kiesik, és a szint következő jelöltje jön. 30 fő fölött (a Booking határa) egy
    kétágyas szoba ára × a szobák — BECSLÉS, kimondva."""
    import datetime as dt
    ci, co = _datum(checkin), _datum(checkout)
    ej = (dt.date.fromisoformat(co) - dt.date.fromisoformat(ci)).days
    if ej <= 0:
        raise ValueError("a checkout a checkin utáni nap legyen")
    u = utazok
    becsles = u["fo"] > BOOKING_MAX_FO
    ku = utazok_norm(2, None, u["kisagy"], u["akadalymentes"], 1) if becsles else u
    szorzo = -(-u["fo"] // 2) if becsles else 1
    nflt = ";".join(x for x in (BOOKING_AKADALYMENTES if u["akadalymentes"] else "",
                                _booking_ertekeles_szuro(min_ertekeles)) if x)
    urls = [booking_kereso_url(hely, ci, co, utazok=ku, nflt=nflt, order=o) for o in ("", "price")]
    lapok = await asyncio.gather(*(_render(x) for x in urls), return_exceptions=True)
    kartyak: dict[str, dict] = {}
    for lap in lapok:
        if not isinstance(lap, BaseException):
            for k in booking_kartyak(lap[1]):
                kartyak.setdefault(k["url"], k)
    alap = {"muvelet": "szallasok", "hely": hely, "checkin": ci, "checkout": co, "ejszaka": ej,
            "felnott": u["felnott"], "utazok": u, "lekerdezve": _most(), "kereso": urls[0],
            "forras_neve": "Booking.com csoportos kereső (a létszámra javasolt egység és végösszeg)"}
    jeloltek = []
    for k in kartyak.values():
        if k["ertekeles"] < min_ertekeles or k["ertekelesek_szama"] < MIN_ERTEKELES_DB:
            continue
        ar = k["ar_huf"] * szorzo
        link = booking_url(k["url"], ci, co, utazok=ku, extra=k.get("blokkok"))
        jeloltek.append({
            "nev": k["nev"], "trivago_id": None, "forras": "booking",
            "hostel": bool(_HOSTEL_RE.search(k["nev"]) or _KOZOS_EGYSEG.search(k.get("javaslat") or "")),
            "ertekeles": k["ertekeles"], "ertekelesek_szama": k["ertekelesek_szama"], "csillag": None,
            "fekves": k.get("fekves"), "kep": k.get("kep"),
            "javaslat": (f"{szorzo}× " if becsles else "") + (k.get("javaslat") or "szoba"),
            "egyseg_db": k["egyseg_db"] * szorzo, "reszletek": k.get("reszletek"), "agyak": k.get("agyak"),
            "gyerek_info": k.get("gyerek_info"), "kisagy_kartya": k.get("kisagy_kartya"),
            **({"akadalymentes": "a Booking „Akadálymentesített” szűrője (a szállás megadása)"}
               if u["akadalymentes"] else {}),
            **({"becsles": f"egy kétágyas szoba ára × {szorzo} szoba"} if becsles else {}),
            "booking_ellenorzes": {"allapot": "foglalhato", "booking": link, "booking_ar_huf": ar,
                                   "szoba": k.get("javaslat"), "ellatas": k.get("ellatas"),
                                   "lemondas": k.get("lemondas")}})
    if not jeloltek:
        if not lapok or all(isinstance(x, BaseException) for x in lapok):
            hiba = f"a Booking keresője nem töltött be ({type(lapok[0]).__name__}: {str(lapok[0])[:120]})"
        else:
            hiba = ("a Booking ezen a létszámon, dátumon" + (" és akadálymentesen" if u["akadalymentes"] else "") +
                    f" nem adott {min_ertekeles:g} fölötti, legalább {MIN_ERTEKELES_DB} értékelésű szállást")
        if not u["akadalymentes"] and u["szobak"] == 1 and not becsles:
            # tartalék: a Trivago jelöltjei a teljes létszámmal, a Bookingon ellenőrizve
            ki = await szallasok(hely, ci, co, u["felnott"], min_ertekeles, 0, 4, szintek=True, utazok=u)
            return {**ki, "utazok": u, "csoportos_kereso": hiba}
        return {**alap, "szintek": {}, "hiba": hiba}
    savok = szint_jeloltek(jeloltek)
    valasztott = {sz: list(savok.get(sz, [])[:SZINT_DB]) for sz in SZINTEK}
    tartalek = {sz: list(savok.get(sz, [])[SZINT_DB:]) for sz in SZINTEK}
    kiesett: list[str] = []
    if u["kisagy"]:
        async def nez(lista):
            for j, e in zip(lista, await asyncio.gather(*(_kisagy_nez(j) for j in lista))):
                j["kisagy"] = e
        await nez([j for sz in SZINTEK for j in valasztott[sz]])
        for _kor in range(2):                     # ahol nincs kiságy, a szint következő jelöltje (két pótkör)
            potlas = []
            for sz in SZINTEK:
                jo = [j for j in valasztott[sz] if j["kisagy"]["allapot"] != "nincs"]
                kiesett += [j["nev"] for j in valasztott[sz] if j not in jo]
                uj = tartalek[sz][:SZINT_DB - len(jo)]
                tartalek[sz] = tartalek[sz][len(uj):]
                valasztott[sz] = jo + uj
                potlas += uj
            if not potlas:
                break
            await nez(potlas)
        for sz in SZINTEK:
            kiesett += [j["nev"] for j in valasztott[sz] if j["kisagy"]["allapot"] == "nincs"]
            valasztott[sz] = [j for j in valasztott[sz] if j["kisagy"]["allapot"] != "nincs"]
    for sz in SZINTEK:
        for j in valasztott[sz]:
            j["szint"] = SZINT_NEV[sz]
            j["ej_ar_huf"] = round(_jelolt_ar(j) / ej)
    return {**alap, "szintek": {SZINT_NEV[sz]: valasztott[sz] for sz in SZINTEK},
            "talalat": len(kartyak), "jelolt": len(jeloltek),
            "hostel_jellegu": [{"nev": j["nev"], "ertekeles": j["ertekeles"], "booking_ar_huf": _jelolt_ar(j),
                                "booking": j["booking_ellenorzes"]["booking"]} for j in jeloltek if j.get("hostel")][:4],
            "kiesett_nem_foglalhato": [], **({"kiesett_kisagy_nelkul": kiesett} if kiesett else {}),
            **({"becsles": f"{u['fo']} fő a Booking 30 fős határa fölött: egy kétágyas szoba ára × {szorzo} szoba"}
               if becsles else {})}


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
             honnan="BUD", min_ertekeles: float = 8.5, piacok=None, utazok: dict | None = None) -> dict:
    """A teljes út egy hívásban. `utazok` (`utazok_norm`): család (gyerek életkorral, kiságy), akadálymentes igény,
    társaság, csoport — a repülő a fizetős ülésekre + csecsemődíj, a szállás a Booking csoportos keresőjéből."""
    import datetime as dt
    import unnep
    t0 = asyncio.get_running_loop().time()
    u = utazok if isinstance(utazok, dict) else utazok_norm(max(1, int(felnott or 2)))
    felnott = u["felnott"]
    await csecsemo_dijak(u)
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
    # egy-két felnőttnél a hívás a régi (a csomagok ugyanazok); gyerekkel/csoporttal a teljes létszám megy tovább
    kul = {"utazok": u} if kulonleges(u) else {}
    r = await rugalmas(",".join(kereses), hova, tol, ig, min_ej, max_ej, felnott, True, **kul)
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
    for rn in r.get("legjobb") or []:           # a Ryanair-naptár (ha a Google Flights-ablak hiányzik)
        if not any((a["oda"], a["vissza"]) == (rn["oda"], rn["vissza"]) for a in ablakok):
            ablakok.append({"honnan": rn["honnan"], "oda": rn["oda"], "vissza": rn["vissza"],
                            "ar_fo_huf": rn["ar_fo_huf"], "legitarsasag": "Ryanair", "atszallas": 0,
                            "indul": rn.get("oda_indul", ""), "vissza_indul": rn.get("vissza_indul", ""),
                            "legitarsasag_link": rn.get("foglalas"), "foglalas": rn.get("foglalas")})
    ablakok.sort(key=lambda a: a["ar_fo_huf"])
    for a in ablakok:
        a["ar_osszes_huf"] = repulo_osszeg(a["ar_fo_huf"], u, a.get("legitarsasag") or "")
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
            "megtakaritas_osszes_huf": (a1["ar_fo_huf"] - s1["ar_fo_huf"]) * u["ules"],
            "megjegyzes": f"A(z) {s1['honnan']} repülőtérre jutás ideje és költsége NINCS benne — azt add hozzá, "
                          f"mielőtt ajánlod."}
    if kulonleges(u):     # 12-07 este: család, társaság, csoport — a Booking csoportos keresője (javasolt egység)
        sz = await szallasok_csoport(hely, a1["oda"], a1["vissza"], u, min_ertekeles)
    else:
        sz = await szallasok(hely, a1["oda"], a1["vissza"], felnott, min_ertekeles, 0, 4, szintek=True)
    if sz.get("szintek"):
        # 12-07: árszintenként (takarékos, közép, kényelmes), nem csak a legolcsóbbak
        jeloltek = [j for lista in sz["szintek"].values() for j in lista]
    else:
        jeloltek = (sz.get("foglalhato") or []) + sorted(sz.get("nem_ellenorizheto") or [],
                                                          key=lambda j: j["trivago_ar_huf"])
        jeloltek = jeloltek[:UT_ARBITRAZS_DB]
    def _arb(j):
        if j.get("forras") == "booking" and (u["szobak"] > 1 or u["fo"] > 8 or (j.get("egyseg_db") or 1) > 1):
            # több egység (szobák, „2× …”): a piaci ár más összeállításra szólna — a Booking csoportára marad
            return asyncio.sleep(0, result={})
        return arbitrazs_szallas(j["nev"], a1["oda"], a1["vissza"], felnott, piacok or SZELES_SZALLAS_PIACOK,
                                 trivago_id=j.get("trivago_id"), **kul)
    arb = await asyncio.gather(*(_arb(j) for j in jeloltek))
    ej_szam = max(1, (dt.date.fromisoformat(a1["vissza"]) - dt.date.fromisoformat(a1["oda"])).days)
    csomagok = []
    for j, ab in zip(jeloltek, arb):
        e = j.get("booking_ellenorzes") or {}
        arak = []
        if e.get("booking_ar_huf"):
            arak.append({"hol": "Booking.com (ellenőrizve)", "ar_huf": e["booking_ar_huf"], "link": e.get("booking"),
                         "feltetelek": [x for x in (e.get("ellatas"), e.get("lemondas")) if x]})
        if j.get("forras") == "booking" and e.get("booking_ar_huf"):
            # a Booking csoportára szóló ár a mérce: a piaci ár ennek felénél kisebb → más egység vagy létszám
            ab = {**ab, "piacok": [x for x in ab.get("piacok") or [] if not x.get("legolcsobb") or
                                   x["legolcsobb"]["ar_huf"] >= CSOPORT_PIAC_GYANUS * e["booking_ar_huf"]]}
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
        if j.get("forras") == "booking":
            hu_p = next((x for x in ab.get("piacok") or [] if x.get("piac") == "HU" and x.get("legolcsobb")), None)
            if hu_p:
                arak.append({"hol": f"{hu_p['legolcsobb'].get('elado')} (Trivago, magyar piac)",
                             "ar_huf": hu_p["legolcsobb"]["ar_huf"], "link": hu_p["legolcsobb"].get("link"),
                             "feltetelek": hu_p["legolcsobb"].get("feltetelek") or []})
        else:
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
            # 12-07 este: család, csoport — a Booking létszámra javasolt egysége, ágyak, gyerek, kiságy, akadálymentesség
            **{k: j[k] for k in ("javaslat", "reszletek", "agyak", "gyerek_info", "kisagy", "akadalymentes",
                                 "becsles") if j.get(k)},
            # a tartalék (Trivago → Booking) úton a kiságy a Booking-ellenőrzésben jön
            **({"kisagy": e["kisagy"]} if not j.get("kisagy") and e.get("kisagy") else {}),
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
    # kiságy-igénynél az ajánlás az igazoltan kiságyas szállás (12-07 este, élő próba: a legjobb ár/érték egy
    # apartman volt, amelynek oldalán nem állt kiságy-szabály)
    kiagyas = [c for c in csomagok if (c.get("kisagy") or {}).get("allapot") == "kérhető"] if u["kisagy"] else []
    ae_legjobb = max(kiagyas or csomagok, key=lambda c: c["ar_ertek"]) if csomagok else None
    tud = tudnivalok(u, a1.get("legitarsasag") or "")
    return {"muvelet": "ut", "hova": hova, "hely": hely, "tol": _datum(tol), "ig": _datum(ig), "felnott": felnott,
            "min_ej": int(min_ej), "max_ej": int(max_ej),
            **({"utazok": u, "utazok_szoveg": utazok_szoveg(u)} if kulonleges(u) or u["csecsemo"] else {}),
            **({"tudnivalok": tud} if tud else {}),
            **({k: sz[k] for k in ("kiesett_kisagy_nelkul", "becsles", "csoportos_kereso") if sz.get(k)}),
            **({"szallas_hiba": sz["hiba"]} if sz.get("hiba") else {}),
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
                          "LÉTSZÁM: ha `utazok_szoveg` áll (család, társaság, csoport), mondd ki, kinek szól az ár; "
                          "a repülő a fizetős ülésekre + csecsemődíj, a szállás a Booking létszámra JAVASOLT egysége "
                          "(`javaslat`, pl. „2× Háromágyas szoba” vagy villa), a `kisagy` és az `akadalymentes` a "
                          "szállás adata — mondd ki; a `tudnivalok` minden sorát add át. "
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


async def _mcp_hivas(url: str, eszkoz: str, args: dict, timeout: float = 90) -> dict:
    """Egy eszközhívás egy nyilvános (kulcs nélküli) MCP-szerveren, streamable http-n: initialize → initialized →
    tools/call. → a `result` (`structuredContent`, `content`, `isError`); a JSON-RPC-hiba szövege `_hiba`-ként.
    (12-10: a Trivago mellett a Ferryhopper is ezen megy.)"""
    import httpx
    fej = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

    def _json(t: str) -> dict:
        if t.startswith("event") or t.startswith("data:"):
            t = "\n".join(s[5:] for s in t.splitlines() if s.startswith("data:"))
        return json.loads(t) if t.strip() else {}
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, headers=fej, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "claus-bridge", "version": "1.0"}}})
        sid = r.headers.get("mcp-session-id")
        fej2 = {**fej, **({"mcp-session-id": sid} if sid else {})}
        await c.post(url, headers=fej2, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        r = await c.post(url, headers=fej2, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                  "params": {"name": eszkoz, "arguments": args}})
    d = _json(r.text)
    res = d.get("result") or {}
    if d.get("error"):
        res = {**res, "_hiba": str((d["error"] or {}).get("message") if isinstance(d["error"], dict) else d["error"])}
    return res


async def _trivago_hiv(args: dict) -> dict:
    """Egy Trivago-keresés a nyilvános MCP-n (kulcs nélkül): a `structuredContent` (accommodations + deals)."""
    res = await _mcp_hivas(TRIVAGO_URL, "trivago-accommodation-search", args)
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
                            trivago_id: str | None = None, utazok: dict | None = None) -> dict:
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
                                 "rooms": 1, "currency": "HUF", "language": _trivago_nyelv(piac), "country": piac,
                                 **_trivago_letszam(utazok)})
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

def _wizz_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott=1) -> str:
    """A Wizz Air járatválasztója dátummal és létszámmal (élőben kipróbálva 12-07: BUD–ATH ápr. 6.): felnőtt / gyerek /
    csecsemő (`felnott` szám, vagy az utazók)."""
    p = legi_utasok(felnott, "wizz")
    return (f"https://wizzair.com/hu-hu/booking/select-flight/{honnan}/{hova}/{oda}/{vissza or 'null'}/"
            f"{p['felnott']}/{p['gyerek']}/{p['csecsemo']}/null")


def _easyjet_url(honnan: str, hova: str, oda: str, vissza: str = "", felnott=1) -> str:
    """Az easyJet járatválasztója dátummal és létszámmal (élőben kipróbálva 12-07: a `deeplink` a járatválasztóra visz)."""
    p = legi_utasok(felnott, "easyjet")
    return "https://www.easyjet.com/deeplink?" + urlencode({"lang": "HU", "dep": honnan, "dest": hova, "dd": oda,
                                                             "rd": vissza or "", "apax": p["felnott"],
                                                             "cpax": p["gyerek"], "ipax": p["csecsemo"]})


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


def legitarsasag_foglalas(legi: str, honnan: str, hova: str, oda: str, vissza: str = "", felnott=1) -> dict | None:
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


def _repulo_foglalas(a: dict | None, hova: str, felnott) -> None:
    """Az ablakra/csomagra a légitársaság foglalóoldala (`legitarsasag_link`, `foglalas_hol`) — idempotens. `felnott`
    szám, vagy az utazók (`utazok_norm`)."""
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
    if isinstance(r.get("utazok"), dict):           # 12-07 este: gyerekkel a foglalólink a teljes létszámmal
        n = r["utazok"]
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
        **({"utazok_szoveg": r["utazok_szoveg"]} if r.get("utazok_szoveg") else {}),
        **{k: c[k] for k in ("javaslat", "agyak", "gyerek_info", "kisagy", "akadalymentes", "becsles") if c.get(k)},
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


def _letszam_rovid(r: dict) -> str:
    """„2 főre” — gyerekkel „2 felnőtt + 2 gyerek” (a csecsemő is gyerek: ölben, csecsemődíjjal)."""
    u = r.get("utazok")
    if isinstance(u, dict) and u.get("gyerekek"):
        return f"{u['felnott']} felnőtt + {len(u['gyerekek'])} gyerek"
    return f"{r.get('felnott') or 2} főre"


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
                   f"{rep.get('legitarsasag')} · {rep.get('ar_osszes_huf')} Ft ({_letszam_rovid(r)}, oda-vissza)"),
        "repulo_foglalas": rep.get("foglalas_link"), "repulo_hol": rep.get("foglalas_hol"),
        "szallas_hol": a["szallas_foglalas"].get("hol"), "szallas_ar_huf": a["szallas_foglalas"].get("ar_huf"),
        "szallas_foglalas": a["szallas_foglalas"].get("link"),
        **{k: a[k] for k in ("javaslat", "kisagy", "akadalymentes") if a.get(k)},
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
                   felnott: int = 2, honnan="BUD", min_ertekeles: float = 8.5, forras: str = "ügynök",
                   utazok: dict | None = None) -> dict:
    t0 = asyncio.get_running_loop().time()
    sor = asyncio.Semaphore(OSSZEVET_PARHUZAM)

    async def egy(kod: str, hely: str) -> dict:
        async with sor:
            try:
                r = await ut(kod, hely, tol, ig, min_ej, max_ej, felnott, honnan, min_ertekeles,
                             **({"utazok": utazok} if kulonleges(utazok) else {}))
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
            **({"utazok_szoveg": utazok_szoveg(utazok), "tudnivalok": tudnivalok(utazok)}
               if kulonleges(utazok) else {}),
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


# ══ KÖRÚT: TÖBB ÁLLOMÁS, RÖGZÍTETT NAPOK, EGY HÍVÁSBAN (12-10, Faber #38) ═══════════════════════════════════════
# HOPSZ 2c657f1b23ff3f68 (12-10): az utazó ügynök ablakában a Kommandant egy öt állomásos körutat kért (rögzített oda- és
# visszaút, állomásonként megadott éjszakák, „repjegy és szállás”). Az `ut` EGY célra keres (egy repülőablak, egy hely
# szállása), így az ügynök a szállást városonként külön `szallasok`-kal, a repülőt több `repulo`-val kereste: a futás
# `utazas`-kerete (első kör: 12 hívás) elfogyott, egy állomás ára ellenőrizetlen maradt, két szállodára „nem kaptam
# árat”, és kabin-link sem készült („Nincs kabinlink … városonként kerestem”). Most EGY hívás: a repülő a rögzített
# napokra (oda-vissza, vagy nyitott pofa: más repülőtérről haza), állomásonként a szállás árszintenként, a Bookingon
# ellenőrizve (a nem foglalható kiesik, a szint következő jelöltje jön), a végösszeg, és a kabin kártyás nézete. Amit
# nem áraz (a földi út a repülőtér és az állomások között), azt állomáspáronként kimondja.
KORUT_MAX_ALLOMAS = 8
KORUT_MAX_EJ = 60
#: egyszerre ennyi állomás szállás-keresése (a böngésző-renderek közös sora, `PARHUZAM_RENDER`, úgyis korlátoz)
KORUT_PARHUZAM = 2
_KORUT_ELVALASZTO = re.compile(r"\s*(?:[,;\n]|→|->)\s*")
_KORUT_ALLOMAS = re.compile(r"^(?P<hely>.*?\S)\s*(?:[:=]\s*|\s+)(?P<ej>\d{1,3})\s*(?:éj(?:szaka)?\.?)?$", re.I)
_MASNAP = re.compile(r"\+(\d)")


def korut_allomasok(szakaszok) -> list[tuple[str, int | None]]:
    """„Mirissa:4, Kandy:2, Colombo” → [(hely, éjszaka | None)], sorrendben. Éjszaka nélkül legfeljebb egy állomás
    lehet: az kapja a maradékot a visszaútig. Hibás bemenetnél ValueError (kimondott ok)."""
    ki: list[tuple[str, int | None]] = []
    for t in _KORUT_ELVALASZTO.split(str(szakaszok or "").strip()):
        t = t.strip()
        if not t:
            continue
        m = _KORUT_ALLOMAS.match(t)
        hely, ej = (m["hely"].strip(" :="), int(m["ej"])) if m else (t, None)
        if not hely:
            raise ValueError(f"az állomásnak nincs neve: {t!r} (alak: \"Hely:éjszaka\")")
        if ej is not None and not 1 <= ej <= KORUT_MAX_EJ:
            raise ValueError(f"{hely}: az éjszakák száma 1–{KORUT_MAX_EJ} lehet ({ej})")
        ki.append((hely, ej))
    if not ki:
        raise ValueError("a `szakaszok` üres (alak: \"Hely:éjszaka, Hely:éjszaka, …\" — sorrendben)")
    if len(ki) > KORUT_MAX_ALLOMAS:
        raise ValueError(f"legfeljebb {KORUT_MAX_ALLOMAS} állomás lehet ({len(ki)} jött)")
    if sum(1 for _, n in ki if n is None) > 1:
        raise ValueError("éjszaka nélkül legfeljebb egy állomás lehet (az kapja a maradékot a visszaútig)")
    return ki


def korut_cel(szakaszok) -> str:
    """A körút rövid neve (az utazó ügynök nevéhez): „Firenze → Pisa”; hibás bemenetnél „körút”."""
    try:
        h = [x for x, _ in korut_allomasok(szakaszok)]
    except ValueError:
        return "körút"
    return h[0] if len(h) == 1 else f"{h[0]} → {h[-1]}"


def korut_beosztas(allomasok: list[tuple[str, int | None]], kezdo: str, vege: str = "") -> dict:
    """Az állomások napjai: az első éjszaka `kezdo`, az állomások egymás után. → {allomasok: [{hely, checkin,
    checkout, ej}], vege, fedezetlen_ej}. `vege` (a visszaút napja) nélkül a beosztás vége az utolsó checkout; vele a
    nyitott (éjszaka nélküli) állomás kapja a maradékot, különben a maradék fedezetlen éjszaka (pl. éjszakai
    visszaút). Ha nem fér bele: ValueError."""
    import datetime as dt
    d0 = dt.date.fromisoformat(_datum(kezdo))
    fix = sum(n for _, n in allomasok if n)
    nyitott = any(n is None for _, n in allomasok)
    if vege:
        d1 = dt.date.fromisoformat(_datum(vege))
        hely_ej = (d1 - d0).days
        if hely_ej < 1:
            raise ValueError(f"a visszaút ({d1.isoformat()}) az első éjszaka ({d0.isoformat()}) utáni nap legyen")
        if fix + (1 if nyitott else 0) > hely_ej:
            raise ValueError(f"az állomások {fix} éjszakája{' és a nyitott állomás' if nyitott else ''} nem fér bele a "
                             f"{d0.isoformat()} és {d1.isoformat()} közötti {hely_ej} éjszakába")
        marad = hely_ej - fix
    else:
        if nyitott:
            raise ValueError("az éjszaka nélküli állomáshoz kell a `vissza` (a visszaút napja)")
        marad = 0
    sorok, d = [], d0
    for hely, n in allomasok:
        ej = n or marad
        sorok.append({"hely": hely, "checkin": d.isoformat(), "checkout": (d + dt.timedelta(days=ej)).isoformat(),
                      "ej": ej})
        d += dt.timedelta(days=ej)
    return {"allomasok": sorok, "vege": vege and _datum(vege) or d.isoformat(),
            "fedezetlen_ej": 0 if nyitott else marad}


def _korut_jarat(r: dict, hova: str, oda: str, vissza: str, u: dict) -> dict | None:
    """A `repulo` válaszából a legolcsóbb járat a körúthoz: idő, légitársaság, ár a létszámra, foglalóoldal."""
    j = r.get("legolcsobb") if isinstance(r, dict) else None
    if not j:
        return None
    rt = next((x for x in r.get("repterenkent") or [] if any(y is j or y == j for y in x.get("jaratok") or [])), {})
    a = {"honnan": j.get("honnan") or rt.get("honnan"), "hova": hova, "oda": oda, "vissza": vissza,
         "legitarsasag": j.get("legitarsasag"), "ar_fo_huf": int(j["ar_fo_huf"]), "indul": j.get("indul") or "",
         "erkezik": j.get("erkezik") or "", "atszallas": j.get("atszallas"), "menetido": j.get("menetido") or "",
         "foglalas": j.get("forras") or rt.get("forras"),
         "ar_osszes_huf": repulo_osszeg(j["ar_fo_huf"], u, j.get("legitarsasag") or "", 2 if vissza else 1)}
    _repulo_foglalas(a, hova, u if kulonleges(u) else u["felnott"])
    return a


async def _korut_repulo(honnan, hova: str, oda: str, vissza: str, vissza_honnan: str, u: dict) -> dict:
    """A körút repülője. Ugyanarra a repülőtérre: egy oda-vissza keresés. Nyitott pofa (`vissza_honnan` más): két
    egyirányú jegy — a visszaút oda, ahonnan a legolcsóbb odaút indult. → {repulo | None, hiba?}."""
    n = u["felnott"]
    if not vissza_honnan or vissza_honnan == hova:
        r = await repulo(honnan, hova, oda, vissza, n)
        a = _korut_jarat(r, hova, oda, vissza, u)
        return {"repulo": a, **({"google_flights": r["google_flights"]} if r.get("google_flights") else {}),
                **({} if a else {"hiba": f"a {oda} → {vissza} oda-vissza útra ({hova}) nem jött járat"})}
    r1 = await repulo(honnan, hova, oda, "", n)
    a1 = _korut_jarat(r1, hova, oda, "", u)
    if not a1:
        return {"repulo": None, "hiba": f"a {oda}-i odaútra ({hova}) nem jött járat"}
    haza = a1["honnan"] or str(honnan).split(",")[0].strip().upper()
    r2 = await repulo(vissza_honnan, haza, vissza, "", n)
    a2 = _korut_jarat(r2, haza, vissza, "", u)
    if not a2:
        return {"repulo": {**a1, "nyitott": True, "vissza_honnan": vissza_honnan},
                "hiba": f"a {vissza}-i visszaútra ({vissza_honnan} → {haza}) nem jött járat"}
    legi = a1["legitarsasag"] if a1["legitarsasag"] == a2["legitarsasag"] else \
        f"{a1['legitarsasag']} / {a2['legitarsasag']}"
    return {"repulo": {
        "nyitott": True, "honnan": a1["honnan"], "hova": hova, "vissza_honnan": vissza_honnan, "oda": oda,
        "vissza": vissza, "legitarsasag": legi, "indul": a1["indul"], "erkezik": a1["erkezik"],
        "vissza_indul": a2["indul"], "atszallas": max(int(a1.get("atszallas") or 0), int(a2.get("atszallas") or 0)),
        "menetido": a1["menetido"], "ar_fo_huf": a1["ar_fo_huf"] + a2["ar_fo_huf"],
        "ar_osszes_huf": a1["ar_osszes_huf"] + a2["ar_osszes_huf"],
        "foglalas": a1.get("foglalas"), "legitarsasag_link": a1.get("legitarsasag_link"),
        "foglalas_hol": a1.get("foglalas_hol"),
        "vissza_foglalas": a2.get("legitarsasag_link") or a2.get("foglalas"), "vissza_foglalas_hol": a2.get("foglalas_hol"),
        "oda_jarat": a1, "vissza_jarat": a2}}


def _allomas_ajanlat(j: dict, ej: int) -> dict:
    """Egy szállás-jelölt a körút állomásán: a Bookingon ellenőrzött végösszeg, különben a Trivago ára (kimondva)."""
    e = j.get("booking_ellenorzes") or {}
    ell = e.get("allapot") == "foglalhato" and bool(e.get("booking_ar_huf"))
    if ell:
        ar, hol, link = int(e["booking_ar_huf"]), "Booking.com (ellenőrizve)", e.get("booking")
        felt = [x for x in (e.get("ellatas"), e.get("lemondas")) if x]
    else:
        ar, link = int(j.get("trivago_ar_huf") or 0), j.get("trivago_link") or e.get("booking")
        hol = f"{j.get('trivago_elado') or 'Trivago'} (Trivago, a Bookingon nem ellenőrizve)"
        felt = list(j.get("trivago_feltetelek") or [])
    return {"szallas": j.get("nev"), "szint": j.get("szint"), "ertekeles": j.get("ertekeles"),
            "ertekelesek_szama": j.get("ertekelesek_szama"), "csillag": j.get("csillag"), "fekves": j.get("fekves"),
            "kep": j.get("kep"), "ar_huf": ar, "ej_ar_huf": round(ar / max(1, int(ej or 1))), "hol": hol, "link": link,
            "feltetelek": felt, "booking_foglalhato": ell, **({"trivago_id": j["trivago_id"]} if j.get("trivago_id") else {}),
            "ar_ertek": ar_ertek(j.get("ertekeles") or 0, j.get("ertekelesek_szama") or 0, ar, ej,
                                 tav_km=tavolsag_km(j.get("fekves"))),
            **{k: j[k] for k in ("javaslat", "agyak", "gyerek_info", "kisagy", "akadalymentes", "becsles") if j.get(k)}}


def _jobb(c: dict) -> tuple:
    """Az ajánlás sorrendje: előbb a Bookingon ellenőrzött, azon belül az ár/érték."""
    return (bool(c.get("booking_foglalhato")), c.get("ar_ertek") or 0)


def korut_allomas(a: dict, sz: dict) -> dict:
    """Egy állomás eredménye a szállás-keresésből (`szallasok` szintekkel, vagy `szallasok_csoport`): az ajánlott
    szállás (a Bookingon ellenőrzöttek közül a legjobb ár/érték; ha ilyen nincs, a legjobb, kimondva), és
    szintenként a legjobb. Tiszta függvény."""
    jel = [_allomas_ajanlat(j, a["ej"]) for lista in (sz.get("szintek") or {}).values() for j in lista or []]
    jel = [c for c in jel if c["ar_huf"] > 0]
    ki = {**a}
    if not jel:
        ki["hiba"] = sz.get("hiba") or f"{a['hely']}: erre a {a['ej']} éjszakára nem jött jól értékelt szállás"
        return ki
    aj = max(jel, key=_jobb)
    ki["ajanlott"] = aj
    if not aj["booking_foglalhato"]:
        ki["figyelem"] = "a Bookingon egyik jelölt sem volt ellenőrizhető: az ár a Trivagóé, a foglalási oldal dönt"
    szintek = {}
    for nev in SZINT_NEV.values():
        lista = [c for c in jel if c.get("szint") == nev]
        if lista:
            szintek[nev] = max(lista, key=_jobb)
    ki["szintek"] = szintek
    if sz.get("kiesett_nem_foglalhato"):
        ki["kiesett_nem_foglalhato"] = list(sz["kiesett_nem_foglalhato"])
    return ki


# 12-10 este, a Kommandant: „a koncepció szerint kimértük, hogy az utazó ügynök VPN-próbán keresztül más országokból is
# keressen szállásárakat” — az `ut` ezt csinálta (20 piac), a #38-as `korut` nem: a Srí Lanka-i körút szállásai csak a
# Bookingon és a magyar Trivagón voltak. Most állomásonként az ajánlott és a szintek legjobbja is ALAP_SZALLAS_PIACOK
# piacán (10 ország; a 20-as széles sor öt állomásnál ~600 Trivago-hívás lenne), és ahol egy ország piaca olcsóbb, az ár,
# az eladó és a link onnan jön — a Booking/Trivago ára `eredeti_*`-ként mellette marad.
KORUT_PIACOK = ALAP_SZALLAS_PIACOK
KORUT_PIAC_PARHUZAM = 2          # ennyi szálloda egyszerre (szállodánként a piacok párhuzamosan, a Trivago-sor 6-os)


def _piaci_legjobb(ab: dict) -> dict | None:
    """A legolcsóbb piac, adóval mutatott áron (az amerikai/kanadai ár adó nélküli lehet: csak ha nincs más)."""
    sorok = [x for x in (ab or {}).get("piacok") or [] if x.get("legolcsobb")]
    adoval = [x for x in sorok if x["piac"] not in ADO_NELKULI_PIAC]
    return min(adoval or sorok, key=lambda x: x["legolcsobb"]["ar_huf"], default=None)


def korut_piac_alkalmaz(c: dict, ab: dict, ej: int) -> dict:
    """Egy állomás-ajánlat a piaci árral: `piac_arak` mindig; ha egy ország piacán olcsóbb, az ár, az eladó és a link
    onnan, a régi `eredeti_ar_huf` / `eredeti_hol` / `eredeti_link`, a különbség `piac_megtakaritas_huf`. Tiszta."""
    if not c or not (ab or {}).get("piacok"):
        return c
    ki = {**c, "piac_arak": _piac_arak(ab)}
    lp = _piaci_legjobb(ab)
    if lp and int(lp["legolcsobb"]["ar_huf"]) < int(c.get("ar_huf") or 0):
        d, uj = lp["legolcsobb"], int(lp["legolcsobb"]["ar_huf"])
        ki.update(eredeti_ar_huf=c["ar_huf"], eredeti_hol=c.get("hol"), eredeti_link=c.get("link"), ar_huf=uj,
                  ej_ar_huf=round(uj / max(1, int(ej or 1))), hol=f"{d.get('elado') or 'Trivago'} — {lp['piac']} piac "
                  f"(Trivago)", link=d.get("link") or c.get("link"), feltetelek=d.get("feltetelek") or c.get("feltetelek"),
                  piac=lp["piac"], piac_megtakaritas_huf=int(c["ar_huf"]) - uj,
                  ar_ertek=ar_ertek(c.get("ertekeles") or 0, c.get("ertekelesek_szama") or 0, uj, ej,
                                    tav_km=tavolsag_km(c.get("fekves"))))
        if lp["piac"] in ADO_NELKULI_PIAC:
            ki["figyelem"] = ADO_NELKULI_PIAC[lp["piac"]]
    return ki


async def korut_piacok(allomasok: list[dict], u: dict, piacok=None) -> list[dict]:
    """Állomásonként az ajánlott és a szintek legjobbja több ország piacán (szállodánként egyszer). Több szoba vagy 8 fő
    fölött nem (a piaci ár más összeállításra szólna — mint az `ut`-ban)."""
    if int(u.get("szobak") or 0) > 1 or int(u.get("fo") or 0) > 8:
        return allomasok
    jeloltek: dict[tuple, tuple] = {}
    for i, a in enumerate(allomasok):
        for c in [a.get("ajanlott")] + list((a.get("szintek") or {}).values()):
            if c and c.get("szallas"):
                jeloltek.setdefault((i, c["szallas"]), (a["checkin"], a["checkout"], c.get("trivago_id")))
    sor = asyncio.Semaphore(KORUT_PIAC_PARHUZAM)
    kul = {"utazok": u} if kulonleges(u) else {}

    async def egy(kulcs, adat):
        async with sor:
            try:
                return kulcs, await arbitrazs_szallas(kulcs[1], adat[0], adat[1], u["felnott"], piacok or KORUT_PIACOK,
                                                      trivago_id=adat[2], **kul)
            except Exception as e:  # noqa: BLE001 — a piaci ár hiánya ne vigye el a körutat
                logger.warning("utazas korut piac %s: %s", kulcs[1], e)
                return kulcs, {}
    ab = dict(await asyncio.gather(*(egy(k, v) for k, v in jeloltek.items())))
    ki = []
    for i, a in enumerate(allomasok):
        if a.get("ajanlott"):
            a = {**a, "ajanlott": korut_piac_alkalmaz(a["ajanlott"], ab.get((i, a["ajanlott"]["szallas"])), a["ej"]),
                 "szintek": {n: korut_piac_alkalmaz(c, ab.get((i, c.get("szallas"))), a["ej"])
                             for n, c in (a.get("szintek") or {}).items()}}
        ki.append(a)
    return ki


def repter_varos(iata: str) -> str:
    """Az IATA-repülőtér városa (airportsdata), a földi úthoz; ismeretlennél üres."""
    try:
        import unnep
        v = str((unnep._reptarak().get(str(iata or "").upper()) or {}).get("city") or "")
        v = re.split(r"[/(,]", v)[0].strip()                # „Toulouse/Blagnac” → „Toulouse”
        return re.sub(r"\s+Island$", "", v)                  # 12-10: „Santorini Island” → „Santorini” (komp, állomás)
    except Exception:  # noqa: BLE001
        return ""


# ══ KOMP (12-10/11): SZIGETRŐL SZIGETRE ══════════════════════════════════════════════════════════════════════════
# A Kommandant (12-10): „a többlehetőséges, és több helyen levő szállás repjegy, island hopping ferryvel, és
# programlehetőségek ajánlata is benne lehetne.” A Kombo (vonat, busz) a szigeteket nem ismeri. A Ferryhopper nyilvános
# MCP-je (kulcs nélkül, ~1 mp) a nap menetrendjét adja: indulás, érkezés, társaság, hajó, ülőhely-ár fejenként (EUR), és
# az indulásra szóló foglalási linket. A keresője helynevet vár; ahol a sziget nevére az „(ALL PORTS)” csoportot adja,
# arra 0 indulás jön (12-10 élő próba: „Hvar” → 0, „Hvar town” / „Stari Grad” → 2; „Naples” → 0, „Beverello” → 8;
# „Brac” → 0, „Supetar” → 4) — ilyenkor a kikötők neveivel próbál újra.
FERRY_URL = "https://mcp.ferryhopper.com/mcp"
KOMP_TIMEOUT_S = 30
KOMP_PARHUZAM = 6
KOMP_PROBA_MAX = 6              # ennyi kikötő-név pár újrapróbája egy szakaszra
#: a repülőtér és a kikötő közti út tartaléka percben: a repülő érkezése után ennyivel induljon a komp, a hazaút
#: gépe előtt ennyivel érkezzen (Athén: a reptér → Pireusz ~1 óra, beszállás 30 perccel előtte)
KOMP_REPTER_UTAN_PERC = 120
KOMP_REPTER_ELOTT_PERC = 150
#: oda-vissza jegynél a hazaút gépének órája nem látszik: a hazaút napján a komp úgy választ, mintha a gép ekkor indulna
KOMP_ISMERETLEN_GEP = "17:00"
#: az ajánlott indulás pontja fejenként EUR-ban: ár + óránként ennyi a hajón + az éjfél utáni érkezés büntetése (12-11
#: élő próba: a 11 €-val olcsóbb, 10,5 órás, 01:20-kor Szantorinira érő hajó jött a 8 órás nappali helyett)
KOMP_ORA_EUR = 8
KOMP_EJFEL_EUR = 30
KOMP_GYORSTAR_S = 30 * 60
#: sziget / város → a kompkikötők neve, ahogy a Ferryhopper keresője ismeri (a csoportnév helyett)
KOMP_KIKOTO = {
    "hvar": ("Hvar town", "Stari Grad", "Jelsa"), "brac": ("Supetar", "Bol", "Milna"),
    "naples": ("Beverello", "Calata Porta di Massa"), "napoli": ("Beverello", "Calata Porta di Massa"),
    "korcula": ("Korcula", "Vela Luka"), "santorini": ("Thira", "Santorini"), "thira": ("Thira",),
    "athens": ("Piraeus", "Rafina", "Lavrio"), "athen": ("Piraeus", "Rafina"), "mykonos": ("Mykonos",),
    "crete": ("Heraklion", "Chania", "Souda"), "kreta": ("Heraklion", "Chania", "Souda"),
    "elba": ("Portoferraio",), "capri": ("Capri",), "ischia": ("Ischia", "Casamicciola", "Forio"),
}
_KOMP_TAR: dict = {}
_FH_KIKOTOK: dict = {}
_KOMP_SOR: dict = {}


def _komp_kulcs(s: str) -> str:
    """A hely összevetési kulcsa: ékezet, kis-nagybetű és az „Island” / „town” / „port” utótag nélkül."""
    return re.sub(r"-(island|town|port)$", "", kombo_slug(s).lower())


def _komp_cegnev(s: str) -> str:
    """„BLUE STAR FERRIES” → „Blue Star Ferries”, „TP LINE” → „TP Line” (a rövid rövidítés marad)."""
    s = str(s or "").strip()
    return " ".join(w if len(w) <= 3 else w.capitalize() for w in s.split()) if s.isupper() else s


def _komp_ido(s: str):
    """„2027-05-20T07:25:00Z” → datetime. A Ferryhopper a HELYI időt adja „Z”-vel (a Pireusz 07:25-ös Blue Star
    menetrend szerinti helyi idő), ezért időzóna nélkül kezeljük."""
    try:
        return datetime.fromisoformat(str(s).strip().rstrip("Z")[:19])
    except ValueError:
        return None


def komp_opciok(leg: dict, fo: int, arf: dict) -> list[dict]:
    """Egy keresett szakasz indulásai: idő, menetidő, társaság, hajó, átszállás, a legolcsóbb ülőhely ára fejenként
    (EUR) és a létszámra (Ft). Tiszta függvény."""
    ki = []
    for o in (leg or {}).get("options") or []:
        seg = o.get("segments") or []
        if not seg:
            continue
        t0, t1 = _komp_ido(seg[0].get("departureDateTime")), _komp_ido(seg[-1].get("arrivalDateTime"))
        centek = []
        for s in seg:
            arak = [int((a.get("expectedPrice") or {}).get("totalPriceInCents") or 0) for a in s.get("accommodations") or []]
            arak = [x for x in arak if x > 0]
            centek.append(min(arak) if arak else None)
        ar_eur = round(sum(centek) / 100, 2) if centek and all(c is not None for c in centek) else None
        fo_huf = forintban(ar_eur, "EUR", arf) if ar_eur else None
        tars = []
        for s in seg:
            n = _komp_cegnev((s.get("marketingCompany") or s.get("ownerCompany") or {}).get("name"))
            if n and n not in tars:
                tars.append(n)
        ki.append({"id": o.get("id"), "indul": t0.strftime("%H:%M") if t0 else "",
                   "erkezik": (t1.strftime("%H:%M") + (f"+{(t1.date() - t0.date()).days}"
                                                        if t0 and t1 and t1.date() > t0.date() else "")) if t1 else "",
                   "menetido_perc": int((t1 - t0).total_seconds() // 60) if t0 and t1 else None,
                   "tarsasag": " + ".join(tars), "hajo": ((seg[0].get("vessel") or {}).get("name") or "").title(),
                   "atszallas": len(seg) - 1,
                   "kikoto": f"{(seg[0].get('departurePort') or {}).get('name', '')} → "
                             f"{(seg[-1].get('arrivalPort') or {}).get('name', '')}".title(),
                   "ar_fo_eur": ar_eur,
                   **({"ar_fo_huf": fo_huf, "ar_osszes_huf": fo_huf * max(1, int(fo))} if fo_huf else {})})
    return sorted(ki, key=lambda x: x["indul"])


def _perc(hhmm: str) -> int | None:
    m = re.match(r"(\d{1,2}):(\d{2})", str(hhmm or ""))
    return int(m[1]) * 60 + int(m[2]) if m else None


def komp_pont(o: dict) -> float:
    """Egy indulás pontja (kisebb a jobb): ár/fő + a hajón töltött idő ára + az éjfél utáni érkezés büntetése."""
    ar = o["ar_fo_eur"] if o.get("ar_fo_eur") is not None else 1e6
    return ar + (o.get("menetido_perc") or 0) / 60 * KOMP_ORA_EUR + (KOMP_EJFEL_EUR if "+" in str(o.get("erkezik")) else 0)


def komp_valaszt(opciok: list[dict], utan: str = "", elott: str = "") -> dict:
    """Az ajánlott indulás: a legjobb pontú (ár + idő, az éjszakai érkezés büntetve), ami a repülőhöz fér — `utan`: a repülő érkezése
    (a komp ennél `KOMP_REPTER_UTAN_PERC`-cel később induljon), `elott`: a hazaút gépének indulása (a komp ennél
    `KOMP_REPTER_ELOTT_PERC`-cel előbb érkezzen, aznap). → {ajanlott, leggyorsabb?, kiesett}. Tiszta függvény."""
    u, e = _perc(utan), _perc(elott)

    def jo(o):
        i, er = _perc(o["indul"]), _perc(o["erkezik"])
        if u is not None and (i is None or i < u + KOMP_REPTER_UTAN_PERC):
            return False
        if e is not None and (er is None or "+" in o["erkezik"] or er > e - KOMP_REPTER_ELOTT_PERC):
            return False
        return True
    jok = [o for o in opciok if jo(o)]
    if not jok:
        return {"ajanlott": None, "kiesett": len(opciok)}
    aj = min(jok, key=lambda o: (komp_pont(o), o["indul"]))
    gy = min(jok, key=lambda o: (o.get("menetido_perc") or 1e9, o.get("ar_fo_eur") or 1e9))
    return {"ajanlott": aj, **({"leggyorsabb": gy} if gy is not aj and (gy.get("menetido_perc") or 0) <
                               (aj.get("menetido_perc") or 0) else {}), "kiesett": len(opciok) - len(jok)}


def _komp_sor() -> asyncio.Semaphore:
    """A Ferryhopper-hívások közös sora (a változatok sok párt kérdeznek egyszerre; a szerver korlátoz)."""
    loop = asyncio.get_running_loop()
    if _KOMP_SOR.get("loop") is not loop:
        _KOMP_SOR.update(loop=loop, sem=asyncio.Semaphore(KOMP_PARHUZAM))
    return _KOMP_SOR["sem"]


async def _komp_kereses(honnan: str, hova: str, nap: str) -> dict:
    """Egy szakasz a Ferryhopperen: {leg} (a kikötőkkel és az indulásokkal) vagy {hiba, kod}. Sosem dob."""
    try:
        async with _komp_sor():
            res = await _mcp_hivas(FERRY_URL, "search_ferry_trips", {"legs": [
                {"departureLocation": honnan, "arrivalLocation": hova, "departureDate": nap}]}, timeout=KOMP_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        return {"hiba": f"a Ferryhopper nem válaszolt ({type(e).__name__})", "kod": "HALOZAT"}
    sc = res.get("structuredContent") or {}
    if res.get("isError") or sc.get("error") or res.get("_hiba"):
        err = sc.get("error") if isinstance(sc.get("error"), dict) else {}
        szoveg = err.get("message") or res.get("_hiba") or " ".join(
            str(x.get("text") or "") for x in res.get("content") or [])
        return {"hiba": str(szoveg)[:200] or "ismeretlen hiba", "kod": str(err.get("code") or "")}
    legs = sc.get("legs") or []
    return {"leg": legs[0]} if legs else {"hiba": "a Ferryhopper üres választ adott", "kod": ""}


async def _fh_kikotok() -> list[dict]:
    """A Ferryhopper kikötőlistája (~1500 név, ország), a folyamat élete alatt egyszer lekérve; hibánál []."""
    if "lista" not in _FH_KIKOTOK:
        try:
            res = await _mcp_hivas(FERRY_URL, "get_ports", {}, timeout=KOMP_TIMEOUT_S)
            _FH_KIKOTOK["lista"] = list((res.get("structuredContent") or {}).get("ports") or [])
        except Exception as e:  # noqa: BLE001
            logger.info("utazas komp: a kikötőlista nem jött (%s)", type(e).__name__)
            return []
    return _FH_KIKOTOK["lista"]


def komp_nevek(hely: str, kikotok: list[dict] | None = None) -> list[str]:
    """A hely próbálható nevei sorrendben: maga, a `KOMP_KIKOTO` kikötői, a kikötőlista „X (HELY)” nevei (pl. „VIRA
    PIER (HVAR)”), végül „hely town”. Tiszta függvény."""
    k = _komp_kulcs(hely)
    ki = [str(hely)] + list(KOMP_KIKOTO.get(k, ()))
    for p in kikotok or []:
        n = str(p.get("name") or "")
        m = re.search(r"\(([^)]+)\)$", n)
        if m and "ALL PORTS" not in n and _komp_kulcs(m[1]) == k:
            ki.append(n.title())
    if not re.search(r"\b(town|port)$", str(hely), re.I):
        ki.append(f"{hely} town")
    egyedi = []
    for n in ki:
        if n.lower() not in [x.lower() for x in egyedi]:
            egyedi.append(n)
    return egyedi


async def _komp_proba(honnan: str, hova: str, nap: str) -> tuple[dict, str, str]:
    """A szakasz keresése; ha az indulás nélküli válasz csoportnévre („(ALL PORTS)”) vagy ismeretlen helyre jött, a
    kikötők neveivel újra. → (az eredmény, a működő honnan, hova)."""
    elso = await _komp_kereses(honnan, hova, nap)
    if (elso.get("leg") or {}).get("options"):
        return elso, honnan, hova
    if elso.get("kod") == "HALOZAT":
        return elso, honnan, hova
    if not elso.get("leg"):
        # nincs útvonal a felismert helyek között (pl. szárazföld): csak az ismert kikötő-nevekkel próbál újra, hogy
        # a szárazföldi pár (Toulouse → Narbonne) egy hívás maradjon
        hs = [honnan] + list(KOMP_KIKOTO.get(_komp_kulcs(honnan), ()))
        cs = [hova] + list(KOMP_KIKOTO.get(_komp_kulcs(hova), ()))
    else:
        kikotok = await _fh_kikotok()
        hs, cs = komp_nevek(honnan, kikotok), komp_nevek(hova, kikotok)
    parok = [(a, b) for a in hs for b in cs if (a, b) != (honnan, hova)][:KOMP_PROBA_MAX]
    if not parok:
        return elso, honnan, hova
    eredm = await asyncio.gather(*(_komp_kereses(a, b, nap) for a, b in parok))
    for (a, b), r in zip(parok, eredm):
        if (r.get("leg") or {}).get("options"):
            return r, a, b
    # van útvonal (a kikötők ismertek), csak aznap nincs indulás — ez a pontosabb hiány
    for (a, b), r in zip([(honnan, hova)] + parok, [elso] + list(eredm)):
        if r.get("leg") and "ALL PORTS" not in json.dumps(r["leg"].get("departurePort")) + \
                json.dumps(r["leg"].get("arrivalPort")):
            return r, a, b
    return elso, honnan, hova


async def _komp_link(opcio_id: str, fo: int) -> str:
    """Az indulásra szóló Ferryhopper-foglalási link a létszámmal; hibánál ""."""
    try:
        async with _komp_sor():
            res = await _mcp_hivas(FERRY_URL, "get_booking_link", {"tripIds": [opcio_id]}, timeout=KOMP_TIMEOUT_S)
    except Exception:  # noqa: BLE001
        return ""
    link = str((res.get("structuredContent") or {}).get("deepLink") or "")
    if not link.startswith("https://"):
        m = re.search(r"https://www\.ferryhopper\.com/\S+", " ".join(str(x.get("text") or "")
                                                                   for x in res.get("content") or []))
        link = m.group(0) if m else ""
    return re.sub(r"([?&]passengers=)\d+", lambda m: f"{m.group(1)}{max(1, int(fo))}", link)


def _komp_kereso_link(leg: dict | None, nap: str, fo: int) -> str:
    """A nap összes indulása a Ferryhopperen (ha az egyes indulás linkje nem jött)."""
    d, a = ((leg or {}).get("departurePort") or {}).get("code"), ((leg or {}).get("arrivalPort") or {}).get("code")
    if not (d and a):
        return ""
    return (f"https://www.ferryhopper.com/en/booking/results?itinerary={d},{a}&dates={nap.replace('-', '')}"
            f"&passengers={max(1, int(fo))}&vehicles=0&pets=0")


async def komp(honnan: str, hova: str, nap: str, felnott: int = 1, utan: str = "", elott: str = "") -> dict:
    """Komp két kikötő / sziget között egy napra (Ferryhopper, nyilvános MCP, kulcs nélkül): a nap indulásai, az
    ajánlott (a legolcsóbb, ami a repülőhöz fér: `utan` = a gép érkezése, `elott` = a hazaút gépének indulása,
    „ÓÓ:PP”), ár fejenként és a létszámra, menetidő, társaság, dátumos foglalási link. Ha nincs: kimondott hiány
    (nincs útvonal / aznap nincs indulás — a szomszéd napok indulásával). Sosem dob hálózati hibára."""
    nap = _datum(nap)
    fo = max(1, int(felnott or 1))
    kulcs = (_komp_kulcs(honnan), _komp_kulcs(hova), nap, fo, utan, elott)
    tar = _KOMP_TAR.get(kulcs)
    if tar and time.time() - tar[0] < KOMP_GYORSTAR_S:
        return json.loads(json.dumps(tar[1]))
    ki: dict = {"muvelet": "komp", "honnan": str(honnan), "hova": str(hova), "nap": nap, "felnott": fo,
                "lekerdezve": _most(), "forras_neve": "Ferryhopper"}
    r, h, c = await _komp_proba(str(honnan), str(hova), nap)
    leg = r.get("leg")
    if leg and not leg.get("options"):
        # 12-11 élő próba: „Athens → Piraeus” → „CRETE (ALL PORTS) → PIRAEUS”, 0 indulás — a csoportnév vagy az
        # azonos kikötő nem valódi útvonal (a repülőtér → kikötő út szárazföldi)
        dp, ap = leg.get("departurePort") or {}, leg.get("arrivalPort") or {}
        if "ALL PORTS" in f"{dp.get('name')} {ap.get('name')}" or (dp.get("code") and dp.get("code") == ap.get("code")):
            r, leg = {"hiba": f"a kikötők nem azonosíthatók ({dp.get('name')} → {ap.get('name')}), indulás nincs"}, None
    arf = await arfolyamok(("EUR",)) if leg and leg.get("options") else {}
    opc = komp_opciok(leg, fo, arf) if leg else []
    if leg:
        ki["kikoto"] = f"{(leg.get('departurePort') or {}).get('name', '')} → " \
                       f"{(leg.get('arrivalPort') or {}).get('name', '')}".title()
    if opc:
        v = komp_valaszt(opc, utan, elott)
        ki.update(indulasok_szama=len(opc), indulasok=[{k: o[k] for k in o if k != "id"} for o in opc[:8]],
                  arfolyam=f"MNB {arf.get('_datum') or ''}".strip())
        ki["foglalas"] = _komp_kereso_link(leg, nap, fo)
        if v["ajanlott"]:
            aj = dict(v["ajanlott"])
            aj["foglalas"] = await _komp_link(aj.pop("id"), fo) or ki["foglalas"]
            ki["ajanlott"] = aj
            if v.get("leggyorsabb"):
                ki["leggyorsabb"] = {k: v["leggyorsabb"][k] for k in v["leggyorsabb"] if k != "id"}
        else:
            ido = (f"a repülő {utan}-kor érkezik" if utan else "") + \
                  (f"{', ' if utan else ''}a hazaút gépe {elott}-kor indul" if elott else "")
            ki["hiba"] = (f"{h} → {c} ({nap}): a nap {len(opc)} kompja közül egyik sem fér a repülőhöz ({ido}; "
                          f"tartalék: érkezés után {KOMP_REPTER_UTAN_PERC}, indulás előtt {KOMP_REPTER_ELOTT_PERC} "
                          f"perc) — egy éjszaka a repülőtér városában kell, vagy más nap")
    elif leg:
        ki["hiba"] = f"{h} → {c}: {nap}-én nincs kompindulás (a Ferryhopper menetrendjében)"
        szomszed = []
        import datetime as dt
        for d in (-1, 1):
            n2 = (dt.date.fromisoformat(nap) + dt.timedelta(days=d)).isoformat()
            r2 = await _komp_kereses(h, c, n2)
            db = len((r2.get("leg") or {}).get("options") or [])
            if db:
                szomszed.append({"nap": n2, "indulasok_szama": db})
        if szomszed:
            ki["mas_nap"] = szomszed
            ki["hiba"] += " — van: " + ", ".join(f"{x['nap']} ({x['indulasok_szama']} indulás)" for x in szomszed)
    else:
        ki["hiba"] = (f"a Ferryhopper nem ismer kompot {honnan} → {hova} között ({r.get('hiba') or 'nincs útvonal'})"
                      f" — ha szárazföldi út, a `vonat` (Kombo) adhatja")
    if h != str(honnan) or c != str(hova):
        ki["kereses_nevvel"] = f"{h} → {c}"
    ki["megjegyzes"] = ("KOMP (Ferryhopper): a nap menetrendje; az ár a legolcsóbb ülőhely fejenként (fedélzet / "
                        "ülés, a kabin drágább), felnőttre — a gyerek- és járműjegy a foglaláskor dől el. Az "
                        "`ajanlott` foglalási linkje erre az indulásra szól.")
    if leg is not None or ki.get("ajanlott"):
        _KOMP_TAR[kulcs] = (time.time(), json.loads(json.dumps(ki)))
    return ki


def komp_szakasz(k: dict) -> dict:
    """A `komp` eredménye a körút földi szakaszaként (a `foldi_ut` sora, mint a vonaté). Tiszta függvény."""
    aj = k.get("ajanlott") or {}
    return {"honnan": k["honnan"], "hova": k["hova"], "nap": k["nap"], "mod": "komp",
            "ar_osszes_huf": aj.get("ar_osszes_huf"), "ar_fo_eur": aj.get("ar_fo_eur"),
            "ar_forras": f"a {k['nap']}-i menetrend legolcsóbb ülőhelye (Ferryhopper)",
            "menetido_perc": aj.get("menetido_perc"), "tarsasagok": [aj["tarsasag"]] if aj.get("tarsasag") else [],
            "indul": aj.get("indul"), "erkezik": aj.get("erkezik"), "kikoto": k.get("kikoto") or aj.get("kikoto"),
            "foglalas": aj.get("foglalas") or k.get("foglalas"), "indulasok_szama": k.get("indulasok_szama"),
            **({"leggyorsabb": {x: k["leggyorsabb"][x] for x in ("indul", "erkezik", "menetido_perc", "tarsasag",
                                                                  "ar_fo_eur") if x in k["leggyorsabb"]}}
               if k.get("leggyorsabb") else {})}


# ══ PROGRAMOK (12-10/11): ÁLLOMÁSONKÉNT 3 ÉLMÉNY ═════════════════════════════════════════════════════════════════
# A GetYourGuide keresője dátummal és létszámmal (az aznap elérhető élmények, értékeléssel, „-tól” árral) — sima http-n
# 403, ezért az Echolot Engine http-útján jön (~30 mp, a kulcs 2 kérést enged egyszerre: a Google Flights sorában áll).
# A lap két elrendezésben jön (A/B): a régiben a `__INITIAL_STATE__` kártyái, az újban a `data-part` jelölésű kártyák.
# Ha nem jön (vagy kevés), a Civitatis városoldala pótolja (sima http, a lapba írt schema.org-lista; 10-es skála).
PROGRAM_DB = 3
PROGRAM_TIMEOUT_S = 60
GYG_ALAP = "https://www.getyourguide.com"
GYG_KERESO = GYG_ALAP + "/s/?q={q}&date_from={tol}&date_to={ig}&adults={fo}"
CIVITATIS_OLDAL = "https://www.civitatis.com/en/{slug}/"
#: az értékelés súlyozása (5-ös skála): kevés értékelésnél az átlag felé húz (Bayes)
PROGRAM_ATLAG, PROGRAM_SULY = 4.3, 20


def _gyg_ar(s: str) -> float | None:
    m = re.search(r"([\d][\d.,]*)", str(s or "").replace(" ", "").replace("\xa0", ""))
    if not m:
        return None
    t = m.group(1)
    t = t.replace(",", "") if re.search(r",\d{3}(?!\d)", t) else t.replace(",", ".")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


def gyg_kartyak(html: str) -> list[dict]:
    """A GetYourGuide találati lapjának kártyái (mindkét elrendezés): név, értékelés (5-ös skála), értékelések száma,
    „-tól” ár fejenként (EUR), időtartam, link. Tiszta függvény."""
    import html as H
    h = html or ""
    ki: list[dict] = []
    i = h.find("window.__INITIAL_STATE__")
    if i >= 0:
        j, k = h.find("=", i), h.find("</script>", i)
        try:
            d = json.loads(h[j + 1:k].strip().rstrip(";"))
        except ValueError:
            d = None
        lat: dict = {}

        def jar(o):
            if isinstance(o, dict):
                c = o.get("activity_card")
                if isinstance(c, dict) and c.get("id") and c.get("title"):
                    lat.setdefault(c["id"], c)
                for v in o.values():
                    jar(v)
            elif isinstance(o, list):
                for v in o:
                    jar(v)
        jar(d)
        for c in lat.values():
            rs, p = c.get("review_statistics") or {}, c.get("price") or {}
            ki.append({"nev": str(c["title"]).strip(), "ertekeles": round(float(rs["rating"]), 1) if rs.get("rating") else None,
                       "ertekelesek_szama": int(rs.get("quantity") or 0),
                       "ar_fo_eur": float(p["starting_price"]) if p.get("starting_price") and
                       str(p.get("currency") or "EUR") == "EUR" else None,
                       "ar_egyseg": "fő" if p.get("price_category") in (None, "individual") else "csoport",
                       "idotartam": next((a.get("label") for a in c.get("attributes") or []
                                          if a.get("type") == "duration"), None),
                       "elerheto": (c.get("availability") or {}).get("message"),
                       "link": GYG_ALAP + str(c.get("url") or ""), "forras": "GetYourGuide"})
    if ki:
        return ki

    def szoveg(s):
        return H.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()
    for b in re.split(r'(?=<a [^>]*href="/[^"]*-t\d+/)', h)[1:]:
        if 'data-part="title"' not in b[:6000]:
            continue
        url = re.match(r'<a [^>]*href="([^"]+)"', b).group(1)

        def resz(nev):
            m = re.search(r'data-part="%s"[^>]*>(.*?)(?=<[a-z]+ [^>]*data-part="|</a>)' % nev, b[:8000], re.S)
            return szoveg(m.group(1)) if m else ""
        cim = resz("title")
        if not cim:
            continue
        r = re.match(r"([\d.]+)\s*\(([\d,.\s]+)\)", resz("rating"))
        ki.append({"nev": cim, "ertekeles": float(r[1]) if r else None,
                   "ertekelesek_szama": int(re.sub(r"\D", "", r[2]) or 0) if r else 0,
                   "ar_fo_eur": _gyg_ar(resz("price")) if "€" in resz("price") else None, "ar_egyseg": "fő",
                   "idotartam": resz("attributes").split("•")[0].strip() or None,
                   "link": GYG_ALAP + H.unescape(url).split("?")[0], "forras": "GetYourGuide"})
    egyedi: dict = {}
    for x in ki:
        egyedi.setdefault(x["link"], x)
    return list(egyedi.values())


def civitatis_kartyak(html: str) -> list[dict]:
    """A Civitatis városoldalának schema.org-listája (név, 10-es értékelés → 5-ös skála, ár EUR, link); a
    biztosítás és a más városba vivő ajánlat kimarad. Tiszta függvény."""
    import html as H
    ki = []
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html or "", re.S):
        s = m.group(1).strip()
        if '"ItemList"' not in s:
            continue
        try:
            d = json.loads(re.sub(r",\s*([}\]])", r"\1", s), strict=False)
        except ValueError:
            continue
        for it in (d.get("itemListElement") or []) if isinstance(d, dict) else []:
            x = (it or {}).get("item") or {}
            url = str(x.get("url") or "")
            if not x.get("name") or "/general/" in url:
                continue
            r, o = x.get("aggregateRating") or {}, x.get("offers") or {}
            try:
                ert = round(float(r["ratingValue"]) * 5 / float(r.get("bestRating") or 10), 1) if r.get("ratingValue") else None
                ar = float(o["price"]) if o.get("price") not in (None, "") and str(o.get("priceCurrency") or "EUR") == "EUR" else None
            except (TypeError, ValueError):
                ert, ar = None, None
            ki.append({"nev": H.unescape(str(x["name"])).strip(), "ertekeles": ert,
                       "ertekelesek_szama": int(float(r.get("reviewCount") or 0)), "ar_fo_eur": ar,
                       "ar_egyseg": "fő", "link": url, "forras": "Civitatis"})
    return ki


def _program_cim(x: dict) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(x.get("nev") or "").lower())
                   if not unicodedata.combining(c))


def program_helyi(x: dict, hely: str) -> bool:
    """A program a helyen van-e: a hely a címben vagy a GetYourGuide-link helyszínében („/naxos-l145614/…”), a
    Civitatis-ajánlat a hely oldalán; és a cím nem „From <másik hely>:”. (12-11 élő próba: Hvarra a „From Split: … Vis
    & Hvar” túra jött elsőnek; Korčulára a GetYourGuide keresője portói és dublini ajánlatot is adott.) Tiszta."""
    k = _komp_kulcs(hely).replace("-", " ")
    if not k:
        return True
    cim = _program_cim(x)
    m = re.match(r"\s*from ([^:]+):", cim)
    if m and k not in re.sub(r"[^a-z0-9]+", " ", m.group(1)):
        return False
    u = urlsplit(str(x.get("link") or ""))
    resz = [p for p in u.path.split("/") if p]
    if u.netloc.endswith("civitatis.com"):
        return len(resz) >= 2 and resz[1].replace("-", " ") == k
    hol = re.sub(r"-l\d+$", "", resz[0]).replace("-", " ") if resz else ""
    return k in re.sub(r"[^a-z0-9]+", " ", cim) or k in hol


def program_kapcsolodo(x: dict, hely: str) -> bool:
    """Máshonnan induló, de a helyet érintő túra („From Split: … Hvar …”) — pótlásnak jó. Tiszta függvény."""
    k = _komp_kulcs(hely).replace("-", " ")
    return bool(k) and k in re.sub(r"[^a-z0-9]+", " ", _program_cim(x))


def program_valaszt(kartyak: list[dict], db: int = PROGRAM_DB, hely: str = "") -> list[dict]:
    """A legjobb `db` program: értékeléssel, a súlyozott értékelés (kevés értékelésnél az átlag felé húzva) szerint,
    a helyben levők elöl (`hely`); névismétlés nélkül. Tiszta függvény."""
    def pont(x):
        v, r = int(x.get("ertekelesek_szama") or 0), float(x.get("ertekeles") or 0)
        return (not program_helyi(x, hely) if hely else False,
                -(r * v + PROGRAM_ATLAG * PROGRAM_SULY) / (v + PROGRAM_SULY))
    jo = sorted((x for x in kartyak if x.get("ertekeles") and x.get("ertekelesek_szama")), key=pont)
    ki, szavak = [], []
    for x in jo:
        # 12-11 élő próba: Szantorinin a „Flying Dress Photoshoot …” kétszer jött, más címmel — a majdnem azonos
        # cím (legalább 3 hosszabb szó, és azok 60%-a közös) ismétlésnek számít
        w = {t for t in re.findall(r"\w+", x["nev"].lower()) if len(t) >= 4}
        if any(len(w & y) >= 3 and len(w & y) / min(len(w), len(y)) >= 0.6 for y in szavak) or \
                any(x["nev"].lower() == y["nev"].lower() for y in ki):
            continue
        szavak.append(w)
        ki.append(x)
        if len(ki) >= db:
            break
    return ki


async def _engine_html(url: str) -> tuple[str, str]:
    """Egy lap HTML-je az Echolot Engine http-útján (a Google Flights sorában: a kulcs 2 kérést enged) → (html, ok)."""
    try:
        import engine_client as E
        if not E.enabled():
            return "", "az Engine nincs bekötve"
        async with _gf_engine_sor():
            for varj in (0.0, *GF_ENGINE_UJRA_S):
                if varj:
                    await asyncio.sleep(varj)
                d = await asyncio.wait_for(E.hivas("scrape", {"url": url, "formats": ["rawHtml"],
                                                              "onlyMainContent": False}, max_chars=3_000_000),
                                           PROGRAM_TIMEOUT_S)
                if not (isinstance(d, dict) and GF_ENGINE_FOGLALT.search(str(d.get("error") or ""))):
                    break
        if not isinstance(d, dict) or d.get("error"):
            return "", f"Engine-hiba: {(d or {}).get('error') if isinstance(d, dict) else '?'}"
        return str((d.get("data") or {}).get("rawHtml") or ""), ""
    except Exception as e:  # noqa: BLE001
        return "", f"Engine: {type(e).__name__}"


async def _civitatis_html(hely: str) -> str:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True,
                                     headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}) as c:
            r = await c.get(CIVITATIS_OLDAL.format(slug=kombo_slug(hely).lower()))
        return r.text if r.status_code == 200 else ""
    except Exception:  # noqa: BLE001
        return ""


def programok_link(hely: str, tol: str, ig: str, fo: int) -> str:
    """A GetYourGuide keresője a helyre, a napokra és a létszámra (a Kommandant innen választhat többet is)."""
    from urllib.parse import quote
    return GYG_KERESO.format(q=quote(str(hely)), tol=tol, ig=ig, fo=max(1, int(fo)))


async def programok(hely: str, tol: str, ig: str = "", felnott: int = 2, db: int = PROGRAM_DB) -> dict:
    """Egy hely legjobb programjai a napokra (`tol`–`ig`, a tartózkodás napjai) és a létszámra: név, értékelés,
    értékelések száma, ár fejenként és a létszámra, időtartam, link. GetYourGuide (Engine), ha kevés: Civitatis.
    Ha egyik sem ad: kimondott hiány, a dátumos keresőlinkkel. Sosem dob hálózati hibára."""
    tol = _datum(tol)
    ig = _datum(ig) if ig else tol
    fo = max(1, int(felnott or 1))
    kereso = programok_link(hely, tol, ig, fo)
    (gyg_html, gyg_ok), civ_html = await asyncio.gather(_engine_html(kereso), _civitatis_html(hely))
    gyg, civ = gyg_kartyak(gyg_html), civitatis_kartyak(civ_html)
    valasztott = [x for x in program_valaszt(gyg, db, hely) if program_helyi(x, hely)]
    if len(valasztott) < db:            # pótlás: a Civitatis helyi ajánlatai, végül a máshonnan induló túrák
        valasztott += [x for x in program_valaszt(civ, db, hely) if program_helyi(x, hely) and x["nev"].lower() not in
                       {y["nev"].lower() for y in valasztott}][:db - len(valasztott)]
    if len(valasztott) < db:
        valasztott += [{**x, "mashonnan": True} for x in program_valaszt(gyg + civ, db * 3, hely)
                       if not program_helyi(x, hely) and program_kapcsolodo(x, hely)][:db - len(valasztott)]
    arf = await arfolyamok(("EUR",)) if any(x.get("ar_fo_eur") for x in valasztott) else {}
    for x in valasztott:
        if x.get("ar_fo_eur"):
            h = forintban(x["ar_fo_eur"], "EUR", arf)
            if h:
                x["ar_fo_huf"] = h
                x["ar_osszes_huf"] = h * (fo if x.get("ar_egyseg") == "fő" else 1)
        if x["forras"] == "GetYourGuide":
            x["link"] = f"{x['link']}?date_from={tol}&date_to={ig}&adults={fo}"
    ki = {"muvelet": "programok", "hely": str(hely), "tol": tol, "ig": ig, "felnott": fo, "programok": valasztott,
          "kereses": kereso, "lekerdezve": _most(),
          "forras": " + ".join(dict.fromkeys(x["forras"] for x in valasztott)) or None}
    if not valasztott:
        ki["hiba"] = (f"{hely}: nem jött értékelt program (GetYourGuide: {gyg_ok or f'{len(gyg)} kártya'}; "
                      f"Civitatis: {len(civ)} ajánlat) — a `kereses` link a napokra és a létszámra szól")
    elif len(valasztott) < db:
        ki["megjegyzes_hiany"] = f"csak {len(valasztott)} értékelt program jött ({hely})"
    ki["megjegyzes"] = ("PROGRAMOK: az ár „-tól”, fejenként (felnőtt; a gyerekár és a csoportár a foglaláskor dől el); "
                        "a `mashonnan` program máshonnan indul (csak pótlás, kevés helyi ajánlatnál); "
                        "az értékelés 5-ös skálán (a Civitatis 10-esét átszámolva). A végösszegben NINCS benne — "
                        "választható. A link a napokra és a létszámra szól; semmit nem foglaltál.")
    return ki


async def korut_programok(allomasok: list[dict], u: dict) -> list[dict]:
    """Állomásonként a programok (a tartózkodás napjaira) → állomásonként {programok, programok_link,
    programok_forras?, programok_hiba?}, a sorrendben. Sosem dob."""
    import datetime as dt
    fo = int((u or {}).get("felnott") or 2)

    async def egy(a: dict) -> dict:
        tol = a.get("checkin")
        try:
            ig = (dt.date.fromisoformat(a["checkout"]) - dt.timedelta(days=1)).isoformat() \
                if int(a.get("ej") or 0) > 1 else tol
            p = await programok(a["hely"], tol, ig, fo)
        except Exception as e:  # noqa: BLE001
            return {"programok": [], "programok_hiba": f"{type(e).__name__}: {str(e)[:120]}"}
        return {"programok": p["programok"], "programok_link": p["kereses"],
                **({"programok_forras": p["forras"]} if p.get("forras") else {}),
                **({"programok_hiba": p["hiba"]} if p.get("hiba") else {})}
    return list(await asyncio.gather(*(egy(a) for a in allomasok)))


def hely_azonos(a: str, b: str) -> bool:
    """Ugyanaz a hely-e (a földi szakasz ilyenkor nincs): ékezet, kis-nagybetű és az „Island” utótag nélkül."""
    def k(s):
        return re.sub(r"-island$", "", kombo_slug(s).lower())
    return bool(a and b) and k(a) == k(b)


def _erkezes_nap(rep: dict | None) -> str:
    """A repülő érkezésének napja (az odaút napja + a „+1” jelölés)."""
    rep = rep or {}
    j = rep.get("oda_jarat") or rep
    if not rep.get("oda"):
        return ""
    import datetime as dt
    m = _MASNAP.search(str(j.get("erkezik") or ""))
    return (dt.date.fromisoformat(_datum(rep["oda"])) + dt.timedelta(days=int(m[1]) if m else 0)).isoformat()


def foldi_szakaszok(helyek: list[dict], erk: str, haza: str, rep: dict | None = None) -> list[dict]:
    """A körút földi szakaszai sorrendben: {honnan, hova, nap, utan?, elott?}. Az első (a repülőtér városából) az
    érkezés napján a gép után (`utan`: az érkezés órája), az utolsó (a hazaút repülőterére) a hazaút napján a gép
    előtt (`elott`: az indulás órája) — ezt a komp választása nézi. Ugyanaz a hely: nincs szakasz. Tiszta."""
    if not helyek:
        return []
    rep = rep or {}
    sorok = ([{"honnan": erk, "hova": helyek[0]["hely"], "nap": helyek[0]["checkin"], "elso": True}] if erk else []) + \
        [{"honnan": x["hely"], "hova": y["hely"], "nap": x["checkout"]} for x, y in zip(helyek, helyek[1:])] + \
        ([{"honnan": helyek[-1]["hely"], "hova": haza, "nap": helyek[-1]["checkout"], "utolso": True}] if haza else [])
    ki = []
    for s in sorok:
        if hely_azonos(s["honnan"], s["hova"]):
            continue
        if s.pop("elso", False):
            if rep.get("erkezik") and s["nap"] == _erkezes_nap(rep):
                s["utan"] = str((rep.get("oda_jarat") or rep).get("erkezik"))[:5]
            elif not rep.get("erkezik") and rep.get("indul") and s["nap"] == rep.get("oda"):
                # 12-11 élő próba: a Ryanair saját árkeresője érkezés nélkül adta a járatot, és a 07:25-ös komp jött
                # a 14:10-kor induló géphez — a komp legalább a gép indulása után induljon, `figyelem`-mel
                s["utan"] = str(rep["indul"])[:5]
                s["gep_erkezes_ismeretlen"] = True
        if s.pop("utolso", False) and s["nap"] == rep.get("vissza"):
            ind = (rep.get("vissza_jarat") or {}).get("indul") or rep.get("vissza_indul")
            if ind:
                s["elott"] = str(ind)[:5]
            else:
                s["gep_ido_ismeretlen"] = True      # oda-vissza jegynél a hazaút órája itt nem látszik
        ki.append(s)
    return ki


async def korut_foldi(allomasok: list[dict], hova: str, vissza_honnan: str, felnott: int,
                      repulo: dict | None = None, utazok: dict | None = None) -> list[dict]:
    """A körút földi szakaszai (a repülőtér városa → első állomás, állomásról állomásra, utolsó → a hazaút repülőtere)
    vonattal / busszal (Kombo), és ahol a Kombo nem ismeri az útvonalat (sziget), KOMPPAL (Ferryhopper; 12-10); a nap
    az állomásváltás napja, az első és az utolsó komp a repülő órájához igazodik (`repulo`). Ahol nincs adat: `hiba`
    (mindkét út oka). Sosem dob."""
    helyek = [a for a in allomasok if a.get("hely")]
    if not helyek:
        return []
    szakasz = foldi_szakaszok(helyek, repter_varos(hova), repter_varos(vissza_honnan or hova), repulo)
    sor = asyncio.Semaphore(KORUT_PARHUZAM)
    komp_fo = int((utazok or {}).get("ules") or felnott or 1)

    async def _vonat(h: str, c: str, n: str) -> dict:
        try:
            return await vonat(h, c, n, felnott)
        except Exception as e:  # noqa: BLE001
            return {"hiba": f"{type(e).__name__}: {str(e)[:120]}"}

    async def _komp(s: dict) -> dict:
        try:
            if s.get("gep_ido_ismeretlen"):
                # a hazaút gépének órája nem látszik: a délután beérkező komp előnyben (mintha a gép 17:00-kor
                # indulna), ha ilyen nincs, a nap legolcsóbbja — mindkettő `figyelem`-mel
                k = await komp(s["honnan"], s["hova"], s["nap"], komp_fo, elott=KOMP_ISMERETLEN_GEP)
                if k.get("ajanlott") or not k.get("indulasok_szama"):
                    return k
            return await komp(s["honnan"], s["hova"], s["nap"], komp_fo, utan=s.get("utan", ""),
                              elott=s.get("elott", ""))
        except Exception as e:  # noqa: BLE001
            return {"hiba": f"{type(e).__name__}: {str(e)[:120]}"}

    async def egy(s):
        h, c, n = s["honnan"], s["hova"], s["nap"]
        async with sor:
            # 12-11: a vonat/busz (Kombo) és a komp (Ferryhopper, ~1 mp) egyszerre; a szárazföldi út az első, a komp
            # a sziget felé (ahol a Kombo nem ismeri), és ahol mindkettő megy, a komp a `masik`-ban
            v, k = await asyncio.gather(_vonat(h, c, n), _komp(s))
        if v.get("hiba"):
            if k.get("ajanlott"):
                ks = komp_szakasz(k)
                if s.get("gep_erkezes_ismeretlen"):
                    ks["figyelem"] = (f"a gép érkezése itt nem látszik (indul {s.get('utan')}): ez a komp "
                                      f"{ks.get('indul')}-kor indul — a gép érkezése után legalább "
                                      f"{KOMP_REPTER_UTAN_PERC // 60} óra kell a kikötőig; ha nem fér bele, egy "
                                      f"éjszaka {h} városában")
                if s.get("gep_ido_ismeretlen"):
                    ks["figyelem"] = (f"a hazaút gépének indulása itt nem látszik: ez a komp {ks.get('erkezik')}-kor ér "
                                      f"be — a gép előtt legalább {KOMP_REPTER_ELOTT_PERC // 60} és fél óra kell; ha "
                                      f"korábban indul, korábbi komp vagy egy éjszaka {c} városában kell")
                return ks
            # ha a Ferryhopper ismeri az útvonalat (kikötők), az ő hiánya a pontosabb (pl. aznap nincs indulás)
            if k.get("kikoto") and k.get("hiba"):
                return {"honnan": h, "hova": c, "nap": n, "hiba": k["hiba"], "vonat_hiba": v["hiba"]}
            return {"honnan": h, "hova": c, "nap": n, "hiba": v["hiba"],
                    **({"komp_hiba": k["hiba"]} if k.get("hiba") else {})}
        m = v.get(v.get("legolcsobb") or "") or v.get("vonat") or v.get("busz") or {}
        masik = {x: {kk: v[x][kk] for kk in ("ar_osszes_huf", "ar_fo_eur", "menetido_perc", "foglalas") if kk in v[x]}
                 for x in KOMBO_MOD if m and x != m.get("mod") and v.get(x)}
        if k.get("ajanlott"):
            ks = komp_szakasz(k)
            masik["komp"] = {kk: ks[kk] for kk in ("ar_osszes_huf", "ar_fo_eur", "menetido_perc", "indul", "foglalas")
                             if ks.get(kk) is not None}
        return {"honnan": h, "hova": c, "nap": n, "mod": m.get("mod"), "ar_osszes_huf": m.get("ar_osszes_huf"),
                "ar_fo_eur": m.get("ar_fo_eur"), "ar_forras": m.get("ar_forras"), "menetido_perc": m.get("menetido_perc"),
                "tarsasagok": m.get("tarsasagok"), "foglalas": m.get("foglalas"), **({"masik": masik} if masik else {})}
    return list(await asyncio.gather(*(egy(x) for x in szakasz)))


def korut_osszesit(repulo_ki: dict, allomasok: list[dict], hova: str, vissza_honnan: str = "") -> dict:
    """A körút végösszege és a kimondott hiányok: repülő + az ajánlott szállások; szintenként is (ha egy állomáson
    nincs az a szint, az ajánlott megy, és a sor `teljes`=False). A földi út állomáspáronként: nincs benne. Tiszta."""
    rep = (repulo_ki or {}).get("repulo")
    rep_ar = int((rep or {}).get("ar_osszes_huf") or 0)
    szallas = sum(int(a["ajanlott"]["ar_huf"]) for a in allomasok if a.get("ajanlott"))
    hianyok = []
    if (repulo_ki or {}).get("hiba"):
        hianyok.append(f"Repülő: {repulo_ki['hiba']}.")
    for a in allomasok:
        if a.get("hiba"):
            hianyok.append(f"Szállás, {a['hely']} ({a['checkin']} → {a['checkout']}): {a['hiba']}.")
        elif a.get("figyelem"):
            hianyok.append(f"Szállás, {a['hely']}: {a['figyelem']}.")
    szintenkent = {}
    for nev in SZINT_NEV.values():
        ossz, teljes = rep_ar, bool(rep) and not (repulo_ki or {}).get("hiba")
        for a in allomasok:
            c = (a.get("szintek") or {}).get(nev) or a.get("ajanlott")
            teljes = teljes and bool((a.get("szintek") or {}).get(nev))
            ossz += int(c["ar_huf"]) if c else 0
        szintenkent[nev] = {"osszesen_huf": ossz, "teljes": teljes}
    helyek = [a["hely"] for a in allomasok]
    nincs = ([f"földi út: {hova} repülőtér → {helyek[0]}"] if helyek else []) + \
        [f"földi út: {x} → {y}" for x, y in zip(helyek, helyek[1:])] + \
        ([f"földi út: {helyek[-1]} → {vissza_honnan or hova} repülőtér"] if helyek else []) + \
        ["a kabinbőrönd és a feladott poggyász (a repülő ára kis személyes táskával)",
         "a beutazási engedély vagy vízum, ha a célország kéri"]
    piac_m = sum(int(a["ajanlott"].get("piac_megtakaritas_huf") or 0) for a in allomasok if a.get("ajanlott"))
    return {"repulo_huf": rep_ar, "szallas_osszesen_huf": szallas, "osszesen_huf": rep_ar + szallas,
            **({"piac_megtakaritas_huf": piac_m} if piac_m else {}),
            "teljes": bool(rep) and not hianyok, "szintenkent_osszesen": szintenkent, "hianyok": hianyok,
            "nincs_benne": nincs}


def foldi_beepit(ossz: dict, foldi: list[dict], hova: str, vissza_honnan: str = "") -> dict:
    """A földi szakaszok (vonat, busz, komp) a körút összesítőjébe: `foldi_ut`, `foldi_ut_huf`,
    `osszesen_foldi_uttal_huf`; az árazott szakasz kikerül a `nincs_benne`-ből (ahol nincs adat, ott marad). Tiszta."""
    if not foldi:
        return ossz
    # 12-10 este: a földi szakasz, ahol a Kombo ismeri (becslés: a napé vagy a hónap átlaga), vagy komp jár (a nap
    # menetrendje) — a `nincs_benne`-ből kikerül; ahol nincs adat, ott marad, az okkal
    ossz["foldi_ut"] = foldi
    arazott = [f for f in foldi if f.get("ar_osszes_huf")]
    if arazott:
        ossz["foldi_ut_huf"] = sum(int(f["ar_osszes_huf"]) for f in arazott)
        ossz["osszesen_foldi_uttal_huf"] = ossz["osszesen_huf"] + ossz["foldi_ut_huf"]
        erk, haza = repter_varos(hova), repter_varos(vissza_honnan or hova)

        def _arazott(sor: str) -> bool:
            m = re.match(r"földi út: (.+?) → (.+)$", sor)
            if not m:
                return False
            h, c = m.group(1), m.group(2)
            h = erk if h.endswith("repülőtér") else h
            c = haza if c.endswith("repülőtér") else c
            return any(hely_azonos(h, f["honnan"]) and hely_azonos(c, f["hova"]) for f in arazott)
        ossz["nincs_benne"] = [x for x in ossz["nincs_benne"] if not _arazott(x)]
    return ossz


KORUT_MEGJEGYZES = (
    "KÖRÚT: a repülő (nap, óra, légitársaság, a foglalóoldal linkje), állomásonként az `ajanlott` szállás (értékelés, "
    "ár, link; a Booking-ár ellenőrzött végösszeg) és a `szintek` (takarékos, közép, kényelmes) legjobbja "
    "alternatívaként, az `osszesen_huf` végösszeg és a `szintenkent_osszesen`. A szállás ára a legolcsóbb ország "
    "piacáé (`piac`, `piac_arak`), ha az olcsóbb a Bookingnál; az `eredeti_ar_huf` a Booking/Trivago ára, a "
    "`piac_megtakaritas_huf` a különbség — mondd ki, melyik ország piacán, és hogy ott kell foglalni. A `foldi_ut` a "
    "földi szakaszok vonat-/buszára (Kombo; becslés, `ar_forras`) és KOMPJÁRA (`mod`=komp, Ferryhopper: a nap "
    "menetrendje, indulás, társaság, ár/fő, foglalási link; az első és az utolsó komp a repülő órájához igazodik), a "
    "`osszesen_foldi_uttal_huf` ezzel együtt; ahol nincs adat, a `nincs_benne` mondja; a szakasz `hiba` és `figyelem` "
    "sorát is mondd ki. Állomásonként a `programok` "
    "(3 élmény: értékelés, ár, dátumos link; a végösszegben NINCS benne, választható). A `hianyok` és a `nincs_benne` "
    "MINDEN sorát mondd ki. Semmit nem foglaltál: a linkek a foglalási oldalra visznek.")


async def korut(szakaszok, hova: str, oda: str, vissza: str = "", honnan="BUD", felnott: int = 2,
                min_ertekeles: float = 8.5, max_ar_ej: int = 0, szallas_tol: str = "", vissza_honnan: str = "",
                utazok: dict | None = None, programok_kell: bool = True, rep_ki: dict | None = None) -> dict:
    """Több állomásos körút EGY hívásban: a repülő a rögzített napokra, állomásonként a szállás árszintenként (a
    Bookingon ellenőrizve), a földi út és a komp, állomásonként 3 program, a végösszeg. `szallas_tol` üresen: az
    indulás napja — ha a járat másnap érkezik („+1”), az első éjszaka magától a következő nap (ha így is belefér).
    `rep_ki`: a már megkeresett repülő (a `szigetek` adja; ilyenkor nem keres újra)."""
    t0 = asyncio.get_running_loop().time()
    u = utazok if isinstance(utazok, dict) else utazok_norm(max(1, int(felnott or 2)))
    await csecsemo_dijak(u)
    hova, oda = str(hova).strip().upper(), _datum(oda)
    vissza = _datum(vissza) if vissza else ""
    vissza_honnan = str(vissza_honnan or "").strip().upper()
    if vissza_honnan and not re.fullmatch(r"[A-Z]{3}", vissza_honnan):
        raise ValueError(f"a `vissza_honnan` IATA-kód legyen ({vissza_honnan!r})")
    if not re.fullmatch(r"[A-Z]{3}", hova):
        raise ValueError(f"a `hova` az érkezési repülőtér IATA-kódja legyen ({hova!r})")
    allomasok = korut_allomasok(szakaszok)
    kezdo = _datum(szallas_tol) if szallas_tol else oda
    beo = korut_beosztas(allomasok, kezdo, vissza)          # a hibás bemenet itt, hálózat előtt derül ki
    if not vissza:
        vissza = beo["vege"]
    megjegyzesek = []

    async def repulo_biztos() -> dict:
        if rep_ki is not None:
            return rep_ki
        return await korut_repulo_biztos(honnan, hova, oda, vissza, vissza_honnan, u)
    rep_feladat = asyncio.ensure_future(repulo_biztos())
    if not szallas_tol:
        # a másnap érkező járat (pl. éjszakai, átszállással): az első éjszaka szállása fölösleges lenne
        uj, szoveg = masnap_kezdes(await rep_feladat, oda)
        if uj:
            try:
                beo = korut_beosztas(allomasok, uj, vissza)
                megjegyzesek.append(f"{szoveg}, ezért az első éjszaka {uj}-tól számol.")
            except ValueError as e:
                megjegyzesek.append(f"{szoveg}, de az állomások éjszakái csak {oda}-i kezdéssel férnek be ({e}): az "
                                    f"első állomás első éjszakája az érkezés előtti éjszaka.")
    # 12-10: állomásonként 3 program (GetYourGuide) — a szállás-kereséssel párhuzamosan
    prog_feladat = asyncio.ensure_future(korut_programok(beo["allomasok"], u)) if programok_kell else None
    sor = asyncio.Semaphore(KORUT_PARHUZAM)

    async def szallas_egy(a: dict) -> dict:
        async with sor:
            try:
                if kulonleges(u):
                    sz = await szallasok_csoport(a["hely"], a["checkin"], a["checkout"], u, min_ertekeles)
                else:
                    sz = await szallasok(a["hely"], a["checkin"], a["checkout"], u["felnott"], min_ertekeles,
                                         int(max_ar_ej or 0), 4, szintek=True)
            except Exception as e:  # noqa: BLE001 — egy állomás hibája ne vigye el a többit
                logger.warning("utazas korut %s: %s", a["hely"], e)
                return {**a, "hiba": f"a szállás-keresés hibát adott ({type(e).__name__}: {str(e)[:120]})"}
        return korut_allomas(a, sz)

    allomas_ki = list(await asyncio.gather(*(szallas_egy(a) for a in beo["allomasok"])))
    allomas_ki = await korut_piacok(allomas_ki, u)
    rep_eredm = await rep_feladat
    foldi = await korut_foldi(allomas_ki, hova, vissza_honnan, u["felnott"], rep_eredm.get("repulo"), u)
    if prog_feladat is not None:
        allomas_ki = [{**a, **p} for a, p in zip(allomas_ki, await prog_feladat)]
    ossz = foldi_beepit(korut_osszesit(rep_eredm, allomas_ki, hova, vissza_honnan), foldi, hova, vissza_honnan)
    if beo["fedezetlen_ej"]:
        utolso = allomas_ki[-1]["checkout"]
        ossz["hianyok"].append(f"{utolso} és {vissza} között {beo['fedezetlen_ej']} éjszakára nincs szállás (az "
                               f"állomások éjszakái ennyivel rövidebbek az útnál) — ha kell, add hozzá állomásként.")
    tud = tudnivalok(u, ((rep_eredm.get("repulo") or {}).get("legitarsasag") or ""))
    return {"muvelet": "korut", "hova": hova, "hely": " → ".join(a["hely"] for a in allomas_ki),
            "tol": oda, "ig": vissza, "felnott": u["felnott"], "honnan": str(honnan or "BUD"),
            **({"vissza_honnan": vissza_honnan} if vissza_honnan else {}),
            **({"utazok": u, "utazok_szoveg": utazok_szoveg(u)} if kulonleges(u) or u["csecsemo"] else {}),
            **({"tudnivalok": tud} if tud else {}),
            "lekerdezve": _most(), "ido_mp": round(asyncio.get_running_loop().time() - t0),
            "repulo": rep_eredm.get("repulo"), **({"google_flights": rep_eredm["google_flights"]}
                                                  if rep_eredm.get("google_flights") else {}),
            "allomasok": allomas_ki, **ossz,
            **({"megjegyzesek": megjegyzesek} if megjegyzesek else {}),
            "megjegyzes": KORUT_MEGJEGYZES}


async def korut_repulo_biztos(honnan, hova: str, oda: str, vissza: str, vissza_honnan: str, u: dict) -> dict:
    """A körút repülője; a hibája nem dob (az állomások szállása ettől még jön), hanem `hiba`."""
    try:
        return await _korut_repulo(honnan, hova, oda, vissza, vissza_honnan, u)
    except Exception as e:  # noqa: BLE001 — a repülő hibája ne vigye el az állomások szállását
        logger.warning("utazas korut repülő: %s", e)
        return {"repulo": None, "hiba": f"a repülő-keresés hibát adott ({type(e).__name__}: {str(e)[:120]})"}


def masnap_kezdes(rep_ki: dict, oda: str) -> tuple[str, str]:
    """Ha a járat N nappal később érkezik („+1”): (az új első éjszaka, a magyarázó mondat eleje); különben ("", "")."""
    import datetime as dt
    m = _MASNAP.search(str(((rep_ki.get("repulo") or {}).get("oda_jarat") or rep_ki.get("repulo") or {})
                           .get("erkezik") or ""))
    if not m:
        return "", ""
    uj = (dt.date.fromisoformat(_datum(oda)) + dt.timedelta(days=int(m[1]))).isoformat()
    return uj, f"A járat {int(m[1])} nappal később érkezik ({uj})"


# ══ VÁLTOZATOK (12-11): CSAK A HELYEK ÉS A HOSSZ — 2–3 SORREND / BEOSZTÁS ═════════════════════════════════════════
# A Kommandant (12-10): „a többlehetőséges, és több helyen levő szállás repjegy, island hopping ferryvel …”. Ha csak a
# helyeket és a teljes hosszt mondja („Paros, Naxos, Santorini, május 20–29”), a sorrendet és az éjszakákat az eszköz
# javasolja: a komp-hálózat (a Ferryhopper egy napi menetrendje párosával) adja a sorrendek pontját (komp ára + idő),
# a legjobb két sorrend és egy más beosztás lesz a 2–3 változat; a változat napjain a kompnak járnia kell (ha nem jár,
# egy éjszakát áttesz), és változatonként a teljes körút fut (a repülő egyszer, közösen; a programok helyenként
# egyszer). A sorrend a végösszeg szerint.
VALTOZAT_MIN_HELY, VALTOZAT_MAX_HELY = 2, 5
VALTOZAT_DB = 3
#: a sorrend pontja fejenként EUR-ban: a komp ára + óránként ennyi (a hajón töltött idő), a komp nélküli szakasz
#: (szárazföld vagy átszállás) büntetése — a szárazföldi utat a körút a Kombóval árazza
VALTOZAT_ORA_EUR = KOMP_ORA_EUR
VALTOZAT_NINCS_KOMP_EUR = 150


def valtozat_helyek(szakaszok) -> list[tuple[str, int | None]]:
    """„Paros, Naxos, Santorini” → [(hely, None), …]; „Naxos:4” rögzíti az éjszakákat. 2–5 hely, ismétlés nélkül;
    hibás bemenetnél ValueError (kimondott ok)."""
    ki: list[tuple[str, int | None]] = []
    for t in _KORUT_ELVALASZTO.split(str(szakaszok or "").strip()):
        t = t.strip()
        if not t:
            continue
        m = _KORUT_ALLOMAS.match(t)
        hely, ej = (m["hely"].strip(" :="), int(m["ej"])) if m else (t, None)
        if ej is not None and not 1 <= ej <= KORUT_MAX_EJ:
            raise ValueError(f"{hely}: az éjszakák száma 1–{KORUT_MAX_EJ} lehet ({ej})")
        if any(hely_azonos(hely, x) for x, _ in ki):
            raise ValueError(f"{hely} kétszer szerepel")
        ki.append((hely, ej))
    if not VALTOZAT_MIN_HELY <= len(ki) <= VALTOZAT_MAX_HELY:
        raise ValueError(f"a változatokhoz {VALTOZAT_MIN_HELY}–{VALTOZAT_MAX_HELY} hely kell ({len(ki)} jött; "
                         f"alak: \"Paros, Naxos, Santorini\")")
    return ki


def ej_beosztas(ejek: list[int | None], osszes: int, elol: bool = True) -> list[int]:
    """A szabad (None) helyek éjszakái egyenletesen, a maradék elöl (vagy hátul); a rögzített marad. ValueError, ha
    nem fér bele. Tiszta függvény."""
    fix = sum(e for e in ejek if e)
    szabad = [i for i, e in enumerate(ejek) if not e]
    marad = osszes - fix
    if marad < len(szabad) or (not szabad and marad < 0):
        raise ValueError(f"a {osszes} éjszakába nem fér bele: rögzítve {fix}, és {len(szabad)} helynek legalább 1-1 kell")
    ki = [int(e or 0) for e in ejek]
    if szabad:
        alap, mar = divmod(marad, len(szabad))
        for j, i in enumerate(szabad if elol else szabad[::-1]):
            ki[i] = alap + (1 if j < mar else 0)
    return ki


def _szomszed_beosztasok(ej: list[int], fix: list[bool]) -> list[list[int]]:
    """Egy éjszaka áttéve egyik szabad helyről a másikra (mindenhol legalább 1 marad). Tiszta függvény."""
    ki = []
    for i in range(len(ej)):
        for j in range(len(ej)):
            if i != j and not fix[i] and not fix[j] and ej[i] > 1:
                u = list(ej)
                u[i] -= 1
                u[j] += 1
                ki.append(u)
    return ki


def sorrend_pont(sorrend, lab: dict, erk: str, haza: str) -> tuple[float, int]:
    """A sorrend pontja fejenként EUR-ban (kisebb a jobb): a lánc szakaszain (a repülőtér városából az első helyre,
    helyről helyre, az utolsóról a hazaút repülőterére) a komp ára + az idő ára; a komp nélküli szakasz büntetéssel.
    → (pont, komp nélküli szakaszok száma). Tiszta függvény."""
    lanc = ([erk] if erk else []) + list(sorrend) + ([haza] if haza else [])
    p, hiany = 0.0, 0
    for a, b in zip(lanc, lanc[1:]):
        if hely_azonos(a, b):
            continue
        x = lab.get((a, b))
        if not x or x.get("ar_fo_eur") is None:
            p += VALTOZAT_NINCS_KOMP_EUR
            hiany += 1
            continue
        p += float(x["ar_fo_eur"]) + (x.get("menetido_perc") or 0) / 60 * VALTOZAT_ORA_EUR
    return round(p, 1), hiany


def valtozat_sorrendek(helyek: list[str], lab: dict, erk: str, haza: str) -> list[tuple[tuple[str, ...], float, int]]:
    """Minden sorrend pontozva, a legjobb elöl (egyenlőnél a megadott sorrend, utána a fordítottja). Tiszta."""
    from itertools import permutations
    sorok, alap, fordit = [], tuple(helyek), tuple(helyek[::-1])
    for n, p in enumerate(permutations(helyek)):
        pont, hiany = sorrend_pont(p, lab, erk, haza)
        sorok.append((p, pont, hiany, (0 if p == alap else 1 if p == fordit else 2, n)))
    sorok.sort(key=lambda x: (x[2], x[1], x[3]))
    return [(p, pont, hiany) for p, pont, hiany, _ in sorok]


async def komp_halo(helyek: list[str], erk: str, haza: str, nap: str, fo: int) -> dict:
    """A helyek közti (és a repülőtér városából / városába vivő) komp-összeköttetés egy napon, párosával: {(a, b):
    {ar_fo_eur, menetido_perc, indulasok, tarsasag}} — ahol nincs komp, nincs kulcs. Egy keresés páronként (a
    kikötő-név újrapróbával); a sorrendek pontozásához."""
    parok = [(a, b) for a in helyek for b in helyek if a != b]
    if erk:
        parok += [(erk, b) for b in helyek if not hely_azonos(erk, b)]
    if haza:
        parok += [(a, haza) for a in helyek if not hely_azonos(a, haza) and (a, haza) not in parok]
    arf = await arfolyamok(("EUR",))

    async def egy(a, b):
        r, _, _ = await _komp_proba(a, b, nap)
        o = komp_opciok(r.get("leg"), fo, arf) if r.get("leg") else []
        arazott = [x for x in o if x.get("ar_fo_eur") is not None]
        if not arazott:
            return None
        leg = min(arazott, key=lambda x: (x["ar_fo_eur"], x.get("menetido_perc") or 1e9))
        return {"ar_fo_eur": leg["ar_fo_eur"], "menetido_perc": min(x.get("menetido_perc") or 1e9 for x in arazott),
                "indulasok": len(o), "tarsasag": leg.get("tarsasag")}
    eredm = await asyncio.gather(*(egy(a, b) for a, b in parok))
    return {p: x for p, x in zip(parok, eredm) if x}


def varos_repter(hely: str) -> str:
    """A hely repülőtere (IATA), ha a városnak / szigetnek van (pl. „Santorini” → JTR); különben ""."""
    try:
        import unnep
        k = _komp_kulcs(hely)
        for kod, x in unnep._reptarak().items():
            v = re.sub(r"\s+Island$", "", re.split(r"[/(,]", str((x or {}).get("city") or ""))[0].strip())
            if v and _komp_kulcs(v) == k and re.fullmatch(r"[A-Z]{3}", str(kod)):
                return str(kod)
    except Exception:  # noqa: BLE001
        pass
    return ""


def _program_datum(link: str, tol: str, ig: str) -> str:
    """A program linkjének napjai egy másik változat napjaira."""
    link = re.sub(r"date_from=\d{4}-\d{2}-\d{2}", f"date_from={tol}", str(link or ""))
    return re.sub(r"date_to=\d{4}-\d{2}-\d{2}", f"date_to={ig}", link)


def programok_csatol(allomasok: list[dict], helyenkent: dict, fo: int) -> list[dict]:
    """A helyenként egyszer keresett programok a változat állomásaihoz, a változat napjaira írt linkekkel."""
    import datetime as dt
    ki = []
    for a in allomasok:
        p = next((v for k, v in helyenkent.items() if hely_azonos(k, a.get("hely") or "")), None)
        if p is None:
            ki.append(a)
            continue
        tol = a["checkin"]
        ig = (dt.date.fromisoformat(a["checkout"]) - dt.timedelta(days=1)).isoformat() if int(a.get("ej") or 0) > 1 \
            else tol
        ki.append({**a, "programok": [{**x, "link": _program_datum(x.get("link"), tol, ig)}
                                      for x in p.get("programok") or []],
                   "programok_link": programok_link(a["hely"], tol, ig, fo),
                   **{k: p[k] for k in ("programok_forras", "programok_hiba") if p.get(k)}})
    return ki


VALTOZAT_MEGJEGYZES = (
    "VÁLTOZATOK: a helyek 2–3 sorrendje / éjszaka-beosztása, mindegyik teljes körútként (`korut`: repülő — közös —, "
    "állomásonként szállás, a földi út és a KOMP a nap menetrendjéből, állomásonként 3 program), a végösszeg szerint "
    "rendezve (`osszesen_foldi_uttal_huf`: a komppal / vonattal együtt; a programok nincsenek benne). A `miert` mondja, "
    "miben más; a `komp_halo` a helyek közti kompok egy napon (ár/fő, menetidő, indulások). Mondd ki változatonként: "
    "sorrend és éjszakák, végösszeg, a kompok (nap, óra, társaság, ár, link), az ajánlott szállások, a programok; a "
    "`hianyok` és a `nincs_benne` minden sorát; a `tippek`-et. Semmit nem foglaltál.")


async def valtozatok(szakaszok, hova: str, oda: str, vissza: str, honnan="BUD", felnott: int = 2,
                     min_ertekeles: float = 8.5, max_ar_ej: int = 0, vissza_honnan: str = "",
                     utazok: dict | None = None, db: int = VALTOZAT_DB) -> dict:
    """Csak a helyek és a teljes hossz (`oda`–`vissza`) → 2–3 sorrend / beosztás teljes körútként, végösszeggel."""
    import datetime as dt
    t0 = asyncio.get_running_loop().time()
    u = utazok if isinstance(utazok, dict) else utazok_norm(max(1, int(felnott or 2)))
    await csecsemo_dijak(u)
    hova, oda, vissza = str(hova).strip().upper(), _datum(oda), _datum(vissza)
    vissza_honnan = str(vissza_honnan or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", hova):
        raise ValueError(f"a `hova` az érkezési repülőtér IATA-kódja legyen ({hova!r})")
    if vissza_honnan and not re.fullmatch(r"[A-Z]{3}", vissza_honnan):
        raise ValueError(f"a `vissza_honnan` IATA-kód legyen ({vissza_honnan!r})")
    helyek = valtozat_helyek(szakaszok)
    ejek = [e for _, e in helyek]
    nevek = [h for h, _ in helyek]
    ej_beosztas(ejek, (dt.date.fromisoformat(vissza) - dt.date.fromisoformat(oda)).days)   # hálózat előtt: fér-e
    erk, haza = repter_varos(hova), repter_varos(vissza_honnan or hova)
    fo = int(u.get("ules") or u["felnott"])

    rep_feladat = asyncio.ensure_future(korut_repulo_biztos(honnan, hova, oda, vissza, vissza_honnan, u))
    kozep = (dt.date.fromisoformat(oda) + dt.timedelta(days=max(1, (dt.date.fromisoformat(vissza) -
                                                                     dt.date.fromisoformat(oda)).days // 2))).isoformat()
    lab = await komp_halo(nevek, erk, haza, kozep, fo)
    rep_ki = await rep_feladat
    rep = rep_ki.get("repulo") or {}
    megjegyzesek = []
    kezdo, szoveg = masnap_kezdes(rep_ki, oda)
    if kezdo:
        megjegyzesek.append(f"{szoveg}, ezért az első éjszaka {kezdo}-tól számol.")
    kezdo = kezdo or oda
    osszes = (dt.date.fromisoformat(vissza) - dt.date.fromisoformat(kezdo)).days
    sorrendek = valtozat_sorrendek(nevek, lab, erk, haza)

    async def elo_ej(elso: str) -> tuple[str, str]:
        """12-11 élő próba (a gép 17:10-kor ért Athénba, a Szantorinira menő kompok mind korábban indultak): ha az
        érkezés napján egyik komp sem fér a géphez, az első éjszaka a kikötő városában (pl. Pireusz) — a változat
        ezzel számol, nem egy elérhetetlen szigeti éjszakával. → (a hely, az ok) vagy ("", "")."""
        if not erk or hely_azonos(erk, elso) or (erk, elso) not in lab or not rep.get("erkezik") or \
                kezdo != _erkezes_nap(rep):
            return "", ""
        utan = str((rep.get("oda_jarat") or rep).get("erkezik"))[:5]
        k = await komp(erk, elso, kezdo, fo, utan=utan)
        if k.get("ajanlott") or not k.get("indulasok_szama"):
            return "", ""
        kikoto = re.split(r"\s*(?:→|\()", str(k.get("kikoto") or ""))[0].strip()
        hely = kikoto if kikoto and not hely_azonos(kikoto, erk) else erk
        try:
            ej_beosztas([dict(helyek)[h] for h in nevek], osszes - 1)
        except ValueError:
            return "", ""                       # nem fér bele még egy éjszaka: a hiányt a körút mondja ki
        return hely, (f"az első éjszaka {hely}: a gép {utan}-kor érkezik, és aznap a {k['indulasok_szama']} {erk} → "
                      f"{elso} komp egyike sem indul legalább {KOMP_REPTER_UTAN_PERC // 60} órával utána")

    def allomas_lista(sorrend, ej, elo: str) -> list[tuple[str, int]]:
        return ([(elo, 1)] if elo else []) + list(zip(sorrend, ej))

    async def napi_kompok(sorrend, ej, elo: str = "") -> tuple[list[dict], float]:
        """A változat napjain a kompos szakaszok (ahol a hálózat szerint komp jár, és a kikötő-éjszaka után):
        [{honnan, hova, nap, ok, hiba?}], pont (EUR/fő, a dátumos ajánlott indulásokkal)."""
        beo = korut_beosztas(allomas_lista(sorrend, ej, elo), kezdo, vissza)
        szak = foldi_szakaszok(beo["allomasok"], erk, haza, rep)
        kompos = [x for x in szak if (x["honnan"], x["hova"]) in lab or (elo and x["honnan"] == elo)]
        ks = await asyncio.gather(*(komp(x["honnan"], x["hova"], x["nap"], fo, utan=x.get("utan", ""),
                                         elott=x.get("elott", "")) for x in kompos))
        pont, sorok = 0.0, []
        for x, k in zip(kompos, ks):
            aj = k.get("ajanlott")
            sorok.append({"honnan": x["honnan"], "hova": x["hova"], "nap": x["nap"], "ok": bool(aj),
                          **({"hiba": k.get("hiba")} if not aj else {})})
            pont += (float(aj["ar_fo_eur"] or 0) + (aj.get("menetido_perc") or 0) / 60 * VALTOZAT_ORA_EUR) if aj \
                else VALTOZAT_NINCS_KOMP_EUR
        return sorok, round(pont, 1)

    async def jarhato(sorrend, ej, elo: str = "") -> dict:
        """A beosztás, és ha egy komp aznap nem jár (vagy nem fér a repülőhöz), egy éjszaka áttéve a legjobb
        járható szomszéd-beosztásra."""
        sorok, pont = await napi_kompok(sorrend, ej, elo)
        rossz = [x for x in sorok if not x["ok"]]
        if not rossz:
            return {"ej": ej, "kompok": sorok, "pont": pont}
        fix = [bool(dict(helyek).get(h)) for h in sorrend]
        legjobb = None
        for uj in _szomszed_beosztasok(ej, fix):
            s2, p2 = await napi_kompok(sorrend, uj, elo)
            if all(x["ok"] for x in s2) and (legjobb is None or p2 < legjobb["pont"]):
                legjobb = {"ej": uj, "kompok": s2, "pont": p2,
                           "igazitva": "; ".join(f"{x['honnan']} → {x['hova']} {x['nap']}-én: {x.get('hiba')}"
                                                 for x in rossz)}
        return legjobb or {"ej": ej, "kompok": sorok, "pont": pont, "nem_jar": [x.get("hiba") for x in rossz]}

    def beosztas(sorrend, elo: str, elol: bool = True) -> list[int]:
        return ej_beosztas([dict(helyek)[h] for h in sorrend], osszes - (1 if elo else 0), elol)

    # a jelöltek: a legjobb sorrend; a fordítottja (ugyanazok a kompok visszafelé — ha nem sokkal rosszabb), különben
    # a második legjobb; és a legjobb sorrend más beosztással
    elsok = {s[0] for s, _, _ in sorrendek[:6]}
    elo_info = dict(zip(sorted(elsok), await asyncio.gather(*(elo_ej(h) for h in sorted(elsok)))))
    jeloltek = []
    s1, p1, h1 = sorrendek[0]
    elo1 = elo_info.get(s1[0], ("", ""))[0]
    jeloltek.append((s1, beosztas(s1, elo1), "a komp ára és menetideje szerint a legjobb sorrend, egyenletes "
                                             "beosztás", elo1))
    fordit = next(((s, p, h) for s, p, h in sorrendek if list(s) == list(s1)[::-1]), None)
    if fordit and fordit[2] <= h1 and fordit[1] <= p1 * 1.25 + 1:
        s2, miert2 = fordit[0], "fordított sorrend (ugyanazok a kompok visszafelé), egyenletes beosztás"
    else:
        s2 = next((s for s, _, _ in sorrendek[1:] if s != s1), None)
        miert2 = "a második legjobb sorrend, egyenletes beosztás"
    if s2 and db >= 2:
        elo2 = elo_info.get(s2[0]) or await elo_ej(s2[0])
        jeloltek.append((s2, beosztas(s2, elo2[0]), miert2, elo2[0]))
    if db >= 3:
        e1 = jeloltek[0][1]
        e3 = beosztas(s1, elo1, False)
        if e3 == e1:
            fix = [bool(dict(helyek).get(h)) for h in s1]
            e3 = next((x for x in _szomszed_beosztasok(e1, fix) if x[0] > e1[0]), None) or \
                next(iter(_szomszed_beosztasok(e1, fix)), None)
        if e3 and e3 != e1:
            tobb = [s1[i] for i in range(len(s1)) if e3[i] > e1[i]]
            jeloltek.append((s1, e3, f"a legjobb sorrend, más beosztás (több éjszaka: {', '.join(tobb)})", elo1))
    vizsgalt = await asyncio.gather(*(jarhato(s, e, elo) for s, e, _, elo in jeloltek))
    valasztott, latott = [], set()
    for (s, _, miert, elo), j in zip(jeloltek, vizsgalt):
        kulcs = (tuple(s), tuple(j["ej"]), elo)
        if kulcs in latott:
            continue
        latott.add(kulcs)
        if elo:
            miert += f" — {elo_info.get(s[0], ('', ''))[1] or 'az első éjszaka a kikötőnél'}"
        if j.get("igazitva"):
            miert += f" — egy éjszaka áttéve, mert a komp aznap nem járt ({j['igazitva']})"
        valasztott.append({"sorrend": list(s), "ej": j["ej"], "miert": miert, "komp_pont": j["pont"],
                           **({"elo_ej": elo} if elo else {}), **({"nem_jar": j["nem_jar"]} if j.get("nem_jar") else {})})

    allomas_elso = [a for a in korut_beosztas(allomas_lista(valasztott[0]["sorrend"], valasztott[0]["ej"],
                                                            valasztott[0].get("elo_ej", "")), kezdo, vissza)["allomasok"]
                    if a["hely"] in nevek]                  # a kikötő-éjszakára nem kell program
    prog_feladat = asyncio.ensure_future(korut_programok(allomas_elso, u))

    async def egy_korut(v: dict) -> dict:
        sz = ", ".join(f"{h}:{e}" for h, e in allomas_lista(v["sorrend"], v["ej"], v.get("elo_ej", "")))
        try:
            k = await korut(sz, hova, oda, vissza, honnan, u["felnott"], min_ertekeles, max_ar_ej, kezdo, vissza_honnan,
                            utazok=u, programok_kell=False, rep_ki=rep_ki)
        except Exception as e:  # noqa: BLE001 — egy változat hibája ne vigye el a többit
            logger.warning("utazas valtozatok %s: %s", sz, e)
            k = {"hiba": f"{type(e).__name__}: {str(e)[:160]}"}
        return {**v, "szakaszok": sz, "korut": k}
    kesz = list(await asyncio.gather(*(egy_korut(v) for v in valasztott)))
    p_eredm = await prog_feladat
    helyenkent = {a["hely"]: p for a, p in zip(allomas_elso, p_eredm)}
    for v in kesz:
        k = v["korut"]
        if k.get("allomasok"):
            k["allomasok"] = programok_csatol(k["allomasok"], helyenkent, u["felnott"])
        komp_szak = [f for f in k.get("foldi_ut") or [] if f.get("mod") == "komp"]
        v.update(sorrend_szoveg=" → ".join(f"{h} ({e} éj)" for h, e in allomas_lista(v["sorrend"], v["ej"],
                                                                                   v.get("elo_ej", ""))),
                 osszesen_huf=k.get("osszesen_huf"),
                 osszesen_foldi_uttal_huf=k.get("osszesen_foldi_uttal_huf") or k.get("osszesen_huf"),
                 komp_huf=sum(int(f.get("ar_osszes_huf") or 0) for f in komp_szak) or None,
                 komp_eur_fo=round(sum(float(f.get("ar_fo_eur") or 0) for f in komp_szak), 2) or None,
                 kompok=len(komp_szak), teljes=bool(k.get("teljes")))
    kesz.sort(key=lambda v: (not v["osszesen_foldi_uttal_huf"], not v["teljes"], v["osszesen_foldi_uttal_huf"] or 0))
    for n, v in enumerate(kesz):
        v["jel"] = "ABC"[n] if n < 3 else str(n + 1)
    tippek = []
    if not vissza_honnan and kesz:
        utolso = kesz[0]["sorrend"][-1]
        kod = varos_repter(utolso)
        if kod and kod != hova and not hely_azonos(utolso, erk):
            tippek.append(f"{utolso} repülőterére ({kod}) is lehet érkezni / onnan hazarepülni: nyitott pofával "
                          f"(`vissza_honnan`=\"{kod}\") elmarad az utolsó komp vissza {erk or hova} felé — ha onnan "
                          f"van jó járat, érdemes összevetni.")
    lab_lista = [{"honnan": a, "hova": b, "nap": kozep, **x} for (a, b), x in sorted(lab.items())]
    return {"muvelet": "valtozatok", "hova": hova, "hely": ", ".join(nevek), "tol": oda, "ig": vissza,
            "felnott": u["felnott"], "honnan": str(honnan or "BUD"),
            **({"vissza_honnan": vissza_honnan} if vissza_honnan else {}),
            **({"utazok": u, "utazok_szoveg": utazok_szoveg(u)} if kulonleges(u) or u["csecsemo"] else {}),
            "lekerdezve": _most(), "ido_mp": round(asyncio.get_running_loop().time() - t0),
            "repulo": rep_ki.get("repulo"), **({"repulo_hiba": rep_ki["hiba"]} if rep_ki.get("hiba") else {}),
            **({"google_flights": rep_ki["google_flights"]} if rep_ki.get("google_flights") else {}),
            "valtozatok": kesz, "ajanlott_valtozat": kesz[0]["jel"] if kesz else None,
            "komp_halo": lab_lista, **({"tippek": tippek} if tippek else {}),
            **({"megjegyzesek": megjegyzesek} if megjegyzesek else {}), "megjegyzes": VALTOZAT_MEGJEGYZES}


def _allomas_tomor(a: dict, szintek: bool) -> dict:
    aj = a.get("ajanlott") or {}
    return {**{k: a[k] for k in ("hely", "checkin", "checkout", "ej", "hiba", "programok_link", "programok_hiba")
               if a.get(k)},
            **({"ajanlott": {k: aj[k] for k in ("szallas", "ertekeles", "ertekelesek_szama", "ar_huf", "ej_ar_huf", "kep",
                                                "hol", "link", "booking_foglalhato", "piac", "piac_megtakaritas_huf")
                                 if aj.get(k)}}
               if aj else {}),
            **({"szintek": {n: {k: x[k] for k in ("szallas", "ertekeles", "ar_huf", "link") if x.get(k)}
                            for n, x in (a.get("szintek") or {}).items() if x}} if szintek and a.get("szintek") else {}),
            "programok": [{k: p[k] for k in ("nev", "ertekeles", "ertekelesek_szama", "ar_fo_eur", "ar_osszes_huf",
                                             "idotartam", "link", "forras", "mashonnan") if p.get(k) is not None}
                          for p in a.get("programok") or []]}


def valtozatok_tomor(ki: dict) -> dict:
    """A változatok az ügynöknek: változatonként a lényeg (a kabinban és a táblában a teljes eredmény marad)."""
    if not isinstance(ki, dict) or ki.get("muvelet") != "valtozatok":
        return ki
    vs = []
    for n, v in enumerate(ki.get("valtozatok") or []):
        k = v.get("korut") or {}
        vs.append({**{x: v[x] for x in ("jel", "sorrend", "sorrend_szoveg", "szakaszok", "miert", "elo_ej",
                                        "osszesen_huf", "osszesen_foldi_uttal_huf", "komp_huf", "komp_eur_fo",
                                        "kompok", "teljes", "nem_jar") if v.get(x) is not None},
                   **{x: k[x] for x in ("repulo_huf", "szallas_osszesen_huf", "foldi_ut_huf", "szintenkent_osszesen",
                                        "hianyok", "nincs_benne", "hiba") if k.get(x)},
                   "foldi_ut": [{x: f[x] for x in ("honnan", "hova", "nap", "mod", "indul", "erkezik", "tarsasagok",
                                                    "menetido_perc", "ar_fo_eur", "ar_osszes_huf", "foglalas", "hiba",
                                                    "figyelem")
                                 if f.get(x)} for f in k.get("foldi_ut") or []],
                   "allomasok": [_allomas_tomor(a, n == 0) for a in k.get("allomasok") or []]})
    return {**{x: ki[x] for x in ki if x != "valtozatok"}, "valtozatok": vs}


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
        "TÖBB ÁLLOMÁSOS KÖRÚT rögzített napokkal: muvelet=korut — EGY hívás (3–6 perc), nem városonkénti "
        "`szallasok`: `hova` (érkezési IATA), `oda`, `vissza`, `szakaszok` (\"Firenze:3, Siena:2, Pisa\"), `felnott`, "
        "`honnan`; → repülő, állomásonként szállás (több ország piacán), végösszeg, a földi szakaszok vonat-, busz- és "
        "KOMPÁRA (`foldi_ut`), állomásonként 3 program, `kabin_link`. SZIGETRŐL SZIGETRE / TÖBB VÁLTOZAT (island "
        "hopping, komppal; csak a helyek és a hossz, sorrend és éjszakák nélkül): muvelet=valtozatok — `szakaszok` "
        "(\"Paros, Naxos, Santorini\"; a \"Naxos:4\" rögzít), `hova`, `oda`, `vissza`, `felnott`, `honnan`: 2–3 sorrend / "
        "beosztás teljes körútként, végösszeg szerint (5–9 perc). muvelet=komp: `honnan`, `hova` (sziget, kikötő), "
        "`oda`, `felnott` — a nap kompjai (Ferryhopper). muvelet=programok: `hely`, `checkin`, `checkout`, `felnott` "
        "— 3 program (GetYourGuide, Civitatis). FÖLDI ÚT (vonat, busz két város között, pl. a repülőtér városából a szállásig): "
        "muvelet=vonat — `honnan`, `hova` (város angolul), `oda` (nap), `felnott`: ár, menetidő, társaságok, foglalási "
        "link (Kombo, Európa). "
        "CSALÁD, TÁRSASÁG, CSOPORT (`ut`, `osszevet`, `korut`, `szallasok`): `felnott` + `gyerekek` (az ÉLETKORUK "
        "vesszővel, "
        "pl. \"6,1\"; 2 év alatt ölben, csecsemődíjjal — ha nem mondta az életkort: baba 1, kisgyerek 4, iskolás 9, "
        "kamasz 14, és mondd ki, hogy ezzel számoltál), `kisagy` (3 év alatti gyereknél magától kell), `akadalymentes` "
        "(mozgásában korlátozott utazó: a Booking „Akadálymentesített” szűrője + a repülős segítség tudnivalói), "
        "`szobak` (üresen 4 főig 1, fölötte felnőtt-páronként 1; „egy nagy házat” → 1). Gyerekkel, akadálymentesen és "
        "3 főtől a szállás a Booking csoportos keresőjéből jön: a létszámra JAVASOLT egység (családi szoba, apartman, "
        "villa, „2× …”) a teljes végösszeggel; kiságy-igénynél a szálloda kiságy-szabálya dönt. A `tudnivalok` "
        "(csecsemődíj, segítség 48 órával előtte, csoportos foglalás 10 főtől) minden sorát add át. 30 fő fölött "
        "(turistacsoport) a szállás BECSLÉS: szobaár × szobák. "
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
        "muvelet": {"type": "string", "enum": ["ut", "osszevet", "korut", "valtozatok", "repulo", "rugalmas",
                                               "szallasok", "szallas", "csomag", "arbitrazs", "unnep", "vonat", "komp",
                                               "programok"]},
        "celok": {"type": "string", "description": "osszevet: cél IATA-kódok vesszővel (pl. \"PMO,NAP\" vagy \"PMO:Palermo\")"},
        "szakaszok": {"type": "string", "description": "korut: \"Hely:éjszaka\" sorrendben; éjszaka nélkül: a maradék. "
                                                       "valtozatok: csak a helyek"},
        "vissza_honnan": {"type": "string", "description": "korut: a hazaút repülőtere, ha más (IATA)"},
        "szallas_tol": {"type": "string", "description": "korut: az első éjszaka (üresen a járat érkezéséből)"},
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
        "gyerekek": {"type": "string", "description": "ut/osszevet/szallasok: a gyerekek életkora vesszővel (pl. "
                                                      "\"6,1\"; 0–17 év)"},
        "kisagy": {"type": "boolean", "description": "kiságy kell (3 év alatti gyereknél alapból igen)"},
        "akadalymentes": {"type": "boolean", "description": "mozgásában korlátozott utazó: akadálymentes szállás és "
                                                            "a repülős segítség tudnivalói"},
        "szobak": {"type": "integer", "description": "szobák száma (üresen: 4 főig 1, fölötte felnőtt-páronként 1)"},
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


def _kabin_alap() -> str:
    alap = (os.environ.get("BRIDGE_PUBLIC_URL") or "").strip().rstrip("/")
    if not alap and (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip():
        alap = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().strip("/")
    return alap


def kabin_link(kid: int) -> str:
    """A kabin Utazás nézete egy mentett kereséssel — abszolút cím, hogy a Telegramban is kattintható legyen
    (élesben 12-07: csak relatív lett, mert BRIDGE_PUBLIC_URL nincs; a Railway a saját domainjét adja)."""
    return f"{_kabin_alap()}/app/?nezet=utazas&ut={int(kid)}"


def kabin_ablak_link(azon: str) -> str:
    """Egy feladat-ügynök ablaka a kabinban (`ugynok:12`) — az utazási ügynöké: ott nyílik meg az út-terv."""
    return f"{_kabin_alap()}/app/?nezet=ugynok&ugynok={quote(str(azon), safe='')}"


def _ut_sor(ki: dict, forras: str) -> dict:
    if ki.get("muvelet") == "korut":            # 12-10 (Faber #38): a körút repülője és végösszege a saját helyén
        rep, osszegek = ki.get("repulo") or {}, [ki["osszesen_huf"]] if ki.get("osszesen_huf") else []
    elif ki.get("muvelet") == "valtozatok":     # 12-11: a változatok közös repülője, a legolcsóbb változat
        rep = ki.get("repulo") or {}
        osszegek = [v["osszesen_foldi_uttal_huf"] for v in ki.get("valtozatok") or [] if v.get("osszesen_foldi_uttal_huf")]
    else:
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


def _rovid(sor: dict, legjobb, repulo, letszam: str | None = None) -> dict:
    ki = {k: sor.get(k) for k in ("id", "forras", "hova", "hely", "tol", "ig", "felnott", "honnan", "legolcsobb_huf")}
    if letszam:
        ki["utazok_szoveg"] = letszam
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
                       .get("repulo") or s["eredmeny"].get("repulo"), s["eredmeny"].get("utazok_szoveg"))
                for s in reversed(_UT_MEM[-db:])]
    with pgtar.kapcsolat() as k:
        pgtar.sema(k, "utazas_ut_kereses", UT_SEMA)
        # a körút (12-10) repülője a gyökérben van, nem a csomagban
        sorok = k.execute("SELECT id, keresve, forras, hova, hely, tol, ig, felnott, honnan, legolcsobb_huf, "
                          "eredmeny->'legjobb_ar_ertek' AS legjobb, "
                          "COALESCE(eredmeny->'csomagok'->0->'repulo', eredmeny->'repulo') AS repulo, "
                          "eredmeny->>'utazok_szoveg' AS utazok_szoveg "
                          "FROM utazas_ut_kereses ORDER BY id DESC LIMIT %s", (db,)).fetchall()
    return [_rovid(s, s.get("legjobb"), s.get("repulo"), s.get("utazok_szoveg")) for s in sorok]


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
    return {**ut_kiegeszit(dict(s["eredmeny"] or {})),
            "kereses": _rovid(s, None, None, (s["eredmeny"] or {}).get("utazok_szoveg"))}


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


def _utazok_arg(a: dict, alap_felnott: int = 2) -> dict:
    """Az eszköz paramétereiből az utazók (`utazok_norm`): felnott, gyerekek, kisagy, akadalymentes, szobak."""
    return utazok_norm(int(a.get("felnott") or alap_felnott), a.get("gyerekek"), a.get("kisagy"),
                       a.get("akadalymentes"), int(a.get("szobak") or 0))


# ══ VONAT, BUSZ: A FÖLDI ÚT (KOMBO) ═════════════════════════════════════════
# 12-10 este, a Kommandant a narbonne-i keresésről: „vonatút is kellene”. Az ügynök a földi utat csak becsülte (Rome2Rio,
# „kb. 40 €”), mert vonatkereső eszközünk nem volt; a #38-as körút is csak kimondta („nincs benne”). A Kombo (vonat- és
# buszár-összevető, Európa) útvonaloldala a szerveren kirenderelt adatban (`__NEXT_DATA__`) adja: társaságok, első és
# utolsó indulás, leggyorsabb menetidő, napi járat, átlag- és legkisebb ár, HAVI átlagár (fél évre előre), a következő
# ~30 nap napi ára, és a dátumos foglalási link (`/app/outward/<fő>/<városkód>/<városkód>/<nap>/…`). Mérve 12-10:
# Toulouse–Narbonne vonat 73 perc, napi ~27 járat, 2027-05 átlag 26,46 €, legkisebb 14 €; Barcelona–Narbonne, Toulouse–
# Béziers is; Colombo–Kandy, Budapest–Bécs, Montpellier–Narbonne nincs (404) — ott kimondott hiány.
KOMBO_OLDAL = "https://www.kombo.co/en/{mod}-{honnan}-{hova}"
KOMBO_FOGLALAS = "https://kombo.co/en/app/outward/{fo}/{h_id}/{c_id}/{nap}/{honnan}/{hova}/0/0/results"
KOMBO_TIMEOUT_S = 25
KOMBO_MOD = {"vonat": ("train", "trainTripData"), "busz": ("bus", "busTripData")}
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def kombo_slug(varos: str) -> str:
    """A Kombo útvonal-címének városa: angol név, ékezet nélkül, szóköz helyett kötőjel („Béziers” → „Beziers”)."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(varos or "").strip())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9-]+", "-", s).strip("-")


def kombo_adat(html: str) -> dict | None:
    """Az útvonaloldal adatblokkja (`pageData.additionalData`), vagy None."""
    m = _NEXT_DATA.search(html or "")
    if not m:
        return None
    try:
        return ((json.loads(m.group(1)).get("props") or {}).get("pageProps") or {}).get("pageData", {}).get(
            "additionalData") or None
    except (ValueError, AttributeError):
        return None


def _eur(cent) -> float | None:
    try:
        return round(float(cent) / 100, 2) if cent not in (None, "") else None
    except (TypeError, ValueError):
        return None


def kombo_mod(ad: dict, mod: str, nap: str, fo: int, arf: dict) -> dict | None:
    """Egy közlekedési mód (vonat / busz) az útvonal adatából: ár (a napé, ha a ~30 napos naptárban van; különben a
    hónap átlaga; különben az útvonal átlaga), menetidő, társaságok, indulások, foglalási link. Tiszta függvény."""
    tipus, kulcs = KOMBO_MOD[mod]
    t = (ad or {}).get(kulcs) or {}
    if not t or not (t.get("averagePrice") or t.get("monthlyPrices") or t.get("priceCalendar")):
        return None
    napi = next((x for x in t.get("priceCalendar") or [] if str(x.get("date")) == nap), None)
    havi = next((x for x in t.get("monthlyPrices") or [] if str(x.get("yearMonth")) == nap[:7]), None)
    if napi and napi.get("price"):
        ar_eur, ar_forras = _eur(napi["price"]), f"a {nap}-i legolcsóbb jegy"
    elif havi and havi.get("averagePrice"):
        ar_eur, ar_forras = _eur(havi["averagePrice"]), f"a {nap[:7]} hónap átlagára"
    else:
        ar_eur, ar_forras = _eur(t.get("averagePrice")), "az útvonal átlagára (30 nap)"
    if not ar_eur:
        return None
    rf = ad.get("routeFacts") or {} if mod == "vonat" else {}
    varosok = {str(c.get("displayName")): c.get("cityId") for c in ad.get("cities") or []}
    nevek = [c.get("displayName") for c in ad.get("cities") or []]
    link = ""
    if len(nevek) == 2 and all(varosok.get(n) for n in nevek):
        link = KOMBO_FOGLALAS.format(fo=max(1, int(fo)), h_id=varosok[nevek[0]], c_id=varosok[nevek[1]], nap=nap,
                                     honnan=kombo_slug(nevek[0]), hova=kombo_slug(nevek[1]))
    fo_ar_huf = forintban(ar_eur, "EUR", arf)
    return {"mod": mod, "ar_fo_eur": ar_eur, "ar_forras": ar_forras,
            **({"ar_fo_huf": fo_ar_huf, "ar_osszes_huf": fo_ar_huf * max(1, int(fo))} if fo_ar_huf else {}),
            **({"havi_min_eur": _eur(havi.get("minPrice"))} if havi and havi.get("minPrice") else {}),
            "legkisebb_ar_eur": _eur(t.get("bestPrice")),
            "menetido_perc": int(t["minDuration"]) if str(t.get("minDuration") or "").isdigit() else None,
            "tarsasagok": [c.get("displayName") for c in ad.get("companies") or [] if c.get("transportType") == tipus],
            **({"elso_indulas": rf["firstDepartureTime"], "utolso_indulas": rf["lastDepartureTime"]}
               if rf.get("firstDepartureTime") else {}),
            **({"kozvetlen_jarat_naponta": rf["directPerWeekday"]} if rf.get("directPerWeekday") else {}),
            "allomasok": [x.get("name") for x in (t.get("departureStations") or [])[:2]] +
                         ["→"] + [x.get("name") for x in (t.get("arrivalStations") or [])[:2]],
            **({"foglalas": link} if link else {})}


async def _kombo_lap(url: str) -> str:
    """Az útvonaloldal HTML-je: sima http, ha a Kombo onnan nem adja (Railway-IP), az Echolot Engine http-útján."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=KOMBO_TIMEOUT_S, follow_redirects=True,
                                     headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}) as c:
            r = await c.get(url)
        if r.status_code == 404:
            return ""
        if r.status_code == 200 and "__NEXT_DATA__" in r.text:
            return r.text
    except Exception as e:  # noqa: BLE001
        logger.info("utazas vonat: a Kombo sima http-n nem jött (%s) — az Engine-en próbálom", type(e).__name__)
    import engine_client as E
    if not E.enabled():
        return ""
    d = await E.hivas("scrape", {"url": url, "formats": ["rawHtml"], "onlyMainContent": False}, max_chars=2_000_000)
    return str(((d or {}).get("data") or {}).get("rawHtml") or "") if isinstance(d, dict) else ""


async def vonat(honnan: str, hova: str, nap: str, felnott: int = 1) -> dict:
    """A földi út két város között egy napra: vonat és busz (Kombo), fejenkénti és összes ár forintban, menetidő,
    társaságok, indulások, dátumos foglalási link. Ha a Kombo nem ismeri az útvonalat: kimondott hiány."""
    nap = _datum(nap)
    fo = max(1, int(felnott or 1))
    arf = await arfolyamok(("EUR",))
    ki: dict = {"muvelet": "vonat", "honnan": str(honnan), "hova": str(hova), "nap": nap, "felnott": fo,
                "lekerdezve": _most()}
    for mod in KOMBO_MOD:
        url = KOMBO_OLDAL.format(mod=KOMBO_MOD[mod][0], honnan=kombo_slug(honnan), hova=kombo_slug(hova))
        ad = kombo_adat(await _kombo_lap(url))
        m = kombo_mod(ad, mod, nap, fo, arf) if ad else None
        if m:
            m["forras"] = url
            ki[mod] = m
            if mod == "vonat" and ad.get("distance"):
                ki["tav_km"] = ad["distance"]
    lehet = [ki[m] for m in KOMBO_MOD if ki.get(m) and ki[m].get("ar_fo_eur")]
    if lehet:
        ki["legolcsobb"] = min(lehet, key=lambda x: x["ar_fo_eur"])["mod"]
        gyors = [x for x in lehet if x.get("menetido_perc")]
        if gyors:
            ki["leggyorsabb"] = min(gyors, key=lambda x: x["menetido_perc"])["mod"]
        ki["arfolyam"] = f"MNB {arf.get('_datum') or ''}".strip()
    if not (ki.get("vonat") or ki.get("busz")):
        ki["hiba"] = (f"a Kombo nem ismeri a(z) {honnan} → {hova} útvonalat (vonat, busz) — nincs adat; a helyi "
                      f"vasúttársaság oldala vagy a web_search adhat menetrendet")
    ki["megjegyzes"] = ("FÖLDI ÚT (Kombo): az ár a napé, ha a ~30 napos naptárban van, különben a hónap ÁTLAGA — becslés, "
                        "a pontos ár a foglaláskor dől el (`ar_forras` mondja meg). A `foglalas` link a napra szól. "
                        "A repülőtér és a pályaudvar közti út nincs benne.")
    return ki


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
            u = _utazok_arg(a)
            ki = await ut(a["hova"], str(a["hely"]), a["tol"], a["ig"], int(a.get("min_ej") or 3),
                          int(a.get("max_ej") or 7), u["felnott"], a.get("honnan") or "BUD",
                          float(a.get("min_ertekeles") or 8.5), piacok, utazok=u)
            ki = ut_kiegeszit(ki)           # 12-07 este: egységes csomag, foglalóoldal-linkek, megtakarítás
            if ki.get("csomagok"):          # 12-07: megőrizve, a kabinban kártyákon (`kabin_link`)
                ki = await _megoriz(ki, str(a.get("_forras") or "ügynök"))
        elif m == "osszevet":
            if not a.get("tol") or not a.get("ig") or not (a.get("celok") or a.get("orszag")):
                return json.dumps({"error": "osszevet: kell `celok` (pl. \"PMO,NAP\") vagy `orszag` (pl. \"IT,GR\"), "
                                            "és `tol`, `ig` (az indulás legkorábbi és legkésőbbi napja)"},
                                  ensure_ascii=False)
            u = _utazok_arg(a)
            ki = await osszevet(osszevet_celok(a.get("celok") or "", a.get("orszag") or ""), a["tol"], a["ig"],
                                int(a.get("min_ej") or 3), int(a.get("max_ej") or 7), u["felnott"],
                                a.get("honnan") or "BUD", float(a.get("min_ertekeles") or 8.5),
                                str(a.get("_forras") or "ügynök"), utazok=u)
        elif m == "korut":
            if not a.get("hova") or not a.get("oda") or not a.get("szakaszok"):
                return json.dumps({"error": "korut: kell `hova` (az érkezési repülőtér IATA-kódja), `oda` (az indulás "
                                            "napja), `szakaszok` (\"Hely:éjszaka\" vesszővel, sorrendben), és ha "
                                            "egy állomás éjszaka nélkül áll, a `vissza`"}, ensure_ascii=False)
            u = _utazok_arg(a)
            ki = await korut(a["szakaszok"], a["hova"], a["oda"], str(a.get("vissza") or ""),
                             a.get("honnan") or "BUD", u["felnott"], float(a.get("min_ertekeles") or 8.5),
                             int(a.get("max_ar_ej") or 0), str(a.get("szallas_tol") or ""),
                             str(a.get("vissza_honnan") or ""), utazok=u)
            if ki.get("repulo") or any(x.get("ajanlott") for x in ki.get("allomasok") or []):
                ki = await _megoriz(ki, str(a.get("_forras") or "ügynök"))     # a kabinban kártyákon (`kabin_link`)
        elif m == "valtozatok":
            if not a.get("hova") or not a.get("oda") or not a.get("vissza") or not a.get("szakaszok"):
                return json.dumps({"error": "valtozatok: kell `hova` (az érkezési repülőtér IATA-kódja), `oda` és "
                                            "`vissza` (az út első és utolsó napja), `szakaszok` (a helyek vesszővel, "
                                            "éjszakák nélkül, pl. \"Paros, Naxos, Santorini\"; a \"Naxos:4\" rögzít)"},
                                  ensure_ascii=False)
            u = _utazok_arg(a)
            ki = await valtozatok(a["szakaszok"], a["hova"], a["oda"], a["vissza"], a.get("honnan") or "BUD",
                                  u["felnott"], float(a.get("min_ertekeles") or 8.5), int(a.get("max_ar_ej") or 0),
                                  str(a.get("vissza_honnan") or ""), utazok=u)
            if ki.get("valtozatok"):
                ki = await _megoriz(ki, str(a.get("_forras") or "ügynök"))     # a kabinban a teljes eredmény
            ki = valtozatok_tomor(ki)
        elif m == "komp":
            if not a.get("honnan") or not a.get("hova") or not a.get("oda"):
                return json.dumps({"error": "komp: kell `honnan` és `hova` (sziget / kikötő / város angolul, pl. "
                                            "\"Paros\", \"Naxos\", \"Split\") és `oda` (a nap, ÉÉÉÉ-HH-NN)"},
                                  ensure_ascii=False)
            ki = await komp(str(a["honnan"]), str(a["hova"]), a["oda"], int(a.get("felnott") or 1))
        elif m == "programok":
            if not a.get("hely") or not (a.get("checkin") or a.get("tol")):
                return json.dumps({"error": "programok: kell `hely` és `checkin` (az első nap; a `checkout` az "
                                            "utolsó, ÉÉÉÉ-HH-NN)"}, ensure_ascii=False)
            ki = await programok(str(a["hely"]), a.get("checkin") or a.get("tol"),
                                 str(a.get("checkout") or a.get("ig") or ""), int(a.get("felnott") or 2))
        elif m == "vonat":
            if not a.get("honnan") or not a.get("hova") or not a.get("oda"):
                return json.dumps({"error": "vonat: kell `honnan` és `hova` (város, angolul, pl. \"Toulouse\", "
                                            "\"Narbonne\") és `oda` (a nap, ÉÉÉÉ-HH-NN)"}, ensure_ascii=False)
            ki = await vonat(str(a["honnan"]), str(a["hova"]), a["oda"], int(a.get("felnott") or 1))
        elif m == "szallasok":
            if not a.get("hely") or not a.get("checkin") or not a.get("checkout"):
                return json.dumps({"error": "szallasok: kell `hely` (város/környék), `checkin` és `checkout`"},
                                  ensure_ascii=False)
            u = _utazok_arg(a)
            if kulonleges(u):         # 12-07 este: család, társaság, csoport — a Booking csoportos keresője
                ki = await szallasok_csoport(str(a["hely"]), a["checkin"], a["checkout"], u,
                                             float(a.get("min_ertekeles") or 8.5))
            else:
                ki = await szallasok(str(a["hely"]), a["checkin"], a["checkout"], u["felnott"],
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
            return json.dumps({"error": "ismeretlen muvelet (ut | osszevet | korut | valtozatok | repulo | rugalmas | "
                                        "szallasok | szallas | csomag | arbitrazs | unnep | vonat | komp | programok)"},
                              ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": f"hibás paraméter: {e}"}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("utazas %s: %s", m, e, exc_info=True)
        return json.dumps({"error": f"{type(e).__name__}: {str(e)[:200]}"}, ensure_ascii=False)
    if isinstance(ki, dict):  # web-Claus #3308 C3: minden árnál látsszon, mikor kérdeztük le
        ki.setdefault("as_of", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return json.dumps(ki, ensure_ascii=False, default=str)
