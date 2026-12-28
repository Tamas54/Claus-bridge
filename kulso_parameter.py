"""KÜLSŐ MCP — A HÍVÁS PARAMÉTEREI (2026-12-28, Faber #59): amit a modell egyértelműen mondott, az jusson el a szerverig.

MIÉRT
-----
A 7 napos nyomban a `lexonomics` 4 hívásából 2 hibás. A nyom csak az eszköz nevét őrizte, a hiba szövegét nem, ezért a
két hívás pontos oka nem olvasható vissza. A kódból viszont látszik, hol vész el egy jó szándékú hívás:
  * a `parameterek` JSON-SZÖVEGKÉNT jött (`"{\\"q\\": …}"`) → a Bridge némán `{}`-ra cserélte → a szerver: „q: 1 to 300
    characters.”;
  * a paraméterek LAPOSAN, az `eszkoz` mellett jöttek → elvesztek, ugyanaz a hiba;
  * a szokásos másik név (`query` a `q` helyett, `citation` a `path` helyett) → a szerver a hiányzót kéri;
  * a határon túli szám (`limit=50`, a szerver 20-ig enged) → „limit: from 1 to 20.”;
  * a magyar alakú dátum (`2026. 12. 28.`) → „date: a date in the form YYYY-MM-DD.”.

HOGYAN
------
`kibont(args)`: az eszközhívás argumentumaiból a paraméterek (szöveg → objektum, lapos → objektum).
`igazit(parameterek, sema)`: a szerver SAJÁT sémájához igazít, és felsorolja, mit igazított.
Mindkettő csak azt a szervert érinti, amelyik a sorában kéri (`parameter_igazitas`, ma a Lexonomics). CSAK OLVASÓ szerver
kérheti: a bizalmi kapu (`bizalom.py`) és az SF-őr az objektum alakú `parameterek`-et ítéli meg, egy író szervernél a
kibontott szöveg a kapu mellett menne el. Új értéket nem talál ki: ami nem egyértelmű, változatlanul megy, és a szerver
hibája marad hiba.

MIT AD
------
A jó szándékú hívás elsőre lefut; az igazítás a válaszban kimondva (`bridge_javitas`), nem némán.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

#: a szerver neve → a modellek szokásos más nevei (csak ha a séma ismeri a célt, és az álnevet nem)
ALNEVEK: dict[str, tuple[str, ...]] = {
    "q": ("query", "kerdes", "kereses", "keresoszo", "kifejezes", "search"),
    "path": ("citation", "hivatkozas", "jogszabalyhely", "provision", "ref"),
    "quote": ("idezet", "text", "szoveg"),
    "date": ("datum", "nap", "as_of"),
}
_DATUM = re.compile(r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*\.?")


def kibont(args: Any) -> dict | None:
    """Az `{eszkoz, parameterek}` hívás paraméterei. JSON-szövegből is; ha a `parameterek` üres vagy hiányzik, az
    `eszkoz` mellé írt mezőkből. Ha semmi nincs: None."""
    if not isinstance(args, dict):
        return None
    p = args.get("parameterek")
    if isinstance(p, str) and p.strip():
        try:
            p = json.loads(p)
        except ValueError:
            p = None
    if isinstance(p, dict) and p:
        return p
    lapos = {k: v for k, v in args.items() if k not in ("eszkoz", "parameterek")}
    return lapos or (p if isinstance(p, dict) else None)


def _szam(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and re.fullmatch(r"\s*-?\d+\s*", v):
        return int(v)
    return None


def _iso(v: Any) -> str | None:
    m = _DATUM.fullmatch(v.strip()) if isinstance(v, str) else None
    if not m:
        return None
    try:
        return date(*(int(x) for x in m.groups())).isoformat()
    except ValueError:
        return None


def igazit(parameterek: dict, sema: dict | None) -> tuple[dict, list[str]]:
    """(az igazított paraméterek, mit igazított). A bemenetet nem módosítja."""
    props = (sema or {}).get("properties") or {}
    p, javitas = dict(parameterek or {}), []
    for cel, masok in ALNEVEK.items():
        if cel not in props or p.get(cel) not in (None, ""):
            continue
        talalt = [m for m in masok if m not in props and p.get(m) not in (None, "")]
        if len(talalt) == 1:                                # két jelölt közül nem választ
            p[cel] = p.pop(talalt[0])
            javitas.append(f"{talalt[0]} → {cel}")
    for nev, s in props.items():
        if nev not in p or not isinstance(s, dict):
            continue
        if s.get("type") == "integer":
            n = _szam(p[nev])
            if n is None:
                continue
            also, felso = s.get("minimum"), s.get("maximum")
            uj = max(n, also) if also is not None else n
            uj = min(uj, felso) if felso is not None else uj
            if uj != n:
                javitas.append(f"{nev}: {n} → {uj} (a szerver határa)")
                p[nev] = uj
        elif nev == "date" or nev.startswith("date_"):
            iso = _iso(p[nev])
            if iso and iso != p[nev]:
                javitas.append(f"{nev}: {p[nev]} → {iso}")
                p[nev] = iso
    return p, javitas


def megjegyzes(szoveg: str, javitas: list[str]) -> str:
    """Az igazítás a válaszban: JSON-objektumnál első mezőként (a levágott JSON elején is), különben külön sorban."""
    if not javitas:
        return szoveg
    mit = "; ".join(javitas)
    torzs = (szoveg or "").lstrip()
    if torzs.startswith("{") and torzs[1:].lstrip()[:1] == '"':
        return '{"bridge_javitas": ' + json.dumps(mit, ensure_ascii=False) + ", " + torzs[1:].lstrip()
    return f"{szoveg}\n[A Bridge igazította a paramétereket: {mit}]"


def hiba_magja(szoveg: str) -> str:
    """A szerver hibaborítékából (`{"error", "message", "disclaimer", "sources", …}`) maga a hiba; más alak változatlan."""
    try:
        d = json.loads(szoveg)
    except (ValueError, TypeError):
        return szoveg
    if not isinstance(d, dict) or not isinstance(d.get("error"), str) or not d["error"]:
        return szoveg
    uzenet = d.get("message")
    return f"{d['error']}: {uzenet}" if isinstance(uzenet, str) and uzenet else d["error"]
