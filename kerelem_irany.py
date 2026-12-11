"""A FABER-KÉRELEM IRÁNYA (2026-12-02) — melyik repóba menjen, és kérelem-e egyáltalán. Modell nélkül.

MIÉRT
-----
12-02-án két Faber-kérelem rossz helyre ment:
  * #20 „Akkor javítsuk a hibát” — a Kommandant a Feldwebel naptár-üzenetére VÁLASZOLT (a Telegram „Válasz” gombja; a
    Bridge az idézetet a szöveg végére fűzi: „↩ (válasz erre az üzenetre: «🪖 FELDWEBEL · …»)”). A szándékfelismerő
    (Haiku) `repo: null`-t adott, a gépi Faber pedig a `null`-t memoria-rag-nak vette. A hiba a Bridge-ben volt
    (a naptár-időzóna), a Faber tehát nem tudott hozzányúlni.
  * #21 „Te vagy faber” — puszta megszólítás (előtte: „Faber, úgy tűnik nem reagálsz”). A felismerő kívánságnak vette,
    és kérelem lett belőle, holott a Kommandant csak azt kérdezte, él-e a Faber.

HOGYAN
------
* `repo_dontes(szoveg)` — kulcsszó + a válasz-láncolat, determinisztikusan; a modell `repo`-ja nem számít:
    1. a Kommandant SAJÁT szavaiban kimondott repó (memoria-rag, echolot, lexonomics, studio, statdata — a StatData
       forrásnevei is: KSH, GKI, Eurostat —, bridge) → az;
    2. válasz egy Bridge-üzenetre (az idézet nem a Faber és nem a cli-Claus üzenete: Feldwebel, Leutnant, Coordinator,
       feladat-ügynök, Nachtschicht, figyelők…) → bridge;
    3. Bridge-funkció a saját szavakban (naptár, levél, e-mail, eszköz, kabin, Telegram, Signal, egy ügynök neve) → bridge;
    4. a tudásbázisról, a hookról, az indexelésről szól → memoria-rag;
    5. a Faber/cli-Claus üzenetére adott válasznál ugyanez (1., 3., 4.) az idézett szövegen;
    6. különben bridge (NEM memoria-rag: a Kommandant kérései többnyire a Bridge-ről szólnak).
* `csak_megszolitas(szoveg)` — a Fabert szólítják meg, de nincs benne cselekvés vagy tárgy („Te vagy faber”, „Faber,
  itt vagy?”, „Faber, úgy tűnik nem reagálsz”): minden szó a megszólítás/jelenlét szótárából való. Ilyenkor a szándék
  ÁLLAPOT, nem kívánság — a Faber egy mondatban felel (él-e, mi van a sorában, mikor vette fel az utolsót), kérelmet
  nem nyit. A gépi Faber (`~/faber/faber.py`) ugyanezt a szótárat használja a válasz formájához.
* `igazit(sz, szoveg)` — a felismert szándék javítása a fenti kettővel (a Telegram-út a `server.py`-ban, a kabin
  Faber-ablaka a `ui_kabin.py`-ban). Sosem dob: hibánál a bemenetet adja vissza.

MIÉRT KÜLÖN MODUL: a `faber_*.py` fájlok a Faber-alkotmány védett útvonalai (`faber_alkotmany.VEDETT_UTAK`); az irány
nem alkotmányos kérdés (nem kapu, nem jóváhagyás, nem jogosultság), ezért nem azokban él.

MIT AD: a relay-adat helyes `repo`-ja és `szandek`-ja; a gépi Faber a `repo` hiányában is bridge-et vesz (faber.py).
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger("kerelem_irany")

#: A Telegram-válasz idézetének előtagja (server.py `IDEZET_ELOTAG`, bizalom.py ugyanaz): ami előtte áll, az a
#: Kommandant saját szava.
IDEZET_ELOTAG = "\n\n↩ (válasz erre az üzenetre: «"
ALAP_REPO = "bridge"

#: 1. A kimondott repó (a saját szavakban). A sorrend számít: az első találat dönt.
_REPO_NEV = (
    ("memoria-rag", re.compile(r"mem[oó]ria-?rag", re.I)),
    ("echolot", re.compile(r"\becholot", re.I)),
    ("lexonomics", re.compile(r"\blexo(?:nomics)?\b", re.I)),
    ("studio", re.compile(r"\bst[uú]di[oó]", re.I)),
    ("statdata", re.compile(r"\b(?:statdat[aá]|makron[oó]m|ksh|gki|eurostat|dbnomics)", re.I)),
    ("bridge", re.compile(r"\bbridge", re.I)),
)
#: 3. Bridge-funkció: naptár, levél, eszköz, kabin, csatornák, az ügynökök nevei.
_BRIDGE_FUNKCIO = re.compile(
    r"\b(?:napt[aá]r|lev[eé]l|level[a-zéő]|e-?mail|gmail|eml[eé]keztet|eszk[oö]z|kabin|telegram|signal|tweet|"
    r"feldwebel|feldv[eé]bel|leutnant|hadnagy|coordinator|koordin[aá]tor|[uü]gygazd|[uü]gyn[oö]k|nachtschicht|"
    r"kimi|deepseek|glm|mcp|jóváhagy|tervezet)", re.I)
#: 4. A tudásbázis (memoria-rag): maga a tudásbázis, a hook, az indexelés.
_TUDASBAZIS = re.compile(r"\b(?:tud[aá]sb[aá]zis|tudas\.py|hook|horog|indexel|[uú]jraindex)", re.I)
#: 2. Az idézett üzenet feje, ha NEM Bridge-ügynöké: a Faber (🔧) és a cli-Claus (🖥 CLAUS · a gépen) üzenete.
_NEM_BRIDGE_IDEZET = re.compile(r"^\s*(?:🔧|🖥|faber\b|claus\s*·\s*a\s+g[eé]pen)", re.I)

#: A megszólítás/jelenlét szótára: ha a Fabernek szóló rövid üzenet MINDEN szava ebből való, nincs benne cselekvés
#: vagy tárgy (a gépi Faber `faber.py` `MEGSZOLITAS_SZAVAK`-ja ennek másolata).
MEGSZOLITAS_SZAVAK = frozenset({
    "faber", "fáber", "te", "vagy", "vagytok", "itt", "ott", "még", "is", "már", "most", "akkor", "egyáltalán",
    "egyaltalan", "ugye", "igaz", "hé", "he", "hahó", "haho", "halló", "hallo", "szia", "szió", "helló", "hello", "hali",
    "jó", "jo", "reggelt", "estét", "estet", "napot", "éjt", "a", "az", "ki", "mi", "van", "veled", "úgy", "ugy",
    "tűnik", "tunik", "mintha", "nem", "sem", "se", "reagálsz", "reagalsz", "reagáltál", "reagaltal", "reagál", "reagal",
    "válaszolsz", "valaszolsz", "válaszol", "valaszol", "hallasz", "hallod", "figyelsz", "élsz", "elsz", "ébren",
    "ebren", "működsz", "mukodsz", "megvagy", "jelen", "vagyok", "én", "en", "hey", "hi", "are", "you", "there",
    "alive",
})
_MEGSZOLITAS_MAX_SZO = 10
_SZO = re.compile(r"[a-záéíóöőúüű]+", re.I)


def sajat_szoveg(szoveg: str) -> str:
    """A Kommandant saját szavai (a Telegram-válasz idézete nélkül)."""
    return str(szoveg or "").split(IDEZET_ELOTAG, 1)[0]


def idezet(szoveg: str) -> str:
    """Az idézett üzenet (a „Válasz” gombbal), vagy üres."""
    s = str(szoveg or "")
    if IDEZET_ELOTAG not in s:
        return ""
    i = s.split(IDEZET_ELOTAG, 1)[1]
    return i[:-2] if i.endswith("»)") else i


def bridge_valasz(szoveg: str) -> bool:
    """Egy Bridge-ügynök (Feldwebel, Leutnant, Coordinator, feladat-ügynök, Nachtschicht, figyelő…) üzenetére válaszol-e.
    A Telegramon minden üzenet a Bridge botjáé; csak a Faber és a cli-Claus üzenete nem Bridge-ügynöké."""
    i = idezet(szoveg).strip()
    return bool(i) and not _NEM_BRIDGE_IDEZET.match(i)


def _kulcsszo_repo(s: str) -> str | None:
    for repo, minta in _REPO_NEV:
        if minta.search(s):
            return repo
    if _BRIDGE_FUNKCIO.search(s):
        return "bridge"
    if _TUDASBAZIS.search(s):
        return "memoria-rag"
    return None


def repo_dontes(szoveg: str, *tovabbi: str) -> str:
    """A kérelem repója (lásd a modul fejét). `tovabbi`: további saját szöveg (pl. a Feldwebel összefoglalója a
    kívánságról), a Kommandant szava után nézve. Mindig ad repót; sosem dob."""
    try:
        sajat = sajat_szoveg(szoveg)
        for repo, minta in _REPO_NEV:
            if minta.search(sajat):
                return repo
        if bridge_valasz(szoveg):
            return "bridge"
        r = _kulcsszo_repo(sajat)
        if r:
            return r
        for t in tovabbi:
            r = _kulcsszo_repo(str(t or ""))
            if r:
                return r
        r = _kulcsszo_repo(idezet(szoveg))
        return r or ALAP_REPO
    except Exception as e:  # noqa: BLE001
        logger.warning("repo_dontes: hiba (%s) — %s", type(e).__name__, ALAP_REPO)
        return ALAP_REPO


def csak_megszolitas(szoveg: str) -> bool:
    """A Fabert szólítják meg, cselekvés és tárgy nélkül („Te vagy faber”, „Faber, itt vagy?”, „Faber, úgy tűnik nem
    reagálsz”). A név kell hozzá; legfeljebb tíz szó; minden szó a megszólítás/jelenlét szótárából."""
    szavak = [w.lower() for w in _SZO.findall(sajat_szoveg(szoveg))]
    if not szavak or len(szavak) > _MEGSZOLITAS_MAX_SZO:
        return False
    if not any(w in ("faber", "fáber") for w in szavak):
        return False
    return all(w in MEGSZOLITAS_SZAVAK for w in szavak)


def igazit(sz: dict | None, szoveg: str) -> dict | None:
    """A felismert Faber-szándék javítása (a Telegram-út és a kabin Faber-ablaka hívja, a relay előtt):
    * a puszta megszólításból nem lesz kívánság: ÁLLAPOT (a Faber egy mondatban felel, kérelmet nem nyit);
    * a kívánság repója determinisztikus (`repo_dontes`), a modell javaslata helyett (a többi szándéknál a repó nem
      számít, változatlan).
    * egy Bridge-ügynök (Feldwebel…) üzenetére adott jóváhagyás/elvetés a Bridge-é (None), ha a Kommandant SAJÁT
      szavaiban nincs Faber-jel (név, „élesít”, kérelemszám); a kérelemszám ilyenkor csak a saját szavakból jöhet.
    Az önfejlesztő kérés (`mod: fejleszt|epit`) szándéka nem változik. Sosem dob: hibánál a bemenet megy tovább."""
    if not sz:
        return sz
    try:
        ki = dict(sz)
        if ki.get("szandek") == "kivansag" and ki.get("mod") not in ("fejleszt", "epit") and csak_megszolitas(szoveg):
            ki["szandek"], ki["kerelem"] = "allapot", None
            logger.info("kerelem_irany: puszta megszólítás → állapot (nem kérelem): %r", sajat_szoveg(szoveg)[:80])
        if ki.get("szandek") == "kivansag":     # a repó csak a kívánságnál számít (élesítés, állapot: a kérelemé)
            ki["repo"] = repo_dontes(szoveg)
        if ki.get("szandek") in ("jovahagy", "elvet", "vissza") and bridge_valasz(szoveg):
            # 12-11: a Feldwebel hívástervezetére adott „Mehet, 17:40-kor” a Faberhez ment, mert az IDÉZETBEN állt a
            # „#6-os hívás” — a felismerő kérelemszámnak és Faber-jelnek vette. A Bridge-ügynök üzenetére adott
            # válaszban a Faber-jel és a kérelemszám csak a Kommandant SAJÁT szavaiból jöhet.
            from faber_relay import _faber_jel, _kerelem_szam
            sajat = sajat_szoveg(szoveg)
            if ki.get("kerelem") is not None and str(ki["kerelem"]) not in sajat:
                ki["kerelem"] = _kerelem_szam(sajat)
            if ki["szandek"] in ("jovahagy", "elvet") and not _faber_jel(sajat):
                logger.info("kerelem_irany: válasz egy Bridge-ügynöknek, Faber-jel nélkül → a Feldwebelé: %r",
                            sajat[:80])
                return None
        return ki
    except Exception as e:  # noqa: BLE001
        logger.warning("kerelem_irany.igazit: hiba (%s) — a szándék változatlan", type(e).__name__)
        return sz
