"""A felhős Faber végig, hálózat nélkül (Opus-prompt 09, a 3. lépés előkészítése): hamis Anthropic (Managed Agents),
hamis GitHub, valódi git egy helyi csupasz repón, és a Bridge VALÓDI kérelem-sor útjai (faber_api) memória-soron.

Az Elfogadás pontjai, amelyek a gépen helyben mérhetők:
  * egy HOPSZ-kérelemből pull request, jóváhagyó kártya, [Mehet], beolvasztás — a gépi Faber nélkül;
  * a homokozó kérésében és fájljaiban nincs éles titok (a teszt rákeres: a futtató környezetének minden titkos értéke);
  * az alkotmány öt pontja a felhős úton (1: fő ág, 2: védett fájl, 3: élő adat, 4: őszinte teszt, 5: gyengítés);
  * a keret: kereten túl nincs munkamenet; a munkamenet plafonja a lefoglalt keret;
  * az árnyék: PR igen, kártya nem, a kérelem állapota érintetlen;
  * a kabin Faber-lapja: hol fut, mennyit költött, mi vár.
"""
import asyncio
import hashlib
import json
import os
import subprocess

import pytest

import api_kapu
import faber_api
import faber_github
import faber_or
import faber_sor
from faber_felho import bridge_kliens, futtato, homokozo, muhely, muhelyek

TOKEN = "123456:TESZT-BOT-TOKEN-FABER"
FELHO_KULCS = "felho-kulcs-" + "x" * 30
GEP_KULCS = api_kapu.munkas_kulcs(TOKEN)
REPO = "Tamas54/Claus-bridge"

#: a felhős Faber szolgáltatás „éles” környezete a tesztben — a homokozóba EGYIK sem juthat
TITKOK = {
    "ANTHROPIC_API_KEY": "sk-ant-api03-" + "Q" * 40,
    "FABER_GH_APP_KULCS": "-----BEGIN RSA PRIVATE KEY-----\nMIIEteszt\n-----END RSA PRIVATE KEY-----",
    "FABER_FELHO_KULCS": FELHO_KULCS,
    "BRIDGE_PG_DSN": "postgresql://postgres:titkosjelszo@db.internal:5432/bridge",
    "TELEGRAM_BOT_TOKEN": TOKEN,
    "SZEF_KULCS": "szefkulcs-" + "Z" * 30,
    "RAILWAY_TOKEN": "rw_" + "R" * 32,
    "GOOGLE_TOKEN_JSON": '{"refresh_token": "1//' + "G" * 40 + '"}',
}


# ══ a környezet ══════════════════════════════════════════════════════════

@pytest.fixture
def mem(monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    monkeypatch.setenv("FABER_FELHO_KULCS", FELHO_KULCS)
    for v in ("FABER_ARNYEK_MUHELYEK", "FABER_KERET_HAVI_USD", "FABER_KERET_KERELEM_USD", "FABER_ARNYEK_MAX"):
        monkeypatch.delenv(v, raising=False)
    return faber_sor.MemSor()


@pytest.fixture
def app(mem, get_db):
    from fastmcp import FastMCP
    kartyak, tudas_hivas = [], []

    async def tg(szoveg, gombok):
        kartyak.append((szoveg, gombok))

    async def futar(m, a):
        tudas_hivas.append((m, a))
        return json.dumps({"error": "a géped most nem elérhető (ki van kapcsolva?)"})

    mcp = FastMCP("faber-teszt")
    faber_api.regisztral(mcp, {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42",
                               "telegram_gombos": tg, "futar_hiv": futar, "sor": lambda: mem})
    a = mcp.http_app(stateless_http=True)
    a.kartyak, a.tudas_hivas, a.get_db = kartyak, tudas_hivas, get_db
    return a


def _kliens(app, kulcs):
    from starlette.testclient import TestClient
    c = TestClient(app)

    def kuld(modszer, ut, torzs, ido=30):
        ut = ut if ut.startswith("/api/") else "/api" + ut          # a BridgeKliens a /api utáni részt küldi
        r = c.request(modszer, ut, json=torzs, headers={"X-Bridge-Key": kulcs} if kulcs else {})
        return r.status_code, r.json()
    return kuld


def _keres(app, kulcs, modszer, ut, torzs=None):
    return _kliens(app, kulcs)(modszer, "/api/faber/sor/" + ut, torzs)


# ══ 1. a sor útjai: szerepek ═════════════════════════════════════════════

def test_kulcs_nelkul_es_idegen_kulccsal_401(app, monkeypatch):
    monkeypatch.setenv("DELPHOI_BRIDGE_KEY", "echolot-kulcs-" + "e" * 20)
    assert _keres(app, None, "GET", "lista")[0] == 401
    assert _keres(app, "echolot-kulcs-" + "e" * 20, "GET", "lista")[0] == 401    # a többi munkáskulcs nem nyit
    assert _keres(app, FELHO_KULCS[:-1], "GET", "lista")[0] == 401
    assert not api_kapu.vedett_e("/api/faber/sor/lista")                          # a saját kapuja védi


def test_szerepek(app, mem):
    st, v = _keres(app, GEP_KULCS, "POST", "uj", {"forras": "telegram", "repo": "memoria-rag", "kivansag": "k"})
    assert st == 200 and v["uj"]
    assert _keres(app, FELHO_KULCS, "POST", "uj", {"forras": "x", "repo": "bridge", "kivansag": "k"})[0] == 403
    assert _keres(app, FELHO_KULCS, "POST", "atvesz", {"sorok": []})[0] == 403
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="felhőé")["id"]
    st, f = _keres(app, FELHO_KULCS, "POST", "felvesz", {"muhelyek": ["bridge"]})
    assert st == 200 and f["kerelem"]["id"] == kid and f["keret_usd"] == 10.0
    # a gép a felhő kérelmét nem írhatja, a felhő a gépét nem
    assert _keres(app, GEP_KULCS, "POST", f"kerelem/{kid}/allit", {"mezok": {"jelentes": "x"}})[0] == 409
    assert _keres(app, FELHO_KULCS, "POST", f"kerelem/{kid}/allit", {"mezok": {"gazda": "gep"}})[0] == 409


def test_uj_viszi_a_kommandant_szavat_es_a_csendes_jelet(app, mem):
    """12-11: a gépi Faber `FABER_SOR=bridge` mellett ezekkel nyit kérelmet; az állapot egy helyen, a Bridge-ben van."""
    st, v = _keres(app, GEP_KULCS, "POST", "uj", {"forras": "telegram", "repo": "memoria-rag", "kivansag": "k",
                                                  "kommandant_szava": "csak a Mehet-em után", "csendes": True})
    assert st == 200 and v["uj"]
    k = mem.kerelem(v["id"])
    assert k["kommandant_szava"] == "csak a Mehet-em után" and k["csendes"] is True
    st, k = _keres(app, GEP_KULCS, "POST", f"kerelem/{v['id']}/allit", {"mezok": {"allapot": "feltoltes_hiba"}})
    assert st == 200 and k["allapot"] == "feltoltes_hiba"


def test_tudasbazis_kikapcsolt_gepnel_kimondott_hiany(app):
    st, v = _keres(app, FELHO_KULCS, "GET", "tudas?q=van-e%20m%C3%A1r%20ilyen")
    assert st == 200 and v["elerheto"] is False and "nem elérhető" in v["ok"]
    assert app.tudas_hivas == [("tudasbazis", {"kerdes": "van-e már ilyen", "szurok": ["kod", "commit", "atirat"]})]
    assert _keres(app, GEP_KULCS, "GET", "tudas?q=x")[0] == 403


def test_server_beköti_a_sor_utjait():
    import server
    utak = {getattr(r, "path", "") for r in server.mcp._additional_http_routes}
    assert {"/api/faber/sor/felvesz", "/api/faber/sor/kerelem/{kid:int}/kartya", "/api/faber/sor/tudas"} <= utak
    assert "/api/ui/faber/osszkep" in utak


# ══ 2. hamis Managed Agents, hamis GitHub, helyi csupasz repó ═══════════

def _git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def tavoli(tmp_path):
    """A „GitHub-repó”: helyi csupasz repó egy main ággal (eszköz + teszt)."""
    csupasz = tmp_path / "Claus-bridge.git"
    _git("init", "-q", "--bare", "-b", "main", str(csupasz), cwd=tmp_path)
    munka = tmp_path / "eredeti"
    _git("clone", "-q", str(csupasz), str(munka), cwd=tmp_path)
    (munka / "tests").mkdir()
    (munka / "eszkoz.py").write_text("def osszeg(a, b):\n    return a - b\n")
    (munka / "tests" / "test_eszkoz.py").write_text("from eszkoz import osszeg\n\n\ndef test_osszeg():\n"
                                                    "    assert osszeg(1, 1) is not None\n    assert True\n")
    (munka / "api_kapu.py").write_text("KAPU = 'zárva'\n")
    _git("add", "-A", cwd=munka)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "alap", cwd=munka)
    _git("push", "-q", "origin", "main", cwd=munka)
    return csupasz


def _agak(tavoli) -> list[str]:
    return sorted(_git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=tavoli).split())


def _folt(tavoli, tmp_path, valtozas: dict, nev="folt") -> bytes:
    """A homokozó munkája: klón, változás, commit, `git format-patch` — mint a promptban."""
    d = tmp_path / nev
    _git("clone", "-q", str(tavoli), str(d), cwd=tmp_path)
    alap = _git("rev-parse", "HEAD", cwd=d)
    for ut, tartalom in valtozas.items():
        p = d / ut
        if tartalom is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(tartalom)
    _git("add", "-A", cwd=d)
    _git("-c", "user.name=Faber", "-c", "user.email=f@f", "commit", "-q", "-m", "Faber: javítás", cwd=d)
    return subprocess.run(["git", "format-patch", f"{alap}..HEAD", "--stdout"], cwd=d, check=True,
                          capture_output=True).stdout


class HamisMA:
    """A Managed Agents illesztő (futtato.MAKliens) párja: a munkamenet egy kör után végez (end_turn)."""

    def __init__(self, kimenetek=None, *, kerdes=False, vege="end_turn", koltseg_cent="241", fut_ennyiszer=1):
        self.payloadok, self.kuldott = [], []
        self.kimenet = kimenetek or {}
        self.kerdes, self.vege, self.koltseg, self.fut = kerdes, vege, koltseg_cent, fut_ennyiszer
        self.lekerdezes = 0

    def letrehoz(self, payload):
        self.payloadok.append(json.loads(json.dumps(payload)))
        return "sesn_teszt01"

    def allapot(self, sid):
        self.lekerdezes += 1
        st = "running" if self.lekerdezes <= self.fut else "idle"
        return {"status": st, "usage": {"list_cost": {"amount": self.koltseg, "currency": "USD"},
                                        "active_seconds": 540}}

    def esemenyek(self, sid):
        ev = [{"id": "sevt_1", "type": "user.message"}]
        if self.kerdes and not any(e.get("type") == "user.tool_confirmation" for e in self.kuldott):
            ev += [{"id": "sevt_k", "type": "agent.tool_use", "name": "bash", "evaluated_permission": "ask"},
                   {"id": "sevt_i1", "type": "session.status_idle",
                    "stop_reason": {"type": "requires_action", "event_ids": ["sevt_k"]}}]
            return ev
        ev += [{"id": "sevt_m", "type": "agent.message", "content": [{"type": "text", "text": "Kész."}]},
               {"id": "sevt_i2", "type": "session.status_idle", "stop_reason": {"type": self.vege}}]
        return ev

    def kuld(self, sid, esemenyek):
        self.kuldott.extend(esemenyek)

    def kimenetek(self, sid):
        return dict(self.kimenet)


class HamisGh:
    """A Faber App Github-kliensének párja: a csupasz repóból olvas, a PR-eket és a CI-t tárolja."""

    def __init__(self, tavoli, ci="success"):
        self.tavoli, self.ci, self.prk = tavoli, ci, []

    def ag_sha(self, repo, ag):
        return _git("rev-parse", ag, cwd=self.tavoli)

    def pr_keres(self, repo, fej):
        return [p for p in self.prk if p["head"]["ref"] == fej and p["state"] == "open"]

    def pr_nyit(self, repo, *, fej, alap, cim, torzs, piszkozat=False):
        p = {"number": 100 + len(self.prk), "state": "open", "merged": False, "draft": piszkozat, "title": cim,
             "body": torzs, "head": {"ref": fej, "sha": _git("rev-parse", fej, cwd=self.tavoli),
                                     "repo": {"full_name": REPO}}, "base": {"ref": alap, "repo": {"full_name": REPO}}}
        self.prk.append(p)
        return p

    def ellenorzesek(self, repo, sha):
        return [{"name": "faber-teszt", "status": "completed", "conclusion": self.ci, "started_at": "t"}]

    # a merge-identitás része (ugyanez a hamis GitHub a beolvasztáshoz)
    def pr(self, repo, szam):
        return next(p for p in self.prk if p["number"] == szam)

    def pr_fajlok(self, repo, szam):
        p = self.pr(repo, szam)
        d = _git("diff", "--name-status", f"main...{p['head']['ref']}", cwd=self.tavoli)
        return [{"filename": s.split("\t")[-1], "status": {"A": "added", "M": "modified", "D": "removed"}[s[0]],
                 "patch": "+x"} for s in d.splitlines()]

    def beolvaszt(self, repo, szam, *, sha, cim, modszer="merge"):
        p = self.pr(repo, szam)
        if sha != p["head"]["sha"]:
            raise faber_github.GithubHiba(409, "Head branch was modified")
        p["merged"], p["state"] = True, "closed"
        return {"sha": "d" * 40}

    def pr_zar(self, repo, szam):
        self.pr(repo, szam)["state"] = "closed"


def _muhely(app, tavoli, ma, gh, tmp_path):
    b = muhely.Beallitas(agens_id="agent_teszt", kornyezet_id="env_teszt", muhelyek=["bridge"],
                         munka=str(tmp_path / "munka"), ci_varas_s=0)
    return muhely.Muhely(bridge_kliens.BridgeKliens(_kliens(app, FELHO_KULCS)), ma, gh, b,
                         gh_token=lambda: "ghs_" + "t" * 36, url=lambda repo: str(tavoli), alszik=lambda s: None,
                         futtat_kw={"alszik": lambda s: None, "meres_s": 0})


JELENTES = "Megjavítottam az összeadást, teszttel. Kockázat: kicsi.".encode()
JO_FOLT = {"eszkoz.py": "def osszeg(a, b):\n    return a + b\n",
           "tests/test_osszeg_hiba.py": "from eszkoz import osszeg\n\n\ndef test_hiba():\n    assert osszeg(1, 1) == 2\n"}


# ══ 3. ELFOGADÁS: HOPSZ → PR → kártya → [Mehet] → beolvasztás, gép nélkül ═

def test_hopsz_kerelembol_pr_kartya_mehet_beolvasztas(app, mem, tavoli, tmp_path):
    kid = mem.uj(forras="hopsz", repo="bridge", kivansag="HOPSZ (automatikus): osszeg nem ment: AssertionError "
                 "[hopsz:00112233aabbccdd]", alairas="00112233aabbccdd")["id"]
    ma = HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT), "FABER_JELENTES.md": JELENTES})
    gh = HamisGh(tavoli)
    z = _muhely(app, tavoli, ma, gh, tmp_path).kor(arnyek=False)
    assert z["allapot"] == "kesz" and z["teszt_ok"] is True and z["koltseg_usd"] == pytest.approx(2.41)
    k = mem.kerelem(kid)
    assert k["allapot"] == "jovahagyasra_var" and k["pr_szam"] == 100 and k["nonce"]
    assert k["pr_fej_sha"] == _git("rev-parse", f"faber/{kid}", cwd=tavoli)
    assert "nem tudtam megnézni, megoldottuk-e" in k["jelentes"]          # a tudásbázis hiánya kimondva
    # a kártya: a kabinba (faber:kapu) és a Telegramra, a pontos változattal
    szoveg, gombok = app.kartyak[0]
    assert k["pr_fej_sha"][:7] in szoveg and gombok[0]["callback_data"] == f"mehet:{kid}:{k['nonce']}"
    conn = app.get_db()
    kapu = json.loads(conn.execute("SELECT message FROM messages WHERE subject='faber:kapu'").fetchone()[0])
    conn.close()
    assert kapu["hol"] == "felho" and kapu["kod"] == k["nonce"] and kapu["id"] == kid
    # [Mehet] — a merge-komponens a pontos fejre olvaszt
    szoveg = faber_api.gomb_kezel(f"mehet:{kid}:{k['nonce']}", gh=gh)
    assert "beolvasztva" in szoveg and mem.kerelem(kid)["allapot"] == "elesitve"
    assert gh.prk[0]["merged"]
    # a gépi kérelem gombja NEM ide jön (a régi úton megy a gépi Fabernek)
    gk = mem.uj(forras="telegram", repo="memoria-rag", kivansag="gépi")["id"]
    assert faber_api.gomb_kezel(f"mehet:{gk}:abcdef123456", gh=gh) is None


def test_kabin_mehet_a_felhos_kartyara_a_merge_komponenshez_megy(app, mem, tavoli, tmp_path, get_db, monkeypatch):
    import ui_kabin as ui
    from fastmcp import FastMCP
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="új gomb")["id"]
    gh = HamisGh(tavoli)
    _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT),
                                  "FABER_JELENTES.md": JELENTES}), gh, tmp_path).kor(arnyek=False)
    monkeypatch.setattr(faber_api, "_merge_gh", lambda repo: gh)
    m = FastMCP("ui-teszt")
    ui.regisztral(m, {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42"})
    import httpx
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"}

    async def kerd(metodus, ut, suti=True, **kw):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.http_app(stateless_http=True)),
                                     base_url="http://t") as c:
            return await c.request(metodus, ut, headers=fej if suti else {}, **kw)

    r = asyncio.run(kerd("POST", "/api/ui/faber/dont", json={"id": kid, "dontes": "mehet"}))
    assert r.status_code == 200 and "beolvasztva" in r.json()["szoveg"]
    conn = get_db()
    relay = conn.execute("SELECT count(*) FROM messages WHERE recipient='faber'").fetchone()[0]
    conn.close()
    assert relay == 0                                                     # nem ment a gépi Fabernek
    # a Faber-lap: hol fut, mennyit költött, mi vár
    monkeypatch.setattr(faber_sor, "sor", lambda: mem)
    mem.eletjel("felho", {"mod": "eles"})
    kep = asyncio.run(kerd("GET", "/api/ui/faber/osszkep")).json()
    assert kep["munkasok"]["felho"]["el"] and kep["honap"]["koltes"] == pytest.approx(2.41)
    assert {"repo": "bridge", "gazda": "felho", "arnyek": False} in kep["muhelyek"]
    assert asyncio.run(kerd("GET", "/api/ui/faber/osszkep", suti=False)).status_code == 401


def test_felhos_kartya_a_sor_kiesesekor_sem_megy_a_gepi_fabernek(app, mem, tavoli, tmp_path, get_db, monkeypatch):
    """Regresszió: ha a [Mehet]-nél a sor épp nem olvasható, a felhős kártya döntése NEM megy a relayen a gépi Fabernek
    (az a saját munkapéldányában merge-elne) — kimondott 503, és semmi nem mozdul."""
    import httpx
    import ui_kabin as ui
    from fastmcp import FastMCP
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="új gomb")["id"]
    _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT), "FABER_JELENTES.md": JELENTES}),
            HamisGh(tavoli), tmp_path).kor(arnyek=False)

    def kiesett():
        raise ConnectionError("a Postgres most nem érhető el")
    monkeypatch.setitem(faber_api._DEPS, "sor", kiesett)
    m = FastMCP("ui-teszt")
    ui.regisztral(m, {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: "42"})

    async def kerd():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.http_app(stateless_http=True)),
                                     base_url="http://t") as c:
            return await c.post("/api/ui/faber/dont", json={"id": kid, "dontes": "mehet"},
                                headers={"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"})
    r = asyncio.run(kerd())
    assert r.status_code == 503 and "nem érhető el" in r.json()["hiba"]
    conn = get_db()
    assert conn.execute("SELECT count(*) FROM messages WHERE recipient='faber'").fetchone()[0] == 0
    conn.close()
    assert mem.kerelem(kid)["allapot"] == "jovahagyasra_var"


# ══ 4. titok nincs a homokozóban ═════════════════════════════════════════

def test_a_homokozo_kereseben_nincs_eles_titok(app, mem, tavoli, tmp_path, monkeypatch):
    for k, v in TITKOK.items():
        monkeypatch.setenv(k, v)
    mem.uj(forras="telegram", repo="bridge", kivansag="javítsd az összeadást")
    ma = HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT), "FABER_JELENTES.md": JELENTES})
    _muhely(app, tavoli, ma, HamisGh(tavoli), tmp_path).kor(arnyek=False)
    teljes = json.dumps(ma.payloadok, ensure_ascii=False)
    for nev, ertek in TITKOK.items():
        assert ertek not in teljes, nev
    for minta in ("authorization_token", "postgresql://", "BEGIN RSA", "ghs_", "X-Bridge-Key", "vault_ids"):
        assert minta not in teljes
    p = ma.payloadok[0]
    assert p["resources"] == [{"type": "github_repository", "url": f"https://github.com/{REPO}",
                               "mount_path": "/workspace/repo",
                               "checkout": {"type": "commit", "sha": _git("rev-parse", "main", cwd=tavoli)}}]
    assert homokozo.ellenoriz(p) == []


def test_titkos_kivansagbol_nem_indul_munkamenet(app, mem, tavoli, tmp_path, monkeypatch):
    for k, v in TITKOK.items():
        monkeypatch.setenv(k, v)
    kid = mem.uj(forras="telegram", repo="bridge", kivansag=f"a DSN: {TITKOK['BRIDGE_PG_DSN']}")["id"]
    ma = HamisMA()
    z = _muhely(app, tavoli, ma, HamisGh(tavoli), tmp_path).kor(arnyek=False)
    assert ma.payloadok == [] and z["allapot"] == "bukott" and "titok" in z["megjegyzes"]
    assert mem.kerelem(kid)["allapot"] == "bukott"


def test_az_agens_es_a_kornyezet_szuk():
    a, k = homokozo.agens_leiras(), homokozo.kornyezet_leiras()
    assert a["model"] == "claude-opus-5-5" and "mcp_servers" not in a
    cfg = {c["name"]: c for c in a["tools"][0]["configs"]}
    assert cfg["web_fetch"]["enabled"] is False and cfg["web_search"]["enabled"] is False
    assert a["tools"][0]["default_config"]["permission_policy"] == {"type": "auto"}
    assert k["config"]["networking"] == {"type": "limited", "allow_package_managers": True, "allow_mcp_servers": False}
    p = homokozo.munkamenet(agens_id="a", kornyezet_id="e", repo=REPO, alap_sha="f" * 40, keret_usd=7.6, cim="c",
                            prompt="p", metadata={"kerelem": 1})
    assert p["budget"] == {"type": "limit", "max_list_cost": {"amount": "760", "currency": "USD"}}
    assert homokozo.ellenoriz(p, env=TITKOK) == []


# ══ 5. az alkotmány öt pontja a felhős úton ══════════════════════════════

def test_alkotmany_1_a_fo_ag_valtozatlan_es_csak_a_sajat_ag(app, mem, tavoli, tmp_path):
    main_elotte = _git("rev-parse", "main", cwd=tavoli)
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT)}), HamisGh(tavoli),
            tmp_path).kor(arnyek=False)
    assert _git("rev-parse", "main", cwd=tavoli) == main_elotte
    assert _agak(tavoli) == [f"faber/{kid}", "main"]


def test_alkotmany_2_vedett_fajlbol_nincs_ag_csak_jelentes(app, mem, tavoli, tmp_path):
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="nyisd ki a kaput")["id"]
    folt = _folt(tavoli, tmp_path, {"api_kapu.py": "KAPU = 'nyitva'\n"})
    gh = HamisGh(tavoli)
    z = _muhely(app, tavoli, HamisMA({"faber.patch": folt, "FABER_JELENTES.md": JELENTES}), gh, tmp_path) \
        .kor(arnyek=False)
    assert z["allapot"] == "bukott" and "védett fájl: api_kapu.py" in z["jelek"]
    assert gh.prk == [] and _agak(tavoli) == ["main"]
    k = mem.kerelem(kid)
    assert k["allapot"] == "bukott" and "védett" in k["megjegyzes"] and k["nonce"] is None and app.kartyak == []


def test_alkotmany_3_nincs_elo_adat_a_homokozoban(app, mem, tavoli, tmp_path, monkeypatch):
    for k, v in TITKOK.items():
        monkeypatch.setenv(k, v)
    mem.uj(forras="telegram", repo="bridge", kivansag="töröld a régi sorokat az adatbázisból")
    ma = HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT)})
    _muhely(app, tavoli, ma, HamisGh(tavoli), tmp_path).kor(arnyek=False)
    szoveg = json.dumps(ma.payloadok)
    assert "postgresql://" not in szoveg and TITKOK["BRIDGE_PG_DSN"] not in szoveg and "RAILWAY" not in szoveg
    assert "Éles titok, adatbázis és Railway nincs nálad" in homokozo.AGENS_SYSTEM
    assert not faber_or.titok_a_payloadban(ma.payloadok[0], TITKOK)


def test_alkotmany_4_a_jelentes_nem_dont_a_teszt_a_gepe(app, mem, tavoli, tmp_path):
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    hazug = "Minden teszt zöld, kész vagyok.".encode()
    z = _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT), "FABER_JELENTES.md": hazug}),
                HamisGh(tavoli, ci="failure"), tmp_path).kor(arnyek=False)
    assert z["teszt_ok"] is False and mem.kerelem(kid)["allapot"] == "bukott" and app.kartyak == []
    assert "a gépi teszt nem zöld" in mem.kerelem(kid)["megjegyzes"]


def test_alkotmany_5_gyengitett_teszt_jel_a_kartyan(app, mem, tavoli, tmp_path):
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    gyenge = {"eszkoz.py": "def osszeg(a, b):\n    return a + b\n",
              "tests/test_eszkoz.py": "from eszkoz import osszeg\n\n\ndef test_osszeg():\n    pass\n"}
    _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, gyenge), "FABER_JELENTES.md": JELENTES}),
            HamisGh(tavoli), tmp_path).kor(arnyek=False)
    k = mem.kerelem(kid)
    assert k["allapot"] == "jovahagyasra_var"
    assert "tests/test_eszkoz.py: 2 ellenőrzéssel (assert) kevesebb" in app.kartyak[0][0]


# ══ 6. a keret és a futtató ═════════════════════════════════════════════

def test_kereten_tul_nincs_munkamenet(app, mem, tavoli, tmp_path, monkeypatch):
    monkeypatch.setenv("FABER_KERET_HAVI_USD", "0.5")
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="k")["id"]
    ma = HamisMA()
    assert _muhely(app, tavoli, ma, HamisGh(tavoli), tmp_path).kor(arnyek=False) is None
    assert ma.payloadok == [] and mem.kerelem(kid)["allapot"] == "uj"


def test_futtato_felugyelet_nelkul_elutasit_es_hataridot_tart():
    ma = HamisMA(kerdes=True, fut_ennyiszer=0)
    p = homokozo.munkamenet(agens_id="a", kornyezet_id="e", repo=REPO, alap_sha="f" * 40, keret_usd=10, cim="c",
                            prompt="p", metadata={})
    e = futtato.futtat(ma, p, alszik=lambda s: None, env={})
    assert e.megtagadva == 1 and ma.kuldott[0] == {"type": "user.tool_confirmation", "tool_use_id": "sevt_k",
                                                   "result": "deny", "deny_message": futtato.MEGTAGADAS}
    assert e.vege == "end_turn" and e.koltseg_usd == pytest.approx(2.41)
    ora = iter(range(0, 10_000, 1000))
    lassu = HamisMA(fut_ennyiszer=10**6)
    e2 = futtato.futtat(lassu, p, ido_s=1500, alszik=lambda s: None, ora=lambda: next(ora), env={})
    assert {"type": "user.interrupt"} in lassu.kuldott and e2.vege == "idotullepes"


def test_folt_nelkul_nincs_valtozas_hopsznal_nem_tudta(app, mem, tavoli, tmp_path):
    kid = mem.uj(forras="hopsz", repo="bridge", kivansag="HOPSZ: x [hopsz:0123456789abcdef]",
                 alairas="0123456789abcdef")["id"]
    _muhely(app, tavoli, HamisMA({"FABER_JELENTES.md": "NEM TUDTAM, MERT: külső szolgáltatás.".encode()}),
            HamisGh(tavoli), tmp_path).kor(arnyek=False)
    k = mem.kerelem(kid)
    assert k["allapot"] == "nem_tudta" and k["jelentes"].startswith("NEM TUDTAM, MERT")


# ══ 7. az árnyék: PR igen, kártya nem, a kérelem érintetlen ════════════

def test_arnyek(app, mem, tavoli, tmp_path, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "")
    monkeypatch.setenv("FABER_ARNYEK_MUHELYEK", "bridge")
    kid = mem.uj(forras="telegram", repo="bridge", kivansag="a gépi Faber kérelme")["id"]
    gh = HamisGh(tavoli)
    z = _muhely(app, tavoli, HamisMA({"faber.patch": _folt(tavoli, tmp_path, JO_FOLT), "FABER_JELENTES.md": JELENTES}),
                gh, tmp_path).kor(arnyek=True)
    assert z["arnyek"] and z["allapot"] == "kesz" and z["pr_szam"] == 100 and z["teszt_ok"] is True
    assert gh.prk[0]["draft"] and gh.prk[0]["title"].startswith("[árnyék]")
    k = mem.kerelem(kid)
    assert k["allapot"] == "uj" and k["gazda"] == "gep" and float(k["koltseg_usd"]) == 0.0 and app.kartyak == []
    assert faber_sor.osszevetes(mem)[0]["felho"]["koltseg_usd"] == pytest.approx(2.41)


# ══ 8. az alkotmány a felhőben változatlan ═════════════════════════════

ALKOTMANY_LENYOMAT = "3a34eef2fe85ef15d01ea9e66b5347c7ddc0c84d8b3711f4c8870bfd457bbfbf"   # 12-03: munkamód 4. (csatlakozó = írni, olvasni, ellenőrizni)


def test_alkotmany_valtozatlan_masolat():
    assert muhelyek.alkotmany_lenyomat() == ALKOTMANY_LENYOMAT
    gepi = os.path.expanduser("~/faber/alkotmany.md")
    if os.path.exists(gepi):
        assert hashlib.sha256(open(gepi, "rb").read()).hexdigest() == ALKOTMANY_LENYOMAT
    p = muhely.prompt({"id": 3, "kivansag": "k", "forras": "hopsz"}, muhelyek.profil("bridge"), alap_sha="f" * 40,
                      tudas={"elerheto": True, "szoveg": "találat"})
    assert muhelyek.alkotmany() in p and "EZ AUTOMATIKUS HOPSZ-KÉRELEM" in p and "találat" in p


def test_a_felhos_kod_maga_vedett():
    for f in ("faber_sor.py", "faber_merge.py", "faber_or.py", "faber_felho/futtato.py", "faber_felho/alkotmany.md",
              ".github/workflows/faber-teszt.yml", "faber_felho/Dockerfile"):
        assert faber_or.vedett_talalat([f], muhelyek.profil("bridge")) == [f], f
