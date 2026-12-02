"""RIZS-KÖLTSÉG (2026-12-02, Venice-költség 2. kör): a rizsrakéta-feladat (`ai_task`) olcsóbb úton, ugyanazzal a
képességgel — és feladatonként kimondott kerettel.

MIÉRT
-----
A Kommandant „mehet”-je (12-02 22:25) az 1. kör mérése után. MÉRVE (a `nyom` tábla, a Railway-napló, a Venice-válaszok
ára): a Venice napi 3,41 $-t fogy, 64%-a a Claude-ból indított rizsrakéta-feladat. Egy ai_task-hívás bemenete ~23 ezer
token: a rendszerszöveg 58%, a 21 eszköz sémája 36% (élesben 34 686 karakter, ebből az `utazas` egymaga 6 022). A
rizsrakéták a 21 eszközből egy feladatban jellemzően 1–3-at hívnak (a Bari-út: `utazas` + `trivago`).

HOGYAN (a Feldwebel `feldwebel/eszkoz_ut.py` mintája: MAG + kategóriák + betöltő + determinisztikus előtöltés)
------
  * `feladat_nyit()` — az ai_task két útja (broadcast: `server._execute_ai_task`, dispatch: `server.ai_task` →
    `_run_dispatch`) a hívás-számla mellé megnyitja a feladat körét (ContextVar). Csak ezen a körön belül hat bármi:
    az `ai_query`, a megszólítás („Kimi, …”), a Pyramid-vita, a recept változatlan.
  * `kapu(payload)` — a közös tölcsér (`server.sf_chat`) elején, MINDEN szolgáltatónál ugyanúgy (Venice, SiliconFlow,
    Anthropic-tartalék):
      1. KERET (`AI_TASK_KERET_USD`, alap 0,5): a feladat-ügynök keretének mintájára. Az ügynök-szakaszban a keret
         60%-ánál minden hívó (ügynök) EGY záró hívást kap eszköz NÉLKÜL, a záró kéréssel („írd meg abból, ami
         megvan”), utána 85%-ig csak eszköz nélkül hívhat, fölötte a hívás nem indul; a szintézis-szakaszban ugyanez
         90% / 100%-kal. A záró hívás a sáv fölött is jár (a párhuzamos ügynökök egy lépésben átléphetik): a gyűjtött
         anyag nem vész el. A keret elfogyása MEGÁLLÁS, nem hiba: a jelentés végén `keret_jegyzet()` mondja ki
         („KERET ELFOGYOTT — megállás, nem hiba …”).
      2. ESZKÖZ-BETÖLTŐ (`RIZS_ESZKOZ_BETOLTO`, alap BE): a 21 eszközből a MAG (web_search, web_fetch,
         echolot_query, echolot), a betöltő (`eszkoztar`), a feladat szövegéből előtöltött kategóriák (`szandek`,
         legfeljebb kettő, erős jelre), és ami a beszélgetésben már be van töltve vagy hívva volt. A rendszerszöveg eszköz-direktívája a karcsú változatra
         cserélődik (a MAG leírása + a betöltő); a kategória útmutatója SZÓ SZERINT a betöltő eredményével jön.
  * `betolt(args)` — a betöltő végrehajtója (`server._dispatch_subagent_tool` hívja): a kategória eszközei a
    KÖVETKEZŐ körtől látszanak. Az állapot maga a beszélgetés (a `⟦eszköztár: …⟧` jel), így mind a négy hurok
    (broadcast, dispatch, `_run_agent_with_tools`, deep research) ugyanúgy működik, akár tool-üzenetként, akár
    összefűzött szövegként adja vissza az eredményt.
  * KÉPESSÉG NEM VÉSZ EL: minden eszköz, amit ma elérnek, egy betöltő-hívásnyira van; a nem ismert (később hozzáadott)
    eszköz a MAG-gal együtt megy; a direktíva minden sora vagy a karcsú magban, vagy egy kategória útmutatójában van
    (a teszt őrzi). SZEMÉLYES ADAT: a betöltő csak a `subagent_tool_defs` (SUBAGENT_TILTOTT nélküli) készletből ad;
    tudásbázis, levél, naptár nem kerülhet be (két öv: a lista és a végrehajtó).
  * `zaro_kor(messages)` — a `_run_agent_with_tools` körplafonja a munka KÖZEPÉN zár: az utolsó, eszköz nélküli kör
    eddig nem tudta, hogy ez a vége, és bejelentést írt (#622: „… indítom a radius-szálláskeresést”, #623: „Még egy
    fontos dolgot leellenőrzök”). Most kimondott záró kérést kap.

KAPCSOLÓK (Railway-változó)
---------
  RIZS_ESZKOZ_BETOLTO=0   az ai_task minden eszközt megkap, a direktíva a teljes (a régi viselkedés, bájtra)
  AI_TASK_KERET_USD=0     nincs keret (a régi viselkedés); alap 0,5 — a Kommandant „mehet”-je, 12-02
A keret a Claude-ból indított feladatra hat (`CLAUDE_HIVOK`: cli-/web-Claus, Feldwebel, Siabot, név nélküli MCP-hívó);
a Kommandant kabinból indított feladata, a cron, a recept és a Pyramid-vita kerete változatlan.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import threading
import unicodedata
from dataclasses import dataclass, field

logger = logging.getLogger("rizs_koltseg")


def _kapcsolo(nev: str) -> bool:
    return (os.environ.get(nev) or "1").strip().lower() not in ("0", "false", "no", "ki", "off")


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _szoveg(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(r.get("text") or "") if isinstance(r, dict) else str(r) for r in content)
    return "" if content is None else str(content)


# ══ 0. A FELADAT KÖRE ══════════════════════════════════════════════════════════════════════════════════════════

#: A Claude-ból indított feladat hívói (`ai_task(assigned_by=…)`); a „unknown” a név nélküli MCP-hívó (Claude-kliens).
CLAUDE_HIVOK = frozenset({"cli-claus", "web-claus", "feldwebel", "siabot", "claude", "unknown", ""})
KERET_ALAP = 0.5
#: az ügynök-szakasz: eddig eszközzel, eddig egyáltalán (a keret arányában); a szintézisé ugyanígy. A határ fölött is
#: jár MINDEN hívónak (ügynöknek, szintetizálónak) EGY záró hívás eszköz nélkül: amit addig gyűjtött, abból ír (a
#: párhuzamos ügynökök egy lépésben átléphetik a sávot — a gyűjtött anyag akkor sem veszhet el).
UGYNOK_ESZKOZ_ARANY, UGYNOK_ARANY = 0.6, 0.85
SZINTEZIS_ESZKOZ_ARANY, SZINTEZIS_ARANY = 0.9, 1.0
#: karakter / token a hívás előzetes becsléséhez — MÉRVE 12-01 06:00 (cron daily_news_brief, 1 hívás): 71 454
#: karakter → 24 343 bemeneti token (DeepSeek-tokenizáló, magyar + JSON)
KAR_PER_TOKEN = 2.94
#: ha a modell ára nem ismert (SiliconFlow-mód): a Kimi K3.1 Pro bemeneti ára, USD / millió token
ALAP_BE_AR = 2.0


@dataclass
class Feladat:
    task_id: int
    szamla: object = None            # llm_kapu.Szamla — a feladat eddigi költése (`.usd`)
    keret: float = 0.0               # 0 = nincs keret
    hivo: str = ""
    szakasz: str = "ugynok"          # ugynok | szintezis
    eszkoz_levett: int = 0           # ennyi hívás ment eszköz nélkül a keret miatt
    elutasitva: int = 0              # ennyi hívás nem indult a keret miatt
    zarok: set = field(default_factory=set)          # a hívók (szakasz + cél), akik a záró hívásukat megkapták
    kategoriak: list = field(default_factory=list)   # a feladatban betöltött / hívott kategóriák (a szintézisnek)

    def koltes(self) -> float:
        try:
            return float(getattr(self.szamla, "usd", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0


_FELADAT: contextvars.ContextVar["Feladat | None"] = contextvars.ContextVar("rizs_feladat", default=None)


def keret_usd() -> float:
    """A feladatonkénti keret (`AI_TASK_KERET_USD`, alap 0,5; 0 vagy „ki” → nincs keret)."""
    nyers = (os.environ.get("AI_TASK_KERET_USD") or "").strip().lower()
    if nyers in ("ki", "off", "nem", "false"):
        return 0.0
    try:
        return max(0.0, float(nyers.replace(",", "."))) if nyers else KERET_ALAP
    except ValueError:
        return KERET_ALAP


def feladat_nyit(task_id: int, szamla, assigned_by: str = "") -> "Feladat | None":
    """Az ai_task köre (a hívó szál/korutin kontextusában). A keret csak Claude-hívónál él. Sosem dob."""
    try:
        hivo = str(assigned_by or "").strip().lower()
        f = Feladat(task_id=int(task_id or 0), szamla=szamla, hivo=hivo,
                    keret=keret_usd() if hivo in CLAUDE_HIVOK else 0.0)
        _FELADAT.set(f)
        return f
    except Exception as e:  # noqa: BLE001
        logger.warning("rizs_koltseg.feladat_nyit: %s", e)
        return None


def szintezis() -> None:
    """A feladat a szintézis-szakaszba lép (más keret-arányok, és a szakasz látja az ügynökök kategóriáit)."""
    f = _FELADAT.get()
    if f is not None:
        f.szakasz = "szintezis"


def aktiv() -> "Feladat | None":
    return _FELADAT.get()


# ══ 1. AZ ESZKÖZ-BETÖLTŐ ═══════════════════════════════════════════════════════════════════════════════════════

BETOLTO_NEV = "eszkoztar"        # a Feldwebelé is ez (bizalom.BELSO_EREDMENY: a nyugta nem adatblokk)
#: mindig betöltve: a rizsrakéták alap-eszközei. MÉRVE (a Railway-napló, 11-23–12-01, 146 hívás): echolot 44,
#: web_search 35, echolot_query 8, web_fetch 6 — a nyitott kutatás (#594 „Gondolatmag-radar”) az Echolot teljes
#: felületével dolgozott; a négy együtt a hívások 64%-a, a sémájuk 3,7 ezer karakter (a 21-é 34,7 ezer).
MAG = ("web_search", "web_fetch", "echolot_query", "echolot")
#: kategória → (egy sor a betöltő leírásába, az eszközök, a szándék-minta ékezet nélkül — a Feldwebel mintáiból)
KATEGORIAK: dict[str, tuple[str, tuple[str, ...], str]] = {
    "bongeszo": ("JS-oldal és anti-bot fal: headless böngésző (`web_scrape`), Brave-keresés és -scrape (robusztus is), "
                 "bejelentkezett munkamenet, több lépéses böngészés — KÖTELEZŐ, ha a web_search / web_fetch "
                 "'JavaScript required', Cloudflare vagy üres oldal választ ad",
                 ("web_scrape", "brave_search", "brave_scrape", "brave_scrape_robust", "brave_login", "brave_action"),
                 r"https?://|www\.|weboldal|honlap|\boldal(on|at|rol|anak)?\b|scrape|cloudflare|javascript|"
                 r"bejelentkez|\blogin|facebook|linkedin|instagram|twitter|kepernyokep|screenshot|sajtokozlemeny|"
                 r"press\s+release|eurostat|\bmnb\b|\becb\b|\bekb\b"),
    "adat": ("statisztika és piac: Yahoo-árfolyam (`statdata_yfinance`), idősor (FRED, Eurostat, KSH, DBnomics), "
             "sorozat-kereső, MNB-árfolyam, és a Makronóm teljes készlete (`makronom`: KSH, EKB, előrejelzés, BÉT, "
             "cégadat, SEC)",
             ("statdata_yfinance", "statdata_fetch", "statdata_search", "statdata_mnb_rates", "makronom"),
             r"kamat|inflaci|\bgdp|munkanelkul|\bfed\b|\bekb\b|\becb\b|\bksh|eurostat|makro|gazdasag|hozam|kotveny|"
             r"statiszti|elorejelz|\bbet\b|\bbux|reszveny|tozsde|arfolyam|deviza|forint|\bhuf\b|\beur\b|\busd\b|"
             r"dollar|ticker|yahoo|\bfred\b|dbnomics|recesszi|konjunktur|adatkozles|idosor|nyersanyag|olajar|"
             r"\bceg(adat|ek)?\b|\bsec\b|arajanlat|piaci"),
    "jog": ("magyar és uniós jogszabály, bírósági és hatósági döntés (`lexonomics`)",
            ("lexonomics",),
            r"\bjog|torveny|rendelet|paragrafus|§|birosag|kuria|alkotmany|hatarozat|vegzes|szerzodes|\bnaih|\bgvh|"
            r"hatosag|birsag|illetek|\bptk\b|\bbtk\b|kozlony|hatalyos|jogszabal"),
    "orvosi": ("gyógyszer, mellékhatás, betegség, PubMed, klinikai vizsgálat (`medical`)",
               ("medical",),
               r"gyogyszer|tunet|\bbeteg|orvos|mellekhatas|klinikai|pubmed|egeszseg|terapi|diagnoz|vakcin"),
    "webmotor": ("a saját webmotorunk (`engine`): keresés, egy oldal tisztán, webhely-térkép, crawl, strukturált "
                 "kinyerés sémára, kutató-ügynök, több lépéses böngészés",
                 ("engine",),
                 r"crawl|kinyer|extract|sitemap|webhely|aloldal|adatgyujt|tablazat\s+az\s+oldal|strukturalt"),
    "dokumentum": ("dokumentum készítése, szerkesztése, átalakítása (`studio`: md → docx/pptx)",
                   ("studio",),
                   r"dokumentum|\bword\b|docx|\bpdf|prezentaci|pptx|\bexcel|xlsx|diasor|tablazat|studio"),
    "utazas": ("repülőjegy, szállás, csomag ára nemzetközi forrásból (`utazas`: Google Flights, Ryanair, Booking, "
               "irodák; `trivago`)",
               ("utazas", "trivago"),
               r"repul|repjegy|jarat|szallas|szalloda|hotel|airbnb|booking|trivago|utazas|utaz(ni|nek|unk|ok)|"
               r"nyaral|csomagut|last\s?minute|all\s?inclusive|ryanair|wizz|-ut\b|\butra\b|repter"),
}
_MINTAK = {k: re.compile(v[2]) for k, v in KATEGORIAK.items()}
_KATEGORIA_SZERINT = {nev: k for k, v in KATEGORIAK.items() for nev in v[1]}
#: a betöltött kategóriák jele a betöltő eredményében (a beszélgetés a betöltés állapota)
JEL = "⟦eszköztár: {}⟧"
_JEL_MINTA = re.compile(r"⟦eszköztár: ([a-z_, ]+)⟧")
#: a hívott eszköz neve a hurkok összefűzött eredmény-szövegében (`[utazas: …]`, `[web_scrape round-2: …]`)
_HIVOTT_MINTA = re.compile(r"(?:^|\n)\[([a-z_]+)(?: round-\d+| \(text-marker\))?:")
#: a feladat szövege eddig tart (utána a hurok eszköz-eredményei vagy az al-agentek anyaga jön)
_FELADAT_VEGE = re.compile(r"\n\s*(?:ELŐZŐ TOOL EREDMÉNYEK|ÖSSZES TOOL EREDMÉNY|Tool eredmények|AGENT EREDMÉNYEK)|"
                           r"AGENT EREDMÉNYEK:")
SZANDEK_MAX_KAR = 6000
#: ELŐTÖLTÉS, MÉRÉSRE SZABVA (12-02): 11-23 és 12-01 között a rizsrakéták 146 eszközhívása mind a MAG-ba és az
#: `utazas`-ba esett (utazas 46, echolot 44, web_search 35, echolot_query 8, trivago 7, web_fetch 6); a többi 15
#: eszköz sémája minden hívással ment, és egyszer sem kellett. Egy kategória cipelése minden körben drágább, mint egyszer
#: betölteni (a Bari-úton az `adat` ~2,2 ezer token × 13 hívás ≈ 1,4 teljes kör), ezért csak az erős jel tölt elő: a
#: kategóriának legalább ELOTOLT_MIN különböző kulcsszava, és legfeljebb ELOTOLT_MAX kategória (a legtöbb találatú).
ELOTOLT_MIN = 2
ELOTOLT_MAX = 2


def szandek(szoveg: str) -> list[str]:
    """A feladat szövegéből (LLM nélkül, ékezet nélkül) az előtöltendő kategóriák, állandó sorrendben."""
    s = _ekezet_nelkul(szoveg)[:SZANDEK_MAX_KAR]
    talalat = {k: len({m.group(0) for m in _MINTAK[k].finditer(s)}) for k in KATEGORIAK}
    jo = sorted((k for k, n in talalat.items() if n >= ELOTOLT_MIN), key=lambda k: -talalat[k])[:ELOTOLT_MAX]
    return [k for k in KATEGORIAK if k in jo]


def _feladat_szovege(messages: list) -> str:
    """Az utolsó user-üzenet feladat-része (a hurok eredmény-blokkja előtt)."""
    for m in reversed(messages or []):
        if isinstance(m, dict) and m.get("role") == "user":
            t = _szoveg(m.get("content"))
            v = _FELADAT_VEGE.search(t)
            return t[:v.start()] if v else t
    return ""


def betoltott(messages: list) -> list[str]:
    """A beszélgetésben betöltött (jel) vagy hívott eszközök kategóriái, az első előfordulás sorrendjében."""
    ki: list[str] = []

    def tesz(k):
        if k in KATEGORIAK and k not in ki:
            ki.append(k)
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        t = _szoveg(m.get("content"))
        for talalat in _JEL_MINTA.findall(t):
            for k in talalat.split(","):
                tesz(k.strip())
        if m.get("role") in ("user", "tool"):
            for nev in _HIVOTT_MINTA.findall(t):
                tesz(_KATEGORIA_SZERINT.get(nev))
        for tc in m.get("tool_calls") or []:
            if isinstance(tc, dict):
                tesz(_KATEGORIA_SZERINT.get(str((tc.get("function") or {}).get("name") or "")))
    return ki


def betolto_def() -> dict:
    """A betöltő eszköz (OpenAI-alak). Állandó szöveg — a cache-előtag része."""
    sorok = "\n".join(f"- {k}: {v[0]}" for k, v in KATEGORIAK.items())
    return {"type": "function", "function": {
        "name": BETOLTO_NEV,
        "description": ("Eszköztár — a további eszközeid betöltése kategóriánként. A betöltött kategória eszközei a "
                        "KÖVETKEZŐ lépéstől hívhatók; a válasszal a kategória útmutatója is megjön. Ami ehhez a "
                        f"feladathoz valószínűleg kell, az már be van töltve. Kategóriák:\n{sorok}"),
        "parameters": {"type": "object", "properties": {
            "kategoriak": {"type": "array", "items": {"type": "string", "enum": list(KATEGORIAK)},
                           "description": "a betöltendő kategóriák"}},
            "required": ["kategoriak"]},
    }}


# ── a direktíva: a teljes (server.SUBAGENT_TOOLS_DIRECTIVE) → karcsú mag + kategória-útmutatók, SOROKRA bontva ──

#: sor eleje → kategóriák; ami nem illeszkedik, a karcsú magban marad (így a direktíva bővítése sem vész el)
_SOR_KATEGORIA: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("- **`web_scrape`**", ("bongeszo",)),
    ("**Brave-MCP anti-bot", ("bongeszo",)),
    ("- **`brave_", ("bongeszo",)),
    ("## ANTI-BOT FALLBACK", ("bongeszo",)),
    ("Ha `web_search` vagy `web_scrape` eredménye", ("bongeszo",)),
    ("**StatData", ("adat",)),
    ("- **`statdata_", ("adat",)),
    ("## KÖTELEZŐ TOOL-HÍVÁS", ("adat",)),
    ("Ha a feladat KONKRÉT series-id", ("adat",)),
    ("**A saját szolgáltatásaink**", ("adat", "jog", "orvosi", "webmotor", "dokumentum")),
    ("- **`lexonomics`**", ("jog",)),
    ("- **`medical`**", ("orvosi",)),
    ("- **`makronom`**", ("adat",)),
    ("- **`engine`**", ("webmotor",)),
    ("- **`studio`**", ("dokumentum",)),
)
KARCSU_BETOLTO = (
    "\n**Eszköztár (`eszkoztar`)** — a fenti alap-eszközökön túl minden további eszközöd egy betöltésnyire van: "
    "`eszkoztar(kategoriak=[…])`, és a kategória eszközei a KÖVETKEZŐ lépéstől hívhatók, az útmutatójukkal együtt. "
    "Ami ehhez a feladathoz valószínűleg kell, az már be van töltve (az eszközlistádban látod). Kategóriák: "
    + ", ".join(KATEGORIAK) + ". Ha a web_search / web_fetch anti-bot falba ütközik (JavaScript required, "
    "Cloudflare, üres oldal), a `bongeszo` betöltése KÖTELEZŐ; számadathoz az `adat`, jogi kérdéshez a `jog`.\n")

_DIREKTIVA = {"teljes": "", "karcsu": "", "utmutato": {}}
_ZAR = threading.Lock()


def direktiva_bejegyez(teljes: str) -> None:
    """A server a teljes eszköz-direktívát egyszer bejegyzi (import után); ebből készül a karcsú mag és az
    útmutatók, soronként, szó szerint. Sosem dob."""
    try:
        mag: list[str] = []
        ut: dict[str, list[str]] = {k: [] for k in KATEGORIAK}
        for sor in str(teljes or "").split("\n"):
            kat = next((k for elotag, k in _SOR_KATEGORIA if sor.startswith(elotag)), None)
            if kat is None:
                mag.append(sor)
            else:
                for k in kat:
                    ut[k].append(sor)
        karcsu = re.sub(r"\n{3,}", "\n\n", "\n".join(mag)).rstrip("\n") + "\n" + KARCSU_BETOLTO
        with _ZAR:
            _DIREKTIVA.update({"teljes": str(teljes or ""), "karcsu": karcsu,
                               "utmutato": {k: "\n".join(v).strip() for k, v in ut.items() if v}})
    except Exception as e:  # noqa: BLE001
        logger.warning("rizs_koltseg.direktiva_bejegyez: %s", e)


def utmutato(kategoria: str) -> str:
    return _DIREKTIVA["utmutato"].get(kategoria, "")


def karcsu_direktiva() -> str:
    return _DIREKTIVA["karcsu"]


def betolt(args) -> str:
    """A betöltő végrehajtója: a jel + a betöltött eszközök + a kategóriák útmutatója (a direktíva soraiból)."""
    args = args if isinstance(args, dict) else {}
    kert = args.get("kategoriak") if args.get("kategoriak") is not None else args.get("kategoria")
    if isinstance(kert, str):
        kert = [k for k in re.split(r"[,\s]+", kert) if k]
    kert = [str(k).strip().lower() for k in (kert or []) if str(k).strip()]
    jo = [k for k in KATEGORIAK if k in kert]
    rossz = [k for k in kert if k not in KATEGORIAK]
    if not jo:
        return json.dumps({"error": "ismeretlen kategória" if rossz else "adj meg kategóriát",
                           "kategoriak": list(KATEGORIAK)}, ensure_ascii=False)
    _meres("betoltes", jo)
    f = _FELADAT.get()
    if f is not None:
        for k in jo:
            if k not in f.kategoriak:
                f.kategoriak.append(k)
    eszkozok = [n for k in jo for n in KATEGORIAK[k][1]]
    reszek = [JEL.format(", ".join(jo)) + " Betöltve — a következő lépéstől hívhatod: " + ", ".join(eszkozok) + "."]
    if rossz:
        reszek.append(f"Ismeretlen kategória (kimaradt): {', '.join(rossz)}. A lista: {', '.join(KATEGORIAK)}.")
    for k in jo:
        u = utmutato(k)
        if u:
            reszek.append(u)
    return "\n\n".join(reszek)


def _nev(t) -> str:
    return str(((t or {}).get("function") or {}).get("name") or (t or {}).get("name") or "") if isinstance(t, dict) \
        else ""


def szukit(payload: dict) -> dict:
    """Az ai_task-kérés eszközlistája: MAG + betöltő + az előtöltött, betöltött, hívott kategóriák (a lista végén,
    állandó sorrendben); a direktíva a karcsú változat. Feladaton kívül, kikapcsolva vagy eszköz nélkül VÁLTOZATLAN
    (ugyanaz az objektum). Sosem dob."""
    try:
        f = _FELADAT.get()
        tools = payload.get("tools") if isinstance(payload, dict) else None
        if f is None or not tools or not _kapcsolo("RIZS_ESZKOZ_BETOLTO"):
            return payload
        nevek = [_nev(t) for t in tools]
        if not any(n in _KATEGORIA_SZERINT for n in nevek):
            return payload                      # nem a rizsrakéták készlete
        uzenetek = payload.get("messages") or []
        aktiv = szandek(_feladat_szovege(uzenetek))
        for k in betoltott(uzenetek) + (list(f.kategoriak) if f.szakasz == "szintezis" else []):
            if k not in aktiv:
                aktiv.append(k)
        if f.szakasz != "szintezis":
            for k in betoltott(uzenetek):
                if k not in f.kategoriak:
                    f.kategoriak.append(k)
        alap = [t for t, n in zip(tools, nevek) if n not in _KATEGORIA_SZERINT and n != BETOLTO_NEV]
        szerint = {n: t for t, n in zip(tools, nevek) if n in _KATEGORIA_SZERINT}
        tobbi = [szerint[n] for k in aktiv for n in KATEGORIAK[k][1] if n in szerint]
        uj = alap + [betolto_def()] + tobbi
        p = dict(payload)
        p["tools"] = uj
        teljes, karcsu = _DIREKTIVA["teljes"], _DIREKTIVA["karcsu"]
        if teljes and karcsu:
            p["messages"] = [({**m, "content": m["content"].replace(teljes, karcsu)}
                              if isinstance(m, dict) and m.get("role") == "system" and isinstance(m.get("content"), str)
                              and teljes in m["content"] else m) for m in uzenetek]
        elotte = len(json.dumps(tools, ensure_ascii=False, default=str)) + sum(
            len(_szoveg(m.get("content"))) for m in uzenetek if isinstance(m, dict) and m.get("role") == "system")
        utana = len(json.dumps(uj, ensure_ascii=False, default=str)) + sum(
            len(_szoveg(m.get("content"))) for m in p["messages"] if isinstance(m, dict) and m.get("role") == "system")
        _meres("szukites", (elotte, utana))
        return p
    except Exception as e:  # noqa: BLE001 — a horog hibája nem állíthatja meg a hívást: akkor a teljes lista megy
        logger.warning("rizs_koltseg.szukit: %s", e)
        return payload


# ══ 2. A KERET ═════════════════════════════════════════════════════════════════════════════════════════════════

KERET_ZARO = ("[A feladat költségkerete (${keret:.2f}) a végéhez ért: eszközt már nem hívhatsz. MOST írd meg a "
              "végleges, teljes választ abból, ami az eddigi anyagban megvan. Ami hiányzik, azt nevezd meg igazolt "
              "hiányként (mit néztél meg). Szándékot ne írj, engedélyt ne kérj.]")


def _becsles(payload: dict) -> float:
    """A hívás bemenetének előzetes ára (USD), gyorsítótár nélkül számolva — a keret felső becslése."""
    kar = sum(len(_szoveg(m.get("content"))) for m in payload.get("messages") or [] if isinstance(m, dict))
    kar += len(json.dumps(payload.get("tools") or [], ensure_ascii=False, default=str))
    ar = None
    try:
        import szolgaltato
        ar = szolgaltato.ar(str(payload.get("model") or ""))
    except Exception:  # noqa: BLE001
        ar = None
    be = float(ar[0]) if ar else ALAP_BE_AR
    return kar / KAR_PER_TOKEN * be / 1e6


def _eszkoz_nelkul(payload: dict, keret: float) -> dict:
    p = {k: v for k, v in payload.items() if k not in ("tools", "tool_choice", "parallel_tool_calls")}
    p["messages"] = list(payload.get("messages") or []) + [{"role": "user", "content": KERET_ZARO.format(keret=keret)}]
    return p


_KOR_SZAM = re.compile(r"/round\d+$")


def _hivo_kulcs(f: Feladat, purpose: str) -> str:
    """A hívó (ügynök vagy szintetizáló) a záró híváshoz: szakasz + a cél körszám nélkül (`…/round3` → `…`)."""
    cel = _KOR_SZAM.sub("", str(purpose or "?"))
    return f"{f.szakasz}:{cel}"


def _keret(f: Feladat, payload: dict, purpose: str = "") -> tuple[dict, dict | None]:
    if f.keret <= 0:
        return payload, None
    koltes = f.koltes() + _becsles(payload)
    eszk, hatar = ((UGYNOK_ESZKOZ_ARANY, UGYNOK_ARANY) if f.szakasz != "szintezis"
                   else (SZINTEZIS_ESZKOZ_ARANY, SZINTEZIS_ARANY))
    if koltes < f.keret * eszk:
        return payload, None
    kulcs = _hivo_kulcs(f, purpose)
    if kulcs not in f.zarok:
        # a hívó ZÁRÓ hívása (a feladat-ügynök mintája): eszköz nélkül, a záró kéréssel — a gyűjtött anyagból ír
        f.zarok.add(kulcs)
        if payload.get("tools"):
            f.eszkoz_levett += 1
        _jel(f)
        return _eszkoz_nelkul(payload, f.keret), None
    if koltes < f.keret * hatar:
        if payload.get("tools"):                # a záró hívás után sincs több eszközkör
            f.eszkoz_levett += 1
            _jel(f)
            return _eszkoz_nelkul(payload, f.keret), None
        return payload, None
    f.elutasitva += 1
    _jel(f)
    logger.info("ai_task #%s: a keret elfogyott ($%.3f / $%.2f, %s) — a hívás nem indul", f.task_id, f.koltes(),
                f.keret, kulcs)
    return payload, {"code": "keret_elfogyott", "provider": "keret",
                     "message": f"a feladat kerete elfogyott (${f.koltes():.3f} / ${f.keret:.2f}) — megállás, "
                                f"nem hiba; a hívás nem indult"}


def _jel(f: Feladat) -> None:
    try:
        import nyom
        nyom.jel("ai_task_keret", {"keret": f.keret, "koltes": round(f.koltes(), 4), "eszkoz_nelkul": f.eszkoz_levett,
                                   "elutasitva": f.elutasitva, "zaro": sorted(f.zarok)})
    except Exception:  # noqa: BLE001
        pass
    _meres("keret", f.task_id)


def kapu(payload: dict, purpose: str = "") -> tuple[dict, dict | None]:
    """A közös tölcsér (`server.sf_chat`) elején: (a kérés, ahogy mehet; hiba, ha a keret miatt nem indul).
    Feladaton kívül a kérés változatlan. SOHA nem dob."""
    try:
        f = _FELADAT.get()
        if f is None or not isinstance(payload, dict):
            return payload, None
        p, hiba = _keret(f, payload, purpose)
        if hiba:
            return payload, hiba
        return szukit(p), None
    except Exception as e:  # noqa: BLE001
        logger.warning("rizs_koltseg.kapu (%s): %s", purpose, e)
        return payload, None


def keret_jegyzet(szoveg: str) -> str:
    """A feladat jelentésének (a szintézisnek) kimondott keret-sora, ha a keret megállította a munkát; különben a
    szöveg változatlan."""
    f = _FELADAT.get()
    if f is None or f.keret <= 0 or not (f.eszkoz_levett or f.elutasitva or f.zarok):
        return szoveg
    reszek = [f"KERET ELFOGYOTT — megállás, nem hiba: a feladat ${f.keret:.2f}-os keretéből ${f.koltes():.3f} ment el"]
    if f.eszkoz_levett:
        reszek.append(f"{f.eszkoz_levett} hívás már eszköz nélkül ment (a kutatás a keret "
                      f"{int(UGYNOK_ESZKOZ_ARANY * 100)}%-ánál leállt)")
    if f.elutasitva:
        reszek.append(f"{f.elutasitva} hívás nem indult el")
    if any(k.startswith("szintezis:") for k in f.zarok):
        reszek.append("a szintézis a tartalékból készült, eszköz nélkül")
    return f"{szoveg}\n_[{'; '.join(reszek)}. Ami hiányzik, a fenti szöveg igazolt hiányként mondja ki. A keret: " \
           f"AI_TASK_KERET_USD.]_"


# ══ 3. A ZÁRÓ KÖR (a körplafon a munka közepén) ════════════════════════════════════════════════════════════════

ZARO_KOR_KERES = ("Ez az utolsó lépésed: az eszközköreid elfogytak, eszközt már nem hívhatsz. MOST írd meg a "
                  "végleges, teljes választ abból, ami az eddigi eszközeredményekben megvan. Ami hiányzik, azt nevezd "
                  "meg igazolt hiányként (mit néztél meg). Szándékot („most lekérem…”) ne írj, engedélyt ne kérj.")


def zaro_kor(messages: list) -> list:
    """A `_run_agent_with_tools` utolsó, eszköz nélküli körének üzenetei: a záró kéréssel (a hívó listája változatlan)."""
    return list(messages or []) + [{"role": "user", "content": ZARO_KOR_KERES}]


# ══ 4. MÉRÉS ═══════════════════════════════════════════════════════════════════════════════════════════════════

_MERES: dict = {"szukites": 0, "kar_elotte": 0, "kar_utana": 0, "betoltes": {}, "keret": 0}


def _meres(mi: str, ertek) -> None:
    try:
        with _ZAR:
            if mi == "szukites":
                _MERES["szukites"] += 1
                _MERES["kar_elotte"] += int(ertek[0])
                _MERES["kar_utana"] += int(ertek[1])
            elif mi == "betoltes":
                for k in ertek:
                    _MERES["betoltes"][k] = _MERES["betoltes"].get(k, 0) + 1
            elif mi == "keret":
                _MERES["keret"] += 1
    except Exception:  # noqa: BLE001
        pass


def osszesito() -> dict:
    """A folyamat indulása óta: hány ai_task-hívás ment szűkítve, a rendszerszöveg + eszközlista karaktere előtte és
    utána, a betöltések kategóriánként, a keret-események, és a kapcsolók."""
    with _ZAR:
        m = json.loads(json.dumps(_MERES))
    m["kapcsolok"] = {"RIZS_ESZKOZ_BETOLTO": _kapcsolo("RIZS_ESZKOZ_BETOLTO"), "AI_TASK_KERET_USD": keret_usd()}
    return m


def alaphelyzet() -> None:
    """A mérés törlése (a tesztsornak)."""
    with _ZAR:
        _MERES.update({"szukites": 0, "kar_elotte": 0, "kar_utana": 0, "betoltes": {}, "keret": 0})
