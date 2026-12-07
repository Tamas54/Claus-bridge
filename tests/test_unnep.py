"""Ünnep az utazásban (unnep.py, 2026-12-02) — a Kommandant: „Már most mehet a beépítés és a tapasztalat.”

Mérve 12-02 éjjel (Ryanair-naptár, 2027. márc.): a március 15-i (hétfői) hosszú hétvége előtti csütörtök–pénteken
Budapestről +4…+30%, Bécsből ugyanakkor −52…+6%. Az `ut` ezért hazai hosszú hétvégén a szomszéd repülőtereket is nézi,
minden ablakra ráírja az ünnepet, és a hatást hetente újraméri (tapasztalat, Postgres).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json

import pytest

import pgtar
import server
import unnep
import utazas as U


def test_repter_orszag():
    assert unnep.repter_orszag("BUD") == "HU" and unnep.repter_orszag("vie") == "AT"
    assert unnep.repter_orszag("BTS") == "SK" and unnep.repter_orszag("LON") == "GB"
    assert unnep.repter_orszag("XQZ") is None


def test_a_hosszu_hetvegek_2027_marciusaban():
    b = unnep.szabadnap_blokkok("HU", "2027-03-01", "2027-04-05")
    assert [(x["tol"], x["ig"], x["nap"]) for x in b] == [("2027-03-13", "2027-03-15", 3), ("2027-03-26", "2027-03-29", 4)]
    assert b[0]["unnep"] == "Nemzeti ünnep" and "Nagypéntek" in b[1]["unnep"]
    assert unnep.szabadnap_blokkok("AT", "2027-03-01", "2027-03-20") == []          # Ausztriában nincs ünnep
    assert unnep.szabadnap_blokkok(None, "2027-03-01", "2027-03-20") == []
    assert unnep.erinti(b, "2027-03-09", "2027-03-16") == ["Nemzeti ünnep (03-13–03-15)"]
    assert unnep.erinti(b, "2027-03-02", "2027-03-06") == []


def _hamis_naptar(drag: dict):
    """Ryanair-naptár: minden nap 10 000 Ft, kivéve a `drag` {(honnan, hova): {nap: ár}} napjait."""
    async def ryanair_honap(a, b, honap):
        ev, ho = map(int, honap.split("-"))
        d, ki = dt.date(ev, ho, 1), {}
        while d.month == ho:
            ki[d.isoformat()] = {"ar_fo_huf": drag.get((a, b), {}).get(d.isoformat(), 10_000), "indul": "06:00"}
            d += dt.timedelta(days=1)
        return ki
    return ryanair_honap


def test_a_meres_kulonbseg_a_kulonbsegben():
    blokkok = unnep.szabadnap_blokkok("HU", "2027-02-01", "2027-04-30")
    marc15 = blokkok[0]
    drag = {("BUD", "STN"): {"2027-03-11": 13_000, "2027-03-12": 13_000},
            ("STN", "BUD"): {"2027-03-15": 15_000, "2027-03-16": 15_000}}
    sorok = asyncio.run(unnep.meres(marc15, blokkok, celok=("STN",), ryanair_honap=_hamis_naptar(drag)))
    oda, vissza = sorok
    assert (oda["irany"], oda["unnep_ar"], oda["normal_ar"], oda["hatas_pct"]) == ("oda", 13_000, 10_000, 30.0)
    assert oda["kontroll_hatas_pct"] == 0.0                                          # Bécsből nem drágult
    assert (vissza["irany"], vissza["hatas_pct"], vissza["kontroll_hatas_pct"]) == ("vissza", 50.0, 0.0)


def test_a_kontroll_hetek_kikerulik_a_masik_unnepet():
    # márc. 26–29 (húsvét) ±2 napja nem lehet kontroll a márc. 15-i mérésben
    blokkok = unnep.szabadnap_blokkok("HU", "2027-02-01", "2027-04-30")
    napok = unnep._hetek([dt.date(2027, 3, 15), dt.date(2027, 3, 16)], [(dt.date.fromisoformat(b["tol"]),
                                                                          dt.date.fromisoformat(b["ig"])) for b in blokkok])
    assert dt.date(2027, 3, 29) not in napok and dt.date(2027, 3, 30) not in napok
    assert dt.date(2027, 3, 8) in napok and dt.date(2027, 3, 1) in napok


@pytest.fixture
def mem_tar(monkeypatch):
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(unnep, "_MEM", [])


def test_a_heti_meres_ment_es_a_tapasztalat_osszegez(mem_tar):
    drag = {("BUD", c): {"2027-03-11": 12_000, "2027-03-12": 12_000} for c in unnep.MERES_UTVONAL[("BUD", "VIE")]}
    ki = asyncio.run(unnep.heti_meres(ma=dt.date(2026, 12, 2), ryanair_honap=_hamis_naptar(drag)))
    assert any(b.startswith("Nemzeti ünnep 2027-03-13") for b in ki["blokkok"]) and ki["sorok"] > 0
    assert not any("2027-05-01" in b for b in ki["blokkok"])                         # szombati május 1.: nincs hosszú hétvége
    assert ki["blokkok"] == ["Nemzeti ünnep 2027-03-13"]                              # csak a tisztán magyar ünnep
    assert any(k.startswith("Szenteste") for k in ki["kihagyva_kozos_unnep"])         # Bécsben is ünnep: nincs kontroll
    assert any(k.startswith("Nagypéntek") for k in ki["kihagyva_kozos_unnep"])
    t = unnep.tapasztalat("HU", "BUD")
    assert t["tar"].startswith("memória") and t["meresek"] == 1 and t["kontroll"] == "VIE"
    assert "oda" in t["iranyok"] and t["iranyok"]["oda"]["sorok"] == 6
    assert t["iranyok"]["oda"]["hazai_median_pct"] == 20.0 and t["iranyok"]["oda"]["kulonbseg_median_pp"] == 20.0
    assert any(u.startswith("Nemzeti ünnep (03-13)") for u in t["unnepek"])
    assert unnep.tapasztalat("HU", "DEB") is None


def test_az_ut_unnepen_a_szomszed_repteret_is_nezi_es_kimondja(mem_tar, monkeypatch):
    kapott = {}

    async def rugalmas(honnan, hova, tol, ig, min_ej, max_ej, felnott, mind):
        kapott["honnan"] = honnan
        return {"legjobb": [], "minden_legitarsasag": {"mod": "ryanair", "ablakok": [
            {"honnan": "VIE", "oda": "2027-03-11", "vissza": "2027-03-15", "forras": "https://gf/v",
             "legolcsobb": {"ar_fo_huf": 15_000, "legitarsasag": "Ryanair", "atszallas": 0}},
            {"honnan": "BUD", "oda": "2027-03-11", "vissza": "2027-03-15", "forras": "https://gf/b",
             "legolcsobb": {"ar_fo_huf": 24_000, "legitarsasag": "Ryanair", "atszallas": 0}},
            {"honnan": "BUD", "oda": "2027-03-04", "vissza": "2027-03-08", "forras": "https://gf/b2",
             "legolcsobb": {"ar_fo_huf": 26_000, "legitarsasag": "Wizz Air", "atszallas": 0}}]}}

    async def szallasok(hely, ci, co, felnott, min_e, max_ar, ell, szintek=False):
        kapott["szallas_nap"] = (ci, co)
        return {"foglalhato": [], "nem_ellenorizheto": [], "kiesett_nem_foglalhato": []}

    async def iskolai(orszag, tol, ig):
        return None
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(U, "szallasok", szallasok)
    monkeypatch.setattr(unnep, "iskolai_szunetek", iskolai)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "ut", "hova": "STN", "hely": "London", "tol": "2027-03-01",
                                            "ig": "2027-03-20", "min_ej": 3, "max_ej": 5, "felnott": 2})))
    assert kapott["honnan"] == "BUD,VIE,BTS"                                         # hazai hosszú hétvége → szomszédok is
    assert kapott["szallas_nap"] == ("2027-03-11", "2027-03-15")                     # a csomag a hazai (BUD) ablakra
    u = v["unnep"]
    assert u["hazai_orszag"] == "HU" and u["celorszag"] == "GB" and u["szomszed_repterek"] == ["VIE", "BTS"]
    alt = u["alternativ_indulas"]
    assert alt["honnan"] == "VIE" and alt["megtakaritas_fo_huf"] == 9_000 and alt["megtakaritas_osszes_huf"] == 18_000
    assert "NINCS benne" in alt["megjegyzes"]
    b1 = next(a for a in v["repulo_ablakok"] if a["honnan"] == "BUD" and a["oda"] == "2027-03-11")
    assert b1["unnep"]["hazai"] == ["Nemzeti ünnep (03-13–03-15)"]
    assert "unnep" not in next(a for a in v["repulo_ablakok"] if a["oda"] == "2027-03-04")
    assert any("iskolai" in h for h in u["hianyok"]) and "ÜNNEP" in v["megjegyzes"]


def test_unnep_nelkul_nincs_szomszed_kereses(mem_tar, monkeypatch):
    kapott = {}

    async def rugalmas(honnan, *a):
        kapott["honnan"] = honnan
        return {"legjobb": [], "minden_legitarsasag": {"ablakok": []}}

    async def iskolai(orszag, tol, ig):
        return []
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(unnep, "iskolai_szunetek", iskolai)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "ut", "hova": "STN", "hely": "London", "tol": "2027-04-05",
                                            "ig": "2027-04-20", "min_ej": 3, "max_ej": 4})))
    assert kapott["honnan"] == "BUD" and v["unnep"]["szomszed_repterek"] == [] and "hiba" in v


def test_az_unnep_muvelet(mem_tar, monkeypatch):
    async def iskolai(orszag, tol, ig):
        return [{"tol": "2027-03-22", "ig": "2027-04-02", "nev": "Easter Holidays", "orszagos": False,
                 "regiok": ["DE-HE"]}] if orszag == "DE" else None
    monkeypatch.setattr(unnep, "iskolai_szunetek", iskolai)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "unnep", "honnan": "BUD", "hova": "FRA", "tol": "2027-03-20",
                                            "ig": "2027-04-05"})))
    assert v["celorszag"] == "DE" and v["iskolai_szunet"]["DE"][0]["nev"] == "Easter Holidays"
    assert v["hazai_hosszu_hetvegek"][0]["tol"] == "2027-03-26"
    assert "unnep" in U.UTAZAS_DEF["function"]["parameters"]["properties"]["muvelet"]["enum"]


def test_a_heti_meres_hetente_egyszer_indul(monkeypatch):
    indult = []

    async def hamis(**k):
        indult.append(k)
        return {}
    monkeypatch.setattr(unnep, "heti_meres", hamis)
    monkeypatch.setattr(server, "_TANULO_JELOLVE", {})
    monkeypatch.setattr(server, "_UNNEP_FUTO", set())
    kv = pgtar.MemKv()

    async def menet():
        a = await server.unnep_cron_lepes(dt.datetime(2026, 12, 2, 1, 40), kv=kv)
        for _ in range(3):                                                                 # a háttérfeladat lefut
            await asyncio.sleep(0)
        b = await server.unnep_cron_lepes(dt.datetime(2026, 12, 3, 9, 0), kv=kv)        # ugyanazon a héten
        server._TANULO_JELOLVE.clear()                                                    # „újraindulás”
        c = await server.unnep_cron_lepes(dt.datetime(2026, 12, 4, 9, 0), kv=kv)
        d = await server.unnep_cron_lepes(dt.datetime(2026, 12, 7, 0, 5), kv=kv)          # új hét
        await asyncio.sleep(0)
        return a, b, c, d
    assert asyncio.run(menet()) == (True, False, False, True) and len(indult) == 2
