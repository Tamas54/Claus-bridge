"""FABER ÁTVÉTELI HATÁRIDŐ (2026-12-04, Faber #26) — a Coordinator magától szól, ha a Faber nem veszi át a kérést.

A panasz (Bridge #3467, 12-02 19:44): „@coordinator Valamiért nem jut el az üzenet a Fabernek?” — a késést a Kommandant
vette észre, nem a rendszer. A #23 óta a relé állapota mért (elküldve / átvéve / feldolgozva); itt a harmadik kérés:
ha a Faber egy megadott időn belül nem veszi át, a Coordinator ezt egyszer, magától jelzi, a mért életjelekkel, és nem
állít kézbesítést. A 6 órás határon a mérten sorban álló kérés nem „nem sikerült”, és nincs újraküldés (kettőzne).
Hálózat, éles DB és éles kulcs nélkül (kitalált adat, a test_coordinator ügy-környezetében).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

import coordinator as C
import faber_kezbesites as KZ
import pgtar
from feldwebel import responder
from tests.test_coordinator import KIVANSAG_13, KOMMANDANT_13, _ts, _ugyek, ugy  # noqa: F401 — az `ugy` fixture


@pytest.fixture(autouse=True)
def _posta(monkeypatch):
    """A gépi Faber lekérdezés-jegyzése saját memória-tárban (a közös `pgtar._MEM_KV`-ba nem ír)."""
    tar = pgtar.MemKv()
    monkeypatch.setattr(KZ.pgtar, "kv", lambda: tar)
    monkeypatch.delenv("COORDINATOR_FABER_ATVETEL_PERC", raising=False)
    KZ._fojtas_nullaz()
    yield tar
    KZ._fojtas_nullaz()


def _run(c):
    return asyncio.run(c)


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


async def _kivansag(u) -> tuple[int, int]:
    """A Leutnant a Fabernek adja a Kommandant kérését → ügy nyílik. → (ügy-azonosító, relé)."""
    kor = {"chat_id": "42", "text": KOMMANDANT_13, "szerep": "leutnant"}
    r = json.loads(await responder._execute_tool_nyers("faber", {"tipus": "kivansag", "szoveg": KIVANSAG_13,
                                                                 "repo": "bridge"}, u.ctx, kor=kor))
    await C.var_hatter()
    # a nyugta nem állít kézbesítést: sorba állt, az átvételt a Coordinator méri
    assert "Sorba állítva" in r["uzenet"] and "nem átvétel" in r["uzenet"] and "Továbbítva" not in r["uzenet"]
    assert r["kezbesites"]["allapot"] == "elkuldve"
    return _ugyek(u)[0].id, int(r["relay"])


def _resztvevo(u, fid: int) -> dict:
    return next(p for p in u.tar.olvas(fid).resztvevok if p.get("fajta") == "faber")


# ══ 1. A HATÁRIDŐ: előtte csend, utána egy jelzés, mért adattal ════════════════════════════════════════════════

def test_hatarido_utan_egyszer_szol_a_mert_allapottal_atvetelkor_nem_csorog(ugy, _posta):
    KZ.jegyez([], most=_utc(ugy.ora[0] - 12 * 60), tar=_posta)        # a gépi Faber 12 perccel a relé előtt kérdezett

    async def fo():
        fid, rid = await _kivansag(ugy)
        assert _resztvevo(ugy, fid)["kezbesites"] == "elkuldve"
        ugy.ora[0] += 10 * 60                                          # 10 perc: a határidőn belül — csend
        await C.ellenoriz(fid)
        assert ugy.kuldott == []
        ugy.ora[0] += 6 * 60                                           # 16 perc: a határidő után — egy jelzés
        await C.ellenoriz(fid)
        ugy.ora[0] += 5 * 60                                           # a következő követés nem ismétel
        await C.ellenoriz(fid)
        return fid, rid
    fid, rid = _run(fo())
    assert len(ugy.kuldott) == 1, ugy.kuldott
    u = ugy.kuldott[0]
    assert u.startswith(f"🧭 <b>COORDINATOR</b> · #F{fid}")
    assert "16 perce sorban áll" in u and f"relé #{rid}" in u and "a határidő 15 perc" in u
    assert "A gépi Faber 28 perc óta nem kérdezte a Bridge-et" in u          # mért: 12 + 16 perc, nem találgatás
    assert "A felhős Faberről nincs életjel." in u and "Most egyik helyen sem mértem élő Fabert." in u
    assert "Újra nem küldöm" in u and "Claude Code" not in u and "ki van kapcsolva" not in u
    assert "visszaigazol" not in u and "eljutott" not in u
    p = _resztvevo(ugy, fid)
    assert p["allapot"] == C.FUT and p["atvetel_jelzes"]["kuldendo"] is False and p["atvetel_jelzes"]["perc"] == 16
    f = ugy.tar.olvas(fid)
    assert any("jelezve a Kommandantnak" in str(x) for x in f.lepesek)

    # a gépi Faber visszatér, átveszi: az ügy történetébe kerül, a Kommandant nem kap újabb üzenetet
    KZ.jegyez([{"id": rid, "recipient": "faber"}], most=_utc(ugy.ora[0] + 30), tar=_posta)
    ugy.ora[0] += 60
    _run(C.ellenoriz(fid))
    p = _resztvevo(ugy, fid)
    assert p["kezbesites"] == "atveve" and C.allapot_nev(p) == "a Faber átvette, kérelem még nincs"
    assert any("a Faber átvette" in str(x) for x in ugy.tar.olvas(fid).lepesek)
    assert len(ugy.kuldott) == 1


def test_a_hataridon_belul_atvett_rele_nem_jelez(ugy, _posta):
    async def fo():
        fid, rid = await _kivansag(ugy)
        KZ.jegyez([{"id": rid, "recipient": "faber"}], most=_utc(ugy.ora[0] + 10), tar=_posta)
        ugy.ora[0] += 40 * 60
        await C.ellenoriz(fid)
        return fid
    fid = _run(fo())
    assert ugy.kuldott == [] and "atvetel_jelzes" not in _resztvevo(ugy, fid)


# ══ 2. A 6 ÓRÁS HATÁR: a mérten sorban álló kérés nem „nem sikerült”, és nincs újraküldés ══════════════════════

def test_hat_ora_utan_a_merten_sorban_allo_kerest_nem_kuldi_ujra(ugy, _posta):
    KZ.jegyez([], most=_utc(ugy.ora[0] - 60), tar=_posta)

    async def fo():
        fid, rid = await _kivansag(ugy)
        ugy.ora[0] += 20 * 60
        await C.ellenoriz(fid)                                         # a határidő-jelzés
        ugy.ora[0] += C.FABER_FELVETEL_S
        await C.ellenoriz(fid)
        await C.var_hatter()
        return fid
    fid = _run(fo())
    p = _resztvevo(ugy, fid)
    assert p["allapot"] == C.FUT and p["kezbesites"] == "elkuldve"     # sorban áll — mért tény, nem „nem sikerült”
    assert ugy.faber_ujra == []                                        # nincs második relé: a Faber nem dolgozik kétszer
    assert len(ugy.kuldott) == 1 and ugy.tar.olvas(fid).allapot == "dolgozik"


def test_hat_ora_utan_az_atvett_de_megvalaszolatlan_kivansag_marad_nem_sikerult(get_db, _posta, monkeypatch):
    """A #23 viselkedése változatlan: amit a Faber átvett, de 6 óra alatt sem lett belőle kérelem, az „nem sikerült”."""
    from tests.test_faber_kezbesites import _rele
    rid = _rele(get_db, "kivansag", "A Bridge kabinja mutassa a Faber életjelét.")
    t0 = _ts(2026, 12, 2, 19, 44)
    KZ.jegyez([{"id": rid, "recipient": "faber"}], most=_utc(t0 + 10), tar=_posta)
    monkeypatch.setattr(C, "_most", lambda: t0 + C.FABER_FELVETEL_S + 60)
    p = {"fajta": "faber", "nev": "Faber", "allapot": C.FUT, "ido": t0, "ref": {"relay": rid, "repo": "bridge"}}
    C._frissit_faber(p, get_db, set())
    assert p["allapot"] == C.HIBA and "átvéve" in p["eredmeny"] and "atvetel_jelzes" not in p


# ══ 3. CSENDES ÓRA, KAPCSOLÓ ═══════════════════════════════════════════════════════════════════════════════════

def test_csendes_oraban_var_a_vegen_megy_ha_meg_sorban_all(ugy, _posta):
    ugy.ora[0] = _ts(2026, 12, 1, 3, 0)
    KZ.jegyez([], most=_utc(ugy.ora[0] - 60), tar=_posta)

    async def fo():
        fid, _ = await _kivansag(ugy)
        ugy.ora[0] = _ts(2026, 12, 1, 3, 30)
        await C.ellenoriz(fid)
        assert ugy.kuldott == []                                       # 03:30 — csend
        ugy.ora[0] = _ts(2026, 12, 1, 6, 1)
        await C.ellenoriz(fid)
        return fid
    _run(fo())
    assert len(ugy.kuldott) == 1 and "181 perce sorban áll" in ugy.kuldott[0]


def test_kikapcsolva_nem_szol(ugy, _posta, monkeypatch):
    monkeypatch.setenv("COORDINATOR_FABER_ATVETEL_PERC", "0")

    async def fo():
        fid, _ = await _kivansag(ugy)
        ugy.ora[0] += 60 * 60
        await C.ellenoriz(fid)
    _run(fo())
    assert ugy.kuldott == []


def test_a_hatarido_kapcsoloja(monkeypatch):
    monkeypatch.delenv("COORDINATOR_FABER_ATVETEL_PERC", raising=False)
    assert C.faber_atvetel_s() == 15 * 60
    for v, s in (("30", 1800), ("2,5", 150), ("0", None), ("ki", None), ("-5", None), ("nem szám", 15 * 60)):
        monkeypatch.setenv("COORDINATOR_FABER_ATVETEL_PERC", v)
        assert C.faber_atvetel_s() == s, v


def test_meres_nelkul_kimondja_hogy_nincs_mert_adat(ugy):
    """A Bridge még egy lekérdezést sem jegyzett: a jelzés nem állít átvételt és kiesést sem — kimondja a hiányt."""
    async def fo():
        fid, _ = await _kivansag(ugy)
        ugy.ora[0] += 16 * 60
        await C.ellenoriz(fid)
    _run(fo())
    assert len(ugy.kuldott) == 1
    u = ugy.kuldott[0]
    assert "nincs mért átvétel és nincs válasz" in u and "A gépi Faber lekérdezéséről nincs mért adat" in u
