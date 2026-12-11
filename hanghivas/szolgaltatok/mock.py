"""Mock szolgáltató: a hívás egész életútja telefon és hálózat nélkül (tesztekhez és a parancssor próbájához).

Forgatókönyvből dolgozik (`Forgatokonyv`): felveszi-e, mikor, elutasítja-e, megszakad-e a vonal, leteszi-e a túloldal.
A hang: `tunnel_gyar()` → egy objektum `ut` (Unix-socket útvonal, a tunnel csöves oldala) és `async zar()` metódussal —
alapból a `hanghivas.hang.HamisTunnel`, így a teljes lánc (cső ↔ újramintavételezés ↔ ügynök) ugyanaz, mint élesben.
"""
from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass

from hanghivas.allapot import Allapot, SzolgaltatoHiba
from hanghivas.szolgaltato import Diagnozis, HangVeg, Kepessegek, Szolgaltato, SzolgaltatoEsemeny


@dataclass
class Forgatokonyv:
    felvesz_s: float | None = 0.1       # kimenő: ennyi kicsengés után felveszik; None = nem veszik fel
    elutasit: bool = False              # kimenő: a túloldal elutasítja
    csengetes_s: float = 60.0           # ennyi után a kicsengés véget ér (mint a Signalé)
    megszakad_s: float | None = None    # élő hívás után ennyivel a vonal megszakad (FAILED)
    letesz_s: float | None = None       # élő hívás után ennyivel a túloldal leteszi (ENDED)
    hiv_hiba: str | None = None         # a hívás kérése hibát ad (pl. a relé nem fut)
    kontaktok: dict | None = None       # név → cím a feloldáshoz


async def _hamis_tunnel():
    from hanghivas.hang import HamisTunnel
    t = HamisTunnel()
    await t.indit()
    return t


class MockSzolgaltato(Szolgaltato):
    nev = "mock"
    hiany_oka = "a mock ezt nem utánozza"

    def __init__(self, forgatokonyv: Forgatokonyv | None = None, *, tunnel_gyar=None):
        self.f = forgatokonyv or Forgatokonyv()
        self.tunnel_gyar = tunnel_gyar or _hamis_tunnel
        self._esem: asyncio.Queue = asyncio.Queue()
        self._n = itertools.count(1001)
        self._hivasok: dict[str, dict] = {}        # id → {allapot, tunnel, feladat}
        self.naplo: list[tuple[str, str]] = []     # (művelet, id) — a tesztek ellenőrzik

    async def kepessegek(self) -> Kepessegek:
        return Kepessegek(nev=self.nev, kimeno=True, bejovo=True, letetel=True, allapot_esemeny=True,
                          kontakt_feloldas=True, hang="pipe", megjegyzes="szimuláció, valódi hívás nélkül")

    async def diagnozis(self) -> Diagnozis:
        return Diagnozis(self.nev).ad("szimuláció", True, "mindig elérhető")

    # ── belső ──
    async def _jelez(self, hid: str, allapot: Allapot, ok: str = "", **kw) -> None:
        h = self._hivasok.get(hid)
        if h is None or h["allapot"] in (Allapot.ENDED, Allapot.FAILED):
            return
        h["allapot"] = allapot
        if allapot in (Allapot.ENDED, Allapot.FAILED) and h.get("tunnel") is not None:
            try:
                await h["tunnel"].zar()
            except Exception:  # noqa: BLE001 — a takarítás hibája ne vigye el az eseményt
                pass
        await self._esem.put(SzolgaltatoEsemeny(szolgaltato_id=hid, allapot=allapot, ok=ok, **kw))

    async def _el(self, hid: str) -> None:
        """Élő hívás: a cső megnyílik, az ACTIVE jelzés viszi a címét; utána a forgatókönyv vége."""
        t = await self.tunnel_gyar()
        self._hivasok[hid]["tunnel"] = t
        await self._jelez(hid, Allapot.ACTIVE, hang=HangVeg(mod="pipe", cim=t.ut))
        if self.f.megszakad_s is not None:
            await asyncio.sleep(self.f.megszakad_s)
            await self._jelez(hid, Allapot.FAILED, "a vonal megszakadt (mock)")
        elif self.f.letesz_s is not None:
            await asyncio.sleep(self.f.letesz_s)
            await self._jelez(hid, Allapot.ENDED, "a túloldal letette (mock)")

    async def _kimeno(self, hid: str) -> None:
        try:
            if self.f.elutasit:
                await asyncio.sleep(0.05)
                await self._jelez(hid, Allapot.ENDED, "elutasítva")
                return
            if self.f.felvesz_s is None or self.f.felvesz_s >= self.f.csengetes_s:
                await asyncio.sleep(self.f.csengetes_s)
                await self._jelez(hid, Allapot.ENDED, "nem vették fel")
                return
            await asyncio.sleep(self.f.felvesz_s)
            await self._el(hid)
        except asyncio.CancelledError:
            pass

    # ── a felület ──
    async def felold(self, kontakt: str) -> str:
        k = (self.f.kontaktok or {}).get(kontakt)
        if k:
            return k
        if kontakt.startswith("+"):
            return kontakt
        raise SzolgaltatoHiba(f"ismeretlen kontakt: {kontakt}")

    async def hiv(self, cim: str) -> SzolgaltatoEsemeny:
        if self.f.hiv_hiba:
            raise SzolgaltatoHiba(self.f.hiv_hiba)
        hid = str(next(self._n))
        self._hivasok[hid] = {"allapot": Allapot.RINGING, "cim": cim, "irany": "ki"}
        self.naplo.append(("hiv", hid))
        self._hivasok[hid]["feladat"] = asyncio.ensure_future(self._kimeno(hid))
        return SzolgaltatoEsemeny(szolgaltato_id=hid, allapot=Allapot.RINGING, irany="ki", cim=cim)

    async def bejovo_hivas(self, cim: str) -> str:
        """Tesztsegéd: bejövő hívás érkezik (RINGING esemény)."""
        hid = str(next(self._n))
        self._hivasok[hid] = {"allapot": Allapot.RINGING, "cim": cim, "irany": "be"}
        await self._esem.put(SzolgaltatoEsemeny(szolgaltato_id=hid, allapot=Allapot.RINGING, irany="be", cim=cim))
        return hid

    async def fogad(self, szolgaltato_id: str) -> SzolgaltatoEsemeny:
        h = self._hivasok.get(szolgaltato_id)
        if h is None or h["irany"] != "be" or h["allapot"] != Allapot.RINGING:
            raise SzolgaltatoHiba(f"nincs fogadható hívás: {szolgaltato_id}")
        self.naplo.append(("fogad", szolgaltato_id))
        h["allapot"] = Allapot.CONNECTING
        h["feladat"] = asyncio.ensure_future(self._el(szolgaltato_id))
        return SzolgaltatoEsemeny(szolgaltato_id=szolgaltato_id, allapot=Allapot.CONNECTING, irany="be")

    async def elutasit(self, szolgaltato_id: str) -> None:
        self.naplo.append(("elutasit", szolgaltato_id))
        await self._jelez(szolgaltato_id, Allapot.ENDED, "elutasítva")

    async def letesz(self, szolgaltato_id: str) -> None:
        self.naplo.append(("letesz", szolgaltato_id))
        h = self._hivasok.get(szolgaltato_id)
        if h and h.get("feladat") and not h["feladat"].done():
            h["feladat"].cancel()
        await self._jelez(szolgaltato_id, Allapot.ENDED, "letéve")

    async def allapot(self, szolgaltato_id: str) -> Allapot:
        h = self._hivasok.get(szolgaltato_id)
        return h["allapot"] if h else Allapot.ENDED

    async def zar(self) -> None:
        for hid in list(self._hivasok):
            await self._jelez(hid, Allapot.ENDED, "a szolgáltató leállt")
        await self._esem.put(None)

    async def esemenyek(self):
        while True:
            e = await self._esem.get()
            if e is None:
                return
            yield e
