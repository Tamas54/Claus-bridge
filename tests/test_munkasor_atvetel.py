"""A MUNKASOR ÁTVÉTELI PRÓBÁJA (web-Claus #3382, 2. hullám) — munkasor_bekotes.py, hálózat nélkül, hamis kapuval.

A próba (az ukáz szavaival):
  * egy feladatot a bontó öt részre vág;
  * öt munkás párhuzamosan dolgozik (a hamis kapu méri az egyidejű hívásokat);
  * az ellenőr a kész részeket visszadobja vagy elfogadja;
  * egy szándékosan elrontott rész két kudarc után zárolódik és JELEZ (a jelzés a főkönyvi feladatba fut);
  * a „kész” csak igazolással megy át (ellenőrös kártyán a munkás kész-e átnézés; a kész-kapu befecskendezhető);
  * a lejárt foglalást a diszpécser visszaveszi;
  * két egyidejű foglaló közül csak egy nyer;
  * a javítás után a tábla végigér, és az eredménye a főkönyvi feladat jegyzetébe kerül (egy ügy = egy gazda).
Mellette: árnyék mód (nem fut modell), a futás és az éjszaka kerete (megállás, nem hiba), protokollsértés, a tábla
kemény határa a munkás eszközén, a Faber HTTP-útjai.
"""
import asyncio
import json
import re
import threading
import time
from types import SimpleNamespace

import pytest

import feladat_fokonyv as FF
import feladat_ugynok
import munkasor as ms
import munkasor_bekotes as MB
import nyom

SONNET = feladat_ugynok.modell_azonosito("sonnet")


class Forras:
    """A feladat-ügynök forrásának felülete (a test_feladat_fokonyv mintája) — a munkás itt nem hív kutató eszközt."""

    def tudasbazis_elerheto(self):
        return False

    async def kulso_definiciok(self):
        return []

    async def feldwebel_eszkoz(self, nev, args, modell):
        return json.dumps({"forras": nev, "valasz": "adat"})


def valasz(tartalom=None, eszkoz=None, usd=0.01):
    msg = {"role": "assistant", "content": tartalom or ""}
    if eszkoz:
        nev, args = eszkoz
        msg["tool_calls"] = [{"id": f"t{time.monotonic_ns()}", "type": "function",
                              "function": {"name": nev, "arguments": json.dumps(args, ensure_ascii=False)}}]
    return {"model": SONNET, "koltes_usd": usd,
            "choices": [{"finish_reason": "tool_calls" if eszkoz else "stop", "message": msg}]}


BONTAS = {"fanout": True, "rationale": "öt független rész", "tasks": [
    {"title": "OTP díjai", "body": "hirdetményből", "assignee": "kutato", "parents": []},
    {"title": "Erste díjai", "body": "hirdetményből", "assignee": "kutato", "parents": []},
    {"title": "K&H díjai", "body": "hirdetményből", "assignee": "kutato", "parents": []},
    {"title": "MBH díjai", "body": "hirdetményből", "assignee": "nemletezo-szerep", "parents": []},
    {"title": "ROSSZ rész: Gránit díjai", "body": "szándékosan hiányos", "assignee": "elemzo", "parents": []},
]}


class Kapu:
    """Hamis `llm_kapu.chat`: a cél (`feladat/munkasor/<tábla>/<kártya>/<mi>`) és a beszélgetés állapota dönt.
    A megvalósító első köre a `munkasor kesz`-t hívja; az ellenőr elfogad, a ROSSZ részt visszadobja (amíg
    `rossz_javitva` hamis); a második körben szöveggel zár. Méri az egyidejű hívásokat."""

    def __init__(self):
        self.hivasok, self.aktiv, self.max_aktiv = [], 0, 0
        self.rossz_javitva = False
        self.protokollsertes = False
        self.usd = 0.01

    async def __call__(self, payload, *, purpose="", modell=None, **kw):
        self.hivasok.append({"purpose": purpose, "modell": modell})
        self.aktiv += 1
        self.max_aktiv = max(self.max_aktiv, self.aktiv)
        try:
            await asyncio.sleep(0.05)
            return self._dont(payload, purpose), None, []
        finally:
            self.aktiv -= 1

    def _dont(self, payload, purpose):
        if purpose.endswith("/bont"):
            return valasz(json.dumps(BONTAS, ensure_ascii=False))
        if purpose.endswith("/pontosit"):
            return valasz(json.dumps({"title": "Pontos cím", "body": "**Goal** x"}, ensure_ascii=False))
        uz = payload["messages"]
        if uz[-1].get("role") == "tool" or self.protokollsertes:
            return valasz("Lezártam a kártyát.", usd=self.usd)
        lap = next(m["content"] for m in uz if m["role"] == "user")
        fej = lap.splitlines()[0]
        if "ELLENŐR MÓD" in lap:
            if "ROSSZ" in fej and not self.rossz_javitva:
                return valasz(eszkoz=("munkasor", {"muvelet": "valtoztatas",
                                                   "ok": "Hiányzik a hivatalos forrás (hirdetmény száma)."}),
                              usd=self.usd)
            return valasz(eszkoz=("munkasor", {"muvelet": "kesz", "osszegzes": "Megfelel: forrás, szám, dátum."}),
                          usd=self.usd)
        if "Raj" in fej or "Végső" in fej or "összeg" in fej.lower() or "osszegzo" in lap.split("A SZEREPED:")[1][:20]:
            return valasz(eszkoz=("munkasor", {"muvelet": "kesz", "osszegzes": "Összesítve a négy bank díja.",
                                               "eredmeny": "# Számlavezetési díjak\n| bank | díj |"}), usd=self.usd)
        return valasz(eszkoz=("munkasor", {"muvelet": "kesz", "osszegzes": "Díj: 1290 Ft/hó (hirdetmény 2026-11).",
                                           "metaadat": {"forrasok": ["https://bank.hu/hirdetmeny.pdf"]}}),
                      usd=self.usd)


import os
from test_munkasor import _tarak, uj_tar   # noqa: E402 — ugyanaz a két tár: memória és (DSN mellett) eldobható PG


@pytest.fixture(params=list(_tarak()))
def mb(request, get_db, monkeypatch):
    for v, e in (("MUNKASOR_MOD", "el"), ("MUNKASOR_PARHUZAMOS", "5"), ("MUNKASOR_EJ_USD", "50"),
                 ("MUNKASOR_EJ_PERC", "600"), ("MUNKASOR_FUTAS_USD", "0.5"), ("MUNKASOR_FUTAS_S", "120")):
        monkeypatch.setenv(v, e)
    monkeypatch.delenv("MUNKASOR_KUDARC_HATAR", raising=False)
    monkeypatch.setattr(nyom, "nyomtar", lambda nt=nyom.MemNyomtar(): nt)
    tar = uj_tar(request.param)
    kapu = Kapu()
    elozo_mb, elozo_ff = dict(MB._DEPS), dict(FF._DEPS)
    MB.beallit(get_db=get_db, forras=lambda: Forras(), chat=kapu, tar=tar)
    fk = FF.MemFokonyv()
    FF.beallit(get_db=get_db, tar=fk, kv=None)
    jelzesek = []
    ms.jelzes_horog_hozzaad("teszt", lambda f, d: jelzesek.append((f, d)))
    MB._KERET_JELZETT.clear()
    yield SimpleNamespace(tar=tar, kapu=kapu, fk=fk, jelzesek=jelzesek, get_db=get_db)
    ms.jelzes_horog_torol("teszt")
    ms.tar_beallit(None)
    ms.kesz_kapuk_beallit(None)
    MB._DEPS.clear()
    MB._DEPS.update(elozo_mb)
    FF._DEPS.clear()
    FF._DEPS.update(elozo_ff)
    MB._FUTO.clear()
    MB._FOGLALAS.clear()
    MB._TICK.update(t=None, ujra=False)


def run(c):
    return asyncio.run(c)


async def kor_es_var(n=1):
    for _ in range(n):
        await MB.egy_kor()
        await MB.var_munkasok()


def fajtak(kid):
    return [e["fajta"] for e in ms.esemenyek(kid)]


def feladat(fk, **kw):
    f, _ = fk.uj(FF.Feladat(kulcs=f"teszt-{time.monotonic_ns()}", cim="Bankváltás: díjak összevetése",
                            cel="Hasonlítsd össze öt bank számlavezetési díját.", feltetel="öt díj forrással",
                            allapot="dolgozik", varakozas={"fajta": "idopont", "ido": time.time() + 7200,
                                                          "kovetkezo": time.time() + 7200}, **kw))
    return f


# ── A NAGY PRÓBA ──────────────────────────────────────────────────────────────

def test_atveteli_proba(mb):
    f = feladat(mb.fk)
    h = MB.Hatokor(ki=f"#F{f.id}", fokonyv_id=f.id)
    out = MB.vegrehajt("tabla", {"cim": "Bankdíjak", "cel": f.cel, "bont": True}, h)
    assert out["ok"] and len(out["kartyak"]) == 1, out
    tid, gyoker = out["tabla"], out["kartyak"][0]
    assert ms.tabla(tid)["fokonyv_id"] == f.id

    async def proba():
        await kor_es_var()               # bontás → 5 gyerek → 5 munkás párhuzamosan → ellenőrök → visszadobás…
        for _ in range(6):               # a láncreakció (a munkás vége új kört rúg) kifut
            await kor_es_var()
    run(proba())

    # 1. a bontó öt részre vágott; az ismeretlen szerep az alapszerephez került
    gyerekek = sorted(ms.szulok(gyoker))
    assert len(gyerekek) == 5
    k = {x: ms.kartya(x) for x in gyerekek}
    assert all(x["ellenor"] == "ellenor" for x in k.values())
    megvalositok = [ms.futasok(x)[0]["szerep"] for x in gyerekek]          # az átnézés az ellenőrhöz rendeli
    assert sorted(megvalositok) == ["elemzo", "kutato", "kutato", "kutato", "kutato"]
    assert any(c["purpose"].endswith("/bont") for c in mb.kapu.hivasok)
    # 2. öt munkás párhuzamosan
    assert mb.kapu.max_aktiv == 5, mb.kapu.max_aktiv
    # minden hívás Claude (kötött modell) és személyes célon
    assert all(c["modell"] == SONNET and c["purpose"].startswith("feladat/munkasor/") for c in mb.kapu.hivasok)
    # 3. az ellenőr a négy jót elfogadta, a rosszat visszadobta
    rossz = next(x for x in gyerekek if "ROSSZ" in k[x]["cim"])
    jok = [x for x in gyerekek if x != rossz]
    assert all(ms.kartya(x)["status"] == "done" for x in jok)
    for x in jok:
        kimenetek = [r["kimenet"] for r in ms.futasok(x)]
        assert kimenetek == ["review_requested", "completed"]      # a kész csak az ellenőr futásával
    # 4. a rossz rész két visszadobás után zárolva, és jelzett
    r = ms.kartya(rossz)
    assert r["status"] == "blocked" and r["consecutive_failures"] == 2
    assert [x["kimenet"] for x in ms.futasok(rossz)] == ["review_requested", "changes_requested",
                                                          "review_requested", "changes_requested"]
    assert "gave_up" in fajtak(rossz)
    assert [d["kartya_id"] for fj, d in mb.jelzesek if fj == "zarolva"] == [rossz]
    # a jelzés a gazdához, a főkönyvi feladathoz ment (nem a Kommandanthoz)
    ff = mb.fk.olvas(f.id)
    assert any("zárolva" in b["szoveg"] and b.get("rendszer") for b in ff.bejovo)
    assert any(e["fajta"] == "munkasor" for e in ff.lepesek)
    # a gyökér vár: egy rész nincs kész
    assert ms.kartya(gyoker)["status"] == "todo" and ms.tabla(tid)["status"] == "nyitott"

    # 5. a feladat rendezi: felold, a munkás javít, az ellenőr elfogad → a gyökér (összegző) zár → a tábla kész
    mb.kapu.rossz_javitva = True
    res = MB.vegrehajt("felold", {"kartya": rossz}, h)
    assert res["ok"] and ms.kartya(rossz)["consecutive_failures"] == 0
    run(kor_es_var(4))
    assert ms.kartya(rossz)["status"] == "done"
    assert ms.kartya(gyoker)["status"] == "done"
    assert ms.tabla(tid)["status"] == "kesz"
    ff = mb.fk.olvas(f.id)
    assert "# Számlavezetési díjak" in ff.jegyzet
    assert ff.varakozas is None                          # a várt esemény megtörtént: a feladat folytatja
    assert any("elkészült" in b["szoveg"] for b in ff.bejovo)


def test_lejart_foglalast_a_diszpecser_visszaveszi(mb, monkeypatch):
    tb = ms.tabla_letrehoz("Faber-tábla")["id"]
    a = ms.letrehoz(tb, "kódmunka", szerep="faber")
    k = ms.felvesz(munkas="faber:felho:1", szerepek=["faber"])
    assert k["id"] == a
    most = ms._most()
    monkeypatch.setattr(ms, "_most", lambda: k["claim_expires"] + 5)
    e = run(MB.egy_kor())
    monkeypatch.setattr(ms, "_most", lambda: most)
    assert e.visszavetel.visszavett == [a]
    x = ms.kartya(a)
    assert x["status"] == "ready" and x["consecutive_failures"] == 1 and "reclaimed" in fajtak(a)
    assert not any(c["purpose"].startswith("feladat/munkasor/") for c in mb.kapu.hivasok)   # a faber nem a Bridge-é


def test_ket_egyideju_foglalo_kozul_egy_nyer(mb):
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "egyetlen kártya", szerep="faber")

    async def ket_foglalo():
        return await asyncio.gather(*(asyncio.to_thread(ms.felvesz, munkas=f"w{i}", szerepek=["faber"])
                                      for i in range(2)))
    eredm = run(ket_foglalo())
    assert sorted(x is not None for x in eredm) == [False, True]
    assert len(ms.futasok(a)) == 1


# ── keret, árnyék, protokoll, határ ───────────────────────────────────────────

def test_arnyek_modban_nem_fut_modell(mb, monkeypatch):
    monkeypatch.setenv("MUNKASOR_MOD", "arnyek")
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "rész", szerep="kutato")
    tr = ms.letrehoz(tb, "ötlet", triage=True, adat={"bontas": True})
    run(kor_es_var(2))
    assert mb.kapu.hivasok == []
    assert ms.kartya(a)["status"] == "ready" and fajtak(a).count("arnyek_inditana") == 1
    assert ms.kartya(tr)["status"] == "triage"
    out = MB.vegrehajt("tabla", {"cim": "X", "kartyak": [{"cim": "egy"}]}, MB.Hatokor())
    assert out["ok"] and "árnyék mód" in out["figyelem"]
    monkeypatch.setenv("MUNKASOR_MOD", "ki")
    assert MB.vegrehajt("lista", {}, MB.Hatokor())["ok"] is False
    assert MB.cron_lepes() is False


def test_a_futas_kerete_megallas_nem_hiba(mb, monkeypatch):
    monkeypatch.setenv("MUNKASOR_FUTAS_USD", "0.01")
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "drága rész", szerep="kutato")
    run(kor_es_var())
    x = ms.kartya(a)
    assert x["status"] == "blocked" and x["block_kind"] == ms.BLOKK_KERET and x["consecutive_failures"] == 0
    assert ms.futasok(a)[-1]["kimenet"] == "keret"
    assert [f for f, _ in mb.jelzesek] == ["keret"]
    run(kor_es_var())                                   # nem pörög: ragadós, amíg fel nem oldják
    assert len(ms.futasok(a)) == 1


def test_az_ejszaka_kerete_nem_indit_es_egyszer_jelez(mb, monkeypatch):
    monkeypatch.setenv("MUNKASOR_EJ_USD", "0.6")
    tb = ms.tabla_letrehoz("T")["id"]
    a = [ms.letrehoz(tb, f"R{i}", szerep="kutato") for i in range(3)]
    mb.kapu.usd = 0.3                                   # a futás valós költése (2 hívás) a teljes éjszakát elviszi

    async def lassu():
        e = await MB.egy_kor()
        await MB.var_munkasok()
        return e
    e = run(lassu())
    assert len(e.inditott) == 1 and len(e.kihagyva) == 2       # 0,6 $ kerethez egy 0,5 $-os futás fér
    assert all("éjszakai pénzkeret" in ok for _, ok in e.kihagyva)
    assert [f for f, _ in mb.jelzesek].count("keret") == 1
    assert sorted(ms.kartya(x)["status"] for x in a) == ["done", "ready", "ready"]   # megállás, nem hiba
    assert all(ms.kartya(x)["consecutive_failures"] == 0 for x in a)
    allapot = ms.keret_allapot()
    assert allapot["foglalt_usd"] == 0 and allapot["koltott_usd"] == pytest.approx(0.6)


def test_protokollsertes_kudarc(mb):
    mb.kapu.protokollsertes = True
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "rész", szerep="kutato")

    async def egy():
        await MB.egy_kor()
        await MB.var_munkasok()
    run(egy())
    run(egy())                                          # a lánc magától újraindította; egy kör még: nem pörög
    x = ms.kartya(a)
    assert x["status"] == "blocked" and x["consecutive_failures"] == 2
    assert [r["kimenet"] for r in ms.futasok(a)] == ["protocol_violation", "protocol_violation"]
    assert [f for f, _ in mb.jelzesek] == ["zarolva"]
    # futásonként egy emlékeztető ment ki, mielőtt kudarc lett (a Hermes „stop nudge”-a)
    assert sum(1 for c in mb.kapu.hivasok if c["purpose"].endswith(f"/{a}/munkas")) == 4


def test_a_munkas_eszkoze_a_sajat_tablajara_szukul(mb):
    t1, t2 = ms.tabla_letrehoz("A")["id"], ms.tabla_letrehoz("B")["id"]
    sajat = ms.letrehoz(t1, "saját", szerep="kutato")
    idegen = ms.letrehoz(t2, "idegen", szerep="kutato")
    k = ms.foglal(sajat, munkas="m", peldany=None)
    h = MB.Hatokor(ki=ms.jel(sajat), kartya_id=sajat, futas_id=k["current_run_id"], tabla_id=t1, munkas=True)
    assert MB.vegrehajt("mutat", {"kartya": idegen}, h)["ok"] is False
    assert MB.vegrehajt("megjegyzes", {"kartya": idegen, "szoveg": "x"}, h)["ok"] is False
    assert MB.vegrehajt("kesz", {"kartya": idegen, "osszegzes": "x"}, h)["ok"] is False
    assert MB.vegrehajt("tabla", {"cim": "új"}, h)["ok"] is False
    assert MB.vegrehajt("lista", {}, h)["kartyak"][0]["id"] == sajat
    uj = MB.vegrehajt("uj", {"cim": "utómunka", "szerep": "iro"}, h)
    assert ms.kartya(uj["kartya"])["tabla_id"] == t1 and ms.kartya(uj["kartya"])["letrehozta"] == ms.jel(sajat)
    out = MB.vegrehajt("kesz", {"osszegzes": f"kész, nyitottam {uj['jel']}-t", "letrehozott": [uj["kartya"]]}, h)
    assert out["ok"] and out["status"] == "done"
    assert MB.vegrehajt("kesz", {"osszegzes": "még egyszer"}, h)["ok"] is False     # a futás már lezárult


def test_a_szervezo_futo_kartyat_nem_zar(mb):
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "rész", szerep="kutato", ellenor="ellenor")
    ms.foglal(a, munkas="m", peldany=None)
    h = MB.Hatokor(ki="feldwebel")
    assert "átnézésre váró" in MB.vegrehajt("kesz", {"kartya": a, "osszegzes": "kész"}, h)["hiba"]


def test_befecskendezett_kesz_kapu_a_munkas_utjan(mb):
    ms.kesz_kapu_hozzaad("bizonyitek", lambda c: None if (c.metaadat or {}).get("ellenorzes") else
                         "nincs igazolt ellenőrzés a bizonyítéknaplóban")
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "rész", szerep="kutato")
    k = ms.foglal(a, munkas="m", peldany=None)
    h = MB.Hatokor(ki=ms.jel(a), kartya_id=a, futas_id=k["current_run_id"], tabla_id=tb, munkas=True)
    out = MB.vegrehajt("kesz", {"osszegzes": "kész"}, h)
    assert out["ok"] is False and out["elutasitva"] and "bizonyítéknaplóban" in out["hiba"]
    assert ms.kartya(a)["status"] == "running"
    assert MB.vegrehajt("kesz", {"osszegzes": "kész", "metaadat": {"ellenorzes": ["3 forrás összevetve"]}}, h)["ok"]


def test_raj_a_toolbol_es_a_szandek(mb):
    out = MB.vegrehajt("raj", {"cim": "Piactér", "cel": "Versenytárs-térkép", "munkasok": [
        {"szerep": "kutato", "cim": "A", "leiras": "a"}, {"szerep": "kutato", "cim": "B", "leiras": "b"}]},
        MB.Hatokor(ki="feldwebel"))
    assert out["ok"] and len(out["worker_ids"]) == 2
    assert MB.szandek("Bontsd szét öt részre, és dolgozzanak párhuzamosan")
    assert MB.szandek("hol tart a #M12?") and not MB.szandek("rajzolj egy térképet")
    assert MB.bizalom_osztaly({"muvelet": "lista"}) == "olvas"
    assert MB.bizalom_osztaly({"muvelet": "tabla"}) == "tervezet"


def test_nem_claude_kornek_nem_nyilik(mb):
    out = json.loads(run(MB.hiv({"muvelet": "lista"}, modell="moonshotai/Kimi-K3.1-Pro")))
    assert out["ok"] is False and "Claude" in out["hiba"]
    assert json.loads(run(MB.hiv({"muvelet": "lista"}, modell="claude-sonnet-5-5")))["ok"]


def test_a_feladat_lepesenek_horga(mb):
    tools, vh = [{"type": "function", "function": {"name": "web_search"}}], None

    async def vh0(nev, args, modell=""):
        return "eredeti"
    t2, vh2 = MB.feladat_lepes_eszkoz(7, tools, vh0)
    assert [t["function"]["name"] for t in t2] == ["web_search", "munkasor"]
    assert run(vh2("web_search", {})) == "eredeti"
    out = json.loads(run(vh2("munkasor", {"muvelet": "tabla", "cim": "Bontás", "kartyak": [{"cim": "a"}]})))
    assert ms.tabla(out["tabla"])["fokonyv_id"] == 7


def test_faber_http_utak(mb, monkeypatch):
    from starlette.applications import Starlette
    from starlette.testclient import TestClient
    import faber_api
    monkeypatch.setenv("FABER_FELHO_KULCS", "f" * 32)
    monkeypatch.setitem(faber_api._DEPS, "bot_token", lambda: "")

    class App:
        def __init__(self):
            self.routes = []

        def custom_route(self, ut, methods):
            def deko(fn):
                self.routes.append((ut, methods, fn))
                return fn
            return deko
    app = App()
    MB.regisztral(app)
    from starlette.routing import Route
    kliens = TestClient(Starlette(routes=[Route(u, f, methods=m) for u, m, f in app.routes]))
    fej = {"X-Bridge-Key": "f" * 32}
    assert kliens.post(MB.ELOTAG + "tabla", json={"cim": "x"}).status_code == 401
    r = kliens.post(MB.ELOTAG + "tabla", headers=fej, json={"cim": "Faber-munka", "kartyak": [
        {"cim": "változat A", "szerep": "faber"}, {"cim": "változat B", "szerep": "faber"},
        {"cim": "összevetés", "szerep": "faber", "szulok": [0, 1]}], "zaro": 2}).json()
    assert r["ok"] and len(r["kartyak"]) == 3
    f1 = kliens.post(MB.ELOTAG + "felvesz", headers=fej, json={"munkas": "m1", "szerepek": ["faber"]}).json()
    assert f1["kartya"]["id"] == r["kartyak"][0] and "Kanban task" in f1["kontextus"]
    k = kliens.post(MB.ELOTAG + "kesz", headers=fej, json={"kartya": f1["kartya"]["id"], "futas": f1["futas_id"],
                                                           "osszegzes": " "})
    assert k.status_code == 409                                     # a kész-kapu: üres bizonyíték
    k = kliens.post(MB.ELOTAG + "kesz", headers=fej, json={"kartya": f1["kartya"]["id"], "futas": f1["futas_id"],
                                                           "osszegzes": "A változat: 12 teszt zöld"})
    assert k.status_code == 200 and k.json()["status"] == "done"
    lista = kliens.get(MB.ELOTAG + "lista?tabla=%d" % r["tabla"], headers=fej).json()
    assert lista["allapotok"] == {"done": 1, "ready": 1, "todo": 1}


def test_a_bontas_keret_miatt_kesobb_ujraprobal_es_a_faber_nincs_a_nevsorban(mb, monkeypatch):
    assert "faber" not in {r["name"] for r in MB.nevsor()}
    monkeypatch.setenv("MUNKASOR_EJ_USD", "0.1")             # a bontás 0,25 $-os foglalása sem fér el
    tb = ms.tabla_letrehoz("T")["id"]
    tr = ms.letrehoz(tb, "nagy ötlet", triage=True, adat={"bontas": True})
    run(kor_es_var())
    x = ms.kartya(tr)
    assert x["status"] == "triage" and not (x.get("adat") or {}).get("bontas_hiba")     # megállás, nem hiba
    monkeypatch.setenv("MUNKASOR_EJ_USD", "50")
    run(kor_es_var())
    assert ms.kartya(tr)["status"] != "triage" and len(ms.szulok(tr)) == 5


def test_lezaras_utan_nem_kolt_tovabb(mb):
    """A lezáró hívás után a további eszközhívás nem fut (csak pénz lenne)."""
    tb = ms.tabla_letrehoz("T")["id"]
    a = ms.letrehoz(tb, "rész", szerep="kutato")
    hivott = []

    class Kapu2(Kapu):
        def _dont(self, payload, purpose):
            uz = payload["messages"]
            n_tool = sum(1 for m_ in uz if m_.get("role") == "tool")
            if n_tool == 0:
                return valasz(eszkoz=("munkasor", {"muvelet": "kesz", "osszegzes": "kész, forrással"}))
            if n_tool == 1:
                return valasz(eszkoz=("web_search", {"query": "még valami"}))
            hivott.append(uz[-1]["content"])
            return valasz("vége")
    MB._DEPS["chat"] = Kapu2()
    run(kor_es_var())
    assert ms.kartya(a)["status"] == "done"
    assert hivott and "lezárult" in hivott[0]
