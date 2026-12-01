"""12-01 — BEJÖVŐ SÁV (OpenClaw queue steer/followup/collect, OpenMausBot steer-queue): a futás közben írt üzenet a
futó körbe kerül a következő eszközhatáron; ami nem oda való, a kör után megy, sorban; a hurok nem vár a körre."""
import asyncio
import json

import pytest

import bejovo as B
import cimzett
import llm_kapu


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    monkeypatch.setattr(B, "_SAVOK", {})
    monkeypatch.delenv("BEJOVO_SAV", raising=False)


def test_beszurhato():
    assert B.beszurhato("DE! a forintot is nézd meg", cimzett_fv=cimzett.cimzett)
    for s in ("/faber", "mehet", "Igen.", "nem", "", "  "):
        assert not B.beszurhato(s, cimzett_fv=cimzett.cimzett), s
    assert not B.beszurhato("Faber, javítsd meg a kabint", cimzett_fv=cimzett.cimzett)
    assert not B.beszurhato("Leutnant, nézd meg ezt", cimzett_fv=cimzett.cimzett)
    assert not B.beszurhato("posztold ki", kulon_ut=lambda s: True)


def test_futas_kozben_beszur_a_nem_odavalo_utana_a_maradek_osszefuzve():
    async def fo():
        k1, k2 = asyncio.Event(), asyncio.Event()
        futott, kivett, nyugtak = [], [], []

        async def kezelo(szoveg):
            futott.append(szoveg)
            if szoveg == "ELSŐ":
                await k1.wait()
                kivett.extend(B.kivesz())          # a futó kör a következő eszközhatáron
                await k2.wait()                    # … és még dolgozik, de több eszközhatár már nincs

        async def nyugta(s):
            nyugtak.append(s)

        def be(szoveg):
            return B.uzenet("1", szoveg, kezelo, nyugta=nyugta, cimzett_fv=cimzett.cimzett)
        assert await be("ELSŐ") == "fut"
        await asyncio.sleep(0)
        assert await be("DE! a forintot is") == "beszur"
        assert await be("/allapot") == "sor"
        k1.set()
        await asyncio.sleep(0.01)
        assert kivett == ["DE! a forintot is"]
        # a kör még fut, de már nem vesz fel többet: ezek a kör UTÁN, EGY körben, összefűzve
        assert await be("és a zlotyt") == "beszur"
        assert await be("meg a koronát") == "beszur"
        k2.set()
        await B.sav("1").munkas
        return futott, nyugtak
    futott, nyugtak = asyncio.run(fo())
    assert futott == ["ELSŐ", "/allapot", "és a zlotyt\n\nmeg a koronát"], futott
    assert nyugtak == [B.NYUGTA] * 3


def test_a_hurok_nem_var_a_korre_es_a_feladatok_sorban():
    async def fo():
        sorrend, kapu = [], asyncio.Event()

        async def kezelo(szoveg):
            sorrend.append(("szoveg", szoveg))
            await kapu.wait()

        async def hang():
            sorrend.append(("hang", "átirat"))
        await B.uzenet("2", "hosszú munka", kezelo)
        await B.feladat("2", hang, kezelo)          # azonnal visszatér: a hurok fogadhatja a következőt
        assert sorrend == [] or sorrend == [("szoveg", "hosszú munka")]
        await asyncio.sleep(0)
        kapu.set()
        await B.sav("2").munkas
        return sorrend
    assert asyncio.run(fo()) == [("szoveg", "hosszú munka"), ("hang", "átirat")]


def test_kikapcsolva_a_regi_ut(monkeypatch):
    monkeypatch.setenv("BEJOVO_SAV", "ki")
    futott = []

    async def kezelo(s):
        futott.append(s)
    assert asyncio.run(B.uzenet("3", "x", kezelo)) == "fut" and futott == ["x"]


def test_sav_nelkul_nincs_mit_kivenni():
    assert B.kivesz() == []


def test_egy_hiba_nem_allitja_meg_a_savot():
    async def fo():
        futott = []

        async def kezelo(s):
            futott.append(s)
            if s == "rossz":
                raise RuntimeError("bumm")
        await B.uzenet("4", "rossz", kezelo)
        await B.uzenet("4", "/kovetkezo", kezelo)
        await B.sav("4").munkas
        return futott
    assert asyncio.run(fo()) == ["rossz", "/kovetkezo"]


def test_az_anthropic_forditas_elfogadja_a_tool_utani_user_szoveget():
    """A beszúrás az eszközeredmények UTÁN jön user-szerepben — az Anthropic-kérésben ugyanaz a user-forduló."""
    p = {"messages": [
        {"role": "system", "content": "mag"}, {"role": "user", "content": "kérdés"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "t1", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t1", "content": "eredmény"},
        {"role": "user", "content": B.beillesztes(["DE! a forintot is"])}],
        "tools": [{"type": "function", "function": {"name": "web_search", "description": "x",
                                                    "parameters": {"type": "object", "properties": {}}}}]}
    kw, _ = llm_kapu.fordit_keres(p, modell="claude-haiku-5-5", effort="low", fallbacks=False)
    uzenetek = kw["messages"]
    szerepek = [m["role"] for m in uzenetek]
    assert all(a != b for a, b in zip(szerepek, szerepek[1:])), f"egymás utáni azonos szerep: {szerepek}"
    utolso = uzenetek[-1]
    assert utolso["role"] == "user"
    tipusok = [b.get("type") for b in utolso["content"]]
    assert tipusok[0] == "tool_result" and tipusok[-1] == "text", tipusok   # eredmény, UTÁNA a beszúrás
    assert "DE! a forintot is" in json.dumps(utolso["content"][-1], ensure_ascii=False)


# ── a Feldwebel-körben: a közben jött üzenet a következő eszközhatáron a körbe és az előzménybe kerül ────────────

def test_a_feldwebel_kor_a_kovetkezo_eszkozhataron_beepiti(tmp_path, monkeypatch):
    import feldwebel as fw
    import futar_kliens
    from feldwebel import BridgeContext, responder
    from feldwebel.history import get_history
    from tests.test_karcsu import _db, _kulso_defs
    get_db = _db(tmp_path)
    elkapott = []
    sav = B.sav("42")

    async def kapu(payload, purpose=""):
        elkapott.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        if len(elkapott) == 1:
            sav.kozben.append("DE! a forintot is nézd meg")       # a Kommandant közben írt
            return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "", "tool_calls": [{"id": "t1", "type": "function", "function": {
                    "name": "list_tasks", "arguments": "{}"}}]}}]}, None, []
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Kész, a forintot is beépítettem."}}]}, None, []

    async def push(_):
        return None

    async def kulso():
        return _kulso_defs()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    monkeypatch.setattr(responder._emlekezet, "frissit_hatterben", lambda *a, **kw: None)

    async def kor():
        tok = B.AKTIV.set(sav)
        try:
            return await responder.respond("Nézd meg a mai árfolyamokat", "42")
        finally:
            B.AKTIV.reset(tok)
    valasz = asyncio.run(kor())
    assert "beépítettem" in valasz and len(elkapott) == 2
    masodik = elkapott[1]["messages"]
    assert any(m["role"] == "user" and "DE! a forintot is nézd meg" in str(m["content"])
               and B.BEILLESZTES_FEJ[:30] in str(m["content"]) for m in masodik)
    assert "KÖZBEN" not in json.dumps(elkapott[0]["messages"], ensure_ascii=False)
    assert sav.kozben == []
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=kapu))
    tortenet = [h["content"] for h in get_history("42", limit=50)]
    assert "DE! a forintot is nézd meg" in tortenet, "az előzménybe is be kell kerülnie"
