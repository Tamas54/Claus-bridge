"""ADATFORRÁS-BELÉPÉSEK (Opus-prompt 05, 2026-11-29) — a kapcsolók tokenjei titkosítva a Postgresben.

MIÉRT: az átvett `connectors/oauth.py` fájlba menti a tokeneket (`DEFAULT_CONFIG_DIR`), ami a Railway-n
újraindításkor elvész — és nyíltan van a lemezen. Itt:
  * a token a `szef.lezar` / `szef.kinyit` párossal titkosítva a `pgtar.kv`-ban (`bridge_kv`, kulcs:
    `adat_belepes:<kapcsoló>`), a rekordhoz és a céljához kötve (AAD); a széfkulcs (`SZEF_KULCS`) az adatbázison
    kívül van, és ugyanaz, amivel a széf készült (a próba-érték ellenőrzi: rossz kulccsal semmi nem íródik);
  * a kapcsoló példányosítása előtt a token egy FOLYAMAT-PRIVÁT mappába kerül (0700, a fájl 0600), a szinkron után a
    mappa törlődik; ha a kapcsoló közben frissítette (Google: új access token), a friss érték titkosítva visszaíródik;
  * kulcs nélkül ZÁRVA BUKIK (`szef.SzefZarva`): nem ír, nem olvas, és a kabin egy mondatban kimondja.

OAUTH A KABINBÓL (nem helyi böngészőből — az átvett `open_browser` pótlása szándékosan hibát dob):
  „Csatlakoztatás” → `oauth_link(...)`: az engedélyező link CSAK a kabin hitelesített válaszába kerül (soha a
  modellhez, naplóba vagy csatornára). A `state` egyszer használható, 10 percig él, a kapcsolóhoz kötött. A
  visszahívás a `/api/ui/adat/visszahivas` úton jön: ott a SameSite=Strict süti nem jön át (a szolgáltató oldaláról
  érkező átirányítás más oldalról jön), ezért az út a `state`-tel hitelesít.

A MEGLÉVŐ GOOGLE-BELÉPÉS (`GOOGLE_TOKEN_JSON`, `GOOGLE_REAUTH.md`, `reauth.py`): ha a hatóköre tartalmazza a Drive
olvasását, a Drive-kapcsoló ezt használja — a Kommandant ne lépjen be kétszer. Ha nem, a kabin megmondja: egy
újraengedélyezés kell, amely a Gmail és a naptár mellé a `drive.readonly`-t is kéri (`GOOGLE_HATOKOR`).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import shutil
import tempfile
import threading
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

import pgtar
import szef

logger = logging.getLogger("adat_belepes")

KV_ELOTAG = "adat_belepes:"
TULAJ = "kommandant"
STATE_ERVENY_S = 10 * 60
VISSZAHIVAS_UT = "/api/ui/adat/visszahivas"

#: A Bridge meglévő Google-hatóköre (server.GOOGLE_SCOPES) + a Drive olvasása: EGY engedélyezés mindkettőre.
GOOGLE_HATOKOR = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.readonly",
]
DRIVE_HATOKOR = ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/drive")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
#: Melyik kapcsoló melyik OAuth-szolgáltatón lép be.
OAUTH_KAPCSOLO = {"gdrive": "google"}


def _kotes(kapcsolo: str) -> list[str]:
    return [TULAJ, "adat_belepes", kapcsolo]


# ══ 1. A TITKOSÍTOTT TÁR ══════════════════════════════════════════════════════════════════════════════════════════

class Belepesek:
    """A kapcsolók belépései a kulcs–érték tárban, titkosítva. A nyers érték sehol nem íródik ki."""

    def __init__(self, kv=None):
        self.kv = kv or pgtar.kv()

    def _kulcs(self) -> bytes:
        # a széf saját ellenőrzése: a kulcs az, amivel a széf (és a próba-érték) készült — különben SzefZarva
        return szef.Szef(kv=self.kv, tar=szef.MemSzeftar())._kulcs()

    def ment(self, kapcsolo: str, adat: dict, *, fiok: str = "") -> None:
        k = self._kulcs()
        self.kv.ir(KV_ELOTAG + kapcsolo, {"zart": szef.lezar(k, _kotes(kapcsolo), json.dumps(adat, ensure_ascii=False)),
                                          "fiok": fiok[:80], "mentve": time.time()})
        logger.info("adat_belepes: a %s belépése mentve (titkosítva)", kapcsolo)

    def olvas(self, kapcsolo: str) -> dict | None:
        sor = self.kv.olvas(KV_ELOTAG + kapcsolo)
        if not sor:
            return None
        return json.loads(szef.kinyit(self._kulcs(), _kotes(kapcsolo), sor["zart"]))

    def meta(self, kapcsolo: str) -> dict | None:
        """A belépés nyílt adatai (fiók-eleje, mentés ideje) — kulcs nélkül is olvasható, titok nincs benne."""
        sor = self.kv.olvas(KV_ELOTAG + kapcsolo)
        return {"fiok": sor.get("fiok", ""), "mentve": sor.get("mentve")} if sor else None

    def torol(self, kapcsolo: str) -> None:
        self.kv.torol(KV_ELOTAG + kapcsolo)
        logger.info("adat_belepes: a %s belépése törölve", kapcsolo)


def fiok_eleje(s: str) -> str:
    s = str(s or "")
    return (s[:2] + "…") if s else ""


# ══ 2. A MEGLÉVŐ GOOGLE-BELÉPÉS ═══════════════════════════════════════════════════════════════════════════════════

def google_meglevo() -> dict | None:
    """A `GOOGLE_TOKEN_JSON` (nyers vagy base64 JSON) → a kapcsolók token-alakja, vagy None. Csak a hatókört nézi; a
    hálózatot nem."""
    nyers = (os.environ.get("GOOGLE_TOKEN_JSON") or "").strip()
    if not nyers:
        return None
    try:
        try:
            d = json.loads(nyers)
        except ValueError:
            d = json.loads(base64.b64decode(nyers).decode())
    except Exception:  # noqa: BLE001
        logger.warning("adat_belepes: a GOOGLE_TOKEN_JSON nem olvasható")
        return None
    if not isinstance(d, dict):
        return None
    hatokor = d.get("scopes") or (d.get("scope") or "").split()
    return {"access_token": d.get("token") or d.get("access_token") or "", "token": d.get("token") or "",
            "refresh_token": d.get("refresh_token") or "", "client_id": d.get("client_id") or "",
            "client_secret": d.get("client_secret") or "", "scopes": list(hatokor or [])}


def google_drive_megvan(t: dict | None) -> bool:
    return bool(t and t.get("refresh_token") and t.get("client_id") and t.get("client_secret")
                and any(h in (t.get("scopes") or []) for h in DRIVE_HATOKOR))


# ══ 3. IDEIGLENES FÁJL (folyamat-privát mappa) ════════════════════════════════════════════════════════════════════

def _alap_mappa() -> Path:
    """A folyamat-privát mappák szülője: az átvett kód konfigmappája alatt (`BRIDGE_ATVETT_MAPPA` / `data/atvett/`)."""
    import atvett  # noqa: F401
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    p = Path(DEFAULT_CONFIG_DIR) / "folyamat"
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def _ir_privat(ut: str, adat: dict) -> None:
    fd = os.open(ut, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(adat, f, ensure_ascii=False)


@contextmanager
def ideiglenes(kapcsolo: str, adat: dict | None, *, belepesek: Belepesek | None = None, visszair: bool = True):
    """A token egy folyamat-privát mappában, a blokk idejére → a fájl útja (üres token: a fájl nem jön létre).
    A blokk után: ha a kapcsoló frissítette a fájlt, az új érték titkosítva vissza; a mappa törlődik."""
    mappa = tempfile.mkdtemp(prefix=f"{kapcsolo}-{os.getpid()}-", dir=str(_alap_mappa()))
    ut = os.path.join(mappa, f"{kapcsolo}.json")
    try:
        if adat:
            _ir_privat(ut, adat)
        yield ut
    finally:
        try:
            if visszair and adat and os.path.exists(ut):
                with open(ut, encoding="utf-8") as f:
                    uj = json.load(f)
                if isinstance(uj, dict) and uj != adat:
                    b = belepesek or Belepesek()
                    b.ment(kapcsolo, uj, fiok=(b.meta(kapcsolo) or {}).get("fiok", ""))
        except Exception as e:  # noqa: BLE001 — a frissített token elvesztése nem állíthatja meg a szinkront
            logger.warning("adat_belepes: a %s frissített tokenje nem íródott vissza: %s", kapcsolo, type(e).__name__)
        finally:
            shutil.rmtree(mappa, ignore_errors=True)


# ══ 4. OAUTH A KABINBÓL ═══════════════════════════════════════════════════════════════════════════════════════════

_ALLAPOTOK: dict[str, dict] = {}
_ZAR = threading.Lock()


def google_kliens() -> tuple[str, str, str]:
    """(client_id, client_secret, honnan). A webes visszahíváshoz WEBES OAuth-kliens kell (a `reauth.py` asztali
    kliense csak a saját gépre irányíthat vissza): `ADAT_GOOGLE_CLIENT_ID` / `ADAT_GOOGLE_CLIENT_SECRET`. Ha nincs, a
    meglévő belépés kliense (ha az webes kliens, működik; ha asztali, a Google a visszahívást elutasítja)."""
    cid = (os.environ.get("ADAT_GOOGLE_CLIENT_ID") or "").strip()
    cs = (os.environ.get("ADAT_GOOGLE_CLIENT_SECRET") or "").strip()
    if cid and cs:
        return cid, cs, "ADAT_GOOGLE_CLIENT_ID"
    m = google_meglevo() or {}
    return m.get("client_id", ""), m.get("client_secret", ""), "GOOGLE_TOKEN_JSON" if m.get("client_id") else ""


def oauth_link(kapcsolo: str, alap_url: str, *, most: float | None = None) -> str:
    """Az engedélyező link (csak a kabin hitelesített válaszába). Hibánál ValueError, olvasható okkal."""
    if OAUTH_KAPCSOLO.get(kapcsolo) != "google":
        raise ValueError(f"a {kapcsolo} kapcsoló nem OAuth-tal lép be")
    if not alap_url:
        raise ValueError("nincs nyilvános cím (BRIDGE_PUBLIC_URL / RAILWAY_PUBLIC_DOMAIN) a visszahíváshoz")
    cid, _, _ = google_kliens()
    if not cid:
        raise ValueError("nincs Google OAuth-kliens (ADAT_GOOGLE_CLIENT_ID / _SECRET) — a Google Cloud Console-ban "
                         "egy webes kliens kell, a visszahívás címével: " + alap_url.rstrip("/") + VISSZAHIVAS_UT)
    most = time.time() if most is None else most
    state = secrets.token_urlsafe(24)
    redirect = alap_url.rstrip("/") + VISSZAHIVAS_UT
    with _ZAR:
        for s in [s for s, v in _ALLAPOTOK.items() if v["lejar"] < most]:
            _ALLAPOTOK.pop(s, None)
        _ALLAPOTOK[state] = {"kapcsolo": kapcsolo, "lejar": most + STATE_ERVENY_S, "redirect": redirect}
    q = {"client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(GOOGLE_HATOKOR),
         "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state}
    logger.info("adat_belepes: engedélyező link kiadva a kabinnak (%s)", kapcsolo)      # a link maga NEM kerül naplóba
    return f"{GOOGLE_AUTH}?{urllib.parse.urlencode(q)}"


def _csere(kod: str, redirect: str) -> dict:
    """A kód → token a Google token-végpontján (a hálózati hívás; a teszt ezt cseréli)."""
    import httpx
    cid, cs, _ = google_kliens()
    r = httpx.post(GOOGLE_TOKEN, data={"code": kod, "client_id": cid, "client_secret": cs, "redirect_uri": redirect,
                                       "grant_type": "authorization_code"}, timeout=30.0)
    r.raise_for_status()
    t = r.json()
    if not isinstance(t, dict) or not str(t.get("access_token") or "").strip():
        raise RuntimeError("a Google nem adott access tokent")
    return t


def visszahivas(state: str, kod: str, hiba: str = "", *, belepesek: Belepesek | None = None,
                most: float | None = None) -> dict:
    """A szolgáltató visszahívása. → {"ok", "kapcsolo", "uzenet"}. A `state` egyszer használható."""
    most = time.time() if most is None else most
    with _ZAR:
        a = _ALLAPOTOK.pop(state or "", None)
    if a is None or a["lejar"] < most:
        return {"ok": False, "kapcsolo": "", "uzenet": "Ez a csatlakoztatási link lejárt vagy már fel lett használva. "
                                                     "Indítsd újra a kabin Adatforrások lapjáról."}
    if hiba or not kod:
        return {"ok": False, "kapcsolo": a["kapcsolo"], "uzenet": f"A szolgáltató nem engedélyezte ({hiba or 'nincs kód'})."}
    try:
        t = _csere(kod, a["redirect"])
    except Exception as e:  # noqa: BLE001 — a kód és a token nem kerül az üzenetbe
        logger.warning("adat_belepes: a kódcsere bukott (%s): %s", a["kapcsolo"], type(e).__name__)
        return {"ok": False, "kapcsolo": a["kapcsolo"], "uzenet": f"A kódcsere nem sikerült ({type(e).__name__})."}
    cid, cs, _ = google_kliens()
    adat = {"access_token": t["access_token"], "token": t["access_token"], "refresh_token": t.get("refresh_token", ""),
            "client_id": cid, "client_secret": cs, "scope": t.get("scope", ""), "expires_in": t.get("expires_in")}
    (belepesek or Belepesek()).ment(a["kapcsolo"], adat, fiok="Google")
    return {"ok": True, "kapcsolo": a["kapcsolo"], "uzenet": "Csatlakoztatva. Az első szinkron a következő percben indul."}
