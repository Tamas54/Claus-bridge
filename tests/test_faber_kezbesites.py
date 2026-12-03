"""FABER-KÉZBESÍTÉS (2026-12-03, Faber #23) — a Fabernek szóló relé mért állapota és a Faber életjele.

A valós eset (Bridge #3467, 12-02 19:44): „@coordinator Valamiért nem jut el az üzenet a Fabernek?” A Coordinator a
`faber` allapot-hívás relé-számát (#3468) „eljutott, visszaigazolta”-nak mondta, és a Fabert „Claude Code ablaknak”
hitte. Mérve: a #3468 csak sorba állt; a Faber 21:21-kor válaszolt (a gép nem kérdezett). Itt végigjátszva: sorba áll →
a gépi Faber hitelesített lekérdezése átveszi → a Faber válasza feldolgozottá teszi; a `faber` eszköz eredménye ezt a
mért állapotot hordozza, a Coordinator pedig nem találgat. Hálózat, éles DB és éles kulcs nélkül (kitalált adat).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

import faber_kezbesites as FK
import faber_relay
import faber_sor
import pgtar

TOKEN = "123456:TESZT-BOT"
KULCS = "munkas-teszt-kulcs-0123456789"
T0 = datetime(2026, 12, 2, 18, 44, 19, tzinfo=timezone.utc)      # 19:44 Budapesten — a #3468 ideje


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    """Minden teszt saját memória-tárral (a közös `pgtar._MEM_KV`-ba nem ír), fojtás nélküli kezdettel."""
    tar = pgtar.MemKv()
    monkeypatch.setattr(FK.pgtar, "kv", lambda: tar)
    sor = faber_sor.MemSor()
    monkeypatch.setattr(faber_sor, "sor", lambda: sor)
    FK._fojtas_nullaz()
    yield tar
    FK._fojtas_nullaz()


def _rele(get_db, szandek: str, szoveg: str, ts: datetime = T0) -> int:
    conn = get_db()
    try:
        return faber_relay.tovabbit(conn, TOKEN, "szandek",
                                    faber_relay.szandek_adat({"szandek": szandek, "szoveg": szoveg}), ts.isoformat())
    finally:
        conn.close()


def _faber_ir(get_db, targy: str, uzenet: str, ts: datetime) -> int:
    conn = get_db()
    try:
        cur = conn.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, priority) "
                           "VALUES (?, 'faber', 'kommandant', ?, ?, 'normal')", (ts.isoformat(), targy, uzenet))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _faber_sorai(get_db) -> list[dict]:
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM messages WHERE recipient = 'faber' ORDER BY id DESC")]
    finally:
        conn.close()


class Keres:
    """A `GET /api/messages` kérése (a server.py `api_messages` ezt olvassa)."""
    method = "GET"

    def __init__(self, recipient="faber", kulcs: str | None = KULCS):
        self.query_params = {"recipient": recipient, "limit": "100"}
        self.headers = {"x-bridge-key": kulcs} if kulcs else {}


# ══ 1. A #3467 ESETE: sorba áll → átveszi → feldolgozza ════════════════════════════════════════════════════════

def test_a_rele_szama_csak_sorba_allitas_az_atvetelt_a_lekerdezes_meri(get_db, monkeypatch):
    rid = _rele(get_db, "allapot", "Állapotkérés: a Kommandant szerint az üzenet nem jut el hozzád.")
    d = FK.relay_allapot(get_db, rid)
    assert d["allapot"] == "elkuldve" and "sorban áll" in d["mondat"] and "még nem vette át" in d["mondat"]

    # a Faber állapota mérés nélkül: kimondott hiány, nem találgatás (nincs „Claude Code ablak”, nincs „ki van kapcsolva”)
    a = FK.allapot(get_db, most=T0 + timedelta(minutes=1))
    szoveg = FK.szoveg(a)
    assert a["gep"] is None and a["hely"] == [] and "nincs mért adat" in szoveg
    assert "Claude Code ablak" not in szoveg and "ki van kapcsolva" not in szoveg
    assert FK.SZABALY in szoveg

    # a gépi Faber hitelesített lekérdezése (munkáskulccsal) — a server.py GET-útja jegyzi
    import server
    monkeypatch.setattr(server, "get_db", get_db)
    monkeypatch.setenv("BRIDGE_MUNKAS_KULCSOK", KULCS)
    v = asyncio.run(server.api_messages(Keres()))
    assert json.loads(v.body)[0]["id"] == rid                       # a posta változatlanul megy
    d = FK.relay_allapot(get_db, rid)
    assert d["allapot"] == "atveve" and "átvéve" in d["mondat"]
    a = FK.allapot(get_db)
    assert a["gep"]["el"] and a["gep"]["atadva_ig"] == rid and a["hely"] == ["gep"]
    assert a["fuggo"]["db"] == 0 and "faber-figyel" in FK.szoveg(a) and "nem Claude Code" in FK.szoveg(a)

    # a Faber válaszol (a telekkönyv) → feldolgozva; a kötés kimondva: sorrend (a Faber nem köti a reléhez)
    vid = _faber_ir(get_db, "faber:uzenet", "🔧 A Faber telekkönyve:\n#19 …", T0 + timedelta(seconds=12))
    d = FK.relay_allapot(get_db, rid)
    assert d["allapot"] == "feldolgozva" and d["valasz"]["id"] == vid and d["valasz"]["kotes"] == "sorrend"
    assert f"#{vid}" in d["mondat"] and "nem köti a reléhez" in d["mondat"]


def test_a_kabin_es_a_kulcs_nelkuli_lekerdezes_nem_eletjel(get_db, monkeypatch, _tiszta):
    """Identitás csak hitelesítve: a sütis kabin vagy egy kulcs nélküli kérés nem a Faber életjele; más címzett sem."""
    import server
    monkeypatch.setattr(server, "get_db", get_db)
    monkeypatch.setenv("BRIDGE_MUNKAS_KULCSOK", KULCS)
    rid = _rele(get_db, "allapot", "él-e a csatorna?")
    asyncio.run(server.api_messages(Keres(kulcs=None)))
    asyncio.run(server.api_messages(Keres(kulcs="hamis-kulcs-0123456789abcdef")))
    asyncio.run(server.api_messages(Keres(recipient="cli-claus")))

    class KeresFejlecNelkul:                    # a régi tesztek alakja: nincs `headers` — a posta akkor is megy
        method = "GET"
        query_params = {"recipient": "faber", "limit": "5"}
    v = asyncio.run(server.api_messages(KeresFejlecNelkul()))
    assert json.loads(v.body)[0]["id"] == rid
    assert _tiszta.olvas(FK.KV_KULCS) is None and FK.relay_allapot(get_db, rid)["allapot"] == "elkuldve"


def test_a_kivansagot_idezo_valasz_maga_bizonyitja_az_atvetelt(get_db):
    """A „megkaptam … „<a kívánság eleje>”” a Faber saját szava erről a reléről: átvétel + feldolgozás, akkor is, ha a
    lekérdezést a Bridge (még) nem jegyezte. A más kívánságot idéző sor nem köt."""
    kiv = "A Leutnant tudja módosítani a Bridge-feladatlistát (update_task): a #13 címét írja át."
    rid = _rele(get_db, "kivansag", kiv)
    _faber_ir(get_db, "faber:uzenet", "🔧 Faber #20: megkaptam. Tanulom (bridge).\n„Egészen más kívánság szövege”",
              T0 + timedelta(seconds=5))
    assert FK.relay_allapot(get_db, rid)["allapot"] == "elkuldve"     # nincs mért átvétel, és nem a miénket idézi
    vid = _faber_ir(get_db, "faber:uzenet", f"🔧 Faber #21: megkaptam. Tanulom (bridge).\n„{kiv[:300]}”",
                    T0 + timedelta(seconds=9))
    d = FK.relay_allapot(get_db, rid)
    assert d["allapot"] == "feldolgozva" and d["valasz"] == {"id": vid, "ido": d["valasz"]["ido"],
                                                             "targy": "faber:uzenet", "kotes": "idezet"}
    assert "idézi a kívánságot" in d["mondat"]


def test_nem_faber_rele_es_meresi_hiba_kimondva(get_db):
    assert FK.relay_allapot(get_db, 99999)["allapot"] == "nincs"

    def rossz_db():
        raise RuntimeError("a Bridge DB most nem érhető el")
    d = FK.relay_allapot(rossz_db, 5)
    assert d["allapot"] is None and "nincs mért adat" in d["mondat"]
    a = FK.allapot(rossz_db)
    assert any("Nincs mért adat" in m for m in a["mondatok"])


# ══ 2. ÉLETJEL: régi lekérdezés, fojtás, felhő ═════════════════════════════════════════════════════════════════

def test_a_regi_lekerdezes_kimondott_ido_nem_talalgatas(get_db, _tiszta):
    """12-02: a gép 19:44 előtt kérdezett utoljára, a Faber 21:21-kor jött vissza — közben a relé sorban állt."""
    rid = _rele(get_db, "allapot", "él-e a csatorna?")
    FK.jegyez([], most=T0 - timedelta(minutes=12), tar=_tiszta)          # 19:32-kor kérdezett, a relé előtt
    a = FK.allapot(get_db, most=T0 + timedelta(minutes=3), tar=_tiszta)
    assert a["gep"]["el"] is False and a["gep"]["kora_mp"] == 15 * 60 and a["hely"] == []
    m = a["mondatok"][0]
    assert "15 perc óta nem kérdezte a Bridge-et" in m and "12-02 19:32" in m and "sorban áll" in m
    assert a["fuggo"] == {"db": 1, "legregebbi": rid, "legregebbi_ido": T0.isoformat()}
    assert any("1 relé vár átvételre" in x and f"#{rid}" in x for x in a["mondatok"])
    assert "Most egyik helyen sem mértem élő Fabert." in a["mondatok"]


def test_fojtas_percenkent_egy_iras_de_az_uj_rele_azonnal(get_db, _tiszta):
    irasok = []
    eredeti = _tiszta.ir

    def ir(k, v):
        irasok.append(v)
        eredeti(k, v)
    _tiszta.ir = ir
    assert FK.jegyez([{"id": 7, "recipient": "faber"}], most=T0, tar=_tiszta)
    assert not FK.jegyez([{"id": 7, "recipient": "faber"}], most=T0 + timedelta(seconds=10), tar=_tiszta)
    assert FK.jegyez([{"id": 8, "recipient": "faber"}, {"id": 7, "recipient": "faber"}],
                     most=T0 + timedelta(seconds=20), tar=_tiszta)              # új relé: azonnal
    assert FK.jegyez([{"id": 8, "recipient": "faber"}], most=T0 + timedelta(seconds=81), tar=_tiszta)
    assert len(irasok) == 3 and irasok[-1]["atadva_ig"] == 8
    assert irasok[-1]["atadva_ido"] == (T0 + timedelta(seconds=20)).isoformat()   # az átadás ideje nem csúszik
    # az átadott azonosító nem megy vissza (egy szűkebb válasz után sem)
    FK._fojtas_nullaz()
    FK.jegyez([], most=T0 + timedelta(minutes=5), tar=_tiszta)
    assert _tiszta.olvas(FK.KV_KULCS)["atadva_ig"] == 8


def test_a_postgres_tar_fojtasa_a_dsn_szerint_azonosul():
    """Élesben a `pgtar.kv()` minden hívásra új `PgKv`-t ad: a fojtás az `id()` szerint sosem fogna, és a 10 mp-es
    lekérdezés minden alkalommal írna. A kulcs a DSN (kapcsolat itt nem nyílik)."""
    assert FK._tar_kulcs(pgtar.PgKv()) == FK._tar_kulcs(pgtar.PgKv()) == ("pg", "")
    m = pgtar.MemKv()
    assert FK._tar_kulcs(m) == FK._tar_kulcs(m) != FK._tar_kulcs(pgtar.MemKv())


def test_a_kozvetlen_nyugta_csak_mert_eletnel_iger(_tiszta):
    """A Kommandant közvetlen Faber-üzenete (Telegram, kabin): a „pár másodpercen belül” csak élő Fabernél marad."""
    alap = faber_relay.NYUGTA["allapot"]
    assert FK.nyugta_meres(alap, tar=_tiszta) == alap                          # mérés nélkül változatlan
    FK.jegyez([], most=T0, tar=_tiszta)
    assert FK.nyugta_meres(alap, most=T0 + timedelta(seconds=30), tar=_tiszta) == alap
    m = FK.nyugta_meres(alap, most=T0 + timedelta(hours=1, minutes=37), tar=_tiszta)
    assert m == ("Megkérdezem a Fabert. A gépi Faber 1 óra 37 perc óta nem kérdezte a Bridge-et (utolsó: 12-02 "
                 "19:44): a kérés sorban áll, és amint kérdez, felveszi.")
    p = FK.nyugta_meres("🔧 Továbbítva a Fabernek (a gépeden fut, pár másodpercen belül felveszi).",
                        most=T0 + timedelta(minutes=5), tar=_tiszta)
    assert p.startswith("🔧 Továbbítva a Fabernek. A gépi Faber 5 perc óta nem kérdezte") and "pár másodperc" not in p
    assert FK.nyugta_meres(faber_relay.NYUGTA["kivansag"], most=T0 + timedelta(minutes=5), tar=_tiszta).startswith(
        "Rendben, szólok a Fabernek, hogy tanulja meg. A gépi Faber 5 perc óta")


def test_a_telegram_parancs_nyugtaja_a_mert_allapotot_mondja(get_db, _tiszta, monkeypatch):
    import server
    pushed = []

    async def push(s):
        pushed.append(s)
    monkeypatch.setattr(server, "get_db", get_db)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", TOKEN)
    FK.jegyez([], most=datetime.now(timezone.utc) - timedelta(hours=2), tar=_tiszta)
    asyncio.run(server._handle_telegram_message("/faber lista", "42"))
    assert len(_faber_sorai(get_db)) == 1
    assert pushed[0].startswith("🔧 Továbbítva a Fabernek. A gépi Faber 2 óra óta nem kérdezte a Bridge-et")
    assert "pár másodpercen belül" not in pushed[0]


def test_a_felhos_faber_eletjele_es_a_mukodes_helye(get_db, _tiszta, monkeypatch):
    sor = faber_sor.MemSor()
    sor.eletjelek["felho"] = {"ido": (T0 - timedelta(seconds=40)).isoformat(), "info": {"mod": "eles"}}
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "statdata")
    FK.jegyez([], most=T0 - timedelta(seconds=8), tar=_tiszta)
    a = FK.allapot(get_db, most=T0, tar=_tiszta, sor=sor)
    assert a["hely"] == ["gep", "felho"] and a["felho"]["el"] and a["felho"]["info"] == {"mod": "eles"}
    assert a["muhelyek"]["statdata"] == "felho" and a["muhelyek"]["bridge"] == "gep"
    assert "Most él: a gépen és a felhőben." in a["mondatok"]
    assert any("A felhős Faber műhelyei: statdata" in m for m in a["mondatok"])
    assert a["mondatok"][0].startswith("A gépi Faber él: 8 mp-e kérdezte a Bridge-et")


# ══ 3. A `faber` ESZKÖZ: a relé után mért állapot, nem „visszaigazolta” ════════════════════════════════════════

@pytest.fixture
def ctx(get_db, monkeypatch):
    import feldwebel as fw
    from feldwebel import BridgeContext
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("COORDINATOR", "ki")

    async def push(s):
        pass
    c = BridgeContext(telegram_push=push, get_db=get_db, llm_chat=None)
    monkeypatch.setattr(fw, "_ctx", c)
    return c


def test_a_faber_eszkoz_allapot_hivasa_mert_allapotot_ad(get_db, ctx, _tiszta):
    from feldwebel import responder
    korabbi = _rele(get_db, "allapot", "korábbi kérdés", ts=T0 - timedelta(hours=2))
    FK.jegyez([{"id": korabbi, "recipient": "faber"}], most=datetime.now(timezone.utc), tar=_tiszta)
    r = json.loads(asyncio.run(responder._execute_tool_nyers(
        "faber", {"tipus": "allapot", "szoveg": "Állapotkérés: él-e a csatorna?"}, ctx, kor=None)))
    assert r["ok"] and r["relay"] > korabbi
    assert r["kezbesites"]["allapot"] == "elkuldve"                         # most állt sorba — ennyi, nem több
    assert "nem átvétel" in r["uzenet"] and "ő maga válaszol" in r["uzenet"]
    assert r["faber"]["gep"]["el"] and r["faber"]["hely"] == ["gep"]
    assert [x["relay"] for x in r["faber"]["relek"]][:2] == [r["relay"], korabbi]
    assert [x["allapot"] for x in r["faber"]["relek"]][:2] == ["elkuldve", "atveve"]
    assert FK.SZABALY in r["jelentes"] and "visszaigazol" not in r["jelentes"]


def test_a_kivansag_nyugtaja_is_kimondja_hogy_csak_sorba_allt(get_db, ctx):
    from feldwebel import responder
    r = json.loads(asyncio.run(responder._execute_tool_nyers(
        "faber", {"tipus": "kivansag", "szoveg": "A selfdiag echolot-próbája hálózati időtúllépésnél is jelezzen.",
                  "repo": "bridge"}, ctx, kor=None)))
    assert r["relay"] and r["kezbesites"]["allapot"] == "elkuldve" and "faber" not in r
    assert r["jelentes"].startswith("A gépi Faber lekérdezéséről nincs mért adat") and FK.SZABALY in r["jelentes"]


def test_a_leiras_es_a_cimjegyzek_nem_claude_code_ablaknak_mondja_a_fabert():
    """A Kommandant (12-02): „A Faber nem csak claude Code ablakon megy” — a kép a leírásból és a címjegyzékből jött."""
    from feldwebel import responder
    leiras = responder.FABER_DEF["function"]["description"]
    assert "nem Claude Code" in leiras and "(Claude Code)" not in leiras and "csak sorba állítás" in leiras
    sor = next(s for s in responder.SYSTEM_PROMPT_TEMPLATE.splitlines() if s.startswith("- FABER"))
    assert "nem Claude Code" in sor and "a Kommandant gépén, Claude Code" not in sor


# ══ 4. A COORDINATOR: a résztvevő mért kézbesítése, a 6 órás határ találgatás nélkül ═══════════════════════════

def test_a_coordinator_resztvevoje_a_mert_kezbesitest_mutatja(get_db, _tiszta, monkeypatch):
    import coordinator as C
    rid = _rele(get_db, "kivansag", "A Bridge kabinja mutassa a Faber életjelét.")
    ido = T0.timestamp()
    monkeypatch.setattr(C, "_most", lambda: ido + 60)
    p = {"fajta": "faber", "nev": "Faber", "allapot": C.FUT, "ido": ido, "ref": {"relay": rid, "repo": "bridge"}}
    C._frissit_faber(p, get_db, set())
    assert p["kezbesites"] == "elkuldve" and C.allapot_nev(p) == "sorban: a Faber még nem vette át"

    FK.jegyez([{"id": rid, "recipient": "faber"}], most=T0 + timedelta(seconds=10), tar=_tiszta)
    C._frissit_faber(p, get_db, set())
    assert p["kezbesites"] == "atveve" and C.allapot_nev(p) == "a Faber átvette, kérelem még nincs"

    # 6 óra kérelem nélkül: a mért kézbesítés szól, nem a „valószínűleg ki van kapcsolva”
    monkeypatch.setattr(C, "_most", lambda: ido + C.FABER_FELVETEL_S + 60)
    C._frissit_faber(p, get_db, set())
    assert p["allapot"] == C.HIBA and "valószínűleg" not in p["eredmeny"]
    assert f"A #{rid}" in p["eredmeny"] and "átvéve" in p["eredmeny"] and "nem kérdezte a Bridge-et" in p["eredmeny"]


def test_a_coordinator_kerelem_utan_a_kerelem_allapota_beszel(get_db, _tiszta, monkeypatch):
    import coordinator as C
    kiv = "A Bridge kabinja mutassa a Faber életjelét, és a relék állapotát."
    rid = _rele(get_db, "kivansag", kiv)
    monkeypatch.setattr(C, "_most", lambda: T0.timestamp() + 60)
    p = {"fajta": "faber", "nev": "Faber", "allapot": C.FUT, "ido": T0.timestamp(), "szoveg": kiv,
         "ref": {"relay": rid, "repo": "bridge"}}
    C._frissit_faber(p, get_db, set())
    assert p["kezbesites"] == "elkuldve"
    _faber_ir(get_db, "faber:uzenet", f"🔧 Faber #31: megkaptam. Tanulom (bridge).\n„{kiv}”", T0 + timedelta(seconds=9))
    C._frissit_faber(p, get_db, set())
    assert p["ref"]["kerelem"] == 31 and "kezbesites" not in p and C.allapot_nev(p) == "dolgozik"
