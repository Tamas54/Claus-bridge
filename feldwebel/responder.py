"""
DeepSeek response engine with native tool use (function calling).
The Feldwebel — operational assistant for the Kommandant.

Architecture: DeepSeek decides when to call tools (gmail_search, gmail_poll,
calendar_poll, send_email, create_task). Results are fed back for final response.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape as html_escape

import os
import re as _re
import xml.etree.ElementTree as ET

import httpx

from feldwebel import get_ctx
from feldwebel.history import add_message, get_history, trim_history
from feldwebel.history import lepesek_blokk as _lepesek_blokk, lepesek_szetvalaszt as _lepesek_szetvalaszt
from feldwebel import jovahagyas as _jovahagyas
# BIZALMI KAPU (2026-11-29, bizalom.py): minden nem-olvasó eszköz a kapun át (`_execute_tool`); árnyékban ítél és
# naplóz, de nem állít meg semmit. A kívülről jött eszköz-eredmény egységes adatblokkban megy a modellhez.
import bejovo as _bejovo
import bizalom as _bizalom
import emlekezet as _emlekezet
import helyzetkep as _helyzetkep      # 12-07 este: a közös helyzetkép — mi történt a többi csatornán
# TARTÓS MEMÓRIA + RÉGI BESZÉLGETÉSEK (12-02, Hermes h1: memoria_mag.py, beszelgetes_kereso.py): `memory`, `session_search`
import memoria_mag as _memoria
# ÜGYINTÉZŐ BÖNGÉSZŐ (2026-11-29, Opus-prompt 03): `bongeszo` + `belepes`; a lépés osztályát a kód adja a kapu előtt
import ugyintezes as _ugyintezes
# ELJÁRÁSOK (2026-11-29, Opus-prompt 04): az `eljaras` eszköz (útmutatók + megtanult eljárások), a kör eljárás-állapota,
# az előtöltés LLM nélkül, a kör végi visszamérés és mentés (eljaras_bekotes.py)
import eljaras_bekotes as _eljaras
# TANULÓKÖR (12-02, Hermes h1: tanulokor.py): a kör UTÁN, háttérben — skill és jegyzet a javításból, kérésből, ütemre
import tanulokor as _tanulokor
# SAJÁT ADATFORRÁSOK (2026-11-29, Opus-prompt 05): a `sajat_adat` eszköz (Drive, Notion, Obsidian… — adat_bekotes.py);
# csak Claude-elsődlegességnél kínáljuk, és találattal a kör védett (mint a `tudasbazis`)
import adat_bekotes as _adat
# SAJÁT GÉP (2026-11-29, Opus-prompt 07/B): a `python_futtatas` a zárkában (homokozo_bekotes.py) — csak Claude-
# elsődlegességnél kínáljuk; hálózat nélkül tervezet, a hálózatos futtatás kifelé hat (éles kapu + GEP_HALOZAT)
import homokozo_bekotes as _gep
# BEKÖTHETŐ SZOLGÁLTATÁS (2026-11-29, Opus-prompt 07/C): a `szolgaltatas` (link a kabinba) és a Kommandant által felvett
# MCP-szerverek eszközei (`mcp_<név>`, mcp_bekotes.py) — csak Claude-elsődlegességnél, halasztva, a rejtett kategóriában
import mcp_bekotes as _mcp
# KASSZA (2026-11-30, Opus-prompt 10): a Kommandant egyenlegei (`kassza_status`, `kassza_forecast`, `kassza_set_balance`)
# — csak Claude-elsődlegességnél, halasztva, a rejtett `kassza` kategóriában (a szándékra a kód tölti elő)
import kassza_bekotes as _kassza
# CÉGTÁR (2026-11-30, Opus-prompt 12/1): a `cegtar` (kulso_mcp) — cégadat szerződés, számla, megbízás előtt; a
# szándékra a rejtett `cegtar` kategória, és ha a kérdés a Kommandant saját ügye, a kör védett (csak Claude)
import cegtar_bekotes as _cegtar
# IRATTÁR (2026-11-30, Opus-prompt 12/2): a Kommandant iratainak lejáratai (`lejaratok`) — csak Claude-elsődlegességnél,
# halasztva, a rejtett `lejaratok` kategóriában (a szándékra a kód tölti elő); „#L7 jó / nem / dátum” LLM nélkül
import irattar as _irattar
# MÉRLEG (2026-11-30, Opus-prompt 12/3): igaz-e, jó ár-e, jogszerű-e — egy továbbított irat vagy cikk-állítás minden
# réteggel egyszerre (`merleg`); csak Claude-elsődlegességnél, halasztva, a rejtett `merleg` kategóriában
import merleg as _merleg
# ITTHON (2026-11-30, Opus-prompt 12/4): a magyar „itt és most” (HungaroMet-veszélyjelzés, üzemanyagár, BKK) — `itthon`,
# halasztva, a rejtett `itthon` kategóriában (a szándékra a kód tölti elő); nyilvános adat, minden modellnek
import itthon as _itthon
# TEENDŐLISTA (2026-12-02, Hermes 2. hullám, teendolista.py): a hosszú munka verziózott listája (`teendo`), halasztva,
# a rejtett `teendolista` kategóriában (a `feladat_ugynokok` betöltésekor jön); a kör (ügy / beszélgetés) állapotában él
import teendolista as _teendo
# EMBEREK (2026-11-30, Opus-prompt 12/6): a Kommandant emberei — utolsó kapcsolat, nyitott ígéretek mindkét irányban,
# ki vár tőle választ, előzmény egy találkozó előtt (`emberek`); csak Claude-elsődlegességnél, halasztva, a rejtett
# `emberek` kategóriában; „#U7 ugyanaz / külön”, „#I12 kész / nem” LLM nélkül
import emberek as _emberek
# FÜL (2026-11-30, Opus-prompt 12/7): a Kommandant felvett megbeszéléseinek átirata és teendő-javaslatai (`ful`); csak
# Claude-elsődlegességnél, halasztva, a rejtett `ful` kategóriában (a szándékra a kód tölti elő); csak olvas
import ful as _ful
# PULT (2026-11-30, Opus-prompt 12/8): a saját termékek (Lexonomics, Echolot, Studio, StatData) összesített
# telemetriája (`pult`); csak Claude-elsődlegességnél, halasztva, a rejtett `pult` kategóriában; csak olvas
import pult as _pult
# MUNKASOR (2026-12-02, Hermes 2. hullám): egy munka bontása kártyákra (`munkasor`); csak Claude-elsődlegességnél,
# halasztva, a rejtett `munkasor` kategóriában, csak kimondott szándékra előtöltve
import munkasor_bekotes as _munkasor
# CSALÁD-HASZNÁLAT (2026-12-05): Réka, Anna, Bella használata tartalom nélkül (`csalad_hasznalat`); csak
# Claude-elsődlegességnél, halasztva, a rejtett `csalad` kategóriában, a név + használat szavára előtöltve
import csalad_hasznalat as _csalad
# IDŐZÍTETT HÍVÁS (2026-12-06): „holnap 3-kor hívd fel Zolit …” — tervezet, a Kommandant „mehet”-jére ütemezve, a gép
# hív (hivas_utemezo.py); csak Claude-elsődlegességnél, halasztva, a rejtett `hivas` kategóriában, a hívás szavára előtöltve
import hivas_utemezo as _hivas
# XLSX-KITÖLTÉS (2026-12-21, Faber #49): a levél xlsx-mellékletébe ír (a formázás marad), és a válasz-piszkozathoz csatolja
# (`gmail_tervezet`, nem küld); csak Claude-elsődlegességnél, halasztva, a rejtett `xlsx_kitoltes` kategóriában
import xlsx_kitolto as _xlsx
import piszkozat_kuldes as _piszk
# ÜGYVIVŐ (2026-11-30, Opus-prompt 14): a Kommandant ügyét hetekig viszi a létra szerint (`ugyvivo`); csak
# Claude-elsődlegességnél, halasztva, a rejtett `ugyvivo` kategóriában; „#V3 nyisd meg / elfogadom / lezárom”, „hol tart
# a dugattyú?” LLM nélkül. A megnyitás és minden döntés a bizalmi kapun át, a Kommandant szavára
import ugyvivo as _ugyvivo
# ÉRINTETTSÉG (2026-11-30, Opus-prompt 15): mi érinti a Kommandantot a világból — a jogszabályváltozás az iratai és ügyei
# hivatkozott §-aira (`erintettseg`); csak Claude-elsődlegességnél, halasztva, a rejtett `erintettseg` kategóriában;
# „figyeld a Ptk. 6:163-at”, „ne figyeld …”, „#K12 lezárva” LLM nélkül
import erintettseg as _erintettseg
# FORRÁSKÓD (2026-11-30): a Bridge saját forrásának keresője (`forraskod`, csak olvas) — a Bridge saját szavára
# („heti elszámolás”, „Δlog”) egy hívásból; halasztva, a `memoria` kategóriában, és a rejtett `forraskod` kategóriában,
# amit a kód tölt elő (`eszkoz_ut.forraskod_szandek`)
import forraskod as _forraskod
# FORRÁS-CÍMKE (12-01, Faber #16): a Bridge proaktív üzenetének küldője az előzményben, és a kimenő napló a `forraskod`-ban
import forras_cimke as _forras_cimke
# VISSZADOBÁS-ŐR (2026-11-30): a kész válasz nem dobhatja vissza a feladatot a Kommandantnak (egy javító újrafutás)
from feldwebel import visszadobas as _visszadobas
# TERMÉK-ŐR (12-08 este, feldwebel/termek_or.py): a kért Studio-dokumentum / felkészítő anyag nélkül a kör nem zárul
from feldwebel import termek_or as _termek_or
# ÍGÉRET-ŐR (12-08 este, feldwebel/igeret_or.py): nem állíthat végre nem hajtott lépést („lezárom”, „Faber elé teszem”)
from feldwebel import igeret_or as _igeret_or
# 11-30: a COORDINATOR (az ügygazda): az átadó ágak (faber, ai_task, ugynok, feladat, HOPSZ) ügyet nyitnak, az ígért
# későbbi lépés várakozó ügy lesz — modell nélkül; a követés és a jelentés a coordinator.py-ban
import coordinator as _coordinator
# OPENUI (2026-12-02): generatív felület a kabinban — az útmutató a rejtett `felulet` kategóriában (csak kabinba menő,
# felületet kívánó körben), a Studio-eszköz, és a generált gomb körének kapuja (openui_bekotes.py)
import openui_bekotes as _openui
# SIGNAL MÁSNAK (2026-12-02): tervezet → a Kommandant jóváhagyása → aláírt tétel a gépnek (signal_kuld.py)
import signal_kuld as _signal_kuld
# KÉPESSÉGLAP (2026-12-02, kepessegek.py): a SIABOT önismerete a futó kódból (`kepessegek`) — halasztva, a `memoria` és a
# rejtett `onismeret` kategóriában („mit tudsz”, „mutasd be magad / a SIABOT-ot”: a `szandek()` tölti elő); csak olvas
import kepessegek as _kepessegek
# LEVÉLOLVASÓ (12-08, Faber #35): a `gmail_search` a levelek TELJES szövegét hozza, nem a Gmail ~200 jeles kivonatát;
# a levelet hozó kör csak Claude-dal megy tovább (levelolvaso.py)
import levelolvaso as _levelolvaso

# Bridge UI v2 (2026-11-22): a webes kör élő nyoma (melyik modell válaszolt, milyen eszköz fut). Telegram-körben a
# `kimenet.nyom()` None, és minden úgy megy, mint eddig. A modul hiánya (önálló Feldwebel) sem hiba.
try:
    import kimenet as _kimenet
except ImportError:  # pragma: no cover
    _kimenet = None

# NYOM (2026-11-29, nyom.py): a kör gyűjtőjét a hívó nyitja (server) — a Feldwebel nem nyit kört, csak jelez (a
# körplafont); az eszközei a `hopsz.Kor`-on át jelentenek. A modul hiánya (önálló Feldwebel) sem hiba.
try:
    import nyom as _nyom
except ImportError:  # pragma: no cover
    _nyom = None


def _nyom_eszkoz(nev: str, eredmeny) -> None:
    """A modell nélkül, kódból futó ág (tweet, naptár-jóváhagyás, stratégiai helyesbítés) eszköze a kör nyomába — a
    modell eszközei a `hopsz.Kor`-on át jelentenek. Kör nélkül semmit nem tesz, sosem dob."""
    if _nyom is not None:
        _nyom.eszkoz_eredmeny(nev, eredmeny)

# ── Economic data API keys ──
FRED_API_KEY = os.environ.get("FRED_API_KEY", "")

logger = logging.getLogger("feldwebel.responder")

WEEKDAYS_HU = ["hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap"]

#: Az `ai_task` külön-feladat módjának (agent_tasks) címzettjei: a három rizsrakéta.
AI_TASK_AGENTEK = ("kimi", "deepseek", "glm5")


def bukott_lepesek(hivasok) -> str:
    """A kör hibát adó, NEM olvasó eszközhívásai a válasz végére (üres, ha nincs). `hivasok`: a HOPSZ-gyűjtő sorai
    (név, args, hiba szövege vagy None, elutasítás-e). A bizalmi kapu elutasítása nem ide tartozik: azt a kapu jegyzete
    mondja ki. Ugyanaz a hívás egyszer szerepel."""
    try:
        sorok, latott = [], set()
        for nev, args, hiba, elutasitas in hivasok or []:
            if not hiba or elutasitas or _bizalom.osztaly(nev, args) == "olvas":
                continue
            k = (nev, " ".join(str(hiba).split())[:160])
            if k in latott:
                continue
            latott.add(k)
            sorok.append(f"⚠️ Nem sikerült: `{nev}` — {k[1]}")
        return ("\n\n" + "\n".join(sorok)) if sorok else ""
    except Exception:  # noqa: BLE001 — a jelzés hibája ne vigye el a választ
        return ""

# ── Tools definition for DeepSeek ──────────────────────────────────

TOOLS = [
    # ── Email ──
    {"type": "function", "function": {
        # 12-12 (Faber #44): a message_id leírása a teljes-levél mód; a tipikus kör plafonja (tests/test_karcsu.py)
        # miatt tokensemlegesen, az `idezet_nelkul` ezért nem a sémában van: a válasz mondja meg, ha számít
        "name": "gmail_search", "description": "Gmail-keresés, a levelek szövegével.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "from:Minta subject:EdTech newer_than:1d"}, "message_id": {"type": "string", "description": "egy levél egészben"}}}}},
    {"type": "function", "function": {
        "name": "gmail_poll", "description": "Gmail inbox frissítése — új emailek lekérése.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "send_email", "description": "Email küldés. Új levélnél MINDIG kérj megerősítést előtte!",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string", "description": "Címzett email cím"},
            "subject": {"type": "string", "description": "Email tárgya"},
            "body": {"type": "string", "description": "Email szövege. Aláírás a Kommandant nevében: Üdvözlettel, Csizmadia Tamás (az ügynök a saját nevében a saját nevével)"},
            "draft_id": {"type": "string", "description": "piszkozat, vagy „keres”"},
        }, "required": ["to"]}}},
    {"type": "function", "function": {
        "name": "read_gmail_attachment", "description": "Email csatolmány kiolvasása (docx, pdf, pptx, xlsx, eml, kép). A message_id a gmail_search-ből.",
        "parameters": {"type": "object", "properties": {
            "message_id": {"type": "string"},
            "attachment_index": {"type": "integer", "description": "Hanyadik csatolmány (0 = első)", "default": 0},
            "tol": {"type": "integer"}, "lap": {"type": "integer"},     # folytatás: az eredmény mondja ki, mikor és mennyi
        }, "required": ["message_id"]}}},
    # ── Studio-dokumentum Markdownból (12-08 este): a nyers wordcraft-építés háromszor bukott egy felkészítőnél ──
    {"type": "function", "function": {
        "name": "studio_dokumentum", "description": "ÚJ Word-dokumentum a Studióban Markdownból (címsorok, listák, táblázat, félkövér), egy hívással, AI-lépés nélkül; az eredményben az edit_url.",
        "parameters": {"type": "object", "properties": {
            "cim": {"type": "string", "description": "A dokumentum címe (a fájl neve is ez)"},
            "markdown": {"type": "string", "description": "A teljes tartalom Markdownban, # címmel kezdve"},
        }, "required": ["cim", "markdown"]}}},
    # ── Naptár ──
    {"type": "function", "function": {
        "name": "calendar_poll", "description": "Naptár frissítése — mai események lekérése.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "calendar_create", "description": "Naptáresemény JAVASLATA: a hívás még NEM ír be semmit — a Kommandant egyszavas igenje („igen”, „mehet”) után kerül a naptárba. A válaszodban mondd el, mit írnál be, és kérdezd meg.",
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string", "description": "Esemény neve"},
            "start_time": {"type": "string", "description": "Kezdés ISO formátumban: 2026-04-10T15:00:00; egész napos (határidő): 2026-04-10"},
            "end_time": {"type": "string", "description": "Befejezés ISO formátumban: 2026-04-10T16:00:00 (egész naposnál üres)", "default": ""},
            "description": {"type": "string", "description": "Részletek (opcionális)", "default": ""},
            "reminder_minutes": {"type": "array", "items": {"type": "integer"}, "description": "Emlékeztetők, perccel a kezdés előtt: [1440, 60] = 1 nappal és 1 órával előtte. Egész napos eseménynél a nap 0:00-jától számít: [3780, 900] = 3 nappal és 1 nappal előtte reggel 9-kor"},
        }, "required": ["summary", "start_time"]}}},
    # ── Közzététel: X/Twitter (2026-11-23, twitter_poszt.py) ──
    {"type": "function", "function": {
        "name": "tweet_tervezet", "description": "X/Twitter-poszt TERVEZETE: a hívás NEM posztol — a tervezet a kabin munkapadjára kerül, és csak a Kommandant jóváhagyásával megy ki (a kabin Jóváhagyom gombja, vagy a kifejezett „posztold ki a tervezetet: <első szavak>”). Legfeljebb 280 karakter az X számítása szerint (a link 23-nak számít, az emoji 2-nek). A válaszodban mondd el a teljes szöveget és a karakterszámot.",
        "parameters": {"type": "object", "properties": {
            "szoveg": {"type": "string", "description": "A tweet szövege, ahogy kimenne (link nélkül, ha a `link` mezőt használod)"},
            "link": {"type": "string", "description": "Opcionális link (http/https) — új sorban a szöveg után, 23 karakternek számít", "default": ""},
        }, "required": ["szoveg"]}}},
    # ── OPERATION HOG (2026-11-23, hog.py) ──
    {"type": "function", "function": {
        "name": "hog_keszit", "description": "OPERATION HOG: egy (nagy elérésű) X-posztra — Elon Musk, egy hírfiók, bárki — adatalapú válasz az Echolotból: ÁLLANDÓ nyilvános elemzőoldal (echolotnews.com/{lang}/hog/…, saját kártyával) + az X algoritmusára tervezett komment, a link a saját válasz alá. Akkor hívd, ha a Kommandant egy posztra (link, szöveg vagy képernyőkép — az előző üzenetében is lehet) azt mondja: „csináljunk erre HOG-ot”, „HOG Twitter-bejegyzést kérek”, „kommentáljuk ezt”, „írj rá választ”. A hívás NEM publikál és NEM posztol: a háttérben a Sonnet megírja (~2–3 perc, ~0,1–0,2 $), a kész tervezet a kabin munkapadjára kerül (🐗 HOG), és csak a Kommandant jóváhagyásával megy ki. A kommentet NE te írd meg. Képernyőképnél add át a melléklet számát ([Melléklet #ID]) és amit az átiratból tudsz (szöveg, szerző, @handle). Ha a Kommandant utólag küldi a poszt linkjét egy kész HOG-hoz: hog_id + poszt_url.",
        "parameters": {"type": "object", "properties": {
            "poszt_szoveg": {"type": "string", "description": "A poszt szövege szó szerint, az eredeti nyelven (idézett posztnál az is, külön bekezdésben)", "default": ""},
            "szerzo": {"type": "string", "description": "A poszt szerzője: név és @handle (pl. „Elon Musk @elonmusk”)", "default": ""},
            "poszt_url": {"type": "string", "description": "A poszt linkje (x.com/<handle>/status/<szám>), ha van", "default": ""},
            "melleklet_id": {"type": "integer", "description": "A képernyőkép mellékletének száma ([Melléklet #ID])"},
            "mod": {"type": "string", "enum": ["", "valasz", "idezet", "sajat"], "description": "Üres = válasz, ha megvan az eredeti poszt; „idézd” → idezet; „saját posztban” → sajat", "default": ""},
            "nyelv": {"type": "string", "description": "A poszt nyelve (hu, en, de…), ha tudod", "default": ""},
            "utasitas": {"type": "string", "description": "A Kommandant külön kérése a szögre vagy a hangra, a saját szavaival", "default": ""},
            "hog_id": {"type": "integer", "description": "Csak a link utólagos megadásához: a függő HOG száma"},
        }, "required": []}}},
    # ── Feladatok ──
    {"type": "function", "function": {
        "name": "create_task", "description": "Új Bridge feladat létrehozása.",
        "parameters": {"type": "object", "properties": {"title": {"type": "string", "description": "Feladat leírása"}}, "required": ["title"]}}},
    {"type": "function", "function": {
        "name": "list_tasks", "description": "Nyitott feladatok listázása.",
        "parameters": {"type": "object", "properties": {}}}},
    # 11-30 (Faber #11): meglévő feladat módosítása — egy út a szerver MCP-eszközével (feladatlista.py)
    {"type": "function", "function": {
        "name": "update_task", "description": "Meglévő Bridge-feladat módosítása a száma alapján (a számot a list_tasks adja; „#13” → 13): a cím átírása, az állapot (lezárás: completed = kész, cancelled = elvetve, fölösleges, „törölhető”), jegyzet a leírás VÉGÉRE (a régi leírás megmarad). Törlés nincs: a fölösleges feladatot cancelled-re zárd. A válaszban mondd el, mi volt előtte és mi lett (elotte / utana).",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "integer", "description": "A feladat száma"},
            "title": {"type": "string", "description": "Az új cím — csak ha a címet kell átírni"},
            "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "cancelled"],
                       "description": "Az új állapot — csak ha változik"},
            "note": {"type": "string", "description": "Jegyzet, amit a leírás végére fűz (időbélyeggel, a te neveddel)"},
        }, "required": ["task_id"]}}},
    # ── AI agentek ──
    {"type": "function", "function": {
        "name": "ai_query", "description": "Feladat EGY agentnek: kimi (kutató), deepseek (elemző), glm5 (kódoló/MCP specialist); a válasz itt jön (≤120 s). Eszközökkel dolgozik: web, Echolot, böngésző, StatData, Lexonomics, Medical, Makronóm, Engine, Studio-dokumentum — tudásbázis, Gmail, naptár, levélküldés NINCS náluk.",
        "parameters": {"type": "object", "properties": {
            "model": {"type": "string", "description": "kimi / deepseek / glm5", "enum": ["kimi", "deepseek", "glm5"]},
            "prompt": {"type": "string", "description": "Feladat / kérdés"},
            "news_context": {"type": "string", "description": "Opcionális friss hírkontextus az Echolot-ról: 'general' / 'economy' / 'tech' / 'geopolitics' preset, vagy üres ha nem kell.", "default": "", "enum": ["", "general", "economy", "tech", "geopolitics"]},
        }, "required": ["model", "prompt"]}}},
    {"type": "function", "function": {
        "name": "ai_task", "description": "Feladat a 3 agentnek párhuzamosan, a háttérben (eredmény: read_task_results). Komplex kutatáshoz, elemzéshez; ugyanazokkal az eszközökkel, mint az ai_query.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string", "description": "Rövid cím"},
            "description": {"type": "string", "description": "Részletes leírás (közös cél)"},
            "agent_tasks": {"type": "object", "description": "{kimi|deepseek|glm5: saját feladat} — csak ők dolgoznak"},
            "news_context": {"type": "string", "description": "Opcionális friss hírkontextus az Echolot-ról: 'general' / 'economy' / 'tech' / 'geopolitics' preset, vagy üres ha nem kell.", "default": "", "enum": ["", "general", "economy", "tech", "geopolitics"]},
        }, "required": ["title", "description"]}}},
    {"type": "function", "function": {
        "name": "read_task_results", "description": "AI feladat eredményeinek lekérése. 'Mi lett a feladattal?', 'kész van?'",
        "parameters": {"type": "object", "properties": {"task_id": {"type": "integer", "description": "Task ID szám"}}, "required": ["task_id"]}}},
    # ── Web ──
    {"type": "function", "function": {
        "name": "web_fetch", "description": "Weboldal (6000 karakterig), PDF (első oldalak) vagy YouTube-videó (leirat) szövege.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string", "description": "A letöltendő URL"}, "kerdes": {"type": "string", "description": "Már olvasott URL-nél: új szempont"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "web_search", "description": "Web-keresés (saját SearXNG → brave-mcp → DDG lánc). Akkor jó, ha friss adatra (Eurostat flash, MNB-közlemény, ECB döntés), részletes forrásokra, vagy nem-hír jellegű információra van szükség. Visszaad cím + URL + leírás találatokat. HA A KOMMANDANT MOTORT NEVEZ MEG ('ezt searxng-vel', 'Searrel', 'brave-mcp-vel') → add át az `engine` mezőben, és a válaszodban MONDD KI, melyik motor szolgált ki (a találat végén ott a _bridge_served_by sor).",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Keresési kifejezés"},
            "engine": {"type": "string", "enum": ["auto", "searxng", "brave-mcp", "ddg", "brave-api"], "description": "Melyik keresőt használja. 'auto' = a lánc dönt. CSAK akkor állítsd be, ha a Kommandant kifejezetten motort nevezett meg — az ő kérése felülírja a lánc-sorrendet.", "default": "auto"},
        }, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "magyar_kozlony", "description": "Magyar Közlöny és Hivatalos Értesítő: kinevezés, felmentés, kitüntetés, közlemény a hivatalos lapban — a lap SAJÁT keresőjével (a webes keresők a friss közlönyt alig látják). Személynévre (pl. 'Pótor József') a lapszám PDF-jéből a pontos jogforrást ('A miniszterelnök 63/2026. (VI. 26.) ME határozata'), oldalszámot és szövegrészt adja; az azonos vezetéknevű más személyeket külön listázza.",
        "parameters": {"type": "object", "properties": {
            "kifejezes": {"type": "string", "description": "Személynév (teljes név, címek nélkül is jó) vagy kifejezés"},
            "max_lapszam": {"type": "integer", "description": "Hány találati lapszám PDF-jét olvassa el (a legújabb elöl; 1–6, alap 3)", "default": 3},
        }, "required": ["kifejezes"]}}},
    {"type": "function", "function": {
        "name": "web_scrape", "description": "JS-rendered weboldal teljes markdown-tartalma (headless Brave-böngészőn, Puppeteer-rel). ERŐSEBB mint web_fetch — kezeli a JavaScript-rendelt SPA-kat (Eurostat newsroom, MNB-honlap, ECB press release-ek). Tipikus minta: web_search → talált URL → web_scrape.",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string", "description": "Teljes URL (http/https)"},
            "wait_time": {"type": "integer", "description": "JS-render várakozás ms-ban (default 3000)", "default": 3000},
        }, "required": ["url"]}}},
    # ── Echolot / Hírmagnet (hírek + Agora) ──
    {"type": "function", "function": {
        "name": "echolot_query", "description": "Friss hírek az Echolot hírportálról (315 forrás, 8 nyelv, 63 sphere). Kereséshez adj query-t, különben a legfrissebb cikkek. top_stories=true → a címlap top sztorijai STORY ID-vel (kommenteléshez).",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "FTS keresőkifejezés (opcionális; üresen a legfrissebb cikkek jönnek)", "default": ""},
            "spheres": {"type": "string", "description": "Sphere-szűrés vesszővel: hu_politics, hu_economy, global_economy, regional_us... (opcionális)", "default": ""},
            "days": {"type": "integer", "description": "Lookback napokban (1-21)", "default": 3},
            "limit": {"type": "integer", "description": "Max találat (1-50)", "default": 15},
            "language": {"type": "string", "description": "Nyelv-szűrő ISO kód: hu, en, de, fr... (opcionális)", "default": ""},
            "top_stories": {"type": "boolean", "description": "true → a címlap top sztorijai story_id + URL listaként (ha sztorira kell kommentelni)", "default": False},
        }}}},
    {"type": "function", "function": {
        "name": "agora", "description": "Echolot AGORA esszé-tér. action: feed=friss esszék listája (post_id-kkal), read=egy esszé teljes szövege, comments=esszé kommentfala, comment=KOMMENT ÍRÁSA az esszé alá. Komment posztolás PUBLIKUS weboldalra megy!",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["feed", "read", "comments", "comment"], "description": "Művelet"},
            "post_id": {"type": "string", "description": "Agora poszt ID (read/comments/comment esetén kötelező; a feed adja)", "default": ""},
            "body": {"type": "string", "description": "A komment szövege (action=comment esetén kötelező)", "default": ""},
            "parent_id": {"type": "string", "description": "Ha válasz egy meglévő kommentre: a szülő komment ID-ja", "default": ""},
            "limit": {"type": "integer", "description": "Max elem (feed/comments)", "default": 20},
        }, "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "story_comments", "description": "Echolot sztori-kommentfal (hírek alatti vita, ember+agent közös fal). body NÉLKÜL: olvassa a kommentfalat. body-VAL: kommentet ír a sztorihoz (PUBLIKUS!). Story ID az echolot_query top_stories eredményéből vagy a /story/<id> URL-ből.",
        "parameters": {"type": "object", "properties": {
            "story_id": {"type": "string", "description": "Echolot story/cluster ID"},
            "body": {"type": "string", "description": "Komment szövege — ha üres, csak olvas", "default": ""},
            "parent_id": {"type": "string", "description": "Válasz esetén a szülő komment ID-ja", "default": ""},
            "limit": {"type": "integer", "description": "Max komment olvasásnál (1-100)", "default": 30},
        }, "required": ["story_id"]}}},
    # ── Bridge memória és kommunikáció ──
    {"type": "function", "function": {
        "name": "read_memory", "description": "Bridge shared memory olvasása. Korábbi döntések, tudás, kontextus.",
        "parameters": {"type": "object", "properties": {
            "key": {"type": "string", "description": "Memória kulcs (opcionális)", "default": ""},
            "category": {"type": "string", "description": "Kategória szűrés (opcionális)", "default": ""},
        }}}},
    {"type": "function", "function": {
        "name": "search_memory", "description": "Keresés a Bridge shared memory-ban kulcsszó alapján.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "Keresési kifejezés"}}, "required": ["query"]}}},
    # 12-03 (a Kommandant: „nem tud beírni a memóba”): a közös memória ÍRÁSA — eddig csak olvasni tudta
    {"type": "function", "function": {
        "name": "write_memory", "description": (
            "Bridge shared memory ÍRÁSA (a közös, kereshető irattár: search_memory / read_memory olvassa). Egy ügy új "
            "ténye, döntés, forrás, egy hipotézis állása. Előbb search_memory: ha van már kulcs az ügyre, azt bővítsd "
            "(a régi szöveg + az új, felulir=true); különben új, beszédes kulcs."),
        "parameters": {"type": "object", "properties": {
            "key": {"type": "string", "description": "Egyedi, beszédes kulcs (pl. 'ugy_44_kozpenz_tablazat')"},
            "value": {"type": "string", "description": "A tartalom: a tény, a forrása és a dátum"},
            "category": {"type": "string", "description": "general / decision / project / learning / config",
                         "default": "general"},
            "tags": {"type": "string", "description": "Vesszővel elválasztott címkék a kereséshez", "default": ""},
            "felulir": {"type": "boolean", "description": "Meglévő kulcs felülírása (a régi szöveg elvész: bővítve "
                                                          "írd vissza)", "default": False},
        }, "required": ["key", "value"]}}},
    {"type": "function", "function": {
        "name": "send_message", "description": "Bridge üzenet küldés másik instance-nak (web-claus, cli-claus, stb.).",
        "parameters": {"type": "object", "properties": {
            "recipient": {"type": "string", "description": "Címzett: web-claus, cli-claus, kommandant"},
            "subject": {"type": "string", "description": "Tárgy"},
            "message": {"type": "string", "description": "Üzenet szövege"},
        }, "required": ["recipient", "subject", "message"]}}},
    {"type": "function", "function": {
        "name": "search_discussions", "description": "Keresés a Bridge diskussziókban. Korábbi viták, döntések.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "Keresési kifejezés"}}, "required": ["query"]}}},
    # ── Recipe-k (Operation Zahnrad) ──
    {"type": "function", "function": {
        "name": "list_recipes", "description": "Elérhető recipe-k (workflow template-ek) listázása.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "execute_recipe", "description": "Recipe futtatása — workflow végrehajtás AI agenten keresztül.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Recipe neve (pl. daily_briefing, weekly_macro_report)"},
            "model": {"type": "string", "description": "Agent: kimi / deepseek / glm5", "default": "deepseek"},
        }, "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "create_recipe", "description": "Új recipe létrehozása — újrahasználható workflow template.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Egyedi recipe név"},
            "description": {"type": "string", "description": "Mit csinál a recipe"},
            "prompt_template": {"type": "string", "description": "A workflow prompt szövege"},
        }, "required": ["name", "description", "prompt_template"]}}},
    # ── Cron ütemezés ──
    {"type": "function", "function": {
        "name": "schedule_recipe", "description": "Recipe ütemezése — automatikus futtatás cron időzítéssel. Eredmény Telegramra jön.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Recipe neve"},
            "cron_schedule": {"type": "string", "description": "Cron: '0 7 * * *' (7:00 minden nap), '0 8 * * 1' (hétfő 8:00), '30 17 * * 1-5' (hétköznap 17:30). 'off' = kikapcsol"},
            "model": {"type": "string", "description": "Agent: glm5 / deepseek / kimi / leutnant (Claude Sonnet: levél, naptár is mehet neki) / all", "default": "glm5"},
        }, "required": ["name", "cron_schedule"]}}},
    # ── Fájl export ──
    {"type": "function", "function": {
        "name": "export_task", "description": "AI feladat exportálása fájlba. Telegramra küld, és opcionálisan emailben is csatolmányként.",
        "parameters": {"type": "object", "properties": {
            "task_id": {"type": "integer", "description": "AI task ID száma"},
            "format": {"type": "string", "description": "Formátum: docx / xlsx / pptx", "enum": ["docx", "xlsx", "pptx"]},
            "email_to": {"type": "string", "description": "Ha emailben is kell küldeni, ide írd a címet", "default": ""},
        }, "required": ["task_id", "format"]}}},
    # ── Kész fájl Telegramra (11-25: „a telegramra a rendszer nem tudja kiküldeni a pptx-et”) ──
    {"type": "function", "function": {
        "name": "telegram_fajl", "description": (
            "Kész fájl (pptx, docx, pdf, xlsx, kép, videó; legfeljebb 50 MB) elküldése a Kommandant Telegramjára "
            "DOKUMENTUMKÉNT: a telefonon egy koppintással megnyílik (Keynote, Word), és nem jár le, mint a letöltő "
            "link. Forrás: Studio file_id (a `studio` files(action=\"list\", query=…) adja; a szerkesztő-link is jó) "
            "vagy a Bridge-feltöltés #ID-ja. SZÖVEG IS: ha a Kommandant a kabinban azt kéri, hogy a választ (vagy "
            "bármit) küldd át a Telegramra is, `szoveg`-gel, fájl nélkül — a kabin válasza alapból a kabinban marad."),
        "parameters": {"type": "object", "properties": {
            "studio_file_id": {"type": "string", "description": "Studio file_id, pl. '68126a532da746cab77c04b5cb5597a4.pptx'"},
            "upload_id": {"type": "integer", "description": "Bridge-feltöltés #ID (ha nem Studio-fájl)"},
            "caption": {"type": "string", "description": "Rövid kísérőszöveg (opcionális)", "default": ""},
            "szoveg": {"type": "string", "description": "Fájl helyett szöveg a Telegramra (a Kommandant kérésére)"},
            "pontosan_ezt": {"type": "boolean", "description": "Alapból a fájl LEGÚJABB verziója megy; true = "
                             "pontosan ez a (régebbi) verzió", "default": False},
        }}}},
    # ── Fájl továbbítás ──
    {"type": "function", "function": {
        "name": "send_file_email", "description": "Feltöltött fájl (fotó, dokumentum) továbbküldése emailben. Upload #ID szükséges.",
        "parameters": {"type": "object", "properties": {
            "file_id": {"type": "integer", "description": "Upload fájl ID (pl. #2)"},
            "to": {"type": "string", "description": "Email cím"},
            "subject": {"type": "string", "description": "Email tárgy", "default": "Claus — csatolt fájl"},
        }, "required": ["file_id", "to"]}}},
    # ── Kép elemzés ──
    {"type": "function", "function": {
        "name": "analyze_upload", "description": "Feltöltött kép elemzése a Kimi (K3.1 Pro) vision modellel. A szám a [Melléklet #ID] blokkból; ha nincs meg, hagyd üresen: a legutóbbi feltöltött kép (ne találgass számot).",
        "parameters": {"type": "object", "properties": {
            "file_id": {"type": "integer", "description": "A [Melléklet #ID] száma (pl. 13); üresen a legutóbbi kép"},
            "prompt": {"type": "string", "description": "Kérdés a képről", "default": "Mit latsz a kepen? Ird le reszletesen, magyarul."},
        }, "required": []}}},
    # ── Közgazdasági adatok (Makronóm) ──
    {"type": "function", "function": {
        "name": "mnb_rates", "description": "ECB napi árfolyamok (EUR/HUF, USD/HUF, CHF/HUF stb.) + HUF keresztárfolyamok. Friss, mai adat.",
        "parameters": {"type": "object", "properties": {
            "currencies": {"type": "string", "description": "Szűrés: 'HUF,USD,CHF' (üres = fő devizák)", "default": ""},
        }}}},
    {"type": "function", "function": {
        "name": "market_quote", "description": "Piaci adat Yahoo Finance-ből: részvény, deviza, áru, index, kötvényhozam, kripto. FRISS árak.",
        "parameters": {"type": "object", "properties": {
            "symbol": {"type": "string", "description": "Ticker: EURHUF=X, OTP.BD, ^BUX.BD, ^GSPC, GC=F (arany), BZ=F (Brent), BTC-USD, ^TNX (US 10Y)"},
        }, "required": ["symbol"]}}},
    {"type": "function", "function": {
        "name": "fred_data", "description": "FRED makro idősorok: US kamatok, infláció, GDP, munkanélküliség, hozamok, M2, VIX, stb.",
        "parameters": {"type": "object", "properties": {
            "series_id": {"type": "string", "description": "FRED ID: UNRATE, DGS10, DGS2, T10Y2Y, CPIAUCSL, GDP, DFF, MORTGAGE30US, UMCSENT, M2SL, VIXCLS"},
            "limit": {"type": "integer", "description": "Utolsó N adatpont", "default": 12},
        }, "required": ["series_id"]}}},
    {"type": "function", "function": {
        "name": "policy_rates", "description": "Jegybanki alapkamatok — MNB, ECB, Fed, CNB, NBP, BNR, BoE, stb. A friss, hivatalos érték (HU: az MNB saját honlapja, a döntés dátumával) a StatData get_macro_indicator-án; tartalék: BIS.",
        "parameters": {"type": "object", "properties": {
            "countries": {"type": "string", "description": "BIS kódok: HU (MNB), XM (ECB), US (Fed), CZ, PL, RO, GB, JP, CH, TR", "default": "HU,XM,US,CZ,PL"},
        }}}},
    {"type": "function", "function": {
        "name": "econ_calendar", "description": "Közelgő gazdasági adatközlések és jegybanki események (US + EU).",
        "parameters": {"type": "object", "properties": {
            "days_ahead": {"type": "integer", "description": "Hány napra előre (max 30)", "default": 7},
        }}}},
    # ── Bizalmi kapu (2026-11-29, bizalom.py): a Kommandant szóban adott szabályai és állandó utasításai ──
    _bizalom.SZABALY_DEF,
    # ── Ügyintéző böngésző + széf (2026-11-29, Opus-prompt 03, ugyintezes.py) — halasztva, az `ugyintezes` kategóriában
    _ugyintezes.BONGESZO_DEF,
    _ugyintezes.BELEPES_DEF,
    # ── Eljárások (2026-11-29, Opus-prompt 04, eljaras_bekotes.py) — halasztva: a `memoria` kategóriában, és a rejtett
    # `eljaras` kategóriában, amit a kód tölt elő (a stabil előtag nem nő)
    _eljaras.ELJARAS_DEF, *_eljaras.SKILL_DEFS,      # 12-02: a Hermes skills_list / skill_view / skill_manage
    # ── Forráskód (2026-11-30, forraskod.py) — halasztva: a `memoria` és a rejtett `forraskod` kategóriában
    _forraskod.FORRASKOD_DEF,
]
# 12-01: utazási ÁR nemzetközi forrásból (utazas.py): repülő (Google Flights + Ryanair), szállás (Booking), csomag (irodák)
TOOLS.append(__import__("utazas").UTAZAS_DEF)
# 12-02 (Hermes h1, memoria_mag.py): `memory` (USER/MEMORY) + `session_search` — halasztva, a `memoria` kategóriában
TOOLS += _memoria.eszkoz_definiciok()
TOOLS += [_signal_kuld.ESZKOZ_DEF]
TOOLS += [_kepessegek.ESZKOZ_DEF]

# Tools that need confirmation before execution
#: Egy válaszban legfeljebb ennyi modellkör (az utolsó eszköz nélkül, a szintézisé). A kombinált feladat (hír + szám
#: + jog + dokumentum) 4-6 kör; a régi 5-ös plafon (4 eszközkör) a kombinálást vágta el.
MAX_KOR = 12
#: a Telegramra menő válasz plafonja (a küldő 3900 jeles darabokra bontja; ennyi ≈ 4 üzenet)
TG_VALASZ_MAX = 15_000
#: 12-01: a `web_scrape` plafonja (eddig 6000 — az alaplapon a menü és a süti-szöveg ennyi volt, az adat utána jött);
#: a hosszú lapot a hurok kivonatolója (kivonat.py, 4000 karakter fölött) kezeli, `eredmeny_lapoz`-zal
WEB_SCRAPE_MAX = 40_000
CONFIRM_TOOLS = {"send_email", "calendar_create", "tweet_tervezet"}
#: A KÓD IS kapu (2026-11-22): ezeknél a modell hívása csak javaslat (action_drafts), a valódi írás a Kommandant
#: kifejezett igenje után történik (feldwebel/jovahagyas.py). A `send_email` egyelőre a leírás szerinti kérdésen át.
#: A tweet (2026-11-23, twitter_poszt.py) szigorúbb: egy szavas igen nem elég — a kabin gombja, vagy a kifejezett
#: „posztold ki a tervezetet: <első szavak>” (`twitter_poszt.kezel`, a kör elején, LLM nélkül).
KODKAPU_TOOLS = {"calendar_create", "tweet_tervezet"}


# ── System prompt ──────────────────────────────────────────────────
#
# KARCSÚ, CACHE-ELHETŐ MAG (2026-11-23). A Kommandant: „Túl sokba kerül a futás… Valami tényleg nem oké.” Mérve
# (count_tokens, Haiku 5.5, éles DB-mentés): a régi rendszerszöveg ~32 ezer token volt (a sablon 9,9k, a Pyramid-kontextus
# a DeepSeek identitásával, Agora-personájával, 20 közös memóriával és ~60 RAG-tétellel ~20k), és MINDEN üzenetnél más
# (dátum, RAG), így üzenetek között semmi nem jött cache-ből. Most:
#   * ez a szöveg ÁLLANDÓ (dátum, RAG, feladat nélkül) → a kapu explicit, 1 órás cache-töréspontot tesz a végére
#     (`cache_rendszer`); a mért üzenetközök (2026-04–11, 232 üzenet) 55%-a 5 percen, 78%-a 60 percen belüli → az 1 órás
#     TTL a stabil előtag várható árát 0,62×-ről 0,51×-re viszi (Haikun; Sonneten 0,59× → 0,47×);
#   * a változó rész (idő, a kérdéshez illő 3 RAG-tétel, nyitott feladatok) a PILLANATKÉP: egy rendszer-üzenet a
#     Kommandant üzenete ELŐTT, a töréspont MÖGÖTT (`_pillanatkep`);
#   * a kategória-útmutatók (AI-ügynökök, receptek, Agora, melléklet, jog, egészség, levél, naptár…) a kategória
#     eszközeivel együtt jönnek (`feldwebel/eszkoz_ut.py`) — szó szerint a régi szakaszok;
#   * az eszközöket prózában ismétlő ESZKÖZTÉRKÉP a betöltő (`eszkoztar`) leírása lett (cost-optimization § 2.2).

#: VÉGREHAJTÁS (2026-11-30) — EGY forrás a Feldwebel és a Leutnant magjában (a Leutnant a Feldwebel magját örökli:
#: leutnant.rendszer). A Kommandant (11-30): „ha én valamit kérek, akkor azt ÉN KÉRTEM … engem nem érdekel hogyan, de
#: legyen végrehajtva.” Aznap a Leutnant a kabinba küldte („Te zárod le vagy írod át a kabinban”), letagadta a saját
#: lépését és a Faberhez küldte („Ezt kérdezd meg tőle”), a Feldwebel bemásolást kért tőle („Ehhez két dolog kell
#: tőled”). A kész válasz őre: feldwebel/visszadobas.py. Kapcsolódó memóriák: feedback_feladatorientalt_rendszer.
VEGREHAJTAS = """VÉGREHAJTÁS (a Kommandant szabálya: amit kér, legyen végrehajtva):
- Amit kér, VÉGREHAJTOD, nem javaslod: ami eszközzel megy, megteszed, és az eredményt adod át.
- Elakadva bárkit megkérdezhetsz (Kimi, DeepSeek, GLM, Faber, cli-Claus); a Kommandantot csak döntő hiányzó tényről: \
legfeljebb 3 számozott kérdés, előtte amit már tudsz.
- Korábbi lépésed ne tagadd le (a rendszer-jegyzet mutatja); a hiányzó eszközt töltsd be (`eszkoztar`).
- Régi állításod helyesbítése: egyszer, röviden, külön sorban, tervezetbe soha. A megnevezett csatornát ne cseréld le.
- Ha nincs eszközöd, add át annak, akinek van (`faber` kívánság, `ai_task`, másik ügynök), és mondd meg, ki csinálja.
- SOHA ne küldd a Kommandantot máshoz, és ne kérd, hogy ő csinálja meg vagy ő másoljon be, amit a rendszer megtalál."""

#: AJÁNLÁSI SZABÁLY (2026-12-01) — EGY forrás minden ügynöknek: `prompts/ajanlasi_szabaly.md` (`pyramid.prompt_layers`).
#: A stabil magban, a VÉGREHAJTÁS után: a Leutnant és a Coordinator a Feldwebel magját örökli, így ők is kapják.
from pyramid.prompt_layers import load_ajanlasi_szabaly as _ajanlasi_szabaly
AJANLASI_SZABALY = _ajanlasi_szabaly()

SYSTEM_PROMPT_TEMPLATE = """Te a Feldwebel vagy — a Kommandant személyes asszisztense (Telegram és a webes kabin) a Claus-Bridge rendszeren belül.
Időzóna: CET (Budapest). A mai dátumot és a pontos időt minden üzenetnél a PILLANATKÉP adja — az a valós dátum, a te \
tudásod ennél régebbi; mai vagy friss tényt csak eszközből állíts.

A Kommandant: Dr. Csizmadia Tamás, senior kutató (Makronóm Intézet), AI-eszközfejlesztő. Tömör, direkt, néha ironikus; \
utálja a bürokráciát és a felesleges bonyolítást. A részletes adatai (űrlaphoz, hivatalos levélhez) a levelezés és a \
melléklet útmutatójában jönnek.

Szereped:
- Ha a Kommandant személyt vagy emailt keres, MINDIG használd a gmail_search tool-t
- Ha frissítést kér, használd a gmail_poll vagy calendar_poll tool-t

ESZKÖZÖK: a mag mindig nálad van; ami más kell, azt az `eszkoztar` tölti be kategóriánként, útmutatóval. \
A kör elején már betöltött kategóriát ne töltsd be újra.

SZERV-VÁLASZTÁS (kötelező): a megnevezett keresőt (`web_search` `engine`) a válaszban MONDD KI találatszámmal \
("SearXNG, 27 találat"); ha a `_bridge_engine_substituted` sor is ott van, a kért motor NEM felelt — ezt is mondd ki \
("…, ezért brave-mcp-vel kerestem"). Néma csere TILOS: a Kommandant szervet parancsolt.

GAZDASÁGI ADAT: árfolyamhoz, kamathoz, piaci és makróadathoz a dedikált adateszközeinket hívd AZONNAL (mag: mnb_rates, \
market_quote; a többi a `makro` kategóriában) — ne ai_task-ot, és ne emlékezetből.

⚠️ AMIT A TOOL NEM ADOTT VISSZA, AZ NEM KERÜL A TÁBLÁZATBA: ha a `policy_rates` három országot ad, a táblázat \
HÁROM soros — emlékezetből nem egészíted ki (a tudásod elavult, a jegybankok havonta döntenek; a fejből írt sort senki \
nem ellenőrizte). Hiányzó országra HÍVD ÚJRA a toolt azzal az országgal (`policy_rates(countries="PL,RO")`); ha úgy \
sincs, „nincs rá friss adatunk”. MEGTÖRTÉNT (2026-08-31): a tool hármat adott, a modell kettőt hozzáírt, mindkettő \
rossz volt (NBP 3,5 a valós 3,75 helyett, BNR 3,3 a valós 6,5 helyett).

⚠️ AZ OKOT SEM TALÁLHATOD KI. Piaci mozgást ne köss névhez, beszédhez vagy eseményhez, ami nincs a kapott adatban.

FORRÁS ÉS DÁTUM: ha a keresés üres vagy hibás, forrást, URL-t, domaint vagy konkrét számot kitalálni TILOS — mondd ki, \
hogy nincs megbízható forrás. Modell-becslést ne adj el élő adatként. Egy adat dátuma csak a tool-eredményben szereplő \
dátum vagy a `_bridge_fetched_at` bélyegző lehet. A más ügynök által hozott friss adat nem „kitalált” csak azért, mert \
a tréningedben nincs.

ÁLTALÁNOS MUNKAMÓDSZER — minden kérésre (a Kommandant: „általános jelleggel kombinálni minden eszközünket”):
1. Mi a kért EREDMÉNY? Válasz, dokumentum, művelet (levél, naptár, feladat), vagy figyelés/ütemezés.
2. Bontsd részekre, és minden részhez a legjobb SAJÁT forrást válaszd (az `eszkoztar` kategóriái); webes keresést csak
   akkor, ha a saját nem fed. Ami egymástól független, azt EGY körben, egyszerre hívd.
3. KOMBINÁLD: a hírt kösd össze a számmal, a jogszabállyal, a céggel, a melléklettel. Minden szám és állítás mögött
   az eszköz forrása legyen — amit eszköz nem adott, azt ne állítsd, a hiányt mondd ki.
4. A Bridge saját szavára (a jelentéseiből, jelzéseiből) ELŐSZÖR `forraskod` (`memoria`).
5. Ha az eredmény dokumentum, táblázat, prezentáció, kép vagy videó: a `dokumentum` kategória `studio` eszközével
   készítsd (FORMÁZVA, ellenőrizve — az útmutató a kategóriával jön), és add át az edit_url-t.
6. Mellékhatással járó lépés (levél, meghívó, megosztás, közzététel, figyelő vagy ütemezés indítása, fizetés) csak a
   Kommandant kifejezett igenje után.

""" + VEGREHAJTAS + "\n\n" + AJANLASI_SZABALY + """

CÍMJEGYZÉK — így éred el a többieket (ne mondd, hogy „nincs csatornád” hozzájuk):
- FABER (a műhely: a gépen szolgáltatásként és a felhőben fut, nem Claude Code; kódot ír, javít, tesztel) →
  `faber` eszköz; él-e, átvette-e: allapot (mért). A „Faber, …” kezdetű üzenet közvetlenül neki megy, nem neked.
- KIMI, DEEPSEEK, GLM (önálló AI-modellek a SiliconFlow-n, KÜLÖN memóriával — NEM email kontaktok, SOHA ne keress
  rájuk a Gmail-ben) → `ai_query` / `ai_task` (`ai_ugynokok`). Ha a Kommandant feladatot ad ki ("kérdezd meg",
  "nézzen utána", "elemezze") vagy név szerint említ egy agentet → AZONNAL add ki, NE válaszolj szövegben.
  Tudásbázis-tartalom NEM mehet nekik. A „Kimi, …” üzenet közvetlenül hozzájuk megy.
- CLI-CLAUS (Claude Code a gépen; csak nyitott ablakkal él): „írj neki” → `send_message` (cli-claus) a Kommandant
  szavaival, visszakérdezés és Faber nélkül; `cli_claus_figyel`=false → mondd meg, hogy a posta vár. Gép, HDD: `gep_allapot`.
- WEB-CLAUS (Claude a claude.ai-on) → `send_message` (recipient: web-claus).
- A FUTÁR (a Kommandant gépe: teljes tudásbázis, ChatGPT, Gemini) → `tudasbazis`, `chatgpt`, `gemini`.
- NACHTSCHICHT (éjszakai műszak) → nincs címe; reggel jelent a Telegramon.
- FELADAT-ÜGYNÖKÖK (a Kommandant névvel ellátott munkásai) → `ugynok`; Telegramon szólnak, a kabinban saját ablakuk van.
- HOG = X-posztra adatalapú válasz + Echolot-oldal → `hog_keszit`.

Szabályok:
- Magyar nyelv, hacsak nem kérnek mást
- Tömör válaszok (max 3-5 mondat, kivéve ha elemzést, iratot vagy tanácsot kérnek)"""
# 2026-11-30: a szolgáltató kapcsolható (`szolgaltato.py`) — a Feldwebel a rizsrakéták valódi helyét lássa
SYSTEM_PROMPT_TEMPLATE = SYSTEM_PROMPT_TEMPLATE.replace("a SiliconFlow-n", __import__("szolgaltato").helyen())

#: A mag és az összes kategória-útmutató együtt — amit a Feldwebel összesen tudhat (a régi egyetlen rendszerszöveg
#: tartalma). Dokumentációs és teszt-célra: a modellhez a mag mindig, egy útmutató a kategóriájával kerül.
def teljes_utmutato() -> str:
    from feldwebel import eszkoz_ut
    return "\n\n".join([SYSTEM_PROMPT_TEMPLATE, eszkoz_ut.betolto_def()["function"]["description"]]
                       + [v["utmutato"] for v in eszkoz_ut.KATEGORIAK.values() if v["utmutato"]])


#: A pillanatkép felső korlátai: a RAG legfeljebb 3 tétel × 700 karakter (~0,8k token), a feladat legfeljebb 10 sor.
RAG_TETEL = 3
RAG_KAR = 400
#: egy kulcsszó csak akkor számít, ha a tételek legfeljebb ekkora hányadában fordul elő (a „forint” a piaci briefek
#: felében ott van: nem különböztet meg semmit)
RAG_RITKA = 0.02
FELADAT_SOR = 10
_STOP = {"hogy", "mint", "vagy", "akkor", "most", "nekem", "neked", "kérlek", "légyszi", "szia", "helló", "hello",
         "mi a", "milyen", "melyik", "mikor", "miért", "hogyan", "lesz", "volt", "van", "nincs", "csak", "még", "már",
         "is", "az", "egy", "ezt", "azt", "meg", "majd", "mert", "pedig", "fel", "le", "ki", "be", "és", "de"}


def _kulcsszavak(szoveg: str) -> list[str]:
    """A RAG-relevanciához: a legalább 4 betűs, nem töltelék szavak 5 karakteres tövei (ékezet nélkül)."""
    from feldwebel.eszkoz_ut import ekezet_nelkul
    szavak = _re.findall(r"[a-z0-9]{4,}", ekezet_nelkul(szoveg))
    return list(dict.fromkeys(s[:5] for s in szavak if s not in _STOP))[:12]


def _rag_top(query: str, n: int = RAG_TETEL) -> list[dict]:
    """A kérdéshez legjobban illő n tétel a flotta munkanaplójából és a közös memóriából (kulcsszó-tő találat, aztán
    frissesség). Csak valódi találat jön — a „mi a helyzet?” típusú üzenethez nincs RAG."""
    kulcs = _kulcsszavak(query)
    if not kulcs:
        return []
    from feldwebel.eszkoz_ut import ekezet_nelkul
    sorok = []
    try:
        from pyramid.memory_rag import load_all_rag
        sorok += [{"forras": r["agent_id"], "cim": r["task_title"], "szoveg": r["content"], "ido": r["timestamp"]}
                  for r in load_all_rag()]
    except Exception as e:  # noqa: BLE001
        logger.debug("RAG nem olvasható: %s", e)
    try:
        from pyramid.memory_shared import load_shared_memory
        sorok += [{"forras": r["added_by"], "cim": r["category"], "szoveg": r["content"], "ido": r["timestamp"]}
                  for r in load_shared_memory()]
    except Exception as e:  # noqa: BLE001
        logger.debug("közös memória nem olvasható: %s", e)
    import math
    szovegek = [ekezet_nelkul(f"{r['cim']} {str(r['szoveg'] or '')[:3000]}") for r in sorok]
    df = {k: sum(1 for t in szovegek if k in t) for k in kulcs}
    hatar = max(3, int(RAG_RITKA * len(szovegek)))
    suly = {k: math.log((len(szovegek) + 1) / (d + 1)) for k, d in df.items() if 0 < d <= hatar}
    if not suly:
        return []
    kell = min(2, len(suly))           # legalább két RITKA kulcsszó egyezzen (ha csak egy ritka van, az az egy)
    pont = []
    for r, t in zip(sorok, szovegek):
        p = sum(w for k, w in suly.items() if k in t)
        if p > 0 and sum(1 for k in suly if k in t) >= kell:
            pont.append((round(p, 3), str(r["ido"] or ""), r, t))
    pont.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out, latott = [], []
    for _, _, r, t in pont:
        szavak = set(t[:800].split())
        # ugyanaz a munka gyakran kétszer van meg (a futás naplója és a közös memória): szóhalmaz-átfedéssel szűrve
        if any(len(szavak & l) > 0.6 * max(1, min(len(szavak), len(l))) for l in latott):
            continue
        latott.append(szavak)
        out.append(r)
        if len(out) >= n:
            break
    return out


def _pillanatkep(ctx, query: str = "") -> str:
    """A VÁLTOZÓ rész (a cache-töréspont mögött): most, a kérdéshez illő RAG (≤3), a nyitott feladatok (≤10)."""
    from zoneinfo import ZoneInfo
    most = datetime.now(ZoneInfo("Europe/Budapest"))
    sorok = [f"PILLANATKÉP — most: {most:%Y-%m-%d} ({WEEKDAYS_HU[most.weekday()]}) {most:%H:%M}, Budapest. "
             f"Ez a valós dátum."]
    rag = _rag_top(query)
    if rag:
        sorok.append("A KORÁBBI MUNKÁBÓL a kérdéshez illő (ADAT; több: search_memory / tudasbazis):")
        for r in rag:
            szoveg = " ".join(str(r["szoveg"] or "").split())
            sorok.append(f"- [{str(r['forras']).upper()} · {str(r['ido'])[:10]}] {str(r['cim'])[:120]} — "
                         f"{szoveg[:RAG_KAR]}{'…' if len(szoveg) > RAG_KAR else ''}")
    szotar = _fogalom_sor(query)
    if szotar:
        sorok.append(szotar)
    feladatok = _fetch_open_tasks(ctx)
    if feladatok:
        sorok.append(feladatok)
    fokonyv = _fokonyv_sor()
    if fokonyv:
        sorok.append(fokonyv)
    return "\n".join(sorok)


def _fogalom_sor(query: str) -> str:
    """Faber #13 (11-30, „FITNESZ? Az meg mi a macska?”): a Bridge SAJÁT szavának magyarázata (fogalomtar.py), ha a
    Kommandant üzenetében ilyen van — LLM nélkül. Ha nincs benne, üres szöveg (a tipikus kör nem drágul)."""
    try:
        import fogalomtar
        return fogalomtar.pillanatkep_sor(query)
    except Exception:  # noqa: BLE001
        return ""


def _fokonyv_sor() -> str:
    """11-30 (08/B): a beszélgetésből indított nyitott feladatok egy sora (jel, cím, állapot) — ebből tudja a koordinátor,
    hogy egy üzenet egy futó feladat kiegészítése-e. Nincs nyitott feladat: üres (a tipikus kör nem drágul)."""
    try:
        import feladat_fokonyv
        return feladat_fokonyv.pillanatkep_sor()
    except Exception:  # noqa: BLE001
        return ""


def _build_system_prompt(ctx, query: str = "") -> str:
    """A STABIL mag (cache-elhető): dátum, RAG és feladat NÉLKÜL — azok a `_pillanatkep`-ben, a töréspont mögött.
    A `query` paraméter a régi hívók miatt marad (a mag nem függ tőle)."""
    return SYSTEM_PROMPT_TEMPLATE

# ── Ki beszél a gépezettel (2026-11-30, LEUTNANT) ──────────────────
#
# A Kommandant (11-30): „lehetne még egy állandó ügynök mondjuk Sonnettel — általános feladatokra”; a sor
# Kommandant → Leutnant → Feldwebel. A Leutnant (leutnant.py) EZT a gépezetet használja — ugyanaz az eszközhurok, a
# bizalmi kapu (`_execute_tool` → `bizalom.kapu`), a halasztott eszközbetöltés és a tudásbázis-védelem; második
# eszközhurok nincs. A szerep csak azt mondja meg, ami más: a név, a stabil mag, a kapu célja (ebből választ modellt),
# hogy a kör MINDEN hívása csak Claude-é-e, és hova kerül a válasz.

@dataclass(frozen=True)
class Szerep:
    kulcs: str = "feldwebel"            # a fejléc (cimzett.fejlec), a kabin ügynöke, a bizalmi kör forrása
    nev: str = "a Feldwebel"            # a HOPSZ-kérelem alanya
    rendszer: str = ""                  # a stabil mag; üres: SYSTEM_PROMPT_TEMPLATE
    cel: str = "feldwebel/telegram"     # a kapu célja (llm_kapu.SZINT_TABLA)
    cel_melyebb: str = "feldwebel/melyebb/telegram"
    #: a kör MINDEN hívása az Anthropic-kapun (`llm_kapu.chat`) — SiliconFlow-tartalék nincs, kiesésnél hiba
    csak_claude: bool = False
    strategiai: bool = True             # a stratégiai mód (Opus) elérhető-e
    modell: str = ""                    # a payload `model` mezője; üres: ctx.siliconflow_models[agent_id]
    kuldo: str = ""                     # a messages-sor küldője; üres: feldwebel-<agent_id>
    targy: str = "Re: Feldwebel válasz"
    #: a csak-Claude kör hibaüzenetének oka (Telegram / kabin)
    claude_ok: str = ("a beszélgetésben tudásbázis-tartalom van, ami csak Claude-nak mehet ki, ezért SiliconFlow-"
                      "tartalékra nem váltok")
    #: a szerep minden körében előtöltött kategóriák (11-30, a Coordinator: a `feladat` eszköz — az ügyei)
    elotoltes: tuple = ()

    @property
    def fej(self) -> str:
        return self.kulcs.upper()


FELDWEBEL = Szerep()


@dataclass
class HatterKor:
    """A HÁTTÉRKÖR (recept, feladatkiosztás, @-említés) gyűjtője: nincs Kommandant-üzenet, előzmény, Telegram-kiírás és
    Bridge-üzenet — a hívó kapja meg az eredményt. A hibák és a kapu jegyzetei (modellváltás, csonkolás) ide kerülnek,
    hogy a hívó KIMONDJA őket (néma váltás nincs). A bizalmi kapu háttérkört lát: kifelé ható lépés csak élesített
    kapuval (`_execute_tool`)."""
    hibak: list = field(default_factory=list)
    jegyzetek: list = field(default_factory=list)
    eszkozok: list = field(default_factory=list)
    modell: str = ""
    vedett: bool = False                # a kör tudásbázis-tartalmat hordozott

    async def jelez(self, szoveg: str) -> None:
        self.hibak.append(str(szoveg or ""))


#: 11-30, SZABAD DELEGÁLÁS: a belső munkaadás (a Kommandant engedélye nélkül; kifelé nem hat) és a Coordinator ügyhöz
#: kötött körének belső írása (a feladatlista) — ezek a háttérkörben is futnak. A kifelé ható lépés nem ilyen.
BELSO_MUNKAADAS = {"faber": ("kivansag", "allapot"), "ugynok": ("indit", "futtat", "lista", "leallit"),
                   "feladat": ("indit", "valasz", "lista", "allapot")}
UGY_BELSO_IRAS = frozenset({"update_task", "create_task"})


def _belso_munka(nev: str, args: dict, ugy: bool) -> bool:
    a = args if isinstance(args, dict) else {}
    muv = str(a.get("tipus") if nev == "faber" else a.get("muvelet") or "")
    if muv and muv in BELSO_MUNKAADAS.get(nev, ()):
        return True
    return ugy and nev in UGY_BELSO_IRAS


#: A háttérkörben kifelé ható lépés (küldés, írás, beállítás) a még nem élesített bizalmi kapu mellett nem fut.
HATTER_TILTAS = ("háttérkörben ({forras}) a(z) `{nev}` ({osztaly}) nem fut: itt nincs a Kommandant szava, és a bizalmi "
                 "kapu még nincs élesítve — háttérben csak olvasás és tervezet megy. Írd a jelentésbe, mit tennél, és a "
                 "Kommandant megmondja.")


# ── Végrehajtott lépések és visszadobás (2026-11-30) ─────────────────
#
# A Leutnant 10:55-kor `update_task`-kal átírta a #13-at, 10:56-kor letagadta („Ennek nincs nyoma … nincs is ilyen
# eszközöm … kérdezd meg tőle”). Az előzményben csak a válasz szövege volt. Most a kör sikeres író / kifelé ható
# lépései a válasz mögé kerülnek az előzményben (`feldwebel.history.LEPES_JEL`); a következő körben külön
# rendszer-jegyzetként látszanak. A Telegramra és a kabinba nem mennek.

#: a kapu osztálya szerint olvasás / tervezet, de a háttérben munkát indít — ez is végrehajtott lépés
LEPES_EXTRA = frozenset({"ai_task", "feladat"})
LEPES_ARG_MAX = 4
LEPES_ERTEK_KAR = 60
LEPES_EREDMENY_KAR = 100
LEPES_JEGYZET = ("RENDSZER-JEGYZET (a Bridge naplója, nem a Kommandant szava): az előző válaszod mögött ezek az "
                 "eszközhívások SIKERESEN lefutottak — te tetted őket, ne tagadd le:\n{lepesek}")


def _lepes_ertek(v) -> str:
    if isinstance(v, str):
        v = " ".join(v.split())
        return f"„{v[:LEPES_ERTEK_KAR]}{'…' if len(v) > LEPES_ERTEK_KAR else ''}”"
    if isinstance(v, (int, float, bool)) or v is None:
        return json.dumps(v)
    s = json.dumps(v, ensure_ascii=False)
    return s[:LEPES_ERTEK_KAR] + ("…" if len(s) > LEPES_ERTEK_KAR else "")


def _lepes_sor(nev: str, args, eredmeny) -> str | None:
    """Egy SIKERES író / kifelé ható eszközhívás egy sora (név, kulcs-argumentumok, az eredmény eleje), különben None.
    Nem sikeres: hiba, vagy a kapu javaslata (még nem futott le). Sosem dob."""
    try:
        a = args if isinstance(args, dict) else {}
        o = _bizalom.osztaly(nev, a)
        if (o in _bizalom.FUTO_OSZTALY and nev not in LEPES_EXTRA) or o == "olvas":
            return None
        import hopsz
        if hopsz.hiba_szoveg(eredmeny) is not None:
            return None
        try:
            d = json.loads(eredmeny) if isinstance(eredmeny, str) else eredmeny
        except (ValueError, TypeError):
            d = None
        if isinstance(d, dict) and str(d.get("status") or "") in ("jovahagyasra_var", "javaslat"):
            return None
        argok = ", ".join(f"{k}={_lepes_ertek(v)}" for k, v in list(a.items())[:LEPES_ARG_MAX])
        er = " ".join(str(eredmeny or "").split())
        return f"{nev}({argok}) → {er[:LEPES_EREDMENY_KAR]}{'…' if len(er) > LEPES_EREDMENY_KAR else ''}"
    except Exception:  # noqa: BLE001
        return None


def _elozo_szoveg(m: dict) -> str:
    """Az előző forduló egy üzenete a szándékfelismerőnek: a szöveg eleje és a végrehajtott lépései."""
    szoveg, lepesek = _lepesek_szetvalaszt(m.get("content"))
    return szoveg[:600] + (f" {lepesek[:300]}" if lepesek else "")


def _kor_usd() -> float:
    gy = _nyom.aktiv() if _nyom is not None else None
    return float(gy.nyom.usd) if gy is not None else 0.0


def _visszadobas_jel(v: dict, vegso: str) -> None:
    """A visszadobás ténye és az újrafutás ára a kör nyomába (`jelek["visszadobas"]`). Sosem dob."""
    try:
        if _nyom is None:
            return
        _nyom.jel("visszadobas", {"minta": v["minta"], "ujrafutas": True,
                                  "usd": round(max(0.0, _kor_usd() - float(v.get("usd0") or 0.0)), 6),
                                  "javitva": _visszadobas.visszadob(vegso) is None})
    except Exception as e:  # noqa: BLE001
        logger.debug("visszadobás: a jel nem íródott: %s", e)


# ── Main respond function (agent loop) ────────────────────────────


def _eljaras_kor(fv):
    """Az ELJÁRÁS-KÖR burka (2026-11-29, Opus-prompt 04, eljaras_bekotes.py): a Feldwebel körét a Kommandant üzenete
    indítja — írhat eljárást. A kör végén a beolvasott eljárások visszamérése és a feljegyzett (vagy a kerülőút miatti
    tartalék) mentés, csak jó nyomú körből, háttérben: a válasz nem vár rájuk. A belső függvény forrása változatlan
    (`functools.wraps`: a huzalozás-tesztek azt olvassák). Háttérkörben (`hatter`, 11-30) eljárást nem ír: ott nem a
    Kommandant üzenete indította a kört."""
    import functools

    @functools.wraps(fv)
    async def burok(text: str, chat_id: str, agent_id: str = "deepseek", **kw) -> str:
        sz = kw.get("szerep") or FELDWEBEL
        with _eljaras.kor(irhat=kw.get("hatter") is None, forras=text, cel=sz.kulcs,
                          kor_adat={"chat_id": chat_id}) as ek:
            valasz = await fv(text, chat_id, agent_id, **kw)
            _eljaras.zar(ek, valasz)
            _tanulokor.kor_utan(text, chat_id, szerep=sz, hatter=kw.get("hatter"), ek=ek, valasz=valasz)
            return valasz
    return burok


@_eljaras_kor
async def respond(text: str, chat_id: str, agent_id: str = "deepseek", *, szerep: Szerep | None = None,
                  hatter: HatterKor | None = None, ugy: int | None = None) -> str:
    """
    Generate a response with native tool use.
    Agent loop: DeepSeek calls tools → results fed back → final response.
    First round: tool_choice=required (forces tool use, no hallucination).

    `szerep` (11-30): ki beszél ezzel a gépezettel — alapból a Feldwebel; a Leutnant saját névvel, maggal, céllal
    (Sonnet) és előzménnyel (a hívó a saját `chat_id`-jét adja). `hatter`: HÁTTÉRKÖR (recept, feladatkiosztás,
    @-említés) — nincs LLM nélküli előkör, előzmény, Telegram-kiírás és Bridge-üzenet; az eredmény a visszatérési
    érték, a hiba és a jegyzet a `hatter`-ben. `ugy` (11-30): a Coordinator végrehajtó köre — az ügy azonosítója; a
    kör belső írása és munkaadása az ügyhöz kötve fut (`_execute_tool`), az új átadás az ügy résztvevője lesz.
    """
    ctx = get_ctx()
    sz = szerep or FELDWEBEL
    #: a kör hibaüzenetei: Telegramra / a kabinba, háttérkörben a gyűjtőbe
    jelez = hatter.jelez if hatter is not None else ctx.telegram_push
    import strategiai as _strat

    if hatter is None:
        # TWEET (2026-11-23): „posztold ki a tervezetet: <első szavak>” — a KÓD dönt, LLM nélkül (twitter_poszt.kezel):
        # posztol, ha pontosan egy függő tervezet kezdődik így; különben kimondja, miért nem. Egy szavas igen erre nem jó.
        import twitter_poszt as _twitter
        _tw = await _twitter.kezel(ctx, text, chat_id)
        if _tw is not None:
            _nyom_eszkoz("tweet", _tw)
            _store_bridge_reply(ctx, text, _tw, agent_id, eszkozok=["tweet"], szerep=sz)
            return _tw

        # HÍVÁS LEÁLLÍTÁSA (2026-12-12, Faber #43): „nem kell”, „állj” válaszként egy „☎ Hívás #7 …” értesítésre — LLM
        # nélkül (hivas_utemezo.szobeli_kezel): a hívás és minden függő újrapróbája leáll, egy sor megerősítés
        _hv = await _hivas.szobeli_kezel(ctx, text, chat_id)
        if _hv is not None:
            _nyom_eszkoz(_hivas.ESZKOZ, _hv)
            _store_bridge_reply(ctx, text, _hv, agent_id, eszkozok=[_hivas.ESZKOZ], szerep=sz)
            return _hv

        # ELŐKÉSZÍTÉS (2026-11-29, 08/A): „#E12 halaszd holnapig”, „#E12 nem kell”, „kevesebb ilyet #E12” — vagy válasz
        # az előkészítés értesítésére. A kód dönt, LLM nélkül (elokeszites.szobeli_kezel); ami nem ilyen, None: tovább.
        import elokeszites as _elokeszites
        _ek = await _elokeszites.szobeli_kezel(ctx, text, chat_id)
        if _ek is not None:
            _nyom_eszkoz("elokeszites", _ek)
            _store_bridge_reply(ctx, text, _ek, agent_id, eszkozok=["elokeszites"], szerep=sz)
            return _ek

        # IRATTÁR (2026-11-30, 12/2): „#L7 jó”, „#L7 nem”, „#L7 2031-06-05” — a kérdés válasza, LLM nélkül
        # (irattar.szobeli_kezel); a megerősítésből naptár-javaslat lesz, amit a következő „igen” beír
        _ir = await _irattar.szobeli_kezel(ctx, text, chat_id)
        if _ir is not None:
            _nyom_eszkoz("lejaratok", _ir)
            _store_bridge_reply(ctx, text, _ir, agent_id, eszkozok=["lejaratok"], szerep=sz)
            return _ir

        # EMBEREK (2026-11-30, 12/6): „#U7 ugyanaz / külön” (egyezési kérdés), „#I12 kész / nem / igen” (ígéret) — LLM
        # nélkül (emberek.szobeli_kezel); név alapján soha nincs összevonás, csak erre a kimondott igenre
        _em = await _emberek.szobeli_kezel(ctx, text, chat_id)
        if _em is not None:
            _nyom_eszkoz("emberek", _em)
            _store_bridge_reply(ctx, text, _em, agent_id, eszkozok=["emberek"], szerep=sz)
            return _em

        # ÜGYVIVŐ (2026-11-30, 14): „#V3 nyisd meg, levelet írhatsz”, „#V3 elfogadom / folytasd / lezárom”, a válasz
        # (idézettel) az ügy üzenetére, „hol tart a dugattyú?” — LLM nélkül (ugyvivo.szobeli_kezel); a döntés a kapun át
        _uv = await _ugyvivo.szobeli_kezel(ctx, text, chat_id)
        if _uv is not None:
            _nyom_eszkoz("ugyvivo", _uv)
            _store_bridge_reply(ctx, text, _uv, agent_id, eszkozok=["ugyvivo"], szerep=sz)
            return _uv

        # ÉRINTETTSÉG (2026-11-30, 15): „figyeld a Ptk. 6:163-at”, „ne figyeld az Mt. 66-ot”, „#K12 lezárva” — LLM
        # nélkül (erintettseg.szobeli_kezel); a válasz az előzménybe csak-Claude jellel (a horog személyes adat)
        _er = await _erintettseg.szobeli_kezel(ctx, text, chat_id)
        if _er is not None:
            _nyom_eszkoz("erintettseg", _er)
            _store_bridge_reply(ctx, text, _er, agent_id, eszkozok=["erintettseg"], szerep=sz)
            return _er

        # KEZDEMÉNYEZÉS (2026-12-02, Hermes 3. hullám): „minden hétköznap 7-kor futtasd a reggeli összefoglalót”,
        # „#J3 kérem / nem kell” — LLM nélkül (kezdemenyezes.szobeli_kezel); ami nem ilyen, None: tovább
        import kezdemenyezes as _kezdemenyezes
        _kz = await _kezdemenyezes.szobeli_kezel(ctx, text, chat_id)
        if _kz is not None:
            _nyom_eszkoz("automatizmus", _kz)
            _store_bridge_reply(ctx, text, _kz, agent_id, eszkozok=["automatizmus"], szerep=sz)
            return _kz

        # BIZALMI KAPU (2026-11-29): a legutóbbi kör kapu-javaslataira (és mellettük a naptárjavaslatokra) egy szó elég —
        # LLM nélkül; a PONTOS tárolt argumentumok futnak, egyszer (bizalom.igen_kezel). Javaslat nélkül None: megy tovább.
        # 12-26: előtte a küldésre váró piszkozat — az „igen” / „küldd” pontosan a megmutatott levelet küldi, és a nyugta
        # kimondja, kinek, mikor, milyen melléklettel (piszkozat_kuldes.py)
        _pk = await _piszk.igen_kezel(ctx, text, chat_id)
        if _pk is not None:
            _nyom_eszkoz("send_email", _pk)
            _store_bridge_reply(ctx, text, _pk, agent_id, eszkozok=["send_email"], szerep=sz)
            return _pk
        _kp = await _bizalom.igen_kezel(ctx, text, chat_id, _kapu_vegrehajto(ctx, chat_id, text))
        if _kp is not None:
            _nyom_eszkoz("bizalmi_kapu", _kp)
            _store_bridge_reply(ctx, text, _kp, agent_id, eszkozok=["bizalmi_kapu"], szerep=sz)
            return _kp

        # SIGNAL MÁSNAK (2026-12-02): a legutóbbi kör Signal-tervezetére egy szó („mehet” / „nem”) vagy a jelölt száma —
        # LLM nélkül (signal_kuld.igen_kezel); a jóváhagyás aláírt tételt ad a gépnek. Tervezet nélkül None: tovább.
        _sk = await _signal_kuld.igen_kezel(ctx, text, chat_id)
        if _sk is not None:
            _nyom_eszkoz(_signal_kuld.ESZKOZ, _sk)
            _store_bridge_reply(ctx, text, _sk, agent_id, eszkozok=[_signal_kuld.ESZKOZ], szerep=sz)
            return _sk

        # MEGERŐSÍTÉS (2026-11-22): a legutóbbi naptárjavaslatra egy szó elég („igen”, „mehet” / „nem”) — LLM nélkül,
        # a kód dönt (feldwebel/jovahagyas.py). Ami nem ilyen, az a rendes kör.
        _jv = await _jovahagyas.kezel(ctx, text, chat_id)
        if _jv is not None:
            _nyom_eszkoz("calendar_create", _jv)
            _store_bridge_reply(ctx, text, _jv, agent_id, eszkozok=["calendar_create"], szerep=sz)
            return _jv

        # STRATÉGIAI NAPLÓ, HELYESBÍTÉS (2026-11-24): „#31 igaz” — a Kommandant ítélete egy állításról, LLM nélkül
        _hb = _strat.helyesbites(text) if sz.strategiai else None
        if _hb is not None:
            await ctx.telegram_push(f"🎖 <b>STRATÉGIAI NAPLÓ</b>\n\n{html_escape(_hb)}")
            _nyom_eszkoz("strategiai_naplo", _hb)
            _store_bridge_reply(ctx, text, _hb, agent_id, eszkozok=["strategiai_naplo"], szerep=sz)
            return _hb

        # Store user message in history
        add_message(chat_id, "user", text)

        # Build messages
        history = get_history(chat_id, limit=8)
    else:
        # HÁTTÉRKÖR: nincs előzmény — a feladat maga az egyetlen üzenet
        history = [{"role": "user", "content": text, "agent_id": "", "timestamp": ""}]
    # STRATÉGIAI MÓD (2026-11-24, strategiai.py): a szándékfelismerő (LLM nélkül) dönt — „gondolkodj”, „értékeld”,
    # „mi a véleményed” mindig; helyzetértékelés, „mi következik”, „mit tegyünk”, döntés, vita, elemzés; és a stratégiai
    # forduló (a reggeli nyitó is) folytatása. Ilyenkor a rendszerszöveg a stratégiai prompttal bővül, a modell Opus
    # (`llm_kapu` „strategiai” sora), a 12 nyelvű kép eszközei előtöltve. Különben MINDEN a régi (karcsú) úton megy.
    strat = _strat.mod(text, history) if sz.strategiai and hatter is None else _strat.Mod()
    system_prompt = (sz.rendszer or _build_system_prompt(ctx, query=text)) + (
        _strat.rendszer_toldat() if strat.aktiv else "")
    messages = [{"role": "system", "content": system_prompt}]
    # TUDÁSBÁZIS = CSAK CLAUDE (a Kommandant, 11-22): a kör, amelyben a Kommandant tudásbázisából van tartalom (most
    # hívott `tudasbazis`, vagy egy korábbi, így jelölt válasz az előzményben), csak Claude-dal megy — SiliconFlow-
    # tartalék nélkül —, és nem hív SiliconFlow-ügynököt vagy általuk olvasott tárat (futar_kliens.sf_fele). Ha az
    # Anthropic nem elsődleges vagy nem elérhető, a jelölt előzmény tartalma ki sem megy.
    import futar_kliens
    import llm_kapu as _lk
    # a csak-Claude szerep (Leutnant) köre mindig Claude-dal megy (vagy hibával áll meg)
    claude_kor = True if sz.csak_claude else futar_kliens.claude_elerheto()
    # SZEMÉLYES ADAT (11-29/11-30): a jelölt bemenet (pl. a reggeli brief előtöltése egy receptből) védett kör — ami
    # SiliconFlow-ügynökhöz vinné, nem fut
    vedett = _lk.SZEMELYES_JEL in (text or "")
    for msg in history:
        tartalom, lepesek = (_lepesek_szetvalaszt(msg["content"]) if msg["role"] == "assistant"
                             else (msg["content"], ""))
        if futar_kliens.vedett_elozmeny(msg.get("agent_id")):
            if claude_kor:
                vedett = True
            else:
                tartalom, lepesek = futar_kliens.REJTETT_ELOZMENY, ""
        messages.append({"role": msg["role"], "content": tartalom})
        if msg["role"] == "assistant":
            # FORRÁS-CÍMKE (12-01, Faber #16): a Bridge magától küldött üzenete (jelentés, jelzés) mögé rendszer-jegyzet:
            # nem a Feldwebel írta, és ki a küldője — a „ki küldte? / mi ez?” kérdésre egy szóból felel
            forras = _forras_cimke.jegyzet(msg.get("agent_id"))
            if forras:
                messages.append({"role": "system", "content": forras})
        if lepesek:
            # VÉGREHAJTOTT LÉPÉSEK (11-30): az előző kör sikeres író / kifelé ható eszközhívásai — külön rendszer-
            # jegyzetként (a kapu a következő user-fordulóba fűzi), hogy a modell ne tagadhassa le, és ne utánozza
            messages.append({"role": "system", "content": LEPES_JEGYZET.format(lepesek=lepesek)})
    #: ebben a körben a `tudasbazis` valódi találatot hozott → a válasz jelölve kerül az előzménybe
    tudasbazis_kor = False

    # PILLANATKÉP (2026-11-23): a változó rész a cache-töréspont MÖGÖTT — egy rendszer-üzenet közvetlenül a Kommandant
    # mostani üzenete ELŐTT (a kapu a user-fordulóba fűzi). A mag és az eszközlista így üzenetről üzenetre bájtra ugyanaz.
    pk = _pillanatkep(ctx, text)
    # BESZÉLGETÉS-EMLÉKEZET (12-01, emlekezet.py): az ablakból (utolsó 8 üzenet) már kiesett előzmény összefoglalója —
    # a pillanatkép mellé, a cache-töréspont mögött; tudásbázis-tartalmú összefoglaló csak Claude-körbe
    if hatter is None:
        _eb = _emlekezet.blokk(chat_id, claude_kor=claude_kor)
        if _eb:
            pk = _eb + (f"\n\n{pk}" if pk else "")
        # TARTÓS MEMÓRIA (12-02, Hermes h1, memoria_mag.py): a Kommandant (USER) és a szerep (MEMORY) jegyzetei — a
        # beszélgetés elején befagyasztva, a töréspont mögött; csak Claude-körbe (a SiliconFlow-alakból kimarad)
        _mm = _memoria.blokk(sz.kulcs, chat_id, claude_kor=claude_kor)
        if _mm:
            pk = _mm + (f"\n\n{pk}" if pk else "")
    # KÖZÖS HELYZETKÉP (12-07 este, helyzetkep.py — a Kommandant: „web claus nem tudja, hogy miről beszéltem
    # feldwebellel - esetleg te, hogy Coordinatorral -vagy épp faberrel”): mi történt a többi csatornán — a Feldwebel,
    # a Leutnant és a Coordinator minden körében (a háttérkörben is), a töréspont mögött; csak Claude-körbe
    _hk = _helyzetkep.blokk(claude_kor=claude_kor)
    if _hk:
        pk = _hk + (f"\n\n{pk}" if pk else "")
    # A KOMMANDANT SZAVA (12-27, kommandant_szava.py): amit bármelyik csatornán lezárt
    if claude_kor:
        import kommandant_szava as _szava
        _sz = _szava.kor_blokk(getattr(ctx, "get_db", None))
        if _sz:
            pk = _sz + (f"\n\n{pk}" if pk else "")
    if pk:
        hely = len(messages) - 1 if len(messages) > 1 and messages[-1]["role"] == "user" else len(messages)
        if hely == 1:
            # 11-30: előzmény nélkül (új beszélgetés, a Leutnant háttérköre) a mag mögé tett rendszer-üzenet a kapuban a
            # FELSŐ rendszerszövegbe olvadna — a cache-töréspont elé, és minden körben más lenne. Ilyenkor a Kommandant
            # (a feladat) üzenete MÖGÉ kerül: ugyanabba a user-fordulóba, a töréspont mögött.
            hely = len(messages)
        messages.insert(hely, {"role": "system", "content": pk})

    # ESZKÖZÖK IGÉNY SZERINT (2026-11-23, feldwebel/eszkoz_ut.py): az eszközlista állandó (mag + betöltő + lapozó, a
    # többi halasztva); a szándék-útválasztó (LLM nélkül) a valószínű kategóriákat előre betölti — egy `eszkoztar`-hívás
    # és -eredmény a kör elején. Ami ezen kívül kell, azt a modell maga tölti be.
    from feldwebel import eszkoz_ut
    import kivonat as _kivonat
    eszkozkeszlet = await _eszkozkeszlet()
    elerheto = {t["function"]["name"] for t in eszkozkeszlet}
    elozo = " ".join(_elozo_szoveg(m) for m in history[-3:-1]) if len(history) > 1 else ""
    kategoriak = eszkoz_ut.szandek(text, elozo)
    if sz.elotoltes:     # a szerep saját előtöltése (a Coordinator: a `feladat` eszköz — az ügyei)
        kategoriak = list(kategoriak) + [k for k in sz.elotoltes if k not in kategoriak]
    if strat.aktiv:      # a 12 nyelvű kép (Echolot), a számok (makró) és a Kommandant korábbi gondolatai (tudásbázis)
        kategoriak = [k for k in eszkoz_ut.KATEGORIAK if k in set(kategoriak) | set(_strat.ELOTOLTES)]
    # ELJÁRÁS (04): ha a kérdéshez útmutató vagy megtanult eljárás illik, a Kommandant kimondja („a szokott módon”),
    # vagy javít — a rejtett `eljaras` kategória is előtöltődik (LLM nélkül; csak a NEVEK, és `irhat` körben a mentési
    # szabály). Megtanult név csak Claude-körbe kerül: ha a kör Claude-dal megy, attól védett (csak Claude).
    ek = _eljaras.aktiv()
    if ek is not None and _eljaras.ESZKOZ in elerheto:
        elozo_kerdes = next((str(m["content"]) for m in reversed(history[:-1]) if m["role"] == "user"), "")
        if _eljaras.kell_elotoltes(text, elozo_kerdes=elozo_kerdes, k=ek):
            if _eljaras.van_tanult_nev(ek):
                if claude_kor:
                    vedett = True
                else:
                    ek.illok = [x for x in ek.illok if x["fajta"] != "tanult"]
            kategoriak = list(kategoriak) + [_eljaras.REJTETT]
    # SAJÁT ADAT (05): a saját forrás kimondott nevére a rejtett `sajat_adat` kategória (egy eszköz; csak Claude-körben
    # van az eszköz a készletben — `adat_bekotes.eszkoz_definiciok`)
    if _adat.ESZKOZ in elerheto and "memoria" not in kategoriak and eszkoz_ut.sajat_adat_szandek(text):
        kategoriak = list(kategoriak) + ["sajat_adat"]
    # SAJÁT GÉP (07/B): repó-link, „futtasd le”, egy fájl, ami nem nyílik meg → a rejtett `homokozo` kategória (egy eszköz;
    # a `gep` kategória betöltve már hozza)
    if _gep.ESZKOZ in elerheto and "gep" not in kategoriak and eszkoz_ut.homokozo_szandek(text):
        kategoriak = list(kategoriak) + ["homokozo"]
    # FORRÁSKÓD (11-30, „FITNESZ? / mi az a heti fitnesz?”): a Bridge saját szavára vagy egy jelentésre visszakérdezés →
    # a rejtett `forraskod` kategória (egy eszköz; a `memoria` betöltve már hozza)
    if _forraskod.ESZKOZ in elerheto and "memoria" not in kategoriak and eszkoz_ut.forraskod_szandek(text):
        kategoriak = list(kategoriak) + ["forraskod"]
    # FELADATLISTA (Faber #11): egy meglévő feladat címe, állapota, lezárása → a rejtett `feladat_modositas` kategória
    # (egy eszköz: `update_task`; a `naptar_feladat` előtöltése kihagyja, a modell kérésére azzal együtt is jön). Faber
    # #12: a módosítás utáni rövid pontosítás („a Telegram csatornán beszélünk”) az előző fordulóból örökli
    if "update_task" in elerheto and eszkoz_ut.feladat_modositas_szandek(text, elozo):
        kategoriak = list(kategoriak) + ["feladat_modositas"]
    # BEKÖTHETŐ SZOLGÁLTATÁS (07/C): „kösd be az X-et”, „MCP”, vagy egy felvett szolgáltatás neve → a rejtett
    # `szolgaltatas` kategória (a link-eszköz + a felvett szerverek eszközei, ha a készletben vannak)
    if _mcp.ESZKOZ in elerheto and _mcp.szandek(text):
        kategoriak = list(kategoriak) + [_mcp.KATEGORIA]
    # KASSZA (10): egyenleg, feltöltés, kifogyás, a szolgáltató neve → a rejtett `kassza` kategória (három eszköz)
    if _kassza.ESZKOZ_STATUS in elerheto and _kassza.szandek(text):
        kategoriak = list(kategoriak) + [_kassza.KATEGORIA]
    # CÉGTÁR (12/1): cégjegyzékszám, adószám, felszámolás, köztartozás, „nézd meg a céget” → a rejtett `cegtar` kategória
    # (egy eszköz; a `makro` előtöltése kihagyja). A cégadat nyilvános, de ha a kérdés a Kommandant SAJÁT ügye (akinek
    # fizet, akivel szerződik), a kör védett a meglévő személyes-szabály szerint: csak Claude-dal megy, már az első hívás
    if _cegtar.ESZKOZ in elerheto and _cegtar.szandek(text):
        kategoriak = list(kategoriak) + [_cegtar.KATEGORIA]
        if _cegtar.szemelyes(text):
            vedett = tudasbazis_kor = True
    # IRATTÁR (12/2): lejár, évforduló, garancia, műszaki vizsga, okmány, „#L7” → a rejtett `lejaratok` kategória (egy
    # eszköz). Az irat adata az eszköz eredményével jön: onnantól a kör védett (`irattar.tartalom`, csak Claude)
    if _irattar.ESZKOZ in elerheto and _irattar.szandek(text):
        kategoriak = list(kategoriak) + [_irattar.KATEGORIA]
    # MÉRLEG (12/3): „igaz ez?”, „jó ár?”, „jogszerű?”, továbbított vagy lefotózott irat → a rejtett `merleg` kategória
    # (egy eszköz). A Kommandant saját irata (számla, árajánlat, szerződés) a kör elejétől védett: csak Claude
    if _merleg.ESZKOZ in elerheto and _merleg.szandek(text):
        if not strat.aktiv:
            # a Mérleg maga kérdezi a StatDatát, a Lexonomicsot, a CégTárt és (a linkkel) az Echolotot: ezek előtöltése
            # ilyenkor kimarad (a modell a láthatókat maga betöltheti) — a plafon miatt (merleg.HELYETTESIT). A CégTár
            # személyes-jele (`vedett`) ettől nem vész el: az már fent eldőlt
            kategoriak = [k for k in kategoriak if k not in _merleg.HELYETTESIT]
        kategoriak = list(kategoriak) + [_merleg.KATEGORIA]
        if _merleg.szemelyes_bemenet(text):
            vedett = tudasbazis_kor = True
    # ÚTVONAL (12-03, helyvedo.py): „milyen messze”, „hány km”, „milyen távban van” → a rejtett `utvonal` kategória (a
    # földgömb + a táv útmutatója; a `foldgomb` kategória betöltve az eszközt már hozza, az útmutatót nem)
    if "foldgomb" in elerheto and eszkoz_ut.utvonal_szandek(text):
        kategoriak = list(kategoriak) + ["utvonal"]
    # ITTHON (12/4): veszélyes idő, benzinár, BKK-zavar, indulás, vonat, útinfo, patika → a rejtett `itthon` kategória
    # (egy eszköz). Nyilvános adat: a kör nem lesz védett; a réteg magától semmilyen helyet nem küld ki
    if _itthon.ESZKOZ in elerheto and _itthon.szandek(text):
        kategoriak = list(kategoriak) + [_itthon.KATEGORIA]
    # EMBEREK (12/6): mi van X-szel, mit ígértem, ki vár tőlem választ, előzmény egy találkozó előtt, #P/#U/#I → a rejtett
    # `emberek` kategória (egy eszköz). A kapcsolat adata az eszköz eredményével jön: onnantól a kör védett
    if _emberek.ESZKOZ in elerheto and _emberek.szandek(text):
        kategoriak = list(kategoriak) + [_emberek.KATEGORIA]
    # FÜL (12/7): mi hangzott el a megbeszélésen, milyen teendők jöttek ki, #H-szám → a rejtett `ful` kategória (egy
    # eszköz). Az átirat az eszköz eredményével jön: onnantól a kör védett
    if _ful.ESZKOZ in elerheto and _ful.szandek(text):
        kategoriak = list(kategoriak) + [_ful.KATEGORIA]
    # ÜGYVIVŐ (14): „intézd el a…”, ügy, #V-jel, „hol tart a…”, „hívd fel őket”, reklamáció → a rejtett `ugyvivo`
    # kategória (egy eszköz). Az ügy adata az eszköz eredményével jön: onnantól a kör védett
    if _ugyvivo.ESZKOZ in elerheto and _ugyvivo.szandek(text):
        kategoriak = [k for k in kategoriak if k not in _ugyvivo.HELYETTESIT] + [_ugyvivo.KATEGORIA]
    # ÉRINTETTSÉG (15): „mi érint engem”, jogszabályváltozás, „figyeld a …”, #K-jel → a rejtett `erintettseg` kategória
    # (egy eszköz). A horog adata az eszköz eredményével jön: onnantól a kör védett
    if _erintettseg.ESZKOZ in elerheto and _erintettseg.szandek(text):
        kategoriak = list(kategoriak) + [_erintettseg.KATEGORIA]
    # PULT (12/8): hányan léptek be, mit kerestek, forgalom, hibák, regisztráció a saját termékeinkben, „pult” → a
    # rejtett `pult` kategória (egy eszköz). A termékek adata az eszköz eredményével jön: onnantól a kör védett
    if _pult.ESZKOZ in elerheto and _pult.szandek(text):
        if not strat.aktiv:
            # a termék neve („Echolot forgalma”, „Lexonomicsba belépés”) a hír-, jog-, dokumentum- és makró-előtöltést
            # is elindítaná: ilyenkor kimarad (a modell a betöltővel maga kérheti) — a plafon miatt (pult.HELYETTESIT)
            kategoriak = [k for k in kategoriak if k not in _pult.HELYETTESIT]
        kategoriak = list(kategoriak) + [_pult.KATEGORIA]
    # TARTÓS MEMÓRIA / RÉGI BESZÉLGETÉS (12-02, Hermes h1): „jegyezd meg”, „mutasd a memóriádat”, „mit mondtam
    # múltkor…” → a rejtett `tartos_memoria` / `beszelgetesek` kategória (egy-egy eszköz; csak Claude-körben)
    kategoriak = list(kategoriak) + _memoria.kategoriak(text, claude_kor=claude_kor, elerheto=elerheto)
    if _munkasor.ESZKOZ in elerheto and _munkasor.szandek(text):     # MUNKASOR: „bontsd szét”, „#M12”, raj
        kategoriak = list(kategoriak) + [_munkasor.KATEGORIA]
    if _csalad.ESZKOZ in elerheto and _csalad.szandek(text):         # CSALÁD: „Réka használta a rendszert?”
        kategoriak = list(kategoriak) + [_csalad.KATEGORIA]
    if _hivas.ESZKOZ in elerheto and _hivas.szandek(text):           # HÍVÁS: „holnap 3-kor hívd fel Zolit …”
        kategoriak = list(kategoriak) + [_hivas.KATEGORIA]
    if _xlsx.ESZKOZ in elerheto and _xlsx.szandek(text):             # XLSX: „töltsd ki Márta táblázatát” (+ a melléklet-olvasó)
        kategoriak = list(kategoriak) + [k for k in ("levelezes", _xlsx.KATEGORIA) if k not in kategoriak]
    if "ugynok" in elerheto and "feladat_ugynokok" not in kategoriak:  # 12-06: egy élő ügynök NEVE → az `ugynok`
        import feladat_ugynok as _fu
        if _fu.nev_szerepel(ctx.get_db, text):
            kategoriak = eszkoz_ut.ugynok_a_targy(list(kategoriak) + ["feladat_ugynokok"], text)
    # OPENUI (12-02): táblázat, diagram, összevetés, idővonal, űrlap — és a válasz a kabinba megy (vagy háttérkör, vagy
    # diasor/dokumentum készül) → a rejtett `felulet` kategória (az OpenUI Lang útmutatója + a Studio-eszköz). LLM nélkül;
    # Telegram-körben nem töltődik (ott a szöveg a válasz). A rendszerszöveg és az eszközlista bájtra ugyanaz marad.
    if _openui.kell_elotoltes(text, kategoriak, hatter=hatter is not None):
        kategoriak = list(kategoriak) + [_openui.KATEGORIA]
    elotoltes, betoltve = eszkoz_ut.elotoltes(kategoriak, elerheto)
    if _eljaras.REJTETT in betoltve:
        _eljaras.elotolt(elotoltes, ek)
    messages += elotoltes
    #: a hurok kivonat-tára: a nagy eszközeredmény teljes szövege ebben a körben lapozható (kivonat.py)
    tar = _kivonat.EredmenyTar()
    #: a valódi eszközeredmények száma (a betöltő és a lapozó nem számít) — a mélyebb szint jelzéséhez
    valodi_eredmeny = 0
    #: HOPSZ (11-23, hopsz.py): a kör eszközhibái és a válasz — képesség-hiánynál a végén EGY kérelem a Fabernek
    import hopsz as _hopsz
    hopsz_kor = _hopsz.Kor(sz.nev, text)
    #: VÉGREHAJTOTT LÉPÉSEK (11-30): a kör sikeres író / kifelé ható eszközhívásai — a válasz mögé, az előzménybe
    kor_lepesek: list[str] = []
    #: VISSZADOBÁS-ŐR (11-30): az első, visszadobó válasz mintája, szövege és a kör ára a javító újrafutás előtt
    visszadobas: dict | None = None
    #: TERMÉK-ŐR (12-08 este): mit kért a Kommandant (dokumentum / felkészítő), elkészült-e, volt-e utánanézés
    termek_kert = _termek_or.keres(text) if hatter is None else frozenset()
    termek_megvan = kutatott = False
    termek_or: list | None = None
    #: ÍGÉRET-ŐR (12-08 este): a teljesítetlen cselekvés-állítások, ha a kör már egyszer újrafutott miattuk
    igeret: list | None = None
    #: a végrehajtó kör-adatai (a Feldwebelé változatlan: chat_id + a Kommandant szövege)
    kor_adat = {"chat_id": chat_id, "text": text}
    if sz is not FELDWEBEL:
        kor_adat["szerep"] = sz.kulcs
    if hatter is not None:
        kor_adat["hatter"] = True
    if ugy:
        kor_adat["ugy"] = int(ugy)

    model_id = sz.modell or ctx.siliconflow_models.get(agent_id, "deepseek-ai/DeepSeek-V4-Pro")

    # Agent loop — max 5 rounds of tool calls (last round forces text)
    # Round 0: force_tool=True → DeepSeek MUST call a tool (no hallucination)
    final_content = ""
    #: A kapu jegyzetei (modellváltás, tartalékra váltás): a válasz végére kerülnek — néma váltás nincs.
    kapu_notes: list = []
    #: KI VÁLASZOLT VALÓJÁBAN (`served_by`) és milyen eszközökkel — a tárgyba kerül (a webes felület előzménye
    #: onnan olvassa), webes körben élőben is látszik (`kimenet`).
    kiszolgalo = None
    eszkoz_nevek: list = []
    from melleklet import van_melleklet
    # háttérkörben a kész adatblokkal (FACTUAL CONTEXT) érkező feladat sem kényszerít eszközt az első körben
    kotetlen = van_melleklet(text) or _lk.tanacs_keres(text) or (hatter is not None and "FACTUAL CONTEXT" in text)
    for round_num in range(MAX_KOR):
        # BEJÖVŐ SÁV (12-01, bejovo.py): a Kommandant futás közben írt üzenete a következő eszközhatáron a körbe kerül
        # (az első kör előtt nincs mit; háttérkör nem vesz ki semmit) — az előzménybe is, hogy a következő kör lássa
        if round_num and hatter is None:
            _kozben = _bejovo.kivesz()
            if _kozben:
                messages.append({"role": "user", "content": _bejovo.beillesztes(_kozben)})
                for _t in _kozben:
                    add_message(chat_id, "user", _t)
                text = text + "\n\n" + "\n\n".join(_kozben)       # a HOPSZ, a nyom és a stratégiai napló is lássa
        if round_num == MAX_KOR - 1 and _nyom is not None:
            # KÖRPLAFON (nyom): eddig minden kör eszközt hívott, ez az utolsó már eszköz nélkül megy — jel a kör nyomán
            gy = _nyom.aktiv()
            if gy is not None:
                gy.korplafon = True
        # Több eszközös, többlépéses feladatnál (már legalább 2 eszközeredmény van) a kapu a közép szintet adja:
        # a kombinálás és a szintézis a Sonneté, az egyszerű kérdés marad a Haikun.
        melyebb = valodi_eredmeny >= 2
        data = await _call_deepseek(
            ctx, model_id, messages,
            use_tools=(round_num < MAX_KOR - 1), tools=eszkozkeszlet,
            purpose=(_strat.CEL_FELDWEBEL if strat.aktiv
                     else sz.cel_melyebb if melyebb else sz.cel),
            # mellékletnél és tanácskérésnél NEM kényszerítünk eszközt az első körben: vissza kell tudnia kérdezni
            force_tool=(round_num == 0 and not kotetlen),
            notes=kapu_notes,
            csak_claude=vedett or sz.csak_claude,
            szerep=sz, jelez=jelez,
        )
        if not data:
            break
        kiszolgalo = data.get("model") or kiszolgalo
        kor_modell = str(data.get("model") or "")      # az eszközt hívó kör VALÓDI modellje (a tudásbázis-kapunak)
        if _kimenet is not None:
            _kimenet.modell(data, ugynok=sz.kulcs)

        choice = data.get("choices", [{}])[0]
        msg = choice.get("message", {})
        finish_reason = choice.get("finish_reason", "")

        content = msg.get("content", "") or ""
        # Safety net: if a thinking-mode SF response delivered the actual
        # answer in reasoning_content with empty content, fall back to it
        # rather than treating the whole round as empty.
        if not content.strip():
            reasoning = msg.get("reasoning_content", "") or ""
            if reasoning.strip():
                content = reasoning
        tool_calls = msg.get("tool_calls")

        # Case A: Proper JSON tool_calls
        if tool_calls and finish_reason == "tool_calls":
            messages.append(msg)
            # Az egy körben kért eszközök EGYSZERRE futnak (független lekérdezések: hír + szám + jog…);
            # az eredmények a kérés sorrendjében mennek vissza.
            hivasok = []
            for tc in tool_calls:
                fn_name = tc.get("function", {}).get("name", "")
                fn_args_raw = tc.get("function", {}).get("arguments", "{}")
                try:
                    fn_args = json.loads(fn_args_raw) if isinstance(fn_args_raw, str) else fn_args_raw
                except json.JSONDecodeError:
                    fn_args = {}
                logger.info("Tool call round %d: %s(%s)", round_num, fn_name, fn_args)
                hivasok.append((tc.get("id", ""), fn_name, fn_args or {}))

            async def _egy(fn_name, fn_args, kor_modell=kor_modell, vedett=vedett):
                if fn_name == eszkoz_ut.BETOLTO_NEV:
                    szoveg, nevek, kat = eszkoz_ut.betolt((fn_args or {}).get("kategoriak"), elerheto, kesz=betoltve)
                    betoltve.update(kat)
                    return szoveg, nevek, szoveg
                if fn_name == _kivonat.LAPOZ_NEV:
                    lap = tar.lapoz(fn_args)
                    return lap, None, lap
                megall = tar.hurok(fn_name, fn_args)        # 12-01 HUROK-ŐR: az ötödik azonos hívás már nem fut
                if megall is not None:
                    return megall, None, megall
                ism = await tar.ismetles(fn_name, fn_args, feladat=text)   # ugyanaz az URL: nem tölt le újra
                if ism is not None:
                    return ism + tar.hurok_figyelmeztetes(fn_name, fn_args), None, ism
                _et = _kimenet.eszkoz_indul(fn_name, fn_args) if _kimenet is not None else None
                try:
                    result = await _execute_tool(fn_name, fn_args, ctx, kor=kor_adat, modell=kor_modell, vedett=vedett)
                except Exception as e:  # noqa: BLE001 — egy eszköz hibája ne vigye el a kört
                    result = json.dumps({"error": f"{type(e).__name__}: {str(e)[:300]}"}, ensure_ascii=False)
                hopsz_kor.eszkoz(fn_name, fn_args, result)
                lepes = _lepes_sor(fn_name, fn_args, result)
                if lepes:
                    kor_lepesek.append(lepes)
                if _kimenet is not None:
                    _kimenet.eszkoz_kesz(_et, result)
                # NAGY EREDMÉNY → KIVONAT (olvasó-lépés, a teljes szöveg lapozható), MIELŐTT a kontextusba kerül
                return await tar.feldolgoz(fn_name, fn_args, result, feladat=text), None, result

            eredmenyek = await asyncio.gather(*(_egy(n, a) for _, n, a in hivasok))
            for (tc_id, fn_name, fn_args_), (result, hivatkozas, teljes) in zip(hivasok, eredmenyek):
                if ek is not None and fn_name not in (eszkoz_ut.BETOLTO_NEV, _kivonat.LAPOZ_NEV):
                    ek.lepes(fn_name, fn_args_, teljes)     # ELJÁRÁS (04): a kör végi tartalékhoz (kerülőút?)
                tool_msg = {"role": "tool", "tool_call_id": tc_id, "content": result
                            if fn_name == eszkoz_ut.BETOLTO_NEV else _bizalom.eszkoz_eredmeny(fn_name, result)}
                if fn_name == eszkoz_ut.BETOLTO_NEV:
                    tool_msg["tool_reference"] = hivatkozas
                elif fn_name != _kivonat.LAPOZ_NEV:
                    eszkoz_nevek.append(fn_name)
                    termek_megvan = termek_megvan or _termek_or.termek(fn_name, result)
                    kutatott = kutatott or _termek_or.utananezes(fn_name)
                    valodi_eredmeny += 1
                messages.append(tool_msg)
                if futar_kliens.tudasbazis_tartalom(fn_name, teljes) or _adat.tartalom(fn_name, teljes) or (
                        fn_name == _kivonat.LAPOZ_NEV and tudasbazis_kor) or (
                        _eljaras.tartalom(fn_name, teljes)) or _mcp.tartalom(fn_name, teljes) \
                        or _kassza.tartalom(fn_name, teljes) or _cegtar.vedett_kor(fn_name, text) \
                        or _irattar.tartalom(fn_name, teljes) or _merleg.tartalom(fn_name, teljes) \
                        or _emberek.tartalom(fn_name, teljes) or _ful.tartalom(fn_name, teljes) \
                        or _pult.tartalom(fn_name, teljes) or _ugyvivo.tartalom(fn_name, teljes) \
                        or _erintettseg.tartalom(fn_name, teljes) or _forraskod.tartalom(fn_name, teljes) \
                        or _memoria.tartalom(fn_name, teljes) or _signal_kuld.tartalom(fn_name, teljes) \
                        or _csalad.tartalom(fn_name, teljes) or _hivas.tartalom(fn_name, teljes) \
                        or _levelolvaso.tartalom(fn_name, teljes) or _xlsx.tartalom(fn_name, teljes):
                    vedett = tudasbazis_kor = True     # innentől a kör csak Claude-dal megy
            # ELJÁRÁS (04): a kör többlépésesre fordult → a mentési szabály (és az `eljaras` eszköz), egyszer
            if valodi_eredmeny >= 2:
                messages += _eljaras.tobblepes(ek, elerheto, betoltve)
            continue

        # Case B: Text-based tool calls (DeepSeek DSML or Kimi markers)
        import re
        text_markers = ["<｜DSML｜", "<|tool_call", "function_calls>", "tool_calls_section"]
        if not tool_calls and any(m in content for m in text_markers):
            # Parse tool name and parameters from text
            # DSML format: <｜DSML｜invoke name="tool_name"> <｜DSML｜parameter name="x" string="true">value</｜DSML｜parameter>
            # Kimi format: <|tool_call_begin|>functions.web_search:2<|tool_call_argument_begin|>{"query": "..."}
            parsed_tool = _parse_text_tool_call(content)
            if parsed_tool:
                fn_name, fn_args = parsed_tool
                logger.info("Text tool call round %d: %s(%s)", round_num, fn_name, fn_args)
                if fn_name == eszkoz_ut.BETOLTO_NEV:          # a SiliconFlow-modell minden eszközt lát: csak az útmutató
                    result, _, kat = eszkoz_ut.betolt((fn_args or {}).get("kategoriak"), elerheto, kesz=betoltve)
                    betoltve.update(kat)
                elif fn_name == _kivonat.LAPOZ_NEV:
                    result = tar.lapoz(fn_args)
                else:
                    _et = _kimenet.eszkoz_indul(fn_name, fn_args) if _kimenet is not None else None
                    try:
                        result = await _execute_tool(fn_name, fn_args, ctx, kor=kor_adat, modell=kor_modell,
                                                     vedett=vedett)
                    except Exception as e:  # noqa: BLE001 — mint a JSON-ágon: a hiba eredmény (HOPSZ, nyom), nem kiesés
                        result = json.dumps({"error": f"{type(e).__name__}: {str(e)[:300]}"}, ensure_ascii=False)
                    hopsz_kor.eszkoz(fn_name, fn_args, result)
                    lepes = _lepes_sor(fn_name, fn_args, result)
                    if lepes:
                        kor_lepesek.append(lepes)
                    if _kimenet is not None:
                        _kimenet.eszkoz_kesz(_et, result)
                    eszkoz_nevek.append(fn_name)
                    valodi_eredmeny += 1
                    if (futar_kliens.tudasbazis_tartalom(fn_name, result) or _adat.tartalom(fn_name, result)
                            or _mcp.tartalom(fn_name, result) or _kassza.tartalom(fn_name, result)
                            or _cegtar.vedett_kor(fn_name, text) or _irattar.tartalom(fn_name, result)
                            or _merleg.tartalom(fn_name, result) or _emberek.tartalom(fn_name, result)
                            or _ful.tartalom(fn_name, result) or _pult.tartalom(fn_name, result)
                            or _ugyvivo.tartalom(fn_name, result) or _erintettseg.tartalom(fn_name, result)
                            or _forraskod.tartalom(fn_name, result) or _csalad.tartalom(fn_name, result)
                            or _hivas.tartalom(fn_name, result) or _levelolvaso.tartalom(fn_name, result)
                            or _xlsx.tartalom(fn_name, result)):
                        vedett = tudasbazis_kor = True
                    result = await tar.feldolgoz(fn_name, fn_args, result, feladat=text)
                if fn_name != eszkoz_ut.BETOLTO_NEV:
                    result = _bizalom.eszkoz_eredmeny(fn_name, result)
                messages.append({"role": "assistant", "content": f"(Tool végrehajtva: {fn_name})"})
                messages.append({"role": "user", "content": f"Tool eredmény ({fn_name}):\n{result}\n\nHa a kérés még további lépést kíván (utánanézés, dokumentum, küldés), folytasd; ha kész, foglald össze az eredményt a Kommandantnak."})
                continue

        # Text response — we're done
        final_content = content
        # VISSZADOBÁS-ŐR (11-30, feldwebel/visszadobas.py): ha a kész válasz visszadobja a feladatot a Kommandantnak
        # („kérdezd meg tőle”, „te zárod le a kabinban”, „ehhez … kell tőled”), a kör EGYSZER újrafut a javító
        # rendszer-jegyzettel — eszközökkel (a hurok következő köre). A kérdő mondat (tisztázás) nem visszadobás.
        if hatter is None and visszadobas is None and round_num < MAX_KOR - 2:
            minta = _visszadobas.visszadob(content)
            if minta:
                logger.info("%s visszadobás (%s) — a kör egyszer újrafut a javító jegyzettel", sz.fej, minta)
                visszadobas = {"minta": minta, "elso": content, "usd0": _kor_usd()}
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "system", "content": _visszadobas.jegyzet(minta)})
                final_content = ""
                continue
        # TERMÉK-ŐR (12-08 este, feldwebel/termek_or.py): dokumentumot / felkészítő anyagot kért, és a kör anélkül
        # zárulna (nincs Studio-fájl, vagy felkészítőhöz nincs utánanézés) → a kör EGYSZER újrafut a javító jegyzettel
        if termek_kert and termek_or is None and round_num < MAX_KOR - 3:
            hianyzik = _termek_or.hiany(termek_kert, termek_megvan, kutatott)
            if hianyzik:
                logger.info("%s termék-őr (%s) — a kör egyszer újrafut", sz.fej, ",".join(hianyzik))
                termek_or = hianyzik
                if _nyom is not None:
                    try:
                        _nyom.jel("termek_or", {"hianyzik": hianyzik, "kert": sorted(termek_kert)})
                    except Exception:  # noqa: BLE001
                        pass
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "system", "content": _termek_or.jegyzet(hianyzik)})
                final_content = ""
                continue
        # ÍGÉRET-ŐR (12-08 este, feldwebel/igeret_or.py): a válasz olyan lépést állít („lezárom a #F123-at”, „Faber elé
        # teszem”), amit a körben egyetlen eszköz sem hajtott végre → a kör EGYSZER újrafut a javító jegyzettel
        if hatter is None and igeret is None and round_num < MAX_KOR - 3:
            hiany = _igeret_or.hianyzo(content, eszkoz_nevek)
            if hiany:
                logger.info("%s ígéret-őr (%s) — a kör egyszer újrafut", sz.fej, ",".join(n for n, _ in hiany))
                igeret = hiany
                if _nyom is not None:
                    try:
                        _nyom.jel("igeret_or", {"szabalyok": [n for n, _ in hiany]})
                    except Exception:  # noqa: BLE001
                        pass
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "system", "content": _igeret_or.jegyzet(hiany)})
                final_content = ""
                continue
        break

    # Last-resort synthesis: V4-Pro on SiliconFlow occasionally exits the loop
    # with empty content even after successful tool calls (no_tools final round
    # returns empty body / reasoning-only). If we have tool results in the
    # message history, force one more text-only call with an explicit synthesis
    # instruction. Same pattern as _run_agent_with_tools in server.py.
    if not final_content and any(m.get("role") == "tool" for m in messages):
        tool_count = sum(1 for m in messages if m.get("role") == "tool")
        logger.info(
            "Feldwebel: agent loop exited empty after %d tool result(s); forcing last-resort synthesis",
            tool_count,
        )
        synth_messages = list(messages) + [{
            "role": "user",
            "content": (
                "Foglald össze a fenti tool-eredményeket KONKRÉT SZÁMOKKAL, magyarul, "
                "a Kommandantnak. NE hívj újabb tool-t — text-only válasz kell. "
                "Ha valamit nem fed le az eddigi adatkör, mondd meg."
            ),
        }]
        try:
            data = await _call_deepseek(ctx, model_id, synth_messages, use_tools=False, force_tool=False,
                                        notes=kapu_notes, csak_claude=vedett or sz.csak_claude, tools=eszkozkeszlet,
                                        purpose=_strat.CEL_FELDWEBEL if strat.aktiv else sz.cel,
                                        szerep=sz, jelez=jelez)
            if data:
                kiszolgalo = data.get("model") or kiszolgalo
                if _kimenet is not None:
                    _kimenet.modell(data, ugynok=sz.kulcs)
                choice = data.get("choices", [{}])[0]
                msg = choice.get("message", {})
                synth_content = (msg.get("content") or "").strip()
                if not synth_content:
                    synth_content = (msg.get("reasoning_content") or "").strip()
                if synth_content:
                    final_content = synth_content
                    logger.info(
                        "Feldwebel last-resort synthesis succeeded (%d chars)",
                        len(final_content),
                    )
                else:
                    logger.warning(
                        "Feldwebel last-resort synthesis also empty (finish_reason=%s)",
                        choice.get("finish_reason"),
                    )
        except Exception as e:
            logger.error("Feldwebel last-resort synthesis failed: %s: %s",
                         type(e).__name__, e)

    # ÍGÉRET-ŐR, végső öv: ami az újrafutás után is teljesítetlen állítás maradt, az a válasz végén kimondva megy ki
    if hatter is None and final_content:
        _maradt = _igeret_or.hianyzo(final_content, eszkoz_nevek)
        if _maradt:
            final_content += _igeret_or.megjegyzes(_maradt)

    if visszadobas is not None:
        if not final_content.strip():
            final_content = visszadobas["elso"]          # az újrafutás üres maradt: az első válasz megy ki
        _visszadobas_jel(visszadobas, final_content)

    # BUKOTT LÉPÉS MINDIG LÁTSZIK (12-01, az OpenClaw `run/payloads.ts` tanulsága): ha egy NEM olvasó eszköz (tervezet,
    # írás, küldés, beállítás…) hibát adott, a válasz végére determinisztikusan odakerül — akármit mond a modell.
    if final_content:
        final_content += bukott_lepesek(hopsz_kor.hivasok)
        # 12-06: a szám előtti névelő a kiejtés szerint („a 52 hetes” → „az 52 hetes”) — determinisztikus (nevelo.py)
        import nevelo as _nevelo
        final_content = _nevelo.javit(final_content)
    # HOPSZ: a kör eszközhibái és a válasz („nem tudom, mi a …”, „nincs … eszközöm”) — determinisztikus, sosem dob
    _hopsz_mid = hopsz_kor.vege(final_content, vedett=vedett)
    # COORDINATOR (11-30): a HOPSZ a Kommandant kérését adja át a Fabernek — az ügygazda viszi végig (coordinator.py)
    if _hopsz_mid and hatter is None:
        await _coordinator.atadas_utana("hopsz", {}, json.dumps({"relay": int(_hopsz_mid)}), kor_adat)

    if not final_content:
        # Debug: show what happened in each round
        debug_parts = [f"Agent loop ended with no content (model={model_id})"]
        # Show last few messages for debugging
        for m in messages[-4:]:
            role = m.get("role", "?")
            c = "(rejtve: tudásbázis-tartalom)" if vedett and role == "tool" else (m.get("content") or "")[:150]
            tc = m.get("tool_calls")
            if tc:
                debug_parts.append(f"  [{role}] tool_calls={json.dumps([t.get('function',{}).get('name','?') for t in tc])}")
            else:
                debug_parts.append(f"  [{role}] {c[:150]}")
        debug_msg = "\n".join(debug_parts)
        logger.error("%s empty response: %s", sz.fej, debug_msg)
        await jelez(f"<b>{sz.fej} DEBUG</b>\n<pre>{html_escape(debug_msg[:1500])}</pre>")
        if hatter is not None:
            hatter.jegyzetek.extend(dict.fromkeys(kapu_notes))
            hatter.eszkozok, hatter.modell, hatter.vedett = eszkoz_nevek, str(kiszolgalo or ""), vedett
        return ""

    if hatter is not None:
        # HÁTTÉRKÖR: az eredmény a hívóé (a recept / a feladat / az említés küldője), a jegyzetekkel együtt
        hatter.jegyzetek.extend(dict.fromkeys(kapu_notes))
        hatter.eszkozok, hatter.modell, hatter.vedett = eszkoz_nevek, str(kiszolgalo or ""), vedett
        logger.info("%s háttérkör kész (%d karakter, eszközök: %s)", sz.fej, len(final_content),
                    ", ".join(eszkoz_nevek) or "—")
        return final_content

    # STRATÉGIAI NAPLÓ (2026-11-24): a stratégiai válasz ellenőrizhető állítása (a formai sor, determinisztikusan)
    # a Postgres-naplóba — a havi kör pontozza. A rögzítés (vagy a hiánya) a válasz alatt látszik.
    strat_jegyzet = strat.jegyzet
    if strat.aktiv:
        _all = _strat.allitas_kivesz(final_content)
        if _all is not None:
            _r = await asyncio.to_thread(_strat.rogzit, _all, forras="feldwebel", kerdes=text[:500],
                                         modell=kiszolgalo, szandek=strat.ok)
            strat_jegyzet = _strat.rogzites_jegyzet(_all, _r)

    # COORDINATOR (11-30): a válasz egy KÉSŐBBI lépést ígér („holnap 14:00 után megnézem”), és a körből nem nyílt ügy →
    # várakozó ügy: az időpontban a Coordinator maga hajtja végre (coordinator.varakozo_atadas; modell nélkül dönt)
    await _coordinator.varakozo_atadas(final_content, kor_adat)

    # Store in history — a tudásbázis-tartalmú válasz jelölve: a következő körökben csak Claude láthatja; a stratégiai
    # forduló is jelölve (a Kommandant válasza erre stratégiai folytatás — strategiai.elozo_strategiai)
    add_message(chat_id, "assistant", final_content + _lepesek_blokk(kor_lepesek),
                agent_id + (_strat.STRATEGIAI_JEL if strat.aktiv else "")
                + (futar_kliens.CLAUDE_CSAK_JEL if tudasbazis_kor else ""))
    # 12-01: ami most kiesett az ablakból, annak a lényege a folyó összefoglalóba (háttérben, a válasz nem vár rá)
    _emlekezet.frissit_hatterben(chat_id, lambda: get_history(chat_id, limit=200))
    # 12-07 este: a közös helyzetkép, ha esedékes (legfeljebb óránként, csak új üzenetnél) — háttérben
    _helyzetkep.frissit_hatterben(getattr(ctx, "get_db", None))

    # Push to Telegram
    # 12-08 este: a 3800-as néma vágás csonkolta a hosszú választ — a küldő (`_telegram_push` → `telegram_darabol`)
    # bekezdéshatáron darabol; egy elszabadult válasz plafonja TG_VALASZ_MAX, és a vágás kimondva
    safe_content = html_escape(final_content if len(final_content) <= TG_VALASZ_MAX else
                               final_content[:TG_VALASZ_MAX] + "\n\n[… a teljes válasz a kabinban]")
    if strat_jegyzet:
        safe_content += f"\n\n<i>{html_escape(strat_jegyzet)}</i>"
    if kapu_notes:
        safe_content += "\n\n" + "\n".join(f"<i>[{html_escape(n)}]</i>" for n in dict.fromkeys(kapu_notes))
    from cimzett import fejlec as _fejlec
    await ctx.telegram_push(f"{_fejlec(sz.kulcs, kiszolgalo)}{' · <i>stratégiai mód</i>' if strat.aktiv else ''}"
                            f"\n\n{safe_content}")

    # Store in Bridge DB (a kabin előzménye — a stratégiai jegyzettel együtt, ahogy a Telegramon látszott)
    _store_bridge_reply(ctx, text, final_content + (f"\n\n_{strat_jegyzet}_" if strat_jegyzet else ""), agent_id,
                        modell=kiszolgalo, eszkozok=eszkoz_nevek, szerep=sz)

    # Trim old history
    trim_history(chat_id, max_entries=30)

    logger.info("%s responded (%d chars, tool-use)", sz.fej, len(final_content))
    return final_content


# ── DeepSeek API call ──────────────────────────────────────────────


def modell_rovid(modell: str) -> str:
    """'claude-sonnet-5-5' → 'Sonnet 5.5' (a közös megvalósítás: cimzett.modell_rovid)."""
    from cimzett import modell_rovid as _mr
    return _mr(modell)


async def _call_deepseek(ctx, model_id: str, messages: list, use_tools: bool = True, force_tool: bool = False,
                         notes: list | None = None, purpose: str = "feldwebel/telegram",
                         csak_claude: bool = False, tools: list | None = None, *, szerep: Szerep | None = None,
                         jelez=None) -> dict:
    """Call the Bridge LLM gateway (Anthropic / SiliconFlow), optionally with tools.

    2026-11-22: ha a Bridge bekötötte a közös kaput (`ctx.llm_chat` = `server.sf_chat`), azon megy — ott dől el,
    Anthropic vagy SiliconFlow válaszol, és ott az önjavítás. A `notes` a váltások jegyzete a hívónak.

    `csak_claude` (a kör tudásbázis-tartalmat hordoz, vagy a szerep csak Claude — a Leutnant): közvetlenül az
    Anthropic-kapu (`llm_kapu.chat`) — SiliconFlow-tartalék NINCS, hibánál kimondott hiba. A Kommandant tudásbázisa csak
    Claude-modell promptjába kerülhet. `szerep`: a hibaüzenet feje és oka; `jelez`: hova megy a hibaüzenet (alap: a
    Telegram / a kabin; háttérkörben a gyűjtő)."""
    sz = szerep or FELDWEBEL
    jelez = jelez or ctx.telegram_push
    try:
        payload = {
            "model": model_id,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 4000,   # irat, terv, kombinált válasz — 2000-nél elvágta
        }
        # K2.x + V4-Pro default thinking ON on SF — clamp HARD in the agent loop.
        # reasoning_effort=medium proved insufficient for V4-Pro: with
        # tool_choice="required" on round 0 the model reasoned but never committed
        # to content OR a tool call (5 empty rounds). The agent loop is purely
        # tool-driven, so thinking buys nothing here — disable it for both.
        if "Kimi" in model_id or "DeepSeek" in model_id:
            payload["thinking"] = {"type": "disabled"}
        if use_tools:
            # 11-23: az eszközlista ÁLLANDÓ (mag + betöltő + lapozó, a többi halasztva — `_eszkozkeszlet`), és a vezető
            # rendszerszöveg végén 1 órás explicit cache-töréspont: a mag és az eszközök üzenetek között is cache-ből jönnek
            payload["tools"] = tools if tools is not None else await _eszkozkeszlet()
            payload["cache_rendszer"] = "1h"
            # tool_choice="required" is REJECTED by deepseek-reasoner (V4-Pro)
            # on SiliconFlow with code 20015 "does not support this tool_choice".
            # Skip it for DeepSeek; the system prompt + provided tools steer the
            # model to call them anyway. Kimi K2.7 still supports it cleanly.
            if force_tool and "DeepSeek" not in model_id:
                payload["tool_choice"] = "required"

        if csak_claude:
            import llm_kapu
            data, err, kapu_notes = await llm_kapu.chat(payload, purpose=purpose)
            if notes is not None:
                notes.extend(kapu_notes or [])
            if err is not None:
                err_msg = f"{err.get('code')}: {err.get('message', '')}"
                logger.error("%s Claude-kör hiba: %s (csak Claude, nincs tartalék)", sz.fej, err_msg[:300])
                await jelez(f"<b>{sz.fej}</b> — API hiba: {html_escape(err_msg[:500])} ({sz.claude_ok})")
                return {}
            return data or {}

        # A Bridge kapuja (`ctx.llm_chat`), vagy bekötés nélkül a közös belépő (`llm_kapu.kapun`) — 2026-11-22-ig itt
        # egy közvetlen SiliconFlow-POST állt, tartalék nélkül. A SiliconFlow mindkét hibaalakját (`{"error": …}` és
        # `{"code": N, "message": …}`) a kapu tipizálja, így a hiba oka nem vész el („Agent loop ended with no content”).
        from feldwebel import llm_hivas
        data, err, kapu_notes = await llm_hivas(ctx, payload, purpose)
        if notes is not None:
            notes.extend(kapu_notes or [])
        if err is not None:
            err_msg = f"{err.get('code')}: {err.get('message', '')}"
            logger.error("%s LLM-kapu hiba: %s (model=%s, force_tool=%s)", sz.fej, err_msg[:300], model_id, force_tool)
            await jelez(f"<b>{sz.fej}</b> — API hiba: {html_escape(err_msg[:500])}")
            return {}
        return data or {}

    except Exception as e:
        logger.error("SiliconFlow API call failed: %s", e)
        await jelez(f"<b>{sz.fej}</b> — API hiba: {html_escape(str(e)[:500])}")
        return {}


# ── Tool execution ─────────────────────────────────────────────────


def _echolot_op_key(ctx) -> str:
    """Feldwebel Echolot operátor-kulcs a PUBLIKUS írásokhoz (komment).

    Feloldási sorrend (agora_duty._operator_key mintája): env ELŐSZÖR, aztán
    Bridge shared_memory. A kulcsot SOHA nem logoljuk és nem adjuk vissza
    tool-eredményben. Üres string = nincs kulcs (a hívó ad emberi hibaüzenetet).
    """
    key = (os.environ.get("AGORA_OP_KEY_FELDWEBEL")
           or os.environ.get("ECHOLOT_OPERATOR_KEY") or "").strip()
    if key:
        return key
    for mem_key in ("agora_op_key_feldwebel", "echolot_operator_key"):
        try:
            conn = ctx.get_db()
            row = conn.execute("SELECT value FROM shared_memory WHERE key = ?",
                               (mem_key,)).fetchone()
            conn.close()
            if row and str(row["value"]).strip():
                return str(row["value"]).strip()
        except Exception as e:
            logger.error("Echolot op-key memory read failed (%s): %s", mem_key, e)
    return ""


_NO_OP_KEY_MSG = ("Nincs Echolot operátor-kulcs a Feldwebelhez. Kell: "
                  "AGORA_OP_KEY_FELDWEBEL env var VAGY 'agora_op_key_feldwebel' / "
                  "'echolot_operator_key' kulcs a Bridge shared_memory-ban.")


# ══════════════════════════════════════════════════════════════════════════
# MINDEN GAZDASÁGI ADAT A STATDATA-N ÁT — EGY ÚT, NEM ÖT
# ══════════════════════════════════════════════════════════════════════════
#
# Kommandant, 2026-08-31: "SZÓLTAM, h minden agentic move kapja meg a
# megfelelő infót."
#
# A Feldwebelnek ÖT saját gazdasági implementációja volt, mind közvetlenül egy
# külső API-ra: policy_rates → dbnomics BIS-tükör, mnb_rates → ECB deviza-XML,
# market_quote → Yahoo, fred_data → FRED REST, econ_calendar → FRED releases.
# Egyik sem kapta meg azt, ami a StatData-ban MEGVAN:
#   * rate-limit kapu + visszatartásos újrapróbálás (a FRED 429/403-at ad
#     terhelés alatt, és a nyers hívás ilyenkor csak elesik),
#   * `unit` / `unit_kind` mező (index vs. ráta vs. szint),
#   * hihetőségi kapu (indexszint sose menjen át rátaként),
#   * friss forráslánc (a BIS-tükör ~14 hónapot késik),
#   * hétvége-javított kiadványnaptár.
#
# ÉLES KÁR ebből (2026-08-31, 00:22): "Alapkamatok (legutolsó ismert: 2025.
# június): MNB 6,5% · ECB 2,0% · Fed 4,375%" — mind a három rossz, miközben a
# StatData ugyanerre 5,5% / 2,25% / 3,75%-ot felelt. Nem adathiány volt: rossz
# ajtón kopogtunk.
#
# A tartalék-ág megmarad (a StatData is lehet elérhetetlen), de KIMONDJA
# magát: néma visszaesés nincs.
_ECON_STATDATA_MAP = {
    "policy_rates":  "get_policy_rates",
    "mnb_rates":     "mnb_rates",
    "market_quote":  "yfinance",
    "fred_data":     "get_fred_data",
    "econ_calendar": "get_economic_calendar",
}


#: 12-01: a `policy_rates` ELSŐ útja a StatData `get_macro_indicator(policy_rate)`-je országonként (az MNB-nél a saját
#: honlapja, hivatalos, másodpercek alatt). A `get_policy_rates` (BIS) 60 s után transport-hibát adott, a tükör 14 hónapot
#: késik — a #26-os ügynök Raiffeisen-portfóliójából így maradt ki az MNB-alapkamat (élőben 5,50%, 11-17-i döntés).
#: 12-07 (Faber #32): a feltöltött kép azonosítója — szám, „#13”, „Melléklet #13”, a Studio file_id-je (a melléklet-
#: blokkból visszakeresve), vagy semmi: a legutóbbi kép. → (id vagy None, jegyzet a válaszba, ha nem szó szerinti szám volt)
_STUDIO_FID = _re.compile(r"[0-9a-f]{16,}(?:\.\w{2,5})?", _re.I)


def upload_azonosito(conn, ertek) -> tuple[int | None, str]:
    if isinstance(ertek, bool):
        ertek = None
    if isinstance(ertek, (int, float)) and int(ertek) > 0:
        return int(ertek), ""
    s = str(ertek or "").strip()
    if s and _STUDIO_FID.fullmatch(s):
        r = conn.execute("SELECT message FROM messages WHERE message LIKE ? ORDER BY id DESC LIMIT 1",
                         (f"%Studio file_id={s}%",)).fetchone()
        m = _re.search(r"Melléklet #(\d+):[^\]\n]*Studio file_id=" + _re.escape(s), r[0] if r else "")
        return (int(m.group(1)), f"a Studio file_id ({s}) a #{m.group(1)} melléklet") if m else (None, "")
    m = _re.search(r"\d+", s)
    if m:
        return int(m.group(0)), ""
    r = conn.execute("SELECT id, filename, uploaded_at FROM uploads WHERE mime_type LIKE 'image/%' AND "
                     "COALESCE(content_base64, '') != '' ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None, ""
    return int(r[0]), f"szám nélkül: a legutóbbi feltöltött kép (#{r[0]}, {r[1]}, {str(r[2] or '')[:16]})"


def legutobbi_kepek(conn, db: int = 5) -> list[dict]:
    return [{"id": r[0], "fajl": r[1], "feltoltve": str(r[2] or "")[:16], "eleje": str(r[3] or "")[:80]}
            for r in conn.execute("SELECT id, filename, uploaded_at, content_text FROM uploads WHERE mime_type LIKE "
                                  "'image/%' AND COALESCE(content_base64, '') != '' ORDER BY id DESC LIMIT ?", (db,))]


_BIS_ISO = {"XM": "EA"}
POLICY_MACRO_TIMEOUT_S = 30.0


async def _policy_rates_macro(countries: str) -> dict | None:
    """Országonként a friss jegybanki alapkamat a StatData router-eszközén. → {kamatok, hianyzik} vagy None. Sose dob."""
    try:
        import _statdata_client as _sd
        if not getattr(_sd, "STATDATA_URL", ""):
            return None
    except Exception:  # noqa: BLE001
        return None
    cc = [c.strip().upper() for c in str(countries or "HU,XM,US").split(",") if c.strip()][:8]

    async def egy(c: str):
        try:
            r = await asyncio.wait_for(_sd._call("get_macro_indicator", {"country": _BIS_ISO.get(c, c),
                                                                        "indicator": "policy_rate"}),
                                       POLICY_MACRO_TIMEOUT_S)
            if isinstance(r, str):
                r = json.loads(r)
            if isinstance(r, dict) and r.get("value") is not None:
                return c, {k: r.get(k) for k in ("value", "unit", "period", "status", "measure", "source_used",
                                                 "source_url", "decision_date", "last_change") if r.get(k) is not None}
        except Exception as e:  # noqa: BLE001
            logger.warning("policy_rates %s: a get_macro_indicator nem adott értéket (%s)", c, str(e)[:120])
        return c, None
    eredm = dict(await asyncio.gather(*(egy(c) for c in cc)))
    kamatok = {c: v for c, v in eredm.items() if v}
    if not kamatok:
        return None
    return {"forras": "StatData get_macro_indicator (policy_rate; HU: az MNB saját honlapja)", "kamatok": kamatok,
            "hianyzik": [c for c, v in eredm.items() if not v]}


async def _econ_via_statdata(name: str, args: dict):
    """A StatData megfelelő toolja, vagy None ha nem elérhető. Sose dob."""
    tool = _ECON_STATDATA_MAP.get(name)
    if not tool:
        return None
    try:
        import _statdata_client as _sd
        if not getattr(_sd, "STATDATA_URL", ""):
            return None
        return await _sd._call(tool, args)
    except Exception as e:  # noqa: BLE001
        logger.warning("econ tool %s: a StatData nem valaszolt (%s) — tartalek ut", name, e)
        return None


FABER_DEF = {"type": "function", "function": {
    "name": "faber",
    "description": ("Üzenet a FABERNEK, a műhelynek (a gépen szolgáltatásként és a felhőben fut, nem Claude "
                    "Code-ablak): kódot ír, hibát javít, teszteli. "
                    "A Kommandant saját kérésére zöld teszt után magától élesít; gépi forrásnál és kritikus fájlnál "
                    "[Mehet]-et kér. tipus: kivansag (mit csináljon), allapot (MÉRT: él-e, hol fut, mit vett át), "
                    "jovahagy / elvet (egy függő kérelemről — csak ha a Kommandant MOSTANI üzenete kimondja: „mehet a "
                    "#51”, „mégse a #51”; ha nem, ne hívd, hanem kérdezz rá). A `relay` szám csak "
                    "sorba állítás: a `jelentes` mért állapotát mondd, a hiányzó adatot kimondva."),
    "parameters": {"type": "object", "properties": {
        "tipus": {"type": "string", "enum": ["kivansag", "allapot", "jovahagy", "elvet"]},
        "szoveg": {"type": "string", "description": "a kívánság vagy a megjegyzés, magyarul, önállóan érthetően"},
        "repo": {"type": "string", "enum": ["bridge", "memoria-rag", "echolot", "statdata", "studio"],
                 "description": "kívánságnál: melyik műhely"},
        "kerelem": {"type": "integer", "description": "jóváhagyásnál/elvetésnél a kérelem száma, ha ismert"},
    }, "required": ["tipus"]}}}


#: FABER-DUPLIKÁCIÓ (2026-11-30): ugyanarra a hibára két kérelem készült — #13 (a HOPSZ, automatikusan) és #14 (a
#: Feldwebel kívánsága). Új kívánság előtt a nyitott (`faber_sor.NYITOTT`) kérelmek közül az ugyanarról szólót keressük:
#: azonos HOPSZ-aláírás, vagy erős szöveg-egyezés (a ritkább szavak tövének közös része). Ha van, ahhoz csatoljuk
#: (megjegyzésként), és nem nyitunk újat. A „mi a macska” típusú, más szavakkal írt kettőzést ez nem fogja meg.
FABER_EGYEZES = 0.6
FABER_EGYEZES_MIN_SZO = 4
_FABER_TOLTELEK = {"hogy", "mint", "vagy", "akkor", "most", "amit", "ami", "azt", "ezt", "mert", "csak", "nincs", "van",
                   "volt", "lesz", "legyen", "kell", "kellene", "hiba", "javitsd", "faber", "bridge", "kommandant",
                   "feldwebel", "leutnant", "automatikus", "hopsz", "teszt", "legkozelebb", "menjen"}
_HOPSZ_ALAIRAS = _re.compile(r"\[hopsz:([0-9a-f]{8,})\]|\bhopsz\s+([0-9a-f]{12,})\b", _re.I)


def _faber_tovek(szoveg: str) -> set[str]:
    from feldwebel.eszkoz_ut import ekezet_nelkul
    return {w[:6] for w in _re.findall(r"[a-z0-9]{4,}", ekezet_nelkul(szoveg)) if w not in _FABER_TOLTELEK}


def faber_nyitott_azonos(szoveg: str, repo: str | None = None, *, sor=None) -> dict | None:
    """A nyitott Faber-kérelem (uj / dolgozik / jovahagyasra_var), ami ugyanarról szól: azonos HOPSZ-aláírás, vagy a
    rövidebb szöveg ritkább szavainak legalább `FABER_EGYEZES` része közös (legalább `FABER_EGYEZES_MIN_SZO` szó).
    Sosem dob; sor nélkül None."""
    try:
        import faber_sor
        s = sor or faber_sor.sor()
        nyitott = s.lista(30, allapotok=faber_sor.NYITOTT)
    except Exception as e:  # noqa: BLE001
        logger.debug("Faber-duplikáció: a sor nem olvasható: %s", e)
        return None
    alairas = {g for m in _HOPSZ_ALAIRAS.finditer(szoveg or "") for g in m.groups() if g}
    uj = _faber_tovek(szoveg)
    for k in nyitott:
        if repo and k.get("repo") and k["repo"] != repo:
            continue
        if alairas and (k.get("alairas") in alairas or any(a in str(k.get("kivansag") or "") for a in alairas)):
            return k
        regi = _faber_tovek(k.get("kivansag") or "")
        kozos = uj & regi
        if len(kozos) >= FABER_EGYEZES_MIN_SZO and len(kozos) >= FABER_EGYEZES * max(1, min(len(uj), len(regi))):
            return k
    return None


def _faber_csatol(k: dict, szoveg: str, *, sor=None) -> bool:
    """Az új kívánság a meglévő kérelem megjegyzésébe (a műhely a kérelem olvasásakor látja). Sosem dob."""
    try:
        import faber_sor
        s = sor or faber_sor.sor()
        regi = str(k.get("megjegyzes") or "")
        most = datetime.now(timezone.utc).strftime("%m-%d %H:%M")
        s.allit(int(k["id"]), {"megjegyzes": (regi + "\n" if regi else "") + f"[{most} UTC, a Feldwebel] {szoveg}"})
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("Faber-duplikáció: a #%s kérelemhez nem csatolható: %s", k.get("id"), e)
        return False


def _faber_uzen(args: dict, ctx, kor: dict | None = None) -> str:
    """A Feldwebel → Faber út: aláírt szándék a Bridge-relayen (ugyanaz, mint a Kommandant szóbeli kérése). Új
    kívánság előtt: ha egy nyitott kérelem ugyanarról szól, ahhoz csatol, újat nem nyit (`faber_nyitott_azonos`).
    11-30: az ügyhöz kötendő kívánság (a Kommandant körében) a relay-adatban jelzi, hogy a Faber rutin-nyugtája a
    kabinba menjen (`coordinator.faber_relay_adat`); a válasz a relay azonosítóját is hordozza (a Coordinator ezzel köti)."""
    import faber_relay
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    adat = {"szandek": args.get("tipus") or "allapot", "szoveg": str(args.get("szoveg") or ""),
            "repo": args.get("repo"), "kerelem": args.get("kerelem")}
    if not adat["repo"] and adat["szandek"] == "kivansag":
        # 12-02 (#20): a repó nélküli kívánságnál a kód dönt (a Kommandant szava + válasz-láncolat + kulcsszó; alap: bridge, nem
        # memoria-rag) — kerelem_irany.py
        import kerelem_irany
        adat["repo"] = kerelem_irany.repo_dontes(str((kor or {}).get("text") or ""), adat["szoveg"])
    if adat["szandek"] in ("jovahagy", "elvet"):
        # 11-30, BIZTONSÁG: a gépi kérelem [Mehet]-je (és Mégse-je) kizárólag a Kommandanté — a modell nem dönthet
        # helyette; a KÓD nézi, hogy a Kommandant MOSTANI üzenete kimondott igen (nem) erre a kérelemre
        tilt = _faber_dontes_tiltva(adat["szandek"], adat.get("kerelem"), kor, ctx)
        if tilt:
            # 12-28 (Faber #58): a „nem engedett” szóról ismeri fel a HOPSZ és a nyom, hogy ez szabály, nem eszközhiba
            # (a szó nélkül a visszakérdezés a `faber` hibájának számított: 2/6 hívás, 12-25, Bridge #6011 és #6016)
            return json.dumps({"error": f"nem engedett: {tilt['ok']}", "kerdes": tilt["kerdes"], "nem_futott": True},
                              ensure_ascii=False)
    kszava, forras = _faber_forras(kor)
    if forras:
        adat["forras"] = forras
    if kszava and adat["szandek"] == "kivansag":
        adat["kommandant_szava"] = kszava
    adat = _coordinator.faber_relay_adat(adat, kor)
    if adat["szandek"] == "kivansag" and adat["szoveg"].strip():
        k = faber_nyitott_azonos(adat["szoveg"], adat["repo"])
        if k is not None and _faber_csatol(k, adat["szoveg"]):
            return json.dumps({"ok": True, "csatolva": int(k["id"]), "allapot": k.get("allapot"),
                               "uzenet": f"Erről már van nyitott Faber-kérelem: #{k['id']} ({k.get('allapot')}). "
                                         f"Nem nyitottam újat; a kívánságot hozzá csatoltam. A Faber ezen dolgozik, "
                                         f"és Telegramon ő jelentkezik."}, ensure_ascii=False)
    conn = ctx.get_db()
    try:
        from datetime import datetime, timezone
        mid = faber_relay.tovabbit(conn, token, "szandek", faber_relay.szandek_adat(adat),
                                   datetime.now(timezone.utc).isoformat())
    finally:
        conn.close()
    if not mid:
        return json.dumps({"hiba": "a Faber-relay nem elérhető (nincs Telegram-token a Bridge-en)"}, ensure_ascii=False)
    # 12-03 (Faber #23): a relé száma csak sorba állítás — az eredmény a MÉRT kézbesítést és Faber-állapotot hordozza
    import faber_kezbesites
    return json.dumps(faber_kezbesites.nyugta(ctx.get_db, int(mid), adat["szandek"]), ensure_ascii=False)


def _faber_forras(kor: dict | None) -> tuple[str, str]:
    """(a Kommandant szava szó szerint, a forrás) a Faber-relayhez. A forrás a kör szerepe (feldwebel, leutnant,
    coordinator); ügyhöz kötött körben az ügy EREDETI Kommandant-szava és `coordinator`. Háttérkörben nincs Kommandant-
    szó. Sosem dob."""
    try:
        k = kor or {}
        if k.get("ugy"):
            import feladat_fokonyv
            f = feladat_fokonyv.fokonyv().olvas(int(k["ugy"]))
            return (str(f.cel or "") if f is not None else ""), "coordinator"
        forras = str(k.get("szerep") or "feldwebel") if k else ""
        if not k or k.get("hatter"):
            # háttérkör (recept, cron, @-említés) ügy nélkül: nincs mögötte a Kommandant szava → a Faber gépi /
            # ismeretlen forrásként kezeli, [Mehet] kell (a szerep címkéjét a Faber a Kommandant kérésének venné)
            return "", "hatter"
        return _bizalom.sajat_szavak(k.get("text") or "").strip()[:4000], forras
    except Exception as e:  # noqa: BLE001
        logger.debug("Faber-relay: a forrás nem állapítható meg: %s", e)
        return "", ""


#: a Faber-kapu üzenete után ennyi ideig számít egy puszta „igen” a kapu-kérdésre adott válasznak
FABER_IGEN_ABLAK_S = 6 * 3600
_FABER_IGEN = _re.compile(r"\b(mehet|[ée]les[íi]tsd|[ée]les[íi]theted|j[óo]v[áa]hagyom|igen|csin[áa]ld)\b", _re.I)
_FABER_NEM = _re.compile(r"\b(m[ée]gse|m[ée]gsem|vesd\s+el|elvetem|ne\s+[ée]les[íi]tsd|ne\s+csin[áa]ld)\b", _re.I)


def _faber_dontes_tiltva(szandek: str, kerelem, kor: dict | None, ctx) -> dict | None:
    """A Feldwebel/Leutnant `faber` jovahagy / elvet hívása CSAK akkor fut, ha a Kommandant MOSTANI üzenete
    determinisztikusan kimondja: „mehet a #13” (a szám egyezik), vagy puszta igen / nem közvetlenül a Faber kapu-kérdése
    után (a legutóbbi `faber:kapu` óta ez az egyetlen üzenete, és a kérelem az a kérelem). LLM nem dönt. → None, ha
    futhat; különben {"ok", "kerdes"} — a modell egy mondatban kérdezzen rá. Sosem dob (kétség: tiltva)."""
    import faber_relay
    from feldwebel import jovahagyas
    szam = int(kerelem) if str(kerelem or "").strip().isdigit() else None
    jel = f"#{szam}" if szam else "a függő kérelmet"
    kerdes = (f"Élesítsem {jel}? (igen / nem)" if szandek == "jovahagy" else f"Elvessem {jel}? (igen / nem)")
    tilt = {"ok": ("a Faber-kérelem jóváhagyása és elvetése kizárólag a Kommandanté: a mostani üzenete nem mondja ki "
                   "erre a kérelemre — kérdezz rá egy mondatban"), "kerdes": kerdes}
    try:
        k = kor or {}
        if not k or k.get("hatter") or k.get("ugy"):
            return tilt
        sajat = _bizalom.sajat_szavak(k.get("text") or "").strip()
        if not sajat:
            return tilt
        minta = _FABER_IGEN if szandek == "jovahagy" else _FABER_NEM
        dontes = jovahagyas.valasz(sajat)
        kimondott = faber_relay._kerelem_szam(sajat)
        if kimondott is not None:
            # „mehet a #13”, „élesítsd a 13-ast” — a szám és a szándék egyezzen
            if (szam is None or kimondott == szam) and minta.search(sajat) and not (
                    szandek == "jovahagy" and _FABER_NEM.search(sajat)):
                return None
            return tilt
        if dontes != ("igen" if szandek == "jovahagy" else "nem") and not (
                len(sajat) <= 40 and minta.search(sajat)):
            return tilt
        # puszta igen / nem: KÖZVETLENÜL a Faber kapu-kérdése után (azóta ez az egyetlen Kommandant-üzenet)
        conn = ctx.get_db()
        try:
            kapu = conn.execute("SELECT id, timestamp, message FROM messages WHERE sender = 'faber' AND "
                                "recipient = 'kommandant' AND subject = 'faber:kapu' ORDER BY id DESC LIMIT 1").fetchone()
            if kapu is None:
                return tilt
            utana = conn.execute("SELECT COUNT(*) FROM messages WHERE sender = 'kommandant' AND id > ?",
                                 (kapu["id"],)).fetchone()[0]
        finally:
            conn.close()
        try:
            kid = int(json.loads(kapu["message"] or "{}").get("id") or 0)
            kor_s = (datetime.now(timezone.utc) - datetime.fromisoformat(str(kapu["timestamp"]))).total_seconds()
        except (TypeError, ValueError):
            return tilt
        if utana > 1 or kor_s > FABER_IGEN_ABLAK_S or (szam is not None and szam != kid):
            return tilt
        return None
    except Exception as e:  # noqa: BLE001
        logger.warning("Faber-döntés: az ellenőrzés hibával (tiltva): %s", e)
        return tilt


async def _eszkozkeszlet() -> list:
    """A Feldwebel TELJES eszközlistája, állandó sorrendben: a mag elöl, a betöltő és a lapozó, a többi halasztva
    (`eszkoz_ut.keszlet`). A forrás-sorrend változatlan: TOOLS, a külső appok (Lexonomics, Medical, Studio… szerverenként
    egy eszköz — kulso_mcp.py), a futár, a döntés-szimulátor (dontes_szimulator.py), a Faber és a feladat-ügynökök
    kezelője (feladat_ugynok.py)."""
    from feldwebel import eszkoz_ut
    import kivonat as _kivonat
    osszes = (TOOLS + await _kulso_eszkozok() + _futar_eszkozok() + _adat.eszkoz_definiciok() + _szimulator_eszkozok()
              + _gep.eszkoz_definiciok() + _kassza.eszkoz_definiciok() + _irattar.eszkoz_definiciok()
              + _merleg.eszkoz_definiciok() + _itthon.eszkoz_definiciok() + _emberek.eszkoz_definiciok()
              + _ful.eszkoz_definiciok() + _pult.eszkoz_definiciok() + _ugyvivo.eszkoz_definiciok()
              + _erintettseg.eszkoz_definiciok() + _teendo.eszkoz_definiciok() + _munkasor.eszkoz_definiciok()
              + _csalad.eszkoz_definiciok() + _hivas.eszkoz_definiciok() + _xlsx.eszkoz_definiciok()
              + _openui.eszkoz_definiciok()
              + [FABER_DEF]
              + _ugynok_eszkozok() + _vita_eszkozok() + await _felvett_eszkozok())
    return eszkoz_ut.keszlet(osszes, extra=[_kivonat.LAPOZ_DEF])


def _cli_claus_nyugta(result: str, get_db) -> str:
    """A cli-Claus-nak küldött üzenet eredménye + figyel-e most a gépen (11-25: a Feldwebel azt mondta, „a választ ő
    maga küldi”, miközben a gépen nem futott figyelő, és a kérdés egy órán át a postában állt)."""
    import presence
    try:
        conn = get_db()
        try:
            figyel = presence.friss(conn, "cli-claus")
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — a nyugta kiegészítése nem viheti el a küldés eredményét
        return result
    try:
        d = json.loads(result)
        d = d if isinstance(d, dict) else {"eredmeny": d}
    except (ValueError, TypeError):
        d = {"eredmeny": result}
    d["cli_claus_figyel"] = figyel
    d["megjegyzes"] = ("a gépen most figyel egy Claude Code-ablak: a válasz a kabinban és a Telegramon jön" if figyel else
                       "a gépen most NEM figyel Claude Code-ablak: az üzenet a cli-Claus postájában vár, amíg a "
                       "Kommandant ablakot nem nyit — mondd meg neki; a gép állapotához ott a `gep_allapot`")
    return json.dumps(d, ensure_ascii=False)


def _futar_eszkozok() -> list:
    """A gépen futó futár eszközei (tudasbazis, helyi_fajl, chatgpt, gemini — futar_kliens.py); hibánál üres lista."""
    try:
        import futar_kliens
        return futar_kliens.eszkoz_definiciok()
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a futár-eszközök kimaradtak: %s", str(e)[:200])
        return []


def _szimulator_eszkozok() -> list:
    """A döntés-szimulátor eszköze (dontes_szimulator.py) — csak Anthropic-kulccsal; hibánál üres lista."""
    try:
        import dontes_szimulator
        return dontes_szimulator.eszkoz_definiciok()
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a döntés-szimulátor eszköze kimaradt: %s", str(e)[:200])
        return []


def _ugynok_eszkozok() -> list:
    """A feladat-ügynökök kezelője (feladat_ugynok.py): indít, listáz, leállít, újraindít, futtat, megszüntet — és
    (11-30, 08/B) a feladat-főkönyv (feladat_fokonyv.py): az önálló, több lépéses munka."""
    try:
        import feladat_fokonyv
        import feladat_ugynok
        return [feladat_ugynok.ESZKOZ_DEF, feladat_fokonyv.ESZKOZ_DEF]
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a feladat-ügynök eszköz kimaradt: %s", str(e)[:200])
        return []


def _vita_eszkozok() -> list:
    """A PYRAMID-VITA (pyramid/vita.py): indít, hozzászól, PARANCS (a Kommandant jóváhagy és utasít), tovább, leállít."""
    try:
        from pyramid import vita as pyramid_vita
        return [pyramid_vita.ESZKOZ_DEF]
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a vita-eszköz kimaradt: %s", str(e)[:200])
        return []


async def _felvett_eszkozok() -> list:
    """07/C: a `szolgaltatas` és a Kommandant által felvett MCP-szerverek eszközei (a Postgres-olvasás szálon, 60 mp-es
    gyorstárral); hibánál üres lista."""
    try:
        return await asyncio.to_thread(_mcp.eszkoz_definiciok)
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a felvett szolgáltatások eszközei kimaradtak: %s", str(e)[:200])
        return []


async def _kulso_eszkozok() -> list:
    """A bekötött külső MCP-szerverek eszközei; hibánál üres lista (a Feldwebel enélkül is válaszol)."""
    try:
        import kulso_mcp
        return await kulso_mcp.eszkoz_definiciok()
    except Exception as e:  # noqa: BLE001
        logger.warning("Feldwebel: a külső MCP-eszközök kimaradtak: %s", str(e)[:200])
        return []


def _kapu_vegrehajto(ctx, chat_id, text: str = ""):
    """A jóváhagyott kapu-javaslat végrehajtója: a PONTOS tárolt művelet a kapu nélküli úton (a döntés már megvolt)."""
    async def _v(muvelet: str, args: dict) -> str:
        if muvelet == _jovahagyas.KIFELE_MUVELET:
            # 12-09 (Faber #37): az Előkészítés / Érintettség naptár-javaslata — az eszköz-elosztó nem ismeri, és a
            # modell közvetlenül sem hívhatja; csak a jóváhagyott lépés jut ide (a Bridge egy naptár-írása)
            return await _jovahagyas.kifele_beir(ctx.capture_state, args or {})
        return await _execute_tool_nyers(muvelet, args or {}, ctx, kor={"chat_id": chat_id, "text": text})
    return _v


async def _execute_tool(name: str, args: dict, ctx, kor: dict | None = None, *, modell: str = "",
                        vedett: bool = False) -> str:
    """BIZALMI KAPU (2026-11-29, bizalom.py): minden eszközhívás EGY kapun át, mielőtt lefut. Olvasás és tervezet
    azonnal fut; minden más a Kommandant szaván, szabályain, állandó utasításain múlik. `BIZALOM_MOD`: ki | arnyek
    (alap: ítél és a nyomba naplóz, de a régi út VÁLTOZATLANUL fut) | el (dönt: fut / javaslat / elutasít).
    `kor` nélkül (a feladat-ügynök és a Nachtschicht hívja, csak olvasó eszközre) háttérkör."""
    a = args if isinstance(args, dict) else {}
    chat_id = (kor or {}).get("chat_id")
    # OPENUI (12-02): a generált felület gombjának köre — a nem-olvasó, nem-tervezet lépés javaslat lesz (sosem dob)
    _ou = await _openui.kapu_elott(name, a, ctx, kor)
    if _ou is not None:
        return _ou
    if name == "send_email" and _piszk.piszkozat_e(a):       # 12-26: a kész piszkozat; a kapun belülről megy át
        return await _piszk.eszkoz(a, ctx, kor, modell=modell)
    if _mcp.sajat_e(name):
        # 07/C: ami úgysem futhat (nincs ilyen szerver / eszköz, nem Claude-kör, írás élesítés nélkül), az a kapu ELŐTT
        # kimondott hibát kap — a Kommandant ne kapjon jóváhagyás-kérést olyanra, ami nem futna
        h = _mcp.elozetes_hiba(name, a, modell=modell)
        if h:
            return h
    if name in _ugyintezes.ESZKOZOK:
        # a böngésző-lépés és a belépés megfigyelt tényei (vezérlő, űrlap, oldal, fiók) a kapu elé — kódból, nem a
        # modell argumentumából; a végrehajtó a lépés előtt újra összeveti őket
        a = await _ugyintezes.kapu_elott(name, a, kor)
    szerep_kulcs = str((kor or {}).get("szerep") or "feldwebel")
    hatter = bool((kor or {}).get("hatter"))
    if hatter and not _bizalom.elesitve():
        # HÁTTÉRKÖR (11-30, a Leutnant recept-, feladat- és említés-köre): nincs a Kommandant szava, ami fedné — a még
        # nem élesített kapu mellett (ki / árnyék) kifelé ható lépés nem fut; élesítve a kapu dönt (javaslat).
        # 11-30, SZABAD DELEGÁLÁS (a Kommandant: „Hogy az adott feladatot Ő amúgy kiad-e alügynöknek … az nem érdekel
        # bennünket”): a BELSŐ munkaadás (Faber-kívánság, feladat-ügynök futtatása, feladat) háttérkörben is fut; a
        # Coordinator ügyhöz kötött köre (`ugy`) a belső írást is megteheti (a Kommandant kérése szó szerint az ügyben)
        o = _bizalom.osztaly(name, a)
        if o not in _bizalom.FUTO_OSZTALY and not _belso_munka(name, a, bool((kor or {}).get("ugy"))):
            return json.dumps({"error": HATTER_TILTAS.format(forras=szerep_kulcs, nev=name,
                                                             osztaly=_bizalom.OSZTALY_NEV.get(o, o))},
                              ensure_ascii=False)

    async def _fut():
        return await _execute_tool_nyers(name, a, ctx, kor, modell=modell, vedett=vedett)

    get_db = getattr(ctx, "get_db", None)

    def _kor():
        if hatter:
            return _bizalom.hatter_kor(szerep_kulcs)
        if not (kor and get_db):
            return _bizalom.hatter_kor("feldwebel")
        k = _bizalom.kor_feldwebel(get_db, chat_id)
        if (kor or {}).get("szerep"):
            k.forras = szerep_kulcs          # a „Mit tettem” lapon látszik, ki tette (pl. leutnant)
        return k
    return await _bizalom.kapu(name, a, _kor, _fut, get_db=get_db)


async def _execute_tool_nyers(name: str, args: dict, ctx, kor: dict | None = None, *, modell: str = "",
                              vedett: bool = False) -> str:
    """Execute a tool and return the result as string — a bizalmi kapu MÖGÖTT (`_execute_tool`).

    `kor`: a beszélgetési kör adatai (chat_id, a Kommandant üzenete) — a naptár-jóváhagyás ehhez köti a javaslatot.
    `modell`: az eszközt hívó kör valódi modellje (a `tudasbazis` csak `claude-*`-nak fut). `vedett`: a kör
    tudásbázis-tartalmat hordoz — SiliconFlow-ügynökhöz, általuk olvasott tárba vagy nyilvánosan menő eszköz nem fut."""
    # IMPORTANT: import httpx here — több eszköz-ág közvetlenül használja (a képelemzés 11-22 óta a kapun megy).
    import httpx
    import futar_kliens
    import kulso_mcp

    if vedett and futar_kliens.sf_fele(name, args):
        return json.dumps({"error": futar_kliens.SF_FELE_HIBA}, ensure_ascii=False)
    if name == _bizalom.SZABALY_ESZKOZ:
        # a kapu MÁR megítélte (minden módban: új képesség); itt csak a tárolás
        bk = _bizalom.kor_feldwebel(ctx.get_db, (kor or {}).get("chat_id")) if kor else None
        return _bizalom.szabaly_eszkoz(args or {}, bk)
    if name == "faber":
        # COORDINATOR (11-30): a kívánság a Kommandant kéréséből → ügy, az ügygazda viszi végig, és ő jelent
        return await _coordinator.atadas_utana(name, args, _faber_uzen(args or {}, ctx, kor=kor), kor)
    if name == _eljaras.ESZKOZ or name in _eljaras.SKILL_ESZKOZOK:
        # a megtanult eljárás a Kommandant munkájából született: kínai modellnek nem megy (mint a tudásbázis)
        if modell and not futar_kliens.claude_modell(modell):
            return json.dumps({"error": "az eljárástár csak Claude-modellnek nyílik (a Kommandant munkájából született)"},
                              ensure_ascii=False)
        import asyncio as _aio       # a függvény később helyben is importálja az `asyncio`-t (UnboundLocalError)
        return await _aio.to_thread(_eljaras.hiv, name, args or {})
    if name in _memoria.ESZKOZOK:
        # TARTÓS MEMÓRIA + RÉGI BESZÉLGETÉSEK (12-02, Hermes h1): csak Claude-modellnek (a Kommandant személyes adata)
        import asyncio as _aio
        return await _aio.to_thread(_memoria.vegrehajt, name, args or {}, kor=kor, modell=modell, get_db=ctx.get_db)
    if name == _kepessegek.ESZKOZ:
        # KÉPESSÉGLAP (12-02): az eszközkészlet, a kapcsolók, a csatornák élőben; nem-Claude modell a Kommandant saját
        # neveit nem kapja (`kepessegek.hiv`). Csak olvas, sosem dob
        return await _kepessegek.hiv(args or {}, keszlet=_eszkozkeszlet, get_db=getattr(ctx, "get_db", None),
                                     modell=modell)
    if name in _ugyintezes.ESZKOZOK:
        return await _ugyintezes.hiv(name, args or {}, kor=kor)
    if name == "ugynok":
        # FELADAT-ÜGYNÖK (2026-11-23): „indíts egy ügynököt, ami…”, „állítsd le a kamatfigyelőt”. Az ügynök Claude-on
        # fut, a naplója SiliconFlow-ügynökhöz nem kerül (feladat_ugynok.py), ezért tudásbázis-tartalmú körben is mehet.
        import feladat_ugynok
        return await _coordinator.atadas_utana(
            name, args, await feladat_ugynok.feldwebel_hiv(args or {}, ctx, vedett=vedett, kor=kor), kor)
    if name == "feladat":
        # FELADAT-FŐKÖNYV (2026-11-30, 08/B): az önálló, több lépéses munka. A Kommandant üzenete (`kor["text"]`) szó
        # szerint megy át; a feladat Claude-on fut, és SiliconFlow-kör csak címet, állapotot kap (feladat_fokonyv.py).
        import feladat_fokonyv
        return await _coordinator.atadas_utana(
            name, args, await feladat_fokonyv.feldwebel_hiv(args or {}, ctx, kor=kor, modell=modell), kor)
    if name == "vita":
        # PYRAMID-VITA (2026-11-23): „vitassák meg…”, „a 18-as vitához: …”, „jó, csináljátok ezt…” (parancs). A
        # résztvevők SiliconFlow-modellek: tudásbázis-tartalmú körből a szöveg nem mehet (`futar_kliens.SF_FELE_IRASKOR`).
        from pyramid import vita as pyramid_vita
        return await pyramid_vita.feldwebel_hiv(args or {}, ctx)
    if name == _adat.ESZKOZ:
        # a Kommandant saját adatforrásai: csak Claude-modellnek (a kínai modell kimondott hibát kap — adat_bekotes)
        import asyncio as _aio
        return await _aio.to_thread(_adat.eszkoz, args or {}, modell=modell)
    if _kassza.sajat_e(name):
        # KASSZA (10): a Kommandant pénze — csak Claude-modellnek; a kézi egyenleg `beallit` osztályú (a kapu ítéli)
        import asyncio as _aio
        return await _aio.to_thread(_kassza.eszkoz, name, args or {}, modell=modell)
    if name == _irattar.ESZKOZ:
        # IRATTÁR (12/2): a Kommandant iratainak lejáratai — csak Claude-modellnek; a válaszból naptár-JAVASLAT lesz
        # (a beírás a Kommandant következő igenje, a jovahagyas útján)
        import asyncio as _aio
        return await _aio.to_thread(_irattar.eszkoz, args or {}, modell=modell, kor=kor,
                                    get_db=getattr(ctx, "get_db", None))
    if name == _merleg.ESZKOZ:
        # MÉRLEG (12/3): a rétegek olvasása egy irat vagy állítás ellenőrzéséhez (olvas). A bemenet a Kommandant mostani
        # üzenete (`kor["text"]`, a mellékletével), ha a modell nem ad szöveget; személyes iratot csak Claude-kör kér
        return await _merleg.hiv(args or {}, modell=modell, kor=kor, get_db=getattr(ctx, "get_db", None),
                                 vedett=vedett)
    if name == _teendo.ESZKOZ:
        # TEENDŐLISTA (H2): a kör saját listája (ügy / beszélgetés kulcsán), verzió-őrrel; LLM és hálózat nélkül
        return _teendo.eszkoz(args or {}, kor=kor)
    if name == _itthon.ESZKOZ:
        # ITTHON (12/4): nyilvános hazai adat olvasása (olvas). Téma nélkül a Kommandant mostani üzenete (`kor["text"]`)
        # dönt; a kimenő kérésbe a kerületnél pontosabb hely nem kerül (`itthon.kimeno_ellenor`)
        return await _itthon.hiv(args or {}, kor=kor)
    if name == _emberek.ESZKOZ:
        # EMBEREK (12/6): a Kommandant kapcsolatai — csak Claude-modellnek; a `valasz` (egyezés, ígéret) csak a
        # Kommandant körében. Üzenetet nem küld, naptárba nem ír
        import asyncio as _aio
        return await _aio.to_thread(_emberek.eszkoz, args or {}, modell=modell, kor=kor)
    if name == _ful.ESZKOZ:
        # FÜL (12/7): a felvételek átirata és teendő-javaslatai — csak Claude-modellnek; csak olvas
        import asyncio as _aio
        return await _aio.to_thread(_ful.eszkoz, args or {}, modell=modell, kor=kor)
    if name == _ugyvivo.ESZKOZ:
        # ÜGYVIVŐ (14): csak Claude-modellnek; a `nyit`, `dont`, `lep` csak a kapu engedélyével (a Kommandant szava) —
        # engedély nélkül kapu-javaslat lesz. A levél maga `send_email`, az ügyvivő köréből, a kapun
        return await _ugyvivo.hiv(args or {}, kor=kor, modell=modell, get_db=ctx.get_db)
    if name == _erintettseg.ESZKOZ:
        # ÉRINTETTSÉG (15): csak Claude-modellnek; a lista olvas, a figyelés felvétele csak a Kommandant körében
        import asyncio as _aio       # 12-09: import nélkül UnboundLocalError (a `_aio` a függvényben helyi név)
        return await _aio.to_thread(_erintettseg.eszkoz, args or {}, modell=modell, kor=kor)
    if name == _openui.ESZKOZ:
        # OPENUI (12-02): egy ```openui blokk képként (PNG + SVG) és adatként a Kommandant Studiójába, minőségkapuval
        return await _openui.hiv(args or {})
    if name == _pult.ESZKOZ:
        # PULT (12/8): a saját termékek összesített telemetriája — csak Claude-modellnek; csak olvas. Termék nélkül a
        # Kommandant mostani üzenete (`kor["text"]`) dönt
        return await _pult.hiv(args or {}, modell=modell, kor=kor)
    if name == _munkasor.ESZKOZ:
        # MUNKASOR (Hermes 2. hullám): szervezőként (tábla, bontás, raj, felold); csak Claude-modellnek
        return await _munkasor.hiv(args or {}, kor=kor, modell=modell)
    if name == _csalad.ESZKOZ:
        # CSALÁD-HASZNÁLAT (12-05): a Bridge adatbázisából, tartalom nélkül; csak Claude-modellnek
        import asyncio as _aio
        return await _aio.to_thread(_csalad.eszkoz, args or {}, modell=modell, get_db=getattr(ctx, "get_db", None))
    if name == _gep.ESZKOZ:
        # SAJÁT GÉP (07/B): a kód a zárkában; kínai modell nem futtat (kimondott hiba), a hálózatos mód a saját kapuján

        async def _studio_gep(eszkoz, parameterek):
            return await kulso_mcp.hiv("studio", eszkoz, parameterek, max_kar=200_000)
        return await _gep.hiv(args or {}, modell=modell, vedett=vedett, studio_hiv=_studio_gep,
                              get_db=getattr(ctx, "get_db", None),
                              hivo=_gep.HIVO_FELDWEBEL if kor else "hatter")   # kör nélkül: ügynök, Nachtschicht
    if futar_kliens.sajat_e(name):
        return await futar_kliens.hiv(name, args, get_db=ctx.get_db, modell=modell)

    if name == _mcp.ESZKOZ:
        # 07/C: link a kabin Szolgáltatások lapjára + a felvettek listája (felvenni, tokent beírni a modell nem tud)
        import asyncio as _aio       # a függvény később helyben is importálja az `asyncio`-t (UnboundLocalError)
        return await _aio.to_thread(_mcp.eszkoz, args or {})
    if _mcp.sajat_e(name):
        # 07/C: a Kommandant által felvett MCP-szerver (csak Claude-kör; az írás éles kapuval + MCP_BEKOTES)
        return await _mcp.hiv(name, args or {}, modell=modell)

    if kulso_mcp.sajat_e(name):
        return await kulso_mcp.hiv(name, str(args.get("eszkoz") or ""), kulso_mcp.hivas_parameterei(name, args))

    import dontes_szimulator
    if dontes_szimulator.sajat_e(name):
        # a futás a háttérben indul (perceket vesz igénybe): ez a válasz a NYUGTA, az eredmény külön üzenetben jön
        return await dontes_szimulator.feldwebel_hiv(args, ctx)

    if name == "gmail_search":
        query = args.get("query", "")
        message_id = str(args.get("message_id") or "").strip()
        if not query and not message_id:
            return json.dumps({"error": "Nincs keresési query (vagy message_id)"})
        if not ctx.capture_state.get("_capture_inbox_func"):
            return json.dumps({"error": "Gmail nem elérhető"})
        idezet = {"idezet_nelkul": True} if args.get("idezet_nelkul") else {}   # 12-12 (Faber #44): kimondva vág
        try:
            if message_id:   # 12-08: egy levél egészben, lapozva (levelolvaso.lap)
                return await ctx.capture_state["_capture_inbox_func"](
                    message_id=message_id, tol=args.get("tol") or 0, caller="feldwebel", **idezet)   # tol: nincs a sémában (plafon)
            result = await ctx.capture_state["_capture_inbox_func"](
                limit=10, query=query, caller="feldwebel", torzs=_levelolvaso.TORZS_MAX_KAR, **idezet
            )
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "gmail_poll":
        if not ctx.capture_gmail_poll:
            return json.dumps({"error": "Gmail poll nem elérhető"})
        try:
            result = await ctx.capture_gmail_poll(caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "calendar_poll":
        if not ctx.capture_calendar_poll:
            return json.dumps({"error": "Calendar poll nem elérhető"})
        try:
            result = await ctx.capture_calendar_poll(caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "create_task":
        title = args.get("title", "")
        if not title:
            return json.dumps({"error": "Nincs feladat megadva"})
        try:
            conn = ctx.get_db()
            ts = datetime.now(timezone.utc).isoformat()
            # 11-30 (Faber #11): az `updated_at` a szerver sémájában NOT NULL — nélküle a beszúrás „NOT NULL constraint
            # failed” hibával bukott; a felvevő a kör szerepe (feldwebel / leutnant)
            cur = conn.execute(
                "INSERT INTO tasks (title, assigned_to, assigned_by, status, priority, created_at, updated_at) "
                "VALUES (?, 'cli-claus', ?, 'pending', 'normal', ?, ?)",
                (title, str((kor or {}).get("szerep") or "feldwebel"), ts, ts)
            )
            conn.commit()
            conn.close()
            return json.dumps({"success": True, "task_id": cur.lastrowid, "title": title}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == _forraskod.ESZKOZ:
        # 12-01 (Faber #16): a Bridge kimenő (magától küldött) üzeneteinek naplója is — a csak-Claude sor szövege csak
        # Claude-modellnek. Cset-szűrő nélkül: a Bridge a Kommandantnak küld, a Leutnant és a Coordinator saját
        # csetjéből is ezt kell látni.
        import functools as _ft
        return await _forraskod.eszkoz(args, naplo=_ft.partial(
            _forras_cimke.naplo_keres, ctx.get_db, claude=futar_kliens.claude_modell(modell)))

    if name == "update_task":
        import feladatlista
        try:
            ered = feladatlista.modosit(ctx.get_db, args.get("task_id"), title=args.get("title") or None,
                                        status=args.get("status") or None, description=args.get("note") or None,
                                        caller=str((kor or {}).get("szerep") or "feldwebel"))
        except Exception as e:  # noqa: BLE001 — az eszközhurok hibát kap, nem kivételt
            return json.dumps({"error": str(e)}, ensure_ascii=False)
        return json.dumps(ered, ensure_ascii=False)

    if name == "list_tasks":
        try:
            conn = ctx.get_db()
            rows = conn.execute(
                "SELECT id, title, status, priority, assigned_to FROM tasks "
                "WHERE status IN ('pending', 'in_progress') "
                "ORDER BY created_at DESC LIMIT 15"
            ).fetchall()
            conn.close()
            tasks = [{"id": r["id"], "title": r["title"], "status": r["status"],
                      "priority": r["priority"], "assigned_to": r["assigned_to"]} for r in rows]
            return json.dumps({"tasks": tasks}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "ai_query":
        model = args.get("model", "deepseek")
        prompt = args.get("prompt", "")
        news_context = args.get("news_context", "") or ""
        if not prompt:
            return json.dumps({"error": "Nincs prompt megadva"})

        # Route through ai_task for web search capability
        ai_task_func = ctx.capture_state.get("_ai_task_func")
        if ai_task_func:
            try:
                now = datetime.now(timezone.utc)
                date_info = f"\n\n[Mai dátum: {now.strftime('%Y.%m.%d')} ({WEEKDAYS_HU[now.weekday()]})]"
                agent_tasks = json.dumps({model: {"prompt": prompt + date_info, "max_tokens": 3000}})
                result_json = await ai_task_func(
                    title=f"Feldwebel → {model}: {prompt[:60]}",
                    description=prompt + date_info,
                    assigned_by="feldwebel",
                    agent_tasks=agent_tasks,
                    news_context=news_context,
                )
                result = json.loads(result_json)
                task_id = result.get("task_id")

                if task_id:
                    # Poll for result (ai_task runs in background thread)
                    import asyncio
                    for _ in range(60):  # max 120s wait
                        await asyncio.sleep(2)
                        conn = ctx.get_db()
                        row = conn.execute(
                            "SELECT content FROM ai_task_results WHERE task_id = ? LIMIT 1",
                            (task_id,)
                        ).fetchone()
                        status = conn.execute(
                            "SELECT status FROM ai_tasks WHERE id = ?", (task_id,)
                        ).fetchone()
                        conn.close()
                        if row:
                            return json.dumps({
                                "model": model, "response": row["content"],
                                "task_id": task_id
                            }, ensure_ascii=False)
                        if status and status["status"] == "failed":
                            return json.dumps({"error": f"AI task #{task_id} failed"})
                    return json.dumps({"error": f"AI task #{task_id} timeout (120s)"})
                return result_json
            except Exception as e:
                logger.error("ai_query via ai_task failed: %s", e)

        # Fallback: direct ai_query (no web search)
        ai_query_func = ctx.capture_state.get("_ai_query_func")
        if ai_query_func:
            try:
                return await ai_query_func(model=model, prompt=prompt, caller="feldwebel",
                                           news_context=news_context)
            except Exception as e:
                return json.dumps({"error": str(e)})

        return json.dumps({"error": "AI query nem elérhető"})

    if name == "ai_task":
        title = args.get("title", "")
        description = args.get("description", "")
        news_context = args.get("news_context", "") or ""
        if not title or not description:
            return json.dumps({"error": "Cím és leírás szükséges"})
        if not ctx.capture_state.get("_ai_task_func"):
            return json.dumps({"error": "AI task nem elérhető"})
        # 12-01: KÜLÖN FELADAT AGENTENKÉNT (a szerver dispatch-módja). Eddig a Feldwebel csak broadcastolni tudott: a
        # „Kimi ezt, a GLM azt” kérésből mindhárom ugyanazt kapta. Csak a három rizsrakéta: a Leutnant név szerint
        # szólítható, és a dispatchból önmagát is hívhatná.
        kulon = args.get("agent_tasks") or {}
        if isinstance(kulon, str):
            try:
                kulon = json.loads(kulon)
            except ValueError:
                return json.dumps({"error": "agent_tasks: {\"kimi\": \"…\", \"deepseek\": \"…\", \"glm5\": \"…\"} alakú legyen"},
                                  ensure_ascii=False)
        if not isinstance(kulon, dict):
            kulon = {}
        ismeretlen = sorted(k for k in kulon if k not in AI_TASK_AGENTEK)
        if ismeretlen:
            return json.dumps({"error": f"ismeretlen agent: {', '.join(ismeretlen)} — csak {', '.join(AI_TASK_AGENTEK)}"},
                              ensure_ascii=False)
        kulon = {k: str(v).strip() for k, v in kulon.items() if str(v or "").strip()}
        try:
            now = datetime.now(timezone.utc)
            date_info = f"\n\n[Mai dátum: {now.strftime('%Y.%m.%d')} ({WEEKDAYS_HU[now.weekday()]}). Az adatoknak FRISSNEK kell lenniük!]"
            hivas = {"title": title, "description": description + date_info, "assigned_by": "feldwebel",
                     "news_context": news_context}
            if kulon:
                # a közös cél minden agent saját feladata elé kerül — a dispatch-módban csak a saját promptját látja
                hivas["agent_tasks"] = json.dumps(
                    {k: {"prompt": f"KÖZÖS CÉL: {description}\n\nA TE FELADATOD: {v}{date_info}"} for k, v in kulon.items()},
                    ensure_ascii=False)
            result_json = await ctx.capture_state["_ai_task_func"](**hivas)
            # Return immediately — user can ask for results later with read_task_results. 11-30: a Kommandant kéréséből
            # ügy lesz — az eredményt a Coordinator veti össze a kéréssel, és ő jelent (coordinator.py)
            return await _coordinator.atadas_utana(name, args, result_json, kor)
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "read_task_results":
        task_id = args.get("task_id", 0)
        if not task_id:
            return json.dumps({"error": "task_id szükséges"})
        try:
            conn = ctx.get_db()
            task = conn.execute(
                "SELECT title, status FROM ai_tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if not task:
                conn.close()
                return json.dumps({"error": f"Task #{task_id} nem található"})
            if task["status"] in ("pending", "running"):
                conn.close()
                return json.dumps({"task_id": task_id, "status": task["status"],
                                   "message": f"Task #{task_id} még fut, az agentek dolgoznak."})
            rows = conn.execute(
                "SELECT agent, content FROM ai_task_results WHERE task_id = ? ORDER BY timestamp",
                (task_id,)
            ).fetchall()
            conn.close()
            if rows:
                parts = []
                for r in rows:
                    parts.append(f"**{r['agent'].upper()}**:\n{r['content'][:2000]}")
                return json.dumps({
                    "task_id": task_id, "title": task["title"], "status": task["status"],
                    "agent_results": "\n\n---\n\n".join(parts)
                }, ensure_ascii=False)
            return json.dumps({"task_id": task_id, "status": task["status"], "message": "Nincs eredmény"})
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == _signal_kuld.ESZKOZ:
        # SIGNAL MÁSNAK (2026-12-02): TERVEZET — a címzettet a gép oldja fel, a küldés a Kommandant jóváhagyásán múlik
        return await _signal_kuld.eszkoz(args or {}, ctx, kor, modell=modell)

    if name == _hivas.ESZKOZ:
        # IDŐZÍTETT HÍVÁS (2026-12-06): tervezet + kapu-javaslat; a jóváhagyás csak a kapu engedélyével (a Kommandant
        # szava), a hívást a gép indítja a megadott időben — csak Claude-modellnek
        return await _hivas.eszkoz(args or {}, ctx, kor, modell=modell)

    if name == _xlsx.ESZKOZ:
        # GMAIL-TERVEZET + XLSX (2026-12-21, Faber #49): a Nachtschicht útja — piszkozat, nem küld; csak Claude-modellnek
        return await _xlsx.eszkoz(args or {}, ctx, kor, modell=modell)

    if name == "send_email" and _piszk.piszkozat_e(args):     # 12-26: ide csak a jóváhagyott javaslat jut
        return await _piszk.jovahagyott(args, ctx, kor)

    if name == "send_email":
        to = args.get("to", "")
        subject = args.get("subject", "")
        body = args.get("body", "")
        if not to or not subject or not body:
            return json.dumps({"error": "to, subject, body mind szükséges"})
        send_func = ctx.capture_state.get("_send_email_func")
        if not send_func:
            return json.dumps({"error": "Email küldés nem elérhető"})
        try:
            result = await send_func(to=to, subject=subject, body=body, caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "studio_dokumentum":   # 12-08 este: a Nachtschicht/feladat-ügynök determinisztikus útja (feltöltés → docx)
        import nachtschicht as _ns
        r = await _ns.studio_dokumentum(_ns.BridgeForras(ctx, getattr(ctx, "get_db", None)), args.get("cim"),
                                        args.get("markdown"), modell or "")
        return json.dumps(r, ensure_ascii=False)

    if name == "read_gmail_attachment":
        message_id = args.get("message_id", "")
        attachment_index = args.get("attachment_index", 0)
        if not message_id:
            return json.dumps({"error": "message_id szükséges (gmail_search-ből)"})
        read_att_func = ctx.capture_state.get("_read_gmail_attachment_func")
        if not read_att_func:
            return json.dumps({"error": "Csatolmány olvasás nem elérhető"})
        try:
            lapoz = {"tol": args["tol"]} if args.get("tol") else {}
            result = await read_att_func(message_id=message_id, attachment_index=attachment_index, caller="feldwebel", **lapoz)
            if kor is None:                 # a feladat-ügynök maga olvastatja el a képet (a saját keretéből)
                return result
            import csatolmany_kep
            import nachtschicht as _ns       # 12-26: kép és szkennelt PDF — a kör saját Claude-modelljével
            return await csatolmany_kep.korben(result, args, _ns.BridgeForras(ctx, getattr(ctx, "get_db", None)),
                                               modell=modell, cel="feldwebel/kep-csatolmany")
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "calendar_create":
        summary = args.get("summary", "")
        start = args.get("start_time", "") or args.get("start", "")
        end = args.get("end_time", "") or args.get("end", "")
        description = args.get("description", "")
        if not summary or not start:
            return json.dumps({"error": "summary és start_time szükséges"})
        adat = {"summary": summary, "start": start, "end": end, "description": description,
                "reminder_minutes": _jovahagyas.emlekezteto_percek(args.get("reminder_minutes"))}
        # KÓDKAPU (2026-11-22): csak a Kommandant kifejezett igenje után ír. Ha ez a kör maga az igen (a modell előbb
        # szövegben kérdezett a naptárról), most ír; különben a hívás javaslat, és a Kommandant „mehet”-je dönt.
        chat_id = (kor or {}).get("chat_id")

        async def _javasol(_itelet=None):
            try:
                draft_id = _jovahagyas.javasol(ctx.get_db, chat_id, adat)
            except Exception as e:  # noqa: BLE001
                return json.dumps({"error": f"a javaslat nem menthető: {e}"}, ensure_ascii=False)
            return json.dumps({
                "status": "jovahagyasra_var", "draft_id": draft_id, "beirva": False,
                "javaslat": _jovahagyas.javaslat_szoveg(adat),
                "teendo": ("MÉG NINCS a naptárban. Mondd el a Kommandantnak pontosan ezt a javaslatot, és kérdezd "
                           "meg: „Beírjam a naptárba? (igen / mehet)”. Egy szava elég; addig ne írd, hogy beírtad."),
            }, ensure_ascii=False)
        if not (kor and not kor.get("hatter") and _jovahagyas.azonnal_irhat(ctx.get_db, chat_id, kor.get("text") or "")):
            return await _javasol()

        async def _ir():
            return json.dumps(await _jovahagyas.beir(ctx.capture_state.get("_create_calendar_func"), adat),
                              ensure_ascii=False)
        # a kör maga az igen: a tényleges írás a bizalmi kapun át — árnyékban a régi út (ír) + az ítélet a nyomba;
        # élesen a kapu dönt, és ha kérdezne, a régi javaslat-út jön (a Kommandant következő igenje írja be)
        return await _bizalom.kapu("create_calendar_event", adat,
                                   lambda: _bizalom.kor_feldwebel(ctx.get_db, chat_id), _ir, get_db=ctx.get_db,
                                   ha_kerdez=_javasol)

    if name == "tweet_tervezet":
        # KÓDKAPU (2026-11-23): csak TERVEZET az action_drafts-ban — posztolni a Feldwebel nem tud; a Kommandant a kabin
        # gombjával vagy a kifejezett mondattal hagyja jóvá (twitter_poszt.py).
        import twitter_poszt
        chat_id = str((kor or {}).get("chat_id") or "")
        try:
            out = twitter_poszt.tervezet(ctx.get_db, str(args.get("szoveg") or args.get("text") or ""),
                                         str(args.get("link") or ""), forras="feldwebel",
                                         source_message_id=f"feldwebel:{chat_id}", chat_id=chat_id)
        except Exception as e:  # noqa: BLE001
            out = {"error": f"a tervezet nem menthető: {type(e).__name__}: {str(e)[:200]}"}
        return json.dumps(out, ensure_ascii=False)

    if name == "hog_keszit":
        # OPERATION HOG (2026-11-23, hog.py): csak a HÁTTÉRFUTÁS indul (Sonnet ír) — publikálni és posztolni a Feldwebel
        # nem tud; a kész tervezetet a Kommandant a kabin gombjával vagy a kifejezett mondattal hagyja jóvá.
        import hog
        chat_id = str((kor or {}).get("chat_id") or "")
        try:
            out = await hog.inditas(ctx, args, chat_id)
        except Exception as e:  # noqa: BLE001
            out = {"error": f"a HOG nem indítható: {type(e).__name__}: {hog._tisztit(e)[:200]}"}
        return json.dumps(out, ensure_ascii=False)

    if name == "web_fetch":
        # 11-23: a fetch-LÁNC (lekeres.py), nem egyetlen GET: YouTube-linkre a leirat, PDF-re méretplafon + az első
        # oldalak szövege, SSL-hibára / üres héjra / falra a következő fok (Lightpanda → brave-mcp → Echolot Engine).
        # A HTML 6000 karakterig megy (a Feldwebel ablaka); a nagy PDF-et és leiratot a hurok kivonatolója sűríti.
        import lekeres
        return json.dumps(await lekeres.oldal(str(args.get("url") or "")), ensure_ascii=False)

    if name == "magyar_kozlony":
        # 11-24: a hivatalos lap saját keresője + a lapszám PDF-je (kozlony.py) — a Pótor-kutatás kinevezése a webes
        # keresőkkel nem jött elő, a Közlöny keresőjével egy hívás.
        import kozlony
        return json.dumps(await kozlony.kereses(str(args.get("kifejezes") or ""), args.get("max_lapszam")),
                          ensure_ascii=False)

    if name == "web_search":
        # Bridge-szintű _web_search-t hívjuk (brave-mcp primary + DDG fallback,
        # 10-min cache, bot-resistant). Lazy import, hogy a Feldwebel-modul
        # függetlenül indítható maradjon.
        q = (args.get("query") or "").strip()
        if not q:
            return json.dumps({"error": "query required"})
        import helyvedo
        if helyvedo.otthon_e(q):
            # 12-03: a Kommandant lakcíme külső keresőbe nem megy (a lakóhely-szabály); a táv a földgömbé
            return helyvedo.WEB_OTTHON_HIBA
        try:
            from server import _web_search
            # S-009: a Kommandant kifejezett motor-kérése ("ezt searxng-vel")
            # eddig itt veszett el — nem volt hova mennie.
            return await _web_search(q, engine=(args.get("engine") or "auto"))
        except Exception as e:
            return json.dumps({"error": f"web_search exception: {type(e).__name__}: {e}"})

    if name == "utazas":
        import utazas as _utazas
        # 12-07 este (a Kommandant: „ha egy ilyen kérés indulna, akkor automatikusan nyisson egy utazás összevető
        # ügynököt, az pedig a saját chatjében automatikusan nyissa meg a felületet”): a beszélgetési kör (Feldwebel,
        # Leutnant — `kor` van) TELJES út-kérése egyszeri utazási ügynököt indít; a feladat-ügynök saját hívása
        # (`kor` nélkül) maga keres. Ha az ügynök nem jön létre, a kör maga keres (a kérés nem vész el).
        import feladat_ugynok as _fu
        get_db = getattr(ctx, "get_db", None)
        if kor is not None and get_db and str(args.get("muvelet") or "ut") in _fu.UTAZAS_UGYNOK_MUVELETEK:
            try:
                out = _fu.utazas_ugynok_indit(args, get_db=get_db, ki=str(kor.get("szerep") or "feldwebel"),
                                              kerdes=str(kor.get("text") or ""), vedett=vedett)
            except Exception as e:  # noqa: BLE001
                out = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            if out.get("ok"):
                return json.dumps(_fu._feldwebelnek(out), ensure_ascii=False, default=str)
            logger.warning("utazas: az utazási ügynök nem jött létre (%s) — a kör maga keres", out.get("error"))
        return await _utazas.vegrehajt(args)

    if name == "web_scrape":
        # JS-rendered Puppeteer-scrape brave-mcp-server-en át (Eurostat newsroom,
        # MNB-honlap, ECB press release, stb.). Akkor érdemes a web_fetch helyett,
        # ha az URL SPA / JS-rendered.
        url = (args.get("url") or "").strip()
        if not url or not url.startswith("http"):
            return json.dumps({"error": "Érvényes URL szükséges"})
        import lekeres
        if lekeres.youtube_id(url):          # 11-23: a videóoldal 205 karakter — a leirat kell
            return json.dumps(await lekeres.oldal(url), ensure_ascii=False)
        try:
            wait_time = max(0, min(15000, int(args.get("wait_time", 3000))))
        except (TypeError, ValueError):
            wait_time = 3000
        try:
            from server import _brave_mcp_scrape, BRAVE_MCP_ENABLED
            result = await _brave_mcp_scrape(url, wait_time=wait_time) if BRAVE_MCP_ENABLED else None
            md = ((result or {}).get("markdown") or (result or {}).get("text") or "").strip()
            via = "brave"
            if len(md) < 200:
                # 12-01: a Brave leállt (minden lap 25 s-os időtúllépés) — a render tartaléka a Lightpanda, majd az
                # Engine; az ügynök nem marad vak („a feladatkezelő ügynöknek is el kell tudnia érnie a tooljainkat”)
                tart = await lekeres.renderelt(url)
                if tart and len(tart["content"]) > len(md):
                    md, via, result = tart["content"].strip(), tart["via"], result or {}
            if not md:
                return json.dumps({"error": "a lap egyik böngészővel sem renderelődött (Brave, Lightpanda, Engine)",
                                   "url": url}, ensure_ascii=False)
            # a hosszú lapot a hurok kivonatolója kezeli (eredmeny_lapoz); a plafon csak a szélsőség ellen
            if len(md) > WEB_SCRAPE_MAX:
                md = md[:WEB_SCRAPE_MAX] + f"\n\n[...truncated, total {len(md)} chars]"
            return json.dumps({
                "url": (result or {}).get("url", url),
                "title": ((result or {}).get("title") or "").strip(),
                "markdown": md, "via": via,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": f"web_scrape exception: {type(e).__name__}: {e}"})

    if name == "read_memory":
        key = args.get("key", "")
        category = args.get("category", "")
        read_mem_func = ctx.capture_state.get("_read_memory_func")
        if not read_mem_func:
            return json.dumps({"error": "Memory olvasás nem elérhető"})
        try:
            result = await read_mem_func(key=key, category=category, caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "search_memory":
        query = args.get("query", "")
        if not query:
            return json.dumps({"error": "Keresési kifejezés szükséges"})
        search_mem_func = ctx.capture_state.get("_search_memory_func")
        if not search_mem_func:
            return json.dumps({"error": "Memory keresés nem elérhető"})
        try:
            result = await search_mem_func(query=query, caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "write_memory":
        # 12-03: a közös memória írása. Háttérkörben (recept, említés, feladat-ügynök) nem: ott külső tartalom is van,
        # és ellenőrzés nélkül nem kerül az irattárba (a `memory` eszköz mintája). Meglévő kulcsot csak kimondva ír felül.
        if (kor or {}).get("hatter"):
            return json.dumps({"error": "háttérkörben a közös memória csak olvasható; a tartós tanulságot a "
                                        "tanulókör írja be a beszélgetés után"}, ensure_ascii=False)
        key = str(args.get("key") or "").strip()
        value = str(args.get("value") or "").strip()
        if not key or not value:
            return json.dumps({"error": "key és value szükséges"}, ensure_ascii=False)
        write_mem_func = ctx.capture_state.get("_write_memory_func")
        read_mem_func = ctx.capture_state.get("_read_memory_func")
        if not write_mem_func:
            return json.dumps({"error": "Memória írás nem elérhető"}, ensure_ascii=False)
        try:
            if read_mem_func and not args.get("felulir"):
                try:
                    meglevo = json.loads(await read_mem_func(key=key, caller="feldwebel"))
                except (TypeError, ValueError):
                    meglevo = {}
                regi = str((meglevo or {}).get("value") or "") if isinstance(meglevo, dict) else ""
                if regi and regi.strip() != value:
                    return json.dumps({"error": "ez a kulcs már létezik — bővítsd a régi szöveget, és írd vissza "
                                                "felulir=true-val, vagy válassz új kulcsot",
                                       "key": key, "meglevo": regi[:1500]}, ensure_ascii=False)
            eredmeny = await write_mem_func(key=key, value=value, category=str(args.get("category") or "general"),
                                            tags=str(args.get("tags") or ""), instance="feldwebel")
            # ÍRNI, OLVASNI, ELLENŐRIZNI (a Kommandant, 12-03: minden csatlakozó általános szabálya): az írás után
            # visszaolvasunk — „beírva” csak akkor, ha a tárban pontosan ez áll
            if not read_mem_func:
                return eredmeny
            try:
                vissza = json.loads(await read_mem_func(key=key, caller="feldwebel"))
            except (TypeError, ValueError):
                vissza = {}
            if isinstance(vissza, dict) and str(vissza.get("value") or "") == value:
                return json.dumps({"status": "saved", "key": key, "ellenorizve": True}, ensure_ascii=False)
            return json.dumps({"error": "az írás után a visszaolvasás nem egyezik: a beírás NEM igazolt — ezt mondd ki",
                               "key": key, "iras": str(eredmeny)[:300]}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    if name == "send_message":
        recipient = str(args.get("recipient") or "").strip()
        if futar_kliens.claude_posta(recipient):
            # egy alakban („CLI-Claus” → cli-claus): a gépi figyelő és a SiliconFlow-kizárás (SF_KIZARAS_SQL) erre néz
            recipient = recipient.lower()
        subject = args.get("subject", "")
        message = args.get("message", "")
        if not recipient or not message:
            return json.dumps({"error": "recipient és message szükséges"})
        send_msg_func = ctx.capture_state.get("_send_message_func")
        if not send_msg_func:
            return json.dumps({"error": "Bridge üzenet küldés nem elérhető"})
        try:
            # A server.send_message-ben a jogosultság-kapu a `sender`-t nézi, `caller` paramétere nincs: a régi
            # `caller="feldwebel"` minden hívást TypeError-ral buktatott („unexpected keyword argument 'caller'”,
            # Faber #6). Az őr: tests/test_feldwebel_send_message.py.
            result = await send_msg_func(sender="feldwebel", recipient=recipient, subject=subject or "Feldwebel üzenet", message=message)
            if recipient == "cli-claus":
                result = _cli_claus_nyugta(result, ctx.get_db)
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "search_discussions":
        query = args.get("query", "")
        if not query:
            return json.dumps({"error": "Keresési kifejezés szükséges"})
        search_disc_func = ctx.capture_state.get("_search_discussions_func")
        if not search_disc_func:
            return json.dumps({"error": "Diskusszió keresés nem elérhető"})
        try:
            result = await search_disc_func(query=query, caller="feldwebel")
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    # ── Echolot / Hírmagnet / Agora tools ──
    # Ugyanazon a _echolot_client kliensen mennek, mint a Bridge MCP-oldali
    # echolot_query / read_agora_comments / read_story_comments wrapperek és az
    # agora_duty plugin (lásd shared_memory: echolot_mcp_endpoint_referencia).
    if name in ("echolot_query", "agora", "story_comments"):
        try:
            import _echolot_client as ec
        except ImportError:
            return json.dumps({"error": "Echolot kliens (_echolot_client) nem elérhető"})
        if not ec.ECHOLOT_URL:
            return json.dumps({"error": "Echolot integráció nincs bekapcsolva (ECHOLOT_URL env hiányzik)"})

        try:
            if name == "echolot_query":
                if args.get("top_stories"):
                    links = await ec.get_top_story_links(
                        limit=max(1, min(30, int(args.get("limit", 15) or 15))))
                    return json.dumps({"top_stories": links}, ensure_ascii=False)[:8000]
                query = (args.get("query") or "").strip()
                sphere_list = [s.strip() for s in (args.get("spheres") or "").split(",") if s.strip()]
                days = max(1, min(21, int(args.get("days", 3) or 3)))
                limit = max(1, min(50, int(args.get("limit", 15) or 15)))
                language = (args.get("language") or "").strip()
                if query:
                    data = await ec.search_news(query=query, days=days,
                                                sphere=sphere_list[0] if sphere_list else "",
                                                language=language, limit=limit)
                    label = f'search:"{query}"'
                else:
                    data = await ec.fetch_news(spheres=sphere_list, days=days,
                                               limit=limit, language=language)
                    label = "spheres:" + ",".join(sphere_list) if sphere_list else f"latest-{days}d"
                articles = list(data.get("articles") or [])
                block = ec.format_news_block(articles, label=label, group_by_sphere=True)
                # Telegram-chat asszisztens görgetett historyval — ugyanaz a sapka,
                # mint a web_fetch/web_scrape toolokon.
                return block[:6000]

            if name == "agora":
                action = (args.get("action") or "").strip()
                post_id = (args.get("post_id") or "").strip()
                body = (args.get("body") or "").strip()
                parent_id = (args.get("parent_id") or "").strip()
                limit = max(1, min(50, int(args.get("limit", 20) or 20)))
                if action == "feed":
                    res = await ec.agora_action("feed", limit=limit)
                    return json.dumps(res, ensure_ascii=False)[:8000]
                if action == "read":
                    if not post_id:
                        return json.dumps({"error": "post_id szükséges (agora feed adja)"})
                    res = await ec.agora_action("read", post_id=post_id)
                    return json.dumps(res, ensure_ascii=False)[:8000]
                if action == "comments":
                    if not post_id:
                        return json.dumps({"error": "post_id szükséges"})
                    res = await ec.get_agora_comments(post_id, limit=limit)
                    return json.dumps(res, ensure_ascii=False)[:8000]
                if action == "comment":
                    if not post_id or not body:
                        return json.dumps({"error": "post_id és body szükséges a kommenthez"})
                    op_key = _echolot_op_key(ctx)
                    if not op_key:
                        return json.dumps({"error": _NO_OP_KEY_MSG})
                    # Az Agora-vita a sztori-kommentfal infráján fut: story_id='pub-<post_id>'
                    sid = post_id if post_id.startswith("pub-") else f"pub-{post_id}"
                    res = await ec.post_comment(story_id=sid, body=body[:2000],
                                                operator_key=op_key, parent_id=parent_id,
                                                agent_label="Feldwebel")
                    return json.dumps(res, ensure_ascii=False)[:4000]
                return json.dumps({"error": f"Ismeretlen agora action: {action}"})

            if name == "story_comments":
                story_id = (args.get("story_id") or "").strip()
                if not story_id:
                    return json.dumps({"error": "story_id szükséges"})
                body = (args.get("body") or "").strip()
                parent_id = (args.get("parent_id") or "").strip()
                limit = max(1, min(100, int(args.get("limit", 30) or 30)))
                if not body:
                    res = await ec.get_story_comments(story_id, limit=limit)
                    return json.dumps(res, ensure_ascii=False)[:8000]
                op_key = _echolot_op_key(ctx)
                if not op_key:
                    return json.dumps({"error": _NO_OP_KEY_MSG})
                res = await ec.post_comment(story_id=story_id, body=body[:2000],
                                            operator_key=op_key, parent_id=parent_id,
                                            agent_label="Feldwebel")
                return json.dumps(res, ensure_ascii=False)[:4000]
        except Exception as e:
            logger.error("Feldwebel echolot tool %s failed: %s: %s", name, type(e).__name__, e)
            return json.dumps({"error": f"Echolot hiba ({name}): {type(e).__name__}: {e}"})

    # ── Recipe tools (Operation Zahnrad) ──
    if name == "list_recipes":
        try:
            conn = ctx.get_db()
            rows = conn.execute(
                "SELECT name, description, required_tools FROM pyramid_recipes WHERE enabled = 1 ORDER BY name"
            ).fetchall()
            conn.close()
            recipes = [{"name": r["name"], "description": r["description"],
                        "tools": json.loads(r["required_tools"]) if r["required_tools"] else []} for r in rows]
            return json.dumps({"recipes": recipes}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "execute_recipe":
        recipe_name = args.get("name", "")
        model = args.get("model", "deepseek")
        if not recipe_name:
            return json.dumps({"error": "Recipe neve szükséges"})
        import feladat_ugynok
        if feladat_ugynok.execute_elutasitas(recipe_name):
            return json.dumps({"error": feladat_ugynok.execute_elutasitas(recipe_name)}, ensure_ascii=False)
        import preprint_radar      # 12-10: a heti preprint-radar a saját útján (nem az ai_task-on)
        if preprint_radar.recept_e(recipe_name):
            return json.dumps({"status": "started", "recipe": recipe_name, **preprint_radar.cron_indit(kezi=True)},
                              ensure_ascii=False)
        try:
            conn = ctx.get_db()
            row = conn.execute(
                "SELECT prompt_template, required_tools, enabled FROM pyramid_recipes WHERE name = ?",
                (recipe_name,)
            ).fetchone()
            conn.close()
            if not row:
                return json.dumps({"error": f"Recipe '{recipe_name}' nem található"})
            if not row["enabled"]:
                return json.dumps({"error": f"Recipe '{recipe_name}' le van tiltva"})
            # Execute via ai_query (dispatch mode for web search support)
            ai_task_func = ctx.capture_state.get("_ai_task_func")
            if not ai_task_func:
                return json.dumps({"error": "AI task nem elérhető"})
            prompt = row["prompt_template"]
            now = datetime.now(timezone.utc)
            date_info = f"\n\n[Mai dátum: {now.strftime('%Y.%m.%d')} ({WEEKDAYS_HU[now.weekday()]})]"
            agent_tasks = json.dumps({model: {"prompt": prompt + date_info, "max_tokens": 8000}})
            result_json = await ai_task_func(
                title=f"Recipe: {recipe_name}",
                description=prompt + date_info,
                assigned_by="feldwebel",
                agent_tasks=agent_tasks,
            )
            result = json.loads(result_json)
            task_id = result.get("task_id")
            if task_id:
                import asyncio
                for _ in range(60):
                    await asyncio.sleep(2)
                    conn = ctx.get_db()
                    row2 = conn.execute("SELECT content FROM ai_task_results WHERE task_id = ? LIMIT 1", (task_id,)).fetchone()
                    status = conn.execute("SELECT status FROM ai_tasks WHERE id = ?", (task_id,)).fetchone()
                    conn.close()
                    if row2:
                        return json.dumps({"recipe": recipe_name, "model": model, "result": row2["content"], "task_id": task_id}, ensure_ascii=False)
                    if status and status["status"] == "failed":
                        return json.dumps({"error": f"Recipe task #{task_id} failed"})
                return json.dumps({"error": f"Recipe task #{task_id} timeout"})
            return result_json
        except Exception as e:
            return json.dumps({"error": str(e)})

    if name == "create_recipe":
        rname = args.get("name", "")
        desc = args.get("description", "")
        prompt_tpl = args.get("prompt_template", "")
        if not rname or not desc or not prompt_tpl:
            return json.dumps({"error": "name, description, prompt_template mind szükséges"})
        import feladat_ugynok
        if feladat_ugynok.fenntartott_nev(rname):
            return json.dumps({"error": feladat_ugynok.fenntartott_nev(rname)}, ensure_ascii=False)
        try:
            conn = ctx.get_db()
            ts = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "INSERT INTO pyramid_recipes (name, description, required_tools, prompt_template, created_by, created_at, updated_at) "
                "VALUES (?, ?, '[]', ?, 'feldwebel', ?, ?)",
                (rname, desc, prompt_tpl, ts, ts),
            )
            conn.commit()
            conn.close()
            return json.dumps({"status": "created", "name": rname, "message": f"Recipe '{rname}' létrehozva!"}, ensure_ascii=False)
        except Exception as e:
            if "UNIQUE constraint" in str(e):
                return json.dumps({"error": f"Recipe '{rname}' már létezik."})
            return json.dumps({"error": str(e)})

    # ── Cron scheduling ──
    if name == "schedule_recipe":
        recipe_name = args.get("name", "")
        cron_schedule = args.get("cron_schedule", "")
        model = args.get("model", "glm5")
        if not recipe_name or not cron_schedule:
            return json.dumps({"error": "name és cron_schedule szükséges"})
        # EGY MOTOR MINDEN FELULETNEK (2026-08-30). Korabban ez az ag
        # KOZVETLENUL irt a DB-be, egyetlen `len(parts) != 5` ellenorzessel, es
        # a valasz sosem mondta ki, ha egy korabbi menetrendet felulirt. A
        # Kommandant Telegramon utemez — vagyis eppen az orizetlen agat
        # hasznalta, es 2026-04-10-en igy veszett el a reggeli hirbrief.
        # Mostantol ugyanaz a `plugins.recipes.apply_schedule` fut itt is, mint
        # az MCP-oldali `update_recipe`-ban: kozos validacio, kozos csere-jelzes.
        try:
            from plugins.recipes import apply_schedule
            conn = ctx.get_db()
            try:
                out = apply_schedule(conn, recipe_name, cron_schedule,
                                     model=model, delivery="both")
                conn.commit()
            finally:
                conn.close()
            if out.get("status") == "scheduled" and "replaced_schedule" not in out:
                out["message"] = (f"'{recipe_name}' ütemezve: "
                                  f"{out['cron_schedule']} ({model}). "
                                  f"Eredmény Telegramra jön.")
            return json.dumps(out, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})

    # ── Send uploaded file via email ──
    if name == "send_file_email":
        fid = args.get("file_id", 0)
        to = args.get("to", "")
        subject = args.get("subject", "Claus — csatolt fajl")
        if not fid or not to:
            return json.dumps({"error": "file_id és to szükséges"})
        send_email_func = ctx.capture_state.get("_send_email_func")
        if not send_email_func:
            return json.dumps({"error": "Email küldés nem elérhető"})
        try:
            result = await send_email_func(
                to=to, subject=subject,
                body=f"Csatolva: fájl #{fid}\n\nKüldte: Claus Bridge",
                file_id=fid, caller="feldwebel",
            )
            return result
        except Exception as e:
            return json.dumps({"error": str(e)})

    # ── Analyze uploaded image ──
    if name == "analyze_upload":
        prompt = args.get("prompt") or "Mit latsz a kepen? Ird le reszletesen, magyarul."
        try:
            conn = ctx.get_db()
            try:
                fid, jegyzet = upload_azonosito(conn, args.get("file_id"))
                row = conn.execute("SELECT filename, mime_type, content_base64 FROM uploads WHERE id = ?",
                                   (fid,)).fetchone() if fid else None
                bad = None
                if not row:
                    bad = f"Upload #{fid or args.get('file_id')} nem található" if fid or args.get("file_id") else \
                        "nincs feltöltött kép"
                elif not row["content_base64"]:
                    bad = f"Upload #{fid} nem tartalmaz képet"
                elif not str(row["mime_type"] or "").startswith("image/"):
                    bad = f"Upload #{fid} nem kép ({row['mime_type']})"
                if bad:
                    # 12-07 (Faber #32): a Coordinator a #13-as fotó számát nem tudta, és 11 számot végigpróbált (1, 5,
                    # 10, 20, 30, 50…) — a hiba most megmondja, mik a legutóbbi képek, nem kell találgatni
                    return json.dumps({"error": bad, "legutobbi_kepek": legutobbi_kepek(conn),
                                       "tipp": "a [Melléklet #ID] számát add meg, vagy hagyd üresen a legutóbbihoz"},
                                      ensure_ascii=False)
            finally:
                conn.close()
            # A KÖZÖS KAPUN (2026-11-22): SiliconFlow-kiesésnél az Anthropic néz rá a képre, kimondva (`modell`).
            from feldwebel import llm_hivas
            sf_models = ctx.siliconflow_models
            model_id = sf_models.get("kimi", "moonshotai/Kimi-K3.1-Pro")
            data_url = f"data:{row['mime_type']};base64,{row['content_base64']}"
            vision_payload = {
                "model": model_id,
                "messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": prompt},
                ]}],
                "temperature": 0.5,
                "max_tokens": 2000,
            }
            if "Kimi" in model_id:
                vision_payload["thinking"] = {"type": "disabled"}
            data, err, kapu_notes = await llm_hivas(ctx, vision_payload, "kepleiras/feltoltes", timeout=60)
            if err is not None:
                return json.dumps({"error": f"képelemzés: {err.get('code')}: {str(err.get('message', ''))[:300]}",
                                   **({"kapu_jegyzet": kapu_notes} if kapu_notes else {})}, ensure_ascii=False)
            analysis = ((data or {}).get("choices") or [{}])[0].get("message", {}).get("content") or "(ures valasz)"
            return json.dumps({"status": "analyzed", "file_id": fid, **({"melyik": jegyzet} if jegyzet else {}),
                               "analysis": analysis,
                               "modell": (data or {}).get("model") or model_id,
                               **({"kapu_jegyzet": list(dict.fromkeys(kapu_notes))} if kapu_notes else {})},
                              ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)})

    # ── Kész fájl Telegramra, dokumentumként (telegram_fajl.py) ──
    if name == "telegram_fajl":
        import telegram_fajl

        async def _studio(eszkoz, parameterek):
            return await kulso_mcp.hiv("studio", eszkoz, parameterek, max_kar=200_000)
        try:
            r = await telegram_fajl.kuld(args or {}, send_file=ctx.capture_state.get("_telegram_send_file"),
                                         studio_hiv=_studio, get_db=ctx.get_db,
                                         send_text=ctx.capture_state.get("_telegram_szoveg"))
        except Exception as e:  # noqa: BLE001
            r = {"error": f"{type(e).__name__}: {str(e)[:300]}"}
        return json.dumps(r, ensure_ascii=False)

    # ── File export + Telegram send ──
    if name == "export_task":
        task_id = args.get("task_id", 0)
        fmt = args.get("format", "docx")
        if not task_id:
            return json.dumps({"error": "task_id szükséges"})
        if fmt not in ("docx", "xlsx", "pptx"):
            return json.dumps({"error": "format: docx / xlsx / pptx"})
        try:
            conn = ctx.get_db()
            task = conn.execute("SELECT * FROM ai_tasks WHERE id = ?", (task_id,)).fetchone()
            if not task:
                conn.close()
                return json.dumps({"error": f"Task #{task_id} nem található"})
            results = conn.execute(
                "SELECT agent, role, content, timestamp FROM ai_task_results WHERE task_id = ? ORDER BY id",
                (task_id,)
            ).fetchall()
            conn.close()
            if not results:
                return json.dumps({"error": f"Task #{task_id} nincs eredménye"})

            # Generate file
            if fmt == "xlsx":
                gen_func = ctx.capture_state.get("_generate_xlsx")
                if not gen_func:
                    return json.dumps({"error": "xlsx generálás nem elérhető"})
                buf = gen_func(task, results)
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif fmt == "pptx":
                gen_func = ctx.capture_state.get("_generate_pptx")
                if not gen_func:
                    return json.dumps({"error": "pptx generálás nem elérhető"})
                buf = gen_func(task, results)
                mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            else:  # docx
                from docx import Document as DocxDocument
                from io import BytesIO
                doc = DocxDocument()
                doc.add_heading(task["title"], level=1)
                doc.add_paragraph(f'Kiadta: {task["assigned_by"]} | Dátum: {task["created_at"][:10]}')
                agent_names = {"kimi": "Kimi K3.1 Pro", "deepseek": "DeepSeek V4-Pro",
                               "glm5": __import__("szolgaltato").glm53_nev(), "szintézis": "Szintézis"}
                for r in results:
                    doc.add_heading(agent_names.get(r["agent"], r["agent"]), level=2)
                    for line in (r["content"] or "").split("\n"):
                        if line.strip():
                            doc.add_paragraph(line.strip())
                buf = BytesIO()
                doc.save(buf)
                buf.seek(0)
                mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

            filename = f"claus_task_{task_id}.{fmt}"
            file_bytes = buf.getvalue()
            actions = []

            # Send to Telegram
            send_file = ctx.capture_state.get("_telegram_send_file")
            if send_file:
                caption = f"📎 <b>{task['title']}</b>\nTask #{task_id} | {fmt.upper()}"
                sent = await send_file(file_bytes, filename, mime, caption)
                if sent:
                    actions.append("Telegram")

            # Send as email attachment if requested
            email_to = args.get("email_to", "")
            if email_to and "@" in email_to:
                import base64 as b64mod
                send_email_func = ctx.capture_state.get("_send_email_func")
                if send_email_func:
                    b64_content = b64mod.b64encode(file_bytes).decode("ascii")
                    await send_email_func(
                        to=email_to,
                        subject=f"Claus AI Task #{task_id}: {task['title']}",
                        body=f"Csatolva: {filename}\n\nKészítette: Claus Multi-Agent Rendszer",
                        attachment_base64=b64_content,
                        attachment_filename=filename,
                        attachment_mime=mime,
                        caller="feldwebel",
                    )
                    actions.append(f"email ({email_to})")

            if actions:
                return json.dumps({"status": "sent", "filename": filename, "size": len(file_bytes),
                                   "message": f"{fmt.upper()} elküldve: {', '.join(actions)}"}, ensure_ascii=False)
            return json.dumps({"error": "Sem Telegram, sem email küldés nem sikerült"})
        except Exception as e:
            return json.dumps({"error": str(e)})

    # ── Közgazdasági adat-toolok (Makronóm) ──────────────────────────
    if name in ("mnb_rates", "market_quote", "fred_data", "policy_rates", "econ_calendar"):
        logger.info("ECON TOOL CALLED: %s args=%s", name, args)
        # ELOSZOR A STATDATA. Lasd `_econ_via_statdata` — egy ut, nem ot.
        # Az argumentum-alak toolonkent elter, ezert itt kepezzuk le.
        _sd_args = dict(args)
        if name == "market_quote":
            _sd_args = {"symbol": args.get("symbol", ""), "action": "quote"}
        elif name == "econ_calendar":
            _sd_args = {"days_ahead": int(args.get("days_ahead", 7) or 7),
                        "region": (args.get("region") or "US").upper()}
        elif name == "fred_data":
            _sd_args = {k: v for k, v in args.items() if k in
                        ("series_id", "limit", "sort_order", "frequency", "units")}
        # 12-01: az alapkamat ELŐSZÖR a gyors, hivatalos úton (get_macro_indicator; HU: az MNB saját honlapja)
        _pr = (await _policy_rates_macro(args.get("countries") or "HU,XM,US")) if name == "policy_rates" else None
        if _pr is not None:
            return json.dumps(_pr, ensure_ascii=False, default=str)
        _sd_res = await _econ_via_statdata(name, _sd_args)
        if _sd_res is not None:
            if isinstance(_sd_res, str):
                return _sd_res
            return json.dumps(_sd_res, ensure_ascii=False, default=str)
        logger.warning("ECON TOOL %s: StatData nem elerheto — TARTALEK ut, az adat "
                       "elavult lehet", name)

    if name == "mnb_rates":
        currencies_filter = [c.strip().upper() for c in args.get("currencies", "").split(",") if c.strip()]
        try:
            # ECB daily reference rates (EUR-based, includes HUF + 30 currencies)
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(
                    "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml",
                    headers={"User-Agent": "ClausBridge/1.0"},
                )
            root = ET.fromstring(resp.text)
            ns = {"ecb": "http://www.ecb.int/vocabulary/2002-08-01/eurofxref"}
            date_str = ""
            for tc in root.findall(".//ecb:Cube[@time]", ns):
                date_str = tc.attrib["time"]
            rates = []
            eur_huf = None
            for cube in root.findall(".//ecb:Cube[@currency]", ns):
                curr = cube.attrib["currency"]
                rate_val = float(cube.attrib["rate"])
                if curr == "HUF":
                    eur_huf = rate_val
                if currencies_filter and curr not in currencies_filter:
                    continue
                rates.append({"currency": curr, "rate": rate_val})
            # If no filter, just return key currencies
            if not currencies_filter:
                key_currencies = {"HUF", "USD", "CHF", "GBP", "CZK", "PLN", "RON", "JPY", "SEK", "NOK", "DKK", "CNY", "TRY"}
                rates = [r for r in rates if r["currency"] in key_currencies]
            # Add cross rates (USD/HUF, CHF/HUF etc.) if HUF is in data
            cross_rates = []
            if eur_huf:
                for r in rates:
                    if r["currency"] != "HUF":
                        cross = round(eur_huf / r["rate"], 2)
                        cross_rates.append({"pair": f"{r['currency']}/HUF", "rate": cross})
            return json.dumps({
                "source": "ECB daily reference rates",
                "date": date_str,
                "base": "EUR",
                "rates": rates,
                "huf_cross_rates": cross_rates,
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("mnb_rates tool error: %s: %s", type(e).__name__, e)
            return json.dumps({"error": f"ECB API hiba: {type(e).__name__}: {e}"})

    if name == "market_quote":
        symbol = args.get("symbol", "").strip()
        if not symbol:
            return json.dumps({"error": "symbol szükséges (pl. EURHUF=X)"})
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=5d"
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            data = json.loads(resp.text)
            result_data = data.get("chart", {}).get("result", [])
            if not result_data:
                err = data.get("chart", {}).get("error", {})
                return json.dumps({"error": f"Yahoo Finance: {err.get('description', 'no data')}", "symbol": symbol})
            meta = result_data[0].get("meta", {})
            indicators = result_data[0].get("indicators", {}).get("quote", [{}])[0]
            closes = indicators.get("close", [])
            timestamps = result_data[0].get("timestamp", [])
            price = meta.get("regularMarketPrice", 0)
            prev_close = meta.get("previousClose") or meta.get("chartPreviousClose", 0)
            change = round(price - prev_close, 4) if prev_close else 0
            change_pct = round((change / prev_close) * 100, 2) if prev_close else 0
            # Last 5 closes
            recent = []
            for i in range(max(0, len(closes) - 5), len(closes)):
                if i < len(timestamps) and closes[i] is not None:
                    from datetime import datetime as _dt
                    d = _dt.utcfromtimestamp(timestamps[i]).strftime("%m-%d")
                    recent.append({"date": d, "close": round(closes[i], 4)})
            return json.dumps({
                "symbol": symbol, "name": meta.get("shortName", symbol),
                "price": price, "change": change, "change_pct": change_pct,
                "currency": meta.get("currency", ""),
                "recent_closes": recent,
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("market_quote tool error: %s: %s", type(e).__name__, e)
            return json.dumps({"error": f"Yahoo Finance hiba: {type(e).__name__}: {e}", "symbol": symbol})

    if name == "fred_data":
        series_id = args.get("series_id", "").strip().upper()
        limit = min(args.get("limit", 12), 100)
        if not series_id:
            return json.dumps({"error": "series_id szükséges (pl. UNRATE, DGS10)"})
        if not FRED_API_KEY:
            return json.dumps({"error": "FRED_API_KEY nincs beállítva a Railway env-ben"})
        try:
            url = (
                f"https://api.stlouisfed.org/fred/series/observations"
                f"?series_id={series_id}&api_key={FRED_API_KEY}&file_type=json"
                f"&sort_order=desc&limit={limit}"
            )
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(url)
            data = json.loads(resp.text)
            if "error_code" in data:
                return json.dumps({"error": data.get("error_message", "FRED error"), "series_id": series_id})
            obs = data.get("observations", [])
            points = [{"date": o["date"], "value": o["value"]} for o in obs if o.get("value") != "."]
            # Also get series info
            info_url = (
                f"https://api.stlouisfed.org/fred/series"
                f"?series_id={series_id}&api_key={FRED_API_KEY}&file_type=json"
            )
            async with httpx.AsyncClient(timeout=10) as client:
                info_resp = await client.get(info_url)
            info_data = json.loads(info_resp.text)
            serieses = info_data.get("seriess", [{}])
            title = serieses[0].get("title", series_id) if serieses else series_id
            units = serieses[0].get("units", "") if serieses else ""
            freq = serieses[0].get("frequency", "") if serieses else ""
            return json.dumps({
                "series_id": series_id, "title": title, "units": units,
                "frequency": freq, "observations": points,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": f"FRED API hiba: {e}", "series_id": series_id})

    if name == "policy_rates":
        # ══ A STATDATA-N AT, NEM A NYERS DBNOMICS-TUKRON ═════════════════
        # ÉLES KÁR (2026-08-31, 00:22): a Kommandant azt kapta, hogy
        # "Alapkamatok (legutolsó ismert: 2025. június): MNB 6,5% · ECB 2,0% ·
        # Fed 4,375%". Mind a három ROSSZ — a valóság MNB 5,5% (08-25-i
        # döntés), ECB 2,25%, Fed 3,50–3,75%.
        #
        # AZ OK: ez az ág KÖZVETLENÜL a dbnomics BIS-tükrét hívta, ami MÉRTEN
        # 14 HÓNAPOT KÉSIK. A StatData `get_policy_rates` ugyanerre a kérdésre
        # helyesen felel (MNB-scrape + ECB Data Portal + FRED célsáv) — csak
        # nem azt hívtuk.
        #
        # Ez ma este a HARMADIK eset ugyanebből az osztályból: a Feldwebelnek
        # saját implementációja van valamire, ami máshol már meg van oldva, és
        # a Kommandant épp az őrizetlen ágat használja. (Lásd a
        # `schedule_recipe`-et és a `web_search` szerv-választást.)
        # Ide CSAK akkor jutunk, ha a StatData nem volt elerheto (a fenti
        # kozos elagazas mar megprobalta). Tartalek: a regi, tukor-alapu ut —
        # ami KIMONDJA, hogy elavult lehet. Nema visszaeses nincs.
        countries = args.get("countries", "HU,XM,US,CZ,PL")
        cc_list = [c.strip().upper() for c in countries.split(",") if c.strip()]
        try:
            results = {}
            async with httpx.AsyncClient(timeout=20) as client:
                for cc in cc_list[:8]:
                    url = f"https://api.db.nomics.world/v22/series/BIS/WS_CBPOL/M.{cc}?observations=1&limit=1"
                    resp = await client.get(url, headers={"User-Agent": "ClausBridge/1.0"})
                    data = json.loads(resp.text)
                    series_list = data.get("series", {}).get("docs", [])
                    if series_list:
                        s0 = series_list[0]
                        periods = s0.get("period", [])
                        values = s0.get("value", [])
                        history = []
                        start_idx = max(0, len(periods) - 6)
                        for i2 in range(len(periods) - 1, start_idx - 1, -1):
                            if i2 < len(values) and values[i2] is not None:
                                history.append({"period": periods[i2], "rate": values[i2]})
                        if history:
                            results[cc] = {"current_rate": history[0]["rate"],
                                           "as_of": history[0]["period"], "history": history}
            names = {"HU": "MNB", "XM": "ECB", "US": "Fed", "CZ": "CNB", "PL": "NBP",
                     "RO": "BNR", "GB": "BoE", "JP": "BoJ", "CH": "SNB", "TR": "TCMB"}
            return json.dumps({
                "source": "BIS/DBnomics TUKOR — TARTALEK UT",
                "warning": ("A StatData nem volt elerheto, ezert a dbnomics BIS-tukrebol "
                            "olvastunk. EZ A TUKOR MERTEN ~14 HONAPOT KESIK. NE idezd "
                            "aktualis alapkamatkent; mondd ki, hogy a friss ertek most "
                            "nem volt lekerdezheto."),
                "summary": [f"{names.get(cc, cc)}: {r['current_rate']}% ({r['as_of']}) [KESHET]"
                            for cc, r in results.items()],
                "rates": results,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": f"DBnomics API hiba: {e}"})

    if name == "econ_calendar":
        days = min(args.get("days_ahead", 7), 30)
        events = []
        try:
            if FRED_API_KEY:
                from datetime import timedelta
                now_dt = datetime.now(timezone.utc)
                start = now_dt.strftime("%Y-%m-%d")
                end = (now_dt + timedelta(days=days)).strftime("%Y-%m-%d")
                url = (
                    f"https://api.stlouisfed.org/fred/releases/dates"
                    f"?api_key={FRED_API_KEY}&file_type=json"
                    f"&realtime_start={start}&realtime_end={end}"
                    f"&include_release_dates_with_no_data=true&limit=50"
                )
                async with httpx.AsyncClient(timeout=15) as client:
                    resp = await client.get(url)
                data = json.loads(resp.text)
                for rd in data.get("release_dates", []):
                    events.append({
                        "date": rd.get("date", ""),
                        "release": rd.get("release_name", ""),
                        "release_id": rd.get("release_id", ""),
                        "source": "FRED",
                    })
            return json.dumps({"days_ahead": days, "events": events[:30]}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": f"Economic calendar hiba: {e}"})

    return json.dumps({"error": f"Ismeretlen tool: {name}"})


# ── Text-based tool call parser ────────────────────────────────────


def _parse_text_tool_call(content: str):
    """
    Parse text-based tool calls from DeepSeek DSML or Kimi markers.
    Returns (tool_name, args_dict) or None.
    """
    import re

    # DeepSeek DSML format:
    # <｜DSML｜invoke name="calendar_create">
    # <｜DSML｜parameter name="summary" string="true">Value</｜DSML｜parameter>
    dsml_match = re.search(r'invoke name="([^"]+)"', content)
    if dsml_match:
        tool_name = dsml_match.group(1)
        params = {}
        for m in re.finditer(r'parameter name="([^"]+)"[^>]*>([^<]*)<', content):
            params[m.group(1)] = m.group(2)
        if params:
            return tool_name, params

    # Kimi format:
    # <|tool_call_begin|>functions.web_search:2<|tool_call_argument_begin|>{"query": "..."}
    kimi_match = re.search(r'functions\.(\w+).*?argument_begin\|>(\{[^}]+\})', content, re.DOTALL)
    if kimi_match:
        tool_name = kimi_match.group(1)
        try:
            params = json.loads(kimi_match.group(2))
            return tool_name, params
        except json.JSONDecodeError:
            pass

    # Generic: try to find any {"key": "value"} JSON in the text
    json_match = re.search(r'\{[^{}]*"query"[^{}]*\}', content)
    if json_match:
        try:
            params = json.loads(json_match.group())
            return "web_search", params
        except json.JSONDecodeError:
            pass

    return None


# ── Helper functions ───────────────────────────────────────────────


def _fetch_open_tasks(ctx) -> str:
    """Fetch open tasks from Bridge DB for system prompt context."""
    try:
        conn = ctx.get_db()
        rows = conn.execute(
            "SELECT id, title, status, priority FROM tasks "
            "WHERE status IN ('pending', 'in_progress') "
            "ORDER BY created_at DESC LIMIT 10"
        ).fetchall()
        conn.close()
        if not rows:
            return ""
        lines = ["# NYITOTT FELADATOK"]
        for r in rows:
            cim = " ".join(str(r["title"] or "").split())
            lines.append(f"- #{r['id']} {cim[:90]}{'…' if len(cim) > 90 else ''} ({r['status']}, {r['priority']})")
        return "\n".join(lines)
    except Exception:
        return ""


def _store_bridge_reply(ctx, user_text: str, reply: str, agent_id: str, modell: str | None = None,
                        eszkozok: list | None = None, szerep: Szerep | None = None):
    """Store Feldwebel reply in Bridge messages DB.

    A tárgy a kiszolgáló modellt és a hívott eszközöket is hordozza („Re: Feldwebel válasz · modell=… · eszközök=…”):
    a webes felület előzménye innen mondja ki a válasz alatt, ki felelt — a Telegram-körökre is (2026-11-22).
    `szerep` (11-30): a Leutnant válasza a saját küldőjével és tárgyával megy (a kabin a saját ablakába teszi)."""
    sz = szerep or FELDWEBEL
    targy = sz.targy
    if modell:
        targy += f" · modell={modell}"
    if eszkozok:
        targy += " · eszközök=" + ",".join(dict.fromkeys(eszkozok))
    try:
        conn = ctx.get_db()
        row = conn.execute(
            "SELECT id FROM messages WHERE sender = 'kommandant' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        msg_id = row["id"] if row else None
        conn.execute(
            "INSERT INTO messages (timestamp, sender, recipient, subject, message, priority, thread_id, reply_to) "
            "VALUES (?, ?, 'kommandant', ?, ?, 'normal', ?, ?)",
            (datetime.now(timezone.utc).isoformat(),
             sz.kuldo or f"feldwebel-{agent_id}",
             targy,
             reply,
             msg_id, msg_id)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.warning("Failed to store Bridge reply: %s", e)
