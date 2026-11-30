"""
LIGHTPANDA — a fetch-lánc 2. foka (JS-render → markdown).

MIÉRT VAN KAPU, ÉS MIÉRT AZONNAL
--------------------------------
A Lightpanda a BLOKKOLT oldalt is sikerként jelenti. Mérve 2026-08-30:
a reuters.com DataDome mögött ÜRES stringet adott vissza `isError: false`-szal
és HTTP 200-zal. Nincs MCP-megfelelője a CLI `--fail-on-http-error`-jának, és
HTTP-státuszt egyáltalán nem ad vissza — tehát a hívónak a TÖRZSET kell
megítélnie. A 200 nem bizonyíték.

Rosszabb: hideg szerveren, GYORS hálón 5 egyidejű kérésből 3 jött vissza üresen,
ugyanígy `isError: false`-szal. Minél gyorsabb a hálózat, annál valószínűbb.

Amit ezek a tesztek őriznek:
  1. kikapcsolt Lightpanda = NULLA viselkedés-változás (a fok opt-in),
  2. a kapu: üres / rövid / cookie-fal / isError → degradálás, nem szemét,
  3. a session MINDIG lezárul (35 MB/session, semmi nem takarítja),
  4. a GAZDAGABB eredmény nyer, nem a későbbi,
  5. a Tier1 bukása LÁTHATÓ marad (nem logger.debug),
  6. a fok sose dob — egy letöltő-réteg nem ölhet meg egy keresési kört.
"""

import asyncio

import pytest

import server


def _run(coro):
    return asyncio.run(coro)


# ── Egy hamis httpx.AsyncClient, ami naplózza a hívásokat ────────────────

class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


class FakeClient:
    """A `server` modulba injektált httpx-helyettes. Rögzíti a POST-okat és a
    DELETE-eket, hogy a session-higiénia MÉRHETŐ legyen, ne remélt."""

    log: list = []
    response: FakeResponse = FakeResponse()
    raise_on_post: Exception | None = None

    def __init__(self, *a, **kw):
        self.timeout = kw.get("timeout")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, headers=None):
        FakeClient.log.append(("POST", url, (headers or {}).get("Mcp-Session-Id"),
                              (headers or {}).get("Content-Type")))
        if FakeClient.raise_on_post:
            raise FakeClient.raise_on_post
        return FakeClient.response

    async def request(self, method, url, headers=None):
        FakeClient.log.append((method, url, (headers or {}).get("Mcp-Session-Id"), None))
        return FakeResponse(202)


@pytest.fixture
def lp(monkeypatch):
    import httpx
    FakeClient.log = []
    FakeClient.raise_on_post = None
    FakeClient.response = FakeResponse()
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:8080/mcp")
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    return FakeClient


def _ok(text):
    return FakeResponse(200, {"jsonrpc": "2.0", "id": 1,
                              "result": {"content": [{"type": "text", "text": text}],
                                         "isError": False}})


# ⚠️ CIKK-ALAKÚ teszt-adat: a kapu néhány HOSSZÚ mondatot vár, nem sok rövid
# sort. Rövid, ismételt mondatokkal a kapu jogosan dobja ki — a mérőeszköz
# fogná meg a tesztadatot, nem fordítva.
_SENTENCE = ("A Monetáris Tanács a mai ülésén az alapkamat változatlanul hagyásáról "
             "döntött, és a közlemény szerint a döntést az inflációs pálya indokolta. ")
ARTICLE = _SENTENCE * 8      # ~1200 karakter, 8 hosszú mondat


# ── 1. Kikapcsolva = nulla változás ──────────────────────────────────────

def test_disabled_returns_none_without_touching_the_network(monkeypatch):
    import httpx
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", False)

    def explode(*a, **kw):
        raise AssertionError("kikapcsolt Lightpanda NEM nyithat kapcsolatot")

    monkeypatch.setattr(httpx, "AsyncClient", explode)
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


# ── 2. A KAPU ────────────────────────────────────────────────────────────

def test_good_page_passes(lp):
    lp.response = _ok(ARTICLE)
    out = _run(server._lightpanda_markdown("https://index.hu/cikk"))
    assert out and out.startswith("A Monetáris Tanács")


def test_empty_body_with_iserror_false_is_rejected(lp):
    """A reuters-eset: 0 karakter, isError:false, HTTP 200. Ez NEM siker."""
    lp.response = _ok("")
    assert _run(server._lightpanda_markdown("https://www.reuters.com/")) is None


def test_short_body_is_rejected(lp):
    """A hideg-indítású versenyhelyzet ugyanígy néz ki: rövid/üres törzs."""
    lp.response = _ok("x" * 499)
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


def test_consent_wall_is_rejected(lp):
    """A 444.hu 48 karakteres cookie-fala isError:false-szal jött. Egy hosszabb
    consent-szöveg is fal, nem cikk."""
    wall = ("Az Ön adatainak védelme fontos a számunkra. TOVÁBBI LEHETŐSÉGEK. "
            "Elfogadom a sütiket. ") * 12          # >500, de <2000 és consent
    assert 500 < len(wall) < 2000
    lp.response = _ok(wall)
    assert _run(server._lightpanda_markdown("https://444.hu/")) is None


@pytest.mark.parametrize("blocker", [
    "# Forbidden. IP: 89.223.199.110. If you are not a bot, please contact "
    "support and provide the identifier shown on this page. " * 8,
    "Please enable JS and disable any ad blocker to continue browsing here. " * 10,
    "# Security Verification. Incompatible browser extension or network "
    "configuration detected on this connection. " * 8,
    "Seite nicht gefunden. Die von Ihnen aufgerufene Seite existiert nicht mehr. " * 10,
])
def test_blocker_pages_are_rejected(lp, blocker):
    """Blokkoló oldal HTTP 200-zal. Mind MÉRT szöveg (tass.ru, nytimes.com,
    ft.com, faz.net) — a 200 nem bizonyíték."""
    lp.response = _ok(blocker)
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


def test_navigation_list_is_not_an_article(lp):
    """1000+ karakteres navigációs lista. A HOSSZ önmagában nem különbözteti
    meg a cikktől — a hosszú mondatok száma igen."""
    nav = "\n".join(["Belföld", "Külföld", "Gazdaság", "Sport", "Kultúra"] * 60)
    assert len(nav) > 1000
    lp.response = _ok(nav)
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


def test_a_shorter_real_article_still_passes(lp):
    """A szigorítás nem lehet szigorúbb, mint amit a termék valóban kap."""
    lp.response = _ok(_SENTENCE * 4)
    assert _run(server._lightpanda_markdown("https://x.example/")) is not None


def test_long_article_mentioning_cookies_is_kept(lp):
    """A consent-szűrő NEM dobhat ki egy valódi, hosszú cikket, ami történetesen
    a sütikről szól — különben a kapu maga lesz a hibafelület."""
    article = ("A cookie-szabályozás új szakaszába lépett az Európai Unió, és a "
               "hatóság szerint a változás minden nagyobb kiadót érinteni fog. ") * 30
    assert len(article) > 2000
    lp.response = _ok(article)
    assert _run(server._lightpanda_markdown("https://x.example/")) is not None


def test_iserror_true_is_rejected(lp):
    lp.response = FakeResponse(200, {"result": {
        "content": [{"text": "navigation failed: CouldntResolveHost"}], "isError": True}})
    assert _run(server._lightpanda_markdown("https://nope.invalid/")) is None


def test_rpc_error_is_rejected(lp):
    lp.response = FakeResponse(200, {"error": {"code": -32601, "message": "no such tool"}})
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


def test_non_200_is_rejected(lp):
    lp.response = FakeResponse(415, None, "unsupported media type")
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


def test_exception_never_escapes(lp):
    """Egy letöltő-fok nem ölhet meg egy keresési kört."""
    lp.raise_on_post = RuntimeError("connection reset")
    assert _run(server._lightpanda_markdown("https://x.example/")) is None


# ── 3. Session-higiénia ──────────────────────────────────────────────────

def test_session_is_closed_on_success(lp):
    lp.response = _ok(ARTICLE)
    _run(server._lightpanda_markdown("https://index.hu/"))
    methods = [m for m, *_ in lp.log]
    assert methods == ["POST", "DELETE"], f"nem záródott a session: {methods}"
    post_sid, delete_sid = lp.log[0][2], lp.log[1][2]
    assert post_sid and post_sid == delete_sid, "más sessiont zártunk le, mint amit nyitottunk"


def test_session_is_closed_even_when_the_call_fails(lp):
    """35 MB/session — a szivárgás nem függhet attól, sikerült-e a letöltés."""
    lp.raise_on_post = RuntimeError("boom")
    _run(server._lightpanda_markdown("https://x.example/"))
    assert "DELETE" in [m for m, *_ in lp.log], "bukás után bennmaradt a session"


def test_each_call_gets_its_own_session(lp):
    lp.response = _ok(ARTICLE)
    _run(server._lightpanda_markdown("https://a.example/"))
    _run(server._lightpanda_markdown("https://b.example/"))
    sids = {sid for m, _u, sid, _c in lp.log if m == "POST"}
    assert len(sids) == 2, "két hívás ugyanazt a sessiont használta"


def test_content_type_is_sent(lp):
    """Content-Type nélkül a szerver 415-öt ad — mérve."""
    lp.response = _ok(ARTICLE)
    _run(server._lightpanda_markdown("https://x.example/"))
    assert lp.log[0][3] == "application/json"


# ── 4. A gazdagabb eredmény nyer ─────────────────────────────────────────

def test_lightpanda_wins_when_it_returns_more(monkeypatch):
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)

    async def thin_get(urls, limit=2):
        raise AssertionError("nem ezt kellene hívni")

    async def fake_lp(url, max_bytes=20000, timeout=None):
        return "LP" + "y" * 3000

    monkeypatch.setattr(server, "_lightpanda_markdown", fake_lp)

    import httpx

    class ShellClient(FakeClient):
        async def get(self, url, headers=None):
            return FakeResponse(200, None, '<html><div id="__next"></div></html>')

    monkeypatch.setattr(httpx, "AsyncClient", ShellClient)
    out = _run(server._fetch_page_contents(["https://spa.example/cikk"]))
    assert out and "via lightpanda" in out[0]


def test_plain_get_wins_when_lightpanda_returns_less(monkeypatch):
    """A fallback NEM ronthat: ha a Lightpanda kevesebbet hoz, mint a sima GET,
    a sima GET marad. Enélkül a fok néma minőségromlás lenne."""
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)

    async def fake_lp(url, max_bytes=20000, timeout=None):
        return "rövidebb"

    monkeypatch.setattr(server, "_lightpanda_markdown", fake_lp)

    import httpx
    body = "<html><div id='__next'></div>" + ("valódi bekezdés " * 100) + "</html>"

    class RichClient(FakeClient):
        async def get(self, url, headers=None):
            return FakeResponse(200, None, body)

    monkeypatch.setattr(httpx, "AsyncClient", RichClient)
    out = _run(server._fetch_page_contents(["https://x.example/"]))
    assert out and "via http" in out[0]


def test_lightpanda_not_called_for_a_healthy_static_page(monkeypatch):
    """A drága fok csak akkor induljon, ha az olcsó tényleg elhasalt."""
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    called = []

    async def fake_lp(url, max_bytes=20000, timeout=None):
        called.append(url)
        return "x" * 5000

    monkeypatch.setattr(server, "_lightpanda_markdown", fake_lp)

    import httpx
    body = "<html><article>" + ("rendes cikkszöveg " * 100) + "</article></html>"

    class StaticClient(FakeClient):
        async def get(self, url, headers=None):
            return FakeResponse(200, None, body)

    monkeypatch.setattr(httpx, "AsyncClient", StaticClient)
    out = _run(server._fetch_page_contents(["https://static.example/"]))
    assert not called, "statikus oldalon fölöslegesen indult a JS-fok"
    assert out and "via http" in out[0]


# ── 5. A JS-váz felismerése ──────────────────────────────────────────────

@pytest.mark.parametrize("text,raw,expected", [
    ("", "", True),                                        # semmi
    ("x" * 100, "<html></html>", True),                    # túl kevés próza
    ("x" * 900, '<div id="root"></div>', True),            # React-váz
    ("x" * 900, "<script>__NEXT_DATA__={}</script>", True),
    ("x" * 900, "<article>rendes</article>", False),       # valódi cikk
])
def test_js_shell_detection(text, raw, expected):
    assert server._looks_js_rendered(text, raw) is expected


# ── 6. Sorosítás ─────────────────────────────────────────────────────────

def test_serialised_by_design():
    """A böngésző-munka egyetlen worker-szálon fut a Lightpandában (V8 isolate
    thread-affin). Az egyidejűség nulla nyereség ÉS aktív kockázat: hideg
    szerveren 5-ből 3 egyidejű kérés üresen jött vissza."""
    assert server._LIGHTPANDA_SEMAPHORE._value == 1


# ── 7. A Host-fejléc — ez ölte volna meg NÉMÁN az egész fokot ────────────

def test_host_header_is_localhost_not_the_internal_name(lp):
    """A Lightpanda MCP-szervere DNS-rebinding-védelmet futtat: a Host fejléc
    CSAK `localhost:<port>` vagy IP-literál lehet, minden más 403 — és nincs
    kapcsoló, ami feloldaná. A Railway privát hálóján a cím
    `<svc>.railway.internal`, tehát a naiv hívás NÉMÁN 403-at kap. Élesben
    pontosan ez történt, a bekötés napján, 11 ms alatt."""
    lp.response = _ok(ARTICLE)
    _run(server._lightpanda_markdown("https://x.example/"))
    # a FakeClient a POST-nál csak a session-idet és a content-type-ot naplózza,
    # ezért itt közvetlenül a fejléc-építést mérjük
    import httpx
    captured = {}

    class HeaderSpy(FakeClient):
        async def post(self, url, json=None, headers=None):
            captured.update(headers or {})
            return FakeClient.response

    monkey = HeaderSpy
    orig = httpx.AsyncClient
    httpx.AsyncClient = monkey
    try:
        _run(server._lightpanda_markdown("https://x.example/"))
    finally:
        httpx.AsyncClient = orig

    assert captured.get("Host") == "localhost:8080", (
        f"a Host fejléc {captured.get('Host')!r} — a Lightpanda ezt 403-mal "
        f"utasítja el; csak 'localhost:<port>' vagy IP-literál megy át"
    )
    assert not any(k.lower() == "origin" for k in captured), (
        "Origin fejlécet küldtünk — a szerver a puszta JELENLÉTÉRE 403-at ad"
    )


def test_host_port_comes_from_the_url(monkeypatch):
    import httpx
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:9999/mcp")
    captured = {}

    class HeaderSpy(FakeClient):
        async def post(self, url, json=None, headers=None):
            captured.update(headers or {})
            return _ok(ARTICLE)

    monkeypatch.setattr(httpx, "AsyncClient", HeaderSpy)
    _run(server._lightpanda_markdown("https://x.example/"))
    assert captured.get("Host") == "localhost:9999", "a Host portja nem a URL-ből jön"


# ── 8. A session-zárás is localhost-Host-tal megy (11-30, élesben mérve) ──

def test_delete_carries_the_localhost_host_header(monkeypatch):
    """Élesben, a bekötés estéjén: a POST átment, de minden DELETE-et a
    rebinding-őr elutasított ("rejected request host"), mert a lezárásból
    hiányzott a Host. Így MINDEN hívás ~35 MB-os sessiont hagyott bent."""
    import httpx
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:8080/mcp")
    deletes = []

    class DeleteSpy(FakeClient):
        async def post(self, url, json=None, headers=None):
            return _ok(ARTICLE)

        async def request(self, method, url, headers=None):
            deletes.append((method, dict(headers or {})))
            return FakeResponse(202)

    monkeypatch.setattr(httpx, "AsyncClient", DeleteSpy)
    _run(server._lightpanda_markdown("https://x.example/"))
    assert deletes and deletes[0][0] == "DELETE"
    assert deletes[0][1].get("Host") == "localhost:8080", (
        f"a DELETE Host-ja {deletes[0][1].get('Host')!r} — a Lightpanda 403-mal dobja, a session bent marad")
    assert deletes[0][1].get("Mcp-Session-Id")


# ── 9. Az önvizsgálat ÉLŐ próbája: render + zárás, nem a cikk-kapu ───────

class _R:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code, self._p, self.text = status_code, payload, text

    def json(self):
        return self._p


def _proba_kornyezet(monkeypatch, post, delete):
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:8080/mcp")
    hivasok = []

    def fake(method, url, **kw):
        hivasok.append((method, kw.get("headers") or {}))
        return (post if method == "POST" else delete), []

    monkeypatch.setattr(server, "_proba_keres", fake)
    return hivasok


# Az ÉLES kimenet (11-30): a <h1> nincs benne, csak a bekezdés — 156 karakter.
_EXAMPLE = ("This domain is for use in documentation examples without needing permission. "
            "This is not a service; avoid relying on it for anything important. Learn more")


def test_probe_green_on_short_known_page(monkeypatch):
    """Az example.com 156 karakter — a cikk-kapun elbukik, de a FOK él.
    A régi próba ezért mérte az élő Lightpandát halottnak."""
    h = _proba_kornyezet(monkeypatch,
                         _R(200, {"result": {"content": [{"text": _EXAMPLE}], "isError": False}}),
                         _R(202))
    ok, detail, chars = server._lightpanda_proba()
    assert ok is True, detail
    assert chars == len(_EXAMPLE)
    assert [m for m, _ in h] == ["POST", "DELETE"]
    assert all(hd.get("Host") == "localhost:8080" for _, hd in h)
    assert h[0][1]["Mcp-Session-Id"] == h[1][1]["Mcp-Session-Id"]


def test_probe_red_when_session_close_is_rejected(monkeypatch):
    _proba_kornyezet(monkeypatch,
                     _R(200, {"result": {"content": [{"text": _EXAMPLE}], "isError": False}}),
                     _R(403, text="Forbidden"))
    ok, detail, _ = server._lightpanda_proba()
    assert ok is False
    assert "lezárása bukott" in detail and "403" in detail


@pytest.mark.parametrize("post,jel", [
    (_R(403, text="Forbidden"), "HTTP 403"),
    (_R(200, {"error": {"code": -32601}}), "RPC-hiba"),
    (_R(200, {"result": {"content": [{"text": "CouldntConnect"}], "isError": True}}), "hibát adott"),
    (_R(200, {"result": {"content": [{"text": ""}], "isError": False}}), "nem a várt oldal"),
])
def test_probe_red_on_render_failures(monkeypatch, post, jel):
    _proba_kornyezet(monkeypatch, post, _R(202))
    ok, detail, _ = server._lightpanda_proba()
    assert ok is False and jel in detail, detail


def test_probe_transport_failure(monkeypatch):
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", True)
    monkeypatch.setattr(server, "LIGHTPANDA_URL", "http://lp.railway.internal:8080/mcp")
    monkeypatch.setattr(server, "_proba_keres", lambda m, u, **kw: (None, ["ConnectError: refused"]))
    ok, detail, _ = server._lightpanda_proba()
    assert ok is False and "transport" in detail and "refused" in detail


def test_probe_unknown_when_not_configured(monkeypatch):
    monkeypatch.setattr(server, "LIGHTPANDA_ENABLED", False)
    ok, detail, _ = server._lightpanda_proba()
    assert ok is None and "LIGHTPANDA_URL" in detail
    assert server._probe_lightpanda().ok is None


def test_probe_releases_the_render_queue(monkeypatch):
    _proba_kornyezet(monkeypatch, _R(500, text="x"), _R(202))
    server._lightpanda_proba()
    assert server._LIGHTPANDA_SEMAPHORE.acquire(timeout=0), "a próba bent hagyta a render-sor zárát"
    server._LIGHTPANDA_SEMAPHORE.release()
