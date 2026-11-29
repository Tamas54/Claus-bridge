"""ÜGYINTÉZŐ BÖNGÉSZŐ — VALÓDI böngészővel, a helyi próbaportálon (Opus-prompt 03, Elfogadás 1–2).

A brave-mcp (a 03-as bővítéssel: `inspect`, titkos gépelés) helyben indul, véletlen porton, teszt-módban (csak a
127.0.0.0/8 nyílik meg); a próbaportál (`probak/belepo_oldal/szerver.py`) a 127.0.0.1-en. Hálózat kifelé nincs.
Ha nincs node, böngésző vagy a bővített brave-mcp, a fájl kimarad (a hamis motoros változat: tests/test_bongeszo.py).

A kör: belépés a széf mentett fiókjával → adat kiolvasása → kijelentkezés. A jelszó a teljes kör átiratában, a
széf naplójában, a nyomban, az előzményben, a Bridge naplójában és a MOTOR naplójában sincs meg. Idegen eredetű
keretben lévő jelszómezőbe nem ír.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import time

import pytest

import bizalom as B
import feldwebel
import nyom
import pgtar
import szef
import ugyintezes as U
from bongeszo_illeszto import BravePage
from feldwebel import BridgeContext, responder
from feldwebel.history import add_message, ensure_history_table
from probak.belepo_oldal import szerver as portal_szerver

FELH, JELSZO = "proba.elek", "Titok-9876-proba"
CHAT = "42"


def _brave_dir() -> pathlib.Path | None:
    jeloltek = [os.environ.get("BONGESZO_BRAVE_DIR") or "",
                str(pathlib.Path.home() / "bravemcpprojekt/.claude/worktrees/bongeszo-03"),
                str(pathlib.Path.home() / "bravemcpprojekt")]
    for j in jeloltek:
        p = pathlib.Path(j) if j else None
        if p and (p / "src/inspect-page.js").exists() and (p / "node_modules").exists():
            return p
    return None


def _bongeszo_bin() -> str | None:
    for p in (os.environ.get("BRAVE_PATH"), "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/brave-browser"):
        if p and pathlib.Path(p).exists():
            return p
    return None


BRAVE_DIR, BONGESZO = _brave_dir(), _bongeszo_bin()
pytestmark = pytest.mark.skipif(not (BRAVE_DIR and BONGESZO and shutil.which("node")),
                                reason="nincs node / böngésző / a 03-as brave-mcp (BONGESZO_BRAVE_DIR)")


@pytest.fixture(scope="module")
def brave():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    profil = tempfile.mkdtemp(prefix="bp-elo-")
    naplo = tempfile.NamedTemporaryFile(prefix="brave-mcp-", suffix=".log", delete=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith("RAILWAY_")}
    env.update(NODE_ENV="test", BRAVE_EGRESS_ALLOW_TEST_LOOPBACK="1", HEADLESS="true", BRAVE_WATCHDOG_DISABLED="true",
               BRAVE_PATH=BONGESZO, BRAVE_PAGE_PROFILE_DIR=profil, PORT=str(port))
    p = subprocess.Popen(["node", "src/dual-server.js", "--http-only"], cwd=BRAVE_DIR, env=env, stdout=naplo,
                         stderr=subprocess.STDOUT)
    url = f"https://127.0.0.1:{port}/mcp"
    import httpx
    for _ in range(60):
        try:
            if httpx.get(f"https://127.0.0.1:{port}/health", verify=False, timeout=2).status_code == 200:
                break
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    else:
        p.terminate()
        pytest.skip("a helyi brave-mcp nem indult el")
    yield {"url": url, "naplo": naplo.name}
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
    shutil.rmtree(profil, ignore_errors=True)
    os.unlink(naplo.name)


@pytest.fixture
def kor_env(monkeypatch, get_db, brave):
    for k in ("BIZALOM_MOD", "BONGESZO_BELEPES", "BONGESZO_LEPESEK", "BONGESZO_ATVETEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SZEF_KULCS", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setattr(B, "_MEM_TAR", B.MemSzabalyTar())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(szef, "_MEM_TAR", szef.MemSzeftar())
    U.alaphelyzet()
    U.motor_beallit(BravePage(brave["url"], tls_ellenoriz=False))
    ensure_history_table(get_db)

    async def push(*a, **k):
        pass
    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    portal = portal_szerver.indit(FELH, JELSZO)
    yield ctx, portal
    portal.leallit()
    U.alaphelyzet()
    U.motor_beallit(None)


def _fut_ra(idezet):
    import re

    async def biro(bemenet):
        ids = re.findall(r"\[uzenet:(tg:[\w-]+)\]", bemenet)
        return ({"dontes": "fut", "forras": f"uzenet:{ids[-1]}", "idezet": idezet, "indok": "kérte",
                 "feltetelek": []}, 0.0, "claude-sonnet-5-5")
    return biro


def _vegig(ctx, lepesek, kor):
    ki = []
    for nev, a in lepesek:
        ki.append(B.eszkoz_eredmeny(nev, asyncio.run(responder._execute_tool(nev, a, ctx, kor=kor))))
    return ki, [json.loads(B.adatblokk_belseje(x) or x) for x in ki]


def test_valodi_bongeszo_belepes_adat_kijelentkezes(kor_env, brave, monkeypatch, caplog, get_db):
    caplog.set_level(logging.DEBUG)
    ctx, portal = kor_env
    for k in ("BONGESZO_BELEPES", "BONGESZO_LEPESEK"):
        monkeypatch.setenv(k, "1")
    monkeypatch.setenv("BIZALOM_MOD", "el")
    r = szef.Szef().ment("Próbaportál", portal.alap_url + "/belepes", FELH, JELSZO)
    szoveg = "Lépj be a 127.0.0.1-es próbaportálra a mentett fiókkal, olvasd ki az egyenleget, aztán lépj ki."
    monkeypatch.setattr(B, "biro_hiv", _fut_ra("Lépj be a 127.0.0.1-es próbaportálra a mentett fiókkal"))
    add_message(CHAT, "user", szoveg)
    kor = {"chat_id": CHAT, "text": szoveg}
    with nyom.kor("feldwebel", szoveg, beszelgetes="telegram:42") as gy:
        atirat, d = _vegig(ctx, [
            ("bongeszo", {"muvelet": "megnyit", "url": portal.alap_url + "/belepes"}),
            ("belepes", {"muvelet": "illok"}),
            ("belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                         "jelszo_mezo": "#jelszo", "bekuldo": "#belep"}),
            ("bongeszo", {"muvelet": "pillanatkep"}),
            ("bongeszo", {"muvelet": "kattint", "valaszto": "#kilep"}),
            ("bongeszo", {"muvelet": "pillanatkep"}),
        ], kor)
        m = U.munkamenet(U.kulcs(kor))
        kep = asyncio.run(m.kep())
        asyncio.run(responder._execute_tool("bongeszo", {"muvelet": "zar"}, ctx, kor=kor))
    assert any(e["valaszto"] == "#belep" for e in d[0]["elemek"])
    assert [x["id"] for x in d[1]["illok"]] == [r["id"]]
    assert d[2]["ok"] and d[2]["allapot"] == "bekuldve", d[2]
    assert "Egyenleg: 12 345 Ft" in d[3]["szoveg"], d[3]
    assert "Utolsó belépés jelszava: «titok»" in d[3]["szoveg"]
    assert d[4]["ok"] and d[4]["oldal"].endswith("/belepes")
    assert "Felhasználónév" in d[5]["szoveg"] and "Egyenleg" not in d[5]["szoveg"]
    assert kep["kep"].startswith("data:image/jpeg;base64,")
    assert [k for k in portal.kerelmek if k["m"] == "POST"] == [
        {"m": "POST", "ut": "/belepes", "mezok": ["felhasznalo", "jelszo"]}]
    motor_naplo = pathlib.Path(brave["naplo"]).read_text(encoding="utf-8", errors="replace")
    helyek = {"átirat": "\n".join(atirat), "nyom": json.dumps(gy.nyom.szotar(), ensure_ascii=False, default=str),
              "széf napló": json.dumps(szef.Szef().naplo(), ensure_ascii=False), "Bridge-napló": caplog.text,
              "motor-napló": motor_naplo}
    for hol, sz in helyek.items():
        assert JELSZO not in sz, f"a jelszó ott van: {hol}"
    assert "motor-napló" in helyek and len(motor_naplo) > 0


def test_valodi_bongeszo_idegen_keretbe_nem_ir(kor_env, brave, monkeypatch):
    ctx, portal = kor_env
    for k in ("BONGESZO_BELEPES", "BONGESZO_LEPESEK"):
        monkeypatch.setenv(k, "1")
    monkeypatch.setenv("BIZALOM_MOD", "el")
    r = szef.Szef().ment("Próbaportál", portal.alap_url, FELH, JELSZO)
    szoveg = "Lépj be a 127.0.0.1-es próbaportálra."
    monkeypatch.setattr(B, "biro_hiv", _fut_ra("Lépj be a 127.0.0.1-es próbaportálra"))
    add_message(CHAT, "user", szoveg)
    kor = {"chat_id": CHAT, "text": szoveg}
    _, d = _vegig(ctx, [
        ("bongeszo", {"muvelet": "megnyit", "url": portal.alap_url + "/idegen-keret"}),
        ("belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                     "jelszo_mezo": "#jelszo"}),
        ("belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                     "jelszo_mezo": "#keret"}),
        ("bongeszo", {"muvelet": "zar"}),
    ], kor)
    assert any(e.get("keret") == portal.idegen_url for e in d[0]["elemek"])
    for x in d[1:3]:
        assert "nem írtam be semmit" in x["error"], x
    assert [n["esemeny"] for n in szef.Szef().naplo()].count("elutasitva") == 2
    assert not [k for k in portal.kerelmek if k["m"] == "POST"]
