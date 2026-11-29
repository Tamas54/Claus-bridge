"""LEUTNANT (2026-11-30) — a Kommandant hadnagya: állandó ügynök Claude Sonnettel, a Feldwebel gépezetével.

A Kommandant: „a Sonnet okos ám, lehet azt is használni … lehetne még egy állandó ügynök mondjuk Sonnettel —
általános feladatokra.” A sor: Kommandant → Leutnant → Feldwebel.

Amit ez a fájl őriz:
  1. a négy megszólítási út (Telegram, kabin, @-említés, dispatch / recept) a Leutnanthoz visz;
  2. Sonnet válaszol, a Leutnant saját magjával, előzményével, fejével;
  3. SiliconFlow-ra semmi nem megy — kiesésnél sem, és a Leutnant munkája a szintézisen át sem;
  4. a rizsrakéták és a cli-Claus útja változatlan, a Feldwebel stabil előtagja nem nőtt;
  5. háttérkörben (nincs a Kommandant szava) kifelé ható lépés a nem élesített kapu mellett nem fut.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time

import pytest
from anthropic.types.beta import BetaMessage

import cimzett
import leutnant
import llm_kapu
import nyom
import tanulo
from tests.test_karcsu import STABIL_PLAFON, TIPIKUS_PLAFON, _db, _kulso_defs, becsles

SONNET = "claude-sonnet-5-5"


def _run(c):
    return asyncio.run(c)


def _msg(szoveg="Rendben, Kommandant: a forint 391,2.", model=SONNET, stop="end_turn", content=None):
    return BetaMessage.model_validate({
        "id": "msg_teszt", "type": "message", "role": "assistant", "model": model,
        "content": content or [{"type": "text", "text": szoveg}], "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 0,
                  "cache_creation_input_tokens": 0}})


class HamisAnthropic:
    """Az `llm_kapu._kuld` helyére: sorban adja a válaszokat (vagy kivételt), a kérés-kwargokat naplózza."""

    def __init__(self, valaszok):
        self.valaszok, self.hivasok = list(valaszok), []

    async def __call__(self, kw):
        self.hivasok.append(json.loads(json.dumps(kw, default=str)))
        r = self.valaszok.pop(0) if self.valaszok else _msg()
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def kor(tmp_path, monkeypatch):
    """A Feldwebel-gépezet hamis kapukkal: a SiliconFlow-kapu (`ctx.llm_chat`) naplóz, az Anthropic hamis."""
    import feldwebel as fw
    import futar_kliens
    from feldwebel import BridgeContext, responder
    get_db = _db(tmp_path)
    allapot = {"push": [], "sf": [], "anthropic": HamisAnthropic([])}

    async def sf_kapu(payload, purpose="", **kw):
        allapot["sf"].append(purpose)
        return {"model": "deepseek-ai/DeepSeek-V4-Pro", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "SiliconFlow válasza."}}]}, None, []

    async def push(s):
        allapot["push"].append(s)

    async def kulso():
        return _kulso_defs()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=sf_kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    monkeypatch.setattr(llm_kapu, "_kuld", allapot["anthropic"])
    allapot["get_db"] = get_db
    allapot["responder"] = responder
    return allapot


# ══ 1. MEGSZÓLÍTÁS ═══════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg,elvart", [
    ("Leutnant, nézd meg a forintot", "leutnant"),
    ("Hadnagy, mi a helyzet?", "leutnant"),
    ("@leutnant nézd meg", "leutnant"),
    ("Leutnantnak: készíts táblázatot", "leutnant"),
    ("Kérdezd meg a hadnagyot a forintról", "leutnant"),
    ("Kimi, mit gondolsz?", "kimi"),                 # a rizsrakéták változatlanok
    ("cli-Claus, látod ezt?", "claus"),              # a gépi Claus változatlan
    ("Feldwebel, mi a helyzet?", "feldwebel"),
    ("mit mondott tegnap a Leutnant?", None),        # említés, nem megszólítás
    ("hadnagyok voltak a csatában", None),
])
def test_megszolitas(szoveg, elvart):
    assert cimzett.cimzett(szoveg) == elvart


def test_a_megszolitas_lejon_a_feladatrol():
    assert leutnant.tiszta_szoveg("Leutnant, nézd meg a forintot") == "nézd meg a forintot"
    assert leutnant.tiszta_szoveg("@leutnant nézd meg") == "nézd meg"
    assert leutnant.tiszta_szoveg("nézd meg ezt @leutnant, kérlek") == "nézd meg ezt kérlek"
    assert leutnant.tiszta_szoveg("Kérdezd meg a hadnagyot: x") == "Kérdezd meg a hadnagyot: x"
    assert cimzett.fejlec("leutnant", SONNET) == "⭐ <b>LEUTNANT</b> · Sonnet 5.5"


# ══ 2. A KAPU: Sonnet, csak Claude ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("cel", ["leutnant/telegram", "leutnant/dispatch", "leutnant/broadcast", "leutnant/mention",
                                 "leutnant/ai_query"])
def test_a_szint_tabla_mindig_sonnetet_ad(cel):
    """A „dispatch” szó a cél végén sem viszi Opusra (a `cel_okos` sor elé kerül), és a rövid kérés sem Haikura."""
    szint, indok = llm_kapu.szint_valaszt({"messages": [{"role": "user", "content": "szia"}]}, cel)
    assert (szint, indok) == ("kozep", "leutnant")
    assert llm_kapu.SZINTEK[szint]["modell"] == SONNET == leutnant.modell()


@pytest.mark.parametrize("cel,payload", [
    ("leutnant/telegram", {}), ("dispatch/leutnant", {}), ("agent_with_tools/leutnant/round0", {}),
    ("bridge/mention/leutnant", {}), ("teszt", {"model": "leutnant"}),
])
def test_a_leutnant_minden_kore_szemelyes(cel, payload):
    assert llm_kapu.szemelyes({"messages": [], **payload}, cel)
    assert llm_kapu.nevesitett_ugynok(cel) is None     # nem SiliconFlow-ügynök


def test_a_rizsraketak_nem_lettek_szemelyesek():
    for cel in ("telegram/chat/kimi", "dispatch/glm5", "ai_task/deepseek", "feldwebel/telegram"):
        assert not llm_kapu.szemelyes({"messages": [{"role": "user", "content": "x"}]}, cel), cel
    assert llm_kapu.nevesitett_ugynok("telegram/chat/kimi") == "kimi"


def test_a_tanulo_nem_viheti_le():
    assert tanulo.vedett(nyom.osztalyoz("leutnant/telegram", "mi a helyzet a forinttal?"))
    assert not tanulo.vedett(nyom.osztalyoz("feldwebel/telegram", "mi a helyzet a forinttal?"))


def test_sf_chat_a_leutnantot_kieseskor_sem_kuldi_siliconflowra(monkeypatch):
    import server
    from tests.test_csonkolas_letra import _valasz  # noqa: F401
    kert = []

    async def post(client, body, key=""):
        kert.append(body)
        return {"choices": [{"message": {"content": "SF"}, "finish_reason": "stop"}], "model": body["model"]}, None
    monkeypatch.setattr(server, "_sf_post_once", post)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    p = {"model": "leutnant", "messages": [{"role": "user", "content": "x"}], "max_tokens": 100}
    # nincs Anthropic-kulcs → kimondott hiba
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose="dispatch/leutnant"))
    assert data is None and err["code"] == "szemelyes_adat" and kert == []

    # az Anthropic kiesik → hiba, nem SiliconFlow
    async def chat(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, []
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", chat)
    data, err, notes = _run(server.sf_chat(p, purpose="agent_with_tools/leutnant/round0"))
    assert data is None and err["code"] == "overloaded" and kert == []
    assert any("SiliconFlow-ra nem esik" in n for n in notes)


def test_kapun_bejegyzett_kapu_nelkul_sem_megy_kozvetlen_siliconflowra(monkeypatch):
    monkeypatch.setattr(llm_kapu, "_KAPU", None)

    async def tilos(*a, **k):
        raise AssertionError("a Leutnant kérése nem mehet a közvetlen SiliconFlow-útra")
    monkeypatch.setattr(llm_kapu, "_kozvetlen_sf", tilos)
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(llm_kapu.kapun({"messages": [{"role": "user", "content": "x"}]}, purpose="leutnant/x"))
    assert data is None and err["code"] == "szemelyes_adat"


# ══ 3. BESZÉLGETÉS: Telegram / kabin → Sonnet, saját előzmény, saját fej ════════════════════════════════════════

def test_sonnet_valaszol_a_leutnant_magjaval_es_sajat_elozmennyel(kor):
    valasz = _run(leutnant.respond("Leutnant, mi a helyzet a forinttal?", "42"))
    assert valasz.startswith("Rendben, Kommandant")
    h = kor["anthropic"].hivasok
    assert h and all(x["model"] == SONNET for x in h)
    rendszer = h[0]["system"][0]["text"]
    assert rendszer.startswith("Te a Leutnant vagy") and "A LEUTNANT MUNKARENDJE" in rendszer
    assert "Te a Feldwebel vagy" not in rendszer
    assert kor["sf"] == []                                   # a SiliconFlow-kapu egyszer sem kapott hívást
    assert kor["push"][-1].startswith("⭐ <b>LEUTNANT</b> · Sonnet 5.5")
    c = kor["get_db"]()
    sajat = c.execute("SELECT role, content FROM telegram_history WHERE chat_id = 'leutnant:42' ORDER BY id").fetchall()
    assert [tuple(r) for r in sajat] == [("user", "mi a helyzet a forinttal?"), ("assistant", valasz)]
    assert c.execute("SELECT COUNT(*) FROM telegram_history WHERE chat_id = '42'").fetchone()[0] == 8   # a Feldwebelé
    sor = c.execute("SELECT sender, recipient, subject FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    assert sor["sender"] == "leutnant" and sor["recipient"] == "kommandant"
    assert sor["subject"].startswith(f"Re: Leutnant válasz · modell={SONNET}")
    c.close()


def test_anthropic_kieseskor_hiba_es_nem_siliconflow(kor):
    kor["anthropic"].valaszok = [RuntimeError("529 overloaded")] * 3
    assert _run(leutnant.respond("Leutnant, nézd meg a forintot", "42")) == ""
    assert kor["sf"] == []
    hiba = next(p for p in kor["push"] if "API hiba" in p)
    assert "<b>LEUTNANT</b>" in hiba and "csak Claude-on fut" in hiba


def test_kulcs_nelkul_ki_sem_probalja(kor, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert _run(leutnant.respond("Leutnant, szia", "42")) == ""
    assert kor["anthropic"].hivasok == [] and kor["sf"] == []
    assert "nincs Anthropic-kulcs" in kor["push"][-1] and "SiliconFlow-ra nem váltok" in kor["push"][-1]


def test_a_feldwebel_kore_valtozatlan(kor):
    """A Feldwebel továbbra is a közös kapun megy (ott dől el Anthropic / SiliconFlow), a saját fejével."""
    _run(kor["responder"].respond("mi a helyzet a forinttal?", "42"))
    assert kor["sf"] == ["feldwebel/telegram"] and kor["anthropic"].hivasok == []
    assert kor["push"][-1].startswith("🪖 <b>FELDWEBEL</b>")


# ══ 4. HÁTTÉRKÖR: említés, dispatch, recept ═════════════════════════════════════════════════════════════════════

def test_a_hatterkor_sonnet_nincs_telegram_nincs_elozmeny_es_sajat_nyoma(kor):
    e = _run(leutnant.feladat("Foglald össze a forint heti mozgását.", forras="dispatch", beszelgetes="teszt:lt1"))
    assert e.hiba is None and e.szoveg.startswith("Rendben") and e.modell == SONNET
    assert all(x["model"] == SONNET for x in kor["anthropic"].hivasok) and kor["sf"] == []
    assert kor["push"] == []                                  # háttérben nincs Telegram-kiírás
    c = kor["get_db"]()
    assert c.execute("SELECT COUNT(*) FROM telegram_history WHERE chat_id LIKE 'leutnant:%'").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    c.close()
    n = nyom.nyomtar().utolso("teszt:lt1")
    assert n is not None and n.cel == "leutnant/dispatch" and n.csak_claude and n.osztaly.startswith("leutnant|")


def test_a_hatterkor_hibaja_tipizalt_es_nem_siliconflow(kor):
    kor["anthropic"].valaszok = [RuntimeError("529 overloaded")] * 3
    e = _run(leutnant.feladat("x", forras="dispatch"))
    assert e.szoveg == "" and "API hiba" in e.hiba and "<b>" not in e.hiba and kor["sf"] == []
    assert _run(leutnant.uzenetekbol([{"role": "user", "content": "x"}])).startswith("ERROR: Leutnant — ")


def test_hatterkorben_a_kifele_hato_lepes_nem_fut(kor, monkeypatch):
    """Nincs a Kommandant szava: a nem élesített kapu mellett (árnyék, ki) a küldés nem fut, az olvasás igen;
    élesítve a bizalmi kapu dönt (háttérkörrel, a Leutnant forrásával)."""
    responder = kor["responder"]
    from feldwebel import get_ctx
    futott = []

    async def nyers(name, args, ctx, kor_=None, **kw):
        futott.append(name)
        return json.dumps({"ok": True})
    monkeypatch.setattr(responder, "_execute_tool_nyers", nyers)
    hatter = {"chat_id": "leutnant:hatter:dispatch", "text": "x", "szerep": "leutnant", "hatter": True}
    r = _run(responder._execute_tool("send_email", {"to": "a@b.hu", "subject": "s", "body": "b"}, get_ctx(),
                                     kor=hatter))
    assert "háttérkörben (leutnant)" in json.loads(r)["error"] and futott == []
    _run(responder._execute_tool("list_tasks", {}, get_ctx(), kor=hatter))
    assert futott == ["list_tasks"]

    monkeypatch.setenv("BIZALOM_MOD", "el")
    latott = []

    async def kapu(muvelet, args, kor_fv, vegrehajt, **kw):
        latott.append((muvelet, kor_fv()))
        return "a kapu döntött"
    monkeypatch.setattr(responder._bizalom, "kapu", kapu)
    assert _run(responder._execute_tool("send_email", {"to": "a@b.hu"}, get_ctx(), kor=hatter)) == "a kapu döntött"
    assert latott[0][1].hatter and latott[0][1].forras == "leutnant"


def test_hatterkorben_a_naptar_csak_javaslat(kor, monkeypatch):
    responder = kor["responder"]
    from feldwebel import get_ctx
    monkeypatch.setattr(responder._jovahagyas, "azonnal_irhat", lambda *a: True)   # „igen” lenne a szöveg
    monkeypatch.setattr(responder._jovahagyas, "javasol", lambda get_db, chat_id, adat: 77)
    r = json.loads(_run(responder._execute_tool_nyers(
        "calendar_create", {"summary": "Megbeszélés", "start_time": "2026-12-01T10:00"}, get_ctx(),
        {"chat_id": "leutnant:hatter:dispatch", "text": "igen", "hatter": True})))
    assert r["status"] == "jovahagyasra_var" and r["draft_id"] == 77


# ══ 5. A SZERVER ÚTJAI ══════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def szerver(get_db, monkeypatch):
    import server
    pushok, hivott = [], {"leutnant": [], "feldwebel": [], "rizs": []}

    async def push(s):
        pushok.append(s)

    async def lt(text, chat_id):
        hivott["leutnant"].append((text, chat_id))
        return "a Leutnant válasza"

    async def fw(text, chat_id, *a, **k):
        hivott["feldwebel"].append(text)
        return "a Feldwebel válasza"

    async def rizs(model_id, messages, *, purpose=""):
        hivott["rizs"].append(purpose)
        return "Kimi válasza", {"model": model_id}, None, [], []

    async def tilos(*a, **k):
        raise AssertionError("a Faber-szándékfelismerő nem futhat a Leutnantnak szóló üzenetre")
    from feldwebel import responder
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "get_db", get_db)
    monkeypatch.setattr(server.leutnant, "respond", lt)
    monkeypatch.setattr(responder, "respond", fw)
    monkeypatch.setattr(server, "_rizs_eszkozhurok", rizs)
    monkeypatch.setattr(server, "build_agent_context", lambda **kw: "SYS")
    monkeypatch.setattr(server, "pyramid_store_result", lambda **kw: None, raising=False)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    monkeypatch.setattr(server, "PYRAMID_ENABLED", True)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    return server, hivott, pushok, tilos


@pytest.mark.parametrize("szoveg", ["Leutnant, nézd meg a forintot", "Hadnagy, nézd meg a forintot",
                                    "@leutnant nézd meg a forintot"])
def test_telegramon_a_leutnanthoz_megy(szerver, monkeypatch, szoveg):
    server, hivott, _, tilos = szerver
    monkeypatch.setattr(server.faber_relay, "szandek", tilos)
    _run(server._handle_telegram_message(szoveg, "42"))
    assert hivott["leutnant"] == [(szoveg, "42")] and hivott["feldwebel"] == [] and hivott["rizs"] == []
    n = nyom.nyomtar().utolso("telegram:42")
    assert n.cel == "leutnant/telegram" and n.csak_claude and n.osztaly.startswith("leutnant|")
    assert not n.jelek.get("ures")                            # a kimondott válasz a kör válasza


def test_a_rizsraketak_es_a_feldwebel_utja_valtozatlan(szerver, monkeypatch):
    server, hivott, _, _ = szerver

    async def nincs_faber(*a, **k):
        return None
    monkeypatch.setattr(server.faber_relay, "szandek", nincs_faber)
    _run(server._handle_telegram_message("Kimi, mit gondolsz a forintról?", "42"))
    assert hivott["rizs"] == ["telegram/chat/kimi"] and hivott["leutnant"] == []
    _run(server._handle_telegram_message("mi a helyzet a forinttal?", "42"))
    assert hivott["feldwebel"] == ["mi a helyzet a forinttal?"] and hivott["leutnant"] == []


def test_a_cli_claus_utja_valtozatlan(szerver):
    server, hivott, pushok, _ = szerver
    c = server.get_db()
    c.execute("CREATE TABLE IF NOT EXISTS heartbeats (instance TEXT PRIMARY KEY, last_seen TEXT NOT NULL, "
              "session_info TEXT, last_activity_source TEXT)")
    c.commit()
    c.close()
    _run(server._handle_telegram_message("cli-Claus, írd meg a Leutnantnak is", "42"))
    assert hivott["leutnant"] == [] and "🖥 <b>CLAUS · a gépen</b>" in pushok[-1]
    c = server.get_db()
    assert c.execute("SELECT recipient FROM messages ORDER BY id DESC LIMIT 1").fetchone()[0] == "cli-claus"
    c.close()


def test_kikapcsolt_gepezetnel_sem_megy_mas_modellhez(szerver, monkeypatch):
    server, hivott, pushok, tilos = szerver
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", False)
    monkeypatch.setattr(server.faber_relay, "szandek", tilos)
    _run(server._handle_telegram_message("Leutnant, szia", "42"))
    assert hivott == {"leutnant": [], "feldwebel": [], "rizs": []}
    assert "nem érhető el" in pushok[-1]


def test_az_emlitesre_a_leutnant_valaszol_a_kuldonek(szerver, monkeypatch):
    server, _, _, _ = szerver
    kapott = []

    async def feladat(szoveg, **kw):
        kapott.append((szoveg, kw))
        return leutnant.Eredmeny(szoveg="Megnéztem: a forint 391,2.", modell=SONNET, eszkozok=["mnb_rates"])
    monkeypatch.setattr(server.leutnant, "feladat", feladat)

    def tilos_tar(**kw):
        raise AssertionError("a Leutnant munkája nem kerülhet a közös Pyramid-tárba")
    monkeypatch.setattr(server, "pyramid_store_result", tilos_tar, raising=False)

    def szinkron_szal(target=None, daemon=None):
        class T:
            def start(self):
                target()
        return T()
    monkeypatch.setattr(server.threading, "Thread", szinkron_szal)
    server._trigger_agent_replies(7, "cli-claus", "@leutnant nézd meg a forintot", ["leutnant"])
    assert kapott[0][0] == "cli-claus üzenete:\n\nnézd meg a forintot" and kapott[0][1]["forras"] == "mention"
    c = server.get_db()
    sor = c.execute("SELECT sender, recipient, subject, message FROM messages ORDER BY id DESC LIMIT 1").fetchone()
    c.close()
    assert tuple(sor)[:2] == ("leutnant", "cli-claus") and sor[3] == "Megnéztem: a forint 391,2."
    assert sor[2] == f"Re: @leutnant válasz · modell={SONNET} · eszközök=mnb_rates"


def test_az_api_messages_emlites_inditja_a_futar_es_onmaga_nem(szerver, monkeypatch):
    server, _, _, _ = szerver
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    inditott = []
    monkeypatch.setattr(server, "_trigger_agent_replies", lambda *a: inditott.append(a))
    kl = TestClient(Starlette(routes=[Route("/api/messages", server.api_messages, methods=["GET", "POST"])]))
    for felado in ("web-claus", "futar", "leutnant"):
        kl.post("/api/messages", json={"sender": felado, "recipient": "bridge", "subject": "x",
                                       "message": "@leutnant nézd meg a forintot"})
    assert [(a[1], a[3]) for a in inditott] == [("web-claus", ["leutnant"])]


def test_dispatch_a_leutnant_claude_utjan_megy(monkeypatch):
    import server
    kapott = []

    async def feladat(szoveg, **kw):
        kapott.append((szoveg, kw))
        return leutnant.Eredmeny(szoveg="kész munka", modell=SONNET, jegyzetek=["egy jegyzet"])

    async def tilos(*a, **k):
        raise AssertionError("a Leutnant dispatch-hívása nem mehet az sf_chat-re")
    monkeypatch.setattr(server.leutnant, "feladat", feladat)
    monkeypatch.setattr(server, "sf_chat", tilos)
    ki = _run(server._run_agent_with_tools("leutnant", [{"role": "system", "content": "VERTIKUM-UTASÍTÁS"},
                                                        {"role": "user", "content": "a feladat"}]))
    assert ki == "kész munka\n\n---\n_[egy jegyzet]_"
    assert kapott == [("a feladat", {"forras": "dispatch", "utasitas": "VERTIKUM-UTASÍTÁS"})]


def test_a_dispatcher_a_leutnantnak_nyers_utasitast_ad_es_nem_tarol(monkeypatch):
    from pyramid import task_dispatcher as td
    tarolt, epitett, kapott = [], [], {}
    monkeypatch.setattr(td, "store_result", lambda **kw: tarolt.append(kw["agent_id"]))
    monkeypatch.setattr(td, "build_agent_context", lambda **kw: epitett.append(kw["agent_id"]) or "PYRAMID")

    async def eszkozos(agent_id, messages, **kw):
        kapott[agent_id] = messages[0]["content"]
        return f"{agent_id} kész munkája, elég hosszan ahhoz, hogy érdemi legyen."
    _run(td.dispatch_parallel_tasks({"leutnant": {"prompt": "p", "system_prompt": "VERTIKUM"},
                                     "kimi": {"prompt": "p"}}, run_with_tools_func=eszkozos))
    assert kapott == {"leutnant": "VERTIKUM", "kimi": "PYRAMID"}
    assert epitett == ["kimi"] and tarolt == ["kimi"]         # a rizsrakéta útja változatlan


def _var_feladatra(server, task_id, mp=10):
    hatar = time.time() + mp
    while time.time() < hatar:
        c = server.get_db()
        st = c.execute("SELECT status FROM ai_tasks WHERE id = ?", (task_id,)).fetchone()[0]
        c.close()
        if st in ("completed", "failed"):
            return st
        time.sleep(0.05)
    return None


def test_ai_task_dispatch_leutnanttal_vegig(monkeypatch):
    """A cron (`cron_model="leutnant"`) és az `execute_recipe(model="leutnant")` is EZT az utat járja."""
    import server
    kapott = []

    async def feladat(szoveg, **kw):
        kapott.append(kw)
        return leutnant.Eredmeny(szoveg="A reggeli brief: három levél, két esemény.", modell=SONNET)

    async def tilos(*a, **k):
        raise AssertionError("SiliconFlow-hívás a Leutnant feladatán")
    monkeypatch.setattr(server.leutnant, "feladat", feladat)
    monkeypatch.setattr(server, "sf_chat", tilos)
    monkeypatch.setattr(server, "PYRAMID_ENABLED", True)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt")          # a Leutnantnak az Anthropic-kulcs elég
    out = json.loads(_run(server.ai_task(title="Cron: daily_briefing", description="brief", assigned_by="teszt",
                                         agent_tasks=json.dumps({"leutnant": {"prompt": "brief", "max_tokens": 8000}}))))
    assert out["agents"] == ["leutnant"]
    assert _var_feladatra(server, out["task_id"]) == "completed"
    c = server.get_db()
    sor = c.execute("SELECT agent, content, COALESCE(error_code, '') FROM ai_task_results WHERE task_id = ?",
                    (out["task_id"],)).fetchall()
    c.close()
    assert [(r[0], r[2]) for r in sor] == [("leutnant", "")] and sor[0][1].startswith("A reggeli brief")
    assert kapott[0]["forras"] == "dispatch" and kapott[0]["utasitas"] == ""    # nincs Pyramid-kontextus
    # Pyramid nélkül a dispatch broadcastra esne (a három SiliconFlow-ügynökhöz) — a Leutnant feladata ott nem mehet
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False)
    hiba = json.loads(_run(server.ai_task(title="x", description="y", agent_tasks=json.dumps({"leutnant": {"prompt": "p"}}))))
    assert "PYRAMID_ENABLED" in hiba["error"]


def test_execute_recipe_leutnant_modellel(fake_app, get_db):
    from plugins import recipes as recipes_plugin
    hivasok = []

    async def ai_task(**kw):
        hivasok.append(kw)
        return json.dumps({"status": "created"})
    recipes_plugin.register_tools(fake_app, {"get_db": get_db, "ai_task_func": ai_task})
    c = get_db()
    c.execute("INSERT INTO pyramid_recipes (name, description, prompt_template) VALUES ('napi', 'd', 'Írd meg.')")
    c.commit()
    c.close()
    _run(fake_app.tools["execute_recipe"](name="napi", model="leutnant"))
    assert list(json.loads(hivasok[0]["agent_tasks"])) == ["leutnant"]


def test_broadcastban_alapbol_nincs_kerve_a_szintezis_csak_claude(monkeypatch):
    """A három rizsrakéta mellé csak kérésre (`leutnanttal`); a munkája a szintézis bemenetét jelöli (a tölcsér így a
    szintézist is csak Claude-nak adja), és SiliconFlow-ügynökhöz nem kerül."""
    import server
    hivasok = []

    async def sf_chat(payload, *, purpose="", **kw):
        hivasok.append((purpose, json.dumps(payload, ensure_ascii=False, default=str)))
        return {"choices": [{"message": {"content": "Egy érdemi rizsrakéta-válasz a feladatra, forrásokkal, "
                                                    "elég hosszan ahhoz, hogy a szűrő átengedje."},
                             "finish_reason": "stop"}], "model": payload.get("model")}, None, []

    async def defs():
        return []
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "subagent_tool_defs", defs)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False)
    monkeypatch.setattr(server, "pyramid_store_result", lambda **kw: None, raising=False)
    lt = []

    async def feladat(szoveg, **kw):
        lt.append(kw)
        return leutnant.Eredmeny(szoveg="LEUTNANT-MUNKA: a Kommandant levelei alapján a csütörtöki megbeszélés "
                                        "péntekre került, a naptár szerint 10-kor.", modell=SONNET)
    monkeypatch.setattr(server.leutnant, "feladat", feladat)

    def uj_feladat():
        c = server.get_db()
        tid = c.execute("INSERT INTO ai_tasks (title, description, assigned_by, created_at) VALUES ('t', 'd', "
                        "'teszt', '2026-11-30')").lastrowid
        c.commit()
        c.close()
        return tid
    _run(server._execute_ai_task(uj_feladat(), "t", "d", "", "teszt"))
    assert lt == []                                          # alapból nem dolgozik (költség)
    hivasok.clear()
    tid = uj_feladat()
    _run(server._execute_ai_task(tid, "t", "d", "", "teszt", leutnanttal=True))
    assert lt and lt[0]["forras"] == "broadcast"
    ugynok = [p for cel, p in hivasok if cel.startswith("ai_task/")]
    szintezis = [p for cel, p in hivasok if cel.startswith("agent_with_tools/")]
    assert len(ugynok) >= 3 and not any("LEUTNANT-MUNKA" in p for p in ugynok)
    assert szintezis and all(llm_kapu.SZEMELYES_JEL in p for p in szintezis if "LEUTNANT-MUNKA" in p)
    assert any("LEUTNANT-MUNKA" in p for p in szintezis)
    c = server.get_db()
    assert c.execute("SELECT COUNT(*) FROM ai_task_results WHERE task_id = ? AND agent = 'leutnant'",
                     (tid,)).fetchone()[0] == 1
    c.close()


# ══ 6. KABIN ════════════════════════════════════════════════════════════════════════════════════════════════════

def _sor(**kw):
    return {"id": 1, "timestamp": "2026-11-30T10:00:00", "subject": "", "message": "", **kw}


def test_a_kabin_ablaka_es_az_elozmeny():
    import ui_kabin
    assert list(ui_kabin.UGYNOKOK)[:2] == ["feldwebel", "leutnant"] and "leutnant" in ui_kabin.JELEZHETO_UGYNOKOK
    o = ui_kabin._osztalyoz
    assert o(_sor(sender="kommandant", recipient="bridge", subject="Telegram: Leutnant, x",
                  message="Leutnant, nézd meg"), {})[0][0] == "leutnant"
    ab, t = o(_sor(sender="kommandant", recipient="bridge", subject="Web: @leutnant x",
                   message="@leutnant nézd meg"), {})[0]
    assert ab == "leutnant" and t["szoveg"] == "nézd meg"
    ab, t = o(_sor(sender="leutnant", recipient="kommandant", subject=f"Re: Leutnant válasz · modell={SONNET} · "
                                                                      f"eszközök=mnb_rates", message="kész"), {})[0]
    assert ab == "leutnant" and t["modell"] == SONNET and t["eszkozok"] == ["mnb_rates"]
    # a rizsrakéták és a Feldwebel változatlan
    assert o(_sor(sender="kommandant", recipient="bridge", subject="Telegram: x", message="mi a helyzet?"),
             {})[0][0] == "feldwebel"
    assert o(_sor(sender="kommandant", recipient="bridge", subject="Web: @kimi x", message="@kimi x"), {})[0][0] == "kimi"
    assert ui_kabin.tg_szoveg("⭐ <b>LEUTNANT</b> · Sonnet 5.5\n\nkész", "feldwebel")["ki"] == "leutnant"


def test_a_kabin_ablakabol_megszolitva_megy(monkeypatch):
    import kimenet as kimenet_mod
    import ui_kabin
    kapott = []

    async def asszisztens(szoveg, k, csatorna):
        kapott.append(szoveg)
    monkeypatch.setitem(ui_kabin._DEPS, "asszisztens", asszisztens)
    for ugynok, szoveg in (("leutnant", "nézd meg a forintot"), ("kimi", "mit gondolsz?"), ("feldwebel", "szia")):
        kor_ = {"ugynok": ugynok, "szoveg": szoveg, "kimenet": kimenet_mod.Kimenet("web")}
        _run(ui_kabin._kor_fut(kor_))
        assert kor_["allapot"] == "kesz"
    assert kapott == ["@leutnant nézd meg a forintot", "@kimi mit gondolsz?", "szia"]
    assert cimzett.cimzett(kapott[0]) == "leutnant"


def test_a_kabin_bal_sava_a_leutnantot_claude_nal_mutatja(monkeypatch):
    import server
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt")
    u = server._ui_ugynokok()["leutnant"]
    assert u["elerheto"] and u["modell"] == SONNET
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    u = server._ui_ugynokok()["leutnant"]
    assert not u["elerheto"] and "nincs Anthropic-kulcs" in u["megjegyzes"]
    assert server._ui_ai_task_modell("leutnant", "dispatch") == SONNET


def test_az_sf_kizaras_a_leutnant_sorait_is_kihagyja():
    import futar_kliens
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE messages (sender TEXT, recipient TEXT, message TEXT)")
    c.executemany("INSERT INTO messages VALUES (?, ?, ?)", [("leutnant", "kommandant", "levél-tartalom"),
                                                            ("kommandant", "leutnant", "x"),
                                                            ("kimi", "kommandant", "rendes")])
    latszik = [r[0] for r in c.execute(f"SELECT message FROM messages WHERE {futar_kliens.SF_KIZARAS_SQL}")]
    assert latszik == ["rendes"]


# ══ 7. KARCSÚSÍTÁS: a Feldwebel stabil előtagja nem nőtt ═══════════════════════════════════════════════════════

def _elso_keres(kor_, szoveg, fv):
    kor_["anthropic"].hivasok.clear()
    _run(fv(szoveg))
    return kor_["anthropic"].hivasok[0] if kor_["anthropic"].hivasok else None


def test_a_feldwebel_magja_nem_tud_a_leutnantrol_es_a_leutnant_ugyanazt_az_eszkozlistat_kapja(kor, monkeypatch):
    responder = kor["responder"]
    assert "Leutnant" not in responder.SYSTEM_PROMPT_TEMPLATE and "leutnant" not in responder.SYSTEM_PROMPT_TEMPLATE
    assert leutnant.FELDWEBEL_FEJ in responder.SYSTEM_PROMPT_TEMPLATE      # a Leutnant feje erre cserél
    # a Feldwebel ugyanígy a közvetlen Anthropic-úton (csak-Claude kör): a két kérés eszközlistája bájtra azonos
    fw = {}

    async def chat(payload, *, purpose="", **kw):
        fw["kw"] = llm_kapu.fordit_keres(payload, modell="claude-haiku-5-5", effort="low", fallbacks=False)[0]
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Rendben."}}]}, None, []
    from feldwebel import get_ctx
    monkeypatch.setattr(get_ctx(), "llm_chat", chat)
    _run(responder.respond(TIPIKUS_FORINT, "42"))
    lt = _elso_keres(kor, f"Leutnant, {TIPIKUS_FORINT}", lambda s: leutnant.respond(s, "42"))
    assert [t["name"] for t in lt["tools"]] == [t["name"] for t in fw["kw"]["tools"]]
    b_fw, b_lt = becsles(fw["kw"]), becsles(lt)
    assert b_fw["stabil"] <= STABIL_PLAFON and b_fw["teljes"] <= TIPIKUS_PLAFON
    # a Leutnant stabil előtagja = a Feldwebelé + a rövid szerepszöveg (legfeljebb ~700 token); a pillanatkép az első
    # üzenetnél sem olvad a magba (a cache-töréspont mögött marad)
    assert 0 < b_lt["stabil"] - b_fw["stabil"] <= 700, (b_fw, b_lt)
    assert "PILLANATKÉP — most:" not in lt["system"][0]["text"]
    assert "PILLANATKÉP — most:" in json.dumps(lt["messages"], ensure_ascii=False)
    assert lt["system"][0].get("cache_control")                           # a Leutnant magja is cache-ből jön


TIPIKUS_FORINT = "mi a helyzet a forinttal?"
