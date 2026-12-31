"""NYOM (2026-11-29) — minden kör (egy kérés → egy válasz) rögzített nyoma: ebből tanul a Bridge.

MIÉRT
-----
Az OpenJarvis (Stanford, Apache-2.0) tanuló hurkának alapja a nyom: mit kértek, melyik modell felelt, milyen
eszközökkel, mennyiért, és JÓ LETT-E. A Bridge eddig csak a költést könyvelte (`llm_kapu._konyvel`), a kimenetet
nem. Nyom nélkül a szintválasztás (`llm_kapu.SZINT_TABLA`) kézzel írt hit marad; nyommal mérés.

MIT AD
------
* `kor(cel, kerdes, …)` — környezetkezelő a kör köré. A körön belül a modellhívás (`hivas`) és az eszközhívás
  (`eszkoz`) egy-egy sorral jelentkezik; a kör végén a nyom elkészül és a tárba kerül. A gyűjtő SOHA nem dob
  kivételt a hívóra: a nyom hiánya nem állíthatja meg a választ.
* `osztalyoz(cel, kerdes)` — a kérés osztálya, determinisztikusan (LLM nélkül): `<cél-család>|<jelleg>`.
* `kimenet_pont(…)` — a kör gépi minősítése 0..1 között, a kör saját jeleiből (üres válasz, képesség-hiány,
  csonkolás, eszközhiba, tartalékra váltás, körplafon).
* `visszajelzes_szovegbol(uzenet, elozo_kerdes)` — a Kommandant KÖVETKEZŐ üzenete a legerősebb jel: „nem ezt
  kértem”, „megint rossz”, ugyanaz a kérdés újra → −1; „köszi”, „szuper” → +1. A hívó ezt az előző körhöz írja
  (`tar.visszajelez_utolso`).
* `Nyom.siker()` — a tanuló ezt az egy számot használja: a gépi pont, a Kommandant jelével felülírva.

ADATVÉDELEM
-----------
A kérdésből legfeljebb `KERDES_MAX` karakter marad. A nyomtár a saját Postgresünk; kínai modellnek nem megy ki
(a tanuló determinisztikus, a nyomot LLM nem olvassa). A `csak_claude` jelző megmarad a nyomon, hogy egy későbbi
LLM-es elemzés (hibaklaszterezés) tudja, mit nem adhat SiliconFlow-modellnek.

BEKÖTÉS (az Opus-prompt 01 írja le): `llm_kapu._konyvel` → `nyom.hivas(...)` (a SiliconFlow-ágon `llm_kapu.nyom_sf`);
a Feldwebel és a feladat-ügynök eszközvégrehajtója → `nyom.eszkoz(...)`; a kör belépési pontja
(`server._asszisztens_kor`) → `with nyom.kor(...)`. A Postgres-tárba háttérszál ír (`_Iro`, `urit`).
"""
from __future__ import annotations

import atexit
import contextvars
import hashlib
import logging
import re
import threading
import time
import unicodedata
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field

import pgtar

logger = logging.getLogger("nyom")

KERDES_MAX = 600
SZINTEK = ("olcso", "kozep", "okos")


# ══ 1. A NYOM ═══════════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Nyom:
    kor_id: str
    cel: str = ""                 # a `purpose`, ahogy a kapu kapta (pl. "feldwebel", "ugynok/12/futas")
    osztaly: str = ""             # `osztalyoz()` eredménye
    beszelgetes: str = ""         # csatorna + beszélgetés azonosító (a visszajelzés ehhez köt)
    kerdes: str = ""
    szint: str = ""               # a kör LEGMAGASABB használt szintje (ez felelt)
    tabla_szint: str = ""         # amit a kézi tábla mondott (árnyék-összevetéshez)
    modell: str = ""
    eszkozok: list[str] = field(default_factory=list)       # sorrendben, ismétléssel
    eszkoz_hibak: list[str] = field(default_factory=list)   # a hibázó eszközök neve
    hivasok: int = 0
    usd: float = 0.0
    ido_s: float = 0.0
    be_token: int = 0
    ki_token: int = 0
    jelek: dict = field(default_factory=dict)   # ures, hiany, csonka, tartalek, korplafon, felfedezes, …
    kimenet: float | None = None                # gépi pont 0..1
    visszajelzes: float | None = None           # a Kommandant jele −1..1
    csak_claude: bool = False
    kezdet: float = 0.0                         # unix mp

    def siker(self) -> float | None:
        """A tanuló mércéje. A Kommandant kimondott jele felülírja a gépi pontot."""
        if self.kimenet is None and self.visszajelzes is None:
            return None
        gepi = 0.7 if self.kimenet is None else self.kimenet
        if self.visszajelzes is None:
            return gepi
        if self.visszajelzes < 0:
            return min(gepi, 0.15)
        if self.visszajelzes > 0:
            return max(gepi, 0.9)
        return gepi

    def szotar(self) -> dict:
        return asdict(self)

    @classmethod
    def szotarbol(cls, d: dict) -> "Nyom":
        ismert = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**ismert)


# ══ 2. OSZTÁLYOZÁS (determinisztikus) ═══════════════════════════════════════════════════════════════════════════

def _ekezet_nelkul(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


#: A jelleg az ELSŐ illeszkedő sor. A sorrend szándékos: a tanács és a levél erősebb jel, mint az általános elemzés.
JELLEGEK = (
    ("tanacs", ("tanacs", "velemenyez", "mit tegyek", "mit vegyek", "mit szedjek", "tunet", "gyogyszer", "orvos",
                "szerzodes", "fellebb", "birosag", "vegzes", "hatarozat", "felmond", "kereset", "beadvany",
                "[melleklet #")),
    ("level", ("level", "email", "e-mail", "valaszolj neki", "irj neki", "kuldd el", "tervezet")),
    ("naptar", ("naptar", "idopont", "hatarido", "talalkozo", "emlekeztet")),
    ("adat", ("arfolyam", "kamat", "inflacio", "gdp", "mennyi", "hany ", "mekkora", "reszveny", "hozam",
              "statisztika", "adatsor")),
    ("dokumentum", ("docx", "pptx", "diasor", "word", "tablazat", "excel", "pdf", "tanulmany", "kezirat")),
    ("kod", ("```", "def ", "function", "python", "hibauzenet", "traceback", "sql")),
    ("elemzes", ("elemez", "elemzes", "ertekel", "gondold vegig", "alaposan", "reszletesen", "strateg", "terv",
                 "osszehasonl", "osszevet", "javasol", "dontes", "miert", "magyarazd", "ervel", "kockazat",
                 "elorejelz", "prognozis")),
    ("kereses", ("keress", "nezz utana", "mi van a", "mi tortent", "hirek", "friss", "ki az a", "mit ir")),
)
ELEMZES_HOSSZ = 400     # ennél hosszabb kérés elemzésnek számít, ha más jelleg nem illik
_SZAM = re.compile(r"\d+")


#: Cél-családok, amelyek a `purpose` BÁRMELY szakaszában döntenek, nem csak az elsőben. A stratégiai mód a Feldwebelen
#: belül is fut (`feldwebel/strategiai/telegram`), és a kézi tábla (`llm_kapu.szint_valaszt`) is bárhol felismeri.
#: 11-29: e nélkül a stratégiai Feldwebel-kör `feldwebel|elemzes` lett — NEM védett, és a rendes Feldwebel-körökkel
#: egy statisztikába keveredett (élesben egy „le” döntés az Opus-kört Sonnetre vihette volna).
KIEMELT_CSALAD = ("strategiai",)


def cel_csalad(cel: str) -> str:
    """A `purpose` első szakasza, számok nélkül: "ugynok/12/futas" → "ugynok", "feldwebel/melyebb" → "feldwebel";
    kivéve a `KIEMELT_CSALAD`-ot: "feldwebel/strategiai/telegram" → "strategiai"."""
    szakaszok = _SZAM.sub("", (cel or "").lower()).strip("/").split("/")
    for kiemelt in KIEMELT_CSALAD:
        if kiemelt in szakaszok:
            return kiemelt
    return szakaszok[0] or "egyeb"


def jelleg(kerdes: str) -> str:
    s = _ekezet_nelkul(kerdes)
    for nev, jelek in JELLEGEK:
        if any(j in s for j in jelek):
            return nev
    return "elemzes" if len(s) > ELEMZES_HOSSZ else "csevej"


def osztalyoz(cel: str, kerdes: str) -> str:
    """`<cél-család>|<jelleg>` — kevés osztály, hogy a minta gyorsan gyűljön (8 jelleg × a cél-családok)."""
    return f"{cel_csalad(cel)}|{jelleg(kerdes)}"


# ══ 3. A KÖR GÉPI MINŐSÍTÉSE ════════════════════════════════════════════════════════════════════════════════════

#: Képesség-hiányt valló válasz (a `hopsz.kimenet_itelet` rokonai): a kör nem teljesítette a kérést.
HIANY_MINTAK = tuple(re.compile(m) for m in (
    r"\bnem tudom,? mi (a|az)\b", r"\bnincs (ilyen |hozza )?eszkozom\b", r"\bnem tudok .{0,40}(keszit|megnyit|eler|olvas)",
    r"\bcsak szoveges\b", r"\bnem ferek hozza\b", r"\bnem all modomban\b", r"\bsajnos nem tudom (megtenni|elvegezni)\b"))


def hianyt_vall(valasz: str) -> bool:
    s = _ekezet_nelkul(valasz)[:1500]
    return any(m.search(s) for m in HIANY_MINTAK)


def kimenet_pont(valasz: str, *, eszkozok=(), eszkoz_hibak=(), csonka: bool = False, tartalek: bool = False,
                 korplafon: bool = False) -> tuple[float, dict]:
    """A kör gépi pontja 0..1 és a jelek, amelyekből kijött. A legrosszabb jel dönt, a kisebbek levonnak."""
    jelek: dict = {}
    if not (valasz or "").strip():
        # a pont 0, de a kör többi jele is a nyomra kerül: a plafonba futó, csonka vagy tartalékra váltó üres kör
        # ugyanúgy látsszon, mint a sikeres (a jelentés és a Faber-összesítés ezekből számol)
        jelek = {"ures": True, **({"korplafon": True} if korplafon else {}), **({"csonka": True} if csonka else {}),
                 **({"tartalek": True} if tartalek else {})}
        javitatlan = sorted({e for e in eszkoz_hibak if list(eszkozok).count(e) <= list(eszkoz_hibak).count(e)})
        if javitatlan:
            jelek["eszkozhiba"] = javitatlan
        return 0.0, jelek
    pont = 1.0
    if hianyt_vall(valasz):
        jelek["hiany"] = True
        pont = min(pont, 0.2)
    if korplafon:
        jelek["korplafon"] = True
        pont = min(pont, 0.3)
    if csonka:
        jelek["csonka"] = True
        pont = min(pont, 0.5)
    # eszközhiba: csak az számít, amelyik eszköz a körben EGYSZER SEM sikerült (a hiba utáni sikeres újrahívás rendben)
    hivasok, hibak = list(eszkozok), list(eszkoz_hibak)
    hibas_n = len(hibak)
    javitatlan = [e for e in set(hibak) if hivasok.count(e) <= hibak.count(e)]
    if javitatlan:
        jelek["eszkozhiba"] = sorted(javitatlan)
        pont = min(pont, max(0.4, 1.0 - 0.2 * len(javitatlan)))
    elif hibas_n:
        jelek["eszkozhiba_javitva"] = hibas_n
        pont -= 0.05
    if tartalek:
        jelek["tartalek"] = True
        pont -= 0.1
    return max(0.0, round(pont, 3)), jelek


# ══ 4. A KOMMANDANT JELE A KÖVETKEZŐ ÜZENETBŐL ══════════════════════════════════════════════════════════════════

NEGATIV = ("nem ezt", "nem jo", "nem ez", "rossz", "tevedsz", "tevedes", "hulyeseg", "megint", "meg mindig",
           "nem valaszoltal", "nem mukodik", "hibas", "ez keves", "nem igaz", "mit csinalsz", "nem kertem",
           "figyelj mar", "ujra kerdezem", "mi a fasz", "wtf")
POZITIV = ("koszi", "koszonom", "szuper", "remek", "tokeletes", "ez az", "jo lett", "kivalo", "pont ez", "zsenialis",
           "👍", "🙏")
JEL_HOSSZ = 240         # hosszabb üzenetben a jel csak az elején számít (különben a TÉMÁRÓL szólhat)
JEL_ELEJE = 80
ISMETLES_KUSZOB = 0.6


def _szavak(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", _ekezet_nelkul(s))}


def visszajelzes_szovegbol(uzenet: str, elozo_kerdes: str = "") -> float | None:
    """−1 / +1 / None. Csak a kimondott vagy egyértelmű jelet veszi; a kétség None (a csend az alapállapot)."""
    s = _ekezet_nelkul(uzenet).strip()
    if not s:
        return None
    ablak = s if len(s) <= JEL_HOSSZ else s[:JEL_ELEJE]
    if any(j in ablak for j in NEGATIV):
        return -1.0
    if elozo_kerdes:
        a, b = _szavak(uzenet), _szavak(elozo_kerdes)
        if len(a) >= 3 and len(b) >= 3 and len(a & b) / len(a | b) >= ISMETLES_KUSZOB:
            return -1.0     # ugyanazt kérdezi újra: az előző válasz nem volt jó
    if len(s) <= JEL_HOSSZ and any(j in ablak for j in POZITIV):
        return 1.0
    return None


# ══ 5. A GYŰJTŐ ═════════════════════════════════════════════════════════════════════════════════════════════════

_AKTIV: contextvars.ContextVar["Gyujto | None"] = contextvars.ContextVar("nyom_gyujto", default=None)


class Gyujto:
    def __init__(self, cel: str, kerdes: str, beszelgetes: str = "", kor_id: str = "", csak_claude: bool = False):
        self.nyom = Nyom(kor_id=kor_id or uuid.uuid4().hex, cel=cel, osztaly=osztalyoz(cel, kerdes),
                         beszelgetes=beszelgetes, kerdes=(kerdes or "")[:KERDES_MAX], csak_claude=csak_claude,
                         kezdet=time.time())
        self.valasz = ""
        self.csonka = self.tartalek = self.korplafon = False

    def hivas(self, *, modell: str, szint: str, usd: float = 0.0, be: int = 0, ki: int = 0,
              tabla_szint: str = "", csonka: bool = False, tartalek: bool = False, mellek: bool = False,
              cel: str = "") -> None:
        n = self.nyom
        n.hivasok += 1
        n.usd += float(usd or 0.0)
        n.be_token += int(be or 0)
        n.ki_token += int(ki or 0)
        if mellek:      # `mellek()`: a vitapartner hívása — az ára a köré, a szintje/modellje/csonkolása nem
            n.jelek["mellekhivas"] = int(n.jelek.get("mellekhivas") or 0) + 1
            return
        # A kör a kapu purpose-a szerint KIEMELT családba lép (pl. a Feldwebel-kör stratégiai módban: a kör célja
        # `feldwebel/telegram`, a kapunak adott purpose `feldwebel/strategiai/telegram`). A nyom osztálya így ugyanaz,
        # amit a kapu a tanulónak ad — különben az Opus-körök a rendes Feldwebel-körök statisztikájába keverednének.
        csalad = cel_csalad(cel) if cel else ""
        if csalad in KIEMELT_CSALAD and not n.osztaly.startswith(csalad + "|"):
            n.jelek["kor_cel_osztaly"] = n.jelek.get("kor_cel_osztaly") or n.osztaly
            n.osztaly = f"{csalad}|{n.osztaly.partition('|')[2] or jelleg(n.kerdes)}"
        if szint in SZINTEK and (not n.szint or SZINTEK.index(szint) >= SZINTEK.index(n.szint)):
            n.szint, n.modell = szint, modell
        if tabla_szint and not n.tabla_szint:
            n.tabla_szint = tabla_szint
        self.csonka = self.csonka or csonka
        self.tartalek = self.tartalek or tartalek

    def eszkoz(self, nev: str, ok: bool = True) -> None:
        self.nyom.eszkozok.append(nev)
        if not ok:
            self.nyom.eszkoz_hibak.append(nev)

    def lezar(self) -> Nyom:
        n = self.nyom
        n.ido_s = round(time.time() - n.kezdet, 3)
        n.usd = round(n.usd, 6)
        n.kimenet, jelek = kimenet_pont(self.valasz, eszkozok=n.eszkozok, eszkoz_hibak=n.eszkoz_hibak,
                                        csonka=self.csonka, tartalek=self.tartalek, korplafon=self.korplafon)
        n.jelek.update(jelek)
        return n


@contextmanager
def kor(cel: str, kerdes: str, *, beszelgetes: str = "", kor_id: str = "", csak_claude: bool = False, tar=None):
    """A kör köré. A blokkban: `gy.valasz = "<a végső válasz>"`; a jelek (`gy.korplafon = True`) ugyanígy.

    A Postgres-tár (`hatter = True`) HÁTTÉRSZÁLON ír (`_IRO`): a kör vége csak sorba tesz (mérve 11-29: a szinkron
    írás egy új PG-kapcsolattal hidegen 21 ms, melegen 9 ms volt a kör szálán — a cél 20 ms alatt, és a kör az
    eseményhurkon fut). A memória-tár szinkron marad. A tár olvasói előbb kivárják a sort (`urit`), így a kör utáni
    azonnali visszajelzés (a kabin 👍/👎, a következő üzenet jele) a friss sort látja."""
    gy = Gyujto(cel, kerdes, beszelgetes=beszelgetes, kor_id=kor_id, csak_claude=csak_claude)
    tok = _AKTIV.set(gy)
    try:
        yield gy
    finally:
        _AKTIV.reset(tok)
        try:
            t = tar or nyomtar()
            if getattr(t, "hatter", False):
                _IRO.tesz(t, gy.lezar())
            else:
                t.rogzit(gy.lezar())
        except Exception as e:      # a nyom hiánya nem állíthatja meg a választ
            logger.warning("nyom: a kör (%s) rögzítése nem sikerült: %s", gy.nyom.kor_id, e)


def aktiv() -> Gyujto | None:
    return _AKTIV.get()


@contextmanager
def szunet():
    """A blokk modellhívásai és eszközei NEM a kör nyomába mennek (pl. a Faber-szándékfelismerő Haiku-hívása, ami nem
    felel a kérésre, és első hívásként a táblaszintet is ő adná)."""
    tok = _AKTIV.set(None)
    try:
        yield
    finally:
        _AKTIV.reset(tok)


_MELLEK: contextvars.ContextVar[bool] = contextvars.ContextVar("nyom_mellek", default=False)


@contextmanager
def mellek():
    """A blokkban a modellhívások MELLÉKHÍVÁSOK: a kör ára és tokenje nő, de a kör szintje, modellje, táblaszintje,
    csonka- és tartalékjele nem változik. A feladat-ügynök vitapartnere (pl. egy Sonnet-ügynök Opus-vitája) így nem
    írja át a futás szintjét — különben a tanuló az Opusnak tulajdonítaná a Sonnet-ügynök munkáját."""
    tok = _MELLEK.set(True)
    try:
        yield
    finally:
        _MELLEK.reset(tok)


def hivas(**kw) -> None:
    """Modellhívás jelentése az aktív körnek; kör nélkül semmit nem tesz (a kapu hívja, mindig biztonságos)."""
    gy = _AKTIV.get()
    if gy is not None:
        try:
            if _MELLEK.get():
                kw["mellek"] = True
            gy.hivas(**kw)
        except Exception as e:
            logger.warning("nyom.hivas: %s", e)


# ── KONTEXTUS-KÖLTSÉG BONTÁSA (12-01, az OpenClaw `system-prompt-report.ts` tanulsága) ────────────────────────────
# A nyomban eddig csak az összes bemeneti token volt: hogy MI drága (a rendszerszöveg, az eszköz-sémák, az előzmény vagy
# egy nagy eszközeredmény), azt csak egy teszt becsülte (tests/test_karcsu.py), élesben semmi. Most a kör minden
# modellhívásának bemenete részenként (karakterben) a nyom `jelek.kontextus` mezőjébe kerül — a kör LEGNAGYOBB hívásáé,
# mert az a kontextus-plafon és a költség csúcsa. A halasztott eszköz (`defer_loading`) sémáját az API nem rendereli:
# az csak darabszámként szerepel.

def _szoveg_hossz(content) -> int:
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(str(p.get("text") or "")) if isinstance(p, dict) else len(str(p)) for p in content)
    return len(str(content))


def kontextus_bontas(payload: dict) -> dict:
    """Egy kérés bemenete részenként, karakterben (`becsult_token` ≈ karakter / 3.5, a magyar szövegre mérve durva)."""
    import json as _json
    rendszer = _szoveg_hossz(payload.get("system"))
    elozmeny = eredmeny = 0
    for m in payload.get("messages") or []:
        n = _szoveg_hossz(m.get("content"))
        szerep = m.get("role")
        if szerep == "system":
            rendszer += n
        elif szerep == "tool":
            eredmeny += n
        else:
            elozmeny += n + sum(len(str((tc.get("function") or {}).get("arguments") or ""))
                                for tc in m.get("tool_calls") or [])
    betoltott = [t for t in payload.get("tools") or []
                 if not (t.get("defer_loading") or (t.get("function") or {}).get("defer_loading"))]
    eszkozok = len(_json.dumps(betoltott, ensure_ascii=False, default=str)) if betoltott else 0
    osszes = rendszer + eszkozok + elozmeny + eredmeny
    return {"rendszer": rendszer, "eszkozok": eszkozok, "eszkoz_db": len(betoltott),
            "halasztott_db": len(payload.get("tools") or []) - len(betoltott), "elozmeny": elozmeny,
            "eszkoz_eredmeny": eredmeny, "osszes": osszes, "becsult_token": int(osszes / 3.5)}


def kontextus(payload: dict) -> None:
    """A kérés bontása az aktív kör nyomába (a kör legnagyobb hívásáé marad). Kör nélkül semmit nem tesz; sosem dob."""
    gy = _AKTIV.get()
    if gy is None or not isinstance(payload, dict):
        return
    try:
        b = kontextus_bontas(payload)
        j = gy.nyom.jelek
        j["kontextus_hivas"] = int(j.get("kontextus_hivas") or 0) + 1
        if b["osszes"] >= int((j.get("kontextus") or {}).get("osszes") or -1):
            j["kontextus"] = b
    except Exception as e:  # noqa: BLE001
        logger.warning("nyom.kontextus: %s", e)


def eszkoz(nev: str, ok: bool = True) -> None:
    gy = _AKTIV.get()
    if gy is not None:
        gy.eszkoz(nev, ok)


def eszkoz_ok(nev: str, hiba: str | None, *, args: dict | None = None, elutasitas: bool = False) -> bool:
    """Egy eszközhívás jó volt-e a nyom szerint. A mérce a HOPSZ ítélete (`hopsz.eszkoz_itelet`): hiba nélkül jó;
    hibával csak akkor jó, ha az ítélet „zaj” (hálózat, HTTP, keret, a Kommandant kimondott szabálya) — az nem a kör
    hibája, és nem a modellszinté. A „hiány” és a „bizonytalan” hiba rossz."""
    if hiba is None:
        return True
    try:
        import hopsz
        return hopsz.eszkoz_itelet(nev, hiba, args=args, elutasitas=elutasitas).tipus == "zaj"
    except Exception as e:      # az ítélet hibája ne állítsa meg az eszközt
        logger.warning("nyom.eszkoz_ok: %s", e)
        return False


def eszkoz_eredmeny(nev: str, eredmeny, *, args: dict | None = None, elutasitas: bool = False,
                    hiba: str | None = None) -> bool | None:
    """Eszközhívás jelentése az aktív körnek, az eredményből (`hopsz.hiba_szoveg`) vagy a kész hibaszövegből.
    Kör nélkül semmit nem tesz (None). SOHA nem dob. A `hopsz.Kor.eszkoz` ezt hívja: a Feldwebel és a feladat-ügynök
    eszközei így külön bekötés nélkül jelentenek."""
    gy = _AKTIV.get()
    if gy is None:
        return None
    try:
        if hiba is None:
            import hopsz
            hiba = hopsz.hiba_szoveg(eredmeny)
        ok = eszkoz_ok(nev, hiba, args=args, elutasitas=elutasitas)
        gy.eszkoz(str(nev or "?"), ok)
        return ok
    except Exception as e:
        logger.warning("nyom.eszkoz_eredmeny: %s", e)
        return None


def eszkoz_ido(nev: str, mp: float, *, gyorsitotarbol: bool = False) -> None:
    """Egy eszközhívás SAJÁT ideje a kör nyomába: `jelek.eszkoz_ido[nev] = [hívás, összes mp, gyorsítótárból]`.

    MIÉRT (12-14, Faber #47): a „lassú eszköz” eddig a KÖR idejét látta (`hasznalat`): a Nachtschicht batch-körében
    (180 s-os lekérdezés, ~7 modellkör) a `lexonomics` 1213 mp-et kapott, a hívás saját idejét senki nem mérte. A jel a
    `jelek` JSON-jában utazik, séma nem változik. Kör nélkül semmit nem tesz; sosem dob."""
    gy = _AKTIV.get()
    if gy is None:
        return
    try:
        e = gy.nyom.jelek.setdefault("eszkoz_ido", {}).setdefault(str(nev or "?"), [0, 0.0, 0])
        e[0] += 1
        e[1] = round(e[1] + max(0.0, float(mp)), 3)
        e[2] += 1 if gyorsitotarbol else 0
    except Exception as ex:  # noqa: BLE001
        logger.warning("nyom.eszkoz_ido: %s", ex)


HIBA_OK_MAX, HIBA_OK_KAR = 5, 240


def eszkoz_hiba_ok(nev: str, hiba: str) -> None:
    """Egy hibás eszközhívás OKA a kör nyomába: `jelek.eszkoz_hiba_ok[nev] = [szöveg, …]` (körönként legfeljebb 5).

    MIÉRT (12-28, Faber #59): a nyom csak a hibázó eszköz NEVÉT őrizte; a „2/4 hívás hibás” kérelemnél az ok így nem
    volt visszaolvasható. Csak az kerül be, amit a nyom is hibának számol (`eszkoz_ok`: a hálózat és a keret nem), a
    titkok kitakarva. A `jelek` JSON-jában utazik, séma nem változik. Kör nélkül semmit nem tesz; sosem dob."""
    gy = _AKTIV.get()
    if gy is None:
        return
    try:
        if eszkoz_ok(nev, hiba):
            return
        import hopsz
        lista = gy.nyom.jelek.setdefault("eszkoz_hiba_ok", {}).setdefault(str(nev or "?"), [])
        if len(lista) < HIBA_OK_MAX:
            lista.append(" ".join(hopsz.kitakar(hiba).split())[:HIBA_OK_KAR])
    except Exception as ex:  # noqa: BLE001
        logger.warning("nyom.eszkoz_hiba_ok: %s", ex)


def batch_varakozas(mp: float) -> None:
    """A kör idejéből `mp` másodperc a batch-sor várakozása: `jelek.batch_varakozas_s` (összeadódik).

    MIÉRT (12-21, Faber #51): a Nachtschicht minden modellköre a Message Batches API-n megy (fél áron, a Kommandant
    11-23-i döntése), a lekérdezések között 180 s alvással („ne pörgessen”). A `nachtschicht|level` kör így átlag 925
    mp-et kapott, és a `hasznalat` lassúnak ítélte — pedig ez a szándékos, fél áras várakozás, nem munka. A jel a
    `jelek` JSON-jában utazik, séma nem változik; a falióra-idő (`ido_s`) változatlan. Kör nélkül semmit nem tesz;
    sosem dob."""
    gy = _AKTIV.get()
    if gy is None:
        return
    try:
        j = gy.nyom.jelek
        j["batch_varakozas_s"] = round(float(j.get("batch_varakozas_s") or 0) + max(0.0, float(mp)), 3)
    except Exception as ex:  # noqa: BLE001
        logger.warning("nyom.batch_varakozas: %s", ex)


def jel(nev: str, ertek=True) -> None:
    """Egyedi jel a nyomra (pl. `felfedezes`): a tanuló és a jelentés olvassa."""
    gy = _AKTIV.get()
    if gy is not None:
        gy.nyom.jelek[nev] = ertek


# ══ 6. A NYOMTÁR (Postgres; teszt alatt és DSN nélkül memória) ═════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS nyom (
    id           bigserial PRIMARY KEY,
    kor_id       text NOT NULL UNIQUE,
    beszelgetes  text NOT NULL DEFAULT '',
    cel          text NOT NULL DEFAULT '',
    osztaly      text NOT NULL DEFAULT '',
    kezdet       timestamptz NOT NULL,
    visszajelzes real,
    adat         jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS nyom_kezdet ON nyom (kezdet);
CREATE INDEX IF NOT EXISTS nyom_beszelgetes ON nyom (beszelgetes, kezdet DESC)"""

VISSZAJELZES_ABLAK_S = 1800     # a következő üzenet ennyi időn belül minősíti az előző kört


class MemNyomtar:
    def __init__(self):
        self._sorok: list[Nyom] = []

    def rogzit(self, n: Nyom) -> None:
        self._sorok = [s for s in self._sorok if s.kor_id != n.kor_id] + [n]

    def listaz(self, *, tol: float | None = None, cel_elotag: str = "", limit: int = 10_000) -> list[Nyom]:
        ki = [s for s in self._sorok if (tol is None or s.kezdet >= tol) and s.cel.startswith(cel_elotag)]
        return sorted(ki, key=lambda s: s.kezdet)[-limit:]

    def listaz_jellel(self, jel: str, *, tol: float | None = None, limit: int = 5_000) -> list[Nyom]:
        """A körök, amelyek nyomán ott a `jel` (pl. a bizalmi kapu ítéletei — bizalom.mit_tettem)."""
        return [s for s in self.listaz(tol=tol, limit=10_000) if jel in s.jelek][-limit:]

    def utolso(self, beszelgetes: str) -> Nyom | None:
        sajat = [s for s in self._sorok if s.beszelgetes == beszelgetes]
        return max(sajat, key=lambda s: s.kezdet) if sajat else None

    def visszajelez(self, kor_id: str, ertek: float) -> bool:
        for s in self._sorok:
            if s.kor_id == kor_id:
                s.visszajelzes = ertek
                return True
        return False

    def visszajelez_utolso(self, beszelgetes: str, ertek: float, *, most: float | None = None) -> bool:
        u = self.utolso(beszelgetes)
        if u is None or (most or time.time()) - u.kezdet > VISSZAJELZES_ABLAK_S:
            return False
        return self.visszajelez(u.kor_id, ertek)


SOR_MAX = 2000          # ennyi írásra váró nyom fölött az új nyom elvész (figyelmeztetéssel): a kör nem várhat
IRAS_VARAS_S = 3.0      # a tár olvasója legfeljebb ennyit vár a háttér-íróra (utána a meglévő sorokat olvassa)


class _Iro:
    """A nyomtár háttér-írója: EGY démonszál, egy sor. A kör szála csak sorba tesz; a szál ír (`tar.rogzit`), a hiba
    ott is csak figyelmeztetés. Az `urit` a FUTÓ írást is kivárja (nem csak az üres sort): a szál a nyomot előbb kiveszi
    a sorból, és csak utána írja — a Hirmagnet futásnaplójának 10-08-i olvasási versenye (b1b9b8ae) itt nem ismétlődik.
    A szál lustán indul, és forkolt folyamatban újraindul (a szülő szála ott halott)."""

    def __init__(self):
        self._zar = threading.Condition()
        self._sor: deque = deque()
        self._fut = 0
        self._szal: threading.Thread | None = None

    def tesz(self, tar, n: Nyom) -> None:
        with self._zar:
            if len(self._sor) >= SOR_MAX:
                logger.warning("nyom: a háttér-író sora tele (%d) — a kör (%s) nyoma elvész", SOR_MAX, n.kor_id)
                return
            self._sor.append((tar, n))
            if self._szal is None or not self._szal.is_alive():
                self._szal = threading.Thread(target=self._hurok, name="nyom-iro", daemon=True)
                self._szal.start()
            self._zar.notify_all()

    def _hurok(self) -> None:
        while True:
            with self._zar:
                while not self._sor:
                    self._zar.wait()
                tar, n = self._sor.popleft()
                self._fut += 1
            try:
                tar.rogzit(n)
            except Exception as e:      # a nyom hiánya nem állíthatja meg a választ — itt sem
                logger.warning("nyom: a kör (%s) rögzítése nem sikerült: %s", n.kor_id, e)
            finally:
                with self._zar:
                    self._fut -= 1
                    self._zar.notify_all()

    def urit(self, timeout: float = 5.0) -> bool:
        """Kivárja, hogy minden sorban álló ÉS futó írás végezzen. True: üres; False: lejárt az idő."""
        if self._szal is not None and threading.current_thread() is self._szal:
            return not self._sor        # a szál önmagát nem várhatja
        vege = time.monotonic() + max(0.0, timeout)
        with self._zar:
            while self._sor or self._fut:
                hatra = vege - time.monotonic()
                if hatra <= 0:
                    return False
                self._zar.wait(hatra)
        return True

    def varakozik(self) -> int:
        with self._zar:
            return len(self._sor) + self._fut


_IRO = _Iro()
atexit.register(lambda: _IRO.urit(IRAS_VARAS_S))


def urit(timeout: float = 5.0) -> bool:
    """A háttér-író ürítése (tesztek, leállás, olvasás előtt). True, ha minden nyom kiírva (vagy elbukott, naplózva)."""
    return _IRO.urit(timeout)


class PgNyomtar:
    #: a kör vége háttérszálon írja (`kor`); az olvasó metódusok előbb kivárják a sort
    hatter = True

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    @staticmethod
    def _friss() -> None:
        if not _IRO.urit(IRAS_VARAS_S):
            logger.warning("nyom: a háttér-író %.0f mp alatt nem végzett (%d nyom vár) — a tár a meglévő sorokból "
                           "olvas", IRAS_VARAS_S, _IRO.varakozik())

    def rogzit(self, n: Nyom) -> None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            k.execute("INSERT INTO nyom (kor_id, beszelgetes, cel, osztaly, kezdet, visszajelzes, adat) "
                      "VALUES (%s, %s, %s, %s, to_timestamp(%s), %s, %s) ON CONFLICT (kor_id) DO UPDATE "
                      "SET adat = EXCLUDED.adat",
                      [n.kor_id, n.beszelgetes, n.cel, n.osztaly, n.kezdet, n.visszajelzes, pgtar.jsonb(n.szotar())])

    @staticmethod
    def _nyom(r: dict) -> Nyom:
        n = Nyom.szotarbol(r["adat"])
        n.visszajelzes = r["visszajelzes"]
        return n

    def listaz(self, *, tol: float | None = None, cel_elotag: str = "", limit: int = 10_000) -> list[Nyom]:
        self._friss()
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            sorok = k.execute(
                "SELECT adat, visszajelzes FROM (SELECT * FROM nyom WHERE kezdet >= to_timestamp(%s) AND cel LIKE %s "
                "ORDER BY kezdet DESC LIMIT %s) s ORDER BY kezdet",
                [tol or 0, cel_elotag.replace("%", r"\%").replace("_", r"\_") + "%", limit]).fetchall()
        return [self._nyom(r) for r in sorok]

    def listaz_jellel(self, jel: str, *, tol: float | None = None, limit: int = 5_000) -> list[Nyom]:
        """A körök, amelyek nyomán ott a `jel` — a szűrés az adatbázisban (jsonb `?`), nem a teljes nyomon."""
        self._friss()
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            sorok = k.execute(
                "SELECT adat, visszajelzes FROM (SELECT * FROM nyom WHERE kezdet >= to_timestamp(%s) AND "
                "adat->'jelek' ? %s ORDER BY kezdet DESC LIMIT %s) s ORDER BY kezdet", [tol or 0, jel, limit]).fetchall()
        return [self._nyom(r) for r in sorok]

    def utolso(self, beszelgetes: str) -> Nyom | None:
        self._friss()
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            r = k.execute("SELECT adat, visszajelzes FROM nyom WHERE beszelgetes = %s ORDER BY kezdet DESC LIMIT 1",
                          [beszelgetes]).fetchone()
        return self._nyom(r) if r else None

    def visszajelez(self, kor_id: str, ertek: float) -> bool:
        self._friss()
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            return k.execute("UPDATE nyom SET visszajelzes = %s WHERE kor_id = %s", [ertek, kor_id]).rowcount > 0

    def visszajelez_utolso(self, beszelgetes: str, ertek: float, *, most: float | None = None) -> bool:
        u = self.utolso(beszelgetes)
        if u is None or (most or time.time()) - u.kezdet > VISSZAJELZES_ABLAK_S:
            return False
        return self.visszajelez(u.kor_id, ertek)


_MEM = MemNyomtar()


def nyomtar():
    return PgNyomtar() if pgtar.van() else _MEM


def stabil_szazalek(kulcs: str) -> int:
    """0..99, a kulcsból determinisztikusan (a felfedezés mintavétele: ugyanaz a kör mindig ugyanoda esik)."""
    return int(hashlib.sha256(kulcs.encode()).hexdigest()[:8], 16) % 100
