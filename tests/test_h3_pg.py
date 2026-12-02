"""A 3. hullám Postgres-tárai ÉLŐ (eldobható) adatbázison — DSN nélkül kimarad.

`KEZDEMENYEZES_TESZT_DSN=postgresql://…` (eldobható konténer): a javaslat-, incidens-, futásnapló-, jegyzettömb-,
figyelő- és cron-rend-tár ugyanazt a viselkedést adja, mint a memória-pár (dedup-latch, plafon, nyugtázás, kimaradt ×N,
plafonos jegyzettömb, a léptetés túléli a folyamat újraindulását).
"""
from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

DSN = os.environ.get("KEZDEMENYEZES_TESZT_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="KEZDEMENYEZES_TESZT_DSN nincs (eldobható PG)")

T0 = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)
MERES = {"cel": "c", "adat": "3 levél", "netto": "10 perc/hét", "etalon": "kézzel"}


@pytest.fixture
def tiszta_pg():
    import psycopg
    with psycopg.connect(DSN, autocommit=True) as k:
        for t in ("javaslat", "cron_incidens", "cron_futas", "cron_jegyzettomb", "cron_figyelo", "cron_beallitas",
                  "cron_utem"):
            k.execute(f"DROP TABLE IF EXISTS {t}")
    import pgtar
    pgtar._SEMA_KESZ.clear()
    yield
    import cron_rend
    import figyelo
    import incidens
    import javaslat
    import jegyzettomb
    for m in (cron_rend, figyelo, incidens, javaslat, jegyzettomb):
        m._alaphelyzet()


def test_javaslat_pg(tiszta_pg):
    import javaslat as J
    J._teszt_tar(J.PgTar(DSN))
    terv = {"tipus": "ugynok", "meres": MERES}
    a = J.javaslat_felvesz(forras="katalogus", cim="A", leiras="d", terv=terv, dedup_kulcs="a")
    assert a and a["szam"] >= 1
    assert J.javaslat_felvesz(forras="katalogus", cim="A", leiras="d", terv=terv, dedup_kulcs="a") is None
    for i in range(J.MAX_FUGGO - 1):
        assert J.javaslat_felvesz(forras="katalogus", cim=f"x{i}", leiras="d", terv=terv, dedup_kulcs=f"x{i}")
    assert J.javaslat_felvesz(forras="katalogus", cim="tul", leiras="d", terv=terv, dedup_kulcs="tul") is None
    assert J.elvet(a["id"]) and J.keres(a["id"])["allapot"] == "elvetve"
    assert J.javaslat_felvesz(forras="katalogus", cim="A", leiras="d", terv=terv, dedup_kulcs="a") is None
    J.elfogado_beallit("ugynok", lambda r, ki: {"ok": True, "uzenet": "kész", "recept": "ugynok_x"})
    assert J.elfogad(f"#J{J.fuggok()[0]['szam']}")["ok"]
    assert J.elfogadottak_torlese() == 1


def test_incidens_es_futasnaplo_pg(tiszta_pg):
    import incidens as I
    I._teszt_tar(I.PgTar(DSN))
    assert I.riasszon("f", "HTTP 500 after 3s", most=T0)
    iid = I.nyitottak()[0]["id"]
    assert I.nyugtaz(iid)
    assert not I.riasszon("f", "HTTP 500 after 9s", most=T0 + timedelta(hours=1))
    assert I.lista("lezarva")[0]["darab"] == 2
    I.kimaradt("f", 4, elso=T0, reszlet="teszt", most=T0)
    assert I.futas_szoveg(I.futasok("f")[0]).startswith("kimaradt ×4")


def test_jegyzettomb_es_figyelo_pg(tiszta_pg):
    import figyelo as FI
    import jegyzettomb as JT
    JT._teszt_tar(JT.PgTar(DSN))
    JT.beir("f", "kurzor", "42")
    assert JT.olvas("f", "kurzor") == "42" and "kurzor: 42" in JT.szakasz("f")
    with pytest.raises(ValueError):
        JT.beir("f", "nagy", "x" * (JT.MAX_ERTEK_BAJT + 1))
    FI._teszt_tar(FI.PgTar(DSN))
    nev = f"pg_{uuid.uuid4().hex[:6]}"

    @FI.forras(nev)
    def _f(b):
        return "ugyanaz"
    e1 = asyncio.run(FI.ellenoriz("f", {"figyelo_szkript": nev}))
    e2 = asyncio.run(FI.ellenoriz("f", {"figyelo_szkript": nev}))
    assert e1.valtozott and e1.elso and e2.ok and not e2.valtozott


def test_cron_rend_pg_ujrainditas_utan(tiszta_pg, monkeypatch):
    import cron_rend as CR
    import incidens as I
    monkeypatch.setenv("CRON_REND", "be")
    I._teszt_tar(I.PgTar(DSN))
    CR._teszt_tar(CR.PgTar(DSN))
    CR.beallit_feladat("ugynok_pg", idozona="Europe/Budapest", pot_perc=30)
    sor = {"name": "ugynok_pg", "cron_schedule": "0 * * * *", "cron_last_run": None}
    assert CR.dontes(sor, T0)
    asyncio.run(CR.elotte(sor, most=T0))
    CR._ujraindulas()                                   # új folyamat: az ütem a Postgresből jön vissza
    assert not CR.dontes(sor, T0 + timedelta(minutes=10))
    assert CR.beallitas("ugynok_pg")["pot_perc"] == 30
