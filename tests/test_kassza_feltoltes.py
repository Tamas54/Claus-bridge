"""KASSZA FELTÖLTÉS-NAPLÓ (Faber #28, 12-05): „hány napot bírt az utolsó feltöltés” — egy hívásból szám.

A Kommandant megkérdezte, hány napot bírt a Venice; a Kassza csak a mostani egyenleget és a 7 napos fogyást ismerte.
Hamis Venice (httpx.MockTransport, hálózat nélkül), memória-tár (DSN nélkül).
"""
from __future__ import annotations

import asyncio

import httpx
import pytest

import kassza
import kassza_bekotes as kb
import pgtar

N = kassza.NAP
VENICE_KULCS = "venice-hamis-kulcs-ABCDEFGHIJKLMNOP"


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(kb, "_MEM_TAR", kb.MemMeresTar())
    monkeypatch.setenv("KASSZA_DOMAINEK", "")
    monkeypatch.setenv("KASSZA_AZONNALI", "1")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "")
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    monkeypatch.setenv("VENICE_API_KEY", VENICE_KULCS)
    for k in ("SILICONFLOW_API_KEY", "HOSTMAN_API_TOKEN", "ANTHROPIC_ADMIN_KEY", "RAILWAY_API_TOKEN", "KASSZA"):
        monkeypatch.delenv(k, raising=False)
    kb._KONYV.clear()
    kb._UTOLSO_402.clear()
    kb._UTOLSO_KOR.clear()
    kb.beallit(ertesit=None)
    yield
    kb.beallit(ertesit=None)


def _venice(usd: float) -> httpx.Client:
    def kezelo(req: httpx.Request):
        if "rate_limits" in str(req.url):
            return httpx.Response(200, json={"data": {"balances": {"USD": usd}, "accessPermitted": True}})
        return httpx.Response(404, json={"message": "nincs"})
    return httpx.Client(transport=httpx.MockTransport(kezelo))


def _kor(most: float, usd: float) -> None:
    kb.kor_szinkron(most=most, http=_venice(usd))


def _koltes(tol: float, napok: int, napi: float) -> None:
    for ora in range(napok * 24):
        kb.koltes("llm", napi / 24, most=tol + ora * 3600 + 60)


def test_api_ugras_a_naploba_osszeggel_es_a_forecast_szamot_ad(monkeypatch):
    """A mérce: a „hány napot bírt az utolsó feltöltés” kérdésre a kassza egy hívásból számot ad."""
    most = 1000 * N
    _kor(most - 3 * N, 10.0)
    _koltes(most - 3 * N, 1, 3.4)
    _kor(most - 2 * N, 6.6)
    _koltes(most - 2 * N, 1, 3.4)                         # közben +10 feltöltés: 6,6 − 3,4 + 10 = 13,2
    _kor(most - 1 * N, 13.2)
    _koltes(most - 1 * N, 1, 3.4)
    _kor(most, 9.8)
    (f,) = kb.feltoltesek("Venice")
    assert f["forras"] == "api-ugras" and f["becsult"] and f["osszeg"] == pytest.approx(10.0, abs=0.01)
    assert f["ido"] == pytest.approx(most - N, abs=2) and f["elotte"] == 6.6 and f["utana"] == 13.2
    _kor(most + 60, 9.8)                                   # idempotens: ugyanaz az ugrás nem kerül be kétszer
    assert len(kb.feltoltesek("Venice")) == 1
    monkeypatch.setattr(kb.time, "time", lambda: most + 120)   # az eszköz a valódi órát olvassa
    v = kb.eszkoz("kassza_forecast", {"szolgaltato": "venice"})          # EGY hívás
    sor = next(s for s in v.splitlines() if "Utolsó feltöltés" in s)
    assert "~+10.00 USD" in sor and "még tart: eddig 1.0 nap" in sor
    assert "még ~3 nap → összesen ~4 nap" in sor           # 9,8 / napi 3,4 ≈ 2,9


def test_kimondott_feltoltes_visszaolvasva_es_a_mert_ugras_melle_kerul():
    most = 1000 * N
    _kor(most - 2 * N, 1.0)
    v = kb.set_balance({"szolgaltato": "venice", "feltoltes": "10"}, most=most - 1.5 * N)
    assert "Feltöltés a naplóban: Venice +10.00 USD" in v and "Rögzítve:" not in v
    _koltes(most - 2 * N, 2, 2.0)
    _kor(most, 7.5)                                        # 1 − 4 + 10 = 7 (a mérés ~10,5-öt lát a közbeni könyvvel)
    (f,) = kb.feltoltesek("Venice")                        # egy feltöltés egyszer
    assert f["forras"] == "kimondott" and f["osszeg"] == 10.0 and f["ido"] == most - 1.5 * N
    assert f["merve"]["forras"] == "api-ugras" and f["merve"]["osszeg"] == pytest.approx(10.5, abs=0.01)
    assert "a mérés ~10.50-et látott" in kb.forecast_szoveg("Venice", most=most)


def test_a_402_lezarja_a_feltoltest_hany_napot_birt():
    most = 1000 * N
    kb.set_balance({"szolgaltato": "Venice", "feltoltes": 10}, most=most - 5 * N)
    asyncio.run(kb.riaszt_402("Venice", "HTTP 402 — insufficient balance", most=most))
    (f,) = kb.feltoltesek("Venice")
    assert f["elfogyott"] == most
    sor = next(s for s in kb.forecast_szoveg("Venice", most=most + 3600).splitlines() if "Utolsó feltöltés" in s)
    assert "5.0 napot bírt" in sor and "napi ~2.00" in sor


def test_ket_feltoltes_a_korabbi_a_kovetkezoig_tart():
    most = 1000 * N
    kb.set_balance({"szolgaltato": "Venice", "feltoltes": 10}, most=most - 6 * N)
    kb.set_balance({"szolgaltato": "Venice", "feltoltes": 20}, most=most - 2 * N)
    v = kb.forecast_szoveg("Venice", most=most)
    assert "Utolsó feltöltés" in v and "+20.00 USD" in v
    assert "Korábban:" in v and "a következő feltöltésig 4.0 nap" in v
    osszes = kb.forecast_szoveg("", most=most)            # mindenkiről: csak az utolsó, a korábbiak nem
    assert "Utolsó feltöltés" in osszes and "Korábban" not in osszes


def test_kezi_egyenleg_ugrasa_feltoltes_es_a_kalibracio_a_feltoltessel_szamol(monkeypatch):
    most = 1000 * N
    kb.set_balance({"szolgaltato": "Hostman", "osszeg": 30}, most=most - 4 * N)
    kb.set_balance({"szolgaltato": "Hostman", "osszeg": 50}, most=most - 2 * N)      # nőtt: feltöltés volt
    (f,) = kb.feltoltesek("Hostman")
    assert f["forras"] == "kezi-ugras" and f["osszeg"] == pytest.approx(20.0)
    hivasok = []
    monkeypatch.setattr(kb, "_kalibral", lambda n, valodi, **kw: hivasok.append(valodi) or None)
    kb.set_balance({"szolgaltato": "Hostman", "osszeg": 55, "feltoltes": 10}, most=most)
    assert hivasok == [pytest.approx(5.0)]                 # 50 + 10 − 55: a feltöltés nem negatív költés


def test_rossz_bemenet_kimondott_hiba():
    assert "szám" in kb.set_balance({"szolgaltato": "Venice", "feltoltes": "sok"})
    assert "pozitív" in kb.set_balance({"szolgaltato": "Venice", "feltoltes": -5})
    assert "szám legyen" in kb.set_balance({"szolgaltato": "Venice"})
    assert "datum" in kb.set_balance({"szolgaltato": "Venice", "feltoltes": 5, "datum": "2999-01-01"})
    assert "datum" in kb.set_balance({"szolgaltato": "Venice", "osszeg": 5, "datum": "2026-12-01"})
    assert kb.feltoltesek("Venice") == []


def test_ures_naplo_kimondva_es_a_horog_nem_dob(monkeypatch):
    assert "Feltöltés-napló: még üres" in kb.forecast_szoveg("Venice", most=1000 * N)

    def rossz(*a, **k):
        raise RuntimeError("pg le")
    monkeypatch.setattr(kb, "feltoltes_eszlel", rossz)
    _kor(1000 * N, 5.0)                                    # a napi kör a napló hibája mellett is lefut
    monkeypatch.setattr(kb, "_feltoltes_ir", rossz)
    v = kb.set_balance({"szolgaltato": "Venice", "feltoltes": 5}, most=1000 * N)
    assert "NEM került a naplóba" in v and "Feltöltés a naplóban" not in v
