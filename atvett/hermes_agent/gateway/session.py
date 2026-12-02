# Forrás: hermes-agent gateway/session.py @ 90f5ed2 (MIT) — pótlás: csak a `SessionSource` mezői (az ülés-tár, a profil-útválasztás és az identitás a Bridge-é)
"""A bejövő üzenet forrása (honnan jött, ki küldte) — az upstream `SessionSource` mezőivel, viselkedés nélkül."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class SessionSource:
    platform: Any
    chat_id: str
    chat_name: Optional[str] = None
    chat_type: str = "dm"
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    thread_id: Optional[str] = None
    chat_topic: Optional[str] = None
    user_id_alt: Optional[str] = None
    chat_id_alt: Optional[str] = None
    is_bot: bool = False
    scope_id: Optional[str] = None
    guild_id: Optional[str] = None
    parent_chat_id: Optional[str] = None
    message_id: Optional[str] = None
    role_authorized: bool = False
    profile: Optional[str] = None
    profile_route_rejected: bool = field(default=False, repr=False, compare=False)
    auto_thread_created: bool = False
    auto_thread_initial_name: Optional[str] = None
    prospective_thread_id: Optional[str] = None
    shared_session: bool = False
    delivered_via_upstream_relay: bool = False
    detached_route: Optional[str] = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.scope_id is None and self.guild_id is not None:
            self.scope_id = self.guild_id
        elif self.scope_id is not None:
            self.guild_id = self.scope_id
