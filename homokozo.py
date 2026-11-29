"""HOMOKOZÓ — a Bridge ügynökeinek saját Linux-gépe (2026-11-29, Opus-prompt 07/B).

MIÉRT
-----
A Nod ügynökének konténere van (parancs, csomag, fájl-átalakítás). Nálunk a Studio adja a dokumentum-oldalt (LibreOffice,
FFmpeg, qpdf, OCR — mind ott fut), a futár a Kommandant gépét. A gyűjtés (11-22 … 11-29, HOPSZ-napló, Faber-kérelmek,
Railway-napló 20 deployon, a Bridge üzenet- és feladattáblái) szerint ami ezen felül hiányzott, az KEVÉS, és
konténer nélkül megoldható:
  * egy GitHub-repó átnézése („hasznosítható-e nálunk?”, „az előfizetésünkhöz csatlakozik-e?”) — a Feldwebel a
    cli-Claus postájába tette, és ott állt, amíg a gépen nem nyílt Claude Code-ablak (11-26, 11-27; a feladattáblában
    #8, #26 ugyanez);
  * egy kész fájl belsejének megnézése és javítása („Keynote-ban, iPhone-on nem indul a pptx-em”, 11-25: „az okot nem
    tudom biztosan”) — a pptx zip, a Python-könyvtárak (python-pptx, zipfile) elég hozzá;
  * pontos számolás, átalakítás (a meglévő `python_futtatas` csak a családi csevegőben volt, a Feldwebelnél nem).
Ezért NINCS konténer és nincs új Railway-szolgáltatás: a meglévő `python_futtatas` bővült.

HOGYAN
------
  * A kód a ZÁRKÁBAN fut (`zarka.py`, a Studio Landlock + seccomp zárkájának másolata): csak a saját munkamappáját írja,
    a rendszerkönyvtárakat és a Python-könyvtárakat olvassa, hálózata nincs, új programot nem indít, a környezeti
    változók (kulcsok, DSN, a széf kulcsa) nem jutnak át, a /proc (a szülő környezete) nem olvasható.
  * Feladatonként eldobható munkamappa: `be/` (a bemenet: amit a Kommandant csatolt, vagy a Bridge letöltött), `ki/`
    (a kimenet: ebből Bridge-feltöltés lesz), utána a mappa törlődik.
  * A GitHub-repó tar.gz-ét a futtató a zárkán BELÜL bontja ki (útvonal-, méret- és darabkorláttal): az idegen archívum
    a Bridge folyamatát nem érinti.
  * Korlátok: falióra 45 s, CPU 40 s, címtér 2 GB, fájl 200 MB, kimenet legfeljebb 8 fájl / 20 MB darabonként.

A hálózatos mód (`halozat=True`) a zárkában csak a 443-as portra enged kapcsolódni — ez KIFELÉ HATÓ képesség: a hívó
dönt róla (homokozo_bekotes.py: éles bizalmi kapu + `GEP_HALOZAT`, alapból KI). Ez a modul csak végrehajt.

Ha a kernel nem tud Landlockot (`elerheto()` hamis), a modell írta kód NEM fut — kimondott hibával.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

import zarka

logger = logging.getLogger("homokozo")

IDOKORLAT_S = 45
CPU_S = 40
MEM_GB = 2.0
FAJL_MB = 200
KOD_MAX = 30_000
STDOUT_MAX = 60_000           # a naplóba ennyi; a modellhez a hívó vág
STDERR_MAX = 8_000
KI_MAX_DB = 8
KI_MAX_BAJT = 20 * 1024 * 1024
BE_MAX_BAJT = 60 * 1024 * 1024
#: a kicsomagolás korlátai (zárkán belül)
KIBONT_MAX_DB = 20_000
KIBONT_MAX_BAJT = 400 * 1024 * 1024
KIBONT_FAJL_MAX = 50 * 1024 * 1024
#: a rendszer nem titkos fájljai, amiket a könyvtárak olvasnak (openpyxl: mimetypes; a rendszer-matplotlib: rc)
EXTRA_OLVAS = ("/etc/mime.types", "/etc/matplotlibrc")
_NEV_JO = re.compile(r"^[\w.\- ()+,@]{1,120}$")

#: a modell kódja előtt: útvonal, CPU-korlát, a kicsomagolás — a zárkán BELÜL fut
FUTTATO = r'''
import json, os, sys, resource, site
terv = json.load(open(sys.argv[1], encoding="utf-8"))
# -S: a rendszer sitecustomize-a nem fut; a Bridge könyvtárai (.pth-fájlokkal együtt) innen jönnek. A hálózatot a
# zárka (seccomp: socket() → EPERM) zárja, nem egy Python-szintű csere.
for _p in terv["path"]:
    site.addsitedir(_p)
resource.setrlimit(resource.RLIMIT_CPU, (terv["cpu"], terv["cpu"]))


def _kibont(forras, cel, max_db, max_bajt, fajl_max):
    import posixpath, tarfile, zipfile
    os.makedirs(cel, exist_ok=True)
    db, osszes, kihagyva = 0, 0, 0

    def _ut(nev):
        reszek = [r for r in nev.replace("\\", "/").split("/") if r not in ("", ".")]
        if terv_kibont_levag and len(reszek) > 1:
            reszek = reszek[1:]
        if not reszek or any(r == ".." for r in reszek):
            return None
        return os.path.join(cel, *reszek)

    def _ir(ut, olvaso, meret):
        nonlocal db, osszes, kihagyva
        if db >= max_db or osszes + meret > max_bajt or meret > fajl_max:
            kihagyva += 1
            return
        os.makedirs(os.path.dirname(ut), exist_ok=True)
        with open(ut, "wb") as f:
            n = 0
            while True:
                d = olvaso.read(1 << 16)
                if not d:
                    break
                n += len(d)
                if n > fajl_max:
                    break
                f.write(d)
        db += 1
        osszes += n

    def _egy_gyoker(nevek):
        # a levágás csak akkor, ha MINDEN biztonságos fájl egyetlen gyökérmappában van (GitHub: <repo>-<ág>/)
        gy = set()
        for n in nevek:
            r = [x for x in n.replace("\\", "/").split("/") if x not in ("", ".")]
            if r and ".." not in r and not n.startswith("/"):
                gy.add(r[0] if len(r) > 1 else "")
        return len(gy) == 1 and "" not in gy

    terv_kibont_levag = True
    if zipfile.is_zipfile(forras):
        with zipfile.ZipFile(forras) as z:
            terv_kibont_levag = _egy_gyoker([i.filename for i in z.infolist() if not i.is_dir()])
            for i in z.infolist():
                if i.is_dir():
                    continue
                ut = _ut(i.filename)
                if ut:
                    with z.open(i) as o:
                        _ir(ut, o, i.file_size)
    else:
        with tarfile.open(forras) as t:
            tagok = t.getmembers()
            terv_kibont_levag = _egy_gyoker([m.name for m in tagok if m.isfile()])
            for m in tagok:
                if not m.isfile():
                    continue
                ut = _ut(m.name)
                if ut:
                    o = t.extractfile(m)
                    if o is not None:
                        _ir(ut, o, m.size)
    os.remove(forras)
    return {"fajl": db, "bajt": osszes, "kihagyva": kihagyva}


kibontva = {}
for k in terv["kibont"]:
    try:
        kibontva[k["cel"]] = _kibont(os.path.join("be", k["fajl"]), os.path.join("be", k["cel"]), terv["kibont_db"],
                                     terv["kibont_bajt"], terv["kibont_fajl"])
    except Exception as e:
        kibontva[k["cel"]] = {"hiba": type(e).__name__ + ": " + str(e)[:200]}
if kibontva:
    with open(".kibontva.json", "w", encoding="utf-8") as f:
        json.dump(kibontva, f)
sys.argv = ["kod.py"]
del terv, json, resource, site
import runpy
runpy.run_path("kod.py", run_name="__main__")
'''


@dataclass
class Bemenet:
    """Egy bemeneti fájl a `be/` mappába. `kibont`: archívum (tar.gz, zip) — a futtató a zárkában bontja ki a
    `be/<cel>/` mappába (az egyetlen gyökérkönyvtárat levágva, ahogy a GitHub-archívumban van)."""
    nev: str
    bajtok: bytes
    kibont: str = ""
    forras: str = ""          # a naplónak: honnan jött (studio:…, feltoltes:#…, repo:…, url:…)


@dataclass
class KiFajl:
    nev: str
    bajtok: bytes


@dataclass
class Futas:
    kilepes: int | None
    stdout: str = ""
    stderr: str = ""
    ki: list[KiFajl] = field(default_factory=list)
    ki_kihagyva: list[str] = field(default_factory=list)
    kibontva: dict = field(default_factory=dict)
    ido_s: float = 0.0
    idotullepes: bool = False
    zarka: bool = True
    halozat: bool = False
    hiba: str = ""            # a homokozó saját hibája (nem a kódé): pl. nincs zárka, rossz bemenet

    def szotar(self, *, bajtok: bool = False) -> dict:
        d = {"kilepes": self.kilepes, "stdout": self.stdout, "stderr": self.stderr, "ido_s": self.ido_s,
             "idotullepes": self.idotullepes, "zarka": self.zarka, "halozat": self.halozat,
             "ki": [{"nev": k.nev, "meret": len(k.bajtok)} for k in self.ki], "ki_kihagyva": self.ki_kihagyva,
             "kibontva": self.kibontva}
        if self.hiba:
            d["hiba"] = self.hiba
        return d


def elerheto() -> bool:
    return zarka.elerheto()


def _python_utak() -> list[str]:
    """A Bridge Python-könyvtárai (site-packages) — a zárka ezeket olvashatja, a futtató az útvonal elejére teszi."""
    utak = []
    for p in sys.path:
        if p and ("site-packages" in p or "dist-packages" in p) and os.path.isdir(p):
            utak.append(os.path.realpath(p))
    return list(dict.fromkeys(utak))


def _alap_mappa() -> str:
    alap = (os.environ.get("GEP_MUNKA_ALAP") or "").strip() or tempfile.gettempdir()
    os.makedirs(alap, exist_ok=True)
    return alap


def biztonsagos_nev(nev: str, alap: str = "fajl") -> str:
    """Fájlnév a `be/` / `ki/` mappába: útvonal és vezérlőkarakter nélkül."""
    n = os.path.basename(str(nev or "").replace("\\", "/")).strip().lstrip(".")
    n = re.sub(r"[^\w.\- ()+,@]", "_", n)[:120]
    return n if n and _NEV_JO.match(n) else alap


def futtat(kod: str, *, bemenetek: list[Bemenet] | None = None, halozat: bool = False,
           idokorlat_s: float = IDOKORLAT_S, cpu_s: int = CPU_S, mem_gb: float = MEM_GB) -> Futas:
    """A kód a zárkában, egy eldobható munkamappában. Sosem dob: a homokozó hibája `Futas.hiba`, a kódé a kilépési
    kód és a stderr."""
    kod = str(kod or "")
    if not kod.strip():
        return Futas(None, hiba="üres a kód")
    if len(kod) > KOD_MAX:
        return Futas(None, hiba=f"túl hosszú kód (legfeljebb {KOD_MAX} karakter)")
    if not elerheto():
        return Futas(None, zarka=False, hiba="a zárka (Landlock) ezen a gépen nem elérhető — modell írta kód zárka "
                                             "nélkül nem fut")
    bemenetek = list(bemenetek or [])
    if sum(len(b.bajtok) for b in bemenetek) > BE_MAX_BAJT:
        return Futas(None, hiba=f"a bemenet együtt nagyobb, mint {BE_MAX_BAJT // 2**20} MB")
    munka = tempfile.mkdtemp(prefix="gep_", dir=_alap_mappa())
    t0 = time.monotonic()
    try:
        be, ki = os.path.join(munka, "be"), os.path.join(munka, "ki")
        os.makedirs(be)
        os.makedirs(ki)
        kibont, foglalt = [], set()
        for b in bemenetek:
            nev = biztonsagos_nev(b.nev)
            while nev in foglalt:
                nev = "_" + nev
            foglalt.add(nev)
            with open(os.path.join(be, nev), "wb") as f:
                f.write(b.bajtok)
            if b.kibont:
                kibont.append({"fajl": nev, "cel": biztonsagos_nev(b.kibont, "repo")})
        with open(os.path.join(munka, "kod.py"), "w", encoding="utf-8") as f:
            f.write(kod)
        with open(os.path.join(munka, ".futtato.py"), "w", encoding="utf-8") as f:
            f.write(FUTTATO)
        utak = _python_utak()
        with open(os.path.join(munka, ".terv.json"), "w", encoding="utf-8") as f:
            json.dump({"path": utak, "cpu": int(cpu_s), "halozat": bool(halozat), "kibont": kibont,
                       "kibont_db": KIBONT_MAX_DB, "kibont_bajt": KIBONT_MAX_BAJT, "kibont_fajl": KIBONT_FAJL_MAX}, f)
        argv, env = zarka.command(sys.executable, ["-I", "-S", ".futtato.py", ".terv.json"], work=munka,
                                  read=(*utak, *EXTRA_OLVAS), mem_gb=mem_gb, halozat=halozat, fajl_mb=FAJL_MB,
                                  env={"MPLBACKEND": "Agg", "MPLCONFIGDIR": os.path.join(munka, ".mpl"),
                                       "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                                       "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        idotullepes = False
        try:
            cp = subprocess.run(argv, cwd=munka, env=env, capture_output=True, timeout=idokorlat_s)
            kilepes, so, se = cp.returncode, cp.stdout, cp.stderr
        except subprocess.TimeoutExpired as e:
            idotullepes, kilepes = True, None
            so, se = e.stdout or b"", (e.stderr or b"") + f"\n[a futás {idokorlat_s:.0f} s után leállítva]".encode()
        so = so.decode("utf-8", "replace") if isinstance(so, bytes) else str(so or "")
        se = se.decode("utf-8", "replace") if isinstance(se, bytes) else str(se or "")
        se = se.replace(munka, "~")
        if se.lstrip().startswith("zarka:"):
            return Futas(None, so[:STDOUT_MAX], se[-STDERR_MAX:], ido_s=round(time.monotonic() - t0, 2),
                         hiba=f"a zárka nem állt fel: {se.strip()[:200]}")
        kifajlok, kihagyva = [], []
        for gyoker, _, fajlok in os.walk(ki):
            for n in sorted(fajlok):
                ut = os.path.join(gyoker, n)
                rel = os.path.relpath(ut, ki)
                if os.path.islink(ut):
                    continue
                meret = os.path.getsize(ut)
                if len(kifajlok) >= KI_MAX_DB or meret > KI_MAX_BAJT:
                    kihagyva.append(f"{rel} ({meret // 1024} KB)")
                    continue
                with open(ut, "rb") as f:
                    kifajlok.append(KiFajl(biztonsagos_nev(rel.replace(os.sep, "_")), f.read()))
        kibontva = {}
        try:
            with open(os.path.join(munka, ".kibontva.json"), encoding="utf-8") as f:
                kibontva = json.load(f)
        except (OSError, ValueError):
            pass
        return Futas(kilepes, so[:STDOUT_MAX], se[-STDERR_MAX:], kifajlok, kihagyva, kibontva,
                     round(time.monotonic() - t0, 2), idotullepes, True, bool(halozat))
    except Exception as e:  # noqa: BLE001 — a homokozó hibája adat, nem kivétel
        logger.warning("homokozo: a futás nem indult: %s: %s", type(e).__name__, e)
        return Futas(None, ido_s=round(time.monotonic() - t0, 2), hiba=f"{type(e).__name__}: {str(e)[:200]}")
    finally:
        shutil.rmtree(munka, ignore_errors=True)
