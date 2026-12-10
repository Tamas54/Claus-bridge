"""KÖRÚT (12-10, Faber #38, HOPSZ 2c657f1b23ff3f68): több állomásos út rögzített napokkal, EGY `utazas`-hívásban.

A hiba: az utazó ügynök ablakában a Kommandant egy öt állomásos körutat kért („4 nap X, 1 nap Y, 2 nap Z, 3 nap W,
végül V — repjegy és szállás”). Az `utazas` csak egy célra tudott keresni, így az ügynök városonként külön hívott: a
futás `utazas`-kerete (első kör: 12 hívás) elfogyott, egy állomás ára ellenőrizetlen maradt, két szállodára „nem kaptam
árat”, kabin-link nem készült — a HOPSZ ebből adat-hiányt jelzett. A HOPSZ-kérelem ráadásul az ügynök RÉGI
alapfeladatát írta „A feladat:”-ként, nem a futást indító utasítást.

A tesztek kitalált dátumokkal és szállásnevekkel futnak (hálózat nélkül: a repülő és a szállás-keresés hamis)."""
from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pytest

import utazas as U
from tests.test_hopsz import _Forras, _kerelmek, _valasz, bridge  # noqa: F401 — pytest-fixture (bridge)

SZAKASZOK = "Mirissa:4, Tissamaharama:1, Kandy:2, Sigiriya:3, Colombo"
KORUT = {"muvelet": "korut", "hova": "CMB", "oda": "2027-02-10", "vissza": "2027-02-22", "felnott": 2,
         "szakaszok": SZAKASZOK}


@pytest.fixture
def memtar(monkeypatch):
    """A mentett út-keresések memóriában (DSN nélkül), a kabin-link fix címmel."""
    import pgtar
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(U, "_UT_MEM", [])
    monkeypatch.setattr(U, "FUTASOK", {})
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.pelda.hu/")


def _jarat(honnan="BUD", hova="CMB", ar=300_000, erkezik="16:20+1", legi="Emirates"):
    return {"ar_fo_huf": ar, "indul": "22:20", "erkezik": erkezik, "honnan": honnan, "hova": hova, "atszallas": 1,
            "via": ["DXB"], "menetido": "13 óra 30 perc", "legitarsasag": legi}


def _jelolt(nev, ar, szint, allapot="foglalhato", ert=9.0, db=400):
    e = {"allapot": allapot}
    if allapot == "foglalhato":
        e.update(booking_ar_huf=ar, booking=f"https://www.booking.com/hotel/lk/{nev.lower()}.hu.html",
                 lemondas="Ingyenes lemondás")
    return {"nev": nev, "trivago_id": f"100-{nev}", "hostel": False, "ertekeles": ert, "ertekelesek_szama": db,
            "csillag": None, "fekves": "0,5 km", "kep": None, "trivago_ar_huf": ar, "trivago_elado": "Agoda",
            "trivago_feltetelek": [], "trivago_link": f"https://www.trivago.hu/{nev}", "szint": szint,
            "booking_ellenorzes": e}


def _hamisok(monkeypatch, *, erkezik="16:20+1", ures_hely=None, piac_arak=None):
    """Hamis repülő és szállás-kereső; a hívások listája vissza (a teszt ezt nézi)."""
    hivas = {"repulo": [], "szallasok": []}

    async def repulo(honnan, hova, oda, vissza="", felnott=1):
        hivas["repulo"].append((honnan, hova, oda, vissza, felnott))
        j = _jarat(str(honnan).split(",")[0], hova, erkezik=erkezik)
        return {"legolcsobb": j, "repterenkent": [{"honnan": j["honnan"], "forras": "https://gf/" + hova, "jaratok": [j]}]}

    async def szallasok(hely, ci, co, felnott, min_e, max_ar, ell, szintek=False):
        assert szintek                                   # árszintenként, a Bookingon ellenőrizve
        hivas["szallasok"].append((hely, ci, co, felnott))
        if hely == ures_hely:
            return {"szintek": {}, "hiba": "a Trivago nem adott jól értékelt szállást"}
        return {"szintek": {
            # a legolcsóbb nem foglalható (a szállodaoldalon nem volt ár) → nem ezt ajánljuk
            "takarékos": [_jelolt(f"{hely}Olcso", 9_000, "takarékos", "hiba"), _jelolt(f"{hely}Jo", 14_000, "takarékos")],
            "közép": [_jelolt(f"{hely}Kozep", 30_000, "közép")],
            "kényelmes": [_jelolt(f"{hely}Luxus", 90_000, "kényelmes", ert=9.4)]},
            "kiesett_nem_foglalhato": [f"{hely}Telt"]}

    async def csecsemo(u):
        return None

    async def arbitrazs(nev, ci, co, felnott=2, piacok=None, trivago_id=None, utazok=None):
        hivas.setdefault("piac", []).append((nev, ci, co, tuple(piacok or ()), trivago_id))
        return (piac_arak or {}).get(nev) or {}
    monkeypatch.setattr(U, "arbitrazs_szallas", arbitrazs)

    async def vonat(h, c, n, fo):                        # a földi út (Kombo): a Srí Lanka-i útvonalakat nem ismeri
        hivas.setdefault("vonat", []).append((h, c, n, fo))
        return {"hiba": "a Kombo nem ismeri az útvonalat"}
    monkeypatch.setattr(U, "vonat", vonat)

    async def komp(h, c, n, fo=1, utan="", elott=""):  # 12-11: a komp (Ferryhopper) — Srí Lankán nincs
        hivas.setdefault("komp", []).append((h, c, n, fo, utan, elott))
        return {"muvelet": "komp", "honnan": h, "hova": c, "nap": n, "hiba": "a Ferryhopper nem ismer kompot"}
    monkeypatch.setattr(U, "komp", komp)

    async def programok(hely, tol, ig="", felnott=2, db=3):     # 12-11: állomásonként a programok
        hivas.setdefault("programok", []).append((hely, tol, ig, felnott))
        return {"programok": [], "kereses": U.programok_link(hely, tol, ig, felnott), "hiba": f"{hely}: nincs program"}
    monkeypatch.setattr(U, "programok", programok)
    monkeypatch.setattr(U, "repulo", repulo)
    monkeypatch.setattr(U, "szallasok", szallasok)
    monkeypatch.setattr(U, "csecsemo_dijak", csecsemo)
    return hivas


# ══ 1. A HIBA, ÚJRAJÁTSZVA ═════════════════════════════════════════════════

def test_hopsz_38_a_varosonkenti_kereses_valasza_adat_hiany():
    """A futás jelentésének mondatai (a szállásnevek kitaláltak) — a HOPSZ ebből tett kérelmet."""
    import hopsz as H
    valasz = ("### Feltevések és igazolt hiányok\n"
              "- **Az első állomás: az ár nincs a Bookingon ellenőrizve.** A Booking-ellenőrző eszköz kerete "
              "(12 hívás) elfogyott.\n"
              "- **Nem kaptam árat** a Folyóparti Lakhoz és a Hegyi Kilátóhoz: a Bookingon nem volt ár.\n"
              "- **Nincs kabinlink.** A több városból álló útvonalhoz nem az egyben számoló útkeresőt futtattam, "
              "hanem városonként kerestem, ezért kattintható kártyás nézet nem készült.")
    lel = H.kimenet_itelet(valasz, "öt állomásos körút, repjegy és szállás", "a(z) „Utazó ügynök” feladat-ügynök",
                           vedett=True)
    assert lel is not None and lel.hibatipus == "adat_hiany"
    assert lel.hiba.startswith("a válasza szerint egy kért adatot nem kapott meg, vagy nem tudott kiszámolni")


# ══ 2. A JAVÍTÁS: EGY HÍVÁS ════════════════════════════════════════════════

def test_korut_egy_hivasban_repulo_allomasonkent_szallas_vegosszeg_es_kabin(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch)
    v = json.loads(asyncio.run(U.vegrehajt(dict(KORUT))))
    # EGY oda-vissza repülő-keresés, állomásonként EGY szállás-keresés — nem 12+ külön eszközhívás
    assert hivas["repulo"] == [("BUD", "CMB", "2027-02-10", "2027-02-22", 2)]
    # a járat másnap érkezik („+1”): az első éjszaka 02-11, az utolsó (éjszaka nélküli) állomás a maradékot kapja
    assert [(h, ci, co) for h, ci, co, _ in hivas["szallasok"]] == [
        ("Mirissa", "2027-02-11", "2027-02-15"), ("Tissamaharama", "2027-02-15", "2027-02-16"),
        ("Kandy", "2027-02-16", "2027-02-18"), ("Sigiriya", "2027-02-18", "2027-02-21"),
        ("Colombo", "2027-02-21", "2027-02-22")]
    assert "nappal később érkezik" in v["megjegyzesek"][0]
    assert [a["ej"] for a in v["allomasok"]] == [4, 1, 2, 3, 1]
    # állomásonként a Bookingon ellenőrzött legjobb ár/érték az ajánlott — a nem foglalható olcsó nem
    for a in v["allomasok"]:
        aj = a["ajanlott"]
        assert aj["booking_foglalhato"] and aj["szallas"] == a["hely"] + "Jo" and aj["link"].startswith("https://")
        assert set(a["szintek"]) == {"takarékos", "közép", "kényelmes"} and a["kiesett_nem_foglalhato"]
    assert v["repulo"]["ar_osszes_huf"] == 600_000 and v["repulo"]["indul"] == "22:20"
    assert v["szallas_osszesen_huf"] == 5 * 14_000 and v["osszesen_huf"] == 600_000 + 70_000 and v["teljes"]
    assert v["szintenkent_osszesen"]["közép"] == {"osszesen_huf": 600_000 + 5 * 30_000, "teljes": True}
    # amit nem áraz, kimondja — állomáspáronként
    assert "földi út: CMB repülőtér → Mirissa" in v["nincs_benne"] and "földi út: Sigiriya → Colombo" in v["nincs_benne"]
    assert "földi út: Colombo → CMB repülőtér" in v["nincs_benne"] and v["hianyok"] == []
    # megmarad, és a kabin kártyás nézetére visz
    assert v["kabin_link"] == "https://bridge.pelda.hu/app/?nezet=utazas&ut=1" and "KABIN" in v["megjegyzes"]
    sor = U.ut_lista()[0]
    assert sor["hely"] == "Mirissa → Tissamaharama → Kandy → Sigiriya → Colombo" and sor["legolcsobb_huf"] == 670_000
    assert sor["repulo"]["oda"] == "2027-02-10" and sor["honnan"] == "BUD"
    assert U.ut_egy(1)["allomasok"] == v["allomasok"]


def test_korut_megadott_elso_ejszakaval_a_repulo_es_a_szallas_egyutt_indul(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch, erkezik="06:10")
    v = json.loads(asyncio.run(U.vegrehajt({**KORUT, "szallas_tol": "2027-02-11"})))
    assert hivas["szallasok"][0][1:3] == ("2027-02-11", "2027-02-15") and "megjegyzesek" not in v


def test_korut_nyitott_pofa_ket_egyiranyu_jegy_haza_oda_ahonnan_indult(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch, erkezik="16:20")
    v = json.loads(asyncio.run(U.vegrehajt({**KORUT, "honnan": "VIE", "vissza_honnan": "HRI",
                                            "szakaszok": "Kandy:3, Mirissa"})))
    assert hivas["repulo"] == [("VIE", "CMB", "2027-02-10", "", 2), ("HRI", "VIE", "2027-02-22", "", 2)]
    rep = v["repulo"]
    assert rep["nyitott"] and rep["vissza_honnan"] == "HRI" and rep["ar_osszes_huf"] == 2 * 600_000
    assert rep["vissza_foglalas"] and "földi út: Mirissa → HRI repülőtér" in v["nincs_benne"]


def test_korut_ures_allomas_es_ellenorizetlen_ar_kimondva(monkeypatch, memtar):
    _hamisok(monkeypatch, erkezik="16:20", ures_hely="Kandy")
    v = json.loads(asyncio.run(U.vegrehajt(dict(KORUT))))
    kandy = next(a for a in v["allomasok"] if a["hely"] == "Kandy")
    assert "ajanlott" not in kandy and "Trivago" in kandy["hiba"]
    assert not v["teljes"] and any(h.startswith("Szállás, Kandy") for h in v["hianyok"])
    assert v["szallas_osszesen_huf"] == 4 * 14_000
    # csak ellenőrizetlen jelölt: a Trivago ára megy, kimondva
    a = U.korut_allomas({"hely": "X", "checkin": "2027-02-10", "checkout": "2027-02-12", "ej": 2},
                        {"szintek": {"közép": [_jelolt("Y", 20_000, "közép", "nincs_a_bookingon")]}})
    assert a["ajanlott"]["ar_huf"] == 20_000 and not a["ajanlott"]["booking_foglalhato"]
    assert "Trivago" in a["ajanlott"]["hol"] and "sem volt ellenőrizhető" in a["figyelem"]


def test_korut_hianyzo_vagy_hibas_parameter_halozat_nelkul_kimondva(monkeypatch):
    def tilos(*a, **k):
        raise AssertionError("hibás bemenetnél nem mehet hálózatra")
    monkeypatch.setattr(U, "repulo", tilos)
    monkeypatch.setattr(U, "szallasok", tilos)
    for a in ({"muvelet": "korut", "hova": "CMB", "oda": "2027-02-10"},                     # nincs szakasz
              {**KORUT, "vissza": ""},                                                       # nyitott állomás, vissza nélkül
              {**KORUT, "vissza": "2027-02-15"},                                             # nem fér bele
              {**KORUT, "szakaszok": "Kandy, Colombo", "vissza": "2027-02-15"},              # két nyitott
              {**KORUT, "hova": "Colombo"}):                                                 # nem IATA
        assert "error" in json.loads(asyncio.run(U.vegrehajt(a))), a


# ══ 3. A TISZTA RÉSZEK ═════════════════════════════════════════════════════

@pytest.mark.parametrize("bemenet,vart", [
    ("Mirissa:4, Kandy:2, Colombo", [("Mirissa", 4), ("Kandy", 2), ("Colombo", None)]),
    ("Firenze 3 éj; Siena: 2 → Pisa", [("Firenze", 3), ("Siena", 2), ("Pisa", None)]),
    ("Palma de Mallorca:5", [("Palma de Mallorca", 5)]),
])
def test_korut_allomasok_alakjai(bemenet, vart):
    assert U.korut_allomasok(bemenet) == vart


@pytest.mark.parametrize("rossz", ["", "Kandy, Colombo", "Kandy:0", "Kandy:99", ",".join(f"V{i}:1" for i in range(9))])
def test_korut_allomasok_hibas_bemenet(rossz):
    with pytest.raises(ValueError):
        U.korut_allomasok(rossz)


def test_korut_beosztas_maradek_fedezetlen_ej_es_vissza_nelkul():
    a = U.korut_allomasok("A:2, B:3")
    b = U.korut_beosztas(a, "2027-03-01", "2027-03-07")
    assert [(x["checkin"], x["checkout"]) for x in b["allomasok"]] == [("2027-03-01", "2027-03-03"),
                                                                        ("2027-03-03", "2027-03-06")]
    assert b["fedezetlen_ej"] == 1                       # az utolsó éjszakára nincs szállás (pl. éjszakai visszaút)
    assert U.korut_beosztas(a, "2027-03-01")["vege"] == "2027-03-06"
    n = U.korut_beosztas(U.korut_allomasok("A:2, B"), "2027-03-01", "2027-03-07")
    assert n["allomasok"][1]["ej"] == 4 and n["fedezetlen_ej"] == 0
    with pytest.raises(ValueError):
        U.korut_beosztas(U.korut_allomasok("A:5, B"), "2027-03-01", "2027-03-06")


def test_masnap_erkezes_de_a_szakaszok_csak_az_indulas_napjatol_fernek_be(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch)
    v = json.loads(asyncio.run(U.vegrehajt({**KORUT, "szakaszok": "Mirissa:6, Kandy:6"})))
    assert hivas["szallasok"][0][1] == "2027-02-10" and "érkezés előtti éjszaka" in v["megjegyzesek"][0]


# ══ 4. BEKÖTÉS: LEÍRÁS, SZABÁLY, MCP, FELDWEBEL, KABIN, ÚTVÁLASZTÁS ═════════

def test_a_korut_a_leirasban_a_szabalyban_es_az_mcp_n():
    import inspect
    import feladat_ugynok as F
    import server
    d = U.UTAZAS_DEF["function"]
    assert "korut" in d["parameters"]["properties"]["muvelet"]["enum"] and "muvelet=korut" in d["description"]
    assert {"szakaszok", "vissza_honnan", "szallas_tol"} <= set(d["parameters"]["properties"])
    assert "EGY hívás" in d["description"] and "nem városonkénti" in d["description"]
    assert "`utazas` korut" in F.SZABALYOK and "korut" in F.UTAZAS_UGYNOK_MUVELETEK and "KÖRÚTNÁL" in F.UTAZAS_FELADAT
    assert {"szakaszok", "vissza_honnan", "szallas_tol"} <= set(inspect.signature(server.utazas).parameters)


def test_az_mcp_a_korut_parametereit_tovabbadja(monkeypatch):
    import api_kapu
    import server
    monkeypatch.setattr(api_kapu, "mcp_zarva", lambda: True)
    monkeypatch.setattr(U, "FUTASOK", {})
    kapott = {}

    async def hamis(args):
        kapott.update(args)
        return json.dumps({"muvelet": "korut"})
    monkeypatch.setattr(U, "vegrehajt", hamis)
    asyncio.run(server.utazas(muvelet="korut", hova="CMB", oda="2027-02-10", vissza="2027-02-22", felnott=2,
                              szakaszok=SZAKASZOK, vissza_honnan="HRI", szallas_tol="2027-02-11"))
    assert kapott == {**KORUT, "vissza_honnan": "HRI", "szallas_tol": "2027-02-11", "_forras": "MCP"}


def test_a_feldwebel_korut_kerese_utazo_ugynokot_indit_a_korut_nevevel(get_db, monkeypatch):
    import feladat_ugynok as F
    monkeypatch.setattr(F, "hatterben", lambda rid, **kw: {"indult": True})
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.pelda.hu")
    out = F.utazas_ugynok_indit(dict(KORUT), get_db=get_db, ki="feldwebel", kerdes="körút, repjegy és szállás")
    assert out["ok"] and out["ugynok"]["nev"] == "Utazás – Mirissa → Colombo (febr. 10.)"
    assert "a körút 3–6 perc" in out["uzenet"] and '"szakaszok"' in out["ugynok"]["feladat"]
    assert U.korut_cel("hibás:0") == "körút" and U.korut_cel("Kandy:2") == "Kandy"


@pytest.mark.parametrize("uzenet", ["Körút Toszkánában: 3 éj Firenze, 2 Siena, végül Pisa",
                                    "Február 10–22 megyünk ketten. Először 4 nap Mirissa aztán 2 nap Kandy, végül "
                                    "Colombo. Repjegy és szállás"])
def test_a_korut_kerese_eloltolti_az_utazas_kategoriat(uzenet):
    from feldwebel import eszkoz_ut
    norm = "".join(c for c in unicodedata.normalize("NFKD", uzenet.lower()) if not unicodedata.combining(c))
    assert re.search(eszkoz_ut.KATEGORIAK["web_melyebb"]["minta"], norm)


def test_a_kabin_a_korutat_kartyakon_mutatja():
    js = (Path(__file__).parent.parent / "static" / "app" / "utazas.js").read_text(encoding="utf-8")
    assert "if (r?.muvelet === 'korut') { korutRajzol(r); return; }" in js
    assert "function korutRajzol(r)" in js and "r.nincs_benne" in js and "r.hianyok" in js
    assert "rep.vissza_foglalas" in js and "rep.vissza_honnan || r.hova" in js


def test_a_kabin_modulja_szintaktikailag_ep():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("nincs node a gépen: a JS-szintaxis-próba kimarad (a Python-oldal teljes)")
    js = (Path(__file__).parent.parent / "static" / "app" / "utazas.js").read_text(encoding="utf-8")
    r = subprocess.run([node, "--input-type=module", "--check"], input=js, text=True, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr


# ══ 5. A HOPSZ-KÉRELEM A FUTÁST INDÍTÓ UTASÍTÁST ÍRJA ══════════════════════

def test_utasitasos_futas_hopsz_kerelme_az_utasitast_irja_feladatnak(bridge, monkeypatch):
    import feladat_ugynok as F
    import hopsz as H
    import llm_kapu
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-korut")
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    monkeypatch.setattr(H, "_eljaras_ajanlas", lambda feladat: None)     # a beépített útmutató itt nem számít
    c = bridge()
    try:
        out = F.letrehoz(c, nev="Utazó ügynök", feladat="Két fő útja egy francia kisvárosba, repülő és szállás.",
                         utemezes="", egyszeri=True)
        c.commit()
    finally:
        c.close()
    rid = out["ugynok"]["rid"]
    sor = [_valasz(json.dumps({"jelzes": True, "osszegzes": "részben",
                               "eredmeny": "Nem kaptam árat a Hegyi Kilátóhoz: a Bookingon nem volt ár."},
                              ensure_ascii=False))]

    async def kapu(payload, *, purpose="", **kw):
        return sor.pop(0), None, []

    async def tg(s):
        pass
    asyncio.run(F.futas(rid, trigger="kabin", get_db=bridge, forras=_Forras, chat=kapu, telegram=tg,
                        most=datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc), utasitas=True, kuldo="a Kommandant",
                        bemenet="Körút: 4 éj Mirissa, 2 Kandy, végül Colombo. Repjegy és szállás"))
    [kk] = _kerelmek(bridge)
    assert "A feladat: Körút: 4 éj Mirissa, 2 Kandy, végül Colombo." in kk["szoveg"]


# ══ 12-10 ESTE: A SZÁLLÁS ÁRA TÖBB ORSZÁG PIACÁN (a Kommandant: „VPN-próbán keresztül más országokból is”) ══════════

def _piacok(*arak):
    """Kitalált arbitrázs-válasz: [(piac, ár, eladó)] → az `arbitrazs_szallas` alakja (ár szerint rendezve)."""
    sorok = sorted(({"piac": p, "legolcsobb": {"ar_huf": ar, "elado": el, "link": f"https://t.example/{p}",
                                               "feltetelek": ["Ingyenes lemondás"]}} for p, ar, el in arak),
                   key=lambda x: x["legolcsobb"]["ar_huf"])
    return {"piacok": sorok}


def test_korut_szallas_tobb_orszag_piacan_az_olcsobb_piac_ara_a_vegosszegben(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch, piac_arak={
        "MirissaJo": _piacok(("HU", 14_500, "Agoda"), ("TR", 11_000, "Trip.com"), ("US", 9_000, "Expedia")),
        "KandyJo": _piacok(("HU", 15_000, "Agoda")),                     # nincs olcsóbb piac: marad a Booking-ár
        "ColomboLuxus": _piacok(("IN", 70_000, "Agoda"))})
    v = json.loads(asyncio.run(U.vegrehajt(dict(KORUT))))
    # állomásonként minden ajánlott és szint-legjobb EGYSZER, a 10 piacon, a jelölt Trivago-azonosítójával
    piac = hivas["piac"]
    assert len(piac) == len({(n, ci) for n, ci, *_ in piac}) == 5 * 3
    assert all(p[3] == U.ALAP_SZALLAS_PIACOK for p in piac) and ("MirissaJo", "2027-02-11", "2027-02-15",
                                                                 U.ALAP_SZALLAS_PIACOK, "100-MirissaJo") in piac
    m = v["allomasok"][0]["ajanlott"]
    # az amerikai ár adó nélküli lehet: az adóval mutatott legolcsóbb (török) számít
    assert (m["ar_huf"], m["piac"], m["eredeti_ar_huf"], m["piac_megtakaritas_huf"]) == (11_000, "TR", 14_000, 3_000)
    assert m["hol"] == "Trip.com — TR piac (Trivago)" and m["link"] == "https://t.example/TR"
    assert m["eredeti_link"].startswith("https://www.booking.com/") and m["ej_ar_huf"] == 2_750
    assert [x["piac"] for x in m["piac_arak"]] == ["US", "TR", "HU"]
    k = v["allomasok"][2]["ajanlott"]
    assert k["ar_huf"] == 14_000 and "piac" not in k and k["piac_arak"] == [{"piac": "HU", "ar_huf": 15_000}]
    c = v["allomasok"][4]["szintek"]["kényelmes"]
    assert (c["ar_huf"], c["piac"]) == (70_000, "IN")
    # a végösszeg a piaci árral; a megtakarítás kimondva; a szint-összesítő is a piaci árat viszi
    assert v["szallas_osszesen_huf"] == 4 * 14_000 + 11_000 and v["piac_megtakaritas_huf"] == 3_000
    assert v["szintenkent_osszesen"]["kényelmes"]["osszesen_huf"] == 600_000 + 4 * 90_000 + 70_000
    assert "ország piacán" in v["megjegyzes"]


def test_korut_piaci_ar_csoportnal_nem_es_a_piac_hibaja_nem_viszi_el(monkeypatch, memtar):
    hivas = _hamisok(monkeypatch)
    u = U.utazok_norm(12, szobak=4)
    allomasok = [{"hely": "X", "checkin": "2027-02-11", "checkout": "2027-02-12", "ej": 1,
                  "ajanlott": {"szallas": "XJo", "ar_huf": 10_000}, "szintek": {}}]
    assert asyncio.run(U.korut_piacok(allomasok, u)) == allomasok and "piac" not in hivas

    async def rossz(*a, **k):
        raise RuntimeError("trivago lehalt")
    monkeypatch.setattr(U, "arbitrazs_szallas", rossz)
    ki = asyncio.run(U.korut_piacok(allomasok, U.utazok_norm(2)))
    assert ki[0]["ajanlott"] == {"szallas": "XJo", "ar_huf": 10_000}

