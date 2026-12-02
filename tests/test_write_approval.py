# Forrás: hermes-agent tests/tools/test_write_approval.py @ 90f5ed2 (MIT) — a CLI-parancsok (/memory pending) és a config.yaml helyett a Bridge kapcsolója és a kabin döntése; a skill-diff a h1-skill által adott olvasóval.
"""12-02 — ÍRÁS-JÓVÁHAGYÁS (atvett/hermes_agent/approval/write_approval.py): alapból KI (a Kommandant döntése), a
`torles` mód a Hermes háttér-törlés kapuja, a `be` mód a write_approval: true; a függő tár Postgresben (itt memória)."""
import json

import pytest

import memoria_mag as M
from atvett.hermes_agent.approval import write_approval as wa
from atvett.hermes_agent.tools.memory_tool import apply_memory_pending, memory_tool

_KEPT = "Deploys via make ship from main only"
_REVIEWED = "Staging DB: pg-staging-2 (creds in vault 'stg')"


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    monkeypatch.delenv("MEMORIA_IRAS_JOVAHAGYAS", raising=False)
    monkeypatch.delenv("SKILL_IRAS_JOVAHAGYAS", raising=False)
    wa.fuggo_tar_beallit(wa.MemFuggo())
    yield
    wa.fuggo_tar_beallit(None)


def _store(forras="feldwebel"):
    return M.uj_tar(ember="kommandant", ugynok="feldwebel", ki="teszt", forras=forras, t=M.MemTar())


def test_a_mod_alapbol_ki_es_a_kapcsolo_ertekei(monkeypatch):
    assert wa.mod(wa.MEMORY) == "ki" and wa.mod(wa.SKILLS) == "ki" and not wa.write_approval_enabled(wa.MEMORY)
    for nyers, mod in (("be", "be"), ("TORLES", "torles"), ("on", "be"), ("true", "be"), ("off", "ki"),
                       ("valami", "ki")):
        monkeypatch.setenv("MEMORIA_IRAS_JOVAHAGYAS", nyers)
        assert wa.mod(wa.MEMORY) == mod, nyers
    assert wa.mod("ismeretlen") == "ki"


def test_kapu_dontesek(monkeypatch):
    assert wa.evaluate_gate(wa.MEMORY, origin="tanulokor", destructive=True).allow
    monkeypatch.setenv("MEMORIA_IRAS_JOVAHAGYAS", "torles")
    assert wa.evaluate_gate(wa.MEMORY, origin="tanulokor", destructive=False).allow
    d = wa.evaluate_gate(wa.MEMORY, origin="tanulokor", destructive=True)
    assert d.stage and d.background and "MEMORIA_IRAS_JOVAHAGYAS=torles" in d.message
    assert wa.evaluate_gate(wa.MEMORY, origin="feldwebel", destructive=True).allow
    monkeypatch.setenv("MEMORIA_IRAS_JOVAHAGYAS", "be")
    assert wa.evaluate_gate(wa.MEMORY, origin="feldwebel").stage
    assert wa.evaluate_gate(wa.MEMORY, origin="kommandant").allow          # a Kommandant keze soha nem függ
    monkeypatch.setenv("SKILL_IRAS_JOVAHAGYAS", "be")
    tok = wa.set_current_write_origin("tanulokor")
    try:
        assert wa.current_origin() == "tanulokor" and wa.evaluate_gate(wa.SKILLS).stage
    finally:
        wa.reset_current_write_origin(tok)
    assert wa.current_origin() == "foreground"


def test_a_fuggo_tar_megorzi_a_tortenetet():
    r = wa.stage_write(wa.MEMORY, {"action": "add", "target": "memory", "content": "x"}, summary="s", origin="t")
    assert wa.pending_count(wa.MEMORY) == 1 and wa.get_pending(wa.MEMORY, r["id"])["payload"]["content"] == "x"
    assert wa.discard_pending(wa.MEMORY, r["id"]) and not wa.discard_pending(wa.MEMORY, r["id"])
    assert wa.pending_count(wa.MEMORY) == 0
    assert wa.get_pending(wa.MEMORY, r["id"])["allapot"] == "elvetve"            # nem törlődik, jelölve marad
    assert wa.get_pending(wa.SKILLS, r["id"]) is None


def _review_stages_remove(shape, monkeypatch):
    monkeypatch.setenv("MEMORIA_IRAS_JOVAHAGYAS", "torles")
    store = _store()
    for entry in (_KEPT, _REVIEWED):
        assert store.add("memory", entry)["success"]
    op = {"action": "remove", "old_text": "Staging DB"}
    kwargs = op if shape == "single" else {"operations": [op, {"action": "add", "content": "Deploys via make ship"}]}
    store.forras = "tanulokor"
    staged = json.loads(memory_tool(target="memory", store=store, **kwargs))
    assert staged["staged"] is True, staged
    store.forras = "feldwebel"
    return store, staged["pending_id"]


@pytest.mark.parametrize("shape", ["single", "batch"])
def test_approve_refuses_staged_remove_whose_entry_changed(shape, monkeypatch):
    """Approval must apply to exactly the entry the approver reviewed: a newer entry written in place is not hit."""
    store, pid = _review_stages_remove(shape, monkeypatch)
    newer = "Staging DB: pg-staging-3 (migrated 2026-09-20, creds in vault 'stg')"
    assert json.loads(memory_tool(action="patch", old_text=_REVIEWED, content=newer, store=store))["success"]
    payload = wa.get_pending(wa.MEMORY, pid)["payload"]
    out = apply_memory_pending({k: v for k, v in payload.items() if k != "_hely"}, store)
    assert out["success"] is False and "changed since it was staged" in out["error"]
    assert store.tar.olvas("memory", "feldwebel")[0] == [_KEPT, newer]


def test_approve_refuses_unpinned_legacy_remove(monkeypatch):
    store, pid = _review_stages_remove("single", monkeypatch)
    payload = dict(wa.get_pending(wa.MEMORY, pid)["payload"])
    payload.pop("matched_entry", None)
    payload.pop("_hely", None)
    out = apply_memory_pending(payload, store)
    assert out["success"] is False and "predates entry pinning" in out["error"]
    assert _REVIEWED in store.tar.olvas("memory", "feldwebel")[0]


def test_memory_invalid_params_rejected_before_staging(monkeypatch):
    monkeypatch.setenv("MEMORIA_IRAS_JOVAHAGYAS", "be")
    r = json.loads(memory_tool("add", "memory", None, store=_store()))
    assert r["success"] is False and wa.pending_count("memory") == 0


# ── skill-segédek (a h1-skill hívja; a skill fájljait ő olvassa) ──────────────────────────────────────────────────

SKILL = "---\nname: riport\ndescription: Heti riport a Kommandantnak\n---\n# Lépések\n1. adat\n2. ábra\n"


def test_skill_gist_es_diff():
    assert wa.skill_gist("create", "riport", content=SKILL) == "create 'riport' — Heti riport a Kommandantnak (" \
                                                               f"{len(SKILL)} chars)"
    assert wa.skill_gist("patch", "riport", old_string="1. adat", new_string="1. adat\n1b. forrás") == \
        "patch 'riport' SKILL.md (+2/-1 lines)"
    assert wa.skill_gist("delete", "riport") == "delete skill 'riport'"
    olvaso = {("riport", "SKILL.md"): SKILL}.get
    rec = {"payload": {"action": "patch", "name": "riport", "old_string": "2. ábra", "new_string": "2. táblázat"}}
    d = wa.skill_pending_diff(rec, alap_olvaso=lambda n, f: olvaso((n, f)))
    assert "-2. ábra" in d and "+2. táblázat" in d
    rossz = {"payload": {"action": "patch", "name": "riport", "old_string": "nincs ilyen", "new_string": "x"}}
    assert wa.skill_pending_diff(rossz, alap_olvaso=lambda n, f: olvaso((n, f))).startswith("(patch would fail:")
    koteg = {"payload": {"action": "batch", "operations": [
        {"action": "create", "name": "uj", "content": SKILL},
        {"action": "patch", "name": "uj", "old_string": "1. adat", "new_string": "1. friss adat"}]}}
    d = wa.skill_pending_diff(koteg)
    assert "## op 1/2: create 'uj'" in d and "+1. friss adat" in d          # a 2. a köteg 1. lépéséhez képest
