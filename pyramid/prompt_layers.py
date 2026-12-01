"""Prompt layer loaders — globál szabályok, lencse-personák, synthesis-szerep, polishing.

A `prompts/` mappa a `pyramid/` modul mellett él (NEM bele) — moduláris,
fájlonként verziószámozható (későbbi lépésekben). A loader-helperek
behelyettesítik a `{{output_language}}` és más placeholdereket runtime-on.

A `bridge_vision_2026-05-10.md` 6-lépéses ütemtervéből:
- Lépés 1 (most): `load_global_rules`
- Lépés 2 (következő): `load_synthesis_role`
- Lépés 4 (későbbi): `load_lens_persona`
- Lépés 3 (polishing): a `vertical_plugins/__init__.py` `load_polishing_prompt`-ja
  marad (átfedés-mentes)
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

_PROMPTS_DIR = Path(__file__).parent.parent / "prompts"

_VALID_LANGUAGES = {"hu", "en", "de", "zh"}


def load_global_rules(output_language: str = "hu") -> str:
    """Load `prompts/global_rules.md` with `{{output_language}}` substitution.

    Returns empty string if the file doesn't exist (backwards-compat: a Bridge
    instance without the prompts/ folder runs unaffected).
    """
    if output_language not in _VALID_LANGUAGES:
        # Fail safe — fall back to default rather than raise
        output_language = "hu"
    path = _PROMPTS_DIR / "global_rules.md"
    if not path.is_file():
        return ""
    template = path.read_text(encoding="utf-8")
    szoveg = template.replace("{{output_language}}", output_language).strip()
    szabaly = load_ajanlasi_szabaly()
    return f"{szoveg}\n\n---\n\n{szabaly}" if szabaly else szoveg


# AJÁNLÁSI SZABÁLY (a Kommandant, 2026-12-01; web-Claus fogalmazványa, #3138 + #3139): minden ügynök így adjon
# javaslatot, ajánlást, választást vagy tervet. EGY forrás (`prompts/ajanlasi_szabaly.md`), és mindenki ezt kapja a
# stabil, cache-elt előtagjában: a globál szabályokkal a Kimi, DeepSeek, GLM, az ai_task, a receptek és a cron
# (`load_global_rules`), a Feldwebel magjával a Feldwebel, a Leutnant és a Coordinator
# (`feldwebel.responder.SYSTEM_PROMPT_TEMPLATE`), a saját magjukban a feladat-ügynökök (`feladat_ugynok.MAG`) és a
# Nachtschicht (`nachtschicht.dolgozik`). Az ok: a #26-os ügynök 17 M Ft-os portfóliója az adómentes állampapír alatt
# teljesítő, hozamadat nélküli alapokat is javasolt, bruttó, nominális hozammal. Kapcsolódó memória:
# feedback_ajanlasi_szabaly.
@functools.lru_cache(maxsize=1)
def load_ajanlasi_szabaly() -> str:
    """`prompts/ajanlasi_szabaly.md` szövege; "" ha a fájl hiányzik (a hívó akkor nélküle megy)."""
    path = _PROMPTS_DIR / "ajanlasi_szabaly.md"
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def ajanlasi_ellenorzo() -> list[str]:
    """A szabály hét pontjának címe ellenőrzőlistának (egy kimenet-kapu ugyanebből a forrásból ellenőrizhet):
    ["Cél először.", "Azt számold, ami a felhasználónál marad.", …]."""
    return re.findall(r"^\d\.\s+([^.]+\.)", load_ajanlasi_szabaly(), flags=re.M)


def prepend_global_rules(system_prompt: str, output_language: str = "hu") -> str:
    """Prepend `prompts/global_rules.md` to a system prompt.

    Convenience wrapper — every sub-agent-call site can call this with no
    boilerplate. Returns the original prompt unchanged if the rules file
    is missing (graceful no-op for backwards-compat).
    """
    rules = load_global_rules(output_language)
    if not rules:
        return system_prompt or ""
    return rules + "\n\n" + (system_prompt or "")
