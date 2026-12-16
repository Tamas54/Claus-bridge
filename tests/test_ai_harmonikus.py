"""AI-FELKÉSZÜLTSÉG ÉS HARMONIKUS NÖVEKEDÉS (Faber #48, 2026-12-16) — hálózat nélkül, kitalált mintaadattal.

  1. statisztika: holtverseny-rang, Spearman (tökéletes, ellentétes, kevés ország), determinisztikus p, parciális ρ;
  2. adat: az Eurostat JSON-stat és a StatData címkés sorai → országkód; a nem egyértelmű, csonka, hibás válasz hangos;
  3. gyűjtés: a StatData bukása után az Eurostat közvetlenül jön, a kerülő kimondva; mindkét út bukása nem dob;
     az Eurostat átmeneti 5xx-ére újrapróba, a 4xx-re nem;
  4. azonos ablak: a záróév a kétharmados lefedettség szerint, a hiányzó ország kimondva;
  5. elemzés: a monoton mintán ρ = 1 és stabil csoportok; a szegénység csökkenése javulás; ha a súlyon múlik, a
     súlyérzékenység kimutatja; hiányzó alapmutató = hiba, nem eredmény; fejlettség nélkül a szűrt rész kimondva kimarad;
  6. jelentés (tizedesvessző, forrás, „nem okot”), ábra (PNG), parancssor (`--adat`, `--suly`, visszaolvasás).
"""
from __future__ import annotations

import asyncio
import json

import pytest

import ai_harmonikus as A


def _run(c):
    return asyncio.run(c)


# ══ kitalált mintaadat ═══════════════════════════════════════════════════════════════════════════════════════════

def _adat(*, fogl_irany: float = 1, jov_irany: float = 1, szeg_lejt: float = 0.1, kihagy: tuple = ()) -> dict:
    """27 ország; az i-edik ország mindenben az i-vel nő: digitális készség, AI-használat, termelékenység,
    foglalkoztatás, reáljövedelem, és a szegénységi kockázat csökken. A kiinduló fejlettség nem monoton (zajos)."""
    sorok: dict[str, dict] = {m.kulcs: {} for m in A.MUTATOK}
    for i, kod in enumerate(A.EU27):
        sorok["digitalis_keszseg"][kod] = {2021: 40.0 + i, 2023: 42.0 + i, 2025: 45.0 + i}
        sorok["ai_vallalat"][kod] = {2021: 3 + i * 0.5, 2023: 4 + i * 0.6, 2025: 5 + i * 0.8}
        sorok["termelekenyseg"][kod] = {2021: 100.0, 2025: 100 + i * 0.5}
        sorok["foglalkoztatas"][kod] = {2021: 70.0, 2025: 70 + fogl_irany * i * 0.2}
        sorok["szegenyseg"][kod] = {2021: 25.0, 2025: 25 - szeg_lejt * i}
        sorok["realjovedelem"][kod] = {2021: 120.0, 2025: 120 * (1 + jov_irany * i * 0.004)}
        sorok["fejlettseg"][kod] = {2021: 130.0 - 2 * i + (9 if i % 3 == 0 else 0)}
    return {k: ({"sorok": {}, "forras": None, "hiba": "kihagyva"} if k in kihagy
                else {"sorok": v, "forras": "teszt", "hiba": None}) for k, v in sorok.items()}


def _elemez(adat, **kw):
    kw.setdefault("permutacio", 200)
    kw.setdefault("veletlen", 30)
    return A.elemez(adat, **kw)


# ══ 1. statisztika ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_rang_holtversenyben_atlagrang():
    assert A._rangok([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]
    assert A._rangok([3, 1, 2]) == [3.0, 1.0, 2.0]


def test_spearman_tokeletes_ellentetes_es_determinisztikus():
    x = list(range(12))
    egyutt = A.spearman(x, [v * 3 + 1 for v in x])
    assert egyutt["rho"] == pytest.approx(1.0) and egyutt["n"] == 12
    assert egyutt["p"] < 0.01
    assert A.spearman(x, x[::-1])["rho"] == pytest.approx(-1.0)
    # ugyanarra az adatra ugyanaz a p (rögzített mag)
    zaj = [5, 3, 8, 1, 9, 2, 7, 4, 6, 0, 11, 10]
    assert A.spearman(x, zaj)["p"] == A.spearman(x, zaj)["p"]


def test_spearman_keves_orszagnal_nincs_szam():
    v = A.spearman([1, 2, 3, 4, 5], [1, 2, 3, 4, 5])
    assert v["rho"] is None and v["p"] is None and v["n"] == 5
    assert A.spearman([1] * 10, list(range(10)))["rho"] is None      # szórás nélkül nincs korreláció


def test_parcialis_szuri_a_kozos_okot():
    """x és y csak a közös z miatt jár együtt: nyersen erős, z-vel szűrve gyenge."""
    z = list(range(24))
    x = [v + (3 if v % 2 else -3) for v in z]
    y = [v + (3 if v % 4 < 2 else -3) for v in z]
    nyers = A.spearman(x, y, permutacio=0)["rho"]
    szurt = A.parcialis_spearman(x, y, z, permutacio=200)
    assert nyers > 0.8
    assert abs(szurt["rho"]) < 0.3 and szurt["n"] == 24 and 0 < szurt["p"] <= 1
    # ha a z maga az x, a szűrés után nem marad semmi: nincs szám (nem lebegőpontos zaj)
    assert A.parcialis_spearman(z, y, z, permutacio=0)["rho"] is None


# ══ 2. adat → országkód ══════════════════════════════════════════════════════════════════════════════════════════

def _jsonstat(unit_db: int = 1) -> dict:
    geo = {"HU": 0, "DE": 1, "EU27_2020": 2}
    ido = {"2021": 0, "2025": 1}
    unit = {f"U{i}": i for i in range(unit_db)}
    ertekek, lap = {}, 0
    for u in range(unit_db):
        for g in range(3):
            for t in range(2):
                ertekek[str(lap)] = 10.0 * (g + 1) + t + u * 100
                lap += 1
    return {"id": ["freq", "unit", "geo", "time"], "size": [1, unit_db, 3, 2],
            "dimension": {"freq": {"category": {"index": {"A": 0}}}, "unit": {"category": {"index": unit}},
                          "geo": {"category": {"index": geo}}, "time": {"category": {"index": ido}}},
            "value": ertekek}


def test_jsonstat_orszagkodra_az_eu_atlag_kimarad():
    ki = A.jsonstat_sorok(_jsonstat())
    assert ki == {"HU": {2021: 10.0, 2025: 11.0}, "DE": {2021: 20.0, 2025: 21.0}}


def test_jsonstat_nem_egyertelmu_szuro_hangos_hiba():
    with pytest.raises(ValueError, match="nem egyértelmű"):
        A.jsonstat_sorok(_jsonstat(unit_db=2))
    with pytest.raises(ValueError):
        A.jsonstat_sorok({"id": [], "value": {}})


def _statdata(sorok, **extra) -> str:
    d = {"dimensions": {"freq": "Time frequency", "geo": "Geopolitical entity (reporting)", "time": "Time"},
         "row_count": len(sorok), "truncated": False, "data": sorok}
    d.update(extra)
    return json.dumps(d)


def _sor(geo, ev, ertek):
    return {"Time frequency": "Annual", "Geopolitical entity (reporting)": geo, "Time": ev, "value": ertek}


def test_statdata_cimkes_sorok_orszagkodra():
    nyers = _statdata([_sor("Hungary", "2025", 10.4), _sor("Hungary", "2021", 3.7),
                       _sor("Germany (until 1990 former territory of the FRG)", "2025", 26.0),
                       _sor("European Union - 27 countries (from 2020)", "2025", 20.0)])
    assert A.statdata_sorok(nyers) == {"HU": {2025: 10.4, 2021: 3.7}, "DE": {2025: 26.0}}
    # régebbi alak, „dimensions” nélkül: a címkéből ismeri fel, a „Time frequency” nem idő
    regi = json.loads(nyers)
    regi.pop("dimensions")
    assert A.statdata_sorok(regi)["HU"][2025] == 10.4


def test_statdata_hibas_csonka_nem_egyertelmu_valasz_hangos():
    with pytest.raises(ValueError, match="StatData"):
        A.statdata_sorok(json.dumps({"error": "HTTP 400"}))
    with pytest.raises(ValueError, match="csonka"):
        A.statdata_sorok(_statdata([_sor("Hungary", "2025", 1.0)], truncated=True))
    with pytest.raises(ValueError, match="nem egyértelmű"):
        A.statdata_sorok(_statdata([_sor("Hungary", "2025", 1.0), _sor("Hungary", "2025", 2.0)]))
    with pytest.raises(ValueError, match="nincs EU-országsor"):
        A.statdata_sorok(_statdata([_sor("Norway", "2025", 1.0)]))


# ══ 3. gyűjtés ═══════════════════════════════════════════════════════════════════════════════════════════════════

def test_gyujt_statdata_bukasa_utan_eurostat_kozvetlenul():
    hivott = []

    async def sd(m, tol, ig):
        raise RuntimeError("a StatData nincs bekötve (STATDATA_URL)")

    async def eu(m, tol, ig):
        hivott.append((m.tabla, tol, ig))
        return {"HU": {2025: 1.0}}

    adat = _run(A.gyujt(2021, None, statdata_hiv=sd, eurostat_hiv=eu))
    assert set(adat) == {m.kulcs for m in A.MUTATOK}
    for a in adat.values():
        assert a["forras"] == A.FORRAS_EUROSTAT and a["hiba"] is None
        assert "STATDATA_URL" in a["kerulo"][0]
    assert ("isoc_eb_ai", 2021, None) in hivott


def test_gyujt_mindket_ut_bukasa_nem_dob_es_kimondja():
    async def rossz(m, tol, ig):
        raise ValueError("HTTP 500")

    adat = _run(A.gyujt(statdata_hiv=rossz, eurostat_hiv=rossz))
    assert all(a["sorok"] == {} and a["forras"] is None for a in adat.values())
    assert all(A.FORRAS_STATDATA in a["hiba"] and A.FORRAS_EUROSTAT in a["hiba"] for a in adat.values())


def test_gyujt_csak_statdata_uton_nem_hiv_eurostatot():
    async def eu(m, tol, ig):
        raise AssertionError("nem hívható")

    async def sd(m, tol, ig):
        return {"HU": {2025: 2.0}}

    adat = _run(A.gyujt(forras="statdata", statdata_hiv=sd, eurostat_hiv=eu))
    assert all(a["forras"] == A.FORRAS_STATDATA for a in adat.values())


class _Valasz:
    def __init__(self, kod, adat=None):
        self.status_code, self._adat = kod, adat

    def json(self):
        return self._adat


def _hamis_kliens(valaszok, hivasok):
    class Kliens:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            hivasok.append((url, params))
            return valaszok.pop(0)
    return Kliens


def test_eurostat_atmeneti_5xx_utan_ujraprobal(monkeypatch):
    import httpx
    hivasok = []
    monkeypatch.setattr(httpx, "AsyncClient", _hamis_kliens([_Valasz(500), _Valasz(200, _jsonstat())], hivasok))
    ki = _run(A._eurostat_hiv(A.mutato("termelekenyseg"), 2021, None, varakozas=0))
    assert ki["HU"] == {2021: 10.0, 2025: 11.0} and len(hivasok) == 2
    url, params = hivasok[0]
    assert url.endswith("/nama_10_lp_ulc")
    assert ("na_item", "RLPR_HW") in params and ("geo", "HU") in params and ("sinceTimePeriod", "2021") in params


def test_eurostat_4xx_nem_probal_ujra(monkeypatch):
    import httpx
    hivasok = []
    monkeypatch.setattr(httpx, "AsyncClient", _hamis_kliens([_Valasz(404), _Valasz(200, _jsonstat())], hivasok))
    with pytest.raises(ValueError, match="HTTP 404"):
        _run(A._eurostat_hiv(A.mutato("termelekenyseg"), 2021, None, varakozas=0))
    assert len(hivasok) == 1


# ══ 4. azonos ablak ══════════════════════════════════════════════════════════════════════════════════════════════

def test_ablak_a_ketharmados_lefedettseg_szerint():
    m = A.mutato("foglalkoztatas")
    sorok = {kod: {2021: 70.0, 2024: 72.0} for kod in A.EU27}
    for kod in list(A.EU27)[:10]:                 # 2025-re csak 10 ország közölt: a záróév 2024
        sorok[kod][2025] = 75.0
    del sorok["HU"][2021]                          # a HU bázisa hiányzik: kimarad, kimondva
    vals, info = A.mutato_ertekek(m, sorok, 2021)
    assert info["kezdo"] == 2021 and info["zaro"] == 2024
    assert vals["DE"] == pytest.approx(2.0) and "HU" not in vals and info["hianyzik"] == ["HU"]
    # szint: a záróév értéke; kezdő: a bázisévé
    szint, i2 = A.mutato_ertekek(A.mutato("ai_vallalat"), sorok, 2021)
    assert i2["ev"] == 2024 and szint["DE"] == 72.0
    kezdo, i3 = A.mutato_ertekek(A.mutato("fejlettseg"), sorok, 2021)
    assert i3["ev"] == 2021 and kezdo["DE"] == 70.0


def test_ablak_lefedettseg_nelkul_nincs_ertek():
    vals, info = A.mutato_ertekek(A.mutato("foglalkoztatas"), {"HU": {2021: 1.0, 2025: 2.0}}, 2021)
    assert vals == {} and "lefedett" in info["hiba"]


# ══ 5. elemzés ═══════════════════════════════════════════════════════════════════════════════════════════════════

def test_monoton_mintan_tokeletes_egyutt_jaras_es_stabil_csoportok():
    e = _elemez(_adat())
    assert "hiba" not in e
    k = e["korrelaciok"]
    for par in ("felkeszultseg_hasznalat", "hasznalat_termelekenyseg", "termelekenyseg_tarsadalmi"):
        assert k[par]["rho"] == pytest.approx(1.0) and k[par]["n"] == 27
    # a medián országa (a 14.) a felső félbe kerül: 14 harmonikus, 13 lemaradó
    db = {c: list(e["csoportok"].values()).count(c) for c in A.CSOPORTOK}
    assert db == {"harmonikus": 14, "csak_termelekenyseg": 0, "csak_tarsadalmi": 0, "lemarado": 13}
    assert all(v == 1.0 for v in e["erzekenyseg"]["stabilitas"].values())
    assert e["erzekenyseg"]["osszegzes"]["termelekenyseg"]["azonos_elojel"] == 1.0
    assert e["erzekenyseg"]["db"] == 1 + 3 + 30
    km = e["kiemelt"]
    hu = list(A.EU27).index("HU")
    assert km["kod"] == "HU" and km["rang"]["termelekenyseg"] == (27 - hu, 27)
    assert e["kereszt"]["hasznalat"]["elen"]["harmonikus"] == e["kereszt"]["felkeszultseg"]["elen"]["harmonikus"]
    assert e["felzarkozas"]["szurt"]["termelekenyseg_tarsadalmi"]["n"] == 27


def test_ugyanarra_az_adatra_ugyanaz_az_eredmeny():
    a, b = _elemez(_adat(jov_irany=-1)), _elemez(_adat(jov_irany=-1))
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def test_a_szegenyseg_csokkenese_a_javulas():
    tars = A.tarsadalmi_osszetett({"szegenyseg": {"HU": -2.0, "DE": 0.0, "FR": 2.0}}, {"szegenyseg": 1.0})
    assert tars["HU"] > tars["DE"] > tars["FR"]


def test_ha_a_sulyon_mulik_a_sulyerzekenyseg_kimutatja():
    """A foglalkoztatás nő, a reáljövedelem csökken a termelékenységgel: a válasz a súlyon múlik — ezt kell látni."""
    adat = _adat(jov_irany=-1, szeg_lejt=0)
    e = _elemez(adat, sulyok={"foglalkoztatas": 0.6, "szegenyseg": 0.1, "realjovedelem": 0.3})
    assert e["korrelaciok"]["termelekenyseg_tarsadalmi"]["rho"] == pytest.approx(1.0)
    o = e["erzekenyseg"]["osszegzes"]["termelekenyseg"]
    assert o["min"] == pytest.approx(-1.0) and o["max"] == pytest.approx(1.0) and o["azonos_elojel"] < 1.0
    nevezett = {r["nev"]: r["rho"]["termelekenyseg"] for r in e["erzekenyseg"]["nevezett"]}
    assert nevezett["foglalkoztatás kiemelve (50%)"] == pytest.approx(1.0)
    assert nevezett["reáljövedelem kiemelve (50%)"] == pytest.approx(-1.0)
    assert min(e["erzekenyseg"]["stabilitas"].values()) < A.STABIL_KUSZOB


def test_hianyzo_alapmutato_hiba_nem_eredmeny():
    e = _elemez(_adat(kihagy=("ai_vallalat",)))
    assert "AI-használat" in e["hiba"]
    assert "nem készült el" in A.jelentes(e) and "kihagyva" in A.jelentes(e)
    assert A.abra_png(e) is None


def test_fejlettseg_nelkul_a_szurt_resz_kimondva_kimarad():
    e = _elemez(_adat(kihagy=("fejlettseg",)))
    assert "hiba" not in e and e["felzarkozas"] is None
    assert "a szűrt korreláció kimaradt" in A.jelentes(e)


def test_rossz_suly_hangos():
    with pytest.raises(ValueError):
        _elemez(_adat(), sulyok={"foglalkoztatas": -1, "szegenyseg": 0, "realjovedelem": 0})


# ══ 6. jelentés, ábra, parancssor ════════════════════════════════════════════════════════════════════════════════

def test_jelentes_szammal_forrassal_tizedesvesszovel():
    e = _elemez(_adat())
    j = A.jelentes(e)
    assert j.startswith("# AI-felkészültség és harmonikus növekedés — EU27, 2021→2025")
    assert "ρ = 1,00 (n = 27" in j and "ρ = 1.00" not in j
    assert "nem okot" in j and "## Magyarország" in j and "## Felzárkózás szűrve" in j
    for m in A.MUTATOK:
        assert f"`{m.tabla}`" in j
    assert "| **Magyarország** (HU) |" in j
    assert "egyenlő súly" in j and f"{e['erzekenyseg']['db']} súlyrend" in j


def test_abra_png():
    pytest.importorskip("matplotlib")
    png = A.abra_png(_elemez(_adat()))
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20_000


def test_futtat_egy_hivasban():
    adat = _adat()

    async def sd(m, tol, ig):
        return adat[m.kulcs]["sorok"]

    v = _run(A.futtat(statdata_hiv=sd, forras="statdata"))
    assert "hiba" not in v["eredmeny"] and v["jelentes"].startswith("# AI-felkészültség")
    assert v["adat"]["termelekenyseg"]["forras"] == A.FORRAS_STATDATA


def test_parancssor_adatfajlbol_sullyal(tmp_path):
    pytest.importorskip("matplotlib")
    fajl = tmp_path / "adat.json"
    fajl.write_text(json.dumps({"adat": _adat()}), encoding="utf-8")
    ki = tmp_path / "ki"
    kod = A.fo(["--adat", str(fajl), "--ki", str(ki), "--suly", "foglalkoztatas=2,szegenyseg=1,realjovedelem=1"])
    assert kod == 0
    md = (ki / "ai_harmonikus_2021_2025.md").read_text(encoding="utf-8")
    assert "foglalkoztatás 50%" in md and "szegénységi kockázat 25%" in md
    assert (ki / "ai_harmonikus_2021_2025.png").read_bytes()[:4] == b"\x89PNG"
    mentett = json.loads((ki / "ai_harmonikus_2021_2025.json").read_text(encoding="utf-8"))
    assert mentett["eredmeny"]["sulyok"]["foglalkoztatas"] == pytest.approx(0.5)
    # a mentett adatból újraszámolva ugyanaz (az évek kulcsa a JSON-ban szöveg, betöltéskor újra szám)
    ujra = A.adat_betolt(str(ki / "ai_harmonikus_2021_2025.json"))
    assert ujra["termelekenyseg"]["sorok"]["HU"][2025] == _adat()["termelekenyseg"]["sorok"]["HU"][2025]


def test_parancssor_rossz_suly_2_es_hiany_1(tmp_path, capsys):
    assert A.fo(["--suly", "boldogsag=1", "--ki", str(tmp_path)]) == 2
    assert "ismeretlen" in capsys.readouterr().err
    fajl = tmp_path / "adat.json"
    fajl.write_text(json.dumps({"adat": _adat(kihagy=("termelekenyseg",))}), encoding="utf-8")
    assert A.fo(["--adat", str(fajl), "--ki", str(tmp_path)]) == 1
    assert "nem készült el" in (tmp_path / "ai_harmonikus_2021_x.md").read_text(encoding="utf-8")


def test_sulyok_szovegbol():
    assert A.sulyok_szovegbol("") is None
    assert A.sulyok_szovegbol("foglalkoztatas=0.5, realjovedelem=0.5") == {"foglalkoztatas": 0.5, "realjovedelem": 0.5}
    with pytest.raises(ValueError):
        A.sulyok_szovegbol("gdp=1")


def test_mutatok_rendje():
    kulcsok = [m.kulcs for m in A.MUTATOK]
    assert len(kulcsok) == len(set(kulcsok))
    assert A.TARSADALMI == ("foglalkoztatas", "szegenyseg", "realjovedelem")
    assert A.mutato("szegenyseg").irany == -1 and all(A.mutato(k).irany == 1 for k in ("foglalkoztatas", "realjovedelem"))
    assert len(A.EU27) == 27
