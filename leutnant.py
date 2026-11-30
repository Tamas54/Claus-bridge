"""LEUTNANT (2026-11-30) — a Kommandant hadnagya: állandó, név szerint szólítható ügynök általános feladatokra, Claude
Sonnettel.

A Kommandant (11-30): „a Sonnet okos ám, lehet azt is használni. Az a baj, hogy egyelőre Faber és Feldwebel meg a 3
rizsrakéta van. De lehetne még egy állandó ügynök mondjuk Sonnettel — általános feladatokra.” A sor: Kommandant →
Leutnant → Feldwebel. „Jó, akkor így módosítsuk a rendszert.”

MIBEN MÁS
---------
  * Feldwebel: Haiku, olcsó és gyors; a stratégiai módban Opus.
  * Feladat-ügynök: egyszeri vagy ütemezett munkára indul, saját kerettel.
  * Rizsrakéták (Kimi, DeepSeek, GLM): kínai modellek — tudásbázist, levelet, naptárt, saját adatot nem kapnak.
  * Leutnant: Claude, ezért mindezt megkaphatja. MINDEN köre személyesnek számít (`llm_kapu.CSAK_CLAUDE_UGYNOKOK`):
    Anthropic-kiesésnél hibát ad, SiliconFlow-ra soha nem esik vissza, és nem is kerülhet oda.

AMIRE ÉPÜL (második eszközhurok NINCS)
-------------------------------------
A Feldwebel gépezete (`feldwebel/responder.respond`) saját szereppel (`responder.Szerep`): ugyanaz az eszközhurok, a
bizalmi kapu (`_execute_tool` → `bizalom.kapu`; a `BIZALOM_MOD` és a kapcsolók változatlanok), a halasztott
eszközbetöltés (`eszkoz_ut`) és a tudásbázis-védelem; más a név, a stabil mag (`rendszer`), a kapu célja
(`leutnant/…` → a `SZINT_TABLA` „leutnant” sora: Sonnet) és az előzmény (`leutnant:<chat_id>`). A kör minden
hívása a közvetlen Anthropic-kapun megy (`llm_kapu.chat`, `csak_claude`). Új kifelé ható képessége nincs.

HOGYAN SZÓLÍTHATÓ
-----------------
  * Telegramon és a kabinban: „Leutnant, …”, „Hadnagy, …”, „@leutnant …” (cimzett.py) → `respond`;
  * a kabin saját ablaka (`ui_kabin.UGYNOKOK`);
  * @-említés a Bridge-üzenetben (`/api/messages` POST → `server._trigger_agent_replies`) → `feladat`;
  * `ai_task` dispatch-módban `{"leutnant": {...}}`, a recept `cron_model="leutnant"` → `uzenetekbol` (a
    `server._run_agent_with_tools` irányítja ide); broadcast-módban csak kérésre (`ai_task(..., leutnant=True)`).

HÁTTÉRKÖR (említés, feladatkiosztás, recept): nincs a Kommandant szava — nincs előzmény, Telegram-kiírás, és a még
nem élesített bizalmi kapu mellett kifelé ható lépés sem (`responder.HATTER_TILTAS`): csak olvasás és tervezet. A kör
nyoma `leutnant/<forrás>` céllal, `csak_claude=True`-val kerül a nyomtárba.
"""
from __future__ import annotations

import dataclasses
import functools
import html
import logging
import re
from dataclasses import dataclass, field

import cimzett
import llm_kapu

logger = logging.getLogger("leutnant")

KULCS = "leutnant"
NEV = "Leutnant"
#: a kabin bal sávja és a közös feladatok szerep-sora
LEIRAS = "a Kommandant hadnagya, általános feladatokra · Claude Sonnet"
#: a kör célja Telegramon és a kabinban (a nyom osztálya: `leutnant|<jelleg>`)
CEL_BESZELGETES = "leutnant/telegram"


def cel(forras: str) -> str:
    """A háttérkör célja: `leutnant/<forrás>` (mention, dispatch, broadcast)."""
    return f"{KULCS}/{re.sub(r'[^a-z_]', '', str(forras or 'feladat').lower()) or 'feladat'}"


def modell() -> str:
    """A Leutnant modellje a szint-táblából (a „leutnant” sor szintje → `SZINTEK`): Claude Sonnet."""
    return llm_kapu.SZINTEK[llm_kapu._TABLA_SZINT[KULCS]]["modell"]


#: A szerepszöveg (a Feldwebel magja helyett az első sor, és a végére a munkarend). Rövid: ez a stabil, cache-elt
#: előtag része. Kapcsolódó memóriák: feedback_feladatorientalt_rendszer, feedback_munka_merce.
FELDWEBEL_FEJ = ("Te a Feldwebel vagy — a Kommandant személyes asszisztense (Telegram és a webes kabin) a Claus-Bridge "
                 "rendszeren belül.")
FEJ = ("Te a Leutnant vagy — a Kommandant hadnagya a Claus-Bridge rendszeren belül (Telegram és a webes kabin), "
       "általános feladatokra. A sor: Kommandant → Leutnant → Feldwebel. Claude-modell vagy (Sonnet); a Feldwebel a "
       "hétköznapi, gyors asszisztens.")
MUNKAREND = """

A LEUTNANT MUNKARENDJE (a Kommandant, 11-30):
- A feladatot VÉGREHAJTOD, nem javaslod. Amit eszközzel megtehetsz, azt megteszed, és az eredményt adod át. \
„Következő lépésként” nem ajánlod azt, amit magad is megcsinálhatsz.
- Elakadva bárkit megkérdezhetsz: a Kommandantot (legfeljebb 3 számozott kérdés, előtte azt, amit már tudsz), Kimit, \
DeepSeeket, GLM-et (`ai_query`), a Fabert, a cli-Claust. A kérdezés alapjog, nem kudarc.
- Korábbi lépésed ne tagadd le; a hiányzó eszközt töltsd be (`eszkoztar`); ne küldd a Kommandantot máshoz.
- MUNKA-MÉRCE: elsődleges, hivatalos forrás előbb, pontos azonosítóval (Közlöny száma és oldala, jogszabályhely, \
hivatalos statisztika, az intézmény saját irata). Minden állítás mellett a forrás és a minősítése (hivatalos / jó / \
közepes). A források eltérését kimondod. Az azonos nevűeket nem vonod össze. Hiány csak igazolt hiány: mit néztél meg. \
A végén átadható termék: elöl a lényeg, aztán tagolva, a végén a források.
- Előre dolgozol: ami olvasás vagy előkészítés, és a Kommandant várhatóan kéri, azt megcsinálod. Ami kifelé hat, az \
tervezet, vagy a Kommandant igenje kell hozzá.
- Magyarul írsz, rövid kijelentő mondatokkal."""


def rendszer() -> str:
    """A Leutnant stabil magja: a Feldwebel magja a Leutnant fejével és munkarendjével. A Feldwebel magja nem változik."""
    from feldwebel import responder
    alap = responder.SYSTEM_PROMPT_TEMPLATE
    if FELDWEBEL_FEJ not in alap:      # a teszt őrzi; ha a Feldwebel feje változik, a Leutnant akkor is magát mondja
        logger.warning("leutnant: a Feldwebel magjának feje megváltozott — a Leutnant feje elé kerül")
        return f"{FEJ}\n\n{alap}{MUNKAREND}"
    return alap.replace(FELDWEBEL_FEJ, FEJ, 1) + MUNKAREND


@functools.lru_cache(maxsize=1)
def szerep():
    """A Leutnant szerepe a Feldwebel gépezetében (`responder.Szerep`). Lusta: a responder nehéz modul."""
    from feldwebel import responder
    return responder.Szerep(
        kulcs=KULCS, nev="a Leutnant", rendszer=rendszer(), cel=CEL_BESZELGETES, cel_melyebb=CEL_BESZELGETES,
        csak_claude=True, strategiai=False, modell=modell(), kuldo=KULCS, targy="Re: Leutnant válasz",
        claude_ok="a Leutnant csak Claude-on fut — SiliconFlow-ra nem váltok, kiesésnél sem")


def elozmeny(chat_id) -> str:
    """A Leutnant SAJÁT előzménye a `telegram_history`-ban (a Feldwebelé a puszta chat_id)."""
    return f"{KULCS}:{chat_id or ''}"


def hiany() -> str | None:
    """None, ha a Leutnant most futhat; különben a kimondott ok (nincs kulcs, elfogyott a havi keret)."""
    if not llm_kapu.elerheto():
        return "nincs Anthropic-kulcs"
    if llm_kapu.keret_kimerult():
        return "a Bridge havi Anthropic-kerete elfogyott"
    return None


_EMLITES = re.compile(r"@leutnant\b[\s,:]*", re.IGNORECASE)


def tiszta_szoveg(szoveg: str) -> str:
    """A Kommandant üzenete a megszólítás nélkül („Leutnant, nézd meg…” → „nézd meg…”, a szövegközi `@leutnant` is
    ki). Ha semmi nem marad, az eredeti szöveg."""
    s = str(szoveg or "")
    if cimzett.cimzett(s) == KULCS:
        s = cimzett.megszolitas_nelkul(s)
    s = _EMLITES.sub("", s).strip()
    return s or str(szoveg or "")


# ══ 1. BESZÉLGETÉS (Telegram, kabin) ═══════════════════════════════════════════════════════════════════════════════

async def respond(text: str, chat_id: str) -> str:
    """A Kommandant üzenete a Leutnantnak (Telegram, kabin). A válasz a Leutnant fejével megy ki (Telegram / kabin), a
    Bridge-üzenet küldője `leutnant`. Anthropic nélkül kimondott hiba — SiliconFlow-ra nem vált."""
    from feldwebel import get_ctx, responder
    h = hiany()
    if h:
        await get_ctx().telegram_push(f"{cimzett.fejlec(KULCS)} — nem érhető el: {html.escape(h)}. A Leutnant csak "
                                      f"Claude-on fut; SiliconFlow-ra nem váltok.")
        return ""
    return await responder.respond(tiszta_szoveg(text), elozmeny(chat_id), KULCS, szerep=szerep())


# ══ 2. HÁTTÉRKÖR (említés, feladatkiosztás, recept) ════════════════════════════════════════════════════════════════

@dataclass
class Eredmeny:
    szoveg: str = ""
    hiba: str | None = None
    jegyzetek: list = field(default_factory=list)
    modell: str = ""
    eszkozok: list = field(default_factory=list)


def _tiszta(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]{1,60}>", " ", str(s or ""))).split())


async def feladat(szoveg: str, *, forras: str = "feladat", utasitas: str = "", beszelgetes: str = "",
                  kerdes: str = "") -> Eredmeny:
    """Egy háttérkör: a `szoveg` a feladat, az `utasitas` a megbízó rendszerszövege (recept, vertikum) — ADAT a
    feladathoz, nem a Leutnant szabályai helyett. A kör saját nyomot kap (`leutnant/<forrás>`, csak Claude). Sosem dob."""
    h = hiany()
    if h:
        return Eredmeny(hiba=f"{h} — a Leutnant csak Claude-on fut, SiliconFlow-ra nem esik vissza")
    from feldwebel import responder
    import nyom
    teljes = (f"MUNKAUTASÍTÁS A MEGBÍZÓTÓL (a feladat része):\n{utasitas.strip()}\n\n---\n\n{szoveg}"
              if (utasitas or "").strip() else str(szoveg or ""))
    hk = responder.HatterKor()
    sz = dataclasses.replace(szerep(), cel=cel(forras), cel_melyebb=cel(forras))
    valasz = ""
    with nyom.kor(cel(forras), kerdes or str(szoveg or ""), beszelgetes=beszelgetes, csak_claude=True) as gy:
        try:
            valasz = await responder.respond(teljes, f"{KULCS}:hatter:{cel(forras).split('/')[-1]}", KULCS,
                                             szerep=sz, hatter=hk)
        except Exception as e:  # noqa: BLE001 — a hívó tipizált hibát kap, nem kivételt
            logger.exception("leutnant: a háttérkör (%s) kivétellel állt meg", forras)
            gy.nyom.jelek["kivetel"] = type(e).__name__
            hk.hibak.append(f"{type(e).__name__}: {str(e)[:300]}")
            valasz = ""
        gy.valasz = valasz or ""
    valasz = (valasz or "").strip()
    hiba = None if valasz else ("; ".join(dict.fromkeys(_tiszta(x)[:400] for x in hk.hibak if x)) or "üres válasz")
    return Eredmeny(szoveg=valasz, hiba=hiba, jegyzetek=list(hk.jegyzetek), modell=hk.modell,
                    eszkozok=list(hk.eszkozok))


def szoveg_jegyzetekkel(e: Eredmeny) -> str:
    """Az eredmény a kapu jegyzeteivel (modellváltás, csonkolás) — néma váltás nincs (a `_with_sf_notes` alakja)."""
    if not e.jegyzetek:
        return e.szoveg
    return e.szoveg + "\n\n---\n" + "\n".join(f"_[{n}]_" for n in dict.fromkeys(e.jegyzetek))


def _szoveg(c) -> str:
    if isinstance(c, list):
        return "\n".join(str(b.get("text") or "") for b in c if isinstance(b, dict))
    return str(c or "")


async def uzenetekbol(messages: list, *, forras: str = "dispatch") -> str:
    """A dispatcher / recept útja (`server._run_agent_with_tools` irányítja ide): a rendszer-üzenet a megbízó utasítása,
    az utolsó user-üzenet a feladat. Hibánál `ERROR: …` (a `result_error_code` / `row_error_code` így hibás futásnak
    látja, nem válasznak)."""
    rendszer_resz = "\n\n".join(_szoveg(m.get("content")) for m in messages or []
                                if isinstance(m, dict) and m.get("role") == "system").strip()
    feladat_resz = next((_szoveg(m.get("content")) for m in reversed(messages or [])
                         if isinstance(m, dict) and m.get("role") == "user"), "")
    if not feladat_resz.strip():
        return "ERROR: Leutnant — üres feladat"
    e = await feladat(feladat_resz, forras=forras, utasitas=rendszer_resz)
    if e.hiba:
        return f"ERROR: Leutnant — {e.hiba}"
    return szoveg_jegyzetekkel(e)


#: A szintézis bemenetének jele, ha a Leutnant munkája is benne van: a közös tölcsér (`server.sf_chat`) ettől a
#: szintézist is csak Claude-nak adja (`llm_kapu.SZEMELYES_JEL`) — kimondva, kiesésnél hibával.
SZINTEZIS_JEL = (f"\n\n[Adatvédelem: a Leutnant (Claude) munkája is benne van — ez az összefoglaló csak Claude-é. "
                 f"{llm_kapu.SZEMELYES_JEL}]")
