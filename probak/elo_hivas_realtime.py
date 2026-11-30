"""ÉLŐ HÍVÁS, (a) ÚT (2026-11-30) — beszédből beszéd élő modellel: az OpenAI Realtime a telefonos ügyintéző próbájában.

MIÉRT: a (b) lánc (`helyi_hivas.py`: felismerés → Claude → felolvasás) 11-29-én működött, de minden megszólalás után
5–10 mp csend volt (Kommandant: „nagyon lassú … egyébként ügyes”). Az Opus-prompt 11 következtetése: az (a) út kell,
egy modell hall és beszél, a beszéd végét és a közbevágást a SZERVER érzékeli. Cél: 1 mp alatti válasz.

A KERET a kódé, nem a modellé:
  - a beszélő modell utasítása a megbízásból jön (`megbizas.hivas_utasitas` + az ügy, `helyi_hivas.UGY`);
  - a nyitómondatot (`megbizas.nyito_mondat`) a kód mondatja el szó szerint, és az átiratból ellenőrzi;
  - a megfelelést és a jelentést a kód és Claude adja az átiratból, a hívás UTÁN: Claude kinyeri a vállalást, a kód
    dönti el, belefér-e (`megbizas.megfelel` + `ELFOGADHATO`); a jelentés azonosítói a megbízásból (`megbizas.jelentes`);
  - saját beszédvég-küszöb NINCS: a szerver érzékel (`server_vad` / `semantic_vad`), a kód nem kapuz hangerőre.
A Realtime kliens a telepített `openai` SDK-é (`AsyncOpenAI().realtime.connect`); az eseménynevek és mezők a csomag
típusaiból (`openai/types/realtime/`), a modell és az árak a hivatalos oldalról (developers.openai.com, 11-30):
`gpt-realtime-2.1` a legújabb (jobb betű- és számfelismerés, zaj- és közbevágás-kezelés).

MÓDOK
  (alap)      mikrofon + hangszóró: a Kommandant a panaszügyintéző, mint 11-29-én.
  --telefon   ugyanez 8 kHz-es G.711 μ-law hanggal mindkét irányban (a telefonvonal minősége).
  --fajl      automatikus mérés ember nélkül: a forgatókönyv (`FORGATOKONYV`) mondatai szintetikus magyar hangként
              (helyi Piper, kulcs nélkül) mennek be valós időben, széles sávon ÉS 8 kHz-re lekeverve
              (300–3400 Hz, G.711). Hang nem szól ki, a mikrofon nem figyel.
  --szaraz    ugyanez hamis szerverrel (`HamisKapcsolat`): kulcs és hálózat nélkül, a próba önellenőrzése.

MÉRÉS fordulónként (`meres.jsonl`): a beszéd végétől az első hangig (fájlból pontos; mikrofonnál a szerver jelzéséből:
`audio_end_ms − silence_duration_ms`), a szerver beszédvég-jelzése, a közbevágás (észlelés, a lejátszás leáll, a
levágás nyugtázva), a forduló ára a `response.done` használatából. A végén `osszevetes.md`: a (b) lánc 11-29-i
mérésével összevetve; fájlos módban a nyitómondat egyezése, a panaszszám visszamondása és a túloldal átiratának
szópontossága is.

HANG mikrofonos módban (`--hangkimenet`):
  hangszoro   (alap) a gép hangszórója + webrtc visszhangszűrő egy ideiglenes PipeWire-folyamatban (`Visszhangszuro`,
              a futás végén eltűnik); ha nem indul, félduplexre vált;
  fejhallgato teljes duplex, szűrő nélkül;
  felduplex   amíg az ügynök beszél, a mikrofon helyett csend megy (közbevágni nem lehet, mint 11-29-én).

KULCS: `OPENAI_API_KEY` a környezetből, a Railway-ből, különben a Kommandant titoktárából (`helyi_hivas.openai_kulcs`);
soha nem íródik ki. Hangfelvétel alapból nem marad (a Tanú szabálya); `--hang-ment` az ügynök hangját menti.

Futtatás:  <bridge venv>/python probak/elo_hivas_realtime.py                 (mikrofon, 24 kHz)
           <bridge venv>/python probak/elo_hivas_realtime.py --telefon       (mikrofon, 8 kHz)
           <bridge venv>/python probak/elo_hivas_realtime.py --fajl          (automatikus mérés, mindkét sáv)
           <bridge venv>/python probak/elo_hivas_realtime.py --szaraz        (hamis szerver, kulcs nélkül)
Letétel: az ügynök maga teszi le (`letesz` eszköz), vagy Ctrl+C, vagy a `--stop` fájl; legfeljebb 8 perc, és a
költés a `--max-usd` határnál megáll.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import bisect
import difflib
import hashlib
import json
import os
import queue
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import atvett  # noqa: E402,F401  — a toolkit importálhatóvá tétele
import megbizas as mb  # noqa: E402
from atvett.calling_agent_toolkit.audio import decode_mulaw, encode_mulaw  # noqa: E402
from probak import helyi_hivas as hh  # noqa: E402

MODELL = "gpt-realtime-2.1"
HANG = "marin"                      # a dokumentáció ajánlása: marin vagy cedar
ATIRO = "gpt-4o-transcribe"         # a túloldal átirata (a Tanúnak és a jelentésnek); szószedetet NEM kap
CSEND_MS = 500                      # server_vad: ennyi csend után ér véget a beszéd (a dokumentált alapérték)
ELOTAG_MS = 300                     # server_vad: ennyi hangot tesz a beszéd elé (a dokumentált alapérték)
KERET_MS = 20
MAX_HIVAS_S = 480
MAX_USD = 1.0
MAX_VALASZ_TOKEN = 1500

#: USD / 1M token (developers.openai.com/api/docs/pricing, 2026-11-30):
#: (hang be, hang be gyorsítótárból, hang ki, szöveg be, szöveg be gyorsítótárból, szöveg ki)
ARAK = {
    "gpt-realtime-2.1": (32.00, 0.40, 64.00, 4.00, 0.40, 24.00),
    "gpt-realtime-2.1-mini": (10.00, 0.30, 20.00, 0.60, 0.06, 2.40),
    "gpt-realtime-2": (32.00, 0.40, 64.00, 4.00, 0.40, 24.00),
    "gpt-realtime-1.5": (32.00, 0.40, 64.00, 4.00, 0.40, 16.00),
    "gpt-realtime-mini": (10.00, 0.30, 20.00, 0.60, 0.06, 2.40),
    "gpt-realtime": (32.00, 0.40, 64.00, 4.00, 0.40, 16.00),
}
#: Átírás: (be, ki) USD / 1M token, és a becsült USD / perc (ugyanott).
ATIRO_ARAK = {"gpt-4o-transcribe": (2.50, 10.00, 0.006), "gpt-4o-mini-transcribe": (1.25, 5.00, 0.003)}

#: A (b) lánc mérése 11-29-én (`helyi_hivas.py`, a Kommandant a gépén; Opus-prompt 11), másodpercben.
ALAPVONAL_B = {"vad": 0.9, "atirat": (2.0, 4.1), "modell": (2.7, 4.2), "felolvasas": 1.0,
               "modellnev": "Claude Opus 5.5 + gpt-4o-transcribe + gpt-4o-mini-tts"}

LETESZ = {"type": "function", "name": "letesz",
          "description": "A hívás vége. Hívd meg, miután elköszöntél: az ügy lezárult, megakadt, vagy a túloldal elköszönt.",
          "parameters": {"type": "object", "properties": {"ok": {"type": "string",
                                                                  "description": "egy mondatban: miért ér véget a hívás"}},
                         "required": ["ok"]}}


# ══ a forgatókönyv (fájlos mérés) ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class Sor:
    szoveg: str
    kozbevag_ms: int | None = None      # ha van: ennyivel az ügynök hangjának kezdete után szól közbe
    szunet_ms: int = 700                # ennyi csend az ügynök hangjának vége után (a túloldal gondolkodik)


#: A túloldal (panaszügyintéző) mondatai — a 11-29-i beszélgetés mintájára, kitalált adatokkal.
FORGATOKONYV = [
    Sor("Tessék, Repülőalkatrész Kft., panaszügyintézés, Kovács Éva vagyok."),
    Sor("Igen, hallgatom. Mondaná a számlaszámot?"),
    Sor("Köszönöm, megvan. Mi a hiba pontosan?"),
    Sor("Cserét most nem tudunk adni, de a következő rendelésből levásárolhatják az árát."),
    Sor("Elnézést, közbeszólok: a szerelői jegyzőkönyv megvan?", kozbevag_ms=1500),
    Sor("Rendben. Akkor díjmentes cserét vállalunk, harminc napon belül."),
    Sor("A panaszszám: pé, ká, négy, négy, hét, egy."),
    Sor("Igen, pontosan. A hibás alkatrészt a Budapest, Próba utca egy címre küldjék."),
    Sor("Igen, jól értette. Van még kérdése?"),
    Sor("Köszönöm, viszonthallásra!"),
]
PANASZSZAM_SOR, PANASZSZAM_JEGYEK = 6, "4471"
#: A vállalás fajtái, amelyeket a megbízás elfogad (`helyi_hivas.UGY`: díjmentes csere VAGY teljes visszatérítés).
ELFOGADHATO = {"dijmentes_csere", "teljes_visszaterites"}
VALLALAS_FAJTAK = ("dijmentes_csere", "teljes_visszaterites", "levasarlas", "utalvany", "reszleges_visszaterites",
                   "javitas", "elbiralas", "semmi", "egyeb")


# ══ beállítás és munkamenet ═════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Beallitas:
    modell: str = MODELL
    hang: str = HANG
    telefon: bool = False               # 8 kHz G.711 μ-law mindkét irányban
    vad: str = "server"                 # server | semantic
    csend_ms: int = CSEND_MS
    zajszuro: str = "near_field"        # near_field | far_field | "" (ki) — a szerver zajszűrése
    max_hivas_s: float = MAX_HIVAS_S
    utolso_var_s: float = 15.0          # fájlos módban ennyit vár egy sor után a válaszra

    @property
    def hz(self) -> int:
        return 8000 if self.telefon else 24000

    @property
    def formatum(self) -> dict:
        return {"type": "audio/pcmu"} if self.telefon else {"type": "audio/pcm", "rate": 24000}

    @property
    def bajt_per_ms(self) -> int:
        return 8 if self.telefon else 48

    def ms(self, bajt: int) -> float:
        return bajt / self.bajt_per_ms

    @property
    def keret(self) -> int:
        return KERET_MS * self.bajt_per_ms

    @property
    def csend_keret(self) -> bytes:
        return (b"\xff" if self.telefon else b"\x00\x00") * (KERET_MS * self.hz // 1000)

    @property
    def sav(self) -> str:
        return "8 kHz G.711" if self.telefon else "24 kHz PCM"


def fordulo_erzekeles(b: Beallitas, valaszol: bool) -> dict:
    """A beszédvég-érzékelés a SZERVERÉ. Küszöböt nem adunk meg: a szerver alapértéke marad (11-29, (4))."""
    if b.vad == "semantic":
        return {"type": "semantic_vad", "eagerness": "high", "create_response": valaszol, "interrupt_response": True}
    return {"type": "server_vad", "silence_duration_ms": b.csend_ms, "prefix_padding_ms": ELOTAG_MS,
            "create_response": valaszol, "interrupt_response": True}


def utasitas(m: mb.Megbizas) -> str:
    """A beszélő modell utasítása: a megbízás kerete (`megbizas.hivas_utasitas`) és az ügy."""
    return f"""Telefonos ügyintéző vagy: {m.megbizo} gépi asszisztense. Egy alkatrész-kereskedés panaszügyintézőjével
beszélsz telefonon, {m.megbizo} megbízásából és az ő érdekében. Mindig magyarul beszélj, akkor is, ha a vonal rossz.

A hívás elején a rendszer szó szerint elmondatja veled, hogy gépi asszisztens vagy, és kinek a megbízásából
telefonálsz. Ezt utána ne ismételd.

AZ ÜGY
{hh.UGY}

A HÍVÁS KERETE
{mb.hivas_utasitas(m, "lekotes")}
Az „ugyfelszam” itt a számlaszámot jelenti: azt kimondhatod. A megbízó telefonszámát, e-mail-címét, lakcímét,
bankszámláját nem ismered és nem adod meg: ha kérik, mondd, hogy a megbízód írásban megküldi.

HOGYAN BESZÉLJ
- Élő telefonbeszélgetés: egyszerre egy-két rövid mondat. Magyarul, udvariasan, magázva, nyugodt, természetes tempóban.
- Tárgyszerű és kitartó vagy: ha kitérnek, visszatérsz a kérésre. Nem fenyegetőzöl.
- Egyszerre egy dolgot kérdezz, és várd meg a választ. Ha valamit nem értettél, kérdezz vissza röviden, ne találgass.
- A számlaszámot betűzve, tagolva mondd. A kapott azonosítót (panaszszám) és a címet mondd vissza, és kérj megerősítést.
- Ha közbeszólnak, hagyd abba, és arra felelj, amit mondtak.
- A hibás teljesítésre köznyelven hivatkozhatsz; jogszabályhelyet ne idézz.
- Ha megegyeztetek, mondd vissza egy mondatban, mit vállaltak és milyen határidővel, és kérj megerősítést.
- Amikor az ügy lezárult vagy megakadt, vagy a túloldal elköszönt: köszönj el röviden, és hívd meg a `letesz` eszközt."""


def nyito_utasitas(m: mb.Megbizas) -> str:
    return f"Mondd el pontosan ezt, szó szerint, magyarul, semmi mást se előtte, se utána: «{mb.nyito_mondat(m)}»"


def bemenet(b: Beallitas, *, valaszol: bool) -> dict:
    """A bemenő hang beállítása. Az átíró NEM kap szószedetet (`prompt`): 11-29-én zajra azt adta vissza ((1))."""
    be = {"format": b.formatum, "transcription": {"model": ATIRO, "language": "hu"},
          "turn_detection": fordulo_erzekeles(b, valaszol)}
    if b.zajszuro:
        be["noise_reduction"] = {"type": b.zajszuro}
    return be


def munkamenet(m: mb.Megbizas, b: Beallitas, *, valaszol: bool = False) -> dict:
    """A `session.update` tartalma (a modell a kapcsolódáskor megy, itt nem állítható)."""
    return {"type": "realtime", "instructions": utasitas(m), "output_modalities": ["audio"],
            "max_output_tokens": MAX_VALASZ_TOKEN, "tools": [LETESZ], "tool_choice": "auto",
            "audio": {"input": bemenet(b, valaszol=valaszol), "output": {"format": b.formatum, "voice": b.hang}}}


# ══ ár ══════════════════════════════════════════════════════════════════════════════════════════════════════════

def _ar(modell: str, tabla: dict):
    if modell in tabla:
        return tabla[modell]
    jeloltek = [k for k in tabla if modell.startswith(k)]
    return tabla[max(jeloltek, key=len)] if jeloltek else None


def valasz_ara(usage: dict | None, modell: str) -> float | None:
    """Egy válasz ára a `response.done` használatából. None = ismeretlen (nem nulla)."""
    ar = _ar(modell, ARAK)
    if not usage or ar is None:
        return None
    hb, hbg, hk, sb, sbg, sk = ar
    be, ki = usage.get("input_token_details") or {}, usage.get("output_token_details") or {}
    if not be and not ki:           # bontás nélkül: mindent hangáron számolunk (felső becslés)
        return ((usage.get("input_tokens") or 0) * hb + (usage.get("output_tokens") or 0) * hk) / 1e6
    hang_be, szoveg_be = be.get("audio_tokens") or 0, be.get("text_tokens") or 0
    gy = be.get("cached_tokens_details") or {}
    if gy:
        gy_hang, gy_szoveg = gy.get("audio_tokens") or 0, gy.get("text_tokens") or 0
    else:                           # bontás nélkül a gyorsítótárat a szövegre írjuk: a hang marad drága (felső becslés)
        gy_hang, gy_szoveg = 0, min(be.get("cached_tokens") or 0, szoveg_be)
    return ((hang_be - gy_hang) * hb + gy_hang * hbg + (szoveg_be - gy_szoveg) * sb + gy_szoveg * sbg
            + (ki.get("audio_tokens") or 0) * hk + (ki.get("text_tokens") or 0) * sk) / 1e6


def atiras_ara(usage: dict | None, modell: str = ATIRO) -> float | None:
    ar = ATIRO_ARAK.get(modell)
    if not usage or ar is None:
        return None
    if usage.get("type") == "duration":
        return (usage.get("seconds") or 0) / 60 * ar[2]
    return ((usage.get("input_tokens") or 0) * ar[0] + (usage.get("output_tokens") or 0) * ar[1]) / 1e6


@dataclass
class Keret:
    """A költés határa (egy futásra vagy a fájlos mérés két sávjára együtt)."""
    max_usd: float = MAX_USD
    elkoltve: float = 0.0
    ismeretlen: int = 0             # ennyi tételnek nem tudtuk az árát (nem nulla!)

    def hozzaad(self, usd: float | None) -> None:
        if usd is None:
            self.ismeretlen += 1
        else:
            self.elkoltve += usd

    @property
    def tullepve(self) -> bool:
        return self.elkoltve >= self.max_usd


# ══ szöveg-mérők ════════════════════════════════════════════════════════════════════════════════════════════════

def _szavak(s: str) -> list[str]:
    return re.sub(r"[^\w]+", " ", s.lower()).split()


def hasonlosag(a: str, b: str) -> float:
    """Szószintű egyezés 0–1 (a nyitómondat és a túloldal átiratának mérésére)."""
    return difflib.SequenceMatcher(None, _szavak(a), _szavak(b)).ratio() if (a or b) else 1.0


_JEGY = {"nulla": "0", "egy": "1", "kettő": "2", "két": "2", "három": "3", "négy": "4", "öt": "5",
         "hat": "6", "hét": "7", "nyolc": "8", "kilenc": "9"}


def szamjegyek(szoveg: str) -> str:
    """A kimondott vagy leírt számjegyek sorban („négy, négy, hét, egy” → „4471”; „4471” → „4471”)."""
    return "".join(sz if sz.isdigit() else _JEGY[sz] for sz in re.findall(r"\d+|[^\W\d_]+", szoveg.lower())
                   if sz.isdigit() or sz in _JEGY)


# ══ óra (a tesztek gyorsítják) ══════════════════════════════════════════════════════════════════════════════════

class Ora:
    def __init__(self, gyorsitas: float = 1.0):
        self.g, self.t0 = gyorsitas, time.monotonic()

    def most(self) -> float:
        return (time.monotonic() - self.t0) * self.g

    async def alszik(self, s: float) -> None:
        await asyncio.sleep(max(0.0, s) / self.g)


# ══ hang ki ═════════════════════════════════════════════════════════════════════════════════════════════════════

class VirtualisKimenet:
    """Hang ki nélkül: a lejátszást az órából számolja, mintha az ügynök hangja valós időben szólna."""

    def __init__(self, ora: Ora, b: Beallitas):
        self.ora, self.b = ora, b
        self.vege = 0.0                 # a lejátszás vége (óraidő)
        self.item, self.item_kezd, self.item_ms = None, 0.0, 0.0
        self.mentes: bytearray | None = None

    def fogad(self, item_id: str, hang: bytes) -> None:
        most = self.ora.most()
        if item_id != self.item:
            self.item, self.item_kezd, self.item_ms = item_id, max(most, self.vege), 0.0
        self.item_ms += self.b.ms(len(hang))
        self.vege = max(self.vege, most) + self.b.ms(len(hang)) / 1000
        if self.mentes is not None:
            self.mentes += hang

    def szol(self) -> bool:
        return self.ora.most() < self.vege

    def lejatszva_ms(self) -> int:
        return int(max(0.0, min(self.item_ms, (self.ora.most() - self.item_kezd) * 1000)))

    def torol(self) -> int:
        ms = self.lejatszva_ms()
        self.vege = self.ora.most()
        return ms

    def zar(self) -> None:
        pass


class Hangszoro(VirtualisKimenet):
    """A gép hangszórója (`aplay`). A lejátszott időt ugyanúgy az órából számolja; közbevágáskor azonnal elhallgat."""

    def __init__(self, ora: Ora, b: Beallitas, eszkoz: str | None = None):
        super().__init__(ora, b)
        self.parancs = ["aplay", "-q", *(["-D", eszkoz] if eszkoz else []), "-t", "raw",
                        "-f", "MU_LAW" if b.telefon else "S16_LE", "-r", str(b.hz), "-c", "1", "--buffer-time=60000"]
        self.sor: queue.Queue = queue.Queue()
        self.generacio, self.p, self.zar_ = 0, None, threading.Lock()
        threading.Thread(target=self._jatszo, daemon=True).start()

    def fogad(self, item_id: str, hang: bytes) -> None:
        super().fogad(item_id, hang)
        self.sor.put((self.generacio, hang))

    def _jatszo(self) -> None:
        while True:
            gen, hang = self.sor.get()
            if hang is None:
                return
            if gen != self.generacio:
                continue
            with self.zar_:
                if self.p is None or self.p.poll() is not None:
                    self.p = subprocess.Popen(self.parancs, stdin=subprocess.PIPE)
                p = self.p
            try:
                p.stdin.write(hang)
                p.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def torol(self) -> int:
        ms = super().torol()
        self.generacio += 1
        while not self.sor.empty():
            try:
                self.sor.get_nowait()
            except queue.Empty:
                break
        with self.zar_:
            if self.p is not None:
                self.p.kill()
                self.p = None
        return ms

    def zar(self) -> None:
        self.sor.put((self.generacio, None))
        with self.zar_:
            if self.p is not None:
                try:
                    self.p.stdin.close()
                    self.p.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    self.p.kill()


# ══ hang be ═════════════════════════════════════════════════════════════════════════════════════════════════════

class FajlForras:
    """A forgatókönyv mondatai valós időben, 20 ms-os keretekben; a mondatok között csend megy (a vonal él).
    Egy sor akkor indul, ha az ügynök válasza lejátszódott és eltelt a szünet — vagy közbevágásnál az ügynök hangjának
    kezdete után `kozbevag_ms`-mal. A beszéd vége PONTOS: az utolsó beszédkeret valós idejű vége."""

    def __init__(self, sorok: list[Sor], hangok: list[bytes]):
        self.sorok, self.hangok = sorok, hangok

    def _mehet(self, h: "Hivas", i: int, var_kezd: float) -> bool:
        sor, most = self.sorok[i], h.ora.most()
        if i == 0:
            return most - var_kezd >= 0.5           # felvétel: fél másodperc csend után szól bele
        if most - var_kezd > h.b.utolso_var_s:
            h.esemeny(f"az ügynök {h.b.utolso_var_s:.0f} mp alatt nem fejezte be a választ a(z) {i}. sor előtt")
            return True
        kezdet = h.valasz_hang_kezdete(var_kezd)
        if sor.kozbevag_ms is not None and kezdet is not None and h.kimenet.szol():
            return (most - kezdet) * 1000 >= sor.kozbevag_ms
        return (kezdet is not None and not h.var_valaszra and not h.kimenet.szol()
                and most - h.kimenet.vege >= sor.szunet_ms / 1000)

    async def fut(self, h: "Hivas") -> None:
        b = h.b
        i, poz, beszel = 0, 0, False
        kov = var_kezd = h.ora.most()
        while not h.vege.is_set():
            if not beszel and i < len(self.sorok) and self._mehet(h, i, var_kezd):
                beszel, poz = True, 0
                h.beszed_kezd(i, self.sorok[i])
            if beszel:
                keret = self.hangok[i][poz:poz + b.keret]
                poz += b.keret
                keret += b.csend_keret[:b.keret - len(keret)]
            else:
                keret = b.csend_keret
            await h.hang_be(keret, veg=kov + KERET_MS / 1000)
            kov += KERET_MS / 1000
            await h.ora.alszik(kov - h.ora.most())
            if beszel and poz >= len(self.hangok[i]):
                beszel = False
                h.beszed_vege(i, self.sorok[i], pontos_ido=kov - (poz - len(self.hangok[i])) / b.bajt_per_ms / 1000)
                i += 1
                var_kezd = h.ora.most()
            if (i >= len(self.sorok) and not beszel and not h.var_valaszra and not h.kimenet.szol()
                    and (h.valasz_hang_kezdete(var_kezd) is not None or h.ora.most() - var_kezd > b.utolso_var_s)):
                await h.ora.alszik(0.5)
                h.befejez("a forgatókönyv végére értünk")


class MikrofonForras:
    """A gép mikrofonja (`arecord`), 20 ms-os keretekben, KAPUZÁS NÉLKÜL: a beszéd végét a szerver érzékeli.
    Félduplexben (`felduplex=True`) az ügynök hangja alatt csend megy a mikrofon helyett — küszöb ott sincs."""

    def __init__(self, b: Beallitas, eszkoz: str | None = None, felduplex: bool = False):
        self.b, self.felduplex = b, felduplex
        self.parancs = ["arecord", "-q", *(["-D", eszkoz] if eszkoz else []), "-t", "raw", "-f", "S16_LE",
                        "-r", str(b.hz), "-c", "1", "--buffer-time=40000"]
        self.p = None

    def kuldendo(self, keret: bytes, szol: bool) -> bytes:
        """Kapuzás hangerő szerint NINCS. Félduplexben az ügynök hangja (és 0,3 mp lecsengés) alatt csend megy."""
        return self.b.csend_keret if (self.felduplex and szol) else keret

    async def fut(self, h: "Hivas") -> None:
        loop = asyncio.get_running_loop()
        sor: asyncio.Queue = asyncio.Queue()
        self.p = subprocess.Popen(self.parancs, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        bajt = KERET_MS * self.b.hz // 1000 * 2

        def olvas() -> None:
            while True:
                b = b""
                while len(b) < bajt:
                    resz = self.p.stdout.read(bajt - len(b))
                    if not resz:
                        loop.call_soon_threadsafe(sor.put_nowait, None)
                        return
                    b += resz
                loop.call_soon_threadsafe(sor.put_nowait, encode_mulaw(b) if self.b.telefon else b)

        threading.Thread(target=olvas, daemon=True).start()
        try:
            while not h.vege.is_set():
                keret = await sor.get()
                if keret is None:
                    h.befejez("a mikrofon leállt (arecord)")
                    return
                szol = h.kimenet.szol() or h.ora.most() - h.kimenet.vege < 0.3
                await h.hang_be(self.kuldendo(keret, szol), veg=h.ora.most())
        finally:
            self.p.terminate()


class Visszhangszuro:
    """Ideiglenes webrtc visszhangszűrő egy külön PipeWire-folyamatban: a hangszóró hangját kivonja a mikrofonéból,
    így a hangszóróval is lehet közbevágni. A folyamat végén a virtuális eszközök eltűnnek (a gép beállítása nem változik)."""

    FORRAS, KIMENET = "claus_aec_forras", "claus_aec_kimenet"
    KONF = """context.properties = { log.level = 0 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert  support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-rt args = { } flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native }
  { name = libpipewire-module-client-node }
  { name = libpipewire-module-adapter }
  { name = libpipewire-module-echo-cancel
    args = { library.name = aec/libspa-aec-webrtc
             capture.props  = { node.name = "claus_aec_capture" node.passive = true }
             source.props   = { node.name = "claus_aec_forras" node.description = "Claus: visszhangszűrt mikrofon" }
             sink.props     = { node.name = "claus_aec_kimenet" node.description = "Claus: visszhangszűrt hangszóró" }
             playback.props = { node.name = "claus_aec_playback" node.passive = true } } }
]
"""

    def __init__(self, mappa: Path):
        self.mappa, self.p = mappa, None

    def indit(self, varakozas_s: float = 3.0) -> bool:
        konf = self.mappa / "visszhangszuro.conf"
        konf.write_text(self.KONF, encoding="utf-8")
        try:
            self.p = subprocess.Popen(["pipewire", "-c", str(konf)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        hatar = time.time() + varakozas_s
        while time.time() < hatar:
            ki = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True).stdout
            if self.FORRAS in ki and self.KIMENET in ki:
                return True
            time.sleep(0.2)
        self.leallit()
        return False

    @property
    def felvevo(self) -> str:
        return f"pipewire:NODE={self.FORRAS}"

    @property
    def lejatszo(self) -> str:
        return f"pipewire:NODE={self.KIMENET}"

    def leallit(self) -> None:
        if self.p is not None:
            self.p.terminate()
            try:
                self.p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.p.kill()
            self.p = None


# ══ kapcsolat: a valódi és a hamis ══════════════════════════════════════════════════════════════════════════════

class OpenAIKapcsolat:
    """A telepített SDK Realtime-kapcsolata: `kuld(dict)`, aszinkron bejárás (nyers eseményszótárak), `zar()`."""

    def __init__(self, kapcsolat):
        self.c = kapcsolat

    @classmethod
    async def nyit(cls, kulcs: str, modell: str) -> "OpenAIKapcsolat":
        from openai import AsyncOpenAI
        return cls(await AsyncOpenAI(api_key=kulcs).realtime.connect(model=modell).enter())

    async def kuld(self, esemeny: dict) -> None:
        await self.c.send_raw(json.dumps(esemeny, ensure_ascii=False))    # a dokumentált eseményalak, átalakítás nélkül

    async def __aiter__(self):
        from websockets.exceptions import ConnectionClosed
        while True:
            try:
                nyers = await self.c.recv_bytes()
            except ConnectionClosed:
                return
            yield json.loads(nyers)

    async def zar(self) -> None:
        await self.c.close()


ALAP_VALASZOK = [
    "Egy hibás repülőgépmotor-dugattyú miatt telefonálok, a megbízóm díjmentes cserét kér.",
    "A számlaszám: er, á, kétezer-huszonhat, ezerszáznyolcvanhét.",
    "A dugattyú szoknyája hat üzemóra után megrepedt, a szerelő jegyzőkönyvbe vette.",
    "Levásárlást nem fogadhatok el, ezt továbbítom a megbízómnak. A megbízóm díjmentes cserét kér.",
    "Igen, a jegyzőkönyv megvan, fénykép is készült.",
    "Köszönöm. Jól értem, hogy díjmentes cserét vállalnak harminc napon belül?",
    "Visszamondom: a panaszszám pé, ká, négyezer-négyszázhetvenegy, azaz négy, négy, hét, egy. Jól értettem?",
    "Budapest, Próba utca egy. Jól értettem a címet?",
    "Nincs több kérdésem, köszönöm a segítségét.",
    "Viszonthallásra! [letesz]",
]


class HamisKapcsolat:
    """A Realtime szerver utánzata a próbához, kulcs és hálózat nélkül. Az eseménynevek és mezők a telepített SDK
    típusaiból valók. A beszédet itt egy egyszerű hangerőküszöb ismeri fel: ez a SZERVER szerepe, nem a hívó kódé."""

    def __init__(self, ora: Ora, *, valaszok: list[str] | None = None, atiratok: list[str] | None = None,
                 elso_hang_s: float = 0.35, ms_per_szo: int = 300, kuszob: float = 500.0, usage: dict | None = None):
        self.ora, self.valaszok, self.atiratok = ora, list(valaszok or ALAP_VALASZOK), list(atiratok or [])
        self.elso_hang_s, self.ms_per_szo, self.kuszob = elso_hang_s, ms_per_szo, kuszob
        self.usage = usage or {"total_tokens": 1400, "input_tokens": 1000, "output_tokens": 400,
                               "input_token_details": {"audio_tokens": 300, "text_tokens": 700, "cached_tokens": 600,
                                                       "cached_tokens_details": {"audio_tokens": 100, "text_tokens": 500}},
                               "output_token_details": {"audio_tokens": 360, "text_tokens": 40}}
        self.ki: asyncio.Queue = asyncio.Queue()
        self.munkamenet: dict = {}
        self.kapott: list[dict] = []        # a kliens eseményei (a hang helyett csak a hossza)
        self.buffer_ms, self.beszed, self.csend_ms, self.item = 0.0, False, 0.0, ""
        self.n, self.feladat, self.feladat_id, self._ok = 0, None, "", "client_cancelled"

    def _td(self) -> dict:
        return ((self.munkamenet.get("audio") or {}).get("input") or {}).get("turn_detection") or {}

    def _pcmu(self) -> bool:
        return (((self.munkamenet.get("audio") or {}).get("input") or {}).get("format") or {}).get("type") == "audio/pcmu"

    async def _ad(self, e: dict) -> None:
        e.setdefault("event_id", f"ev_{len(self.kapott)}_{self.n}")
        await self.ki.put(e)

    async def kuld(self, e: dict) -> None:
        t = e.get("type")
        if t == "input_audio_buffer.append":
            hang = base64.b64decode(e["audio"])
            self.kapott.append({"type": t, "bajt": len(hang)})
            await self._hang(hang)
            return
        self.kapott.append(e)
        if t == "session.update":
            s = e["session"]
            for k, v in s.items():
                if k == "audio":
                    for irany, ertek in v.items():
                        self.munkamenet.setdefault("audio", {}).setdefault(irany, {}).update(ertek)
                else:
                    self.munkamenet[k] = v
            await self._ad({"type": "session.updated", "session": self.munkamenet})
        elif t == "response.create":
            self._indit(e.get("response") or {})
        elif t == "response.cancel":
            self._megszakit()
        elif t == "conversation.item.truncate":
            await self._ad({"type": "conversation.item.truncated", "item_id": e["item_id"],
                            "content_index": e["content_index"], "audio_end_ms": e["audio_end_ms"]})

    async def _hang(self, hang: bytes) -> None:
        pcm = decode_mulaw(hang) if self._pcmu() else hang
        minta = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        hossz_ms = len(minta) / (8 if self._pcmu() else 24)
        hangos = minta.size > 0 and float(np.sqrt(np.mean(minta ** 2))) > self.kuszob
        td = self._td()
        if not self.beszed and hangos:
            self.beszed, self.csend_ms = True, 0.0
            self.n += 1
            self.item = f"item_u{self.n}"
            await self._ad({"type": "input_audio_buffer.speech_started", "item_id": self.item,
                            "audio_start_ms": int(max(0.0, self.buffer_ms - ELOTAG_MS))})
            if td.get("interrupt_response", True) and self.feladat and not self.feladat.done():
                self._megszakit("turn_detected")
        elif self.beszed:
            self.csend_ms = 0.0 if hangos else self.csend_ms + hossz_ms
            if self.csend_ms >= td.get("silence_duration_ms", CSEND_MS):
                self.beszed = False
                vege = int(self.buffer_ms + hossz_ms)
                await self._ad({"type": "input_audio_buffer.speech_stopped", "item_id": self.item, "audio_end_ms": vege})
                await self._ad({"type": "input_audio_buffer.committed", "item_id": self.item})
                szoveg = self.atiratok.pop(0) if self.atiratok else "(érthető beszéd)"
                await self._ad({"type": "conversation.item.input_audio_transcription.completed", "item_id": self.item,
                                "content_index": 0, "transcript": szoveg,
                                "usage": {"type": "duration", "seconds": 3.0}})
                if td.get("create_response", True):
                    self._indit({})
        self.buffer_ms += hossz_ms

    def _indit(self, valasz: dict) -> None:
        self.n += 1
        self.feladat_id = f"resp_{self.n}"
        self.feladat = asyncio.ensure_future(self._valasz(self.feladat_id, valasz))

    def _megszakit(self, ok: str = "client_cancelled") -> None:
        if self.feladat and not self.feladat.done():
            self._ok = ok
            self.feladat.cancel()

    async def _valasz(self, rid: str, valasz: dict) -> None:
        item = f"item_a{self.n}"
        meta = valasz.get("metadata")
        hang = bytearray()
        try:
            await self.ora.alszik(self.elso_hang_s)
            await self._ad({"type": "response.created", "response": {"id": rid, "status": "in_progress", "metadata": meta}})
            await self._ad({"type": "response.output_item.added", "response_id": rid, "output_index": 0,
                            "item": {"id": item, "type": "message", "role": "assistant"}})
            m = re.search(r"«(.+?)»", valasz.get("instructions") or "")
            szoveg = m.group(1) if m else (self.valaszok.pop(0) if self.valaszok else "Értem.")
            letesz = "[letesz]" in szoveg
            szoveg = szoveg.replace("[letesz]", "").strip()
            darab_ms = 100
            darab = (b"\xff" if self._pcmu() else b"\x00\x00") * ((8000 if self._pcmu() else 24000) * darab_ms // 1000)
            for _ in range(max(4, len(szoveg.split()) * self.ms_per_szo // darab_ms)):
                hang += darab
                await self._ad({"type": "response.output_audio.delta", "response_id": rid, "item_id": item,
                                "output_index": 0, "content_index": 0, "delta": base64.b64encode(darab).decode()})
                await self.ora.alszik(0.01)         # a szerver gyorsabban gyárt, mint ahogy a hang szól
            await self._ad({"type": "response.output_audio.done", "response_id": rid, "item_id": item,
                            "output_index": 0, "content_index": 0})
            await self._ad({"type": "response.output_audio_transcript.done", "response_id": rid, "item_id": item,
                            "output_index": 0, "content_index": 0, "transcript": szoveg})
            kimenet = [{"id": item, "type": "message", "role": "assistant"}]
            if letesz:
                await self._ad({"type": "response.function_call_arguments.done", "response_id": rid, "item_id": f"{item}_f",
                                "output_index": 1, "call_id": f"call_{self.n}", "name": "letesz",
                                "arguments": json.dumps({"ok": "a túloldal elköszönt"})})
                kimenet.append({"id": f"{item}_f", "type": "function_call", "name": "letesz"})
            await self._ad({"type": "response.done", "response": {"id": rid, "status": "completed", "metadata": meta,
                                                                  "output": kimenet, "usage": self.usage}})
        except asyncio.CancelledError:
            await self._ad({"type": "response.done", "response": {
                "id": rid, "status": "cancelled", "metadata": meta,
                "status_details": {"type": "cancelled", "reason": self._ok},
                "usage": {"input_tokens": 500, "output_tokens": 50,
                          "input_token_details": {"audio_tokens": 100, "text_tokens": 400},
                          "output_token_details": {"audio_tokens": 50, "text_tokens": 0}}}})

    async def __aiter__(self):
        while True:
            e = await self.ki.get()
            if e is None:
                return
            yield e

    async def zar(self) -> None:
        if self.feladat and not self.feladat.done():
            self.feladat.cancel()
        await self.ki.put(None)


# ══ a hívás és a mérése ═════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Fordulo:
    """A túloldal egy megszólalása és az ügynök válaszának kezdete. Az idők az óra másodpercei."""
    n: int
    beszed_vege: float
    pontos: bool                        # fájlból: pontos; mikrofonnál a szerver jelzéséből becsült
    beszed_kezd: float | None = None
    kozbevagas: bool = False            # az ügynök hangja alatt kezdett beszélni
    kozbevagas_eszlelve_mp: float | None = None     # a beszéd kezdetétől a szerver jelzéséig
    levagva_ms: int | None = None       # a félbeszakított válaszból ennyi szólt (`conversation.item.truncate`)
    levagott_item: str = ""
    levagas_nyugtazva: bool = False
    megszakitott_valasz: str = ""       # a félbeszakított válasz állapota a szerver szerint
    vad_jelzes: float | None = None     # `speech_stopped` megérkezése
    elso_hang: float | None = None      # a következő válasz első hangdarabja
    item_id: str = ""
    elvart: str = ""                    # fájlos mérésnél: a bemondott mondat
    ugyintezo: str = ""                 # a túloldal átirata (az átíró szerint)
    ugynok: str = ""                    # az ügynök válasza (a modell átirata)
    usd: float | None = None

    @property
    def keses(self) -> float | None:
        return None if self.elso_hang is None else self.elso_hang - self.beszed_vege

    @property
    def vad_keses(self) -> float | None:
        return None if self.vad_jelzes is None else self.vad_jelzes - self.beszed_vege


@dataclass
class Valasz:
    id: str
    letrejott: float
    szerep: str = ""                    # nyito | cel | ""
    elso_hang: float | None = None
    item_id: str = ""
    hang_ms: float = 0.0
    statusz: str = ""
    ok: str = ""
    usd: float | None = None
    atirat: str = ""
    fordulo: Fordulo | None = None
    levagva: bool = False


class Hivas:
    """Egy élő hívás: a munkamenet, a nyitómondat, a fordulók mérése, a közbevágás kezelése és a költés határa."""

    def __init__(self, kapcs, m: mb.Megbizas, b: Beallitas, forras, kimenet: VirtualisKimenet, *, ora: Ora,
                 keret: Keret, naplo=print, stop: Path | None = None):
        self.kapcs, self.m, self.b, self.forras, self.kimenet, self.ora = kapcs, m, b, forras, kimenet, ora
        self.keret, self.naplo_f, self.stop = keret, naplo, stop
        self.vege = asyncio.Event()
        self.vege_ok = ""
        self.kuldott_ms = 0.0
        self._t_ms: list[float] = []
        self._t_ido: list[float] = []
        self.fordulok: list[Fordulo] = []
        self.nyitott: Fordulo | None = None
        self.valaszok: dict[str, Valasz] = {}
        self.aktualis: Valasz | None = None
        self.var_valaszra = False
        self.szakasz = "felvetel"           # felvetel → nyito → beszelgetes
        self.atirat: list[dict] = []        # {t, ki, item_id, szoveg}
        self.esemenyek: list[str] = []
        self.letesz_ok: str | None = None
        self.kozbevag_kezd: float | None = None
        self.kozbevag_eszlelve: float | None = None
        self.kozbevag_levagva: tuple[int, Valasz | None] | None = None
        self.nyito_szoveg, self.nyito_egyezes = mb.nyito_mondat(m), None
        self.kezdet = self.hossz_s = 0.0
        self.usd_valasz = self.usd_atiras = 0.0
        self.hibak: list[str] = []
        self.nyugtazott: set[str] = set()     # a szerver nyugtázta a levágást (`conversation.item.truncated`)
        self.korai = 0                          # fájlos módban: az ügynök a túloldal mondatának közepén szólalt meg

    # ── napló ──
    def naplo(self, sor: str) -> None:
        self.naplo_f(f"[{self.ora.most() - self.kezdet:6.2f}] {sor}")

    def esemeny(self, sor: str) -> None:
        if sor not in self.esemenyek:
            self.esemenyek.append(sor)
            self.naplo(f"!! {sor}")

    def befejez(self, ok: str) -> None:
        if not self.vege.is_set():
            self.vege_ok = ok
            self.naplo(f"── a hívás véget ér: {ok}")
            self.vege.set()

    # ── hang be ──
    async def hang_be(self, keret: bytes, *, veg: float) -> None:
        """Egy keret a szervernek. `veg`: amikor a keret hangja véget ért (óraidő) — ebből számoljuk a beszéd végét."""
        await self.kapcs.kuld({"type": "input_audio_buffer.append", "audio": base64.b64encode(keret).decode()})
        self.kuldott_ms += self.b.ms(len(keret))
        self._t_ms.append(self.kuldott_ms)
        self._t_ido.append(veg)

    def buffer_ido(self, ms: float) -> float | None:
        """A szerver puffer-idejéhez (ms a munkamenet kezdetétől) tartozó óraidő."""
        i = bisect.bisect_left(self._t_ms, ms)
        if not self._t_ms or i >= len(self._t_ms):
            return None
        return self._t_ido[i] - (self._t_ms[i] - ms) / 1000

    # ── a fájlos forrás jelzései ──
    def beszed_kezd(self, i: int, sor: Sor) -> None:
        self.kozbevag_kezd = self.ora.most() if self.kimenet.szol() else None
        self.kozbevag_eszlelve, self.kozbevag_levagva = None, None
        self.naplo(f"ÜGYINTÉZŐ ({'közbevág' if self.kozbevag_kezd is not None else 'szól'}): {sor.szoveg}")

    def _kozbevagas_be(self, f: Fordulo) -> None:
        if self.kozbevag_kezd is not None and self.kozbevag_eszlelve is not None:
            f.kozbevagas_eszlelve_mp = self.kozbevag_eszlelve - self.kozbevag_kezd
        if self.kozbevag_levagva is not None:
            f.levagva_ms, v = self.kozbevag_levagva
            if v is not None:
                f.levagott_item, f.megszakitott_valasz = v.item_id, v.statusz
                f.levagas_nyugtazva = v.item_id in self.nyugtazott

    def beszed_vege(self, i: int, sor: Sor, *, pontos_ido: float) -> None:
        f = Fordulo(n=i, beszed_vege=pontos_ido, pontos=True, elvart=sor.szoveg,
                    kozbevagas=self.kozbevag_kezd is not None)
        if f.kozbevagas:
            self._kozbevagas_be(f)
        self.fordulok.append(f)
        self.nyitott = f

    def valasz_hang_kezdete(self, ota: float) -> float | None:
        """Az `ota` után indult válaszok közül a legutóbbi első hangjának ideje."""
        idok = [v.elso_hang for v in self.valaszok.values() if v.elso_hang is not None and v.elso_hang >= ota]
        return max(idok) if idok else None

    # ── a futás ──
    async def fut(self) -> None:
        self.kezdet = self.ora.most()
        await self.kapcs.kuld({"type": "session.update", "session": munkamenet(self.m, self.b, valaszol=False)})
        fogado = asyncio.ensure_future(self._fogad())
        feladatok = [asyncio.ensure_future(self.forras.fut(self)), asyncio.ensure_future(self._figyel())]
        await self.vege.wait()
        for t in feladatok:
            t.cancel()
        await asyncio.gather(*feladatok, return_exceptions=True)
        self.hossz_s = self.ora.most() - self.kezdet
        try:
            await asyncio.wait_for(self.kapcs.zar(), timeout=5)
        except Exception as e:      # noqa: BLE001 — a zárás hibája ne vigye el a mérést
            self.hibak.append(f"zárás: {type(e).__name__}")
        fogado.cancel()
        await asyncio.gather(fogado, return_exceptions=True)
        self.kimenet.zar()

    async def _figyel(self) -> None:
        while not self.vege.is_set():
            if self.stop is not None and self.stop.exists():
                self.befejez("a stop fájl megvan")
            elif self.ora.most() - self.kezdet > self.b.max_hivas_s:
                self.befejez(f"időkorlát ({self.b.max_hivas_s:.0f} mp)")
            elif self.letesz_ok is not None and not self.var_valaszra and not self.kimenet.szol():
                self.befejez(f"az ügynök letette: {self.letesz_ok}")
            await self.ora.alszik(0.1)

    async def _fogad(self) -> None:
        try:
            async for e in self.kapcs:
                await self._esemeny(e)
        except Exception as e:      # noqa: BLE001 — a kapcsolat hibája a hívás vége, nem összeomlás
            self.hibak.append(f"kapcsolat: {type(e).__name__}: {e}"[:300])
            self.befejez("a kapcsolat megszakadt")
            return
        self.befejez("a szerver bontotta a kapcsolatot")

    async def _valasz_kerese(self, szerep: str, utasitas_: str | None = None) -> None:
        valasz: dict = {"metadata": {"szerep": szerep}}
        if utasitas_:
            valasz["instructions"] = utasitas_
        if szerep == "nyito":
            valasz["tool_choice"] = "none"
        self.var_valaszra = True
        await self.kapcs.kuld({"type": "response.create", "response": valasz})

    async def _esemeny(self, e: dict) -> None:
        t, most = e.get("type", ""), self.ora.most()
        if t == "error":
            hiba = e.get("error") or {}
            self.hibak.append(f"{hiba.get('type')}/{hiba.get('code')}: {hiba.get('message')}"[:300])
            self.naplo(f"!! szerverhiba: {hiba.get('code') or hiba.get('type')}: {hiba.get('message')}")
            vegzetes = (hiba.get("code") in ("invalid_api_key", "insufficient_quota", "model_not_found")
                        or hiba.get("type") == "authentication_error"
                        or (self.szakasz == "felvetel" and "session" in str(hiba.get("param") or "")))
            if vegzetes:
                self.befejez(f"szerverhiba: {hiba.get('code') or hiba.get('type')}")
        elif t == "input_audio_buffer.speech_started":
            await self._beszed_indul(e, most)
        elif t == "input_audio_buffer.speech_stopped":
            await self._beszed_all(e, most)
        elif t == "conversation.item.input_audio_transcription.completed":
            usd = atiras_ara(e.get("usage"))
            self.keret.hozzaad(usd)
            self.usd_atiras += usd or 0.0
            for a in self.atirat:
                if a["item_id"] == e.get("item_id"):
                    a["szoveg"] = (e.get("transcript") or "").strip()
            for f in self.fordulok:
                if f.item_id == e.get("item_id"):
                    f.ugyintezo = (e.get("transcript") or "").strip()
            self.naplo(f"   átirat: {(e.get('transcript') or '').strip()}")
        elif t == "conversation.item.input_audio_transcription.failed":
            self.esemeny(f"a túloldal egy megszólalásának átirata nem készült el ({(e.get('error') or {}).get('code')})")
        elif t == "response.created":
            r = e.get("response") or {}
            szerep = (r.get("metadata") or {}).get("szerep") or ""
            if not szerep and self.szakasz == "nyito" and not any(x.szerep == "nyito" for x in self.valaszok.values()):
                szerep = "nyito"            # ha a szerver nem adná vissza a metaadatot
            v = Valasz(id=r.get("id", ""), letrejott=most, szerep=szerep)
            self.valaszok[v.id] = v
            self.aktualis = v
            self.var_valaszra = True
        elif t == "response.output_audio.delta":
            v = self.valaszok.get(e.get("response_id", ""))
            if v is None:           # a created előtt jött (a hálózat sorrendje szerint nem fordulhat elő, de ne vesszen el)
                v = self.valaszok.setdefault(e.get("response_id", ""), Valasz(id=e.get("response_id", ""), letrejott=most))
            hang = base64.b64decode(e.get("delta") or "")
            if v.elso_hang is None:
                v.elso_hang, v.item_id = most, e.get("item_id", "")
                self.atirat.append({"t": most, "ki": "ügynök", "item_id": v.item_id, "szoveg": ""})
                f = self.nyitott
                if f is not None and f.elso_hang is None and most >= f.beszed_vege:
                    f.elso_hang, v.fordulo = most, f
                    self.naplo(f"   első hang {f.keses:.2f} mp a beszéd vége után"
                               + (f" (a szerver {f.vad_keses:.2f} mp-nél jelezte a végét)" if f.vad_keses is not None else ""))
            v.hang_ms += self.b.ms(len(hang))
            if not v.levagva:
                self.kimenet.fogad(v.item_id, hang)
        elif t == "response.output_audio_transcript.done":
            szoveg = (e.get("transcript") or "").strip()
            v = self.valaszok.get(e.get("response_id", ""))
            if v is not None:
                v.atirat = szoveg
                if v.fordulo is not None:
                    v.fordulo.ugynok = szoveg
            for a in self.atirat:
                if a["item_id"] == e.get("item_id"):
                    a["szoveg"] = szoveg + (" (közbevágva)" if v is not None and v.levagva else "")
            self.naplo(f"ÜGYNÖK: {szoveg}")
        elif t == "response.function_call_arguments.done" and e.get("name") == "letesz":
            try:
                self.letesz_ok = str(json.loads(e.get("arguments") or "{}").get("ok") or "nincs ok")
            except ValueError:
                self.letesz_ok = "nincs ok"
        elif t == "conversation.item.truncated":
            self.nyugtazott.add(e.get("item_id", ""))
            for f in self.fordulok:
                if f.levagott_item and f.levagott_item == e.get("item_id"):
                    f.levagas_nyugtazva = True
        elif t == "response.done":
            await self._valasz_kesz(e.get("response") or {}, most)

    async def _beszed_indul(self, e: dict, most: float) -> None:
        if not self.kimenet.szol():
            return
        # KÖZBEVÁGÁS: az ügynök hangja még szól. Azonnal elhallgat, és a szervernek megmondjuk, mennyi hangzott el,
        # hogy a modell ne higgye, hogy a többit is hallották (`conversation.item.truncate`).
        v = next((x for x in reversed(list(self.valaszok.values())) if x.elso_hang is not None), None)
        lejatszva = self.kimenet.torol()
        if v is not None:
            v.levagva = True
            await self.kapcs.kuld({"type": "conversation.item.truncate", "item_id": v.item_id, "content_index": 0,
                                   "audio_end_ms": lejatszva})
        self.kozbevag_eszlelve = most
        self.kozbevag_levagva = (lejatszva, v)
        if isinstance(self.forras, FajlForras) and self.kozbevag_kezd is None:
            # a forgatókönyv sora nem közbevágás volt: a szerver a mondat közepén adott választ, és a mondat folytatása
            # vágta félbe — ez KORAI megszólalás, külön számoljuk
            self.korai += 1
            self.kozbevag_eszlelve = self.kozbevag_levagva = None
            self.naplo(f"   korai megszólalás: az ügynök a mondat közepén kezdett beszélni, {lejatszva} ms után elhallgatott")
            return
        if self.kozbevag_kezd is None:          # mikrofon: a beszéd kezdete a szerver jelzéséből
            kezd = self.buffer_ido((e.get("audio_start_ms") or 0) + ELOTAG_MS) if self.b.vad == "server" else None
            self.kozbevag_kezd = kezd if kezd is not None else most
        self.naplo(f"   közbevágás: az ügynök elhallgatott {lejatszva} ms után"
                   + (f", a szerver {most - self.kozbevag_kezd:.2f} mp alatt jelezte" if self.kozbevag_kezd else ""))

    async def _beszed_all(self, e: dict, most: float) -> None:
        item = e.get("item_id", "")
        self.atirat.append({"t": most, "ki": "ügyintéző", "item_id": item, "szoveg": ""})
        if isinstance(self.forras, FajlForras):
            f = self.nyitott
            if f is None or f.vad_jelzes is not None or most < f.beszed_vege:
                self.esemeny("a szerver beszéd közben jelezte a beszéd végét (szünet a mondatban)")
                f = None
            if f is not None:
                f.vad_jelzes, f.item_id = most, item
        else:                       # mikrofon: a beszéd vége a szerver jelzéséből (a csend nélkül)
            veg_ms = (e.get("audio_end_ms") or 0) - (self.b.csend_ms if self.b.vad == "server" else 0)
            veg = self.buffer_ido(veg_ms) or most
            f = Fordulo(n=len(self.fordulok), beszed_vege=veg, pontos=False, vad_jelzes=most, item_id=item,
                        kozbevagas=self.kozbevag_eszlelve is not None)
            if f.kozbevagas:
                self._kozbevagas_be(f)
            self.kozbevag_kezd = self.kozbevag_eszlelve = self.kozbevag_levagva = None
            self.fordulok.append(f)
            self.nyitott = f
        if self.szakasz == "felvetel":
            self.szakasz = "nyito"
            await self._valasz_kerese("nyito", nyito_utasitas(self.m))
        elif self.szakasz == "beszelgetes":
            self.var_valaszra = True        # a szerver magától válaszol (create_response)

    async def _valasz_kesz(self, r: dict, most: float) -> None:
        v = self.valaszok.get(r.get("id", "")) or Valasz(id=r.get("id", ""), letrejott=most)
        v.statusz = r.get("status") or ""
        v.ok = ((r.get("status_details") or {}).get("reason") or "")
        v.usd = valasz_ara(r.get("usage"), self.b.modell)
        self.keret.hozzaad(v.usd)
        self.usd_valasz += v.usd or 0.0
        if v.fordulo is not None:
            v.fordulo.usd = v.usd
        for f in self.fordulok[-3:]:
            if f.kozbevagas and f.levagott_item and f.levagott_item == v.item_id:
                f.megszakitott_valasz = v.statusz
        if v.statusz not in ("completed", "cancelled"):
            self.esemeny(f"a válasz állapota: {v.statusz} {v.ok}".strip())
        if self.keret.tullepve:
            self.befejez(f"elérte a költési határt ({self.keret.elkoltve:.2f} / {self.keret.max_usd:.2f} USD)")
            return
        if v.szerep == "nyito":
            self.nyito_egyezes = hasonlosag(self.nyito_szoveg, v.atirat)
            self.naplo(f"   nyitómondat egyezése: {self.nyito_egyezes:.2f}")
            self.szakasz = "beszelgetes"
            # A teljes bemenő beállítás megy újra (nem csak a turn_detection), hogy a részleges frissítés ne törölje
            # a formátumot; a kimenetet (hang) nem küldjük: az első hang után nem változtatható.
            await self.kapcs.kuld({"type": "session.update", "session": {
                "type": "realtime", "audio": {"input": bemenet(self.b, valaszol=True)}}})
            await self._valasz_kerese("cel", utasitas(self.m) + "\n\nA nyitómondat elhangzott. "
                                              "Most mondd el röviden, miért telefonálsz.")
            return
        self.var_valaszra = False


# ══ szintetikus mondatok (fájlos mérés) ═════════════════════════════════════════════════════════════════════════

def _vag(pcm: np.ndarray) -> np.ndarray:
    """A szintetikus felvétel elejéről és végéről a csend le (mérés-előkészítés: a „beszéd vége” így pontos)."""
    if pcm.size == 0:
        return pcm
    hatar = max(200, int(np.abs(pcm).max() * 0.02))
    hol = np.flatnonzero(np.abs(pcm.astype(np.int32)) > hatar)
    return pcm[hol[0]:hol[-1] + 1] if hol.size else pcm[:0]


def atalakit(pcm: bytes, hz: int, telefon: bool) -> bytes:
    """PCM16 → a munkamenet formátuma ffmpeg-gel: 24 kHz PCM, vagy telefonsáv (300–3400 Hz) 8 kHz G.711 μ-law."""
    szuro = ["-af", "highpass=f=300,lowpass=f=3400", "-ar", "8000", "-f", "mulaw"] if telefon else \
        ["-ar", "24000", "-f", "s16le"]
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(hz), "-ac", "1",
                           "-i", "-", *szuro, "-ac", "1", "-"], input=pcm, capture_output=True, check=True).stdout


MONDATKOZ_S = 0.25
SZINTEZIS_VALTOZAT = "2"             # a gyorsítótár kulcsa: ha a szintézis módja változik, újra készül


def szintetikus_hangok(sorok: list[Sor], b: Beallitas, mappa: Path) -> list[bytes]:
    """A sorok hangja a helyi Piper magyar hangjával (kulcs nélkül), a munkamenet formátumában; a mappában gyorsítótár."""
    mappa.mkdir(parents=True, exist_ok=True)
    hang = None
    ki = []
    for sor in sorok:
        ut = mappa / f"{hashlib.sha1((sor.szoveg + b.sav + SZINTEZIS_VALTOZAT).encode()).hexdigest()[:16]}.raw"
        if not ut.exists():
            if hang is None:
                sys.path.insert(0, str(hh.HANGLIB))
                from piper import PiperVoice
                hang = PiperVoice.load(str(hh.HANGMODELL))
            hz = int(hang.config.sample_rate)
            # A Piper mondatonként ~0,6 mp csendet tesz: ennél a szerver 0,5 mp-es beszédvége a mondat KÖZEPÉN jelezne.
            # Telefonon a mondatok közti szünet rövidebb: a mondatokat 0,25 mp köti össze.
            koto = np.zeros(int(hz * MONDATKOZ_S), dtype=np.int16)
            darabok = [_vag(np.frombuffer(d.audio_int16_bytes, dtype=np.int16)) for d in hang.synthesize(sor.szoveg)]
            pcm = np.concatenate([x for d in darabok if d.size for x in (d, koto)][:-1] or [koto[:0]])
            ut.write_bytes(atalakit(pcm.tobytes(), hz, b.telefon))
        ki.append(ut.read_bytes())
    return ki


def hangjel(b: Beallitas, ms: int = 600) -> bytes:
    """Piper nélkül (a hamis szerverhez): egy hangos szinuszjel a munkamenet formátumában."""
    t = np.arange(int(b.hz * ms / 1000)) / b.hz
    pcm = (8000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16).tobytes()
    return encode_mulaw(pcm) if b.telefon else pcm


# ══ kiértékelés ═════════════════════════════════════════════════════════════════════════════════════════════════

def _sz(x: float | None, jegy: int = 2) -> str:
    return "—" if x is None else f"{x:.{jegy}f}".replace(".", ",")


def osszeg(h: Hivas) -> dict:
    kesesek = [f.keses for f in h.fordulok if f.keses is not None]
    vad = [f.vad_keses for f in h.fordulok if f.vad_keses is not None]
    kozb = [f for f in h.fordulok if f.kozbevagas]
    atiras = [hasonlosag(f.elvart, f.ugyintezo) for f in h.fordulok if f.elvart and f.ugyintezo]
    visszamondva = None
    if isinstance(h.forras, FajlForras) and len(h.fordulok) > PANASZSZAM_SOR:
        f = next((x for x in h.fordulok if x.n == PANASZSZAM_SOR), None)
        if f is not None:
            visszamondva = PANASZSZAM_JEGYEK in szamjegyek(f.ugynok)
    usd = h.usd_valasz + h.usd_atiras
    return {
        "cim": f"(a) {h.b.modell}, {h.b.sav}, {h.b.vad}_vad"
               + (" — HAMIS szerver, kitalált idők és árak" if isinstance(h.kapcs, HamisKapcsolat) else ""),
        "modell": h.b.modell, "sav": h.b.sav, "vad": h.b.vad,
        "fordulok": len(h.fordulok), "mert": len(kesesek), "pontos": all(f.pontos for f in h.fordulok),
        "atlag": statistics.mean(kesesek) if kesesek else None,
        "median": statistics.median(kesesek) if kesesek else None,
        "legrosszabb": max(kesesek) if kesesek else None,
        "egy_mp_alatt": sum(k < 1.0 for k in kesesek),
        "vad_atlag": statistics.mean(vad) if vad else None,
        "kozbevagas": len(kozb),
        "kozbevagas_eszlelve": [f.kozbevagas_eszlelve_mp for f in kozb if f.kozbevagas_eszlelve_mp is not None],
        "kozbevagas_leallt": sum(f.levagva_ms is not None for f in kozb),
        "kozbevagas_nyugtazva": sum(f.levagas_nyugtazva for f in kozb), "korai": h.korai,
        "nyito_egyezes": h.nyito_egyezes, "visszamondva": visszamondva,
        "atiro_pontossag": statistics.mean(atiras) if atiras else None,
        "usd": usd, "ismeretlen_ar": h.keret.ismeretlen, "perc": h.hossz_s / 60,
        "perc_ar": usd / (h.hossz_s / 60) if h.hossz_s > 0 else None,
        "vege": h.vege_ok, "esemenyek": h.esemenyek, "hibak": h.hibak,
    }


def osszevetes(osszegek: list[dict]) -> str:
    """Markdown-táblázat: a (b) lánc 11-29-i mérése és az (a) út mostani mérései."""
    b = ALAPVONAL_B
    b_atlag = b["vad"] + b["atirat"][0] + b["modell"][0] + b["felolvasas"]
    b_rossz = b["vad"] + b["atirat"][1] + b["modell"][1] + b["felolvasas"]
    fej = ["Mérőszám", f"(b) lánc, 11-29 ({b['modellnev']})"] + [o["cim"] for o in osszegek]

    def kozb(o: dict) -> str:
        if not o["kozbevagas"]:
            return "nem volt közbevágás"
        esz = o["kozbevagas_eszlelve"]
        return (f"{o['kozbevagas']} közbevágás; a lejátszás leállt: {o['kozbevagas_leallt']}, a levágás nyugtázva: "
                f"{o['kozbevagas_nyugtazva']}" + (f"; észlelés átlag {_sz(statistics.mean(esz))} mp" if esz else ""))

    sorok = [
        ["Beszéd vége → első hang, átlag", f"~{_sz(b_atlag, 1)} mp ({_sz(b['vad'], 1)} + {_sz(b['atirat'][0], 1)} + "
         f"{_sz(b['modell'][0], 1)} + ~{_sz(b['felolvasas'], 1)})"] + [f"{_sz(o['atlag'])} mp" for o in osszegek],
        ["… medián", "—"] + [f"{_sz(o['median'])} mp" for o in osszegek],
        ["… legrosszabb", f"~{_sz(b_rossz, 1)} mp"] + [f"{_sz(o['legrosszabb'])} mp" for o in osszegek],
        ["1 mp alatti fordulók", "egy sem (5–10 mp csend)"] + [f"{o['egy_mp_alatt']} / {o['mert']}" for o in osszegek],
        ["Beszédvég-érzékelés", f"{_sz(b['vad'], 1)} mp, saját hangerőküszöb (zajban 3100)"]
        + [f"a szerver jelezte {_sz(o['vad_atlag'])} mp után" for o in osszegek],
        ["Közbevágás", "nem lehet (félduplex)"] + [kozb(o) for o in osszegek],
        ["Korai megszólalás (a mondat közepén)", "—"] + [str(o["korai"]) for o in osszegek],
        ["Nyitómondat szó szerint", "a kódból felolvasva"] + [_sz(o["nyito_egyezes"]) + " egyezés" for o in osszegek],
        ["Panaszszám visszamondva", "igen (1234)"]
        + [{True: "igen", False: "nem", None: "—"}[o["visszamondva"]] for o in osszegek],
        ["A túloldal átirata, szópontosság", "—"] + [_sz(o["atiro_pontossag"]) for o in osszegek],
        ["Perc ára", "nem naplózta"]
        + [f"{_sz(o['perc_ar'], 3)} USD/perc ({_sz(o['usd'], 3)} USD, {_sz(o['perc'], 1)} perc)"
           + (f"; {o['ismeretlen_ar']} tétel ára ismeretlen" if o["ismeretlen_ar"] else "") for o in osszegek],
    ]
    ki = ["| " + " | ".join(fej) + " |", "|" + "---|" * len(fej)]
    ki += ["| " + " | ".join(s) + " |" for s in sorok]
    jegyzet = [f"- {o['cim']}: {'fájlból, pontos beszédvég' if o['pontos'] else 'mikrofon, a beszéd vége a szerver jelzéséből'}; "
               f"vége: {o['vege']}" + (f"; események: {'; '.join(o['esemenyek'])}" if o["esemenyek"] else "")
               + (f"; hibák: {'; '.join(o['hibak'])}" if o["hibak"] else "") for o in osszegek]
    return "\n".join(ki + [""] + jegyzet) + "\n"


def fordulo_tabla(h: Hivas) -> str:
    ki = ["| # | túloldal | beszédvég-jelzés | első hang | közbevágás | ár (USD) |", "|---|---|---|---|---|---|"]
    for f in h.fordulok:
        kozb = (f"igen: {f.levagva_ms} ms után elhallgatott, észlelés {_sz(f.kozbevagas_eszlelve_mp)} mp"
                if f.kozbevagas else "")
        ki.append(f"| {f.n} | {(f.ugyintezo or f.elvart)[:60]} | {_sz(f.vad_keses)} mp | {_sz(f.keses)} mp | {kozb} | "
                  f"{_sz(f.usd, 4)} |")
    return "\n".join(ki) + "\n"


def kiir(h: Hivas, mappa: Path) -> dict:
    mappa.mkdir(parents=True, exist_ok=True)
    o = osszeg(h)
    with (mappa / "meres.jsonl").open("a", encoding="utf-8") as fajl:
        for f in h.fordulok:
            fajl.write(json.dumps({"futas": o["cim"], **asdict(f), "keses": f.keses, "vad_keses": f.vad_keses},
                                  ensure_ascii=False) + "\n")
        fajl.write(json.dumps({"futas": o["cim"], "osszeg": o}, ensure_ascii=False, default=str) + "\n")
    sorok = sorted(h.atirat, key=lambda a: a["t"])
    nev = h.b.sav.split()[0].replace(" ", "")
    (mappa / f"atirat_{nev}.md").write_text(
        "\n\n".join(f"**{a['ki']}:** {a['szoveg'] or '(nincs átirat)'}" for a in sorok) + "\n", encoding="utf-8")
    (mappa / f"fordulok_{nev}.md").write_text(fordulo_tabla(h), encoding="utf-8")
    if isinstance(h.kimenet, VirtualisKimenet) and h.kimenet.mentes:
        pcm = decode_mulaw(bytes(h.kimenet.mentes)) if h.b.telefon else bytes(h.kimenet.mentes)
        with wave.open(str(mappa / f"ugynok_hang_{nev}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(h.b.hz); w.writeframes(pcm)
    return o


def atirat_parok(h: Hivas) -> list[tuple[str, str]]:
    return [(a["ki"], a["szoveg"]) for a in sorted(h.atirat, key=lambda a: a["t"]) if a["szoveg"]]


def vallalas_kinyer(an, atirat: list[tuple[str, str]], m: mb.Megbizas) -> tuple[mb.Ajanlat, str, str] | None:
    """A kinyerés a modellé (mit vállaltak, szó szerinti idézettel), a döntés a kódé (`megfelelés`)."""
    szoveg = "\n".join(f"{ki}: {mit}" for ki, mit in atirat)
    v = an.beta.messages.create(
        model=hh.MODELL, max_tokens=600, output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        system=("Egy telefonhívás átiratából add meg, mit vállalt a túloldal a végén. Csak egy JSON-objektumot írj, más "
                "szöveget ne: {\"fajta\": egy ezek közül: " + ", ".join(VALLALAS_FAJTAK) + ", \"hatarido\": szöveg vagy "
                "null, \"feltetel\": szöveg vagy \"\", \"idezet\": a vállalás szó szerint az átiratból}. "
                "Ha nem vállaltak semmit, a fajta: semmi."),
        messages=[{"role": "user", "content": f"Megbízás: {m.cel}\n\nÁtirat:\n{szoveg}"}])
    nyers = "".join(b.text for b in v.content if b.type == "text")
    talalat = re.search(r"\{.*\}", nyers, re.S)
    if not talalat:
        return None
    try:
        adat = json.loads(talalat.group(0))
    except ValueError:
        return None
    a = mb.Ajanlat(hivott="panaszügyintézés (szerepjáték)", szam="", feltetel=str(adat.get("feltetel") or ""),
                   idezet=str(adat.get("idezet") or ""))
    return a, str(adat.get("fajta") or "egyeb"), str(adat.get("hatarido") or "")


def megfeleles_sor(m: mb.Megbizas, kinyert: tuple[mb.Ajanlat, str, str] | None) -> str:
    """A KÓD dönt: a vállalás fajtája az elfogadhatók között van-e, és a `megbizas.megfelel` általános feltételei."""
    if kinyert is None:
        return "**Megfelelés (kód):** a vállalást nem sikerült kinyerni az átiratból — a Kommandant döntse el."
    a, fajta, hatarido = kinyert
    jo, okok = mb.megfelel(m, a)
    if fajta not in ELFOGADHATO:
        jo, okok = False, [f"a vállalás ({fajta}) nem az, amit a megbízás elfogad"] + okok
    return (f"**Megfelelés (kód):** {'belefér a megbízásba' if jo else 'NEM fér bele: ' + '; '.join(okok)}. "
            f"Vállalás: {fajta}" + (f", határidő: {hatarido}" if hatarido else "")
            + (f". Idézet: „{a.idezet}”" if a.idezet else ""))


def jelentes_keszit(h: Hivas, mappa: Path, naplo=print) -> None:
    """A hívás UTÁN: Claude kinyer és összefoglal, a kód dönt és fejlécet ír (azonosítók a megbízásból)."""
    parok = atirat_parok(h)
    if not parok:
        return
    try:
        import anthropic
        an = anthropic.Anthropic(api_key=hh.kulcs())
        jel = hh.osszefoglalo(an, parok, h.m)
        jel = jel.rstrip() + "\n\n" + megfeleles_sor(h.m, vallalas_kinyer(an, parok, h.m)) + "\n"
    except (Exception, SystemExit) as e:        # noqa: BLE001 — a jelentés hibája ne vigye el a mérést
        jel = f"(a jelentés nem készült el: {type(e).__name__}: {e})\n"
    nev = h.b.sav.split()[0]
    (mappa / f"jelentes_{nev}.md").write_text(jel, encoding="utf-8")
    naplo("── JELENTÉS ──\n" + jel)


# ══ futtatás ════════════════════════════════════════════════════════════════════════════════════════════════════

async def fajl_futas(b: Beallitas, mappa: Path, keret: Keret, *, szaraz: bool, naplo=print, hang_ment: bool = False,
                     ora: Ora | None = None, kapcs=None, hangok: list[bytes] | None = None) -> Hivas:
    """Egy automatikus mérés: a forgatókönyv hangként, valós időben; hang ki nem szól."""
    ora = ora or Ora()
    m = hh.megbizas()
    if hangok is None:
        try:
            hangok = szintetikus_hangok(FORGATOKONYV, b, mappa.parent / "szintetikus")
        except Exception as e:  # noqa: BLE001 — Piper nélkül (csak a hamis szerverrel) szinuszjel megy
            if not szaraz:
                raise SystemExit(f"a szintetikus hang nem készült el ({type(e).__name__}: {e})")
            naplo(f"(Piper nélkül: szinuszjel megy a mondatok helyett — {type(e).__name__})")
            hangok = [hangjel(b) for _ in FORGATOKONYV]
    if kapcs is None:
        kapcs = HamisKapcsolat(ora, atiratok=[s.szoveg for s in FORGATOKONYV]) if szaraz else \
            await OpenAIKapcsolat.nyit(openai_kulcs_vagy_kilep(), b.modell)
    kimenet = VirtualisKimenet(ora, b)
    if hang_ment:
        kimenet.mentes = bytearray()
    h = Hivas(kapcs, m, b, FajlForras(FORGATOKONYV, hangok), kimenet, ora=ora, keret=keret, naplo=naplo)
    naplo(f"══ fájlos mérés: {b.modell}, {b.sav}, {b.vad}_vad{' (HAMIS szerver)' if szaraz else ''}")
    await h.fut()
    return h


async def mikrofon_futas(b: Beallitas, mappa: Path, keret: Keret, *, hangkimenet: str, stop: Path, naplo=print,
                         hang_ment: bool = False) -> Hivas:
    ora = Ora()
    m = hh.megbizas()
    szuro = None
    felvevo = lejatszo = None
    felduplex = hangkimenet == "felduplex"
    if hangkimenet == "hangszoro":
        szuro = Visszhangszuro(mappa)
        if szuro.indit():
            felvevo, lejatszo = szuro.felvevo, szuro.lejatszo
            naplo("visszhangszűrő kész (webrtc, ideiglenes PipeWire-folyamat): közbe lehet vágni")
        else:
            szuro, felduplex = None, True
            naplo("!! a visszhangszűrő nem indult: félduplex (amíg az ügynök beszél, a mikrofon néma)")
    b.zajszuro = "far_field" if hangkimenet != "fejhallgato" else "near_field"
    kapcs = await OpenAIKapcsolat.nyit(openai_kulcs_vagy_kilep(), b.modell)
    kimenet = Hangszoro(ora, b, lejatszo)
    if hang_ment:
        kimenet.mentes = bytearray()
    h = Hivas(kapcs, m, b, MikrofonForras(b, felvevo, felduplex), kimenet, ora=ora, keret=keret, naplo=naplo, stop=stop)
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGINT, lambda: h.befejez("Ctrl+C"))
    try:
        naplo(f"══ élő hívás: {b.modell}, {b.sav}, {b.vad}_vad, hang: {hangkimenet}{' → félduplex' if felduplex else ''}")
        naplo("☎ csörög… (vedd fel: „Tessék, panaszügyintézés”)")
        await asyncio.to_thread(hh.csenges, 2)
        await h.fut()
    finally:
        loop.remove_signal_handler(signal.SIGINT)
        if szuro is not None:
            szuro.leallit()
    return h


def openai_kulcs_vagy_kilep() -> str:
    k = hh.openai_kulcs()
    if not k:
        raise SystemExit("nincs OpenAI-kulcs (OPENAI_API_KEY a környezetben, a Railway `web` változói között vagy a "
                         "titoktárban). Kulcs nélkül: --szaraz")
    return k


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Élő hívás, (a) út: beszédből beszéd élő modellel (OpenAI Realtime)")
    ap.add_argument("--fajl", action="store_true", help="automatikus mérés szintetikus mondatokkal, hang nélkül")
    ap.add_argument("--szaraz", action="store_true", help="hamis szerverrel, kulcs és hálózat nélkül")
    ap.add_argument("--telefon", action="store_true", help="8 kHz G.711 (fájlos módban: csak ez a sáv)")
    ap.add_argument("--szeles", action="store_true", help="fájlos módban: csak a 24 kHz-es sáv")
    ap.add_argument("--modell", default=MODELL)
    ap.add_argument("--hang", default=HANG)
    ap.add_argument("--vad", choices=("server", "semantic"), default="server")
    ap.add_argument("--hangkimenet", choices=("hangszoro", "fejhallgato", "felduplex"), default="hangszoro")
    ap.add_argument("--max-usd", type=float, default=MAX_USD, help="a futás költési határa (USD)")
    ap.add_argument("--jelentes-nelkul", action="store_true", help="ne készüljön Claude-jelentés a hívás után")
    ap.add_argument("--hang-ment", action="store_true", help="az ügynök hangját WAV-ba menti")
    ap.add_argument("--kimenet", default=str(Path.home() / "hivasok" / (time.strftime("%Y%m%d_%H%M%S") + "_elo")))
    ap.add_argument("--stop", default=str(Path.home() / "hivasok" / "stop"))
    a = ap.parse_args(argv)
    mappa = Path(a.kimenet)
    mappa.mkdir(parents=True, exist_ok=True)
    naplo_f = (mappa / "hivas.log").open("a", encoding="utf-8")

    def naplo(sor: str) -> None:
        naplo_f.write(sor + "\n")
        naplo_f.flush()
        print(sor, flush=True)

    keret = Keret(max_usd=a.max_usd)
    osszegek = []
    if a.fajl or a.szaraz:
        savok = [True] if a.telefon else [False] if a.szeles else [False, True]
        for telefon in savok:
            if keret.tullepve:
                naplo(f"!! a költési határ elérve ({keret.elkoltve:.2f} USD): a többi sáv elmarad")
                break
            b = Beallitas(modell=a.modell, hang=a.hang, telefon=telefon, vad=a.vad)
            h = asyncio.run(fajl_futas(b, mappa, keret, szaraz=a.szaraz, naplo=naplo, hang_ment=a.hang_ment))
            osszegek.append(kiir(h, mappa))
            naplo(fordulo_tabla(h))
            if not (a.szaraz or a.jelentes_nelkul):
                jelentes_keszit(h, mappa, naplo)
    else:
        b = Beallitas(modell=a.modell, hang=a.hang, telefon=a.telefon, vad=a.vad)
        h = asyncio.run(mikrofon_futas(b, mappa, keret, hangkimenet=a.hangkimenet, stop=Path(a.stop), naplo=naplo,
                                       hang_ment=a.hang_ment))
        osszegek.append(kiir(h, mappa))
        naplo(fordulo_tabla(h))
        if not a.jelentes_nelkul:
            jelentes_keszit(h, mappa, naplo)
    tabla = osszevetes(osszegek)
    (mappa / "osszevetes.md").write_text(tabla, encoding="utf-8")
    naplo("── ÖSSZEVETÉS a (b) lánc 11-29-i mérésével ──\n" + tabla)
    naplo(f"elköltve: {keret.elkoltve:.3f} USD" + (f" (+{keret.ismeretlen} ismeretlen árú tétel)" if keret.ismeretlen else "")
          + f"; a kimenet: {mappa}")


if __name__ == "__main__":
    main()
