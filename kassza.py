"""KASSZA — a számolás magja (2026-11-29): mennyi pénz van hol, milyen ütemben fogy, és mikor kell szólni.

HONNAN: a Kommandant által elfogadott terv a Bridge-memóriában (`terv_kassza_penzreteg_2026_11_26`, web-Claus).
Az ok: a SiliconFlow 11-20-án és 11-25-én is 402-re futott, mert senki nem figyelte az egyenleget.

Ez a modul a terv Fázis 0-jának SZÁMOLÁSA, szolgáltató és adatbázis nélkül: az adaptereket (SiliconFlow, Anthropic,
Railway, Hostman, domainek) és a tárolást az Opus-prompt 10 adja hozzá. A szabályok, amelyeket a kód tart:

1. „NEM TUDOM” ≠ „NULLA”. Az elérhetetlen szolgáltató egyenlege `None` (ismeretlen), soha nem 0. Ismeretlen
   egyenlegből nincs előrejelzés és nincs „elfogyott” riasztás — de a tartós ismeretlenségről szólunk.
2. MINDEN SZÁM MELLETT: mikori (`as_of`), honnan (`forras`), becsült-e (`becsult`).
3. A FOGYÁS ÜTEME az utolsó 7 nap méréseiből jön. A feltöltés (az egyenleg UGRÁSA felfelé) nem negatív fogyás:
   a mérések közti növekedést kihagyjuk. Két mérésnél kevesebből, vagy egy napnál rövidebb időből nincs ütem.
4. RIASZTÁS 7 és 3 napnál, küszöbönként EGYSZER (nem óránként), és AZONNAL, ha egy hívás 402-t adott.
   Feltöltés után a küszöbök újra élesek. Lejáratnál (domain, tanúsítvány) 30 és 7 nap.
5. Ahol nincs egyenleg-API: kézzel beírt egyenleg + mért napi költés → becsült egyenleg (`becsult=True`).
"""
from __future__ import annotations

from dataclasses import dataclass, field

NAP = 86400.0
UTEM_ABLAK_NAP = 7
KUSZOBOK_NAP = (7, 3)                 # egyenlegnél: ennyi nap múlva fogy el
LEJARAT_KUSZOBOK_NAP = (30, 7)        # lejáratnál (domain): ennyi nap van hátra
ISMERETLEN_RIASZT_ORA = 24            # ennyi ideje nem tudjuk lekérdezni → egyszer szólunk
MIN_UTEM_IDO = NAP                    # ennél rövidebb mérési időből nem számolunk ütemet
#: a tárolt időpont a Postgresben mikroszekundumra kerekedik: a „most” készült mérés visszaolvasva egy hajszállal a „most”
#: után lehet (mérve 11-30 az eldobható PG-n: a becslés kiesett az ablakból, és „fogyási ütem még nincs” lett)
IDO_TURES = 1.0


@dataclass
class Meres:
    ido: float                  # unix mp
    osszeg: float | None        # None = a lekérdezés nem sikerült (ismeretlen)
    forras: str = ""            # "api" | "kezi" | "becsles"
    hiba: str = ""


@dataclass
class Allapot:
    szolgaltato: str
    penznem: str = "USD"
    egyenleg: float | None = None
    as_of: float | None = None
    forras: str = ""
    becsult: bool = False
    napi_fogyas: float | None = None        # pénz/nap; None = nincs elég mérés
    napok_hatra: float | None = None
    ismeretlen_ota_ora: float | None = None
    megjegyzes: str = ""

    def sor(self) -> str:
        if self.egyenleg is None:
            mi = "ismeretlen" + (f" ({self.ismeretlen_ota_ora:.0f} órája)" if self.ismeretlen_ota_ora else "")
            return f"{self.szolgaltato}: {mi}" + (f" — {self.megjegyzes}" if self.megjegyzes else "")
        jel = "~" if self.becsult else ""
        hatra = (f", kb. {self.napok_hatra:.0f} napra elég" if self.napok_hatra is not None
                 else ", fogyási ütem még nincs")
        # 11-30 (10): csak a SZÁM ezres-elválasztója lesz szóköz — a mondat vesszője marad (eddig „USD  kb.” lett)
        szam = f"{self.egyenleg:,.2f}".replace(",", " ")
        return f"{self.szolgaltato}: {jel}{szam} {self.penznem}{hatra}"


def fogyas_utem(meresek: list[Meres], *, most: float, ablak_nap: int = UTEM_ABLAK_NAP) -> float | None:
    """Pénz/nap az ablak ismert méréseiből. A felfelé ugrást (feltöltés) kihagyja; kevés adatból None."""
    ismert = sorted((m for m in meresek if m.osszeg is not None and most - ablak_nap * NAP <= m.ido <= most + IDO_TURES),
                    key=lambda m: m.ido)
    if len(ismert) < 2:
        return None
    fogyott = ido = 0.0
    for elozo, kov in zip(ismert, ismert[1:]):
        if kov.osszeg <= elozo.osszeg:              # csak a csökkenő szakaszok számítanak
            fogyott += elozo.osszeg - kov.osszeg
            ido += kov.ido - elozo.ido
    if ido < MIN_UTEM_IDO:
        return None
    return fogyott / (ido / NAP)


def becsult_egyenleg(kezi: Meres, napi_koltesek: list[tuple[float, float]], *, most: float) -> float:
    """Kézzel beírt egyenleg mínusz az azóta mért költés. `napi_koltesek`: (időpont, összeg) a kézi mérés UTÁNról."""
    return kezi.osszeg - sum(o for t, o in napi_koltesek if kezi.ido < t <= most)


def allapot(szolgaltato: str, meresek: list[Meres], *, most: float, penznem: str = "USD") -> Allapot:
    """A szolgáltató mai állapota a mérésekből. Az utolsó mérés dönt; ha az ismeretlen, az egyenleg ismeretlen."""
    a = Allapot(szolgaltato=szolgaltato, penznem=penznem)
    if not meresek:
        a.megjegyzes = "még nincs mérés"
        return a
    sorban = sorted(meresek, key=lambda m: m.ido)
    utolso = sorban[-1]
    if utolso.osszeg is None:
        utolso_ismert = next((m for m in reversed(sorban) if m.osszeg is not None), None)
        kezdet = next((m.ido for m in sorban if m.ido > (utolso_ismert.ido if utolso_ismert else -1) and m.osszeg is None),
                      utolso.ido)
        a.ismeretlen_ota_ora = round((most - kezdet) / 3600, 1)
        a.megjegyzes = utolso.hiba or "a lekérdezés nem sikerült"
        return a
    a.egyenleg, a.as_of, a.forras = utolso.osszeg, utolso.ido, utolso.forras
    a.becsult = utolso.forras in ("kezi", "becsles")
    a.napi_fogyas = fogyas_utem(sorban, most=most)
    if a.napi_fogyas:
        a.napok_hatra = round(max(0.0, a.egyenleg) / a.napi_fogyas, 1)
    elif a.napi_fogyas == 0:
        a.megjegyzes = "az ablakban nem fogyott"
    return a


@dataclass
class Riasztas:
    szolgaltato: str
    fajta: str          # "402" | "kuszob" | "ismeretlen" | "lejarat"
    szoveg: str
    kuszob: int | None = None


@dataclass
class RiasztasNaplo:
    """Mit jeleztünk már. Szolgáltatónként a legkisebb már jelzett küszöb; feltöltésnél törlődik."""
    kuszob: dict[str, int] = field(default_factory=dict)
    ismeretlen: set[str] = field(default_factory=set)
    negyszazketto: dict[str, float] = field(default_factory=dict)      # utolsó 402-jelzés ideje
    utolso_egyenleg: dict[str, float] = field(default_factory=dict)

    def szotar(self) -> dict:
        return {"kuszob": self.kuszob, "ismeretlen": sorted(self.ismeretlen), "negyszazketto": self.negyszazketto,
                "utolso_egyenleg": self.utolso_egyenleg}

    @classmethod
    def szotarbol(cls, d: dict | None) -> "RiasztasNaplo":
        d = d or {}
        return cls(kuszob={k: int(v) for k, v in (d.get("kuszob") or {}).items()}, ismeretlen=set(d.get("ismeretlen") or []),
                   negyszazketto=dict(d.get("negyszazketto") or {}), utolso_egyenleg=dict(d.get("utolso_egyenleg") or {}))


def riasztasok(allapotok: list[Allapot], naplo: RiasztasNaplo, *, most: float, hibak_402: set[str] = frozenset()
               ) -> list[Riasztas]:
    """A mostani kör új riasztásai; a `naplo` helyben frissül (a hívó menti). Ugyanaz a küszöb kétszer nem szól."""
    ki: list[Riasztas] = []
    for a in allapotok:
        nev = a.szolgaltato
        # feltöltés: az egyenleg érdemben nőtt → a küszöbök és a 402 újra élesek
        elozo = naplo.utolso_egyenleg.get(nev)
        if a.egyenleg is not None:
            if elozo is not None and a.egyenleg > elozo * 1.2 + 0.01:
                naplo.kuszob.pop(nev, None)
                naplo.negyszazketto.pop(nev, None)
            naplo.utolso_egyenleg[nev] = a.egyenleg
            naplo.ismeretlen.discard(nev)

        if nev in hibak_402 and most - naplo.negyszazketto.get(nev, 0) > NAP:
            naplo.negyszazketto[nev] = most
            mennyi = f" Az utolsó ismert egyenleg {a.egyenleg:.2f} {a.penznem}." if a.egyenleg is not None else ""
            ki.append(Riasztas(nev, "402", f"⛔ {nev}: a szolgáltató fizetési hibát adott (402), a hívások állnak.{mennyi}"))
            continue

        if a.egyenleg is None:
            if (a.ismeretlen_ota_ora or 0) >= ISMERETLEN_RIASZT_ORA and nev not in naplo.ismeretlen:
                naplo.ismeretlen.add(nev)
                ki.append(Riasztas(nev, "ismeretlen",
                                   f"{nev}: {a.ismeretlen_ota_ora:.0f} órája nem tudom lekérdezni az egyenleget "
                                   f"({a.megjegyzes}). Ez nem azt jelenti, hogy nulla."))
            continue

        if a.napok_hatra is None:
            continue
        elert = [k for k in KUSZOBOK_NAP if a.napok_hatra <= k]
        if elert:
            legszigorubb = min(elert)
            if legszigorubb < naplo.kuszob.get(nev, 10 ** 6):
                naplo.kuszob[nev] = legszigorubb
                jel = "~" if a.becsult else ""
                ki.append(Riasztas(nev, "kuszob", kuszob=legszigorubb, szoveg=(
                    f"{'⚠' if legszigorubb > min(KUSZOBOK_NAP) else '⛔'} {nev}: kb. {a.napok_hatra:.0f} napra elég "
                    f"({jel}{a.egyenleg:.2f} {a.penznem}, napi {a.napi_fogyas:.2f}).")))
    return ki


def lejarat_riasztas(nev: str, lejar: float, naplo: RiasztasNaplo, *, most: float) -> Riasztas | None:
    """Domain vagy tanúsítvány: 30 és 7 napnál egyszer-egyszer. A megújítás (a lejárat kitolódik) újraélesít."""
    kulcs = f"lejarat:{nev}"
    hatra = (lejar - most) / NAP
    if hatra > max(LEJARAT_KUSZOBOK_NAP):
        naplo.kuszob.pop(kulcs, None)
        return None
    elert = min(k for k in LEJARAT_KUSZOBOK_NAP if hatra <= k)
    if elert >= naplo.kuszob.get(kulcs, 10 ** 6):
        return None
    naplo.kuszob[kulcs] = elert
    mikor = "LEJÁRT" if hatra < 0 else f"{hatra:.0f} nap múlva lejár"
    return Riasztas(nev, "lejarat", f"{'⛔' if elert == min(LEJARAT_KUSZOBOK_NAP) else '⚠'} {nev}: {mikor}.", kuszob=elert)


def tabla(allapotok: list[Allapot]) -> str:
    """A `kassza_status` eszköz szövege: a legsürgősebb elöl, az ismeretlen kimondva."""
    def sorrend(a: Allapot):
        return (0, a.napok_hatra) if a.napok_hatra is not None else (1, 0) if a.egyenleg is None else (2, 0)
    return "\n".join(a.sor() for a in sorted(allapotok, key=sorrend)) or "Nincs figyelt szolgáltató."
