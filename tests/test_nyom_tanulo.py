"""A nyom (kör-rögzítés, minősítés, a Kommandant jele) és a tanuló (szintdöntés, kapu, eljárás-felfedezés)."""
import asyncio

import pytest

import nyom
import pgtar
import tanulo
from nyom import MemNyomtar, Nyom


def _ny(osztaly, szint, siker, *, tabla="", usd=0.01, eszkozok=(), kerdes="k", i=[0]):
    i[0] += 1
    return Nyom(kor_id=f"k{i[0]}", cel=osztaly.split("|")[0], osztaly=osztaly, szint=szint, tabla_szint=tabla or szint,
                kimenet=siker, usd=usd, eszkozok=list(eszkozok), kerdes=kerdes, kezdet=1000.0 + i[0])


# ── nyom ──

def test_osztalyozas_cel_csalad_es_jelleg():
    assert nyom.osztalyoz("ugynok/12/futas", "Mennyi az euró árfolyama?") == "ugynok|adat"
    assert nyom.osztalyoz("feldwebel/melyebb", "Mit tegyek, felmondott a bérlő?") == "feldwebel|tanacs"
    assert nyom.osztalyoz("feldwebel", "szia") == "feldwebel|csevej"
    assert nyom.osztalyoz("", "x" * 500) == "egyeb|elemzes"


def test_kimenet_pont_a_legrosszabb_jel_dont():
    assert nyom.kimenet_pont("")[0] == 0.0
    assert nyom.kimenet_pont("Kész, elküldtem.")[0] == 1.0
    pont, jelek = nyom.kimenet_pont("Sajnos nincs eszközöm ehhez.")
    assert pont == 0.2 and jelek["hiany"]
    assert nyom.kimenet_pont("fél válasz", csonka=True)[0] == 0.5
    # a hibázó eszköz, amely a körben később sikerült, alig von le; amelyik soha nem sikerült, sokat
    javitva, _ = nyom.kimenet_pont("ok", eszkozok=["web", "web"], eszkoz_hibak=["web"])
    soha, jelek = nyom.kimenet_pont("ok", eszkozok=["web", "gmail"], eszkoz_hibak=["web"])
    assert javitva == 0.95 and soha == 0.8 and jelek["eszkozhiba"] == ["web"]


def test_a_kommandant_jele():
    v = nyom.visszajelzes_szovegbol
    assert v("nem ezt kértem") == -1 and v("Megint rossz a dátum") == -1
    assert v("köszi, szuper") == 1
    assert v("Mi az MNB alapkamata most?", "mi most az MNB alapkamata?") == -1      # ugyanazt kérdezi újra
    assert v("És a forint?") is None
    hosszu = "Írj egy elemzést arról, hogy " + "a piac " * 60 + "miért rossz a hangulat"
    assert v(hosszu) is None        # hosszú üzenet végén a „rossz” a témáról szól


def test_siker_a_kommandant_jele_felulir():
    assert Nyom("a", kimenet=1.0, visszajelzes=-1).siker() == 0.15
    assert Nyom("a", kimenet=0.5, visszajelzes=1).siker() == 0.9
    assert Nyom("a").siker() is None


def test_kor_osszegyujti_a_hivasokat_es_rogzit():
    tar = MemNyomtar()

    async def kor():
        with nyom.kor("feldwebel", "Mennyi a kamat?", beszelgetes="tg:1", tar=tar) as gy:
            nyom.hivas(modell="haiku", szint="olcso", usd=0.001, be=100, ki=20, tabla_szint="olcso")
            await asyncio.sleep(0)      # a gyűjtő a feladaton belül is él
            nyom.eszkoz("mnb_rates")
            nyom.hivas(modell="sonnet", szint="kozep", usd=0.01)
            gy.valasz = "6,5%"
    asyncio.run(kor())
    (n,) = tar.listaz()
    assert (n.szint, n.modell, n.tabla_szint, n.hivasok) == ("kozep", "sonnet", "olcso", 2)
    assert n.eszkozok == ["mnb_rates"] and n.kimenet == 1.0 and n.osztaly == "feldwebel|adat"
    assert nyom.aktiv() is None
    nyom.hivas(modell="x", szint="olcso")        # kör nélkül néma
    assert tar.visszajelez_utolso("tg:1", -1.0, most=n.kezdet + 60) and tar.utolso("tg:1").visszajelzes == -1
    assert not tar.visszajelez_utolso("tg:1", 1.0, most=n.kezdet + 7200)    # az ablakon túl már nem az előző körre szól


def test_a_tar_hibaja_nem_all_a_valasz_utjaba():
    class Rossz:
        def rogzit(self, n):
            raise RuntimeError("nincs adatbázis")
    with nyom.kor("x", "y", tar=Rossz()) as gy:
        gy.valasz = "ok"


# ── tanuló ──

def test_wilson_keves_mintabol_nem_dont():
    assert tanulo.wilson(5, 5)[0] < 0.7 < tanulo.wilson(95, 100)[0]


def test_lefele_csak_bizonyitekkal():
    jo = [_ny("feldwebel|adat", "kozep", 1.0, usd=0.03) for _ in range(30)]
    keves = [_ny("feldwebel|adat", "olcso", 1.0, tabla="kozep", usd=0.005) for _ in range(5)]
    assert tanulo.tabla_keszit(jo + keves).dontesek["feldwebel|adat"].irany == "marad"
    eleg = [_ny("feldwebel|adat", "olcso", 1.0, tabla="kozep", usd=0.005) for _ in range(120)]
    d = tanulo.tabla_keszit(jo + eleg).dontesek["feldwebel|adat"]
    assert (d.irany, d.javasolt, d.tabla_szint) == ("le", "olcso", "kozep") and d.megtakaritas_usd == pytest.approx(0.025)


def test_vedett_osztaly_lefele_soha():
    ny = ([_ny("feldwebel|tanacs", "kozep", 1.0) for _ in range(30)]
          + [_ny("feldwebel|tanacs", "olcso", 1.0, tabla="kozep") for _ in range(80)])
    d = tanulo.tabla_keszit(ny).dontesek["feldwebel|tanacs"]
    assert d.irany == "marad" and "védett" in d.indok


def test_felfele_ha_a_tabla_szintje_merten_rossz():
    rossz = [_ny("feldwebel|elemzes", "olcso", 0.2) for _ in range(40)]
    jobb = [_ny("feldwebel|elemzes", "kozep", 0.95, tabla="olcso") for _ in range(25)]
    assert tanulo.tabla_keszit(rossz).dontesek["feldwebel|elemzes"].irany == "fel_proba"
    assert tanulo.tabla_keszit(rossz + jobb).dontesek["feldwebel|elemzes"].irany == "fel"
    ugyanolyan = [_ny("feldwebel|elemzes", "kozep", 0.25, tabla="olcso") for _ in range(25)]
    d = tanulo.tabla_keszit(rossz + ugyanolyan).dontesek["feldwebel|elemzes"]
    assert d.irany == "marad" and "szűk keresztmetszet" in d.indok and "⚠" in tanulo.jelentes(tanulo.tabla_keszit(rossz + ugyanolyan))


def test_futasidoben_arnyek_nem_valt_el_valt_ki_hallgat(monkeypatch):
    ny = ([_ny("feldwebel|adat", "kozep", 1.0) for _ in range(30)]
          + [_ny("feldwebel|adat", "olcso", 1.0, tabla="kozep") for _ in range(120)])
    t = tanulo.tabla_keszit(ny)
    monkeypatch.setenv("TANULO_MOD", "arnyek")
    assert tanulo.szint("feldwebel|adat", "kozep", t=t) == ("kozep", "tanulo-arnyek:le->olcso")
    monkeypatch.setenv("TANULO_MOD", "el")
    assert tanulo.szint("feldwebel|adat", "kozep", t=t)[0] == "olcso"
    assert tanulo.szint("feldwebel|adat", "okos", t=t) == ("okos", "")      # más táblaszintre az ítélet nem vihető át
    monkeypatch.setenv("TANULO_MOD", "ki")
    assert tanulo.szint("feldwebel|adat", "kozep", t=t) == ("kozep", "")


def test_felfedezes_alapbol_ki_es_vedettet_nem_erint(monkeypatch):
    monkeypatch.setenv("TANULO_MOD", "el")
    ures = tanulo.Tabla()
    assert all(tanulo.szint("feldwebel|adat", "kozep", kor_id=f"k{i}", t=ures)[0] == "kozep" for i in range(200))
    monkeypatch.setenv("TANULO_FELFEDEZES", "10")
    lent = sum(tanulo.szint("feldwebel|adat", "kozep", kor_id=f"k{i}", t=ures)[0] == "olcso" for i in range(1000))
    assert 60 < lent < 140
    assert all(tanulo.szint("strategiai|elemzes", "okos", kor_id=f"k{i}", t=ures)[0] == "okos" for i in range(300))


def test_frissit_es_olvas_a_kv_taron_at():
    tar, kv = MemNyomtar(), pgtar.MemKv()
    for n in ([_ny("a|adat", "kozep", 1.0) for _ in range(30)] + [_ny("a|adat", "olcso", 1.0, tabla="kozep") for _ in range(120)]):
        n.kezdet = 5_000_000.0
        tar.rogzit(n)
    tanulo.frissit(tar, kv, most=5_000_100.0)
    assert tanulo.tabla(kv).dontesek["a|adat"].javasolt == "olcso"
    assert "↓ a|adat: kozep → olcso" in tanulo.jelentes(tanulo.tabla(kv), havi_korok={"a|adat": 1000})


def test_kapu_ok():
    elotte = {"cel": 0.50, "mas": 0.90, "harmadik": 0.80}
    assert tanulo.kapu_ok(elotte, {"cel": 0.60, "mas": 0.88, "harmadik": 0.80}, "cel").ok
    ront = tanulo.kapu_ok(elotte, {"cel": 0.70, "mas": 0.80, "harmadik": 0.80}, "cel")
    assert not ront.ok and "mas" in ront.romlott
    assert not tanulo.kapu_ok(elotte, {"cel": 0.51, "mas": 0.90, "harmadik": 0.80}, "cel").ok
    assert not tanulo.kapu_ok(elotte, {"cel": 0.70, "mas": 0.90}, "cel").ok     # az eltűnt klaszter romlás


def test_eljaras_jeloltek_a_hosszabb_sor_elnyeli_a_reszeit():
    jo = [_ny("a|kereses", "kozep", 1.0, eszkozok=["web_search", "web_fetch", "studio"]) for _ in range(4)]
    hurok = [_ny("a|kereses", "kozep", 1.0, eszkozok=["web_search"] * 5)]
    rossz = [_ny("a|kereses", "kozep", 0.1, eszkozok=["gmail_search", "send_email"]) for _ in range(5)]
    jeloltek = tanulo.eljaras_jeloltek(jo + hurok + rossz)
    assert [j.eszkozsor for j in jeloltek] == [("web_search", "web_fetch", "studio")]
    assert jeloltek[0].gyakorisag == 4
