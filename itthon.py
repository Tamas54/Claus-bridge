"""ITTHON (2026-11-30, Opus-prompt 12/4) — a mindennapi rétegek negyedik tagja: a magyar „itt és most” a Feldwebelnek
és a Leutnantnak. A Földgömb globális (hajó, repülő, katonai helyzet); ez a réteg a hazai hétköznapot adja.

A réteg adatszolgáltató, nem szintézis (a StatData mintája): számot, szöveget és forrást ad, az ügynök gondolkodik.
Modellt NEM hív: minden sort a kód rak össze, a `valasz` mező változatlanul továbbadható.

FORRÁSFELMÉRÉS (11-30; a hivatalos dokumentáció és egy-egy valódi olvasó hívás alapján)
---------------------------------------------------------------------------------------
  * IDŐJÁRÁSI VESZÉLYJELZÉS — HungaroMet, odp.met.hu (Meteorológiai Adattár): XML + TXT, kulcs nélkül; ingyenes,
    forrásjelöléssel; a figyelmeztetés CSAK változtatás nélkül közölhető. → ÉPÜLT.
  * ÜZEMANYAGÁR — Európai Bizottság, Weekly Oil Bulletin (a magyar hatóság heti jelentése): XLSX, kulcs nélkül; CC BY
    4.0 (a Bizottság újrahasznosítási szabálya). → ÉPÜLT (heti országos átlag, nem kútár).
  * BKK ZAVAR, INDULÁS — BKK FUTÁR API / GTFS-realtime: JSON, API-KULCCSAL (opendata.bkk.hu, regisztráció); CC BY 4.0,
    „Adatok forrása: BKK Zrt., CC BY 4.0”. → ÉPÜLT, kulcsra vár (`BKK_API_KEY`). A terv-GTFS kulcs nélküli (66 MB).
  * MÁV, VOLÁNBUSZ — MÁV-csoport GTFS: csak igénybejelentő űrlappal (cégadat, kapcsolattartó); valós idejű késésre
    nincs nyilvános, dokumentált felület; a lapon nincs licenc. → NEM (jelentve).
  * ÚTINFO — Útinform / Nemzeti Adathozzáférési Pont (DATEX II): „az adatokhoz csak regisztrációval lehet
    hozzáférni”. → NEM (regisztráció kell).
  * ÜGYELETES PATIKA — NNGYK gyógyszertár-kereső (ogyei.gov.hu): csak a honlap kereső-űrlapja; „Tilos … a honlap
    tartalmának adatbázis-szerű feldolgozása”. → NEM (a feltétel tiltja).
  * NAPI KÚTÁR — holtankoljak.hu (magánportál): nincs nyilvános API (robots: /api/ tiltva); „onnan információt
    engedély nélkül átvenni … tilos”. → NEM (a feltétel tiltja).

A HungaroMet-figyelmeztetés feltétele (odp.met.hu/ODP_altalanos_felhasznalasi_feltetelek.pdf): „A HungaroMet Nonprofit
Zrt. által kiadott élet- és vagyonvédelmi figyelmeztető előrejelzések és riasztások … kizárólag mindennemű VÁLTOZTATÁS
NÉLKÜL kerülhetnek további felhasználásra, közlésre.” Ezért a meteorológus szövege szó szerint megy át (`szo_szerint`),
és az eszköz útmutatója kimondja: ne fogalmazd át. Forrásjelölés: „Adatbázis: Meteorológiai Adattár, HungaroMet
Nonprofit Zrt.”

A RIASZTÁS XML-ÉNEK SZERKEZETE (11-30): a mai kiadások mind üresek (`leveloverone=no`, csak a terület- és jelenség-
szótár). Aktív figyelmeztetésű kiadást nem láttunk, ezért a kód nem találgat: ha a kiadásban a szótáron kívül BÁRMI van
(ismeretlen elem vagy tulajdonság, `leveloverone=yes`), a területi állapot „ismeretlen”, a meteorológus szövege és a
térkép linkje viszi a tartalmat, és a napló megnevezi az új elemeket (a tartalmukat nem). Ha jön egy ilyen kiadás, a
parsert ki kell egészíteni.

A BKK-ÁG a hivatalos OpenAPI-leírás (opendata.bkk.hu/docs/futar-openapi.yaml, 11-30) szerint készült, élő kulcs nélkül
(kulcs nélkül a végpont 401-et ad). Az első kulcsos hívás után a válaszszerkezetet élőben is ellenőrizni kell.

HELY (a Kommandant szabálya, `user_lakohely` jegyzet): a lakóhely Budapest XVIII. kerület. Kérésbe, naplóba, külső
szolgáltatásnak a kerületnél pontosabb hely SOHA nem kerül. A réteg magától semmilyen helyet nem küld: az időjárás és az
üzemanyag országos fájl, a BKK-zavar az egész hálózat. Helyet csak a Kommandant által kimondott megállónév visz; a
`kimeno_ellenor` minden kimenő kérés előtt elutasítja az irányítószámot, a házszámos címet és a koordinátát. A napló a
témát és az állapotot írja, a kérést (megálló, kulcs) nem.

MODELLEK: nyilvános adat, ezért kínai modell is kaphatja; a Kommandant helyéből legfeljebb a kerület szerepelhet (itt
csak „Budapest”). BIZALMI OSZTÁLY: `olvas`.

ELŐTÖLTÉS (LLM nélkül): a szándékra (`szandek`) a rejtett `itthon` kategória — egy eszköz, a stabil előtag nem nő.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import time
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree as ET

logger = logging.getLogger("itthon")

ESZKOZ = "itthon"
KATEGORIA = "itthon"

#: a témák (az eszköz `tema` enumja) — a sorrend a válasz sorrendje
TEMAK: dict[str, str] = {
    "idojaras": "időjárási veszélyjelzés (HungaroMet)",
    "uzemanyag": "üzemanyag heti országos átlagára (EU Weekly Oil Bulletin)",
    "bkk_zavar": "BKK-zavarok (BKK FUTÁR)",
    "bkk_indulas": "BKK-indulások egy megállóból (BKK FUTÁR)",
    "vonat": "MÁV / Volánbusz menetrend és késés",
    "utinfo": "útinfo (Útinform)",
    "patika": "ügyeletes gyógyszertár",
}
#: téma nélküli hívásnál, ha a szöveg sem dönt: a bekötött, hely nélküli rétegek
ALAP_TEMAK = ("idojaras", "bkk_zavar", "uzemanyag")

UA = "ClausBridge-itthon/1.0 (+nyilvanos adat olvasasa)"
HIVAS_IDO_S = 20.0
RETEG_IDO_S = 30.0
MAX_VALASZ_BAJT = 12_000_000

ODP = "https://odp.met.hu/weather/warnings/"
ODP_FELTETEL = "https://odp.met.hu/ODP_altalanos_felhasznalasi_feltetelek.pdf"
ODP_HIVATKOZAS = "Adatbázis: Meteorológiai Adattár, HungaroMet Nonprofit Zrt."
METHU_TERKEP = "https://www.met.hu/idojaras/veszelyjelzes/"
#: a riasztás járási szintű — Budapest egy terület (kód 101); a figyelmeztetés megyei szintű (a fővárosnak nincs sora)
BUDAPEST_RIASZTAS_KOD = "101"

WOB_LAP = "https://energy.ec.europa.eu/data-and-analysis/weekly-oil-bulletin_en"
#: a „Prices with taxes — latest prices” dokumentuma (11-30); a lapról keressük, ez a tartalék
WOB_TARTALEK = ("https://energy.ec.europa.eu/document/download/264c2d0f-f161-4ea3-a777-78faae59bea0_en"
                "?filename=Weekly%20Oil%20Bulletin%20Weekly%20prices%20with%20Taxes.xlsx")
WOB_FELTETEL = "https://commission.europa.eu/legal-notice_en"
WOB_HIVATKOZAS = "Forrás: Európai Bizottság, Weekly Oil Bulletin (CC BY 4.0)"

BKK_API = "https://futar.bkk.hu/api/query/v1/ws/otp/api/where/"
BKK_KULCS_ENV = "BKK_API_KEY"
BKK_PORTAL = "https://opendata.bkk.hu/data-sources"
BKK_KULCSKERES = "https://opendata.bkk.hu/keys"
BKK_HIVATKOZAS = "Adatok forrása: BKK Zrt., CC BY 4.0"

#: a nem bekötött témák: miért nem, és hol nézheti meg a Kommandant (a link emberi oldal, a Bridge nem olvassa)
NEM_BEKOTOTT: dict[str, dict] = {
    "vonat": {
        "forras": "MÁV-csoport (MÁV, Volánbusz)",
        "ok": ("a menetrendi GTFS csak igénybejelentő űrlappal érhető el (cégadat, kapcsolattartó — "
               "mavcsoport.hu/gtfs-igenybejelento), valós idejű késésre pedig nincs nyilvános, dokumentált felület"),
        "link": "https://www.mavcsoport.hu/",
        "teendo": "a késést a MÁV+ alkalmazás és a Vonatinfó mutatja",
    },
    "utinfo": {
        "forras": "Útinform (Magyar Közút) / Nemzeti Adathozzáférési Pont",
        "ok": ("a gépi forgalmi adat (DATEX II) a NAP-on van, de „az adatokhoz csak regisztrációval lehet "
               "hozzáférni” (napportal.kozut.hu); az utinform.hu lapjának nincs újrahasznosítási feltétele"),
        "link": "https://www.utinform.hu/",
        "teendo": "a térkép és a hírek az Útinform lapján",
    },
    "patika": {
        "forras": "NNGYK gyógyszertár-kereső (ogyei.gov.hu)",
        "ok": ("a honlap feltétele tiltja: „Tilos a ogyei.gov.hu honlap tartalmának adatbázis-szerű feldolgozása, "
               "többszörözése, el- vagy továbbadása” (ogyei.gov.hu/copyright)"),
        "link": "https://ogyei.gov.hu/gyogyszertarkereso",
        "teendo": "a keresőben: Vármegye = Budapest, „Ügyeletes gyógyszertár” → a mai napon",
    },
}

SZABALY = ("Minden sorhoz a forrás, az adat ideje és a lekérdezés ideje tartozik, és hogy becsült-e. Ami nem "
           "olvasható, az ismeretlen — nem „nincs” és nem nulla. A HungaroMet figyelmeztetése szó szerint közölhető.")


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _most() -> datetime:
    return datetime.now(timezone.utc)


def _bp():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Europe/Budapest")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _helyi(dt: datetime) -> str:
    return dt.astimezone(_bp()).strftime("%Y-%m-%d %H:%M")


# ══ 1. SZÁNDÉK (LLM nélkül) ════════════════════════════════════════════════════════════════════════════════════════

_MINTAK: dict[str, re.Pattern] = {
    # a puszta „riasztás” nem (a Kassza riasztási küszöbe); a „kód” sem (ékezet nélkül „kod” = „köd”)
    "idojaras": re.compile(
        r"idojaras|milyen\s+ido\b|\bido\s+lesz\s+(ma|holnap|ejjel|este)|veszelyjelz|figyelmezteto\s+elorejelz|"
        r"\bmet\.hu|hungaromet|\bomsz\b|\bvihar|zivatar|\bonos\b|hofuvas|suru\s+kod|\bkodos|\bkodben\b|"
        r"szellokes|felhoszakad|\bhoseg|kanikula|\bfagy(os|pont)\b|\bhavaz|"
        r"\beso(s|t|re|zik)?\b|\besernyo|\bmeteo"),
    "uzemanyag": re.compile(
        r"benzin|\bdizel|gazolaj|uzemanyag|\btankol|\blpg\b|autogaz|toltoallomas|\b95-os|"
        r"\bliter(e|je|enkent)\s+(a|mennyi)"),
    # a puszta „futár” nem (a Bridge futára a Kommandant gépén)
    "bkk": re.compile(
        r"\bbkk\b|\bbkv\b|\bbusz|villamos|\btroli|\bmetro\b|\bhev\b|megallo|\bjarat(ok|a|on|ot|nak)?\b|"
        r"\bkes(es|ik|nek)|"
        r"menetrend|tomegkozlekedes|kozlekedesi\s+zavar|potlo\s*busz|vaganyzar|futar\s+app|"
        r"\b\d{1,3}[a-z]?-?(as|es|os)\s+(busz|villamos|troli)"),
    "vonat": re.compile(
        r"\bvonat(?!koz)|\bmav\b|mav-?start|\bvolan|intercity|\bvasut|\bhelykozi\b|\belvira\b|vonatinfo|\bgyorsvonat|"
        r"szemelyvonat"),
    # az „M3” lehet metró is (és az „M1” chip): a „-as metró”, „M1 Mac” formát kizárjuk
    "utinfo": re.compile(
        r"utinform|\butinfo\b|\bdugo|torlodas|\butlezar|\blezart\s+ut|\butfelujit|autopalya|\bautout|"
        r"forgalmi\s+(helyzet|rend|korlatoz)|\bterel(es|ik|nek)\b|"
        r"\bm(0|1|3|5|6|7|30|35|43|60|85|86)\b(?!\W*(-?[aeo]s)?\s*(metro|mac|chip|max\b|pro\b|ultra))"),
    "patika": re.compile(r"patika|gyogyszertar|ugyeletes\s+(patika|gyogysz)"),
}
#: indulás: egy megálló és az indulás kérdése („mikor jön”, „mikor indul”, „következő”)
_INDULAS = re.compile(r"mikor\s+(jon|indul|megy)|kovetkezo\s+(busz|villamos|troli|metro|jarat|hev)|\bindulas")


def szandek(szoveg: str) -> list[str]:
    """A témák a Kommandant szövegéből — LLM nélkül, a `TEMAK` sorrendjében. Üres lista: nem ennek a rétegnek szól."""
    s = _ekezet_nelkul(szoveg)
    if not s.strip():
        return []
    kat = {k for k, m in _MINTAK.items() if m.search(s)}
    ki = set()
    if "idojaras" in kat:
        ki.add("idojaras")
    if "uzemanyag" in kat:
        ki.add("uzemanyag")
    if "vonat" in kat:
        ki.add("vonat")
    if "bkk" in kat:
        # a puszta „késik” vonattal: az a MÁV-é; busszal, villamossal, BKK-val a BKK-é
        csak_keses = not re.search(r"\bbkk\b|\bbkv\b|busz|villamos|troli|metro|\bhev\b|megallo|tomegkozlekedes", s)
        if not ("vonat" in kat and csak_keses):
            ki.add("bkk_indulas" if _INDULAS.search(s) else "bkk_zavar")
    if "utinfo" in kat:
        ki.add("utinfo")
    if "patika" in kat:
        ki.add("patika")
    return [t for t in TEMAK if t in ki]


# ══ 2. A HELY ŐRE: a kerületnél pontosabb hely nem mehet ki ═════════════════════════════════════════════════════════

class HelyHiba(ValueError):
    """A kimenő kérés a kerületnél pontosabb helyet vinne ki (irányítószám, házszámos cím, koordináta)."""


#: budapesti irányítószám (1011–1239): önálló négyjegyű szám, 1-gyel kezdve
_IRSZ = re.compile(r"(?<![\d.,:_-])1[0-2]\d{2}(?![\d.,:])")
#: házszámos cím: utcatípus + szám (ékezet nélkül), vagy szám + utcatípus („12. utca” nem, „Fő utca 12” igen)
_CIM = re.compile(r"\b(utca|u\.|ut|utja|setany|ter|tere|korut|krt\.?|koz|fasor|lakotelep|liget|sor|rakpart|"
                  r"park|dulo|lejto|lepcso)\s*\d+")
#: koordináta: tizedestört legalább három tizedesjeggyel (47.497, 19,040)
_KOORD = re.compile(r"\b\d{1,3}[.,]\d{3,}\b")
_KOORD_NEVEK = {"lat", "lon", "lng", "latitude", "longitude", "latspan", "lonspan", "radius", "coords", "bbox"}
#: amit nem nézünk (kulcs, idő): a kulcs titok, az idő epoch-szám
_ATLATOTT = {"key", "time", "start", "end", "version", "appversion"}


def hely_hiba(szoveg: str) -> str:
    """Az ok, ha egy szabad szöveg (megállónév, járat) a kerületnél pontosabb helyet visz — különben üres."""
    s = _ekezet_nelkul(szoveg)
    if _IRSZ.search(s):
        return "irányítószám"
    if _CIM.search(s):
        return "házszámos cím"
    if _KOORD.search(s):
        return "koordináta"
    return ""


def kimeno_ellenor(url: str, params=None) -> None:
    """Minden kimenő kérés előtt: a kerületnél pontosabb hely (irányítószám, házszámos cím, koordináta) nem mehet ki.
    A kulcsot és az időt nem nézi. Hibánál `HelyHiba` — a kérés el sem indul."""
    r = urlsplit(url)
    parok = list(parse_qsl(r.query, keep_blank_values=True))
    if isinstance(params, dict):
        parok += [(k, v) for k, v in params.items()]
    elif params:
        parok += list(params)
    for k, v in parok:
        kk = str(k).lower()
        if kk in _KOORD_NEVEK:
            raise HelyHiba(f"koordináta-paraméter ({kk})")
        if kk in _ATLATOTT:
            continue
        ok = hely_hiba(str(v))
        if ok:
            raise HelyHiba(f"{ok} a(z) „{kk}” paraméterben")
    ok = hely_hiba(r.path.replace("_", " ").replace("/", " "))
    if ok and ok != "irányítószám":
        raise HelyHiba(f"{ok} az útvonalban")


# ══ 3. HTTP (egy helyen: az ŐR, a gyorsítótár és a titok-kímélő hibaszöveg) ════════════════════════════════════════

async def _valodi_get(url: str, params, ido: float) -> tuple[int, bytes]:
    import httpx
    async with httpx.AsyncClient(timeout=ido, follow_redirects=True, headers={"User-Agent": UA}) as c:
        async with c.stream("GET", url, params=params) as v:
            darabok, n = [], 0
            async for d in v.aiter_bytes():
                n += len(d)
                if n > MAX_VALASZ_BAJT:
                    raise ValueError("túl nagy válasz")
                darabok.append(d)
            return v.status_code, b"".join(darabok)


#: a tesztek ezt cserélik (a tesztkészlet hálózat nélkül fut); (url, params, ido) → (status, törzs)
_HTTP = _valodi_get
_TAR: dict[str, tuple[float, int, bytes]] = {}


class ForrasHiba(Exception):
    """A forrás nem adott használható választ — az ok a Kommandantnak szól (titok, URL nélkül)."""


async def _get(url: str, params=None, *, ttl: float = 0.0, ido: float = HIVAS_IDO_S) -> bytes:
    kimeno_ellenor(url, params)
    kulcs = url + "?" + "&".join(f"{k}={v}" for k, v in (params.items() if isinstance(params, dict) else params or ())
                                 if str(k).lower() != "key")
    most = time.monotonic()
    if ttl and kulcs in _TAR and most - _TAR[kulcs][0] < ttl:
        return _TAR[kulcs][2]
    try:
        status, torzs = await _HTTP(url, params, ido)
    except asyncio.TimeoutError:
        raise ForrasHiba(f"a forrás {int(ido)} mp alatt nem válaszolt") from None
    except Exception as e:  # noqa: BLE001 — a hibaszöveg URL-t (és benne kulcsot) vihetne: csak a típus megy tovább
        raise ForrasHiba(f"a forrás nem érhető el ({type(e).__name__})") from None
    if status == 401 or status == 403:
        raise ForrasHiba(f"a forrás elutasította a kérést (HTTP {status} — a kulcs hiányzik vagy érvénytelen)")
    if status >= 400:
        raise ForrasHiba(f"a forrás hibát adott (HTTP {status})")
    if ttl:
        _TAR[kulcs] = (most, status, torzs)
    return torzs


# ══ 4. A VÁLASZ EGY RÉTEGE ════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Blokk:
    tema: str
    forras: str
    link: str
    allapot: str = "ismeretlen"          # rendben | ismeretlen | nincs_bekotve
    adat_ideje: str = ""                 # ahogy a forrás közli (kiadás, hét, szerveridő)
    lekerdezve: str = ""
    becsult: str = ""                    # „nem …” / „igen — …”
    sorok: list = field(default_factory=list)
    szo_szerint: str = ""                # a HungaroMet meteorológusának szövege, VÁLTOZTATÁS NÉLKÜL
    ok: str = ""                         # az „ismeretlen” / „nincs bekötve” oka
    teendo: str = ""
    hivatkozas: str = ""                 # a feltétel által előírt forrásjelölés

    def kimenet(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in ("", [], None)}


# ══ 5. IDŐJÁRÁSI VESZÉLYJELZÉS — HungaroMet, odp.met.hu ═══════════════════════════════════════════════════════════

#: a kiadás ismert része: a fejléc és a három szótár (terület, jelenség, kép). Ami ezen kívül van, az „ismeretlen”.
_ODP_FEJ = {"issued", "expires", "sender", "status", "msgType", "lang", "identifier", "note", "leveloverone"}
_ODP_SZOTAR = {"msgAreas": ("msgArea", {"code"}), "eventtypes": ("eventtype", {"code", "name"}),
               "msgImages": ("msgImg", {"code", "name"})}
_ODP_MAPPAK = {"riasztas": "wahx", "ma": "wbhx", "holnap": "wchx"}
_ODP_NEV = re.compile(r"\b(w[a-e]hx|iRhh)(\d{8})_(\d{4})\.(xml|txt)\.zip\b")


def _odp_legujabb(lista_html: str, elotag: str) -> tuple[str, datetime] | None:
    """A mappa-lista legfrissebb fájlja (név, kiadás UTC) — a fájlnév a kiadás ideje (UTC)."""
    legjobb = None
    for m in _ODP_NEV.finditer(lista_html):
        if m.group(1) != elotag:
            continue
        try:
            t = datetime.strptime(m.group(2) + m.group(3), "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if legjobb is None or t > legjobb[1]:
            legjobb = (m.group(0), t)
    return legjobb


def _zipbol(torzs: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(torzs)) as z:
        tagok = [i for i in z.infolist() if not i.is_dir()]
        if not tagok or tagok[0].file_size > 2_000_000:
            raise ForrasHiba("a kiadás csomagja üres vagy túl nagy")
        return z.read(tagok[0])


def figyelmeztetes_xml(xml: bytes) -> dict:
    """Egy kiadás (wahx/wbhx/wchx) a szótárral és az ismert-szerkezet ítélettel. Sosem találgat."""
    if b"<!DOCTYPE" in xml[:2000] or b"<!ENTITY" in xml[:4000]:
        raise ForrasHiba("a kiadás DOCTYPE-ot vagy entitást tartalmaz — nem olvasom")
    gy = ET.fromstring(xml)
    d: dict = {"ismeretlen_elemek": [], "teruletek": {}, "jelensegek": {}}
    for e in gy:
        if e.tag in _ODP_FEJ:
            d[e.tag] = (e.text or "").strip()
            if e.tag == "issued":
                d["issued_utc"] = (e.get("code") or "").strip()
            if set(e.attrib) - {"code"} or len(e):
                d["ismeretlen_elemek"].append(e.tag + "*")
        elif e.tag in _ODP_SZOTAR:
            gyerek, attr = _ODP_SZOTAR[e.tag]
            for c in e:
                if c.tag != gyerek or set(c.attrib) - attr or len(c):
                    d["ismeretlen_elemek"].append(f"{e.tag}/{c.tag}")
                    continue
                if e.tag == "msgAreas":
                    d["teruletek"][c.get("code")] = (c.text or "").strip()
                elif e.tag == "eventtypes":
                    d["jelensegek"][c.get("code")] = (c.text or "").strip()
        else:
            d["ismeretlen_elemek"].append(e.tag)
    d["ismert_ures"] = not d["ismeretlen_elemek"] and str(d.get("leveloverone", "")).lower() == "no"
    return d


def _irhh_dekod(b: bytes) -> str:
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        s = b.decode("iso-8859-2", errors="replace")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(x.rstrip() for x in s.strip().split("\n"))[:2500]


async def _odp_kiadas(mappa: str, elotag: str) -> tuple[str, datetime, bytes]:
    lista = (await _get(ODP + mappa + "/", ttl=120)).decode("utf-8", errors="replace")
    leg = _odp_legujabb(lista, elotag)
    if not leg:
        raise ForrasHiba(f"a(z) {mappa} mappában nincs kiadás")
    nev, t = leg
    return nev, t, _zipbol(await _get(ODP + mappa + "/" + nev, ttl=600))


def _datum_szoveg(expires: str) -> str:
    """„20261130” → „2026-11-30”; a „visszavonásig” változatlan."""
    e = str(expires or "").strip()
    return f"{e[:4]}-{e[4:6]}-{e[6:8]}" if re.fullmatch(r"\d{8}", e) else e


def _lejart(expires: str, ma: date) -> bool:
    try:
        return datetime.strptime(expires.strip(), "%Y%m%d").date() < ma
    except ValueError:
        return False                    # „visszavonásig”


def _kiadas_sor(cim: str, d: dict, nev: str, t: datetime, ma: date, budapest: bool) -> tuple[str, bool]:
    """Egy kiadás egy sora és hogy biztos-e (az ismeretlen szerkezet és a lejárt kiadás nem biztos)."""
    kiadva = d.get("issued") or _helyi(t)
    ervenyes = _datum_szoveg(d.get("expires") or "?")
    if _lejart(d.get("expires") or "", ma):
        return (f"{cim}: ismeretlen — a legfrissebb kiadás ({nev}, {kiadva}) lejárt ({ervenyes}); újabbat a "
                f"HungaroMet még nem tett közzé"), False
    if d["ismert_ures"]:
        hol = "— Budapest sem" if budapest else "az országban"
        return f"{cim}: nincs jelölt terület {hol}. Kiadva: {kiadva}; érvényes: {ervenyes}.", True
    mi = ", ".join(sorted(set(d["ismeretlen_elemek"]))) or "leveloverone=" + str(d.get("leveloverone"))
    logger.warning("itthon: a HungaroMet %s kiadásában új szerkezet: %s", nev[:4], mi)
    return (f"{cim}: ismeretlen — a kiadásban figyelmeztetés-adat van ({nev}, {kiadva}), de a szerkezetét a Bridge "
            f"még nem ismeri; a meteorológus szövege lent, a térkép: {METHU_TERKEP}"), False


async def idojaras(*, most: datetime | None = None) -> Blokk:
    most = most or _most()
    ma = most.astimezone(_bp()).date()
    b = Blokk("idojaras", "HungaroMet Nonprofit Zrt. — Meteorológiai Adattár (odp.met.hu)", ODP,
              lekerdezve=_iso(most), hivatkozas=ODP_HIVATKOZAS,
              becsult="nem — a meteorológus kiadása (az előrejelzés bizonytalanságával: a riasztás nem garantálja a "
                      "jelenséget a terület minden pontján)")
    feladatok = {k: _odp_kiadas(_ODP_MAPPAK[k], _ODP_MAPPAK[k]) for k in _ODP_MAPPAK}
    feladatok["szoveg"] = _odp_kiadas("iRhh/txt", "iRhh")
    kesz = await asyncio.gather(*feladatok.values(), return_exceptions=True)
    eredm = dict(zip(feladatok, kesz))
    cimek = {"riasztas": "Riasztás (most és a következő 3 óra, járási szint)",
             "ma": "Figyelmeztető előrejelzés MA (megyei szint)",
             "holnap": "Figyelmeztető előrejelzés HOLNAP (megyei szint)"}
    biztos, idok = 0, []
    for k, cim in cimek.items():
        r = eredm[k]
        if isinstance(r, BaseException):
            b.sorok.append(f"{cim}: ismeretlen — {_ok(r)}")
            continue
        nev, t, xml = r
        try:
            d = figyelmeztetes_xml(xml)
        except (ET.ParseError, ForrasHiba) as e:
            b.sorok.append(f"{cim}: ismeretlen — a kiadás nem olvasható ({_ok(e)})")
            continue
        if k == "riasztas" and BUDAPEST_RIASZTAS_KOD not in d["teruletek"]:
            b.sorok.append(f"{cim}: ismeretlen — a kiadás területlistájában nincs Budapest (kód 101)")
            continue
        sor, ok = _kiadas_sor(cim, d, nev, t, ma, budapest=(k == "riasztas"))
        b.sorok.append(sor)
        biztos += ok
        idok.append(f"{k} kiadva {d.get('issued') or _helyi(t)}")
    sz = eredm["szoveg"]
    if isinstance(sz, BaseException):
        b.sorok.append(f"A meteorológus szöveges figyelmeztetése: ismeretlen — {_ok(sz)}")
    else:
        nev, t, nyers = sz
        b.szo_szerint = _irhh_dekod(nyers)
        idok.append(f"szöveg kiadva {_helyi(t)}")
        kor_ora = (most - t).total_seconds() / 3600
        if kor_ora > 30:
            b.sorok.append(f"A szöveges figyelmeztetés {int(kor_ora)} órás: újabbat a HungaroMet még nem tett közzé.")
    if biztos or b.szo_szerint:
        b.allapot = "rendben"
    else:
        b.ok = "egyik kiadás sem volt olvasható"
    # azonos kiadási idő egyszer: „riasztas, ma, holnap kiadva 2026-11-30 05:26 (04:26 UTC)”
    csop: dict[str, list[str]] = {}
    for x in idok:
        mi, ido = x.split(" kiadva ", 1)
        csop.setdefault(ido, []).append(mi)
    b.adat_ideje = "; ".join(f"{', '.join(mik)} kiadva {ido}" for ido, mik in csop.items())
    return b


# ══ 6. ÜZEMANYAG — EU Weekly Oil Bulletin, a magyar sor ════════════════════════════════════════════════════════════

_WOB_LINK = re.compile(r'href="([^"]*/document/download/[0-9a-f-]+_en\?filename=[^"]*prices%20with%20taxes[^"]*)"',
                       re.IGNORECASE)
#: (oszlop, név) a „Prices with taxes” lapon; az egység 1000 liter (EUR)
_WOB_OSZLOPOK = ((1, "Euro-super 95 (benzin)"), (2, "gázolaj"), (6, "autógáz (LPG)"))


def wob_hu(xlsx: bytes) -> tuple[date, dict[str, float]]:
    """A Weekly Oil Bulletin „Prices with taxes” lapjáról a dátum és a magyar sor (EUR / 1000 liter)."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    datum, hu = None, None
    for i, sor in enumerate(ws.iter_rows(values_only=True)):
        if not sor:
            continue
        if datum is None and isinstance(sor[0], datetime):
            datum = sor[0].date()
        if isinstance(sor[0], str) and sor[0].strip().lower() == "hungary":
            hu = sor
            break
        if i > 80:
            break
    if datum is None or hu is None:
        raise ForrasHiba("a táblában nincs dátum vagy magyar sor")
    arak = {}
    for oszlop, nev in _WOB_OSZLOPOK:
        v = hu[oszlop] if len(hu) > oszlop else None
        if isinstance(v, (int, float)) and 300 <= float(v) <= 5000:        # hihető ár EUR / 1000 l
            arak[nev] = float(v)
    if not arak:
        raise ForrasHiba("a magyar sorban nincs hihető ár")
    return datum, arak


async def _mnb_eur() -> tuple[float, str] | None:
    """Az MNB hivatalos EUR-árfolyama a StatDatából (1 EUR = x Ft, dátum) — ha nem elérhető: None."""
    try:
        import _statdata_client as sd
        d = await asyncio.wait_for(sd.mnb_rates(mode="current", currencies="EUR"), 20)
    except Exception as e:  # noqa: BLE001
        logger.info("itthon: MNB-árfolyam nem elérhető (%s)", type(e).__name__)
        return None
    if isinstance(d, str):
        try:
            d = json.loads(d)
        except ValueError:
            return None
    r = (d or {}).get("rates") if isinstance(d, dict) else None
    ertek = None
    if isinstance(r, list):
        ertek = next((x.get("rate") for x in r
                      if isinstance(x, dict) and str(x.get("currency")).upper() == "EUR"), None)
    elif isinstance(r, dict):
        ertek = r.get("EUR")
    try:
        ertek = float(ertek)
    except (TypeError, ValueError):
        return None
    if not 200 <= ertek <= 700:
        return None
    return ertek, str(d.get("date") or "")


def _szam(x: float, tizedes: int) -> str:
    return f"{x:,.{tizedes}f}".replace(",", " ").replace(".", ",")


async def uzemanyag(*, most: datetime | None = None) -> Blokk:
    most = most or _most()
    b = Blokk("uzemanyag", "Európai Bizottság — Weekly Oil Bulletin (a magyar hatóság heti jelentése)", WOB_LAP,
              lekerdezve=_iso(most), hivatkozas=WOB_HIVATKOZAS)
    try:
        lap = (await _get(WOB_LAP, ttl=6 * 3600)).decode("utf-8", errors="replace")
        m = _WOB_LINK.search(lap)
        url = m.group(1).replace("&amp;", "&") if m else WOB_TARTALEK
        if url.startswith("/"):
            url = "https://energy.ec.europa.eu" + url
        datum, arak = wob_hu(await _get(url, ttl=6 * 3600))
    except Exception as e:  # noqa: BLE001 — bármely hiba: ismeretlen, sosem nulla
        b.ok = _ok(e)
        b.sorok.append(f"Az üzemanyag heti országos átlagára: ismeretlen — {b.ok}")
        return b
    arf = await _mnb_eur()
    reszek = []
    for nev, eur1000 in arak.items():
        r = f"{nev}: {_szam(eur1000 / 1000, 3)} EUR/l"
        if arf:
            r += f" (≈ {_szam(eur1000 / 1000 * arf[0], 0)} Ft/l*)"
        reszek.append(r)
    b.sorok.append("Országos heti átlagár, adóval: " + "; ".join(reszek) + ".")
    if arf:
        b.sorok.append(f"* Forintban: átszámítva az MNB {arf[1] or 'mai'} hivatalos árfolyamával (1 EUR = "
                       f"{_szam(arf[0], 2)} Ft) — becsült, a Bizottság a saját heti árfolyamával számolt.")
        b.becsult = "az EUR-ár nem (hivatalos heti átlag); a forintár igen (átszámítás)"
    else:
        b.sorok.append("A forintár ismeretlen: az MNB-árfolyam most nem érhető el (a StatData nem válaszolt).")
        b.becsult = "nem — hivatalos heti átlag (EUR)"
    regi = (most.astimezone(_bp()).date() - datum).days
    b.sorok.append(f"Az adat hete: {datum.isoformat()} (hétfői ár; a Bizottság csütörtökön közli). Ez országos átlag, "
                   f"nem egy kút ára." + (f" Figyelem: {regi} napos adat." if regi > 10 else ""))
    b.sorok.append("Napi kútárra hivatalos gépi forrás nincs; a holtankoljak.hu magánportál, a feltétele tiltja az "
                   "adat átvételét.")
    b.allapot, b.adat_ideje = "rendben", f"{datum.isoformat()} hete"
    return b


# ══ 7. BKK — zavarok és indulások (FUTÁR API, kulccsal) ════════════════════════════════════════════════════════════

def _bkk_kulcs() -> str:
    return os.environ.get(BKK_KULCS_ENV, "").strip()


def _bkk_nincs_kulcs(tema: str, most: datetime) -> Blokk:
    return Blokk(tema, "BKK Zrt. — FUTÁR (opendata.bkk.hu)", BKK_PORTAL, allapot="nincs_bekotve",
                 lekerdezve=_iso(most), hivatkozas=BKK_HIVATKOZAS,
                 ok=("nincs BKK API-kulcs: a valós idejű adat (zavar, indulás) csak érvényes kulccsal olvasható "
                     f"(`{BKK_KULCS_ENV}`)"),
                 teendo=f"a kulcsot a Kommandant igényli regisztrációval: {BKK_KULCSKERES}; addig: https://bkk.hu/",
                 sorok=["ismeretlen — nincs BKK API-kulcs (a kulcs igénylése a Kommandant döntése)."])


def _ford(t) -> str:
    """TranslatedString → magyar szöveg (vagy az első fordítás)."""
    if isinstance(t, str):
        return t.strip()
    if not isinstance(t, dict):
        return ""
    tr = t.get("translations") or {}
    return str(tr.get("hu") or t.get("someTranslation") or next(iter(tr.values()), "") or "").strip()


def _ep(x) -> datetime | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if x > 10_000_000_000:               # ezredmásodperc
        x /= 1000
    return datetime.fromtimestamp(x, timezone.utc)


def _bkk_json(torzs: bytes) -> dict:
    try:
        d = json.loads(torzs.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ForrasHiba("a FUTÁR válasza nem JSON") from None
    if not isinstance(d, dict) or d.get("code") not in (200, "200"):
        raise ForrasHiba(f"a FUTÁR hibakódot adott ({(d or {}).get('code')}: {str((d or {}).get('text'))[:80]})")
    return d


def _bkk_alap() -> list[tuple[str, str]]:
    return [("key", _bkk_kulcs()), ("version", "4"), ("appVersion", "claus-bridge-itthon"),
            ("includeReferences", "true")]


async def bkk_zavarok(jarat: str = "", *, most: datetime | None = None) -> Blokk:
    most = most or _most()
    if not _bkk_kulcs():
        return _bkk_nincs_kulcs("bkk_zavar", most)
    b = Blokk("bkk_zavar", "BKK Zrt. — FUTÁR, közlekedési zavarok", "https://bkk.hu/", lekerdezve=_iso(most),
              hivatkozas=BKK_HIVATKOZAS, becsult="nem — a BKK közleménye")
    params = _bkk_alap() + [("filterClosed", "true"), ("minResult", "10")]
    if jarat.strip():
        if hely_hiba(jarat):
            b.ok = "a járatszűrő helyet vinne ki — nem küldöm el (lakóhely-szabály)"
            b.sorok.append(f"ismeretlen — {b.ok}")
            return b
        params.append(("query", jarat.strip()[:40]))
    try:
        d = _bkk_json(await _get(BKK_API + "alert-search", params, ttl=60))
    except Exception as e:  # noqa: BLE001
        b.ok = _ok(e)
        b.sorok.append(f"ismeretlen — {b.ok}")
        return b
    data = d.get("data") or {}
    ids = ((data.get("entry") or {}).get("alertIds") or [])
    refs = (data.get("references") or {})
    alerts, routes = refs.get("alerts") or {}, refs.get("routes") or {}
    b.adat_ideje = _helyi(_ep(d.get("currentTime")) or most) + " (a FUTÁR szerverideje)"
    if not ids:
        b.sorok.append("A FUTÁR most nem közöl aktív zavart" + (f" a(z) {jarat.strip()} járatra." if jarat.strip()
                                                                  else "."))
    for i in ids[:8]:
        a = alerts.get(i) or {}
        cim = _ford(a.get("header")) or i
        jaratok = [str((routes.get(r) or {}).get("shortName") or "") for r in (a.get("routeIds") or [])]
        jaratok = [j for j in jaratok if j][:8]
        tol, ig = _ep(a.get("start")), _ep(a.get("end"))
        ido = (f"{_helyi(tol)} – {_helyi(ig) if ig else 'visszavonásig'}" if tol else "")
        b.sorok.append(f"• {cim}" + (f" [{', '.join(jaratok)}]" if jaratok else "") + (f" ({ido})" if ido else ""))
    b.allapot = "rendben"
    return b


async def bkk_indulasok(megallo: str, *, most: datetime | None = None) -> Blokk:
    most = most or _most()
    if not _bkk_kulcs():
        return _bkk_nincs_kulcs("bkk_indulas", most)
    b = Blokk("bkk_indulas", "BKK Zrt. — FUTÁR, indulások", "https://futar.bkk.hu/", lekerdezve=_iso(most),
              hivatkozas=BKK_HIVATKOZAS)
    m = re.sub(r"\s+", " ", str(megallo or "")).strip()[:60]
    if not m:
        b.ok = "nincs megadva megálló"
        b.sorok.append("ismeretlen — melyik megálló? (a nevét kérem, címet nem)")
        return b
    ok = hely_hiba(m)
    if ok:
        b.ok = f"a megálló helyett {ok} — ezt nem küldöm el (lakóhely-szabály); a megálló nevét add meg"
        b.sorok.append(f"ismeretlen — {b.ok}")
        return b
    try:
        k = _bkk_json(await _get(BKK_API + "search", _bkk_alap() + [("query", m), ("minResult", "5")], ttl=3600))
        kdat = k.get("data") or {}
        stop_ids = list((kdat.get("entry") or {}).get("stopIds") or [])
        stops = ((kdat.get("references") or {}).get("stops") or {})
        nev = _ekezet_nelkul(m)
        egyezo = [s for s in stop_ids if _ekezet_nelkul((stops.get(s) or {}).get("name", "")) == nev]
        valasztott = (egyezo or stop_ids)[:4]
        if not valasztott:
            b.allapot = "rendben"
            b.sorok.append(f"A FUTÁR nem adott megállót erre a névre: „{m}”. Pontosabb megállónév kell.")
            return b
        p = _bkk_alap() + [("stopId", s) for s in valasztott] + [
            ("minutesBefore", "0"), ("minutesAfter", "40"), ("limit", "12"), ("onlyDepartures", "true")]
        d = _bkk_json(await _get(BKK_API + "arrivals-and-departures-for-stop", p))
    except Exception as e:  # noqa: BLE001
        b.ok = _ok(e)
        b.sorok.append(f"ismeretlen — {b.ok}")
        return b
    data = d.get("data") or {}
    refs = data.get("references") or {}
    trips, routes = refs.get("trips") or {}, refs.get("routes") or {}
    megallo_nev = (stops.get(valasztott[0]) or {}).get("name") or m
    b.adat_ideje = _helyi(_ep(d.get("currentTime")) or most) + " (a FUTÁR szerverideje)"
    van_becsles = False
    for st in ((data.get("entry") or {}).get("stopTimes") or [])[:12]:
        terv, becs = _ep(st.get("departureTime")), _ep(st.get("predictedDepartureTime"))
        ido = becs or terv
        if not ido:
            continue
        trip = trips.get(st.get("tripId")) or {}
        jarat = str((routes.get(trip.get("routeId")) or {}).get("shortName") or "?")
        cel = st.get("stopHeadsign") or trip.get("tripHeadsign") or ""
        if becs:
            van_becsles = True
            elt = round((becs - terv).total_seconds() / 60) if terv else None
            jel = "valós idejű becslés" + (f", {elt:+d} perc a menetrendhez" if elt else "")
        else:
            jel = "menetrend szerint"
        b.sorok.append(f"• {jarat} → {cel}: {ido.astimezone(_bp()).strftime('%H:%M')} ({jel})")
    if len(b.sorok) == 0:
        b.sorok.append(f"{megallo_nev}: a következő 40 percben a FUTÁR nem közöl indulást.")
    else:
        b.sorok.insert(0, f"{megallo_nev} — indulások a következő 40 percben:")
    b.becsult = ("igen — a „valós idejű becslés” a FUTÁR előrejelzése; a többi a menetrend" if van_becsles
                 else "nem — menetrend szerinti idők")
    b.allapot = "rendben"
    return b


# ══ 8. A NEM BEKÖTÖTT TÉMÁK ═══════════════════════════════════════════════════════════════════════════════════════

def nem_bekotott(tema: str, *, most: datetime | None = None) -> Blokk:
    n = NEM_BEKOTOTT[tema]
    return Blokk(tema, n["forras"], n["link"], allapot="nincs_bekotve", lekerdezve=_iso(most or _most()),
                 ok=n["ok"], teendo=n["teendo"], sorok=[f"ismeretlen — a Bridge nem olvassa: {n['ok']}."])


# ══ 9. ÖSSZERAKÁS ═════════════════════════════════════════════════════════════════════════════════════════════════

def _ok(e: BaseException) -> str:
    if isinstance(e, (ForrasHiba, HelyHiba)):
        return str(e)
    if isinstance(e, asyncio.TimeoutError):
        return f"a forrás {int(RETEG_IDO_S)} mp alatt nem válaszolt"
    return f"a forrás nem olvasható ({type(e).__name__})"


ALLAPOT_SZO = {"rendben": "", "ismeretlen": " — ISMERETLEN", "nincs_bekotve": " — NINCS BEKÖTVE"}


def osszeall(blokkok: list[Blokk], most: datetime) -> str:
    """A `valasz`: rétegenként a tartalom, a forrás, az adat ideje, a lekérdezés ideje és hogy becsült-e."""
    s = [f"ITTHON — {_helyi(most)} (Budapest)"]
    for b in blokkok:
        s.append("")
        s.append(f"▸ {TEMAK[b.tema][0].upper() + TEMAK[b.tema][1:]}{ALLAPOT_SZO.get(b.allapot, '')}")
        s += [f"  {x}" for x in b.sorok]
        if b.szo_szerint:
            s.append("  A HungaroMet szöveges figyelmeztetése (szó szerint, változtatás nélkül):")
            s += [f"  │ {x}" if x else "  │" for x in b.szo_szerint.split("\n")]
        if b.teendo:
            s.append(f"  Teendő: {b.teendo}.")
        lab = [f"Forrás: {b.forras} — {b.link}"]
        if b.adat_ideje:
            lab.append(f"adat: {b.adat_ideje}")
        lab.append(f"lekérdezve: {b.lekerdezve}")
        if b.becsult:
            lab.append(f"becsült: {b.becsult}")
        s.append("  " + " · ".join(lab))
        if b.hivatkozas:
            s.append(f"  {b.hivatkozas}")
    ki = "\n".join(s)
    # kódkapu: az ismeretlen nem „nincs adat” és nem nulla
    return re.sub(r"nincs\s+adat\w*", "a forrás nem közölt értéket", ki, flags=re.IGNORECASE)


async def _reteg(tema: str, a: dict, most: datetime) -> Blokk:
    if tema == "idojaras":
        return await idojaras(most=most)
    if tema == "uzemanyag":
        return await uzemanyag(most=most)
    if tema == "bkk_zavar":
        return await bkk_zavarok(str(a.get("jarat") or ""), most=most)
    if tema == "bkk_indulas":
        return await bkk_indulasok(str(a.get("megallo") or ""), most=most)
    return nem_bekotott(tema, most=most)


async def itthon(temak, args: dict | None = None, *, most: datetime | None = None) -> dict:
    """A rétegek egyszerre, rétegenként határidővel. Sosem dob: a kiesett réteg „ismeretlen”."""
    most = most or _most()
    a = args or {}
    temak = [t for t in TEMAK if t in set(temak or ())] or list(ALAP_TEMAK)

    async def egy(t):
        try:
            return await asyncio.wait_for(_reteg(t, a, most), RETEG_IDO_S)
        except Exception as e:  # noqa: BLE001
            nev = NEM_BEKOTOTT.get(t, {}).get("forras") or TEMAK[t]
            return Blokk(t, nev, "", lekerdezve=_iso(most), ok=_ok(e), sorok=[f"ismeretlen — {_ok(e)}"])

    blokkok = list(await asyncio.gather(*(egy(t) for t in temak)))
    for b in blokkok:
        logger.info("itthon: %s → %s", b.tema, b.allapot)        # a kérés (megálló, kulcs) nem kerül naplóba
    try:
        import nyom
        nyom.jel("itthon", {"temak": temak, "allapot": {b.tema: b.allapot for b in blokkok}})
    except Exception:  # noqa: BLE001
        pass
    return {"itthon": 1, "temak": temak, "valasz": osszeall(blokkok, most),
            "retegek": [b.kimenet() for b in blokkok], "szabaly": SZABALY}


# ══ 10. A FELDWEBEL ÉS A LEUTNANT ESZKÖZE ══════════════════════════════════════════════════════════════════════════

ITTHON_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": (
        "ITTHON — hazai „itt és most” hivatalos forrásból: időjárási veszélyjelzés (HungaroMet), üzemanyag heti "
        "országos átlagára (EU Oil Bulletin), BKK-zavar és -indulás (FUTÁR). MÁV, Volán, Útinform, patika: a válasz "
        "kimondja, miért nincs. Paraméter nélkül a mostani üzenet dönt. A `valasz` mezőt add tovább VÁLTOZATLANUL "
        "(a HungaroMet szövege csak szó szerint közölhető)."),
    "parameters": {"type": "object", "properties": {
        "tema": {"type": "array", "items": {"type": "string", "enum": list(TEMAK)}},
        "megallo": {"type": "string", "description": "BKK-megálló NEVE (címet ne)"},
        "jarat": {"type": "string", "description": "BKK-járat, pl. 200E"},
    }}}}


def eszkoz_definiciok() -> list:
    """Nyilvános adat: minden modellnek (kínai modellnek is) — a hely legfeljebb „Budapest”."""
    return [ITTHON_DEF]


def _hiba(s: str) -> str:
    return json.dumps({"error": s}, ensure_ascii=False)


async def hiv(args: dict | None, *, kor: dict | None = None, most: datetime | None = None) -> str:
    """A Feldwebel (és a Leutnant) `itthon` hívása. Téma nélkül a Kommandant mostani üzenete (`kor["text"]`) dönt."""
    a = args if isinstance(args, dict) else {}
    temak = [t for t in (a.get("tema") or []) if t in TEMAK] if isinstance(a.get("tema"), list) else []
    if isinstance(a.get("tema"), str) and a["tema"] in TEMAK:
        temak = [a["tema"]]
    if not temak:
        temak = szandek(str((kor or {}).get("text") or ""))
    megallo_hianyzik = "bkk_indulas" in temak and not str(a.get("megallo") or "").strip()
    if megallo_hianyzik:
        # megálló nélkül nincs indulás: a zavarok jönnek, és a válasz visszakérdez (címet nem kérünk)
        temak = [t for t in temak if t != "bkk_indulas"]
        if "bkk_zavar" not in temak:
            temak.append("bkk_zavar")
    try:
        d = await itthon(temak, a, most=most)
    except Exception as e:  # noqa: BLE001
        logger.error("itthon: hiba: %s", type(e).__name__)
        return _hiba(f"az Itthon-réteg most nem futott le: {type(e).__name__}")
    if megallo_hianyzik:
        d["valasz"] += "\n\nIndulásokhoz a megálló NEVE kell (címet ne küldj): kérdezz vissza, melyik megálló."
    return json.dumps(d, ensure_ascii=False)


#: Három IDEIGLENES próbakérdés (11-30) — a Kommandant valódi kérdései jönnek a helyükre. Mindegyik regressziós próba
#: (tests/test_itthon.py): a szándék előtölti az eszközt, a témák rögzítettek, és a kimenő kérésben nincs hely.
PROBA_KERDESEK: tuple[dict, ...] = (
    {"tema": "időjárási veszély", "ideiglenes": True,
     "kerdes": "Lesz ma valami veszélyes idő Budapesten? Van zivatar- vagy ónos eső riasztás?",
     "temak": ["idojaras"]},
    {"tema": "üzemanyagár", "ideiglenes": True,
     "kerdes": "Mennyi most a benzin és a gázolaj ára? Holnap tankolnék.",
     "temak": ["uzemanyag"]},
    {"tema": "közlekedés", "ideiglenes": True,
     "kerdes": "Van valami zavar a BKK-nál a 200E busszal? És mi a helyzet a vonatokkal, késik az Intercity?",
     "temak": ["bkk_zavar", "vonat"]},
)
