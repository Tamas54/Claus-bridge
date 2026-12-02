"""SKILL-KURÁTOR (2026-12-02, Hermes-átvétel 1. hullám) — az átvételi próba (c): a kurátor archivál, a visszaállítás
működik; soha nem töröl; a kitűzött és a zárolt kimarad; futás előtt mentés; az első futás csak magot vet. Hálózat és
modell nincs; a tár memória.
"""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

import pgtar
import skill_kezelo as SK
import skill_kurator as KU
import skilltar as ST

MOST = datetime(2026, 12, 2, 3, 30, tzinfo=UTC)


def _md(n):
    return f"---\nname: {n}\ndescription: Use when testing {n}. Does it.\n---\n1. Step.\n"


@pytest.fixture
def kv(tmp_path, monkeypatch):
    for k in ("SKILL_KURATOR", "SKILL_KURATOR_ELAVULT_NAP", "SKILL_KURATOR_ARCHIVAL_NAP",
              "SKILL_KURATOR_INTERVALLUM_ORA", "SKILL_KURATOR_MENTES_DB"):
        monkeypatch.delenv(k, raising=False)
    return SK.Konyvtar(ST.MemSkilltar(), gyokerek=[("utmutatok", tmp_path / "nincs")])


def _skill(kv, nev, *, napja: float, hasznalt: bool = True, forras: str = "tanulokor"):
    """Egy skill, amelyet `napja` napja használtak utoljára (vagy hoztak létre, ha `hasznalt` hamis)."""
    k = SK.tanulokor() if forras == "tanulokor" else SK.kor(forras=forras, irhat=True)
    with k:
        assert json.loads(kv.skill_manage("create", nev, content=_md(nev)))["success"]
    ido = (MOST - timedelta(days=napja)).isoformat()
    with kv.tar.tranzakcio(ir=True) as t:
        rec = t.allapot(SK.KOMMANDANT, nev)
        rec.update(created_at=ido, first_seen_at=ido)
        if hasznalt:
            rec.update(use_count=3, last_used_at=ido)
        t.allapot_ir(SK.KOMMANDANT, nev, rec)


def _allapot(kv, nev):
    b = kv.keres(nev, archivalt=True)
    return None if b is None else b.rekord.get("state")


def test_a_kurator_archival_elavit_es_a_visszaallitas_mukodik(kv):
    _skill(kv, "friss", napja=2)
    _skill(kv, "langyos", napja=20)
    _skill(kv, "regi", napja=45)
    _skill(kv, "sosem-hasznalt-fiatal", napja=5, hasznalt=False)
    _skill(kv, "kituzott", napja=90)
    _skill(kv, "zarolt", napja=90)
    _skill(kv, "kommandante", napja=90, forras=SK.FORRAS_KOMMANDANT)      # nem kurátor-kezelt
    kv.kituz("kituzott")
    kv.zarol("zarolt")
    kvt = pgtar.MemKv()
    r = KU.futtat(kv, most=MOST, kv=kvt)
    db = r["auto_transitions"]
    assert db["archived"] == 1 and db["marked_stale"] == 1 and db["kimaradt"] == 2
    assert {n: _allapot(kv, n) for n in ("friss", "langyos", "regi", "sosem-hasznalt-fiatal", "kituzott", "zarolt",
                                         "kommandante")} == {
        "friss": "active", "langyos": "stale", "regi": "archived", "sosem-hasznalt-fiatal": "active",
        "kituzott": "active", "zarolt": "active", "kommandante": "active"}
    # SOHA nem töröl: az archivált skill sorai megvannak, a katalógusból kikerült
    assert kv.keres("regi") is None and "SKILL.md" in kv.fajlok(kv.keres("regi", archivalt=True))
    e = kv.naplo(skill="regi")[0]
    assert e["action"] == "archive" and e["actor"] == "curator" and e["evidence"]["allapot"]["elotte"] == "active"
    # a futás előtti mentés megvan, és a napi sor magyar, kijelentő
    assert r["mentes"] and KU.mentesek(kv)[0]["id"] == r["mentes"]
    assert r["sor"].startswith("Kurátor: 1 skillt archivált (30 napja nem használta senki; visszahozható)")
    assert KU.utolso_sor(kvt) == r["sor"]
    # visszaállítás 1: egy skill vissza az archívumból
    assert kv.visszahoz("regi")[0] and _allapot(kv, "regi") == "active"
    # visszaállítás 2: a teljes mentés (a mostani állapot előbb mentődik)
    kv.archival("friss")
    ok, uzenet = KU.visszaallit(r["mentes"], kv)
    assert ok and "visszaállítva" in uzenet
    assert _allapot(kv, "friss") == "active" and _allapot(kv, "regi") == "active" and _allapot(kv, "langyos") == "active"
    assert len(KU.mentesek(kv)) == 2                                     # + a visszaállítás előtti biztonsági mentés


def test_ujra_hasznalt_skill_visszaall_aktivra(kv):
    _skill(kv, "langyos", napja=20)
    KU.futtat(kv, most=MOST, kv=pgtar.MemKv())
    assert _allapot(kv, "langyos") == "stale"
    with SK.kor():
        kv.skill_view("langyos")                                          # a nézés használat
    KU.futtat(kv, most=datetime.now(UTC), kv=pgtar.MemKv())
    assert _allapot(kv, "langyos") == "active"


def test_az_elso_futas_magot_vet_es_az_intervallum_kapcsolo(kv, monkeypatch):
    _skill(kv, "regi", napja=45)
    kvt = pgtar.MemKv()
    assert KU.ejszakai(most=MOST, kv=kvt, konyvtar=kv) == {"kihagyva": "nem esedékes"}
    assert _allapot(kv, "regi") == "active" and "elhalasztva" in KU.load_state(kvt)["last_run_summary"]
    assert KU.ejszakai(most=MOST + timedelta(hours=2), kv=kvt, konyvtar=kv) == {"kihagyva": "nem esedékes"}
    r = KU.ejszakai(most=MOST + timedelta(hours=25), kv=kvt, konyvtar=kv)
    assert r["auto_transitions"]["archived"] == 1 and KU.load_state(kvt)["run_count"] == 1
    monkeypatch.setenv("SKILL_KURATOR", "ki")
    assert KU.ejszakai(most=MOST + timedelta(days=5), kv=kvt, konyvtar=kv) == {"kihagyva": "SKILL_KURATOR=ki"}


def test_arnyek_modban_csak_szamol(kv, monkeypatch):
    _skill(kv, "regi", napja=45)
    kvt = pgtar.MemKv()
    KU.save_state({"last_run_at": (MOST - timedelta(days=2)).isoformat()}, kvt)
    monkeypatch.setenv("SKILL_KURATOR", "arnyek")
    r = KU.ejszakai(most=MOST, kv=kvt, konyvtar=kv)
    assert r["auto_transitions"]["archived"] == 1 and r["summary"].startswith("próba:")
    assert _allapot(kv, "regi") == "active" and KU.mentesek(kv) == []
    assert KU.load_state(kvt)["last_run_at"] == (MOST - timedelta(days=2)).isoformat()


def test_hibas_kuszob_az_alaperteket_kapja(monkeypatch):
    monkeypatch.setenv("SKILL_KURATOR_ARCHIVAL_NAP", "0")
    assert KU.archival_nap() == KU.DEFAULT_ARCHIVE_AFTER_DAYS
    monkeypatch.setenv("SKILL_KURATOR_ELAVULT_NAP", "nem szám")
    assert KU.elavult_nap() == KU.DEFAULT_STALE_AFTER_DAYS


def test_mentesek_szama_korlatos(kv, monkeypatch):
    monkeypatch.setenv("SKILL_KURATOR_MENTES_DB", "2")
    _skill(kv, "a", napja=1)
    for i in range(4):
        KU.mentes(kv, most=MOST + timedelta(seconds=i))
    assert len(KU.mentesek(kv)) == 2


def test_atadas_es_kezi_archival(kv):
    _skill(kv, "kezi", napja=40, forras=SK.FORRAS_KOMMANDANT)
    assert KU.kezi_archival(30, konyvtar=kv, most=MOST) == []           # nem kurátor-kezelt
    kv.zarol("kezi", False)
    ok, uzenet = KU.atad("kezi", konyvtar=kv)
    assert ok and "átadva a kurátornak" in uzenet
    assert KU.kezi_archival(30, proba=True, konyvtar=kv, most=MOST) == ["kommandant/kezi"]
    assert _allapot(kv, "kezi") == "active"
    assert KU.kezi_archival(30, konyvtar=kv, most=MOST) == ["kommandant/kezi"] and _allapot(kv, "kezi") == "archived"
    j = KU.allapot_jelentes(kv, kv=pgtar.MemKv())
    assert j["kezelt"] == 1 and j["allapot"]["archived"] == 1 and j["mod"] == "el"
    assert KU.atad("nincs-ilyen", konyvtar=kv)[0] is False


def test_a_szerver_ejszakai_lepese_hivja_a_kuratort(monkeypatch):
    import server
    hivva = []
    monkeypatch.setattr(KU, "ejszakai", lambda **kw: hivva.append(kw) or {})
    monkeypatch.setattr(server, "_tanulo_hiv", lambda nev: asyncio.sleep(0, result=None))
    asyncio.run(server._tanulo_ejszaka())
    assert hivva == [{}]

    def rossz(**kw):
        raise RuntimeError("tár")
    monkeypatch.setattr(KU, "ejszakai", rossz)
    asyncio.run(server._tanulo_ejszaka())                               # a hibája nem állítja meg a lépést
