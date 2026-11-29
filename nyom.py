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

BEKÖTÉS (az Opus-prompt 01 írja le): `llm_kapu._konyvel` → `nyom.hivas(...)`; a Feldwebel és a feladat-ügynök
eszközvégrehajtója → `nyom.eszkoz(...)`; a kör belépési pontja (`server._asszisztens_kor`) → `with nyom.kor(...)`.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import time
import unicodedata
import uuid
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


def cel_csalad(cel: str) -> str:
    """A `purpose` első szakasza, számok nélkül: "ugynok/12/futas" → "ugynok", "feldwebel/melyebb" → "feldwebel"."""
    elso = _SZAM.sub("", (cel or "").lower()).strip("/").split("/")[0]
    return elso or "egyeb"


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
        return 0.0, {"ures": True}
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
              tabla_szint: str = "", csonka: bool = False, tartalek: bool = False) -> None:
        n = self.nyom
        n.hivasok += 1
        n.usd += float(usd or 0.0)
        n.be_token += int(be or 0)
        n.ki_token += int(ki or 0)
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
    """A kör köré. A blokkban: `gy.valasz = "<a végső válasz>"`; a jelek (`gy.korplafon = True`) ugyanígy."""
    gy = Gyujto(cel, kerdes, beszelgetes=beszelgetes, kor_id=kor_id, csak_claude=csak_claude)
    tok = _AKTIV.set(gy)
    try:
        yield gy
    finally:
        _AKTIV.reset(tok)
        try:
            (tar or nyomtar()).rogzit(gy.lezar())
        except Exception as e:      # a nyom hiánya nem állíthatja meg a választ
            logger.warning("nyom: a kör (%s) rögzítése nem sikerült: %s", gy.nyom.kor_id, e)


def aktiv() -> Gyujto | None:
    return _AKTIV.get()


def hivas(**kw) -> None:
    """Modellhívás jelentése az aktív körnek; kör nélkül semmit nem tesz (a kapu hívja, mindig biztonságos)."""
    gy = _AKTIV.get()
    if gy is not None:
        try:
            gy.hivas(**kw)
        except Exception as e:
            logger.warning("nyom.hivas: %s", e)


def eszkoz(nev: str, ok: bool = True) -> None:
    gy = _AKTIV.get()
    if gy is not None:
        gy.eszkoz(nev, ok)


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


class PgNyomtar:
    def __init__(self, dsn: str = ""):
        self.dsn = dsn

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
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            sorok = k.execute(
                "SELECT adat, visszajelzes FROM (SELECT * FROM nyom WHERE kezdet >= to_timestamp(%s) AND cel LIKE %s "
                "ORDER BY kezdet DESC LIMIT %s) s ORDER BY kezdet",
                [tol or 0, cel_elotag.replace("%", r"\%").replace("_", r"\_") + "%", limit]).fetchall()
        return [self._nyom(r) for r in sorok]

    def utolso(self, beszelgetes: str) -> Nyom | None:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "nyom", SEMA)
            r = k.execute("SELECT adat, visszajelzes FROM nyom WHERE beszelgetes = %s ORDER BY kezdet DESC LIMIT 1",
                          [beszelgetes]).fetchone()
        return self._nyom(r) if r else None

    def visszajelez(self, kor_id: str, ertek: float) -> bool:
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
