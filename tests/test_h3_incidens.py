# Forrás: hermes-agent tests/cron/test_cron_incidents.py + test_cron_incidents_resolve.py + test_cron_inbox_delivery.py @ 90f5ed2 (MIT) — a Postgres-tár memória-párján, a Bridge hibajeleivel (cron, DELPHOI, önjavítás, HOPSZ) és a kabinnal.
"""INCIDENSEK, ÜRES FUTÁS, POSTALÁDA, KABIN ÉS TELEGRAM-GOMB (Hermes 3. hullám).

Amit őriznek (ÁTVÉTELI PRÓBÁK):
  1. Ugyanaz a hiba NYUGTÁZÁS UTÁN nem riaszt újra; a csak mért időtartamban eltérő hiba is ugyanaz; a más szövegű
     hiba új incidens, és szól.
  2. Az üres DELPHOI-futás (0/12 ledger-sor) INCIDENS lesz; nyugtázás után a következő hét ugyanilyen köre csendes; a
     helyreállt kör megoldottnak jelöli.
  3. A Hermes életciklusa: a sikeres futás `megoldva`-ra teszi, és a megoldott hiba ismétlődése újra szól; a
     nyugtázott (lezárt) egy sikeres futás után is lezárva marad.
  4. Az önjavítás Telegram-mondata a nyugtázás után elmarad, a Faber-kérelem útja változatlan.
  5. A postaláda a meglévő `messages` csatorna; a sora a SiliconFlow-kontextusból kizárt.
  6. A kabin: süti nélkül 401; a javaslat elfogadása / elvetése és az incidens nyugtázása hitelesített POST; az
     állapotban ott a `kezdemenyezes`; a javaslatok.js kiszolgálva.
  7. A Telegram-gomb: a javaslat-gomb a szerver gombkezelőjén át (nyugta, billentyűzet le, válasz).
"""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import incidens as I
import javaslat as J

T0 = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    I._alaphelyzet()
    I._teszt_tar()
    J._alaphelyzet()
    J._teszt_tar()
    monkeypatch.delenv("INCIDENS", raising=False)
    monkeypatch.delenv("INCIDENS_ISMETLES_ORA", raising=False)
    yield
    I._alaphelyzet()
    J._alaphelyzet()


def _run(c):
    return asyncio.run(c)


# ══ 1. INCIDENS: csoportosítás, nyugtázás ══════════════════════════════════════════════════════════════════════

class TestIncidens:
    def test_uj_hiba_uj_incidens(self):
        iid, uj, r = I.felvesz("daily_briefing", "HTTP 402 insufficient balance", most=T0)
        assert uj and r["allapot"] == "eszlelt" and r["hibafajta"] == "penz"

    def test_ugyanaz_az_alairas_egy_incidens(self):
        a, _, _ = I.felvesz("f", "Timeout after 600s", most=T0)
        b, uj, r = I.felvesz("f", "timeout   AFTER 612s", most=T0 + timedelta(minutes=1))
        assert a == b and not uj and r["darab"] == 2

    def test_mas_szoveg_uj_incidens(self):
        a, _, _ = I.felvesz("f", "HTTP 500", most=T0)
        b, uj, _ = I.felvesz("f", "HTTP 503", most=T0)
        assert a != b and uj

    def test_hiba_csonkolva_es_kitakarva(self):
        _, _, r = I.felvesz("f", "kulcs: sk-ant-api03-" + "x" * 40 + " " + "y" * 900, most=T0)
        assert len(r["hiba"]) <= I.MAX_HIBA_KAR and "x" * 40 not in r["hiba"]

    def test_hibafajtak(self):
        assert I.hibafajta("HTTP 429 rate limit") == "rate_limit"
        assert I.hibafajta("időtúllépés (10 perc)") == "timeout"
        assert I.hibafajta("RefreshError: invalid_grant") == "auth"
        assert I.hibafajta("") == "ismeretlen"

    def test_nyugtazas_utan_nem_riaszt_ujra(self):
        assert I.riasszon("daily_briefing", "hibás futás: empty_response", most=T0)
        assert I.riasszon("daily_briefing", "hibás futás: empty_response", most=T0 + timedelta(days=1))   # mint ma
        iid = I.nyitottak()[0]["id"]
        assert I.nyugtaz(iid)
        for nap in range(2, 6):
            assert not I.riasszon("daily_briefing", "hibás futás: empty_response", most=T0 + timedelta(days=nap))
        assert I.riasszon("daily_briefing", "hibás futás: unhandled_tool_call", most=T0 + timedelta(days=7))

    def test_csak_az_idotartam_mas_nyugtazva_marad(self):
        I.riasszon("f", "idle for 603s (limit 600s)", most=T0)
        I.nyugtaz(I.nyitottak()[0]["id"])
        assert not I.riasszon("f", "idle for 1204s (limit 600s)", most=T0 + timedelta(hours=1))

    def test_ismetlesi_ablak(self, monkeypatch):
        monkeypatch.setenv("INCIDENS_ISMETLES_ORA", "24")
        assert I.riasszon("f", "x", most=T0)
        assert not I.riasszon("f", "x", most=T0 + timedelta(hours=3))
        assert I.riasszon("f", "x", most=T0 + timedelta(hours=25))

    def test_megoldva_es_ujranyilik(self):
        I.riasszon("f", "x", most=T0)
        assert I.megoldva("f") == 1
        assert I.lista("megoldva")
        assert I.riasszon("f", "x", most=T0 + timedelta(hours=1))      # a megoldott hiba ismétlődése újra szól

    def test_nyugtazott_a_sikeres_futas_utan_is_lezart(self):
        I.riasszon("f", "x", most=T0)
        I.nyugtaz(I.nyitottak()[0]["id"])
        assert I.megoldva("f") == 0
        assert not I.riasszon("f", "x", most=T0 + timedelta(days=3))

    def test_kikapcsolva_mindig_szol_es_nem_ir(self, monkeypatch):
        monkeypatch.setenv("INCIDENS", "ki")
        assert I.riasszon("f", "x", most=T0) and I.lista() == []

    def test_a_tar_hibaja_nem_nemit(self, monkeypatch):
        class Rossz(I.MemTar):
            def tr(self):
                raise RuntimeError("PG leállt")
        I._teszt_tar(Rossz())
        assert I.riasszon("f", "x", most=T0) is True


# ══ 2. ÜRES DELPHOI-FUTÁS = INCIDENS ═══════════════════════════════════════════════════════════════════════════

def test_ures_delphoi_futas_incidens_es_nyugtazva_csend():
    from plugins import delphoi
    kuldott = []

    async def tg(s):
        kuldott.append(s)
    rep = {"ran": 12, "results": [{"entity_key": f"e{i}", "ok": False, "error": "HTTP 402"} for i in range(12)]}
    _run(delphoi._hianyos_kor_jelzes({"telegram": tg}, rep, 0))
    assert len(kuldott) == 1 and "EGY SEM" in kuldott[0]
    nyitott = I.nyitottak()
    assert len(nyitott) == 1 and nyitott[0]["hibafajta"] == "ures" and nyitott[0]["feladat"] == "delphoi_nowcast_weekly"
    I.nyugtaz(nyitott[0]["id"])
    _run(delphoi._hianyos_kor_jelzes({"telegram": tg}, rep, 0))       # a következő hét ugyanilyen köre: csend
    assert len(kuldott) == 1
    _run(delphoi._hianyos_kor_jelzes({"telegram": tg}, {"ran": 12, "results": []}, 12))
    assert I.nyitottak() == []


# ══ 3. ÖNJAVÍTÁS: a nyugtázott lelet nem csörög, a Faber-kérelem útja marad ═════════════════════════════════════

def test_onjavitas_nyugtazva_csend_a_faber_ut_marad(tmp_path):
    import onjavitas as O
    p = tmp_path / "o.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE shared_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, value TEXT NOT "
              "NULL, category TEXT DEFAULT 'general', tags TEXT DEFAULT '', updated_by TEXT NOT NULL, created_at TEXT "
              "NOT NULL, updated_at TEXT NOT NULL)")
    c.commit()
    c.close()

    def get_db():
        return sqlite3.connect(p)

    def memoria_ir(get_db_, key, value, **kw):
        conn = get_db_()
        conn.execute("INSERT INTO shared_memory (key, value, updated_by, created_at, updated_at) VALUES (?, ?, 't', "
                     "'x', 'x')", (key, value))
        conn.commit()
        conn.close()
    faber, tg = [], []

    async def t(s):
        tg.append(s)
    lelet = {"verdict": "persistent", "summary": "TARTÓS: searxng hibás",
             "evidence": [{"probe": "json_api", "ok": False, "detail": "HTTP 403"}]}
    _run(O.kor({"components": {"searxng": lelet}}, get_db=get_db, memoria_ir=memoria_ir,
               faber_kerelem=lambda k: faber.append(k) or 1, telegram=t, most=1000.0))
    assert len(faber) == 1 and len(tg) == 1
    I.nyugtaz(I.nyitottak()[0]["id"])
    _run(O.kor({"components": {"searxng": lelet}}, get_db=get_db, memoria_ir=memoria_ir,
               faber_kerelem=lambda k: faber.append(k) or 1, telegram=t, most=1000.0 + O.ISMETLES_TILTAS_S + 1))
    assert len(faber) == 2 and len(tg) == 1           # a kérelem ment (az útja változatlan), a csörgés nem


# ══ 4. POSTALÁDA ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_postalada_a_messages_csatornan_sf_kizarva(get_db):
    import futar_kliens
    mid = I.postaladaba("hirosszefoglalo", "Három új hír…", get_db=get_db)
    assert mid
    c = get_db()
    r = c.execute("SELECT sender, recipient, subject FROM messages WHERE id = ?", (mid,)).fetchone()
    sf = c.execute(f"SELECT COUNT(*) FROM messages WHERE id = ? AND {futar_kliens.SF_KIZARAS_SQL}", (mid,)).fetchone()[0]
    c.close()
    assert (r["sender"], r["recipient"]) == ("cron:hirosszefoglalo", "kommandant") and sf == 0


def test_futasnaplo_szoveg():
    I.kimaradt("f", 3, elso=T0, reszlet="egy pótló futásba összevonva", most=T0)
    I.futas_konyvel("f", "nincs_valtozas", most=T0 + timedelta(minutes=1))
    sorok = I.futasok("f")
    assert I.futas_szoveg(sorok[1]).startswith("kimaradt ×3") and "nem változott" in I.futas_szoveg(sorok[0])
    with pytest.raises(ValueError):
        I.futas_konyvel("f", "bogus")


# ══ 5. KABIN ═══════════════════════════════════════════════════════════════════════════════════════════════════

TOKEN = "123456:TESZT-BOT-TOKEN"


def _app(get_db):
    from fastmcp import FastMCP
    import ui_kabin as ui
    deps = {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42", "ugynokok": lambda: {},
            "llm_allapot": lambda: {"elerheto": False}, "jelenlet": lambda rows: {}}
    mcp = FastMCP("h3-teszt")
    ui.regisztral(mcp, deps)
    return mcp.http_app(stateless_http=True)


async def _keres(app, method, path, *, suti=True, **kw):
    import httpx
    import ui_kabin as ui
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"} if suti else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.request(method, path, headers=fej, **kw)


MERES = {"cel": "c", "adat": "3 levél", "netto": "10 perc/hét", "etalon": "kézzel"}


def test_kabin_sutivel_dont_sutinelkul_401(get_db):
    import kezdemenyezes as K
    J.beallit(get_db=get_db)
    J.elfogado_beallit("ugynok", lambda r, ki: {"ok": True, "uzenet": "Elindult."})
    a = J.javaslat_felvesz(forras="katalogus", cim="A", leiras="d", terv={"tipus": "ugynok", "meres": MERES},
                           dedup_kulcs="a")
    b = J.javaslat_felvesz(forras="katalogus", cim="B", leiras="d", terv={"tipus": "ugynok", "meres": MERES},
                           dedup_kulcs="b")
    I.riasszon("daily_briefing", "hibás futás: x", most=T0)
    app = _app(get_db)
    for m, ut in (("GET", "/api/ui/javaslatok"), ("POST", "/api/ui/javaslat/dont"), ("POST", "/api/ui/incidens/nyugtaz")):
        assert _run(_keres(app, m, ut, suti=False, json={"id": a["id"], "muvelet": "elfogad"})).status_code == 401
    assert J.keres(a["id"])["allapot"] == "fuggo"
    d = _run(_keres(app, "GET", "/api/ui/javaslatok")).json()
    assert [x["cim"] for x in d["javaslatok"]["fuggo"]] == ["A", "B"] and d["incidensek"]["nyitott"]
    assert {m["cim"] for m in d["javaslatok"]["fuggo"][0]["meres"]} == {"Cél", "Adat", "Nettó", "Etalon"}
    r = _run(_keres(app, "POST", "/api/ui/javaslat/dont", json={"id": a["id"], "muvelet": "elfogad"}))
    assert r.status_code == 200 and "Elindult." in r.json()["uzenet"] and "/app/" in r.json()["uzenet"]
    r = _run(_keres(app, "POST", "/api/ui/javaslat/dont", json={"id": b["id"], "muvelet": "elvet"}))
    assert r.status_code == 200 and J.keres(b["id"])["allapot"] == "elvetve"
    iid = I.nyitottak()[0]["id"]
    assert _run(_keres(app, "POST", "/api/ui/incidens/nyugtaz", json={"id": iid})).json() == {"ok": True}
    assert _run(_keres(app, "POST", "/api/ui/incidens/nyugtaz", json={"id": iid})).status_code == 400
    js = _run(_keres(app, "GET", "/app/javaslatok.js", suti=False))
    assert js.status_code == 200 and "kezdemenyezesBlokk" in js.text
    K._DEPS.clear()


def test_munkapad_a_blokkot_rajzolja():
    from pathlib import Path
    app_js = (Path(__file__).resolve().parent.parent / "static" / "app" / "app.js").read_text(encoding="utf-8")
    assert "import { kezdemenyezesBlokk } from './javaslatok.js'" in app_js
    assert "kezdemenyezesBlokk(a.kezdemenyezes" in app_js


# ══ 6. TELEGRAM-GOMB a szerver gombkezelőjén át ═════════════════════════════════════════════════════════════════

def test_javaslat_gomb_a_szerveren(get_db, monkeypatch):
    import server
    import kezdemenyezes as K
    naplo = []

    async def api(metodus, adat):
        naplo.append((metodus, adat))
        return True

    async def push(t):
        naplo.append(("push", t))
    monkeypatch.setattr(server, "_telegram_api", api)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "42")
    server._GOMB_LATTA.clear()
    K.beallit(get_db=get_db, bot_token=lambda: TOKEN, chat_id=lambda: "42")
    rec = J.javaslat_felvesz(forras="katalogus", cim="A", leiras="d", terv={"tipus": "ugynok", "meres": MERES},
                             dedup_kulcs="gomb")
    adat = J.gomb_adat("v", rec["id"], TOKEN)
    cq = {"id": "cq1", "from": {"id": "42"}, "data": adat, "message": {"message_id": 5, "chat": {"id": 42}}}
    assert _run(server._gomb_kezel(cq)) == "javaslat"
    assert [x[0] for x in naplo] == ["answerCallbackQuery", "editMessageReplyMarkup", "push"]
    assert "nem ajánlom újra" in naplo[-1][1] and J.keres(rec["id"])["allapot"] == "elvetve"
    K._DEPS.clear()


# ══ 7. A FELDWEBEL HORGA és A CRON HORGAI (forrás-szerződés) ══════════════════════════════════════════════════

def test_a_horgok_a_helyukon():
    import inspect
    import server
    from feldwebel import responder
    cron = inspect.getsource(server._cron_loop)
    assert "cron_rend.dontes(r, now_dt)" in cron and "await cron_rend.elotte(r)" in cron
    assert "kezdemenyezes.cron_lepes(now_local)" in cron and "incidens.riasszon(r[\"name\"], f\"hibás futás" in cron
    assert "incidens.ures_futas(r[\"name\"]" in cron and "cron_rend.toldas(r[\"name\"])" in cron
    assert "incidens.postalada_hatter(get_db, task_id, r[\"name\"])" in cron
    assert "cron_rend.ugynok_bemenet_rid(rid" in inspect.getsource(__import__("feladat_ugynok").cron_indit)
    # a feladat-ügynök ága a monitor UTÁN: a változatlan figyelő az ügynököt el sem indítja
    assert cron.index("await cron_rend.elotte(r)") < cron.index("feladat_ugynok.cron_indit(")
    assert "_kezdemenyezes.szobeli_kezel(ctx, text, chat_id)" in inspect.getsource(responder)


def test_postalada_var_a_kesz_futast_a_kabinba(get_db):
    c = get_db()
    c.executescript("CREATE TABLE IF NOT EXISTS ai_tasks (id INTEGER PRIMARY KEY, title TEXT, status TEXT);"
                    "CREATE TABLE IF NOT EXISTS ai_task_results (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER,"
                    " content TEXT);")
    c.execute("INSERT INTO ai_tasks (id, title, status) VALUES (7, 'Cron: heti_makro', 'running')")
    c.commit()
    c.close()
    lepes = {"n": 0}

    async def alszik(s):
        lepes["n"] += 1
        if lepes["n"] == 3:                      # a feladat dolgozik, aztán elkészül
            c2 = get_db()
            c2.execute("INSERT INTO ai_task_results (task_id, content) VALUES (7, 'A heti makró-összefoglaló.')")
            c2.execute("UPDATE ai_tasks SET status = 'completed' WHERE id = 7")
            c2.commit()
            c2.close()
    assert _run(I.postalada_var(get_db, 7, "heti_makro", poll_s=1, var_s=100, alszik=alszik)) == "postalada"
    c = get_db()
    r = c.execute("SELECT message FROM messages WHERE sender = 'cron:heti_makro'").fetchone()
    c.close()
    assert r["message"] == "A heti makró-összefoglaló."
    assert I.futasok("heti_makro")[0]["allapot"] == "kesz"


def test_postalada_ures_futas_incidens(get_db):
    c = get_db()
    c.executescript("CREATE TABLE IF NOT EXISTS ai_tasks (id INTEGER PRIMARY KEY, title TEXT, status TEXT);"
                    "CREATE TABLE IF NOT EXISTS ai_task_results (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER,"
                    " content TEXT);")
    c.execute("INSERT INTO ai_tasks (id, title, status) VALUES (8, 'Cron: x', 'completed')")
    c.commit()
    c.close()
    assert _run(I.postalada_var(get_db, 8, "x", poll_s=1, var_s=5)) == "ures"
    assert I.nyitottak()[0]["hibafajta"] == "ures"
