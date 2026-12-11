"""KÉTNYELVŰ TWEET-PÁR ÉS „NEM POSZTOLTUK MÁR KI?” (Faber #39, 2026-12-11) — hálózat nélkül: az X API hamis.

A hiba (12-10, US CPI, 2026. november): a közlés-figyelő két tervezetet írt (EN, HU), két külön kártyával. A magyar
23:23-kor (UTC 22:23) ment ki, az angol egy órával később, 00:24-kor — a Kommandant ismétlésnek látta, és 00:24-kor
megkérdezte: „Ezt nem posztoltuk már ki?”. A Feldwebel nem felelt a kérdésre: az idézett link szavaira
(`echolotnews.com/en/agora/…` → „echolot”, „agora”) az Echolot-szerkesztési útmutató töltődött be, és annak kérdéseit
tette fel („mi a cél, kinek szól, hol jelenik meg”).

1. Egy jóváhagyás a kétnyelvű párt EGYÜTT posztolja (a kabinból és a kifejezett mondatból is), egy értesítéssel.
2. A pár egy foglalás: ha a napi plafonba nem fér bele, egyik sem megy ki; ha az első bukik, a párja sem.
3. Az elvetés csak a megnevezett tervezetet veti el; a nem páros tweet úgy megy, mint eddig.
4. Az útmutató-illesztés nem nézi az idézett Bridge-üzenet linkjeit (a valódi útmutatókon, a valódi üzenettel).
5. A „nem posztoltuk már ki?” kérdésre a KÓD felel a tweet-naplóból, LLM nélkül: a pár másik fele, vagy ismétlés.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

import eljaras as E
import eljaras_bekotes as EB
import kozles_figyelo as kf
import pgtar
import twitter_poszt as T

KULCSOK = {"TWITTER_API_KEY": "kulcs-AAAA1111", "TWITTER_API_SECRET": "titok-BBBB2222",
           "TWITTER_ACCESS_TOKEN": "123-token-CCCC3333", "TWITTER_ACCESS_TOKEN_SECRET": "tokentitok-DDDD4444"}
KULCS = "US_CPI|2026-11|2026-12-10"
LINK = {"en": "https://echolotnews.com/en/agora/9098cc35e8e8/us-cpi-nov-2026-3-7",
        "hu": "https://echolotnews.com/hu/agora/badbd298f410/us-inflacio-cpi-2026-november-3-7"}
SZOVEG = {"en": "🇺🇸 US CPI, Nov 2026: 3.7% (Sep 2026: 3.7%). Our forecast: 3.4%, 80% band 3.1–3.6. Source: BLS",
          "hu": "🇺🇸 US infláció (CPI), 2026. november: 3,7% (2026. szeptember: 3,7%). A mi előrejelzésünk: 3,4%, "
                "80%-os sáv 3,1–3,6. Forrás: BLS"}
#: a Kommandant 12-11 00:24-es üzenete, ahogy a Feldwebelhez jutott (server._valasz_idezettel)
KERDES = ("Ezt nem posztoltuk már ki?\n\n↩ (válasz erre az üzenetre: «🪖 FELDWEBEL\n\n🐦 Kiposztoltam az X-re: "
          "https://x.com/i/status/2131168150922129445\n«🇺🇸 US CPI, Nov 2026: 3.7% (Sep 2026: 3.7%). Our forecast: "
          "3.4%, 80% band 3.1–3.6. Source: BLS\nhttps://echolotnews.com/en/agora/9098cc35e8e8/us-cpi-nov-2026-3-7»»)")


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def kulcs(monkeypatch):
    for k, v in KULCSOK.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TWITTER_NAPI_MAX", raising=False)


@pytest.fixture
def x_api(monkeypatch):
    """Hamis X API: a válasz a `valasz` listából (sorban), különben 201 egy új azonosítóval."""
    allapot = {"keresek": [], "valasz": []}

    def kezelo(req: httpx.Request) -> httpx.Response:
        allapot["keresek"].append(req)
        if allapot["valasz"]:
            st, adat = allapot["valasz"].pop(0)
            return httpx.Response(st, json=adat)
        n = len([r for r in allapot["keresek"] if r.method == "POST"])
        return httpx.Response(201, json={"data": {"id": f"90000{n}", "text": json.loads(req.content)["text"]}})

    async def keres(kliens, method, url, **kw):
        async with httpx.AsyncClient(transport=httpx.MockTransport(kezelo)) as c:
            return await c.request(method, url, **kw)
    monkeypatch.setattr(T, "_keres", keres)
    return allapot


def _postok(x):
    return [json.loads(r.content)["text"] for r in x["keresek"] if r.method == "POST"]


def _sor(get_db, did):
    conn = get_db()
    try:
        r = conn.execute("SELECT * FROM action_drafts WHERE id = ?", (did,)).fetchone()
        return {**dict(r), "payload": json.loads(r["payload_json"])}
    finally:
        conn.close()


def _par(get_db, *, payload_par: bool = True) -> dict[str, int]:
    """A közlés-figyelő két tervezete (EN előbb, mint élesben). `payload_par=False`: a javítás előtt írt tervezet."""
    ids = {}
    for ny in ("en", "hu"):
        out = T.tervezet(get_db, SZOVEG[ny], LINK[ny], forras="kozles-figyelo", source_message_id=f"kozles:{KULCS}:{ny}")
        assert out["status"] == "jovahagyasra_var", out
        ids[ny] = out["draft_id"]
        if not payload_par:
            conn = get_db()
            p = _sor(get_db, ids[ny])["payload"]
            p.pop("par")
            conn.execute("UPDATE action_drafts SET payload_json = ? WHERE id = ?", (json.dumps(p), ids[ny]))
            conn.commit()
            conn.close()
    return ids


# ── 1. Egy jóváhagyás = a kétnyelvű pár ──────────────────────────────────────────────────────────────────────────

def test_a_kozles_figyelo_tervezetei_part_alkotnak(get_db):
    s = kf.sorozat_cfg(kf.konfig(), "HU_CPI")
    e = {"kulcs": "HU_CPI|2026-10|2026-11-11", "sorozat": "HU_CPI", "tipus": "szint", "idoszak": "2026-10",
         "ertek": 4.1, "elozo": {"ertek": 4.3, "idoszak": "2026-09"}, "mertek": s["olvaso"]["mertek"]}
    d = kf.x_tervezetek(get_db, s, e, {"en": "https://echolotnews.com/en/agora/a1/x",
                                       "hu": "https://echolotnews.com/hu/agora/a2/y"})
    assert [x["nyelv"] for x in d] == ["en", "hu"]
    for x in d:
        assert _sor(get_db, x["draft_id"])["payload"]["par"] == "kozles:HU_CPI|2026-10|2026-11-11"
    assert T.par_csoport("kozles:HU_CPI|2026-10|2026-11-11:hu") == ("kozles:HU_CPI|2026-10|2026-11-11", "hu")
    assert T.par_csoport("feldwebel:42") is None and T.par_csoport("ugynok:3") is None and T.par_csoport(None) is None


def test_a_12_10_i_eset_a_kabin_egy_gombja_mindkettot_kiposztolja(get_db, kulcs, x_api, monkeypatch):
    """A hiba újrajátszva: a Kommandant a MAGYAR kártyán nyom Jóváhagyomot (mint 12-10 23:23-kor) — most az angol is
    kimegy, ugyanabban a körben, egy értesítéssel (eddig egy óráig függő maradt, és ismétlésnek látszott)."""
    import server
    monkeypatch.setattr(server, "get_db", get_db)
    elkuldve = []

    async def push(s):
        elkuldve.append(s)
    monkeypatch.setattr(server, "_telegram_push", push)
    ids = _par(get_db)
    r = _run(server._ui_draft_dont(ids["hu"], "approve"))
    assert _postok(x_api) == [f"{SZOVEG['hu']}\n{LINK['hu']}", f"{SZOVEG['en']}\n{LINK['en']}"]
    assert r["posztolva"] is True and r["urlek"] == ["https://x.com/i/status/900001", "https://x.com/i/status/900002"]
    assert r["par"] == [{"draft_id": ids["en"], "nyelv": "en", "posztolva": True, "url": "https://x.com/i/status/900002"}]
    hu, en = _sor(get_db, ids["hu"]), _sor(get_db, ids["en"])
    assert hu["status"] == en["status"] == "created"
    assert hu["payload"]["tweet_id"] == "900001" and en["payload"]["tweet_id"] == "900002"
    assert en["payload"]["jovahagyta"] == "kabin (a pár)" and hu["decided_at"] == en["decided_at"]
    # EGY értesítés, benne mindkét poszt
    assert len(elkuldve) == 1 and "900001" in elkuldve[0] and "900002" in elkuldve[0]
    assert "Az angol párja is kiment" in elkuldve[0]
    assert T.fuggok(get_db) == []                                          # a munkapadon nem marad a párja


def test_az_angolra_nyomva_is_mindketto_es_a_kattintott_megy_elol(get_db, kulcs, x_api):
    ids = _par(get_db)
    r = _run(T.dont(get_db, ids["en"], "approve"))
    assert _postok(x_api) == [f"{SZOVEG['en']}\n{LINK['en']}", f"{SZOVEG['hu']}\n{LINK['hu']}"]
    assert r["uzenet"].startswith("🐦 Kiposztoltam az X-re: https://x.com/i/status/900001")
    assert "A magyar párja is kiment: https://x.com/i/status/900002" in r["uzenet"]


def test_a_javitas_elott_irt_fuggo_part_is_egyutt_posztolja(get_db, kulcs, x_api):
    """Az élesítéskor függő tervezetek payloadjában nincs `par`: a pár a source_message_id-ből is összeáll."""
    ids = _par(get_db, payload_par=False)
    r = _run(T.dont(get_db, ids["hu"], "approve"))
    assert len(_postok(x_api)) == 2 and r["par"][0]["posztolva"] is True


def test_a_kifejezett_mondat_is_a_part_posztolja(get_db, kulcs, x_api, monkeypatch):
    import feldwebel
    from feldwebel import BridgeContext
    from feldwebel.history import ensure_history_table
    ensure_history_table(get_db)
    push = []

    async def tg(s, *a, **k):
        push.append(s)
    monkeypatch.setattr(feldwebel, "_ctx", BridgeContext(telegram_push=tg, get_db=get_db, llm_chat=None))
    ids = _par(get_db)
    valasz = _run(T.kezel(feldwebel._ctx, "posztold ki a tervezetet: US infláció CPI 2026", "42"))
    assert len(_postok(x_api)) == 2 and "A angol" not in valasz and "Az angol párja is kiment" in valasz
    assert _sor(get_db, ids["en"])["status"] == _sor(get_db, ids["hu"])["status"] == "created"


def test_a_kabin_kartyaja_kimondja_hogy_a_parjaval_megy(get_db):
    import ui_kabin
    _par(get_db)
    T.tervezet(get_db, "Ma az MNB 6,25 százalékon hagyta az alapkamatot.", forras="feldwebel", source_message_id="f:1")
    conn = get_db()
    try:
        d = {x["szoveg"][:10]: x for x in ui_kabin._draftok(conn) if x["fajta"] == "tweet"}
    finally:
        conn.close()
    assert d[SZOVEG["en"][:10]]["par"] is True and d[SZOVEG["hu"][:10]]["par"] is True
    assert d["Ma az MNB "]["par"] is False
    app = (Path(__file__).resolve().parent.parent / "static" / "app" / "app.js").read_text(encoding="utf-8")
    assert "A kétnyelvű párja is vele megy ki" in app and "Kiment a pár:" in app


# ── 2. Egy foglalás: plafon, bukás ───────────────────────────────────────────────────────────────────────────────

def test_ha_a_par_nem_fer_a_napi_plafonba_egyik_sem_megy_ki(get_db, kulcs, x_api, monkeypatch):
    monkeypatch.setenv("TWITTER_NAPI_MAX", "2")
    egy = T.tervezet(get_db, "Egy korábbi mai poszt, külön szöveggel.", forras="f", source_message_id="f:1")["draft_id"]
    assert _run(T.dont(get_db, egy, "approve"))["posztolva"] is True            # 1 hely maradt, a pár 2-t kér
    ids = _par(get_db)
    r = _run(T.dont(get_db, ids["hu"], "approve"))
    assert "napi plafont" in r["error"] and "a kétnyelvű pár 2 helyet kér" in r["error"] and r["status"] == "pending"
    assert len(_postok(x_api)) == 1
    assert _sor(get_db, ids["hu"])["status"] == _sor(get_db, ids["en"])["status"] == "pending"
    monkeypatch.setenv("TWITTER_NAPI_MAX", "3")                                   # elfér: mindkettő megy
    assert _run(T.dont(get_db, ids["hu"], "approve"))["posztolva"] is True and len(_postok(x_api)) == 3


def test_ha_az_elso_bukik_a_parja_sem_megy_ki(get_db, kulcs, x_api):
    ids = _par(get_db)
    x_api["valasz"].append((503, {}))
    ertesitve = []

    async def ertesit(chat_id, szoveg):
        ertesitve.append(szoveg)
    r = _run(T.dont(get_db, ids["hu"], "approve", ertesit=ertesit))
    assert r["posztolva"] is False and len(_postok(x_api)) == 1 and "par" not in r
    assert "A párját (#1 angol) sem posztoltam" in ertesitve[0]
    hu, en = _sor(get_db, ids["hu"]), _sor(get_db, ids["en"])
    assert hu["status"] == en["status"] == "pending" and en["decided_at"] == "" and "utolso_hiba" not in en["payload"]
    assert _run(T.dont(get_db, ids["hu"], "approve"))["posztolva"] is True and len(_postok(x_api)) == 3


def test_ha_a_masodik_bukik_az_elso_kint_a_masodik_fuggo_a_hibaval(get_db, kulcs, x_api):
    ids = _par(get_db)
    x_api["valasz"].extend([(201, {"data": {"id": "777", "text": "x"}}), (503, {})])
    r = _run(T.dont(get_db, ids["hu"], "approve"))
    assert r["posztolva"] is True and r["par"][0]["posztolva"] is False and r["urlek"] == ["https://x.com/i/status/777"]
    assert "❌ Az angol párja (#1) nem ment ki" in r["uzenet"] and "újra jóváhagyható" in r["uzenet"]
    en = _sor(get_db, ids["en"])
    assert en["status"] == "pending" and "503" in en["payload"]["utolso_hiba"]
    assert _run(T.dont(get_db, ids["en"], "approve"))["posztolva"] is True     # újra jóváhagyva kimegy (egyedül)
    assert len(_postok(x_api)) == 3


def test_egyszerre_mindket_kartyara_nyomva_is_ket_poszt(get_db, kulcs, x_api):
    ids = _par(get_db)

    async def egyszerre():
        return await asyncio.gather(T.dont(get_db, ids["hu"], "approve"), T.dont(get_db, ids["en"], "approve"))
    _run(egyszerre())
    assert len(_postok(x_api)) == 2
    assert _sor(get_db, ids["hu"])["status"] == _sor(get_db, ids["en"])["status"] == "created"


# ── 3. Elvetés, nem páros tweet ──────────────────────────────────────────────────────────────────────────────────

def test_az_elvetes_csak_a_megnevezettet_veti_el_az_elvetett_par_nem_megy_ki(get_db, kulcs, x_api):
    ids = _par(get_db)
    assert _run(T.dont(get_db, ids["en"], "reject"))["status"] == "rejected"
    assert _sor(get_db, ids["hu"])["status"] == "pending" and x_api["keresek"] == []
    r = _run(T.dont(get_db, ids["hu"], "approve"))
    assert r["posztolva"] is True and "par" not in r and len(_postok(x_api)) == 1
    assert _sor(get_db, ids["en"])["status"] == "rejected"


def test_a_nem_paros_tweet_ugy_megy_mint_eddig(get_db, kulcs, x_api):
    a = T.tervezet(get_db, "Első saját poszt a mai napról.", forras="feldwebel", source_message_id="feldwebel:42")
    b = T.tervezet(get_db, "Második saját poszt a mai napról.", forras="feldwebel", source_message_id="feldwebel:42")
    r = _run(T.dont(get_db, a["draft_id"], "approve"))
    assert len(_postok(x_api)) == 1 and "par" not in r and "urlek" not in r
    assert _sor(get_db, b["draft_id"])["status"] == "pending" and "par" not in _sor(get_db, a["draft_id"])["payload"]


# ── 4. Az útmutató-illesztés nem nézi az idézett üzenet linkjeit ─────────────────────────────────────────────────

@pytest.fixture
def valodi_utmutatok(monkeypatch):
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    return E.Eljarastar(pgtar.MemKv())


def test_a_12_11_i_kerdes_nem_tolti_be_az_echolot_szerkesztesi_utmutatot(valodi_utmutatok):
    t = valodi_utmutatok
    assert [x["nev"] for x in t.illok(KERDES)] == ["echolot-szerkesztes"]      # a hiba: a link „echolot” + „agora”
    assert t.illok(EB.illesztendo(KERDES)) == []
    with EB.kor(irhat=False, tar=t) as kk:
        assert not EB.kell_elotoltes(KERDES, k=kk) and kk.illok == []
    # a Kommandant SAJÁT linkje továbbra is számít (amit ő illeszt be, az a kérés tárgya)
    sajat = f"Nézd át ezt az agora-szöveget: {LINK['en']}"
    assert EB.illesztendo(sajat) == sajat
    with EB.kor(irhat=False, tar=t) as kk:
        assert EB.kell_elotoltes(sajat, k=kk) and [x["nev"] for x in kk.illok] == ["echolot-szerkesztes"]


def test_a_kimondott_keres_csak_a_sajat_szo(valodi_utmutatok):
    idezett = ("És most?\n\n↩ (válasz erre az üzenetre: «🪖 FELDWEBEL\n\nA szerkesztési útmutatót beolvastam, a "
               "szokott módon igazodom hozzá.»)")
    with EB.kor(irhat=False, tar=valodi_utmutatok) as kk:
        assert not EB.kell_elotoltes(idezett, k=kk)
        assert EB.kell_elotoltes("csináld a szokott módon", k=kk)


# ── 5. „Nem posztoltuk már ki?” — a kód felel ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("szoveg", ["Ezt nem posztoltuk már ki?", "ez már kiment, nem?", "Duplán ment ki?",
                                    "Megint kiment?", "ezt nem posztoltuk mar ki", "Nem ugyanezt tettük ki egy órája?",
                                    "Ez nem dupla?", "Kétszer ment ki?", "Ezt a tweetet nem tettük már ki?"])
def test_ismetles_kerdes_igen(szoveg):
    assert T.ismetles_kerdes(szoveg)


@pytest.mark.parametrize("szoveg", ["Posztoljuk ki újra?", "posztold ki a tervezetet: US infláció CPI", "Mi ez?",
                                    "Mikor jön a következő CPI?", "köszi", "Ez már kiment.", "",
                                    "Ez a szám megint 3,7%?", "Ugyanaz, mint az előbb?"])
def test_ismetles_kerdes_nem(szoveg):
    """A felszólítás, a tartalmi kérdés („megint 3,7%?”) és a kérdőjel nélküli kijelentés a modellhez megy."""
    assert not T.ismetles_kerdes(szoveg)


def _kiment(get_db, did, tweet_id, posztolva):
    conn = get_db()
    try:
        T._frissit(conn, did, "created", posztolva, {"tweet_id": tweet_id, "url": f"https://x.com/i/status/{tweet_id}",
                                                     "posztolva": posztolva, "jovahagyta": "kabin"})
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def fw(monkeypatch, get_db):
    import feldwebel
    from feldwebel import BridgeContext, responder
    from feldwebel.history import ensure_history_table
    ensure_history_table(get_db)
    naplo = {"push": [], "llm": 0}

    async def push(s, *a, **k):
        naplo["push"].append(s)

    async def kapu(payload, purpose=""):
        naplo["llm"] += 1
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Rendben."}}]}, None, []

    async def kulso():
        return []
    monkeypatch.setattr(feldwebel, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    return feldwebel._ctx, naplo, responder


def test_a_12_11_i_kerdesre_a_kod_felel_a_par_masik_fele(fw, get_db):
    """A 12-10-i állapot (a magyar 22:23:56 UTC, az angol 23:24:17 UTC) és a Kommandant 00:24-es kérdése: a Feldwebel
    a modell nélkül felel — nem ismétlés, a magyar párja 23:23-kor ment ki, a kettő között 60 perc telt el."""
    ctx, naplo, responder = fw
    ids = _par(get_db)
    _kiment(get_db, ids["hu"], "2131152964702048346", "2026-12-10T22:23:56+00:00")
    _kiment(get_db, ids["en"], "2131168150922129445", "2026-12-10T23:24:17+00:00")
    valasz = _run(responder.respond(KERDES, "42"))
    assert naplo["llm"] == 0
    assert valasz.startswith("Nem ismétlés. Ez az angol poszt (12-11 00:24, https://x.com/i/status/2131168150922129445)")
    assert "A magyar párja 12-10 23:23-kor ment ki: https://x.com/i/status/2131152964702048346." in valasz
    assert "60 perc telt el" in valasz and "Forrás: a Bridge tweet-naplója" in valasz
    assert "FELDWEBEL" in naplo["push"][-1] and "Nem ismétlés" in naplo["push"][-1]
    from feldwebel.history import get_history
    h = get_history("42")
    assert h[-2]["role"] == "user" and h[-2]["content"] == KERDES and h[-1]["content"] == valasz


def test_valodi_ismetles_kimondva(fw, get_db):
    ctx, naplo, responder = fw
    a = T.tervezet(get_db, "Ma az MNB 6,25 százalékon hagyta az alapkamatot.", forras="feldwebel",
                   source_message_id="feldwebel:42")["draft_id"]
    b = T.tervezet(get_db, "Ma az MNB 6,25 százalékon hagyta az alapkamatot.", forras="feldwebel",
                   source_message_id="feldwebel:43")["draft_id"]
    _kiment(get_db, a, "111", "2026-12-10T10:00:00+00:00")
    _kiment(get_db, b, "222", "2026-12-10T11:00:00+00:00")
    kerdes = ("Ez nem dupla?\n\n↩ (válasz erre az üzenetre: «🪖 FELDWEBEL\n\n🐦 Kiposztoltam az X-re: "
              "https://x.com/i/status/222\n«Ma az MNB 6,25 százalékon hagyta az alapkamatot.»»)")
    valasz = _run(responder.respond(kerdes, "42"))
    assert naplo["llm"] == 0 and valasz.startswith("Igen, ez ismétlés. Ugyanez a szöveg 12-10 11:00-kor már kiment: "
                                                   "https://x.com/i/status/111.")


def test_egyedi_poszt_nem_ismetles(fw, get_db):
    ctx, naplo, responder = fw
    a = T.tervezet(get_db, "Egyetlen saját poszt.", forras="feldwebel", source_message_id="feldwebel:42")["draft_id"]
    _kiment(get_db, a, "333", "2026-12-10T10:00:00+00:00")
    kerdes = ("Ezt nem posztoltuk már ki?\n\n↩ (válasz erre az üzenetre: «🪖 FELDWEBEL\n\n🐦 Kiposztoltam az X-re: "
              "https://x.com/i/status/333\n«Egyetlen saját poszt.»»)")
    assert _run(responder.respond(kerdes, "42")).startswith("Nem ismétlés. Ezzel a szöveggel és linkkel csak ez az egy")
    assert naplo["llm"] == 0


def test_ami_nem_ilyen_kerdes_az_a_modellhez_megy(fw, get_db):
    """Nem ismétlés-kérdés, vagy a poszt nincs a naplóban → None: a rendes kör (a modell) felel."""
    ctx, naplo, responder = fw
    ids = _par(get_db)
    _kiment(get_db, ids["en"], "2131168150922129445", "2026-12-10T23:24:17+00:00")
    assert _run(T.ismetles_kezel(ctx, KERDES.replace("Ezt nem posztoltuk már ki?", "Mi ez?"), "42")) is None
    assert _run(T.ismetles_kezel(ctx, KERDES.replace("2131168150922129445", "999"), "42")) is None
    assert _run(T.ismetles_kezel(ctx, "Ezt nem posztoltuk már ki?", "42")) is None        # idézet nélkül
    _run(responder.respond(KERDES.replace("Ezt nem posztoltuk már ki?", "Mi ez?"), "42"))
    assert naplo["llm"] >= 1


def test_a_horog_sosem_dob(fw, monkeypatch):
    ctx, naplo, responder = fw

    def rossz(*a, **k):
        raise RuntimeError("a tár nem érhető el")
    monkeypatch.setattr(T, "ismetles_valasz", rossz)
    assert _run(T.ismetles_kezel(ctx, KERDES, "42")) is None
