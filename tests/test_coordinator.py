"""COORDINATOR (2026-11-30) — az ügygazda: amit egy ügynök a Kommandant kéréséből másnak átad, azt végigviszi, és a
végén EGYSZER jelent. Hálózat nélkül: hamis kapu (terv, összevetés), hamis végrehajtó, hamis Faber-események.

A Kommandant (11-30): „a mi rendszerünknek A FELADAT MEGOLDÁSA a feladata — és nem az, hogy mindenkit mindenkihez
küldözgessék.” „Hogy az adott feladatot Ő amúgy kiad-e alügynöknek … az nem érdekel bennünket. Az érdekel bennünket,
hogy végrehajtja-e a feladatot.”

A mai két eset végigjátszva:
  * #13: a Leutnant a Fabernek adja → ügy nyílik → a Faber üzenetei (megkaptam, dolgozik, kapu, élesítve, 4× „nincs
    mit eldönteni”) → EGY „Kész:” üzenet, belső útvonal nélkül; a rutin elnyelve, a [Mehet] nem.
  * heti fitnesz (#14): a Feldwebel kívánsága → jóváhagyásra vár (a Mehet-kérés kimegy, a Coordinator nem szól) →
    élesítve → a kérdés még nincs megválaszolva → a deploy után a Coordinator maga válaszol → EGY zárójelentés.
  * várakozás: „holnap 14:00 után” → időzített visszatérés, előtte semmi.
  * negatív: ügyön kívüli Faber-üzenet változatlanul megy; `COORDINATOR=ki` mindent a régi úton hagy.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime

import pytest

import cimzett
import coordinator as C
import faber_relay
import feladat_fokonyv as FK
import llm_kapu
import nyom
import pgtar
from feldwebel import responder

TOKEN = "123456:TESZT-BOT"


def _ts(ev, ho, nap, ora, perc=0) -> float:
    return datetime(ev, ho, nap, ora, perc, tzinfo=C.BP).timestamp()


MOST = _ts(2026, 11, 30, 15, 0)

TOVABBI_DDL = """
CREATE TABLE IF NOT EXISTS telegram_history (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
  role TEXT NOT NULL, agent_id TEXT DEFAULT 'deepseek', content TEXT NOT NULL, timestamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT DEFAULT '',
  assigned_to TEXT NOT NULL DEFAULT '', assigned_by TEXT NOT NULL DEFAULT '', priority TEXT DEFAULT 'normal',
  status TEXT DEFAULT 'pending', deadline TEXT, created_at TEXT NOT NULL DEFAULT '', updated_at TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS uploads (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, mime_type TEXT NOT NULL,
  content_text TEXT DEFAULT '', content_base64 TEXT DEFAULT '', uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, description TEXT, context TEXT,
  assigned_by TEXT, status TEXT, error_code TEXT, created_at TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS ai_task_results (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, agent TEXT,
  role TEXT, content TEXT, timestamp TEXT);
"""

#: a belső útvonal szavai — a zárójelentésben egyik sem lehet
UTVONAL = ("Faber", "Leutnant", "Feldwebel", "átad", "továbbít", "kérelem", "alügynök", "ai_task", "Kimi")


def _run(c):
    return asyncio.run(c)


class HamisLLM:
    """A `llm_kapu.strukturalt` helyére: sémánként sorban adja a válaszokat; a hívást naplózza."""

    def __init__(self):
        self.sor: dict[str, list] = {"Terv": [], "Osszevetes": []}
        self.hivasok: list[dict] = []

    async def __call__(self, rendszer, szoveg, sema, *, szint, max_tokens, purpose):
        self.hivasok.append({"sema": sema.__name__, "purpose": purpose, "szint": szint, "szoveg": szoveg})
        q = self.sor.get(sema.__name__) or []
        return (q.pop(0), None) if q else (None, {"code": "nincs_valasz"})


@pytest.fixture
def ugy(get_db, monkeypatch):
    import feldwebel as fw
    from feldwebel import BridgeContext
    c = get_db()
    c.executescript(TOVABBI_DDL)
    c.commit()
    c.close()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    for v in ("COORDINATOR", "BIZALOM_MOD", "FELADAT_FOKONYV", "ELOKESZITES_CSENDES", "BRIDGE_PG_DSN",
              "PIAC_ELTERES_PG_DSN", "ELSO_KOZLES_PG_DSN", "BRIDGE_PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN"):
        monkeypatch.delenv(v, raising=False)
    nt = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: nt)
    monkeypatch.setattr(FK, "_DEPS", {})
    monkeypatch.setattr(FK, "_PK", {"ido": 0.0, "ertek": None})
    monkeypatch.setattr(FK, "_KOV", {"ido": 0.0})
    monkeypatch.setattr(C, "_DEPS", {})
    import faber_sor
    _sor = faber_sor.MemSor()
    monkeypatch.setattr(faber_sor, "sor", lambda: _sor)
    ns = type("NS", (), {})()
    ns.get_db, ns.tar, ns.kv = get_db, FK.MemFokonyv(), pgtar.MemKv()
    ns.kuldott, ns.elozmeny, ns.vegrehajtas, ns.faber_ujra, ns.push = [], [], [], [], []
    ns.llm, ns.ora = HamisLLM(), [MOST]
    ns.vegrehajto_valasz = []

    async def kuld(szoveg, f):
        ns.kuldott.append(szoveg)

    async def vegrehajto(f, utasitas):
        ns.vegrehajtas.append(utasitas)
        return (ns.vegrehajto_valasz.pop(0) if ns.vegrehajto_valasz else "Megcsináltam."), None

    def faber_kivansag(szoveg, repo="bridge", kommandant_szava=""):
        ns.faber_ujra.append((szoveg, repo, kommandant_szava))
        return 900 + len(ns.faber_ujra)

    async def push(s):
        ns.push.append(s)
    FK.beallit(get_db=get_db, kuld=kuld, elozmeny=lambda hid, s, szerep="assistant": ns.elozmeny.append((hid, szerep, s)),
               chat_id=lambda: "42", tar=ns.tar, kv=ns.kv, forras=lambda: None)
    C.beallit(get_db=get_db, llm=ns.llm, vegrehajto=vegrehajto, faber_kivansag=faber_kivansag, most=lambda: ns.ora[0])
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=None))
    ns.ctx = fw._ctx
    yield ns
    C._FUT.clear()
    C._UJRA.clear()
    C._SOR.clear()
    FK._FUTO.clear()


def faber_ir(get_db, targy: str, uzenet) -> int:
    conn = get_db()
    try:
        cur = conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, priority) "
                           "VALUES (?, 'faber', 'kommandant', ?, ?, 'normal')",
                           (datetime.now().astimezone().isoformat(), targy,
                            uzenet if isinstance(uzenet, str) else json.dumps(uzenet, ensure_ascii=False)))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


async def faber_esemeny(ns, targy: str, uzenet) -> None:
    """A Faber egy üzenete a Bridge-en (mint a `/api/messages` POST), és a Coordinator jelzése."""
    faber_ir(ns.get_db, targy, uzenet)
    C.jelez("faber")
    await C.var_hatter()


def _relay_adat(get_db) -> list[dict]:
    conn = get_db()
    try:
        sorok = conn.execute("SELECT message FROM messages WHERE recipient = 'faber' ORDER BY id").fetchall()
    finally:
        conn.close()
    return [json.loads(faber_relay.ellenoriz(faber_relay.kulcs(TOKEN), r["message"])["adat"]) for r in sorok]


def _ugyek(ns) -> list:
    return [f for f in ns.tar.lista(limit=50) if f.tipus == "ugy"]


# ══ 1. A #13 ESETE: a Leutnant a Fabernek adja → EGY „Kész” ══════════════════════════════════════════════════════

KOMMANDANT_13 = "Leutnant, írd át a #13 címét erre: Telegram channel + content pipeline"
KIVANSAG_13 = ("A Leutnant tudja módosítani a Bridge-feladatlistát (update_task): a #13 címét írja át „Telegram channel "
               "+ content pipeline”-ra, az állapota pending marad. Most csak create_task és list_tasks van nála.")


def test_a_13_eset_egy_kesz_uzenet_a_rutin_elnyelve(ugy):
    ugy.llm.sor["Terv"].append(C.Terv(cim="A #13 címének átírása", feltetel="a #13 címe „Telegram channel + content "
                                      "pipeline”", lepesek=["update_task a Leutnantnak", "a #13 átírva"]))
    ugy.llm.sor["Osszevetes"].append(C.Osszevetes(
        teljesult=True, kovetkezo="lezar", indok="élesítve, a cím átírva",
        jelentes=("Kész: a #13 címe most „Telegram channel + content pipeline”. A Faber #21 élesítette, a Leutnant adta "
                  "át neki. Az állapota pending maradt.")))

    async def fo():
        kor = {"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}
        r = json.loads(await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_13,
                                                                     "repo": "bridge"}, ugy.ctx, kor=kor))
        assert r["ok"] and r["ugy"]["jel"].startswith("#F") and r["relay"]
        assert "Coordinator" in r["uzenet"] and "ő maga válaszol" not in r["uzenet"]
        await C.var_hatter()
        f = _ugyek(ugy)[0]
        assert f.cel == KOMMANDANT_13 and f.forras["szerep"] == "leutnant" and f.forras["csatorna"] == "telegram"
        assert f.cim == "A #13 címének átírása" and len(f.terv) == 2           # a terv (Sonnet, a szint-táblából)
        assert ugy.llm.hivasok[0]["purpose"] == "coordinator/terv" and ugy.llm.hivasok[0]["szint"] == "kozep"
        assert llm_kapu.SZEMELYES_JEL in ugy.llm.hivasok[0]["szoveg"]
        # a relay: a Faber azonnali nyugtája a kabinba megy, a kívánság az ügyé, és viszi a Kommandant szavát
        adat = _relay_adat(ugy.get_db)[0]
        assert adat["csatorna"] == "web" and adat["csendes"] is True
        assert adat["kommandant_szava"] == KOMMANDANT_13 and adat["forras"] == "leutnant"
        # a Faber útja (mind a Kommandant Telegramjára menne)
        await faber_esemeny(ugy, "faber:uzenet", f"🔧 Faber #21: megkaptam. Tanulom (bridge).\n„{KIVANSAG_13[:300]}”")
        await faber_esemeny(ugy, "faber:esemeny", {"id": 21, "allapot": "dolgozik", "szoveg": ""})
        await faber_esemeny(ugy, "faber:esemeny", {"id": 21, "allapot": "jovahagyasra_var", "szoveg": ""})
        await faber_esemeny(ugy, "faber:kapu", {"id": 21, "repo": "bridge", "kivansag": KIVANSAG_13,
                                                "jelentes": "Megírtam az update_task-ot, 4 teszt zöld.", "kod": "k1"})
        assert ugy.kuldott == []                                               # dolgozik, döntésre vár: csend
        f = _ugyek(ugy)[0]
        p = f.resztvevok[0]
        assert p["ref"]["kerelem"] == 21 and p["allapot"] == C.DONTES
        await faber_esemeny(ugy, "faber:esemeny", {"id": 21, "allapot": "elesitve", "szoveg": ""})
        await faber_esemeny(ugy, "faber:uzenet", "🔧 Faber #21: élesítve ✅ (Claus Bridge, feltöltve, a deploy indul).")
        for _ in range(4):
            await faber_esemeny(ugy, "faber:uzenet", "🔧 Faber #21: nincs mit eldönteni (állapot: elesitve).")
        return _ugyek(ugy)[0]
    f = _run(fo())
    assert len(ugy.kuldott) == 1, ugy.kuldott
    u = ugy.kuldott[0]
    assert u.startswith(f"🧭 <b>COORDINATOR</b> · #F{f.id}") and "Kész: a #13 címe most" in u
    assert "Az állapota pending maradt." in u
    for szo in UTVONAL:
        assert szo.lower() not in u.lower(), szo                              # a belső útvonal nem kerül bele
    assert f.allapot == "kesz" and f.eredmeny.startswith("Kész:")
    # a kabin ablaka (ahol kérdezte: a Leutnanté) és a Leutnant előzménye
    conn = ugy.get_db()
    try:
        kabin = conn.execute("SELECT subject, message FROM messages WHERE sender = ?", (f"feladat:{f.id}",)).fetchall()
    finally:
        conn.close()
    assert any("ablak=leutnant" in r["subject"] and "Kész:" in r["message"] for r in kabin)
    assert any(h == "leutnant:42" and "Kész:" in s for h, _, s in ugy.elozmeny)
    # egy hang: a résztvevő rutinja elnyelve (a lezárás után is egy ideig), a döntést kérő üzenet nem
    assert C.elnyel_faber(21, "🔧 Faber #21: élesítve ✅ (Claus Bridge, feltöltve, a deploy indul).")
    assert C.elnyel_faber(21, "🔧 Faber #21: nincs mit eldönteni (állapot: elesitve).")
    assert not C.elnyel_faber(21, "🔧 Faber #21: megtanultam, kipróbáltam magamon. Élesítsem?")
    assert not C.elnyel_faber(21, "Faber #21 (felhő): kész", gombos=True)
    # a kabin ügy-nézete a belső utat is mutatja
    n = FK.kifele_nezet(f)
    assert n["tipus"] == "ugy" and n["resztvevok"][0]["fajta"] == "faber" and n["cel"] == KOMMANDANT_13


# ══ 2. A HETI FITNESZ: a Feldwebel kívánsága → [Mehet] → élesítve → a kérdés megválaszolva ══════════════════════════

KOMMANDANT_14 = "FITNESZ? Az meg mi a macska? mi az a heti fitnesz?"
KIVANSAG_14 = ("A „heti fitnesz” jelentés neve legyen érthető: „heti elszámolás: mi vagy a piac?” — egy mondat arról, mit "
               "mér, és ha még nincs feloldott összevetés, melyik zárásra vár.")


def test_a_fitnesz_eset_mehet_kimegy_elesitve_utan_a_coordinator_valaszol(ugy):
    ugy.llm.sor["Osszevetes"] += [
        C.Osszevetes(teljesult=False, kovetkezo="vegrehajt", indok="a jelentés új nevet kapott, a kérdés nyitott",
                     utasitas="Válaszolj a Kommandant kérdésére: mi a heti fitnesz (új neve: heti elszámolás)."),
        C.Osszevetes(teljesult=True, kovetkezo="lezar", indok="a kérdés megválaszolva",
                     jelentes=("Kész: a „heti fitnesz” új neve „heti elszámolás: mi vagy a piac?”. Hetente egy "
                               "mondatban megmondja, ki tippelt jobban a lezárt piacokon: mi vagy a piac. A Feldwebel "
                               "átadta a Fabernek."))]
    ugy.vegrehajto_valasz.append("A heti elszámolás a piac-eltérés heti összevetése (piac_elteres.py).")

    async def fo():
        kor = {"chat_id": "42", "text": KOMMANDANT_14, "szerep": "feldwebel"}
        r = json.loads(await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_14,
                                                                     "repo": "bridge"}, ugy.ctx, kor=kor))
        assert r["ugy"]["jel"]
        await C.var_hatter()
        assert _relay_adat(ugy.get_db)[0]["forras"] == "feldwebel"
        await faber_esemeny(ugy, "faber:uzenet", f"🔧 Faber #22: megkaptam. Tanulom (bridge).\n„{KIVANSAG_14[:300]}”")
        await faber_esemeny(ugy, "faber:esemeny", {"id": 22, "allapot": "jovahagyasra_var", "szoveg": ""})
        await faber_esemeny(ugy, "faber:kapu", {"id": 22, "kivansag": KIVANSAG_14, "jelentes": "Átneveztem.", "kod": "x"})
        # a Mehet-kérés kimegy (a Faber saját gombos üzenete) — a Coordinator nem nyeli el, és maga sem szól
        assert not C.elnyel_faber(22, "🔧 Faber #22: megtanultam, kipróbáltam magamon. Élesítsem?", gombos=True)
        assert ugy.kuldott == [] and ugy.vegrehajtas == []
        await faber_esemeny(ugy, "faber:esemeny", {"id": 22, "allapot": "elesitve", "szoveg": ""})
        # élesítve: a kérdés még nincs megválaszolva → a deploy után a Coordinator maga válaszol (most még vár)
        f = _ugyek(ugy)[0]
        assert ugy.vegrehajtas == [] and f.ugy.get("deploy_ig") and f.allapot == "dolgozik"
        ugy.ora[0] += C.DEPLOY_VARAS_S + 5
        await C.ellenoriz(f.id)
        await C.var_hatter()
        return _ugyek(ugy)[0]
    f = _run(fo())
    assert len(ugy.vegrehajtas) == 1 and "heti fitnesz" in ugy.vegrehajtas[0]
    assert [p["fajta"] for p in f.resztvevok] == ["faber", "coordinator"]
    assert len(ugy.kuldott) == 1 and "Kész: a „heti fitnesz” új neve" in ugy.kuldott[0]
    assert "Fabernek" not in ugy.kuldott[0] and "Feldwebel" not in ugy.kuldott[0]
    assert f.allapot == "kesz"
    assert [h["purpose"] for h in ugy.llm.hivasok] == ["coordinator/terv", "coordinator/osszevetes",
                                                       "coordinator/osszevetes"]


def test_h2_megallasi_kapu_a_faber_elesitese_igazolt_a_zarojelentes_kimondja(ugy, monkeypatch):
    """H2 (megallasi_kapu.py, be-mód): a Faber kódból olvasott „élesítve” (a saját zöld tesztje után) a teljes
    bizonyíték; a zárás átmegy, és a jelentés egy mondatban kimondja, mi igazolt."""
    import bizonyiteknaplo
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    bizonyiteknaplo.beallit(bizonyiteknaplo.MemNaplo())
    try:
        test_a_fitnesz_eset_mehet_kimegy_elesitve_utan_a_coordinator_valaszol(ugy)      # ugyanaz az eset, be-módban
        assert "Igazolás: igazolt" in ugy.kuldott[0]
    finally:
        bizonyiteknaplo.beallit(None)


def test_h2_megallasi_kapu_igazolatlan_zaras_visszamegy_a_vegrehajtonak(ugy, monkeypatch):
    """H2 (be-mód): csak a saját végrehajtó kör szövege (bizonyíték nélkül) → a „kész” a visszatoló üzenettel újra a
    végrehajtóhoz megy (a próbák plafonján belül), a Kommandant még nem kap zárójelentést."""
    import bizonyiteknaplo
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    bizonyiteknaplo.beallit(bizonyiteknaplo.MemNaplo())
    try:
        f, _ = FK.fokonyv().uj(FK.Feladat(kulcs="ugy:h2", tipus="ugy", cim="h2", cel="nézd meg a számlát",
                                          forras={"tipus": "ugy", "csatorna": "telegram", "chat_id": "42"},
                                          ugy={"probak": 0}))
        C._resztvevo_hozzaad(f.id, {"fajta": "coordinator", "ref": {"kor": 1}, "allapot": C.KESZ,
                                    "eredmeny": "Megnéztem."})
        f = FK.fokonyv().olvas(f.id)
        _run(C._dont(f, C.Osszevetes(teljesult=True, kovetkezo="lezar", jelentes="Kész: megnéztem.")))
        assert len(ugy.vegrehajtas) == 1 and "TÉNYLEG megtörtént" in ugy.vegrehajtas[0]
        assert ugy.kuldott == []
    finally:
        bizonyiteknaplo.beallit(None)


# ══ 3. VÁRAKOZÁS: „holnap 14:00 után” ═══════════════════════════════════════════════════════════════════════════

def test_ido_kifejezes():
    assert C.ido_kifejezes("holnap 14:00 után", MOST) == _ts(2026, 12, 1, 14, 0)
    assert C.ido_kifejezes("ma 16 órakor nézd meg", MOST) == _ts(2026, 11, 30, 16, 0)
    assert C.ido_kifejezes("14:30 után", MOST) == _ts(2026, 12, 1, 14, 30)          # ma már elmúlt
    assert C.ido_kifejezes("hétfőn 9-kor", MOST) == _ts(2026, 12, 7, 9, 0)           # 11-30 hétfő, 15 óra
    assert C.ido_kifejezes("holnap", MOST) == _ts(2026, 12, 1, 9, 0)
    assert C.ido_kifejezes("mi a helyzet a forinttal?", MOST) is None
    assert C.ido_kifejezes("a 2026.11.30. jelentés", MOST) is None


def test_ido_kifejezes_perc_utan_kor_kotojel_nelkul():
    """Faber #42 (12-11): a Kommandant „16:15kor”-t írt. A perc utáni „kor” miatt a percet vette órának: holnap 15:00."""
    assert C.ido_kifejezes("16:15kor", MOST) == _ts(2026, 11, 30, 16, 15)
    assert C.ido_kifejezes("ma 16:13kor", MOST) == _ts(2026, 11, 30, 16, 13)
    assert C.ido_kifejezes("16.45kor", MOST) == _ts(2026, 11, 30, 16, 45)
    assert C.ido_kifejezes("16:15-kor", MOST) == _ts(2026, 11, 30, 16, 15)          # a kötőjeles alak változatlan
    assert C.ido_kifejezes("holnap 9:30kor", MOST) == _ts(2026, 12, 1, 9, 30)
    assert C.igeret("Rendben, holnap 14:00 után megnézem, és szólok.", MOST) == _ts(2026, 12, 1, 14, 0)
    assert C.igeret("A forint 14:00-kor 391,2 volt.", MOST) is None                 # nem ígéret


def test_varakozas_holnap_14_utan_idozitett_visszateres(ugy):
    ugy.llm.sor["Osszevetes"].append(C.Osszevetes(
        teljesult=True, kovetkezo="lezar", jelentes="Kész: megjött a bank válasza: a számlanyitás kész."))
    ugy.vegrehajto_valasz.append("A bank 13:40-kor írt: a számlanyitás kész, a szerződés a levélben.")

    async def fo():
        kor = {"chat_id": "42", "text": "Holnap 14:00 után nézd meg, megjött-e a bank válasza a számlanyitásról.",
               "szerep": "feldwebel"}
        fid = await C.varakozo_atadas("Rendben, holnap 14:00 után megnézem, és szólok.", kor)
        await C.var_hatter()
        f = ugy.tar.olvas(fid)
        assert f.varakozas["fajta"] == "idopont" and f.varakozas["ido"] == _ts(2026, 12, 1, 14, 0)
        assert f.ugy["fuggo"]["kovetkezo"] == "vegrehajt"
        # előtte: a főkönyv kódból nézi, modell és végrehajtás nélkül
        assert await FK.varakozas_ellenoriz(fid, most=_ts(2026, 12, 1, 13, 0)) == "vár"
        await C.ellenoriz(fid)
        assert ugy.vegrehajtas == [] and ugy.kuldott == []
        # utána: visszatér, maga végrehajtja, összeveti, egyszer jelent
        ugy.ora[0] = _ts(2026, 12, 1, 14, 5)
        r = await FK.varakozas_ellenoriz(fid, most=ugy.ora[0])
        assert r.startswith("történt")
        await C.ellenoriz(fid)
        await C.var_hatter()
        for _ in range(50):
            if not FK.fut_e(fid):
                break
            await asyncio.sleep(0.01)
        return ugy.tar.olvas(fid)
    f = _run(fo())
    assert len(ugy.vegrehajtas) == 1 and "Elérkezett az időpont" in ugy.vegrehajtas[0]
    assert len(ugy.kuldott) == 1 and "Kész: megjött a bank válasza" in ugy.kuldott[0]
    assert f.allapot == "kesz"


def test_a_respond_igerete_varakozo_ugyet_nyit(ugy, monkeypatch):
    """A Feldwebel köre (hamis Anthropic-kapu) „holnap 14:00 után megnézem”-mel zár → várakozó ügy."""
    import futar_kliens
    from tests.test_karcsu import _kulso_defs
    from tests.test_leutnant import HamisAnthropic, _msg
    import feldwebel as fw
    from feldwebel import BridgeContext
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setenv("LLM_ELSODLEGES", "anthropic")

    async def sf(payload, purpose="", **kw):
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Rendben, holnap 14:00 után megnézem a bank válaszát."}}]}, None, []

    async def push(s):
        ugy.push.append(s)

    async def kulso():
        return _kulso_defs()
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=ugy.get_db, llm_chat=sf))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    monkeypatch.setattr(llm_kapu, "_kuld", HamisAnthropic([_msg("Rendben, holnap 14:00 után megnézem a bank "
                                                                 "válaszát.")] * 3))

    async def fo():
        await responder.respond("Holnap 14:00 után nézd meg a bank válaszát", "42")
        await C.var_hatter()
    _run(fo())
    f = _ugyek(ugy)[0]
    assert f.varakozas["ido"] == _ts(2026, 12, 1, 14, 0) and f.forras["chat_id"] == "42"
    assert f.cel == "Holnap 14:00 után nézd meg a bank válaszát"


# ══ 4. NEGATÍV ESETEK, VÉSZFÉK ═════════════════════════════════════════════════════════════════════════════════

def test_ugyon_kivuli_faber_uzenet_valtozatlanul_megy(ugy):
    async def fo():
        # háttérkör (nincs Kommandant-szó): nincs ügy, a relay-adat a régi
        r = json.loads(await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": "x" * 40},
                                                           ugy.ctx, kor=None))
        assert "ugy" not in r and "ő maga válaszol" in r["uzenet"]
        await faber_esemeny(ugy, "faber:uzenet", "🔧 Faber #99: élesítve ✅ (Claus Bridge).")
    _run(fo())
    assert _ugyek(ugy) == [] and ugy.kuldott == []
    a = _relay_adat(ugy.get_db)[0]
    assert "csatorna" not in a and "csendes" not in a and "kommandant_szava" not in a
    assert not C.elnyel_faber(99, "🔧 Faber #99: élesítve ✅ (Claus Bridge).")
    assert not C.elnyel("feladat", fid=12345)


def test_veszfek_coordinator_ki(ugy, monkeypatch):
    monkeypatch.setenv("COORDINATOR", "ki")

    async def fo():
        kor = {"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}
        return json.loads(await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_13},
                                                              ugy.ctx, kor=kor))
    r = _run(fo())
    assert "ugy" not in r and "ő maga válaszol" in r["uzenet"] and _ugyek(ugy) == []
    a = _relay_adat(ugy.get_db)[0]
    assert "csatorna" not in a and a["kommandant_szava"] == KOMMANDANT_13      # a Kommandant szava ettől még megy
    assert not C.elnyel_faber(21, "élesítve")


def test_csendes_orakban_a_zarojelentes_utana_megy(ugy):
    ugy.ora[0] = _ts(2026, 12, 1, 3, 0)
    ugy.llm.sor["Osszevetes"].append(C.Osszevetes(teljesult=True, kovetkezo="lezar", jelentes="Kész: átírva."))

    async def fo():
        kor = {"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}
        await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_13}, ugy.ctx, kor=kor)
        await C.var_hatter()
        await faber_esemeny(ugy, "faber:uzenet", f"🔧 Faber #31: megkaptam. Tanulom (bridge).\n„{KIVANSAG_13[:300]}”")
        await faber_esemeny(ugy, "faber:esemeny", {"id": 31, "allapot": "elesitve", "szoveg": ""})
        assert ugy.kuldott == []                                               # 03:00 — csend
        f = _ugyek(ugy)[0]
        assert f.ugy["kuldendo"]["torzs"] == "Kész: átírva." and f.ebresztes == _ts(2026, 12, 1, 6, 0)
        ugy.ora[0] = _ts(2026, 12, 1, 6, 1)
        await C.ellenoriz(f.id)
    _run(fo())
    assert len(ugy.kuldott) == 1 and "Kész: átírva." in ugy.kuldott[0]


def test_ai_task_resztvevo_kesz_utan_egy_jelentes(ugy):
    ugy.llm.sor["Osszevetes"].append(C.Osszevetes(teljesult=True, kovetkezo="lezar",
                                                  jelentes="Kész: a három bank közül az Erste a legolcsóbb. Kimi szerint."))

    async def fo():
        conn = ugy.get_db()
        conn.execute("INSERT INTO ai_tasks (id, title, status) VALUES (55, 'bankok', 'running')")
        conn.commit()
        conn.close()
        kor = {"chat_id": "42", "text": "Nézzetek utána, melyik bank a legolcsóbb.", "szerep": "feldwebel"}
        r = json.loads(await C.atadas_utana("ai_task", {"title": "bankok", "description": "d"},
                                            json.dumps({"status": "task_created", "task_id": 55}), kor))
        assert r["ugy"]["jel"]
        await C.var_hatter()
        C.jelez("ai_task", task_id=55)
        await C.var_hatter()
        assert ugy.kuldott == []                                               # még fut
        conn = ugy.get_db()
        conn.execute("UPDATE ai_tasks SET status = 'completed' WHERE id = 55")
        conn.execute("INSERT INTO ai_task_results (task_id, agent, role, content) VALUES (55, 'szintézis', 'k', "
                     "'Az Erste számlavezetése havi 0 Ft.')")
        conn.commit()
        conn.close()
        C.jelez("ai_task", task_id=55)
        await C.var_hatter()
    _run(fo())
    assert len(ugy.kuldott) == 1 and "Kész: a három bank közül az Erste a legolcsóbb." in ugy.kuldott[0]
    assert "Kimi" not in ugy.kuldott[0]


def test_a_feladat_resztvevo_eredmenye_elnyelve(ugy):
    async def fo():
        kor = {"chat_id": "42", "text": "Kutasd ki alaposan a bankokat.", "szerep": "feldwebel"}
        # magában a feladat nem nyit ügyet (gazdás munka, saját jelentéssel)
        nincs = await C.atadas_utana("feladat", {"muvelet": "indit"}, json.dumps({"ok": True, "feladat": {"id": 777}}),
                                     kor)
        assert "ugy" not in json.loads(nincs) and _ugyek(ugy) == []
        # ugyanabban a körben egy másik átadás (ai_task) már ügyet nyitott → a feladat az ügy résztvevője lesz
        await C.atadas_utana("ai_task", {"title": "bankok"}, json.dumps({"status": "task_created", "task_id": 56}), kor)
        out = await FK.indit(cim="Bankok", cel="a bankok díjai, hivatalos hirdetményből", feltetel="megvan",
                             forras={"tipus": "beszelgetes", "csatorna": "telegram", "chat_id": "42"}, futtat=False)
        fid = out["feladat"]["id"]
        await C.atadas_utana("feladat", {"muvelet": "indit", "cim": "Bankok"},
                             json.dumps({"ok": True, "feladat": {"id": fid}}), kor)
        await C.var_hatter()
        f = ugy.tar.olvas(fid)
        await FK._szol(f, "eredmeny", "✅ Kész. Az Erste a legolcsóbb.")       # a feladat saját eredménye
        await FK._szol(f, "kerdes", "Melyik számlacsomagot nézzem?")         # a kérdése kimegy
    _run(fo())
    assert len(ugy.kuldott) == 1 and "Melyik számlacsomagot" in ugy.kuldott[0]


# ══ 5. MEGSZÓLÍTHATÓ: „Coordinator, …” ══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg,elvart", [
    ("Coordinator, hol tart a #13?", "coordinator"),
    ("Koordinátor, mi van nyitva?", "coordinator"),
    ("@coordinator zárd le a #F3-at", "coordinator"),
    ("Ügygazda, mi lett a heti fitnesszel?", "coordinator"),
    ("Leutnant, nézd meg", "leutnant"),                  # a többi változatlan
    ("mit csinált a koordinátor tegnap?", None),          # említés, nem megszólítás
])
def test_megszolitas(szoveg, elvart):
    assert cimzett.cimzett(szoveg) == elvart


def test_szobeli_hol_tart_mi_van_nyitva_zard_le(ugy):
    async def fo():
        for kor, kiv in (({"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}, KIVANSAG_13),
                         ({"chat_id": "42", "text": KOMMANDANT_14, "szerep": "feldwebel"}, KIVANSAG_14)):
            await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": kiv}, ugy.ctx, kor=kor)
            await C.var_hatter()
        await faber_esemeny(ugy, "faber:uzenet", f"🔧 Faber #21: megkaptam. Tanulom (bridge).\n„{KIVANSAG_13[:300]}”")
        await faber_esemeny(ugy, "faber:uzenet", f"🔧 Faber #22: megkaptam. Tanulom (bridge).\n„{KIVANSAG_14[:300]}”")
        nyitva = await C.szobeli("mi van nyitva?")
        hol = await C.szobeli("hol tart a #21?")                 # a résztvevő Faber-kérelme szerint
        hol13 = await C.szobeli("hol tart a #13?")               # a Kommandant kérésében álló szám szerint
        fit = await C.szobeli("mi lett a heti fitnesszel?")      # szavak szerint
        f14 = next(f for f in _ugyek(ugy) if "fitnesz" in f.cel)
        zar = await C.szobeli(f"zárd le a #F{f14.id}-et")
        return nyitva, hol, hol13, fit, zar, f14.id
    nyitva, hol, hol13, fit, zar, fid14 = _run(fo())
    assert nyitva.startswith("Nyitott ügyek:") and nyitva.count("\n- ") == 2
    assert "Faber (dolgozik)" in hol and "#13" in hol and "#13" in hol13
    assert "fitnesz" in fit.lower() or "macska" in fit.lower()
    assert zar.startswith("Lezártam") and ugy.tar.olvas(fid14).allapot == "leallitva"
    assert C.ugy_keres("teljesen más dolog") == []


def test_valasz_az_ugynek_szo_szerint_az_ugyhoz_kerul(ugy):
    ugy.vegrehajto_valasz.append("Átírtam péntekre.")
    ugy.llm.sor["Osszevetes"].append(C.Osszevetes(teljesult=True, kovetkezo="lezar", jelentes="Kész: péntekre átírva."))

    async def fo():
        kor = {"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}
        await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_13}, ugy.ctx, kor=kor)
        await C.var_hatter()
        f = _ugyek(ugy)[0]
        # a Kommandant a Telegram-üzenetre válaszol („#F12 …”): a főkönyv útválasztója a Coordinatornak adja
        v = await FK.uzenet_kezel(f"#F{f.id} inkább péntekre tedd", "42")
        await C.var_hatter()
        return f.id, v
    fid, v = _run(fo())
    assert "COORDINATOR" in v and "viszem tovább" in v
    f = ugy.tar.olvas(fid)
    assert any(x["ki"] == "kommandant" and x["szoveg"] == "inkább péntekre tedd" for x in f.elozmeny)
    assert len(ugy.vegrehajtas) == 1 and "«inkább péntekre tedd»" in ugy.vegrehajtas[0]


def test_a_kabin_ablaka(monkeypatch):
    import ui_kabin
    assert "coordinator" in ui_kabin.UGYNOKOK and "coordinator" in ui_kabin.CIMZETT_ABLAKOK
    r = {"id": 1, "timestamp": "t", "sender": "kommandant", "recipient": "bridge", "subject": "Telegram: x",
         "message": "Coordinator, mi van nyitva?"}
    assert [a for a, _ in ui_kabin._osztalyoz(r, {})] == ["coordinator"]
    r2 = {**r, "sender": "coordinator", "recipient": "kommandant", "subject": "Re: Coordinator válasz",
          "message": "Nyitott ügyek: …"}
    assert [a for a, _ in ui_kabin._osztalyoz(r2, {})] == ["coordinator"]
    r3 = {**r, "sender": "feladat:7", "recipient": "kommandant", "subject": "Feladat #F7 · kesz · ablak=coordinator",
          "message": "Kész: x"}
    assert [a for a, _ in ui_kabin._osztalyoz(r3, {})] == ["coordinator"]
    assert ui_kabin.tg_szoveg(f"{cimzett.fejlec('coordinator')}\n\nKész: x", "feldwebel")["ki"] == "coordinator"


def test_a_coordinator_szerepe_a_feldwebel_gepezeteben():
    sz = C.szerep()
    assert sz.kulcs == "coordinator" and sz.csak_claude and not sz.strategiai and sz.elotoltes == ("feladat_ugynokok",)
    assert sz.rendszer.startswith("Te a Coordinator vagy") and responder.VEGREHAJTAS in sz.rendszer
    assert "A COORDINATOR MUNKARENDJE" in sz.rendszer and "Te a Feldwebel vagy" not in sz.rendszer
    assert C.elozmeny("42") == "coordinator:42"
    # a Feldwebel stabil magja nem változott (a Coordinator szövege a saját szerepében)
    assert "COORDINATOR" not in responder.SYSTEM_PROMPT_TEMPLATE


# ══ 6. A KAPU: Sonnet, csak Claude ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("cel", ["coordinator/terv", "coordinator/osszevetes", "coordinator/vegrehajt",
                                 "coordinator/telegram"])
def test_a_szint_tabla_sonnet_es_szemelyes(cel):
    assert llm_kapu.szint_valaszt({}, cel) == ("kozep", "coordinator")
    assert llm_kapu.SZINTEK["kozep"]["modell"] == C.modell()
    assert llm_kapu.szemelyes({}, cel) and llm_kapu.csak_claude_ugynok({}, cel)


# ══ 7. SZABAD DELEGÁLÁS, A FABER-DÖNTÉS ═══════════════════════════════════════════════════════════════════════════

def test_hatterkorben_a_belso_munkaadas_fut_a_kifele_hato_nem(ugy):
    async def fo():
        kor = {"chat_id": "x", "text": "t", "hatter": True, "szerep": "leutnant"}
        fab = json.loads(await responder._execute_tool("faber", {"tipus": "kivansag", "szoveg": "y" * 40}, ugy.ctx,
                                                       kor=kor))
        lev = json.loads(await responder._execute_tool("send_email", {"to": "a@b.hu", "subject": "s", "body": "b"},
                                                       ugy.ctx, kor=kor))
        upd = json.loads(await responder._execute_tool("update_task", {"task_id": 1, "title": "z"}, ugy.ctx, kor=kor))
        return fab, lev, upd
    fab, lev, upd = _run(fo())
    assert fab.get("ok") and fab.get("relay")                      # a Faber-kívánság háttérben is megy
    assert "háttérkörben" in lev["error"]                          # a levél nem
    assert "háttérkörben" in upd["error"]                          # belső írás csak az ügy saját körében
    assert responder._belso_munka("update_task", {}, True) and not responder._belso_munka("send_email", {}, True)


def _kapu_kerdes(ugy, kid: int, kommandant_utana: list[str]) -> None:
    faber_ir(ugy.get_db, "faber:kapu", {"id": kid, "kivansag": "k", "jelentes": "j", "kod": "c"})
    conn = ugy.get_db()
    try:
        for t in kommandant_utana:
            conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message) VALUES "
                         "(?, 'kommandant', 'bridge', 'Telegram: x', ?)", (datetime.now().astimezone().isoformat(), t))
        conn.commit()
    finally:
        conn.close()


def test_a_faber_jovahagyasa_csak_a_kommandant_kimondott_igenjere(ugy):
    def hiv(args, text):
        return json.loads(responder._faber_uzen(args, ugy.ctx, kor={"chat_id": "42", "text": text}))

    _kapu_kerdes(ugy, 13, ["igen"])
    # a modell kezdeményezi, a Kommandant nem mondta ki → nem fut, egy mondatban kérdez
    r = hiv({"tipus": "jovahagy", "kerelem": 13}, "mi a helyzet a forinttal?")
    assert r["nem_futott"] and r["kerdes"] == "Élesítsem #13? (igen / nem)"
    assert all(a["szandek"] != "jovahagy" for a in _relay_adat(ugy.get_db))
    # háttérkörben, Kommandant-szó nélkül sem
    assert json.loads(responder._faber_uzen({"tipus": "jovahagy", "kerelem": 13}, ugy.ctx,
                                            kor={"chat_id": "42", "text": "igen", "hatter": True}))["nem_futott"]
    assert json.loads(responder._faber_uzen({"tipus": "jovahagy", "kerelem": 13}, ugy.ctx, kor=None))["nem_futott"]
    # másik kérelemre mondott igen nem ér
    assert hiv({"tipus": "jovahagy", "kerelem": 13}, "mehet a #14")["nem_futott"]
    # „mehet a #13” — kimondva, a szám egyezik → fut
    assert hiv({"tipus": "jovahagy", "kerelem": 13}, "mehet a #13").get("ok")
    # puszta „igen” KÖZVETLENÜL a kapu-kérdés után → fut
    assert hiv({"tipus": "jovahagy", "kerelem": 13}, "igen").get("ok")
    # de ha azóta mást is írt, a puszta igen már nem a kapunak szól
    _kapu_kerdes(ugy, 15, ["mi a helyzet?", "igen"])
    assert hiv({"tipus": "jovahagy", "kerelem": 15}, "igen")["nem_futott"]
    # az elvetés is csak a kimondott nemre
    assert hiv({"tipus": "elvet", "kerelem": 15}, "igen")["nem_futott"]
    assert hiv({"tipus": "elvet", "kerelem": 15}, "mégse a #15").get("ok")


def test_a_faber_relay_viszi_a_kommandant_szavat_es_a_forrast(ugy):
    async def fo():
        kor = {"chat_id": "42", "text": "Faber tanulja meg a kamatnaptárat\n\n↩ (válasz erre az üzenetre: «x»)",
               "szerep": "feldwebel"}
        await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": "kamatnaptár " * 5}, ugy.ctx,
                                            kor=kor)
        await C.var_hatter()
        f = _ugyek(ugy)[0]
        await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": "még egy dolog " * 5}, ugy.ctx,
                                            kor={"chat_id": "42", "text": "", "hatter": True, "ugy": f.id})
    _run(fo())
    a, b = _relay_adat(ugy.get_db)
    assert a["kommandant_szava"] == "Faber tanulja meg a kamatnaptárat" and a["forras"] == "feldwebel"
    assert b["forras"] == "coordinator" and b["kommandant_szava"] == "Faber tanulja meg a kamatnaptárat"
    assert faber_relay.szandek_adat({"szandek": "kivansag", "szoveg": "s", "kommandant_szava": "k",
                                     "forras": "kabin"}).count('"kommandant_szava": "k"') == 1


def test_utvonal_nelkul():
    assert C.utvonal_nelkul("Kész: a #13 átírva. A Faber #21 élesítette. A Leutnant átadta.") == "Kész: a #13 átírva."
    assert C.utvonal_nelkul("Kész: a Faber megcsinálta.") == ""                  # a hívó a címmel pótolja
    assert C.utvonal_nelkul("") == ""


# ══ 8. POSTGRES: az ügy a főkönyv táblájában (eldobható konténer) ═══════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("FOKONYV_TESZT_DSN"), reason="FOKONYV_TESZT_DSN nincs (eldobható PG)")
def test_pg_az_ugy_a_fokonyv_tablajaban_el_ujraindulas_utan_is(ugy, monkeypatch):
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["FOKONYV_TESZT_DSN"])
    deps = dict(FK._DEPS)
    deps.pop("tar")
    FK.beallit(**deps)                                    # a valódi tárválasztó: pgtar.van() → Postgres
    assert isinstance(FK.fokonyv(), FK.PgFokonyv)
    import uuid
    szoveg = f"PG-próba {uuid.uuid4().hex[:8]}: nézzetek utána a bankoknak."

    async def fo():
        kor = {"chat_id": "42", "text": szoveg, "szerep": "feldwebel"}
        r = json.loads(await C.atadas_utana("ai_task", {"title": "bankok"},
                                            json.dumps({"status": "task_created", "task_id": 77}), kor))
        await C.var_hatter()
        return int(r["ugy"]["jel"][2:])
    fid = _run(fo())
    f = FK.PgFokonyv().olvas(fid)                         # új kapcsolat, a sor a táblából
    assert f.tipus == "ugy" and f.cel == szoveg and f.forras["tipus"] == "ugy"
    assert f.resztvevok[0]["fajta"] == "ai_task" and f.resztvevok[0]["ref"] == {"task_id": 77}
    assert f.ugy.get("probak") == 0 and f.allapot == "dolgozik"
    FK.indulaskor()                                       # újraindulás: a nyitott ügy marad, és folytatódik
    assert FK.PgFokonyv().olvas(fid).allapot == "dolgozik"


def test_hatterkor_faber_kivansaga_nem_a_kommandante():
    """Recept/cron háttérköre (ügy nélkül) a Fabernek `hatter` forrással megy, Kommandant-szó nélkül → a gépi Faber
    ismeretlen forrásként [Mehet]-et kér (a `feldwebel` címkét a Kommandant kérésének venné, és magától élesítene)."""
    from feldwebel import responder
    assert responder._faber_forras({"hatter": True, "szerep": "feldwebel", "text": "recept"}) == ("", "hatter")
    assert responder._faber_forras(None) == ("", "hatter")


def test_a_faber_uj_allapotai_beszedesek():
    """Egyesítés (12-02): az önfejlesztő Faber új állapotai nem „dolgozik”-ként látszanak."""
    import coordinator as C
    assert C.FABER_ALLAPOT["inditasra_var"] == C.DONTES
    assert C.FABER_ALLAPOT["alkotmany_tiltva"] == C.HIBA
    assert C.FABER_ALLAPOT["keret_elfogyott"] == C.FUT
    for allapot, szo in (("inditasra_var", "első kapu"), ("keret_elfogyott", "keret"), ("alkotmany_tiltva", "alkotmány")):
        nev = C.allapot_nev({"allapot": C.FABER_ALLAPOT[allapot], "faber_allapot": allapot})
        assert szo in nev and nev != C.ALLAPOT_NEV[C.FUT]
    assert C.allapot_nev({"allapot": C.FUT, "faber_allapot": "dolgozik"}) == "dolgozik"
