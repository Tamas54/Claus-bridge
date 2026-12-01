"""AI_QUERY SZINTÉZIS-KÖR (12-01, web-Claus #3137): `ai_query(model="deepseek", …)` válasz helyett nyers, végre nem
hajtott eszközhívás-szöveget adott vissza, `served_by: claude-opus-5-5`-tel. Az ok: az Anthropic-tartalék szolgálta
ki, és a második (szintézis-)kör eszközlista nélkül ment — a kapu ilyenkor az előző hívásokat „[Eszközhívás: …]”
szövegként adja át (llm_kapu), a modell pedig ezt a mintát folytatta. Most:
  1. Claude-kiszolgálásnál a második kör megkapja az eszközlistát `tool_choice: none`-nal (az előzmény valódi blokk);
  2. minden modellnél záró kérés: most a válasz jön, szövegben;
  3. a mégis megmaradt szöveges hívás kimarad, és kimondva (`sf_notes`); ha csak az volt, hiba, nem „válasz”.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import server


def _tool_valasz(modell: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": '{"query": "MNB kamat"}'}}]},
        "finish_reason": "tool_calls"}], "model": modell, "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


def _szoveg_valasz(modell: str, szoveg: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": szoveg}, "finish_reason": "stop"}],
            "model": modell, "usage": {"prompt_tokens": 20, "completion_tokens": 8}}


@pytest.fixture
def kapu(monkeypatch):
    """Hamis `sf_chat`: sorban adja a válaszokat, és feljegyzi a payloadokat; a web_search hamis eredményt ad."""
    hivasok, valaszok = [], []

    async def sf_chat(payload, *, purpose="", **kw):
        hivasok.append(json.loads(json.dumps(payload, default=str)))
        return valaszok.pop(0), None, []

    async def eszkoz(nev, args):
        return "MNB alapkamat: 5,50% (mnb.hu, 2026-11-17)"

    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "_dispatch_subagent_tool", eszkoz)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False, raising=False)
    return hivasok, valaszok


def _futtat() -> dict:
    return json.loads(asyncio.run(server.ai_query(model="deepseek", prompt="Mennyi az MNB alapkamata?",
                                                  system_prompt="teszt")))


def test_claude_kiszolgalasnal_a_szintezis_eszkozlistaval_de_hivas_nelkul(kapu):
    hivasok, valaszok = kapu
    valaszok += [_tool_valasz("claude-opus-5-5"), _szoveg_valasz("claude-opus-5-5", "Az alapkamat 5,50% (mnb.hu).")]
    v = _futtat()
    assert v["response"] == "Az alapkamat 5,50% (mnb.hu)." and v["served_by"] == "claude-opus-5-5"
    masodik = hivasok[1]
    assert masodik["tool_choice"] == "none" and masodik["tools"] == hivasok[0]["tools"]
    assert masodik["messages"][-1] == {"role": "user", "content": server.AI_QUERY_SZINTEZIS_KERES}
    assert any(m.get("role") == "tool" for m in masodik["messages"])          # az eszköz-eredmény az előzményben


def test_sajat_modellnel_a_szintezis_eszkoz_nelkul_marad(kapu):
    """A SiliconFlow/Venice-modell második köre változatlanul eszközlista nélkül megy (a régi, mért út), a záró kéréssel."""
    hivasok, valaszok = kapu
    modell = server.SILICONFLOW_MODELS["deepseek"]
    valaszok += [_tool_valasz(modell), _szoveg_valasz(modell, "5,50%.")]
    v = _futtat()
    assert v["response"] == "5,50%." and "served_by" not in v
    assert "tools" not in hivasok[1] and "tool_choice" not in hivasok[1]
    assert hivasok[1]["messages"][-1]["content"] == server.AI_QUERY_SZINTEZIS_KERES


def test_a_szoveges_eszkozhivas_kimarad_es_kimondva(kapu):
    hivasok, valaszok = kapu
    valaszok += [_tool_valasz("claude-opus-5-5"), _szoveg_valasz(
        "claude-opus-5-5", 'Az alapkamat 5,50%.\n[Eszközhívás: web_fetch({"url": "https://www.mnb.hu/x.pdf"})]')]
    v = _futtat()
    assert v["response"] == "Az alapkamat 5,50%." and "[Eszközhívás:" not in v["response"]
    assert any("szövegként írt eszközhívás kimaradt" in n for n in v["sf_notes"])


def test_ha_csak_eszkozhivas_szoveg_jott_az_hiba_nem_valasz(kapu):
    """Web-Claus esete: a „response” mezőben csak a végre nem hajtott hívások (web_search, web_fetch, lexonomics)."""
    hivasok, valaszok = kapu
    valaszok += [_tool_valasz("claude-opus-5-5"), _szoveg_valasz("claude-opus-5-5", (
        '[Eszközhívás: web_search({"query": "MNB infláció"})]\n'
        '[Eszközhívás: web_fetch({"url": "https://www.mnb.hu/x.pdf"})]\n'
        '[Eszközhívás: lexonomics({"eszkoz": "sugo"})]'))]
    v = _futtat()
    assert "response" not in v and "eszközhívás-szöveget írt" in v["error"]
    assert v["served_by"] == "claude-opus-5-5" and any("3 végre nem hajtott" in n for n in v["sf_notes"])
