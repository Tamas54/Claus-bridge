"""FABER-MERGE (2026-11-30, Opus-prompt 09) — a Bridge kis, külön komponense, ami a [Mehet] után beolvaszt.

„A merge nem Faberé.” (09, Jogok) A felhős Faber pull requestet nyit; a Kommandant a kártyán (kabin vagy Telegram) a
PONTOS változatot hagyja jóvá: a kártyán a PR fejének commit-azonosítója áll (`pr_fej_sha`), és az egyszer használható
kód (`nonce`) ehhez a változathoz kötött (a `02` elve). A [Mehet] után ez a modul, egy MÁSIK identitással (a
`claus-merge` GitHub App, rajta a `main` ruleset bypass-listáján), csak akkor olvaszt, ha MIND igaz:

  1. a kérelem jóváhagyásra vár, a gazdája a felhő, és a kód érvényes (egyszer használható — utána törlődik);
  2. a PR nyitott, nem olvadt még be, a feje `faber/<szám>`, az alapja a fő ág, ugyanabból a repóból (alkotmány 1.);
  3. a PR feje MOST is az a commit, amit a Kommandant jóváhagyott — ha a jóváhagyás óta bárki (Faber is) új commitot
     tett rá, NEM olvad be: egy mondatban szól, és új kártya kell;
  4. a PR fájljai között nincs védett fájl és nincs bevitt titok (az őr a merge előtt is lefut, nem csak a kártyánál);
  5. a GitHub-ellenőrzés (`FABER_CI_NEV`, alapból `faber-teszt`) zöld PONTOSAN ezen a commiton (a gép ítél, nem a
     műhely jelentése; `FABER_CI_KOTELEZO=0` csak teszthez);
  6. a beolvasztás maga is a SHA-val megy (`PUT …/merge {sha}`): ha a fej az ellenőrzés és a beolvasztás között
     mozdul el, a GitHub 409-cel utasítja el — ez is „nem olvad be”.

Utána a Railway a `main`-ről magától élesít; a visszamérés (selfdiag, nyomok) a Bridge dolga, nem a Faberé.
"""
from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass

import faber_alkotmany
import faber_or
from faber_github import GithubHiba

logger = logging.getLogger("faber_merge")


@dataclass
class Eredmeny:
    ok: bool
    allapot: str            # beolvasztva | elvetve | elutasitva | hiba
    szoveg: str             # egy mondat a Kommandantnak
    sha: str = ""


def ci_nev() -> str:
    return os.environ.get("FABER_CI_NEV", "faber-teszt").strip() or "faber-teszt"


def ci_kotelezo() -> bool:
    return os.environ.get("FABER_CI_KOTELEZO", "1").strip().lower() not in ("0", "ki", "off", "false", "no", "nem")


def _rovid(sha: str) -> str:
    return (sha or "")[:7] or "?"


def dont(sor, gh, kid: int, dontes: str, kod: str, *, profil: dict, repo_teljes: str) -> Eredmeny:
    """A [Mehet] / [Mégse] egy FELHŐS kérelemre. `sor`: a faber_sor tára; `gh`: a merge-identitás Github-kliense;
    `profil`: a műhely (fo_ag, vedett); `repo_teljes`: `Tamas54/Claus-bridge`."""
    k = sor.kerelem(kid)
    if not k:
        return Eredmeny(False, "hiba", f"Faber #{kid}: nincs ilyen kérelem.")
    if k["gazda"] != "felho":
        return Eredmeny(False, "hiba", f"Faber #{kid}: ez a gépi Faber kérelme, nem a merge-komponensé.")
    if k["allapot"] != "jovahagyasra_var":
        return Eredmeny(False, "hiba", f"Faber #{kid}: nincs mit eldönteni (állapot: {k['allapot']}).")
    if not k.get("nonce") or not hmac.compare_digest(str(kod or ""), str(k["nonce"])):
        return Eredmeny(False, "hiba", f"Faber #{kid}: ez a gomb már nem érvényes (régi kártya). A legutóbbit nyomd.")
    # a kód egyszer használható: a döntés előtt elhasználjuk (két gyors nyomás se olvasszon kétszer)
    sor.allit(kid, {"nonce": None})
    jovahagyott = str(k.get("pr_fej_sha") or "")
    if dontes != "mehet":
        try:
            if k.get("pr_szam"):
                gh.pr_zar(repo_teljes, k["pr_szam"])
        except GithubHiba as e:
            logger.warning("faber_merge: a PR lezárása nem ment (#%s): %s", kid, e)
        sor.allit(kid, {"allapot": "elvetve", "dontes": "megse"})
        return Eredmeny(True, "elvetve", f"Faber #{kid}: elvetve, a PR lezárva, a fő ág változatlan.")
    try:
        return _beolvaszt(sor, gh, k, jovahagyott, profil=profil, repo_teljes=repo_teljes)
    except GithubHiba as e:
        logger.warning("faber_merge: GitHub-hiba (#%s): %s", kid, e)
        return _vissza(sor, kid, "hiba", f"Faber #{kid}: a GitHub hibát adott ({e.statusz}), nem olvasztottam be. "
                                         f"A kártya marad; próbáld újra később.")


def _vissza(sor, kid: int, allapot: str, szoveg: str) -> Eredmeny:
    """Elutasításnál a kérelem jóváhagyásra vár tovább, de a régi gomb érvénytelen: új kártya kell (új kód, a mostani
    fejjel) — a jóváhagyás a pontos változathoz kötött."""
    sor.allit(kid, {"megjegyzes": szoveg[:3000]})
    return Eredmeny(False, allapot, szoveg)


def _beolvaszt(sor, gh, k: dict, jovahagyott: str, *, profil: dict, repo_teljes: str) -> Eredmeny:
    kid = int(k["id"])
    if not jovahagyott or not k.get("pr_szam"):
        return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: a kártyán nincs PR vagy commit — nem olvasztom be.")
    pr = gh.pr(repo_teljes, k["pr_szam"])
    if pr.get("state") != "open" or pr.get("merged"):
        return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: a PR #{k['pr_szam']} nem nyitott "
                                               f"({pr.get('state')}{', beolvasztva' if pr.get('merged') else ''}).")
    hibak = faber_or.ag_ellenoriz(pr, kid=kid, fo_ag=profil.get("fo_ag", "main"), repo_teljes=repo_teljes)
    if hibak:
        return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: nem olvasztom be — " + "; ".join(hibak) + ".")
    most = str((pr.get("head") or {}).get("sha") or "")
    if most != jovahagyott:
        return _vissza(sor, kid, "elutasitva",
                       f"Faber #{kid}: a PR a jóváhagyásod óta módosult (jóváhagyott: {_rovid(jovahagyott)}, most: "
                       f"{_rovid(most)}) — nem olvasztom be. Új kártyát kérek a mostani változatról.")
    it = faber_or.itelet(gh.pr_fajlok(repo_teljes, k["pr_szam"]), profil,
                         gepi=faber_alkotmany.gepi_forras(k.get("forras")))
    if it["vedett"] or it["titok"]:
        mi = "; ".join([*(f"védett fájl: {f}" for f in it["vedett"]), *it["titok"]])
        return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: nem olvasztom be — {mi}.")
    if ci_kotelezo():
        zold, szoveg = faber_or.ci_itelet(gh.ellenorzesek(repo_teljes, jovahagyott), ci_nev())
        if not zold:
            return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: nem olvasztom be — {szoveg} "
                                                   f"({_rovid(jovahagyott)}).")
    try:
        v = gh.beolvaszt(repo_teljes, k["pr_szam"], sha=jovahagyott,
                         cim=f"Faber #{kid}: {str(k.get('kivansag') or '')[:70]}")
    except GithubHiba as e:
        if e.statusz == 409:
            return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: a PR feje a beolvasztás pillanatában elmozdult — "
                                                   f"nem olvasztottam be. Új kártyát kérek.")
        if e.statusz == 405:
            return _vissza(sor, kid, "elutasitva", f"Faber #{kid}: a GitHub szerint nem olvasztható be (ütközés "
                                                   f"vagy szabály) — nem olvasztottam be.")
        raise
    sha = str((v or {}).get("sha") or "")
    sor.allit(kid, {"allapot": "elesitve", "dontes": "mehet",
                    "megjegyzes": f"beolvasztva: {_rovid(jovahagyott)} → main {_rovid(sha)}"})
    logger.warning("faber_merge: #%s beolvasztva (%s → %s)", kid, _rovid(jovahagyott), _rovid(sha))
    return Eredmeny(True, "beolvasztva", f"Faber #{kid}: beolvasztva ✅ ({_rovid(jovahagyott)}); a Railway a main-ről "
                                          f"élesít. Ha gond van, szólj („csináld vissza”).", sha)
