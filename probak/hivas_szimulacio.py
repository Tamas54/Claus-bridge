"""BESZÉLGETÉS-SZIMULÁTOR (2026-12-03): a hangügynök egy MÁSIK Realtime-munkamenettel beszél, amely a hívott felet
játssza; utána a kód mér, Claude értékel. Telefonhívás NINCS: a Signal helyén a mock szolgáltató, a tunnel helyén a
`HamisTunnel`, amelynek a túloldalán a szimulált hívott fél hallgat és beszél.

MIÉRT (12-03, négy élő Signal-hívás a Kommandant barátjával): „nem reagált arra, amit mondtam”, „nem érzékelte, mikor
szólok közbe”, „teljesen mechanikus volt”, „ilyet nem kérdezett” (a kérdés egy hosszabb megszólalás közepén volt, utána
még két mondat jött). A Kommandant: „A lényeg, hogy az asszisztens legyen jó.” Ez a szimulátor telefon nélkül, mérhetően
mutatja, hol nem az.

FELÉPÍTÉS
  Szemely        a szerep szövegfájlból (`probak/szimulacio_szemelyek/<nev>.txt`): [szerep] [felvesz] [kozbeszolas]
                 [kalandozas] [sietes] [bucsu] szakaszok, és a [beallitas] (hang, beszédvég, időzítések)
  KimenoSor      a hívott fél hangja a tunnel szálának: 10 ms-os keretek; itemenként méri, mikor és mennyi szólt
  TulOldal       a második Realtime-munkamenet (férfihang). Server VAD-dal hallja az ügynököt (48 → 24 kHz). A szerver
                 magától nem válaszol és nem hallgattatja el (create_response és interrupt_response KI): a kód kér
                 választ a beszédvég után, a kód hallgattatja el, ha az ügynök belekezd. A közbeszólást (az ügynök túl
                 sokáig beszél), a kalandozást, a sietést és a búcsút a kód időzíti; a többi a szerep dolga.
  HidTunnel      `HamisTunnel`, amelynek a túloldala a TulOldal: amit az ügynök a csőbe ír, azt a TulOldal hallja; amit a
                 TulOldal mond, az valós időben, 10 ms-os keretekben megy vissza az ügynökhöz
  futas()        `Kezelo` + `MockSzolgaltato` (a `tunnel_gyar` a híd); időkorlát és KÖZÖS költési határ (ügynök + hívott fél)
  meres()        determinisztikus mérés: válaszkésés a vonalon, „a kérdés nem az utolsó mondat”, mondat- és szószám,
                 közbevágás (elhallgatott-e az ügynök), belevágás, válasz nélkül maradt megszólalás, csend-rákérdezés,
                 a hívás vége (ki tette le, volt-e búcsú)
  ertekel()      Claude (`llm_kapu.strukturalt`, Opus 5.5): a cél számozott pontjai egyenként — elhangzott-e (idézettel),
                 és reagált-e az ügynök a hívott fél konkrét mondataira (1–5, indoklással); az idézeteket a kód ellenőrzi
  jelentés       JSON + rövid Markdown: `probak/szimulacio_eredmeny/<időbélyeg>/<futás>/` (700/600, gitignore)

PARANCS (a repó gyökeréből, a Bridge venv-jével)
  python -m probak.hivas_szimulacio --cel-fajl F [--szemely pelda] [--max-perc 4] [--max-usd 1.5] [--futas N]
         [--max-usd-osszes X] [--megbizo Név] [--megszolitas Becenév] [--magaz] [--nincs-ertekelo] [--szaraz]
  --max-usd:   EGY beszélgetés határa, a két Realtime-munkamenet együtt (az értékelő külön, ~0,1 USD)
  --szaraz:    mindkét oldal hamis beszédszerver (hangjellel), kulcs és költség nélkül — a szimulátor önellenőrzése

SZABÁLYOK: Signal-hívás SOHA (csak a mock szolgáltató); hang nem marad (a mérés a memóriában fut); a kulcs nem íródik ki;
az eredmény helyi és privát (benne van a cél szövege).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import signal
import statistics
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hanghivas.__main__ import konf_betolt  # noqa: E402
from hanghivas.allapot import Allapot  # noqa: E402
from hanghivas.hang import ABLAK_BAJT, ABLAK_MINTA, BAJT_PER_MS, HZ, Atmintazo, HamisTunnel  # noqa: E402
from hanghivas.kezelo import Kezelo, KezeloBeallitas  # noqa: E402
from hanghivas.szolgaltatok.mock import Forgatokonyv, MockSzolgaltato  # noqa: E402
from hanghivas.ugynok import Cel, Ugynok, UgynokBeallitas, openai_kapcsolat  # noqa: E402
from probak import elo_hivas_realtime as er  # noqa: E402

GYOKER = Path(__file__).resolve().parent
SZEMELYEK = GYOKER / "szimulacio_szemelyek"
EREDMENY = GYOKER / "szimulacio_eredmeny"
TUL_HZ = 24000                              # a Realtime-munkamenet hangja (PCM16, mono)
TUL_KERET = 20 * TUL_HZ * 2 // 1000         # 20 ms a szervernek (960 bájt)
KITALALT_SZAM = "+99000000000"              # a mock kontaktja: kitalált szám, hívás nem megy sehova
MEGBIZO_ALAP = "Teszt Elek"                # kitalált megbízó, ha sem --megbizo, sem HANGHIVAS_MEGBIZO nincs
ENGEDELY = "a Kommandant kérése (12-03): beszélgetés-szimuláció, valódi hívás nélkül (mock szolgáltató)"
ERTEKELO_CEL = "hivas_szimulacio/ertekelo"
ERTEKELO_TARTALEK_USD = 0.25                # az összes futás határából ennyit hagyunk egy értékelésre
KOZBEVAGAS_LEALL_S = 1.5                    # a közbevágás után ennyin belül kell elhallgatnia az ügynöknek
HANG_KUSZOB = 200.0                         # a vonal hangjának beszéd-küszöbe (RMS, 10 ms-os ablak)
SZAKASZ_OSSZEVON_S = 0.5                    # ennél rövidebb szünet ugyanazon a megszólaláson belül van

LETESZ_TUL = {"type": "function", "name": "letesz",
              "description": "Leteszed a telefont. Csak azután hívd meg, hogy elköszöntetek.",
              "parameters": {"type": "object", "properties": {}, "required": []}}


# ══ a szerep ════════════════════════════════════════════════════════════════════════════════════════════════════

SZOVEG_SZAKASZOK = ("szerep", "felvesz", "kozbeszolas", "kalandozas", "sietes", "bucsu")


@dataclass
class Szemely:
    nev: str = "Peti"
    szerep: str = ""
    felvesz: str = ""
    kozbeszolas: str = ""
    kalandozas: str = ""
    sietes: str = ""
    bucsu: str = ""
    hang: str = "ash"                       # férfihang; a `cedar` az ügynöké
    modell: str = er.MODELL
    csend_ms: int = 600
    vad_kuszob: float | None = None
    felvesz_s: float = 0.8
    kozbeszol_s: float = 10.0
    kozbeszol_kezdes_s: float = 15.0
    max_kozbeszolas: int = 1
    kalandozas_fordulo: int = 4
    siet_s: float = 170.0
    bucsu_s: float = 215.0
    letesz_var_s: float = 4.0
    letesz_min_s: float = 20.0

    def kitolt(self, megbizo: str) -> "Szemely":
        """A `{megbizo}` helyére a hívó neve (a célból)."""
        return Szemely(**{f.name: (getattr(self, f.name).replace("{megbizo}", megbizo)
                                   if f.name in SZOVEG_SZAKASZOK else getattr(self, f.name)) for f in fields(self)})


def szemely_ertelmez(szoveg: str) -> Szemely:
    """A szerepfájl: `[szakasz]` fejlécek, közöttük szöveg; a `#` kezdetű sor megjegyzés; a [beallitas] `kulcs = érték`."""
    szakaszok: dict[str, list[str]] = {}
    aktualis = None
    for sor in szoveg.splitlines():
        if sor.lstrip().startswith("#"):
            continue
        m = re.fullmatch(r"\s*\[(\w+)\]\s*", sor)
        if m:
            aktualis = m.group(1).lower()
            szakaszok.setdefault(aktualis, [])
        elif aktualis is not None:
            szakaszok[aktualis].append(sor)
    s = Szemely()
    for k in SZOVEG_SZAKASZOK:
        if k in szakaszok:
            setattr(s, k, "\n".join(szakaszok[k]).strip())
    tipusok = {f.name: f for f in fields(Szemely)}
    for sor in szakaszok.get("beallitas", []):
        if not sor.strip():
            continue
        if "=" not in sor:
            raise ValueError(f"a [beallitas] sora „kulcs = érték” legyen: {sor!r}")
        k, v = (x.strip() for x in sor.split("=", 1))
        if k not in tipusok or k in SZOVEG_SZAKASZOK:
            raise ValueError(f"ismeretlen beállítás a szerepfájlban: {k}")
        alap = getattr(Szemely(), k)
        if isinstance(alap, str):
            setattr(s, k, v)
        elif isinstance(alap, int) and not isinstance(alap, bool):
            setattr(s, k, int(v))
        else:
            setattr(s, k, float(v))
    if not s.szerep:
        raise ValueError("a szerepfájlból hiányzik a [szerep] szakasz")
    return s


def szemely_betolt(nev_vagy_ut: str) -> Szemely:
    ut = Path(nev_vagy_ut).expanduser()
    if not ut.exists():
        ut = SZEMELYEK / f"{nev_vagy_ut}.txt"
    if not ut.exists():
        elerheto = ", ".join(sorted(p.stem for p in SZEMELYEK.glob("*.txt")))
        raise SystemExit(f"nincs ilyen szerep: {nev_vagy_ut} (van: {elerheto})")
    return szemely_ertelmez(ut.read_text(encoding="utf-8"))


# ══ a hívott fél hangja a tunnel szálának ════════════════════════════════════════════════════════════════════════

class KimenoSor:
    """A hívott fél hangja (48 kHz, s16le) a tunnel szálának, 10 ms-os keretekben. Szálbiztos: az asyncio-oldal tesz
    bele és töröl, a tunnel szála vesz ki (`kivesz`, tickenként egyszer). Itemenként méri: az első és az utolsó kiadott
    keret ideje (`kezdet`, `vege`, monotonic), és hány bájt szólt belőle (`lejatszott`)."""

    def __init__(self, ora=time.monotonic):
        self.ora = ora
        self._zar = threading.Lock()
        self._sor: deque[list] = deque()
        self._bajt = 0
        self._utolso = 0.0
        self.lejatszott: dict[str, int] = {}
        self.kezdet: dict[str, float] = {}
        self.vege: dict[str, float] = {}

    def betesz(self, item: str, pcm48: bytes) -> None:
        if not pcm48:
            return
        with self._zar:
            if self._sor and self._sor[-1][0] == item:
                self._sor[-1][1] += pcm48
            else:
                self._sor.append([item, bytearray(pcm48)])
            self._bajt += len(pcm48)

    def kivesz(self) -> bytes | None:
        """Egy 10 ms-os keret (a csonka végét csend egészíti ki), vagy None, ha nincs mit mondani (a tunnel csendet ad)."""
        with self._zar:
            if not self._bajt:
                return None
            most = self.ora()
            keret = bytearray()
            while self._sor and len(keret) < ABLAK_BAJT:
                item, darab = self._sor[0]
                n = min(ABLAK_BAJT - len(keret), len(darab))
                keret += darab[:n]
                del darab[:n]
                self.kezdet.setdefault(item, most)
                self.lejatszott[item] = self.lejatszott.get(item, 0) + n
                self.vege[item] = most + len(keret) / BAJT_PER_MS / 1000
                if not darab:
                    self._sor.popleft()
            self._bajt -= len(keret)
            self._utolso = most + 0.01
            return bytes(keret) + bytes(ABLAK_BAJT - len(keret))

    def torol(self) -> None:
        with self._zar:
            self._sor.clear()
            self._bajt = 0

    def szol(self) -> bool:
        """Van még mondanivaló, vagy az utolsó keret 50 ms-on belül szólt."""
        with self._zar:
            return self._bajt > 0 or self.ora() < self._utolso + 0.05

    def utolso_hang(self) -> float:
        with self._zar:
            return self._utolso

    def lejatszva_ms(self, item: str) -> int:
        with self._zar:
            return int(self.lejatszott.get(item, 0) / BAJT_PER_MS)


# ══ a hívott fél: a második Realtime-munkamenet ═════════════════════════════════════════════════════════════════

@dataclass
class TulValasz:
    """A hívott fél egy válasza. Egy válaszban TÖBB hang-item is lehet (12-03, élő futás: két üzenet egy válaszban) —
    ezért a hang és az átirat itemenként megy (a levágás is), a jelentésben pedig egy megszólalás."""
    id: str
    szerep: str
    letrejott: float
    itemek: dict[str, dict] = field(default_factory=dict)    # item → {"szoveg", "hang_ms"}, sorrendben
    statusz: str = ""
    levagva: bool = False
    usd: float | None = None

    def item(self, item_id: str) -> dict:
        return self.itemek.setdefault(item_id, {"szoveg": "", "hang_ms": 0.0})

    @property
    def hang_ms(self) -> float:
        return sum(x["hang_ms"] for x in self.itemek.values())

    @property
    def szoveg(self) -> str:
        return " ".join(x["szoveg"] for x in self.itemek.values() if x["szoveg"])


class TulOldal:
    """A hívott fél. `kapcs`: a Realtime-kapcsolat (`OpenAIKapcsolat` vagy hamis). A tunnel szála a `keret(n)`-t hívja
    (a hívott fél hangja), a híd a `hall(pcm48)`-at (amit az ügynök a csőbe írt). `letesz_cb(ok)`: a hívás letétele a
    túloldalról (a futás köti be); True, ha a hívás tényleg most ért véget."""

    def __init__(self, kapcs, sz: Szemely, *, naplo=print, ora=time.monotonic):
        self.kapcs, self.sz, self.naplo_f, self.ora = kapcs, sz, naplo, ora
        self.keret_usd = er.Keret(max_usd=float("inf"))
        self.kimeno = KimenoSor(ora)
        self._be = Atmintazo(HZ, TUL_HZ)
        self._ki = Atmintazo(TUL_HZ, HZ)
        self._gyujto = bytearray()
        self.t0: float | None = None            # a vonal él (a tunnel elfogadta az ügynök kapcsolatát)
        self.valaszok: dict[str, TulValasz] = {}
        self.aktiv: str | None = None           # a folyó válasz (created → done)
        self.var_valaszra = False               # választ kértünk, és még nem ért véget
        self._kert: deque[str] = deque()        # a kért válaszok szerepe, sorban
        self._elvet = False                     # a már kért, de még létre nem jött válasz elvetendő (az ügynök beszél)
        self.vedett: str | None = None          # a közbeszólás válasza: nem hallgat el
        self.ugynok_beszel_t: float | None = None
        self.hallott: list[dict] = []           # amit az ügynöktől hallott (a saját átírója szerint)
        self.esemenyek: list[dict] = []
        self.hibak: list[str] = []
        self.kozbeszolas = 0
        self.normal_valasz = 0
        self.kalandozott = self.sietett = self.bucsuzott = False
        self.letenne: float | None = None
        self._csend_ota: float | None = None
        self.letette = False
        self.letesz_cb = None
        self.lezarva = False                    # a hívás véget ért: új választ nem kér
        self.kapcsolat_vege = False
        self.vegzetes = ""
        self.usd = 0.0
        self._feladatok: list[asyncio.Task] = []

    # ── idő és napló ──
    def rel(self, t: float | None = None) -> float:
        t = self.ora() if t is None else t
        return t - self.t0 if self.t0 is not None else 0.0

    def naplo(self, sor: str) -> None:
        if callable(self.naplo_f):
            self.naplo_f(f"[{self.rel():6.2f}] {self.sz.nev.upper()}: {sor}")

    def _esemeny_ir(self, mi: str, **kw) -> None:
        self.esemenyek.append({"t": round(self.rel(), 2), "mi": mi, **kw})

    def _koltes(self, usd: float | None) -> None:
        self.keret_usd.hozzaad(usd)
        self.usd += usd or 0.0

    # ── életciklus ──
    def munkamenet(self) -> dict:
        b = er.Beallitas(modell=self.sz.modell, hang=self.sz.hang, csend_ms=self.sz.csend_ms, vad_kuszob=self.sz.vad_kuszob)
        be = er.bemenet(b, valaszol=False, nyelv="hu")
        be["turn_detection"]["interrupt_response"] = False      # a kód hallgattatja el (a közbeszólás nem hallgat el)
        return {"type": "realtime", "instructions": self.sz.szerep, "output_modalities": ["audio"],
                "max_output_tokens": er.MAX_VALASZ_TOKEN, "tools": [LETESZ_TUL], "tool_choice": "auto",
                "audio": {"input": be, "output": {"format": b.formatum, "voice": self.sz.hang}}}

    async def indit(self) -> None:
        await self.kapcs.kuld({"type": "session.update", "session": self.munkamenet()})
        self._feladatok = [asyncio.ensure_future(self._fogad()), asyncio.ensure_future(self._figyel())]

    async def zar(self) -> None:
        fogado, *tobbi = self._feladatok or [None]
        for t in tobbi:
            t.cancel()
        await asyncio.gather(*tobbi, return_exceptions=True)
        try:
            await asyncio.wait_for(self.kapcs.zar(), timeout=5)
        except Exception as x:  # noqa: BLE001 — a zárás hibája ne vigye el a mérést
            self.hibak.append(f"zárás: {type(x).__name__}")
        if fogado is not None:
            try:
                await asyncio.wait_for(fogado, timeout=2)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                fogado.cancel()

    def vonal_el(self, t: float) -> None:
        if self.t0 is None:
            self.t0 = t
            self.naplo("felvette (a vonal él)")

    async def hivas_vege(self) -> None:
        """A hívás véget ért: új választ nem kér, és csendet küld, hogy a szerver beszédérzékelője lezárja az ügynök
        utolsó mondatát (a VAD csak csendre zár: nélküle az ügynök búcsújának átirata elveszne)."""
        self.lezarva = True
        csend = base64.b64encode(bytes(TUL_KERET)).decode()
        try:
            for _ in range(int((self.sz.csend_ms + 400) / 20)):
                await self.kapcs.kuld({"type": "input_audio_buffer.append", "audio": csend})
        except Exception as x:  # noqa: BLE001 — a vonal már zárva lehet
            self.hibak.append(f"záró csend: {type(x).__name__}")

    # ── hang ──
    def keret(self, n: int) -> bytes | None:
        """A tunnel szála hívja tickenként: a hívott fél következő 10 ms-a (None = csend)."""
        return self.kimeno.kivesz()

    async def hall(self, pcm48: bytes) -> None:
        """Az ügynök hangja a csőből (48 kHz) → 24 kHz → 20 ms-os darabokban a szervernek."""
        self._gyujto += self._be.feldolgoz(pcm48)
        while len(self._gyujto) >= TUL_KERET:
            darab = bytes(self._gyujto[:TUL_KERET])
            del self._gyujto[:TUL_KERET]
            await self.kapcs.kuld({"type": "input_audio_buffer.append", "audio": base64.b64encode(darab).decode()})

    def szol(self) -> bool:
        return self.kimeno.szol()

    def foglalt(self) -> bool:
        return self.var_valaszra or self.szol()

    # ── válaszok ──
    async def _valaszt_ker(self, szerep: str, extra: str = "") -> None:
        valasz: dict = {"metadata": {"szerep": szerep}}
        if extra:                                # a válasz utasítása a munkamenetét CSERÉLI: a szerep is megy vele
            valasz["instructions"] = self.sz.szerep + "\n\nMOST: " + extra
        if szerep == "felvesz":
            valasz["tool_choice"] = "none"
        self.var_valaszra = True
        self._kert.append(szerep)
        await self.kapcs.kuld({"type": "response.create", "response": valasz})

    async def felvesz(self) -> None:
        if self.sz.felvesz:
            await self._valaszt_ker("felvesz", self.sz.felvesz)

    async def _rendes_valasz(self) -> None:
        t = self.rel()
        if self.sz.bucsu and not self.bucsuzott and t >= self.sz.bucsu_s:
            self.bucsuzott = True
            await self._valaszt_ker("bucsu", self.sz.bucsu)
            return
        if self.sz.sietes and not self.sietett and t >= self.sz.siet_s:
            self.sietett = True
            await self._valaszt_ker("sietes", self.sz.sietes)
            return
        self.normal_valasz += 1
        if (self.sz.kalandozas and not self.kalandozott and self.sz.kalandozas_fordulo > 0
                and self.normal_valasz >= self.sz.kalandozas_fordulo):
            self.kalandozott = True
            await self._valaszt_ker("kalandozas", self.sz.kalandozas)
            return
        await self._valaszt_ker("valasz")

    def _utolso_hangos(self) -> TulValasz | None:
        return next((v for v in reversed(list(self.valaszok.values())) if v.hang_ms > 0), None)

    async def _enged(self) -> None:
        """Az ügynök belekezdett, miközben a hívott fél beszél (vagy épp válaszolna): elhallgat, mint egy ember."""
        if self.aktiv is not None:
            await self.kapcs.kuld({"type": "response.cancel", "response_id": self.aktiv})
            v = self.valaszok.get(self.aktiv)
            if v is not None:
                v.levagva = True
        elif self.var_valaszra:
            self._elvet = True
        v = self._utolso_hangos()
        szolt = self.szol()
        self.kimeno.torol()
        self._ki.alaphelyzet()
        if v is not None and szolt:
            elhangzott = 0
            for item_id, it in v.itemek.items():       # minden item a saját elhangzott hosszára (a még nem szólt 0-ra)
                ms = min(self.kimeno.lejatszva_ms(item_id), int(it["hang_ms"]))
                elhangzott += ms
                if ms < it["hang_ms"] - 30:
                    v.levagva = True
                    await self.kapcs.kuld({"type": "conversation.item.truncate", "item_id": item_id, "content_index": 0,
                                           "audio_end_ms": ms})
            if v.levagva:
                self._esemeny_ir("elhallgatott", szerep=v.szerep, elhangzott_ms=elhangzott, osszes_ms=round(v.hang_ms))
                self.naplo(f"elhallgat: az ügynök belekezdett ({elhangzott} / {v.hang_ms:.0f} ms szólt)")

    async def _letesz_kerve(self, e: dict) -> None:
        if self.t0 is None or self.rel() < self.sz.letesz_min_s:
            ki = {"ok": False, "uzenet": "Még ne tedd le: a beszélgetés csak most kezdődött."}
            self._esemeny_ir("korai_letesz_kerve")
        else:
            ki = {"ok": True}
            if self.letenne is None:
                self.letenne = self.ora()
                self.naplo("letenné a telefont (a búcsú után)")
        if e.get("call_id"):
            await self.kapcs.kuld({"type": "conversation.item.create", "item": {
                "type": "function_call_output", "call_id": e["call_id"], "output": json.dumps(ki, ensure_ascii=False)}})

    async def _letesz(self, ok: str) -> None:
        if self.letette or not callable(self.letesz_cb):
            return
        self.naplo(f"leteszi: {ok}")
        if await self.letesz_cb(ok):
            self.letette = True
            self._esemeny_ir("letette", ok=ok)

    # ── a szerver eseményei ──
    async def _fogad(self) -> None:
        try:
            async for e in self.kapcs:
                try:
                    await self._esemeny(e)
                except Exception as x:  # noqa: BLE001 — egy rossz esemény ne állítsa meg a hívott felet
                    self.hibak.append(f"esemény ({e.get('type')}): {type(x).__name__}: {x}"[:300])
        except asyncio.CancelledError:
            raise
        except Exception as x:  # noqa: BLE001
            self.hibak.append(f"kapcsolat: {type(x).__name__}: {x}"[:300])
        self.kapcsolat_vege = True

    async def _esemeny(self, e: dict) -> None:
        t, most = e.get("type", ""), self.ora()
        if t == "error":
            h = e.get("error") or {}
            self.hibak.append(f"{h.get('type')}/{h.get('code')}: {h.get('message')}"[:300])
            self.naplo(f"!! szerverhiba: {h.get('code') or h.get('type')}: {h.get('message')}")
            if (h.get("code") in ("invalid_api_key", "insufficient_quota", "model_not_found")
                    or h.get("type") == "authentication_error"):
                self.vegzetes = f"{h.get('code') or h.get('type')}"
        elif t == "input_audio_buffer.speech_started":
            self.ugynok_beszel_t = most
            self._csend_ota = None
            if self.vedett is None and (self.var_valaszra or self.szol()):
                await self._enged()
        elif t == "input_audio_buffer.speech_stopped":
            self.ugynok_beszel_t = None
        elif t == "input_audio_buffer.committed":
            if (not self.foglalt() and self.letenne is None and not self.letette and self.t0 is not None
                    and not self.lezarva):
                await self._rendes_valasz()
        elif t == "conversation.item.input_audio_transcription.completed":
            self._koltes(er.atiras_ara(e.get("usage")))
            szoveg = (e.get("transcript") or "").strip()
            if szoveg:
                self.hallott.append({"t": round(self.rel(most), 2), "item_id": e.get("item_id", ""), "szoveg": szoveg})
                self.naplo(f"   (hallotta: {szoveg})")
        elif t == "response.created":
            r = e.get("response") or {}
            kert = self._kert.popleft() if self._kert else "valasz"
            szerep = (r.get("metadata") or {}).get("szerep") or kert
            v = TulValasz(id=r.get("id", ""), szerep=szerep, letrejott=most)
            self.valaszok[v.id] = v
            self.aktiv, self.var_valaszra = v.id, True
            if self._elvet:                     # kértük, de az ügynök közben belekezdett: nem mondja el
                self._elvet = False
                v.levagva = True
                await self.kapcs.kuld({"type": "response.cancel", "response_id": v.id})
            elif szerep == "kozbeszolas":
                self.vedett = v.id
        elif t == "response.output_audio.delta":
            v = self.valaszok.get(e.get("response_id", ""))
            if v is None or v.levagva:
                return
            hang = base64.b64decode(e.get("delta") or "")
            item_id = e.get("item_id", "")
            v.item(item_id)["hang_ms"] += len(hang) / (TUL_HZ * 2 / 1000)
            self.kimeno.betesz(item_id, self._ki.feldolgoz(hang))
        elif t == "response.output_audio_transcript.done":
            v = self.valaszok.get(e.get("response_id", ""))
            szoveg = " ".join((e.get("transcript") or "").split())
            if v is not None:
                v.item(e.get("item_id", ""))["szoveg"] = szoveg
            self.naplo(f"({v.szerep if v else '?'}{', nem szólt el' if v is not None and v.levagva else ''}) {szoveg}")
        elif t == "response.function_call_arguments.done" and e.get("name") == "letesz":
            await self._letesz_kerve(e)
        elif t == "response.done":
            r = e.get("response") or {}
            usd = er.valasz_ara(r.get("usage"), self.sz.modell)
            self._koltes(usd)
            v = self.valaszok.get(r.get("id", ""))
            if v is not None:
                v.statusz, v.usd = r.get("status") or "", usd
            if self.aktiv == r.get("id"):
                self.aktiv = None
            self.var_valaszra = bool(self._kert)

    # ── időzítés: közbeszólás, letétel ──
    async def _figyel(self) -> None:
        while True:
            most = self.ora()
            if self.vedett is not None and self.aktiv != self.vedett and not self.szol():
                self.vedett = None
            if (self.ugynok_beszel_t is not None and self.t0 is not None and self.sz.kozbeszolas and not self.lezarva
                    and self.kozbeszolas < self.sz.max_kozbeszolas and not self.foglalt() and self.letenne is None
                    and most - self.ugynok_beszel_t >= self.sz.kozbeszol_s
                    and self.rel(most) >= self.sz.kozbeszol_kezdes_s):
                self.kozbeszolas += 1
                beszelt = most - self.ugynok_beszel_t
                self._esemeny_ir("kozbeszol", ugynok_beszelt_s=round(beszelt, 1))
                self.naplo(f"közbeszól: az ügynök {beszelt:.1f} mp óta beszél egyfolytában")
                await self.kapcs.kuld({"type": "input_audio_buffer.commit"})     # hallja, amit eddig mondott
                await self._valaszt_ker("kozbeszolas", self.sz.kozbeszolas)
            if self.letenne is not None and not self.letette and not self.lezarva:
                if self.foglalt() or self.ugynok_beszel_t is not None:
                    self._csend_ota = None
                elif self._csend_ota is None:
                    self._csend_ota = most
                if ((self._csend_ota is not None and most - self._csend_ota >= self.sz.letesz_var_s)
                        or most - self.letenne >= self.sz.letesz_var_s + 15):
                    await self._letesz("a hívott fél elköszönt és letette")
            await asyncio.sleep(0.05)

    # ── eredmény ──
    def atirat(self) -> list[dict]:
        """A hívott fél megszólalásai, ahogy a vonalon szóltak: kezdet, vég (a vonal élő idejéhez), szöveg."""
        ki = []
        for v in self.valaszok.values():
            szolt = [i for i in v.itemek if i in self.kimeno.kezdet]
            if not szolt:
                continue
            kezd = min(self.kimeno.kezdet[i] for i in szolt)
            veg = max(self.kimeno.vege.get(i, kezd) for i in szolt)
            ms = sum(min(self.kimeno.lejatszva_ms(i), int(it["hang_ms"])) for i, it in v.itemek.items())
            # a kimondott rész: a teljesen vagy részben elhangzott itemek átirata (a soha meg nem szólalt nem)
            szoveg = " ".join(it["szoveg"] for i, it in v.itemek.items() if i in szolt and it["szoveg"])
            ki.append({"t": round(self.rel(kezd), 2), "t_veg": round(self.rel(veg), 2), "ki": self.sz.nev,
                       "szerep": v.szerep, "szoveg": szoveg, "levagva": v.levagva and ms < v.hang_ms - 30,
                       "elhangzott_ms": ms, "hang_ms": round(v.hang_ms)})
        return sorted(ki, key=lambda a: a["t"])


# ══ a híd: a hamis tunnel, amelynek a túloldala a TulOldal ════════════════════════════════════════════════════════

class HidTunnel(HamisTunnel):
    """`HamisTunnel` a mock szolgáltatónak: a túloldal hangja a TulOldal (`generator`), és egy pumpa 20 ms-onként
    továbbadja neki, amit az ügynök a csőbe írt (a tunnel `bejovo`-ja: amit a túloldal hallott). A felvétel után
    `felvesz_s`-sel a hívott fél beleszól."""

    def __init__(self, tul: TulOldal, **kw):
        super().__init__(generator=tul.keret, **kw)
        self.tul = tul
        self._pumpa: asyncio.Task | None = None

    async def indit(self) -> "HidTunnel":
        await super().indit()
        if self._pumpa is None:
            self._pumpa = asyncio.ensure_future(self._pumpal())
        return self

    def uj_bejovo(self, poz: int) -> bytes:
        with self._zar:
            return bytes(self.bejovo[poz:])

    async def _pumpal(self) -> None:
        poz, koszont = 0, False
        try:
            while True:
                if self.kapcsolodott is not None:
                    self.tul.vonal_el(self.kapcsolodott)
                    if not koszont and time.monotonic() - self.kapcsolodott >= self.tul.sz.felvesz_s:
                        koszont = True
                        await self.tul.felvesz()
                uj = self.uj_bejovo(poz)
                if uj:
                    poz += len(uj)
                    await self.tul.hall(uj)
                await asyncio.sleep(0.02)
        except asyncio.CancelledError:
            return
        except Exception as x:  # noqa: BLE001 — a pumpa hibája a hívott fél hibája, nem a hívásé
            self.tul.hibak.append(f"pumpa: {type(x).__name__}: {x}"[:300])

    async def zar(self) -> None:
        if self._pumpa is not None and not self._pumpa.done() and self._pumpa is not asyncio.current_task():
            self._pumpa.cancel()
            await asyncio.gather(self._pumpa, return_exceptions=True)
        await super().zar()


# ══ hamis beszédszerver hanggal (a `--szaraz` és a tesztek) ═════════════════════════════════════════════════════

class HangosHamisKapcsolat(er.HamisKapcsolat):
    """A `HamisKapcsolat` csendet ad hangnak; ez a hangdarabokat azonos hosszú szinuszjelre cseréli, így a szimulátor két
    oldala hallja egymást kulcs és hálózat nélkül (a két oldal más hangmagasságon szól)."""

    def __init__(self, ora: er.Ora, *, ton_hz: float = 440.0, amplitudo: float = 6000.0, **kw):
        super().__init__(ora, **kw)
        self.ton_hz, self.amplitudo, self._fazis = ton_hz, amplitudo, 0

    async def _ad(self, e: dict) -> None:
        if e.get("type") == "response.output_audio.delta" and not self._pcmu():
            n = len(base64.b64decode(e.get("delta") or "")) // 2
            t = (np.arange(n) + self._fazis) / TUL_HZ
            self._fazis += n
            hang = np.rint(np.sin(2 * np.pi * self.ton_hz * t) * self.amplitudo).astype("<i2").tobytes()
            e = {**e, "delta": base64.b64encode(hang).decode()}
        await super()._ad(e)


# ══ a futás ═════════════════════════════════════════════════════════════════════════════════════════════════════

def beszed_szakaszok(pcm: bytes, idok: list[float], t0: float, *, kuszob: float = HANG_KUSZOB,
                     osszevon_s: float = SZAKASZ_OSSZEVON_S, min_s: float = 0.12) -> list[tuple[float, float]]:
    """A vonal hangjából (48 kHz, tickenként 10 ms, `idok` a tickek ideje) a beszéd-szakaszok [kezdet, vég] (t0-hoz):
    az ablak beszéd, ha az RMS-e a küszöb fölött van; az `osszevon_s`-nél rövidebb szünet nem bont szakaszt."""
    x = np.frombuffer(pcm, dtype="<i2") if isinstance(pcm, (bytes, bytearray)) else np.asarray(pcm, dtype=np.int16)
    n = min(len(x) // ABLAK_MINTA, len(idok))
    if n == 0:
        return []
    f = x[:n * ABLAK_MINTA].astype(np.float64).reshape(n, ABLAK_MINTA)
    hangos = np.flatnonzero(np.sqrt((f * f).mean(axis=1)) > kuszob)
    szak: list[tuple[float, float]] = []
    kezd = utolso = None
    for i in hangos:
        t = idok[i] - t0
        if kezd is None:
            kezd = t
        elif t - (utolso + 0.01) > osszevon_s:
            szak.append((kezd, utolso + 0.01))
            kezd = t
        utolso = t
    if kezd is not None:
        szak.append((kezd, utolso + 0.01))
    return [(round(a, 2), round(b, 2)) for a, b in szak if b - a >= min_s]


async def futas(cel: Cel, sz: Szemely, *, max_perc: float = 4.0, max_usd: float = 1.5, ugynok_kapcsolat=None,
                tuloldal_kapcsolat=None, ugynok_beallitas: UgynokBeallitas | None = None, csengetes_s: float = 1.5,
                naplo=print, jelkezelo: bool = False) -> dict:
    """Egy szimulált beszélgetés a végéig: a hívott fél munkamenete előre nyílik, a kezelő a mock szolgáltatón „hív”, a
    híd köti össze a kettőt. Vége: valamelyik fél leteszi, időkorlát, vagy a közös költési határ. → nyers eredmény."""
    sorok: list[str] = []

    def log(s: str) -> None:
        sorok.append(s)
        if callable(naplo):
            naplo(s)

    kapcs_t = await (tuloldal_kapcsolat or openai_kapcsolat)(sz.modell)
    tul = TulOldal(kapcs_t, sz, naplo=log)
    await tul.indit()
    tunnel: dict[str, HidTunnel] = {}

    async def tunnel_gyar() -> HidTunnel:
        t = HidTunnel(tul)
        await t.indit()
        tunnel["t"] = t
        return t

    partner = cel.partner or sz.nev
    msz = MockSzolgaltato(Forgatokonyv(felvesz_s=csengetes_s, kontaktok={partner: KITALALT_SZAM}), tunnel_gyar=tunnel_gyar)
    ub = ugynok_beallitas or KezeloBeallitas.kornyezetbol().ugynok        # a hívás beállítása, mint élesben
    ub.max_hivas_s, ub.max_usd = max_perc * 60, max_usd
    kb = KezeloBeallitas(engedelyezett=(partner,), ugynok=ub)
    k = Kezelo({"mock": msz}, kb, naplo=log)
    ugynokok: list[Ugynok] = []

    def ugynok_gyar(c: Cel) -> Ugynok:
        u = Ugynok(c, kb.ugynok, kapcsolat_gyar=ugynok_kapcsolat, naplo=lambda s: log(f"[hanghivas]   {s}"))
        ugynokok.append(u)
        return u

    k.ugynok_gyar = ugynok_gyar
    await k.indit()
    h = None
    loop = asyncio.get_running_loop()
    try:
        h = await k.start("mock", partner, cel)

        async def tuloldal_letesz(ok: str) -> bool:
            if h.vegso:
                return False
            await msz._jelez(h.szolgaltato_id, Allapot.ENDED, f"{ok} (szimuláció)")
            return True

        tul.letesz_cb = tuloldal_letesz
        if jelkezelo:
            loop.add_signal_handler(signal.SIGINT, lambda: asyncio.ensure_future(
                k.end(h.id, "Ctrl+C: a szimuláció leállítva")))

        async def orszem() -> None:
            while not h.vegso:
                u = ugynokok[0] if ugynokok else None
                u_usd = u.hivas.keret.elkoltve if u is not None and u.hivas is not None else 0.0
                if u_usd + tul.usd >= max_usd:
                    log(f"!! költési határ: ügynök {u_usd:.3f} + hívott fél {tul.usd:.3f} ≥ {max_usd:.2f} USD")
                    await k.end(h.id, f"a szimuláció költési határa ({max_usd:.2f} USD összesen)")
                    return
                if tul.vegzetes or (tul.kapcsolat_vege and not h.vegso):
                    await k.end(h.id, f"a hívott fél munkamenete megszakadt ({tul.vegzetes or 'kapcsolat'})")
                    return
                await asyncio.sleep(0.25)

        or_feladat = asyncio.ensure_future(orszem())
        try:
            await k.var(h.id, max_perc * 60 + 90)
        except asyncio.TimeoutError:
            await k.end(h.id, "a szimulátor időkorlátja")
        finally:
            or_feladat.cancel()
            await asyncio.gather(or_feladat, return_exceptions=True)
        await tul.hivas_vege()
        await asyncio.sleep(2.0)                       # a hívott fél átírója még írhatja az utolsó mondatot
    finally:
        if jelkezelo:
            loop.remove_signal_handler(signal.SIGINT)
        await tul.zar()
        await k.zar()
    return nyers_eredmeny(k, h, ugynokok[0] if ugynokok else None, tul, tunnel.get("t"), sorok)


def nyers_eredmeny(k: Kezelo, h, u: Ugynok | None, tul: TulOldal, t: HidTunnel | None, sorok: list[str]) -> dict:
    e = k.eredmenyek.get(h.id) or {} if h is not None else {}
    t0 = tul.t0
    eltolas = 0.0
    noszogat = bucsu_csend = 0
    pontok = None
    if u is not None and u.hivas is not None:
        if t0 is not None:
            eltolas = (u.hivas.ora.t0 + u.hivas.kezdet) - t0     # az ügynök átiratának ideje → a vonal élő ideje
        # a rákérdezés KÍSÉRLETE is számít: ha a szerver elutasítja (épp fut egy válasz), szerepes válasz nem lesz belőle
        noszogat = max(sum(1 for v in u.hivas.valaszok.values() if v.szerep == "noszogat"),
                       sum(1 for s in sorok if "rákérdez (" in s))
        bucsu_csend = sum(1 for v in u.hivas.valaszok.values() if v.szerep == "bucsu")
        p = getattr(u.hivas, "pontok", None)
        if p:
            pontok = {str(n): bool(x.get("kesz")) for n, x in p.items()}
    ugynok_szak: list[tuple[float, float]] = []
    if t is not None and t0 is not None:
        _, bejovo, idok = t.pillanatkep()
        ugynok_szak = beszed_szakaszok(bejovo.tobytes(), idok, t0)
    ugynok_atirat = None
    if u is not None and u.hivas is not None:
        # Az ügynök saját „(közbevágva)” jele nem megbízható: a válasz átirata a lejátszás vége ELŐTT megérkezik, a
        # levágás később jön. Ezért a félbeszakítást a válaszok jelzőjéből vesszük, az elhangzott részt pedig a
        # kimenet törléseiből (`torlesek`: itemenként a ténylegesen lejátszott ms).
        hiv = u.hivas
        levagott = {v.item_id: v.hang_ms for v in hiv.valaszok.values() if v.levagva and v.item_id}
        hang_ms = {v.item_id: v.hang_ms for v in hiv.valaszok.values() if v.item_id}
        torolt = {x.get("item"): x.get("lejatszva_ms") for x in
                  (((h.meres if h is not None else {}).get("hang") or {}).get("kimenet") or {}).get("torlesek") or []}
        ugynok_atirat = [{"t": round(a["t"] - hiv.kezdet, 2), "ki": a["ki"], "szoveg": a["szoveg"].replace(KOZBEVAGVA, "").strip(),
                          "levagva": a.get("item_id") in levagott, "elhangzott_ms": torolt.get(a.get("item_id")),
                          "hang_ms": round(hang_ms.get(a.get("item_id"), 0.0))}
                         for a in sorted(hiv.atirat, key=lambda a: a["t"]) if a.get("szoveg")]
    return {"hivas": h.jelentes() if h is not None else {}, "ugynok": e, "ugynok_eltolas_s": round(eltolas, 3),
            "ugynok_atirat": ugynok_atirat,
            "ugynok_szakaszok": ugynok_szak, "noszogat": noszogat, "bucsu_csend": bucsu_csend,
            "ugynok_pontok": pontok,
            "tuloldal": {"nev": tul.sz.nev, "atirat": tul.atirat(), "hallott": tul.hallott,
                         "esemenyek": tul.esemenyek, "hibak": tul.hibak, "usd": round(tul.usd, 4),
                         "ismeretlen_ar": tul.keret_usd.ismeretlen, "letette": tul.letette,
                         "kozbeszolas": tul.kozbeszolas, "kalandozott": tul.kalandozott, "sietett": tul.sietett,
                         "modell": tul.sz.modell, "hang": tul.sz.hang},
            "tunnel": t.meres() if t is not None else {}, "naplo": sorok}


# ══ determinisztikus mérés ══════════════════════════════════════════════════════════════════════════════════════

_ROVIDITES = {"pl", "kb", "stb", "dr", "ill", "ún", "vö", "ld", "id", "ifj", "kft", "zrt", "bt", "u", "st", "sz", "tel"}
BUCSU = re.compile(r"\b(szia|sziasztok|viszlát|viszontlátásra|viszonthallásra|további szép|szép napot|szép estét|"
                   r"jó éjt|minden jót|csá|csao|ciao|bye|goodbye|have a nice)\b", re.I)
KOZBEVAGVA = " (közbevágva)"


def mondatok(szoveg: str) -> list[str]:
    """Mondatokra bontás magyar beszéd átiratán: a ? és a ! után mindig, a pont és a … után csak akkor, ha nagybetű
    (vagy idézőjel, gondolatjel) jön, és nem rövidítés vagy sorszám („pl.”, „3.”) áll előtte."""
    s = " ".join(szoveg.replace(KOZBEVAGVA, "").split())
    ki: list[str] = []
    kezd = 0
    for m in re.finditer(r"[.!?…]+[\"'”»)]*", s):
        veg = m.end()
        if veg < len(s) and not s[veg].isspace():
            continue
        jel, utana = m.group(0), s[veg:].lstrip()
        if "?" not in jel and "!" not in jel:
            elotte = re.search(r"(\S+)$", s[kezd:m.start()])
            szo = elotte.group(1).lower() if elotte else ""
            if szo.isdigit() or szo in _ROVIDITES:
                continue
            if utana and not (utana[0].isupper() or utana[0] in "„\"'–-"):
                continue
        darab = s[kezd:veg].strip()
        if darab:
            ki.append(darab)
        kezd = veg
    marad = s[kezd:].strip()
    if marad:
        ki.append(marad)
    return ki


def _kerdes(mondat: str) -> bool:
    return mondat.rstrip("\"'”»)").endswith("?")


def kerdes_nem_utolso(szoveg: str) -> bool:
    """Van-e a megszólalásban kérdés, AMELY UTÁN még mondat jön (a 12-03-i „ilyet nem kérdezett” hiba)."""
    m = mondatok(szoveg)
    return any(_kerdes(x) for x in m[:-1])


def szavak(szoveg: str) -> int:
    return len(re.findall(r"\w+", szoveg.replace(KOZBEVAGVA, "")))


def _stat(ertekek: list[float], jegy: int = 2) -> dict:
    if not ertekek:
        return {"n": 0}
    return {"n": len(ertekek), "atlag": round(statistics.mean(ertekek), jegy),
            "median": round(statistics.median(ertekek), jegy), "max": round(max(ertekek), jegy)}


def _megszolalasok(sorok: list[dict]) -> dict:
    m = [len(mondatok(a["szoveg"])) for a in sorok if a["szoveg"]]
    s = [szavak(a["szoveg"]) for a in sorok if a["szoveg"]]
    return {"db": len(m), "mondat": _stat(m, 1), "szo": _stat(s, 1)}


def meres(atirat: list[dict], ugynok_szak: list[tuple[float, float]], *, nev: str, ugynok_meres: dict | None = None,
          noszogat: int = 0, bucsu_csend: int = 0, vege_ok: str = "", ki_tette_le: str = "",
          hossz_s: float | None = None) -> dict:
    """A determinisztikus mérés. `atirat`: az egyesített átirat ({t, t_veg?, ki, szoveg, levagva, szerep?}); a hívott
    fél szakaszai a saját soraiból (pontos, a vonalra adott keretekből), az ügynökéi a vonal hangjából (`ugynok_szak`)."""
    ugynok = [a for a in atirat if a["ki"] == "ügynök"]
    tul = [a for a in atirat if a["ki"] == nev and a.get("t_veg") is not None]
    kesesek: list[float] = []
    valasz_nelkul: list[float] = []
    belevagas: list[dict] = []
    kozbevagas: list[dict] = []
    for i, z in enumerate(tul):
        kz, vz = z["t"], z["t_veg"]
        kov = tul[i + 1]["t"] if i + 1 < len(tul) else float("inf")
        # az ügynök a hívott fél beszéde KÖZBEN kezdett bele
        bele = [s for s, _ in ugynok_szak if kz + 0.05 < s < vz - 0.05]
        if bele:
            belevagas.append({"t": round(bele[0], 2), "tuloldal_t": kz, "elhallgatott_a_tuloldal": bool(z.get("levagva"))})
        # a hívott fél az ügynök beszéde KÖZBEN kezdett (közbevágás): elhallgatott-e az ügynök
        aktiv = [(s, v) for s, v in ugynok_szak if s < kz - 0.05 and v > kz + 0.02]
        if aktiv:
            leallas = aktiv[0][1] - kz
            kozbevagas.append({"t": kz, "szandekos": z.get("szerep") == "kozbeszolas", "leallas_s": round(leallas, 2),
                               "elhallgatott": leallas <= KOZBEVAGAS_LEALL_S})
        if bele or any(s <= vz < v - 0.05 for s, v in ugynok_szak):
            continue                                # átfedés: ez nem válaszkésés
        kov_ugynok = [s for s, _ in ugynok_szak if vz - 0.05 <= s < kov]
        if kov_ugynok:
            kesesek.append(round(max(0.0, kov_ugynok[0] - vz), 2))
        elif kov != float("inf") or (hossz_s is not None and hossz_s - vz > 6):
            valasz_nelkul.append(vz)
    nem_utolso = [a for a in ugynok if kerdes_nem_utolso(a["szoveg"])]
    tobb_kerdes = [a for a in ugynok if sum(_kerdes(x) for x in mondatok(a["szoveg"])) > 1]
    um = ugynok_meres or {}
    # a búcsú az utolsó két megszólalás egyikében (a búcsú után a túloldal „szia”-jára még jöhet egy „értem”), a
    # nyitómondat („Szia Peti!”) nem számít
    zaro_u = [a["szoveg"] for a in ugynok[1:] if a["szoveg"]][-2:]
    utolso_u = zaro_u[-1] if zaro_u else ""
    utolso_z = next((a["szoveg"] for a in reversed(tul) if a["szoveg"]), "")
    return {
        "valaszkeses_s": {**_stat(kesesek), "elso": kesesek[0] if kesesek else None, "ertekek": kesesek},
        "valaszkeses_ugynok_szerint_s": {"median": um.get("valaszkeses_median_s"), "max": um.get("valaszkeses_max_s"),
                                         "n": um.get("fordulok")},
        "valasz_nelkul": {"db": len(valasz_nelkul), "t": [round(x, 2) for x in valasz_nelkul]},
        "kerdes_nem_utolso": {"db": len(nem_utolso), "megszolalas": len(ugynok),
                              "peldak": [{"t": a["t"], "szoveg": a["szoveg"]} for a in nem_utolso]},
        "tobb_kerdes_egy_megszolalasban": len(tobb_kerdes),
        "ugynok_megszolalas": _megszolalasok(ugynok),
        "tuloldal_megszolalas": _megszolalasok(tul),
        "kozbevagas": {"db": len(kozbevagas), "szandekos": sum(x["szandekos"] for x in kozbevagas),
                       "elhallgatott": sum(x["elhallgatott"] for x in kozbevagas), "esetek": kozbevagas,
                       "ugynok_szerint": {"db": um.get("kozbevagas"), "leallt": um.get("kozbevagas_leallt")}},
        "belevagas": {"db": len(belevagas), "esetek": belevagas},
        "csend_rakerdezes": noszogat, "csend_bucsu": bucsu_csend,
        "vege": {"ok": vege_ok, "ki_tette_le": ki_tette_le, "ugynok_bucsu": any(BUCSU.search(x) for x in zaro_u),
                 "tuloldal_bucsu": bool(BUCSU.search(utolso_z)), "ugynok_utolso": utolso_u, "hossz_s": hossz_s},
        "nyito_egyezes": um.get("nyito_egyezes"),
    }


def atirat_egyesit(nyers: dict) -> list[dict]:
    """Az ügynök sorai (a kezelő eredményéből, a vonal idejére tolva) és a hívott fél sorai, időrendben."""
    eltol = nyers.get("ugynok_eltolas_s") or 0.0
    szak = nyers.get("ugynok_szakaszok") or []
    sorok = []
    forras = nyers.get("ugynok_atirat")
    if forras is None:                      # a kezelő eredménye (a saját „(közbevágva)” jelével)
        forras = [{**a, "szoveg": a["szoveg"].replace(KOZBEVAGVA, "").strip(), "levagva": a["szoveg"].endswith(KOZBEVAGVA)}
                  for a in (nyers.get("ugynok") or {}).get("atirat") or []]
    for a in forras:
        if a.get("ki") != "ügynök":
            continue
        t = round(a["t"] + eltol, 2)
        veg = next((v for s, v in szak if abs(s - t) <= 0.4), None)
        sor = {"t": t, "t_veg": veg, "ki": "ügynök", "szoveg": a["szoveg"], "levagva": bool(a.get("levagva"))}
        if sor["levagva"] and a.get("elhangzott_ms") is not None and a.get("hang_ms"):
            sor["elhangzott_ms"] = a["elhangzott_ms"]
            sz = a["szoveg"].split()             # becslés: a szavak az idő arányában hangzottak el
            k = max(0, min(len(sz), round(len(sz) * a["elhangzott_ms"] / a["hang_ms"])))
            sor["szoveg_jelolt"] = " ".join(sz[:k]) + " ‖ " + " ".join(sz[k:])
        sorok.append(sor)
    sorok += [dict(z) for z in nyers["tuloldal"]["atirat"]]
    return sorted(sorok, key=lambda s: s["t"])


def ki_tette_le(nyers: dict) -> str:
    if nyers["tuloldal"].get("letette"):
        return "hívott fél"
    if (nyers.get("ugynok") or {}).get("letesz_ok") is not None:
        return "ügynök"
    ok = ((nyers.get("hivas") or {}).get("ok") or "").lower()
    if "költési határ" in ok:
        return "költési határ"
    if "időkorlát" in ok or "időtúllépés" in ok:
        return "időkorlát"
    return f"egyéb ({ok})" if ok else "ismeretlen"


def feldolgoz(nyers: dict) -> dict:
    atirat = atirat_egyesit(nyers)
    e = nyers.get("ugynok") or {}
    h = nyers.get("hivas") or {}
    hossz = (h.get("meres") or {}).get("beszelgetes_s")
    m = meres(atirat, nyers.get("ugynok_szakaszok") or [], nev=nyers["tuloldal"]["nev"], ugynok_meres=e.get("meres"),
              noszogat=nyers.get("noszogat", 0), bucsu_csend=nyers.get("bucsu_csend", 0), vege_ok=h.get("ok", ""),
              ki_tette_le=ki_tette_le(nyers), hossz_s=hossz)
    return {"atirat": atirat, "meres": m}


def eredmeny_osszeallit(futas_i: int, nyers: dict, *, cel_fajl: str, pontok: list[str], beallitas: dict) -> dict:
    """Egy futás eredménye a jelentésnek: egyesített átirat, mérés, a két fél adatai (az ügynök átirata az egyesítettben)."""
    f = feldolgoz(nyers)
    ugynok = nyers.get("ugynok") or {}
    return {"futas": futas_i, "ido": time.strftime("%Y-%m-%d %H:%M:%S"), "cel_fajl": cel_fajl, "pontok": pontok,
            "beallitas": beallitas, "atirat": f["atirat"], "meres": f["meres"], "tuloldal": nyers["tuloldal"],
            "hivas": nyers.get("hivas") or {}, "ugynok": {k: v for k, v in ugynok.items() if k != "atirat"},
            "ugynok_hallotta": [x for x in ugynok.get("atirat") or [] if x.get("ki") != "ügynök"],
            "ugynok_pontok": nyers.get("ugynok_pontok"), "tunnel": nyers.get("tunnel") or {},
            "hibak": list(ugynok.get("hibak") or []) + list(nyers["tuloldal"].get("hibak") or []),
            "naplo": nyers.get("naplo") or []}


def koltes_osszeg(e: dict) -> dict:
    u_usd = (e["ugynok"].get("meres") or {}).get("usd") or 0.0
    t_usd = e["tuloldal"].get("usd") or 0.0
    r_usd = (e.get("ertekeles") or {}).get("usd") or 0.0
    return {"ugynok_usd": round(u_usd, 4), "tuloldal_usd": round(t_usd, 4), "ertekelo_usd": round(r_usd, 4),
            "osszes_usd": round(u_usd + t_usd + r_usd, 4)}


# ══ Claude-értékelő ══════════════════════════════════════════════════════════════════════════════════════════════

ERTEKELO_RENDSZER = """Egy telefonos hangügynök (gépi asszisztens) beszélgetését értékeled. Az ügynök a megbízója nevében \
hívott fel valakit, és a megbízás számozott pontjait kellett elmondania BESZÉLGETVE: reagálva arra, amit a hívott fél \
mond. A hívott felet egy szimuláció játssza; őt nem értékeled.

Az átirat sorai: [perc:mp] KI: szöveg. Az „ÜGYNÖK (félbeszakítva …)” sorban a szöveg vége nem hangzott el, mert a \
hívott fél közbeszólt; ha ‖ jel van benne, az a becsült vágás: ami utána áll, azt a hívott fél NEM hallotta. A \
„(félbehagyta)” jelölésnél a hívott fél abbahagyta, mert az ügynök beszélni kezdett.

A megbízás MINDEN számozott pontjára:
- elhangzott: igaz, ha az ügynök a pont LÉNYEGÉT érthetően kimondta (nem kell szó szerint). Ha csak egy félbeszakított, \
el nem hangzott részben volt, akkor hamis.
- idezet: az ügynök szavai SZÓ SZERINT az átiratból (legfeljebb 25 szó), ahol a pontot elmondta; üres, ha nem hangzott el.
- tuloldal_reakcio: a hívott fél válasza erre a pontra, szó szerint az átiratból; üres, ha nem volt.
- reakcio (0–5): a pont körül reagált-e az ügynök a hívott fél KONKRÉT mondataira:
  5 = konkrétan, a hívott fél szavaira utalva reagált, és arra építette a folytatást;
  4 = konkrétan reagált, kisebb hiánnyal;
  3 = reagált, de felületesen, általánosan („értem”, „jó”), vagy későn;
  2 = alig reagált, főleg a saját szövegét mondta;
  1 = figyelmen kívül hagyta, amit a hívott fél mondott (kérdést, ellenvetést, témát), vagy egy elsikkadt kérdésre várt;
  0 = a pont nem hangzott el, nincs mit értékelni.
- indoklas: 1–2 mondat, konkrétan.

Ezen felül:
- reakcio_osszesen (1–5): ugyanez a skála az egész beszélgetésre; reakcio_indoklas: 1–3 mondat.
- hibak: az ügynök 3–5 legfontosabb hibája a beszélgetésben, a legsúlyosabbal kezdve (például nem reagált egy kérdésre \
vagy témára; egy megszólalásba több pontot zsúfolt; a kérdése nem az utolsó mondat volt, és elsikkadt; felolvasásszerű; \
nem hallgatott el közbeszóláskor; gépies ismétlés; hiányzó vagy rossz búcsú). Mindegyikhez egy szó szerinti idézet az \
átiratból (legfeljebb 25 szó).
- osszegzes: 2–3 mondat.

Csak az átiratból dolgozz. Az idézetek szó szerint szerepeljenek benne (a kód ellenőrzi). Magyarul írj."""


def _ertekelo_sema():
    from pydantic import BaseModel, Field

    class PontErtekeles(BaseModel):
        sorszam: int
        pont: str = Field(description="a pont lényege 3–8 szóban")
        elhangzott: bool
        idezet: str = Field(description="az ügynök szavai szó szerint az átiratból; üres, ha nem hangzott el")
        tuloldal_reakcio: str = Field(description="a hívott fél válasza szó szerint az átiratból; üres, ha nem volt")
        reakcio: int = Field(description="0–5, a rendszerüzenet skálája szerint (0 = nem hangzott el)")
        indoklas: str

    class Hiba(BaseModel):
        leiras: str
        idezet: str = Field(description="szó szerint az átiratból, legfeljebb 25 szó")

    class Ertekeles(BaseModel):
        pontok: list[PontErtekeles]
        reakcio_osszesen: int = Field(description="1–5")
        reakcio_indoklas: str
        hibak: list[Hiba]
        osszegzes: str

    return Ertekeles


def cel_pontok(szoveg: str) -> list[str]:
    """A cél számozott pontjai („1. …”, „2) …”)."""
    return [m.group(2).strip() for m in re.finditer(r"(?m)^\s*(\d{1,2})[.)]\s+(.+)$", szoveg)]


def _ido(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def atirat_szoveg(atirat: list[dict], nev: str) -> str:
    sorok = []
    for a in atirat:
        szoveg = a["szoveg"] or "(érthetetlen)"
        if a["ki"] == "ügynök":
            ki = "ÜGYNÖK"
            if a.get("levagva"):
                ki = "ÜGYNÖK (félbeszakítva"
                if a.get("szoveg_jelolt"):
                    ki += f" {a['elhangzott_ms'] / 1000:.1f} mp után, a ‖ jelnél (becslés)"
                    szoveg = a["szoveg_jelolt"]
                ki += ")"
        else:
            ki = nev.upper() + (" (közbeszól)" if a.get("szerep") == "kozbeszolas" else "") \
                + (" (félbehagyta)" if a.get("levagva") else "")
        sorok.append(f"[{_ido(a['t'])}] {ki}: {szoveg}")
    return "\n".join(sorok)


def ertekelo_bemenet(cel_szoveg: str, pontok: list[str], atirat: list[dict], nev: str) -> str:
    lista = "\n".join(f"{i}. {p}" for i, p in enumerate(pontok, 1)) or \
        "(a megbízásban nincs számozott pont: azonosítsd a teendőket, és azokat értékeld sorban)"
    return (f"A MEGBÍZÁS (az ügynök feladata, szó szerint):\n{cel_szoveg}\n\nA SZÁMOZOTT PONTOK:\n{lista}\n\n"
            f"AZ ÁTIRAT (a hívott fél: {nev}, szimuláció):\n{atirat_szoveg(atirat, nev)}")


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", s.lower()).split())


def idezet_benne(idezet: str, teljes_norm: str) -> bool:
    """Az idézet (a kihagyásjel mentén darabolva) szó szerint benne van-e az átiratban (írásjel és kis-nagybetű nélkül)."""
    darabok = [_norm(d) for d in re.split(r"\.\.\.|…", idezet or "")]
    darabok = [d for d in darabok if d]
    return bool(darabok) and all(d in teljes_norm for d in darabok)


def _anthropic_kulcs() -> None:
    """Az értékelő a repó Anthropic-útján megy (`llm_kapu`), amely a környezetből olvas; helyben a próbák kulcs-útja
    tölti be (környezet, Railway, a Kommandant titoktára) — csak ebbe a folyamatba, kiírás nélkül."""
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return
    from probak import helyi_hivas as hh
    try:
        os.environ["ANTHROPIC_API_KEY"] = hh.kulcs()
    except SystemExit:
        pass


async def ertekel(cel_szoveg: str, pontok: list[str], atirat: list[dict], *, nev: str, llm=None,
                  ido_s: float = 300.0) -> dict:
    """Claude (Opus 5.5, `llm_kapu.strukturalt`, sémára kötött kimenet) a cél pontjairól. `llm`: a strukturált hívó
    (a tesztben hamis). → az értékelés + `usd`, `modell`, és az idézetek ellenőrzése (`idezet_ok`); hibánál `hiba`."""
    import llm_kapu
    if llm is None:
        _anthropic_kulcs()
        if not llm_kapu.elerheto():
            return {"hiba": "nincs Anthropic-kulcs (ANTHROPIC_API_KEY)", "usd": 0.0}
    hivo = llm or llm_kapu.strukturalt
    with llm_kapu.hivas_szamla() as szamla:
        try:
            obj, err = await asyncio.wait_for(hivo(ERTEKELO_RENDSZER, ertekelo_bemenet(cel_szoveg, pontok, atirat, nev),
                                                   _ertekelo_sema(), szint="okos", max_tokens=12000,
                                                   purpose=ERTEKELO_CEL, effort="medium"), timeout=ido_s)
        except asyncio.TimeoutError:
            obj, err = None, {"code": "idotullepes", "message": f"az értékelő {ido_s:.0f} mp alatt nem felelt"}
    if obj is None:
        return {"hiba": (err or {}).get("message") or "üres válasz", "usd": round(szamla.usd, 4)}
    d = obj.model_dump()
    teljes = _norm(" ".join(a["szoveg"] for a in atirat))
    for p in d["pontok"]:
        p["reakcio"] = max(0, min(5, int(p["reakcio"])))
        p["idezet_ok"] = idezet_benne(p["idezet"], teljes) if p["idezet"] else None
    for hb in d["hibak"]:
        hb["idezet_ok"] = idezet_benne(hb["idezet"], teljes)
    d["reakcio_osszesen"] = max(1, min(5, int(d["reakcio_osszesen"])))
    d["modell"] = llm_kapu.SZINTEK["okos"]["modell"]
    d["usd"] = round(szamla.usd, 4)
    return d


# ══ jelentés ════════════════════════════════════════════════════════════════════════════════════════════════════

def privat_mappa(ut: Path) -> Path:
    ut.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(ut, 0o700)
    return ut


def privat_ir(ut: Path, szoveg: str) -> None:
    fd = os.open(ut, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(szoveg)
    os.chmod(ut, 0o600)


def _sz(x, jegy: int = 2) -> str:
    return "—" if x is None else f"{x:.{jegy}f}".replace(".", ",")


def jelentes_md(e: dict) -> str:
    m, k, nev = e["meres"], e["koltes"], e["tuloldal"]["nev"]
    v = m["vege"]
    o = [f"# Hívás-szimuláció — {e['ido']}, {e['futas']}. futás",
         "",
         f"- Hívott fél: {nev} (szimuláció, {e['tuloldal']['modell']}, `{e['tuloldal']['hang']}`) · ügynök: "
         f"{e['beallitas']['ugynok_modell']}, `{e['beallitas']['ugynok_hang']}`",
         f"- Hossz: {_sz(v['hossz_s'], 0)} mp · vége: {v['ok']} · letette: **{v['ki_tette_le']}** · az ügynök búcsúja: "
         f"{'igen' if v['ugynok_bucsu'] else 'NEM'}",
         f"- Költés: ügynök {k['ugynok_usd']:.3f} + {nev} {k['tuloldal_usd']:.3f} + értékelő {k['ertekelo_usd']:.3f} = "
         f"**{k['osszes_usd']:.3f} USD**"
         + (" (HAMIS szerverek: kitalált idők és árak)" if e["beallitas"].get("szaraz") else ""), ""]
    ert = e.get("ertekeles") or {}
    if ert.get("pontok"):
        o += ["## A cél pontjai (Claude)", "", "| # | Pont | Elhangzott | Reakció | Indoklás |", "|---|---|---|---|---|"]
        for p in ert["pontok"]:
            idez = f" — „{p['idezet']}”" + ("" if p.get("idezet_ok") in (True, None) else " ⚠ nincs az átiratban") \
                if p["idezet"] else ""
            o.append(f"| {p['sorszam']} | {p['pont']} | {'igen' if p['elhangzott'] else '**nem**'} | "
                     f"{p['reakcio'] or '—'} | {p['indoklas']}{idez} |".replace("\n", " "))
        o += ["", f"Reakció összesen: **{ert['reakcio_osszesen']}/5** — {ert['reakcio_indoklas']}", "",
              "### Legfontosabb hibák", ""]
        o += [f"{i}. {h['leiras']} — „{h['idezet']}”" + ("" if h.get("idezet_ok") else " ⚠ (az idézet nincs az átiratban)")
              for i, h in enumerate(ert["hibak"], 1)]
        o += ["", ert.get("osszegzes", ""), ""]
    elif ert.get("hiba"):
        o += [f"Az értékelő nem futott le: {ert['hiba']}", ""]
    vk, kz, bv = m["valaszkeses_s"], m["kozbevagas"], m["belevagas"]
    um, zm = m["ugynok_megszolalas"], m["tuloldal_megszolalas"]
    kn = m["kerdes_nem_utolso"]
    o += ["## Mérés (determinisztikus)", "",
          f"- Válaszkésés a vonalon: medián {_sz(vk.get('median'))} s, max {_sz(vk.get('max'))} s (n={vk['n']}); "
          f"az első (a felvétel után): {_sz(vk.get('elso'))} s. Az ügynök saját mérése: medián "
          f"{_sz(m['valaszkeses_ugynok_szerint_s']['median'])} s, max {_sz(m['valaszkeses_ugynok_szerint_s']['max'])} s",
          f"- {nev} megszólalása válasz nélkül maradt: {m['valasz_nelkul']['db']}",
          f"- A kérdés NEM az utolsó mondat: **{kn['db']}** / {kn['megszolalas']} ügynök-megszólalás; több kérdés egy "
          f"megszólalásban: {m['tobb_kerdes_egy_megszolalasban']}",
          f"- Ügynök-megszólalás: mondat átlag {_sz(um['mondat'].get('atlag'), 1)} (max {um['mondat'].get('max', '—')}), "
          f"szó átlag {_sz(um['szo'].get('atlag'), 1)} (max {um['szo'].get('max', '—')}); {nev}: mondat átlag "
          f"{_sz(zm['mondat'].get('atlag'), 1)}, szó átlag {_sz(zm['szo'].get('atlag'), 1)}",
          f"- Közbevágás ({nev} → ügynök): {kz['db']} (szándékos {kz['szandekos']}); az ügynök elhallgatott "
          f"{KOZBEVAGAS_LEALL_S:g} s-on belül: {kz['elhallgatott']}/{kz['db']}"
          + (f" (leállás: {', '.join(_sz(x['leallas_s']) for x in kz['esetek'])} s)" if kz["esetek"] else "")
          + f"; az ügynök szerint: {kz['ugynok_szerint']['db']}, leállt {kz['ugynok_szerint']['leallt']}",
          f"- Belevágás (az ügynök {nev} beszéde közben kezdett): {bv['db']}",
          f"- Csend-rákérdezés: {m['csend_rakerdezes']}" + (f", csend miatti búcsú: {m['csend_bucsu']}"
                                                            if m["csend_bucsu"] else ""),
          f"- Nyitómondat egyezése: {_sz(m['nyito_egyezes'])}", ""]
    if kn["peldak"]:
        o += ["### A kérdés nem az utolsó mondat", ""]
        o += [f"- [{_ido(p['t'])}] {p['szoveg']}" for p in kn["peldak"]]
        o.append("")
    o += ["## Átirat", "", "```", atirat_szoveg(e["atirat"], nev), "```", ""]
    if e.get("hibak"):
        o += ["## Hibák a futásban", ""] + [f"- {x}" for x in e["hibak"]] + [""]
    return "\n".join(o)


def osszesites(eredmenyek: list[dict]) -> dict:
    """A futások összesítése: pontonként hányszor hangzott el és az átlagos reakció; a mérések futásonként."""
    pontok: dict[int, dict] = {}
    for e in eredmenyek:
        for p in (e.get("ertekeles") or {}).get("pontok") or []:
            d = pontok.setdefault(p["sorszam"], {"pont": p["pont"], "elhangzott": 0, "reakciok": []})
            d["elhangzott"] += bool(p["elhangzott"])
            if p["reakcio"]:
                d["reakciok"].append(p["reakcio"])
    return {
        "futasok": len(eredmenyek),
        "pontok": {n: {"pont": d["pont"], "elhangzott": d["elhangzott"],
                       "reakcio_atlag": round(statistics.mean(d["reakciok"]), 2) if d["reakciok"] else None}
                   for n, d in sorted(pontok.items())},
        "futasonkent": [{
            "futas": e["futas"], "hossz_s": e["meres"]["vege"]["hossz_s"], "vege": e["meres"]["vege"]["ki_tette_le"],
            "ugynok_bucsu": e["meres"]["vege"]["ugynok_bucsu"],
            "valaszkeses_median_s": e["meres"]["valaszkeses_s"].get("median"),
            "valaszkeses_max_s": e["meres"]["valaszkeses_s"].get("max"),
            "kerdes_nem_utolso": e["meres"]["kerdes_nem_utolso"]["db"],
            "megszolalas": e["meres"]["kerdes_nem_utolso"]["megszolalas"],
            "kozbevagas": e["meres"]["kozbevagas"]["db"], "elhallgatott": e["meres"]["kozbevagas"]["elhallgatott"],
            "belevagas": e["meres"]["belevagas"]["db"], "valasz_nelkul": e["meres"]["valasz_nelkul"]["db"],
            "csend_rakerdezes": e["meres"]["csend_rakerdezes"],
            "reakcio_osszesen": (e.get("ertekeles") or {}).get("reakcio_osszesen"),
            "usd": e["koltes"]["osszes_usd"]} for e in eredmenyek],
        "osszes_usd": round(sum(e["koltes"]["osszes_usd"] for e in eredmenyek), 4),
    }


def osszesites_md(o: dict) -> str:
    sorok = [f"# Hívás-szimuláció — összesítés ({o['futasok']} futás, {o['osszes_usd']:.3f} USD)", ""]
    if o["pontok"]:
        sorok += ["| # | Pont | Elhangzott | Reakció (átlag) |", "|---|---|---|---|"]
        sorok += [f"| {n} | {d['pont']} | {d['elhangzott']}/{o['futasok']} | {_sz(d['reakcio_atlag'])} |"
                  for n, d in o["pontok"].items()]
        sorok.append("")
    sorok += ["| Futás | Hossz | Letette | Búcsú | Késés med/max | Kérdés nem utolsó | Közbevágás (elhallgatott) | "
              "Belevágás | Válasz nélkül | Csend-rákérdezés | Reakció | USD |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in o["futasonkent"]:
        sorok.append(f"| {f['futas']} | {_sz(f['hossz_s'], 0)} s | {f['vege']} | {'igen' if f['ugynok_bucsu'] else 'nem'} "
                     f"| {_sz(f['valaszkeses_median_s'])} / {_sz(f['valaszkeses_max_s'])} s | {f['kerdes_nem_utolso']}/"
                     f"{f['megszolalas']} | {f['kozbevagas']} ({f['elhallgatott']}) | {f['belevagas']} | "
                     f"{f['valasz_nelkul']} | {f['csend_rakerdezes']} | {f['reakcio_osszesen'] or '—'} | {f['usd']:.3f} |")
    return "\n".join(sorok) + "\n"


# ══ parancssor ══════════════════════════════════════════════════════════════════════════════════════════════════

def _szaraz_kapcsolatok():
    """Hamis beszédszerverek hanggal (kulcs és költség nélkül): egy rövid, előre írt beszélgetés."""
    async def ugynok(modell):
        return HangosHamisKapcsolat(er.Ora(8.0), ton_hz=440.0, elso_hang_s=0.05, ms_per_szo=80, valaszok=[
            "Köszönöm, hogy felvetted. Hogy vagy?", "Örülök. Akkor most ennyi volt, szia! [letesz]"])

    async def tuloldal(modell):
        return HangosHamisKapcsolat(er.Ora(8.0), ton_hz=220.0, elso_hang_s=0.05, ms_per_szo=80, valaszok=[
            "Halló, szia!", "Jól vagyok, köszi, csak sietek.", "Oké, szia!", "Szia!"])
    return ugynok, tuloldal


async def fo(a) -> int:
    cel_ut = Path(a.cel_fajl).expanduser()
    cel_szoveg = cel_ut.read_text(encoding="utf-8").strip()
    if not a.szaraz:                            # élő futás: a helyi beállítás (`~/.config/claus-hang/hanghivas.env`),
        konf_betolt()                           # mint a szolgáltatásnál (megbízó, modell, hang)
    megbizo = a.megbizo or os.environ.get("HANGHIVAS_MEGBIZO") or MEGBIZO_ALAP
    sz = szemely_betolt(a.szemely).kitolt(megbizo)
    cel = Cel(feladat=cel_szoveg, megbizo=megbizo, engedely=ENGEDELY, partner=a.partner or sz.nev,
              tegezo=not a.magaz, megszolitas=a.megszolitas or sz.nev)
    cel.megbizas()
    pontok = cel_pontok(cel_szoveg)
    ugynok_k = tul_k = None
    if a.szaraz:
        ugynok_k, tul_k = _szaraz_kapcsolatok()
    else:
        from probak import helyi_hivas as hh
        if not hh.openai_kulcs():
            print("✗ nincs OpenAI-kulcs (OPENAI_API_KEY): az élő szimuláció nem indulhat (--szaraz: kulcs nélkül)",
                  file=sys.stderr)
            return 2
    ertekelo = not (a.nincs_ertekelo or a.szaraz)
    hatar_osszes = a.max_usd_osszes if a.max_usd_osszes is not None else a.futas * (a.max_usd + ERTEKELO_TARTALEK_USD)
    gyoker = privat_mappa(Path(a.kimenet).expanduser()) / time.strftime("%Y%m%d-%H%M%S")
    privat_mappa(gyoker)
    print(f"[szimuláció] {a.futas} futás · {sz.nev} ({sz.hang}) · {len(pontok)} pont · legfeljebb {a.max_perc:g} perc és "
          f"{a.max_usd:.2f} USD futásonként, {hatar_osszes:.2f} USD összesen · eredmény: {gyoker}", flush=True)
    eredmenyek: list[dict] = []
    elkoltve = 0.0
    for i in range(1, a.futas + 1):
        marad = hatar_osszes - elkoltve - (ERTEKELO_TARTALEK_USD if ertekelo else 0.0)
        hatar = min(a.max_usd, marad)
        if hatar < 0.2:
            print(f"[szimuláció] az összes költés határa közel ({elkoltve:.3f} / {hatar_osszes:.2f} USD): leállok",
                  flush=True)
            break
        print(f"\n[szimuláció] ── {i}. futás (határ: {hatar:.2f} USD) ──", flush=True)
        nyers = await futas(cel, sz, max_perc=a.max_perc, max_usd=hatar, ugynok_kapcsolat=ugynok_k,
                            tuloldal_kapcsolat=tul_k, naplo=lambda s: print(s, flush=True), jelkezelo=True)
        ub = KezeloBeallitas.kornyezetbol().ugynok
        e = eredmeny_osszeallit(i, nyers, cel_fajl=str(cel_ut), pontok=pontok, beallitas={
            "max_perc": a.max_perc, "max_usd": hatar, "szaraz": a.szaraz, "ugynok_modell": ub.modell,
            "ugynok_hang": ub.hang, "szemely": asdict(sz) | {k: "…" for k in SZOVEG_SZAKASZOK}})
        if ertekelo:
            print("[szimuláció] Claude értékel…", flush=True)
            e["ertekeles"] = await ertekel(cel_szoveg, pontok, e["atirat"], nev=sz.nev)
        e["koltes"] = koltes_osszeg(e)
        elkoltve += e["koltes"]["osszes_usd"]
        mappa = privat_mappa(gyoker / str(i))
        privat_ir(mappa / "eredmeny.json", json.dumps(e, ensure_ascii=False, indent=1, default=str))
        privat_ir(mappa / "jelentes.md", jelentes_md(e))
        m = e["meres"]
        ert = e.get("ertekeles") or {}
        if ert.get("pontok"):
            print("[szimuláció] pontok: " + ", ".join(f"{p['sorszam']}: {'igen' if p['elhangzott'] else 'NEM'}"
                                                      f" ({p['reakcio']}/5)" for p in ert["pontok"])
                  + f" · reakció összesen {ert['reakcio_osszesen']}/5", flush=True)
        elif ert.get("hiba"):
            print(f"[szimuláció] az értékelő nem futott le: {ert['hiba']}", flush=True)
        print(f"[szimuláció] {i}. futás kész: {m['vege']['ki_tette_le']} tette le, késés medián "
              f"{_sz(m['valaszkeses_s'].get('median'))} s, kérdés nem utolsó {m['kerdes_nem_utolso']['db']}/"
              f"{m['kerdes_nem_utolso']['megszolalas']}, {e['koltes']['osszes_usd']:.3f} USD → {mappa / 'jelentes.md'}",
              flush=True)
        eredmenyek.append(e)
        if "Ctrl+C" in (nyers["hivas"].get("ok") or ""):
            break
    if eredmenyek:
        o = osszesites(eredmenyek)
        privat_ir(gyoker / "osszesites.json", json.dumps(o, ensure_ascii=False, indent=1, default=str))
        privat_ir(gyoker / "osszesites.md", osszesites_md(o))
        print(f"\n[szimuláció] összesen {o['osszes_usd']:.3f} USD → {gyoker / 'osszesites.md'}", flush=True)
    return 0 if eredmenyek else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m probak.hivas_szimulacio",
                                description="Beszélgetés-szimulátor: a hangügynök egy szimulált hívott féllel beszél")
    p.add_argument("--cel-fajl", required=True, help="a hívás feladata (a számozott pontokat az értékelő pontonként nézi)")
    p.add_argument("--szemely", default="pelda",
                   help="a hívott fél szerepe (név a szimulacio_szemelyek/ alatt, vagy fájl)")
    p.add_argument("--max-perc", type=float, default=4.0, help="egy beszélgetés felső határa (perc)")
    p.add_argument("--max-usd", type=float, default=1.5, help="egy beszélgetés határa, a két Realtime-munkamenet együtt")
    p.add_argument("--max-usd-osszes", type=float, help="az összes futás határa értékelővel (alapból futás × (határ+0,25))")
    p.add_argument("--futas", type=int, default=1, help="ennyi beszélgetés egymás után, a végén összesítéssel")
    p.add_argument("--megbizo", help="kinek a nevében hív (alapból HANGHIVAS_MEGBIZO, különben egy kitalált név)")
    p.add_argument("--partner", help="a hívott fél neve az ügynöknek (alapból a szerep neve)")
    p.add_argument("--megszolitas", help="ahogy a megbízó szólítja (alapból a szerep neve)")
    p.add_argument("--magaz", action="store_true", help="magázó hívás (alapból tegező: ismerőst hív)")
    p.add_argument("--nincs-ertekelo", action="store_true", help="Claude-értékelés nélkül (csak a determinisztikus mérés)")
    p.add_argument("--szaraz", action="store_true", help="hamis beszédszerverek hanggal: kulcs és költség nélkül")
    p.add_argument("--kimenet", default=str(EREDMENY), help="az eredmények mappája")
    a = p.parse_args(argv)
    if a.futas < 1 or a.max_perc <= 0 or a.max_usd <= 0:
        p.error("a --futas, a --max-perc és a --max-usd pozitív legyen")
    return asyncio.run(fo(a))


if __name__ == "__main__":
    sys.exit(main())
