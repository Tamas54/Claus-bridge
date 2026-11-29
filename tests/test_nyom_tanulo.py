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
    assert "↓ a|adat: közép → olcsó" in tanulo.jelentes(tanulo.tabla(kv), havi_korok={"a|adat": 1000})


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


# ── 11-29 (01): a stratégiai Feldwebel-kör osztálya, a védett őr, a háttér-író ──

def test_a_strategiai_feldwebel_kor_a_strategiai_csaladba_esik_es_vedett():
    """A stratégiai mód a Feldwebelen belül fut (`strategiai.CEL_FELDWEBEL`), és a kézi tábla Opusra teszi: a nyom
    osztálya is `strategiai|…` legyen — különben nem védett, és a rendes Feldwebel-körökkel egy statisztikába keveredik."""
    import strategiai
    assert nyom.cel_csalad(strategiai.CEL_FELDWEBEL) == "strategiai"
    assert tanulo.vedett(nyom.osztalyoz(strategiai.CEL_FELDWEBEL, "Értékeld a helyzetet"))
    assert nyom.cel_csalad("feldwebel/telegram") == "feldwebel" and nyom.cel_csalad("ugynok/12/futas") == "ugynok"


def _hamis_tabla(osztaly, tabla_szint, javasolt, irany="le"):
    return tanulo.Tabla(dontesek={osztaly: tanulo.Dontes(osztaly, tabla_szint, javasolt, irany=irany, indok="kézzel")})


@pytest.mark.parametrize("osztaly,tabla_szint,javasolt", [
    ("strategiai|elemzes", "okos", "kozep"), ("nachtschicht|dokumentum", "kozep", "olcso"),
    ("feldwebel|tanacs", "kozep", "olcso"), ("ugynok|tanacs", "okos", "olcso")])
def test_vedett_osztaly_hamis_le_dontessel_sem_megy_lejjebb(monkeypatch, caplog, osztaly, tabla_szint, javasolt):
    t = _hamis_tabla(osztaly, tabla_szint, javasolt)
    for m in ("el", "arnyek"):
        monkeypatch.setenv("TANULO_MOD", m)
        with caplog.at_level("WARNING", logger="tanulo"):
            assert tanulo.szint(osztaly, tabla_szint, t=t) == (tabla_szint, "")
    assert sum("VÉDETT" in r.getMessage() for r in caplog.records) == 2
    # felfelé a védett osztály is mehet
    monkeypatch.setenv("TANULO_MOD", "el")
    if tabla_szint != "okos":
        assert tanulo.szint(osztaly, tabla_szint, t=_hamis_tabla(osztaly, tabla_szint, "okos", "fel"))[0] == "okos"


def test_ismeretlen_javasolt_szint_a_tablaszintet_hagyja(monkeypatch):
    monkeypatch.setenv("TANULO_MOD", "el")
    assert tanulo.szint("a|adat", "kozep", t=_hamis_tabla("a|adat", "kozep", "szuper")) == ("kozep", "")


class _LassuTar:
    """Háttérben írt tár (`hatter = True`), amelynek az írása a teszt jelére fejeződik be."""
    hatter = True

    def __init__(self, hiba=None):
        import threading
        self.mehet = threading.Event()
        self.irva = []
        self.hiba = hiba

    def rogzit(self, n):
        self.mehet.wait(5)
        if self.hiba:
            raise self.hiba
        self.irva.append(n.kor_id)


def test_a_hatter_iro_a_kort_nem_varatja_es_az_urit_a_futo_irast_is_kivarja():
    tar = _LassuTar()
    with nyom.kor("x", "y", tar=tar) as gy:
        gy.valasz = "ok"
    assert tar.irva == [] and not nyom.urit(0.05)        # az írás még fut: az ürítés nem hazudik üreset
    tar.mehet.set()
    assert nyom.urit(5) and tar.irva == [gy.nyom.kor_id]


def test_a_hatter_iro_hibaja_csak_figyelmeztetes(caplog):
    tar = _LassuTar(hiba=RuntimeError("nincs adatbázis"))
    tar.mehet.set()
    with caplog.at_level("WARNING", logger="nyom"):
        with nyom.kor("x", "y", tar=tar) as gy:
            gy.valasz = "ok"
        assert nyom.urit(5)
    assert [r.getMessage() for r in caplog.records if r.name == "nyom"] == [
        f"nyom: a kör ({gy.nyom.kor_id}) rögzítése nem sikerült: nincs adatbázis"]


def test_a_memoria_tar_szinkron_marad():
    tar = MemNyomtar()
    with nyom.kor("x", "y", tar=tar) as gy:
        gy.valasz = "ok"
    assert [n.kor_id for n in tar.listaz()] == [gy.nyom.kor_id]      # ürítés nélkül is ott van


def test_tele_sornal_a_nyom_elvesz_de_a_kor_nem_all_meg(monkeypatch, caplog):
    tar = _LassuTar()
    monkeypatch.setattr(nyom, "SOR_MAX", 1)
    import time as _t
    with caplog.at_level("WARNING", logger="nyom"):
        for i in range(3):              # az első fut (kivéve a sorból), a második vár, a harmadik elvész
            with nyom.kor("x", "y", tar=tar) as gy:
                gy.valasz = "ok"
            vege = _t.monotonic() + 5
            while i == 0 and nyom._IRO.varakozik() and nyom._IRO._sor and _t.monotonic() < vege:
                _t.sleep(0.005)         # megvárjuk, hogy az író kivegye az elsőt
    tar.mehet.set()
    assert nyom.urit(5) and len(tar.irva) == 2
    assert any("sora tele" in r.getMessage() for r in caplog.records)


# ── 11-29, a C ügynök jelzése alapján: üres válasz és mellékhívás ─────────────

def test_ures_valasznal_a_tobbi_jel_is_megmarad():
    pont, jelek = nyom.kimenet_pont("", eszkozok=["a", "b"], eszkoz_hibak=["b"], csonka=True, tartalek=True,
                                    korplafon=True)
    assert pont == 0.0
    assert jelek == {"ures": True, "korplafon": True, "csonka": True, "tartalek": True, "eszkozhiba": ["b"]}
    assert nyom.kimenet_pont("  ")[1] == {"ures": True}


def test_mellekhivas_a_kor_arat_noveli_a_szintjet_nem():
    tar = nyom.MemNyomtar()
    with nyom.kor("ugynok/7/futas", "Elemezd a piacot", tar=tar) as gy:
        nyom.hivas(modell="claude-sonnet-5-5", szint="kozep", tabla_szint="kozep", usd=0.01, be=100, ki=50)
        with nyom.mellek():
            nyom.hivas(modell="claude-opus-5-5", szint="okos", tabla_szint="okos", usd=0.05, be=10, ki=5,
                       csonka=True, tartalek=True)
        nyom.hivas(modell="claude-sonnet-5-5", szint="kozep", usd=0.01)
        gy.valasz = "kész"
    nyom.urit(5) if hasattr(nyom, "urit") else None
    n = tar.listaz()[0]
    assert (n.szint, n.modell, n.tabla_szint) == ("kozep", "claude-sonnet-5-5", "kozep")
    assert n.hivasok == 3 and round(n.usd, 6) == 0.07 and n.be_token == 110
    assert n.jelek.get("mellekhivas") == 1 and "csonka" not in n.jelek and "tartalek" not in n.jelek
    assert nyom._MELLEK.get() is False          # a blokk után visszaáll


def test_strategiai_modu_kapuhivas_a_kort_strategiai_osztalyba_teszi():
    """A Feldwebel-kör célja `feldwebel/telegram`, de stratégiai módban a kapu `feldwebel/strategiai/telegram`-mal hív:
    a nyom osztálya ugyanaz legyen, amit a kapu a tanulónak ad (védett, és nem keveredik a rendes körökkel)."""
    tar = nyom.MemNyomtar()
    kerdes = "Gondold végig alaposan a stratégiát a következő negyedévre"
    with nyom.kor("feldwebel/telegram", kerdes, tar=tar) as gy:
        assert gy.nyom.osztaly == "feldwebel|elemzes"
        nyom.hivas(modell="claude-opus-5-5", szint="okos", usd=0.2, cel="feldwebel/strategiai/telegram")
        gy.valasz = "Három változat …"
    nyom.urit(5) if hasattr(nyom, "urit") else None
    n = tar.listaz()[0]
    assert n.osztaly == "strategiai|elemzes" == nyom.osztalyoz("feldwebel/strategiai/telegram", kerdes)
    assert n.jelek["kor_cel_osztaly"] == "feldwebel|elemzes"
    assert tanulo.vedett(n.osztaly)
    # a rendes kapuhívás nem mozdítja
    with nyom.kor("feldwebel/telegram", kerdes, tar=tar) as gy:
        nyom.hivas(modell="claude-sonnet-5-5", szint="kozep", cel="feldwebel/telegram")
    assert gy.nyom.osztaly == "feldwebel|elemzes"


def test_szunet_alatt_a_hivas_nem_megy_a_korbe():
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "szia", tar=tar) as gy:
        with nyom.szunet():
            assert nyom.aktiv() is None
            nyom.hivas(modell="claude-haiku-5-5", szint="olcso", usd=0.001)
        assert nyom.aktiv() is gy
        nyom.hivas(modell="claude-sonnet-5-5", szint="kozep", usd=0.01)
    assert gy.nyom.hivasok == 1 and gy.nyom.tabla_szint == "" and gy.nyom.szint == "kozep"


def test_a_jelentes_szovege_nevelovel_es_ekezettel():
    """A heti jelentést a Kommandant olvassa: „az okos szintről”, nem „a okos szintről”; „közép”, nem „kozep”."""
    stat = {"kozep": tanulo.Stat(n=32, siker=6.4, usd=0.1)}
    d = tanulo.dont("feldwebel|elemzes", stat, "kozep")
    assert d.irany == "fel_proba"
    assert d.indok.startswith("a közép szint itt mérten rossz") and "az okos szintről" in d.indok
    t = tanulo.Tabla(keszult=1.0, nyomok=32, dontesek={d.osztaly: d})
    assert "↑? feldwebel|elemzes: közép → okos. A közép szint" in tanulo.jelentes(t)


def test_a_jelentes_fejleceben_a_mod_ekezetes_neve(monkeypatch):
    d = tanulo.dont("feldwebel|elemzes", {"kozep": tanulo.Stat(n=32, siker=6.4, usd=0.1)}, "kozep")
    t = tanulo.Tabla(keszult=1.0, nyomok=3, dontesek={d.osztaly: d})
    for ertek, nev in (("arnyek", "árnyék"), ("el", "éles"), ("ki", "kikapcsolva")):
        monkeypatch.setenv("TANULO_MOD", ertek)
        assert tanulo.jelentes(t).startswith(f"Tanuló ({nev}): 3 nyom")
