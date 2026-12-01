"""Adatkapcsolók a Bridge-ben (Opus-prompt 05, 2026-11-29) — `adat_belepes`, `adat_bekotes`, `futar_adat_gep`.

Amit őriznek:
  * a token a `bridge_kv`-ban CSAK titkosítva van (a teszt a nyers értéket keresi); kulcs nélkül zárva bukik;
  * az ideiglenes tokenfájl folyamat-privát (0700 / 0600), a szinkron után törlődik; a frissített token visszaíródik;
  * a szinkron egymás után megy, hiba után visszalép (1, 2, 4 … 30 perc), és a hiba nem lépteti az időbélyeget;
  * a helyi mappa a futáron át: aláírt tétel, csak élő kérésre, csak a kérés forrásába; a kimutató link kimarad;
  * a `sajat_adat`: Claude-kör kapja meg, a találat forrást, dátumot, linket visz, és a kört védetté teszi; a kínai
    modell kimondott hibát kap (és a Feldwebel készletében sincs ott);
  * a kabin: belépés nélkül 401; az OAuth-link csak a válaszba; a visszahívás egyszer használható `state`-tel;
    a leválasztás töröl;
  * az átvett kapcsolók javított alosztályai (Drive dátuma és `since`-e, RSS időzóna).
Élő Postgres: `ADAT_TESZT_DSN` (eldobható konténer) — szinkron, ékezet nélküli és ragozott keresés, titkosított token,
újraindulás belépés nélkül (új folyamat, üres `BRIDGE_ATVETT_MAPPA`).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

import atvett  # noqa: F401 — az `openjarvis` csomag
import adat_belepes as AB
import adat_bekotes as AD
import adattar
import faber_relay
import futar_adat_gep as FG
import futar_kliens
import pgtar
import szef

KULCS = base64.b64encode(b"k" * 32).decode()
TOKEN = "123456:TESZT-BOT-TOKEN"
NOTION = "secret_NOTIONTITOK_abcdefghijklmnop1234"


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch, tmp_path):
    for k in ("SZEF_KULCS", "GOOGLE_TOKEN_JSON", "ADAT_GOOGLE_CLIENT_ID", "ADAT_GOOGLE_CLIENT_SECRET", "ADAT_SZINKRON",
              "BRIDGE_PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(adattar, "_MEM", adattar.MemAdattar())
    from openjarvis.core import config
    monkeypatch.setattr(config, "DEFAULT_CONFIG_DIR", tmp_path / "atvett")
    AD._FUT["feladat"] = None
    AB._ALLAPOTOK.clear()
    yield


@pytest.fixture
def kulcs(monkeypatch):
    monkeypatch.setenv("SZEF_KULCS", KULCS)


# ── 1. A TOKEN CSAK TITKOSÍTVA ──

def test_token_a_kv_ban_csak_titkosítva(kulcs):
    b = AB.Belepesek()
    b.ment("notion", {"token": NOTION}, fiok="Notion-integráció")
    nyers = json.dumps(pgtar.kv()._d, ensure_ascii=False, default=str)
    assert NOTION not in nyers and "NOTIONTITOK" not in nyers
    assert b.olvas("notion") == {"token": NOTION} and b.meta("notion")["fiok"] == "Notion-integráció"
    # a titkosított érték a rekordjához kötött: más kapcsoló neve alatt nem nyílik
    pgtar.kv().ir(AB.KV_ELOTAG + "outlook", pgtar.kv().olvas(AB.KV_ELOTAG + "notion"))
    with pytest.raises(szef.SzefZarva):
        b.olvas("outlook")


def test_kulcs_nelkul_zarva_bukik_rossz_kulccsal_sem_ir(monkeypatch):
    with pytest.raises(szef.SzefZarva):
        AB.Belepesek().ment("notion", {"token": NOTION})
    out = AD.csatlakoztat("notion", {"token": NOTION})
    assert "SZEF_KULCS" in out["hiba"] and pgtar.kv().olvas(AB.KV_ELOTAG + "notion") is None
    monkeypatch.setenv("SZEF_KULCS", KULCS)
    AB.Belepesek().ment("notion", {"token": NOTION})
    monkeypatch.setenv("SZEF_KULCS", base64.b64encode(b"m" * 32).decode())
    with pytest.raises(szef.SzefZarva):
        AB.Belepesek().ment("outlook", {"email": "a@b.hu", "password": "x" * 10})


def test_ideiglenes_fajl_privat_es_utana_torlodik_a_frissitett_token_vissza(kulcs):
    b = AB.Belepesek()
    b.ment("gdrive", {"access_token": "REGI", "refresh_token": "R"})
    with AB.ideiglenes("gdrive", b.olvas("gdrive"), belepesek=b) as ut:
        assert stat.S_IMODE(os.stat(ut).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(os.path.dirname(ut)).st_mode) == 0o700
        with open(ut, "w", encoding="utf-8") as f:            # a kapcsoló frissítette (Google: új access token)
            json.dump({"access_token": "UJ", "refresh_token": "R"}, f)
        mappa = os.path.dirname(ut)
    assert not os.path.exists(mappa)
    assert b.olvas("gdrive")["access_token"] == "UJ"


# ── 2. SZINKRON, VISSZALÉPÉS ──

def test_visszalepes_1_2_4_legfeljebb_30():
    assert [AD.visszalepes_perc(n) for n in range(1, 8)] == [1, 2, 4, 8, 16, 30, 30]


class HamisKapcsolo:
    connector_id = "notion"

    def __init__(self, dokok, hiba=None):
        self.dokok, self.hiba, self.since = dokok, hiba, "nincs"

    def is_connected(self):
        return True

    def sync(self, since=None, cursor=None):
        self.since = since
        yield from self.dokok
        if self.hiba:
            raise self.hiba


def _doc(i, cim="Bérleti szerződés", tartalom="A szerződésben a bérleti díj havi 300 ezer forint."):
    from openjarvis.connectors._stubs import Document
    return Document(doc_id=f"notion:{i}", source="notion", doc_type="page", content=tartalom, title=cim,
                    timestamp=datetime(2026, 11, 20, tzinfo=timezone.utc), url=f"https://notion.so/{i}")


def test_szinkron_hiba_utan_visszalep_es_nem_lepteti_az_idobelyeget(kulcs):
    AD.csatlakoztat("notion", {"token": NOTION})
    import httpx
    hiba = httpx.HTTPStatusError("429", request=httpx.Request("GET", "https://api.notion.com"),
                                 response=httpx.Response(429))
    kc = HamisKapcsolo([_doc(1)], hiba=hiba)
    r = AD.szinkron_egy("notion", most=1000.0, peldanyosit=lambda n, ut, b: kc)
    assert r["hiba"] and pgtar.kv().olvas(adattar.KURZOR_ELOTAG + "notion") is None
    st = AD.allapot("notion")
    assert st["hibaszam"] == 1 and st["kovetkezo"] == 1060.0
    assert not AD.esedekes("notion", most=1059.0) and AD.esedekes("notion", most=1060.0)
    AD.szinkron_egy("notion", most=1060.0, peldanyosit=lambda n, ut, b: HamisKapcsolo([], hiba=hiba))
    assert AD.allapot("notion")["kovetkezo"] == 1060.0 + 120
    ok = AD.szinkron_egy("notion", most=2000.0, peldanyosit=lambda n, ut, b: HamisKapcsolo([_doc(1), _doc(2)]))
    assert not ok["hiba"] and AD.allapot("notion")["hibaszam"] == 0
    assert AD.allapot("notion")["kovetkezo"] == 2000.0 + AD.PERIODUS_S
    assert pgtar.kv().olvas(adattar.KURZOR_ELOTAG + "notion")["utolso"] == 2000.0
    assert adattar.adattar().darab() == {"notion": 2}


def test_a_szinkron_a_tokent_ideiglenes_fajlbol_kapja_es_utana_torli(kulcs):
    AD.csatlakoztat("notion", {"token": NOTION})
    latott = {}

    def peldanyosit(nev, ut, beallitas):
        latott["ut"], latott["tartalom"] = ut, json.load(open(ut, encoding="utf-8"))
        return AD.peldany(nev, ut)          # a valódi NotionConnector: a fájlból olvas
    from openjarvis.connectors import notion as N
    import types
    orig = N._notion_api_search
    N._notion_api_search = types.SimpleNamespace  # noqa: E731 — nem hívódhat: alább cseréljük
    try:
        N._notion_api_search = lambda token, **kw: {"results": [], "has_more": False}
        r = AD.szinkron_egy("notion", most=5000.0, peldanyosit=peldanyosit)
    finally:
        N._notion_api_search = orig
    assert latott["tartalom"] == {"token": NOTION} and not os.path.exists(latott["ut"]) and not r["hiba"]


def test_cron_egymas_utan_egyszerre_egy(kulcs, get_db):
    AD.csatlakoztat("notion", {"token": NOTION})
    AD.csatlakoztat("news_rss", {"feeds": "https://hirek.example.hu/rss"})
    indult, kesz = [], asyncio.Event()

    def lassu(nev, **kw):
        indult.append(nev)
        time.sleep(0.2)
        return {"kapcsolo": nev}

    async def menet():
        import unittest.mock as m
        with m.patch.object(AD, "szinkron_egy", lassu):
            a = await AD.cron_lepes(get_db=get_db, most=100.0)
            b = await AD.cron_lepes(get_db=get_db, most=101.0)          # az első még fut: új nem indul
            await AD._FUT["feladat"]
            AD.eredmeny_ir("notion", {"latott": 0}, most=101.0)
            c = await AD.cron_lepes(get_db=get_db, most=102.0)
            await AD._FUT["feladat"]
        return a, b, c
    assert _run(menet()) == ("notion", None, "news_rss") and indult == ["notion", "news_rss"]


def test_bekapcsolt_forras_nelkul_a_cron_nem_csinal_semmit(get_db):
    assert _run(AD.cron_lepes(get_db=get_db, most=1.0)) is None


# ── 3. A HELYI MAPPA A FUTÁRON ÁT ──

def _futar_db(get_db, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    conn = get_db()
    conn.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, sender TEXT, "
                 "recipient TEXT, subject TEXT, message TEXT, priority TEXT, thread_id INTEGER, reply_to INTEGER, "
                 "status TEXT DEFAULT 'unread')")
    conn.commit()
    conn.close()


def _vault(tmp_path):
    v = tmp_path / "proba-tar"
    (v / "Projektek").mkdir(parents=True)
    (v / ".obsidian").mkdir()
    (v / "Projektek" / "bérlet.md").write_text("---\ntitle: Bérleti ügy\n---\nA szerződésben a bérleti díj 300 ezer.",
                                                encoding="utf-8")
    (v / "napló.md").write_text("Ma a Kúriára mentem.", encoding="utf-8")
    (v / ".obsidian" / "titok.md").write_text("NEM KELL", encoding="utf-8")
    kint = tmp_path / "kint.md"
    kint.write_text("KIMUTATO LINK TARTALMA", encoding="utf-8")
    (v / "link.md").symlink_to(kint)
    return v


def test_futar_vegig_szintetikus_mappan(get_db, monkeypatch, tmp_path):
    _futar_db(get_db, monkeypatch)
    kv = pgtar.kv()
    AD.csatlakoztat("obsidian", {})
    most = time.time()
    assert _run(AD.cron_lepes(get_db=get_db, most=most)) == "obsidian"
    conn = get_db()
    sor = conn.execute("SELECT id, message FROM messages WHERE recipient = 'futar'").fetchone()
    conn.close()
    k = futar_kliens.kulcs(TOKEN)
    t = faber_relay.ellenoriz(k, sor["message"])
    assert t["tipus"] == AD.FUTAR_MUVELET and json.loads(t["adat"])["param"] == {"forras": "obsidian", "tol": None,
                                                                                    "ut": AD.FUTAR_UT}
    kerdes = json.loads(t["adat"])["kerdes"]
    # a gépi oldal: a mappát a gép beállítása adja, a Bridge-től útvonal nem jön
    tetelek = []

    def kuldo(uzenet):
        kod, v = AD.futar_tetel(uzenet, most=most + 5)
        tetelek.append((kod, v))
        return v
    v = _vault(tmp_path)
    e = FG.vegrehajt({"forras": "obsidian", "tol": None}, kerdes, k=k, kuldo=kuldo, mappak_={"obsidian": str(v)})
    assert e["ok"] and e["darab"] == 2 and e["teljes"] and tetelek[0][0] == 200
    tar = adattar.adattar()
    assert tar.darab() == {"obsidian": 2}
    assert not tar.keres("kimutato link") and not tar.keres("nem kell")
    # a futár válasza zárja a kört: az időbélyeg a kérés küldésének ideje
    conn = get_db()
    conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, reply_to) VALUES (?, 'futar', "
                 "'futar-valasz', 'futar:valasz', ?, ?)",
                 ("t", faber_relay.alair(k, "valasz", json.dumps({"kerdes": kerdes, **e}), "t"), sor["id"]))
    conn.commit()
    conn.close()
    AD.futar_gyujt(get_db, most=most + 30)
    assert kv.olvas(adattar.KURZOR_ELOTAG + "obsidian")["utolso"] == most
    assert AD.allapot("obsidian")["hibaszam"] == 0 and not (kv.olvas(AD.KV_FUTAR + "fuggo") or {})


def test_futar_tetel_hamis_lejart_mas_forras_es_ismetles(get_db, monkeypatch):
    _futar_db(get_db, monkeypatch)
    AD.csatlakoztat("obsidian", {})
    most = time.time()
    AD.futar_kerdez("obsidian", get_db, most=most)
    kerdes = next(iter(pgtar.kv().olvas(AD.KV_FUTAR + "fuggo").values()))
    k = futar_kliens.kulcs(TOKEN)

    def tetel(dokok, sorszam=0, kulcs_=k, kerdes_=kerdes):
        return FG.alair(kulcs_, FG.TIPUS, json.dumps({"kerdes": kerdes_, "sorszam": sorszam, "dokok": dokok}), "t")
    jo = {"doc_id": "obsidian:a.md", "cim": "a", "tartalom": "alma", "idopont": 1.0}
    assert AD.futar_tetel(tetel([jo], kulcs_=b"x" * 32), most=most)[0] == 401
    assert AD.futar_tetel("nem json", most=most)[0] == 401
    assert AD.futar_tetel(tetel([jo], kerdes_="ismeretlen-kerdes"), most=most)[0] == 409
    assert AD.futar_tetel(tetel([jo]), most=most + AD.FUTAR_HATARIDO_S + 1)[0] == 409       # lejárt
    kod, v = AD.futar_tetel(tetel([jo, {"doc_id": "gdrive:x", "tartalom": "idegen forrásba"}]), most=most)
    assert kod == 200 and v["felvett"] == 1 and v["kihagyott"] == 1
    assert AD.futar_tetel(tetel([jo]), most=most)[1]["ismetles"] is True
    assert adattar.adattar().darab() == {"obsidian": 1}


def test_futar_hallgat_a_gep_nem_elerheto_es_visszalep(get_db, monkeypatch):
    _futar_db(get_db, monkeypatch)
    AD.csatlakoztat("obsidian", {})
    AD.futar_kerdez("obsidian", get_db, most=1000.0)
    assert AD.futar_gyujt(get_db, most=1100.0) == []
    r = AD.futar_gyujt(get_db, most=1000.0 + AD.FUTAR_NYUGTA_S + 1)
    assert r[0]["hiba"] == futar_kliens.NEM_ELERHETO and AD.allapot("obsidian")["hibaszam"] == 1


def test_gepi_oldal_mappa_nelkul_kimondja():
    e = FG.vegrehajt({"forras": "obsidian"}, "k" * 12, k=b"x" * 32, kuldo=lambda u: {"ok": True}, mappak_={})
    assert not e["ok"] and "FUTAR_ADAT_MAPPAK" in e["hiba"]
    assert "ismeretlen forrás" in FG.vegrehajt({"forras": "../etc"}, "k" * 12, k=b"x", kuldo=None, mappak_={})["hiba"]


# ── 4. A `sajat_adat` ESZKÖZ ──

def _tolt():
    tar = adattar.adattar()
    tar.felvesz(adattar.Dok(doc_id="notion:1", forras="notion", cim="Bérleti szerződés", idopont=1763600000.0,
                            url="https://notion.so/1", tartalom="A szerződésben a bérleti díj havi 300 ezer forint."))
    tar.felvesz(adattar.Dok(doc_id="rss-1", forras="news_rss", cim="Kamatdöntés", idopont=1763600000.0,
                            url="https://hirek.example.hu/1", tartalom="Az MNB kamatdöntése.", csak_claude=False))
    return tar


def test_sajat_adat_claude_korben_forrassal_datummal_linkkel():
    _tolt()
    s = AD.eszkoz({"kerdes": "szerzodes berleti"}, modell="claude-sonnet-5-5")
    assert "notion" in s and "2025-11-20" in s and "https://notion.so/1" in s and "<sajat_adat" in s
    assert AD.tartalom(AD.ESZKOZ, s)
    assert not AD.tartalom(AD.ESZKOZ, AD.eszkoz({"kerdes": "zsiráf"}, modell="claude-sonnet-5-5"))


def test_sajat_adat_kinai_modellnek_kimondott_hiba_nyilvanosra_csak_nyilvanos():
    _tolt()
    for m in ("deepseek-ai/DeepSeek-V4-Pro", "moonshotai/Kimi-K3", "zai-org/GLM-5.3", ""):
        e = json.loads(AD.eszkoz({"kerdes": "szerződés"}, modell=m))
        assert AD.CSAK_CLAUDE_ADAT in e["error"]
    s = AD.eszkoz({"kerdes": "kamatdontes", "forrasok": ["news_rss"]}, modell="deepseek-ai/DeepSeek-V4-Pro")
    assert "Kamatdöntés" in s and "notion" not in s
    e = json.loads(AD.eszkoz({"kerdes": "szerződés", "forrasok": ["news_rss", "notion"]}, modell="moonshotai/Kimi-K3"))
    assert "error" in e


def test_a_feldwebel_kinai_modellel_nem_latja_es_hivasra_hibat_kap(monkeypatch, get_db):
    import llm_kapu
    from feldwebel import BridgeContext, responder
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "siliconflow")
    assert AD.eszkoz_definiciok() == []
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "anthropic")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    assert [d["function"]["name"] for d in AD.eszkoz_definiciok()] == ["sajat_adat"]
    _tolt()
    ctx = BridgeContext(telegram_push=None, get_db=get_db)
    e = json.loads(_run(responder._execute_tool_nyers("sajat_adat", {"kerdes": "szerződés"}, ctx,
                                                      modell="deepseek-ai/DeepSeek-V4-Pro")))
    assert AD.CSAK_CLAUDE_ADAT in e["error"]
    ok = _run(responder._execute_tool_nyers("sajat_adat", {"kerdes": "szerződés"}, ctx, modell="claude-haiku-5-5"))
    assert "Bérleti szerződés" in ok


def test_a_saját_forras_neve_az_egy_eszkozt_tolti_elo():
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.sajat_adat_szandek("keresd meg a Drive-on a bérleti szerződést")
    assert eszkoz_ut.sajat_adat_szandek("mi van a Notionban?") and eszkoz_ut.sajat_adat_szandek("a jegyzeteimben")
    assert not eszkoz_ut.sajat_adat_szandek("mi a helyzet a forinttal?")
    assert eszkoz_ut.REJTETT_KATEGORIAK["sajat_adat"]["eszkozok"] == ("sajat_adat",)
    import bizalom
    assert bizalom.osztaly("sajat_adat", {}) == "olvas" and not bizalom.kulso_eredmeny("sajat_adat")


# ── 5. A KABIN ──

def _app(get_db):
    from fastmcp import FastMCP
    import ui_kabin as ui

    async def telegram_kuld(szoveg):
        raise AssertionError("az OAuth-link nem mehet Telegramra")

    async def asszisztens(szoveg, k, csatorna):
        pass
    deps = {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42", "telegram_kuld": telegram_kuld,
            "asszisztens": asszisztens, "ugynokok": lambda: {}, "llm_allapot": lambda: {"elerheto": False},
            "jelenlet": lambda rows: {}}
    mcp = FastMCP("ui-teszt-adat")
    ui.regisztral(mcp, deps)
    return mcp.http_app(stateless_http=True)


async def _keres(app, method, path, *, suti=True, **kw):
    import httpx
    import ui_kabin as ui
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"} if suti else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
        return await c.request(method, path, headers=fej, **kw)


def test_kabin_utak_csak_belepve(get_db):
    app = _app(get_db)
    for m, ut in [("GET", "/api/ui/adat"), ("GET", "/api/ui/csatornak"), ("POST", "/api/ui/adat/csatlakoztat"),
                  ("POST", "/api/ui/adat/levalaszt"), ("POST", "/api/ui/adat/szinkron")]:
        assert _run(_keres(app, m, ut, suti=False, json={})).status_code == 401, ut


def test_kabin_notion_csatlakoztatas_es_levalasztas(get_db, kulcs, caplog):
    caplog.set_level(logging.DEBUG)
    app = _app(get_db)
    lap = _run(_keres(app, "GET", "/api/ui/adat")).json()
    assert [f["nev"] for f in lap["forrasok"]] == list(AD.SORREND) and lap["szef"]["nyitva"]
    r = _run(_keres(app, "POST", "/api/ui/adat/csatlakoztat", json={"nev": "notion", "token": NOTION}))
    assert r.status_code == 200 and NOTION not in r.text
    _tolt()
    lap = _run(_keres(app, "GET", "/api/ui/adat")).json()
    n = next(f for f in lap["forrasok"] if f["nev"] == "notion")
    assert n["be"] and n["darab"] == 1 and NOTION not in json.dumps(lap)
    assert _run(_keres(app, "POST", "/api/ui/adat/szinkron", json={"nev": "notion"})).status_code == 200
    v = _run(_keres(app, "POST", "/api/ui/adat/levalaszt", json={"nev": "notion"})).json()
    assert v["torolt"] == 1 and pgtar.kv().olvas(AB.KV_ELOTAG + "notion") is None
    assert adattar.adattar().darab() == {"news_rss": 1}
    assert NOTION not in caplog.text


def test_kabin_oauth_link_csak_a_valaszba_es_a_visszahivas_egyszer(get_db, kulcs, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("ADAT_GOOGLE_CLIENT_ID", "kliens.apps.googleusercontent.com")
    monkeypatch.setenv("ADAT_GOOGLE_CLIENT_SECRET", "KLIENS-TITOK-123")
    app = _app(get_db)
    r = _run(_keres(app, "POST", "/api/ui/adat/csatlakoztat", json={"nev": "gdrive"}))
    link = r.json()["link"]
    assert link.startswith(AB.GOOGLE_AUTH) and "drive.readonly" in link and "gmail.modify" in link
    from urllib.parse import parse_qs, urlsplit
    q = parse_qs(urlsplit(link).query)
    state, redirect = q["state"][0], q["redirect_uri"][0]
    assert redirect == "http://localhost/api/ui/adat/visszahivas"
    assert state not in caplog.text and link not in caplog.text
    hivas = []

    def csere(kod, red):
        hivas.append((kod, red))
        return {"access_token": "ya29.FRISS-TOKEN", "refresh_token": "1//REFRESH", "scope": "drive.readonly"}
    monkeypatch.setattr(AB, "_csere", csere)
    rossz = _run(_keres(app, "GET", "/api/ui/adat/visszahivas?state=hamis&code=x", suti=False))
    assert rossz.status_code == 400 and not hivas
    jo = _run(_keres(app, "GET", f"/api/ui/adat/visszahivas?state={state}&code=KOD123", suti=False))
    assert jo.status_code == 200 and "Csatlakoztatva" in jo.text and "ya29" not in jo.text and "KOD123" not in jo.text
    assert hivas == [("KOD123", redirect)] and AD.bekapcsolva("gdrive")
    assert AB.Belepesek().olvas("gdrive")["refresh_token"] == "1//REFRESH"
    assert "REFRESH" not in json.dumps(pgtar.kv()._d, default=str)
    ujra = _run(_keres(app, "GET", f"/api/ui/adat/visszahivas?state={state}&code=KOD123", suti=False))
    assert ujra.status_code == 400 and len(hivas) == 1                                 # egyszer használható


def test_meglevo_google_belepes_drive_hatokorrel_ujra_belepes_nelkul(kulcs, monkeypatch):
    t = {"token": "ya29.A", "refresh_token": "1//R", "client_id": "c.apps.googleusercontent.com", "client_secret": "S",
         "scopes": ["https://www.googleapis.com/auth/gmail.modify"]}
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", base64.b64encode(json.dumps(t).encode()).decode())
    assert not AB.google_drive_megvan(AB.google_meglevo())
    lap = AD.kabin_allapot()
    g = next(f for f in lap["forrasok"] if f["nev"] == "gdrive")
    assert any(h["mi"] == "Drive-hatókör" for h in g["hianyzik"])
    t["scopes"].append("https://www.googleapis.com/auth/drive.readonly")
    monkeypatch.setenv("GOOGLE_TOKEN_JSON", json.dumps(t))
    adat, honnan = AD.belepes_adat("gdrive")
    assert honnan == "GOOGLE_TOKEN_JSON" and adat["refresh_token"] == "1//R"
    assert AD.csatlakoztat("gdrive", {})["ok"]


# ── 6. AZ ÁTVETT KAPCSOLÓK JAVÍTOTT ALOSZTÁLYAI ──

def test_drive_datuma_a_fajle_es_a_since_megallit(monkeypatch, tmp_path):
    from openjarvis.connectors import gdrive as g
    lista = {"files": [
        {"id": "f2", "name": "Új", "mimeType": "application/pdf", "modifiedTime": "2026-11-25T10:00:00Z", "webViewLink": "L2"},
        {"id": "f1", "name": "Régi", "mimeType": "application/pdf", "modifiedTime": "2026-10-01T10:00:00Z", "webViewLink": "L1"}]}
    monkeypatch.setattr(g, "_gdrive_api_list_files", lambda token, page_token=None: lista)
    ut = tmp_path / "gdrive.json"
    ut.write_text(json.dumps({"access_token": "x"}))
    kc = AD.peldany("gdrive", str(ut))
    osszes = list(kc.sync())
    assert [d.title for d in osszes] == ["Új", "Régi"] and osszes[1].timestamp.month == 10
    uj = list(kc.sync(since=datetime(2026, 11, 1, tzinfo=timezone.utc)))
    assert [d.title for d in uj] == ["Új"]


def test_rss_idozonas_since_nem_bukik(monkeypatch, tmp_path):
    from openjarvis.connectors import news_rss as r
    xml = ("<rss><channel><item><title>Kamatdöntés</title><link>https://h.hu/1</link><description>MNB</description>"
           "<pubDate>Wed, 25 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>")
    monkeypatch.setattr(r, "_fetch_feed", lambda url: xml)
    ut = tmp_path / "rss.json"
    ut.write_text(json.dumps({"feeds": [{"name": "h", "url": "https://h.hu/rss"}]}))
    kc = AD.peldany("news_rss", str(ut))
    assert [d.title for d in kc.sync(since=datetime(2026, 11, 1, tzinfo=timezone.utc))] == ["Kamatdöntés"]


# ── 7. ÉLŐ POSTGRES (eldobható konténer: ADAT_TESZT_DSN) ──

DSN = os.environ.get("ADAT_TESZT_DSN", "")


@pytest.mark.skipif(not DSN, reason="ADAT_TESZT_DSN nincs (eldobható PG)")
def test_elo_pg_szinkron_kereses_titkositott_token_es_ujraindulas(monkeypatch, tmp_path, kulcs):
    monkeypatch.setenv("BRIDGE_PG_DSN", DSN)
    with pgtar.kapcsolat(DSN) as k:
        k.execute("DROP TABLE IF EXISTS adat_resz, adat_dok")
        k.execute("DELETE FROM bridge_kv WHERE kulcs LIKE 'adat_%' OR kulcs LIKE 'adattar_%' OR kulcs = 'szef_proba'") \
            if k.execute("SELECT to_regclass('bridge_kv') AS t").fetchone()["t"] else None
    pgtar._SEMA_KESZ.clear()
    assert isinstance(adattar.adattar(), adattar.PgAdattar) and isinstance(pgtar.kv(), pgtar.PgKv)
    AD.csatlakoztat("notion", {"token": NOTION})
    with pgtar.kapcsolat(DSN) as k:
        nyers = json.dumps([r["ertek"] for r in k.execute("SELECT ertek FROM bridge_kv")], default=str)
    assert NOTION not in nyers and "NOTIONTITOK" not in nyers
    r = AD.szinkron_egy("notion", most=time.time(), peldanyosit=lambda n, ut, b: HamisKapcsolo([_doc(1), _doc(2, "Kúria")]))
    assert not r["hiba"] and adattar.adattar().darab()["notion"] == 2
    t = adattar.adattar().keres("szerzodesben berleti dij")           # ékezet nélkül, ragozott alakra
    assert t and t[0].forras == "notion" and t[0].url.startswith("https://notion.so/") and t[0].idopont > 0
    assert adattar.adattar().keres("szerződés")                       # szótő → „szerződésben”
    # ÚJRAINDULÁS: új folyamat, üres konfigmappa — a token a Postgresből jön, belépés nélkül megy tovább
    ures = tmp_path / "ures-atvett"
    script = f"""
import json, os, sys
sys.path.insert(0, {os.getcwd()!r})
from datetime import datetime, timedelta, timezone
import atvett, adat_bekotes as AD, adattar, pgtar
from openjarvis.connectors import notion as N
assert not os.listdir({str(ures)!r})
UTANA = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()      # a kurzor (az előző szinkron) után szerkesztve
N._notion_api_search = lambda token, **kw: {{"results": [{{"object": "page", "id": "p9",
    "last_edited_time": UTANA, "url": "https://notion.so/p9", "properties": {{"title": {{"type": "title",
    "title": [{{"plain_text": "Újraindulás utáni oldal"}}]}}}}}}], "has_more": False}} if token == {NOTION!r} else 1/0
N._notion_api_get_blocks = lambda token, bid: [{{"type": "paragraph", "paragraph": {{"rich_text": [{{"plain_text": "tartalom"}}]}}}}]
r = AD.szinkron_egy("notion")
print(json.dumps(r))
"""
    ures.mkdir()
    env = {**os.environ, "BRIDGE_PG_DSN": DSN, "SZEF_KULCS": KULCS, "BRIDGE_ATVETT_MAPPA": str(ures)}
    p = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert not out["hiba"] and out["uj_vagy_valtozott"] == 1
    assert adattar.adattar().keres("ujraindulas utani")[0].doc_id.startswith("notion:")


def test_a_kliens_ismeri_a_lapot_es_a_kartyat_szin_csak_tokenbol():
    import pathlib
    gy = pathlib.Path(AD.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/adat'", "'/api/ui/adat/csatlakoztat'", "'/api/ui/adat/levalaszt'", "'/api/ui/adat/szinkron'",
                "Adatforrások", "csatornakBlokk(a.csatornak)", "window.open(j.link, '_blank', 'noopener')",
                "urlap.jelszo.value = ''",
                "LAP_NEZET = ['bongeszo', 'eljarasok', 'adat', 'gep', 'szolgaltatasok', 'elokeszites', 'lejaratok', "
                "'emberek', 'ful',\n  'ugyek', 'utazas']"):        # 12-01: + az Utazás nézet
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── ADATFORRÁSOK ÉS CSATORNÁK"):]
    assert "var(--needs)" in resz and "var(--needs-soft)" in resz and "#" not in resz.split("*/", 1)[1]
