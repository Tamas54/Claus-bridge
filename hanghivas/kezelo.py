"""A hívások kezelője (CallManager): engedély-kapuk, állapotgép, időkorlátok, a beszélgetés indítása, takarítás, mérés.

A KAPUK (kód, nem prompt):
  * kimenő hívás csak `Cel`-lel, amelyben ott a Kommandant felhatalmazása (`engedely`), és csak ENGEDÉLYEZETT partnernek
    (`HANGHIVAS_ENGEDELYEZETT`: nevek vagy számok; a név a feloldás előtt, a cím utána is egyezhet);
  * bejövő hívást a kezelő magától csak akkor vesz fel, ha `bejovo_fogad` be van kapcsolva ÉS a hívó engedélyezett;
    különben a hívás csak nyilvántartásba kerül (a telefon a szokott módon cseng, a Kommandant veszi fel);
  * egyszerre legfeljebb `max_egyideju` hívás (alapból 1);
  * időkorlátok: tárcsázás, kicsengés, kapcsolódás, a cső megnyitása, és a beszélgetés hossza (az ügynöké + tartalék).
Az ACTIVE állapotot csak a szolgáltató eseménye adja; a kezelő ekkor nyitja meg a hangot és indítja az ügynököt. A vég
minden útján (az ügynök letette, a túloldal letette, hiba, időtúllépés, leállítás) ugyanaz a takarítás fut: az ügynök
leáll, a cső bezárul, a szolgáltatónál a hívás le van téve.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from hanghivas.allapot import (VEGSO, Allapot, AllapotHiba, HanghivasHiba, HivasAdat, NincsEngedely, SzolgaltatoHiba,
                               maszk)
from hanghivas.szolgaltato import Szolgaltato, SzolgaltatoEsemeny
from hanghivas.ugynok import Cel, Ugynok, UgynokBeallitas

ADAT = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "claus-hang" / "hivasok"


def _normal(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())


def _szam(s: str) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return d[-9:] if len(d) >= 9 else d       # a hazai szám vége (36 / 06 előtag nélkül)


@dataclass
class KezeloBeallitas:
    engedelyezett: tuple[str, ...] = ()
    max_egyideju: int = 1
    tarcsazas_s: float = 20.0                   # DIALING → RINGING
    csengetes_s: float = 75.0                   # RINGING → CONNECTING / ACTIVE (a Signalé 60 s)
    kapcsolodas_s: float = 30.0                 # CONNECTING → ACTIVE
    hang_nyitas_s: float = 5.0                  # ACTIVE után a cső megnyitása
    tartalek_s: float = 30.0                    # az ügynök időkorlátja fölött ennyi után a kezelő tesz le
    bejovo_fogad: bool = False
    bejovo_cel: Cel | None = None
    ugynok: UgynokBeallitas = field(default_factory=UgynokBeallitas)
    adat: Path = ADAT

    @classmethod
    def kornyezetbol(cls, env: dict | None = None) -> "KezeloBeallitas":
        env = os.environ if env is None else env
        lista = tuple(x.strip() for x in re.split(r"[;,\n]", env.get("HANGHIVAS_ENGEDELYEZETT", "")) if x.strip())
        ub = UgynokBeallitas(max_hivas_s=float(env.get("HANGHIVAS_MAX_PERC", "8")) * 60,
                             max_usd=float(env.get("HANGHIVAS_MAX_USD", "1.0")),
                             modell=env.get("HANGHIVAS_MODELL") or UgynokBeallitas.modell,
                             hang=env.get("HANGHIVAS_HANG") or UgynokBeallitas.hang,
                             csend_noszogat_s=float(env.get("HANGHIVAS_CSEND_S", "8")))
        bejovo_cel = None
        if env.get("HANGHIVAS_BEJOVO_FOGAD") == "1" and env.get("HANGHIVAS_BEJOVO_CEL") and env.get("HANGHIVAS_MEGBIZO"):
            bejovo_cel = Cel(feladat=env["HANGHIVAS_BEJOVO_CEL"], megbizo=env["HANGHIVAS_MEGBIZO"],
                             engedely="a Kommandant beállítása (HANGHIVAS_BEJOVO_FOGAD=1)",
                             nyelv=env.get("HANGHIVAS_NYELV", "hu"), bejovo=True,
                             atirat_megorzes=env.get("HANGHIVAS_ATIRAT") == "megoriz")
        return cls(engedelyezett=lista, max_egyideju=int(env.get("HANGHIVAS_MAX_EGYIDEJU", "1")),
                   bejovo_fogad=bejovo_cel is not None, bejovo_cel=bejovo_cel, ugynok=ub)

    def engedett(self, *nevek_cimek: str) -> bool:
        for x in nevek_cimek:
            if not x:
                continue
            for e in self.engedelyezett:
                if _normal(e) == _normal(x) or (_szam(e) and len(_szam(e)) >= 6 and _szam(e) == _szam(x)):
                    return True
        return False


async def alap_hang(hang, ora, b):
    """A cső megnyitása (`hanghivas.hang`): → (forrás, kimenet, mérő, lezáró)."""
    from hanghivas import hang as hm
    return await hm.hivas_hang(hang, ora, b)


class Kezelo:
    def __init__(self, szolgaltatok: dict[str, Szolgaltato], beallitas: KezeloBeallitas | None = None, *,
                 ugynok_gyar=None, hang_gyar=None, naplo=print):
        self.sz = dict(szolgaltatok)
        self.b = beallitas or KezeloBeallitas()
        self.ugynok_gyar = ugynok_gyar or (lambda cel: Ugynok(cel, self.b.ugynok, naplo=self._ugynok_naplo))
        self.hang_gyar = hang_gyar or alap_hang
        self.naplo_f = naplo
        self.hivasok: dict[str, HivasAdat] = {}
        self._szid: dict[tuple[str, str], str] = {}         # (szolgáltató, szolgáltatói id) → a mi id-nk
        self._cel: dict[str, Cel] = {}
        self._feladatok: dict[str, list[asyncio.Task]] = {}
        self._ugynok: dict[str, Ugynok] = {}
        self._beszel_indult: set[str] = set()
        self._hang: dict[str, object] = {}
        self._vege: dict[str, asyncio.Event] = {}
        self.eredmenyek: dict[str, dict] = {}
        self.figyelok: list[asyncio.Queue] = []
        self._pumpak: list[asyncio.Task] = []
        self._zar = asyncio.Lock()

    # ── napló és figyelők ──
    def naplo(self, sor: str) -> None:
        if callable(self.naplo_f):
            self.naplo_f(f"[hanghivas] {sor}")

    def _ugynok_naplo(self, sor: str) -> None:
        self.naplo(f"  {sor}")

    def _ertesit(self, h: HivasAdat, mi: str = "allapot") -> None:
        jel = {"mi": mi, "hivas": h.jelentes()}
        for q in list(self.figyelok):
            try:
                q.put_nowait(jel)
            except asyncio.QueueFull:
                pass

    # ── életciklus ──
    async def indit(self) -> dict[str, str]:
        """A szolgáltatók indítása; ami nem indul, az kimarad (a jelentésben az okkal), a többi működik."""
        allapot = {}
        for nev, sz in self.sz.items():
            try:
                await sz.indit()
                self._pumpak.append(asyncio.ensure_future(self._pumpa(nev, sz)))
                allapot[nev] = "fut"
            except HanghivasHiba as e:
                allapot[nev] = f"nem indult: {e}"
                self.naplo(f"{nev}: {allapot[nev]}")
        return allapot

    async def zar(self) -> None:
        for hid, h in list(self.hivasok.items()):
            if not h.vegso:
                await self.end(hid, "a szolgáltatás leáll")
        for t in self._pumpak:
            t.cancel()
        for sz in self.sz.values():
            try:
                await sz.zar()
            except Exception:  # noqa: BLE001 — leállításkor a hiba nem állíthat meg semmit
                pass

    async def _pumpa(self, nev: str, sz: Szolgaltato) -> None:
        try:
            async for e in sz.esemenyek():
                try:
                    await self._esemeny(nev, e)
                except Exception as x:  # noqa: BLE001 — egy rossz esemény ne állítsa le a figyelést
                    self.naplo(f"{nev}: esemény-hiba: {type(x).__name__}: {x}")
        except asyncio.CancelledError:
            return
        self.naplo(f"{nev}: az eseményfolyam véget ért")
        for hid, h in list(self.hivasok.items()):        # a szolgáltató eltűnt: a futó hívásai véget értek
            if h.szolgaltato == nev and not h.vegso:
                await self._lezar(hid, Allapot.FAILED, "a szolgáltató kapcsolata megszakadt")

    # ── események ──
    async def _esemeny(self, nev: str, e: SzolgaltatoEsemeny) -> None:
        hid = self._szid.get((nev, e.szolgaltato_id))
        if hid is None:
            if e.irany == "be" and e.allapot == Allapot.RINGING:
                await self._bejovo(nev, e)
            return
        h = self.hivasok[hid]
        if e.hang is not None:
            self._hang[hid] = e.hang
        if e.allapot in VEGSO:
            await self._lezar(hid, e.allapot, e.ok or ("véget ért" if e.allapot == Allapot.ENDED else "hiba"))
            return
        try:
            if h.atmegy(e.allapot, e.ok):
                self.naplo(f"{hid}: {e.allapot}" + (f" ({e.ok})" if e.ok else ""))
                self._ertesit(h)
        except AllapotHiba as x:
            self.naplo(f"{hid}: figyelmen kívül: {x}")
            return
        if h.allapot == Allapot.ACTIVE and hid in self._cel and hid not in self._beszel_indult:
            self._beszel_indult.add(hid)
            self._feladat(hid, self._beszelgetes(hid))

    async def _bejovo(self, nev: str, e: SzolgaltatoEsemeny) -> None:
        h = HivasAdat(szolgaltato=nev, irany="be", cim=e.cim or "", szolgaltato_id=e.szolgaltato_id)
        h.atmegy(Allapot.RINGING, "bejövő hívás")
        self._regisztral(h)
        self.naplo(f"{h.id}: bejövő hívás ({nev}, {maszk(h.cim)})")
        self._ertesit(h, "bejovo")
        if self.b.bejovo_fogad and self.b.bejovo_cel is not None and self.b.engedett(h.cim):
            try:
                await self.answer(h.id, self.b.bejovo_cel)
            except HanghivasHiba as x:
                self.naplo(f"{h.id}: az automatikus fogadás nem sikerült: {x}")

    def _regisztral(self, h: HivasAdat) -> None:
        self.hivasok[h.id] = h
        self._vege[h.id] = asyncio.Event()
        if h.szolgaltato_id:
            self._szid[(h.szolgaltato, h.szolgaltato_id)] = h.id
        self._feladat(h.id, self._orkutya(h.id))

    def _feladat(self, hid: str, coro) -> asyncio.Task:
        t = asyncio.ensure_future(coro)
        self._feladatok.setdefault(hid, []).append(t)
        return t

    # ── kapuk ──
    def _aktivak(self) -> int:
        return sum(1 for h in self.hivasok.values() if not h.vegso and h.allapot != Allapot.RINGING or
                   (h.irany == "ki" and not h.vegso))

    def _szolgaltato(self, nev: str) -> Szolgaltato:
        if nev not in self.sz:
            raise NincsEngedely(f"ismeretlen szolgáltató: {nev} (van: {', '.join(self.sz)})")
        return self.sz[nev]

    # ── műveletek ──
    async def start(self, szolgaltato: str, kontakt: str, cel: Cel) -> HivasAdat:
        """Kimenő hívás. Kapuk: felhatalmazás a célban, engedélyezett partner, egyidejűség, képesség, diagnózis."""
        sz = self._szolgaltato(szolgaltato)
        cel.megbizas()                                    # felhatalmazás nélkül itt megáll (NincsEngedely)
        if cel.bejovo:
            raise NincsEngedely("kimenő hívás bejövő céllal nem indulhat")
        if not (await sz.kepessegek()).kimeno:
            raise (sz._nincs("kimenő hívás"))
        if not self.b.engedett(kontakt):
            raise NincsEngedely(f"„{kontakt}” nincs az engedélyezett partnerek között (HANGHIVAS_ENGEDELYEZETT)")
        async with self._zar:
            if self._aktivak() >= self.b.max_egyideju:
                raise NincsEngedely(f"már fut {self._aktivak()} hívás (legfeljebb {self.b.max_egyideju})")
            cim = await sz.felold(kontakt)
            h = HivasAdat(szolgaltato=sz.nev, irany="ki", partner=kontakt, cim=cim)
            self._cel[h.id] = cel
            h.atmegy(Allapot.DIALING, "a hívás kérése elment")
            self._regisztral(h)
        self.naplo(f"{h.id}: kimenő hívás ({sz.nev}, {kontakt}, {maszk(cim)})")
        self._ertesit(h)
        try:
            e = await sz.hiv(cim)
        except HanghivasHiba as x:
            await self._lezar(h.id, Allapot.FAILED, f"a hívás nem indult: {x}")
            raise
        h.szolgaltato_id = e.szolgaltato_id
        self._szid[(sz.nev, e.szolgaltato_id)] = h.id
        self._elokeszit(h.id, cel)                          # a beszédmodell kapcsolata már a kicsengés alatt épül
        await self._esemeny(sz.nev, e)
        return h

    def _elokeszit(self, hid: str, cel: Cel) -> None:
        if hid in self._ugynok:
            return
        u = self.ugynok_gyar(cel)
        self._ugynok[hid] = u
        elo = getattr(u, "elokeszit", None)
        if callable(elo):
            try:
                elo()
            except Exception as x:  # noqa: BLE001 — az előkészítés hibája ne vigye el a hívást (a beszel újranyit)
                self.naplo(f"{hid}: a beszédmodell előkészítése nem ment: {type(x).__name__}")

    async def answer(self, hivas_id: str, cel: Cel) -> HivasAdat:
        h = self._hivas(hivas_id)
        if h.irany != "be" or h.allapot != Allapot.RINGING:
            raise NincsEngedely(f"{hivas_id}: nem csengő bejövő hívás ({h.allapot})")
        cel.megbizas()
        if not cel.bejovo:
            cel = Cel(**{**cel.__dict__, "bejovo": True})
        if not self.b.engedett(h.cim, h.partner):
            raise NincsEngedely(f"a hívó ({maszk(h.cim)}) nincs az engedélyezett partnerek között")
        async with self._zar:
            if self._aktivak() > self.b.max_egyideju:
                raise NincsEngedely(f"már fut hívás (legfeljebb {self.b.max_egyideju})")
            self._cel[h.id] = cel
        self._elokeszit(h.id, cel)
        e = await self.sz[h.szolgaltato].fogad(h.szolgaltato_id)
        await self._esemeny(h.szolgaltato, e)
        return h

    async def reject(self, hivas_id: str) -> HivasAdat:
        h = self._hivas(hivas_id)
        await self.sz[h.szolgaltato].elutasit(h.szolgaltato_id)
        await self._lezar(h.id, Allapot.ENDED, "elutasítva")
        return h

    async def end(self, hivas_id: str, ok: str = "kérésre letéve") -> HivasAdat:
        h = self._hivas(hivas_id)
        if h.vegso:
            return h
        try:
            h.atmegy(Allapot.ENDING, ok)
            self._ertesit(h)
        except AllapotHiba:
            pass
        u = self._ugynok.get(hivas_id)
        if u is not None:
            u.befejez(ok)
        if h.szolgaltato_id:
            try:
                await asyncio.wait_for(self.sz[h.szolgaltato].letesz(h.szolgaltato_id), timeout=10)
            except (HanghivasHiba, asyncio.TimeoutError) as x:
                self.naplo(f"{hivas_id}: a letétel kérése nem ment át: {x}")
        try:
            await asyncio.wait_for(self._vege[hivas_id].wait(), timeout=5)
        except asyncio.TimeoutError:
            await self._lezar(hivas_id, Allapot.ENDED, ok + " (a szolgáltató nem jelezte vissza)")
        return h

    def _hivas(self, hivas_id: str) -> HivasAdat:
        if hivas_id not in self.hivasok:
            raise NincsEngedely(f"nincs ilyen hívás: {hivas_id}")
        return self.hivasok[hivas_id]

    def status(self, hivas_id: str | None = None):
        if hivas_id:
            h = self._hivas(hivas_id)
            return {**h.jelentes(), "eredmeny": self.eredmenyek.get(hivas_id)}
        return [h.jelentes() for h in sorted(self.hivasok.values(), key=lambda x: x.letrejott)]

    async def providers(self) -> list[dict]:
        ki = []
        for nev, sz in self.sz.items():
            try:
                d = (await sz.diagnozis()).jelentes()
            except Exception as x:  # noqa: BLE001 — a diagnózis hibája is jelentés
                d = {"nev": nev, "rendben": False, "ellenorzesek": [{"mi": "diagnózis", "rendben": False,
                                                                   "reszlet": f"{type(x).__name__}: {x}"}]}
            ki.append({"nev": nev, "kepessegek": (await sz.kepessegek()).jelentes(), "diagnozis": d})
        return ki

    async def var(self, hivas_id: str, ido_s: float | None = None) -> HivasAdat:
        """Megvárja a hívás végét (a parancssor ezzel marad nyitva)."""
        await asyncio.wait_for(self._vege[hivas_id].wait(), timeout=ido_s)
        for t in self._feladatok.get(hivas_id, []):      # a beszélgetés még írhatja az eredményt
            if not t.done() and t is not asyncio.current_task():
                try:
                    await asyncio.wait_for(asyncio.shield(t), timeout=10)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
        return self.hivasok[hivas_id]

    # ── a vég: egy út minden esetre ──
    async def _lezar(self, hid: str, allapot: Allapot, ok: str) -> None:
        h = self.hivasok.get(hid)
        if h is None or h.vegso:
            return
        if h.allapot == Allapot.ENDING and h.tortenet[-1][2]:
            ok = h.tortenet[-1][2]                        # mi tettük le: a mi okunk marad (nem a szolgáltató „letéve”-je)
        try:
            h.atmegy(allapot, ok)
        except AllapotHiba:
            h.atmegy(Allapot.FAILED, ok)
        self.naplo(f"{hid}: {h.allapot} — {ok}")
        u = self._ugynok.get(hid)
        if u is not None:
            u.befejez(f"a hívás véget ért: {ok}")
            if getattr(u, "hivas", None) is None and callable(getattr(u, "eldob", None)):
                self._feladat(hid, u.eldob())               # előre megnyitott, de nem használt kapcsolat
        self._vege[hid].set()
        self._ertesit(h, "vege")
        for t in self._feladatok.get(hid, []):
            if t is not asyncio.current_task() and not t.done() and t.get_coro().__name__ == "_orkutya":
                t.cancel()

    async def _orkutya(self, hid: str) -> None:
        """Az időkorlátok: tárcsázás, kicsengés, kapcsolódás, a beszélgetés felső határa."""
        h = self.hivasok[hid]
        b = self.b
        hatar = {Allapot.DIALING: b.tarcsazas_s, Allapot.RINGING: b.csengetes_s, Allapot.CONNECTING: b.kapcsolodas_s,
                 Allapot.ACTIVE: b.ugynok.max_hivas_s + b.tartalek_s, Allapot.ENDING: 15.0}
        try:
            while not h.vegso:
                allapot, mikor = h.allapot, h.tortenet[-1][0]
                if allapot == Allapot.RINGING and h.irany == "be" and hid not in self._cel:
                    hatar_s = b.csengetes_s                 # nem vettük fel: a csengés a telefoné, csak lezárjuk
                else:
                    hatar_s = hatar.get(allapot)
                if hatar_s is not None and time.monotonic() - mikor > hatar_s:
                    ok = {Allapot.DIALING: "időtúllépés: a tárcsázásra nem jött válasz",
                          Allapot.RINGING: "időtúllépés: nem vették fel",
                          Allapot.CONNECTING: "időtúllépés: a kapcsolat nem épült fel",
                          Allapot.ACTIVE: "időkorlát: a hívás elérte a felső határt",
                          Allapot.ENDING: "időtúllépés: a letétel nem nyugtázódott"}[allapot]
                    self.naplo(f"{hid}: {ok}")
                    if allapot == Allapot.ENDING:
                        await self._lezar(hid, Allapot.ENDED, ok)
                    elif allapot == Allapot.RINGING and h.irany == "be" and hid not in self._cel:
                        await self._lezar(hid, Allapot.ENDED, "nem vettük fel (a telefon kezelte)")
                    else:
                        await self.end(hid, ok)
                        if allapot != Allapot.ACTIVE:
                            h2 = self.hivasok[hid]
                            if h2.allapot == Allapot.ENDED:
                                h2.allapot = Allapot.ENDED
                    return
                await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            return

    def _vonalfigyelo(self, h, u):
        """Signal-hívásnál a tunnel naplójából figyeli a vonalat (`hanghivas.vonal`); ha tartósan rossz, az ügynök
        egyszer kimondja, és leteszi (12-03, B-hívás: hatszor kérdezett rá, „hallasz?”)."""
        if h.szolgaltato != "signal" or not getattr(self.b.ugynok, "vonal_figyelo", False):
            return None
        from hanghivas.vonal import VonalFigyelo

        async def jelez(leiras: str) -> None:
            self.naplo(f"{h.id}: rossz a vonal — {leiras}")
            if getattr(u, "hivas", None) is not None:
                await u.hivas.rossz_vonal(leiras)
        return asyncio.ensure_future(VonalFigyelo().fut(jelez))

    async def _beszelgetes(self, hid: str) -> None:
        """ACTIVE: a cső megnyitása, az ügynök a végéig, aztán letétel és takarítás — minden úton."""
        h = self.hivasok[hid]
        cel = self._cel[hid]
        hang = self._hang.get(hid)
        lezaro = None
        meres = None
        try:
            if hang is None:
                raise SzolgaltatoHiba("a szolgáltató nem adta meg a hang címét")
            from probak import elo_hivas_realtime as er
            ora = er.Ora()
            forras, kimenet, meres, lezaro = await asyncio.wait_for(
                self.hang_gyar(hang, ora, self.b.ugynok.realtime()), timeout=self.b.hang_nyitas_s)
            u = self._ugynok.get(hid) or self.ugynok_gyar(cel)
            self._ugynok[hid] = u
            self.naplo(f"{hid}: a hang él, az ügynök beszél ({cel.nyelv})")
            figyelo = self._vonalfigyelo(h, u)
            try:
                e = await u.beszel(forras, kimenet, ora)
            finally:
                if figyelo is not None:
                    figyelo.cancel()
            self.eredmenyek[hid] = e
            if not h.vegso:
                await self.end(hid, f"az ügynök letette: {e.get('letesz_ok')}" if e.get("letesz_ok")
                               else f"a beszélgetés véget ért: {e.get('vege')}")
        except asyncio.CancelledError:
            raise
        except Exception as x:  # noqa: BLE001 — a hang vagy az ügynök hibája: a hívás hibával ér véget, letéve
            self.naplo(f"{hid}: hiba a beszélgetésben: {type(x).__name__}: {x}")
            self.eredmenyek.setdefault(hid, {"hiba": f"{type(x).__name__}: {x}"})
            if not h.vegso:
                await self.end(hid, f"hiba: {type(x).__name__}")
                if self.hivasok[hid].allapot == Allapot.ENDED:
                    self.hivasok[hid].ok = f"hiba: {type(x).__name__}: {x}"
        finally:
            if callable(meres):
                try:
                    h.meres["hang"] = meres()
                except Exception:  # noqa: BLE001
                    pass
            if lezaro is not None:
                try:
                    r = lezaro()
                    if asyncio.iscoroutine(r):
                        await r
                except Exception:  # noqa: BLE001
                    pass
            e = self.eredmenyek.get(hid) or {}
            if e.get("meres"):
                h.meres["ugynok"] = e["meres"]
            if cel.atirat_megorzes and e:
                self._megoriz(h, e)

    def _megoriz(self, h: HivasAdat, e: dict) -> None:
        """Az átirat megőrzése (csak ha a cél ezt mondja): 700-as könyvtár, 600-as fájl, hang SOHA."""
        try:
            self.b.adat.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(self.b.adat, 0o700)
            ut = self.b.adat / f"{time.strftime('%Y%m%d-%H%M%S')}-{h.id}.json"
            fd = os.open(ut, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"hivas": h.jelentes(), "eredmeny": e}, f, ensure_ascii=False, indent=1)
            self.naplo(f"{h.id}: az átirat megőrizve ({ut.name})")
        except OSError as x:
            self.naplo(f"{h.id}: az átirat nem íródott ki: {x}")
