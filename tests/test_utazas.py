"""UTAZÁS (12-01): repülőjegy, szállás és csomagút ára nemzetközi forrásból, minden ügynöknek.

A Kommandant (12-01), a #30-as Utazás-összevető hurghadai próbája után: „Ráadásul csak magyar forrásokat vetett
össze. NAMOST!” — „Nem csak Wizz van ugye, hanem Ryan, meg az összes többi” — „ja és hotelek, booking, airbnb,
trivago stb” — „UGYE minden agent meg tudja nyitni? ne csak feldwebel?”. Az elemzők VALÓDI, 12-01-én betöltött
lapokon (tests/adat/utazas/): Google Flights BUD–HRG (ápr. 9., átszállásos; ápr. 20., közvetlen Wizz), Booking (The
Grand Resort, ápr. 9–16., 2 fő), Invia (a szálloda lapja: „-tól” ár, havi trend, dátumos ajánlat)."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import utazas as U
from tests.test_ui_kabin import db  # noqa: F401 — pytest-fixture

ADAT = Path(__file__).parent / "adat" / "utazas"


def _olvas(nev: str) -> str:
    return (ADAT / nev).read_text(encoding="utf-8")


#: 12-07: a Google Flights előbb az Echolot Engine-en megy — a tesztekben alapból NEM (az élő motort ne hívja egy teszt
#: sem); az Engine-utat vizsgáló tesztek a valódi függvényt kapják vissza
_VALODI_GF_ENGINE = U._gf_engine


@pytest.fixture(autouse=True)
def _nincs_elo_engine(monkeypatch):
    async def ures(url):
        return ""
    monkeypatch.setattr(U, "_gf_engine", ures)


# ══ 1. ELEMZŐK, VALÓDI LAPOKON ══════════════════════════════════════════

def test_google_flights_atszallasos_jaratok_ar_szerint():
    e = U.jaratok_elemez(_olvas("gflights_bud_hrg_0409.txt"))
    assert e["legolcsobb_akar_huf"] == 209_397 and e["oda_vissza"]
    j = e["jaratok"]
    assert len(j) == 10 and [x["ar_fo_huf"] for x in j] == sorted(x["ar_fo_huf"] for x in j)
    assert j[0] == {"ar_fo_huf": 209_397, "indul": "15:40", "erkezik": "21:10", "honnan": "BUD", "hova": "HRG",
                    "atszallas": 1, "via": ["CAI"], "menetido": "5 óra 30 perc", "legitarsasag": "EgyptAir",
                    "kezipoggyasz_nincs_benne": False}
    ketto = next(x for x in j if x["atszallas"] == 2 and x["via"] == ["FRA", "ZRH"])
    assert ketto["legitarsasag"] == "Lufthansa, Edelweiss Air" and ketto["erkezik"] == "2:30+1"
    assert next(x for x in j if x["via"] == ["ZRH"])["legitarsasag"] == "SWISS, Edelweiss Air"   # „Üzemeltető:” nélkül


def test_google_flights_kozvetlen_jarat_es_a_kezipoggyasz_megjegyzes():
    e = U.jaratok_elemez(_olvas("gflights_kozvetlen_0420.txt"))
    wizz = e["jaratok"][0]
    assert wizz["legitarsasag"] == "Wizz Air" and wizz["atszallas"] == 0 and wizz["via"] == []
    assert wizz["ar_fo_huf"] == 139_680 and wizz["menetido"] == "3 óra 50 perc"
    assert wizz["kezipoggyasz_nincs_benne"] is True              # a fedélzeti bőrönd külön díj
    assert [x["atszallas"] for x in e["jaratok"]] == [0, 1, 2]


def test_booking_szobank_vegosszeg_ellatas_lemondas():
    t = U.szobak_elemez(_olvas("booking_grand_resort_0409.md"))
    assert t[0] == {"szoba": "Deluxe szoba", "max_fo": 2, "osszesen_huf": 318_600, "ellatas": "All-inclusive",
                    "lemondas": "vissza nem térítendő"}
    assert t[1]["osszesen_huf"] == 354_000 and t[1]["lemondas"].startswith("ingyenes 2027. április 6.")
    assert {x["szoba"] for x in t} == {"Deluxe szoba", "Junior lakosztály", "Családi szoba"}


def test_invia_tol_ar_havi_trend_es_datumos_ajanlat():
    e = U.csomag_elemez(_olvas("invia_grand_resort.md"))
    assert e["tol_ar_fo"] == 168_195 and e["penznem"] == "HUF"
    assert e["havi_trend_fo_huf"]["ápr"] == 223_091 and e["havi_trend_fo_huf"]["dec"] == 160_720
    a = e["ajanlatok"][0]
    assert (a["tol"], a["ig"], a["nap"], a["ar_fo"]) == ("2027-06-16", "2027-06-23", 8, 267_469)
    assert a["ellatas"] == "All inclusive" and a["indulas"] == "Budapest"


def test_ismeretlen_iroda_lapjarol_az_arak_penznemmel():
    e = U.csomag_elemez("Zájezd Egypt 24 990 Kč za osobu, letenka 9 990 Kč")
    assert e["arak_a_lapon"][:2] == [{"ar": 24_990, "penznem": "CZK"}, {"ar": 9_990, "penznem": "CZK"}]


def test_cimek_datummal_letszammal_forintban():
    g = U.gflights_url("VIE", "HRG", "2027-04-09", "2027-04-16")
    assert "Flights%20to%20HRG%20from%20VIE%20on%202027-04-09%20through%202027-04-16" in g and "curr=HUF" in g
    assert "one%20way" in U.gflights_url("BUD", "HRG", "2027-04-09")
    b = U.booking_url("https://www.booking.com/hotel/eg/the-grand-resort-hurghada.hu.html?aid=1&checkin=x",
                      "2027-04-09", "2027-04-16", 2)
    assert b == ("https://www.booking.com/hotel/eg/the-grand-resort-hurghada.hu.html?checkin=2027-04-09&checkout="
                 "2027-04-16&group_adults=2&group_children=0&no_rooms=1&selected_currency=HUF")


# ══ 2. AZ ESZKÖZ ═════════════════════════════════════════════════════════

def test_repulo_tobb_repterrel_es_ryanairrel(monkeypatch):
    lapok = {"BUD": _olvas("gflights_kozvetlen_0420.txt"), "VIE": "nincs járat ezen a napon"}

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        return next(v for k, v in lapok.items() if f"from%20{k}" in url), ""

    async def ryan(honnan, hova, oda, vissza=""):
        return ({"legitarsasag": "Ryanair (saját árkereső)", "ar_fo_huf": 99_000, "oda": {"indul": "06:00"},
                 "vissza": {"indul": "21:00"}, "forras": "https://www.ryanair.com/x"} if honnan == "VIE" else None)
    monkeypatch.setattr(U, "_render", render)
    monkeypatch.setattr(U, "ryanair", ryan)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "repulo", "honnan": "BUD,VIE", "hova": "HRG",
                                            "oda": "2027-04-20", "vissza": "2027-04-27", "felnott": 2})))
    assert v["legolcsobb"]["legitarsasag"] == "Ryanair (saját árkereső)" and v["legolcsobb"]["honnan"] == "VIE"
    assert v["repterenkent"][0]["jaratok"][0]["legitarsasag"] == "Wizz Air"
    assert v["repterenkent"][0]["jaratok"][0]["ar_osszes_huf"] == 279_360
    bud, vie = v["repterenkent"]
    assert bud["honnan"] == "BUD" and bud["talalat"] == 3 and "hiba" not in bud
    # 12-01: a Ryanair saját ára a járatok közé kerül (a VIE-lapon a Google nem adott járatot, a Ryanair igen)
    assert vie["talalat"] == 1 and vie["jaratok"][0]["legitarsasag"] == "Ryanair (saját árkereső)"
    assert vie["jaratok"][0]["ar_osszes_huf"] == 198_000 and "hiba" not in vie


def test_hibas_parameter_kimondva_nem_dob():
    assert "kell `hova`" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "repulo", "oda": "2027-04-09"})))["error"]
    assert "hibás paraméter" in json.loads(asyncio.run(U.vegrehajt(
        {"muvelet": "repulo", "hova": "HRG", "oda": "április 9"})))["error"]
    assert "ismeretlen muvelet" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "taxi"})))["error"]


# ══ 2b. FÖLDRAJZI ARBITRÁZS ══════════════════════════════════════════════

def test_arbitrazs_szallas_piaconkent_a_legolcsobb_elado_es_a_megtakaritas(monkeypatch):
    """A Kommandant (12-01): „De építsük csak be a földrajzi arbitrázs metódust!” — a 12-01-én mért piaci árakkal."""
    arak = {"HU": [("Stayforlong", "279\u00a0650\u00a0Ft"), ("lastminute.com", "281\u00a0034\u00a0Ft")],
            "DE": [("CHECK24", "397.437\u00a0Ft"), ("sembo", "362.958\u00a0Ft")],
            "IN": [("lastminute.com", "Ft\u00a02,81,216")], "CZ": [("Stayforlong", "279\u00a0646\u00a0Ft")], "US": []}
    kapott = []

    async def trivago(args):
        kapott.append(args)
        deals = [{"advertiser": e, "price_per_stay": a, "price_attributes": [{"id": "allInclusive", "name": "All-inclusive"}]}
                 for e, a in arak[args["country"]]]
        return {"accommodations": [{"accommodation_name": "The Grand Resort", "deals": deals}] if deals else []}
    monkeypatch.setattr(U, "_trivago", trivago)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "arbitrazs", "tipus": "szallas", "nev": "The Grand Resort",
                                            "checkin": "2027-04-09", "checkout": "2027-04-16", "felnott": 2,
                                            "piacok": "HU,DE,IN,CZ,US,XX"})))
    # 12-01 este: bármely ország piaca kérhető (MA, PK, PE…); a nem létező (XX) kimondott hibát ad, nem csendben esik ki
    assert [p["piac"] for p in v["piacok"]] == ["CZ", "HU", "IN", "DE", "US", "XX"]
    assert "hiba" in v["piacok"][-1] and "hiba" in v["piacok"][-2]
    assert v["legolcsobb_piac"] == "CZ" and v["megtakaritas_a_magyar_piachoz_huf"] == 4
    de = next(p for p in v["piacok"] if p["piac"] == "DE")
    assert de["legolcsobb"]["elado"] == "sembo" and de["elteres_a_magyar_piactol_huf"] == 362_958 - 279_650
    assert next(p for p in v["piacok"] if p["piac"] == "IN")["legolcsobb"]["ar_huf"] == 281_216   # indiai számírás
    assert "nincs ajánlat" in v["piacok"][-2]["hiba"]
    assert {(a["country"], a["language"], a["currency"]) for a in kapott} >= {("HU", "HU_HU", "HUF"),
                                                                              ("DE", "DE_DE", "HUF")}


def test_arbitrazs_repulo_piaconkent_gl_parameterrel(monkeypatch):
    urlek = []

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        urlek.append(url)
        return _olvas("gflights_kozvetlen_0420.txt"), ""
    monkeypatch.setattr(U, "_render", render)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "arbitrazs", "tipus": "repulo", "honnan": "BUD", "hova": "HRG",
                                            "oda": "2027-04-20", "vissza": "2027-04-27", "piacok": "HU,DE"})))
    assert sorted(u[-6:] for u in urlek) == ["&gl=DE", "&gl=HU"]
    assert v["legolcsobb_piac"] in ("HU", "DE") and v["piacok"][0]["legolcsobb"]["ar_fo_huf"] == 139_680


def test_arbitrazs_hianyzo_parameter():
    assert "kell `nev`" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "arbitrazs", "tipus": "szallas"})))["error"]
    assert "kell `hova`" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "arbitrazs", "tipus": "repulo"})))["error"]


# ══ 3. MINDEN ÜGYNÖK ELÉRI ═══════════════════════════════════════════════

def test_minden_ugynok_eleri():
    """Feldwebel (és a magját öröklő Leutnant, Coordinator), feladat-ügynök, Kimi/DeepSeek/GLM: `utazas`; a Trivago
    a külső MCP-k között (Feldwebel: mind; feladat-ügynök és SF-ügynökök: engedélylistán). A Nachtschicht kivétel:
    a Kommandant leveleiből és naptárából dolgozik, kimenő webút nélkül."""
    import bizalom
    import feladat_ugynok as F
    import kulso_mcp
    import nachtschicht as N
    import server
    from feldwebel import eszkoz_ut, responder
    assert "utazas" in [t["function"]["name"] for t in responder.TOOLS]
    assert {"utazas", "trivago"} <= set(eszkoz_ut.KATEGORIAK["web_melyebb"]["eszkozok"])
    assert "utazas" in F.FELDWEBEL_ENGEDETT and "trivago" in F.KULSO_ENGEDETT
    assert "trivago" in server.SUBAGENT_KULSO
    assert "trivago" in kulso_mcp.SZERVEREK and kulso_mcp.SZERVEREK["trivago"]["kulcs_env"] is None
    assert bizalom.ESZKOZ_OSZTALY.get("trivago") == "olvas" == bizalom.ESZKOZ_OSZTALY.get("utazas") \
        if hasattr(bizalom, "ESZKOZ_OSZTALY") else True
    assert "trivago" not in N.KULSO_ENGEDETT and "utazas" not in N.ENGEDETT


@pytest.mark.parametrize("uzenet", ["Hurghadába mennék áprilisban, mennyi a repjegy?",
                                    "keress szállást Rodoszon", "all inclusive csomagút Egyiptomba",
                                    # 12-07 este: szóban, kulcsszó nélkül (a Kommandant: „szóban is ki tudjuk adni?”)
                                    "Kettesben mennénk el valahova március végétől április végéig, 4-7 éjszakára, "
                                    "Olaszországba vagy Görögországba.",
                                    "Hova menjünk tavasszal a tengerpartra két hétre?",
                                    "elmennénk szabadságra Krétára"])
def test_utazasi_uzenet_eloltolti_a_kategoriat(uzenet):
    import re
    import unicodedata
    from feldwebel import eszkoz_ut
    norm = "".join(c for c in unicodedata.normalize("NFKD", uzenet.lower()) if not unicodedata.combining(c))
    assert re.search(eszkoz_ut.KATEGORIAK["web_melyebb"]["minta"], norm)


# ══ 4. A KABIN UTAZÁS-NÉZETE ═════════════════════════════════════════════
# A Kommandant (12-01): „kéne egy jó kis ui is neki”.

def test_kabin_utazas_vegpont_validal_es_az_eszkozt_hivja(db, monkeypatch):
    import ui_kabin as ui
    from tests.test_ui_kabin import _app, _keres
    kapott = []

    async def vegrehajt(args):
        kapott.append(args)
        return json.dumps({"muvelet": args["muvelet"], "legolcsobb": {"ar_fo_huf": 139_680}})
    monkeypatch.setattr(U, "vegrehajt", vegrehajt)
    app, _ = _app(db)
    r = asyncio.run(_keres(app, "POST", "/api/ui/utazas", json={
        "muvelet": "repulo", "honnan": "BUD,VIE", "hova": "HRG", "oda": "2027-04-20", "vissza": "", "felnott": 2,
        "csempeszett": "x"}))
    assert r.status_code == 200 and r.json()["legolcsobb"]["ar_fo_huf"] == 139_680
    assert kapott == [{"muvelet": "repulo", "honnan": "BUD,VIE", "hova": "HRG", "oda": "2027-04-20", "felnott": 2}]
    assert asyncio.run(_keres(app, "POST", "/api/ui/utazas", json={"muvelet": "foglal"})).status_code == 400
    assert asyncio.run(_keres(app, "POST", "/api/ui/utazas", json={"muvelet": "repulo"}, suti=False)).status_code == 401
    assert ui.FAJLOK.get("utazas.js", "").startswith("text/javascript")


def test_kabin_bekotes_a_kliensben():
    js = (Path(__file__).parent.parent / "static" / "app" / "app.js").read_text(encoding="utf-8")
    modul = (Path(__file__).parent.parent / "static" / "app" / "utazas.js").read_text(encoding="utf-8")
    assert "import { utazasRajzol } from './utazas.js';" in js
    assert "'utazas'" in js and "nezetValt({ tipus: 'utazas' })" in js and "utazasRajzol(S.ref.atirat" in js
    assert "if (v === 'utazas')" in js                                     # a `?nezet=utazas` link
    assert "export function utazasRajzol" in modul and "/api/ui/utazas" in modul
    for muvelet in ("'repulo'", "'szallas'", "'arbitrazs'", "'csomag'"):
        assert muvelet in modul
    css = (Path(__file__).parent.parent / "static" / "app" / "app.css").read_text(encoding="utf-8")
    assert ".ut-urlap" in css and ".ut-arb-sor" in css and "@media (max-width: 640px)" in css


# ══ 12-01 ESTE, BARI-PRÓBA: HIBAOLDAL ÉS „NEM FOGLALHATÓ” ══════════════════

class _HamisServer:
    BRAVE_MCP_ENABLED = True

    def __init__(self, lapok):
        self.lapok, self.hivas = list(lapok), 0

    async def _brave_mcp_call(self, eszkoz, args, timeout=0):
        self.hivas += 1
        return {"text": self.lapok.pop(0), "markdown": ""}


@pytest.fixture
def hamis_server(monkeypatch):
    import sys

    async def nem_var(*_a, **_k):
        return None
    monkeypatch.setattr(U.asyncio, "sleep", nem_var)
    monkeypatch.setattr(U, "_GF_SZUNET", {"ig": 0.0})

    def gyart(lapok):
        srv = _HamisServer(lapok)
        monkeypatch.setitem(sys.modules, "server", srv)
        return srv
    return gyart


def test_google_flights_hibaoldala_ujraprobalt_render(hamis_server):
    """A Google Flights „Hoppá! Hiba történt” lapja nem „nincs járat”: a render újrapróbál, és a jó lapot adja."""
    hibas, jo = _olvas("gflights_hibalap_1201.txt"), _olvas("gflights_kozvetlen_0420.txt")
    assert U.GF_HIBALAP.search(hibas) and not U.GF_HIBALAP.search(jo)
    assert not U.jaratok_elemez(hibas)["jaratok"]
    srv = hamis_server([hibas, jo])
    szoveg, _ = asyncio.run(U._render("https://www.google.com/travel/flights?q=x", hibalap=U.GF_HIBALAP))
    assert srv.hivas == 2 and U.jaratok_elemez(szoveg)["jaratok"]


def test_google_flights_ketszer_hibaoldal_kimondott_hiba(hamis_server):
    hibas = _olvas("gflights_hibalap_1201.txt")
    hamis_server([hibas, hibas])
    with pytest.raises(RuntimeError, match="hibaoldal"):
        asyncio.run(U._render("https://www.google.com/travel/flights?q=x", hibalap=U.GF_HIBALAP))


def test_hibalap_nelkul_a_render_nem_szur(hamis_server):
    srv = hamis_server(["Hoppá! Hiba történt — de ez egy Booking-lap"])
    szoveg, _ = asyncio.run(U._render("https://www.booking.com/x"))
    assert srv.hivas == 1 and "Hoppá" in szoveg


def test_booking_kereso_kartyaja_nem_dont_a_szallodaoldal_igen(monkeypatch):
    """12-01 este: a Booking névkeresőjének kártyáján „a megadott időszakban nem foglalható” állt a Hotel Moderno és a
    The Nicolaus mellett is — a szállodaoldaluk ugyanarra a napra árat adott (183 435 és 229 985 Ft). A kereső csak a
    címet adja; a foglalhatóságot a szállodaoldal dönti el."""
    kereso = _olvas("booking_kereso_nem_foglalhato_1201.md")
    andromeda = "https://www.booking.com/hotel/it/apartment-andromeda-bari.hu.html"
    assert U.nem_foglalhato(kereso, andromeda)            # a kártya ezt mondja…
    hivasok = []

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        hivasok.append(url)
        return "", (kereso if "searchresults" in url else _olvas("booking_nicolaus_0305.md"))
    monkeypatch.setattr(U, "_render", render)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "szallas", "nev": "Apartment Andromeda Bari",
                                            "checkin": "2027-03-05", "checkout": "2027-03-09", "felnott": 2})))
    assert len(hivasok) == 2 and hivasok[1].startswith(andromeda) and "checkin=2027-03-05" in hivasok[1]
    assert v.get("elerheto") is not False and v["legolcsobb"]["osszesen_huf"] > 0     # …a szállodaoldal dönt


def test_booking_ar_kedvezmeny_nelkul_es_a_reggeli_felar():
    """The Nicolaus: csak „Ár HUF 229 985” (nincs „Összesen”/„Jelenlegi ár”), és „Rendkívüli reggeli HUF 5 545-ért”
    felár — nem „reggelivel”. Hotel Moderno: 183 435 Ft „reggelivel az árban” (a Trivago 183 431-et mutatott)."""
    nic = sorted((t for t in U.szobak_elemez(_olvas("booking_nicolaus_0305.md")) if t["max_fo"] >= 2),
                 key=lambda t: t["osszesen_huf"])
    assert (nic[0]["osszesen_huf"], nic[0]["ellatas"]) == (229_985, "reggeli felárért")
    assert any(t["ellatas"] == "reggeli az árban" for t in nic)
    mod = sorted((t for t in U.szobak_elemez(_olvas("booking_moderno_0305.md")) if t["max_fo"] >= 2),
                 key=lambda t: t["osszesen_huf"])
    assert (mod[0]["osszesen_huf"], mod[0]["ellatas"]) == (183_435, "reggeli az árban")
    gr = U.szobak_elemez(_olvas("booking_grand_resort_0409.md"))
    assert gr and all(t["ellatas"] for t in gr) and any(t["ellatas"] == "All-inclusive" for t in gr)


def test_az_ugynok_tudja_hogy_a_trivago_arat_ellenorizni_kell():
    import feladat_ugynok
    assert "gyorsítótár" in U.UTAZAS_DEF["function"]["description"]
    assert "Trivago" in feladat_ugynok.SZABALYOK and "`utazas` szallasok" in feladat_ugynok.SZABALYOK



def test_rugalmas_datum_a_teljes_naptarbol(monkeypatch):
    """Bari-próba (12-01 este): „márciusban vagy áprilisban, 4–7 napra” — a legolcsóbb oda-vissza a teljes
    Ryanair-naptárból, éjszakánként is; a VIE-n nem repülő útvonal kimondott hiány."""
    naptar = {("BUD", "BRI", "2027-03"): {"2027-03-05": 7397, "2027-03-16": 15000, "2027-03-31": 36000},
              ("BRI", "BUD", "2027-03"): {"2027-03-09": 10358, "2027-03-10": 11098, "2027-03-20": 9670},
              ("BRI", "BUD", "2027-04"): {"2027-04-04": 9000}}
    hivott = []

    async def honap(honnan, hova, h):
        hivott.append((honnan, hova, h))
        return {k: {"ar_fo_huf": v, "indul": "18:25"} for k, v in naptar.get((honnan, hova, h[:7]), {}).items()}
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", _gf_hamis({}))
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "rugalmas", "honnan": "BUD,VIE", "hova": "BRI",
                                            "tol": "2027-03-01", "ig": "2027-03-31", "min_ej": 3, "max_ej": 6,
                                            "felnott": 2})))
    leg = v["legjobb"][0]
    assert (leg["oda"], leg["vissza"], leg["ejszaka"], leg["ar_fo_huf"]) == ("2027-03-05", "2027-03-09", 4, 17_755)
    assert leg["oda_nap"] == "P" and leg["vissza_nap"] == "K" and leg["ar_osszes_huf"] == 35_510
    assert v["ejszakankent_legjobb"]["5"]["vissza"] == "2027-03-10"
    assert v["ejszakankent_legjobb"]["4"]["oda"] == "2027-03-05"
    # márc. 31. + 4 éj = ápr. 4.: a visszaút a következő hónap naptárából jön
    assert any(u["oda"] == "2027-03-31" and u["vissza"] == "2027-04-04" for u in v["legjobb"])
    assert ("BRI", "BUD", "2027-04") in hivott and ("BUD", "BRI", "2027-04") not in hivott
    vie = v["repterenkent"][1]
    assert vie["honnan"] == "VIE" and vie["legolcsobb"] is None and "nem repül" in vie["hiba"]


def test_rugalmas_hibas_idoszak_kimondva():
    for a in ({"muvelet": "rugalmas", "hova": "BRI", "tol": "2027-03-01"},
              {"muvelet": "rugalmas", "hova": "BRI", "tol": "2027-03-01", "ig": "2027-07-30"},
              {"muvelet": "rugalmas", "hova": "BRI", "tol": "2027-04-01", "ig": "2027-03-01"}):
        assert "error" in json.loads(asyncio.run(U.vegrehajt(a)))


def test_rugalmas_az_ugynok_szabalyaban_es_a_kabinban():
    import feladat_ugynok
    import ui_kabin
    assert "rugalmas" in U.UTAZAS_DEF["function"]["parameters"]["properties"]["muvelet"]["enum"]
    assert "`utazas` rugalmas" in feladat_ugynok.SZABALYOK
    assert "rugalmas" in ui_kabin.UTAZAS_MUVELETEK and {"tol", "ig", "min_ej", "max_ej"} <= ui_kabin.UTAZAS_MEZOK


# ══ SZÁLLÁSKERESÉS BOOKING-ELLENŐRZÉSSEL (12-01 este) ══════════════════════

@pytest.mark.parametrize("nev,url,ok", [
    ("Apartment Andromeda", "https://www.booking.com/hotel/it/apartment-andromeda-bari.hu.html", True),
    ("Barirooms - Crisanzio Suites", "https://www.booking.com/hotel/it/barirooms-crisanzio-suites.hu.html", True),
    ("Suite Dante 108", "https://www.booking.com/hotel/it/palazzo-calo.hu.html", False),
    ("JR Hotels Oriente Bari", "https://www.booking.com/hotel/it/oriente.hu.html", True),
    ("Hotel Moderno", "https://www.booking.com/hotel/it/residence-moderno.hu.html", True),
    ("Grand Hotel Leon d'Oro", "https://www.booking.com/hotel/it/hotel-boston-bari.hu.html", False),
    ("Don Carlos", "https://www.booking.com/hotel/ar/don-edmundo-bariloche-centro.hu.html", False),
    ("Hi Hotel Bari", "https://www.booking.com/hotel/it/movenpick-hotel-bari.hu.html", False),
    ("Hi Hotel Bari", "https://www.booking.com/hotel/it/hi-hotel-bari.hu.html", True),
    ("The Nicolaus Hotel", "https://www.booking.com/hotel/it/nicolaus-bari.hu.html", True)])
def test_booking_talalat_nev_egyezes(nev, url, ok):
    assert U.nev_egyezik(nev, url, "Bari") is ok


def test_szallasok_trivago_jeloltek_booking_ellenorzessel(monkeypatch):
    """Bari, márc. 5–10.: a Trivago jelöltjei közül a nem foglalható (Andromeda) kiesik, a csak Airbnb-s
    „nem ellenőrizhető”, a foglalható a Booking valódi árával megy előre."""
    sc = json.loads(_olvas("trivago_bari_0305.json"))
    kapott = {}

    async def trivago(args):
        kapott.update(args)
        return sc
    andromeda = _olvas("booking_kereso_nem_foglalhato_1201.md")
    hotel = _olvas("booking_grand_resort_0409.md")

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        if "searchresults" in url:
            if "Andromeda" in url:
                return "", andromeda
            if "Barirooms+Piccinni" in url:
                return "", "[x](https://www.booking.com/hotel/it/barirooms-piccinni.hu.html?aid=1)"
            return "", "[más](https://www.booking.com/hotel/it/valami-mas.hu.html)"
        return "", hotel
    monkeypatch.setattr(U, "_trivago", trivago)
    monkeypatch.setattr(U, "_render", render)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "szallasok", "hely": "Bari", "checkin": "2027-03-05",
                                            "checkout": "2027-03-10", "felnott": 2, "ellenoriz": 6})))
    assert kapott["review_rating"] == {"rating85": True} and kapott["query"] == "Bari"
    assert v["ejszaka"] == 5 and "error" not in v
    jeloltek = v["foglalhato"] + v["nem_ellenorizheto"] + v["kiesett_nem_foglalhato"]
    # csak egy foglalható volt az első 6-ban → a következő körrel folytatta, összesen 12-ig
    assert v["ellenorizve"] == 12 and len(jeloltek) == 12
    assert all(j["ertekeles"] >= 8.5 and j["ertekelesek_szama"] >= 30 for j in jeloltek)
    arak = [j["trivago_ar_huf"] for j in sorted(jeloltek, key=lambda j: j["trivago_ar_huf"])]
    assert arak == sorted(arak) and all(j["kep"].startswith("https://imgcy.trivago.com/") for j in jeloltek)
    assert [j["nev"] for j in v["foglalhato"]] == ["Barirooms Piccinni"]
    assert v["foglalhato"][0]["booking_ellenorzes"]["booking_ar_huf"] > 0
    assert all(j["booking_ellenorzes"]["allapot"] == "nincs_a_bookingon" for j in v["nem_ellenorizheto"])
    assert "NE ajánld" in v["megjegyzes"]


def test_szallasok_ami_a_szallodaoldalon_nem_foglalhato_kiesik(monkeypatch):
    sc = {"accommodations": [{"accommodation_name": "Apartment Andromeda", "review_rating": "9.7",
                              "review_count": "738", "distance": "Bari, 0,1 km", "main_image": "https://imgcy.trivago.com/x",
                              "deals": [{"advertiser": "Booking.com", "price_per_stay": "134 699 Ft",
                                         "deal_url": "https://www.trivago.hu/x", "price_attributes": []}]}]}

    async def trivago(args):
        return sc

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        if "searchresults" in url:
            return "", _olvas("booking_kereso_nem_foglalhato_1201.md")
        return "", "# Apartment Andromeda\nEz a szállás a megadott időszakban nem foglalható az oldalunkon."
    monkeypatch.setattr(U, "_trivago", trivago)
    monkeypatch.setattr(U, "_render", render)
    v = asyncio.run(U.szallasok("Bari", "2027-03-05", "2027-03-10"))
    assert v["foglalhato"] == [] and v["kiesett_nem_foglalhato"][0]["nev"] == "Apartment Andromeda"


def test_szallasok_hibas_parameter():
    assert "error" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "szallasok", "hely": "Bari"})))
    assert "error" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "szallasok", "hely": "Bari", "checkin": "2027-03-10",
                                                          "checkout": "2027-03-05"})))


def test_szallasok_addig_ellenoriz_amig_ket_foglalhato_nincs(monkeypatch):
    """Élő Bari-próba: az 5 legolcsóbb jelölt közül egy sem volt foglalható — a következő körrel folytatja."""
    sc = json.loads(_olvas("trivago_bari_0305.json"))

    async def trivago(args):
        return sc
    hotel = _olvas("booking_grand_resort_0409.md")
    nezett = []

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        if "searchresults" in url:
            nezett.append(url)
            if len(nezett) in (7, 9):         # csak a 2. kör két jelöltje foglalható
                nev = url.split("ss=")[1].split("&")[0].replace("+", " ").lower().replace(" bari", "")
                return "", f"[x](https://www.booking.com/hotel/it/{nev.replace(' ', '-')}.hu.html)"
            return "", "[más](https://www.booking.com/hotel/it/valami-mas.hu.html)"
        return "", hotel
    monkeypatch.setattr(U, "_trivago", trivago)
    monkeypatch.setattr(U, "_render", render)
    v = asyncio.run(U.szallasok("Bari", "2027-03-05", "2027-03-10", ellenoriz=5))
    assert len(nezett) == 10 and v["ellenorizve"] == 10


def test_ryanair_link_datummal_es_letszammal():
    """A Kommandant képernyőképe (12-01): az ügynök Ryanair-linkje „2–7 éjszaka január”-t mutatott — a dátum nélküli
    fare-finder cím. Minden Ryanair-link a pontos dátummal és létszámmal megy."""
    u = U.ryanair_url("BUD", "BRI", "2027-03-05", "2027-03-09", 2)
    assert u.startswith("https://www.ryanair.com/hu/hu/trip/flights/select?")
    for d in ("dateOut=2027-03-05", "dateIn=2027-03-09", "adults=2", "originIata=BUD", "destinationIata=BRI",
              "isReturn=true", "tpStartDate=2027-03-05", "tpEndDate=2027-03-09"):
        assert d in u
    assert "isReturn=false" in U.ryanair_url("BUD", "BRI", "2027-03-05") and "fare-finder" not in u
    import inspect
    assert "fare-finder" not in inspect.getsource(U)


def test_rugalmas_minden_utnak_datumos_foglalasi_linkje_van(monkeypatch):
    async def honap(honnan, hova, h):
        return ({"2027-03-05": {"ar_fo_huf": 7397, "indul": "18:25"}} if honnan == "BUD"
                else {"2027-03-09": {"ar_fo_huf": 10358, "indul": "15:40"}})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", _gf_hamis({}))
    v = asyncio.run(U.rugalmas("BUD", "BRI", "2027-03-01", "2027-03-31", 3, 6, felnott=2))
    f = v["legjobb"][0]["foglalas"]
    assert "dateOut=2027-03-05" in f and "dateIn=2027-03-09" in f and "adults=2" in f


def test_booking_kartya_cime_alapjan_a_regi_slugu_szalloda_is_meglesz():
    """Hi Hotel Bari: a Booking-címe a régi „hilton-garden-inn-bari”, a találati kártya címe „Hi Hotel Bari”."""
    md = _olvas("booking_kereso_hi_hotel_0305.md")
    assert U._legjobb_booking_url("Hi Hotel Bari", md, "Bari").endswith("/hilton-garden-inn-bari.hu.html")
    assert not U.nev_egyezik("Hi Hotel Bari", "https://www.booking.com/hotel/it/hilton-garden-inn-bari.hu.html", "Bari")
    assert U.nev_egyezik("Hi Hotel Bari", "https://www.booking.com/hotel/it/hilton-garden-inn-bari.hu.html", "Bari",
                         cim="Hi Hotel Bari")
    assert U._legjobb_booking_url("Don Carlos", md, "Bari") == ""



def _gf_hamis(arak: dict):
    """Hamis Google Flights-ablak: {(oda, vissza): (ár/fő, légitársaság)} — ami nincs benne, ott nincs járat."""
    hivott = []

    async def gf(honnan, hova, oda, vissza, felnott):
        hivott.append((honnan, oda, vissza))
        x = arak.get((oda, vissza))
        ki = {"honnan": honnan, "oda": oda, "vissza": vissza, "forras": U.gflights_url(honnan, hova, oda, vissza)}
        if not x:
            return {**ki, "hiba": "a Google Flights erre a napra nem adott járatot"}
        j = {"ar_fo_huf": x[0], "legitarsasag": x[1], "atszallas": 0, "ar_osszes_huf": x[0] * felnott}
        return {**ki, "legolcsobb": j, "legolcsobb_kozvetlen": j, "legitarsasagok": [x[1]]}
    gf.hivott = hivott
    return gf


def test_rugalmas_a_legjobb_ablakok_minden_legitarsasaggal(monkeypatch):
    """„A repjegyeket is megtalálja, jól?” — a Ryanair-naptár legjobb ablakai a Google Flightson is; ha ott (pl. a
    Wizz) olcsóbb, az a `legolcsobb_osszesen`."""
    async def honap(honnan, hova, h):
        return ({"2027-03-05": {"ar_fo_huf": 9000, "indul": "18:25"}, "2027-03-12": {"ar_fo_huf": 9500, "indul": "18:25"}}
                if honnan == "BUD" else
                {"2027-03-09": {"ar_fo_huf": 9000, "indul": "15:40"}, "2027-03-16": {"ar_fo_huf": 9500, "indul": "15:40"}})
    gf = _gf_hamis({("2027-03-05", "2027-03-09"): (17_500, "Wizz Air")})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    v = asyncio.run(U.rugalmas("BUD", "BRI", "2027-03-01", "2027-03-31", 4, 4, felnott=2))
    assert gf.hivott[0] == ("BUD", "2027-03-05", "2027-03-09")
    assert len(gf.hivott) <= U.GF_ABLAK + U.GF_SZOMSZED * U.GF_SZOMSZED_KOR
    assert v["legjobb"][0]["ar_fo_huf"] == 18_000
    ml = v["minden_legitarsasag"]
    assert "Ryanair legjobb ablakai" in ml["mod"] and ml["legjobb"]["legolcsobb"]["legitarsasag"] == "Wizz Air"
    assert v["legolcsobb_osszesen"]["adatforras"].startswith("Google Flights")
    assert v["legolcsobb_osszesen"]["oda"] == "2027-03-05" and "google.com/travel" in v["legolcsobb_osszesen"]["forras"]


def test_rugalmas_ahol_a_ryanair_nem_repul_google_flights_mintavetel(monkeypatch):
    """BUD–HRG: a Ryanair nem repül, eddig a rugalmas keresés üres volt — most mintavétel a Google Flightsról."""
    async def honap(honnan, hova, h):
        return {}
    gf = _gf_hamis({("2027-04-07", "2027-04-14"): (131_980, "Wizz Air")})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    v = asyncio.run(U.rugalmas("BUD", "HRG", "2027-04-01", "2027-04-29", 7, 7, felnott=2))
    assert v["legjobb"] == [] and "hiba" not in v and "nem repül" in v["megjegyzes_ryanair"]
    napok = [o for _, o, _ in gf.hivott][:U.GF_ABLAK + 2]
    assert napok[0] == "2027-04-01" and napok[-1] == "2027-04-29"
    import datetime as dt
    assert all(vi == (dt.date.fromisoformat(o) + dt.timedelta(days=7)).isoformat() for _, o, vi in gf.hivott)
    assert "mintavétel" in v["minden_legitarsasag"]["mod"]
    assert v["legolcsobb_osszesen"]["legolcsobb"]["ar_osszes_huf"] == 263_960


def test_rugalmas_ha_minden_ablak_ures_szunet_ujraproba_es_atmeneti_hiba(monkeypatch):
    """12-01 este: Bali után Dubaj és Zanzibár minden ablaka üres lap volt (a Google átmenetileg nem adott
    találatot) — ez NEM „nincs járat”: szünet, újrapróba, és ha az sem, átmeneti hibaként mondja ki."""
    async def honap(honnan, hova, h):
        return {}
    alvas = []

    async def alszik(mp):
        alvas.append(mp)
    gf = _gf_hamis({})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    monkeypatch.setattr(U.asyncio, "sleep", alszik)
    v = asyncio.run(U.rugalmas("BUD", "DXB", "2027-03-01", "2027-04-30", 7, 10))
    assert alvas == [U.GF_HIDEG_VARAKOZAS_S] and len(gf.hivott) == U.GF_ABLAK + 2 + 3
    assert "átmeneti" in v["hiba"] and "NEM azt jelenti" in v["hiba"]


def test_rugalmas_ujraprobara_mar_van_jarat(monkeypatch):
    async def honap(honnan, hova, h):
        return {}
    hivas = []

    async def gf(honnan, hova, oda, vissza, felnott):
        hivas.append(oda)
        ki = {"honnan": honnan, "oda": oda, "vissza": vissza, "forras": "https://gf"}
        if len(hivas) <= U.GF_ABLAK + 2:
            return {**ki, "hiba": "két próbára sem adott járatot"}
        j = {"ar_fo_huf": 155_739, "legitarsasag": "Pegasus", "atszallas": 1, "ar_osszes_huf": 311_478}
        return {**ki, "legolcsobb": j, "legolcsobb_kozvetlen": None, "legitarsasagok": ["Pegasus"]}

    async def alszik(mp):
        return None
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    monkeypatch.setattr(U.asyncio, "sleep", alszik)
    v = asyncio.run(U.rugalmas("BUD", "DXB", "2027-03-01", "2027-04-30", 7, 10, 2))
    assert "hiba" not in v and v["legolcsobb_osszesen"]["legolcsobb"]["legitarsasag"] == "Pegasus"



def test_rugalmas_mintavetel_utan_a_kozvetlen_jarat_napjain_tovabb(monkeypatch):
    """Élő mérés (12-01): a Wizz Hurghadára csütörtökön repül — az ápr. 1-i (csüt.) minta közvetlen járatot adott, a
    köztes minták csak átszállásosat. A 2. kör a többi csütörtököt is megnézi, és ott az olcsóbb."""
    async def honap(honnan, hova, h):
        return {}
    gf = _gf_hamis({("2027-04-01", "2027-04-08"): (93_080, "Wizz Air"), ("2027-04-15", "2027-04-22"): (88_000, "Wizz Air")})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    v = asyncio.run(U.rugalmas("BUD", "HRG", "2027-04-01", "2027-04-29", 7, 7, felnott=2))
    import re
    k2 = int(re.search(r"napjain \(\+(\d+) ablak\)", v["minden_legitarsasag"]["mod"]).group(1))
    masodik = [o for _, o, _ in gf.hivott[U.GF_ABLAK + 2:U.GF_ABLAK + 2 + k2]]   # utána a szomszéd napok jönnek
    import datetime as dt
    assert masodik and all(dt.date.fromisoformat(o).weekday() == 3 for o in masodik)      # csütörtök
    assert "2027-04-15" in masodik and "2027-04-01" not in masodik
    assert v["legolcsobb_osszesen"]["oda"] == "2027-04-15" and "közvetlen járat napjain" in v["minden_legitarsasag"]["mod"]



def test_gf_ablak_ures_lapnal_ujraprobal(monkeypatch):
    """Ugyanaz az ablak egyszer járatot, egyszer üres lapot adott — az üres lap után hosszabb várakozással újra."""
    lapok = ["félig betöltött lap", _olvas("gflights_kozvetlen_0420.txt")]
    varakozasok = []

    async def render(url, varakozas_ms=U.VARAKOZAS_MS, **_kw):
        varakozasok.append(varakozas_ms)
        return lapok.pop(0), ""
    monkeypatch.setattr(U, "_render", render)
    g = asyncio.run(U._gf_ablak("BUD", "HRG", "2027-04-20", "2027-04-27", 2))
    assert g["legolcsobb"]["legitarsasag"] == "Wizz Air" and varakozasok == [U.VARAKOZAS_MS, U.GF_UJRA_VARAKOZAS_MS]
    lapok[:] = ["üres", "üres"]
    g = asyncio.run(U._gf_ablak("BUD", "HRG", "2027-04-20", "2027-04-27", 2))
    assert "két próbára sem" in g["hiba"]


def test_ut_egy_hivasban_repulo_szallas_es_piac_csomagok(monkeypatch):
    """A Kommandant (12-01): „keresse ki kevés és olcsó tokennel a lehető legjobb ajánlatokat … a szállást törököknek
    (vagy akiknek a legolcsóbb) szóló áron”. Egy hívás: a legolcsóbb repülőablak, a foglalható szállások, és a
    legjobbak ára több piacon → csomagok végösszeg szerint."""
    async def rugalmas(honnan, hova, tol, ig, min_ej, max_ej, felnott, mind):
        return {"legjobb": [], "minden_legitarsasag": {"mod": "minta", "ablakok": [
            {"honnan": "BUD", "oda": "2027-03-05", "vissza": "2027-03-09", "forras": "https://gf/1",
             "legolcsobb": {"ar_fo_huf": 20_000, "legitarsasag": "Wizz Air", "atszallas": 0}, "legolcsobb_kozvetlen": None},
            {"honnan": "BUD", "oda": "2027-03-12", "vissza": "2027-03-16", "forras": "https://gf/2",
             "legolcsobb": {"ar_fo_huf": 25_000, "legitarsasag": "Ryanair", "atszallas": 0}}]}}
    kapott = {}

    async def szallasok(hely, ci, co, felnott, min_e, max_ar, ell, szintek=False):
        kapott["szallasok"] = (hely, ci, co)
        alap = {"ertekeles": 9.1, "ertekelesek_szama": 300, "fekves": "0,4 km", "kep": "https://imgcy.trivago.com/k",
                "trivago_elado": "Booking.com", "trivago_feltetelek": [], "trivago_link": "https://trivago/x"}
        return {"foglalhato": [{**alap, "nev": "Hotel A", "trivago_ar_huf": 180_000,
                                "booking_ellenorzes": {"allapot": "foglalhato", "booking_ar_huf": 170_000,
                                                       "booking": "https://booking/a", "ellatas": "reggeli az árban"}}],
                "nem_ellenorizheto": [{**alap, "nev": "Apartman B", "trivago_ar_huf": 120_000, "trivago_elado": "Airbnb",
                                       "booking_ellenorzes": {"allapot": "nincs_a_bookingon"}}],
                "kiesett_nem_foglalhato": []}
    piac_hivas = []

    async def arbitrazs(nev, ci, co, felnott, piacok, trivago_id=None):
        piac_hivas.append((nev, tuple(piacok)))
        olcso = {"Hotel A": ("TR", 140_000), "Apartman B": ("US", 118_000)}[nev]
        return {"piacok": [{"piac": olcso[0], "legolcsobb": {"elado": "Agoda", "ar_huf": olcso[1], "link": "https://t/"}}],
                "megtakaritas_a_magyar_piachoz_huf": 40_000}
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(U, "szallasok", szallasok)
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "ut", "hova": "PAR", "hely": "Paris", "tol": "2027-03-01",
                                            "ig": "2027-04-30", "min_ej": 3, "max_ej": 6, "felnott": 2})))
    assert kapott["szallasok"] == ("Paris", "2027-03-05", "2027-03-09")       # a legolcsóbb repülőablakra
    assert piac_hivas[0][1] == U.SZELES_SZALLAS_PIACOK and len(U.SZELES_SZALLAS_PIACOK) == 20
    assert {"TR", "PK", "MA", "PE", "IN"} <= set(U.SZELES_SZALLAS_PIACOK)
    c1, c2 = v["csomagok"]
    assert c1["szallas"] == "Apartman B" and c1["osszesen_huf"] == 40_000 + 118_000
    assert c2["szallas"] == "Hotel A" and c2["szallas_legjobb_ar"]["piac"] == "TR" and c2["osszesen_huf"] == 180_000
    assert c2["booking_foglalhato"] and c1["repulo"]["legitarsasag"] == "Wizz Air" and c1["kep"]
    assert "adók" in c1["szallas_legjobb_ar"]["figyelem"] and "figyelem" not in c2["szallas_legjobb_ar"]
    assert v["repulo_ablakok"][0]["ar_osszes_huf"] == 40_000 and "MÁS ORSZÁG PIACÁN" in v["megjegyzes"]


def test_ut_hianyzo_parameter_es_varoskod():
    assert "error" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "ut", "hova": "PAR"})))
    assert U.RYANAIR_VAROS["PAR"] == "BVA"
    assert "muvelet=ut" in U.UTAZAS_DEF["function"]["description"]



def test_szallasok_olcso_sav_masodik_lekerdezessel(monkeypatch):
    """Dubaj (12-01): a névkeresés csak 4–5*-okat adott — a második, olcsó sávos lekérdezés (a medián éjszakai ár
    60%-a alatt) a jól értékelt olcsóbbakat is behozza, és ár szerint ők kerülnek előre."""
    def acc(nev, ar):
        return {"accommodation_name": nev, "review_rating": "9.0", "review_count": "500", "distance": "1 km",
                "main_image": "https://imgcy.trivago.com/x",
                "deals": [{"advertiser": "Booking.com", "price_per_stay": f"{ar} Ft", "deal_url": "https://t/"}]}
    hivasok = []

    async def trivago(args):
        hivasok.append(args)
        if "price_range" in args:
            return {"accommodations": [acc("Olcsó Inn", 120_000), acc("Drága Palace", 500_000)]}
        return {"accommodations": [acc("Drága Palace", 500_000), acc("Közép Hotel", 400_000), acc("Luxus", 600_000)]}

    async def ellenoriz(nev, hely, ci, co, felnott):
        return {"allapot": "nincs_a_bookingon"}
    monkeypatch.setattr(U, "_trivago", trivago)
    monkeypatch.setattr(U, "booking_ellenoriz", ellenoriz)
    v = asyncio.run(U.szallasok("Dubai", "2027-03-02", "2027-03-10", 2, ellenoriz=2))
    assert hivasok[1]["price_range"] == {"budgetType": "PRICE_PER_NIGHT", "maxPrice": int(500_000 / 8 * 0.6)}
    nevek = [j["nev"] for j in v["nem_ellenorizheto"] + v["tovabbi_jeloltek"]]
    assert nevek[0] == "Olcsó Inn" and nevek.count("Drága Palace") == 1


# ══ 12-07, FABER #31: A GOOGLE A SZERVERÜNK IP-JÉT BLOKKOLJA ═══════════════
# Élőben (12-07 07:33 UTC): BUD–HRG ápr. 10–17. → „a forrás a hibaoldalát adta (kétszer próbálva)”; ugyanaz a lap a
# renderelőből (Helyszín: Hollandia) bármilyen dátummal „Hoppá! Hiba történt”, stealth-módban pedig a /sorry/ lap:
# „Our systems have detected unusual traffic from your computer network” (IP 152.55.184.96, Railway).

SORRY_LAP = ("About this page Our systems have detected unusual traffic from your computer network. This page checks "
             "to see if it's really you sending the requests, and not a robot. IP address: 152.55.184.96")


def test_a_google_blokk_lapja_is_hibaoldal():
    assert U.GF_HIBALAP.search(SORRY_LAP) and U.GF_HIBALAP.search("… Nincs találat. Hoppá! Hiba történt. Újratöltés")


def test_ket_hibaoldal_utan_a_google_flights_szunetel_es_nem_kopogtat(hamis_server):
    hibas = _olvas("gflights_hibalap_1201.txt")
    srv = hamis_server([hibas, SORRY_LAP])
    with pytest.raises(RuntimeError, match="hibaoldal.*saját böngésződben"):
        asyncio.run(U._render("https://www.google.com/travel/flights?q=x", hibalap=U.GF_HIBALAP))
    assert srv.hivas == 2 and U.gf_szunetel() > 14 * 60
    with pytest.raises(RuntimeError, match="nem kérdezem újra"):        # a szünetben a böngészőt nem is hívja
        asyncio.run(U._render("https://www.google.com/travel/flights?q=y", hibalap=U.GF_HIBALAP))
    assert srv.hivas == 2
    srv.lapok = ["Booking-lap"]                                           # más forrás a szünetben is megy
    assert asyncio.run(U._render("https://www.booking.com/x"))[0] == "Booking-lap"


def test_a_blokk_a_repulo_valaszban_kimondva_a_ryanair_megy(hamis_server, monkeypatch):
    hamis_server([SORRY_LAP] * 4)

    async def ryan(h, hova, oda, vissza=""):
        return {"legitarsasag": "Ryanair (saját árkereső)", "oda": {"ar_fo_huf": 20000, "indul": "06:10", "nap": oda},
                "vissza": {"ar_fo_huf": 21000, "indul": "21:40", "nap": vissza}, "ar_fo_huf": 41000,
                "forras": "https://www.ryanair.com/x"}
    monkeypatch.setattr(U, "ryanair", ryan)
    d = asyncio.run(U.repulo("BUD", "BRI", "2027-03-05", "2027-03-09"))
    assert d["legolcsobb"]["ar_fo_huf"] == 41000                          # a Ryanair ára megvan
    g = d["google_flights"]
    assert g["allapot"] == "blokkolva" and g["nyisd_meg_magad"][0].startswith("https://www.google.com/travel/flights")


def test_a_blokk_a_hopsz_szerint_kulvilag():
    import hopsz
    lel = hopsz.eszkoz_itelet("utazas", f"RuntimeError: {U.GF_BLOKK} (kétszer próbálva; 15 percig nem kérdezem újra)")
    assert lel.tipus == "zaj"



# ══ 12-07: KÉT KIJÁRAT — AZ ECHOLOT ENGINE SIMA HTTP-ÚTJA (SOCS-SÜTI), AZTÁN A BÖNGÉSZŐ ═══
# A Kommandant: „az echo crawl és az echo engine-nek volt ip rotációs eljárása … dobjuk össze”. Mérve: SOCS=CAI sütivel
# a Google Flights a szerveren kirendereli a járatokat — az Engine http-útja (Hostman-IP) 2–4 mp, böngésző nélkül.

def test_az_engine_markdownjabol_ugyanazok_a_jaratok():
    bri = U.jaratok_elemez(U.gf_md_szoveg(_olvas("gflights_engine_bri_1207.md")))["jaratok"]
    assert [j["ar_fo_huf"] for j in bri] == [18091, 33603, 77400, 82100, 108600]   # = a böngészős lap (12-07)
    assert bri[0]["legitarsasag"] == "Ryanair" and bri[0]["menetido"] == "1 óra 30 perc" and bri[0]["atszallas"] == 0
    assert bri[3]["via"] == ["AMS", "LIN"] and bri[3]["legitarsasag"] == "KLM, ITA"
    hrg = U.jaratok_elemez(U.gf_md_szoveg(_olvas("gflights_engine_vie_hrg_egyiranyu_1207.md")))["jaratok"]
    assert len(hrg) == 10 and hrg[0]["ar_fo_huf"] == 70111 and hrg[1]["erkezik"] == "1:30+1"
    assert all(len(j["legitarsasag"]) < 40 for j in bri + hrg)            # a következő bekezdés nem tapad rá


def test_a_regi_bongeszos_lap_elemzese_valtozatlan():
    e = U.jaratok_elemez(_olvas("gflights_kozvetlen_0420.txt"))
    assert e["jaratok"] and e["jaratok"][0]["menetido"].endswith("perc")


def test_az_engine_utja_socs_sutivel_basic_proxyval(monkeypatch):
    import engine_client as E
    kert = {}

    async def hivas(action, payload=None, **kw):
        kert.update(action=action, **payload)
        return {"success": True, "data": {"markdown": _olvas("gflights_engine_bri_1207.md")}}
    monkeypatch.setattr(E, "enabled", lambda: True)
    monkeypatch.setattr(E, "hivas", hivas)
    szoveg = asyncio.run(_VALODI_GF_ENGINE("https://www.google.com/travel/flights?q=x"))
    assert kert["action"] == "scrape" and kert["headers"] == {"Cookie": "SOCS=CAI"} and kert["proxy"] == "basic"
    assert kert["formats"] == ["markdown"] and kert["onlyMainContent"] is False
    assert len(U.jaratok_elemez(szoveg)["jaratok"]) == 5


def test_engine_nelkul_vagy_hibanal_ures_es_nem_dob(monkeypatch):
    import engine_client as E
    monkeypatch.setattr(E, "enabled", lambda: False)
    assert asyncio.run(_VALODI_GF_ENGINE("https://x")) == ""
    monkeypatch.setattr(E, "enabled", lambda: True)

    async def hibas(*a, **k):
        return {"error": "rate_limited"}
    monkeypatch.setattr(E, "hivas", hibas)
    assert asyncio.run(_VALODI_GF_ENGINE("https://x")) == ""


def test_elobb_az_engine_es_ha_ad_jaratot_a_bongeszo_nem_indul(monkeypatch):
    hivott = []

    async def engine(url):
        return U.gf_md_szoveg(_olvas("gflights_engine_bri_1207.md"))

    async def render(url, varakozas_ms=0, hibalap=None):
        hivott.append(url)
        return _olvas("gflights_kozvetlen_0420.txt"), ""
    monkeypatch.setattr(U, "_gf_engine", engine)
    monkeypatch.setattr(U, "_render", render)
    szoveg, kijarat = asyncio.run(U._gf_lap("https://www.google.com/travel/flights?q=x"))
    assert kijarat == "engine" and not hivott


def test_ha_az_engine_nem_ad_jaratot_a_bongeszo_jon(monkeypatch):
    async def engine(url):
        return "Találatok betöltése"                                       # a BUD–HRG oda-vissza 12-07-én
    hivott = []

    async def render(url, varakozas_ms=0, hibalap=None):
        hivott.append(hibalap)
        return _olvas("gflights_kozvetlen_0420.txt"), ""
    monkeypatch.setattr(U, "_gf_engine", engine)
    monkeypatch.setattr(U, "_render", render)
    szoveg, kijarat = asyncio.run(U._gf_lap("https://www.google.com/travel/flights?q=x"))
    assert kijarat == "bongeszo" and hivott == [U.GF_HIBALAP]


def test_a_repulo_valasz_megmondja_a_kijaratot_es_a_poggyasz_korlatot(monkeypatch):
    async def engine(url):
        return U.gf_md_szoveg(_olvas("gflights_engine_bri_1207.md"))

    async def ryan(*a, **k):
        return None
    monkeypatch.setattr(U, "_gf_engine", engine)
    monkeypatch.setattr(U, "ryanair", ryan)
    d = asyncio.run(U.repulo("BUD", "BRI", "2027-03-05", "2027-03-09"))
    r = d["repterenkent"][0]
    assert d["legolcsobb"]["ar_fo_huf"] == 18091 and "Engine" in r["google_flights_ut"] and "kézipoggyász" in r["poggyasz"]
    assert "google_flights" not in d                                       # nem blokk


def test_reszleges_blokk_csak_a_blokkolt_repteret_nevezi_meg(hamis_server, monkeypatch):
    hamis_server([SORRY_LAP] * 4)

    async def engine(url):
        U._GF_ENGINE_OK[url] = "nincs járat a lapon (67 jel, http@direct, cache miss)" if "BUD" in url else ""
        return "" if "BUD" in url else U.gf_md_szoveg(_olvas("gflights_engine_bri_1207.md")).replace("BUD", "VIE")

    async def ryan(*a, **k):
        return None
    monkeypatch.setattr(U, "_gf_engine", engine)
    monkeypatch.setattr(U, "ryanair", ryan)
    d = asyncio.run(U.repulo("BUD,VIE", "BRI", "2027-03-05", "2027-03-09"))
    g = d["google_flights"]
    assert g["allapot"] == "részben blokkolva" and g["blokkolt_repterek"] == ["BUD"] and len(g["nyisd_meg_magad"]) == 1
    bud = d["repterenkent"][0]
    assert "Engine-út: nincs járat a lapon" in bud["hiba"]                 # kimondva, miért jött a böngésző



# ══ 12-07, ÉLŐ PRÓBA (6 ÚTI CÉL): NÉVROKON MÁS PIACON, CO2-MONDAT A LÉGITÁRSASÁG NEVÉBEN ═══

def _acc(aid, nev, ar):
    return {"accommodation_id": aid, "accommodation_name": nev,
            "deals": [{"advertiser": "X", "price_per_stay": f"{ar} Ft", "price_attributes": [], "deal_url": f"u/{aid}"}]}


def test_mas_piacon_csak_az_egyezo_trivago_azonositoju_ar_szamit(monkeypatch):
    """Bari, 12-07: a „Beyond Me” amerikai „ára” a vietnámi „Beyond Mekong”-é volt (21 416 Ft) — ebből lett az 1. csomag."""
    async def trivago(args):
        if args["country"] == "US":
            return {"accommodations": [_acc("100-54529592", "Beyond Mekong", 21416)]}
        return {"accommodations": [_acc("100-54231702", "Beyond Me", 73828 if args["country"] == "HU" else 75000)]}
    monkeypatch.setattr(U, "_trivago", trivago)
    d = asyncio.run(U.arbitrazs_szallas("Beyond Me", "2027-03-20", "2027-03-24", 2, ["HU", "US", "DE"],
                                        trivago_id="100-54231702"))
    assert d["legolcsobb_piac"] == "HU" and d["piacok"][0]["legolcsobb"]["ar_huf"] == 73828
    us = next(x for x in d["piacok"] if x["piac"] == "US")
    assert "legolcsobb" not in us and "névrokon" in us["hiba"] and "Beyond Mekong" in us["hiba"]


def test_azonosito_nelkul_a_magyar_piac_talalata_a_mérce(monkeypatch):
    async def trivago(args):
        aid = "100-8194962" if args["country"] == "US" else "100-45663292"            # Toki Apartment: Tokió vs Catania
        return {"accommodations": [_acc(aid, "Toki Apartment", 1465352 if args["country"] == "US" else 131639)]}
    monkeypatch.setattr(U, "_trivago", trivago)
    d = asyncio.run(U.arbitrazs_szallas("Toki Apartment", "2027-03-20", "2027-03-27", 2, ["HU", "US"]))
    assert [x["piac"] for x in d["piacok"] if x.get("legolcsobb")] == ["HU"]


def test_a_co2_mondat_nem_ragad_a_legitarsasaghoz():
    t = ("- 5:50 – 8:55\n  Wizz Air\n  2 ó 5 p\n  Közvetlen járat\n  25 160 Ft\n  oda-vissza út\n  5:50\n  BUD\n"
         "  8:55\n  ATH\n  25 160 Ft\n  oda-vissza út\n  Átszállás nélkülKözvetlen járat2 ó 5 p Wizz AirAnnyival "
         "**csökkenti** a CO2e-kibocsátást, mint amennyit **548 fa egy nap alatt elnyel**")
    [j] = U.jaratok_elemez(U.gf_md_szoveg(t))["jaratok"]
    assert j["legitarsasag"] == "Wizz Air" and j["ar_fo_huf"] == 25160


# ══ 12-07: ÁRSZINTEK — „TÚLZÁSBA SE KELL ESNI AZ OLCSÓ SZÁLLÁSOKNÁL” ════════

def _jelolt(nev, ar, ert=8.8, db=300, csillag=None, hostel=False):
    return {"nev": nev, "trivago_id": f"100-{nev}", "hostel": hostel, "ertekeles": ert, "ertekelesek_szama": db,
            "csillag": csillag, "fekves": "1 km", "kep": None, "trivago_ar_huf": ar, "trivago_elado": "Booking.com",
            "trivago_feltetelek": [], "trivago_link": f"https://trivago/{nev}"}


def test_hostel_jellegu_a_nev_vagy_a_hostelworld_szerint():
    assert U.hostel_jellegu({"accommodation_name": "Casa Verdi - House of Travelers"})          # Catania, 12-07
    assert U.hostel_jellegu({"accommodation_name": "Athens Hawks Urban",
                             "deals": [{"advertiser": "Hostelworld", "deal_url": "https://t/"}]})   # Athén, 12-07
    assert not U.hostel_jellegu({"accommodation_name": "Barirooms Piccinni",
                                 "deals": [{"advertiser": "Booking.com", "deal_url": "https://t/lm/bed-breakfast-x"}]})


def test_harom_arszint_a_hostel_egyikben_sincs():
    j = [_jelolt("Hostel", 30_000, 9.1, hostel=True), _jelolt("A", 50_000, 8.6), _jelolt("B", 55_000, 9.0),
         _jelolt("C", 70_000, 8.7), _jelolt("D", 80_000, 9.3), _jelolt("E", 110_000, 8.9, csillag=4),
         _jelolt("F", 120_000, 9.0)]
    sz = U.szint_jeloltek(j)
    nevek = {k: [x["nev"] for x in v[:2]] for k, v in sz.items()}
    assert nevek["takarekos"] == ["B", "A"]                       # az alsó harmad legjobban értékeltje előre
    assert nevek["kozep"] == ["D", "C"]
    assert nevek["kenyelmes"] == ["E", "F"]                       # a 4* előre a felső harmadban
    assert "Hostel" not in {n for v in nevek.values() for n in v}


def test_szintenkent_ellenorzes_a_nem_foglalhato_helyett_a_kovetkezo(monkeypatch):
    j = [_jelolt(n, a, e) for n, a, e in (("A", 50_000, 9.0), ("B", 52_000, 8.6), ("C", 54_000, 8.7),
                                           ("D", 70_000, 9.2), ("E", 72_000, 8.9), ("F", 74_000, 8.7),
                                           ("G", 100_000, 9.4), ("H", 110_000, 9.0), ("I", 120_000, 8.8))]
    nezett = []

    async def booking(nev, hely, ci, co, felnott):
        nezett.append(nev)
        if nev == "D":
            return {"allapot": "nem_foglalhato"}
        return {"allapot": "foglalhato", "booking_ar_huf": 1000 * len(nev) + 60_000, "booking": f"https://b/{nev}"}
    monkeypatch.setattr(U, "booking_ellenoriz", booking)
    d = asyncio.run(U._szallas_szintek("Bari", "2027-03-20", "2027-03-24", 4, 2, j))
    kozep = [x["nev"] for x in d["szintek"]["közép"]]
    assert "D" not in kozep and len(kozep) == 2 and d["kiesett_nem_foglalhato"] == ["D"]
    assert set(d["szintek"]) == {"takarékos", "közép", "kényelmes"} and all(
        x["szint"] and x["ej_ar_huf"] for v in d["szintek"].values() for x in v)


def test_az_ut_szintenkent_adja_a_csomagokat(monkeypatch):
    async def rugalmas(honnan, hova, tol, ig, min_ej, max_ej, felnott, mind):
        return {"legjobb": [], "minden_legitarsasag": {"mod": "minta", "ablakok": [
            {"honnan": "BUD", "oda": "2027-03-20", "vissza": "2027-03-24", "forras": "https://gf/1",
             "legolcsobb": {"ar_fo_huf": 20_000, "legitarsasag": "Ryanair", "atszallas": 0}}]}}

    async def szallasok(hely, ci, co, felnott, min_e, max_ar, ell, szintek=False):
        assert szintek
        def x(nev, ar, szint):
            return {**_jelolt(nev, ar), "szint": szint,
                    "booking_ellenorzes": {"allapot": "foglalhato", "booking_ar_huf": ar, "booking": f"https://b/{nev}"}}
        return {"szintek": {"takarékos": [x("A", 60_000, "takarékos")], "közép": [x("B", 95_000, "közép")],
                            "kényelmes": [x("C", 160_000, "kényelmes")]},
                "hostel_jellegu": [{"nev": "Hostel X", "ertekeles": 9.1, "trivago_ar_huf": 30_000, "trivago_link": "t"}]}

    async def arbitrazs(nev, ci, co, felnott, piacok, trivago_id=None):
        return {"piacok": [], "megtakaritas_a_magyar_piachoz_huf": None}
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(U, "szallasok", szallasok)
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "ut", "hova": "BRI", "hely": "Bari", "tol": "2027-03-20",
                                            "ig": "2027-04-30", "min_ej": 4, "max_ej": 7, "felnott": 2})))
    assert list(v["csomagok_szintenkent"]) == ["takarékos", "közép", "kényelmes"]
    assert v["csomagok_szintenkent"]["kényelmes"][0]["osszesen_huf"] == 40_000 + 160_000
    assert set(v["csomagok_szintenkent"]["közép"][0]) == {"szallas", "osszesen_huf", "ej_ar_huf", "ar_ertek"}
    assert v["hostel_jellegu_kihagyva"][0]["nev"] == "Hostel X" and "ÁRSZINTEK" in v["megjegyzes"]
    assert v["legjobb_ar_ertek"]["szallas"] in {"A", "B", "C"} and v["legjobb_ar_ertek"]["ar_ertek"] > 0
    assert "HONNAN" in v["megjegyzes"] and all(c["ej_ar_huf"] for c in v["csomagok"])


def test_ar_ertek_a_minoseg_es_az_ar_egyutt_dont():
    """A Kommandant (12-07): „ár/érték arány dönt” — a 9,5-ös kétszeres áron annyit ér, mint a 8,5-ös."""
    assert U.ar_ertek(9.0, 500, 80_000, 4) > U.ar_ertek(8.6, 500, 80_000, 4)           # jobb értékelés, azonos ár
    assert U.ar_ertek(9.0, 500, 60_000, 4) > U.ar_ertek(9.0, 500, 80_000, 4)           # azonos értékelés, olcsóbb
    assert U.ar_ertek(9.8, 3, 60_000, 4) < U.ar_ertek(9.3, 900, 60_000, 4)             # 3 értékelés: a 8,0 felé húz
    assert abs(U.ar_ertek(9.5, 10**6, 200_000) - U.ar_ertek(8.5, 10**6, 100_000)) < 1e-6
    assert U.ar_ertek(7.0, 500, 50_000) == 0.0



def test_ar_ertek_a_tavolsag_es_az_adoval_mutatott_ar():
    """12-07, Bari: Thalassa 9,6 (588), 11,7 km-re; a legolcsóbb ára az amerikai (adó nélküli) 75 021, Booking 120 350."""
    assert U.tavolsag_km("Bari, 11,7 km-re innen: Városközpont") == 11.7 and U.tavolsag_km("") is None
    kozel = U.ar_ertek(9.6, 588, 120_350, 4, tav_km=0.8)
    messze = U.ar_ertek(9.6, 588, 120_350, 4, tav_km=11.7)
    assert messze < kozel and U.ar_ertek(9.6, 588, 120_350, 4, tav_km=40) == U.ar_ertek(9.6, 588, 120_350, 4, tav_km=13)


# ══ 5. AZ ÚT-TERV MEGFOGHATÓ: IDŐPONTOK, LINKEK, MEGŐRZÉS, KABIN (12-07) ════════════════════════════════════════
# A Kommandant: „az alternatívák megjelenítésekor kellene látni az ui-n mi hol, hogyan elérhető, mikor repül a repcsi,
# mely szállásokat javasol, ezekre megnyomhatóan linknek kéne vezetnie stb. Tehát valamilyen »megfoghatóvá« kéne
# válnia ennek a workflownak.”

RYAN_LINK = "https://www.ryanair.com/hu/hu/trip/flights/select?dateOut=2027-04-11&dateIn=2027-04-15"


def _ut_hamisok(monkeypatch, legi="Ryanair"):
    """Palermo-szerű út: Pozsonyból, egy repülőablak; a szállás három szinten; a piacok közül a török a legolcsóbb."""
    async def rugalmas(honnan, hova, tol, ig, min_ej, max_ej, felnott, mind):
        return {"legjobb": [{"honnan": "BTS", "oda": "2027-04-11", "vissza": "2027-04-15", "oda_indul": "06:30",
                             "vissza_indul": "21:05", "ar_fo_huf": 21_030, "foglalas": RYAN_LINK}],
                "minden_legitarsasag": {"mod": "a Ryanair legjobb ablakai", "ablakok": [
                    {"honnan": "BTS", "oda": "2027-04-11", "vissza": "2027-04-15",
                     "forras": "https://www.google.com/travel/flights?q=x",
                     "legolcsobb": {"ar_fo_huf": 21_030, "legitarsasag": legi, "atszallas": 0, "indul": "06:30",
                                    "erkezik": "08:40", "menetido": "2 óra 10 perc"}}]}}

    async def szallasok(hely, ci, co, felnott, min_e, max_ar, ell, szintek=False):
        def x(nev, ar, szint):
            return {**_jelolt(nev, ar, ert=9.5, db=429), "szint": szint,
                    "booking_ellenorzes": {"allapot": "foglalhato", "booking_ar_huf": ar, "booking": f"https://b/{nev}"}}
        return {"szintek": {"takarékos": [x("Erika", 92_000, "takarékos")], "közép": [x("Biscottaris", 107_000, "közép")],
                            "kényelmes": [x("Bontà", 203_000, "kényelmes")]}}

    async def arbitrazs(nev, ci, co, felnott, piacok, trivago_id=None):
        arak = {"TR": 80_000, "US": 70_000, "PL": 85_000, "IN": 86_000, "CZ": 87_000, "DE": 99_000, "GB": 100_000,
                "HU": 92_000}
        return {"piacok": [{"piac": p, "legolcsobb": {"elado": "Agoda", "ar_huf": a, "link": f"https://t/{p}"}}
                           for p, a in sorted(arak.items(), key=lambda kv: kv[1])],
                "megtakaritas_a_magyar_piachoz_huf": 22_000}
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(U, "szallasok", szallasok)
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)


@pytest.fixture
def memtar(monkeypatch):
    """A mentett út-keresések memóriában (DSN nélkül), a kabin-link fix címmel."""
    import pgtar
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(U, "_UT_MEM", [])
    monkeypatch.setattr(U, "FUTASOK", {})
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.pelda.hu/")


UT_KERES = {"muvelet": "ut", "hova": "PMO", "hely": "Palermo", "tol": "2027-03-20", "ig": "2027-04-30", "min_ej": 4,
            "max_ej": 7, "felnott": 2, "honnan": "BTS"}


def test_az_ut_repuloje_idopontokkal_es_a_legitarsasag_datumos_linkjevel(monkeypatch, memtar):
    """„mikor repül a repcsi” — oda: indul → érkezik; vissza: indul (a Ryanair-naptárból); a gomb a Ryanair dátumos
    oldalára visz, nem csak a Google Flightsra."""
    _ut_hamisok(monkeypatch)
    v = json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES))))
    rep = v["csomagok"][0]["repulo"]
    assert (rep["indul"], rep["erkezik"], rep["vissza_indul"]) == ("06:30", "08:40", "21:05")
    assert rep["legitarsasag_link"] == RYAN_LINK and rep["foglalas"].startswith("https://www.google.com/travel/flights")
    assert v["repulo_ablakok"][0]["vissza_indul"] == "21:05"


def test_mas_legitarsasag_jaratara_nem_ragad_a_ryanair_ideje(monkeypatch, memtar):
    """Ha ugyanarra az ablakra a Wizz a legolcsóbb, a Ryanair visszaút-ideje és linkje félrevezetne."""
    _ut_hamisok(monkeypatch, legi="Wizz Air")
    rep = json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES))))["csomagok"][0]["repulo"]
    assert rep["erkezik"] == "08:40" and "vissza_indul" not in rep
    # 12-07 este: a Wizz-járat a Wizz saját, dátumos foglalóoldalát kapja — nem a Ryanairét
    assert rep["legitarsasag_link"].startswith("https://wizzair.com/") and rep["foglalas_hol"] == "Wizz Air"


def test_piac_arak_a_legolcsobb_hat_es_a_magyar_mindig():
    piacok = [{"piac": p, "legolcsobb": {"ar_huf": a}} for p, a in
              (("US", 1), ("TR", 2), ("PL", 3), ("IN", 4), ("CZ", 5), ("DE", 6), ("GB", 7), ("HU", 8))] + \
             [{"piac": "MA", "hiba": "nincs ár"}]
    ki = U._piac_arak({"piacok": piacok})
    assert [x["piac"] for x in ki] == ["US", "TR", "PL", "IN", "CZ", "DE", "HU"]
    assert U._piac_arak({"piacok": piacok[:3]}) == [{"piac": "US", "ar_huf": 1}, {"piac": "TR", "ar_huf": 2},
                                                    {"piac": "PL", "ar_huf": 3}]


def test_az_ut_eredmenye_megmarad_es_a_kabin_linkje_oda_visz(monkeypatch, memtar):
    """Minden `ut` megmarad (bárki indította), és a válasz linkje a kabin kártyás nézetére visz."""
    _ut_hamisok(monkeypatch)
    v = json.loads(asyncio.run(U.vegrehajt({**UT_KERES, "_forras": "MCP"})))
    assert v["kereses_id"] == 1 and v["kabin_link"] == "https://bridge.pelda.hu/app/?nezet=utazas&ut=1"
    assert "KABIN" in v["megjegyzes"]
    assert [x["piac"] for x in v["csomagok"][0]["piac_arak"]] == ["US", "TR", "PL", "IN", "CZ", "HU"]
    sor = U.ut_lista()[0]
    assert (sor["id"], sor["forras"], sor["hova"], sor["hely"]) == (1, "MCP", "PMO", "Palermo")
    assert sor["repulo"]["oda"] == "2027-04-11" and sor["legjobb"]["szallas"] in {"Erika", "Biscottaris", "Bontà"}
    assert sor["legolcsobb_huf"] == 2 * 21_030 + 70_000
    teljes = U.ut_egy(1)
    assert teljes["csomagok"] == v["csomagok"] and teljes["kereses"]["forras"] == "MCP"
    assert U.ut_egy(2) is None
    json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES))))
    assert [s["id"] for s in U.ut_lista()] == [2, 1] and U.ut_lista()[0]["forras"] == "ügynök"


def test_ures_ut_nem_mentodik_es_a_mentes_hibaja_nem_viszi_el_az_eredmenyt(monkeypatch, memtar):
    async def nincs(*a, **k):
        return {"legjobb": [], "minden_legitarsasag": {"ablakok": []}, "hiba": "nincs járat"}
    monkeypatch.setattr(U, "rugalmas", nincs)
    assert "kereses_id" not in json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES)))) and U.ut_lista() == []
    _ut_hamisok(monkeypatch)

    def rossz(*a, **k):
        raise OSError("a PG nem elérhető")
    monkeypatch.setattr(U, "ut_ment", rossz)
    v = json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES))))
    assert v["csomagok"] and "kabin_link" not in v


def test_kabin_ut_hatterben_fut_es_futas_azonositoval_kerdez_ra(db, monkeypatch, memtar):
    """A teljes `ut` 2–4 perc: a kabin futás-azonosítót kap, és azzal kérdez rá; a mentett keresés listázható."""
    import ui_kabin as ui
    from tests.test_ui_kabin import _app, _keres
    monkeypatch.setattr(ui, "UTAZAS_KABIN_VAR_S", 0.05)
    _ut_hamisok(monkeypatch)
    kapott = []
    eredeti = U.vegrehajt

    async def lassu(args):
        kapott.append(args)
        await kesz.wait()
        return await eredeti(args)
    monkeypatch.setattr(U, "vegrehajt", lassu)
    app, _ = _app(db)

    async def menet():
        global kesz
        kesz = asyncio.Event()
        elso = (await _keres(app, "POST", "/api/ui/utazas", json={**UT_KERES, "csempeszett": "x"})).json()
        masodik = (await _keres(app, "POST", "/api/ui/utazas", json=dict(UT_KERES))).json()
        assert elso["allapot"] == "fut" and masodik["futas"] == elso["futas"] and len(kapott) == 1
        kesz.set()
        vege = (await _keres(app, "POST", "/api/ui/utazas", json={"futas": elso["futas"]})).json()
        lista = (await _keres(app, "GET", "/api/ui/utazas/utak")).json()
        egy = await _keres(app, "GET", f"/api/ui/utazas/utak?id={vege['kereses_id']}")
        rossz = await _keres(app, "GET", "/api/ui/utazas/utak?id=1;drop")
        nincs = await _keres(app, "GET", "/api/ui/utazas/utak?id=999")
        idegen = await _keres(app, "GET", "/api/ui/utazas/utak", suti=False)
        ismeretlen = (await _keres(app, "POST", "/api/ui/utazas", json={"futas": "ut-nincsilyen"})).json()
        return vege, lista, egy, rossz, nincs, idegen, ismeretlen
    vege, lista, egy, rossz, nincs, idegen, ismeretlen = asyncio.run(menet())
    assert kapott[0]["_forras"] == "kabin" and "csempeszett" not in kapott[0]
    assert vege["csomagok"] and vege["kabin_link"].endswith(f"ut={vege['kereses_id']}")
    assert lista["utak"][0]["forras"] == "kabin" and lista["utak"][0]["id"] == vege["kereses_id"]
    assert egy.status_code == 200 and egy.json()["csomagok"][0]["repulo"]["vissza_indul"] == "21:05"
    assert (rossz.status_code, nincs.status_code, idegen.status_code) == (400, 404, 401)
    assert "indítsd újra" in ismeretlen["error"]


def test_kabin_ut_tervezo_a_kliensben():
    """Az Út-tervező: időszak, árszintek, „hol foglalható” sorok linkkel, korábbi keresések, a `?ut=` mélylink."""
    gyoker = Path(__file__).parent.parent / "static" / "app"
    modul = (gyoker / "utazas.js").read_text(encoding="utf-8")
    js = (gyoker / "app.js").read_text(encoding="utf-8")
    css = (gyoker / "app.css").read_text(encoding="utf-8")
    assert "muvelet: 'ut'" in modul and "{ futas: " in modul and "/api/ui/utazas/utak" in modul
    for szo in ("Hol foglalható", "legitarsasag_link", "vissza_indul", "piac_arak", "szallas_arak", "takarékos",
                "kényelmes", "Korábbi keresések", "target: '_blank', rel: 'noopener noreferrer'"):
        assert szo in modul, szo
    assert "/api/ui/kep?u=" in modul                      # a szállás képe a saját képtovábbítón (CSP)
    assert "utazasRajzol(S.ref.atirat, { el, api, olvas, ir, relativ, ertesit, ut: n.id })" in js
    assert "get('ut')" in js
    assert ".ut-hotel" in css and ".ut-hol-sor" in css and ".ut-korabbi-sor" in css


# ══ 6. EGYSÉGES CSOMAG, FOGLALÓOLDALAK, ÖSSZEVETÉS (12-07 este) ═══════════════════════════════════════════════════
# A Kommandant: „a google flights linkkel a user nem tud mit csinálni: az alapvetően a légitársaság foglalóoldalára
# kéne vigyen. Vagy még jobb lenne, ha már kiválogattad, utána adna egy egységes csomagot, és onnan vinne linkekkel
# egyenesen a foglalóoldalakra. Feltüntethetné azt is mennyit spórol.” — „már csak az utazó ügynökünknek kéne
# ugyanazt tudnia mint neked”.

def test_a_legitarsasag_sajat_foglalooldala_datummal():
    r = U.legitarsasag_foglalas("Ryanair", "BUD", "PAR", "2027-04-02", "2027-04-06", 2)
    assert r["hol"] == "Ryanair" and r["datumos"] and "destinationIata=BVA" in r["link"] and "adults=2" in r["link"]
    w = U.legitarsasag_foglalas("Wizz Air", "BUD", "ATH", "2027-04-06", "2027-04-13", 2)
    assert w["link"] == "https://wizzair.com/hu-hu/booking/select-flight/BUD/ATH/2027-04-06/2027-04-13/2/0/0/null"
    assert U.legitarsasag_foglalas("Wizz Air", "BUD", "ATH", "2027-04-06", "", 1)["link"].endswith("/2027-04-06/null/1/0/0/null")
    e = U.legitarsasag_foglalas("easyJet", "BUD", "MXP", "2027-04-06", "2027-04-13", 2)
    assert e["hol"] == "easyJet" and "dd=2027-04-06" in e["link"] and "apax=2" in e["link"]
    a = U.legitarsasag_foglalas("Aegean", "BUD", "ATH", "2027-04-06", "2027-04-13", 2)
    assert a == {"link": "https://en.aegeanair.com/", "hol": "Aegean", "datumos": False}
    assert U.legitarsasag_foglalas("Wizz Air, Ryanair", "BUD", "ATH", "2027-04-06", "2027-04-13") is None   # két jegy
    assert U.legitarsasag_foglalas("Ismeretlen Air", "BUD", "ATH", "2027-04-06") is None
    assert U.legitarsasag_foglalas("Pilot Airways", "BUD", "ATH", "2027-04-06") is None       # a „lot” csak szóként


def _csomagos_eredmeny():
    rep = {"honnan": "BTS", "oda": "2027-04-14", "vissza": "2027-04-21", "legitarsasag": "Wizz Air", "ar_fo_huf": 32_117,
           "ar_osszes_huf": 64_234, "indul": "17:55", "atszallas": 0, "foglalas": "https://www.google.com/travel/flights?q=x"}

    def c(nev, szint, arak, ae):
        return {"szint": szint, "szallas": nev, "ertekeles": 9.5, "ertekelesek_szama": 844, "fekves": "Chania, 0,3 km-re",
                "repulo": dict(rep), "szallas_arak": arak, "szallas_legjobb_ar": arak[0], "ar_ertek": ae,
                "osszesen_huf": 64_234 + arak[0]["ar_huf"], "ej_ar_huf": 40_000}
    splanzia = c("Splanzia", "kényelmes", [
        {"hol": "Expedia — US piac (Trivago)", "ar_huf": 261_903, "link": "https://t/us", "piac": "US", "figyelem": "adó nélkül"},
        {"hol": "Hotels.com — TR piac (Trivago)", "ar_huf": 262_367, "link": "https://t/tr", "piac": "TR",
         "feltetelek": ["Kahvaltı dâhil"]},
        {"hol": "ZenHotels.com (Trivago, magyar piac)", "ar_huf": 307_973, "link": "https://t/hu"}], 0.44)
    manos = c("Urban Studio's Manos 1", "takarékos", [
        {"hol": "Airbnb (Trivago, magyar piac)", "ar_huf": 142_485, "link": "https://t/airbnb"}], 0.85)
    kydon = c("Kydon", "kényelmes", [
        {"hol": "ZenHotels.com (Trivago, magyar piac)", "ar_huf": 315_688, "link": "https://t/zen"},
        {"hol": "Booking.com (ellenőrizve)", "ar_huf": 350_735, "link": "https://www.booking.com/hotel/gr/kydon.hu.html"}], 0.39)
    return {"muvelet": "ut", "hova": "CHQ", "hely": "Chania", "felnott": 2, "csomagok": [manos, splanzia, kydon],
            "legjobb_ar_ertek": {"szallas": "Splanzia"},
            "repulo_ablakok": [dict(rep), {**rep, "legitarsasag": "Ryanair", "oda": "2027-04-16", "vissza": "2027-04-20"}]}


def test_az_egyseges_csomag_a_foglalooldalakra_visz_es_kimondja_a_megtakaritast():
    r = U.ut_kiegeszit(_csomagos_eredmeny())
    a = r["ajanlott_csomag"]
    assert a["szallas"] == "Splanzia" and a["ej"] == 7
    assert a["repulo"]["foglalas_hol"] == "Wizz Air" and a["repulo"]["foglalas_link"].startswith("https://wizzair.com/")
    # az amerikai ár adó nélküli lehet: a foglalás az adóval mutatott legolcsóbb (török piac), az amerikai csak „még olcsóbb lehet”
    assert a["szallas_foglalas"]["hol"].startswith("Hotels.com — TR") and a["osszesen_huf"] == 64_234 + 262_367
    assert a["megtakaritas"] == {"huf": 307_973 - 262_367, "mihez": "ZenHotels.com (Trivago, magyar piac)", "alap_huf": 307_973}
    assert a["meg_olcsobb_lehet"]["ar_huf"] == 261_903 and a["ar_ertek_repulovel"] > 0
    kydon = r["csomagok"][2]
    assert kydon["megtakaritas"]["mihez"] == "Booking.com (ellenőrizve)" and kydon["megtakaritas"]["huf"] == 350_735 - 315_688
    assert "megtakaritas" not in r["csomagok"][0]                            # csak egy ár: nincs mihez mérni
    assert r["repulo_ablakok"][1]["foglalas_hol"] == "Ryanair" and "dateOut=2027-04-16" in r["repulo_ablakok"][1]["legitarsasag_link"]
    assert U.ut_kiegeszit(json.loads(json.dumps(r))) == r                    # idempotens (a régi mentett eredményre is fut)


def test_osszevet_celok_orszagbol_es_listabol():
    assert U.osszevet_celok("PMO,nap:Napoli", "") == [("PMO", "Palermo"), ("NAP", "Napoli")]
    ki = U.osszevet_celok("", "IT,GR")
    assert len(ki) == 8 and ki[:4] == [("BRI", "Bari"), ("ATH", "Athens"), ("CTA", "Catania"), ("CHQ", "Chania")]
    assert U.osszevet_celok("BRI", "IT")[:2] == [("BRI", "Bari"), ("CTA", "Catania")]          # nincs kétszer
    with pytest.raises(ValueError, match="helyet"):
        U.osszevet_celok("XYZ", "")
    with pytest.raises(ValueError, match="ismeretlen ország"):
        U.osszevet_celok("", "IT,ZZ")


def test_osszevet_rangsort_ad_varosonkent_megorzi_es_az_egyik_hibaja_nem_viszi_el(monkeypatch, memtar):
    hivasok = []

    async def ut(hova, hely, tol, ig, min_ej, max_ej, felnott, honnan, min_ert):
        hivasok.append(hova)
        if hova == "ATH":
            raise RuntimeError("Google-blokk")
        r = _csomagos_eredmeny()
        r.update(hova=hova, hely=hely)
        if hova == "PMO":                                    # Palermóban olcsóbb a szállás → jobb ár/érték
            for c in r["csomagok"]:
                for x in c["szallas_arak"]:
                    x["ar_huf"] //= 2
        return r
    monkeypatch.setattr(U, "ut", ut)
    v = json.loads(asyncio.run(U.vegrehajt({"muvelet": "osszevet", "celok": "CHQ,PMO,ATH", "tol": "2027-03-20",
                                            "ig": "2027-04-30", "felnott": 2, "_forras": "MCP"})))
    assert sorted(hivasok) == ["ATH", "CHQ", "PMO"]
    assert [x["hova"] for x in v["rangsor"]] == ["PMO", "CHQ", "ATH"] and v["legjobb"]["hova"] == "PMO"
    assert set(v["legjobb"]) == {"hova", "hely", "kereses_id"}               # csak hivatkozás, nincs duplázás
    pmo = v["rangsor"][0]
    assert pmo["kabin_link"].startswith("https://bridge.pelda.hu/app/?nezet=utazas&ut=")
    assert pmo["ajanlott"]["repulo_hol"] == "Wizz Air" and pmo["ajanlott"]["szallas_foglalas"] == "https://t/tr"
    assert "BTS → CHQ" not in pmo["ajanlott"]["repulo"] and "BTS → PMO ápr. 14. (Sze) 17:55" in pmo["ajanlott"]["repulo"]
    assert "kényelmes" in pmo["alternativak"] or "takarékos" in pmo["alternativak"]
    assert "Google-blokk" in v["rangsor"][2]["hiba"] and "kabin_link" not in v["rangsor"][2]
    assert {s["forras"] for s in U.ut_lista()} == {"MCP"} and len(U.ut_lista()) == 2
    assert len(json.dumps(v, ensure_ascii=False)) < 6_000                     # rövid: a részletek a kabinban
    assert "error" in json.loads(asyncio.run(U.vegrehajt({"muvelet": "osszevet", "tol": "2027-03-20", "ig": "2027-04-30"})))


def test_a_kabin_link_abszolut_a_railway_domainjevel_is(monkeypatch):
    monkeypatch.delenv("BRIDGE_PUBLIC_URL", raising=False)
    monkeypatch.setenv("RAILWAY_PUBLIC_DOMAIN", "claus-bridge.up.railway.app")
    assert U.kabin_link(7) == "https://claus-bridge.up.railway.app/app/?nezet=utazas&ut=7"
    monkeypatch.delenv("RAILWAY_PUBLIC_DOMAIN")
    assert U.kabin_link(7) == "/app/?nezet=utazas&ut=7"


def test_a_mentett_regi_eredmeny_olvasaskor_megkapja_a_csomagot(monkeypatch, memtar):
    kid = U.ut_ment(_csomagos_eredmeny(), "MCP")
    assert U.ut_egy(kid)["ajanlott_csomag"]["szallas"] == "Splanzia"


def test_az_ugynok_utasitasa_es_a_kabin_az_egyseges_csomagot_mutatja():
    import feladat_ugynok
    forras = Path(feladat_ugynok.__file__).read_text(encoding="utf-8")
    assert "`utazas` osszevet" in forras and "ajanlott_csomag" in forras and "LÉGITÁRSASÁG foglalóoldalának" in forras
    d = U.UTAZAS_DEF["function"]
    assert "osszevet" in d["parameters"]["properties"]["muvelet"]["enum"] and "muvelet=osszevet" in d["description"]
    assert "ajanlott_csomag" in d["description"]
    modul = (Path(__file__).parent.parent / "static" / "app" / "utazas.js").read_text(encoding="utf-8")
    for szo in ("function csomagKartya", "Ennyit spórolsz", "Ezt választom", "Repülőjegy: ", "ut-szint-chipek",
                "tUrlapDoboz", "Korábbi keresések ("):
        assert szo in modul, szo


def test_ha_a_legolcsobb_piac_ado_nelkuli_a_legolcsobb_ados_kulfoldi_piac_is_ott_van(monkeypatch, memtar):
    """12-07, Chania, Splanzia: US 261 903 (adó nélkül lehet), TR 262 367, HU 307 973 — a csomag a török áron megy,
    nem a magyaron, és kimondja a 45 606 Ft megtakarítást."""
    _ut_hamisok(monkeypatch)

    async def arbitrazs(nev, ci, co, felnott, piacok, trivago_id=None):
        arak = {"US": 150_000, "TR": 160_000, "BR": 170_000, "HU": 190_000}      # a Booking (a hamisban) 203 000
        return {"piacok": [{"piac": p, "legolcsobb": {"elado": "Hotels.com", "ar_huf": a, "link": f"https://t/{p}"}}
                           for p, a in sorted(arak.items(), key=lambda kv: kv[1])],
                "megtakaritas_a_magyar_piachoz_huf": 40_000}
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)
    v = json.loads(asyncio.run(U.vegrehajt(dict(UT_KERES))))
    c = next(x for x in v["csomagok"] if x["szallas"] == "Bontà")
    assert [x.get("piac") for x in c["szallas_arak"] if x.get("piac")] == ["US", "TR"]
    assert c["foglalas"]["piac"] == "TR" and c["csomag_ar_huf"] == 2 * 21_030 + 160_000
    assert c["megtakaritas"] == {"huf": 203_000 - 160_000, "mihez": "Booking.com (ellenőrizve)", "alap_huf": 203_000}


@pytest.mark.parametrize("uzenet", ["Lemondott a miniszter", "Mi a helyzet a magyar GDP-vel?",
                                    "Magyarország belépése az euróövezetbe", "Írj egy levelet Lacinak"])
def test_nem_utazasi_mondat_nem_tolti_be_az_utazast(uzenet):
    import re
    import unicodedata
    from feldwebel import eszkoz_ut
    norm = "".join(c for c in unicodedata.normalize("NFKD", uzenet.lower()) if not unicodedata.combining(c))
    assert not re.search(eszkoz_ut.KATEGORIAK["web_melyebb"]["minta"], norm)


def test_az_engine_gf_kerese_sorban_all_es_a_foglalt_kulcsra_ujraprobal(monkeypatch):
    """12-07 este, éles `osszevet` (IT+GR): „this key already has 2 requests in flight” — a GF-ablakok a böngészőre
    estek. Most legfeljebb GF_ENGINE_PARHUZAM fut egyszerre, és a foglalt kulcsra rövid várakozás után újrapróba."""
    import engine_client as E
    monkeypatch.setattr(U, "_gf_engine", _VALODI_GF_ENGINE)
    monkeypatch.setattr(U, "GF_ENGINE_UJRA_S", (0.01, 0.01))
    monkeypatch.setattr(E, "enabled", lambda: True)
    egyszerre, csucs, hivasok = 0, 0, []
    lap = _olvas("gflights_engine_bri_1207.md")

    async def hivas(muv, args, max_chars=0):
        nonlocal egyszerre, csucs
        egyszerre += 1
        csucs = max(csucs, egyszerre)
        hivasok.append(args["url"])
        try:
            await asyncio.sleep(0.01)
            if args["url"].endswith("foglalt") and hivasok.count(args["url"]) == 1:
                return {"error": "this key already has 2 requests in flight (search/scrape/map/extract)"}
            return {"data": {"markdown": lap}}
        finally:
            egyszerre -= 1
    monkeypatch.setattr(E, "hivas", hivas)

    async def menet():
        return await asyncio.gather(*(U._gf_engine(f"https://gf/{i}") for i in range(6)), U._gf_engine("https://gf/foglalt"))
    ki = asyncio.run(menet())
    assert all(U.jaratok_elemez(x)["jaratok"] for x in ki)
    assert csucs <= U.GF_ENGINE_PARHUZAM and hivasok.count("https://gf/foglalt") == 2


def test_gyanus_booking_talalathoz_nem_mer_megtakaritast_es_a_majdnem_ugyanannyi_kulfoldi_helyett_magyar():
    """12-07 este, a Leutnant éles próbája (Athén, NOOS Acropolis): Airbnb ID-piac 113 664, magyar 113 695, a Booking-
    „találat” 499 960 (más szállás/szoba) → hamis 386 ezres megtakarítás és egy indonéz link 31 Ft-ért."""
    r = _csomagos_eredmeny()
    r["csomagok"][0]["szallas_arak"] = [
        {"hol": "Airbnb — US piac (Trivago)", "ar_huf": 93_134, "link": "https://t/us", "piac": "US", "figyelem": "adó"},
        {"hol": "Airbnb — ID piac (Trivago)", "ar_huf": 113_664, "link": "https://t/id", "piac": "ID"},
        {"hol": "Airbnb (Trivago, magyar piac)", "ar_huf": 113_695, "link": "https://t/hu"},
        {"hol": "Booking.com (ellenőrizve)", "ar_huf": 499_960, "link": "https://www.booking.com/x"}]
    c = U.ut_kiegeszit(r)["csomagok"][0]
    assert c["foglalas"]["link"] == "https://t/hu" and "megtakaritas" not in c
    # a rendes Booking-felár (Catania Inn: magyar 161 700, Booking 268 065 = 1,66×) továbbra is megtakarítás
    r = _csomagos_eredmeny()
    r["csomagok"][0]["szallas_arak"] = [{"hol": "Hotel weboldala (Trivago, magyar piac)", "ar_huf": 161_700, "link": "https://t/hu"},
                                        {"hol": "Booking.com (ellenőrizve)", "ar_huf": 268_065, "link": "https://www.booking.com/y"}]
    assert U.ut_kiegeszit(r)["csomagok"][0]["megtakaritas"]["huf"] == 268_065 - 161_700


def test_az_osszevet_repulo_sora_kimondja_a_letszamot():
    r = U.ut_kiegeszit(_csomagos_eredmeny())
    assert "64234 Ft (2 főre, oda-vissza)" in U._ut_rovid(r)["ajanlott"]["repulo"]


# ══ 7. CSALÁD, TÁRSASÁG, CSOPORT (12-07 este) ══════════════════════════════════════════════════════════════════
# A Kommandant: „képes legyen 3-4 vagy több fős családnak is találni valamit, kisgyerek, gyerekágy, esetleg mozgásában
# korlátozott személy. Továbbá mondjuk társaságoknak - tehát mondjuk egy baráti társaság, esetleg turistacsoport.”

def test_az_utazok_eletkorral_szobaval_es_tipussal():
    par = U.utazok_norm(2)
    assert (par["ules"], par["szobak"], par["tipus"], par["kisagy"]) == (2, 1, "pár", False) and not U.kulonleges(par)
    cs = U.utazok_norm(2, "6, 1")
    assert cs["gyerekek"] == [6, 1] and (cs["csecsemo"], cs["ules"], cs["fo"]) == (1, 3, 4)
    assert cs["kisagy"] and cs["tipus"] == "család" and U.kulonleges(cs)
    assert U.utazok_szoveg(cs) == "2 felnőtt + 2 gyerek (6 és 1 éves) · kiságy"
    assert not U.utazok_norm(2, [6, 1], kisagy=False)["kisagy"]          # kikapcsolható
    assert U.utazok_norm(2, "9 és 6")["kisagy"] is False                  # nagyobb gyereknél nem kell
    tars = U.utazok_norm(6)
    assert (tars["szobak"], tars["tipus"]) == (3, "társaság") and U.kulonleges(tars)
    assert U.utazok_norm(8, szobak=1)["szobak"] == 1                      # „egy nagy villát”
    # a szobaszám csak akkor kerül a szövegbe, ha megadták (élő próba: „8 felnőtt · 4 szoba”, a Booking 2 apartmant adott)
    assert U.utazok_szoveg(tars) == "6 felnőtt" and U.utazok_szoveg(U.utazok_norm(6, szobak=2)) == "6 felnőtt · 2 szoba"
    assert U.utazok_norm(24)["tipus"] == "csoport"
    assert U.utazok_norm(2, akadalymentes=True)["akadalymentes"] and U.kulonleges(U.utazok_norm(2, akadalymentes="igen"))
    for rossz in ({"gyerekek": "18"}, {"gyerekek": "1,0", "felnott": 1}, {"gyerekek": "x"}):
        with pytest.raises(ValueError):
            U.utazok_norm(rossz.get("felnott", 2), rossz["gyerekek"]) if rossz["gyerekek"] != "x" \
                else U._korok(["x"])


def test_a_legitarsasag_utastipusai_es_a_foglalolink_a_teljes_letszammal():
    u = U.utazok_norm(2, "15,13,8,1")
    assert U.legi_utasok(u, "ryanair") == {"felnott": 2, "tini": 2, "gyerek": 1, "csecsemo": 1}
    assert U.legi_utasok(u, "wizz") == {"felnott": 3, "tini": 0, "gyerek": 2, "csecsemo": 1}
    assert U.legi_utasok(u, "easyjet") == {"felnott": 2, "tini": 0, "gyerek": 3, "csecsemo": 1}
    r = U.ryanair_url("BUD", "CHQ", "2027-04-02", "2027-04-08", u)
    assert "adults=2&teens=2&children=1&infants=1" in r and "tpInfants=1" in r
    assert U.ryanair_url("BUD", "CHQ", "2027-04-02", "", 2) == U.ryanair_url("BUD", "CHQ", "2027-04-02", "", U.utazok_norm(2))
    assert U._wizz_url("BUD", "ATH", "2027-04-06", "", u).endswith("/null/3/2/1/null")
    assert "apax=2&cpax=3&ipax=1" in U._easyjet_url("BUD", "NAP", "2027-04-06", "2027-04-10", u)
    lf = U.legitarsasag_foglalas("Wizz Air", "BUD", "ATH", "2027-04-06", "2027-04-10", u)
    assert lf["link"].endswith("/2027-04-10/3/2/1/null")


def test_a_repulo_vegosszege_a_fizetos_ulesekre_es_a_csecsemodijjal():
    u = U.utazok_norm(2, "6,1")
    u["csecsemo_dij_huf"] = {"ryanair": 10_000, "wizz": 11_000, "_alap": 10_000}
    assert U.repulo_osszeg(30_000, u, "Ryanair") == 30_000 * 3 + 10_000 * 2        # oda-vissza: két csecsemődíj
    assert U.repulo_osszeg(30_000, u, "Wizz Air", ut_db=1) == 90_000 + 11_000
    assert U.repulo_osszeg(30_000, u, "Aegean") == 90_000 + 20_000                 # ismeretlen: az alap díj
    assert U.repulo_osszeg(30_000, 2) == 60_000                                     # a régi hívás változatlan
    # ha az MNB-árfolyam nem jött le, a díj nincs a végösszegben — és a tudnivaló ezt mondja, nem az ellenkezőjét
    u2 = U.utazok_norm(2, "1")
    assert U.repulo_osszeg(30_000, u2, "Ryanair") == 60_000
    assert any("NINCS benne" in t for t in U.tudnivalok(u2, "Ryanair"))


BOOKING_KARTYAK = """# Haniá 29 szállással várja

[![Dreta Suites](https://cf.bstatic.com/x/dreta.jpg)](https://www.booking.com/hotel/gr/dreta-suites.hu.html?aid=1&highlighted_blocks=118_2_0&all_sr_blocks=118_2_0&srpvid=z)

### [

Dreta Suites

](https://www.booking.com/hotel/gr/dreta-suites.hu.html?aid=1)

[Halepá, HaniáLássam a térképen](https://www.booking.com/hotel/gr/dreta-suites.hu.html?aid=1)2,9 km-re a központtólPart közelében

[

9,7 pontos

9,7

Rendkívüli

667 értékelés

](https://www.booking.com/hotel/gr/dreta-suites.hu.html?aid=1)

Ezt javasoljuk csoportjának

#### Deluxe apartman 1 hálószobával

-   Önálló apartman • 1 hálószoba • 1 nappali • 1 fürdőszoba • 1 konyha • 40 m²
    
    2 ágy (1 kanapéágy, 1 franciaágy)
    
-   Ingyenes szállás mindkét gyermekének
    
-   **Ingyenes lemondás**
    

6 éjszaka, 2 felnőtt és 2 gyerek

HUF 226 130

HUF 208 485

Eredeti ár: HUF 226 130. Jelenlegi ár: HUF 208 485.

Tartalmazza az adókat és díjakat

[Lássam a kínálatot](https://www.booking.com/hotel/gr/dreta-suites.hu.html?aid=1)

[![Hyperion City Hotel](https://cf.bstatic.com/x/hyp.jpg)](https://www.booking.com/hotel/gr/hyperion.hu.html?aid=1)

[Kum Kapí, HaniáLássam a térképen](https://www.booking.com/hotel/gr/hyperion.hu.html?aid=1)400 m-re a központtól

9,1 pontos

1 893 értékelés

Ezt javasoljuk csoportjának

2×

#### Háromágyas szoba kilátással a városra

-   4 ágy (2 kanapéágy, 2 franciaágy) • Ingyenes kiságy mindig rendelkezésre áll
-   Reggeli az árban
-   **Ingyenes lemondás**

6 éjszaka, 2 felnőtt és 2 gyerek

HUF 612 060

Ár: HUF 612 060

Tartalmazza az adókat és díjakat

[![Nincs ára](https://cf.bstatic.com/x/n.jpg)](https://www.booking.com/hotel/gr/nincs.hu.html)

9,9 pontos

40 értékelés

A megadott időszakban nem foglalható oldalunkon.
"""


def test_a_booking_kartyaja_a_javasolt_egyseggel_es_a_vegosszeggel():
    """Mérve 12-07, Haniá, 2 felnőtt + 6 és 1 éves: a kártya a létszámra javasolt egységet és a végösszeget adja."""
    k = U.booking_kartyak(BOOKING_KARTYAK)
    assert [x["nev"] for x in k] == ["Dreta Suites", "Hyperion City Hotel"]          # ár nélküli kártya kimarad
    d, h = k
    assert (d["ertekeles"], d["ertekelesek_szama"], d["ar_huf"]) == (9.7, 667, 208_485)  # a jelenlegi ár
    assert d["javaslat"] == "Deluxe apartman 1 hálószobával" and d["egyseg_db"] == 1
    assert d["fekves"] == "Halepá, Haniá, 2,9 km-re a központtól" and d["kep"].endswith("dreta.jpg")
    assert d["gyerek_info"] == "Ingyenes szállás mindkét gyermekének" and d["lemondas"] == "ingyenes lemondás"
    assert d["blokkok"] == {"highlighted_blocks": "118_2_0", "all_sr_blocks": "118_2_0"}
    assert (h["ar_huf"], h["ertekelesek_szama"], h["egyseg_db"], h["tav_km"]) == (612_060, 1893, 2, 0.4)
    assert h["javaslat"].startswith("2× Háromágyas") and "kiságy" in h["kisagy_kartya"] and h["ellatas"] == "Reggeli az árban"
    # 7 éjszakánál a kártyán „1 hét, …” áll (élő próba, 12-07 este)
    het = U.booking_kartyak(BOOKING_KARTYAK.replace("6 éjszaka, 2 felnőtt", "1 hét, 2 felnőtt"))
    assert [x["ar_huf"] for x in het] == [208_485, 612_060] and het[0]["letszam"] == "1 hét, 2 felnőtt és 2 gyerek"


def test_a_kisagy_szabaly_a_szallodaoldalrol():
    van = ("### Kiságyra és pótágyakra vonatkozó szabályzatok\n\n0 és 2 év közöttiek\n\nKiságy kérhető\n\nIngyenes\n\n"
           "3 éves vagy idősebb gyermekek esetén a felnőttek utáni árat számítják fel ezen a szálláson.")
    assert U.kisagy_elemez(van) == {"allapot": "kérhető", "dij": "ingyenes", "gyerek_felnottar_tol": 3}
    assert U.kisagy_elemez("Kiságy kérhető\n\nHUF 4 000 / éjszaka")["dij"] == "HUF 4 000 / éjszaka"
    assert U.kisagy_elemez("Ezen a szálláson nem kérhető kiságy.")["allapot"] == "nincs"
    assert U.kisagy_elemez("Bármilyen korú gyereket szívesen látnak.")["allapot"] == "ismeretlen"


def test_a_felnott_gyerek_bontasu_szoba_is_bekerul_es_elfer_e_a_csalad():
    md = ("[Executive lakosztály](#RD1)\n\n- Vendégek száma:\n  + Felnőttek maximális száma: 2 <br> Gyerekek maximális "
          "száma: 2\n\nÖsszesen\n\nHUF 663 870\n\n[Kétágyas szoba](#RD2)\n\nVendégek maximális száma: 2\n\n"
          "Összesen\n\nHUF 401 270\n")
    t = U.szobak_elemez(md)
    assert [(x["szoba"], x["max_fo"], x.get("max_felnott")) for x in t] == [("Executive lakosztály", 4, 2),
                                                                         ("Kétágyas szoba", 2, None)]
    cs = U.utazok_norm(2, "6,1")
    assert U.befer(t[0], 2, cs) and not U.befer(t[1], 2, cs)
    assert U.befer(t[1], 2, U.utazok_norm(2, "1"))         # a csecsemő a kiságyban: nem számít
    assert not U.befer(t[0], 3, U.utazok_norm(3, "6"))     # 3 felnőtt a 2 felnőttes lakosztályba nem


def test_a_booking_letszam_parameterei():
    u = U.utazok_norm(2, "6,1", akadalymentes=True)
    url = U.booking_kereso_url("Chania", "2027-04-02", "2027-04-08", utazok=u, nflt="hotelfacility=25;review_score=80",
                               order="price")
    assert "group_adults=2&group_children=2&age=6&age=1&no_rooms=1" in url
    assert "nflt=hotelfacility%3D25%3Breview_score%3D80" in url and url.endswith("order=price")
    assert U.booking_kereso_url("X", "2027-04-02", "2027-04-08", 2) == (
        "https://www.booking.com/searchresults.hu.html?ss=X&checkin=2027-04-02&checkout=2027-04-08&group_adults=2"
        "&no_rooms=1&selected_currency=HUF")                                         # a régi hívás változatlan
    h = U.booking_url("https://www.booking.com/hotel/gr/x.hu.html?aid=1", "2027-04-02", "2027-04-08", utazok=u,
                      extra={"highlighted_blocks": "1_2"})
    assert h.endswith("age=6&age=1&no_rooms=1&selected_currency=HUF&highlighted_blocks=1_2") and "aid=" not in h
    assert U._trivago_letszam(u) == {"adults": 2, "rooms": 1, "children": 2, "children_ages": "6-1"}
    assert U._trivago_letszam(U.utazok_norm(16))["rooms"] == 6                     # a Trivago legfeljebb 6 szobát vesz


def _kartya_md(*sorok):
    """Booking-kártyák: (név, értékelés, db, ár, javaslat, kiságy-sor)."""
    ki = ["# Találatok\n"]
    for nev, ert, db, ar, jav, kis in sorok:
        slug = nev.lower().replace(" ", "-")
        ki.append(f"[![{nev}](https://cf/{slug}.jpg)](https://www.booking.com/hotel/gr/{slug}.hu.html?aid=1)\n\n"
                  f"[HaniáLássam a térképen](https://x)0,5 km-re a központtól\n\n{str(ert).replace('.', ',')} pontos\n\n"
                  f"{db} értékelés\n\nEzt javasoljuk csoportjának\n\n#### {jav}\n\n-   2 ágy (2 franciaágy){kis}\n\n"
                  f"6 éjszaka, 2 felnőtt és 2 gyerek\n\nÁr: HUF {ar}\n\nTartalmazza az adókat és díjakat\n")
    return "\n".join(ki)


def test_csaladi_szallas_a_booking_csoportos_keresojebol_kisagy_nelkul_kiesik(monkeypatch):
    """Gyerekkel a jelöltek a Booking keresőjéből (javasolt egység, végösszeg); ahol a szállodaoldal szerint nincs
    kiságy, kiesik, és a szint következő jelöltje jön; az akadálymentes szűrő és az életkorok a kérésben."""
    md = _kartya_md(("Alfa", 9.5, 300, 150000, "Családi szoba", ""), ("Beta", 9.4, 200, 160000, "Apartman", ""),
                    ("Gamma", 9.6, 500, 240000, "Lakosztály", ""), ("Delta", 9.2, 150, 250000, "Családi szoba", ""),
                    ("Epszilon", 9.8, 800, 400000, "Villa", " • Ingyenes kiságy mindig rendelkezésre áll"),
                    ("Zeta", 9.0, 100, 420000, "Villa", ""), ("Eta", 9.9, 10, 100000, "Kevés értékelés", ""),
                    ("Theta", 8.0, 900, 90000, "Gyenge", ""), ("Jota", 9.1, 120, 230000, "Apartman", ""),
                    ("Kappa", 9.3, 900, 80000, "Szoba 2 külön ággyal - közös használatú fürdőszobával", ""))
    kert = []

    async def render(url, *a, **k):
        kert.append(url)
        if "searchresults" in url:
            return "", md
        if "/alfa." in url:
            return "", "Ezen a szálláson nem kérhető kiságy."
        return "", "Kiságy kérhető\n\nIngyenes"
    monkeypatch.setattr(U, "_render", render)
    u = U.utazok_norm(2, "6,1", akadalymentes=True)
    r = asyncio.run(U.szallasok_csoport("Chania", "2027-04-02", "2027-04-08", u))
    kereso = [x for x in kert if "searchresults" in x]
    assert len(kereso) == 2 and any("order=price" in x for x in kereso)
    assert all("age=6&age=1" in x and "hotelfacility%3D25" in x and "review_score%3D80" in x for x in kereso)
    nevek = {j["nev"] for lista in r["szintek"].values() for j in lista}
    assert "Alfa" not in nevek and r["kiesett_kisagy_nelkul"] == ["Alfa"]
    assert not nevek & {"Eta", "Theta", "Kappa"}                 # kevés értékelés / 8,5 alatt / közös fürdő
    assert [x["nev"] for x in r["hostel_jellegu"]] == ["Kappa"]
    j = next(j for lista in r["szintek"].values() for j in lista if j["nev"] == "Epszilon")
    assert j["kisagy"]["allapot"] == "kérhető" and "akadalymentes" in j and j["javaslat"] == "Villa"
    assert j["booking_ellenorzes"]["booking_ar_huf"] == 400_000 and "age=6&age=1" in j["booking_ellenorzes"]["booking"]
    assert not any("/epszilon." in x for x in kert)            # a kártyán álló kiságy elég, nincs külön lap
    assert r["utazok"]["fo"] == 4 and r["ejszaka"] == 6


def test_turistacsoport_30_fo_folott_szobaar_szor_szobak_becsles(monkeypatch):
    md = _kartya_md(("Alfa", 9.5, 300, 100000, "Kétágyas szoba", ""))
    kert = []

    async def render(url, *a, **k):
        kert.append(url)
        return "", md
    monkeypatch.setattr(U, "_render", render)
    u = U.utazok_norm(40)
    r = asyncio.run(U.szallasok_csoport("Roma", "2027-04-02", "2027-04-08", u))
    assert all("group_adults=2" in x and "no_rooms=1" in x for x in kert)
    j = r["szintek"]["takarékos"][0]
    assert j["booking_ellenorzes"]["booking_ar_huf"] == 2_000_000 and j["javaslat"].startswith("20× ")
    assert "becsles" in r and "becsles" in j
    assert any("Csoport (40 fő)" in t for t in U.tudnivalok(u, "Ryanair"))
    assert any("BECSLÉS" in t for t in U.tudnivalok(u, "Ryanair"))


def test_csaladi_ut_a_teljes_letszammal_csecsemodijjal_es_tudnivalokkal(monkeypatch, memtar):
    """A teljes `ut` gyerekkel: a repülő a fizetős ülésekre + csecsemődíj, a link a teljes létszámmal, a szállás a
    Booking csoportos keresőjéből (több egységnél nincs piaci összevetés), a válaszban a létszám és a tudnivalók."""
    kapott = {}

    async def rugalmas(honnan, hova, tol, ig, min_ej, max_ej, felnott, mind, utazok=None):
        kapott["rugalmas"] = utazok
        link = U.ryanair_url("BUD", "CHQ", "2027-04-02", "2027-04-08", utazok)
        return {"legjobb": [{"honnan": "BUD", "oda": "2027-04-02", "vissza": "2027-04-08", "oda_indul": "06:30",
                             "vissza_indul": "21:05", "ar_fo_huf": 30_000, "foglalas": link}],
                "minden_legitarsasag": {"mod": "x", "ablakok": [
                    {"honnan": "BUD", "oda": "2027-04-02", "vissza": "2027-04-08", "forras": "https://gf",
                     "legolcsobb": {"ar_fo_huf": 30_000, "legitarsasag": "Ryanair", "atszallas": 0, "indul": "06:30"}}]}}

    async def szallasok_csoport(hely, ci, co, utazok, min_e=8.5):
        kapott["szallas"] = utazok

        def x(nev, ar, szint, egyseg):
            return {"nev": nev, "trivago_id": None, "forras": "booking", "hostel": False, "ertekeles": 9.5,
                    "ertekelesek_szama": 400, "fekves": "Haniá, 0,5 km-re a központtól", "kep": None, "szint": szint,
                    "javaslat": ("2× Háromágyas szoba" if egyseg == 2 else "Családi szoba"), "egyseg_db": egyseg,
                    "kisagy": {"allapot": "kérhető", "dij": "ingyenes"},
                    "booking_ellenorzes": {"allapot": "foglalhato", "booking_ar_huf": ar, "booking": f"https://b/{nev}"}}
        return {"szintek": {"takarékos": [x("Alfa", 200_000, "takarékos", 1)],
                            "kényelmes": [x("Beta", 400_000, "kényelmes", 2)]}}

    arb_hivas = []

    async def arbitrazs(nev, ci, co, felnott, piacok, trivago_id=None, utazok=None):
        arb_hivas.append((nev, utazok))
        return {"piacok": [{"piac": "TR", "legolcsobb": {"elado": "Agoda", "ar_huf": 180_000, "link": "https://t/tr"}},
                           {"piac": "HU", "legolcsobb": {"elado": "Agoda", "ar_huf": 195_000, "link": "https://t/hu"}},
                           {"piac": "IN", "legolcsobb": {"elado": "X", "ar_huf": 50_000, "link": "https://t/in"}}]}

    async def dijak(u):
        u["csecsemo_dij_huf"] = {"ryanair": 10_000, "_alap": 10_000}
    monkeypatch.setattr(U, "rugalmas", rugalmas)
    monkeypatch.setattr(U, "szallasok_csoport", szallasok_csoport)
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)
    monkeypatch.setattr(U, "csecsemo_dijak", dijak)
    v = json.loads(asyncio.run(U.vegrehajt({**UT_KERES, "hova": "CHQ", "hely": "Chania", "honnan": "BUD",
                                            "gyerekek": "6,1"})))
    assert kapott["rugalmas"]["gyerekek"] == [6, 1] and kapott["szallas"]["csecsemo"] == 1
    assert v["utazok_szoveg"] == "2 felnőtt + 2 gyerek (6 és 1 éves) · kiságy"
    rep = v["csomagok"][0]["repulo"]
    assert rep["ar_osszes_huf"] == 30_000 * 3 + 10_000 * 2
    assert "infants=1" in rep["legitarsasag_link"] and "children=1" in rep["legitarsasag_link"]
    assert [n for n, _ in arb_hivas] == ["Alfa"] and arb_hivas[0][1]["gyerekek"] == [6, 1]   # „2×” → nincs piac
    alfa = next(c for c in v["csomagok"] if c["szallas"] == "Alfa")
    assert all(x["ar_huf"] >= 100_000 for x in alfa["szallas_arak"])          # az 50 ezres piaci ár gyanús: kimarad
    assert alfa["javaslat"] == "Családi szoba" and alfa["kisagy"]["dij"] == "ingyenes"
    assert any("Csecsemő" in t and "~10 000 Ft/út, a végösszegben benne van" in t for t in v["tudnivalok"])
    assert any("Ryanair: 12 év alatti" in t for t in v["tudnivalok"])
    a = v["ajanlott_csomag"]
    assert a["utazok_szoveg"].startswith("2 felnőtt + 2 gyerek") and a["javaslat"]
    rovid = U._ut_rovid(v)
    assert "(2 felnőtt + 2 gyerek, oda-vissza)" in rovid["ajanlott"]["repulo"]
    assert U.ut_lista()[0]["utazok_szoveg"] == v["utazok_szoveg"]


def test_akadalymentes_tudnivalok_a_legitarsasag_segitseg_oldalaval():
    t = U.tudnivalok(U.utazok_norm(2, akadalymentes=True), "Wizz Air")
    assert any("1107/2006/EK" in x and "48 órával" in x and "wizzair.com" in x for x in t)
    assert any("Akadálymentesített" in x for x in t)
    assert not U.tudnivalok(U.utazok_norm(2), "Ryanair")


def test_hibas_gyerek_eletkor_ertheto_hibat_ad():
    v = json.loads(asyncio.run(U.vegrehajt({**UT_KERES, "gyerekek": "19"})))
    assert "hibás paraméter" in v["error"] and "0–17" in v["error"]


@pytest.mark.parametrize("uzenet", ["Turistacsoportot viszünk Rómába májusban, 25 fő",
                                    "Négyen mennénk a családdal, két kisgyerekkel nyaralni",
                                    "Baráti társasággal elmennénk Horvátországba egy hétre"])
def test_csaladi_es_csoportos_mondat_is_betolti_az_utazast(uzenet):
    import re
    import unicodedata
    from feldwebel import eszkoz_ut
    norm = "".join(c for c in unicodedata.normalize("NFKD", uzenet.lower()) if not unicodedata.combining(c))
    assert re.search(eszkoz_ut.KATEGORIAK["web_melyebb"]["minta"], norm)


def test_rugalmas_a_legjobb_google_ablak_szomszedos_napjai(monkeypatch):
    """12-08, a Kommandant: „a chatgpt minden eszköz nélkül jobb repjegyet talált 3 ezer forinttal”. BUD–ATH, április:
    a Ryanair-naptár legjobb ablaka ápr. 6–11. (a 6–12. a Ryanairnél drága, ezért nem került a Google elé), a Wizz
    viszont 6–12-én olcsóbb (23 680 vs 25 164 Ft/fő). A szomszédos napok kerese megtalálja."""
    async def honap(honnan, hova, h):
        return ({"2027-04-06": {"ar_fo_huf": 14000, "indul": "18:30"}} if honnan == "BUD" else
                {"2027-04-11": {"ar_fo_huf": 14654, "indul": "22:10"}, "2027-04-12": {"ar_fo_huf": 23973, "indul": "22:10"}})
    gf = _gf_hamis({("2027-04-06", "2027-04-11"): (25_164, "Wizz Air"), ("2027-04-06", "2027-04-12"): (23_680, "Wizz Air")})
    monkeypatch.setattr(U, "_ryanair_honap", honap)
    monkeypatch.setattr(U, "_gf_ablak", gf)
    v = asyncio.run(U.rugalmas("BUD", "ATH", "2027-04-01", "2027-04-30", 3, 6, felnott=2))
    assert ("BUD", "2027-04-06", "2027-04-12") in gf.hivott
    leg = v["legolcsobb_osszesen"]
    assert (leg["oda"], leg["vissza"], leg["legolcsobb"]["ar_fo_huf"]) == ("2027-04-06", "2027-04-12", 23_680)
    assert "szomszédai" in v["minden_legitarsasag"]["mod"]
    # az éjszakaszám-határon és az időszakon kívülre nem lép
    sz = U._szomszed_ablakok({"honnan": "BUD", "oda": "2027-04-01", "vissza": "2027-04-07"}, "2027-04-01",
                             "2027-04-30", 3, 6, set(), 10)
    assert all(o >= "2027-04-01" for _, o, _ in sz) and ("BUD", "2027-04-01", "2027-04-08") not in sz
