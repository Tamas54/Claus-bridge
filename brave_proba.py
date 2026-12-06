"""BRAVE-PRÓBA (2026-12-04, Faber #27) — a bukott scrape-próba OKA a brave-mcp saját válaszából, nem csak „HTTP 200”.

MIÉRT
-----
A #27-es lelet: „a böngésző nem renderelt (HTTP 200, 0 s)”. A próba jól mért: a scrape tényleg nem adott lapot. Az
okot viszont nem mondta ki, így a kérelem a Bridge műhelyébe ment, pedig a Bridge-ben nem volt mit javítani (a
`web_scrape` üres Brave-lapnál a Lightpandára esik, `lekeres.renderelt`). A 0 s azt jelenti, hogy a brave-mcp a
böngészőt meg sem próbálta. Ilyenkor HTTP 200-zal válaszol, és az indok a `result.content[0].text` JSON-jában van
(bravemcpprojekt, `src/brave-controller.js`, `scrape()`):
  * `error: "brave_down"`, `cf_status: "circuit_open"`, `retry_after`: a megszakító (CircuitBreaker) nem engedi át;
  * `error: "egress_blocked"`, `blocked.reason`: a kimenő-szűrő tiltotta a címet;
  * `content_usable: false`, `block_reason`: a lap megjött, de használhatatlan (challenge, üres váz).
A régi próba csak a JSON-RPC `error.message`-et olvasta, ez a három pedig a `result`-ban van.

A MEGSZAKÍTÓ BERAGADÁSA (a brave-mcp hibája, nem a Bridge-é)
------------------------------------------------------------
A `CircuitBreaker` 5 egymást követő böngésző-hiba után 60 s-ra nyit, utána `half_open`: a `canPass()` EGY
próbahívást enged át (`_probeInFlight = true`). Ha ez a hívás nem böngésző-osztályú hibával bukik (DNS-hiba, a crawl
saját oldal-határideje, a kapu-várakozás lejárta), sem `recordSuccess`, sem `recordFailure` nem fut. A jelző így
`true` marad, és onnantól minden scrape azonnal `brave_down`-t kap, `retry_after: 1`-gyel. A watchdog csak böngésző-
újraindításkor oldja, ami élő böngészőnél nem jön el. A 6 órás újjászületés oldja, üresjáratra várva akár 7 óra múlva.
A `/health` ezt mutatja: `breaker.state = "half_open"`, a saját böngésző-próba (`last_probe.ok`) zöld, és nem fut
scrape (`active_scrapes = 0`), vagyis a próbahívás nincs úton. Ha fut scrape, a beragadás nem dönthető el, és ezt a
szöveg kimondja.

MIT AD (a szerződés: a `server._probe_brave_scrape` erre kódol)
---------------------------------------------------------------
Minden függvény SOHA nem dob (a selfdiag 3. szabálya: a próba nem dobhat).
* `belso(valasz)`: a `tools/call` válasz belső dict-je (`result.content[0].text` JSON-ja); `{}`, ha nem az.
* `elutasitas(belso)`: a brave-mcp strukturált indoka szövegként; `""`, ha nincs.
* `health_url(mcp_url)`: a `BRAVE_MCP_URL` originjének `/health` címe; `""`, ha nem értelmezhető.
* `megszakito(health)`: a `/health` megszakító-állapota szövegként; `""`, ha nincs benne.
* `nem_renderelt(valasz, mp, mcp_url=…, keres=…, utoirat=…)`: a bukott próba teljes részlet-szövege. A `keres` a
  server `_proba_keres`-e (`(method, url, **kw) → (válasz | None, botlások)`); a `/health`-et csak `brave_down`-nál
  kéri, egyszer. A szövegben nincs URL és kulcs (a részlet Faber-kérelembe és Telegramra mehet).
"""
from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import urlsplit

_ALAP = "a böngésző nem renderelt"


def _json(valasz: Any) -> Any:
    try:
        return valasz.json()
    except Exception:  # noqa: BLE001 — nem JSON a válasz
        return None


def _rpc_hiba(valasz: Any) -> str:
    """A JSON-RPC `error.message` (pl. „Tool brave_scrape timeout after 25000ms”), 120 karakterig."""
    d = _json(valasz)
    hiba = d.get("error") if isinstance(d, dict) else None
    return str((hiba or {}).get("message") or "")[:120] if isinstance(hiba, dict) else ""


def belso(valasz: Any) -> dict:
    d = _json(valasz)
    eredmeny = d.get("result") if isinstance(d, dict) else None
    tartalom = eredmeny.get("content") if isinstance(eredmeny, dict) else None
    if not isinstance(tartalom, list) or not tartalom or not isinstance(tartalom[0], dict):
        return {}
    try:
        b = json.loads(tartalom[0].get("text") or "")
    except (TypeError, ValueError):
        return {}
    return b if isinstance(b, dict) else {}


def _megszakito_zarva(b: dict) -> bool:
    return b.get("error") == "brave_down" or b.get("cf_status") == "circuit_open"


def elutasitas(b: dict) -> str:
    try:
        hiba, cf = str(b.get("error") or ""), str(b.get("cf_status") or "")
        if _megszakito_zarva(b):
            ra = b.get("retry_after")
            return ("a brave-mcp megszakítója nem engedte át, a böngészőt meg sem próbálta (brave_down"
                    + (f", retry_after {ra} s" if ra is not None else "") + ")")
        if hiba == "egress_blocked" or cf == "egress_blocked":
            blokk = b.get("blocked")
            ok = str(blokk.get("reason") or "") if isinstance(blokk, dict) else ""
            return f"a brave-mcp kimenő-szűrője tiltotta a címet (egress_blocked{': ' + ok[:80] if ok else ''})"
        if hiba:
            return f"a brave-mcp hibát adott: {hiba[:120]}" + (f" ({cf[:40]})" if cf else "")
        if b.get("content_usable") is False:
            return f"a lap megjött, de használhatatlan (block_reason: {str(b.get('block_reason') or '?')[:60]})"
        if b:
            md = str(b.get("markdown") or b.get("text") or "")
            return f"nem a várt lap jött vissza ({len(md)} karakter)"
    except Exception:  # noqa: BLE001
        pass
    return ""


def health_url(mcp_url: str) -> str:
    try:
        u = urlsplit((mcp_url or "").strip())
    except ValueError:
        return ""
    return f"{u.scheme}://{u.netloc}/health" if u.scheme in ("http", "https") and u.netloc else ""


def megszakito(h: dict) -> str:
    try:
        br = h.get("breaker") if isinstance(h.get("breaker"), dict) else {}
        allapot = str(br.get("state") or "")
        if not allapot:
            return ""
        utolso = h.get("last_probe") if isinstance(h.get("last_probe"), dict) else {}
        bongeszo_el = utolso.get("ok") is True or h.get("status") == "ok"
        fut = h.get("active_scrapes")
        if allapot == "half_open" and bongeszo_el and fut == 0:
            return ("/health: a megszakító félig nyitott állapotban (half_open) BERAGADT: a böngésző él (a brave-mcp "
                    "saját próbája zöld), scrape nem fut, mégis minden scrape-et azonnal elutasít. A brave-mcp hibája "
                    "(brave-controller.js, CircuitBreaker: a half_open próbahívás, ha nem böngésző-hibával bukik, sem "
                    "sikert, sem kudarcot nem rögzít); a brave-mcp újraindítása oldja")
        if allapot == "half_open":
            return (f"/health: a megszakító félig nyitva (half_open), {fut if fut is not None else '?'} scrape fut: "
                    "vagy épp a próbahívása megy, vagy beragadt; a böngésző "
                    + ("él" if bongeszo_el else "nem válaszol"))
        if allapot == "open":
            return (f"/health: a megszakító nyitva ({br.get('consecutive_failures', '?')} egymást követő "
                    f"böngésző-hiba után; {br.get('retry_after', '?')} s múlva enged próbahívást)")
        return f"/health: megszakító {allapot[:20]}, a böngésző " + ("él" if bongeszo_el else "nem válaszol")
    except Exception:  # noqa: BLE001
        return ""


def _health(mcp_url: str, keres: Callable) -> dict | None:
    """A brave-mcp `/health`-je; `None`, ha nem olvasható (a szerv akkor is JSON-t ad, ha 503 — halott böngésző)."""
    url = health_url(mcp_url)
    if not url:
        return None
    try:
        r, _ = keres("GET", url, timeout=15, headers={"Accept": "application/json", "User-Agent": "claus-bridge/1.0"})
    except Exception:  # noqa: BLE001
        return None
    h = _json(r) if r is not None else None
    return h if isinstance(h, dict) else None


def nem_renderelt(valasz: Any, mp: float, *, mcp_url: str = "", keres: Callable | None = None,
                  utoirat: str = "") -> str:
    try:
        alap = f"{_ALAP} (HTTP {getattr(valasz, 'status_code', '?')}, {mp:.0f} s"
        rpc = _rpc_hiba(valasz)
        if rpc:
            return f"{alap}: {rpc})" + utoirat
        b = belso(valasz)
        ok = elutasitas(b)
        if not ok:
            return alap + ")" + utoirat
        szoveg = f"{alap}): {ok}"
        if _megszakito_zarva(b) and keres is not None:
            h = _health(mcp_url, keres)
            allapot = megszakito(h) if h is not None else ""
            szoveg += f"; {allapot}" if allapot else "; a /health nem olvasható, a megszakító állapota ismeretlen"
        return szoveg + utoirat
    except Exception as e:  # noqa: BLE001 — a próba sose dobhat
        return f"{_ALAP} (a részlet nem készült el: {type(e).__name__})"
