"""A névelő szám előtt: „a” vagy „az” — determinisztikusan, a kiejtés szerint (12-06).

A Feldwebel bitcoin-válaszában (12-06 17:13) négyszer állt „a 52 hetes” és egyszer „a 50 napos”. A szám előtt a
névelőt a kimondott alak dönti el: magánhangzóval kezdődik → „az”.
- 1-gyel kezdődő: egy (1), ezer… (1000–1999), egymillió… (7 jegy), egymilliárd… (10 jegy) → az;
  tíz…, száz…, tízezer…, százezer… → a.
- 5-tel kezdődő: öt, ötven, ötszáz, ötezer… → mindig az.
- minden más számjegy (2 kettő, 3 három, 4 négy, 6 hat, 7 hét, 8 nyolc, 9 kilenc, 0 nulla) → a.
Sorszámnévre (1. első, 5. ötödik, 10. tizedik) és tizedes törtre (1,5 egy egész öt) ugyanez a szabály áll.
Csak a különálló „a” szót javítja „az”-ra, közvetlenül egy szám előtt; kódblokkhoz és linkhez nem nyúl. Fordítva
nem: az „az” névmás is lehet („a lényeg az 3 pont”), ott a csere hibát vinne be. Angol szövegrészben („a 5-year
plan”, „a 50 percent chance”) sem javít.
"""
from __future__ import annotations

import re

#: szám: ezres tagolás szóközzel / nem törő szóközzel is („3 425”), utána tizedes rész vagy pont (sorszám) lehet
_SZAM = r"\d{1,3}(?:[   ]\d{3})+(?![\d])|\d+"
_MINTA = re.compile(r"(?<![\w\-/.])(a|A)([  ])(" + _SZAM + r")(?=[\s.,:;%\-–—)\]°'’”\"]|$)")
#: angol szövegrész jele közvetlenül a szám után („5-year”, „50 percent”, „5 million”)
_ANGOL = re.compile(r"(?:-|\s)(?:year|day|week|month|star|point|hour|minute|step|page|percent|million|billion|"
                    r"times|years|days|weeks|months|hours|minutes|points|steps)\b", re.IGNORECASE)
_KOD = re.compile(r"```.*?```|`[^`\n]*`|https?://\S+", re.DOTALL)


def kell_z(szam: str) -> bool:
    """Igaz, ha a szám kimondott alakja magánhangzóval kezdődik („az” kell elé)."""
    jegyek = re.sub(r"\D", "", re.split(r"[,.]", str(szam or ""))[0])     # az egészrész dönt (1,5: egy egész öt)
    if not jegyek:
        return False
    if jegyek[0] == "5":
        return True
    if jegyek[0] == "1":
        return len(jegyek) % 3 == 1          # 1, 1xxx, 1xxxxxx, 1xxxxxxxxx
    return False


def _csere(m: re.Match) -> str:
    nevelo, koz, szam = m.group(1), m.group(2), m.group(3)
    if kell_z(szam) and not _ANGOL.match(m.string, m.end()):
        nevelo = {"a": "az", "A": "Az"}[nevelo]
    return nevelo + koz + szam


def javit(szoveg: str) -> str:
    """A szám előtti névelők javítása; a kódblokk, a kódrészlet és a link érintetlen. Sosem dob."""
    if not szoveg or not any(c.isdigit() for c in szoveg):
        return szoveg or ""
    try:
        ki, poz = [], 0
        for k in _KOD.finditer(szoveg):
            ki.append(_MINTA.sub(_csere, szoveg[poz:k.start()]))
            ki.append(k.group(0))
            poz = k.end()
        ki.append(_MINTA.sub(_csere, szoveg[poz:]))
        return "".join(ki)
    except Exception:  # noqa: BLE001 — a javító soha ne vigye el a választ
        return szoveg
