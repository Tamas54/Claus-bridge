"""Faber #22 (12-03): a LASSÚ SZERV nem hálózati hiba, és a saját Faber-műhelyéé, nem a Bridge-é.

Az eset: az `echolot` próbája (GET /health, 15 s) ReadTimeout-tal bukott, 3 és 13 perccel később is. A kérelem
„Tartós HÁLÓZATI hiba … a 10-18-i GCP-kimenő IP-tiltás mintája” szöveggel a `bridge` műhelyhez ment. A mérés szerint
a TCP és a TLS felépült, a szerv nem válaszolt: az Echolot maga volt lassú, a Bridge-ben nem volt mit javítani.

1. A próba a ReadTimeout-nál kimondja: a kapcsolat felépült, a szerv nem válaszolt időben.
2. A csak ReadTimeout-os lelet LASSÚ SZERV; a kívánság nem a hálózati utat, hanem a szerv oldalát nevezi meg.
3. Ha a szervnek saját műhelye van (`SAJAT_MUHELY`), a kérelem oda megy; minden más marad a `bridge`-nél.
4. A kapcsoló (`ONJAVITAS_SAJAT_MUHELY=ki`) visszaadja a régi utat.
5. Az Echolot-kliens hibaszövege nem üres: a ReadTimeout fajtája benne van.
"""
from __future__ import annotations

import asyncio
import sqlite3

import httpx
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


@pytest.fixture(autouse=True)
def _kapcsolo_alap(monkeypatch):
    monkeypatch.delenv("ONJAVITAS_SAJAT_MUHELY", raising=False)


# A #22 leletének szövege, ahogy élesben jött (12-03).
ECHOLOT_LASSU = {
    "verdict": "persistent",
    "summary": "TARTÓS: a(z) `echolot` MOST IS hibás — 1/1 próba bukott. Első ok: transport: 2/2 kísérlet bukott — "
               "ReadTimeout: The read operation timed out",
    "evidence": [{"probe": "api", "ok": False,
                  "detail": "transport: 2/2 kísérlet bukott — ReadTimeout: The read operation timed out"}]}
ECHOLOT_KEZFOGAS = {
    "verdict": "persistent",
    "summary": "TARTÓS: a(z) `echolot` MOST IS hibás — 1/1 próba bukott.",
    "evidence": [{"probe": "api", "ok": False,
                  "detail": "transport: 2/2 kísérlet bukott — ConnectTimeout (a TLS-kézfogás akadt el, a TCP "
                            "felépült): _ssl.c:1018: The handshake operation timed out"}]}
ECHOLOT_502 = {"verdict": "persistent", "summary": "TARTÓS: a(z) `echolot` MOST IS hibás — 1/1 próba bukott.",
               "evidence": [{"probe": "api", "ok": False, "detail": "HTTP 502"}]}


def _hivasok():
    """Kitalált Faber-kapu és Telegram: jegyzi a kívánságot ÉS a műhelyet (a régi út egyparaméteres)."""
    faber, tg = [], []

    def faber_kerelem(k, repo="bridge"):
        faber.append((repo, k))
        return 1

    async def telegram(s):
        tg.append(s)
    return faber, tg, faber_kerelem, telegram


def _ujramero(lelet):
    async def ujramer(_komp):
        return lelet

    async def alszik(_s):
        return None
    return ujramer, alszik


# ── 1. a próba szövege ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_proba_a_readtimeoutnal_kimondja_hogy_a_kapcsolat_felepult():
    import server
    szoveg = server._halozati_hiba(httpx.ReadTimeout("The read operation timed out"))
    assert szoveg.startswith("ReadTimeout (a kapcsolat felépült") and "nem válaszolt időben" in szoveg
    assert szoveg.endswith("The read operation timed out")
    # a többi fajta szövege nem változott
    assert server._halozati_hiba(httpx.ConnectTimeout("x")) == "ConnectTimeout (a TCP-kapcsolat sem épült fel): x"
    assert "TLS-kézfogás" in server._halozati_hiba(httpx.ConnectTimeout("_ssl.c:1018: The handshake operation timed out"))


# ── 2–3. lassú szerv és műhely ────────────────────────────────────────────────────────────────────────────────────────

def test_lassu_szerv_csak_a_readtimeout():
    assert O.lassu_szerv_lelet(ECHOLOT_LASSU)
    assert not O.lassu_szerv_lelet(ECHOLOT_KEZFOGAS)                 # a kézfogás a hálózati út kérdése
    assert not O.lassu_szerv_lelet(ECHOLOT_502)                      # a szerv válaszolt (rosszat)
    vegyes = dict(ECHOLOT_LASSU, evidence=[*ECHOLOT_LASSU["evidence"], *ECHOLOT_KEZFOGAS["evidence"]])
    assert not O.lassu_szerv_lelet(vegyes)
    assert not O.lassu_szerv_lelet(dict(ECHOLOT_LASSU, verdict="healthy"))


def test_a_muhely_a_lassu_sajat_szervnel_a_sajat_minden_mas_a_bridge():
    assert O.muhely("echolot", ECHOLOT_LASSU) == "echolot"
    assert O.muhely("echolot", ECHOLOT_KEZFOGAS) == "bridge"
    assert O.muhely("echolot", ECHOLOT_502) == "bridge"
    sf = dict(ECHOLOT_LASSU, summary="TARTÓS: a(z) `siliconflow` MOST IS hibás")
    assert O.muhely("siliconflow", sf) == "bridge"                   # külső szolgáltató: nincs saját műhelye


def test_a_muhely_a_faber_ismert_muhelye():
    """A `SAJAT_MUHELY` csak olyan műhelyt nevezhet meg, amit a Bridge Faber-relé-je továbbít (különben a kérelem
    „ehhez még nincs műhelyem” választ kapna)."""
    import faber_relay
    assert {m for m, _ in O.SAJAT_MUHELY.values()} <= set(faber_relay.REPOK)


def test_a_kivansag_a_szerv_oldalat_nevezi_meg_nem_a_halozati_utat():
    tipus, k = O.osztalyoz("echolot", dict(ECHOLOT_LASSU, ujramerve_perc=[3.0, 13.0]))
    assert tipus == "kod"
    assert "LASSÚ szerv" in k and "3 és 13 perccel" in k and "a kapcsolat felépült" in k
    assert "GCP" not in k and "Tartós HÁLÓZATI" not in k
    assert "/health" in k and "`bridge` műhelyé" in k                 # a próba leírása, és hogy kié, ha mégis az
    assert "ReadTimeout: The read operation timed out" in k           # a bizonyíték megmarad
    # a kézfogás-hiba szövege a régi: a hálózati utat nézd
    _, k2 = O.osztalyoz("echolot", dict(ECHOLOT_KEZFOGAS, ujramerve_perc=[3.0, 13.0]))
    assert "Tartós HÁLÓZATI hiba" in k2 and "GCP" in k2 and "LASSÚ" not in k2


# ── a kör ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_kor_a_lassu_echolotot_a_sajat_muhelyenek_adja(get_db):
    faber, tg, fk, t = _hivasok()
    ujramer, alszik = _ujramero(ECHOLOT_LASSU)
    out = _run(O.kor({"components": {"echolot": ECHOLOT_LASSU}}, get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["echolot"] and len(faber) == 1
    repo, k = faber[0]
    assert repo == "echolot" and "LASSÚ szerv" in k and "3 és 13 perccel" in k
    assert len(tg) == 1 and "<code>echolot</code> műhely" in tg[0] and "nem a Bridge-é" in tg[0]
    assert O._mar_jelezve(get_db, "echolot_kod_echolot", 1001.0)
    assert not O._mar_jelezve(get_db, "echolot_kod", 1001.0)
    # 24 órán belül nem ismétel
    out = _run(O.kor({"components": {"echolot": ECHOLOT_LASSU}}, get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1000.0 + 3600, ujramer=ujramer, alszik=alszik))
    assert out["kihagyva"] == ["echolot"] and len(faber) == 1


def test_a_bridgenek_mar_jelzett_lassu_szerv_egyszer_a_sajat_muhelyehez_is_eljut(get_db):
    """A #22 állapota: a `bridge` műhely már megkapta (`echolot_kod`). A lassú-szerv lelet gazdája az `echolot` műhely,
    ezért egyszer oda is elmegy — a kézfogás-hiba viszont a régi kulccsal továbbra is tiltva marad."""
    faber, tg, fk, t = _hivasok()
    O._megjegyez(get_db, memoria_ir, "echolot_kod", 1000.0, "#22")
    ujramer, alszik = _ujramero(ECHOLOT_KEZFOGAS)
    out = _run(O.kor({"components": {"echolot": ECHOLOT_KEZFOGAS}}, get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1060.0, ujramer=ujramer, alszik=alszik))
    assert out["kihagyva"] == ["echolot"] and faber == []
    ujramer, alszik = _ujramero(ECHOLOT_LASSU)
    out = _run(O.kor({"components": {"echolot": ECHOLOT_LASSU}}, get_db=get_db, faber_kerelem=fk, telegram=t,
                     memoria_ir=memoria_ir, most=1120.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["echolot"] and [r for r, _ in faber] == ["echolot"]


def test_a_kapcsolo_ki_a_regi_ut(get_db, monkeypatch):
    monkeypatch.setenv("ONJAVITAS_SAJAT_MUHELY", "ki")
    faber = []

    def egyparameteres(k):                                            # a régi hívás alakja
        faber.append(k)
        return 1

    async def telegram(_s):
        return None
    ujramer, alszik = _ujramero(ECHOLOT_LASSU)
    out = _run(O.kor({"components": {"echolot": ECHOLOT_LASSU}}, get_db=get_db, faber_kerelem=egyparameteres,
                     telegram=telegram, memoria_ir=memoria_ir, most=1000.0, ujramer=ujramer, alszik=alszik))
    assert out["faber"] == ["echolot"] and len(faber) == 1
    assert "próbát javítsd" in faber[0] and "LASSÚ szerv" in faber[0]   # a tünet leírása a kapcsolótól független
    assert O._mar_jelezve(get_db, "echolot_kod", 1001.0)


def test_valodi_probaszoveg_a_selfdiagon_at_a_sajat_muhelyhez(get_db, monkeypatch):
    """A lánc a valódi szövegekkel: a server `_halozati_hiba` + `_proba_bukott` → selfdiag-ítélet → lassú szerv →
    a saját műhely."""
    import server
    komp = "echolot_teszt_22"
    monkeypatch.setitem(O.SAJAT_MUHELY, komp, ("echolot", "GET /health (teszt)"))
    botlas = server._halozati_hiba(httpx.ReadTimeout("The read operation timed out"))
    selfdiag.register_probe(komp, "api", lambda: server._proba_bukott("api", [botlas, botlas]))
    try:
        lelet = selfdiag.diagnose(komp).as_dict()
        assert lelet["verdict"] == "persistent" and O.lassu_szerv_lelet(lelet)
        assert O.muhely(komp, lelet) == "echolot"
    finally:
        selfdiag._PROBES.pop(komp, None)
        selfdiag._KNOWN_COMPONENTS.discard(komp)


def test_a_szerver_kerelem_utja_atveszi_a_muhelyt():
    """A szerver Faber-kérelme a `repo`-t a relének adja (így ér a kérelem a saját műhelyhez)."""
    forras = open("server.py", encoding="utf-8").read()
    assert 'def _faber_kerelem_onjavitasbol(kivansag: str, repo: str = "bridge"' in forras
    assert '"repo": repo' in forras


# ── 5. az Echolot-kliens hibaszövege ──────────────────────────────────────────────────────────────────────────────────

def test_az_echolot_kliens_hibaszovege_nem_ures(monkeypatch):
    """Élesben 12-03: „Echolot call failed: transport error: ” — az aszinkron ReadTimeout szövege üres volt."""
    import _echolot_client as E

    class Lassu:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **kw):
            raise httpx.ReadTimeout("")

        async def post(self, *a, **kw):
            raise httpx.ReadTimeout("")

    async def nem_var(_s):
        return None
    monkeypatch.setattr(E, "ECHOLOT_URL", "https://echolot.invalid")
    monkeypatch.setattr(E.httpx, "AsyncClient", Lassu)
    monkeypatch.setattr(E.asyncio, "sleep", nem_var)
    with pytest.raises(E.EcholotError) as hiba:
        _run(E.fetch_news(days=1, limit=1))
    assert str(hiba.value) == "transport error: ReadTimeout (a kapcsolat felépült, az Echolot nem válaszolt időben)"
    with pytest.raises(E.EcholotError) as hiba:
        _run(E.mcp_call("get_news", {}))
    assert "MCP transport error: ReadTimeout" in str(hiba.value)
    assert E._szallitasi_hiba(httpx.ConnectError("nincs út")) == "ConnectError: nincs út"
