"""A 01 maradéka (2026-11-29): ami eddig nem hagyott nyomot.

1. A SiliconFlow csonkolás miatti újrapróbálásának köztes, már kifizetett válasza: az ára a köré (mellékhívásként —
   a szintje nem), és kétszer nem számít, ha a „korábbi CSONKA válasz” megy tovább.
2. Az @-említéses válasz (`_trigger_agent_replies`): minden megszólított ügynök egy kör.
3. Az ai_task háttérszálai: a szál saját kontextusában egy kör, a válasz a kész szintézis.
"""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

import llm_kapu
import nyom
import server
from tests.test_csonkolas_letra import _szoveg_csonka, _valasz, sf  # noqa: F401 — a `sf` fixture

GLM = "zai-org/GLM-5.3"


@pytest.fixture
def tar(monkeypatch):
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


def _kor_sf(valaszok, sf_allapot, tar, **kw):
    sf_allapot["valaszok"] = valaszok

    async def menet():
        with nyom.kor("teszt/sf", "kérdés") as gy:
            data, err, notes = await server.sf_chat({"model": GLM, "messages": [{"role": "user", "content": "x"}],
                                                     "max_tokens": 8000}, purpose="teszt", **kw)
            gy.valasz = "válasz" if data else ""
        return data, err, notes
    eredmeny = asyncio.run(menet())
    [n] = tar.listaz()
    return eredmeny, n


def _ar(d):
    return llm_kapu.sf_koltes_usd({**d, "model": GLM})


# ── 1. SF: a köztes válasz ára ───────────────────────────────────────────────

def test_csonka_utan_sikeres_ujraprobalas_mindket_valasz_ara_a_kore(sf, tar):
    csonka, jo = _szoveg_csonka(), _valasz("kész", ki=900)
    (data, err, _), n = _kor_sf([csonka, jo], sf, tar, attempts=3)
    assert err is None and data["choices"][0]["finish_reason"] == "stop"
    assert n.hivasok == 2 and n.jelek.get("mellekhivas") == 1
    assert n.usd == pytest.approx(_ar(csonka) + _ar(jo))
    assert not n.jelek.get("csonka")         # a kör sorsát a végső válasz dönti el


def test_ha_a_csonka_valasz_megy_tovabb_nem_szamit_ketszer(sf, tar):
    csonka = _szoveg_csonka()
    (data, err, notes), n = _kor_sf([csonka, (None, {"code": "bad_request", "message": "HTTP 400"})], sf, tar,
                                     attempts=3)
    assert err is None and any("korábbi CSONKA válasz" in x for x in notes)
    assert n.hivasok == 1 and not n.jelek.get("mellekhivas")
    assert n.usd == pytest.approx(_ar(csonka))
    assert n.jelek.get("csonka")


def test_ujraprobalas_nelkul_nincs_mellekhivas(sf, tar):
    (_, err, _), n = _kor_sf([_valasz("kész")], sf, tar, attempts=3)
    assert err is None and n.hivasok == 1 and not n.jelek.get("mellekhivas")


def test_kor_nelkul_a_koztes_nyom_nem_dob():
    server._sf_koztes_nyom([_szoveg_csonka()], None, GLM)


# ── 2. @-említés ─────────────────────────────────────────────────────────────

class _AzonnaliSzal:
    def __init__(self, target=None, daemon=None, **kw):
        self.target = target

    def start(self):
        self.target()


def test_az_emlites_valasza_kort_nyit_ugynokonkent(monkeypatch, tmp_path, tar):
    db = tmp_path / "m.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, sender TEXT, "
                "recipient TEXT, subject TEXT, message TEXT, priority TEXT, thread_id INTEGER, reply_to INTEGER)")
    con.commit()
    con.close()
    monkeypatch.setattr(server, "get_db", lambda: sqlite3.connect(db))
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False)
    monkeypatch.setattr(server.threading, "Thread", _AzonnaliSzal)

    async def hurok(model_id, messages, purpose=""):
        nyom.hivas(modell=model_id, szint="kozep", tabla_szint="kozep", usd=0.001, be=10, ki=5)
        return f"válasz tőle: {purpose}", {"model": model_id}, None, [], []
    monkeypatch.setattr(server, "_rizs_eszkozhurok", hurok)

    server._trigger_agent_replies(7, "kommandant", "@kimi @glm mi a helyzet?", ["kimi", "glm"])
    sorok = sorted(tar.listaz(), key=lambda n: n.cel)
    assert [n.cel for n in sorok] == ["mention/glm", "mention/kimi"]
    assert all(n.beszelgetes == "uzenet:7" and n.hivasok == 1 for n in sorok)
    assert all(n.kimenet is not None and n.kimenet > 0 for n in sorok)     # a válasz a köré került


# ── 3. ai_task háttérszál ────────────────────────────────────────────────────

def test_az_ai_task_szala_kort_nyit_es_a_szintezis_a_valasz(monkeypatch, tar):
    monkeypatch.setattr(server, "_ai_task_szintezis", lambda tid: f"szintézis #{tid}")

    async def ugynok():
        assert nyom.aktiv() is not None          # a szál eseményhurkának feladatai látják a kört
        nyom.hivas(modell=GLM, szint="kozep", tabla_szint="kozep", usd=0.002, be=100, ki=50)

    def fut():
        loop = asyncio.new_event_loop()
        loop.run_until_complete(ugynok())
        loop.close()

    server._ai_task_kor(fut, "ai_task/dispatch", 5, "Cím", "Leírás")()
    [n] = tar.listaz()
    assert (n.cel, n.beszelgetes, n.hivasok) == ("ai_task/dispatch", "ai_task:5", 1)
    assert n.kimenet is not None and n.kimenet > 0                               # a szintézis a válasz


def test_a_szintezis_olvasasa_hibanal_ures(monkeypatch):
    def rossz_db():
        raise RuntimeError("nincs adatbázis")
    monkeypatch.setattr(server, "get_db", rossz_db)
    assert server._ai_task_szintezis(1) == ""
