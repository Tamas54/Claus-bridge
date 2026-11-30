"""12-01 — AI-TASK ŐR: az újraindulás vagy elakadás miatt gazdátlan Pyramid-feladat nem marad némán „fut” állapotban."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import ai_task_or
import server


@pytest.fixture
def sorok():
    conn = server.get_db()
    most = datetime.now(timezone.utc)
    ids = {}
    for nev, status, kor_s in [("friss_fut", "running", 60), ("regi_fut", "running", 7200), ("regi_var", "pending", 7200),
                               ("kesz", "completed", 7200)]:
        cur = conn.execute("INSERT INTO ai_tasks (title, description, assigned_by, status, created_at) "
                           "VALUES (?, 'd', 'teszt', ?, ?)", (f"őr-teszt {nev}", status,
                                                              (most - timedelta(seconds=kor_s)).isoformat()))
        ids[nev] = cur.lastrowid
    conn.commit()
    conn.close()
    yield ids
    conn = server.get_db()
    conn.execute(f"DELETE FROM ai_tasks WHERE id IN ({','.join('?' * len(ids))})", tuple(ids.values()))
    conn.commit()
    conn.close()


def _allapot(tid):
    conn = server.get_db()
    try:
        r = conn.execute("SELECT status, error_code, completed_at FROM ai_tasks WHERE id = ?", (tid,)).fetchone()
        return tuple(r)
    finally:
        conn.close()


def test_futas_kozben_csak_az_elakadt_zarul(sorok):
    ki = ai_task_or.lezar(server.get_db, indulas=False)
    lezart = {x["id"] for x in ki}
    assert {sorok["regi_fut"], sorok["regi_var"]} <= lezart and sorok["friss_fut"] not in lezart
    assert _allapot(sorok["regi_fut"])[:2] == ("failed", "elakadt") and _allapot(sorok["regi_fut"])[2]
    assert _allapot(sorok["friss_fut"])[0] == "running"
    assert _allapot(sorok["kesz"])[0] == "completed", "a kész feladathoz nem nyúlhat"


def test_induloskor_minden_nyitott_gazdatlan(sorok):
    ki = ai_task_or.lezar(server.get_db, indulas=True)
    assert {sorok["friss_fut"], sorok["regi_fut"], sorok["regi_var"]} <= {x["id"] for x in ki}
    assert _allapot(sorok["friss_fut"])[:2] == ("failed", "ujraindulas")
    assert _allapot(sorok["kesz"])[0] == "completed"


def test_ertesites_szovege():
    assert ai_task_or.ertesites([]) == ""
    s = ai_task_or.ertesites([{"id": 7, "title": "Forint-elemzés", "assigned_by": "feldwebel", "ok": "ujraindulas"}])
    assert "#7 Forint-elemzés" in s and "újraindulás" in s


def test_cron_lepes_periodikus_es_ertesit(sorok, monkeypatch):
    monkeypatch.setattr(ai_task_or, "_utolso_kor", 0.0)
    kuldott = []

    async def ertesit(sz):
        kuldott.append(sz)
    ki = asyncio.run(ai_task_or.cron_lepes(server.get_db, ertesit))
    assert ki and len(kuldott) == 1 and "60 perc" in kuldott[0]
    assert asyncio.run(ai_task_or.cron_lepes(server.get_db, ertesit)) == [], "a periódus előtt nem fut újra"


def test_hibas_db_nem_dob():
    def rossz():
        raise RuntimeError("nincs DB")
    assert ai_task_or.lezar(rossz, indulas=True) == []
