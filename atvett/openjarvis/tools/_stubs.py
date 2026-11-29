"""Pótlás: az eredeti `tools/_stubs.py`-ból csak a `ToolSpec` (szó szerint az upstreamből, Apache-2.0) — a többi az
OpenJarvis eszközfuttatója, amit a Bridge nem használ (a Bridge-ben a Feldwebel végrehajtója hív)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass(slots=True)
class ToolSpec:
    """Declarative description of a tool's interface and characteristics."""

    name: str
    description: str
    parameters: Dict[str, Any] = field(default_factory=dict)
    category: str = ""
    cost_estimate: float = 0.0
    latency_estimate: float = 0.0
    requires_confirmation: bool = False
    timeout_seconds: float = 30.0
    required_capabilities: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
