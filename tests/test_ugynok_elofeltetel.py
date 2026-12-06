"""12-06: a feladat-ügynök ütemezett futásának előfeltétele (új levél, modell nélkül) és olcsó előszűrője (Haiku,
csendben) — a „Fontos levelek figyelője” óránként Sonnettel futott, napi ~1,4 $; a minőség nem változhat."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import feladat_ugynok as F
from tests.test_feladat_ugynok import _TOVABBI_DDL, _letrehoz, _sor


@pytest.fixture
def db(get_db):
    c = get_db()
    c.executescript(_TOVABBI_DDL)
    c.commit()
    c.close()
    return get_db


@pytest.fixture(autouse=True)
def _tiszta():
    elozo = dict(F._DEPS)
    yield
    F._DEPS.clear()
    F._DEPS.update(elozo)


def _modosit(get_db, rid, **v):
    c = get_db()
    try:
        out = F.modosit(c, _sor(get_db, rid), v)
        c.commit()
        return out
    finally:
        c.close()


def _utolso(get_db, rid, mikor: datetime):
    c = get_db()
    try:
        m = F._meta(_sor(get_db, rid))
        m["utolso"] = {"ido": mikor.isoformat(), "allapot": "kesz", "jelzes": False, "modell": "claude-sonnet-5-5"}
        F._meta_ir(c, rid, m)
        c.commit()
    finally:
        c.close()


@pytest.fixture
def figyelo(db):
    rid = _letrehoz(db, nev="Levelek", feladat="Nézd át az új leveleket, és szólj, ha valami fontos.",
                    utemezes="0 7-22 * * *")
    out = _modosit(db, rid, elofeltetel="uj_level", elotszuro="haiku")
    assert out.get("ok") and any("előfeltétel" in x for x in out["valtozott"]) and any("előszűrő" in x
                                                                                       for x in out["valtozott"])
    _utolso(db, rid, datetime.now(timezone.utc) - timedelta(hours=1))
    return rid


def _hamis_egy(monkeypatch, eredmenyek):
    hivasok = []

    async def _egy(rid, *, trigger="kezi", get_db, modell_felulir=None, csendes=False, **kw):
        hivasok.append({"modell": modell_felulir, "csendes": csendes, "trigger": trigger})
        if kw.get("bemenet"):
            hivasok[-1]["bemenet"] = kw["bemenet"]
        return eredmenyek.pop(0)
    monkeypatch.setattr(F, "_futas_egy", _egy)
    return hivasok


def test_nincs_uj_level_modell_nelkul_kimarad(db, figyelo, monkeypatch):
    kert = []
    F._DEPS["uj_level_szam"] = lambda ota: kert.append(ota) or 0
    hivasok = _hamis_egy(monkeypatch, [])
    e = asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert e["allapot"] == "kihagyva" and e["koltes_usd"] == 0 and hivasok == []
    # az ellenőrzés az előző futás ELŐTTI 15 perctől számol (a futás közben jött levél se csússzon ki)
    assert kert and kert[0] < datetime.now(timezone.utc).timestamp() - 3600
    assert F.nezet(_sor(db, figyelo))["utolso_ellenorzes"]


def test_van_level_eloszuro_szerint_nincs_mit_jelezni_kesz(db, figyelo, monkeypatch):
    F._DEPS["uj_level_szam"] = lambda ota: 1
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz", "jelzes": False, "koltes_usd": 0.02}])
    e = asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert e["jelzes"] is False and hivasok == [{"modell": "haiku", "csendes": True, "trigger": "cron"}]


def test_eloszuro_jelzendot_talal_a_sajat_modell_jelent(db, figyelo, monkeypatch):
    F._DEPS["uj_level_szam"] = lambda ota: 1
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz", "jelzes": True, "koltes_usd": 0.02},
                                       {"allapot": "kesz", "jelzes": True, "koltes_usd": 0.11}])
    e = asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert [h["modell"] for h in hivasok] == ["haiku", None] and hivasok[1]["csendes"] is False
    assert e["koltes_usd"] == 0.11
    assert "bemenet" not in hivasok[0]


def test_bukott_eloszuro_utan_is_a_sajat_modell_fut(db, figyelo, monkeypatch):
    F._DEPS["uj_level_szam"] = lambda ota: None            # nem mérhető → a futás megy
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "hiba", "jelzes": False}, {"allapot": "kesz", "jelzes": False}])
    asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert [h["modell"] for h in hivasok] == ["haiku", None]


def test_kezi_futas_es_mindig_ertesites_valtozatlan(db, figyelo, monkeypatch):
    F._DEPS["uj_level_szam"] = lambda ota: 0
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz"}])
    asyncio.run(F.futas(figyelo, trigger="kezi", get_db=db))
    assert hivasok == [{"modell": None, "csendes": False, "trigger": "kezi"}]
    _modosit(db, figyelo, elofeltetel="", ertesites="mindig")
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz"}])
    asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert hivasok == [{"modell": None, "csendes": False, "trigger": "cron"}]      # „mindig”-nél nincs előszűrő


def test_rossz_ertek_nem_megy_be(db, figyelo):
    out = _modosit(db, figyelo, elofeltetel="valami", elotszuro="gpt")
    assert "error" in out                                   # nincs mit módosítani: a rossz érték kimarad
    assert F.nezet(_sor(db, figyelo))["elofeltetel"] == "uj_level"


def test_hat_ora_csend_utan_uj_level_nelkul_is_fut(db, figyelo, monkeypatch):
    """12-06, a Kommandant: „nem baj, ha szól, ha valamit elfelejtek” — az emlékeztető ne némuljon el új levél híján."""
    _utolso(db, figyelo, datetime.now(timezone.utc) - timedelta(hours=7))
    F._DEPS["uj_level_szam"] = lambda ota: 0
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz", "jelzes": False}])
    e = asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert e["allapot"] == "kesz" and [h["modell"] for h in hivasok] == ["haiku"]   # fut, az előszűrővel


def test_a_csendes_eloszuro_futas_nem_elozmeny(db, figyelo):
    """12-06 13:00: a Haiku csendben „jelzés: igen”-t írt; a Sonnet az előzményben ezt látta, és „ma már jeleztem”-mel
    hallgatott — a Kommandant semmit nem kapott."""
    c = db()
    try:
        F.naplo(c, figyelo, F.TARGY_FUTAS, {"esemeny": "futas", "allapot": "kesz", "jelzes": True,
                                            "osszegzes": "Az Anthropic API-kulcs ma lejár.", "elotszuro_kor": True})
        F.naplo(c, figyelo, F.TARGY_FUTAS, {"esemeny": "futas", "allapot": "kesz", "jelzes": False,
                                            "osszegzes": "Nincs új levél."})
        c.commit()
        elozo = F.korabbi_futasok(c, figyelo)
    finally:
        c.close()
    assert [f["osszegzes"] for f in elozo] == ["Nincs új levél."]


def test_a_sajat_modell_megkapja_amit_az_eloszuro_talalt(db, figyelo, monkeypatch):
    """12-06: ne fésülje át újra az egészet, és biztosan jelentse, amit a Haiku talált."""
    F._DEPS["uj_level_szam"] = lambda ota: 1
    hivasok = _hamis_egy(monkeypatch, [{"allapot": "kesz", "jelzes": True, "osszegzes": "A Google Cloud fizetési "
                                         "figyelmeztetése még nyitott."},
                                       {"allapot": "kesz", "jelzes": True}])
    asyncio.run(F.futas(figyelo, trigger="cron", get_db=db))
    assert "A Google Cloud fizetési figyelmeztetése még nyitott." in hivasok[1]["bemenet"]
    assert "még NEM kapta meg" in hivasok[1]["bemenet"]
