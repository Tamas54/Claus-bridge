# Forrás: hermes-agent gateway/platforms/helpers.py @ 90f5ed2 (MIT) — kivonat: a csatornák által használt ~20 függvény szó szerint (a só a kompat-rétegé)
"""KIVONAT (a csatorna_masolo.py generálja — kézzel ne szerkeszd)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import re
import time
from typing import Any, MutableMapping, Optional

from atvett.hermes_agent.gateway._kompat import _log_hash_salt, consume_detached_task_result
from atvett.hermes_agent.gateway.platforms.event import MessageEvent


class MessageDeduplicator:
    """TTL-based message deduplication cache (``if dedup.is_duplicate(msg_id): return``)."""

    def __init__(self, max_size: int = 2000, ttl_seconds: float = 300):
        self._seen: dict[str, float] = {}
        self._max_size = max_size
        self._ttl = ttl_seconds

    def is_duplicate(self, msg_id: str) -> bool:
        """Return True if *msg_id* was already seen within the TTL window."""
        if not msg_id:
            return False
        now = time.time()
        if msg_id in self._seen:
            if now - self._seen[msg_id] < self._ttl:
                return True
            del self._seen[msg_id]  # expired: treat as new
        self._seen[msg_id] = now
        if len(self._seen) > self._max_size:
            cutoff = now - self._ttl
            self._seen = {k: v for k, v in self._seen.items() if v > cutoff}
            if len(self._seen) > self._max_size:
                # All entries still fresh: keep the newest so max_size holds under load.
                self._seen = dict(sorted(self._seen.items(), key=lambda item: item[1])[-self._max_size:])
        return False

    def contains(self, msg_id: str) -> bool:
        """Return whether *msg_id* is live in the cache without inserting it."""
        seen_at = self._seen.get(msg_id) if msg_id else None
        if seen_at is None:
            return False
        if time.time() - seen_at < self._ttl:
            return True
        del self._seen[msg_id]
        return False

    def discard(self, msg_id: str) -> None:
        """Release a claimed message ID after cancelled/failed handoff."""
        self._seen.pop(msg_id, None)

    def clear(self):
        self._seen.clear()

    def absorb(self, other: "MessageDeduplicator") -> None:
        """Adopt *other*'s still-live IDs (at their original seen times) into this cache."""
        cutoff = time.time() - self._ttl
        self._seen.update({k: v for k, v in other._seen.items() if v > cutoff and k not in self._seen})


async def cancel_task(task: Optional[asyncio.Task], timeout: Optional[float] = None) -> bool:
    """Cancel *task* and wait for it to unwind; True once it has. ``None``/finished tasks are no-ops;
    awaiting the current task would deadlock, so a self-cancel only requests cancellation. Exceptions
    the task dies with are swallowed: at teardown nobody is left to handle them.

    With *timeout*, a task still running at the deadline (one that swallows cancellation, e.g. a
    client reconnect loop) is detached and False returned, so it cannot wedge its owner's teardown."""
    if task is None or task.done():
        return True
    task.cancel()
    if task is asyncio.current_task():
        return False
    if timeout is None:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        return True
    try:
        await asyncio.wait({task}, timeout=timeout)
    finally:
        task.add_done_callback(consume_detached_task_result)
    return task.done()


def caption_is_command(caption: Optional[str]) -> bool:
    """A file's caption that is a slash command (``/goal summarize this``). Adapters skip inlining
    such a file's text: prepended, it hides the command; appended, it becomes the command's
    arguments. The agent still gets the cached path with a note to read it. Parsed by
    :meth:`MessageEvent.get_command`, so attachment-ref prefixes and paths follow the one rule."""
    return MessageEvent(text=caption or "").get_command() is not None


def bounded_put(store: MutableMapping[str, Any], key: str, value: Any, cap: int) -> None:
    """Insert into an insertion-ordered mapping with a hard size bound, evicting the oldest keys. A
    re-put moves the key to the newest position so live entries outlast stale ones."""
    store.pop(key, None)
    store[key] = value
    while len(store) > cap:
        del store[next(iter(store))]


_STRIP_RULES = (
    (re.compile(r"\*\*(.+?)\*\*", re.DOTALL), r"\1"),
    (re.compile(r"\*(.+?)\*", re.DOTALL), r"\1"),
    (re.compile(r"\b__(?![\s_])(.+?)(?<![\s_])__\b", re.DOTALL), r"\1"),
    (re.compile(r"\b_(?![\s_])(.+?)(?<![\s_])_\b", re.DOTALL), r"\1"),
    (re.compile(r"```[a-zA-Z0-9_+-]*\n?"), ""),
    (re.compile(r"`(.+?)`"), r"\1"),
    (re.compile(r"^#{1,6}\s+", re.MULTILINE), ""),
)


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^\)]+)\)")


_HTTP_TARGET_RE = re.compile(r"https?://", re.IGNORECASE)


_NEWLINE_SQUEEZE_RE = re.compile(r"\n{3,}")


def _keep_link_target(match: re.Match[str]) -> str:
    r"""``[label](https://url)`` -> ``label\nurl``.

    The bare URL is the only thing a platform with its own data detection
    (iMessage) can turn back into a tap target, so dropping it makes the link
    unreachable rather than merely unformatted. Non-http targets (``mailto:``,
    relative paths) are not auto-linked, so they keep the label-only behaviour.
    """
    label, target = match.group(1).strip(), match.group(2).strip()
    if not _HTTP_TARGET_RE.match(target):
        return match.group(1)
    return target if label == target else f"{label}\n{target}"


def strip_markdown(text: str, *, keep_link_targets: bool = False) -> str:
    r"""Strip markdown formatting for plain-text platforms (SMS, iMessage, etc.).

    ``keep_link_targets`` rewrites ``[label](https://url)`` as ``label\nurl``
    instead of discarding the URL; pass it on platforms that auto-link bare URLs.
    """
    for pattern, repl in _STRIP_RULES:
        text = pattern.sub(repl, text)
    text = _MD_LINK_RE.sub(_keep_link_target if keep_link_targets else r"\1", text)
    return _NEWLINE_SQUEEZE_RE.sub("\n\n", text).strip()


async def send_chunks(chunks: list, send_one) -> Any:
    """Send ``chunks`` in order through ``send_one(chunk) -> SendResult``, stopping at the first failure.

    A failure after earlier chunks landed carries the ``partial_overflow`` contract that
    ``BasePlatformAdapter._is_partial_delivery`` reads, so no caller (send retry, plain-text
    fallback, cron standalone fallback) re-sends the head the recipient already has.
    """
    from atvett.hermes_agent.gateway.platforms.base import SendResult
    result = SendResult(success=False, error="nothing to send")
    for delivered, chunk in enumerate(chunks):
        result = await send_one(chunk)
        if not result.success:
            if delivered:
                raw = dict(result.raw_response) if isinstance(result.raw_response, dict) else {}
                raw.update(partial_overflow=True, delivered_chunks=delivered, total_chunks=len(chunks))
                result.raw_response = raw
            break
    return result


def hash_for_log(value: object) -> str:
    """A short stable digest of an identifier (chat id, address) for INFO logs: lines about the
    same chat still correlate, but the log never carries the identifier itself. Keyed with a
    per-install salt so low-entropy ids (phone numbers, guessable emails) can't be recovered from
    a shared log by hashing candidates."""
    if value is None or value == "":
        return "<none>"
    data = str(value).encode("utf-8", "surrogatepass")
    return "h:" + hmac.new(_log_hash_salt(), data, hashlib.sha256).hexdigest()[:10]


def redact_phone(phone: str) -> str:
    """Redact a phone number for logging, preserving country code and last 4."""
    if not phone:
        return "<none>"
    if len(phone) <= 8:
        return phone[:2] + "****" + phone[-2:] if len(phone) > 4 else "****"
    return phone[:4] + "****" + phone[-4:]


TABLE_SEPARATOR_RE = re.compile(r'^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*){1,}\|?\s*$')


def is_table_row(line: str) -> bool:
    """Return True if *line* could plausibly be a table data row."""
    return '|' in line.strip()


def _table_header_above(lines: list[str], i: int) -> int:
    """Index of the header row of the pipe table containing ``lines[i]``, else -1. Same rules as
    :func:`convert_table_to_bullets`: a header with a ``|`` over a separator row, then rows with a
    ``|`` (outer pipes optional)."""
    while i >= 1 and is_table_row(lines[i]):
        if TABLE_SEPARATOR_RE.match(lines[i]) and is_table_row(lines[i - 1]):
            return i - 1
        i -= 1
    return -1


def _split_inside_table(head: str, tail: str) -> bool:
    return (is_table_row(head.rstrip('\n').rsplit('\n', 1)[-1])
            and is_table_row(tail.lstrip().split('\n', 1)[0]))


def table_row_start(text: str, split_at: int) -> int:
    """The newline before the table row a mid-line *split_at* falls in, so a row that fits a fresh
    chunk is never cut inside a cell; *split_at* unchanged when the line is not a table row (or is
    the first line, which only an oversized row reaches)."""
    newline = text.rfind('\n', 0, split_at)
    if newline < 1 or text[split_at:split_at + 1] in ('\n', ''):
        return split_at
    line_end = text.find('\n', split_at)
    lines = text[:line_end if line_end >= 0 else len(text)].split('\n')
    return newline if _table_header_above(lines, len(lines) - 1) >= 0 else split_at


def table_rollback_point(text: str, split_at: int, fits) -> int:
    """When ``text[:split_at]`` ends inside a pipe table that *fits* whole in a fresh chunk,
    return the offset of its header line so the table moves intact; else *split_at*."""
    if not _split_inside_table(text[:split_at], text[split_at:]):
        return split_at
    head_lines = text[:split_at].split('\n')
    lines = head_lines + [text[split_at:].lstrip().split('\n', 1)[0]]  # sees a separator just past the cut
    header = _table_header_above(lines, len(lines) - 1)
    if header <= 0:
        return split_at
    start = len('\n'.join(lines[:header])) + 1
    if header >= len(head_lines) - 2:  # header (+ separator) with no rows never ends a chunk
        return start
    end = start
    for line in text[start:].split('\n'):
        if not is_table_row(line):
            break
        end += len(line) + 1
    return start if fits(text[start:end].rstrip('\n')) else split_at


def table_header_to_repeat(chunk: str, rest: str, max_units: int, len_fn=len):
    """Header + separator lines to prepend to *rest* when *chunk* ended mid-table, else None
    (also None when the header alone exceeds *max_units*, so a huge header can't stall)."""
    if not _split_inside_table(chunk, rest):
        return None
    lines = chunk.rstrip('\n').split('\n')
    header = _table_header_above(lines, len(lines) - 1)
    if header < 0:
        return None
    block = f"{lines[header]}\n{lines[header + 1]}"
    return block if len_fn(block) <= max_units else None


def fence_state_after(text: str, in_code: bool = False, lang: str = "") -> tuple[bool, str]:
    """Walk ``text`` line by line toggling on ``` lines; return the final (in_code, lang)."""
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            tag = stripped[3:].split()
            in_code, lang = (False, "") if in_code else (True, tag[0] if tag else "")
    return in_code, lang
