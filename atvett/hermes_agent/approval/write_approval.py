# Forrás: hermes-agent approval/write_approval.py @ 90f5ed2 (MIT) — a fájlos függő tár (<HERMES_HOME>/pending/*.json) helyett Postgres (`pgtar`), a config.yaml helyett környezeti kapcsoló (alapból KI), CLI-prompt nincs: a függő írást a kabin dönti el.
"""Write-approval gate + pending store for memory and skill writes.

A per-subsystem switch gates the agent's cross-session writes — **memory** (USER / MEMORY) and **skills** (SKILL.md +
files) — from either origin (**foreground** turn or an unattended **learning loop** / background review). The gate is
enforced by the subsystem tools that own these writes (``memory``; the skill manager of the h1-skill package calls the
same ``evaluate_gate(SKILLS, …)``). ``ki`` (default) writes freely; otherwise the write never commits directly: it is
**staged** in Postgres (``iras_fuggo``) for review in the kabin, and replayed exactly as staged on approval.

BRIDGE CHANGES
--------------
  * switch, not config.yaml: ``MEMORIA_IRAS_JOVAHAGYAS`` / ``SKILL_IRAS_JOVAHAGYAS`` = ``ki`` | ``torles`` | ``be``
    (Hermes' truthy strings — on/true/yes/1 — mean ``be``). DEFAULT ``ki``: the Kommandant decided on 12-02 that the
    learning loop writes skills and memory FREELY. ``torles`` is Hermes' background-review delete gate (#105921): an
    unattended writer may only add, a patch/remove is staged. ``be`` is Hermes' ``write_approval: true``.
  * the Kommandant's own writes (``origin='kommandant'``: the kabin editor) are never staged.
  * no inline CLI prompt (the Bridge has no terminal at the other end): where Hermes prompts, we stage.
  * the pending store keeps history: a discarded or applied record is marked, not deleted (the Bridge never deletes).
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import threading
import time
import uuid
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger("memoria.write_approval")

# Subsystem identifiers
MEMORY = "memory"
SKILLS = "skills"
_SUBSYSTEMS = (MEMORY, SKILLS)

#: per-subsystem switch (environment, read per call — the tests and the Railway variable both act immediately)
KAPCSOLO = {MEMORY: "MEMORIA_IRAS_JOVAHAGYAS", SKILLS: "SKILL_IRAS_JOVAHAGYAS"}
MODOK = ("ki", "torles", "be")
ALAP_MOD = "ki"
_TRUTHY_STRINGS = frozenset({"on", "true", "yes", "1", "approve", "enabled"})
#: writers with nobody at the prompt (Hermes: the background_review fork)
FELUGYELET_NELKUL = frozenset({"tanulokor", "background_review"})
#: the Kommandant's own hand — never staged
KOMMANDANT = "kommandant"


# --- Config resolution ---

def mod(subsystem: str) -> str:
    """The gate mode of a subsystem: ``ki`` | ``torles`` | ``be``. Unknown value → ``ki``, logged."""
    if subsystem not in _SUBSYSTEMS:
        return "ki"
    nyers = (os.environ.get(KAPCSOLO[subsystem]) or "").strip().lower()
    if not nyers:
        return ALAP_MOD
    if nyers in MODOK:
        return nyers
    if nyers in _TRUTHY_STRINGS:
        return "be"
    if nyers in ("off", "false", "no", "0"):
        return "ki"
    logger.warning("write_approval: ismeretlen %s=%r — az alap (%s) él", KAPCSOLO[subsystem], nyers, ALAP_MOD)
    return ALAP_MOD


def write_approval_enabled(subsystem: str) -> bool:
    """Hermes name: whether any gating is on for the subsystem."""
    return mod(subsystem) != "ki"


# --- Write origin ---

_EREDET: ContextVar[str] = ContextVar("iras_eredet", default="foreground")


def current_origin() -> str:
    """``foreground``, ``kommandant`` or an unattended writer (``tanulokor``). The learning loop sets it around its
    run (`set_current_write_origin`); foreground turns leave it at the default."""
    return _EREDET.get()


def set_current_write_origin(origin: str):
    """→ a token for `reset_current_write_origin` (Hermes `tools.skill_provenance` shape)."""
    return _EREDET.set(str(origin or "foreground"))


def reset_current_write_origin(token) -> None:
    _EREDET.reset(token)


# --- Gate decision ---

@dataclass(slots=True, kw_only=True)
class GateDecision:
    """Result of evaluating the write gate; exactly one of allow / blocked / stage is True. ``allow``: do the real
    write; ``blocked``: refused (``message`` says why — unused by the Bridge, kept for the upstream shape); ``stage``:
    caller must ``stage_write`` the payload (``message`` is the „staged for approval” note). ``background``: the stage
    is Hermes' unattended delete gate (#105921) — the caller words it that way."""

    allow: bool = False
    blocked: bool = False
    stage: bool = False
    background: bool = False
    message: str = ""


def _staged(subsystem: str, *, background: bool = False) -> GateDecision:
    return GateDecision(stage=True, background=background, message=(
        f"Staged for approval ({KAPCSOLO[subsystem]}={mod(subsystem)}). Not yet saved — the Kommandant reviews it in "
        f"the kabin ({'Memória' if subsystem == MEMORY else 'Eljárások'} → függő írások)."))


def evaluate_gate(subsystem: str, *, origin: str | None = None, destructive: bool = False,
                  inline_summary: str = "", inline_detail: str = "") -> GateDecision:
    """Decide what to do with a write: gate ``ki`` → allow; the Kommandant's own write → allow; ``torles`` → stage
    only an unattended writer's destructive op (patch / remove / replace; for skills: what the caller calls
    destructive); ``be`` → stage everything else. The gate only ever delays a write, never silently refuses it.
    ``inline_summary`` / ``inline_detail`` are accepted for the upstream call shape (no inline prompt here)."""
    m = mod(subsystem)
    if m == "ki":
        return GateDecision(allow=True)
    eredet = str(origin or current_origin() or "foreground")
    if eredet == KOMMANDANT:
        return GateDecision(allow=True)
    felugyelet_nelkul = eredet in FELUGYELET_NELKUL
    if m == "torles":
        return _staged(subsystem, background=True) if (felugyelet_nelkul and destructive) else GateDecision(allow=True)
    return _staged(subsystem, background=felugyelet_nelkul and destructive)


# --- Pending store (Postgres; memory without a DSN and in tests) ---

SEMA = """
CREATE TABLE IF NOT EXISTS iras_fuggo (
    id          text PRIMARY KEY,
    alrendszer  text NOT NULL,
    muvelet     text NOT NULL DEFAULT '',
    osszegzes   text NOT NULL DEFAULT '',
    eredet      text NOT NULL DEFAULT 'foreground',
    ki          text NOT NULL DEFAULT '',
    payload     jsonb NOT NULL,
    allapot     text NOT NULL DEFAULT 'fugg',
    letrehozva  timestamptz NOT NULL DEFAULT now(),
    dontes_ido  timestamptz,
    dontotte    text NOT NULL DEFAULT '',
    eredmeny    jsonb
);
CREATE INDEX IF NOT EXISTS iras_fuggo_nyitott ON iras_fuggo (alrendszer, allapot, letrehozva)"""


class MemFuggo:
    """The pending store in process memory (tests, no DSN) — same interface as `PgFuggo`."""

    def __init__(self):
        self._d: dict[str, dict] = {}
        self._zar = threading.Lock()

    def ment(self, rec: dict) -> None:
        with self._zar:
            self._d[rec["id"]] = dict(rec)

    def lista(self, alrendszer: str, allapot: str = "fugg") -> list[dict]:
        with self._zar:
            return sorted((dict(r) for r in self._d.values()
                           if r["subsystem"] == alrendszer and r.get("allapot", "fugg") == allapot),
                          key=lambda r: r.get("created_at", 0))

    def egy(self, alrendszer: str, azon: str) -> Optional[dict]:
        with self._zar:
            r = self._d.get(azon)
            return dict(r) if r and r["subsystem"] == alrendszer else None

    def zar(self, alrendszer: str, azon: str, allapot: str, ki: str, eredmeny=None) -> bool:
        with self._zar:
            r = self._d.get(azon)
            if not r or r["subsystem"] != alrendszer or r.get("allapot", "fugg") != "fugg":
                return False
            r.update(allapot=allapot, dontotte=ki, dontes_ido=time.time(), eredmeny=eredmeny)
            return True


class PgFuggo:
    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    @staticmethod
    def _rekord(r: dict) -> dict:
        return {"id": r["id"], "subsystem": r["alrendszer"], "action": r["muvelet"], "summary": r["osszegzes"],
                "origin": r["eredet"], "ki": r["ki"], "created_at": float(r["letrehozva_ts"]),
                "payload": r["payload"], "allapot": r["allapot"], "dontotte": r["dontotte"]}

    def ment(self, rec: dict) -> None:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "iras_fuggo", SEMA)
            k.execute("INSERT INTO iras_fuggo (id, alrendszer, muvelet, osszegzes, eredet, ki, payload) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                      [rec["id"], rec["subsystem"], rec["action"], rec["summary"], rec["origin"], rec.get("ki", ""),
                       pgtar.jsonb(rec["payload"])])

    def lista(self, alrendszer: str, allapot: str = "fugg") -> list[dict]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "iras_fuggo", SEMA)
            sorok = k.execute("SELECT *, extract(epoch FROM letrehozva) AS letrehozva_ts FROM iras_fuggo "
                              "WHERE alrendszer = %s AND allapot = %s ORDER BY letrehozva", [alrendszer, allapot])
            return [self._rekord(r) for r in sorok.fetchall()]

    def egy(self, alrendszer: str, azon: str) -> Optional[dict]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "iras_fuggo", SEMA)
            r = k.execute("SELECT *, extract(epoch FROM letrehozva) AS letrehozva_ts FROM iras_fuggo "
                          "WHERE alrendszer = %s AND id = %s", [alrendszer, azon]).fetchone()
        return self._rekord(r) if r else None

    def zar(self, alrendszer: str, azon: str, allapot: str, ki: str, eredmeny=None) -> bool:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "iras_fuggo", SEMA)
            n = k.execute("UPDATE iras_fuggo SET allapot = %s, dontotte = %s, dontes_ido = now(), eredmeny = %s "
                          "WHERE alrendszer = %s AND id = %s AND allapot = 'fugg'",
                          [allapot, ki, pgtar.jsonb(eredmeny) if eredmeny is not None else None, alrendszer,
                           azon]).rowcount
        return bool(n)


_MEM = MemFuggo()
_TAR: dict[str, Any] = {"tar": None}


def fuggo_tar():
    """The process' pending store: Postgres when there is one, otherwise memory (until restart — said out loud in
    the kabin). Tests swap it with `fuggo_tar_beallit`."""
    if _TAR["tar"] is not None:
        return _TAR["tar"]
    import pgtar
    return PgFuggo() if pgtar.van() else _MEM


def fuggo_tar_beallit(tar) -> None:
    _TAR["tar"] = tar


def stage_write(subsystem: str, payload: dict[str, Any], *, summary: str, origin: str, ki: str = "") -> dict[str, Any]:
    """Persist a pending write and return its record (``id`` + metadata). ``payload`` is the exact
    kwargs to replay the write on approval; ``origin`` is ``foreground`` or an unattended writer.
    Best-effort: on a store failure it logs and still returns a record — the write is lost, which is
    the safe failure for an approval gate (nothing silently committed)."""
    pid = uuid.uuid4().hex[:8]
    record = {
        "id": pid, "subsystem": subsystem, "action": payload.get("action", ""),
        "summary": (summary or "").strip(), "origin": origin or "foreground", "ki": ki or "",
        "created_at": time.time(), "payload": payload, "allapot": "fugg",
    }
    try:
        fuggo_tar().ment(record)
    except Exception as e:  # noqa: BLE001 — store failure path
        logger.error("Failed to stage pending %s write: %s", subsystem, e, exc_info=True)
    return record


def list_pending(subsystem: str) -> list[dict[str, Any]]:
    """Return all pending records for ``subsystem``, oldest first."""
    try:
        return fuggo_tar().lista(subsystem)
    except Exception as e:  # noqa: BLE001
        logger.warning("Pending %s records could not be read: %s", subsystem, e)
        return []


def get_pending(subsystem: str, pending_id: str) -> Optional[dict[str, Any]]:
    """Return a single pending record by id, or None."""
    try:
        return fuggo_tar().egy(subsystem, str(pending_id or ""))
    except Exception:  # noqa: BLE001
        return None


def discard_pending(subsystem: str, pending_id: str, *, ki: str = KOMMANDANT) -> bool:
    """Mark a pending record discarded (kept as history). Returns True if it was pending."""
    try:
        return fuggo_tar().zar(subsystem, str(pending_id or ""), "elvetve", ki)
    except Exception as e:  # noqa: BLE001
        logger.error("Failed to discard pending %s/%s: %s", subsystem, pending_id, e)
        return False


def mark_applied(subsystem: str, pending_id: str, *, ki: str = KOMMANDANT, eredmeny=None) -> bool:
    """Mark a pending record applied after its replay succeeded (kept as history)."""
    try:
        return fuggo_tar().zar(subsystem, str(pending_id or ""), "jovahagyva", ki, eredmeny)
    except Exception as e:  # noqa: BLE001
        logger.error("Failed to mark pending %s/%s applied: %s", subsystem, pending_id, e)
        return False


def pending_count(subsystem: str) -> int:
    """Cheap count of pending records (for notification badges)."""
    with suppress(Exception):
        return len(list_pending(subsystem))
    return 0


# --- Skill-specific helpers (gist + diff for the review affordances) ---
# The h1-skill package owns the skill files; it hands in how to read a skill's current file (`alap_olvaso`) and the
# matcher its patch uses (`folt`), so a previewed diff is exactly what an approval would commit.

_GIST_TEMPLATES = {"write_file": "write {file_path} in '{name}'", "remove_file": "remove {file_path} from '{name}'",
                   "delete": "delete skill '{name}'"}

AlapOlvaso = Callable[[str, str], str]
Folt = Callable[[str, str, str, Any], "tuple[str, Optional[str]]"]


def skill_gist(action: str, name: str, *, content: str = "", file_path: str = "",
               old_string: str = "", new_string: str = "") -> str:
    """One-line heuristic gist (no model call) for a pending skill write: create/edit use
    the frontmatter ``description:``; patch/write_file describe the size of the change."""
    if action in {"create", "edit"} and content:
        desc = _frontmatter_description(content)
        size = f"{len(content) // 1024 + 1} KB" if len(content) >= 1024 else f"{len(content)} chars"
        return f"{'create' if action == 'create' else 'rewrite'} '{name}'{f' — {desc}' if desc else ''} ({size})"
    if action == "patch":
        removed = old_string.count("\n") + 1 if old_string else 0
        added = new_string.count("\n") + 1 if new_string else 0
        return f"patch '{name}' {file_path or 'SKILL.md'} (+{added}/-{removed} lines)"
    return _GIST_TEMPLATES.get(action, "{action} '{name}'").format(action=action, name=name, file_path=file_path)


def _frontmatter_description(content: str) -> str:
    """Extract the ``description:`` value from SKILL.md YAML frontmatter (≤140 chars)."""
    m = re.search(r"^description:\s*(.+)$", content, re.MULTILINE)
    return m.group(1).strip().strip("'\"")[:140] if m else ""


def _pontos_folt(base: str, old_string: str, new_string: str, replace_all: Any = False) -> tuple[str, Optional[str]]:
    """Default matcher: exact substring (the skill manager passes its own fuzzy matcher)."""
    if not old_string.strip():
        return base, "old_string is empty or whitespace"
    n = base.count(old_string)
    if n == 0:
        return base, "Could not find a match for old_string in the file"
    if n > 1 and not replace_all:
        return base, f"old_string appears {n} times; set replace_all or include more context"
    if old_string == new_string:
        return base, "old_string and new_string are identical"
    return (base.replace(old_string, new_string) if replace_all else base.replace(old_string, new_string, 1)), None


def _staged_base(name: str, target_label: str, staged: Optional[dict[str, dict[str, str]]],
                 alap_olvaso: Optional[AlapOlvaso]) -> str:
    """What an op diffs against: the content earlier ops of the same batch left in this file,
    else the stored copy (empty for a file that does not exist yet)."""
    files = (staged or {}).get(name)
    if files and target_label in files:
        return files[target_label]
    if alap_olvaso is None:
        return ""
    with suppress(Exception):
        return alap_olvaso(name, target_label) or ""
    return ""


def skill_pending_diff(record: dict[str, Any], staged: Optional[dict[str, dict[str, str]]] = None, *,
                       alap_olvaso: Optional[AlapOlvaso] = None, folt: Optional[Folt] = None) -> str:
    """Full content (create) or unified diff vs. the base file (edit/patch/write_file). ``staged`` carries the file
    contents the earlier ops of a batch left behind, so op *i* diffs against ops 1..*i-1* and the store is read only
    for files no earlier op touched. A staged batch renders each op's diff under its gist header."""
    folt = folt or _pontos_folt
    payload = record.get("payload", {})
    action = payload.get("action", "")
    name = payload.get("name", "")
    if action == "batch":
        return _batch_pending_diff(payload, alap_olvaso=alap_olvaso, folt=folt)
    if action == "create":
        return payload.get("content") or ""
    if action not in {"edit", "patch", "write_file"}:
        return {"remove_file": f"remove file: {payload.get('file_path')} from skill '{name}'",
                "delete": f"delete skill '{name}'"}.get(action, f"({action} on '{name}')")

    # patch/write_file target a file inside the skill; edit always targets SKILL.md.
    target_label = "SKILL.md" if action == "edit" else (payload.get("file_path") or "SKILL.md")
    current = _staged_base(name, target_label, staged, alap_olvaso)

    if action == "patch":
        old_s, new_s = payload.get("old_string") or "", payload.get("new_string") or ""
        if not current:
            new = f"(patch {old_s!r} → {new_s!r})"
        else:
            # Fold through the same matcher approve will run, so the preview can't
            # fabricate a result the approve path would reject.
            folded, patch_err = folt(current, old_s, new_s, payload.get("replace_all"))
            if patch_err:
                return f"(patch would fail: {patch_err})"
            new = folded
    else:
        new = payload.get("content" if action == "edit" else "file_content") or ""
    diff = difflib.unified_diff(current.splitlines(keepends=True), new.splitlines(keepends=True),
                                fromfile=f"a/{target_label}", tofile=f"b/{target_label}")
    return "".join(diff) or "(no textual change)"


def _fold_staged(staged: dict[str, dict[str, str]], action: str, name: str, op: dict[str, Any], *,
                 alap_olvaso: Optional[AlapOlvaso], folt: Folt) -> None:
    """Record what one op leaves in the staged view the next op diffs against."""
    if not name:
        return
    if action == "delete":
        staged.pop(name, None)
        return
    label = "SKILL.md" if action == "edit" else (op.get("file_path") or "SKILL.md")
    files = staged.setdefault(name, {})
    if action in {"create", "edit"}:
        files["SKILL.md"] = op.get("content") or ""
    elif action == "write_file":
        files[label] = op.get("file_content") or ""
    elif action == "patch":
        base = _staged_base(name, label, staged, alap_olvaso)
        folded, patch_err = folt(base, op.get("old_string") or "", op.get("new_string") or "", op.get("replace_all"))
        if patch_err is None:
            files[label] = folded
    elif action == "remove_file":
        files.pop(label, None)


def _batch_pending_diff(payload: dict[str, Any], *, alap_olvaso: Optional[AlapOlvaso], folt: Folt) -> str:
    """Per-op diffs for a staged ``batch`` payload (skill operations[])."""
    ops = [op for op in (payload.get("operations") or []) if isinstance(op, dict)]
    total = len(ops)
    staged: dict[str, dict[str, str]] = {}
    parts = []
    for i, op in enumerate(ops):
        op_action, op_name = op.get("action", ""), op.get("name") or ""
        gist = skill_gist(op_action, op_name, content=op.get("content") or "",
                          file_path=op.get("file_path") or "",
                          old_string=op.get("old_string") or "",
                          new_string=op.get("new_string") or "")
        diff = skill_pending_diff({"payload": {**op, "name": op_name}}, staged, alap_olvaso=alap_olvaso, folt=folt)
        parts.append(f"## op {i + 1}/{total}: {gist}\n\n{diff}")
        _fold_staged(staged, op_action, op_name, op, alap_olvaso=alap_olvaso, folt=folt)
    return "\n\n".join(parts) or "(empty batch)"
