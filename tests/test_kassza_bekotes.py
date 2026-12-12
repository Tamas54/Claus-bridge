"""KASSZA, Fázis 0 (Opus-prompt 10): az egyenleg-őr — adapterek hamis szolgáltatóval (httpx.MockTransport, hálózat
nélkül), a kör, a 402 azonnal, a kézi egyenleg és a szorzó, az eszközök, a kabin, az önvizsgálat.

Az Elfogadás négy pontja:
  (a) küszöb alá állított teszt-egyenlegre egy körön belül megy riasztás, másodszor nem — `test_a_*`;
  (b) elérhetetlen szolgáltatónál „ismeretlen” áll, nem 0 — `test_b_*`;
  (c) a naplóban és a nyomban nincs kulcs — `test_c_*`;
  (d) feltöltés után a küszöb újra éles — `test_d_*`.

Élő Postgres: `KASSZA_TESZT_DSN` (eldobható konténer) — `test_pg_*`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

import kassza
import kassza_adapter as ad
import kassza_bekotes as kb
import pgtar

N = kassza.NAP
SF_KULCS = "sk-hamis-siliconflow-kulcs-0123456789abcdef"
VENICE_KULCS = "venice-hamis-kulcs-ABCDEFGHIJKLMNOP"
HOSTMAN_KULCS = "hostman-hamis-token-ZYXWVUTSRQ"
ADMIN_KULCS = "sk-ant-admin01-hamis-QWERTYUIOP"
RAILWAY_KULCS = "railway-hamis-token-1122334455"
KULCSOK = (SF_KULCS, VENICE_KULCS, HOSTMAN_KULCS, ADMIN_KULCS, RAILWAY_KULCS)


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    """Minden teszt üres tárral, üres könyvvel, értesítő nélkül; DSN nélkül (memória)."""
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(kb, "_MEM_TAR", kb.MemMeresTar())
    monkeypatch.setenv("KASSZA_DOMAINEK", "")
    monkeypatch.setenv("KASSZA_AZONNALI", "1")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "")          # csendes órák nélkül (a csendes-teszt maga állítja)
    for k in ("SILICONFLOW_API_KEY", "VENICE_API_KEY", "HOSTMAN_API_TOKEN", "ANTHROPIC_ADMIN_KEY", "RAILWAY_API_TOKEN",
              "LLM_SZOLGALTATO", "KASSZA", "KASSZA_SZORZO_SILICONFLOW"):
        monkeypatch.delenv(k, raising=False)
    kb._KONYV.clear()
    kb._UTOLSO_402.clear()
    kb._UTOLSO_KOR.clear()
    kb.beallit(ertesit=None)
    yield
    kb.beallit(ertesit=None)


class Ertesito:
    def __init__(self):
        self.uzenetek: list[tuple[str, bool]] = []

    async def __call__(self, szoveg, *, surgos=False):
        self.uzenetek.append((szoveg, surgos))


def _http(kezelo) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(kezelo))


def _szolgaltatok(**valaszok):
    """Hamis szolgáltatók: host-részlet → (státusz, JSON) vagy függvény(kérés)."""
    def kezelo(req: httpx.Request):
        for resz, v in valaszok.items():
            if resz in str(req.url):
                if callable(v):
                    return v(req)
                st, js = v
                return httpx.Response(st, json=js)
        return httpx.Response(404, json={"message": "nincs"})
    return _http(kezelo)


def _venice(usd, bundled=0.0, diem=1.5):
    return (200, {"data": {"accessPermitted": True, "apiTier": {"id": "paid", "isCharged": True},
                           "balances": {"USD": usd, "DIEM": diem, "BUNDLED_CREDITS": bundled},
                           "keyExpiration": None, "nextEpochBegins": "2026-12-01T00:00:00.000Z", "rateLimits": []}})


# ══ ADAPTEREK ════════════════════════════════════════════════════════════════════════════════════════════════════

def test_siliconflow_410_nincs_api_es_200_az_egyenleg():
    most = 1000 * N
    h = _szolgaltatok(**{"user/info": (410, {"code": 20092, "message": "This endpoint is deprecated and is no "
                                                                       "longer available."})})
    e = ad.siliconflow(h, SF_KULCS, most=most)
    assert e.meres.osszeg is None and "HTTP 410" in e.meres.hiba and e.adat["nincs_api"]
    h = _szolgaltatok(**{"user/info": (200, {"code": 20000, "data": {"balance": "0.88", "chargeBalance": "88.00",
                                                                      "totalBalance": "88.88", "email": "x@y.hu"}})})
    e = ad.siliconflow(h, SF_KULCS, most=most)
    assert e.meres.osszeg == 88.88 and "email" not in json.dumps(ad.szotar(e))
    assert ad.siliconflow(h, "", most=most).adat["nincs_kulcs"]


def test_venice_usd_es_csomag_a_402_kulcshiba_nem_elfogyott():
    most = 1000 * N
    e = ad.venice(_szolgaltatok(rate_limits=_venice(50.23, bundled=25)), VENICE_KULCS, most=most)
    assert e.meres.osszeg == pytest.approx(75.23) and e.adat["diem"] == 1.5
    x402 = {"x402Version": 2, "error": "Authentication required", "accepts": []}
    e = ad.venice(_szolgaltatok(rate_limits=(402, x402)), VENICE_KULCS, most=most)
    assert e.meres.osszeg is None and "nem fogadta el a kulcsot" in e.meres.hiba
    e = ad.venice(_szolgaltatok(rate_limits=(503, {"error": "down"})), VENICE_KULCS, most=most)
    assert e.meres.osszeg is None and e.meres.hiba.startswith("HTTP 503")


def test_anthropic_cost_report_centbol_dollar_egyenleg_nincs():
    most = datetime(2026, 11, 30, 12, 0).timestamp()
    d = {"data": [{"starting_at": "2026-11-28T00:00:00Z", "ending_at": "2026-11-29T00:00:00Z",
                   "results": [{"amount": "123.45", "currency": "USD"}, {"amount": "76.55", "currency": "USD"}]},
                  {"starting_at": "2026-11-29T00:00:00Z", "ending_at": "2026-11-30T00:00:00Z", "results": []}],
         "has_more": False, "next_page": None}
    seen = {}

    def v(req):
        seen.update(dict(req.headers))
        return httpx.Response(200, json=d)
    e = ad.anthropic_koltes(_szolgaltatok(cost_report=v), ADMIN_KULCS, most=most)
    assert e.fajta == "koltes" and e.meres.osszeg is None
    assert [u for _, u in e.napi_koltes] == [2.0, 0.0] and seen["x-api-key"] == ADMIN_KULCS
    h = _szolgaltatok(cost_report=(401, {"type": "error", "error": {
        "type": "authentication_error", "message": "The Admin API requires an Admin API key"}}))
    assert "Admin API" in ad.anthropic_koltes(h, "sk-ant-api03-sima", most=most).meres.hiba
    assert ad.anthropic_koltes(h, "", most=most).adat["nincs_kulcs"]


def test_railway_utolag_fizetett_a_limit_latszik():
    most = 1000 * N
    c = {"currentUsage": 4.2, "creditBalance": 0.0, "isPrepaying": False,
         "billingPeriod": {"start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"},
         "usageLimit": {"hardLimit": 20, "softLimit": 10, "isOverLimit": False}}
    e = ad.railway(_szolgaltatok(graphql=(200, {"data": {"me": {"workspaces": [{"customer": c}]}}})), RAILWAY_KULCS,
                   most=most)
    assert e.fajta == "koltes" and e.meres.osszeg is None and e.adat["havi_eddig"] == 4.2 and e.adat["kemeny_limit"] == 20
    e = ad.railway(_szolgaltatok(graphql=(200, {"errors": [{"message": "Not Authorized"}]})), RAILWAY_KULCS, most=most)
    assert e.meres.osszeg is None and "Not Authorized" in e.meres.hiba


def test_hostman_egyenleg_orak_hatra_a_kartya_nem_jon_at():
    most = 1000 * N
    f = {"finances": {"balance": 12.5, "currency": "USD", "hourly_cost": 0.02, "monthly_cost": 14.4, "hours_left": 625,
                      "autopay_card_info": "553611XXXXXX1111", "total_paid": 100}, "response_id": "x"}
    e = ad.hostman(_szolgaltatok(finances=(200, f)), HOSTMAN_KULCS, most=most)
    assert e.meres.osszeg == 12.5 and e.adat["orak_hatra"] == 625
    assert "553611" not in json.dumps(ad.szotar(e)) and "autopay" not in json.dumps(ad.szotar(e))


def test_rdap_lejarat_es_a_hu_ismeretlen():
    most = 1000 * N
    h = _szolgaltatok(**{"echolotnews.com": (200, {"events": [{"eventAction": "registration", "eventDate": "2025-06-19T20:45:12Z"},
                                                             {"eventAction": "expiration", "eventDate": "2027-06-19T20:45:12Z"}]}),
                         "valami.hu": (404, {"errorCode": 404, "title": "No RDAP service is available for this resource"})})
    assert ad.rdap(h, "echolotnews.com", most=most).lejar == datetime.fromisoformat("2027-06-19T20:45:12+00:00").timestamp()
    e = ad.rdap(h, "valami.hu", most=most)
    assert e.lejar is None and e.adat["nincs_rdap"]


def test_kapcsolati_hiba_ismeretlen_nem_dob():
    def dob(req):
        raise httpx.ConnectError("nem érhető el")
    e = ad.venice(_http(dob), VENICE_KULCS, most=0.0)
    assert e.meres.osszeg is None and "kapcsolati hiba" in e.meres.hiba


# ══ (a) KÜSZÖB ALATT EGY KÖRÖN BELÜL RIASZT, MÁSODSZOR NEM ═════════════════════════════════════════════════════════

def _hostman_ertekek(ertekek: list[float]):
    """Hamis Hostman: hívásonként a következő egyenleg."""
    it = iter(ertekek)

    def v(req):
        return httpx.Response(200, json={"finances": {"balance": next(it), "currency": "USD", "hours_left": None}})
    return v


def test_a_api_uton_kuszob_alatt_egy_korben_riaszt_masodszor_nem(monkeypatch):
    monkeypatch.setenv("HOSTMAN_API_TOKEN", HOSTMAN_KULCS)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    h = _szolgaltatok(finances=_hostman_ertekek([60.0, 50.0, 20.0, 18.0]))
    assert asyncio.run(kb.kor(most=most - 3 * N, http=h))["riasztasok"] == []            # egy mérés: nincs ütem
    # a második kör: 60 → 50 egy nap alatt = napi 10, 5 napra elég → a 7 napos küszöb EBBEN a körben szól
    (r7,) = asyncio.run(kb.kor(most=most - 2 * N, http=h))["riasztasok"]
    assert "⚠ Hostman: kb. 5 napra elég" in r7 and len(ert.uzenetek) == 1
    ert.uzenetek.clear()
    r = asyncio.run(kb.kor(most=most - N, http=h))                                         # 20: ~1 nap → ⛔ 3 napos
    assert len(r["riasztasok"]) == 1 and "⛔" in r["riasztasok"][0] and len(ert.uzenetek) == 1
    assert ert.uzenetek[0][1] is False and "Feltöltés: https://hostman.com" in ert.uzenetek[0][0]
    assert asyncio.run(kb.kor(most=most, http=h))["riasztasok"] == []                      # másodszor nem
    assert len(ert.uzenetek) == 1


def test_a_kezi_uton_a_mert_koltesbol_egy_korben_riaszt(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    assert "Rögzítve: SiliconFlow 50.00 USD" in kb.set_balance({"szolgaltato": "SiliconFlow", "osszeg": 50},
                                                               most=most - 3 * N)
    for ora in range(72):
        kb.koltes("llm", 10 / 24, most=most - 3 * N + ora * 3600 + 60)
    h = _szolgaltatok(**{"user/info": (410, {"code": 20092, "message": "deprecated"})})
    r = asyncio.run(kb.kor(most=most, http=h))
    assert len(r["riasztasok"]) == 1 and "SiliconFlow: kb. 2 napra elég (~20.00 USD, napi 10.00)" in r["riasztasok"][0]
    assert asyncio.run(kb.kor(most=most + 3600, http=h))["riasztasok"] == []
    szonda = pgtar.kv().olvas(kb.KV_SZONDA)["SiliconFlow"]
    assert szonda["nincs_api"] and "HTTP 410" in szonda["hiba"]
    # a 410 nem lett „ismeretlen” mérés (a kézi út él)
    assert all(s["osszeg"] is not None for s in kb.meres_tar().listaz("SiliconFlow"))


# ══ (b) ELÉRHETETLEN SZOLGÁLTATÓ: „ISMERETLEN”, NEM 0 ══════════════════════════════════════════════════════════════

def test_b_elerhetetlen_szolgaltato_ismeretlen_nem_nulla(monkeypatch):
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    asyncio.run(kb.kor(most=most - 2 * N, http=_szolgaltatok(rate_limits=_venice(40.0))))
    le = _szolgaltatok(rate_limits=(503, {"error": "Service Unavailable"}))
    asyncio.run(kb.kor(most=most - N, http=le))
    r = asyncio.run(kb.kor(most=most, http=le))
    a, x = kb.allapot("Venice", most=most)
    assert a.egyenleg is None and a.ismeretlen_ota_ora == 24.0
    sor = next(s for s in kb.kabin_allapot(most=most)["sorok"] if s["nev"] == "Venice")
    assert sor["egyenleg"] is None and sor["szint"] == "ismeretlen"
    st = kb.status_szoveg(most=most)
    venice_sor = next(s for s in st.splitlines() if s.startswith("Venice"))
    assert "ismeretlen" in venice_sor and "0.00" not in venice_sor and "HTTP 503" in venice_sor
    assert len(r["riasztasok"]) == 1 and "nem azt jelenti, hogy nulla" in r["riasztasok"][0]
    assert "nincs előrejelzés" in kb.forecast_szoveg("venice", most=most)


def test_b_kulcs_es_kezi_szam_nelkul_nincs_becsles_es_megmondja_mi_kell():
    most = 1000 * N
    a, x = kb.allapot("Hostman", most=most)
    assert a.egyenleg is None and "HOSTMAN_API_TOKEN" in x["kell"] and "kézi egyenleg" in x["kell"]
    sor = next(s for s in kb.kabin_allapot(most=most)["sorok"] if s["nev"] == "Hostman")
    assert sor["szint"] == "nincs" and sor["kell"]


# ══ (c) A NAPLÓBAN, A NYOMBAN ÉS A TÁRBAN NINCS KULCS ════════════════════════════════════════════════════════════

def test_c_kulcs_nincs_a_naploban_a_tarban_a_nyomban(monkeypatch, caplog):
    import nyom
    from feldwebel import responder
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    monkeypatch.setenv("HOSTMAN_API_TOKEN", HOSTMAN_KULCS)
    monkeypatch.setenv("ANTHROPIC_ADMIN_KEY", ADMIN_KULCS)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-hamis-sima-kulcs-99887766")
    monkeypatch.setenv("RAILWAY_API_TOKEN", RAILWAY_KULCS)
    monkeypatch.setenv("BIZALOM_MOD", "ki")
    caplog.set_level(logging.DEBUG)

    def visszhang(req: httpx.Request):
        # a szolgáltató a hibaüzenetben visszamondja, amit kapott (a legrosszabb eset)
        kapott = req.headers.get("authorization", "") or req.headers.get("x-api-key", "")
        return httpx.Response(401, json={"message": f"invalid token: {kapott}", "error": {"message": f"bad {kapott}"}})
    h = _http(visszhang)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    asyncio.run(kb.kor(most=1000 * N, http=h))
    kb.fizetesi_hiba("llm", f"HTTP 402 — balance insufficient for key {SF_KULCS}")
    for _ in range(50):                                         # a háttérszál (nincs futó hurok) végez
        if "SiliconFlow" in (pgtar.kv().olvas(kb.KV_402) or {}):
            break
        time.sleep(0.02)
    time.sleep(0.05)

    tar = nyom.MemNyomtar()

    async def kor():
        with nyom.kor("feldwebel/telegram", "mennyi pénz van a SiliconFlow-on?", tar=tar) as gy:
            ctx = SimpleNamespace(get_db=None)
            for eszkoz, args in (("kassza_status", {}), ("kassza_forecast", {"szolgaltato": "sf"}),
                                 ("kassza_set_balance", {"szolgaltato": "SiliconFlow", "osszeg": 12})):
                eredmeny = await responder._execute_tool(eszkoz, args, ctx, modell="claude-haiku-5-5")
                nyom.eszkoz_eredmeny(eszkoz, eredmeny)
                assert not any(k in eredmeny for k in KULCSOK)
            gy.valasz = eredmeny
    asyncio.run(kor())

    naplo = "\n".join(r.getMessage() for r in caplog.records)
    tarban = json.dumps([kb.meres_tar().listaz(n) for n in kb.meres_tar().nevek()], default=str)
    kv = json.dumps(pgtar.kv()._d, default=str)
    nyomban = json.dumps([n.szotar() for n in tar.listaz()], default=str)
    kimenet = json.dumps(ert.uzenetek, ensure_ascii=False)
    for k in KULCSOK + ("sk-ant-api03-hamis-sima-kulcs-99887766",):
        for hol, s in (("napló", naplo), ("tár", tarban), ("kv", kv), ("nyom", nyomban), ("értesítés", kimenet)):
            assert k not in s, f"a kulcs a(z) {hol}ban: {k[:8]}…"
    assert "kassza_status" in nyomban                                     # a nyom megvan, csak kulcs nincs benne


def test_c_tiszta_kitakarja_a_kulcs_alaku_szavakat():
    assert "<kulcs>" in ad._tiszta("Bearer abc.def-123") and "sk-ant" not in ad._tiszta("x sk-ant-admin01-QWERTY12 y")


# ══ (d) FELTÖLTÉS UTÁN A KÜSZÖB ÚJRA ÉLES ═════════════════════════════════════════════════════════════════════════

def test_d_feltoltes_utan_a_kuszob_ujra_eles(monkeypatch):
    monkeypatch.setenv("HOSTMAN_API_TOKEN", HOSTMAN_KULCS)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    h = _szolgaltatok(finances=_hostman_ertekek([30.0, 20.0, 300.0, 290.0, 20.0, 12.0]))
    asyncio.run(kb.kor(most=most, http=h))
    assert len(asyncio.run(kb.kor(most=most + N, http=h))["riasztasok"]) == 1             # 20 / napi 10 → ⛔
    assert kb.RiasztasNaplo.szotarbol(pgtar.kv().olvas(kb.KV_NAPLO)).kuszob["Hostman"] == 3
    assert asyncio.run(kb.kor(most=most + 2 * N, http=h))["riasztasok"] == []             # feltöltés: 300
    assert "Hostman" not in kb.RiasztasNaplo.szotarbol(pgtar.kv().olvas(kb.KV_NAPLO)).kuszob
    assert asyncio.run(kb.kor(most=most + 3 * N, http=h))["riasztasok"] == []             # 290: bőven elég
    (r,) = asyncio.run(kb.kor(most=most + 4 * N, http=h))["riasztasok"]                  # 20: a küszöb ÚJRA szól
    assert "⛔ Hostman" in r
    assert asyncio.run(kb.kor(most=most + 5 * N, http=h))["riasztasok"] == []             # 12: ugyanaz, nem ismétel
    assert len(ert.uzenetek) == 2


def test_d_kezi_feltoltes_is_ujraelesit(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    most = 1000 * N
    kb.set_balance({"szolgaltato": "sf", "osszeg": 30}, most=most - 2 * N)
    for ora in range(48):
        kb.koltes("llm", 10 / 24, most=most - 2 * N + ora * 3600 + 60)
    h = _szolgaltatok(**{"user/info": (410, {"message": "deprecated"})})
    assert len(kb.kor_szinkron(most=most, http=h)) == 1                                    # 10 / napi 10 → ⛔
    valasz = kb.set_balance({"szolgaltato": "SiliconFlow", "osszeg": 200}, most=most + 3600)   # a Kommandant feltöltött
    assert "RIASZTÁS" not in valasz
    assert "SiliconFlow" not in kb.RiasztasNaplo.szotarbol(pgtar.kv().olvas(kb.KV_NAPLO)).kuszob


# ══ A 402: AZONNAL, NAPONTA EGYSZER, A CSENDES ÓRÁKBAN IS (ELŐSZÖR) ══════════════════════════════════════════════

def test_402_azonnal_surgosen_es_naponta_egyszer(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N

    async def menet():
        kb.fizetesi_hiba("llm", "HTTP 402 — account balance is insufficient", most=most)
        await asyncio.sleep(0.05)
        while kb._FUTO:
            await asyncio.gather(*list(kb._FUTO))
        kb.fizetesi_hiba("llm", "HTTP 402", most=most + 30)             # a percen belüli ismétlés: semmi
        kb.fizetesi_hiba("llm", "HTTP 402", most=most + 600)            # 10 perc múlva: dolgozik, de nem szól újra
        await asyncio.sleep(0.05)
        while kb._FUTO:
            await asyncio.gather(*list(kb._FUTO))
    asyncio.run(menet())
    assert len(ert.uzenetek) == 1 and ert.uzenetek[0][1] is True
    assert "402" in ert.uzenetek[0][0] and "cloud.siliconflow.com" in ert.uzenetek[0][0]
    assert "Anthropic-kapun" in ert.uzenetek[0][0]
    assert kb._aktiv_402(most + 600)["SiliconFlow"]["elso"] == most
    assert "napja fogyott el" in kb.fogyas_mondat("llm", most=most + 3600)


def test_402_a_csendes_orakban_elsore_megy_ismetleskor_var(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    monkeypatch.setattr(kb, "csendes_most", lambda most_bp=None: True)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    assert len(asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most))) == 1          # első: sürgős, megy
    assert asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most + 25 * 3600)) == []    # emlékeztető: vár
    monkeypatch.setattr(kb, "csendes_most", lambda most_bp=None: False)
    assert len(asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most + 26 * 3600))) == 1
    assert len(ert.uzenetek) == 2


def test_402_ki_kapcsolva_semmi(monkeypatch):
    monkeypatch.setenv("KASSZA_AZONNALI", "0")
    kb.fizetesi_hiba("llm", "402")
    assert not kb._UTOLSO_402 and not kb._FUTO


def test_a_megszakito_402_je_es_zarasa_a_kasszanak_jel(monkeypatch):
    import llm_kapu
    jelek = []
    monkeypatch.setattr(kb, "fizetesi_hiba", lambda sz, u="": jelek.append(("hiba", sz, u)))
    monkeypatch.setattr(kb, "fizetes_rendben", lambda sz: jelek.append(("rendben", sz)))
    llm_kapu.sf_megszakito.kieses("transport", "x")
    llm_kapu.sf_megszakito.siker()                       # nem 402 nyitotta (nem is nyitott): nincs jel
    llm_kapu.sf_megszakito.kieses("payment", "HTTP 402")
    llm_kapu.sf_megszakito.siker()
    assert jelek == [("hiba", "llm", "HTTP 402"), ("rendben", "llm")]


def test_az_anthropic_credit_balance_hibaja_azonnal_jel(monkeypatch):
    import llm_kapu
    jelek = []
    monkeypatch.setattr(kb, "fizetesi_hiba", lambda sz, u="": jelek.append((sz, u)))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-hamis")

    async def kuld(kw):
        raise RuntimeError("Your credit balance is too low to access the Anthropic API.")
    monkeypatch.setattr(llm_kapu, "_kuld", kuld)
    data, err, _ = asyncio.run(llm_kapu.chat({"messages": [{"role": "user", "content": "szia"}]}, purpose="teszt"))
    assert data is None and err["code"] == "anthropic_keret" and jelek and jelek[0][0] == "anthropic"


def test_helyreallas_utan_uj_sorozat_es_a_kezi_becsles_kimondja(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    most = 1000 * N
    kb.set_balance({"szolgaltato": "sf", "osszeg": 10}, most=most - 2 * N)
    asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most))
    asyncio.run(kb._helyreallt("SiliconFlow", most + 3600))
    assert "SiliconFlow" not in kb._aktiv_402(most + 3700)
    kb._becsul("SiliconFlow", most + 2 * 3600)
    a, x = kb.allapot("SiliconFlow", most=most + 2 * 3600)
    assert a.egyenleg is None and "feltöltés óta" in x["kell"]


def test_helyreallas_utan_az_api_egyenleg_azonnal_ujra_merve_es_a_szerv_zold(monkeypatch):
    """12-12: a Venice 09:00-kor 1,92 USD (napi ~1,16 → „2 nap”, piros), 17:54-kor 402. A feltöltés után a megszakító
    első sikere (`fizetes_rendben`) eddig csak a 402-t zárta: a Kassza a következő napi körig a régi 1,92-t mutatta,
    és a `kassza` szerv piros maradt. Most a helyreállás azonnal mér: az új egyenleg látszik, a szerv zöld, és a mért
    ugrás a feltöltés-naplóba kerül."""
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    most = 1000 * N
    for i, osszeg in enumerate([10.04, 8.88, 7.72, 6.56, 5.40, 4.24, 3.08, 1.92]):
        kb.meres_tar().rogzit("Venice", kassza.Meres(most - (7 - i) * N - 9 * 3600, osszeg, forras="api"), penznem="USD")
    asyncio.run(kb.riaszt_402("Venice", "HTTP 402 Insufficient USD or Diem balance", most=most))
    monkeypatch.setattr(kb.time, "time", lambda: most + 600)
    p = kb.onvizsgalat()
    assert p.ok is False and "Venice (402)" in p.detail
    asyncio.run(kb._helyreallt("Venice", most + 3600, http=_szolgaltatok(**{"venice.ai": _venice(25.0, diem=0)})))
    monkeypatch.setattr(kb.time, "time", lambda: most + 3700)
    a, x = kb.allapot("Venice", most=most + 3700)
    assert a.egyenleg == 25.0 and "402" not in x and a.napok_hatra and a.napok_hatra > 7
    p = kb.onvizsgalat()
    assert p.ok is True and "KIFOGYÓBAN" not in p.detail, p.detail
    assert kb.feltoltesek("Venice"), "a mért ugrás feltöltés"


def test_helyreallas_utan_kezi_uton_nincs_meres(monkeypatch):
    """Ahol nem volt API-egyenleg (SiliconFlow: 410, kézi szám), a helyreállás nem hív hálózatot."""
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    most = 1000 * N
    kb.set_balance({"szolgaltato": "sf", "osszeg": 10}, most=most - 2 * N)

    def tilos(req):
        raise AssertionError(f"nem kellett volna mérni: {req.url}")
    asyncio.run(kb._helyreallt("SiliconFlow", most + 3600, http=_http(tilos)))


# ══ SZORZÓ: A KÖZÖS FIÓK KÖLTÉSE ════════════════════════════════════════════════════════════════════════════════

def test_szorzo_a_402_bol_kalibral(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    most = 1000 * N
    kb.set_balance({"szolgaltato": "sf", "osszeg": 10}, most=most - 2 * N)
    for ora in range(48):
        kb.koltes("llm", 1 / 24, most=most - 2 * N + ora * 3600 + 60)       # a Bridge 2 $-t látott, a fiók 10-et költött
    asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most))
    assert kb.szorzo("SiliconFlow")[0] == 5.0 and "402" in kb.szorzo("SiliconFlow")[1]
    monkeypatch.setenv("KASSZA_SZORZO_SILICONFLOW", "3")
    assert kb.szorzo("SiliconFlow") == (3.0, "kézi beállítás")


def test_szorzo_ket_kezi_szambol_es_a_becsles_alkalmazza(monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    most = 1000 * N
    kb.set_balance({"szolgaltato": "sf", "osszeg": 40}, most=most - 4 * N)
    for ora in range(96):
        kb.koltes("llm", 1 / 24, most=most - 4 * N + ora * 3600 + 60)
    v = kb.set_balance({"szolgaltato": "sf", "osszeg": 32}, most=most - 2 * N)          # 2 nap: valódi 8, mért 2
    assert "szorzó: 4.00" in v
    kb._becsul("SiliconFlow", most)
    utolso = kb.meres_tar().listaz("SiliconFlow")[-1]
    assert utolso["forras"] == "becsles" and utolso["osszeg"] == pytest.approx(32 - 4 * 2, abs=0.2)


def test_admin_api_koltese_napokra_osszefesulve(monkeypatch):
    most = 1000 * N
    for napok in ([(most - 9 * N, 1.0), (most - 8 * N, 2.0)], [(most - 8 * N, 2.5), (most - N, 3.0)]):
        kb._tarol(ad.Eredmeny("Anthropic", kassza.Meres(most, None, "api"), fajta="koltes", napi_koltes=napok), most)
    k, honnan = kb.napi_koltesek("Anthropic", tol=most - 10 * N, most=most)
    assert honnan == "Admin API" and [u for _, u in k] == [1.0, 2.5, 3.0]
    assert kb.meres_tar().listaz("Anthropic") == []                     # egyenleg nincs: „ismeretlen” mérés sem


def test_koltes_konyv_memoria_es_kv_osszeadva():
    most = 1000 * N
    kb.koltes("anthropic", 0.5, most=most - 7200)
    kb.koltes("anthropic", 0.25, most=most - 7100)
    assert kb.koltes_ment(most=most)
    kb.koltes("anthropic", 1.0, most=most - 60)                               # még nincs mentve
    k, honnan = kb.napi_koltesek("Anthropic", tol=most - N, most=most)
    assert sum(u for _, u in k) == pytest.approx(1.75) and honnan == "a Bridge saját könyve"
    kb.koltes("anthropic", -1)                                                # negatív / nulla: semmi
    kb.koltes("ismeretlen-izé", 1)


# ══ ESZKÖZÖK, KAPU, FELDWEBEL ═══════════════════════════════════════════════════════════════════════════════════

def test_eszkozok_kinai_modellnek_nem_nyilnak_es_hibat_mondanak():
    assert "csak Claude" in kb.eszkoz("kassza_status", {}, modell="deepseek-ai/DeepSeek-V4-Pro")
    assert "ismeretlen szolgáltató" in kb.eszkoz("kassza_set_balance", {"szolgaltato": "bank", "osszeg": 1},
                                                 modell="claude-haiku-5-5")
    assert "szám" in kb.set_balance({"szolgaltato": "sf", "osszeg": "sok"})
    assert "0 és" in kb.set_balance({"szolgaltato": "sf", "osszeg": -5})
    assert kb.tartalom("kassza_status", "Kassza — …") and not kb.tartalom("kassza_status", '{"error": "x"}')


def test_domain_lejarat_kezzel_es_riasztas_30_napnal():
    most = datetime(2026, 11, 30, 12, 0).timestamp()
    v = kb.set_balance({"szolgaltato": "vajdahazkezelo.hu", "lejarat": "2026-12-20"}, most=most)
    assert "lejár 2026-12-20 (kézi)" in v and "RIASZTÁS" in v and "vajdahazkezelo.hu" in v
    assert "vajdahazkezelo.hu: lejár 2026-12-20" in kb.status_szoveg(most=most)
    assert "lejárat napja kell" in kb.set_balance({"szolgaltato": "valami.hu"}, most=most)


def test_bizalmi_kapu_osztalyok():
    import bizalom
    assert bizalom.osztaly("kassza_status") == "olvas" and bizalom.osztaly("kassza_forecast") == "olvas"
    assert bizalom.osztaly("kassza_set_balance") == "beallit"


def test_feldwebel_szandek_rejtett_kategoria_es_eszkozkeszlet(monkeypatch):
    from feldwebel import eszkoz_ut
    import futar_kliens
    assert kb.szandek("mennyi a SiliconFlow-egyenleg?") and kb.szandek("meddig elég a pénz a Venice-en?")
    assert kb.szandek("kifogyott a rizsrakéta") and kb.szandek("a Hostman-egyenleg 12 dollár")
    for nem in ("mi a helyzet a forinttal?", "írj levelet Virinek", "mi lesz a kamatdöntés?", "nézd meg az Echolotot"):
        assert not kb.szandek(nem), nem
    assert kb.KATEGORIA in eszkoz_ut.REJTETT_KATEGORIAK and kb.KATEGORIA not in eszkoz_ut.KATEGORIAK
    assert set(eszkoz_ut.REJTETT_KATEGORIAK["kassza"]["eszkozok"]) == set(kb.ESZKOZOK)
    szoveg, nevek, kat = eszkoz_ut.betolt(["kassza"], set(kb.ESZKOZOK))
    assert set(nevek) == set(kb.ESZKOZOK) and "becsülni tilos" in szoveg
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert kb.eszkoz_definiciok() == []
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    assert {d["function"]["name"] for d in kb.eszkoz_definiciok()} == set(kb.ESZKOZOK)


def test_kassza_eszkozok_a_feldwebel_keszletben_halasztva(monkeypatch):
    import futar_kliens
    from feldwebel import responder
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)

    async def ures():
        return []
    monkeypatch.setattr(responder, "_kulso_eszkozok", ures)
    monkeypatch.setattr(responder, "_felvett_eszkozok", ures)
    keszlet = asyncio.run(responder._eszkozkeszlet())
    k = {t["function"]["name"]: t for t in keszlet}
    assert all(k[n].get("defer_loading") for n in kb.ESZKOZOK)


# ══ KÖR, ÜTEMEZÉS, VASÚT-LIMIT, KABIN, ÖNVIZSGÁLAT ══════════════════════════════════════════════════════════════

def test_cron_lepes_egyszer_naponta_az_ora_utan_a_csendes_orakon_kivul(monkeypatch):
    from zoneinfo import ZoneInfo
    BP = ZoneInfo("Europe/Budapest")
    futott = []

    async def kor(**kw):
        futott.append(1)
        return {}
    monkeypatch.setattr(kb, "kor", kor)

    async def menet():
        assert not kb.cron_lepes(datetime(2026, 11, 30, 8, 59, tzinfo=BP))
        assert kb.cron_lepes(datetime(2026, 11, 30, 9, 1, tzinfo=BP))
        assert not kb.cron_lepes(datetime(2026, 11, 30, 10, 0, tzinfo=BP))
        while kb._FUTO:
            await asyncio.gather(*list(kb._FUTO))
    asyncio.run(menet())
    assert futott == [1]
    kb._UTOLSO_KOR.clear()                                            # „újraindulás”: a kv tudja, hogy ma már futott
    pgtar.kv().ir(kb.KV_KOR, {"nap": "2026-11-30"})

    async def menet2():
        kb.cron_lepes(datetime(2026, 11, 30, 11, 0, tzinfo=BP))
        while kb._FUTO:
            await asyncio.gather(*list(kb._FUTO))
        monkeypatch.setattr(kb, "csendes_most", lambda most_bp=None: True)
        assert not kb.cron_lepes(datetime(2026, 12, 1, 9, 30, tzinfo=BP))
    asyncio.run(menet2())
    assert futott == [1]                                              # újraindulás után sem fut kétszer egy nap
    monkeypatch.setenv("KASSZA", "0")
    assert not kb.cron_lepes(datetime(2026, 12, 2, 12, 0, tzinfo=BP))


def test_railway_kemeny_limit_idoszakonkent_egyszer(monkeypatch):
    monkeypatch.setenv("RAILWAY_API_TOKEN", RAILWAY_KULCS)
    kezd = datetime.fromisoformat("2026-11-01T00:00:00+00:00").timestamp()
    vege = datetime.fromisoformat("2026-12-01T00:00:00+00:00").timestamp()
    most = kezd + 15 * N

    def c(eddig):
        return (200, {"data": {"me": {"workspaces": [{"customer": {
            "currentUsage": eddig, "creditBalance": 0, "isPrepaying": False,
            "billingPeriod": {"start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"},
            "usageLimit": {"hardLimit": 20, "softLimit": 10, "isOverLimit": False}}}]}}})
    assert kb.kor_szinkron(most=most, http=_szolgaltatok(graphql=c(4.0))) == []           # várható 8 $: csend
    r = kb.kor_szinkron(most=most + 3600, http=_szolgaltatok(graphql=c(9.5)))           # várható ~19 $ ≥ 0,9 × 20
    assert len(r) == 1 and r[0].fajta == "limit" and "kemény limit 20 $" in r[0].szoveg
    assert kb.kor_szinkron(most=most + 7200, http=_szolgaltatok(graphql=c(9.6))) == []
    sor = next(s for s in kb.kabin_allapot(most=most)["sorok"] if s["nev"] == "Railway")
    assert sor["havi_eddig"] == 9.6 and sor["szint"] == "koltes" and sor["egyenleg"] is None
    assert "e havi költés 9.60 $" in kb.status_szoveg(most=most)
    assert vege > most


def test_onvizsgalat_szerv_es_az_onjavitas_nem_ismetli(monkeypatch):
    import onjavitas
    import selfdiag
    most = time.time()
    assert kb.onvizsgalat().ok is None                                          # semmi nincs mérve
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    kb.set_balance({"szolgaltato": "sf", "osszeg": 40}, most=most - 3600)
    assert kb.onvizsgalat().ok is True
    asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most))
    p = kb.onvizsgalat()
    assert p.ok is False and "SiliconFlow (402)" in p.detail
    lelet = {"verdict": "persistent", "summary": "x", "evidence": [p.as_dict()]}
    telegram = []

    async def tg(s):
        telegram.append(s)
    out = asyncio.run(onjavitas.kor({"components": {"kassza": lelet}}, get_db=None, memoria_ir=None,
                                    faber_kerelem=lambda s: 1, telegram=tg))
    assert out["kihagyva"] == ["kassza"] and not telegram
    assert isinstance(selfdiag.ProbeResult, type)


def test_kabin_allapot_alakja_es_a_szerver_bekotese(monkeypatch):
    import ui_kabin
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    kb.set_balance({"szolgaltato": "sf", "osszeg": 5})
    k = ui_kabin._kassza_fv()
    assert set(k) >= {"sorok", "domainek", "utolso_kor", "pg", "var", "kuszobok"} and k["pg"] is False
    sf = next(s for s in k["sorok"] if s["nev"] == "SiliconFlow")
    assert sf["egyenleg"] == 5.0 and sf["mod"] == "kezi"
    # ami a Kommandant lépésére vár (Hostman: kulcs vagy kézi szám), a rendben lévő elé kerül
    assert [s["nev"] for s in k["sorok"]].index("Hostman") < [s["nev"] for s in k["sorok"]].index("SiliconFlow")
    src = open(os.path.join(os.path.dirname(__file__), "..", "server.py"), encoding="utf-8").read()
    for bekotes in ('selfdiag.register_probe("kassza", "egyenlegek", kassza_bekotes.onvizsgalat)',
                    "kassza_bekotes.beallit(ertesit=csatorna_bekotes.ertesit)", "kassza_bekotes.cron_lepes(now_local)",
                    'kassza_bekotes.koltes("llm", usd)', 'kassza_bekotes.fogyas_mondat("llm")'):
        assert bekotes in src, bekotes
    assert '"kassza": await _gyorstar("kassza", _kassza_fv, None)' in open(
        os.path.join(os.path.dirname(__file__), "..", "ui_kabin.py"), encoding="utf-8").read()


def test_kabin_kartya_a_koltes_alatt_tokenekkel():
    js = open(os.path.join(os.path.dirname(__file__), "..", "static", "app", "app.js"), encoding="utf-8").read()
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "app", "app.css"), encoding="utf-8").read()
    assert "koltesBlokk(a.llm_kapu), kasszaBlokk(a.kassza)" in js
    import re
    blokk = css[css.index("── KASSZA"):].split("*/", 1)[1]
    assert "var(--needs)" in blokk and "var(--needs-soft)" in blokk
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgb\(", blokk), "a Kassza-CSS-ben csak token lehet"
    f = js[js.index("function kasszaBlokk("):js.index("// A stratégiai mód (Opus)")]
    assert "'Kassza'" in f and "újraindításkor elvész" in f and "onclick" not in f       # csak olvasás, gomb nincs


# ══ ÉLŐ POSTGRES (eldobható konténer: KASSZA_TESZT_DSN) ═════════════════════════════════════════════════════════

DSN = os.environ.get("KASSZA_TESZT_DSN", "")


@pytest.mark.skipif(not DSN, reason="KASSZA_TESZT_DSN nincs (eldobható PG)")
def test_pg_meresek_kor_es_napi_kor_ujrainditas_utan(monkeypatch):
    monkeypatch.setenv("BRIDGE_PG_DSN", DSN)
    monkeypatch.setenv("HOSTMAN_API_TOKEN", HOSTMAN_KULCS)
    with pgtar.kapcsolat(DSN) as k:
        k.execute("DROP TABLE IF EXISTS kassza_meres")
        k.execute("DELETE FROM bridge_kv WHERE kulcs LIKE 'kassza_%'") if k.execute(
            "SELECT to_regclass('bridge_kv') AS t").fetchone()["t"] else None
    pgtar._SEMA_KESZ.clear()
    assert isinstance(kb.meres_tar(), kb.PgMeresTar)
    ert = Ertesito()
    kb.beallit(ertesit=ert)
    most = 1000 * N
    h = _szolgaltatok(finances=_hostman_ertekek([60.0, 50.0, 20.0]))
    asyncio.run(kb.kor(most=most - 2 * N, http=h))
    asyncio.run(kb.kor(most=most - N, http=h))
    r = asyncio.run(kb.kor(most=most, http=h))
    assert len(r["riasztasok"]) == 1 and "⛔" in r["riasztasok"][0]
    sorok = kb.meres_tar().listaz("Hostman")
    assert [s["osszeg"] for s in sorok] == [60.0, 50.0, 20.0] and abs(sorok[0]["ido"] - (most - 2 * N)) < 1
    assert "Hostman" in kb.meres_tar().nevek()
    kb.set_balance({"szolgaltato": "sf", "osszeg": 7.5}, most=most)
    assert kb._utolso_kezi(kb.meres_tar().listaz("SiliconFlow"))["osszeg"] == 7.5
    n = kb.RiasztasNaplo.szotarbol(pgtar.kv().olvas(kb.KV_NAPLO))
    assert n.kuszob["Hostman"] == 3
    assert kb.kabin_allapot(most=most)["pg"] is True


def test_venice_modban_a_siliconflow_kivezetve_es_nem_riaszt(monkeypatch):
    """A web-Claus 11-30-i ellenőrzése: „KIFOGYÓBAN: SiliconFlow (402); 0/5 szolgáltató mérve; nincs adat: Venice,
    Anthropic, Railway, Hostman” — a kivezetett SiliconFlow riasztott, és a „nincs adat” nem mondta meg, miért."""
    most = time.time()
    monkeypatch.setenv("SILICONFLOW_API_KEY", SF_KULCS)
    asyncio.run(kb.riaszt_402("SiliconFlow", "402", most=most))
    assert "SiliconFlow (402)" in kb.onvizsgalat().detail                        # SiliconFlow-módban riaszt
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    assert "SiliconFlow" not in kb.figyelt() and "Venice" in kb.figyelt()
    p = kb.onvizsgalat()
    assert "KIFOGYÓBAN" not in p.detail and "kivezetve: SiliconFlow" in p.detail
    assert "nincs mérőeszköz (kulcs): " in p.detail and "Railway (RAILWAY_API_TOKEN)" in p.detail
    assert "még nem mérve (a következő napi körben): Venice" in p.detail
