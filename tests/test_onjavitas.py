"""ÖNJAVÍTÁS (onjavitas.py) + a selfdiag „EGÉSZSÉGES” ítélete.

1. Kódhiba → Faber-kérelem a `bridge` műhelynek, a leletből írt kívánsággal; emberi teendő → egy Telegram-mondat.
2. Ugyanarra a leletre 24 órán belül nem szól újra (a jelzés a shared_memory-ben, újraindulás után is).
3. Az egészséges és az átmeneti szerv nem vált ki semmit.
4. A selfdiag tünet nélkül EGÉSZSÉGES-t mond, tünettel ÁTMENETI-t.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

import onjavitas as O
import selfdiag
from server import memoria_ir


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def get_db(tmp_path):
    p = tmp_path / "o.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE shared_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, value TEXT NOT "
              "NULL, category TEXT DEFAULT 'general', tags TEXT DEFAULT '', updated_by TEXT NOT NULL, created_at TEXT "
              "NOT NULL, updated_at TEXT NOT NULL)")
    c.execute("CREATE UNIQUE INDEX idx_k ON shared_memory(key)")
    c.commit()
    c.close()
    return lambda: sqlite3.connect(p)


def _diag(**komponensek):
    return {"components": komponensek}


SEARX_BUKOTT = {"verdict": "persistent", "summary": "TARTÓS: a(z) `searxng` MOST IS hibás — 1/1 próba bukott.",
                "evidence": [{"probe": "json_api", "ok": False, "detail": "HTTP 403: Forbidden"}]}
GOOGLE_BUKOTT = {"verdict": "persistent", "summary": "TARTÓS: a(z) `google` MOST IS hibás",
                 "evidence": [{"probe": "gmail", "ok": False, "detail": "invalid_grant — a refresh token VISSZAVONVA"}]}


def _hivasok():
    faber, tg = [], []

    def faber_kerelem(k):
        faber.append(k)
        return 1

    async def telegram(s):
        tg.append(s)
    return faber, tg, faber_kerelem, telegram


def test_kodhiba_fabernek_emberi_teendo_telegramra(get_db):
    faber, tg, fk, t = _hivasok()
    out = _run(O.kor(_diag(searxng=SEARX_BUKOTT, google=GOOGLE_BUKOTT,
                           echolot={"verdict": "healthy", "summary": "EGÉSZSÉGES"},
                           siliconflow={"verdict": "transient", "summary": "ÁTMENETI"}),
                     get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir, most=1000.0))
    assert out == {"faber": ["searxng"], "ember": ["google"], "kihagyva": [], "mulo": [], "csatlakozott": []}
    assert len(faber) == 1 and "`searxng`" in faber[0] and "HTTP 403" in faber[0] and "próbát" in faber[0]
    assert any("Gmail és a Naptár" in x and "Publish app" in x for x in tg)
    assert any("átadtam a Fabernek" in x for x in tg)


def test_24_oran_belul_nem_ismetel_utana_igen(get_db):
    faber, tg, fk, t = _hivasok()
    d = _diag(searxng=SEARX_BUKOTT)
    _run(O.kor(d, get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir, most=1000.0))
    out = _run(O.kor(d, get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir, most=1000.0 + 3600))
    assert out["kihagyva"] == ["searxng"] and len(faber) == 1
    out = _run(O.kor(d, get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir, most=1000.0 + O.ISMETLES_TILTAS_S + 1))
    assert out["faber"] == ["searxng"] and len(faber) == 2


def test_sikertelen_faber_kerelem_nem_jegyzodik_meg(get_db):
    tg = []

    async def telegram(s):
        tg.append(s)
    out = _run(O.kor(_diag(searxng=SEARX_BUKOTT), get_db=get_db, faber_kerelem=lambda k: None, telegram=telegram,
                     memoria_ir=memoria_ir, most=1000.0))
    assert out["faber"] == [] and tg == []
    assert not O._mar_jelezve(get_db, "searxng_kod", 1001.0)       # a következő kör újra próbálja


def test_siliconflow_402_emberi():
    tipus, szoveg = O.osztalyoz("siliconflow", {"verdict": "persistent", "evidence": [
        {"probe": "kimi", "ok": False, "detail": "payment: Sorry, your account balance is insufficient"}]})
    assert tipus == "ember" and "tölts fel" in szoveg


def test_selfdiag_egeszseges_tunet_nelkul_atmeneti_tunettel():
    selfdiag.clear_probes()
    try:
        selfdiag.register_probe("proba", "a", lambda: selfdiag.ProbeResult("a", True, "ok"))
        assert selfdiag.diagnose("proba").verdict == selfdiag.Verdict.HEALTHY
        assert selfdiag.diagnose("proba").summary.startswith("EGÉSZSÉGES")
        assert selfdiag.diagnose("proba", "timeout").verdict == selfdiag.Verdict.TRANSIENT
        osszes = selfdiag.diagnose_all()
        assert "1 zöld" in osszes["summary"]
    finally:
        selfdiag.clear_probes()


def test_a_cron_az_onjavito_kort_hivja():
    forras = open("server.py", encoding="utf-8").read()
    assert "await onjavitas.kor(_diag, get_db=get_db, memoria_ir=memoria_ir" in forras and "_faber_kerelem_onjavitasbol" in forras
    assert 'selfdiag.register_probe("searxng", "json_api", _probe_searxng)' in forras
    assert 'selfdiag.register_probe("brave_mcp", "endpoint", _probe_brave_mcp)' in forras



def test_atmeneti_szolgaltatoi_idotullepes_nem_faber_kerelem(get_db):
    faber, tg, fk, t = _hivasok()
    lelet = {"verdict": "degraded", "summary": "RÉSZLEGES: a(z) `siliconflow` egy része él (7 zöld, 1 bukott)",
             "evidence": [{"probe": "dsflash", "ok": False, "detail": "transport: ReadTimeout: The read operation timed out"},
                          {"probe": "kimi", "ok": True, "detail": "200"}]}
    out = _run(O.kor(_diag(siliconflow=lelet), get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir,
                     most=1000.0))
    assert out["kihagyva"] == ["siliconflow"] and faber == [] and tg == []
    # a TARTÓS (minden próba bukott) szállítási hiba viszont kódot/konfigot jelezhet → mehet a Fabernek
    lelet2 = dict(lelet, verdict="persistent")
    assert not O.atmeneti_kulso(lelet2)


# ── Faber #18 (12-01): a csak hálózati leletet a kör újraméri, mielőtt szólna ─────────────────────────────────────────
ECHOLOT_HALOZATI = {
    "verdict": "persistent",
    "summary": "TARTÓS: a(z) `echolot` MOST IS hibás — 1/1 próba bukott. Első ok: transport: 2/2 kísérlet bukott — "
               "ConnectTimeout (a TLS-kézfogás akadt el, a TCP felépült): _ssl.c:1018: The handshake operation timed out",
    "evidence": [{"probe": "api", "ok": False,
                  "detail": "transport: 2/2 kísérlet bukott — ConnectTimeout (a TLS-kézfogás akadt el, a TCP felépült): "
                            "_ssl.c:1018: The handshake operation timed out"}]}
ECHOLOT_ZOLD = {"verdict": "healthy", "summary": "EGÉSZSÉGES: a(z) `echolot` minden mérhető próbája zöld (1/1).",
                "evidence": [{"probe": "api", "ok": True, "detail": "HTTP 200"}]}
ECHOLOT_502 = {"verdict": "persistent", "summary": "TARTÓS: a(z) `echolot` MOST IS hibás — 1/1 próba bukott.",
               "evidence": [{"probe": "api", "ok": False, "detail": "HTTP 502"}]}


def _ujramero(*valaszok):
    """Kitalált újramérő: sorban adja a leleteket (az utolsót ismétli), és jegyzi a hívásokat és a szüneteket."""
    hivasok, szunetek = [], []

    async def ujramer(komp):
        hivasok.append(komp)
        v = valaszok[min(len(hivasok) - 1, len(valaszok) - 1)]
        if isinstance(v, Exception):
            raise v
        return v

    async def alszik(s):
        szunetek.append(s)
    return hivasok, szunetek, ujramer, alszik


def test_halozati_lelet_csak_a_transport_bukas():
    assert O.halozati_lelet(ECHOLOT_HALOZATI)
    assert not O.halozati_lelet(SEARX_BUKOTT)                       # HTTP 403: a szerv válaszolt
    assert not O.halozati_lelet(ECHOLOT_ZOLD)
    vegyes = dict(ECHOLOT_HALOZATI, evidence=[*ECHOLOT_HALOZATI["evidence"],
                                              {"probe": "mcp", "ok": False, "detail": "HTTP 500"}])
    assert not O.halozati_lelet(vegyes)


def test_halozati_botlas_ujramerve_zold_nem_faber_kerelem(get_db):
    """A #18 esete: 2/2 kézfogás-időtúllépés, 3 perc múlva zöld → se Faber-kérelem, se Telegram, se jelölés."""
    faber, tg, fk, t = _hivasok()
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_ZOLD)
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out == {"faber": [], "ember": [], "kihagyva": ["echolot"], "mulo": [], "csatlakozott": []}
    assert faber == [] and tg == []
    assert hivasok == ["echolot"] and szunetek == [O.UJRAMERES_S[0]]   # az első zöld után nem mér tovább
    assert not O._mar_jelezve(get_db, "echolot_kod", 1001.0)          # a következő kör újra mérhet és szólhat


def test_tartos_halozati_hiba_az_ujramerések_utan_fabernek(get_db):
    """Ha minden újraméréskor is hálózati hiba (a 10-18-i IP-tiltás mintája), a kérelem kimegy, az időtartammal."""
    faber, tg, fk, t = _hivasok()
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_HALOZATI)
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, szunetek=(180.0, 600.0), alszik=alszik))
    assert out["faber"] == ["echolot"] and len(faber) == 1
    assert szunetek == [180.0, 600.0] and hivasok == ["echolot", "echolot"]
    assert "Tartós HÁLÓZATI hiba" in faber[0] and "3 és 13 perccel" in faber[0]
    assert "handshake operation timed out" in faber[0] and "próbát" in faber[0]
    assert any("átadtam a Fabernek" in x for x in tg)
    assert O._mar_jelezve(get_db, "echolot_kod", 1001.0)


def test_http_hiba_nem_varakozik_ujramerere(get_db):
    """A szerv rossz válasza (HTTP 403) nem hálózati botlás: azonnal megy, újramérés és szünet nélkül."""
    faber, tg, fk, t = _hivasok()
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_ZOLD)
    out = _run(O.kor(_diag(searxng=SEARX_BUKOTT), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["searxng"] and hivasok == [] and szunetek == []
    assert "Tartós HÁLÓZATI" not in faber[0]


def test_ujrameres_mas_hibat_mutat_a_friss_lelet_megy(get_db):
    """Ha a szerv újraméréskor már válaszol, de rosszat (HTTP 502), nem mér tovább, és a friss lelet megy a Fabernek."""
    faber, tg, fk, t = _hivasok()
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_502)
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["echolot"] and hivasok == ["echolot"] and len(szunetek) == 1
    assert "HTTP 502" in faber[0] and "Tartós HÁLÓZATI" not in faber[0]


def test_mar_jelzett_szervet_nem_meri_ujra(get_db):
    faber, tg, fk, t = _hivasok()
    _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir,
               most=1000.0))                                        # újramérő nélkül: a régi út, azonnal szól
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_HALOZATI)
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0 + 3600, ujramer=ujramer, alszik=alszik))
    assert out["kihagyva"] == ["echolot"] and hivasok == [] and szunetek == [] and len(faber) == 1


def test_az_ujramero_sajat_hibaja_nem_bizonyitek(get_db):
    """Ha az újramérés maga hasal el, a régi lelet marad: nem nyeli el a jelzést, és nem is talál ki időtartamot."""
    faber, tg, fk, t = _hivasok()
    hivasok, szunetek, ujramer, alszik = _ujramero(RuntimeError("szál-hiba"))
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["echolot"] and len(szunetek) == len(O.UJRAMERES_S)
    assert "Tartós HÁLÓZATI" not in faber[0]


def test_valodi_probaszoveg_a_selfdiagon_at(get_db):
    """A lánc a valódi szövegekkel: a server `_proba_bukott`-ja (a próba bukása) → selfdiag-ítélet → az újramérés a
    server `_onjavito_ujrameres`-én át (szálban, a selfdiag-regiszterből) → zöld → nincs kérelem."""
    import server
    allapot = {"el": False}

    def proba():
        if allapot["el"]:
            return selfdiag.ProbeResult("api", True, "HTTP 200")
        return server._proba_bukott("api", ["ConnectTimeout (a TLS-kézfogás akadt el, a TCP felépült): _ssl.c:1018: "
                                            "The handshake operation timed out"] * 2)

    komp = "echolot_teszt_18"
    selfdiag.register_probe(komp, "api", proba)
    try:
        elso = selfdiag.diagnose(komp).as_dict()
        assert elso["verdict"] == "persistent" and O.halozati_lelet(elso)
        allapot["el"] = True
        faber, tg, fk, t = _hivasok()

        async def alszik(_s):
            return None
        out = _run(O.kor(_diag(**{komp: elso}), get_db=get_db, faber_kerelem=fk, telegram=t, memoria_ir=memoria_ir,
                         most=1000.0, ujramer=server._onjavito_ujrameres, alszik=alszik))
        assert out["kihagyva"] == [komp] and faber == [] and tg == []
    finally:
        selfdiag._PROBES.pop(komp, None)
        selfdiag._KNOWN_COMPONENTS.discard(komp)


def test_a_cron_hatterben_inditja_az_ujramero_kort():
    """A kör háttérfeladat (a percekig tartó újramérés nem tarthatja fel a percre pontos cront), újramérővel."""
    forras = open("server.py", encoding="utf-8").read()
    assert "create_task(_onjavito_kor())" in forras and "_ONJAVITO_FUTO.add(" in forras
    assert "ujramer=_onjavito_ujrameres" in forras


# ── web-Claus #3326 (12-01): a múló hibák számlálója és szervenként egy függő újramérés ──

def test_a_mulo_halozati_hibak_a_harmadiknal_egy_osszesitett_jelzest_adnak(get_db, monkeypatch):
    """Egyenként csak naplósor; 24 órán belül a 3. esetnél EGY Telegram-jelzés időpontokkal és a hiba fajtájával, és
    24 órán belül nem ismétlődik. Faber-kérelem nincs (a hálózat nem kódhiba)."""
    monkeypatch.delenv("ONJAVITAS_MULO_KUSZOB", raising=False)
    faber, tg, fk, t = _hivasok()
    outok = []
    for i, most in enumerate((1000.0, 1000.0 + 6 * 3600, 1000.0 + 12 * 3600, 1000.0 + 18 * 3600)):
        hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_ZOLD)
        outok.append(_run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                                memoria_ir=memoria_ir, most=most, ujramer=ujramer, alszik=alszik)))
    assert [o["mulo"] for o in outok] == [[], [], ["echolot"], []]
    assert faber == [] and len(tg) == 1
    assert "3-szor" in tg[0] and "handshake operation timed out" in tg[0] and "UTC" in tg[0]
    assert tg[0].count("• ") == 3


def test_a_mulo_hibak_24_oran_tul_kiesnek_es_a_kuszob_allithato(get_db, monkeypatch):
    faber, tg, fk, t = _hivasok()
    for most in (1000.0, 1000.0 + O.MULO_ABLAK_S + 10):
        hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_ZOLD)
        _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                   memoria_ir=memoria_ir, most=most, ujramer=ujramer, alszik=alszik))
    assert tg == []                                                    # az első kiesett az ablakból: 1 eset
    monkeypatch.setenv("ONJAVITAS_MULO_KUSZOB", "2")
    hivasok, szunetek, ujramer, alszik = _ujramero(ECHOLOT_ZOLD)
    out = _run(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0 + O.MULO_ABLAK_S + 20, ujramer=ujramer, alszik=alszik))
    assert out["mulo"] == ["echolot"] and "2-szor" in tg[0]


def test_szervenkent_egy_fuggo_ujrameres_a_masodik_kor_csatlakozik(get_db):
    """Amíg egy kör várakozva méri az echolotot, a második kör ugyanarra a lelete nem indít újat: csatlakozik."""
    faber, tg, fk, t = _hivasok()
    hivasok = []

    async def menet():
        kapu = asyncio.Event()

        async def lassu_alszik(s):
            await kapu.wait()

        async def ujramer(komp):
            hivasok.append(komp)
            return ECHOLOT_ZOLD

        elso = asyncio.create_task(O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk,
                                         telegram=t, memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer,
                                         alszik=lassu_alszik))
        await asyncio.sleep(0)
        assert "echolot" in O._FUGGO
        masodik = await O.kor(_diag(echolot=ECHOLOT_HALOZATI), get_db=get_db, faber_kerelem=fk, telegram=t,
                              memoria_ir=memoria_ir, most=1060.0, ujramer=ujramer, alszik=lassu_alszik)
        kapu.set()
        return await elso, masodik
    elso, masodik = _run(menet())
    assert masodik["csatlakozott"] == ["echolot"] and masodik["faber"] == [] and masodik["kihagyva"] == []
    assert elso["kihagyva"] == ["echolot"] and hivasok == ["echolot"]  # egyetlen újramérés futott
    assert O._FUGGO == set() and faber == [] and tg == []
