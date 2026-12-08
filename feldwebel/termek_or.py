"""TERMÉK-ŐR (2026-12-08 este) — a kért dokumentum nélkül a Feldwebel köre nem zárul. LLM nélkül.

MIÉRT
-----
A Kommandant (12-08, Telegram, egy tévés producerlevélre): „Az anyagokra és a témákra kérek egy felkészítő anyagot a
stúdióba.” A Feldwebel egyetlen eszközt hívott (`gmail_search`), utánanézés nélkül 7–8 ezer karakteres szöveget írt a
csevegésbe, Studio-dokumentum nem készült, és a válasz a Telegramon 3800 karakternél levágódott. A Kommandant: „nem adta
ki, nem vitte végig … nem volt utánanézés”; és: „a rendszernek önállóan kéne tudnia ezt megcsinálni”. A `dokumentum`
kategória (a `studio`) elő volt töltve — a modell egyszerűen nem használta.

HOGYAN (a visszadobás-őr mintájára, `visszadobas.py`)
---------------------------------------------------
  * `keres(szoveg)`: a Kommandant üzenete mit kér — `dokumentum` (Studio / Word / PDF / diasor, kérő igével) és/vagy
    `felkeszito` (felkészítő anyag, háttéranyag, briefing, eligazítás). Csak a kérés számít: „mi van a Studióban?”
    nem kérés.
  * a kör eszközei: `termek(nev, eredmeny)` — kész Studio-fájl (`edit_url` / `file_id` a `studio`, `studio_dokumentum`,
    `studio_diasor` eredményében); `utananezes(nev)` — friss forrás (Echolot, webes keresés, oldal).
  * `hiany(kert, termek_megvan, kutatott)`: mi hiányzik a kész válasz mellől. Ha valami, a kör EGYSZER újrafut a
    `jegyzet()` rendszer-jegyzettel (a nyomban: `termek_or`) — a modell eszközökkel folytatja.
A felkészítő anyag maga is dokumentum: ha Studiót nem mondott, akkor is ott készül (a csevegésbe csak összefoglaló és
link megy) — a hosszú szöveg a Telegramon úgyis darabokra esik.
"""
from __future__ import annotations

import json
import re
import unicodedata


def _alap(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


#: kérő ige / kérés (a „mi van a Studióban?” nem kérés)
_KERES = re.compile(r"\b(kerek|kerem|kernek|kernem|keszits|keszitsd|keszitsetek|csinalj|csinald|csinaljatok|ird\s+meg|"
                    r"irj\b|irjatok|allits\s+ossze|allitsd\s+ossze|rakd\s+ossze|tedd\s+(be|fel)|kellene|kene|kell\s+egy|"
                    r"legyen\s+(egy|belole)|szeretnek)")
#: Studio-dokumentum mint kért eredmény
_DOKUMENTUM = re.compile(r"\bstudio(ba|ban)?\b|\bdokumentum(ot|kent|ba|ban)?\b|\bdoksi|\bword(be|ben|ot|os)?\b|"
                         r"\bdocx\b|\bpdf(et|be|ben|kent)?\b|\bdiasor|\bprezentaci")
#: felkészítő / háttéranyag
_FELKESZITO = re.compile(r"felkeszit|felkeszulesi\s+anyag|hatteranyag|\bbriefing|eligazitas")

#: a kész Studio-fájlt adó eszközök
TERMEK_ESZKOZOK = frozenset({"studio", "studio_dokumentum", "studio_diasor"})
#: friss forrás: Echolot, webes keresés, oldal
UTANANEZES = frozenset({"echolot_query", "web_search", "web_fetch", "web_scrape", "news_search", "search_news",
                        "echolot", "engine"})


def keres(szoveg: str) -> frozenset:
    """A Kommandant üzenete milyen terméket kér: {'dokumentum', 'felkeszito'} részhalmaza. Sosem dob."""
    s = _alap(szoveg)
    if not _KERES.search(s):
        return frozenset()
    ki = set()
    if _DOKUMENTUM.search(s):
        ki.add("dokumentum")
    if _FELKESZITO.search(s):
        ki |= {"felkeszito", "dokumentum"}
    return frozenset(ki)


def termek(nev: str, eredmeny) -> bool:
    """Kész Studio-fájl jött-e ebből a hívásból (`edit_url` vagy `file_id` a válaszban, hiba nélkül). Sosem dob."""
    if nev not in TERMEK_ESZKOZOK or not isinstance(eredmeny, str):
        return False
    if '"edit_url"' not in eredmeny and '"file_id"' not in eredmeny:
        return False
    try:
        d = json.loads(eredmeny)
    except (TypeError, ValueError):
        return True                      # nem JSON, de hordozza a linket
    return not (isinstance(d, dict) and d.get("error"))


def utananezes(nev: str) -> bool:
    return nev in UTANANEZES or nev.startswith("echolot")


def hiany(kert: frozenset, termek_megvan: bool, kutatott: bool) -> list[str]:
    """Mi hiányzik a kész válasz mellől: ['utananezes', 'dokumentum'] részhalmaza, sorrendben."""
    ki = []
    if "felkeszito" in kert and not kutatott:
        ki.append("utananezes")
    if "dokumentum" in kert and not termek_megvan:
        ki.append("dokumentum")
    return ki


def jegyzet(hianyzik: list[str]) -> str:
    """A javító rendszer-jegyzet a modellnek (egyszer)."""
    sorok = ["TERMÉK-ŐR: a válaszod még nem az, amit a Kommandant kért — most fejezd be, eszközökkel:"]
    if "utananezes" in hianyzik:
        sorok.append("- Felkészítő anyaghoz témánként friss utánanézés kell (`echolot_query`, `web_search`): a legújabb "
                     "fejlemény, az ellenhang, a háttér és a magyar vonatkozás — forrással. A levél vagy a kérés "
                     "szövegét ne csak átírd.")
    if "dokumentum" in hianyzik:
        sorok.append("- A kész anyag DOKUMENTUM a Studióban: a `studio` eszközzel (új Word Markdownból: convert, "
                     "source_format=\"md\", target_format=\"docx\"; vagy wordcraft), formázva (címsorok, felsorolás). Ha "
                     "a `studio` nincs betöltve, töltsd be a `dokumentum` kategóriát. A válaszba csak 3–6 soros "
                     "összefoglaló és az edit_url megy, a teljes szöveg nem.")
    sorok.append("Ne kérdezz, ne ígérj: csináld meg, és a kész eredményt add át.")
    return "\n".join(sorok)
