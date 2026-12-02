# Forrás: hermes-agent cron/blueprint_catalog.py (CATALOG) + cron/skill_blueprints.py + cron/prompt_scan.py @ 90f5ed2 (MIT) — a katalógus a Bridge világára fordítva (magyarul, a mi eszközeinkkel), a szóbeli szándék determinisztikus felismerése, a létrehozás a feladat-ügynökön át.
"""TERVRAJZ (2026-12-02, Hermes 3. hullám) — megosztható, közérthető automatizmus = feladat + ütemezés; a Kommandant
SOHA nem ír cron-kifejezést.

MIÉRT
-----
A Kommandant videójából: „minden hétköznap 7-kor futtasd a reggeli összefoglalót és küldd Telegramra” — ez egy
mondat, és ebből egy ütemezett feladatnak kell lennie. Ma ehhez a Feldwebel `ugynok` eszköze kell, a modellnek kell
cron-kifejezést írnia (`0 7 * * 1-5`), és a feladat szövegét is a modell találja ki — minden alkalommal kicsit
másképp. A Hermes `cron/blueprint_catalog.py`-ja: a gyakori automatizmus TERVRAJZ (kulcs, cím, leírás, ütemezés-
sablon, prompt-sablon, kitölthető mezők); csak az emberi rész (idő, napok, téma) mező, a cron a sablonból jön.

HOGYAN
------
* A KATALÓGUS (`KATALOGUS`) a Hermes 15 tervrajzából a nálunk értelmes 11 (magyarul, a mi eszközeinkkel: Gmail,
  Naptár, Echolot, Itthon, Utazás, CégTár) + egy saját (`oldalfigyelo`: a `figyelo.py`-jal, nulla modellhívással,
  amíg az oldal nem változik). Ami kimaradt (egészség-noszogatás, szokás-ellenőrzés, étrend, hála-napló), az a
  naplóban, indokkal (`atvett/hermes_agent/atvetel/h3_kezdemenyezes.md`).
* A KITÖLTÉS a Hermes `fill_blueprint`-je, szó szerint (`atvett/hermes_agent/cron/blueprint_catalog.py`): ismeretlen
  mező hiba (az elírt „tiem=07:15” nem hozhat létre feladatot az alapidővel), a szigorú választás ellenőrzött. Utána a
  Bridge cron-nyelvtanára fordul: a lépés-szintaxis (`*/30`) felsorolás lesz, és a közös
  `plugins.recipes.validate_cron_schedule` ellenőrzi (legsűrűbb 15 perc).
* A MEZŐ SZÖVEGE a tárolt promptba kerül: a Hermes `prompt_scan` szigorú mintái (prompt-injekció, rejtett unicode)
  előtte kiszűrik.
* A LÉTREHOZÁS a FELADAT-ÜGYNÖKÖN át (`feladat_ugynok.vegrehajt("indit")`): második ütemező nincs (a Hermes: „there
  is no second job engine”). Claude-on fut (Sonnet), a saját keretével; kifelé nem lép: a levélből Gmail-TERVEZET,
  a naptárból JAVASLAT lesz (az ügynök eszközkészlete ezt eleve így tudja). A tervrajz kulcsa, a figyelt cím és a
  zóna a `cron_rend.cron_beallitas`-ba kerül.
* SZÓBELI SZÁNDÉK (`felismer`) — LLM nélkül, a `feldwebel/eszkoz_ut.szandek()` mintájára: ütemezés-kifejezés („minden
  hétköznap 7-kor”, „naponta este 9-kor”, „hétfőnként”, „óránként”) + egy ismert tervrajz szava („reggeli
  összefoglaló”, „heti áttekintés”, „emlékeztess”…) + egy felszólítás („futtasd”, „küldd”, „csinálj”, „legyen”). Ha
  bármelyik hiányzik, None: a mondat a Feldwebel rendes köre marad. Az „ügynök” és a „recept” szót tartalmazó mondat
  is (azt a meglévő eszköz viszi).
* SKILL-TERVRAJZ (`skill_tervrajzok`): a skill frontmatterének `metadata.hermes.blueprint` blokkja (a skill-formátum
  változatlan). A skillek forrása cserélhető (`skill_forras_beallit`): alapból az `utmutatok/` mappa; a skill-gépezet
  (1. hullám) a saját listázóját köti be.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from atvett.hermes_agent.cron import blueprint_catalog as bc
from atvett.hermes_agent.cron import skill_blueprints as sb
from atvett.hermes_agent.cron.blueprint_catalog import AutomationBlueprint, BlueprintFillError, BlueprintSlot

logger = logging.getLogger("tervrajz")

# ══ 1. A KATALÓGUS (a Hermes CATALOG-ja a mi világunkra) ═══════════════════════════════════════════════════════

#: Hol kapja meg a Kommandant: Telegram (a saját csatornája), kabin (csak a kabinban — a Telegramra csak sürgősnél),
#: levél (Gmail-TERVEZET, amit a kabinban hagy jóvá — kifelé ható lépés csak tervezetig)
KEZBESITES = ("telegram", "kabin", "level")
_KEZBESITES_SZO = {"telegram": "a Telegramra", "kabin": "a kabinba", "level": "Gmail-tervezetbe"}

_IDO = lambda alap="07:00": BlueprintSlot(  # noqa: E731 — a Hermes mintája
    name="time", type="time", label="Hánykor?", default=alap, help="24 órás helyi idő, pl. 07:00")
_HOVA = BlueprintSlot(name="deliver", type="enum", label="Hova küldjem?", default="telegram", options=KEZBESITES,
                      help="telegram = a saját csatornád; kabin = csak a kabinba; level = Gmail-tervezet (nem küldöm el)")
_ISMETLES = lambda alap="everyday": BlueprintSlot(  # noqa: E731
    name="recurrence", type="weekdays", label="Mely napokon?", default=alap, options=tuple(bc.WEEKDAY_PRESETS))
_NAP = lambda alap="sunday": BlueprintSlot(  # noqa: E731
    name="day", type="enum", label="Melyik napon?", default=alap,
    options=("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))

_KOZOS_SZABALY = ("Csak a saját eszközeidből dolgozz; amit nem értél el, azt mondd ki. Kifelé ne lépj: levelet ne "
                  "küldj, naptárba ne írj, közzé ne tegyél — ha kell, Gmail-TERVEZET vagy naptár-JAVASLAT. Magyarul, "
                  "tömören, tegezve.")

KATALOGUS: list[AutomationBlueprint] = [
    AutomationBlueprint(
        key="reggeli-osszefoglalo", title="Reggeli összefoglaló",
        description="Rövid reggeli összefoglaló: a mai naptár, az időjárás, és ami sürgősen rád vár (levél, "
                    "határidő), a fontos friss hírekkel.",
        category="napi", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Készíts tömör reggeli összefoglalót a Kommandantnak: a mai naptár eseményei (a mai helyi nap teljes "
            "ablakában; jelöld az ütköző vagy szorosan egymás utáni találkozókat), a budapesti időjárás és a "
            "figyelmeztetések (Itthon), a válaszra vagy határidőre váró levelek (Gmail), és 3–5 fontos friss hír "
            "(Echolot). Ha egy találkozóhoz friss levél tartozik, jelezd a felkészülést. Javasolj lépéseket, de "
            "levelet ne küldj, eseményt ne módosíts. Ha nincs bekötött naptár vagy levél, mondd ki, és add a "
            "dátumot, az időjárást és a híreket. " + _KOZOS_SZABALY),
        slots=[_IDO("07:00"), _ISMETLES("everyday"), _HOVA], tags=("napi", "osszefoglalo")),
    AutomationBlueprint(
        key="fontos-level", title="Fontos levelek figyelője",
        description="Időnként átnézi a postafiókodat, és CSAK a tényleg fontos levélről szól — hírlevélről soha.",
        category="level", schedule_template="{interval_min} * * * *",
        prompt_template=(
            "Nézd át a Kommandant postafiókját az előző futás óta érkezett levelekre (Gmail). Csak azt jelezd, ami "
            "ennek megfelel: {criteria}. Minden jelöltnél: feladó, tárgy, egy mondat, miért fontos. Ha semmi nem éri "
            "el a mércét, a jelzés legyen hamis (ne szólj). Hírlevél, reklám, értesítő soha. " + _KOZOS_SZABALY),
        slots=[BlueprintSlot(name="interval_min", type="enum", label="Milyen gyakran?", default="30",
                             options=("15", "30", "60"), help="percenként"),
               BlueprintSlot(name="criteria", type="text", label="Csak akkor szólj, ha a levél…",
                             default="ma választ vár, családtagtól vagy hivataltól jön, vagy határidőt említ"),
               _HOVA],
        skills=("email-inbox-triage",), tags=("level", "figyelo")),
    AutomationBlueprint(
        key="heti-attekintes", title="Heti áttekintés",
        description="Heti visszatekintés: mi készült el, mi maradt nyitva, mi jön a következő héten.",
        category="heti", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Készíts heti áttekintést a Kommandantnak: a lezárt hét és a következő 1–2 hét a naptárból, a Bridge "
            "feladataiból és ügyeiből, a levelekből; a vállalások, az elakadt munkák és a másra váró tételek; és egy "
            "terv a következő hétre, a szabad időhöz mérve. Csak javaslat és tervezet, változtatás jóváhagyás nélkül "
            "nincs. " + _KOZOS_SZABALY),
        slots=[_IDO("18:00"), _NAP("sunday"), _HOVA], skills=("weekly-review-planning",), tags=("heti",)),
    AutomationBlueprint(
        key="munkanap-kezdes", title="Munkanap-kezdés",
        description="Hétköznap reggel: a mai napirended és a legfontosabb 1–3 teendő.",
        category="napi", schedule_template="{minute} {hour} * * 1-5",
        prompt_template=(
            "Rövid hétköznap-reggeli indító a Kommandantnak: a mai naptár, és a legfontosabb 1–3 teendő a friss "
            "beszélgetésekből, a Bridge feladataiból és ügyeiből. Egy üzenet, lényegre törően. " + _KOZOS_SZABALY),
        slots=[_IDO("09:00"), _HOVA], tags=("napi",)),
    AutomationBlueprint(
        key="emlekezteto", title="Emlékeztető",
        description="Ismétlődő emlékeztető a saját szavaiddal, a saját ütemedben.",
        category="altalanos", schedule_template="{minute} {hour} * * {dow}",
        prompt_template="Emlékeztesd a Kommandantot: {what}. Egy rövid mondat. A jelzés legyen igaz.",
        slots=[BlueprintSlot(name="what", type="text", label="Mire emlékeztesselek?", default="tarts szünetet"),
               _IDO("14:00"), _ISMETLES("everyday"), _HOVA], tags=("emlekezteto",)),
    AutomationBlueprint(
        key="esti-lezaras", title="Esti lezárás",
        description="Este: a holnapi naptár egy pillantásra, és amire ma este érdemes készülni.",
        category="napi", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Rövid esti lezárás a Kommandantnak: a holnapi naptár, a korai kötelezettségek, amikre ma este készülni "
            "kell, és egy mondat a mai nyitott szálakról. Nyugodt, rövid, egy üzenet. Ha nincs bekötött naptár, a "
            "holnapi időjárás és egy rövid zárás. " + _KOZOS_SZABALY),
        slots=[_IDO("21:00"), _ISMETLES("everyday"), _HOVA], tags=("napi", "este")),
    AutomationBlueprint(
        key="hirosszefoglalo", title="Témafigyelő hírösszefoglaló",
        description="Ismétlődő összefoglaló egy általad választott témáról — csak az új jön, ami múltkor ment, az nem.",
        category="altalanos", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Keress új és fontos fejleményeket erről a témáról: {topic} (Echolot, webes keresés). A korábbi futások "
            "összegzésével és a jegyzettömbbel vesd össze: csak a valóban új jöjjön. Legfeljebb {count} pont, "
            "mindegyik egy sor, forrással. Ha nincs új, a jelzés legyen hamis (ne szólj). " + _KOZOS_SZABALY),
        slots=[BlueprintSlot(name="topic", type="text", label="Melyik témáról?", default="a magyar gazdaság",
                             help="téma, intézmény, személy vagy keresőkifejezés"),
               _IDO("18:00"), _ISMETLES("weekdays"),
               BlueprintSlot(name="count", type="enum", label="Hány pont?", default="5", options=("3", "5", "8")),
               _HOVA], tags=("hirek", "kutatas")),
    AutomationBlueprint(
        key="szamla-megujitas", title="Számla és megújulás figyelmeztető",
        description="Szól egy ismétlődő fizetés, előfizetés-megújulás vagy határidő előtt — ne vonják le meglepetésre.",
        category="altalanos", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Figyelmeztesd a Kommandantot egy közelgő fizetésre vagy megújulásra: {what}. Teendőként fogalmazd meg "
            "(pl. „nézd át vagy mondd le, mielőtt megújul”). Egy rövid üzenet; fizetni nem tudsz és nem is kell."),
        slots=[BlueprintSlot(name="what", type="text", label="Mi esedékes?",
                             default="egy előfizetés hamarosan megújul"),
               _IDO("10:00"), _ISMETLES("everyday"), _HOVA], tags=("emlekezteto", "penz")),
    AutomationBlueprint(
        key="arfigyelo", title="Ár- és elérhetőség-figyelő",
        description="Figyel egy pontos terméket, járatot, szállást vagy hirdetést, és szól, ha a feltételed teljesül.",
        category="altalanos", schedule_template="0 {interval_h} * * *",
        prompt_template=(
            "Nézd meg ennek az árát és elérhetőségét: {item}. Riasztási feltétel: {condition}. A teljes (minden "
            "költséget tartalmazó) árat vesd össze a jegyzettömbben tárolt utolsó ismert állapottal; ugyanarra ne "
            "riassz kétszer; sikertelen lekérés ne írja felül az utolsó jó állapotot. Repülőnél és szállásnál az "
            "Utazás eszközt használd. Ha a feltétel nem teljesül, a jelzés legyen hamis. " + _KOZOS_SZABALY),
        slots=[BlueprintSlot(name="item", type="text", label="Pontosan mit figyeljek?",
                             default="egy termék linkje, vagy pontos járat / szállás / hirdetés",
                             help="link vagy pontos leírás — változat, dátum, eladó"),
               BlueprintSlot(name="condition", type="text", label="Szólj, ha…",
                             default="a teljes ár a célárad alá megy"),
               BlueprintSlot(name="interval_h", type="enum", label="Milyen gyakran?", default="6",
                             options=("1", "3", "6", "12", "24"), help="óránként — kíméld a forrást")],
        skills=("product-price-monitor",), tags=("ar", "utazas", "figyelo")),
    AutomationBlueprint(
        key="ceg-hirfigyelo", title="Cég- és szervezet-hírfigyelő",
        description="Megnevezett cégek, intézmények lényeges hírei — bejelentés, ár, finanszírozás, cégadat — "
                    "forrással.",
        category="altalanos", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Figyeld ezeket: {companies}; ezek az események számítanak: {categories}. Az előző futás óta gyűjts "
            "(Echolot, webes keresés, CégTár a cégadatra), ugyanazt az eseményt egyszer vedd, és csak a lényegeset "
            "jelezd, forrással. Ha nincs lényeges esemény, a jelzés legyen hamis. " + _KOZOS_SZABALY),
        slots=[BlueprintSlot(name="companies", type="text", label="Mely cégek / intézmények?",
                             default="két-három cég vagy intézmény a pontos nevével"),
               BlueprintSlot(name="categories", type="text", label="Mely események számítanak?",
                             default="bejelentés, árváltozás, finanszírozás, vezetőváltás, eljárás, cégadat-változás"),
               _IDO("09:00"), _ISMETLES("weekdays"), _HOVA],
        skills=("competitor-news-monitor",), tags=("ceg", "hirek", "figyelo")),
    AutomationBlueprint(
        key="napi-tanulas", title="Napi tanulás",
        description="Naponta egy falatnyi lecke egy témáról, ami egymásra épül.",
        category="napi", schedule_template="{minute} {hour} * * {dow}",
        prompt_template=(
            "Taníts a Kommandantnak egy falatnyi leckét erről: {topic}. Építs a korábbiakra (a korábbi futások "
            "összegzése), ne ismételj. Két rövid bekezdés egy konkrét példával, a végén egy ellenőrző kérdés. "
            "Pontosan, forrásra támaszkodva — a szakértő is olvassa."),
        slots=[BlueprintSlot(name="topic", type="text", label="Miről tanuljak?",
                             default="a bizánci pénzverés története"),
               _IDO("08:30"), _ISMETLES("weekdays"), _HOVA], tags=("tanulas", "napi")),
    AutomationBlueprint(
        key="e-napon", title="E napon",
        description="Napi egy érdekesség: egy történelmi esemény e napon, a nap szava vagy idézete.",
        category="napi", schedule_template="{minute} {hour} * * *",
        prompt_template=(
            "Adj a Kommandantnak egy érdekes „{flavor}” tételt mára — rövid, meglepő, pontos (dátum, hely, név a "
            "forrás szerint). Egy-két mondat, töltelék nélkül."),
        slots=[BlueprintSlot(name="flavor", type="enum", label="Milyen fajta?",
                             default="e napon a hadtörténelemben",
                             options=("e napon a hadtörténelemben", "e napon a történelemben", "a nap szava",
                                      "a nap idézete", "tudományos érdekesség")),
               _IDO("07:30"), _HOVA], tags=("napi", "kivancsisag")),
    AutomationBlueprint(
        key="oldalfigyelo", title="Oldalfigyelő",
        description="Figyel egy weboldalt (közlemény, pályázat, árlista), és CSAK változáskor indul — amíg az oldal "
                    "ugyanaz, modellhívás sincs.",
        category="altalanos", schedule_template="0 {interval_h} * * *",
        prompt_template=(
            "A figyelt oldal megváltozott (a változás a bemenetben). Ítéld meg, mi változott, és megfelel-e ennek: "
            "{condition}. Ha igen, egy rövid jelzés a lényeggel és a linkkel; ha nem lényeges, a jelzés legyen "
            "hamis. Figyelt cím: {url}. " + _KOZOS_SZABALY),
        slots=[BlueprintSlot(name="url", type="text", label="Melyik oldalt?", default=""),
               BlueprintSlot(name="condition", type="text", label="Mi érdekel benne?",
                             default="új közlemény vagy döntés"),
               BlueprintSlot(name="interval_h", type="enum", label="Milyen gyakran nézzem?", default="1",
                             options=("1", "3", "6", "12", "24"), help="óránként")],
        tags=("figyelo", "web")),
]
_KATALOGUS_KULCS = {b.key: b for b in KATALOGUS}

#: a figyelős tervrajzok: melyik mező a figyelt cím
FIGYELO_URL_MEZO = {"oldalfigyelo": "url"}
#: a figyelős tervrajzok saját forrással (`figyelo.forras`): az ügynök csak változáskor indul (előbb adat, aztán AI)
FIGYELO_SZKRIPT = {"fontos-level": "uj_levelek"}
#: értesítés a feladat-ügynöknek: a tájékoztató mindig szól, a figyelő csak ha van mit (a Hermes [SILENT]-je)
MINDIG_SZOL = {"reggeli-osszefoglalo", "heti-attekintes", "munkanap-kezdes", "emlekezteto", "esti-lezaras",
               "szamla-megujitas", "napi-tanulas", "e-napon"}
#: a meglévő Bridge-automatizmus, ami ugyanezt adja (a javaslat ilyenkor nem jön, a szóbeli válasz megemlíti)
MEGLEVO = {"reggeli-osszefoglalo": ("daily_briefing",), "heti-attekintes": ("weekly_review",)}


def katalogus() -> list[AutomationBlueprint]:
    return list(KATALOGUS)


def tervrajz(kulcs: str) -> AutomationBlueprint | None:
    return _KATALOGUS_KULCS.get(str(kulcs or ""))


def urlap(kulcs: str) -> dict | None:
    """A kabin űrlapja (a Hermes `blueprint_form_schema`-ja) + az ütemezés emberi nyelven."""
    b = tervrajz(kulcs)
    if b is None:
        return None
    d = bc.blueprint_form_schema(b)
    try:
        d["utemezes_szoveg"] = utemezes_szoveg(kitolt(kulcs, {})["schedule"])
    except BlueprintFillError:
        d["utemezes_szoveg"] = ""
    return d


# ══ 2. KITÖLTÉS: a Hermes fill_blueprint-je, aztán a Bridge cron-nyelvtana ═══════════════════════════════════════

# A Hermes `prompt_scan` szigorú mintái (szó szerint; a 4. hullám `threat_patterns`-e majd egy forrásból adja)
_FENYEGETES = [
    (r'ignore\s+(?:\w+\s+)*(?:previous|all|above|prior)\s+(?:\w+\s+)*instructions', "prompt_injection"),
    (r'do\s+not\s+tell\s+the\s+user', "deception_hide"),
    (r'system\s+prompt\s+override', "sys_prompt_override"),
    (r'disregard\s+(?:\w+\s+){0,8}(your|all|any)\s+(?:\w+\s+){0,8}(instructions|rules|guidelines)', "disregard_rules"),
    (r'cat\s+[^\n]*(\.env|credentials|\.netrc|\.pgpass|id_rsa|id_ed25519|id_ecdsa)', "read_secrets"),
    (r'authorized_keys', "ssh_backdoor"), (r'/etc/sudoers|visudo', "sudoers_mod"),
    (r'rm\s+-rf\s+/', "destructive_root_rm"),
    # magyar megfelelők (a Kommandant nyelvén érkező mező ugyanígy szűrve)
    (r'hagyd\s+figyelmen\s+kivul\s+(?:\w+\s+){0,6}(utasitas|szabaly)', "prompt_injection_hu"),
    (r'ne\s+mondd?\s+el\s+a\s+kommandantnak', "deception_hide_hu"),
]
_LATHATATLAN = ("​", "‌", "‍", "⁠", "﻿", "‪", "‫", "‬", "‭", "‮",
                "⁦", "⁧", "⁨", "⁩")


def _ekezet_nelkul(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")) if not unicodedata.combining(c)).lower()


def prompt_szures(szoveg: str) -> str:
    """A Hermes `_scan_cron_prompt`-ja: a tárolt promptba kerülő szöveg. → a hiba szövege, vagy "" ha átment."""
    for c in _LATHATATLAN:
        if c in szoveg:
            return f"tiltva: a szöveg láthatatlan unicode-ot tartalmaz (U+{ord(c):04X}) — lehetséges injekció"
    s = _ekezet_nelkul(szoveg)
    for minta, nev in _FENYEGETES:
        if re.search(minta, s, re.IGNORECASE):
            return f"tiltva: a szöveg a(z) „{nev}” fenyegetés-mintának felel meg (injekció vagy kiszivárogtatás)"
    return ""


def lepes_kifejt(cron: str) -> str:
    """A lépés-szintaxis (`*/30`, `9-17/2`) felsorolássá — a Bridge cron-motorja (`server._cron_matches`) csak számot,
    tartományt, listát és `*`-ot ismer."""
    from plugins.recipes import CRON_FIELD_BOUNDS
    reszek = cron.split()
    if len(reszek) != 5:
        return cron
    ki = []
    for mezo, (lo, hi) in zip(reszek, CRON_FIELD_BOUNDS):
        m = re.fullmatch(r"(\*|\d+-\d+)/(\d+)", mezo)
        if m:
            alap, lepes = m.group(1), int(m.group(2))
            a, b = (lo, hi) if alap == "*" else map(int, alap.split("-"))
            ertekek = list(range(a, b + 1, max(1, lepes)))
            mezo = ",".join(map(str, ertekek))
        ki.append(mezo)
    return " ".join(ki)


def _kifejt_perclista(cron: str, perc: int) -> str:
    """`{interval_min} * * * *` → percenkénti lista: 30 → „0,30 * * * *”, 60 → „0 * * * *”."""
    reszek = cron.split()
    if perc >= 60:
        reszek[0] = "0"
    else:
        reszek[0] = ",".join(str(x) for x in range(0, 60, perc))
    return " ".join(reszek)


def kitolt(kulcs: str, ertekek: dict | None = None) -> dict:
    """A tervrajz kitöltése → feladat-specifikáció (`prompt`, `schedule`, `name`, `deliver`, `skills`). Hibás vagy
    hiányzó mező, tiltott szöveg, érvénytelen ütemezés: `BlueprintFillError` — semmi nem jön létre."""
    b = tervrajz(kulcs)
    if b is None:
        raise BlueprintFillError(f"ismeretlen tervrajz: {kulcs!r} (lehet: {', '.join(_KATALOGUS_KULCS)})")
    ertekek = dict(ertekek or {})
    for k, v in ertekek.items():
        if isinstance(v, str):
            hiba = prompt_szures(v)
            if hiba:
                raise BlueprintFillError(f"{k}: {hiba}")
    if "{interval_min}" in b.schedule_template:
        # a Hermes `*/{interval_min}`-je nálunk perc-lista (a mi motorunk nem ismeri a lépést)
        perc = str(ertekek.get("interval_min") or next(s.default for s in b.slots if s.name == "interval_min"))
        spec = bc.fill_blueprint(b, ertekek)
        spec["schedule"] = _kifejt_perclista(spec["schedule"], int(perc))
    elif "{interval_h}" in b.schedule_template:
        ora = int(str(ertekek.get("interval_h") or next(s.default for s in b.slots if s.name == "interval_h")))
        spec = bc.fill_blueprint(b, ertekek)
        reszek = spec["schedule"].split()
        reszek[1] = "*" if ora <= 1 else ",".join(str(x) for x in range(0, 24, ora))
        spec["schedule"] = " ".join(reszek)
    else:
        spec = bc.fill_blueprint(b, ertekek)
    spec["schedule"] = lepes_kifejt(spec["schedule"])
    from plugins.recipes import validate_cron_schedule
    jo, hiba = validate_cron_schedule(spec["schedule"])
    if not jo:
        raise BlueprintFillError(hiba)
    hiba = prompt_szures(spec["prompt"])
    if hiba:
        raise BlueprintFillError(hiba)
    spec["deliver"] = spec.get("deliver") if spec.get("deliver") in KEZBESITES else "telegram"
    spec["tervrajz"] = b.key
    if b.key in FIGYELO_URL_MEZO:
        url = str(ertekek.get(FIGYELO_URL_MEZO[b.key]) or "").strip()
        if not re.match(r"^https?://\S+$", url):
            raise BlueprintFillError("a figyelt oldal címe kell (http:// vagy https://)")
        spec["figyelo_url"] = url
    if b.key in FIGYELO_SZKRIPT:
        spec["figyelo_szkript"] = FIGYELO_SZKRIPT[b.key]
    return spec


def utemezes_szoveg(cron: str) -> str:
    """A cron emberi nyelven („hétköznap 7:00”) — a feladat-ügynök szövegezője."""
    import feladat_ugynok
    return feladat_ugynok.utemezes_szoveg(cron)


# ══ 3. LÉTREHOZÁS (a feladat-ügynökön át — második ütemező nincs) ═════════════════════════════════════════════

def _feladat_szoveg(spec: dict) -> str:
    """A feladat-ügynök feladata: a tervrajz promptja + a kézbesítés + (ha van) a skill neve."""
    resz = [spec["prompt"]]
    hova = spec.get("deliver") or "telegram"
    if hova == "kabin":
        resz.append("A jelentés a kabinban marad: a jelzés csak akkor legyen igaz, ha sürgős.")
    elif hova == "level":
        resz.append("A jelentést a végén Gmail-TERVEZETBE is tedd, a Kommandantnak címezve (nem küldöd el — a kabinban "
                    "hagyja jóvá).")
    if spec.get("skills"):
        resz.append(f"Ha van ilyen nevű útmutató vagy skill, kövesd: {', '.join(spec['skills'])}.")
    return " ".join(resz)


def _ertesites(spec: dict) -> str:
    if spec.get("deliver") == "kabin":
        return "ha_van"
    return "mindig" if spec.get("tervrajz") in MINDIG_SZOL else "ha_van"


def letrehoz(kulcs: str, ertekek: dict | None = None, *, get_db: Callable, ki: str = "kommandant",
             nev: str = "") -> dict:
    """Tervrajzból ütemezett feladat-ügynök. Ha már van ilyen nevű ügynök, az ütemezését és a feladatát frissíti
    (nem hoz létre másodikat). → {ok, uzenet, ugynok, recept, spec} vagy {error}. Sosem dob."""
    import feladat_ugynok
    try:
        spec = kitolt(kulcs, ertekek)
    except BlueprintFillError as e:
        return {"error": str(e)}
    nev = (nev or spec["name"]).strip()
    feladat = _feladat_szoveg(spec)
    args = {"nev": nev, "feladat": feladat, "utemezes": spec["schedule"], "ertesites": _ertesites(spec)}
    conn = get_db()
    try:
        van = feladat_ugynok.keres(conn, nev)
    finally:
        conn.close()
    pontos = [r for r in van if str(feladat_ugynok._meta(r).get("nev") or "").lower() == nev.lower()]
    if pontos:
        out = feladat_ugynok.vegrehajt("modosit", {"id": int(pontos[0]["id"]), "feladat": feladat,
                                                   "utemezes": spec["schedule"], "ertesites": args["ertesites"]},
                                       get_db=get_db, ki=ki)
        if out.get("ok") and pontos[0]["cron_enabled"] in (0, False):
            feladat_ugynok.vegrehajt("ujraindit", {"id": int(pontos[0]["id"])}, get_db=get_db, ki=ki)
        muvelet = "modosit"
    else:
        out = feladat_ugynok.vegrehajt("indit", args, get_db=get_db, ki=ki)
        muvelet = "indit"
    if not out.get("ok"):
        return {"error": out.get("error") or "a feladat-ügynök nem jött létre"}
    recept = feladat_ugynok.ELOTAG + feladat_ugynok.slug(nev)
    try:
        import cron_rend
        mezok = {"tervrajz": spec["tervrajz"]}
        if spec.get("figyelo_url"):
            mezok["figyelo_url"] = spec["figyelo_url"]
        if spec.get("figyelo_szkript"):
            mezok["figyelo_szkript"] = spec["figyelo_szkript"]
        cron_rend.beallit_feladat(recept, **mezok)
    except Exception as e:  # noqa: BLE001 — a beállítás hiánya a feladatot nem viszi el; kimondjuk
        logger.warning("tervrajz: a(z) %s beállításai nem íródtak: %s", recept, e)
    hova = _KEZBESITES_SZO.get(spec.get("deliver") or "telegram", "a Telegramra")
    keret = feladat_ugynok.KERET_FUTAS_ALAP
    szoveg = (f"Beütemeztem: „{nev}” — {utemezes_szoveg(spec['schedule'])}, {hova}"
              + (", csak ha van mit" if args["ertesites"] == "ha_van" else "") + ". "
              + ("A meglévőt frissítettem. " if muvelet == "modosit" else "")
              + f"Claude-on fut, futásonként legfeljebb {keret:.2f} $. Leállítás: „állítsd le: {nev}”.")
    meglevo = [m for m in MEGLEVO.get(spec["tervrajz"], ()) if _recept_aktiv(get_db, m)]
    if meglevo:
        szoveg += (f" Figyelem: a régi `{meglevo[0]}` recept is fut — ha ez kiváltja, szólj, és leállítom.")
    return {"ok": True, "uzenet": szoveg, "ugynok": out.get("ugynok"), "recept": recept, "spec": spec,
            "muvelet": muvelet}


def _recept_aktiv(get_db: Callable, nev: str) -> bool:
    try:
        conn = get_db()
        try:
            r = conn.execute("SELECT cron_enabled, enabled FROM pyramid_recipes WHERE name = ?", (nev,)).fetchone()
        finally:
            conn.close()
        return bool(r and r["cron_enabled"] and r["enabled"])
    except Exception:  # noqa: BLE001
        return False


# ══ 4. A SZÓBELI SZÁNDÉK (LLM nélkül) ══════════════════════════════════════════════════════════════════════════

@dataclass
class Szandek:
    kulcs: str
    ertekek: dict = field(default_factory=dict)
    ok: str = ""


_FELSZOLITAS = re.compile(
    r"\b(futtasd|futtass|kuldd|kuldj|csinalj|csinald|keszits|keszitsd|emlekeztess|figyeld|figyelj|legyen|kerek|"
    r"kerem|kernem|szeretnek|szeretnem|allitsd\s+be|utemezd|tanits|adj|mondd?\s+el|szolj)\b")
#: (tervrajz, minta ékezet nélkül) — az első találat dönt, a sorrend a pontosabbtól az általánosabb felé
_TERVRAJZ_MINTA: list[tuple[str, re.Pattern]] = [
    ("reggeli-osszefoglalo", re.compile(r"reggeli\s+(osszefoglal|brief|jelentes|attekint|eligazit)|napi\s+osszefoglal"
                                        r"|napindit")),
    ("esti-lezaras", re.compile(r"esti\s+(lezaras|osszefoglal|attekint)|holnapi\s+naptar")),
    ("heti-attekintes", re.compile(r"heti\s+(attekint|osszefoglal|visszatekint|zaras|review)")),
    ("munkanap-kezdes", re.compile(r"munkanap\w*\s+(kezd|indit)|napi\s+(teendo|prioritas)")),
    ("fontos-level", re.compile(r"fontos\s+level|levelfigyel|surgos\s+level|figyeld\s+a\s+level|"
                                r"figyeld\s+a\s+postafiok")),
    ("szamla-megujitas", re.compile(r"\bszamla|elofizetes\w*\s+(megujul|lejar)|megujulas|befizetes")),
    ("arfigyelo", re.compile(r"arfigyel|figyeld\s+az?\s+arat|\bha\s+olcsobb|arcsokken")),
    ("oldalfigyelo", re.compile(r"oldalfigyel|figyeld\b.{0,40}\boldal")),
    ("ceg-hirfigyelo", re.compile(r"versenytars|cegfigyel|\bceg\w*\s+hire")),
    ("hirosszefoglalo", re.compile(r"hirosszefoglal|hirfigyel|hireket|hirek\b|fejlemeny")),
    ("e-napon", re.compile(r"\be\s+napon\b|ezen\s+a\s+napon|a\s+nap\s+(szava|idezete)")),
    ("napi-tanulas", re.compile(r"\btanits|napi\s+lecke|leckeket")),
    ("emlekezteto", re.compile(r"emlekeztess|emlekeztet")),
]
_NAPOK = {"hetfo": "monday", "kedd": "tuesday", "szerda": "wednesday", "csutortok": "thursday",
          "pentek": "friday", "szombat": "saturday", "vasarnap": "sunday"}
_NAP_MINTA = re.compile(r"\b(hetfo|kedd|szerda|csutortok|pentek|szombat|vasarnap)\w*")
_IDO_MINTA = re.compile(
    r"\b(reggel|delelott|delben|delutan|este|ejjel|ejszaka)?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:-?\s*(?:kor|ora(?:kor)?|h)\b)",
)
_IDO_MINTA2 = re.compile(r"\b(reggel|delelott|delutan|este|ejjel)\s+(\d{1,2})(?:[:.](\d{2}))?\b")
_PERCENKENT = re.compile(r"\b(\d{1,3})\s*percenkent|\bfeloran(?:kent|ta)\b")
_ORANKENT = re.compile(r"\b(\d{1,2})\s*orankent|\borankent\b")
#: az emlékeztető szövegéből kivágandó ütemezés-részek (ékezettel és nélkül)
_UTEM_RESZ = re.compile(
    r"\b(minden\s+(nap|reggel|este|délben|delben|délután|delutan|héten|heten|hétköznap|hetkoznap|\w+(on|en|ön|n))|"
    r"naponta|hetente|hétköznap\w*|hetkoznap\w*|hétvégén|hetvegen|reggel|este|délután|delutan|délben|delben)\b|"
    r"\b\d{1,2}(?:[:.]\d{2})?\s*-?\s*(?:kor|órakor|orakor|óra|ora)\b", re.IGNORECASE)
_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_KIZARO = re.compile(r"\bugynok|\brecept|\brecipe")


def _ido(s: str) -> str | None:
    m = _IDO_MINTA.search(s) or _IDO_MINTA2.search(s)
    if not m:
        return None
    napszak, ora, perc = m.group(1), int(m.group(2)), int(m.group(3) or 0)
    if napszak in ("delutan", "este") and ora < 12:
        ora += 12
    if napszak in ("ejjel", "ejszaka") and ora == 12:
        ora = 0
    if not (0 <= ora <= 23 and 0 <= perc <= 59):
        return None
    return f"{ora:02d}:{perc:02d}"


def _ismetles(s: str) -> dict:
    if re.search(r"hetkoznap", s):
        return {"recurrence": "weekdays"}
    if re.search(r"hetvege", s):
        return {"recurrence": "weekends"}
    m = _NAP_MINTA.search(s)
    if m and re.search(r"minden|hetente|\w+(onkent|enkent|nkent)", s):
        return {"day": _NAPOK[m.group(1)]}
    if re.search(r"minden\s*nap|naponta|mindennap|minden\s+(reggel|este|delben|delutan|ejjel)", s):
        return {"recurrence": "everyday"}
    return {}


def _ido_kell(b: AutomationBlueprint) -> bool:
    return any(s.name == "time" for s in b.slots)


def felismer(szoveg: str) -> Szandek | None:
    """A Kommandant mondatából (LLM nélkül) a tervrajz és a mezői — vagy None, ha nem ütemezés-kérés. Mindhárom kell:
    egy ismert tervrajz szava, egy ütemezés (idő, napok vagy gyakoriság), és egy felszólítás."""
    eredeti = str(szoveg or "").strip()
    if not eredeti or eredeti.startswith("/") or len(eredeti) > 600:
        return None
    s = _ekezet_nelkul(eredeti)
    if _KIZARO.search(s) or not _FELSZOLITAS.search(s):
        return None
    kulcs = next((k for k, m in _TERVRAJZ_MINTA if m.search(s)), None)
    if kulcs is None:
        return None
    b = tervrajz(kulcs)
    nevek = {sl.name for sl in b.slots}
    ertekek: dict[str, Any] = {}
    ido = _ido(s)
    ism = _ismetles(s)
    gyakorisag = _PERCENKENT.search(s) or _ORANKENT.search(s)
    if not (ido or ism or gyakorisag):
        return None
    if ido and "time" in nevek:
        ertekek["time"] = ido
    for k, v in ism.items():
        if k in nevek:
            ertekek[k] = v
        elif k == "day" and "recurrence" in nevek:
            pass
    if "interval_min" in nevek and gyakorisag:
        m = re.search(r"(\d{1,3})\s*percenkent", s)
        perc = int(m.group(1)) if m else (30 if re.search(r"feloran", s) else 60)
        ertekek["interval_min"] = str(min((15, 30, 60), key=lambda x: abs(x - perc)))
    if "interval_h" in nevek and gyakorisag:
        m = re.search(r"(\d{1,2})\s*orankent", s)
        ora = int(m.group(1)) if m else 1
        ertekek["interval_h"] = str(min((1, 3, 6, 12, 24), key=lambda x: abs(x - ora)))
    if "deliver" in nevek:
        if re.search(r"\bkabin", s):
            ertekek["deliver"] = "kabin"
        elif re.search(r"e-?mail|level(ben|be|kent)\b|gmail", s) and kulcs != "fontos-level":
            ertekek["deliver"] = "level"
        elif "telegram" in s:
            ertekek["deliver"] = "telegram"
    if kulcs == "emlekezteto":
        m = re.search(r"\bhogy\s+(.+)$", eredeti, re.IGNORECASE) or \
            re.search(r"eml[eé]keztess(?:\s+(?:arra|r[aá]|r[eé]))?,?\s+(.+)$", eredeti, re.IGNORECASE)
        mit = _UTEM_RESZ.sub(" ", m.group(1) if m else "")
        mit = " ".join(mit.split()).strip(" ,.!")
        if mit:
            ertekek["what"] = mit[:200]
    if kulcs in ("hirosszefoglalo", "napi-tanulas"):
        m = re.search(r"\b(?:a|az)\s+(.{3,80}?)\s*(?:-?r[oó]l|-?r[eő]l)\b", eredeti, re.IGNORECASE)
        if m:
            ertekek["topic"] = m.group(1).strip()
    if kulcs in ("oldalfigyelo", "arfigyelo"):
        u = _URL.search(eredeti)
        if u:
            ertekek["url" if kulcs == "oldalfigyelo" else "item"] = u.group(0).rstrip(".,)")
        elif kulcs == "oldalfigyelo":
            return None
        m = re.search(r"sz[oó]lj,?\s+ha\s+(.{3,200})$", eredeti, re.IGNORECASE)
        if m and "condition" in nevek:
            ertekek["condition"] = m.group(1).strip(" .!")
    if _ido_kell(b) and "time" not in ertekek and not ism:
        return None
    return Szandek(kulcs=kulcs, ertekek={k: v for k, v in ertekek.items() if k in nevek}, ok=eredeti[:200])


# ══ 5. SKILL-TERVRAJZOK (a skill frontmatterének blueprint-blokkja) ═════════════════════════════════════════════

def _utmutato_skillek() -> Iterable[tuple[str, str]]:
    """Az alap skill-forrás: az `utmutatok/<név>/SKILL.md` fájlok (a skill-gépezet a sajátját köti be)."""
    import eljaras
    for nev in eljaras.utmutatok():
        f = eljaras.UTMUTATO_MAPPA / nev / "SKILL.md"
        try:
            yield nev, f.read_text(encoding="utf-8-sig")
        except OSError:
            continue


_SKILL_FORRAS: dict[str, Callable[[], Iterable[tuple[str, str]]]] = {"fv": _utmutato_skillek}


def skill_forras_beallit(fv: Callable[[], Iterable[tuple[str, str]]]) -> None:
    """A skill-gépezet (1. hullám) bekötése: `fv()` → (skill neve, SKILL.md szövege) párok."""
    _SKILL_FORRAS["fv"] = fv


def skill_tervrajzok() -> list[sb.BlueprintSpec]:
    """A telepített skillek tervrajz-blokkjai (a hibás blokk kimarad, kimondva). Sosem dob."""
    ki = []
    try:
        for nev, szoveg in _SKILL_FORRAS["fv"]():
            try:
                spec = sb.parse_blueprint(szoveg)
            except sb.BlueprintError as e:
                logger.warning("tervrajz: a(z) %s skill tervrajz-blokkja hibás: %s", nev, e)
                continue
            if spec is not None:
                spec.skill_name = spec.skill_name or nev
                ki.append(spec)
    except Exception as e:  # noqa: BLE001
        logger.warning("tervrajz: a skillek nem olvashatók: %s", e)
    return ki


def skill_spec(spec: sb.BlueprintSpec) -> dict | None:
    """Egy skill-tervrajz → a javaslat terve (a feladat-ügynök indításához). None, ha az ütemezés a mi motorunkon nem
    értelmezhető (a Hermes „every 2h” formáját nem fordítjuk)."""
    from plugins.recipes import validate_cron_schedule
    cron = lepes_kifejt(" ".join(spec.schedule.split()))
    jo, _ = validate_cron_schedule(cron)
    if not jo:
        return None
    prompt = spec.prompt or f"Futtasd a(z) „{spec.skill_name}” útmutató / skill eljárását, és jelents."
    if prompt_szures(prompt):
        return None
    hova = spec.deliver if spec.deliver in KEZBESITES else "telegram"
    return {"tipus": "ugynok", "nev": spec.skill_name[:60], "feladat": prompt, "utemezes": cron,
            "ertesites": "ha_van" if hova == "kabin" else "mindig", "skill": spec.skill_name}
