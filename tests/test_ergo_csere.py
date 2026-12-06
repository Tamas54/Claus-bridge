"""12-06: a GLM-5.3 helyén az Amazon Ergo 1.0 válaszol (a Kommandant döntése) — kimondva, visszakapcsolhatóan, és az
Agora az Ergo idegen szavait nem engedi ki."""
from __future__ import annotations

import pytest

import llm_kapu
import szolgaltato
from plugins.agora_duty import content_guard, idegen_szoveg


@pytest.fixture
def venice(monkeypatch):
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", "venice-hamis-kulcs-ABCDEFGHIJKLMNOP")
    monkeypatch.delenv("GLM53_CSERE", raising=False)


def test_glm53_helyen_ergo_kozepes_gondolkodassal(venice):
    b = szolgaltato.keres({"model": "zai-org/GLM-5.3", "messages": [{"role": "user", "content": "x"}],
                           "reasoning_effort": "low"})
    assert b["model"] == "amazon-ergo-1-0"
    assert b["reasoning_effort"] == "medium"                 # a „low” idegen szavakat kevert (mérve)
    assert "disable_thinking" not in b["venice_parameters"]


def test_ergo_kikapcsolt_gondolkodas_is_kozepes(venice):
    b = szolgaltato.keres({"model": "zai-org/GLM-5.3", "messages": [], "thinking": {"type": "disabled"}})
    assert b["reasoning_effort"] == "medium" and "disable_thinking" not in b["venice_parameters"]
    b = szolgaltato.keres({"model": "zai-org/GLM-5.3", "messages": [], "reasoning_effort": "high"})
    assert b["reasoning_effort"] == "high"


def test_a_flash_es_a_kimi_marad(venice):
    assert szolgaltato.venice_modell("zai-org/GLM-5.3-Flash") == "z-ai-glm-5-3-flash"
    assert szolgaltato.venice_modell("moonshotai/Kimi-K3.1-Pro") == "kimi-k3-1-pro"


def test_valasz_kimondja_az_ergot_es_nem_kieses(venice):
    d = szolgaltato.valasz({"model": "amazon-ergo-1-0", "choices": [{}]}, "zai-org/GLM-5.3")
    assert d["model"] == "amazon/Ergo-1.0" and d["venice_model"] == "amazon-ergo-1-0"
    valodi = llm_kapu.helyettesitett(d, "zai-org/GLM-5.3")
    assert valodi == "amazon/Ergo-1.0"                        # a jelvény a válaszolót mutatja
    assert szolgaltato.dontott_csere("zai-org/GLM-5.3", valodi)     # …de nem kiesés: riasztás nincs
    assert not szolgaltato.dontott_csere("tencent/Hy3", "deepseek-ai/DeepSeek-V4.1-Flash")
    assert szolgaltato.valodi_modell("zai-org/GLM-5.3") == "amazon/Ergo-1.0"
    assert szolgaltato.ar("zai-org/GLM-5.3") == (1.00, 3.00)
    assert szolgaltato.glm53_nev() == "Amazon Ergo 1.0"
    assert szolgaltato.jelentes()["csere"] == {"zai-org/glm-5.3": "amazon-ergo-1-0"}


def test_visszakapcsolas_redeploy_nelkul(venice, monkeypatch):
    monkeypatch.setenv("GLM53_CSERE", "0")
    assert szolgaltato.venice_modell("zai-org/GLM-5.3") == "z-ai-glm-5-3"
    assert szolgaltato.valodi_modell("zai-org/GLM-5.3") == "zai-org/GLM-5.3"
    assert szolgaltato.glm53_nev() == "GLM-5.3"
    b = szolgaltato.keres({"model": "zai-org/GLM-5.3", "messages": [], "reasoning_effort": "low"})
    assert b["model"] == "z-ai-glm-5-3" and b["reasoning_effort"] == "low"


def test_siliconflow_modban_nincs_csere(monkeypatch):
    monkeypatch.delenv("LLM_SZOLGALTATO", raising=False)
    body = {"model": "zai-org/GLM-5.3", "messages": []}
    assert szolgaltato.keres(body) is body
    assert szolgaltato.glm53_nev() == "GLM-5.3"


@pytest.mark.parametrize("szoveg,nyelv,jel", [
    ("ez inkább同一 hír továbbadása és felerősítése", "hu", "同一"),          # 12-06, Ergo, élő mérés
    ("Közgazdasági açıdan a mennyiség és a minőség két külön dolog", "hu", "açıdan"),
    ("a legerősebb állítás válik общей címmé", "hu", "общей"),
    ("ahelyett hogy näkyne a különbség", "hu", "näkyne"),
    ("Erdoğan és Vučić tárgyalt Gdańskban, Schröder szerint", "hu", ""),     # tulajdonnév marad
    ("The façade of a naïve policy", "en", ""),                              # angol jövevényszó marad
    ("Путин said nothing", "en", "Путин"),
])
def test_idegen_szoveg(szoveg, nyelv, jel):
    assert idegen_szoveg(szoveg, nyelv) == jel


def test_content_guard_visszadobja_az_idegen_szot():
    ok, ok_miert, _ = content_guard("A 13 forrás nem 13 független megerősítés: ez inkább同一 hír továbbadása. " * 3,
                                    "hu")
    assert not ok and ok_miert.startswith("foreign_text(同一)")
    ok, _, _ = content_guard("A 13 forrás nem 13 független megerősítés, a HVG és a Blikk is kétszer szerepel a "
                             "listában, eltérő platformon, ezért a forrásszám önmagában nem bizonyítéksúly.", "hu")
    assert ok


def test_az_ergo_ergokent_mutatkozik_be(venice):
    """12-06 11:21, élesben: „GLM-5 vagyok … 200K kontextus” — a Venice szerint az amazon-ergo-1-0 válaszolt."""
    from pyramid.agents import get_agent_personality
    p = get_agent_personality("glm5")
    assert "ERGO" in p and "Amazon Ergo 1.0" in p and "ne azt, hogy GLM vagy" in p and "200K" not in p
    assert "Kimi" not in get_agent_personality("glm5")
    import cimzett
    assert cimzett.cimzett("Ergo, mondj egy viccet") == "glm5" and cimzett.cimzett("GLM, mondj egy viccet") == "glm5"


def test_idegen_szo_a_nev_szerinti_valaszban():
    import server
    assert server._idegen_a_valaszban("Elemzés és reasoning: 복잡한 problémák bontása") == "복잡한"
    assert server._idegen_a_valaszban("Kódolás: ```python\nprint('ñandú')\n``` és kész.") == ""
    assert server._idegen_a_valaszban("Erdoğan és Vučić tárgyalt.") == ""
