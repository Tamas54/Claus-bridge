"""12-06 (web-Claus #3883): a Bridge minden eszköze egy bejáraton — leltár, hívás a kapun át, Faber-kártyák."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import belso_eszkoz as be


def _def(nev, leiras="x"):
    return {"type": "function", "function": {"name": nev, "description": leiras, "parameters": {"type": "object"}}}


class _MCP:
    async def list_tools(self):
        return [SimpleNamespace(name="send_message", description="Üzenet küldése.\n\nRészletek…"),
                SimpleNamespace(name="kulso_eszkoz", description="Külső MCP-k.")]


@pytest.fixture
def keszlet(monkeypatch):
    from feldwebel import responder, eszkoz_ut

    async def _k():
        return eszkoz_ut.keszlet([_def("kassza_status", "KASSZA: egyenlegek"), _def("kassza_set_balance"),
                                  _def("csalad_hasznalat"), _def("send_message"), _def("lexonomics"),
                                  _def("uj_eszkoz_amit_senki_nem_sorolt_be")])
    monkeypatch.setattr(responder, "_eszkozkeszlet", _k)


def test_leltar_minden_forrasbol_egy_sor_eszkozonkent(keszlet):
    lt = asyncio.run(be.leltar(_MCP()))
    nevek = [s["nev"] for s in lt["eszkozok"]]
    assert len(nevek) == len(set(nevek))                         # duplikátum nincs (send_message, lexonomics)
    hol = {s["nev"]: s["hol"] for s in lt["eszkozok"]}
    assert hol["send_message"] == "mcp" and hol["lexonomics"] == "kulso" and hol["kassza_status"] == "feldwebel"
    assert lt["darab"] == len(nevek) and sum(lt["helyenkent"].values()) == lt["darab"]
    assert "eszkoztar" not in nevek                               # a betöltő nem eszköz a leltárban


def test_leltar_megmondja_ki_hivhatja_es_miert_nem(keszlet):
    lt = asyncio.run(be.leltar(_MCP()))
    s = {x["nev"]: x for x in lt["eszkozok"]}
    assert s["kassza_status"]["web_claus"] and "belso_eszkoz" in s["kassza_status"]["hogyan"]
    assert not s["kassza_set_balance"]["web_claus"] and "BIZALOM_MOD" in s["kassza_set_balance"]["hogyan"]
    assert s["send_message"]["web_claus"] and s["send_message"]["hogyan"].startswith("közvetlenül")
    assert s["csalad_hasznalat"]["kategoria"] == "csalad"


def test_uj_eszkoz_magatol_a_leltarban_es_a_nyilvantartas_kimondja(keszlet):
    lt = asyncio.run(be.leltar(_MCP()))
    assert "uj_eszkoz_amit_senki_nem_sorolt_be" in [s["nev"] for s in lt["eszkozok"]]
    assert "uj_eszkoz_amit_senki_nem_sorolt_be" in lt["nyilvantartas"]["leltarban_de_a_tablaban_nincs"]
    s = {x["nev"]: x for x in lt["eszkozok"]}["uj_eszkoz_amit_senki_nem_sorolt_be"]
    assert not s["web_claus"]                                    # besorolás nélkül „írás”: tiltva


def test_hivas_a_kapun_hatterkorkent_claude_modellel(keszlet, monkeypatch):
    from feldwebel import responder
    import feldwebel
    hivasok = []

    async def _exec(nev, args, ctx, kor=None, *, modell="", vedett=False):
        hivasok.append((nev, args, kor, modell))
        return "ok"
    monkeypatch.setattr(responder, "_execute_tool", _exec)
    monkeypatch.setattr(feldwebel, "get_ctx", lambda: SimpleNamespace())
    assert asyncio.run(be.hiv("kassza_status", {"a": 1})) == "ok"
    nev, args, kor, modell = hivasok[0]
    assert nev == "kassza_status" and args == {"a": 1}
    assert kor["hatter"] is True and kor["szerep"] == "web-claus" and modell.startswith("claude-")
    ki = json.loads(asyncio.run(be.hiv("nincs_ilyen", {})))
    assert "hiba" in ki and len(hivasok) == 1


def test_sugo_a_semat_adja(keszlet):
    s = asyncio.run(be.sugo("kassza_status"))
    assert s["sema"] == {"type": "object"} and s["web_claus"]
    assert "hiba" in asyncio.run(be.sugo("nincs"))


def test_a_valodi_hatterkapu_a_kifele_hato_lepest_nem_engedi(monkeypatch):
    """A háttérkör a még nem élesített kapu mellett csak olvasást és tervezetet futtat (a Feldwebel saját szabálya)."""
    import bizalom
    monkeypatch.setattr(bizalom, "elesitve", lambda: False)
    from feldwebel import responder
    ki = asyncio.run(responder._execute_tool("kassza_set_balance", {"szolgaltato": "Venice", "osszeg": 5},
                                             SimpleNamespace(get_db=None),
                                             {"hatter": True, "szerep": "web-claus", "chat_id": None},
                                             modell="claude-opus-5-5"))
    assert "háttérkörben (web-claus)" in ki and "nem fut" in ki


def test_mcp_bejarat_csak_core_es_zart_ajto(monkeypatch):
    import api_kapu
    import server
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: False)
    assert "BRIDGE_MCP_ZARVA" in asyncio.run(server.belso_eszkoz("leltar"))
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: True)
    assert "csak a Kommandant" in asyncio.run(server.belso_eszkoz("leltar", caller="YoungeReka"))


def test_belso_munkaadas_reszben_hivhato():
    ok, hogyan = be.web_claus_hivhatja("faber", "feldwebel")
    assert ok and hogyan.startswith("részben") and "kivansag" in hogyan
    ok, hogyan = be.web_claus_hivhatja("feladat", "feldwebel")
    assert ok and "indit" in hogyan
