"""IDŐZÍTETT HÍVÁS (2026-12-06, hivas_utemezo.py) — „holnap 3-kor hívd fel Zolit, és beszéld meg vele a receptnaptár.hu
kérdéseit”. Hálózat és telefon nélkül: a gépet egy hamis gép játssza a Bridge valódi útjain (`/api/hivas-gep/ki`,
`/api/hivas-gep/nyugta`), a gép valódi kódját a `~/faber` tesztje őrzi (`teszt/teszt_hivas_gep.py`).

Amit őriznek:
  1. AZ IDŐPONT: „holnap 3-kor” = 15:00 (hívásnál délután), „fél 4” = 15:30, „reggel 7” marad, „tegnap” nem; az ablak
     08–20, azon kívül csak kifejezett órára.
  2. TERVEZET, NEM HÍVÁS: egy tömör üzenet („Holnap 15:00 …, Signalon hívom: … Téma: … Pontok: 1. … — Mehet?”), kapu-
     javaslat a pontos argumentumokkal; a gép sorába semmi nem kerül. Viber/WhatsApp, telefonszám, kevés pont: kimondva.
  3. A JÓVÁHAGYÁS KAPUJA: a modell maga nem hagyhat jóvá (csak újra kérdez); a Kommandant „mehet”-je (a valódi
     Feldwebel-körben, LLM nélkül) ütemez.
  4. A GÉP SORA: csak az esedékes, jóváhagyott hívás megy ki, egyszerre egy, csak a gép munkáskulcsával; `fut` nélkül
     a kiadás 2 perc után újra kiadható; a közben törölt hívásra a `fut` „ne hívd”-et mond.
  5. AZ EREDMÉNY: kesz → jelentés (mikor, meddig, megbeszéltük, nyitva), az átirat nem marad a Bridge-en; nem vette fel
     → egy újrapróba 15 perc múlva, aztán jelentés; nem engedélyezett, lejárt: kimondva. Néma siker nincs. Rossz vonal
     (a gép hálózatmérése tiltotta, „nem hívok:”): 5 perc múlva újra, legfeljebb 3-szor, rövid értesítéssel, külön
     számolva a „nem vette fel”-től; más `bukott` hibára továbbra sincs újrapróba.
  6. BEKÖTÉS: rejtett `hivas` kategória (a hívás szavára előtöltve), bizalmi osztályok, csak Claude-kör.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime

import httpx
import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Route

import api_kapu
import bizalom
import csatorna_bekotes as CB
import feldwebel
import hivas_utemezo as H
import llm_kapu
import ui_kabin as ui
from feldwebel import BridgeContext, eszkoz_ut
from feldwebel import responder
from feldwebel.history import add_message, ensure_history_table

TOKEN = "123456:TESZT-BOT-TOKEN"
FEJ = {"X-Bridge-Key": hashlib.sha256(("munkas:" + TOKEN).encode()).hexdigest()}
CHAT = "42"
#: vasárnap 10:00, Budapest
T0 = datetime(2026, 12, 6, 10, 0, tzinfo=H.BP).timestamp()
HOLNAP_15 = datetime(2026, 12, 7, 15, 0, tzinfo=H.BP).timestamp()
ATIRAT_TITOK = "a jelszó a kék bicikli"
PONTOK = ["Kérdezd meg, mit szól az új receptkereső oldalhoz.", "Kérdezd meg, ráér-e a hét második felében átnézni."]
TERV = {"muvelet": "terv", "kontakt": "Mányai Zoltán", "megszolitas": "Zoli", "ido": "holnap 3-kor",
        "cel": "a receptnaptár.hu honlap kérdései", "pontok": PONTOK}


def _run(c):
    return asyncio.run(c)


class Ora:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def k(monkeypatch, get_db):
    """A Bridge: hamis Telegram, hamis értesítő, hamis összegző, memória-tár, állítható óra."""
    ensure_history_table(get_db)
    naplo = {"push": [], "ertesit": [], "llm": []}

    async def push(s, *a, **kw):
        naplo["push"].append(s)

    async def ertesit(szoveg):
        naplo["ertesit"].append(szoveg)

    async def llm(system, szoveg, sema, **kw):
        naplo["llm"].append((system, szoveg, kw))
        return sema(megbeszeltuk="Csütörtökön 15-kor átnézik az oldalt; Zolinak tetszik a receptkereső.",
                    nyitva=["a domain megújításának ára"]), None

    ora = Ora()
    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    monkeypatch.setitem(ui._DEPS, "bot_token", lambda: TOKEN)
    monkeypatch.setattr(H, "_DEPS", {"get_db": get_db, "ertesit": ertesit, "llm": llm, "most": ora})
    for v in ("HIVAS_UTEMEZO", "BIZALOM_MOD"):
        monkeypatch.delenv(v, raising=False)
    H.beallit_tar(H.MemHivas())
    H.ELETJEL["utolso"] = None
    yield ctx, naplo, ora
    H.beallit_tar(None)


def _app():
    return Starlette(routes=[Route(u, fn, methods=m) for u, m, fn in CB.UTAK],
                     middleware=[Middleware(api_kapu.ApiKapuMiddleware)])


async def _keres(method, path, **kw):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=("8.8.8.8", 5)),
                                 base_url="https://t") as c:
        return await c.request(method, path, **kw)


def _terv(ctx, args=None, *, modell="claude-sonnet-5-5"):
    """Egy Feldwebel-kör: a Kommandant kér, a Feldwebel `hivas`-t hív (a valódi kapun át)."""
    add_message(CHAT, "user", "holnap 3 kor hívd fel Zolit és beszéld meg vele a receptnaptár.hu honlap kérdéseit")
    out = json.loads(_run(responder._execute_tool(H.ESZKOZ, {**TERV, **(args or {})}, ctx,
                                                   kor={"chat_id": CHAT, "text": "hívd fel Zolit"}, modell=modell)))
    if out.get("uzenet"):
        add_message(CHAT, "assistant", out["uzenet"], "feldwebel")
    return out


def _mehet(ctx, szo="mehet"):
    return _run(bizalom.igen_kezel(ctx, szo, CHAT, responder._kapu_vegrehajto(ctx, CHAT, szo)))


def _ki():
    r = _run(_keres("GET", f"{H.UT_KI}?varj=0", headers=FEJ))
    assert r.status_code == 200, r.text
    return r.json()["hivasok"]


def _nyugta(body):
    r = _run(_keres("POST", H.UT_NYUGTA, json=body, headers=FEJ))
    assert r.status_code == 200, r.text
    return r.json()


def _jovahagyott(ctx, ora, args=None):
    out = _terv(ctx, args)
    assert _mehet(ctx).startswith("✅ Megtörtént: időzített hívás jóváhagyása")
    return out["id"]


# ══ 1. AZ IDŐPONT ═════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, vart", [
    ("holnap 3-kor", "12-07 15:00"), ("Holnap 3 kor", "12-07 15:00"), ("holnap 15:00", "12-07 15:00"),
    ("ma 3-kor", "12-06 15:00"), ("csütörtökön fél 4-kor", "12-10 15:30"), ("holnap negyed 5-kor", "12-07 16:15"),
    ("holnap délután 2", "12-07 14:00"), ("holnap este 7", "12-07 19:00"), ("holnap reggel 9-kor", "12-07 09:00"),
    ("december 10-én 3-kor", "12-10 15:00"), ("2026-12-07 15:00", "12-07 15:00"), ("holnap hajnali 3-kor", "12-07 03:00"),
    ("holnap 03:00", "12-07 03:00"), ("tegnap 3-kor", None), ("jövő évben", None),
])
def test_az_idopont_hivasnal_delutan(szoveg, vart):
    t = H.ido_ertelmez(szoveg, T0)
    assert (datetime.fromtimestamp(t, tz=H.BP).strftime("%m-%d %H:%M") if t else None) == vart


def test_a_hivasi_ablak_es_a_cimke():
    assert H.ablakban(HOLNAP_15) and H.ablakban(H.ido_ertelmez("holnap 8-kor", T0))
    assert not H.ablakban(H.ido_ertelmez("holnap este 8-kor", T0))              # 20:00 már kívül
    assert not H.ablakban(H.ido_ertelmez("holnap reggel 7-kor", T0))
    assert H.ido_cimke(HOLNAP_15, T0) == "holnap 15:00 (12-07, hétfő)"


# ══ 2. TERVEZET, NEM HÍVÁS ════════════════════════════════════════════════════════════════════════════════════════

def test_tervezet_egy_tomor_uzenet_kapu_javaslattal_es_nem_hiv(k, get_db):
    ctx, naplo, ora = k
    out = _terv(ctx)
    assert out["status"] == "tervezet" and out["draft_id"]
    assert out["uzenet"].startswith("Holnap 15:00 (12-07, hétfő), Signalon hívom: Mányai Zoltán (Zoli). Téma: a "
                                    "receptnaptár.hu honlap kérdései. Pontok: 1. Kérdezd meg, mit szól")
    assert "2. Kérdezd meg, ráér-e" in out["uzenet"] and " — Mehet?" in out["uzenet"]
    assert "hívógép most nem jelentkezik" in out["uzenet"]                     # a gép nem figyel: kimondva
    s = H.tar().sor(out["id"])
    assert s["allapot"] == "tervezet" and s["ido"] == HOLNAP_15 and s["tegezo"] is True and s["max_perc"] == 15
    # a kapu-javaslat a pontos argumentumokkal vár a Kommandant szavára
    f, = bizalom.fuggo_javaslatok(get_db, CHAT)
    assert f["eszkoz"] == H.ESZKOZ and f["args"] == {"muvelet": "jovahagy", "id": out["id"]}
    assert f["kerdes"].startswith(f"Hívás #{out['id']}: holnap 15:00")
    ora.t = HOLNAP_15 + 60
    assert _ki() == []                                                         # jóváhagyás nélkül a gép nem kap semmit


def test_ablakon_kivul_csak_kifejezett_orara(k):
    ctx, _, _ = k
    out = _terv(ctx, {"ido": "holnap este 9-kor"})
    assert "error" in out and "ablakon" in out["error"] and "ablakon_kivul" in out["error"]
    out = _terv(ctx, {"ido": "holnap este 9-kor", "ablakon_kivul": True})
    assert out["status"] == "tervezet" and "ablakon kívül, mert így kérted" in out["uzenet"]


@pytest.mark.parametrize("args, resz", [
    ({"szolgaltato": "viber"}, "Viber felhasználási feltételei"),
    ({"szolgaltato": "whatsapp"}, "Cloud API Calling"),
    ({"kontakt": "+36 30 123 4567"}, "ne telefonszám"),
    ({"pontok": ["csak egy pont"]}, "legalább 2 konkrét pont"),
    ({"pontok": [f"{i}. pont" for i in range(7)]}, "legfeljebb 6 pont"),
    ({"ido": "valamikor"}, "nem értem az időpontot"),
])
def test_kimondott_elutasitasok(k, args, resz):
    ctx, _, _ = k
    out = _terv(ctx, args)
    assert resz in out["error"]
    assert H.tar().lista() == []


def test_hianyzo_kerdesek_tervezet_javaslat_nelkul_aztan_kiegeszitve(k, get_db):
    ctx, _, _ = k
    out = _terv(ctx, {"pontok": [], "hianyzik": "Nem tudom, melyek a receptnaptár.hu nyitott kérdései."})
    assert out["status"] == "tervezet_hianyos" and "draft_id" not in out
    assert "Hiányzik: Nem tudom, melyek" in out["uzenet"] and "Mehet?" not in out["uzenet"]
    assert bizalom.fuggo_javaslatok(get_db, CHAT) == []
    # a modell sem hagyhatja jóvá: előbb ki kell egészíteni
    v = json.loads(_run(H.eszkoz({"muvelet": "jovahagy", "id": out["id"]}, ctx, {"chat_id": CHAT})))
    assert "hiányzik" in v["error"]
    # a Kommandant megmondja → ugyanaz az id, most már kérdez
    out2 = _terv(ctx, {"id": out["id"], "pontok": ["1. A keresőt kérdezd.", "Mutatkozz be röviden.", "A határidőt."],
                       "hianyzik": ""})
    assert out2["status"] == "tervezet" and out2["id"] == out["id"] and out2["draft_id"]
    assert "bemutatkozás-pontot kihagytam" in out2["kihagyva"]
    assert H.tar().sor(out["id"])["pontok"] == ["A keresőt kérdezd.", "A határidőt."]


# ══ 3. A JÓVÁHAGYÁS KAPUJA ═══════════════════════════════════════════════════════════════════════════════════════

def test_a_modell_maga_nem_hagyhat_jova_a_kommandant_mehet_je_igen(k, get_db):
    ctx, naplo, ora = k
    out = _terv(ctx)
    v = json.loads(_run(H.eszkoz({"muvelet": "jovahagy", "id": out["id"]}, ctx, {"chat_id": CHAT},
                                 modell="claude-sonnet-5-5")))
    assert v["status"] == "jovahagyasra_var" and H.tar().sor(out["id"])["allapot"] == "tervezet"
    f, = bizalom.fuggo_javaslatok(get_db, CHAT)                                   # a régi javaslat elvetve: EGY kérdés
    assert f["id"] == v["draft_id"]
    valasz = _mehet(ctx)
    assert valasz.startswith("✅ Megtörtént: időzített hívás jóváhagyása — Hívás #")
    s = H.tar().sor(out["id"])
    assert s["allapot"] == "jovahagyva" and s["kovetkezo"] == HOLNAP_15
    assert s["jovahagyas"]["forras"].startswith("kapu:") and "mehet" in s["jovahagyas"]["forras"]
    assert _mehet(ctx) is None                                                   # a második „mehet”-re nincs mit


def test_jovahagyas_a_valodi_feldwebel_korben_llm_nelkul(k, monkeypatch):
    ctx, _, _ = k
    out = _terv(ctx)

    async def nincs_llm(*a, **kw):
        raise AssertionError("a jóváhagyáshoz nem kell LLM")
    monkeypatch.setattr(responder, "_call_deepseek", nincs_llm)
    valasz = _run(responder.respond("mehet", CHAT))
    assert valasz.startswith("✅ Megtörtént: időzített hívás jóváhagyása")
    assert H.tar().sor(out["id"])["allapot"] == "jovahagyva"


def test_nem_szora_nincs_hivas(k):
    ctx, _, ora = k
    out = _terv(ctx)
    assert _mehet(ctx, "nem").startswith("🚫 Rendben, nem")
    assert H.tar().sor(out["id"])["allapot"] == "tervezet"
    ora.t = HOLNAP_15 + 60
    assert _ki() == []


# ══ 4. A GÉP SORA ═════════════════════════════════════════════════════════════════════════════════════════════════

def test_csak_esedekes_egyszerre_egy_es_csak_munkaskulccsal(k):
    ctx, _, ora = k
    a = _jovahagyott(ctx, ora)
    b = _jovahagyott(ctx, ora, {"kontakt": "Varga István", "megszolitas": "Pista", "ido": "holnap 15:05"})
    assert _run(_keres("GET", f"{H.UT_KI}?varj=0")).status_code == 401           # süti / kulcs nélkül zárva
    assert _ki() == []                                                            # még nem esedékes
    ora.t = HOLNAP_15 + 400
    h, = _ki()
    assert h["id"] == a and h["kontakt"] == "Mányai Zoltán" and h["megszolitas"] == "Zoli" and h["tegezo"] is True
    assert h["pontok"] == PONTOK and h["max_perc"] == 15 and h["proba"] == 1 and h["megbizo"] == "Tamás"
    assert h["engedely"].startswith("Tamás, 2026-12-06 10:00 (jóváhagyott időzített hívás #")
    assert _ki() == []                                                            # amíg ez fut, a másik nem megy ki
    assert _nyugta({"id": a, "eredmeny": "fut"})["mehet"] is True
    _nyugta({"id": a, "eredmeny": "kesz", "perc": 3.2, "pontok": []})
    h2, = _ki()
    assert h2["id"] == b
    assert H.gep_figyel()


def test_fut_nelkuli_kiadas_ujra_kiadhato_a_torolt_hivasra_nem_hiv(k):
    ctx, _, ora = k
    a = _jovahagyott(ctx, ora)
    ora.t = HOLNAP_15
    assert [h["id"] for h in _ki()] == [a]
    ora.t += H.KIADVA_LEJAR_S + 1
    assert [h["id"] for h in _ki()] == [a]                                         # a gép nem nyugtázott: újra kiadható
    v = json.loads(_run(H.eszkoz({"muvelet": "torol", "id": a}, ctx, {"chat_id": CHAT})))
    assert v["status"] == "torolve"
    assert _nyugta({"id": a, "eredmeny": "fut"}) == {"ok": True, "talalt": False, "mehet": False}
    assert _ki() == []


# ══ 5. AZ EREDMÉNY ════════════════════════════════════════════════════════════════════════════════════════════════

def _lefut(ora, hid, eredmeny, **tobb):
    ora.t = max(ora.t, H.tar().sor(hid)["kovetkezo"])
    assert [h["id"] for h in _ki()] == [hid]
    assert _nyugta({"id": hid, "eredmeny": "fut"})["mehet"] is True
    return _nyugta({"id": hid, "eredmeny": eredmeny, "kezdes": ora.t, **tobb})


def test_kesz_jelentes_osszegzessel_az_atirat_nem_marad(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora)
    atirat = [{"t": 1, "ki": "ügynök", "szoveg": "Szia Zoli! Claus vagyok, Tamás gépi asszisztense."},
              {"t": 3, "ki": "túloldal", "szoveg": f"Szia! Tetszik a kereső. {ATIRAT_TITOK}"}]
    v = _lefut(ora, hid, "kesz", perc=4.7, koltes_usd=0.096, atirat=atirat,
               pontok=[{"sorszam": 1, "pont": PONTOK[0], "kesz": True}, {"sorszam": 2, "pont": PONTOK[1], "kesz": True}])
    assert v == {"ok": True, "talalt": True, "allapot": "kesz"}
    jel, = naplo["ertesit"]
    sorok = jel.split("\n")
    assert sorok[0] == f"☎ Hívás #{hid} — Mányai Zoltán (Zoli), Signal: lezajlott."
    assert sorok[1] == "Mikor: 12-07 15:00, 4,7 perc (0,096 USD)."
    assert sorok[2].startswith("Megbeszéltük: Csütörtökön 15-kor") and sorok[3] == "Nyitva: a domain megújításának ára"
    assert 3 <= len(sorok) <= 5
    # az összegző Claude-dal, személyes jellel, az átirat adatblokkban
    system, szoveg, kw = naplo["llm"][0]
    assert llm_kapu.SZEMELYES_JEL in szoveg and "<" in szoveg and ATIRAT_TITOK in szoveg and kw["szint"] == "kozep"
    s = H.tar().sor(hid)
    assert s["allapot"] == "kesz" and "atirat" not in s["eredmeny"] and ATIRAT_TITOK not in json.dumps(s)
    assert _nyugta({"id": hid, "eredmeny": "kesz"})["talalt"] is False               # a dupla nyugta semmit nem ír át
    assert len(naplo["ertesit"]) == 1


def test_nem_vette_fel_egy_ujraproba_15_perc_mulva_aztan_jelentes(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora)
    _lefut(ora, hid, "nem_vette_fel", ok="időtúllépés: nem vették fel")
    s = H.tar().sor(hid)
    assert s["allapot"] == "jovahagyva" and s["kovetkezo"] == HOLNAP_15 + H.UJRA_S and naplo["ertesit"] == []
    ora.t = HOLNAP_15 + 60
    assert _ki() == []                                                            # a 15 perc még nem telt le
    h = H.tar().sor(hid)
    ora.t = h["kovetkezo"]
    assert _ki()[0]["proba"] == 2
    _nyugta({"id": hid, "eredmeny": "fut"})
    _nyugta({"id": hid, "eredmeny": "nem_vette_fel", "kezdes": ora.t})
    jel, = naplo["ertesit"]
    assert jel == (f"☎ Hívás #{hid} — Mányai Zoltán (Zoli), Signal: nem vette fel (15:00, 15:15). Magától nem "
                   f"próbálom újra; szólj, ha hívjam később.")
    assert H.tar().sor(hid)["allapot"] == "nem_vette_fel" and H.tar().sor(hid)["proba"] == 2


def test_az_ujraproba_nem_lep_ki_az_ablakbol(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, {"ido": "holnap 19:50"})
    _lefut(ora, hid, "nem_vette_fel")
    assert H.tar().sor(hid)["allapot"] == "nem_vette_fel" and "nem vette fel (19:50)" in naplo["ertesit"][0]


def test_nem_engedelyezett_bukott_es_lejart_kimondva(k):
    ctx, naplo, ora = k
    a = _jovahagyott(ctx, ora)
    b = _jovahagyott(ctx, ora, {"ido": "holnap 16:00"})
    c = _jovahagyott(ctx, ora, {"ido": "holnap 17:00"})
    ora.t = HOLNAP_15
    assert [h["id"] for h in _ki()] == [a]
    _nyugta({"id": a, "eredmeny": "nem_engedelyezett", "hiba": "nincs az engedélylistán"})   # tárcsázás (fut) nélkül
    assert "NEM hívtam fel — nincs rajta a gép engedélylistáján (HANGHIVAS_ENGEDELYEZETT" in naplo["ertesit"][-1]
    _lefut(ora, b, "bukott", hiba="a signal-gep relé nem fut")
    assert "nem sikerült (12-07 16:00): a signal-gep relé nem fut. Magától nem próbálom újra." in naplo["ertesit"][-1]
    ora.t = H.tar().sor(c)["kovetkezo"] + H.KESES_S + 1                          # a gép nem jelentkezett
    assert _ki() == []
    assert H.tar().sor(c)["allapot"] == "lejart"
    assert "NEM hívtam fel — a hívógép az időpont (12-07 17:00) után 30 percig nem jelentkezett" in naplo["ertesit"][-1]
    allapot = json.loads(_run(H.eszkoz({"muvelet": "lista"}, ctx, {"chat_id": CHAT})))
    assert any(f"#{c} " in x and "elmaradt" in x for x in allapot["hivasok"])


# ── rossz vonal (Faber #41, 12-11 10:00): a gép hálózatmérése tiltotta a tárcsázást → 5 perc múlva újra, legfeljebb 3×
#: kitalált hívott (a repó nyilvános: valódi név, szám nem kerül bele)
KITALALT = {"kontakt": "Teszt Elek", "megszolitas": "Elek"}
ROSSZ_VONAL = "nem hívok: a hálózat nem mérhető (nincs válasz) (felülbírálás: --halozat-mindegy)"


def test_rossz_vonal_ujraproba_5_perc_mulva_rovid_ertesitessel(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    v = _lefut(ora, hid, "bukott", hiba=ROSSZ_VONAL)
    assert v == {"ok": True, "talalt": True, "allapot": "jovahagyva"}
    s = H.tar().sor(hid)
    assert s["kovetkezo"] == HOLNAP_15 + H.HALOZAT_UJRA_S and s["eredmeny"]["halozat_tiltas"] == 1
    assert naplo["ertesit"] == [f"☎ Hívás #{hid} — Teszt Elek: a vonal rossz volt, 15:05-kor újra próbálom."]
    ora.t = HOLNAP_15 + 60
    assert _ki() == []                                                            # az 5 perc még nem telt le
    ora.t = s["kovetkezo"]
    assert _ki()[0]["proba"] == 2
    _nyugta({"id": hid, "eredmeny": "fut"})
    _nyugta({"id": hid, "eredmeny": "kesz", "kezdes": ora.t, "perc": 2.0, "pontok": []})
    assert H.tar().sor(hid)["allapot"] == "kesz"
    assert "Mikor: 12-07 15:05, 2,0 perc, 2. próbálkozásra." in naplo["ertesit"][-1]


def test_harom_halozati_tiltas_utan_lezaras_a_probak_idejevel(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    for _ in range(H.HALOZAT_PROBA):
        _lefut(ora, hid, "bukott", hiba=ROSSZ_VONAL)
    s = H.tar().sor(hid)
    assert s["allapot"] == "bukott" and s["proba"] == 3 and s["eredmeny"]["halozat_tiltas"] == 3
    assert naplo["ertesit"][:2] == [f"☎ Hívás #{hid} — Teszt Elek: a vonal rossz volt, {o}-kor újra próbálom."
                                    for o in ("15:05", "15:10")]
    jel = naplo["ertesit"][2]
    assert len(naplo["ertesit"]) == 3
    assert jel == (f"☎ Hívás #{hid} — Teszt Elek, Signal: nem sikerült (12-07 15:10; 3 próba: 15:00, 15:05, 15:10): "
                   f"{ROSSZ_VONAL}. Magától nem próbálom újra.")
    ora.t += H.HALOZAT_UJRA_S
    assert _ki() == []                                                            # a negyedik már nem megy ki


@pytest.mark.parametrize("hiba", ["a signal-gep relé nem fut", "a hanghívás nem indult (OSError: nem hívok: x)",
                                  "signal: nem fut", ""])
def test_mas_bukott_hiba_tovabbra_sem_probalkozik_ujra(k, hiba):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    _lefut(ora, hid, "bukott", hiba=hiba)
    assert H.tar().sor(hid)["allapot"] == "bukott"
    jel, = naplo["ertesit"]
    assert "nem sikerült (12-07 15:00)" in jel and "Magától nem próbálom újra." in jel and "vonal rossz" not in jel


def test_rossz_vonal_csak_az_ablakban_es_csak_a_tarcsazas_elott(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, {**KITALALT, "ido": "holnap 19:58"})            # 20:03 már az ablakon kívül
    _lefut(ora, hid, "bukott", hiba=ROSSZ_VONAL)
    assert H.tar().sor(hid)["allapot"] == "bukott" and len(naplo["ertesit"]) == 1
    assert ROSSZ_VONAL in naplo["ertesit"][0]
    assert H.halozati_tiltas({"eredmeny": "bukott", "hiba": "✗ " + ROSSZ_VONAL})        # a gép jele előtte is
    assert not H.halozati_tiltas({"eredmeny": "nem_vette_fel", "hiba": ROSSZ_VONAL})


def test_rossz_vonal_utan_a_nem_vette_fel_ujraprobaja_megmarad(k):
    """A két újrapróba külön számol: a hálózati tiltás nem tárcsázott, a „nem vette fel” egy újrapróbája megmarad."""
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    _lefut(ora, hid, "bukott", hiba=ROSSZ_VONAL)                                   # 15:00 rossz vonal
    _lefut(ora, hid, "nem_vette_fel")                                              # 15:05 kicsöngött
    s = H.tar().sor(hid)
    assert s["allapot"] == "jovahagyva" and s["kovetkezo"] == HOLNAP_15 + H.HALOZAT_UJRA_S + H.UJRA_S
    _lefut(ora, hid, "nem_vette_fel")                                              # 15:20 megint
    assert H.tar().sor(hid)["allapot"] == "nem_vette_fel" and len(naplo["ertesit"]) == 2
    assert naplo["ertesit"][-1].endswith(": nem vette fel (15:05, 15:20). Magától nem próbálom újra; szólj, ha hívjam "
                                         "később.")


def test_hamis_nyugta_400_es_kulcs_nelkul_401(k):
    assert _run(_keres("POST", H.UT_NYUGTA, json={"id": 1, "eredmeny": "kesz"})).status_code == 401
    r = _run(_keres("POST", H.UT_NYUGTA, json={"id": 1, "eredmeny": "felrobbant"}, headers=FEJ))
    assert r.status_code == 400


# ══ 5b. ÁTÜTEMEZÉS A KOMMANDANT IDŐPONTJÁRA (Faber #42, 12-11) ════════════════════════════════════════════════════
# 12-11 16:12:21-kor (budapesti idő) a Kommandant a 16:20-as hívástervezetre (#6) a Válasz gombbal azt írta: „16:13kor
# ma”. A Feldwebel a mostani időnek vette („most 16:13 van… nem kell újraterveznem”), és a hívás nem indult el. Az
# eszköz sem segített volna: a „16:13kor ma” 39 mp-re volt előre, a Coordinator csak a percnél későbbit fogadta („nem
# értem az időpontot”), a „16:13kor”-t és a „16:15kor”-t pedig a percet órának véve holnap 13:00-ra / 15:00-ra tette.

#: péntek 16:12:21, Budapest — a Kommandant üzenetének ideje
T_PANASZ = datetime(2026, 12, 11, 16, 12, 21, tzinfo=H.BP).timestamp()


def _bp(ora, perc, mp=0, nap=11):
    return datetime(2026, 12, nap, ora, perc, mp, tzinfo=H.BP).timestamp()


@pytest.mark.parametrize("szoveg, vart", [
    ("16:13kor ma", _bp(16, 13)), ("ma 16:13", _bp(16, 13)), ("16:13kor", _bp(16, 13)), ("16:13-kor", _bp(16, 13)),
    ("16:15kor", _bp(16, 15)), ("Mehet, 17:40-kor", _bp(17, 40)),
    ("ma 16:10", T_PANASZ), ("16:12-kor", T_PANASZ),                     # pár perce elmúlt: most
    ("16:05", _bp(16, 5, nap=12)),                                        # 7 perce: a régi szabály (holnap)
    ("holnap 16:13", _bp(16, 13, nap=12)), ("ma 3-kor", None),
])
def test_a_most_koruli_ora_most_a_perc_utani_kor_nem_ora(szoveg, vart):
    assert H.ido_ertelmez(szoveg, T_PANASZ) == vart


def test_a_kommandant_idopontja_a_fuggo_tervezetre_atutemez_es_kimondja_hogy_meg_nincs_beutemezve(k, get_db):
    """A panasz tesztje: „16:13kor ma” a 16:20-as tervezetre → a tervezet 16:13-ra kerül, egy kérdés él, a „mehet”-re
    a hívás 16:13-kor megy ki. Az időpont önmagában nem jóváhagyás: addig a gép nem kap semmit, és ezt kimondja."""
    ctx, _, ora = k
    ora.t = _bp(16, 10)
    out = _terv(ctx, {"ido": "ma 16:20"})
    assert out["status"] == "tervezet" and H.tar().sor(out["id"])["ido"] == _bp(16, 20)
    ora.t = T_PANASZ
    uj = _terv(ctx, {"id": out["id"], "ido": "16:13kor ma"})
    assert uj["status"] == "tervezet" and uj["id"] == out["id"] and uj["draft_id"] != out["draft_id"]
    assert uj["uzenet"].startswith("Átütemeztem: ma 16:13 (eddig ma 16:20). Még nem ütemeztem be: a „mehet”-ed "
                                   "indítja. Ma 16:13, Signalon hívom: Mányai Zoltán (Zoli).")
    assert uj["atutemezve"] == {"eddig": "ma 16:20", "uj": "ma 16:13"}
    assert uj["most"] == "2026-12-11 16:12, Budapest (a rendszeróra)"
    assert H.tar().sor(out["id"])["ido"] == _bp(16, 13)
    f, = bizalom.fuggo_javaslatok(get_db, CHAT)                          # a régi (16:20-as) kérdés elvetve: EGY él
    assert f["id"] == uj["draft_id"] and f["kerdes"].startswith(f"Hívás #{out['id']}: ma 16:13")
    ora.t = _bp(16, 13, 5)
    assert _ki() == []                                                    # jóváhagyás nélkül nem hív
    ora.t = _bp(16, 12, 40)
    assert _mehet(ctx).startswith("✅ Megtörtént: időzített hívás jóváhagyása")
    s = H.tar().sor(out["id"])
    assert s["allapot"] == "jovahagyva" and s["kovetkezo"] == _bp(16, 13)
    ora.t = _bp(16, 12, 50)
    assert _ki() == []                                                    # 16:13 előtt még nem
    ora.t = _bp(16, 13)
    h, = _ki()
    assert h["id"] == out["id"] and h["kontakt"] == "Mányai Zoltán"       # 16:13-kor megy ki


def test_azonos_idopontnal_nincs_atutemezes_szoveg(k):
    ctx, _, ora = k
    out = _terv(ctx)
    uj = _terv(ctx, {"id": out["id"], "pontok": PONTOK + ["Kérdezd meg, mikor ér rá jövő héten."]})
    assert "atutemezve" not in uj and not uj["uzenet"].startswith("Átütemeztem")


def test_a_most_koruli_idopont_is_csak_5_percig_hagyhato_jova(k):
    ctx, _, ora = k
    ora.t = T_PANASZ
    out = _terv(ctx, {"ido": "16:13kor ma"})
    ora.t = _bp(16, 13) + H.MOST_TURES_S + 1
    assert "már elmúlt" in _mehet(ctx)                                   # kimondva, nem némán holnapra
    assert H.tar().sor(out["id"])["allapot"] == "tervezet"


def test_az_utmutato_az_idopontot_atutemezesnek_mondja():
    assert "ÁTÜTEMEZÉS" in H.UTMUTATO and "`terv` ugyanazzal az `id`-vel" in H.UTMUTATO
    assert "ugyanazzal az `id`-vel" in H.ESZKOZ_DEF["function"]["description"]


# ══ 6. BEKÖTÉS ════════════════════════════════════════════════════════════════════════════════════════════════════

def test_bekotes_kategoria_szandek_osztaly_es_csak_claude(k):
    ctx, _, _ = k
    assert eszkoz_ut.REJTETT_KATEGORIAK["hivas"]["eszkozok"] == ("hivas",)
    assert "hivas" in eszkoz_ut.REJTETT_KATEGORIAK["hivas"]["utmutato"]
    for szoveg in ("Holnap 3 kor hívd fel Zolit és beszéld meg vele a receptnaptár.hu honlap kérdéseit",
                   "telefonálj Pistának", "csörögj rá Andrisra holnap", "a hívás holnap 3-kor legyen",
                   "mi lett a hívással?", "felhívtad Esztert?"):
        assert H.szandek(szoveg), szoveg
    for szoveg in ("az API-hívás lassú", "függvényhívás", "hívd meg a függvényt", "mi a helyzet a forinttal?"):
        assert not H.szandek(szoveg), szoveg
    assert {m: bizalom.osztaly("hivas", {"muvelet": m}) for m in H.MUVELETEK} == {
        "terv": "tervezet", "jovahagy": "kuld", "lista": "olvas", "allapot": "olvas", "torol": "ir"}
    assert bizalom.ismert("hivas")
    out = _terv(ctx, modell="deepseek-ai/DeepSeek-V4-Pro")
    assert "Claude" in out["error"] and not H.tartalom(H.ESZKOZ, json.dumps(out))
    assert H.tartalom(H.ESZKOZ, json.dumps(_terv(ctx), ensure_ascii=False))


def test_kikapcsolva_semmi(k, monkeypatch):
    ctx, _, ora = k
    a = _jovahagyott(ctx, ora)
    monkeypatch.setenv("HIVAS_UTEMEZO", "ki")
    ora.t = HOLNAP_15
    assert _ki() == []
    assert "ki van kapcsolva" in _terv(ctx)["error"]
    monkeypatch.delenv("HIVAS_UTEMEZO")
    assert [h["id"] for h in _ki()] == [a]


# ══ 7. POSTGRES (eldobható konténeren: CSATORNA_TESZT_DSN) ═══════════════════════════════════════════════════════

PG = pytest.mark.skipif(not __import__("os").environ.get("CSATORNA_TESZT_DSN"),
                        reason="CSATORNA_TESZT_DSN nincs (eldobható PG)")


@PG
def test_pg_tar_ugyanazt_tudja(monkeypatch):
    import os
    import threading
    import pgtar
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["CSATORNA_TESZT_DSN"])
    ora = Ora(T0)
    monkeypatch.setattr(H, "_DEPS", {"most": ora})
    H.beallit_tar(None)
    t = H.tar()
    assert isinstance(t, H.PgHivas) and t.tartos
    t.allapot()
    with pgtar.kapcsolat() as kk:
        kk.execute("DELETE FROM hivas_terv")
    adat = {"kontakt": "Mányai Zoltán", "megszolitas": "Zoli", "tegezo": True, "cel": "téma", "pontok": PONTOK,
            "hianyzik": "", "ido": HOLNAP_15, "szolgaltato": "signal", "max_perc": 15, "ablakon_kivul": False,
            "chat": CHAT}
    a, b = t.uj(adat), t.uj({**adat, "kontakt": "Varga István", "ido": HOLNAP_15 + 300})
    assert t.legutobbi_tervezet()["id"] == b and t.sor(a)["pontok"] == PONTOK and t.sor(a)["ido"] == HOLNAP_15
    assert t.frissit_terv(a, {"cel": "új téma"})["cel"] == "új téma"
    t.javaslat(a, 77)
    assert t.jovahagy(a, {"forras": "kapu:x", "ido": T0}, HOLNAP_15)["jovahagyas"] == {"javaslat": 77,
                                                                                       "forras": "kapu:x", "ido": T0}
    assert t.jovahagy(a, {}, HOLNAP_15) is None                                  # egyszer
    t.jovahagy(b, {"ido": T0}, HOLNAP_15 + 300)
    assert t.kiad(HOLNAP_15 - 10) == []
    kapott: list[list[dict]] = []
    sz = [threading.Thread(target=lambda: kapott.append(t.kiad(HOLNAP_15 + 400))) for _ in range(2)]
    [x.start() for x in sz]
    [x.join() for x in sz]
    assert [h["id"] for adag in kapott for h in adag] == [a]                    # egyszerre egy, egyszer
    assert t.fut(a)["proba"] == 1 and t.fut(a) is None
    assert t.ujraprobal(a, HOLNAP_15 + 900, {"eredmeny": "nem_vette_fel"})["allapot"] == "jovahagyva"
    assert [h["id"] for h in t.kiad(HOLNAP_15 + 400)] == [b]
    with pgtar.kapcsolat() as kk:                                                 # b kiadva 3 perce, fut nélkül
        kk.execute("UPDATE hivas_terv SET kiadva = kiadva - interval '3 minutes' WHERE id = %s", [b])
    assert t.takarit(HOLNAP_15 + 400) == [] and t.sor(b)["allapot"] == "jovahagyva"
    lejart = t.takarit(HOLNAP_15 + 300 + H.KESES_S + 5)
    assert [s["id"] for s in lejart] == [b] and lejart[0]["allapot"] == "lejart"
    t.kiad(HOLNAP_15 + 900)
    t.fut(a)
    s = t.lezar(a, "kesz", {"eredmeny": "kesz", "perc": 3.0})
    assert s["allapot"] == "kesz" and s["eredmeny"]["perc"] == 3.0 and t.lezar(a, "bukott", {}) is None
    assert t.torol(a) is None and t.allapot()["hivasok"] == {"kesz": 1, "lejart": 1}
    H.beallit_tar(H.MemHivas())


# ══ 8. LEÁLLÍTÁS SZÓBAN (Faber #43, 12-11) ═══════════════════════════════════════════════════════════════════════
# 12-11 18:22: a „☎ Hívás #7 — …: a vonal rossz volt, 18:25-kor újra próbálom.” értesítésre a „Nem kell” a modellhez ment
# (Haiku, eszköz nélkül), a #7 élve maradt, 18:25-kor újra próbált, és 18:30-ra újabb próba ment. A tagadás most a
# kódban dől el, LLM nélkül: a hívás és minden függő próbája leáll, egy sor megerősítés, a hívott függő hívásai felajánlva.

def _valasz(sajat: str, idezet: str) -> str:
    """A Telegram „Válasz” gombjával küldött üzenet, ahogy a Feldwebelhez ér (server._valasz_idezettel)."""
    return f"{sajat}{bizalom.IDEZET_ELOTAG}{idezet}»)"


def _respond_llm_nelkul(monkeypatch, szoveg: str) -> str:
    async def nincs_llm(*a, **kw):
        raise AssertionError("a hívás leállításához nem kell LLM")
    monkeypatch.setattr(responder, "_call_deepseek", nincs_llm)
    return _run(responder.respond(szoveg, CHAT))


@pytest.mark.parametrize("szoveg", ["Nem kell", "Állítsd meg, nem kell", "ne", "Állj!", "ne hívd újra",
                                    "nem kell újra hívni", "Mondd le", "most már ne", "hagyd, köszi", "👎", "STOP"])
def test_leallito_szavak(szoveg):
    assert H.leallito(szoveg), szoveg


@pytest.mark.parametrize("szoveg", ["Nem, hívd újra", "ne 18:25-kor, hanem 19-kor", "nem vette fel?", "ok", "mehet",
                                    "Nem vette fel", "ne most, majd később", "", "igen", "hívd újra"])
def test_nem_leallito_szavak_a_modellhez_mennek(szoveg):
    assert not H.leallito(szoveg), szoveg


def test_ertesitesre_adott_nem_kell_azonnal_leallit_es_felajanlja_a_fuggot(k, monkeypatch, get_db):
    """A 12-11-i eset: rossz vonal → „…15:05-kor újra próbálom.” → „Nem kell” (válaszként) → azonnal leállítva, a
    15:05-ös próba nem megy ki; ugyanannak a hívottnak a függő tervezete felajánlva, a „töröld” törli (a kapu-javaslatát
    is elveti)."""
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    regi = _terv(ctx, {**KITALALT, "ido": "holnap 16:00"})                       # a #6-os tervezet mintája
    assert regi["status"] == "tervezet" and regi.get("draft_id")
    _lefut(ora, hid, "bukott", hiba=ROSSZ_VONAL)
    ertesites, = naplo["ertesit"]
    assert ertesites == f"☎ Hívás #{hid} — Teszt Elek: a vonal rossz volt, 15:05-kor újra próbálom."

    valasz = _respond_llm_nelkul(monkeypatch, _valasz("Nem kell", ertesites))
    elso, masodik = valasz.split("\n")
    assert elso == f"☎ Hívás #{hid} — Teszt Elek: leállítva, nem hívom újra."
    assert masodik == (f"Teszt Elek hívása még függ: #{regi['id']} (tervezet, ma 16:00). Ha ezt is töröljem, "
                       f"válaszolj erre: „töröld”.")
    s = H.tar().sor(hid)
    assert s["allapot"] == "torolve" and s["jovahagyas"]["leallitva"]
    assert "FELDWEBEL" in naplo["push"][-1] and "leállítva, nem hívom újra." in naplo["push"][-1]
    ora.t = s["kovetkezo"] + 1
    assert _ki() == []                                                            # a 15:05-ös próba nem megy ki
    assert len(naplo["ertesit"]) == 1                                             # és nincs újabb „újra próbálom”
    assert H.tar().sor(regi["id"])["allapot"] == "tervezet"                       # a #6 csak felajánlva, nem törölve

    # a „töröld” a megerősítésre (a Feldwebel fejlécével idézve) a felajánlott tervezetet törli
    valasz2 = _respond_llm_nelkul(monkeypatch, _valasz("töröld", f"🪖 FELDWEBEL\n\n{valasz}"))
    assert valasz2 == f"☎ Hívás #{regi['id']} — Teszt Elek: törölve, nem hívom fel."
    assert H.tar().sor(regi["id"])["allapot"] == "torolve"
    conn = get_db()
    try:
        st = conn.execute("SELECT status FROM action_drafts WHERE id = ?", (regi["draft_id"],)).fetchone()["status"]
    finally:
        conn.close()
    assert st == "rejected"                                                       # a kabinban sem hagyható jóvá

    # a második „nem kell” csak megerősít (idempotens), nincs mit felajánlani
    valasz3 = _respond_llm_nelkul(monkeypatch, _valasz("Állítsd meg, nem kell", ertesites))
    assert valasz3 == f"☎ Hívás #{hid} — Teszt Elek: már le van állítva, nem hívom újra."


@pytest.mark.parametrize("vege, allapot, jelentes", [("bukott", "torolve", False), ("nem_vette_fel", "torolve", False),
                                                     ("kesz", "kesz", True)])
def test_futo_hivas_leallitasa_utan_nincs_ujraproba(k, monkeypatch, vege, allapot, jelentes):
    """A tagadás a tárcsázás közben (`fut`) érkezik: a hívást innen nem tesszük le, de újrapróba nincs; ha mégis
    lezajlott, a rendes jelentés megy, különben csendben lezárul (a „leállítva” sor már kiment)."""
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    ora.t = HOLNAP_15
    assert [h["id"] for h in _ki()] == [hid]
    assert _nyugta({"id": hid, "eredmeny": "fut"})["mehet"] is True
    idezet = f"☎ Hívás #{hid} — Teszt Elek: a vonal rossz volt, 15:00-kor újra próbálom."
    valasz = _respond_llm_nelkul(monkeypatch, _valasz("Állj", idezet))
    assert valasz == f"☎ Hívás #{hid} — Teszt Elek: leállítva, nem hívom újra. {H.FUT_JEGYZET}"
    assert H.tar().sor(hid)["allapot"] == "fut"
    tobb = {"hiba": ROSSZ_VONAL} if vege == "bukott" else {"perc": 1.0, "pontok": []} if vege == "kesz" else {}
    _nyugta({"id": hid, "eredmeny": vege, "kezdes": ora.t, **tobb})
    assert H.tar().sor(hid)["allapot"] == allapot
    ora.t += H.UJRA_S + 1
    assert _ki() == []
    assert len(naplo["ertesit"]) == (1 if jelentes else 0)
    if jelentes:
        assert naplo["ertesit"][0].startswith(f"☎ Hívás #{hid} — Teszt Elek, Signal: lezajlott.")


def test_a_feldwebel_torol_eszkoze_a_futot_is_leallitja(k):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    ora.t = HOLNAP_15
    _ki()
    _nyugta({"id": hid, "eredmeny": "fut"})
    v = json.loads(_run(H.eszkoz({"muvelet": "torol", "id": hid}, ctx, {"chat_id": CHAT})))
    assert v["status"] == "leallitva" and H.FUT_JEGYZET in v["uzenet"]
    _nyugta({"id": hid, "eredmeny": "bukott", "hiba": ROSSZ_VONAL, "kezdes": ora.t})
    assert H.tar().sor(hid)["allapot"] == "torolve" and naplo["ertesit"] == []
    ora.t += H.HALOZAT_UJRA_S + 1
    assert _ki() == []


def test_lezart_hivasra_a_nem_kell_csak_megerosit(k, monkeypatch):
    ctx, naplo, ora = k
    hid = _jovahagyott(ctx, ora, KITALALT)
    _lefut(ora, hid, "nem_vette_fel")
    _lefut(ora, hid, "nem_vette_fel")
    jel, = naplo["ertesit"]
    valasz = _respond_llm_nelkul(monkeypatch, _valasz("nem kell", jel))
    assert valasz == f"☎ Hívás #{hid} — Teszt Elek: már lezárult (nem vette fel), nem hívom újra."
    assert H.tar().sor(hid)["allapot"] == "nem_vette_fel"


def test_ami_nem_hivas_ertesites_vagy_nem_tagadas_az_a_modelle(k):
    ertesites = "☎ Hívás #7 — Teszt Elek: a vonal rossz volt, 18:25-kor újra próbálom."
    assert H.szobeli_ertelmez(_valasz("Nem kell", ertesites)) == {"hivas": 7, "muvelet": "leallit"}
    assert H.szobeli_ertelmez(_valasz("Nem, hívd újra 19-kor", ertesites)) is None          # átütemezés: a modellé
    assert H.szobeli_ertelmez("Nem kell") is None                                           # idézet nélkül
    assert H.szobeli_ertelmez(_valasz("Nem kell", "🪖 FELDWEBEL\n\nA levelet elküldtem.")) is None
    assert H.szobeli_ertelmez(_valasz("töröld", ertesites)) == {"hivas": 7, "muvelet": "leallit"}  # nincs felajánlás
    assert H.szobeli_ertelmez(_valasz("igen", ertesites)) is None
    # a tervezet-kérdés („… — Mehet?”) nem hívás-értesítés: a „nem” arra a kapu úton megy (test_nem_szora_nincs_hivas)
    assert H.szobeli_ertelmez(_valasz("nem", "Holnap 15:00 (12-07, hétfő), Signalon hívom: Teszt Elek. — Mehet?")) is None


def test_kikapcsolva_a_szobeli_leallitas_sem_fut(k, monkeypatch):
    ctx, _, _ = k
    monkeypatch.setenv("HIVAS_UTEMEZO", "ki")
    assert _run(H.szobeli_kezel(ctx, _valasz("Nem kell", "☎ Hívás #1 — Teszt Elek: x"), CHAT)) is None


@PG
def test_pg_leallitas(monkeypatch):
    import os
    import pgtar
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["CSATORNA_TESZT_DSN"])
    monkeypatch.setattr(H, "_DEPS", {"most": Ora(T0)})
    H.beallit_tar(None)
    t = H.tar()
    assert isinstance(t, H.PgHivas)
    t.allapot()
    with pgtar.kapcsolat() as kk:
        kk.execute("DELETE FROM hivas_terv")
    adat = {"kontakt": "Teszt Elek", "megszolitas": "", "tegezo": True, "cel": "téma", "pontok": PONTOK,
            "hianyzik": "", "ido": HOLNAP_15, "szolgaltato": "signal", "max_perc": 15, "ablakon_kivul": False,
            "chat": CHAT}
    a, b = t.uj(adat), t.uj({**adat, "ido": HOLNAP_15 + 600})
    t.jovahagy(a, {"ido": T0}, HOLNAP_15)
    t.jovahagy(b, {"ido": T0}, HOLNAP_15 + 600)
    t.kiad(HOLNAP_15 + 1)
    t.fut(a)
    s = t.leallit(a, T0)                                                          # futó: marad, jelet kap
    assert s["allapot"] == "fut" and s["jovahagyas"]["leallitva"] == T0
    assert t.ujraprobal(a, HOLNAP_15 + 300, {"eredmeny": "bukott"}) is None       # a jelre nem ütemez
    assert t.leallit(b, T0)["allapot"] == "torolve"                               # függő: törölve
    assert t.lezar(a, "torolve", {"eredmeny": "bukott", "leallitva": True})["allapot"] == "torolve"
    assert t.leallit(a) is None and t.leallit(b) is None                          # lezárt: nincs mit
    H.beallit_tar(H.MemHivas())
