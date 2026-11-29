"""Kabin × széf × élő átvétel (Opus-prompt 03, 2026-11-29) — `/api/ui/szef*` és `/api/ui/bongeszo*`.

Amit őriznek: minden út csak belépve megy (401); a jelszó a hitelesített POST törzsében jön, és se a válaszban, se a
naplóban nincs; a kulcs hiányát a lap egy mondatban mondja ki; az átvétel képe, bevitele, „Visszaadom” és a mentés
ajánlata; Telegramról indult feladatnál a folytatás a Telegramra megy; a kliens a lapokat ismeri, a stílus tokenből.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import pathlib

import pytest

import pgtar
import szef
import ugyintezes as U
import ui_kabin as ui
from tests.test_bongeszo import ALAP, FELH, JELSZO, HamisMotor

TOKEN = "123456:TESZT-BOT-TOKEN"
K = ui.kulcs(TOKEN)
GYOKER = pathlib.Path(ui.__file__).parent


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for k in ("SZEF_KULCS", "BONGESZO_ATVETEL", "BIZALOM_MOD", "BONGESZO_BELEPES", "BONGESZO_LEPESEK"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(szef, "_MEM_TAR", szef.MemSzeftar())
    U.alaphelyzet()
    yield
    U.alaphelyzet()
    U.motor_beallit(None)


def _app(get_db, folytat=None):
    from fastmcp import FastMCP

    async def telegram_kuld(szoveg):
        pass

    async def asszisztens(szoveg, k, csatorna):
        pass
    deps = {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42", "telegram_kuld": telegram_kuld,
            "asszisztens": asszisztens, "ugynokok": lambda: {}, "llm_allapot": lambda: {"elerheto": False},
            "jelenlet": lambda rows: {}}
    if folytat:
        deps["bongeszo_folytat"] = folytat
    mcp = FastMCP("ui-teszt-szef")
    ui.regisztral(mcp, deps)
    return mcp.http_app(stateless_http=True)


async def _keres(app, method, path, *, suti=True, **kw):
    import httpx
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(K)}"} if suti else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.request(method, path, headers=fej, **kw)


def test_minden_ut_csak_belepve(get_db):
    app = _app(get_db)
    for m, ut in [("GET", "/api/ui/szef"), ("POST", "/api/ui/szef/uj"), ("POST", "/api/ui/szef/torol"),
                  ("GET", "/api/ui/bongeszo"), ("GET", "/api/ui/bongeszo/abc/kep"),
                  ("POST", "/api/ui/bongeszo/abc/bevitel"), ("POST", "/api/ui/bongeszo/abc/visszaad"),
                  ("POST", "/api/ui/bongeszo/abc/ment")]:
        r = _run(_keres(app, m, ut, suti=False, json={}))
        assert r.status_code == 401, (m, ut, r.status_code)


def test_szef_lap_kulcs_nelkul_kimondja_kulccsal_ment_es_nem_naplozza(get_db, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    app = _app(get_db)
    a = _run(_keres(app, "GET", "/api/ui/szef")).json()
    assert a["nyitva"] is False and "SZEF_KULCS" in a["uzenet"]
    uj = {"nev": "Próbaportál", "weboldal": ALAP, "felhasznalo": FELH, "jelszo": JELSZO}
    r = _run(_keres(app, "POST", "/api/ui/szef/uj", json=uj))
    assert r.status_code == 400 and "SZEF_KULCS" in r.json()["hiba"]
    monkeypatch.setenv("SZEF_KULCS", base64.b64encode(b"k" * 32).decode())
    r = _run(_keres(app, "POST", "/api/ui/szef/uj", json=uj))
    assert r.status_code == 200 and r.json()["belepes"]["felhasznalo"] == "pr…"
    lap = _run(_keres(app, "GET", "/api/ui/szef"))
    assert lap.json()["nyitva"] and [b["nev"] for b in lap.json()["belepesek"]] == ["Próbaportál"]
    rossz = _run(_keres(app, "POST", "/api/ui/szef/uj", json={**uj, "weboldal": "http://portal.example.hu"}))
    assert rossz.status_code == 400 and "https" in rossz.json()["hiba"]
    torol = _run(_keres(app, "POST", "/api/ui/szef/torol", json={"id": lap.json()["belepesek"][0]["id"]}))
    assert torol.json()["ok"]
    for szoveg in (r.text, lap.text, rossz.text, caplog.text):
        assert JELSZO not in szoveg


def test_atvetel_a_kabinban_es_folytatas_a_telegramon(get_db, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("SZEF_KULCS", base64.b64encode(b"k" * 32).decode())
    monkeypatch.setenv("BONGESZO_ATVETEL", "1")
    motor = HamisMotor()
    U.motor_beallit(motor)
    folytatasok = []

    async def folytat(szoveg):
        folytatasok.append(szoveg)
    app = _app(get_db, folytat)
    kor = {"chat_id": "42"}
    _run(U.hiv("bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor=kor))
    aid = json.loads(_run(U.hiv("bongeszo", {"muvelet": "atad", "ok": "belepes", "uzenet": "Lépj be."}, kor=kor)))["atvetel"]
    lista = _run(_keres(app, "GET", "/api/ui/bongeszo")).json()
    assert lista["bekapcsolva"] and [x["id"] for x in lista["atvetelek"]] == [aid]
    kep = _run(_keres(app, "GET", f"/api/ui/bongeszo/{aid}/kep")).json()
    assert kep["kep"].startswith("data:image/jpeg") and kep["oldal"] == ALAP + "/belepes" and kep["https"]
    be = lambda b: _run(_keres(app, "POST", f"/api/ui/bongeszo/{aid}/bevitel", json=b)).json()   # noqa: E731
    be({"tipus": "kattint", "x": 10, "y": 50})
    be({"tipus": "gepel", "szoveg": FELH})
    be({"tipus": "kattint", "x": 10, "y": 150})
    assert be({"tipus": "gepel", "szoveg": JELSZO})["jelszomezo"] is True
    be({"tipus": "billentyu", "gomb": "Enter"})
    v = _run(_keres(app, "POST", f"/api/ui/bongeszo/{aid}/visszaad", json={}))
    assert v.status_code == 200 and v.json()["mentes_ajanlat"]["weboldal"] == ALAP
    assert v.json()["folytatas"] == {"csatorna": "telegram"}            # a szöveg a Telegramra ment, nem a kabinba
    assert len(folytatasok) == 1 and "Visszaadtam a böngészőt" in folytatasok[0]
    m = _run(_keres(app, "POST", f"/api/ui/bongeszo/{aid}/ment", json={"igen": True, "nev": "Próbaportál"})).json()
    assert m["mentve"] and szef.Szef().lista()[0]["weboldal"] == ALAP
    assert _run(_keres(app, "GET", f"/api/ui/bongeszo/{aid}/kep")).status_code == 404     # már visszaadva
    assert JELSZO not in caplog.text and JELSZO not in v.text and JELSZO not in json.dumps(lista)


def test_a_kliens_ismeri_a_lapokat_es_a_mentes_csak_igenre():
    js = (GYOKER / "static" / "app" / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/szef'", "'/api/ui/szef/uj'", "/api/ui/bongeszo/${at.id}/kep", "/api/ui/bongeszo/${at.id}/visszaad",
                "Elmentsem a széfbe?", "Igen, mentsd", "Visszaadom", "atvetelMegjegyez"):
        assert jel in js, jel
    # a felvétel jelszómezője a küldéskor azonnal ürül; a jelszót a lap sehol nem írja ki
    assert "f.jelszo.value = ''" in js
    css = (GYOKER / "static" / "app" / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── SZÉF ÉS ÉLŐ ÁTVÉTEL"):]
    assert "var(--needs)" in resz and "var(--needs-soft)" in resz


def test_a_szef_a_bongeszo_lap_alatt_van_nem_kulon_lapon():
    """A Kommandant (11-29): „akkor azt a böngészőmotorhoz kell rendelni, mármint a széfet” — a széfet csak a böngésző
    használja, ezért a kabinban nincs külön Széf-lap: a Böngésző lap alján vannak a mentett belépések. A régi mentett
    nézet (`kabin.nezet` = szef) és a régi link a Böngésző lapra visz."""
    js = (GYOKER / "static" / "app" / "app.js").read_text(encoding="utf-8")
    assert "nezetValt({ tipus: 'szef' })" not in js and "szSor" not in js          # nincs külön sor a bal sávban
    assert "Promise.all([api('/api/ui/bongeszo'), api('/api/ui/szef')])" in js     # a Böngésző lap a széfet is hozza
    assert "const lap = szefLap(sz || {});" in js                                  # átvétel nélkül: állapot + széf
    assert "if (n.tipus === 'szef') n = { tipus: 'bongeszo' };" in js
    assert "if (mentett?.tipus === 'szef') { mentett.tipus = 'bongeszo';" in js
