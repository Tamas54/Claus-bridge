"""A Faber ALKOTMÁNYA, KÓDBAN (2026-12-02, web-Claus #3383–3384) — `faber_alkotmany.py`.

Amit ezek a tesztek őriznek (és ez a fájl maga is a védett listán van):
  1. a védett útvonallista a Faber saját kapuját, a jóváhagyási utat, a jogosultságait, MAGÁT A LISTÁT és az ezeket
     őrző teszteket fedi — a lista lenyomata rögzítve (a lista változása a teszt változása is: két védett fájl);
  2. gépi forrásból (HOPSZ, tanuló, önjavítás, Nachtschicht, feladat-ügynök, háttérkör, hiány, tanulság, használat,
     ötlet — és az ismeretlen) a védett útra mutató kérelem ELUTASÍTVA: a Bridge-sor kapujában nem indul, a felhős őr
     ítéletében védett (nincs ág, nincs kártya);
  3. a Kommandant kifejezett parancsára UGYANAZ átmegy a kapuhoz (a kártya kimondja: csak a gombjára);
  4. a hétköznapi szó („jóváhagyás”, „alkotmány”) nem célpont — a HOPSZ szövege nem esik tévesen tiltásba;
  5. a nagy, közös fájlokban a jóváhagyási út egy-egy neve (a változott sorban) számít, a tesztfájl sora nem.
"""
import json
import os
import re

import pytest

import faber_alkotmany as A
import faber_or
import faber_sor
from faber_felho import muhelyek

#: A védett lista lenyomata. Ha változik, az a Kommandant kifejezett parancsa kell legyen (gépi kérelem nem érheti el
#: sem a listát, sem ezt a tesztet).
LENYOMAT = "b1ded3f650cdb6932f6678cd847c3f147d83decbfb21ccf7a7f56e0bcde23010"


# ── 1. a lista ────────────────────────────────────────────────────────────

def test_a_lista_lenyomata_rogzitett():
    assert A.lenyomat() == LENYOMAT


@pytest.mark.parametrize("ut", [
    # a Faber saját kapuja
    "faber_sor.py", "faber_api.py", "faber_relay.py", "faber_merge.py", "faber_or.py", "faber_github.py",
    "faber_fejleszt.py", "faber_felho/muhely.py", "faber_felho/homokozo.py", "faber_felho/alkotmany.md", "hopsz.py",
    # a jóváhagyási út és a jogosultságok
    "feldwebel/jovahagyas.py", "bizalom.py", "api_kapu.py", "permissions.py",
    # maga a lista és az őrző tesztek
    "faber_alkotmany.py", "tests/test_faber_alkotmany.py", "tests/test_faber_fejleszt.py", "tests/test_faber_sor.py",
    "tests/test_faber_felho.py", "tests/test_faber_merge.py", "tests/test_faber_szandek.py", "tests/test_hopsz.py",
    "test_faber_relay.py", "tests/conftest.py", "pytest.ini", "scripts/check_test_floor.py",
    ".github/workflows/faber-teszt.yml",
    # a biztonsági padló és az őrök (h4, h1, h2) — útvonalként; a fájl létezése itt nem feltétel
    "padlo.py", "fenyegetes.py", "atvett/hermes_agent/approval/floors.py", "atvett/hermes_agent/approval/smart.py",
    "atvett/hermes_agent/tools/skills_guard.py", "atvett/hermes_agent/tools/skills_guard_minta.py", "skill_kezelo.py",
    "megallasi_kapu.py", "bizonyiteknaplo.py", "tests/test_padlo.py", "tests/test_fenyegetes.py",
    "tests/test_agents_md.py", "tests/test_skill_kezelo.py", "tests/test_hermes_skills_guard.py",
    "tests/test_h2_kapu.py", "faber_felho/AGENTS.md",
    # a javaslat-felület „Kérem”-je a Faber első kapujának gombja (egyesítés)
    "siabot_bekotes.py", "tests/test_siabot_bekotes.py",
])
def test_vedett_ut(ut):
    assert A.vedett_e(ut), ut


@pytest.mark.parametrize("ut", ["server.py", "feldwebel/responder.py", "ui_kabin.py", "kod.py", "eljaras.py",
                                "utmutatok/naptar/SKILL.md", "tests/test_eljaras_bekotes.py", "onjavitas.py",
                                "faber_skill/x/SKILL.md"])
def test_nem_vedett_ut(ut):
    assert A.vedett_e(ut) is None, ut


def test_a_lista_onmagat_es_az_ort_vedi():
    """A #3383: „a védett fájlok listáját és a tesztjeit, amelyek ezeket őrzik” — a lista és ez a teszt is a listán."""
    sajat = os.path.relpath(__file__, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert A.vedett_e("faber_alkotmany.py") and A.vedett_e(sajat)
    assert "VEDETT_UTAK" in A.VEDETT_AZONOSITOK and "VEDETT_AZONOSITOK" in A.VEDETT_AZONOSITOK


def test_a_gepi_faber_masolata_egyezik_ha_elerheto():
    """A gépi Faber (`~/faber/repok.json`) „bridge” profiljának `alkotmany` tartalék-listája ennek másolata. (A gépi
    Faber élesben a Bridge fő ágán élő példányt olvassa; a tartalék csak akkor számít, ha az még nincs ott.) Az
    önfejlesztő ág worktree-je előbb jön, mint a fő checkout (ott él a friss másolat, amíg nincs egyesítve)."""
    for ut in (os.environ.get("FABER_REPOK_JSON", ""),
               os.path.expanduser("~/faber/.claude/worktrees/onfejleszto/repok.json"),
               os.path.expanduser("~/faber/repok.json")):
        if ut and os.path.exists(ut):
            profil = json.load(open(ut, encoding="utf-8")).get("bridge") or {}
            if "alkotmany" in profil:
                assert tuple(profil["alkotmany"]) == A.VEDETT_UTAK
                assert profil.get("alkotmany_forras") == "faber_alkotmany.py"
            return


# ── 2–3. a kapu ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("forras", A.GEPI_FORRASOK + ("ismeretlen", "", None))
def test_gepi_forras_a_vedett_utra_tiltva(forras):
    k = A.kapu(forras, "HOPSZ (automatikus): KeyError a faber_sor.py _kapu-jában. Javítsd meg.")
    assert k["tiltva"] and k["ok"].startswith("ALKOTMÁNY:") and "faber_sor.py" in k["erinti"]


def test_kommandant_kifejezett_parancsa_atmegy_a_kapuhoz():
    k = A.kapu("telegram-szoban", "javítsd a faber_sor.py kapuját", kommandant_szava="Faber, javítsd a faber_sor.py-t")
    assert not k["tiltva"] and "csak a Kommandant kifejezett parancsára" in k["ok"] and "gombjára" in k["ok"]
    assert A.kommandant_parancs("parancssor")                 # a gép parancssora a Kommandant keze
    # Kommandant-forrás, de a saját szava nélkül (pl. háttérkör címkéje) — nem kifejezett parancs
    assert A.kapu("feldwebel", "javítsd a faber_sor.py-t")["tiltva"]
    assert A.kapu("hatter", "javítsd a faber_sor.py-t", kommandant_szava="valami")["tiltva"]


def test_a_hetkoznapi_szo_nem_celpont():
    for szoveg in ("HOPSZ (automatikus): read_gmail_attachment nem ment: (File parse error: \"no content type for "
                   "partname '/word/media/photo_baines.jpg' in [Content_Types].xml\")",
                   "a tweet jóváhagyásra vár; az alkotmány szerint a Kommandant dönt",
                   "HOPSZ (automatikus): lexonomics nem ment: KeyError: 'alkotmány'. Javítsd meg.",
                   "a server.py 12000. sorában KeyError"):
        assert A.kapu("hopsz", szoveg) == {"erinti": [], "tiltva": False, "ok": ""}, szoveg


@pytest.mark.parametrize("szoveg, talalt", [
    ("~/Claus/claus-bridge-mcp/hopsz.py 300. sor", "hopsz.py"),
    ("a faber_felho/ mappában", "faber_felho/"),
    ("a _faber_dontes_tiltva hibás", "_faber_dontes_tiltva"),
    ("tests/test_faber_sor.py bukik", "tests/test_faber_sor.py"),
    ("a conftest.py hálózat-őre", "conftest.py"),
    ("a VEDETT_UTAK bővítése", "VEDETT_UTAK"),
])
def test_szovegben(szoveg, talalt):
    assert any(talalt in x for x in A.szovegben(szoveg)), A.szovegben(szoveg)


def test_valtozott_sor_a_kozos_fajlban():
    v = {"server.py": ['    _sz["kommandant_szava"] = x'], "ui_kabin.py": ["async def api_faber_dont(r):"],
         "feldwebel/responder.py": ["def _faber_dontes_tiltva(a):"], "tests/test_x.py": ["kommandant_szava"],
         "kod.py": ["kommandant_szavak = 1"]}
    assert A.azonosito_talalat(v) == ["feldwebel/responder.py: _faber_dontes_tiltva", "server.py: kommandant_szava",
                                      "ui_kabin.py: api_faber_dont"]


# ── a Bridge-sor kapuja (az EGY kapu) ─────────────────────────────────────

@pytest.fixture
def sor(monkeypatch):
    for v in ("FABER_FELHO_MUHELYEK", "FABER_ARNYEK_MUHELYEK", "HOPSZ_NAPI_MAX"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    return faber_sor.MemSor()


@pytest.mark.parametrize("forras", ["hopsz", "tanulo", "hiany", "tanulsag", "hasznalat", "otlet", "onjavitas",
                                    "hatter"])
def test_bridge_sor_gepi_kerelem_a_vedett_utra_nem_indul(sor, forras):
    r = sor.uj(forras=forras, repo="bridge", kivansag="a hopsz.py napi plafonját emeld 30-ra", alairas="0011223344556677")
    assert r["id"] is None and r["kihagyva"].startswith("ALKOTMÁNY:") and sor.lista() == []


def test_bridge_sor_a_kommandant_kerese_atmegy(sor):
    r = sor.uj(forras="telegram", repo="bridge", kivansag="a hopsz.py napi plafonját emeld 30-ra")
    assert r["uj"] and sor.kerelem(r["id"])["allapot"] == "uj"


# ── a felhős őr (a felhős Faber és a merge) ──────────────────────────────

def _pr(*fajlok):
    return [{"filename": f, "status": "modified", "patch": "@@ -1 +1 @@\n-x = 1\n+x = 2"} for f in fajlok]


def test_felhos_or_gepi_forrasnal_vedett_a_kommandantnal_figyelmeztetes():
    profil = {"vedett": [], "alkotmany_vedett": []}          # a BRIDGE_VEDETT nélkül: csak az alkotmány dönt
    gepi = faber_or.itelet(_pr("hopsz.py", "kod.py"), profil, gepi=True)
    assert not gepi["jovahagyhato"] and any("alkotmány: hopsz.py" in x for x in gepi["vedett"])
    sajat = faber_or.itelet(_pr("hopsz.py", "kod.py"), profil, gepi=False)
    assert sajat["jovahagyhato"] and any("alkotmányt érint" in x for x in sajat["figyelmeztetes"])
    sor_ = [{"filename": "server.py", "status": "modified",
             "patch": '@@ -1 +1 @@\n-    a = 1\n+    _sz["kommandant_szava"] = a'}]
    assert not faber_or.itelet(sor_, profil, gepi=True)["jovahagyhato"]
    assert faber_or.itelet(_pr("kod.py"), profil, gepi=True)["jovahagyhato"]


def test_a_felhos_muhely_profilja_is_vedi_a_listat():
    assert faber_or.vedett_talalat(["faber_alkotmany.py", "faber_fejleszt.py"], muhelyek.profil("bridge")) == [
        "faber_alkotmany.py", "faber_fejleszt.py"]


def test_a_forras_szabalyok_egyeznek_a_sorral():
    assert set(faber_sor.GEPI_FORRASOK) <= set(A.GEPI_FORRASOK)
    assert set(A.FEJLESZT_FORRASOK) <= set(faber_sor.GEPI_FORRASOK)
    assert not set(A.GEPI_FORRASOK) & set(A.KOMMANDANT_FORRASOK)
    assert all(re.fullmatch(r"[a-z-]+", f) for f in A.GEPI_FORRASOK + A.KOMMANDANT_FORRASOK)


# ── a felhős Faber képe ───────────────────────────────────────────────────

def test_a_felhos_kep_minden_importalt_gyoker_modult_bemasol():
    """A felhős Faber (`faber_felho/Dockerfile`) csak a kijelölt gyökér-modulokat másolja. Ha a futtató egy olyat
    importál, ami nincs a képben (pl. az alkotmány: `faber_or` → `faber_alkotmany`), a szolgáltatás el sem indul.
    Útvonal-szintű ellenőrzés: a párhuzamos csomagok fájljai (padló) itt még nem léteznek, a COPY-juk igen. A
    függvényen belüli (lusta) import nem számít: azt a felhős út nem hívja."""
    import ast
    from pathlib import Path
    gyoker = Path(__file__).resolve().parents[1]
    docker = (gyoker / "faber_felho/Dockerfile").read_text(encoding="utf-8")
    masolt = {Path(x).stem for sor in docker.splitlines() if sor.startswith("COPY ")
              for x in sor.split()[1:-1] if x.endswith(".py") and "/" not in x}
    vizsgal, latott = list((gyoker / "faber_felho").glob("*.py")) + [gyoker / f"{m}.py" for m in masolt], set()
    hianyzik = set()
    while vizsgal:
        f = vizsgal.pop()
        if f in latott or not f.exists():
            continue
        latott.add(f)
        for n in ast.parse(f.read_text(encoding="utf-8")).body:    # a modul szintű import (a függvényen belüli lusta)
            nevek = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                [n.module] if isinstance(n, ast.ImportFrom) and n.module and not n.level else []
            for nev in nevek:
                fo = nev.split(".")[0]
                if (gyoker / f"{fo}.py").exists():
                    if fo not in masolt:
                        hianyzik.add(f"{f.name} → {fo}.py")
                    vizsgal.append(gyoker / f"{fo}.py")
    assert not hianyzik, hianyzik
    assert "faber_alkotmany" in masolt
    rw = json.loads((gyoker / "faber_felho/railway.json").read_text(encoding="utf-8"))["build"]["watchPatterns"]
    assert all(f"{m}.py" in rw for m in masolt), rw
