"""A Tanú (14, a 11-es prompt 4. pontja): hozzáfűző, hash-láncolt napló — a piac_elteres láncfüggvényein, nem másolatán."""
import os

import pytest

import piac_elteres as pe
import tanu as T


@pytest.fixture
def t():
    return T.Tanu(pe.MemoriaNaplo(), tartos=False)


def test_a_lanc_ep_es_a_masodik_rogzites_nem_ir_felul(t):
    a = t.rogzit("ugy:v1abc", "lepes", "e1", {"szoveg": "levél ment"}, ido=1.0)
    b = t.rogzit("ugy:v1abc", "valasz", "e2", {"szoveg": "válasz jött"}, ido=2.0)
    assert a["elozo_hash"] == pe.NULLA_HASH and b["elozo_hash"] == a["sor_hash"]
    assert t.rogzit("ugy:v1abc", "lepes", "e1", {"szoveg": "MÁS"}, ido=3.0) is None      # egy esemény egyszer
    e = t.ellenoriz("ugy:v1abc")
    assert e["ep"] and e["n"] == 2 and e["targy_n"] == 2 and e["targy_utolso_hash"] == b["sor_hash"]
    assert T.bizonyitek(a) == f"tanu:{a['id']}" and T.bizonyitek(None) == ""


def test_az_atirt_vagy_kihagyott_sor_lebukik(t):
    for i in range(4):
        t.rogzit("ugy:v2", "lepes", f"e{i}", {"n": i}, ido=float(i))
    t.naplo._sorok[1]["payload"]["n"] = 99                     # utólag átírt payload
    e = t.ellenoriz()
    assert not e["ep"] and e["hibas_id"] == 2
    t2 = T.Tanu(pe.MemoriaNaplo(), tartos=False)
    for i in range(3):
        t2.rogzit("ugy:v3", "lepes", f"e{i}", {"n": i}, ido=float(i))
    del t2.naplo._sorok[1]                                     # kihagyott sor
    assert not t2.ellenoriz()["ep"]


def test_a_targy_szerinti_sorok_es_az_ervenytelen_bemenet(t):
    t.rogzit("ugy:egyik", "lepes", "e0", {}, ido=1.0)
    t.rogzit("ugy:masik", "lepes", "e0", {}, ido=1.0)            # más tárgy, ugyanaz a saját kulcs: külön sor
    assert [s["kulcs"] for s in t.sorok("ugy:egyik")] == ["ugy:egyik:e0"]
    with pytest.raises(T.TanuHiba):
        t.rogzit("ugy:egyik", "kitalalt", "e1", {}, ido=1.0)
    with pytest.raises(T.TanuHiba):
        t.rogzit("rossz targy", "lepes", "e1", {}, ido=1.0)


def test_a_tanu_a_piac_elteres_fuggvenyeit_hivja_nem_masolja():
    import inspect
    forras = inspect.getsource(T)
    assert "pe.PgNaplo(" in forras and "pe.MemoriaNaplo(" in forras and "pe.lanc_ellenoriz(" in forras
    assert "hashlib" not in forras and "sha256" not in forras        # a hash-t nem számolja maga
    assert "sqlite" not in forras.lower()


@pytest.mark.skipif(not os.environ.get("TANU_TESZT_DSN"), reason="TANU_TESZT_DSN nincs (eldobható PG)")
def test_postgresben_csak_hozzafuzes_es_a_lanc_ep():
    import psycopg
    dsn = os.environ["TANU_TESZT_DSN"]
    n = pe.PgNaplo(dsn, tabla=T.TABLA, zar=T.ZAR, sema=pe.sema_sql(T.TABLA, megjegyzes="a Tanú sora nem írható felül"))
    t = T.Tanu(n, tartos=True)
    a = t.rogzit("ugy:pg1", "lepes", "e0", {"szoveg": "ment"}, ido=1.0)
    assert t.rogzit("ugy:pg1", "lepes", "e0", {"szoveg": "más"}, ido=1.0) is None
    t.rogzit("ugy:pg1", "valasz", "e1", {"szoveg": "jött"}, ido=2.0)
    assert t.ellenoriz("ugy:pg1")["ep"]
    with psycopg.connect(dsn) as k, pytest.raises(psycopg.errors.RaiseException):
        k.execute(f"UPDATE {T.TABLA} SET payload = '{{}}'::jsonb WHERE id = %s", [a["id"]])
    # a piac-eltérés naplója változatlanul a régi táblában (a paraméterezés nem mozdította el)
    assert pe.PgNaplo(dsn).tabla == "piac_elteres_naplo" and "piac_elteres_csak_hozzafuzes" in pe.SEMA
