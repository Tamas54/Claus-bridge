"""KÉPESSÉGLAP (2026-12-02) — a SIABOT önismerete: ki vagyok, mit tudok MA. A futó kódból és a beállításokból áll össze.

MIÉRT
-----
A Kommandant, 12-02 23:35: „nem is tudja pontosan milyen eszközei vannak — és azt se tudja, hogy az összevont Claus
Bridge rendszer mire képes.” Aznap a Leutnant egy bemutatkozó Signal-üzenetben a Bridge RÉGI memóriájából dolgozott:
„SIaBot … az OpenMausBot Apache-2.0 licencű forkja”, „89 eszközt ér el”, „52 szabadon olvasható, 37 megkérdez”, „10 magyar
nevű csoport”, „Signalon nem tudok írni … a #3 feladat, még pending”. Ezek az augusztusi asztali héjról szóltak; ma egyik
sem igaz. A mai SIABOT a Claus Bridge: a Hermes-átvétel (skill-tár, kurátor, tartós memória, tanulókör, megállási kapu,
munkasor, javaslatok, cron-rend, padló), a Faber önfejlesztő, a csatornák (Telegram, kabin, Signal a gépen, ntfy), az
OpenUI és a Venice-költségkímélés. Kézzel írt leírás ugyanígy elavulna. Ezért a lap a kódból készül, minden híváskor.

HOGYAN
------
* MINDEN SZAKASZ A FORRÁSÁBÓL JÖN, híváskor:
  - ügynökök: a kabin névsora (`ui_kabin.UGYNOKOK`), a modellek a szinttáblából (`llm_kapu.SZINT_TABLA`), a feladat-
    ügynökök a saját táblájukból (`feladat_ugynok.lista`);
  - eszközök: a Feldwebel valódi eszközkészlete (`responder._eszkozkeszlet`), a kategóriák az `eszkoz_ut.KATEGORIAK` /
    `REJTETT_KATEGORIAK` / `MAG` szerint, az osztály (olvas, tervezet, küld …) a bizalmi kapu táblájából
    (`bizalom.osztaly`). Egy új eszköz magától megjelenik: a kategóriájában, vagy „kategória nélkül”;
  - a webes Claude MCP-eszközei: a futó szerver listája (`mcp.list_tools`); szerver nélkül a forrásból számolva;
  - csatornák: `csatorna_bekotes.kabin_allapot()` (élő állapot), a Signal-gép életjele (`csatorna_signal_gep`);
  - skillek: a skill-könyvtár (`skill_kezelo.konyvtar`): aktív, alvó, kikapcsolt, tanult;
  - kapcsolók: minden kapcsolót a SAJÁT modulja olvas ki (`KAPCSOLOK`: a modul mód-függvénye) — be / ki / árnyék;
  - jóváhagyás: a bizalmi kapu módja és osztályai (`bizalom.mod`, `bizalom.FUTO_OSZTALY`);
  - élesítések: a Railway a futó konténerbe teszi a commitot (`RAILWAY_GIT_COMMIT_SHA`, `_MESSAGE`); a konténerben
    nincs `.git`, és build-lépés sincs (`railway.json`, `Procfile`). Ezért induláskor (`siabot_bekotes.bekot`) a
    commit a Postgres kulcs–érték tárba kerül (`pgtar.kv()`, `kepessegek:elesitesek`, legfeljebb 20); helyben a git.
* EGY SZAKASZ HIBÁJA NEM VISZI EL A LAPOT: a helyén „nem olvasható: <ok>” áll.
* LAPOZHATÓ: `resz` (összefoglaló alapból; vagy egy szakasz; vagy „teljes”) és `oldal` (`OLDAL_SOR` sor oldalanként).
* LÁBNYOM: a `kepessegek` eszköz halasztva jön, a látható `memoria` kategóriában (az előtöltése kihagyja), és a rejtett
  `onismeret` kategóriában — ezt a `szandek()` tölti elő („mit tudsz”, „mutasd be magad / a SIABOT-ot”, „ki vagy”).
  A MAG és a rendszerszöveg nem nő (`tests/test_karcsu.py`).
* SZEMÉLYES ADAT: nem-Claude modell a Kommandant saját neveit (feladat-ügynök neve, tanult skill neve, commit-üzenet)
  nem kapja meg, csak a számokat.
* A RÉGI MEMÓRIA: a meghaladott `shared_memory`-bejegyzés eleje `MEGHALADOTT (…) — a mai állapot: <kulcs>`; a
  `search_memory` ezeket a friss mögé sorolja (`server.search_memory`, `MEGHALADOTT_SQL`).

MIT AD
------
`ESZKOZ_DEF`, `hiv(args, keszlet=…, get_db=…, modell=…)` (a Feldwebel-végrehajtó hívja), `REJTETT_KATEGORIA`,
`szandek(szoveg)`, `szakaszok(…)` és `szoveg(…)` (a lap), `elesites_rogzit()` (induláskor), `KAPCSOLOK`.
"""
from __future__ import annotations

import ast
import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("kepessegek")

ESZKOZ = "kepessegek"
KATEGORIA = "onismeret"
GYOKER = Path(__file__).resolve().parent
OLDAL_SOR = 40
ELESITES_KULCS = "kepessegek:elesitesek"
ELESITES_MAX = 20
ELESITES_MUTAT = 5
#: a meghaladott memória-bejegyzés jele (a `server.search_memory` erre sorol hátrébb)
MEGHALADOTT_JEL = "MEGHALADOTT"
MEGHALADOTT_SQL = "(m.value LIKE 'MEGHALADOTT%')"
#: a betöltő és a lapozó nem képesség, csak a hurok kezelője
KEZELOK = ("eszkoztar", "eredmeny_lapoz")

RESZEK = {
    "osszefoglalo": "ÖSSZEFOGLALÓ",
    "ugynokok": "ÜGYNÖKÖK",
    "eszkozok": "ESZKÖZÖK KATEGÓRIÁNKÉNT",
    "mcp": "A WEBES CLAUDE MCP-ESZKÖZEI",
    "csatornak": "CSATORNÁK",
    "skillek": "SKILLEK",
    "kapcsolok": "KAPCSOLÓK",
    "jovahagyas": "JÓVÁHAGYÁS",
    "elesitesek": "ÉLESÍTÉSEK",
}

U_ONISMERET = """ÖNISMERET (`kepessegek`): ha azt kérdezik, ki vagy, mit tudsz, mik a képességeid, vagy mutasd be magad, a \
rendszert, a SIABOT-ot: hívd a `kepessegek`-et, és a válaszod ebből a lapból álljon. A lap a futó kódból készül. A \
régi memória (az asztali SIaBot-héj, az OpenMausBot-fork, a „89 eszköz”, az Operation Umbau) MEGHALADOTT: ne abból \
dolgozz. Egy részlet: resz="eszkozok" | "csatornak" | "kapcsolok" | …; a hosszú lap lapozható (oldal=2)."""

REJTETT_KATEGORIA = {"leiras": "a SIABOT önismerete (képességlap)", "eszkozok": (ESZKOZ,), "utmutato": U_ONISMERET}

ESZKOZ_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": ("A SIABOT (a Claus Bridge) képességlapja a futó kódból: ügynökök és modelljük, eszközök "
                    "kategóriánként, a webes Claude MCP-eszközei, csatornák élő állapottal, skillek, kapcsolók, a "
                    "jóváhagyási szabály, a legutóbbi élesítések. „Mit tudsz?”, „mutasd be magad / a SIABOT-ot” → ezt "
                    "hívd; a régi memória-leírás meghaladott."),
    "parameters": {"type": "object", "properties": {
        "resz": {"type": "string", "enum": list(RESZEK) + ["teljes"],
                 "description": "melyik szakasz (alap: osszefoglalo; teljes = minden, lapozva)"},
        "oldal": {"type": "integer", "description": f"a lap oldala ({OLDAL_SOR} sor oldalanként), alap 1"},
    }}}}


# ══ 1. A SZÁNDÉK (LLM nélkül) ═══════════════════════════════════════════════════════════════════════════════════

def ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


#: „mit tudsz?”, „mire vagy képes”, „mik a képességeid”, „milyen eszközeid vannak”, „mutasd be magad / a rendszert /
#: a SIABOT-ot”, „mutatkozz be”, „bemutatkozás”, „ki vagy (te)?”, „mit tud a SIABOT / a Bridge / a rendszer”. A „mit
#: tudsz a forintról?” tudáskérdés, nem ez; a „mutasd be Lacinak a tervet” sem; a „ki vagy be van kapcsolva” sem.
_RENDSZER = (r"(siabot|sia\s?bot|claus[\s-]?bridge|bridge|claus\b|rendszer|csapat|ugynokok|ugynokeid|feldwebel|leutnant|"
             r"coordinator)")
_SZANDEK = re.compile(
    r"\bmit\s+tudsz(\s+(most|ma|mar|valojaban|pontosan|nekem))*\s*[?!.]*\s*$|\bmit\s+tudsz\s+(csinalni|tenni|vegezni)|"
    r"\bmire\s+vagy\s+kepes|\bmire\s+vagytok\s+kepesek|\bkepessegeid|\bkepessegeitek|\bmilyen\s+kepesseg|"
    r"\bmilyen\s+eszkozeid|\bmilyen\s+eszkozoket\s+(ersz\s+el|hasznalhatsz|tudsz)|\bhany\s+eszkozod|"
    r"\bmutasd\s+be\s+(magad|magadat|nekem\s+magad|,?\s*mit\s+tudsz)|\bmutatkozz\s+be|\bbemutatkoz|"
    r"\bki\s+vagy(\s+te)?\s*[?!.]*\s*$|\bki\s+vagy\s+te\b|\bki\s+is\s+vagy\b|\bkik\s+vagytok\b|\bmi\s+vagy\s+te\b|"
    rf"\bmutasd\s+be\s+(a|az)\s+{_RENDSZER}|\bmit\s+tud\s+(a|az)\s+{_RENDSZER}|\bmire\s+kepes\s+(a|az)\s+{_RENDSZER}|"
    r"\bmi\s+(is\s+)?(a|az)\s+siabot\b")


def szandek(szoveg: str) -> bool:
    """A Kommandant (vagy bárki) a rendszer bemutatását, képességeit kéri-e — LLM nélkül, ékezet nélkül is."""
    return bool(_SZANDEK.search(ekezet_nelkul(szoveg)))


# ══ 2. A GYŰJTŐK (mind a forrásából; a hiba a szakasz helyén kimondva) ═══════════════════════════════════════════

def _biztos(fv: Callable[[], list[str]], cim: str) -> list[str]:
    try:
        return fv()
    except Exception as e:  # noqa: BLE001 — egy szakasz hibája nem viheti el a lapot
        logger.warning("képességlap: a(z) %s szakasz nem olvasható: %s", cim, e)
        return [f"(nem olvasható: {type(e).__name__}: {str(e)[:160]})"]


def _tabla_modell(szabaly: str) -> str:
    import llm_kapu
    return llm_kapu.SZINTEK[llm_kapu._TABLA_SZINT[szabaly]]["modell"]


def _rovid_modell(azon: str) -> str:
    """claude-sonnet-5-5 → Sonnet 5.5; a többi változatlan."""
    m = re.match(r"^claude-([a-z]+)-(\d+)-(\d+)$", str(azon or ""))
    return f"{m.group(1).capitalize()} {m.group(2)}.{m.group(3)}" if m else str(azon or "?")


def ugynok_adat(get_db=None, *, szemelyes: bool = True) -> dict:
    import coordinator
    import leutnant
    import szolgaltato
    import ui_kabin
    u = ui_kabin.UGYNOKOK
    ki: dict[str, Any] = {"sorok": [], "rovid": []}
    fw, fw_m, fw_s = (_rovid_modell(_tabla_modell(n)) for n in ("feldwebel", "feldwebel_melyebb", "strategiai"))
    ki["sorok"].append(f"- Feldwebel — {u['feldwebel'][1]} · {fw}; mélyebb kérésnél {fw_m}, stratégiai módban {fw_s}")
    ki["rovid"].append(f"Feldwebel ({fw}/{fw_m}/{fw_s})")
    ki["sorok"].append(f"- Leutnant — {leutnant.LEIRAS.split(' · ')[0]} · {_rovid_modell(leutnant.modell())} · csak "
                       f"Claude")
    ki["rovid"].append(f"Leutnant ({_rovid_modell(leutnant.modell())})")
    ki["sorok"].append(f"- Coordinator — {coordinator.LEIRAS.split(' · ')[0]} · "
                       f"{_rovid_modell(_tabla_modell('coordinator'))} · csak Claude")
    ki["rovid"].append(f"Coordinator ({_rovid_modell(_tabla_modell('coordinator'))})")
    ki["sorok"].append(f"- Faber — {u['faber'][1]} · önfejlesztő: az ötletet megkérdezi, árnyékban dolgozik, "
                       f"beépítés előtt újra kérdez")
    ki["rovid"].append("Faber (önfejlesztő)")
    import feladat_ugynok as F
    rizs = []
    for k in ui_kabin.LLM_UGYNOKOK:
        rizs.append(f"{u[k][0]} ({F.modell_azonosito(k).split('/')[-1]})")
    ki["sorok"].append(f"- {', '.join(rizs)} — kínai modellek {szolgaltato.helyen()}; tudásbázist, levelet, naptárt, "
                       f"memóriát nem kapnak")
    ki["rovid"].append(f"{', '.join(u[k][0] for k in ui_kabin.LLM_UGYNOKOK)} ({szolgaltato.nev()})")
    alap = F.MODELLEK[F.MODELL_ALAP][0]
    lista, ok = None, "nincs adatbázis"
    if get_db is not None:
        try:
            conn = get_db()
            try:
                lista = F.lista(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — a többi ügynök sora ettől még megy
            ok = f"{type(e).__name__}: {str(e)[:80]}"
    if lista is not None:
        aktiv = [x for x in lista if x.get("allapot") == "aktiv"]
        nevek = f": {', '.join(x['nev'] for x in aktiv[:12])}" if szemelyes and aktiv else ""
        ki["sorok"].append(f"- Feladat-ügynökök — {len(lista)} db, ebből {len(aktiv)} aktív{nevek} · alapmodell {alap}, "
                           f"saját kerettel")
        ki["rovid"].append(f"{len(lista)} feladat-ügynök ({len(aktiv)} aktív)")
    else:
        ki["sorok"].append(f"- Feladat-ügynökök — a számuk most nem olvasható ({ok}) · alapmodell {alap}")
        ki["rovid"].append("feladat-ügynökök")
    hatter = [f"{nev}: {_kapcsolo_ertek(env)[1]}" for nev, env in (("tanulókör", "TANULOKOR"),
                                                                     ("skill-kurátor", "SKILL_KURATOR"))]
    ki["sorok"].append(f"- Háttér — Nachtschicht (éjjel előre dolgozik), {', '.join(hatter)}")
    return ki


def eszkoz_adat(nevek: list[str]) -> dict:
    """A valódi eszközlista kategóriákba sorolva. `nevek`: a Feldwebel készletének nevei (sorrendben)."""
    import bizalom
    from feldwebel import eszkoz_ut as E
    nevek = [n for n in dict.fromkeys(nevek) if n not in KEZELOK]
    hely: dict[str, str] = {}
    for n in nevek:
        if n in E.MAG:
            hely[n] = "mag"
            continue
        k = next((k for k, v in E.KATEGORIAK.items() if n in v["eszkozok"]), None)
        if k is None:
            k = next((k for k, v in E.REJTETT_KATEGORIAK.items() if n in v["eszkozok"]), None)
        if k is None and n.startswith(bizalom.FELVETT_ELOTAG):
            k = "szolgaltatas"
        hely[n] = k or "kategoria_nelkul"
    oszt = {n: ("fugg" if n in bizalom._ARG_FUGGO else bizalom.osztaly(n)) for n in nevek}
    return {"nevek": nevek, "hely": hely, "osztaly": oszt,
            "lathato": [k for k in E.KATEGORIAK if any(h == k for h in hely.values())],
            "rejtett": [k for k in E.REJTETT_KATEGORIAK if any(h == k for h in hely.values())]}


def _jel(n: str, osztaly: dict) -> str:
    import bizalom
    o = osztaly.get(n)
    if o == "fugg":
        return f"{n}[a művelettől függ]"
    if o in bizalom.FUTO_OSZTALY:
        return n
    return f"{n}[{bizalom.OSZTALY_NEV.get(o, o)}]"


def eszkoz_sorok(adat: dict) -> list[str]:
    from feldwebel import eszkoz_ut as E
    h, o = adat["hely"], adat["osztaly"]

    def tagok(k):
        return [n for n in adat["nevek"] if h[n] == k]
    sorok = [f"{len(adat['nevek'])} eszköz. Jelölés: [osztály] = csak a Kommandant szavára vagy tervezetként; jelölés "
             f"nélkül: kérdés nélkül fut (olvasás, tervezet).",
             f"MAG (mindig betöltve, {len(tagok('mag'))}): {', '.join(_jel(n, o) for n in tagok('mag'))}"]
    sorok.append("BETÖLTHETŐ KATEGÓRIÁK (a modell maga tölti be: eszkoztar):")
    for k in E.KATEGORIAK:
        t = tagok(k)
        if t:
            sorok.append(f"- {k} — {E.KATEGORIAK[k]['leiras']} ({len(t)}): {', '.join(_jel(n, o) for n in t)}")
    sorok.append("REJTETT KATEGÓRIÁK (a kód tölti elő a szándékra; a betöltő nem sorolja):")
    for k in E.REJTETT_KATEGORIAK:
        t = tagok(k)
        if t:
            sorok.append(f"- {k} — {E.REJTETT_KATEGORIAK[k]['leiras']} ({len(t)}): {', '.join(_jel(n, o) for n in t)}")
    t = tagok("kategoria_nelkul")
    if t:
        sorok.append(f"KATEGÓRIA NÉLKÜL ({len(t)}, halasztva; új eszköz — be kell sorolni): "
                     f"{', '.join(_jel(n, o) for n in t)}")
    return sorok


# ── a webes Claude MCP-eszközei ──

def _futo_mcp():
    for nev in ("__main__", "server"):
        m = sys.modules.get(nev)
        mcp = getattr(m, "mcp", None) if m is not None else None
        if mcp is not None and hasattr(mcp, "list_tools"):
            return mcp
    return None


def mcp_forrasbol() -> list[str]:
    """Szerver nélkül: a `@<mcp|app>.tool()` dekorátorral felvett függvények a server.py-ban és a plugins/ alatt."""
    nevek: list[str] = []
    fajlok = [GYOKER / "server.py"] + sorted((GYOKER / "plugins").glob("*.py"))
    for f in fajlok:
        try:
            fa = ast.parse(f.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for csomo in ast.walk(fa):
            if not isinstance(csomo, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for d in csomo.decorator_list:
                fv = d.func if isinstance(d, ast.Call) else d
                if (isinstance(fv, ast.Attribute) and fv.attr == "tool" and isinstance(fv.value, ast.Name)
                        and fv.value.id in ("mcp", "app")):
                    nevek.append(csomo.name)
    return sorted(dict.fromkeys(nevek))


async def mcp_nevek() -> tuple[list[str], str]:
    """(a webes Claude MCP-eszközeinek nevei, honnan). A futó szerver listája; nélküle a forrásból számolva."""
    mcp = _futo_mcp()
    if mcp is not None:
        try:
            eszk = await mcp.list_tools()
            return sorted({getattr(t, "name", "") for t in eszk if getattr(t, "name", "")}), "a futó szerverből"
        except Exception as e:  # noqa: BLE001
            logger.warning("képességlap: az MCP-lista nem olvasható: %s", e)
    return mcp_forrasbol(), "a forrásból számolva (ebben a folyamatban nem fut a szerver)"


#: az ige-előtag (read_, list_, create_ …) nem téma: ezek nem alkotnak csoportot
_IGE_ELOTAG = frozenset({"read", "list", "create", "search", "get", "update", "delete", "send", "add", "mark", "start",
                         "resolve", "export", "write", "debug", "draft", "execute", "log", "upload", "action"})


def mcp_csoportok(nevek: list[str], *, min_db: int = 3) -> tuple[list[tuple[str, int]], int]:
    """Közös téma-előtagú csoportok (legalább `min_db` taggal): [(előtag, db)], és a maradék száma."""
    elo: dict[str, int] = {}
    for n in nevek:
        p = n.split("_", 1)[0]
        if "_" in n and p not in _IGE_ELOTAG:
            elo[p] = elo.get(p, 0) + 1
    csop = sorted(((p, d) for p, d in elo.items() if d >= min_db), key=lambda x: (-x[1], x[0]))
    return csop, len(nevek) - sum(d for _, d in csop)


def mcp_sorok(nevek: list[str], forras: str) -> list[str]:
    import bizalom
    if not nevek:
        return [f"nem olvasható ({forras})"]
    csop, maradek = mcp_csoportok(nevek)
    futo = sum(1 for n in nevek if bizalom.osztaly(n) in bizalom.FUTO_OSZTALY)
    sorok = [f"{len(nevek)} eszköz ({forras}); ebből {futo} olvasás vagy tervezet. Csoportok: "
             + ", ".join(f"{p}_* ({d})" for p, d in csop) + f", és {maradek} egyéb."]
    sor = ""
    for n in nevek:
        if len(sor) + len(n) > 110:
            sorok.append(sor.rstrip(", "))
            sor = ""
        sor += n + ", "
    if sor:
        sorok.append(sor.rstrip(", "))
    return sorok


# ── csatornák ──

def csatorna_adat() -> dict:
    import csatorna_bekotes
    import csatorna_signal_gep
    import kabin_jelzes
    import signal_kuld
    fut = _futo_mcp() is not None
    tg = bool((os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip())
    sorok = [f"- Telegram — a fő csatorna (Feldwebel, Leutnant, Coordinator, a jelentések és a kártyák): "
             f"{'bekötve' if tg else 'nincs bot-token ebben a folyamatban'}",
             f"- Kabin — a webes felület (/app), saját ablak ügynökönként, OpenUI-táblákkal: "
             f"{'él (a Bridge fut)' if fut else 'a Bridge része (ebben a folyamatban nem fut szerver)'}"]
    rovid = ["Telegram (fő)", "kabin (/app)"]
    ka = csatorna_bekotes.kabin_allapot()
    for c in ka["lista"]:
        n = c["nev"]
        if n == csatorna_signal_gep.NEV:
            gep = "figyel" if csatorna_signal_gep.gep_figyel() else "nem figyel (laptop ki, vagy a szolgáltatás áll)"
            sorok.append(f"- Signal a gépen (Megjegyzés magamnak) — {c['allapot']} · a gép: {gep} · válasz neked: "
                         f"{'BE' if _kapcsolo_bool('CSATORNA_SIGNALGEP_KULDES') else 'KI'}")
            rovid.append(f"Signal a gépen: {c['allapot']}, a gép {gep.split(' (')[0]}")
            continue
        kuld = "küldés élesítve" if c.get("kuldes_el") else "küldés nincs élesítve"
        sorok.append(f"- {c['cim']} — {c['allapot']} · {c['illeszto']}-illesztő · bejövő: {c['bejovo'].split(' (')[0]}"
                     f" · {kuld}")
        if c["allapot"] in ("él", "kimaradt", "indul…", "nem indult"):
            rovid.append(f"{c['cim']}: {c['allapot']}")
    sk = "BE" if signal_kuld.bekapcsolva() else "KI"
    sorok.append(f"- Signal-üzenet másnak (személynek, csoportnak) — {sk}: tervezet, a Kommandant jóváhagyásával megy "
                 f"ki, a gépén át")
    rovid.append(f"Signal másnak: {sk} (jóváhagyással)")
    import hivas_utemezo          # 12-06: az időzített hívás (a hangügynök a gépről hív, a Kommandant jóváhagyásával)
    hv = "BE" if hivas_utemezo.bekapcsolva() else "KI"
    hg = "figyel" if hivas_utemezo.gep_figyel() else "nem figyel (laptop ki, vagy a hivas-gep szolgáltatás áll)"
    sorok.append(f"- Időzített hívás Signalon (a hangügynök, a gépről) — {hv}: tervezet, a Kommandant jóváhagyásával "
                 f"hív · a hívógép: {hg}")
    rovid.append(f"Időzített hívás: {hv} (jóváhagyással)")
    kj = kabin_jelzes.mod()
    sorok.append(f"- ntfy-jelzés olvasatlan kabin-válaszról (KABIN_JELZES) — {'BE' if kj == 'ntfy' else 'KI'}")
    rovid.append(f"ntfy-jelzés: {'BE' if kj == 'ntfy' else 'KI'}")
    sorok.append(f"Elsődleges értesítő: {ka['elsodleges']} · a csatornák kapuja: {ka['kapu_nev']}")
    return {"sorok": sorok, "rovid": rovid}


# ── skillek ──

def skill_adat(*, szemelyes: bool = True, legfeljebb: int = 8) -> dict:
    import skill_kezelo
    b = skill_kezelo.konyvtar().bejegyzesek(vegrehajto=None)
    bridge = [x for x in b.values() if x.vegrehajto != "faber"]
    alvo = [x for x in bridge if x.kimaradt.startswith("alvó")]
    ki = [x for x in bridge if x.kimaradt and not x.kimaradt.startswith("alvó")]
    aktiv = [x for x in bridge if not x.kimaradt and not x.archivalt and not x.elavult]
    elavult = [x for x in bridge if x.elavult and not x.kimaradt]
    tanult = [x for x in aktiv if x.pg]
    faber = [x for x in b.values() if x.vegrehajto == "faber"]

    def hasznalat(x) -> int:
        try:
            return int((x.rekord or {}).get("use_count") or 0)
        except (TypeError, ValueError):
            return 0
    jelolt = [x for x in aktiv if szemelyes or not x.pg]
    jelolt.sort(key=lambda x: (not x.kituzott, -hasznalat(x), x.gyoker != "utmutatok", x.nev))
    fontos = [f"{x.nev}{f' ({hasznalat(x)}×)' if hasznalat(x) else ''}" for x in jelolt[:legfeljebb]]
    kat: dict[str, int] = {}
    for x in aktiv:
        kat[x.kategoria or "(kategória nélkül)"] = kat.get(x.kategoria or "(kategória nélkül)", 0) + 1
    sorok = [f"{len(aktiv)} aktív ({len(tanult)} tanult, a többi útmutató), {len(alvo)} alvó (hiányzó külső program vagy "
             f"fiók), {len(ki)} kikapcsolt, {len(elavult)} elavult; a Faber saját skilljei: {len(faber)}.",
             f"A legfontosabbak (kitűzött, aztán a használat szerint): {', '.join(fontos) or '—'}",
             "Kategóriák: " + ", ".join(f"{k} ({d})" for k, d in sorted(kat.items(), key=lambda x: (-x[1], x[0])))]
    if alvo:
        sorok.append("Alvók: " + ", ".join(x.nev for x in alvo[:20]) + (" …" if len(alvo) > 20 else ""))
    sorok.append("Kezelés: skills_list / skill_view / skill_manage, az eljárások: eljaras (a memoria kategóriában).")
    return {"sorok": sorok, "rovid": f"{len(aktiv)} aktív, {len(alvo)} alvó — legfontosabbak: {', '.join(fontos[:5])}"}


# ── kapcsolók ──

def _m(nev: str):
    import importlib
    return importlib.import_module(nev)


def _kapcsolo_bool(env: str, alap: bool = False) -> bool:
    v = (os.environ.get(env) or "").strip().lower()
    if not v:
        return alap
    return v not in ("0", "ki", "off", "nem", "false", "no")


#: (környezeti változó, mit kapcsol, a modul saját kiolvasója). A kiolvasó a modul mód-függvénye — ugyanaz, amit a
#: kód maga használ, így a lap nem térhet el a valóságtól. A `tests/test_kepessegek.py` őrzi, hogy a
#: `atvett/hermes_agent/KAPCSOLOK.md` minden táblás kapcsolója itt legyen.
KAPCSOLOK: tuple[tuple[str, str, Callable[[], Any]], ...] = (
    ("BIZALOM_MOD", "bizalmi kapu (a kifelé ható lépés ítélete)", lambda: _m("bizalom").mod()),
    ("TANULOKOR", "tanulókör (beszélgetés utáni skill- és memória-felülvizsgálat)", lambda: _m("tanulokor").mod()),
    ("SKILL_KURATOR", "skill-kurátor (éjjel: elavult → archivált, soha nem töröl)", lambda: _m("skill_kurator").mod()),
    ("SKILL_TELEPITES", "skill telepítése linkről (szkennerrel)", lambda: _kapcsolo_bool("SKILL_TELEPITES", True)),
    ("MEMORIA_MAG", "tartós memória a beszélgetés elején", lambda: _m("memoria_mag").bekapcsolva()),
    ("MEMORIA_IRAS_JOVAHAGYAS", "memória-írás jóváhagyása",
     lambda: _m("atvett.hermes_agent.approval.write_approval").mod("memory")),
    ("MEGALLASI_KAPU", "megállási kapu (a „kész” csak bizonyítékkal)", lambda: _m("megallasi_kapu").mod()),
    ("BIZONYITEKNAPLO", "bizonyítéknapló", lambda: _m("bizonyiteknaplo").bekapcsolva()),
    ("ALUGYNOK_FEGYELEM", "alügynök-fegyelem (mélység, gyerekszám)", lambda: _m("alugynok").mod()),
    ("ALUGYNOK_FOLYTATAS", "a megszakadt ai_task folytatása", lambda: _m("alugynok").folytatas_be()),
    ("MUNKASOR_MOD", "munkasor (bontás kártyákra, párhuzamos munkások)", lambda: _m("munkasor_bekotes").mod()),
    ("MUNKASOR_FABER", "a Faber sávja a munkasorban", lambda: _kapcsolo_bool("MUNKASOR_FABER", False)),
    ("CRON_REND", "cron-rend (léptetés, pótlási ablak, kimaradt ×N)", lambda: _m("cron_rend").aktiv()),
    ("CRON_POTLAS", "a kimaradt futás pótlása", lambda: _m("cron_rend").potlas_alap()),
    ("CRON_TETLENSEG", "tétlenségi őr a feladat-ügynökön", lambda: _m("tetlenseg").aktiv()),
    ("INCIDENS", "incidensek (a hiba nyugtázható jelzés)", lambda: _m("incidens").bekapcsolva()),
    ("KEZDEMENYEZES", "napi javaslatok (kezdeményezés)", lambda: _m("kezdemenyezes").bekapcsolva()),
    ("JAVASLAT_TELEGRAM", "javaslat Telegramra", lambda: _m("kezdemenyezes").telegram_kartya()),
    ("PADLO_MOD", "padló (feltétlen tiltás automatikus futás előtt)", lambda: _m("padlo").mod()),
    ("PADLO_OR_MODELL", "a padló Claude-őre", lambda: _m("padlo").or_modell_be()),
    ("FENYEGETES_JELOLES", "prompt-injekció jelölése a kívülről jött szövegen", lambda: _m("fenyegetes").bekapcsolva()),
    ("HASZNALAT_FABER", "a használatból hetente Faber-ötlet", lambda: _m("siabot_bekotes").hasznalat_mod()),
    ("OPENUI_KABIN", "OpenUI: táblázat, diagram, űrlap a kabinban", lambda: _m("openui_bekotes").aktiv()),
    ("KABIN_JELZES", "ntfy-jelzés olvasatlan kabin-válaszról", lambda: _m("kabin_jelzes").mod()),
    ("CSATORNA_OSSZEVONAS", "a foglalt beszélgetés üzenetei egy körben", lambda: _kapcsolo_bool("CSATORNA_OSSZEVONAS", True)),
    ("CSATORNA_BOTHUROK", "bot-hurok őr (két bot nem pingpongozhat)", lambda: _kapcsolo_bool("CSATORNA_BOTHUROK", True)),
    ("SIGNAL_KULD", "Signal-üzenet másnak (jóváhagyással)", lambda: _m("signal_kuld").bekapcsolva()),
    ("SIGNAL_OLVAS", "Signal-bejövő olvasása a névjegy szerint", lambda: _m("signal_kuld").olvas_bekapcsolva()),
    ("HIVAS_UTEMEZO", "időzített hívás Signalon (jóváhagyással, a gép hív)", lambda: _m("hivas_utemezo").bekapcsolva()),
    ("TANULO_MOD", "modellszint-tanuló (a nyomokból)", lambda: _m("tanulo").mod()),
    ("LLM_SZOLGALTATO", "a nem-Claude modellek szolgáltatója", lambda: _m("szolgaltato").aktiv()),
    ("VENICE_CACHE_KULCS", "Venice prompt-gyorsítótár (költségkímélés)",
     lambda: _m("venice_koltseg")._kapcsolo("VENICE_CACHE_KULCS")),
    ("VENICE_ESZKOZ_HALASZTAS", "Venice: csak a mag és a betöltött eszközök mennek",
     lambda: _m("venice_koltseg")._kapcsolo("VENICE_ESZKOZ_HALASZTAS")),
    ("NOTOOLS_KARCSU", "eszköz nélküli ai_query direktíva nélkül", lambda: _m("venice_koltseg")._kapcsolo("NOTOOLS_KARCSU")),
    # 12-10: a heti preprint-radar (a legérdekesebb friss preprintek, startup-ötlettel)
    ("PREPRINT_RADAR", "heti preprint-radar (a legérdekesebb friss preprintek)",
     lambda: _m("preprint_radar").kapcsolo()),
    ("ERTESITES_CSATORNA", "a közös értesítő csatornája", lambda: _m("csatorna_bekotes").elsodleges() or "telegram"),
    ("CSATORNAK", "az induló csatornák", lambda: ", ".join(_m("csatorna_bekotes").nevek()) or "nincs"),
)
_JEL = {True: "BE", False: "KI", "el": "BE", "be": "BE", "eles": "BE", "arnyek": "ÁRNYÉK", "ki": "KI",
        "torles": "RÉSZBEN (törlés jóváhagyással)"}


def _kapcsolo_ertek(env: str) -> tuple[Any, str]:
    """(nyers érték, a lapon mutatott jel) — a modul saját kiolvasójával."""
    fv = next(f for e, _, f in KAPCSOLOK if e == env)
    v = fv()
    jel = _JEL.get(v) if isinstance(v, (bool, str)) else None
    return v, jel or str(v)


def kapcsolo_adat() -> dict:
    sorok, db = [], {"BE": [], "KI": [], "ÁRNYÉK": [], "más": []}
    for env, cim, _ in KAPCSOLOK:
        try:
            _, jel = _kapcsolo_ertek(env)
        except Exception as e:  # noqa: BLE001
            jel = f"nem olvasható ({type(e).__name__})"
        sorok.append(f"- {env} — {cim}: {jel}")
        db[jel if jel in db else "más"].append(cim.split(" (")[0])
    rovid = (f"{len(db['BE'])} BE, {len(db['ÁRNYÉK'])} ÁRNYÉK ({', '.join(db['ÁRNYÉK']) or '—'}), {len(db['KI'])} KI "
             f"({', '.join(db['KI']) or '—'})")
    return {"sorok": sorok, "rovid": rovid}


# ── jóváhagyás ──

def jovahagyas_adat(adat_eszkoz: dict | None) -> dict:
    import bizalom
    mod = bizalom.mod()
    futo = ", ".join(bizalom.OSZTALY_NEV[o] for o in bizalom.OSZTALYOK if o in bizalom.FUTO_OSZTALY)
    tobbi = ", ".join(bizalom.OSZTALY_NEV[o] for o in bizalom.OSZTALYOK if o not in bizalom.FUTO_OSZTALY)
    if mod == "el":
        mondat = (f"Kérdés nélkül fut: {futo}. Minden más ({tobbi}) csak a Kommandant szavára, szabályára vagy "
                  f"állandó utasítására; különben javaslat lesz, amit ő hagy jóvá.")
    else:
        mondat = (f"Kérdés nélkül fut: {futo}, és a belső írás (feladat, memória, skill). A kifelé ható lépés (levél, "
                  f"naptárba írás, tweet és HOG, Signal másnak) tervezet: a Kommandant hagyja jóvá. Háttérkörben "
                  f"kifelé ható lépés nem fut. A bizalmi kapu most: {bizalom.MOD_NEV.get(mod, mod)}.")
    sorok = [mondat]
    if adat_eszkoz:
        o = adat_eszkoz["osztaly"].values()
        szam = {k: sum(1 for x in o if x == k) for k in list(bizalom.OSZTALYOK) + ["fugg"]}
        sorok.append("A Feldwebel eszközei osztályonként: " + ", ".join(
            f"{bizalom.OSZTALY_NEV.get(k, 'a művelettől függ')} {d}" for k, d in szam.items() if d))
    resp = sys.modules.get("feldwebel.responder")
    if resp is not None:
        sorok.append(f"Kódkapu (javaslat, a Kommandant igenje ír): {', '.join(sorted(resp.KODKAPU_TOOLS))}; "
                     f"megerősítést kér: {', '.join(sorted(resp.CONFIRM_TOOLS))}.")
    return {"sorok": sorok, "rovid": mondat}


# ── élesítések ──

def _env_elesites(env) -> dict | None:
    sha = str(env.get("RAILWAY_GIT_COMMIT_SHA") or "").strip()[:7]
    if not sha:
        return None
    uzenet = str(env.get("RAILWAY_GIT_COMMIT_MESSAGE") or "").strip().split("\n")[0][:200]
    return {"sha": sha, "uzenet": uzenet, "ag": str(env.get("RAILWAY_GIT_BRANCH") or "")[:60],
            "deploy": str(env.get("RAILWAY_DEPLOYMENT_ID") or "")[:12]}


def elesites_rogzit(*, kv=None, env=None, most: datetime | None = None) -> dict | None:
    """Induláskor: a futó commit a kulcs–érték tárba (az első látás ideje ≈ az élesítés ideje). Ugyanaz a commit
    újraindulásnál nem kerül be újra. Railway-változó nélkül (helyben, teszt alatt) semmit nem ír. Sosem dob."""
    try:
        uj = _env_elesites(os.environ if env is None else env)
        if uj is None:
            return None
        import pgtar
        kv = kv if kv is not None else pgtar.kv()
        lista = kv.olvas(ELESITES_KULCS, []) or []
        if lista and lista[0].get("sha") == uj["sha"]:
            return lista[0]
        uj["ido"] = (most or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        kv.ir(ELESITES_KULCS, ([uj] + [x for x in lista if x.get("sha") != uj["sha"]])[:ELESITES_MAX])
        return uj
    except Exception as e:  # noqa: BLE001 — az indulást semmi nem állíthatja meg
        logger.warning("képességlap: az élesítés nem rögzíthető: %s", e)
        return None


def _git_naplo(n: int) -> list[dict]:
    if not (GYOKER / ".git").exists():
        return []
    try:
        ki = subprocess.run(["git", "log", f"-n{n}", "--format=%h%x09%cI%x09%s"], cwd=GYOKER, capture_output=True,
                            text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return []
    sorok = []
    for s in ki.stdout.splitlines():
        r = s.split("\t", 2)
        if len(r) == 3:
            sorok.append({"sha": r[0][:7], "ido": r[1], "uzenet": r[2][:200]})
    return sorok


def elesites_adat(*, kv=None, env=None, git: bool = True, szemelyes: bool = True) -> dict:
    env = os.environ if env is None else env
    most_env = _env_elesites(env)
    lista: list[dict] = []
    forras = ""
    try:
        import pgtar
        lista = (kv if kv is not None else pgtar.kv()).olvas(ELESITES_KULCS, []) or []
        forras = "Railway-commit, induláskor naplózva"
    except Exception as e:  # noqa: BLE001
        logger.warning("képességlap: az élesítés-napló nem olvasható: %s", e)
    if most_env and not any(x.get("sha") == most_env["sha"] for x in lista[:1]):
        lista = [{**most_env, "ido": ""}] + lista
        forras = "Railway-commit"
    if not lista and git:
        lista = _git_naplo(ELESITES_MUTAT)
        forras = "helyi git (nem élesítés: a munkafa commitjai)"
    if not lista:
        return {"sorok": ["nem ismert (nincs Railway-változó, napló és git)"], "rovid": "nem ismert"}

    def sor(x):
        ido = str(x.get("ido") or "")[:16].replace("T", " ")
        uz = f" — {x.get('uzenet')}" if szemelyes and x.get("uzenet") else ""
        return f"{x.get('sha')}{f' ({ido})' if ido else ''}{uz}"
    sorok = [f"Forrás: {forras}. Most fut: {lista[0].get('sha')}."] + [f"- {sor(x)}" for x in lista[:ELESITES_MUTAT]]
    return {"sorok": sorok, "rovid": f"{sor(lista[0])} [{forras.split(' (')[0]}]"}


# ══ 3. A LAP ═════════════════════════════════════════════════════════════════════════════════════════════════════

#: A nevek (12-03, a Kommandant és Claus): a SIABOT a nagy kalap — a rendszer; Claus benne önálló entitás, az asszisztens
#: (a Feldwebel és a Leutnant a beosztásai); a „Bridge” a Claude-példányok közti posta és MCP-réteg funkcióneve.
IDENTITAS = ("A SIABOT a Kommandant saját ügynökrendszere (a Railway-en és a gépén); Claus az asszisztense, a Feldwebel és "
             "a Leutnant az ő beosztásai, a Faber a műhely; a Bridge a posta és az MCP-réteg. A régi asztali SIaBot-héj "
             "(OpenMausBot-fork, 2026-08) és az Operation Umbau terve meghaladott.")


def szakaszok(*, eszkoz_nevek: list[str] | None, mcp: tuple[list[str], str] | None = None, get_db=None,
              szemelyes: bool = True, kv=None, env=None, git: bool = True,
              most: datetime | None = None) -> dict[str, list[str]]:
    """A lap szakaszai (kulcs → sorok). Minden gyűjtő a saját forrását olvassa; a hibája a helyén kimondva."""
    from zoneinfo import ZoneInfo
    most = most or datetime.now(ZoneInfo("Europe/Budapest"))
    ki: dict[str, list[str]] = {}
    rovid: dict[str, str] = {}

    def gyujt(kulcs, fv):
        try:
            a = fv()
            ki[kulcs] = a["sorok"]
            rovid[kulcs] = a["rovid"] if isinstance(a["rovid"], str) else " · ".join(a["rovid"])
        except Exception as e:  # noqa: BLE001
            logger.warning("képességlap: a(z) %s szakasz nem olvasható: %s", kulcs, e)
            ki[kulcs] = [f"(nem olvasható: {type(e).__name__}: {str(e)[:160]})"]
            rovid[kulcs] = "nem olvasható"

    gyujt("ugynokok", lambda: ugynok_adat(get_db, szemelyes=szemelyes))
    e_adat: dict | None = None
    if eszkoz_nevek:
        try:
            e_adat = eszkoz_adat(eszkoz_nevek)
        except Exception as e:  # noqa: BLE001
            logger.warning("képességlap: az eszközlista nem sorolható: %s", e)
    if e_adat is not None:
        ki["eszkozok"] = _biztos(lambda: eszkoz_sorok(e_adat), "eszközök")
        import bizalom
        o = list(e_adat["osztaly"].values())
        futo, fugg = sum(1 for x in o if x in bizalom.FUTO_OSZTALY), sum(1 for x in o if x == "fugg")
        rovid["eszkozok"] = (f"{len(e_adat['nevek'])} eszköz: {sum(1 for h in e_adat['hely'].values() if h == 'mag')} "
                             f"mindig betöltve (mag), {len(e_adat['lathato'])} kategória betöltéssel, "
                             f"{len(e_adat['rejtett'])} rejtett kategória a szándékra; {futo} kérdés nélkül fut "
                             f"(olvasás, tervezet), {len(o) - futo - fugg} ír vagy kifelé hat, {fugg} a művelettől függ")
    else:
        ki["eszkozok"] = ["(az eszközlista ebben a hívásban nem olvasható)"]
        rovid["eszkozok"] = "nem olvasható"
    if mcp is not None:
        ki["mcp"] = _biztos(lambda: mcp_sorok(*mcp), "MCP")
        csop, maradek = mcp_csoportok(mcp[0]) if mcp[0] else ([], 0)
        rovid["mcp"] = (f"{len(mcp[0])} eszköz ({mcp[1].split(' (')[0]}): "
                        + ", ".join(f"{p}_* {d}" for p, d in csop[:6]) + f", és {maradek} más") if mcp[0] else "—"
    gyujt("csatornak", csatorna_adat)
    gyujt("skillek", lambda: skill_adat(szemelyes=szemelyes))
    gyujt("kapcsolok", kapcsolo_adat)
    gyujt("jovahagyas", lambda: jovahagyas_adat(e_adat))
    gyujt("elesitesek", lambda: elesites_adat(kv=kv, env=env, git=git, szemelyes=szemelyes))
    osszes = [
        f"SIABOT — KÉPESSÉGLAP (gépi, a futó kódból: {most:%Y-%m-%d %H:%M}, Budapest)",
        IDENTITAS,
        f"Élesítés: {rovid.get('elesitesek', '—')}",
        f"Ügynökök: {rovid.get('ugynokok', '—')}",
        f"Eszközök: {rovid.get('eszkozok', '—')}",
        f"Webes Claude (MCP): {rovid.get('mcp', '—')}",
        f"Csatornák: {rovid.get('csatornak', '—')}",
        f"Skillek: {rovid.get('skillek', '—')}",
        f"Kapcsolók: {rovid.get('kapcsolok', '—')}",
        f"Jóváhagyás: {rovid.get('jovahagyas', '—')}",
        "A Hermes-átvétel (12-02): skill-tár és kurátor, tartós memória (Rólad / Jegyzetek), tanulókör, megállási kapu, "
        "munkasor, napi javaslatok, cron-rend, padló. Faber: önfejlesztő, két kapuval. Venice: prompt-gyorsítótár és "
        "eszköz-lábnyom. Az állapotuk a Kapcsolók szakaszban, élőben.",
        "Részletek: kepessegek(resz=\"ugynokok\" | \"eszkozok\" | \"mcp\" | \"csatornak\" | \"skillek\" | \"kapcsolok\" | "
        "\"jovahagyas\" | \"elesitesek\" | \"teljes\"), a hosszú szakasz lapozható (oldal=2).",
    ]
    return {"osszefoglalo": osszes, **{k: ki[k] for k in RESZEK if k in ki}}


def szoveg(lap: dict[str, list[str]], resz: str = "osszefoglalo", oldal: int = 1) -> str:
    """A lap szövege: egy szakasz, vagy minden („teljes”), `OLDAL_SOR` soros oldalakra vágva."""
    resz = resz if resz in RESZEK or resz == "teljes" else "osszefoglalo"
    if resz == "teljes":
        sorok = [s for k in RESZEK if k in lap for s in ([f"## {RESZEK[k]}"] + lap[k] + [""])]
    else:
        sorok = [f"## {RESZEK[resz]}"] + lap.get(resz, ["(nincs adat)"])
    while sorok and not sorok[-1]:
        sorok.pop()
    oldalak = max(1, -(-len(sorok) // OLDAL_SOR))
    try:
        oldal = min(max(1, int(oldal or 1)), oldalak)
    except (TypeError, ValueError):
        oldal = 1
    ki = sorok[(oldal - 1) * OLDAL_SOR: oldal * OLDAL_SOR]
    if oldalak > 1:
        ki.append(f"— {oldal}/{oldalak}. oldal" + (f"; folytatás: kepessegek(resz=\"{resz}\", oldal={oldal + 1})"
                                                    if oldal < oldalak else ""))
    return "\n".join(ki)


async def hiv(args: dict, *, keszlet=None, get_db=None, modell: str = "") -> str:
    """A `kepessegek` eszköz. `keszlet`: az eszközlistát adó korutin-függvény (a Feldwebelé: `_eszkozkeszlet`).
    `modell`: a hívó kör modellje — nem-Claude modell a Kommandant saját neveit nem kapja meg. Sosem dob."""
    try:
        import futar_kliens
        szemelyes = futar_kliens.claude_modell(modell)
        nevek: list[str] | None = None
        if keszlet is not None:
            try:
                nevek = [t["function"]["name"] for t in await keszlet()]
            except Exception as e:  # noqa: BLE001
                logger.warning("képességlap: az eszközkészlet nem olvasható: %s", e)
        mcp = await mcp_nevek()
        lap = await asyncio.to_thread(szakaszok, eszkoz_nevek=nevek, mcp=mcp, get_db=get_db, szemelyes=szemelyes)
        a = args if isinstance(args, dict) else {}
        return szoveg(lap, str(a.get("resz") or "osszefoglalo"), a.get("oldal") or 1)
    except Exception as e:  # noqa: BLE001
        logger.exception("képességlap: hiba")
        return json.dumps({"error": f"a képességlap most nem állt össze: {type(e).__name__}: {str(e)[:200]}"},
                          ensure_ascii=False)
