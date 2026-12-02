# Forrás: hermes-agent agent/{i18n,secret_scope}.py, utils/, hermes_constants.py, hermes_time.py @ 90f5ed2 (MIT) — pótlás: a gateway-n kívüli futáshoz kellő kis felület, a Bridge szabályaival
"""KOMPAT-RÉTEG a Hermes csatorna-illesztői alá (2026-12-02).

MIÉRT
-----
Az átvett illesztők (`atvett/hermes_agent/plugins/platforms/*`) a Hermes gateway-ében futnak: profil-hatókörös titkok,
`HERMES_HOME` alatti fájlok, i18n-katalógus. Ezek közül a csatornáknak csak egy kis felület kell; ez a modul adja, a
mi szabályainkkal:

* TITOK: `get_secret` — a Bridge átfedése (`atfedes_beallit`: a vékony réteg így adja át pl. a mi engedélylistánkat a
  Hermes `SIGNAL_ALLOWED_USERS`-ének), különben a `UnscopedSecretError` → az upstream `get_scoped_secret` az
  `os.environ`-t olvassa (egy profil, egy folyamat: a Railway).
* FÁJLOK: a Hermes a média-gyorsítótárat a `HERMES_HOME` alá írja. Nálunk a rendszer ideiglenes könyvtára alá
  (`<tmp>/bridge-csatorna/<alútvonal>`, 0700) — átmeneti gyorsítótár, nem tartós tár (a tartós tár Postgres). A régi
  fájlokat a `media_takaritas` törli (alap 24 óra).
* SZÖVEG: a Kommandantnak szóló néhány illesztő-szöveg MAGYARUL (`t`), a mi alapelvünk szerint (#8: a Kommandantnak
  szóló szöveg magyar). Ismeretlen kulcsnál a kulcs maga megy vissza — csendes üres szöveg nincs.
* NAPLÓ-SÓ: folyamatonként véletlen (a Hermes a `HERMES_HOME`-ba írná).
"""
from __future__ import annotations

import os
import secrets
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from atvett.hermes_agent.gateway._kivonat_async import consume_detached_task_result, safe_schedule_threadsafe  # noqa: F401
from atvett.hermes_agent.gateway._kivonat_retry import parse_retry_after_seconds  # noqa: F401
from atvett.hermes_agent.gateway._kivonat_utils import TRUTHY_STRINGS, is_truthy_value  # noqa: F401

# ── titok-hatókör ────────────────────────────────────────────────────────────────────────────────────────────────


class UnscopedSecretError(LookupError):
    """Nincs telepített hatókör: az upstream `get_scoped_secret` ilyenkor az `os.environ`-t olvassa."""


_ATFEDES: dict[str, str] = {}
_ATFEDES_ZAR = threading.Lock()


def atfedes_beallit(ertekek: dict[str, str]) -> None:
    """A Bridge vékony rétege adja: a Hermes-illesztő által olvasott név → a mi értékünk (pl. engedélylista)."""
    with _ATFEDES_ZAR:
        _ATFEDES.update({str(k): str(v) for k, v in (ertekek or {}).items()})


def atfedes_torol(*nevek: str) -> None:
    with _ATFEDES_ZAR:
        for n in nevek or list(_ATFEDES):
            _ATFEDES.pop(n, None)


def get_secret(name: str, default=None):
    with _ATFEDES_ZAR:
        if name in _ATFEDES:
            return _ATFEDES[name]
    raise UnscopedSecretError(name)


def current_secret_scope():
    return None


def is_multiplex_active() -> bool:
    return False


def _current_scope():
    return None


def _unscoped_profile_secrets() -> dict:
    return {}


# ── fájlok: átmeneti média-gyorsítótár ───────────────────────────────────────────────────────────────────────────

def media_gyoker() -> Path:
    alap = (os.environ.get("CSATORNA_MEDIA_KONYVTAR") or "").strip() or os.path.join(tempfile.gettempdir(),
                                                                                    "bridge-csatorna")
    return Path(alap)


def get_hermes_dir(new_subpath: str, old_name: str = "") -> Path:
    return media_gyoker() / new_subpath


def get_hermes_home() -> Path:
    return media_gyoker()


def mkdir_under_hermes_home(path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def media_takaritas(max_ora: float = 24.0) -> int:
    """A gyorsítótár `max_ora`-nál régebbi fájljainak törlése. → a törölt fájlok száma. Sosem dob."""
    torolt, hatar = 0, time.time() - max_ora * 3600
    try:
        for f in media_gyoker().rglob("*"):
            try:
                if f.is_file() and f.stat().st_mtime < hatar:
                    f.unlink()
                    torolt += 1
            except OSError:
                continue
    except OSError:
        pass
    return torolt


# ── óra, szélesség, só ───────────────────────────────────────────────────────────────────────────────────────────

def deadline_clock() -> float:
    return time.monotonic()


def wcswidth(s: str) -> int:
    """A `wcwidth.wcswidth` pótlása (a csomag nincs a Bridge-ben): széles (W/F) jel 2, kombináló 0, vezérlő 0."""
    n = 0
    for ch in s or "":
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Cc", "Cf", "Mn", "Me"):
            continue
        n += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return n


_SO = secrets.token_bytes(32)


def _log_hash_salt() -> bytes:
    return _SO


# ── szövegek (i18n): a Kommandantnak szólók magyarul ──────────────────────────────────────────────────────────────

SZOVEGEK: dict[str, str] = {
    "platform.signal.batch_pacing_notice": "(Még jönnek képek — a Signal sebességkorlátja miatt ~{wait} szünet, "
                                           "{batch}/{total}. adag.)",
    "platform.signal.wait_seconds": "{count} mp",
    "platform.signal.wait_minutes": "{count} perc",
    "platform.email.image_line": "Kép: {url}",
    "platform.email.standalone_subject": "Claus",
    "platform.irc.quit_message": "Claus leáll",
    "platform.irc.standalone_quit": "kézbesítve",
    "platform.whatsapp.approval_expired": "Ez a jóváhagyás már lejárt.",
    "platform.whatsapp.approved": "Jóváhagyva.",
    "platform.whatsapp.clarify_list_button": "Válassz",
    "platform.whatsapp.clarify_list_section": "Lehetőségek",
    "platform.whatsapp.clarify_other_description": "Saját válasz",
    "platform.whatsapp.clarify_other_title": "Más",
    "platform.whatsapp.clarify_type_answer": "Írd meg a válaszod.",
    "platform.whatsapp.slash_confirm_always": "Mindig",
    "platform.whatsapp.slash_confirm_cancel": "Mégse",
    "platform.whatsapp.slash_confirm_once": "Most",
}


def t(key: str, **kw) -> str:
    minta = SZOVEGEK.get(key)
    if minta is None:
        return key + (" " + " ".join(f"{k}={v}" for k, v in kw.items()) if kw else "")
    try:
        return minta.format(**kw)
    except (KeyError, IndexError, ValueError):
        return minta
