"""Az ügyvivő magja: az ügy nem alszik el, de magától csak azt lépi, amit a megbízó erre az ügyre megengedett."""
import pytest

import pgtar
import ugy
from ugy import Ugy, UgyHiba

N = ugy.NAP
T0 = 1_800_000_000.0


def _u(**kw):
    alap = dict(cim="Hibás dugattyú", megbizo="Kende Tamás", fel="Alkatrész Kft.", cel="díjmentes csere vagy a vételár",
                elfogadhato=["díjmentes csere", "teljes vételár-visszatérítés"], engedett_fajtak=("level", "hivas"),
                engedely="kommandant: »intézd el a dugattyút«", nyitva=T0)
    u = Ugy(**{**alap, **kw})
    u.ellenoriz()
    return u


def _lep(u, most, kimenet="megtortent"):
    t = ugy.kovetkezo(u, most)
    assert t.mit == "lep", t
    ugy.lepes_rogzit(u, t.lepcso.kulcs, kimenet, most=most)
    return t.lepcso.kulcs


def test_megbizas_nelkul_nincs_ugy_es_kulso_forum_elore_nem_engedheto():
    with pytest.raises(UgyHiba, match="megbízás"):
        _u(engedely="")
    with pytest.raises(UgyHiba, match="mindig kérdés"):
        _u(engedett_fajtak=("level", "beadvany"))
    with pytest.raises(UgyHiba, match="forrással"):
        _u(vegso_hatarido=T0 + 100 * N)


def test_a_letra_vegigmegy_var_es_nem_zaklat():
    u = _u()
    assert _lep(u, T0) == "megkereses"
    t = ugy.kovetkezo(u, T0 + 5 * N)
    assert t.mit == "var" and t.esedekes == T0 + 15 * N                 # kivárja a válaszra szabott időt
    assert _lep(u, T0 + 15 * N) == "emlekezteto"
    assert ugy.kovetkezo(u, T0 + 16 * N).mit == "var"
    assert _lep(u, T0 + 23 * N) == "surgetes"
    assert _lep(u, T0 + 28 * N) == "vezetoi_szint"
    t = ugy.kovetkezo(u, T0 + 38 * N)
    assert t.mit == "kerdez" and t.lepcso.kulcs == "kulso_forum" and "döntési pont" in t.indok
    assert "rád várok" in ugy.allapot_mondat(u, T0 + 38 * N) and "4/5. lépcső" in ugy.allapot_mondat(u, T0 + 38 * N)


def test_dontesi_pontot_csak_a_megbizo_engedelyevel_lep():
    u = _u()
    for nap in (0, 15, 23, 28):
        _lep(u, T0 + nap * N)
    with pytest.raises(UgyHiba, match="megbízó döntése"):
        ugy.lepes_rogzit(u, "kulso_forum", "megtortent", most=T0 + 38 * N)
    ugy.dontes_rogzit(u, "engedelyez", "mehet a békéltetés", "kulso_forum", most=T0 + 39 * N)
    assert ugy.kovetkezo(u, T0 + 39 * N).mit == "lep"
    ugy.lepes_rogzit(u, "kulso_forum", "megtortent", most=T0 + 39 * N)
    assert ugy.kovetkezo(u, T0 + 80 * N).mit == "kerdez" and "elfogyott" in ugy.kovetkezo(u, T0 + 80 * N).indok


def test_meg_nem_engedett_fajtanal_kerdez():
    u = _u(engedett_fajtak=("level",))                 # telefonálni erre az ügyre nem kapott engedélyt
    _lep(u, T0)
    _lep(u, T0 + 15 * N)
    t = ugy.kovetkezo(u, T0 + 23 * N)
    assert t.mit == "kerdez" and "nem engedted meg" in t.indok
    semmit = _u(engedett_fajtak=())
    assert ugy.kovetkezo(semmit, T0).mit == "kerdez"       # engedély nélkül az első levél is kérdés


def test_nem_a_soron_kovetkezo_lepes_nem_rogzitheto():
    u = _u()
    with pytest.raises(UgyHiba, match="nem ez a lépés"):
        ugy.lepes_rogzit(u, "surgetes", "megtortent", most=T0)
    _lep(u, T0)
    with pytest.raises(UgyHiba, match="nem ez a lépés"):
        ugy.lepes_rogzit(u, "emlekezteto", "megtortent", most=T0 + N)      # még várni kell


def test_bizonytalan_lepes_utan_megall_es_nem_ismetel():
    u = _u()
    _lep(u, T0)
    t = ugy.kovetkezo(u, T0 + 15 * N)
    ugy.lepes_rogzit(u, t.lepcso.kulcs, "bizonytalan", "a levél küldése megszakadt", most=T0 + 15 * N)
    for nap in (15, 20, 60):
        assert ugy.kovetkezo(u, T0 + nap * N).mit == "kerdez" and "bizonytalan" in ugy.kovetkezo(u, T0 + nap * N).indok
    assert u.hol == 0                                                       # a létrán nem lépett előre
    ugy.dontes_rogzit(u, "folytat", "megnéztem: nem ment el", most=T0 + 21 * N)
    assert ugy.kovetkezo(u, T0 + 21 * N).mit == "lep" and ugy.kovetkezo(u, T0 + 21 * N).lepcso.kulcs == "emlekezteto"


def test_valaszt_elobb_ertekelni_kell():
    u = _u()
    _lep(u, T0)
    ugy.valasz_rogzit(u, "Küldje be a jegyzőkönyvet, elbíráljuk.", most=T0 + 1 * N, azonosito="1234")
    assert ugy.kovetkezo(u, T0 + 1 * N).mit == "ertekel" and u.azonosito_a_felnel == "1234"
    assert ugy.kovetkezo(u, T0 + 40 * N).mit == "ertekel"                    # akármennyi idő telik, előbb az értékelés
    ugy.ertekeles_rogzit(u, "semmitmondo", "csak iratot kérnek, vállalás nincs", most=T0 + 1 * N)
    assert ugy.kovetkezo(u, T0 + 1 * N + 3600).mit == "var"                  # nem zaklat: 3 nap szünet az előző levél óta
    t = ugy.kovetkezo(u, T0 + 4 * N)
    assert t.mit == "lep" and t.lepcso.kulcs == "emlekezteto"               # elutasító válasz után nem várja ki a 15 napot


def test_ajanlatrol_a_megbizo_dont_teljesulesnel_kesz():
    u = _u()
    _lep(u, T0)
    ugy.valasz_rogzit(u, "Felajánlunk egy 50 000 forintos utalványt.", most=T0 + 2 * N)
    ugy.ertekeles_rogzit(u, "ajanlat", "utalványt kínálnak: nincs az elfogadhatók között", most=T0 + 2 * N)
    assert u.allapot == "dontesre_var" and ugy.kovetkezo(u, T0 + 30 * N).mit == "kerdez"
    ugy.dontes_rogzit(u, "folytat", "nem kell utalvány", most=T0 + 5 * N)
    assert ugy.kovetkezo(u, T0 + 5 * N).mit == "lep"
    _lep(u, T0 + 5 * N)
    ugy.valasz_rogzit(u, "Kicseréljük, a futár csütörtökön viszi.", most=T0 + 7 * N)
    ugy.ertekeles_rogzit(u, "teljesult", "díjmentes csere", most=T0 + 7 * N)
    assert u.allapot == "teljesult" and ugy.kovetkezo(u, T0 + 8 * N).mit == "kesz"


def test_vegso_hatarido_30_es_7_napnal_egyszer_szol():
    u = _u(vegso_hatarido=T0 + 40 * N, vegso_forras="Lexonomics: próbaforrás")
    _lep(u, T0)
    assert ugy.kovetkezo(u, T0 + 5 * N).mit == "var"
    t = ugy.kovetkezo(u, T0 + 11 * N)
    assert t.mit == "figyelmeztet" and "29 nap" in t.indok
    ugy.figyelmeztetes_rogzit(u, T0 + 11 * N)
    assert ugy.kovetkezo(u, T0 + 12 * N).mit == "var"
    assert ugy.kovetkezo(u, T0 + 34 * N).mit == "figyelmeztet"
    ugy.figyelmeztetes_rogzit(u, T0 + 34 * N)
    assert ugy.kovetkezo(u, T0 + 35 * N).mit != "figyelmeztet"


def test_tar_napi_kor_csak_azt_adja_ahol_tenni_kell():
    tar = ugy.Ugytar(pgtar.MemKv())
    var, lep, kesz = _u(cim="Vár"), _u(cim="Lép"), _u(cim="Kész")
    _lep(var, T0)
    ugy.dontes_rogzit(kesz, "lezar", most=T0)
    for u in (var, lep, kesz):
        tar.ment(u)
    assert [u.cim for u, t in tar.esedekesek(T0 + N)] == ["Lép"]
    assert {u.cim for u, t in tar.esedekesek(T0 + 16 * N)} == {"Vár", "Lép"}
    vissza = tar.olvas(var.id)
    assert vissza.hol == 0 and vissza.esemenyek[0].lepcso == "megkereses" and vissza.letra[4].dontesi_pont
