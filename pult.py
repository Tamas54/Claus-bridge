"""PULT (2026-11-30, Opus-prompt 12/8) — a mindennapi rétegek nyolcadik tagja: a saját termékek telemetriája.

A rendszer a világot látja (Echolot, Földgömb, StatData), a saját felhasználóit nem. A Pult termékenként egy kis, csak
olvasó végpontot kérdez (Lexonomics, Echolot, Studio, StatData), és összesített számokat ad: belépések, keresések és a
leggyakoribb keresőszavak, forgalom, hibák, regisztrációk. Személyes adat nincs benne (se név, se e-mail, se IP).

A réteg adatszolgáltató, nem szintézis (a StatData mintája): számot és forrást ad, az ügynök gondolkodik. Modellt NEM
hív: a `valasz` mezőt a kód rakja össze, termékenként forrással (a végpont címe) és időponttal (a termék számolásának
ideje + a lekérdezés ideje). Az elérhetetlen végpont „ismeretlen”, nem 0; a termék által nem mért szám „nem mért”,
nem 0.

A TERMÉKOLDALI SZERZŐDÉS (mind a négy termék ugyanezt adja; a megvalósítás a termék repójában, `feat/pult` ágon)
-------------------------------------------------------------------------------------------------------------
    GET /api/pult          Authorization: Bearer <kulcs>   (vagy X-Pult-Kulcs: <kulcs>; URL-ben soha)
    404  a termékben nincs `PULT_KULCS` — a végpont ki van kapcsolva
    401  rossz vagy hiányzó kulcs
    200  {"pult": 1, "termek": "<név>", "generalva": ISO, "inditas": ISO,
          "metrikak": {"<metrika>": {"24h": int|null, "7d": int|null, "osszes": int|null, "egyseg": str,
                                     "forras": str, "reszleges": bool, "bontas": {"<al>": {"24h", "7d"}},
                                     "megjegyzes": str}},
          "nem_mert": {"<metrika>": "<miért nem>"},
          "top_szavak": [{"szo": str, "db": int}], "top_szavak_kuszob": int}
  * `metrika`: belepesek | regisztraciok | keresesek | forgalom | hibak. Ami nincs a `metrikak`-ban, az a `nem_mert`-ben
    van az okával — a Pult „nem mért”-nek írja, soha nem 0-nak.
  * `reszleges`: a szám memóriabeli számlálóból jön, és a folyamat (`inditas`) az ablaknál rövidebb ideje fut (pl. egy
    deploy után). A Pult kimondja („az újraindulás óta”), és a Faber-érzékelő visszaesésnek nem veszi.
  * `top_szavak`: 7 nap, szószinten; `db` = hány KÜLÖNBÖZŐ kereső kereste (a terméknél egy napig élő, nem tárolt
    hash), és csak a küszöb (legalább 3) fölött. Szám, @, URL nincs benne. A Pult a küszöböt maga is érvényesíti.

VÉDELEM A BRIDGE OLDALÁN (a termék hibája se vigyen ki személyes adatot)
----------------------------------------------------------------------
  * Csak a szerződés mezői jönnek át (`tisztit`): minden más kulcs eldobva; a szám nem negatív egész; a szöveg rövid.
  * Ha a nyers válaszban e-mail-cím vagy IP-cím alakú minta van (`szemelyes_minta`), a termék válasza EGÉSZBEN
    elutasítva: „ismeretlen — a válasz személyes adatnak látszó mintát tartalmazott”.
  * A keresőszó csak betű (és kötőjel), 3–40 karakter, és legalább a küszöbnyi különböző keresőtől.
  * A kulcs csak a fejlécben megy; naplóba, hibaszövegbe, válaszba nem kerül. Átirányítást nem követünk.

KULCSOK ÉS CÍMEK (Railway-változó; a Kommandant hozza létre — kulcsot a Bridge nem generál)
------------------------------------------------------------------------------------------
  * `PULT_KULCS_<TERMÉK>` (pl. `PULT_KULCS_ECHOLOT`), ha nincs: a közös `PULT_KULCS`. Kulcs nélkül a termék „nincs
    bekötve” (hívás nincs), a válasz megnevezi a hiányzó változót.
  * `PULT_<TERMÉK>_URL` felülírja az alapcímet (a termék nyilvános címe + `/api/pult`).

A FABER-ÉRZÉKELŐ (09: „a hibák és a visszaesések kérelemmé válhatnak”)
----------------------------------------------------------------------
  * A cron óránként (`PULT_KOR_PERC`, alap 60) lekérdezi a bekötött termékeket, és a SZÁMOKAT (a keresőszavakat nem)
    eltárolja (`pult_pillanat`, Postgres a `pgtar`-on; DSN nélkül memória, kimondva). 30 napnál régebbit töröl.
  * Az ítélet determinisztikus (`itel`, modell nélkül), három jel:
      - TARTÓS HIBA: a termék 24 órás hibaszáma legalább `HIBA_MIN` és a 24 órás forgalom legalább `HIBA_ARANY`-a,
        legalább `TARTOS_MIN_PILLANAT` egymást követő pillanatban, amelyek legalább `TARTOS_MIN_ORA` órát fognak át.
      - ELÉRHETETLEN: a végpont `ELERHETETLEN_ORA` órája (legalább `ELERHETETLEN_MIN_PILLANAT` pillanaton át) nem
        válaszol (hálózat, időtúllépés, 5xx). A 401/404 beállítás (kulcs, ki nem telepített végpont): nem jel.
      - VISSZAESÉS: a keresések, a forgalom vagy a belépések 24 órás száma az előző 7 nap azonos órájának mediánja
        `VISSZAESES_ARANY`-a alá esett (a medián legalább `VISSZAESES_MIN_ALAP`, legalább 5 napi összevetés), és ez
        két egymást követő pillanatban is áll. Részleges (újraindulás utáni) számmal nem ítél.
  * Az ismétlés-tiltás 7 nap (ugyanaz a jel-aláírás: termék + jel + metrika), a Pult saját naplójában (`pult_jelzes`)
    és a HOPSZ kapuján is.
  * MÓD (`PULT_FABER`): `arnyek` (ALAP) — kérelem nem megy, csak a napló; `el` — a jel a meglévő gépi kapun át
    (`hopsz.jelez`: `HOPSZ_AUTO`, 7 napos aláírás-tiltás, közös napi plafon, aláírt relay) kérelem lesz a termék
    Faber-műhelyében; `ki` — az érzékelő nem fut. Az élesítés a Kommandant döntése.
  * A gépi Faber (`~/faber/faber.py`) csak a `hopsz` és a `tanulo` forrást engedi a saját kapuján; ismeretlen forrás
    ott szóbeli kívánságként futna, kapu nélkül. Ezért a Pult kérelme a relayben `forras="hopsz"`-ként megy
    (`FABER_FORRAS`), a szövege „PULT (automatikus): …”-tal kezdődik. Ha a gépi Faber megtanulja a `pult` forrást,
    ez az egy állandó változik.
  * A Lexonomicsnak nincs Faber-műhelye (`repok.json`): a jele a naplóba kerül (`nincs_muhely`), kérelem nem lesz.
  * A kérelem ÖSSZESÍTÉS: termék, jel, a számok. Keresőszó és nyers adat nem kerül bele (a `hopsz.kitakar`-on is át).

MODELLEK: a termékek telemetriája saját üzleti adat — csak Claude-elsődlegességnél van az eszköz a készletben, a
kör ettől védett (`tartalom`), kínai modell nem kapja. BIZALMI OSZTÁLY: `olvas`.

ELŐTÖLTÉS (LLM nélkül): a szándékra (`szandek`) a rejtett `pult` kategória — egy eszköz, a stabil előtag nem nő.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import statistics
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("pult")

ESZKOZ = "pult"
KATEGORIA = "pult"
#: a Pult szándékánál ezek előtöltése kimarad: a termék neve indítaná őket, de a kérdés a termék számairól szól
HELYETTESIT = ("hirek", "jog", "dokumentum", "makro")
SEMA_VERZIO = 1

#: a termékek: név, alapcím, a kulcs változója, a Faber-műhely (repok.json) és a HOPSZ eszköz-címke (hopsz.ESZKOZ_REPO)
TERMEKEK: dict[str, dict] = {
    "lexonomics": {"nev": "Lexonomics", "url_env": "PULT_LEXONOMICS_URL",
                   "url": "https://lexonomics.195-216-169-39.sslip.io/api/pult",
                   "kulcs_env": "PULT_KULCS_LEXONOMICS", "faber_repo": None, "hopsz_eszkoz": None},
    "echolot": {"nev": "Echolot", "url_env": "PULT_ECHOLOT_URL", "url": "https://echolotnews.com/api/pult",
                "kulcs_env": "PULT_KULCS_ECHOLOT", "faber_repo": "echolot", "hopsz_eszkoz": "echolot"},
    "studio": {"nev": "Studio", "url_env": "PULT_STUDIO_URL",
               "url": "https://ai-conversioneditor-production.up.railway.app/api/pult",
               "kulcs_env": "PULT_KULCS_STUDIO", "faber_repo": "studio", "hopsz_eszkoz": "studio"},
    "statdata": {"nev": "StatData", "url_env": "PULT_STATDATA_URL",
                 "url": "https://statadatokmcp-production.up.railway.app/api/pult",
                 "kulcs_env": "PULT_KULCS_STATDATA", "faber_repo": "statdata", "hopsz_eszkoz": "makronom"},
}
KOZOS_KULCS_ENV = "PULT_KULCS"

#: a metrikák, a válasz sorrendjében
METRIKAK: dict[str, str] = {
    "belepesek": "Belépések",
    "regisztraciok": "Regisztrációk",
    "keresesek": "Keresések",
    "forgalom": "Forgalom",
    "hibak": "Hibák",
}
_SZAM_MEZOK = ("24h", "7d", "osszes")
_SZOVEG_MAX = 200
_BONTAS_MAX = 12
SZO_KUSZOB = 3                 # ennél kevesebb különböző keresőtől jött szó nem jelenik meg (a Pult is érvényesíti)
SZO_MAX = 25

HIVAS_IDO_S = 15.0
MAX_VALASZ_BAJT = 256_000
UA = "ClausBridge-pult/1.0"

#: a Faber-érzékelő küszöbei (determinisztikus; a tesztek ezekre épülnek)
HIBA_MIN = 20
HIBA_ARANY = 0.05
TARTOS_MIN_PILLANAT = 3
TARTOS_MIN_ORA = 2.0
ELERHETETLEN_ORA = 6.0
ELERHETETLEN_MIN_PILLANAT = 4
VISSZAESES_ARANY = 0.5
VISSZAESES_MIN_ALAP = 20
VISSZAESES_MIN_NAP = 5
VISSZAESES_METRIKAK = ("keresesek", "forgalom", "belepesek")
NAP_TURES_S = 90 * 60          # az előző napok „azonos órája”: ±90 perc
ISMETLES_TILTAS_S = 7 * 24 * 3600
MEGORZES_NAP = 30
#: a relayben a gépi Faber kapuja csak ezt a két forrást ismeri (lásd a fejlécet)
FABER_FORRAS = "hopsz"
GEPI_FABER_FORRASOK = ("hopsz", "tanulo")
MODOK = ("arnyek", "el", "ki")

# ══ 1. SEGÉDEK ═════════════════════════════════════════════════════════════════════════════════════════════════════


def _most() -> datetime:
    return datetime.now(timezone.utc)


def _bp():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Europe/Budapest")


def _helyi(dt: datetime) -> str:
    return dt.astimezone(_bp()).strftime("%Y-%m-%d %H:%M")


def _ido(v) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _ezres(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def kulcs(termek: str) -> str:
    t = TERMEKEK[termek]
    return (os.environ.get(t["kulcs_env"], "") or os.environ.get(KOZOS_KULCS_ENV, "")).strip()


def url(termek: str) -> str:
    t = TERMEKEK[termek]
    return (os.environ.get(t["url_env"], "") or t["url"]).strip()


def bekotott(termek: str) -> bool:
    return bool(kulcs(termek) and url(termek))


def mod() -> str:
    m = os.environ.get("PULT_FABER", "arnyek").strip().lower() or "arnyek"
    return m if m in MODOK else "arnyek"


def kor_perc() -> int:
    try:
        return max(10, int(os.environ.get("PULT_KOR_PERC", "60").strip() or 60))
    except ValueError:
        return 60


# ══ 2. SZEMÉLYES ADAT: a termék hibája se vigyen ki semmit ══════════════════════════════════════════════════════════

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:){4,7}[0-9a-fA-F]{1,4}(?![\w:])")
_SZO = re.compile(r"^[^\W\d_](?:[^\W\d_]|-){2,39}$")


def szemelyes_minta(szoveg: str) -> str:
    """Van-e a szövegben személyes adatnak látszó minta — a NEVE (e-mail / IP-cím), vagy üres. A tartalmat nem adja
    vissza (a napló se lássa)."""
    s = str(szoveg or "")
    if _EMAIL.search(s):
        return "e-mail-cím"
    if _IPV4.search(s) or _IPV6.search(s):
        return "IP-cím"
    return ""


def _szam(v) -> int | None:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return None
    return v


def _rovid(v, n: int = _SZOVEG_MAX) -> str:
    return " ".join(str(v or "").split())[:n]


def tisztit(d: dict, termek: str) -> dict:
    """A szerződés mezői, és csak azok (whitelist). Hibás típus → a mező kimarad (a Pult „nem mért”-nek írja)."""
    ki: dict = {"metrikak": {}, "nem_mert": {}, "top_szavak": [], "generalva": None, "inditas": None}
    if not isinstance(d, dict) or d.get("pult") != SEMA_VERZIO or d.get("termek") != termek:
        raise ValueError("a válasz nem a Pult-szerződés szerinti (pult/termek mező)")
    ki["generalva"] = _ido(d.get("generalva"))
    ki["inditas"] = _ido(d.get("inditas"))
    met = d.get("metrikak") if isinstance(d.get("metrikak"), dict) else {}
    for m in METRIKAK:
        x = met.get(m)
        if not isinstance(x, dict):
            continue
        tiszta = {k: _szam(x.get(k)) for k in _SZAM_MEZOK if k in x}
        for k in ("egyseg", "forras", "megjegyzes"):
            if x.get(k):
                tiszta[k] = _rovid(x.get(k))
        tiszta["reszleges"] = x.get("reszleges") is True
        bontas = x.get("bontas") if isinstance(x.get("bontas"), dict) else {}
        b = {}
        for al, ertek in list(bontas.items())[:_BONTAS_MAX]:
            if isinstance(ertek, dict):
                b[_rovid(al, 40)] = {k: _szam(ertek.get(k)) for k in ("24h", "7d") if k in ertek}
        if b:
            tiszta["bontas"] = b
        if any(tiszta.get(k) is not None for k in _SZAM_MEZOK) or b:
            ki["metrikak"][m] = tiszta
    nm = d.get("nem_mert") if isinstance(d.get("nem_mert"), dict) else {}
    for m in METRIKAK:
        if m not in ki["metrikak"]:
            ki["nem_mert"][m] = _rovid(nm.get(m)) or "a termék nem adta meg"
    kuszob = max(SZO_KUSZOB, _szam(d.get("top_szavak_kuszob")) or 0)
    szavak = d.get("top_szavak") if isinstance(d.get("top_szavak"), list) else []
    for x in szavak[:100]:
        if not isinstance(x, dict):
            continue
        szo, db = str(x.get("szo") or "").strip().lower(), _szam(x.get("db"))
        if db is not None and db >= kuszob and _SZO.match(szo) and not szemelyes_minta(szo):
            ki["top_szavak"].append({"szo": szo, "db": db})
    ki["top_szavak"] = sorted(ki["top_szavak"], key=lambda s: (-s["db"], s["szo"]))[:SZO_MAX]
    ki["top_szavak_kuszob"] = kuszob
    return ki


# ══ 3. HTTP (egy helyen: a kulcs a fejlécben, átirányítás nincs, a hibaszöveg titok nélkül) ══════════════════════

async def _valodi_get(cim: str, fejlec: dict, ido: float) -> tuple[int, bytes]:
    import httpx
    async with httpx.AsyncClient(timeout=ido, follow_redirects=False, headers={"User-Agent": UA}) as c:
        async with c.stream("GET", cim, headers=fejlec) as v:
            darabok, n = [], 0
            async for d in v.aiter_bytes():
                n += len(d)
                if n > MAX_VALASZ_BAJT:
                    raise ValueError("túl nagy válasz")
                darabok.append(d)
            return v.status_code, b"".join(darabok)


#: a tesztek ezt cserélik (a tesztkészlet hálózat nélkül fut); (url, fejléc, idő) → (status, törzs)
_HTTP = _valodi_get


@dataclass
class Blokk:
    """Egy termék egy lekérdezése."""
    termek: str
    allapot: str = "ismeretlen"              # rendben | ismeretlen | nincs_bekotve
    ok: str = ""
    http: int | None = None
    forras: str = ""
    lekerdezve: datetime | None = None
    adat: dict = field(default_factory=dict)  # a `tisztit` kimenete

    @property
    def nev(self) -> str:
        return TERMEKEK[self.termek]["nev"]

    def kimenet(self) -> dict:
        a = self.adat or {}
        return {"termek": self.termek, "nev": self.nev, "allapot": self.allapot, "ok": self.ok or None,
                "forras": self.forras, "lekerdezve": self.lekerdezve.isoformat() if self.lekerdezve else None,
                "adat_ideje": a["generalva"].isoformat() if a.get("generalva") else None,
                "inditas": a["inditas"].isoformat() if a.get("inditas") else None,
                "metrikak": a.get("metrikak") or {}, "nem_mert": a.get("nem_mert") or {},
                "top_szavak": a.get("top_szavak") or []}


async def lekerdez(termek: str, *, most: datetime | None = None) -> Blokk:
    """Egy termék végpontja. Sosem dob: minden hiba „ismeretlen” az okával (kulcs és URL-paraméter nélkül)."""
    most = most or _most()
    b = Blokk(termek, forras=url(termek), lekerdezve=most)
    if not bekotott(termek):
        b.allapot = "nincs_bekotve"
        b.ok = f"nincs kulcs (hiányzó Railway-változó: {TERMEKEK[termek]['kulcs_env']} vagy {KOZOS_KULCS_ENV})"
        return b
    try:
        status, torzs = await asyncio.wait_for(
            _HTTP(url(termek), {"Authorization": f"Bearer {kulcs(termek)}"}, HIVAS_IDO_S), HIVAS_IDO_S + 2)
    except asyncio.TimeoutError:
        b.ok = f"a végpont {int(HIVAS_IDO_S)} mp alatt nem válaszolt"
        return b
    except Exception as e:  # noqa: BLE001 — a hibaszöveg URL-t vihetne: csak a típus megy tovább
        b.ok = f"a végpont nem érhető el ({type(e).__name__})"
        return b
    b.http = status
    if status == 404:
        b.ok = "a végpont nincs telepítve, vagy a termékben nincs PULT_KULCS (HTTP 404)"
        return b
    if status in (401, 403):
        b.ok = (f"a termék elutasította a kérést (HTTP {status}) — a két oldalon nem ugyanaz a kulcs, vagy a végpont "
                f"még nincs telepítve (a Studio bejelentkezési kapuja ilyenkor 401-et ad)")
        return b
    if 300 <= status < 400:
        b.ok = f"a végpont átirányít (HTTP {status}) — nem követjük"
        return b
    if status >= 400:
        b.ok = f"a végpont hibát adott (HTTP {status})"
        return b
    szoveg = torzs.decode("utf-8", errors="replace")
    minta = szemelyes_minta(szoveg)
    if minta:
        logger.error("pult: a(z) %s válaszában %s alakú minta — a válasz elutasítva", termek, minta)
        b.ok = (f"a válasz személyes adatnak látszó mintát tartalmazott ({minta}) — a Pult nem adja tovább; a termék "
                f"végpontját javítani kell")
        return b
    try:
        b.adat = tisztit(json.loads(szoveg), termek)
    except (ValueError, TypeError) as e:
        b.ok = f"a válasz nem olvasható ({str(e)[:120]})"
        return b
    b.allapot = "rendben"
    return b


async def lekerdez_mind(termekek=None, *, most: datetime | None = None) -> list[Blokk]:
    most = most or _most()
    nevek = [t for t in TERMEKEK if t in set(termekek or ())] or list(TERMEKEK)
    return list(await asyncio.gather(*(lekerdez(t, most=most) for t in nevek)))


# ══ 4. A VÁLASZ (a kód rakja össze) ═══════════════════════════════════════════════════════════════════════════════

def _ertek(x: dict, k: str) -> str:
    v = x.get(k)
    return "ismeretlen" if v is None else _ezres(v)


def _metrika_sor(m: str, x: dict, inditas: datetime | None) -> str:
    reszek = []
    if "24h" in x:
        reszek.append(f"24 óra {_ertek(x, '24h')}")
    if "7d" in x:
        reszek.append(f"7 nap {_ertek(x, '7d')}")
    if "osszes" in x:
        reszek.append(f"összesen {_ertek(x, 'osszes')}")
    sor = f"{METRIKAK[m]}: " + " · ".join(reszek or ["ismeretlen"])
    if x.get("egyseg"):
        sor += f" ({x['egyseg']})"
    if x.get("bontas"):
        sor += " — " + "; ".join(f"{al}: " + ", ".join(f"{'24 óra' if k == '24h' else '7 nap'} "
                                                     f"{'ismeretlen' if v is None else _ezres(v)}"
                                                     for k, v in ertek.items())
                                 for al, ertek in x["bontas"].items())
    if x.get("reszleges"):
        sor += (f" [részleges: memóriabeli számláló, az újraindulás óta"
                + (f" ({_helyi(inditas)})" if inditas else "") + "]")
    if x.get("forras"):
        sor += f" · forrás: {x['forras']}"
    if x.get("megjegyzes"):
        sor += f" · {x['megjegyzes']}"
    return sor


ALLAPOT_SZO = {"rendben": "", "ismeretlen": " — ISMERETLEN", "nincs_bekotve": " — NINCS BEKÖTVE"}


def osszeall(blokkok: list[Blokk], most: datetime) -> str:
    """A `valasz`: termékenként a számok, a nem mért mezők, a keresőszavak, a forrás és a két időpont."""
    s = [f"PULT — a saját termékek telemetriája, {_helyi(most)} (Budapest). Összesített számok, személyes adat nélkül."]
    for b in blokkok:
        s.append("")
        s.append(f"▸ {b.nev}{ALLAPOT_SZO.get(b.allapot, '')}")
        if b.allapot != "rendben":
            s.append(f"  ismeretlen (nem 0) — {b.ok}.")
        else:
            a = b.adat
            for m in METRIKAK:
                if m in a["metrikak"]:
                    s.append("  " + _metrika_sor(m, a["metrikak"][m], a.get("inditas")))
            for m, ok in a["nem_mert"].items():
                s.append(f"  {METRIKAK[m]}: nem mért (nem 0) — {ok}")
            if a["top_szavak"]:
                s.append(f"  Leggyakoribb keresőszavak (7 nap, legalább {a['top_szavak_kuszob']} különböző keresőtől): "
                         + ", ".join(f"{x['szo']} {x['db']}" for x in a["top_szavak"]))
            elif "keresesek" in a["metrikak"]:
                s.append(f"  Keresőszó: egy sem érte el a küszöböt ({a['top_szavak_kuszob']} különböző kereső).")
        lab = [f"Forrás: {b.forras}"]
        if b.adat.get("generalva"):
            lab.append(f"a termék számolta: {_helyi(b.adat['generalva'])}")
        lab.append(f"lekérdezve: {_helyi(b.lekerdezve or most)}")
        s.append("  " + " · ".join(lab))
    return "\n".join(s)


# ══ 5. A FELDWEBEL ÉS A LEUTNANT ESZKÖZE ══════════════════════════════════════════════════════════════════════════

PULT_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": (
        "PULT — a saját termékeink (Lexonomics, Echolot, Studio, StatData) telemetriája: belépések, regisztrációk, "
        "keresések és a leggyakoribb keresőszavak, forgalom, hibák — összesítve, személyes adat nélkül. Paraméter "
        "nélkül mind a négy termék. `nezet=\"jelzesek\"`: a Faber-érzékelő naplója (tartós hiba, elérhetetlenség, "
        "visszaesés). A `valasz` mezőt add tovább VÁLTOZATLANUL; az „ismeretlen” és a „nem mért” nem nulla."),
    "parameters": {"type": "object", "properties": {
        "termek": {"type": "array", "items": {"type": "string", "enum": list(TERMEKEK)}},
        "nezet": {"type": "string", "enum": ["szamok", "jelzesek"]},
    }}}}

SZABALY = ("A számok a termékek saját végpontjából jönnek (forrás és időpont termékenként). Az „ismeretlen” azt "
           "jelenti, hogy a végpont nem válaszolt; a „nem mért”, hogy a termék nem számolja — egyik sem nulla.")
CSAK_CLAUDE = "a Pult a saját termékeink adata: csak Claude-modell kérheti"


def eszkoz_definiciok() -> list:
    """Csak Claude-elsődlegességnél (a termékek telemetriája saját üzleti adat, mint a `sajat_adat`)."""
    try:
        import futar_kliens
        return [PULT_DEF] if futar_kliens.claude_elerheto() else []
    except Exception:  # noqa: BLE001
        return []


def tartalom(nev: str, eredmeny) -> bool:
    """Az eszköz valódi adatot adott-e — ettől a kör védett (csak Claude-dal megy tovább)."""
    return nev == ESZKOZ and isinstance(eredmeny, str) and not eredmeny.lstrip().startswith('{"error"')


def _hiba(s: str) -> str:
    return json.dumps({"error": s}, ensure_ascii=False)


_TERMEK_SZO = {
    "lexonomics": re.compile(r"\blexonomics|\blexo\b|\bnexonomics"),
    "echolot": re.compile(r"\becholot|\becho\b|echolotnews"),
    "studio": re.compile(r"\bstudio\b|\bstudiob|\bstudiot|\bstudionak|\bconversioneditor|\bdocconverter"),
    "statdata": re.compile(r"\bstatdata|\bmakronom|\bstatadatok"),
}
_PULT_SZO = re.compile(r"\bpult\b|\bpultot\b|\bpultra\b|\btelemetri|\bsajat\s+termek|\btermekeink|\bfelhasznaloink")
_METRIKA_SZO = re.compile(
    r"\bbelep(tek|ett|esek|esi|o|ok)\b|\bbejelentkez|\bregisztr|\bfeliratkoz|\bforgalm|\blatogat|\bfelhasznal|"
    r"\bkerest(ek|e|ek-e)\b|\bkereses(ek|i|t)\b|\bkeresoszav|\bmit\s+keres(nek|tek)|\bhibak\b|\bhibaarany|"
    r"\bhany\s+(hiba|kereses|belepes|user|felhasznalo|regisztr|latogato)|\bhanyan\b|\bhasznal(jak|tak|ja)\b")


def szandek(szoveg: str) -> list[str]:
    """A kérdezett termékek a Kommandant szövegéből — LLM nélkül. Üres lista: nem a Pultnak szól. A „pult” /
    „telemetria” szó magában is elég (minden termék); a termék neve csak egy mérőszóval együtt."""
    s = _ekezet_nelkul(szoveg)
    if not s.strip():
        return []
    nevek = [t for t, m in _TERMEK_SZO.items() if m.search(s)]
    if _PULT_SZO.search(s):
        return nevek or list(TERMEKEK)
    if nevek and _METRIKA_SZO.search(s):
        return nevek
    return []


async def hiv(args: dict | None, *, modell: str = "", kor: dict | None = None, most: datetime | None = None,
              tar_=None) -> str:
    """A Feldwebel (és a Leutnant) `pult` hívása. Termék nélkül a Kommandant mostani üzenete (`kor["text"]`) dönt,
    ha az sem: mind a négy. Nem Claude-modell: kimondott hiba."""
    import futar_kliens
    a = args if isinstance(args, dict) else {}
    if not futar_kliens.claude_modell(modell):
        logger.warning("pult: hívás elutasítva (a kört nem Claude adta: %s)", modell or "?")
        return _hiba(f"{CSAK_CLAUDE} (ezt a kört a(z) {modell or 'ismeretlen modell'} adta)")
    most = most or _most()
    if a.get("nezet") == "jelzesek":
        try:
            jel = await asyncio.to_thread((tar_ or tar()).jelzesek, 20)
        except Exception as e:  # noqa: BLE001
            return _hiba(f"a Pult naplója most nem olvasható ({type(e).__name__})")
        return json.dumps({"pult": 1, "nezet": "jelzesek", "mod": mod(), "pg": (tar_ or tar()).pg,
                           "valasz": jelzes_szoveg(jel, most), "jelzesek": jel}, ensure_ascii=False, default=str)
    termekek = [t for t in (a.get("termek") or []) if t in TERMEKEK] if isinstance(a.get("termek"), list) else []
    if isinstance(a.get("termek"), str) and a["termek"] in TERMEKEK:
        termekek = [a["termek"]]
    if not termekek:
        termekek = szandek(str((kor or {}).get("text") or "")) or list(TERMEKEK)
    try:
        blokkok = await lekerdez_mind(termekek, most=most)
    except Exception as e:  # noqa: BLE001
        logger.error("pult: hiba: %s", type(e).__name__)
        return _hiba(f"a Pult most nem futott le: {type(e).__name__}")
    for b in blokkok:
        logger.info("pult: %s → %s", b.termek, b.allapot)          # a kulcs és a számok nem kerülnek naplóba
    try:
        import nyom
        nyom.jel("pult", {"termekek": termekek, "allapot": {b.termek: b.allapot for b in blokkok}})
    except Exception:  # noqa: BLE001
        pass
    return json.dumps({"pult": 1, "termekek": termekek, "valasz": osszeall(blokkok, most),
                       "termek_adatok": [b.kimenet() for b in blokkok], "szabaly": SZABALY},
                      ensure_ascii=False, default=str)


# ══ 6. A TÁR: pillanatok és a Faber-érzékelő naplója (Postgres a pgtar-on; DSN nélkül memória) ═══════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS pult_pillanat (
    id        bigserial PRIMARY KEY,
    ido       timestamptz NOT NULL DEFAULT now(),
    termek    text NOT NULL,
    allapot   text NOT NULL,
    http      integer,
    ok        text,
    metrikak  jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS pult_pillanat_termek_ido ON pult_pillanat (termek, ido);
CREATE TABLE IF NOT EXISTS pult_jelzes (
    id        bigserial PRIMARY KEY,
    ido       timestamptz NOT NULL DEFAULT now(),
    termek    text NOT NULL,
    jel       text NOT NULL,
    metrika   text,
    alairas   text NOT NULL,
    mod       text NOT NULL,
    kimenet   text NOT NULL,
    leiras    text NOT NULL,
    kerelem   integer
);
CREATE INDEX IF NOT EXISTS pult_jelzes_alairas_ido ON pult_jelzes (alairas, ido);
"""


@dataclass
class Pillanat:
    ido: datetime
    termek: str
    allapot: str
    http: int | None = None
    ok: str = ""
    metrikak: dict = field(default_factory=dict)    # metrika → {"24h", "7d", "reszleges"} (szó nincs benne)


def pillanat_blokkbol(b: Blokk) -> Pillanat:
    """A tárolt pillanat csak a számokat viszi (a keresőszavakat és a szöveges mezőket nem)."""
    met = {}
    for m, x in ((b.adat or {}).get("metrikak") or {}).items():
        met[m] = {k: x.get(k) for k in ("24h", "7d") if k in x} | {"reszleges": bool(x.get("reszleges"))}
    return Pillanat(b.lekerdezve or _most(), b.termek, b.allapot, b.http, b.ok[:300], met)


class MemTar:
    pg = False

    def __init__(self):
        self._zar = threading.Lock()
        self.pillanatok: list[Pillanat] = []
        self.naplo: list[dict] = []

    def ment(self, p: Pillanat) -> None:
        with self._zar:
            self.pillanatok.append(p)
            hatar = p.ido - timedelta(days=MEGORZES_NAP)
            self.pillanatok = [x for x in self.pillanatok if x.ido >= hatar]

    def tortenet(self, termek: str, tol: datetime) -> list[Pillanat]:
        with self._zar:
            return sorted((x for x in self.pillanatok if x.termek == termek and x.ido >= tol), key=lambda x: x.ido)

    def volt_jelzes(self, alairas: str, tol: datetime) -> bool:
        with self._zar:
            return any(j["alairas"] == alairas and j["ido"] >= tol for j in self.naplo)

    def naploz(self, j: dict) -> None:
        with self._zar:
            self.naplo.append(dict(j))

    def jelzesek(self, n: int = 20) -> list[dict]:
        with self._zar:
            return [dict(j, ido=j["ido"].isoformat()) for j in sorted(self.naplo, key=lambda j: j["ido"])[-n:][::-1]]


class PgTar:
    pg = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def _k(self):
        import pgtar
        return pgtar.kapcsolat(self.dsn)

    def _sema(self, k):
        import pgtar
        pgtar.sema(k, "pult", SEMA)

    def ment(self, p: Pillanat) -> None:
        import pgtar
        with self._k() as k:
            self._sema(k)
            k.execute("INSERT INTO pult_pillanat (ido, termek, allapot, http, ok, metrikak) VALUES (%s,%s,%s,%s,%s,%s)",
                      [p.ido, p.termek, p.allapot, p.http, p.ok, pgtar.jsonb(p.metrikak)])
            k.execute("DELETE FROM pult_pillanat WHERE ido < %s", [p.ido - timedelta(days=MEGORZES_NAP)])

    def tortenet(self, termek: str, tol: datetime) -> list[Pillanat]:
        with self._k() as k:
            self._sema(k)
            sorok = k.execute("SELECT ido, termek, allapot, http, ok, metrikak FROM pult_pillanat "
                              "WHERE termek = %s AND ido >= %s ORDER BY ido", [termek, tol]).fetchall()
        return [Pillanat(r["ido"], r["termek"], r["allapot"], r["http"], r["ok"] or "", r["metrikak"] or {})
                for r in sorok]

    def volt_jelzes(self, alairas: str, tol: datetime) -> bool:
        with self._k() as k:
            self._sema(k)
            return k.execute("SELECT 1 FROM pult_jelzes WHERE alairas = %s AND ido >= %s LIMIT 1",
                             [alairas, tol]).fetchone() is not None

    def naploz(self, j: dict) -> None:
        with self._k() as k:
            self._sema(k)
            k.execute("INSERT INTO pult_jelzes (ido, termek, jel, metrika, alairas, mod, kimenet, leiras, kerelem) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      [j["ido"], j["termek"], j["jel"], j.get("metrika"), j["alairas"], j["mod"], j["kimenet"],
                       j["leiras"], j.get("kerelem")])

    def jelzesek(self, n: int = 20) -> list[dict]:
        with self._k() as k:
            self._sema(k)
            sorok = k.execute("SELECT ido, termek, jel, metrika, alairas, mod, kimenet, leiras, kerelem FROM pult_jelzes "
                              "ORDER BY ido DESC LIMIT %s", [int(n)]).fetchall()
        return [dict(r, ido=r["ido"].isoformat()) for r in sorok]


_MEM = MemTar()


def tar():
    """A folyamat tára: Postgres, ha van (`pgtar.van()`); különben memória (újraindulásig él — `pg` hamis)."""
    try:
        import pgtar
        return PgTar() if pgtar.van() else _MEM
    except Exception:  # noqa: BLE001
        return _MEM


# ══ 7. AZ ÍTÉLET (determinisztikus, modell nélkül) ═════════════════════════════════════════════════════════════════

@dataclass
class Jel:
    termek: str
    jel: str                 # tartos_hiba | elerhetetlen | visszaeses
    metrika: str | None
    leiras: str              # számok, keresőszó nélkül

    @property
    def alairas(self) -> str:
        return f"pult|{self.termek}|{self.jel}|{self.metrika or '-'}"


def _hibas(p: Pillanat) -> tuple[bool, int | None, int | None]:
    h = (p.metrikak.get("hibak") or {}).get("24h")
    f = (p.metrikak.get("forgalom") or {}).get("24h")
    if p.allapot != "rendben" or h is None or h < HIBA_MIN:
        return False, h, f
    return (f is None or f == 0 or h >= HIBA_ARANY * f), h, f


def _elerhetetlen(p: Pillanat) -> bool:
    """Nem válaszol (hálózat, időtúllépés, 5xx). A 401/403/404 és a „nincs bekötve” beállítás, nem kiesés."""
    return p.allapot == "ismeretlen" and p.http not in (401, 403, 404) and not (p.http and 300 <= p.http < 400)


def _ertek24(p: Pillanat, m: str) -> int | None:
    x = p.metrikak.get(m) or {}
    if p.allapot != "rendben" or x.get("reszleges"):
        return None
    return x.get("24h")


def _nap_ertekek(tortenet: list[Pillanat], ido: datetime, m: str) -> list[int]:
    """Az előző 7 nap azonos órájának értékei (±90 perc, a legközelebbi pillanat)."""
    ki = []
    for nap in range(1, 8):
        cel = ido - timedelta(days=nap)
        jo = [(abs((p.ido - cel).total_seconds()), v) for p in tortenet
              if abs((p.ido - cel).total_seconds()) <= NAP_TURES_S and (v := _ertek24(p, m)) is not None]
        if jo:
            ki.append(min(jo)[1])
    return ki


def _visszaesett(tortenet: list[Pillanat], p: Pillanat, m: str) -> tuple[bool, int | None, float | None, int]:
    v = _ertek24(p, m)
    alap = _nap_ertekek(tortenet, p.ido, m)
    if v is None or len(alap) < VISSZAESES_MIN_NAP:
        return False, v, None, len(alap)
    med = statistics.median(alap)
    return (med >= VISSZAESES_MIN_ALAP and v <= VISSZAESES_ARANY * med), v, med, len(alap)


def itel(termek: str, tortenet: list[Pillanat], *, most: datetime | None = None) -> list[Jel]:
    """A termék pillanataiból (időrendben) a jelek. Tiszta függvény: a küszöbök a modul állandói."""
    most = most or _most()
    if not tortenet:
        return []
    nev = TERMEKEK[termek]["nev"]
    jelek: list[Jel] = []
    utolso = tortenet[-1]

    # TARTÓS HIBA: az utolsó pillanatok egybefüggő sora, mind a küszöb fölött
    sor = []
    for p in reversed(tortenet):
        ok, _, _ = _hibas(p)
        if not ok:
            break
        sor.append(p)
    if len(sor) >= TARTOS_MIN_PILLANAT and (sor[0].ido - sor[-1].ido) >= timedelta(hours=TARTOS_MIN_ORA):
        _, h, f = _hibas(sor[0])
        ora = (sor[0].ido - sor[-1].ido).total_seconds() / 3600
        arany = f" a 24 órás forgalom ({_ezres(f)}) {h / f:.1%}-a," if f else ""
        jelek.append(Jel(termek, "tartos_hiba", "hibak",
                         f"{nev}: a 24 órás hibaszám {_ezres(h)},{arany} {len(sor)} egymást követő mérésen, "
                         f"{ora:.1f} órája (küszöb: legalább {HIBA_MIN} hiba és a forgalom {HIBA_ARANY:.0%}-a, "
                         f"{TARTOS_MIN_PILLANAT} mérésen, {TARTOS_MIN_ORA:g} órán át)."))

    # ELÉRHETETLEN: az utolsó pillanatok egybefüggő sora, mind kiesés, legalább ELERHETETLEN_ORA óta
    sor = []
    for p in reversed(tortenet):
        if not _elerhetetlen(p):
            break
        sor.append(p)
    if len(sor) >= ELERHETETLEN_MIN_PILLANAT and (most - sor[-1].ido) >= timedelta(hours=ELERHETETLEN_ORA):
        ora = (most - sor[-1].ido).total_seconds() / 3600
        jelek.append(Jel(termek, "elerhetetlen", None,
                         f"{nev}: a Pult-végpont {ora:.1f} órája nem válaszol ({len(sor)} egymást követő mérés; az "
                         f"utolsó ok: {sor[0].ok or 'ismeretlen'}). Küszöb: {ELERHETETLEN_ORA:g} óra, "
                         f"{ELERHETETLEN_MIN_PILLANAT} mérés."))

    # VISSZAESÉS: a két utolsó pillanat mindegyike a 7 napos medián fele alatt
    if utolso.allapot == "rendben" and len(tortenet) >= 2:
        elozo = tortenet[-2]
        for m in VISSZAESES_METRIKAK:
            ok1, v, med, n = _visszaesett(tortenet, utolso, m)
            ok2, _, _, _ = _visszaesett(tortenet, elozo, m)
            if ok1 and ok2:
                jelek.append(Jel(termek, "visszaeses", m,
                                 f"{nev}: {METRIKAK[m].lower()} 24 órás száma {_ezres(v)}, az előző {n} nap azonos "
                                 f"órájának mediánja {med:g} — {v / med:.0%} (küszöb: a medián "
                                 f"{VISSZAESES_ARANY:.0%}-a, legalább {VISSZAESES_MIN_ALAP} alapon, két egymást követő "
                                 f"mérésen)."))
    return jelek


# ══ 8. A FABER-ÉRZÉKELŐ KÖRE ═══════════════════════════════════════════════════════════════════════════════════════

FELADAT = ("Derítsd ki az okát a termék repójában (a naplóból, a kódból, a legutóbbi változásokból), és javítsd, ha "
           "kódhiba; teszt a hibára. Ha nem kódhiba (kiesés, keret, beállítás, éles adat), ne változtass semmit, és "
           "a jelentésben mondd ki, mi kellene hozzá. Éles adatbázishoz, Railway-hez, deployhoz ne nyúlj.")


def kerelem_szoveg(j: Jel) -> str:
    """A Faber kívánsága: ÖSSZESÍTÉS (termék, jel, számok). Keresőszó, nyers adat nem kerül bele."""
    import hopsz
    return hopsz.kitakar(f"PULT (automatikus): {j.leiras} {FELADAT}")


def _faber(j: Jel, most: datetime) -> tuple[str, int | None]:
    """Élő módban a jel a meglévő gépi kapun át (`hopsz.jelez`) → (kimenet, Bridge-üzenet id)."""
    t = TERMEKEK[j.termek]
    if not t["faber_repo"]:
        return "nincs_muhely", None
    import hopsz
    lelet = hopsz.Lelet(tipus="hiany", eszkoz=t["hopsz_eszkoz"], hibatipus=f"pult_{j.jel}",
                        hiba=hopsz._vag(j.leiras, hopsz.HIBA_MAX), ok="a Pult determinisztikus küszöbe",
                        kulcs=j.alairas)
    mid = hopsz.jelez(lelet, feladat=f"a Pult óránkénti mérése ({t['nev']})", probalt="—", most=most.timestamp(),
                      forras=FABER_FORRAS, szoveg=kerelem_szoveg(j))
    return ("kerelem", mid) if mid else ("kapu", None)


async def kor(*, most: datetime | None = None, tar_=None) -> dict:
    """Egy érzékelő-kör: a bekötött termékek lekérdezése, a pillanatok mentése, az ítélet, a napló (és élő módban a
    kérelem). SOHA nem dob. Vissza: {"termekek", "jelek", "naplozva", "kerelmek", "kihagyva"}."""
    most = most or _most()
    ki = {"mod": mod(), "termekek": [], "jelek": [], "naplozva": [], "kerelmek": [], "kihagyva": []}
    if ki["mod"] == "ki":
        return ki
    t_ = tar_ or tar()
    nevek = [t for t in TERMEKEK if bekotott(t)]
    if not nevek:
        ki["kihagyva"].append("egy termék sincs bekötve (nincs PULT_KULCS)")
        return ki
    try:
        blokkok = await lekerdez_mind(nevek, most=most)
    except Exception as e:  # noqa: BLE001
        ki["kihagyva"].append(f"a lekérdezés nem futott le ({type(e).__name__})")
        return ki
    for b in blokkok:
        ki["termekek"].append(f"{b.termek}:{b.allapot}")
        try:
            await asyncio.to_thread(t_.ment, pillanat_blokkbol(b))
            tortenet = await asyncio.to_thread(t_.tortenet, b.termek, most - timedelta(days=8, hours=2))
        except Exception as e:  # noqa: BLE001
            logger.warning("pult: a tár nem írható/olvasható (%s)", type(e).__name__)
            ki["kihagyva"].append(f"{b.termek}: a tár nem érhető el ({type(e).__name__})")
            continue
        for j in itel(b.termek, tortenet, most=most):
            ki["jelek"].append(j.alairas)
            try:
                if await asyncio.to_thread(t_.volt_jelzes, j.alairas, most - timedelta(seconds=ISMETLES_TILTAS_S)):
                    ki["kihagyva"].append(f"{j.alairas}: 7 napon belül már jelezve")
                    continue
                kimenet, mid = ("arnyek", None) if ki["mod"] == "arnyek" else _faber(j, most)
                await asyncio.to_thread(t_.naploz, {"ido": most, "termek": j.termek, "jel": j.jel,
                                                    "metrika": j.metrika, "alairas": j.alairas, "mod": ki["mod"],
                                                    "kimenet": kimenet, "leiras": j.leiras, "kerelem": mid})
            except Exception as e:  # noqa: BLE001
                logger.warning("pult: a jel naplózása nem sikerült (%s)", type(e).__name__)
                ki["kihagyva"].append(f"{j.alairas}: a napló nem írható ({type(e).__name__})")
                continue
            ki["naplozva"].append(f"{j.alairas}:{kimenet}")
            if mid:
                ki["kerelmek"].append(mid)
            logger.warning("PULT-jel (%s, %s): %s", ki["mod"], kimenet, j.leiras)
    return ki


def jelzes_szoveg(jelzesek: list[dict], most: datetime) -> str:
    kimenet_szo = {"arnyek": "árnyék — kérelem nem ment", "kerelem": "kérelem a Fabernek",
                   "kapu": "a HOPSZ kapuja nem engedte (plafon, ismétlés, kikapcsolva)",
                   "nincs_muhely": "a terméknek nincs Faber-műhelye — csak napló"}
    s = [f"PULT — a Faber-érzékelő naplója, {_helyi(most)} (Budapest). Mód: {mod()} "
         f"({'kérelem nem megy, csak a napló' if mod() == 'arnyek' else 'élő' if mod() == 'el' else 'kikapcsolva'})."]
    if not jelzesek:
        s.append("Nincs jelzés: egy termék sem lépte át a küszöböt (tartós hiba, elérhetetlenség, visszaesés).")
    for j in jelzesek:
        ido = _ido(j.get("ido"))
        s.append(f"• {_helyi(ido) if ido else '?'} — {j.get('leiras')} [{kimenet_szo.get(j.get('kimenet'), j.get('kimenet'))}"
                 + (f", #{j['kerelem']}" if j.get("kerelem") else "") + "]")
    return "\n".join(s)


_KOV: dict = {"ido": 0.0}
_FUT: set = set()


def cron_lepes(most_bp: datetime | None = None) -> bool:
    """Percenként a `server._cron_loop`-ból: `PULT_KOR_PERC` percenként egy érzékelő-kör háttérfeladatként. A
    cron-hurkot nem tartja fel, sosem dob. `PULT_FABER=ki` vagy kulcs nélkül nem indul."""
    try:
        if mod() == "ki" or time.time() < _KOV["ido"] or not any(bekotott(t) for t in TERMEKEK) or _FUT:
            return False
        _KOV["ido"] = time.time() + kor_perc() * 60
        loop = asyncio.get_running_loop()
        f = loop.create_task(kor())
        _FUT.add(f)
        f.add_done_callback(_FUT.discard)
        return True
    except Exception as e:  # noqa: BLE001 — az ütemező hibája ne állítsa meg a cront
        logger.error("pult: ütemezési hiba: %s", type(e).__name__)
        return False


#: Három IDEIGLENES próbakérdés (11-30) — a Kommandant valódi kérdései jönnek a helyükre. Mindegyik regressziós próba
#: (tests/test_pult.py): a szándék előtölti az eszközt, a termékek rögzítettek, a válaszban forrás és időpont van, az
#: elérhetetlen termék „ismeretlen”, és személyes adat nincs benne.
PROBA_KERDESEK: tuple[dict, ...] = (
    {"tema": "Lexonomics belépések", "ideiglenes": True,
     "kerdes": "Hányan léptek be a Lexonomicsba az elmúlt héten, és mit kerestek a legtöbben?",
     "termekek": ["lexonomics"]},
    {"tema": "Echolot forgalom és hibák", "ideiglenes": True,
     "kerdes": "Mekkora volt tegnap az Echolot forgalma, és vannak-e hibák?",
     "termekek": ["echolot"]},
    {"tema": "minden termék", "ideiglenes": True,
     "kerdes": "Mutasd a pultot: hány regisztráció jött a termékeinkbe ezen a héten?",
     "termekek": ["lexonomics", "echolot", "studio", "statdata"]},
)
