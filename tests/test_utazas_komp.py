"""SZIGETRŐL SZIGETRE (12-11): komp a körút szakaszain, állomásonként programok, és több változat.

A Kommandant (12-10): „a többlehetőséges, és több helyen levő szállás repjegy, island hopping ferryvel, és
programlehetőségek ajánlata is benne lehetne.” A Kombo (vonat, busz) a szigeteket nem ismeri; a komp a Ferryhopper
nyilvános MCP-jéről jön (a nap menetrendje, ár, foglalási link), a programok a GetYourGuide / Civitatis lapjáról. Ha csak
a helyek és a hossz adott, az eszköz 2–3 sorrendet / beosztást javasol, változatonként végösszeggel.

Hálózat nélkül: kitalált, a valódi szerkezetű válaszok (a menetrend, az árak és a programok nevei kitaláltak)."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import unicodedata
from pathlib import Path

import pytest

import utazas as U
from tests.test_utazas_korut import _hamisok, memtar  # noqa: F401 — pytest-fixture (memtar)

NAP = "2027-05-20"


def _opcio(h, c, nap, indul, erkezik, ceg="KIKOTO LINES", centek=(1500, 2200), masnap=False, hajo="TESZT HAJO"):
    nap2 = (dt.date.fromisoformat(nap) + dt.timedelta(days=1)).isoformat() if masnap else nap
    return {"id": f"{h[:3].upper()}/{c[:3].upper()}/{nap}T{indul}:00Z/7", "segments": [{
        "departurePort": {"name": h.upper(), "code": h[:3].upper()},
        "arrivalPort": {"name": c.upper(), "code": c[:3].upper()},
        "departureDateTime": f"{nap}T{indul}:00Z", "arrivalDateTime": f"{nap2}T{erkezik}:00Z",
        "marketingCompany": {"name": ceg}, "vessel": {"name": hajo},
        "accommodations": [{"type": "SEAT", "expectedPrice": {"totalPriceInCents": x}} for x in centek]}]}


class HamisFerry:
    """A Ferryhopper MCP-je: `utvonalak` {(honnan, hova): {nap | "*": [(indul, érkezik, cent), …]}}; a `csoport`
    nevekre az „(ALL PORTS)” csoport jön 0 indulással; ismeretlen párra NO_ROUTE_FOUND."""

    def __init__(self, utvonalak: dict, csoport=(), kikotok=()):
        self.utvonalak, self.csoport, self.kikotok, self.hivasok = utvonalak, set(csoport), list(kikotok), []

    async def __call__(self, url, eszkoz, args, timeout=90):
        assert url == U.FERRY_URL
        self.hivasok.append((eszkoz, json.dumps(args, ensure_ascii=False)))
        if eszkoz == "get_ports":
            return {"structuredContent": {"ports": self.kikotok}}
        if eszkoz == "get_booking_link":
            return {"structuredContent": {"deepLink": "https://www.ferryhopper.com/en/booking/results?IDSCode="
                                                      f"{args['tripIds'][0]}&passengers=1&vehicles=0&pets=0"}}
        leg = args["legs"][0]
        h, c, nap = leg["departureLocation"], leg["arrivalLocation"], leg["departureDate"]
        if h in self.csoport or c in self.csoport:
            nev = lambda x: f"{x.upper()} (ALL PORTS)" if x in self.csoport else x.upper()  # noqa: E731
            return {"structuredContent": {"legs": [{"departurePort": {"name": nev(h), "code": "G00"},
                                                    "arrivalPort": {"name": nev(c), "code": "G01"},
                                                    "departureDate": nap, "options": []}]}}
        menet = self.utvonalak.get((h, c))
        if menet is None:
            return {"isError": True, "content": [{"type": "text", "text": "NO_ROUTE_FOUND"}],
                    "structuredContent": {"error": {"code": "NO_ROUTE_FOUND",
                                                    "message": "Leg 1: No route found between requested locations."}}}
        sor = menet.get(nap, menet.get("*", []))
        return {"structuredContent": {"legs": [{
            "departurePort": {"name": h.upper(), "code": h[:3].upper()},
            "arrivalPort": {"name": c.upper(), "code": c[:3].upper()}, "departureDate": nap,
            "options": [_opcio(h, c, nap, i, e, centek=(ct, ct + 500), masnap=e < i) for i, e, ct in sor]}]}}

    def keresesek(self):
        return [json.loads(a)["legs"][0] for e, a in self.hivasok if e == "search_ferry_trips"]


@pytest.fixture
def ferry(monkeypatch):
    """A komp tárai üresen, az árfolyam fix (400 Ft/EUR); a hamis Ferryhoppert a teszt adja (`ferry(utvonalak)`)."""
    monkeypatch.setattr(U, "_KOMP_TAR", {})
    monkeypatch.setattr(U, "_FH_KIKOTOK", {})
    monkeypatch.setattr(U, "_KOMP_SOR", {})

    async def arf(penznemek=("EUR",)):
        return {"HUF": 1.0, "EUR": 400.0, "_datum": "2027-01-04", "_forras": "MNB"}
    monkeypatch.setattr(U, "arfolyamok", arf)

    def telepit(utvonalak, **kw):
        f = HamisFerry(utvonalak, **kw)
        monkeypatch.setattr(U, "_mcp_hivas", f)
        return f
    return telepit


# ══ 1. KOMP: A NAP MENETRENDJE ══════════════════════════════════════════════

def test_komp_opciok_ar_menetido_tarsasag_es_ejfel_utani_erkezes():
    leg = {"options": [_opcio("Paros", "Naxos", NAP, "23:35", "00:30", "BLUE WAVE FERRIES", (1750, 1550, 3700), True),
                       _opcio("Paros", "Naxos", NAP, "09:40", "10:05", "SEAJETS", (3780,))]}
    leg["options"][1]["segments"].append(dict(leg["options"][1]["segments"][0],
                                              accommodations=[{"expectedPrice": {"totalPriceInCents": 1000}}]))
    o = U.komp_opciok(leg, 2, {"EUR": 400.0})
    assert [x["indul"] for x in o] == ["09:40", "23:35"]                       # időrendben
    assert o[1]["erkezik"] == "00:30+1" and o[1]["menetido_perc"] == 55 and o[1]["tarsasag"] == "Blue Wave Ferries"
    assert o[1]["ar_fo_eur"] == 15.5 and o[1]["ar_fo_huf"] == 6200 and o[1]["ar_osszes_huf"] == 12_400
    assert o[0]["atszallas"] == 1 and o[0]["ar_fo_eur"] == 47.8                # két szakasz: az áruk összege
    assert o[0]["tarsasag"] == "Seajets" and o[0]["kikoto"] == "Paros → Naxos"
    assert U._komp_cegnev("TP LINE") == "TP Line"


def test_komp_valaszt_a_repulohoz_igazit():
    o = [{"indul": "07:25", "erkezik": "11:35", "ar_fo_eur": 51.0, "menetido_perc": 250},
         {"indul": "09:30", "erkezik": "13:10", "ar_fo_eur": 74.0, "menetido_perc": 220},
         {"indul": "17:30", "erkezik": "23:05", "ar_fo_eur": 51.0, "menetido_perc": 335},
         {"indul": "21:00", "erkezik": "01:10+1", "ar_fo_eur": 30.0, "menetido_perc": 250}]
    v = U.komp_valaszt(o)
    assert v["ajanlott"]["indul"] == "07:25" and v["kiesett"] == 0   # a 21 €-val olcsóbb, de éjjel 01:10-kor érő nem
    # a gép 12:30-kor érkezik: a kikötőig + beszállás 2 óra → 14:30 előtt nem indulhat
    v = U.komp_valaszt(o, utan="12:30")
    assert v["ajanlott"]["indul"] == "21:00" and v["kiesett"] == 2
    # a hazaút gépe 18:00-kor indul: 15:30-ig érkezzen, aznap (a +1-es kiesik)
    v = U.komp_valaszt(o, elott="18:00")
    assert v["ajanlott"]["indul"] == "07:25" and v["leggyorsabb"]["indul"] == "09:30"
    assert U.komp_valaszt(o, utan="20:00", elott="23:00")["ajanlott"] is None


def test_komp_az_ajanlott_indulas_foglalasi_linkkel_a_letszamra(ferry):
    f = ferry({("Athens", "Paros"): {"*": [("07:25", "11:35", 5100), ("17:30", "23:05", 5100), ("09:30", "13:10", 7400)]}})
    k = asyncio.run(U.komp("Athens", "Paros", NAP, 2, utan="12:30"))
    aj = k["ajanlott"]
    assert aj["indul"] == "17:30" and aj["ar_fo_eur"] == 51.0 and aj["ar_osszes_huf"] == 2 * 20_400
    assert aj["foglalas"].startswith("https://www.ferryhopper.com/") and "passengers=2" in aj["foglalas"]
    assert "IDSCode=ATH/PAR/2027-05-20T17:30:00Z/7" in aj["foglalas"] and "id" not in aj
    assert k["indulasok_szama"] == 3 and [x["indul"] for x in k["indulasok"]] == ["07:25", "09:30", "17:30"]
    assert k["kikoto"] == "Athens → Paros" and "hiba" not in k and "Ferryhopper" in k["megjegyzes"]
    # ugyanaz a kérés a tárból jön (a változatok és a körút ugyanazt kérdezi)
    n = len(f.hivasok)
    assert asyncio.run(U.komp("Athens", "Paros", NAP, 2, utan="12:30"))["ajanlott"] == aj and len(f.hivasok) == n


def test_komp_a_csoportnev_helyett_a_kikotovel_probal(ferry):
    """12-10 élő próba: „Hvar” → HVAR (ALL PORTS), 0 indulás; „Hvar town” → 2."""
    f = ferry({("Split", "Hvar town"): {"*": [("09:00", "10:20", 2500), ("15:10", "16:30", 2500)]}}, csoport={"Hvar"},
              kikotok=[{"name": "VIRA PIER (HVAR)", "countryName": "Croatia"}, {"name": "HVAR (ALL PORTS)"}])
    k = asyncio.run(U.komp("Split", "Hvar", "2027-06-10", 2))
    assert k["ajanlott"]["indul"] == "09:00" and k["kereses_nevvel"] == "Split → Hvar town"
    assert U.komp_nevek("Hvar", f.kikotok) == ["Hvar", "Hvar town", "Stari Grad", "Jelsa", "Vira Pier (Hvar)"]


def test_komp_szarazfoldi_parnal_egy_hivas_es_kimondott_hiany(ferry):
    f = ferry({})
    k = asyncio.run(U.komp("Toulouse", "Narbonne", NAP, 2))
    assert "nem ismer kompot" in k["hiba"] and "`vonat`" in k["hiba"] and "ajanlott" not in k
    assert len(f.keresesek()) == 1                                             # nincs újrapróba-vihar


def test_komp_csoportnevre_es_azonos_kikotore_nem_mond_utvonalat(ferry):
    """12-11 élő próba: „Athens → Piraeus” → „CRETE (ALL PORTS) → PIRAEUS”, 0 indulás — ez nem útvonal."""
    ferry({}, csoport={"Valahol"})
    k = asyncio.run(U.komp("Valahol", "Piraeus", NAP, 2))
    assert "kikoto" not in k and "nem ismer kompot" in k["hiba"] and "nem azonosíthatók" in k["hiba"]


def test_komp_aznap_nem_jar_a_szomszed_napokkal(ferry):
    ferry({("Naxos", "Santorini"): {"2027-05-26": [], "2027-05-25": [("13:00", "15:10", 3150)],
                                    "*": [("13:00", "15:10", 3150)]}})
    k = asyncio.run(U.komp("Naxos", "Santorini", "2027-05-26", 2))
    assert "2027-05-26-én nincs kompindulás" in k["hiba"] and [x["nap"] for x in k["mas_nap"]] == ["2027-05-25",
                                                                                                  "2027-05-27"]


def test_komp_a_repulohoz_nem_fero_napot_kimondja(ferry):
    ferry({("Athens", "Paros"): {"*": [("07:25", "11:35", 5100)]}})
    k = asyncio.run(U.komp("Athens", "Paros", NAP, 2, utan="16:20"))
    assert k.get("ajanlott") is None and "egyik sem fér a repülőhöz" in k["hiba"] and "16:20" in k["hiba"]


def test_komp_halozati_hibanal_nem_dob(monkeypatch, ferry):
    async def rossz(*a, **k):
        raise OSError("nincs hálózat")
    monkeypatch.setattr(U, "_mcp_hivas", rossz)
    k = asyncio.run(U.komp("Paros", "Naxos", NAP, 2))
    assert "nem ismer kompot" in k["hiba"] and "nem válaszolt" in k["hiba"]
    assert U._KOMP_TAR == {}                                                   # a hálózati hiba nem kerül tárba


def test_komp_muvelet_a_vegrehajtoban(ferry):
    ferry({("Paros", "Naxos"): {"*": [("11:55", "12:45", 1550)]}})
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "komp", "honnan": "Paros", "hova": "Naxos", "oda": NAP,
                                            "felnott": 2})))
    assert v["muvelet"] == "komp" and v["ajanlott"]["ar_osszes_huf"] == 12_400 and v["as_of"]
    hiba = json.loads(asyncio.run(U.vegrehajt({"muvelet": "komp", "honnan": "Paros"})))
    assert "komp: kell" in hiba["error"]


# ══ 2. A KÖRÚT FÖLDI SZAKASZAI: VONAT VAGY KOMP ═════════════════════════════

def test_foldi_szakaszok_az_elso_es_az_utolso_a_repulohoz_igazodik():
    helyek = [{"hely": "Paros", "checkin": NAP, "checkout": "2027-05-23"},
              {"hely": "Santorini", "checkin": "2027-05-23", "checkout": "2027-05-27"}]
    rep = {"oda": NAP, "vissza": "2027-05-27", "erkezik": "12:30", "vissza_jarat": {"indul": "18:00"}}
    sz = U.foldi_szakaszok(helyek, "Athens", "Athens", rep)
    assert sz == [{"honnan": "Athens", "hova": "Paros", "nap": NAP, "utan": "12:30"},
                  {"honnan": "Paros", "hova": "Santorini", "nap": "2027-05-23"},
                  {"honnan": "Santorini", "hova": "Athens", "nap": "2027-05-27", "elott": "18:00"}]
    # másnap érkező gép: az első szakasz napja nem az érkezésé → nincs óra-kötés; ugyanaz a hely: nincs szakasz
    sz = U.foldi_szakaszok(helyek, "Paros", "Santorini", {**rep, "erkezik": "06:10+1"})
    assert sz == [{"honnan": "Paros", "hova": "Santorini", "nap": "2027-05-23"}]


def test_korut_foldi_komp_ahol_a_kombo_nem_ismeri_es_masik_ahol_mindketto(monkeypatch, ferry):
    ferry({("Athens", "Paros"): {"*": [("07:25", "11:35", 5100), ("17:30", "23:05", 5600)]},
           ("Paros", "Athens"): {"*": [("12:00", "16:00", 5100)]}})

    async def vonat(h, c, n, fo):
        if (h, c) == ("Paros", "Athens"):           # kitalált: itt busz+komp csomag is volna a Kombón
            return {"legolcsobb": "busz", "busz": {"mod": "busz", "ar_osszes_huf": 50_000, "ar_fo_eur": 62.5,
                                                   "menetido_perc": 300, "foglalas": "https://kombo.example"}}
        return {"hiba": "a Kombo nem ismeri"}
    monkeypatch.setattr(U, "vonat", vonat)
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"ATH": "Athens"}.get(iata, ""))
    allomasok = [{"hely": "Paros", "checkin": NAP, "checkout": "2027-05-23"}]
    f = asyncio.run(U.korut_foldi(allomasok, "ATH", "", 2, {"oda": NAP, "erkezik": "12:30"}, U.utazok_norm(2)))
    assert f[0]["mod"] == "komp" and f[0]["indul"] == "17:30" and f[0]["ar_osszes_huf"] == 2 * 22_400
    assert f[0]["tarsasagok"] == ["Kikoto Lines"] and "Ferryhopper" in f[0]["ar_forras"]
    assert f[1]["mod"] == "busz" and f[1]["masik"]["komp"]["ar_osszes_huf"] == 2 * 20_400


def test_korut_foldi_a_hazaut_napjan_ismeretlen_geppel_a_delutani_komp(monkeypatch, ferry):
    ferry({("Naxos", "Athens"): {"*": [("08:00", "12:00", 6000), ("18:00", "22:00", 4000)]}})

    async def vonat(h, c, n, fo):
        return {"hiba": "a Kombo nem ismeri"}
    monkeypatch.setattr(U, "vonat", vonat)
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"ATH": "Athens"}.get(iata, ""))
    allomasok = [{"hely": "Athens", "checkin": NAP, "checkout": "2027-05-22"},
                 {"hely": "Naxos", "checkin": "2027-05-22", "checkout": "2027-05-26"}]
    f = asyncio.run(U.korut_foldi(allomasok, "ATH", "", 2, {"oda": NAP, "vissza": "2027-05-26", "erkezik": "10:00"}))
    haza = f[-1]
    assert (haza["honnan"], haza["hova"], haza["indul"]) == ("Naxos", "Athens", "08:00")   # nem a 22:00-kor beérő
    assert "nem látszik" in haza["figyelem"] and "12:00" in haza["figyelem"]


def test_foldi_szakasz_ismeretlen_erkezesnel_a_gep_indulasa_utan(monkeypatch, ferry):
    """12-11 élő próba: a Ryanair saját árkeresője érkezés nélkül adta a járatot (indul 14:10), és a 07:25-ös komp
    jött hozzá."""
    ferry({("Athens", "Paros"): {"*": [("07:25", "11:35", 5100), ("17:30", "23:05", 5600)]}})

    async def vonat(h, c, n, fo):
        return {"hiba": "a Kombo nem ismeri"}
    monkeypatch.setattr(U, "vonat", vonat)
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"ATH": "Athens"}.get(iata, ""))
    rep = {"oda": NAP, "indul": "14:10", "erkezik": ""}
    assert U.foldi_szakaszok([{"hely": "Paros", "checkin": NAP, "checkout": "2027-05-23"}], "Athens", "", rep)[0] == \
        {"honnan": "Athens", "hova": "Paros", "nap": NAP, "utan": "14:10", "gep_erkezes_ismeretlen": True}
    f = asyncio.run(U.korut_foldi([{"hely": "Paros", "checkin": NAP, "checkout": "2027-05-23"}], "ATH", "", 2, rep))
    assert f[0]["indul"] == "17:30" and "a gép érkezése itt nem látszik" in f[0]["figyelem"]


def test_foldi_beepit_a_kompos_szakasz_a_vegosszegben(monkeypatch):
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"ATH": "Athens"}.get(iata, ""))
    ossz = {"osszesen_huf": 500_000, "nincs_benne": ["földi út: ATH repülőtér → Paros", "földi út: Paros → Naxos",
                                                     "földi út: Naxos → ATH repülőtér", "a kabinbőrönd"]}
    foldi = [{"honnan": "Athens", "hova": "Paros", "mod": "komp", "ar_osszes_huf": 40_800},
             {"honnan": "Paros", "hova": "Naxos", "mod": "komp", "ar_osszes_huf": 12_400},
             {"honnan": "Naxos", "hova": "Athens", "hiba": "aznap nincs kompindulás"}]
    o = U.foldi_beepit(ossz, foldi, "ATH")
    assert o["foldi_ut_huf"] == 53_200 and o["osszesen_foldi_uttal_huf"] == 553_200
    assert o["nincs_benne"] == ["földi út: Naxos → ATH repülőtér", "a kabinbőrönd"]


# ══ 3. PROGRAMOK ═════════════════════════════════════════════════════════════

def _gyg_regi(kartyak):
    """A GetYourGuide régi elrendezése: a kártyák a `__INITIAL_STATE__`-ben."""
    allapot = {"pinia": {"search": {"blocks": [{"activity_card": c} for c in kartyak]}}}
    return f"<html><script>window.__INITIAL_STATE__ = {json.dumps(allapot)};</script></html>"


def _gyg_kartya(i, cim, ert, db, ar, hely="sziget-l1"):
    return {"id": i, "title": cim, "url": f"/{hely}/tura-t{i}/", "review_statistics": {"quantity": db, "rating": ert},
            "price": {"starting_price": ar, "currency": "EUR", "price_category": "individual"},
            "attributes": [{"type": "duration", "label": "4 hours"}],
            "availability": {"message": "Available 5/21/27"}}


def _gyg_uj(kartyak):
    """Az új elrendezés: `data-part` jelölésű kártyák a lapban."""
    t = "".join(f'<a href="/sziget-l1/tura-t{i}/" class="x"><div data-part="container"><div data-part="title">{cim}</div>'
                f'<div data-part="attributes">3 hours • Skip the line</div><div data-part="rating">{ert} ({db})</div>'
                f'<div data-part="price">From €{ar}</div></div></a>' for i, cim, ert, db, ar in kartyak)
    return f"<html><body>{t}</body></html>"


def _civitatis(elemek):
    lista = {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": {
        "@type": "Event", "name": n, "url": u, "aggregateRating": {"ratingValue": r, "reviewCount": db, "bestRating": 10},
        "offers": {"price": ar, "priceCurrency": "EUR"}}} for n, u, r, db, ar in elemek]}
    s = json.dumps(lista, indent=1).replace("}\n", "},\n", 1)           # a lap JSON-ja vesszőt hagy a végén
    return f'<script type="application/ld+json">{s}</script>'


def test_gyg_kartyak_mindket_elrendezesben():
    a = U.gyg_kartyak(_gyg_regi([_gyg_kartya(1, "Sziget: Hajótúra", 4.67, 799, 95)]))
    assert a == [{"nev": "Sziget: Hajótúra", "ertekeles": 4.7, "ertekelesek_szama": 799, "ar_fo_eur": 95.0,
                  "ar_egyseg": "fő", "idotartam": "4 hours", "elerheto": "Available 5/21/27",
                  "link": "https://www.getyourguide.com/sziget-l1/tura-t1/", "forras": "GetYourGuide"}]
    b = U.gyg_kartyak(_gyg_uj([(2, "Főzőtanfolyam &amp; vacsora", "4.9", "1,160", "100")]))
    assert b[0]["nev"] == "Főzőtanfolyam & vacsora" and b[0]["ertekeles"] == 4.9 and b[0]["ertekelesek_szama"] == 1160
    assert b[0]["ar_fo_eur"] == 100.0 and b[0]["idotartam"] == "3 hours" and b[0]["link"].endswith("/tura-t2/")
    assert U.gyg_kartyak("") == [] and U.gyg_kartyak("<html>403</html>") == []


def test_civitatis_kartyak_tizes_skala_es_a_biztositas_kimarad():
    h = _civitatis([("Kikötői séta", "https://www.civitatis.com/en/sziget/seta/", 9.4, 40, 76.06),
                    ("Utasbiztosítás", "https://www.civitatis.com/en/general/travel-insurance/", 8.3, 3575, 10.66)])
    k = U.civitatis_kartyak(h)
    assert k == [{"nev": "Kikötői séta", "ertekeles": 4.7, "ertekelesek_szama": 40, "ar_fo_eur": 76.06,
                  "ar_egyseg": "fő", "link": "https://www.civitatis.com/en/sziget/seta/", "forras": "Civitatis"}]


def test_program_valaszt_sulyozott_ertekeles_es_a_mashonnan_indulo_tura_hatul():
    k = [{"nev": "Hvar: egy értékelés", "ertekeles": 5.0, "ertekelesek_szama": 1, "link": "https://www.getyourguide.com/a/"},
         {"nev": "Hvar: sok értékelés", "ertekeles": 4.8, "ertekelesek_szama": 900,
          "link": "https://www.getyourguide.com/b/"},
         {"nev": "From Split: Hvar & Vis", "ertekeles": 5.0, "ertekelesek_szama": 3000,
          "link": "https://www.getyourguide.com/split-l268/c/"},
         {"nev": "Nincs értékelés", "ertekeles": None, "ertekelesek_szama": 0, "link": "https://x/"}]
    assert [x["nev"] for x in U.program_valaszt(k, 3, "Hvar")] == ["Hvar: sok értékelés", "Hvar: egy értékelés",
                                                                  "From Split: Hvar & Vis"]
    # Korčulára a kereső portói ajánlatot is adott: se a cím, se a link helyszíne nem a hely
    assert not U.program_helyi({"nev": "Porto: Port Lodge Tour", "link": "https://www.getyourguide.com/porto-l153/x/"},
                               "Korcula")
    assert U.program_helyi({"nev": "Korčula: Walking Tour", "link": "https://www.getyourguide.com/x-l1/y/"}, "Korcula")
    assert U.program_helyi({"nev": "Flying Dress Photoshoot", "link": "https://www.getyourguide.com/santorini-l753/y/"},
                           "Santorini")
    assert U.program_helyi({"nev": "From Hvar: Blue Cave", "link": "https://www.getyourguide.com/split-l268/x/"}, "Hvar")
    # 12-11 élő próba: ugyanaz a program más címmel kétszer — a második kimarad
    ket = [{"nev": "Flying Dress Photoshoot with Pickup and Reels", "ertekeles": 5.0, "ertekelesek_szama": 409},
           {"nev": "Santorini Flying Dress with pickup, reels & edited photos", "ertekeles": 5.0,
            "ertekelesek_szama": 142},
           {"nev": "Caldera Sunset Catamaran Cruise", "ertekeles": 4.8, "ertekelesek_szama": 2000}]
    assert [x["nev"].split()[0] for x in U.program_valaszt(ket, 3)] == ["Flying", "Caldera"]
    assert not U.program_helyi({"nev": "Snorkeling", "link": "https://www.civitatis.com/en/tucepi/x/"}, "Korčula")


def test_programok_gyg_es_civitatis_potlas_datummal_letszammal(monkeypatch, ferry):
    kert = []

    async def engine(url):
        kert.append(url)
        return _gyg_regi([_gyg_kartya(1, "Sziget: Hajótúra", 4.7, 800, 95),
                          _gyg_kartya(2, "Sziget: Borkóstoló", 4.9, 150, 60)]), ""

    async def civ(hely):
        return _civitatis([("Naplemente vitorlással", "https://www.civitatis.com/en/sziget/vitorlas/", 9.6, 33, 65.3)])
    monkeypatch.setattr(U, "_engine_html", engine)
    monkeypatch.setattr(U, "_civitatis_html", civ)
    p = asyncio.run(U.programok("Sziget", NAP, "2027-05-22", 2))
    assert kert == ["https://www.getyourguide.com/s/?q=Sziget&date_from=2027-05-20&date_to=2027-05-22&adults=2"]
    # a súlyozott értékelés: 4,9 (150) előbb, mint 4,7 (800); a harmadik a Civitatis pótlása
    assert [x["nev"] for x in p["programok"]] == ["Sziget: Borkóstoló", "Sziget: Hajótúra", "Naplemente vitorlással"]
    hajo = p["programok"][1]
    assert hajo["link"].endswith("/tura-t1/?date_from=2027-05-20&date_to=2027-05-22&adults=2")
    assert hajo["ar_osszes_huf"] == 2 * 95 * 400 and p["forras"] == "GetYourGuide + Civitatis"
    assert "hiba" not in p and "NINCS benne" in p["megjegyzes"]


def test_programok_a_mashonnan_indulo_csak_potlas_es_jelolve(monkeypatch, ferry):
    async def engine(url):
        return _gyg_regi([_gyg_kartya(1, "From Split: Korčula és Hvar hajóval", 4.9, 3000, 120, "split-l268"),
                          _gyg_kartya(2, "Porto: Port Lodge Tour", 4.8, 4589, 32, "porto-l153")]), ""

    async def civ(hely):
        return ""
    monkeypatch.setattr(U, "_engine_html", engine)
    monkeypatch.setattr(U, "_civitatis_html", civ)
    p = asyncio.run(U.programok("Korcula", NAP, "", 2))
    assert [x.get("mashonnan") for x in p["programok"]] == [True] and "`mashonnan`" in p["megjegyzes"]


def test_programok_ha_semmi_nem_jon_kimondott_hiany_a_keresolinkkel(monkeypatch, ferry):
    async def engine(url):
        return "", "Engine-hiba: 403"

    async def civ(hely):
        return ""
    monkeypatch.setattr(U, "_engine_html", engine)
    monkeypatch.setattr(U, "_civitatis_html", civ)
    p = asyncio.run(U.programok("Sziget", NAP, "", 2))
    assert p["programok"] == [] and "Engine-hiba: 403" in p["hiba"] and p["kereses"].startswith("https://www.getyourguide")
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "programok", "hely": "Sziget", "checkin": NAP})))
    assert v["muvelet"] == "programok" and v["hiba"]
    assert "programok: kell" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "programok"})))["error"]


# ══ 4. A KÖRÚT KOMPPAL ÉS PROGRAMOKKAL ═══════════════════════════════════════

GOROG = {("Athens", "Paros"): (5100, "07:25", "11:35"), ("Paros", "Naxos"): (1550, "11:55", "12:45"),
         ("Naxos", "Santorini"): (3150, "13:00", "15:10"), ("Paros", "Santorini"): (4000, "10:00", "13:00"),
         ("Athens", "Naxos"): (5500, "07:25", "12:25"), ("Athens", "Santorini"): (5900, "07:00", "15:00")}


def _gorog_halo(tiltott=()):
    """A Kükládok kitalált menetrendje, mindkét irányban; a `tiltott` (honnan, hova, nap) napokon nincs indulás."""
    ut = {}
    for (a, b), (ct, i, e) in GOROG.items():
        for x, y in ((a, b), (b, a)):
            ut[(x, y)] = {"*": [(i, e, ct), ("17:30", "23:30", ct + 300)]}
    for h, c, nap in tiltott:
        ut[(h, c)][nap] = []
    return ut


def _gorog_hamisok(monkeypatch, ferry, tiltott=()):
    hivas = _hamisok(monkeypatch, erkezik="12:30")
    monkeypatch.setattr(U, "komp", _VALODI_KOMP)        # a valódi komp, a hamis Ferryhopperrel
    f = ferry(_gorog_halo(tiltott))
    monkeypatch.setattr(U, "repter_varos", lambda iata: {"ATH": "Athens", "JTR": "Santorini"}.get(iata, ""))
    monkeypatch.setattr(U, "varos_repter", lambda hely: {"Santorini": "JTR", "Paros": "PAS"}.get(hely, ""))

    async def programok(hely, tol, ig="", felnott=2, db=3):
        hivas.setdefault("programok", []).append((hely, tol, ig, felnott))
        return {"programok": [{"nev": f"{hely}: hajótúra", "ertekeles": 4.8, "ertekelesek_szama": 500,
                               "ar_fo_eur": 90.0, "forras": "GetYourGuide",
                               "link": f"https://www.getyourguide.com/x-t1/?date_from={tol}&date_to={ig}&adults=2"}],
                "kereses": U.programok_link(hely, tol, ig, felnott), "forras": "GetYourGuide"}
    monkeypatch.setattr(U, "programok", programok)
    return hivas, f


_VALODI_KOMP = U.komp


def test_korut_kompos_szakaszokkal_es_allomasonkent_programmal(monkeypatch, memtar, ferry):
    hivas, f = _gorog_hamisok(monkeypatch, ferry)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "korut", "hova": "ATH", "oda": NAP, "vissza": "2027-05-29",
                                            "szakaszok": "Paros:3, Naxos:3, Santorini", "felnott": 2})))
    kompok = [x for x in v["foldi_ut"] if x.get("mod") == "komp"]
    assert [(x["honnan"], x["hova"], x["nap"]) for x in kompok] == [
        ("Athens", "Paros", NAP), ("Paros", "Naxos", "2027-05-23"), ("Naxos", "Santorini", "2027-05-26"),
        ("Santorini", "Athens", "2027-05-29")]
    assert kompok[0]["indul"] == "17:30"                 # a gép 12:30-kor érkezik: a reggeli komp kiesik
    # oda-vissza jegynél a hazaút gépének órája nem látszik: az utolsó komp mellé figyelmeztetés
    assert "nem látszik" in kompok[-1]["figyelem"] and "figyelem" not in kompok[0]
    assert v["foldi_ut_huf"] == sum(x["ar_osszes_huf"] for x in kompok)
    assert v["osszesen_foldi_uttal_huf"] == v["osszesen_huf"] + v["foldi_ut_huf"]
    assert not [x for x in v["nincs_benne"] if x.startswith("földi út")]
    assert [a["programok"][0]["nev"] for a in v["allomasok"]] == ["Paros: hajótúra", "Naxos: hajótúra",
                                                                  "Santorini: hajótúra"]
    assert v["allomasok"][0]["programok_link"].endswith("date_from=2027-05-20&date_to=2027-05-22&adults=2")
    assert hivas["programok"][1] == ("Naxos", "2027-05-23", "2027-05-25", 2)
    assert "KOMPJÁRA" in v["megjegyzes"] and "`programok`" in v["megjegyzes"]


# ══ 5. VÁLTOZATOK ════════════════════════════════════════════════════════════

def test_valtozat_helyek_es_beosztas():
    assert U.valtozat_helyek("Paros, Naxos:4, Santorini") == [("Paros", None), ("Naxos", 4), ("Santorini", None)]
    for rossz in ("Paros", "Paros, Paros", "A, B, C, D, E, F", "A:0, B"):
        with pytest.raises(ValueError):
            U.valtozat_helyek(rossz)
    assert U.ej_beosztas([None, 4, None], 9) == [3, 4, 2] and U.ej_beosztas([None] * 3, 10, False) == [3, 3, 4]
    with pytest.raises(ValueError):
        U.ej_beosztas([None, 8, None], 9)
    assert U._szomszed_beosztasok([3, 3, 3], [False, True, False]) == [[2, 3, 4], [4, 3, 2]]


def test_sorrend_pont_a_komp_ara_es_ideje_egyenlonel_a_megadott_sorrend():
    lab = {("Athens", "Paros"): {"ar_fo_eur": 51, "menetido_perc": 240}, ("Paros", "Naxos"): {"ar_fo_eur": 15,
                                                                                              "menetido_perc": 60},
           ("Naxos", "Athens"): {"ar_fo_eur": 55, "menetido_perc": 300}, ("Athens", "Naxos"): {"ar_fo_eur": 55,
                                                                                            "menetido_perc": 300},
           ("Naxos", "Paros"): {"ar_fo_eur": 15, "menetido_perc": 60}, ("Paros", "Athens"): {"ar_fo_eur": 51,
                                                                                          "menetido_perc": 240}}
    assert U.sorrend_pont(("Paros", "Naxos"), lab, "Athens", "Athens") == (51 + 32 + 15 + 8 + 55 + 40, 0)
    assert U.sorrend_pont(("Paros", "Kos"), lab, "Athens", "Athens")[1] == 2       # komp nélkül: büntetés
    s = U.valtozat_sorrendek(["Paros", "Naxos"], lab, "Athens", "Athens")
    assert [x[0] for x in s] == [("Paros", "Naxos"), ("Naxos", "Paros")]


def test_valtozatok_ket_harom_sorrend_vegosszeggel_kozos_repulovel(monkeypatch, memtar, ferry):
    hivas, f = _gorog_hamisok(monkeypatch, ferry)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP,
                                            "vissza": "2027-05-29", "szakaszok": "Paros, Naxos, Santorini",
                                            "felnott": 2})))
    assert len(hivas["repulo"]) == 1                     # a repülő egyszer, közösen
    vs = v["valtozatok"]
    assert [x["jel"] for x in vs] == ["A", "B", "C"] and v["ajanlott_valtozat"] == "A"
    sorrendek = {x["szakaszok"] for x in vs}
    assert {"Paros:3, Naxos:3, Santorini:3", "Santorini:3, Naxos:3, Paros:3"} <= sorrendek
    assert any("több éjszaka" in x["miert"] for x in vs)
    osszegek = [x["osszesen_foldi_uttal_huf"] for x in vs]
    assert osszegek == sorted(osszegek) and all(x["kompok"] == 4 and x["komp_huf"] for x in vs)
    for x in vs:
        assert x["osszesen_foldi_uttal_huf"] == x["osszesen_huf"] + x["foldi_ut_huf"]
        assert all(f["mod"] == "komp" and f["foglalas"].startswith("https://") for f in x["foldi_ut"])
        assert all(a["programok"] and a["ajanlott"]["szallas"] for a in x["allomasok"])
    # a programok helyenként egyszer, a változat napjaira írt linkkel
    assert sorted(h for h, *_ in hivas["programok"]) == ["Naxos", "Paros", "Santorini"]
    b = next(x for x in vs if x["szakaszok"].startswith("Santorini"))
    assert b["allomasok"][0]["programok"][0]["link"].endswith("date_from=2027-05-20&date_to=2027-05-22&adults=2")
    assert b["allomasok"][2]["programok_link"].endswith("date_from=2027-05-26&date_to=2027-05-28&adults=2")
    # a komp-háló és a tipp (az ajánlott változat utolsó helyének repülőtere van), a kabin-link; az ügynök a tömör
    # változatot kapja
    assert any(x["honnan"] == "Paros" and x["hova"] == "Naxos" for x in v["komp_halo"])
    utolso = vs[0]["szakaszok"].split(", ")[-1].split(":")[0]
    assert {"Santorini": "JTR", "Paros": "PAS"}[utolso] in v["tippek"][0] and v["kabin_link"].endswith("ut=1")
    assert "szintek" in vs[0]["allomasok"][0] and "szintek" not in vs[1]["allomasok"][0]
    teljes = U.ut_egy(1)
    assert teljes["muvelet"] == "valtozatok" and teljes["valtozatok"][0]["korut"]["allomasok"][0]["szintek"]
    assert U.ut_lista()[0]["legolcsobb_huf"] == osszegek[0]


def test_valtozatok_ha_a_komp_aznap_nem_jar_egy_ejszakat_attesz(monkeypatch, memtar, ferry):
    _gorog_hamisok(monkeypatch, ferry, tiltott=[("Naxos", "Santorini", "2027-05-26")])
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP,
                                            "vissza": "2027-05-29", "szakaszok": "Paros, Naxos, Santorini",
                                            "felnott": 2})))
    elore = [x for x in v["valtozatok"] if x["szakaszok"].startswith("Paros")]
    assert elore and all("nem_jar" not in x for x in elore)
    for x in elore:
        nx = next(f for f in x["foldi_ut"] if (f["honnan"], f["hova"]) == ("Naxos", "Santorini"))
        assert nx["nap"] != "2027-05-26" and nx["mod"] == "komp"
    assert any("egy éjszaka áttéve" in x["miert"] and "2027-05-26" in x["miert"] for x in elore)


def test_valtozatok_kesoi_gepnel_az_elso_ejszaka_a_kikotonel(monkeypatch, memtar, ferry):
    """12-11 élő próba: a gép 17:10-kor ért Athénba, aznap egyik komp sem volt elérhető — a változat ne számoljon
    elérhetetlen szigeti éjszakával."""
    hivas, f = _gorog_hamisok(monkeypatch, ferry)
    monkeypatch.setattr(U, "repulo", _kesoi_repulo(hivas))
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP,
                                            "vissza": "2027-05-29", "szakaszok": "Paros, Naxos, Santorini",
                                            "felnott": 2})))
    for x in v["valtozatok"]:
        assert x["elo_ej"] == "Athens" and x["szakaszok"].startswith("Athens:1, ")
        assert sum(int(t.split(":")[1]) for t in x["szakaszok"].split(", ")) == 9
        assert "az első éjszaka Athens" in x["miert"] and "17:10" in x["miert"]
        elso = x["foldi_ut"][0]
        assert elso["honnan"] == "Athens" and elso["nap"] == "2027-05-21" and elso["mod"] == "komp"
        assert [a["hely"] for a in x["allomasok"]][0] == "Athens" and not x["allomasok"][0]["programok"]
    assert ("Athens", NAP, "2027-05-21", 2) in hivas["szallasok"]
    assert sorted(h for h, *_ in hivas["programok"]) == ["Naxos", "Paros", "Santorini"]


def _kesoi_repulo(hivas):
    async def repulo(honnan, hova, oda, vissza="", felnott=1):
        hivas["repulo"].append((honnan, hova, oda, vissza, felnott))
        j = {"ar_fo_huf": 40_000, "indul": "14:10", "erkezik": "17:10", "honnan": "BUD", "hova": hova,
             "atszallas": 0, "menetido": "2 óra", "legitarsasag": "Kitalált Air"}
        return {"legolcsobb": j, "repterenkent": [{"honnan": "BUD", "forras": "https://gf/" + hova, "jaratok": [j]}]}
    return repulo


def test_valtozatok_hibas_bemenet_halozat_nelkul(monkeypatch):
    async def tilos(*a, **k):
        raise AssertionError("hálózat")
    monkeypatch.setattr(U, "repulo", tilos)
    monkeypatch.setattr(U, "_mcp_hivas", tilos)
    e = json.loads(asyncio.run(U.vegrehajt({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP})))
    assert "valtozatok: kell" in e["error"]
    e = json.loads(asyncio.run(U.vegrehajt({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP, "vissza": "2027-05-22",
                                            "szakaszok": "Paros, Naxos, Santorini"})))
    assert "hibás paraméter" in e["error"] and "nem fér bele" in e["error"]


# ══ 6. AZ ÜGYNÖK, A FELDWEBEL ÉS A KABIN ════════════════════════════════════

def test_a_leirasban_a_szabalyban_es_az_ugynokben():
    import feladat_ugynok as F
    d = U.UTAZAS_DEF["function"]
    assert {"valtozatok", "komp", "programok"} <= set(d["parameters"]["properties"]["muvelet"]["enum"])
    assert "muvelet=valtozatok" in d["description"] and "muvelet=komp" in d["description"]
    assert "muvelet=programok" in d["description"] and "SZIGETRŐL SZIGETRE" in d["description"]
    assert "valtozatok" in F.UTAZAS_UGYNOK_MUVELETEK and "VÁLTOZATOKNÁL" in F.UTAZAS_FELADAT
    assert "`utazas` valtozatok" in F.SZABALYOK and "KOMP" in F.SZABALYOK


def test_a_valtozatok_ugynok_neve_a_helyekbol(get_db, monkeypatch):
    import feladat_ugynok as F
    monkeypatch.setattr(F, "hatterben", lambda rid, **kw: {"indult": True})
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.pelda.hu")
    out = F.utazas_ugynok_indit({"muvelet": "valtozatok", "hova": "ATH", "oda": NAP, "vissza": "2027-05-29",
                                 "szakaszok": "Paros, Naxos, Santorini"}, get_db=get_db, ki="feldwebel")
    assert out["ok"] and out["ugynok"]["nev"] == "Utazás – Paros, Naxos, Santorini (máj. 20.)"
    assert "a változatok 5–9 perc" in out["uzenet"]


@pytest.mark.parametrize("uzenet", ["Island hopping a Kükládokon májusban: Paros, Naxos, Santorini, 9 éjszaka",
                                    "Szigetről szigetre Horvátországban: Split, Hvar, Korčula",
                                    "Komppal Hvarra, és milyen programok vannak ott?"])
def test_a_feldwebel_felismeri_az_island_hoppingot(uzenet):
    from feldwebel import eszkoz_ut
    norm = "".join(c for c in unicodedata.normalize("NFKD", uzenet.lower()) if not unicodedata.combining(c))
    assert re.search(eszkoz_ut.KATEGORIAK["web_melyebb"]["minta"], norm)


def test_a_kabin_mutatja_a_kompot_a_programokat_es_a_valtozatokat():
    js = (Path(__file__).parent.parent / "static" / "app" / "utazas.js").read_text(encoding="utf-8")
    assert "if (r?.muvelet === 'valtozatok') { valtozatokRajzol(r); return; }" in js
    assert "function valtozatokRajzol(r, i = 0)" in js and "function foldiKartya(f)" in js
    assert "a.programok" in js and "r.foldi_ut" in js and "⛴" in js
