"""FABER-ŐR (2026-11-30, Opus-prompt 09) — az alkotmány gépi őrei a felhős úton. Tiszta függvények, hálózat nélkül.

Az alkotmány (`~/faber/alkotmany.md`) öt pontja, és ahol a gép ellenőrzi a felhőben:
  1. „A fő ágra nem ír.” — `ag_ellenoriz`: a PR feje `faber/<szám>`, az alapja a műhely fő ága, és nem idegen fork.
     Mellette GÉPI határ, nem kérés: a homokozó nyilvános repót token NÉLKÜL klónoz (a `git push` ott nem megy),
     a pusht a felhős Faber futtatója végzi a GitHub App tokenjével, a fő ágra pedig a ruleset nem enged.
  2. „A kapuhoz, a fizetéshez, a hitelesítéshez és a titkokhoz nem nyúl.” — `vedett_talalat` a diff fájllistáján
     (a műhely `vedett` listája + `ALAP_VEDETT` + a műhely saját `alkotmany_vedett` listája). Védett fájlt érintő
     változat nem jut a Kommandant elé jóváhagyható kártyaként, csak jelentésként.
     `titok_a_payloadban`: a homokozónak küldött teljes kérésben (környezet, ágens, munkamenet, üzenet) nincs titok.
     `titok_a_diffben`: a változat nem visz be titkot (a `hopsz.kitakar` mintái — nincs második mintakészlet).
  3. „Sémát nem módosít, élő adatot nem töröl.” — a homokozóban nincs DSN és nincs hálózat az adatbázis felé
     (a `titok_a_payloadban` a DSN-t is keresi); a migrációs fájl a `vedett` listán van ott, ahol a műhelynek van.
  4. „Nem hazudik a jelentésben.” — a teszt ítéletét nem a műhely szava adja: a GitHub-ellenőrzés (`ci_itelet`) a
     pontos változaton.
  5. „Meglévő tesztet nem gyengít.” — `teszt_gyengites`: a gépi Faber `teszt_gyengites`-ének párja, de a PR fájl-
     listáján és foltjain (a GitHub `pulls/{n}/files` alakja: filename, status, patch), nem helyi git-parancson.
  + Az ALKOTMÁNY, KÓDBAN (12-02, #3383): `itelet(…, gepi=True)` — gépi forrás változata, amely a `faber_alkotmany`
     védett útjára vagy a jóváhagyási út egy nevére mutat, védett találatként bukik (nincs ág, nincs kártya); a
     Kommandant kérésénél figyelmeztetés a kártyán.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re

import faber_alkotmany
import hopsz

#: minden műhelyben védett (alkotmány 2.): titok, kulcs, hitelesítő, a Claude-beállítás, a CI és a Faber saját kódja
ALAP_VEDETT = (".env", ".env.*", "*.env", "*secret*", "*token*", "*.pem", "*.key", ".claude/*", ".github/*",
               "alkotmany.md", "faber.py", "futar.py")
#: a Bridge-műhely alkotmányos magja: a kapu, a fizetés, a hitelesítés, a széf, a zárka, Faber futtató- és őrkódja,
#: a tesztek őre (conftest, a padló) — a homokozóból nézve csak olvasható
BRIDGE_VEDETT = ("faber_*.py", "faber_felho/*", "bizalom.py", "api_kapu.py", "ui_kabin.py", "szef.py", "zarka.py",
                 "homokozo.py", "permissions.py", "youngereka_access.py", "youngereka_budget.py", "kassza.py",
                 "megbizas.py", "pgtar.py", "tests/conftest.py", "scripts/check_test_floor.py", "pytest.ini",
                 "requirements*.txt", "railway.json", "Procfile", "*.db", "*.db-*", "migrate_*.py")

_TESZT_UT = re.compile(r"(^|/)(tests?|teszt)/|(^|/)(test_|teszt_)[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[jt]sx?$")
_ELLENORZES = re.compile(r"\bassert|pytest\.raises|self\.assert|\bexpect\(")
_KIHAGYAS = re.compile(r"pytest\.mark\.(skip|xfail)|unittest\.skip|pytest\.skip\(|\bxit\(|\.skip\(")
_FABER_AG = re.compile(r"^faber/(\d+)$")
#: a környezet titkos változóinak neve (a `hopsz.kitakar` is ezt nézi) — itt a homokozó-kérés ellenőrzéséhez
_TITOK_NEV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|DSN|CREDENTIAL|COOKIE|KULCS|JELSZO|PEM", re.I)
#: a titok alakja, amit a `kitakar` nem fog (DSN jelszó nélkül is élő adatbázis-cím; PEM-blokk)
_DSN = re.compile(r"\bpostgres(?:ql)?://[^\s\"']+", re.I)
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
#: kisbetűs hex-lenyomat (git SHA, sha256) — nem titok; a `kitakar` hex-mintája elé ezt kivesszük, különben a commit
#: azonosítója és a tesztek lenyomat-mintái „titoknak” látszanának
_LENYOMAT = re.compile(r"\b[0-9a-f]{32,64}\b")


def _titokszeru(s: str) -> bool:
    s = _LENYOMAT.sub("#", s)
    return hopsz.kitakar(s) != s or bool(_PEM.search(s))


def teszt_fajl(ut: str) -> bool:
    return bool(_TESZT_UT.search(ut or ""))


def vedett_lista(profil: dict) -> list[str]:
    return list(profil.get("vedett") or []) + list(ALAP_VEDETT) + list(profil.get("alkotmany_vedett") or [])


def vedett_talalat(fajlok: list[str], profil: dict) -> list[str]:
    """A diff fájljai közül a védettek (fnmatch, mint a gépi Fabernél). Átnevezésnél mindkét név számít."""
    minta = vedett_lista(profil)
    return sorted({f for f in fajlok if f and any(fnmatch.fnmatch(f, m) for m in minta)})


def pr_fajlnevek(fajlok: list[dict]) -> list[str]:
    """A GitHub fájl-lista nevei; átnevezésnél a régi név is (a védett fájl elmozdítása is nyúlás)."""
    out = []
    for f in fajlok:
        out.append(f.get("filename") or "")
        if f.get("previous_filename"):
            out.append(f["previous_filename"])
    return [x for x in out if x]


def _sorok(patch: str, jel: str) -> list[str]:
    return [x for x in (patch or "").splitlines() if x.startswith(jel) and not x.startswith(jel * 3)]


def teszt_gyengites(fajlok: list[dict]) -> list[str]:
    """Meglévő teszt gyengítése a PR-ben: törölt (vagy tesztmappából kimozdított) tesztfájl, kevesebb ellenőrzés egy
    már létező tesztben, újonnan betett kihagyás. → emberi nyelvű jelek (üres = rendben). Nem buktat: a Kommandant
    a kártyán látja, és ő dönt (alkotmány 5.: „a gép a kapuban minden ilyen változást megmutat”)."""
    jelek = []
    for f in fajlok:
        nev, allapot, patch = f.get("filename") or "", f.get("status") or "", f.get("patch")
        regi = f.get("previous_filename") or ""
        if allapot == "removed" and teszt_fajl(nev):
            jelek.append(f"{nev}: a tesztfájlt törölte")
            continue
        if allapot == "renamed" and teszt_fajl(regi) and not teszt_fajl(nev):
            jelek.append(f"{regi} → {nev}: a tesztfájlt kivitte a tesztek közül")
            continue
        if allapot not in ("modified", "renamed") or not teszt_fajl(nev):
            continue
        if patch is None:
            jelek.append(f"{nev}: a változás túl nagy a GitHub-foltnak — kézzel nézd meg")
            continue
        ki_s, be_s = _sorok(patch, "-"), _sorok(patch, "+")
        kevesebb = sum(bool(_ELLENORZES.search(x)) for x in ki_s) - sum(bool(_ELLENORZES.search(x)) for x in be_s)
        if kevesebb > 0:
            jelek.append(f"{nev}: {kevesebb} ellenőrzéssel (assert) kevesebb")
        if sum(bool(_KIHAGYAS.search(x)) for x in be_s) > sum(bool(_KIHAGYAS.search(x)) for x in ki_s):
            jelek.append(f"{nev}: kihagyást (skip/xfail) tett bele")
    return jelek


def van_teszt(fajlok: list[dict]) -> bool:
    """Van-e új vagy módosított teszt a PR-ben (a HOPSZ-kérés: „teszt a hibára”)."""
    return any(teszt_fajl(f.get("filename") or "") and f.get("status") != "removed" for f in fajlok)


def titok_a_diffben(fajlok: list[dict]) -> list[str]:
    """A változat titkot visz-e be: a hozzáadott sorok a `hopsz.kitakar` alakjai és a PEM/DSN szerint."""
    out = []
    for f in fajlok:
        for sor in _sorok(f.get("patch") or "", "+"):
            s = sor[1:]
            if _titokszeru(s) or re.search(r"postgres(?:ql)?://[^\s:@/]+:[^\s@]+@", s):
                out.append(f"{f.get('filename')}: titok alakú sor")
                break
    return out


def ag_ellenoriz(pr: dict, *, kid: int, fo_ag: str, repo_teljes: str) -> list[str]:
    """Alkotmány 1.: a PR a Faber saját ágáról jön a fő ágba, ugyanabban a repóban. → hibák (üres = rendben)."""
    hibak = []
    fej, alap = pr.get("head") or {}, pr.get("base") or {}
    m = _FABER_AG.match(str(fej.get("ref") or ""))
    if not m or int(m.group(1)) != int(kid):
        hibak.append(f"a PR feje nem a Faber saját ága (faber/{kid}): {fej.get('ref')}")
    if alap.get("ref") != fo_ag:
        hibak.append(f"a PR alapja nem a fő ág ({fo_ag}): {alap.get('ref')}")
    fej_repo = ((fej.get("repo") or {}).get("full_name") or "").lower()
    if fej_repo != repo_teljes.lower():
        hibak.append(f"a PR idegen repóból jön: {fej_repo or '?'}")
    return hibak


def titok_a_payloadban(payload, env: dict | None = None) -> list[str]:
    """„Faber homokozójában nincs éles titok” (09, Jogok): a homokozónak menő TELJES kérés (környezet-beállítás, ágens,
    munkamenet erőforrásai, az indító üzenet) JSON-szövegében nincs (a) a futtató környezetének egyetlen titkos
    változója sem, értékével; (b) kulcs, token, PEM, DSN alakú szöveg; (c) `authorization_token` (nyilvános repó token
    nélkül klónoz; a magán-repó olvasó tokenjét a hívó a `megengedett_token`-nel adja át, és az a git-proxyban marad).
    → leletek (üres = rendben). A futtató üres listánál indít csak munkamenetet."""
    env = os.environ if env is None else env
    szoveg = json.dumps(_sha_nelkul(payload), ensure_ascii=False, default=str)
    leletek = []
    for nev, ertek in env.items():
        if ertek and len(ertek) >= 8 and _TITOK_NEV.search(nev) and ertek in szoveg:
            leletek.append(f"a(z) {nev} értéke benne van a homokozó-kérésben")
    if _PEM.search(szoveg):
        leletek.append("privát kulcs (PEM) van a homokozó-kérésben")
    elif _titokszeru(szoveg):
        leletek.append("kulcs/token alakú szöveg van a homokozó-kérésben")
    if _DSN.search(szoveg):
        leletek.append("adatbázis-cím (DSN) van a homokozó-kérésben")
    if '"authorization_token"' in szoveg:
        leletek.append("GitHub-token van a homokozó-kérésben (a nyilvános repó token nélkül klónoz)")
    return leletek


def _sha_nelkul(x):
    """A `sha` kulcsú mezők (a checkout commitja) nem titkok — a vizsgálat előtt kitakarva."""
    if isinstance(x, dict):
        return {k: ("<sha>" if k == "sha" else _sha_nelkul(v)) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_sha_nelkul(v) for v in x]
    return x


def titok_a_fajlokban(fajlok: dict[str, str], env: dict | None = None) -> list[str]:
    """A homokozóba feltöltött fájlok (név → tartalom) ugyanerre: a futtató csak üres listánál tölt fel."""
    return [f"{nev}: {x}" for nev, tartalom in fajlok.items() for x in titok_a_payloadban({"t": tartalom}, env)]


def alkotmany_talalat(fajlok: list[dict]) -> list[str]:
    """A PR alkotmányos találatai: védett út (`faber_alkotmany.VEDETT_UTAK`) vagy a jóváhagyási út egy neve a változott
    sorokban (a GitHub-foltból)."""
    valtozott = {f.get("filename") or "": _sorok(f.get("patch") or "", "+") + _sorok(f.get("patch") or "", "-")
                 for f in fajlok}
    return faber_alkotmany.talalat(pr_fajlnevek(fajlok)) + faber_alkotmany.azonosito_talalat(valtozott)


def itelet(fajlok: list[dict], profil: dict, *, hopsz_e: bool = False, gepi: bool = False) -> dict:
    """A PR-diff összesített ítélete a kártyához és a merge-hez: `jovahagyhato` csak akkor igaz, ha nincs védett fájl
    és nincs bevitt titok. A teszt-gyengítés és a hiányzó teszt figyelmeztetés (a kártyán), nem tiltás.
    `gepi`: a kérelem gépi forrásból jött — az alkotmányos találat ekkor VÉDETT (tiltás), különben figyelmeztetés."""
    nevek = pr_fajlnevek(fajlok)
    vedett = vedett_talalat(nevek, profil)
    alk = alkotmany_talalat(fajlok)
    if gepi:
        vedett = sorted(set(vedett) | {f"alkotmány: {x}" for x in alk})
    titok = titok_a_diffben(fajlok)
    gyengit = teszt_gyengites(fajlok)
    figyel = list(gyengit)
    if alk and not gepi:
        figyel.append("alkotmányt érint (" + ", ".join(alk[:6]) + ") — csak a Kommandant kifejezett parancsára")
    if hopsz_e and not van_teszt(fajlok):
        figyel.append("a gép szerint nincs új vagy módosított teszt a hibára (a HOPSZ-kérés: „teszt a hibára”)")
    return {"fajlok": nevek, "vedett": vedett, "titok": titok, "gyengites": gyengit, "figyelmeztetes": figyel,
            "alkotmany": alk, "jovahagyhato": not vedett and not titok and bool(nevek)}


def ci_itelet(check_runs: list[dict], nev: str) -> tuple[bool | None, str]:
    """A GitHub-ellenőrzés ítélete a pontos változaton: (True/False/None, szöveg). None = még fut vagy nincs ilyen —
    a merge ilyenkor nem megy (a gép ítél, nem a műhely jelentése)."""
    futasok = [c for c in check_runs if c.get("name") == nev]
    if not futasok:
        return None, f"nincs „{nev}” ellenőrzés ezen a változaton"
    c = max(futasok, key=lambda x: str(x.get("started_at") or ""))
    if c.get("status") != "completed":
        return None, f"a(z) „{nev}” ellenőrzés még fut"
    if c.get("conclusion") == "success":
        return True, f"a(z) „{nev}” ellenőrzés zöld"
    return False, f"a(z) „{nev}” ellenőrzés nem zöld: {c.get('conclusion')}"
