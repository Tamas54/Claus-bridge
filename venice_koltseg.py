"""VENICE-KÖLTSÉG (2026-12-02): a Claude-ágon bevált költségkímélés a Venice-ágon is. A minőség ugyanaz, a pénz kevesebb.

MIÉRT
-----
A Kommandant, 12-02: „Venice: ott is költségkímélő metódust kéne alkalmazni, úgy mint a Claude alügynököknél.” Az
önvizsgálat szerint a Venice-egyenleg kb. 2 nap múlva elfogy.

MÉRVE (12-02, csak olvasva: a Kassza API-mérései, a Kassza óránkénti könyve, a `nyom` tábla, az `ai_tasks.koltes_usd`):
  * egyenleg 12-01 08:00 → 12-02 08:00: 9,10 $ → 5,69 $, vagyis 3,41 $/nap (a Bridge saját könyve ebből 3,01 $-t lát;
    a különbség az újraindításkor elveszett, még ki nem írt könyvsor);
  * 64%: a Claude-ból (cli-/web-Claus) indított rizsrakéta-feladat (`ai_task`): a három Bari-út kör 1,90 $, az
    Ötletbörze 0,30 $. Egy ilyen kör 11–15 hívás, hívásonként ~23 ezer bemeneti token: rendszerszöveg ~53 ezer
    karakter (58%), a 21 eszköz sémája ~33 ezer karakter (36%);
  * a rutin ~1 $/nap: az Agora-ügyelet (3×, gondolkodó modellek, a kimenet a drága) ~0,6 $, a piaci pulzus (3×12
    nyelv, DeepSeek V4.1 Flash, a teljes Pyramid-kontextussal) ~0,25 $, a gazdasági brief ~0,1 $, a hírösszefoglaló
    0,02 $; a név szerinti csevegés (Kimi/DeepSeek/GLM) ~0,17 $.
  * A VENICE-GYORSÍTÓTÁR ÉLŐBEN (12-02, ~12 ezer tokenes azonos előtag, egymás utáni hívások): a cache-ből olvasott
    bemenet ára a GLM-5.3-Flash-nél 1/5, a GLM-5.3-nál 1/5,4, a DeepSeek V4 Pro-0813-nál 1/10, a Kimi K3.1 Prónál 1/10,
    a DeepSeek V4.1 Flash-nél 1/40 (a `/models` `cache_input` ára). `prompt_cache_key` NÉLKÜL a GLM-5.3-Flash két
    egyforma hívásból egyszer sem talált; KULCCSAL a második hívástól 12 032/12 055 token jött a cache-ből, és a hívás
    4,8-szor olcsóbb lett. A kulcs útválasztási jel: az azonos kulcsú kérés ugyanahhoz a kiszolgálóhoz megy, ahol a
    gyorsítótár él. A Venice szerint 5–10 perc tétlenség után lejár.
  * A Feldwebel halasztott eszközei (`defer_loading`) a Venice-ágon ma TELJES listaként mennek (a `sf_tisztit` leveszi
    a halasztást). 11-30 óta egyetlen Feldwebel-kör sem futott a Venice-en (a nyomban mind Claude) — ez tehát nem a
    mostani költés, hanem az Anthropic-kiesés kockázata: akkor minden Feldwebel-üzenet a teljes készlettel menne.

HOGYAN (a Claude-ág mintája; a minőség nem változik: ugyanaz a modell, ugyanaz a prompt, ugyanaz a képesség)
------
  * `keres_kiegeszit(body)` — PROMPT-GYORSÍTÓTÁR. A Venice-kérés `prompt_cache_key`-t kap: a modell és a vezető
    rendszerszöveg ELEJÉNEK (`ELOTAG_KAR`) lenyomata. A kulcs bájtra ugyanaz, amíg az előtag ugyanaz: egy eszközhurok
    körei, a piaci pulzus 12 nyelve, egy perszóna kommentje és reakciója egy kiszolgálóra mennek, és az előtag onnan jön
    a cache-ből. A dátum és a változó rész (RAG, feladat) a rendszerszöveg végén van, így a kulcsot nem mozgatja.
    Tartalom nem megy ki: a kulcs egy hash. (`szolgaltato.keres` hívja.)
  * `eszkoz_lab(tools, messages)` — ESZKÖZ-LÁBNYOM. A halasztott (`defer_loading`) eszközös kérésből a Venice-ág csak a
    MAG-ot, a betöltőt (`eszkoztar`), és azt kapja, amit a beszélgetésben már betöltöttek (`tool_reference`, az
    előtöltés is ilyen) vagy hívtak. A betöltő a kínai modellnél is működik: a kategória eszközei a KÖVETKEZŐ körben
    jelennek meg (az OpenAI-alakú API-n nincs `defer_loading`). KÉPESSÉG NEM VÉSZ EL: minden halasztott eszköz egy
    betöltő-hívásnyira van, ahogy a Claude-ágon. A betöltött eszköz a lista VÉGÉRE kerül, a betöltés sorrendjében (a
    már elküldött előtag így nem mozdul). (`llm_kapu.sf_tisztit` hívja.)
  * `eszkoz_direktiva_kell(no_tools)` — az `ai_query` eszköz NÉLKÜLI hívása (piaci pulzus, makró-szemle, gazdasági
    brief) nem kapja a ~7,5 ezer karakteres eszköz-direktívát: ott nincs eszköz, a direktíva csak ellentmondás. MÉRVE:
    vele a lengyel pulzus magyarul készült (élesben is, és a kód 12 nyelvből 7–8-at eldobott); nélküle 8/8 célnyelven,
    8/8 átment az ellenőrzőn, a bemenet −32%. (`server.ai_query` hívja.)
  * `konyvel(data, modell, purpose)` — MÉRÉS. Minden Venice-válasz egy naplósort kap a hívó céljával, a
    cache-ből olvasott tokennel és a Venice által mondott árral (az Anthropic-ág `llm_kapu[…]` sorának párja), a kör
    nyoma a `venice_cache_olvas` jelet, és a napi összesítő célcsaládonként gyűlik (`osszesito()` → `/api/status`).
    Eddig a Venice-ágon nem volt cél szerinti sor: ez a mérés hiánya volt. (`server._sf_szamlara` hívja.)

KAPCSOLÓK (Railway-változó; alapból BE, mert csak olcsóbb utat választanak, a kért modell és a prompt nem változik)
---------
  VENICE_CACHE_KULCS=0        a `prompt_cache_key` nem megy ki (a régi kérés, bájtra)
  VENICE_ESZKOZ_HALASZTAS=0   a Venice-ág minden halasztott eszközt megkap (a régi viselkedés)
SiliconFlow-módban (`LLM_SZOLGALTATO` nem `venice`) ez a kettő nem hat: a régi út érintetlen.
  NOTOOLS_KARCSU=0            az eszköz nélküli `ai_query` is megkapja az eszköz-direktívát (a régi viselkedés);
                              szolgáltatótól független (az eszköz nélküli hívásnak a direktíva sehol sem kell)

ADATVÉDELEM: semmi új nem megy ki. A kulcs hash; a naplósor tokenszámot és árat ír, tartalmat nem.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from datetime import datetime, timezone

logger = logging.getLogger("venice_koltseg")

#: A kulcs alapja a vezető rendszerszöveg ennyi karaktere. Ennyi mindenhol az állandó rész: a Pyramid-kontextus az
#: identitással, a Kommandant-profillal és a csapattal kezd (a RAG utána jön), a perszóna a szerepével.
ELOTAG_KAR = 4000
#: Ennél rövidebb kérés nem kap kulcsot: a Venice ~1024 token alatt nem gyorsítótáraz, a kulcs ott csak torlódást okozna.
KULCS_MIN_KAR = 2000
KULCS_ELOTAG = "cb1-"

_ZAR = threading.Lock()
_NAPI: dict = {"nap": "", "celok": {}}


def _kapcsolo(nev: str) -> bool:
    return (os.environ.get(nev) or "1").strip().lower() not in ("0", "false", "no", "ki", "off")


def _venice() -> bool:
    try:
        import szolgaltato
        return szolgaltato.venice()
    except Exception:  # noqa: BLE001
        return False


def _szoveg(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(r.get("text") or "") if isinstance(r, dict) else str(r) for r in content)
    return "" if content is None else str(content)


# ══ 1. PROMPT-GYORSÍTÓTÁR ══════════════════════════════════════════════════════════════════════════════════════

def cache_kulcs(body: dict) -> str | None:
    """A kérés `prompt_cache_key`-je: `cb1-` + sha256(modell, a vezető rendszerszöveg első `ELOTAG_KAR` karaktere)[:32].
    Rendszerszöveg nélkül az első üzenet számít. Rövid (`KULCS_MIN_KAR` alatti) kérésre None. Sosem dob."""
    try:
        uzenetek = body.get("messages") if isinstance(body, dict) else None
        if not isinstance(uzenetek, list) or not uzenetek:
            return None
        if sum(len(_szoveg(m.get("content"))) for m in uzenetek if isinstance(m, dict)) < KULCS_MIN_KAR:
            return None
        elso = next((m for m in uzenetek if isinstance(m, dict) and m.get("role") == "system"), None)
        elso = elso if elso is not None else next((m for m in uzenetek if isinstance(m, dict)), None)
        elotag = _szoveg((elso or {}).get("content"))[:ELOTAG_KAR]
        if not elotag:
            return None
        alap = f"{body.get('model') or ''}\x1f{elotag}"
        return KULCS_ELOTAG + hashlib.sha256(alap.encode("utf-8")).hexdigest()[:32]
    except Exception as e:  # noqa: BLE001
        logger.warning("venice_koltseg.cache_kulcs: %s", e)
        return None


def keres_kiegeszit(body: dict) -> dict:
    """A Venice-kérés a `prompt_cache_key`-jel (helyben; a hívó saját kulcsa marad). Kapcsoló: `VENICE_CACHE_KULCS`."""
    if not isinstance(body, dict) or "prompt_cache_key" in body or not _kapcsolo("VENICE_CACHE_KULCS"):
        return body
    kulcs = cache_kulcs(body)
    if kulcs:
        body["prompt_cache_key"] = kulcs
    return body


# ══ 2. ESZKÖZ-LÁBNYOM ══════════════════════════════════════════════════════════════════════════════════════════

def _nev(t) -> str:
    if not isinstance(t, dict):
        return ""
    return str((t.get("function") or {}).get("name") or t.get("name") or "")


def _halasztott(t) -> bool:
    return isinstance(t, dict) and bool(t.get("defer_loading") or (t.get("function") or {}).get("defer_loading"))


def betoltott_nevek(messages: list) -> list[str]:
    """A beszélgetésben már betöltött (`tool_reference`) vagy meghívott eszközök neve, az első előfordulás sorrendjében."""
    nevek: list[str] = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        for n in m.get("tool_reference") or []:
            if isinstance(n, str) and n not in nevek:
                nevek.append(n)
        for tc in m.get("tool_calls") or []:
            n = str(((tc or {}).get("function") or {}).get("name") or "") if isinstance(tc, dict) else ""
            if n and n not in nevek:
                nevek.append(n)
    return nevek


def eszkoz_lab(tools: list, messages: list) -> list:
    """A Venice-ág eszközlistája a halasztott eszközös kérésből: a nem halasztottak az eredeti sorrendben (MAG,
    betöltő, lapozó), utánuk a beszélgetésben betöltött vagy hívott halasztottak a betöltés sorrendjében. A többi
    halasztott kimarad — a betöltővel bármikor kérhető. SiliconFlow-módban, kikapcsolva, vagy halasztás nélküli
    listánál VÁLTOZATLAN (ugyanaz az objektum). Sosem dob."""
    try:
        if not tools or not _venice() or not _kapcsolo("VENICE_ESZKOZ_HALASZTAS"):
            return tools
        if not any(_halasztott(t) for t in tools):
            return tools
        alap = [t for t in tools if not _halasztott(t)]
        szerint = {_nev(t): t for t in tools if _halasztott(t)}
        return alap + [szerint[n] for n in betoltott_nevek(messages) if n in szerint]
    except Exception as e:  # noqa: BLE001 — a horog hibája nem állíthatja meg a hívást: akkor a teljes lista megy
        logger.warning("venice_koltseg.eszkoz_lab: %s", e)
        return tools


def eszkoz_direktiva_kell(no_tools: bool) -> bool:
    """Kell-e az `ai_query` rendszerszövegébe az eszköz-direktíva (`server.SUBAGENT_TOOLS_DIRECTIVE`, ~7,5 ezer
    karakter, magyarul: milyen eszközei vannak, és mikor KÖTELEZŐ hívni őket). Eszköz nélküli hívásba (`no_tools`)
    NEM: ott a modellnek nincs eszköze, a direktíva csak ellentmondás.

    MÉRVE (12-02, DeepSeek V4.1 Flash a Venice-en, a piaci pulzus promptjával, `_pulse_prompt`, 4 nyelv × 2):
    ugyanazzal a magyar globális szabállyal és szereppel az eszköz-direktívával a lengyel pulzus 2/2 esetben MAGYARUL
    készült (élesben is: 12-02 06:11 a pl, el, tr, es, fr kiadás szövege magyar volt); nélküle 8/8 a célnyelven, és
    8/8 átment a kód saját ellenőrzőjén (`validate_review`); a bemenet 64 912 → 43 880 token. A három eszköz nélküli
    hívó (piaci pulzus, makró-szemle, gazdasági brief) mind kimondja: „minden adat a promptban van; a tool itt csábítás”.
    Kapcsoló: `NOTOOLS_KARCSU=0` → a régi viselkedés (a direktíva mindig megy)."""
    return (not no_tools) or not _kapcsolo("NOTOOLS_KARCSU")


# ══ 3. MÉRÉS ═══════════════════════════════════════════════════════════════════════════════════════════════════

def cel_csalad(purpose: str) -> str:
    """A cél családja a napi összesítőhöz: az első két szakasz, számok nélkül (`ai_task/kimi`, `agora/komment`)."""
    import re
    reszek = [r for r in re.sub(r"\d+", "", str(purpose or "")).strip("/").split("/") if r]
    return "/".join(reszek[:2]) or "?"


def cache_olvas(data) -> int:
    """A válaszban a gyorsítótárból olvasott bemeneti token (`usage.prompt_tokens_details.cached_tokens`)."""
    u = (data or {}).get("usage") if isinstance(data, dict) else None
    det = (u or {}).get("prompt_tokens_details") if isinstance(u, dict) else None
    try:
        return int((det or {}).get("cached_tokens") or 0)
    except (TypeError, ValueError):
        return 0


def konyvel(data, modell: str = "", purpose: str = "") -> None:
    """Egy Venice-válasz naplósora, a kör nyomának cache-jele és a napi összesítő. Csak Venice-válaszra hat
    (`szolgaltato=venice`). SOHA nem dob, nem blokkol."""
    try:
        if not isinstance(data, dict) or data.get("szolgaltato") != "venice":
            return
        import szolgaltato
        u = data.get("usage") or {}
        be, ki = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        olv = cache_olvas(data)
        usd = szolgaltato.koltes_usd(data)
        usd = float(usd) if usd is not None else 0.0
        cel = str(purpose or "?")
        logger.info("llm_kapu[%s] venice %s: $%.5f — tokenek: be %d (ebből cache-olvas %d), ki %d",
                    cel, data.get("venice_model") or modell, usd, be, olv, ki)
        nap = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with _ZAR:
            if _NAPI["nap"] != nap:
                _NAPI.update({"nap": nap, "celok": {}})
            s = _NAPI["celok"].setdefault(cel_csalad(cel), {"hivas": 0, "usd": 0.0, "be": 0, "cache_olvas": 0,
                                                            "ki": 0})
            s["hivas"] += 1
            s["usd"] += usd
            s["be"] += be
            s["cache_olvas"] += olv
            s["ki"] += ki
        try:
            import nyom
            gy = nyom.aktiv()
            if gy is not None:
                j = gy.nyom.jelek
                j["venice_cache_olvas"] = int(j.get("venice_cache_olvas") or 0) + olv
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        logger.warning("venice_koltseg.konyvel: %s", e)


def osszesito() -> dict:
    """A mai (UTC) Venice-költés célcsaládonként, a cache-arány a bemenetből — a `/api/status` blokkjába."""
    with _ZAR:
        celok = {k: dict(v) for k, v in (_NAPI.get("celok") or {}).items()}
        nap = _NAPI.get("nap") or ""
    for v in celok.values():
        v["usd"] = round(v["usd"], 5)
        v["cache_arany"] = round(v["cache_olvas"] / v["be"], 3) if v["be"] else 0.0
    return {"nap": nap, "celok": dict(sorted(celok.items(), key=lambda kv: -kv[1]["usd"])),
            "kapcsolok": {"VENICE_CACHE_KULCS": _kapcsolo("VENICE_CACHE_KULCS"),
                          "VENICE_ESZKOZ_HALASZTAS": _kapcsolo("VENICE_ESZKOZ_HALASZTAS")}}


def alaphelyzet() -> None:
    """A napi összesítő törlése (a tesztsornak)."""
    with _ZAR:
        _NAPI.update({"nap": "", "celok": {}})
