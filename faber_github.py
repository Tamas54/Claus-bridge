"""FABER-GITHUB (2026-11-30, Opus-prompt 09) — kis GitHub-kliens a felhős Faberhez és a merge-komponenshez.

KÉT IDENTITÁS, KÉT GITHUB APP (a Kommandant hozza létre, lásd az átadást):
  * `faber` App — `contents: write`, `pull_requests: write` (+ a kötelező `metadata: read`), CSAK a kért repókra.
    A felhős Faber futtatója ezzel pusholja a `faber/<szám>` ágat és nyitja a PR-t. A fő ágra a ruleset nem engedi
    (a bypass-listán nincs rajta), a `.github/workflows`-hoz `workflows` jog nélkül a GitHub maga nem enged.
  * `claus-merge` App — `contents: write`, `pull_requests: write`, `checks: read`. A Bridge merge-komponense ezzel
    olvaszt be; ez az App rajta van a `main` ruleset bypass-listáján. Külön App kell, mert a bypass a SZEREPLŐHÖZ
    kötött, nem a token jogához: ha a Faber App kapná meg, a Faber saját tokenje is írhatna a fő ágra.

TOKEN: az App privát kulcsával aláírt JWT (RS256, 10 perc) → `POST /app/installations/{id}/access_tokens`, a kéréskor
SZŰKÍTVE: csak a megnevezett repó(k) és csak a kért jogok (a GitHub-dokumentáció szerint a token nem kaphat többet, mint
az App, és kevesebbet kérhet). Élettartam 1 óra; a kliens 50 perc után újat kér.

A szállító (`kuld`) cserélhető: a tesztek hamis GitHubot adnak, hálózat nélkül. Az éles szállító a szabványos
`urllib`, 30 mp időkorláttal; a token soha nem kerül naplóba (a hibaszöveg a `hopsz.kitakar`-on megy át).
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

import hopsz

logger = logging.getLogger("faber_github")

API = "https://api.github.com"
API_VERZIO = "2022-11-28"
TOKEN_ELET_S = 50 * 60


class GithubHiba(RuntimeError):
    def __init__(self, statusz: int, uzenet: str):
        super().__init__(f"GitHub {statusz}: {uzenet}")
        self.statusz = statusz


def urllib_kuld(modszer: str, url: str, fejlec: dict, torzs: dict | None) -> tuple[int, object]:
    """Az éles szállító: (HTTP-státusz, JSON vagy None)."""
    adat = json.dumps(torzs).encode() if torzs is not None else None
    req = urllib.request.Request(url, data=adat, method=modszer, headers={**fejlec, "User-Agent": "faber-felho"})
    try:
        with urllib.request.urlopen(req, timeout=30) as v:
            nyers = v.read()
            return v.status, (json.loads(nyers) if nyers else None)
    except urllib.error.HTTPError as e:
        nyers = e.read()
        try:
            return e.code, json.loads(nyers) if nyers else None
        except ValueError:
            return e.code, {"message": nyers[:300].decode("utf-8", "replace")}


def app_jwt(app_id: str, privat_kulcs_pem: str, most: float | None = None) -> str:
    """Az App JWT-je (RS256): iat 60 mp-cel visszadátumozva (óraeltérés), exp 9 perc — a GitHub legfeljebb 10-et fogad."""
    import jwt  # PyJWT[crypto]
    most = int(time.time() if most is None else most)
    return jwt.encode({"iat": most - 60, "exp": most + 9 * 60, "iss": str(app_id)}, privat_kulcs_pem, algorithm="RS256")


@dataclass
class AppToken:
    """Egy App telepítésének szűkített tokenje, automatikus megújítással."""
    app_id: str
    privat_kulcs_pem: str
    telepites_id: str
    repok: list[str]
    jogok: dict
    kuld: Callable = urllib_kuld
    _token: str = field(default="", repr=False)
    _lejar: float = 0.0

    def token(self, most: float | None = None) -> str:
        most = time.time() if most is None else most
        if self._token and most < self._lejar:
            return self._token
        jw = app_jwt(self.app_id, self.privat_kulcs_pem, most)
        st, v = self.kuld("POST", f"{API}/app/installations/{self.telepites_id}/access_tokens",
                          {"Authorization": f"Bearer {jw}", "Accept": "application/vnd.github+json",
                           "X-GitHub-Api-Version": API_VERZIO},
                          {"repositories": list(self.repok), "permissions": dict(self.jogok)})
        if st != 201 or not isinstance(v, dict) or not v.get("token"):
            raise GithubHiba(st, hopsz.kitakar((v or {}).get("message") if isinstance(v, dict) else str(v)))
        self._token, self._lejar = v["token"], most + TOKEN_ELET_S
        return self._token


class Github:
    """A Faber és a merge-komponens által használt REST-hívások. `token`: hívható (AppToken.token) vagy szöveg."""

    def __init__(self, token, *, kuld: Callable = urllib_kuld):
        self._token = token
        self.kuld = kuld

    def _fej(self) -> dict:
        t = self._token() if callable(self._token) else self._token
        return {"Authorization": f"Bearer {t}", "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERZIO}

    def _hiv(self, modszer: str, ut: str, torzs: dict | None = None, *, jo=(200,)):
        st, v = self.kuld(modszer, f"{API}{ut}", self._fej(), torzs)
        if st not in jo:
            uz = v.get("message") if isinstance(v, dict) else str(v)
            raise GithubHiba(st, hopsz.kitakar(uz or ""))
        return v

    def pr(self, repo: str, szam: int) -> dict:
        return self._hiv("GET", f"/repos/{repo}/pulls/{int(szam)}")

    def pr_fajlok(self, repo: str, szam: int) -> list[dict]:
        """A PR fájljai foltokkal (lapozva, laponként 100; a GitHub legfeljebb 3000 fájlt ad)."""
        out, lap = [], 1
        while True:
            v = self._hiv("GET", f"/repos/{repo}/pulls/{int(szam)}/files?per_page=100&page={lap}")
            out.extend(v or [])
            if not v or len(v) < 100 or lap >= 30:
                return out
            lap += 1

    def pr_nyit(self, repo: str, *, fej: str, alap: str, cim: str, torzs: str, piszkozat: bool = False) -> dict:
        return self._hiv("POST", f"/repos/{repo}/pulls",
                         {"head": fej, "base": alap, "title": cim, "body": torzs, "draft": piszkozat}, jo=(201,))

    def pr_keres(self, repo: str, fej: str) -> list[dict]:
        """A nyitott PR-ek erről az ágról (`owner:ág`)."""
        tulaj = repo.split("/")[0]
        return self._hiv("GET", f"/repos/{repo}/pulls?state=open&head={tulaj}:{fej}") or []

    def pr_zar(self, repo: str, szam: int) -> dict:
        return self._hiv("PATCH", f"/repos/{repo}/pulls/{int(szam)}", {"state": "closed"})

    def beolvaszt(self, repo: str, szam: int, *, sha: str, cim: str, modszer: str = "merge") -> dict:
        """`PUT …/merge` a `sha`-val: a GitHub maga utasítja el (409), ha a PR feje közben elmozdult."""
        return self._hiv("PUT", f"/repos/{repo}/pulls/{int(szam)}/merge",
                         {"sha": sha, "merge_method": modszer, "commit_title": cim})

    def ellenorzesek(self, repo: str, sha: str) -> list[dict]:
        v = self._hiv("GET", f"/repos/{repo}/commits/{sha}/check-runs?per_page=100")
        return (v or {}).get("check_runs") or []

    def ag_sha(self, repo: str, ag: str) -> str:
        return ((self._hiv("GET", f"/repos/{repo}/branches/{ag}") or {}).get("commit") or {}).get("sha") or ""


def telepitesek(app_id: str, privat_kulcs_pem: str, *, kuld: Callable = urllib_kuld) -> list[dict]:
    """CSAK OLVAS: az App telepítései (`GET /app/installations`, JWT-vel) — a telepítési azonosító kiolvasásához.
    → [{"id", "fiok", "repok"}]."""
    st, v = kuld("GET", f"{API}/app/installations", {"Authorization": f"Bearer {app_jwt(app_id, privat_kulcs_pem)}",
                                                    "Accept": "application/vnd.github+json",
                                                    "X-GitHub-Api-Version": API_VERZIO}, None)
    if st != 200 or not isinstance(v, list):
        raise GithubHiba(st, hopsz.kitakar((v or {}).get("message", "") if isinstance(v, dict) else str(v)))
    return [{"id": t.get("id"), "fiok": (t.get("account") or {}).get("login"),
             "repok": t.get("repository_selection")} for t in v]


def env_token(prefix: str, repok: list[str], jogok: dict, *, env: dict, kuld: Callable = urllib_kuld) -> AppToken | None:
    """App-token a környezetből: `<prefix>_APP_ID`, `<prefix>_APP_KULCS` (PEM), `<prefix>_TELEPITES_ID`. Ha bármelyik
    hiányzik: None (a hívó kimondja, hogy nincs GitHub-identitás)."""
    app_id, kulcs, tel = (env.get(f"{prefix}_APP_ID", "").strip(), env.get(f"{prefix}_APP_KULCS", ""),
                          env.get(f"{prefix}_TELEPITES_ID", "").strip())
    if not (app_id and kulcs.strip() and tel):
        return None
    return AppToken(app_id, kulcs.replace("\\n", "\n"), tel, repok, jogok, kuld)
