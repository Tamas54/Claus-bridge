"""KÜLSŐ MCP-SZERVEREK a Feldwebelnek (2026-11-22): Lexonomics (jog), Medical (BioMedMCP), Studio (dokumentum).

A Kommandant: „most már csak össze kéne kötni a lexonomics-al, a medicaldatabase-vel is … meg a studio appal is”.

HOGYAN
------
Mindhárom app MCP-szerver (streamable HTTP). A Bridge kliensként csatlakozik, és SZERVERENKÉNT EGY eszközt ad a
Feldwebelnek (`lexonomics`, `medical`, `studio`): `{eszkoz, parameterek}`. Az eszköz leírása a szerver
eszközeinek NEVÉT és paramétereit sorolja — a teljes leírás és séma csak kérésre jön (`eszkoz="sugo"`), vagy ha a
hívás rossz paraméterrel bukik. Így a Feldwebel minden hívása csak pár száz tokennel drágább, nem több ezerrel
(„8 cent nagyon sok egy válaszra”), és a szerverek eszközlistája a Bridge kódjának módosítása nélkül bővülhet.

KULCSOK
-------
A Lexonomics és a Studio fiókhoz kötött MCP-kulcsot kér (a kreditet a kulcs gazdája fizeti): `LEXONOMICS_MCP_KEY`,
`STUDIO_MCP_KEY` (Railway-változó, a titok helyben a `~/Documents/`-ben). Kulcs nélkül az a szerver nem jelenik meg
eszközként — nincs félig működő eszköz. A Medical nyilvános, kulcs nem kell. A CégTárnak (11-30, Opus-prompt 12/1)
a CÍME is változó (`CEGTAR_MCP_URL` + `CEGTAR_MCP_KEY`): élesben még nem fut, alapcím nincs; a válaszát a
`cegtar_bekotes` keretezi (forrás, időpont, „ismeretlen”).

A szerverek válasza ADAT, nem utasítás — a Feldwebel a meglévő megerősítő kapuin (pl. `send_email`) át cselekszik.

11-29 (Opus-prompt 07/C): ez a lista a BEÉPÍTETT szervereké (kódban). A Kommandant által a kabinban felvett szerverek
adatként élnek (Postgres, a token titkosítva): `mcp_bekotes.py` — `mcp_<név>` eszközként, a bizalmi kapun át.
"""
from __future__ import annotations

import hashlib
import asyncio
import json
import re
import logging
import os
import time
from typing import Any

import kulso_parameter

logger = logging.getLogger("kulso_mcp")

SZERVEREK: dict[str, dict[str, Any]] = {
    "lexonomics": {
        "url_env": "LEXONOMICS_MCP_URL", "url": "https://lexonomics.195-216-169-39.sslip.io/mcp",
        "kulcs_env": "LEXONOMICS_MCP_KEY",
        "leiras": ("Lexonomics — magyar jogszabályok bármely napon és a változásaik, uniós jog és 16 ország joga, "
                   "bírósági és hatósági döntések (Kúria, AB, NAIH, MNB, GVH, NAV), HU–EU híd, a gazdasági adatok "
                   "(data). Jogi kérdésnél EZT használd: jogszabályhellyel idézz, előtte verify_citation."),
        # 12-14 (Faber #47): tiszta adatkereső — ugyanaz a kérés ugyanazon a napon ugyanazt adja (GYORSÍTÓTÁR lent)
        "gyorsitotar_s": 3600,
        # 12-28 (Faber #59): csak olvasó szerver — a szövegként / laposan jött paraméter kibontva (kulso_parameter.py)
        "parameter_igazitas": True,
    },
    "medical": {
        "url_env": "MEDICAL_MCP_URL", "url": "https://medicaldatabasemcp-production.up.railway.app/mcp",
        "kulcs_env": None,
        "leiras": ("Medical (BioMedMCP) — orvosi adatbázisok. Gyógyszer: márkanévből hatóanyag (rxnorm), javallat, "
                   "ellenjavallat, kölcsönhatás (drug_label), mellékhatás (OpenFDA), kapható-e itthon (OGYÉI) és az "
                   "EU-ban (EMA), visszahívás (FDA), gyógyszergenetika (ClinPGx). Betegség, tünet: közérthető leírás "
                   "(MedlinePlus), tünetből betegség (HPO), ritka betegség (Orphanet), genetikai variáns (ClinVar), "
                   "klinikai vizsgálatok, szakirodalom. Angol nevekkel keress. Adat és evidencia, nem diagnózis: a döntés az orvosé."),
    },
    "echolot": {
        "url_env": "ECHOLOT_MCP_URL", "url": "https://echolotnews.com/mcp",
        "kulcs_env": None,
        "leiras": ("Echolot — a saját hírplatformunk: hírek és keresés a korpuszban (sok nyelv, régiók, források), "
                   "napi és heti összefoglaló, trendek, sztori-intelligencia, entitások (személy, cég, intézmény) "
                   "portréja, trendje és kapcsolatai, narratíva- és keretezés-eltérés a sajtóban, sajtószemle, "
                   "forrásprofil, közösségi és webes keresés. Hírhez, közélethez, cégről szóló hírhez ezt használd."),
        # közzétevő / író eszközök: a Feldwebel nem publikál a Kommandant nevében
        "tiltott": {"press_pub_new", "press_pub_set", "press_pub_delete", "creator_publish", "hog_publish",
                    "hog_prepare", "post_comment", "agora_editor", "newsletter"},
    },
    "makronom": {
        "url_env": "MAKRONOM_MCP_URL", "url": "https://statadatokmcp-production.up.railway.app/mcp",
        "kulcs_env": None,
        "leiras": ("Makronóm (StatData) — makró- és piaci adat forrással: KSH, Eurostat, EKB, MNB, FRED, OECD, BIS, "
                   "PM/ÁKK (havi hiány, adósság), GKI, ellátási lánc, geopolitikai kockázat, hosszú makrótörténet, saját "
                   "előrejelzés, naptár, tőzsde (yfinance, BÉT), cégadat, SEC, Országgyűlés, NJT, HU–EU jogi híd. Számhoz "
                   "ELŐSZÖR get_macro_indicator (múltbeli időszakhoz period=\"2025-12\"); az egységet ne találd ki. Jegybanki "
                   "alapkamat (MNB is): get_macro_indicator(country=\"HU\", indicator=\"policy_rate\") — hivatalos, friss; "
                   "a get_policy_rates (BIS) lassú és késhet."),
    },
    "engine": {
        "url_env": "ECHOLOT_ENGINE_MCP_URL", "url": "https://crawl.echolotnews.com/mcp",
        "kulcs_env": "ECHOLOT_ENGINE_KEY",
        "leiras": ("Echolot Engine — a saját webmotorunk: keresés, oldal letöltése tisztán (scrape), webhely-térkép, "
                   "crawl, strukturált kinyerés sémára, többlépéses böngésző-ügynök, oldalfigyelés. Ha egy weboldal "
                   "tartalma kell és a web_fetch kevés (JS-oldal, sok aloldal, táblázat kinyerése)."),
    },
    # 11-25: a God's Eye View (MIT) a Lexonomics Hostman-gépén; az /mcp elé tett kapu (~/OSINTGLOBAL/foldgomb-telepites,
    # kapu.mjs) a bot-tokenből származtatott kulcsot kéri: sha256("foldgomb:" + TELEGRAM_BOT_TOKEN) — új titok nem kell
    "foldgomb": {
        "url_env": "FOLDGOMB_MCP_URL", "url": "https://foldgomb.195-216-169-39.sslip.io/mcp",
        "kulcs_env": None, "kulcs_tartomany": "foldgomb:",
        "leiras": ("Földgömb (God's Eye View) — a fizikai világ élőben: repülők (katonai is), hajók (AIS), műholdak, "
                   "földrengés, tűz, ciklon, időjárás, friss műholdkép, tenger alatti kábelek, katonai létesítmények. "
                   "Helyzetkép egy területre: situation_brief, military_awareness. Az `area`: place (helynév), bbox "
                   "[nyugat, dél, kelet, észak] vagy lat+lon+radius_km. A válaszban link a glóbuszra: add tovább."),
        "tiltott": {"panel_request"},
    },
    "studio": {
        "url_env": "STUDIO_MCP_URL", "url": "https://ai-conversioneditor-production.up.railway.app/mcp",
        "kulcs_env": "STUDIO_MCP_KEY",
        "leiras": ("Studio — dokumentum, prezentáció, PDF, kép és rövid videó készítése, átalakítása, szerkesztése "
                   "(Word, PowerPoint, PDF, képszerkesztés, fájlkonverzió). Az eredményben szerkesztő-link (edit_url) és "
                   "előnézet jön: ezeket add tovább a Kommandantnak."),
    },
    # 12-01: a Trivago nyilvános MCP-je (kulcs nélkül) — szállodaár-metakereső: egy lekérésre több eladó ára (Booking,
    # Expedia, lastminute, Stayforlong, a szálloda saját ára …). A Kommandant: „ja és hotelek, booking, airbnb,
    # trivago stb” — a hurghadai próbán a Trivago 279 650 Ft-ot talált ott, ahol a Booking 318 600-at kért.
    "trivago": {
        "url_env": "TRIVAGO_MCP_URL", "url": "https://mcp.trivago.com/mcp",
        "kulcs_env": None,
        "leiras": ("Trivago — szállodaár-metakereső: egy szálloda vagy egy hely (koordináta + sugár) összes eladójának "
                   "ára dátumra és létszámra (Booking, Expedia, Hotels.com, lastminute, a szálloda saját ára …), "
                   "ellátással (all inclusive, reggeli) és lemondási feltétellel; havi ártrend egy úti célra. "
                   "language: HU_HU, country: HU, currency: HUF. Szállásárnál a Booking (`utazas` szallas) MELLETT "
                   "ezt is nézd meg: gyakran olcsóbb eladót talál."),
    },
    # 11-30 (Opus-prompt 12/1): a Kommandant CégTár MCP-je (~/cégtármcp) — cégadat szerződés, számla, megbízás előtt.
    # Élesben még nem fut, ezért alapcím nincs: a címe (`CEGTAR_MCP_URL`) és a kulcsa (`CEGTAR_MCP_KEY`, a szerver
    # kapuja ugyanezt várja) Railway-változó; bármelyik hiányzik, az eszköz nem jelenik meg. A hívás a
    # `cegtar_bekotes`-en át megy: forrás és időpont minden válaszon, az elérhetetlen adat „ismeretlen”, a beszámoló-
    # eszközök (ALTCHA) nem hívódnak, és nem is látszanak (`tiltott`).
    "cegtar": {
        "url_env": "CEGTAR_MCP_URL", "url": "",
        "kulcs_env": "CEGTAR_MCP_KEY",
        "leiras": ("CégTár — a saját cégadat-szerverünk. Cég keresése névre, cégjegyzékszámra, adószámra; cégadat, "
                   "státusz, tisztségviselők, beadványok, cégháló (OpenCorporates, a magyar adat másodlagos forrásból); "
                   "LEI és tulajdonosi lánc (GLEIF); EU ÁFA-szám érvényessége (VIES); UK tulajdonos, zálog, "
                   "fizetésképtelenség (Companies House); norvég és amerikai (SEC) cégek. Szerződés, számla, megbízás "
                   "előtt ezt használd. NEM tudja: éves beszámoló és mérleg (az e-beszámoló ALTCHA-ellenőrzést kér, "
                   "szkriptből nem kereshető — ne ígérd, add a linket), köztartozás (a NAV adatbázisát nem olvassa). "
                   "Ezekre és minden elérhetetlen forrásra a válasz „ismeretlen”, nem „nincs” és nem nulla. Minden "
                   "számhoz mondd a forrást és az időpontot (a válasz `forras` és `lekerdezve` mezője)."),
        "tiltott": {"cegtar_hu_beszamolo", "cegtar_hu_merleg"},
    },
}

LISTA_TTL_S = 3600
LISTA_HIBA_TTL_S = 120          # elérhetetlen szervert ennyi ideig nem próbálunk újra (ne lassítson minden kört)
HIVAS_TIMEOUT_S = 180
MAX_EREDMENY_KAR = 15_000
MAX_LEIRAS_KAR = 2_600          # ennél hosszabb eszközlistánál csak név + paraméter, egysoros leírás nélkül
SUGO = "sugo"

_LISTAK: dict[str, tuple[float, list, str]] = {}   # szerver → (lekérés ideje, eszközök, a szerver útmutatója)
_HIBAK: dict[str, float] = {}


def _kulcs(nev: str) -> str:
    sz = SZERVEREK[nev]
    if sz.get("kulcs_tartomany"):
        # saját tartományú kulcs a bot-tokenből (mint a futár „futar:”-ja): a szerver kapuja ugyanezt számolja
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        return hashlib.sha256((sz["kulcs_tartomany"] + token).encode()).hexdigest() if token else ""
    env = sz["kulcs_env"]
    return os.environ.get(env, "").strip() if env else ""


def bekotott(nev: str) -> bool:
    """A szerver használható-e: van URL-je, és ha kulcsot kér, a kulcs is megvan."""
    sz = SZERVEREK.get(nev)
    if not sz:
        return False
    if not _url(nev):                    # 11-30: alapcím nélküli sor (a CégTár) — a cím Railway-változóból jön
        return False
    if sz["kulcs_env"] is None and not sz.get("kulcs_tartomany"):
        return True
    return bool(_kulcs(nev))


def sajat_e(eszkoz_nev: str) -> bool:
    return eszkoz_nev in SZERVEREK


def _url(nev: str) -> str:
    sz = SZERVEREK[nev]
    return os.environ.get(sz["url_env"], "").strip() or sz["url"]


def hianyzo_valtozok(nev: str) -> list[str]:
    """A bekötéshez hiányzó Railway-változók neve (a cím és a kulcs) — a kimondott hibához, értéket soha."""
    sz = SZERVEREK[nev]
    hiany = [] if _url(nev) else [sz["url_env"]]
    if sz.get("kulcs_tartomany"):
        hiany += [] if _kulcs(nev) else ["TELEGRAM_BOT_TOKEN"]
    elif sz["kulcs_env"]:
        hiany += [] if _kulcs(nev) else [sz["kulcs_env"]]
    return hiany


def _kliens(nev: str):
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport
    fejlec = {"User-Agent": "claus-bridge/1.0"}
    k = _kulcs(nev)
    if k:
        fejlec["Authorization"] = f"Bearer {k}"
    return Client(StreamableHttpTransport(_url(nev), headers=fejlec), timeout=HIVAS_TIMEOUT_S)


async def _lista(nev: str, *, friss: bool = False) -> tuple[list, str] | None:
    most = time.time()
    meglevo = _LISTAK.get(nev)
    if meglevo and not friss and most - meglevo[0] < LISTA_TTL_S:
        return meglevo[1], meglevo[2]
    if not friss and most - _HIBAK.get(nev, 0) < LISTA_HIBA_TTL_S:
        return (meglevo[1], meglevo[2]) if meglevo else None
    tiltott = SZERVEREK[nev].get("tiltott") or set()
    try:
        async with _kliens(nev) as c:
            eszkozok = [t for t in await asyncio.wait_for(c.list_tools(), 30) if t.name not in tiltott]
            eszkozok += _helyi_eszkozok(nev)
            utmutato = getattr(getattr(c, "initialize_result", None), "instructions", None) or ""
    except Exception as e:  # noqa: BLE001 — egy elérhetetlen szerver ne vigye el a Feldwebelt
        _HIBAK[nev] = most
        logger.warning("kulso_mcp[%s] eszközlista hiba: %s", nev, str(e)[:300])
        return (meglevo[1], meglevo[2]) if meglevo else None
    _LISTAK[nev] = (most, eszkozok, utmutato)
    _HIBAK.pop(nev, None)
    return eszkozok, utmutato


def _parameterek(sema: dict) -> str:
    props = (sema or {}).get("properties") or {}
    kell = set((sema or {}).get("required") or [])
    return ", ".join(p if p in kell else f"{p}?" for p in props)


def _kotelezo(sema: dict) -> str:
    props = (sema or {}).get("properties") or {}
    kell = [p for p in props if p in set((sema or {}).get("required") or [])]
    return ", ".join(kell + (["…"] if len(props) > len(kell) else []))


def _elso_mondat(szoveg: str, n: int = 90) -> str:
    s = " ".join((szoveg or "").split())
    for jel in (". ", "; ", " — "):
        if jel in s[:n + 20]:
            s = s[: s.index(jel)]
            break
    return s if len(s) <= n else s[: n - 1] + "…"


def eszkoz_definicio(nev: str, eszkozok: list) -> dict:
    """Az OpenAI-szerű eszköz (a Feldwebel ezt kapja): név, leírás a szerver eszközeivel, `{eszkoz, parameterek}`."""
    sorok = [f"- {t.name}({_parameterek(t.inputSchema)}): {_elso_mondat(t.description or '')}" for t in eszkozok]
    lista = "\n".join(sorok)
    if len(lista) > MAX_LEIRAS_KAR:
        # tömör mód (sok eszköz, pl. a Studio 43-a): név + KÖTELEZŐ paraméterek; a „…” jelzi, hogy van még —
        # a teljes séma a `sugo`-val jön. Így a lista minden Feldwebel-hívásnál pár száz token, nem ezer fölött.
        lista = ", ".join(f"{t.name}({_kotelezo(t.inputSchema)})" for t in eszkozok)
    leiras = (f"{SZERVEREK[nev]['leiras']}\nEszközei (a ?-es paraméter nem kötelező):\n{lista}\n"
              f"Egy eszköz teljes leírásához és sémájához hívd így: eszkoz=\"{SUGO}\", parameterek={{\"nev\": \"<eszköz>\"}}.")
    return {"type": "function", "function": {
        "name": nev,
        "description": leiras,
        "parameters": {"type": "object", "properties": {
            "eszkoz": {"type": "string", "enum": [t.name for t in eszkozok] + [SUGO],
                       "description": "a szerver eszköze, amit hívsz"},
            "parameterek": {"type": "object", "description": "az eszköz paraméterei (a leírásban felsoroltak)"},
        }, "required": ["eszkoz"]},
    }}


async def eszkoz_definiciok() -> list[dict]:
    """A bekötött és elérhető szerverek eszközei, állandó sorrendben (a prompt-cache így egyben marad)."""
    nevek = [n for n in SZERVEREK if bekotott(n)]
    listak = await asyncio.gather(*(_lista(n) for n in nevek))
    return [eszkoz_definicio(n, l[0]) for n, l in zip(nevek, listak) if l and l[0]]


def _szovegge(eredmeny, max_kar: int = MAX_EREDMENY_KAR) -> str:
    reszek = []
    for blokk in getattr(eredmeny, "content", None) or []:
        tipus = getattr(blokk, "type", "")
        if tipus == "text":
            reszek.append(blokk.text)
        elif tipus == "resource_link":
            reszek.append(f"[fájl: {getattr(blokk, 'name', '')} {getattr(blokk, 'uri', '')}]")
        elif tipus == "resource":
            r = getattr(blokk, "resource", None)
            reszek.append(getattr(r, "text", None) or f"[erőforrás: {getattr(r, 'uri', '')}]")
        elif tipus in ("image", "audio"):
            reszek.append(f"[{tipus}: {getattr(blokk, 'mimeType', '')}]")
    if not reszek and getattr(eredmeny, "structured_content", None):
        reszek.append(json.dumps(eredmeny.structured_content, ensure_ascii=False))
    return _vag("\n".join(reszek).strip(), max_kar)


def _vag(szoveg: str, max_kar: int) -> str:
    if len(szoveg) > max_kar:
        szoveg = szoveg[:max_kar] + f"\n…(levágva, eredetileg {len(szoveg)} karakter)"
    return szoveg


# ══ GYORSÍTÓTÁR (2026-12-14, Faber #47) ════════════════════════════════════
# MIÉRT: a használat-jelentés a `lexonomics` köreit lassúnak mérte (átlag 1213 mp, 3 hívás, 7 nap). Egy jogi kérdésben
# ugyanaz a § és ugyanaz a keresés többször is kimegy: a Feldwebel a következő üzenetnél újra lekéri, a Nachtschicht
# három párhuzamos tétele ugyanazt a törvényt nézi, a hurok-őr csak a futáson belüli 3. ismétlést fogja meg. Minden ilyen
# hívás új MCP-munkamenet (TLS, initialize, call) a Lexonomics-gépig, és a Kommandant Lexonomics-kreditjéből fizet.
# HOGYAN: a szerver sora kéri (`gyorsitotar_s`, ma csak a Lexonomics). A kulcs: szerver + eszköz + a normalizált
# paraméterek + a budapesti NAP — a „hatályos ma” lekérdezés így éjfélen nem lép át, a jogszabály napja nem keveredik.
# Csak a sikeres, nem üres válasz kerül be; hiba, kivétel, `sugo` és író nevű eszköz (`_IRO_ESZKOZ`) soha. A tár a
# folyamat memóriája (LRU, `GYORSITOTAR_MAX` tétel): új tárolás nincs, DB-írás nincs a kérés útján.
# MIT AD: az ismételt kérés a hálózat nélkül, ezredmásodperc alatt jön vissza, szó szerint ugyanazzal a szöveggel
# (a vágás hívónként a saját `max_kar`-jára). Kapcsoló: `KULSO_MCP_GYORSITOTAR=0` kikapcsolja (alap: be).
GYORSITOTAR_MAX = 256
GYORSITOTAR_MAX_KAR = 200_000        # ennél hosszabb válasz nem kerül be (a Lexonomics-találat 2–7 ezer karakter)
_IRO_ESZKOZ = re.compile(r"(?:^|_)(?:create|add|set|update|delete|remove|subscribe|unsubscribe|watch|alert|save|send|"
                         r"publish|upload|post|feedback|register|write)(?:_|$)", re.I)
_GYT: dict[str, tuple[float, str]] = {}      # kulcs → (mikor került be, a teljes szöveg); a beszúrási sorrend az LRU


def gyorsitotar_bekapcsolva() -> bool:
    return os.environ.get("KULSO_MCP_GYORSITOTAR", "1").strip().lower() not in ("0", "ki", "off", "false", "nem")


def _gyt_ttl(nev: str, eszkoz: str) -> float:
    """Hány másodpercig érvényes a válasz (0 = nem gyorsítótárazható)."""
    if not gyorsitotar_bekapcsolva() or eszkoz == SUGO or _IRO_ESZKOZ.search(eszkoz or ""):
        return 0.0
    return float((SZERVEREK.get(nev) or {}).get("gyorsitotar_s") or 0)


def _gyt_kulcs(nev: str, eszkoz: str, parameterek: dict) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    nap = datetime.now(ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d")
    try:
        p = json.dumps(parameterek or {}, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        p = repr(parameterek)
    return hashlib.sha256(f"{nev}|{eszkoz}|{nap}|{p}".encode()).hexdigest()


def _gyt_olvas(kulcs: str, ttl: float) -> str | None:
    e = _GYT.get(kulcs)
    if e is None:
        return None
    if time.time() - e[0] >= ttl:
        _GYT.pop(kulcs, None)
        return None
    _GYT[kulcs] = _GYT.pop(kulcs)            # a legutóbb használt a sor végére
    return e[1]


def _gyt_ir(kulcs: str, szoveg: str) -> None:
    if not szoveg or len(szoveg) > GYORSITOTAR_MAX_KAR:
        return
    _GYT.pop(kulcs, None)
    _GYT[kulcs] = (time.time(), szoveg)
    while len(_GYT) > GYORSITOTAR_MAX:
        _GYT.pop(next(iter(_GYT)))


def gyorsitotar_urit() -> None:
    _GYT.clear()


def _ido_nyomba(nev: str, mp: float, *, gyorsitotarbol: bool = False) -> None:
    """Az eszköz SAJÁT ideje a kör nyomába (`nyom.eszkoz_ido`). A horog sosem dob."""
    try:
        import nyom
        nyom.eszkoz_ido(nev, mp, gyorsitotarbol=gyorsitotarbol)
    except Exception as e:  # noqa: BLE001
        logger.warning("kulso_mcp: az eszközidő nyoma nem ment: %s", str(e)[:200])


def hivas_parameterei(nev: str, args: dict | None) -> Any:
    """A modell `{eszkoz, parameterek}` hívásából a paraméterek. A `parameter_igazitas`-t kérő (csak olvasó) szervernél a
    szövegként vagy laposan jött paraméter is; minden más szervernél pontosan az, amit a bizalmi kapu látott."""
    if (SZERVEREK.get(nev) or {}).get("parameter_igazitas"):
        return kulso_parameter.kibont(args)
    return (args or {}).get("parameterek")


def _hiba_nyomba(nev: str, eszkoz: str, parameterek: dict, hiba: str) -> None:
    """A hiba SZÖVEGE a kör nyomába (`nyom.eszkoz_hiba_ok`): a paraméterek nevével, az értékük nélkül (a
    szerver a hibájában a kért jogszabályhelyet idézheti: „Mt. 999. §: not a corpus path”). Sosem dob."""
    if not SZERVEREK[nev].get("parameter_igazitas"):
        return
    try:
        import nyom
        nyom.eszkoz_hiba_ok(nev, f"{eszkoz or '(üres)'}({', '.join(sorted(map(str, parameterek)))}): {hiba}")
    except Exception as e:  # noqa: BLE001
        logger.warning("kulso_mcp: a hiba oka nem került a nyomba: %s", str(e)[:200])


async def hiv(nev: str, eszkoz: str, parameterek: dict | None, *, max_kar: int = MAX_EREDMENY_KAR) -> str:
    """A Feldwebel eszközhívása → a szerver eszköze. A válasz szöveg (a Feldwebel tool-eredménye).

    `max_kar`: a válasz sapkája. A Feldwebelnek 15 ezer (a beszélgetés előzményében utazik); a Bridge saját,
    gépi hívója (pl. a hangüzenet átirata, hang.py) nagyobbat kérhet, mert a JSON-t egészében kell értelmeznie.

    `alfred`: álszerver (nem eszköz, a Feldwebel nem látja) — az ALFRED-vintage a feloldási szabályhoz
    (`elso_kozles.alfred_lekeres`); így a backteszt felvevője ezt is felveszi."""
    if nev == "alfred":
        import elso_kozles
        return await elso_kozles.alfred_lekeres(parameterek if isinstance(parameterek, dict) else {})
    if nev == "cegtar":                 # 11-30 (12/1): a réteg kerete — forrás, időpont, „ismeretlen”, ALTCHA
        import cegtar_bekotes
        return await cegtar_bekotes.hiv(eszkoz, parameterek, max_kar=max_kar)
    if nev == "foldgomb" and eszkoz != SUGO:
        # 12-03 (helyvedo.py): a Kommandant lakcíme helyett a kerület pontja, más címből a házszám kimarad; az útvonalhoz
        # a Bridge a légvonalat is hozzáírja
        import helyvedo
        parameterek, megj = helyvedo.elokeszit(eszkoz, parameterek)
        return await nyers_hiv(nev, eszkoz, parameterek, max_kar=max_kar,
                               utomunka=lambda sc, szoveg: helyvedo.kiegeszit(eszkoz, sc, szoveg, megj))
    return await nyers_hiv(nev, eszkoz, parameterek, max_kar=max_kar)


# ══ ENGINE: A KUTATÁSI INDEX (arXiv + OpenAlex) ═══════════════════════════
# 12-10, a Kommandant: „preprint paperek közötti kereső … Nekünk nincs ilyenünk? mintha az echolotnak lenne arXiv
# keresője”. Volt: a motor REST-jén (`/v2/search/research/papers`, api_research.py), az MCP-felületén nem — ezért a
# Feldwebel „nincs arXiv-csatorna”-t mondott. A Bridge az Engine eszközei közé egy helyi eszközt tesz, ami a REST-et
# hívja (engine_client), így a motor MCP-jéhez nem kell nyúlni, és minden ügynök, amelyik az Engine-t látja, ezt is.
ENGINE_KUTATAS = "engine_research"
_KUTATAS_SEMA = {"type": "object", "properties": {
    "query": {"type": "string", "description": "miről (keresésnél kötelező); egy cikknél: mit keresel benne"},
    "paper_id": {"type": "string", "description": "egy cikk: arxiv:2612.15247, arXiv-link, DOI vagy OpenAlex W…"},
    "mode": {"type": "string", "enum": ["similar", "citers", "references", "radar"],
             "description": "paper_id mellett: hasonló, idéző vagy hivatkozott cikkek; „radar”: a legérdekesebb friss "
                            "preprintek rangsora (paper_id nélkül)"},
    "k": {"type": "integer", "description": "találatszám (alap 10; radar: témával összesen 8, téma nélkül "
                                            "területenként 3)"},
    "categories": {"type": "string", "description": "arXiv-kategóriák vesszővel, pl. cs.AI,cs.LG,q-bio"},
    "from": {"type": "string", "description": "dátumtól: ÉÉÉÉ, ÉÉÉÉ-HH vagy ÉÉÉÉ-HH-NN"},
    "to": {"type": "string", "description": "dátumig"},
    "authors": {"type": "string", "description": "szerző(k) vesszővel"},
    # 12-10 (preprint_radar.py): a radar ablaka és fókusza
    "napok": {"type": "integer", "description": "radar: hány napra vissza (alap 7, legfeljebb 31)"},
    "fokusz": {"type": "string", "enum": ["altalanos", "startup"],
               "description": "radar: startup = az üzleti / startup-potenciál a fő szempont"}}}


def _helyi_eszkozok(nev: str) -> list:
    if nev != "engine":
        return []
    from mcp.types import Tool
    return [Tool(name=ENGINE_KUTATAS, inputSchema=_KUTATAS_SEMA, description=(
        "Tudományos cikkek, preprintek keresése, és a legérdekesebb friss preprintek (mode=radar). "
        "Keresés (arXiv + OpenAlex, élő): query; szűrés categories, from/to, authors. Egy cikk: paper_id (query-vel a "
        "releváns szakaszai). Hasonló / idéző / hivatkozott cikkek: paper_id + mode. "
        # 12-10 (preprint_radar.py): a Kommandant: „preprint paperek közötti kereső, ami a legérdekesebb tudományos és
        # egyéb ötletek, akár startup ötletek között kutat”
        "RADAR („mi a legérdekesebb preprint a héten”, „startup-ötletek a friss cikkekből”): mode=\"radar\", query = "
        "téma angolul (elhagyva a fő területek: AI, biotech/orvos, energia, anyag/kvantum), napok (alap 7), "
        "fokusz=\"startup\", ha az üzleti ötlet a kérdés. Claude rangsorolja (újdonság, hatás, üzleti potenciál); "
        "cikkenként magyar cím, miért érdekes, startup-ötlet, link. 1–2 percig tart. "
        "Minden találat azonosítóval és linkkel jön — a linket add tovább."))]


async def engine_kutatas(p: dict, *, max_kar: int = MAX_EREDMENY_KAR) -> str:
    import engine_client as ec
    p = p if isinstance(p, dict) else {}
    pid, q = str(p.get("paper_id") or "").strip(), str(p.get("query") or "").strip()
    mode = str(p.get("mode") or "").strip().lower()
    if mode == "radar":         # 12-10: a legérdekesebb friss preprintek (preprint_radar.py; a paper_id itt nem kell)
        import preprint_radar
        szoveg = await preprint_radar.szoveges(q, napok=p.get("napok"), k=p.get("k"), fokusz=str(p.get("fokusz") or ""))
        return szoveg if len(szoveg) <= max_kar else szoveg[:max_kar] + f"\n…(levágva, eredetileg {len(szoveg)} karakter)"
    k = p.get("k") or 10
    if pid and mode:
        action, torzs = "similar", {"intent": q or "closely related work", "mode": mode, "k": k}
    elif pid:
        action, torzs = "paper", {"query": q}
    elif q:
        action, torzs = "research", {"query": q, "k": k, **{x: p.get(x) for x in ("categories", "from", "to", "authors")}}
    else:
        return json.dumps({"hiba": "query (keresés) vagy paper_id (egy cikk) kell", "sema": _KUTATAS_SEMA},
                          ensure_ascii=False)
    adat = await ec.hivas(action, torzs, paper_id=pid)
    if adat.get("error"):
        return json.dumps({"hiba": ec.osszefoglal(action, adat), "sema": _KUTATAS_SEMA}, ensure_ascii=False)
    szoveg = ec.cikkek_tomor(action, adat)
    return szoveg if len(szoveg) <= max_kar else szoveg[:max_kar] + f"\n…(levágva, eredetileg {len(szoveg)} karakter)"


# ══ TRIVAGO: TÖMÖR SZÁLLÁSLISTA KÉPPEL ═══════════════════════════════════
# 12-01 este, Bari-próba: a Trivago szöveges válasza 57 ezer karakter (a saját formázási utasítása + minden ajánlat
# hosszú, aláírt linkkel), a 15 ezres sapka után az ügynök a szállások negyedét látta. A saját utasítása ráadásul
# TILTJA a képet a válaszban („Do NOT add a markdown image line”) — a Kommandant: „na meg látni kéne képeket”. Itt a
# strukturált válaszból szállásonként a lényeg megy: név, értékelés, fekvés, nagyobb kép, a 3 legolcsóbb ajánlat, és a
# legolcsóbbnál rövid foglalási link.
TRIVAGO_MAX_KAR = 22_000
TRIVAGO_AJANLAT = 3


def _trivago_link(url: str) -> str:
    """A Trivago ajánlat-linkje a kattintás-aláírás (`cds`) nélkül: a szálloda, a dátum és a pénznem marad."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    try:
        r = urlsplit(str(url))
        q = [(k, v) for k, v in parse_qsl(r.query, keep_blank_values=True) if k in ("search", "currencyCode")]
        return urlunsplit((r.scheme, r.netloc, r.path, urlencode(q), ""))
    except ValueError:
        return str(url)


def _ar_szam(s) -> int:
    d = re.sub(r"[^\d]", "", str(s or ""))
    return int(d) if d else 0


def trivago_tomor(sc: dict, max_kar: int = TRIVAGO_MAX_KAR) -> str:
    sorok = []
    for a in sc.get("accommodations") or []:
        ajanlatok = sorted((d for d in a.get("deals") or [] if _ar_szam(d.get("price_per_stay"))),
                           key=lambda d: _ar_szam(d.get("price_per_stay")))[:TRIVAGO_AJANLAT]
        kep = str(a.get("main_image") or "").replace("h_267,q_40,w_400", "h_533,q_70,w_800")
        sorok.append({
            "nev": a.get("accommodation_name"), "ertekeles": a.get("review_rating"),
            "ertekelesek_szama": a.get("review_count"), "csillag": a.get("hotel_rating") or None,
            "fekves": a.get("distance"), "felszereltseg": a.get("top_amenities"),
            "erkezes": a.get("arrival"), "tavozas": a.get("departure"), "kep": kep or None,
            "ajanlatok": [{"elado": d.get("advertiser"), "teljes_ar": d.get("price_per_stay"),
                           "ejszakankent": d.get("price_per_night"),
                           "feltetelek": [x.get("name") for x in d.get("price_attributes") or [] if x.get("name")],
                           **({"link": _trivago_link(d["deal_url"])} if i == 0 and d.get("deal_url") else {})}
                          for i, d in enumerate(ajanlatok)]})
    fej = {"forras": "trivago (metakereső)", "talalat": len(sorok),
           "megjegyzes": "Ár a teljes tartózkodásra. A Trivago ára gyorsítótárból is jöhet (a Bookingon gyakran már nem foglalható): "
                         "szállást a Bridge `utazas` eszközével ajánlj (muvelet=szallasok: Booking-ellenőrzéssel; muvelet=ut: járattal és a legolcsóbb ország piacával együtt). A jelentésben a szállás KÉPPEL menjen: "
                         "[![név · értékelés (db) · ár](kep)](link) — a kabin és a Telegram ebből mutatja."}
    ki = {**fej, "szallasok": sorok}
    szoveg = json.dumps(ki, ensure_ascii=False)
    while len(szoveg) > max_kar and ki["szallasok"]:
        ki["szallasok"] = ki["szallasok"][:-1]
        ki["levagva"] = f"{len(sorok) - len(ki['szallasok'])} szállás lemaradt (a hossz miatt)"
        szoveg = json.dumps(ki, ensure_ascii=False)
    return szoveg


async def nyers_hiv(nev: str, eszkoz: str, parameterek: dict | None, *, max_kar: int = MAX_EREDMENY_KAR,
                    utomunka=None) -> str:
    """A szerver eszközének hívása keret nélkül: a válasz szöveg, a hiba `{"hiba": …}` JSON. A réteg-modulok (pl. a
    `cegtar_bekotes`) ezt hívják, és maguk keretezik. `utomunka(structured_content, szoveg) -> szoveg`: a sikeres
    válasz kiegészítése (pl. a földgömb légvonala, `helyvedo.kiegeszit`); a hibája nem viszi el a választ."""
    if not bekotott(nev):
        return json.dumps({"hiba": f"a(z) {nev} nincs bekötve (hiányzó Railway-változó: "
                                   f"{', '.join(hianyzo_valtozok(nev))})"}, ensure_ascii=False)
    l = await _lista(nev)
    if not l:
        return json.dumps({"hiba": f"a(z) {nev} most nem érhető el"}, ensure_ascii=False)
    eszkozok, utmutato = l
    szerint = {t.name: t for t in eszkozok}
    parameterek = parameterek if isinstance(parameterek, dict) else {}

    if eszkoz == SUGO:
        cel = szerint.get(str(parameterek.get("nev") or ""))
        if cel:
            return json.dumps({"eszkoz": cel.name, "leiras": (cel.description or "")[:4000],
                               "sema": cel.inputSchema}, ensure_ascii=False)
        return json.dumps({"szerver": nev, "utmutato": utmutato[:4000],
                           "eszkozok": {t.name: _elso_mondat(t.description or "", 160) for t in eszkozok}},
                          ensure_ascii=False)
    cel = szerint.get(eszkoz or "")
    if not cel:
        _hiba_nyomba(nev, eszkoz, parameterek, "nincs ilyen eszköz")
        return json.dumps({"hiba": f"nincs ilyen eszköz: {eszkoz!r}", "eszkozok": sorted(szerint)}, ensure_ascii=False)
    if nev == "engine" and cel.name == ENGINE_KUTATAS:
        return await engine_kutatas(parameterek, max_kar=max_kar)

    javitas: list[str] = []
    if SZERVEREK[nev].get("parameter_igazitas"):
        parameterek, javitas = kulso_parameter.igazit(parameterek, cel.inputSchema)
        if javitas:
            logger.info("kulso_mcp[%s.%s] igazított paraméter: %d", nev, cel.name, len(javitas))
    t0 = time.monotonic()
    ttl = _gyt_ttl(nev, cel.name) if utomunka is None else 0.0
    gyt_kulcs = _gyt_kulcs(nev, cel.name, parameterek) if ttl else ""
    if ttl:
        tarolt = _gyt_olvas(gyt_kulcs, ttl)
        if tarolt is not None:
            logger.info("kulso_mcp[%s.%s] gyorsítótárból, %d karakter", nev, cel.name, len(tarolt))
            _ido_nyomba(nev, time.monotonic() - t0, gyorsitotarbol=True)
            return kulso_parameter.megjegyzes(_vag(tarolt, max_kar), javitas)
    try:
        async with _kliens(nev) as c:
            eredmeny = await c.call_tool(cel.name, parameterek, raise_on_error=False, timeout=HIVAS_TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("kulso_mcp[%s.%s] hívás hiba: %s", nev, cel.name, str(e)[:300])
        _ido_nyomba(nev, time.monotonic() - t0)
        _hiba_nyomba(nev, cel.name, parameterek, f"{type(e).__name__}: {str(e)[:500]}")
        return json.dumps({"hiba": f"{type(e).__name__}: {str(e)[:500]}"}, ensure_ascii=False)
    sc = getattr(eredmeny, "structured_content", None)
    if nev == "trivago" and not eredmeny.is_error and isinstance(sc, dict) and sc.get("accommodations"):
        szoveg = trivago_tomor(sc, max(max_kar, TRIVAGO_MAX_KAR))
    elif ttl and not eredmeny.is_error:
        teljes = _szovegge(eredmeny, 10**12)            # a teljes szöveg megy a tárba; a hívó a saját sapkáját kapja
        _gyt_ir(gyt_kulcs, teljes)
        szoveg = _vag(teljes, max_kar)
    else:
        szoveg = _szovegge(eredmeny, max_kar)
    logger.info("kulso_mcp[%s.%s] %s, %.1f s, %d karakter", nev, cel.name,
                "HIBA" if eredmeny.is_error else "ok", time.monotonic() - t0, len(szoveg))
    _ido_nyomba(nev, time.monotonic() - t0)
    if eredmeny.is_error:
        if SZERVEREK[nev].get("parameter_igazitas"):
            szoveg = kulso_parameter.hiba_magja(szoveg)      # a hiba maga, a jogi nyilatkozat és a forráslista nélkül
        _hiba_nyomba(nev, cel.name, parameterek, szoveg)
        # a séma visszamegy, hogy a modell a következő körben javított paraméterrel próbálhassa
        return json.dumps({"hiba": szoveg[:3000] or "az eszköz hibát adott", "sema": cel.inputSchema},
                          ensure_ascii=False)
    if nev == "makronom":                    # az első-közlés-napló (KI állásban azonnal visszatér); a levágatlan válasz
        import elso_kozles
        if elso_kozles.bekapcsolva():
            elso_kozles.megfigyel_hatterben(cel.name, parameterek, _szovegge(eredmeny, 10_000_000))
    if utomunka is not None:
        try:
            szoveg = utomunka(sc, szoveg or "")
        except Exception as e:  # noqa: BLE001
            logger.warning("kulso_mcp[%s.%s] utómunka hiba: %s", nev, cel.name, str(e)[:200])
    return kulso_parameter.megjegyzes(szoveg or "(az eszköz üres választ adott)", javitas)


def allapot() -> dict:
    """A `/api/status` és a felület számára: melyik szerver van bekötve, hány eszközzel."""
    return {n: {"bekotve": bekotott(n), "eszkozok": len(_LISTAK[n][1]) if n in _LISTAK else None}
            for n in SZERVEREK}
