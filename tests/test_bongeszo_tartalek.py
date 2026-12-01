"""A 12-01-i Raiffeisen-eset — hálózat nélkül.

A Kommandant a #26-os feladat-ügynöktől egy 17 M Ft-os portfóliót kért a Raiffeisen befektetési termékeiből. Az ügynök
csak vázlatot írt („az alapkezelő oldala csak a süti-szöveget adja, web_scrape-pel is”). A három ok:
  1. A Lightpanda kiolvasta az alaplistát, de a cikk-kapu eldobta („not article-shaped”): az alaplista, a kamattábla
     nem cikk. A KONKRÉTAN kért URL-nél (web_fetch, web_scrape) a kapu nem dob.
  2. A `web_scrape` csak a Brave-en ment, és a Brave minden lapon 25 s-os időtúllépéssel halt el — tartalék nem volt.
     Most: Brave → Lightpanda → Echolot Engine.
  3. Az önvizsgálat a Brave-et egészségesnek mérte (csak kézfogás). Most a próba valódi lapot renderel.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import lekeres
import server

ALAPLISTA = "\n".join(
    f"| Raiffeisen Alap {i} | HU00007{i:05d} | {i % 7 + 1}/7 | {4 + i % 5},{i % 10}% |" for i in range(60))


def _run(c):
    return asyncio.run(c)


# ══ 1. A CIKK-KAPU CSAK A KERESÉSI TALÁLATNÁL DOB ═════════════════════════════

class _Valasz:
    def __init__(self, szoveg):
        self.status_code, self.text = 200, ""
        self._d = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": szoveg}],
                                                         "isError": False}}

    def json(self):
        return self._d


class _Kliens:
    valasz = None

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, headers=None):
        return _Kliens.valasz

    async def request(self, method, url, headers=None):
        return type("V", (), {"status_code": 202})()


@pytest.fixture
def lp(monkeypatch):
    import httpx
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:8080/mcp")
    monkeypatch.setattr(httpx, "AsyncClient", _Kliens)
    _Kliens.valasz = _Valasz(ALAPLISTA)
    return _Kliens


def test_az_alaplista_a_keresesi_talalatnal_kiesik_a_kert_urlnel_megmarad(lp):
    assert _run(server._lightpanda_markdown("https://alapok.raiffeisen.hu/alapok")) is None
    assert "HU0000700007" in _run(server._lightpanda_markdown("https://alapok.raiffeisen.hu/alapok", cikk=False))


def test_a_kert_urlnel_is_kiesik_a_blokkolo_lap(lp):
    lp.valasz = _Valasz("Access Denied. You don't have permission to access this page on this server. " * 10)
    assert _run(server._lightpanda_markdown("https://x.example/", cikk=False)) is None


def test_a_web_fetch_lanca_a_kert_url_modjat_kapja(monkeypatch):
    kapott = {}

    async def lp_hamis(url, *a, **kw):
        kapott.update(kw)
        return ALAPLISTA
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "_lightpanda_markdown", lp_hamis)
    assert _run(lekeres._lightpanda("https://alapok.raiffeisen.hu/alapok")) == ALAPLISTA
    assert kapott.get("cikk") is False


# ══ 2. A WEB_SCRAPE TARTALÉKA, HA A BRAVE ÁLL ═════════════════════════════════

def test_a_web_scrape_a_lightpandara_esik_ha_a_brave_all(monkeypatch):
    async def brave_halott(eszkoz, args, timeout=60.0):
        return None                                   # 25 s-os időtúllépés → None

    async def lp_hamis(url, *a, **kw):
        return ALAPLISTA * 4                          # hosszabb, mint a régi 6000-es vágás
    monkeypatch.setattr(server, "BRAVE_MCP_ENABLED", True)
    monkeypatch.setattr(server, "_brave_mcp_call", brave_halott)
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "_lightpanda_markdown", lp_hamis)
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool("web_scrape", {"url": "https://alapok.raiffeisen.hu/alapok"}, None)))
    assert v["via"] == "lightpanda" and "HU0000700059" in v["markdown"]
    assert len(v["markdown"]) > 6000 and "truncated" not in v["markdown"]


def test_ha_egyik_bongeszo_sem_renderel_kimondja(monkeypatch):
    async def semmi(*a, **kw):
        return None
    monkeypatch.setattr(server, "BRAVE_MCP_ENABLED", True)
    monkeypatch.setattr(server, "_brave_mcp_call", semmi)
    monkeypatch.setattr(lekeres, "_lightpanda", semmi)
    monkeypatch.setattr(lekeres, "_engine", semmi)
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool("web_scrape", {"url": "https://alapok.raiffeisen.hu/alapok"}, None)))
    assert "Brave, Lightpanda, Engine" in v["error"]


def test_a_mukodo_brave_marad_az_elso(monkeypatch):
    async def brave_jo(eszkoz, args, timeout=60.0):
        return {"url": args["url"], "title": "Alapok", "markdown": ALAPLISTA}

    async def tilos(*a, **kw):
        raise AssertionError("működő Brave mellett nem kell tartalék")
    monkeypatch.setattr(server, "BRAVE_MCP_ENABLED", True)
    monkeypatch.setattr(server, "_brave_mcp_call", brave_jo)
    monkeypatch.setattr(lekeres, "renderelt", tilos)
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool("web_scrape", {"url": "https://alapok.raiffeisen.hu/alapok"}, None)))
    assert v["via"] == "brave" and "HU0000700001" in v["markdown"]


# ══ 3. AZ ÖNVIZSGÁLAT VALÓDI RENDERT MÉR ══════════════════════════════════════

class _ProbaValasz:
    def __init__(self, code, text):
        self.status_code, self.text = code, text

    def json(self):
        return json.loads(self.text)


@pytest.mark.parametrize("valasz,ok", [
    (_ProbaValasz(200, json.dumps({"jsonrpc": "2.0", "id": 1, "error": {
        "code": -32000, "message": "Tool brave_scrape timeout after 25000ms"}})), False),
    (_ProbaValasz(200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(
        {"markdown": "# Example Domain\n\nThis domain is for use in documentation examples."})}]}})), True),
])
def test_a_brave_proba_a_renderelest_meri(monkeypatch, valasz, ok):
    monkeypatch.setattr(server, "BRAVE_MCP_ENABLED", True)
    monkeypatch.setenv("BRAVE_MCP_URL", "https://brave.example/mcp")
    monkeypatch.setattr(server, "_proba_keres", lambda *a, **kw: (valasz, []))
    r = server._probe_brave_scrape()
    assert r.ok is ok
    if not ok:
        assert "timeout" in r.detail and "nem renderelt" in r.detail


# ══ 4. A LIFERAY-FÉLE PDF-CÍM (…/ALAP-LAP-RAPAN-1908.pdf/<uuid>) ══════════════

KID_URL = "https://alapok.raiffeisen.hu/documents/10514/180368/ALAP-LAP-RAPAN-1908.pdf/f27a3287-64e1-2eab-35f0"


def test_a_pdf_cim_a_kozepen_is_pdf():
    assert lekeres.pdf_e(KID_URL)
    assert not lekeres.pdf_e("https://x.hu/pdf-utmutato/")


def test_a_keresesi_talalat_pdfje_szoveg_nem_binaris_szemet(monkeypatch):
    import httpx

    class V:
        status_code, headers, text = 200, {"content-type": "application/octet-stream"}, "%PDF-1.7 \x00\x01 bináris"
        content = b"%PDF-1.7\n\x00\x01\x02 binaris"

    class K:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            return V()
    monkeypatch.setattr(httpx, "AsyncClient", K)
    monkeypatch.setattr(lekeres, "pdf_szoveg", lambda raw, **kw: ("Folyó költség: 1,76%. Ajánlott tartási idő: 3 év. "
                                                                   * 10, 4, 4))
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", False)
    lapok = _run(server._fetch_page_contents([KID_URL], limit=1))
    assert len(lapok) == 1 and "via http/pdf" in lapok[0] and "Folyó költség: 1,76%" in lapok[0]
    assert "\x00" not in lapok[0]


# ══ 5. AZ ALAPKAMAT A GYORS, HIVATALOS ÚTON ═══════════════════════════════════

def test_a_policy_rates_eloszor_a_get_macro_indicatort_kerdezi(monkeypatch):
    import _statdata_client as sd
    hivasok = []

    async def call(tool, args):
        hivasok.append((tool, dict(args)))
        if tool == "get_macro_indicator" and args["country"] == "HU":
            return {"value": 5.5, "unit": "% per annum", "period": "2026-12-01", "status": "fresh",
                    "source_used": "scrape https://www.mnb.hu/Jegybanki_alapkamat_alakulasa",
                    "decision_date": "2026-11-17"}
        if tool == "get_macro_indicator" and args["country"] == "EA":
            return {"value": 2.25, "period": "2026-11-30", "status": "fresh", "source_used": "ECB"}
        raise sd.StatDataError("nincs")
    monkeypatch.setattr(sd, "STATDATA_URL", "https://statdata.example")
    monkeypatch.setattr(sd, "_call", call)
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool("policy_rates", {"countries": "HU,XM,ZZ"}, None)))
    assert v["kamatok"]["HU"]["value"] == 5.5 and "mnb.hu" in v["kamatok"]["HU"]["source_used"]
    assert v["kamatok"]["XM"]["value"] == 2.25 and v["hianyzik"] == ["ZZ"]
    assert ("get_macro_indicator", {"country": "EA", "indicator": "policy_rate"}) in hivasok
    assert not any(t == "get_policy_rates" for t, _ in hivasok)       # a lassú BIS-út nem kellett


# ══ 6. A WEB_FETCH A LAP LINKJEIT IS ADJA (nem kitalált címek) ═════════════════

ATTEKINTO = ('<html><body><nav><a href="/alapok/egyeb-alapok/kotveny-alap">Hazai Kötvény Alap</a>'
             '<a href="https://alapok.raiffeisen.hu/aktualis/priips_kid">KID-ek</a>'
             '<a href="/documents/10514/1/ALAP-LAP-RAPAN-1908.pdf/f27a">Alaplap (PDF)</a>'
             '<a href="https://facebook.com/raiffeisen">Facebook</a><a href="/style.css">x</a>'
             '<a href="mailto:a@b.hu">levél</a><a href="#top">fel</a>'
             '<a href="/alapok/egyeb-alapok/kotveny-alap">Hazai Kötvény Alap</a></nav>'
             + "<article>" + "<p>Az alapkezelő alapjai: kötvény, részvény, vegyes, ingatlan, abszolút hozamú.</p>" * 30
             + "</article></body></html>")


def test_az_oldal_linkjei_sajat_webhely_ismetles_nelkul():
    l = lekeres.oldal_linkek(ATTEKINTO, "https://alapok.raiffeisen.hu/alapok")
    assert l == [("Hazai Kötvény Alap", "https://alapok.raiffeisen.hu/alapok/egyeb-alapok/kotveny-alap"),
                 ("KID-ek", "https://alapok.raiffeisen.hu/aktualis/priips_kid"),
                 ("Alaplap (PDF)", "https://alapok.raiffeisen.hu/documents/10514/1/ALAP-LAP-RAPAN-1908.pdf/f27a")]


def test_a_web_fetch_eredmenyeben_ott_a_linklista(monkeypatch):
    async def get(url, timeout=None):
        return {"status": 200, "body": ATTEKINTO.encode(), "content_type": "text/html; charset=utf-8",
                "encoding": "utf-8"}
    monkeypatch.setattr(lekeres, "_get", get)
    r = _run(lekeres.oldal("https://alapok.raiffeisen.hu/alapok"))
    assert "Hazai Kötvény Alap → https://alapok.raiffeisen.hu/alapok/egyeb-alapok/kotveny-alap" in r["linkek"]
    assert not any("facebook" in x for x in r["linkek"])
