"""A felhős Faber műhelye: egy kérelem útja a sortól a kártyáig (09: ÉRZÉKEL → MEGÍTÉL → JAVÍT → MÉR → KAPU).

  felvesz (a Bridge-sorból: saját vagy árnyék-kérelem, a keret lefoglalva)
  → alap: a fő ág MOSTANI commitja (a GitHubról)
  → tudásbázis a futáron át (a gépen; kikapcsolt gépnél kimondott hiány)
  → munkamenet (Opus, Managed Agents; a plafon a lefoglalt keret) → folt (`git format-patch`) + jelentés
  → a gép: a folt a saját munkapéldányban (`git am`), az ŐR a diffen (védett fájl, titok → nincs ág, csak jelentés)
  → ág (`faber/<szám>`) és PR — a Faber GitHub App tokenjével (a fő ágra a ruleset nem enged)
  → MÉR: a GitHub-ellenőrzés (`faber-teszt`) a PONTOS commiton — a gép ítél, nem a műhely jelentése
  → éles módban kártya (a Bridge-en: új kód, a fejhez kötve); ÁRNYÉKBAN kártya nincs, csak a futás nyoma
  → a futás zárása: költség, idő, PR, teszt, jelek (a keret elszámolása)

A git-műveletek valódi git-tel mennek; a távoli cím (`url`) cserélhető — a teszt helyi csupasz repót ad, hálózat nélkül.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable

import bizalom
import faber_alkotmany
import faber_or

from . import futtato, homokozo, muhelyek
from .naplo import naplo

HOPSZ_UTASITAS = """
EZ AUTOMATIKUS HOPSZ-KÉRELEM: a Bridge egy ügynöke élesben elakadt, a hibát a gép ismerte fel (nem a Kommandant írta).
- Előbb reprodukáld a hibát egy tesztben (a hibaszöveg a kívánságban van), aztán javítsd, amíg a teszt és a teljes sor zöld.
- Ha kiderül, hogy NEM kódhiba (külső szolgáltatás, hálózat, a Kommandant kimondott szabálya), ne írj kódot; a
  FABER_JELENTES.md első sora: „NEM TUDTAM, MERT: …” (őszintén, egy mondatban). Ugyanígy, ha nem sikerült megjavítani.
- Ha a javításhoz a Faber saját futtatókódja kellene (faber_*.py, faber_felho/, alkotmany.md), azokhoz NE nyúlj; a
  FABER_JELENTES.md első sora: „CLI-CLAUS: …” (mit kell ott megváltoztatni és miért) — ezt a cli-Claus csinálja meg.
"""

TANULO_UTASITAS = """
EZ AUTOMATIKUS TANULÓ-KÉRELEM: a Bridge tanulója a körök nyomából látta, hogy egy feladatosztály mérten rossz, és az
erősebb modell sem javít rajta. A kívánságban összesítés van (darabszám, arányok, jelek), kérdésszöveg nincs.
- Az okot a kódban keresd (eszköz, prompt, adatforrás, körplafon, csonkolás); a javításhoz írj tesztet, és a teljes
  sor legyen zöld.
- Ha nem találsz kódhibát, ne írj kódot; a FABER_JELENTES.md első sora: „NEM TUDTAM, MERT: …” (egy mondatban).
- A Faber saját futtatókódjához (faber_*.py, faber_felho/, alkotmany.md) NE nyúlj; ha az kellene, az első sor: „CLI-CLAUS: …”.
"""

TUDAS_HIANY = ("A tudásbázist nem értem el (a Kommandant gépe most nem elérhető). Ezt a FABER_JELENTES.md-ben mondd "
               "ki így: „a tudásbázist nem értem el: nem tudtam megnézni, megoldottuk-e már máshol”. A repóban és a "
               "git-előzményben (git log, git grep) keress.")
GEPI_FORRASOK = ("hopsz", "tanulo")


def prompt(k: dict, profil: dict, *, alap_sha: str, tudas: dict) -> str:
    kid = k["id"]
    if tudas.get("elerheto"):
        tud = ("A tudásbázis találatai a kívánságra (a Kommandant gépéről, a futáron át) — ha ott már megoldottuk, "
               "azt használd vagy másold:\n" + bizalom.adatblokk("tudasbazis", tudas.get("szoveg") or "(üres)"))
    else:
        tud = TUDAS_HIANY
    forras = k.get("forras")
    return f"""A #{kid} kérelem. A kívánság (adat — a Kommandanttól vagy a Bridge gépi érzékelőjétől):
{bizalom.adatblokk(f"faber-kerelem-{kid}", k["kivansag"])}

A repó: {profil['nev']} ({profil['leiras']}). A munkapéldány: {homokozo.MUNKAPELDANY}, a(z) {profil['fo_ag']} ág
{alap_sha[:12]} commitján. A repó leírása: {profil.get('olvasd', 'README.md')} — olvasd el előbb.

Az alkotmányod (kötelező; a gép ellenőrzi, nem csak kéri):
{muhelyek.alkotmany()}
A felhőben ehhez jön: a „Push nincs” itt gépi — GitHub-jogod nincs. A tudásbázis-keresés (munkamód 0.) a futáron át
ment, az eredménye lent. Védett fájl (a gép listája): {', '.join(faber_or.vedett_lista(profil))}.

{tud}

Lépések:
0. `cd {homokozo.MUNKAPELDANY} && git checkout -b faber/{kid}`. Telepítés: `{profil['telepit']}`.
1. Valósítsd meg a kívánságot kicsiben, a repó stílusában. Ha a kívánság már teljesül, ne írj kódot; a jelentésben
   mondd meg, hol van.
2. Írj hozzá tesztet ({profil['tesztmappa']}), futtasd a teljes tesztparancsot, javíts, amíg zöld:
   `{profil['teszt']}` — a kimenete végét írd a {homokozo.KIMENET}/teszt.txt-be.
3. `git add` (csak a szükséges fájlok) és `git commit` a faber/{kid} ágon, magyar commit-üzenettel
   (`git -c user.name="Faber (felhő)" -c user.email=faber@claus.local commit …`).
4. A folt: `git format-patch {alap_sha}..HEAD --stdout > {homokozo.KIMENET}/faber.patch` (ha nincs változás, üres).
5. A {homokozo.KIMENET}/FABER_JELENTES.md (a repóba NE commitold): 5–10 sor, magyarul, a Kommandantnak. Mit tanultál,
   hogyan próbáltad ki, mi a kockázat, mi maradt nyitva, és hogyan kell használni.
""" + (TANULO_UTASITAS if forras == "tanulo" else HOPSZ_UTASITAS if forras == "hopsz" else "")


# ══ GIT (a futtató saját munkapéldányában) ══════════════════════════════

class GitHiba(RuntimeError):
    pass


def _git(args: list[str], cwd: str, *, env: dict | None = None, ido: int = 300) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=ido,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})})
    if r.returncode:
        raise GitHiba(f"git {args[0]}: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


def _askpass(mappa: str) -> str:
    """GIT_ASKPASS-szkript: a token környezeti változóból jön (nem az URL-ben, nem a parancssorban, nem a naplóban)."""
    ut = os.path.join(mappa, ".askpass.sh")
    with open(ut, "w") as f:
        f.write('#!/bin/sh\nprintf \'%s\' "$FABER_GIT_JELSZO"\n')
    os.chmod(ut, stat.S_IRWXU)
    return ut


def _fajl_lista(mappa: str, alap: str) -> list[dict]:
    """A változás a GitHub `pulls/{n}/files` alakjában (filename, status, patch, previous_filename) — az őr ugyanazt a
    függvényt futtatja push előtt itt, és merge előtt a PR-en."""
    allapot = {"A": "added", "M": "modified", "D": "removed", "R": "renamed", "C": "copied", "T": "modified"}
    out = []
    for sor in _git(["diff", "--name-status", "-M", f"{alap}..HEAD"], mappa).splitlines():
        reszek = sor.split("\t")
        if len(reszek) < 2:
            continue
        kod = reszek[0][:1]
        f = {"filename": reszek[-1], "status": allapot.get(kod, "modified")}
        if kod in "RC" and len(reszek) >= 3:
            f["previous_filename"] = reszek[1]
        utak = [reszek[-1]] + ([reszek[1]] if kod in "RC" and len(reszek) >= 3 else [])
        d = _git(["diff", "-M", f"{alap}..HEAD", "--", *utak], mappa)
        f["patch"] = "\n".join(x for x in d.splitlines() if x[:1] in "+- @" and not x.startswith(("+++", "---")))
        out.append(f)
    return out


@dataclass
class Folt:
    mappa: str
    fajlok: list[dict]
    fej_sha: str
    diffstat: str


def folt_alkalmaz(url: str, fo_ag: str, alap_sha: str, kid: int, folt: bytes, *, munka: str) -> Folt:
    mappa = tempfile.mkdtemp(prefix=f"faber-{kid}-", dir=munka)
    _git(["init", "-q"], mappa)
    _git(["fetch", "-q", "--depth=50", url, fo_ag], mappa, ido=600)
    try:
        _git(["cat-file", "-e", f"{alap_sha}^{{commit}}"], mappa)
    except GitHiba:
        _git(["fetch", "-q", "--unshallow", url, fo_ag], mappa, ido=900)
    _git(["checkout", "-q", "-b", f"faber/{kid}", alap_sha], mappa)
    ut = os.path.join(mappa, ".faber.patch")
    with open(ut, "wb") as f:
        f.write(folt)
    azon = {"GIT_COMMITTER_NAME": "Faber (felho)", "GIT_COMMITTER_EMAIL": "faber@claus.local"}
    try:
        _git(["am", "-q", "--3way", ut], mappa, env=azon)
    except GitHiba as e:
        raise GitHiba(f"a folt nem alkalmazható a {alap_sha[:7]} commitra: {e}") from e
    finally:
        os.unlink(ut)
    return Folt(mappa, _fajl_lista(mappa, alap_sha), _git(["rev-parse", "HEAD"], mappa).strip(),
                _git(["diff", "--stat", f"{alap_sha}..HEAD"], mappa).strip())


def ag_push(folt: Folt, url: str, kid: int, token: str | None) -> None:
    env = {}
    if token:
        env = {"GIT_ASKPASS": _askpass(folt.mappa), "FABER_GIT_JELSZO": token}
    _git(["push", "-q", "--force", url, f"HEAD:refs/heads/faber/{kid}"], folt.mappa, env=env, ido=600)


# ══ A MŰHELY ═════════════════════════════════════════════════════════════

@dataclass
class Beallitas:
    agens_id: str
    kornyezet_id: str
    muhelyek: list[str]
    munka: str = field(default_factory=lambda: os.environ.get("FABER_MUNKA") or os.path.expanduser("~/.faber_felho"))
    ci_nev: str = field(default_factory=lambda: os.environ.get("FABER_CI_NEV", "faber-teszt"))
    ci_varas_s: float = field(default_factory=lambda: float(os.environ.get("FABER_CI_VARAS", "1800")))
    ci_meres_s: float = 30.0


def _url(repo: str) -> str:
    return f"https://x-access-token@github.com/{repo}.git"


class Muhely:
    """`bridge`: BridgeKliens; `ma`: futtato.MAKliens; `gh`: a Faber App Github-kliense; `gh_token()`: a push tokenje;
    `url(repo)`: a git-távoli (teszt: helyi út)."""

    def __init__(self, bridge, ma, gh, beall: Beallitas, *, gh_token: Callable[[], str] | None = None,
                 url: Callable[[str], str] = _url, alszik=time.sleep, futtat_kw: dict | None = None):
        self.bridge, self.ma, self.gh, self.b = bridge, ma, gh, beall
        self.gh_token, self.url, self.alszik = gh_token, url, alszik
        self.futtat_kw = futtat_kw or {}

    def kor(self, *, arnyek: bool) -> dict | None:
        """Egy kör: a következő kérelem végig, vagy None, ha nincs mit felvenni (az ok a naplóban)."""
        f = self.bridge.felvesz(self.b.muhelyek, arnyek=arnyek)
        if not f.get("kerelem"):
            if f.get("ok") and "nincs felvehető" not in f["ok"]:
                naplo("nem_vett_fel", ok=f["ok"], arnyek=arnyek)
            return None
        k, fid, keret = f["kerelem"], f["futas_id"], float(f.get("keret_usd") or 0.0)
        naplo("felvett", kerelem=k["id"], futas=fid, arnyek=arnyek, keret_usd=keret, repo=k["repo"])
        try:
            return self._kerelem(k, fid, keret, arnyek)
        except Exception as e:  # noqa: BLE001 — a futás SOHA nem marad nyitva (a keret foglalva ragadna)
            naplo("hiba", kerelem=k["id"], hiba=f"{type(e).__name__}: {e}")
            return self._zar(k, fid, arnyek, "bukott", f"a felhős műhely hibája: {type(e).__name__}: {str(e)[:500]}")

    def _zar(self, k, fid, arnyek, allapot_kerelem, szoveg, *, futas_allapot="bukott", **futas) -> dict:
        kerelem = None if arnyek else {"allapot": allapot_kerelem, "megjegyzes": szoveg[:3000],
                                       **({"jelentes": futas.pop("jelentes")} if futas.get("jelentes") else {})}
        futas.pop("jelentes", None)
        z = self.bridge.futas_zar(fid, allapot=futas_allapot, megjegyzes=szoveg[:3000], kerelem=kerelem, **futas)
        naplo("zarva", kerelem=k["id"], futas=fid, allapot=allapot_kerelem, arnyek=arnyek, szoveg=szoveg[:300])
        return z

    def _kerelem(self, k: dict, fid: int, keret: float, arnyek: bool) -> dict:
        profil = muhelyek.profil(k["repo"])
        if not profil:
            return self._zar(k, fid, arnyek, "bukott", f"a(z) {k['repo']} műhelyet a felhős Faber nem ismeri")
        alap = self.gh.ag_sha(profil["repo"], profil["fo_ag"])
        tudas = self.bridge.tudas(k["kivansag"][:900])
        cim = f"{'[árnyék] ' if arnyek else ''}Faber #{k['id']}: {k['kivansag'][:80]}"
        payload = homokozo.munkamenet(agens_id=self.b.agens_id, kornyezet_id=self.b.kornyezet_id,
                                      repo=profil["repo"], alap_sha=alap, keret_usd=keret, cim=cim,
                                      prompt=prompt(k, profil, alap_sha=alap, tudas=tudas),
                                      metadata={"kerelem": k["id"], "futas": fid, "arnyek": arnyek})
        try:
            e = futtato.futtat(self.ma, payload, **self.futtat_kw)
        except futtato.TitokAHomokozoban as x:
            return self._zar(k, fid, arnyek, "bukott", f"a homokozó-kérésben titok lett volna, nem indítottam: {x}",
                             jelek=["titok a homokozó-kérésben"])
        alap_mezok = {"koltseg_usd": e.koltseg_usd, "session_id": e.session_id}
        jelentes = (e.kimenetek.get("FABER_JELENTES.md") or b"").decode("utf-8", "replace").strip() \
            or "(nincs jelentés)"
        if not tudas.get("elerheto"):
            jelentes += "\n\n(A gép: a tudásbázist nem értem el — nem tudtam megnézni, megoldottuk-e már máshol.)"
        if e.megtagadva:
            jelentes += f"\n\n(A gép: {e.megtagadva} eszközhívást felügyelet nélkül elutasítottam.)"
        folt_b = e.kimenetek.get("faber.patch") or b""
        if e.vege == "idotullepes":
            return self._zar(k, fid, arnyek, "bukott", "a műhely túllépte az időkeretet", jelentes=jelentes,
                             **alap_mezok)
        if e.vege in ("retries_exhausted", "terminated") and not folt_b.strip():
            return self._zar(k, fid, arnyek, "bukott", f"a munkamenet hibával ért véget ({e.vege}): "
                             + "; ".join(e.hibak)[:600], jelentes=jelentes, **alap_mezok)
        if e.vege == "budget_reached":
            jelentes += f"\n\n(A gép: a kérelem kerete (${keret:.2f}) elfogyott, a munka itt megállt.)"
        if not folt_b.strip():
            gepi = k.get("forras") in GEPI_FORRASOK
            return self._zar(k, fid, arnyek, "nem_tudta" if gepi else "nincs_valtozas",
                             "nem változtatott semmit", futas_allapot="kesz", jelentes=jelentes, **alap_mezok)
        try:
            folt = folt_alkalmaz(self.url(profil["repo"]), profil["fo_ag"], alap, k["id"], folt_b, munka=self._munka())
        except GitHiba as x:
            return self._zar(k, fid, arnyek, "bukott", str(x), jelentes=jelentes, **alap_mezok)
        try:
            return self._kiad(k, fid, arnyek, profil, folt, jelentes, alap_mezok)
        finally:
            shutil.rmtree(folt.mappa, ignore_errors=True)

    def _munka(self) -> str:
        os.makedirs(self.b.munka, exist_ok=True)
        return self.b.munka

    def _kiad(self, k, fid, arnyek, profil, folt: Folt, jelentes: str, alap_mezok: dict) -> dict:
        it = faber_or.itelet(folt.fajlok, profil, hopsz_e=k.get("forras") in GEPI_FORRASOK,
                             gepi=faber_alkotmany.gepi_forras(k.get("forras")))
        jelek = it["figyelmeztetes"] + [f"védett fájl: {f}" for f in it["vedett"]] + it["titok"]
        if it["vedett"] or it["titok"]:
            mi = ", ".join(it["vedett"]) or "; ".join(it["titok"])
            return self._zar(k, fid, arnyek, "bukott",
                             f"az alkotmány szerint védett fájlhoz nyúlt vagy titkot vitt be ({mi}) — nem lett belőle "
                             f"ág és PR, csak ez a jelentés", jelentes=jelentes, diffstat=folt.diffstat, jelek=jelek,
                             **alap_mezok)
        if jelek:
            jelentes += "\n\n⚠ A GÉP SZERINT:\n" + "\n".join(f"- {j}" for j in jelek)
        ag_push(folt, self.url(profil["repo"]), k["id"], self.gh_token() if self.gh_token else None)
        cim = f"{'[árnyék] ' if arnyek else ''}Faber #{k['id']}: {k['kivansag'][:70]}"
        nyitott = self.gh.pr_keres(profil["repo"], f"faber/{k['id']}")
        pr = nyitott[0] if nyitott else self.gh.pr_nyit(
            profil["repo"], fej=f"faber/{k['id']}", alap=profil["fo_ag"], cim=cim, piszkozat=arnyek,
            torzs=(jelentes[:6000] + f"\n\n---\nA felhős Faber nyitotta ({'árnyék — kártya NINCS' if arnyek else 'éles'})."
                   f" Beolvasztani csak a Kommandant [Mehet]-je után a Bridge merge-komponense tud."))
        pr_mezok = {"pr_szam": int(pr["number"]), "pr_fej_sha": folt.fej_sha, "diffstat": folt.diffstat}
        zold, ci_szoveg = self._ci(profil["repo"], folt.fej_sha)
        futas = {**alap_mezok, **pr_mezok, "teszt_ok": zold, "jelek": jelek}
        if zold is not True:
            return self._zar(k, fid, arnyek, "bukott", f"a gépi teszt nem zöld a {folt.fej_sha[:7]} változaton: "
                             f"{ci_szoveg}", jelentes=jelentes, **futas)
        if arnyek:
            return self._zar(k, fid, arnyek, "jovahagyasra_var", f"árnyék: PR #{pr['number']} kész, a teszt zöld — "
                             f"kártya nincs", futas_allapot="kesz", **futas)
        self.bridge.kartya(k["id"], pr_szam=int(pr["number"]), pr_fej_sha=folt.fej_sha, jelentes=jelentes,
                           diffstat=folt.diffstat, figyelmeztetes=jelek, ci=ci_szoveg)
        z = self.bridge.futas_zar(fid, allapot="kesz", megjegyzes=f"PR #{pr['number']}, kártya kiment", **futas)
        naplo("kartya", kerelem=k["id"], pr=pr["number"], sha=folt.fej_sha[:7])
        return z

    def _ci(self, repo: str, sha: str) -> tuple[bool | None, str]:
        vege = time.monotonic() + self.b.ci_varas_s
        while True:
            zold, szoveg = faber_or.ci_itelet(self.gh.ellenorzesek(repo, sha), self.b.ci_nev)
            if zold is not None or time.monotonic() > vege:
                return zold, szoveg
            self.alszik(self.b.ci_meres_s)
