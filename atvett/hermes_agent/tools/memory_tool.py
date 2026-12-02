# Forrás: hermes-agent tools/memory_tool.py @ 90f5ed2 (MIT) — a registry/config/CLI-prompt helyett a Bridge kapcsolói (`write_approval`), olvasó `view` alak, a háttér-törlés kapuja a jóváhagyási módba olvasztva.
"""Memory Tool - persistent curated memory (MEMORY = agent notes, USER = user profile).
Both enter the prompt as a FROZEN snapshot at conversation start; mid-session writes
hit the store but never change the prompt (`memoria_mag` freezes it per conversation).
Single `memory` tool: add/patch/remove or a batch `operations` list.

Bridge changes (everything else is upstream logic):
  * no Hermes registry/config: the caller hands in the `MemoryStore` (``store=``), the approval mode comes from the
    environment (`approval.write_approval.mod`);
  * Hermes' two gates — ``memory.write_approval`` and the unattended background-review delete gate (#105921) — are one
    mode here: ``ki`` (free, the Kommandant's decision of 12-02 for the learning loop), ``torles`` (an unattended writer
    such as the learning loop may only ``add``; patch/remove are staged), ``be`` (every non-Kommandant write is staged);
  * a read-only ``action='view'`` shape (the live entries, not the frozen snapshot) — the Kommandant asks
    „mutasd a memóriádat”, and the kabin shows the same;
  * no metrics loop.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from atvett.hermes_agent.tools.memory_tool_store import (
    ENTRY_DELIMITER, FAILURE_CLASS, MEMORY_BLOCK_HEADERS, PATCH_DROP_HINT, MemoryStore, _scan_memory_content)

logger = logging.getLogger("memoria.tool")

__all__ = ["ENTRY_DELIMITER", "FAILURE_CLASS", "MEMORY_BLOCK_HEADERS", "MEMORY_SCHEMA", "MemoryStore",
           "apply_memory_pending", "destructive_ops", "memory_tool", "_scan_memory_content"]


def tool_error(message: str, success: bool = False) -> str:
    """Hermes' `tools.registry.tool_error` shape: a JSON error string."""
    return json.dumps({"success": success, "error": message}, ensure_ascii=False)


def _pin_matched_entries(store: MemoryStore, payload: dict[str, Any]) -> Optional[str]:
    """Record on each staged replace/remove the FULL entry its old_text selects now. Approval
    then applies to exactly the entry the approver reviewed and refuses if it changed:
    re-running the old_text search at approve time could hit a newer entry that still
    contains it. Returns the JSON error when the search fails now, as the direct write would."""
    target = payload.get("target", "memory")
    if payload.get("action") == "batch":
        result = store.resolve_batch_entries(target, payload["operations"])
        if result.get("success"):
            payload["operations"] = [op if entry is None else {**op, "matched_entry": entry}
                                     for op, entry in zip(payload["operations"], result["matched_entries"])]
    elif payload.get("action") in _BG_DELETE_ACTIONS:
        result = store.resolve_entry(target, payload.get("old_text") or "", payload["action"])
        if result.get("success"):
            payload["matched_entry"] = result["matched_entry"]
    else:
        return None
    return None if result.get("success") else json.dumps(result, ensure_ascii=False)


def _gate_or_stage(store: MemoryStore, summary: str, detail: str, payload: dict[str, Any]) -> Optional[str]:
    """JSON tool-result string when the write must NOT proceed (staged for approval), None to proceed.
    Fails open if the gate module can't load (the default mode is free writing anyway)."""
    try:
        from atvett.hermes_agent.approval import write_approval as wa
    except Exception:  # noqa: BLE001
        return None
    decision = wa.evaluate_gate(wa.MEMORY, origin=store.forras, destructive=bool(destructive_ops(payload)),
                                inline_summary=summary, inline_detail=detail)
    if decision.allow:
        return None
    if decision.blocked:
        FAILURE_CLASS.set("gate_refused")
        return tool_error(decision.message, success=False)
    if (unmatched := _pin_matched_entries(store, payload)) is not None:
        return unmatched
    FAILURE_CLASS.set("staged")
    hatokor, gazda = store.hely(payload.get("target") or "memory")
    record = wa.stage_write(wa.MEMORY, {**payload, "_hely": [hatokor, gazda]}, summary=f"{summary}: {detail[:120]}",
                            origin=store.forras or "foreground", ki=store.ki)
    if decision.background:
        # #105921 wording: an unattended writer (the learning loop) may append, never delete unattended
        return json.dumps({
            "success": True, "staged": True, "proposal_staged": True, "pending_id": record["id"],
            "message": ("Background review may not delete memory entries unattended. The proposed "
                        f"{payload.get('action')} was staged for the Kommandant's approval in the kabin "
                        "(Memória → függő írások: approve to apply, discard to drop)."),
        }, ensure_ascii=False)
    return json.dumps({"success": True, "staged": True, "pending_id": record["id"], "message": decision.message},
                      ensure_ascii=False)


# action -> (store call, gate (summary, detail) text) for the live tool path and staged replay
# ('replace' only replays writes staged before it was removed from the tool).
_STORE_ACTIONS = {
    "add": (lambda store, target, content, old_text, entry=None: store.add(target, content),
            lambda label, content, old_text: (f"add to {label}", content or "")),
    "replace": (lambda store, target, content, old_text, entry=None: store.replace(target, old_text, content, entry),
                lambda label, content, old_text: (f"replace in {label}",
                                                  f"entry matching: {old_text}\nwhole entry becomes: {content}")),
    "remove": (lambda store, target, content, old_text, entry=None: store.remove(target, old_text, entry),
               lambda label, content, old_text: (f"remove from {label}", old_text or "")),
    "patch": (lambda store, target, content, old_text, entry=None: store.patch(target, old_text, content, entry),
              lambda label, content, old_text: (f"patch in {label}",
                                                f"entry matching: {old_text}\nspan '{old_text}' becomes: {content} "
                                                "(rest of the entry is kept)"))}


def _batch_op_line(op: dict[str, Any]) -> str:
    op = op or {}
    act, content, old = op.get("action", "?"), op.get("content") or op.get("new_text") or "", op.get("old_text", "")
    if act == "remove":
        return f"- remove: {old}"
    if act == "patch":
        return f"- patch span '{old}' -> '{content}' (rest of the entry is kept)"
    return f"- {act}: {content}"


def _apply_write_gate(store: MemoryStore, action: str, target: str, content: Optional[str],
                      old_text: Optional[str], operations: Optional[list[dict[str, Any]]] = None) -> Optional[str]:
    """Gate one mutating op, or (``operations`` set) a whole batch as a single unit."""
    label = "user profile" if target == "user" else "memory"
    if operations is not None:
        return _gate_or_stage(store, f"apply {len(operations)} op(s) to {label}",
                              "\n".join(_batch_op_line(op) for op in operations),
                              {"action": "batch", "target": target, "operations": operations})
    return _gate_or_stage(store, *_STORE_ACTIONS[action][1](label, content, old_text),
                          {"action": action, "target": target, "content": content, "old_text": old_text})


def _validate_single_op(store, action, target, content, old_text) -> Optional[str]:
    """Validate BEFORE the gate so an invalid write is rejected now, not at approve time.
    Missing ``old_text`` is recoverable (it can't be schema-required — needs a combinator
    the Codex backend rejects): return the inventory plus a retry instruction."""
    if action == "add" and not content:
        FAILURE_CLASS.set("missing_content")
        return tool_error("Content is required for 'add' action.", success=False)
    if action in ("remove", "patch") and not old_text:
        FAILURE_CLASS.set("missing_old_text")
        return json.dumps({
            "success": False,
            "error": (f"'{action}' needs old_text -- a short unique substring of the entry "
                      f"to {action}. None was provided. Reissue the {action} with old_text "
                      f"set to part of one of the current_entries below."),
            "current_entries": store._entries_for(target), "usage": store._usage(target)}, ensure_ascii=False)
    if action == "patch" and not content:
        FAILURE_CLASS.set("missing_content")
        return tool_error(f"content (the new text for the old_text span) is required for 'patch' action. "
                          f"{PATCH_DROP_HINT}", success=False)
    return None


# 'replace' is no longer offered to the model; it stays here so writes staged before its
# removal still pin, display and replay.
_BG_DELETE_ACTIONS = ("replace", "remove", "patch")
_REPLACE_REMOVED = ("'replace' is not available; use 'patch'. old_text is the exact span to change and "
                    "content is its new text; the rest of the entry is kept. To rewrite a whole entry, "
                    "set old_text to the whole entry. Nothing was written.")


def destructive_ops(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The replace/remove/patch ops of a staged memory payload, single-op or batch shape."""
    ops = (payload.get("operations") or []) if payload.get("action") == "batch" else [payload]
    return [op for op in ops if (op or {}).get("action") in _BG_DELETE_ACTIONS]


def memory_tool(action: str | None = None, target: str = "memory", content: str | None = None, old_text: str | None = None,
                new_text: str | None = None, operations: Optional[list[dict[str, Any]]] = None,
                store: Optional[MemoryStore] = None) -> str:
    """Tool entry point; returns a JSON string. Single op (action + content/old_text)
    or batch (``operations``, atomic against the final budget). ``new_text``
    aliases ``content``."""
    if store is None:
        return tool_error("Memory is not available. It may be disabled in config or this environment.", success=False)
    token = FAILURE_CLASS.set("other")
    try:
        _outcome, result = _memory_tool(action, target, content, old_text, new_text, operations, store)
    finally:
        FAILURE_CLASS.reset(token)
    return result


def _applied(result: dict[str, Any]) -> tuple[str, str]:
    return ("success" if result.get("success") else "failed"), json.dumps(result, ensure_ascii=False)


def _invalid(message: str) -> tuple[str, str]:
    FAILURE_CLASS.set("invalid_args")
    return "rejected", tool_error(message, success=False)


def _view(store: MemoryStore, target: str) -> tuple[str, str]:
    """Bridge: the live entries (read-only) — what is saved now, not the frozen prompt snapshot."""
    hatokor, gazda = store.hely(target)
    try:
        entries, zarolt = store.tar.olvas(hatokor, gazda)
    except Exception as e:  # noqa: BLE001
        return "failed", tool_error(f"Memory could not be read right now: {type(e).__name__}.")
    store._set_entries(target, list(entries))
    return "success", json.dumps({
        "success": True, "target": target, "entries": list(entries),
        "locked_entries": [e for e in entries if e in zarolt],
        "usage": store._usage_pct(target, store._char_count(target)), "entry_count": len(entries),
        "note": ("Live entries (read-only). The prompt holds the snapshot frozen at the start of this conversation; "
                 "changes show from the next conversation. Locked entries were written or edited by the Kommandant: "
                 "do not change them.")}, ensure_ascii=False)


def _memory_tool(action, target, content, old_text, new_text, operations, store) -> tuple[str, str]:
    """``(outcome, result_json)``: ``rejected`` when refused or held before touching the store."""
    # An omitted optional string can arrive as "" (#90468): let the new_text alias fill it.
    if not content and new_text:
        content = new_text
    target_error = _memory_target_error(store, target, operations)
    if target_error is not None:
        return "rejected", json.dumps(target_error)
    if action == "view" and not operations:
        return _view(store, target)
    if operations:
        if not isinstance(operations, list):
            return _invalid("operations must be a list of {action, content?, old_text?} objects.")
        if any(isinstance(op, dict) and op.get("action") == "replace" for op in operations):
            return _invalid(_REPLACE_REMOVED)
        # Approval gate: free by default (the Kommandant's decision); stages when the mode says so.
        gate_result = _apply_write_gate(store, "batch", target, None, None, operations)
        if gate_result is not None:
            return "rejected", gate_result
        return _applied(store.apply_batch(target, operations))
    # Reject calls with neither operations[] nor the legacy top-level action.
    # Without this guard the dispatch falls through to the generic
    # "Unknown action 'None'" error, which gives the model no signal about
    # *why* the call was malformed and can trigger repeated retries. (#64291)
    if not action and not operations:
        return _invalid(
            "Missing required parameter: 'operations', a list of {action: add/patch/remove, "
            "content?, old_text?} changes; a single change is a one-item list."
        )
    if action == "replace":
        return _invalid(_REPLACE_REMOVED)
    if action not in _STORE_ACTIONS:
        return _invalid(f"Unknown action '{action}'. Use: add, patch, remove (or view to read)")
    invalid = (_validate_single_op(store, action, target, content, old_text)
               or _apply_write_gate(store, action, target, content, old_text))
    if invalid is not None:
        return "rejected", invalid
    return _applied(_STORE_ACTIONS[action][0](store, target, content, old_text))


def _memory_target_error(
    store: MemoryStore, target: str | None, operations: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Validate one explicit store before writing, staging, or replaying a batch."""
    if target is None:
        FAILURE_CLASS.set("invalid_args")
        return {"success": False, "error": (
            "Missing required target. Retry with target='memory' or target='user' at the top level. "
            "For a batch, remove target from every operation; use separate calls for different stores. "
            "Nothing was written or staged.")}
    if not isinstance(target, str) or target not in {"memory", "user"}:
        FAILURE_CLASS.set("invalid_args")
        return {"success": False, "error": f"Invalid memory target '{str(target)[:80]}'. Use 'memory' or 'user'."}
    if isinstance(operations, list):
        for index, op in enumerate(operations, 1):
            # A nested target equal to the call's (or null) is redundant, not wrong; only a
            # different one asks for two stores in one call, which a batch cannot do.
            if isinstance(op, dict) and op.get("target") not in (None, target):
                FAILURE_CLASS.set("invalid_args")
                return {"success": False, "error": (
                    f"Operation {index} names a different target than the one at the top level. "
                    "One call writes one store: retry with separate calls for different stores. "
                    "Nothing was written or staged.")}
    if store.target_enabled(target):
        return None
    label = "USER" if target == "user" else "MEMORY"
    FAILURE_CLASS.set("disabled")
    return {"success": False, "error": f"Built-in {label} store is not available to this caller.", "target": target}


def apply_memory_pending(payload: dict[str, Any], store: MemoryStore) -> dict[str, Any]:
    """Replay a staged write against the store, bypassing the gate (the kabin's „Jóváhagyom”). A
    replace/remove applies to exactly its pinned ``matched_entry`` or is refused; a record
    staged before pinning has no verifiable target, so it is refused rather than replayed by
    old_text (which could hit a newer entry the approver never saw)."""
    action, target = payload.get("action"), payload.get("target")
    target_error = _memory_target_error(store, target, payload.get("operations"))
    if target_error is not None:
        return target_error
    if any(not op.get("matched_entry") for op in destructive_ops(payload)):
        return {"success": False, "error": "This destructive pending write predates entry pinning and cannot be "
                                           "verified; nothing was applied. Reject it and recreate the change."}
    if action == "batch":
        return store.apply_batch(target, payload.get("operations") or [])
    if action not in _STORE_ACTIONS:
        return {"success": False, "error": f"Unknown staged action '{action}'."}
    return _STORE_ACTIONS[action][0](store, target, payload.get("content") or "", payload.get("old_text") or "",
                                     payload.get("matched_entry"))


MEMORY_SCHEMA = {
    "name": "memory",
    "description": (
        "Save durable facts to persistent memory that survive across sessions. Memory is "
        "injected into every future turn, so keep entries compact and high-signal.\n\n"
        "HOW: make ALL your changes to one target in ONE call via an 'operations' array (each "
        "item: {action, content?, old_text?}). The batch applies atomically and the char limit is "
        "checked only on the FINAL result — so a single call can remove/patch stale entries "
        "to free room AND add new ones, even when an add alone would overflow. The response "
        "reports current/limit chars and confirms completion; one batch call finishes the "
        "update, so don't repeat it.\n\n"
        "WHEN: only for facts that apply to EVERY session regardless of task: who the user "
        "is, stable environment facts, standing conventions with no task home. Anything "
        "learned while doing a task (procedures, pitfalls, and the user's preferences and "
        "corrections for that kind of work) belongs in the task's skill/procedure, "
        "where it loads only when relevant; memory is injected into every turn and must "
        "stay small.\n\n"
        "IF FULL: an add is rejected with the current entries shown. Reissue as ONE batch that "
        "removes or shortens enough stale entries and adds the new one together.\n\n"
        "TARGETS: 'user' = who the user is (name, role, preferences, style). 'memory' = your "
        "notes (environment, conventions, tool quirks, lessons).\n\n"
        "SKIP: trivial/obvious info, easily re-discovered facts, raw data dumps, task progress, "
        "completed-work logs, temporary TODO state (use session_search for those). Reusable "
        "procedures belong in a skill, not memory.\n\n"
        "READ: action='view' (no operations) returns the live entries — use it when asked to show the memory. "
        "Entries the Kommandant wrote or edited himself are locked: never change or remove them."
    ),
    # Each field is advertised once, inside operations[]. The handler still ACCEPTS the
    # top-level single-op shape (action/content/old_text) and the new_text alias: models
    # drift and older transcripts replay them.
    "parameters": {
        "type": "object",
        "properties": {
            "target": {
                "type": "string",
                "enum": ["memory", "user"],
                "description": "Which memory store: 'memory' for personal notes, 'user' for user profile."
            },
            "action": {
                "type": "string",
                "enum": ["view"],
                "description": "Only for reading: 'view' returns the live entries of the target (omit operations).",
            },
            "operations": {
                "type": "array",
                "description": (
                    "Changes applied atomically in one call against the final char budget; "
                    "a single change is a one-item list."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["add", "patch", "remove"]},
                        "content": {
                            "type": "string",
                            "description": ("Required for 'add' and 'patch'. For 'add', the new entry. For 'patch', "
                                            "the text that replaces old_text; the rest of the entry is kept."),
                        },
                        "old_text": {
                            "type": "string",
                            "description": ("REQUIRED for 'patch' and 'remove': text from one entry. 'patch' replaces "
                                            "exactly this span (it must occur once in the entry); 'remove' deletes the "
                                            "whole entry. Omit for 'add'."),
                        },
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["target"],
    },
}
