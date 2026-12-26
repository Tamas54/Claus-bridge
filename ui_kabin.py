"""Bridge UI v2 — „kabinüveg” (2026-11-22): chat-központú munkafelület a Kommandantnak a `/app` úton.

A Kommandant (11-22): „ezt kéne az openbot és grokbot szerű felhasználási felületre frissíteni.” Korábban: „én szóban
akarom elmondani neki, hogy mi a parancs - nem akarok ilyen / parancsokat”, és „nem akarok új telegrammot … Működjön.”
Ez a felület a későbbi OpenBot-testig (Operation Umbau, F6 SIA skin) a SIA kabinüvege: a régi `/dashboard` utódja.

Mi van itt (a statikus kliens a `static/app/` alatt, build-lépés nélkül):
  1. BELÉPÉS jelszó nélkül, Telegrammal. A belépőlapon a „Belépőlink a Telegramodra” gomb a Kommandant chatjére
     (TELEGRAM_CHAT_ID) küld egy egyszer használatos, 10 percig érvényes linket ÉS egy 6 jegyű kódot. A link
     állapotmentes aláírt token (lejárat + véletlen + HMAC), a felhasználtságot memóriában tartjuk (újraindulás után
     a még le nem járt link egyszer újra élhet — 10 perces ablak, vállalt). A kód az iPhone kezdőképernyős
     alkalmazásának kell: ott a PWA-nak SAJÁT sütitára van, a Telegramból megnyitott link nem abba lép be.
     Kulcs: sha256("ui:" + bot token), mint a `faber_relay.kulcs`, más előtaggal — új titok nem kell, és a
     link- meg a süti-aláírás külön tartományban van („link|…”, „suti|…”), egyik nem használható a másik helyett.
  2. MUNKAMENET: aláírt, httpOnly, Secure, SameSite=Strict süti 30 napra. Minden `/api/ui/*` csak vele megy (401).
     A SameSite=Strict a CSRF ellen is véd: idegen oldalról indított kérés nem viszi a sütit.
  3. BESZÉLGETÉS ugyanazzal az aggyal, mint a Telegram (`deps["asszisztens"]` = `server._asszisztens_kor`): a kör
     háttérfeladatként fut, a kliens a kör állapotát kérdezi (gépelésjelző, élő eszközhívás-kártyák). Közös előzmény
     a Telegrammal: ugyanaz a `telegram_history` (chat_id) és ugyanaz a `messages` tábla.
  4. JÓVÁHAGYÁS: a Faber kérelmei (`faber:kapu` / `faber:esemeny`, lásd `faber_kartyak`) és a Bridge
     `action_drafts`-ai; a döntés hitelesített POST, a Faber felé `faber_relay.tovabbit(..., "gomb", ...)`. A
     tweet-tervezet (2026-11-23) a teljes szövegével és az X szerinti karakterszámával jön; a Jóváhagyom ott posztol
     (`draft_dont` → `twitter_poszt.dont`), az Elvetem nem. A 🐗 HOG-kártya (2026-11-23, hog.py) az oldal címével,
     a kártya-főcímmel, az elemzéssel és a tényekkel (összecsukva), a tweet-szöveggel és a móddal; a Jóváhagyom előbb az
     ÁLLANDÓ oldalt teszi ki (`hog_publish`), aztán a tweetet (`hog.dont`).
  5. MUNKAPAD: friss események (feladatok, viták, briefek) és az LLM-költés (`llm_kapu.allapot()`).
  6. FELADAT-ÜGYNÖKÖK (2026-11-23, feladat_ugynok.py): a bal sávban a fix ügynökök alatt, dinamikusan; mindegyiknek
     saját ablaka (`ugynok:<id>`: a futások naplója a messages táblából — a ténylegesen futott modell, költés, viták,
     utasítások), „+ Új ügynök” és „Szerkeszt” (modell, extra prompt, vitapartnerek, utasíthat), „Futtasd most”,
     „Leállít”, „Újraindít”, „Megszüntet” — hitelesített POST-ok, ugyanazon a belépőn, mint a Feldwebel `ugynok` eszköze.
     11-23: „Új utasítás az ügynöknek…” mező — egy azonnali futás a Kommandant utasításával (a lap tetején), az állandó
     feladat érintetlen; az átiratban az ő buborékja, utána a futás eredménye (`api_ugynok_utasitas`).
  7. KÖZÖS FELADATOK (2026-11-23, lásd 9/0): a munkapadon az `ai_task` feladatai (Kimi + DeepSeek + GLM + szintézis)
     beszédes állapottal („2/3 ügynök kész”, „összefoglaló készül”, „kész”, „hibás”); kattintásra a leírás, a
     válaszok a modellel, a szintézis, a DOCX — és hozzászólás, amiből folytató feladat indul ugyanazon az úton.
  8. NYOM ÉS TANULÓ (2026-11-29, Opus-prompt 01): a webes kör azonosítója a kör nyomának (`nyom.py`) `kor_id`-je
     (`Kimenet.kor_id`, `beszelgetes = "kabin:<ügynök>"`). A lezárt kör válasza alatt 👍 / 👎: hitelesített POST
     (`/api/ui/nyom/jel`) → `nyom.nyomtar().visszajelez(kor_id, ±1)`; a második jel felülírja az elsőt. A munkapadon
     a „Tanuló” kártya (`tanulo_bekotes.kabin_allapot()`): mód, nyomok, a kézi táblától való eltérések — csak
     olvasás; az élesítés a Kommandant döntése, nem a kártyáé.

  9. ELJÁRÁSOK (2026-11-29, Opus-prompt 04, eljaras_bekotes.py): a bal sáv „Eljárások” sora (bíbor jelvény: a
     jóváhagyásra váró felfedezett eljárások és az elavultak), a lapon az útmutatók, a megtanult eljárások (törzs,
     szerkesztés — a Kommandant mentése zárolja az ügynök elől —, előző verzió, törlés, „elavult”) és a jelölt-kártyák.

  10. CSATORNÁK ÉS ADATFORRÁSOK (2026-11-29, Opus-prompt 05): a munkapad „Csatornák” kártyája (`csatorna_bekotes.
     kabin_allapot()`: él / kimaradt és miért / eldobott üzenetek, mi hiányzik és mi a teendő), és a bal sáv
     „Adatforrások” lapja (`adat_bekotes.kabin_allapot()`: forrásonként a dokumentumszám, az utolsó szinkron, a hiba,
     Csatlakoztatás / Leválasztás). Az OAuth-link CSAK a hitelesített válaszba kerül; a visszahívás
     (`/api/ui/adat/visszahivas`) a `state`-tel hitelesít (a SameSite=Strict süti a szolgáltató átirányításával nem
     jön át), ezért nincs az `API_UTAK` (süti-kapu) között.

  11. SZOLGÁLTATÁSOK (2026-11-29, Opus-prompt 07/C, mcp_bekotes.py): a bal sáv „Szolgáltatások” lapja — MCP-szerver
     felvétele (a token és az URL csak titkosítva a tárba), eszköz olvasónak jelölése, eszközlista frissítése,
     leválasztás. A Kommandant keze: a Bridge a beszélgetésben csak linket ad ide (`/app/?nezet=szolgaltatasok`).

  12. ELŐKÉSZÍTÉS (2026-11-29, Opus-prompt 08/A, elokeszites.py): a bal sáv „Előkészítés” lapja — az ügyek (a kész
     tervezet, a bizonyíték linkjei, határidő, állapot, a teendő a kapu ítéletével), a mód, a keret, a csendes órák, a
     mérés. Gombok: „Megnyitom” (arany), „Halaszd”, „Nem kell”, „Kevesebb ilyet”, „Kész”. A döntésre váró (nyitott,
     még meg nem nyitott) ügy bíbor számláló. Az értesítés linkje ide visz (`/app/?nezet=elokeszites&ugy=<id>`).

  13. FELADAT-FŐKÖNYV (2026-11-30, Opus-prompt 08/B, feladat_fokonyv.py): a munkapad „Feladatok” blokkja a főkönyvből
     olvas (a Postgres `feladat` tábla): állapot (dolgozik / rád vár — bíbor / kész / leállítva), a lépések, a
     teljesülési feltétel, a kérdés, az eredmény; „Válasz” (arany) és „Leállít”. A feladat üzenetei (`feladat:<id>`
     küldő) a beszélgetés ablakában, ahonnan a feladat indult, a saját „Válasz” gombjukkal. A feladat linkje:
     `/app/?nezet=feladatok&feladat=<id>`.

  14. LEJÁRATOK (2026-11-30, Opus-prompt 12/2, irattar.py): a bal sáv „Lejáratok” lapja — az iratokból kiolvasott
     lejáratok dátum szerint (típus, forrásirat linkkel, az idézet és a környezete, bizonyosság, emlékeztető, állapot),
     és az átnézett iratok (mit talált, mit szűrt ki és miért). A kérdés (nem biztos) bíbor: „Jó a dátum” (arany), „Más
     a dátum”, „Nem lejárat”. A naptár-javaslat bíbor: „Beírom a naptárba” (arany) a meglévő `draft_dont` úton
     (`action_draft_decide`), „Nem kell”. A jelvény a döntésre váró lejáratok száma. Link: `/app/?nezet=lejaratok`.

  16. FÜL (2026-11-30, Opus-prompt 12/7, ful.py): a bal sáv „Fül” lapja — a „Felvétel” gomb (arany) a böngésző
     mikrofonjával, CSAK a gomb megnyomására; amíg megy, a lap tetején jól látható jelzés áll (● FELVÉTEL, idő,
     Leállítás). A felvétel 5 perces darabokban, 3 mp átfedéssel töltődik fel. A „Hangfájl feltöltése” előtt a hossz, az
     átíró és az ára kimondva. A felvételek listája, és helyben olvasható átirat (időbélyeggel), teendő-javaslatok
     (idézettel; a jóváhagyás a munkapadon), résztvevők, tudásbázis-állapot. Link: `/app/?nezet=ful&felvetel=3`.
     A CSP `media-src 'self' blob:` — a feltöltendő fájl hosszát a böngésző a saját `blob:` címéről olvassa.

  15. EMBEREK (2026-11-30, Opus-prompt 12/6, emberek.py): a bal sáv „Emberek” lapja — a személyek (azonosítók, utolsó
     kapcsolat forrással és időponttal, következő találkozó, az azonos nevű KÜLÖN személy), a nyitott ígéretek mindkét
     irányban (idézettel, forrással, határidővel), ki vár tőled választ, és a közelgő találkozók előzménye (az
     előkészítő ügyei). Bíbor, ami döntésre vár: az egyezési kérdés („Ugyanaz” arany / „Külön személy”) és a nem biztos
     ígéret („Igen, ígéret” arany / „Nem ígéret”). A jelvény ezek száma. Üzenetet nem küld. Link: `/app/?nezet=emberek`.

  17. ÜGYEK (2026-11-30, Opus-prompt 14, ugyvivo.py): a bal sáv „Ügyek” lapja — ügyenként az állapot-mondat, a létra
     (hol tartunk, mi jön, mikor), a jogi tartalom forrással (vagy kimondva: „a jogi határidőt nem tudtam
     megállapítani”), a lépések tervezetei (árnyékban: mi ment volna ki), az időrend a Tanú-hivatkozásokkal, a nyitott
     kérdés gombokkal (Folytasd · Engedélyezem ezt a lépést · Elfogadom · Lezárom · Megtettem magam), az előre
     megengedett lépésfajták kapcsolói (levél / telefon / űrlap; a külső fórum és a fizetés nem választható), a
     dosszié helyben és Word-másolatban, a Tanú láncellenőrzése. A megnyitásra váró tervezet is itt áll („Megnyitom”
     arany). Bíbor, ami a Kommandant döntésére vár. Minden döntés a bizalmi kapun át. Link: `/app/?nezet=ugyek&ugy=3`.

A link címe SOSEM a kérés Host-fejlécéből jön (azzal bárki a saját domainjére irányíthatná a Kommandantnak küldött
tokent): `BRIDGE_PUBLIC_URL`, különben `https://$RAILWAY_PUBLIC_DOMAIN`; Host-ból csak helyi gépen (localhost).

Tárolás: HÁZI SZABÁLY — új tábla nincs. Minden a meglévő `messages`, `tasks`, `discussions`, `action_drafts`,
`briefs`, `heartbeats` táblákból jön, a közös `get_db()`-n át; az `ai_tasks` / `ai_task_results` táblát csak olvassuk
(a hozzászólás új feladatát az `ai_task` eszköz írja, nem a kabin). A nyom és a tanuló a Postgresben él (`pgtar`, a
`nyom.nyomtar()` és a `tanulo_bekotes` tárján át), nem a régi sqlite-magban.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import pathlib
import re
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

import bizalom
import cimzett
import faber_kezbesites
import faber_relay
import feladat_ugynok
import kezdemenyezes      # 12-02 (Hermes 3. hullám): a Javaslatok és az Incidensek kártyája
import kimenet as kimenet_mod
import hog
import kozles_figyelo
import openui_bekotes
import twitter_poszt

logger = logging.getLogger("ui_kabin")

ELOTAG = "ui:"
LINK_ERVENY = 10 * 60
SUTI_ERVENY = 30 * 24 * 3600
SUTI_NEV = "bridge_kabin"
KOD_PROBA = 5
STATIC_DIR = pathlib.Path(__file__).parent / "static" / "app"

#: A kliensnek kiszolgált fájlok — FEHÉRLISTA (útvonal-bejárás ellen), típussal.
FAJLOK = {
    "app.js": "text/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "diktalas.js": "text/javascript; charset=utf-8",
    "utazas.js": "text/javascript; charset=utf-8",        # 12-01: az Utazás nézet
    "memoria.js": "text/javascript; charset=utf-8",       # 12-02: a Memória nézet (Hermes h1, memoria_kabin.py)
    "javaslatok.js": "text/javascript; charset=utf-8",    # 12-02: a Javaslatok és az Incidensek kártyája
    "skillek.js": "text/javascript; charset=utf-8",       # 12-02: skill-napló, zár, kitűzés, archívum (skill_kabin.py)
    "attekintes.js": "text/javascript; charset=utf-8",    # 12-12: az Áttekintés nézet (kabin_attekintes.py)
    "belepes.js": "text/javascript; charset=utf-8",
    "sw.js": "text/javascript; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "ikon.svg": "image/svg+xml",
    "ikon-192.png": "image/png",
    "ikon-512.png": "image/png",
    "ikon-maskable-512.png": "image/png",
    "atkinson-next.woff2": "font/woff2",       # a skin betűje (Atkinson Hyperlegible Next, OFL), helyből
    # 12-02: az OpenUI-felület (openui_bekotes.py): a rajzoló és a felsőbb lang-core előre buildelt bundle-je (MIT)
    "openui.js": "text/javascript; charset=utf-8",
    "openui/openui-lang.min.js": "text/javascript; charset=utf-8",
}

#: A felület ügynökei: azonosító → (név, szerep). A `feldwebel` a fő asszisztens (a Telegram-agy).
UGYNOKOK = {
    "feldwebel": ("Claus · Feldwebel", "fő asszisztens — Telegrammal közös"),
    # 11-30: a Kommandant hadnagya (leutnant.py) — a Feldwebel gépezetével, saját előzménnyel, csak Claude (Sonnet)
    "leutnant": ("Leutnant", "hadnagy, általános feladatokra · Sonnet"),
    # 11-30: az ügygazda (coordinator.py) — amit átadtak, végigviszi és egyszer jelent; csak Claude (Sonnet)
    "coordinator": ("Coordinator", "ügygazda: végigviszi, egyszer jelent · Sonnet"),
    "kimi": ("Kimi", "kutató, elemző · 256k"),
    "deepseek": ("DeepSeek", "gyors gondolkodás, kritikus"),
    "glm5": (__import__("szolgaltato").glm53_nev(), "kódoló, eszközhasználó"),     # 12-06: a GLM-5.3 helyén az Ergo
    "faber": ("Faber", "tanít: új képesség a saját alkalmazásainkba"),
}
LLM_UGYNOKOK = ("kimi", "deepseek", "glm5")
#: Ezeknek az ablakában a Kommandant szövege megszólítással megy az asszisztenshez (`@kimi …`, `@leutnant …`): a
#: szerver erről ismeri fel, kinek szól, és a kabin előzménye is erről teszi a saját ablakába.
CIMZETT_ABLAKOK = LLM_UGYNOKOK + tuple(cimzett.CLAUDE_UGYNOKOK)
#: Ezek köre az asszisztensen át fut, és nyomot hagy (`nyom.kor`): a válaszukra jár 👍 / 👎. A Faber-ablak köre a
#: Fabernek továbbít, nem válaszol — nincs mit minősíteni.
JELEZHETO_UGYNOKOK = tuple(u for u in UGYNOKOK if u != "faber")
#: A Faber-kérelem állapotai, amelyekben még döntésre vár (a Faber-oldal ezek egyikét írja, vagy semmit).
VARO_ALLAPOTOK = {"var", "vár", "varakozik", "jovahagyasra_var", "jóváhagyásra vár", "kapu", "pending", "uj", "új"}

_DEPS: dict = {}
_ZAR = threading.Lock()
_FELHASZNALT: dict[str, float] = {}           # link-nonce → lejárat
_KODOK: dict[str, dict] = {}                  # kérés-azonosító → {"kod", "lejar", "proba"}
_LINK_KERESEK: deque = deque(maxlen=64)       # a linkkérések ideje (fojtás)
_KOROK: dict[str, dict] = {}                  # kör-azonosító → kör (webes beszélgetési kör)


def _most() -> float:
    return time.time()


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ══ 1. ALÁÍRÁS: link és süti ═════════════════════════════════════════════

def kulcs(token: str) -> bytes | None:
    return hashlib.sha256((ELOTAG + token).encode()).digest() if token else None


def _alair(k: bytes, tartomany: str, torzs: str) -> str:
    return hmac.new(k, f"{tartomany}|{torzs}".encode(), hashlib.sha256).hexdigest()


def _token(k: bytes, tartomany: str, ervenyes_s: int, most: float | None = None) -> str:
    lejar = int((most if most is not None else _most()) + ervenyes_s)
    torzs = f"{lejar}.{secrets.token_urlsafe(12)}"
    return f"{torzs}.{_alair(k, tartomany, torzs)}"


def _ellenoriz(k: bytes | None, tartomany: str, token: str, most: float | None = None) -> tuple[int, str] | None:
    """Érvényes aláírásnál és le nem járt tokennél (lejárat, nonce), különben None."""
    if not k or not token or len(token) > 300:
        return None
    try:
        lejar_s, nonce, sig = token.split(".")
        lejar = int(lejar_s)
    except ValueError:
        return None
    if not hmac.compare_digest(_alair(k, tartomany, f"{lejar_s}.{nonce}"), sig):
        return None
    if lejar < (most if most is not None else _most()):
        return None
    return lejar, nonce


def belepo_token(k: bytes, most: float | None = None) -> str:
    return _token(k, "link", LINK_ERVENY, most)


def belepo_ervenyes(k: bytes | None, token: str, most: float | None = None) -> bool:
    """Érvényes-e, és még nem használták fel (NEM használja fel — a megerősítő lap mutatásához)."""
    e = _ellenoriz(k, "link", token, most)
    if e is None:
        return False
    with _ZAR:
        return e[1] not in _FELHASZNALT


def belepo_felhasznal(k: bytes | None, token: str, most: float | None = None) -> bool:
    """Egyszer használatos: az első érvényes felhasználás True, minden további False."""
    e = _ellenoriz(k, "link", token, most)
    if e is None:
        return False
    lejar, nonce = e
    t = most if most is not None else _most()
    with _ZAR:
        for n, lj in list(_FELHASZNALT.items()):
            if lj < t:
                del _FELHASZNALT[n]
        if nonce in _FELHASZNALT:
            return False
        _FELHASZNALT[nonce] = lejar
    return True


def suti_ertek(k: bytes, most: float | None = None) -> str:
    return _token(k, "suti", SUTI_ERVENY, most)


def suti_ervenyes(k: bytes | None, ertek: str, most: float | None = None) -> bool:
    return _ellenoriz(k, "suti", ertek, most) is not None


def _k() -> bytes | None:
    return kulcs(_DEPS["bot_token"]()) if _DEPS.get("bot_token") else None


def hitelesitett(request: Request) -> bool:
    return suti_ervenyes(_k(), request.cookies.get(SUTI_NEV, ""))


def _vedett(fn):
    """Minden `/api/ui/*` kezelő ezen át: érvényes munkamenet-süti nélkül 401, a kezelő le sem fut."""
    async def kezelo(request: Request):
        if not hitelesitett(request):
            return JSONResponse({"hiba": "belépés kell", "kod": "nincs_munkamenet"}, status_code=401)
        try:
            return await fn(request)
        except Exception as e:  # noqa: BLE001 — a felület kapjon olvasható hibát, ne 500-as HTML-t
            logger.exception("ui_kabin %s hiba", request.url.path)
            return JSONResponse({"hiba": f"{type(e).__name__}: {str(e)[:300]}"}, status_code=500)
    kezelo.__name__ = fn.__name__
    kezelo.vedett = True
    return kezelo


def _suti_beallit(resp: Response) -> Response:
    resp.set_cookie(SUTI_NEV, suti_ertek(_k()), max_age=SUTI_ERVENY, httponly=True, secure=True,
                    samesite="lax", path="/")
    return resp


# ══ 2. BELÉPÉS ═══════════════════════════════════════════════════════════

def _nyilvanos_cim(request: Request) -> str | None:
    """A belépőlink alapja. Host-fejlécből CSAK helyi gépen — élesben a Host hamisítható (lásd a modul fejlécét)."""
    kozvetlen = os.environ.get("BRIDGE_PUBLIC_URL", "").strip().rstrip("/")
    if kozvetlen:
        return kozvetlen
    railway = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip().strip("/")
    if railway:
        return f"https://{railway}"
    host = (request.url.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return str(request.base_url).rstrip("/")
    return None


def _fojtas_rendben(most: float) -> bool:
    """Legfeljebb 1 linkkérés 30 mp-enként és 8 óránként — a gomb nyilvános, a Kommandant Telegramját ne lehessen
    teleszemetelni."""
    with _ZAR:
        if _LINK_KERESEK and most - _LINK_KERESEK[-1] < 30:
            return False
        if sum(1 for t in _LINK_KERESEK if most - t < 3600) >= 8:
            return False
        _LINK_KERESEK.append(most)
        return True


async def belepolink_ker(request: Request):
    """POST /app/belepolink — link + kód a Kommandant Telegramjára. Válasz: {ok, keres} (a kódos belépéshez)."""
    k = _k()
    chat = _DEPS["chat_id"]() if _DEPS.get("chat_id") else ""
    if not k or not chat:
        return JSONResponse({"ok": False, "hiba": "A Bridge-en nincs Telegram-bot vagy TELEGRAM_CHAT_ID beállítva."},
                            status_code=503)
    alap = _nyilvanos_cim(request)
    if not alap:
        return JSONResponse({"ok": False, "hiba": "Nincs nyilvános cím (BRIDGE_PUBLIC_URL / RAILWAY_PUBLIC_DOMAIN)."},
                            status_code=503)
    most = _most()
    if not _fojtas_rendben(most):
        return JSONResponse({"ok": False, "hiba": "Most küldtem egyet — nézd meg a Telegramot, vagy kérj újat fél perc "
                                                  "múlva."}, status_code=429)
    token = belepo_token(k, most)
    keres = secrets.token_urlsafe(18)
    kod = f"{secrets.randbelow(1_000_000):06d}"
    with _ZAR:
        for kk, v in list(_KODOK.items()):
            if v["lejar"] < most:
                del _KODOK[kk]
        _KODOK[keres] = {"kod": kod, "lejar": most + LINK_ERVENY, "proba": 0}
    szoveg = (f"🔐 Belépés a Bridge-felületre (10 percig érvényes, egyszer használható):\n{alap}/app/belepes?t={token}"
              f"\n\nVagy írd be a kódot: <b>{kod}</b>\n\nHa nem te kérted, ne kattints, és ne add tovább a kódot.")
    try:
        await _DEPS["telegram_kuld"](szoveg)
    except Exception as e:  # noqa: BLE001
        with _ZAR:
            _KODOK.pop(keres, None)
        logger.warning("ui_kabin: a belépőlink nem ment ki: %s", e)
        return JSONResponse({"ok": False, "hiba": f"A Telegram nem vette át: {str(e)[:160]}"}, status_code=502)
    logger.info("ui_kabin: belépőlink elküldve a Kommandant Telegramjára")
    return JSONResponse({"ok": True, "keres": keres, "ervenyes_mp": LINK_ERVENY})


async def belepes_kod(request: Request):
    """POST /app/belepes/kod {keres, kod} — a kódos belépés (iPhone kezdőképernyő). Kérésenként 5 próba."""
    try:
        body = await request.json()
    except ValueError:
        body = {}
    keres, kod = str(body.get("keres", "")), re.sub(r"\D", "", str(body.get("kod", "")))
    most = _most()
    with _ZAR:
        v = _KODOK.get(keres)
        if not v or v["lejar"] < most or v["proba"] >= KOD_PROBA:
            _KODOK.pop(keres, None)
            return JSONResponse({"ok": False, "hiba": "A kód lejárt vagy elfogytak a próbák — kérj újat."},
                                status_code=403)
        v["proba"] += 1
        jo = hmac.compare_digest(v["kod"], kod)
        if jo:
            del _KODOK[keres]
    if not jo:
        return JSONResponse({"ok": False, "hiba": "Nem ez a kód."}, status_code=403)
    return _suti_beallit(JSONResponse({"ok": True}))


_LAP_FEJ = ("<!doctype html><html lang='hu'><head><meta charset='utf-8'><meta name='viewport' "
            "content='width=device-width,initial-scale=1'><meta name='referrer' content='no-referrer'>"
            "<title>Belépés · Claus Bridge</title><link rel='stylesheet' href='/app/app.css'></head>"
            "<body class='belepes-lap'><main class='belepes-doboz'><div class='marka'><img src='/app/ikon.svg' alt='' "
            "width='40' height='40'><div><b>Claus Bridge</b><small>kabin</small></div></div>")


def _lap(belso: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(_LAP_FEJ + belso + "</main></body></html>", status_code=status, headers=_BIZTONSAGI_FEJLECEK)


async def belepes_lap(request: Request):
    """GET /app/belepes?t=… — a link megerősítő lapja. NEM használja fel a tokent: a link-előnézők és vírusirtók
    GET-tel kérik le a linket, és elhasználnák. A belépés a lap POST-ja (a `belepes.js` azonnal elküldi)."""
    t = request.query_params.get("t", "")
    if not belepo_ervenyes(_k(), t):
        return _lap("<h1>A link lejárt vagy már felhasználták</h1><p>Kérj újat a belépőlapon.</p>"
                    "<p><a class='gomb' href='/app/'>Vissza a belépéshez</a></p>", 403)
    return _lap("<h1>Belépés</h1><p>Egy pillanat…</p>"
                "<form method='post' action='/app/belepes' id='belepes-urlap'>"
                f"<input type='hidden' name='t' value='{html.escape(t, quote=True)}'>"
                "<button class='gomb gomb-fo' type='submit'>Belépek</button></form>"
                "<script src='/app/belepes.js'></script>")


async def belepes_post(request: Request):
    """POST /app/belepes (t=…) — egyszeri felhasználás, süti, 303 → /app/."""
    t = parse_qs((await request.body()).decode("utf-8", "replace")).get("t", [""])[0]
    if not belepo_felhasznal(_k(), t):
        return _lap("<h1>A link lejárt vagy már felhasználták</h1><p>Kérj újat a belépőlapon.</p>"
                    "<p><a class='gomb' href='/app/'>Vissza a belépéshez</a></p>", 403)
    logger.info("ui_kabin: belépés a Telegram-linkkel")
    return _suti_beallit(RedirectResponse("/app/", status_code=303))


async def kilepes(request: Request):
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SUTI_NEV, path="/", secure=True, httponly=True, samesite="lax")
    return resp


# ══ 3. STATIKUS KLIENS ═══════════════════════════════════════════════════

_BIZTONSAGI_FEJLECEK = {
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                "script-src 'self'; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; "
                                "form-action 'self'; manifest-src 'self'; worker-src 'self'"),
}


async def app_gyoker(request: Request):
    return RedirectResponse("/app/", status_code=307)


async def app_fajl(request: Request):
    """GET /app/ és /app/{fajl}: a fehérlistás fájl, minden más út az alkalmazás héja (index.html)."""
    nev = request.path_params.get("utvonal", "") or ""
    if nev in FAJLOK:
        fejlec = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
        if nev == "sw.js":
            fejlec["Service-Worker-Allowed"] = "/app/"
        return FileResponse(STATIC_DIR / nev, media_type=FAJLOK[nev], headers=fejlec)
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8",
                        headers={**_BIZTONSAGI_FEJLECEK, "Cache-Control": "no-cache"})


# ══ 4. FABER-KÁRTYÁK (a szerződés) ═══════════════════════════════════════
# A Faber (a Kommandant gépén) a Bridge `messages` táblájába ír:
#   sender='faber', recipient='kommandant', subject='faber:kapu',    message={"id","repo","kivansag","jelentes","diffstat","kod"}
#   sender='faber', recipient='kommandant', subject='faber:esemeny', message={"id","allapot","szoveg"}
# A kártya a kérelem LEGFRISSEBB állapota. Döntésre vár, ha az utolsó kapu óta nincs esemény (vagy az esemény
# állapota várakozó), és még nem ment el rá döntés (a Bridge aláírt `faber:gomb` tétele ugyanarra a kódra).
# A `kod` a kliensnek NEM megy ki: a döntésnél a szerver keresi ki.

def _json(s: str) -> dict:
    try:
        d = json.loads(s or "")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _relay_tetelek(conn, k_faber: bytes | None, limit: int = 600) -> list[dict]:
    """A Bridge aláírt Faber-továbbításai (recipient='faber'), ellenőrizve — aláírás nélkül semmi (a /api/messages
    nyilvános, bárki írhat a 'faber' címzettnek)."""
    if not k_faber:
        return []
    out = []
    for r in conn.execute("SELECT id, timestamp, message FROM messages WHERE recipient = 'faber' "
                          "ORDER BY id DESC LIMIT ?", (limit,)).fetchall():
        t = faber_relay.ellenoriz(k_faber, r["message"])
        if t:
            out.append({"id": r["id"], "ido": r["timestamp"], "tipus": t.get("tipus"), "adat": t.get("adat", "")})
    return out[::-1]


def faber_kartyak(conn, k_faber: bytes | None, limit: int = 400) -> list[dict]:
    sorok = conn.execute("SELECT id, timestamp, subject, message FROM messages WHERE sender = 'faber' "
                         "AND recipient = 'kommandant' AND subject IN ('faber:kapu', 'faber:esemeny') "
                         "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()[::-1]
    gombok = [g for g in _relay_tetelek(conn, k_faber) if g["tipus"] == "gomb"]
    kartyak: dict = {}
    for r in sorok:
        d = _json(r["message"])
        try:
            kid = int(d.get("id"))
        except (TypeError, ValueError):
            continue
        if r["subject"] == "faber:kapu":
            kartyak[kid] = {
                "id": kid, "repo": str(d.get("repo") or ""), "kivansag": str(d.get("kivansag") or ""),
                "jelentes": str(d.get("jelentes") or ""), "diffstat": str(d.get("diffstat") or ""),
                "_kod": str(d.get("kod") or ""), "kapu_sor": r["id"], "ido": r["timestamp"],
                "hol": str(d.get("hol") or "gep"),
                "allapot": "var", "szoveg": "", "frissitve": r["timestamp"], "dontes": None,
            }
        elif kid in kartyak:
            c = kartyak[kid]
            c["allapot"] = str(d.get("allapot") or c["allapot"])
            c["szoveg"] = str(d.get("szoveg") or "")
            c["frissitve"] = r["timestamp"]
    for g in gombok:
        m = re.match(r"^(mehet|megse):(\d+):(.+)$", g["adat"] or "")
        if not m:
            continue
        c = kartyak.get(int(m.group(2)))
        if c and m.group(3) == c["_kod"] and g["id"] > c["kapu_sor"]:
            c["dontes"] = {"dontes": m.group(1), "ido": g["ido"]}
    out = []
    for c in kartyak.values():
        c["var_dontesre"] = c["allapot"].strip().lower() in VARO_ALLAPOTOK and c["dontes"] is None
        out.append(c)
    out.sort(key=lambda c: c["frissitve"], reverse=True)
    return out


def _kartya_kifele(c: dict) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_")}


# ══ 5. ELŐZMÉNY (közös a Telegrammal) ═══════════════════════════════════

_SUBJ_MODELL = re.compile(r"modell=([^\s·]+)")
_SUBJ_ESZKOZ = re.compile(r"eszközök=([^\s·]+)")
_SZOVEG_EMLITES = re.compile(r"@(kimi|deepseek|glm5|leutnant|coordinator)\b", re.I)


def _subject_nyom(subject: str) -> tuple[str | None, list[str]]:
    m, e = _SUBJ_MODELL.search(subject or ""), _SUBJ_ESZKOZ.search(subject or "")
    return (m.group(1) if m else None), (e.group(1).split(",") if e else [])


def ugynok_ablak(ablak: str) -> bool:
    """Feladat-ügynök ablaka-e (`ugynok:<recept-id>`)."""
    return bool(re.fullmatch(r"ugynok:\d{1,9}", ablak or ""))


def _dok_md(x: dict) -> str:
    """Egy dokumentum a kabin átiratában (11-24, a Kommandant: „a kimenet helyén legyen letölthető”): a tartós
    letöltő-link (a Bridge tárolója, a kabin belépésével) és a Studio-szerkesztő."""
    nev = x.get("name") or "dokumentum"
    le = x.get("letoltes_url") or (x.get("edit_url") if x.get("hol") == "bridge" else None)
    linkek = ([f"[⬇ Letöltés]({le})"] if le else []) + (
        [f"[szerkesztés a Studióban]({x['edit_url']})"] if x.get("edit_url") and x.get("hol") != "bridge" else [])
    return f"📄 **{nev}**" + (" — " + " · ".join(linkek) if linkek else "")


def _futas_szoveg(d: dict) -> str:
    """Egy feladat-ügynök futása az átiratba: összegzés, eredmény, és a gép gyűjtötte linkek (dokumentum, tervezet)."""
    osszeg, ered = str(d.get("osszegzes") or "").strip(), str(d.get("eredmeny") or "").strip()
    reszek = []
    if d.get("allapot") != "kesz":
        reszek.append(f"⚠ {d.get('hiba') or d.get('allapot')}")
    if osszeg and not ered.startswith(osszeg[:60]):
        reszek.append(f"**{osszeg}**")
    if ered:
        reszek.append(ered)
    for x in d.get("dokumentumok") or []:
        reszek.append(_dok_md(x))
    for t in d.get("tervezetek") or []:
        felirat = f"levéltervezet: {t.get('subject') or ''} → {t.get('to') or ''} (a Piszkozatokban, nem ment el)"
        reszek.append("\n".join([f"✉️ [{felirat}]({t['link']})" if t.get("link") else f"✉️ {felirat}"]
                                + [f"- ⚠ {m}" for m in t.get("megjegyzesek") or []]))
    for j in d.get("javaslatok") or []:
        reszek.append(f"📅 {j.get('javaslat')} — javaslat, a munkapadon hagyhatod jóvá")
    for v in d.get("vitak") or []:
        reszek.append(f"💬 **Megvitatta — {v.get('nev')}** ({v.get('modell') or '?'})\n> {' '.join(str(v.get('kerdes') or '').split())[:600]}"
                      f"\n\n{str(v.get('valasz') or '').strip()[:3000]}")
    for x in d.get("utasitasok") or []:
        reszek.append(f"➡ **{x.get('nev')}**: " + ("kívánság a Fabernek (te hagyod jóvá)" if x.get("cel") == "faber"
                                                    else "elindítva ezzel a bemenettel")
                      + f"\n> {' '.join(str(x.get('uzenet') or '').split())[:600]}")
    if d.get("bemenet") and not d.get("utasitas"):      # az utasítás a Kommandant saját buborékjában látszik
        reszek.insert(0, f"> bemenet ({d.get('kuldo') or 'a Kommandant'}): {' '.join(str(d['bemenet']).split())[:600]}")
    for n in d.get("notes") or []:
        reszek.append(f"[{n}]")
    return "\n\n".join(reszek)


#: A Fabernek a Bridge-ből, GÉPI forrásból küldött kérelmek (`hopsz.jelez(..., forras=…)`): a Faber-ablakban
#: rendszer-tételként, a saját feliratukkal jelennek meg — nem a Kommandant szavaként, és a Feldwebel-ablakban sem.
#: A tanuló (11-29, `tanulo_bekotes`) ugyanazon a HOPSZ-kapun küld, `forras="tanulo"`-val.
GEPI_FABER_FORRAS = {"hopsz": "🔧 HOPSZ → Faber", "tanulo": "🔧 Tanuló → Faber",
                     # 11-30: a többi gépi út is kimondott forrással megy (a kabinban nem a Kommandant buborékja)
                     "onjavitas": "🔧 Önjavítás → Faber", "nachtschicht": "🔧 Nachtschicht → Faber",
                     "feladat-ugynok": "🔧 Feladat-ügynök → Faber", "pyramid": "🔧 Pyramid-parancs → Faber"}


def _osztalyoz(r, relay: dict) -> list[tuple[str, dict]]:
    """Egy `messages`-sor → (ablak, tétel) párok. Ablakok: az ügynökök, a feladat-ügynökök, 'postalada'."""
    s, rc, subj, msg = r["sender"], r["recipient"], r["subject"] or "", r["message"] or ""
    alap = {"id": r["id"], "ido": r["timestamp"]}
    if s == rc and ugynok_ablak(s):
        d = _json(msg)
        if subj == feladat_ugynok.TARGY_FUTAS:
            elonezet = str(d.get("osszegzes") or d.get("hiba") or d.get("allapot") or "")
            return [(s, {**alap, "ki": s, "tipus": "uzenet", "szoveg": _futas_szoveg(d), "elonezet": elonezet,
                         "modell": d.get("modell") or None,
                         "hiba": d.get("allapot") != "kesz", "eszkozok": list(dict.fromkeys(d.get("eszkozok") or [])),
                         "futas": {k: d.get(k) for k in ("allapot", "jelzes", "koltes_usd", "keret_usd", "trigger",
                                                         "mp", "hivasok", "kert_modell", "koltes_becsult", "kuldo")}})]
        if subj == feladat_ugynok.TARGY_UTASITAS:
            # a Kommandant új utasítása a kabinból: az ő buborékja; utána a futás eredménye (TARGY_FUTAS)
            return [(s, {**alap, "ki": "kommandant", "tipus": "uzenet", "szoveg": str(d.get("szoveg") or ""),
                         "csatorna": "web"})]
        if subj == feladat_ugynok.TARGY_DOKUMENTUM:
            if d.get("hiba"):
                szoveg = f"⚠ A Word-dokumentum nem készült el: {d['hiba']}"
            else:
                szoveg = "\n\n".join([_dok_md(x) for x in d.get("dokumentumok") or []]
                                      + [f"a {str(d.get('futas_ido') or '')[:16]} futás jelentése"]
                                      + ([f"[{d['megjegyzes']}]"] if d.get("megjegyzes") else []))
            return [(s, {**alap, "ki": s, "tipus": "uzenet", "szoveg": szoveg, "hiba": bool(d.get("hiba")),
                         "elonezet": "Word-dokumentum"})]
        return [(s, {**alap, "ki": "rendszer", "tipus": "rendszer", "szoveg": str(d.get("szoveg") or subj)})]
    if s == "kommandant" and rc == "bridge" and subj.startswith(("Telegram:", "Web:")):
        csat = "web" if subj.startswith("Web:") else "telegram"
        emlitett = sorted({m.lower() for m in _SZOVEG_EMLITES.findall(msg)})
        if not emlitett and cimzett.cimzett(msg) in cimzett.CLAUDE_UGYNOKOK:
            emlitett = [cimzett.cimzett(msg)]        # „Leutnant, …” / „Hadnagy, …” Telegramról (11-30)
        tetel = {**alap, "ki": "kommandant", "tipus": "uzenet", "csatorna": csat}
        if emlitett:
            return [(u, {**tetel, "szoveg": _SZOVEG_EMLITES.sub("", msg).strip() or msg}) for u in emlitett]
        return [("feldwebel", {**tetel, "szoveg": msg})]
    if rc == "kommandant" and s.startswith("feladat:"):
        # a feladat-főkönyv üzenete (kérdés, bejelentkezés, eredmény, nyugta) abban az ablakban, ahonnan indult (11-30)
        m = re.search(r"ablak=(\w+)", subj)
        ablak = m.group(1) if m and m.group(1) in UGYNOKOK else "feldwebel"
        fid = s.split(":", 1)[1]
        return [(ablak, {**alap, "ki": "feladat", "tipus": "uzenet", "szoveg": msg,
                         "feladat": int(fid) if fid.isdigit() else None,
                         "feladat_fajta": (re.search(r"· (\w+) ·", subj) or [None, None])[1]})]
    if rc == "kommandant" and s.startswith("feldwebel-"):
        modell, eszk = _subject_nyom(subj)
        return [("feldwebel", {**alap, "ki": "feldwebel", "tipus": "uzenet", "szoveg": msg, "modell": modell,
                               "eszkozok": eszk})]
    if rc == "kommandant" and s in LLM_UGYNOKOK and subj.startswith("Re: @"):
        modell, _ = _subject_nyom(subj)
        return [(s, {**alap, "ki": s, "tipus": "uzenet", "szoveg": msg, "modell": modell})]
    if rc == "kommandant" and s in cimzett.CLAUDE_UGYNOKOK:
        # a Leutnant válasza (Telegram, kabin, és a Kommandantnak szóló @-említés) a saját ablakában (11-30)
        modell, eszk = _subject_nyom(subj)
        return [(s, {**alap, "ki": s, "tipus": "uzenet", "szoveg": msg, "modell": modell, "eszkozok": eszk})]
    if rc == "kommandant" and s == "faber":
        d = _json(msg)
        if subj == "faber:kapu":
            return [("faber", {**alap, "ki": "faber", "tipus": "kartya", "kerelem": d.get("id"),
                               "szoveg": str(d.get("kivansag") or "")})]
        if subj == "faber:esemeny":
            return [("faber", {**alap, "ki": "faber", "tipus": "esemeny", "kerelem": d.get("id"),
                               "allapot": str(d.get("allapot") or ""), "szoveg": str(d.get("szoveg") or "")})]
        return [("faber", {**alap, "ki": "faber", "tipus": "uzenet", "szoveg": msg})]
    if rc == "faber":
        t = relay.get(r["id"])
        if not t:
            return []                     # aláíratlan: nem a Kommandant szava
        if t["tipus"] == "szandek":
            d = _json(t["adat"])
            forras = str(d.get("forras") or "")
            if forras in GEPI_FABER_FORRAS:     # a gépi kérelem (HOPSZ, tanuló) nem a Kommandant szava
                return [("faber", {**alap, "ki": "rendszer", "tipus": "rendszer",
                                   "szoveg": f"{GEPI_FABER_FORRAS[forras]}: {str(d.get('szoveg') or '')[:600]}"})]
            tetel = {**alap, "ki": "kommandant", "tipus": "uzenet", "szoveg": str(d.get("szoveg") or ""),
                     "faber": {"szandek": d.get("szandek"), "repo": d.get("repo"), "kerelem": d.get("kerelem")}}
            return [("feldwebel", tetel), ("faber", tetel)]
        if t["tipus"] == "parancs":
            tetel = {**alap, "ki": "kommandant", "tipus": "uzenet", "szoveg": t["adat"], "faber": {"szandek": "parancs"}}
            return [("feldwebel", tetel), ("faber", tetel)]
        if t["tipus"] == "gomb":
            m = re.match(r"^(mehet|megse):(\d+):", t["adat"] or "")
            if m:
                return [("faber", {**alap, "ki": "rendszer", "tipus": "rendszer",
                                   "szoveg": f"{'Mehet' if m.group(1) == 'mehet' else 'Mégse'} — a #{m.group(2)} "
                                             f"kérelemre (továbbítva a Fabernek)"})]
        return []
    if rc == "kommandant" and s == "cli-claus":
        # 11-25: a gépi Claus válasza a beszélgetésben jelenjen meg, ahol a kérdés elhangzott (a Claus-ablakban), ne
        # csak a postaládában — a Kommandant: „a kabinra nem jött a válasz, hanem a telegramra jött”
        tetel = {**alap, "ki": "cli-claus", "tipus": "uzenet", "szoveg": msg}
        return [("feldwebel", tetel), ("postalada", {**tetel, "targy": subj})]
    if rc == "kommandant" and s not in ("capture-daemon",):
        return [("postalada", {**alap, "ki": s, "tipus": "uzenet", "targy": subj, "szoveg": msg})]
    return []


_TORTENET_SQL = ("SELECT id, timestamp, sender, recipient, subject, message FROM messages WHERE "
                 "((sender = 'kommandant' AND recipient = 'bridge') OR recipient IN ('kommandant', 'faber') "
                 "OR sender LIKE 'ugynok:%')")


def tortenet(conn, ablak: str, k_faber: bytes | None, *, elotte: int | None = None, limit: int = 50,
             adag: int = 600, plafon: int = 6000) -> dict:
    """Egy ablak (ügynök vagy postaláda) üzenetei időrendben, a `elotte` azonosító előttről, `adag` soronként
    visszafelé lapozva, amíg `limit` tétel össze nem jön (legfeljebb `plafon` sort nézünk át egy kérésre).
    `tovabb`: van-e még régebbi átnézetlen sor."""
    out, relay, hatar, atnezett, kimerult = [], None, int(elotte) if elotte else None, 0, False
    while len(out) < limit and atnezett < plafon:
        sql, p = _TORTENET_SQL, []
        if hatar:
            sql += " AND id < ?"
            p.append(hatar)
        sorok = conn.execute(sql + " ORDER BY id DESC LIMIT ?", p + [adag]).fetchall()
        if relay is None and any(r["recipient"] == "faber" for r in sorok):
            relay = {t["id"]: t for t in _relay_tetelek(conn, k_faber, limit=5000)}
        feldolgozott = 0
        for r in sorok:
            hatar = r["id"]
            atnezett += 1
            feldolgozott += 1
            for ab, tetel in _osztalyoz(r, relay or {}):
                if ab == ablak:
                    out.append(tetel)
            if len(out) >= limit:
                break
        if len(sorok) < adag and feldolgozott == len(sorok):
            kimerult = True                       # a tábla elejéig értünk
            break
    # a lapozó kurzor az utolsó ÁTNÉZETT sor: a következő oldal ez előttről indul (nincs kétszer átnézett sor)
    return {"ablak": ablak, "tetelek": out[::-1], "tovabb": not kimerult, "legkisebb_id": hatar}


def _utolsok(conn, k_faber: bytes | None) -> tuple[dict, int]:
    """Ablakonként az utolsó tétel (előnézet, idő, azonosító), és a legnagyobb releváns üzenet-azonosító."""
    sorok = conn.execute(_TORTENET_SQL + " ORDER BY id DESC LIMIT 300").fetchall()
    relay = {t["id"]: t for t in _relay_tetelek(conn, k_faber, limit=100)}
    utolso: dict = {}
    for r in sorok:
        for ab, tetel in _osztalyoz(r, relay):
            utolso.setdefault(ab, {"id": tetel["id"], "ido": tetel["ido"], "ki": tetel["ki"],
                                   "szoveg": (tetel.get("elonezet") or tetel.get("szoveg") or "")[:140]})
    return utolso, (sorok[0]["id"] if sorok else 0)


# ══ 6. TELEGRAM-HTML → FELÜLETI SZÖVEG ═══════════════════════════════════

#: A beszélő-fej: opcionális ikon (cimzett.fejlec, 11-22), <b>NÉV</b>, opcionális „· modell” a sor végéig, opcionális „—”.
_FEJ = re.compile(r"^\s*(?:[^\s<]{1,4}\s+)?<b>([^<]{1,40})</b>[ \t]*(?:·[^\n—]*)?\s*(—\s*)?")
_BESZELOK = {"FELDWEBEL": "feldwebel", "FELDWEBEL DEBUG": "feldwebel", "KIMI": "kimi", "DEEPSEEK": "deepseek",
             "GLM5": "glm5", "GLM": "glm5", "BRIDGE": "feldwebel", "LEUTNANT": "leutnant", "LEUTNANT DEBUG": "leutnant",
             "COORDINATOR": "coordinator", "COORDINATOR DEBUG": "coordinator"}


def tg_szoveg(tg_html: str, alap_ki: str) -> dict:
    """A push szövege (Telegram-HTML) → {"ki", "szoveg", "hiba"}. A beszélő-fej („<b>FELDWEBEL</b>”) leválik; a
    formázás a kliens markdown-szerű megjelenítőjének megy (**félkövér**, `kód`, ```blokk```)."""
    s = tg_html or ""
    ki, hiba = alap_ki, False
    m = _FEJ.match(s)
    if m and m.group(1).strip().upper() in _BESZELOK:
        ki = _BESZELOK[m.group(1).strip().upper()]
        hiba = bool(m.group(2)) or m.group(1).strip().upper().endswith("DEBUG")
        s = s[m.end():]
    s = re.sub(r"<pre>(.*?)</pre>", lambda x: "\n```\n" + x.group(1) + "\n```\n", s, flags=re.S)
    s = re.sub(r"<code>(.*?)</code>", r"`\1`", s, flags=re.S)
    s = re.sub(r"<b>(.*?)</b>", r"**\1**", s, flags=re.S)
    s = re.sub(r'<a href="([^"]+)">(.*?)</a>', r"[\2](\1)", s, flags=re.S)
    s = re.sub(r"</?(i|u|s|em|strong|tg-spoiler)>", "", s)
    s = re.sub(r"<[^>]{1,60}>", "", s)
    return {"ki": ki, "szoveg": html.unescape(s).strip(), "hiba": hiba}


# ══ 7. WEBES BESZÉLGETÉSI KÖR ════════════════════════════════════════════

async def _faber_kor(szoveg: str, k) -> None:
    """A Faber-ablak: amit a Kommandant ide ír, az a Fabernek szól. A szándékfelismerő dönt (élesít, elvet,
    visszavon, állapot); ha nem ismer fel semmit, kívánság. A perjeles parancs változatlanul megy."""
    token = _DEPS["bot_token"]()
    k.nyom["ugynok"] = "faber"
    if faber_relay.parancs_e(szoveg):
        tipus, adat, nyugta = "parancs", szoveg.strip(), "🔧 Továbbítva a Fabernek."
        k.nyom["faber"] = {"szandek": "parancs"}
    else:
        sz = await faber_relay.szandek("Faber, " + szoveg)
        if sz is None:
            sz = {"szandek": "kivansag", "szoveg": szoveg, "repo": None, "kerelem": None}
        # 12-02 (#21): a puszta megszólítás („Te vagy faber”) állapot, nem kérelem; a repó kódból (alap: bridge)
        import kerelem_irany
        sz = kerelem_irany.igazit(sz, "Faber, " + szoveg)
        sz["szoveg"] = szoveg
        # 11-30: a kabin Faber-ablakába írt szöveg a Kommandant szava (a Faber ebből tudja, hogy ő kérte)
        sz["forras"], sz["kommandant_szava"] = "kabin", szoveg
        tipus, adat = "szandek", faber_relay.szandek_adat(sz)
        nyugta = faber_relay.NYUGTA.get(sz["szandek"], "Rendben, szólok a Fabernek.")
        k.nyom["faber"] = {k2: sz.get(k2) for k2 in ("szandek", "repo", "kerelem")}
    conn = _DEPS["get_db"]()
    try:
        mid = faber_relay.tovabbit(conn, token, tipus, adat, _iso())
    finally:
        conn.close()
    k.tetelek.append({"ido": _iso(), "html": faber_kezbesites.nyugta_meres(nyugta) if mid else
                      "A Faber most nem érhető el innen: nincs Telegram-token a Bridge-en."})


async def _kor_fut(kor: dict) -> None:
    k = kor["kimenet"]
    try:
        if kor["ugynok"] == "faber":
            await _faber_kor(kor["szoveg"], k)
        else:
            szoveg = kor["szoveg"]
            if kor["ugynok"] in CIMZETT_ABLAKOK and f"@{kor['ugynok']}" not in szoveg.lower():
                szoveg = f"@{kor['ugynok']} {szoveg}"
            await _DEPS["asszisztens"](szoveg, k, "web")
        kor["allapot"] = "kesz"
    except Exception as e:  # noqa: BLE001
        logger.exception("ui_kabin: a webes kör hibával állt meg")
        kor["allapot"], kor["hiba"] = "hiba", f"{type(e).__name__}: {str(e)[:300]}"
    finally:
        k.nyitva = False
        kor["vege"] = _most()
        __import__("kabin_jelzes").kor_vege(kor)   # 12-02: 45 mp után olvasatlan → ntfy-jelzés (KABIN_JELZES; nem dob)


def _kor_kifele(kor: dict) -> dict:
    k = kor["kimenet"]
    alap_ki = kor["ugynok"]
    valaszok = []
    for t in k.tetelek:
        v = tg_szoveg(t["html"], alap_ki)
        v["ido"] = t["ido"]
        valaszok.append(v)
    eszk = [{kk: vv for kk, vv in e.items() if not kk.startswith("_")} for e in k.nyom.get("eszkozok", [])]
    return {"kor_id": kor["id"], "ugynok": kor["ugynok"], "allapot": kor["allapot"], "hiba": kor.get("hiba"),
            "valaszok": valaszok, "eszkozok": eszk, "modell": k.nyom.get("modell"),
            "szolgaltato": k.nyom.get("szolgaltato"), "faber": k.nyom.get("faber"), "indult": kor["indult_iso"],
            "jelezheto": kor["allapot"] == "kesz" and kor["ugynok"] in JELEZHETO_UGYNOKOK}


# ══ UTAZÁS (12-01) ════════════════════════════════════════════════════════
# A Kommandant: „kéne egy jó kis ui is neki” — az `utazas` eszköz (utazas.py) a kabinból: repülő (Google Flights +
# Ryanair), szállás (Booking), csomag (irodák), földrajzi arbitrázs (Trivago piaconként). Csak olvas: árat kér le
# nyilvános oldalakról, semmit nem foglal, nem küld. Egy kérés 15–90 mp (böngésző-render).
UTAZAS_MUVELETEK = frozenset({"ut", "osszevet", "repulo", "rugalmas", "szallasok", "szallas", "csomag", "arbitrazs"})
UTAZAS_MEZOK = frozenset({"muvelet", "tipus", "honnan", "hova", "oda", "vissza", "checkin", "checkout", "felnott", "url",
                          "nev", "ellatas", "ejszaka", "indulas", "piacok", "tol", "ig", "min_ej", "max_ej", "hely",
                          "min_ertekeles", "max_ar_ej", "ellenoriz", "celok", "orszag", "gyerekek", "kisagy",
                          "akadalymentes", "szobak"})


#: 12-07: a teljes `ut` 2–4 perc — háttérfutás (utazas.futas_indit), a kabin `{futas}`-szal kérdez rá; egy kérés
#: legfeljebb ennyit vár (a mobilhálózat és az alvó telefon ne vágja el)
UTAZAS_KABIN_VAR_S = 20


@_vedett
async def api_utazas(request: Request):
    """POST /api/ui/utazas {muvelet, …} → az `utazas` eszköz JSON-válasza (hibánál {error}).
    `ut`: háttérfutás — {futas, allapot: "fut"}, amíg kész nincs; utána ugyanez `{futas}`-szal az eredmény."""
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "rossz kérés"}, status_code=400)
    import utazas
    if isinstance(body, dict) and isinstance(body.get("futas"), str) and body["futas"].strip():
        return JSONResponse(await utazas.futas_var(body["futas"].strip()[:40], UTAZAS_KABIN_VAR_S))
    if not isinstance(body, dict) or body.get("muvelet") not in UTAZAS_MUVELETEK:
        return JSONResponse({"error": "ismeretlen művelet"}, status_code=400)
    args = {k: (v if isinstance(v, (int, float)) else str(v)[:500]) for k, v in body.items()
            if k in UTAZAS_MEZOK and v not in (None, "")}
    if args["muvelet"] in ("ut", "osszevet"):
        return JSONResponse(await utazas.futas_var(utazas.futas_indit({**args, "_forras": "kabin"}),
                                                   UTAZAS_KABIN_VAR_S))
    try:
        return JSONResponse(json.loads(await utazas.vegrehajt(args)))
    except ValueError:
        return JSONResponse({"error": "az eszköz nem JSON-t adott"}, status_code=502)


@_vedett
async def api_utazas_utak(request: Request):
    """GET /api/ui/utazas/utak → a legutóbbi út-keresések (bárki indította: kabin, MCP, ügynök);
    `?id=N` → egy keresés teljes eredménye."""
    import utazas
    kid = request.query_params.get("id", "")
    try:
        if kid:
            if not kid.isdigit():
                return JSONResponse({"error": "rossz azonosító"}, status_code=400)
            ki = await asyncio.to_thread(utazas.ut_egy, int(kid))
            return JSONResponse(ki) if ki else JSONResponse({"error": "nincs ilyen keresés"}, status_code=404)
        return JSONResponse({"utak": await asyncio.to_thread(utazas.ut_lista)})
    except Exception as e:  # noqa: BLE001 — a tár hibája kimondva, nem 500-as lap
        logger.warning("api_utazas_utak: %s", e)
        return JSONResponse({"error": f"a mentett keresések most nem olvashatók ({type(e).__name__})"},
                            status_code=503)


@_vedett
async def api_kep(request: Request):
    """GET /api/ui/kep?u=<kép-URL> — a jelentés szállásképe a kabinnak (a CSP csak saját forrást enged). Csak a
    `kepek.ENGEDETT_HOSTOK` kép-CDN-jeiről, átirányítás nélkül, méretkorláttal: nem nyitott proxy."""
    import kepek
    u = request.query_params.get("u", "")
    if not kepek.engedett(u):
        return JSONResponse({"hiba": "nem engedett képforrás"}, status_code=400)
    k = await kepek.letolt(u)
    if not k:
        return JSONResponse({"hiba": "a kép nem érhető el"}, status_code=502)
    return Response(content=k[0], media_type=k[1], headers={"Cache-Control": "private, max-age=86400",
                                                            "X-Content-Type-Options": "nosniff"})


@_vedett
async def api_chat(request: Request):
    """POST /api/ui/chat {szoveg, ugynok} → {kor_id}. A kör a háttérben fut; állapota: GET /api/ui/chat/{kor_id}."""
    body = await request.json()
    szoveg = str(body.get("szoveg") or "").strip()
    ugynok = str(body.get("ugynok") or "feldwebel")
    idk = body.get("mellekletek") or []
    if not szoveg and not idk:
        return JSONResponse({"hiba": "üres üzenet"}, status_code=400)
    if len(szoveg) > 8000:
        return JSONResponse({"hiba": "túl hosszú üzenet (legfeljebb 8000 jel)"}, status_code=400)
    if ugynok not in UGYNOKOK:
        return JSONResponse({"hiba": f"ismeretlen ügynök: {ugynok}"}, status_code=400)
    if idk:
        # a feltöltött mellékletek szövege a kérés alá (melleklet.py) — a Feldwebel így olvassa, és emlékszik rá
        import melleklet
        mm = melleklet.betolt(_DEPS["get_db"], idk if isinstance(idk, list) else [idk])
        if not mm:
            return JSONResponse({"hiba": "a melléklet nem található — töltsd fel újra"}, status_code=400)
        szoveg = melleklet.uzenet(szoveg, mm)
    most = _most()
    with _ZAR:
        for kid, kk in list(_KOROK.items()):
            if kk.get("vege") and most - kk["vege"] > 1800:
                del _KOROK[kid]
    kor = {"id": uuid.uuid4().hex[:16], "ugynok": ugynok, "szoveg": szoveg, "allapot": "fut",
           "kimenet": kimenet_mod.Kimenet("web"), "indult": most, "indult_iso": _iso()}
    # a kabin kör-azonosítója = a nyom sorának `kor_id`-je (a server a `nyom.kor`-t ezzel nyitja): a 👍 / 👎 ide ír
    kor["kimenet"].kor_id = kor["id"]
    kor["kimenet"].beszelgetes = f"kabin:{ugynok}"
    kor["task"] = asyncio.get_running_loop().create_task(_kor_fut(kor))
    with _ZAR:
        _KOROK[kor["id"]] = kor
    return JSONResponse({"kor_id": kor["id"], "allapot": "fut"})


@_vedett
async def api_chat_kor(request: Request):
    kor = _KOROK.get(request.path_params["kor_id"])
    if not kor:
        return JSONResponse({"hiba": "nincs ilyen kör (újraindult a Bridge?)", "kod": "nincs_kor"}, status_code=404)
    return JSONResponse(_kor_kifele(kor))


@_vedett
async def api_beszelgetes(request: Request):
    """GET /api/ui/beszelgetes?ablak=feldwebel&elotte=123 — közös előzmény a Telegrammal."""
    ablak = request.query_params.get("ablak", "feldwebel")
    if ablak not in UGYNOKOK and ablak != "postalada" and not ugynok_ablak(ablak):
        return JSONResponse({"hiba": f"ismeretlen ablak: {ablak}"}, status_code=400)
    elotte = request.query_params.get("elotte")
    conn = _DEPS["get_db"]()
    try:
        adat = tortenet(conn, ablak, faber_relay.kulcs(_DEPS["bot_token"]()),
                        elotte=int(elotte) if elotte and elotte.isdigit() else None)
        if ugynok_ablak(ablak):
            sor = feladat_ugynok._sor(conn, feladat_ugynok.rid_azonositobol(ablak))
            adat["ugynok"] = feladat_ugynok.nezet(sor) if sor is not None else None
        if ablak == "faber":
            adat["kartyak"] = {c["id"]: _kartya_kifele(c) for c in faber_kartyak(conn, faber_relay.kulcs(
                _DEPS["bot_token"]()))}
    finally:
        conn.close()
    futo = [_kor_kifele(k) for k in _KOROK.values() if k["ugynok"] == ablak and k["allapot"] == "fut"]
    adat["futo_korok"] = futo
    return JSONResponse(adat)


# ══ 7b. A KOMMANDANT JELE A KÖRRE (👍 / 👎, Opus-prompt 01/4) ═══════════════
# A nyom sora a kör VÉGÉN íródik (`nyom.kor` kilépése, akár háttérszálból): ha a jel előbb ér ide, egyszer újra
# próbáljuk. A jel −1 vagy +1; ugyanarra a körre a második felülírja az elsőt (meggondolhatja magát). Ugyanaz a mező,
# amit a Telegram-út a következő üzenet szövegéből ír (`visszajelez_utolso`): a tanuló a `Nyom.siker()`-en át látja.

NYOM_JELEK = (1, -1)
JEL_UJRA_S = 0.5
_KOR_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


@_vedett
async def api_nyom_jel(request: Request):
    """POST /api/ui/nyom/jel {kor_id, jel: 1|-1} → {ok, kor_id, jel}; rossz kérés 400, ismeretlen kör 404."""
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"hiba": "JSON-objektum kell: {kor_id, jel}"}, status_code=400)
    kor_id = str(body.get("kor_id") or "").strip()
    jel = body.get("jel")
    if not _KOR_ID_RE.match(kor_id):
        return JSONResponse({"hiba": "hiányzó vagy hibás kor_id"}, status_code=400)
    if isinstance(jel, bool) or not isinstance(jel, (int, float)) or jel not in NYOM_JELEK:
        return JSONResponse({"hiba": "a jel csak 1 (jó) vagy -1 (nem jó) lehet"}, status_code=400)
    import nyom
    try:
        tar = nyom.nyomtar()
        megvan = await asyncio.to_thread(tar.visszajelez, kor_id, float(jel))
        if not megvan:
            await asyncio.sleep(JEL_UJRA_S)
            megvan = await asyncio.to_thread(tar.visszajelez, kor_id, float(jel))
    except Exception as e:  # noqa: BLE001 — a nyomtár kiesése (rossz DSN) olvasható hiba, nem 500; DSN a naplóba nem
        logger.warning("ui_kabin: a jel nem íródott a nyomra (%s): %s", kor_id, type(e).__name__)
        return JSONResponse({"hiba": "a nyomtár most nem érhető el"}, status_code=503)
    if not megvan:
        return JSONResponse({"hiba": "a kör nyoma nincs meg"}, status_code=404)
    logger.info("ui_kabin: a Kommandant jele a körre %s: %+d", kor_id, int(jel))
    return JSONResponse({"ok": True, "kor_id": kor_id, "jel": int(jel)})


# ══ 8. JÓVÁHAGYÁS ════════════════════════════════════════════════════════

@_vedett
async def api_faber_dont(request: Request):
    """POST /api/ui/faber/dont {id, dontes: mehet|megse} → aláírt `gomb` a Fabernek: `{dontes}:{id}:{kod}`."""
    body = await request.json()
    dontes = str(body.get("dontes") or "")
    try:
        kid = int(body.get("id"))
    except (TypeError, ValueError):
        return JSONResponse({"hiba": "hiányzó vagy rossz kérelem-azonosító"}, status_code=400)
    if dontes not in ("mehet", "megse"):
        return JSONResponse({"hiba": "a döntés 'mehet' vagy 'megse'"}, status_code=400)
    token = _DEPS["bot_token"]()
    conn = _DEPS["get_db"]()
    try:
        kartya = next((c for c in faber_kartyak(conn, faber_relay.kulcs(token)) if c["id"] == kid), None)
        if kartya is None:
            return JSONResponse({"hiba": f"nincs #{kid} Faber-kérelem"}, status_code=404)
        if not kartya["var_dontesre"]:
            return JSONResponse({"hiba": "erről a kérelemről már döntöttél, vagy nem vár döntésre",
                                 "kartya": _kartya_kifele(kartya)}, status_code=409)
        adat = f"{dontes}:{kid}:{kartya['_kod']}"
        if not faber_relay.gomb_e(adat):
            return JSONResponse({"hiba": "a kérelem kódja nem érvényes — a Faber-kártya hibás"}, status_code=422)
        if kartya.get("hol") == "felho":      # 11-30 (09): a felhős kérelmet a merge-komponens viszi, nem a relay
            import faber_api
            szoveg = await faber_api.gomb_kezel_async(adat)
            if szoveg is None:      # a sor most nem olvasható: a felhős kártya NEM mehet a gépi Fabernek
                return JSONResponse({"hiba": "a Faber-sor most nem érhető el — próbáld újra pár perc múlva"},
                                    status_code=503)
            return JSONResponse({"ok": True, "dontes": dontes, "id": kid, "szoveg": szoveg})
        mid = faber_relay.tovabbit(conn, token, "gomb", adat, _iso())
    finally:
        conn.close()
    if not mid:
        return JSONResponse({"hiba": "a Faber-továbbítás nem megy: nincs Telegram-token a Bridge-en"}, status_code=503)
    logger.info("ui_kabin: Faber-döntés a felületről: %s #%d (Bridge #%d)", dontes, kid, mid)
    return JSONResponse({"ok": True, "bridge_id": mid, "dontes": dontes, "id": kid})


@_vedett
async def api_faber_osszkep(request: Request):
    """GET /api/ui/faber/osszkep — a kabin Faber-lapja (09): hol fut Faber, mennyit költött, mi vár (faber_sor)."""
    import faber_sor
    try:
        kep = await asyncio.to_thread(faber_sor.osszkep)
        kep["osszevetes"] = await asyncio.to_thread(faber_sor.osszevetes)
    except Exception as e:  # noqa: BLE001 — a sor kiesése ne vigye el a Faber-ablakot
        logger.warning("ui_kabin: a Faber-sor most nem olvasható: %s", e)
        return JSONResponse({"hiba": f"a Faber-sor most nem olvasható ({type(e).__name__})"}, status_code=503)
    return JSONResponse(kep)


def _kozlesek() -> list[dict]:
    """A munkapad „Közlések” blokkja (a Kommandant, 11-30): a közlés-figyelő észlelt közlései Agora-linkkel. Sosem dob."""
    try:
        return kozles_figyelo.kabin_kozlesek()[:12]
    except Exception as e:  # noqa: BLE001 — a tár hiánya (DSN nélkül, teszt) nem viheti el a kabint
        logger.warning("ui_kabin: a közlések nem olvashatók: %s", e)
        return []


def _draftok(conn) -> list[dict]:
    try:
        sorok = conn.execute("SELECT id, kind, title, due_at, payload_json, created_at FROM action_drafts "
                             "WHERE status = 'pending' ORDER BY created_at DESC, id DESC LIMIT 20").fetchall()
    except Exception:  # noqa: BLE001 — régi DB / teszt: a tábla hiánya nem hiba
        return []
    out = []
    for r in sorok:
        p = _json(r["payload_json"])
        d = {"id": r["id"], "fajta": r["kind"], "cim": r["title"], "mikor": r["due_at"],
             "reszlet": str(p.get("details") or "")[:400], "ido": r["created_at"],
             "forras": str(p.get("forras") or "") or None}
        if d["forras"] == "ful" and p.get("felvetel_id"):
            d["felvetel_id"] = int(p["felvetel_id"])        # 12/7: a kártya a felvétel lapjára visz
        if r["kind"] == twitter_poszt.KIND:
            # TWEET (2026-11-23): a TELJES szöveg és az X szerinti karakterszám — erre mondja az igent; az előző
            # próba hibája (ha volt) is látszik
            szoveg = str(p.get("szoveg") or r["title"])
            d.update(szoveg=szoveg, karakter=twitter_poszt.hossz(szoveg), max=twitter_poszt.MAX_HOSSZ,
                     hiba=str(p.get("utolso_hiba") or "") or None, reszlet="", par=bool(p.get("par")))
            # 11-30: a link és — ha a saját Agora-közleményünk — az OG-kártyája: a Kommandant azt is látja, amit az X mutat
            link = str(p.get("link") or "") or None
            d.update(link=link, og_kep=kozles_figyelo.agora_og_kep(link))
        elif r["kind"] == bizalom.KIND:
            # BIZALMI KAPU (2026-11-29): a pontos művelet, a címzett, a kérdés és a kapu oka — erre mondja az igent
            d.update(bizalom.kartya(p), reszlet="")
        elif r["kind"] == "signal":
            # SIGNAL MÁSNAK (2026-12-02): a címzett (vagy a jelöltek), a teljes szöveg, csoportnál „CSOPORTBA megy”
            import signal_kuld
            d.update(signal_kuld.kartya(p), reszlet="")
        elif r["kind"] == hog.KIND:
            # OPERATION HOG (2026-11-23): az oldal címe, a kártya-főcím, az elemzés és a tényvonalak (összecsukva), a
            # tweet-szöveg karakterszámmal és a mód (válasz / idézet / saját poszt); ha az oldal már kint van, az is
            d.update(hog.kartya(p))
        out.append(d)
    return out


@_vedett
async def api_draft_dont(request: Request):
    """POST /api/ui/draft/dont {id, dontes: approve|reject} — a Bridge `action_draft_decide` eszközén át (az hozza
    létre jóváhagyáskor a naptáreseményt; a felület nem ír mellé második utat)."""
    body = await request.json()
    dontes = str(body.get("dontes") or "")
    if dontes not in ("approve", "reject"):
        return JSONResponse({"hiba": "a döntés 'approve' vagy 'reject'"}, status_code=400)
    try:
        did = int(body.get("id"))
    except (TypeError, ValueError):
        return JSONResponse({"hiba": "hiányzó vagy rossz azonosító"}, status_code=400)
    eredmeny = await _DEPS["draft_dont"](did, dontes)
    if isinstance(eredmeny, dict) and eredmeny.get("error"):
        return JSONResponse({"hiba": eredmeny["error"], "eredmeny": eredmeny}, status_code=409)
    return JSONResponse({"ok": True, "eredmeny": eredmeny})


# ══ 8/B. „MIT TETTEM” (2026-11-29, bizalom.py) ══════════════════════════════
#
# A bizalmi kapu naplója: minden lefutott, nem-olvasó lépés — művelet, címzett, idő, a Kommandant idézete („mert ezt
# mondtad”), a kör ára. Árnyékban mellette: mit döntött volna a kapu. A bizonytalan (megszakadt) lépés kiemelve: a
# Bridge nem ismétli, a Kommandant ellenőrzi. Csak olvas; a nyom a Postgresben (szálon), a sorok a közös get_db-n.
MIT_TETTEM_IDOKORLAT_S = 8.0


@_vedett
async def api_mit_tettem(request: Request):
    try:
        nap = max(1, min(60, int(request.query_params.get("nap") or 14)))
    except ValueError:
        nap = 14
    try:
        adat = await asyncio.wait_for(asyncio.to_thread(bizalom.mit_tettem, get_db=_DEPS["get_db"], nap=nap),
                                      MIT_TETTEM_IDOKORLAT_S)
    except asyncio.TimeoutError:
        return JSONResponse({"hiba": f"a napló {MIT_TETTEM_IDOKORLAT_S:.0f} mp alatt nem jött meg"}, status_code=504)
    return JSONResponse(adat)


# ══ 9. ÁLLAPOT (bal sáv + munkapad) ══════════════════════════════════════

def _esemenyek(conn) -> list[dict]:
    out = []
    try:
        for r in conn.execute("SELECT id, title, description, status, assigned_to, assigned_by, updated_at "
                              "FROM tasks ORDER BY updated_at DESC LIMIT 8").fetchall():
            out.append({"tipus": "feladat", "id": r["id"], "cim": r["title"], "allapot": r["status"],
                        "ki": f"{r['assigned_by']} → {r['assigned_to']}", "ido": r["updated_at"],
                        "reszlet": (r["description"] or "")[:600]})
    except Exception:  # noqa: BLE001
        pass
    try:
        for r in conn.execute("SELECT d.id, d.topic, d.status, d.created_by, d.created_at, "
                              "MAX(e.timestamp) AS utolso, COUNT(e.id) AS db FROM discussions d "
                              "LEFT JOIN discussion_entries e ON e.discussion_id = d.id "
                              "GROUP BY d.id ORDER BY COALESCE(MAX(e.timestamp), d.created_at) DESC LIMIT 6").fetchall():
            out.append({"tipus": "vita", "id": r["id"], "cim": r["topic"], "allapot": r["status"],
                        "ki": r["created_by"], "ido": r["utolso"] or r["created_at"], "db": r["db"]})
    except Exception:  # noqa: BLE001
        pass
    try:
        for r in conn.execute("SELECT id, kind, session, asof, created_at FROM briefs WHERE lang = 'hu' "
                              "ORDER BY id DESC LIMIT 4").fetchall():
            nev = {"economic": "Gazdasági brief", "area": "Térségi brief"}.get(r["kind"], f"Brief ({r['kind']})")
            out.append({"tipus": "brief", "id": r["id"], "cim": f"{nev} · {r['session']}", "allapot": "kész",
                        "ki": "bridge", "ido": r["created_at"]})
    except Exception:  # noqa: BLE001
        pass
    out.sort(key=lambda e: e.get("ido") or "", reverse=True)
    return out[:14]


def _vitak(conn) -> list[dict]:
    try:
        return [{"id": r["id"], "cim": r["topic"], "ki": r["created_by"], "ido": r["created_at"]}
                for r in conn.execute("SELECT id, topic, created_by, created_at FROM discussions WHERE status = 'open' "
                                      "ORDER BY created_at DESC LIMIT 12").fetchall()]
    except Exception:  # noqa: BLE001
        return []


# ══ 9/0. KÖZÖS FELADATOK (ai_tasks — Kimi, DeepSeek, GLM közös munkája) ═══════
#
# A Kommandant (11-23): „nem látom a boardon … azt se látom a dashboardon, h meg lettek kérdezve”. Az `ai_task`
# MCP-eszköz (server.py) feladatai: a három ügynök dolgozik rajta, a végén a szintézis. A lista a munkapadon jön az
# `allapot`-tal (12 mp-enként), tartalom nélkül; a részletek (leírás, ügynökönként a teljes válasz a modellel, a
# szintézis, a DOCX-export) kattintásra a `/api/ui/feladat/{id}`-ről. Csak olvas, a közös `get_db()`-n át.
#
# A „pending” önmagában semmit nem mond (a dispatch-mód a futás alatt végig „pending”, a broadcast „running”), ezért
# az állapot az `ai_task_results` soraiból jön:
#   * broadcast: a három ügynök egyenként ír → „n/3 ügynök kész”;
#   * dispatch: az ügynökök sorai EGYSZERRE jönnek, a darabszámuk addig nincs a DB-ben → „ügynökök dolgoznak”;
#   * minden ügynök kész, szintézis még nincs → „összefoglaló készül”; `completed` → „kész”;
#   * `failed` vagy `no_usable_agent_result` → „hibás” a kóddal; 3 óra csend befejezés nélkül → „megakadt”.
#
# HOZZÁSZÓLÁS (11-23, a Kommandant: „abba is bele kéne tudnom szólni”): `POST /api/ui/feladat/{id}/hozzaszolas`
# egy FOLYTATÓ közös feladatot indít a meglévő `ai_task` eszközön át (deps["ai_task_indit"]). Címe
# „↳ #<eredeti>: <cím>” — új oszlop nincs, a kapcsolat a címelőtagból jön; a hozzászólás a kontextus elején áll,
# onnan olvassuk vissza. Az ügynökök csak a Kommandant szövegét és a feladat anyagát kapják (cím, leírás, a korábbi
# válaszok rövidítve) — tudásbázist, memóriát, levelet, naptárt nem; az őrök az `ai_task` úton változatlanok.

KOZOS_FELADAT_MAX = 10
SZINTEZIS = "szintézis"
DISPATCH_SZEREP = "Pyramid dispatch"
#: 11-29 (07/D, automatizmus.py): a modell nélküli lépés sora — egyetlen „ügynök”, mint a dispatch (nem vár Kimire, GLM-re)
AUTOMATIZMUS_SZEREP = "automatizmus (modell nélküli lépés)"
FAJL_SZEREP = "📎 Generált fájl"
MEGAKADT_S = 3 * 3600
AI_TASK_NEV = {"kimi": "Kimi", "deepseek": "DeepSeek", "glm5": "GLM", "leutnant": "Leutnant", SZINTEZIS: "Összefoglaló",
               "automatizmus": "Automatizmus (modell nélkül)"}
_HIBA_ELEJE = ("ERROR:", "TIMEOUT", "(no response)")
_FAJL_RE = re.compile(r"file_id=(\d+), formátum=(\w+)")
_SZINTEZIS_MODELL_RE = re.compile(r"\b(kimi|deepseek|glm5|none)\b")
#: a folytató feladat címe és a hozzászólás keretezése a kontextusban (ebből olvassuk vissza)
FOLYTATAS_RE = re.compile(r"^↳ #(\d+): ")
HOZZASZOLAS_FEJ = "A KOMMANDANT HOZZÁSZÓLÁSA: "
HOZZASZOLAS_LAB = "\n— erre reagálj elsőként, ehhez igazítsd a választ."
_HOZZASZOLAS_RE = re.compile(re.escape(HOZZASZOLAS_FEJ) + r"(.*?)" + re.escape(HOZZASZOLAS_LAB), re.S)
HOZZASZOLAS_MAX = 4000
#: az `ai_task` a kontextust 10 000 karakterre vágja — ebbe kell beférnie a hozzászólásnak és a korábbi válaszoknak
KONTEXTUS_KERET = 9800
VALASZ_RESZLET_MAX = 3000
LEIRAS_RESZLET_MAX = 1500


def _ts(iso) -> float | None:
    if not iso:
        return None
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def _sor_hibas(sor: dict) -> bool:
    return bool(sor.get("error_code")) or str(sor.get("eleje") or "").lstrip().startswith(_HIBA_ELEJE)


def _fajl_sor(sor: dict) -> bool:
    return str(sor.get("role") or "").startswith(FAJL_SZEREP)


def _ugynok_sor(sor: dict) -> bool:
    return sor.get("agent") != SZINTEZIS and not _fajl_sor(sor)


def feladat_allapot(task: dict, sorok: list[dict], most: float | None = None) -> dict:
    """Beszédes állapot egy `ai_tasks` sorhoz. `task`: status, error_code, created_at; `sorok`: az `ai_task_results`
    sorai id szerint (agent, role, error_code, eleje = a tartalom eleje, timestamp)."""
    most = _most() if most is None else most
    status = str(task.get("status") or "pending").lower()
    kod = str(task.get("error_code") or "")
    ugynok_sorok = [s for s in sorok if _ugynok_sor(s)]
    szint = [s for s in sorok if s.get("agent") == SZINTEZIS]
    dispatch = any(s.get("role") in (DISPATCH_SZEREP, AUTOMATIZMUS_SZEREP) for s in ugynok_sorok)
    kesz = list(dict.fromkeys(s["agent"] for s in ugynok_sorok))
    hibas = list(dict.fromkeys(s["agent"] for s in ugynok_sorok if _sor_hibas(s)))
    if dispatch:
        vart = list(kesz)                                  # a dispatch egyszerre írja az összes ügynökét
    elif status == "pending" and not kesz:
        vart = None                                        # dispatch fut (vagy épp indul): a létszám nincs a DB-ben
    else:
        vart = list(LLM_UGYNOKOK) + [a for a in kesz if a not in LLM_UGYNOKOK]
    szint_kod = next((s["error_code"] for s in szint if s.get("error_code")), "")
    utolso = max([task.get("created_at")] + [s.get("timestamp") for s in sorok], key=lambda x: _ts(x) or 0)
    reszlet = []
    if status == "failed" or kod == "no_usable_agent_result" or szint_kod:
        szoveg, fajta = "hibás", "hiba"
        kod = kod or szint_kod or next((s["error_code"] for s in ugynok_sorok if s.get("error_code")), "")
    elif status == "completed":
        szoveg, fajta = "kész", "kesz"
        if len(kesz) > 1 and not szint:
            reszlet.append("összefoglaló nélkül")
    elif most - (_ts(utolso) or most) > MEGAKADT_S:
        szoveg, fajta = "megakadt", "hiba"
        reszlet.append(f"{int((most - _ts(utolso)) // 3600)} órája nincs új eredmény, és nem fejeződött be")
    elif vart is None:
        szoveg, fajta = "ügynökök dolgoznak", "fut"
    elif len(kesz) < len(vart):
        szoveg, fajta = f"{len(kesz)}/{len(vart)} ügynök kész", "fut"
    elif not szint and len(vart) > 1:
        szoveg, fajta = "összefoglaló készül", "fut"
    else:
        szoveg, fajta = "lezárás…", "fut"
    if hibas and fajta != "hiba":
        reszlet.append(f"hibás: {', '.join(AI_TASK_NEV.get(a, a) for a in hibas)}")
    ugynokok = [{"id": a, "nev": AI_TASK_NEV.get(a, a),
                 "allapot": "hiba" if a in hibas else "kesz" if a in kesz else "var"}
                for a in (vart if vart is not None else kesz)]
    return {"allapot": status, "allapot_szoveg": szoveg, "fajta": fajta, "hibakod": kod or None,
            "valaszolt": len(kesz), "vart": len(vart) if vart is not None else None, "ugynokok": ugynokok,
            "szintezis": bool(szint), "mod": "dispatch" if dispatch else "broadcast" if vart is not None else None,
            "utolso": utolso, "reszlet": " · ".join(reszlet) or None}


def _feladat_sorok(conn, where: str, params: tuple, *, oszlopok: str = "id, title, assigned_by, status, created_at, "
                   "completed_at") -> list[dict]:
    """`ai_tasks` sorok dictként; a régi sémán (nincs `error_code` oszlop) is megy."""
    try:
        sorok = conn.execute(f"SELECT {oszlopok}, COALESCE(error_code, '') AS error_code FROM ai_tasks {where}",
                             params).fetchall()
    except Exception:  # noqa: BLE001 — migrálatlan DB: a hibakód nélkül
        sorok = conn.execute(f"SELECT {oszlopok}, '' AS error_code FROM ai_tasks {where}", params).fetchall()
    return [dict(r) for r in sorok]


def _eredmeny_sorok(conn, task_ids: list[int], *, teljes: bool = False) -> dict[int, list[dict]]:
    """task_id → az `ai_task_results` sorai id szerint. `teljes=False`: csak a tartalom eleje (a listához)."""
    if not task_ids:
        return {}
    q = ",".join("?" * len(task_ids))
    tartalom = "content" if teljes else "''"
    alap = (f"SELECT id, task_id, agent, role, {{kod}} AS error_code, substr(content, 1, 40) AS eleje, "
            f"{tartalom} AS content, timestamp FROM ai_task_results WHERE task_id IN ({q}) ORDER BY id")
    try:
        sorok = conn.execute(alap.format(kod="COALESCE(error_code, '')"), task_ids).fetchall()
    except Exception:  # noqa: BLE001 — migrálatlan DB
        sorok = conn.execute(alap.format(kod="''"), task_ids).fetchall()
    out: dict[int, list[dict]] = {}
    for r in sorok:
        out.setdefault(r["task_id"], []).append(dict(r))
    return out


def _elozmeny_id(cim: str) -> int | None:
    m = FOLYTATAS_RE.match(cim or "")
    return int(m.group(1)) if m else None


def _hozzaszolas(kontextus: str) -> str | None:
    m = _HOZZASZOLAS_RE.search(kontextus or "")
    return m.group(1).strip() if m else None


def _lista_elem(t: dict, sorok: list[dict], most: float | None = None) -> dict:
    return {"id": t["id"], "cim": t["title"], "ki": t["assigned_by"], "ido": t["created_at"],
            "kesz_ido": t.get("completed_at"), "elozmeny": _elozmeny_id(t["title"]),
            **feladat_allapot(t, sorok, most)}


def kozos_feladatok(conn, limit: int = KOZOS_FELADAT_MAX, most: float | None = None) -> list[dict]:
    """A munkapad listája: a legutóbbi `limit` közös feladat, tartalom nélkül, beszédes állapottal."""
    try:
        tasks = _feladat_sorok(conn, "ORDER BY id DESC LIMIT ?", (limit,))
    except Exception:  # noqa: BLE001 — régi DB / teszt: a tábla hiánya nem hiba
        return []
    sorok = _eredmeny_sorok(conn, [t["id"] for t in tasks])
    return [_lista_elem(t, sorok.get(t["id"], []), most) for t in tasks]


def _szintezis_modell(role: str) -> str | None:
    m = _SZINTEZIS_MODELL_RE.search(role or "")
    nev = m.group(1) if m else ("kimi" if (role or "").startswith("Koordinátori összefoglaló") else None)
    return None if nev in (None, "none") else nev


def _modell(ugynok: str | None, mod: str) -> str | None:
    f = _DEPS.get("ai_task_modell")
    return f(ugynok, mod) if (f and ugynok) else None


def feladat_reszletek(conn, fid: int) -> dict | None:
    tasks = _feladat_sorok(conn, "WHERE id = ?", (fid,), oszlopok="id, title, description, context, assigned_by, "
                           "status, created_at, completed_at")
    if not tasks:
        return None
    t = tasks[0]
    sorok = _eredmeny_sorok(conn, [fid], teljes=True).get(fid, [])
    alap = _lista_elem(t, sorok)
    mod = "dispatch" if alap["mod"] == "dispatch" else "broadcast"
    valaszok, fajlok, szintezis = [], [], None
    for s in sorok:
        if _fajl_sor(s):
            m = _FAJL_RE.search(s["content"] or "")
            if m:
                fajlok.append({"ugynok": s["agent"], "nev": AI_TASK_NEV.get(s["agent"], s["agent"]),
                               "formatum": m.group(2), "url": f"/api/uploads/{m.group(1)}/download"})
            continue
        if s["agent"] == SZINTEZIS:
            ki = _szintezis_modell(s["role"])
            szintezis = {"szoveg": s["content"], "szerep": s["role"], "ido": s["timestamp"],
                         "hibakod": s["error_code"] or None, "ugynok": ki, "modell": _modell(ki, "szintezis")}
            continue
        valaszok.append({"ugynok": s["agent"], "nev": AI_TASK_NEV.get(s["agent"], s["agent"]),
                         "modell": _modell(s["agent"], mod), "szerep": s["role"], "szoveg": s["content"],
                         "ido": s["timestamp"], "hibakod": s["error_code"] or None, "hibas": _sor_hibas(s)})
    # FOLYTATÁS: vissza az eredetire, és előre a hozzászólásokból indult folytatásokra (a címelőtagból)
    elozmeny = None
    if alap["elozmeny"]:
        e = _feladat_sorok(conn, "WHERE id = ?", (alap["elozmeny"],))
        elozmeny = {"id": e[0]["id"], "cim": e[0]["title"]} if e else None
    foly = _feladat_sorok(conn, "WHERE title LIKE ? ORDER BY id", (f"↳ #{fid}: %",),
                          oszlopok="id, title, context, assigned_by, status, created_at, completed_at")
    foly_sorok = _eredmeny_sorok(conn, [f["id"] for f in foly])
    folytatasok = [{**_lista_elem(f, foly_sorok.get(f["id"], [])), "hozzaszolas": _hozzaszolas(f["context"])}
                   for f in foly]
    return {**alap, "leiras": t["description"], "kontextus": t["context"] or "",
            "hozzaszolas": _hozzaszolas(t["context"]) if alap["elozmeny"] else None,
            "valaszok": valaszok, "szintezis": szintezis, "fajlok": fajlok,
            "elozmeny_feladat": elozmeny, "folytatasok": folytatasok,
            "export": f"/api/ai_tasks/{fid}/export" if alap["allapot"] == "completed" and sorok else None}


def folytatas_argumentumok(r: dict, szoveg: str) -> dict:
    """A hozzászólásból indított folytató feladat `ai_task`-argumentumai. A kontextus legelején a Kommandant szövege,
    alatta az eredeti cím és leírás, aztán ügynökönként a korábbi válasz rövidítve (a 10 000 karakteres keretben)."""
    eredeti_cim = FOLYTATAS_RE.sub("", r["cim"]) if r.get("elozmeny") else r["cim"]
    fej = (f"{HOZZASZOLAS_FEJ}{szoveg}{HOZZASZOLAS_LAB}\n\n"
           f"=== AZ EREDETI KÖZÖS FELADAT (#{r['id']}) ===\nCÍM: {eredeti_cim}\n"
           f"LEÍRÁS: {(r.get('leiras') or '')[:LEIRAS_RESZLET_MAX]}\n")
    valaszok = [v for v in r["valaszok"] if not v["hibas"]] or r["valaszok"]
    darab = max(1, len(valaszok))
    jut = max(400, min(VALASZ_RESZLET_MAX, (KONTEXTUS_KERET - len(fej)) // darab - 80))
    blokkok = []
    for v in valaszok:
        t = v["szoveg"] or ""
        blokkok.append(f"\n=== {v['nev'].upper()} KORÁBBI VÁLASZA{' (rövidítve)' if len(t) > jut else ''} ===\n"
                       f"{t[:jut]}")
    kontextus = (fej + "".join(blokkok))[:KONTEXTUS_KERET]
    args = {"title": f"↳ #{r['id']}: {eredeti_cim}"[:300], "assigned_by": "kommandant", "context": kontextus,
            "description": (f"A Kommandant hozzászólt a #{r['id']}-es közös feladathoz. Reagálj a hozzászólására "
                            "elsőként, aztán ahhoz igazítva add meg a javított, teljes válaszodat. A hozzászólás, az "
                            "eredeti feladat és a korábbi válaszok a kontextusban vannak.")}
    if r.get("mod") == "dispatch" and valaszok:
        # dispatch-ban a kontextus nem jut el az ügynökökhöz: a promptjukba kerül, ügynökönként a saját szerepével
        args["agent_tasks"] = json.dumps({v["ugynok"]: {
            "prompt": (f"{args['description']}\n\n{kontextus}\n\nTE: {v['nev']} vagy — a fenti „{v['nev'].upper()} "
                       "KORÁBBI VÁLASZA” a TE részfeladatod volt; azt folytasd a Kommandant hozzászólása szerint."),
            "max_tokens": 8000} for v in valaszok}, ensure_ascii=False)
    return args


@_vedett
async def api_feladat(request: Request):
    """GET /api/ui/feladat/{id}: egy közös feladat részletei — leírás, ügynökönként a teljes válasz a modellel, a
    szintézis, a fájlok, a DOCX-export (ha kész), és a folytatások (hozzászólások) mindkét irányban."""
    fid = int(request.path_params["feladat_id"])
    conn = _DEPS["get_db"]()
    try:
        r = feladat_reszletek(conn, fid)
    finally:
        conn.close()
    if r is None:
        return JSONResponse({"hiba": "nincs ilyen közös feladat"}, status_code=404)
    return JSONResponse(r)


@_vedett
async def api_feladat_hozzaszolas(request: Request):
    """POST /api/ui/feladat/{id}/hozzaszolas {szoveg} → új folytató közös feladat az `ai_task` eszközön át."""
    fid = int(request.path_params["feladat_id"])
    body = await request.json()
    szoveg = str((body or {}).get("szoveg") or "").strip() if isinstance(body, dict) else ""
    if not szoveg:
        return JSONResponse({"hiba": "üres hozzászólás"}, status_code=400)
    if len(szoveg) > HOZZASZOLAS_MAX:
        return JSONResponse({"hiba": f"túl hosszú (legfeljebb {HOZZASZOLAS_MAX} karakter)"}, status_code=400)
    if not _DEPS.get("ai_task_indit"):
        return JSONResponse({"hiba": "a közös feladat indítása nincs bekötve"}, status_code=503)
    conn = _DEPS["get_db"]()
    try:
        r = feladat_reszletek(conn, fid)
    finally:
        conn.close()
    if r is None:
        return JSONResponse({"hiba": "nincs ilyen közös feladat"}, status_code=404)
    args = folytatas_argumentumok(r, szoveg)
    eredmeny = await _DEPS["ai_task_indit"](args)
    uj = (eredmeny or {}).get("task_id") if isinstance(eredmeny, dict) else None
    if not uj:
        hiba = (eredmeny or {}).get("error") if isinstance(eredmeny, dict) else None
        return JSONResponse({"hiba": hiba or "az ai_task nem indult el", "eredmeny": eredmeny}, status_code=502)
    logger.info("ui_kabin: hozzászólás a #%d közös feladathoz → folytatás #%s (%s)", fid, uj,
                "dispatch" if "agent_tasks" in args else "broadcast")
    return JSONResponse({"ok": True, "id": uj, "elozmeny": fid, "cim": args["title"],
                         "mod": "dispatch" if "agent_tasks" in args else "broadcast"})


TANULO_IDOKORLAT_S = 4.0
_TANULO_FIGY: dict[str, float] = {}         # hibaszöveg → az utolsó figyelmeztetés ideje (a kliens 12 mp-enként kérdez)


def _tanulo_figyelmeztet(ok: str) -> None:
    most = _most()
    if most - _TANULO_FIGY.get(ok, 0.0) > 600:
        _TANULO_FIGY[ok] = most
        logger.warning("ui_kabin: a Tanuló kártya üres marad: %s", ok)


async def _tanulo_allapot() -> dict | None:
    """A munkapad „Tanuló” kártyájának adata (`tanulo_bekotes.kabin_allapot()`, 60 mp-es gyorstárral, a PG miatt
    szálon). Az állapot-lekérdezés SOHA nem bukik el miatta: hiányzó modul, hiba, időtúllépés vagy nem JSON-adat → None."""
    try:
        import tanulo_bekotes
        t = await asyncio.wait_for(asyncio.to_thread(tanulo_bekotes.kabin_allapot), TANULO_IDOKORLAT_S)
    except asyncio.TimeoutError:
        _tanulo_figyelmeztet(f"a tanuló állapota {TANULO_IDOKORLAT_S:.0f} mp alatt nem jött meg")
        return None
    except Exception as e:  # noqa: BLE001 — ImportError is: a D-modul nélkül is él a kabin
        _tanulo_figyelmeztet(f"{type(e).__name__}: {str(e)[:200]}")
        return None
    if t is None:
        return None
    if not isinstance(t, dict):
        _tanulo_figyelmeztet(f"a kabin_allapot nem szótárat adott ({type(t).__name__})")
        return None
    try:
        json.dumps(t, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        _tanulo_figyelmeztet(f"a kabin_allapot nem JSON-adat: {e}")
        return None
    return t


@_vedett
async def api_allapot(request: Request):
    token = _DEPS["bot_token"]()
    k_faber = faber_relay.kulcs(token)
    conn = _DEPS["get_db"]()
    try:
        utolsok, utolso_id = _utolsok(conn, k_faber)
        kartyak = faber_kartyak(conn, k_faber)
        draftok = _draftok(conn)
        esemenyek = _esemenyek(conn)
        vitak = _vitak(conn)
        kozos = kozos_feladatok(conn)
        try:
            feladat_ugynokok = feladat_ugynok.lista(conn)
        except Exception as e:  # noqa: BLE001 — régi DB / teszt: a recept-tábla hiánya nem hiba
            logger.warning("ui_kabin: a feladat-ügynökök nem olvashatók: %s", e)
            feladat_ugynokok = []
        try:
            hb = conn.execute("SELECT * FROM heartbeats").fetchall()
        except Exception:  # noqa: BLE001
            hb = []
    finally:
        conn.close()
    jelenlet = _DEPS["jelenlet"](hb) if _DEPS.get("jelenlet") else {}
    elerhetoseg = _DEPS["ugynokok"]() if _DEPS.get("ugynokok") else {}
    ugynokok = []
    for uid, (nev, szerep) in UGYNOKOK.items():
        e = elerhetoseg.get(uid, {})
        u = utolsok.get(uid) or {}
        utoljara = u.get("ido")
        if uid == "faber":
            hb_faber = (jelenlet.get("faber") or {}).get("last_seen")
            utoljara = max(filter(None, [utoljara, hb_faber]), default=None)
        ugynokok.append({"id": uid, "nev": nev, "szerep": szerep, "elerheto": bool(e.get("elerheto", uid == "faber")),
                         "modell": e.get("modell"), "megjegyzes": e.get("megjegyzes"), "utoljara": utoljara,
                         "utolso": u or None,
                         "fut": any(k["ugynok"] == uid and k["allapot"] == "fut" for k in _KOROK.values())})
    for f in feladat_ugynokok:
        u = utolsok.get(f["id"]) or {}
        megj = f["allapot_szoveg"] + (f" · köv.: {f['kovetkezo_szoveg']}" if f.get("kovetkezo_szoveg") else "")
        ugynokok.append({"id": f["id"], "nev": f["nev"], "szerep": f["utemezes_szoveg"],
                         "elerheto": f["allapot"] == "aktiv", "modell": None, "megjegyzes": megj,
                         "utoljara": u.get("ido") or (f.get("utolso_futas") or {}).get("ido"), "utolso": u or None,
                         "fut": f["fut"], "feladat_ugynok": f})
    postalada = utolsok.get("postalada")
    tanulo = await _tanulo_allapot()
    return JSONResponse({
        "most": _iso(),
        "ugynokok": ugynokok,
        "postalada": postalada,
        "vitak": vitak,
        "peldanyok": {k: v for k, v in jelenlet.items() if k in ("cli-claus", "web-claus")},
        "jovahagyas": {"faber": [_kartya_kifele(c) for c in kartyak if c["var_dontesre"]],
                       "faber_friss": [_kartya_kifele(c) for c in kartyak if not c["var_dontesre"]][:4],
                       "draftok": draftok},
        "esemenyek": esemenyek,
        "kozlesek": _kozlesek(),
        "kozos_feladatok": kozos,
        "llm_kapu": _DEPS["llm_allapot"]() if _DEPS.get("llm_allapot") else None,
        "tanulo": tanulo,
        "bizalom": {"mod": bizalom.mod(), "mod_nev": bizalom.MOD_NEV[bizalom.mod()],
                    "bizonytalan": bizalom.bizonytalan_szam(_DEPS["get_db"])},
        # 11-29 (Opus-prompt 03): a Kommandantra váró böngésző-átvételek (bíbor jelvény a bal sávban)
        "bongeszo": {"var": len(_ugy().atvetelek())},
        # 11-29 (Opus-prompt 04): a jóváhagyásra váró felfedezett eljárások és az elavultak (bíbor jelvény)
        "eljarasok": await _eljaras_jelzes(),
        # 11-29 (Opus-prompt 05): a hibás adatforrások (bíbor jelvény) és a munkapad „Csatornák” kártyája
        "adat": await _gyorstar("adat_jelzes", _adat_jelzes_fv, {"hibas": 0, "elo": 0}),
        "csatornak": await _gyorstar("csatornak", _csatornak_fv, None),
        # 11-29 (Opus-prompt 07/B): a homokozó mai futásai (a bal sáv számlálója)
        "gep": await _gyorstar("gep_jelzes", _gep_jelzes_fv, {"ma": 0, "hibas": 0}),
        # 11-29 (Opus-prompt 07/C): a felvett szolgáltatások száma és a hibásak (a bal sáv számlálója)
        "szolgaltatasok": await _gyorstar("mcp_jelzes", _mcp_jelzes_fv, {"db": 0, "hibas": 0}),
        # 11-29 (Opus-prompt 08/A): a döntésre váró előkészített ügyek (bíbor számláló a bal sávban)
        "elokeszites": await _gyorstar("elokeszites_jelzes", _elokeszites_jelzes_fv, {"var": 0, "nyitott": 0}),
        # 11-30 (Opus-prompt 12/2): a döntésre váró lejáratok — kérdés és függő naptár-javaslat (bíbor számláló)
        "lejaratok": await _gyorstar("lejaratok_jelzes", _lejaratok_jelzes_fv, {"var": 0, "db": 0}),
        # 11-30 (Opus-prompt 12/6): a döntésre váró egyezési kérdés és nem biztos ígéret (bíbor számláló)
        "emberek": await _gyorstar("emberek_jelzes", _emberek_jelzes_fv, {"var": 0, "db": 0}),
        # 11-30 (Opus-prompt 14): az ügyek — a megnyitásra váró tervezet és a Kommandantra váró ügy (bíbor számláló)
        "ugyek": await _gyorstar("ugyek_jelzes", _ugyek_jelzes_fv, {"var": 0, "db": 0}),
        # 11-30 (Opus-prompt 12/7): a Fül — a jóváhagyásra váró felvétel (bíbor) és ami most dolgozik
        "ful": await _gyorstar("ful_jelzes", _ful_jelzes_fv, {"var": 0, "dolgozik": 0, "db": 0}),
        # 11-30 (Opus-prompt 08/B): a feladat-főkönyv — a munkapad „Feladatok” blokkja (rád vár: bíbor)
        "fokonyv": await _gyorstar("fokonyv", _fokonyv_fv, {"feladatok": [], "var": 0, "dolgozik": 0}),
        # 11-30 (Opus-prompt 10): a Kassza — a munkapad kártyája az LLM-költés alatt (feltöltés / kézi egyenleg: bíbor)
        "kassza": await _gyorstar("kassza", _kassza_fv, None),
        "feladat_ugynok_modellek": feladat_ugynok.MODELL_VALASZTEK,
        # 12-02 (Hermes 3. hullám, kezdemenyezes.py): a függő automatizmus-javaslatok és a nyitott incidensek
        "kezdemenyezes": await _gyorstar("kezdemenyezes", kezdemenyezes.kabin_allapot, None),
        "utolso_id": utolso_id,
    })


def _pv():
    """A Pyramid-vita modul (pyramid/vita.py) a kabin tárolójával (élesben ugyanaz a `server.get_db`; tesztben a kabin
    saját DB-je)."""
    from pyramid import vita as pv
    if pv._DEPS.get("get_db") is not _DEPS["get_db"]:
        pv._DEPS["get_db"] = _DEPS["get_db"]
    return pv


@_vedett
async def api_vita(request: Request):
    """GET /api/ui/vita/{id}: a vita bejegyzései — Pyramid-vitánál az állapottal együtt (kör, következő szóló,
    álláspont-térkép, határozati javaslat, parancsok tételállapottal), a bejegyzéseken a kör-címkével.
    POST {szoveg, parancs?}: a Kommandant HOZZÁSZÓLÁSA (a következő szóló neki válaszol; lezárt vitán új kör) vagy
    PARANCSA (jóváhagy és utasít: a szavaiból feladatlista, azonnali végrehajtás). Régi vitán a hozzászólás
    Pyramid-vitává alakítja (ha a PYRAMID_VITA be van kapcsolva) — eddig a kabin hozzászólása senkit nem indított el."""
    vid = int(request.path_params["vita_id"])
    pv = _pv()
    if request.method == "POST":
        body = await request.json()
        szoveg = str(body.get("szoveg") or "").strip()
        parancs = bool(body.get("parancs"))
        if not szoveg:
            return JSONResponse({"hiba": "üres hozzászólás"}, status_code=400)
        st, d = pv.betolt(vid)
        if d is None:
            return JSONResponse({"hiba": "nincs ilyen vita"}, status_code=404)
        if st is None and pv.bekapcsolva():
            pv.atalakit(vid, indit=not parancs)
            st, d = pv.betolt(vid)
        if st is not None:
            out = pv.parancs(vid, szoveg[:8000]) if parancs else pv.hozzaszol(vid, szoveg[:8000], "kommandant")
            if not out.get("ok"):
                return JSONResponse({"hiba": out.get("hiba") or "nem sikerült"}, status_code=400)
        elif parancs:
            return JSONResponse({"hiba": "a Pyramid-vita ki van kapcsolva — parancsból nem indul végrehajtás"},
                                status_code=400)
        else:
            conn = _DEPS["get_db"]()
            try:
                conn.execute("INSERT INTO discussion_entries (discussion_id, instance, content, timestamp) "
                             "VALUES (?, 'kommandant', ?, ?)", (vid, szoveg[:8000], _iso()))
                conn.commit()
            finally:
                conn.close()
    conn = _DEPS["get_db"]()
    try:
        d = conn.execute("SELECT * FROM discussions WHERE id = ?", (vid,)).fetchone()
        if not d:
            return JSONResponse({"hiba": "nincs ilyen vita"}, status_code=404)
        bej = conn.execute("SELECT id, instance, content, timestamp FROM discussion_entries WHERE discussion_id = ? "
                           "ORDER BY timestamp ASC", (vid,)).fetchall()
    finally:
        conn.close()
    st = pv.allapot_ertelmez(d["resolution"])
    if st is not None:
        pv.ujraeleszt(vid, st)        # a Bridge újraindulása után a „fut” vita és a végrehajtás-figyelők folytatódnak
    meta = (st or {}).get("bej") or {}
    return JSONResponse({"id": d["id"], "cim": d["topic"], "kontextus": d["context"], "allapot": d["status"],
                         "dontes": None if st is not None else d["resolution"], "ki": d["created_by"],
                         "ido": d["created_at"], "pyramid": pv.nezet(st, vid) if st is not None else None,
                         "pyramid_elerheto": pv.bekapcsolva(),
                         "bejegyzesek": [{"id": b["id"], "ki": b["instance"], "szoveg": b["content"],
                                          "ido": b["timestamp"], "meta": meta.get(str(b["id"]))} for b in bej]})


@_vedett
async def api_vita_muvelet(request: Request):
    """POST /api/ui/vita/{id}/muvelet {muvelet, ertek?}: tovabb (a körök között várakozó / leállított vita megy
    tovább; lezárt vitán új kör), leallit (költségvédelem: a motor megáll), varj_ram (ertek: true/false — megálljon-e
    minden kör után), pyramid (régi vita → Pyramid-vita, az R1 indul)."""
    vid = int(request.path_params["vita_id"])
    pv = _pv()
    body = await request.json()
    m = str(body.get("muvelet") or "")
    st, d = pv.betolt(vid)
    if d is None:
        return JSONResponse({"hiba": "nincs ilyen vita"}, status_code=404)
    if m == "pyramid":
        out = pv.atalakit(vid)
    elif st is None:
        return JSONResponse({"hiba": "ez nem Pyramid-vita"}, status_code=400)
    elif m == "tovabb":
        out = pv.tovabb(vid)
    elif m == "leallit":
        out = pv.leallit(vid)
    elif m == "varj_ram":
        out = pv.varj_ram(vid, bool(body.get("ertek")))
    else:
        return JSONResponse({"hiba": f"ismeretlen művelet: {m!r}"}, status_code=400)
    if not out.get("ok"):
        return JSONResponse({"hiba": out.get("hiba") or "nem sikerült"}, status_code=400)
    return JSONResponse(out)


@_vedett
async def api_vita_uj(request: Request):
    """POST /api/ui/vita/uj {tema, kontextus, korok?, varj_ram?}: új Pyramid-vita a kabinból (a Kommandant indítja)."""
    pv = _pv()
    body = await request.json()
    out = pv.letrehoz(str(body.get("tema") or ""), str(body.get("kontextus") or ""), ki="kommandant",
                      korok=body.get("korok"), varj_ram=body.get("varj_ram", True) is not False)
    if not out.get("ok"):
        return JSONResponse({"hiba": out.get("hiba") or "nem sikerült"}, status_code=400)
    return JSONResponse(out)


@_vedett
async def api_brief(request: Request):
    bid = int(request.path_params["brief_id"])
    conn = _DEPS["get_db"]()
    try:
        r = conn.execute("SELECT id, kind, session, asof, payload, created_at FROM briefs WHERE id = ?",
                         (bid,)).fetchone()
    finally:
        conn.close()
    if not r:
        return JSONResponse({"hiba": "nincs ilyen brief"}, status_code=404)
    p = _json(r["payload"])
    szoveg = p.get("telegram_digest") or p.get("macro_review") or p.get("osszefoglalo") or ""
    if not isinstance(szoveg, str) or not szoveg.strip():
        szoveg = "```\n" + json.dumps(p, ensure_ascii=False, indent=1)[:6000] + "\n```"   # nincs emberi kivonat
    return JSONResponse({"id": r["id"], "fajta": r["kind"], "ido": r["created_at"],
                         "szoveg": tg_szoveg(szoveg, "feldwebel")["szoveg"]})


# ══ 9/A. FELADAT-ÜGYNÖKÖK (feladat_ugynok.py) ═════════════════════════════

UGYNOK_MEZOK = ("nev", "feladat", "utemezes", "egyszeri", "ertesites", "keret_usd", "havi_keret_usd", "modell",
               "extra_prompt", "vitapartnerek", "utasithat", "vita_max", "dokumentum", "kaszkad")
#: 11-23: „dokumentum” = a legutóbbi jelentés Word-dokumentumként (a Kommandant: „kéne ez nekem dokumentumban”)
UGYNOK_KABIN_MUVELETEK = ("futtat", "leallit", "ujraindit", "megszuntet", "dokumentum")


def _ugynok_valasz(out: dict) -> JSONResponse:
    if out.get("error"):
        kod = 404 if str(out["error"]).startswith("nincs ilyen") else 400
        return JSONResponse({**out, "hiba": out["error"]}, status_code=kod)
    return JSONResponse(out)


@_vedett
async def api_ugynok(request: Request):
    """POST /api/ui/ugynok {nev, feladat, utemezes, egyszeri, ertesites, keret_usd, havi_keret_usd} — „+ Új ügynök”.
    Ugyanaz a belépő, mint a Feldwebel `ugynok` eszközéé (feladat_ugynok.vegrehajt); ütemezés nélkül most fut."""
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"hiba": "rossz kérés"}, status_code=400)
    return _ugynok_valasz(feladat_ugynok.vegrehajt("indit", {k: body.get(k) for k in UGYNOK_MEZOK},
                                                   get_db=_DEPS["get_db"], ki="kabin"))


@_vedett
async def api_ugynok_modosit(request: Request):
    """POST /api/ui/ugynok/modosit {id: "ugynok:12", …a változó mezők} — a „Szerkeszt” űrlap. Csak a megadott mezők
    változnak (`feladat_ugynok.MODOSITHATO`); a jogosultságot (vitapartnerek, utasíthat) itt a Kommandant adja."""
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"hiba": "rossz kérés"}, status_code=400)
    uid = str(body.get("id") or "")
    if not ugynok_ablak(uid):
        return JSONResponse({"hiba": "hiányzó vagy rossz ügynök-azonosító (ugynok:<szám>)"}, status_code=400)
    args = {k: body[k] for k in feladat_ugynok.MODOSITHATO if k in body}
    args["id"] = uid
    return _ugynok_valasz(feladat_ugynok.vegrehajt("modosit", args, get_db=_DEPS["get_db"], ki="kabin"))


@_vedett
async def api_ugynok_muvelet(request: Request):
    """POST /api/ui/ugynok/muvelet {id: "ugynok:12", muvelet: futtat|leallit|ujraindit|megszuntet}."""
    body = await request.json()
    uid, muvelet = str((body or {}).get("id") or ""), str((body or {}).get("muvelet") or "")
    if not ugynok_ablak(uid):
        return JSONResponse({"hiba": "hiányzó vagy rossz ügynök-azonosító (ugynok:<szám>)"}, status_code=400)
    if muvelet not in UGYNOK_KABIN_MUVELETEK:
        return JSONResponse({"hiba": f"a művelet: {', '.join(UGYNOK_KABIN_MUVELETEK)}"}, status_code=400)
    return _ugynok_valasz(feladat_ugynok.vegrehajt(muvelet, {"id": uid}, get_db=_DEPS["get_db"], ki="kabin"))


@_vedett
async def api_ugynok_utasitas(request: Request):
    """POST /api/ui/ugynok/utasitas {id: "ugynok:12", szoveg} — a Kommandant ÚJ UTASÍTÁSA a feladat-ügynöknek (11-23:
    „itt egyébként nem tudok az agentnek új utasítást adni”). Egy azonnali, egyszeri futás ugyanazzal az ügynökkel, a
    „Futtasd most” útján (`feladat_ugynok.vegrehajt('futtat', utasitas=True)`); az állandó feladat NEM változik."""
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"hiba": "rossz kérés"}, status_code=400)
    uid, szoveg = str(body.get("id") or ""), str(body.get("szoveg") or "").strip()
    if not ugynok_ablak(uid):
        return JSONResponse({"hiba": "hiányzó vagy rossz ügynök-azonosító (ugynok:<szám>)"}, status_code=400)
    if not szoveg:
        return JSONResponse({"hiba": "üres utasítás"}, status_code=400)
    if len(szoveg) > feladat_ugynok.BEMENET_MAX:
        return JSONResponse({"hiba": f"túl hosszú (legfeljebb {feladat_ugynok.BEMENET_MAX} karakter)"}, status_code=400)
    out = feladat_ugynok.vegrehajt("futtat", {"id": uid, "bemenet": szoveg}, get_db=_DEPS["get_db"], ki="kabin",
                                   utasitas=True)
    futas = out.get("futas") or {}
    if not out.get("error") and not futas.get("indult"):
        return JSONResponse({**out, "hiba": futas.get("hiba") or "a futás nem indult el"}, status_code=409)
    return _ugynok_valasz(out)


# ══ 9/B. MELLÉKLET-FELTÖLTÉS (fénykép, PDF, Word… → Studio + szöveg) ═════════════

MELLEKLET_MAX = 50 * 1024 * 1024


@_vedett
async def api_melleklet(request: Request):
    """POST /api/ui/melleklet (multipart, mező: `fajl`) → {id, nev, cimke, karakter, studio}. A kliens az `id`-t a
    következő `POST /api/ui/chat` `mellekletek` listájában küldi; a szöveg és a Studio-fájl a szerveren marad."""
    import melleklet
    if int(request.headers.get("content-length") or 0) > MELLEKLET_MAX + 1024 * 1024:
        return JSONResponse({"hiba": "a fájl túl nagy (legfeljebb 50 MB)"}, status_code=413)
    urlap = await request.form()
    f = urlap.get("fajl")
    if f is None or not hasattr(f, "read"):
        return JSONResponse({"hiba": "nincs fájl a kérésben"}, status_code=400)
    raw = await f.read()
    if not raw:
        return JSONResponse({"hiba": "üres fájl"}, status_code=400)
    try:
        m = await melleklet.feldolgoz(raw, f.filename or "melleklet", f.content_type or "",
                                      get_db=_DEPS["get_db"], most=_iso, kitol="kommandant-web")
    except ValueError as e:
        return JSONResponse({"hiba": str(e)}, status_code=422)
    return JSONResponse({"id": m["id"], "nev": m["nev"], "cimke": m["cimke"], "karakter": len(m["szoveg"]),
                         "megjegyzesek": m["megjegyzesek"], "studio": m["studio"]})


# ══ 10. REGISZTRÁCIÓ ═════════════════════════════════════════════════════

#: Az összes `/api/ui/*` út — a teszt ezen megy végig, hogy süti nélkül mind 401.
# ══ 13. SZÉF ÉS ÉLŐ ÁTVÉTEL (2026-11-29, Opus-prompt 03, ugyintezes.py) ═════════════════════════════════════
# A széf-lap: lista (a modell-nézet mezői), új belépés, törlés, használati napló; jelszó megjelenítése NINCS. A jelszó
# a hitelesített POST törzsében jön; a kezelő nem naplózza (a `_vedett` hibanaplója csak az utat írja, a válasz a hiba
# típusát), az api_kapu és a szerver hozzáférési naplója csak módszert + utat. Az átvétel: a böngésző képe (kitakart
# jelszómezőkkel), a Kommandant bevitele (kattintás koordinátával, gépelés a fókuszba), „Visszaadom”, és a mentés
# ajánlata. Telegramról indult feladatnál a folytatás a Telegramra megy (`deps["bongeszo_folytat"]`).

def _ugy():
    import ugyintezes
    return ugyintezes


_FOLYTATASOK: set = set()


async def _torzs(request: Request) -> dict:
    try:
        b = await request.json()
    except Exception:  # noqa: BLE001 — a törzs szövegét nem visszhangozzuk (jelszó lehet benne)
        return {}
    return b if isinstance(b, dict) else {}


@_vedett
async def api_szef(request: Request):
    return JSONResponse(await asyncio.to_thread(_ugy().szef_allapot))


@_vedett
async def api_szef_uj(request: Request):
    out = await asyncio.to_thread(_ugy().szef_uj, await _torzs(request))
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_szef_torol(request: Request):
    b = await _torzs(request)
    out = await asyncio.to_thread(_ugy().szef_torol, str(b.get("id") or ""))
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_bongeszo(request: Request):
    u = _ugy()
    return JSONResponse({"atvetelek": u.atvetelek(), "bekapcsolva": u.atvetel_el()})


@_vedett
async def api_bongeszo_kep(request: Request):
    out = await _ugy().atvetel_kep(request.path_params["atvetel_id"])
    return JSONResponse(out, status_code=404 if out.get("hiba") else 200)


@_vedett
async def api_bongeszo_bevitel(request: Request):
    u = _ugy()
    try:
        out = await u.atvetel_bevitel(request.path_params["atvetel_id"], await _torzs(request))
    except u.MotorHiba as e:
        return JSONResponse({"hiba": str(e)}, status_code=502)
    return JSONResponse(out, status_code=404 if out.get("hiba") else 200)


@_vedett
async def api_bongeszo_visszaad(request: Request):
    out = _ugy().atvetel_visszaad(request.path_params["atvetel_id"])
    if out.get("hiba"):
        return JSONResponse(out, status_code=404)
    f = out.get("folytatas") or {}
    if f.get("csatorna") == "telegram" and _DEPS.get("bongeszo_folytat"):
        # Telegramról indult: a folytatás ott fut, és a válasz is oda megy (a kabin ezt csak kimondja)
        t = asyncio.get_running_loop().create_task(_DEPS["bongeszo_folytat"](f["szoveg"]))
        _FOLYTATASOK.add(t)                 # erős hivatkozás, amíg fut (különben a szemétgyűjtő elvihetné)
        t.add_done_callback(_FOLYTATASOK.discard)
        out["folytatas"] = {"csatorna": "telegram"}
    return JSONResponse(out)


@_vedett
async def api_bongeszo_ment(request: Request):
    b = await _torzs(request)
    out = await asyncio.to_thread(_ugy().atvetel_ment, request.path_params["atvetel_id"], igen=bool(b.get("igen")),
                                  nev=str(b.get("nev") or ""), felhasznalo=str(b.get("felhasznalo") or ""))
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


# ══ 14. ELJÁRÁSOK (2026-11-29, Opus-prompt 04, eljaras_bekotes.py) ══════════════════════════════════════════════
# A lap: az útmutatók (megtekintés; a mérés szerint kimaradtak jelölve), a megtanult eljárások (törzs, szerkesztés —
# a mentés `kommandant=True`, ettől az ügynök nem írja felül —, előző verzió visszaállítása, törlés, „elavult” jel), és
# a felfedezett jelöltek jóváhagyásra váró kártyái (csak a Kommandant igenjére mentődnek). A Postgres-olvasás szálon.

ELJARAS_IDOKORLAT_S = 3.0


def _elj():
    import eljaras_bekotes
    return eljaras_bekotes


async def _eljaras_jelzes() -> dict:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_elj().kabin_jelzes), ELJARAS_IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001 — a jelvény hiánya ne vigye el az állapotot
        logger.warning("ui_kabin: az eljárás-jelzés nem jött meg (%s)", type(e).__name__)
        return {"var": 0, "elavult": 0, "tanult": 0}


def _eljaras_valasz(out: dict) -> JSONResponse:
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_eljarasok(request: Request):
    return JSONResponse(await asyncio.to_thread(_elj().kabin_allapot))


@_vedett
async def api_eljaras(request: Request):
    nev = str(request.query_params.get("nev") or "")
    out = await asyncio.to_thread(_elj().kabin_reszlet, nev)
    return JSONResponse(out, status_code=404 if out.get("hiba") else 200)


@_vedett
async def api_eljaras_ment(request: Request):
    b = await _torzs(request)
    return _eljaras_valasz(await asyncio.to_thread(_elj().kabin_ment, str(b.get("nev") or ""),
                                                   str(b.get("leiras") or ""), str(b.get("torzs") or "")))


@_vedett
async def api_eljaras_visszaallit(request: Request):
    b = await _torzs(request)
    return _eljaras_valasz(await asyncio.to_thread(_elj().kabin_visszaallit, str(b.get("nev") or "")))


@_vedett
async def api_eljaras_torol(request: Request):
    b = await _torzs(request)
    return _eljaras_valasz(await asyncio.to_thread(_elj().kabin_torol, str(b.get("nev") or "")))


@_vedett
async def api_eljaras_jelolt(request: Request):
    b = await _torzs(request)
    return _eljaras_valasz(await asyncio.to_thread(
        _elj().kabin_jelolt, str(b.get("id") or ""), bool(b.get("igen")), nev=str(b.get("nev") or ""),
        leiras=str(b.get("leiras") or ""), torzs=str(b.get("torzs") or "")))


# ══ CSATORNÁK ÉS ADATFORRÁSOK (Opus-prompt 05, 2026-11-29) ════════════════════════════════════════════════════════

GYORSTAR_S = 30.0
_GYORS: dict[str, tuple[float, object]] = {}


def _adat_jelzes_fv():
    import adat_bekotes
    return adat_bekotes.kabin_jelzes()


def _csatornak_fv():
    import csatorna_bekotes
    return csatorna_bekotes.kabin_allapot()


async def _gyorstar(kulcs: str, fv, alap):
    """30 mp-es gyorstár a 12 mp-enkénti állapot-lekérdezéshez (a PG-olvasás miatt szálon, időkorláttal). Sosem bukik."""
    most = _most()
    van = _GYORS.get(kulcs)
    if van and most - van[0] < GYORSTAR_S:
        return van[1]
    try:
        ertek = await asyncio.wait_for(asyncio.to_thread(fv), ELJARAS_IDOKORLAT_S)
    except Exception as e:  # noqa: BLE001
        logger.warning("ui_kabin: a(z) %s állapota nem jött meg (%s)", kulcs, type(e).__name__)
        return van[1] if van else alap
    _GYORS[kulcs] = (most, ertek)
    return ertek


def _gyorstar_torol() -> None:
    _GYORS.clear()


@_vedett
async def api_csatornak(request: Request):
    import csatorna_bekotes
    return JSONResponse(await asyncio.to_thread(csatorna_bekotes.kabin_allapot))


@_vedett
async def api_adat(request: Request):
    import adat_bekotes
    return JSONResponse(await asyncio.to_thread(adat_bekotes.kabin_allapot))


# ── ELŐKÉSZÍTÉS (2026-11-29, Opus-prompt 08/A, elokeszites.py) ────────────────────────────────────────────────
# Az ügyek a kabinban gyűlnek; a Kommandant itt dönt róluk (a döntés a nyomba is megy: megnyitás +1, elvetés −1).

def _elokeszites_jelzes_fv():
    import elokeszites
    return elokeszites.kabin_jelzes()


@_vedett
async def api_elokeszites(request: Request):
    import elokeszites
    d = await asyncio.to_thread(elokeszites.kabin_allapot)
    # ÉRINTETTSÉG (11-30, Opus-prompt 15): a figyelt horgok és a friss találatok az előkészítés lapján (a jelzés maga
    # ügy a listában); hibája a lapot nem viszi el
    try:
        import erintettseg
        d["erintettseg"] = await asyncio.to_thread(erintettseg.kabin_allapot)
    except Exception as e:  # noqa: BLE001
        logger.warning("ui_kabin: az érintettség állapota nem olvasható: %s", e)
        d["erintettseg"] = {"hiba": f"{type(e).__name__}"}
    return JSONResponse(d)


@_vedett
async def api_elokeszites_dont(request: Request):
    import elokeszites
    b = await _torzs(request)
    out = await asyncio.to_thread(elokeszites.dont, b.get("id") or "", str(b.get("muvelet") or ""))
    _GYORS.pop("elokeszites_jelzes", None)
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


# ── LEJÁRATOK (2026-11-30, Opus-prompt 12/2, irattar.py) ──────────────────────────────────────────────────────
# A lejárat-rekordok a Postgresben (irattar_lejarat), a naptár-javaslat az action_drafts-ban: a „Beírom a naptárba”
# gomb a meglévő `/api/ui/draft/dont` úton megy (az `action_draft_decide` írja be) — itt második út nincs.

def _lejaratok_jelzes_fv():
    import irattar
    return irattar.kabin_jelzes(get_db=_DEPS["get_db"])


@_vedett
async def api_lejaratok(request: Request):
    import irattar
    return JSONResponse(await asyncio.to_thread(irattar.kabin_allapot, get_db=_DEPS["get_db"]))


@_vedett
async def api_lejaratok_dont(request: Request):
    """POST {id, muvelet: jo|datum|nem, datum?} — a kérdés megválaszolása vagy a lejárat elvetése. A naptárba ez sem ír:
    a megerősítésből javaslat lesz, amit a munkapad (vagy a lap) „Beírom a naptárba” gombja hagy jóvá."""
    import irattar
    b = await _torzs(request)
    muv = str(b.get("muvelet") or "")
    if muv not in irattar.MUVELETEK:
        return JSONResponse({"hiba": f"a művelet {' | '.join(irattar.MUVELETEK)}"}, status_code=400)
    out = await asyncio.to_thread(irattar.dont, b.get("id") or "", muv, datum=str(b.get("datum") or "")[:40],
                                  get_db=_DEPS["get_db"])
    _GYORS.pop("lejaratok_jelzes", None)
    if out.get("hiba"):
        return JSONResponse({"hiba": out["hiba"]}, status_code=400)
    l = out.pop("lejarat", None)
    return JSONResponse({**out, "lejarat_id": getattr(l, "id", None)})


# ── EMBEREK (2026-11-30, Opus-prompt 12/6, emberek.py) ────────────────────────────────────────────────────────
# A személyek, az ígéretek és az egyezési kérdések a Postgresben (ember, ember_azonosito, ember_igeret, ember_kerdes).
# A döntés csak a réteg saját rekordját írja: üzenetet nem küld, naptárba nem ír.

# ── ÜGYEK (2026-11-30, Opus-prompt 14, ugyvivo.py) ────────────────────────────────────────────────────────────
# Az ügy a kv-ban (ugy.Ugytar + az akta), a Tanú a Postgresben (tanu_naplo). Minden döntés a bizalmi kapun át
# (kapu-javaslat + a kabin gombja mint forrás, `ugyvivo.kapun`); a levelet a lap nem küldi.

def _ugyek_jelzes_fv():
    import ugyvivo
    return ugyvivo.kabin_jelzes()


@_vedett
async def api_ugyek(request: Request):
    import ugyvivo
    return JSONResponse(await asyncio.to_thread(ugyvivo.kabin_allapot))


@_vedett
async def api_ugyek_dont(request: Request):
    """POST {n, muvelet: nyit | terv_elvet | dont, engedett?, dontes?, szoveg?, lepcso?, kimenet?, fajta?, be?,
    level_id?, valasz?} — a megnyitás és a döntés a kapun át, a kabin gombjával mint forrással."""
    import ugyvivo
    b = await _torzs(request)
    out = await ugyvivo.kabin_dont(b, get_db=_DEPS.get("get_db"))
    _GYORS.pop("ugyek_jelzes", None)
    return JSONResponse(out, status_code=400 if out.get("hiba") or out.get("error") else 200)


@_vedett
async def api_ugyek_dosszie(request: Request):
    """GET ?n=3 → a dosszié Markdownja (helyben olvasható); POST {n} → Word-másolat a Studióban (szerkesztő-linkkel)."""
    import ugyvivo
    if request.method == "GET":
        a = await asyncio.to_thread(ugyvivo.szam_szerint, request.query_params.get("n"))
        if a is None:
            return JSONResponse({"hiba": "nincs ilyen ügy"}, status_code=404)
        md = await asyncio.to_thread(ugyvivo.dosszie_md, a["uid"])
        return JSONResponse({"markdown": md, "nev": f"Ügy-dosszié — {a['terv']['cim']} ({a['sajat_azon']})"})
    b = await _torzs(request)
    a = await asyncio.to_thread(ugyvivo.szam_szerint, b.get("n"))
    if a is None:
        return JSONResponse({"hiba": "nincs ilyen ügy"}, status_code=404)
    out = await ugyvivo.dosszie_dokumentum(a["uid"])
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_ugyek_lanc(request: Request):
    """POST {n?} — a Tanú láncának ellenőrzése (az egész lánc; az ügy sorainak száma és utolsó hash-e)."""
    import ugyvivo
    b = await _torzs(request)
    a = await asyncio.to_thread(ugyvivo.szam_szerint, b.get("n")) if b.get("n") is not None else None
    return JSONResponse(await asyncio.to_thread(ugyvivo.lanc, a["uid"] if a else None))


def _emberek_jelzes_fv():
    import emberek
    return emberek.kabin_jelzes()


@_vedett
async def api_emberek(request: Request):
    import emberek
    return JSONResponse(await asyncio.to_thread(emberek.kabin_allapot))


@_vedett
async def api_emberek_dont(request: Request):
    """POST {fajta: kerdes|igeret, id, muvelet} — kerdes: ugyanaz | kulon; igeret: teljesitve | elvetve | igeret |
    nyitott. Név alapján összevonás csak az „ugyanaz” kimondott döntésére."""
    import emberek
    b = await _torzs(request)
    fajta = str(b.get("fajta") or "")
    muv = str(b.get("muvelet") or "")
    if fajta not in ("kerdes", "igeret"):
        return JSONResponse({"hiba": "a fajta: kerdes | igeret"}, status_code=400)
    out = await asyncio.to_thread(emberek.kabin_dont, fajta, b.get("id") or "", muv)
    _GYORS.pop("emberek_jelzes", None)
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


# ── FÜL (2026-11-30, Opus-prompt 12/7, ful.py) ─────────────────────────────────────────────────────────────────
# A felvétel CSAK a Kommandant gombjára indul (a kliens a mikrofont csak a „Felvétel” gomb után kéri el). A darab
# multipart-ban jön; a hang a `ful_hang` táblában van az átírásig, utána törlődik (FUL_HANG_MEGORZES nélkül). Semmi
# nem megy kifelé: a teendők `action_drafts`-javaslatok.

FUL_FELTOLTES_MAX = 50 * 1024 * 1024


def _ful_jelzes_fv():
    import ful
    return ful.kabin_jelzes()


def _ful_szam(x, alap: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return alap


def _ful_resztvevok(nyers) -> list:
    if isinstance(nyers, list):
        return nyers
    return [x for x in str(nyers or "").replace(";", ",").replace("\n", ",").split(",") if x.strip()]


@_vedett
async def api_ful(request: Request):
    import ful
    fid = request.query_params.get("id")
    if fid:
        out = await asyncio.to_thread(ful.kabin_reszlet, fid, get_db=_DEPS.get("get_db"))
        return JSONResponse(out, status_code=404 if out.get("hiba") else 200)
    return JSONResponse(await asyncio.to_thread(ful.kabin_allapot))


@_vedett
async def api_ful_ajanlat(request: Request):
    """GET ?hossz_s=… → a hossz, az átíró, az ára és a várható idő — a feltöltés ELŐTT kimondva."""
    import ful
    return JSONResponse(ful.ajanlat(_ful_szam(request.query_params.get("hossz_s"))))


@_vedett
async def api_ful_uj(request: Request):
    """POST {cim, resztvevok, kezdet_ms} — a kabin mikrofonos felvétele indul (a darabok a /darab úton jönnek)."""
    import ful
    b = await _torzs(request)
    kezdet = _ful_szam(b.get("kezdet_ms")) / 1000 or None
    try:
        f = await asyncio.to_thread(ful.uj, "kabin_mikrofon", cim=str(b.get("cim") or ""), kezdet=kezdet,
                                    resztvevok=_ful_resztvevok(b.get("resztvevok")), mime=str(b.get("mime") or ""))
    except ful.FulHiba as e:
        return JSONResponse({"hiba": str(e)}, status_code=400)
    _GYORS.pop("ful_jelzes", None)
    return JSONResponse({"id": f.id, "jel": f.jel, "darab_s": ful.DARAB_S, "atfedes_s": ful.ATFEDES_S, "ar": f.ar})


@_vedett
async def api_ful_darab(request: Request):
    """POST multipart {fajl, id, n, kezdet_ms, hossz_ms, utolso} — a felvétel egy darabja; az átírás azonnal indul."""
    import ful
    if int(request.headers.get("content-length") or 0) > ful.DARAB_MAX_BAJT + 1024 * 1024:
        return JSONResponse({"hiba": "a darab túl nagy"}, status_code=413)
    urlap = await request.form()
    fajl = urlap.get("fajl")
    if fajl is None or not hasattr(fajl, "read"):
        return JSONResponse({"hiba": "nincs hang a kérésben"}, status_code=400)
    raw = await fajl.read()
    try:
        f = await asyncio.to_thread(
            ful.darab, urlap.get("id"), urlap.get("n"), raw, mime=fajl.content_type or "", nev=fajl.filename or "",
            kezdet_s=_ful_szam(urlap.get("kezdet_ms")) / 1000, hossz_s=_ful_szam(urlap.get("hossz_ms")) / 1000,
            utolso=str(urlap.get("utolso") or "") in ("1", "true", "igen"))
    except ful.FulHiba as e:
        return JSONResponse({"hiba": str(e)}, status_code=400)
    ful.inditas(f.id)
    _GYORS.pop("ful_jelzes", None)
    return JSONResponse({"ok": True, "id": f.id, "darab": len(f.darabok), "allapot": f.allapot,
                         "allapot_nev": ful.ALLAPOT_NEV.get(f.allapot, f.allapot)})


@_vedett
async def api_ful_feltolt(request: Request):
    """POST multipart {fajl, cim, resztvevok, hossz_s} — egy hangfájl (megbeszélés, hívás) feltöltése."""
    import ful
    if int(request.headers.get("content-length") or 0) > FUL_FELTOLTES_MAX + 1024 * 1024:
        return JSONResponse({"hiba": "a fájl túl nagy (legfeljebb 50 MB)"}, status_code=413)
    urlap = await request.form()
    fajl = urlap.get("fajl")
    if fajl is None or not hasattr(fajl, "read"):
        return JSONResponse({"hiba": "nincs fájl a kérésben"}, status_code=400)
    raw = await fajl.read()
    try:
        f = await asyncio.to_thread(ful.fogad, raw, fajl.filename or "felvetel", fajl.content_type or "",
                                    forras="kabin_feltoltes", hossz_s=_ful_szam(urlap.get("hossz_s")),
                                    cim=str(urlap.get("cim") or ""), resztvevok=_ful_resztvevok(urlap.get("resztvevok")),
                                    kezdet=_ful_szam(urlap.get("kezdet_ms")) / 1000 or None)
    except ful.FulHiba as e:
        return JSONResponse({"hiba": str(e)}, status_code=400)
    ful.inditas(f.id)
    _GYORS.pop("ful_jelzes", None)
    return JSONResponse({"ok": True, "id": f.id, "jel": f.jel, "ar": f.ar, "allapot": f.allapot})


@_vedett
async def api_ful_dont(request: Request):
    """POST {id, muvelet: jovahagy | elvet | lezar} — a fizetős átírás jóváhagyása, a felvétel elvetése (a hang
    törlődik), vagy a kabin-felvétel lezárása, ha a záró darab jelzése elmaradt."""
    import ful
    b = await _torzs(request)
    muv = str(b.get("muvelet") or "")
    fv = {"jovahagy": ful.jovahagy, "elvet": ful.elvet, "lezar": ful.lezar}.get(muv)
    if fv is None:
        return JSONResponse({"hiba": "a muvelet: jovahagy | elvet | lezar"}, status_code=400)
    out = await asyncio.to_thread(fv, b.get("id") or 0)
    if out.get("ok") and muv in ("jovahagy", "lezar"):
        ful.inditas(b.get("id"))
    _GYORS.pop("ful_jelzes", None)
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


# ── FELADAT-FŐKÖNYV (2026-11-30, Opus-prompt 08/B, feladat_fokonyv.py) ────────────────────────────────────────
# A munkapad „Feladatok” blokkja ebből olvas; a „Válasz” a feladathoz megy (mint a Telegram-válasz), a „Leállít” egy
# feladatot (vagy mindet) állít le — a már elindult kifelé ható lépés befejeződhet, új nem indul.

def _fokonyv_fv():
    import feladat_fokonyv
    return feladat_fokonyv.kabin_lista()


def _kassza_fv():
    import kassza_bekotes
    return kassza_bekotes.kabin_allapot()


@_vedett
async def api_fokonyv(request: Request):
    import feladat_fokonyv
    return JSONResponse(await asyncio.to_thread(feladat_fokonyv.kabin_lista))


@_vedett
async def api_fokonyv_valasz(request: Request):
    """{id, szoveg} → a Kommandant üzenete a feladatnak."""
    import feladat_fokonyv
    b = await _torzs(request)
    fid = feladat_fokonyv._fid(b.get("id"))
    if fid is None:
        return JSONResponse({"error": "melyik feladat?"}, status_code=400)
    out = await feladat_fokonyv.kabin_valasz(fid, str(b.get("szoveg") or ""))
    _GYORS.pop("fokonyv", None)
    return JSONResponse(out, status_code=400 if out.get("error") else 200)


@_vedett
async def api_fokonyv_leallit(request: Request):
    """{id} vagy {mind: true} → leállítás."""
    import feladat_fokonyv
    b = await _torzs(request)
    if b.get("mind"):
        out = await feladat_fokonyv.leallit(mind=True, ki="kommandant", ok="kabin")
    else:
        fid = feladat_fokonyv._fid(b.get("id"))
        if fid is None:
            return JSONResponse({"error": "melyik feladat?"}, status_code=400)
        out = await feladat_fokonyv.leallit(fid, ki="kommandant", ok="kabin")
    _GYORS.pop("fokonyv", None)
    return JSONResponse(out, status_code=400 if out.get("error") else 200)


# ── A GÉP (2026-11-29, Opus-prompt 07/B, homokozo_bekotes.py) ─────────────────────────────────────────────────
# A Bridge saját homokozójának parancsnaplója feladatonként (kör szerint): parancs, kilépési kód, kimenet, be/ki fájl.
# A kimeneti fájl a meglévő /api/uploads/<id>/download úton jön le (belépve).

def _gep_jelzes_fv():
    import homokozo_bekotes
    return homokozo_bekotes.kabin_jelzes()


@_vedett
async def api_gep(request: Request):
    import homokozo_bekotes
    return JSONResponse(await asyncio.to_thread(homokozo_bekotes.kabin_allapot))


# ── BEKÖTHETŐ SZOLGÁLTATÁSOK (2026-11-29, Opus-prompt 07/C, mcp_bekotes.py) ─────────────────────────────────────
# A Kommandant keze: MCP-szerver felvétele (név, URL, hitelesítés, token), eszköz olvasónak jelölése, eszközlista
# frissítése, leválasztás. A token és az URL a hitelesített POST törzsében jön; a kezelő nem naplózza és nem
# visszhangozza, a tárba csak titkosítva kerül (szef.lezar). A Bridge a beszélgetésben csak linket ad ide.

def _mcp_jelzes_fv():
    import mcp_bekotes
    return mcp_bekotes.kabin_jelzes()


def _mcp_valasz(out: dict) -> JSONResponse:
    _gyorstar_torol()
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_mcp(request: Request):
    import mcp_bekotes
    return JSONResponse(await asyncio.to_thread(mcp_bekotes.kabin_allapot))


@_vedett
async def api_mcp_felvesz(request: Request):
    """{nev, cim?, url, hitelesites, fejlec_nev?, token?, leiras?, helyi?} → {ok, szerver} | {hiba, helyi_kerdes?}."""
    import mcp_bekotes
    return _mcp_valasz(await mcp_bekotes.felvesz(await _torzs(request)))


@_vedett
async def api_mcp_olvaso(request: Request):
    import mcp_bekotes
    b = await _torzs(request)
    return _mcp_valasz(await asyncio.to_thread(mcp_bekotes.olvaso_jelol, str(b.get("nev") or ""),
                                               str(b.get("eszkoz") or ""), bool(b.get("olvaso"))))


@_vedett
async def api_mcp_frissit(request: Request):
    import mcp_bekotes
    b = await _torzs(request)
    return _mcp_valasz(await mcp_bekotes.frissit(str(b.get("nev") or "")))


@_vedett
async def api_mcp_levalaszt(request: Request):
    import mcp_bekotes
    b = await _torzs(request)
    return _mcp_valasz(await asyncio.to_thread(mcp_bekotes.levalaszt, str(b.get("nev") or "")))


@_vedett
async def api_adat_csatlakoztat(request: Request):
    """{nev, token? | email, jelszo? | feeds?} → {ok, uzenet} | {link} (OAuth: az engedélyező link CSAK ide kerül)."""
    import adat_belepes
    import adat_bekotes
    b = await _torzs(request)
    nev = str(b.get("nev") or "")
    if nev not in adat_bekotes.KAPCSOLOK:
        return JSONResponse({"hiba": "ismeretlen adatforrás"}, status_code=400)
    _gyorstar_torol()
    if adat_bekotes.KAPCSOLOK[nev]["mod"] == "oauth" and not b.get("meglevo"):
        meglevo = adat_belepes.google_meglevo()
        if adat_belepes.google_drive_megvan(meglevo):
            out = await asyncio.to_thread(adat_bekotes.csatlakoztat, nev, {})
            return JSONResponse(out, status_code=400 if out.get("hiba") else 200)
        try:
            link = adat_belepes.oauth_link(nev, _nyilvanos_cim(request) or "")
        except ValueError as e:
            return JSONResponse({"hiba": str(e)}, status_code=400)
        return JSONResponse({"link": link, "uzenet": "Megnyitom az engedélyező lapot; a végén visszavisz ide."})
    adat = {k: b.get(k) for k in ("token", "email", "jelszo", "feeds")}
    out = await asyncio.to_thread(adat_bekotes.csatlakoztat, nev, adat)
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_adat_levalaszt(request: Request):
    import adat_bekotes
    b = await _torzs(request)
    _gyorstar_torol()
    out = await asyncio.to_thread(adat_bekotes.levalaszt, str(b.get("nev") or ""))
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


@_vedett
async def api_adat_szinkron(request: Request):
    """„Szinkron most”: a forrás a következő cron-percben indul (a visszalépést is feloldja)."""
    import adat_bekotes
    b = await _torzs(request)
    nev = str(b.get("nev") or "")
    if nev not in adat_bekotes.KAPCSOLOK or not adat_bekotes.bekapcsolva(nev):
        return JSONResponse({"hiba": "ez a forrás nincs csatlakoztatva"}, status_code=400)

    def _most_inditsd():
        kv = adat_bekotes._kv()
        st = adat_bekotes.allapot(nev, kv)
        st["kovetkezo"] = 0
        kv.ir(adat_bekotes.KV_ALLAPOT + nev, st)
    await asyncio.to_thread(_most_inditsd)
    _gyorstar_torol()
    return JSONResponse({"ok": True, "uzenet": "A következő percben indul."})


async def api_adat_visszahivas(request: Request):
    """Az OAuth-szolgáltató visszahívása — a `state` hitelesít (egyszer használható, 10 perc, a kapcsolóhoz kötött).
    A kód és a token sem a lapra, sem a naplóba nem kerül."""
    import adat_belepes
    q = request.query_params
    out = await asyncio.to_thread(adat_belepes.visszahivas, q.get("state", ""), q.get("code", ""), q.get("error", ""))
    if out["ok"] and out.get("kapcsolo"):
        import adat_bekotes
        await asyncio.to_thread(adat_bekotes.csatlakoztat, out["kapcsolo"], {})
    _gyorstar_torol()
    cim = "Csatlakoztatva" if out["ok"] else "Nem sikerült"
    return HTMLResponse(
        f"<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        f"<title>{cim}</title><body style='font-family:system-ui;padding:24px;max-width:520px;margin:auto'>"
        f"<h2>{cim}</h2><p>{html.escape(out['uzenet'])}</p><p><a href='/app/?nezet=adat'>Vissza a kabinba, az "
        f"Adatforrások lapra ›</a></p></body>", status_code=200 if out["ok"] else 400)


API_UTAK = [
    ("/api/ui/fokonyv", ["GET"], api_fokonyv),
    ("/api/ui/fokonyv/valasz", ["POST"], api_fokonyv_valasz),
    ("/api/ui/fokonyv/leallit", ["POST"], api_fokonyv_leallit),
    ("/api/ui/elokeszites", ["GET"], api_elokeszites),
    ("/api/ui/elokeszites/dont", ["POST"], api_elokeszites_dont),
    ("/api/ui/lejaratok", ["GET"], api_lejaratok),
    ("/api/ui/lejaratok/dont", ["POST"], api_lejaratok_dont),
    ("/api/ui/emberek", ["GET"], api_emberek),
    ("/api/ui/emberek/dont", ["POST"], api_emberek_dont),
    ("/api/ui/ugyek", ["GET"], api_ugyek),
    ("/api/ui/ugyek/dont", ["POST"], api_ugyek_dont),
    ("/api/ui/ugyek/dosszie", ["GET", "POST"], api_ugyek_dosszie),
    ("/api/ui/ugyek/lanc", ["POST"], api_ugyek_lanc),
    ("/api/ui/ful", ["GET"], api_ful),
    ("/api/ui/ful/ajanlat", ["GET"], api_ful_ajanlat),
    ("/api/ui/ful/uj", ["POST"], api_ful_uj),
    ("/api/ui/ful/darab", ["POST"], api_ful_darab),
    ("/api/ui/ful/feltolt", ["POST"], api_ful_feltolt),
    ("/api/ui/ful/dont", ["POST"], api_ful_dont),
    ("/api/ui/mcp", ["GET"], api_mcp),
    ("/api/ui/mcp/felvesz", ["POST"], api_mcp_felvesz),
    ("/api/ui/mcp/olvaso", ["POST"], api_mcp_olvaso),
    ("/api/ui/mcp/frissit", ["POST"], api_mcp_frissit),
    ("/api/ui/mcp/levalaszt", ["POST"], api_mcp_levalaszt),
    ("/api/ui/csatornak", ["GET"], api_csatornak),
    ("/api/ui/gep", ["GET"], api_gep),
    ("/api/ui/adat", ["GET"], api_adat),
    ("/api/ui/adat/csatlakoztat", ["POST"], api_adat_csatlakoztat),
    ("/api/ui/adat/levalaszt", ["POST"], api_adat_levalaszt),
    ("/api/ui/adat/szinkron", ["POST"], api_adat_szinkron),
    ("/api/ui/eljarasok", ["GET"], api_eljarasok),
    ("/api/ui/eljaras", ["GET"], api_eljaras),
    ("/api/ui/eljaras/ment", ["POST"], api_eljaras_ment),
    ("/api/ui/eljaras/visszaallit", ["POST"], api_eljaras_visszaallit),
    ("/api/ui/eljaras/torol", ["POST"], api_eljaras_torol),
    ("/api/ui/eljaras/jelolt", ["POST"], api_eljaras_jelolt),
    ("/api/ui/szef", ["GET"], api_szef),
    ("/api/ui/szef/uj", ["POST"], api_szef_uj),
    ("/api/ui/szef/torol", ["POST"], api_szef_torol),
    ("/api/ui/bongeszo", ["GET"], api_bongeszo),
    ("/api/ui/bongeszo/{atvetel_id}/kep", ["GET"], api_bongeszo_kep),
    ("/api/ui/bongeszo/{atvetel_id}/bevitel", ["POST"], api_bongeszo_bevitel),
    ("/api/ui/bongeszo/{atvetel_id}/visszaad", ["POST"], api_bongeszo_visszaad),
    ("/api/ui/bongeszo/{atvetel_id}/ment", ["POST"], api_bongeszo_ment),
    ("/api/ui/allapot", ["GET"], api_allapot),
    ("/api/ui/beszelgetes", ["GET"], api_beszelgetes),
    ("/api/ui/chat", ["POST"], api_chat),
    ("/api/ui/melleklet", ["POST"], api_melleklet),
    ("/api/ui/chat/{kor_id}", ["GET"], api_chat_kor),
    ("/api/ui/nyom/jel", ["POST"], api_nyom_jel),
    ("/api/ui/faber/dont", ["POST"], api_faber_dont),
    ("/api/ui/faber/osszkep", ["GET"], api_faber_osszkep),
    ("/api/ui/draft/dont", ["POST"], api_draft_dont),
    ("/api/ui/mittettem", ["GET"], api_mit_tettem),
    ("/api/ui/vita/{vita_id:int}", ["GET", "POST"], api_vita),
    ("/api/ui/vita/{vita_id:int}/muvelet", ["POST"], api_vita_muvelet),
    ("/api/ui/vita/uj", ["POST"], api_vita_uj),
    ("/api/ui/brief/{brief_id:int}", ["GET"], api_brief),
    ("/api/ui/feladat/{feladat_id:int}", ["GET"], api_feladat),
    ("/api/ui/feladat/{feladat_id:int}/hozzaszolas", ["POST"], api_feladat_hozzaszolas),
    ("/api/ui/ugynok", ["POST"], api_ugynok),
    ("/api/ui/ugynok/muvelet", ["POST"], api_ugynok_muvelet),
    ("/api/ui/ugynok/modosit", ["POST"], api_ugynok_modosit),
    ("/api/ui/ugynok/utasitas", ["POST"], api_ugynok_utasitas),
    ("/api/ui/utazas", ["POST"], api_utazas),
    ("/api/ui/utazas/utak", ["GET"], api_utazas_utak),
    ("/api/ui/kep", ["GET"], api_kep),
    # 12-02 (Hermes 3. hullám): a javaslat elfogadása / elvetése és az incidens nyugtázása (kezdemenyezes.py)
    ("/api/ui/javaslatok", ["GET"], _vedett(kezdemenyezes.api_javaslatok)),
    ("/api/ui/javaslat/dont", ["POST"], _vedett(kezdemenyezes.api_javaslat_dont)),
    ("/api/ui/incidens/nyugtaz", ["POST"], _vedett(kezdemenyezes.api_incidens_nyugtaz)),
    # 12-02: az OpenUI-felület gombja (esemény a kapun át) és a „Studióba” gomb (openui_bekotes.py)
    *[(ut, modok, _vedett(fn)) for ut, modok, fn in openui_bekotes.kabin_utak()],
]
# 12-02 (Hermes h1, memoria_kabin.py): a Memória nézet — USER/MEMORY megnéz, szerkeszt, nulláz, letölt, függő írás
API_UTAK += __import__("memoria_kabin").utak(_vedett, _torzs)
# 12-02 (egyesítés, skill_kabin.py): az Eljárások lap skill-műveletei — napló, visszavonás, zár, kitűzés, archívum, telepítés
API_UTAK += __import__("skill_kabin").utak(_vedett, _torzs)
# 12-02 (kabin_jelzes.py): az olvasás-nyugta — a kész kört a látható kabin nyugtázza (különben 45 mp után ntfy-jelzés)
API_UTAK += __import__("kabin_jelzes").utak(_vedett, lambda: _KOROK)
# 12-12 (kabin_attekintes.py): az Áttekintés — mi fut, mi van ütemezve, mi vár rád (a „Rád vár” a fuggo_tetelek-é)
API_UTAK += __import__("kabin_attekintes").utak(_vedett, _torzs, lambda: _DEPS)


def regisztral(app, deps: dict) -> None:
    """A FastMCP-app custom_route-jaira köt. `deps`:
      get_db, bot_token(), chat_id(), telegram_kuld(szoveg) [async, bukásnál dob], asszisztens(szoveg, kimenet,
      csatorna) [async], ugynokok() → {id: {elerheto, modell}}, llm_allapot(), jelenlet(heartbeat-sorok),
      draft_dont(id, dontes) [async], ai_task_modell(ugynok, mod) → modell-azonosító, ai_task_indit(args) [async]
      → az `ai_task` eszköz JSON-válasza (`task_id`)."""
    global _DEPS
    _DEPS = deps
    r = app.custom_route
    r("/app", methods=["GET"])(app_gyoker)
    r("/app/belepes", methods=["GET"])(belepes_lap)
    r("/app/belepes", methods=["POST"])(belepes_post)
    r("/app/belepes/kod", methods=["POST"])(belepes_kod)
    r("/app/belepolink", methods=["POST"])(belepolink_ker)
    r("/app/kilepes", methods=["POST"])(kilepes)
    r("/app/", methods=["GET"])(app_fajl)
    r("/app/{utvonal:path}", methods=["GET"])(app_fajl)
    for ut, modok, fn in API_UTAK:
        r(ut, methods=modok)(fn)
    # 11-29 (05): a visszahívás a `state`-tel hitelesít, nem a sütivel (lásd a modul fejlécét, 10.)
    r("/api/ui/adat/visszahivas", methods=["GET"])(api_adat_visszahivas)
    logger.info("ui_kabin (Bridge UI v2) bekötve: /app + %d /api/ui út", len(API_UTAK))
