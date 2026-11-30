"""A felhős Faber naplója: egy JSON-sor eseményenként a szabványos kimenetre (a Railway naplója ezt gyűjti).

Minden szöveg a `hopsz.kitakar`-on megy át (kulcs, token, DSN-jelszó, a környezet titkos változói) — a naplóba titok
nem kerül. A tartós nyom a Bridge `faber_futas` táblájában van (a futás zárása); ez a napló a menet közbeni lépés."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

import hopsz

_KIMENET = sys.stdout


def _tiszta(v):
    if isinstance(v, str):
        return hopsz.kitakar(v)[:2000]
    if isinstance(v, dict):
        return {k: _tiszta(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_tiszta(x) for x in v][:50]
    return v


def naplo(esemeny: str, **mezok) -> dict:
    sor = {"ido": datetime.now(timezone.utc).isoformat(timespec="seconds"), "esemeny": esemeny, **_tiszta(mezok)}
    print(json.dumps(sor, ensure_ascii=False, default=str), file=_KIMENET, flush=True)
    return sor
