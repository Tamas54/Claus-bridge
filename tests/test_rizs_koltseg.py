"""RIZS-KÖLTSÉG (12-02, Venice-költség 2. kör): az ai_task eszközei betöltő mögött, és a feladatonkénti keret.

Hálózat nélkül: a külső MCP-k helyett a `tests/test_rizs_eszkozok` hamis listája, a szolgáltató helyett hamis
`_sf_post_once` (a VALÓDI `sf_chat` fut, benne a horog).

  1. FELADATON KÍVÜL semmi nem változik (ai_query, megszólítás, recept: ugyanaz az objektum megy tovább).
  2. AZ AI_TASK HÍVÁSA a MAG-ot, a betöltőt és a feladat szerint előtöltött kategóriát kapja; a direktíva karcsú.
  3. KÉPESSÉG-ŐR: minden eszköz a MAG-ban vagy egy kategóriában van, és egy betöltő-hívás után a következő körben
     megjelenik; a direktíva minden sora a karcsú magban vagy egy útmutatóban van; az ismeretlen (új) eszköz megmarad;
     tiltott eszköz a betöltővel sem jöhet.
  4. A KERET: Claude-hívónál 60%-nál eszköz nélkül, 80%-nál megállás; a szintézis záró hívása a tartalékból; a
     jelentés kimondja („KERET ELFOGYOTT”); a cron, a Kommandant és a kikapcsolt keret érintetlen.
  5. VÉGIG (broadcast, valódi sf_chat): a betöltés a következő körben él, a keret a jelentésben áll.
"""
from __future__ import annotations

import asyncio
import contextvars
import json

import pytest

import llm_kapu
import rizs_koltseg as rk
import server
from tests.test_rizs_eszkozok import HAMIS_LISTA, T, kulso  # noqa: F401 — a külső MCP-k hamis listája

TELJES = server.SUBAGENT_TOOLS_DIRECTIVE


def _nevek(tools):
    return [t["function"]["name"] for t in tools or []]


def _osszes():
    return asyncio.run(server.subagent_tool_defs())


def _payload(tools, feladat="FELADAT: Bari-út márciusban\n\nLEÍRÁS: olcsó repülő és szállás 2 főre", extra=()):
    return {"model": "moonshotai/Kimi-K3.1-Pro",
            "messages": [{"role": "system", "content": "SZEREP." + TELJES + "\nVÉGE"},
                         {"role": "user", "content": feladat}, *extra],
            "tools": tools, "max_tokens": 2000}


def _feladatban(fv, *a, hivo="cli-claus", usd=0.0, **kw):
    """A `fv` egy új kontextusban fut, megnyitott ai_task-körrel (a valódi ai_task is a saját szálában nyitja)."""
    def futtat():
        sz = llm_kapu.Szamla()
        sz.usd = usd
        f = rk.feladat_nyit(77, sz, hivo)
        return fv(*a, **kw), f
    return contextvars.copy_context().run(futtat)


#: az éles készlet (Brave-MCP és StatData bekötve: 15 statikus + 6 külső = 21 eszköz) és az éles direktíva
ELES_DEFS = [server.WEB_SEARCH_TOOL_DEF, server.ECHOLOT_QUERY_TOOL_DEF, server.ECHOLOT_MCP_TOOL_DEF,
             server.WEB_FETCH_TOOL_DEF, __import__("utazas").UTAZAS_DEF, server.WEB_SCRAPE_TOOL_DEF,
             server.BRAVE_SEARCH_TOOL_DEF, server.BRAVE_SCRAPE_TOOL_DEF, server.BRAVE_SCRAPE_ROBUST_TOOL_DEF,
             server.BRAVE_LOGIN_TOOL_DEF, server.BRAVE_ACTION_TOOL_DEF, server.STATDATA_YFINANCE_TOOL_DEF,
             server.STATDATA_FETCH_TOOL_DEF, server.STATDATA_SEARCH_TOOL_DEF, server.STATDATA_MNB_RATES_TOOL_DEF]
ELES_DIREKTIVA = (server._SUBAGENT_TOOLS_DIRECTIVE_BASE + server._SUBAGENT_STATDATA_DIRECTIVE
                  + server._SUBAGENT_KULSO_DIRECTIVE + server._SUBAGENT_TOOLS_DIRECTIVE_TAIL)


@pytest.fixture
def eles(monkeypatch, kulso):
    """Az éles készlet és direktíva (a tesztkörnyezetben a Brave-MCP és a StatData nincs bekötve)."""
    monkeypatch.setattr(server, "SUBAGENT_TOOL_DEFS", list(ELES_DEFS))
    rk.direktiva_bejegyez(ELES_DIREKTIVA)
    yield ELES_DIREKTIVA
    rk.direktiva_bejegyez(server.SUBAGENT_TOOLS_DIRECTIVE)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for v in ("RIZS_ESZKOZ_BETOLTO", "AI_TASK_KERET_USD"):
        monkeypatch.delenv(v, raising=False)
    rk.alaphelyzet()


# ══ 1. FELADATON KÍVÜL ═════════════════════════════════════════════════════════════════════════════════════════

def test_feladaton_kivul_a_keres_valtozatlan(kulso):
    p = _payload(_osszes())
    q, hiba = rk.kapu(p, "ai_query/kimi")
    assert q is p and hiba is None


def test_kikapcsolva_a_keres_valtozatlan(kulso, monkeypatch):
    monkeypatch.setenv("RIZS_ESZKOZ_BETOLTO", "0")
    monkeypatch.setenv("AI_TASK_KERET_USD", "0")
    p = _payload(_osszes())
    (q, hiba), _ = _feladatban(rk.kapu, p)
    assert q is p and hiba is None


# ══ 2. AZ AI_TASK HÍVÁSA ═══════════════════════════════════════════════════════════════════════════════════════

def test_a_mag_a_betolto_es_az_elotoltott_kategoria(eles):
    teljes = _osszes()
    p = _payload(teljes)
    p["messages"][0]["content"] = "SZEREP." + eles + "\nVÉGE"
    (q, _), _ = _feladatban(rk.kapu, p)
    utazas = [n for n in ("utazas", "trivago") if n in _nevek(teljes)]          # az `utazas` a Brave-MCP-vel él
    assert "trivago" in utazas
    assert _nevek(q["tools"]) == ["web_search", "echolot_query", "echolot", "web_fetch", rk.BETOLTO_NEV, *utazas]
    rendszer = q["messages"][0]["content"]
    assert eles not in rendszer and rk.karcsu_direktiva() in rendszer
    assert rendszer.startswith("SZEREP.") and rendszer.endswith("\nVÉGE")
    assert "brave_scrape_robust" not in rendszer and "eszkoztar" in rendszer
    elotte = len(json.dumps(teljes, ensure_ascii=False)) + len(eles)
    utana = len(json.dumps(q["tools"], ensure_ascii=False)) + len(rk.karcsu_direktiva())
    assert utana < elotte * 0.6
    assert rk.osszesito()["szukites"] == 1


def test_szandek_csak_a_feladat_szovegebol():
    """A hurok eszköz-eredménye (al-agent anyaga) nem tölt elő: csak a feladat része számít."""
    msgs = [{"role": "user", "content": "FELADAT: makró-elemzés az inflációról\n\nELŐZŐ TOOL EREDMÉNYEK:\n"
                                        "[web_search: x]\ngyógyszer, Ptk., hotel, crawl"}]
    assert rk.szandek(rk._feladat_szovege(msgs)) == ["adat"]
    assert rk.szandek("FELADAT: Bari-út 2027 március/április, 2 fő, 4–7 nap\n\nLEÍRÁS: olcsó repülőjárat és "
                      "szállás") == ["utazas"]
    assert rk.szandek("FELADAT: Bari-út 2027 március/április") == []    # a szintézis a feladat betöltéseit kapja
    assert rk.szandek("A Ptk. módosítása: mit mond a Kúria, és hatályos-e már a rendelet?") == ["jog"]
    assert rk.szandek("Elég egy ár forintban.") == []                     # egy találat nem tölt elő (mérve: #622)
    sok = "echolot crawl scrape inflacio makro elorejelzes jog birosag torveny studio docx pptx repulo szallas"
    assert len(rk.szandek(sok)) == rk.ELOTOLT_MAX


def test_osszefuzott_eredmeny_hivott_eszkoze_es_a_jel_betolt(eles):
    teljes = _osszes()
    feladat = ("FELADAT: elemzés\n\nELŐZŐ TOOL EREDMÉNYEK:\n[brave_scrape: https://x]\nszöveg\n"
               "[eszkoztar round-2: ]\n" + rk.JEL.format("jog") + " Betöltve")
    (q, _), _ = _feladatban(rk.kapu, _payload(teljes, feladat))
    nevek = _nevek(q["tools"])
    assert {"brave_scrape", "web_scrape", "lexonomics"} <= set(nevek) and "medical" not in nevek
    assert nevek.index(rk.BETOLTO_NEV) < nevek.index("web_scrape")     # a betöltött a lista végén (cache-előtag)


# ══ 3. KÉPESSÉG-ŐR ═════════════════════════════════════════════════════════════════════════════════════════════

def test_minden_eszkoz_a_magban_vagy_egy_kategoriaban(eles):
    nevek = set(_nevek(_osszes()))
    assert len(nevek) == 21
    kategoriaban = {n for v in rk.KATEGORIAK.values() for n in v[1]}
    assert nevek <= set(rk.MAG) | kategoriaban, nevek - set(rk.MAG) - kategoriaban
    assert not kategoriaban & server.SUBAGENT_TILTOTT and not set(rk.MAG) & server.SUBAGENT_TILTOTT
    assert rk.BETOLTO_NEV in server.SUBAGENT_TOOL_NAMES and rk.BETOLTO_NEV not in server.SUBAGENT_TILTOTT


@pytest.mark.parametrize("kat", list(rk.KATEGORIAK))
def test_minden_kategoria_egy_betolto_hivasnyira(kat, eles):
    """A modell betölti a kategóriát (tool-üzenetként jön vissza) → a következő kérésben ott vannak az eszközei."""
    teljes = _osszes()
    eredmeny = asyncio.run(server._dispatch_subagent_tool(rk.BETOLTO_NEV, {"kategoriak": [kat]}))
    assert eredmeny.startswith(rk.JEL.format(kat))
    extra = ({"role": "assistant", "content": "", "tool_calls": [{"id": "b1", "type": "function", "function": {
        "name": rk.BETOLTO_NEV, "arguments": json.dumps({"kategoriak": [kat]})}}]},
             {"role": "tool", "tool_call_id": "b1", "content": server._cap_tool_result(rk.BETOLTO_NEV, eredmeny)})
    (q, _), _ = _feladatban(rk.kapu, _payload(teljes, "FELADAT: x", extra))
    vart = {n for n in rk.KATEGORIAK[kat][1] if n in _nevek(teljes)}
    assert vart and vart <= set(_nevek(q["tools"])), kat
    assert not set(_nevek(q["tools"])) & server.SUBAGENT_TILTOTT


def test_a_direktiva_minden_sora_megmarad(eles):
    vegyes = rk.karcsu_direktiva() + "\n" + "\n".join(rk.utmutato(k) for k in rk.KATEGORIAK)
    for sor in eles.split("\n"):
        assert sor in vegyes, sor[:80]
    assert "AMI NEKED NEM ELÉRHETŐ" in rk.karcsu_direktiva() and "ADAT-PONTOSSÁG" in rk.karcsu_direktiva()
    assert "brave_scrape_robust" in rk.utmutato("bongeszo") and "ANTI-BOT FALLBACK" in rk.utmutato("bongeszo")
    assert "series-id" in rk.utmutato("adat") and "`makronom`" in rk.utmutato("adat")


def test_ismeretlen_uj_eszkoz_megmarad(kulso):
    uj = {"type": "function", "function": {"name": "uj_eszkoz", "description": "holnapi", "parameters": {}}}
    (q, _), _ = _feladatban(rk.kapu, _payload(_osszes() + [uj], "FELADAT: x"))
    assert "uj_eszkoz" in _nevek(q["tools"])


def test_a_betolto_rossz_kategoriara_kimondja_a_listat():
    assert "ismeretlen" in rk.betolt({"kategoriak": ["gmail"]}) and "utazas" in rk.betolt({"kategoriak": ["gmail"]})
    assert rk.betolt({"kategoria": "jog, gmail"}).startswith(rk.JEL.format("jog"))
    assert "adj meg" in rk.betolt({})


# ══ 4. A KERET ═════════════════════════════════════════════════════════════════════════════════════════════════

def _keret_hivas(usd, *, hivo="cli-claus", tools=True, szintezis=False, ketszer=False):
    def fv():
        if szintezis:
            rk.szintezis()
        p = {"model": "moonshotai/Kimi-K3.1-Pro", "messages": [{"role": "user", "content": "FELADAT: x"}]}
        if tools:
            p["tools"] = [{"type": "function", "function": {"name": "web_search", "parameters": {}}}]
        egy = rk.kapu(p)
        ket = rk.kapu(p) if ketszer else None
        return egy, ket, rk.keret_jegyzet("SZINTÉZIS")
    return _feladatban(fv, hivo=hivo, usd=usd)


def test_a_keret_alatt_minden_megy():
    ((q, hiba), _, jegyzet), f = _keret_hivas(0.0)
    assert hiba is None and "tools" in q and jegyzet == "SZINTÉZIS" and f.keret == 0.5


def test_a_keret_60_szazalekanal_eszkoz_nelkul_megy_a_zaro_keressel():
    ((q, hiba), _, jegyzet), f = _keret_hivas(0.31)
    assert hiba is None and "tools" not in q and f.eszkoz_levett == 1
    assert q["messages"][-1]["content"].startswith("[A feladat költségkerete ($0.50) a végéhez ért")
    assert "KERET ELFOGYOTT" in jegyzet and "megállás, nem hiba" in jegyzet and "$0.310" in jegyzet


def test_a_hatar_folott_a_zaro_hivas_meg_jar_utana_nem_indul_tobb():
    """A párhuzamos ügynökök egy lépésben átléphetik a sávot: a gyűjtött anyagból akkor is írhatnak (egy záró hívás),
    a második hívás már nem indul."""
    ((q, hiba), (q2, hiba2), jegyzet), f = _keret_hivas(0.45, ketszer=True)
    assert hiba is None and "tools" not in q and q["messages"][-1]["content"].startswith("[A feladat költségkerete")
    assert hiba2["code"] == "keret_elfogyott" and "megállás, nem hiba" in hiba2["message"] and f.elutasitva == 1
    assert "1 hívás nem indult el" in jegyzet


def test_a_zaro_hivas_hivonkent_jar():
    def fv():
        p = {"model": "m", "messages": [{"role": "user", "content": "x"}], "tools": [{"type": "function",
             "function": {"name": "web_search", "parameters": {}}}]}
        return [rk.kapu(dict(p), cel)[1] for cel in ("ai_task/kimi", "ai_task/deepseek", "ai_task/kimi",
                                                     "agent_with_tools/m/round1", "agent_with_tools/m/round2")]
    hibak, f = _feladatban(fv, usd=0.45)
    assert [h is None for h in hibak] == [True, True, False, True, False]


def test_a_szintezis_zaro_hivasa_a_tartalekbol_jar_egyszer():
    ((q, hiba), (q2, hiba2), jegyzet), f = _keret_hivas(0.6, szintezis=True, ketszer=True)
    assert hiba is None and "tools" not in q and "szintezis:" in " ".join(f.zarok)
    assert hiba2["code"] == "keret_elfogyott"
    assert "a szintézis a tartalékból készült" in jegyzet


@pytest.mark.parametrize("hivo", ["cron-scheduler", "kommandant", "recipe-system", "pyramid-vita#3"])
def test_nem_claude_hivonal_nincs_keret(hivo):
    ((q, hiba), _, jegyzet), f = _keret_hivas(5.0, hivo=hivo)
    assert hiba is None and "tools" in q and f.keret == 0 and jegyzet == "SZINTÉZIS"


def test_a_keret_kapcsoloja(monkeypatch):
    monkeypatch.setenv("AI_TASK_KERET_USD", "0")
    assert _keret_hivas(5.0)[1].keret == 0
    monkeypatch.setenv("AI_TASK_KERET_USD", "1,5")
    ((q, hiba), _, _), f = _keret_hivas(0.8)
    assert f.keret == 1.5 and hiba is None and "tools" in q
    monkeypatch.setenv("AI_TASK_KERET_USD", "zagyva")
    assert rk.keret_usd() == rk.KERET_ALAP


def test_a_horog_nem_dob():
    assert rk.kapu("nem szótár") == ("nem szótár", None)
    ((q, hiba), _), _ = _feladatban(lambda: (rk.kapu({"messages": None, "tools": "x"}), None))
    assert hiba is None


# ══ 5. VÉGIG: BROADCAST A VALÓDI SF_CHAT-TEL ═══════════════════════════════════════════════════════════════════

@pytest.fixture
def posta(monkeypatch, kulso):
    """A szolgáltató helyett: a kérés teste naplózva, a válasz ügynökönként forgatókönyvből (különben sima szöveg)."""
    keresek = []
    forgatokonyv: dict[str, list] = {}

    async def post(client, payload, api_key=""):
        keresek.append(json.loads(json.dumps(payload, default=str)))
        ki = next((k for k in forgatokonyv if k in json.dumps(payload["messages"][0], ensure_ascii=False)), None)
        msg = (forgatokonyv[ki].pop(0) if ki and forgatokonyv[ki] else
               {"role": "assistant", "content": "## Eredmény\n" + "Márc. 5–9., 153 011 Ft 2 főre. " * 30})
        return {"choices": [{"message": msg, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
                "model": payload.get("model"), "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
                "cost": {"usd": 0.03}}, None

    async def web(q, engine="auto"):
        return f"találat: {q}"
    monkeypatch.setattr(server, "_sf_post_once", post)
    monkeypatch.setattr(server, "_sf_budget_remember", lambda *a, **k: None)
    monkeypatch.setattr(server, "_sf_keys", lambda: ["k"])
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    monkeypatch.setattr(server, "_web_search", web)
    monkeypatch.setattr(server, "build_agent_context", lambda agent_id, **kw: f"ÜGYNÖK:{agent_id}")
    monkeypatch.setattr(server, "pyramid_store_result", lambda **kw: None, raising=False)

    async def push(*a, **k):
        return None
    monkeypatch.setattr(server, "_telegram_push", push)
    return keresek, forgatokonyv


def _ai_task(hivo, leiras="olcsó repülő és szállás 2 főre"):
    c = server.get_db()
    tid = c.execute("INSERT INTO ai_tasks (title, description, assigned_by, created_at) VALUES "
                    "('Bari-út', ?, ?, '2026-12-02')", (leiras, hivo)).lastrowid
    c.commit()
    c.close()
    asyncio.run(server._execute_ai_task(tid, "Bari-út", leiras, "", hivo))
    c = server.get_db()
    try:
        return {r["agent"]: r["content"] for r in c.execute(
            "SELECT agent, content FROM ai_task_results WHERE task_id = ?", (tid,)).fetchall()}
    finally:
        c.close()


def _hivas(nev, args, i):
    return {"id": f"c{i}", "type": "function", "function": {"name": nev, "arguments": json.dumps(args)}}


def test_broadcast_a_betoltott_kategoria_a_kovetkezo_korben_el(posta):
    keresek, forgatokonyv = posta
    forgatokonyv["ÜGYNÖK:kimi"] = [
        {"role": "assistant", "content": "", "tool_calls": [_hivas(rk.BETOLTO_NEV, {"kategoriak": ["jog"]}, 1)]},
        {"role": "assistant", "content": "", "tool_calls": [_hivas("web_search", {"query": "Bari"}, 2)]}]
    eredmeny = _ai_task("cli-claus")
    kimi = [k for k in keresek if "ÜGYNÖK:kimi" in k["messages"][0]["content"]]
    utazas = [n for n in ("utazas", "trivago") if n in _nevek(_osszes())]
    assert _nevek(kimi[0]["tools"]) == ["web_search", "echolot_query", "echolot", "web_fetch", rk.BETOLTO_NEV, *utazas]
    assert "lexonomics" in _nevek(kimi[1]["tools"])                     # a betöltött kategória a következő körben
    assert all(TELJES not in k["messages"][0]["content"] for k in keresek)
    for ugynok in ("deepseek", "glm5"):
        elso = next(k for k in keresek if f"ÜGYNÖK:{ugynok}" in k["messages"][0]["content"])
        assert "trivago" in _nevek(elso["tools"]) and "lexonomics" not in _nevek(elso["tools"])
    assert "KERET ELFOGYOTT" not in eredmeny["szintézis"]                # 0,03 $/hívás: messze a keret alatt


def test_broadcast_keret_elfogy_a_jelentes_kimondja(posta, monkeypatch):
    keresek, forgatokonyv = posta
    monkeypatch.setenv("AI_TASK_KERET_USD", "0.15")
    for u in ("kimi", "deepseek", "glm5"):     # mind az öt körben eszközt hívnának
        forgatokonyv[f"ÜGYNÖK:{u}"] = [{"role": "assistant", "content": "",
                                         "tool_calls": [_hivas("web_search", {"query": f"q{i}"}, i)]}
                                        for i in range(6)]
    eredmeny = _ai_task("web-claus")
    assert "KERET ELFOGYOTT — megállás, nem hiba" in eredmeny["szintézis"]
    assert any("tools" not in k and "költségkerete" in k["messages"][-1]["content"] for k in keresek)


def test_broadcast_cron_hivonak_nincs_kerete(posta, monkeypatch):
    keresek, forgatokonyv = posta
    monkeypatch.setenv("AI_TASK_KERET_USD", "0.01")
    eredmeny = _ai_task("cron-scheduler")
    assert "KERET" not in eredmeny["szintézis"] and all("költségkerete" not in json.dumps(k, ensure_ascii=False)
                                                        for k in keresek)
