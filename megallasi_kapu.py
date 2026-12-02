# Forrás: hermes-agent agent/turn_stop_gates.py + agent/verification_stop.py @ 90f5ed2 (MIT) — a visszatoló üzenet magyarul (a jelentés változatlan), a kapu a Bridge eszközhurkán (nachtschicht._hurok), a Coordinator zárásán és a Nachtschicht tételén; a bizonyíték a bizonyiteknaplo.py-ból.
"""MEGÁLLÁSI KAPU (2026-12-02, Hermes 2. hullám) — amikor egy ügynök „kész”-t mond, a kapu visszatolhatja: bizonyította-e?

MIÉRT
-----
A Kommandant: „a »kész« csak igazolással megy át” (web-Claus #3382, 2. hullám). A Hermes Agent kapuja (turn_stop_gates +
verification_stop) a kör végén, amikor a modell szöveggel megállna, megnézi a bizonyítéknaplót: ha nincs friss,
átment bizonyíték, a választ KÖZBENSŐ válaszként megtartja, és egy rendszer-üzenettel visszaküldi a modellt („nincs
friss igazolás: futtasd az ellenőrzést, olvasd el a hibát, javíts, és foglald össze, mi ment át; ha nem lehet, mondd ki
a konkrét akadályt”). Legfeljebb KÉTSZER (`MAX_NUDGE`); ha a keret közben elfogy, a jelölt válasz megy (a Hermes
`pending_verification_response`-a) — a kapu soha nem nyel el választ.

HOGYAN (egy-egy hívási pont, ahol a „kész” állításnak tétje van; a beszélgetés rövid köreit nem lassítja)
----------------------------------------------------------------------------------------------------
  * FELADAT-ÜGYNÖK (`feladat_ugynok.futas`): a végrehajtót a `figyelo()` csomagolja (minden eszköz-kimenet a futás
    pufferébe kerül, PG-hívás nélkül), az első kör a `hurok()`-on megy (a `nachtschicht._hurok` köré). A futás naplójába
    a `lezar()` írja, mi igazolt (`e["bizonyitek"]`), és a jelentés egy sora (`jelentes_sor`) ezt mondja ki.
  * NACHTSCHICHT tétele (`nachtschicht.dolgozik`): a kért eredmény a TERMÉK (dokumentum, levéltervezet) — a kapu addig
    tolja vissza a „kesz”-t, amíg nincs (`termek_kell`).
  * COORDINATOR zárása (`coordinator._dont`, a `lezar` + `teljesult` ágon): az ügy résztvevőinek KÓDBÓL olvasott vége és
    a saját végrehajtó kör eszközei a bizonyítékok (`ugy_zaras`, `nyombol`); ha nincs igazolás, a visszatoló üzenet a
    végrehajtó kör utasítása lesz (a próbák plafonján belül), különben a zárójelentés kimondja, mi igazolt.

SZÁNDÉK-MONDAT (12-02, Venice-költség 2. kör): a „kész” nem lehet bejelentés. A Bari-út két első körének (ai_task #622,
#623) végeredménye ez volt: „… indítom a radius-szálláskeresést”, „Még egy fontos dolgot leellenőrzök …” — szándék, nem
eredmény. A `csak_szandek()` ezt ismeri fel (rövid szöveg, a vége felé most-idejű cselekvés vagy engedélykérés, nem
ütemezett), és az `itel()` minden bizonyíték-állapotnál visszatolja (`U_SZANDEK`): hajtsd végre most, és a kész
eredményt írd meg. Ugyanez a felismerő dönti el az ai_task szintézisében és al-agentjeinél (`server.csak_szandek`).

KAPCSOLÓ: `MEGALLASI_KAPU` = `ki` | `arnyek` (ALAP) | `be`.
  * árnyék: a bizonyíték gyűlik (Postgres), az ítélet a naplóba és a futás adatába kerül („visszatolná”), de a modell
    NEM kap visszatoló üzenetet, és a Kommandant üzenete változatlan. Miért ez az alap: a visszatolás plusz modellkör
    (pénz), és a mai feladat-ügynökök egy része eszköz nélkül is jól dolgozik — előbb mérjük, hányszor tolna vissza.
  * be: visszatol (legfeljebb kétszer), és a jelentés kimondja, mi igazolt és mi nem.

MIT AD (a Faber és a munkasor is importálhatja): `nudge()`, `itel()`, `hurok()`, `figyelo()`, `lezar()`,
`ugy_zaras()`, `nyombol()`, `jelentes_sor()`; a kész-kapu maga a `bizonyiteknaplo.kesz_kapu`.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import bizonyiteknaplo as bn

logger = logging.getLogger("megallasi_kapu")

MODOK = ("ki", "arnyek", "be")
#: a Hermes `build_verify_on_stop_nudge` max_attempts-e
MAX_NUDGE = 2
#: a visszatolás utáni kör plafonja (a hurok körei; a Hermes ugyanazon a körhurkon folytatja)
UTOKOR_KOR = 4
#: ennyi idő kell legalább egy visszatoló körhöz (a futás időkeretéből)
MIN_IDO_S = 60.0
_MAX_CHANGED_PATHS_IN_NUDGE = 8
_MAX_STATUS_SUMMARY_CHARS = 1200
_MAX_UNATTRIBUTED_COMMAND_CHARS = 200

#: a gépileg létrejött termék eszközei (dokumentum, diasor, levéltervezet, tweet-tervezet)
TERMEK_ESZKOZOK = frozenset({"studio_dokumentum", "studio_diasor", "gmail_tervezet", "tweet_tervezet",
                             "dokumentum_keszit"})

# ── a Hermes eredeti szövegei (agent/verification_stop.py), szó szerint — a Bridge a magyar fordítást küldi ──────────
EREDETI_NUDGE = (
    "[System: You edited code in this turn, but the workspace does not have "
    "fresh passing verification evidence yet.\n\n"
    "Verification status: {status}\n\n"
    "Changed paths:\n{paths}\n\n"
    "{command_instruction}{run_warning} If verification is not possible, "
    "explain the concrete blocker instead of claiming the work is fully verified."
    "{addendum}]"
)
EREDETI_PARANCS = ("Run the relevant verification command now ({commands}), read any failure, repair the code, "
                   "and summarize what passed.")
EREDETI_ADHOC = ("No canonical test/lint/build command was detected. Create a focused temporary verification script "
                 "under `{temp_dir}` using an OS-safe `tempfile` path with a `hermes-verify-` filename prefix, run it "
                 "against the changed behavior, clean it up when possible, and summarize it explicitly as ad-hoc "
                 "verification rather than suite green.")
EREDETI_NEM_SZAMITOTT = (" Your last check run (`{command}`) did not count: the shell could not tell the "
                         "check's own exit status apart from the commands around it. Run the check directly; "
                         "if you pipe it, keep the check as the first command in the pipeline. The terminal "
                         "already truncates long output and spills the rest to a file.")

# ── a Bridge szövegei (a fenti magyarul, ugyanazzal a jelentéssel; a nem-kód munkára a megfelelő utasítással) ───────
NUDGE_KOD_FEJ = ("[Rendszer: Ebben a körben kódot szerkesztettél, de a munkaterületnek még nincs friss, átment "
                 "ellenőrzése.")
NUDGE_FEJ = ("[Rendszer: Késznek mondtad a munkát, de még nincs friss, gépileg igazolt bizonyíték arra, hogy "
             "elkészült.")
NUDGE_LAB = (" Ha az igazolás nem lehetséges, mondd ki a konkrét akadályt, ahelyett hogy teljesen igazoltnak mondanád "
             "a munkát.")
U_PARANCS = ("Futtasd most a megfelelő ellenőrző parancsot ({commands}), olvasd el a hibát, javítsd a kódot, és "
             "foglald össze, mi ment át.")
U_ADHOC = ("Kanonikus teszt/lint/build parancs nincs. Írj egy célzott, ideiglenes ellenőrző szkriptet a `{temp_dir}` "
           "alá (`tempfile`-lal, `hermes-verify-` névelőtaggal), futtasd a megváltozott viselkedésen, utána töröld, "
           "és KIFEJEZETTEN eseti ellenőrzésként foglald össze, ne „minden zöldként”.")
U_TERMEK = ("A munka kért eredménye a TERMÉK, és az még nem készült el. Készítsd el most az eszközzel (dokumentum: "
            "`studio_dokumentum`, diasor: `studio_diasor`, levél: `gmail_tervezet`), és csak utána add a végső "
            "választ.")
U_FORRAS = ("Nyisd meg és olvasd el eszközzel a döntő forrást (`web_fetch`, `web_scrape`, a hivatalos forrás saját "
            "oldala), és a válaszban csak azt mondd igazoltnak, amit ott láttál, a forrás pontos azonosítójával (link, "
            "szám, dátum). Ami nem igazolt, azt IGAZOLT HIÁNYKÉNT írd: hol kerestél, mit néztél meg — KIFEJEZETTEN "
            "részleges igazolásként, ne „minden zöldként”.")
U_UGY = ("Ellenőrizd eszközzel, hogy a Kommandant kért lépése TÉNYLEG megtörtént (nézd meg magát az eredményt: a "
         "fájlt, az oldalt, a sort, az üzenetet), és foglald össze, mi igazolt (pontos azonosítóval) és mi nem. Ami "
         "hiányzik, azt tedd meg most az eszközeiddel — ne a Kommandantot kérd meg rá.")
U_AZONOSITO = ("Az eszközökkel dolgoztál, de a válaszodban nincs a forrás pontos azonosítója (a MUNKA-MÉRCE szerint). "
               "Minden szám és állítás mellé írd oda a forrást (link, szám, dátum) és a minősítését; ami nem igazolt, "
               "azt igazolt hiányként írd (hol kerestél). Új kutatás csak ott kell, ahol a forrás hiányzik.")
U_SZANDEK = ("[Rendszer: A válaszod szándék („…indítom / lekérem / megnézem…”) vagy engedélykérés, nem eredmény — a "
             "munka nincs kész. Hajtsd végre MOST az eszközeiddel, amit bejelentettél, és a végleges, kész eredményt "
             "írd meg. Ha egy lépés nem lehetséges, mondd ki a konkrét akadályt igazolt hiányként (mit néztél meg). "
             "Engedélyt ne kérj, és ne kérd meg a Kommandantot, hogy ő csinálja.]")
#: a forrás-azonosító jele a válaszban (a feladat_ugynok.FORRAS_JEL mintája: link, domain, „forrás:”)
FORRAS_JEL = re.compile(r"https?://|\b[\w-]+\.(?:hu|com|org|net|eu|gov|int|ro|sk|at|de|io|info)\b|forr[áa]s\s*:",
                        re.I)
U_NEM_SZAMITOTT = (" A legutóbbi ellenőrzésed (`{command}`) nem számított: a héj nem tudta elválasztani az ellenőrzés "
                   "saját kilépési kódját a körülötte futó parancsokétól. Futtasd közvetlenül; ha csövezed, az "
                   "ellenőrzés legyen a cső ELSŐ parancsa.")


def mod() -> str:
    m = (os.environ.get("MEGALLASI_KAPU") or "arnyek").strip().lower()
    if m in ("0", "off", "nem", "false"):
        return "ki"
    if m in ("1", "on", "igen", "true", "eles"):
        return "be"
    return m if m in MODOK else "arnyek"


def _elide(s: str, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: n // 2] + " … " + s[-(n - n // 2):]


# ══ 1. A VISSZATOLÓ ÜZENET (a Hermes build_verify_on_stop_nudge-a) ══════════════════════════════════════════════════

_NON_CODE_EXT = frozenset({".md", ".markdown", ".mdx", ".rst", ".txt", ".text", ".adoc", ".asciidoc", ".org", ".log",
                           ".csv", ".tsv"})
_NON_CODE_NAMES = frozenset({"license", "licence", "notice", "authors", "contributors", "changelog", "codeowners"})


def _is_non_code_path(raw: str) -> bool:
    """Dokumentáció/próza, nincs mit ellenőrizni (a Hermes `_is_non_code_path`-ja, szó szerint)."""
    try:
        p = Path(str(raw))
    except Exception:  # noqa: BLE001
        return False
    suffix = p.suffix.lower()
    return suffix in _NON_CODE_EXT or (not suffix and p.name.lower() in _NON_CODE_NAMES)


def _format_changed_paths(paths: list[str]) -> str:
    lines = [f"- `{path}`" for path in paths[:_MAX_CHANGED_PATHS_IN_NUDGE]]
    if len(paths) > _MAX_CHANGED_PATHS_IN_NUDGE:
        lines.append(f"- … és még {len(paths) - _MAX_CHANGED_PATHS_IN_NUDGE}")
    return "\n".join(lines)


def _status_detail(a: dict) -> str:
    """A Hermes `_status_detail`-je: állapot + a legutóbbi parancs + a kimenete (vágva)."""
    parts = [bn.szoveg(a) or str(a.get("status") or "igazolatlan")]
    ev = a.get("evidence") if isinstance(a.get("evidence"), dict) else None
    if ev:
        if ev.get("kanonikus") or ev.get("parancs"):
            parts.append(f"legutóbbi: `{_elide(ev.get('kanonikus') or ev.get('parancs'), 200)}`")
        ki = str(ev.get("kimenet") or "").strip()
        if ki and ev.get("allapot") == bn.BUKOTT:
            parts.append(f"a kimenete:\n{_elide(ki, _MAX_STATUS_SUMMARY_CHARS)}")
    return "\n".join(parts)


def nudge(munka: str, *, kiserlet: int = 0, max_kiserlet: int = MAX_NUDGE, allapot: dict | None = None,
          valtozott_utak: Iterable[str] | None = None, ellenorzo_parancsok: Iterable[str] | None = None,
          fajta: str = "forras") -> str | None:
    """A visszatoló üzenet, ha a munkának nincs friss, átment bizonyítéka; különben None. `fajta`: forras (kutatás) |
    termek (a termék a kért eredmény) | ugy (a Coordinator zárása) | kod (kódszerkesztés: a Hermes eredeti esete)."""
    utak = None
    if valtozott_utak is not None:
        # csak prózát érintő kör (markdown, skill, README, LICENSE…): nincs mit ellenőrizni (a Hermes szabálya)
        utak = sorted({str(p) for p in valtozott_utak if p and not _is_non_code_path(p)})
        if not utak:
            return None
    if kiserlet >= max_kiserlet:
        return None
    a = allapot if allapot is not None else bn.allapot(munka)
    if a.get("status") in ("passed", "disabled"):
        return None
    nsz = bn.nem_szamitott(munka, ota=(a.get("evidence") or {}).get("ido"))
    figy = U_NEM_SZAMITOTT.format(command=_elide(nsz, _MAX_UNATTRIBUTED_COMMAND_CHARS)) if nsz else ""
    parancsok = [str(c).strip() for c in (ellenorzo_parancsok or []) if str(c).strip()]
    if fajta == "kod" or utak:
        if parancsok:
            utasitas = U_PARANCS.format(commands=", ".join(f"`{c}`" for c in parancsok[:3])
                                        + (", …" if len(parancsok) > 3 else ""))
        else:
            utasitas = U_ADHOC.format(temp_dir=os.path.realpath(tempfile.gettempdir()))
        fej = NUDGE_KOD_FEJ
    else:
        utasitas = {"termek": U_TERMEK, "ugy": U_UGY, "azonosito": U_AZONOSITO}.get(fajta, U_FORRAS)
        fej = NUDGE_FEJ
    valt = f"\n\nVáltozott:\n{_format_changed_paths(utak)}" if utak else ""
    return f"{fej}\n\nIgazolási állapot: {_status_detail(a)}{valt}\n\n{utasitas}{figy}{NUDGE_LAB}]"


# ══ 2. A FUTÁS PUFFERE ÉS A VÉGREHAJTÓ FIGYELŐJE ═══════════════════════════════════════════════════════════════════

_PUFFEREK: dict[str, bn.MemNaplo] = {}
_PUFFER_NUDGE: dict[str, int] = {}
_PUFFER_ZAR = threading.Lock()
_MAX_PUFFER = 500


def puffer(munka: str) -> bn.MemNaplo:
    with _PUFFER_ZAR:
        p = _PUFFEREK.get(str(munka))
        if p is None:
            p = _PUFFEREK[str(munka)] = bn.MemNaplo()
            while len(_PUFFEREK) > _MAX_PUFFER:          # elhagyott futás (lezár nélkül): a legrégebbi megy
                _PUFFEREK.pop(next(iter(_PUFFEREK)))
        return p


def _hivatkozas(eredmeny) -> str:
    """A termék hivatkozása az eszköz eredményéből (link, url, draft_id, file_id), vagy az első URL a szövegben."""
    d = eredmeny
    if isinstance(eredmeny, str):
        try:
            d = json.loads(eredmeny)
        except (TypeError, ValueError):
            d = None
    if isinstance(d, dict):
        for k in ("link", "url", "edit_url", "web_link", "draft_id", "file_id", "id"):
            if d.get(k):
                return str(d[k])
    m = re.search(r"https?://\S+", str(eredmeny or ""))
    return m.group(0) if m else ""


def _rogzit_hivas(munka: str, nev: str, args, eredmeny, *, termek_teljes: bool) -> None:
    p = puffer(munka)
    try:
        b = bn.eszkoz_bizonyitek(munka, nev, eredmeny, args if isinstance(args, dict) else {})
        if b is None:
            return
        p.rogzit(b)
        if nev in TERMEK_ESZKOZOK and b.allapot == bn.ATMENT:
            hiv = _hivatkozas(eredmeny) or "létrejött"     # a hibátlan termék-eszköz maga a gépi tanú
            if hiv:
                p.rogzit(bn._bizonyitek(munka, bn.TERMEK, bn.TELJES if termek_teljes else bn.RESZLEGES, bn.ATMENT,
                                        nev, f"{nev}:{hiv[:200]}", kimenet=hiv))
    except Exception as e:  # noqa: BLE001 — a figyelő soha nem állítja meg az eszközt
        logger.debug("megallasi_kapu: a hívás nem rögzíthető: %s", e)


def figyelo(vegrehajto: Callable, munka: str, *, termek_teljes: bool = False) -> Callable:
    """A végrehajtó (`async (nev, args, modell) -> str`) csomagolva: minden eszköz-kimenet a futás pufferébe kerül.
    Az eredményt NEM változtatja. Kikapcsolt kapunál maga a végrehajtó."""
    if mod() == "ki" or not bn.bekapcsolva() or getattr(vegrehajto, "_bizonyitek_munka", None):
        return vegrehajto

    async def _vh(nev, args, *a, **kw):
        eredmeny = await vegrehajto(nev, args, *a, **kw)
        _rogzit_hivas(munka, str(nev or "?"), args, eredmeny, termek_teljes=termek_teljes)
        return eredmeny
    _vh._bizonyitek_munka = munka
    _vh._termek_teljes = termek_teljes
    return _vh


def _allapot(munka: str) -> dict:
    """A tár és a futás pufferének bizonyítékai együtt."""
    try:
        ev, szerk, utak = bn.naplo().esemenyek(munka)
    except Exception as e:  # noqa: BLE001
        logger.debug("megallasi_kapu: a tár nem olvasható: %s", e)
        ev, szerk, utak = [], None, []
    p = _PUFFEREK.get(str(munka))
    if p is not None:
        pev, pszerk, putak = p.esemenyek(munka)
        ev, szerk = ev + pev, max([x for x in (szerk, pszerk) if x is not None], default=None)
        utak = list(utak) + list(putak)
    return bn.allapot_szamol(ev, szerk, munka=munka, utak=utak)


def _termek_megvan(a: dict, munka: str) -> bool:
    p = _PUFFEREK.get(str(munka))
    ev = p.mind() if p is not None else []
    try:
        ev = ev + bn.naplo().esemenyek(munka)[0]
    except Exception:  # noqa: BLE001
        pass
    return any(b.fajta == bn.TERMEK and b.allapot == bn.ATMENT for b in ev)


# ══ 2/B. A SZÁNDÉK-MONDAT (12-02) ═══════════════════════════════════════════════════════════════════════════════════

#: ennél hosszabb szöveg már eredmény (a végén egy ígéret nem teszi bejelentéssé)
SZANDEK_MAX_KAR = 3000
#: a szöveg végének ennyi karaktere számít (a bejelentés a válasz végén áll)
SZANDEK_ABLAK = 400
#: most-idejű, egyes szám első személyű cselekvés vagy engedélykérés (a 12-01-es szintézis-őr listája, bővítve:
#: #623 „leellenőrzök”, „megkeresem”, „folytassam”)
SZANDEK_IGE = re.compile(
    r"(?:indítom|elindítom|lekérem|lekérek|lekérdezem|lekérdezek|megnézem|megnézek|lefuttatom|futtatom|keresem|"
    r"keresek|kérem le|nézem meg|ellenőrzöm|ellenőrzök|leellenőrzöm|leellenőrzök|megvizsgálom|utánanézek|"
    r"letöltöm|megnyitom|átnézem|kigyűjtöm|összegyűjtöm|megpróbálom|folytatom|folytathatom|folytassam|"
    r"engedd meg|engedélyt|jelezd,? hogy|jó így,? ha|most\s+(?:lekér|keres|megnéz|indít|futtat|"
    r"ellenőr|letölt|megnyit))", re.I)
#: ütemezett ígéret (egy ügynök jelentése: „holnap 7-kor újra megnézem”) — az nem félbehagyott munka
_UTEMEZETT = re.compile(r"holnap|legközelebb|következő futás|jövő hé|\b\d{1,2}[:.]\d{2}\b|\d{1,2}\s*(?:-kor|órakor)|"
                        r"hétfő|kedden|szerdán|csütörtök|pénteken|szombaton|vasárnap", re.I)
#: a Bridge kimondott lábjegyzetei (költség-sor, szolgáltató-jegyzet) a szöveg végén — a döntéshez nem számítanak
_LABJEGYZET = re.compile(r"(?:\n\s*---\s*)?(?:\n\s*_\[[^\n]*\]_\s*)+$")


def csak_szandek(szoveg: str) -> bool:
    """A szöveg csak bejelentés („most lekérem…”, „folytathatom?”), nem eredmény: rövid (`SZANDEK_MAX_KAR` alatt), és
    a vége (`SZANDEK_ABLAK`) olyan mondatot tartalmaz, amelyben most-idejű cselekvés vagy engedélykérés áll, ütemezés
    nélkül. Determinisztikus, sosem dob."""
    try:
        t = _LABJEGYZET.sub("", str(szoveg or "").strip()).strip()
        if not t or len(t) > SZANDEK_MAX_KAR:
            return False
        for mondat in re.split(r"(?<=[.!?…])\s+|\n+", t[-SZANDEK_ABLAK:]):
            if SZANDEK_IGE.search(mondat) and not _UTEMEZETT.search(mondat):
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


# ══ 3. AZ ÍTÉLET (a Hermes apply_stop_gates-e) ═════════════════════════════════════════════════════════════════════

@dataclass
class Itelet:
    """`tovabb`: a modell visszatoló üzenetet kap (be-módban), és a kör folytatódik; a `jelolt` a keret elfogyásakor
    megy (a Hermes StopGateVerdict-je)."""
    tovabb: bool
    nudge: str | None
    jelolt: str
    allapot: dict = field(default_factory=dict)
    arnyek: bool = False


def alap_kesz_allitas(szoveg: str) -> bool:
    """A „kész” állítás: van végső szöveg (a feladat-ügynök minden végső válasza jelentés)."""
    return bool(str(szoveg or "").strip())


def itel(munka: str, szoveg: str, *, kiserlet: int, kesz_allitas: Callable[[str], bool] | None = None,
         termek_kell: bool = False, forras_kell: bool = False, fajta: str | None = None, valtozott_utak=None,
         ellenorzo_parancsok=None) -> Itelet:
    """A kapu ítélete egy megállásra. `termek_kell`: a kért eredmény a termék; `forras_kell` (a MUNKA-MÉRCE): a
    válaszban a forrás pontos azonosítója kell. Sosem dob (hibánál: tovább nincs, a válasz megy)."""
    try:
        if mod() == "ki" or not bn.bekapcsolva() or not (kesz_allitas or alap_kesz_allitas)(szoveg):
            return Itelet(False, None, szoveg)
        if csak_szandek(szoveg):
            # 12-02: a bejelentés nem eredmény — a bizonyíték-állapottól függetlenül visszatol (legfeljebb MAX_NUDGE-szor)
            if kiserlet >= MAX_NUDGE:
                return Itelet(False, None, szoveg)
            a = {"status": "unverified", "minosites": "szándék, nem eredmény"}
            if mod() != "be":
                logger.info("megallasi_kapu (árnyék): %s — szándék-mondat, visszatolná", munka)
                return Itelet(False, U_SZANDEK, szoveg, a, arnyek=True)
            logger.info("megallasi_kapu: %s — szándék-mondat, nem eredmény: visszatolva", munka)
            return Itelet(True, U_SZANDEK, szoveg, a)
        a = _allapot(munka)
        if termek_kell and not _termek_megvan(a, munka):
            a = {**a, "status": "unverified" if a.get("status") == "passed" else a.get("status"),
                 "minosites": bn.MINOSITES["igazolatlan"] if a.get("status") == "passed" else a.get("minosites")}
        elvart = fajta or ("termek" if termek_kell else "forras")
        if forras_kell and a.get("status") == "passed" and not FORRAS_JEL.search(str(szoveg or "")):
            a = {**a, "status": "unverified", "minosites": "részben igazolt",
                 "evidence": {**(a.get("evidence") or {}), "kimenet": ""}}
            elvart = "azonosito"
        n = nudge(munka, kiserlet=kiserlet, allapot=a, valtozott_utak=valtozott_utak,
                  ellenorzo_parancsok=ellenorzo_parancsok, fajta=elvart)
        if n is None:
            return Itelet(False, None, szoveg, a)
        if mod() != "be":
            logger.info("megallasi_kapu (árnyék): %s — visszatolná (%s)", munka, a.get("minosites"))
            return Itelet(False, n, szoveg, a, arnyek=True)
        return Itelet(True, n, szoveg, a)
    except Exception as e:  # noqa: BLE001
        logger.warning("megallasi_kapu: az ítélet hibával (a válasz megy): %s", e)
        return Itelet(False, None, szoveg)


# ══ 4. A HUROK KÖRÜL (feladat-ügynök, Nachtschicht) ════════════════════════════════════════════════════════════════

async def hurok(hurok_fv: Callable, messages: list, tools: list, *, munka: str, max_kor: int, vegrehajto: Callable,
                kesz_allitas: Callable[[str], bool] | None = None, termek_kell: bool = False,
                forras_kell: bool = False, utokor_kor: int = UTOKOR_KOR, hatarido: float | None = None,
                **kw) -> tuple[str, str]:
    """`hurok_fv` (a `nachtschicht._hurok`) a kapuval: ha a modell igazolás nélkül mondja késznek, a válasza
    közbenső üzenet lesz, és a visszatoló üzenettel még egy (legfeljebb `MAX_NUDGE`) kör fut ugyanazon a
    beszélgetésen. Ha a visszatoló kör keretet, időt vagy kaput bukik, a JELÖLT válasz megy. `hatarido`: monoton
    időpont (time.monotonic), ameddig a futás mehet. Kikapcsolt kapunál maga a hurok."""
    vh = figyelo(vegrehajto, munka, termek_teljes=termek_kell)
    szoveg, modell = await hurok_fv(messages, tools, max_kor=max_kor, vegrehajto=vh, **kw)
    if mod() == "ki" or not bn.bekapcsolva():
        return szoveg, modell
    jelolt = (szoveg, modell)
    for kiserlet in range(MAX_NUDGE):
        it = itel(munka, szoveg, kiserlet=kiserlet, kesz_allitas=kesz_allitas, termek_kell=termek_kell,
                  forras_kell=forras_kell)
        if it.arnyek:
            _PUFFER_NUDGE[str(munka)] = -1          # árnyék: a lezárás jelzi, hogy visszatolt volna
        if not it.tovabb:
            break
        maradt = (hatarido - time.monotonic()) if hatarido is not None else None
        if maradt is not None and maradt < MIN_IDO_S:
            logger.info("megallasi_kapu: %s — kevés az idő a visszatoló körhöz, a jelölt válasz megy", munka)
            break
        _PUFFER_NUDGE[str(munka)] = kiserlet + 1
        messages.append({"role": "assistant", "content": szoveg})
        messages.append({"role": "user", "content": it.nudge})
        logger.info("megallasi_kapu: %s — visszatolva (%d. kísérlet; %s)", munka, kiserlet + 1,
                    it.allapot.get("minosites"))
        try:
            coro = hurok_fv(messages, tools, max_kor=max(1, int(utokor_kor)), vegrehajto=vh, **kw)
            uj, uj_modell = await (asyncio.wait_for(coro, timeout=maradt - 5) if maradt is not None else coro)
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001 — keret, idő, kapu: a jelölt válasz megy (budget-fallback)
            logger.info("megallasi_kapu: %s — a visszatoló kör nem fejeződött be (%s); a jelölt válasz megy", munka,
                        type(e).__name__)
            return jelolt
        if not str(uj or "").strip():
            return jelolt
        szoveg, modell = uj, uj_modell or modell
        jelolt = (szoveg, modell)
    return szoveg, modell


def lezar(munka: str) -> dict:
    """A futás vége: a puffer a tárba (Postgresnél háttérszálon), és a futás naplójának összegzése → {mod, status,
    minosites, hatokor, sor, igazolt, bukott, nudge}. Kikapcsolt kapunál üres. Sosem dob."""
    try:
        if mod() == "ki" or not bn.bekapcsolva():
            return {}
        a = _allapot(munka)
        with _PUFFER_ZAR:
            p = _PUFFEREK.pop(str(munka), None)
        n = _PUFFER_NUDGE.pop(str(munka), 0)
        if p is not None:
            bn.ment(p, hatterben=True)
        return {"mod": mod(), "status": a.get("status"), "minosites": a.get("minosites"), "hatokor": a.get("hatokor"),
                "sor": bn.szoveg(a), "igazolt": len(a.get("igazolt") or []), "bukott": len(a.get("bukott") or []),
                "nudge": max(n, 0), "visszatolt_volna": n < 0}
    except Exception as e:  # noqa: BLE001
        logger.warning("megallasi_kapu: a lezárás hibával: %s", e)
        return {}


def jelentes_sor(b: dict | None) -> str:
    """A jelentés egy sora (HTML), csak be-módban: mi igazolt és mi nem. Különben üres."""
    if not b or b.get("mod") != "be" or not b.get("sor"):
        return ""
    return f"<i>🔎 {html.escape(str(b['sor']))}</i>"


# ══ 5. A COORDINATOR ZÁRÁSA ════════════════════════════════════════════════════════════════════════════════════════

#: a résztvevő állapota (coordinator.KESZ / HIBA) → bizonyíték
_KESZ, _HIBA = "kesz", "hibas"


def _resztvevo_bizonyitek(munka: str, p: dict) -> "bn.Bizonyitek | None":
    allapot = p.get("allapot")
    if allapot not in (_KESZ, _HIBA) or p.get("fajta") == "coordinator":
        return None     # a saját végrehajtó kör szövege nem bizonyíték (az eszközei a `nyombol`-on jönnek)
    ref = p.get("ref") or {}
    kulcs = f"{p.get('fajta')}:" + ",".join(f"{k}={ref[k]}" for k in sorted(ref) if ref.get(k) is not None)
    # a Faber „élesítve”: a saját zöld tesztje után élesített — a munka teljes ellenőrzése; a többi részleges
    teljes = p.get("fajta") == "faber" and p.get("faber_allapot") == "elesitve"
    kesz = allapot == _KESZ
    return bn._bizonyitek(munka, bn.RESZTVEVO, bn.TELJES if teljes else bn.RESZLEGES, bn.ATMENT if kesz else bn.BUKOTT,
                          kulcs, kulcs, exit_code=0 if kesz else 1, kimenet=str(p.get("eredmeny") or "")[:2000],
                          ido=float(p.get("vege") or time.time()))


def nyombol(munka: str, ny) -> int:
    """Egy lezárt kör nyomának (nyom.Nyom) eszközei bizonyítékként (név szerint: volt-e hibátlan hívás). → darab."""
    try:
        if mod() == "ki" or not bn.bekapcsolva() or ny is None:
            return 0
        eszk = list(getattr(ny, "eszkozok", None) or [])
        hibak = list(getattr(ny, "eszkoz_hibak", None) or [])
        bs = []
        for nev in dict.fromkeys(eszk):
            if nev in bn.NEM_BIZONYITO_ESZKOZOK:
                continue
            jo = eszk.count(nev) - hibak.count(nev)
            bs.append(bn._bizonyitek(munka, bn.ESZKOZ, bn.RESZLEGES, bn.ATMENT if jo > 0 else bn.BUKOTT, nev, nev,
                                     exit_code=0 if jo > 0 else 1,
                                     kimenet=f"{eszk.count(nev)} hívás, {hibak.count(nev)} hibás"))
        return bn.naplo().rogzit_sok(bs) if bs else 0
    except Exception as e:  # noqa: BLE001
        logger.warning("megallasi_kapu: a nyom nem került a naplóba: %s", e)
        return 0


def ugy_zaras(f, *, max_proba: int = 2) -> tuple[str | None, str]:
    """A Coordinator „kész”-e (összevetés: lezar + teljesult) előtt. → (visszatoló utasítás | None, címke a
    zárójelentéshez). Be-módban, ha nincs igazolás és van még próba: az utasítás a végrehajtó körnek megy (a zárás
    elmarad); különben a zárás megy, és be-módban a címke kimondja, mi igazolt. Sosem dob."""
    try:
        if mod() == "ki" or not bn.bekapcsolva():
            return None, ""
        munka = f"ugy:{f.id}"
        bs = [b for b in (_resztvevo_bizonyitek(munka, p) for p in getattr(f, "resztvevok", None) or []) if b]
        if bs:
            bn.naplo().rogzit_sok(bs)
        a = bn.allapot(munka)
        cimke = f"Igazolás: {bn.szoveg(a)}." if mod() == "be" else ""
        if a.get("status") == "passed":
            return None, cimke
        tar = bn.naplo()
        n = tar.nudge(munka)
        probak = int((getattr(f, "ugy", None) or {}).get("probak") or 0)
        uzenet = nudge(munka, kiserlet=n, allapot=a, fajta="ugy")
        if uzenet is None or probak >= max_proba:
            return None, cimke
        if mod() != "be":
            logger.info("megallasi_kapu (árnyék): az ügy (%s) zárását visszatolná — %s", munka, a.get("minosites"))
            return None, ""
        tar.nudge(munka, novel=True)
        logger.info("megallasi_kapu: az ügy (%s) zárása visszatolva (%d.) — %s", munka, n + 1, a.get("minosites"))
        return uzenet, ""
    except Exception as e:  # noqa: BLE001 — a kapu hibája nem állíthatja meg a zárást
        logger.warning("megallasi_kapu: az ügy zárásának kapuja hibával (a zárás megy): %s", e)
        return None, ""
