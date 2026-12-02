# Forrás: hermes-agent hermes_cli/kanban_db_context.py @ 90f5ed2 (MIT) — a plafonok, a relatív kor és a szakaszok szó szerint; a sorok helyett szótárakat kap (a munkasor.munkas_kontextus olvassa ki őket a Postgresből).
"""Worker-context rendering for ``build_worker_context``: the capped markdown sections a spawned
worker reads about its task (header, prior attempts, parent handoffs, role history, comments).

(Bridge: a kártya, a futás, a megjegyzés szótár — `munkasor.py` mezőnevei: cim, leiras, szerep, status, berlo,
eredmeny; futás: szerep, kimenet, osszegzes, hiba, metaadat, kezdet, veg; megjegyzés: szerzo, szoveg, ido.
A csatolmány- és munkakönyvtár-szakasz kimarad: a Bridge-munkásnak nincs fájlrendszeres munkahelye.)
"""

from __future__ import annotations

import json
import time
from typing import Any, Optional

# build_worker_context() caps, sized for a ~100k-char prompt with headroom.
_CTX_MAX_PRIOR_ATTEMPTS = 10      # most recent N prior runs shown in full
_CTX_MAX_COMMENTS       = 30      # most recent N comments shown in full
_CTX_MAX_FIELD_BYTES    = 4 * 1024   # per summary/error/metadata/result
_CTX_MAX_BODY_BYTES     = 8 * 1024   # per task.body (opening post)
_CTX_MAX_COMMENT_BYTES  = 2 * 1024   # per comment


def _relative_age(ts: Optional[float], now: Optional[float] = None) -> str:
    """``just now`` / ``18h ago`` / ``3d ago``; "" for a missing/invalid ts. An LLM
    reads a bare absolute timestamp as current fact — the relative age is what
    prompts a worker to re-verify stale sibling work."""
    try:
        ts = int(ts)
    except (TypeError, ValueError):
        return ""
    if now is None:
        now = int(time.time())
    delta = int(now) - ts
    if delta < 60:  # includes negative = clock skew across machines; never claim "in the future"
        return "just now"
    if delta < 3600:
        return f"{delta // 60}m ago"
    if delta < 86400:
        return f"{delta // 3600}h ago"
    return f"{delta // 86400}d ago"


def _ctx_cap(s: Optional[str], limit: int = _CTX_MAX_FIELD_BYTES) -> str:
    """Truncate to ``limit`` chars with a visible ellipsis."""
    if not s:
        return ""
    s = str(s).strip()
    if len(s) <= limit:
        return s
    return s[:limit] + f"… [truncated, {len(s) - limit} chars omitted]"


def _ctx_stamp(ts: float, now: float) -> str:
    """``YYYY-MM-DD HH:MM`` plus a relative age when one is available."""
    disp = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    age = _relative_age(ts, now)
    return f"{disp}, {age}" if age else disp


def _ctx_metadata_line(metadata: Any) -> Optional[str]:
    if not metadata:
        return None
    try:
        return f"_metadata_: `{_ctx_cap(json.dumps(metadata, ensure_ascii=False, sort_keys=True))}`"
    except Exception:
        return None


def _ctx_tail(items: list, cap: int, noun: str) -> tuple[list, Optional[str]]:
    """Keep the newest ``cap`` items; describe the omitted head, if any."""
    omitted = max(0, len(items) - cap)
    if not omitted:
        return items, None
    return items[-cap:], (
        f"_({omitted} earlier {noun}{'s' if omitted != 1 else ''} "
        f"omitted; showing most recent {cap})_"
    )


def _ctx_header(lines: list[str], task: dict) -> None:
    lines.append(f"# Kanban task #M{task['id']}: {task.get('cim')}")
    lines.append("")
    lines.append(f"Assignee: {task.get('szerep') or '(unassigned)'}")
    lines.append(f"Status:   {task.get('status')}")
    if task.get("berlo"):
        lines.append(f"Tenant:   {task['berlo']}")
    if task.get("ellenor"):
        lines.append(f"Reviewer: {task['ellenor']}")
    lines.append("")
    if task.get("leiras") and str(task["leiras"]).strip():
        lines.append("## Body")
        lines.append(_ctx_cap(task["leiras"], _CTX_MAX_BODY_BYTES))
        lines.append("")


def _ctx_prior_attempts(lines: list[str], runs: list[dict], now: float) -> None:
    """Closed runs on this task (the active run is this worker), newest
    ``_CTX_MAX_PRIOR_ATTEMPTS`` in full, older ones as a one-line marker."""
    all_prior = [r for r in runs if r.get("veg") is not None]
    shown, omitted_note = _ctx_tail(all_prior, _CTX_MAX_PRIOR_ATTEMPTS, "attempt")
    if not shown:
        return
    first_shown_idx = len(all_prior) - len(shown) + 1
    lines.append("## Prior attempts on this task")
    if omitted_note:
        lines.append(omitted_note)
    for offset, run in enumerate(shown):
        profile = run.get("szerep") or "(unknown)"
        outcome = run.get("kimenet") or run.get("status")
        lines.append(
            f"### Attempt {first_shown_idx + offset} — {outcome} ({profile}, {_ctx_stamp(run['kezdet'], now)})"
        )
        if run.get("osszegzes") and str(run["osszegzes"]).strip():
            lines.append(_ctx_cap(run["osszegzes"]))
        if run.get("hiba") and str(run["hiba"]).strip():
            lines.append(f"_error_: {_ctx_cap(run['hiba'])}")
        meta_line = _ctx_metadata_line(run.get("metaadat"))
        if meta_line:
            lines.append(meta_line)
        lines.append("")


def _ctx_parent_results(lines: list[str], parents: list[tuple[dict, Optional[dict]]], now: float) -> None:
    """Done-parent handoffs: newest ``completed`` run's summary+metadata,
    falling back to ``task.result`` for pre-runs-table data. Stamped with a
    relative age so the worker re-verifies stale upstream results.
    (Bridge: ``parents`` = [(szülő kártya, a legutóbbi kész futása vagy None)], csak a ``done`` szülők.)"""
    wrote_header = False
    for pt, run in parents:
        if not wrote_header:
            lines.append("## Parent task results")
            lines.append(
                "_Handoffs from upstream tasks, captured when each parent "
                "completed (see age below). These are point-in-time "
                "snapshots, not live state — if a result drives your "
                "current work and it's not recent, re-verify against the "
                "source before acting on it as current._"
            )
            wrote_header = True
        done_ts = run.get("veg") if run is not None and run.get("veg") else (pt.get("befejezve") or None)
        age = _relative_age(done_ts, now)
        lines.append(f"### #M{pt['id']} — {pt.get('cim')}" + (f" (completed {age})" if age else ""))
        if run is not None and run.get("osszegzes") and str(run["osszegzes"]).strip():
            lines.append(_ctx_cap(run["osszegzes"]))
        elif pt.get("eredmeny"):
            lines.append(_ctx_cap(pt["eredmeny"]))
        else:
            lines.append("(no result recorded)")
        meta_line = _ctx_metadata_line(run.get("metaadat")) if run is not None else None
        if meta_line:
            lines.append(meta_line)
        lines.append("")


def _ctx_role_history(lines: list[str], task: dict, role_rows: list[dict], now: float) -> None:
    """The assignee's 5 most recent completed runs on OTHER tasks — implicit
    role continuity without wiring anything into SOUL.md / MEMORY.md.
    (Bridge: ``role_rows`` = [{kartya_id, cim, osszegzes, veg}], a hívó szűri.)"""
    if not task.get("szerep") or not role_rows:
        return
    lines.append(f"## Recent work by @{task['szerep']}")
    for row in role_rows[:5]:
        first = (str(row.get("osszegzes") or "").strip().splitlines() or ["(no summary)"])[0][:200]
        lines.append(
            f"- #M{row['kartya_id']} — {row.get('cim')} ({_ctx_stamp(row.get('veg') or 0, now)}): {first}"
        )
    lines.append("")


def _ctx_comments(lines: list[str], comments: list[dict], now: float) -> None:
    """Newest ``_CTX_MAX_COMMENTS`` comments. The explicit "comment from
    worker" framing stops an operator-controlled HERMES_PROFILE like
    "hermes-system" being read as a system directive above an
    attacker-influenceable body (defense-in-depth)."""
    shown, omitted_note = _ctx_tail(comments, _CTX_MAX_COMMENTS, "comment")
    if not shown:
        return
    lines.append("## Comment thread")
    if omitted_note:
        lines.append(omitted_note)
    for c in shown:
        safe_author = (c.get("szerzo") or "").replace("`", "")
        lines.append(f"comment from worker `{safe_author}` at {_ctx_stamp(c.get('ido') or 0, now)}:")
        lines.append(_ctx_cap(c.get("szoveg"), _CTX_MAX_COMMENT_BYTES))
        lines.append("")


def render_worker_context(task: dict, *, runs: list[dict], parents: list, role_rows: list[dict],
                          comments: list[dict], now: Optional[float] = None) -> str:
    """``build_worker_context`` törzse: a szakaszok az eredeti sorrendjében."""
    now = now if now is not None else time.time()
    lines: list[str] = []
    _ctx_header(lines, task)
    _ctx_prior_attempts(lines, runs, now)
    _ctx_parent_results(lines, parents, now)
    _ctx_role_history(lines, task, role_rows, now)
    _ctx_comments(lines, comments, now)
    return "\n".join(lines).rstrip() + "\n"
