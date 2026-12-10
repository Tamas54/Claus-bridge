# -*- coding: utf-8 -*-
"""Claus-Bridge → Echolot Engine kliens (engine_client.py) + az `echolot_engine` tool.

    .venv/bin/python -m pytest -q tests/test_engine_client.py

Hálózat NINCS: a httpx-hívást monkeypatcheljük.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def ec(monkeypatch):
    monkeypatch.setenv("ECHOLOT_ENGINE_URL", "https://motor.example/mcp")
    monkeypatch.setenv("ECHOLOT_ENGINE_KEY", "eng_teszt_kulcs_0123456789")
    import importlib
    import engine_client as m
    importlib.reload(m)
    return m


def test_url_normalizalas_es_enabled(ec):
    # a .env az /mcp-végpontot tartja — a REST a gyökéren van
    assert ec.ENGINE_URL == "https://motor.example"
    assert ec.enabled() is True


def test_kotelezo_mezo_es_ismeretlen_action(ec, monkeypatch):
    import asyncio
    r = asyncio.run(ec.hivas("scrape", {}))
    assert r["error"] == "missing_field" and "url" in r["detail"]
    r = asyncio.run(ec.hivas("nincs_ilyen", {"url": "https://x.example"}))
    assert r["error"] == "unknown_action"


def test_hivas_utvonal_es_vagas(ec, monkeypatch):
    import asyncio
    hivasok = {}

    class Valasz:
        status_code = 200

        def json(self):
            return {"success": True, "data": {"markdown": "x" * 5000,
                                              "metadata": {"statusCode": 200,
                                                           "sourceURL": "https://x.example"}}}

    class Kliens:
        def __init__(self, **kw):
            hivasok["init"] = kw

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def request(self, metodus, url, headers=None, json=None):
            hivasok.update(metodus=metodus, url=url, headers=headers, torzs=json)
            return Valasz()

    monkeypatch.setattr(ec.httpx, "AsyncClient", Kliens)
    r = asyncio.run(ec.hivas("scrape", {"url": "https://x.example"}, max_chars=100))
    assert hivasok["url"] == "https://motor.example/v2/scrape"
    assert hivasok["headers"]["Authorization"].startswith("Bearer eng_")
    assert len(r["data"]["markdown"]) < 200 and "+4900 jel" in r["data"]["markdown"]
    assert "✅ scrape" in ec.osszefoglal("scrape", r)


def test_status_ut(ec, monkeypatch):
    import asyncio
    latott = {}

    class Valasz:
        status_code = 200

        def json(self):
            return {"success": True, "status": "completed"}

    class Kliens:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def request(self, metodus, url, headers=None, json=None):
            latott["url"] = url
            return Valasz()

    monkeypatch.setattr(ec.httpx, "AsyncClient", Kliens)
    asyncio.run(ec.hivas("status", {}, kind="crawl", job_id="abc123"))
    assert latott["url"].endswith("/v2/crawl/abc123")


def test_hiba_maszkolja_a_kulcsot(ec, monkeypatch):
    import asyncio

    class Kliens:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def request(self, *a, **kw):
            raise RuntimeError("csatlakozas eng_teszt_kulcs_0123456789 mellett bukott")

    monkeypatch.setattr(ec.httpx, "AsyncClient", Kliens)
    r = asyncio.run(ec.hivas("scrape", {"url": "https://x.example"}))
    assert "eng_teszt" not in json.dumps(r) and "***" in r["detail"]


def test_nincs_konfiguralva(monkeypatch):
    monkeypatch.delenv("ECHOLOT_ENGINE_URL", raising=False)
    monkeypatch.delenv("ECHOLOT_ENGINE_KEY", raising=False)
    import importlib
    import engine_client as m
    importlib.reload(m)
    import asyncio
    r = asyncio.run(m.hivas("scrape", {"url": "https://x.example"}))
    assert r["error"] == "engine_not_configured"


def test_osszefoglal_formatumonkent_szamol(ec):
    """2026-09-23: JSON-os scrape fejléce „0 jel"-et írt hiánytalan adat mellett."""
    adat = {"data": {"json": {"cim": "x", "ar": 12}, "links": ["a", "b"],
                     "metadata": {"sourceURL": "https://p.example", "statusCode": 200}}}
    s = ec.osszefoglal("scrape", adat)
    assert "0 jel" not in s and "json" in s and "links 2 db" in s and s.startswith("✅")


def test_osszefoglal_blokk_hangos(ec):
    adat = {"data": {"markdown": "Ihre Anfrage wurde blockiert.",
                     "metadata": {"sourceURL": "https://z.example", "statusCode": 200,
                                  "blockReason": "interstitial:tdm_reservation"}}}
    s = ec.osszefoglal("scrape", adat)
    assert s.startswith("⛔") and "tdm_reservation" in s and "NEM a kért tartalom" in s


def test_osszefoglal_a_vagas_elotti_hosszt_irja(ec):
    adat = ec._vag({"data": {"markdown": "x" * 5000, "metadata": {}}}, 400)
    assert "markdown 5000 jel" in ec.osszefoglal("scrape", adat)


# ── 12-10: a kutatási index (arXiv + OpenAlex) ──────────────────────────────
# A Kommandant: „preprint paperek közötti kereső … Nekünk nincs ilyenünk?” — a motor REST-jén volt, a Bridge-ből nem
# látszott. research = keresés (GET, lekérdezési paraméterekkel), paper = egy cikk, similar = hasonló / idéző cikkek.

def _gyujto_kliens(latott, valasz):
    class Valasz:
        status_code = valasz.get("_status", 200)

        def json(self):
            return {k: v for k, v in valasz.items() if k != "_status"}

    class Kliens:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def request(self, metodus, url, headers=None, json=None, params=None):
            latott.update(metodus=metodus, url=url, json=json, params=params)
            return Valasz()
    return Kliens


CIKKEK = {"success": True, "results": [
    {"paperId": "arxiv:2612.15247", "primaryId": "arxiv:2612.15247", "title": "LoNG: Unified Humanoid Locomotion",
     "abstract": "Humanoid navigation " * 80, "score": 0.91},
    {"paperId": "doi:10.5281/zenodo.1", "primaryId": "doi:10.5281/zenodo.1", "title": "AI Startup Idea Validator",
     "abstract": "", "score": 0.5}]}


def test_research_get_parameterekkel(ec, monkeypatch):
    import asyncio
    latott = {}
    monkeypatch.setattr(ec.httpx, "AsyncClient", _gyujto_kliens(latott, CIKKEK))
    r = asyncio.run(ec.hivas("research", {"query": "startup ideas", "k": 5, "categories": ["cs.AI", "cs.LG"],
                                          "from": "", "authors": None}))
    assert latott["metodus"] == "GET" and latott["url"] == "https://motor.example/v2/search/research/papers"
    assert latott["params"] == {"query": "startup ideas", "k": 5, "categories": "cs.AI,cs.LG"} and latott["json"] is None
    assert ec.osszefoglal("research", r) == "✅ research · 2 cikk"
    t = ec.cikkek_tomor("research", r)
    assert "- [arxiv:2612.15247] LoNG: Unified Humanoid Locomotion · pont 0.91" in t
    assert "https://arxiv.org/abs/2612.15247" in t and "https://doi.org/10.5281/zenodo.1" in t
    assert len(t) < 1500                                                  # a kivonat vágva, nem a teljes absztrakt
    assert asyncio.run(ec.hivas("research", {}))["error"] == "missing_field"


def test_paper_es_similar_utja_az_azonositobol(ec, monkeypatch):
    import asyncio
    latott = {}
    monkeypatch.setattr(ec.httpx, "AsyncClient", _gyujto_kliens(latott, {"success": True, "paper": {
        "paperId": "arxiv:2612.15247", "title": "LoNG", "abstract": "a" * 3000, "authors": "A. Kovács",
        "createdDate": "2026-12-08T00:00:00", "categories": ["cs.RO"]}}))
    r = asyncio.run(ec.hivas("paper", {}, paper_id="https://arxiv.org/abs/2612.15247v2"))
    assert latott["url"] == "https://motor.example/v2/search/research/papers/arxiv:2612.15247"
    t = ec.cikkek_tomor("paper", r)
    assert "(A. Kovács; 2026-12-08; cs.RO)" in t and "a" * 3000 in t     # egy cikknél a teljes absztrakt
    asyncio.run(ec.hivas("similar", {"intent": "related", "mode": "citers"}, paper_id="10.1000/xyz"))
    assert latott["url"] == "https://motor.example/v2/search/research/papers/doi:10.1000/xyz/similar"
    assert latott["params"] == {"intent": "related", "mode": "citers"}
    assert asyncio.run(ec.hivas("paper", {}))["error"] == "missing_field"
    assert asyncio.run(ec.hivas("similar", {}, paper_id="arxiv:1"))["error"] == "missing_field"   # intent kell


def test_research_hiba_kimondva(ec, monkeypatch):
    import asyncio
    monkeypatch.setattr(ec.httpx, "AsyncClient", _gyujto_kliens({}, {
        "_status": 404, "success": False, "error": "Paper not found", "code": "not_found"}))
    r = asyncio.run(ec.hivas("similar", {"intent": "x"}, paper_id="arxiv:2612.15247"))
    assert ec.cikkek_tomor("similar", r).startswith("❌ similar: Paper not found")


def test_cikk_azonosito():
    import engine_client as ec
    assert ec.cikk_azonosito("arxiv:2612.15247v2") == "arxiv:2612.15247"
    assert ec.cikk_azonosito("https://arxiv.org/pdf/2612.15247v3.pdf") == "arxiv:2612.15247"
    assert ec.cikk_azonosito("2612.15247") == "arxiv:2612.15247"
    assert ec.cikk_azonosito("hep-th/9901001v2") == "arxiv:hep-th/9901001"
    assert ec.cikk_azonosito("https://doi.org/10.1000/xyz") == "doi:10.1000/xyz"
    assert ec.cikk_azonosito("10.5281/zenodo.19479847") == "doi:10.5281/zenodo.19479847"
    assert ec.cikk_azonosito("W7152377648") == "openalex:W7152377648"
    assert ec.cikk_azonosito("") == ""


def test_echolot_engine_tool_research_tomor(ec, monkeypatch):
    import asyncio
    import server
    latott = {}
    monkeypatch.setattr(ec.httpx, "AsyncClient", _gyujto_kliens(latott, CIKKEK))
    fn = getattr(server.echolot_engine, "fn", server.echolot_engine)
    ki = asyncio.run(fn(action="research", query="preprint startup ideas", limit=7,
                        options_json='{"categories": "cs.AI"}'))
    assert latott["params"] == {"categories": "cs.AI", "query": "preprint startup ideas", "k": 7}
    assert ki.startswith("✅ research · 2 cikk") and "https://arxiv.org/abs/2612.15247" in ki and '"results"' not in ki
    ki = asyncio.run(fn(action="similar", url="2612.15247", query="humanoid gaze"))
    assert latott["url"].endswith("/papers/arxiv:2612.15247/similar") and latott["params"]["intent"] == "humanoid gaze"
