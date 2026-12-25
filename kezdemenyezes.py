"""KEZDEMÉNYEZÉS — BEKÖTÉS (2026-12-02, Hermes 3. hullám): a javaslatok, a tervrajzok, az incidensek és a cron-rend
egy helyen kötve a Bridge-be (server.py, a Feldwebel, a kabin, a Telegram-gomb).

MIÉRT KÜLÖN MODUL
-----------------
A közös, forró fájlokban (server.py, feldwebel/responder.py, ui_kabin.py) egy import + egy hívási pont horgonként;
minden más itt. A horog SOHA nem dob: a hibája nem állíthatja meg a választ, a cront, a kabint.

MIT AD
------
* `beallit(...)` — a server.py egyszer hívja (get_db, bot_token, chat_id, telegram).
* `cron_lepes(most_helyi)` — a cron-szál percenként; naponta egyszer (`KEZDEMENYEZES_ORA`, alap 10, Budapest) a
  kezdeményezés: a katalógus, a bekötött fiókok és a skill-tervrajzok javaslatai (`javaslat.kezdemenyez`). Az új
  javaslat a kabinba kerül, és Telegram-kártyaként gombokkal is kimegy (`JAVASLAT_TELEGRAM`, alap BE).
* `szobeli_kezel(ctx, szoveg, chat_id)` — a Feldwebel elején, LLM nélkül: „#J3 kérem / nem kell”, „javaslatok?”, és
  a tervrajz-szándék („minden hétköznap 7-kor futtasd a reggeli összefoglalót és küldd Telegramra”) → ütemezett
  feladat-ügynök. Ami nem ilyen: None (a rendes kör).
* `gomb_e(adat)` / `gomb_kezel(adat)` — a Telegram [✅ Kérem] [✖ Nem kell] gombja (HMAC-aláírt).
* A kabin útjai (`api_javaslatok`, `api_javaslat_dont`, `api_incidens_nyugtaz`) — a ui_kabin `_vedett`-jével kötve.

KAPCSOLÓK
---------
  KEZDEMENYEZES        alap be. `ki`: se napi kezdeményezés, se szóbeli felismerés (a javaslat-tár és a kabin él).
  KEZDEMENYEZES_ORA    a napi kezdeményezés órája (alap 10, Budapest; a csendes órákon kívül).
  JAVASLAT_TELEGRAM    alap BE (a Kommandant, 12-02: „Javaslat jöhet.”): az új javaslat Telegram-kártyája gombokkal;
                       `ki`: csak a kabinban jelenik meg.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
from datetime import datetime
from itertools import islice
from typing import Any, Callable
from zoneinfo import ZoneInfo

logger = logging.getLogger("kezdemenyezes")

_KI = ("0", "ki", "off", "false", "nem", "no")
_BE = ("1", "be", "on", "true", "igen", "yes", "el")
_DEPS: dict[str, Any] = {}
KV_KULCS = "kezdemenyezes_utolso_nap"


def bekapcsolva() -> bool:
    return (os.environ.get("KEZDEMENYEZES") or "").strip().lower() not in _KI


def telegram_kartya() -> bool:
    """Az új javaslat Telegram-kártyája (gombokkal). Alap: BE (a Kommandant, 12-02: „Javaslat jöhet.”)."""
    return (os.environ.get("JAVASLAT_TELEGRAM") or "").strip().lower() not in _KI


def ora() -> int:
    try:
        return min(23, max(0, int((os.environ.get("KEZDEMENYEZES_ORA") or "10").strip())))
    except ValueError:
        return 10


def beallit(*, get_db: Callable, bot_token: Callable[[], str], chat_id: Callable[[], str],
            telegram: Callable | None = None, fiokok: Callable | None = None,
            telegram_gombos: Callable | None = None, gmail: Callable | None = None) -> None:
    """A Bridge bekötése (server.py, egyszer). `gmail`: a Gmail-szolgáltatást adó hívható (a levélfigyelő forrása,
    12-09). Sosem dob."""
    try:
        _DEPS.clear()
        _DEPS.update(get_db=get_db, bot_token=bot_token, chat_id=chat_id, telegram=telegram,
                     telegram_gombos=telegram_gombos, gmail=gmail)
        import javaslat
        javaslat.beallit(get_db=get_db, bot_token=bot_token, chat_id=chat_id, fiokok=fiokok)
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a bekötés hibás: %s", e)


# ══ FIGYELŐ-FORRÁSOK (modell nélkül; a `tervrajz.FIGYELO_SZKRIPT` hivatkozik rájuk) ═════════════════════════════

UJ_LEVELEK_DB = 20

#: GÉPI SZŰRŐ (12-09, a Kommandant: „túl drága, oldjuk meg okosabban”). Eddig minden beérkező levél — hírlevél,
#: reklám, GitHub- és Railway-értesítő — megváltoztatta a forrást, és elindította az ügynököt (napi ~15–20 kör). Most
#: a forrás a Gmail SAJÁT osztályozóját használja, modell nélkül: csak az elsődleges vagy a Gmail szerint fontos levél,
#: és a határidős / fizetési tárgyú (a fontos számlaértesítő az „Értesítések” fülre is eshet). A reklám, a közösségi
#: és a fórum-levél ki. A lista a teljes postafiókból jön (nem az `in:inbox`-ból): az archiválás nem indít kört. A sor
#: feladót, tárgyat és kivonatot is visz, hogy az ügynök többnyire levélnyitás és keresés nélkül dönthessen.
#: Élesben mérve (12-09, 2 nap): a beérkező 71 szálból 15 jutott át, a 8 GitHub-értesítő kizárásával 7; átjutott a
#: HírTV, a PSFN-ebéd, a Google Cloud fizetési figyelmeztetése, a GoDaddy „products are at risk” (a tárgyszóval).
LEVEL_JELOLT_Q = (
    "-in:sent -in:drafts -in:spam -in:trash -from:me -from:notifications@github.com "
    "-category:promotions -category:social -category:forums "
    "(category:primary OR is:important OR subject:(határidő OR lejár OR lejárt OR lejárat OR fizetés OR fizetési OR "
    "számla OR díjbekérő OR felszólítás OR felfüggesztés OR megújítás OR végzés OR idézés OR hiánypótlás OR invoice "
    "OR deadline OR renewal OR expire OR expires OR expiring OR expired OR declined OR overdue OR suspended OR "
    "suspension OR \"action required\" OR \"past due\" OR \"at risk\" OR \"payment failed\"))")
_LEVEL_FEJ: dict[str, str] = {}             # Gmail-azonosító → kész sor (a fejléc nem változik: egyszer kérjük le)
_LEVEL_FEJ_MAX = 500

#: EGYETLEN NÉMÍTÁS (12-25, Faber #54 és #55, a Kommandant: „Godaddy: csak ez a trendinghubra vonatkozó nem érdekel, a
#: többi level később is jöhet.”). Csak az a levél marad ki, amelynek a feladója a GoDaddy, a látható szövege a
#: trendinghubot nevezi meg, és MÁS domaint nem. Minden kétes eset (nincs benne domainnév, más domain is van benne, a
#: szöveg nem olvasható ki) átmegy: inkább szóljon, mint hogy egy másik GoDaddy-ügy elvesszen.
NEMITOTT_DOMAIN = "trendinghub.co"
_NEMITOTT_NEV = re.compile(r"(?<![\w.-])(?:www\.)?trendinghub(?![\w-])", re.I)
_DOMAIN = re.compile(r"(?<![\w.-])(?:[\w-]+\.)+[^\W\d_]{2,}(?![\w-])")
_LINK_VAGY_CIM = re.compile(r"https?://\S+|\S+@\S+", re.I)      # követőlink, a címzett e-mail-címe: nem a levél tárgya
#: ugyanez a figyelő ügynökének: a napi teljes köre maga is keres a Gmailben, és a nyitott tételekre emlékeztet
NEMITAS_SZABALY = (
    f"Azt a GoDaddy-levelet, amelyik CSAK a {NEMITOTT_DOMAIN} domainre vonatkozik, ne jelezd, és nyitott tételként se "
    "emlékeztess rá. Ez egyetlen kivétel: minden más GoDaddy-levelet a szokott mérce szerint jelezz, azt is, amelyik "
    "nem nevez meg domaint, vagy mást is megnevez.")


def _godaddy(cim: str) -> bool:
    d = str(cim or "").rpartition("@")[2].strip().lower()
    return d == "godaddy.com" or d.endswith(".godaddy.com")


def nemitott_szoveg(szoveg: str) -> bool:
    """Egy GoDaddy-levél szövege csak a trendinghubról szól-e: megnevezi, és más domaint nem nevez meg."""
    sz = _LINK_VAGY_CIM.sub(" ", str(szoveg or ""))
    mas = [d for d in (x.lower() for x in _DOMAIN.findall(sz))
           if not any(d == s or d.endswith("." + s) for s in (NEMITOTT_DOMAIN, "godaddy.com"))]
    return bool(_NEMITOTT_NEV.search(sz)) and not mas


def _nemitott_level(svc, mid: str, targy: str) -> bool:
    """A GoDaddy-levél teljes szövege dönt (a kivonat ~200 jele nem mutatná a második domaint). Csak GoDaddy-levélnél
    fut, levelenként egyszer."""
    import levelolvaso
    from plugins._recipe_prefetch import _vegrehajt
    m = _vegrehajt(svc.users().messages().get(userId="me", id=mid, format="full"), svc)
    k = levelolvaso.kinyer(m.get("payload") or {}, m.get("snippet") or "")
    return k["forras"] != levelolvaso.FORRAS_KIVONAT and nemitott_szoveg(f"{targy}\n{k['szoveg']}")


def _gmail_sor(svc, mid: str) -> str:
    """A levél sora a forrásban; üres, ha némított (`_nemitott_level`)."""
    if mid in _LEVEL_FEJ:
        return _LEVEL_FEJ[mid]
    from email.utils import parseaddr
    from plugins._recipe_prefetch import _vegrehajt
    m = _vegrehajt(svc.users().messages().get(userId="me", id=mid, format="metadata",
                                              metadataHeaders=["From", "Subject"]), svc)
    h = {x["name"].lower(): x["value"] for x in (m.get("payload") or {}).get("headers", [])}
    nev, cim = parseaddr(h.get("from", ""))
    tiszta = lambda x, n: " ".join(str(x or "").split())[:n]  # noqa: E731
    felado = f"{nev} <{cim}>" if nev and cim else (cim or nev)
    sor = f"{mid}\t📧 {tiszta(felado, 120)}\t{tiszta(h.get('subject'), 160) or '(tárgy nélkül)'}\t" \
          f"{tiszta(m.get('snippet'), 200)}"
    if _godaddy(cim) and _nemitott_level(svc, mid, h.get("subject") or ""):
        logger.info("levélfigyelő: a(z) %s levél némítva (GoDaddy, csak %s)", mid, NEMITOTT_DOMAIN)
        sor = ""
    if len(_LEVEL_FEJ) >= _LEVEL_FEJ_MAX:
        _LEVEL_FEJ.clear()
    _LEVEL_FEJ[mid] = sor
    return sor


def jelolt_levelek(svc) -> str:
    """A Gmail-szűrőn átjutott legutóbbi `UJ_LEVELEK_DB` levél (azonosító, feladó, tárgy, kivonat), a legújabb elől.
    Hibánál dob (a figyelő hibaként kezeli: nincs kör, a tárolt állapot érintetlen)."""
    from plugins._recipe_prefetch import _vegrehajt
    # ráhagyással kérjük: a némított levél ne szorítson ki egy régi sort (az változás lenne, és kört indítana)
    r = _vegrehajt(svc.users().messages().list(userId="me", q=LEVEL_JELOLT_Q, maxResults=2 * UJ_LEVELEK_DB), svc)
    sorok = (_gmail_sor(svc, str(x["id"])) for x in (r.get("messages") or []) if x.get("id"))
    return "\n".join(islice((s for s in sorok if s), UJ_LEVELEK_DB))


def uj_levelek(beallitas: dict | None = None) -> str:
    """A „Fontos levelek figyelője” forrása. Gmail-bekötéssel a gépi szűrőn átjutott levelek (`jelolt_levelek`);
    anélkül a capture-daemon legutóbbi levelei (azonosító, tárgy). Amíg nem jön új (szűrőn átjutó) levél, a kimenet
    bájtra ugyanaz: az ügynök el sem indul (nulla modellhívás). Bekötés nélkül hibát dob (a figyelő hibaként kezeli,
    nem változásként)."""
    gmail = _DEPS.get("gmail")
    svc = gmail() if callable(gmail) else None
    if svc is not None:
        return jelolt_levelek(svc)
    get_db = _DEPS.get("get_db")
    if get_db is None:
        raise RuntimeError("a kezdeményezés nincs bekötve (get_db)")
    conn = get_db()
    try:
        sorok = conn.execute("SELECT id, subject FROM messages WHERE sender = 'capture-daemon' AND subject LIKE ? "
                             "ORDER BY id DESC LIMIT ?", ("📧%", UJ_LEVELEK_DB)).fetchall()
    finally:
        conn.close()
    return "\n".join(f"{r['id']}\t{r['subject']}" for r in sorok)


def _forrasok_regisztral() -> None:
    import figyelo
    figyelo.forras("uj_levelek", szabaly=NEMITAS_SZABALY)(uj_levelek)


_forrasok_regisztral()


# ══ CRON: a napi kezdeményezés ═════════════════════════════════════════════════════════════════════════════════

_FUT: set = set()


def cron_lepes(most_helyi: datetime) -> None:
    """A cron-szál percenként hívja (Budapest-idő). Naponta egyszer, `ora()` után: a kezdeményezés háttérfeladatként
    (a PG- és a DB-olvasás nem tarthatja fel a percre pontos cront). Sosem dob."""
    try:
        if not bekapcsolva() or most_helyi.hour < ora():
            return
        nap = most_helyi.date().isoformat()
        import pgtar
        kv = pgtar.kv()
        if kv.olvas(KV_KULCS) == nap:
            return
        kv.ir(KV_KULCS, nap)
        t = asyncio.get_running_loop().create_task(kezdemenyez())
        _FUT.add(t)
        t.add_done_callback(_FUT.discard)
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a napi lépés hibás: %s", e)


# ══ A NAPI SOR: mit tanult a rendszer (egyesítés, 12-02) ═════════════════════════════════════════════════════════
# A Kommandant döntése (12-02): napi egy sor tájékoztatás arról, mit tanult a rendszer (kurátor, később a tanulókör).
# NEM külön üzenet: a napi kezdeményezés első kártyája elé kerül; ha aznap nincs új javaslat, egyedül megy, egyszer.

_NAPI_SOR: dict[str, Callable[[], str]] = {}


def napi_sor_forras(nev: str, fv: Callable[[], str]) -> None:
    """Egy forrás a napi sorhoz (`fv()` → egy magyar mondat vagy ""; a forrás maga jelöli, mit közölt már)."""
    _NAPI_SOR[str(nev)] = fv


def napi_sorok() -> list[str]:
    ki = []
    for nev, fv in list(_NAPI_SOR.items()):
        try:
            s = str(fv() or "").strip()
        except Exception as e:  # noqa: BLE001 — egy forrás hibája nem viszi el a többit
            logger.warning("kezdemenyezes: a(z) %s napi sora hibás: %s", nev, e)
            continue
        if s:
            ki.append(s)
    return ki


def napi_fej(sorok: list[str]) -> str:
    return ("🧠 <b>Ma a rendszer:</b> " + " ".join(html.escape(s) for s in sorok)) if sorok else ""


def reggeli_magvetes(most_helyi: datetime | None = None, *, kv=None) -> list[dict]:
    """A napi magvetés a REGGELI BLOKKHOZ (egyesítés 12-02): a Nachtschicht reggeli jelentése hívja (a
    `siabot_bekotes.reggeli_blokk`-on át), és a napot ugyanazzal a jelölővel zárja, mint a 10 órás út — így a
    javaslatok a reggeli jelentésben jönnek, nem külön üzenetben; ha a jelentés elmaradt, a 10 órás út viszi őket
    (kártyákkal). → az új javaslatok. Sosem dob."""
    try:
        if not bekapcsolva():
            return []
        import javaslat
        import pgtar
        kv = kv or pgtar.kv()
        nap = (most_helyi or datetime.now(ZoneInfo("Europe/Budapest"))).date().isoformat()
        if kv.olvas(KV_KULCS) == nap:
            return []
        kv.ir(KV_KULCS, nap)
        return javaslat.kezdemenyez()
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a reggeli magvetés hibás: %s", e)
        return []


async def kezdemenyez() -> list[dict]:
    """A javaslatok felvétele; ha a Telegram-kártya be van kapcsolva, kártya gombokkal — a napi sor (mit tanult a
    rendszer) az első kártya elején, EGY üzenetben; új javaslat nélkül a napi sor egyedül. → az új javaslatok."""
    import javaslat
    try:
        ujak = await asyncio.to_thread(javaslat.kezdemenyez)
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a javaslatok felvétele hibás: %s", e)
        ujak = []
    if ujak:
        logger.info("kezdemenyezes: %d új javaslat (%s)", len(ujak), ", ".join(r["cim"] for r in ujak))
    if telegram_kartya():
        fej = napi_fej(await asyncio.to_thread(napi_sorok))
        for i, r in enumerate(ujak):
            await kartya_kuld(r, fej=fej if i == 0 else "")
        if fej and not ujak:
            try:
                kuld = _DEPS.get("telegram")
                if kuld is not None:
                    await kuld(fej)
            except Exception as e:  # noqa: BLE001
                logger.warning("kezdemenyezes: a napi sor nem ment ki: %s", e)
    return ujak


async def kartya_kuld(r: dict, *, fej: str = "") -> bool:
    """Egy javaslat Telegram-kártyája gombokkal (`fej`: a napi sor, az első kártya elején). Sosem dob."""
    import javaslat
    try:
        tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
        szoveg, gombok = javaslat.kartya(r, tok)
        if fej:
            szoveg = f"{fej}\n\n{szoveg}"
        kuld = _DEPS.get("telegram_gombos") or _telegram_gombos
        await kuld(szoveg, gombok)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("kezdemenyezes: a kártya nem ment ki (%s): %s", r.get("id"), e)
        return False


async def _telegram_gombos(szoveg: str, gombok: list[dict]) -> None:
    tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
    chat = (_DEPS.get("chat_id") or (lambda: ""))() or ""
    if not (tok and chat):
        return
    import httpx
    async with httpx.AsyncClient(timeout=15) as c:
        await c.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                     json={"chat_id": chat, "text": szoveg[:4000], "parse_mode": "HTML",
                           "disable_web_page_preview": True, "reply_markup": {"inline_keyboard": [gombok]}})


# ══ TELEGRAM-GOMB ══════════════════════════════════════════════════════════════════════════════════════════════

def gomb_e(adat: str) -> bool:
    try:
        import javaslat
        return javaslat.gomb_e(adat)
    except Exception:  # noqa: BLE001
        return False


async def gomb_kezel(adat: str) -> str:
    """A javaslat-gomb (a server `_gomb_kezel` hívja, a nyugta és a billentyűzet levétele után). → a válasz szövege
    (a hívó küldi ki). Sosem dob."""
    try:
        import javaslat
        tok = (_DEPS.get("bot_token") or (lambda: ""))() or ""
        return await asyncio.to_thread(javaslat.gomb_kezel, adat, token=tok)
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a gomb kezelése hibás: %s", e)
        return f"A javaslat-gomb most nem kezelhető ({type(e).__name__})."


# ══ SZÓBELI (a Feldwebel elején, LLM nélkül) ═══════════════════════════════════════════════════════════════════

def szobeli(szoveg: str, *, ki: str = "kommandant") -> str | None:
    """A szóbeli kérés feldolgozása (szinkron, teszthez is): a javaslat-válasz („#J3 kérem”), a lista, és a tervrajz-
    szándék → ütemezett feladat. → a válasz, vagy None. Kikapcsolva mindig None. Sosem dob."""
    if not bekapcsolva():
        return None
    try:
        import javaslat
        import tervrajz
        v = javaslat.szobeli(szoveg, ki=ki)
        if v is not None:
            return v
        sz = tervrajz.felismer(szoveg)
        if sz is None:
            return None
        get_db = _DEPS.get("get_db")
        if get_db is None:
            return None
        out = tervrajz.letrehoz(sz.kulcs, sz.ertekek, get_db=get_db, ki=ki)
        if out.get("ok"):
            return out["uzenet"]
        return f"Nem tudtam beütemezni: {out.get('error')}"
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a szóbeli feldolgozás hibás: %s", e)
        return None


async def szobeli_kezel(ctx, szoveg: str, chat_id) -> str | None:
    """A Feldwebel horga (a responder a többi szóbeli kezelő mellett hívja). A válasz a Kommandant csatornájára és az
    előzménybe. None: a rendes kör. Sosem dob."""
    try:
        if not bekapcsolva() or not str(szoveg or "").strip():
            return None
        valasz = await asyncio.to_thread(szobeli, szoveg)
        if valasz is None:
            return None
        from feldwebel.history import add_message
        add_message(chat_id, "user", szoveg)
        await ctx.telegram_push(f"🗓 <b>Automatizmus</b>\n\n{html.escape(valasz)}")
        add_message(chat_id, "assistant", valasz, "feldwebel")
        return valasz
    except Exception as e:  # noqa: BLE001
        logger.error("kezdemenyezes: a szóbeli horog hibás: %s", e)
        return None


# ══ KABIN (a ui_kabin `_vedett`-jével kötve) ═══════════════════════════════════════════════════════════════════

def kabin_allapot() -> dict:
    """A munkapad „Javaslatok” kártyája + az incidensek (nyugtázható) + a futásnapló. Sosem dob."""
    import incidens
    import javaslat
    ki: dict[str, Any] = {}
    try:
        ki["javaslatok"] = javaslat.kabin_allapot()
    except Exception as e:  # noqa: BLE001
        ki["javaslatok"] = {"fuggo": [], "hiba": type(e).__name__}
    try:
        ki["incidensek"] = incidens.kabin_allapot()
    except Exception as e:  # noqa: BLE001
        ki["incidensek"] = {"nyitott": [], "hiba": type(e).__name__}
    return ki


def kabin_jelzes() -> dict:
    """A 12 mp-es állapot-lekérdezés kis része: hány függő javaslat és nyitott incidens van."""
    import incidens
    import javaslat
    try:
        return {"javaslat": len(javaslat.fuggok()), "incidens": len(incidens.nyitottak())}
    except Exception:  # noqa: BLE001
        return {"javaslat": 0, "incidens": 0}


async def api_javaslatok(request):
    from starlette.responses import JSONResponse
    return JSONResponse(await asyncio.to_thread(kabin_allapot))


async def _torzs(request) -> dict:
    try:
        d = json.loads((await request.body()) or b"{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


async def api_javaslat_dont(request):
    """POST {id, muvelet: elfogad|elvet}."""
    from starlette.responses import JSONResponse
    import javaslat
    b = await _torzs(request)
    out = await asyncio.to_thread(javaslat.dont, str(b.get("id") or ""), str(b.get("muvelet") or ""))
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


async def api_incidens_nyugtaz(request):
    """POST {id} — a Kommandant nyugtázza: ugyanez a hiba nem csörög újra."""
    from starlette.responses import JSONResponse
    import incidens
    b = await _torzs(request)
    ok = await asyncio.to_thread(incidens.nyugtaz, str(b.get("id") or ""))
    return JSONResponse({"ok": ok} if ok else {"hiba": "nincs ilyen nyitott incidens"}, status_code=200 if ok else 400)
