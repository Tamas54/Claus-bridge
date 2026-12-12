"""ANONIM KAPU (2026-12-12) — a jogosultság-kapu (`server._enforce`) caller nélküli ágának kapcsolója.

MIÉRT
-----
A `_enforce` 2026-08-30 óta ÁTENGEDTE az üres `caller`-t (fail-open): a `permissions.py` elve „Alles was nicht
erlaubt ist, ist verboten”, ez az ág megfordította — élesben mérve a `debug_web_search` `caller="cli-claus-audit"`-tal
tiltva, caller nélkül teljes diagnosztikát adott. A Kommandant akkor úgy döntött: vakon nem zárunk, minden anonim
hívást számolunk és naplózunk, és a napló nevezze meg a valódi hívókat.

A napló megnevezte (Railway, a teljes megőrzési ablak, 2026-11-22 → 12-12): 7630 anonim hívás, ebből
  * 7604 a Bridge SAJÁT capture-hurka (`_capture_loop` → `capture_gmail_poll` 5754, `capture_calendar_poll` 1850),
    caller nélkül — javítva: a hurok `caller="feldwebel"`-lel hív, mint a Feldwebel kézi lekérdezése;
  * 26 egy-egy Claude-munkamenet a claude.ai-csatlakozón (cli-Claus, alügynökei, a gépi Faber `claude -p` futásai,
    egy esetben valószínűleg web-Claus), amelyik kihagyta a `caller`-t (`read_messages`, `search_messages`,
    `read_ai_task_results`, `ai_query`, `get_status`, `self_diagnose`). Ezek modellek: zárt módban a hibaüzenetből
    pótolják, és újrahívnak.
Gépi, nem-modell hívó a capture-hurkon kívül nem volt. A healthcheck a `/` út, a házmester a `/api/onellenorzes` —
egyik sem tool.

HOGYAN
------
`ANON_KAPU` env (Railway-változó, csak a Kommandant írja):
  * "log" — ALAPÁLLÁS (üres, hiányzó vagy ismeretlen érték is): a mai viselkedés — átenged, számol, naplóz
    („ANONIM HÍVÁS … ÁTENGEDI”). Az alapállás azért ez, hogy a telepítés önmagában senkit ne zárjon ki: előbb
    látszódjon élesben, hogy a belső hívók nullára mentek.
  * "zar" (vagy "zár", "1") — az üres caller ELUTASÍTVA (`reason_code: anonymous_caller`), kivéve a `NYILVANOS`
    toolokat. A számlálás és a napló marad („ANONIM HÍVÁS ELUTASÍTVA”).
A tényleges módot a `get_status` `anon_kapu` mezője mutatja. Visszaút: `ANON_KAPU=log` (vagy a változó törlése).
A recept-plugin anonim futtatása (`execute_recipe`, caller "" / "unknown") ugyanezen a kapcsolón megy át
(`plugins/recipes._gate` → `_enforce("")`) — eddig a számlálót is megkerülte.

⚠️ A `caller` a sima /mcp úton önbevallás: a zárás a NÉVTELEN hívót állítja meg, nem a hamis nevet. Az ellen a tokenes
út (`youngereka_access.force_caller`) véd.

MIT AD
------
`mod()` → "log" | "zar"; `zarva(tool)` → tiltani kell-e az anonim hívást; `elutasitas(tool)` → a tiltás JSON-je
(ugyanaz az alak, mint a `_enforce` profil-tiltása, plusz gépi `reason_code`).
"""
from __future__ import annotations

import json
import os

#: Az `ANON_KAPU` értékei, amelyek ZÁRNAK. Minden más "log".
ZAR_ERTEKEK = frozenset({"zar", "zár", "1"})

#: Zárt módban is caller nélkül hívható toolok. SZÁNDÉKOSAN ÜRES: a 20 napos napló szerint egyetlen kapus toolnak
#: sincs olyan jogos hívója, amelyik ne tudná megmondani, ki ő (lásd fent). Új elemet csak méréssel együtt szabad
#: felvenni — a `tests/test_anon_kapu.py` minden bővítésre bukik, hogy a döntés tudatos legyen.
NYILVANOS: frozenset[str] = frozenset()


def mod() -> str:
    """Az anonim kapu módja az `ANON_KAPU` env-ből: "zar" vagy "log" (alap). Hívásonként olvas — a teszt is így állít."""
    return "zar" if os.environ.get("ANON_KAPU", "").strip().lower() in ZAR_ERTEKEK else "log"


def zarva(tool_name: str) -> bool:
    """Az üres callerű hívást erre a toolra el kell-e utasítani."""
    return mod() == "zar" and tool_name not in NYILVANOS


def elutasitas(tool_name: str) -> str:
    """A tiltás JSON-je. Az üzenet a modell-hívónak szól: megmondja, mit pótoljon, hogy az újrahívás átmenjen."""
    return json.dumps({
        "error": f"ZUGANG VERWEIGERT: {tool_name} — a hívás caller nélkül jött. Add meg a saját azonosítódat a "
                 "`caller` mezőben (ennél a toolnál az azonosító-paraméterben: caller / instance / sender / "
                 "assigned_by), pl. cli-claus, web-claus, kommandant, feldwebel, siabot vagy egy regisztrált "
                 "profil — és hívd újra.",
        "status": "denied",
        "reason_code": "anonymous_caller",
    }, ensure_ascii=False)
