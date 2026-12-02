# Forrás: hermes-agent AGENTS.md („python scripts/check caps this file at 12k chars and every root-to-area chain at 30k”) @ 90f5ed2 (MIT) — a plafonok a Bridge méretére szabva, és a mi szabályunk: minden invariáns mellett a valós eset.
"""AZ AGENTS.md-REND őre (2026-12-02, Hermes 4. hullám).

A gyökér `AGENTS.md` elosztó, a területek saját fájlt kapnak. A plafon azért kell, mert ezt minden ügynök minden
munkamenet elején olvassa (a CLAUDE.md `@AGENTS.md`-vel be is tölti): ami ide kerül, az minden körben pénz és
figyelem. És minden invariáns mellett ott a valós hiba, amit őriz — e nélkül a szabály hit, nem tapasztalat.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

GYOKER = Path(__file__).resolve().parents[1]
GYOKER_MAX = 12_000
TERULET_MAX = 8_000
LANC_MAX = 20_000
#: ahol más projekt saját AGENTS.md-je állhat (átvett fa), azt nem a mi rendünk méri
KIZART = ("atvett/hermes_agent/", "atvett/openjarvis/", "atvett/calling_agent_toolkit/", ".claude/", "recon/",
          ".venv/", "node_modules/")
#: a házi szabály-blokk (a Kommandant, 2026-09-24) — a CLAUDE.md elején, ÉRINTETLENÜL
HAZI_SZABALY_SHA256 = "5aa634196335a105ab4ef3c0a84b787127941970cc97959c263e8a20c1ea6919"


def _sajat_agents() -> list[Path]:
    return sorted(p for p in GYOKER.rglob("AGENTS.md")
                  if not any(str(p.relative_to(GYOKER)).startswith(k) for k in KIZART))


def _teruletek() -> list[Path]:
    return [p for p in _sajat_agents() if p != GYOKER / "AGENTS.md"]


def test_a_gyoker_es_a_teruletek_a_plafon_alatt():
    gyoker = (GYOKER / "AGENTS.md").read_text(encoding="utf-8")
    assert len(gyoker) <= GYOKER_MAX, f"a gyökér AGENTS.md {len(gyoker)} karakter (plafon {GYOKER_MAX}) — a hosszú " \
                                      "leírás a modul docstringjébe vagy a területi fájlba megy"
    for p in _teruletek():
        t = p.read_text(encoding="utf-8")
        nev = p.relative_to(GYOKER)
        assert len(t) <= TERULET_MAX, f"{nev}: {len(t)} karakter (plafon {TERULET_MAX})"
        assert len(gyoker) + len(t) <= LANC_MAX, f"gyökér + {nev}: {len(gyoker) + len(t)} (plafon {LANC_MAX})"


def test_minden_teruleti_fajl_a_gyoker_tablajaban():
    gyoker = (GYOKER / "AGENTS.md").read_text(encoding="utf-8")
    teruletek = _teruletek()
    assert {str(p.relative_to(GYOKER)) for p in teruletek} >= {"feldwebel/AGENTS.md", "faber_felho/AGENTS.md",
                                                                 "plugins/AGENTS.md", "tests/AGENTS.md"}
    for p in teruletek:
        assert f"`{p.relative_to(GYOKER).as_posix()}`" in gyoker, f"{p.relative_to(GYOKER)} nincs a gyökér táblájában"
    for hivatkozott in re.findall(r"`([\w/]+/AGENTS\.md)`", gyoker):
        assert (GYOKER / hivatkozott).exists(), f"a gyökér nem létező fájlra mutat: {hivatkozott}"


def _invarians_pontok(szoveg: str) -> list[str]:
    """Az „Invariáns” című szakaszok felsorolás-pontjai (a folytatósorokkal együtt)."""
    pontok, bent, aktualis = [], False, None
    for sor in szoveg.splitlines():
        if sor.startswith("#"):
            if aktualis:
                pontok.append(aktualis)
                aktualis = None
            bent = "invariáns" in sor.lower()
            continue
        if not bent:
            continue
        if sor.startswith("- "):
            if aktualis:
                pontok.append(aktualis)
            aktualis = sor
        elif aktualis is not None and sor.startswith("  "):
            aktualis += " " + sor.strip()
        elif aktualis is not None and not sor.strip():
            pontok.append(aktualis)
            aktualis = None
    if aktualis:
        pontok.append(aktualis)
    return pontok


@pytest.mark.parametrize("fajl", [p.relative_to(GYOKER).as_posix() for p in _sajat_agents()])
def test_minden_invarians_mellett_a_valos_eset(fajl):
    pontok = _invarians_pontok((GYOKER / fajl).read_text(encoding="utf-8"))
    assert pontok, f"{fajl}: nincs „Invariánsok” szakasz"
    for p in pontok:
        assert "*Eset:*" in p, f"{fajl}: invariáns valós eset nélkül: {p[:120]}"


def test_a_sajat_alapelveink_elol_a_gyokerben():
    gyoker = (GYOKER / "AGENTS.md").read_text(encoding="utf-8")
    assert gyoker.index("## A mi alapelveink") < gyoker.index("## Invariánsok") < gyoker.index("## Területek")
    for elv in ("Feladatorientált", "Kínai modell", "A mi kapunk felül", "Előbb adat", "minőségből"):
        assert elv in gyoker, elv


def test_a_claude_md_hazi_szabalya_erintetlen_es_az_agents_md_re_mutat():
    claude = (GYOKER / "CLAUDE.md").read_text(encoding="utf-8")
    blokk = claude.split("## Fejlesztői rend: AGENTS.md")[0]
    assert "## ⛔ HÁZI SZABÁLY: NINCS SQLite-alapú megoldás — ÁLTALÁNOS (Kommandant, 2026-09-24)" in blokk
    assert "Adattárolásra **Postgres** az alap." in blokk
    assert hashlib.sha256(blokk.encode("utf-8")).hexdigest() == HAZI_SZABALY_SHA256, (
        "a CLAUDE.md házi szabály-blokkja megváltozott — ez a Kommandant szabálya, csak az ő kérésére írható át")
    assert "\n@AGENTS.md" in claude and claude.index("HÁZI SZABÁLY") < claude.index("@AGENTS.md")


def test_a_faber_felho_agents_md_az_alkotmanyt_es_a_ket_kaput_hordozza():
    t = (GYOKER / "faber_felho" / "AGENTS.md").read_text(encoding="utf-8")
    for resz in ("## Az alkotmány", "## A két kapu", "Első kapu", "Második kapu", "Gomb nélküli élesítés nincs",
                 "padlo.faber_kerelem_leletek", "hasznalat.faber_hasznalat"):
        assert resz in t, resz
