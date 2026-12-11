"""VONALFIGYELŐ (12-03) — a Signal-hívás minősége a tunnel naplójából, hogy a hangügynök tudja, ha nem hallja a túloldalt.

MIÉRT: a B-hívásokban (12-03) a túloldal hangjának 40–65%-a elveszett, a körbejárási idő 1,5–6 s volt. Az ügynök
ebből csak csendet érzékelt, és hatszor kérdezett rá („Halló, hallasz engem?”), miközben a hívott fél szintén csak
csendet hallott.
A RingRTC 10 másodpercenként statisztikát ír a naplóba (`ringrtc_stats!,audio,recv,…` és `…,connection,…`). Ha két
egymás utáni minta is rossz, a figyelő szól, és az ügynök egyszer, kedvesen kimondja, hogy rossz a vonal, aztán leteszi.

A napló a burkoló (`~/.local/opt/signal-call-tunnel/signal-call-tunnel`) írja: `$XDG_RUNTIME_DIR/claus-hang/naplo/
tunnel-<idő>-<pid>.log`. A figyelő a hívás kezdete után létrejött, legfrissebb naplót olvassa. Telefonszámot, címet
nem olvas és nem ír ki.
"""
from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from pathlib import Path


def alap_mappa() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "claus-hang" / "naplo"


@dataclass
class Minta:
    veszteseg: float | None = None      # a bejövő hang csomagvesztése, %
    rtt_ms: float | None = None         # a körbejárási idő (connection, current_round_trip_time)

    def rossz(self, max_veszteseg: float, max_rtt_ms: float) -> bool:
        return ((self.veszteseg is not None and self.veszteseg >= max_veszteseg)
                or (self.rtt_ms is not None and self.rtt_ms >= max_rtt_ms))


def _szam(s: str) -> float | None:
    s = s.strip().rstrip("%")
    for veg in ("bps", "ms"):
        if s.endswith(veg):
            s = s[: -len(veg)]
    try:
        return float(s)
    except ValueError:
        return None


@dataclass
class VonalFigyelo:
    mappa: Path = field(default_factory=alap_mappa)
    kezdet: float = field(default_factory=time.time)
    max_veszteseg: float = 30.0         # %
    max_rtt_ms: float = 1000.0
    egymas_utan: int = 2                # ennyi egymás utáni rossz minta után szól
    minta_ido: float = 2.0              # ilyen gyakran olvassa a naplót (a RingRTC 10 s-onként ír)
    mintak: list[Minta] = field(default_factory=list)
    _fej: dict = field(default_factory=dict)
    _rtt: float | None = None
    _fajl: Path | None = None
    _hely: int = 0
    _szolt: bool = False

    # ── a napló sorai ──
    def sor(self, sor: str) -> None:
        if "ringrtc_stats!," not in sor:
            return
        resz = sor.split("ringrtc_stats!,", 1)[1].strip().split(",")
        if len(resz) < 2:
            return
        if resz[0] == "connection":
            if resz[1] == "call_id":
                self._fej["connection"] = resz[1:]
                return
            fej = self._fej.get("connection") or []
            i = fej.index("current_round_trip_time") if "current_round_trip_time" in fej else 2
            if len(resz) > i + 1:
                self._rtt = _szam(resz[i + 1])
            return
        if resz[0] == "audio" and len(resz) > 2 and resz[1] == "recv":
            adat = resz[2:]
            if adat and not adat[0].strip().isdigit():
                self._fej["audio_recv"] = adat
                return
            fej = self._fej.get("audio_recv") or []
            i = fej.index("packets_lost_pct") if "packets_lost_pct" in fej else 2
            if len(adat) > i:
                self.mintak.append(Minta(veszteseg=_szam(adat[i]), rtt_ms=self._rtt))

    def rossz(self) -> bool:
        if len(self.mintak) < self.egymas_utan:
            return False
        return all(m.rossz(self.max_veszteseg, self.max_rtt_ms) for m in self.mintak[-self.egymas_utan:])

    def leiras(self) -> str:
        m = self.mintak[-self.egymas_utan:]
        v = [x.veszteseg for x in m if x.veszteseg is not None]
        r = [x.rtt_ms for x in m if x.rtt_ms is not None]
        return ", ".join(s for s in (f"a túloldal hangjának {max(v):.0f}%-a elveszett" if v else "",
                                      f"a késés {max(r) / 1000:.1f} s" if r else "") if s) or "rossz a vonal"

    # ── a napló követése ──
    def _keres(self) -> Path | None:
        try:
            jelolt = [p for p in self.mappa.glob("tunnel-*.log") if p.stat().st_mtime >= self.kezdet - 1]
        except OSError:
            return None
        return max(jelolt, key=lambda p: p.stat().st_mtime, default=None)

    def olvas(self) -> None:
        f = self._fajl or self._keres()
        if f is None:
            return
        if f != self._fajl:
            self._fajl, self._hely = f, 0
        try:
            with open(f, encoding="utf-8", errors="replace") as h:
                h.seek(self._hely)
                for s in h:
                    self.sor(s)
                self._hely = h.tell()
        except OSError:
            return

    async def fut(self, jelez) -> None:
        """Amíg a hívás tart: ha a vonal tartósan rossz, egyszer meghívja a `jelez(leiras)`-t (async is lehet)."""
        while True:
            self.olvas()
            if not self._szolt and self.rossz():
                self._szolt = True
                r = jelez(self.leiras())
                if asyncio.iscoroutine(r):
                    await r
            await asyncio.sleep(self.minta_ido)
