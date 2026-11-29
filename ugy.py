"""ÜGY (2026-11-29) — az ÜGYVIVŐ magja: nem feladatot adsz át, hanem ügyet, és az hetekig viszi.

A Kommandant (11-29): „az ügyvivő a legjobb” — és: „a kiérdemelt önállóságot nem merem még.” Ezért ez a modul NEM
tanul önállóságot. Az ügyvivő pontosan annyit tehet meg magától, amennyit a megbízó AZ ADOTT ÜGYRE előre megengedett
(`Ugy.engedett_fajtak`); minden más lépésnél és minden döntési pontnál megáll és kérdez.

MI AZ ÜGY
  Egy cél egy másik féllel szemben („a hibás dugattyú cseréje vagy a vételár”), amely nem egy lépésben dől el: levél,
  várakozás a válaszra, sürgetés, telefon, magasabb szint, külső fórum. Az ügyvivő dolga, hogy az ügy NE ALUDJON EL:
  tudja, mi történt, mire várunk, meddig, és mi a következő lépés, ha a határidő letelik.

A LÉTRA (`Lepcso`)
  Az ügy lépcsői sorban: mit teszünk, milyen csatornán, mennyit várunk utána a válaszra, és döntési pont-e. A létra
  ADAT, nem kód. Az `alap_letra()` általános (megkeresés → emlékeztető → telefonos sürgetés → vezetői szint → külső
  fórum); a JOGI tartalmat — melyik fórum, mennyi a válaszhatáridő, mikor évül el az igény — az ügy megnyitásakor a
  Lexonomics adja, forrással (`Lepcso.jogalap`, `Lepcso.forras`, `Ugy.vegso_hatarido`). Ebben a fájlban szándékosan
  nincs jogszabály és nincs beégetett törvényi határidő.

A SZABÁLYOK (kódban)
  1. EGY LÉPÉS EGYSZER. A megtörtént lépés nem ismétlődik; a BIZONYTALAN kimenetelű lépés (megszakadt hívás, vissza
     nem igazolt küldés) után az ügyvivő megáll, és a megbízót kérdezi — nem próbálja újra.
  2. DÖNTÉSI PONT = KÉRDÉS. Külső fórum, fizetés, engedmény, és minden lépésfajta, amit a megbízó erre az ügyre nem
     engedett meg előre: a megbízó dönt. A kifelé ható lépés ezen felül a bizalmi kapun is átmegy (Opus-prompt 02).
  3. NEM ZAKLAT. Két megkeresés között legalább `min_szunet_nap` telik el, és a válaszra kiszabott időt kivárja.
  4. A VÁLASZT ÉRTÉKELNI KELL, mielőtt bármi történik: teljesült-e a cél, elutasítás-e, vagy olyan ajánlat, amiről
     csak a megbízó dönthet. Amíg az értékelés nincs meg, az ügy nem lép.
  5. A VÉGSŐ HATÁRIDŐ ELŐRE SZÓL (30 és 7 nappal előtte, egyszer-egyszer), akárhol tart a létra.
  6. MINDEN NYOMOT HAGY: lépés, válasz, értékelés, döntés — időponttal, a bizonyíték hivatkozásával (a Tanúhoz).

A modul nem ír levelet, nem telefonál és nem hív modellt: megmondja, MI A TEENDŐ MOST (`kovetkezo`), és rögzíti, mi
történt. A végrehajtást az Opus-prompt 14 köti rá (levél, `megbizas`/hívás, böngésző, tárca).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field

NAP = 86400.0
FAJTAK = ("level", "hivas", "urlap", "beadvany", "fizetes", "egyeb")
#: Amit a megbízó egy ügyre előre megengedhet. Ami nincs itt (beadvány külső fórumhoz, fizetés), az MINDIG kérdés.
ENGEDHETO = ("level", "hivas", "urlap")
NYITOTT = ("nyitott", "dontesre_var")
ZART = ("teljesult", "lezarva")
VEGSO_KUSZOBOK_NAP = (30, 7)


class UgyHiba(ValueError):
    pass


@dataclass
class Lepcso:
    kulcs: str
    nev: str
    fajta: str
    varakozas_nap: float            # a lépés után ennyit várunk a válaszra, mielőtt a következő lépcső jön
    dontesi_pont: bool = False      # e lépés ELŐTT a megbízó dönt, akkor is, ha a fajtája engedett
    leiras: str = ""
    jogalap: str = ""               # a Lexonomics tölti ki (pl. a válaszadási kötelezettség alapja)
    forras: str = ""                # a jogalap forrásának pontos azonosítója


def alap_letra() -> list[Lepcso]:
    """Általános létra bármilyen igényérvényesítéshez. A várakozási idők kiinduló értékek: ahol jogszabály vagy a
    másik fél saját szabályzata határidőt ad, az ügy megnyitásakor azt kell beírni, forrással."""
    return [
        Lepcso("megkereses", "Írásbeli megkeresés az igénnyel és a bizonyítékokkal", "level", 15,
               leiras="Mit kérünk, mire alapozva, milyen határidővel; csatolva a bizonyíték."),
        Lepcso("emlekezteto", "Írásbeli emlékeztető", "level", 8,
               leiras="Hivatkozás az első megkeresésre és annak dátumára; új határidő."),
        Lepcso("surgetes", "Telefonos sürgetés", "hivas", 5,
               leiras="Ügyazonosító, felelős ügyintéző neve, vállalt határidő — a hívás átirata a Tanúba."),
        Lepcso("vezetoi_szint", "Megkeresés vezetői szinten", "level", 10,
               leiras="Az eddigi lépések időrendje, a hiányzó válasz tényével; a vezetőnek vagy a panaszkezelés vezetőjének."),
        Lepcso("kulso_forum", "Külső fórum (hatóság, békéltetés, fizetési meghagyás, bíróság)", "beadvany", 30,
               dontesi_pont=True,
               leiras="Melyik fórum, milyen határidővel és költséggel: a Lexonomicsból, forrással. A megbízó dönt."),
    ]


@dataclass
class Esemeny:
    ido: float
    tipus: str              # lepes | valasz | ertekeles | dontes | figyelmeztetes | megjegyzes
    szoveg: str = ""
    lepcso: str = ""
    kimenet: str = ""       # lépésnél: megtortent | bizonytalan | elmaradt; értékelésnél: teljesult | elutasitva | ajanlat | semmitmondo
    bizonyitek: list[str] = field(default_factory=list)     # a Tanú sorai, levél- és fájlazonosítók


@dataclass
class Teendo:
    mit: str                # lep | var | ertekel | kerdez | figyelmeztet | kesz
    indok: str
    lepcso: Lepcso | None = None
    esedekes: float | None = None       # mikor érdemes újra ránézni (unix mp)


@dataclass
class Ugy:
    cim: str
    megbizo: str
    fel: str                                    # a másik fél
    cel: str                                    # mit akar a megbízó, az ő szavaival
    elfogadhato: list[str] = field(default_factory=list)    # amit az ügyvivő a megbízó nevében elfogadhat
    engedett_fajtak: tuple[str, ...] = ()       # mely lépésfajtákat teheti meg kérdés nélkül EBBEN az ügyben
    letra: list[Lepcso] = field(default_factory=alap_letra)
    esemenyek: list[Esemeny] = field(default_factory=list)
    allapot: str = "nyitott"
    hol: int = -1                               # az utolsó MEGTÖRTÉNT lépcső sorszáma; -1 = még semmi
    min_szunet_nap: float = 3.0
    vegso_hatarido: float | None = None         # pl. az igény elévülése — csak forrással (`vegso_forras`)
    vegso_forras: str = ""
    azonosito_a_felnel: str = ""                # panaszszám, ügyszám a másik félnél
    engedely: str = ""                          # honnan a megbízás (a bizalmi kapu forrása)
    nyitva: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def ellenoriz(self) -> None:
        if not (self.cim.strip() and self.megbizo.strip() and self.fel.strip() and self.cel.strip()):
            raise UgyHiba("az ügyhöz cím, megbízó, másik fél és cél kell")
        if not self.engedely.strip():
            raise UgyHiba("ügyet csak a megbízó kimondott megbízásával nyitunk")
        if set(self.engedett_fajtak) - set(ENGEDHETO):
            raise UgyHiba(f"ez a lépésfajta előre nem engedhető meg, mindig kérdés: "
                          f"{sorted(set(self.engedett_fajtak) - set(ENGEDHETO))}")
        if not self.letra or len({l.kulcs for l in self.letra}) != len(self.letra):
            raise UgyHiba("a létra nem lehet üres, és a lépcsők kulcsa egyedi")
        if any(l.fajta not in FAJTAK for l in self.letra):
            raise UgyHiba("ismeretlen lépésfajta a létrában")
        if self.vegso_hatarido and not self.vegso_forras.strip():
            raise UgyHiba("végső határidőt csak forrással rögzítünk (melyik szabályból jön)")

    def _utolso(self, *tipusok: str) -> Esemeny | None:
        return next((e for e in reversed(self.esemenyek) if e.tipus in tipusok), None)

    def szotar(self) -> dict:
        return asdict(self)

    @classmethod
    def szotarbol(cls, d: dict) -> "Ugy":
        d = dict(d)
        d["letra"] = [Lepcso(**l) for l in d.get("letra") or []]
        d["esemenyek"] = [Esemeny(**e) for e in d.get("esemenyek") or []]
        d["engedett_fajtak"] = tuple(d.get("engedett_fajtak") or ())
        return cls(**d)


# ══ MI A TEENDŐ MOST ════════════════════════════════════════════════════════════════════════════════════════════

def kovetkezo(u: Ugy, most: float | None = None) -> Teendo:
    """Az ügy állásából determinisztikusan: mit kell most tenni. Nem változtat az ügyön."""
    most = most or time.time()
    if u.allapot in ZART:
        return Teendo("kesz", f"az ügy lezárult ({u.allapot})")

    # 5. a végső határidő mindennél előbbre való
    if u.vegso_hatarido:
        hatra = (u.vegso_hatarido - most) / NAP
        jelzett = {e.kimenet for e in u.esemenyek if e.tipus == "figyelmeztetes"}
        for k in sorted(VEGSO_KUSZOBOK_NAP):
            if hatra <= k and str(k) not in jelzett:
                return Teendo("figyelmeztet", f"a végső határidőig {max(0, hatra):.0f} nap van ({u.vegso_forras}); "
                                              f"a létra a {u.hol + 1}. lépcsőnél tart", esedekes=most)

    # 1. bizonytalan lépés után megállunk
    utolso_lepes = u._utolso("lepes")
    if utolso_lepes and utolso_lepes.kimenet == "bizonytalan":
        dontes = u._utolso("dontes")
        if not dontes or dontes.ido < utolso_lepes.ido:
            return Teendo("kerdez", f"a(z) „{utolso_lepes.lepcso}” lépés kimenetele bizonytalan ({utolso_lepes.szoveg}): "
                                    f"ellenőrizni kell, megtörtént-e — magától nem ismétlem")

    # 4. értékeletlen válasz
    valasz = u._utolso("valasz")
    ertekeles = u._utolso("ertekeles")
    if valasz and (not ertekeles or ertekeles.ido < valasz.ido):
        return Teendo("ertekel", "válasz érkezett a másik féltől: értékelni kell, mielőtt bármi történik")

    if u.allapot == "dontesre_var":
        return Teendo("kerdez", (u._utolso("ertekeles", "megjegyzes") or Esemeny(0, "", "a megbízó döntésére vár")).szoveg
                      or "a megbízó döntésére vár")

    # várakozás a legutóbbi megtörtént lépés válaszára — kivéve, ha azóta elutasító válasz jött
    megtortent = next((e for e in reversed(u.esemenyek) if e.tipus == "lepes" and e.kimenet == "megtortent"), None)
    dontes = u._utolso("dontes")
    elutasitva_azota = bool(ertekeles and megtortent and ertekeles.ido > megtortent.ido and (
        ertekeles.kimenet in ("elutasitva", "semmitmondo")
        # az ajánlatot a megbízó elvetette („folytat”): ez is elutasítás, nem várjuk ki a válaszidőt
        or (ertekeles.kimenet == "ajanlat" and dontes and dontes.kimenet == "folytat" and dontes.ido >= ertekeles.ido)))
    if megtortent and u.hol >= 0 and not elutasitva_azota:
        lejar = megtortent.ido + u.letra[u.hol].varakozas_nap * NAP
        if most < lejar:
            return Teendo("var", f"várunk a válaszra a(z) „{u.letra[u.hol].nev}” után", u.letra[u.hol], esedekes=lejar)

    # a következő lépcső
    if u.hol + 1 >= len(u.letra):
        return Teendo("kerdez", "a létra elfogyott: a cél nem teljesült, a megbízó dönt a folytatásról vagy a lezárásról")
    kov = u.letra[u.hol + 1]
    # 3. nem zaklat
    utolso_kifele = next((e for e in reversed(u.esemenyek) if e.tipus == "lepes" and e.kimenet != "elmaradt"), None)
    if utolso_kifele and most < utolso_kifele.ido + u.min_szunet_nap * NAP:
        return Teendo("var", f"két megkeresés között legalább {u.min_szunet_nap:g} nap telik el", kov,
                      esedekes=utolso_kifele.ido + u.min_szunet_nap * NAP)
    # 2. döntési pont
    engedve = _engedve(u, kov)
    if not engedve:
        miert = ("ez döntési pont" if kov.dontesi_pont else
                 f"a(z) „{kov.fajta}” lépést erre az ügyre nem engedted meg előre")
        return Teendo("kerdez", f"a következő lépés: {kov.nev} — {miert}", kov)
    return Teendo("lep", f"a következő lépés: {kov.nev}", kov)


def _engedve(u: Ugy, l: Lepcso) -> bool:
    """Megteheti-e az ügyvivő kérdés nélkül. A megbízó külön igenje (`dontes_rogzit(... 'engedelyez')`) EGY lépcsőre szól."""
    if any(e.tipus == "dontes" and e.kimenet == "engedelyez" and e.lepcso == l.kulcs for e in u.esemenyek):
        return True
    return (not l.dontesi_pont) and l.fajta in u.engedett_fajtak and l.fajta in ENGEDHETO


# ══ AMI TÖRTÉNT ═════════════════════════════════════════════════════════════════════════════════════════════════

def lepes_rogzit(u: Ugy, lepcso_kulcs: str, kimenet: str, szoveg: str = "", bizonyitek=(), most: float | None = None) -> None:
    """Egy lépés eredménye. Csak a SORON KÖVETKEZŐ lépcső rögzíthető, és csak akkor, ha a `kovetkezo` engedi."""
    most = most or time.time()
    if kimenet not in ("megtortent", "bizonytalan", "elmaradt"):
        raise UgyHiba("a lépés kimenete: megtortent | bizonytalan | elmaradt")
    t = kovetkezo(u, most)
    if t.lepcso is None or t.lepcso.kulcs != lepcso_kulcs or t.mit not in ("lep", "kerdez"):
        raise UgyHiba(f"most nem ez a lépés következik (a teendő: {t.mit} — {t.indok})")
    if t.mit == "kerdez" and not _engedve(u, t.lepcso):
        raise UgyHiba("ehhez a lépéshez előbb a megbízó döntése kell")
    u.esemenyek.append(Esemeny(most, "lepes", szoveg, lepcso_kulcs, kimenet, list(bizonyitek)))
    if kimenet == "megtortent":
        u.hol += 1
        u.allapot = "nyitott"


def valasz_rogzit(u: Ugy, szoveg: str, bizonyitek=(), most: float | None = None, azonosito: str = "") -> None:
    u.esemenyek.append(Esemeny(most or time.time(), "valasz", szoveg, bizonyitek=list(bizonyitek)))
    if azonosito and not u.azonosito_a_felnel:
        u.azonosito_a_felnel = azonosito


def ertekeles_rogzit(u: Ugy, kimenet: str, szoveg: str = "", most: float | None = None) -> None:
    """A válasz értékelése. `teljesult`: a cél megvan → az ügy kész. `ajanlat`: valamit kínálnak, ami NEM a cél és
    nincs az elfogadhatók között → a megbízó dönt. `elutasitva` / `semmitmondo`: megyünk tovább a létrán (várakozás nélkül)."""
    if kimenet not in ("teljesult", "elutasitva", "ajanlat", "semmitmondo"):
        raise UgyHiba("az értékelés: teljesult | elutasitva | ajanlat | semmitmondo")
    u.esemenyek.append(Esemeny(most or time.time(), "ertekeles", szoveg, kimenet=kimenet))
    if kimenet == "teljesult":
        u.allapot = "teljesult"
    elif kimenet == "ajanlat":
        u.allapot = "dontesre_var"


def dontes_rogzit(u: Ugy, dontes: str, szoveg: str = "", lepcso_kulcs: str = "", most: float | None = None) -> None:
    """A megbízó döntése: `folytat` (megy tovább a létra), `engedelyez` (a megnevezett lépcső megtehető), `elfogad`
    (az ajánlat jó: az ügy teljesült), `lezar` (nem kéri tovább)."""
    if dontes not in ("folytat", "engedelyez", "elfogad", "lezar"):
        raise UgyHiba("a döntés: folytat | engedelyez | elfogad | lezar")
    if dontes == "engedelyez" and lepcso_kulcs not in {l.kulcs for l in u.letra}:
        raise UgyHiba("az engedély egy létező lépcsőre szól")
    u.esemenyek.append(Esemeny(most or time.time(), "dontes", szoveg, lepcso_kulcs, dontes))
    u.allapot = {"elfogad": "teljesult", "lezar": "lezarva"}.get(dontes, "nyitott")


def figyelmeztetes_rogzit(u: Ugy, most: float | None = None) -> None:
    """A végső határidő jelzése elment: a legszigorúbb elért küszöböt jegyezzük fel, hogy ne szóljon újra."""
    most = most or time.time()
    hatra = (u.vegso_hatarido - most) / NAP
    k = min(k for k in VEGSO_KUSZOBOK_NAP if hatra <= k)
    for kisebb in (x for x in VEGSO_KUSZOBOK_NAP if x >= k):
        u.esemenyek.append(Esemeny(most, "figyelmeztetes", f"{hatra:.0f} nap a végső határidőig", kimenet=str(kisebb)))


def allapot_mondat(u: Ugy, most: float | None = None) -> str:
    """Egy mondat a megbízónak: hol tart az ügy, és mi jön."""
    most = most or time.time()
    t = kovetkezo(u, most)
    hol = f"{u.hol + 1}/{len(u.letra)}. lépcső" if u.hol >= 0 else "még nem indult"
    mikor = f" ({(t.esedekes - most) / NAP:.0f} nap múlva nézek rá újra)" if t.esedekes and t.esedekes > most else ""
    mit = {"lep": "most lépek", "var": "várok", "ertekel": "válasz jött, értékelem", "kerdez": "rád várok",
           "figyelmeztet": "határidő közeleg", "kesz": "kész"}[t.mit]
    return f"{u.cim} — {u.fel}: {hol}; {mit}: {t.indok}{mikor}."


# ══ TÁR ═════════════════════════════════════════════════════════════════════════════════════════════════════════

class Ugytar:
    """Az ügyek a kulcs–érték tárban (`pgtar.kv`), ügyenként egy dokumentum."""

    ELOTAG = "ugy:"
    LISTA = "ugyek"

    def __init__(self, kv):
        self.kv = kv

    def ment(self, u: Ugy) -> None:
        u.ellenoriz()
        self.kv.ir(self.ELOTAG + u.id, u.szotar())
        lista = self.kv.olvas(self.LISTA) or []
        if u.id not in lista:
            self.kv.ir(self.LISTA, lista + [u.id])

    def olvas(self, uid: str) -> Ugy | None:
        d = self.kv.olvas(self.ELOTAG + uid)
        return Ugy.szotarbol(d) if d else None

    def nyitottak(self) -> list[Ugy]:
        ugyek = (self.olvas(i) for i in self.kv.olvas(self.LISTA) or [])
        return [u for u in ugyek if u is not None and u.allapot in NYITOTT]

    def esedekesek(self, most: float | None = None) -> list[tuple[Ugy, Teendo]]:
        """A napi kör: minden nyitott ügy, amelyben most tenni kell valamit (nem csak várni)."""
        most = most or time.time()
        ki = [(u, kovetkezo(u, most)) for u in self.nyitottak()]
        return [(u, t) for u, t in ki if t.mit != "var"]
