"""A HANG ÖSSZEKÖTÉSE (2026-12-03): a signal-call-tunnel csöve ↔ a hangügynök (`probak/elo_hivas_realtime.Hivas`).

A CSŐ (a tunnel `pipe_audio.rs`-e szerint, ehhez igazodik a `HamisTunnel` is):
  * egy Unix stream socket, a tunnel a listener, mi kapcsolódunk; mindkét irány 48 kHz, mono, s16le, 10 ms-os ablak
    (960 bájt). Amit írunk, azt hallja a túloldal; amit olvasunk, azt mondta a túloldal.
  * a tunnel 10 ms-onként: (1) a túloldal hangjából 10 ms a lejátszási pufferébe (80 ms fölött a LEGRÉGEBBIT dobja),
    és amennyit a socket elvisz, kiírja; (2) a socketből MINDENT kiolvas a felvételi pufferébe (80 ms fölött a
    legrégebbit dobja), és abból 10 ms-ot ad a hívásnak — ha kevesebb van, csenddel pótol.
  * tehát: ha 80 ms-nál többel írunk előre, a tunnel a hangunk ELEJÉT dobja el; ha nem olvasunk, a kernel puffere
    (~2 s) gyűlik, és a túloldal hangja egyre később ér hozzánk. Mindkettőt itt kezeljük és mérjük.

RÉTEGEK
  Atmintazo      folyamatos (állapottartó) polifázisú újramintavételezés s16le bájtokon (48→24, 24→48, általános L/M)
  PipeHang       aszinkron kliens a csőhöz: nyit / olvas / ir / zar + mérés (alulfutás, eldobás, rés, puffer)
  SocketForras   a `Hivas` forrása: cső → 48→24 kHz → 20 ms-os keretek a `h.hang_be`-nek (kapuzás NINCS)
  SocketKimenet  a `Hivas` kimenete: az ügynök hangja → 24→48 kHz → valós idejű ütemezés ≤ ~40 ms előnnyel;
                 közbevágáskor azonnal ürít, és megmondja, mennyi hangzott el TÉNYLEGESEN (a `truncate`-hez)
  HamisTunnel    a tunnel csöves oldalának utánzata (tesztek, mock szolgáltató, hangpróba)
  hangproba      önálló mérés a hamis tunnelen (a parancssor `test-audio`-ja)
  eszkozok / pipewire_proba   PipeWire-diagnosztika (ideiglenes, néma csomóponttal; a gép beállításához nem nyúl)
  Lehallgato     (alapból KI) a hívás két irányát összekeverve a gép kimenetére játssza, a hívást soha nem akasztja meg
"""
from __future__ import annotations

import array
import asyncio
import fcntl
import json
import math
import os
import queue
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import termios
import threading
import time
from collections import deque
from typing import Callable

import numpy as np
from scipy import signal as sps

from hanghivas.allapot import HanghivasHiba
from hanghivas.szolgaltato import HangVeg
from probak.elo_hivas_realtime import Beallitas, Ora, VirtualisKimenet, decode_mulaw, encode_mulaw

HZ = 48000                          # a cső mintavétele
ABLAK_MS = 10                       # a cső ablaka
ABLAK_S = ABLAK_MS / 1000
ABLAK_MINTA = HZ * ABLAK_MS // 1000     # 480
ABLAK_BAJT = ABLAK_MINTA * 2            # 960
BAJT_PER_MS = HZ * 2 // 1000            # 96
TUNNEL_PUFFER_MS = 80               # a tunnel `max_buffered`-je (8 ablak) mindkét irányban
ELONY_MS = 40                       # ennyivel írunk legfeljebb a tunnel elé (a fele a 80 ms-os csúcsnak)
PW_NINCS = "nincs PipeWire-munkamenet"


class HangHiba(HanghivasHiba):
    """A hangösszekötés hibája (a cső nem nyílik meg, rossz formátum)."""


class NincsPipeWire(HangHiba):
    """Nincs elérhető PipeWire-munkamenet (vagy hiányzik az eszköze)."""


def _ms(bajt: int) -> float:
    return bajt / BAJT_PER_MS


def _rms(pcm: np.ndarray) -> float:
    return float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2))) if pcm.size else 0.0


# ══ újramintavételezés ══════════════════════════════════════════════════════════════════════════════════════════

class Atmintazo:
    """Folyamatos újramintavételezés s16le bájtokon, be_hz → ki_hz (L/M = ki/be a legnagyobb közös osztóval).

    Polifázisú FIR (a `scipy.signal.resample_poly` szűrőjével: Kaiser-ablak, β=5, 10·max(L, M) csap félhossz), de
    ÁLLAPOTTAL: az előző darab utolsó mintái a szűrő előzményében maradnak, és a kimeneti index a darabokon át
    folytatódik. Így a darabolt feldolgozás bitre ugyanaz, mint az egyben végzett: kerethatáron nincs ugrás. A késés
    állandó (`keses_ms`, 48↔24 kHz-nél ~0,4 ms)."""

    def __init__(self, be_hz: int, ki_hz: int, *, beta: float = 5.0, felhossz: int | None = None):
        if be_hz <= 0 or ki_hz <= 0:
            raise ValueError("a mintavételnek pozitívnak kell lennie")
        g = math.gcd(be_hz, ki_hz)
        self.be_hz, self.ki_hz = be_hz, ki_hz
        self.L, self.M = ki_hz // g, be_hz // g
        self.atmeno = self.L == self.M == 1
        self._maradek = b""
        if self.atmeno:
            self.keses_ms = 0.0
            return
        maxr = max(self.L, self.M)
        fel = felhossz or 10 * maxr
        h = sps.firwin(2 * fel + 1, 1.0 / maxr, window=("kaiser", beta)) * self.L
        self._T = -(-len(h) // self.L)                                   # csap fázisonként
        h = np.concatenate([h, np.zeros(self._T * self.L - len(h))])
        self._fazis = h.reshape(self._T, self.L).T.copy()                # [p, t] = h[t·L + p]
        self._t = np.arange(self._T)
        self.keses_ms = fel / (be_hz * self.L) * 1000
        self.alaphelyzet()

    def alaphelyzet(self) -> None:
        """Új folyam (pl. közbevágás után): az előzmény törlődik, a következő hang nem kap az előzőből."""
        self._maradek = b""
        if self.atmeno:
            return
        self._elozmeny = np.zeros(self._T - 1)
        self._be_n = 0          # eddig feldolgozott bemeneti minták
        self._ki_n = 0          # a következő kimeneti minta indexe

    def feldolgoz(self, bajtok: bytes) -> bytes:
        bajtok = self._maradek + bytes(bajtok)
        if len(bajtok) % 2:
            bajtok, self._maradek = bajtok[:-1], bajtok[-1:]
        else:
            self._maradek = b""
        if self.atmeno or not bajtok:
            return bajtok
        x = np.frombuffer(bajtok, dtype="<i2").astype(np.float64)
        n, L, M, T = len(x), self.L, self.M, self._T
        utolso = self._be_n + n - 1
        k_max = ((utolso + 1) * L - 1) // M
        puffer = np.concatenate([self._elozmeny, x])
        if k_max >= self._ki_n:
            ks = np.arange(self._ki_n, k_max + 1)
            i0 = (ks * M) // L
            poz = i0 - (self._be_n - (T - 1))                            # i0 helye a pufferben
            y = np.einsum("kt,kt->k", self._fazis[(ks * M) % L], puffer[poz[:, None] - self._t[None, :]])
            self._ki_n = k_max + 1
        else:
            y = np.zeros(0)
        self._elozmeny = puffer[len(puffer) - (T - 1):] if T > 1 else np.zeros(0)
        self._be_n += n
        return np.clip(np.rint(y), -32768, 32767).astype("<i2").tobytes()


# ══ a cső kliense ═══════════════════════════════════════════════════════════════════════════════════════════════

class _CsoProtokoll(asyncio.Protocol):
    def __init__(self, cso: "PipeHang"):
        self.cso = cso

    def connection_made(self, transport) -> None:
        self.cso._tr = transport

    def data_received(self, data: bytes) -> None:
        self.cso._erkezett(data)

    def connection_lost(self, exc) -> None:
        self.cso._lezarult(exc)


class PipeHang:
    """Aszinkron kliens a tunnel csövéhez.

    Olvasás: a beérkező bájtok saját pufferbe kerülnek (a ciklus akkor is olvas, ha a hívó épp nem), az `olvas()` egy
    10 ms-os ablakot ad, vagy `None`-t, ha a vonal bezárult. Ha a puffer `max_puffer_ms` fölé nő (a hívó lemaradt),
    a LEGRÉGEBBI ablakok mennek el — a késés így korlátos, és ez `eldobott_be`-ként látszik.
    Mérés: alulfutás = egy ablak a vártnál `alulfutas_ms`-mal később érkezett (a várt idő a legkorábbi érkezési
    ütemhez igazodik, alulfutás után újraigazodik); a legnagyobb rés két érkezés között; a puffer szintje."""

    def __init__(self, *, max_puffer_ms: float = 200.0, alulfutas_ms: float = 30.0, ki_max_ms: float = 120.0):
        self.max_puffer_bajt = max(ABLAK_BAJT, int(max_puffer_ms * BAJT_PER_MS) // ABLAK_BAJT * ABLAK_BAJT)
        self.alulfutas_s = alulfutas_ms / 1000
        self.ki_max_bajt = int(ki_max_ms * BAJT_PER_MS)
        self.cim = ""
        self._tr = None
        self._be = bytearray()
        self._van = asyncio.Event()
        self._zarva = False
        self.zaras_oka = ""
        # mérés
        self.kapcsolodas_ms: float | None = None
        self.elso_adat: float | None = None         # monotonic: az első bájt a tunneltől (a tunnel él, elfogadott)
        self.keretek_be = self.keretek_ki = 0
        self.alulfutas = 0
        self.eldobott_be = self.eldobott_ki = 0
        self.legnagyobb_res_ms = 0.0
        self.puffer_max_ms = 0.0
        self._erk_bajt = 0
        self._erk_ablak = 0
        self._horgony: float | None = None
        self._utolso_erk: float | None = None

    # ── kapcsolódás ──
    async def nyit(self, cim: str, ido_s: float = 10.0) -> None:
        """Kapcsolódás. A socket csak a tunnel `ready`-je után létezik: addig vár rá, legfeljebb `ido_s`-ig."""
        loop = asyncio.get_running_loop()
        self.cim = str(cim)
        t0 = time.monotonic()
        hiba: Exception | None = None
        while True:
            if os.path.exists(self.cim):
                try:
                    await loop.create_unix_connection(lambda: _CsoProtokoll(self), self.cim)
                    self.kapcsolodas_ms = round((time.monotonic() - t0) * 1000, 1)
                    return
                except OSError as e:      # még nem fogad (ConnectionRefused), vagy épp most tűnt el
                    hiba = e
            if time.monotonic() - t0 >= ido_s:
                raise HangHiba(f"a hangcső nem nyílt meg {ido_s:.1f} mp alatt ({self.cim}): "
                               f"{type(hiba).__name__ + ': ' + str(hiba) if hiba else 'a socket nem jött létre'}")
            await asyncio.sleep(0.02)

    @property
    def nyitva(self) -> bool:
        return self._tr is not None and not self._zarva

    # ── a protokoll jelzései ──
    def _erkezett(self, data: bytes) -> None:
        most = time.monotonic()
        if self.elso_adat is None:
            self.elso_adat = most
        if self._utolso_erk is not None:
            self.legnagyobb_res_ms = max(self.legnagyobb_res_ms, (most - self._utolso_erk) * 1000)
        self._utolso_erk = most
        self._be += data
        self._erk_bajt += len(data)
        uj = self._erk_bajt // ABLAK_BAJT
        for n in range(self._erk_ablak, uj):
            if self._horgony is None:
                self._horgony = most - n * ABLAK_S
                continue
            vart = self._horgony + n * ABLAK_S
            if most - vart > self.alulfutas_s:
                self.alulfutas += 1
                self._horgony = most - n * ABLAK_S
            elif most < vart:
                self._horgony = most - n * ABLAK_S          # korábban jött: a legkorábbi ütemhez igazodunk
        self._erk_ablak = uj
        if len(self._be) > self.max_puffer_bajt:
            dob = (len(self._be) - self.max_puffer_bajt + ABLAK_BAJT - 1) // ABLAK_BAJT * ABLAK_BAJT
            del self._be[:dob]
            self.eldobott_be += dob // ABLAK_BAJT
        self.puffer_max_ms = max(self.puffer_max_ms, _ms(len(self._be)))
        self._van.set()

    def _lezarult(self, exc) -> None:
        self._zarva = True
        bezarta = exc is None or isinstance(exc, (ConnectionResetError, BrokenPipeError))   # letétel: RST is lehet
        self.zaras_oka = self.zaras_oka or ("a túloldal bezárta" if bezarta else f"hiba: {exc}")
        self._van.set()

    # ── olvasás, írás ──
    async def olvas(self) -> bytes | None:
        """Egy 10 ms-os ablak (960 bájt), vagy None, ha a vonal bezárult (a csonka utolsó ablak elvész)."""
        while len(self._be) < ABLAK_BAJT:
            if self._zarva:
                return None
            self._van.clear()
            await self._van.wait()
        keret = bytes(self._be[:ABLAK_BAJT])
        del self._be[:ABLAK_BAJT]
        self.keretek_be += 1
        return keret

    def puffer_ms(self) -> float:
        """Ennyi beérkezett, még ki nem olvasott hang ül a pufferben."""
        return _ms(len(self._be))

    async def ir(self, keret: bytes) -> bool:
        """Kiírás a csőbe. → False, ha a vonal zárva, vagy a kimenő puffer `ki_max_ms` fölött áll (a tunnel nem
        olvas): ilyenkor a keret eldobódik (és számolódik), nem gyűlik késésnek."""
        if self._tr is None or self._zarva or self._tr.is_closing():
            return False
        if self._tr.get_write_buffer_size() > self.ki_max_bajt:
            self.eldobott_ki += max(1, len(keret) // ABLAK_BAJT)
            return False
        self._tr.write(keret)
        self.keretek_ki += max(1, len(keret) // ABLAK_BAJT)
        return True

    def zar(self) -> None:
        if not self._zarva:
            self.zaras_oka = self.zaras_oka or "mi zártuk"
        self._zarva = True
        if self._tr is not None:
            self._tr.close()
        self._van.set()

    def meres(self) -> dict:
        return {"nyitva": self.nyitva, "kapcsolodas_ms": self.kapcsolodas_ms, "keretek_be": self.keretek_be,
                "keretek_ki": self.keretek_ki, "alulfutas": self.alulfutas, "eldobott_be": self.eldobott_be,
                "eldobott_ki": self.eldobott_ki, "legnagyobb_res_ms": round(self.legnagyobb_res_ms, 1),
                "puffer_ms": round(self.puffer_ms(), 1), "puffer_max_ms": round(self.puffer_max_ms, 1),
                "zaras_oka": self.zaras_oka}


# ══ a Hivas forrása és kimenete ═════════════════════════════════════════════════════════════════════════════════

def _keret_bajt(b: Beallitas) -> int:
    """Egy 20 ms-os keret PCM16-ban a munkamenet mintavételén (a `b.keret` μ-law-nál mintánként 1 bájt)."""
    return b.keret if not b.telefon else b.keret * 2


class SocketForras:
    """A `Hivas` forrása: a csőből olvas, 48 → `b.hz` (24 kHz), és 20 ms-os keretekben hívja a `h.hang_be`-t.
    KAPUZÁS NINCS: a beszéd végét az OpenAI szervere érzékeli. A `veg` a keret vége az `h.ora` szerint (a pufferben
    ülő, még fel nem dolgozott hanggal visszaszámolva). A cső bezárulására `h.befejez("a vonal bezárult")`."""

    def __init__(self, cso: PipeHang, *, lehallgato: "Lehallgato | None" = None, szintkiegyenlito: bool = True,
                 jelentes_s: float = 5.0):
        self.cso, self.lehallgato = cso, lehallgato
        self.keretek = 0
        # 12-03 (az első élő hívás): a hívott fél hangenergiája a hívás közepén 0,03–0,1 volt (az elején 0,2–0,85),
        # a szerver beszédérzékelője ezt nem vette beszédnek. A szintkiegyenlítő a halk BESZÉDET emeli (a csendet nem).
        self.szint = Szintkiegyenlito() if szintkiegyenlito else None
        self.jelentes_s = jelentes_s
        self.szint_naplo: list[float] = []      # a túloldal hangszintje (dBFS) jelentésenként — hang nem marad

    async def fut(self, h) -> None:
        b: Beallitas = h.b
        atm = Atmintazo(HZ, b.hz)
        meret = _keret_bajt(b)
        gyujto = bytearray()
        g = getattr(h.ora, "g", 1.0)
        try:
            while not h.vege.is_set():
                ablak = await self.cso.olvas()
                if ablak is None:
                    h.befejez("a vonal bezárult")
                    return
                if self.lehallgato is not None:
                    self.lehallgato.tuloldal(ablak)
                if self.szint is not None:
                    ablak = self.szint.feldolgoz(ablak)
                gyujto += atm.feldolgoz(ablak)
                self._jelent(h)
                while len(gyujto) >= meret:
                    pcm = bytes(gyujto[:meret])
                    del gyujto[:meret]
                    keret = encode_mulaw(pcm) if b.telefon else pcm
                    self.keretek += 1
                    await h.hang_be(keret, veg=h.ora.most() - self.cso.puffer_ms() / 1000 * g)
        finally:
            if self.cso._zarva and self.lehallgato is not None:
                self.lehallgato.zar()


    _utolso_jelentes = 0.0
    _eldobott_jelentve = 0

    def _jelent(self, h) -> None:
        """Élő jelzés a hívás naplójába: a túloldal hangszintje, és ha a bemenet keretet dobott (a vonal nem bírja)."""
        most = time.monotonic()
        if most - self._utolso_jelentes < self.jelentes_s:
            return
        self._utolso_jelentes = most
        if self.szint is not None:
            self.szint_naplo.append(round(self.szint.szint_dbfs, 1))
        uj = self.cso.eldobott_be - self._eldobott_jelentve
        if uj > 0:
            self._eldobott_jelentve = self.cso.eldobott_be
            naplo = getattr(h, "esemeny", None) or getattr(h, "naplo", None)
            if callable(naplo):
                naplo(f"a bemenet {uj} keretet ({uj * 10} ms hangot) dobott el {self.jelentes_s:.0f} mp alatt — "
                      f"a hangügynök felé a vonal nem bírja")


class Szintkiegyenlito:
    """Óvatos szintkiegyenlítés a túloldal hangjára (48 kHz, s16le, 10 ms-os ablakok): a beszéd RMS-ét a célszint felé
    emeli, legfeljebb `max_erosites`-szeresére; a zajküszöb alatti ablakot (csend) NEM erősíti; csillapítás nincs.
    A hangerő lassan nő (`emelkedes`), gyorsan esik (`eses`), és a csúcs nem lép túl a `plafon`-on (nincs torzulás)."""

    def __init__(self, cel_dbfs: float = -22.0, max_erosites: float = 4.0, zajkuszob_dbfs: float = -50.0,
                 emelkedes: float = 0.05, eses: float = 0.5, plafon: float = 0.9):
        self.cel = 32768.0 * 10 ** (cel_dbfs / 20)
        self.max_erosites, self.zajkuszob = max_erosites, 32768.0 * 10 ** (zajkuszob_dbfs / 20)
        self.emelkedes, self.eses, self.plafon = emelkedes, eses, plafon
        self.erosites = 1.0
        self.szint_dbfs = -96.0

    def feldolgoz(self, ablak: bytes) -> bytes:
        x = np.frombuffer(ablak, dtype="<i2").astype(np.float32)
        if x.size == 0:
            return ablak
        rms = float(np.sqrt(np.mean(x * x)))
        self.szint_dbfs = 0.9 * self.szint_dbfs + 0.1 * (20 * np.log10(max(rms, 1.0) / 32768.0))
        if rms >= self.zajkuszob:
            cel = min(self.max_erosites, max(1.0, self.cel / rms))
            lepes = self.emelkedes if cel > self.erosites else self.eses
            self.erosites += (cel - self.erosites) * lepes
        if self.erosites <= 1.001:
            return ablak
        y = x * self.erosites
        csucs = float(np.max(np.abs(y)))
        if csucs > self.plafon * 32767:
            y *= self.plafon * 32767 / csucs
        return np.clip(np.rint(y), -32768, 32767).astype("<i2").tobytes()


class SocketKimenet(VirtualisKimenet):
    """A `Hivas` kimenete: `fogad(item_id, hang)` → `b.hz` → 48 kHz → sor; egy ütemező feladat VALÓS IDŐBEN,
    10 ms-onként ír a csőbe, legfeljebb `max_elony_ms` előnnyel (a tunnel 80 ms fölött a hang elejét dobná el).

    `torol()` (közbevágás): a sor azonnal kiürül; a visszaadott érték a TÉNYLEGESEN elhangzott ms: a csőbe írt
    keretek ennél az itemnél, mínusz a tunnelben még ülő előny (az még kiszól, legfeljebb `max_elony_ms`).
    `szol()` igaz, amíg van kiírandó, vagy a tunnelben még szól az előny. A `vege` (óraidő) a lejátszás várható vége.

    Az első írás előtt megvárja, hogy a tunnel éljen (jött már tőle adat), legfeljebb `vonal_var_s`-ig: amíg a tunnel
    nem fogadta a kapcsolatot, a beírt hang a kernel pufferében gyűlne, és az elfogadáskor a tunnel 80 ms kivételével
    eldobná — épp a nyitómondat elejét."""

    def __init__(self, cso: PipeHang, ora: Ora, b: Beallitas, *, max_elony_ms: float = ELONY_MS,
                 lehallgato: "Lehallgato | None" = None, vonal_var_s: float = 3.0):
        super().__init__(ora, b)
        if max_elony_ms < ABLAK_MS or max_elony_ms > TUNNEL_PUFFER_MS - ABLAK_MS:
            raise ValueError(f"max_elony_ms: {ABLAK_MS}–{TUNNEL_PUFFER_MS - ABLAK_MS} ms")
        self.cso, self.lehallgato = cso, lehallgato
        self.max_elony_s = max_elony_ms / 1000
        self.vonal_var_s = vonal_var_s
        self._var_kezd: float | None = None
        self.vonalra_vart_ms: float | None = None
        self._atm = Atmintazo(b.hz, HZ)
        self._sor: deque[list] = deque()            # [item_id, bytearray] darabok, 48 kHz
        self._sor_bajt = 0
        self._ki_vege = 0.0                         # monotonic: a csőbe írt hang vége a tunnelben
        self._kiirt: dict[str, int] = {}            # item → a csőbe írt bájtok (48 kHz)
        self._folyamatos = False
        self._feladat: asyncio.Task | None = None
        self._ebreszto: asyncio.Event | None = None
        self._zarva = False
        # mérés
        self.keretek_ki = 0
        self.csend_potlas = 0                       # csonka utolsó keret csenddel kiegészítve
        self.alulfutas = 0                          # folyamatos hang közben az ütemező elkésett (a tunnel csendet tett)
        self.max_elony_mert_ms = 0.0
        self.torlesek: list[dict] = []
        self._torles_utan: dict | None = None

    # ── életciklus ──
    async def indit(self) -> None:
        if self._feladat is None or self._feladat.done():
            self._ebreszto = asyncio.Event()
            self._feladat = asyncio.ensure_future(self._utemez())

    def zar(self) -> None:
        self._zarva = True
        if self._feladat is not None and not self._feladat.done():
            self._feladat.cancel()
        if self.lehallgato is not None:
            self.lehallgato.zar()

    # ── a Hivas felülete ──
    def fogad(self, item_id: str, hang: bytes) -> None:
        super().fogad(item_id, hang)               # item, item_kezd, item_ms, mentés
        if self._zarva:
            return
        pcm = decode_mulaw(hang) if self.b.telefon else hang
        ki = self._atm.feldolgoz(pcm)
        if ki:
            if self._sor and self._sor[-1][0] == item_id:
                self._sor[-1][1] += ki
            else:
                self._sor.append([item_id, bytearray(ki)])
            self._sor_bajt += len(ki)
        self._frissit_vege()
        self._ebreszt()

    def szol(self) -> bool:
        return self._sor_bajt > 0 or time.monotonic() < self._ki_vege

    def elony_ms(self) -> float:
        """A csőbe már beírt, de a tunnelben még el nem hangzott hang."""
        return max(0.0, (self._ki_vege - time.monotonic()) * 1000)

    def lejatszva_ms(self) -> int:
        if self.item is None:
            return 0
        kiirt_ms = _ms(self._kiirt.get(self.item, 0))
        return int(max(0.0, min(self.item_ms, kiirt_ms - self.elony_ms())))

    def torol(self) -> int:
        most = time.monotonic()
        ms = self.lejatszva_ms()
        eldobva = _ms(self._sor_bajt)
        self._sor.clear()
        self._sor_bajt = 0
        self._atm.alaphelyzet()
        self._folyamatos = False
        self.vege = self.ora.most()
        self._frissit_vege()
        jegy = {"t": most, "item": self.item, "lejatszva_ms": ms, "eldobva_ms": round(eldobva, 1),
                "vonalban_ms": round(self.elony_ms(), 1), "keret_utana": 0}
        self.torlesek.append(jegy)
        self._torles_utan = jegy
        return ms

    # ── az ütemező ──
    def _ebreszt(self) -> None:
        if self._feladat is None or self._feladat.done():
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return                              # nincs futó ciklus: az `indit()` indítja
            self._ebreszto = asyncio.Event()
            self._feladat = asyncio.ensure_future(self._utemez())
        self._ebreszto.set()

    def _frissit_vege(self) -> None:
        hatra_s = _ms(self._sor_bajt) / 1000 + self.elony_ms() / 1000
        if hatra_s > 0:
            self.vege = self.ora.most() + hatra_s * getattr(self.ora, "g", 1.0)

    def _kivesz(self) -> tuple[bytes, list[tuple[str, int]]]:
        """Egy 960 bájtos keret a sor elejéről (több item határán át is); a csonkát csend egészíti ki."""
        keret = bytearray()
        reszek: list[tuple[str, int]] = []
        while self._sor and len(keret) < ABLAK_BAJT:
            item, darab = self._sor[0]
            n = min(ABLAK_BAJT - len(keret), len(darab))
            keret += darab[:n]
            del darab[:n]
            reszek.append((item, n))
            if not darab:
                self._sor.popleft()
        self._sor_bajt -= len(keret)
        if len(keret) < ABLAK_BAJT:
            self.csend_potlas += 1
            keret += bytes(ABLAK_BAJT - len(keret))
        return bytes(keret), reszek

    async def _utemez(self) -> None:
        while not self._zarva:
            if self._sor_bajt == 0:
                self._folyamatos = False
                self._ebreszto.clear()
                await self._ebreszto.wait()
                continue
            most = time.monotonic()
            if self.vonalra_vart_ms is None:
                self._var_kezd = self._var_kezd or most
                if self.cso.elso_adat is None and most - self._var_kezd < self.vonal_var_s and self.cso.nyitva:
                    await asyncio.sleep(ABLAK_S)            # a tunnel még nem él: a hang a sorban vár, nem vész el
                    continue
                self.vonalra_vart_ms = round((most - self._var_kezd) * 1000, 1)
            elony = self._ki_vege - most
            if elony < 0:
                if self._folyamatos:
                    self.alulfutas += 1
                self._ki_vege, elony = most, 0.0
            csonkara_var = False
            while self._sor_bajt and elony + ABLAK_S <= self.max_elony_s + 1e-6:
                if self._sor_bajt < ABLAK_BAJT and elony > ABLAK_S:
                    csonkara_var = True             # csonka keret: vár a folytatásra, amíg nem fogy ki a vonal
                    break
                keret, reszek = self._kivesz()
                if not await self.cso.ir(keret) and not self.cso.nyitva:
                    self._sor.clear()
                    self._sor_bajt = 0
                    break
                self._ki_vege += ABLAK_S
                elony += ABLAK_S
                for item, n in reszek:
                    self._kiirt[item] = self._kiirt.get(item, 0) + n
                self.keretek_ki += 1
                self.max_elony_mert_ms = max(self.max_elony_mert_ms, elony * 1000)
                if self._torles_utan is not None and reszek and any(i == self._torles_utan["item"] for i, _ in reszek):
                    self._torles_utan["keret_utana"] += 1
                if self.lehallgato is not None:
                    self.lehallgato.ugynok(keret)
            self._folyamatos = self._sor_bajt > 0
            self._frissit_vege()
            cel = ABLAK_S if csonkara_var else self.max_elony_s - ABLAK_S
            await asyncio.sleep(max(0.002, elony - cel))

    def meres(self) -> dict:
        return {"keretek_ki": self.keretek_ki, "max_elony_ms": round(self.max_elony_mert_ms, 1),
                "vonalra_vart_ms": self.vonalra_vart_ms,
                "elony_ms": round(self.elony_ms(), 1), "sorban_ms": round(_ms(self._sor_bajt), 1),
                "alulfutas": self.alulfutas, "csend_potlas": self.csend_potlas,
                "torlesek": [{k: v for k, v in t.items() if k != "t"} for t in self.torlesek]}


# ══ belépési pont a kezelőnek ═══════════════════════════════════════════════════════════════════════════════════

async def hivas_hang(hang: HangVeg, ora: Ora, b: Beallitas, *, ido_s: float = 30.0,
                     lehallgato: "Lehallgato | None" = None) -> tuple:
    """A hívás hangja a kezelőnek (`kezelo.alap_hang`): → (forrás, kimenet, mérő, lezáró).

    Csöves módban (`hang.mod == "pipe"`, `hang.cim` a Unix-socket) megnyitja a `PipeHang`-ot — a socket csak a tunnel
    `ready`-je után jelenik meg, ezért legfeljebb `ido_s`-ig vár rá (a kezelő maga is időkorláttal hívja) —, és
    felépíti a `SocketForras`-t és az elindított `SocketKimenet`-et. `meres_fv()` szinkron: a cső, a forrás és a
    kimenet mérése; `lezaro()` szinkron, mindent bezár, többször hívva is biztonságos. A PipeWire-mód (asztali
    kliens) nincs kész: `HangHiba` („csak csöves mód”)."""
    if hang is None or hang.mod != "pipe":
        raise HangHiba(f"a hangösszekötés csak csöves módban megy (signal-call-tunnel), ez: "
                       f"{getattr(hang, 'mod', None)!r} — csak csöves mód")
    if not hang.cim:
        raise HangHiba("csöves mód, de nincs socket-útvonal (HangVeg.cim üres)")
    if (hang.hz, hang.csatorna, hang.keret_ms) != (HZ, 1, ABLAK_MS):
        raise HangHiba(f"a cső formátuma {hang.hz} Hz, {hang.csatorna} csatorna, {hang.keret_ms} ms — "
                       f"csak {HZ} Hz, mono, {ABLAK_MS} ms megy")
    cso = PipeHang()
    kimenet = None
    try:
        await cso.nyit(hang.cim, ido_s)
        forras = SocketForras(cso, lehallgato=lehallgato)
        kimenet = SocketKimenet(cso, ora, b, lehallgato=lehallgato)
        await kimenet.indit()
    except BaseException:                       # időkorlát (wait_for), megszakítás, hiba: semmi ne maradjon nyitva
        if kimenet is not None:
            kimenet.zar()
        cso.zar()
        raise

    def meres_fv() -> dict:
        m = cso.meres()
        m["forras_keretek"] = forras.keretek
        m["tuloldal_szint_dbfs"] = list(forras.szint_naplo)
        m["kimenet"] = kimenet.meres()
        if lehallgato is not None:
            m["lehallgato"] = lehallgato.meres()
        return m

    def lezaro() -> None:
        kimenet.zar()
        cso.zar()
        if lehallgato is not None:
            lehallgato.zar()

    return forras, kimenet, meres_fv, lezaro


# ══ a hamis tunnel ══════════════════════════════════════════════════════════════════════════════════════════════

def _vag_puffer(puffer: bytearray, maximum: int) -> int:
    """A tunnel `cap_buffer`-je: a puffer ELEJÉRŐL dob egész mintákat, hogy ne nőjön `maximum` fölé. → eldobott bájt."""
    if len(puffer) > maximum:
        tobb = len(puffer) - maximum
        tobb -= tobb % 2
        del puffer[:tobb]
        return tobb
    return 0


class HamisTunnel:
    """A signal-call-tunnel csöves oldalának utánzata, külön szálon, a `clock_loop` szerint: 10 ms-os óra; a túloldal
    hangja a lejátszási pufferbe (80 ms-os csúcs, a legrégebbi megy), onnan a socketbe, amennyit elvisz; a socketből
    minden a felvételi pufferbe (80 ms-os csúcs), abból tickenként 10 ms, csenddel pótolva. Lemaradáskor nincs
    felzárkózás (az óra újraindul), mint az eredetiben.

    A túloldal hangja: `hang` (PCM, egyszer, vagy `ismetel`), `generator(n)` (az n-edik 10 ms-os ablak, None = csend),
    vagy `visszhang_ms` (amit a kliens írt, annyi késéssel visszajön). Rögzít: `kimeno` (amit a túloldal mondott),
    `bejovo` (amit a túloldal hallott), `idok` (a tickek ideje), `kliens_irt` (a kliens nyers bájtjai) — a
    kapcsolódástól kezdve, tickenként egymáshoz igazítva."""

    def __init__(self, cim: str | None = None, *, hang: bytes | None = None,
                 generator: Callable[[int], bytes | None] | None = None, visszhang_ms: float | None = None,
                 ismetel: bool = False, kesleltetes_s: float = 0.0, vege_s: float | None = None,
                 elfogad_s: float = 0.0, puffer_ms: int = TUNNEL_PUFFER_MS):
        if cim is None:
            self._mappa = tempfile.mkdtemp(prefix="claus-tunnel-")
            cim = os.path.join(self._mappa, "cso.sock")
        else:
            self._mappa = None
        self.cim = str(cim)
        self.hang, self.generator, self.ismetel = hang, generator, ismetel
        self.visszhang_ms, self.kesleltetes_s, self.vege_s = visszhang_ms, kesleltetes_s, vege_s
        self.elfogad_s = elfogad_s          # a socket már él, de a hangeszköz (az óra) csak ennyi múlva fogad
        self.max_bajt = puffer_ms * BAJT_PER_MS
        self.kimeno, self.bejovo, self.kliens_irt = bytearray(), bytearray(), bytearray()
        self.idok: list[float] = []
        self.kapcsolodott: float | None = None
        self.bontott = self.kliens_bontott = False
        self.eldobott_ki_bajt = self.eldobott_be_bajt = 0
        self.csend_potlas = 0
        self.lemaradas = 0
        self.felvetel_max_bajt = 0
        self._allj = threading.Event()
        self._kesz = threading.Event()
        self._zar = threading.Lock()
        self._bont = False
        self._akadas_s = 0.0
        self._szal: threading.Thread | None = None
        self._vonal: deque[bytes] = deque()
        self._poz = 0
        self.hiba: str = ""

    # ── vezérlés ──
    @property
    def ut(self) -> str:
        """A socket útvonala (a mock szolgáltató és a `HangVeg.cim` ezt használja)."""
        return self.cim

    def indit_szal(self, varj: bool = True) -> "HamisTunnel":
        """Szinkron indítás: a szál elindul, és (késleltetés nélkül) megvárja, hogy a socket létezzen."""
        if self._szal is None:
            self._szal = threading.Thread(target=self._fut, name="hamis-tunnel", daemon=True)
            self._szal.start()
        if varj and not self.kesleltetes_s:
            self._kesz.wait(2.0)
        return self

    async def indit(self) -> "HamisTunnel":
        """Aszinkron indítás (a ciklust nem fogja meg): késleltetés nélkül megvárja a socketet (≤ 2 s)."""
        self.indit_szal(varj=False)
        if not self.kesleltetes_s:
            hatar = time.monotonic() + 2.0
            while not self._kesz.is_set() and not self.hiba and time.monotonic() < hatar:
                await asyncio.sleep(0.005)
        return self

    async def zar(self) -> None:
        await asyncio.to_thread(self.leallit)

    def bont(self) -> None:
        """A túloldal leteszi: a tunnel bezárja a kapcsolatot (a kliens EOF-ot lát), újat nem fogad."""
        self._bont = True

    def akadas(self, ms: float) -> None:
        """A tunnel szála ennyi időre megakad (a következő ticknél) — kényszerített alulfutás a kliensnél."""
        self._akadas_s = ms / 1000

    def leallit(self) -> None:
        """Szinkron leállítás (többször hívva is biztonságos): a szál áll, a socket és az ideiglenes mappa törlődik."""
        self._allj.set()
        if self._szal is not None:
            self._szal.join(timeout=2.0)
        try:
            os.unlink(self.cim)
        except OSError:
            pass
        if self._mappa:
            shutil.rmtree(self._mappa, ignore_errors=True)

    def __enter__(self) -> "HamisTunnel":
        return self.indit_szal()

    def __exit__(self, *exc) -> None:
        self.leallit()

    async def __aenter__(self) -> "HamisTunnel":
        return await self.indit()

    async def __aexit__(self, *exc) -> None:
        await self.zar()

    # ── a túloldal hangja ──
    def _forras_ablak(self, n: int) -> bytes:
        if self.visszhang_ms is not None:
            return self._vonal.popleft() if self._vonal else bytes(ABLAK_BAJT)
        if self.generator is not None:
            a = self.generator(n)
            a = bytes(a or b"")[:ABLAK_BAJT]
            return a + bytes(ABLAK_BAJT - len(a))
        if self.hang:
            if self.ismetel and self._poz >= len(self.hang):
                self._poz = 0
            a = self.hang[self._poz:self._poz + ABLAK_BAJT]
            self._poz += ABLAK_BAJT
            return a + bytes(ABLAK_BAJT - len(a))
        return bytes(ABLAK_BAJT)

    # ── a szál ──
    def _fut(self) -> None:
        if self.kesleltetes_s and self._allj.wait(self.kesleltetes_s):
            return
        try:
            os.unlink(self.cim)
        except OSError:
            pass
        ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            ls.bind(self.cim)
            ls.listen(1)
            ls.setblocking(False)
        except OSError as e:
            self.hiba = f"bind: {e}"
            ls.close()
            return
        self._kesz.set()
        kotve = time.monotonic()
        peer: socket.socket | None = None
        lejatszas, felvetel = bytearray(), bytearray()
        kov = time.monotonic()
        n = 0
        try:
            while not self._allj.is_set():
                kov += ABLAK_S
                if self._akadas_s:
                    s, self._akadas_s = self._akadas_s, 0.0
                    time.sleep(s)
                if (peer is None and not self._bont and self.kapcsolodott is None
                        and time.monotonic() - kotve >= self.elfogad_s):
                    try:
                        peer, _ = ls.accept()
                        peer.setblocking(False)
                        lejatszas.clear()
                        felvetel.clear()
                        self.kapcsolodott, n = time.monotonic(), 0
                        if self.visszhang_ms is not None:
                            self._vonal = deque(bytes(ABLAK_BAJT) for _ in range(int(round(self.visszhang_ms / ABLAK_MS))))
                    except BlockingIOError:
                        pass
                if peer is not None and self.vege_s is not None and time.monotonic() - self.kapcsolodott >= self.vege_s:
                    self._bont = True
                if peer is not None and self._bont:
                    peer.close()
                    peer, self.bontott = None, True
                if peer is not None:
                    # lejátszás: a túloldal 10 ms-a → puffer (80 ms-os csúcs) → amennyit a socket elvisz
                    ablak = self._forras_ablak(n)
                    with self._zar:
                        self.kimeno += ablak
                    lejatszas += ablak
                    self.eldobott_ki_bajt += _vag_puffer(lejatszas, self.max_bajt)
                    try:
                        while lejatszas:
                            k = peer.send(lejatszas)
                            if k <= 0:
                                break
                            del lejatszas[:k]
                    except BlockingIOError:
                        pass
                    except OSError:
                        peer.close()
                        peer, self.kliens_bontott = None, True
                if peer is not None:
                    # felvétel: minden, ami a socketben van → puffer (80 ms-os csúcs)
                    try:
                        while True:
                            d = peer.recv(4096)
                            if not d:
                                peer.close()
                                peer, self.kliens_bontott = None, True
                                break
                            with self._zar:
                                self.kliens_irt += d
                            felvetel += d
                            self.eldobott_be_bajt += _vag_puffer(felvetel, self.max_bajt)
                    except BlockingIOError:
                        pass
                    except OSError:
                        peer.close()
                        peer, self.kliens_bontott = None, True
                if peer is not None:
                    self.felvetel_max_bajt = max(self.felvetel_max_bajt, len(felvetel))
                    van = min(len(felvetel) // 2, ABLAK_MINTA) * 2
                    ablak = bytes(felvetel[:van]) + bytes(ABLAK_BAJT - van)
                    del felvetel[:van]
                    if van < ABLAK_BAJT:
                        self.csend_potlas += 1
                    with self._zar:
                        self.bejovo += ablak
                        self.idok.append(time.monotonic())
                    if self.visszhang_ms is not None:
                        self._vonal.append(ablak)
                    n += 1
                most = time.monotonic()
                if kov > most:
                    time.sleep(kov - most)
                else:
                    kov = most
                    self.lemaradas += 1
        finally:
            if peer is not None:
                peer.close()
            ls.close()

    # ── kiértékelés ──
    def pillanatkep(self) -> tuple[np.ndarray, np.ndarray, list[float]]:
        """(kimeno, bejovo, idok) másolata: int16 tömbök a kapcsolódástól, tickenként igazítva."""
        with self._zar:
            return (np.frombuffer(bytes(self.kimeno), dtype="<i2").copy(),
                    np.frombuffer(bytes(self.bejovo), dtype="<i2").copy(), list(self.idok))

    def meres(self) -> dict:
        return {"kapcsolodott": self.kapcsolodott is not None, "tickek": len(self.idok),
                "eldobott_ki_ms": round(_ms(self.eldobott_ki_bajt), 1),
                "eldobott_be_ms": round(_ms(self.eldobott_be_bajt), 1),
                "felvetel_max_ms": round(_ms(self.felvetel_max_bajt), 1),
                "csend_potlas": self.csend_potlas, "lemaradas": self.lemaradas,
                "bontott": self.bontott, "kliens_bontott": self.kliens_bontott, "hiba": self.hiba}


# ══ hangpróba ═══════════════════════════════════════════════════════════════════════════════════════════════════

def probajel(jel: str = "impulzus", hz: int = HZ) -> np.ndarray:
    """A mérőjel: „impulzus” = 30 ms-os csipogás (300→6000 Hz, Hann-ablak; éles korrelációs csúcs),
    „szinusz” = 100 ms-os 1 kHz-es csomag (Hann-ablakkal)."""
    if jel == "impulzus":
        t = np.arange(int(hz * 0.030)) / hz
        x = sps.chirp(t, 300, t[-1], 6000) * np.hanning(t.size) * 12000
    elif jel == "szinusz":
        t = np.arange(int(hz * 0.100)) / hz
        x = np.sin(2 * np.pi * 1000 * t) * np.hanning(t.size) * 10000
    else:
        raise ValueError("jel: impulzus | szinusz")
    return np.rint(x).astype(np.int16)


def _megkeres(felvett: np.ndarray, minta: np.ndarray) -> tuple[int, float]:
    """A minta helye a felvételben (keresztkorreláció) és az épség (normált korreláció, 0–1)."""
    if felvett.size < minta.size or not minta.any():
        return -1, 0.0
    f, m = felvett.astype(np.float64), minta.astype(np.float64)
    korr = sps.correlate(f, m, mode="valid", method="fft")
    i = int(np.argmax(korr))
    szakasz = f[i:i + m.size]
    nev = float(np.linalg.norm(m) * np.linalg.norm(szakasz))
    return i, (float(korr[i]) / nev if nev > 0 else 0.0)


class _Hurok:
    """A hangpróba „ügynöke”: a forrás 24 kHz-es kereteit azonnal visszaadja a kimenetnek (a Hivas helyett)."""

    def __init__(self, ora: Ora, b: Beallitas, kimenet: SocketKimenet):
        self.ora, self.b, self.kimenet = ora, b, kimenet
        self.vege = asyncio.Event()
        self.vege_ok = ""
        self.atenged = True
        self.keretek: list[int] = []

    def befejez(self, ok: str) -> None:
        if not self.vege.is_set():
            self.vege_ok = ok
            self.vege.set()

    async def hang_be(self, keret: bytes, *, veg: float) -> None:
        self.keretek.append(len(keret))
        if self.atenged:
            self.kimenet.fogad("hurok", keret)


async def hangproba(*, jel: str = "impulzus", max_elony_ms: float = ELONY_MS, kuszob: float = 300.0) -> dict:
    """Önálló mérés a hamis tunnelen, valós időben (~2 mp), hálózat és hívás nélkül.

    1. A túloldal 300 ms-nál egy mérőjelet mond; a lánc: cső → `SocketForras` (48→24) → visszahurkolás →
       `SocketKimenet` (24→48, ütemezve) → cső → a túloldal hallja. Körút-késés = a jel helye a hallottban mínusz a
       kimondottban; épség = normált keresztkorreláció.
    2. Közbevágás: 1 mp 1 kHz-es hang az ügynök oldaláról, 350 ms után `torol()`: hány ms múlva szűnik meg a csőben.
    A WebRTC, a hálózat és a túloldali készülék késése NINCS benne (az csak valódi hívással mérhető)."""
    minta = probajel(jel)
    jel_kezd = 30 * ABLAK_MINTA                                             # 300 ms
    tuloldal = np.zeros(HZ, dtype=np.int16)
    tuloldal[jel_kezd:jel_kezd + minta.size] = minta
    tunnel = await HamisTunnel(hang=tuloldal.tobytes()).indit()
    cso = PipeHang()
    ora, b = Ora(), Beallitas()
    kimenet = SocketKimenet(cso, ora, b, max_elony_ms=max_elony_ms)
    hurok = _Hurok(ora, b, kimenet)
    forras = SocketForras(cso)
    eredmeny: dict = {"rendben": False, "jel": jel, "max_elony_ms": max_elony_ms,
                      "megjegyzes": "hamis tunnel, valós időben; a WebRTC, a hálózat és a túloldal késése nincs benne"}
    t_torol = None
    lejatszva = None
    feladat = None
    try:
        await cso.nyit(tunnel.cim, 3.0)
        await kimenet.indit()
        feladat = asyncio.ensure_future(forras.fut(hurok))
        await asyncio.sleep(0.9)
        hurok.atenged = False                                           # vége a körútnak: a hurok elnémul
        await asyncio.sleep(0.15)
        t = np.arange(b.hz) / b.hz
        szinusz = np.rint(np.sin(2 * np.pi * 1000 * t) * 8000).astype("<i2").tobytes()
        kimenet.fogad("proba_szinusz", szinusz)
        await asyncio.sleep(0.35)
        t_torol = time.monotonic()
        lejatszva = kimenet.torol()
        await asyncio.sleep(0.25)
        hurok.befejez("a próba vége")
    except HangHiba as e:
        eredmeny["hiba"] = str(e)
    finally:
        if feladat is not None:
            feladat.cancel()
            await asyncio.gather(feladat, return_exceptions=True)
        kimenet.zar()
        cso.zar()
        await tunnel.zar()
    kimeno, bejovo, idok = tunnel.pillanatkep()
    eredmeny.update({"cso": cso.meres(), "kimenet": kimenet.meres(), "tunnel": tunnel.meres(),
                     "atmintazo_keses_ms": round(Atmintazo(HZ, b.hz).keses_ms + Atmintazo(b.hz, HZ).keses_ms, 2)})
    if t_torol is None or not idok:
        return eredmeny
    # 1. körút: a jel a hallott hangban (a hurok elnémítása előtti szakaszban)
    hatar = next((i for i, t in enumerate(idok) if t >= t_torol - 0.5), len(idok)) * ABLAK_MINTA
    poz, epseg = _megkeres(bejovo[:hatar], minta)
    korut = (poz - jel_kezd) / HZ * 1000 if poz >= 0 else None
    # 2. közbevágás: az utolsó hangos ablak vége a torol() után
    ablakok = bejovo[:len(idok) * ABLAK_MINTA].reshape(-1, ABLAK_MINTA)
    hangos = [j for j in range(len(ablakok)) if idok[j] >= t_torol - 0.4 and _rms(ablakok[j]) > kuszob]
    utolso = max(hangos) if hangos else None
    kozbevagas = max(0.0, (idok[utolso] + ABLAK_S - t_torol) * 1000) if utolso is not None else None
    elhangzott = sum(1 for j in hangos if idok[j] < t_torol) * ABLAK_MS
    ch, kh = eredmeny["cso"], eredmeny["kimenet"]
    eredmeny.update({
        "korut_ms": None if korut is None else round(korut, 1), "epseg": round(epseg, 4),
        "kozbevagas_ms": None if kozbevagas is None else round(kozbevagas, 1),
        "torol_lejatszva_ms": lejatszva, "mert_elhangzott_ms": elhangzott,
        "alulfutas": {"cso": ch["alulfutas"], "kimenet": kh["alulfutas"], "tunnel_lemaradas": tunnel.lemaradas},
        "eldobott": {"cso_be": ch["eldobott_be"], "cso_ki": ch["eldobott_ki"],
                     "tunnel_be_ms": eredmeny["tunnel"]["eldobott_be_ms"],
                     "tunnel_ki_ms": eredmeny["tunnel"]["eldobott_ki_ms"]},
    })
    eredmeny["rendben"] = (korut is not None and epseg > 0.95 and kozbevagas is not None
                           and kozbevagas <= max_elony_ms + 3 * ABLAK_MS
                           and eredmeny["tunnel"]["eldobott_be_ms"] == 0 and ch["eldobott_be"] == 0)
    return eredmeny


# ══ PipeWire-diagnosztika ═══════════════════════════════════════════════════════════════════════════════════════

def _pw_dump(ido_s: float = 5.0) -> list[dict]:
    if shutil.which("pw-dump") is None:
        raise NincsPipeWire(f"{PW_NINCS} (a pw-dump nincs telepítve)")
    try:
        r = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=ido_s)
    except subprocess.TimeoutExpired:
        raise NincsPipeWire(f"{PW_NINCS} (a pw-dump {ido_s:.0f} mp alatt nem válaszolt)") from None
    except OSError as e:
        raise NincsPipeWire(f"{PW_NINCS} ({e})") from None
    if r.returncode != 0 or not r.stdout.strip():
        ok = (r.stderr or "").strip().splitlines()
        raise NincsPipeWire(f"{PW_NINCS} ({ok[-1] if ok else f'a pw-dump kilépési kódja {r.returncode}'})")
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise NincsPipeWire(f"{PW_NINCS} (a pw-dump kimenete nem JSON)") from None


def pipewire_elerheto() -> bool:
    try:
        _pw_dump(3.0)
        return True
    except NincsPipeWire:
        return False


def _props(o: dict) -> dict:
    return (o.get("info") or {}).get("props") or {}


def _csomopontok(dump: list[dict]) -> dict[str, dict]:
    """node.name → {id, serial, osztaly, leiras, allapot} minden csomópontra."""
    ki = {}
    for o in dump:
        if o.get("type") != "PipeWire:Interface:Node":
            continue
        p = _props(o)
        nev = p.get("node.name")
        if nev:
            ki[nev] = {"id": o.get("id"), "serial": p.get("object.serial"), "osztaly": p.get("media.class", ""),
                       "leiras": p.get("node.description") or p.get("node.nick") or "",
                       "allapot": (o.get("info") or {}).get("state")}
    return ki


def _kapcsolatok(dump: list[dict]) -> list[tuple[int, int]]:
    return [((o.get("info") or {}).get("output-node-id"), (o.get("info") or {}).get("input-node-id"))
            for o in dump if o.get("type") == "PipeWire:Interface:Link"]


def _meta_nev(ertek) -> str | None:
    if isinstance(ertek, str):
        try:
            ertek = json.loads(ertek)
        except ValueError:
            return ertek or None
    return ertek.get("name") if isinstance(ertek, dict) else None


def alapertelmezettek(dump: list[dict] | None = None) -> dict:
    """Az alapértelmezett kimenet és bemenet (a `default` metaadatból; a „beallitott” a felhasználó választása)."""
    dump = _pw_dump() if dump is None else dump
    meta: dict = {}
    for o in dump:
        if o.get("type") == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
            meta = {m.get("key"): _meta_nev(m.get("value")) for m in o.get("metadata") or []}
    return {"kimenet": meta.get("default.audio.sink"), "bemenet": meta.get("default.audio.source"),
            "kimenet_beallitott": meta.get("default.configured.audio.sink"),
            "bemenet_beallitott": meta.get("default.configured.audio.source")}


HANG_OSZTALYOK = ("Audio/Sink", "Audio/Source", "Audio/Source/Virtual", "Audio/Duplex")


def eszkozok(dump: list[dict] | None = None) -> list[dict]:
    """A hang-csomópontok a `pw-dump`-ból: név, leírás, osztály, állapot, és hogy alapértelmezett-e.
    PipeWire nélkül `NincsPipeWire` („nincs PipeWire-munkamenet …”)."""
    dump = _pw_dump() if dump is None else dump
    alap = alapertelmezettek(dump)
    ki = []
    for nev, c in _csomopontok(dump).items():
        if c["osztaly"] not in HANG_OSZTALYOK:
            continue
        ki.append({"id": c["id"], "nev": nev, "leiras": c["leiras"], "osztaly": c["osztaly"], "allapot": c["allapot"],
                   "alapertelmezett": nev in (alap["kimenet"], alap["bemenet"])})
    return sorted(ki, key=lambda e: (e["osztaly"], not e["alapertelmezett"], e["nev"]))


def _wav_fejlec(hz: int = HZ, csatorna: int = 1) -> bytes:
    """WAV-fejléc „végtelen” adathosszal: a `pw-play` a szabványos bemenetről csak fejléccel olvas (nincs nyers mód)."""
    return (b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, csatorna, hz, hz * 2 * csatorna, 2 * csatorna, 16)
            + b"data" + struct.pack("<I", 0xFFFFFFFF - 44))


def _cso_toltottseg(fd: int) -> int:
    """Ennyi bájt ül egy csőben, amit a másik oldal még nem olvasott ki (Linux: FIONREAD az író végen is)."""
    a = array.array("i", [0])
    try:
        fcntl.ioctl(fd, termios.FIONREAD, a)
    except OSError:
        return 0
    return a[0]


def _leallit(p: subprocess.Popen | None, ido_s: float = 2.0) -> None:
    if p is None or p.poll() is not None:
        return
    p.terminate()
    try:
        p.wait(timeout=ido_s)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(timeout=ido_s)


def _pipewire_proba(ido_s: float, jel: str) -> dict:
    eredmeny: dict = {"rendben": False, "hiba": "", "keses_ms": None, "epseg": None, "csomopontok_eltuntek": None,
                      "alapertelmezett_valtozatlan": None, "elotte": None, "utana": None,
                      "megjegyzes": "ideiglenes néma pw-loopback (Audio/Sink → Audio/Source), pw-play → pw-record; "
                                    "a késés a pw-play bemenetétől a pw-record kimenetéig"}
    try:
        d0 = _pw_dump()
    except NincsPipeWire as e:
        eredmeny["hiba"] = str(e)
        return eredmeny
    hianyzo = [p for p in ("pw-loopback", "pw-play", "pw-record") if shutil.which(p) is None]
    if hianyzo:
        eredmeny["hiba"] = f"hiányzó PipeWire-eszköz: {', '.join(hianyzo)}"
        return eredmeny
    elotte = alapertelmezettek(d0)
    eredmeny["elotte"] = elotte
    azon = f"claus_hangproba_{os.getpid()}_{secrets.token_hex(3)}"
    be_nev, ki_nev, jatszo_nev, felvevo_nev = (f"{azon}_be", f"{azon}_ki", f"{azon}_jatszo", f"{azon}_felvevo")
    minta = probajel(jel) // 4                                  # halk (−20 dBFS körül): néma csomóponton megy úgyis
    lb = rec = play = None
    olvaso_kesz = threading.Event()
    darabok: list[tuple[float, int]] = []                       # (érkezés, összes bájt utána)
    felvett = bytearray()
    iro_allj = threading.Event()
    kitores: dict = {}
    hatar = time.monotonic() + ido_s
    try:
        prop = "priority.session=0 priority.driver=0"
        lb = subprocess.Popen(
            ["pw-loopback", "-n", azon, "-c", "1", "-m", "[ MONO ]",
             "--capture-props", f"media.class=Audio/Sink node.name={be_nev} node.description={be_nev} {prop}",
             "--playback-props", f"media.class=Audio/Source node.name={ki_nev} node.description={ki_nev} {prop}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        csom: dict = {}
        letrejon = min(hatar, time.monotonic() + 3.0)
        while time.monotonic() < letrejon:
            csom = _csomopontok(_pw_dump())
            if be_nev in csom and ki_nev in csom:
                break
            time.sleep(0.05)
        if be_nev not in csom or ki_nev not in csom:
            eredmeny["hiba"] = "az ideiglenes csomópont nem jött létre (pw-loopback)"
            return eredmeny
        rec = subprocess.Popen(
            ["pw-record", "--target", ki_nev, "--rate", str(HZ), "--channels", "1", "--format", "s16",
             "--latency", "20ms", "-P", f"{{ node.name = {felvevo_nev} node.dont-reconnect = true }}", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

        def olvas() -> None:
            fd = rec.stdout.fileno()
            while True:
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    break
                if not d:
                    break
                felvett.extend(d)
                darabok.append((time.monotonic(), len(felvett)))
            olvaso_kesz.set()

        threading.Thread(target=olvas, daemon=True).start()
        play = subprocess.Popen(
            ["pw-play", "--target", be_nev, "--rate", str(HZ), "--channels", "1", "--format", "s16",
             "--latency", "20ms", "-P", f"{{ node.name = {jatszo_nev} node.dont-reconnect = true }}", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        fd = play.stdin.fileno()
        os.write(fd, _wav_fejlec())
        jel_bajt = bytearray()
        jel_kerve = threading.Event()
        cso_max = 40 * BAJT_PER_MS                              # a csőben legfeljebb 40 ms várakozik

        def ir() -> None:
            """A pw-play bemenete: csend, amíg a mérőjel nem kell; a cső töltöttsége ≤ 40 ms (a pw-play húzza)."""
            try:
                while not iro_allj.is_set():
                    if _cso_toltottseg(fd) >= cso_max:
                        time.sleep(0.002)
                        continue
                    if jel_kerve.is_set() and "t" not in kitores:
                        kitores["elotte_bajt"] = _cso_toltottseg(fd)
                        kitores["t"] = time.monotonic()
                        os.write(fd, bytes(jel_bajt))
                        continue
                    os.write(fd, bytes(ABLAK_BAJT))
            except OSError:
                pass

        threading.Thread(target=ir, daemon=True).start()
        # BIZTONSÁG: mérőjel csak akkor megy, ha a lejátszó KIZÁRÓLAG a próba-csomópontba, a próba-forrás pedig
        # KIZÁRÓLAG a felvevőbe kapcsolódott (különben csend ment, és leállunk) — hallható hang nem szólhat.
        rendben_kotes = False
        while time.monotonic() < hatar - 1.0:
            d = _pw_dump()
            c = _csomopontok(d)
            if jatszo_nev in c and felvevo_nev in c:
                kot = _kapcsolatok(d)
                j_id, f_id = c[jatszo_nev]["id"], c[felvevo_nev]["id"]
                be_id, ki_id = c[be_nev]["id"], c[ki_nev]["id"]
                j_ki = {b for a, b in kot if a == j_id}
                k_ki = {b for a, b in kot if a == ki_id}
                if j_ki and j_ki == {be_id} and k_ki == {f_id} and alapertelmezettek(d) == elotte:
                    rendben_kotes = True
                    break
                if (j_ki - {be_id}) or (k_ki - {f_id}):
                    break
            time.sleep(0.05)
        if not rendben_kotes:
            eredmeny["hiba"] = ("a próba-lejátszó nem (csak) a próba-csomópontra kapcsolódott, vagy megváltozott az "
                                "alapértelmezett eszköz: leállítva, mérőjel nem ment (csak csend)")
            return eredmeny
        time.sleep(0.3)
        jel_bajt += minta.astype("<i2").tobytes()
        felvett_elotte = len(felvett)
        jel_kerve.set()
        while "t" not in kitores and time.monotonic() < hatar:
            time.sleep(0.005)
        time.sleep(0.5)
        iro_allj.set()
        _leallit(play)
        play = None
        _leallit(rec)
        rec = None
        olvaso_kesz.wait(2.0)
        if "t" not in kitores:
            eredmeny["hiba"] = "a mérőjel nem ment ki időben"
            return eredmeny
        f = np.frombuffer(bytes(felvett[:len(felvett) // 2 * 2]), dtype="<i2")
        kezd = felvett_elotte // 2
        poz, epseg = _megkeres(f[kezd:], minta)
        if poz < 0 or epseg < 0.5:
            eredmeny.update({"hiba": "a mérőjel nem jött vissza a próba-csomóponton", "epseg": round(epseg, 4)})
            return eredmeny
        minta_poz = kezd + poz                                  # mintaindex a felvett folyamban
        bajt_poz = minta_poz * 2
        t_erk, vege_bajt = next(((t, b) for t, b in darabok if b > bajt_poz), darabok[-1])
        t_hallott = t_erk - (vege_bajt - bajt_poz) / 2 / HZ
        t_bemenet = kitores["t"] + kitores["elotte_bajt"] / 2 / HZ        # a jel a pw-play bemenetén
        eredmeny.update({"keses_ms": round((t_hallott - t_bemenet) * 1000, 1), "epseg": round(epseg, 4),
                         "cso_varakozas_ms": round(_ms(kitores["elotte_bajt"]), 1)})
        eredmeny["rendben"] = True
        return eredmeny
    finally:
        iro_allj.set()
        for p in (play, rec, lb):
            _leallit(p)
        eltuntek = False
        utana = None
        for _ in range(60):
            try:
                d = _pw_dump()
            except NincsPipeWire:
                break
            if not any(n.startswith(azon) for n in _csomopontok(d)):
                eltuntek, utana = True, alapertelmezettek(d)
                break
            time.sleep(0.05)
        eredmeny["csomopontok_eltuntek"] = eltuntek
        eredmeny["utana"] = utana
        eredmeny["alapertelmezett_valtozatlan"] = utana == elotte
        if eredmeny["rendben"] and not (eltuntek and utana == elotte):
            eredmeny["rendben"] = False
            eredmeny["hiba"] = "a próba után maradt ideiglenes csomópont, vagy változott az alapértelmezett eszköz"


async def pipewire_proba(*, ido_s: float = 10.0, jel: str = "impulzus") -> dict:
    """PipeWire-próba: ideiglenes, NÉMA virtuális kábel (`pw-loopback`: Audio/Sink → Audio/Source, alacsony
    prioritással), rajta át egy halk mérőjel `pw-play`-jel, vissza `pw-record`-dal; mért késés és épség. A végén
    igazolja, hogy nem maradt ideiglenes csomópont, és hogy az alapértelmezett be- és kimenet ugyanaz, mint előtte
    (ugyanazzal a lekérdezéssel). Az alapértelmezett eszközt nem állítja; mérőjel csak ellenőrzött bekötés után megy.
    PipeWire nélkül: {"rendben": False, "hiba": "nincs PipeWire-munkamenet …"} — nem kivétel."""
    return await asyncio.to_thread(_pipewire_proba, ido_s, jel)


# ══ lehallgató ══════════════════════════════════════════════════════════════════════════════════════════════════

class Lehallgato:
    """(Alapból KI — csak a Kommandant kérésére.) A hívás mindkét irányát összekeverve a gép alapértelmezett
    kimenetére játssza (`pw-play`, s16le 48 kHz a szabványos bemeneten, WAV-fejléccel), hogy élőben hallja.

    Az óra a túloldal 10 ms-os ablaka: minden ablakhoz hozzákeveri a közben kiírt ügynök-hangot. Az írás külön szálon
    megy; ha a sor betelik, az ablak ELDOBÓDIK (és számolódik) — a hívás menetét soha nem akasztja meg. A hívás végén
    (`zar()`), vagy ha a lejátszó leáll, magától megszűnik."""

    ALAP_PARANCS = ["pw-play", "--rate", str(HZ), "--channels", "1", "--format", "s16", "--latency", "60ms",
                    "-P", "{ node.name = claus_lehallgato node.description = Claus-lehallgato }", "-"]

    def __init__(self, *, parancs: list[str] | None = None, sor_meret: int = 25, fejlec: bool = True,
                 max_ugynok_ms: int = 200):
        self.parancs = list(parancs or self.ALAP_PARANCS)
        self.fejlec = fejlec
        self._sor: queue.Queue = queue.Queue(maxsize=sor_meret)
        self._ugynok = bytearray()
        self._max_ugynok = max_ugynok_ms * BAJT_PER_MS
        self.p: subprocess.Popen | None = None
        self._szal: threading.Thread | None = None
        self.aktiv = False
        self._zarva = False
        self.leallt_ok = ""
        self.lejatszott = self.eldobott = self.eldobott_ugynok_ms = 0

    def indit(self) -> bool:
        try:
            self.p = subprocess.Popen(self.parancs, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
        except OSError as e:
            self.leallt_ok = f"a lejátszó nem indult: {e}"
            return False
        self.aktiv = True
        self._szal = threading.Thread(target=self._iro, name="lehallgato", daemon=True)
        self._szal.start()
        return True

    def _iro(self) -> None:
        try:
            if self.fejlec:
                self.p.stdin.write(_wav_fejlec())
                self.p.stdin.flush()
            while True:
                d = self._sor.get()
                if d is None:
                    break
                self.p.stdin.write(d)
                self.p.stdin.flush()
                self.lejatszott += 1
        except (BrokenPipeError, OSError, ValueError):
            if self.aktiv:
                self.leallt_ok = "a lejátszó leállt"
        finally:
            self.aktiv = False
            try:
                self.p.stdin.close()
            except (OSError, ValueError):
                pass

    def tuloldal(self, ablak: bytes) -> None:
        """A túloldal 10 ms-a (a csőből): az óra. Hozzákeveri a várakozó ügynök-hangot, és sorba teszi."""
        if not self.aktiv:
            return
        if self.p is not None and self.p.poll() is not None:
            self.aktiv = False
            self.leallt_ok = self.leallt_ok or "a lejátszó leállt"
            return
        n = len(ablak)
        ug = bytes(self._ugynok[:n])
        del self._ugynok[:n]
        x = np.frombuffer(ablak, dtype="<i2").astype(np.int32)
        if ug:
            u = np.frombuffer(ug + bytes(n - len(ug)), dtype="<i2").astype(np.int32)
            x = x + u
        try:
            self._sor.put_nowait(np.clip(x, -32768, 32767).astype("<i2").tobytes())
        except queue.Full:
            self.eldobott += 1

    def ugynok(self, keret: bytes) -> None:
        """Az ügynök csőbe írt 10 ms-a: a következő túloldali ablakokhoz keveredik."""
        if not self.aktiv:
            return
        self._ugynok += keret
        if len(self._ugynok) > self._max_ugynok:
            tobb = (len(self._ugynok) - self._max_ugynok) // 2 * 2
            del self._ugynok[:tobb]
            self.eldobott_ugynok_ms += int(_ms(tobb))

    def zar(self, *, var: bool = False) -> None:
        """Leállítás. Alapból nem vár (a lebontás háttérszálon megy: a hívás végét sem akasztja meg)."""
        if self.p is None or self._zarva:
            return
        self._zarva = True
        self.aktiv = False
        try:
            self._sor.put_nowait(None)
        except queue.Full:
            pass
        lebont = threading.Thread(target=self._lebont, name="lehallgato-zar", daemon=True)
        lebont.start()
        if var:
            lebont.join(timeout=3.0)

    def _lebont(self) -> None:
        if self._szal is not None:
            self._szal.join(timeout=0.5)
        if self._szal is None or not self._szal.is_alive():     # a bemenete lezárult: kijátssza a maradékot, kilép
            try:
                self.p.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        _leallit(self.p, 1.0)                                   # ha nem olvasott (beragadt), itt áll le
        if self._szal is not None:
            self._szal.join(timeout=1.0)

    def meres(self) -> dict:
        return {"aktiv": self.aktiv, "lejatszott": self.lejatszott, "eldobott": self.eldobott,
                "eldobott_ugynok_ms": self.eldobott_ugynok_ms, "leallt_ok": self.leallt_ok}
