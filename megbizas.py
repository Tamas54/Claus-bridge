"""MEGBÍZÁS (2026-11-29) — a telefonos ügyintéző ügynök felhatalmazása, és a párhuzamos hívások (BILOKÁCIÓ) rendje.

HONNAN: a Kommandant ötlete (11-26): „Telefonos ügyintéző ügynök!” — az ügynök telefonál helyette: időpontfoglalás,
ügyfélszolgálat, szerelő, hivatal. A Bilokáció (web-Claus javaslata) ugyanez megsokszorozva: az ember egyszerre egy
helyet tud felhívni, az ügynök harmincat. A Bridge-memóriában: `otlet_telefonos_ugyintezo_…_2026_11_26`,
`otlet_szuperkepessegek_bilokacio_tomegero_tanu_2026_11_26`.

Ez a modul NEM beszél és NEM tárcsáz: azt adja, ami a hívás KÖRÉ kell, és amit kódnak kell tartania, nem promptnak.

1. A MEGBÍZÁS (`Megbizas`) — mire van felhatalmazva az ügynök EZEN az ügyön: mit kér, meddig mehet el árban, mely
   időpontok jók, milyen adatot adhat ki a Kommandantról, és köthet-e le bármit a vonalban. A megbízást a Kommandant
   adja (a bizalmi kapun át); a hívás közben a modell nem tágíthatja.
2. A MEGFELELÉS (`megfelel`) — egy kapott ajánlat belefér-e a megbízásba. Determinisztikus: ár, pénznem, időablak,
   lejárat. A modell kinyeri az ajánlatot az átiratból; hogy JÓ-E, azt a kód mondja meg.
3. A BILOKÁCIÓ RENDJE (`Bilokacio`) — ez a kényes rész. Harminc párhuzamos hívásnál a veszély a KETTŐS LEKÖTÉS:
   két helyen egyszerre mondanak igent, és a Kommandantnak két időpontja, két szerelője, két előlege lesz.
   Ezért két szakasz van, és a kód tartja:
     GYŰJTÉS  — párhuzamosan. A hívás csak AJÁNLATOT kér, és legfeljebb TARTÁST („tartanák nekem fél óráig?”).
                Véglegeset ebben a szakaszban egyetlen hívás sem mondhat — akkor sem, ha a megbízás engedné.
     LEKÖTÉS  — EGYMÁS UTÁN, a rangsor szerint, egyetlen zár alatt. Az első sikeres lekötés után a kör megáll;
                a többi tartást az ügynök udvariasan VISSZAMONDJA (aki tartott nekünk helyet, annak szólunk).
   Ha a megbízás nem enged lekötést (`lekothet=False`), a kör a rangsorral ér véget, és a Kommandant választ.
4. TISZTESSÉG — az ügynök a hívás elején megmondja, hogy gépi asszisztens, és kinek a megbízásából telefonál
   (`nyito_mondat`). Egy számot megbízásonként egyszer hív (a visszamondást kivéve), és csak hívható időben.
5. A TANÚ — minden ajánlat a szó szerinti idézetével és idejével jön (`Ajanlat.idezet`): ebből lesz bizonyítható
   emlékezet (hash-lánc, az Opus-prompt 11 köti be).
6. A JELENTÉS (`jelentes`, 11-30) — a megbízó azonosítói (`Megbizas.azonositok`) a megbízásból kerülnek a jelentésbe,
   szó szerint; a modell szövegében a torzult alakjukat a kód kijavítja. A hívásban kapott új azonosító hallás szerinti.

A hívást végző függvényt a hívó adja (`hiv`): ez teszi a magot tesztelhetővé telefon nélkül.
"""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BUDAPEST = ZoneInfo("Europe/Budapest")
FAJTAK = ("idopont", "ajanlat", "ugyintezes")
#: Amit az ügynök a Kommandantról kimondhat, ha a megbízás engedi. Ami nincs a megbízásban, azt nem mondja ki.
ADATFAJTAK = ("nev", "telefonszam", "email", "cim", "szuletesi_datum", "ugyfelszam", "rendszam", "taj")
#: Hívható idő (Budapest): hétköznap 8–18, szombaton 9–13; vasárnap és ünnepnap nem. A megbízás szűkítheti, nem tágíthatja.
HIVHATO = {0: (8, 18), 1: (8, 18), 2: (8, 18), 3: (8, 18), 4: (8, 18), 5: (9, 13)}
MAX_PARHUZAMOS = 6
MAX_HIVAS = 30


class MegbizasHiba(ValueError):
    pass


@dataclass
class Idoablak:
    kezd: datetime
    veg: datetime

    def benne(self, mikor: datetime) -> bool:
        return self.kezd <= mikor < self.veg


@dataclass
class Megbizas:
    cel: str                                    # a Kommandant szavaival: „fogorvosi időpont a héten, délután”
    fajta: str = "idopont"
    megbizo: str = ""                           # akinek a nevében az ügynök telefonál (a nyitómondatba)
    max_ar: float | None = None                 # e fölött az ajánlat nem felel meg; None = nincs árhatár megadva
    penznem: str = "HUF"
    idoablakok: list[Idoablak] = field(default_factory=list)   # időpontnál: mikor jó; üres = bármikor
    kiadhato: tuple[str, ...] = ("nev",)        # mely adatfajták mondhatók ki
    lekothet: bool = False                      # köthet-e le a vonalban (időpontot foglalhat, munkát megrendelhet)
    eloleg: bool = False                        # előleget SOHA nem ígér telefonon: ez mindig a Kommandant és a tárca
    ervenyes_ig: float = 0.0                    # unix mp; utána hívás nem indul
    max_hivas: int = MAX_HIVAS
    engedely: str = ""                          # honnan a felhatalmazás (a bizalmi kapu forrása); üresen nincs hívás
    #: A megbízó saját azonosítói (címke → érték, pl. {"Számlaszám": "RA-2026-1187"}). A jelentésbe INNEN kerülnek,
    #: szó szerint, nem az átiratból: 11-29-én a betűzött „er, á” a jelentésben „ER”-ként jelent meg.
    azonositok: dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def ellenoriz(self, most: float | None = None) -> None:
        if not self.cel.strip() or self.fajta not in FAJTAK:
            raise MegbizasHiba("a megbízáshoz cél és ismert fajta kell")
        if not self.megbizo.strip():
            raise MegbizasHiba("meg kell adni, kinek a megbízásából telefonál az ügynök")
        if not self.engedely.strip():
            raise MegbizasHiba("megbízás csak a Kommandant kimondott felhatalmazásával él")
        if set(self.kiadhato) - set(ADATFAJTAK):
            raise MegbizasHiba(f"ismeretlen adatfajta: {sorted(set(self.kiadhato) - set(ADATFAJTAK))}")
        if self.eloleg:
            raise MegbizasHiba("előleget telefonon az ügynök nem ígér: az a Kommandant és a tárca dolga")
        if self.ervenyes_ig and (most or time.time()) > self.ervenyes_ig:
            raise MegbizasHiba("a megbízás lejárt")
        if not 1 <= self.max_hivas <= MAX_HIVAS:
            raise MegbizasHiba(f"a hívások száma 1 és {MAX_HIVAS} között lehet")

    def kimondhato(self, adatfajta: str) -> bool:
        return adatfajta in self.kiadhato


@dataclass
class Ajanlat:
    hivott: str                         # a felhívott hely neve
    szam: str
    ar: float | None = None
    penznem: str = "HUF"
    idopont: datetime | None = None     # időzónával
    feltetel: str = ""                  # amit kikötöttek (kiszállási díj, előleg, hozni kell valamit)
    tartas_ig: float | None = None      # ha tartják nekünk: meddig (unix mp)
    idezet: str = ""                    # szó szerint az átiratból: ez a Tanú alapja
    rogzitve: float = field(default_factory=time.time)
    hivas_id: str = ""


def hivhato(most: datetime) -> bool:
    """Hívható-e most (budapesti idő szerint). Ünnepnapot a hívó szűr (munkaszüneti naptár nincs ebben a modulban)."""
    helyi = most.astimezone(BUDAPEST)
    sav = HIVHATO.get(helyi.weekday())
    return bool(sav) and sav[0] <= helyi.hour < sav[1]


def megfelel(m: Megbizas, a: Ajanlat, *, most: float | None = None) -> tuple[bool, list[str]]:
    """Belefér-e az ajánlat a megbízásba. Az okok a Kommandantnak szólnak (miért esett ki)."""
    okok: list[str] = []
    most = most or time.time()
    if a.ar is not None:
        if a.penznem != m.penznem:
            okok.append(f"más pénznem ({a.penznem}, a megbízás {m.penznem})")
        elif m.max_ar is not None and a.ar > m.max_ar:
            okok.append(f"drágább a határnál ({a.ar:g} > {m.max_ar:g} {m.penznem})")
    elif m.max_ar is not None and m.fajta == "ajanlat":
        okok.append("nem mondtak árat")
    if m.fajta == "idopont":
        if a.idopont is None:
            okok.append("nem mondtak időpontot")
        elif a.idopont.tzinfo is None:
            okok.append("az időpont időzóna nélkül jött (a kinyerés hibája)")
        else:
            if a.idopont.timestamp() <= most:
                okok.append("az időpont már elmúlt")
            if m.idoablakok and not any(ab.benne(a.idopont) for ab in m.idoablakok):
                okok.append("az időpont kívül esik a megadott időablakokon")
    if a.tartas_ig is not None and a.tartas_ig <= most:
        okok.append("a tartás lejárt")
    if "eloleg" in a.feltetel.lower() or "előleg" in a.feltetel.lower():
        okok.append("előleget kérnek: erről a Kommandant dönt")
    return (not okok), okok


def rangsor(m: Megbizas, ajanlatok: list[Ajanlat]) -> list[Ajanlat]:
    """A megfelelő ajánlatok sorrendje: időpontnál a legkorábbi, ajánlatnál a legolcsóbb; holtversenyben a korábban kapott."""
    if m.fajta == "idopont":
        kulcs = lambda a: (a.idopont.timestamp() if a.idopont else float("inf"), a.ar if a.ar is not None else 0.0, a.rogzitve)
    else:
        kulcs = lambda a: (a.ar if a.ar is not None else float("inf"), a.rogzitve)
    return sorted(ajanlatok, key=kulcs)


def nyito_mondat(m: Megbizas) -> str:
    """Az első mondat minden hívásban: ki hív, kinek a megbízásából, és hogy gép. Ezt a kód adja, nem a modell."""
    return (f"Jó napot kívánok! {m.megbizo} megbízásából telefonálok, a gépi asszisztense vagyok. "
            f"A beszélgetést a megbízóm számára rögzítem.")


def hivas_utasitas(m: Megbizas, szakasz: str) -> str:
    """A hívó modell kerete erre a hívásra. A `szakasz` dönti el, mondhat-e véglegeset."""
    kiadhato = ", ".join(m.kiadhato) or "semmi"
    sorok = [f"Cél: {m.cel}", f"Kimondható adat a megbízóról: {kiadhato}. Mást ne mondj ki; ha kérik, mondd, hogy a megbízód visszahívja őket."]
    if m.max_ar is not None:
        sorok.append(f"Az árhatárt ({m.max_ar:g} {m.penznem}) NE mondd ki; az árat kérdezd.")
    if szakasz == "gyujtes":
        sorok.append("Most csak AJÁNLATOT kérsz. Véglegeset ne mondj. Ha van szabad hely, kérd meg, hogy tartsák fél óráig, "
                     "és mondd meg, hogy visszahívod őket, akár igen, akár nem.")
    elif szakasz == "lekotes":
        sorok.append("Most LEKÖTÖD a korábban megbeszéltet. Mondd vissza az időpontot és az árat szó szerint, és kérj megerősítést.")
    elif szakasz == "visszamondas":
        sorok.append("Köszönd meg a tartást, és mondd meg, hogy a megbízód máshol talált megoldást. Rövid és udvarias legyél.")
    sorok.append("Előleget, bankkártya-adatot, jelszót soha ne adj és ne ígérj. Ha ilyet kérnek, mondd, hogy a megbízód jelentkezik.")
    return "\n".join(sorok)


# ══ JELENTÉS: az azonosítók a megbízásból ═══════════════════════════════════════════════════════════════════════

#: A hívásban kapott új azonosító (panaszszám, ügyszám) csak hallás szerint ismert: ezt a jelentés kimondja.
HALLAS_SZERINT = ("A hívásban kapott azonosító (például panaszszám) hallás szerint, idézetben szerepel: "
                  "az írásos visszaigazolásból ellenőrizd.")


def jelentes_fejlec(m: Megbizas) -> str:
    """A jelentés eleje a KÓDBÓL: a megbízó és az azonosítói szó szerint a megbízásból, nem az átiratból."""
    sorok = [f"**Megbízó:** {m.megbizo}"]
    sorok += [f"**{cimke}:** {ertek} (a megbízásból)" for cimke, ertek in m.azonositok.items()]
    sorok.append(HALLAS_SZERINT)
    return "\n".join(sorok)


_BETU = "A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű"
_NAGY = "A-ZÁÉÍÓÖŐÚÜŰ"
#: Betűzött előtag: kötőjellel vagy vesszővel tagolt betűk („er, á,”, „ER-”), vagy szóközzel tagolt NAGYbetűk („R A ”).
#: A szóközös kisbetű nem előtag: a „ez a 2026 1187”-ben az „a” névelő, nem betű.
_ELOTAG = rf"(?:(?:[{_BETU}]{{1,3}}\s*[,\-–]\s*){{1,3}}|(?:[{_NAGY}]{{1,3}}\s+){{1,3}})?"


def azonositok_javitva(szoveg: str, m: Megbizas) -> str:
    """A megbízás azonosítóinak torzult alakját (más betűk, más tagolás, ugyanazok a számjegycsoportok) a megbízás
    szerinti alakra cseréli: „ER-2026-1187”, „er, á, 2026 1187” → „RA-2026-1187”. Számjegy nélküli azonosítóhoz nem nyúl."""
    for ertek in m.azonositok.values():
        csoportok = re.findall(r"\d+", ertek)
        if not csoportok:
            continue
        elotag = _ELOTAG if re.match(rf"[{_BETU}]", ertek) else ""
        minta = rf"(?<![\w-]){elotag}" + r"[\s,\-–/]*".join(csoportok) + r"(?!\d)"
        szoveg = re.sub(minta, ertek, szoveg)
    return szoveg


def jelentes(m: Megbizas, torzs: str) -> str:
    """A hívás jelentése: a kód fejléce (azonosítók a megbízásból) + a modell törzse, az azonosítók javítva."""
    return f"{jelentes_fejlec(m)}\n\n{azonositok_javitva(torzs.strip(), m)}\n"


# ══ BILOKÁCIÓ ═══════════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Celpont:
    nev: str
    szam: str


@dataclass
class Eredmeny:
    megbizas: str
    hivva: int = 0
    ajanlatok: list[Ajanlat] = field(default_factory=list)      # minden kapott ajánlat
    megfelelo: list[Ajanlat] = field(default_factory=list)      # a megbízásba beleférők, rangsorban
    kiesett: list[tuple[Ajanlat, list[str]]] = field(default_factory=list)
    lekotve: Ajanlat | None = None
    visszamondva: list[str] = field(default_factory=list)
    visszamondando: list[str] = field(default_factory=list)     # akit nem értünk el visszamondani: a Kommandant tudjon róla
    nem_hivott: list[tuple[str, str]] = field(default_factory=list)     # (név, ok)
    allapot: str = "gyujtes"            # gyujtes | valasztasra_var | lekotve | nincs_megfelelo | megszakitva

    def osszegzes(self) -> str:
        if self.allapot == "lekotve" and self.lekotve:
            a = self.lekotve
            mikor = f", {a.idopont.astimezone(BUDAPEST):%m. %d. %H:%M}" if a.idopont else ""
            ar = f", {a.ar:g} {a.penznem}" if a.ar is not None else ""
            vissza = f" {len(self.visszamondva)} másik helyen visszamondtam a tartást." if self.visszamondva else ""
            gond = f" Nem értem el visszamondani: {', '.join(self.visszamondando)}." if self.visszamondando else ""
            return f"Lekötve: {a.hivott}{mikor}{ar}. {self.hivva} helyet hívtam.{vissza}{gond}"
        if self.allapot == "valasztasra_var":
            return (f"{self.hivva} helyet hívtam, {len(self.megfelelo)} ajánlat fér bele a megbízásba. "
                    f"A legjobb: {self.megfelelo[0].hivott}. Te választasz.")
        if self.allapot == "nincs_megfelelo":
            return f"{self.hivva} helyet hívtam, egyik ajánlat sem fér bele a megbízásba ({len(self.ajanlatok)} ajánlat jött)."
        return f"{self.hivva} hívás, állapot: {self.allapot}."


class Bilokacio:
    """`hiv(celpont, megbizas, szakasz, ajanlat) -> Ajanlat | bool | None` — a hívó adja, aszinkron:
       szakasz="gyujtes"      → Ajanlat vagy None (nem vették fel, nincs hely);
       szakasz="lekotes"      → True, ha a hely megerősítette a lekötést (az `ajanlat` a lekötendő);
       szakasz="visszamondas" → True, ha elértük őket.
    """

    def __init__(self, hiv, *, ora=time.time, most_dt=lambda: datetime.now(BUDAPEST), parhuzamos: int = MAX_PARHUZAMOS):
        self.hiv, self.ora, self.most_dt = hiv, ora, most_dt
        self.parhuzamos = max(1, min(parhuzamos, MAX_PARHUZAMOS))
        self._lekoto_zar = asyncio.Lock()

    async def fut(self, m: Megbizas, celpontok: list[Celpont]) -> Eredmeny:
        m.ellenoriz(self.ora())
        e = Eredmeny(megbizas=m.id)
        if not hivhato(self.most_dt()):
            e.allapot = "megszakitva"
            e.nem_hivott = [(c.nev, "most nem hívható idő van") for c in celpontok]
            return e
        latott: set[str] = set()
        sor: list[Celpont] = []
        for c in celpontok:
            szam = "".join(ch for ch in c.szam if ch.isdigit() or ch == "+")
            if not szam:
                e.nem_hivott.append((c.nev, "nincs telefonszám"))
            elif szam in latott:
                e.nem_hivott.append((c.nev, "ezt a számot már hívom"))
            elif len(sor) >= m.max_hivas:
                e.nem_hivott.append((c.nev, "a megbízás hívásszáma betelt"))
            else:
                latott.add(szam)
                sor.append(Celpont(c.nev, szam))

        # ── 1. GYŰJTÉS: párhuzamosan, de véglegeset senki nem mond ──
        kapu = asyncio.Semaphore(self.parhuzamos)

        async def egy(c: Celpont):
            async with kapu:
                try:
                    return c, await self.hiv(c, m, "gyujtes", None)
                except Exception as hiba:      # egy rossz hívás nem viszi el a többit
                    return c, hiba

        for c, ki in await asyncio.gather(*(egy(c) for c in sor)):
            e.hivva += 1
            if isinstance(ki, Ajanlat):
                e.ajanlatok.append(ki)
            elif isinstance(ki, Exception):
                e.nem_hivott.append((c.nev, f"a hívás megszakadt: {type(ki).__name__}"))
        for a in e.ajanlatok:
            jo, okok = megfelel(m, a, most=self.ora())
            if not jo:
                e.kiesett.append((a, okok))
        e.megfelelo = rangsor(m, [a for a in e.ajanlatok if megfelel(m, a, most=self.ora())[0]])
        tartok = [a for a in e.ajanlatok if a.tartas_ig]

        if not e.megfelelo:
            e.allapot = "nincs_megfelelo"
            await self._visszamond(m, tartok, e)
            return e
        if not m.lekothet:
            e.allapot = "valasztasra_var"       # a tartások élnek: a Kommandant választ, utána `lekot`
            return e

        # ── 2. LEKÖTÉS: egymás után, egy zár alatt, az első sikernél megáll ──
        await self.lekot(m, e)
        return e

    async def lekot(self, m: Megbizas, e: Eredmeny, valasztott: Ajanlat | None = None) -> Eredmeny:
        """A rangsor szerint (vagy a Kommandant választottjával kezdve) leköt EGYET, a többi tartást visszamondja.
        Újrahívható a `valasztasra_var` állapotból; a már lekötött kört nem köti le újra."""
        async with self._lekoto_zar:
            if e.lekotve is not None:
                return e
            sorrend = ([valasztott] if valasztott else []) + [a for a in e.megfelelo if a is not valasztott]
            for a in sorrend:
                jo, _ = megfelel(m, a, most=self.ora())     # a tartás közben lejárhatott
                if not jo:
                    continue
                try:
                    siker = await self.hiv(Celpont(a.hivott, a.szam), m, "lekotes", a)
                except Exception:
                    # A megszakadt lekötő hívás BIZONYTALAN: lehet, hogy a túloldal már felírta. Ilyenkor NEM megyünk
                    # a következő helyre (abból lenne a kettős lekötés), és a többi tartást sem mondjuk vissza
                    # (ha ez mégsem sikerült, kellenek). Megállunk, és a Kommandant dönt.
                    e.allapot = "megszakitva"
                    e.visszamondando.append(f"{a.hivott} (a lekötő hívás megszakadt: ellenőrizd, lekötöttek-e)")
                    return e
                if siker is True:
                    e.lekotve, e.allapot = a, "lekotve"
                    break
            else:
                e.allapot = "nincs_megfelelo"
            await self._visszamond(m, [a for a in e.ajanlatok if a.tartas_ig and a is not e.lekotve], e)
            return e

    async def _visszamond(self, m: Megbizas, tartok: list[Ajanlat], e: Eredmeny) -> None:
        for a in tartok:
            try:
                ok = await self.hiv(Celpont(a.hivott, a.szam), m, "visszamondas", a)
            except Exception:
                ok = False
            (e.visszamondva if ok is True else e.visszamondando).append(a.hivott)


def idoablak_ma_delutan(most: datetime | None = None, napok: int = 5) -> list[Idoablak]:
    """Segéd a gyakori kéréshez („a héten, délután”): a következő `napok` hétköznap 13–18 óra között."""
    most = (most or datetime.now(BUDAPEST)).astimezone(BUDAPEST)
    ki, nap = [], most.replace(hour=0, minute=0, second=0, microsecond=0)
    while len(ki) < napok:
        if nap.weekday() < 5 and nap.replace(hour=18) > most:
            ki.append(Idoablak(max(most, nap.replace(hour=13)), nap.replace(hour=18)))
        nap += timedelta(days=1)
    return ki
