# Forrás: hermes-agent approval/provenance.py @ 90f5ed2 (MIT) — a szerkezet és a három függvény a Hermesé; a hatókörök (scope) és a mondatok magyarul, a Bridge automatikus útjaira bővítve.
"""Why a flagged command ran without a prompt.

Hermes: "When a prior user decision (a ``command_allowlist`` entry, an 'always' approval, or an earlier approval in
this session) covers every finding in a dangerous command, the guard still approves silently; these helpers attach
that provenance to the guard result and turn it into the terminal tool's ``approval`` note, so the run is explained
instead of looking like a bypass. Provenance never decides anything: callers build it only after the approval check
passed."

A Bridge-ben a kérdés nélküli futás okai mások (nincs állandó engedélylista, nincs munkameneti jóváhagyás):
  * `tiszta` — a padló és a jelölők semmit nem találtak;
  * `zarka`  — jelölés volt, de az őr-modell ki van kapcsolva: a futás határa a zárka (hálózat nélkül);
  * `or_modell` — jelölés volt, az őr-modell (Claude) jóváhagyta;
  * `tervezet` — a bizalmi kapu belső munkaterméknek (`tervezet`) ítélte: kifelé nem hat;
  * `kommandant` — a Kommandant kifejezett jóváhagyása (a bizalmi kapu `kuld` útja).
A Hermes eredeti hatókörei (`allowlist`, `permanent`, `session`) megmaradnak, ha egy későbbi engedélylista kellene.
"""


def preapproved_result(findings: list[tuple[str, str]], scope_of) -> dict:
    """Approved guard result for *findings* ``[(pattern_key, description)]`` that are all already
    approved; ``scope_of(key)`` labels each one."""
    return {
        "approved": True,
        "message": None,
        "pre_approved": [{"description": text, "scope": scope_of(key)} for key, text in findings],
    }


def allowlisted_result(rule: str, description: str) -> dict:
    """Approved guard result for a flagged command waved through by a ``command_allowlist`` entry."""
    return {
        "approved": True,
        "message": None,
        "pre_approved": [{"description": description, "scope": "allowlist", "rule": rule}],
    }


_SCOPE_PHRASES = {
    "allowlist": "a(z) `{rule}` engedélylista-bejegyzés",
    "permanent": "a felhasználó korábban mentett „mindig” jóváhagyása",
    "session": "a felhasználó ebben a munkamenetben adott jóváhagyása",
    # Bridge
    "tiszta": "a padló és a jelölők nem találtak tiltott vagy kockázatos mintát",
    "zarka": "az őr-modell ki van kapcsolva ({rule}); a futás határa a zárka (hálózat nélkül, titok nélkül)",
    "or_modell": "az őr-modell (Claude) jóváhagyta",
    "tervezet": "a bizalmi kapu belső munkaterméknek (tervezet) ítélte: kifelé nem hat",
    "kommandant": "a Kommandant kifejezett jóváhagyása",
}


def preapproval_note(entries: list[dict]) -> str:
    """One-sentence ``approval`` note for a guard result's ``pre_approved`` entries."""
    flagged = "; ".join(entry["description"] for entry in entries)
    reasons = []
    for entry in entries:
        phrase = _SCOPE_PHRASES[entry["scope"]].format(rule=entry.get("rule", ""))
        if len(entries) > 1:
            phrase = f"{entry['description']}: {phrase}"
        if phrase not in reasons:
            reasons.append(phrase)
    return f"Kérdés nélkül futott ({flagged}), mert: {'; '.join(reasons)}."
