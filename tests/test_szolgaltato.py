"""A szolgáltató-kapcsoló (2026-11-30, SiliconFlow → Venice.ai): a régi út érintetlen, a Venice-út fordít."""
from __future__ import annotations

import asyncio
import json

import pytest

import llm_kapu
import szolgaltato

VENICE_KULCS = "venice-hamis-kulcs-ABCDEFGHIJKLMNOP"


@pytest.fixture
def venice(monkeypatch):
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    monkeypatch.delenv("VENICE_BASE_URL", raising=False)
    return VENICE_KULCS


@pytest.fixture
def siliconflow(monkeypatch):
    monkeypatch.delenv("LLM_SZOLGALTATO", raising=False)
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sf-kulcs")


# ══ A RÉGI ÚT ÉRINTETLEN ══════════════════════════════════════════════════

def test_alapbol_siliconflow_es_a_keres_valtozatlan(siliconflow):
    body = {"model": "moonshotai/Kimi-K3.1-Pro", "messages": [], "thinking": {"type": "disabled"}}
    assert szolgaltato.aktiv() == "siliconflow" and szolgaltato.nev() == "SiliconFlow"
    assert szolgaltato.keres(body) is body
    assert szolgaltato.alap_url() == "https://api.siliconflow.com/v1"
    assert szolgaltato.kulcs() == "sf-kulcs" and szolgaltato.kulcs("hivo") == "hivo"
    d = {"model": "moonshotai/Kimi-K3.1-Pro", "choices": [{}]}
    assert szolgaltato.valasz(d, "moonshotai/Kimi-K3.1-Pro") == {"model": "moonshotai/Kimi-K3.1-Pro", "choices": [{}]}
    assert szolgaltato.kieses_jel() == "SILICONFLOW-KIESÉS"


# ══ VENICE: KÉRÉS ═════════════════════════════════════════════════════════

def test_venice_cim_es_kulcs_a_hivo_sf_kulcsa_nem_szamit(venice):
    assert szolgaltato.alap_url("https://api.siliconflow.com/v1") == "https://api.venice.ai/api/v1"
    assert szolgaltato.kulcs("sf-kulcs") == venice
    assert szolgaltato.kulcs_nev() == "VENICE_API_KEY" and szolgaltato.kieses_jel() == "VENICE-KIESÉS"


@pytest.mark.parametrize("bridge,ven", [
    ("moonshotai/Kimi-K3.1-Pro", "kimi-k3-1-pro"),
    ("moonshotai/Kimi-K2.7-Code", "kimi-k3-1-pro"),          # a K2.7 kidobva (11-30)
    ("deepseek-ai/DeepSeek-V4-Pro-0813", "deepseek-v4-pro-0813"),
    ("deepseek-ai/DeepSeek-V4-Pro", "deepseek-v4-pro"),
    ("deepseek-ai/DeepSeek-V4.1-Flash", "deepseek-v4-1-flash"),
    ("zai-org/GLM-5.3", "amazon-ergo-1-0"),                  # 12-06: a Kommandant döntése (test_ergo_csere)
    ("zai-org/GLM-5.3-Flash", "z-ai-glm-5-3-flash"),
    ("tencent/Hy3", "deepseek-v4-1-flash"),                   # helyettes: a Hy3 nincs a Venice-en
    ("kimi-k3-1-pro", "kimi-k3-1-pro"),                       # a Venice-név átmegy
])
def test_modellnev(venice, bridge, ven):
    assert szolgaltato.venice_modell(bridge) == ven


def test_a_bridge_minden_modellje_ismert_a_venice_en(venice):
    """Egy új SiliconFlow-modell ne csússzon be Venice-név nélkül (a Venice 404-et adna rá)."""
    import server
    for alias, mid in {**server.SILICONFLOW_MODELS, **server.AI_TASK_MODELLEK}.items():
        assert szolgaltato.venice_modell(mid) != mid, f"{alias}: `{mid}` nincs a VENICE_MODELLEK-ben"


@pytest.mark.parametrize("mezo", [
    {"thinking": {"type": "disabled"}},
    {"enable_thinking": False},
    {"thinking_budget": 128},
    {"chat_template_kwargs": {"enable_thinking": False}},
])
def test_gondolkodas_ki_a_venice_kapcsolojara(venice, mezo):
    body = {"model": "deepseek-ai/DeepSeek-V4.1-Flash", "messages": [{"role": "user", "content": "x"}],
            "reasoning_effort": "medium", **mezo}
    out = szolgaltato.keres(body)
    assert out["venice_parameters"] == {"include_venice_system_prompt": False, "disable_thinking": True}
    for k in ("thinking", "enable_thinking", "thinking_budget", "chat_template_kwargs", "reasoning_effort"):
        assert k not in out
    assert body["model"] == "deepseek-ai/DeepSeek-V4.1-Flash" and next(iter(mezo)) in body   # a hívóé érintetlen


def test_bekapcsolt_gondolkodas_a_mezo_lekerul_a_reasoning_effort_marad(venice):
    out = szolgaltato.keres({"model": "zai-org/GLM-5.3-Flash", "messages": [], "thinking": {"type": "enabled"},
                             "reasoning_effort": "low", "temperature": 0.2, "tools": [{"type": "function"}]})
    assert "thinking" not in out and out["reasoning_effort"] == "low" and out["temperature"] == 0.2
    assert out["venice_parameters"] == {"include_venice_system_prompt": False}
    assert out["tools"] == [{"type": "function"}] and out["model"] == "z-ai-glm-5-3-flash"   # 12-06: a GLM-5.3 cserélve


def test_hivo_venice_parametere_megmarad(venice):
    out = szolgaltato.keres({"model": "x", "messages": [], "venice_parameters": {"enable_web_search": "on"}})
    assert out["venice_parameters"] == {"enable_web_search": "on", "include_venice_system_prompt": False}


def test_beagyazas_venice_parameter_nelkul(venice):
    out = szolgaltato.keres({"model": "Qwen/Qwen3-Embedding-8B", "input": ["a"]})
    assert out == {"model": "text-embedding-qwen3-8b", "input": ["a"]}


# ══ VENICE: VÁLASZ ════════════════════════════════════════════════════════

def test_valasz_ugyanaz_a_modell_a_kert_nev_marad(venice):
    d = szolgaltato.valasz({"model": "z-ai-glm-5-3", "choices": [{}]}, "zai-org/GLM-5.3")
    assert d["model"] == "zai-org/GLM-5.3" and d["venice_model"] == "z-ai-glm-5-3" and d["szolgaltato"] == "venice"
    assert llm_kapu.helyettesitett(d, "zai-org/GLM-5.3") is None


def test_valasz_helyettes_kimondva(venice):
    """A Hy3 helyén a V4.1 Flash, a K2.7 helyén a K3.1 Pro válaszol — a `model` a VALÓDI válaszolót mutatja."""
    d = szolgaltato.valasz({"model": "deepseek-v4-1-flash", "choices": [{}]}, "tencent/Hy3")
    assert d["model"] == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert llm_kapu.helyettesitett(d, "tencent/Hy3")
    d = szolgaltato.valasz({"model": "kimi-k3-1-pro", "choices": [{}]}, "moonshotai/Kimi-K2.7-Code")
    assert d["model"] == "moonshotai/Kimi-K3.1-Pro"


def test_ar_a_venice_altal_mondott(venice):
    d = {"model": "zai-org/GLM-5.3-Flash", "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0},
         "cost": {"usd": 0.0123, "diem": 0}}
    assert llm_kapu.sf_koltes_usd(d) == pytest.approx(0.0123)
    assert llm_kapu.sf_ar("zai-org/GLM-5.3-Flash") == (0.15, 0.50)
    assert llm_kapu.sf_koltes_usd({"model": "zai-org/GLM-5.3-Flash",
                                   "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}}) == pytest.approx(0.15)


@pytest.mark.parametrize("status,szoveg,kod", [
    (404, '{"error": "Specified model not found: moonshotai/Kimi-K3.1-Pro. Did you mean: kimi-k3-1-pro?"}',
     "model_missing"),
    (402, '{"error": "Insufficient USD or Diem balance"}', "payment"),
    (429, '{"error": "Rate limit exceeded"}', "rate_limit"),
])
def test_hibakod(venice, status, szoveg, kod):
    import server
    assert llm_kapu.sf_hibakod(status, szoveg) == kod
    assert server._sf_classify(status, szoveg)[0] == kod


# ══ A HÍVÁS HATÁRA ════════════════════════════════════════════════════════

class _Valasz:
    def __init__(self, data, status=200):
        self.status_code, self._d, self.text = status, data, json.dumps(data)

    def json(self):
        return self._d


class _Kliens:
    def __init__(self, data):
        self.data, self.kuldott = data, []

    async def post(self, url, headers=None, json=None):
        self.kuldott.append((url, headers, json))
        return _Valasz(self.data)


def test_sf_post_once_venice_nyelven_megy_es_jon(venice, monkeypatch):
    import server
    monkeypatch.setattr(server, "SILICONFLOW_BASE_URL", "https://api.venice.ai/api/v1")
    k = _Kliens({"model": "kimi-k3-1-pro", "choices": [{"message": {"content": "ok"}}], "cost": {"usd": 0.001}})
    data, err = asyncio.run(server._sf_post_once(
        k, {"model": "moonshotai/Kimi-K3.1-Pro", "messages": [], "thinking": {"type": "disabled"}}, api_key=venice))
    assert err is None and data["model"] == "moonshotai/Kimi-K3.1-Pro" and data["venice_model"] == "kimi-k3-1-pro"
    url, fej, body = k.kuldott[0]
    assert url == "https://api.venice.ai/api/v1/chat/completions" and fej["Authorization"] == f"Bearer {venice}"
    assert body["model"] == "kimi-k3-1-pro" and "thinking" not in body
    assert body["venice_parameters"]["disable_thinking"] is True


def test_kozvetlen_ut_venice(venice, monkeypatch):
    """Bejegyzett kapu nélkül (a `llm_kapu._kozvetlen_sf`): a hívó SiliconFlow-kulcsa és -címe NEM megy ki."""
    import httpx
    kuldott = []

    class _AK:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            kuldott.append((url, headers, json))
            return _Valasz({"model": "z-ai-glm-5-3-flash", "choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "AsyncClient", _AK)
    data, err, _ = asyncio.run(llm_kapu._kozvetlen_sf({"model": "zai-org/GLM-5.3-Flash", "messages": []},
                                                     sf_kulcs="sf-kulcs", sf_alap="https://api.siliconflow.com/v1"))
    assert err is None and data["model"] == "zai-org/GLM-5.3-Flash"
    url, fej, body = kuldott[0]
    assert url.startswith("https://api.venice.ai/") and fej["Authorization"] == f"Bearer {venice}"
    assert body["model"] == "z-ai-glm-5-3-flash"


def test_nulltarif_or_venice_modban_nem_hiv_semmit(venice):
    from plugins import nulltarif_guard as ng
    rep = asyncio.run(ng.daily_check({"siliconflow_api_key": venice}, send_fn=None))
    assert rep["skipped"] is True and rep["alert"] is False
    assert ng._api_key({"siliconflow_api_key": venice}) != venice      # a Venice-kulcs soha nem megy a SiliconFlow-nak


def test_level_besorolo_venice_modban_nem_kinai_modell(venice):
    from plugins import semantic_triage as st
    assert st.aktiv_modell() == "text-embedding-3-large" and st.kuszobok() == (0.075, 0.30)


def test_level_besorolo_alapbol_a_regi(siliconflow):
    from plugins import semantic_triage as st
    assert st.aktiv_modell() == "BAAI/bge-m3" and st.kuszobok() == (0.04, 0.45)


def test_valodi_modell_a_naplonak(venice):
    assert szolgaltato.valodi_modell("tencent/Hy3") == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert szolgaltato.valodi_modell("zai-org/GLM-5.3-Flash") == "zai-org/GLM-5.3-Flash"   # 12-06: GLM-5.3 → Ergo


def test_valodi_modell_siliconflow_modban_onmaga(siliconflow):
    assert szolgaltato.valodi_modell("tencent/Hy3") == "tencent/Hy3"


def test_ugynok_a_valodi_szolgaltatojat_mondja(venice):
    """Élesben (11-30) a Kimi, a DeepSeek és a GLM „SiliconFlow-on futva” mutatkozott be a Venice-en."""
    from pyramid.agents import get_bridge_info
    info = get_bridge_info()
    assert "SiliconFlow" not in info and "Venice" in info


def test_ugynok_alapbol_siliconflow(siliconflow):
    from pyramid.agents import get_bridge_info
    assert "Venice" not in get_bridge_info()


def test_csapatprofil_es_feldwebel_venice_modban(venice):
    import importlib
    from pyramid.agents import get_team_info, load_profile
    assert "SiliconFlow" not in get_team_info() and "Venice" in get_team_info()
    assert "SiliconFlow" not in json.dumps(load_profile("team"), ensure_ascii=False)
    from feldwebel import eszkoz_ut, responder
    try:
        importlib.reload(eszkoz_ut)
        importlib.reload(responder)
        assert "a Venice-en" in eszkoz_ut.U_AI and "a SiliconFlow-n" not in eszkoz_ut.U_AI
        assert "a Venice-en" in responder.SYSTEM_PROMPT_TEMPLATE
    finally:
        import os
        os.environ.pop("LLM_SZOLGALTATO", None)
        importlib.reload(eszkoz_ut)
        importlib.reload(responder)


def test_ugynok_identitasa_kimondja_a_mostani_helyet(venice):
    from pyramid.agents import get_agent_personality
    p = get_agent_personality("kimi")
    assert "Jelenleg a Venice-en futsz" in p and "SiliconFlow" not in p


def test_delphoi_hianyos_heti_kor_jelez():
    """A web-Claus 11-30-i ellenőrzése: a heti nowcast „lefutott”, de egy ledger-sort sem írt — senki nem tudta."""
    from plugins import delphoi
    kuldott = []

    async def tg(sz):
        kuldott.append(sz)

    rep = {"ran": 2, "results": [{"entity_key": "Q22686", "ok": False, "error": "üres panel (minden hívás elhalt)"},
                                 {"entity_key": "andy-burnham", "ok": False, "error": "HTTP 402"}]}
    asyncio.run(delphoi._hianyos_kor_jelzes({"telegram": tg}, rep, 0))
    assert len(kuldott) == 1 and "0/2 entitás kapott ledger-sort — EGY SEM" in kuldott[0]
    assert "Q22686: üres panel" in kuldott[0] and "visszadátumozva" in kuldott[0]
    asyncio.run(delphoi._hianyos_kor_jelzes({"telegram": tg}, {"ran": 2, "results": [{"ok": True}, {"ok": True}]}, 2))
    assert len(kuldott) == 1                                                     # teljes kör: nincs jelzés


def test_onvizsgalati_proba_kimondja_a_szolgaltatot_es_a_helyettest(venice, monkeypatch):
    """A web-Claus 11-30-i ellenőrzése: a „siliconflow” komponens 8 próbája zöld, miközben a SiliconFlow 402-n áll — a
    részletből nem derült ki, hogy a próbák már a Venice-re mennek."""
    import httpx
    import server
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", venice)

    class _V:
        status_code = 200

        def json(self):
            return {"model": "deepseek-v4-1-flash", "choices": [{}]}

    monkeypatch.setattr(httpx, "post", lambda *a, **kw: _V())
    p = server._probe_siliconflow_model("hy3", "tencent/Hy3")()
    assert p.ok is True and "Venice" in p.detail and "`deepseek-v4-1-flash`" in p.detail and "helyettes" in p.detail
    p = server._probe_siliconflow_model("dsflash", "deepseek-ai/DeepSeek-V4.1-Flash")()
    assert p.ok is True and "helyettes" not in p.detail
