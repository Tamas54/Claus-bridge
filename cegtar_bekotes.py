"""CÉGTÁR VISSZAKÖTVE (2026-11-30, Opus-prompt 12/1) — a mindennapi rétegek első tagja: cégadat a Feldwebelnek és a
Leutnantnak, szerződés, számla vagy telefonos megbízás (11) előtt.

MI EZ
-----
A Kommandant CégTár MCP-je (`~/cégtármcp`, 2026-03-20) a `kulso_mcp.SZERVEREK` beépített sora (`cegtar`): egy eszköz
(`{eszkoz, parameterek}`), halasztva. Ez a modul a réteg KERETE a szerver köré — a szerver adatot ad, az ügynök
gondolkodik (a StatData mintája):
  * FORRÁS ÉS IDŐPONT minden válaszon: az eszköz neve szerint a forrás (OpenCorporates, GLEIF, VIES, Companies House,
    Brønnøysund, SEC) a címével, és a lekérdezés ideje (UTC). Az adat saját dátuma a szerver szövegében, ahol a
    forrás megadja.
  * „ISMERETLEN”, NEM ÜRES ÉS NEM NULLA: a szerver hibája (❌), a hiányzó forráskulcs, az elérhetetlen szerver, a rossz
    paraméter → `allapot: "ismeretlen"` és az ok. A „nincs találat” külön állapot: a forrás nem talált egyezést, ami
    nem bizonyítja, hogy a cég nem létezik.
  * AMIT A RÉTEG NEM FED (`NEM_FEDI`), minden válaszon: köztartozás, éves beszámoló és mérleg, a felszámolás hivatalos
    közleménye.
  * ALTCHA (`cegtar_mcp_ebeszamolo_altcha` jegyzet, 11-28): az e-beszámoló keresője gépi ellenőrzést kér, ezért a
    `cegtar_hu_beszamolo` és a `cegtar_hu_merleg` szkriptből nem keres. A Feldwebel nem látja őket (`tiltott`); ha
    mégis kéri, a válasz hálózat nélkül kimondja az okot és a teendőt (a Kommandant Chrome-ban keres).

KULCS ÉS CÍM: `CEGTAR_MCP_URL` és `CEGTAR_MCP_KEY` (Railway-változó). A CégTár szervere 11-30 óta ugyanezt a kulcsot
várja (`Authorization: Bearer`, a `feat/bridge-kulcs` ágon). Bármelyik hiányzik, az eszköz nem jelenik meg.

BIZALMI OSZTÁLY: `olvas` (`bizalom.ESZKOZ_OSZTALY`). A cégadat nyilvános: kínai modell is kaphatja, ha a kérdés nem
személyes. Ha a kérdés a Kommandant SAJÁT ügye (akinek fizet, akivel szerződik, a partnere, a számlája — `szemelyes`),
a kör védett a meglévő személyes-szabály szerint (`responder`: `vedett`): csak Claude-dal megy, SiliconFlow-tartalék
és kínai ügynök nélkül. A kérdés a személyes, nem az adat — ezért a jel a kérdésből jön, nem a válaszból.

ELŐTÖLTÉS (LLM nélkül): a cégadat kimondott szándékára (`szandek`) a rejtett `cegtar` kategória — egy eszköz, a stabil
előtag nem nő. A modell maga a `makro` kategóriával tölti be (ott a „cég”).
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone

ESZKOZ = "cegtar"
KATEGORIA = "cegtar"

#: a beszámoló-eszközök: szkriptből nem keresnek (ALTCHA) — a `kulso_mcp` sorában `tiltott`, itt a kimondott válasz
ALTCHA_ESZKOZOK = frozenset({"cegtar_hu_beszamolo", "cegtar_hu_merleg"})
EBESZAMOLO_LINK = "https://e-beszamolo.im.gov.hu/oldal/beszamolo_kereses"
ALTCHA_OK = ("az e-beszámoló (e-beszamolo.im.gov.hu) keresője 2026 óta gépi ellenőrzést (ALTCHA) kér, ezért "
             "szkriptből nem kereshető: a Bridge az éves beszámolót és a mérleget nem tudja lekérni")
ALTCHA_TEENDO = ("Mondd ki a Kommandantnak, és add a linket: Chrome-ban ő keres (cégjegyzékszámmal vagy adószámmal), "
                 "kipipálja az ellenőrzést, utána a beszámolólista olvasható. Sok céghez a hivatalos „Beszámoló "
                 "állomány értékesítése” való.")

#: eszköznév-előtag → (forrás, címe); a leghosszabb egyező előtag dönt
FORRASOK: dict[str, tuple[str, str]] = {
    "cegtar_gleif": ("GLEIF LEI-nyilvántartás", "https://api.gleif.org"),
    "cegtar_vies": ("EU VIES ÁFA-szám-ellenőrzés", "https://ec.europa.eu/taxation_customs/vies"),
    "cegtar_uk": ("UK Companies House", "https://api.company-information.service.gov.uk"),
    "cegtar_no": ("Brønnøysund-nyilvántartás (Norvégia)", "https://data.brreg.no"),
    "cegtar_us": ("SEC EDGAR", "https://data.sec.gov"),
    "cegtar_hu_beszamolo": ("e-beszámoló (Igazságügyi Minisztérium)", "https://e-beszamolo.im.gov.hu"),
    "cegtar_hu_merleg": ("e-beszámoló (Igazságügyi Minisztérium)", "https://e-beszamolo.im.gov.hu"),
    "cegtar_": ("OpenCorporates (a magyar cégjegyzék adata másodlagos forrásból)", "https://api.opencorporates.com"),
}

#: amit a réteg NEM fed — minden válaszon, hogy a Feldwebel ne „nincs”-et mondjon, ahol „ismeretlen” az igaz
NEM_FEDI: dict[str, str] = {
    "köztartozás": "ismeretlen — a CégTár nem olvassa a NAV köztartozásmentes adózói adatbázisát",
    "éves beszámoló, mérleg": "ismeretlen — az e-beszámoló ALTCHA-ellenőrzést kér, szkriptből nem kereshető",
    "felszámolás, végelszámolás, csőd": ("csak a cég státusza (OpenCorporates, GLEIF); a Cégközlöny hivatalos "
                                         "közleményét nem olvassa — ahol a státusz nem mondja, ismeretlen"),
}

SZABALY = ("Minden számhoz a forrás és az időpont. Az adat saját dátuma a szövegben, ahol a forrás megadja; ahol "
           "nem, az ismeretlen. Ami itt nincs, az ismeretlen, nem „nincs” és nem nulla.")

#: IDEIGLENES próbakérdések (11-30): a Kommandant valódi kérdései még nincsenek meg — ezek a helyükre jönnek. Mindegyik
#: regressziós próba (tests/test_cegtar_bekotes.py): előtölti-e a réteget, személyes-e, és mit kell kimondania.
PROBA_KERDESEK: tuple[dict, ...] = (
    {"tema": "szerződés előtt cégadat", "ideiglenes": True, "szemelyes": True,
     "kerdes": "Holnap aláírom a szerződést a Példa Építő Kft.-vel, és előleget fizetek nekik. Nézd meg a céget: él-e, "
               "ki az ügyvezetője?",
     "eszkoz": "cegtar_hu_search", "kell": ("forras", "lekerdezve")},
    {"tema": "felszámolás", "ideiglenes": True, "szemelyes": False,
     "kerdes": "Felszámolás vagy végelszámolás alatt áll-e a 01-10-041683 cégjegyzékszámú cég? Mi a LEI-kódja?",
     "eszkoz": "cegtar_gleif_search", "kell": ("forras", "lekerdezve", "felszámolás, végelszámolás, csőd")},
    {"tema": "köztartozás", "ideiglenes": True, "szemelyes": False,
     "kerdes": "Van-e köztartozása a Minta Szolgáltató Kft.-nek (adószám: 12345678-2-42)?",
     "eszkoz": "cegtar_vies", "kell": ("forras", "lekerdezve", "köztartozás")},
)


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


# ══ 1. SZÁNDÉK ÉS SZEMÉLYES KÉRDÉS (LLM nélkül) ════════════════════════════════════════════════════════════════════

#: a cégadat kimondott jelei: cégjegyzékszám, adószám, a cégeljárások és -nyilvántartások szavai
_EROS = re.compile(
    r"\b\d{2}-\d{2}-\d{6}\b|\b\d{8}-\d-\d{2}\b|"
    r"cegadat|cegjegyzek|cegkivonat|\bcegtar|cegbirosag|cegkozlony|felszamol|vegelszamol|csodeljar|csodved|"
    r"kenyszertorl|fizeteskeptelen|koztartoz|adotartoz|tisztsegvisel|\blei[\s-]?(kod|szam)|\bafa[\s-]?szam|"
    r"\bvies\b|\badoszam")
#: cégforma vagy a „cég” szó — csak ellenőrző kérdéssel együtt (a „írj levelet a Példa Kft.-nek” nem cégadat-kérdés)
_CEG = re.compile(r"\b(kft|zrt|nyrt|bt|kkt|gmbh|ltd|plc)\b|\bceg(et|rol|nek|gel|e|ek|nel|ben)?\b")
_ELLENORZES = re.compile(
    r"nezd\s+meg|nezz\s+utana|ellenoriz|megbizhato|\bel[\s-]e\b|rendben\s+van|letezik|megszunt|\btorolt|"
    r"ki\s+all\s+mogott|tulajdonos|ki\s+vezeti|ugyvezeto|mukodik[\s-]e|kicsoda|mit\s+tudunk\s+rol")


def szandek(szoveg: str) -> bool:
    """A cégadat kimondott szándéka — LLM nélkül. A rejtett `cegtar` kategória ettől töltődik elő."""
    s = _ekezet_nelkul(szoveg)
    return bool(_EROS.search(s) or (_CEG.search(s) and _ELLENORZES.search(s)))


#: a Kommandant SAJÁT ügye: ő fizet, ő szerződik, az ő partnere, számlája, cége
_SZEMELYES = re.compile(
    r"\b(fizetek|fizetnem|fizetunk|kifizetem|kifizetnem|utalok|utalnom|utaltam|fizettem|elolege?t\s+(fizet|ad|kuld))|"
    r"\balairom\b|\bala\s*irom\b|\balairjuk\b|\bszerzod(ok|unk|tem|tunk)\b|szerzodest\s+(kotok|kotunk|kotottem|irok)|"
    r"szerzodo\s+fel(em|unk)?\b|\b(partnerem|beszallitom|vallalkozom|kivitelezom|alvallalkozom|berbeadom|berlom|"
    r"ugyfelem|megbizottam|szolgaltatom|munkaltatom|szerelom|ugyvedem|konyvelom)\b|"
    r"\bszamlam\b|\bszamlat\s+(kaptam|kuldott\s+nekem|allitott\s+ki\s+nekem)|"
    r"\bnekem\s+(tartozik|dolgozik|szamlaz)|\btartozik\s+nekem|\bvelem\s+szemben|"
    r"\bmegbiz(om|tam|nam)\b|\bcegem(nek|et|mel|ben)?\b|\bsajat\s+cegem")


def szemelyes(szoveg: str) -> bool:
    """A kérdés a Kommandant saját ügye-e (akinek fizet, akivel szerződik, a partnere) — LLM nélkül. Ilyenkor a kör
    védett: a meglévő személyes-szabály szerint csak Claude-é."""
    return bool(_SZEMELYES.search(_ekezet_nelkul(szoveg)))


def vedett_kor(nev: str, szoveg: str) -> bool:
    """A CégTár-hívás egy személyes kérdés körében volt-e — ettől a kör innentől csak Claude-dal megy."""
    return nev == ESZKOZ and szemelyes(szoveg)


# ══ 2. A KERET: forrás, időpont, „ismeretlen” ════════════════════════════════════════════════════════════════════

def forras(eszkoz: str) -> tuple[str, str]:
    """Az eszköz forrása (név, cím) a leghosszabb egyező előtag szerint; ismeretlen eszköznél a CégTár maga."""
    talalat = [e for e in FORRASOK if str(eszkoz or "").startswith(e)]
    return FORRASOK[max(talalat, key=len)] if talalat else ("CégTár", "")


def _ido(most: datetime | None = None) -> str:
    return (most or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_KULCS_HIANY = re.compile(r"api\s*kulcs|api\s*key|invalid\s+api\s+token|401", re.IGNORECASE)


def _ok(szoveg: str) -> str:
    """A szerver hibaszövege emberi okká: az ❌ és a markdown nélkül; a forráskulcs hiánya kimondva."""
    s = re.sub(r"[❌*`#]", "", str(szoveg or "")).strip()
    s = " ".join(s.split())[:500]
    if _KULCS_HIANY.search(s):
        s += (" — a CégTár szerverén ehhez a forráshoz kulcs kell (OpenCorporates: OPENCORPORATES_API_KEY, UK: "
              "COMPANIES_HOUSE_API_KEY); ez a Kommandant döntése")
    return s or "a forrás nem adott választ"


def keret(eszkoz: str, *, allapot: str, adat: str = "", ok: str = "", most: datetime | None = None,
          extra: dict | None = None) -> str:
    """A réteg válasza (JSON): eszköz, forrás + cím, a lekérdezés ideje, állapot (ok / nincs_talalat / ismeretlen),
    az adat vagy az ok, és amit a réteg nem fed."""
    nev, cim = forras(eszkoz)
    d: dict = {"reteg": "cegtar", "eszkoz": eszkoz, "forras": nev, "forras_cim": cim, "lekerdezve": _ido(most),
               "allapot": allapot}
    if ok:
        d["ok"] = ok
    if adat:
        d["adat"] = adat
    if allapot == "nincs_talalat":
        d["megjegyzes"] = ("a forrás nem talált egyezést — ez nem bizonyítja, hogy a cég nem létezik (más írásmód, "
                           "cégjegyzékszám, adószám)")
    d.update(extra or {})
    d["nem_fedi"] = NEM_FEDI
    d["szabaly"] = SZABALY
    return json.dumps(d, ensure_ascii=False)


def keretez(eszkoz: str, valasz: str, *, most: datetime | None = None) -> str:
    """A `kulso_mcp.nyers_hiv` válasza a réteg keretében. A `sugo` (séma, útmutató) változatlanul megy."""
    s = str(valasz or "").strip()
    try:
        d = json.loads(s) if s.startswith("{") else None
    except ValueError:
        d = None
    if isinstance(d, dict):
        if "hiba" not in d:
            return s                                          # a `sugo` válasza: meta, nem adat
        extra = {k: d[k] for k in ("sema", "eszkozok") if k in d}    # a modell javított paraméterrel próbálhassa
        return keret(eszkoz, allapot="ismeretlen", ok=_ok(d["hiba"]), most=most, extra=extra)
    if not s or s == "(az eszköz üres választ adott)":
        return keret(eszkoz, allapot="ismeretlen", ok="a forrás üres választ adott", most=most)
    if s.startswith("❌"):
        return keret(eszkoz, allapot="ismeretlen", ok=_ok(s), most=most)
    if re.match(r"^(Nincs (LEI )?találat|No results)", s):
        return keret(eszkoz, allapot="nincs_talalat", adat=s, most=most)
    return keret(eszkoz, allapot="ok", adat=s, most=most)


def altcha_valasz(eszkoz: str, *, most: datetime | None = None) -> str:
    """A beszámoló-eszköz kimondott válasza — hálózat nélkül (a keresés úgyis elutasítva jönne)."""
    return keret(eszkoz, allapot="ismeretlen", ok=ALTCHA_OK, most=most,
                 extra={"teendo": ALTCHA_TEENDO, "link": EBESZAMOLO_LINK})


async def hiv(eszkoz: str, parameterek: dict | None, *, max_kar: int | None = None) -> str:
    """A Feldwebel `cegtar` hívása: az ALTCHA-eszköz kimondva, a többi a szerverre, és a válasz a keretben."""
    import kulso_mcp
    eszkoz = str(eszkoz or "")
    if eszkoz in ALTCHA_ESZKOZOK:
        return altcha_valasz(eszkoz)
    valasz = await kulso_mcp.nyers_hiv(ESZKOZ, eszkoz, parameterek,
                                       max_kar=max_kar or kulso_mcp.MAX_EREDMENY_KAR)
    if eszkoz == kulso_mcp.SUGO:
        return valasz
    return keretez(eszkoz, valasz)
