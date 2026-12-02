"""12-02 — BESZÉLGETÉS-KERESŐ (Hermes `session_search` átvétel, beszelgetes_kereso.py): a régi beszélgetések keresése.

A kereső magyar ragozott szóra is talál · szál + nap a beszélgetés · a levél-befogadó kimarad · az ügynöknapló hátra
sorolva · az élő ablak kimarad, de kimondva · scroll / read / browse / search-in-session · időkorlát · VAGY-lazítás ·
nem-core hívó csak a sajátját látja · a kulcsok kimaszkolva · a lemaradt index kimondva · élő Postgres (eldobható).
"""
from __future__ import annotations

import json
import os

import pytest

import beszelgetes_kereso as B


@pytest.fixture(autouse=True)
def ix():
    i = B.MemIndex()
    B.index_beallit(i)
    yield i
    B.index_beallit(None)


def _ir(get_db, sorok):
    c = get_db()
    for ts, kuldo, cimzett, uzenet in sorok:
        c.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message) VALUES (?, ?, ?, ?, ?)",
                  (ts, kuldo, cimzett, f"Telegram: {uzenet[:20]}", uzenet))
    c.commit()
    c.close()


def _keres(get_db, **kw):
    return json.loads(B.session_search(get_db=get_db, **kw))


ALAP = [
    ("2026-11-10T09:00:00+00:00", "kommandant", "bridge", "Nézd meg a bérleti szerződés felmondási idejét."),
    ("2026-11-10T09:01:00+00:00", "feldwebel-deepseek", "kommandant", "A szerződés szerint 30 napos a felmondás."),
    ("2026-11-10T09:05:00+00:00", "capture-daemon", "kommandant", "Levél: szerződés felmondása — titkos tartalom"),
    ("2026-11-20T10:00:00+00:00", "kommandant", "bridge", "Mi lett a forint-elemzéssel?"),
    ("2026-11-20T10:01:00+00:00", "leutnant", "kommandant", "A forint-elemzés kész, a jelentés a kabinban."),
]


def test_a_szokezdet_a_magyar_toldalekot_levagja():
    assert B.tove("szerződésben") == "szerzodes" and B.tove("felmondásról") == "felmondas"
    assert B.tove("Lacinak") == "laci" and B.tove("levelet") == "level" and B.tove("alma") == "alma"
    assert [w.to for w in B.szavak("a szerződésről és az ÁFA")] == ["szerzodes", "afa"]


ZAJ = [(f"2026-11-30T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)]


def test_a_kereso_magyar_ragozott_szora_is_talal(get_db):
    _ir(get_db, ALAP + ZAJ)
    for kerdes in ("szerződésről", "szerződésben felmondásról", "szerzodes felmondasat"):
        r = _keres(get_db, query=kerdes)
        assert r["success"] and r["count"] == 1, (kerdes, r)
        e = r["results"][0]
        assert e["session_id"] == "kommandant|bridge@2026-11-10" and ">>>" in e["snippet"]
    # a levél-befogadó sorai nincsenek az indexben
    assert "titkos tartalom" not in json.dumps(_keres(get_db, query="szerződés titkos"), ensure_ascii=False)


def test_felfedezes_a_legjobb_teljes_ablakkal_a_tobbi_tomoren(get_db):
    sorok = []
    for nap in ("2026-11-01", "2026-11-02", "2026-11-03"):
        sorok += [(f"{nap}T08:00:00+00:00", "kommandant", "bridge", f"Dugattyú reklamáció állása {nap}?"),
                  (f"{nap}T08:01:00+00:00", "feldwebel-x", "kommandant", "A dugattyú ügye halad.")]
    _ir(get_db, sorok + [(f"2026-11-04T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    r = _keres(get_db, query="dugattyú", limit=3)
    assert r["count"] == 3 and len({e["session_id"] for e in r["results"]}) == 3      # beszélgetésenként egy
    elso, masodik = r["results"][0], r["results"][1]
    assert elso["detail"] == "full" and len(elso["messages"]) >= 2 and any(m.get("anchor") for m in elso["messages"])
    assert masodik["detail"] == "compact" and len(masodik["messages"]) == 1
    assert {m["role"] for m in elso["messages"]} <= {"user", "assistant"}


def test_az_ugynoknaplo_hatra_sorolva(get_db):
    _ir(get_db, [("2026-11-05T08:00:00+00:00", "ugynok:12", "ugynok:12", "kamat kamat kamat kamatdöntés kamat")] * 3
        + [("2026-11-06T08:00:00+00:00", "kommandant", "bridge", "Mikor lesz a kamatdöntés?")]
        + [(f"2026-11-07T08:0{i}:00+00:00", "kommandant", "bridge", f"más {i}") for i in range(9)])
    r = _keres(get_db, query="kamatdöntés", limit=2)
    assert r["results"][0]["source"] == "kommandant|bridge" and r["results"][1]["source"] == "ugynok:12"


def test_az_elo_ablak_kimarad_de_kimondva(get_db):
    _ir(get_db, [("2026-12-02T08:00:00+00:00", "kommandant", "bridge", "A Lightpanda bekötése kész?")])
    r = _keres(get_db, query="Lightpanda")
    assert r["count"] == 0 and r["hidden_live_context"]["count"] == 1
    _ir(get_db, [(f"2026-12-02T09:0{i}:00+00:00", "kommandant", "bridge", f"új üzenet {i}") for i in range(8)])
    r = _keres(get_db, query="Lightpanda")
    assert r["count"] == 1 and "hidden_live_context" not in r


def test_scroll_read_browse_es_keresés_egy_beszelgetesben(get_db):
    _ir(get_db, [(f"2026-11-11T08:{i:02d}:00+00:00", "kommandant" if i % 2 == 0 else "feldwebel-x",
                  "bridge" if i % 2 == 0 else "kommandant", f"üzenet {i} " + ("adóbevallás" if i == 17 else "semmi"))
                 for i in range(40)])
    _ir(get_db, [(f"2026-11-12T08:0{i}:00+00:00", "kommandant", "bridge", f"élő {i}") for i in range(9)])
    sid = "kommandant|bridge@2026-11-11"
    r = _keres(get_db, session_id=sid)
    assert r["mode"] == "read" and r["message_count"] == 40 and r["truncated"] and len(r["messages"]) == 30
    s = _keres(get_db, session_id=sid, around_message_id=18, window=2)
    assert s["mode"] == "scroll" and [m["id"] for m in s["messages"]] == [16, 17, 18, 19, 20]
    assert s["messages_before"] == 15 and s["messages_after"] == 29          # a szál a következő napon folytatódik
    k = _keres(get_db, session_id=sid, query="adóbevallásról")
    assert k["count"] == 1 and k["results"][0]["match_message_id"] == 18
    b = _keres(get_db)
    assert b["mode"] == "browse" and b["results"][0]["session_id"] == "kommandant|bridge@2026-11-12"
    elo = _keres(get_db, session_id="kommandant|bridge@2026-11-12", around_message_id=49)
    assert elo["success"] is False and "active context" in elo["error"]
    assert _keres(get_db, session_id="rossz")["success"] is False


def test_idokorlat_es_vagy_lazitas(get_db):
    _ir(get_db, ALAP + [(f"2026-11-30T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    assert _keres(get_db, query="forint", after="2026-11-15")["count"] == 1
    assert _keres(get_db, query="forint", before="2026-11-15")["count"] == 0
    assert _keres(get_db, query="szerződés", after="1x")["success"] is False
    r = _keres(get_db, query="forint zsiráf")
    assert r["count"] == 1 and r["relaxed_from"] == "forint zsiráf"
    assert _keres(get_db, query="a az")["success"] is False


def test_nem_core_hivo_csak_a_sajatjat_latja(get_db, monkeypatch):
    import permissions
    monkeypatch.setitem(permissions.INSTANCE_PROFILES, "YoungeReka",
                        permissions.PermissionProfile(instance_id="YoungeReka", display_name="Réka"))
    _ir(get_db, ALAP + [("2026-11-21T10:00:00+00:00", "YoungeReka", "bridge", "Réka kérdése a szerződésről."),
                        ("2026-11-21T10:01:00+00:00", "kommandant", "YoungeReka", "Réka, a szerződést átnézem."),
                        ("2026-11-21T10:02:00+00:00", "kommandant", "bridge", "A titkos szerződés felmondása.")])
    assert B.szal("kommandant", "YoungeReka") == "kommandant|youngereka"
    r = _keres(get_db, query="szerződés", hivo="YoungeReka", limit=10, detail="full")
    assert sorted(e["source"] for e in r["results"]) == ["bridge|youngereka", "kommandant|youngereka"]
    assert "felmondás" not in json.dumps(r, ensure_ascii=False) and "titkos" not in json.dumps(r, ensure_ascii=False)
    assert _keres(get_db, session_id="kommandant|bridge@2026-11-10", hivo="YoungeReka")["success"] is False
    assert _keres(get_db, query="szerződés", hivo="ismeretlen")["success"] is False


def test_a_kulcsok_kimaszkolva(get_db, monkeypatch):
    monkeypatch.setenv("VALAMI_API_KEY", "nagyontitkos-ertek-123")
    _ir(get_db, [("2026-11-13T08:00:00+00:00", "kommandant", "bridge",
                  "A kulcs: sk-ant-api03-abcdefghijklmnop és nagyontitkos-ertek-123, a jelszókezelőbe.")]
        + [(f"2026-11-14T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    r = json.dumps(_keres(get_db, query="jelszókezelő"), ensure_ascii=False)
    assert "sk-ant-api03" not in r and "nagyontitkos-ertek-123" not in r and "jelszókezel" in r


def test_a_lemaradt_index_kimondva(get_db, ix):
    _ir(get_db, ALAP + [(f"2026-11-30T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    r = _keres(get_db, query="szerződés", szinkron_keret_s=0, szinkron_adag=2)
    assert "index_rebuild" in r and 0 < r["index_rebuild"]["percent"] < 100
    r = _keres(get_db, query="szerződés")
    assert "index_rebuild" not in r and r["count"] == 1


def test_a_feldwebel_eszkoze(get_db):
    import memoria_mag
    _ir(get_db, ALAP + [(f"2026-11-30T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    r = json.loads(memoria_mag.vegrehajt("session_search", {"query": "forint", "nem_letezo": 1},
                                         kor={"chat_id": "42"}, modell="claude-sonnet-5-5", get_db=get_db))
    # 12-02 (tanulókör): egy bejárat, két forrás — a tesztben nincs futár (nincs kulcs), a Bridge-index a tartalék
    assert r["forras"] == "bridge_index" and r["forrasok"][0]["miert"].startswith("tartalék")
    assert r["forrasok"][0]["eredmeny"]["count"] == 1 and memoria_mag.tartalom("session_search", json.dumps(r))
    assert B.szandek("mit mondtam múltkor a felmondásról?") and not B.szandek("mi a helyzet a forinttal?")


# ── élő Postgres (eldobható konténer; DSN nélkül kimarad) ───────────────────────────────────────────────────────

DSN = os.environ.get("MEMORIA_TESZT_DSN", "")


@pytest.mark.skipif(not DSN, reason="MEMORIA_TESZT_DSN nincs (eldobható PG)")
def test_pg_index_magyar_szotovezovel(get_db, monkeypatch):
    import pgtar
    with pgtar.kapcsolat(DSN) as k:
        k.execute("DROP TABLE IF EXISTS beszelgetes_index")
        k.execute("DELETE FROM bridge_kv WHERE kulcs = %s", [B.KURZOR_KULCS]) if k.execute(
            "SELECT to_regclass('bridge_kv') AS t").fetchone()["t"] else None
    pgtar._SEMA_KESZ.clear()
    ix = B.PgIndex(DSN)
    B.index_beallit(ix)
    _ir(get_db, ALAP + [("2026-11-21T10:00:00+00:00", "kommandant", "bridge", "We were running the backtests.")]
        + [(f"2026-11-30T08:0{i}:00+00:00", "kommandant", "bridge", f"zaj {i}") for i in range(9)])
    r = _keres(get_db, query="szerződésben")
    assert r["count"] == 1 and r["index"] == "Postgres"
    assert _keres(get_db, query="felmondásról szerződésről")["count"] == 1
    assert _keres(get_db, query="run backtest")["count"] == 1                 # angol szótő
    assert _keres(get_db, query="forint", after="2026-11-15")["count"] == 1
    s = _keres(get_db, session_id="kommandant|bridge@2026-11-10", around_message_id=1, window=1)
    assert [m["id"] for m in s["messages"]] == [1, 2]                          # a 3. (levél) nincs az indexben
    assert ix.kurzor() == B.forras_max(get_db)
