"""ITTHON (2026-11-30, Opus-prompt 12/4) — a magyar „itt és most” réteg, hálózat nélkül (hamis forrásokkal).

  1. szándék (LLM nélkül), a hamis riasztások nélkül („kód”, Kassza-riasztás, a Bridge futára, M3-as metró);
  2. HungaroMet: a kiadás szerkezete, az ismeretlen szerkezet „ismeretlen”, a meteorológus szövege SZÓ SZERINT;
  3. üzemanyag: az EU Oil Bulletin magyar sora, a forint-átszámítás „becsült”, a hiba „ismeretlen”, sosem nulla;
  4. BKK: kulcs nélkül nincs hívás; kulccsal a zavar és az indulás a hivatalos leírás szerint; a kulcs sehol nem látszik;
  5. a nem bekötött témák (MÁV, Útinform, patika): kimondott ok és link, hálózati hívás nélkül;
  6. a HELY ŐRE: a kimenő kérésben nincs a kerületnél pontosabb hely (irányítószám, házszámos cím, koordináta);
  7. a Feldwebel köre: halasztva, a szándékra előtöltve, a plafon alatt; kínai modell is kaphatja;
  8. három IDEIGLENES próbakérdés.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import zipfile
from datetime import datetime, timezone

import pytest

import itthon as I

MOST = datetime(2026, 11, 30, 4, 42, tzinfo=timezone.utc)      # 05:42 Budapesten


def _run(c):
    return asyncio.run(c)


# ══ hamis források ═══════════════════════════════════════════════════════════════════════════════════════════════

def _xml(tipus="wa", teruletek=(("101", "Budapest"), ("1318", "Vecsési")), extra="", level="no", expires="visszavonásig",
         issued="2026-11-30 05:26 (04:26 UTC)") -> bytes:
    t = "".join(f'<msgArea code="{k}">{n}</msgArea>' for k, n in teruletek)
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><?xml-stylesheet href="alert.xsl" type="text/xsl"?>'
            f'<msg><issued code="2026-11-30 04:26:11">{issued}</issued><expires>{expires}</expires>'
            f'<sender>HungaroMet Nonprofit Zrt.</sender><status>actual</status><msgType code="{tipus}">x</msgType>'
            f'<lang>hu</lang><identifier>{tipus}20261130042611_SDV5</identifier><note>Riasztás</note>'
            f'<leveloverone>{level}</leveloverone><msgImages><msgImg code="a" name="ts">x.png</msgImg></msgImages>'
            f'<eventtypes><eventtype code="a" name="ts">Zivatar</eventtype><eventtype code="d" name="fzra">Ónos eső'
            f'</eventtype></eventtypes><msgAreas>{t}</msgAreas>{extra}</msg>').encode("utf-8")


#: a 11-30-i valódi iRhh-szöveg (ISO-8859-2, CRLF) — a mintája a HungaroMet kiadásának
IRHH = ("Figyelmeztető előrejelzés Magyarország területére\r\n2026.11.30. hétfő éjfélig\r\n\r\nKritériumokat elérő "
        "veszélyes időjárási jelenség nem valószínű.\r\n\r\nA hajnali órákban keleten foltokban képződött (sűrű) köd a "
        "délelőtt folyamán várhatóan feloszlik.\r\n\r\n2026.11.30. 05:23\r\nHungaroMet Nonprofit Zrt.").encode("iso-8859-2")


def _zip(nev: str, b: bytes) -> bytes:
    k = io.BytesIO()
    with zipfile.ZipFile(k, "w") as z:
        z.writestr(nev, b)
    return k.getvalue()


def _lista(*nevek) -> bytes:
    return ("<html><body>" + "".join(f'<a href="{n}">{n}</a> 2026-11-30 05:28' for n in nevek)
            + "</body></html>").encode()


def _wob(hu=(1555.2283, 1859.9312, 1859.9, 1665.5, None, 1129.586), datum=datetime(2026, 11, 23)) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["in EUR", "Euro-super 95  (I)", "Gas oil automobile", "Heating gas oil", "Fuel oil", "Fuel oil >1%",
               "LPG motor fuel"])
    ws.append([datum, "1000 l", "1000 l", "1000 l", "t", "t", "1000 l"])
    ws.append(["Austria", 1570, 1986, 1680.92, None, None, None])
    if hu is not None:
        ws.append(["Hungary", *hu])
    k = io.BytesIO()
    wb.save(k)
    return k.getvalue()


WOB_HTML = (b'<a href="/document/download/264c2d0f-f161-4ea3-a777-78faae59bea0_en?filename=Weekly%20Oil%20Bulletin%20'
            b'Weekly%20prices%20with%20Taxes%20-%202026-09-21.xlsx">Download (16.53 KB - XLSX)</a>')


class Halo:
    """Hamis HTTP: URL-előtag → (status, törzs) vagy kivétel; minden hívást feljegyez (url, params)."""

    def __init__(self, valaszok: dict):
        self.valaszok, self.hivasok = valaszok, []

    async def __call__(self, url, params, ido):
        self.hivasok.append((url, list(params.items()) if isinstance(params, dict) else list(params or [])))
        for elotag in sorted(self.valaszok, key=len, reverse=True):
            if url.startswith(elotag):
                v = self.valaszok[elotag]
                if isinstance(v, BaseException):
                    raise v
                return v
        return 404, b"nincs"


def _idojaras_halo(**csere) -> dict:
    v = {
        I.ODP + "wahx/": (200, _lista("wahx20261129_2038.xml.zip", "wahx20261130_0426.xml.zip")),
        I.ODP + "wahx/wahx20261130_0426": (200, _zip("wahx20261130_0426.xml", _xml("wa"))),
        I.ODP + "wbhx/": (200, _lista("wbhx20261130_0426.xml.zip")),
        I.ODP + "wbhx/wbhx": (200, _zip("w.xml", _xml("wb", (("13", "Pest"),), expires="20261130"))),
        I.ODP + "wchx/": (200, _lista("wchx20261130_0426.xml.zip")),
        I.ODP + "wchx/wchx": (200, _zip("w.xml", _xml("wc", (("13", "Pest"),), expires="20261201"))),
        I.ODP + "iRhh/txt/": (200, _lista("iRhh20261129_2037.txt.zip", "iRhh20261130_0423.txt.zip")),
        I.ODP + "iRhh/txt/iRhh20261130_0423": (200, _zip("iRhh20261130_0423.txt", IRHH)),
    }
    v.update(csere)
    return v


@pytest.fixture
def halo(monkeypatch):
    I._TAR.clear()
    monkeypatch.delenv("BKK_API_KEY", raising=False)

    def keszit(valaszok, mnb=(385.12, "2026-11-30")):
        h = Halo(valaszok)
        monkeypatch.setattr(I, "_HTTP", h)

        async def _mnb():
            return mnb
        monkeypatch.setattr(I, "_mnb_eur", _mnb)
        return h
    return keszit


def _hiv(args, kor=None):
    return json.loads(_run(I.hiv(args, kor=kor, most=MOST)))


# ══ 1. SZÁNDÉK ═══════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, kell", [
    ("Lesz ma zivatar? Van riasztás?", ["idojaras"]),
    ("milyen idő lesz holnap Budapesten", ["idojaras"]),
    ("ónos eső jön?", ["idojaras"]),
    ("mennyi most a benzin?", ["uzemanyag"]),
    ("drága lett a gázolaj, tankoljak ma?", ["uzemanyag"]),
    ("késik a 200E busz?", ["bkk_zavar"]),
    ("mikor jön a következő villamos a Határ útnál?", ["bkk_indulas"]),
    ("van zavar a BKK-nál?", ["bkk_zavar"]),
    ("késik az Intercity Debrecenbe?", ["vonat"]),
    ("dugó van az M0-n?", ["utinfo"]),
    ("hol van ügyeletes patika ma éjjel?", ["patika"]),
    ("az M3-as metró jár?", ["bkk_zavar"]),
    # nem ennek a rétegnek szól
    ("a kód tölti elő a kategóriát", []),
    ("állítsd be a Kassza riasztási küszöbét", []),
    ("a futár fut a gépemen?", []),
    ("mi a helyzet a forinttal?", []),
    ("írj levelet Lacinak", []),
    ("ez a szabály a szerződésre is vonatkozik?", []),
    ("az M1-es MacBook elég gyors?", []),
])
def test_a_szandek(szoveg, kell):
    assert I.szandek(szoveg) == kell


# ══ 2. HungaroMet ════════════════════════════════════════════════════════════════════════════════════════════════

def test_az_ures_kiadas_ismert_szerkezet():
    d = I.figyelmeztetes_xml(_xml())
    assert d["ismert_ures"] and d["teruletek"]["101"] == "Budapest" and d["jelensegek"]["d"] == "Ónos eső"
    assert d["issued"].startswith("2026-11-30 05:26") and d["expires"] == "visszavonásig"


@pytest.mark.parametrize("xml, mi", [
    (_xml(extra='<warning area="101" event="a" level="2"/>'), "warning"),
    (_xml(level="yes"), None),
    (_xml(teruletek=(("101", "Budapest"),)).replace(b'<msgArea code="101">', b'<msgArea code="101" level="2">'),
     "msgAreas/msgArea"),
])
def test_ismeretlen_szerkezet_nem_ures(xml, mi):
    d = I.figyelmeztetes_xml(xml)
    assert not d["ismert_ures"]
    if mi:
        assert mi in d["ismeretlen_elemek"]


def test_doctype_es_entitas_elutasitva():
    with pytest.raises(I.ForrasHiba):
        I.figyelmeztetes_xml(b'<?xml version="1.0"?><!DOCTYPE msg [<!ENTITY a "x">]><msg>&a;</msg>')


def test_az_idojaras_rendben_es_a_szoveg_szo_szerint(halo):
    h = halo(_idojaras_halo())
    d = _hiv({"tema": ["idojaras"]})
    b = d["retegek"][0]
    assert b["allapot"] == "rendben" and b["hivatkozas"] == I.ODP_HIVATKOZAS
    v = d["valasz"]
    assert "Riasztás (most és a következő 3 óra, járási szint): nincs jelölt terület — Budapest sem" in v
    assert "MA (megyei szint): nincs jelölt terület az országban" in v and "érvényes: 2026-11-30" in v
    # a meteorológus szövege VÁLTOZTATÁS NÉLKÜL: minden sora betűre megvan
    eredeti = IRHH.decode("iso-8859-2").replace("\r\n", "\n").split("\n")
    assert b["szo_szerint"].split("\n") == eredeti
    for sor in eredeti:
        assert sor in v
    assert "Adatbázis: Meteorológiai Adattár, HungaroMet Nonprofit Zrt." in v
    # a legfrissebb kiadás jön (a lista régebbit is mutat)
    assert any(u.endswith("wahx20261130_0426.xml.zip") for u, _ in h.hivasok)
    assert not any("wahx20261129" in u for u, _ in h.hivasok)
    # mikori, honnan, becsült-e
    assert "riasztas, ma, holnap kiadva 2026-11-30 05:26 (04:26 UTC)" in b["adat_ideje"]
    assert b["lekerdezve"] == "2026-11-30 04:42 UTC" and b["becsult"].startswith("nem")


def test_az_ismeretlen_szerkezet_ismeretlen_es_a_naplo_csak_a_nevet_irja(halo, caplog):
    titkos = "TARTALOM-Budapest-zivatar-2-fok"
    halo(_idojaras_halo(**{I.ODP + "wahx/wahx20261130_0426": (
        200, _zip("w.xml", _xml(extra=f'<warning area="101">{titkos}</warning>', level="yes")))}))
    with caplog.at_level(logging.WARNING, logger="itthon"):
        d = _hiv({"tema": ["idojaras"]})
    v = d["valasz"]
    assert "Riasztás (most és a következő 3 óra, járási szint): ismeretlen — a kiadásban figyelmeztetés-adat van" in v
    assert I.METHU_TERKEP in v and "szó szerint, változtatás nélkül" in v
    assert "warning" in caplog.text and titkos not in caplog.text and titkos not in v


def test_lejart_kiadas_ismeretlen(halo):
    halo(_idojaras_halo(**{I.ODP + "wbhx/wbhx": (200, _zip("w.xml", _xml("wb", (("13", "Pest"),),
                                                                         expires="20261129")))}))
    v = _hiv({"tema": ["idojaras"]})["valasz"]
    assert "MA (megyei szint): ismeretlen — a legfrissebb kiadás" in v and "lejárt (2026-11-29)" in v


def test_minden_forras_kiesik_ismeretlen_es_nem_nulla(halo):
    halo({I.ODP: ConnectionError("https://odp.met.hu/?key=TITOK")})
    d = _hiv({"tema": ["idojaras"]})
    b = d["retegek"][0]
    assert b["allapot"] == "ismeretlen" and "ismeretlen" in d["valasz"]
    assert "TITOK" not in d["valasz"] and " 0 " not in d["valasz"]


# ══ 3. ÜZEMANYAG ══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_wob_magyar_sora():
    datum, arak = I.wob_hu(_wob())
    assert datum.isoformat() == "2026-11-23"
    assert arak == {"Euro-super 95 (benzin)": 1555.2283, "gázolaj": 1859.9312, "autógáz (LPG)": 1129.586}


def test_uzemanyag_eur_es_becsult_forint(halo):
    h = halo({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, _wob())})
    d = _hiv({"tema": ["uzemanyag"]})
    b, v = d["retegek"][0], d["valasz"]
    assert b["allapot"] == "rendben" and b["adat_ideje"] == "2026-11-23 hete"
    assert "Euro-super 95 (benzin): 1,555 EUR/l (≈ 599 Ft/l*)" in v and "gázolaj: 1,860 EUR/l (≈ 716 Ft/l*)" in v
    assert "becsült" in v and "MNB 2026-11-30" in v and "nem egy kút ára" in v
    assert b["becsult"].startswith("az EUR-ár nem") and I.WOB_HIVATKOZAS in v
    assert h.hivasok[1][0].startswith("https://energy.ec.europa.eu/document/download/264c2d0f")


def test_uzemanyag_mnb_nelkul_a_forint_ismeretlen(halo):
    halo({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, _wob())}, mnb=None)
    v = _hiv({"tema": ["uzemanyag"]})["valasz"]
    assert "A forintár ismeretlen" in v and "Ft/l" not in v.split("A forintár")[0]


@pytest.mark.parametrize("xlsx", [_wob(hu=None), _wob(hu=(0, 0, 0, 0, None, 0)), b"nem xlsx"])
def test_uzemanyag_hibas_tabla_ismeretlen_nem_nulla(halo, xlsx):
    halo({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, xlsx)})
    d = _hiv({"tema": ["uzemanyag"]})
    assert d["retegek"][0]["allapot"] == "ismeretlen"
    assert "ismeretlen" in d["valasz"] and "0,000 EUR" not in d["valasz"]


def test_uzemanyag_regi_adat_kimondva(halo):
    halo({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (
        200, _wob(datum=datetime(2026, 11, 2)))})
    assert "Figyelem: 28 napos adat." in _hiv({"tema": ["uzemanyag"]})["valasz"]


# ══ 4. BKK ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_bkk_kulcs_nelkul_nincs_hivas(halo):
    h = halo({})
    d = _hiv({"tema": ["bkk_zavar", "bkk_indulas"], "megallo": "Határ út"})
    assert h.hivasok == []
    for b in d["retegek"]:
        assert b["allapot"] == "nincs_bekotve" and I.BKK_KULCSKERES in b["teendo"]
    assert "NINCS BEKÖTVE" in d["valasz"] and "ismeretlen — nincs BKK API-kulcs" in d["valasz"]


KULCS = "bkk-teszt-kulcs-TITKOS-123"

ALERTS = {"code": 200, "currentTime": 1796013720000, "text": "OK", "version": 4, "status": "OK", "data": {
    "class": "entryWithReferences", "limitExceeded": False,
    "entry": {"alertIds": ["BKK_bkkinfo-1"], "routeIds": [], "stopIds": []},
    "references": {"alerts": {"BKK_bkkinfo-1": {
        "id": "BKK_bkkinfo-1", "header": {"translations": {"hu": "Pótlóbusz a 3-as villamos helyett", "en": "x"}},
        "description": {"translations": {"hu": "..."}}, "start": 1795960000, "end": 1796100000,
        "routeIds": ["BKK_3030"], "stopIds": [], "modifiedTime": 1795960000, "timestamp": 1795960000,
        "vehicleRouteTypes": [], "routes": []}},
        "routes": {"BKK_3030": {"id": "BKK_3030", "shortName": "3"}}}}}

KERES = {"code": 200, "currentTime": 1796013720000, "text": "OK", "version": 4, "status": "OK", "data": {
    "class": "entryWithReferences", "limitExceeded": False, "entry": {"stopIds": ["BKK_F01", "BKK_F02"]},
    "references": {"stops": {"BKK_F01": {"id": "BKK_F01", "name": "Határ út"},
                             "BKK_F02": {"id": "BKK_F02", "name": "Határ út M"}}}}}

INDUL = {"code": 200, "currentTime": 1796013720000, "text": "OK", "version": 4, "status": "OK", "data": {
    "class": "entryWithReferences", "limitExceeded": False,
    "entry": {"stopId": "BKK_F01", "alertIds": [], "nearbyStopIds": [], "routeIds": [], "stopTimes": [
        {"tripId": "T1", "departureTime": 1796013900, "predictedDepartureTime": 1796014020, "stopHeadsign": "Kőbánya",
         "serviceDate": "20261130", "alertIds": [], "mayRequireBooking": False, "wheelchairAccessible": True},
        {"tripId": "T2", "departureTime": 1796014500, "stopHeadsign": "Népliget", "serviceDate": "20261130",
         "alertIds": [], "mayRequireBooking": False, "wheelchairAccessible": True}]},
    "references": {"trips": {"T1": {"id": "T1", "routeId": "R1"}, "T2": {"id": "T2", "routeId": "R2"}},
                   "routes": {"R1": {"id": "R1", "shortName": "42"}, "R2": {"id": "R2", "shortName": "99"}}}}}


def _j(d) -> tuple[int, bytes]:
    return 200, json.dumps(d).encode()


def test_bkk_zavarok_kulccsal_es_a_kulcs_sehol(halo, monkeypatch, caplog):
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    h = halo({I.BKK_API + "alert-search": _j(ALERTS)})
    with caplog.at_level(logging.DEBUG):
        d = _hiv({"tema": ["bkk_zavar"], "jarat": "3"})
    b, v = d["retegek"][0], d["valasz"]
    assert b["allapot"] == "rendben" and "• Pótlóbusz a 3-as villamos helyett [3]" in v
    assert "2026-11-29" in v and "(a FUTÁR szerverideje)" in b["adat_ideje"] and b["becsult"].startswith("nem")
    assert I.BKK_HIVATKOZAS in v
    url, params = h.hivasok[0]
    assert ("key", KULCS) in params and ("query", "3") in params
    assert KULCS not in json.dumps(d, ensure_ascii=False) and KULCS not in caplog.text


def test_bkk_401_ismeretlen_kulcs_nelkuli_okkal(halo, monkeypatch):
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    halo({I.BKK_API: (401, b'{"code":401}')})
    d = _hiv({"tema": ["bkk_zavar"]})
    assert d["retegek"][0]["allapot"] == "ismeretlen" and "HTTP 401" in d["valasz"]
    assert KULCS not in d["valasz"]


def test_bkk_indulasok_becsles_es_menetrend(halo, monkeypatch):
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    h = halo({I.BKK_API + "search": _j(KERES), I.BKK_API + "arrivals-and-departures-for-stop": _j(INDUL)})
    d = _hiv({"tema": ["bkk_indulas"], "megallo": "Határ út"})
    v = d["valasz"]
    assert "Határ út — indulások a következő 40 percben:" in v
    assert "• 42 → Kőbánya: 05:47 (valós idejű becslés, +2 perc a menetrendhez)" in v
    assert "• 99 → Népliget: 05:55 (menetrend szerint)" in v
    assert d["retegek"][0]["becsult"].startswith("igen")
    # a pontos névegyezés (Határ út) jön, nem a „Határ út M”
    assert [p for k, p in h.hivasok[1][1] if k == "stopId"] == ["BKK_F01"]


@pytest.mark.parametrize("megallo", ["Minta utca 12", "1051 Budapest", "47.4979, 19.0402"])
def test_a_cimes_megallo_el_sem_indul(halo, monkeypatch, megallo):
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    h = halo({I.BKK_API: _j(KERES)})
    d = _hiv({"tema": ["bkk_indulas"], "megallo": megallo})
    assert h.hivasok == [] and "lakóhely-szabály" in d["valasz"]


def test_megallo_nelkul_visszakerdez_es_a_zavar_jon(halo):
    halo({})
    d = _hiv({}, kor={"text": "mikor jön a következő busz?"})
    assert d["temak"] == ["bkk_zavar"] and "a megálló NEVE kell" in d["valasz"]


# ══ 5. NEM BEKÖTÖTT TÉMÁK ═════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("tema, szo", [("vonat", "igénybejelentő űrlappal"), ("utinfo", "csak regisztrációval"),
                                       ("patika", "adatbázis-szerű feldolgozása")])
def test_a_nem_bekotott_tema_kimondva_halozat_nelkul(halo, tema, szo):
    h = halo({})
    d = _hiv({"tema": [tema]})
    b = d["retegek"][0]
    assert h.hivasok == [] and b["allapot"] == "nincs_bekotve" and szo in b["ok"] and b["link"].startswith("https://")
    assert "ismeretlen — a Bridge nem olvassa" in d["valasz"]


# ══ 6. A HELY ŐRE ════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("url, params", [
    ("https://x.hu/a?q=1051", None), ("https://x.hu/a", [("query", "Minta utca 12")]),
    ("https://x.hu/a", [("lat", "47.50")]), ("https://x.hu/a", {"q": "47.4979 19.0402"}),
    ("https://x.hu/Minta_setany_32/", None),
])
def test_a_hely_or_elutasit(url, params):
    with pytest.raises(I.HelyHiba):
        I.kimeno_ellenor(url, params)


@pytest.mark.parametrize("url, params", [
    (I.ODP + "wbhx/wbhx20261130_1129.xml.zip", None), (I.WOB_TARTALEK, None),
    (I.BKK_API + "arrivals-and-departures-for-stop", [("key", "1051-xx"), ("stopId", "BKK_F01234"),
                                                       ("minutesAfter", "40"), ("time", "1796013720")]),
    (I.BKK_API + "search", [("query", "Határ út M")]),
])
def test_a_hely_or_atengedi_a_hivatalos_kereseket(url, params):
    I.kimeno_ellenor(url, params)


def test_a_kommandant_cimet_tartalmazo_kerdese_sem_visz_ki_helyet(halo, monkeypatch):
    """A szöveg a lakóhely-szabály szerint: a réteg magától semmilyen helyet nem küld — a kérdésben álló cím (itt
    kitalált) egyik kimenő kérésben sincs, és minden kimenő kérés átmegy az őrön."""
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    v = _idojaras_halo()
    v.update({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, _wob()),
              I.BKK_API + "alert-search": _j(ALERTS)})
    h = halo(v)
    kerdes = "A Minta utca 12-ben lakom (1051 Budapest, XVIII. kerület): lesz vihar, mennyi a benzin, van BKK-zavar?"
    d = _hiv({}, kor={"text": kerdes})
    assert set(d["temak"]) == {"idojaras", "uzemanyag", "bkk_zavar"}
    assert h.hivasok
    for url, params in h.hivasok:
        I.kimeno_ellenor(url, params)
        lapos = url + " " + json.dumps(params, ensure_ascii=False)
        assert "Minta" not in lapos and "1051" not in lapos and "XVIII" not in lapos
    assert "Minta utca" not in d["valasz"] and "1051" not in d["valasz"]


# ══ 7. EGÉSZBEN: mikori, honnan, becsült-e; a Feldwebel és a Leutnant köre ═════════════════════════════════════════

def test_minden_rendben_retegben_mikori_honnan_becsult(halo, monkeypatch):
    monkeypatch.setenv("BKK_API_KEY", KULCS)
    v = _idojaras_halo()
    v.update({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, _wob()),
              I.BKK_API + "alert-search": _j(ALERTS)})
    halo(v)
    d = _hiv({"tema": ["idojaras", "uzemanyag", "bkk_zavar"]})
    for b in d["retegek"]:
        assert b["allapot"] == "rendben", b
        assert b["forras"] and b["link"].startswith("https://") and b["adat_ideje"] and b["lekerdezve"] and b["becsult"]
    assert d["valasz"].count("lekérdezve: 2026-11-30 04:42 UTC") == 3


def test_a_feldwebel_es_a_leutnant_keszleteben_halasztva(monkeypatch):
    """A Leutnant ugyanazt a készletet kapja (`responder._eszkozkeszlet`): az `itthon` halasztva van benne."""
    from feldwebel import responder

    async def ures():
        return []
    monkeypatch.setattr(responder, "_kulso_eszkozok", ures)
    k = {t["function"]["name"]: t for t in _run(responder._eszkozkeszlet())}
    assert k["itthon"].get("defer_loading") is True


def test_a_bizalmi_osztaly_olvas_es_a_def_minden_modellnek(monkeypatch):
    import bizalom
    import futar_kliens
    assert bizalom.ESZKOZ_OSZTALY["itthon"] == "olvas" and bizalom.osztaly("itthon", {}) == "olvas"
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert I.eszkoz_definiciok()[0]["function"]["name"] == "itthon"


from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_tipikus_kor_nem_dragul_es_az_itthon_halasztva(kor):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(TIPIKUS["forint"])
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "itthon" not in _refek(kw)
    assert {t["name"] for t in kw["tools"] if t.get("defer_loading")} >= {"itthon"}


@pytest.mark.parametrize("szoveg", [p["kerdes"] for p in I.PROBA_KERDESEK] + [
    "Lesz ma zivatar? És erdőtűz van valahol?", "mikor jön a következő busz a Határ útnál?"])
def test_a_szandek_eloltoti_az_itthont_a_plafon_alatt(kor, szoveg):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(szoveg)
    assert "itthon" in _refek(kw)
    assert "ITTHON" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


from tests.test_futar import _eszkozhivas, _szoveg, feldwebel  # noqa: E402,F401


def test_kinai_modell_is_kaphatja_a_kor_nem_vedett(feldwebel, halo, monkeypatch):  # noqa: F811
    """Nyilvános adat: a SiliconFlow-kör (DeepSeek) hívja, a közös kapun marad (nem lesz csak-Claude), és az eszköz
    paraméter nélkül a Kommandant mostani szövegéből választ témát."""
    responder, get_db, hivasok, sor = feldwebel
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    halo(_idojaras_halo())
    m = "deepseek-ai/DeepSeek-V4-Pro"
    sor["kapu"] = [_eszkozhivas("itthon", {}, m), _szoveg("Kész: fent az Itthon válasza.", m)]
    assert _run(responder.respond("Lesz ma vihar vagy ónos eső?", "42")).startswith("Kész")
    assert hivasok["claude"] == [] and len(hivasok["kapu"]) == 2
    eszkoz = [x for x in hivasok["kapu"][1]["messages"] if x.get("role") == "tool"][-1]["content"]
    # a külső forrás eredménye ADAT-blokkban megy a modellhez (bizalom.adatblokk) — benne a réteg JSON-ja
    assert eszkoz.startswith('<kulso_adat forras="itthon">')
    d = json.loads(eszkoz[eszkoz.index("{"):eszkoz.rindex("}") + 1])
    assert d["temak"] == ["idojaras"] and "HungaroMet" in d["valasz"]


# ══ 8. HÁROM IDEIGLENES PRÓBAKÉRDÉS (a Kommandant valódi kérdései jönnek a helyükre) ═══════════════════════════════

@pytest.mark.parametrize("p", I.PROBA_KERDESEK, ids=[p["tema"] for p in I.PROBA_KERDESEK])
def test_ideiglenes_probakerdes(p, halo):
    assert p["ideiglenes"] is True and I.szandek(p["kerdes"]) == p["temak"]
    v = _idojaras_halo()
    v.update({I.WOB_LAP: (200, WOB_HTML), "https://energy.ec.europa.eu/document/download/": (200, _wob())})
    h = halo(v)
    d = _hiv({}, kor={"text": p["kerdes"]})
    assert d["temak"] == p["temak"]
    for t in p["temak"]:
        assert I.TEMAK[t][0].upper() + I.TEMAK[t][1:] in d["valasz"]
    for url, params in h.hivasok:
        I.kimeno_ellenor(url, params)
    assert "nincs adat" not in d["valasz"].lower()
