"""IRATTÁR LEJÁRATOKKAL (irattar.py, Opus-prompt 12/2) — hálózat nélkül, HAMIS iratokkal.

Az elfogadás: a beérkező iratból (feltöltés, levélmelléklet, adatforrás) kód olvassa ki a lejáratot; a múltbeli és az
értelmetlen dátum kiesik; ami nem biztos, kérdés lesz, nem bejegyzés; a biztosból naptár-JAVASLAT lesz a `jovahagyas`
útján (a típus és a forrásirat rajta), és CSAK a Kommandant igenje írja be. A modell csak ott, ahol a kód semmit nem
talált — és abból is csak kérdés. Személyes adat: SiliconFlow-ra semmi nem megy, kiesésnél sem. Csendes órák:
02:00–06:00, a sürgős akkor is mehet. A Kommandant valódi leveleihez, irataihoz nem nyúl.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

import bizalom
import elokeszites as E
import irattar as I
import llm_kapu
import pgtar
from feldwebel import jovahagyas as J

BP = I.BP
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=BP)
MA = T0.date()
CHAT = "42"


def _run(c):
    return asyncio.run(c)


# ── hamis iratok ────────────────────────────────────────────────────────────────────────────────────────────────

KGFB = ("KÖTELEZŐ GÉPJÁRMŰ-FELELŐSSÉGBIZTOSÍTÁS — KÖTVÉNY\nKötvényszám: 123456\n"
        "Kockázatviselés kezdete: 2025.03.15.\nÉvforduló: 2027.03.15.\nDíj: 48 000 Ft/év")
UTLEVEL = ("ÚTLEVÉL / PASSPORT\nKiállítás dátuma / Date of issue: 06 MAY 2021\n"
           "Érvényességi idő / Date of expiry: 06 MAY 2031\nSzületési idő: 1975.04.12")
MUSZAKI = "Forgalmi engedély\nMűszaki érvényesség: 2028. május 10.\nElső forgalomba helyezés: 2019.05.10."
SZEMELYI_KERDES = "Személyi igazolvány\nÉrvényes: 2031.05.06., kiállítva 2021.05.06."
JOTALLAS = ("JÓTÁLLÁSI JEGY\nTermék: mosógép\nVásárlás dátuma: 2026.11.20.\n"
            "A jótállás időtartama 2 év a vásárlás napjától.")
MODELLES = "Garancia: a 2026-os vásárlástól számított két esztendő, a számla szerint."


class HamisIratok:
    """Az `irattar.BridgeIratok` hamisa: feltöltések, mellékletes levelek, adatforrás-dokumentumok."""

    def __init__(self):
        self.feltoltes: dict[int, tuple[str, str]] = {1: ("regi.pdf", "régi irat")}
        self.levelek_: list[dict] = []
        self.melleklet_: dict[tuple[str, int], str] = {}
        self.dokok: list[dict] = []
        self.dok_szoveg: dict[str, str] = {}
        self.hivasok: list[str] = []

    async def feltoltes_utolso(self):
        return max(self.feltoltes)

    async def feltoltesek(self, tol_id):
        self.hivasok.append("feltoltesek")
        return [{"ref": f"feltoltes:{i}", "verzio": "1", "fajta": "feltoltes", "id": i, "cim": n, "ido": "2026-11-30",
                 "felado": "kommandant", "link": f"/api/uploads/{i}/download"}
                for i, (n, _) in sorted(self.feltoltes.items()) if i > tol_id]

    async def feltoltes_szoveg(self, fid):
        return self.feltoltes[fid][1]

    async def levelek(self, tol):
        self.hivasok.append("levelek")
        return copy.deepcopy(self.levelek_)

    async def melleklet(self, mid, index):
        self.hivasok.append(f"melleklet:{mid}:{index}")
        return {"filename": "x.pdf", "content": self.melleklet_[(mid, index)]}

    async def adat_utolso(self):
        return 0.0

    async def adat_valtozasok(self, tol):
        return [d for d in self.dokok if d["frissitve"] > tol]

    async def adat_szoveg(self, doc_id):
        return self.dok_szoveg[doc_id]


@pytest.fixture
def kornyezet(get_db, monkeypatch):
    """Tiszta tár és kv; az `uploads` és a `telegram_history` tábla; a Feldwebel-környezet hamis naptárral."""
    import feldwebel
    from feldwebel import BridgeContext
    from feldwebel.history import ensure_history_table
    ensure_history_table(get_db)
    conn = get_db()
    conn.execute("CREATE TABLE IF NOT EXISTS uploads (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, "
                 "mime_type TEXT NOT NULL, content_text TEXT DEFAULT '', content_base64 TEXT DEFAULT '', "
                 "uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL)")
    conn.commit()
    conn.close()
    naplo = {"push": [], "irt": []}

    async def push(s, *a, **k):
        naplo["push"].append(s)

    async def create(**kw):
        naplo["irt"].append(kw)
        return json.dumps({"status": "created", "event_id": "e1", "link": "https://calendar.google.com/e1"})
    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={"_create_calendar_func": create})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.delenv("ELOKESZITES", raising=False)
    monkeypatch.delenv("ELOKESZITES_CSENDES", raising=False)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", CHAT)
    t, kv = I.MemTar(), pgtar.MemKv()
    monkeypatch.setattr(I, "_MEM_TAR", t)
    return {"get_db": get_db, "tar": t, "kv": kv, "ctx": ctx, "naplo": naplo}


def _draftok(get_db):
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT id, kind, status, source_message_id, title, due_at, "
                                              "payload_json, created_at FROM action_drafts ORDER BY id")]
    finally:
        conn.close()


def _irat(ref="feltoltes:7", cim="kgfb_kotveny.pdf", fajta="feltoltes"):
    return {"ref": ref, "verzio": "1", "fajta": fajta, "id": 7, "cim": cim, "ido": "2026-11-30", "link": "/x"}


# ══ 1. KINYERÉS KÓDDAL ══════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, tipus, datum", [
    (KGFB, "biztositas", "2027-03-15"),
    ("Lakásbiztosítás\nBiztosítási időszak: 2026.03.15 – 2027.03.14\nKelt: Budapest, 2026. március 1.",
     "biztositas", "2027-03-14"),
    (UTLEVEL, "okmany", "2031-05-06"),
    (MUSZAKI, "muszaki", "2028-05-10"),
    ("Bérleti szerződés\nA bérlő a szerződést 2027. január 31-ig mondhatja fel.", "szerzodes", "2027-01-31"),
    ("Driving licence\n4b. Date of expiry 01.12.2030", "okmany", "2030-12-01"),
    ("Casco kötvény\nÉvforduló: március 15.", "biztositas", "2027-03-15"),         # év nélkül: a következő
])
def test_a_kod_biztosan_kiolvassa(szoveg, tipus, datum):
    k = I.kinyer(szoveg, ma=MA)
    assert [(j.tipus, j.datum.isoformat(), j.biztos, j.modszer) for j in k.jeloltek] == [(tipus, datum, True, "kod")]
    assert not k.modell_kell


def test_a_kiallitas_a_szuletes_a_kezdet_es_a_keltezes_nem_lejarat():
    k = I.kinyer(KGFB + "\n" + UTLEVEL + "\nKelt: Budapest, 2026. november 30.", ma=MA)
    assert {j.datum.isoformat() for j in k.jeloltek} == {"2027-03-15", "2031-05-06"}


@pytest.mark.parametrize("szoveg, ok", [
    (SZEMELYI_KERDES, "több dátum"),
    ("SZEMÉLYAZONOSÍTÓ IGAZOLVÁNY\nÉrvényes:\n2031.05.06.", "az irat egészéből"),
    ("Műszaki vizsga: 2027.05.10", "nincs lejárat-jel"),
    ("Jogosítvány\nÉrvényes 03/04/2030-ig", "kétféleképp"),
])
def test_ami_nem_biztos_az_kerdes(szoveg, ok):
    k = I.kinyer(szoveg, ma=MA)
    assert len(k.jeloltek) == 1 and not k.jeloltek[0].biztos and ok in k.jeloltek[0].ok, k.jeloltek


def test_a_jotallas_kiszamolva_kerdeskent():
    k = I.kinyer(JOTALLAS, ma=MA)
    j = k.jeloltek[0]
    assert (j.tipus, j.datum, j.biztos, j.modszer) == ("garancia", date(2028, 11, 20), False, "szamolt")
    assert "2026-11-20" in j.ok and "2 év" in j.ok
    assert j.idezet == "A jótállás időtartama 2 év a vásárlás napjától."      # az eredeti sor, ékezettel (előnézet)


@pytest.mark.parametrize("szoveg, ok", [
    ("Jogosítvány\nÉrvényes: 2026.02.30-ig", "értelmetlen: nem létező nap"),
    ("Jogosítvány\nÉrvényes: 2090.01.01-ig", "értelmetlen: 12 évnél messzebb"),
    ("Jogosítvány\nÉrvényes: 2025.01.01-ig", "múltbeli"),
    ("Műszaki vizsga érvényes: 2040.01.01-ig", "értelmetlen: 5 évnél messzebb"),
])
def test_a_kod_kiszuri_a_multbeli_es_ertelmetlen_datumot(szoveg, ok):
    k = I.kinyer(szoveg, ma=MA)
    assert k.jeloltek == [] and any(x["ok"].startswith(ok) for x in k.kiszurt), k.kiszurt


def test_a_ma_lejaro_nem_multbeli_a_tegnapi_igen():
    assert I.datum_ellenoriz(MA, "okmany", MA) == ""
    assert I.datum_ellenoriz(MA - timedelta(days=1), "okmany", MA).startswith("múltbeli")
    assert I.datum_ellenoriz(None, "okmany", MA).startswith("értelmetlen")


def test_a_multbeli_evforduloval_a_kovetkezo_kerdes():
    k = I.kinyer("Biztosítási kötvény\nÉvforduló: 2024.03.15.", ma=MA)
    j = k.jeloltek[0]
    assert j.datum == date(2027, 3, 15) and not j.biztos and "múltbeli" in j.ok


def test_modell_csak_ha_a_kod_semmit_nem_talalt():
    assert I.kinyer(MODELLES, ma=MA).modell_kell
    assert not I.kinyer(KGFB, ma=MA).modell_kell
    assert not I.kinyer("Kedves Kommandant, üdvözlettel: a bolt", ma=MA).modell_kell     # se típus, se dátum
    assert not I.kinyer("Jogosítvány\nÉrvényes: 2025.01.01-ig", ma=MA).modell_kell       # a kód talált (múltbelit)


# ══ 2. A MODELL EREDMÉNYE: csak kérdés, az idézet az iratból ═══════════════════════════════════════════════════════

def test_a_modell_eredmenye_kerdes_az_idezet_ellenorizve():
    valasz = json.dumps({"lejaratok": [
        {"tipus": "garancia", "datum": "2028-06-01", "idezet": "a 2026-os vásárlástól számított két esztendő",
         "szamolas": "2026 + 2 év"},
        {"tipus": "garancia", "datum": "2029-01-01", "idezet": "ez a mondat nincs az iratban"},
        {"tipus": "garancia", "datum": "2020-01-01", "idezet": "a számla szerint"},
        {"tipus": "lottó", "datum": "2027-01-01", "idezet": "a számla szerint"},
        {"tipus": "garancia", "datum": "jövőre", "idezet": "a számla szerint"},
    ]}, ensure_ascii=False)
    k = I.modell_eredmeny(f"```json\n{valasz}\n```", MODELLES, ma=MA)
    assert [(j.datum.isoformat(), j.biztos, j.modszer) for j in k.jeloltek] == [("2028-06-01", False, "modell")]
    assert "számolás: 2026 + 2 év" in k.jeloltek[0].ok
    okok = [x["ok"] for x in k.kiszurt]
    assert "a modell idézete nincs az iratban" in okok and any(o.startswith("múltbeli") for o in okok)
    assert any("ÉÉÉÉ-HH-NN" in o for o in okok)


class Chat:
    def __init__(self, valasz="", hiba=None):
        self.valasz, self.hiba, self.hivasok = valasz, hiba, []

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, copy.deepcopy(payload)))
        if self.hiba:
            return None, self.hiba, ["anthropic"]
        return {"choices": [{"message": {"role": "assistant", "content": self.valasz}}], "model": "claude-sonnet-5-5",
                "koltes_usd": 0.004, "usage": {}}, None, ["anthropic"]


def test_a_modellhivas_szemelyes_jellel_a_sajat_celon_es_kereten(kornyezet, monkeypatch):
    chat = Chat(json.dumps({"lejaratok": [{"tipus": "garancia", "datum": "2028-06-01",
                                           "idezet": "a 2026-os vásárlástól számított két esztendő"}]}))
    szamla = E.KeretSzamla(E.HaviKeret(kv=kornyezet["kv"]))
    k = _run(I.modell_kinyer(MODELLES, "jotallas.pdf", szamla=szamla, chat=chat, ma=MA))
    assert len(k.jeloltek) == 1
    cel, payload = chat.hivasok[0]
    assert cel == I.CEL == "irattar/kinyeres" and llm_kapu.SZEMELYES_JEL in payload["messages"][1]["content"]
    assert llm_kapu.szemelyes(payload, cel) and "irattar/" in llm_kapu.SZEMELYES_CELOK
    assert "<irat " in payload["messages"][1]["content"]                      # az irat adatblokkban
    assert szamla.hivasok == 1 and E.HaviKeret(kv=kornyezet["kv"]).allapot()["usd"] == pytest.approx(0.004)
    assert llm_kapu.szint_valaszt(payload, cel) == ("kozep", "irattar")


# ══ 3. SZEMÉLYES ADAT: SiliconFlow-ra semmi, kiesésnél sem ═════════════════════════════════════════════════════════

from tests.test_csonkolas_letra import sf  # noqa: E402,F401 — a hamis SiliconFlow (a kérések másolatban)


def test_az_irattar_celja_anthropic_hibanal_sem_esik_siliconflowra(sf, monkeypatch):  # noqa: F811
    import server

    async def bukik(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    p = {"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 900,
         "messages": [{"role": "user", "content": "Évforduló: 2027.03.15."}]}
    data, err, notes = _run(server.sf_chat(p, purpose=I.CEL))
    assert data is None and sf["kert"] == []                                  # a SiliconFlow egy kérést sem kapott
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose=I.CEL))
    assert data is None and err["code"] == "szemelyes_adat" and sf["kert"] == []


def test_anthropic_nelkul_az_irattar_nem_hiv_modellt(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    chat = Chat("{}")
    ir = HamisIratok()
    ir.feltoltes[2] = ("jotallas.pdf", MODELLES)
    I.sorba(kornyezet["kv"], [{**_irat("feltoltes:2", "jotallas.pdf"), "id": 2}])
    from types import SimpleNamespace
    o = _run(I.feldolgoz(SimpleNamespace(iratok=ir), kv=kornyezet["kv"], tar_=kornyezet["tar"], chat=chat, most=T0))
    assert chat.hivasok == [] and o["modell"] == 0
    nyom_ = kornyezet["kv"].olvas(I.KV_IRATOK)["iratok"][0]
    assert "SiliconFlow-ra nem küldöm" in nyom_["megjegyzes"]


# ══ 4. LEJÁRAT-REKORD, NAPTÁR-JAVASLAT ════════════════════════════════════════════════════════════════════════════

def test_a_biztosbol_naptar_javaslat_a_tipussal_es_a_forrasirattal(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    j = I.kinyer(KGFB, ma=MA).jeloltek[0]
    l, mi = I.rogzit(j, _irat(), tar_=t, get_db=g, most=T0.timestamp())
    assert mi == "uj" and l.allapot == "javaslat" and l.bizonyossag == "biztos" and l.draft_id
    d = _draftok(g)[0]
    assert (d["kind"], d["status"], d["due_at"], d["source_message_id"]) == ("calendar", "pending", "2027-03-15",
                                                                            f"irattar:{l.id}")
    assert "biztosítási évforduló" in d["title"] and "kgfb_kotveny.pdf" in d["title"]
    p = json.loads(d["payload_json"])
    assert p["tipus"] == "biztositas" and p["forrasirat"] == "feltoltes:7" and p["forras"] == "irattar"
    assert "Forrásirat: kgfb_kotveny.pdf" in p["details"] and "Évforduló: 2027.03.15." in p["details"]
    assert p["reminder_minutes"] == [28 * 1440 - 540, 7 * 1440 - 540]           # 28 és 7 nappal előtte 9:00-kor
    assert kornyezet["naplo"]["irt"] == []                                     # a naptárba semmi nem került


def test_a_kerdesbol_nincs_javaslat_es_a_masodik_irat_tovabbi_forras(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    k = I.kinyer(SZEMELYI_KERDES, ma=MA).jeloltek[0]
    l, mi = I.rogzit(k, _irat("feltoltes:8", "szemelyi.jpg"), tar_=t, get_db=g, most=1.0)
    assert l.allapot == "kerdes" and not l.draft_id and _draftok(g) == []
    # egy másik irat egyértelműen kimondja: a kérdésből javaslat lesz, ugyanazon a rekordon
    b = I.kinyer("Személyi igazolvány\nÉrvényes: 2031.05.06-ig", ma=MA).jeloltek[0]
    l2, mi2 = I.rogzit(b, _irat("level:m1:0", "igazolvany.pdf", "level"), tar_=t, get_db=g, most=2.0)
    assert l2.id == l.id and mi2 == "biztos_lett" and l2.allapot == "javaslat" and len(_draftok(g)) == 1
    assert [x["ref"] for x in l2.tovabbi] == ["level:m1:0"]
    # ugyanaz harmadszor: se új rekord, se új javaslat
    l3, mi3 = I.rogzit(b, _irat("level:m1:0", "igazolvany.pdf", "level"), tar_=t, get_db=g, most=3.0)
    assert l3 is None and len(t.lista()) == 1 and len(_draftok(g)) == 1


def test_az_elvetett_elvetve_marad(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    j = I.kinyer(KGFB, ma=MA).jeloltek[0]
    l, _ = I.rogzit(j, _irat(), tar_=t, get_db=g, most=1.0)
    I.dont(l.id, "nem", get_db=g, tar_=t)
    assert _draftok(g)[0]["status"] == "rejected"
    l2, mi = I.rogzit(j, _irat("feltoltes:9", "masolat.pdf"), tar_=t, get_db=g, most=2.0)
    assert l2.allapot == "elvetve" and mi == "forras" and len(_draftok(g)) == 1


def test_az_emlekezteto_csak_a_meg_el_nem_mult():
    assert I.emlekezteto_percek("biztositas", MA + timedelta(days=10), MA) == [7 * 1440 - 540]
    assert I.emlekezteto_percek("okmany", MA, MA) == []
    assert all(0 <= m <= 40320 for t in I.TIPUSOK for m in I.emlekezteto_percek(t, MA + timedelta(days=400), MA))


# ══ 5. AZ ELŐKÉSZÍTŐ FORRÁSA: változásra, modell nélkül, egyszer ══════════════════════════════════════════════════

def _forras():
    from tests.test_elokeszites import Hamis
    f = Hamis()
    f.iratok = HamisIratok()
    return f


def _kor(k, forras, most=T0, chat=None, ertesit=None):
    return _run(E.kor(forras=forras, most=most, chat=chat or Chat("{}"), kv=k["kv"], get_db=k["get_db"],
                      tar=E.MemUgytar(), ertesit=ertesit, kenyszer=True))


def test_az_iratforras_az_elokeszito_forrasa_alapvonallal_es_egyszer(kornyezet):
    f, chat = _forras(), Chat("{}")
    _kor(kornyezet, f, chat=chat)                                  # első futás: alapvonal (a régi irat nem „új”)
    assert kornyezet["tar"].lista() == [] and "irat" in E.FORRASOK
    f.iratok.feltoltes[2] = ("kgfb_kotveny.pdf", KGFB)
    o = _kor(kornyezet, f, chat=chat)
    assert o["uj"]["irat"] == 1 and o["irattar"]["uj"] == 1 and o["irattar"]["javaslat"] == 1
    [l] = kornyezet["tar"].lista()
    assert (l.tipus, l.datum, l.forras["ref"]) == ("biztositas", "2027-03-15", "feltoltes:2")
    o = _kor(kornyezet, f, chat=chat)                              # változatlan forrás: semmi új
    assert o["irattar"]["iratok"] == 0 and len(_draftok(kornyezet["get_db"])) == 1
    assert chat.hivasok == []                                      # a kód elég volt: NULLA modellhívás
    st = E.kabin_allapot(kv=kornyezet["kv"], tar=E.MemUgytar())
    assert any(x["nev"] == "irat" and x["cim"] == "Iratok (lejáratok)" for x in st["forrasok"])


def test_hamis_forrasnal_az_irat_nincs_bekotve_es_a_tobbi_megy(kornyezet):
    from tests.test_elokeszites import Hamis
    f = Hamis()
    _kor(kornyezet, f)
    st = E._allapot(kornyezet["kv"])["forrasok"]["irat"]
    assert st["nincs"] and "nincs bekötve" in st["hiba"]


def test_levelmelleklet_es_adatforras_olvasva_a_kepmelleklet_kimondva(kornyezet):
    f = _forras()
    _kor(kornyezet, f)
    f.iratok.levelek_ = [
        {"id": "m1", "threadId": "s1", "subject": "Az útleveled", "from": "Kormányablak <x@kh.gov.hu>",
         "date": "Mon, 30 Nov 2026", "mellekletek": [{"index": 0, "nev": "logo.png", "mime": "image/png"},
                                                      {"index": 1, "nev": "utlevel.pdf", "mime": "application/pdf"}]},
        {"id": "m2", "threadId": "s2", "subject": "Fotó", "from": "a@b.hu", "date": "",
         "mellekletek": [{"index": 0, "nev": "forgalmi.jpg", "mime": "image/jpeg"}]}]
    f.iratok.melleklet_[("m1", 1)] = UTLEVEL
    f.iratok.dokok = [{"doc_id": "gdrive:1", "cim": "Műszaki adatlap", "forras": "gdrive", "url": "https://d/1",
                       "idopont": T0.timestamp(), "frissitve": 5.0}]
    f.iratok.dok_szoveg["gdrive:1"] = MUSZAKI
    _kor(kornyezet, f)
    lista = {l.tipus: l for l in kornyezet["tar"].lista()}
    assert lista["okmany"].forras["ref"] == "level:m1:1" and lista["okmany"].forras["link"].endswith("#all/s1")
    assert lista["muszaki"].forras["ref"] == "adat:gdrive:1"
    assert "melleklet:m1:0" not in f.iratok.hivasok                # a logót nem olvassa
    nyomok = {x["ref"]: x for x in kornyezet["kv"].olvas(I.KV_IRATOK)["iratok"]}
    assert "képmelléklet" in nyomok["level:m2:kep"]["megjegyzes"]


def test_a_megvaltozott_adatforras_dokumentum_ujra_sorra_kerul(kornyezet):
    f = _forras()
    _kor(kornyezet, f)
    f.iratok.dokok = [{"doc_id": "notion:1", "cim": "Bérlet", "forras": "notion", "url": "", "idopont": 1.0,
                       "frissitve": 5.0}]
    f.iratok.dok_szoveg["notion:1"] = "Bérleti szerződés\nFelmondási határidő: 2027. január 31."
    _kor(kornyezet, f)
    f.iratok.dokok[0]["frissitve"] = 9.0
    f.iratok.dok_szoveg["notion:1"] = "Bérleti szerződés\nFelmondási határidő: 2027. február 28."
    _kor(kornyezet, f)
    assert [l.datum for l in kornyezet["tar"].lista()] == ["2027-01-31", "2027-02-28"]


def test_a_modelles_irat_kerdes_lesz_a_kereten(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    chat = Chat(json.dumps({"lejaratok": [{"tipus": "garancia", "datum": "2028-06-01",
                                           "idezet": "a 2026-os vásárlástól számított két esztendő"}]}))
    f = _forras()
    _kor(kornyezet, f, chat=chat)
    f.iratok.feltoltes[2] = ("jotallas.pdf", MODELLES)
    o = _kor(kornyezet, f, chat=chat)
    assert o["irattar"]["modell"] == 1 and [c for c, _ in chat.hivasok] == [I.CEL]
    [l] = kornyezet["tar"].lista()
    assert l.allapot == "kerdes" and l.modszer == "modell" and _draftok(kornyezet["get_db"]) == []


def test_a_bukott_modellhivas_a_sorban_hagyja_az_iratot(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    chat = Chat(hiba={"code": "overloaded", "message": "529"})
    f = _forras()
    _kor(kornyezet, f, chat=chat)
    f.iratok.feltoltes[2] = ("jotallas.pdf", MODELLES)
    _kor(kornyezet, f, chat=chat)
    assert len(kornyezet["kv"].olvas(I.KV_FUGGO)["iratok"]) == 1 and I.fuggo_van(kornyezet["kv"])


# ══ 6. ÉRTESÍTÉS: árnyék, csendes órák, egyszavas igen ════════════════════════════════════════════════════════════

def _kuldo():
    kuldott = []

    async def ertesit(szoveg):
        kuldott.append(szoveg)
        return "telegram"
    return kuldott, ertesit


def _uj_kgfb(k, f, most=T0, ertesit=None, szoveg=KGFB, n=2):
    f.iratok.feltoltes[n] = ("kgfb_kotveny.pdf", szoveg)
    return _kor(k, f, most=most, ertesit=ertesit)


def test_arnyekban_nem_ertesit_csak_feljegyzi(kornyezet):
    kuldott, ertesit = _kuldo()
    f = _forras()
    _kor(kornyezet, f, ertesit=ertesit)
    _uj_kgfb(kornyezet, f, ertesit=ertesit)
    [l] = kornyezet["tar"].lista()
    assert kuldott == [] and l.ertesites["arnyek_ido"] and "#L1" in l.ertesites["arnyek_szoveg"]
    assert "Beírjam a naptárba" in l.ertesites["arnyek_szoveg"]


def test_elesben_ertesit_es_egy_igen_beirja_magatol_semmi(kornyezet, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    kuldott, ertesit = _kuldo()
    f = _forras()
    _kor(kornyezet, f, ertesit=ertesit)
    _uj_kgfb(kornyezet, f, ertesit=ertesit)
    assert len(kuldott) == 1 and "#L1" in kuldott[0] and "biztosítási évforduló" in kuldott[0]
    assert "kgfb_kotveny.pdf" in kuldott[0] and kornyezet["naplo"]["irt"] == []      # magától semmi nem került be
    d = _draftok(kornyezet["get_db"])[0]
    assert d["source_message_id"] == f"feldwebel:{CHAT}" and d["status"] == "pending"
    assert [j["id"] for j in J.fuggo(kornyezet["get_db"], CHAT)] == [d["id"]]
    # a Kommandant egy szava a meglévő úton (jovahagyas.kezel) — LLM nélkül
    valasz = _run(J.kezel(kornyezet["ctx"], "igen", CHAT))
    assert "Beírtam a naptárba" in valasz
    [irt] = kornyezet["naplo"]["irt"]
    assert irt["start"] == "2027-03-15" and "biztosítási évforduló" in irt["summary"]
    assert irt["reminder_minutes"] == [28 * 1440 - 540, 7 * 1440 - 540]
    assert "Forrásirat: kgfb_kotveny.pdf" in irt["description"]
    assert _draftok(kornyezet["get_db"])[0]["status"] == "created"
    st = I.kabin_allapot(get_db=kornyezet["get_db"], tar_=kornyezet["tar"], kv=kornyezet["kv"])
    assert st["lejaratok"][0]["allapot"] == "naptarban"
    _kor(kornyezet, f, ertesit=ertesit)                            # egy értesítés: kétszer nem megy ki
    assert len(kuldott) == 1


def test_a_nem_elveti_a_naptarba_nem_kerul(kornyezet, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    kuldott, ertesit = _kuldo()
    f = _forras()
    _kor(kornyezet, f, ertesit=ertesit)
    _uj_kgfb(kornyezet, f, ertesit=ertesit)
    _run(J.kezel(kornyezet["ctx"], "nem", CHAT))
    assert kornyezet["naplo"]["irt"] == [] and _draftok(kornyezet["get_db"])[0]["status"] == "rejected"
    st = I.kabin_allapot(get_db=kornyezet["get_db"], tar_=kornyezet["tar"], kv=kornyezet["kv"])
    assert st["lejaratok"][0]["allapot"] == "elvetve"


def test_csendes_oraban_var_a_vegen_megy(kornyezet, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    kuldott, ertesit = _kuldo()
    f = _forras()
    ejjel = datetime(2026, 12, 1, 3, 0, tzinfo=BP)
    _kor(kornyezet, f, most=ejjel, ertesit=ertesit)
    _uj_kgfb(kornyezet, f, most=ejjel, ertesit=ertesit)
    [l] = kornyezet["tar"].lista()
    assert kuldott == [] and l.ertesites["allapot"] == "var" and "06:00" in l.ertesites["ok"]
    _kor(kornyezet, f, most=datetime(2026, 12, 1, 6, 5, tzinfo=BP), ertesit=ertesit)
    assert len(kuldott) == 1


def test_csendes_oraban_a_surgos_mehet(kornyezet, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    kuldott, ertesit = _kuldo()
    f = _forras()
    ejjel = datetime(2026, 12, 1, 3, 0, tzinfo=BP)
    _kor(kornyezet, f, most=ejjel, ertesit=ertesit)
    f.iratok.feltoltes[2] = ("szerzodes.pdf", "Bérleti szerződés\nFelmondási határidő: 2026.12.02.")
    f.iratok.feltoltes[3] = ("kgfb.pdf", KGFB)
    _kor(kornyezet, f, most=ejjel, ertesit=ertesit)
    assert len(kuldott) == 1 and "szerződéses határidő" in kuldott[0] and "biztosítási" not in kuldott[0]
    assert "holnap" in kuldott[0]


def test_a_kerdes_ertesitese_szobeli_valaszt_ker(kornyezet, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    kuldott, ertesit = _kuldo()
    f = _forras()
    _kor(kornyezet, f, ertesit=ertesit)
    _uj_kgfb(kornyezet, f, ertesit=ertesit, szoveg=SZEMELYI_KERDES)
    assert "❓ #L1" in kuldott[0] and "„#L1 jó”" in kuldott[0] and "Beírjam" not in kuldott[0]
    assert _draftok(kornyezet["get_db"]) == []


# ══ 7. A KOMMANDANT DÖNTÉSE: kabin, szó, eszköz ═══════════════════════════════════════════════════════════════════

def _kerdes(k, szoveg=SZEMELYI_KERDES):
    j = I.kinyer(szoveg, ma=I.ma_bp()).jeloltek[0]
    l, _ = I.rogzit(j, _irat("feltoltes:8", "szemelyi.jpg"), tar_=k["tar"], get_db=k["get_db"], most=1.0)
    return l


@pytest.mark.parametrize("szoveg, elvart", [
    ("#L7 jó", (7, "jo", "")), ("#L7 stimmel", (7, "jo", "")), ("#l7 igen", (7, "jo", "")),
    ("#L7 nem", (7, "nem", "")), ("#L7 nem jó", (7, "nem", "")), ("#L7 nem lejárat", (7, "nem", "")),
    ("#L7 2031-06-05", (7, "datum", "2031-06-05")), ("a #L7 jó", (7, "jo", "")),
    ("#L7", None), ("#L7 #L8 jó", None), ("igen", None), ("#E7 jó", None), ("x" * 200 + " #L7 jó", None),
])
def test_szobeli_ertelmezes(szoveg, elvart):
    assert I.szobeli_ertelmez(szoveg) == elvart


def test_kabinban_jo_a_datum_javaslat_lesz(kornyezet):
    l = _kerdes(kornyezet)
    r = I.dont(l.id, "jo", get_db=kornyezet["get_db"], tar_=kornyezet["tar"])
    d = _draftok(kornyezet["get_db"])[0]
    assert r["ok"] and r["lejarat"].bizonyossag == "megerositve" and d["source_message_id"] == f"irattar:{l.id}"
    assert "munkapadon" in r["uzenet"] and kornyezet["naplo"]["irt"] == []


def test_mas_datum_ellenorizve(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    l = _kerdes(kornyezet)
    assert "nem jó" in I.dont(l.id, "datum", datum="2020-01-01", get_db=g, tar_=t)["hiba"]
    assert "egyértelműen" in I.dont(l.id, "datum", datum="valamikor", get_db=g, tar_=t)["hiba"]
    r = I.dont(l.id, "datum", datum="2031. június 5.", get_db=g, tar_=t)
    assert r["lejarat"].datum == "2031-06-05" and r["lejarat"].modszer == "kommandant"
    assert _draftok(g)[0]["due_at"] == "2031-06-05"
    # újra más dátum: a régi javaslat elvetve, új a helyén
    I.dont(l.id, "datum", datum="2031-07-01", get_db=g, tar_=t)
    assert [(d["due_at"], d["status"]) for d in _draftok(g)] == [("2031-06-05", "rejected"), ("2031-07-01", "pending")]


def test_az_utkozo_datum_kimondva(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    l = _kerdes(kornyezet)
    I.rogzit(I.kinyer("Útlevél\nÉrvényes: 2031.06.05-ig", ma=I.ma_bp()).jeloltek[0], _irat("feltoltes:9"),
             tar_=t, get_db=g, most=2.0)
    assert "már van" in I.dont(l.id, "datum", datum="2031-06-05", get_db=g, tar_=t)["hiba"]


def test_szoban_a_megerosites_utan_egy_igen_beirja(kornyezet):
    from feldwebel.history import add_message
    l = _kerdes(kornyezet)
    add_message(CHAT, "user", "korábbi üzenet")
    valasz = _run(I.szobeli_kezel(kornyezet["ctx"], f"#L{l.id} jó", CHAT))
    assert "Beírjam a naptárba" in valasz and kornyezet["naplo"]["irt"] == []
    assert _draftok(kornyezet["get_db"])[0]["source_message_id"] == f"feldwebel:{CHAT}"
    assert "Beírtam a naptárba" in _run(J.kezel(kornyezet["ctx"], "mehet", CHAT))
    assert kornyezet["naplo"]["irt"][0]["start"] == "2031-05-06"


def test_az_eszkoz_csak_claudenak_es_a_valasz_csak_a_kommandant_koreben(kornyezet):
    l = _kerdes(kornyezet)
    g = kornyezet["get_db"]
    assert "csak Claude" in I.eszkoz({"muvelet": "lista"}, modell="deepseek-ai/DeepSeek-V4-Pro-0813", get_db=g)
    hatter = I.eszkoz({"muvelet": "valasz", "id": l.id, "helyes": True}, modell="claude-sonnet-5-5",
                      kor={"chat_id": CHAT, "hatter": True}, get_db=g)
    assert "csak a Kommandant" in hatter and _draftok(g) == []
    ki = json.loads(I.eszkoz({"muvelet": "valasz", "id": l.id, "helyes": True}, modell="claude-sonnet-5-5",
                             kor={"chat_id": CHAT, "text": "jó"}, get_db=g))
    assert ki["status"] == "jovahagyasra_var" and ki["beirva"] is False and "Beírjam" in ki["teendo"]
    assert bizalom.osztaly("lejaratok", {}) == "tervezet"


def test_ures_irattarnal_ismeretlen_nem_nincs(kornyezet):
    s = I.eszkoz({"muvelet": "lista"}, modell="claude-haiku-5-5", get_db=kornyezet["get_db"])
    assert "ISMERETLEN" in s and "Ne mondd, hogy nincs" in s
    assert I.tartalom("lejaratok", s) and not I.tartalom("lejaratok", '{"error": "x"}')


# ══ 8. A HÁROM PRÓBAKÉRDÉS (IDEIGLENES — a Kommandant valódi kérdései a helyükre jönnek) ══════════════════════════

def test_a_probakerdesek_ideiglenesek():
    assert [q["tema"] for q in I.PROBA_KERDESEK] == ["biztosítási évforduló", "műszaki vizsga", "a következő negyedév"]
    assert all(q["ideiglenes"] for q in I.PROBA_KERDESEK)


@pytest.fixture
def toltott(kornyezet):
    """Három lejárat három iratból: egy biztos (KGFB), egy kérdés (személyi), egy műszaki — a mához mérve."""
    ma = I.ma_bp()
    g, t = kornyezet["get_db"], kornyezet["tar"]
    ev = ma.year
    for ref, cim, szoveg in (
            ("feltoltes:2", "kgfb_kotveny.pdf", f"KGFB kötvény\nÉvforduló: {ev + 1}.01.20."),
            ("level:m1:0", "szemelyi.pdf",
             f"Személyi igazolvány\nÉrvényes: {ev + 5}.05.06., kiállítva {ev - 5}.05.06."),
            ("adat:gdrive:1", "forgalmi.pdf", f"Forgalmi engedély\nMűszaki érvényesség: {ev + 2}. május 10.")):
        for j in I.kinyer(szoveg, ma=ma).jeloltek:
            I.rogzit(j, _irat(ref, cim, ref.split(":")[0]), tar_=t, get_db=g, most=T0.timestamp())
    I._irat_nyom(kornyezet["kv"], {"ref": "x", "ido": T0.timestamp()})
    return kornyezet


@pytest.mark.parametrize("q", I.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_probakerdes_szandek_es_valasz_forrassal_idovel_bizonyossaggal(q, toltott):
    assert I.szandek(q["kerdes"]), q["kerdes"]
    s = I.eszkoz({"muvelet": "lista", "napok": q["napok"], **({"tipus": q["tipus"]} if q["tipus"] else {})},
                 modell="claude-sonnet-5-5", get_db=toltott["get_db"])
    sorok = [x for x in s.splitlines() if x.startswith("#L")]
    assert sorok, s
    for sor in sorok:
        assert "forrás:" in sor and "kiolvasva:" in sor and ("biztos" in sor or "nem biztos" in sor), sor
    if q["tipus"]:
        assert all(I.TIPUS_NEV[q["tipus"]] in sor for sor in sorok)
    if q["napok"] == 92:
        assert all(int(sor.split("(")[1].split(" ")[0]) <= 92 for sor in sorok)


@pytest.mark.parametrize("szoveg", ["mi a helyzet a forinttal?", "írj levelet Lacinak", "mennyi az alapkamat?"])
def test_nem_lejarat_szandek(szoveg):
    assert not I.szandek(szoveg)


# ══ 9. A FELDWEBEL KÖRE: halasztva, a karcsúsítás plafonja alatt ═══════════════════════════════════════════════════

from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_lejarat_kerdes_csak_az_irattarat_tolti_elo_a_tipikus_kor_valtozatlan(kor):  # noqa: F811
    futtat, _ = kor
    _, kw = futtat("mi a helyzet a forinttal?")
    assert "lejaratok" not in _refek(kw) and becsles(kw)["teljes"] <= TIPIKUS_PLAFON
    p, kw = futtat(I.PROBA_KERDESEK[0]["kerdes"])
    assert "lejaratok" in _refek(kw)
    assert "IRATTÁR" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)
    lejarat_def = [t for t in kw["tools"] if t["name"] == "lejaratok"][0]
    assert lejarat_def.get("defer_loading")                       # halasztva: a stabil előtagba nem kerül


# ══ 10. A KABIN ══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kabin_lapja_es_jelvenye(toltott):
    st = I.kabin_allapot(get_db=toltott["get_db"], tar_=toltott["tar"], kv=toltott["kv"])
    assert st["mod"] == "arnyek" and st["atnezett"] == 1 and not st["tartos"]
    jelek = [x["allapot"] for x in st["lejaratok"]]
    assert sorted(jelek) == ["javaslat", "javaslat", "kerdes"]
    elso = st["lejaratok"][0]
    assert elso["var_dontesre"] and elso["forras"]["fajta_nev"] and elso["emlekezteto"] and elso["datum_szoveg"]
    kerdes = [x for x in st["lejaratok"] if x["allapot"] == "kerdes"][0]
    assert "több dátum" in kerdes["ok"] and kerdes["kornyezet"]
    assert I.kabin_jelzes(get_db=toltott["get_db"], tar_=toltott["tar"]) == {"var": 3, "db": 3}


def _kabin_app(get_db, draft_dont=None):
    from fastmcp import FastMCP

    import ui_kabin as ui

    async def kuld(_):
        return None

    async def asszisztens(szoveg, k, csatorna):
        return None

    async def dd(did, dontes):
        return {"draft_id": did, "status": "created" if dontes == "approve" else "rejected"}
    deps = {"get_db": get_db, "bot_token": lambda: "123456:TESZT-BOT-TOKEN", "chat_id": lambda: CHAT,
            "telegram_kuld": kuld, "asszisztens": asszisztens, "ugynokok": lambda: {},
            "llm_allapot": lambda: {"elerheto": False}, "jelenlet": lambda rows: {}, "draft_dont": draft_dont or dd}
    mcp = FastMCP("ui-teszt-irattar")
    ui.regisztral(mcp, deps)
    return mcp.http_app(stateless_http=True)


async def _keres(app, method, path, *, suti=True, **kw):
    import httpx

    import ui_kabin as ui
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs('123456:TESZT-BOT-TOKEN'))}"} if suti else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
        return await c.request(method, path, headers=fej, **kw)


def test_a_kabin_vegpontjai_belepve(toltott):
    app = _kabin_app(toltott["get_db"])
    for m, ut in (("GET", "/api/ui/lejaratok"), ("POST", "/api/ui/lejaratok/dont")):
        assert _run(_keres(app, m, ut, suti=False, json={})).status_code == 401, ut
    st = _run(_keres(app, "GET", "/api/ui/lejaratok")).json()
    assert len(st["lejaratok"]) == 3 and st["tipusok"]["muszaki"]
    k = [x for x in st["lejaratok"] if x["allapot"] == "kerdes"][0]
    r = _run(_keres(app, "POST", "/api/ui/lejaratok/dont", json={"id": k["id"], "muvelet": "jo"}))
    assert r.status_code == 200 and r.json()["draft_id"] and r.json()["lejarat_id"] == k["id"]
    r = _run(_keres(app, "POST", "/api/ui/lejaratok/dont", json={"id": k["id"], "muvelet": "torol"}))
    assert r.status_code == 400
    assert _run(_keres(app, "POST", "/api/ui/lejaratok/dont", json={"id": 999, "muvelet": "nem"})).status_code == 400
    allapot = _run(_keres(app, "GET", "/api/ui/allapot")).json()
    assert allapot["lejaratok"]["var"] == 3                       # két függő javaslat + az új javaslat (a kérdésből)


# ══ 11. POSTGRES (eldobható konténeren: IRATTAR_TESZT_DSN) ═════════════════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("IRATTAR_TESZT_DSN"), reason="IRATTAR_TESZT_DSN nincs (eldobható PG)")
def test_postgres_tar_es_az_adattar_szovege():
    import uuid

    import adattar
    dsn = os.environ["IRATTAR_TESZT_DSN"]
    t = I.PgTar(dsn)
    with pgtar.kapcsolat(dsn) as k:
        pgtar.sema(k, "irattar_lejarat", I.SEMA)
        k.execute("DELETE FROM irattar_lejarat")
    j = I.kinyer(KGFB, ma=MA).jeloltek[0]
    l, mi = I.rogzit(j, _irat(), tar_=t, get_db=None, most=1.0)
    assert mi == "uj" and l.id and t.azonositoval(l.id).datum == "2027-03-15"
    l2, mi2 = I.rogzit(j, _irat("feltoltes:9", "masolat.pdf"), tar_=t, get_db=None, most=2.0)
    assert l2.id == l.id and mi2 == "forras" and len(t.lista()) == 1
    k2, _ = I.rogzit(I.kinyer(SZEMELYI_KERDES, ma=MA).jeloltek[0], _irat("feltoltes:8"), tar_=t, get_db=None, most=3.0)

    def atir(r):
        r.datum = "2027-03-15"
        r.tipus = "biztositas"
        return r
    with pytest.raises(I.Utkozes):
        t.modosit_id(k2.id, atir)
    with pgtar.kapcsolat(dsn) as k:
        sor = k.execute("SELECT tipus, datum::text AS d, forras, bizonyossag, allapot FROM irattar_lejarat "
                        "WHERE id = %s", [l.id]).fetchone()
    assert sor == {"tipus": "biztositas", "d": "2027-03-15", "forras": "feltoltes:7", "bizonyossag": "biztos",
                   "allapot": "javaslat"}
    a = adattar.PgAdattar(dsn)
    doc = f"teszt:{uuid.uuid4().hex[:8]}"
    a.felvesz(adattar.Dok(doc_id=doc, forras="obsidian", cim="Bérlet", idopont=1.0,
                          tartalom="Bérleti szerződés\n\nFelmondási határidő: 2027. január 31."))
    assert "2027. január 31." in a.szoveg(doc) and "Bérleti" in a.szoveg(doc)
    a.torol_forras("obsidian")


def test_a_kliens_ismeri_a_lapot_es_szin_csak_tokenbol():
    import pathlib
    gy = pathlib.Path(I.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/lejaratok'", "'/api/ui/lejaratok/dont'", "'/api/ui/draft/dont'", "Beírom a naptárba",
                "Jó a dátum", "Más a dátum", "Nem lejárat", "tipus === 'lejaratok'", "a.lejaratok"):
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── LEJÁRATOK"):css.index("/* FABER-LAP")]
    szabalyok = resz.split("*/", 1)[1]
    assert "var(--needs)" in szabalyok and "#" not in szabalyok      # színt csak tokenből (mindkét téma)


def test_a_mar_naptarban_levo_elvetese_kimondja(kornyezet):
    g, t = kornyezet["get_db"], kornyezet["tar"]
    l, _ = I.rogzit(I.kinyer(KGFB, ma=MA).jeloltek[0], _irat(), tar_=t, get_db=g, most=1.0)
    conn = g()
    conn.execute("UPDATE action_drafts SET status = 'created' WHERE id = ?", (l.draft_id,))
    conn.commit()
    conn.close()
    r = I.dont(l.id, "nem", get_db=g, tar_=t)
    assert "már benne van" in r["uzenet"] and _draftok(g)[0]["status"] == "created"
