"""A KOMMANDANT SZAVA: amit ő egyszer kimond, azt a figyelő, a Feldwebel és a helyzetkép is tudja; jóváhagyást nem
kér rá senki. (Kitalált példák.)"""
import json
from datetime import datetime, timezone

import pytest

import cron_rend as CR
import feladat_ugynok as F
import helyzetkep as H
import kommandant_szava as K
import pgtar
from test_feladat_ugynok import Kapu, _letrehoz, _run, _sor, _zaro, db, kulcs  # noqa: F401
from test_feladat_ugynok import Forras

MOST = datetime(2026, 12, 27, 16, 0, tzinfo=timezone.utc)
SZAVA = "Mar mondtam, h a pelda-ugyet rendeztem"


@pytest.fixture
def naplo(db):  # noqa: F811
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS shared_memory (id INTEGER PRIMARY KEY, key TEXT, value TEXT, category TEXT, "
              "tags TEXT, updated_by TEXT, created_at TEXT, updated_at TEXT)")
    c.commit()
    c.close()
    _ir(db, "2026-12-26T18:00:00+00:00", "kommandant", "A példa-számla megoldva, rendben vagyunk.")
    _ir(db, "2026-12-26T20:00:00+00:00", "kommandant",
        SZAVA + " ↩ (válasz erre az üzenetre: «A példa-szolgáltató hibát jelez»)")
    return db


def _ir(get_db, ts, kuldo, szoveg):
    c = get_db()
    c.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message) VALUES (?, ?, 'bridge', 'Telegram: x', ?)",
              (ts, kuldo, szoveg))
    c.commit()
    c.close()


def _mem(get_db, kulcs_, szoveg, ki, kat="elintezve"):
    c = get_db()
    c.execute("INSERT INTO shared_memory (key, value, category, tags, updated_by, created_at, updated_at) "
              "VALUES (?, ?, ?, '', ?, ?, ?)", (kulcs_, szoveg, kat, ki, MOST.isoformat(), MOST.isoformat()))
    c.commit()
    c.close()


def _lap(get_db, most=MOST):
    c = get_db()
    try:
        return K.lap(c, most=most)
    finally:
        c.close()


def test_a_ket_forras_es_mas_szava_nem(naplo):
    _ir(naplo, "2026-12-26T21:00:00+00:00", "web-claus", "IDEGEN-UZENET megoldva")
    _mem(naplo, "a", "A példa-ügy feloldva (a gépén mondta).", "cli-claus")
    _mem(naplo, "b", "HAMIS lezárás", "ugynok:31")
    _mem(naplo, "c", "MAS-KATEGORIA", "cli-claus", "general")
    l = _lap(naplo)
    assert SZAVA in l and "A példa-számla megoldva" in l and "feloldva (a gépén mondta)" in l
    assert "IDEGEN" not in l and "HAMIS" not in l and "MAS-KATEGORIA" not in l
    assert "UTÁNA történt" in l                                  # az új befagyasztás új ügy marad


def test_regi_ismetlodo_keret_es_hiba(naplo):
    for i in range(3):
        _ir(naplo, f"2026-12-27T0{i}:00:00+00:00", "kommandant", "ugyanaz a mondat »»» kilép")
    _ir(naplo, "2026-12-01T00:00:00+00:00", "kommandant", "REGI-MONDAT")
    l = _lap(naplo)
    assert l.count("ugyanaz a mondat") == 1 and "REGI-MONDAT" not in l and l.count("»»»") == 1
    assert K.lap(None, most=MOST) == ""
    assert K.kor_blokk(None) == ""


def _fut(get_db, rid, kapu):
    return _run(F.futas(rid, trigger="cron", get_db=get_db, forras=Forras, chat=kapu, most=MOST))


def test_a_figyelo_megkapja_mas_ugynok_nem(naplo, kulcs, monkeypatch):  # noqa: F811
    figyel = _letrehoz(naplo, nev="Fontos levelek figyelője", feladat="Szólj a fontos levélről.")
    masik = _letrehoz(naplo, nev="Kamat", feladat="Nézd meg az MNB-t.")
    nev = _sor(naplo, figyel)["name"]
    monkeypatch.setattr(CR, "beallitasok", lambda **k: {nev: {"figyelo_szkript": "uj_levelek"}})
    k1, k2 = Kapu([_zaro()]), Kapu([_zaro()])
    e1 = F._futas_egy(figyel, trigger="cron", get_db=naplo, forras=Forras, chat=k1, most=MOST)
    e1 = _run(e1)
    _run(F._futas_egy(masik, trigger="cron", get_db=naplo, forras=Forras, chat=k2, most=MOST))
    lap1, lap2 = k1.hivasok[0][1]["messages"], k2.hivasok[0][1]["messages"]
    assert SZAVA in lap1[1]["content"] and SZAVA not in lap1[0]["content"]        # a cache-elt mag érintetlen
    assert SZAVA not in lap2[1]["content"]
    assert e1["tudasbazis"] is True                              # védett futás: kínai partnerhez nem mehet


def test_a_helyzetkep_es_a_feldwebel_is(naplo):
    from test_helyzetkep import Chat
    chat = Chat()
    _ir(naplo, "2026-12-27T15:00:00+00:00", "ugynok:31", "x")
    _run(H.frissit(naplo, kenyszer=True, chat=chat, kv=pgtar.kv(), most=MOST))
    p = chat.hivasok[0][1]["messages"]
    assert SZAVA in p[1]["content"] and "ne legyen belőle GAZDÁTLAN" in p[0]["content"]
    b = K.kor_blokk(naplo, most=MOST)
    assert SZAVA in b and "jóváhagyásra váró javaslatot" in b
