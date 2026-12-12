"""ÁTTEKINTÉS (2026-12-12, kabin_attekintes.py) — mi fut, mi van ütemezve, mi vár a Kommandantra; működő gombokkal.

Amit ezek a tesztek őriznek:
  1. az illesztők („Most fut” / „Ütemezve”): feladat, hívás, Faber-sor, feladat-ügynök, recept, Nachtschicht, Pyramid-
     vita, közös feladat — a leállító gomb CSAK ott van, ahol valódi leállító út van; ahol nincs, a tétel kimondja;
  2. a végpont (`GET /api/ui/attekintes`) a kabin sütije mögött; egy bukott forrás nem viszi el a nézetet, és kimondott;
     a „Rád vár” a `fuggo_tetelek`-ből jön, a számmal;
  3. MINDEN gomb létező kabin-útra mutat (a forrásból, nem beégetett listából: `ui_kabin.API_UTAK` + a Signal-út), és a
     „Rád vár” jóváhagyása a meglévő `/api/ui/draft/dont`-on át a meglévő döntő függvényt hívja;
  4. a két új, vékony út a meglévő függvényt hívja: a hívás törlése a `hivas` eszköz `torol`-ja (a még nem futó hívás
     törölve, a futónál újrapróba nincs), a recept kikapcsolása az `apply_schedule(…, "off")` (a recept megmarad).
"""
import asyncio
import re
from datetime import datetime, timezone

import pytest

import fuggo_tetelek as FT
import kabin_attekintes as KA
import ui_kabin as ui
from tests.test_ui_kabin import _app, _keres, db  # noqa: F401 — pytest-fixture

MOST = datetime(2025, 12, 12, 11, 0, tzinfo=timezone.utc)      # 12:00 Budapest
MOST_TS = MOST.timestamp()


def _run(c):
    return asyncio.run(c)


def _gombok(t):
    return {m["fajta"]: m for m in t["muveletek"]}


# ── 1. Az illesztők ─────────────────────────────────────────────────────────────────────────────────────────────

def test_feladat_csak_a_dolgozo_es_leallithato():
    fk = {"feladatok": [
        {"id": 1, "jel": "#F1", "cim": "kutatás", "tipus": "munka", "allapot": "dolgozik", "letrehozva": "2025-12-12T09:00",
         "forras": {"szerep": "leutnant"}, "varakozas": {"szoveg": "oldalváltozás", "kovetkezo": "2025-12-12T13:00"}},
        {"id": 2, "jel": "#F2", "cim": "ügy", "tipus": "ugy", "allapot": "dolgozik", "letrehozva": "2025-12-12T08:00"},
        {"id": 3, "jel": "#F3", "cim": "futás", "tipus": "ugynok_futas", "allapot": "dolgozik"},
        {"id": 4, "jel": "#F4", "cim": "kérdez", "tipus": "munka", "allapot": "rad_var"},
        {"id": 5, "jel": "#F5", "cim": "kész", "tipus": "munka", "allapot": "kesz"}]}
    out = KA.fokonyv_tetelek(fk)
    assert out["utemezve"] == [] and [t["azon"] for t in out["fut"]] == ["feladat:1", "feladat:2"]
    f1, f2 = out["fut"]
    assert f1["allapot"] == "vár: oldalváltozás" and f1["mikor_cimke"] == "következő ellenőrzés" and f1["gazda"] == "Leutnant"
    assert _gombok(f1)["leallit"]["body"] == {"id": 1} and _gombok(f1)["leallit"]["megerosit"]
    assert _gombok(f1)["megnyit"]["nezet"] == {"tipus": "fokonyv", "id": 1}
    assert f2["gazda"] == "Coordinator" and f2["fajta"] == "ugy"


def test_hivasok_utemezve_es_fut():
    sorok = [{"id": 7, "allapot": "jovahagyva", "kontakt": "Teszt Elek", "cel": "c", "ido": MOST_TS + 3600,
              "kovetkezo": MOST_TS + 3600, "jovahagyas": {}},
             {"id": 8, "allapot": "fut", "kontakt": "Minta Kata", "cel": "c", "ido": MOST_TS - 60, "kiadva": MOST_TS - 30,
              "jovahagyas": {}},
             {"id": 9, "allapot": "fut", "kontakt": "Más Valaki", "cel": "c", "ido": MOST_TS - 60,
              "jovahagyas": {"leallitva": MOST_TS - 5}},
             {"id": 10, "allapot": "tervezet", "kontakt": "x", "cel": "c", "ido": MOST_TS},
             {"id": 11, "allapot": "kesz", "kontakt": "x", "cel": "c", "ido": MOST_TS}]
    out = KA.hivas_tetelek(sorok, MOST_TS)
    assert [t["azon"] for t in out["utemezve"]] == ["hivas:7"]
    assert [t["azon"] for t in out["fut"]] == ["hivas:8", "hivas:9"]
    u = _gombok(out["utemezve"][0])["torol"]
    assert u["ut"] == KA.UT_HIVAS_TOROL and u["body"] == {"id": 7} and "Nem hívom fel" in u["megerosit"]
    assert "nem tudom letenni" in _gombok(out["fut"][0])["torol"]["megerosit"]
    assert out["fut"][1]["muveletek"] == [] and "újra nem hív" in out["fut"][1]["allapot"]


def test_faber_sor_nincs_leallito_ut_kimondva():
    out = KA._rendez({**KA.faber_sor_tetelek([{"id": 1, "allapot": "dolgozik", "kivansag": "javíts"},
                                              {"id": 2, "allapot": "uj", "kivansag": "sorban"},
                                              {"id": 3, "allapot": "jovahagyasra_var", "kivansag": "dönt"}]),
                      "rad_var": []})
    assert [t["azon"] for t in out["fut"]] == ["faber:1", "faber:2"]
    assert all(t["leallitas_nincs"] for t in out["fut"])
    assert all(set(_gombok(t)) == {"megnyit"} for t in out["fut"])


def test_feladat_ugynok_leallit_es_szuneteltet():
    out = KA.ugynok_tetelek([
        {"id": "ugynok:3", "nev": "Kamatfigyelő", "fut": True, "allapot": "aktiv", "modell_nev": "Claude Sonnet"},
        {"id": "ugynok:4", "nev": "Hírszemle", "fut": False, "allapot": "aktiv", "kovetkezo": "2025-12-13T06:00:00+00:00",
         "utemezes_szoveg": "minden nap 7:00"},
        {"id": "ugynok:5", "nev": "Régi", "fut": False, "allapot": "leallitva", "kovetkezo": None}])
    assert [t["azon"] for t in out["fut"]] == ["ugynok:ugynok:3"]
    assert _gombok(out["fut"][0])["leallit"]["body"] == {"id": "ugynok:3", "muvelet": "leallit"}
    u = out["utemezve"][0]
    assert u["mikor"] == "2025-12-13T06:00:00+00:00" and _gombok(u)["leallit"]["cimke"] == "Szüneteltetem"
    assert _gombok(u)["megnyit"]["nezet"] == {"tipus": "ugynok", "id": "ugynok:4"}


def test_receptek_utemezese():
    sorok = [{"name": "reggeli_brief", "description": "A reggeli gazdasági brief.", "cron_schedule": "0 7 * * *",
              "cron_model": "leutnant"},
             {"name": "agora_essze", "description": '{"gepi": 1}', "cron_schedule": "30 9 * * 1", "cron_model": "kimi"},
             {"name": "ugynok_kamatfigyelo", "description": "{}", "cron_schedule": "0 8 * * *", "cron_model": "glm5"}]
    out = KA.recept_tetelek(sorok, MOST)
    assert [t["azon"] for t in out["utemezve"]] == ["recept:reggeli_brief", "recept:agora_essze"]
    rb, ag = out["utemezve"]
    assert rb["mikor"] == "2025-12-13T06:00:00+00:00"           # holnap 7:00 Budapest
    assert rb["gazda"] == "Leutnant" and rb["reszlet"] == "A reggeli gazdasági brief."
    k = _gombok(rb)["kikapcsol"]
    assert k["ut"] == KA.UT_RECEPT_KI and k["body"] == {"nev": "reggeli_brief"} and "0 7 * * *" in k["megerosit"]
    assert ag["gazda"] == "Agora" and ag["reszlet"] == ""      # a gépi JSON-leírás nem a Kommandantnak szól


def test_nachtschicht_kovetkezo_es_fut():
    alap = dict(bekapcsolva=True, indulas=(2, 0), ablak_vege=(6, 30), eletjel=None, fut_most=False, csend_s=900)
    # délben: a mai már lefutott → holnap 2:00
    out = KA.nachtschicht_tetelek(futas={"datum": "2025-12-12"}, most=MOST, **alap)
    assert out["utemezve"][0]["mikor"] == "2025-12-13T01:00:00+00:00" and out["fut"] == []
    # hajnali 1-kor, ma még nem futott → ma 2:00
    hajnal = datetime(2025, 12, 12, 0, 0, tzinfo=timezone.utc)
    out = KA.nachtschicht_tetelek(futas={}, most=hajnal, **alap)
    assert out["utemezve"][0]["mikor"] == "2025-12-12T01:00:00+00:00"
    # fut (életjel ma, friss)
    out = KA.nachtschicht_tetelek(futas={"datum": "2025-12-12", "ido": MOST_TS - 600}, most=MOST,
                                  **{**alap, "eletjel": {"datum": "2025-12-12", "allapot": "fut", "ido": MOST_TS - 60}},
                                  ido=MOST_TS)
    assert [t["azon"] for t in out["fut"]] == ["nachtschicht:fut"] and out["fut"][0]["muveletek"] == []
    assert KA.nachtschicht_tetelek(futas={}, most=MOST, **{**alap, "bekapcsolva": False})["utemezve"] == []


def test_vita_es_kozos_feladat():
    v = KA.vita_tetelek([{"id": 5, "cim": "a", "st": {"allapot": "fut"}}, {"id": 6, "cim": "b", "st": {"allapot": "vegrehajtas"}},
                         {"id": 7, "cim": "c", "st": {"allapot": "parancsra_var"}}])
    assert [t["azon"] for t in v["fut"]] == ["vita:5", "vita:6"]
    assert _gombok(v["fut"][0])["leallit"]["ut"] == "/api/ui/vita/5/muvelet"
    assert "leallit" not in _gombok(v["fut"][1])                 # végrehajtás közben megállító út nincs
    k = KA.kozos_tetelek([{"id": 9, "cim": "x", "fajta": "fut", "allapot_szoveg": "2/3 ügynök kész"},
                          {"id": 10, "cim": "y", "fajta": "kesz"}])
    assert [t["azon"] for t in k["fut"]] == ["kozos:9"] and _gombok(k["fut"][0])["megnyit"]["nezet"]["tipus"] == "kozos"


def test_fuggo_tetel_a_nezetnek_fv_nelkul():
    t = FT.draft_fuggo([{"id": 4, "fajta": "kapu", "cim": "x", "muvelet_nev": "Levél", "kivonat": "k"}])[0]
    t.szam = 12
    n = KA.fuggo_tetel(t)
    assert n["jel"] == "R12" and n["allapot_fajta"] == "var" and n["kivonat"] == "k" and n["egy_szoval"] is True
    assert [m["fajta"] for m in n["muveletek"]] == ["jovahagy", "elvet"]
    assert all("fv" not in m and "args" not in m for m in n["muveletek"])      # a belső leíró nem megy ki


# ── 2–3. A végpont, a hibatűrés, a gombok útjai ─────────────────────────────────────────────────────────────────

def _letezo_utak() -> list[re.Pattern]:
    import signal_kuld
    utak = [u for u, _, _ in ui.API_UTAK] + [signal_kuld.UT_KABIN]
    return [re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/]+", u) + "$") for u in utak]


def _minden_gomb(adat):
    for lista in ("fut", "utemezve", "rad_var"):
        for t in adat[lista]:
            yield lista, t, t["muveletek"]


def _hamis_forrasok():
    """A valódi tiszta illesztők, rögzített nyers adattal — minden fajtából egy."""
    nyers_fk = {"feladatok": [
        {"id": 1, "jel": "#F1", "cim": "kutatás", "tipus": "munka", "allapot": "dolgozik", "letrehozva": "2025-12-12T09:00"},
        {"id": 2, "jel": "#F2", "cim": "költés", "tipus": "munka", "allapot": "rad_var",
         "kerdes": {"fajta": "koltes", "szoveg": "Elköltöttem 5 dollárt. Folytassam?", "ido": "2025-12-12T09:30"}}]}
    hivasok = [{"id": 7, "allapot": "tervezet", "kontakt": "Teszt Elek", "cel": "c", "ido": MOST_TS + 3600,
                "jovahagyas": {"javaslat": 31}, "letrejott": MOST_TS - 600},
               {"id": 8, "allapot": "jovahagyva", "kontakt": "Minta Kata", "cel": "c", "ido": MOST_TS + 7200,
                "kovetkezo": MOST_TS + 7200, "jovahagyas": {}}]
    draftok = [{"id": 31, "fajta": "kapu", "cim": "hívás"}, {"id": 32, "fajta": "calendar", "cim": "Fogorvos",
                                                             "ido": "2025-12-12T08:00"}]

    def fk_fut(k):
        return KA.fokonyv_tetelek(nyers_fk)

    def hiv_fut(k):
        return KA.hivas_tetelek(hivasok, MOST_TS)

    def recept(k):
        return KA.recept_tetelek([{"name": "reggeli_brief", "cron_schedule": "0 7 * * *", "cron_model": "kimi"}], MOST)

    def bukik(k):
        raise RuntimeError("a tár nem él")

    allapot = {}

    def hiv_fugg(k):
        t, el = FT.hivas_fuggo(hivasok, {31, 32}, MOST_TS)
        allapot["elnyelt"] = el
        return t

    def draft_fugg(k):
        return FT.draft_fuggo(draftok, allapot.get("elnyelt"))

    def fk_fugg(k):
        return FT.fokonyv_fuggo(nyers_fk)
    sajat = (("fokonyv", "Feladatok és ügyek", fk_fut), ("hivas", "Hívások", hiv_fut),
             ("receptek", "Receptek ütemezése", recept), ("ugynokok", "Feladat-ügynökök", bukik))
    fugg = (("hivas", "Hívások", hiv_fugg, 1), ("draftok", "Jóváhagyások", draft_fugg, 2),
            ("fokonyv", "Feladatok és ügyek", fk_fugg, 2))
    return sajat, fugg


def test_attekintes_egy_bukott_forrassal():
    sajat, fugg = _hamis_forrasok()
    a = _run(KA.attekintes({"get_db": lambda: None}, most=MOST, forrasok=sajat, fuggo_forrasok=fugg,
                           szamtar=FT.MemSzamTar()))
    assert a["szamok"] == {"fut": 1, "utemezve": 2, "rad_var": 3}
    assert a["nem_elerheto"] == ["Feladat-ügynökök"]
    assert [f["ok"] for f in a["forrasok"] if f["nev"] == "Feladat-ügynökök"] == [False]
    # „Rád vár”: a hívás a kapu-javaslatával egy tétel; a legrégebben váró elöl, számmal
    # (a tervezet 08:00, a feladat kérdése 09:30, a hívás-tervezet 10:50 UTC)
    assert [(t["azon"], t["jel"]) for t in a["rad_var"]] == [("action_drafts:32", "R1"), ("feladat:2", "R2"),
                                                            ("hivas_terv:7", "R3")]
    assert a["utemezve"][0]["azon"] == "hivas:8"                 # a legközelebbi elöl (ma 14:00 < holnap 7:00)


def test_minden_gomb_letezo_utra_mutat():
    sajat, fugg = _hamis_forrasok()
    a = _run(KA.attekintes({"get_db": lambda: None}, most=MOST, forrasok=sajat, fuggo_forrasok=fugg,
                           szamtar=FT.MemSzamTar()))
    # a többi forrás tételei is (minden fajta legalább egyszer)
    for tobb in (KA.ugynok_tetelek([{"id": "ugynok:3", "nev": "x", "fut": True},
                                    {"id": "ugynok:4", "nev": "y", "allapot": "aktiv", "kovetkezo": "2025-12-13T06:00"}]),
                 KA.vita_tetelek([{"id": 5, "cim": "v", "st": {"allapot": "fut"}}]),
                 KA.kozos_tetelek([{"id": 9, "cim": "k", "fajta": "fut"}]),
                 KA.faber_sor_tetelek([{"id": 1, "allapot": "dolgozik"}])):
        for lista, ts in KA._rendez(tobb).items():
            a[lista].extend(ts)
    a["rad_var"] += [KA.fuggo_tetel(t) for t in FT.faber_kartya_fuggo([{"id": 43, "var_dontesre": True, "kapu_sor": 1}])
                     + FT.draft_fuggo([{"id": 13, "fajta": "signal", "signal": {"feloldas": "tobb", "jeloltek": [
                         {"sorszam": 1, "cimke": "a"}]}}])]
    minta = _letezo_utak()
    nezetek = set()
    for lista, t, gombok in _minden_gomb(a):
        for m in gombok:
            if m["fajta"] == "megnyit":
                nezetek.add(m["nezet"]["tipus"])
                continue
            assert any(p.match(m["ut"]) for p in minta), (t["azon"], m)
            assert isinstance(m["body"], dict) and m["cimke"]
            if m["fajta"] in ("torol", "leallit", "kikapcsol"):
                assert m.get("megerosit"), (t["azon"], m)
        if lista != "rad_var" and not any(m["fajta"] in KA.LEALLITO for m in gombok):
            assert t.get("leallitas_nincs"), t["azon"]
    assert nezetek <= {"fokonyv", "ugynok", "vita", "kozos", "ful", "mittettem", "uj_ugynok", "munkapad"}


def test_vegpont_suti_mogott_es_a_rad_var_jovahagyasa_a_meglevo_uton(db, monkeypatch):
    import faber_sor
    import feladat_fokonyv
    import hivas_utemezo
    hivas_utemezo.beallit_tar(hivas_utemezo.MemHivas())
    monkeypatch.setattr(feladat_fokonyv, "kabin_lista", lambda **k: {"feladatok": [], "var": 0, "dolgozik": 0})
    monkeypatch.setattr(faber_sor, "sor", lambda: faber_sor.MemSor())
    FT.beallit_szamtar(FT.MemSzamTar())
    dontesek = []

    async def draft_dont(did, dontes):
        dontesek.append((did, dontes))
        return {"draft_id": did, "status": "approved"}
    c = db()
    c.execute("INSERT INTO action_drafts (kind, title, due_at, payload_json, status, created_at) VALUES "
              "('reminder', 'Teszt Elek születésnapja', '', '{}', 'pending', '2025-12-12T09:00:00+00:00')")
    c.commit()
    c.close()
    try:
        app, _ = _app(db, draft_dont=draft_dont)
        assert _run(_keres(app, "GET", "/api/ui/attekintes", suti=False)).status_code == 401
        r = _run(_keres(app, "GET", "/api/ui/attekintes"))
        assert r.status_code == 200
        a = r.json()
        assert set(a) >= {"fut", "utemezve", "rad_var", "szamok", "forrasok", "nem_elerheto", "szamozas"}
        t = a["rad_var"][0]
        assert t["cim"] == "Teszt Elek születésnapja" and t["jel"].startswith("R")
        jov = _gombok(t)["jovahagy"]
        r = _run(_keres(app, "POST", jov["ut"], json=jov["body"]))
        assert r.status_code == 200 and dontesek == [(1, "approve")]
    finally:
        hivas_utemezo.beallit_tar(None)
        FT.beallit_szamtar(None)


# ── 4. A két új, vékony út ──────────────────────────────────────────────────────────────────────────────────────

def test_hivas_torles_a_hivas_eszkoz_utjan(db):
    import hivas_utemezo
    t = hivas_utemezo.MemHivas()
    hivas_utemezo.beallit_tar(t)
    try:
        kid = t.uj({"kontakt": "Teszt Elek", "cel": "a receptoldal", "ido": MOST_TS + 3600})
        t.jovahagy(kid, {"forras": "teszt", "ido": MOST_TS}, MOST_TS + 3600)
        futo = t.uj({"kontakt": "Minta Kata", "cel": "x", "ido": MOST_TS})
        t.jovahagy(futo, {"forras": "teszt", "ido": MOST_TS}, MOST_TS)
        t._sorok[futo].update(allapot="fut")
        app, _ = _app(db)
        r = _run(_keres(app, "POST", KA.UT_HIVAS_TOROL, json={"id": kid}))
        assert r.status_code == 200 and t.sor(kid)["allapot"] == "torolve" and "Nem hívom fel" in r.json()["uzenet"]
        # másodszor: már nem törölhető — kimondva, 409
        r = _run(_keres(app, "POST", KA.UT_HIVAS_TOROL, json={"id": kid}))
        assert r.status_code == 409 and "már nem törölhető" in r.json()["hiba"]
        # a futó hívás: marad `fut`, de jelet kap (újrapróba nincs) — a gép nem teszi le, ezt kimondja
        r = _run(_keres(app, "POST", KA.UT_HIVAS_TOROL, json={"id": futo}))
        assert r.status_code == 200 and t.sor(futo)["allapot"] == "fut" and t.sor(futo)["jovahagyas"]["leallitva"]
        assert _run(_keres(app, "POST", KA.UT_HIVAS_TOROL, json={"id": "x"})).status_code == 400
        assert _run(_keres(app, "POST", KA.UT_HIVAS_TOROL, json={"id": kid}, suti=False)).status_code == 401
    finally:
        hivas_utemezo.beallit_tar(None)


def test_recept_kikapcsolas_az_egyetlen_utemezo_iroval(db):
    c = db()
    for nev, cron in (("reggeli_brief", "0 7 * * *"), ("ugynok_kamat", "0 8 * * *")):
        c.execute("INSERT INTO pyramid_recipes (name, prompt_template, cron_schedule, cron_enabled, enabled) "
                  "VALUES (?, 'p', ?, 1, 1)", (nev, cron))
    c.commit()
    c.close()
    app, _ = _app(db)
    r = _run(_keres(app, "POST", KA.UT_RECEPT_KI, json={"nev": "reggeli_brief"}))
    assert r.status_code == 200 and r.json()["volt"] == "0 7 * * *"
    c = db()
    sor = c.execute("SELECT cron_schedule, cron_enabled FROM pyramid_recipes WHERE name = 'reggeli_brief'").fetchone()
    c.close()
    assert sor["cron_schedule"] is None and not sor["cron_enabled"]       # a recept megvan, csak az ütemezése nincs
    assert _run(_keres(app, "POST", KA.UT_RECEPT_KI, json={"nev": "reggeli_brief"})).status_code == 409
    assert _run(_keres(app, "POST", KA.UT_RECEPT_KI, json={"nev": "ugynok_kamat"})).status_code == 400
    assert _run(_keres(app, "POST", KA.UT_RECEPT_KI, json={"nev": "nincs_ilyen"})).status_code == 404
    assert _run(_keres(app, "POST", KA.UT_RECEPT_KI, json={})).status_code == 400


def test_a_valodi_forrasok_a_teszt_db_n(db, monkeypatch):
    """A valódi olvasók: a teszt-DB-n minden forrás elolvasható, vagy kimondottan bukik — a végpont mindig válaszol."""
    import hivas_utemezo
    hivas_utemezo.beallit_tar(hivas_utemezo.MemHivas())
    FT.beallit_szamtar(FT.MemSzamTar())
    try:
        app, _ = _app(db)
        a = _run(_keres(app, "GET", "/api/ui/attekintes")).json()
        assert {f["kulcs"] for f in a["forrasok"]} >= {k for k, _, _ in KA.FORRASOK}
        assert all(f["ok"] or f["hiba"] == KA.NEM_ELERHETO for f in a["forrasok"])
    finally:
        hivas_utemezo.beallit_tar(None)
        FT.beallit_szamtar(None)


@pytest.mark.parametrize("ut", ["/api/ui/attekintes/hivas/torol", "/api/ui/attekintes/recept/kikapcsol"])
def test_az_uj_utak_a_kabin_kapuja_mogott(ut):
    fn = next(fn for u, _, fn in ui.API_UTAK if u == ut)
    assert getattr(fn, "vedett", False)
