# Forrás: hermes-agent hermes_cli/kanban_db_graph.py @ 90f5ed2 (MIT) — csak a DB-független rész: a gyerek-gráf ellenőrzése (Kahn) szó szerint, a kezdőállapot döntése szótárra írva; a tranzakciós fan-out a munkasor.py-ban (Postgres).
"""Task graph initialization and atomic decomposition persistence.

A Bridge-ben: a `_validate_children_graph` változatlan; az `initial_task_state` a szülők állapotát szótárban kapja
(a lekérdezés a `munkasor.py` tranzakciójában fut). A `decompose_triage_task` megfelelője `munkasor.bont`.
"""
from __future__ import annotations

from typing import Optional


def initial_task_state(
    parent_rows: dict, parents: tuple, initial_status: str, triage: bool, tenant: Optional[str],
) -> tuple[str, Optional[str]]:
    """Resolve state and tenant under the creator's write transaction.

    Parent order breaks ties in this soft namespace; explicit tenant wins.
    Validate parents even for parked tasks so links never dangle.

    (Bridge: ``parent_rows`` = ``{parent_id: {"status", "tenant"}}``, a hívó tranzakciójából.)
    """
    rows = parent_rows or {}
    if parents:
        missing = [pid for pid in parents if pid not in rows]
        if missing:
            raise ValueError(f"unknown parent task(s): {', '.join(str(m) for m in missing)}")
        if tenant is None:
            tenant = next((rows[pid]["tenant"] for pid in parents if rows[pid].get("tenant")), None)
    if initial_status == "blocked":
        return "blocked", tenant
    if triage:
        return "triage", tenant
    if any(row["status"] != "done" for row in rows.values()):
        return "todo", tenant
    return "ready", tenant


def _validate_children_graph(children: list) -> None:
    """DB-free shape check + Kahn's cycle check on the sibling graph (a cycle
    would deadlock every involved child in ``todo`` forever)."""
    for idx, child in enumerate(children):
        if not isinstance(child, dict):
            raise ValueError(f"child[{idx}] is not a dict")
        title = child.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"child[{idx}].title is required")
        parents_idx = child.get("parents") or []
        if not isinstance(parents_idx, list):
            raise ValueError(f"child[{idx}].parents must be a list")
        for p in parents_idx:
            if not isinstance(p, int) or p < 0 or p >= len(children):
                raise ValueError(f"child[{idx}].parents[{p}] is not a valid index into children")
            if p == idx:
                raise ValueError(f"child[{idx}] cannot list itself as a parent")

    in_deg = [0] * len(children)
    adj: list[list[int]] = [[] for _ in children]
    for i, c in enumerate(children):
        for p in (c.get("parents") or []):
            adj[p].append(i)
            in_deg[i] += 1
    queue = [i for i in range(len(children)) if in_deg[i] == 0]
    seen = 0
    while queue:
        seen += 1
        for nb in adj[queue.pop()]:
            in_deg[nb] -= 1
            if in_deg[nb] == 0:
                queue.append(nb)
    if seen != len(children):
        raise ValueError("cyclic dependency detected in decomposed children list")
