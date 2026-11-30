"""A helyi hívás füle: külön folyamat a videoforge2 környezetében (ott van a faster-whisper).
Soronként egy WAV-útvonalat kap a bemenetén, soronként egy JSON-t ad vissza: {"szoveg": …, "mp": …}.
Az első sora: {"kesz": true, "hol": "gpu"|"cpu", "ok": <ha CPU: miért nem GPU>}.

JAVÍTVA (11-30), a 11-29-i próba hibái:
  (1) NINCS szószedet (initial_prompt / hotwords). Zajra a modell a neki adott szószedetet adta vissza
      („Dugattyú, számlaszám, csere, visszatérítés, jegyzőkönyv.”). A zajt a beszédszűrő (Silero VAD, a
      faster-whisper része) dobja el, mielőtt a modell hallucinálna rá.
  (3) GPU: a videoforge2 környezetéből hiányzik a `libcublas.so.12` (és a cuDNN 9). A hívó (`helyi_hivas.Atiro`)
      az `LD_LIBRARY_PATH`-ba teszi a gépen meglévő CUDA 12-könyvtárakat (`~/.local/share/claus-hang/cuda12`);
      a betöltő itt csak kipróbálja, és ha mégsem megy, kimondja az okát.
"""
import json
import sys
import time
import wave

import numpy as np

#: Az átírás beállítása — szószedet NINCS benne (lásd fent, (1)).
ATIRAS = dict(language="hu", beam_size=3, condition_on_previous_text=False, vad_filter=True,
              vad_parameters={"min_silence_duration_ms": 300})
#: Ennél biztosabban nem-beszéd szakaszt eldobunk (a VAD után maradt zajdarab).
NEM_BESZED = 0.8


def betolt(modell: str, WhisperModel=None):
    """→ (modell, "gpu"|"cpu", ok). A GPU-t egy néma bemelegítés próbálja ki: a hiányzó könyvtár itt derül ki."""
    if WhisperModel is None:
        from faster_whisper import WhisperModel
    try:
        m = WhisperModel(modell, device="cuda", compute_type="int8_float16")
        list(m.transcribe(np.zeros(8000, dtype=np.float32), language="hu")[0])
        return m, "gpu", ""
    except Exception as e:      # noqa: BLE001 — bármi a GPU-n: CPU-ra váltunk, és kimondjuk, miért
        return WhisperModel("medium", device="cpu", compute_type="int8"), "cpu", f"{type(e).__name__}: {e}"[:300]


def hang_beolvas(ut: str) -> np.ndarray:
    """16 kHz-es lebegőpontos minta. A WAV-ot magunk olvassuk be: a környezet hangdekódolója (av) verzióhibás."""
    with wave.open(ut, "rb") as w:
        hz, nyers = w.getframerate(), w.readframes(w.getnframes())
    hang = np.frombuffer(nyers, dtype=np.int16).astype(np.float32) / 32768.0
    if hz != 16000:
        hang = np.interp(np.arange(0, len(hang), hz / 16000.0), np.arange(len(hang)), hang).astype(np.float32)
    return hang


def atir(m, ut: str) -> dict:
    t = time.time()
    szegmensek, _ = m.transcribe(hang_beolvas(ut), **ATIRAS)
    szoveg = " ".join(s.text.strip() for s in szegmensek if s.no_speech_prob < NEM_BESZED).strip()
    return {"szoveg": szoveg, "mp": round(time.time() - t, 2)}


def main() -> None:
    m, hol, ok = betolt(sys.argv[1] if len(sys.argv) > 1 else "large-v3")
    print(json.dumps({"kesz": True, "hol": hol, "ok": ok}, ensure_ascii=False), flush=True)
    for sor in sys.stdin:
        ut = sor.strip()
        if not ut:
            continue
        try:
            ki = atir(m, ut)
        except Exception as e:      # noqa: BLE001 — egy rossz felvétel ne állítsa le a fület
            ki = {"szoveg": "", "hiba": f"{type(e).__name__}: {e}"}
        print(json.dumps(ki, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
