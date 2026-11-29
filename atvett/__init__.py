"""ÁTVETT KÓD (2026-11-29) — más nyílt projektekből változatlanul beemelt csomagok.

`openjarvis/`: az OpenJarvis (Stanford, Apache-2.0) csatornái és adatkapcsolói. A fájlok VÁLTOZATLANOK, hogy az
upstream frissítése egy másolás legyen; a Bridge-hez a `csatornak.py` és az `adattar.py` illeszti őket. A forrás és a
pontos commit: `atvett/openjarvis/UPSTREAM`; a licenc: `atvett/openjarvis/LICENSE`.

SZÁNDÉKOSAN KIMARADT (házi szabály: SQLite nincs; és ami csak macOS-en él):
  connectors: store, embedding_store, attachment_store, sync_engine, pipeline, retriever, hybrid_search, scheduler,
              embeddings, apple_*, imessage — a tárolást és a keresést az `adattar.py` adja Postgresen;
  channels:   imessage_daemon, slack_daemon, a whatsapp_baileys Node-hídja.

`calling_agent_toolkit/`: a Universal Calling Agent Toolkit (Vasik Mansuri, Apache-2.0) Python-csomagja VÁLTOZATLANUL:
telefonszolgáltató-illesztők (Twilio, Plivo, Telnyx, Vonage, RTP) kimenő hívással, hangfolyam-kezelés (G.711,
újramintavételezés, 20 ms-os keretek), átirat-egyeztetés, aláírás-ellenőrzés. Függősége nincs. A Bridge-hez a
`megbizas.py` (felhatalmazás, a párhuzamos hívások rendje) és az Opus-prompt 11 illeszti. Ami NINCS benne: a beszélő
modell (magyar élő beszéd) — azt mérni kell.

Ez a modul teszi importálhatóvá: `import atvett` után `import openjarvis.channels.signal_channel` működik.
"""
import os
import sys

_ITT = os.path.dirname(os.path.abspath(__file__))
if _ITT not in sys.path:
    sys.path.insert(0, _ITT)
