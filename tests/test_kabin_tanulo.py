"""Kabin × nyom × tanuló (2026-11-29, Opus-prompt 01/4 és 01/7).

Amit ezek a tesztek őriznek:
  1. a webes kör `Kimenet`-je viszi a kör azonosítóját és a beszélgetés kulcsát (`kabin:<ügynök>`): a server ezzel
     nyitja a `nyom.kor`-t, így a kabin kör-azonosítója = a nyom sorának `kor_id`-je;
  2. 👍 / 👎: `POST /api/ui/nyom/jel` csak belépve megy; a jel csak 1 vagy -1; a nyom sorára ír, a második jel
     felülírja az elsőt; a még meg nem írt nyomra egyszer újrapróbál, utána 404; a nyomtár kiesése 503, nem 500;
  3. az állapot `tanulo` kulcsa a `tanulo_bekotes.kabin_allapot()`; ha a modul hiányzik, dob vagy nem JSON-adatot ad,
     `tanulo: None`, és az állapot 200;
  4. a tanuló Faber-kérelme (`forras="tanulo"`) a Faber-ablakban rendszer-tétel saját felirattal, nem a Kommandant
     szava (a Feldwebel-ablakban sincs);
  5. a kliens: a Tanuló kártya és a 👍 / 👎 megvan; a kártyán nincs gomb (az élesítés a Kommandant döntése); az új
     stílus színt csak tokenből vesz (világos és sötét téma).
"""
import asyncio
import pathlib
import re
import sys
import types

import pytest

import kimenet
import nyom
import ui_kabin as ui

TOKEN = "123456:TESZT-BOT-TOKEN"
K = ui.kulcs(TOKEN)
GYOKER = pathlib.Path(ui.__file__).parent

_TOVABBI_DDL = """
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT DEFAULT '',
  assigned_to TEXT NOT NULL, assigned_by TEXT NOT NULL, priority TEXT DEFAULT 'normal', status TEXT DEFAULT 'pending',
  deadline TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS discussions (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, context TEXT DEFAULT '',
  status TEXT DEFAULT 'open', resolution TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS discussion_entries (id INTEGER PRIMARY KEY AUTOINCREMENT, discussion_id INTEGER NOT NULL,
  instance TEXT NOT NULL, content TEXT NOT NULL, timestamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS heartbeats (instance TEXT PRIMARY KEY, last_seen TEXT NOT NULL, session_info TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ai_tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, description TEXT NOT NULL,
  context TEXT DEFAULT '', assigned_by TEXT NOT NULL, status TEXT DEFAULT 'pending', created_at TEXT NOT NULL,
  completed_at TEXT, error_code TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ai_task_results (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
  agent TEXT NOT NULL, role TEXT DEFAULT '', content TEXT NOT NULL, sources TEXT DEFAULT '', timestamp TEXT NOT NULL,
  error_code TEXT DEFAULT '');
"""

TANULO_MINTA = {
    "mod": "arnyek", "felfedezes": 0, "pg": True, "nyomok": 412, "nyomok_30nap": 268, "minositett_30nap": 201,
    "visszajelzes_30nap": {"plusz": 7, "minusz": 2}, "osztalyok": 14, "keszult": "2026-11-29T02:30:00+00:00",
    "elteresek": [{"osztaly": "feldwebel|adat", "tabla_szint": "okos", "javasolt": "kozep", "irany": "le",
                   "indok": "a közép szint mérten ugyanolyan jó", "megtakaritas_usd": 0.0041}],
    "gyanus": [{"osztaly": "feldwebel|kod", "indok": "egyik szint sem jó: nem a modell a szűk keresztmetszet"}],
    "jelentes": "Tanuló (arnyek): 412 nyom, 14 osztály, 1 eltérés a kézi táblától.",
}


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _tiszta_allapot(monkeypatch):
    for tar in (ui._FELHASZNALT, ui._KODOK, ui._KOROK, ui._TANULO_FIGY):
        tar.clear()
    ui._LINK_KERESEK.clear()
    monkeypatch.setattr(ui, "JEL_UJRA_S", 0.01)
    yield


@pytest.fixture
def db(get_db):
    c = get_db()
    c.executescript(_TOVABBI_DDL)
    c.commit()
    c.close()
    return get_db


@pytest.fixture
def tar(monkeypatch):
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


def _app(db, **felulir):
    from fastmcp import FastMCP

    async def telegram_kuld(szoveg):
        pass

    async def asszisztens(szoveg, k, csatorna):
        k.tetelek.append({"ido": "2026-11-29T12:00:00+00:00", "html": f"<b>FELDWEBEL</b>\n\nvisszhang: {szoveg}"})

    deps = {"get_db": db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42", "telegram_kuld": telegram_kuld,
            "asszisztens": asszisztens, "ugynokok": lambda: {}, "llm_allapot": lambda: {"elerheto": False},
            "jelenlet": lambda rows: {}}
    deps.update(felulir)
    mcp = FastMCP("ui-teszt-tanulo")
    ui.regisztral(mcp, deps)
    return mcp.http_app(stateless_http=True)


async def _keres(app, method, path, *, suti=True, **kw):
    import httpx
    fej = dict(kw.pop("headers", {}) or {})
    if suti:
        fej["cookie"] = f"{ui.SUTI_NEV}={ui.suti_ertek(K)}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.request(method, path, headers=fej, **kw)


async def _kor(app, szoveg, ugynok="feldwebel"):
    import httpx
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(K)}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/ui/chat", json={"szoveg": szoveg, "ugynok": ugynok}, headers=fej)
        assert r.status_code == 200, r.text
        kid = r.json()["kor_id"]
        for _ in range(300):
            await asyncio.sleep(0.01)
            j = (await c.get(f"/api/ui/chat/{kid}", headers=fej)).json()
            if j["allapot"] != "fut":
                return j
    raise AssertionError("a kör nem ért véget")


def _jel(app, kor_id, jel, **kw):
    return _run(_keres(app, "POST", "/api/ui/nyom/jel", json={"kor_id": kor_id, "jel": jel}, **kw))


# ── 1. A kör azonosítója a nyomé ─────────────────────────────────────────

def test_kimenet_uj_mezoi_alapbol_uresek():
    k = kimenet.Kimenet("web")
    assert k.kor_id == "" and k.beszelgetes == ""


@pytest.mark.parametrize("ugynok", ["feldwebel", "kimi"])
def test_chat_a_kimenetre_teszi_a_kor_id_t_es_a_beszelgetest(db, ugynok):
    latott = []

    async def asszisztens(szoveg, k, csatorna):
        latott.append((k.kor_id, k.beszelgetes, csatorna))          # amit a server a `nyom.kor`-hoz kap
        k.tetelek.append({"ido": "2026-11-29T12:00:00+00:00", "html": "<b>FELDWEBEL</b>\n\nkész"})
    app = _app(db, asszisztens=asszisztens)
    j = _run(_kor(app, "Mennyi a forint?", ugynok))
    assert j["allapot"] == "kesz" and j["jelezheto"] is True
    assert latott == [(j["kor_id"], f"kabin:{ugynok}", "web")]
    k = ui._KOROK[j["kor_id"]]["kimenet"]
    assert (k.kor_id, k.beszelgetes) == (j["kor_id"], f"kabin:{ugynok}")


def test_a_faber_kore_es_a_hibas_kor_nem_jelezheto():
    alap = {"id": "abc", "kimenet": kimenet.Kimenet("web"), "indult_iso": "2026-11-29T12:00:00+00:00"}
    assert ui._kor_kifele({**alap, "ugynok": "faber", "allapot": "kesz"})["jelezheto"] is False
    assert ui._kor_kifele({**alap, "ugynok": "feldwebel", "allapot": "hiba"})["jelezheto"] is False
    assert ui._kor_kifele({**alap, "ugynok": "feldwebel", "allapot": "fut"})["jelezheto"] is False
    assert ui._kor_kifele({**alap, "ugynok": "deepseek", "allapot": "kesz"})["jelezheto"] is True


def test_a_kor_nyoma_a_kabin_kor_id_jevel_es_a_jel_odair(db, tar):
    """A server bekötésének szerződése (B ügynök: `nyom.kor(..., kor_id=getattr(k, "kor_id", ""))`), itt egy hamis
    asszisztenssel: a kabin köre után a 👍 a kör nyomára ír."""
    async def asszisztens(szoveg, k, csatorna):
        with nyom.kor("feldwebel", szoveg, beszelgetes=k.beszelgetes, kor_id=k.kor_id) as gy:
            k.tetelek.append({"ido": "2026-11-29T12:00:00+00:00", "html": "<b>FELDWEBEL</b>\n\n412 forint."})
            gy.valasz = "412 forint."
    app = _app(db, asszisztens=asszisztens)
    j = _run(_kor(app, "Mennyi az euró?"))
    sor = tar.utolso("kabin:feldwebel")
    assert sor is not None and sor.kor_id == j["kor_id"] and sor.visszajelzes is None
    r = _jel(app, j["kor_id"], 1)
    assert r.status_code == 200 and r.json() == {"ok": True, "kor_id": j["kor_id"], "jel": 1}
    assert tar.utolso("kabin:feldwebel").visszajelzes == 1.0


# ── 2. 👍 / 👎 ────────────────────────────────────────────────────────────

def test_jel_suti_nelkul_401_es_a_kezelo_le_sem_fut(db, tar):
    tar.rogzit(nyom.Nyom(kor_id="k1", beszelgetes="kabin:feldwebel", kezdet=1.0))
    app = _app(db)
    assert ("/api/ui/nyom/jel", ["POST"], ui.api_nyom_jel) in ui.API_UTAK and ui.api_nyom_jel.vedett
    assert _jel(app, "k1", 1, suti=False).status_code == 401
    assert _jel(app, "k1", 1, suti=False, headers={"cookie": f"{ui.SUTI_NEV}=1.2.3"}).status_code == 401
    assert tar.utolso("kabin:feldwebel").visszajelzes is None


@pytest.mark.parametrize("jel", [0, 2, -2, 0.5, "1", "+1", True, False, None, [1], {"jel": 1}])
def test_rossz_jel_400(db, tar, jel):
    tar.rogzit(nyom.Nyom(kor_id="k1", kezdet=1.0))
    r = _jel(_app(db), "k1", jel)
    assert r.status_code == 400, jel
    assert tar.listaz()[0].visszajelzes is None


@pytest.mark.parametrize("kor_id", ["", "   ", "a b", "x" * 65, "../k1", None])
def test_rossz_kor_id_400(db, tar, kor_id):
    assert _jel(_app(db), kor_id, 1).status_code == 400


def test_nem_json_torzs_400(db, tar):
    app = _app(db)
    assert _run(_keres(app, "POST", "/api/ui/nyom/jel", content=b"nem json",
                       headers={"content-type": "application/json"})).status_code == 400
    assert _run(_keres(app, "POST", "/api/ui/nyom/jel", json=[1, 2])).status_code == 400


def test_jel_plusz_minusz_es_a_masodik_felulir(db, tar):
    tar.rogzit(nyom.Nyom(kor_id="k1", beszelgetes="kabin:feldwebel", kezdet=1.0))
    tar.rogzit(nyom.Nyom(kor_id="k2", beszelgetes="kabin:feldwebel", kezdet=2.0))
    app = _app(db)
    assert _jel(app, "k1", 1).status_code == 200
    assert _jel(app, "k2", -1).status_code == 200
    jelek = {n.kor_id: n.visszajelzes for n in tar.listaz()}
    assert jelek == {"k1": 1.0, "k2": -1.0}
    r = _jel(app, "k1", -1)                                         # meggondolta magát
    assert r.status_code == 200 and r.json()["jel"] == -1
    assert {n.kor_id: n.visszajelzes for n in tar.listaz()} == {"k1": -1.0, "k2": -1.0}
    k1 = next(n for n in tar.listaz() if n.kor_id == "k1")
    assert k1.siker() <= 0.15                                       # a tanuló ezt látja: a jel felülírja a gépi pontot


def test_ismeretlen_kor_404(db, tar):
    r = _jel(_app(db), "nincsilyen", 1)
    assert r.status_code == 404 and r.json() == {"hiba": "a kör nyoma nincs meg"}


def test_a_kesve_irt_nyomra_egyszer_ujraprobal(db, monkeypatch):
    """A nyom a kör végén íródik (akár háttérszálból): ha a jel előbb ér ide, a második próba már megtalálja."""
    class Keso(nyom.MemNyomtar):
        def __init__(self):
            super().__init__()
            self.probak = 0

        def visszajelez(self, kor_id, ertek):
            self.probak += 1
            if self.probak == 1:                                    # az első próbánál még nincs meg, közben megíródik
                self.rogzit(nyom.Nyom(kor_id=kor_id, kezdet=1.0))
                return False
            return super().visszajelez(kor_id, ertek)
    t = Keso()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    r = _jel(_app(db), "kesoi", -1)
    assert r.status_code == 200 and t.probak == 2 and t.listaz()[0].visszajelzes == -1.0


def test_ketszer_sincs_meg_404_ket_proba_utan(db, monkeypatch):
    class Soha(nyom.MemNyomtar):
        probak = 0

        def visszajelez(self, kor_id, ertek):
            type(self).probak += 1
            return False
    monkeypatch.setattr(nyom, "nyomtar", lambda: Soha())
    assert _jel(_app(db), "k9", 1).status_code == 404 and Soha.probak == 2


def test_a_nyomtar_kiesese_503_nem_500_es_a_dsn_nem_megy_ki(db, monkeypatch, caplog):
    class Kieso(nyom.MemNyomtar):
        def visszajelez(self, kor_id, ertek):
            raise RuntimeError("connection to postgresql://u:TITKOS-JELSZO@db:5432 failed")
    monkeypatch.setattr(nyom, "nyomtar", lambda: Kieso())
    r = _jel(_app(db), "k1", 1)
    assert r.status_code == 503 and "TITKOS" not in r.text
    assert "TITKOS" not in caplog.text


# ── 3. Az állapot `tanulo` kulcsa ─────────────────────────────────────────

def _allapot(db):
    r = _run(_keres(_app(db), "GET", "/api/ui/allapot"))
    assert r.status_code == 200, r.text
    return r.json()


def _modul(monkeypatch, fv):
    m = types.ModuleType("tanulo_bekotes")
    m.kabin_allapot = fv
    monkeypatch.setitem(sys.modules, "tanulo_bekotes", m)


def test_allapot_tanulo_kulcs_a_bekotes_adataval(db, monkeypatch):
    _modul(monkeypatch, lambda: TANULO_MINTA)
    assert _allapot(db)["tanulo"] == TANULO_MINTA


def test_allapot_tanulo_none_ha_a_modul_nincs_meg(db, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "tanulo_bekotes", None)         # az import ImportError-t dob
    with caplog.at_level("WARNING", logger="ui_kabin"):
        a = _allapot(db)
        _allapot(db)
    assert "tanulo" in a and a["tanulo"] is None
    assert caplog.text.count("Tanuló kártya üres") == 1               # 12 mp-enkénti kérdezésnél sem árasztja a naplót


def test_allapot_tanulo_none_ha_a_bekotes_dob(db, monkeypatch):
    def dob():
        raise RuntimeError("PG le")
    _modul(monkeypatch, dob)
    a = _allapot(db)
    assert a["tanulo"] is None and "ugynokok" in a


def test_allapot_tanulo_none_ha_nem_json_vagy_nem_szotar(db, monkeypatch):
    _modul(monkeypatch, lambda: {"mod": "arnyek", "keszult": object()})
    assert _allapot(db)["tanulo"] is None
    _modul(monkeypatch, lambda: ["nem", "szótár"])
    assert _allapot(db)["tanulo"] is None
    _modul(monkeypatch, lambda: None)
    assert _allapot(db)["tanulo"] is None


def test_allapot_a_valodi_bekotessel_a_szerzodes_kulcsaival(db, tar, monkeypatch):
    """A D-modul (`tanulo_bekotes.kabin_allapot`) valódi kimenete: JSON, és a kártya minden kulcsa megvan."""
    tb = pytest.importorskip("tanulo_bekotes")
    monkeypatch.delenv("BRIDGE_PG_DSN", raising=False)
    monkeypatch.setattr(tb, "KABIN_GYORSTAR_S", 0, raising=False)
    t = _allapot(db)["tanulo"]
    assert isinstance(t, dict), t
    assert set(TANULO_MINTA) <= set(t), set(TANULO_MINTA) - set(t)
    assert t["mod"] in ("ki", "arnyek", "el") and set(t["visszajelzes_30nap"]) == {"plusz", "minusz"}


def test_allapot_tanulo_idotullepes_none(db, monkeypatch):
    import time as _time
    monkeypatch.setattr(ui, "TANULO_IDOKORLAT_S", 0.05)
    _modul(monkeypatch, lambda: (_time.sleep(0.3), TANULO_MINTA)[1])
    assert _allapot(db)["tanulo"] is None


# ── 3b. A tanuló Faber-kérelme nem a Kommandant szava ───────────────────────

def _faber_kerelem(db, szoveg, **extra):
    import faber_relay
    adat = faber_relay.szandek_adat({"szandek": "kivansag", "szoveg": szoveg, "repo": "bridge", "kerelem": None,
                                     **extra})
    c = db()
    try:
        return faber_relay.tovabbit(c, TOKEN, "szandek", adat, "2026-11-29T03:40:00+00:00")
    finally:
        c.close()


def _ablak(db, ablak):
    import faber_relay
    c = db()
    try:
        return ui.tortenet(c, ablak, faber_relay.kulcs(TOKEN))["tetelek"]
    finally:
        c.close()


def test_a_tanulo_faber_kerelme_rendszer_tetel_a_sajat_felirataval(db):
    """A tanuló (`hopsz.jelez(..., forras="tanulo")`) a HOPSZ-kapun küld a Fabernek: ez a Faber-ablakban rendszer-tétel
    „🔧 Tanuló → Faber: …” felirattal, a Feldwebel-ablakban nincs — nem a Kommandant szava."""
    _faber_kerelem(db, "A feldwebel|kod osztályban egyik szint sem jó: nézd meg az eszközt.", forras="tanulo",
                   eszkoz="tanulo", alairas="t1")
    _faber_kerelem(db, "HOPSZ (automatikus): read_gmail_attachment nem ment", forras="hopsz", eszkoz="x", alairas="h1")
    _faber_kerelem(db, "Tanuld meg a naptárat.")                    # a Kommandant saját kívánsága
    faber = _ablak(db, "faber")
    rendszer = [t for t in faber if t["ki"] == "rendszer"]
    assert len(rendszer) == 2 and rendszer[1]["szoveg"].startswith("🔧 HOPSZ → Faber: HOPSZ (automatikus)")
    assert rendszer[0]["szoveg"] == "🔧 Tanuló → Faber: A feldwebel|kod osztályban egyik szint sem jó: nézd meg az eszközt."
    sajat = [t for t in faber if t["ki"] == "kommandant"]
    assert [t["szoveg"] for t in sajat] == ["Tanuld meg a naptárat."]
    feldwebel = _ablak(db, "feldwebel")
    assert [t["szoveg"] for t in feldwebel] == ["Tanuld meg a naptárat."]
    assert all(t["ki"] == "kommandant" for t in feldwebel)


def test_ismeretlen_vagy_hibas_forras_a_regi_ut(db):
    """Csak a felsorolt gépi forrás vált rendszer-tételre; a hibás alakú `forras` (lista) nem dönti el a lapot."""
    _faber_kerelem(db, "lista-forras", forras=["tanulo"])
    _faber_kerelem(db, "más forrás", forras="valami")
    assert [t["ki"] for t in _ablak(db, "faber")] == ["kommandant", "kommandant"]


# ── 4. A kliens ───────────────────────────────────────────────────────────

def _js() -> str:
    return (GYOKER / "static" / "app" / "app.js").read_text(encoding="utf-8")


def _fuggveny(js: str, nev: str) -> str:
    i = js.index(f"function {nev}(")
    return js[i:js.index("\n}\n", i)]


def test_kliens_tanulo_kartya_csak_olvasas():
    js = _js()
    # 11-30 (Opus-prompt 10): az LLM-költés és a Tanuló közé a Kassza került (a prompt: „az LLM-költés kártyája alá”)
    assert "tanuloBlokk(a.tanulo)" in js and "koltesBlokk(a.llm_kapu), kasszaBlokk(a.kassza), tanuloBlokk(a.tanulo)" in js
    blokk = _fuggveny(js, "tanuloBlokk")
    for szoveg in ("'Tanuló'", "Még nincs elég nyom.", "újraindításkor elvész", "Döntésedre vár", "minősített",
                   "A jelentés szövege"):
        assert szoveg in blokk, szoveg
    assert "'button'" not in blokk and "gomb" not in blokk           # élesítő gomb nincs: az a Kommandant döntése
    assert "csak figyel és jelent" in js and "TANULO_IRANY" in js and "'↑?'" in js


def test_kliens_jel_gombok_csak_a_lezart_korre():
    js = _js()
    assert "'/api/ui/nyom/jel'" in js and "'👍'" in js and "'👎'" in js
    gombok = _fuggveny(js, "jelGombok")
    assert "'aria-pressed'" in gombok and "'aria-label'" in gombok and "type: 'button'" in gombok
    # csak a munkamenetben lezárt kör (kor_id + kesz + jelezheto) kap gombot; az előzmény régi üzenete nem
    assert "j.allapot === 'kesz' && j.kor_id && j.jelezheto" in _fuggveny(js, "korVege")
    assert "tetelCsomopont(t, jelHely.get(t))" in js
    assert "jelGombok(" not in _fuggveny(js, "eloRajzol")


def test_az_uj_stilus_szint_csak_tokenbol_vesz():
    css = (GYOKER / "static" / "app" / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* NYOM ÉS TANULÓ"):]
    for sor in resz.splitlines():
        if sor.strip().startswith("/*"):
            continue
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", sor), sor
    assert ".jel-gomb[aria-pressed=\"true\"]" in resz and "var(--needs)" in resz
    assert ".jel-gomb:focus-visible" in resz
