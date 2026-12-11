"""A hívás állapotgépe — szolgáltatótól független.

Állapotok (a prompt szerinti nevekkel, hogy a parancssor és a napló angolul is olvasható legyen):
  IDLE        létrejött, még semmi nem történt
  DIALING     kimenő: a szolgáltató felé elment a hívás kérése
  RINGING     kimenő: a túloldal kicseng; bejövő: nálunk cseng
  CONNECTING  felvették / mi vettük fel, a médiakapcsolat épül (Signalnál bejövőn, és ICE-újrakapcsolódáskor)
  ACTIVE      a hang mindkét irányban él (a szolgáltató ESEMÉNYE mondja, nem a mi kérésünk)
  ENDING      a letétel elindult
  ENDED       véget ért (rendben)
  FAILED      hibával ért véget

Az átmenetek listája zárt: ami nincs benne, az `AllapotHiba`. Az azonos állapotba lépés üres művelet (a szolgáltatók
ugyanazt az eseményt néha kétszer küldik).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum


class Allapot(str, Enum):
    IDLE = "IDLE"
    DIALING = "DIALING"
    RINGING = "RINGING"
    CONNECTING = "CONNECTING"
    ACTIVE = "ACTIVE"
    ENDING = "ENDING"
    ENDED = "ENDED"
    FAILED = "FAILED"

    def __str__(self) -> str:      # a naplóban és a JSON-ban a név
        return self.value


VEGSO = frozenset({Allapot.ENDED, Allapot.FAILED})

ATMENETEK: dict[Allapot, frozenset[Allapot]] = {
    Allapot.IDLE: frozenset({Allapot.DIALING, Allapot.RINGING, Allapot.ENDED, Allapot.FAILED}),
    Allapot.DIALING: frozenset({Allapot.RINGING, Allapot.CONNECTING, Allapot.ACTIVE, Allapot.ENDING, Allapot.ENDED,
                                Allapot.FAILED}),
    Allapot.RINGING: frozenset({Allapot.CONNECTING, Allapot.ACTIVE, Allapot.ENDING, Allapot.ENDED, Allapot.FAILED}),
    Allapot.CONNECTING: frozenset({Allapot.ACTIVE, Allapot.ENDING, Allapot.ENDED, Allapot.FAILED}),
    # ACTIVE → CONNECTING: a Signal RECONNECTING-je (ICE-újrakapcsolódás); onnan vissza ACTIVE vagy vége
    Allapot.ACTIVE: frozenset({Allapot.CONNECTING, Allapot.ENDING, Allapot.ENDED, Allapot.FAILED}),
    Allapot.ENDING: frozenset({Allapot.ENDED, Allapot.FAILED}),
    Allapot.ENDED: frozenset(),
    Allapot.FAILED: frozenset(),
}


class HanghivasHiba(Exception):
    """A hanghívás minden hibájának őse."""


class AllapotHiba(HanghivasHiba):
    pass


class NemTamogatott(HanghivasHiba):
    """A szolgáltató ezt a műveletet NEM tudja — kimondva, nem színlelve."""

    def __init__(self, szolgaltato: str, muvelet: str, ok: str):
        self.szolgaltato, self.muvelet, self.ok = szolgaltato, muvelet, ok
        super().__init__(f"{szolgaltato}: a(z) „{muvelet}” nem támogatott — {ok}")


class NincsEngedely(HanghivasHiba):
    """Engedély-kapu: hiányzó felhatalmazás, nem engedélyezett partner, kikapcsolt bejövő fogadás, keret."""


class SzolgaltatoHiba(HanghivasHiba):
    """A szolgáltató hibát adott (a relé nem fut, a signal-cli elutasította, időtúllépés)."""


def maszk(cim: str | None) -> str:
    """Telefonszám / azonosító a naplóba: csak az utolsó két jegy (a többi a gépen marad)."""
    s = str(cim or "")
    if not s:
        return "?"
    return f"…{s[-2:]}" if len(s) > 4 else "…"


@dataclass
class HivasAdat:
    """Egy hívás nyilvántartása a kezelőben. A `partner` a megjelenítendő név (nem szám); a `cim` a szolgáltató címe
    (telefonszám, UUID) — ez a naplóba csak maszkolva kerül."""
    szolgaltato: str
    irany: str                                  # "ki" | "be"
    partner: str = ""
    cim: str = ""
    szolgaltato_id: str = ""
    allapot: Allapot = Allapot.IDLE
    ok: str = ""                                # a vég oka (letette, elutasította, időtúllépés, hiba szövege)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    letrejott: float = field(default_factory=time.time)
    tortenet: list[tuple[float, str, str]] = field(default_factory=list)   # (monotonic, állapot, ok)
    meres: dict = field(default_factory=dict)
    _t0: float = field(default_factory=time.monotonic, repr=False)

    def __post_init__(self) -> None:
        if self.irany not in ("ki", "be"):
            raise ValueError("irany: 'ki' vagy 'be'")
        if not self.tortenet:
            self.tortenet.append((self._t0, str(self.allapot), ""))

    @property
    def vegso(self) -> bool:
        return self.allapot in VEGSO

    def atmegy(self, uj: Allapot, ok: str = "") -> bool:
        """Átmenet `uj`-ba. → True, ha változott; False, ha már ott volt. Tiltott átmenet: `AllapotHiba`."""
        uj = Allapot(uj)
        if uj == self.allapot:
            return False
        if uj not in ATMENETEK[self.allapot]:
            raise AllapotHiba(f"{self.id}: {self.allapot} → {uj} nem megengedett")
        most = time.monotonic()
        self.allapot = uj
        self.tortenet.append((most, str(uj), ok))
        if uj == Allapot.ACTIVE and "felepites_s" not in self.meres:
            self.meres["felepites_s"] = round(most - self._t0, 3)     # hívásfelépítés: létrejöttől az élő hangig
        if uj in VEGSO:
            self.ok = ok or self.ok
            self.meres["hossz_s"] = round(most - self._t0, 3)
            aktiv = next((t for t, a, _ in self.tortenet if a == str(Allapot.ACTIVE)), None)
            if aktiv is not None:
                self.meres["beszelgetes_s"] = round(most - aktiv, 3)
        return True

    def jelentes(self) -> dict:
        """A parancssor és a futár számára: a cím maszkolva, a történet relatív időkkel."""
        return {"id": self.id, "szolgaltato": self.szolgaltato, "irany": self.irany, "partner": self.partner,
                "cim": maszk(self.cim), "allapot": str(self.allapot), "ok": self.ok,
                "letrejott": self.letrejott,
                "tortenet": [{"t": round(t - self._t0, 3), "allapot": a, "ok": o} for t, a, o in self.tortenet],
                "meres": dict(self.meres)}
