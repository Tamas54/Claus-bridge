"""CÍMZETT ÉS FEJLÉC (2026-11-22) — ki kinek beszél a Telegramon.

A Kommandant: „A telegrammomon keveredik melyik ügynök mit küld” és „szabad szövegesen mondhassam meg, hogy melyik
ügynöknek megy az üzi, ha véletlen keveredés lenne”.

* `cimzett(szoveg)` — az üzenet ELEJÉN álló megszólítás („Kimi, …”, „DeepSeeknek: …”, „Kérdezd meg a GLM-et: …”,
  „Feldwebel, …”, „Leutnant, …” / „Hadnagy, …”, „Faber, …”, „cli-Claus, …”) → az ügynök kulcsa. Csak az elején: „mit
  mondott tegnap a Kimi?” nem megszólítás.
* `megszolitas_nelkul(szoveg)` — a szöveg az elején álló megszólítás nélkül („Leutnant, nézd meg…” → „nézd meg…”).
* `fejlec(kulcs, modell)` — minden válasz egységes feje: ikon + NÉV + a TÉNYLEGESEN válaszoló modell
  („🔭 <b>KIMI</b> · Kimi K2.7”). A webes felület (`ui_kabin.tg_szoveg`) ugyanebből olvassa, ki beszél.
"""
from __future__ import annotations

import re

UGYNOKOK = {
    "feldwebel": {"nev": "FELDWEBEL", "ikon": "🪖"},
    # 11-30, a Kommandant: „lehetne még egy állandó ügynök mondjuk Sonnettel — általános feladatokra” (leutnant.py)
    "leutnant": {"nev": "LEUTNANT", "ikon": "⭐"},
    # 11-30, a Kommandant: „Elnevezhetünk egy külön ügynököt is »ügygazdának« mondjuk Coordinator-nak” (coordinator.py)
    "coordinator": {"nev": "COORDINATOR", "ikon": "🧭"},
    "kimi": {"nev": "KIMI", "ikon": "🔭"},
    "deepseek": {"nev": "DEEPSEEK", "ikon": "⚡"},
    "glm5": {"nev": "ERGO" if __import__("szolgaltato").glm53_nev() != "GLM-5.3" else "GLM", "ikon": "🧩"},  # 12-06
    "faber": {"nev": "FABER", "ikon": "🔧"},
    "claus": {"nev": "CLAUS · a gépen", "ikon": "🖥"},
}
#: A Bridge ügynökei, akik név szerint szólíthatók (a SiliconFlow-n, a saját modelljükön válaszolnak).
LLM_UGYNOKOK = ("kimi", "deepseek", "glm5")
#: A név szerint szólítható CLAUDE-ügynökök (11-30): a Feldwebel gépezetével, csak az Anthropic-kapun (leutnant.py).
CLAUDE_UGYNOKOK = ("leutnant", "coordinator")

_NEVEK = (
    (r"kimi", "kimi"),
    (r"deep[\s-]?seek|d[ií]psz[ií]k", "deepseek"),
    (r"glm(?:[\s-]?5(?:[.,]\d)?)?|dzsíelem|ergo", "glm5"),       # 12-06: a GLM helyén az Ergo — mindkét néven
    (r"feldwebel|feldvébel|feldvebel", "feldwebel"),
    # a Leutnant (11-30): a Kommandant hadnagya — „Leutnant, …”, „Hadnagy, …”, „@leutnant …” (a kiejtés szerint is)
    (r"leutnant|leutnánt|l[őö]jtnant|lájtnant|hadnagy", "leutnant"),
    # a Coordinator (11-30): az ügygazda — „Coordinator, …”, „Koordinátor, …”, „@coordinator …”
    (r"coordinator|koordin[áa]tor|ko-?ordin[áa]tor|[üu]gygazda", "coordinator"),
    (r"faber|fáber", "faber"),
    # cli-Claus: a Kommandant gépén futó Claude Code (11-22: „ha be van kapcsolva a gépen, akkor itt is látnom kéne”).
    # A puszta „Claus” a Bridge (Feldwebel) marad — a bot neve is Claus.
    (r"cli[\s-]?claus|kli[\s-]?klausz|claude[\s-]?code|g[ée]pi\s+claus", "claus"),
)
_NEV = "|".join(f"(?:{n})" for n, _ in _NEVEK)
_RAG = r"(?:-?(?:nek|nak|et|ot|t|tól|től|hoz|hez|höz))?"
_ELEJE = re.compile(rf"^\s*@?(?P<nev>{_NEV}){_RAG}(?=[\s,:!–\-]|$)[\s,:!–\-]*", re.IGNORECASE)
_KERD = re.compile(rf"^\s*(?:kérdezd\s+meg|kérdezzük\s+meg|szólj|írj|mondd\s+meg|üzend\s+meg|add\s+át|"
                   rf"továbbítsd)\s+(?:a|az)\s+(?P<nev>{_NEV}){_RAG}\b", re.IGNORECASE)


def _kulcs(nev: str) -> str | None:
    for minta, kulcs in _NEVEK:
        if re.fullmatch(minta, nev, re.IGNORECASE):
            return kulcs
    return None


def cimzett(szoveg: str) -> str | None:
    """Az üzenet elején megszólított ügynök kulcsa, vagy None."""
    s = szoveg or ""
    m = _ELEJE.match(s) or _KERD.match(s)
    return _kulcs(m.group("nev")) if m else None


def megszolitas_nelkul(szoveg: str) -> str:
    """A szöveg az ELEJÉN álló közvetlen megszólítás nélkül („Leutnant, nézd meg…” → „nézd meg…”, „@leutnant x” →
    „x”). A „Kérdezd meg a hadnagyot, …” alak változatlan marad (az a mondat része). Megszólítás nélkül a szöveg."""
    s = szoveg or ""
    m = _ELEJE.match(s)
    if not m or _kulcs(m.group("nev")) is None:
        return s
    return s[m.end():].lstrip()


def modell_rovid(modell: str) -> str:
    """'claude-sonnet-5-5' → 'Sonnet 5.5'; SiliconFlow-azonosítónál az utolsó tag ('Kimi-K2.7-Code')."""
    m = (modell or "").strip()
    if m.startswith("claude-"):
        reszek = m[len("claude-"):].split("-")
        return f"{reszek[0].capitalize()} {'.'.join(reszek[1:])}".strip()
    return m.rsplit("/", 1)[-1]


def fejlec(kulcs: str, modell: str | None = None) -> str:
    """„🔭 <b>KIMI</b> · Kimi-K2.7-Code” — ikon, név, és a TÉNYLEGESEN válaszoló modell (ha ismert)."""
    u = UGYNOKOK.get(kulcs, {"nev": (kulcs or "?").upper(), "ikon": "•"})
    return f"{u['ikon']} <b>{u['nev']}</b>" + (f" · {modell_rovid(modell)}" if modell else "")


_BIZTATAS = re.compile(r"\b(hajr[áa]|mehet|rajta|csin[áa]ld|igen|ok[ée]?|j[óo]|[ée]les[íi]tsd|go|let'?s go)\b", re.IGNORECASE)
_TAGADAS = re.compile(r"\b(m[ée]gse|ne\b|[áa]llj|v[áa]rj|nem)\b", re.IGNORECASE)


def biztatas(szoveg: str) -> bool:
    """„Oké Faber, hajrá!”, „mehet”, „csináld” — igenlő biztatás, tagadás nélkül."""
    s = szoveg or ""
    return bool(_BIZTATAS.search(s)) and not _TAGADAS.search(s)


_ALLAPOT = re.compile(r"\?|\b(mi a helyzet|hol tartasz|hol tart|[áa]llapot|mit csin[áa]lsz|k[ée]sz vagy)\b", re.IGNORECASE)


def allapot_kerdes(szoveg: str) -> bool:
    return bool(_ALLAPOT.search(szoveg or ""))
