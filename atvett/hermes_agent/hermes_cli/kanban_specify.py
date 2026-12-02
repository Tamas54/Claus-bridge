# Forrás: hermes-agent hermes_cli/kanban_specify.py @ 90f5ed2 (MIT) — a prompt és a laza JSON-olvasás szó szerint; a modellhívás és a DB-írás a munkasor_bekotes.py-ban (Claude, llm_kapu), a kártya szótár.
"""Kanban triage specifier — flesh out a one-liner into a real spec.

Az eredetiben ``hermes kanban specify [task_id | --all]`` a segéd-LLM-et kéri egy Triage-kártya pontosítására, aztán
``triage -> todo``. A Bridge-ben a hívás `munkasor_bekotes.pontosit_llm` (Claude a `feladat/` célon — személyes adat
csak Claude), az írás `munkasor.pontosit`. Ami itt marad: a prompt (szó szerint, a rendszer nevével) és a laza
értelmezés („a hibás válasz soha nem ragaszt be egy kártyát”: ha nincs JSON, az egész válasz lesz a leírás).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

_SYSTEM_PROMPT = """You are the Kanban triage specifier for the Claus-Bridge board.
A user dropped a rough idea into the Triage column. Your job is to turn it
into a concrete, actionable task spec that an autonomous worker can pick up
and execute without further clarification.

Output a single JSON object with exactly two keys:

  {
    "title": "<tightened task title, <= 80 chars, imperative voice>",
    "body":  "<multi-line spec, see structure below>"
  }

The body MUST include these sections, each prefixed with a bold markdown
heading, in this order:

  **Goal** — one sentence, user-facing outcome.
  **Approach** — 2-5 bullets on how a worker should tackle it.
  **Acceptance criteria** — checklist of concrete, verifiable conditions.
  **Out of scope** — short list of things NOT to touch (omit if nothing
      obvious; never invent scope creep).

Rules:
  - Keep the tightened title close in meaning to the original idea — do
    NOT invent a different project.
  - If the original idea is already detailed, preserve its substance and
    just reformat into the sections above.
  - Never add invented requirements the user didn't hint at.
  - No preamble, no closing remarks, no code fences around the JSON.
  - Output only the JSON object and nothing else.
  - Write the title and the body in the language of the original idea.
"""


_USER_TEMPLATE = """Task id: {task_id}
Current title: {title}
Current body:
{body}
"""


@dataclass
class SpecifyOutcome:
    """Result of specifying a single triage task."""

    task_id: int
    ok: bool
    reason: str = ""
    new_title: Optional[str] = None


def _truncate(text: str, limit: int) -> str:
    # Plain length clamp for LLM prompt fields; these never reach a terminal, so no escape stripping here.
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _extract_json_blob(raw: str, fence_re: re.Pattern = _FENCE_RE) -> Optional[dict]:
    """Lenient JSON object extraction: strip code fences, take the first ``{``
    to the last ``}``. None if nothing parses to a dict."""
    if not raw:
        return None
    stripped = fence_re.sub("", raw.strip())
    first = stripped.find("{")
    last = stripped.rfind("}")
    if first == -1 or last == -1 or last <= first:
        return None
    try:
        val = json.loads(stripped[first : last + 1])
    except (ValueError, json.JSONDecodeError):
        return None
    return val if isinstance(val, dict) else None


def _nonblank(v) -> Optional[str]:
    return v if isinstance(v, str) and v.strip() else None


def _title_body(parsed: dict) -> tuple[Optional[str], Optional[str]]:
    """``(title, body)`` from an LLM reply: title stripped, body verbatim,
    either None when missing/blank."""
    title = _nonblank(parsed.get("title"))
    return (title.strip() if title else None), _nonblank(parsed.get("body"))


def _task_prompt_fields(task: dict) -> dict[str, str]:
    """Bounded ``task_id``/``title``/``body`` for the user prompt templates (Bridge: a kártya szótár)."""
    return {
        "task_id": f"#M{task.get('id')}",
        "title": _truncate(task.get("cim") or "", 400),
        "body": _truncate(task.get("leiras") or "(no body)", 4000),
    }


def parse_specify_reply(raw: str) -> tuple[Optional[str], Optional[str], str]:
    """A ``specify_task`` értelmező fele, változatlan döntésekkel: ``(új cím, új leírás, hiba)``.
    Nincs JSON → az egész válasz a leírás; üres válasz → hiba."""
    raw = (raw or "").strip()
    parsed = _extract_json_blob(raw)
    if parsed is None:
        # Whole reply becomes the body; the user can edit afterward.
        if not raw:
            return None, None, "LLM returned an empty response"
        return None, raw, ""
    new_title, new_body = _title_body(parsed)
    if new_body is None and new_title is None:
        return None, None, "LLM response missing title and body"
    return new_title, new_body, ""
