# Forrás: hermes-agent gateway/platforms/base.py @ 90f5ed2 (MIT) — pótlás: a BasePlatformAdapter csatornák által használt kis felülete; a futtató (ülés, sorban állás, kézbesítés) a Bridge Kozpontja
"""A Hermes `BasePlatformAdapter` (4643 sor) helyett a csatorna-illesztők által TÉNYLEG használt felület.

MIÉRT
-----
Az upstream alaposztály a Hermes gateway futtatója is: ülés-kulcsok, foglaltság-őr, szöveg-kötegelés, kézbesítés-napló,
automatikus felolvasás, profil-multiplex. Nálunk ezek a `csatornak.Kozpont` dolgai (egy út minden csatornának, a mi
szabályainkkal: engedélylista, egyszer, válasz ott, egy kör, küldés csak élesítve). Az illesztőnek csak ennyi kell:
forrás építése (`build_source`), az üzenet átadása (`handle_message` → a Bridge kezelője), állapotjelzés
(`_mark_connected`, `_set_fatal_error`), jogosultság-kérdés (`_is_sender_authorized` → a Bridge engedélylistája),
darabolás (`truncate_message`), média-gyorsítótár.

SZÓ SZERINT ÁTVETT RÉSZEK: `SendResult`, `ExecApprovalPrompt`, `utf16_len`, a küldési hiba osztályozója és az Ogg/Opus
átkódoló — a `_base_kivonat.py`-ból (a `csatorna_masolo.py` generálja). A darabolás a `base_chunking.py` (másolat).
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import uuid
from abc import ABC
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from atvett.hermes_agent.gateway._kompat import get_hermes_dir, mkdir_under_hermes_home
from atvett.hermes_agent.gateway.config import Platform, PlatformConfig  # noqa: F401
from atvett.hermes_agent.gateway.platforms._base_kivonat import (  # noqa: F401 — az illesztők innen importálják
    SEND_ERROR_KINDS, ExecApprovalPrompt, SendResult, _custom_unit_to_cp, classify_send_error, fit_prefix,
    is_chat_level_not_found, transcode_to_ogg_opus, utf16_len)
from atvett.hermes_agent.gateway.platforms.event import MessageEvent, MessageType, ProcessingOutcome  # noqa: F401
from atvett.hermes_agent.gateway.session import SessionSource

logger = logging.getLogger("gateway.platforms.base")

DEFAULT_INBOUND_MEDIA_MAX_BYTES = 50 * 1024 * 1024


# ── proxy / környezet (a Bridge nem használ gateway-proxyt) ──────────────────────────────────────────────────────

def gateway_trust_env() -> bool:
    return True


def resolve_proxy_url(*_a, **_k) -> Optional[str]:
    return None


def proxy_kwargs_for_aiohttp(proxy_url: Optional[str]) -> tuple[dict, dict]:
    return {}, ({"proxy": proxy_url} if proxy_url else {})


def env_proxy_for_redaction(*_a, **_k) -> Optional[str]:
    return None


def describe_proxy_error(exc: BaseException, proxy: Optional[str] = None) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def resolve_channel_prompt(*_a, **_k) -> Optional[str]:
    return None


# ── média-gyorsítótár (átmeneti, a kompat-réteg könyvtárában) ────────────────────────────────────────────────────

def get_inbound_media_max_bytes() -> int:
    try:
        return int(os.environ.get("CSATORNA_MEDIA_MAX_BAJT") or DEFAULT_INBOUND_MEDIA_MAX_BYTES)
    except ValueError:
        return DEFAULT_INBOUND_MEDIA_MAX_BYTES


def validate_inbound_media_size(size: int, *, media_type: str = "media", max_bytes: Optional[int] = None) -> None:
    limit = get_inbound_media_max_bytes() if max_bytes is None else max_bytes
    if limit and size > limit:
        raise ValueError(f"Inbound {media_type} payload is too large ({size} bytes > {limit} bytes)")


async def read_httpx_body_with_limit(response, *, media_type: str, body=None) -> bytes:
    max_bytes = get_inbound_media_max_bytes()
    declared = response.headers.get("content-length")
    if declared and str(declared).isdigit():
        validate_inbound_media_size(int(declared), media_type=media_type, max_bytes=max_bytes)
    chunks, total = [], 0
    async for chunk in (response.aiter_bytes() if body is None else body):
        total += len(chunk)
        validate_inbound_media_size(total, media_type=media_type, max_bytes=max_bytes)
        chunks.append(chunk)
    return b"".join(chunks)


def _ir(alkonyvtar: str, elotag: str, ext: str, data: bytes) -> str:
    validate_inbound_media_size(len(data or b""))
    konyvtar = mkdir_under_hermes_home(get_hermes_dir(alkonyvtar))
    ext = ext if (ext or "").startswith(".") else f".{ext}" if ext else ".bin"
    ut = Path(konyvtar) / f"{elotag}_{uuid.uuid4().hex[:12]}{ext}"
    fd = os.open(ut, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data or b"")
    return str(ut)


def cache_image_from_bytes(data: bytes, ext: str = ".jpg") -> str:
    return _ir("cache/images", "img", ext, data)


def cache_audio_from_bytes(data: bytes, ext: str = ".ogg") -> str:
    return _ir("cache/audio", "audio", ext, data)


def cache_video_from_bytes(data: bytes, ext: str = ".mp4") -> str:
    return _ir("cache/video", "video", ext, data)


def cache_document_from_bytes(data: bytes, filename: str) -> str:
    from atvett.hermes_agent.gateway.platforms.event import clean_attachment_filename
    nev = clean_attachment_filename(filename) or "document.bin"
    _, ext = os.path.splitext(nev)
    return _ir("cache/documents", "doc", ext or ".bin", data)


async def cache_image_from_bytes_async(data: bytes, ext: str = ".jpg") -> str:
    return await asyncio.to_thread(cache_image_from_bytes, data, ext)


async def cache_audio_from_bytes_async(data: bytes, ext: str = ".ogg") -> str:
    return await asyncio.to_thread(cache_audio_from_bytes, data, ext)


async def cache_video_from_bytes_async(data: bytes, ext: str = ".mp4") -> str:
    return await asyncio.to_thread(cache_video_from_bytes, data, ext)


async def cache_document_from_bytes_async(data: bytes, filename: str) -> str:
    return await asyncio.to_thread(cache_document_from_bytes, data, filename)


async def cache_image_from_url(url: str, ext: str = ".jpg", retries: int = 2) -> str:
    """Kimenő kép URL-ről: a Bridge csatornáin a válasz szöveg — ezt az utat nem nyitjuk (SSRF-felület lenne)."""
    raise RuntimeError("a Bridge csatornáin URL-ről képet nem töltünk le (csak szöveg és hang megy)")


# ── az alaposztály ───────────────────────────────────────────────────────────────────────────────────────────────

MessageHandler = Callable[[MessageEvent], Awaitable[Any]]


class BasePlatformAdapter(ABC):
    """A Bridge-ben az illesztő csak szállít: a beérkező üzenetet a `set_message_handler`-rel adott kezelőnek adja
    (a `csatorna_hermes.HermesCsatorna` köti a Kozponthoz), a jogosultságot a `set_authorization_check` kérdezi."""

    MAX_MESSAGE_LENGTH = 4096
    SUPPORTS_MESSAGE_EDITING = False
    splits_long_messages = False
    serial_receive_loop = False
    typed_command_prefix = "!"
    DEGRADED_STATUS_MESSAGE = "kézbesítési út bizonytalan"

    def __init__(self, config: PlatformConfig, platform: Platform):
        self.config = config
        self.platform = platform
        self._message_handler: Optional[MessageHandler] = None
        self._authorization_check: Optional[Callable[..., Any]] = None
        self._running = False
        self._fatal_error_code: Optional[str] = None
        self._fatal_error_message: Optional[str] = None
        self._fatal_error_retryable = True
        self._fatal_error_handler = None
        self._background_tasks: set = set()
        self._pending_text_batches: dict = {}
        self._pending_text_batch_tasks: dict = {}
        self._owner_profile: Optional[str] = None
        self.gateway_runner = None
        self.send_path_degraded = False

    # állapot
    @property
    def name(self) -> str:
        return self.platform.value.title()

    @property
    def is_connected(self) -> bool:
        return self._running

    @property
    def has_fatal_error(self) -> bool:
        return self._fatal_error_code is not None

    @property
    def fatal_error_message(self) -> Optional[str]:
        return self._fatal_error_message

    def _mark_connected(self, *, listener_base: Optional[str] = None) -> None:
        self._running = True
        self._fatal_error_code = self._fatal_error_message = None
        self._fatal_error_retryable = True

    def _mark_degraded(self) -> None:
        self.send_path_degraded = True

    def _mark_disconnected(self) -> None:
        self._running = False

    def _set_fatal_error(self, code: str, message: str, *, retryable: bool) -> None:
        self._running = False
        self._fatal_error_code, self._fatal_error_message = code, message
        self._fatal_error_retryable = retryable
        logger.warning("[%s] végzetes hiba (%s): %s", self.name, code, str(message)[:200])

    def set_fatal_error_handler(self, handler) -> None:
        self._fatal_error_handler = handler

    async def _notify_fatal_error(self) -> None:
        h = self._fatal_error_handler
        if h is None:
            return
        r = h(self)
        if inspect.isawaitable(r):
            await r

    # a Hermes folyamat- és profilzárai: a Bridge egy folyamat, a kettőzést a Kozpont és a napló őrzi
    def _acquire_platform_lock(self, scope: str, identity: str, resource_desc: str) -> bool:
        return True

    def _release_platform_lock(self) -> None:
        return None

    def _wire_plugin_handlers(self, native: Any = None) -> None:
        return None

    def rewire_plugin_handlers(self) -> None:
        return None

    # bejövő
    def set_message_handler(self, handler: MessageHandler) -> None:
        self._message_handler = handler

    def set_authorization_check(self, callback) -> None:
        self._authorization_check = callback

    def _is_sender_authorized(self, user_id: Optional[str], chat_type: Optional[str] = None,
                              chat_id: Optional[str] = None, *, is_bot: bool = False,
                              thread_id: Optional[str] = None) -> Optional[bool]:
        """Az upstream szerződése: csak a szó szerinti True/False számít, minden más „ismeretlen” (None)."""
        if not user_id or self._authorization_check is None:
            return None
        try:
            r = self._authorization_check(user_id, chat_type, chat_id, is_bot=is_bot)
        except Exception:  # noqa: BLE001
            logger.warning("[%s] a jogosultság-kérdés hibát dobott — ismeretlen", self.name, exc_info=True)
            return None
        return r if r is True or r is False else None

    def build_source(self, chat_id: str, chat_name: Optional[str] = None, chat_type: str = "dm",
                     user_id: Optional[str] = None, user_name: Optional[str] = None,
                     thread_id: Optional[str] = None, chat_topic: Optional[str] = None,
                     user_id_alt: Optional[str] = None, chat_id_alt: Optional[str] = None, is_bot: bool = False,
                     scope_id: Optional[str] = None, guild_id: Optional[str] = None,
                     parent_chat_id: Optional[str] = None, message_id: Optional[str] = None,
                     role_authorized: bool = False, auto_thread_created: bool = False,
                     auto_thread_initial_name: Optional[str] = None) -> SessionSource:
        from atvett.hermes_agent.gateway.bot_loop_guard import configured_bot_user

        def _opt(value) -> Optional[str]:
            return str(value) if value else None
        return SessionSource(
            platform=self.platform, chat_id=str(chat_id), chat_name=chat_name, chat_type=chat_type,
            user_id=None if user_id is None or user_id == "" else str(user_id), user_name=user_name,
            thread_id=_opt(thread_id), chat_topic=(chat_topic or "").strip() or None, user_id_alt=user_id_alt,
            chat_id_alt=chat_id_alt, is_bot=is_bot or configured_bot_user(getattr(self, "config", None), user_id),
            scope_id=_opt(scope_id), guild_id=_opt(guild_id), parent_chat_id=_opt(parent_chat_id),
            message_id=_opt(message_id), role_authorized=role_authorized, auto_thread_created=auto_thread_created,
            auto_thread_initial_name=auto_thread_initial_name)

    async def handle_message(self, event: MessageEvent) -> None:
        """Az upstream itt indítja a gateway körét. Nálunk: átadás a Bridge kezelőjének (`HermesCsatorna`), amely a
        `Kozpont`-nak adja — a kör ott fut, a szabályainkkal. Kezelő nélkül az üzenet KIMONDVA elvész."""
        h = self._message_handler
        if h is None:
            logger.error("[%s] nincs kezelő: a bejövő üzenet eldobva", self.name)
            return
        r = h(event)
        if inspect.isawaitable(r):
            await r

    async def on_processing_start(self, event: MessageEvent) -> None:
        return None

    async def on_processing_complete(self, event: MessageEvent, outcome: ProcessingOutcome) -> None:
        return None

    # kimenő
    def format_message(self, content: str) -> str:
        return content

    @staticmethod
    def truncate_message(content: str, max_length: int = 4096,
                         len_fn: Optional[Callable[[str], int]] = None) -> list[str]:
        from atvett.hermes_agent.gateway.platforms.base_chunking import chunk_markdown_message
        return chunk_markdown_message(content, max_length, len_fn)

    async def send(self, chat_id: str, content: str, reply_to: Optional[str] = None,
                   metadata: Optional[dict[str, Any]] = None) -> SendResult:
        raise NotImplementedError

    async def send_typing(self, chat_id: str, metadata=None) -> None:
        return None

    async def stop_typing(self, chat_id: str) -> None:
        return None

    async def emit_warning(self, chat_id: str, text: str, *_a, **_k) -> Optional[SendResult]:
        return await self.send(chat_id, text)

    def warning_text(self, visible: str, hidden: Optional[str] = "", **_k) -> Optional[str]:
        return visible

    async def _media_nem(self, *_a, **_k) -> SendResult:
        return SendResult(success=False, error="a Bridge csatornáin média-küldés nincs bekötve")

    send_image = send_image_file = send_document = send_voice = send_video = send_animation = _media_nem

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": chat_id, "type": "dm", "chat_id": chat_id}
