"""FELADATLISTA (Faber #11, 2026-11-30) — a Leutnant (és a Feldwebel) módosíthatja a Bridge-feladatokat.

A kérelem: „A Leutnant nem tud módosítani a feladatlistán: csak create_task és list_tasks van, meglévő feladat címét,
állapotát vagy lezárását nem lehet átírni.” Az MCP `update_task` megvolt, de címet nem írt, és a Feldwebel / Leutnant
készletében nem volt benne. Most egy út van (`feladatlista.modosit`), azt hívja mindkettő.

Amit ez a fájl őriz:
  1. a közös út: cím, állapot, jegyzet-hozzáfűzés; hibás bemenetre és nem létező feladatra hiba, és semmi nem változik;
  2. a Leutnant eszköze: a cím átírása (#13), a lezárás (#17 → cancelled), a jegyzetben a Leutnant neve;
  3. a `create_task` a szerver VALÓDI sémáján is beszúr (az `updated_at` NOT NULL — eddig bukott);
  4. az MCP-eszköz a címet is írja, és nem létező feladatra nem mond „updated”-et;
  5. a kapuk: háttérkörben (nincs a Kommandant szava) nem fut; tudásbázis-körben szöveg nem, állapot igen; a
     rizsrakéták nem kapják meg; az útválasztó a módosítás szándékára betölti.
A tábla a szerver saját DDL-jéből készül (server.py), hogy a teszt ugyanazt a sémát lássa, mint az éles Bridge.
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from pathlib import Path

import pytest

import feladatlista
from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: F401 — a Feldwebel-kör

GYOKER = Path(__file__).resolve().parent.parent
REGI_CIM = "Twitter plugin + Telegram channel + content pipeline"
UJ_CIM = "Telegram channel + content pipeline"


def _run(c):
    return asyncio.run(c)


def _tasks_ddl() -> str:
    """A `tasks` tábla DDL-je szó szerint a server.py-ból (a szerver `init_db`-je ezzel hozza létre)."""
    m = re.search(r"CREATE TABLE IF NOT EXISTS tasks \((.*?)\);", (GYOKER / "server.py").read_text(), re.S)
    assert m, "a server.py-ban nincs meg a tasks tábla DDL-je"
    return f"CREATE TABLE tasks ({m.group(1)})"


@pytest.fixture
def tdb(tmp_path):
    """Kitalált feladatlista a valódi sémán: #13 (a régi cím), #17 (teszt-feladat leírással), #18 (leírás nélkül)."""
    ut = tmp_path / "feladatok.db"
    con = sqlite3.connect(ut)
    con.execute(_tasks_ddl())
    for tid, cim, leiras in ((13, REGI_CIM, "plugins/twitter.py, Telegram broadcast, recipe→multi-channel"),
                             (17, "[TESZT] update_task append-fix ellenőrzés — törölhető", "EREDETI TÖRZS"),
                             (18, "Leírás nélküli feladat", "")):
        con.execute("INSERT INTO tasks (id, title, description, assigned_to, assigned_by, priority, status, "
                    "created_at, updated_at) VALUES (?, ?, ?, 'cli-claus', 'kommandant', 'normal', 'pending', "
                    "'2026-04-10T00:00:00+00:00', '2026-04-10T00:00:00+00:00')", (tid, cim, leiras))
    con.commit()
    con.close()

    def get_db():
        k = sqlite3.connect(ut)
        k.row_factory = sqlite3.Row
        return k
    return get_db


def _sor(get_db, tid):
    c = get_db()
    r = c.execute("SELECT title, status, description, updated_at FROM tasks WHERE id = ?", (tid,)).fetchone()
    c.close()
    return dict(r)


# ══ 1. A KÖZÖS ÚT ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_a_cim_atirasa_a_tobbit_nem_bantja(tdb):
    v = feladatlista.modosit(tdb, 13, title=f"  {UJ_CIM} ", caller="leutnant")
    assert v["status"] == "updated" and v["task_id"] == 13 and v["description_mode"] == "unchanged"
    assert v["elotte"] == {"title": REGI_CIM, "status": "pending"}
    assert v["utana"] == {"title": UJ_CIM, "status": "pending"}
    s = _sor(tdb, 13)
    assert s["title"] == UJ_CIM and s["status"] == "pending"
    assert s["description"].startswith("plugins/twitter.py") and s["updated_at"] > "2026-04-10T00:00:00+00:00"


def test_lezaras_es_jegyzet_egy_hivasban(tdb):
    v = feladatlista.modosit(tdb, "17", status="Cancelled", description="Elavult, a Kommandant szerint törölhető.",
                             caller="leutnant")
    assert v["utana"]["status"] == "cancelled" and v["description_mode"] == "appended"
    d = _sor(tdb, 17)["description"]
    assert d.startswith("EREDETI TÖRZS\n\n--- [") and "· leutnant] ---\nElavult" in d     # a régi törzs megmaradt


def test_ures_leirashoz_a_jegyzet_elvalaszto_nelkul_kerul(tdb):
    feladatlista.modosit(tdb, 18, description="első jegyzet", caller="feldwebel")
    assert _sor(tdb, 18)["description"] == "első jegyzet"


@pytest.mark.parametrize("kw, hiba", [
    ({"status": "done"}, "ismeretlen állapot"),
    ({"title": "   "}, "nem lehet üres"),
    ({"title": "x" * (feladatlista.CIM_MAX + 1)}, "túl hosszú"),
    ({}, "nincs mit módosítani"),
])
def test_hibas_bemenetre_hiba_es_semmi_nem_valtozik(tdb, kw, hiba):
    elotte = _sor(tdb, 13)
    v = feladatlista.modosit(tdb, 13, **kw)
    assert hiba in v["error"] and _sor(tdb, 13) == elotte


def test_nem_letezo_es_ervenytelen_feladatszam(tdb):
    assert feladatlista.modosit(tdb, 999, status="completed")["error"] == "nincs ilyen feladat: #999"
    assert "érvénytelen feladatszám" in feladatlista.modosit(tdb, "tizenhárom", status="completed")["error"]


def test_a_teljes_felulirast_csak_kimondva(tdb):
    v = feladatlista.modosit(tdb, 17, description="HELYREÁLLÍTOTT TÖRZS", replace_description=True)
    assert v["description_mode"] == "replaced" and _sor(tdb, 17)["description"] == "HELYREÁLLÍTOTT TÖRZS"


# ══ 2–3. A LEUTNANT / FELDWEBEL ESZKÖZE ═════════════════════════════════════════════════════════════════════════

class _Ctx:
    def __init__(self, get_db):
        self.get_db = get_db


LEUTNANT_KOR = {"chat_id": "42", "text": "Leutnant, írd át a #13 címét", "szerep": "leutnant"}


def test_a_leutnant_atirja_a_13_cimet_es_lezarja_a_17_et(tdb):
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool_nyers("update_task", {"task_id": 13, "title": UJ_CIM, "status": "",
                                                                      "note": ""}, _Ctx(tdb), LEUTNANT_KOR)))
    assert v["elotte"]["title"] == REGI_CIM and v["utana"]["title"] == UJ_CIM
    v = json.loads(_run(responder._execute_tool_nyers(
        "update_task", {"task_id": 17, "status": "cancelled", "note": "Elavult teszt-feladat."}, _Ctx(tdb),
        LEUTNANT_KOR)))
    assert v["utana"]["status"] == "cancelled"
    assert "· leutnant] ---\nElavult teszt-feladat." in _sor(tdb, 17)["description"]
    # a nyitott lista (list_tasks) már az új címet mutatja, a lezárt #17 nélkül
    lista = json.loads(_run(responder._execute_tool_nyers("list_tasks", {}, _Ctx(tdb), LEUTNANT_KOR)))["tasks"]
    assert {t["id"]: t["title"] for t in lista} == {13: UJ_CIM, 18: "Leírás nélküli feladat"}


def test_a_feldwebel_hibat_kap_nem_kivetelt(tdb):
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool_nyers("update_task", {"task_id": 999, "status": "completed"},
                                                      _Ctx(tdb), {"chat_id": "42", "text": "x"})))
    assert v == {"error": "nincs ilyen feladat: #999"}


def test_a_create_task_a_valodi_semaval_is_beszur(tdb):
    """Az `updated_at` a szerver sémájában NOT NULL: a Feldwebel régi beszúrása „NOT NULL constraint failed” volt."""
    from feldwebel import responder
    v = json.loads(_run(responder._execute_tool_nyers("create_task", {"title": "Új próba-feladat"}, _Ctx(tdb),
                                                      LEUTNANT_KOR)))
    assert v["success"] and isinstance(v["task_id"], int), v
    c = tdb()
    r = c.execute("SELECT title, assigned_by, status, created_at, updated_at FROM tasks WHERE id = ?",
                  (v["task_id"],)).fetchone()
    c.close()
    assert tuple(r)[:3] == ("Új próba-feladat", "leutnant", "pending") and r["created_at"] == r["updated_at"]


# ══ 4. AZ MCP-ESZKÖZ (server.update_task) ═══════════════════════════════════════════════════════════════════════

def test_az_mcp_update_task_a_cimet_is_irja_es_nem_hazudik(tdb, monkeypatch):
    import server
    monkeypatch.setattr(server, "get_db", tdb)
    v = json.loads(_run(server.update_task(13, title=UJ_CIM, caller="")))
    assert v["status"] == "updated" and v["utana"]["title"] == UJ_CIM
    v = json.loads(_run(server.update_task(17, description="második jegyzet", caller="")))
    assert v["description_mode"] == "appended" and "EREDETI TÖRZS" in _sor(tdb, 17)["description"]
    assert json.loads(_run(server.update_task(999, status="completed", caller="")))["error"] == \
        "nincs ilyen feladat: #999"


# ══ 5. A KAPUK ÉS AZ ÚTVÁLASZTÓ ═════════════════════════════════════════════════════════════════════════════════

def test_hatterkorben_nem_fut_a_nem_elesitett_kapu_mellett(tdb, monkeypatch):
    from feldwebel import responder
    monkeypatch.delenv("BIZALOM_MOD", raising=False)
    hatter = {"chat_id": "leutnant:hatter:dispatch", "text": "x", "szerep": "leutnant", "hatter": True}
    v = json.loads(_run(responder._execute_tool("update_task", {"task_id": 13, "title": UJ_CIM}, _Ctx(tdb),
                                                kor=hatter)))
    assert "háttérkörben (leutnant)" in v["error"] and _sor(tdb, 13)["title"] == REGI_CIM


def test_tudasbazis_korben_szoveg_nem_allapot_igen(tdb):
    import futar_kliens
    from feldwebel import responder
    assert futar_kliens.sf_fele("update_task", {"task_id": 13, "title": "x"})
    assert futar_kliens.sf_fele("update_task", {"task_id": 13, "note": "x"})
    assert not futar_kliens.sf_fele("update_task", {"task_id": 17, "status": "cancelled"})
    v = json.loads(_run(responder._execute_tool_nyers("update_task", {"task_id": 13, "title": UJ_CIM}, _Ctx(tdb),
                                                      LEUTNANT_KOR, vedett=True)))
    assert v["error"] == futar_kliens.SF_FELE_HIBA and _sor(tdb, 13)["title"] == REGI_CIM
    v = json.loads(_run(responder._execute_tool_nyers("update_task", {"task_id": 17, "status": "cancelled"},
                                                      _Ctx(tdb), LEUTNANT_KOR, vedett=True)))
    assert v["utana"]["status"] == "cancelled"


def test_a_rizsraketak_es_a_hatterugynokok_nem_kapjak_meg():
    import feladat_ugynok
    import hopsz
    import nachtschicht
    import server
    assert "update_task" in server.SUBAGENT_TILTOTT and "update_task" not in server.SUBAGENT_TOOL_NAMES
    assert "update_task" in feladat_ugynok.TILTOTT and "update_task" in nachtschicht.TILTOTT
    assert "update_task" in hopsz.KINAI_UGYNOKHOZ          # az adatvédelmi elutasítás zaj, nem Faber-kérelem


def test_az_eszkoz_a_keszletben_es_a_kategoriaban_van():
    import bizalom
    from feldwebel import eszkoz_ut, responder
    nevek = [t["function"]["name"] for t in responder.TOOLS]
    assert nevek.count("update_task") == 1
    sema = next(t for t in responder.TOOLS if t["function"]["name"] == "update_task")["function"]["parameters"]
    assert sema["required"] == ["task_id"] and set(sema["properties"]) == {"task_id", "title", "status", "note"}
    assert sema["properties"]["status"]["enum"] == list(feladatlista.ALLAPOTOK)
    assert "update_task" not in eszkoz_ut.MAG                 # halasztva: a stabil előtag nem nő
    assert bizalom.osztaly("update_task", {}) == "ir"
    # a modell a látható kategóriával maga is betöltheti; az előtöltés kihagyja (a levél-kör plafonja miatt)
    elerheto = {"calendar_create", "create_task", "update_task"}
    _, nevek, kat = eszkoz_ut.betolt(["naptar_feladat"], elerheto)
    assert "update_task" in nevek
    _, nevek, _ = eszkoz_ut.betolt(["naptar_feladat"], elerheto, elotolt=True)
    assert "update_task" not in nevek
    szoveg, nevek, kat = eszkoz_ut.betolt(["naptar_feladat"], elerheto, kesz={"naptar_feladat"})   # a modell kéri
    assert nevek == ["update_task"] and "feladat_modositas" in kat and "MEGLÉVŐ FELADAT" in szoveg


@pytest.mark.parametrize("szoveg", [
    "Leutnant, a #13-as feladat címét szűkítsd: Telegram channel + content pipeline",
    "Írd át a 13-as feladatot",
    "A 17-es feladat törölhető",
    "zárd le a tesztfeladatot",
    "Módosítsd a feladat állapotát készre",
])
def test_a_modositas_szandeke(szoveg):
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.feladat_modositas_szandek(szoveg), szoveg


@pytest.mark.parametrize("szoveg", ["mi a feladatom ma?", "mi a helyzet a forinttal?", "írd át a levelet Lacinak",
                                    "új feladatot vegyél fel"])
def test_nem_minden_feladat_szo_modositas(szoveg):
    from feldwebel import eszkoz_ut
    assert not eszkoz_ut.feladat_modositas_szandek(szoveg), szoveg


def test_a_kor_a_modositas_szandekara_elotolti_a_plafon_alatt(kor):
    futtat, _ = kor
    # a „#13” alakot a `dokumentum` mintája is elkapja (a Studio-fájl száma) — a régi viselkedés, nem ennek a rétegnek a
    # költsége; a plafont a számjel nélküli mondat méri
    p, kw = futtat("Leutnant, a 13-as feladat címét szűkítsd: Telegram channel + content pipeline")
    assert "update_task" in _refek(kw)
    eredmeny = [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert "MEGLÉVŐ FELADAT" in eredmeny
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)
    _, kw = futtat("Leutnant, a #13-as feladat címét szűkítsd: Telegram channel + content pipeline")
    assert "update_task" in _refek(kw)
    # a levél- és a naptár-kör előtöltése nem hozza (a plafon miatt): ott a modell kérésére jön
    _, kw = futtat("írj levelet Lacinak, hogy a csütörtöki megbeszélés átkerül péntek 10-re")
    assert "update_task" not in _refek(kw) and "create_task" in _refek(kw)
    _, kw = futtat("mi a helyzet a forinttal?")
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "update_task" not in _refek(kw)
