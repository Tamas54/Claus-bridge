"""
A LAPSZÁM-HIÁNY OKA ELJUT A DIAGNÓZISIG (Faber #40, 2026-12-11)
---------------------------------------------------------------
Az önvizsgálat lelete: „a `prefetch` szerv RÉSZBEN hibás (1 zöld, 1 bukott). Bukott: daily_news_brief_pm —
Echolot hirszemle: hianyzik: vilag-szemle”. A két próba UGYANAZT a kódot futtatja egymás után (a reggeli és a
délutáni brief közös törzse); az első zöld volt, a második másodpercekkel később piros. Kódhiba ilyet nem csinál:
egy Echolot-hívás bukott el átmenetileg.

A hiba a MÉRÉSBEN volt: a `_edition_stories` minden bajt (`no_snapshot`, az Echolot hibakódja, HTTP-hiba,
időtúllépés) ugyanarra az üres listára fordított, így a próba nem tudta megmondani, MIÉRT hiányzik a világ-rovat.
Az önjavító kör (`onjavitas.atmeneti_kulso`) a lelet szövegéből ismeri fel az átmeneti hibát (időtúllépés, 429) —
ok nélküli szövegből nem ismerhette fel, ezért nyitott Faber-kérelmet.

Amit ezek a tesztek őriznek:
  1. a hiány OKA (napokra bontva) a `_error`-ban van, a próba és a brief is kiírja;
  2. a `no_snapshot` nem hiba-ismétlés: a legutóbbi elérhető nap is látszik (ha a fagyasztás áll, kiderül);
  3. a gyors, nem szállítási hibát (az Echolot saját hibakódja) EGYSZER újrakérjük — a brief így megkapja a rovatot;
  4. a szállítási hibát nem ismételjük (az `mcp_call` már újrapróbálta, a próba keretét nem égetjük el);
  5. a 12-11-i eset visszajátszva: a délutáni próba időtúllépése RÉSZLEGES lelet, és az önjavító kör ezt átmeneti
     külső hibának látja — Faber-kérelem nélkül.
Hálózat nincs: az Echolot-kliens hívásai kitalált válaszok.
"""
import asyncio

import httpx
import pytest

import _echolot_client as ec
from plugins import daily_press_review as dpr

TEGNAPI_LAPSZAM = {
    "date": "2026-12-10", "lang": "en", "origin": "live",
    "payload": {"top_stories": [
        {"title": "World story A", "lead": "Lead A", "sphere": "global_anchor", "source_count": 40, "story_id": "a"},
        {"title": "World story B", "lead": "", "sphere": "global_tech", "source_count": 12, "story_id": "b"},
    ]},
}
HAZAI_LAPSZAM = {
    "date": "2026-12-10", "lang": "hu", "origin": "live",
    "payload": {"top_stories": [{"title": "Hazai sztori", "lead": "Lead", "sphere": "hu_press", "source_count": 9}]},
}
NINCS_LAPSZAM = {"error": "no_snapshot", "date": "2026-12-11", "lang": "en", "latest_available": "2026-12-10"}


def _idotullepes() -> ec.EcholotError:
    """Pontosan az az alak, amit az `mcp_call` két bukott szállítási kísérlet után dob."""
    return ec.EcholotError(f"MCP transport error: {ec._szallitasi_hiba(httpx.ReadTimeout(''))}")


@pytest.fixture
def echolot(monkeypatch):
    """Forgatókönyves Echolot: nyelvenként a válaszok sora (dict = JSON-válasz, kivétel = dobás).

    A napot nem nézzük: a kód `date.today()`-t használ, és a teszt éjfélkor sem csúszhat szét (tests/AGENTS.md:
    „rögzített idő mindkét oldalon”). A hívások sorrendje viszont determinisztikus: előbb a mai, aztán a tegnapi nap.
    """
    forgatokonyv: dict[str, list] = {}
    hivasok: list[tuple[str, str]] = []

    async def _mcp_call(tool, args, timeout=None):
        assert tool == "get_daily_edition"
        hivasok.append((args.get("lang"), args.get("date")))
        sor = forgatokonyv[args.get("lang")]
        valasz = sor.pop(0) if len(sor) > 1 else sor[0]
        if isinstance(valasz, Exception):
            raise valasz
        return valasz

    async def _friss(**_kw):
        return {"articles": [{"title": "Mai friss cikk", "source_name": "Telex", "url": "https://x"}]}

    monkeypatch.setattr(ec, "ECHOLOT_URL", "https://echolot.invalid")
    monkeypatch.setattr(ec, "mcp_call", _mcp_call)
    monkeypatch.setattr(ec, "fetch_news", _friss)
    monkeypatch.setattr(dpr, "_LAPSZAM_UJRAKERES_S", 0.0)

    def _beallit(**nyelvek):
        forgatokonyv.clear()
        forgatokonyv.update({k: list(v) for k, v in nyelvek.items()})
        hivasok.clear()
        return hivasok
    return _beallit


def _szemle():
    return asyncio.run(dpr.structured_press_review())


def test_a_vilag_szemle_hianyanak_oka_napokra_bontva_latszik(echolot):
    hivasok = echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, _idotullepes()])
    r = _szemle()
    assert r["world_stories"] == [] and r["home_stories"], r
    hiba = r["_error"]
    assert hiba.startswith("hianyzik: vilag-szemle"), hiba
    assert "nincs lapszam (legutobbi: 2026-12-10)" in hiba, "a be nem fagyott nap és a legutóbbi elérhető nem látszik"
    assert "ReadTimeout" in hiba, "a bukott hívás FAJTÁJA nem jutott el a diagnózisig"
    # a szállítási hibát az `mcp_call` már újrapróbálta: itt nem ismételjük (a próba 180 s-os kerete véges)
    assert len([h for h in hivasok if h[0] == "en"]) == 2, hivasok


def test_az_echolot_sajat_hibakodjat_egyszer_ujrakerjuk_es_a_rovat_megjon(echolot):
    """Az Echolot a belső hibát JSON-ban adja (`{"error": "OperationalError"}`), nem HTTP-hibaként. Egy pillanatnyi
    DB-ütközés miatt ne maradjon ki a világ-rovat a Kommandant briefjéből."""
    hivasok = echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, {"error": "OperationalError"}, TEGNAPI_LAPSZAM])
    r = _szemle()
    assert r["_error"] is None, r["_error"]
    assert [s["title"] for s in r["world_stories"]] == ["World story A", "World story B"]
    assert len([h for h in hivasok if h[0] == "en"]) == 3, "a hibakód után nem volt újrakérés"


def test_a_tartos_echolot_hibakod_neve_a_hibaban_all(echolot):
    hivasok = echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, {"error": "OperationalError"}])
    r = _szemle()
    assert "Echolot-hiba: OperationalError" in r["_error"], r["_error"]
    # mai nap: 1 hívás (no_snapshot, nincs ismétlés); tegnapi: 2 (egy újrakérés)
    assert len([h for h in hivasok if h[0] == "en"]) == 3, hivasok


def test_a_no_snapshot_nem_ismetlodik(echolot):
    """A be nem fagyott nap nem hiba: ugyanarra a napra egyetlen hívás megy."""
    hivasok = echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM])
    r = _szemle()
    assert "vilag-szemle" in r["_error"]
    en = [h for h in hivasok if h[0] == "en"]
    assert len(en) == 2 and en[0][1] != en[1][1], "a no_snapshot napját újrakértük"


def test_az_ures_lapszam_is_kimondja_magat(echolot):
    echolot(hu=[HAZAI_LAPSZAM], en=[{"date": "x", "payload": {"top_stories": []}}])
    assert "a lapszam ures (0 sztori)" in _szemle()["_error"]


def test_hianyzo_echolot_url_az_ok(echolot, monkeypatch):
    echolot(hu=[HAZAI_LAPSZAM], en=[TEGNAPI_LAPSZAM])
    monkeypatch.setattr(ec, "ECHOLOT_URL", "")
    r = _szemle()
    assert "vilag-szemle (en " in r["_error"] and "ECHOLOT_URL nincs beallitva" in r["_error"], r["_error"]


def test_teljes_szemle_hiba_nelkul(echolot):
    echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, TEGNAPI_LAPSZAM])
    r = _szemle()
    assert r["_error"] is None and r["world_stories"] and r["fresh_today"], r


def test_a_12_11_i_eset_visszajatszva_atmeneti_lelet_faber_kerelem_nelkul(echolot, monkeypatch):
    """A két prefetch-próba egymás után fut (selfdiag: név szerint). A reggeli zöld, a délutáni angol tegnapi
    lapszám-hívása időtúllépéssel bukik — pontosan a 12-11-i lelet. A próba most kimondja az okot, és az önjavító
    kör ebből átmeneti külső hibát lát (nem nyit Faber-kérelmet; ha a hiba tartós, a következő kör úgyis méri)."""
    import onjavitas
    import selfdiag
    import server
    from plugins import _recipe_prefetch as pf

    async def _ecb():
        return {"EUR/HUF": 384.1}

    async def _piac():
        return [{"symbol": "GC=F", "price": 4200.0}]

    monkeypatch.setattr(pf, "_fetch_ecb_rates", _ecb)
    monkeypatch.setattr(pf, "_fetch_market_basket", _piac)
    # 1. próba (reggeli): ma nincs, tegnapi megvan · 2. próba (délutáni): ma nincs, a tegnapi időtúllépés
    echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, TEGNAPI_LAPSZAM, NINCS_LAPSZAM, _idotullepes()])
    monkeypatch.setitem(selfdiag._PROBES, "prefetch_faber40", {
        "daily_news_brief": server._probe_prefetch("daily_news_brief"),
        "daily_news_brief_pm": server._probe_prefetch("daily_news_brief_pm"),
    })
    lelet = selfdiag.diagnose("prefetch_faber40").as_dict()
    assert lelet["verdict"] == "degraded", lelet
    assert "Bukott: daily_news_brief_pm" in lelet["summary"]
    bukott = [e for e in lelet["evidence"] if e["ok"] is False]
    assert len(bukott) == 1 and "vilag-szemle" in bukott[0]["detail"]
    assert "ReadTimeout" in bukott[0]["detail"], "a próba nem mondja ki a bukás okát"
    assert onjavitas.atmeneti_kulso(lelet), "az önjavító kör a pillanatnyi időtúllépésből Faber-kérelmet nyitna"


def test_a_tartos_ok_nelkuli_hiany_tovabbra_is_kerelmet_er(echolot, monkeypatch):
    """Az ellenpróba: ha a világ-rovat azért hiányzik, mert a lapszám ÜRES (nem időtúllépés), az nem átmeneti —
    az önjavító kör továbbra is szól. A javítás nem némítja el a valódi hibát."""
    import onjavitas
    import selfdiag
    import server
    from plugins import _recipe_prefetch as pf

    async def _ecb():
        return {"EUR/HUF": 384.1}

    async def _piac():
        return [{"symbol": "GC=F", "price": 4200.0}]

    monkeypatch.setattr(pf, "_fetch_ecb_rates", _ecb)
    monkeypatch.setattr(pf, "_fetch_market_basket", _piac)
    echolot(hu=[HAZAI_LAPSZAM], en=[NINCS_LAPSZAM, TEGNAPI_LAPSZAM, NINCS_LAPSZAM,
                                     {"date": "x", "payload": {"top_stories": []}}])
    monkeypatch.setitem(selfdiag._PROBES, "prefetch_faber40", {
        "daily_news_brief": server._probe_prefetch("daily_news_brief"),
        "daily_news_brief_pm": server._probe_prefetch("daily_news_brief_pm"),
    })
    lelet = selfdiag.diagnose("prefetch_faber40").as_dict()
    assert lelet["verdict"] == "degraded"
    bukott = [e for e in lelet["evidence"] if e["ok"] is False]
    assert len(bukott) == 1 and "a lapszam ures (0 sztori)" in bukott[0]["detail"], bukott
    assert not onjavitas.atmeneti_kulso(lelet), "a valódi (nem átmeneti) hiány elnémult"
