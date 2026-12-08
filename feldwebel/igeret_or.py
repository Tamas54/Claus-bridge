"""ÍGÉRET-ŐR (2026-12-08 este) — a Feldwebel nem állíthat olyan lépést, amit a körben nem hajtott végre. LLM nélkül.

MIÉRT
-----
Egy felkészítő-kérés két körében a Feldwebel ezt írta a Kommandantnak: „A #F123-at lezárom a Coordinatornál” és „A
wordcraft hibáját Faber elé teszem” — egyik mögött sem volt eszközhívás (a körök eszközei: `gmail_search`; ill.
`web_search`, `echolot_query`, `studio`). A Kommandant: ezt is oldjuk meg.

HOGYAN (a visszadobás- és a termék-őr mintájára)
-----------------------------------------------
  * `SZABALYOK`: első személyű cselekvés-állítás + a tárgya (Faber, egy #F-ügy lezárása, naptár, feladatlista,
    ügynök, levél) → az eszközök, amelyek közül legalább egynek futnia kellett a körben. Az idézet („…”) nem állítás.
  * `hianyzo(valasz, eszkozok)`: a teljesítetlen állítások (szabály, mondat). Ha van, a kör EGYSZER újrafut a
    `jegyzet()`-tel: hajtsd végre most az eszközzel, vagy vedd ki a mondatot, és mondd ki, mi maradt nyitva.
  * ha az újrafutás után is marad, a válasz végére determinisztikusan odakerül (`megjegyzes()`): „⚠️ Nem történt meg: …”
    — néma, hamis „megcsináltam” nem mehet ki.
"""
from __future__ import annotations

import re
import unicodedata

from feldwebel.visszadobas import _IDEZET

_IGE = r"(teszem|kuldom|adom|atadom|jelzem|tovabbitom|szolok|kerem|beirom|felveszem|rogzitem|elinditom|inditom)"

#: (név, minta az ékezet nélküli, kisbetűs mondaton, a teljesítő eszközök)
SZABALYOK: tuple[tuple[str, re.Pattern, frozenset], ...] = tuple((n, re.compile(m), frozenset(e)) for n, m, e in (
    ("faber", r"\bfaber\w*\b[^.\n]{0,40}\b" + _IGE + r"\b|\b" + _IGE + r"\b[^.\n]{0,40}\bfaber", {"faber"}),
    ("ugy_lezaras", r"\b(lezarom|zarom\s+le)\b[^.\n]{0,50}#\s?f?\s?\d+|#\s?f\s?\d+\w*[^.\n]{0,50}\b(lezarom|zarom\s+le)\b",
     {"feladat"}),
    ("naptar", r"\b(beirom|felveszem|rogzitem)\b[^.\n]{0,40}\bnaptar", {"calendar_create", "create_calendar_event"}),
    ("feladatlista", r"\b(felveszem|rogzitem|beirom)\b[^.\n]{0,40}\bfeladat", {"create_task", "update_task", "feladat"}),
    ("ugynok", r"\b(elinditom|inditom)\b[^.\n]{0,40}\b(ugynok|feladat)", {"ugynok", "ai_task", "feladat"}),
    ("level", r"\b(elkuldom|megirom|kuldom)\b[^.\n]{0,40}\b(level|e-?mail|valasz)\w*", {"send_email", "gmail_tervezet",
                                                                                         "draft_reply"}),
))

_MONDAT = re.compile(r"(?<=[.!?])\s+|\n+")


def _alap(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def hianyzo(valasz: str, eszkozok) -> list[tuple[str, str]]:
    """A válasz teljesítetlen cselekvés-állításai: [(szabály, a mondat eredeti szövege)]. Sosem dob."""
    futott = set(eszkozok or ())
    ki: list[tuple[str, str]] = []
    for mondat in _MONDAT.split(_IDEZET.sub(" ", str(valasz or ""))):
        m = _alap(mondat)
        if not m.strip():
            continue
        for nev, minta, kell in SZABALYOK:
            if minta.search(m) and not (kell & futott):
                ki.append((nev, mondat.strip()[:200]))
                break
    return ki


_ESZKOZ_NEV = {"faber": "`faber`", "ugy_lezaras": "`feladat` (lezaras)", "naptar": "`calendar_create`",
               "feladatlista": "`create_task`", "ugynok": "`ugynok` / `feladat`", "level": "`send_email` / tervezet"}


def jegyzet(hianyok: list[tuple[str, str]]) -> str:
    sorok = ["ÍGÉRET-ŐR: a válaszod olyan lépést állít, amit ebben a körben NEM hajtottál végre:"]
    for nev, mondat in hianyok:
        sorok.append(f"- „{mondat}” — eszköz: {_ESZKOZ_NEV.get(nev, nev)}")
    sorok.append("Hajtsd végre most az eszközzel, és a válasz a megtörtént lépést mondja; ha nem lehet, vedd ki a "
                 "mondatot, és mondd ki egyenesen, mi maradt nyitva és miért.")
    return "\n".join(sorok)


def megjegyzes(hianyok: list[tuple[str, str]]) -> str:
    """A válasz végére, ha az újrafutás után is maradt teljesítetlen állítás."""
    return "\n\n" + "\n".join(f"⚠️ Nem történt meg (eszköz nem futott): „{m}”" for _, m in hianyok)
