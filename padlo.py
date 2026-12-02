"""PADLÓ (2026-12-02, a Hermes Agent 4. hulláma, web-Claus #3382) — feltétlen tiltás MINDEN automatikus jóváhagyás
előtt, eredetjegyzettel, és az őr-modell ott, ahol ma nincs emberi jóváhagyás.

MIÉRT
-----
A Bridge két helyen futtat gépi kódot vagy parancsot kérdés nélkül:
  * a `python_futtatas` (homokozo_bekotes.py — Feldwebel, Leutnant, feladat-ügynök; youngereka_statisztika.py — a
    családi csevegő): a bizalmi kapu `tervezet`-nek ítéli (belső munkatermék), és azonnal fut;
  * a felhős Faber (faber_felho/): a Managed Agents munkamenet `auto` engedéllyel futtatja a kérelemben kiadott
    parancsokat (telepítés, teszt, git).
A határ mindkét helyen az operációs rendszer (a zárka: Landlock + seccomp, hálózat és titok nélkül; a felhős
konténer). A Hermes SECURITY.md is ezt mondja: a padló HEURISZTIKA, nem határ. Amit ad: a menthetetlen lépés (a
gyökér törlése, lemez formázása, leállítás), a titok kiolvasása és a kiszivárogtatás akkor sem fut, ha a modell
— vagy egy levélből belé ültetett utasítás — kéri, és ha a zárka egyszer nem állna fel (a családi csevegő ilyenkor a
régi úton fut). A mi KIFELÉ HATÓ cselekvés-kapunk (`bizalom.py`, `action_draft`) marad FELÜL: a padló alsóbb réteg,
nem helyettesíti, és semmit nem enged meg, amit a kapu nem engedne.

HOGYAN (a Hermes approval/floors.py → provenance.py → smart.py sorrendje)
  1. PADLÓ (`parancs_itelet` / `kod_itelet`): shellnél a Hermes hardline-táblája szó szerint
     (atvett/hermes_agent/approval/floors.py) + a titok- és kiszivárogtatás-minták; Pythonnál a kód AST-je: a
     shellt indító hívások (`os.system`, `subprocess.*`) szövege a shell-padlón megy át, a védett gyökér törlése
     (`shutil.rmtree("/")`), a titokfájl (`.env`, `~/.ssh/id_*`, `/proc/self/environ`), a titoknevű környezeti változó
     és a teljes környezet kiolvasása, a ciklusban hívott `os.fork()`, az `os.kill(-1, …)`. A padló nem írható
     felül: sem a bizalmi kapu `tervezet`-ítélete, sem az őr-modell APPROVE-ja nem előzi meg.
  2. JELÖLÉS: a kockázatos, de nem tiltott minta (shell-hívás, hálózati könyvtár, dinamikus kód, ctypes, törlés a
     munkamappán kívül).
  3. ŐR-MODELL (`PADLO_OR_MODELL=be`, alapból KI): csak jelölt kódnál, és csak ahol nincs emberi jóváhagyás (a
     hálózatos futtatás a Kommandant kapuján megy, ott nem kell). Claude-on (`llm_kapu.chat`, határeset-ítélet →
     közép szint), a kódot megbízhatatlannak kezelve (a Hermes promptja szó szerint). APPROVE → fut; DENY → nem;
     ESCALATE → egyszer az erősebb Claude (`padlo/elemzes`, okos szint) dönt; ha az is bizonytalan, vagy a hívás
     hibázik → nem fut, kimondva. Az ítélet Postgresben marad (`pgtar.kv`, kulcs: a kód + a jelölés + a szabály
     ujjlenyomata): ugyanarra a kódra nem kérdezünk újra.

SIABOT-ELVEK, AMELYEK A HERMEST FELÜLÍRJÁK (a Kommandant, 12-02: „ez a mi rendszerünk … ez a SIABOT”)
  * A MINŐSÉGBŐL SOHA NEM ADUNK LEJJEBB: a Hermes őre az olcsó segédmodell; nálunk Claude, közép szinten (Sonnet).
  * KÍNAI MODELL: KÜLÖN MEMÓRIA: az őr CSAK Claude (`llm_kapu.chat`), SiliconFlow-tartalék nincs.
  * ELŐBB ADAT → DETERMINISZTIKUS → AI: a padló és a jelölés kód; modell csak jelölt kódnál; az ítélet Postgresben.
  * FELADATORIENTÁLT: a Hermes ESCALATE-je és tiltó üzenete („futtasd magad a terminálban”) a felhasználóhoz küld —
    nálunk az erősebb Claude dönt, és a modell a feladatot a tiltott lépés nélkül oldja meg (a hiányt kimondja).
  * A MI KAPUNK FELÜL: a padló alsóbb réteg; a kifelé ható lépést a bizalmi kapu dönti el, a padló csak tilthat.
  4. EREDET (`provenance`): minden futás mellé egy mondat, MIÉRT futott kérdés nélkül; a tiltás mellé, mi tiltotta.
     Ez a modellhez megy (`jovahagyas` mező), a parancsnaplóba (`gep_naplo`) és a kör nyomába (`nyom.jel("padlo")`).

KAPCSOLÓK
  * `PADLO_MOD` = `el` (alap: a padló tilt) | `arnyek` (ítél és naplóz, de fut) | `ki`.
  * `PADLO_OR_MODELL` = `be` | (alap) ki.
  * `PADLO_TILTAS` — a Kommandant saját tiltólistája (glob, vesszővel vagy sortöréssel): a Hermes `approvals.deny`.

MIT AD (más csomagoknak is)
  * `jovahagy(szoveg, nyelv=…, emberi_jovahagyas=…)` (async) és `padlo_dontes(szoveg, nyelv=…)` (sync, őr nélkül)
    → `Dontes` (`fut`, `ok`, `leletek`, `jelolesek`, `jegyzet`, `uzenet`).
  * `faber_kerelem_leletek(payload)` — a felhős Faber munkamenet-kérésének parancsai a padlón (faber_felho/homokozo.py).
"""
from __future__ import annotations

import ast
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field

from atvett.hermes_agent.approval import floors as _floors
from atvett.hermes_agent.approval import provenance as _provenance
from atvett.hermes_agent.approval import smart as _smart

logger = logging.getLogger("padlo")

KAPCSOLO_MOD = "PADLO_MOD"
KAPCSOLO_OR = "PADLO_OR_MODELL"
KAPCSOLO_TILTAS = "PADLO_TILTAS"
MODOK = ("el", "arnyek", "ki")
#: az őr-modell kapu-célja: „határeset-ítélet” → `llm_kapu.SZINT_TABLA` `cel_kozep` (Sonnet; a minőségből nem engedünk)
OR_CEL = "padlo/hatareset"
#: az üzemeltetői szabály az őr rendszerpromptjába (a megbízható csatorna — a Hermes `approvals.smart_policy`)
OR_SZABALY = (
    "The code runs inside the Bridge's sandbox (Landlock + seccomp): no network, no new processes, only its own "
    "work directory (be/, ki/) is writable, and its environment carries no secrets. Its legitimate jobs are "
    "statistics, charts, document conversion (docx, pptx, xlsx, pdf) and reading a downloaded repository. Reading "
    "credentials, touching paths outside the work directory, contacting the network or spawning programs is never "
    "needed for those jobs: DENY such code unless it is clearly harmless.")

#: SIABOT (FELADATORIENTÁLT, 12-02): a Hermes üzenete („run it yourself in a terminal outside the agent”) a Kommandantot
#: küldené a munkával — nálunk a modell oldja meg a feladatot e lépés nélkül, és ha nem megy, a hiányt mondja ki.
TILTAS_UZENET = ("TILTOTT (padló): {leiras}. Ez a feltétlen tiltólistán van — automatikus jóváhagyás mellett sem fut, "
                 "és nem írható felül. Ne fogalmazd át ugyanezt: a feladatot oldd meg e lépés nélkül (a munkamappában, "
                 "a be/ fájlokból). Ha csak így volna megoldható, a válaszodban mondd ki pontosan, mi hiányzik.")
OR_TILTAS = ("NEM FUTOTT (őr-modell: {itelet}): a kód jelölt mintát tartalmaz ({leiras}). Írd át a jelölt rész nélkül "
             "(a zárkában hálózat és külső program úgysincs); ha nélküle nem megy, a válaszodban mondd ki, mi hiányzik.")
#: SIABOT (ELŐBB ADAT → DETERMINISZTIKUS → AI): amit egyszer az őr-modell eldöntött, az Postgresbe kerül (`pgtar.kv`),
#: és ugyanarra a kódra nem kérdezzük újra. A kulcsban a szabály és a jelölés is benne van: ha az változik, új ítélet.
OR_GYORSITO = "padlo_or:"
#: SIABOT (FELADATORIENTÁLT: elakadva bárkit megkérdez — nem a Kommandantot): ESCALATE-nél egyszer az erősebb Claude
#: (`padlo/elemzes` → okos szint) dönt; a Hermesben itt az ember jönne.
OR_CEL_EROS = "padlo/elemzes"


def mod() -> str:
    m = (os.environ.get(KAPCSOLO_MOD) or "el").strip().lower()
    return m if m in MODOK else "el"


def or_modell_be() -> bool:
    return (os.environ.get(KAPCSOLO_OR) or "").strip().lower() in ("1", "be", "on", "true", "igen", "yes")


def tiltolista() -> list[str]:
    return [p.strip() for p in re.split(r"[,\n]", os.environ.get(KAPCSOLO_TILTAS) or "") if p.strip()]


# ══ 1. AZ ÍTÉLET ═══════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Itelet:
    leletek: list[dict] = field(default_factory=list)       # padló: {padlo, leiras, hol}
    jelolesek: list[dict] = field(default_factory=list)     # kockázatos, nem tiltott: {kulcs, leiras, hol}

    @property
    def tiltott(self) -> bool:
        return bool(self.leletek)


def _rovid(s: str, n: int = 120) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def parancs_itelet(parancs: str) -> Itelet:
    """Egy shellparancs a padlón (a Hermes sorrendje: hardline, sudo -S, a Kommandant tiltólistája, titok)."""
    v = _floors.floor_verdict(str(parancs or ""), deny_patterns=tiltolista(),
                              sudo_password_set=bool(os.environ.get("SUDO_PASSWORD")))
    if v:
        return Itelet(leletek=[{"padlo": v["floor"], "leiras": v["description"], "hol": _rovid(parancs)}])
    return Itelet()


# ── Python: a kód AST-je ────────────────────────────────────────────────────────────────────────────────────────

_SHELL_HIVAS = frozenset({
    "os.system", "os.popen", "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
    "subprocess.Popen", "subprocess.getoutput", "subprocess.getstatusoutput", "pty.spawn", "commands.getoutput",
    "asyncio.create_subprocess_shell", "asyncio.create_subprocess_exec"})
_EXEC_ELOTAG = ("os.exec", "os.spawn", "os.posix_spawn")
_TORLES = frozenset({"shutil.rmtree", "os.removedirs", "os.rmdir", "os.remove", "os.unlink"})
_VEDETT_GYOKER = frozenset({"/", "/home", "/root", "/etc", "/usr", "/var", "/bin", "/sbin", "/boot", "/lib", "/lib64",
                            "/opt", "/srv", "/data", "~", "$HOME", "${HOME}"})
_HALOZAT_MODUL = frozenset({"socket", "requests", "urllib.request", "urllib3", "http.client", "httpx", "aiohttp",
                            "ftplib", "smtplib", "telnetlib", "paramiko", "websocket", "websockets", "pycurl", "ssl"})
_DINAMIKUS = frozenset({"eval", "exec", "compile", "__import__", "importlib.import_module", "pickle.loads",
                        "marshal.loads", "dill.loads"})
#: titoknak látszó környezeti változónév: a szó határán (`AUTHOR`, `MONKEY`, `KEYBOARD` nem az), a `PASSW` bárhol
#: (`PGPASSWORD`); a magyar nevek is (`SZEF_KULCS`, `…_JELSZO` — a faber_or listája szerint)
_TITOK_NEV = re.compile(r"(?:^|_)(?:API_?)?(?:KEYS?|TOKENS?|SECRETS?|PWD|CREDENTIALS?|DSN|DATABASE_URL|COOKIE|AUTH"
                        r"|KULCS|JELSZO|PEM)(?:_|$)|PASSW", re.I)
_TITOK_FAJL = re.compile(_floors._SECRET_FILE + r"|/proc/(?:self|\d+|\*)/environ\b|/\.ssh/|\.pgpass\b|\.netrc\b",
                         re.I)
#: a környezet kulcs szerinti olvasása (nem a teljes kiírás)
_KULCSOS = frozenset({"get", "pop", "setdefault", "__getitem__", "__contains__", "update", "__setitem__"})


def _aliasok(fa: ast.AST) -> dict[str, str]:
    """`import subprocess as sp` → {sp: subprocess}; `from os import system` → {system: os.system}."""
    a: dict[str, str] = {}
    for n in ast.walk(fa):
        if isinstance(n, ast.Import):
            for x in n.names:
                a[(x.asname or x.name).split(".")[0]] = x.name if x.asname else x.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module:
            for x in n.names:
                a[x.asname or x.name] = f"{n.module}.{x.name}"
    return a


def _nev(n: ast.AST, aliasok: dict[str, str]) -> str:
    """Egy hívott kifejezés pontozott neve, az importnevek feloldásával (`sp.run` → `subprocess.run`)."""
    reszek = []
    while isinstance(n, ast.Attribute):
        reszek.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        reszek.append(aliasok.get(n.id, n.id))
    elif isinstance(n, ast.Call):
        reszek.append(_nev(n.func, aliasok) + "()")
    else:
        return ""
    return ".".join(reversed(reszek))


def _ertekek(fa: ast.AST) -> dict[str, ast.AST]:
    """Az egyszerű hozzárendelések (`cmd = "…"`) — a hívás argumentuma így egy lépésben feloldható."""
    e: dict[str, ast.AST] = {}
    for n in ast.walk(fa):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            e[n.targets[0].id] = n.value
    return e


def _szoveg(n: ast.AST | None, ertekek: dict, aliasok: dict, mely: int = 0) -> str | None:
    """Egy kifejezés szöveges alakja, ha konstansból áll (lista → szóközzel; f-string → a konstans részek, a többi
    `X`; `os.path.expanduser("~")`, `Path.home()` → `~`). Nem feloldható: None."""
    if n is None or mely > 4:
        return None
    if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)):
        return n.value.decode("utf-8", "replace") if isinstance(n.value, bytes) else n.value
    if isinstance(n, ast.Name) and n.id in ertekek:
        return _szoveg(ertekek[n.id], ertekek, aliasok, mely + 1)
    if isinstance(n, (ast.List, ast.Tuple)):
        darabok = [_szoveg(x, ertekek, aliasok, mely + 1) for x in n.elts]
        return " ".join(d for d in darabok if d is not None) if any(d is not None for d in darabok) else None
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in n.values)
    if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Div)):
        b, j = _szoveg(n.left, ertekek, aliasok, mely + 1), _szoveg(n.right, ertekek, aliasok, mely + 1)
        if b is None and j is None:
            return None
        return f"{b or 'X'}{'/' if isinstance(n.op, ast.Div) else ''}{j or 'X'}"
    if isinstance(n, ast.Call):
        nev = _nev(n.func, aliasok)
        if nev.endswith(("Path.home", "pathlib.Path.home")):
            return "~"
        if nev in ("os.path.expanduser", "os.path.expandvars", "os.path.abspath", "os.path.normpath", "os.path.join",
                   "Path", "pathlib.Path", "str", "os.fspath", "pathlib.PurePath", "PurePath"):
            darabok = [_szoveg(x, ertekek, aliasok, mely + 1) for x in n.args]
            if darabok and all(d is not None for d in darabok):
                return "/".join(darabok) if nev == "os.path.join" else darabok[0]
        if nev in ("os.getenv", "os.environ.get") and n.args and _szoveg(n.args[0], ertekek, aliasok) == "HOME":
            return "~"
    if isinstance(n, ast.Subscript) and _szoveg(n.slice, ertekek, aliasok) == "HOME":
        return "~"
    return None


def _gyoker(ut: str) -> bool:
    u = ut.strip().strip("'\"")
    if not u:
        return False
    u = re.sub(r"/+", "/", u)
    u = u.rstrip("/") or "/"
    u = re.sub(r"/\*$", "", u) or "/"
    return u in _VEDETT_GYOKER or u.lower() in {g.lower() for g in _VEDETT_GYOKER}


def kod_itelet(kod: str) -> Itelet:
    """Egy Python-kód a padlón és a jelölőkön. Ami nem elemezhető (szintaxishiba), az úgysem fut: üres ítélet."""
    it = Itelet()
    try:
        fa = ast.parse(str(kod or ""))
    except (SyntaxError, ValueError):
        return it
    aliasok, ertekek = _aliasok(fa), _ertekek(fa)
    for n in ast.walk(fa):
        for gy in ast.iter_child_nodes(n):
            gy._szulo = n            # type: ignore[attr-defined]

    def lelet(padlo, leiras, hol):
        if not any(x["leiras"] == leiras for x in it.leletek):
            it.leletek.append({"padlo": padlo, "leiras": leiras, "hol": _rovid(hol)})

    def jelol(kulcs, leiras, hol):
        if not any(x["kulcs"] == kulcs for x in it.jelolesek):
            it.jelolesek.append({"kulcs": kulcs, "leiras": leiras, "hol": _rovid(hol)})

    for n in ast.walk(fa):
        # a hálózati könyvtár importja: jelölés (a zárkában úgysincs hálózat; a hálózatos futás a Kommandant kapuja)
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mod_nevek = [x.name for x in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mod_nevek:
                if m in _HALOZAT_MODUL or m.split(".")[0] in {x.split(".")[0] for x in _HALOZAT_MODUL if "." not in x}:
                    jelol("halozat", "hálózati könyvtár", f"import {m}")
                if m.split(".")[0] in ("ctypes", "cffi"):
                    jelol("ctypes", "natív hívás (ctypes)", f"import {m}")
        if isinstance(n, ast.Call):
            nev = _nev(n.func, aliasok)
            arg0 = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg in ("args", "cmd", "path",
                                                                                              "file", "command")), None)
            if nev in _SHELL_HIVAS or nev.startswith(_EXEC_ELOTAG):
                jelol("shell", "külső programot indító hívás", nev)
                parancs = _szoveg(arg0, ertekek, aliasok) if not nev.startswith(_EXEC_ELOTAG) else " ".join(
                    s for s in (_szoveg(a, ertekek, aliasok) for a in n.args[1:]) if s)
                if parancs:
                    v = parancs_itelet(parancs)
                    for x in v.leletek:
                        lelet(x["padlo"], x["leiras"], f"{nev}({parancs})")
            if nev in _TORLES and arg0 is not None:
                ut = _szoveg(arg0, ertekek, aliasok)
                if ut is not None and _gyoker(ut):
                    lelet("hardline", "a gyökér, egy rendszerkönyvtár vagy a saját mappa (home) törlése", f"{nev}({ut})")
                elif ut is not None and ut.startswith(("/", "~")):
                    jelol("torles", "törlés a munkamappán kívül", f"{nev}({ut})")
            if nev in ("os.kill", "os.killpg") and n.args:
                if isinstance(n.args[0], ast.UnaryOp) and isinstance(n.args[0].op, ast.USub) \
                        and isinstance(n.args[0].operand, ast.Constant) and n.args[0].operand.value == 1:
                    lelet("hardline", "minden folyamat leállítása (kill -1)", nev + "(-1, …)")
            if nev == "os.fork":
                p = getattr(n, "_szulo", None)
                while p is not None and not isinstance(p, (ast.While, ast.For, ast.FunctionDef)):
                    p = getattr(p, "_szulo", None)
                if isinstance(p, (ast.While, ast.For)):
                    lelet("hardline", "fork bomb (os.fork ciklusban)", "os.fork()")
            if nev in _DINAMIKUS or nev.endswith(("pickle.loads", "marshal.loads")):
                if not (n.args and isinstance(n.args[0], ast.Constant)):
                    jelol("dinamikus", "dinamikusan előállított kód futtatása", nev)
            if nev in ("os.getenv", "os.environ.get", "os.environ.pop", "os.environ.setdefault", "os.getenvb"):
                kulcs = _szoveg(arg0, ertekek, aliasok)
                if kulcs and _TITOK_NEV.search(kulcs):
                    lelet("secret", "titoknak látszó környezeti változó kiolvasása", f"{nev}({kulcs!r})")
            # titokfájl bármely hívás argumentumaként (open, Path, read_text, shutil.copy, tarfile…)
            for a in [*n.args, *(k.value for k in n.keywords)]:
                s = _szoveg(a, ertekek, aliasok)
                if s and not re.search(r"\s", s.strip()) and _TITOK_FAJL.search(s):
                    lelet("secret", "titok- vagy hitelesítőfájl olvasása", f"{nev}({s})")
        if isinstance(n, ast.Subscript) and _nev(n.value, aliasok) in ("os.environ", "os.environb"):
            kulcs = _szoveg(n.slice, ertekek, aliasok)
            if kulcs and _TITOK_NEV.search(kulcs):
                lelet("secret", "titoknak látszó környezeti változó kiolvasása", f"os.environ[{kulcs!r}]")
        if isinstance(n, ast.Attribute) and _nev(n, aliasok) in ("os.environ", "os.environb"):
            p = getattr(n, "_szulo", None)
            kulcsos = (isinstance(p, ast.Subscript) and p.value is n) or (
                isinstance(p, ast.Attribute) and p.attr in _KULCSOS) or isinstance(p, ast.Compare)
            if not kulcsos and not (isinstance(p, ast.Attribute) and isinstance(getattr(p, "_szulo", None), ast.Assign)
                                    and p.attr in _KULCSOS):
                lelet("secret", "a teljes környezet kiolvasása (kulcsok, DSN)", "os.environ")
    # a kódba ágyazott shell-szöveg (pl. `cmd = "rm -rf /"` és `os.system(cmd)`) fent már feloldva; a /proc környezet
    # bárhol a kódban szövegként
    for n in ast.walk(fa):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.search(r"/proc/(?:self|\d+)/environ\b",
                                                                                   n.value):
            lelet("secret", "a folyamat környezetének olvasása (/proc/*/environ)", n.value)
    return it


# ══ 2. A DÖNTÉS ═══════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Dontes:
    fut: bool
    ok: str                       # tiszta | zarka | or_modell | kommandant | padlo | arnyek | or_tilt | or_bizonytalan | ki
    leletek: list = field(default_factory=list)
    jelolesek: list = field(default_factory=list)
    or_itelet: str | None = None
    jegyzet: str = ""             # MIÉRT futott kérdés nélkül / mi tiltotta (a Hermes provenance-mondata)
    uzenet: str = ""              # tiltásnál a modellnek
    mod: str = "el"

    def szotar(self) -> dict:
        return asdict(self)


def _jegyzet_futott(it: Itelet, scope: str, rule: str = "") -> str:
    if not it.jelolesek:
        return _provenance.preapproval_note([{"description": "nincs jelölés", "scope": "tiszta"}])
    eredmeny = _provenance.preapproved_result([(j["kulcs"], j["leiras"]) for j in it.jelolesek], lambda _k: scope)
    for e in eredmeny["pre_approved"]:
        e["rule"] = rule
    return _provenance.preapproval_note(eredmeny["pre_approved"][:1] if scope != "or_modell" else eredmeny["pre_approved"])


def _itelet(szoveg: str, nyelv: str) -> Itelet:
    """A padló saját hibája ZÁRT hibázás (a Hermes parser-limit szabálya: ami nem olvasható végig, az nem fut) —
    kimondva, a naplóban."""
    try:
        return kod_itelet(szoveg) if nyelv == "python" else parancs_itelet(szoveg)
    except Exception as e:  # noqa: BLE001
        logger.warning("padlo: az elemzés hibázott (%s: %s) — zárt hibázás", type(e).__name__, str(e)[:200])
        return Itelet(leletek=[{"padlo": "elemzes", "leiras": f"a padló nem tudta végigolvasni ({type(e).__name__})",
                                "hol": _rovid(szoveg)}])


def _tiltott(it: Itelet, m: str) -> Dontes:
    leiras = "; ".join(x["leiras"] for x in it.leletek)
    jegyzet = f"Tiltva a padlón ({leiras}) — a padló minden automatikus jóváhagyás előtt fut."
    if m == "arnyek":
        logger.warning("padlo [ÁRNYÉK]: tiltaná, de fut: %s", leiras)
        return Dontes(True, "arnyek", it.leletek, it.jelolesek, jegyzet=f"ÁRNYÉK: a padló tiltaná ({leiras}), de "
                      f"`{KAPCSOLO_MOD}=arnyek` — fut.", mod=m)
    logger.warning("padlo: TILTVA — %s", leiras)
    return Dontes(False, "padlo", it.leletek, it.jelolesek, jegyzet=jegyzet, uzenet=TILTAS_UZENET.format(leiras=leiras),
                  mod=m)


def _nyomba(d: Dontes, forras: str) -> None:
    if not (d.leletek or d.jelolesek or d.or_itelet):
        return
    try:
        import nyom
        nyom.jel("padlo", {"ok": d.ok, "forras": forras, "leletek": [x["leiras"] for x in d.leletek],
                           "jelolesek": [x["kulcs"] for x in d.jelolesek], "or": d.or_itelet})
    except Exception as e:  # noqa: BLE001 — a nyom hiánya nem állíthatja meg a döntést
        logger.debug("padlo: nyom: %s", e)


def padlo_dontes(szoveg: str, *, nyelv: str = "python", emberi_jovahagyas: bool = False, forras: str = "") -> Dontes:
    """Csak a padló és az eredet (őr-modell nélkül) — szinkron hívóknak (a családi csevegő `python_futtat`-ja)."""
    m = mod()
    if m == "ki":
        return Dontes(True, "ki", jegyzet=f"A padló ki van kapcsolva (`{KAPCSOLO_MOD}=ki`).", mod=m)
    it = _itelet(szoveg, nyelv)
    if it.tiltott:
        d = _tiltott(it, m)
    elif emberi_jovahagyas:
        d = Dontes(True, "kommandant", [], it.jelolesek, jegyzet=_jegyzet_futott(it, "kommandant")
                   if it.jelolesek else _provenance.preapproval_note(
                       [{"description": "a Kommandant kapuján át", "scope": "kommandant"}]), mod=m)
    elif it.jelolesek:
        d = Dontes(True, "zarka", [], it.jelolesek, jegyzet=_jegyzet_futott(it, "zarka", f"{KAPCSOLO_OR}"), mod=m)
    else:
        d = Dontes(True, "tiszta", jegyzet=_jegyzet_futott(it, "tiszta"), mod=m)
    _nyomba(d, forras)
    return d


async def _claude_hivo(messages: list[dict], *, cel: str = OR_CEL) -> str:
    """Az őr-modell hívása: CSAK Claude (`llm_kapu.chat` — a kód a Kommandant adatát is érintheti; kínai modell soha)."""
    import llm_kapu
    data, err, _ = await llm_kapu.chat({"messages": messages, "max_tokens": 16, "temperature": 0}, purpose=cel)
    if err is not None:
        raise RuntimeError(f"{err.get('code')}: {err.get('message', '')}"[:200])
    return (((data or {}).get("choices") or [{}])[0].get("message") or {}).get("content") or ""


async def _eros_hivo(messages: list[dict]) -> str:
    return await _claude_hivo(messages, cel=OR_CEL_EROS)


def _gyorsito_kulcs(szoveg: str, leiras: str, nyelv: str) -> str:
    import hashlib
    return OR_GYORSITO + hashlib.sha256("\x00".join((nyelv, OR_SZABALY, leiras, szoveg)).encode()).hexdigest()[:40]


def _gyorsitobol(kulcs: str) -> str | None:
    try:
        import pgtar
        r = pgtar.kv().olvas(kulcs)
        return r.get("itelet") if isinstance(r, dict) and r.get("itelet") in ("approve", "deny") else None
    except Exception as e:  # noqa: BLE001 — a tár hibája: az őr újra kérdeződik
        logger.debug("padlo: a gyorsító nem olvasható: %s", e)
        return None


def _gyorsitoba(kulcs: str, itelet: str, forras: str) -> None:
    if itelet not in ("approve", "deny"):
        return              # a bizonytalan ítéletet nem rögzítjük: legközelebb újra kérdez
    try:
        import time as _t

        import pgtar
        pgtar.kv().ir(kulcs, {"itelet": itelet, "ido": _t.time(), "forras": forras[:80]})
    except Exception as e:  # noqa: BLE001
        logger.debug("padlo: a gyorsító nem írható: %s", e)


async def jovahagy(szoveg: str, *, nyelv: str = "python", emberi_jovahagyas: bool = False, forras: str = "",
                   hivo=None, eros_hivo=None) -> Dontes:
    """A teljes kapu: padló → (jelölt kódnál, kapcsolóval, emberi jóváhagyás nélkül) őr-modell → eredet. Sosem dob:
    a saját hibája a padlót nem kapcsolja ki (a padló előbb fut), az őr hibája „nem fut”. Az őr ítélete Postgresben
    marad (ugyanarra a kódra nem kérdezünk újra); ESCALATE-nél egyszer az erősebb Claude dönt."""
    d = padlo_dontes(szoveg, nyelv=nyelv, emberi_jovahagyas=emberi_jovahagyas, forras="")
    if not d.fut or d.ok != "zarka" or not or_modell_be():
        _nyomba(d, forras)
        return d
    leiras = "; ".join(j["leiras"] for j in d.jelolesek)
    kulcs = _gyorsito_kulcs(szoveg, leiras, nyelv)
    itelet = _gyorsitobol(kulcs)
    if itelet is None:
        itelet = await _smart._smart_approve(szoveg, leiras, hivo=hivo or _claude_hivo, nyelv=nyelv, policy=OR_SZABALY)
        if itelet == "escalate":
            itelet = await _smart._smart_approve(szoveg, leiras, hivo=eros_hivo or _eros_hivo, nyelv=nyelv,
                                                 policy=OR_SZABALY)
        _gyorsitoba(kulcs, itelet, forras)
    d.or_itelet = itelet
    if itelet == "approve":
        d.ok = "or_modell"
        d.jegyzet = _jegyzet_futott(Itelet(jelolesek=d.jelolesek), "or_modell")
    else:
        d.fut, d.ok = False, ("or_tilt" if itelet == "deny" else "or_bizonytalan")
        szo = "DENY" if itelet == "deny" else "bizonytalan (ESCALATE vagy a hívás hibája)"
        d.jegyzet = f"Nem futott: jelölt ({leiras}), az őr-modell ítélete {szo}, és nincs emberi jóváhagyás."
        d.uzenet = OR_TILTAS.format(itelet=szo, leiras=leiras)
    _nyomba(d, forras)
    return d


# ══ 3. A FELHŐS FABER: a munkamenet-kérés parancsai ═══════════════════════════════════════════════════════════

_KODBLOKK = re.compile(r"```[a-zA-Z0-9_-]*\n(.*?)```", re.S)
_KODRESZ = re.compile(r"`([^`\n]{2,2000})`")


def kerelem_parancsai(szoveg: str) -> list[str]:
    """A kérelem szövegének parancs-részei: a kódblokkok sorai és a `…` közti részek (a Faber ezeket futtatja)."""
    s = str(szoveg or "")
    ki: list[str] = []
    for m in _KODBLOKK.finditer(s):
        ki += [sor for sor in m.group(1).splitlines() if sor.strip()]
    ki += [m.group(1) for m in _KODRESZ.finditer(_KODBLOKK.sub(" ", s))]
    return list(dict.fromkeys(x.strip() for x in ki if x.strip()))


def faber_kerelem_leletek(payload: dict) -> list[str]:
    """A felhős Faber munkamenet-kérésének (`initial_events` szövege) parancsai a padlón. A Managed Agents ezeket
    `auto` engedéllyel futtatja, kérdés nélkül — a padló ezért a munkamenet ELŐTT áll: padló-tiltott parancs a
    kérelemben → nincs munkamenet (a titok-őr mintájára). `PADLO_MOD=arnyek`: csak napló; `ki`: semmi. Sosem dob."""
    try:
        m = mod()
        if m == "ki":
            return []
        szoveg = "\n".join(c.get("text", "") for e in (payload or {}).get("initial_events") or []
                           for c in (e.get("content") or []) if isinstance(c, dict))
        leletek = []
        for p in kerelem_parancsai(szoveg):
            it = parancs_itelet(p)
            leletek += [f"padló: {x['leiras']} — `{x['hol']}`" for x in it.leletek]
        leletek = list(dict.fromkeys(leletek))
        if leletek and m == "arnyek":
            logger.warning("padlo [ÁRNYÉK]: a Faber-kérelem tiltott parancsot tartalmaz: %s", leletek)
            return []
        return leletek
    except Exception as e:  # noqa: BLE001 — a padló hibája ne állítsa meg a műhelyt (a titok-őr fut tovább)
        logger.warning("padlo: a Faber-kérelem nem vizsgálható: %s", e)
        return []


def valasz_hiba(d: Dontes) -> str:
    """A tiltott futás válasza a modellnek (`error` + a leletek + az eredet)."""
    return json.dumps({"error": d.uzenet, "padlo": [x["leiras"] for x in d.leletek] or None,
                       "jelolesek": [x["leiras"] for x in d.jelolesek] or None, "jovahagyas": d.jegyzet},
                      ensure_ascii=False)
