"""12-01 — SSRF-őr a fetch-láncon (OpenClaw `infra/net/ssrf.ts` tanulsága). Mérve előtte: a lánc a 127.0.0.1-et és a
Railway belső hálóját (`*.railway.internal`) is letöltötte, az átirányítást is követve."""
import asyncio
import functools

import httpx
import pytest

import lekeres
import server


def _run(c):
    return asyncio.run(c)


@pytest.mark.ssrf_valodi
@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8080/api/ui", "http://localhost:8080/", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/", "http://100.64.0.1/", "http://[::ffff:127.0.0.1]/", "http://0x7f000001/",
    "http://[fd12:3456::1]:5432/",
])
def test_valodi_ellenorzo_tiltja_a_belso_cimet(url):
    assert lekeres.ssrf_ok(url), f"átengedte: {url}"


@pytest.mark.ssrf_valodi
def test_valodi_ellenorzo_a_nyilvanos_ip_literalt_atengedi():
    assert lekeres.ssrf_ok("https://1.1.1.1/") is None


def test_tiltott_cimre_egyik_fok_sem_indul(monkeypatch):
    async def tilos(*a, **kw):
        pytest.fail("tiltott címre letöltés indult")
    for nev in ("_get", "_lightpanda", "_brave", "_engine"):
        monkeypatch.setattr(lekeres, nev, tilos)
    for url in ("http://lightpanda.railway.internal:8080/mcp", "http://127.0.0.1:8080/", "http://localhost/"):
        v = _run(lekeres.oldal(url))
        assert v.get("tiltva") == "ssrf" and "belső" in v["error"], v


def _atiranyito(monkeypatch, cel):
    """A VALÓDI `_kliens` (hookkal) — csak a hálózat helyett egy hamis szerver: a nyilvános oldal belső címre irányít."""
    hivott = []

    def kezelo(request):
        hivott.append(str(request.url))
        if request.url.host == "nyilvanos.hu":
            return httpx.Response(302, headers={"location": cel})
        return httpx.Response(200, text="<html><body>" + "BELSŐ TITOK " * 200 + "</body></html>")

    monkeypatch.setattr(httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(kezelo)))
    return hivott


def test_atiranyitas_belso_cimre_megall(monkeypatch):
    hivott = _atiranyito(monkeypatch, "http://10.1.2.3/admin")

    async def tilos(*a, **kw):
        pytest.fail("az átirányítás után a lánc tovább próbálkozott")
    for nev in ("_lightpanda", "_brave", "_engine"):
        monkeypatch.setattr(lekeres, nev, tilos)
    v = _run(lekeres.oldal("https://nyilvanos.hu/cikk"))
    assert v.get("tiltva") == "ssrf" and "irányít át" in v["error"], v
    assert hivott == ["https://nyilvanos.hu/cikk"], f"a belső címre kérés ment ki: {hivott}"


def test_atiranyitas_nyilvanos_cimre_rendben(monkeypatch):
    hivott = _atiranyito(monkeypatch, "https://masik.hu/cikk")
    v = _run(lekeres.oldal("https://nyilvanos.hu/cikk"))
    assert "error" not in v and "BELSŐ TITOK" in v["content"]
    assert hivott == ["https://nyilvanos.hu/cikk", "https://masik.hu/cikk"]


def test_keresesi_talalat_belso_cimet_kihagyja(monkeypatch):
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", False)
    hivott = _atiranyito(monkeypatch, "https://masik.hu/")
    out = _run(server._fetch_page_contents(["http://127.0.0.1:8080/api/ui", "https://masik.hu/"], limit=2))
    assert "http://127.0.0.1:8080/api/ui" not in hivott
    assert len(out) == 1 and "masik.hu" in out[0]


def test_rizsraketa_web_fetch_belso_cimre_tiltva():
    import json
    v = json.loads(_run(server._dispatch_subagent_tool("web_fetch", {"url": "http://postgres.railway.internal:5432/"})))
    assert v.get("tiltva") == "ssrf"
