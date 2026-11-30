"""KASSZA — SZOLGÁLTATÓ-ADAPTEREK (Opus-prompt 10, Fázis 0, 2026-11-30): szolgáltatónként egy kis függvény → `Eredmeny`.

A SZABÁLYOK (a `kassza.py` fejléce szerint)
-------------------------------------------
* Hiba esetén `osszeg=None` és a hiba oka (HTTP-státusz, a szolgáltató rövid üzenete) — SOHA nem 0.
* A kulcs csak környezeti változóból jön, és sehova nem kerül: se a hibaszövegbe, se a naplóba, se a tárolt mérésbe
  (`_tiszta` minden kimenő szövegből kitakarja; a teszt keres rá).
* Ami a válaszban személyes vagy kártyaadat (e-mail, név, a Hostman `autopay_card_info`-ja), az nem kerül át: minden
  adapter csak a felsorolt mezőket veszi ki.
* A hálózat a hívóé: minden adapter egy `httpx.Client`-et kap (a teszt `httpx.MockTransport`-tal hív, hálózat nélkül).

A MÉRÉS (2026-11-30, valódi hívásokkal, kulcs naplózása nélkül; a táblázat az átadásban)
---------------------------------------------------------------------------------------
* SiliconFlow `GET /v1/user/info` mindkét kulccsal: HTTP 410, `code 20092` „This endpoint is deprecated and is no longer
  available.” A dokumentáció (docs.siliconflow.com) még `deprecated: false`-t ír — a szerver dönt. Egyenleg-API nincs:
  a SiliconFlow kézi egyenleg + mért költés úton megy. Ha a végpont egyszer visszajön (200), az adapter használja.
* Anthropic `GET /v1/organizations/cost_report` a sima kulccsal: HTTP 401 „The Admin API requires an Admin API key”.
  Admin-kulccsal napi költést ad (centben, tizedes szövegként). Előre fizetett egyenleget API nem ad: kézi egyenleg.
* Venice `GET /api/v1/api_keys/rate_limits` (docs.venice.ai): `data.balances.USD`, `DIEM`, `BUNDLED_CREDITS`. Kulcs
  nélkül HTTP 402 (x402: „Authentication required”) — a 402 itt NEM elfogyott egyenleg, ezért az adapter kimondja.
* Railway GraphQL (`backboard.railway.com/graphql/v2`, a séma kulcs nélkül olvasható): `Customer.currentUsage`,
  `creditBalance`, `billingPeriod`, `usageLimit { hardLimit softLimit isOverLimit }`. Kulcs (`RAILWAY_API_TOKEN`) nincs.
* Hostman `GET https://api.hostman.com/api/v1/account/finances`: kulcs nélkül HTTP 401 (a végpont él). A válasz alakja a
  Timeweb Cloud OpenAPI-leírása szerint (ugyanaz az `/api/v1/` útrendszer): `finances.balance`, `currency`,
  `hourly_cost`, `monthly_cost`, `hours_left`. Kulcs (`HOSTMAN_API_TOKEN`) nincs.
* RDAP (`rdap.org` → a regiszter RDAP-ja): `.com` él (Verisign, `events[eventAction=expiration]`); `.hu`, `.io`: „No
  RDAP service is available” (404) → a lejárat ismeretlen, kézzel adható meg.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from kassza import Meres

logger = logging.getLogger("kassza_adapter")

IDOKORLAT_S = 20.0

SF_ALAP_URL = "https://api.siliconflow.com/v1"
VENICE_ALAP_URL = "https://api.venice.ai/api/v1"
ANTHROPIC_ALAP_URL = "https://api.anthropic.com/v1"
RAILWAY_GRAPHQL = "https://backboard.railway.com/graphql/v2"
HOSTMAN_ALAP_URL = "https://api.hostman.com/api/v1"
RDAP_ALAP_URL = "https://rdap.org"


@dataclass
class Eredmeny:
    """Egy szolgáltató egy mérése. `fajta`: egyenleg | koltes (utólag fizetett: nincs „kifogyás”, csak a limit) |
    lejarat (domain). `adat`: a kiegészítő számok (havi költés, limit, órák hátra…), személyes adat nélkül."""
    szolgaltato: str
    meres: Meres
    penznem: str = "USD"
    fajta: str = "egyenleg"
    lejar: float | None = None
    napi_koltes: list[tuple[float, float]] = field(default_factory=list)     # (a nap vége, USD) — Admin API
    adat: dict = field(default_factory=dict)


def _tiszta(szoveg: str, titkok: tuple[str, ...] = ()) -> str:
    """Kimenő szöveg kulcs nélkül: a megadott titkok és minden kulcs-alakú szó kitakarva, legfeljebb 200 jel."""
    s = str(szoveg or "")
    for t in titkok:
        if t and len(t) >= 6:
            s = s.replace(t, "<kulcs>")
    s = re.sub(r"\b(sk-[A-Za-z0-9_-]{8,}|Bearer\s+\S+)", "<kulcs>", s)
    return s[:200]


def _hiba(nev: str, ido: float, ok: str, titkok: tuple[str, ...] = (), **kw) -> Eredmeny:
    return Eredmeny(nev, Meres(ido, None, forras="api", hiba=_tiszta(ok, titkok)), **kw)


def _uzenet(r) -> str:
    """A szolgáltató rövid hibaüzenete a válaszból (JSON `message` / `error`), különben a szöveg eleje."""
    try:
        d = r.json()
    except ValueError:
        return (r.text or "")[:120]
    if isinstance(d, dict):
        e = d.get("error")
        if isinstance(e, dict):
            return str(e.get("message") or e.get("type") or "")[:160]
        return str(d.get("message") or e or "")[:160]
    return ""


def _http_hiba(nev: str, ido: float, r, titkok: tuple[str, ...], **kw) -> Eredmeny:
    return _hiba(nev, ido, f"HTTP {r.status_code}" + (f" — {_uzenet(r)}" if _uzenet(r) else ""), titkok, **kw)


def _szam(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None          # NaN nem szám


# ══ SILICONFLOW ═══════════════════════════════════════════════════════════════════════════════════════════════════

def siliconflow(http, kulcs: str, *, most: float, alap_url: str = SF_ALAP_URL, nev: str = "SiliconFlow") -> Eredmeny:
    """`GET /user/info` → `data.totalBalance` (szöveg). 2026-11-30: HTTP 410 (a végpont megszűnt) — ilyenkor
    `adat["nincs_api"]`, és a hívó a kézi egyenleg útján megy."""
    if not kulcs:
        return _hiba(nev, most, "nincs kulcs (SILICONFLOW_API_KEY)", adat={"nincs_kulcs": True})
    try:
        r = http.get(f"{alap_url.rstrip('/')}/user/info", headers={"Authorization": f"Bearer {kulcs}"},
                     timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001 — a hiba oka szövegként megy vissza
        return _hiba(nev, most, f"kapcsolati hiba: {type(e).__name__}", (kulcs,))
    if r.status_code != 200:
        e = _http_hiba(nev, most, r, (kulcs,))
        if r.status_code in (404, 410):
            e.adat["nincs_api"] = True
        return e
    try:
        d = (r.json() or {}).get("data") or {}
    except ValueError:
        return _hiba(nev, most, "HTTP 200, de nem JSON")
    osszeg = _szam(d.get("totalBalance"))
    if osszeg is None:
        return _hiba(nev, most, "HTTP 200, de nincs totalBalance a válaszban")
    return Eredmeny(nev, Meres(most, osszeg, forras="api"),
                    adat={k: _szam(d.get(k)) for k in ("balance", "chargeBalance") if _szam(d.get(k)) is not None})


# ══ VENICE ════════════════════════════════════════════════════════════════════════════════════════════════════════

def venice(http, kulcs: str, *, most: float, alap_url: str = VENICE_ALAP_URL, nev: str = "Venice") -> Eredmeny:
    """`GET /api_keys/rate_limits` (docs.venice.ai) → `data.balances`: `USD` + `BUNDLED_CREDITS` (USD-ben, a csomag
    kreditje) a költhető pénz; a `DIEM` (a VVV-tokenből járó napi keret) külön, az `adat`-ban. A 402 kulcs nélkül vagy
    rossz kulccsal is jön (x402 „Authentication required”) — ezt az adapter nem mondja elfogyott egyenlegnek."""
    if not kulcs:
        return _hiba(nev, most, "nincs kulcs (VENICE_API_KEY)", adat={"nincs_kulcs": True})
    try:
        r = http.get(f"{alap_url.rstrip('/')}/api_keys/rate_limits", headers={"Authorization": f"Bearer {kulcs}"},
                     timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        return _hiba(nev, most, f"kapcsolati hiba: {type(e).__name__}", (kulcs,))
    if r.status_code == 402 and "authentication" in (r.text or "").lower():
        return _hiba(nev, most, "HTTP 402 — a Venice nem fogadta el a kulcsot (x402: Authentication required)",
                     (kulcs,))
    if r.status_code != 200:
        return _http_hiba(nev, most, r, (kulcs,))
    try:
        d = (r.json() or {}).get("data") or {}
    except ValueError:
        return _hiba(nev, most, "HTTP 200, de nem JSON")
    b = d.get("balances") or {}
    usd, csomag = _szam(b.get("USD")), _szam(b.get("BUNDLED_CREDITS"))
    if usd is None and csomag is None:
        return _hiba(nev, most, "HTTP 200, de nincs USD-egyenleg a válaszban")
    adat = {"usd": usd, "csomag_kredit": csomag, "diem": _szam(b.get("DIEM")),
            "hozzaferes": bool(d.get("accessPermitted", True))}
    return Eredmeny(nev, Meres(most, round((usd or 0.0) + (csomag or 0.0), 4), forras="api"),
                    adat={k: v for k, v in adat.items() if v is not None})


# ══ ANTHROPIC (Admin API: költés; egyenleg nincs) ═══════════════════════════════════════════════════════════════════

def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts(s: str) -> float | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def anthropic_koltes(http, admin_kulcs: str, *, most: float, napok: int = 8, alap_url: str = ANTHROPIC_ALAP_URL,
                     nev: str = "Anthropic") -> Eredmeny:
    """`GET /organizations/cost_report` (bucket_width=1d) → napi költés USD-ben. Az `amount` a docs szerint a legkisebb
    pénzegységben (cent) van, tizedes szövegként: „123.45” = 1,23 $. Előre fizetett egyenleget az API nem ad, ezért a
    `meres.osszeg` mindig None — a költés a `napi_koltes`-ben jön, a kézi egyenleg becsléséhez."""
    if not admin_kulcs:
        return _hiba(nev, most, "nincs Admin API-kulcs (ANTHROPIC_ADMIN_KEY)", fajta="koltes",
                     adat={"nincs_kulcs": True})
    kezdet = datetime.fromtimestamp(most, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) \
        - timedelta(days=max(1, napok) - 1)
    try:
        r = http.get(f"{alap_url.rstrip('/')}/organizations/cost_report",
                     params={"starting_at": kezdet.strftime("%Y-%m-%dT%H:%M:%SZ"), "bucket_width": "1d",
                             "limit": min(31, max(1, napok))},
                     headers={"x-api-key": admin_kulcs, "anthropic-version": "2023-06-01"}, timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        return _hiba(nev, most, f"kapcsolati hiba: {type(e).__name__}", (admin_kulcs,), fajta="koltes")
    if r.status_code != 200:
        return _http_hiba(nev, most, r, (admin_kulcs,), fajta="koltes")
    try:
        sorok = (r.json() or {}).get("data") or []
    except ValueError:
        return _hiba(nev, most, "HTTP 200, de nem JSON", fajta="koltes")
    napi = []
    for s in sorok:
        vege = _ts(s.get("ending_at"))
        if vege is None:
            continue
        cent = sum(_szam(x.get("amount")) or 0.0 for x in (s.get("results") or [])
                   if str(x.get("currency") or "USD") == "USD")
        napi.append((min(vege, most), round(cent / 100.0, 6)))
    return Eredmeny(nev, Meres(most, None, forras="api", hiba="az Anthropic egyenleget nem ad (csak költést)"),
                    fajta="koltes", napi_koltes=napi, adat={"koltes_napok": len(napi)})


# ══ RAILWAY (utólag fizetett: a költés és a limit) ═══════════════════════════════════════════════════════════════════

RAILWAY_MEZOK = ("currentUsage creditBalance isPrepaying billingPeriod { start end } "
                 "usageLimit { hardLimit softLimit isOverLimit }")


def railway(http, token: str, *, most: float, munkaterulet: str = "", nev: str = "Railway") -> Eredmeny:
    """GraphQL: `workspace(workspaceId) { customer {…} }` (munkaterület-tokennel), különben `me { workspaces {…} }`
    (fióktokennel; az első munkaterület). A Railway utólag számláz: nincs „egyenleg”, ami elfogy — a kockázat a kemény
    limit (`usageLimit.hardLimit`), amelynél a szolgáltatások leállnak. Ha előre fizetett kredit van (`isPrepaying`),
    az a `meres.osszeg`. A mennyiségek a séma szerint Float; a mértékegységet kulcs nélkül nem mértük (USD-nek vesszük)."""
    if not token:
        return _hiba(nev, most, "nincs kulcs (RAILWAY_API_TOKEN)", fajta="koltes", adat={"nincs_kulcs": True})
    if munkaterulet:
        q = {"query": "query($id: String!) { workspace(workspaceId: $id) { customer { %s } } }" % RAILWAY_MEZOK,
             "variables": {"id": munkaterulet}}
    else:
        q = {"query": "{ me { workspaces { customer { %s } } } }" % RAILWAY_MEZOK}
    try:
        r = http.post(RAILWAY_GRAPHQL, json=q, headers={"Authorization": f"Bearer {token}"}, timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        return _hiba(nev, most, f"kapcsolati hiba: {type(e).__name__}", (token,), fajta="koltes")
    if r.status_code != 200:
        return _http_hiba(nev, most, r, (token,), fajta="koltes")
    try:
        d = r.json() or {}
    except ValueError:
        return _hiba(nev, most, "HTTP 200, de nem JSON", fajta="koltes")
    if d.get("errors"):
        return _hiba(nev, most, f"GraphQL-hiba: {str((d['errors'][0] or {}).get('message') or '')[:120]}", (token,),
                     fajta="koltes")
    adat = d.get("data") or {}
    if munkaterulet:
        c = ((adat.get("workspace") or {}).get("customer")) or {}
    else:
        ws = ((adat.get("me") or {}).get("workspaces")) or []
        c = (ws[0] or {}).get("customer") if ws else {}
    c = c or {}
    if _szam(c.get("currentUsage")) is None:
        return _hiba(nev, most, "a válaszban nincs currentUsage", fajta="koltes")
    bp, lim = c.get("billingPeriod") or {}, c.get("usageLimit") or {}
    ki = {"havi_eddig": _szam(c.get("currentUsage")), "kredit": _szam(c.get("creditBalance")),
          "idoszak_kezdet": _ts(bp.get("start")), "idoszak_vege": _ts(bp.get("end")),
          "kemeny_limit": _szam(lim.get("hardLimit")), "puha_limit": _szam(lim.get("softLimit")),
          "limit_felett": bool(lim.get("isOverLimit"))}
    ki = {k: v for k, v in ki.items() if v is not None}
    osszeg = ki.get("kredit") if c.get("isPrepaying") else None
    return Eredmeny(nev, Meres(most, osszeg, forras="api", hiba="" if osszeg is not None else
                               "utólag fizetett (nincs egyenleg, ami elfogyna)"), fajta="koltes", adat=ki)


# ══ HOSTMAN ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def hostman(http, token: str, *, most: float, alap_url: str = HOSTMAN_ALAP_URL, nev: str = "Hostman") -> Eredmeny:
    """`GET /account/finances` → `finances.balance` a `currency`-ben, `hours_left` (ennyi órára elég). A válasz
    `autopay_card_info`-ja (a kártya maszkolt száma) NEM kerül át: bankkártyaszám nem kerül a rendszerbe."""
    if not token:
        return _hiba(nev, most, "nincs kulcs (HOSTMAN_API_TOKEN)", adat={"nincs_kulcs": True})
    try:
        r = http.get(f"{alap_url.rstrip('/')}/account/finances", headers={"Authorization": f"Bearer {token}"},
                     timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        return _hiba(nev, most, f"kapcsolati hiba: {type(e).__name__}", (token,))
    if r.status_code != 200:
        return _http_hiba(nev, most, r, (token,))
    try:
        f = (r.json() or {}).get("finances") or {}
    except ValueError:
        return _hiba(nev, most, "HTTP 200, de nem JSON")
    osszeg = _szam(f.get("balance"))
    if osszeg is None:
        return _hiba(nev, most, "HTTP 200, de nincs balance a válaszban")
    adat = {"orak_hatra": _szam(f.get("hours_left")), "havi_koltes": _szam(f.get("monthly_cost")),
            "orai_koltes": _szam(f.get("hourly_cost"))}
    return Eredmeny(nev, Meres(most, osszeg, forras="api"), penznem=str(f.get("currency") or "USD")[:8],
                    adat={k: v for k, v in adat.items() if v is not None})


# ══ DOMAIN (RDAP) ═════════════════════════════════════════════════════════════════════════════════════════════════

def rdap(http, domain: str, *, most: float, alap_url: str = RDAP_ALAP_URL) -> Eredmeny:
    """`GET rdap.org/domain/<név>` (átirányít a regiszter RDAP-jára) → az `expiration` esemény. Ahol nincs RDAP
    (`.hu`, `.io`: 404), a lejárat ismeretlen — kézzel adható meg (`kassza_set_balance` `lejarat`)."""
    d = str(domain or "").strip().lower()
    if not d:
        return _hiba(d, most, "nincs domain", fajta="lejarat")
    try:
        r = http.get(f"{alap_url.rstrip('/')}/domain/{d}", follow_redirects=True, timeout=IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        return _hiba(d, most, f"kapcsolati hiba: {type(e).__name__}", fajta="lejarat")
    if r.status_code != 200:
        e = _http_hiba(d, most, r, (), fajta="lejarat")
        if r.status_code == 404:
            e.meres.hiba = "nincs RDAP ehhez a végződéshez (vagy nincs ilyen domain)"
            e.adat["nincs_rdap"] = True
        return e
    try:
        esemenyek = (r.json() or {}).get("events") or []
    except ValueError:
        return _hiba(d, most, "HTTP 200, de nem JSON", fajta="lejarat")
    lejar = next((_ts(e.get("eventDate")) for e in esemenyek if e.get("eventAction") == "expiration"), None)
    if lejar is None:
        return _hiba(d, most, "az RDAP-válaszban nincs lejárat", fajta="lejarat")
    return Eredmeny(d, Meres(most, None, forras="api"), fajta="lejarat", lejar=lejar)


def szotar(e: Eredmeny) -> dict:
    """A mérés tárolható alakja (a `kassza_meres.adat`): kulcs és személyes adat nélkül."""
    return json.loads(json.dumps({"fajta": e.fajta, "lejar": e.lejar, **e.adat}, default=str))
