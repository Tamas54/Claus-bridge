"""
AZ ANONIM KAPU — 2026-12-12.

A `_enforce` caller nélküli ága 2026-08-30 óta fail-open volt, Kommandant-
döntéssel: vakon nem zárunk, előbb a napló nevezze meg a valódi hívókat. A
Railway-napló teljes megőrzési ablaka (2026-11-22 → 12-12) megnevezte őket:
a 7630 anonim hívásból 7604 a Bridge SAJÁT capture-hurka volt
(`_capture_loop` → `capture_gmail_poll` / `capture_calendar_poll`, caller
nélkül), a maradék 26 egy-egy Claude-munkamenet a claude.ai-csatlakozón,
amelyik kihagyta a `caller`-t.

Ezek a tesztek három dolgot mérnek:
  1. a kapcsolót (`ANON_KAPU`): "log" = a mai viselkedés, "zar" = tiltás;
  2. az őrt: a kódban egyetlen belső hívóhely se hívjon `_enforce`-os toolt
     azonosító nélkül (a capture-hurok hibája ne jöhessen vissza);
  3. a recept-futtatást: az anonim `execute_recipe` eddig a számlálót is
     megkerülte — most ugyanazon a kapcsolón megy át.

Mérési elv (a ház szabálya): minden állítás mellé szabotázs — az őrt a régi,
hibás kódon is lefuttatjuk, és pirosnak kell lennie.
"""

import ast
import json
import logging
import os

import pytest

import anon_kapu
import permissions
from plugins import recipes as recipes_plugin

GYOKER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _olvas(rel: str) -> str:
    with open(os.path.join(GYOKER, rel), encoding="utf-8") as fh:
        return fh.read()


def _kivag() -> dict:
    """A VALÓDI `_enforce` a server.py forrásából. A server.py importja
    mellékhatásos (init_db, szálak) — a ház mintája szerint kivágjuk és
    FUTTATJUK; a kapcsoló a valódi `anon_kapu` modul."""
    tree = ast.parse(_olvas("server.py"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_enforce")
    ns = {
        "json": json,
        "anon_kapu": anon_kapu,
        "is_core_instance": permissions.is_core_instance,
        "check_permission": permissions.check_permission,
        "PermissionDeniedError": permissions.PermissionDeniedError,
        "logger": logging.getLogger("test.anon_kapu"),
        "_ANON_CALL_COUNTS": {},
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<server.py>", "exec"), ns)
    return ns


@pytest.fixture
def ns(monkeypatch):
    monkeypatch.delenv("ANON_KAPU", raising=False)
    return _kivag()


# ===========================================================================
# 1. A KAPCSOLÓ
# ===========================================================================

@pytest.mark.parametrize("ertek,mod", [
    (None, "log"), ("", "log"), ("log", "log"), ("LOG", "log"),
    ("nyitva", "log"), ("elírás", "log"),
    ("zar", "zar"), ("ZAR", "zar"), (" zár ", "zar"), ("1", "zar"),
])
def test_a_mod_ertelmezese(ns, monkeypatch, ertek, mod):
    if ertek is None:
        monkeypatch.delenv("ANON_KAPU", raising=False)
    else:
        monkeypatch.setenv("ANON_KAPU", ertek)
    assert anon_kapu.mod() == mod


def test_log_mod_atenged_de_szamol_es_naploz(ns, caplog):
    """Az alap a MAI viselkedés: a telepítés önmagában senkit nem zár ki."""
    caplog.set_level(logging.WARNING, logger="test.anon_kapu")
    assert ns["_enforce"]("", "get_status") is None
    assert ns["_enforce"]("", "get_status") is None
    assert ns["_ANON_CALL_COUNTS"]["get_status"] == 2
    assert "ANONIM HÍVÁS (caller nélkül): tool=get_status" in caplog.text
    assert "ÁTENGEDI" in caplog.text


def test_zar_mod_elutasit_szamol_es_naploz(ns, monkeypatch, caplog):
    monkeypatch.setenv("ANON_KAPU", "zar")
    caplog.set_level(logging.WARNING, logger="test.anon_kapu")
    out = ns["_enforce"]("", "read_messages")
    assert out is not None, "zárt módban az anonim hívás átment"
    d = json.loads(out)
    assert d["status"] == "denied"
    assert d["reason_code"] == "anonymous_caller"
    assert "caller" in d["error"], "a hibaüzenet mondja meg, mit kell pótolni"
    assert ns["_ANON_CALL_COUNTS"]["read_messages"] == 1, "a tiltott hívás is számít"
    assert "ANONIM HÍVÁS ELUTASÍTVA" in caplog.text


def test_zar_mod_a_nevesitett_hivo_utja_valtozatlan(ns, monkeypatch):
    """A kapcsoló CSAK az üres callert érinti: a core átmegy, az ismeretlen
    név ugyanúgy „Unbekannter Soldat", és egyik sem számít anonimnak."""
    monkeypatch.setenv("ANON_KAPU", "zar")
    assert ns["_enforce"]("cli-claus", "read_messages") is None
    assert ns["_enforce"]("feldwebel", "capture_gmail_poll") is None
    tiltva = json.loads(ns["_enforce"]("nincs-ilyen-instance-9f8e", "read_messages"))
    assert tiltva["status"] == "denied"
    assert "VERWEIGERT" in tiltva["error"]
    assert ns["_ANON_CALL_COUNTS"] == {}


def test_zar_mod_a_nyilvanos_lista_atenged(ns, monkeypatch):
    """A mechanizmus mérése: ami a listán van, zárt módban is átmegy (és
    számít). A valódi lista üres — ezt a következő teszt őrzi."""
    monkeypatch.setenv("ANON_KAPU", "zar")
    monkeypatch.setattr(anon_kapu, "NYILVANOS", frozenset({"proba_tool"}))
    assert ns["_enforce"]("", "proba_tool") is None
    assert ns["_ANON_CALL_COUNTS"]["proba_tool"] == 1
    assert ns["_enforce"]("", "masik_tool") is not None


def test_a_nyilvanos_lista_a_bizonyitek_szerint_ures():
    """2026-11-22 → 12-12: egyetlen `_enforce`-os toolnak sem volt névtelen
    jogos hívója. Ha ide új elem kerül, az mérés alapján, tudatosan történjen
    — ez a teszt ezért bukik minden bővítésre."""
    assert anon_kapu.NYILVANOS == frozenset()


def test_a_gepi_jel_ascii():
    """A gépi jel (mód, reason_code) ASCII — a json.dumps ne veszítse el."""
    d = json.loads(anon_kapu.elutasitas("x"))
    assert d["reason_code"].isascii() and anon_kapu.mod().isascii()


# ===========================================================================
# 2. AZ ŐR: belső hívóhely nem hív kapus toolt azonosító nélkül
# ===========================================================================

def _kapus_fuggvenyek(src: str) -> dict[str, tuple[str, int]]:
    """{függvénynév: (azonosító-paraméter, pozíciója)} minden függvényre,
    amelyik `_enforce(<paraméter>, "<tool>")`-t hív."""
    ki = {}
    for n in ast.walk(ast.parse(src)):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for c in ast.walk(n):
            if (isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                    and c.func.id == "_enforce" and c.args and isinstance(c.args[0], ast.Name)):
                par = c.args[0].id
                nevek = [a.arg for a in n.args.args]
                ki[n.name] = (par, nevek.index(par) if par in nevek else -1)
    return ki


def _azonosito_nelkuli_hivasok(src: str, kapus: dict, *, csak_ctx: bool) -> list[tuple[int, str]]:
    """Azok a hívások, amelyek kapus toolt hívnak az azonosító-paraméter
    nélkül (vagy üres string-literállal). `csak_ctx`: a `ctx.<tool>(…)` alak
    (Feldwebel/pluginok), különben a puszta `<tool>(…)` (server.py)."""
    rossz = []
    for c in ast.walk(ast.parse(src)):
        if not isinstance(c, ast.Call):
            continue
        if csak_ctx:
            if not (isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)
                    and c.func.value.id == "ctx"):
                continue
            nev = c.func.attr
        else:
            if not isinstance(c.func, ast.Name):
                continue
            nev = c.func.id
        if nev not in kapus:
            continue
        par, poz = kapus[nev]
        ertek = next((k.value for k in c.keywords if k.arg == par), None)
        if ertek is None and 0 <= poz < len(c.args):
            ertek = c.args[poz]
        if ertek is None and any(k.arg is None for k in c.keywords):
            continue                    # **kwargs — statikusan nem dönthető el
        if ertek is None or (isinstance(ertek, ast.Constant) and not ertek.value):
            rossz.append((c.lineno, nev))
    return rossz


def _belso_forrasok():
    yield "server.py", _olvas("server.py"), False
    for mappa in ("feldwebel", "plugins"):
        for f in sorted(os.listdir(os.path.join(GYOKER, mappa))):
            if f.endswith(".py"):
                yield f"{mappa}/{f}", _olvas(f"{mappa}/{f}"), True


def test_a_meroeszkoz_megtalalja_a_kapus_toolokat():
    kapus = _kapus_fuggvenyek(_olvas("server.py"))
    assert kapus["capture_gmail_poll"] == ("caller", 1)
    assert kapus["capture_calendar_poll"] == ("caller", 0)
    assert kapus["send_message"][0] == "sender"
    assert kapus["read_new"][0] == "instance"
    assert len(kapus) >= 30


def test_szabotazs_a_regi_capture_hurok_pirosra_valt():
    """HITELESÍTÉS: a 12-12 előtti hurok (caller nélkül) — az őrnek ezt
    látnia kell, különben az alábbi zöld teszt semmit nem bizonyít."""
    kapus = _kapus_fuggvenyek(_olvas("server.py"))
    regi = ("async def _capture_loop():\n"
            "    await capture_gmail_poll()\n"
            "    await capture_calendar_poll(caller='')\n"
            "    await capture_gmail_poll(5, 'feldwebel')\n")
    assert _azonosito_nelkuli_hivasok(regi, kapus, csak_ctx=False) == [
        (2, "capture_gmail_poll"), (3, "capture_calendar_poll")]
    ctx_regi = "async def f(ctx):\n    await ctx.capture_gmail_poll()\n"
    assert _azonosito_nelkuli_hivasok(ctx_regi, kapus, csak_ctx=True) == [(2, "capture_gmail_poll")]


def test_belso_hivohely_nem_hiv_kapus_toolt_azonosito_nelkul():
    """Zárt módban az ilyen hívás CSENDBEN elbukna (a capture-hurok
    `except`-je elnyeli) — ezért itt, a kódban kell megfogni."""
    kapus = _kapus_fuggvenyek(_olvas("server.py"))
    rossz = []
    for rel, src, csak_ctx in _belso_forrasok():
        rossz += [f"{rel}:{sor} {nev}()" for sor, nev in
                  _azonosito_nelkuli_hivasok(src, kapus, csak_ctx=csak_ctx)]
    assert rossz == [], "kapus tool azonosító nélkül hívva: " + ", ".join(rossz)


# ===========================================================================
# 3. A RECEPT-FUTTATÁS ugyanazon a kapcsolón
# ===========================================================================

def _deps(ns):
    return {"enforce_func": ns["_enforce"]}


@pytest.mark.parametrize("hivo", ["", "unknown"])
def test_anonim_recept_futtatas_log_modban_atmegy_es_szamit(ns, hivo):
    """Eddig nemán ment át: a számláló sem látta. Most látja."""
    assert recipes_plugin._gate(_deps(ns), "execute_recipe", hivo, "", mutating=False) is None
    assert ns["_ANON_CALL_COUNTS"]["execute_recipe"] == 1


@pytest.mark.parametrize("hivo", ["", "unknown"])
def test_anonim_recept_futtatas_zar_modban_tiltva(ns, monkeypatch, hivo):
    monkeypatch.setenv("ANON_KAPU", "zar")
    out = recipes_plugin._gate(_deps(ns), "execute_recipe", hivo, "", mutating=False)
    assert out is not None
    assert json.loads(out)["reason_code"] == "anonymous_caller"


def test_nevesitett_recept_futtatas_zar_modban_is_atmegy(ns, monkeypatch):
    monkeypatch.setenv("ANON_KAPU", "zar")
    assert recipes_plugin._gate(_deps(ns), "execute_recipe", "kommandant", "", mutating=False) is None
    assert ns["_ANON_CALL_COUNTS"] == {}


def test_az_iro_ige_anonim_hivoja_modtol_fuggetlenul_tiltva(ns, monkeypatch):
    """A 08-29-i recept-kapu változatlan: az író igét a log mód sem nyitja."""
    for mod in ("log", "zar"):
        monkeypatch.setenv("ANON_KAPU", mod)
        out = recipes_plugin._gate(_deps(ns), "create_recipe", "", "", mutating=True)
        assert json.loads(out)["reason_code"] == "anonymous_caller"
