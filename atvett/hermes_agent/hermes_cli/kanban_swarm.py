# Forrás: hermes-agent hermes_cli/kanban_swarm.py @ 90f5ed2 (MIT) — a topológia leírói, a raj-protokoll és a tábla-jegyzet (blackboard) szó szerint; a gráf atomos létrehozása a munkasor.py-ban (Postgres-tranzakció).
"""Kanban Swarm v1: thin swarm topology helpers on top of Kanban.

Deliberately no second scheduler — a small task graph written into the
existing Kanban kernel:

    planning root (completed immediately)
        ├─ parallel specialist workers (ready)
        └─ verifier (todo until all workers done)
             └─ synthesizer (todo until verifier done)

The shared blackboard is structured JSON comments on the root task, so all
state lives in existing task_comments/task_events rows and the dashboard,
notifier, slash command and dispatcher keep working without a new service.

(Bridge: a gráfot `munkasor.raj` írja EGY tranzakcióban; itt a DB-független rész él.)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional

BLACKBOARD_PREFIX = "[swarm:blackboard] "

VERIFIER_BODY = (
    "Review every worker handoff and blackboard update. Gate the swarm: "
    "complete only with metadata {\"gate\": \"pass\"} when evidence is "
    "sufficient; otherwise block with exact missing work."
)
SYNTHESIZER_BODY = (
    "Synthesize the verified worker outputs into the final deliverable. "
    "Do not start until the verifier has passed the gate."
)
ROOT_BODY = (
    "Kanban Swarm v1 planning/root card. This card is completed "
    "immediately so parallel workers can start while it remains the "
    "shared blackboard and audit anchor.\n\nGoal:\n{goal}"
)
ACTIVATION_SUMMARY = "Swarm topology planned; root remains the shared blackboard."


@dataclass(frozen=True)
class SwarmWorkerSpec:
    """A single parallel worker card in a swarm."""

    profile: str
    title: str
    body: str
    skills: list[str] = field(default_factory=list)
    priority: int = 0
    max_runtime_seconds: Optional[int] = None


@dataclass(frozen=True)
class SwarmCreated:
    """IDs produced by :func:`create_swarm`."""

    root_id: int
    worker_ids: list
    verifier_id: int
    synthesizer_id: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _require_text(value: str, field_name: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(f"{field_name} is required")
    return text


def _swarm_context(root_id, goal: str) -> str:
    return (
        f"\n\n## Swarm protocol\n- Swarm root / shared blackboard: `#M{root_id}`.\n- Read "
        f"sibling/parent handoffs from Kanban context before working.\n- Put machine-readable "
        f"facts in completion metadata.\n- Put cross-worker notes on the root task using "
        f"structured comments.\n- Goal: {goal.strip()}\n"
    )


def blackboard_body(key: str, value: Any) -> str:
    """One structured update for the swarm root blackboard (``post_blackboard_update`` törzse)."""
    key = _require_text(key, "key")
    payload = json.dumps({"key": key, "value": value}, ensure_ascii=False, sort_keys=True)
    return BLACKBOARD_PREFIX + payload


def merge_blackboard(comments: Iterable[dict]) -> dict[str, Any]:
    """Merge structured blackboard comments on a root card. Later comments
    replace earlier values for the same key; ``_authors`` records the author
    of the winning value for traceability. (Bridge: a megjegyzés szótár: ``szerzo``, ``szoveg``.)"""
    merged: dict[str, Any] = {}
    authors: dict[str, str] = {}
    for comment in comments:
        body = comment.get("szoveg") or ""
        if not body.startswith(BLACKBOARD_PREFIX):
            continue
        try:
            payload = json.loads(body[len(BLACKBOARD_PREFIX):])
        except json.JSONDecodeError:
            continue
        key = payload.get("key")
        if not isinstance(key, str) or not key:
            continue
        merged[key] = payload.get("value")
        authors[key] = comment.get("szerzo")
    if authors:
        merged["_authors"] = authors
    return merged


def parse_worker_arg(raw: str) -> SwarmWorkerSpec:
    """Parse CLI ``--worker profile:title[:skill,skill]`` values."""
    parts = [p.strip() for p in raw.split(":", 2)]
    if len(parts) < 2:
        raise ValueError("worker must be profile:title or profile:title:skill,skill")
    skills = [s.strip() for s in parts[2].split(",") if s.strip()] if len(parts) == 3 and parts[2] else []
    return SwarmWorkerSpec(profile=parts[0], title=parts[1], body=parts[1], skills=skills)
