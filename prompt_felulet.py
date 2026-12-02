# Forrás: hermes-agent scripts/ci/prompt_surface.py + tests/ci/test_prompt_surface.py @ 90f5ed2 (MIT) — a módszer (gyermekfolyamat rögzített környezettel, pillanatkép, összevetés) a Hermesé; a felületek a Feldwebel és a Leutnant, a renderelés a respond() első kérése.
"""PROMPT-FELÜLET (2026-12-02, Hermes 4. hullám) — a Feldwebel és a Leutnant rendszerpromptja és eszközlistája
pillanatképként rögzítve; a változás elbuktatja a tesztet, amíg egy paranccsal újra nem rögzítik.

MIÉRT
-----
Egy egysoros kódváltozás átírhatja, amit a modell az első üzenet előtt olvas (egy útmutató a magba kerül, egy kategória
új eszközt kap, egy leírás hosszabb lesz), és a diffben ez nem látszik. Valós esetek:
  * 11-23 (2232322, 8c7a7b9): a Feldwebel üzenetenként 49 775 tokent küldött (45 eszköz 17,2k + rendszerszöveg 32k),
    és üzenetek között semmi nem jött cache-ből — a Kommandant: „Túl sokba kerül a futás… Valami tényleg nem oké.”
  * 12-01 (622e81c, web-Claus #3153): egy ai_query-adatkontextus 119 ezer tokenes promptot adott (230 s, időtúllépés).
A Hermes ugyanezt őrzi (`tests/ci/test_prompt_surface.py`): a rendszerprompt vagy a `tools[]` változása bukik, amíg a
pillanatkép nincs újra rögzítve, és így a változás valódi prompt-szövegként és sémaként jelenik meg az átnézésben.

HOGYAN
------
  * A renderelés a VALÓDI kódon megy: a `responder.respond()` (a Leutnantnál a `leutnant.respond()`) első kérését egy
    hamis kapu elkapja, és az `llm_kapu.fordit_keres` Anthropic-alakra fordítja — pontosan ez megy ki.
  * Gyermekfolyamatban, rögzített környezettel (a Hermes mintája): hálózat nincs, a kulcs hamis, a DB üres (null DB:
    a stabil rész nem függ az előzménytől), a külső MCP-szerverek eszközlistája üres (élőben jönne), a futár
    bekötöttnek számít (minden eszköz látszik). Így a gép és a CI ugyanazt a bájtsort adja.
  * A pillanatkép: `tests/fixtures/prompt_felulet/` — szerepenként a rendszerszöveg (`<szerep>.rendszer.txt`), az
    eszközök sorrendben, teljes sémával (`<szerep>.eszkozok.json`), és a jegyzék (`felulet.json`: becsült tokenek,
    a mag és a halasztott eszközök neve, sorrendben).

ÚJRARÖGZÍTÉS (egy parancs, a repó gyökeréből — a kimenete a változás összefoglalója, ez megy a jelentésbe):
    ~/Claus/claus-bridge-mcp/.venv/bin/python prompt_felulet.py rogzit
Összevetés két pillanatkép között: `prompt_felulet.py diff <régi mappa> <új mappa>`.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

GYOKER = Path(__file__).resolve().parent
PILLANATKEP = GYOKER / "tests" / "fixtures" / "prompt_felulet"
JEGYZEK = "felulet.json"
#: az eszközlista egyszer (az első szerepé); a szerep saját fájlt csak akkor kap, ha az övé más
KOZOS_ESZKOZOK = "eszkozok.json"
SZEREPEK = ("feldwebel", "leutnant")
#: a tipikus első üzenet (test_karcsu TIPIKUS["forint"]) — előtöltés nélkül: a stabil előtag
UZENET = "mi a helyzet a forinttal?"
MODELL = "claude-sonnet-5-5"
#: a magyar rendszerszöveg mért aránya 1,87 karakter/token, az eszköz-JSON-é 2,05 (test_karcsu) — óvatosan
SZOVEG_OSZTO = 1.85
ESZKOZ_OSZTO = 2.0
#: az újrarögzítés egy parancsa (a repó gyökeréből)
UJRAROGZITES = "~/Claus/claus-bridge-mcp/.venv/bin/python prompt_felulet.py rogzit"


# ══ 1. A RENDERELÉS (a gyermekfolyamatban fut) ═════════════════════════════════════════════════════════════════

class _UresKurzor:
    lastrowid = 0
    rowcount = 0
    description = None

    def fetchall(self):
        return []

    def fetchone(self):
        return None

    def fetchmany(self, *_a):
        return []

    def __iter__(self):
        return iter(())


class UresDB:
    """Üres adatbázis-kapcsolat (a régi `get_db` felülete, tárolás nélkül): minden lekérdezés üres, minden írás semmi.
    A stabil prompt-rész nem függ az előzménytől és a feladatoktól — a renderelés így determinisztikus."""

    row_factory = None

    def execute(self, *_a, **_k):
        return _UresKurzor()

    executemany = executescript = execute

    def cursor(self):
        return self

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _rendszer_szoveg(system) -> str:
    if isinstance(system, list):
        return "\n\n".join(f"===== blokk {i + 1}{' (cache: ' + b['cache_control'].get('ttl', 'igen') + ')' if b.get('cache_control') else ''} =====\n{b.get('text', '')}"
                           for i, b in enumerate(system) if isinstance(b, dict))
    return str(system or "")


RENDER_KULCS = "sk-ant-prompt-felulet-render"
ROGZITETT_MOST = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)


class _RogzitettIdo(datetime):
    """`datetime`, amelynek a `now()`-ja a rögzített pillanat (a kért időzónában)."""

    @classmethod
    def now(cls, tz=None):
        return ROGZITETT_MOST.astimezone(tz) if tz else ROGZITETT_MOST.replace(tzinfo=None)


def rogzitett_kornyezet() -> ExitStack:
    """A renderelés rögzített bemenetei (a Hermes `_pin_environment`-je): minden, ami gépenként vagy időben más."""
    import feldwebel as fw
    import futar_kliens
    import kulso_mcp
    from feldwebel import BridgeContext, responder
    st = ExitStack()

    async def push(_):
        return None

    async def kulso():
        return [kulso_mcp.eszkoz_definicio(n, []) for n in kulso_mcp.SZERVEREK]

    async def felvett():
        return []
    st.enter_context(mock.patch.object(fw, "_ctx", BridgeContext(telegram_push=push, get_db=UresDB)))
    st.enter_context(mock.patch.object(responder, "_kulso_eszkozok", kulso))
    st.enter_context(mock.patch.object(responder, "_felvett_eszkozok", felvett))
    st.enter_context(mock.patch.object(responder, "_rag_top", lambda q, n=3: []))
    st.enter_context(mock.patch.object(futar_kliens, "bekotve", lambda: True))
    # a Hermes FIXED_NOW-ja: a pillanatkép dátuma a rendszerblokkban van — rögzített óra
    st.enter_context(mock.patch.object(responder, "datetime", _RogzitettIdo))
    # a Claude-elérhetőség (python_futtatas, a Leutnant) kulcsot néz — hamis kulcs, hálózat úgysincs
    st.enter_context(mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": RENDER_KULCS}))
    return st


async def _elkap(szerep: str) -> dict:
    """A szerep első kérése, ahogy a kapuhoz érkezik, Anthropic-alakra fordítva: {rendszer, eszkozok}."""
    import feldwebel as fw
    import llm_kapu
    elkapott: list[dict] = []
    valasz = {"model": MODELL, "choices": [{"finish_reason": "stop", "message": {"role": "assistant",
                                                                                 "content": "Rendben."}}]}

    async def kapu(payload, purpose=""):
        elkapott.append(json.loads(json.dumps(payload, ensure_ascii=False, default=str)))
        return valasz, None, []

    async def claude(payload, *, purpose="", **_k):
        return await kapu(payload, purpose)
    with mock.patch.object(fw._ctx, "llm_chat", kapu), mock.patch.object(llm_kapu, "chat", claude):
        if szerep == "leutnant":
            import leutnant
            await leutnant.respond(UZENET, "42")
        else:
            from feldwebel import responder
            await responder.respond(UZENET, "42")
    if not elkapott:
        raise RuntimeError(f"a(z) {szerep} nem küldött kérést")
    kw, _ = llm_kapu.fordit_keres(elkapott[0], modell=MODELL, effort="low", fallbacks=False)
    return {"rendszer": _rendszer_szoveg(kw.get("system")), "eszkozok": list(kw.get("tools") or [])}


def kirajzol_itt() -> dict:
    """A felületek a MOSTANI folyamatban (a hívó gondoskodik a környezetről — a teszt a pytest őrei alatt hívja)."""
    with rogzitett_kornyezet():
        return {sz: asyncio.run(_elkap(sz)) for sz in SZEREPEK}


def ir(cel: Path, feluletek: dict) -> None:
    """A pillanatkép fájljai (LF, UTF-8, rendezett kulcsok — a diff soronként olvasható)."""
    cel.mkdir(parents=True, exist_ok=True)
    jegyzek = {}
    kozos = json.dumps(feluletek[SZEREPEK[0]]["eszkozok"], indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    (cel / KOZOS_ESZKOZOK).write_text(kozos, encoding="utf-8", newline="\n")
    for sz, f in feluletek.items():
        (cel / f"{sz}.rendszer.txt").write_text(f["rendszer"] + "\n", encoding="utf-8", newline="\n")
        sajat = json.dumps(f["eszkozok"], indent=1, sort_keys=True, ensure_ascii=False) + "\n"
        if sajat != kozos:          # egy eszköz-változás egy hunk az átnézésben, nem szerepenként egy (a Hermes mintája)
            (cel / f"{sz}.eszkozok.json").write_text(sajat, encoding="utf-8", newline="\n")
        mag = [e["name"] for e in f["eszkozok"] if not e.get("defer_loading")]
        jegyzek[sz] = {
            "rendszer_kar": len(f["rendszer"]), "rendszer_token": int(len(f["rendszer"]) / SZOVEG_OSZTO),
            "mag_eszkoz_token": int(len(json.dumps([e for e in f["eszkozok"] if not e.get("defer_loading")],
                                                   ensure_ascii=False)) / ESZKOZ_OSZTO),
            "eszkoz_db": len(f["eszkozok"]), "mag": mag,
            "halasztott": [e["name"] for e in f["eszkozok"] if e.get("defer_loading")]}
    (cel / JEGYZEK).write_text(json.dumps(jegyzek, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                               encoding="utf-8", newline="\n")


def _blokkolt_halozat() -> None:
    import socket

    def tilos(*_a, **_k):
        raise OSError("a prompt-felület renderelése alatt nincs hálózat")
    socket.socket.connect = tilos              # type: ignore[method-assign]
    socket.create_connection = tilos           # type: ignore[assignment]
    socket.getaddrinfo = tilos                 # type: ignore[assignment]


def _gyerek(cel: Path) -> int:
    sys.path.insert(0, str(GYOKER))
    _blokkolt_halozat()
    import logging
    logging.disable(logging.CRITICAL)
    ir(cel, kirajzol_itt())
    return 0


# Ami a gyermek környezetébe megy (a többi változó — kulcs, DSN, kapcsoló — nem): a renderelés így gépfüggetlen.
def _gyerek_env(otthon: Path) -> dict:
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(otthon), "TZ": "UTC", "LANG": "C.UTF-8",
            "PYTHONHASHSEED": "0", "PYTHONPATH": str(GYOKER), "PYTHONDONTWRITEBYTECODE": "1",
            "BRIDGE_DB_PATH": str(otthon / "render.db"), "BRIDGE_CRON": "0", "TMPDIR": str(otthon),
            "ANTHROPIC_API_KEY": RENDER_KULCS,
            # a venv a felhasználói site-packages-re is épít (include-system-site-packages): az a HOME-ból jönne
            "PYTHONUSERBASE": __import__("site").getuserbase()}


def kirajzol(cel: Path) -> int:
    """A felületek egy FRISS gyermekfolyamatban, rögzített környezettel, a `cel` mappába."""
    with tempfile.TemporaryDirectory(prefix="prompt-felulet-") as tmp:
        otthon = Path(tmp).resolve() / "otthon"
        otthon.mkdir()
        kesz = Path(tmp) / "ki"
        p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "_gyerek", str(kesz)],
                           env=_gyerek_env(otthon), cwd=str(otthon), capture_output=True, text=True, encoding="utf-8",
                           timeout=600, check=False)
        if p.returncode != 0:
            sys.stderr.write(p.stderr[-6000:])
            return p.returncode
        if cel.exists():
            shutil.rmtree(cel)
        shutil.copytree(kesz, cel)
    return 0


# ══ 2. AZ ÖSSZEVETÉS (a Hermes `summarize`-a, magyarul) ═══════════════════════════════════════════════════════

def _betolt(mappa: Path) -> tuple[dict, dict, dict]:
    if not (mappa / JEGYZEK).exists():
        return {}, {}, {}
    j = json.loads((mappa / JEGYZEK).read_text(encoding="utf-8"))
    r = {sz: (mappa / f"{sz}.rendszer.txt").read_text(encoding="utf-8") for sz in j}
    e = {sz: json.loads(((mappa / f"{sz}.eszkozok.json") if (mappa / f"{sz}.eszkozok.json").exists()
                         else (mappa / KOZOS_ESZKOZOK)).read_text(encoding="utf-8")) for sz in j}
    return j, r, e


def _tok(x) -> int:
    return int(len(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, sort_keys=True)) / SZOVEG_OSZTO)


def _eszkoz_valtozas(regi: list, uj: list) -> list[str]:
    rn, un = {e["name"]: e for e in regi}, {e["name"]: e for e in uj}
    ki = [f"- `{n}` ÚJ ({_tok(un[n])} tok{', halasztva' if un[n].get('defer_loading') else ', a MAGBAN'})"
          for n in un if n not in rn]
    ki += [f"- `{n}` KIVÉVE" for n in rn if n not in un]
    for n in [x for x in un if x in rn]:
        a, b = rn[n], un[n]
        if a == b:
            continue
        reszek = []
        if a.get("description") != b.get("description"):
            reszek.append(f"leírás {_tok(b.get('description', '')) - _tok(a.get('description', '')):+d} tok")
        ap = (a.get("input_schema") or {}).get("properties") or {}
        bp = (b.get("input_schema") or {}).get("properties") or {}
        if sorted(set(bp) - set(ap)):
            reszek.append("új paraméter: " + ", ".join(f"`{p}`" for p in sorted(set(bp) - set(ap))))
        if sorted(set(ap) - set(bp)):
            reszek.append("kivett paraméter: " + ", ".join(f"`{p}`" for p in sorted(set(ap) - set(bp))))
        if sorted(p for p in set(ap) & set(bp) if ap[p] != bp[p]):
            reszek.append("változott paraméter: " + ", ".join(f"`{p}`" for p in sorted(p for p in set(ap) & set(bp)
                                                                                        if ap[p] != bp[p])))
        if bool(a.get("defer_loading")) != bool(b.get("defer_loading")):
            reszek.append("a MAGBA került" if not b.get("defer_loading") else "halasztott lett")
        ki.append(f"- `{n}`: " + ("; ".join(reszek) or "séma változott"))
    kozos_r = [n for n in rn if n in un]
    kozos_u = [n for n in un if n in rn]
    if kozos_r != kozos_u:
        ki.append("- a SORREND változott (a prompt-cache egyben maradásához a sorrend számít)")
    return ki


def osszevet(regi_mappa: Path, uj_mappa: Path, sor_plafon: int = 80) -> str:
    """A változás összefoglalója (üres szöveg: a két felület azonos)."""
    rj, rr, re_ = _betolt(regi_mappa)
    uj, ur, ue = _betolt(uj_mappa)
    if not rj and uj:
        return f"A prompt-felület pillanatképe most készül: {', '.join(sorted(uj))}.\n"
    sorok = []
    for sz in sorted(set(rj) | set(uj)):
        if rr.get(sz) == ur.get(sz) and re_.get(sz) == ue.get(sz):
            continue
        a, b = rj.get(sz, {}), uj.get(sz, {})
        sorok.append(f"## {sz}: rendszerszöveg {a.get('rendszer_token', 0)}→{b.get('rendszer_token', 0)} tok "
                     f"({b.get('rendszer_token', 0) - a.get('rendszer_token', 0):+d}); mag-eszközök "
                     f"{a.get('mag_eszkoz_token', 0)}→{b.get('mag_eszkoz_token', 0)} tok; eszközök "
                     f"{a.get('eszkoz_db', 0)}→{b.get('eszkoz_db', 0)} db")
        if rr.get(sz) != ur.get(sz):
            hunk = [x for x in difflib.unified_diff((rr.get(sz) or "").splitlines(), (ur.get(sz) or "").splitlines(),
                                                    lineterm="", n=1) if not x.startswith(("---", "+++"))]
            if len(hunk) > sor_plafon:
                hunk = hunk[:sor_plafon] + [f"… még {len(hunk) - sor_plafon} sor"]
            sorok += ["### rendszerszöveg", *hunk]
        if re_.get(sz) != ue.get(sz):
            sorok += ["### eszközök", *_eszkoz_valtozas(re_.get(sz) or [], ue.get(sz) or [])]
        sorok.append("")
    return "\n".join(sorok).rstrip() + "\n" if sorok else ""


def rogzit(cel: Path = PILLANATKEP) -> int:
    """Újrarögzítés: renderel, kiírja a változás összefoglalóját (a jelentésbe), és felülírja a pillanatképet."""
    with tempfile.TemporaryDirectory(prefix="prompt-felulet-uj-") as tmp:
        uj = Path(tmp) / "uj"
        k = kirajzol(uj)
        if k:
            return k
        print(osszevet(cel, uj) or "A prompt-felület változatlan.")
        if cel.exists():
            shutil.rmtree(cel)
        shutil.copytree(uj, cel)
    print(f"rögzítve: {cel.relative_to(GYOKER) if cel.is_relative_to(GYOKER) else cel}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    al = p.add_subparsers(dest="parancs", required=True)
    r = al.add_parser("rogzit", help="a pillanatkép újrarögzítése (alapból a tests/fixtures/prompt_felulet/)")
    r.add_argument("--ki", type=Path, default=PILLANATKEP)
    d = al.add_parser("diff", help="két pillanatkép összevetése")
    d.add_argument("regi", type=Path)
    d.add_argument("uj", type=Path)
    g = al.add_parser("_gyerek")
    g.add_argument("ki", type=Path)
    a = p.parse_args(argv)
    if a.parancs == "rogzit":
        return rogzit(a.ki.resolve())
    if a.parancs == "_gyerek":
        return _gyerek(a.ki)
    print(osszevet(a.regi, a.uj) or "A prompt-felület változatlan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
