"""FÖLDI ÚT: vonat és busz két város között (12-10 este, `utazas` vonat + a körút `foldi_ut`-ja).

A Kommandant a narbonne-i keresésről: „vonatút is kellene”. Az ügynök a Toulouse–Narbonne szakaszt csak becsülte
(Rome2Rio, „kb. 40 €”); a #38-as körút a földi utat csak kimondta. A Kombo útvonaloldala a szerveren kirenderelt
adatban (`__NEXT_DATA__`) adja az árakat, a menetidőt, a társaságokat és a dátumos foglalási linket.
Hálózat nélkül: kitalált, a valódi szerkezetű adatblokk."""
from __future__ import annotations

import asyncio
import json

import pytest

import utazas as U


def _lap(vonat=True, busz=True, honapok=(("2027-05", 2646, 1400),), naptar=(("2026-12-15", 100),)):
    ad = {"cities": [{"cityId": 16, "displayName": "Toulouse"}, {"cityId": 268, "displayName": "Narbonne"}],
          "distance": 134,
          "companies": [{"displayName": "liO", "transportType": "train"}, {"displayName": "inOui", "transportType": "train"},
                        {"displayName": "FlixBus", "transportType": "bus"}],
          "routeFacts": {"firstDepartureTime": "05:17", "lastDepartureTime": "20:42", "directPerWeekday": "30"}}
    if vonat:
        ad["trainTripData"] = {"minDuration": "73", "averagePrice": "2600", "bestPrice": "100",
                               "monthlyPrices": [{"yearMonth": m, "averagePrice": a, "minPrice": mi} for m, a, mi in honapok],
                               "priceCalendar": [{"date": d, "price": p} for d, p in naptar],
                               "departureStations": [{"name": "Toulouse-Matabiau"}],
                               "arrivalStations": [{"name": "Gare de Narbonne"}]}
    if busz:
        ad["busTripData"] = {"minDuration": "110", "averagePrice": "1184", "bestPrice": "988", "monthlyPrices": [],
                             "priceCalendar": []}
    adat = {"props": {"pageProps": {"pageData": {"additionalData": ad}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(adat)}</script></html>'


@pytest.fixture
def hamis_kombo(monkeypatch):
    kert = []

    async def lap(url):
        kert.append(url)
        return "" if "Colombo" in url else _lap(busz="bus-" in url, vonat="train-" in url)

    async def arf(p=("EUR",)):
        return {"HUF": 1.0, "EUR": 400.0, "_datum": "2026-12-10", "_forras": "MNB"}
    monkeypatch.setattr(U, "_kombo_lap", lap)
    monkeypatch.setattr(U, "arfolyamok", arf)
    return kert


def test_kombo_slug_es_adatblokk():
    assert U.kombo_slug("Béziers") == "Beziers" and U.kombo_slug("Saint Jean de Luz") == "Saint-Jean-de-Luz"
    assert U.kombo_adat("<html>nincs</html>") is None
    assert U.kombo_adat(_lap())["distance"] == 134


def test_vonat_a_honap_atlaga_a_napi_ar_es_a_foglalasi_link(hamis_kombo):
    v = asyncio.run(U.vonat("Toulouse", "Narbonne", "2027-05-16", 2))
    assert hamis_kombo == ["https://www.kombo.co/en/train-Toulouse-Narbonne", "https://www.kombo.co/en/bus-Toulouse-Narbonne"]
    t = v["vonat"]
    assert (t["ar_fo_eur"], t["ar_forras"], t["ar_fo_huf"], t["ar_osszes_huf"]) == (26.46, "a 2027-05 hónap átlagára",
                                                                                   10_584, 21_168)
    assert t["menetido_perc"] == 73 and t["tarsasagok"] == ["liO", "inOui"] and t["havi_min_eur"] == 14.0
    assert (t["elso_indulas"], t["utolso_indulas"]) == ("05:17", "20:42")
    assert t["foglalas"] == "https://kombo.co/en/app/outward/2/16/268/2027-05-16/Toulouse/Narbonne/0/0/results"
    b = v["busz"]
    assert b["ar_forras"] == "az útvonal átlagára (30 nap)" and b["tarsasagok"] == ["FlixBus"] and "elso_indulas" not in b
    assert v["legolcsobb"] == "busz" and v["leggyorsabb"] == "vonat" and v["tav_km"] == 134
    assert "becslés" in v["megjegyzes"] and "hiba" not in v
    # a ~30 napos naptárban lévő napra a nap ára
    assert asyncio.run(U.vonat("Toulouse", "Narbonne", "2026-12-15", 1))["vonat"]["ar_forras"] == \
        "a 2026-12-15-i legolcsóbb jegy"


def test_vonat_ismeretlen_utvonal_kimondott_hiany(hamis_kombo):
    v = asyncio.run(U.vonat("Colombo", "Kandy", "2027-01-03", 2))
    assert "nem ismeri a(z) Colombo → Kandy" in v["hiba"] and "vonat" not in v and "busz" not in v


def test_vonat_muvelet_a_vegrehajtoban(hamis_kombo):
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "vonat", "honnan": "Toulouse", "hova": "Narbonne",
                                            "oda": "2027-05-16", "felnott": 2})))
    assert v["vonat"]["ar_osszes_huf"] == 21_168
    hiba = json.loads(asyncio.run(U.vegrehajt({"muvelet": "vonat", "honnan": "Toulouse"})))
    assert "vonat: kell" in hiba["error"]
    assert "vonat" in U.UTAZAS_DEF["function"]["parameters"]["properties"]["muvelet"]["enum"]
    assert "muvelet=vonat" in U.UTAZAS_DEF["function"]["description"]


def test_korut_foldi_szakaszai(monkeypatch):
    kert = []

    async def vonat(h, c, n, fo):
        kert.append((h, c, n, fo))
        if c == "Kandy":
            return {"hiba": "a Kombo nem ismeri"}
        return {"legolcsobb": "vonat", "vonat": {"mod": "vonat", "ar_osszes_huf": 20_000, "ar_fo_eur": 25.0,
                                                 "ar_forras": "a 2027-05 hónap átlagára", "menetido_perc": 73,
                                                 "foglalas": "https://kombo.example"},
                "busz": {"mod": "busz", "ar_osszes_huf": 9_000, "menetido_perc": 110}}
    monkeypatch.setattr(U, "vonat", vonat)

    async def komp(h, c, n, fo=1, utan="", elott=""):        # 12-11: a komp mellette fut; itt nincs
        return {"muvelet": "komp", "hiba": "a Ferryhopper nem ismer kompot"}
    monkeypatch.setattr(U, "komp", komp)
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"TLS": "Toulouse", "CMB": "Colombo"}.get(iata, ""))
    allomasok = [{"hely": "Narbonne", "checkin": "2027-05-16", "checkout": "2027-05-18"},
                 {"hely": "Carcassonne", "checkin": "2027-05-18", "checkout": "2027-05-20"}]
    f = asyncio.run(U.korut_foldi(allomasok, "TLS", "", 2))
    assert [(x["honnan"], x["hova"], x["nap"]) for x in f] == [("Toulouse", "Narbonne", "2027-05-16"),
                                                               ("Narbonne", "Carcassonne", "2027-05-18"),
                                                               ("Carcassonne", "Toulouse", "2027-05-20")]
    assert f[0]["ar_osszes_huf"] == 20_000 and f[0]["masik"]["busz"]["ar_osszes_huf"] == 9_000
    # a repülőtér városa = az állomás: nincs földi szakasz; ismeretlen útvonal: hiba
    f2 = asyncio.run(U.korut_foldi([{"hely": "Colombo", "checkin": "a", "checkout": "b"},
                                    {"hely": "Kandy", "checkin": "b", "checkout": "c"}], "CMB", "", 2))
    assert [(x["honnan"], x["hova"]) for x in f2] == [("Colombo", "Kandy"), ("Kandy", "Colombo")]
    assert f2[0]["hiba"] == "a Kombo nem ismeri"
