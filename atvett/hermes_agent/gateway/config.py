# Forrás: hermes-agent gateway/config.py @ 90f5ed2 (MIT) — pótlás: csak a `Platform` és a `PlatformConfig` felülete (a YAML/env-betöltő a Bridge-é: csatorna_hermes.py)
"""A Hermes `Platform` (enum, dinamikus tagokkal) és `PlatformConfig` (adatosztály) kis pótlása.

A `Platform` itt `str`-alapú: `Platform("ntfy")` és `Platform.SIGNAL` egyaránt működik, `.value` a név — az upstream
illesztők ezt a két formát használják. A `PlatformConfig` mezői az upstreaméi (a csatornák által olvasottak)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


class Platform(str):
    def __new__(cls, ertek):
        return str.__new__(cls, str(getattr(ertek, "value", ertek)).strip().lower())

    @property
    def value(self) -> str:
        return str(self)

    def __repr__(self) -> str:
        return f"Platform.{str(self).upper()}"


for _nev in ("LOCAL", "SIGNAL", "SMS", "EMAIL", "WHATSAPP", "WHATSAPP_CLOUD", "MATTERMOST", "IRC", "NTFY", "LINE",
             "BLUEBUBBLES", "TEAMS", "DISCORD", "SLACK", "MATRIX", "TELEGRAM", "GOOGLE_CHAT"):
    setattr(Platform, _nev, Platform(_nev.lower()))


@dataclass
class HomeChannel:
    platform: Any = None
    chat_id: str = ""
    name: str = "Home"


@dataclass
class PlatformConfig:
    enabled: bool = True
    token: Optional[str] = None
    api_key: Optional[str] = None
    home_channel: Optional[HomeChannel] = None
    reply_to_mode: str = "first"
    gateway_restart_notification: bool = False
    typing_indicator: bool = True
    typing_status_text: Optional[str] = None
    channel_overrides: dict = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
