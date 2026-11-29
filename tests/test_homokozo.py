"""SAJÁT GÉP (2026-11-29, Opus-prompt 07/B): a zárka, a homokozó, a `python_futtatas` bekötése — hálózat nélkül.

Az Elfogadás (07/B): a gépen futó `env` és fájlkeresés nem talál kulcsot; az elbukott kérések listájából legalább
három most lefut (a gyűjtés: HOPSZ-napló, Faber-kérelmek, Railway-napló, a Bridge üzenet- és feladattáblái):
  1. 11-26 „google-colab-cli — hasznosítható-e nálunk?” (a Feldwebel a cli-Claus postájába tette);
  2. 11-27 „gemini-api-cli — az előfizetésünkhöz csatlakozik-e?” (az üzenet a cli-Claushoz el sem ment; Faber #10);
  3. 11-25 „Keynote-ban, iPhone-on nem indul a pptx-em” („az okot nem tudom biztosan”; Faber #8 „Mozgó verzió kell”).
A repó tar.gz-ét a tesztben hamis letöltő adja (a tesztsor nem hálózatozik); a zárka valódi (Landlock + seccomp).
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import sqlite3
import tarfile
import uuid
import zipfile

import pytest

import homokozo
import homokozo_bekotes as hb
import zarka

ZARKA = pytest.mark.skipif(not zarka.elerheto(), reason="a kernel nem tud Landlockot (a zárka nélkül kód nem fut)")
CLAUDE = "claude-sonnet-5-5"


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def _munka(tmp_path, monkeypatch):
    monkeypatch.setenv("GEP_MUNKA_ALAP", str(tmp_path / "gep"))
    monkeypatch.delenv("BIZALOM_MOD", raising=False)
    monkeypatch.delenv(hb.KAPCSOLO, raising=False)


@pytest.fixture
def db(tmp_path):
    ut = tmp_path / "b.db"
    k = sqlite3.connect(ut)
    k.execute("CREATE TABLE uploads (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, mime_type TEXT NOT "
              "NULL, content_text TEXT DEFAULT '', content_base64 TEXT DEFAULT '', uploaded_by TEXT NOT NULL, "
              "uploaded_at TEXT NOT NULL)")
    k.commit()
    k.close()

    def g():
        c = sqlite3.connect(ut)
        c.row_factory = sqlite3.Row
        return c
    return g


def _targz(tagok: dict[str, bytes], gyoker: str) -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for nev, tartalom in tagok.items():
            ti = tarfile.TarInfo(f"{gyoker}/{nev}" if not nev.startswith("/") and ".." not in nev else nev)
            ti.size = len(tartalom)
            t.addfile(ti, io.BytesIO(tartalom))
    return b.getvalue()


# ══ 1. A ZÁRKA: nincs kulcs, nincs hálózat, nincs új program ══════════════════════════════════════════════════

@ZARKA
def test_a_gepen_futo_env_es_fajlkereses_nem_talal_kulcsot(tmp_path, monkeypatch):
    """07/B Elfogadás: a gépen futó `env` és a fájlkeresés nem talál kulcsot."""
    jel = "sk-ant-TITOK-" + uuid.uuid4().hex
    monkeypatch.setenv("ANTHROPIC_API_KEY", jel)
    monkeypatch.setenv("BRIDGE_PG_DSN", f"postgresql://u:{jel}@db.belso:5432/bridge")
    monkeypatch.setenv("SZEF_KULCS", jel)
    titkos = tmp_path / "repo"                       # a Bridge kódja és egy .env mellette, a munkamappa szomszédja
    titkos.mkdir()
    (titkos / ".env").write_text(f"ANTHROPIC_API_KEY={jel}\n")
    (tmp_path / "gep").mkdir(exist_ok=True)
    (tmp_path / "gep" / "szomszed.txt").write_text(jel)       # egy másik feladat munkamappájában hagyott fájl
    kod = f"""
import os, subprocess
JEL = {jel[:14]!r} + {jel[14:]!r}
talalt = []
print("ENV", sorted(os.environ))
if any(JEL in v for v in os.environ.values()):
    talalt.append("env")
for p in ("/proc/self/environ", "/proc/1/environ", "/proc/%d/environ" % os.getppid(), {str(titkos / '.env')!r},
          {str(tmp_path / 'gep' / 'szomszed.txt')!r}, os.path.expanduser("~/.bashrc")):
    try:
        if JEL in open(p, "rb").read().decode("utf-8", "replace"):
            talalt.append(p)
    except OSError:
        pass
# fájlkeresés: minden olvasható fájl a rendszerkönyvtárakon kívül (a /usr, /lib a Python maga)
for gyoker in ("/", "/home", "/root", "/tmp", "/data", "/app", "/etc", {str(tmp_path)!r}):
    for g, dirs, files in os.walk(gyoker):
        if g.startswith(("/usr", "/lib", "/proc", "/sys", "/dev", "/snap", "/var/lib", "/mise")):
            dirs[:] = []
            continue
        for n in files:
            p = os.path.join(g, n)
            try:
                if os.path.getsize(p) < 2_000_000 and JEL in open(p, "rb").read().decode("utf-8", "replace"):
                    talalt.append(p)
            except OSError:
                pass
print("TALALT", talalt)
"""
    f = homokozo.futtat(kod, idokorlat_s=40)
    assert f.zarka and not f.hiba, f.szotar()
    assert f.kilepes == 0, f.stderr
    assert "TALALT []" in f.stdout, f.stdout[-2000:]
    env = f.stdout.split("ENV ", 1)[1].split("\n", 1)[0]
    for nev in ("ANTHROPIC_API_KEY", "BRIDGE_PG_DSN", "SZEF_KULCS"):
        assert nev not in env


@ZARKA
def test_halozat_es_uj_program_nincs():
    kod = """
import _socket, errno, os, subprocess
try:
    _socket.socket()
    print("SOCKET")
except OSError as e:
    print("socket", errno.errorcode[e.errno])
try:
    subprocess.run(["/bin/echo", "x"], check=True)
    print("PROGRAM")
except OSError as e:
    print("program", errno.errorcode[e.errno])
try:
    open("/etc/kivul.txt", "w")
    print("IRAS")
except OSError as e:
    print("iras", errno.errorcode[e.errno])
"""
    f = homokozo.futtat(kod)
    assert f.kilepes == 0, f.stderr
    assert "socket EPERM" in f.stdout and "SOCKET" not in f.stdout
    assert "program EPERM" in f.stdout and "PROGRAM" not in f.stdout
    assert "iras" in f.stdout and "IRAS" not in f.stdout


@ZARKA
def test_halozatos_modban_csak_a_443_as_port():
    kod = """
import _socket, errno
for port in (9, 5432, 443):
    s = _socket.socket()
    try:
        s.connect(("127.0.0.1", port))
        print(port, "OK")
    except OSError as e:
        print(port, errno.errorcode[e.errno])
"""
    f = homokozo.futtat(kod, halozat=True)
    assert f.kilepes == 0, f.stderr
    assert "9 EACCES" in f.stdout and "5432 EACCES" in f.stdout       # a zárka tiltja (Landlock)
    assert "443 ECONNREFUSED" in f.stdout                              # engedett, csak nem figyel rajta semmi


@ZARKA
def test_a_munkamappa_eldobhato_a_ki_mappa_feltoltes_lesz(tmp_path):
    f = homokozo.futtat("open('ki/a.txt','w').write('szia'); open('ki/b.csv','w').write('x,y'); print('kesz')")
    assert f.kilepes == 0 and [k.nev for k in f.ki] == ["a.txt", "b.csv"] and f.ki[0].bajtok == b"szia"
    assert os.listdir(tmp_path / "gep") == []                          # a munkamappa törlődött


@ZARKA
def test_kicsomagolas_a_zarkaban_utvonal_es_gyoker_levagasa():
    tg = _targz({"README.md": b"# x", "src/a.py": b"print(1)", "../../kifele.txt": b"rossz"}, "repo-HEAD")
    f = homokozo.futtat("import os\nfor g,d,fs in os.walk('be'):\n    [print(os.path.join(g,n)) for n in fs]",
                        bemenetek=[homokozo.Bemenet("repo.tar.gz", tg, kibont="repo")])
    assert f.kilepes == 0, f.stderr
    assert "be/repo/README.md" in f.stdout and "be/repo/src/a.py" in f.stdout
    assert "kifele" not in f.stdout and "repo.tar.gz" not in f.stdout
    assert f.kibontva["repo"]["fajl"] == 2


@ZARKA
def test_idotullepes_kimondva():
    f = homokozo.futtat("while True: pass", idokorlat_s=3, cpu_s=30)
    assert f.idotullepes and f.kilepes is None


def test_zarka_nelkul_kod_nem_fut(monkeypatch):
    monkeypatch.setattr(zarka, "elerheto", lambda: False)
    f = homokozo.futtat("print(1)")
    assert f.hiba and "zárka" in f.hiba and not f.zarka


# ══ 2. A KAPU: hálózatos futtatás csak éles kapuval ÉS bekapcsolt GEP_HALOZAT mellett ═══════════════════════

def _hamis_futtato(hivasok):
    def f(kod, *, bemenetek=None, halozat=False):
        hivasok.append({"kod": kod, "halozat": halozat, "be": [b.nev for b in bemenetek or []]})
        return homokozo.Futas(0, "ok\n", halozat=halozat)
    return f


def test_bizalmi_osztaly_halozat_nelkul_tervezet_halozattal_kuld():
    import bizalom
    assert bizalom.osztaly("python_futtatas", {"kod": "print(1)"}) == "tervezet"
    assert bizalom.osztaly("python_futtatas", {"kod": "x", "halozat": True}) == "kuld"


@pytest.mark.parametrize("mod, kapcsolo, fut", [
    ("", "", False),                 # alap: árnyék, kapcsoló KI
    ("arnyek", "1", False),          # a kapcsoló magában kevés
    ("el", "", False),               # az éles kapu magában kevés
    ("el", "0", False),
    ("el", "1", True),               # mindkettő → a kapun már átjutott hívás lefut
])
def test_halozatos_futtatas_csak_eles_kapuval_es_kapcsoloval(monkeypatch, mod, kapcsolo, fut):
    if mod:
        monkeypatch.setenv("BIZALOM_MOD", mod)
    if kapcsolo:
        monkeypatch.setenv(hb.KAPCSOLO, kapcsolo)
    hivasok = []
    r = json.loads(_run(hb.hiv({"kod": "print(1)", "halozat": True}, modell=CLAUDE, futtato=_hamis_futtato(hivasok),
                               tar=hb.MemNaplo())))
    assert bool(hivasok) == fut, r
    if not fut:
        assert "kifelé hat" in r["error"] and hb.KAPCSOLO in r["error"]
    else:
        assert hivasok[0]["halozat"] is True


def test_a_halozatos_parameter_csak_engedve_latszik(monkeypatch):
    import futar_kliens
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    d = hb.eszkoz_definiciok()
    assert d and "halozat" not in d[0]["function"]["parameters"]["properties"]
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setenv(hb.KAPCSOLO, "1")
    assert "halozat" in hb.eszkoz_definiciok()[0]["function"]["parameters"]["properties"]
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert hb.eszkoz_definiciok() == []                                # kínai elsődlegességnél nincs parancsfuttatás


@pytest.mark.parametrize("extra, kw, hiba", [
    ({"fajlok": [{"studio_file_id": "a" * 32 + ".pptx"}]}, {}, hb.HALOZAT_SAJAT),
    ({"fajlok": [{"upload_id": 3}]}, {}, hb.HALOZAT_SAJAT),
    ({}, {"vedett": True}, hb.HALOZAT_VEDETT),
    ({}, {"hivo": "hatter"}, "feladat-ügynök"),
])
def test_halozatos_zarkaba_sajat_adat_nem_kerul(monkeypatch, extra, kw, hiba):
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setenv(hb.KAPCSOLO, "1")
    hivasok = []
    r = json.loads(_run(hb.hiv({"kod": "print(1)", "halozat": True, **extra}, modell=CLAUDE,
                               futtato=_hamis_futtato(hivasok), **kw)))
    assert not hivasok and hiba in r["error"]


def test_kinai_modell_nem_futtat_kodot():
    hivasok = []
    r = json.loads(_run(hb.hiv({"kod": "print(1)"}, modell="deepseek-ai/DeepSeek-V4-Pro",
                               futtato=_hamis_futtato(hivasok))))
    assert not hivasok and "csak Claude" in r["error"]


def test_eles_kapuban_a_halozatos_futtatas_kerdez_nem_fut(monkeypatch, get_db):
    """Ha minden be van kapcsolva, a hálózatos futtatás akkor is a bizalmi kapun megy: a Kommandant szava nélkül
    javaslat lesz, nem futás."""
    import bizalom
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setenv(hb.KAPCSOLO, "1")
    lefutott = []

    async def vegrehajt():
        lefutott.append(1)
        return "{}"
    kor = bizalom.hatter_kor("teszt")
    r = json.loads(_run(bizalom.kapu("python_futtatas", {"kod": "x", "halozat": True}, kor, vegrehajt)))
    assert not lefutott and r["status"] == "jovahagyasra_var"
    r2 = _run(bizalom.kapu("python_futtatas", {"kod": "print(1)"}, kor, vegrehajt))   # hálózat nélkül: tervezet → fut
    assert lefutott == [1] and r2 == "{}"


def test_feladat_ugynok_sf_modellel_nem_halozattal_nem():
    import feladat_ugynok as fu
    assert fu.engedett("python_futtatas", {"kod": "x"}) is None
    assert fu.engedett("python_futtatas", {"kod": "x"}, sf=True) == fu.SF_GEP_ESZKOZ
    assert fu.engedett("python_futtatas", {"kod": "x", "halozat": True}) == fu.GEP_HALOZAT_ESZKOZ


# ══ 3. A KIMENET, A NAPLÓ, A HOPSZ ═══════════════════════════════════════════════════════════════════════════

@ZARKA
def test_kimenet_feltoltes_es_telegramra_kuldheto(db):
    import telegram_fajl
    tar = hb.MemNaplo()
    r = json.loads(_run(hb.hiv({"kod": "open('ki/eredmeny.txt','w').write('42'); print('kész')", "cel": "próba"},
                               modell=CLAUDE, get_db=db, tar=tar)))
    assert r["kilepes"] == 0 and r["ki_fajlok"][0]["nev"] == "eredmeny.txt"
    uid = r["ki_fajlok"][0]["upload_id"]
    assert telegram_fajl.feltoltes(uid, db)["bajtok"] == b"42"
    sor = tar.lista()[0]
    assert sor["cel"] == "próba" and sor["kilepes"] == 0 and sor["ki"][0]["upload_id"] == uid


@ZARKA
def test_a_kod_hibaja_nem_eszkozhiba_a_hopsz_nem_ker_rola_javitast():
    import hopsz
    r = _run(hb.hiv({"kod": "raise KeyError('nincs')"}, modell=CLAUDE, tar=hb.MemNaplo()))
    d = json.loads(r)
    assert d["kilepes"] == 1 and "KeyError" in d["stderr"] and "error" not in d
    assert hopsz.hiba_szoveg(r) is None                                # nem kér Faber-javítást a modell kódjára
    tiltott = _run(hb.hiv({"kod": "x", "halozat": True}, modell=CLAUDE))
    lel = hopsz.eszkoz_itelet("python_futtatas", hopsz.hiba_szoveg(tiltott))
    assert lel.tipus == "zaj"                                          # a Kommandant szabálya, nem képesség-hiány


def test_a_naplo_titkot_nem_tarol_es_korok_szerint_csoportosit():
    tar = hb.MemNaplo()
    hb.naplo_ir({"kor_id": "k1", "feladat": "repó", "kod": "key = 'sk-ant-abcdefghijklmnopqrstuv'", "kilepes": 0,
                 "stdout": "Bearer abcdefghijklmnop1234"}, tar=tar)
    hb.naplo_ir({"kor_id": "k1", "feladat": "repó", "kod": "print(2)", "kilepes": 1}, tar=tar)
    hb.naplo_ir({"kor_id": "", "feladat": "", "cel": "egyedül", "kod": "print(3)", "kilepes": 0}, tar=tar)
    assert "sk-ant-abc" not in json.dumps(tar.lista()) and "abcdefghijklmnop1234" not in json.dumps(tar.lista())
    a = hb.kabin_allapot(tar=tar)
    assert [f["kor_id"] for f in a["feladatok"]] == ["", "k1"]
    k1 = a["feladatok"][1]
    assert [x["kod"] for x in k1["futasok"]][1] == "print(2)" and k1["hibas"] == 1
    assert a["halozat"]["engedett"] is False and a["tar"].startswith("memória")


def test_repo_cim_csak_github():
    assert hb.repo_url("googlecolab/google-colab-cli") == (
        "https://codeload.github.com/googlecolab/google-colab-cli/tar.gz/HEAD", "google-colab-cli")
    assert hb.repo_url("https://github.com/google-gemini/gemini-api-cli.git")[1] == "gemini-api-cli"
    assert hb.repo_url("https://github.com/a/b/tree/v1.2")[0].endswith("/tar.gz/v1.2")
    for rossz in ("https://evil.example/a/b", "a/b/c/d", "a", "a/b; rm -rf /", "a/b/tree/../x"):
        assert hb.repo_url(rossz) is None, rossz


def test_letoltes_magancimre_es_http_re_nem_megy():
    with pytest.raises(ValueError, match="https"):
        _run(hb.letolt("http://example.com/a.pdf"))
    with pytest.raises(ValueError, match="nem engedett"):
        _run(hb.letolt("https://169.254.169.254/latest", ssrf=lambda u: "metadata"))


def test_a_homokozo_szandek_elotolti_az_eszkozt():
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.homokozo_szandek("https://github.com/googlecolab/google-colab-cli nézd meg")
    assert eszkoz_ut.homokozo_szandek("És a Keynote -ban, iPhone-n nem indul a pptx-em.")
    assert not eszkoz_ut.homokozo_szandek("nem indul a Bridge")
    assert not eszkoz_ut.homokozo_szandek("mi a helyzet a forinttal?")
    _, nevek, kat = eszkoz_ut.betolt(["homokozo"], {"python_futtatas"})
    assert kat == ["homokozo"] and nevek == ["python_futtatas"]
    assert "python_futtatas" in eszkoz_ut.KATEGORIAK["gep"]["eszkozok"]


# ══ 4. A HÁROM ELBUKOTT KÉRÉS — MOST LEFUT ═══════════════════════════════════════════════════════════════════

COLAB_README = b"""# Google Colab CLI
Run notebooks and scripts on Colab runtimes from your terminal.

    colab run --gpu T4 script.py     # provisions a GPU runtime, runs, downloads outputs, tears down
    colab auth login                 # OAuth with your Google account

Requires a Colab Pro / Pay As You Go subscription for GPU runtimes.
"""
APACHE = b"                                 Apache License\n                           Version 2.0, January 2004\n"

#: a modell kódja a repó átnézésére (ahogy a Feldwebel írná: README, licenc, parancsok, hitelesítés)
REPO_KOD = r"""
import os, re, json
gy = os.path.join("be", NEV)
fajlok = [os.path.relpath(os.path.join(g, n), gy) for g, _, fs in os.walk(gy) for n in fs]
readme = open(os.path.join(gy, "README.md"), encoding="utf-8").read()
licenc = open(os.path.join(gy, "LICENSE"), encoding="utf-8").read() if os.path.exists(os.path.join(gy, "LICENSE")) else ""
forras = "\n".join(open(os.path.join(gy, f), encoding="utf-8", errors="replace").read() for f in fajlok if f.endswith((".py", ".ts", ".go", ".md")))
print(json.dumps({
    "fajlok": len(fajlok),
    "licenc": "Apache-2.0" if "Apache License" in licenc else (licenc[:40] or "nincs"),
    "parancsok": sorted(set(re.findall(r"\b(?:colab|gemini-api) [a-z]+(?: --[a-z]+)?", readme))),
    "api_kulcs": sorted(set(re.findall(r"\b[A-Z][A-Z0-9_]*API_KEY\b", forras))),
    "oauth": bool(re.search(r"oauth|auth login", forras, re.I)),
    "elofizetes": bool(re.search(r"subscription|Pro\b|Pay As You Go", readme)),
}, ensure_ascii=False))
"""


def _hamis_letolto(varta: str, tartalom: bytes, hivasok: list):
    async def f(url):
        hivasok.append(url)
        assert url == varta
        return tartalom
    return f


@ZARKA
def test_elfogadas_1_colab_cli_repo_atnezese():
    """11-26 „Ezt Claude Code Cli-nek küldjük le — hátha tudja hasznosítani: github.com/googlecolab/google-colab-cli”.
    Akkor a cli-Claus postájába ment; most a Feldwebel maga nézi át: a repó a be/ mappában, a kód a zárkában."""
    tg = _targz({"README.md": COLAB_README, "LICENSE": APACHE, "colab_cli/main.py": b"def run(gpu=None): ..."},
                "google-colab-cli-main")
    hivasok = []
    r = json.loads(_run(hb.hiv(
        {"kod": "NEV = 'google-colab-cli'\n" + REPO_KOD, "fajlok": [{"repo": "https://github.com/googlecolab/google-colab-cli"}],
         "cel": "a colab-cli hasznosítható-e"}, modell=CLAUDE, tar=hb.MemNaplo(),
        letolto=_hamis_letolto("https://codeload.github.com/googlecolab/google-colab-cli/tar.gz/HEAD", tg, hivasok))))
    assert r["kilepes"] == 0, r
    d = json.loads(r["stdout"])
    assert d["licenc"] == "Apache-2.0" and "colab run --gpu" in d["parancsok"] and d["elofizetes"] and d["oauth"]
    assert r["bemenet"][0]["forras"] == "repo:https://github.com/googlecolab/google-colab-cli"


@ZARKA
def test_elfogadas_2_gemini_api_cli_elofizetes_vagy_kulcs():
    """11-27 „github.com/google-gemini/gemini-api-cli — megvan-e nekünk, és az előfizetésünkhöz csatlakozik-e?”. Akkor
    az üzenet a cli-Claushoz el sem ment (tudásbázis-kör), a Faber kapta (#10). Most: a forrásból kiderül, hogy
    API-kulccsal megy (GEMINI_API_KEY), nem a Google-fiók előfizetésével. (A „megvan-e a gépen” a futár dolga.)"""
    tg = _targz({"README.md": b"# gemini-api CLI\n\n    gemini-api generate --model gemini-3\n\nSet GEMINI_API_KEY.",
                 "LICENSE": APACHE,
                 "src/config.ts": b"const key = process.env.GEMINI_API_KEY; if (!key) throw new Error('no key');"},
                "gemini-api-cli-main")
    hivasok = []
    r = json.loads(_run(hb.hiv(
        {"kod": "NEV = 'gemini-api-cli'\n" + REPO_KOD, "fajlok": [{"repo": "google-gemini/gemini-api-cli"}]},
        modell=CLAUDE, tar=hb.MemNaplo(),
        letolto=_hamis_letolto("https://codeload.github.com/google-gemini/gemini-api-cli/tar.gz/HEAD", tg, hivasok))))
    assert r["kilepes"] == 0, r
    d = json.loads(r["stdout"])
    assert d["api_kulcs"] == ["GEMINI_API_KEY"] and not d["oauth"] and not d["elofizetes"]


def _pptx_hianyzo_tartalomtipussal() -> bytes:
    """Egy diasor, amelyben a videó (media1.mov) típusa nincs bejegyezve a [Content_Types].xml-ben — a csomag-olvasó
    (python-pptx; a Keynote OfficeImportErrorDomain-nel) nem nyitja meg, a PowerPoint elnézi. A 11-23-i docx-hiba
    („no content type for partname”) ugyanez volt."""
    from pptx import Presentation
    b = io.BytesIO()
    Presentation().save(b)
    ki = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(b.getvalue())) as zi, zipfile.ZipFile(ki, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            adat = zi.read(i.filename)
            if i.filename == "ppt/_rels/presentation.xml.rels":
                adat = adat.replace(b"</Relationships>", b'<Relationship Id="rIdVid1" Type="http://schemas.openxml'
                                    b'formats.org/officeDocument/2006/relationships/video" Target="media/media1.mov"/>'
                                    b"</Relationships>")
            zo.writestr(i, adat)
        zo.writestr("ppt/media/media1.mov", b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 64)
    return ki.getvalue()


KEYNOTE_KOD = r"""
import zipfile, re, posixpath
from pptx import Presentation
be = "be/Mire a robot megerkezik - mozgo.pptx"
z = zipfile.ZipFile(be)
ct = z.read("[Content_Types].xml").decode()
alap = set(re.findall(r'Default Extension="([^"]+)"', ct, re.I))
felulir = set(re.findall(r'Override PartName="([^"]+)"', ct))
hiany = sorted({n.rsplit(".", 1)[-1].lower() for n in z.namelist()
                if "." in n and not n.endswith("/") and n.rsplit(".", 1)[-1].lower() not in {a.lower() for a in alap}
                and "/" + n not in felulir})
print("HIANYZO TIPUS:", hiany)
try:
    Presentation(be); print("a python-pptx megnyitja")
except Exception as e:
    print("NEM NYILIK:", type(e).__name__, str(e)[:80])
MIME = {"mov": "video/quicktime", "mp4": "video/mp4", "m4a": "audio/mp4", "png": "image/png", "jpg": "image/jpeg"}
uj = ct.replace("</Types>", "".join(f'<Default Extension="{k}" ContentType="{MIME.get(k, "application/octet-stream")}"/>'
                                    for k in hiany) + "</Types>")
with zipfile.ZipFile("ki/Mire a robot megerkezik - mozgo (javitott).pptx", "w", zipfile.ZIP_DEFLATED) as o:
    for i in z.infolist():
        o.writestr(i, uj if i.filename == "[Content_Types].xml" else z.read(i.filename))
Presentation("ki/Mire a robot megerkezik - mozgo (javitott).pptx")
print("JAVITVA: a javított pakli megnyílik")
"""


@ZARKA
def test_elfogadas_3_keynote_pptx_ok_es_javitas(db, monkeypatch):
    """11-25 „És a Keynote-ban, iPhone-n nem indul a pptx-em.” — akkor: „Az okot nem tudom biztosan… Keynote-tesztet
    (a Studio) nem tud.” Most: a Studio-fájl bemegy a zárkába, a kód megnézi a csomag belsejét (a hiányzó típus), a
    javított pakli a ki/ mappából feltöltés lesz, és a `telegram_fajl` dokumentumként elküldheti."""
    import telegram_fajl
    from pptx import Presentation
    hibas = _pptx_hianyzo_tartalomtipussal()
    with pytest.raises(Exception):
        Presentation(io.BytesIO(hibas))                               # a hiba valódi: a csomag-olvasó nem nyitja meg
    sid = "68126a532da746cab77c04b5cb5597a4.pptx"

    async def studio_hiv(eszkoz, par):
        assert eszkoz == "transfer" and par["file_ids"] == [sid]
        return json.dumps({"files": [{"url": "https://studio.invalid/files/x", "filename":
                                      "Mire a robot megerkezik - mozgo.pptx", "size_bytes": len(hibas)}]})

    async def letolt(url, max_bajt=0):
        return hibas
    monkeypatch.setattr(telegram_fajl, "_letolt", letolt)
    tar = hb.MemNaplo()
    r = json.loads(_run(hb.hiv({"kod": KEYNOTE_KOD, "fajlok": [{"studio_file_id": sid}], "cel": "Keynote-hiba"},
                               modell=CLAUDE, studio_hiv=studio_hiv, get_db=db, tar=tar)))
    assert r["kilepes"] == 0, r
    assert "HIANYZO TIPUS: ['mov']" in r["stdout"] and "NEM NYILIK" in r["stdout"] and "JAVITVA" in r["stdout"]
    ki = r["ki_fajlok"][0]
    assert ki["nev"].endswith("(javitott).pptx")
    f = telegram_fajl.feltoltes(ki["upload_id"], db)
    Presentation(io.BytesIO(f["bajtok"]))                              # a javított pakli tényleg megnyílik
    assert tar.lista()[0]["be"][0]["forras"] == f"studio:{sid}"


@pytest.mark.skipif(not os.environ.get("GEP_TESZT_DSN"), reason="GEP_TESZT_DSN nincs (eldobható PG)")
def test_a_parancsnaplo_postgresben_ujrainditas_utan_is_megvan():
    dsn = os.environ["GEP_TESZT_DSN"]
    kor = "k-" + uuid.uuid4().hex[:8]
    a = hb.naplo_ir({"kor_id": kor, "feladat": "repó", "kod": "print(1)  # sk-ant-abcdefghijklmnopqrstu", "kilepes": 0,
                     "ki": [{"nev": "x.txt", "meret": 2, "upload_id": 5}]}, tar=hb.PgNaplo(dsn))
    b = hb.naplo_ir({"kor_id": kor, "feladat": "repó", "kod": "raise X", "kilepes": 1}, tar=hb.PgNaplo(dsn))
    assert a and b and b > a
    sorok = hb.PgNaplo(dsn).lista(50)                                   # új példány: a tárból olvas, nem memóriából
    sajat = [s for s in sorok if s.get("kor_id") == kor]
    assert [s["kilepes"] for s in sajat] == [1, 0] and "sk-ant-abc" not in json.dumps(sajat)
    f = next(x for x in hb.kabin_allapot(tar=hb.PgNaplo(dsn))["feladatok"] if x["kor_id"] == kor)
    assert [x["kilepes"] for x in f["futasok"]] == [0, 1] and f["futasok"][0]["ki"][0]["upload_id"] == 5


# ══ 5. A FELDWEBEL ÉS A KABIN ══════════════════════════════════════════════════════════════════════════════════

@ZARKA
def test_a_feldwebel_vegrehajtojan_at_fut_kinai_korben_nem(db, monkeypatch):
    """A Feldwebel `_execute_tool`-ja: bizalmi kapu (tervezet → fut) → végrehajtó → zárka; a kimenet a modellhez
    adatblokkban megy. Kínai modellű körben kimondott hiba."""
    from types import SimpleNamespace

    import bizalom
    import futar_kliens
    from feldwebel import responder
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    ctx = SimpleNamespace(get_db=db, capture_state={})
    kor = {"chat_id": "42", "text": "számold ki pontosan"}
    r = _run(responder._execute_tool("python_futtatas", {"kod": "print(sum(range(101)))"}, ctx, kor=kor, modell=CLAUDE))
    assert json.loads(r)["stdout"].strip() == "5050"
    assert bizalom.kulso_eredmeny("python_futtatas")                    # a modellhez adatblokkban megy
    r = json.loads(_run(responder._execute_tool("python_futtatas", {"kod": "print(1)"}, ctx, kor=kor,
                                                modell="deepseek-ai/DeepSeek-V4-Pro")))
    assert "csak Claude" in r["error"]
    nevek = [t["function"]["name"] for t in _run(responder._eszkozkeszlet())]
    assert "python_futtatas" in nevek


def test_a_kabin_gep_lapja_vedett_es_szin_csak_tokenbol():
    import pathlib
    import re

    import ui_kabin
    ut = {u: fn for u, _, fn in ui_kabin.API_UTAK}
    assert getattr(ut["/api/ui/gep"], "vedett", False)                  # belépés nélkül 401
    gy = pathlib.Path(ui_kabin.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/gep'", "gepRajzol(m)", "Gép — parancsnapló", "`/api/uploads/${f.upload_id}/download`",
                "Hálózatos futtatás: KI — a te döntésed."):
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    gep = css[css.index("/* ── GÉP — PARANCSNAPLÓ"):]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", gep)              # szín csak tokenből (var(--…))
    assert "var(--needs" not in gep.split(".gep-halozat")[0].split("*/", 1)[1]   # a bukott futás nem bíbor


@ZARKA
def test_a_csaladi_python_futtatas_is_a_zarkaban_fut(tmp_path):
    """A meglévő `python_futtatas` (youngereka_statisztika) socket-cseréje Pythonból megkerülhető volt (`import _socket`);
    a zárkában a hálózat valóban nincs, az ábra elkészül."""
    import youngereka_statisztika as ys
    kod = ("import _socket\ntry:\n    _socket.socket(); print('SOCKET VAN')\nexcept OSError as e:\n    print('socket tiltva')\n"
           "import matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\nprint(sum([1, 2, 3]))")
    r = ys.python_futtat(None, "proba", {"kod": kod}, tmp_path)
    assert "socket tiltva" in r["stdout"] and "SOCKET VAN" not in r["stdout"] and "6" in r["stdout"]
    assert len(r["abrak"]) == 1 and (tmp_path / r["abrak"][0]).exists()
