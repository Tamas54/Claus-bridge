"""VENICE-KÖLTSÉG (2026-12-02): cache-kulcs, eszköz-lábnyom, mérés — hálózat nélkül, hamis kapuval.

  1. CACHE-KULCS: determinisztikus, csak a modelltől és a rendszerszöveg elejétől függ (a végén álló dátum, RAG,
     feladat nem mozgatja); rövid kérésre, beágyazásra, SiliconFlow-módban és kikapcsolva nem megy ki.
  2. ESZKÖZ-LÁBNYOM: a Venice-ág a halasztott eszközös kérésből (a Feldwebel valódi köréből) csak a MAG-ot, a
     betöltőt és a betöltött kategóriákat kapja; KÉPESSÉG-ŐR: ugyanazt az eszközkészletet látja, amit az Anthropic-ág
     renderelne (nem halasztott + betöltött), és minden kategória egy betöltő-hívással elérhető.
  3. MÉRÉS: a Venice-válasz naplósora a céllal és a cache-olvasással, a napi összesítő, a kör nyomának jele.
"""
from __future__ import annotations

import json
import logging

import pytest

import llm_kapu
import szolgaltato
import venice_koltseg as vk
from feldwebel import eszkoz_ut
from tests.test_karcsu import TIPIKUS, kor  # noqa: F401 — a Feldwebel köre hamis kapuval

VENICE_KULCS = "venice-hamis-kulcs-ABCDEFGHIJKLMNOP"


@pytest.fixture
def venice(monkeypatch):
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    monkeypatch.delenv("VENICE_CACHE_KULCS", raising=False)
    monkeypatch.delenv("VENICE_ESZKOZ_HALASZTAS", raising=False)
    vk.alaphelyzet()
    return VENICE_KULCS


@pytest.fixture
def siliconflow(monkeypatch):
    monkeypatch.delenv("LLM_SZOLGALTATO", raising=False)
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sf-kulcs")


#: Egy Pyramid-szerű rendszerszöveg: állandó eleje (identitás, profil, csapat), a végén a változó rész.
ALLANDO = "# IDENTITÁSOD\nKutató és elemző vagy. " + "A csapat szabályai: pontos forrás, igazolt hiány. " * 120


def _body(model="moonshotai/Kimi-K3.1-Pro", veg="RAG: tegnapi találatok.\nA mai dátum: 2026-12-02.",
          kerdes="Mi a helyzet a forinttal?", **kw):
    return {"model": model, "messages": [{"role": "system", "content": ALLANDO + "\n\n" + veg},
                                         {"role": "user", "content": kerdes}], **kw}


# ══ 1. CACHE-KULCS ═════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kulcs_determinisztikus_es_csak_az_elejetol_fugg():
    k = vk.cache_kulcs(_body())
    assert k and k.startswith(vk.KULCS_ELOTAG) and len(k) <= 64 and k.isascii()
    assert vk.cache_kulcs(_body()) == k
    # a rendszerszöveg vége (RAG, dátum) és a kérdés nem mozgatja: egy hurok körei, egy pulzus nyelvei egy kiszolgálóra
    assert vk.cache_kulcs(_body(veg="RAG: más találatok.\nA mai dátum: 2026-12-03.", kerdes="Másik kérdés")) == k
    assert vk.cache_kulcs({**_body(), "tools": [{"type": "function", "function": {"name": "x"}}]}) == k
    # más modell vagy más szerep (eleje) → más kulcs
    assert vk.cache_kulcs(_body(model="zai-org/GLM-5.3")) != k
    masik = _body()
    masik["messages"][0]["content"] = "# IDENTITÁSOD\nKritikus elemző vagy. " + ALLANDO
    assert vk.cache_kulcs(masik) != k


def test_rovid_keresre_beagyazasra_es_ures_uzenetre_nincs_kulcs():
    assert vk.cache_kulcs({"model": "x", "messages": [{"role": "user", "content": "mondd: rendben"}]}) is None
    assert vk.cache_kulcs({"model": "x", "messages": []}) is None
    assert vk.cache_kulcs({"model": "x", "input": ["a" * 5000]}) is None
    assert vk.cache_kulcs(None) is None and vk.cache_kulcs({"messages": "nem lista"}) is None
    # rendszerszöveg nélkül az első üzenet az alap
    assert vk.cache_kulcs({"model": "x", "messages": [{"role": "user", "content": "k" * 3000}]})
    # tartalomrész-lista is szöveg
    assert vk.cache_kulcs({"model": "x", "messages": [{"role": "system", "content": [{"type": "text",
                                                                                       "text": ALLANDO}]}]})


def test_a_venice_keres_kulcsot_kap(venice):
    out = szolgaltato.keres(_body())
    assert out["prompt_cache_key"] == vk.cache_kulcs({**_body(), "model": "kimi-k3-1-pro"})
    assert out["model"] == "kimi-k3-1-pro" and out["venice_parameters"]["include_venice_system_prompt"] is False
    # a hívó saját kulcsa marad; a beágyazás nem kap kulcsot
    assert szolgaltato.keres(_body(prompt_cache_key="sajat"))["prompt_cache_key"] == "sajat"
    assert "prompt_cache_key" not in szolgaltato.keres({"model": "Qwen/Qwen3-Embedding-8B", "input": ["a" * 5000]})


def test_siliconflow_modban_es_kikapcsolva_a_keres_bajtra_a_regi(siliconflow, monkeypatch):
    b = _body()
    assert szolgaltato.keres(b) is b and "prompt_cache_key" not in b
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_CACHE_KULCS", "0")
    assert "prompt_cache_key" not in szolgaltato.keres(_body())


def test_a_kulcs_a_hurok_minden_koreben_ugyanaz(venice):
    """Az `ai_task` hurok mintája: az 1. kör, a 2. kör (a rendszerszöveg VÉGÉRE kerül egy mondat, a feladathoz az
    eredmények) és a záró kör (eszköz nélkül) ugyanarra a kiszolgálóra megy."""
    k1 = szolgaltato.keres(_body(tools=[{"type": "function", "function": {"name": "web_search"}}]))
    b2 = _body(tools=[{"type": "function", "function": {"name": "web_search"}}], kerdes="Feladat\n\nEREDMÉNY: …")
    b2["messages"][0]["content"] += "\n\nAz előző tool-hívások eredménye a kérdés végén található."
    k3 = szolgaltato.keres(_body(kerdes="Feladat\n\nÖSSZES EREDMÉNY: …"))
    assert k1["prompt_cache_key"] == szolgaltato.keres(b2)["prompt_cache_key"] == k3["prompt_cache_key"]


# ══ 2. ESZKÖZ-LÁBNYOM ══════════════════════════════════════════════════════════════════════════════════════════

def _nevek(tools):
    return [vk._nev(t) for t in tools]


def _anthropic_lat(p: dict) -> set[str]:
    """Amit az Anthropic-ág renderel: a nem halasztottak + a `tool_reference`-szel betöltöttek."""
    ref = {n for m in p.get("messages") or [] for n in (m.get("tool_reference") or [])}
    return {vk._nev(t) for t in p["tools"] if not vk._halasztott(t) or vk._nev(t) in ref}


def test_a_feldwebel_kore_a_venicen_csak_a_magot_es_a_betoltottet_kapja(kor, venice):
    futtat, _ = kor
    p, _ = futtat(TIPIKUS["forint"])            # előtöltés nélkül
    teljes = _nevek(p["tools"])
    sf = llm_kapu.sf_tisztit(p)
    nevek = _nevek(sf["tools"])
    assert nevek[:len(eszkoz_ut.MAG)] == list(eszkoz_ut.MAG) and eszkoz_ut.BETOLTO_NEV in nevek
    assert len(nevek) < len(teljes) and set(nevek) == _anthropic_lat(p)
    assert all("defer_loading" not in t and "defer_loading" not in (t.get("function") or {}) for t in sf["tools"])
    assert all("tool_reference" not in m for m in sf["messages"]) and "cache_rendszer" not in sf
    # MÉRÉS (a jelentésnek): a teljes lista vs. a Venice-ág listája, karakterben
    kar_teljes = len(json.dumps([{k: v for k, v in t.items() if k != "defer_loading"} for t in p["tools"]],
                                ensure_ascii=False))
    kar_venice = len(json.dumps(sf["tools"], ensure_ascii=False))
    print(f"\nFELDWEBEL→VENICE eszközlista: {len(teljes)} eszköz {kar_teljes} kar → {len(nevek)} eszköz {kar_venice} kar")
    assert kar_venice < kar_teljes * 0.5


def test_az_elotoltott_kategoria_a_venicen_is_ott_van(kor, venice):
    futtat, _ = kor
    p, _ = futtat(TIPIKUS["kimi"])              # az AI-ügynökök kategóriája előtöltve
    ref = [n for m in p["messages"] for n in (m.get("tool_reference") or [])]
    assert ref, "az előtöltés nem futott — a teszt alapja hiányzik"
    nevek = _nevek(llm_kapu.sf_tisztit(p)["tools"])
    assert set(ref) <= set(nevek) and set(nevek) == _anthropic_lat(p)
    # a betöltöttek a lista VÉGÉN, a betöltés sorrendjében (a korábbi előtag nem mozdul)
    assert nevek[-len(ref):] == [n for n in ref if n in nevek]


def test_kepesseg_minden_kategoria_egy_betolto_hivasnyira_van(kor, venice):
    """KÉPESSÉG-ŐR: minden kategória (a rejtettek is) a betöltőn át a KÖVETKEZŐ körben ott van a Venice-ágon — ugyanaz
    a készlet, amit az Anthropic-ág renderelne. Egy eszköz sem vész el."""
    futtat, _ = kor
    p, _ = futtat(TIPIKUS["forint"])
    elerheto = set(_nevek(p["tools"]))
    osszes_kat = list(eszkoz_ut.KATEGORIAK) + list(getattr(eszkoz_ut, "REJTETT_KATEGORIAK", {}))
    betoltheto: set[str] = set()
    for i, k in enumerate(osszes_kat):
        szoveg, nevek, _ = eszkoz_ut.betolt([k], elerheto)
        uzenetek = list(p["messages"]) + [
            {"role": "assistant", "content": "", "tool_calls": [{"id": f"b{i}", "type": "function", "function": {
                "name": eszkoz_ut.BETOLTO_NEV, "arguments": json.dumps({"kategoriak": [k]})}}]},
            {"role": "tool", "tool_call_id": f"b{i}", "content": szoveg, "tool_reference": nevek}]
        q = {**p, "messages": uzenetek}
        venice_nevek = set(_nevek(llm_kapu.sf_tisztit(q)["tools"]))
        assert set(nevek) <= venice_nevek, (k, set(nevek) - venice_nevek)
        assert venice_nevek == _anthropic_lat(q) | {eszkoz_ut.BETOLTO_NEV}
        betoltheto |= set(nevek)
    # minden halasztott eszköz, amit az Anthropic-ág a betöltővel elér, a Venice-ágon is elérhető
    halasztott = {vk._nev(t) for t in p["tools"] if vk._halasztott(t)}
    kategoriaban = {n for k in osszes_kat for n in ({**eszkoz_ut.KATEGORIAK,
                                                    **getattr(eszkoz_ut, "REJTETT_KATEGORIAK", {})}[k]["eszkozok"])}
    assert (halasztott & kategoriaban) <= betoltheto


def test_a_hivott_halasztott_eszkoz_megmarad(venice):
    """Ha a beszélgetésben már hívtak egy halasztott eszközt (pl. a Claude-körben betöltve, majd Venice-tartalék), a
    sémája megy — a modell nem kap ismeretlen nevű hívást az előzményben."""
    tools = [{"type": "function", "function": {"name": "web_search"}},
             {"type": "function", "function": {"name": eszkoz_ut.BETOLTO_NEV}},
             {"type": "function", "function": {"name": "lexonomics"}, "defer_loading": True},
             {"type": "function", "function": {"name": "magyar_kozlony", "defer_loading": True}}]
    msgs = [{"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {
        "name": "magyar_kozlony", "arguments": "{}"}}]}, {"role": "tool", "tool_call_id": "1", "content": "ok"}]
    assert _nevek(vk.eszkoz_lab(tools, msgs)) == ["web_search", eszkoz_ut.BETOLTO_NEV, "magyar_kozlony"]


def test_siliconflow_modban_es_kikapcsolva_minden_eszkoz_megy(kor, siliconflow, monkeypatch):
    futtat, _ = kor
    p, _ = futtat(TIPIKUS["forint"])
    assert _nevek(llm_kapu.sf_tisztit(p)["tools"]) == _nevek(p["tools"])
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_ESZKOZ_HALASZTAS", "0")
    assert _nevek(llm_kapu.sf_tisztit(p)["tools"]) == _nevek(p["tools"])


def test_halasztas_nelkuli_lista_valtozatlan_es_a_horog_nem_dob(venice):
    tools = [{"type": "function", "function": {"name": "web_search"}}]
    assert vk.eszkoz_lab(tools, []) is tools                 # a rizsrakéták listája (halasztás nélkül) érintetlen
    assert vk.eszkoz_lab([], []) == [] and vk.eszkoz_lab(None, None) is None
    rossz = [{"defer_loading": True, "function": None}, "nem dict"]
    assert isinstance(vk.eszkoz_lab(rossz, [{"tool_reference": [None, 3]}]), list)


def test_a_csak_claude_eszkoz_a_venicen_sem_megy(venice):
    p = {"model": "x", "messages": [], "tools": [
        {"type": "function", "function": {"name": "web_search"}},
        {"type": "function", "function": {"name": "mcp_sajat"}, "csak_claude": True},
        {"type": "function", "function": {"name": "lexonomics"}, "defer_loading": True}]}
    assert _nevek(llm_kapu.sf_tisztit(p)["tools"]) == ["web_search"]


# ══ 3. MÉRÉS ═══════════════════════════════════════════════════════════════════════════════════════════════════

def _valasz(usd=0.0042, be=12000, olv=11000, ki=300):
    return {"model": "moonshotai/Kimi-K3.1-Pro", "venice_model": "kimi-k3-1-pro", "szolgaltato": "venice",
            "choices": [{"message": {"content": "ok"}}], "cost": {"usd": usd},
            "usage": {"prompt_tokens": be, "completion_tokens": ki, "prompt_tokens_details": {"cached_tokens": olv}}}


def test_a_venice_valasz_naplosora_es_osszesitoje(venice, caplog):
    with caplog.at_level(logging.INFO, logger="venice_koltseg"):
        vk.konyvel(_valasz(), "moonshotai/Kimi-K3.1-Pro", "ai_task/kimi")
        vk.konyvel(_valasz(usd=0.02, olv=0), "moonshotai/Kimi-K3.1-Pro", "ai_task/kimi")
        vk.konyvel(_valasz(usd=0.001, be=3000, olv=0, ki=50), "x", "agora/komment/kimi3")
    sor = [r.getMessage() for r in caplog.records if "llm_kapu[ai_task/kimi]" in r.getMessage()][0]
    assert "venice kimi-k3-1-pro: $0.00420" in sor and "cache-olvas 11000" in sor and "ki 300" in sor
    o = vk.osszesito()
    assert list(o["celok"]) == ["ai_task/kimi", "agora/komment"]           # a drágább elöl
    a = o["celok"]["ai_task/kimi"]
    assert a["hivas"] == 2 and a["usd"] == pytest.approx(0.0242) and a["cache_olvas"] == 11000
    assert a["cache_arany"] == pytest.approx(11000 / 24000, abs=1e-3)
    assert o["kapcsolok"] == {"VENICE_CACHE_KULCS": True, "VENICE_ESZKOZ_HALASZTAS": True}
    assert szolgaltato.jelentes()["koltes_ma"]["celok"]["ai_task/kimi"]["hivas"] == 2


def test_nem_venice_valasz_es_szemet_nem_szamit_es_nem_dob(venice):
    vk.konyvel({"model": "claude-haiku-5-5", "usage": {"prompt_tokens": 5}}, "x", "feldwebel")
    vk.konyvel(None, "x", "y")
    vk.konyvel({"szolgaltato": "venice", "usage": "rossz", "cost": "rossz"}, "x", "y")
    assert "feldwebel" not in vk.osszesito()["celok"]
    assert vk.cache_olvas({"usage": {"prompt_tokens_details": None}}) == 0


def test_a_kor_nyoma_megkapja_a_cache_olvasast(venice):
    import nyom
    with nyom.kor("ai_task/broadcast", "teszt", tar=nyom.MemNyomtar()) as gy:
        vk.konyvel(_valasz(olv=7000), "m", "ai_task/kimi")
        vk.konyvel(_valasz(olv=5000), "m", "ai_task/kimi")
        assert gy.nyom.jelek["venice_cache_olvas"] == 12000


def test_a_sf_szamla_a_celt_is_konyveli(venice, caplog):
    """A közös tölcsér (`server._sf_szamlara`) a Venice-válasz sorát a céllal írja (eddig cél nélkül könyvelt)."""
    import server
    with caplog.at_level(logging.INFO, logger="venice_koltseg"):
        server._sf_szamlara(_valasz(), "moonshotai/Kimi-K3.1-Pro", "telegram/chat/kimi")
    assert any("llm_kapu[telegram/chat/kimi] venice" in r.getMessage() for r in caplog.records)
    assert vk.osszesito()["celok"]["telegram/chat"]["hivas"] == 1


def test_cel_csalad():
    assert vk.cel_csalad("ai_task/kimi") == "ai_task/kimi"
    assert vk.cel_csalad("agent_with_tools/zai-org/GLM-5.3/round2") == "agent_with_tools/zai-org"
    assert vk.cel_csalad("agora/komment/kimi3") == "agora/komment"
    assert vk.cel_csalad("") == "?"


# ══ 4. ESZKÖZ NÉLKÜLI HÍVÁS: NINCS ESZKÖZ-DIREKTÍVA ════════════════════════════════════════════════════════════

@pytest.fixture
def ai_kapu(monkeypatch):
    """Hamis `sf_chat` az `ai_query` alá: feljegyzi a payloadot, szöveges választ ad."""
    import server
    hivasok = []

    async def sf_chat(payload, *, purpose="", **kw):
        hivasok.append(json.loads(json.dumps(payload, default=str)))
        return {"choices": [{"message": {"role": "assistant", "content": "Na rynkach spokojnie."},
                             "finish_reason": "stop"}], "model": payload.get("model"),
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, None, []
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False, raising=False)
    monkeypatch.delenv("NOTOOLS_KARCSU", raising=False)
    return server, hivasok


def _rendszer(server, hivasok, **kw) -> str:
    import asyncio
    hivasok.clear()
    asyncio.run(server.ai_query(model="dsflash", prompt="TASK: Write a short market report in Polish.", **kw))
    return hivasok[0]["messages"][0]["content"]


def test_eszkoz_nelkuli_ai_query_nem_kap_eszkoz_direktivat(ai_kapu, monkeypatch):
    """A piaci pulzus, a makró-szemle és a gazdasági brief eszköz nélkül fut: a ~7,5 ezer karakteres magyar
    eszköz-direktíva ott ellentmondás (mérve: a lengyel pulzus tőle lett magyar). Az eszközös hívás megkapja."""
    server, hivasok = ai_kapu
    eszkozos = _rendszer(server, hivasok)
    eszkoz_nelkul = _rendszer(server, hivasok, no_tools=True, no_thinking=True)
    assert server.SUBAGENT_TOOLS_DIRECTIVE in eszkozos
    assert server.SUBAGENT_TOOLS_DIRECTIVE not in eszkoz_nelkul
    assert "tools" not in hivasok[0]
    # a többi réteg (globális szabályok, dátum) marad
    assert eszkoz_nelkul == eszkozos.replace(server.SUBAGENT_TOOLS_DIRECTIVE, "")
    # kapcsoló: a régi viselkedés
    monkeypatch.setenv("NOTOOLS_KARCSU", "0")
    assert server.SUBAGENT_TOOLS_DIRECTIVE in _rendszer(server, hivasok, no_tools=True)


def test_eszkoz_direktiva_kell():
    assert vk.eszkoz_direktiva_kell(False) is True
    assert vk.eszkoz_direktiva_kell(True) is False


# ══ 5. A KULCS MELLÉKHATÁSA: „CSAK GONDOLKODÓ” KISZOLGÁLÓ ═══════════════════════════════════════════════════════

def test_csak_gondolkodo_kiszolgalo_400_utan_a_kapcsolo_lekerul_a_kulcs_marad(venice, monkeypatch):
    """MÉRVE 12-02: egy kulcs a GLM-et olyan kiszolgálóhoz vitte, amelyik a `disable_thinking`-et 400-zal dobja
    („GLM-5.3 is a thinking-only model; disabling thinking … is not supported”). Kulcs nélkül ez véletlenszerűen
    ugyanígy előfordul. A közös tölcsér önjavítása (`_SF_DROPPABLE_PARAMS`) leveszi a gondolkodás-kapcsolót és
    újrapróbál — ugyanazzal a kulccsal, tehát ugyanott, ahol a cache él."""
    import asyncio
    import httpx
    import server
    from tests.test_sf_selfheal import FakeResp, FakeSF

    async def _azonnal(_s):
        return None
    monkeypatch.setattr(asyncio, "sleep", _azonnal)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GLM53_CSERE", "0")      # 12-06: a GLM-5.3 helyén az Ergo — ez a teszt a GLM saját útját őrzi
    llm_kapu.sf_megszakito.alaphelyzet()
    fake = FakeSF([FakeResp(400, '{"error":"GLM-5.3 is a thinking-only model; disabling thinking '
                                 '(reasoning_effort=\'none\') is not supported."}'),
                   FakeResp(200, "", {"model": "z-ai-glm-5-3", "choices": [{"message": {"content": "kész"},
                                                                             "finish_reason": "stop"}],
                                      "usage": {"prompt_tokens": 3000, "completion_tokens": 5,
                                                "prompt_tokens_details": {"cached_tokens": 2048}},
                                      "cost": {"usd": 0.001}})])
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "teszt-kulcs")
    p = {**_body(model="zai-org/GLM-5.3"), "thinking": {"type": "disabled"}, "max_tokens": 2000}
    data, err, notes = asyncio.run(server.sf_chat(p, purpose="agora/komment/glm53"))
    assert err is None and data["choices"][0]["message"]["content"] == "kész"
    elso, masodik = fake.calls
    assert elso["venice_parameters"].get("disable_thinking") is True
    assert "disable_thinking" not in masodik["venice_parameters"]
    assert elso["prompt_cache_key"] == masodik["prompt_cache_key"]
    assert any("thinking" in n for n in notes)                           # kimondva
    assert vk.osszesito()["celok"]["agora/komment"]["cache_olvas"] == 2048
