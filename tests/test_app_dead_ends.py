"""ZSÁKUTCA-PRÓBA (2026-12-12) — a kabin Áttekintés nézetének MINDEN gombja visz valahova, és van út vissza.

A Kommandant szabálya: „minden gomb vigyen valahova, és mindig legyen út vissza; néma, szürke zsákutca nincs.” Ez a
próba a valódi `static/app/attekintes.js`-t rajzolja egy DOM-utánzaton (node, build nélkül: `tests/js/attekintes_proba.mjs`),
a valódi háttér (`kabin_attekintes.attekintes`, `fuggo_tetelek`) adatával, és minden gombot megnyom, mindegyiket friss rajzon:
  1. minden gombnak van kezelője, és a megnyomás KÖVETKEZMÉNNYEL jár: a kabin egy LÉTEZŐ útja (a `ui_kabin.API_UTAK`-ból
     és a Signal-útból, nem beégetett listából), egy LÉTEZŐ nézet (az `app.js`-ből), görgetés a szakaszhoz, vagy helyben
     nyíló megerősítés / válasz;
  2. a helyben nyíló megerősítésből és válaszból a „Mégse” visszahozza a gombsort; az „Igen” / „Küldés” a meglévő útra
     megy; a válasz „Küldés”-e üresen tiltott, szöveggel nyomható (nem zsákutca);
  3. minden sikeres lépés után a nézet frissül, és a Kommandant visszajelzést kap;
  4. az üres lista is visz valahova; hibánál a kártya kimondja a hibát, és a gombok újra nyomhatók; betöltéskor csontváz;
  5. a fejléc: az Áttekintés és a Munkapad gombja FELIRATTAL (telefonon a jel nélküli ikon összekeveredett a ☰-mal).
"""
import asyncio
import json
import os
import pathlib
import re
import shutil
import subprocess
from datetime import datetime, timezone

import pytest

import fuggo_tetelek as FT
import kabin_attekintes as KA
import ui_kabin as ui

GYOKER = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (GYOKER / "static/app/app.js").read_text(encoding="utf-8")
APP_CSS = (GYOKER / "static/app/app.css").read_text(encoding="utf-8")
MOST = datetime(2025, 12, 12, 11, 0, tzinfo=timezone.utc)
TS = MOST.timestamp()


def _bukik(k):
    raise RuntimeError("nincs tár")


def _adat(ures: bool = False) -> dict:
    """Az /api/ui/attekintes válasza a valódi háttérből, rögzített nyers adattal — minden tételfajtából."""
    fk = {"feladatok": [
        {"id": 1, "jel": "#F1", "cim": "Árajánlatok összevetése", "tipus": "munka", "allapot": "dolgozik",
         "letrehozva": "2025-12-12T09:00:00+00:00", "varakozas": {"szoveg": "oldalváltozás", "kovetkezo": "2025-12-12T12:00:00+00:00"}},
        {"id": 2, "jel": "#F2", "cim": "Piackutatás", "tipus": "munka", "allapot": "rad_var",
         "kerdes": {"fajta": "koltes", "szoveg": "Elköltöttem 5 dollárt. Folytassam?", "ido": "2025-12-12T09:30:00+00:00"}},
        {"id": 3, "jel": "#F3", "cim": "Teszt Elek ajánlata", "tipus": "munka", "allapot": "rad_var",
         "kerdes": {"fajta": "kerdes", "szoveg": "Melyik ajánlat legyen?", "ido": "2025-12-12T09:40:00+00:00"}}]}
    hivasok = [
        {"id": 7, "allapot": "tervezet", "kontakt": "Teszt Elek", "cel": "a receptoldal kérdései", "ido": TS + 3600,
         "jovahagyas": {"javaslat": 31}, "letrejott": TS - 600},
        {"id": 8, "allapot": "tervezet", "kontakt": "Minta Kata", "cel": "x", "ido": TS + 7200, "hianyzik": "a pontok",
         "jovahagyas": {}, "letrejott": TS - 500},
        {"id": 9, "allapot": "jovahagyva", "kontakt": "Példa Péter", "cel": "y", "ido": TS + 9000, "kovetkezo": TS + 9000,
         "jovahagyas": {}},
        {"id": 10, "allapot": "fut", "kontakt": "Próba Panna", "cel": "z", "ido": TS - 60, "kiadva": TS - 30,
         "jovahagyas": {}}]
    draftok = [
        {"id": 31, "fajta": "kapu", "cim": "hívás"},
        {"id": 32, "fajta": "kapu", "cim": "x", "muvelet": "send_email", "muvelet_nev": "Levél küldése",
         "cimzettek": ["Teszt Elek"], "kerdes": "Elküldjem?", "kivonat": "send_email(…)", "ok": "kifelé ható",
         "ido": "2025-12-12T08:00:00+00:00"},
        {"id": 33, "fajta": "tweet", "szoveg": "Megjelent a friss adat.", "ido": "2025-12-12T08:10:00+00:00"},
        {"id": 34, "fajta": "signal", "ido": "2025-12-12T08:20:00+00:00", "signal": {
            "cimzett_sor": "Minta Kata", "szoveg": "Szia!", "feloldas": "tobb",
            "jeloltek": [{"sorszam": 1, "cimke": "Minta Kata (…12)"}, {"sorszam": 2, "cimke": "Minta Kata (…34)"}]}},
        {"id": 35, "fajta": "calendar", "cim": "Megbeszélés", "mikor": "2025-12-15T08:00:00+00:00", "forras": "ful",
         "felvetel_id": 4, "ido": "2025-12-12T08:30:00+00:00"}]
    elnyelt = set()

    def hiv_fugg(k):
        t, e = FT.hivas_fuggo(hivasok, {d["id"] for d in draftok}, TS)
        elnyelt.update(e)
        return t
    fugg = (("hivas", "Hívások", hiv_fugg, 1),
            ("faber_kartyak", "Faber-kártyák", lambda k: FT.faber_kartya_fuggo(
                [{"id": 43, "var_dontesre": True, "kivansag": "a 403-as oldal újrapróbája", "kapu_sor": 9, "repo": "bridge",
                  "ido": "2025-12-12T07:00:00+00:00"}]), 1),
            ("draftok", "Jóváhagyások", lambda k: FT.draft_fuggo(draftok, elnyelt), 2),
            ("faber_sor", "Faber-sor", lambda k: FT.faber_sor_fuggo(
                [{"id": 50, "allapot": "inditasra_var", "kivansag": "új ötlet"}], {43}), 2),
            ("fokonyv", "Feladatok és ügyek", lambda k: FT.fokonyv_fuggo(fk), 2),
            ("vitak", "Pyramid-viták", lambda k: FT.vita_fuggo([{"id": 5, "cim": "Kamatdöntés",
                                                                 "st": {"allapot": "parancsra_var"}}]), 2))
    sajat = (
        ("fokonyv", "Feladatok és ügyek", lambda k: KA.fokonyv_tetelek(fk)),
        ("hivas", "Hívások", lambda k: KA.hivas_tetelek(hivasok, TS)),
        ("faber_sor", "Faber-sor", lambda k: KA.faber_sor_tetelek([{"id": 51, "allapot": "dolgozik", "kivansag": "javít"}])),
        ("ugynokok", "Feladat-ügynökök", lambda k: KA.ugynok_tetelek([
            {"id": "ugynok:3", "nev": "Kamatfigyelő", "fut": True, "modell_nev": "Claude Sonnet"},
            {"id": "ugynok:4", "nev": "Hírszemle", "allapot": "aktiv", "kovetkezo": "2025-12-13T06:00:00+00:00",
             "utemezes_szoveg": "minden nap 7:00"}])),
        ("receptek", "Receptek ütemezése", lambda k: KA.recept_tetelek(
            [{"name": "reggeli_brief", "cron_schedule": "0 7 * * *", "cron_model": "kimi"}], MOST)),
        ("nachtschicht", "Nachtschicht", lambda k: KA.nachtschicht_tetelek(
            bekapcsolva=True, indulas=(2, 0), ablak_vege=(6, 30), futas={"datum": "2025-12-12"}, eletjel=None,
            fut_most=True, csend_s=900, most=MOST)),
        ("vitak", "Pyramid-viták", lambda k: KA.vita_tetelek([{"id": 6, "cim": "Költségvetés", "st": {"allapot": "fut"}}])),
        ("kozos", "Közös feladatok", lambda k: KA.kozos_tetelek([{"id": 9, "cim": "Elemzés", "fajta": "fut"}])),
        ("bukik", "Receptek ütemezése (próba)", _bukik))
    if ures:
        sajat, fugg = (), ()
    return asyncio.run(KA.attekintes({"get_db": lambda: None}, most=MOST, forrasok=sajat, fuggo_forrasok=fugg,
                                     szamtar=FT.MemSzamTar()))


def _letezo_utak() -> list:
    import signal_kuld
    utak = [u for u, _, _ in ui.API_UTAK] + [signal_kuld.UT_KABIN]
    return [re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/]+", u) + "$") for u in utak]


def _nezetek() -> set:
    """A kabin nézetei az app.js-ből: amit a nézetváltás és az Áttekintés `atMegnyit`-ja ismer."""
    return set(re.findall(r"n\.tipus === '(\w+)'", APP_JS))


@pytest.fixture(scope="module")
def kattintas(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("nincs node a gépen: a kattintás-próba kimarad (a háttér tesztjei a test_kabin_attekintes.py-ban)")
    bemenet = {"adat": _adat(), "ures": _adat(ures=True), "most": TS * 1000,
               "lapok": [{"nev": "Előkészítés", "db": 2, "nezet": {"tipus": "elokeszites"}},
                         {"nev": "Javaslatok", "db": 1, "nezet": {"tipus": "munkapad"}},
                         {"nev": "Fül", "db": 0, "nezet": {"tipus": "ful"}}],
               "idok": ["2025-12-12T11:08:00+00:00", "2025-12-12T09:00:00+00:00", "2025-12-13T06:00:00+00:00",
                        "2025-12-12T11:00:20+00:00", "2025-12-12T13:30:00+00:00"]}
    # a gép időzónája NEM Budapest (a GitHub-futó UTC, itt szándékosan New York): a kabin így is budapesti időt mutat
    env = {**os.environ, "TZ": "America/New_York"}
    r = subprocess.run([node, str(GYOKER / "tests/js/attekintes_proba.mjs"), str(tmp_path_factory.mktemp("at"))],
                       input=json.dumps(bemenet), capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout), bemenet


def test_minden_gombnak_kovetkezmenye_van(kattintas):
    ki, bemenet = kattintas
    e = ki["eredmenyek"]
    assert len(e) >= 40                                          # minden tételfajta gombja benne van
    zsakutca = [x for x in e if x["eredmeny"] == "SEMMI" or not x["kezelo"]]
    assert zsakutca == []
    assert all(not x["tiltva"] for x in e)                        # betöltve nincs szürke gomb


def test_az_utak_es_a_nezetek_leteznek(kattintas):
    ki, _ = kattintas
    utak, nezetek = _letezo_utak(), _nezetek()
    for x in ki["eredmenyek"] + ki["uresek"]:
        if x.get("api"):
            assert x["api"]["method"] == "POST" and any(p.match(x["api"]["ut"]) for p in utak), x
        if x["eredmeny"] == "megnyit":
            assert x["nezet"]["tipus"] in nezetek, x
    # a nézetek valóban sokfélék: a kártyák a saját ablakukra visznek
    tipusok = {x["nezet"]["tipus"] for x in ki["eredmenyek"] if x["eredmeny"] == "megnyit"}
    assert tipusok >= {"fokonyv", "ugynok", "vita", "kozos", "ful", "elokeszites", "munkapad"}


def test_siker_utan_frissul_es_visszajelez(kattintas):
    ki, _ = kattintas
    api = [x for x in ki["eredmenyek"] if x.get("api")]
    assert len(api) >= 20
    assert all(x["frissit"] >= 1 for x in api)
    assert all(x.get("ertesit", 1) >= 1 for x in api if x["eredmeny"] == "api")


def test_helyben_nyilo_megerosites_es_valasz_megse_vel(kattintas):
    ki, _ = kattintas
    helyben = [x for x in ki["eredmenyek"] if x["eredmeny"] == "helyben"]
    fajtak = {x["fajta"] for x in helyben}
    assert {"torol", "leallit", "kikapcsol", "valasz", "jovahagy"} <= fajtak          # a jovahagy: az X-poszt
    for x in helyben:
        assert x["megse_vissza"], x                                # a „Mégse” visszahozza a gombsort
        assert x["api"] and x["frissit"] >= 1, x                   # az „Igen” / „Küldés” a meglévő útra megy
        assert x["igen_cimke"] and not x["igen_cimke"].lower().endswith(("ás", "és")), x   # igével: „Igen, leállítom”
        if x["ta"]:
            assert x["kuld_tiltva_elotte"] and not x["kuld_tiltva_utana"]
            assert x["api"]["body"]["szoveg"] == "igen, folytasd"
    # a romboló lépés (törlés, leállítás, kikapcsolás) közvetlenül soha nem megy ki: előbb helyben kérdez
    assert not [x for x in ki["eredmenyek"] if x["fajta"] in ("torol", "leallit", "kikapcsol") and x["eredmeny"] == "api"]


def test_a_rad_var_dontesei_a_meglevo_utakon(kattintas):
    ki, _ = kattintas
    hivott = {(x["api"]["ut"], json.dumps(x["api"]["body"], sort_keys=True)) for x in ki["eredmenyek"] if x.get("api")}
    elvart = [("/api/ui/draft/dont", {"id": 31, "dontes": "approve"}),           # a hívás tervezete: a kapu-javaslat
              ("/api/ui/attekintes/hivas/torol", {"id": 7}),
              ("/api/ui/draft/dont", {"id": 32, "dontes": "approve"}), ("/api/ui/draft/dont", {"id": 32, "dontes": "reject"}),
              ("/api/ui/signal/dont", {"id": 34, "dontes": "approve", "jelolt": 2}),
              ("/api/ui/faber/dont", {"id": 43, "dontes": "mehet"}), ("/api/ui/faber/dont", {"id": 43, "dontes": "megse"}),
              ("/api/ui/fokonyv/valasz", {"id": 2, "szoveg": "igen"})]
    assert {(u, json.dumps(b, sort_keys=True)) for u, b in elvart} <= hivott


def test_ures_lista_is_visz_valahova(kattintas):
    ki, _ = kattintas
    u = ki["uresek"]
    celok = {x["nezet"]["tipus"] for x in u if x["eredmeny"] == "megnyit"}
    assert celok >= {"mittettem", "ugynok", "uj_ugynok"}
    assert all(x["eredmeny"] != "SEMMI" for x in u)


def test_hiba_csontvaz_szamok_idok(kattintas):
    ki, bemenet = kattintas
    assert ki["hiba"] == {"lathato": True, "szoveg": "már döntöttél", "ujra_nyomhato": True}
    assert ki["csontvaz"]["szakasz"] == 3 and ki["csontvaz"]["nyomhato"] == 0 and ki["csontvaz"]["kartya"] == 6
    assert ki["szamok"] == bemenet["adat"]["szamok"] and ki["szamok"]["rad_var"] >= 8
    # budapesti idő a gép időzónájától függetlenül (11:00 UTC = 12:00 Budapest; 13:30 UTC = 14:30; 06:00 UTC másnap = 7:00)
    assert ki["idok"] == ["8 perc múlva", "2 órája", "holnap 7:00", "most", "ma 14:30"]
    # a bukott forrás látszik, és van gombja (Újra → frissítés)
    assert bemenet["adat"]["nem_elerheto"] == ["Receptek ütemezése (próba)"]
    assert any(x["eredmeny"] == "frissit" and x["cimke"] == "Újra" for x in ki["eredmenyek"])
    assert any(x["eredmeny"] == "gorget" and x["cel"] == "at-rad_var" for x in ki["eredmenyek"])


def test_fejlec_felirattal_es_bekotve():
    """A munkapad gombja felirattal (nem a jel nélküli ikon), az Áttekintés gombja a fejlécben; a fájl fehérlistán."""
    assert "'ikon-gomb jelveny csak-szuk'" not in APP_JS
    assert re.search(r"class: 'fej-pill csak-szuk'.*?'Munkapad'\)", APP_JS, re.S)
    assert re.search(r"class: 'fej-pill at-pill'.*?'Áttekintés'\)", APP_JS, re.S)
    assert ".fej-pill.csak-szuk { display: inline-flex !important; }" in APP_CSS
    assert "from './attekintes.js'" in APP_JS and "attekintes.js" in ui.FAJLOK


def test_az_attekintes_szine_csak_tokenbol():
    """A kabin házi szabálya (a többi blokk őrei szerint): szín csak `var(--…)` tokenből — a CSS-blokkban és a nézet
    JS-ében is; az új érme-színek a skin token-blokkjában (`:root`) élnek."""
    blokk = APP_CSS[APP_CSS.index("/* ── ÁTTEKINTÉS (2026-12-12"):]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", blokk)
    js = (GYOKER / "static/app/attekintes.js").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", js)
    gyoker = APP_CSS[APP_CSS.index(":root {"):APP_CSS.index("@media (prefers-color-scheme: light)")]
    assert "--erme-faber:" in gyoker and "--erme-feladat:" in gyoker
    # az időt mindig Budapest szerint formázza (a böngésző időzónájától függetlenül)
    assert "timeZone: ZONA" in js and "const ZONA = 'Europe/Budapest'" in js
    assert "LAP_NEZET.push('attekintes')" in APP_JS
