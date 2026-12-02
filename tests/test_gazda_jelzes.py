"""GAZDA-JELZÉS és KABIN-JELZÉS (2026-12-02) — a bizalmi kapu szűk kivétele, mindkét irányban őrizve.

Amit őriznek:
  1. A KIVÉTEL ÁLL: élesítetlen kapuval (`BIZALOM_MOD` árnyék) a gépi sablonú, tartalom nélküli jelzés kimegy a
     Kommandant saját ntfy-témájára — a valódi `csatorna_bekotes.kuldhet` kapu mellett, a Hermes ntfy-illesztőn át.
  2. A KAPU MARAD minden másra: a modell szövege (`kuld`), más címzett, más csatorna, kikapcsolt csatorna-kapcsoló,
     eltérő kiadási téma, hamisított jelzés-objektum, a közös értesítő (`ertesit` → Telegram) — a szolgáltatóhoz
     kérés sem megy.
  3. A jelzés szövege nem adható át: ismeretlen sablon és szabad szöveg a nézetben → hiba.
  4. KABIN-JELZÉS: a kör vége után `KABIN_JELZES_MP` múlva EGY jelzés, ha nincs olvasás-nyugta; nyugtával semmi;
     körönként egyszer; alapból KI; hibás körnél a hiba-sablon; a nyugta útja hitelesít.
  5. A témanév 32 jeles véletlen; a kabin Csatornák-kártyája kimondja: bejövő zárva, a jelzés állása.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastmcp import FastMCP          # a gyűjtéskor: az import a valódi httpx.AsyncClient-et látja (nem a hamisat)

import atvett  # noqa: F401
import csatorna_bekotes as CB
import csatorna_hermes as CH
import csatorna_naplo
import csatornak
import gazda_jelzes as GJ
import kabin_jelzes as KJ
from atvett.hermes_agent.gateway import _kompat
from openjarvis.channels._stubs import BaseChannel, ChannelStatus

ValodiKliens = httpx.AsyncClient
TEMA = "a" * 20 + "titkostema12"
TOKEN = "123456:TESZT-BOT-TOKEN"


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch, tmp_path):
    for k in ("CSATORNAK", "BIZALOM_MOD", "ERTESITES_CSATORNA", "NTFY_TOPIC", "NTFY_SERVER_URL", "NTFY_TOKEN",
              "NTFY_PUBLISH_TOPIC", "BRIDGE_PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN", "KABIN_JELZES", "KABIN_JELZES_MP"):
        monkeypatch.delenv(k, raising=False)
    for n in ("NTFY", "X"):
        for v in ("KULDES", "ENGEDETT", "GAZDA", "ILLESZTO"):
            monkeypatch.delenv(f"CSATORNA_{n}_{v}", raising=False)
    monkeypatch.setenv("CSATORNA_MEDIA_KONYVTAR", str(tmp_path / "media"))
    _kompat.atfedes_torol()
    CB.beallit_kozpont(None, None)
    tg_elotte = dict(CB._TG)
    KJ._UTOLSO.update(ido=None, ok=None, ok_szoveg="")
    yield
    CB._TG.clear()
    CB._TG.update(tg_elotte)
    CB.beallit_kozpont(None, None)
    _kompat.atfedes_torol()


def _ntfy(monkeypatch, kod: int = 200):
    """Hamis ntfy-szolgáltató: minden POST a naplóba (út, törzs, fejlécek); GET-et nem várunk (nincs bejövő)."""
    naplo = {"post": [], "get": 0}

    async def kezelo(req: httpx.Request):
        if req.method == "GET":
            naplo["get"] += 1
            return httpx.Response(200, content=b"")
        naplo["post"].append((req.url.path, req.content.decode(), dict(req.headers)))
        return httpx.Response(kod, json={"id": f"ki{len(naplo['post'])}"})

    def gyar(*a, **kw):
        kw.pop("limits", None)
        kw["transport"] = httpx.MockTransport(kezelo)
        return ValodiKliens(*a, **kw)
    monkeypatch.setattr(httpx, "AsyncClient", gyar)
    return naplo


def _alap(monkeypatch, *, kuldes: bool = True):
    monkeypatch.setenv("NTFY_TOPIC", TEMA)
    monkeypatch.setenv("NTFY_SERVER_URL", "https://ntfy.example")
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.example")
    if kuldes:
        monkeypatch.setenv("CSATORNA_NTFY_KULDES", "1")


async def _kozpont():
    """A valódi kapuval (`csatorna_bekotes.kuldhet`) — a bizalmi kapu árnyékban (alap)."""
    kp = csatornak.Kozpont(lambda *a: None, kuldhet=CB.kuldhet, sajat_nyom=False, naplo=csatorna_naplo.MemNaplo())
    allapot = await kp.indit_async(["ntfy"], osztalyok=CH.osztalyok(["ntfy"]))
    assert "ntfy" in allapot["elo"], allapot
    return kp


# ══ 1. A KIVÉTEL ÁLL ═════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kapu_nem_eles_megis_a_gazda_jelzes_kimegy_sablonbol_cimmel_linkkel(monkeypatch):
    _alap(monkeypatch)
    naplo = _ntfy(monkeypatch)

    async def menet():
        kp = await _kozpont()
        assert not CB.kuldhet("ntfy")                                     # a kapu zárva (árnyék)
        ok, hiba = await kp.jelez("ntfy", TEMA, GJ.Jelzes("kabin_kesz", "feldwebel"))
        assert (ok, hiba) == (True, "")
        assert kp.jelzesek == 1 and kp.csatornak["ntfy"].adapter.utolso_http_kod == 200
        await kp.csatornak["ntfy"].adapter.disconnect()
    asyncio.run(menet())
    assert len(naplo["post"]) == 1 and naplo["get"] == 0
    ut, torzs, fej = naplo["post"][0]
    assert ut == f"/{TEMA}" and torzs == "Kész a válasz a kabinban · Claus"
    assert fej["title"] == "Claus" and fej["click"] == "https://bridge.example/app/?nezet=ugynok&ugynok=feldwebel"


def test_a_gazda_jelzes_kuld_a_futo_kozpontot_hasznalja_es_nelkule_kimondja(monkeypatch):
    _alap(monkeypatch)
    naplo = _ntfy(monkeypatch)

    async def menet():
        assert await GJ.kuld(GJ.Jelzes("kabin_kesz")) == (False, "az ntfy csatorna nem él (CSATORNAK=ntfy kell)")
        kp = await _kozpont()
        CB.beallit_kozpont(kp, None)
        r = await GJ.kuld(GJ.Jelzes("kabin_kesz"))
        await kp.csatornak["ntfy"].adapter.disconnect()
        return r
    assert asyncio.run(menet()) == (True, "")
    assert [p[1] for p in naplo["post"]] == ["Kész a válasz a kabinban · Claus"]
    assert naplo["post"][0][2]["click"] == "https://bridge.example/app/"


# ══ 2. A KAPU MARAD MINDEN MÁSRA ═════════════════════════════════════════════════════════════════════════════════

def test_a_modell_szovege_mas_cimzett_es_kikapcsolt_kapcsolo_nem_megy_ki(monkeypatch):
    _alap(monkeypatch)
    naplo = _ntfy(monkeypatch)

    async def menet():
        kp = await _kozpont()
        assert await kp.kuld("ntfy", TEMA, "A naptárad holnap: orvos 9-kor") is False      # szabad szöveg: a kapu
        ok, hiba = await kp.jelez("ntfy", "masik-tema", GJ.Jelzes("kabin_kesz"))           # más címzett
        assert not ok and hiba == "nincs élesítve"
        monkeypatch.setenv("CSATORNA_NTFY_KULDES", "0")
        assert (await kp.jelez("ntfy", TEMA, GJ.Jelzes("kabin_kesz")))[0] is False        # kapcsoló ki
        monkeypatch.setenv("CSATORNA_NTFY_KULDES", "1")
        monkeypatch.setenv("NTFY_PUBLISH_TOPIC", "idegen-tema")                             # más kiadási téma
        assert (await kp.jelez("ntfy", TEMA, GJ.Jelzes("kabin_kesz")))[0] is False
        monkeypatch.delenv("NTFY_PUBLISH_TOPIC")
        assert kp.jelzesek == 0
        await kp.csatornak["ntfy"].adapter.disconnect()
    asyncio.run(menet())
    assert naplo["post"] == []                                              # a szolgáltatóhoz kérés sem ment


def test_hamisitott_jelzes_objektum_nem_viheti_ki_a_modell_szoveget(monkeypatch):
    _alap(monkeypatch)
    naplo = _ntfy(monkeypatch)

    class Hamis(GJ.Jelzes):
        def szoveg(self):
            return "a Kommandant levelének tartalma"

    rossz = GJ.Jelzes("kabin_kesz")
    object.__setattr__(rossz, "sablon", "szabad szöveg")                  # a fagyasztott mező kicserélve

    async def menet():
        kp = await _kozpont()
        assert (await kp.jelez("ntfy", TEMA, Hamis("kabin_kesz")))[0] is False
        assert (await kp.jelez("ntfy", TEMA, rossz))[0] is False
        await kp.csatornak["ntfy"].adapter.disconnect()
    asyncio.run(menet())
    assert naplo["post"] == []
    assert GJ.szabad("ntfy", TEMA, "Kész a válasz a kabinban · Claus") == (
        False, "a szöveg nem gépi jelzés-sablonból jön")


class _Masik(BaseChannel):
    channel_id = "x"

    def __init__(self):
        self.kuldve = []

    def connect(self): ...
    def disconnect(self): ...
    def status(self): return ChannelStatus.CONNECTED
    def list_channels(self): return []
    def on_message(self, handler): ...

    def send(self, channel, content, *, conversation_id="", metadata=None):
        self.kuldve.append((channel, content))
        return True


def test_mas_csatornan_a_jelzes_sem_megy_kapu_nelkul(monkeypatch):
    monkeypatch.setenv("CSATORNA_X_KULDES", "1")
    kp = csatornak.Kozpont(lambda *a: None, kuldhet=CB.kuldhet, sajat_nyom=False, naplo=csatorna_naplo.MemNaplo())
    kp.felvesz("x", _Masik())
    ok, hiba = asyncio.run(kp.jelez("x", "gazda", GJ.Jelzes("kabin_kesz")))
    assert not ok and kp.csatornak["x"].kuldve == []
    assert GJ.szabad("x", "gazda", GJ.Jelzes("kabin_kesz"))[1] == "a x nem a Kommandant saját jelzőcsatornája"


def test_eles_kapuval_a_rendes_kuldes_megy_a_kivetel_nem_bovit_semmit(monkeypatch):
    """Az élesített kapu útja változatlan: a `kuld` (bármely szöveg) akkor megy, ha a kapu ÉS a kapcsoló engedi."""
    _alap(monkeypatch)
    monkeypatch.setenv("BIZALOM_MOD", "el")
    naplo = _ntfy(monkeypatch)

    async def menet():
        kp = await _kozpont()
        assert await kp.kuld("ntfy", TEMA, "jelentés")
        await kp.csatornak["ntfy"].adapter.disconnect()
    asyncio.run(menet())
    assert [p[1] for p in naplo["post"]] == ["jelentés"]


def test_a_kozos_ertesito_elesitetlen_kapuval_telegramra_megy_nem_ntfy_re(monkeypatch):
    _alap(monkeypatch)
    monkeypatch.setenv("ERTESITES_CSATORNA", "ntfy")
    naplo = _ntfy(monkeypatch)
    tg = []

    async def telegram(s):
        tg.append(s)
    CB.beallit(telegram=telegram, telegram_szigoru=telegram)

    async def menet():
        kp = await _kozpont()
        CB.beallit_kozpont(kp, None)
        r = await CB.ertesit("<b>NACHTSCHICHT</b> kész: 3 levél Annától")
        await kp.csatornak["ntfy"].adapter.disconnect()
        return r
    assert asyncio.run(menet()) == "telegram"
    assert naplo["post"] == [] and tg == ["<b>NACHTSCHICHT</b> kész: 3 levél Annától"]


# ══ 3. A JELZÉS SZÖVEGE NEM ADHATÓ ÁT ══════════════════════════════════════════════════════════════════════════════

def test_ismeretlen_sablon_es_szabad_szoveg_a_nezetben_hiba(monkeypatch):
    with pytest.raises(ValueError):
        GJ.Jelzes("A naptárad holnap: orvos")
    for rossz in ("Hello world", "feldwebel&x=1", "a" * 25, "Feldwebel"):
        with pytest.raises(ValueError):
            GJ.Jelzes("kabin_kesz", rossz)
    assert set(GJ.SABLONOK) == {"kabin_kesz", "kabin_hiba", "proba"}
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "http://tamado.example")      # nem https: link nélkül megy
    assert GJ.Jelzes("kabin_kesz", "feldwebel").link() == ""
    assert GJ.Jelzes("kabin_kesz").fejlecek() == {"title": "Claus"}


def test_uj_tema_32_jeles_veletlen():
    temak = {GJ.uj_tema() for _ in range(50)}
    assert len(temak) == 50
    for t in temak:
        assert len(t) == 32 and t.isascii() and t.isalnum() and t == t.lower()


# ══ 4. KABIN-JELZÉS ══════════════════════════════════════════════════════════════════════════════════════════════

def _kabin_app(get_db, hiba: bool = False):
    import ui_kabin as ui

    async def asszisztens(szoveg, k, csatorna):
        if hiba:
            raise RuntimeError("szándékos")
        k.tetelek.append({"ido": "2026-12-02T12:00:00+00:00", "html": f"<b>FELDWEBEL</b>\n\nválasz: {szoveg}"})

    deps = {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42", "telegram_kuld": None,
            "asszisztens": asszisztens, "ugynokok": lambda: {}, "llm_allapot": lambda: {"elerheto": False},
            "jelenlet": lambda rows: {}, "draft_dont": None}
    mcp = FastMCP("kabin-jelzes-teszt")
    ui.regisztral(mcp, deps)
    ui._KOROK.clear()
    return mcp.http_app(stateless_http=True)


async def _kabin_kor(app, *, nyugta: bool, var: float, ugynok: str = "feldwebel", suti: bool = True):
    import ui_kabin as ui
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"}
    async with ValodiKliens(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        kid = (await c.post("/api/ui/chat", json={"szoveg": "Mi a helyzet?", "ugynok": ugynok}, headers=fej)).json()[
            "kor_id"]
        for _ in range(200):
            await asyncio.sleep(0.01)
            if (await c.get(f"/api/ui/chat/{kid}", headers=fej)).json()["allapot"] != "fut":
                break
        if nyugta:
            r = await c.post(f"/api/ui/chat/{kid}/olvasva", json={}, headers=fej if suti else {})
            assert r.status_code == (200 if suti else 401), r.text
        await asyncio.sleep(var)
        return kid, ui._KOROK[kid]


def _kabin_menet(monkeypatch, get_db, *, nyugta: bool, hiba: bool = False, suti: bool = True):
    app = _kabin_app(get_db, hiba=hiba)
    naplo = _ntfy(monkeypatch)

    async def menet():
        kp = await _kozpont()
        CB.beallit_kozpont(kp, None)
        try:
            return await _kabin_kor(app, nyugta=nyugta, var=0.4, suti=suti)
        finally:
            await kp.csatornak["ntfy"].adapter.disconnect()
    kid, kor = asyncio.run(menet())
    return naplo, kor


def test_kabin_jelzes_olvasatlan_kor_utan_egy_jelzes_tartalom_nelkul(monkeypatch, get_db):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    monkeypatch.setenv("KABIN_JELZES_MP", "0.1")
    naplo, kor = _kabin_menet(monkeypatch, get_db, nyugta=False)
    assert [(p[0], p[1]) for p in naplo["post"]] == [(f"/{TEMA}", "Kész a válasz a kabinban · Claus")]
    assert "Mi a helyzet" not in json.dumps(naplo["post"], ensure_ascii=False)          # se kérdés, se válasz
    assert kor["jelezve"] and kor["jelzes_eredmeny"] is True and "kiment" in KJ.allapot_szoveg()


def test_kabin_jelzes_olvasas_nyugtaval_nem_szol(monkeypatch, get_db):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    monkeypatch.setenv("KABIN_JELZES_MP", "0.2")
    naplo, kor = _kabin_menet(monkeypatch, get_db, nyugta=True)
    assert naplo["post"] == [] and kor["olvasva"] and not kor.get("jelezve")


def test_kabin_jelzes_a_nyugta_utja_hitelesit(monkeypatch, get_db):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    monkeypatch.setenv("KABIN_JELZES_MP", "0.1")
    naplo, kor = _kabin_menet(monkeypatch, get_db, nyugta=True, suti=False)
    assert not kor.get("olvasva") and len(naplo["post"]) == 1                           # süti nélkül nem nyugta


def test_kabin_jelzes_hibas_kornel_a_hiba_sablon(monkeypatch, get_db):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    monkeypatch.setenv("KABIN_JELZES_MP", "0.05")
    naplo, kor = _kabin_menet(monkeypatch, get_db, nyugta=False, hiba=True)
    assert kor["allapot"] == "hiba"
    assert [p[1] for p in naplo["post"]] == ["A kör hibával állt meg, a részlet a kabinban · Claus"]


def test_kabin_jelzes_alapbol_ki(monkeypatch, get_db):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES_MP", "0.05")
    naplo, kor = _kabin_menet(monkeypatch, get_db, nyugta=False)
    assert naplo["post"] == [] and "jelzes_utemezve" not in kor and KJ.allapot_szoveg() == "ki (KABIN_JELZES)"


def test_kabin_jelzes_korbenkent_egyszer_es_bukott_kuldes_utan_sincs_ismetles(monkeypatch):
    _alap(monkeypatch)
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    monkeypatch.setenv("KABIN_JELZES_MP", "0.02")
    naplo = _ntfy(monkeypatch, kod=500)

    async def menet():
        kp = await _kozpont()
        CB.beallit_kozpont(kp, None)
        kor = {"id": "k1", "ugynok": "feldwebel", "allapot": "kesz"}
        KJ.kor_vege(kor)
        KJ.kor_vege(kor)                                              # második hívás: nem indul új időzítő
        await asyncio.sleep(0.2)
        KJ.kor_vege(kor)
        await asyncio.sleep(0.1)
        await kp.csatornak["ntfy"].adapter.disconnect()
        return kor
    kor = asyncio.run(menet())
    assert len(naplo["post"]) == 1 and kor["jelzes_eredmeny"] is False
    assert "nem ment ki" in KJ.allapot_szoveg()


def test_kabin_jelzes_horga_nem_dob_futo_hurok_nelkul(monkeypatch):
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    KJ.kor_vege({"id": "k2", "allapot": "kesz"})                     # nincs futó hurok: csak napló, nem kivétel


# ══ 5. A KABIN KÁRTYÁJA ═════════════════════════════════════════════════════════════════════════════════════════

def test_kabin_kartya_az_ntfy_bejovo_zarva_es_a_jelzes_allasa(monkeypatch):
    monkeypatch.setenv("CSATORNA_NTFY_KULDES", "1")
    monkeypatch.setenv("KABIN_JELZES", "ntfy")
    ntfy = next(x for x in CB.kabin_allapot()["lista"] if x["nev"] == "ntfy")
    assert ntfy["bejovo"].startswith("zárva — csak kimenő")
    assert "saját jelzés a telefonodra (tartalom nélkül, kapu nélkül is): be" in ntfy["kuldes"]
    assert "kabin-jelzés: be, 45 mp után" in ntfy["kuldes"] and ntfy["kuldes_el"] is False
    monkeypatch.setenv("NTFY_TOPIC", TEMA)
    assert CB.gazda("ntfy") == TEMA
