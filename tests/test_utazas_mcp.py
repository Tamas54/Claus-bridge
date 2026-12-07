"""Az `utazas` eszköz az MCP-n (web-Claus #3308, 2026-12-01).

Mért hiba: a webes Claude a Bridge 96 MCP-eszköze között nem találta az `utazas`-t, a `kulso_eszkoz(szerver="utazas")`
„ismeretlen szerver” volt — közben a Trivago-válasz megjegyzése épp erre az eszközre küldte. A `kulso_eszkoz` kézzel
írt leírása 6 szervert sorolt, a valós lista 9. A teljes `ut` 2–4 perc, a claude.ai MCP-hívás ~230 mp-nél elvágódik:
ezért háttérfutás + `futas` azonosító.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import api_kapu
import kulso_mcp
import server
import utazas


@pytest.fixture
def ajto(monkeypatch):
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: True)
    monkeypatch.setattr(utazas, "FUTASOK", {})      # 12-07: a futáslista az utazas.py-ban (a kabin is azt használja)


def test_a_kulso_eszkoz_leirasa_a_valos_szerverlistabol_keszul():
    doc = server.kulso_eszkoz.__doc__
    for nev in kulso_mcp.SZERVEREK:
        assert f"- {nev}:" in doc
    assert {"foldgomb", "trivago", "cegtar"} <= set(kulso_mcp.SZERVEREK)
    assert "`utazas`" in doc


def test_az_utazas_mcp_leirasa_az_ugynokok_leirasabol_jon_futas_utmutatassal():
    doc = server.utazas.__doc__
    assert doc.startswith(utazas.UTAZAS_DEF["function"]["description"])
    assert 'utazas(futas="<azonosító>")' in doc and "NEM foglal" in doc


def test_a_trivago_megjegyzese_hivhato_eszkozre_mutat():
    j = json.loads(kulso_mcp.trivago_tomor({"accommodations": []}))
    assert "Bridge `utazas` eszközével" in j["megjegyzes"] and "muvelet=szallasok" in j["megjegyzes"]


def test_gyors_muvelet_eredmenye_azonnal_jon_az_ures_parameterek_nelkul(ajto, monkeypatch):
    kapott = {}

    async def hamis(args):
        kapott.update(args)
        return json.dumps({"csomagok": [1]})
    monkeypatch.setattr(utazas, "vegrehajt", hamis)
    v = json.loads(asyncio.run(server.utazas(hova="ATH", hely="Athens", tol="2027-05-01", ig="2027-05-31",
                                             felnott=2, ellenoriz=0)))
    assert v["csomagok"] == [1] and v["futas"].startswith("ut-") and "ido_mp" in v
    assert kapott == {"muvelet": "ut", "hova": "ATH", "hely": "Athens", "tol": "2027-05-01", "ig": "2027-05-31",
                      "felnott": 2, "ellenoriz": 0, "_forras": "MCP"}


def test_hosszu_futas_azonositot_ad_ugyanaz_a_keres_nem_indul_ketszer_es_lekerdezheto(ajto, monkeypatch):
    monkeypatch.setattr(server, "UTAZAS_MCP_VAR_S", 0.05)
    indulas = []

    async def lassu(args):
        indulas.append(args)
        await kesz.wait()
        return json.dumps({"csomagok": ["athén"]})
    monkeypatch.setattr(utazas, "vegrehajt", lassu)

    async def menet():
        global kesz
        kesz = asyncio.Event()
        elso = json.loads(await server.utazas(hova="ATH", hely="Athens", tol="2027-05-01", ig="2027-05-31"))
        masodik = json.loads(await server.utazas(hova="ATH", hely="Athens", tol="2027-05-01", ig="2027-05-31"))
        assert elso["allapot"] == "fut" and masodik["futas"] == elso["futas"] and len(indulas) == 1
        assert f'utazas(futas="{elso["futas"]}")' in elso["teendo"]
        kesz.set()
        return elso["futas"], json.loads(await server.utazas(futas=elso["futas"]))
    fid, vege = asyncio.run(menet())
    assert vege["futas"] == fid and vege["csomagok"] == ["athén"]


def test_ismeretlen_futas_kimondja_hogy_ujra_kell_inditani(ajto):
    v = json.loads(asyncio.run(server.utazas(futas="ut-nincsilyen")))
    assert "indítsd újra" in v["error"]


def test_zart_ajto_nelkul_es_idegen_peldanynak_nem_megy(monkeypatch):
    monkeypatch.setattr(utazas, "FUTASOK", {})
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: False)
    assert "BRIDGE_MCP_ZARVA" in json.loads(asyncio.run(server.utazas(hova="ATH")))["hiba"]
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: True)
    assert "saját példány" in json.loads(asyncio.run(server.utazas(hova="ATH", caller="lesesaal-idegen")))["hiba"]
    assert utazas.FUTASOK == {}


def test_a_vegrehajt_minden_eredmenyhez_lekerdezesi_idot_tesz(monkeypatch):
    async def hamis_repulo(*a, **k):
        return {"jaratok": []}
    monkeypatch.setattr(utazas, "repulo", hamis_repulo)
    v = json.loads(asyncio.run(utazas.vegrehajt({"muvelet": "repulo", "hova": "ATH", "oda": "2027-05-04"})))
    assert v["as_of"].endswith("+00:00") and v["jaratok"] == []
