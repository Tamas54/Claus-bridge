"""SIGNAL-ÜZENET MÁSNAK (2026-12-02, signal_kuld.py) — a SIABOT ügynökei a Kommandant Signalján személynek vagy
csoportnak írnak, CSAK a Kommandant jóváhagyásával. Hálózat nélkül: a gépet egy hamis gép játssza a Bridge valódi
útjain (`/api/signal-gep/ki?masnak=1`, `/api/signal-gep/masnak`), a gép valódi kódját a `~/faber` tesztje őrzi.

Amit őriznek:
  1. TERVEZET, NEM KÜLDÉS: az eszköz tervezetet ír, a címzettet a gép oldja fel, küldés-tétel nincs; Leutnant-aláírás.
  2. JÓVÁHAGYÁS UTÁN A GÉP KÜLD: egy szó („mehet”), a Telegram-gomb, a kabin — a tétel aláírt, a gép pontosan azt küldi.
  3. HAMIS / LEJÁRT: az aláírás a típust is fedi; a lejárt tétel nem megy ki, és jelzés jön; a gép „alairas”-a nem küld.
  4. KÉT EGYEZÉS → VÁLASZTÁS: a „mehet” nem küld, a szám („2”) igen — annak, akit választott.
  5. CSOPORT: jóváhagyással megy, a kártya kimondja („CSOPORTBA megy … (5 tag)”); személyre jóváhagyott nem megy csoportba.
  6. EGYSZER megy ki: a dupla igen, a dupla gomb sem küld kétszer.
  7. A NÉVJEGYLISTA NEM MEGY FEL: csak a jelöltek (név + a szám utolsó 2 jegye); a teljes szám a Bridge-en sehol.
  8. CSATORNA: a „Signalon írd meg …” a `signal_kuld`-ot tölti elő, nem a `send_email`-t; nem Claude-kör nem hívhatja.
"""
from __future__ import annotations

import asyncio
import hashlib
import json

import httpx
import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Route

import api_kapu
import bizalom
import csatorna_bekotes as CB
import csatorna_signal_gep as CSG
import feldwebel
import signal_kuld as SK
import ui_kabin as ui
from feldwebel import BridgeContext, eszkoz_ut
from feldwebel import responder
from feldwebel.history import add_message, ensure_history_table

TOKEN = "123456:TESZT-BOT-TOKEN"
FEJ = {"X-Bridge-Key": hashlib.sha256(("munkas:" + TOKEN).encode()).hexdigest()}
CHAT = "42"
ZOLI = "+36301234542"
NAGY = "+36209876517"
CSALAD = "Z3JvdXAtY3NhbGFk"
KONTAKTOK = [{"nev": "Kovács Zoltán", "szam": ZOLI}, {"nev": "Anya", "szam": "+36701112299"}]
CSOPORTOK = [{"nev": "Család", "id": CSALAD, "tag": 5}, {"nev": "Munka", "id": "bXVua2E=", "tag": 12}]


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def k(monkeypatch, get_db):
    """A Bridge: hamis Telegram (kártya, push), hamis közös értesítő, memória-sor, rövid várakozások."""
    ensure_history_table(get_db)
    naplo = {"push": [], "kartya": [], "ertesit": []}

    async def push(s, *a, **kw):
        naplo["push"].append(s)

    async def gombos(szoveg, sorok):
        naplo["kartya"].append((szoveg, sorok))

    async def ertesit(szoveg):
        naplo["ertesit"].append(szoveg)

    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    monkeypatch.setitem(ui._DEPS, "bot_token", lambda: TOKEN)
    monkeypatch.setattr(SK, "_DEPS", {"get_db": get_db, "bot_token": lambda: TOKEN, "telegram_gombos": gombos,
                                      "ertesit": ertesit})
    for v in ("SIGNAL_KULD", "BIZALOM_MOD"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("SIGNAL_KULD_FELOLD_VAR_MP", "3")
    monkeypatch.setenv("SIGNAL_KULD_VAR_MP", "3")
    SK.beallit_tar(SK.MemMasnak())
    CSG.beallit_tar(CSG.MemKimeno())
    SK._FELDOLGOZVA.clear()
    yield ctx, naplo
    SK.beallit_tar(None)
    CSG.beallit_tar(None)


def _app():
    return Starlette(routes=[Route(u, fn, methods=m) for u, m, fn in CB.UTAK],
                     middleware=[Middleware(api_kapu.ApiKapuMiddleware)])


async def _keres(method, path, **kw):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=("8.8.8.8", 5)),
                                 base_url="https://t") as c:
        return await c.request(method, path, **kw)


class HamisGep:
    """A gép a Bridge útjain: felveszi a `masnak` sort, a SAJÁT listájából old fel, és csak érvényes, le nem járt
    aláírásra küld (a valódi gép szabályai: `~/faber/signal_gep.py`, a tesztje: `teszt/teszt_signal_gep.py`)."""

    def __init__(self, kontaktok=KONTAKTOK, csoportok=CSOPORTOK):
        self.kontaktok, self.csoportok = kontaktok, csoportok
        self.kuldott: list[tuple] = []
        self.felment: list[dict] = []
        self.allj = False

    @staticmethod
    def _ref(tipus, azon):
        return hashlib.sha256(f"{tipus}:{azon}".encode()).hexdigest()[:16]

    def jeloltek(self, nev, tipus):
        n = SK.ekezet_nelkul(nev)
        if tipus == "csoport":
            return [{"ref": self._ref("csoport", g["id"]), "cimke": f"{g['nev']} ({g['tag']} tag)", "cel": g["id"]}
                    for g in self.csoportok if n in SK.ekezet_nelkul(g["nev"])]
        return [{"ref": self._ref("szemely", c["szam"]), "cimke": f"{c['nev']} (…{c['szam'][-2:]})", "cel": c["szam"]}
                for c in self.kontaktok if all(any(s.startswith(q) for s in SK.ekezet_nelkul(c["nev"]).split())
                                               for q in n.split())]

    def feldolgoz(self, u):
        jel = self.jeloltek(u["nev"], u["tipus"])
        nyilt = [{"ref": j["ref"], "cimke": j["cimke"]} for j in jel]
        if u["feladat"] == "felold":
            return {"id": u["id"], "feladat": "felold",
                    "eredmeny": "egy" if len(jel) == 1 else ("tobb" if jel else "nincs"), "jeloltek": nyilt}
        k = SK.kulcs(TOKEN)
        if SK.alair(k, u["tervezet"], u["tipus"], u["nev"], u["ref"], u["szoveg_hash"], u["jovahagyva"]) != u["alairas"]:
            return {"id": u["id"], "feladat": "kuld", "eredmeny": "alairas", "hiba": "hamis aláírás"}
        if hashlib.sha256(u["szoveg"].encode()).hexdigest() != u["szoveg_hash"]:
            return {"id": u["id"], "feladat": "kuld", "eredmeny": "alairas", "hiba": "a szöveg nem egyezik"}
        cel = [j for j in jel if j["ref"] == u["ref"]] if u["ref"] else jel
        if len(cel) != 1:
            return {"id": u["id"], "feladat": "kuld", "eredmeny": "nem_egyertelmu", "jeloltek": nyilt}
        self.kuldott.append((u["tipus"], cel[0]["cel"], u["szoveg"]))
        return {"id": u["id"], "feladat": "kuld", "eredmeny": "elkuldve", "cimke": cel[0]["cimke"]}

    async def kor(self):
        r = await _keres("GET", f"{CSG.UT_KI}?varj=0&masnak=1", headers=FEJ)
        for u in r.json().get("masnak") or []:
            body = self.feldolgoz(u)
            self.felment.append(body)
            await _keres("POST", SK.UT_MASNAK, json=body, headers=FEJ)

    async def fut(self):
        while not self.allj:
            await self.kor()
            await asyncio.sleep(0.05)


async def _geppel(gep, coro):
    """A korutin a futó hamis géppel párhuzamosan."""
    t = asyncio.ensure_future(gep.fut())
    try:
        return await coro
    finally:
        gep.allj = True
        await t


def _tervezet(ctx, *, cimzett="Zoltán", szoveg="Szia Zoltán, a holnapi találkozó 10-kor marad.", tipus="szemely",
              nevben="sajat", szerep="leutnant", gep=None, modell="claude-sonnet-5-5"):
    """Egy Leutnant-kör: a Kommandant kér, a Leutnant `signal_kuld`-ot hív (a valódi kapun át)."""
    elozmeny = f"{szerep}:{CHAT}" if szerep != "feldwebel" else CHAT
    add_message(elozmeny, "user", f"írd meg Signalon {cimzett}nak, hogy marad a holnapi találkozó")
    kor = {"chat_id": elozmeny, "text": "írd meg Signalon", **({"szerep": szerep} if szerep != "feldwebel" else {})}
    hivas = responder._execute_tool(SK.ESZKOZ, {"cimzett": cimzett, "szoveg": szoveg, "tipus": tipus,
                                                "nevben": nevben}, ctx, kor=kor, modell=modell)
    out = json.loads(_run(_geppel(gep, hivas) if gep is not None else hivas))
    add_message(elozmeny, "assistant", f"Tervezet: {out.get('kerdes')}", szerep)
    return out


def _draft(get_db, did):
    return SK.draft(get_db, did)


def _kuld_sorok():
    return [s for s in SK.tar()._sorok.values() if s["feladat"] == "kuld"]


# ══ 1. TERVEZET, NEM KÜLDÉS ═══════════════════════════════════════════════════════════════════════════════════════

def test_tervezet_nem_kuld_a_cimzettet_a_gep_oldja_fel_es_leutnant_alairas(k, get_db):
    ctx, naplo = k
    gep = HamisGep()
    out = _tervezet(ctx, gep=gep)
    assert out["status"] == "tervezet" and out["feloldas"] == "egy"
    assert out["cimzett"] == "Címzett: Kovács Zoltán (…42)" and "Elküldjem?" in out["kerdes"]
    statusz, p = _draft(get_db, out["draft_id"])
    assert statusz == "pending" and p["tipus"] == "szemely" and p["ugynok"] == "leutnant"
    # a Leutnant saját nevében: az aláírás a szöveg végén (a levél aláírás-szabálya)
    assert p["szoveg"].endswith("\n\nLeutnant (Csizmadia Tamás MI-hadnagya)")
    assert out["szoveg"] == p["szoveg"]
    assert gep.kuldott == [] and _kuld_sorok() == []                 # semmi nem ment ki, küldés-tétel sincs
    assert bizalom.osztaly(SK.ESZKOZ) == "tervezet" and bizalom.osztaly(SK.MUVELET) == "kuld"
    # Telegram-kártya (a kör Telegramon jött): [Mehet] / [Mégse]
    (szoveg, sorok), = naplo["kartya"]
    assert "Signal-tervezet" in szoveg and "Kovács Zoltán (…42)" in szoveg
    assert [g["text"] for g in sorok[0]] == ["✅ Mehet", "✖ Mégse"]


def test_alairas_a_kommandant_neveben_es_nem_duplazodik():
    assert SK.alairassal("Szia!", "leutnant", "kommandant") == "Szia!\n\nCsizmadia Tamás"
    assert SK.alairassal("Szia!\n\nCsizmadia Tamás", "leutnant", "kommandant") == "Szia!\n\nCsizmadia Tamás"
    kesz = "Szia!\n\nLeutnant (Csizmadia Tamás MI-hadnagya)"
    assert SK.alairassal(kesz, "leutnant", "sajat") == kesz
    assert SK.alairassal("Szia!", "feldwebel", "sajat").endswith("Feldwebel (Csizmadia Tamás MI-asszisztense)")
    assert "Csizmadia Tamás" in SK.ESZKOZ_DEF["function"]["description"]


# ══ 2. JÓVÁHAGYÁS UTÁN A GÉP KÜLD ════════════════════════════════════════════════════════════════════════════════

def test_egy_szora_a_gep_alairt_tetelt_kap_es_pontosan_azt_kuldi(k, get_db):
    ctx, naplo = k
    gep = HamisGep()
    out = _tervezet(ctx, gep=gep)
    did = out["draft_id"]
    assert SK.var_e(get_db, CHAT)                                     # a „mehet” a Feldwebelé (nem a Faberé)
    gep2 = HamisGep()
    valasz = _run(_geppel(gep2, SK.igen_kezel(ctx, "mehet", CHAT)))
    assert gep2.kuldott == [("szemely", ZOLI, out["szoveg"])]                   # pontosan a jóváhagyott szöveg
    statusz, p = _draft(get_db, did)
    assert statusz == "created" and p["kuldes"]["allapot"] == "elkuldve"
    assert valasz.startswith("✅ Elküldtem Signalon Kovács Zoltán (…42)")
    assert "LEUTNANT" in naplo["push"][-1]
    sor, = _kuld_sorok()
    assert sor["allapot"] == "kesz" and sor["szoveg"] == ""                    # a kézbesített szöveg nem marad a soron


def test_jovahagyas_a_valodi_feldwebel_korben_llm_nelkul(k, get_db, monkeypatch):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())

    async def nincs_llm(*a, **kw):
        raise AssertionError("a jóváhagyáshoz nem kell LLM")
    monkeypatch.setattr(responder, "_call_deepseek", nincs_llm)
    gep = HamisGep()
    valasz = _run(_geppel(gep, responder.respond("mehet", CHAT)))
    assert valasz.startswith("✅ Elküldtem Signalon") and len(gep.kuldott) == 1
    assert gep.kuldott[0] == ("szemely", ZOLI, _draft(get_db, out["draft_id"])[1]["szoveg"])


def test_telegram_gomb_es_kabin_gomb(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    _, sorok = naplo["kartya"][-1]
    mehet = sorok[0][0]["callback_data"]
    assert SK.gomb_e(mehet) and len(mehet) <= 64
    hamis = mehet[:-1] + ("0" if mehet[-1] != "0" else "1")
    assert "Hamis" in _run(SK.gomb_kezel(hamis)) and _kuld_sorok() == []          # hamis gomb: semmi
    gep = HamisGep()
    assert _run(_geppel(gep, SK.gomb_kezel(mehet))).startswith("✅ Elküldtem")
    assert len(gep.kuldott) == 1
    # a kabin útja csak belépve (a süti); a második tervezet a kabin gombjával
    out2 = _tervezet(ctx, gep=HamisGep())
    r = _run(_keres("POST", SK.UT_KABIN, json={"id": out2["draft_id"], "dontes": "approve"}))
    assert r.status_code == 401 and _draft(get_db, out2["draft_id"])[0] == "pending"

    async def kabin():
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=("8.8.8.8", 5)), base_url="https://t")
        c.cookies.set(ui.SUTI_NEV, ui.suti_ertek(ui.kulcs(TOKEN)))
        async with c:
            return await c.post(SK.UT_KABIN, json={"id": out2["draft_id"], "dontes": "approve"})
    gep2 = HamisGep()
    r = _run(_geppel(gep2, kabin()))
    assert r.status_code == 200 and r.json()["uzenet"].startswith("✅ Elküldtem") and len(gep2.kuldott) == 1


def test_mcp_kliens_nem_hagyhatja_jova():
    import inspect
    from plugins import action_extract
    forras = inspect.getsource(action_extract)
    assert 'if row["kind"] == "signal":' in forras and "Signal-tervezetet ez az eszköz nem hagy jóvá" in forras


# ══ 3. HAMIS / LEJÁRT ALÁÍRÁS, KÉSŐI EREDMÉNY ═══════════════════════════════════════════════════════════════════════

#: a közös próbavektor — a gép tesztje (`~/faber/teszt/teszt_signal_gep.py`) ugyanezt várja
VEKTOR = (12, "szemely", "Zoltán", "0123456789abcdef", "a" * 64, 1764712800)
VEKTOR_ALAIRAS = "b65828df1d93e0edd4044cb9d6c79904efba831dab60d227899a49fcda131719"


def test_az_alairas_a_tipust_a_nevet_a_szoveget_es_az_idot_is_fedi():
    k = SK.kulcs(TOKEN)
    a = SK.alair(k, *VEKTOR)
    assert SK.alairando(*VEKTOR) == '["signal-masnak/1",12,"szemely","Zoltán","0123456789abcdef","' + "a" * 64 + '",1764712800]'
    assert a == VEKTOR_ALAIRAS
    for i, mas in ((1, "csoport"), (2, "Zoli"), (3, "fedcba9876543210"), (4, "b" * 64), (5, 1764712801), (0, 13)):
        v = list(VEKTOR)
        v[i] = mas
        assert SK.alair(k, *v) != a, i                                      # személyre jóváhagyott ≠ csoportba
    assert SK.alair(SK.kulcs("masik:token"), *VEKTOR) != a                  # más kulccsal más


def test_a_gep_alairas_hibaja_nem_kuld_a_tervezet_ujra_jovahagyhato(k, get_db, monkeypatch):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    monkeypatch.setitem(SK._DEPS, "bot_token", lambda: "999:MASIK-TOKEN")      # a Bridge más kulccsal írna alá
    gep = HamisGep()
    valasz = _run(_geppel(gep, SK.dont(get_db, out["draft_id"], "approve", ki="kabin")))
    assert gep.kuldott == [] and valasz["uzenet"].startswith("❌ Nem ment ki") and "hamis aláírás" in valasz["uzenet"]
    assert _draft(get_db, out["draft_id"])[0] == "pending"


def test_lejart_tetel_nem_megy_ki_es_jelez(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    r = _run(SK.dont(get_db, out["draft_id"], "approve", ki="kabin", varj=0.3))      # a gép ki van kapcsolva
    assert r["varakozik"] and r["uzenet"].startswith("⏳")
    sor, = _kuld_sorok()
    sor["jovahagyva"] -= SK.LEJARAT_S + 1                                        # 30 perc telt el
    gep = HamisGep()
    _run(gep.kor())                                                              # a gép visszajön
    assert gep.kuldott == [] and SK.tar().sor(sor["id"])["allapot"] == "lejart"
    assert naplo["ertesit"] and naplo["ertesit"][-1].startswith("⌛ Nem ment ki")
    assert _draft(get_db, out["draft_id"])[0] == "pending"                       # újra jóváhagyható


def test_kesoi_nyugta_a_kozos_ertesitore_megy(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    r = _run(SK.dont(get_db, out["draft_id"], "approve", ki="telegram-gomb", varj=0.2))
    assert r["uzenet"].startswith("⏳") and naplo["ertesit"] == []
    gep = HamisGep()
    _run(gep.kor())
    assert len(gep.kuldott) == 1 and naplo["ertesit"][-1].startswith("✅ Elküldtem Signalon Kovács Zoltán (…42)")
    assert _draft(get_db, out["draft_id"])[0] == "created"


# ══ 4. KÉT EGYEZÉS → VÁLASZTÁS ════════════════════════════════════════════════════════════════════════════════════

def test_ket_egyezes_a_mehet_nem_kuld_a_szam_igen_annak_akit_valasztott(k, get_db):
    ctx, naplo = k
    ketto = KONTAKTOK + [{"nev": "Nagy Zoltán", "szam": NAGY}]
    out = _tervezet(ctx, gep=HamisGep(ketto))
    assert out["feloldas"] == "tobb" and "1) Kovács Zoltán (…42); 2) Nagy Zoltán (…17)" in out["kerdes"]
    _, sorok = naplo["kartya"][-1]
    assert [s[0]["text"] for s in sorok] == ["→ Kovács Zoltán (…42)", "→ Nagy Zoltán (…17)", "✖ Mégse"]
    gep = HamisGep(ketto)
    v = _run(_geppel(gep, SK.igen_kezel(ctx, "mehet", CHAT)))
    assert v.startswith("Nem küldtem el") and gep.kuldott == [] and _kuld_sorok() == []
    assert _run(SK.igen_kezel(ctx, "7", CHAT)) is None                         # nincs 7. jelölt: nem dönt
    gep = HamisGep(ketto)
    v = _run(_geppel(gep, SK.igen_kezel(ctx, "a 2-es", CHAT)))
    assert v.startswith("✅ Elküldtem Signalon Nagy Zoltán (…17)") and gep.kuldott[0][1] == NAGY
    kartya = SK.kartya(_draft(get_db, out["draft_id"])[1])["signal"]
    assert [j["cimke"] for j in kartya["jeloltek"]] == ["Kovács Zoltán (…42)", "Nagy Zoltán (…17)"]


def test_nincs_talalat_kimondva_nem_kuld(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, cimzett="Bálint", gep=HamisGep())
    assert out["feloldas"] == "nincs" and "Nem találtam „Bálint”" in out["kerdes"]
    r = _run(SK.dont(get_db, out["draft_id"], "approve"))
    assert r["error"] and _kuld_sorok() == []


# ══ 5. CSOPORT ═════════════════════════════════════════════════════════════════════════════════════════════════════

def test_csoport_jovahagyassal_megy_es_a_kartya_kimondja(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, cimzett="Család", tipus="csoport", nevben="kommandant",
                    szoveg="Vasárnap 1-kor ebéd nálunk.", gep=HamisGep())
    assert out["cimzett"] == "CSOPORTBA megy: Család (5 tag)"
    assert "Többen kapják" in out["kerdes"] and "nem látja" in out["kerdes"]
    k_ = SK.kartya(_draft(get_db, out["draft_id"])[1])["signal"]
    assert k_["csoport"] and "csak küldeni tud oda" in k_["csoport_jegyzet"]
    gep = HamisGep()
    v = _run(_geppel(gep, SK.igen_kezel(ctx, "mehet", CHAT)))
    assert v.startswith("✅ Elküldtem Signalon a csoportba: Család (5 tag)")
    assert gep.kuldott == [("csoport", CSALAD, "Vasárnap 1-kor ebéd nálunk.\n\nCsizmadia Tamás")]


def test_szemelyre_kert_tervezet_csak_a_nevjegyek_kozott_keres(k, get_db):
    """Ugyanaz a név névjegyként és csoportként is: a személyre kért tervezet a csoportot nem is látja (és az aláírás
    a típust fedi: `test_az_alairas_a_tipust_…`)."""
    ctx, naplo = k
    ugyanaz = [{"nev": "Család Bt", "szam": "+36301110033"}]
    out = _tervezet(ctx, cimzett="Család", tipus="szemely", gep=HamisGep(ugyanaz))
    assert out["cimzett"] == "Címzett: Család Bt (…33)"
    gep = HamisGep(ugyanaz)
    _run(_geppel(gep, SK.igen_kezel(ctx, "mehet", CHAT)))
    assert gep.kuldott[0][:2] == ("szemely", "+36301110033")


# ══ 6. EGYSZER MEGY KI ════════════════════════════════════════════════════════════════════════════════════════════

def test_dupla_jovahagyas_egyszer_kuld(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    did = out["draft_id"]
    gep = HamisGep()

    async def ketszer():
        return await asyncio.gather(SK.dont(get_db, did, "approve", ki="kabin"),
                                    SK.dont(get_db, did, "approve", ki="telegram-gomb"))
    r1, r2 = _run(_geppel(gep, ketszer()))
    assert len(gep.kuldott) == 1 and len(_kuld_sorok()) == 1
    assert sorted([bool(r1.get("error")), bool(r2.get("error"))]) == [False, True]
    assert _run(SK.dont(get_db, did, "approve"))["error"]                       # a kész tervezet sem megy újra
    with pytest.raises(SK.MarVanKuldes):
        SK.tar().betesz("kuld", did, "Zoltán", "szemely")
    assert SK.tar().kiad() == []


# ══ 7. A NÉVJEGYLISTA NEM MEGY FEL ════════════════════════════════════════════════════════════════════════════════

def test_a_bridge_csak_a_jelolteket_kapja_teljes_szam_sehol(k, get_db):
    ctx, naplo = k
    gep = HamisGep()
    out = _tervezet(ctx, gep=gep)
    felment = json.dumps(gep.felment, ensure_ascii=False)
    assert ZOLI not in felment and "Anya" not in felment and "+36701112299" not in felment
    # a gép hibájából érkező teljes szám is kitakarva (a Bridge nem tárolja)
    s = SK.tar().betesz("felold", out["draft_id"], "Zoltán", "szemely")
    SK.tar().kiad()
    _run(_keres("POST", SK.UT_MASNAK, headers=FEJ, json={"id": s, "feladat": "felold", "eredmeny": "egy",
                                                          "jeloltek": [{"ref": "0123456789abcdef",
                                                                        "cimke": f"Kovács Zoltán ({ZOLI})"}]}))
    p = _draft(get_db, out["draft_id"])[1]
    assert ZOLI not in json.dumps(p, ensure_ascii=False) and "30123" not in json.dumps(p)
    # a gép útja csak a munkáskulccsal nyílik
    assert _run(_keres("POST", SK.UT_MASNAK, json={"id": s, "feladat": "felold", "eredmeny": "egy"})).status_code == 401
    assert api_kapu.vedett_e(SK.UT_MASNAK)


def test_a_regi_gep_nem_kap_masnak_sort(k, get_db):
    ctx, naplo = k
    SK.tar().betesz("felold", 1, "Zoltán", "szemely")
    r = _run(_keres("GET", f"{CSG.UT_KI}?varj=0", headers=FEJ))
    assert "masnak" not in r.json() and SK.tar().sor(1)["allapot"] == "var"


# ══ 8. CSATORNA: amit a Kommandant megnevez ═════════════════════════════════════════════════════════════════════

def test_signalon_ird_meg_a_signal_kuldot_tolti_elo_nem_a_send_emailt():
    kat = eszkoz_ut.szandek("Signalon írd meg Zoltánnak, hogy késem 10 percet")
    assert "signal_uzenet" in kat and "levelezes" not in kat
    uzenetek, _ = eszkoz_ut.elotoltes(kat, {"signal_kuld", "send_email", "send_file_email", "read_gmail_attachment"})
    assert uzenetek[1]["tool_reference"] == ["signal_kuld"]                     # a send_email NEM töltődik elő
    assert "signal_uzenet" in eszkoz_ut.szandek("küldd el a signalon a családnak")
    assert "levelezes" not in eszkoz_ut.szandek("küldd el a signalon a családnak")
    mind = eszkoz_ut.szandek("írd meg Signalon és e-mailben is Lacinak")
    assert {"levelezes", "signal_uzenet"} <= set(mind)
    assert "signal_uzenet" not in eszkoz_ut.szandek("írj levelet Lacinak")
    assert "signal_kuld" in eszkoz_ut.KATEGORIAK["levelezes"]["eszkozok"]       # a levelezés betöltve is hozza
    assert "Signal: `signal_kuld`" in eszkoz_ut.U_LEVEL and "NE cseréld másikra" in eszkoz_ut.U_LEVEL
    assert "e-mailt, Telegramot helyette NEM" in eszkoz_ut.U_SIGNAL
    assert "ne e-mailt" in SK.ESZKOZ_DEF["function"]["description"]
    assert "signal_kuld" in [t["function"]["name"] for t in responder.TOOLS]


def test_nem_claude_kor_es_kikapcsolva_nem_keszul_tervezet(k, get_db, monkeypatch):
    ctx, naplo = k
    out = json.loads(_run(responder._execute_tool(SK.ESZKOZ, {"cimzett": "Zoltán", "szoveg": "x", "nevben": "sajat"},
                                                  ctx, kor={"chat_id": CHAT, "text": "x"}, modell="kimi-k2")))
    assert "csak Claude-körben" in out["error"]
    monkeypatch.setenv("SIGNAL_KULD", "ki")
    out = json.loads(_run(responder._execute_tool(SK.ESZKOZ, {"cimzett": "Zoltán", "szoveg": "x", "nevben": "sajat"},
                                                  ctx, kor={"chat_id": CHAT, "text": "x"})))
    assert "ki van kapcsolva" in out["error"]
    conn = get_db()
    try:
        assert conn.execute("SELECT COUNT(*) FROM action_drafts").fetchone()[0] == 0
    finally:
        conn.close()


def test_gazda_beszelgetes_es_a_hatterkor():
    assert SK.gazda_chat("42") == "42" and SK.gazda_chat("leutnant:42") == "42"
    assert SK.gazda_chat("coordinator:42") == "42" and SK.gazda_chat("signal-gep:+36301112222") == "signal-gep:+36301112222"
    assert SK.gazda_chat("leutnant:hatter:mention") == "" and SK.gazda_chat("coordinator:ugy:5") == ""


def test_hatterkor_tervezete_a_kabinba_megy_egy_szoval_nem_dol_el(k, get_db):
    ctx, naplo = k
    kor = {"chat_id": "leutnant:hatter:recept", "text": "x", "szerep": "leutnant", "hatter": True}
    out = json.loads(_run(_geppel(HamisGep(), responder._execute_tool(
        SK.ESZKOZ, {"cimzett": "Zoltán", "szoveg": "Szia", "nevben": "sajat"}, ctx, kor=kor,
        modell="claude-sonnet-5-5"))))
    assert out["status"] == "tervezet" and naplo["kartya"] == []                 # Telegram-kártya nincs, a kabin dönt
    assert _run(SK.igen_kezel(ctx, "mehet", CHAT)) is None and _kuld_sorok() == []
    assert SK.kartya(_draft(get_db, out["draft_id"])[1])["signal"]["cimzett_sor"] == "Címzett: Kovács Zoltán (…42)"


def test_elvetes_egy_szoval(k, get_db):
    ctx, naplo = k
    out = _tervezet(ctx, gep=HamisGep())
    v = _run(SK.igen_kezel(ctx, "nem", CHAT))
    assert v.startswith("🚫 Rendben, nem küldöm el") and _draft(get_db, out["draft_id"])[0] == "rejected"
    assert _kuld_sorok() == [] and not SK.var_e(get_db, CHAT)


# ══ 9. POSTGRES (eldobható konténeren: CSATORNA_TESZT_DSN) ═══════════════════════════════════════════════════════

PG = pytest.mark.skipif(not __import__("os").environ.get("CSATORNA_TESZT_DSN"),
                        reason="CSATORNA_TESZT_DSN nincs (eldobható PG)")


@PG
def test_pg_sor_egy_kuldes_egyszeri_kiadas_lejarat_bizonytalan(monkeypatch):
    import os
    import threading
    import time as _t
    import pgtar
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["CSATORNA_TESZT_DSN"])
    SK.beallit_tar(None)
    t = SK.tar()
    assert isinstance(t, SK.PgMasnak) and t.tartos
    t.allapot()                                                     # a tábla a pgtar.sema-val magától létrejön
    with pgtar.kapcsolat() as k:
        k.execute("DELETE FROM signal_masnak")
    most = int(_t.time())
    f = t.betesz("felold", 7, "Zoltán", "szemely")
    a = t.betesz("kuld", 7, "Zoltán", "szemely", ref="0123456789abcdef", szoveg="szia", sz_hash="h",
                 jovahagyva=most, alairas="x")
    with pytest.raises(SK.MarVanKuldes):                            # tervezetenként EGY élő küldés
        t.betesz("kuld", 7, "Zoltán", "szemely", jovahagyva=most)
    kapott: list[list[dict]] = []
    sz = [threading.Thread(target=lambda: kapott.append(t.kiad())) for _ in range(2)]
    [x.start() for x in sz]
    [x.join() for x in sz]
    assert sorted(u["id"] for adag in kapott for u in adag) == [f, a] and t.kiad() == []   # egyszer adható ki
    kuld = next(u for adag in kapott for u in adag if u["feladat"] == "kuld")
    assert kuld["szoveg"] == "szia" and kuld["alairas"] == "x" and kuld["jovahagyva"] == most
    assert t.nyugta(f, allapot="kesz", eredmeny={"eredmeny": "egy"})["eredmeny"] == {"eredmeny": "egy"}
    assert t.ertesitendo(a) and not t.ertesitendo(f)                # a lezárt sorra nem kell jelzés
    s = t.nyugta(a, allapot="bukott", eredmeny={"eredmeny": "nem_ment"}, hiba="x")
    assert s["szoveg"] == "" and s["ertesitendo"] is True and t.nyugta(a, allapot="kesz", eredmeny={}) is None
    b = t.betesz("kuld", 7, "Zoltán", "szemely", jovahagyva=most - SK.LEJARAT_S - 5)        # a bukott után újra mehet
    c = t.betesz("kuld", 8, "Anna", "szemely", jovahagyva=most)
    t.kiad()                                                        # c kiadva (b lejárt, de a kiadás előtt takarít a hívó)
    with pgtar.kapcsolat() as k:
        k.execute("UPDATE signal_masnak SET kiadva = now() - interval '1 hour' WHERE id = %s", [c])
        k.execute("UPDATE signal_masnak SET allapot = 'var' WHERE id = %s", [b])
    valtozott = {s["id"]: s["allapot"] for s in t.takarit()}
    assert valtozott == {b: "lejart", c: "bizonytalan"}
    assert t.sor(b)["szoveg"] == "" and t.kiad() == []
    with pytest.raises(SK.MarVanKuldes):                            # a bizonytalan sem ismétlődik
        t.betesz("kuld", 8, "Anna", "szemely", jovahagyva=most)
    SK.beallit_tar(SK.MemMasnak())
