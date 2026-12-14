"""KÜLSŐ MCP GYORSÍTÓTÁR (Faber #47, 12-14) — a `lexonomics` ismételt kérése hálózat nélkül, szó szerint ugyanazzal.

A valódi szerver helyett memóriabeli FastMCP-szerver (hálózat nincs), a hívásokat a szerver maga számolja.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastmcp import Client, FastMCP

import hasznalat
import kulso_mcp as k
import nyom

HIVASOK: list[str] = []
szerver = FastMCP("lexo-teszt")


@szerver.tool
def search(q: str) -> str:
    """Keresés."""
    HIVASOK.append(f"search:{q}")
    return f"találat: {q} — Ptk. 6:519. §"


@szerver.tool
def hosszu(q: str) -> str:
    """Hosszú válasz."""
    HIVASOK.append(f"hosszu:{q}")
    return "§" * 9_000


@szerver.tool
def watch_create(q: str) -> str:
    """Író eszköz (figyelő felvétele)."""
    HIVASOK.append(f"watch:{q}")
    return "felvéve"


@szerver.tool
def hibas(q: str) -> str:
    """Mindig hibát ad."""
    HIVASOK.append(f"hibas:{q}")
    raise ValueError("szándékos hiba")


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    k._LISTAK.clear()
    k._HIBAK.clear()
    k.gyorsitotar_urit()
    HIVASOK.clear()
    monkeypatch.setattr(k, "_kliens", lambda nev: Client(szerver))
    monkeypatch.setenv("LEXONOMICS_MCP_KEY", "nxk_teszt")
    monkeypatch.delenv("KULSO_MCP_GYORSITOTAR", raising=False)
    yield
    k._LISTAK.clear()
    k.gyorsitotar_urit()


def test_ismetelt_keres_gyorsitotarbol_szo_szerint_ugyanaz():
    elso = _run(k.hiv("lexonomics", "search", {"q": "kártérítés"}))
    masodik = _run(k.hiv("lexonomics", "search", {"q": "kártérítés"}))
    assert elso == masodik and "6:519" in elso
    assert HIVASOK == ["search:kártérítés"]                     # a második nem ment ki


def test_a_kulcs_a_parameterektol_fugg_a_sorrendtol_nem():
    _run(k.hiv("lexonomics", "search", {"q": "a"}))
    _run(k.hiv("lexonomics", "search", {"q": "b"}))
    assert HIVASOK == ["search:a", "search:b"]
    assert k._gyt_kulcs("lexonomics", "x", {"a": 1, "b": 2}) == k._gyt_kulcs("lexonomics", "x", {"b": 2, "a": 1})


def test_hivonkent_a_sajat_sapka_a_tarban_a_teljes_szoveg():
    rovid = _run(k.hiv("lexonomics", "hosszu", {"q": "x"}, max_kar=4_000))
    teljes = _run(k.hiv("lexonomics", "hosszu", {"q": "x"}))
    assert HIVASOK == ["hosszu:x"]
    assert "levágva, eredetileg 9000 karakter" in rovid and len(teljes) == 9_000


def test_hiba_es_iro_eszkoz_nem_kerul_be():
    for _ in range(2):
        assert "hiba" in json.loads(_run(k.hiv("lexonomics", "hibas", {"q": "x"})))
        _run(k.hiv("lexonomics", "watch_create", {"q": "x"}))
    assert HIVASOK == ["hibas:x", "watch:x", "hibas:x", "watch:x"]


def test_csak_a_kero_szerver_es_kikapcsolhato(monkeypatch):
    _run(k.hiv("medical", "search", {"q": "x"}))
    _run(k.hiv("medical", "search", {"q": "x"}))
    assert HIVASOK == ["search:x", "search:x"]                 # a Medical nem kérte
    HIVASOK.clear()
    monkeypatch.setenv("KULSO_MCP_GYORSITOTAR", "0")
    _run(k.hiv("lexonomics", "search", {"q": "y"}))
    _run(k.hiv("lexonomics", "search", {"q": "y"}))
    assert HIVASOK == ["search:y", "search:y"]


def test_lejar_es_nem_lepi_at_a_napot(monkeypatch):
    _run(k.hiv("lexonomics", "search", {"q": "z"}))
    t = k._GYT[next(iter(k._GYT))][0]
    monkeypatch.setattr(k.time, "time", lambda: t + k.SZERVEREK["lexonomics"]["gyorsitotar_s"] + 1)
    _run(k.hiv("lexonomics", "search", {"q": "z"}))
    assert HIVASOK == ["search:z", "search:z"]
    # a kulcsban a budapesti nap: más nap = más kulcs
    assert k._gyt_kulcs("lexonomics", "search", {"q": "z"}).__len__() == 64


def test_lru_plafon(monkeypatch):
    monkeypatch.setattr(k, "GYORSITOTAR_MAX", 2)
    for q in ("a", "b", "c"):
        _run(k.hiv("lexonomics", "search", {"q": q}))
    _run(k.hiv("lexonomics", "search", {"q": "a"}))            # a legrégebbi kiesett
    assert HIVASOK == ["search:a", "search:b", "search:c", "search:a"]


def test_a_sajat_ido_a_nyomba_es_a_hasznalatba(monkeypatch):
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "mi a Ptk. 6:519?", tar=tar):
        for _ in range(2):
            v = _run(k.hiv("lexonomics", "search", {"q": "ptk"}))
            nyom.eszkoz_eredmeny("lexonomics", v)
    n = tar.listaz()[-1]
    db, mp, gyt = n.jelek["eszkoz_ido"]["lexonomics"]
    assert (db, gyt) == (2, 1) and mp >= 0
    e = next(x for x in hasznalat.osszesit([n])["eszkozok"] if x["eszkoz"] == "lexonomics")
    assert e["hivas"] == 2 and e["gyorsitotar_talalat"] == 1 and e["sajat_atlag_ido_s"] is not None


def test_kor_nelkul_a_nyom_horog_nem_dob():
    nyom.eszkoz_ido("lexonomics", 1.5)                          # nincs aktív kör: semmit nem tesz
    assert _run(k.hiv("lexonomics", "search", {"q": "kör nélkül"}))
