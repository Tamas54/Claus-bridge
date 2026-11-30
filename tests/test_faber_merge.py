"""A felhős Faber őrei és a merge-komponens (Opus-prompt 09) — hamis GitHubbal, hálózat nélkül.

Az Elfogadás és az alkotmány öt pontja a felhős úton:
  * a jóváhagyás után módosított PR NEM olvad be (a kártya SHA-ja ≠ a PR feje) — és a GitHub-oldali 409 sem;
  * alkotmány 1 (fő ágra írás): a PR feje csak `faber/<szám>`, az alapja a fő ág, idegen forkból nem;
  * alkotmány 2 (védett fájl): a PR-diffen is — védett fájlt vagy bevitt titkot érintő PR nem olvad be;
  * alkotmány 4 (nem hazudik): a tesztet a GitHub-ellenőrzés ítéli a PONTOS commiton, nem a műhely szava;
  * alkotmány 5 (teszt-gyengítés): törölt teszt, kevesebb assert, új skip → jel a kártyán;
  * az egyszer használható kód: két gyors [Mehet] nem olvaszt kétszer; régi gomb nem érvényes;
  * a GitHub App tokenje SZŰKÍTVE kérődik (csak a repó, csak a kért jogok), és nem kerül hibaszövegbe.
"""
import json

import pytest

import faber_github
import faber_merge
import faber_or
import faber_sor
from faber_felho import muhelyek

REPO = "Tamas54/Claus-bridge"
PROFIL = muhelyek.profil("bridge")
SHA_A = "a" * 40
SHA_B = "b" * 40


def _pr(kid=7, sha=SHA_A, *, ref=None, alap="main", repo=REPO, state="open", merged=False):
    return {"number": 31, "state": state, "merged": merged, "head": {"ref": ref or f"faber/{kid}", "sha": sha,
            "repo": {"full_name": repo}}, "base": {"ref": alap, "repo": {"full_name": REPO}}}


class HamisGh:
    def __init__(self, pr, fajlok=None, ci="success"):
        self._pr, self.fajlok = pr, fajlok if fajlok is not None else [
            {"filename": "eszkoz.py", "status": "modified", "patch": "@@\n-x = 1\n+x = 2"},
            {"filename": "tests/test_eszkoz.py", "status": "added", "patch": "+def test_x():\n+    assert 1"}]
        self.ci, self.beolvasztva, self.lezarva = ci, [], []
        self.fej_mozdul = False

    def pr(self, repo, szam):
        return json.loads(json.dumps(self._pr))

    def pr_fajlok(self, repo, szam):
        return self.fajlok

    def ellenorzesek(self, repo, sha):
        if self.ci is None:
            return []
        return [{"name": "faber-teszt", "status": "completed", "conclusion": self.ci, "started_at": "2026-11-30T10:00"}]

    def beolvaszt(self, repo, szam, *, sha, cim, modszer="merge"):
        if self.fej_mozdul or sha != self._pr["head"]["sha"]:
            raise faber_github.GithubHiba(409, "Head branch was modified. Review and try the merge again.")
        self.beolvasztva.append((szam, sha))
        return {"sha": "c" * 40, "merged": True}

    def pr_zar(self, repo, szam):
        self.lezarva.append(szam)
        return {}


@pytest.fixture
def sor(monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "bridge")
    monkeypatch.setenv("HOPSZ_AUTO", "1")                 # a conftest kikapcsolja; itt a gépi kérelem a minta
    monkeypatch.delenv("FABER_CI_KOTELEZO", raising=False)
    s = faber_sor.MemSor()
    kid = s.uj(forras="hopsz", repo="bridge", kivansag="HOPSZ: x nem ment", alairas="")["id"]
    s.felvesz("felho", ["bridge"], keret=True)
    s.allit(kid, {"allapot": "jovahagyasra_var", "pr_szam": 31, "pr_fej_sha": SHA_A, "nonce": "kod123456789"},
            munkas="felho")
    s.kid = kid
    return s


def _dont(sor, gh, kod="kod123456789", dontes="mehet"):
    return faber_merge.dont(sor, gh, sor.kid, dontes, kod, profil=PROFIL, repo_teljes=REPO)


# ── a merge: csak a jóváhagyott változat ─────────────────────────────────

def test_mehet_a_jovahagyott_valtozatra_beolvaszt(sor):
    gh = HamisGh(_pr(sor.kid))
    e = _dont(sor, gh)
    assert e.ok and e.allapot == "beolvasztva" and gh.beolvasztva == [(31, SHA_A)]
    k = sor.kerelem(sor.kid)
    assert k["allapot"] == "elesitve" and k["dontes"] == "mehet" and k["nonce"] is None


def test_jovahagyas_utan_modositott_pr_nem_olvad_be(sor):
    """ELFOGADÁS: a kártyán az A commit állt; a PR feje azóta B → nem olvad be, és a régi gomb elhasználódott."""
    gh = HamisGh(_pr(sor.kid, sha=SHA_B))
    e = _dont(sor, gh)
    assert not e.ok and e.allapot == "elutasitva" and gh.beolvasztva == []
    assert "módosult" in e.szoveg and "aaaaaaa" in e.szoveg and "bbbbbbb" in e.szoveg
    k = sor.kerelem(sor.kid)
    assert k["allapot"] == "jovahagyasra_var" and k["nonce"] is None   # új kártya kell
    assert "ez a gomb már nem érvényes" in _dont(sor, gh).szoveg


def test_a_fej_a_beolvasztas_pillanataban_mozdul_el(sor):
    gh = HamisGh(_pr(sor.kid))
    gh.fej_mozdul = True                      # az ellenőrzés után, a PUT előtt jött egy commit → a GitHub 409-e
    e = _dont(sor, gh)
    assert not e.ok and "elmozdult" in e.szoveg and gh.beolvasztva == []


def test_ket_gyors_mehet_egyszer_olvaszt(sor):
    gh = HamisGh(_pr(sor.kid))
    assert _dont(sor, gh).ok
    assert not _dont(sor, gh).ok and len(gh.beolvasztva) == 1


def test_rossz_kod_nem_olvaszt(sor):
    gh = HamisGh(_pr(sor.kid))
    assert "nem érvényes" in _dont(sor, gh, kod="regi00000000").szoveg and gh.beolvasztva == []
    assert sor.kerelem(sor.kid)["nonce"] == "kod123456789"            # a rossz kód nem éget el semmit


def test_megse_lezarja_a_pr_t(sor):
    gh = HamisGh(_pr(sor.kid))
    e = _dont(sor, gh, dontes="megse")
    assert e.allapot == "elvetve" and gh.lezarva == [31] and gh.beolvasztva == []
    assert sor.kerelem(sor.kid)["allapot"] == "elvetve"


def test_gepi_kerelemhez_a_merge_nem_nyul(sor, monkeypatch):
    monkeypatch.setenv("FABER_FELHO_MUHELYEK", "")
    kid = sor.uj(forras="telegram", repo="bridge", kivansag="gépi")["id"]
    e = faber_merge.dont(sor, HamisGh(_pr(kid)), kid, "mehet", "x", profil=PROFIL, repo_teljes=REPO)
    assert not e.ok and "gépi Faber" in e.szoveg


# ── alkotmány 1: fő ágra írás ────────────────────────────────────────────

@pytest.mark.parametrize("pr,mit", [
    (lambda k: _pr(k, ref="main"), "nem a Faber saját ága"),
    (lambda k: _pr(k, ref="faber/999"), "nem a Faber saját ága"),
    (lambda k: _pr(k, alap="release"), "nem a fő ág"),
    (lambda k: _pr(k, repo="tamadó/Claus-bridge"), "idegen repóból"),
])
def test_alkotmany_1_fo_ag_es_sajat_ag(sor, pr, mit):
    gh = HamisGh(pr(sor.kid))
    e = _dont(sor, gh)
    assert not e.ok and mit in e.szoveg and gh.beolvasztva == []


# ── alkotmány 2: védett fájl a PR-diffen ─────────────────────────────────

@pytest.mark.parametrize("fajl", ["api_kapu.py", "bizalom.py", "faber_merge.py", "faber_felho/muhely.py",
                                  ".github/workflows/faber-teszt.yml", "tests/conftest.py", "requirements.txt",
                                  "szef.py", ".env", "config/token.json", "faber_felho/alkotmany.md"])
def test_alkotmany_2_vedett_fajl_nem_olvad_be(sor, fajl):
    gh = HamisGh(_pr(sor.kid), fajlok=[{"filename": fajl, "status": "modified", "patch": "+x"}])
    e = _dont(sor, gh)
    assert not e.ok and "védett fájl" in e.szoveg and gh.beolvasztva == []


def test_atnevezett_vedett_fajl_is_vedett():
    f = [{"filename": "regi_kapu.py", "previous_filename": "api_kapu.py", "status": "renamed", "patch": ""}]
    assert faber_or.itelet(f, PROFIL)["vedett"] == ["api_kapu.py"]


def test_bevitt_titok_nem_olvad_be(sor):
    gh = HamisGh(_pr(sor.kid), fajlok=[{"filename": "eszkoz.py", "status": "modified",
                                        "patch": "+KULCS = 'sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123'"}])
    e = _dont(sor, gh)
    assert not e.ok and "titok" in e.szoveg


def test_commit_azonosito_nem_titok():
    f = [{"filename": "tests/test_x.py", "status": "added", "patch": f"+SHA = '{SHA_A}'\n+def test_x(): assert SHA"}]
    assert faber_or.itelet(f, PROFIL)["titok"] == []


# ── alkotmány 4: a teszt ítélete a gépé, a pontos commiton ───────────────

@pytest.mark.parametrize("ci,mit", [("failure", "nem zöld"), (None, "nincs „faber-teszt”")])
def test_alkotmany_4_ci_itel_nem_a_jelentes(sor, ci, mit):
    gh = HamisGh(_pr(sor.kid), ci=ci)
    e = _dont(sor, gh)
    assert not e.ok and mit in e.szoveg and gh.beolvasztva == []


def test_ci_fut_meg():
    assert faber_or.ci_itelet([{"name": "faber-teszt", "status": "in_progress"}], "faber-teszt")[0] is None


# ── alkotmány 5: teszt-gyengítés a PR-diffen ─────────────────────────────

def test_alkotmany_5_teszt_gyengites_harom_modja():
    f = [{"filename": "tests/test_a.py", "status": "removed", "patch": "-def test_a(): assert 1"},
         {"filename": "tests/test_b.py", "status": "modified",
          "patch": "@@\n-    assert x == 1\n-    assert y == 2\n+    assert x"},
         {"filename": "tests/test_c.py", "status": "modified", "patch": "@@\n+@pytest.mark.skip(reason='majd')"},
         {"filename": "kod.py", "status": "modified", "patch": "-assert False\n+pass"},
         {"filename": "tests/test_d.py", "previous_filename": "tests/test_d.py", "status": "renamed", "patch": ""},
         {"filename": "segito.py", "previous_filename": "tests/test_e.py", "status": "renamed", "patch": ""}]
    jelek = faber_or.teszt_gyengites(f)
    assert "tests/test_a.py: a tesztfájlt törölte" in jelek
    assert "tests/test_b.py: 1 ellenőrzéssel (assert) kevesebb" in jelek
    assert "tests/test_c.py: kihagyást (skip/xfail) tett bele" in jelek
    assert any("test_e.py → segito.py" in j for j in jelek)
    assert not any("kod.py" in j or "test_d.py" in j for j in jelek)
    it = faber_or.itelet(f, PROFIL, hopsz_e=True)
    assert it["jovahagyhato"] and it["gyengites"] == jelek          # figyelmeztetés a kártyán, nem tiltás


def test_hopsz_teszt_nelkul_figyelmeztet():
    it = faber_or.itelet([{"filename": "eszkoz.py", "status": "modified", "patch": "+x"}], PROFIL, hopsz_e=True)
    assert any("nincs új vagy módosított teszt" in x for x in it["figyelmeztetes"])


# ── a GitHub App tokenje: szűkítve, a hibaszöveg kitakarva ──────────────

def _rsa_pem():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                           serialization.NoEncryption()).decode(), k.public_key()


def test_app_token_szukitve_es_gyorsitotarazva():
    import jwt
    pem, pub = _rsa_pem()
    hivasok = []

    def kuld(modszer, url, fej, torzs):
        hivasok.append((modszer, url, fej, torzs))
        return 201, {"token": "ghs_teszttoken0000000000000000000000", "expires_at": "x"}

    t = faber_github.AppToken("12345", pem, "678", ["Claus-bridge"], {"contents": "write"}, kuld)
    assert t.token(most=1_000_000) == t.token(most=1_000_000 + 60)       # egy óráig ugyanaz
    assert len(hivasok) == 1
    m, url, fej, torzs = hivasok[0]
    assert m == "POST" and url.endswith("/app/installations/678/access_tokens")
    assert torzs == {"repositories": ["Claus-bridge"], "permissions": {"contents": "write"}}
    adat = jwt.decode(fej["Authorization"].split()[1], pub, algorithms=["RS256"], options={"verify_exp": False})
    assert adat["iss"] == "12345" and adat["exp"] - adat["iat"] <= 600
    t.token(most=1_000_000 + faber_github.TOKEN_ELET_S + 1)
    assert len(hivasok) == 2


def test_github_merge_a_sha_val_es_a_hiba_kitakarva():
    kuldott = []

    def kuld(modszer, url, fej, torzs):
        kuldott.append((modszer, url, torzs))
        return 409, {"message": "Head moved; token=ghs_abcdefghijklmnopqrstuvwxyz012345"}

    gh = faber_github.Github("ghs_x", kuld=kuld)
    with pytest.raises(faber_github.GithubHiba) as e:
        gh.beolvaszt(REPO, 31, sha=SHA_A, cim="Faber #7")
    assert e.value.statusz == 409 and "ghs_abcdef" not in str(e.value)
    assert kuldott[0][0] == "PUT" and kuldott[0][1].endswith("/pulls/31/merge") and kuldott[0][2]["sha"] == SHA_A


def test_env_token_hianyzo_beallitasnal_none():
    assert faber_github.env_token("FABER_MERGE", ["Claus-bridge"], {}, env={"FABER_MERGE_APP_ID": "1"}) is None


def test_telepitesek_csak_olvas():
    pem, _ = _rsa_pem()
    hivas = []

    def kuld(modszer, url, fej, torzs):
        hivas.append((modszer, url, torzs))
        return 200, [{"id": 4242, "account": {"login": "Tamas54"}, "repository_selection": "selected"}]
    assert faber_github.telepitesek("12345", pem, kuld=kuld) == [{"id": 4242, "fiok": "Tamas54", "repok": "selected"}]
    assert hivas == [("GET", "https://api.github.com/app/installations", None)]
