"""A telefonos megbízás (megfelelés, párhuzamos gyűjtés, EGY lekötés) és a Kassza számolása (ütem, küszöb, ismeretlen)."""
import asyncio
from datetime import datetime, timedelta

import pytest

import kassza
import megbizas as mb
from kassza import Meres, RiasztasNaplo
from megbizas import Ajanlat, Bilokacio, Celpont, Idoablak, Megbizas, MegbizasHiba

BP = mb.BUDAPEST
KEDD_10 = datetime(2026, 12, 1, 10, 0, tzinfo=BP)          # kedd délelőtt: hívható
MOST = KEDD_10.timestamp()


def _m(**kw):
    alap = dict(cel="fogorvosi időpont a héten, délután", megbizo="Kende Tamás", engedely="kommandant: »foglalj fogorvost«",
                idoablakok=[Idoablak(KEDD_10.replace(hour=13), KEDD_10.replace(hour=18)),
                            Idoablak(KEDD_10.replace(day=2, hour=13), KEDD_10.replace(day=2, hour=18))])
    return Megbizas(**{**alap, **kw})


def _a(nev, ora, nap=1, ar=None, tartas=True, **kw):
    return Ajanlat(hivott=nev, szam="+3611" + nev[-1] * 6, ar=ar, idopont=KEDD_10.replace(day=nap, hour=ora),
                   tartas_ig=MOST + 1800 if tartas else None, idezet=f"{nev}: {ora} órakor van hely", rogzitve=MOST, **kw)


class Telefon:
    """Hamis telefon: feljegyzi a hívásokat; a `valaszok` adja az ajánlatot, a `lekot_ok` a lekötés sikerét."""

    def __init__(self, valaszok, lekot_ok=None, lekot_hiba=()):
        self.valaszok, self.lekot_ok, self.lekot_hiba = valaszok, lekot_ok or {}, set(lekot_hiba)
        self.naplo, self.egyszerre, self.csucs = [], 0, 0

    async def __call__(self, c, m, szakasz, ajanlat):
        self.naplo.append((szakasz, c.nev))
        if szakasz == "gyujtes":
            self.egyszerre += 1
            self.csucs = max(self.csucs, self.egyszerre)
            await asyncio.sleep(0.01)
            self.egyszerre -= 1
            v = self.valaszok.get(c.nev)
            if isinstance(v, Exception):
                raise v
            return v
        if szakasz == "lekotes":
            if c.nev in self.lekot_hiba:
                raise ConnectionError("megszakadt")
            return self.lekot_ok.get(c.nev, True)
        return True


def _fut(m, telefon, nevek):
    b = Bilokacio(telefon, ora=lambda: MOST, most_dt=lambda: KEDD_10)
    return asyncio.run(b.fut(m, [Celpont(n, "+3611" + n[-1] * 6) for n in nevek]))


# ── megbízás ──

def test_megbizas_engedely_nelkul_es_eloleggel_nem_el():
    with pytest.raises(MegbizasHiba, match="felhatalmazás"):
        _m(engedely=" ").ellenoriz(MOST)
    with pytest.raises(MegbizasHiba, match="előleg"):
        _m(eloleg=True).ellenoriz(MOST)
    with pytest.raises(MegbizasHiba, match="lejárt"):
        _m(ervenyes_ig=MOST - 1).ellenoriz(MOST)
    with pytest.raises(MegbizasHiba, match="adatfajta"):
        _m(kiadhato=("nev", "bankkartya")).ellenoriz(MOST)
    assert _m().kimondhato("nev") and not _m().kimondhato("taj")


def test_megfeleles_ar_idoablak_eloleg():
    m = _m(max_ar=25000)
    assert mb.megfelel(m, _a("A1", 15, ar=20000), most=MOST) == (True, [])
    assert "drágább" in mb.megfelel(m, _a("A1", 15, ar=30000), most=MOST)[1][0]
    assert "időablak" in mb.megfelel(m, _a("A1", 11), most=MOST)[1][0]
    assert "pénznem" in mb.megfelel(m, _a("A1", 15, ar=50, penznem="EUR"), most=MOST)[1][0]
    assert "előleg" in mb.megfelel(m, _a("A1", 15, feltetel="5000 Ft előleg kell"), most=MOST)[1][0]
    naiv = Ajanlat("A1", "+361", idopont=datetime(2026, 12, 1, 15))
    assert "időzóna" in mb.megfelel(m, naiv, most=MOST)[1][0]


def test_hivhato_ido_es_nyitomondat():
    assert mb.hivhato(KEDD_10) and not mb.hivhato(KEDD_10.replace(hour=19)) and not mb.hivhato(KEDD_10.replace(day=6, hour=10))
    assert "gépi asszisztense" in mb.nyito_mondat(_m()) and "Kende Tamás" in mb.nyito_mondat(_m())
    gy = mb.hivas_utasitas(_m(max_ar=25000), "gyujtes")
    assert "Véglegeset ne mondj" in gy and "NE mondd ki" in gy and "taj" not in gy


# ── bilokáció ──

def test_gyujtes_parhuzamos_lekotes_egy_es_a_tobbi_visszamondva():
    t = Telefon({"R1": _a("R1", 16, nap=2), "R2": _a("R2", 14), "R3": _a("R3", 11), "R4": None})
    e = _fut(_m(lekothet=True), t, ["R1", "R2", "R3", "R4"])
    assert e.allapot == "lekotve" and e.lekotve.hivott == "R2"          # a legkorábbi megfelelő
    assert t.csucs > 1                                                   # a gyűjtés valóban párhuzamos
    assert [n for s, n in t.naplo if s == "lekotes"] == ["R2"]           # EGY lekötés
    assert sorted(e.visszamondva) == ["R1", "R3"]                        # aki tartott, annak szóltunk — a kiesettnek is
    assert [x[0].hivott for x in e.kiesett] == ["R3"] and "R2" in e.osszegzes()
    # a gyűjtés alatt egyetlen lekötő hívás sem indult
    elso_lekotes = next(i for i, (s, _) in enumerate(t.naplo) if s == "lekotes")
    assert all(s == "gyujtes" for s, _ in t.naplo[:elso_lekotes]) and len(t.naplo[:elso_lekotes]) == 4


def test_ha_az_elso_nemet_mond_a_kovetkezo_jon():
    t = Telefon({"R1": _a("R1", 14), "R2": _a("R2", 15)}, lekot_ok={"R1": False})
    e = _fut(_m(lekothet=True), t, ["R1", "R2"])
    assert e.lekotve.hivott == "R2" and e.visszamondva == ["R1"]


def test_megszakadt_lekotes_megall_nincs_kettos_lekotes():
    t = Telefon({"R1": _a("R1", 14), "R2": _a("R2", 15)}, lekot_hiba={"R1"})
    e = _fut(_m(lekothet=True), t, ["R1", "R2"])
    assert e.allapot == "megszakitva" and e.lekotve is None
    assert [n for s, n in t.naplo if s == "lekotes"] == ["R1"]           # R2-t NEM próbálta
    assert not any(s == "visszamondas" for s, _ in t.naplo) and "R1" in e.visszamondando[0]


def test_lekotes_nelkuli_megbizas_valasztasra_var_es_a_kommandant_valaszt():
    t = Telefon({"R1": _a("R1", 14), "R2": _a("R2", 15)})
    m = _m(lekothet=False)
    b = Bilokacio(t, ora=lambda: MOST, most_dt=lambda: KEDD_10)

    async def menet():
        e = await b.fut(m, [Celpont("R1", "+36111"), Celpont("R2", "+36112")])
        assert e.allapot == "valasztasra_var" and not any(s != "gyujtes" for s, _ in t.naplo)
        await b.lekot(m, e, valasztott=e.megfelelo[1])
        await b.lekot(m, e)             # másodszor nem köt le újra
        return e
    e = asyncio.run(menet())
    assert e.lekotve.hivott == "R2" and e.visszamondva == ["R1"]
    assert [n for s, n in t.naplo if s == "lekotes"] == ["R2"]


def test_nincs_megfelelo_ajanlat_a_tartasokat_visszamondja():
    t = Telefon({"R1": _a("R1", 11), "R2": ConnectionError("nem vették fel")})
    e = _fut(_m(lekothet=True), t, ["R1", "R2"])
    assert e.allapot == "nincs_megfelelo" and e.visszamondva == ["R1"] and e.nem_hivott[0][0] == "R2"


def test_egy_szamot_egyszer_hiv_es_hivhato_idon_kivul_nem_indul():
    t = Telefon({"R1": _a("R1", 14)})
    b = Bilokacio(t, ora=lambda: MOST, most_dt=lambda: KEDD_10)
    e = asyncio.run(b.fut(_m(), [Celpont("R1", "+36 1 111"), Celpont("R1b", "+361111"), Celpont("X", "")]))
    assert e.hivva == 1 and {ok for _, ok in e.nem_hivott} == {"ezt a számot már hívom", "nincs telefonszám"}
    este = Bilokacio(t, ora=lambda: MOST, most_dt=lambda: KEDD_10.replace(hour=20))
    assert asyncio.run(este.fut(_m(), [Celpont("R1", "+361")])).allapot == "megszakitva"


# ── kassza ──

N = kassza.NAP


def test_fogyas_utem_a_feltoltest_kihagyja_keves_adatbol_nincs():
    most = 100 * N
    m = [Meres(most - 4 * N, 40.0), Meres(most - 3 * N, 30.0), Meres(most - 2 * N, 130.0), Meres(most - N, 120.0), Meres(most, 110.0)]
    assert kassza.fogyas_utem(m, most=most) == pytest.approx(10.0)       # a +100-as feltöltés nem rontja el
    assert kassza.fogyas_utem(m[:1], most=most) is None
    assert kassza.fogyas_utem([Meres(most - 3600, 10.0), Meres(most, 9.0)], most=most) is None     # egy óra nem ütem
    assert kassza.fogyas_utem([Meres(most - 20 * N, 99.0), Meres(most, 1.0)], most=most) is None   # az ablakon kívüli nem számít
    # 11-30 (10): a PG mikroszekundumra kerekít — a „most” mérése visszaolvasva egy hajszállal később is számít
    assert kassza.fogyas_utem([Meres(most - 2 * N, 30.0), Meres(most + 1e-6, 10.0)], most=most) == pytest.approx(10.0)


def test_ismeretlen_nem_nulla():
    most = 100 * N
    a = kassza.allapot("SiliconFlow", [Meres(most - 2 * N, 12.0), Meres(most - 30 * 3600, None, hiba="HTTP 503"),
                                       Meres(most, None, hiba="HTTP 503")], most=most)
    assert a.egyenleg is None and a.ismeretlen_ota_ora == 30.0 and "ismeretlen" in a.sor() and "0" not in a.sor().split("(")[0]
    naplo = RiasztasNaplo()
    (r,) = kassza.riasztasok([a], naplo, most=most)
    assert r.fajta == "ismeretlen" and "nem azt jelenti, hogy nulla" in r.szoveg
    assert kassza.riasztasok([a], naplo, most=most + 3600) == []         # egyszer szól


def test_kuszob_egyszer_szol_szigorodik_es_feltoltes_utan_ujra_eles():
    most = 100 * N
    naplo = RiasztasNaplo()

    def all_(egyenleg, eltol=0.0):
        m = [Meres(most + eltol - 2 * N, egyenleg + 20.0), Meres(most + eltol, egyenleg)]     # napi 10
        return kassza.allapot("Anthropic", m, most=most + eltol)
    assert kassza.riasztasok([all_(120.0)], naplo, most=most) == []                          # 12 nap: csend
    (r7,) = kassza.riasztasok([all_(60.0)], naplo, most=most)                                # 6 nap
    assert r7.kuszob == 7 and "⚠" in r7.szoveg
    assert kassza.riasztasok([all_(50.0)], naplo, most=most) == []                           # 5 nap: ugyanaz a küszöb
    (r3,) = kassza.riasztasok([all_(25.0)], naplo, most=most)                                # 2,5 nap
    assert r3.kuszob == 3 and "⛔" in r3.szoveg
    naplo2 = RiasztasNaplo.szotarbol(naplo.szotar())                                         # mentés és visszatöltés
    assert kassza.riasztasok([all_(20.0)], naplo2, most=most) == []
    assert kassza.riasztasok([all_(300.0)], naplo2, most=most) == [] and "Anthropic" not in naplo2.kuszob   # feltöltés
    assert kassza.riasztasok([all_(25.0)], naplo2, most=most)[0].kuszob == 3                 # újra szól


def test_402_azonnal_es_naponta_legfeljebb_egyszer():
    most = 100 * N
    a = kassza.allapot("SiliconFlow", [Meres(most, 0.4)], most=most)
    naplo = RiasztasNaplo()
    (r,) = kassza.riasztasok([a], naplo, most=most, hibak_402={"SiliconFlow"})
    assert r.fajta == "402" and "0.40" in r.szoveg
    assert kassza.riasztasok([a], naplo, most=most + 3600, hibak_402={"SiliconFlow"}) == []
    assert kassza.riasztasok([a], naplo, most=most + 25 * 3600, hibak_402={"SiliconFlow"})[0].fajta == "402"


def test_kezi_egyenlegbol_becsles_jelolve():
    most = 100 * N
    kezi = Meres(most - 3 * N, 50.0, forras="kezi")
    becs = kassza.becsult_egyenleg(kezi, [(most - 2 * N, 4.0), (most - N, 6.0), (most - 5 * N, 99.0)], most=most)
    assert becs == 40.0
    a = kassza.allapot("Hostman", [kezi, Meres(most, becs, forras="becsles")], most=most, penznem="EUR")
    assert a.becsult and a.sor().startswith("Hostman: ~40.00 EUR") and a.napok_hatra == 12.0


def test_lejarat_30_es_7_napnal_megujitas_utan_ujra():
    most = 100 * N
    naplo = RiasztasNaplo()
    assert kassza.lejarat_riasztas("echolotnews.com", most + 40 * N, naplo, most=most) is None
    assert kassza.lejarat_riasztas("echolotnews.com", most + 20 * N, naplo, most=most).kuszob == 30
    assert kassza.lejarat_riasztas("echolotnews.com", most + 19 * N, naplo, most=most) is None
    assert "⛔" in kassza.lejarat_riasztas("echolotnews.com", most + 5 * N, naplo, most=most).szoveg
    assert kassza.lejarat_riasztas("echolotnews.com", most + 365 * N, naplo, most=most) is None
    assert kassza.lejarat_riasztas("echolotnews.com", most + 25 * N, naplo, most=most).kuszob == 30


def test_tabla_a_legsurgosebb_elol():
    most = 100 * N
    sf = kassza.allapot("SiliconFlow", [Meres(most - 2 * N, 30.0), Meres(most, 10.0)], most=most)
    an = kassza.allapot("Anthropic", [Meres(most - 2 * N, 220.0), Meres(most, 200.0)], most=most)
    rw = kassza.allapot("Railway", [Meres(most, None, hiba="nincs API")], most=most)
    assert [s.split(":")[0] for s in kassza.tabla([an, rw, sf]).splitlines()] == ["SiliconFlow", "Anthropic", "Railway"]
