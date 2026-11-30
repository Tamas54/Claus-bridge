"""12-01: a Feldwebel (és a Leutnant, ugyanazon a gépezeten) KÜLÖN feladatot adhat a három rizsrakétának, egyszerre;
és a rizsrakéták `web_fetch`-e is a fetch-láncon megy (Lightpanda → brave-mcp → Engine, PDF, YouTube)."""
import asyncio
import json

import pytest

import server
from feldwebel import responder


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def hivasok(monkeypatch):
    kapott = []

    async def fake_ai_task(**kw):
        kapott.append(kw)
        return json.dumps({"task_id": 7, "status": "started"})

    async def atadas(name, args, result_json, kor):
        return result_json

    monkeypatch.setattr(responder._coordinator, "atadas_utana", atadas)

    class Ctx:
        capture_state = {"_ai_task_func": fake_ai_task}
    return kapott, Ctx()


def test_kulon_feladat_agentenkent(hivasok):
    kapott, ctx = hivasok
    _run(responder._execute_tool_nyers("ai_task", {
        "title": "Forint", "description": "a forint mai gyengülése",
        "agent_tasks": {"kimi": "gyűjtsd a forrásokat", "glm5": "írd meg a táblázatot"}}, ctx))
    assert len(kapott) == 1
    at = json.loads(kapott[0]["agent_tasks"])
    assert set(at) == {"kimi", "glm5"}, "csak a megnevezettek dolgoznak"
    assert "A TE FELADATOD: gyűjtsd a forrásokat" in at["kimi"]["prompt"]
    assert "A TE FELADATOD: írd meg a táblázatot" in at["glm5"]["prompt"]
    # a dispatch-módban az agent csak a saját promptját látja: a közös cél benne kell legyen
    assert all("KÖZÖS CÉL: a forint mai gyengülése" in v["prompt"] for v in at.values())
    assert all("Mai dátum" in v["prompt"] for v in at.values())


def test_json_szovegkent_is_jo(hivasok):
    kapott, ctx = hivasok
    _run(responder._execute_tool_nyers("ai_task", {
        "title": "t", "description": "d", "agent_tasks": json.dumps({"deepseek": "x"})}, ctx))
    assert set(json.loads(kapott[0]["agent_tasks"])) == {"deepseek"}


def test_broadcast_valtozatlan(hivasok):
    kapott, ctx = hivasok
    _run(responder._execute_tool_nyers("ai_task", {"title": "t", "description": "d"}, ctx))
    assert "agent_tasks" not in kapott[0], "külön feladat nélkül mind a három ugyanazt kapja (broadcast)"


@pytest.mark.parametrize("rossz", [{"leutnant": "x"}, {"gpt": "x"}])
def test_ismeretlen_agent_elutasitva(hivasok, rossz):
    kapott, ctx = hivasok
    v = json.loads(_run(responder._execute_tool_nyers("ai_task", {"title": "t", "description": "d",
                                                                   "agent_tasks": rossz}, ctx)))
    assert "ismeretlen agent" in v["error"] and not kapott


def test_ures_feladat_kimarad(hivasok):
    kapott, ctx = hivasok
    _run(responder._execute_tool_nyers("ai_task", {"title": "t", "description": "d",
                                                   "agent_tasks": {"kimi": "x", "deepseek": "  "}}, ctx))
    assert set(json.loads(kapott[0]["agent_tasks"])) == {"kimi"}


def test_eszkozleiras_ismeri_a_kulon_feladatot():
    d = next(t for t in responder.TOOLS if t["function"]["name"] == "ai_task")["function"]
    leiras = d["parameters"]["properties"]["agent_tasks"]["description"]
    assert all(a in leiras for a in responder.AI_TASK_AGENTEK)
    assert set(responder.AI_TASK_AGENTEK) == {"kimi", "deepseek", "glm5"}


# ── a rizsrakéták web_fetch-e a láncon ───────────────────────────────────

def test_rizsraketa_web_fetch_a_lancon(monkeypatch):
    import lekeres
    kert = []

    async def oldal(url, **kw):
        kert.append((url, kw.get("max_kar")))
        return {"url": url, "content": "CIKK", "via": "lightpanda"}

    monkeypatch.setattr(lekeres, "oldal", oldal)
    v = json.loads(_run(server._dispatch_subagent_tool("web_fetch", {"url": "https://www.faz.net/x.html"})))
    assert v["via"] == "lightpanda" and kert == [("https://www.faz.net/x.html", 30000)]
    _run(server._dispatch_subagent_tool("web_fetch", {"url": "https://a.hu", "max_chars": 999999}))
    assert kert[-1][1] == 100000, "a felső plafon marad"


def test_rizsraketa_gmail_cim_tovabbra_is_tiltott(monkeypatch):
    import lekeres

    async def oldal(url, **kw):
        pytest.fail("Gmail-címre nem tölthet le")

    monkeypatch.setattr(lekeres, "oldal", oldal)
    v = json.loads(_run(server._dispatch_subagent_tool("web_fetch", {"url": "https://mail.google.com/mail/u/0/"})))
    assert "error" in v
