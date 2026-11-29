"""A helyi hívás füle: külön folyamat a videoforge2 környezetében (ott van a faster-whisper és a GPU-könyvtárak).
Soronként egy WAV-útvonalat kap a bemenetén, soronként egy JSON-t ad vissza: {"szoveg": …, "mp": …}."""
import json
import sys
import time
import wave

import numpy as np

from faster_whisper import WhisperModel

MODELL = sys.argv[1] if len(sys.argv) > 1 else "large-v3"
try:
    m = WhisperModel(MODELL, device="cuda", compute_type="int8_float16")
    list(m.transcribe(np.zeros(8000, dtype=np.float32), language="hu")[0])     # bemelegítés: a hiányzó GPU-könyvtár itt derül ki
    hol = "gpu"
except Exception:
    m = WhisperModel("medium", device="cpu", compute_type="int8")
    hol = "cpu"
print(json.dumps({"kesz": True, "hol": hol}), flush=True)
for sor in sys.stdin:
    ut = sor.strip()
    if not ut:
        continue
    t = time.time()
    try:
        with wave.open(ut, "rb") as w:      # a WAV-ot magunk olvassuk be: a környezet hangdekódolója (av) verzióhibás
            hz, nyers = w.getframerate(), w.readframes(w.getnframes())
        hang = np.frombuffer(nyers, dtype=np.int16).astype(np.float32) / 32768.0
        if hz != 16000:
            hang = np.interp(np.arange(0, len(hang), hz / 16000.0), np.arange(len(hang)), hang).astype(np.float32)
        szegmensek, _ = m.transcribe(hang, language="hu", beam_size=3, condition_on_previous_text=False,
                                     initial_prompt="Telefonos panaszügyintézés: dugattyú, számlaszám, csere, visszatérítés, jegyzőkönyv.")
        szoveg = " ".join(s.text.strip() for s in szegmensek if s.no_speech_prob < 0.8).strip()
        print(json.dumps({"szoveg": szoveg, "mp": round(time.time() - t, 2)}, ensure_ascii=False), flush=True)
    except Exception as e:
        print(json.dumps({"szoveg": "", "hiba": f"{type(e).__name__}: {e}"}, ensure_ascii=False), flush=True)
