"""A NYOM ÉS A TANULÓ BEKÖTÉSE A SZERVERBE (2026-11-29, Opus-prompt 01: 1–6, 8–9).

Amit ez a fájl őriz (hálózat nélkül — a SiliconFlow, az Anthropic, a Feldwebel és a tanuló-bekötés hamisítvány):
  1. egy Telegram-kör után a nyomtárban EGY sor van, helyes céllal, osztállyal, szinttel, táblaszinttel, eszközökkel,
     költéssel és `telegram:<chat_id>` beszélgetéssel; a Faber-szándékfelismerő modellhívása nem a kör nyoma;
  2. a Kommandant következő üzenete minősíti az előző kört („nem ezt kértem” → −1, „köszi” → +1); az idézett
     Bridge-üzenet szava nem a Kommandant jele;
  3. a kabin-kör a `Kimenet` `kor_id`-jével és `beszelgetes`-ével kerül a nyomra (a 👍/👎 így a jó sorra ír);
  4. az LLM nélküli kör (Faber-parancs) is nyomot hagy, saját céllal, `llm_nelkul` jellel, a kimondott nyugtával;
  5. a nyomtár kiesése nem állítja meg a kört;
  6. a `sf_chat` a SiliconFlow válaszakor (és a SiliconFlow helyetti Anthropic-tartaléknál) jelent a nyomnak, az
     elsődleges Anthropic-úton nem (azt a kapu jelenti) — és a jelentés hibája nem állítja meg a hívást;
  7. a `_rizs_eszkozhurok` eszközhibája a nyom `eszkoz_hibak`-jában (a HOPSZ-ítélet dönt: a hiány hiba, a zaj és a
     Kommandant szabálya nem); a hurok plafonja `korplafon` jel; a Pyramid-vita szólója is kör (`vita:<id>`);
  8. a heti tanuló-jelentés a Nachtschicht-jelentés útján megy: Telegram + Feldwebel-előzmény CSAK-CLAUDE jellel (a
     SiliconFlow-ügynökök kontextusa kizárja), a messages táblába nem kerül;
  9. a cron tanuló-lépése: 03:30 után naponta egyszer (újraindulás után sem kétszer), a heti jelentés hétfőn 07:00
     után, a mai éjszakai lépés után, hetente egyszer.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import futar_kliens
import hopsz
import kimenet
import llm_kapu
import nyom
import pgtar
import server
from tests.test_sf_selfheal import FakeResp

CHAT = "42"
MODELL = "deepseek-ai/DeepSeek-V4-Pro"
BP = ZoneInfo("Europe/Budapest")


def _run(c):
    return asyncio.run(c)


def _sf_valasz(szoveg="A forint most 391,2 EUR/HUF (MNB).", model=MODELL):
    return {"model": model, "usage": {"prompt_tokens": 1200, "completion_tokens": 300},
            "choices": [{"message": {"content": szoveg}, "finish_reason": "stop"}]}


class SFHamis:
    """Hamis SiliconFlow (`httpx.AsyncClient` helyén): sorban adja a válaszokat (alapból 200 + `_sf_valasz`)."""

    def __init__(self, status=200, payload=None, szoveg=""):
        self.status, self.payload, self.szoveg = status, payload, szoveg
        self.hivasok: list[dict] = []

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        self.hivasok.append(dict(json or {}))
        return FakeResp(self.status, self.szoveg, self.payload if self.payload is not None else _sf_valasz())


@pytest.fixture
def tar(monkeypatch):
    """A nyomtár memóriában (a Postgres helyett); minden `nyom.nyomtar()` ezt adja."""
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


@pytest.fixture
def sf(monkeypatch):
    """Csak SiliconFlow-kulcs (Anthropic nincs): a `sf_chat` a hamis SiliconFlow-ra megy, várakozás és tanult keret nélkül."""
    import httpx
    hamis = SFHamis()
    monkeypatch.setattr(httpx, "AsyncClient", hamis)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "sf-kulcs-1")
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY2", "")
    monkeypatch.setattr(server, "_sf_budget_remember", lambda *a, **kw: None)
    monkeypatch.setattr(server, "_SF_LEARNED_BUDGET", {})
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    return hamis


@pytest.fixture
def telegram(monkeypatch, tmp_path, tar, sf):
    """A Telegram-út a teszt-DB-n: a Feldwebel be, a válaszolója hamis (eszközt hív a HOPSZ-körön át, és a valódi
    `sf_chat`-tel kérdez), a Faber-szándékfelismerő hamis — de modellhívást jelent, mint az élő."""
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, sender TEXT, "
                "recipient TEXT, subject TEXT, message TEXT, priority TEXT, thread_id INTEGER, reply_to INTEGER, "
                "status TEXT)")
    con.execute("CREATE TABLE telegram_history (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, role TEXT, "
                "agent_id TEXT, content TEXT, timestamp TEXT)")
    con.commit()
    con.close()

    def get_db():
        c = sqlite3.connect(db)
        c.row_factory = sqlite3.Row
        return c
    monkeypatch.setattr(server, "get_db", get_db)
    pushed: list[str] = []

    async def push(szoveg, *a, **kw):
        pushed.append(szoveg)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", "123:TOKEN")
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", CHAT)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False)

    szandek_hivasok = []

    async def szandek(text, **kw):
        szandek_hivasok.append(text)
        nyom.hivas(modell="claude-haiku-5-5", szint="olcso", tabla_szint="olcso", usd=0.0003, be=200, ki=20)
        return None
    monkeypatch.setattr(server.faber_relay, "szandek", szandek)

    import feldwebel.commands
    import feldwebel.responder

    async def handle_command(text, chat_id):
        return False
    monkeypatch.setattr(feldwebel.commands, "handle_command", handle_command)
    valaszolo = {"eszkozok": [("web_search", {"query": "forint árfolyam"}, json.dumps({"talalat": "391,2"}))]}

    async def respond(text, chat_id, agent_id="deepseek"):
        kor = hopsz.Kor("a Feldwebel", text)
        for nev, args, eredmeny in valaszolo["eszkozok"]:
            kor.eszkoz(nev, args, eredmeny)
        d, e, _ = await server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": text}]},
                                        purpose="feldwebel/telegram")
        return d["choices"][0]["message"]["content"] if e is None else ""
    monkeypatch.setattr(feldwebel.responder, "respond", respond)
    return {"pushed": pushed, "szandek": szandek_hivasok, "valaszolo": valaszolo}


# ══ 1. EGY TELEGRAM-KÖR = EGY NYOM ═══════════════════════════════════════════════════════════════════════════════

def test_egy_telegram_kor_egy_nyom_helyes_mezokkel(telegram, tar):
    kerdes = "Mennyi most a forint árfolyama?"
    _run(server._handle_telegram_message(kerdes, CHAT))
    sorok = tar.listaz()
    assert len(sorok) == 1
    n = sorok[0]
    assert n.cel == "feldwebel/telegram" and n.osztaly == "feldwebel|adat" == nyom.osztalyoz(n.cel, kerdes)
    assert n.beszelgetes == f"telegram:{CHAT}" and n.kerdes == kerdes and n.csak_claude is True
    # a SiliconFlow-válasz a kapu jelentője (`llm_kapu.nyom_sf`) szerint: szint, táblaszint, költés a válaszból
    assert n.szint == llm_kapu.sf_tabla_szint(MODELL) and n.tabla_szint == llm_kapu.sf_tabla_szint(MODELL)
    assert n.modell == MODELL and n.usd == round(llm_kapu.sf_koltes_usd(_sf_valasz()), 6) and n.usd > 0
    assert (n.be_token, n.ki_token) == (1200, 300)
    # a szándékfelismerő (Haiku) lefutott, de NEM a kör nyoma: egy hívás, a válaszoló modellé
    assert telegram["szandek"] == [kerdes] and n.hivasok == 1
    assert n.eszkozok == ["web_search"] and n.eszkoz_hibak == []
    assert n.kimenet == 1.0 and "llm_nelkul" not in n.jelek and "kivetel" not in n.jelek


def test_a_feldwebel_eszkozhibaja_a_hopsz_korbol_a_nyomba(telegram, tar):
    telegram["valaszolo"]["eszkozok"] = [
        ("statdata_mnb_rates", {"deviza": "EUR"}, json.dumps({"error": "KeyError: 'EUR'"})),    # hiány: hiba
        ("web_search", {"query": "x"}, json.dumps({"error": "HTTP 503 Service Unavailable"})),  # zaj: nem a kör hibája
    ]
    _run(server._handle_telegram_message("Mennyi az euró?", CHAT))
    n = tar.listaz()[0]
    assert n.eszkozok == ["statdata_mnb_rates", "web_search"] and n.eszkoz_hibak == ["statdata_mnb_rates"]
    assert n.jelek.get("eszkozhiba") == ["statdata_mnb_rates"] and n.kimenet < 1.0


# ══ 2. A KOMMANDANT JELE A KÖVETKEZŐ ÜZENETBŐL ═══════════════════════════════════════════════════════════════════

def test_nem_ezt_kertem_minus_egy_koszi_plusz_egy(telegram, tar):
    _run(server._handle_telegram_message("Mennyi most a forint árfolyama?", CHAT))
    _run(server._handle_telegram_message("Nem ezt kértem, a mai MNB-középárfolyam kell.", CHAT))
    _run(server._handle_telegram_message("Köszi!", CHAT))
    elso, masodik, harmadik = tar.listaz()
    assert elso.visszajelzes == -1.0 and elso.siker() <= 0.15
    assert masodik.visszajelzes == 1.0
    assert harmadik.visszajelzes is None                 # a csend az alapállapot


def test_az_idezett_bridge_uzenet_szava_nem_a_kommandant_jele(telegram, tar):
    _run(server._handle_telegram_message("Mennyi most a forint árfolyama?", CHAT))
    idezett = server._valasz_idezettel({"reply_to_message": {"text": "Rossz hír: megint gyengült a forint."}},
                                       "Ez érdekel, mondj többet")
    assert server.IDEZET_ELOTAG in idezett
    _run(server._handle_telegram_message(idezett, CHAT))
    elso, masodik = tar.listaz()
    assert elso.visszajelzes is None, "a „rossz”/„megint” az idézett Bridge-üzenetben állt, nem a Kommandant szava"
    assert masodik.kerdes == "Ez érdekel, mondj többet"


def test_a_jel_csak_a_sajat_beszelgetes_elozo_koret_minositi(telegram, tar):
    _run(server._handle_telegram_message("Mennyi most a forint árfolyama?", CHAT))
    _run(server._handle_telegram_message("Nem ezt kértem.", "masik-chat"))
    assert tar.listaz()[0].visszajelzes is None


# ══ 3. A KABIN-KÖR: A KIMENET AZONOSÍTÓI A NYOMON ════════════════════════════════════════════════════════════════

def test_kabin_kor_a_kimenet_kor_idjevel_es_beszelgetesevel(telegram, tar):
    k = kimenet.Kimenet()
    k.kor_id, k.beszelgetes = "a1b2c3d4e5f60718", "kabin:feldwebel"
    _run(server._asszisztens_kor("Mennyi most a forint árfolyama?", k, "web"))
    n = tar.listaz()[0]
    assert n.kor_id == "a1b2c3d4e5f60718" and n.beszelgetes == "kabin:feldwebel" and n.csak_claude
    assert n.osztaly == "feldwebel|adat" and n.hivasok == 1
    # a kabin 👍/👎 a kör-azonosítóra ír — ugyanarra a sorra
    assert tar.visszajelez(k.kor_id, 1.0) and tar.listaz()[0].visszajelzes == 1.0
    # a kabin következő üzenete a kabin előző körét minősíti, a Telegramét nem
    k2 = kimenet.Kimenet()
    k2.kor_id, k2.beszelgetes = "b1b2c3d4e5f60718", "kabin:feldwebel"
    _run(server._asszisztens_kor("Ez rossz, nem ezt kértem.", k2, "web"))
    assert tar.listaz()[0].visszajelzes == -1.0


def test_kabin_kor_azonositok_nelkul_kabin_chat_id(telegram, tar):
    k = kimenet.Kimenet()
    for mezo in ("kor_id", "beszelgetes"):           # a régi kimenet (a mező hiánya) se dobjon
        if hasattr(k, mezo):
            delattr(k, mezo)
    _run(server._asszisztens_kor("Szia, mi újság?", k, "web"))
    n = tar.listaz()[0]
    assert n.beszelgetes == f"kabin:{CHAT}" and len(n.kor_id) == 32


# ══ 4. LLM NÉLKÜLI KÖR ═══════════════════════════════════════════════════════════════════════════════════════════

def test_faber_parancs_llm_nelkuli_kor_sajat_cellal_es_nyugtaval(tar, monkeypatch):
    # a VALÓDI `_telegram_push` (a kör kimondott szövege ott rögzül); Telegram-cél nélkül nem megy ki
    monkeypatch.setattr(server.faber_relay, "tovabbit", lambda *a, **kw: 7)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", "123:TOKEN")
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "")
    monkeypatch.setattr(server, "get_db", lambda: sqlite3.connect(":memory:"))
    _run(server._handle_telegram_message("/faber nézd meg a backtesztet", CHAT))
    n = tar.listaz()[0]
    assert n.cel == "faber/parancs" and n.osztaly.startswith("faber|")
    assert n.jelek.get("llm_nelkul") is True and n.hivasok == 0 and not n.szint
    assert n.kimenet == 1.0, "a kör válasza a kimondott nyugta, nem üres"


def test_feldwebel_api_hiba_ures_valaszu_kor(telegram, tar, sf):
    sf.status, sf.payload, sf.szoveg = 400, {}, '{"code":20015,"message":"bad request"}'
    _run(server._handle_telegram_message("Mennyi most a forint árfolyama?", CHAT))
    n = tar.listaz()[0]
    assert n.cel == "feldwebel/telegram" and n.kimenet == 0.0 and n.jelek.get("ures") is True


# ══ 5. A NYOMTÁR KIESÉSE NEM ÁLLÍT MEG KÖRT ══════════════════════════════════════════════════════════════════════

class RosszTar:
    hatter = False          # szinkron írás: a hiba a kör végén, determinisztikusan jön

    def __getattr__(self, nev):
        def dob(*a, **kw):
            raise ConnectionError("rossz DSN")
        return dob


def test_a_nyomtar_kiesese_nem_allitja_meg_a_kort(telegram, monkeypatch, caplog):
    monkeypatch.setattr(nyom, "nyomtar", lambda: RosszTar())
    import feldwebel.responder
    valaszok = []
    eredeti = feldwebel.responder.respond

    async def respond(text, chat_id, agent_id="deepseek"):
        v = await eredeti(text, chat_id)
        valaszok.append(v)
        return v
    monkeypatch.setattr(feldwebel.responder, "respond", respond)
    with caplog.at_level("WARNING"):
        _run(server._handle_telegram_message("Mennyi most a forint árfolyama?", CHAT))
    assert valaszok == ["A forint most 391,2 EUR/HUF (MNB)."]
    assert any("rossz DSN" in r.getMessage() for r in caplog.records)


# ══ 6. A SILICONFLOW-ÁG JELENT A NYOMNAK ═════════════════════════════════════════════════════════════════════════

@pytest.fixture
def nyom_sf(monkeypatch):
    hivasok = []
    monkeypatch.setattr(llm_kapu, "nyom_sf", lambda data, kert, notes: hivasok.append((data, kert, list(notes))),
                        raising=False)
    return hivasok


def test_sf_valasz_jelent_a_nyomnak(sf, nyom_sf):
    d, e, notes = _run(server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": "x"}]},
                                      purpose="ai_query/deepseek"))
    assert e is None and len(nyom_sf) == 1
    data, kert, _ = nyom_sf[0]
    assert data is d and kert == MODELL


def test_csonka_sf_valasz_is_jelent(sf, nyom_sf):
    csonka = _sf_valasz("félbe")
    csonka["choices"][0]["finish_reason"] = "length"
    sf.payload = csonka
    d, e, notes = _run(server.sf_chat({"model": MODELL, "max_tokens": 64_000,
                                       "messages": [{"role": "user", "content": "x"}]}, purpose="ai_query/deepseek",
                                      attempts=1))
    assert e is None and len(nyom_sf) == 1 and any("CSONKA" in n for n in nyom_sf[0][2])


def test_elsodleges_anthropic_uton_a_kapu_jelent_nem_az_sf_chat(sf, nyom_sf, monkeypatch):
    async def chat(payload, purpose=""):
        return {"model": "claude-haiku-5-5", "provider": "anthropic",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}, None, []
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "anthropic")
    monkeypatch.setattr(llm_kapu, "chat", chat)
    d, e, _ = _run(server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": "x"}]},
                                  purpose="feldwebel/telegram"))
    assert e is None and d["provider"] == "anthropic" and nyom_sf == [] and not sf.hivasok


def test_sf_kieses_utani_anthropic_tartalek_jelent_a_valtassal(sf, nyom_sf, monkeypatch):
    sf.status, sf.payload, sf.szoveg = 402, {}, '{"code":30001,"message":"insufficient balance"}'

    async def chat(payload, purpose=""):
        return {"model": "claude-sonnet-5-5", "provider": "anthropic",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}, None, []
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "siliconflow")
    monkeypatch.setattr(llm_kapu, "chat", chat)
    d, e, notes = _run(server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": "x"}]},
                                      purpose="ai_query/x"))
    assert e is None and len(nyom_sf) == 1 and nyom_sf[0][0] is d
    assert any("SILICONFLOW-KIESÉS" in n for n in nyom_sf[0][2])


def test_sf_tartalek_a_valodi_nyom_sf_fel_jelzi_es_nem_szamol_ketszer(sf, monkeypatch):
    sf.status, sf.payload, sf.szoveg = 402, {}, '{"code":30001,"message":"insufficient balance"}'

    async def chat(payload, purpose=""):
        nyom.hivas(modell="claude-sonnet-5-5", szint="kozep", tabla_szint="kozep", usd=0.01)   # a kapu jelentése
        return {"model": "claude-sonnet-5-5", "provider": "anthropic",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}, None, []
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "siliconflow")
    monkeypatch.setattr(llm_kapu, "chat", chat)
    t = nyom.MemNyomtar()

    async def kor():
        with nyom.kor("ai_query/x", "x", tar=t) as gy:
            await server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": "x"}]}, purpose="ai_query/x")
            gy.valasz = "ok"
    _run(kor())
    n = t.listaz()[0]
    assert n.hivasok == 1 and n.usd == 0.01 and n.jelek.get("tartalek") is True


def test_a_nyom_sf_hibaja_nem_allitja_meg_a_hivast(sf, monkeypatch):
    def dob(*a, **kw):
        raise RuntimeError("nyom-hiba")
    monkeypatch.setattr(llm_kapu, "nyom_sf", dob, raising=False)
    d, e, _ = _run(server.sf_chat({"model": MODELL, "messages": [{"role": "user", "content": "x"}]},
                                  purpose="ai_query/deepseek"))
    assert e is None and d["choices"][0]["message"]["content"].startswith("A forint")


# ══ 7. A SF-ÜGYNÖK ESZKÖZHURKA ÉS A VITA-SZÓLÓ ════════════════════════════════════════════════════════════════════

def _tc(nev, args, i=0):
    return {"id": f"call_{i}", "type": "function", "function": {"name": nev, "arguments": json.dumps(args)}}


@pytest.fixture
def hurok(monkeypatch):
    """Hamis `sf_chat` (a `valaszok` sorban, a végén sima szöveg) és hamis eszköz-végrehajtó (`eredmenyek` név szerint)."""
    allapot = {"valaszok": [], "eredmenyek": {}}

    async def sf_chat(payload, *, purpose="", **kw):
        msg = allapot["valaszok"].pop(0) if allapot["valaszok"] else {"content": "Kész: 391,2."}
        return {"choices": [{"message": msg, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}],
                "model": "moonshotai/Kimi-K3.1-Pro"}, None, []

    async def defs():
        return []

    async def dispatch(nev, args):
        e = allapot["eredmenyek"].get(nev, "rendes eredmény")
        if isinstance(e, Exception):
            raise e
        return e
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "subagent_tool_defs", defs)
    monkeypatch.setattr(server, "_dispatch_subagent_tool", dispatch)
    return allapot


def test_rizs_eszkozhurok_eszkozhibaja_a_nyomban(hurok):
    hurok["valaszok"] = [{"content": "", "tool_calls": [
        _tc("web_search", {"query": "forint"}, 0), _tc("web_fetch", {"url": "https://mnb.hu"}, 1),
        _tc("gmail_search", {"q": "x"}, 2), _tc("tudasbazis", {"q": "x"}, 3), _tc("varazslat", {}, 4)]}]
    hurok["eredmenyek"] = {"web_search": json.dumps({"error": "KeyError: 'items'"}),        # hiány → hiba
                           "web_fetch": json.dumps({"error": "HTTP 503 Service Unavailable"})}  # zaj → nem hiba
    t = nyom.MemNyomtar()

    async def kor():
        with nyom.kor("telegram/chat/kimi", "keress rá", tar=t) as gy:
            szoveg, *_ = await server._rizs_eszkozhurok("moonshotai/Kimi-K3.1-Pro", [
                {"role": "system", "content": "Kimi vagy."}, {"role": "user", "content": "keress rá"}],
                purpose="telegram/chat/kimi")
            gy.valasz = szoveg
    _run(kor())
    n = t.listaz()[0]
    assert n.eszkozok == ["web_search", "web_fetch", "gmail_search", "tudasbazis", "varazslat"]
    # web_search: Python-hiba (hiány); varazslat: nincs ilyen eszköz (hiány); web_fetch: HTTP (zaj);
    # gmail_search, tudasbazis: a kínai-őr utasította el — a Kommandant adatvédelmi szabálya (zaj, nem a kör hibája)
    assert sorted(n.eszkoz_hibak) == ["varazslat", "web_search"]
    assert n.jelek.get("eszkozhiba") == ["varazslat", "web_search"] and "korplafon" not in n.jelek


def test_rizs_eszkozhurok_kivetel_is_a_nyomba_es_tovabb_dob(hurok):
    hurok["valaszok"] = [{"content": "", "tool_calls": [_tc("web_search", {"query": "x"})]}]
    hurok["eredmenyek"] = {"web_search": TypeError("rossz argumentum")}
    t = nyom.MemNyomtar()

    async def kor():
        with nyom.kor("telegram/chat/kimi", "x", tar=t):
            with pytest.raises(TypeError):
                await server._rizs_eszkozhurok("moonshotai/Kimi-K3.1-Pro", [{"role": "user", "content": "x"}],
                                               purpose="telegram/chat/kimi")
    _run(kor())
    assert t.listaz()[0].eszkoz_hibak == ["web_search"]


def test_rizs_eszkozhurok_plafon_korplafon_jel(hurok):
    # 0. kör: eszközhívás; az 1. (utolsó, `max_kor=2`) kör ZÁRÓ: eszköz nélkül kell válaszolnia
    hurok["valaszok"] = [{"content": "", "tool_calls": [_tc("web_search", {"query": "x"})]}]
    t = nyom.MemNyomtar()

    async def kor():
        with nyom.kor("vita/kimi", "x", tar=t) as gy:
            szoveg, *_ = await server._rizs_eszkozhurok("moonshotai/Kimi-K3.1-Pro", [{"role": "user", "content": "x"}],
                                                        purpose="vita/kimi", max_kor=2)
            gy.valasz = szoveg
    _run(kor())
    n = t.listaz()[0]
    assert n.jelek.get("korplafon") is True and n.eszkozok == ["web_search"] and n.kimenet == 0.3


def test_kor_nelkul_a_hurok_valtozatlan(hurok):
    hurok["valaszok"] = [{"content": "", "tool_calls": [_tc("web_search", {"query": "x"})]}]
    szoveg, data, err, notes, hivott = _run(server._rizs_eszkozhurok(
        "moonshotai/Kimi-K3.1-Pro", [{"role": "user", "content": "x"}], purpose="telegram/chat/kimi"))
    assert szoveg == "Kész: 391,2." and err is None and hivott == ["web_search"]


def test_kimi_megszolitas_kore_a_nev_szerinti_ugynok_celjaval(telegram, hurok, tar, monkeypatch):
    eredeti = server.sf_chat

    async def sf_chat(payload, *, purpose="", **kw):        # a kapu jelentése, mint élesben (`llm_kapu.nyom_sf`)
        nyom.hivas(modell="moonshotai/Kimi-K3.1-Pro", szint="okos", tabla_szint="okos", usd=0.002)
        return await eredeti(payload, purpose=purpose, **kw)
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "PYRAMID_ENABLED", True)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")
    monkeypatch.setattr(server, "build_agent_context", lambda **kw: "Kimi vagy.")
    monkeypatch.setattr(server, "pyramid_store_result", lambda **kw: None, raising=False)
    hurok["valaszok"] = [{"content": "", "tool_calls": [_tc("web_search", {"query": "forint"})]}]
    _run(server._handle_telegram_message("Kimi, keress rá a mai forint-árfolyamra", CHAT))
    n = tar.listaz()[0]
    assert n.cel == "telegram/chat/kimi" and n.osztaly == "telegram|adat" and n.beszelgetes == f"telegram:{CHAT}"
    assert n.eszkozok == ["web_search"] and n.hivasok == 2 and n.szint == "okos" and n.kimenet == 1.0
    assert telegram["szandek"] == [], "a megszólított ügynöknek szóló üzenet nem megy a Faber-felismerőhöz"


def test_pyramid_szolo_egy_kor_a_vita_azonositojaval(hurok, tar):
    hurok["valaszok"] = [{"content": "", "tool_calls": [_tc("web_search", {"query": "x"})]}]
    r = _run(server._pyramid_szolo("kimi", "Te Kimi vagy.", "VITA #17: a forint jövője\n\nKérdés: mi lesz?"))
    assert r["szoveg"] == "Kész: 391,2." and r["eszkozok"] == ["web_search"]
    n = tar.listaz()[0]
    assert n.cel == "vita/kimi" and n.beszelgetes == "vita:17" and n.eszkozok == ["web_search"]
    assert n.osztaly.startswith("vita|") and n.kimenet == 1.0


# ══ 8. A HETI TANULÓ-JELENTÉS: A NACHTSCHICHT ÚTJÁN, SILICONFLOW-KONTEXTUSBÓL KIZÁRVA ═════════════════════════════

@pytest.fixture
def bekotes(monkeypatch):
    """Hamis `tanulo_bekotes` (a D ügynök modulja helyett): naplózza a hívásokat."""
    hivasok = []
    modul = types.ModuleType("tanulo_bekotes")

    def ejszakai():
        hivasok.append("ejszakai")
        return {"nyomok": 3, "osztalyok": 1, "elteresek": 0, "kerelmek": [], "kihagyva": []}

    def heti_jelentes():
        hivasok.append("heti_jelentes")
        return "Tanuló (arnyek): 12 nyom, 2 osztály, 0 eltérés a kézi táblától."
    modul.ejszakai, modul.heti_jelentes = ejszakai, heti_jelentes
    monkeypatch.setitem(sys.modules, "tanulo_bekotes", modul)
    monkeypatch.setattr(server, "_TANULO_JELOLVE", {})
    monkeypatch.setattr(server, "_TANULO_FUTO", set())
    return hivasok


def test_heti_jelentes_a_reggeli_uton_csak_claude_jellel(bekotes, monkeypatch, tmp_path):
    pushed, elozmeny = [], []

    async def push(szoveg, *a, **kw):
        pushed.append(szoveg)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    import feldwebel.history
    monkeypatch.setattr(feldwebel.history, "add_message",
                        lambda chat_id, role, content, agent_id="deepseek": elozmeny.append((role, content, agent_id)))
    db = tmp_path / "m.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, sender TEXT, recipient TEXT, message TEXT)")
    c.commit()
    c.close()
    monkeypatch.setattr(server, "get_db", lambda: sqlite3.connect(db))
    _run(server._tanulo_heti())
    assert bekotes == ["heti_jelentes"]
    assert len(pushed) == 1 and "TANULÓ" in pushed[0] and "12 nyom" in pushed[0]
    assert len(elozmeny) == 1
    role, tartalom, agent_id = elozmeny[0]
    assert role == "assistant" and "12 nyom" in tartalom
    assert futar_kliens.vedett_elozmeny(agent_id), "a SiliconFlow-ügynökök kontextusa a jelölt sort kizárja"
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0, "a messages táblába (SF-kontextus) nem kerül"
    c.close()


def test_heti_jelentes_modul_nelkul_csak_figyelmeztetes(monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "tanulo_bekotes", None)        # az import ImportError-t ad
    pushed = []

    async def push(szoveg, *a, **kw):
        pushed.append(szoveg)
    monkeypatch.setattr(server, "_telegram_push", push)
    with caplog.at_level("WARNING"):
        _run(server._tanulo_heti())
        _run(server._tanulo_ejszaka())
    assert pushed == [] and any("tanuló" in r.getMessage() for r in caplog.records)


# ══ 9. A CRON TANULÓ-LÉPÉSE ══════════════════════════════════════════════════════════════════════════════════════

def _lepes(most: datetime, kv) -> list[str]:
    async def fut():
        indult = await server.tanulo_cron_lepes(most, kv=kv)
        if server._TANULO_FUTO:
            await asyncio.gather(*list(server._TANULO_FUTO))
        return indult
    return _run(fut())


def test_ejszakai_lepes_naponta_egyszer_ujrainditas_utan_sem_ketszer(bekotes, monkeypatch):
    kv = pgtar.MemKv()
    kedd = datetime(2026, 12, 1, 3, 29, tzinfo=BP)
    assert _lepes(kedd, kv) == []                                       # 03:30 előtt nem
    assert _lepes(kedd.replace(minute=30), kv) == ["ejszaka"]
    assert _lepes(kedd.replace(minute=31), kv) == []
    assert _lepes(kedd.replace(hour=14), kv) == []
    monkeypatch.setattr(server, "_TANULO_JELOLVE", {})                  # „újraindulás”: a folyamat felejt, a tár nem
    assert _lepes(kedd.replace(hour=15), kv) == []
    assert _lepes(datetime(2026, 12, 2, 3, 30, tzinfo=BP), kv) == ["ejszaka"]
    assert bekotes == ["ejszakai", "ejszakai"]


def test_kimaradt_0330_a_nap_kesobbi_reszeben_potlodik(bekotes):
    kv = pgtar.MemKv()
    assert _lepes(datetime(2026, 12, 1, 9, 15, tzinfo=BP), kv) == ["ejszaka"] and bekotes == ["ejszakai"]


def test_heti_jelentes_hetfon_0700_utan_az_ejszakai_lepes_utan_hetente_egyszer(bekotes, monkeypatch):
    pushed = []

    async def push(szoveg, *a, **kw):
        pushed.append(szoveg)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", False)
    kv = pgtar.MemKv()
    hetfo = datetime(2026, 11, 30, 3, 30, tzinfo=BP)
    assert hetfo.weekday() == 0
    assert _lepes(hetfo, kv) == ["ejszaka"]                             # 07:00 előtt csak az éjszakai lépés
    assert _lepes(hetfo.replace(hour=6, minute=59), kv) == []
    assert _lepes(hetfo.replace(hour=7, minute=0), kv) == ["heti"]
    assert _lepes(hetfo.replace(hour=7, minute=1), kv) == []
    monkeypatch.setattr(server, "_TANULO_JELOLVE", {})                  # újraindulás után sem még egyszer
    assert _lepes(hetfo.replace(hour=9), kv) == []
    assert _lepes(datetime(2026, 12, 1, 7, 0, tzinfo=BP), kv) == ["ejszaka"]   # kedden nincs heti
    assert bekotes == ["ejszakai", "heti_jelentes", "ejszakai"] and len(pushed) == 1


def test_hetfon_a_heti_jelentes_megvarja_a_mai_ejszakai_lepest(bekotes):
    kv = pgtar.MemKv()
    hetfo = datetime(2026, 11, 30, 8, 0, tzinfo=BP)                     # a Bridge 08:00-kor indult: nincs mai tábla

    async def fut():
        elso = await server.tanulo_cron_lepes(hetfo, kv=kv)             # az éjszakai lépés indul, a heti vár
        await asyncio.gather(*list(server._TANULO_FUTO))
        masodik = await server.tanulo_cron_lepes(hetfo.replace(minute=1), kv=kv)
        await asyncio.gather(*list(server._TANULO_FUTO))
        return elso, masodik
    elso, masodik = _run(fut())
    assert elso == ["ejszaka"] and masodik == ["heti"] and bekotes == ["ejszakai", "heti_jelentes"]


def test_a_cron_hurok_hivja_a_tanulo_lepest():
    import inspect
    assert "await tanulo_cron_lepes(now_local)" in inspect.getsource(server._cron_loop)


def test_a_nyom_szunet_a_nyilvanos_nyom_szunet_re_epul():
    """A szándékfelismerő a szünet blokkjában fut (a nyilvános `nyom.szunet()`-en át): a blokk hívása nem a kör
    nyomába megy, és a blokk után a kör gyűjtője visszaáll."""
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "szia", tar=tar) as gy:
        with server._nyom_szunet():
            assert nyom.aktiv() is None
            nyom.hivas(modell="claude-haiku-5-5", szint="olcso", usd=0.001)
        assert nyom.aktiv() is gy
    assert gy.nyom.hivasok == 0
