"""A felhős Faber műhelyei (2026-11-30, Opus-prompt 09). A gépi Faber `~/faber/repok.json`-jának felhős párja.

A `~/faber` repó nincs a GitHubon, ezért a felhős Faber nem olvashatja onnan: a GitHubos műhelyek leírása itt él. A
`vedett` lista a gépi profil `vedett`-je (változatlanul átvéve), az `alkotmany_vedett` a felhőben ÚJ, gépi határ: a
kapu, a fizetés, a hitelesítés, a széf, a Faber futtató- és őrkódja, a tesztek őre (`faber_or.BRIDGE_VEDETT`).

A 3. lépés (árnyék) EGY műhelyen fut: a Bridge-en. A többi GitHubos műhely (Echolot, StatData, Studio) a 6. lépésben
jön, egyenként; a `memoria-rag` és a `~/faber` csak a gépen él, az a gépi Faber gazdasága marad.
"""
from __future__ import annotations

import hashlib
import os

import faber_or

GYOKER = os.path.dirname(os.path.abspath(__file__))

MUHELYEK: dict[str, dict] = {
    "bridge": {
        "nev": "Claus-Bridge",
        "repo": "Tamas54/Claus-bridge",
        "nyilvanos": True,              # token NÉLKÜL klónozható: a homokozóban a `git push` nem megy
        "fo_ag": "main",
        "leiras": ("a Kommandant Bridge-e (Railway, push = deploy): Telegram-agy (Feldwebel), LLM-kapu (llm_kapu.py), "
                   "külső MCP-k (kulso_mcp.py), mellékletek, önvizsgálat (selfdiag.py + a próbák a server.py-ban), "
                   "önjavítás (onjavitas.py), webes felület (ui_kabin.py, static/app), API-kapu (api_kapu.py)"),
        "olvasd": "CLAUDE.md",
        "telepit": "python -m pip install -q -r requirements.txt -r requirements-dev.txt",
        "teszt": "python -m pytest -q -p no:cacheprovider --ignore=tests/test_youngereka_lesesaal.py -x",
        "tesztmappa": "tests/ (pytest, a meglévő tesztek mintájára; hálózat a tesztben tilos)",
        "vedett": [".env", ".env.*", "*.db", "*.db-*", ".claude/*", "railway.json", "Procfile", "requirements.txt"],
        "alkotmany_vedett": list(faber_or.BRIDGE_VEDETT),
    },
}


def profil(repo: str) -> dict | None:
    return MUHELYEK.get(repo)


def alkotmany() -> str:
    """Az alkotmány szövege — a `~/faber/alkotmany.md` VÁLTOZATLAN másolata (a teszt a lenyomatát rögzíti)."""
    with open(os.path.join(GYOKER, "alkotmany.md"), encoding="utf-8") as f:
        return f.read()


def alkotmany_lenyomat() -> str:
    return hashlib.sha256(alkotmany().encode("utf-8")).hexdigest()
