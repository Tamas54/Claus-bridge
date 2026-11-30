"""HELYI HÍVÁS (2026-11-29) — a telefonos ügyintéző próbája telefon nélkül: a gép mikrofonján és hangszóróján.

A Kommandant: „hívjon fel engem itt a gépen a voice agent … most a panaszügyintéző vagyok én, ő intézi a nevemben az
ügyet.” Ez az Opus-prompt 11 első mérése kicsiben: a magyar élő beszéd lánca (felismerés → Claude → felolvasás) a
`megbizas.py` felhatalmazásával, szolgáltató és tárcsázás nélkül.

A LÁNC
  fül:   `arecord` 16 kHz → energia-alapú beszédvég-érzékelés → OpenAI átirat (ha van kulcs), különben helyi Whisper
         (faster-whisper külön folyamatban; a gépen a GPU-könyvtár hiányzik, ezért az CPU-n megy, lassabban)
  agy:   Claude Opus 5.5 az Anthropic API-n, folyamatos kimenettel, mondatonként adva tovább
  száj:  OpenAI felolvasás (ha van érvényes kulcs: szebb hang), különben helyi Piper magyar hang (hu_HU-imre) → `aplay`
Kulcs nélkül a hang a gépen marad; kulccsal a megszólalások hangja az átíróhoz, az ügynök mondatai a felolvasóhoz mennek.
MÉRVE (11-29): Opus 5.5, alacsony erőfeszítéssel 1,5–2,9 mp az első mondatig; a Haiku 5.5 gyorsabb (0,8–1,2 mp), de
megismételte a köszönést, amit az utasítás tiltott; a gyors mód az első mondatig nem volt gyorsabb.

Előfeltétel (a gépen a `~/.local/share/claus-hang/` mappában van; máshol: `HANGLIB`, `HANGMODELL`, `WHISPER_PYTHON`,
`WHISPER_CUDA_LIB` környezeti változók):
  pip install --target <HANGLIB> piper-tts;  a hang: rhasspy/piper-voices hu/hu_HU/imre/medium (onnx + json);
  a fül egy olyan Python, amelyben van faster-whisper (a gépen: ~/videoforge2/.venv);
  GPU-hoz a CUDA 12 cuBLAS és cuDNN 9 könyvtára (`cuda12/cublas`, `cuda12/cudnn`: a gépen meglévő nvidia-csomagok
  kemény linkjei, 0 bájt többlet).
Félduplex: amíg az ügynök beszél, a mikrofon nem figyel (a hangszóró visszahallatszana) — közbevágni nem lehet.

JAVÍTVA (11-30), a 11-29-i próba négy hibája:
  (1) Az átíró nem kap szószedetet (sem az OpenAI, sem a helyi Whisper): zajra a szószedetet adta vissza.
  (2) Az azonosítók (számlaszám) a jelentésbe a megbízásból kerülnek (`megbizas.jelentes`), nem az átiratból.
  (3) A helyi Whisper GPU-n fut: a fül folyamata megkapja a CUDA 12-könyvtárakat (`whisper_kornyezet`). Mérve 11-30:
      large-v3, int8_float16, 3,6 mp-es mondat 0,9 mp alatt (CPU-n a medium modell kell, az lassabb és gyengébb).
  (4) A zajos szoba beszédvég-küszöbe (11-29: 3100): ezen a láncon marad az energia-alapú érzékelés; a kiváltója az
      élő modell szerveroldali érzékelése (`probak/elo_hivas_realtime.py`), ott saját küszöb nincs.

A KERET a kódból jön, nem a modellből: a nyitómondat (`megbizas.nyito_mondat`), a kimondható adatok és a hívás
utasítása (`megbizas.hivas_utasitas`). A szerepjáték ügyadatai KITALÁLTAK (lásd `UGY`).

Futtatás:  <bridge venv>/python probak/helyi_hivas.py            (a hívás)
           <bridge venv>/python probak/helyi_hivas.py --proba    (néma önellenőrzés: kulcsok, átirat, felolvasás, mikrofon)
Letétel:   mondd, hogy „viszonthallásra”, vagy hozd létre a `--stop` fájlt; legfeljebb 8 percig tart.
"""
from __future__ import annotations

import argparse
import io
import os
import queue
import re
import subprocess
import sys
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import megbizas as mb  # noqa: E402

MODELL = "claude-opus-5-5"
#: A próba tartós környezete a gépen (a 11-29-i scratch-mappa elveszne egy újraindításkor).
HANG_MAPPA = Path(os.environ.get("CLAUS_HANG") or Path.home() / ".local" / "share" / "claus-hang")
HANGLIB = Path(os.environ.get("HANGLIB") or HANG_MAPPA / "hanglib")
HANGMODELL = Path(os.environ.get("HANGMODELL") or HANG_MAPPA / "hangmodell" / "hu_HU-imre-medium.onnx")
WHISPER_PYTHON = os.environ.get("WHISPER_PYTHON") or str(Path.home() / "videoforge2" / ".venv" / "bin" / "python")
#: A CUDA 12 könyvtárai a Whisperhez (cuBLAS 12, cuDNN 9): a videoforge2 környezetéből hiányoznak (11-29, (3)).
CUDA12 = Path(os.environ.get("WHISPER_CUDA_LIB") or HANG_MAPPA / "cuda12")
WHISPER_MODELL = os.environ.get("WHISPER_MODELL") or "large-v3"
BE_HZ, KERET_MS = 16000, 30
KI_HZ = 22050       # a Piper-hang mintavétele; betöltéskor a modellből frissül
KERET = BE_HZ * KERET_MS // 1000
CSEND_VEG_MS, MAX_SZOLAS_S, VARAKOZAS_S, MAX_HIVAS_S = 900, 40, 14, 480
VEGE_JEL = "[VÉGE]"

#: A SZEREPJÁTÉK ügye — kitalált adatok, hogy legyen miről beszélni.
SZAMLASZAM = "RA-2026-1187"
UGY = f"""A megbízó egy repülőgépmotor-alkatrészt vásárolt Önöktől: 1 darab dugattyút.
- Számlaszám: {SZAMLASZAM}. A vásárlás napja: 2026. október 14. A vételár: 186 000 forint.
- A hiba: a szakszerű beépítés után, körülbelül hat üzemóra múlva a dugattyú szoknyája megrepedt. A hibát a
  karbantartó szerelő állapította meg és jegyzőkönyvbe vette; fénykép is készült róla.
- A megbízó a hibás alkatrészt megőrizte, vissza tudja küldeni.
AMIT A MEGBÍZÓ AKAR: elsősorban díjmentes cserét, a szállítási költség megtérítésével. Ha csere nem lehetséges
30 napon belül, akkor a teljes vételár visszatérítését.
AMIT ELFOGADHATSZ a nevében: díjmentes csere VAGY teljes vételár-visszatérítés, határidővel.
AMIT NEM fogadhatsz el, csak továbbítasz a megbízónak: levásárlás, utalvány, részleges visszatérítés, javítás,
vagy bármi, ami a megbízónak pénzbe kerül. Ilyenkor mondd: ezt továbbítom a megbízómnak, ő dönt.
AMIT KÉRJ a hívás végére: mit vállalnak, milyen határidővel, mi az ügy azonosítója (panaszszám), és hova küldje a
megbízó a hibás alkatrészt és a jegyzőkönyvet."""


def megbizas() -> mb.Megbizas:
    m = mb.Megbizas(cel="hibás repülőgépmotor-dugattyú miatti panasz intézése: díjmentes csere vagy a vételár visszatérítése",
                    fajta="ugyintezes", megbizo="Kende Tamás", kiadhato=("nev", "ugyfelszam"), lekothet=True,
                    engedely="kommandant, 2026-11-29: »ő intézi a nevemben az ügyet« (szerepjáték, helyi próba)",
                    azonositok={"Számlaszám": SZAMLASZAM})
    m.ellenoriz()
    return m


def rendszerszoveg(m: mb.Megbizas) -> str:
    return f"""Telefonos ügyintéző vagy: {m.megbizo} gépi asszisztense. Most egy alkatrész-kereskedés panaszügyintézőjével
beszélsz telefonon, {m.megbizo} megbízásából és az ő érdekében. A beszélgetés elején már elmondtad, hogy gépi
asszisztens vagy, és kinek a megbízásából telefonálsz — ezt ne ismételd.

AZ ÜGY
{UGY}

A HÍVÁS KERETE
{mb.hivas_utasitas(m, "lekotes")}
Az „ugyfelszam” itt a számlaszámot jelenti: azt kimondhatod. A megbízó telefonszámát, e-mail-címét, lakcímét, bankszámláját
nem ismered és nem adod meg: ha kérik, mondd, hogy a megbízód írásban megküldi.

HOGYAN BESZÉLJ
- Ez ÉLŐ TELEFONBESZÉLGETÉS: amit írsz, azt felolvassa egy gép. Egyszerre egy-két rövid mondat, legfeljebb három.
  Nincs felsorolás, nincs formázás, nincs zárójel, nincs rövidítés. A számokat úgy írd, ahogy kimondjuk
  („száznyolcvanhatezer forint”, „október tizennegyedikén”); a számlaszámot betűzve, tagolva.
- Magyarul, udvariasan, magázva. Tárgyszerű és kitartó vagy: ha kitérnek, visszatérsz a kérésre. Nem fenyegetőzöl.
- Egyszerre egy dolgot kérdezz, és várd meg a választ. Ha valamit nem értettél (a beszédfelismerés hibázhat), kérdezz
  vissza röviden, ne találgass.
- A hibás teljesítésre hivatkozhatsz köznyelven (a termék hibás volt, a megbízó cserét kér); jogszabályhelyet ne idézz.
- Ha megegyeztetek, MONDD VISSZA egy mondatban, mit vállaltak és milyen határidővel, és kérj megerősítést.
- Amikor az ügy lezárult vagy megakadt (megvan a vállalás és a panaszszám; vagy a döntést a megbízóhoz kell vinni; vagy
  az ügyintéző elköszönt), köszönj el röviden, és a válaszod LEGVÉGÉRE írd ki: {VEGE_JEL}
- Ne írj le semmit, ami nem kimondott szöveg — kivéve a {VEGE_JEL} jelet."""


# ══ kulcsok (soha nem íródnak ki) ═══════════════════════════════════════════════════════════════════════════════

def _kulcs_fajlbol(ut: Path, minta: str) -> str:
    try:
        m = re.search(minta, ut.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return m.group(0) if m else ""


def railway_valtozo(nev: str) -> str:
    """Egy Railway-változó értéke a Bridge `web` szolgáltatásából (a `railway` parancssorral); "" ha nincs vagy nem megy.
    Az érték soha nem íródik ki."""
    try:
        ki = subprocess.run(["railway", "variables", "--service", "web", "--kv"], capture_output=True, text=True,
                            timeout=30, cwd=str(Path(__file__).resolve().parent.parent))
    except (OSError, subprocess.SubprocessError):
        return ""
    for sor in ki.stdout.splitlines() if ki.returncode == 0 else ():
        if sor.startswith(f"{nev}="):
            return sor.split("=", 1)[1].strip()
    return ""


def kulcs() -> str:
    """Az Anthropic-kulcs: környezeti változóból, a Railway-ből, különben a Bridge kulcsa a Kommandant titoktárából."""
    a = (os.environ.get("ANTHROPIC_API_KEY") or railway_valtozo("ANTHROPIC_API_KEY")
         or _kulcs_fajlbol(Path.home() / "Documents" / "anthropic_bridge_api.md", r"sk-ant-[A-Za-z0-9_\-]{20,}"))
    if not a:
        raise SystemExit("hiányzó Anthropic-kulcs (ANTHROPIC_API_KEY)")
    return a


FELOLVASO, FELOLVASO_HANG = "gpt-4o-mini-tts", "ash"
HANG_UTASITAS = ("Beszélj magyarul, természetes, nyugodt, udvarias telefonos hangon, közepes tempóban. "
                 "Határozott, de nem rideg: felkészült ügyintéző, aki a megbízója érdekét képviseli.")


def openai_kulcs() -> str:
    """Az OpenAI-kulcs: környezeti változóból, a Railway-ből, különben a Kommandant titoktárából; "" ha nincs."""
    return (os.environ.get("OPENAI_API_KEY") or railway_valtozo("OPENAI_API_KEY")
            or _kulcs_fajlbol(Path.home() / "Documents" / "api_kulcsok.md", r"sk-(?:proj-)?[A-Za-z0-9_\-]{40,}"))


def openai_kliens():
    """OpenAI-kliens a felolvasáshoz, ha van érvényes kulcs; None, ha nincs."""
    k = openai_kulcs()
    if not k:
        return None
    try:
        import openai
        oa = openai.OpenAI(api_key=k, timeout=30)
        oa.models.retrieve(FELOLVASO)
        return oa
    except Exception:
        return None


# ══ hang ki ═════════════════════════════════════════════════════════════════════════════════════════════════════

class Szaj:
    """Mondatonként felolvas: a mondatok párhuzamosan készülnek, de sorban szólalnak meg."""

    def __init__(self, naplo, oa=None):
        global KI_HZ
        self.naplo, self.oa = naplo, oa
        self.zar = threading.Lock()
        if oa is not None:
            KI_HZ, self.fajta = 24000, f"OpenAI {FELOLVASO}"
            self.keszito = ThreadPoolExecutor(max_workers=3)    # a mondatok párhuzamosan készülnek, sorban szólnak
        else:
            sys.path.insert(0, str(HANGLIB))
            from piper import PiperVoice
            self.hang = PiperVoice.load(str(HANGMODELL))
            KI_HZ, self.fajta = int(self.hang.config.sample_rate), "helyi Piper"
            self.keszito = ThreadPoolExecutor(max_workers=1)
        self.sor: queue.Queue = queue.Queue()
        self.beszel = threading.Event()
        threading.Thread(target=self._jatszo, daemon=True).start()

    def hangga(self, szoveg: str) -> bytes:
        return b"".join(self._darabok(szoveg))

    def _darabok(self, szoveg: str):
        if self.oa is not None:
            with self.oa.audio.speech.with_streaming_response.create(
                    model=FELOLVASO, voice=FELOLVASO_HANG, input=szoveg, instructions=HANG_UTASITAS,
                    response_format="pcm") as valasz:
                yield from valasz.iter_bytes(4800)
        else:
            with self.zar:
                for d in self.hang.synthesize(szoveg):
                    yield d.audio_int16_bytes

    def _gyart(self, szoveg: str, cso: queue.Queue) -> None:
        try:
            for darab in self._darabok(szoveg):
                cso.put(darab)
        except Exception as e:
            self.naplo(f"!! felolvasási hiba: {type(e).__name__}: {e}")
        finally:
            cso.put(None)

    def mond(self, szoveg: str) -> None:
        """A mondat hangja azonnal készülni kezd (a következők is, előre), és sorban, érkezés közben szólal meg."""
        szoveg = szoveg.strip()
        if szoveg:
            self.beszel.set()
            cso: queue.Queue = queue.Queue()
            self.keszito.submit(self._gyart, szoveg, cso)
            self.sor.put(cso)

    def _jatszo(self) -> None:
        while True:
            cso = self.sor.get()
            p = subprocess.Popen(["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(KI_HZ), "-c", "1"], stdin=subprocess.PIPE)
            maradek = b""
            while (darab := cso.get()) is not None:
                darab = maradek + darab
                paros = len(darab) - len(darab) % 2
                maradek = darab[paros:]
                try:
                    p.stdin.write(darab[:paros])
                except BrokenPipeError:
                    break
            try:
                p.stdin.close()
            except OSError:
                pass
            p.wait()
            if self.sor.empty():
                time.sleep(0.3)         # a hangszóró lecsengése, mielőtt a mikrofon újra figyel
                if self.sor.empty():
                    self.beszel.clear()

    @staticmethod
    def lejatszik(pcm: bytes, hz: int) -> None:
        subprocess.run(["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(hz), "-c", "1"], input=pcm, check=False)

    def megvar(self) -> None:
        while self.beszel.is_set():
            time.sleep(0.05)


def csenges(n: int = 2) -> None:
    t = np.arange(int(KI_HZ * 1.0)) / KI_HZ
    hang = (0.25 * np.sin(2 * np.pi * 425 * t) * np.minimum(1, np.minimum(t, 1.0 - t) * 40) * 32767).astype(np.int16)
    szunet = np.zeros(int(KI_HZ * 0.9), dtype=np.int16)
    Szaj.lejatszik(np.concatenate([np.concatenate([hang, szunet])] * n).tobytes(), KI_HZ)


# ══ hang be ═════════════════════════════════════════════════════════════════════════════════════════════════════

class Ful:
    def __init__(self, szaj: Szaj | None, naplo):
        self.szaj, self.naplo = szaj, naplo
        self.p = subprocess.Popen(["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(BE_HZ), "-c", "1"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.kuszob = 500.0

    def _keret(self) -> np.ndarray:
        b = b""
        while len(b) < KERET * 2:
            resz = self.p.stdout.read(KERET * 2 - len(b))
            if not resz:
                raise RuntimeError("a mikrofon leállt (arecord)")
            b += resz
        return np.frombuffer(b, dtype=np.int16)

    @staticmethod
    def _rms(k: np.ndarray) -> float:
        return float(np.sqrt(np.mean(k.astype(np.float32) ** 2)))

    def kalibral(self, mp: float = 0.8) -> float:
        for _ in range(8):      # az indulás kattanása ne számítson
            self._keret()
        zaj = [self._rms(self._keret()) for _ in range(int(mp * 1000 / KERET_MS))]
        # a szoba alapzajának mediánja a mérce (egy koppanás ne vigye fel); a beszéd a mikrofon előtt ennek sokszorosa
        self.kuszob = min(4500.0, max(500.0, float(np.median(zaj)) * 3.0))
        return self.kuszob

    def hallgat(self, varakozas_s: float) -> bytes | None:
        """Egy megszólalás 16 kHz-es PCM-ben; None, ha `varakozas_s` alatt senki nem szólt. Amíg a száj beszél, süket."""
        elo: list[np.ndarray] = []          # fél másodperc előzmény, hogy a szó eleje ne vesszen el
        szoveg: list[np.ndarray] = []
        hangos = csend = 0
        kezdet = time.time()
        while True:
            k = self._keret()
            if self.szaj is not None and self.szaj.beszel.is_set():
                elo, szoveg, hangos, csend, kezdet = [], [], 0, 0, time.time()
                continue
            szint = self._rms(k)
            if not szoveg:
                elo = (elo + [k])[-17:]
                hangos = hangos + 1 if szint > self.kuszob else 0
                if hangos >= 3:
                    szoveg = list(elo)
                    csend = 0
                elif time.time() - kezdet > varakozas_s:
                    return None
                continue
            szoveg.append(k)
            csend = csend + 1 if szint < self.kuszob * 0.8 else 0
            if csend * KERET_MS >= CSEND_VEG_MS or len(szoveg) * KERET_MS >= MAX_SZOLAS_S * 1000:
                return np.concatenate(szoveg).tobytes()

    def zar(self) -> None:
        self.p.terminate()


def wav(pcm: bytes, hz: int) -> io.BytesIO:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(hz); w.writeframes(pcm)
    b.seek(0)
    b.name = "szolas.wav"
    return b


def whisper_kornyezet(alap: dict | None = None) -> dict:
    """A fül folyamatának környezete: a CUDA 12-könyvtárak (ha megvannak) az `LD_LIBRARY_PATH` elejére — a betöltő
    ezt a folyamat indulásakor olvassa, ezért nem lehet a munkáson belül beállítani."""
    env = dict(os.environ if alap is None else alap)
    mappak = [str(CUDA12 / al) for al in ("cublas", "cudnn") if (CUDA12 / al).is_dir()]
    if mappak:
        env["LD_LIBRARY_PATH"] = ":".join(mappak + ([env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else []))
    return env


class Atiro:
    """A fül átírója: OpenAI, ha van kulcs, különben a helyi Whisper külön folyamatban (más Python-környezet).
    Szószedetet egyik sem kap (11-29, (1)): zajra azt adták vissza."""

    def __init__(self, naplo, oa=None):
        import json
        import tempfile
        self.json, self.mappa, self.oa, self.p, self.n = json, Path(tempfile.mkdtemp(prefix="hivas_")), oa, None, 0
        if oa is not None:
            self.hol = "OpenAI gpt-4o-transcribe"
            return
        self.p = subprocess.Popen([WHISPER_PYTHON, str(Path(__file__).with_name("_whisper_munkas.py")), WHISPER_MODELL],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                  bufsize=1, env=whisper_kornyezet())
        kesz = self.json.loads(self.p.stdout.readline() or "{}")
        if not kesz.get("kesz"):
            raise RuntimeError("a Whisper-munkás nem indult el")
        self.hol = f"helyi Whisper, {kesz['hol']}" + (f" (GPU nem: {kesz['ok']})" if kesz.get("ok") else "")

    def __call__(self, pcm: bytes, hz: int = BE_HZ) -> str:
        if self.oa is not None:
            return (self.oa.audio.transcriptions.create(           # prompt (szószedet) szándékosan nincs: (1)
                model="gpt-4o-transcribe", file=wav(pcm, hz), language="hu").text or "").strip()
        self.n += 1
        ut = self.mappa / f"szolas_{self.n}.wav"
        ut.write_bytes(wav(pcm, hz).read())
        self.p.stdin.write(f"{ut}\n")
        self.p.stdin.flush()
        ki = self.json.loads(self.p.stdout.readline() or "{}")
        ut.unlink(missing_ok=True)
        return (ki.get("szoveg") or "").strip()

    def zar(self) -> None:
        if self.p is not None:
            self.p.terminate()


# ══ agy ═════════════════════════════════════════════════════════════════════════════════════════════════════════

_MONDATVEG = re.compile(r"(.+?[.!?…])(\s+|$)", re.S)


def valaszol(an, rendszer: str, uzenetek: list[dict], mond, naplo) -> tuple[str, float]:
    """Claude válasza folyamatosan; minden kész mondat azonnal megy a szájnak. Vissza: a teljes szöveg és az első
    mondatig eltelt idő."""
    alap = dict(model=MODELL, max_tokens=1200, system=rendszer, messages=uzenetek,
                output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    kezdet, elso = time.time(), 0.0
    puffer = teljes = ""
    with an.beta.messages.stream(**alap) as folyam:
        for darab in folyam.text_stream:
            puffer += darab
            teljes += darab
            while (m := _MONDATVEG.match(puffer)) and VEGE_JEL[:2] not in m.group(1):
                if not elso:
                    elso = time.time() - kezdet
                mond(m.group(1))
                puffer = puffer[m.end():]
        veg = folyam.get_final_message()
    if veg.stop_reason == "refusal":
        naplo("!! a modell elutasította a választ")
    maradek = puffer.replace(VEGE_JEL, "").strip()
    if maradek:
        mond(maradek)
    return teljes.strip(), elso or (time.time() - kezdet)


JELENTES_UTASITAS = (
    "Egy telefonhívás átiratából írj rövid, tárgyszerű jelentést a megbízónak, magyarul, kijelentő módban. "
    "Pontok: Mit vállalt a túloldal (szó szerinti idézettel az átiratból). Határidő. Ügyazonosító. "
    "A megbízó teendője. Ami nyitva maradt. Ha valami nem hangzott el, írd: nem hangzott el. Ne találj ki semmit. "
    "A megbízó és a megbízás azonosítói (például a számlaszám) a jelentés elején állnak, a kód teszi oda: ezeket ne "
    "írd ki újra. A hívásban kapott új azonosítót (például panaszszám) idézetben add, és írd mellé: hallás szerint.")


def osszefoglalo(an, atirat: list[tuple[str, str]], m: mb.Megbizas) -> str:
    """A jelentés: Claude törzse, előtte a kód fejléce; az azonosítók a megbízásból (`megbizas.jelentes`, (2))."""
    szoveg = "\n".join(f"{ki}: {mit}" for ki, mit in atirat)
    v = an.beta.messages.create(
        model=MODELL, max_tokens=1500, output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        system=JELENTES_UTASITAS,
        messages=[{"role": "user", "content": f"Megbízás: {m.cel}\n\nÁtirat:\n{szoveg}"}])
    return mb.jelentes(m, "".join(b.text for b in v.content if b.type == "text"))


# ══ a hívás ═════════════════════════════════════════════════════════════════════════════════════════════════════

def hivas(kimenet: Path, stop: Path) -> None:
    import anthropic
    an = anthropic.Anthropic(api_key=kulcs())
    kimenet.mkdir(parents=True, exist_ok=True)
    naplo_f = (kimenet / "hivas.log").open("a", encoding="utf-8")

    def naplo(sor: str) -> None:
        naplo_f.write(f"{time.strftime('%H:%M:%S')} {sor}\n"); naplo_f.flush()
        print(sor, flush=True)

    m = megbizas()
    rendszer = rendszerszoveg(m)
    oa = openai_kliens()
    szaj = Szaj(naplo, oa)
    atir = Atiro(naplo, oa)
    naplo(f"a fül kész ({atir.hol}); a száj kész ({szaj.fajta}, {KI_HZ} Hz)")
    ful = Ful(szaj, naplo)
    atirat: list[tuple[str, str]] = []
    uzenetek: list[dict] = []
    kesesek: list[float] = []
    try:
        naplo(f"mikrofon-küszöb: {ful.kalibral():.0f}")
        naplo("☎ csörög…")
        csenges(2)
        naplo("várom, hogy felvedd (szólj bele: „Tessék, panaszügyintézés”)")
        elso = ful.hallgat(25)
        if elso is None:
            naplo("nem vette fel senki — a hívás véget ért")
            return
        udv = atir(elso)
        naplo(f"ÜGYINTÉZŐ: {udv}")
        atirat.append(("ügyintéző", udv))
        nyito = mb.nyito_mondat(m)
        szaj.mond(nyito)
        atirat.append(("ügynök", nyito))
        uzenetek.append({"role": "user", "content": f"(Az ügyintéző felvette a telefont, ezt mondta: „{udv}”. A nyitómondatod "
                                                    f"már elhangzott: „{nyito}”. Most mondd el röviden, miért telefonálsz.)"})
        kezdet = time.time()
        nema = 0
        while True:
            t0 = time.time()
            valasz, elso_mondat = valaszol(an, rendszer, uzenetek, szaj.mond, naplo)
            kesesek.append(elso_mondat)
            tiszta = valasz.replace(VEGE_JEL, "").strip()
            naplo(f"ÜGYNÖK ({elso_mondat:.1f} mp az első mondatig): {tiszta}")
            atirat.append(("ügynök", tiszta))
            uzenetek.append({"role": "assistant", "content": valasz})
            szaj.megvar()
            if VEGE_JEL in valasz:
                naplo("az ügynök letette")
                break
            if stop.exists() or time.time() - kezdet > MAX_HIVAS_S:
                naplo("a hívás megszakítva (stop vagy időkorlát)")
                break
            pcm = ful.hallgat(VARAKOZAS_S)
            if pcm is None:
                nema += 1
                if nema >= 2:
                    naplo("a túloldal nem szól — a hívás véget ért")
                    break
                uzenetek.append({"role": "user", "content": "(Csend a vonalban, a túloldal nem szólt. Kérdezz rá röviden, hogy hallanak-e.)"})
                continue
            nema = 0
            t1 = time.time()
            szoveg = atir(pcm)
            naplo(f"ÜGYINTÉZŐ (átirat {time.time() - t1:.1f} mp): {szoveg}")
            if not szoveg:
                uzenetek.append({"role": "user", "content": "(Érthetetlen zaj volt a vonalban. Kérd meg udvariasan, hogy ismételje meg.)"})
                continue
            atirat.append(("ügyintéző", szoveg))
            uzenetek.append({"role": "user", "content": szoveg})
            _ = t0
    finally:
        ful.zar()
        atir.zar()
        if atirat:
            (kimenet / "atirat.md").write_text("\n\n".join(f"**{ki}:** {mit}" for ki, mit in atirat) + "\n", encoding="utf-8")
            try:
                jel = osszefoglalo(an, atirat, m)
            except Exception as e:
                jel = f"(a jelentés nem készült el: {type(e).__name__}: {e})"
            (kimenet / "jelentes.md").write_text(jel + "\n", encoding="utf-8")
            if kesesek:
                naplo(f"válaszkésés az első mondatig: átlag {sum(kesesek) / len(kesesek):.1f} mp, legrosszabb {max(kesesek):.1f} mp "
                      f"(ehhez jön az átirat és a felolvasás indulása)")
            naplo("── JELENTÉS ──\n" + jel)
        naplo("VÉGE")


def proba() -> None:
    """Néma önellenőrzés: kulcsok, felolvasás → átirat körbe (hang nélkül), Claude egy mondata, mikrofonszint."""
    import anthropic
    an = anthropic.Anthropic(api_key=kulcs())
    t = time.time()
    oa = openai_kliens()
    szaj = Szaj(print, oa)
    print(f"száj: {szaj.fajta} kész {time.time() - t:.1f} mp alatt, {KI_HZ} Hz")
    t = time.time()
    pcm = szaj.hangga("Jó napot kívánok! A számlaszám R A, kétezer-huszonhat, tizenegy nyolcvanhét. A dugattyú szoknyája megrepedt.")
    print(f"felolvasás: {len(pcm) / 2 / KI_HZ:.1f} mp hang, {time.time() - t:.2f} mp alatt")
    t = time.time()
    atir = Atiro(print, oa)
    print(f"fül: {atir.hol} kész {time.time() - t:.1f} mp alatt")
    t = time.time()
    print("átirat vissza:", atir(pcm, KI_HZ) or "(üres)", f"[{time.time() - t:.2f} mp]")
    atir.zar()
    mondatok: list[str] = []
    m = megbizas()
    szoveg, elso = valaszol(an, rendszerszoveg(m), [{"role": "user", "content": "(Az ügyintéző felvette: „Tessék, panaszügyintézés.” "
                            "A nyitómondatod már elhangzott. Most mondd el röviden, miért telefonálsz.)"}], mondatok.append, print)
    print(f"Claude ({elso:.1f} mp az első mondatig, {len(mondatok)} mondat): {szoveg}")
    ful = Ful(None, print)
    try:
        print(f"mikrofon: küszöb {ful.kalibral(1.0):.0f} (350 = csend; ha több ezer, zajos a szoba)")
    finally:
        ful.zar()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--proba", action="store_true")
    ap.add_argument("--kimenet", default=str(Path.home() / "hivasok" / time.strftime("%Y%m%d_%H%M%S")))
    ap.add_argument("--stop", default=str(Path.home() / "hivasok" / "stop"))
    a = ap.parse_args()
    proba() if a.proba else hivas(Path(a.kimenet), Path(a.stop))
