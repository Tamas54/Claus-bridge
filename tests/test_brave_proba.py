"""A brave-mcp scrape-próbája kimondja, MIÉRT nem renderelt — Faber #27, 2026-12-04.

A lelet: „RÉSZLEGES: a(z) `brave_mcp` egy része él, egy része nem (1 zöld, 1 bukott). Bukott: scrape: a böngésző nem
renderelt (HTTP 200, 0 s)”. A 0 s azt jelenti, hogy a brave-mcp a böngészőt meg sem próbálta. Ilyenkor a HTTP 200-as
válasz `result`-jában adja az okot (`brave_down` / `circuit_open` a megszakítótól, `egress_blocked` a kimenő-szűrőtől).
A régi próba csak a JSON-RPC `error`-t olvasta, így az ok elveszett, és a kérelem a Bridge műhelyébe ment.

Amit ezek a tesztek őriznek:
  1. a megszakító elutasítását a próba néven nevezi, és a `/health`-ből megmondja, beragadt-e (half_open, élő böngésző,
     nem fut scrape) vagy épp nyitva van (hány s múlva enged);
  2. a `/health`-et csak a megszakítónál kéri, az MCP-cím originjén, és ha nem olvasható, azt is kimondja;
  3. a kimenő-szűrő és a használhatatlan lap okát kiírja, a JSON-RPC-időtúllépés szövege a régi marad;
  4. a beragadt megszakító lelete nem „átmeneti külső hiba” (az önjavítás nem nyeli el);
  5. a próba sosem dob, és a részletben nincs URL.
Hálózat nincs: a `httpx.request` helyén kitalált válaszok.
"""
from __future__ import annotations

import json

import httpx
import pytest

import brave_proba
import onjavitas
import server

MCP_URL = "https://brave.kamu.test/mcp"
HEALTH_URL = "https://brave.kamu.test/health"


@pytest.fixture(autouse=True)
def _gyors(monkeypatch):
    monkeypatch.setattr(server, "_PROBA_SZUNET_S", 0)
    monkeypatch.setattr(server, "BRAVE_MCP_ENABLED", True)
    monkeypatch.setenv("BRAVE_MCP_URL", MCP_URL)


def _valasz(status=200, obj=None):
    return httpx.Response(status, request=httpx.Request("POST", MCP_URL), text=json.dumps(obj))


def _scrape(belso: dict, status=200):
    """A brave-mcp `tools/call` válasza: a belső dict JSON-szövegként a `result.content[0].text`-ben."""
    return _valasz(status, {"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": json.dumps(belso, indent=2)}]}})


BRAVE_DOWN = {"url": "https://example.com/", "title": "", "markdown": "", "text": "", "error": "brave_down",
              "retry_after": 1, "cf_status": "circuit_open", "content_usable": False, "block_reason": "brave_down"}

HEALTH_BERAGADT = {"server": "brave-mcp-server", "status": "ok", "in_flight_tools": 0, "active_scrapes": 0,
                   "breaker": {"state": "half_open", "consecutive_failures": 7},
                   "last_probe": {"ok": True, "age_s": 12, "ms": 140}}


def _forgatokonyv(monkeypatch, valaszok: dict):
    """(method, url) → válasz vagy kivétel. → a hívások listája."""
    hivasok = []

    def _kamu(method, url, **kw):
        hivasok.append((method, url))
        v = valaszok[(method, url)]
        if isinstance(v, Exception):
            raise v
        return v

    monkeypatch.setattr(httpx, "request", _kamu)
    return hivasok


# ══ 1. A MEGSZAKÍTÓ ═══════════════════════════════════════════════════════════

def test_a_beragadt_megszakitot_neven_nevezi(monkeypatch):
    hivasok = _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN),
                                          ("GET", HEALTH_URL): _valasz(200, HEALTH_BERAGADT)})
    r = server._probe_brave_scrape()
    assert r.ok is False and r.name == "scrape"
    assert r.detail.startswith("a böngésző nem renderelt (HTTP 200, 0 s)")
    assert "brave_down" in r.detail and "retry_after 1 s" in r.detail
    assert "BERAGADT" in r.detail and "half_open" in r.detail and "a brave-mcp hibája" in r.detail.lower()
    assert hivasok == [("POST", MCP_URL), ("GET", HEALTH_URL)]


def test_a_frissen_nyitott_megszakito_nem_beragadas(monkeypatch):
    health = {"status": "ok", "active_scrapes": 2, "last_probe": {"ok": True},
              "breaker": {"state": "open", "consecutive_failures": 5, "retry_after": 42}}
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape({**BRAVE_DOWN, "retry_after": 42}),
                                ("GET", HEALTH_URL): _valasz(200, health)})
    r = server._probe_brave_scrape()
    assert r.ok is False
    assert "nyitva (5 egymást követő böngésző-hiba után; 42 s múlva" in r.detail
    assert "BERAGADT" not in r.detail


def test_half_open_futo_scrape_mellett_nem_dont(monkeypatch):
    health = {**HEALTH_BERAGADT, "active_scrapes": 1}
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN), ("GET", HEALTH_URL): _valasz(200, health)})
    r = server._probe_brave_scrape()
    assert "vagy épp a próbahívása megy, vagy beragadt" in r.detail and "BERAGADT" not in r.detail


def test_a_halott_bongeszo_503_as_healthje_is_olvashato(monkeypatch):
    health = {"status": "dead_browser", "active_scrapes": 0, "last_probe": {"ok": False, "reason": "x"},
              "breaker": {"state": "half_open", "consecutive_failures": 6}}
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN), ("GET", HEALTH_URL): _valasz(503, health)})
    r = server._probe_brave_scrape()
    assert "a böngésző nem válaszol" in r.detail and "BERAGADT" not in r.detail


def test_ha_a_health_nem_olvashato_azt_is_kimondja(monkeypatch):
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN),
                                ("GET", HEALTH_URL): httpx.ConnectError("kamu")})
    r = server._probe_brave_scrape()
    assert r.ok is False and "brave_down" in r.detail
    assert "a /health nem olvasható" in r.detail


# ══ 2. A TÖBBI OK ═════════════════════════════════════════════════════════════

def test_a_kimeno_szuro_tiltasa_health_nelkul(monkeypatch):
    belso = {"url": "https://example.com/", "markdown": "", "error": "egress_blocked", "cf_status": "egress_blocked",
             "blocked": {"reason": "private_address"}, "content_usable": False, "block_reason": "egress_blocked"}
    hivasok = _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(belso)})
    r = server._probe_brave_scrape()
    assert r.ok is False and "egress_blocked: private_address" in r.detail
    assert hivasok == [("POST", MCP_URL)]                       # a /health csak a megszakítónál kell


def test_a_hasznalhatatlan_lap_oka(monkeypatch):
    belso = {"url": "https://example.com/", "markdown": "Just a moment...", "content_usable": False,
             "block_reason": "challenge:cloudflare"}
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(belso)})
    r = server._probe_brave_scrape()
    assert "használhatatlan (block_reason: challenge:cloudflare)" in r.detail


def test_az_idotullepes_szovege_a_regi(monkeypatch):
    v = _valasz(504, {"jsonrpc": "2.0", "id": 1, "error": {"code": -32000,
                                                          "message": "Tool brave_scrape timeout after 25000ms"}})
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): v})
    r = server._probe_brave_scrape()
    assert r.ok is False
    assert r.detail == "a böngésző nem renderelt (HTTP 504, 0 s: Tool brave_scrape timeout after 25000ms)"


def test_a_jo_render_zold_marad(monkeypatch):
    belso = {"url": "https://example.com/", "title": "Example Domain",
             "markdown": "# Example Domain\n\nThis domain is for use in documentation examples."}
    hivasok = _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(belso)})
    r = server._probe_brave_scrape()
    assert r.ok is True and hivasok == [("POST", MCP_URL)]


# ══ 3. AZ ÖNJAVÍTÁS NEM NYELI EL, A PRÓBA NEM DOB ═════════════════════════════

def test_a_beragadt_megszakito_lelete_nem_atmeneti(monkeypatch):
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN),
                                ("GET", HEALTH_URL): _valasz(200, HEALTH_BERAGADT)})
    r = server._probe_brave_scrape()
    lelet = {"verdict": "degraded", "evidence": [{"probe": "endpoint", "ok": True, "detail": "HTTP 200"},
                                                 {"probe": "scrape", "ok": False, "detail": r.detail}]}
    assert onjavitas._hibas(lelet) and not onjavitas.atmeneti_kulso(lelet)


def test_a_reszletben_nincs_url(monkeypatch):
    _forgatokonyv(monkeypatch, {("POST", MCP_URL): _scrape(BRAVE_DOWN),
                                ("GET", HEALTH_URL): _valasz(200, HEALTH_BERAGADT)})
    r = server._probe_brave_scrape()
    assert "kamu.test" not in r.detail and "http" not in r.detail.lower().replace("http 200", "")


class _Rossz:
    status_code = 200

    def json(self):
        raise ValueError("nem JSON")


@pytest.mark.parametrize("valasz", [_Rossz(), None, object()])
def test_a_reszlet_sosem_dob(valasz):
    def keres(*a, **kw):
        raise RuntimeError("bumm")
    szoveg = brave_proba.nem_renderelt(valasz, 0.2, mcp_url=MCP_URL, keres=keres)
    assert szoveg.startswith("a böngésző nem renderelt")


def test_a_health_cim_az_origin():
    assert brave_proba.health_url("https://b.test/mcp\n") == "https://b.test/health"
    assert brave_proba.health_url("http://b.railway.internal:8080/mcp") == "http://b.railway.internal:8080/health"
    assert brave_proba.health_url("") == "" and brave_proba.health_url("nem-url") == ""


def test_a_megszakito_kezelo_a_rossz_alaku_healthet_tureli():
    assert brave_proba.megszakito({}) == ""
    assert brave_proba.megszakito({"breaker": "nyitva"}) == ""
    assert brave_proba.elutasitas({}) == ""
