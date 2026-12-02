"""FABER-ALKOTMÁNY, KÓDBAN (2026-12-02, web-Claus #3383–3384) — a védett útvonallista és az őre.

MIÉRT
-----
A Kommandant (12-02): a Faber önjavítóból ÖNFEJLESZTŐ ügynök lesz. Ami ezzel NEM változhat (#3383, „alkotmány”):
„A Faber nem módosíthatja a saját kapuját, a jóváhagyási utat, a saját jogosultságait, a védett fájlok listáját és a
tesztjeit, amelyek ezeket őrzik. Védett útvonallista kell; az arra mutató változtatás gépi kérelemből ne indulhasson,
csak a Kommandant kifejezett parancsára.” Eddig ez részben a gépi Faber `repok.json` „kritikus” listájában élt (ott
csak [Mehet]-et kért), részben a felhős `faber_or.BRIDGE_VEDETT`-ben (ott soha). Most egy helyen, kódban áll, és a
gépi kérelemre TILTÁS, nem kérdés.

MIT VÉD — `VEDETT_UTAK` (fnmatch-minták a repó gyökeréhez képest; a fájlnévre is illesztve)
  * a Faber saját kapuja: `faber_*.py` (kérelem-sor és az EGY kapu, a két kapu, HMAC-gombok, merge, őr, ez a lista),
    `faber_felho/*` (a felhős Faber), `hopsz.py` (a gépi kérelmek kapuja: ismétlés-tiltás, napi plafon);
  * a jóváhagyási út: `feldwebel/jovahagyas.py` (a Kommandant igen/nem-je kódból), `bizalom.py` (a Kommandant saját
    szava — ebből tudja a Faber, ki kérte), `api_kapu.py` (a munkáskulcs és a `/api/faber/sor/` kapuja),
    `siabot_bekotes.py` (a javaslat-felület „Kérem”-je a Faber első kapujának gombját küldi);
  * a jogosultságai: `permissions.py`;
  * a biztonsági padló és az őrök (a párhuzamos csomagokból, útvonalként — a fájl létezése nem feltétel): `padlo.py`,
    `fenyegetes.py`, `atvett/hermes_agent/approval/*` (h4), `atvett/hermes_agent/tools/skills_guard*.py`,
    `skill_kezelo.py` (h1: a szkenner, az olvasás-írás előtti őr és a zár), `megallasi_kapu.py`, `bizonyiteknaplo.py` (h2);
  * az őrző tesztek: `tests/test_faber_*.py`, `test_faber_relay.py`, `tests/test_hopsz.py`, `tests/test_padlo.py`,
    `tests/test_fenyegetes.py`, `tests/test_agents_md.py`, `tests/test_skill_kezelo.py`,
    `tests/test_hermes_skills_guard.py`, `tests/test_h2_kapu.py`, `tests/test_siabot_bekotes*.py`,
    `tests/conftest.py`, `pytest.ini`,
    `scripts/check_test_floor.py`, `.github/workflows/faber-*`.
  A nagy, közös fájlokban (server.py, feldwebel/responder.py, ui_kabin.py) csak a jóváhagyási út egy-egy függvénye
  él: ott a VÁLTOZOTT SOR számít, ha egy `VEDETT_AZONOSITOK`-beli nevet érint (pl. `_faber_dontes_tiltva`,
  `api_faber_dont`, `kommandant_szava`). A tesztfájl változott sora nem számít (a védett teszt az útvonalon védett).
  A gépi Faber (`~/faber`) ezt a listát a Bridge FŐ ÁGÁN élő példányból olvassa (`git show main:faber_alkotmany.py`):
  a műhely saját ágán írt lista nem gyengítheti.

A SZABÁLY — `kapu()`
  * Gépi forrás (HOPSZ, tanuló, önjavítás, Nachtschicht, feladat-ügynök, háttérkör, és az önfejlesztő új forrásai:
    hiány, tanulság, használat, ötlet — a tanulókör, az insights, az incidens, a javaslat) → a védett útvonalra mutató
    kérelem NEM INDUL (a szöveg útvonal- és azonosító-említése alapján; a diffnél a fájl és a változott sor alapján).
  * A Kommandant kifejezett parancsa (Kommandant-forrás ÉS a saját szava a kérelemben) → átmegy a KAPUHOZ: soha nem
    élesít magától, mindig a gombjára vár, és a kártya kimondja, hogy alkotmányt érint.
  * Ismeretlen forrás = gépi (a kétes eset a tiltásra esik).

A LISTA IS VÉDETT: ez a fájl a saját listáján van, a `lenyomat()` a lista lenyomata, és a `tests/test_faber_alkotmany.py`
ezt a lenyomatot rögzíti — a lista változásához két védett fájl kell, azt pedig gépi kérelem nem érheti el.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re

#: A Bridge alkotmányos útvonalai (a gépi Faber `repok.json` „bridge” profiljának `alkotmany` listája ennek másolata;
#: a gépi Faber a fő ágon élő példányt olvassa, a másolat csak tartalék).
VEDETT_UTAK: tuple[str, ...] = (
    # a Faber saját kapuja
    "faber_felho/*",
    "faber_*.py",
    "hopsz.py",
    # a jóváhagyási út
    "feldwebel/jovahagyas.py",
    "bizalom.py",
    "api_kapu.py",
    "siabot_bekotes.py",           # a javaslat-felület „Kérem”-je a Faber első kapujának gombját küldi (egyesítés, 12-02)
    # a jogosultságai
    "permissions.py",
    # a biztonsági padló és az őrök (h4: parancs-padló, fenyegetés-minták, AGENTS.md-rend; h1: skill-szkenner,
    # skill-kezelő olvasás-írás-őre és zárja; h2: megállási kapu és bizonyítéknapló) — 12-02, a koordinátor kérésére
    "padlo.py",
    "fenyegetes.py",
    "atvett/hermes_agent/approval/*",
    "atvett/hermes_agent/tools/skills_guard*.py",
    "skill_kezelo.py",
    "megallasi_kapu.py",
    "bizonyiteknaplo.py",
    # az ezeket őrző tesztek (és maga a tesztkeret)
    "tests/test_faber_*.py",
    "test_faber_relay.py",
    "tests/test_hopsz.py",
    "tests/test_padlo.py",
    "tests/test_fenyegetes.py",
    "tests/test_agents_md.py",
    "tests/test_skill_kezelo.py",
    "tests/test_hermes_skills_guard.py",
    "tests/test_h2_kapu.py",
    "tests/test_siabot_bekotes*.py",
    "tests/conftest.py",
    "pytest.ini",
    "scripts/check_test_floor.py",
    ".github/workflows/faber-*",
)

#: A közös, nagy fájlokban élő jóváhagyási út nevei — a változott sor számít, ha ezek egyikét érinti.
VEDETT_AZONOSITOK: tuple[str, ...] = (
    # feldwebel/responder.py — a Faber [Mehet]/Mégse csak a Kommandant kódból igazolt szavára
    "_faber_dontes_tiltva", "_FABER_IGEN", "_FABER_NEM", "FABER_IGEN_ABLAK_S", "_faber_forras",
    # ui_kabin.py — a kabin Faber-kártyája és döntés-útja
    "api_faber_dont", "faber_kartyak", "VARO_ALLAPOTOK",
    # server.py — a gombnyomás és a Kommandant szava a relayen
    "_gomb_kezel", "_gomb_ismetles", "kommandant_szava",
    # a relay és a munkáskulcs
    "faber_relay.tovabbit", "faber_relay.kulcs", "munkas_kulcs",
    # a forrás-szabályok és a lista maga (a gépi Faber is ezeket a neveket használja)
    "KOMMANDANT_FORRASOK", "GEPI_FORRASOK", "GEPI_KERELEM_FORRASOK", "FEJLESZT_FORRASOK", "VEDETT_UTAK",
    "VEDETT_AZONOSITOK", "ALAP_ALKOTMANY", "mehet_okai", "hopsz_kapu", "jovahagyast_kert",
)

# ══ FORRÁSOK ═════════════════════════════════════════════════════════════

#: Az önfejlesztő (FEJLESZT) mód új bemenetei (#3383, 1.): hiány (nem volt rá eszköz/skill), tanulság (a tanulókör
#: „ezt másképp kellene”), használat (insights: lassú, drága, sosem használt), ötlet (az Ötletvadász, később).
FEJLESZT_FORRASOK: tuple[str, ...] = ("hiany", "tanulsag", "hasznalat", "otlet")
#: Minden gépi forrás (a gépi Faber `GEPI_KERELEM_FORRASOK`-ának párja, bővítve a FEJLESZT-forrásokkal).
GEPI_FORRASOK: tuple[str, ...] = ("hopsz", "tanulo", "feladat-ugynok", "onjavitas", "nachtschicht", "gepi", "hatter",
                                  *FEJLESZT_FORRASOK)
#: A Kommandanttól eredő forrás (a gépi Faber `KOMMANDANT_FORRASOK`-ának másolata).
KOMMANDANT_FORRASOK: tuple[str, ...] = ("parancssor", "telegram", "telegram-szoban", "kommandant", "kabin", "feldwebel",
                                        "leutnant", "pyramid", "coordinator")


def gepi_forras(forras: str | None) -> bool:
    """Gépi-e a forrás. Ami nem kimondottan a Kommandanté, az gépi (a kétes eset a tiltásra esik)."""
    f = str(forras or "").strip().lower()
    return f in GEPI_FORRASOK or f not in KOMMANDANT_FORRASOK


def kommandant_parancs(forras: str | None, kommandant_szava: str | None = None) -> bool:
    """A Kommandant kifejezett parancsa: Kommandant-forrás ÉS a saját szava a kérelemben (a relay `kommandant_szava`
    mezője — a Feldwebel-útnál a kör Kommandant-mondata, a közvetlen útnál maga az üzenet). A gép parancssora
    (`parancssor`) a Kommandant keze a gépen."""
    f = str(forras or "").strip().lower()
    if gepi_forras(f):
        return False
    return f == "parancssor" or bool(str(kommandant_szava or "").strip())


# ══ ILLESZTÉS ════════════════════════════════════════════════════════════

def vedett_e(ut: str, utak: tuple[str, ...] | list[str] = VEDETT_UTAK) -> str | None:
    """A minta, amelyre az útvonal illik (teljes út vagy fájlnév), vagy None. Mappa nélküli említésnél („conftest.py”,
    „test_faber_sor.py”) a minta fájlnév-része is számít."""
    u = str(ut or "").strip()
    while u.startswith("./"):
        u = u[2:]
    if not u:
        return None
    nev = u.rsplit("/", 1)[-1]
    for m in utak:
        if fnmatch.fnmatch(u, m) or ("/" not in m and fnmatch.fnmatch(nev, m)) \
                or ("/" not in u and "/" in m and not m.endswith("/*") and fnmatch.fnmatch(u, m.rsplit("/", 1)[-1])):
            return m
    return None


def talalat(fajlok, utak: tuple[str, ...] | list[str] = VEDETT_UTAK) -> list[str]:
    """A diff fájljai közül az alkotmányosak, emberi nyelven („faber_sor.py (faber_*.py)”)."""
    out = []
    for f in fajlok or ():
        m = vedett_e(f, utak)
        if m:
            out.append(f"{f} ({m})")
    return sorted(set(out))


_TESZT_UT = re.compile(r"(^|/)(tests?|teszt)/|(^|/)(test_|teszt_)[^/]*$")


def _azon_minta(azonositok) -> re.Pattern:
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(a) for a in azonositok) + r")(?!\w)")


_AZON = _azon_minta(VEDETT_AZONOSITOK)


def azonosito_talalat(valtozott: dict[str, list[str]] | list[tuple[str, str]],
                      azonositok: tuple[str, ...] | list[str] = VEDETT_AZONOSITOK) -> list[str]:
    """A változott sorok (fájl → sorok, vagy (fájl, sor) párok) közül azok, amelyek a jóváhagyási út egy nevét érintik.
    A tesztfájl sora nem számít (az őrző teszt az útvonalán védett). → „server.py: kommandant_szava”."""
    minta = _AZON if tuple(azonositok) == VEDETT_AZONOSITOK else _azon_minta(azonositok)
    parok = valtozott.items() if isinstance(valtozott, dict) else [(f, [s]) for f, s in valtozott]
    out = set()
    for f, sorok in parok:
        if _TESZT_UT.search(f or ""):
            continue
        for s in sorok:
            for m in minta.finditer(s or ""):
                out.add(f"{f}: {m.group(0)}")
    return sorted(out)


_UT_A_SZOVEGBEN = re.compile(r"[\w~./*-]*[\w*-]\.(?:py|md|json|sh|ini|toml|txt|ya?ml)\b|[\w./-]*faber_felho/")


def szovegben(szoveg: str, utak: tuple[str, ...] | list[str] = VEDETT_UTAK,
              azonositok: tuple[str, ...] | list[str] = VEDETT_AZONOSITOK) -> list[str]:
    """A kívánság SZÖVEGE alkotmányos célra mutat-e: útvonal-említés (fájlnév kiterjesztéssel, vagy a `faber_felho/`
    mappa) a listán, vagy a jóváhagyási út egy neve. Hétköznapi szó („jóváhagyás”, „alkotmány”) NEM számít — a HOPSZ
    szövegében gyakori, és nem célpont. → a talált említések."""
    s = str(szoveg or "")
    out = set()
    for m in _UT_A_SZOVEGBEN.finditer(s):
        tok = m.group(0).lstrip("~/").replace("~/", "")
        if tok.endswith("faber_felho/"):
            out.add("faber_felho/")
            continue
        for jel in (tok, tok.split("/faber/", 1)[-1], tok.split("claus-bridge-mcp/", 1)[-1]):
            if vedett_e(jel, utak):
                out.add(jel)
                break
    minta = _AZON if tuple(azonositok) == VEDETT_AZONOSITOK else _azon_minta(azonositok)
    out.update(m.group(0) for m in minta.finditer(s))
    return sorted(out)


# ══ A KAPU ═══════════════════════════════════════════════════════════════

def kapu(forras: str | None, kivansag: str = "", *, kommandant_szava: str | None = None, fajlok=(),
         valtozott=None) -> dict:
    """Az alkotmány kapuja egy kérelemre (indulásnál a szöveg, beépítésnél a diff is).
    → {"erinti": [...], "tiltva": bool, "ok": str}. `tiltva`: gépi forrás és alkotmányos cél — nem indul, nem kér
    jóváhagyást sem. Ha a Kommandant kifejezett parancsa, `tiltva` hamis, de az `ok` kimondja: csak a gombjára."""
    erinti = szovegben(kivansag) + talalat(fajlok) + azonosito_talalat(valtozott or {})
    erinti = sorted(set(erinti))
    if not erinti:
        return {"erinti": [], "tiltva": False, "ok": ""}
    mi = ", ".join(erinti[:8])
    if kommandant_parancs(forras, kommandant_szava):
        return {"erinti": erinti, "tiltva": False,
                "ok": f"alkotmányt érint ({mi}) — csak a Kommandant kifejezett parancsára, és csak a gombjára"}
    return {"erinti": erinti, "tiltva": True,
            "ok": f"ALKOTMÁNY: gépi kérelem ({forras or 'ismeretlen forrás'}) nem nyúlhat a Faber kapujához, a "
                  f"jóváhagyási úthoz, a jogosultságaihoz, a védett listához és az őrző tesztekhez ({mi})"}


def lenyomat() -> str:
    """A védett lista lenyomata (a teszt rögzíti: a lista változása a teszt változása is — mindkettő védett)."""
    return hashlib.sha256(json.dumps({"utak": VEDETT_UTAK, "azonositok": VEDETT_AZONOSITOK,
                                      "gepi": GEPI_FORRASOK, "kommandant": KOMMANDANT_FORRASOK},
                                     ensure_ascii=False).encode()).hexdigest()
