"""analyze_upload (12-07, Faber #32): a kép száma nélkül sem kell találgatni.

12-02 16:23, a Coordinator: a Kommandant ITAKA-fotója a [Melléklet #13] volt, de a számot nem tudta — 11 számot
végigpróbált (1, 5, 10, 20, 30, 50, 11, 12, 14, 9, 8), 7 „nem található” vagy „nem kép”. Ígéret: (1) a „#13”, a
„Melléklet #13” és a Studio file_id is a #13; (2) szám nélkül a legutóbbi kép, kimondva; (3) rossz számnál a hiba
megmondja a legutóbbi képeket; (4) a séma nem kötelezi a számot."""
from __future__ import annotations

import asyncio
import json

import pytest

from feldwebel import BridgeContext, responder

UPLOADS = """CREATE TABLE IF NOT EXISTS uploads (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL,
mime_type TEXT NOT NULL, content_text TEXT DEFAULT '', content_base64 TEXT DEFAULT '', uploaded_by TEXT NOT NULL,
uploaded_at TEXT NOT NULL);"""
STUDIO = "1af0ada4e3a240d2a1134ebabd13bdd3.jpg"


@pytest.fixture
def db(get_db):
    c = get_db()
    c.executescript(UPLOADS)
    for i in range(1, 14):
        mime = "application/pdf" if i == 12 else "image/jpeg"
        c.execute("INSERT INTO uploads (id, filename, mime_type, content_text, content_base64, uploaded_by, uploaded_at)"
                  " VALUES (?, ?, ?, ?, ?, 'kommandant-telegram', ?)",
                  (i, f"foto{i}.jpg", mime, f"átirat {i}", "QUJD", f"2026-12-{i:02d}T10:00:00+00:00"))
    c.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message) VALUES (?, 'kommandant', 'bridge', "
              "'Telegram', ?)", ("2026-12-02T16:12:00", f"Utazás [Melléklet #13: foto.jpg — fénykép · átírva · "
                                                       f"Studio file_id={STUDIO} · szerkesztő: https://x]"))
    c.commit()
    c.close()
    return get_db


@pytest.mark.parametrize("ertek,vart", [(13, 13), ("13", 13), ("#13", 13), ("Melléklet #13", 13), (STUDIO, 13),
                                        (None, 13), ("", 13), (0, 13)])
def test_a_kep_azonositoja(db, ertek, vart):
    c = db()
    fid, jegyzet = responder.upload_azonosito(c, ertek)
    c.close()
    assert fid == vart
    assert bool(jegyzet) == (ertek in (None, "", 0, STUDIO))                 # ami nem szó szerinti szám, kimondva


def _futtat(db, monkeypatch, args):
    async def llm(ctx, payload, cel, timeout=60):
        return {"choices": [{"message": {"content": "ITAKA, Thaiföld"}}], "model": "claude-sonnet-5-5"}, None, []
    import feldwebel
    monkeypatch.setattr(feldwebel, "llm_hivas", llm)
    ctx = BridgeContext(telegram_push=None, get_db=db, capture_state={})
    return json.loads(asyncio.run(responder._execute_tool("analyze_upload", args, ctx)))


def test_szam_nelkul_a_legutobbi_kep_kimondva(db, monkeypatch):
    r = _futtat(db, monkeypatch, {})
    assert r["status"] == "analyzed" and r["file_id"] == 13 and "legutóbbi" in r["melyik"]


def test_rossz_szamnal_a_legutobbi_kepek_listaja(db, monkeypatch):
    for fid, hiba in ((50, "nem található"), (12, "nem kép")):
        r = _futtat(db, monkeypatch, {"file_id": fid})
        assert hiba in r["error"] and [k["id"] for k in r["legutobbi_kepek"]] == [13, 11, 10, 9, 8]
        assert "Melléklet" in r["tipp"]


def test_a_sema_nem_kotelezi_a_szamot():
    d = next(t["function"] for t in responder.TOOLS if t["function"]["name"] == "analyze_upload")
    assert d["parameters"]["required"] == [] and "ne találgass" in d["description"]
