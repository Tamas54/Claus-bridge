"""FÜL — AZ ÉLET KIMONDOTT FELE (ful.py, Opus-prompt 12/7) — hálózat nélkül, HAMIS átíróval, Studióval, futárral, Claude-dal.

Az elfogadás:
* magától semmi nem hallgat: felvétel csak a Kommandant kérésére (kabin-gomb, feltöltés, Telegram-felirat / hosszú hang);
* átírás: a Studio-út darabonként, folytatható jobbal; a darabok varratát a kód simítja; ár és hossz ELŐRE kimondva,
  fizetős átírónál a Kommandant „Átírom”-jáig vár;
* teendők: előbb kód, aztán Claude — csak szó szerinti idézettel, a dátumot a kód ellenőrzi; `action_drafts`-JAVASLAT;
* Emberek: a résztvevők kapcsolata, az ígéret csak idézettel és „nem biztos”;
* tudásbázis: a futár `ful` kérése, a sor kiürül; bukásnál „vár a futárra”, a cron újrapróbálja;
* a hangfájl alapból NEM marad meg; a megőrzés külön kapcsoló;
* személyes adat: SiliconFlow-ra semmi, Anthropic-kiesésnél sem; kínai modell az eszközt nem futtathatja;
* a Feldwebel és a Leutnant `ful` eszköze halasztva, a karcsú-plafon alatt; a kabin lapja és végpontjai.
"""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
from datetime import datetime, timedelta

import pytest

import ful as F
import llm_kapu
import pgtar

BP = F.BP
T0 = datetime(2026, 11, 29, 10, 0, tzinfo=BP)          # „tegnap” a teszt idejéhez (11-30) mérve
SAJAT = "kommandant@gmail.com"
EVA = "eva.kovacs@berbeado.hu"


def _run(c):
    return asyncio.run(c)


#: A 11-30-i mérés helyi Whispere a szintetikus megbeszélés két darabjának határán (3 mp átfedés): az első darab vége
#: és a második eleje ugyanazt hallotta — a varrat ezt egyszer hagyja meg.
DARAB1_VEGE = ("A biztosítási kötvény másolatát a hónap végéig megküldjük. Van még kérdés? Ha nincs, a következő "
               "megbeszélés december 10-én lesz, 10 órakor. Van még kérdés? Ha nincs, a következő megbeszélés...")
DARAB2_ELEJE = ("Van még kérdés? Ha nincs, a következő megbeszélés december 10-én lesz, 10 órakor. A biztosítási kötvény "
                "másolatát a hónap végéig megkörüljük. Én felhívom a karban tartott holnap délelőtt.")

MEGBESZELES = [
    (0.0, 4.6, "Jó, akkor kezdjük. A mai megbeszélés témája a raktár bérleti szerződése."),
    (5.0, 8.0, "Kovács Éva vagyok, a bérbeadó képviseletében."),
    (8.5, 12.0, "A szerződés tervezetét péntekig elküldöm e-mailben."),
    (12.5, 16.0, "Rendben, én jövő hétfőig átnézem, és visszaírok."),
    (16.5, 20.0, "A kauciót december 15-ig kell befizetni."),
    (20.5, 25.0, "Ha nincs más, a következő megbeszélés december 10-én lesz, 10 órakor."),
]


@pytest.fixture
def kornyezet(get_db, monkeypatch):
    """Tiszta Fül-tár, Emberek-tár és kv; nincs Postgres, nincs megőrzés; a Studio az alap átíró."""
    import emberek
    monkeypatch.setattr(pgtar, "van", lambda: False)
    t, kv, et = F.MemTar(), pgtar.MemKv(), emberek.MemTar()
    monkeypatch.setattr(F, "_MEM_TAR", t)
    monkeypatch.setattr(emberek, "_MEM_TAR", et)
    monkeypatch.setattr(pgtar, "kv", lambda: kv)
    monkeypatch.delenv("FUL_HANG_MEGORZES", raising=False)
    monkeypatch.delenv("FUL_ATIRO", raising=False)
    kv.ir(emberek.KV_SAJAT, {"emailek": [SAJAT]})
    F._DEPS.clear()
    F._FUT.clear()
    naplo = {"ertesit": [], "tudasba": []}

    async def ertesit(s):
        naplo["ertesit"].append(s)
    F.beallit(get_db=get_db, ertesit=ertesit)
    return {"get_db": get_db, "tar": t, "kv": kv, "etar": et, "naplo": naplo}


class Atiro:
    """A Studio helyett: darabonként a megadott mondatok (a darab elejéhez mérve), vagy hiba."""

    def __init__(self, *darabok, hiba=None):
        self.darabok, self.hiba, self.hivasok = list(darabok), hiba, []

    async def __call__(self, raw, d, f, jegyez):
        import hang
        self.hivasok.append((int(d["n"]), len(raw)))
        if self.hiba:
            raise hang.HangHiba(self.hiba)
        jegyez({"studio_file": f"s{d['n']}.webm"})
        return [{"t": t, "v": v, "szoveg": s} for t, v, s in self.darabok[int(d["n"])]]


class Chat:
    """A hamis Claude-kapu (`llm_kapu.chat` alakja): a válasz JSON-ja, a kérések naplóval."""

    def __init__(self, valasz: dict | None = None, hiba=None):
        self.valasz, self.hiba, self.hivasok = valasz, hiba, []

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, payload))
        if self.hiba:
            return None, self.hiba, []
        return {"model": "claude-sonnet-5-5", "koltes_usd": 0.004,
                "choices": [{"message": {"content": json.dumps(self.valasz or {"teendok": []}, ensure_ascii=False)}}]}, \
            None, []


def _tudasba(naplo, ok=True):
    async def fv(get_db, adat):
        naplo["tudasba"].append(adat)
        return {"ok": True, "hely": "~/memoria-rag/ful/ful_1.md"} if ok else {"ok": False, "hiba": "nincs nyugta"}
    return fv


def _draftok(get_db):
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT id, kind, status, source_message_id, title, due_at, payload_json "
                                              "FROM action_drafts ORDER BY id")]
    finally:
        conn.close()


def _felvetel(k, fid):
    with k["tar"].munkamenet(irni=False) as m:
        return m.felvetel(fid)


CLAUDE_TEENDOK = {"teendok": [
    {"mit": "A kaució befizetése", "mikorra": "2026-12-15", "mikorra_szo": "december 15-ig", "ki": "ismeretlen",
     "kinek": "", "idezet": "A kauciót december 15-ig kell befizetni."},
    {"mit": "Következő megbeszélés", "mikorra": "2026-12-10T10:00", "mikorra_szo": "december 10-én, 10 órakor",
     "ki": "ismeretlen", "kinek": "", "idezet": "a következő megbeszélés december 10-én lesz, 10 órakor"},
    {"mit": "A szerződés tervezetének elküldése", "mikorra": "2026-12-04", "mikorra_szo": "péntekig",
     "ki": "partner", "kinek": "", "idezet": "A szerződés tervezetét péntekig elküldöm e-mailben."},
    {"mit": "Kitalált teendő", "mikorra": "", "ki": "kommandant", "kinek": "",
     "idezet": "Ezt a mondatot senki nem mondta ki a megbeszélésen."},
    {"mit": "Múltbeli dátum", "mikorra": "2025-01-01", "mikorra_szo": "", "ki": "ismeretlen", "kinek": "",
     "idezet": "Rendben, én jövő hétfőig átnézem, és visszaírok."},
]}


# ══ 1. A FOGADÁS: csak a Kommandant kérésére; hossz és ár előre ══════════════════════════════════════════════════

def test_a_feltoltes_egy_lezart_darab_az_ar_es_a_hossz_elore(kornyezet):
    f = F.fogad(b"OggS" * 100, "megbeszeles.m4a", "audio/mp4", forras="kabin_feltoltes", hossz_s=2040,
                cim="Bérleti szerződés", resztvevok=f"Kovács Éva <{EVA}>, Nagy Péter")
    assert f.allapot == "var" and f.utolso_jott and len(f.darabok) == 1 and f.hossz_s == 2040
    assert f.ar["usd"] == 0 and "34 perc" in f.ar["szoveg"] and "kreditbe nem kerül" in f.ar["szoveg"]
    assert f.ar["becsult_mp"] and f.ar["felho"] and "Claude" in f.ar["szoveg"]
    assert f.resztvevok == [{"email": EVA, "nev": "Kovács Éva", "honnan": "kommandant"},
                            {"email": "", "nev": "Nagy Péter", "honnan": "kommandant"}]
    assert f.hang["megorizve"] is False and f.hang["studio_marad"] is True
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.hang(f.id, 0)[1] == b"OggS" * 100


def test_a_mikrofonos_felvetel_darabokban_az_ismetelt_darab_egyszer_a_lezart_nem_fogad(kornyezet):
    f = F.uj("kabin_mikrofon", cim="Hívás")
    assert f.allapot == "felvesz" and not f.utolso_jott
    F.darab(f.id, 0, b"a" * 10, mime="audio/webm", kezdet_s=0, hossz_s=300)
    F.darab(f.id, 0, b"a" * 10, mime="audio/webm", kezdet_s=0, hossz_s=300)        # újrapróbált feltöltés
    f = F.darab(f.id, 1, b"b" * 10, mime="audio/webm", kezdet_s=297, hossz_s=120, utolso=True)
    assert [d["n"] for d in f.darabok] == [0, 1] and f.utolso_jott and f.allapot == "var"
    assert f.hossz_s == 417 and "6 perc 57 mp" in f.ar["szoveg"]
    with pytest.raises(F.FulHiba):
        F.darab(f.id, 2, b"c", hossz_s=10)                                       # a felvétel lezárult
    with pytest.raises(F.FulHiba):
        F.darab(f.id, 0, b"", hossz_s=10)
    with pytest.raises(F.FulHiba):
        F.uj("magatol")                                                           # magától semmi nem hallgat


def test_fizetos_atironal_az_atiras_a_jovahagyasig_var(kornyezet, monkeypatch):
    monkeypatch.setitem(F.ATIROK, "studio", {**F.ATIROK["studio"], "usd_perc": 0.006, "ar_szoveg": "fizetős"})
    f = F.fogad(b"x" * 10, "a.ogg", forras="kabin_feltoltes", hossz_s=600)
    assert f.allapot == "jovahagyasra_var" and f.ar["usd"] == 0.06 and f.ar["jovahagyas_kell"]
    atiro = Atiro([(0, 1, "Szia.")])
    _run(F.feldolgoz(f.id, atirok={"studio": atiro}, chat=Chat(), tudasba=_tudasba(kornyezet["naplo"])))
    assert atiro.hivasok == [] and _felvetel(kornyezet, f.id).allapot == "jovahagyasra_var"
    assert F.jovahagy(f.id)["ok"]
    assert _felvetel(kornyezet, f.id).allapot == "var"


def test_az_elvetes_torli_a_hangot(kornyezet):
    f = F.fogad(b"x" * 10, "a.ogg", forras="kabin_feltoltes", hossz_s=60)
    assert F.elvet(f.id)["ok"]
    f = _felvetel(kornyezet, f.id)
    assert f.allapot == "elvetve" and f.hang["torolve"]
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.hang(f.id, 0) is None


# ══ 2. A VARRAT ÉS AZ ÖSSZEFŰZÉS ═══════════════════════════════════════════════════════════════════════════════

def test_a_varrat_a_kozos_reszt_egyszer_hagyja_meg_a_csonka_szoval_egyutt():
    a = [{"t": 0, "v": 10, "szoveg": s} for s in DARAB1_VEGE.split(". ")]
    b = [{"t": 0, "v": 10, "szoveg": DARAB2_ELEJE}]
    a2, b2, levagott = F.varrat(a, b)
    osszes = " ".join(m["szoveg"] for m in a2 + b2)
    assert levagott >= 8
    assert osszes.count("december 10-én") == 2          # az eredeti kétszer mondta (két kör), a varrat nem ismétel
    assert "megbeszélés december 10-én lesz, 10 órakor. A biztosítási" in osszes
    assert "megbeszélés..." not in osszes and "megbeszélés megbeszélés" not in osszes


def test_egyezes_nelkul_a_varrat_semmit_nem_vag():
    a = [{"t": 0, "v": 1, "szoveg": "Ez egy mondat a végén."}]
    b = [{"t": 0, "v": 1, "szoveg": "Teljesen más kezdet itt."}]
    assert F.varrat(a, b) == (a, b, 0)


def test_az_osszefuzes_a_darab_kezdetehez_merve_es_a_hibas_darab_kimondva():
    d = [{"n": 0, "kezdet_s": 0, "hossz_s": 300, "allapot": "kesz",
          "mondatok": [{"t": 1, "v": 3, "szoveg": "Első darab, első mondat."}]},
         {"n": 1, "kezdet_s": 297, "hossz_s": 300, "allapot": "hiba", "hiba": "a Studio most nem érhető el"},
         {"n": 2, "kezdet_s": 594, "hossz_s": 100, "allapot": "kesz",
          "mondatok": [{"t": 2, "v": 4, "szoveg": "Harmadik darab."}]}]
    m = F.osszefuz(d)
    assert [x["t"] for x in m] == [1, 297, 596]
    assert m[1]["hiany"] and "2. darab átírása nem sikerült" in m[1]["szoveg"]


# ══ 3. AZ ÚT VÉGIG: átírás → hang törölve → teendők → Emberek → tudásbázis ═══════════════════════════════════════

def _vegig(k, *, chat=None, forras="kabin_feltoltes", tudasba_ok=True, resztvevok=None, **kw):
    f = F.fogad(b"hang" * 50, "megbeszeles.webm", "audio/webm", forras=forras, hossz_s=25, cim="Raktár bérlet",
                resztvevok=resztvevok if resztvevok is not None else [f"Kovács Éva <{EVA}>"], kezdet=T0.timestamp(),
                chat_id="42" if forras == "telegram" else "")
    atiro = Atiro(MEGBESZELES)
    chat = chat if chat is not None else Chat(CLAUDE_TEENDOK)
    f = _run(F.feldolgoz(f.id, atirok={"studio": atiro}, chat=chat, kv=k["kv"],
                         tudasba=_tudasba(k["naplo"], ok=tudasba_ok), **kw))
    return f, atiro, chat


def test_vegig_atirat_teendo_javaslat_idezettel_es_a_hang_torolve(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    f, atiro, chat = _vegig(kornyezet)
    assert f.allapot == "kesz" and len(f.mondatok) == 6 and atiro.hivasok == [(0, 200)]
    # a hang nem marad meg (alapból)
    assert f.hang["torolve"] and not f.hang["megorizve"]
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.hang(f.id, 0) is None and m.hang_meret(f.id) == 0
    # a teendők: kód + Claude; a kitalált idézet kiesett, a múltbeli dátum nem maradt meg
    idezetek = [t["idezet"] for t in f.teendok]
    assert not any("senki nem mondta" in i for i in idezetek) and f.teendo_info["kiesett"] == 1
    kod = [t for t in f.teendok if t["modszer"] == "kod"]
    assert {t["mikorra"] for t in kod} >= {"2026-12-04", "2026-11-30"}           # péntekig, hétfőig (a felvétel napjához)
    hetfo = next(t for t in f.teendok if "hétfőig" in t["idezet"])
    assert hetfo["mikorra"] != "2025-01-01"
    kaucio = next(t for t in f.teendok if "kauciót" in t["idezet"])
    assert kaucio["mikorra"] == "2026-12-15" and kaucio["modszer"] == "modell"
    # a modell „ki”-je a kód találatára kerül (a kód nem tudja, ki beszél)
    pentek = next(t for t in f.teendok if "péntekig" in t["idezet"])
    assert pentek["modszer"] == "kod" and pentek["ki_modell"] == "partner"
    # minden teendő függő JAVASLAT, a forrás `ful:<id>`, időponttal naptár-javaslat
    d = _draftok(kornyezet["get_db"])
    assert len(d) == len(f.teendok) and {x["status"] for x in d} == {"pending"}
    assert {x["source_message_id"] for x in d} == {f"ful:{f.id}"}
    talalkozo = next(x for x in d if "10 órakor" in json.loads(x["payload_json"])["idezet"])
    assert talalkozo["kind"] == "calendar" and talalkozo["due_at"] == "2026-12-10T10:00"
    p = json.loads(d[0]["payload_json"])
    assert p["forras"] == "ful" and p["felvetel_id"] == f.id and "Elhangzott" in p["details"] and f.link in p["details"]
    # a modellhívás: Claude-cél, a személyes jel, adatblokkban
    [(cel, payload)] = chat.hivasok
    assert cel == F.CEL and llm_kapu.SZEMELYES_JEL in payload["messages"][1]["content"]
    assert "kauciót" in payload["messages"][1]["content"]


def test_megorzes_kapcsoloval_a_hang_megmarad(kornyezet, monkeypatch):
    monkeypatch.setenv("FUL_HANG_MEGORZES", "be")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f, _, _ = _vegig(kornyezet)
    assert f.hang["megorizve"] and not f.hang.get("torolve")
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.hang(f.id, 0)[1] == b"hang" * 50


def test_anthropic_nelkul_csak_a_kod_teendoi_siliconflowra_semmi(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    chat = Chat(CLAUDE_TEENDOK)
    f, _, _ = _vegig(kornyezet, chat=chat)
    assert chat.hivasok == [] and "SiliconFlow-ra nem küldöm" in f.teendo_info["ok"]
    assert f.teendok and all(t["modszer"] == "kod" for t in f.teendok)


from tests.test_csonkolas_letra import sf  # noqa: E402,F401 — a hamis SiliconFlow (a kérések másolatban)


def test_a_ful_celja_anthropic_hibanal_sem_esik_siliconflowra(sf, monkeypatch):  # noqa: F811
    import server

    async def bukik(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    p = {"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 700,
         "messages": [{"role": "user", "content": "[00:08] A szerződés tervezetét péntekig elküldöm."}]}
    data, err, _ = _run(server.sf_chat(p, purpose=F.CEL))
    assert data is None and sf["kert"] == []                                  # a SiliconFlow egy kérést sem kapott
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose=F.CEL))
    assert data is None and err["code"] == "szemelyes_adat" and sf["kert"] == []
    assert "ful/" in llm_kapu.SZEMELYES_CELOK and llm_kapu.szint_valaszt({}, F.CEL) == ("kozep", "ful")


def test_az_emberek_retegbe_kapcsolat_es_nem_biztos_igeret_szo_szerinti_idezettel(kornyezet, monkeypatch):
    import emberek
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    f, _, _ = _vegig(kornyezet, resztvevok=[f"Kovács Éva <{EVA}>", "Nagy Péter"])
    assert f.emberek["szemelyek"] and f.emberek["igeretek"]
    with kornyezet["etar"].munkamenet(irni=False) as m:
        eva = m.szemely_azon(f"email:{EVA}")
        assert eva is not None and eva.utolso["fajta"] == "ful" and eva.utolso["link"] == f.link
        igeretek = m.igeretek(ember_id=eva.id)
    assert igeretek and all(i.bizonyossag == "bizonytalan" and i.modszer == "ful" for i in igeretek)
    teljes = F._ter(f.szoveg())
    assert all(F._ter(i.idezet) in teljes for i in igeretek)                  # csak szó szerinti idézettel
    assert any(i.ki == "partner" and "péntekig" in i.idezet for i in igeretek)
    st = emberek.kabin_allapot(tar_=kornyezet["etar"], kv=kornyezet["kv"], ugytar=__import__("elokeszites").MemUgytar())
    assert any(x["var_dontesre"] for x in st["igeretek"])                     # a Kommandant erősíti meg


def test_ismeretlen_beszelonel_tobb_resztvevovel_az_igeret_nem_kerul_szemelyhez(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    f, _, _ = _vegig(kornyezet, resztvevok=[f"Kovács Éva <{EVA}>", "Péter <peter@pelda.hu>"])
    assert len(f.emberek["szemelyek"]) == 2 and f.emberek["igeretek"] == []


def test_a_tudasbazisba_a_futaron_markdown_atirattal(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f, _, _ = _vegig(kornyezet)
    [adat] = kornyezet["naplo"]["tudasba"]
    assert adat["id"] == f.id and adat["szoveg"].startswith("# Raktár bérlet")
    assert "## 00:00–05:00" in adat["szoveg"] and "[00:08] A szerződés tervezetét péntekig" in adat["szoveg"]
    assert "Teendő-javaslatok" in adat["szoveg"]
    assert f.tudasbazis["allapot"] == "atadva"


def test_futar_nelkul_var_a_futarra_es_a_cron_ujraprobalja(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f, _, _ = _vegig(kornyezet, tudasba_ok=False)
    assert f.allapot == "kesz" and f.tudasbazis["allapot"] == "var" and f.tudasbazis["probak"] == 1

    def regi(x):
        x.tudasbazis = {**x.tudasbazis, "utolso": x.tudasbazis["utolso"] - F.TUDAS_UJRA_S - 1}
    F.modosit(f.id, regi)
    hivas = []

    async def kor():
        monkeypatch.setattr(F, "tudasba_kor", lambda ff, **kw: _jegyez(hivas, ff))
        F._KOV["ido"] = 0
        F.cron_lepes()
        await asyncio.sleep(0)
    _run(kor())
    assert hivas == [f.id]


def test_a_tudasbazis_ujraproba_ritkul_es_veges():
    assert F.tudas_esedekes({"probak": 1, "utolso": 0}, F.TUDAS_UJRA_S + 1)
    assert not F.tudas_esedekes({"probak": 3, "utolso": 0}, F.TUDAS_UJRA_S * 3)        # 3. próba után 4× vár
    assert F.tudas_esedekes({"probak": 3, "utolso": 0}, F.TUDAS_UJRA_S * 4 + 1)
    assert not F.tudas_esedekes({"probak": 9, "utolso": 0}, F.TUDAS_UJRA_MAX_S)        # legfeljebb 12 óránként
    assert F.tudas_esedekes({"probak": 9, "utolso": 0}, F.TUDAS_UJRA_MAX_S + 1)


def test_tiz_bukott_atadas_utan_nem_jutott_el(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f, _, _ = _vegig(kornyezet, tudasba_ok=False)

    def sok(x):
        x.tudasbazis = {**x.tudasbazis, "probak": F.TUDAS_MAX_PROBA - 1}
    f, _ = F.modosit(f.id, sok)
    _run(F.tudasba_kor(f, tudasba=_tudasba(kornyezet["naplo"], ok=False)))
    f = _felvetel(kornyezet, f.id)
    assert f.tudasbazis["allapot"] == "nem_jutott_el" and "próba után sem" in f.tortenet[-1]["mi"]


async def _jegyez(hivas, f):
    hivas.append(f.id)
    return {}


def test_telegramrol_jott_felvetel_kesz_jelzese_oda_megy_a_kabinbol_jotte_nem(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    _vegig(kornyezet)
    assert kornyezet["naplo"]["ertesit"] == []
    f, _, _ = _vegig(kornyezet, forras="telegram")
    [jel] = kornyezet["naplo"]["ertesit"]
    assert f.jel in jel and "kész" in jel and f.link in jel and "teendő-javaslat" in jel


def test_a_bukott_darab_ujraprobal_majd_kimondott_hiba(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)

    async def nincs_alvas(*a, **k):
        return None
    monkeypatch.setattr(F.asyncio, "sleep", nincs_alvas)
    f = F.fogad(b"x" * 10, "a.ogg", forras="telegram", hossz_s=60, chat_id="42")
    atiro = Atiro(hiba="a Studio most nem érhető el")
    f = _run(F.feldolgoz(f.id, atirok={"studio": atiro}, chat=Chat(), tudasba=_tudasba(kornyezet["naplo"])))
    assert len(atiro.hivasok) == F.DARAB_PROBA and f.allapot == "hiba" and "Studio most nem érhető el" in f.hiba
    assert f.hang["torolve"]                                     # a hang a bukás után sem marad meg
    assert "nem sikerült" in kornyezet["naplo"]["ertesit"][-1]


def test_felvetel_kozben_a_kesz_darab_mar_atirodik_a_lezaras_utan_a_tobbi(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f = F.uj("kabin_mikrofon", cim="Hívás", kezdet=T0.timestamp())
    F.darab(f.id, 0, b"a" * 10, kezdet_s=0, hossz_s=300)
    atiro = Atiro([(0, 3, "Az első darab mondata, amit a kód hallott."), (290, 299, "Ez itt átfedésben van már.")],
                  [(0, 2, "Ez itt átfedésben van már."), (3, 6, "A második darab saját mondata.")])
    f = _run(F.feldolgoz(f.id, atirok={"studio": atiro}, chat=Chat(), tudasba=_tudasba(kornyezet["naplo"])))
    assert f.allapot == "felvesz" and atiro.hivasok == [(0, 10)] and len(f.mondatok) == 2
    F.darab(f.id, 1, b"b" * 10, kezdet_s=297, hossz_s=10, utolso=True)
    f = _run(F.feldolgoz(f.id, atirok={"studio": atiro}, chat=Chat(), tudasba=_tudasba(kornyezet["naplo"])))
    assert f.allapot == "kesz"
    szoveg = f.szoveg()
    assert szoveg.count("átfedésben") == 1 and "A második darab saját mondata." in szoveg
    assert [round(m["t"]) for m in f.mondatok][-1] == 300


def test_a_megszakadt_kabin_felvetel_lezarul_es_a_regi_hang_torlodik(kornyezet, monkeypatch):
    f = F.uj("kabin_mikrofon", cim="Félbemaradt")
    F.darab(f.id, 0, b"a" * 10, kezdet_s=0, hossz_s=300)
    ures = F.uj("kabin_mikrofon", cim="Üres")

    def regi(x):
        x.utolso_darab -= F.ELHAGYOTT_S + 5
        x.letrehozva -= F.ELHAGYOTT_S + 5
    F.modosit(f.id, regi)
    F.modosit(ures.id, regi)
    inditott = []
    monkeypatch.setattr(F, "inditas", lambda fid: inditott.append(fid) or True)
    F._KOV["ido"] = 0
    F.cron_lepes()
    assert _felvetel(kornyezet, f.id).allapot == "var" and _felvetel(kornyezet, f.id).utolso_jott
    assert _felvetel(kornyezet, ures.id).allapot == "hiba" and inditott == [f.id]

    def nagyon_regi(x):
        x.letrehozva -= F.HANG_TTL_S
    F.modosit(f.id, nagyon_regi)
    F._KOV["ido"] = 0
    F.cron_lepes()
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.hang(f.id, 0) is None
    assert _felvetel(kornyezet, f.id).hang["torolve"]


def test_elakadt_utofeldolgozas_ujrafut_a_javaslat_nem_lesz_ketszer(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f, _, _ = _vegig(kornyezet)
    elotte = _draftok(kornyezet["get_db"])

    def elakadt(x):
        x.allapot = "utofeldolgozas"
    F.modosit(f.id, elakadt)
    with kornyezet["tar"].munkamenet() as m:                    # a frissítés ideje régi (újraindulás előtti)
        x = m.felvetel(f.id)
        x.frissitve -= F.ELAKADT_S + 5
        m.t.f[x.id] = x
    inditott = []
    monkeypatch.setattr(F, "inditas", lambda fid: inditott.append(fid) or True)
    F._KOV["ido"] = 0
    F.cron_lepes()
    assert inditott == [f.id] and _felvetel(kornyezet, f.id).allapot == "atiras"
    f2 = _run(F.feldolgoz(f.id, atirok={"studio": Atiro(MEGBESZELES)}, chat=Chat(), kv=kornyezet["kv"],
                          tudasba=_tudasba(kornyezet["naplo"])))
    assert f2.allapot == "kesz" and _draftok(kornyezet["get_db"]) == elotte
    assert [t["draft_id"] for t in f2.teendok] == [t["draft_id"] for t in f.teendok]


def test_a_zaro_jelzes_nelkuli_felvetel_lezarhato(kornyezet):
    f = F.uj("kabin_mikrofon")
    F.darab(f.id, 0, b"a" * 10, kezdet_s=0, hossz_s=30)
    assert F.lezar(f.id)["ok"]
    f = _felvetel(kornyezet, f.id)
    assert f.allapot == "var" and f.utolso_jott and "hiba" in F.lezar(f.id)


# ══ 4. A STUDIO-ÚT: egyszer tölt fel, a job folytatható ═════════════════════════════════════════════════════════

@pytest.fixture
def studio(monkeypatch):
    import hang
    naplo = {"hivasok": [], "feltolt": []}
    valaszok: list = []

    async def studioba(raw, nev):
        naplo["feltolt"].append(nev)
        return {"file_id": "f1.webm"}

    async def hiv(nev, eszkoz, parameterek, *, max_kar=None):
        naplo["hivasok"].append(dict(parameterek or {}))
        return json.dumps(valaszok.pop(0), ensure_ascii=False)

    async def nincs_alvas(*a, **k):
        return None
    monkeypatch.setattr(hang.melleklet, "studioba", studioba)
    monkeypatch.setattr(hang.kulso_mcp, "hiv", hiv)
    monkeypatch.setattr(hang.kulso_mcp, "bekotott", lambda n: n == "studio")
    monkeypatch.setattr(hang.asyncio, "sleep", nincs_alvas)
    return naplo, valaszok


def _kesz(jid="j1"):
    return {"job_id": jid, "status": "done",
            "result": {"sentences": [{"at": "00:01.5", "until": "00:04", "text": "Jó napot."},
                                     {"start": 65.0, "end": 70.2, "text": " Péntekig elküldöm. "}]}}


def test_a_studio_darab_egyszer_feltolt_a_jobot_jegyzi_es_ujrainduláskor_folytatja(studio):
    naplo, valaszok = studio
    f = F.Felvetel(forras="kabin_mikrofon", id=7, kezdet=T0.timestamp(), mime="audio/webm")
    d = {"n": 0, "hossz_s": 300, "mime": "audio/webm"}
    jegyzett = {}
    valaszok += [{"job_id": "j1", "status": "running"}, _kesz()]
    m = _run(F.studio_atir(b"x", d, f, jegyzett.update))
    assert m == [{"t": 1.5, "v": 4.0, "szoveg": "Jó napot."}, {"t": 65.0, "v": 70.2, "szoveg": "Péntekig elküldöm."}]
    assert jegyzett == {"studio_file": "f1.webm", "job_id": "j1"}
    assert naplo["feltolt"] == ["ful_7_01_2026-11-29_1000.webm"]
    assert naplo["hivasok"][0]["action"] == "transcript" and "correct" not in naplo["hivasok"][0]
    # újraindulás után: a darabon a fájl és a job — nincs új feltöltés, nincs új átírás, a job állapota jön
    naplo["hivasok"].clear()
    naplo["feltolt"].clear()
    valaszok += [_kesz()]
    _run(F.studio_atir(b"x", {**d, **jegyzett}, f, lambda v: None))
    assert naplo["feltolt"] == [] and [h["action"] for h in naplo["hivasok"]] == ["status"]


def test_az_elveszett_job_helyett_egyszer_uj_atiras(studio):
    naplo, valaszok = studio
    f = F.Felvetel(forras="telegram", id=8, kezdet=T0.timestamp())
    valaszok += [{"job_id": "j1", "status": "failed", "error": "ismeretlen job"}, _kesz("j2")]
    _run(F.studio_atir(b"x", {"n": 0, "studio_file": "f1.webm", "job_id": "j1"}, f, lambda v: None))
    assert [h["action"] for h in naplo["hivasok"]] == ["status", "transcript"]


def test_a_helyi_atiro_nincs_bekotve_kimondva(kornyezet, monkeypatch):
    import hang
    monkeypatch.setenv("FUL_ATIRO", "helyi")
    assert F.atiro() == "helyi" and not F.ajanlat(60)["bekotve"] and "futár" in F.ajanlat(60)["hiany"]
    with pytest.raises(hang.HangHiba, match="nincs bekötve"):
        _run(F.helyi_atir(b"x", {"n": 0}, F.Felvetel(forras="telegram"), lambda v: None))


# ══ 5. TELEGRAM: mikor Fül a hang ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("msg,ful", [
    ({"voice": {"file_id": "v", "duration": 12}}, False),                                  # rövid diktálás: hang.py
    ({"voice": {"file_id": "v", "duration": 12}, "caption": "fül: hívás a bérbeadóval"}, True),
    ({"audio": {"file_id": "a", "duration": 1500, "mime_type": "audio/mp4"}}, True),       # 25 perc: megbeszélés
    ({"voice": {"file_id": "v", "duration": 60}, "caption": "Megbeszélés jegyzőkönyvnek"}, True),
    ({"document": {"file_id": "d", "mime_type": "audio/x-m4a", "file_name": "felvetel.m4a"}}, True),
    ({"document": {"file_id": "d", "mime_type": "application/pdf"}}, False),
    ({"photo": [{"file_id": "p"}], "caption": "fül"}, False),
])
def test_telegram_ful_e(msg, ful):
    assert bool(F.telegram_ful(msg)) is ful


def test_telegram_fogadas_a_hossz_es_az_ar_elore_aztan_hatterben(kornyezet, monkeypatch):
    import server
    kuldott, inditott = [], []

    async def fajl(fid):
        return b"OggS" * 10, "voice/file_7.oga"

    async def push(s, *a, **k):
        kuldott.append(s)
    monkeypatch.setattr(server, "_telegram_fajl", fajl)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(F, "inditas", lambda fid: inditott.append(fid) or True)
    _run(server._ful_fogad({"voice": {"file_id": "v", "duration": 1800}, "caption": "fül: Kovács Éva, bérlet"}, "42"))
    [nyugta] = kuldott
    assert "30 perc" in nyugta and "kreditbe nem kerül" in nyugta and "törlöm" in nyugta and "30 napig" in nyugta
    [fid] = inditott
    f = _felvetel(kornyezet, fid)
    assert f.forras == "telegram" and f.chat_id == "42" and f.cim == "Kovács Éva, bérlet"


def test_a_poll_hurok_a_ful_hangot_a_fulnek_adja():
    import inspect

    import server
    forras = inspect.getsource(server)
    i_ful, i_hang = (forras.index("if ful.telegram_ful(msg):"),
                     forras.index("functools.partial(_sav_feladat, _hang_fogad, msg, chat_id)"))   # 12-01: a sávban
    assert i_ful < i_hang                                         # a Fül-felirat előbb dönt, mint a diktálás
    assert "ful.cron_lepes(now_local)" in forras and "ful.beallit(get_db=get_db" in forras


# ══ 6. A FUTÁR: a tudásbázis írási útja, a sor kiürül ══════════════════════════════════════════════════════════

def test_a_futar_ful_kerese_alairva_a_valasz_utan_a_sor_kiurul(tmp_path, monkeypatch):
    import futar_kliens as fk
    from tests import test_futar as tf
    get_db = tf._db(tmp_path)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", tf.TOKEN)

    async def ut():
        gep = asyncio.ensure_future(tf._hamis_gep(get_db, valasz={"ok": True, "szoveg": "~/memoria-rag/ful/ful_3.md"}))
        r = await fk.tudasba_ir(get_db, {"id": 3, "cim": "Raktár", "szoveg": "# Raktár\n[00:01] Szia."},
                                token=tf.TOKEN, lepes_s=0.01)
        return r, await gep
    r, (t, adat) = _run(ut())
    assert r == {"ok": True, "hely": "~/memoria-rag/ful/ful_3.md"}
    assert t["tipus"] == "ful" and adat["param"]["szoveg"].startswith("# Raktár") and adat["param"]["id"] == 3
    [sor] = tf._keresek(get_db)
    assert sor["message"] == fk.FUL_KIURITVE                       # az átirat nem marad a Bridge adatbázisában


def test_nyugta_nelkul_nem_ment_es_a_kert_sor_akkor_is_kiurul(tmp_path, monkeypatch):
    import futar_kliens as fk
    from tests import test_futar as tf
    get_db = tf._db(tmp_path)
    r = _run(fk.tudasba_ir(get_db, {"id": 4, "szoveg": "x"}, token=tf.TOKEN, atvetel_s=0.05, lepes_s=0.01))
    assert not r["ok"] and "nem ismeri a `ful` műveletet" in r["hiba"]
    [sor] = tf._keresek(get_db)
    assert sor["message"] == fk.FUL_KIURITVE
    assert "'futar'" in fk.SF_KIZARAS_SQL                         # a sor a SiliconFlow-ügynökök kontextusába nem kerül


# ══ 7. A FELDWEBEL ÉS A LEUTNANT ESZKÖZE ═══════════════════════════════════════════════════════════════════════

@pytest.fixture
def toltott(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    f, _, _ = _vegig(kornyezet)
    return {**kornyezet, "f": f}


@pytest.mark.parametrize("modell", ["deepseek-ai/DeepSeek-V4-Pro", "moonshotai/Kimi-K2.7", "zai-org/GLM-5", ""])
def test_kinai_modell_atiratot_soha_nem_kap(toltott, modell):
    s = F.eszkoz({"muvelet": "atirat", "nap": "tegnap"}, modell=modell)
    assert json.loads(s)["error"].startswith(F.CSAK_CLAUDE) and "kauciót" not in s


@pytest.mark.parametrize("q", F.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_probakerdes_szandek_es_valasz_idovel_forrassal(q, toltott):
    most = datetime(2026, 11, 30, 9, 0, tzinfo=BP)
    assert F.szandek(q["kerdes"]), q["kerdes"]
    s = F.eszkoz({"muvelet": q["muvelet"], "nap": q["nap"]}, modell="claude-sonnet-5-5", get_db=toltott["get_db"],
                 most=most)
    assert F.tartalom(F.ESZKOZ, s) and toltott["f"].jel in s and "2026-11-29 10:00" in s
    if q["muvelet"] == "atirat":
        assert "[00:16] A kauciót december 15-ig kell befizetni." in s and "nincsenek szétválasztva" in s
    if q["muvelet"] == "teendok":
        assert "jóváhagyásra vár" in s and "„A kauciót december 15-ig kell befizetni.”" in s
    assert all(x["ideiglenes"] for x in F.PROBA_KERDESEK)


def test_nincs_felvetel_az_nem_azt_jelenti_hogy_nem_volt_megbeszeles(kornyezet):
    s = F.eszkoz({"muvelet": "atirat", "nap": "tegnap"}, modell="claude-sonnet-5-5")
    assert "nem volt megbeszélés" in s and "Ne mondd" in s


@pytest.mark.parametrize("szoveg", ["mi a helyzet a forinttal?", "írj levelet Lacinak", "vegyél fel egy megbeszélést",
                                    "mit ígértem Lacinak?"])
def test_nem_ful_szandek(szoveg):
    assert not F.szandek(szoveg)


@pytest.mark.parametrize("szoveg", ["Mit mondtak a hívásban a bérbeadóról?", "Mutasd a tegnapi megbeszélés átiratát",
                                    "#H3", "milyen felvételeim vannak"])
def test_ful_szandek(szoveg):
    assert F.szandek(szoveg)


from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_ful_kerdes_csak_a_fult_tolti_elo_a_tipikus_kor_valtozatlan(kor):  # noqa: F811
    futtat, _ = kor
    _, kw = futtat("mi a helyzet a forinttal?")
    assert "ful" not in _refek(kw) and becsles(kw)["teljes"] <= TIPIKUS_PLAFON
    for q in F.PROBA_KERDESEK:
        p, kw = futtat(q["kerdes"])
        assert "ful" in _refek(kw), q
        assert "FÜL" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
        assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)
    fd = [t for t in kw["tools"] if t["name"] == "ful"][0]
    assert fd.get("defer_loading")                                # halasztva: a stabil előtagba nem kerül


def test_a_leutnant_is_megkapja_elotoltve_halasztva_es_csak_claude(tmp_path, monkeypatch):
    import feldwebel as fw
    import futar_kliens
    import leutnant
    from feldwebel import BridgeContext, responder
    from tests.test_karcsu import _db, _kulso_defs
    from tests.test_leutnant import HamisAnthropic
    get_db = _db(tmp_path)
    sf_ = []

    async def sf_kapu(payload, purpose="", **kw):
        sf_.append(purpose)
        return {"model": "x", "choices": [{"finish_reason": "stop", "message": {"content": "SF"}}]}, None, []

    async def push(_):
        return None

    async def kulso():
        return _kulso_defs()
    anth = HamisAnthropic([])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=sf_kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    monkeypatch.setattr(llm_kapu, "_kuld", anth)
    _run(leutnant.respond("Leutnant, " + F.PROBA_KERDESEK[0]["kerdes"], "42"))
    kw = anth.hivasok[0]
    assert kw["model"].startswith("claude-sonnet") and sf_ == []
    fd = [t for t in kw["tools"] if t["name"] == "ful"][0]
    assert fd.get("defer_loading") and "ful" in _refek(kw)


def test_a_bizalmi_osztaly_olvas_a_kategoria_rejtett():
    import bizalom
    from feldwebel import eszkoz_ut
    assert bizalom.ESZKOZ_OSZTALY["ful"] == "olvas"
    assert eszkoz_ut.REJTETT_KATEGORIAK["ful"]["eszkozok"] == ("ful",)
    assert "ful" not in eszkoz_ut.KATEGORIAK                       # a betöltő leírása (stabil előtag) nem nő


# ══ 8. A KABIN ══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kabin_lapja_reszlete_es_jelvenye(toltott):
    st = F.kabin_allapot()
    assert st["atiro"] == "studio" and not st["tartos"] and not st["hang_megorzes"] and st["darab_s"] == 300
    assert "nincs szétválasztva" in st["beszelok"] and st["helyi"]["bekotve"] is False
    [x] = st["felvetelek"]
    assert x["allapot"] == "kesz" and x["teendo"] == len(toltott["f"].teendok) and x["hang"]["torolve"]
    r = F.kabin_reszlet(toltott["f"].id, get_db=toltott["get_db"])
    assert r["mondatok"][4]["ido"] == "00:16" and {t["allapot"] for t in r["teendok"]} == {"pending"}
    assert r["md"].startswith("# Raktár bérlet") and r["tortenet"]
    assert F.kabin_jelzes() == {"var": 0, "dolgozik": 0, "db": 1}


def test_a_munkapad_kartyaja_a_felvetelre_visz(toltott):
    import ui_kabin
    conn = toltott["get_db"]()
    try:
        d = ui_kabin._draftok(conn)
    finally:
        conn.close()
    assert d and all(x["forras"] == "ful" and x["felvetel_id"] == toltott["f"].id for x in d)


def test_a_kabin_vegpontjai_belepve(kornyezet, monkeypatch):
    from tests.test_irattar import _kabin_app, _keres
    inditott = []
    monkeypatch.setattr(F, "inditas", lambda fid: inditott.append(int(fid)) or True)
    app = _kabin_app(kornyezet["get_db"])
    for m, ut in (("GET", "/api/ui/ful"), ("GET", "/api/ui/ful/ajanlat"), ("POST", "/api/ui/ful/uj"),
                  ("POST", "/api/ui/ful/darab"), ("POST", "/api/ui/ful/feltolt"), ("POST", "/api/ui/ful/dont")):
        assert _run(_keres(app, m, ut, suti=False, json={})).status_code == 401, ut
    aj = _run(_keres(app, "GET", "/api/ui/ful/ajanlat?hossz_s=3600")).json()
    assert aj["usd"] == 0 and "1 óra" in aj["szoveg"]
    j = _run(_keres(app, "POST", "/api/ui/ful/uj", json={"cim": "Hívás", "resztvevok": EVA})).json()
    fid = j["id"]
    assert j["darab_s"] == F.DARAB_S and j["atfedes_s"] == F.ATFEDES_S
    r = _run(_keres(app, "POST", "/api/ui/ful/darab", data={"id": str(fid), "n": "0", "kezdet_ms": "0",
                                                           "hossz_ms": "300000", "utolso": "0"},
                    files={"fajl": ("ful_1_1.webm", b"a" * 20, "audio/webm")}))
    assert r.status_code == 200 and r.json()["allapot"] == "felvesz"
    r = _run(_keres(app, "POST", "/api/ui/ful/darab", data={"id": str(fid), "n": "1", "kezdet_ms": "297000",
                                                           "hossz_ms": "60000", "utolso": "1"},
                    files={"fajl": ("ful_1_2.webm", b"b" * 20, "audio/webm")}))
    assert r.status_code == 200 and r.json()["allapot"] == "var" and inditott == [fid, fid]
    r = _run(_keres(app, "POST", "/api/ui/ful/darab", data={"id": str(fid), "n": "2"},
                    files={"fajl": ("x.webm", b"c", "audio/webm")}))
    assert r.status_code == 400 and "lezárult" in r.json()["hiba"]
    r = _run(_keres(app, "POST", "/api/ui/ful/feltolt", data={"cim": "Diktafon", "hossz_s": "125"},
                    files={"fajl": ("felvetel.m4a", b"d" * 20, "audio/mp4")}))
    assert r.status_code == 200 and "2 perc" in r.json()["ar"]["szoveg"]
    st = _run(_keres(app, "GET", "/api/ui/ful")).json()
    assert len(st["felvetelek"]) == 2
    d = _run(_keres(app, "GET", f"/api/ui/ful?id={fid}")).json()
    assert d["darab"] == 2 and d["resztvevok"][0]["email"] == EVA
    assert _run(_keres(app, "GET", "/api/ui/ful?id=999")).status_code == 404
    r = _run(_keres(app, "POST", "/api/ui/ful/dont", json={"id": fid, "muvelet": "torol"}))
    assert r.status_code == 400
    r = _run(_keres(app, "POST", "/api/ui/ful/dont", json={"id": fid, "muvelet": "elvet"}))
    assert r.status_code == 200 and r.json()["ok"]
    allapot = _run(_keres(app, "GET", "/api/ui/allapot")).json()
    assert allapot["ful"]["db"] == 2


def test_a_kliens_ismeri_a_lapot_a_jelzest_es_szin_csak_tokenbol():
    gy = pathlib.Path(F.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/ful'", "'/api/ui/ful/uj'", "'/api/ui/ful/darab'", "'/api/ui/ful/feltolt'", "'/api/ui/ful/dont'",
                "/api/ui/ful/ajanlat", "tipus === 'ful'", "a.ful", "● Felvétel", "■ Leállítás", "FELVÉTEL",
                "getUserMedia", "MediaRecorder", "Hangfájl feltöltése", "Átírom", "fulRajzol(m, r)", "beforeunload",
                "'/api/ui/draft/dont'", "Beírom a naptárba", "Nem kell", "a Fül javaslata", "d.felvetel_id"):
        assert jel in js, jel
    # a mikrofont CSAK a gomb kéri el: a getUserMedia egyetlen helyen, a fulInditas-ban
    assert js.count("getUserMedia(") == 1
    i = js.index("getUserMedia(")
    assert js.rfind("async function fulInditas", 0, i) > js.rfind("\nfunction ", 0, i)
    css = (gy / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── FÜL"):css.index("/* FABER-LAP")]
    szabalyok = resz.split("*/", 1)[1]
    assert "var(--problem)" in szabalyok and "var(--needs)" in szabalyok and "#" not in szabalyok
    import ui_kabin
    assert "media-src 'self' blob:" in ui_kabin._BIZTONSAGI_FEJLECEK["Content-Security-Policy"]


# ══ 9. POSTGRES (eldobható konténeren: FUL_TESZT_DSN) ══════════════════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("FUL_TESZT_DSN"), reason="FUL_TESZT_DSN nincs (eldobható PG)")
def test_postgres_tar_hang_bytea_es_torles(kornyezet, monkeypatch):
    dsn = os.environ["FUL_TESZT_DSN"]
    t = F.PgTar(dsn)
    with pgtar.kapcsolat(dsn) as k:
        pgtar.sema(k, "ful", F.SEMA)
        k.execute("TRUNCATE ful_felvetel, ful_hang RESTART IDENTITY CASCADE")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f = F.fogad(b"\x00\x01hang" * 1000, "a.webm", "audio/webm", forras="kabin_feltoltes", hossz_s=25, cim="PG-próba",
                kezdet=T0.timestamp(), tar_=t)
    with t.munkamenet(irni=False) as m:
        assert m.hang(f.id, 0)[1] == b"\x00\x01hang" * 1000 and m.hang_meret(f.id) == 6000
    f = _run(F.feldolgoz(f.id, tar_=t, atirok={"studio": Atiro(MEGBESZELES)}, chat=Chat(), kv=kornyezet["kv"],
                         tudasba=_tudasba(kornyezet["naplo"])))
    assert f.allapot == "kesz" and len(f.mondatok) == 6 and f.teendok
    with pgtar.kapcsolat(dsn) as k:
        assert k.execute("SELECT count(*) AS n FROM ful_hang").fetchone()["n"] == 0
        sor = k.execute("SELECT allapot, adat FROM ful_felvetel WHERE id = %s", [f.id]).fetchone()
        assert sor["allapot"] == "kesz" and sor["adat"]["teendok"]
