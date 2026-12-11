"""A Faber kérelem-sora a Bridge-ben (Opus-prompt 09, 2. lépés) — `faber_sor.py`.

Amit ezek a tesztek őriznek (mindegyik a memória-soron ÉS — `FABER_SOR_TESZT_DSN` mellett — az eldobható Postgresen):
  1. az EGY kapu a gépi forrásra: HOPSZ_AUTO=0 → semmi; ugyanaz az aláírás 7 napig egyszer; napi plafon;
     a Kommandant kívánságára (telegram, kabin) nincs plafon;
  2. idempotens felvétel: ugyanaz a `forras_kulcs` (pl. a relay-üzenet száma) egyszer lesz kérelem;
  3. a gazda: a `FABER_FELHO_MUHELYEK` műhelyének kérelme a felhőé, a többi a gépé; a felvétel csak a saját gazdájút adja,
     és egy kérelmet csak egyszer;
  4. a munkás csak a saját gazdájú kérelmet írhatja; ismeretlen mező és állapot elutasítva;
  5. a KERET előre lefoglalva: kérelmenként 10, havonta 120 dollár; a futó foglalás is számít; kereten túl nem indul;
     a zárás a tényleges költséggel számol el, és a kérelem költségéhez adja (árnyéknál nem);
  6. az árnyék: a gép kérelmét a felhő is lefuttatja, a kérelem állapotához nem nyúl, legfeljebb FABER_ARNYEK_MAX-szor;
  7. az átvétel: a gép régi sorai azonos számmal, a számláló utánuk lép;
  8. a kabin összképe: hol fut, mennyit költött, mi vár;
  9. a gépi Faber 11-30 utáni mezői (12-11): `kommandant_szava`, `csendes`, az írható `dontes_ideje`, a
     `feltoltes_hiba` állapot — a felvételnél, az írásnál és az átvételnél; a régi táblához a hiányzó oszlop hozzáadódik.
"""
import os
from datetime import datetime, timedelta, timezone

import pytest

import faber_sor

DSN = os.environ.get("FABER_SOR_TESZT_DSN", "")


def _sorok():
    yield "mem", lambda: faber_sor.MemSor()
    if DSN:
        def pg():
            import psycopg
            with psycopg.connect(DSN, autocommit=True) as k:      # eldobható konténer: tiszta lap tesztenként
                k.execute("DROP TABLE IF EXISTS faber_futas, faber_sor, bridge_kv")
            faber_sor.pgtar._SEMA_KESZ.clear()
            return faber_sor.PgSor(DSN)
        yield "pg", pg


SOROK = list(_sorok())


@pytest.fixture(params=[n for n, _ in SOROK])
def sor(request, monkeypatch):
    for v in ("FABER_FELHO_MUHELYEK", "FABER_ARNYEK_MUHELYEK", "FABER_KERET_KERELEM_USD", "FABER_KERET_HAVI_USD",
              "FABER_KERET_MIN_USD", "FABER_ARNYEK_MAX", "HOPSZ_NAPI_MAX"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    return dict(SOROK)[request.param]()


def _hopsz(s, alairas="00112233aabbccdd", **kw):
    return s.uj(forras="hopsz", repo="bridge", kivansag=f"HOPSZ: x nem ment [hopsz:{alairas}]", alairas=alairas, **kw)


# ── 1. a kapu ─────────────────────────────────────────────────────────────

def test_gepi_forras_kapuja(sor, monkeypatch):
    monkeypatch.setenv("HOPSZ_AUTO", "0")
    assert _hopsz(sor)["kihagyva"] == "HOPSZ_AUTO=0"
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    elso = _hopsz(sor)
    assert elso["uj"] and elso["id"]
    assert "7 napon belül" in _hopsz(sor)["kihagyva"]              # ugyanaz az aláírás
    monkeypatch.setenv("HOPSZ_NAPI_MAX", "2")
    assert _hopsz(sor, "aaaaaaaaaaaaaaaa")["uj"]
    assert "napi plafon (2)" in _hopsz(sor, "bbbbbbbbbbbbbbbb")["kihagyva"]
    # a tanuló ugyanazon a kapun: a plafon közös
    assert "napi plafon" in sor.uj(forras="tanulo", repo="bridge", kivansag="tanuló: osztály rossz",
                                   alairas="cccccccccccccccc")["kihagyva"]
    # a Kommandant kívánságára nincs plafon
    assert sor.uj(forras="telegram-szoban", repo="bridge", kivansag="legyen egy új gomb")["uj"]


def test_regi_alairas_8_nap_utan_ujra_mehet(sor):
    regi = datetime.now(timezone.utc) - timedelta(days=8)
    assert _hopsz(sor, most=regi)["uj"]
    assert _hopsz(sor)["uj"]


# ── 2. idempotencia ───────────────────────────────────────────────────────

def test_ugyanaz_a_relay_uzenet_egyszer(sor):
    a = sor.uj(forras="telegram", repo="bridge", kivansag="k", forras_kulcs="relay:91")
    b = sor.uj(forras="telegram", repo="bridge", kivansag="k", forras_kulcs="relay:91")
    assert a["uj"] and not b["uj"] and a["id"] == b["id"]


# ── 3. a gazda és a felvétel ─────────────────────────────────────────────

def test_gazda_es_felvetel(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    kb = sor.uj(forras="telegram", repo="bridge", kivansag="bridge-kérés")["id"]
    km = sor.uj(forras="telegram", repo="memoria-rag", kivansag="tudásbázis-kérés")["id"]
    assert sor.kerelem(kb)["gazda"] == "felho" and sor.kerelem(km)["gazda"] == "gep"
    g = sor.felvesz("gep", ["memoria-rag", "bridge"])
    assert g["kerelem"]["id"] == km and g["kerelem"]["allapot"] == "dolgozik"
    assert sor.felvesz("gep", ["memoria-rag", "bridge"])["kerelem"] is None    # a bridge-et a gép nem kapja
    f = sor.felvesz("felho", ["bridge"], keret=True)
    assert f["kerelem"]["id"] == kb and f["keret_usd"] == 10.0
    assert sor.felvesz("felho", ["bridge"], keret=True)["kerelem"] is None    # egyszer
    with pytest.raises(faber_sor.SorHiba):
        sor.felvesz("tolvaj", ["bridge"])


# ── 4. a munkás joga ──────────────────────────────────────────────────────

def test_munkas_csak_a_sajatjat_irja(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    kb = sor.uj(forras="telegram", repo="bridge", kivansag="b")["id"]
    km = sor.uj(forras="telegram", repo="memoria-rag", kivansag="m")["id"]
    with pytest.raises(faber_sor.SorHiba):
        sor.allit(kb, {"allapot": "jovahagyasra_var"}, munkas="gep")
    with pytest.raises(faber_sor.SorHiba):
        sor.allit(km, {"jelentes": "x"}, munkas="felho")
    with pytest.raises(faber_sor.SorHiba, match="nem írható"):
        sor.allit(km, {"gazda": "felho"}, munkas="gep")
    with pytest.raises(faber_sor.SorHiba, match="ismeretlen állapot"):
        sor.allit(km, {"allapot": "beolvasztom"}, munkas="gep")
    k = sor.allit(km, {"allapot": "jovahagyasra_var", "jelentes": "kész", "dontes": "mehet"}, munkas="gep")
    assert k["allapot"] == "jovahagyasra_var" and k["dontes_ideje"]


# ── 5. a keret ────────────────────────────────────────────────────────────

def test_keret_kerelemenkent_es_havonta(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    monkeypatch.setenv("FABER_KERET_HAVI_USD", "25")
    ids = [sor.uj(forras="telegram", repo="bridge", kivansag=f"k{i}")["id"] for i in range(4)]
    f1 = sor.felvesz("felho", ["bridge"], keret=True)
    f2 = sor.felvesz("felho", ["bridge"], keret=True)
    assert (f1["keret_usd"], f2["keret_usd"]) == (10.0, 10.0)
    f3 = sor.felvesz("felho", ["bridge"], keret=True)
    assert f3["keret_usd"] == 5.0                                  # a hónapból már csak 5 maradt (két futó foglalás)
    assert "kereten túl" in sor.felvesz("felho", ["bridge"], keret=True)["ok"]
    sor.futas_zar(f1["futas_id"], munkas="felho", allapot="kesz", koltseg_usd=2.4)
    assert sor.kerelem(ids[0])["koltseg_usd"] == pytest.approx(2.4)
    f4 = sor.felvesz("felho", ["bridge"], keret=True)               # a felszabadult 7,6-ből
    assert f4["kerelem"]["id"] == ids[3] and f4["keret_usd"] == pytest.approx(7.6)
    h = sor.honap_osszeg()
    assert h["koltes"] == pytest.approx(2.4) and h["foglalt"] == pytest.approx(22.6)


def test_kerelem_kerete_tobb_futason_at(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    kid = sor.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    f = sor.felvesz("felho", ["bridge"], keret=True)
    sor.futas_zar(f["futas_id"], munkas="felho", allapot="bukott", koltseg_usd=9.5, kerelem={"allapot": "uj"})
    g = sor.felvesz("felho", ["bridge"], keret=True)                # újra sorban, de a kérelem keretéből 0,5 maradt
    assert g["kerelem"] is None and "kereten túl" in g["ok"]
    assert sor.kerelem(kid)["allapot"] == "uj"


def test_futas_zarasa_egyszer_es_a_sajat_munkase(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    sor.uj(forras="telegram", repo="bridge", kivansag="k")
    f = sor.felvesz("felho", ["bridge"], keret=True)
    with pytest.raises(faber_sor.SorHiba):
        sor.futas_zar(f["futas_id"], munkas="gep", allapot="kesz")
    sor.futas_zar(f["futas_id"], munkas="felho", allapot="kesz", koltseg_usd=1.0, jelek=["x"])
    with pytest.raises(faber_sor.SorHiba, match="már zárva"):
        sor.futas_zar(f["futas_id"], munkas="felho", allapot="kesz")


# ── 6. az árnyék ──────────────────────────────────────────────────────────

def test_arnyek_nem_nyul_a_kerelemhez(sor, monkeypatch):
    monkeypatch.setenv("FABER_ARNYEK_MUHELYEK", "bridge")
    monkeypatch.setenv("FABER_ARNYEK_MAX", "2")
    ids = [sor.uj(forras="telegram", repo="bridge", kivansag=f"k{i}")["id"] for i in range(3)]
    g = sor.felvesz("gep", ["bridge"])                              # a gép dolgozik rajta
    a = sor.felvesz("felho", ["bridge"], arnyek=True, keret=True)
    assert a["kerelem"]["id"] == ids[0] and a["keret_usd"] == 10.0
    assert sor.kerelem(ids[0])["allapot"] == "dolgozik" and sor.kerelem(ids[0])["gazda"] == "gep"
    sor.futas_zar(a["futas_id"], munkas="felho", allapot="kesz", koltseg_usd=3.0, pr_szam=7,
                  kerelem={"allapot": "elesitve"})                 # árnyékban a kérelem-mezők nem írnak
    k = sor.kerelem(ids[0])
    assert k["allapot"] == "dolgozik" and float(k["koltseg_usd"]) == 0.0
    b = sor.felvesz("felho", ["bridge"], arnyek=True, keret=True)
    assert b["kerelem"]["id"] == ids[1]
    assert "elérte" in sor.felvesz("felho", ["bridge"], arnyek=True, keret=True)["ok"]
    sor.futas_zar(g["futas_id"], munkas="gep", allapot="kesz", diffstat="1 file")
    o = faber_sor.osszevetes(sor)
    assert {x["kerelem_id"] for x in o} == {ids[0], ids[1]}
    egy = next(x for x in o if x["kerelem_id"] == ids[0])
    assert egy["gep"]["diffstat"] == "1 file" and egy["felho"]["koltseg_usd"] == pytest.approx(3.0)


# ── 7. az átvétel ─────────────────────────────────────────────────────────

def test_atvetel_azonos_szammal(sor):
    regi = [{"id": 10, "forras": "hopsz", "repo": "bridge", "kivansag": "régi [hopsz:00112233aabbccdd]",
             "allapot": "elesitve", "letrehozva": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
             "jelentes": "kész", "dontes": "mehet"},
            {"id": 11, "forras": "telegram", "repo": "memoria-rag", "kivansag": "vár", "allapot": "jovahagyasra_var",
             "nonce": "abcdef123456"}]
    assert sor.atvesz(regi) == 2
    assert sor.atvesz(regi) == 0
    assert sor.kerelem(11)["nonce"] == "abcdef123456"
    assert sor.uj(forras="telegram", repo="bridge", kivansag="új")["id"] == 12
    assert "7 napon belül" in _hopsz(sor)["kihagyva"]             # a régi HOPSZ-aláírás a kapuban is számít


# ── 8. a kabin összképe ───────────────────────────────────────────────────

def test_osszkep(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    sor.uj(forras="telegram", repo="bridge", kivansag="a felhőé")
    sor.uj(forras="telegram", repo="memoria-rag", kivansag="a gépé")
    sor.felvesz("felho", ["bridge"], keret=True)
    sor.eletjel("felho", {"mod": "eles"})
    k = faber_sor.osszkep(sor)
    assert k["munkasok"]["felho"]["el"] and not k["munkasok"]["gep"]["el"]
    assert {"repo": "bridge", "gazda": "felho", "arnyek": False} in k["muhelyek"]
    assert len(k["var"]["dolgozik"]) == 1 and len(k["var"]["uj"]) == 1
    assert k["honap"]["foglalt"] == 10.0 and k["honap"]["marad"] == 110.0
    with pytest.raises(faber_sor.SorHiba):
        sor.eletjel("idegen")


# ── 9. a gépi Faber 11-30 utáni mezői (12-11) ────────────────────────────

def test_kommandant_szava_csendes_es_feltoltes_hiba(sor):
    a = sor.uj(forras="telegram", repo="bridge", kivansag="javítsd, de csak a Mehet-em után",
               kommandant_szava="javítsd, de csak a Mehet-em után", csendes=True)
    b = sor.uj(forras="telegram-szoban", repo="bridge", kivansag="a Feldwebel kívánsága")
    ka, kb = sor.kerelem(a["id"]), sor.kerelem(b["id"])
    assert ka["kommandant_szava"] == "javítsd, de csak a Mehet-em után" and ka["csendes"] is True
    assert kb["kommandant_szava"] is None and kb["csendes"] is False
    k = sor.allit(b["id"], {"kommandant_szava": "x", "csendes": 1, "allapot": "feltoltes_hiba"}, munkas="gep")
    assert k["kommandant_szava"] == "x" and k["csendes"] is True and k["allapot"] == "feltoltes_hiba"
    assert [s["id"] for s in sor.lista(10, allapotok=("feltoltes_hiba",))] == [b["id"]]
    assert sor.felvesz("gep", ["bridge"])["kerelem"]["id"] == a["id"]       # a feltoltes_hiba nem vehető fel újra


def test_dontes_ideje_irhato(sor):
    kid = sor.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    assert sor.allit(kid, {"dontes": "mehet"}, munkas="gep")["dontes_ideje"]       # a döntés ideje magától
    ido = datetime(2026, 12, 10, 19, 55, tzinfo=timezone.utc)
    k = sor.allit(kid, {"allapot": "elesitve", "dontes_ideje": ido.isoformat()}, munkas="gep")
    assert datetime.fromisoformat(k["dontes_ideje"]) == ido                       # a házmester: a kézi beolvasztásé
    k = sor.allit(kid, {"dontes": "auto", "dontes_ideje": ido.isoformat()}, munkas="gep")
    assert datetime.fromisoformat(k["dontes_ideje"]) == ido and k["dontes"] == "auto"   # a kimondott idő marad
    with pytest.raises(faber_sor.SorHiba, match="ISO"):
        sor.allit(kid, {"dontes_ideje": "tegnap"}, munkas="gep")


def test_atvetel_viszi_a_gepi_mezoket(sor):
    regi = [{"id": 30, "forras": "telegram", "repo": "bridge", "kivansag": "k", "allapot": "feltoltes_hiba",
             "kommandant_szava": "csináld meg", "csendes": True, "dontes": "mehet",
             "dontes_ideje": "2026-12-10T19:55:00+00:00"},
            {"id": 31, "forras": "telegram-szoban", "repo": "bridge", "kivansag": "m", "allapot": "elesitve",
             "kommandant_szava": None, "csendes": False}]
    assert sor.atvesz(regi) == 2
    k = sor.kerelem(30)
    assert (k["allapot"], k["kommandant_szava"], k["csendes"], k["dontes"]) == \
        ("feltoltes_hiba", "csináld meg", True, "mehet")
    assert datetime.fromisoformat(k["dontes_ideje"]) == datetime(2026, 12, 10, 19, 55, tzinfo=timezone.utc)
    assert (sor.kerelem(31)["kommandant_szava"], sor.kerelem(31)["csendes"]) == (None, False)


def test_sema_mezok_csak_a_hianyzo_oszlopra():
    assert "ALTER TABLE faber_sor ADD COLUMN IF NOT EXISTS kommandant_szava text" in faber_sor.SEMA_MEZOK
    assert faber_sor.SEMA_MEZOK.count("IF NOT EXISTS (SELECT 1 FROM information_schema.columns") == 2
    for nev, _ in faber_sor.UJ_OSZLOPOK:
        assert nev in faber_sor.SEMA and nev in faber_sor.IRHATO          # az új táblában is, és írható
    assert "feltoltes_hiba" in faber_sor.ALLAPOTOK and "feltoltes_hiba" not in faber_sor.NYITOTT


@pytest.mark.skipif(not DSN, reason="FABER_SOR_TESZT_DSN nélkül (eldobható Postgres)")
def test_regi_tabla_uj_oszlopai_pg():
    import psycopg
    regi_sema = faber_sor.SEMA.replace(",\n    kommandant_szava text,\n    csendes      boolean NOT NULL DEFAULT false",
                                       "")
    assert "kommandant_szava" not in regi_sema
    with psycopg.connect(DSN, autocommit=True) as k:                  # a 11-30-i tábla, az új oszlopok nélkül
        k.execute("DROP TABLE IF EXISTS faber_futas, faber_sor, bridge_kv")
        k.execute(regi_sema)
        k.execute("INSERT INTO faber_sor (repo, kivansag) VALUES ('bridge', 'régi sor')")
    faber_sor.pgtar._SEMA_KESZ.clear()
    s = faber_sor.PgSor(DSN)
    assert s.kerelem(1)["csendes"] is False and s.kerelem(1)["kommandant_szava"] is None
    kid = s.uj(forras="telegram", repo="bridge", kivansag="k", kommandant_szava="sz", csendes=True)["id"]
    assert (s.kerelem(kid)["kommandant_szava"], s.kerelem(kid)["csendes"]) == ("sz", True)
    faber_sor.pgtar._SEMA_KESZ.clear()
    assert s.kerelem(kid)["csendes"] is True                         # másodszor: idempotens, nincs hiba
