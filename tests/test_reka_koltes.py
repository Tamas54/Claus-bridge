"""12-06: Réka napi kerete a VALÓDI költést látja — az eszközkör is számít, és a Venice-ár, nem a régi becslés."""
from __future__ import annotations

import asyncio

import pytest

import youngereka_budget as budget
import youngereka_chat as chat


@pytest.fixture
def venice(monkeypatch):
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", "venice-hamis-kulcs-ABCDEFGHIJKLMNOP")


def test_hivas_ara_a_szolgaltato_altal_mondott(venice):
    assert chat._hivas_ara({"cost": {"usd": 0.47004}, "usage": {"prompt_tokens": 197651}}, "x") == pytest.approx(0.47004)
    assert chat._hivas_ara({"koltes_usd": 0.12, "cost": {"usd": 9}}, "x") == pytest.approx(0.12)


def test_becsles_venice_aron(venice):
    # Kimi K3.1 Pro: 2 $ / 10 $ per millió — a régi tábla 0,6 / 2,5-öt mondott volna
    assert budget.estimate_cost("moonshotai/Kimi-K3.1-Pro", 1_000_000, 100_000) == pytest.approx(3.0)


def test_becsles_siliconflow_modban_a_regi_tabla(monkeypatch):
    monkeypatch.delenv("LLM_SZOLGALTATO", raising=False)
    assert budget.estimate_cost("moonshotai/Kimi-K3", 1_000_000, 0) == pytest.approx(2.0)


def test_az_eszkozkor_ara_a_listaba_kerul(venice, monkeypatch):
    import llm_kapu

    async def _kapun(payload, **_k):
        return ({"choices": [{"message": {"content": "", "tool_calls": [
            {"id": "1", "type": "function", "function": {"name": "statisztika", "arguments": "{}"}}]}}],
            "cost": {"usd": 0.47}}, None, [])
    monkeypatch.setattr(llm_kapu, "kapun", _kapun)
    monkeypatch.setattr(llm_kapu, "van_llm", lambda *_: True)
    monkeypatch.setattr(chat.hq, "openai_tools", lambda _i: [])
    k: list = []
    hivasok, kozbenso = asyncio.run(chat._tool_kor("YoungeReka", "kimi", "moonshotai/Kimi-K3.1-Pro",
                                                   [{"role": "user", "content": "x"}], koltes=k))
    assert hivasok and k == [pytest.approx(0.47)]
