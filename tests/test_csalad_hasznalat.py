"""CSALÁD-HASZNÁLAT (12-05): a Feldwebel megmondja, használta-e Réka a rendszert — tartalom nélkül.

Az eset: a Kommandant 12-05-én megkérdezte, „Réka használta a rendszert?”, és a Feldwebel nem tudta (a
`family_presence` nem volt a készletében). A teszt a Bridge saját adatbázis-rétegét (a `server.get_db` sémáját) egy
ideiglenes fájlon építi fel, mint a test_ralatas_v23.
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import csalad_hasznalat as ch
import youngereka_budget as budget
import youngereka_chat as chat

MOST = datetime(2026, 12, 5, 14, 0, tzinfo=timezone.utc)
TITOK = "ezt a szöveget soha nem láthatja a Feldwebel"


@pytest.fixture
def db(tmp_path):
    ut = tmp_path / "bridge.db"
    conn = sqlite3.connect(ut)
    conn.row_factory = sqlite3.Row
    chat.ensure_schema(conn)
    chat.ensure_oversight_schema(conn)
    budget.ensure_schema(conn)
    conn.execute("CREATE TABLE heartbeats (instance TEXT PRIMARY KEY, last_seen TEXT NOT NULL, session_info TEXT "
                 "DEFAULT '', last_activity_source TEXT DEFAULT '')")
    sid = str(uuid.uuid4())
    conn.execute("INSERT INTO yr_chat_sessions (id,instance,title,created_at,updated_at) VALUES (?,?,?,?,?)",
                 (sid, "YoungeReka", "Réka dolga", "2026-11-20T10:00:00+00:00", "2026-12-03T18:00:00+00:00"))
    for nap in ("2026-11-20T10:00:00+00:00", "2026-11-28T19:30:00+00:00", "2026-12-03T18:00:00+00:00"):
        conn.execute("INSERT INTO yr_chat_messages (id,session_id,role,content,created_at) VALUES (?,?,?,?,?)",
                     (str(uuid.uuid4()), sid, "user", TITOK, nap))
    conn.execute("INSERT INTO yr_spend (id,instance,day,usd,model,source,created_at) VALUES (?,?,?,?,?,?,?)",
                 (str(uuid.uuid4()), "YoungeReka", "2026-12-03", 0.42, "deepseek", "chat", "2026-12-03T18:00:00"))
    conn.execute("INSERT INTO heartbeats (instance,last_seen,last_activity_source) VALUES (?,?,?)",
                 ("YoungeReka", "2026-12-04T09:15:00+00:00", "search_memory"))
    conn.commit()
    conn.close()

    def get_db():
        c = sqlite3.connect(ut)
        c.row_factory = sqlite3.Row
        return c
    return get_db


def test_reka_hasznalata_idopontokkal_tartalom_nelkul(db):
    ki = ch.eszkoz({"ki": "Réka"}, modell="claude-sonnet-5-5", get_db=db, most=MOST)
    assert "Réka (YoungeReka)" in ki
    assert "3 üzenet összesen" in ki
    assert "utolsó 2026-12-03 19:00" in ki                      # helyi idő (UTC+1)
    assert "MCP-út" in ki and "2026-12-04 10:15" in ki and "search_memory" in ki
    assert "0.42 USD" in ki
    assert TITOK not in ki and "Réka dolga" not in ki            # se üzenet, se cím
    assert "Anna" not in ki.split("(Forrás")[0]                   # csak akit kérdezett


def test_ures_ki_mindharom_es_a_nem_hasznalo_kimondva(db):
    ki = ch.eszkoz({}, modell="claude-sonnet-5-5", get_db=db, most=MOST)
    for nev in ("Réka (YoungeReka)", "Anna (AnnaKatheder)", "Bella (Bella)"):
        assert nev in ki
    anna = ki.split("Anna (AnnaKatheder):")[1].split("Bella (Bella):")[0]
    assert "még egyetlen üzenetet sem írt" in anna and "nincs nyoma" in anna and "nincs." in anna


def test_kinai_modell_nem_kapja(db):
    ki = ch.eszkoz({"ki": "Réka"}, modell="deepseek-v4-pro", get_db=db, most=MOST)
    assert ki.startswith('{"error"') and "Claude" in ki
    assert not ch.tartalom(ch.ESZKOZ, ki)
    assert ch.tartalom(ch.ESZKOZ, ch.eszkoz({"ki": "Réka"}, modell="claude-sonnet-5-5", get_db=db, most=MOST))


def test_ismeretlen_nev_hiba(db):
    assert ch.eszkoz({"ki": "Kati"}, modell="claude-opus-5-5", get_db=db).startswith('{"error"')


@pytest.mark.parametrize("szoveg", [
    "Réka használta a rendszert?",
    "Mikor írt utoljára Réka?",
    "Anna belépett mostanában?",
    "mennyit költött Bella ebben a hónapban?",
    "Fülecske aktív volt a héten?",
])
def test_szandek_igen(szoveg):
    assert ch.szandek(szoveg)


@pytest.mark.parametrize("szoveg", [
    "Réka születésnapja mikor van?",                   # név, de nem használat
    "annak a keretnek mi a helyzete?",                 # „annak” névmás, nem Anna
    "használta valaki a nyomtatót?",                   # használat, de nincs családtag
])
def test_szandek_nem(szoveg):
    assert not ch.szandek(szoveg)


def test_a_feldwebel_keszleteben_es_a_rejtett_kategoriaban():
    from feldwebel import eszkoz_ut
    import bizalom
    assert eszkoz_ut.REJTETT_KATEGORIAK["csalad"]["eszkozok"] == (ch.ESZKOZ,)
    assert bizalom.ESZKOZ_OSZTALY[ch.ESZKOZ] == "olvas"
    assert bizalom.osztaly(ch.ESZKOZ, {}) == "olvas"


def test_sosem_nyers_sql_hiba_a_hianyzo_oszlopnal(tmp_path):
    """Régi séma (nincs `last_activity_source`, nincs yr_spend): a válasz megy, a hiányzó rész kimondva."""
    ut = tmp_path / "regi.db"
    c = sqlite3.connect(ut)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE heartbeats (instance TEXT PRIMARY KEY, last_seen TEXT NOT NULL)")
    c.execute("INSERT INTO heartbeats VALUES ('YoungeReka', ?)", ((MOST - timedelta(days=2)).isoformat(),))
    c.commit()
    c.close()

    def get_db():
        k = sqlite3.connect(ut)
        k.row_factory = sqlite3.Row
        return k
    ki = ch.eszkoz({"ki": "Réka"}, modell="claude-sonnet-5-5", get_db=get_db, most=MOST)
    assert "MCP-út (a saját Claude-jából): utolsó eszközhívás 2026-12-03 15:00 (2 napja)" in ki


def test_nap_ota_naptari_napban():
    most = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    assert ch._nap_ota("2026-12-05T21:32:00+00:00", most) == " (tegnap)"      # 22:32 helyi idő, 11 órája
    assert ch._nap_ota("2026-12-06T07:00:00+00:00", most) == " (ma)"
    assert ch._nap_ota("2026-12-03T10:00:00+00:00", most) == " (3 napja)"
