# Forrás: hermes-agent (több fájl, lásd MASOLAS) @ 90f5ed2 (MIT) — a Bridge saját másolója: a csatorna-illesztők és a közös részeik újramásolása
"""HERMES-CSATORNÁK MÁSOLÓJA (2026-12-02) — az upstream frissítése egy futtatás legyen, ne kézimunka.

MIÉRT
-----
A Kommandant (12-02): „a WhatsApptól a mindenig van Hermesben konnektor, gyorsan vegyük át azokat is.” Az átvett
illesztőket NEM írjuk át: a fájl = az upstream fájl + egy fejlécsor + az import-sorok átírása a mi kompat-rétegünkre
(`atvett/hermes_agent/gateway/…`). Minden eltérés a kompat-rétegben vagy a Bridge vékony alosztályában (`csatorna_hermes.py`)
él, így egy újramásolás nem írja felül a saját javításunkat.

HOGYAN
------
* `MASOLAS`: egész fájlok (forrás → cél), import-átírással.
* `KIVONATOK`: egy nagy upstream modulból csak a kellő legfelső szintű nevek, SZÓ SZERINT, a függőségi zárlatukkal együtt
  (a `helpers.py` 1416 sorából ~20 függvény; a `base.py` 4643 sorából a küldés-eredmény és a hibaosztályozó; a
  `delivery_ledger.py`-ból a tiszta logika — a tár nálunk Postgres: `csatorna_naplo.py`).
* Futtatás (a worktree gyökeréből): `python atvett/hermes_agent/csatorna_masolo.py [hermes-forrás]`
  (alap: `~/Claus/refs/hermes-agent`). A rögzített commit: `UPSTREAM`. Más commitról másolva a fejléc is változzon.

MIT AD
------
Determinisztikus, ismételhető másolat; a teszt (`tests/test_csatorna_hermes.py`) őrzi, hogy a másolat és a kompat-réteg
együtt importálható és nincs benne `sqlite3`.
"""
from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

COMMIT = "90f5ed2"
ITT = Path(__file__).resolve().parent

#: (upstream útvonal, cél a `hermes_agent/` alatt, egy mondat a változásról)
MASOLAS: list[tuple[str, str, str]] = [
    ("gateway/platforms/event.py", "gateway/platforms/event.py", "csak az import-sorok (a mi kompat-rétegünkre)"),
    ("gateway/platforms/media_cache.py", "gateway/platforms/media_cache.py", "változatlan"),
    ("gateway/platforms/send_targets.py", "gateway/platforms/send_targets.py", "változatlan"),
    ("gateway/platforms/base_chunking.py", "gateway/platforms/base_chunking.py", "csak az import-sorok"),
    ("gateway/platforms/access_policy_mixin.py", "gateway/platforms/access_policy_mixin.py", "csak az import-sorok"),
    ("gateway/platforms/whatsapp_common.py", "gateway/platforms/whatsapp_common.py", "csak az import-sorok"),
    ("gateway/bot_loop_guard.py", "gateway/bot_loop_guard.py",
     "csak az import-sorok (az óra a kompat-rétegé; a beállítást a Bridge adja: csatornak.py)"),
    ("agent/markdown_tables.py", "gateway/agent_markdown_tables.py", "a wcwidth helyett a kompat-réteg szélességmérője"),
    ("speech/audio_container.py", "gateway/speech_audio_container.py", "változatlan"),
    ("plugins/platforms/ntfy/adapter.py", "plugins/platforms/ntfy/adapter.py", "csak az import-sorok"),
    ("plugins/platforms/signal/adapter.py", "plugins/platforms/signal/adapter.py", "csak az import-sorok"),
    ("plugins/platforms/signal/signal_format.py", "plugins/platforms/signal/signal_format.py", "csak az import-sorok"),
    ("plugins/platforms/signal/signal_rate_limit.py", "plugins/platforms/signal/signal_rate_limit.py",
     "csak az import-sorok"),
    ("plugins/platforms/sms/adapter.py", "plugins/platforms/sms/adapter.py", "csak az import-sorok"),
    ("plugins/platforms/whatsapp_cloud/adapter.py", "plugins/platforms/whatsapp_cloud/adapter.py",
     "csak az import-sorok"),
    ("plugins/platforms/email/adapter.py", "plugins/platforms/email/adapter.py", "csak az import-sorok"),
    ("gateway/platforms/_http_client_limits.py", "gateway/platforms/_http_client_limits.py", "változatlan"),
]

#: (upstream modul, cél, a kért nevek, a cél fejléc-importjai, egy mondat)
KIVONATOK: list[tuple[str, str, list[str], str, str]] = [
    ("gateway/platforms/helpers.py", "gateway/platforms/helpers.py",
     ["MessageDeduplicator", "cancel_task", "caption_is_command", "bounded_put", "strip_markdown", "send_chunks",
      "hash_for_log", "redact_phone", "fence_state_after", "table_row_start", "table_rollback_point",
      "table_header_to_repeat", "is_table_row"],
     "import asyncio\nimport contextlib\nimport hashlib\nimport hmac\nimport re\nimport time\n"
     "from typing import Any, MutableMapping, Optional\n\n"
     "from atvett.hermes_agent.gateway._kompat import _log_hash_salt, consume_detached_task_result\n"
     "from atvett.hermes_agent.gateway.platforms.event import MessageEvent\n",
     "kivonat: a csatornák által használt ~20 függvény szó szerint (a só a kompat-rétegé)"),
    ("gateway/platforms/base.py", "gateway/platforms/_base_kivonat.py",
     ["SendResult", "ExecApprovalPrompt", "utf16_len", "_custom_unit_to_cp", "fit_prefix", "SEND_ERROR_KINDS",
      "classify_send_error", "is_chat_level_not_found", "transcode_to_ogg_opus", "_RETRYABLE_ERROR_PATTERNS"],
     "import contextlib\nimport logging\nimport os\nimport subprocess\nimport tempfile\n"
     "from dataclasses import dataclass, field\nfrom typing import Any, Callable, Optional\n\n"
     "logger = logging.getLogger(\"gateway.platforms.base\")\n",
     "kivonat: a küldés-eredmény, a jóváhagyó-prompt adatosztálya, a hibaosztályozó és az Ogg/Opus-átkódoló szó szerint"),
    ("gateway/delivery_ledger.py", "gateway/delivery_ledger.py",
     ["MAX_ATTEMPTS", "STALE_AFTER_SECONDS", "RECOVERED_MARKER", "RECONNECTED_MARKER", "FLOOD_MARKER",
      "is_reconnect_only", "is_flood_error", "flood_wait_seconds", "flood_retry_delay", "flood_not_before",
      "retry_not_before", "compute_obligation_id"],
     "import hashlib\nimport re\nfrom typing import Any, Optional\n\n"
     "from atvett.hermes_agent.gateway.dead_targets import classify_dead_error\n",
     "kivonat: a tiszta logika szó szerint (állapotok, újrapróba-ütem, áradás-várakozás, azonosító); a tár nálunk "
     "Postgres (csatorna_naplo.py)"),
    ("gateway/platforms/_shared.py", "gateway/platforms/_shared.py",
     ["secrets_match", "timestamp_fresh", "get_scoped_secret", "platform_gate_env", "decode_json_list_literal",
      "extra_or_secret", "send_error", "seed_extra_from_env", "env_is_connected", "config_connected_extra",
      "coerce_port", "WEBHOOK_REPLAY_WINDOW_SECONDS"],
     "import contextlib\nimport hmac\nimport json\nimport logging\nimport os\nimport time\n"
     "from typing import Any, Callable, Iterable, Optional\n\n"
     "from atvett.hermes_agent.gateway._kompat import UnscopedSecretError as _UnscopedSecretError\n"
     "from atvett.hermes_agent.gateway._kompat import get_secret as _scoped_get_secret\n"
     "from atvett.hermes_agent.gateway._kompat import _current_scope, _unscoped_profile_secrets\n\n"
     "logger = logging.getLogger(__name__)\n",
     "kivonat: a csatornák közös beállítás- és titok-olvasói szó szerint (a titok-hatókör a kompat-rétegé: os.environ + "
     "a Bridge átfedése)"),
    ("utils/env.py", "gateway/_kivonat_utils.py", ["TRUTHY_STRINGS", "is_truthy_value"],
     "from typing import Any\n", "kivonat: az igaz-érték halmaz és az átalakító szó szerint"),
    ("agent/async_utils.py", "gateway/_kivonat_async.py", ["safe_schedule_threadsafe", "consume_detached_task_result"],
     "import asyncio\nimport logging\nfrom concurrent.futures import Future\nfrom typing import Any, Coroutine, Optional\n",
     "kivonat: a szálbiztos ütemező és a leválasztott feladat eredményének elnyelője szó szerint"),
    ("agent/retry_utils.py", "gateway/_kivonat_retry.py", ["parse_retry_after_seconds"],
     "import time\nfrom datetime import datetime, timezone, UTC\nfrom email.utils import parsedate_to_datetime\n"
     "from typing import Any, Optional\n", "kivonat: a Retry-After értelmező szó szerint"),
    ("gateway/dead_targets.py", "gateway/dead_targets.py", ["classify_dead_error"],
     "from typing import Optional\n",
     "kivonat: csak a halott-cél osztályozó (a JSON-fájlos nyilvántartás kimarad)"),
]

#: Import-átírás: az upstream csomagnevek → a mi kompat-rétegünk. Csak sor eleji `from … import`-ra illeszt.
_K = "atvett.hermes_agent.gateway._kompat"
IMPORT_CSERE: list[tuple[str, str]] = [
    (r"^(\s*)from gateway(\.| import)", r"\1from atvett.hermes_agent.gateway\2"),
    (r"^(\s*)from plugins\.platforms\.", r"\1from atvett.hermes_agent.plugins.platforms."),
    (r"^(\s*)from agent\.markdown_tables import", r"\1from atvett.hermes_agent.gateway.agent_markdown_tables import"),
    (r"^(\s*)from speech\.audio_container import",
     r"\1from atvett.hermes_agent.gateway.speech_audio_container import"),
    (r"^(\s*)from (?:agent\.i18n|agent\.async_utils|agent\.retry_utils|agent\.secret_scope|utils\.url_safety|utils"
     r"|hermes_constants|hermes_time|wcwidth) import", r"\1from " + _K + " import"),
]


def atir(szoveg: str) -> str:
    ki = []
    for sor in szoveg.splitlines(keepends=True):
        for minta, csere in IMPORT_CSERE:
            uj = re.sub(minta, csere, sor)
            if uj != sor:
                sor = uj
                break
        ki.append(sor)
    return "".join(ki)


def fejlec(forras: str, valtozas: str) -> str:
    return f"# Forrás: hermes-agent {forras} @ {COMMIT} (MIT) — {valtozas}\n"


def _nevek(csomopont) -> set[str]:
    return {n.id for n in ast.walk(csomopont) if isinstance(n, ast.Name)} | \
           {n.attr for n in ast.walk(csomopont) if isinstance(n, ast.Attribute)}


def _fejlec_nevei(importok: str) -> set[str]:
    """A cél fejlécében (kézzel adott importok, értékadások) már meglévő nevek: ezeket a kivonat nem húzza be."""
    ki: set[str] = set()
    for n in ast.parse(importok).body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            ki |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.Assign):
            ki |= {c.id for c in n.targets if isinstance(c, ast.Name)}
    return ki


def kivonat(forras_szoveg: str, kert: list[str], kulso: set[str] = frozenset()) -> str:
    """A kért legfelső szintű nevek forrása SZÓ SZERINT, a modulszintű függőségeikkel, az eredeti sorrendben. A `kulso`
    neveket (a cél fejléce adja) nem húzza be."""
    fa = ast.parse(forras_szoveg)
    sorok = forras_szoveg.splitlines()
    definialt: dict[str, ast.stmt] = {}
    for n in fa.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definialt[n.name] = n
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            celok = n.targets if isinstance(n, ast.Assign) else [n.target]
            for c in celok:
                if isinstance(c, ast.Name):
                    definialt[c.id] = n
    kell, sor_ = set(), list(kert)
    while sor_:
        nev = sor_.pop()
        if nev in kell or nev not in definialt or nev in kulso:
            continue
        kell.add(nev)
        sor_.extend(x for x in _nevek(definialt[nev]) if x in definialt and x not in kell)
    csomopontok = sorted({id(definialt[n]): definialt[n] for n in kell}.values(), key=lambda n: n.lineno)
    reszek = []
    for n in csomopontok:
        eleje = min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])])
        reszek.append("\n".join(sorok[eleje - 1:n.end_lineno]))
    return "\n\n\n".join(reszek) + "\n"


def masol(forras_gyoker: Path) -> list[str]:
    irt = []
    for forras, cel, valtozas in MASOLAS:
        szoveg = (forras_gyoker / forras).read_text(encoding="utf-8")
        celut = ITT / cel
        celut.parent.mkdir(parents=True, exist_ok=True)
        celut.write_text(fejlec(forras, valtozas) + atir(szoveg), encoding="utf-8")
        irt.append(cel)
    for forras, cel, nevek, importok, valtozas in KIVONATOK:
        szoveg = (forras_gyoker / forras).read_text(encoding="utf-8")
        celut = ITT / cel
        celut.parent.mkdir(parents=True, exist_ok=True)
        torzs = atir(kivonat(szoveg, nevek, _fejlec_nevei(importok)))
        celut.write_text(fejlec(forras, valtozas) + '"""KIVONAT (a csatorna_masolo.py generálja — kézzel ne szerkeszd).'
                         '"""\nfrom __future__ import annotations\n\n' + importok + "\n\n" + torzs, encoding="utf-8")
        irt.append(cel)
    return irt


if __name__ == "__main__":
    gyoker = Path(sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/Claus/refs/hermes-agent"))
    for f in masol(gyoker):
        print("írva:", f)
