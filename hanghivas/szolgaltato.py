"""A szolgáltatók közös felülete (Signal, Viber, WhatsApp, mock) és a képességek őszinte jelentése.

Minden szolgáltató megmondja, mit tud (`Kepessegek`), és mi hiányzik a gépen (`Diagnozis`). Amit nem tud, arra a
művelet `NemTamogatott` hibát ad, az okkal együtt; soha nem színleli a sikert.

A hívás állapotát a szolgáltató ESEMÉNYEI hozzák (`esemenyek`): a kezelő ezekből lépteti az állapotgépet. A `hiv` és a
`fogad` csak a kérés elküldését igazolja (DIALING / CONNECTING), a kapcsolódást (ACTIVE) mindig esemény jelenti.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import AsyncIterator

from hanghivas.allapot import Allapot, NemTamogatott


@dataclass(frozen=True)
class HangVeg:
    """Hol érhető el egy hívás hangja.
    mod="pipe":     `cim` egy Unix stream socket útvonala; rajta mindkét irány: 48 kHz, mono, s16le, 10 ms-os keretek
                    (a signal-call-tunnel csöves módja). Mi kapcsolódunk; amit írunk, azt hallja a túloldal; amit
                    olvasunk, azt mondta a túloldal.
    mod="pipewire": `be` / `ki` PipeWire-csomópontok neve (asztali kliensnél: amit a kliens lejátszik, és amit felvesz)."""
    mod: str
    cim: str = ""
    be: str = ""
    ki: str = ""
    hz: int = 48000
    csatorna: int = 1
    keret_ms: int = 10

    @staticmethod
    def signal_eszkoznevbol(nev: str | None) -> "HangVeg | None":
        """A signal-cli `inputDeviceName`/`outputDeviceName` mezőjéből: a csöves tunnel `unix:<út>` alakot ad."""
        if nev and str(nev).startswith("unix:"):
            return HangVeg(mod="pipe", cim=str(nev)[5:])
        if nev:
            return HangVeg(mod="pipewire", be=f"{nev}.monitor", ki=str(nev))
        return None


@dataclass(frozen=True)
class Kepessegek:
    nev: str
    kimeno: bool = False                # tud-e hívást indítani
    bejovo: bool = False                # tud-e bejövő hívást fogadni
    letetel: bool = False
    allapot_esemeny: bool = False       # a kapcsolódást a protokoll jelzi-e (nem képernyőről találgatjuk)
    kontakt_feloldas: bool = False
    hang: str | None = None             # "pipe" | "pipewire" | None
    kiserleti: bool = False             # a szolgáltató maga is kísérletinek mondja
    megjegyzes: str = ""

    def jelentes(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class Diagnozis:
    nev: str
    ellenorzesek: list[tuple[str, bool, str]] = field(default_factory=list)   # (mi, rendben-e, részlet)

    def ad(self, mi: str, rendben: bool, reszlet: str = "") -> "Diagnozis":
        self.ellenorzesek.append((mi, bool(rendben), reszlet))
        return self

    @property
    def rendben(self) -> bool:
        return bool(self.ellenorzesek) and all(ok for _, ok, _ in self.ellenorzesek)

    def jelentes(self) -> dict:
        return {"nev": self.nev, "rendben": self.rendben,
                "ellenorzesek": [{"mi": m, "rendben": ok, "reszlet": r} for m, ok, r in self.ellenorzesek]}


@dataclass(frozen=True)
class SzolgaltatoEsemeny:
    """A szolgáltató állapotjelzése egy hívásról."""
    szolgaltato_id: str
    allapot: Allapot
    irany: str | None = None            # "ki" | "be" (bejövő hívás első eseményénél kötelező)
    cim: str | None = None              # a túloldal címe (szám / UUID), ha a szolgáltató megadja
    hang: HangVeg | None = None
    ok: str = ""


class Szolgaltato(abc.ABC):
    """Egy üzenetküldő szolgáltató hívásképessége. Az alapértelmezett művelet: `NemTamogatott`."""

    nev: str = "?"
    #: miért nem támogatott, ami nem az (a hibaszövegbe kerül)
    hiany_oka: str = "ez a szolgáltató ezt nem tudja"

    def _nincs(self, muvelet: str) -> NemTamogatott:
        return NemTamogatott(self.nev, muvelet, self.hiany_oka)

    @abc.abstractmethod
    async def kepessegek(self) -> Kepessegek: ...

    @abc.abstractmethod
    async def diagnozis(self) -> Diagnozis: ...

    async def indit(self) -> None:
        """Kapcsolódás a szolgáltatóhoz (relé, kliens). Üres, ha nincs mihez."""

    async def zar(self) -> None:
        """A kapcsolat lezárása; a futó hívásokat a kezelő teszi le előtte."""

    async def felold(self, kontakt: str) -> str:
        """Név vagy szám → a szolgáltató címe (telefonszám / UUID). Több találat vagy semmi: `SzolgaltatoHiba`."""
        raise self._nincs("kontakt-feloldás")

    async def hiv(self, cim: str) -> SzolgaltatoEsemeny:
        """Kimenő hívás kérése. → az első állapot (DIALING / RINGING) a szolgáltató hívás-azonosítójával."""
        raise self._nincs("kimenő hívás")

    async def fogad(self, szolgaltato_id: str) -> SzolgaltatoEsemeny:
        raise self._nincs("bejövő hívás fogadása")

    async def elutasit(self, szolgaltato_id: str) -> None:
        raise self._nincs("bejövő hívás elutasítása")

    async def letesz(self, szolgaltato_id: str) -> None:
        raise self._nincs("letétel")

    async def allapot(self, szolgaltato_id: str) -> Allapot:
        raise self._nincs("állapot-lekérdezés")

    async def esemenyek(self) -> AsyncIterator[SzolgaltatoEsemeny]:
        """Az állapotesemények folyama (bejövő hívás is itt jelenik meg). Alapból üres."""
        return
        yield  # pragma: no cover — aszinkron generátor
