"""A szóbeli felismerők jegyzéke (szandekok.py, egyesítés 2026-12-02): minden példamondatot PONTOSAN a saját
felismerője kap el, a hétköznapi kérdést egyik sem — két csomag nem nyúlhat ugyanahhoz a mondathoz."""
from __future__ import annotations

import pytest

import szandekok as SZ

#: (mondat, a felismerő, amelyiknek egyedül kell elkapnia — None: egyiknek sem)
ESETEK = [(f.pelda, f.nev) for f in SZ.JEGYZEK] + [
    ("#J12 nem kell", "javaslat_valasz"),
    ("javaslatok?", "javaslat_valasz"),
    ("csináld meg magadnak a KSH-letöltő skillt", "faber_onfejleszto"),
    ("vasárnap 18:00-kor küldd el a heti áttekintést", "szobeli_utemezes"),
    ("felejtsd el, amit a lakásról mondtam", "tartos_memoria"),
    ("tanuld meg, hogyan töltöm le a KSH-táblát", "tanulokor_tanuld"),
    ("jegyezd meg, hogy a kedvenc színem a kék", "tartos_memoria"),
    ("#M12 hol tart?", "munkasor"),
    ("Mennyi most az euró árfolyama?", None),
    ("Írj egy levelet Lacinak a holnapi találkozóról.", None),
    ("Kérem a reggeli összefoglalót.", None),
    ("rajta vagy már a Beowulf-filmen?", None),
    ("ne állítsd be magadnak az új eszközt", None),
]


@pytest.mark.parametrize("mondat,vart", ESETEK)
def test_minden_mondatot_pontosan_a_sajat_felismeroje_kap_el(mondat, vart):
    kapta = SZ.mind(mondat)
    if vart and len(kapta) == 2 and frozenset(kapta) in SZ.PAROK:
        assert vart in kapta, mondat                        # a „jegyezd meg”: előtöltés + tanulókör, szándékosan
        return
    assert kapta == ([vart] if vart else []), (mondat, kapta)


def test_a_valaszolo_sorrend_a_faber_elol():
    assert SZ.valaszolo("#J3 kérem") == "javaslat_valasz"
    assert SZ.valaszolo("jegyezd meg, hogy kedden nem érek rá") is None       # előtöltés, nem válasz
    assert [f.nev for f in SZ.JEGYZEK if f.valaszol][0] == "faber_onfejleszto"


def test_a_jegyzek_nevei_egyediek_es_mindnek_van_peldaja():
    nevek = [f.nev for f in SZ.JEGYZEK]
    assert len(nevek) == len(set(nevek)) and all(f.pelda and f.hol for f in SZ.JEGYZEK)


def test_a_sajat_eszkoz_elobb_a_fulre_a_hermes_utmutato_nem_toltodik_elo():
    """Egyesítés (2. kör): a megbeszélés teendőit a Fül adja — a Hermes `meeting-action-items` (helyette: ful) a
    Fül-kérdésre nem töltődik elő (a tipikus Fül-kör nem drágul); beillesztett jegyzőkönyvre igen."""
    import eljaras
    import pgtar
    t = eljaras.Eljarastar(pgtar.MemKv())
    assert SZ.sajat_eszkoz("ful", "Milyen teendők jöttek ki a tegnapi megbeszélésből?")
    assert [x["nev"] for x in t.illok("Milyen teendők jöttek ki a tegnapi megbeszélésből?")] == []
    assert "meeting-action-items" in [x["nev"] for x in t.illok("Írd ki a teendőket ebből a megbeszélés-jegyzőkönyvből")]
    assert not SZ.sajat_eszkoz("nincs-ilyen", "bármi")
