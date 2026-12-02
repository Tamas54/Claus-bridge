# Forrás: hermes-agent cron/blueprint_catalog.py @ 90f5ed2 (MIT) — a logika szó szerint; a CATALOG a Bridge világára fordítva a tervrajz.py-ban él, a plugin-, perjeles-parancs- és deeplink-renderelő kimaradt.
"""Automation Blueprints — one slot-schema definition per automation that every surface renders
natively: dashboard form (``blueprint_form_schema``), agent seed prompt. ``fill_blueprint`` validates
values into job-spec kwargs — there is no second job engine. Users never type raw cron:
``schedule_template`` fixes the recurrence; only human parts (time, weekdays) are slots.

Bridge-átvétel (2026-12-02): a katalógus (CATALOG) itt ÜRES — a Bridge saját, magyar katalógusa a
``tervrajz.py``-ban van, és a ``catalog`` paraméteren át jut ide. Kimaradt: ``blueprint_plugins`` (nincs
pluginrendszerünk), ``blueprint_slash_command`` (nincs /parancs — a Kommandant szóban mondja),
``blueprint_deeplink`` (hermes:// séma). A kitöltés, az ellenőrzés és az ütemezés-feloldás változatlan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

__all__ = [
    "CATALOG",
    "WEEKDAY_PRESETS",
    "AutomationBlueprint",
    "BlueprintFillError",
    "BlueprintSlot",
    "blueprint_form_schema",
    "blueprint_prefill",
    "fill_blueprint",
    "get_blueprint",
    "list_blueprints",
]


class BlueprintFillError(ValueError):
    """Raised when supplied slot values fail validation."""


# Slot types the renderers understand.
_SLOT_TYPES = frozenset({"time", "enum", "text", "weekdays"})

# Named weekday recurrences -> cron day-of-week field.
WEEKDAY_PRESETS: dict[str, str] = {
    "everyday": "*",
    "weekdays": "1-5",
    "weekends": "0,6",
}


@dataclass(frozen=True)
class BlueprintSlot:
    """A single fillable field on a blueprint."""

    name: str
    type: str
    label: str
    default: Any = None
    options: tuple = ()       # for type="enum": allowed values
    optional: bool = False
    help: str = ""
    # When False, ``options`` are suggestions rather than a closed set — any value is accepted (e.g.
    # the deliver slot, where the real set of valid platforms depends on the user's configured
    # gateways and is validated downstream by the cron scheduler).
    strict: bool = True

    def __post_init__(self) -> None:
        if self.type not in _SLOT_TYPES:
            raise ValueError(f"unknown slot type {self.type!r} (slot {self.name})")


@dataclass(frozen=True)
class AutomationBlueprint:
    """A parameterized automation blueprint."""

    key: str
    title: str
    description: str
    category: str
    # Cron expression with ``{slot}`` placeholders, e.g. "{minute} {hour} * * {dow}".
    # Placeholders are filled from resolved slot values (time -> minute/hour,
    # weekdays -> dow). A literal cron string with no placeholders = fixed schedule.
    schedule_template: str
    # Seed instruction for the agent / the cron job prompt; may contain {slot}s.
    prompt_template: str
    slots: list[BlueprintSlot] = field(default_factory=list)
    deliver_default: str = "origin"
    skills: tuple = ()        # skills the job loads before running
    tags: tuple = ()
    # Registering plugin for a ``ctx.register_automation_blueprint`` entry (key ``<plugin>:<key>``);
    # empty for the in-repo catalog.
    plugin: str = ""


# A Bridge katalógusa a tervrajz.py-ban (KATALOGUS); itt üres, hogy a modul magában is betölthető legyen.
CATALOG: list[AutomationBlueprint] = []


def list_blueprints(catalog: Optional[list[AutomationBlueprint]] = None) -> list[AutomationBlueprint]:
    """The catalog every surface lists."""
    return list(CATALOG if catalog is None else catalog)


def get_blueprint(key: str, catalog: Optional[list[AutomationBlueprint]] = None) -> Optional[AutomationBlueprint]:
    """Look up a blueprint by key."""
    return next((b for b in list_blueprints(catalog) if b.key == key), None)


def _slot(
    blueprint: AutomationBlueprint, *names: str, type: Optional[str] = None
) -> Optional[BlueprintSlot]:
    """First slot matching any of *names* (or *type*), else None."""
    return next((s for s in blueprint.slots if s.name in names or (type and s.type == type)), None)


def _slot_default(blueprint: AutomationBlueprint, *names: str) -> Any:
    slot = _slot(blueprint, *names)
    return slot.default if slot else None


# --- Renderers --------------------------------------------------------------------------------

def blueprint_form_schema(blueprint: AutomationBlueprint) -> dict[str, Any]:
    """Emit the JSON a form renderer (dashboard / GUI) needs for this blueprint."""
    return {
        "key": blueprint.key,
        "title": blueprint.title,
        "description": blueprint.description,
        "category": blueprint.category,
        "tags": list(blueprint.tags),
        "fields": [
            {
                "name": s.name,
                "type": s.type,
                "label": s.label,
                "default": s.default,
                "options": list(s.options),
                "optional": s.optional,
                "strict": s.strict,
                "help": s.help,
            }
            for s in blueprint.slots
        ],
    }


# --- Fill + validate + translate to a create_job spec -----------------------------------------

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_DAY_TO_DOW = {
    "sunday": "0", "monday": "1", "tuesday": "2", "wednesday": "3",
    "thursday": "4", "friday": "5", "saturday": "6",
}


def _resolve_schedule(blueprint: AutomationBlueprint, values: dict[str, Any]) -> str:
    """Fill the schedule_template placeholders from resolved slot values."""
    sched = blueprint.schedule_template

    # A free-text `schedule` slot passes through verbatim (full flexibility).
    if values.get("schedule"):
        return str(values["schedule"])

    repl: dict[str, str] = {}

    if "{minute}" in sched or "{hour}" in sched:
        time_val = values.get("time")
        if not time_val:
            raise BlueprintFillError("a time is required")
        m = _TIME_RE.match(str(time_val).strip())
        if not m:
            raise BlueprintFillError(f"invalid time {time_val!r} — use HH:MM (24h)")
        repl["hour"] = str(int(m.group(1)))
        repl["minute"] = str(int(m.group(2)))

    if "{dow}" in sched:
        if "recurrence" in values:
            preset = str(values.get("recurrence", "everyday")).lower()
            if preset not in WEEKDAY_PRESETS:
                raise BlueprintFillError(
                    f"unknown recurrence {preset!r} — one of {', '.join(WEEKDAY_PRESETS)}"
                )
            repl["dow"] = WEEKDAY_PRESETS[preset]
        elif "day" in values:
            day = str(values.get("day", "")).lower()
            if day not in _DAY_TO_DOW:
                raise BlueprintFillError(f"unknown day {day!r}")
            repl["dow"] = _DAY_TO_DOW[day]
        else:
            repl["dow"] = "*"

    if "{interval_min}" in sched:
        iv = str(values.get("interval_min", "")).strip()
        if not iv.isdigit() or int(iv) <= 0:
            raise BlueprintFillError(f"invalid interval {iv!r} — minutes as a positive integer")
        repl["interval_min"] = iv

    # Remaining {slot} placeholders are filled verbatim from validated enum/text slot values (enum
    # options were already checked in fill_blueprint, so they are safe to interpolate).
    for name in re.findall(r"\{(\w+)\}", sched):
        if name not in repl and name in values:
            repl[name] = str(values[name])

    try:
        return sched.format(**repl)
    except KeyError as e:  # pragma: no cover - template/slot mismatch is a dev error
        raise BlueprintFillError(f"schedule template missing value for {e}") from e


def fill_blueprint(
    blueprint: AutomationBlueprint, values: dict[str, Any], *,
    origin: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Validate ``values`` and return job-spec kwargs.

    Missing required slots raise BlueprintFillError naming the slot (forms show field errors, the
    agent knows what to ask). Unknown slot names are rejected (a typo'd ``tiem=07:15`` must not
    silently create a job with the default time). Strict enums are checked against their options.
    """
    known = {s.name for s in blueprint.slots}
    unknown = sorted(set(values) - known)
    if unknown:
        raise BlueprintFillError(
            f"unknown slot{'s' if len(unknown) > 1 else ''}: "
            f"{', '.join(unknown)} — valid: {', '.join(s.name for s in blueprint.slots)}"
        )
    resolved: dict[str, Any] = {}
    for s in blueprint.slots:
        raw = values.get(s.name, s.default)
        if raw in (None, ""):
            if s.optional:
                continue
            raise BlueprintFillError(f"missing required value: {s.name} ({s.label})")
        if s.type == "enum" and s.strict and s.options and str(raw) not in {str(o) for o in s.options}:
            raise BlueprintFillError(
                f"{s.name}={raw!r} not allowed — one of {', '.join(map(str, s.options))}"
            )
        resolved[s.name] = raw

    schedule = _resolve_schedule(blueprint, resolved)

    try:
        prompt = blueprint.prompt_template.format(**resolved)
    except KeyError as e:
        raise BlueprintFillError(f"blueprint prompt missing value for {e}") from e

    spec: dict[str, Any] = {
        "prompt": prompt,
        "schedule": schedule,
        "name": blueprint.title,
        "deliver": resolved.get("deliver", blueprint.deliver_default),
    }
    if blueprint.skills:
        spec["skills"] = list(blueprint.skills)
    if origin is not None:
        spec["origin"] = origin
    return spec


def blueprint_prefill(blueprint: AutomationBlueprint) -> Optional[dict[str, Any]]:
    """The create-job spec the blueprint fills with every slot at its default, or None when a
    required slot has none. A form that edits a routine's own fields (name, instruction, schedule,
    delivery) starts from this and creates through the ordinary job path, skills included."""
    try:
        return fill_blueprint(blueprint, {})
    except BlueprintFillError:
        return None
