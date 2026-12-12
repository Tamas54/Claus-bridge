"""FÜGGŐ TÉTELEK (2026-12-12, fuggo_tetelek.py) — „ami a Kommandant döntésére vár”: egy gyűjtő, egy számozás, egy út.

Amit ezek a tesztek őriznek:
  1. a forrásonkénti illesztők (tervezet, hívás, Faber-kártya, Faber-sor, feladat-kérdés, Pyramid-vita): a tétel
     fajtája, a forrás (tár + azonosító), és a döntés leírója a MEGLÉVŐ útra mutat (`ut` a kabinnak, `fv` a Pythonnak);
  2. a hívás-tervezet kapu-javaslata a hívás tételébe olvad (nem áll kétszer); a kártyás Faber-kérelem a kártyán dől el;
  3. a SZÁMOZÁS stabil (ugyanaz a tétel ugyanazt a számot kapja), globális és SOHA nem osztódik újra (a régi „R5” nem
     mutathat egy újabb döntésre); az új döntési kör (a Faber új kártyája, a feladat új kérdése) új számot kap;
  4. egy forrás bukása (kivétel, időtúllépés) nem viszi el a többit, és kimondott; a számtár bukása sem;
  5. a döntés (`dont`) friss gyűjtésből a tétel saját leíróján át a meglévő függvényt hívja; a régi számra nem hat;
     több jelöltnél jelölt kell; ahol nincs döntő út, kimondja — a Faber-kártyánál szándékosan nincs (alkotmány).
Élő Postgres: `FUGGO_TESZT_DSN` (eldobható) — a `PgSzamTar` stabil és nem oszt újra.
"""
import asyncio
import os
import time

import pytest

import fuggo_tetelek as FT

MOST = 1_765_540_800.0          # 2025-12-12 12:00 UTC — rögzített „most” mindkét oldalon


def _run(c):
    return asyncio.run(c)


# ── 1. Az illesztők ─────────────────────────────────────────────────────────────────────────────────────────────

DRAFTOK = [
    {"id": 11, "fajta": "kapu", "cim": "x", "muvelet": "send_email", "muvelet_nev": "Levél küldése",
     "cimzettek": ["Teszt Elek"], "kerdes": "Elküldjem a levelet Teszt Eleknek?", "ok": "kifelé ható",
     "kivonat": "send_email(to=…)", "hatter": False, "ido": "2025-12-12T10:00:00+00:00"},
    {"id": 12, "fajta": "tweet", "cim": "t", "szoveg": "Megjelent a friss adat.", "ido": "2025-12-12T10:05:00+00:00",
     "par": True},
    {"id": 13, "fajta": "signal", "cim": "s", "ido": "2025-12-12T10:06:00+00:00",
     "signal": {"cimzett_sor": "Minta Kata", "szoveg": "Szia!", "feloldas": "tobb", "ugynok": "Leutnant",
                "jeloltek": [{"sorszam": 1, "cimke": "Minta Kata (…12)"}, {"sorszam": 2, "cimke": "Minta Kata (…34)"}]}},
    {"id": 14, "fajta": "calendar", "cim": "Fogorvos", "mikor": "2025-12-15T08:00:00+00:00", "reszlet": "levélből",
     "forras": "ügynök Kamatfigyelő", "ido": "2025-12-12T10:07:00+00:00"},
    {"id": 15, "fajta": "signal", "cim": "s", "ido": "2025-12-12T10:08:00+00:00",
     "signal": {"cimzett_sor": "Ismeretlen", "szoveg": "x", "feloldas": "nincs"}},
]


def test_tervezetek_a_munkapad_utjan():
    t = {x.forras_id: x for x in FT.draft_fuggo(DRAFTOK, chatek={11: "42"})}
    k = t["11"]
    assert (k.fajta, k.forras, k.chat) == ("level", "action_drafts", "42")
    assert k.jovahagy["ut"] == FT.UT_DRAFT and k.jovahagy["body"] == {"id": 11, "dontes": "approve"}
    assert k.jovahagy["fv"] == "draft_dont" and k.jovahagy["args"] == {"id": 11, "dontes": "approve"}
    assert k.elutasit["body"]["dontes"] == "reject" and k.egy_szoval
    assert "Teszt Elek" in k.reszlet and k.extra["kivonat"].startswith("send_email")
    # X-poszt: nyilvános, megerősítéssel, egy szóval nem dönthető
    tw = t["12"]
    assert tw.nyilvanos and not tw.egy_szoval and "Kiposztoljam" in tw.jovahagy["megerosit"]
    assert "párja" in tw.jovahagy["megerosit"]
    # több jelölt: jóváhagyás csak választással, a jelölt a body-ban
    sg = t["13"]
    assert sg.jovahagy is None and [v["body"]["jelolt"] for v in sg.valasztasok] == [1, 2]
    assert all(v["ut"] == FT.UT_SIGNAL and v["fv"] == "signal_dont" for v in sg.valasztasok)
    assert sg.elutasit["ut"] == FT.UT_SIGNAL and not sg.egy_szoval and sg.gazda == "Leutnant"
    # naptár: az időpont a tervezeté, a gazda a feladat-ügynök
    nt = t["14"]
    assert (nt.fajta, nt.mikor, nt.gazda) == ("naptar", "2025-12-15T08:00:00+00:00", "Kamatfigyelő")
    # címzett nélküli Signal: jóváhagyás nincs, elutasítás van
    assert t["15"].jovahagy is None and t["15"].elutasit is not None


def test_a_hivas_tervezet_kapu_javaslata_a_hivasba_olvad():
    sorok = [
        {"id": 7, "allapot": "tervezet", "kontakt": "Teszt Elek", "cel": "a receptoldal kérdései", "ido": MOST + 3600,
         "jovahagyas": {"javaslat": 31}, "letrejott": MOST - 60},
        {"id": 8, "allapot": "tervezet", "kontakt": "Minta Kata", "cel": "x", "ido": MOST + 7200,
         "hianyzik": "a pontok", "jovahagyas": {}, "letrejott": MOST - 30},
        {"id": 9, "allapot": "jovahagyva", "kontakt": "Valaki", "cel": "y", "ido": MOST + 9000, "jovahagyas": {}},
    ]
    tetelek, elnyelt = FT.hivas_fuggo(sorok, {31, 99}, MOST)
    assert elnyelt == {31} and [t.forras_id for t in tetelek] == ["7", "8"]
    h7, h8 = tetelek
    assert h7.jovahagy["body"] == {"id": 31, "dontes": "approve"} and h7.jovahagy["fv"] == "draft_dont"
    assert h7.elutasit["ut"] == FT.UT_HIVAS_TOROL and h7.elutasit["fv"] == "hivas_torol" and h7.elutasit["megerosit"]
    assert h7.kulcs == "hivas_terv:7:31"
    # hiányos tervezet: jóváhagyás nincs, Claus ablaka
    assert h8.jovahagy is None and "Hiányzik" in h8.reszlet
    assert any(m["fajta"] == "megnyit" and m["nezet"]["id"] == "feldwebel" for m in h8.egyeb)
    # a beolvadt javaslat a tervezetek közül kimarad
    assert [t.forras_id for t in FT.draft_fuggo([{"id": 31, "fajta": "kapu", "cim": "h"}, {"id": 99, "fajta": "kapu",
                                                                                         "cim": "m"}], elnyelt)] == ["99"]


def test_faber_kartya_es_sor():
    kartyak = [{"id": 43, "var_dontesre": True, "kivansag": "a 403-as oldal", "kapu_sor": 900, "ido": "2025-12-12T09:00",
                "repo": "bridge"},
               {"id": 44, "var_dontesre": False, "kivansag": "kész", "kapu_sor": 901}]
    k = FT.faber_kartya_fuggo(kartyak)
    assert [x.forras_id for x in k] == ["43"] and k[0].kulcs == "faber_kapu:43:900"
    assert k[0].jovahagy["body"] == {"id": 43, "dontes": "mehet"} and k[0].elutasit["body"]["dontes"] == "megse"
    # a Faber jóváhagyási útja alkotmányos: a kabin gombja a meglévő útra megy, Python-oldali döntő út nincs
    assert "fv" not in k[0].jovahagy and "fv" not in k[0].elutasit and not k[0].egy_szoval
    assert k[0].extra["repo"] == "bridge"
    sor = [{"id": 43, "allapot": "jovahagyasra_var", "kivansag": "a 403-as oldal"},
           {"id": 50, "allapot": "inditasra_var", "kivansag": "új ötlet"},
           {"id": 51, "allapot": "dolgozik", "kivansag": "fut"}]
    s = FT.faber_sor_fuggo(sor, {43})
    assert [x.forras_id for x in s] == ["50"]                  # a kártyás 43-as a kártyán dől el; a dolgozó nem vár
    assert s[0].jovahagy is None and s[0].elutasit is None and s[0].egyeb[0]["nezet"]["id"] == "faber"


def _fk(fid, kerdes_fajta, tipus="munka", allapot="rad_var", szerep="feldwebel"):
    return {"id": fid, "jel": f"#F{fid}", "cim": f"feladat {fid}", "tipus": tipus, "allapot": allapot,
            "allapot_nev": "rád vár", "kerdes": {"fajta": kerdes_fajta, "szoveg": "Folytassam?", "ido": "2025-12-12T09:30"},
            "forras": {"szerep": szerep}, "frissitve": "2025-12-12T09:30"}


def test_feladat_kerdesek():
    fk = {"feladatok": [_fk(1, "koltes"), _fk(2, "hiba"), _fk(3, "kerdes"), _fk(4, "koltes", tipus="ugy"),
                        _fk(5, "koltes", tipus="ugynok_futas"), _fk(6, "koltes", allapot="dolgozik")]}
    t = {x.forras_id: x for x in FT.fokonyv_fuggo(fk)}
    assert set(t) == {"1", "2", "3", "4"}
    assert t["1"].jovahagy["body"] == {"id": 1, "szoveg": "igen"} and t["1"].elutasit["body"]["szoveg"] == "nem"
    assert t["1"].jovahagy["fv"] == "fokonyv_valasz" and t["1"].egy_szoval
    assert t["2"].elutasit["fv"] == "fokonyv_leallit" and "újra" in t["2"].jovahagy["cimke"]
    assert t["2"].elutasit["megerosit"]                                       # romboló: helyben kérdez
    # a költés-bejelentkezésre a „nem” leállít — ezt a gomb kimondja, és külön „Leállítás” nem kell mellé
    assert t["1"].elutasit["cimke"] == "Nem, leállítom" and not any(m["fajta"] == "leallit" for m in t["1"].egyeb)
    # nyitott kérdésnél a leállítás külön gomb (megerősítéssel)
    assert any(m["fajta"] == "leallit" and m["megerosit"] for m in t["3"].egyeb)
    assert t["3"].jovahagy is None and any(m["fajta"] == "valasz" and m["fo"] for m in t["3"].egyeb)
    assert t["4"].jovahagy is None and t["4"].gazda == "Coordinator" and t["4"].fajta == "ugy"
    assert t["1"].kulcs == "feladat:1:2025-12-12T09:30"
    # az új kérdés új kulcs (új szám)
    uj = dict(_fk(1, "koltes"), kerdes={"fajta": "koltes", "szoveg": "Még egyszer?", "ido": "2025-12-12T11:00"})
    assert FT.fokonyv_fuggo({"feladatok": [uj]})[0].kulcs != t["1"].kulcs


def test_pyramid_vita():
    v = FT.vita_fuggo([{"id": 5, "cim": "Kamatdöntés", "st": {"allapot": "parancsra_var", "kor": 3}},
                       {"id": 6, "cim": "fut", "st": {"allapot": "fut"}}, {"id": 7, "cim": "régi", "st": None}])
    assert [x.forras_id for x in v] == ["5"] and v[0].jovahagy is None
    assert v[0].egyeb[0]["nezet"] == {"tipus": "vita", "id": 5}


def test_szam_ertelmezes():
    assert [FT.szam_ertelmez(x) for x in ("R12", "r12", "#R12", 12, "12", "R0", "x", None)] == [12, 12, 12, 12, 12,
                                                                                               None, None, None]


# ── 3–4. Számozás és hibatűrés (hamis forrásokkal, a valódi gyűjtővel) ───────────────────────────────────────────

def _tetel(kulcs, ido, fid="1"):
    return FT.FuggoTetel(kulcs=kulcs, fajta="kapu", fajta_nev="jóváhagyás", forras="action_drafts", forras_id=fid,
                         cim=kulcs, letrehozva=ido,
                         jovahagy=FT.muvelet("jovahagy", "Jóváhagyom", ut=FT.UT_DRAFT, fv="draft_dont",
                                             body={"id": int(fid), "dontes": "approve"}),
                         elutasit=FT.muvelet("elvet", "Elutasítom", ut=FT.UT_DRAFT, fv="draft_dont",
                                             body={"id": int(fid), "dontes": "reject"}))


def _forrasok(allapot: dict):
    def a(k):
        if allapot.get("hiba"):
            raise RuntimeError("a tár nem él")
        return list(allapot["a"])

    def b(k):
        return list(allapot["b"])
    return (("a", "A-forrás", a, 1), ("b", "B-forrás", b, 2))


def test_a_szam_stabil_es_soha_nem_osztodik_ujra():
    tar = FT.MemSzamTar()
    allapot = {"a": [_tetel("action_drafts:1", "2025-12-12T09:00", "1"), _tetel("action_drafts:2", "2025-12-12T08:00", "2")],
               "b": []}
    g1 = _run(FT.gyujt(lambda: None, forrasok=_forrasok(allapot), tar=tar))
    # a régebbi kapja a kisebbet, a lista a legrégebben váróval kezdődik
    assert [(t.kulcs, t.jel) for t in g1] == [("action_drafts:2", "R1"), ("action_drafts:1", "R2")]
    g2 = _run(FT.gyujt(lambda: None, forrasok=_forrasok(allapot), tar=tar))
    assert [t.jel for t in g2] == ["R1", "R2"]                       # ugyanaz a tétel, ugyanaz a szám
    allapot["a"] = [allapot["a"][0]]                                   # a 2-es eldőlt
    allapot["b"] = [_tetel("action_drafts:3", "2025-12-12T07:00", "3")]
    g3 = _run(FT.gyujt(lambda: None, forrasok=_forrasok(allapot), tar=tar))
    # az új tétel régebbi időbélyeggel is ÚJ számot kap — az R1 soha nem kerül másikhoz
    assert {t.kulcs: t.jel for t in g3} == {"action_drafts:1": "R2", "action_drafts:3": "R3"}
    assert g3.szammal("R1") is None and g3.szammal("r3").kulcs == "action_drafts:3"
    assert g3.szamozas == "memoria"


def test_egy_bukott_forras_nem_viszi_el_a_tobbit():
    allapot = {"a": [], "b": [_tetel("action_drafts:9", "2025-12-12T09:00", "9")], "hiba": True}
    g = _run(FT.gyujt(lambda: None, forrasok=_forrasok(allapot), tar=FT.MemSzamTar()))
    assert [t.kulcs for t in g] == ["action_drafts:9"]
    assert g.forrasok == [{"kulcs": "a", "nev": "A-forrás", "ok": False, "hiba": FT.NEM_ELERHETO, "ok_nev": "RuntimeError"},
                          {"kulcs": "b", "nev": "B-forrás", "ok": True}]


def test_idotullepes_is_kimondott():
    def lassu(k):
        time.sleep(0.5)
        return [_tetel("action_drafts:1", "2025-12-12T09:00")]
    g = _run(FT.gyujt(lambda: None, forrasok=(("l", "Lassú", lassu, 1), ("g", "Gyors", lambda k: [], 2)),
                      tar=FT.MemSzamTar(), idokorlat=0.05))
    assert list(g) == [] and [f["ok"] for f in g.forrasok] == [False, True] and g.forrasok[0]["ok_nev"] == "TimeoutError"


def test_a_szamtar_bukasa_szam_nelkul_mutat():
    class Rossz:
        tartos = True

        def szamok(self, kulcsok):
            raise ConnectionError("nincs PG")
    allapot = {"a": [_tetel("action_drafts:1", "2025-12-12T09:00")], "b": []}
    g = _run(FT.gyujt(lambda: None, forrasok=_forrasok(allapot), tar=Rossz()))
    assert g.szamozas == "nem elérhető" and g[0].szam is None and g[0].jel == "" and not g[0].kifele()["jel"]


def test_a_valodi_forrasok_memoria_tarral(get_db, monkeypatch):
    """A valódi forrás-olvasók: a teszt-DB-ben nincs `discussions` tábla → a Pyramid-forrás kimondottan bukik, a többi
    (tervezet, hívás, Faber, főkönyv) él; a naptár-tervezet tétellé lesz."""
    import hivas_utemezo
    import ui_kabin
    monkeypatch.setattr(ui_kabin, "_DEPS", {"get_db": get_db, "bot_token": lambda: "1:x"})
    hivas_utemezo.beallit_tar(hivas_utemezo.MemHivas())
    c = get_db()
    c.execute("INSERT INTO action_drafts (kind, title, due_at, payload_json, status, created_at) VALUES "
              "('calendar', 'Fogorvos', '2025-12-15T08:00:00+00:00', '{}', 'pending', '2025-12-12T09:00:00+00:00')")
    c.commit()
    c.close()
    try:
        g = _run(FT.gyujt({"get_db": get_db, "bot_token": lambda: "1:x"}, tar=FT.MemSzamTar()))
    finally:
        hivas_utemezo.beallit_tar(None)
    nevek = {f["kulcs"]: f["ok"] for f in g.forrasok}
    assert nevek["vitak"] is False and nevek["draftok"] and nevek["hivas"] and nevek["faber_kartyak"]
    assert [(t.fajta, t.cim, t.jel) for t in g] == [("naptar", "Fogorvos", "R1")]


# ── 5. A döntés ─────────────────────────────────────────────────────────────────────────────────────────────────

def _gyujtes(*tetelek):
    tar = FT.MemSzamTar()
    g = FT.Gyujtes(tetelek)
    for t, (k, sz) in zip(g, tar.szamok([t.kulcs for t in tetelek]).items()):
        t.szam = sz
    return g


def test_dont_a_meglevo_draft_uton():
    hivasok = []

    async def draft_dont(did, dontes):
        hivasok.append((did, dontes))
        return {"draft_id": did, "status": "approved"}
    g = _gyujtes(_tetel("action_drafts:4", "2025-12-12T09:00", "4"))
    out = _run(FT.dont("R1", "approve", {"get_db": None, "draft_dont": draft_dont}, gyujtes=g))
    assert out["ok"] and hivasok == [(4, "approve")] and out["tetel"]["jel"] == "R1"
    out = _run(FT.dont(1, "reject", {"get_db": None, "draft_dont": draft_dont}, gyujtes=g))
    assert out["ok"] and hivasok[-1] == (4, "reject")
    # a régi / ismeretlen szám semmire nem hat
    out = _run(FT.dont("R7", "approve", {"get_db": None, "draft_dont": draft_dont}, gyujtes=g))
    assert "már nem vár" in out["hiba"] and len(hivasok) == 2
    assert "hiba" in _run(FT.dont("R1", "igen", {"get_db": None, "draft_dont": draft_dont}, gyujtes=g))
    # a draft_dont hibája a hívóhoz jut
    async def rossz(did, dontes):
        return {"error": "már döntöttél"}
    assert _run(FT.dont("R1", "approve", {"get_db": None, "draft_dont": rossz}, gyujtes=g))["hiba"] == "már döntöttél"


def test_dont_hivas_faber_feladat_signal(monkeypatch):
    import feladat_fokonyv
    import signal_kuld
    nyom = []

    async def torol(kid, get_db):
        nyom.append(("hivas_torol", kid))
        return {"ok": True, "uzenet": f"Töröltem: #{kid}"}, 200

    async def valasz(fid, szoveg):
        nyom.append(("valasz", fid, szoveg))
        return {"ok": True, "uzenet": "Megkaptam"}

    async def sig(get_db, did, dontes, *, jelolt=None, ki="kabin"):
        nyom.append(("signal", did, dontes, jelolt))
        return {"ok": True, "uzenet": "Elküldve"}
    monkeypatch.setattr(FT, "hivas_torol", torol)
    monkeypatch.setattr(feladat_fokonyv, "kabin_valasz", valasz)
    monkeypatch.setattr(signal_kuld, "dont", sig)
    hivas, _ = FT.hivas_fuggo([{"id": 7, "allapot": "tervezet", "kontakt": "Teszt Elek", "cel": "c", "ido": MOST + 60,
                                "jovahagyas": {"javaslat": 3}}], {3}, MOST)
    g = _gyujtes(*hivas, *FT.faber_kartya_fuggo([{"id": 43, "var_dontesre": True, "kapu_sor": 1}]),
                 *FT.fokonyv_fuggo({"feladatok": [_fk(2, "koltes")]}), *FT.draft_fuggo([DRAFTOK[2]]),
                 *FT.vita_fuggo([{"id": 5, "cim": "v", "st": {"allapot": "var_ra"}}]))
    d = {"get_db": None, "draft_dont": None}
    assert _run(FT.dont("R1", "reject", d, gyujtes=g))["ok"] and nyom[-1] == ("hivas_torol", 7)
    # a Faber [Mehet] a kártyán dől el (alkotmányos, védett út): a számos döntés nem nyúl hozzá, és kimondja
    out = _run(FT.dont("R2", "approve", d, gyujtes=g))
    assert "Faber-kártya a saját gombján" in out["hiba"] and nyom[-1] == ("hivas_torol", 7)
    assert _run(FT.dont("R3", "reject", d, gyujtes=g))["ok"] and nyom[-1] == ("valasz", 2, "nem")
    # több jelölt: jelölt nélkül visszakérdez a nevekkel, jelölttel küld
    out = _run(FT.dont("R4", "approve", d, gyujtes=g))
    assert "melyik" in out["hiba"] and "…34" in out["hiba"] and nyom[-1][0] != "signal"
    assert _run(FT.dont("R4", "approve", d, gyujtes=g, jelolt=2))["ok"] and nyom[-1] == ("signal", 13, "approve", 2)
    # a vitánál nincs egy-szavas döntő út: kimondja
    assert "innen nem megy" in _run(FT.dont("R5", "approve", d, gyujtes=g))["hiba"]


# ── Élő Postgres (eldobható) ────────────────────────────────────────────────────────────────────────────────────

DSN = os.environ.get("FUGGO_TESZT_DSN", "")


@pytest.mark.skipif(not DSN, reason="FUGGO_TESZT_DSN nincs (eldobható PG) — a memória-tár ágát a fenti tesztek fedik")
def test_pg_szamtar_stabil_es_nem_oszt_ujra():
    import pgtar
    t = FT.PgSzamTar(DSN)
    elotag = f"teszt:{time.time()}:"
    a = t.szamok([elotag + "a", elotag + "b"])
    b = t.szamok([elotag + "b", elotag + "a", elotag + "c"])
    assert a[elotag + "a"] == b[elotag + "a"] and a[elotag + "b"] == b[elotag + "b"]
    assert b[elotag + "c"] > max(a.values())
    with pgtar.kapcsolat(DSN) as k:
        k.execute("DELETE FROM fuggo_szam WHERE kulcs LIKE %s", [elotag + "%"])
