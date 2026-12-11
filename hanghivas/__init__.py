"""HANGHÍVÁS (2026-12-03) — a hangügynök valódi, kétirányú hívásokban: Signal először, Viber és WhatsApp előkészítve.

A Kommandant (12-03): „A signalunkra rá akarjuk kötni a voice agentünket.” — „Nem kell szó szerint követni a promptot,
ha van jobb megoldásod.”

A JOBB ÚT (a prompt a Signal Desktop gépi kezelését kérte):
  A gépen futó signal-cli 0.14.10 maga tud hanghívást (0.14.2 óta, „experimental”): hívásonként egy
  `signal-call-tunnel` folyamatot indít (a Signal saját RingRTC-je), a hívás állapotát JSON-RPC eseményként adja
  (`callEvent`: RINGING_OUTGOING / RINGING_INCOMING / CONNECTING / CONNECTED / RECONNECTING / ENDED). A hang a tunnel
  csöves módjában (`SIGNAL_CALL_TUNNEL_AUDIO_MODE=pipe`) egy Unix-socketen jön és megy: 48 kHz, mono, 16 bit, 10 ms-os
  keretek. Így NINCS képernyő-automatizálás (Waylanden ez a gyenge pont), NINCS virtuális hangeszköz a gépen (a
  Kommandant hangbeállításához a hívás nem nyúl, nincs mit visszaállítani), és a „kapcsolódott” állapot a protokollból
  jön, nem egy gombnyomásból.

RÉTEGEK
  allapot.py        a hívás állapotgépe (IDLE → DIALING/RINGING → CONNECTING → ACTIVE → ENDING → ENDED | FAILED)
  szolgaltato.py    a szolgáltatók közös felülete és a képességek őszinte jelentése (ami nem megy, az hibát ad)
  szolgaltatok/     signal (a signal-gep reléjén át), mock (tesztekhez), viber, whatsapp (képesség-jelentés)
  hang.py           a hangösszekötés: a tunnel csöve ↔ az ügynök (újramintavételezés 48↔24 kHz, ütemezés, mérés)
  ugynok.py         a meglévő hangügynök (`probak/elo_hivas_realtime.py`, OpenAI Realtime) a hívásra kötve
  kezelo.py         a hívások kezelője: engedély-kapuk, egyidejűség, időkorlátok, takarítás, mérés
  szolgalat.py      helyi szolgáltatás (systemd --user), vezérlő-socket a parancssornak és a futárnak
  __main__.py       parancssor: start, answer, end, status, providers, devices, test-audio

A SZABÁLYOK (kód tartja, nem prompt):
  * valódi hívás csak a Kommandant kifejezett engedélyével és csak engedélyezett partnernek indul;
  * az ügynök a hívás elején kimondja, hogy gépi asszisztens, és kinek a megbízásából beszél (a mondat a kódból jön);
  * hangfelvétel nem marad; az átirat megőrzése beállítás kérdése (alapból nem marad);
  * a meglévő Signal-üzenetküldés (signal-gep) változatlan: a hívás a reléjén át megy, a szűrőjét nem érinti.
"""
