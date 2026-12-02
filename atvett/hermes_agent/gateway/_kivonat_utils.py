# Forrás: hermes-agent utils/env.py @ 90f5ed2 (MIT) — kivonat: az igaz-érték halmaz és az átalakító szó szerint
"""KIVONAT (a csatorna_masolo.py generálja — kézzel ne szerkeszd)."""
from __future__ import annotations

from typing import Any


TRUTHY_STRINGS = frozenset({"1", "true", "yes", "on"})


def is_truthy_value(value: Any, default: bool = False) -> bool:
    """Coerce bool-ish values using the project's shared truthy string set."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in TRUTHY_STRINGS
    return bool(value)
