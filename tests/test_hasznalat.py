"""HASZNÁLAT (2026-12-02, Hermes agent/insights.py): token, költség, eszköz- és eljáráshasználat a kör-nyomokból.

ÁTVÉTELI PRÓBA (cli-Claus briefje): az insights egy hamis nyom-készletből helyes napi összesítőt ad. A készlet kézzel
számolható: két budapesti nap, öt kör, ismert tokenekkel, költéssel, eszközökkel és hibákkal.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import hasznalat
import nyom

BP = ZoneInfo("Europe/Budapest")


def _ts(nap: int, ora: int, perc: int = 0) -> float:
    return datetime(2026, 12, nap, ora, perc, tzinfo=BP).timestamp()


MOST = _ts(2, 18)


@pytest.fixture
def tar():
    t = nyom.MemNyomtar()
    sorok = [
        # 12-01: két kör
        nyom.Nyom("k1", cel="feldwebel/telegram", osztaly="feldwebel|adat", modell="claude-haiku-5-5",
                  eszkozok=["web_search", "web_fetch", "web_fetch"], eszkoz_hibak=["web_fetch"], hivasok=3, usd=0.004,
                  ido_s=12.0, be_token=9000, ki_token=300, kezdet=_ts(1, 9),
                  jelek={"eljaras": {"olvas": ["arfolyam-lekeres"], "ment": []}}),
        nyom.Nyom("k2", cel="leutnant/beszelgetes", osztaly="leutnant|elemzes", modell="claude-sonnet-5-5",
                  eszkozok=["python_futtatas"], hivasok=2, usd=0.08, ido_s=95.0, be_token=20000, ki_token=1500,
                  kezdet=_ts(1, 23, 30), visszajelzes=1.0, csak_claude=True, jelek={"padlo": {"ok": "padlo"}}),
        # 12-02: három kör (a 01:10-es Budapesten már 12-02, UTC szerint még 12-01)
        nyom.Nyom("k3", cel="feldwebel/telegram", osztaly="feldwebel|level", modell="claude-haiku-5-5",
                  eszkozok=["gmail_search", "web_fetch"], hivasok=2, usd=0.003, ido_s=8.0, be_token=7000,
                  ki_token=200, kezdet=_ts(2, 1, 10),
                  jelek={"gyanus_tartalom": [{"forras": "gmail_search", "jelek": ["prompt_injection"]}]}),
        nyom.Nyom("k4", cel="ugynok/12/futas", osztaly="ugynok|kereses", modell="claude-sonnet-5-5",
                  eszkozok=["web_fetch", "web_fetch"], eszkoz_hibak=["web_fetch", "web_fetch"], hivasok=4, usd=0.06,
                  ido_s=70.0, be_token=30000, ki_token=900, kezdet=_ts(2, 10), jelek={"ures": True}),
        nyom.Nyom("k5", cel="feldwebel/telegram", osztaly="feldwebel|adat", modell="claude-haiku-5-5",
                  eszkozok=["eljaras", "mnb_rates"], hivasok=1, usd=0.002, ido_s=5.0, be_token=6000, ki_token=100,
                  kezdet=_ts(2, 17), visszajelzes=-1.0,
                  jelek={"eljaras": {"olvas": ["arfolyam-lekeres"], "ment": ["mnb-sor"]}}),
        # a 7 napos ablakon kívül (nem számít)
        nyom.Nyom("k0", cel="feldwebel/telegram", modell="x", usd=9.9, be_token=1, kezdet=_ts(2, 18) - 8 * 86400),
    ]
    for s in sorok:
        t.rogzit(s)
    return t


ISMERT = ["web_search", "web_fetch", "gmail_search", "python_futtatas", "mnb_rates", "eljaras", "market_quote",
          "calendar_poll"]


def test_atvetel_a_napi_osszesito_helyes(tar):
    j = hasznalat.jelentes(2, tar=tar, most=MOST, ismert=ISMERT)
    assert not j["ures"] and j["tar"] == "memória"
    assert j["napi"] == {
        "2026-12-01": {"korok": 2, "token": 9300 + 21500, "usd": 0.084, "eszkozhivas": 4},
        "2026-12-02": {"korok": 3, "token": 7200 + 30900 + 6100, "usd": 0.065, "eszkozhivas": 6},
    }
    a = j["attekintes"]
    assert (a["korok"], a["modellhivas"], a["be_token"], a["ki_token"], a["osszes_token"]) == (5, 12, 72000, 3000,
                                                                                              75000)
    assert a["usd"] == pytest.approx(0.149) and a["eszkozhivas"] == 10 and a["eszkozhiba"] == 3
    assert a["atlag_ido_s"] == pytest.approx(38.0) and a["p90_ido_s"] == 95.0


def test_az_egy_napos_jelentes_csak_az_utolso_24_ora(tar):
    j = hasznalat.napi(tar=tar, most=MOST, ismert=ISMERT)
    assert j["attekintes"]["korok"] == 4            # a 12-01 23:30-as Leutnant-kör 18,5 órája volt
    assert set(j["napi"]) == {"2026-12-01", "2026-12-02"}


def test_eszkozok_eljarasok_szereplok_modellek(tar):
    j = hasznalat.jelentes(2, tar=tar, most=MOST, ismert=ISMERT)
    wf = next(e for e in j["eszkozok"] if e["eszkoz"] == "web_fetch")
    assert j["eszkozok"][0]["eszkoz"] == "web_fetch"
    assert (wf["hivas"], wf["hiba"], wf["korok"], wf["hiba_arany"]) == (5, 3, 3, 0.6) and wf["szazalek"] == 50.0
    assert wf["kor_atlag_ido_s"] == pytest.approx((12 + 8 + 70) / 3, abs=0.01)
    ej = {x["nev"]: x for x in j["eljarasok"]["lista"]}
    assert ej["arfolyam-lekeres"]["olvasas"] == 2 and ej["mnb-sor"]["mentes"] == 1 and ej["(eljaras)"]["olvasas"] == 1
    assert j["eljarasok"]["osszesen"] == {"olvasas": 3, "mentes": 1, "kulonbozo": 3}
    sz = {s["szereplo"]: s for s in j["szereplok"]}
    assert sz["leutnant"]["usd"] == pytest.approx(0.08) and sz["feldwebel"]["korok"] == 3 and sz["ugynok"]["korok"] == 1
    assert j["modellek"][0]["modell"] == "claude-sonnet-5-5" and j["modellek"][0]["be_token"] == 50000
    assert j["sosem_hasznalt"] == ["market_quote", "calendar_poll"]
    assert j["jelek"] == {"padlo": 1, "gyanus_tartalom": 1, "ures": 1, "visszajelzes_jo": 1, "visszajelzes_rossz": 1,
                          "csak_claude": 1}


def test_a_faber_es_a_kurator_bemenete(tar):
    f = hasznalat.faber_hasznalat(7, tar=tar, most=MOST, ismert=ISMERT, merce={"min_hivas": 1, "lassu_kor_s": 60})
    assert f["idoszak"]["korok"] == 5 and f["idoszak"]["forras"] == "nyom (memória)"
    assert {(x["mi"], x["nev"]) for x in f["lassu"]} >= {("eszkoz", "python_futtatas"), ("osztaly", "leutnant|elemzes")}
    assert f["draga"][0]["nev"] == "leutnant|elemzes" and f["draga"][0]["usd"] == pytest.approx(0.08)
    assert [h["nev"] for h in f["hibas"]] == ["web_fetch"]
    assert f["sosem_hasznalt"] == ["market_quote", "calendar_poll"]
    assert f["merce"]["min_hivas"] == 1 and "eszközönkénti időt a nyom nem mér" in f["merce"]["megjegyzes"]
    # az alap mérce (legalább 3 hívás) a ritka eszközt nem ítéli lassúnak egyetlen körből
    assert all(x["nev"] != "python_futtatas" for x in hasznalat.faber_hasznalat(7, tar=tar, most=MOST,
                                                                                ismert=ISMERT)["lassu"])


def _batch_tar() -> nyom.MemNyomtar:
    """Faber #51: öt `nachtschicht|level` kör, átlag 925 mp falióra, ebből 900 mp batch-sor várakozás (a 12-21-i
    hiány alakja), és egy `nachtschicht|elemzes` osztály, ahol a várakozás levonása után is 100 mp a munka."""
    t = nyom.MemNyomtar()
    for i in range(5):
        t.rogzit(nyom.Nyom(f"n{i}", cel="nachtschicht/munka", osztaly="nachtschicht|level", modell="claude-sonnet-5-5",
                           eszkozok=["gmail_level", "studio_dokumentum"], hivasok=5, usd=0.02, ido_s=925.0,
                           kezdet=_ts(2, 2, i), csak_claude=True, jelek={"batch_varakozas_s": 900.0}))
    for i in range(3):
        t.rogzit(nyom.Nyom(f"e{i}", cel="nachtschicht/munka", osztaly="nachtschicht|elemzes", modell="claude-sonnet-5-5",
                           eszkozok=["web_fetch"], hivasok=2, usd=0.01, ido_s=280.0, kezdet=_ts(2, 3, i),
                           csak_claude=True, jelek={"batch_varakozas_s": 180.0}))
    return t


def test_a_batch_varakozas_nem_lassusag(monkeypatch):
    """Faber #51 (12-21): a fél áras batch-sor várakozása nem munka — a `nachtschicht|level` (925 mp falióra, 25 mp
    munka) nem lassú; ahol a levonás után is 60 mp fölött a munka, ott a mérés továbbra is jelez."""
    monkeypatch.delenv("HASZNALAT_BATCH_LEVONAS", raising=False)
    t = _batch_tar()
    j = hasznalat.jelentes(7, tar=t, most=MOST, ismert=[])
    o = {x["osztaly"]: x for x in j["osztalyok"]}
    lv = o["nachtschicht|level"]
    assert lv["atlag_ido_s"] == pytest.approx(925.0) and lv["atlag_aktiv_ido_s"] == pytest.approx(25.0)
    assert lv["atlag_batch_varakozas_s"] == pytest.approx(900.0) and lv["p90_aktiv_ido_s"] == pytest.approx(25.0)
    assert j["attekintes"]["batch_varakozas_s"] == pytest.approx(5 * 900 + 3 * 180) and j["attekintes"]["batch_korok"] == 8
    assert "batch-sor várakozása (8 körben" in hasznalat.szoveg(j)
    f = hasznalat.faber_hasznalat(7, tar=t, most=MOST, ismert=[])
    nevek = {(x["mi"], x["nev"]) for x in f["lassu"]}
    assert ("osztaly", "nachtschicht|level") not in nevek and ("eszkoz", "gmail_level") not in nevek
    el = next(x for x in f["lassu"] if x["nev"] == "nachtschicht|elemzes")
    assert el["kor_atlag_ido_s"] == pytest.approx(100.0) and el["fal_atlag_ido_s"] == pytest.approx(280.0)
    assert f["merce"]["batch_varakozas_levonva"] is True and "batch-sor várakozása levonva" in f["merce"]["megjegyzes"]
    # a régi mérés (kapcsolóval): a falióra dönt — a 12-21-i hiány pontosan így jött ki
    monkeypatch.setenv("HASZNALAT_BATCH_LEVONAS", "ki")
    regi = hasznalat.faber_hasznalat(7, tar=t, most=MOST, ismert=[])
    lv2 = next(x for x in regi["lassu"] if x["nev"] == "nachtschicht|level")
    assert lv2["kor_atlag_ido_s"] == pytest.approx(925.0) and "fal_atlag_ido_s" not in lv2
    assert regi["merce"]["batch_varakozas_levonva"] is False


def test_a_batch_varakozas_jele_a_korben_osszeadodik():
    """`nyom.batch_varakozas`: körön belül összeadódik, kör nélkül semmit nem tesz; a hibás jel nem visz el semmit."""
    t = nyom.MemNyomtar()
    nyom.batch_varakozas(180.0)                                      # kör nélkül: nem dob
    with nyom.kor("nachtschicht/munka", "levelterv: válasz", beszelgetes="b1", tar=t):
        nyom.batch_varakozas(180.0)
        nyom.batch_varakozas(45.5)
        nyom.batch_varakozas(-3)                                     # negatív: 0-nak számít
    (n,) = t.listaz()
    assert n.osztaly == "nachtschicht|level" and n.jelek["batch_varakozas_s"] == pytest.approx(225.5)
    rossz = nyom.Nyom("r", cel="x", ido_s=10.0, kezdet=MOST, jelek={"batch_varakozas_s": "nem szám"})
    tul = nyom.Nyom("t", cel="x", ido_s=10.0, kezdet=MOST, jelek={"batch_varakozas_s": 99.0})
    assert hasznalat._batch_var(rossz) == 0.0 and hasznalat._batch_var(tul) == 10.0   # a kör idejénél több nem lehet


def test_ures_idoszak_kimondva():
    t = nyom.MemNyomtar()
    j = hasznalat.jelentes(1, tar=t, most=MOST, ismert=["web_fetch"])
    assert j["ures"] and j["sosem_hasznalt"] == ["web_fetch"]
    assert hasznalat.szoveg(j).endswith("nem volt kör.")


def test_a_szoveg_magyar_szammal_es_forrassal(tar):
    s = hasznalat.szoveg(hasznalat.heti(tar=tar, most=MOST, ismert=ISMERT))
    assert s.startswith("Használat, utolsó 7 nap (forrás: a körök nyoma, memória):")
    assert "5 kör, 12 modellhívás, 75 000 token (be 72 000, ki 3 000), 0.1490 USD" in s
    assert "web_fetch 5×" in s and "Nem használt eszköz az időszakban: 2 db" in s
    assert "1 körben gyanús külső tartalom" in s


def test_kassza_bontas(tar):
    k = hasznalat.kassza_bontas(7, tar=tar, most=MOST)
    assert k["usd"] == pytest.approx(0.149) and k["napi"] == {"2026-12-01": 0.084, "2026-12-02": 0.065}
    assert k["szereplok"][0] == {"szereplo": "leutnant", "usd": 0.08, "korok": 1}


def test_pult_metrikak_a_pult_szerzodese_szerint(tar):
    import pult
    p = hasznalat.pult_metrikak(tar=tar, most=MOST)
    tiszta = pult.tisztit(p, "bridge")
    assert tiszta["metrikak"]["forgalom"]["24h"] == 4 and tiszta["metrikak"]["forgalom"]["7d"] == 5
    assert tiszta["metrikak"]["hibak"]["7d"] == 2                  # k1 (eszközhiba), k4 (eszközhiba + üres)
    assert set(tiszta["nem_mert"]) >= {"belepesek", "regisztraciok"}


def test_modellt_nem_hiv(tar, monkeypatch):
    import llm_kapu

    async def tilos(*a, **k):
        raise AssertionError("modellhívás")
    monkeypatch.setattr(llm_kapu, "chat", tilos)
    assert hasznalat.faber_hasznalat(7, tar=tar, most=MOST, ismert=ISMERT)["idoszak"]["korok"] == 5


def test_az_ismert_eszkozok_a_feldwebel_kategoriaibol():
    from feldwebel import eszkoz_ut
    ismert = hasznalat.ismert_eszkozok()
    assert set(eszkoz_ut.MAG) <= set(ismert) and "python_futtatas" in ismert and len(ismert) == len(set(ismert))
