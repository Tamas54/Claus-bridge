"""COORDINATOR (2026-11-30) — az ÜGYGAZDA: amit egy ügynök a Kommandant kéréséből másnak átad, azt végigviszi, és a
végén EGYSZER jelent.

A Kommandant (11-30): „a mi rendszerünknek A FELADAT MEGOLDÁSA a feladata — és nem az, hogy mindenkit mindenkihez
küldözgessék.” „ha én valamit kérek, akkor azt ÉN KÉRTEM … engem nem érdekel hogyan, de legyen végrehajtva.” És:
„Elnevezhetünk egy külön ügynököt is »ügygazdának« mondjuk Coordinator-nak.” Később: „Hogy az adott feladatot Ő amúgy
kiad-e alügynöknek, külön létrehoz-e kettőt, utána megszünteti-e, az nem érdekel bennünket. Az érdekel bennünket, hogy
végrehajtja-e a feladatot.”

AMI AZNAP TÖRTÉNT: a Leutnant a #13 átírását visszadobta, aztán a Fabernek adta; a Kommandant a Faber technikai üzeneteit
kapta (megkaptam, dolgozik, jóváhagyásra vár, élesítve, 4× „nincs mit eldönteni”), és senki nem zárta le egy mondatban,
hogy kész. A „heti fitnesz” kérdésre a Feldwebel a Fabernek adott feladatot (#14), és azt írta, „Faber Telegramon
jelentkezik” — a kört senki nem zárta.

AMIRE ÉPÜL (párhuzamos gépezet nincs)
------------------------------------
  * AZ ÜGY a FELADAT-FŐKÖNYV egy sora (`feladat_fokonyv`, Postgres `feladat` tábla a `pgtar`-on; teszt alatt memória),
    `tipus="ugy"`: a Kommandant szava szó szerint (`cel`, `forras.uzenet`), a csatorna, a terv, az állapot (dolgozik /
    rád vár / kész / leállítva), a történet (`lepesek`), a következő ellenőrzés (`ebresztes`), a várakozás
    (`varakozas`, a főkönyv kódból nézett időpontja), és két új mező: `resztvevok`, `ugy` (az ügygazda állapota). A
    jele ugyanaz („#F12”): a Telegram-válasz, a „#F12 …”, a kabin munkapadja, a `feladat` eszköz (lista, állapot,
    válasz, leállítás) és a bizalmi kapu bírója (a delegált kérés a Kommandant szava) változtatás nélkül látja.
  * A LÉPÉS a főkönyv futtatóján és cron-lépésén megy (`_futtato` → `lepes`), modell nélkül: a résztvevők állapota
    kódból (a Faber `faber:uzenet` / `faber:esemeny` / `faber:kapu` sorai a `messages`-ben, az `ai_tasks`, a főkönyv
    sorai). Modell CSAK a tervhez (nyitáskor), az összevetéshez (ha egy résztvevő végzett) és a saját végrehajtó körhöz.
  * ESEMÉNYBŐL: a Faber üzenete (`/api/messages`), a felhős [Mehet], az `ai_task` szálának vége, a feladat és a
    feladat-ügynök futásának vége `jelez()`-zel azonnal ránézet; a főkönyv cron-lépése (`KOVETES_S`) a biztonsági háló.
  * A VÉGREHAJTÓ KÖR a Feldwebel gépezete a Coordinator szerepével (mint a Leutnant: `responder.Szerep`), háttérkörként,
    az ügyhöz kötve (`ugy=<id>`): a kör belső írása (feladatlista) és a belső munkaadás (Faber-kívánság, ai_task,
    feladat-ügynök, feladat) fut; kifelé ható lépés (levél, üzenet, fizetés, publikálás) a meglévő úton, a Kommandant
    igenjével vagy a bizalmi kapun — a `BIZALOM_MOD` árnyék marad.
  * A ZÁRÓJELENTÉS a főkönyv `_szol`-ján megy: a kabin ablakába, a fő beszélgetés előzményébe (csak-Claude), és a
    Kommandant csatornájára, ahol kérdezte (a kabinból indított csak a kabinba). Csendes órában (02–06) a vége után.

EGY HANG: az ügy résztvevőinek rutinüzenete nem megy a Kommandantnak (`elnyel`, `elnyel_faber`): a feladat eredménye,
a felhős [Mehet] utáni „beolvasztva”, és a Faber-kívánság azonnali nyugtája (a relay `csatorna: web`) a kabinban marad. A
DÖNTÉST kérő üzenet (a Faber [Mehet]-kártyája, a bizalmi kapu kérdése, a feladat kérdése) változatlanul kimegy. A gépi
Faber a többi üzenetét (élesítve, nem sikerült) MAGA küldi a Telegramra (`~/faber/faber.py` `uzen`) — azt a Bridge nem
látja előre; a relay az ügyhöz kötött kívánságon jelzi (`csendes: true`), a Faber-oldali szűrés a Faber dolga.
Egy kivétel (12-04, Faber #26, a Kommandant kérése): ha a Faber a határidőn (`COORDINATOR_FABER_ATVETEL_PERC`, alap 15
perc) belül nem veszi át a kérést, a Coordinator ezt egyszer, magától jelzi, a mért életjelekkel (`_atvetel_hatarido`).

SZEMÉLYES ADAT — CSAK CLAUDE: a cél (`coordinator/`) az `llm_kapu.SZEMELYES_CELOK`-ban, a név a
`CSAK_CLAUDE_UGYNOKOK`-ban; a szint-tábla „coordinator” sora Sonnet. `COORDINATOR=ki` a vészfék: új ügy nem nyílik,
a nyitottakhoz nem nyúl, az elnyelés is kikapcsol (minden a régi úton megy).
"""
from __future__ import annotations

import asyncio
import contextvars
import copy
import dataclasses
import functools
import hashlib
import html
import json
import logging
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field

import alugynok
import cimzett
import feladat_fokonyv as ff
import llm_kapu
import megallasi_kapu

logger = logging.getLogger("coordinator")

KULCS = "coordinator"
NEV = "Coordinator"
#: a kabin bal sávja és a közös feladatok szerep-sora
LEIRAS = "az ügygazda: amit átadtak, végigviszi, és egyszer jelent · Claude Sonnet"
CEL_BESZELGETES = f"{KULCS}/telegram"
KI_ERTEKEK = ("0", "ki", "off", "nem", "false")

#: a biztonsági háló: ennyi időnként néz rá egy nyitott ügy résztvevőire (kódból, modell nélkül)
KOVETES_S = 300
#: a Bridge-műhely élesítése után ennyit vár a végrehajtó körrel (a deploy új folyamatot indít — az új képesség ott lesz)
DEPLOY_VARAS_S = 8 * 60
#: ennyi saját próba (végrehajtó kör, újrakért Faber) után a hiányt a Kommandant elé teszi
PROBA_MAX = 2
#: a lezárt ügy résztvevőjének késő rutinüzenete (a Faber „élesítve ✅”-ja) ennyi ideig még elnyelődik
ELNYEL_UTOLSO_S = 15 * 60
#: ha a Faber ennyi idő alatt sem veszi fel a kívánságot (a gép ki van kapcsolva), a résztvevő „nem sikerült”
FABER_FELVETEL_S = 6 * 3600
#: 12-04 (Faber #26): ha a Faber ennyi perc alatt sem veszi át a reléjét (a lekérdezése nem kapta meg), a Coordinator
#: magától, egyszer szól a mért állapottal. Kapcsoló: `COORDINATOR_FABER_ATVETEL_PERC` (szám; 0 / ki: nem szól). Az
#: alap 15 perc: a gépi Faber 10 mp-enként kérdez, a 15 perc egy hosszú lépésnek is bőven elég
FABER_ATVETEL_PERC_ALAP = 15
EREDMENY_KAR = 3000
JELENTES_MAX = 1200
TERV_MAX = 6

#: a résztvevő állapotai (normalizálva)
FUT, DONTES, KESZ, HIBA, ELVETVE = "fut", "dontesre_var", "kesz", "hibas", "elvetve"
VEGALLAPOT = (KESZ, HIBA, ELVETVE)
ALLAPOT_NEV = {FUT: "dolgozik", DONTES: "a döntésedre vár", KESZ: "kész", HIBA: "nem sikerült", ELVETVE: "elvetve"}
FAJTA_NEV = {"faber": "Faber", "ai_task": "AI-ügynökök (ai_task)", "ugynok": "feladat-ügynök", "feladat": "feladat",
             "coordinator": "a Coordinator saját köre"}
#: a Faber-kérelem állapota (a Faber `allit()`-ja, `faber:esemeny`) → a résztvevőé (a `server.FABER_TETEL_ALLAPOT`-tal egyezik)
FABER_ALLAPOT = {"uj": FUT, "dolgozik": FUT, "cli_clausnak": FUT, "jovahagyasra_var": DONTES, "elesitve": KESZ,
                 "nincs_valtozas": KESZ, "elvetve": ELVETVE, "bukott": HIBA, "nem_tudta": HIBA, "visszaallitva": HIBA,
                 # 12-02 (egyesítés, az önfejlesztő Faber új állapotai): az első kapu döntésre vár; az elfogyott keret
                 # megállás, nem hiba (a következő éjszaka folytatja); az alkotmány tiltása végleges „nem sikerült”
                 "inditasra_var": DONTES, "keret_elfogyott": FUT, "alkotmany_tiltva": HIBA}
#: a Faber-állapotok, amelyeknél a közös név („dolgozik”, „nem sikerült”) félrevezetne — a Kommandant ezt látja helyette
FABER_ALLAPOT_NEV = {
    "inditasra_var": "az első kapunál vár: indulás előtt a döntésedre (Kezdd el / Nem kell)",
    "keret_elfogyott": "megállt: elfogyott az éjszakai keret; a következő éjszaka keretéből folytatja",
    "alkotmany_tiltva": "nem indult: az alkotmány tiltja (a Faber saját kapujához gépi kérelem nem nyúlhat)",
}


#: 12-03 (Faber #23): a Faber-relé mért kézbesítése, amíg kérelem nem lett belőle (`faber_kezbesites`)
KEZBESITES_NEV = {"elkuldve": "sorban: a Faber még nem vette át", "atveve": "a Faber átvette, kérelem még nincs"}


def kezbesites_nev(p: dict) -> str | None:
    """A Faber-résztvevő mért kézbesítése, amíg a Faber nem jelzett (kérelem-állapot nélkül „dolgozik” lenne)."""
    if p.get("fajta") == "faber" and not p.get("faber_allapot") and p.get("allapot") == FUT \
            and not (p.get("ref") or {}).get("kerelem"):
        return KEZBESITES_NEV.get(str(p.get("kezbesites") or ""))
    return None


def allapot_nev(p: dict) -> str:
    """Egy résztvevő állapota a Kommandant nyelvén: a Faber beszédes állapota, ha van, különben a közös név."""
    return (kezbesites_nev(p) or FABER_ALLAPOT_NEV.get(str(p.get("faber_allapot") or ""))
            or ALLAPOT_NEV.get(p.get("allapot"), p.get("allapot")))

UGY_NYUGTA = ("Ügy nyílt: {jel}. A Coordinator viszi végig, és ha kész, egy üzenetben jelenti itt. Közben nem kell "
              "semmit tenned.")
#: a Faber-relay régi nyugtája (Telegramon „ő maga válaszol”) helyett — az ügyben a Coordinator jelent. 12-04 (Faber
#: #26): a relé csak sorba állítás, nem kézbesítés; az átvételt a Coordinator méri
FABER_UGY_NYUGTA = ("Sorba állítva a Fabernek; ez még nem átvétel, az átvételt a Coordinator méri, és ha késik, szól. "
                    + UGY_NYUGTA)


def bekapcsolva() -> bool:
    """`COORDINATOR=ki` a vészfék; alapból BE (a Kommandant jóváhagyta, 11-30)."""
    return (os.environ.get("COORDINATOR") or "be").strip().lower() not in KI_ERTEKEK


def cel(mi: str) -> str:
    """A kapu célja: `coordinator/<mi>` (a szint-tábla „coordinator” sora: Sonnet; személyes: csak Claude)."""
    return f"{KULCS}/{re.sub(r'[^a-z_/]', '', str(mi or 'kor').lower()) or 'kor'}"


def modell() -> str:
    return llm_kapu.SZINTEK[llm_kapu._TABLA_SZINT[KULCS]]["modell"]


def _szint() -> str:
    return llm_kapu._TABLA_SZINT[KULCS]


def _rovid(s, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: max(0, n - 1)].rstrip() + "…"


# ══ 1. BEKÖTÉS, ESEMÉNYSOR ═══════════════════════════════════════════════════════════════════════════════════════

_DEPS: dict = {}
#: a szálból (ai_task) érkező jelzések: a fő eseményhurok cron-lépése üríti
_SOR: deque = deque(maxlen=500)
_SOR_ZAR = threading.Lock()
_HATTER: set = set()
_FUT: set[int] = set()
_UJRA: set[int] = set()


def beallit(**deps) -> None:
    """A Bridge bekötése (server.py): get_db (a régi mag: messages, ai_tasks), faber_kivansag(szoveg, repo,
    kommandant_szava) → relay-azonosító (az újrakérés útja, `forras: coordinator`, az ügy Kommandant-szavával); tesztben llm (a `llm_kapu.strukturalt` alakja), vegrehajto(f, utasitas) → (szöveg,
    hiba), most() → epoch."""
    _DEPS.clear()
    _DEPS.update(deps)


def bekotve() -> bool:
    return bool(_DEPS.get("get_db"))


def _get_db():
    return _DEPS.get("get_db") or ff._get_db()


def _most() -> float:
    f = _DEPS.get("most")
    return float(f()) if f else time.time()


def _inditsd(coro) -> bool:
    """Háttérfeladat a futó eseményhurkon, ÚJ kontextusban (egy kabin-kör kimenetébe se szóljon). → indult-e."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return False
    t = loop.create_task(coro, context=contextvars.Context())
    _HATTER.add(t)
    t.add_done_callback(_HATTER.discard)
    return True


async def var_hatter(korlat: int = 50) -> None:
    """A futó háttérfeladatok kivárása (teszt, leállás)."""
    for _ in range(korlat):
        sajat = asyncio.current_task()
        fut = [t for t in list(_HATTER) if t is not sajat and not t.done()]
        if not fut:
            return
        await asyncio.gather(*fut, return_exceptions=True)


def jelez(fajta: str, **ref) -> None:
    """Egy résztvevő eseménye (Faber-üzenet, ai_task vége, feladat vége): az érintett ügyek ránéznek. Szálból is hívható
    (ott a sorba kerül, a cron-lépés üríti). Sosem dob."""
    if not bekapcsolva():
        return
    try:
        with _SOR_ZAR:
            _SOR.append((str(fajta), dict(ref)))
        _inditsd(_sor_feldolgoz())
    except Exception as e:  # noqa: BLE001
        logger.debug("coordinator: a jelzés kimaradt: %s", e)


def cron_lepes() -> bool:
    """Percenként (server._cron_loop): a szálból jött jelzések feldolgozása. Üres sornál semmi."""
    if not bekapcsolva() or not _SOR:
        return False
    return _inditsd(_sor_feldolgoz())


async def _sor_feldolgoz() -> None:
    with _SOR_ZAR:
        tetelek = list(_SOR)
        _SOR.clear()
    if not tetelek:
        return
    try:
        nyitott = await asyncio.to_thread(_nyitott_ugyek)
    except Exception as e:  # noqa: BLE001
        logger.warning("coordinator: a főkönyv nem olvasható: %s", e)
        return
    erintett = []
    for f in nyitott:
        if any(_illik(p, fajta, ref) for fajta, ref in tetelek for p in f.resztvevok if p.get("allapot") not in VEGALLAPOT):
            erintett.append(f.id)
    for fid in dict.fromkeys(erintett):
        await ellenoriz(fid)


def _illik(p: dict, fajta: str, ref: dict) -> bool:
    if p.get("fajta") != fajta:
        return False
    r = p.get("ref") or {}
    if fajta == "faber":
        k = ref.get("kerelem")
        return k is None or r.get("kerelem") in (None, int(k))
    if fajta == "ai_task":
        return str(r.get("task_id")) == str(ref.get("task_id"))
    if fajta == "feladat":
        return str(r.get("fid")) == str(ref.get("fid"))
    if fajta == "ugynok":
        return str(r.get("rid")) == str(ref.get("rid"))
    return False


def _nyitott_ugyek() -> list:
    return [f for f in ff.fokonyv().lista(allapotok=ff.NYITOTT, limit=100) if f.tipus == "ugy"]


# ══ 2. AZ ÜGY NYITÁSA: az átadás (Feldwebel, Leutnant, a saját végrehajtó kör) ════════════════════════════════════

#: az átadó eszközök: ezek adják a Kommandant kérését (vagy egy részét) másnak
def atado(nev: str, args: dict | None) -> bool:
    a = args if isinstance(args, dict) else {}
    if nev == "faber":
        return str(a.get("tipus") or "") == "kivansag"
    if nev == "ugynok":
        m = str(a.get("muvelet") or "")
        return m == "futtat" or (m == "indit" and not str(a.get("utemezes") or "").strip())
    if nev == "feladat":
        return str(a.get("muvelet") or "") == "indit"
    return nev in ("ai_task", "hopsz")


def ugy_lesz(kor: dict | None) -> bool:
    """Ebből a körből nyílhat-e (vagy él-e) ügy: a Kommandant szava van mögötte, vagy egy ügy saját köre."""
    if not bekapcsolva() or not bekotve() or not kor:
        return False
    if kor.get("ugy"):
        return True
    if kor.get("hatter"):
        return False
    import bizalom
    return bool(bizalom.sajat_szavak(kor.get("text") or "").strip())


def _kor_kulcs(kor: dict, szoveg: str) -> str:
    """Egy Kommandant-kör = egy ügy (több átadás egy körben egy ügy résztvevői). A nyom kör-azonosítója, ha van."""
    try:
        import nyom
        gy = nyom.aktiv()
        kid = getattr(getattr(gy, "nyom", None), "kor_id", "") if gy is not None else ""
        if kid:
            return f"ugy:kor:{kid}"
    except Exception:  # noqa: BLE001
        pass
    h = hashlib.sha1(f"{kor.get('chat_id')}|{kor.get('szerep')}|{szoveg}|{int(_most() // 600)}".encode()).hexdigest()
    return f"ugy:h:{h[:24]}"


def _csatorna() -> str:
    try:
        import bizalom
        return bizalom._kor_csatorna() or "telegram"
    except Exception:  # noqa: BLE001
        return "telegram"


def _ugy_nyit_sync(kor: dict, szoveg: str, csatorna: str):
    f = ff.Feladat(kulcs=_kor_kulcs(kor, szoveg), tipus="ugy", cim=_rovid(szoveg, 60) or "ügy",
                   cel=szoveg[:ff.CEL_MAX], feltetel="a Kommandant kérése teljesül",
                   forras={"tipus": "ugy", "csatorna": csatorna, "chat_id": str(kor.get("chat_id") or ""),
                           "szerep": str(kor.get("szerep") or "feldwebel"), "uzenet": szoveg[:ff.FORRAS_UZENET_MAX]},
                   ebresztes=_most() + KOVETES_S, ugy={"probak": 0}, modell=modell())
    f.esemeny(f"ügy nyílt ({f.forras['szerep']} kérésére)", "rendszer", most=_most())
    return ff.fokonyv().uj(f)


async def ugy_nyit(kor: dict | None, *, letrehoz: bool = True):
    """Az ügy ehhez a körhöz: a meglévő (ugyanaz a kör, vagy az ügy saját köre), vagy új (`letrehoz`). → Feladat | None."""
    if not ugy_lesz(kor):
        return None
    if kor.get("ugy"):
        return await asyncio.to_thread(ff.fokonyv().olvas, int(kor["ugy"]))
    import bizalom
    szoveg = bizalom.sajat_szavak(kor.get("text") or "").strip()
    if not letrehoz:
        return await asyncio.to_thread(ff.fokonyv().kulccsal, _kor_kulcs(kor, szoveg))
    f, uj = await asyncio.to_thread(_ugy_nyit_sync, kor, szoveg, _csatorna())
    if uj:
        ff._frissult()
        logger.info("coordinator: ügy nyílt %s „%s”", ff.jel(f.id), _rovid(szoveg, 80))
        _inditsd(_terv_es_ellenoriz(f.id))
    return f


def _json(s) -> dict:
    try:
        d = json.loads(s) if isinstance(s, str) else s
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def resztvevo_eredmenybol(nev: str, args: dict | None, eredmeny) -> dict | None:
    """Az átadó eszköz eredményéből a résztvevő (fajta + hivatkozás), vagy None, ha az átadás nem ment."""
    a = args if isinstance(args, dict) else {}
    d = _json(eredmeny)
    if not d or d.get("error") or d.get("hiba"):
        return None
    if nev == "faber":
        if d.get("csatolva"):
            return {"fajta": "faber", "ref": {"kerelem": int(d["csatolva"]), "repo": a.get("repo")},
                    "szoveg": _rovid(a.get("szoveg"), 400)}
        if d.get("ok") and d.get("relay"):
            return {"fajta": "faber", "ref": {"relay": int(d["relay"]), "repo": a.get("repo")},
                    "szoveg": str(a.get("szoveg") or "")[:400]}
        return None
    if nev == "hopsz":
        return {"fajta": "faber", "ref": {"relay": int(d["relay"]), "repo": "bridge", "hopsz": True},
                "szoveg": ""} if d.get("relay") else None
    if nev == "ai_task":
        return {"fajta": "ai_task", "ref": {"task_id": int(d["task_id"])}, "szoveg": _rovid(a.get("title"), 200)} \
            if d.get("task_id") else None
    if nev == "feladat":
        fid = (d.get("feladat") or {}).get("id") if isinstance(d.get("feladat"), dict) else None
        return {"fajta": "feladat", "ref": {"fid": int(fid)}, "szoveg": _rovid(a.get("cim"), 200)} if fid else None
    if nev == "ugynok":
        u = d.get("ugynok") if isinstance(d.get("ugynok"), dict) else {}
        rid = u.get("rid") or u.get("id")
        m = re.search(r"(\d+)", str(rid or ""))
        return {"fajta": "ugynok", "ref": {"rid": int(m.group(1))}, "szoveg": _rovid(u.get("nev") or a.get("nev"), 120)} \
            if (d.get("ok") and m) else None
    return None


def _resztvevo_hozzaad(fid: int, r: dict) -> None:
    most = _most()

    def fv(x):
        if any(p.get("fajta") == r["fajta"] and p.get("ref") == r["ref"] for p in x.resztvevok):
            return None
        n = max([int(p.get("n") or 0) for p in x.resztvevok] + [0]) + 1
        p = {"n": n, "fajta": r["fajta"], "nev": FAJTA_NEV.get(r["fajta"], r["fajta"]), "ref": r["ref"],
             "szoveg": r.get("szoveg") or "", "allapot": r.get("allapot") or FUT, "allapot_nev": "", "eredmeny": "",
             "eredmeny_rovid": "", "ido": most, "ertekelve": False}
        p["allapot_nev"] = ALLAPOT_NEV.get(p["allapot"], p["allapot"])
        if r.get("eredmeny"):
            p["eredmeny"] = str(r["eredmeny"])[:EREDMENY_KAR]
            p["eredmeny_rovid"] = _rovid(r["eredmeny"], 200)
        x.resztvevok = (x.resztvevok + [p])[-20:]
        x.esemeny(f"résztvevő: {p['nev']}" + (f" ({_rovid(p['szoveg'], 80)})" if p["szoveg"] else ""), "resztvevo",
                  most=most)
        x.ebresztes = min(float(x.ebresztes or most + KOVETES_S), most + KOVETES_S)
        return x
    ff.fokonyv().modosit(fid, fv)
    ff._frissult()


async def atadas_utana(nev: str, args: dict | None, eredmeny, kor: dict | None):
    """A responder átadó ágainak horga (faber kívánság, ai_task, ugynok futtatás, feladat indítás, HOPSZ): ha az
    átadás ment, ügy nyílik (vagy az ügy résztvevőt kap), és az eredmény az ügy jelét és nyugtáját hordozza. Hibánál a
    változatlan eredmény. Sosem dob."""
    try:
        if not atado(nev, args) or not ugy_lesz(kor):
            return eredmeny
        r = resztvevo_eredmenybol(nev, args, eredmeny)
        if r is None:
            return eredmeny
        # a FELADAT (főkönyv) maga is gazdás munka (cél, feltétel, saját egy jelentés): magában nem nyit ügyet — csak egy
        # már meglévő ügy résztvevője lesz (ugyanaz a kör, vagy a Coordinator saját köre); akkor az eredményét az ügy váltja
        f = await ugy_nyit(kor, letrehoz=(nev != "feladat"))
        if f is None or f.tipus != "ugy":
            return eredmeny
        await asyncio.to_thread(_resztvevo_hozzaad, f.id, r)
        d = _json(eredmeny)
        if not d:
            return eredmeny
        d["ugy"] = {"jel": ff.jel(f.id), "uzenet": UGY_NYUGTA.format(jel=ff.jel(f.id))}
        if nev == "faber" and not d.get("csatolva"):
            d["uzenet"] = FABER_UGY_NYUGTA.format(jel=ff.jel(f.id))
        return json.dumps(d, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001 — a régi út nem állhat meg az ügy miatt
        logger.warning("coordinator: az átadás nem lett ügy (%s): %s", nev, e)
        return eredmeny


# ══ 3. VÁRAKOZÁS: „holnap 14:00 után” ═══════════════════════════════════════════════════════════════════════════

try:
    from zoneinfo import ZoneInfo
    BP = ZoneInfo("Europe/Budapest")
except Exception:  # noqa: BLE001
    BP = timezone(timedelta(hours=1))

_NAPOK = {"hétfő": 0, "hetfo": 0, "kedd": 1, "szerd": 2, "csütörtök": 3, "csutortok": 3, "péntek": 4, "pentek": 4,
          "szombat": 5, "vasárnap": 6, "vasarnap": 6}
_NAP_MINTA = re.compile(r"\b(holnapután|holnaputan|holnap|ma|hétfő\w*|hetfo\w*|kedd\w*|szerd\w*|csütörtök\w*|"
                        r"csutortok\w*|péntek\w*|pentek\w*|szombat\w*|vasárnap\w*|vasarnap\w*)\b", re.IGNORECASE)
#: „14:00”, „14.30” (de a „2026.11.30.” dátum nem), „16 órakor”, „9-kor”, „16:13kor” (kötőjel nélkül is).
#: 12-11 (Faber #42): a Kommandant „16:15kor”-t írt; a perc utáni „kor” miatt az első ág nem illett (nincs szóhatár), a
#: második a PERCET vette órának → holnap 15:00 lett. Ezért a perc után a „kor” is lezár, és a kettőspont utáni szám
#: nem lehet óra.
_ORA_MINTA = re.compile(r"(?<![\d.])(?P<o1>[01]?\d|2[0-3])(?::(?P<p1>[0-5]\d)|\.(?P<p2>[0-5]\d)(?!\.))"
                        r"(?:\b|(?=k[oö]r\b))(?![.:]\d)|"
                        r"(?<![\d.:])\b(?P<o2>[01]?\d|2[0-3])\s*(?:óra(?:kor)?|h\b|-?kor\b|-?k[oö]r\b|órától|"
                        r"óra\s+után)", re.IGNORECASE)
#: az ígéret: első személyű jövő idejű cselekvés („megnézem”, „szólok”, „jelentkezem”…)
_IGERET = re.compile(r"\b(megnézem|megnezem|szólok|szolok|jelentkezem|ellenőrzöm|ellenorzom|elküldöm|elkuldom|"
                     r"intézem|intezem|megcsinálom|megcsinalom|visszatérek|visszaterek|rákérdezek|rakerdezek|"
                     r"utánanézek|utananezek|megkérdezem|megkerdezem|jelentem|lefuttatom|frissítem|frissitem)\b",
                     re.IGNORECASE)


def ido_kifejezes(szoveg: str, most: float | None = None) -> float | None:
    """„holnap 14:00 után”, „ma 16 órakor”, „hétfőn 9-kor”, „14:30 után” → epoch (Budapest), ha a jövőben van (30 napon
    belül); különben None. Csak nap („holnap”) → 9:00. LLM nélkül."""
    s = str(szoveg or "")
    mo = _ORA_MINTA.search(s)
    mn = _NAP_MINTA.search(s)
    if not mo and not (mn and mn.group(1).lower() not in ("ma",)):
        return None
    most = _most() if most is None else most
    b = datetime.fromtimestamp(most, tz=BP)
    if mo:
        ora = int(mo.group("o1") if mo.group("o1") is not None else mo.group("o2"))
        perc = int(mo.group("p1") or mo.group("p2") or 0)
    else:
        ora, perc = 9, 0
    nap = b.date()
    if mn:
        w = mn.group(1).lower()
        if w.startswith("holnapu"):
            nap = nap + timedelta(days=2)
        elif w.startswith("holnap"):
            nap = nap + timedelta(days=1)
        elif w != "ma":
            cel_nap = next((v for k, v in _NAPOK.items() if w.startswith(k)), None)
            if cel_nap is not None:
                elore = (cel_nap - b.weekday()) % 7
                nap = nap + timedelta(days=elore)
    t = datetime(nap.year, nap.month, nap.day, ora, perc, tzinfo=BP)
    if t.timestamp() <= most + 60:
        if mn and mn.group(1).lower() not in ("ma",) and not mn.group(1).lower().startswith("holnap"):
            t = t + timedelta(days=7)          # „hétfőn 9-kor” hétfő 10-kor: a jövő heti
        elif not mn:
            t = t + timedelta(days=1)          # „14:00 után” 15-kor: holnap
    if not (most + 60 < t.timestamp() <= most + 30 * 86400):
        return None
    return t.timestamp()


def igeret(szoveg: str, most: float | None = None) -> float | None:
    """A válasz egy KÉSŐBBI lépést ígér-e („Rendben, holnap 14:00 után megnézem.”) → az időpont, vagy None. Egy mondaton
    belül kell az időpont és az első személyű jövő idejű ige."""
    for m in re.split(r"(?<=[.!?])\s+|\n+", str(szoveg or "")):
        if _IGERET.search(m):
            t = ido_kifejezes(m, most)
            if t is not None:
                return t
    return None


def _varakozas(t: float, most: float) -> dict:
    return {"fajta": "idopont", "cel": datetime.fromtimestamp(t, tz=BP).strftime("%Y-%m-%d %H:%M"), "ido": t,
            "meddig": t + 86400, "perc": max(ff.VARJ_PERC_MIN, min(ff.VARJ_PERC_MAX, int((t - most) // 60) or 1)),
            "kovetkezo": t, "kezdet": most}


async def varakozo_atadas(valasz: str, kor: dict | None) -> int | None:
    """A Kommandant-kör végén: ha a válasz (vagy a Kommandant kérése) egy később teljesíthető lépést ígér, és a körből még
    nem nyílt ügy, VÁRAKOZÓ ügy nyílik — az időpontban a Coordinator maga hajtja végre a kérést (`fuggo`). → az ügy
    azonosítója, vagy None. Sosem dob."""
    try:
        if not ugy_lesz(kor) or kor.get("ugy"):
            return None
        import bizalom
        kerdes = bizalom.sajat_szavak(kor.get("text") or "")
        most = _most()
        t = igeret(valasz, most)
        if t is None:
            return None
        t = ido_kifejezes(kerdes, most) or t
        f = await ugy_nyit(kor)
        if f is None:
            return None

        def fv(x):
            if x.resztvevok or x.varakozas:
                return None           # a kör már átadott valamit: arra vár az ügy, nem az időpontra
            x.varakozas = _varakozas(t, most)
            x.ugy = {**x.ugy, "fuggo": {"kovetkezo": "vegrehajt",
                                        "utasitas": "Elérkezett az időpont: hajtsd végre a Kommandant kérését."}}
            x.esemeny(f"vár: {ff.varakozas_szoveg(x.varakozas)}", "varj", most=most)
            return x
        await asyncio.to_thread(ff.fokonyv().modosit, f.id, fv)
        ff._frissult()
        return f.id
    except Exception as e:  # noqa: BLE001
        logger.warning("coordinator: a várakozó ügy nem nyílt: %s", e)
        return None


# ══ 4. A TERV (nyitáskor, egyszer) ═══════════════════════════════════════════════════════════════════════════════

class Terv(BaseModel):
    cim: str = Field(description="rövid cím (legfeljebb 60 jel), a Kommandant szavaival")
    feltetel: str = Field(description="mikor teljesül a kérés — a Kommandant szemével, nem a belső útvonaléval")
    lepesek: list[str] = Field(default_factory=list, description="az egész út, sorrendben (legfeljebb 6, rövid)")
    most_indithato: list[str] = Field(default_factory=list, description=(
        "ami MÉG NINCS átadva, és most, párhuzamosan elindítható (olvasás, előkészítés, belső munka) — különben üres"))
    varj_ig: str = Field(default="", description="ha a kérés csak később teljesíthető: ISO-időpont (Budapest), "
                                                 "különben üres")
    kommandant_lepes: str = Field(default="", description="ha az úton van olyan lépés, amit CSAK a Kommandant tehet "
                                                          "meg (aláírás, személyes jelenlét, hívás a saját nevében)")


TERV_RENDSZER = """Te a Coordinator vagy, a Kommandant (dr. Csizmadia Tamás) ügygazdája a Claus-Bridge rendszerben. Egy \
ügy most nyílt: a Kommandant kérését egy ügynök átadta egy résztvevőnek (Faber: kódot ír és élesít, a Kommandant [Mehet]-je \
után; ai_task: AI-ügynökök kutatnak; feladat-ügynök; feladat). Készíts RÖVID tervet: mi kell ahhoz, hogy a Kommandant \
kérése TÉNYLEG teljesüljön (nem elég, hogy valaki dolgozik rajta), milyen sorrendben, mi mire vár. Ha egy képesség \
megépítése után még egy lépést meg kell tenni (átírni, elküldeni, megnézni), az külön lépés. Ami most, egyszerre \
elindítható és még nincs átadva, az a most_indithato-ba kerül (különben üres). Kifelé ható lépést (levél, üzenet, \
fizetés, publikálás) a Kommandant igenje nélkül nem tervezel. Magyarul, tömören."""


def _ugy_szoveg(f, *, reszletes: bool = True) -> str:
    sorok = [f"A KOMMANDANT KÉRÉSE (szó szerint): «{f.cel}»", f"Csatorna: {f.forras.get('csatorna')}; "
             f"kinek mondta: {f.forras.get('szerep')}; most: {datetime.fromtimestamp(_most(), tz=BP):%Y-%m-%d %H:%M}"]
    if f.feltetel:
        sorok.append(f"Teljesülési feltétel: {f.feltetel}")
    if f.terv:
        sorok.append("Terv: " + "; ".join(f"{i}. {t.get('szoveg')}{' (kész)' if t.get('kesz') else ''}"
                                          for i, t in enumerate(f.terv, 1)))
    for p in f.resztvevok:
        sorok.append(f"Résztvevő {p.get('n')}: {p.get('nev')} — "
                     f"{kezbesites_nev(p) or ALLAPOT_NEV.get(p.get('allapot'), p.get('allapot'))}"
                     + (f"; átadva: «{_rovid(p.get('szoveg'), 300)}»" if p.get("szoveg") else "")
                     + (f"\n  EREDMÉNYE: {_rovid(p.get('eredmeny'), 1500 if reszletes else 300)}" if p.get("eredmeny")
                        else ""))
    kommandant = [x for x in f.elozmeny if x.get("ki") == "kommandant"]
    if kommandant:
        sorok.append("A Kommandant azóta: " + " | ".join(f"«{_rovid(x.get('szoveg'), 300)}»" for x in kommandant[-4:]))
    if reszletes and f.lepesek:
        sorok.append("Történet: " + " · ".join(_rovid(x.get("mi"), 120) for x in f.lepesek[-8:]))
    if f.ugy.get("probak"):
        sorok.append(f"Saját próbák eddig: {f.ugy['probak']} (legfeljebb {PROBA_MAX})")
    return "\n".join(sorok)


async def _llm(rendszer: str, szoveg: str, sema, *, mi: str, max_tokens: int):
    """A strukturált hívás a szint-tábla „coordinator” szintjén (Sonnet), csak Anthropic. → (obj, hiba)."""
    hivo = _DEPS.get("llm")
    if hivo is None:
        if not llm_kapu.elerheto():
            return None, {"code": "nincs_kulcs"}
        hivo = llm_kapu.strukturalt
    try:
        return await hivo(rendszer, szoveg + "\n\n" + llm_kapu.SZEMELYES_JEL, sema, szint=_szint(),
                          max_tokens=max_tokens, purpose=cel(mi))
    except Exception as e:  # noqa: BLE001
        return None, {"code": type(e).__name__, "message": str(e)[:300]}


def _ido_iso(s: str, most: float) -> float | None:
    try:
        t = datetime.fromisoformat(str(s).strip())
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=BP)
    ts = t.timestamp()
    return ts if most + 60 < ts <= most + 30 * 86400 else None


async def _terv_es_ellenoriz(fid: int) -> None:
    """Nyitáskor egyszer: a terv (Sonnet), aztán az első ellenőrzés. Modell nélkül a résztvevőkből kódból. Sosem dob."""
    try:
        await asyncio.sleep(0)           # a nyitó kör a résztvevőt még ugyanebben a lépésben hozzáadja
        f = await asyncio.to_thread(ff.fokonyv().olvas, fid)
        if f is None or f.tipus != "ugy" or f.terv:
            return
        obj, hiba = await _llm(TERV_RENDSZER, _ugy_szoveg(f, reszletes=False), Terv, mi="terv", max_tokens=900)
        most = _most()

        def fv(x):
            if x.terv:
                return None
            if obj is not None:
                x.cim = _rovid(obj.cim, ff.CIM_MAX) or x.cim
                x.feltetel = _rovid(obj.feltetel, ff.FELTETEL_MAX) or x.feltetel
                x.terv = [{"szoveg": _rovid(s, 200), "kesz": False} for s in (obj.lepesek or [])[:TERV_MAX] if s]
                t = _ido_iso(obj.varj_ig, most) if obj.varj_ig else None
                if t and not x.varakozas and not x.resztvevok:
                    x.varakozas = _varakozas(t, most)
                    x.ugy = {**x.ugy, "fuggo": {"kovetkezo": "vegrehajt",
                                                "utasitas": "Elérkezett az időpont: hajtsd végre a Kommandant kérését."}}
                if obj.most_indithato and not x.varakozas:
                    x.ugy = {**x.ugy, "fuggo": {"kovetkezo": "vegrehajt", "parhuzamos": True, "utasitas": (
                        "Indítsd el MOST, egyszerre, ezeket a még át nem adott lépéseket (belső munkát engedély nélkül "
                        "kiadhatsz): " + "; ".join(_rovid(s, 200) for s in obj.most_indithato[:4]))}}
                if obj.kommandant_lepes:
                    x.ugy = {**x.ugy, "kommandant_lepes": _rovid(obj.kommandant_lepes, 600)}
                x.esemeny("terv: " + " → ".join(_rovid(t["szoveg"], 60) for t in x.terv), "terv", most=most)
            else:
                x.terv = [{"szoveg": f"{p.get('nev')}: {_rovid(p.get('szoveg') or 'a kérés', 120)}", "kesz": False}
                          for p in x.resztvevok] + [{"szoveg": "összevetés a kéréssel, jelentés", "kesz": False}]
                x.esemeny(f"terv kódból (modell nélkül: {(hiba or {}).get('code')})", "terv", most=most)
            return x
        await asyncio.to_thread(ff.fokonyv().modosit, fid, fv)
        await ellenoriz(fid)
    except Exception as e:  # noqa: BLE001
        logger.warning("coordinator: a terv nem készült (%s): %s", ff.jel(fid), e)


# ══ 5. KÖVETÉS: a résztvevők kódból ════════════════════════════════════════════════════════════════════════════

_FABER_SZAM = re.compile(r"Faber #(\d+)|\(#(\d+)\)")
_IDEZETT = re.compile(r"„([^”]{8,})")
_NINCS_MUHELY = re.compile(r"nincs műhelyem|nincs muhelyem", re.IGNORECASE)


def _norm(s) -> str:
    return " ".join(str(s or "").split()).lower()


def _faber_sorok(get_db, tol: int) -> list[dict]:
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, timestamp, subject, message FROM messages WHERE sender = 'faber' AND recipient = 'kommandant' "
            "AND id > ? AND subject IN ('faber:uzenet', 'faber:esemeny', 'faber:kapu') ORDER BY id LIMIT 500",
            (int(tol),)).fetchall()]
    finally:
        conn.close()


def _foglalt_kerelmek() -> set[int]:
    ki = set()
    for f in _nyitott_ugyek():
        for p in f.resztvevok:
            k = (p.get("ref") or {}).get("kerelem")
            if p.get("fajta") == "faber" and k:
                ki.add(int(k))
    return ki


def _frissit_faber(p: dict, get_db, foglalt: set[int]) -> None:
    ref = p.setdefault("ref", {})
    tol = int(p.get("latott") or ref.get("relay") or 0)
    sorok = _faber_sorok(get_db, tol)
    kezb = _faber_kezbesites(p, get_db)
    _atvetel_hatarido(p)
    if not sorok:
        if not ref.get("kerelem") and _most() - float(p.get("ido") or _most()) > FABER_FELVETEL_S:
            if p.get("kezbesites") == "elkuldve" and _gep_mert():
                # 12-04 (Faber #26): MÉRTEN sorban áll (a gépi Faber azóta nem kérdezett) — ez nem „nem sikerült”: amint
                # kérdez, felveszi. Az újraküldés kettőzné (a régi relé is sorban marad); a jelzés a határidőnél ment.
                return
            # 12-03 (Faber #23): nem találgatunk („a gépe valószínűleg ki van kapcsolva”) — a mért kézbesítés szól
            p["allapot"] = HIBA
            p["eredmeny"] = (f"a Faber {FABER_FELVETEL_S // 3600} óra alatt sem vette fel a kívánságot. "
                             + (kezb or "A kézbesítésről nincs mért adat."))
            p["vege"] = _most()
        return
    if not ref.get("kerelem"):
        jelolt = None
        szoveg = _norm(p.get("szoveg"))[:120]
        for r in sorok:
            msg = str(r.get("message") or "")
            kid = None
            if r["subject"] == "faber:uzenet":
                m = _FABER_SZAM.search(msg)
                kid = int(m.group(1) or m.group(2)) if m else None
                idez = _IDEZETT.search(msg)
                if kid and szoveg and idez and _norm(idez.group(1))[:60] and szoveg.startswith(_norm(idez.group(1))[:60]):
                    jelolt = kid                  # a „megkaptam … „<a kívánság eleje>”” — szöveg szerint
                    break
                if idez and szoveg:
                    continue                      # más kívánságát idézi: nem a miénk (sorrend szerint sem)
                if kid is None and _NINCS_MUHELY.search(msg):
                    p["allapot"], p["eredmeny"] = HIBA, _rovid(msg, EREDMENY_KAR)
                    p["latott"] = r["id"]
                    return
            elif r["subject"] == "faber:kapu":
                d = _json(msg)
                if szoveg and _norm(d.get("kivansag"))[:120].startswith(szoveg[:80]):
                    jelolt = int(d.get("id") or 0) or None
                    if jelolt:
                        break
                continue
            if kid and jelolt is None and kid not in foglalt:
                jelolt = kid                      # sorrend szerint: a relay után az első, még senkié
        if not jelolt:
            return
        ref["kerelem"] = int(jelolt)
        foglalt.add(int(jelolt))
        p.pop("kezbesites", None)         # kérelem lett belőle: innen a kérelem állapota beszél
    kid = int(ref["kerelem"])
    allapot, jelentes, uzenet, vege = None, "", "", None
    for r in sorok:
        msg = str(r.get("message") or "")
        if r["subject"] == "faber:esemeny":
            d = _json(msg)
            if str(d.get("id")) == str(kid) and d.get("allapot"):
                allapot, vege = str(d["allapot"]), r.get("timestamp")
                if d.get("szoveg"):
                    uzenet = str(d["szoveg"])
        elif r["subject"] == "faber:kapu":
            d = _json(msg)
            if str(d.get("id")) == str(kid):
                jelentes = str(d.get("jelentes") or "")
        elif msg.startswith(f"🔧 Faber #{kid}:") or f"(#{kid})" in msg:
            uzenet = msg
    p["latott"] = max(int(r["id"]) for r in sorok)
    if allapot:
        p["faber_allapot"] = allapot
        p["allapot"] = FABER_ALLAPOT.get(allapot, FUT)
        if p["allapot"] in VEGALLAPOT:
            p["vege"] = _most()
    if jelentes or uzenet:
        p["eredmeny"] = _rovid(" ".join(x for x in (jelentes and f"Jelentés: {jelentes}", uzenet) if x), EREDMENY_KAR)


def _faber_kezbesites(p: dict, get_db) -> str | None:
    """A Faber-résztvevő reléjének MÉRT állapota (`faber_kezbesites`), amíg kérelem nem lett belőle: a `kezbesites`
    mezőbe (elkuldve | atveve | feldolgozva) és a mondata, a gépi Faber utolsó lekérdezésével. Kérelemmel vagy relé
    nélkül None. Sosem dob."""
    ref = p.get("ref") or {}
    if ref.get("kerelem"):
        p.pop("kezbesites", None)         # a Faber kérelmet nyitott: onnan a kérelem állapota beszél
        return None
    if not ref.get("relay"):
        return None
    try:
        import faber_kezbesites as fk
        d = fk.relay_allapot(get_db, int(ref["relay"]))
        if d.get("allapot"):
            p["kezbesites"] = d["allapot"]
        a = fk.allapot(get_db, n=0, most=datetime.fromtimestamp(_most(), tz=timezone.utc))
        return f"{d['mondat']} {a['mondatok'][0]}"
    except Exception as e:  # noqa: BLE001
        logger.warning("coordinator: a Faber-relé kézbesítése nem mérhető: %s", e)
        return None


# ── 12-04 (Faber #26): az átvételi határidő ─────────────────────────────────────────────────────────────────────
# MIÉRT: a Kommandant (12-02, Bridge #3467): „Valamiért nem jut el az üzenet a Fabernek?” — a késést ő vette észre, nem a
# rendszer. A 6 órás határ (`FABER_FELVETEL_S`) túl késő, és a mérten sorban álló kérést „nem sikerült”-nek mondta, amit
# az összevetés újraküldött (a régi relé is sorban maradt: a Faber visszatérve kétszer dolgozott volna).
# HOGYAN: a követés (5 percenként, kódból) a résztvevő mért kézbesítését nézi; ha a relé a határidő után is `elkuldve`,
# a résztvevő egy `atvetel_jelzes`-t kap (egyszer), az ellenőrzés kiküldi a Kommandantnak, ahol kérdezte. Csendes órában
# vár: a végük után megy, ha a relé még mindig sorban áll. Ha a Bridge még egy lekérdezést sem jegyzett, a jelzés ezt
# mondja ki („nincs mért adat”), nem állít átvételt vagy kiesést.
# MIT AD: a Kommandant a mért tényt kapja (mióta áll sorban, a gépi és a felhős Faber életjele, hol él most), és azt,
# hogy a kérés sorban marad, újraküldés nincs.

def faber_atvetel_s() -> int | None:
    """Az átvételi határidő másodpercben a `COORDINATOR_FABER_ATVETEL_PERC` szerint (alap 15 perc); 0 / ki: None."""
    v = (os.environ.get("COORDINATOR_FABER_ATVETEL_PERC") or "").strip().lower()
    if v in KI_ERTEKEK:
        return None
    try:
        perc = float(v.replace(",", ".")) if v else float(FABER_ATVETEL_PERC_ALAP)
    except ValueError:
        perc = float(FABER_ATVETEL_PERC_ALAP)
    return int(perc * 60) if perc > 0 else None


def _gep_mert() -> bool:
    """Jegyzett-e a Bridge már a gépi Faber lekérdezését (van-e mért alapja annak, hogy a relé „sorban áll”)."""
    try:
        import faber_kezbesites as fk
        return fk.gep_posta() is not None
    except Exception:  # noqa: BLE001
        return False


def _atvetel_hatarido(p: dict) -> None:
    """A határidő után is csak sorban álló relé: a résztvevő egyszer `atvetel_jelzes`-t kap (`kuldendo`), az ellenőrzés
    küldi ki. Kérelemmel, átvett vagy megválaszolt relével, csendes órában nem. Sosem dob."""
    try:
        hatar = faber_atvetel_s()
        if hatar is None or p.get("atvetel_jelzes") or (p.get("ref") or {}).get("kerelem"):
            return
        if p.get("kezbesites") != "elkuldve" or not (p.get("ref") or {}).get("relay"):
            return
        most = _most()
        eltelt = most - float(p.get("ido") or most)
        if eltelt < hatar or _csendes(most):
            return
        p["atvetel_jelzes"] = {"ido": most, "kuldendo": True, "perc": int(eltelt // 60), "hatar_perc": hatar // 60}
    except Exception as e:  # noqa: BLE001 — a jelzés kiegészítő réteg: a követést nem viheti el
        logger.warning("coordinator: az átvételi határidő nem mérhető: %s", e)


def atvetel_jelzes_szoveg(p: dict, get_db) -> str:
    """A Kommandantnak szóló jelzés: a mért késés, a Faber életjelei, és hogy a kérés sorban marad. Sosem dob."""
    j = p.get("atvetel_jelzes") or {}
    rid = (p.get("ref") or {}).get("relay")
    s = [f"A Fabernek szóló kérés {j.get('perc')} perce sorban áll: nincs mért átvétel és nincs válasz (relé #{rid}; "
         f"a határidő {j.get('hatar_perc')} perc)."]
    try:
        import faber_kezbesites as fk
        a = fk.allapot(get_db, n=0, most=datetime.fromtimestamp(_most(), tz=timezone.utc))
        s += [m for m in a.get("mondatok") or [] if m.startswith(("A gépi Faber", "A felhős Faber", "Most "))]
    except Exception as e:  # noqa: BLE001
        s.append(f"A Faber állapotáról most nincs mért adat ({type(e).__name__}).")
    s.append("A kérés sorban marad: amint a Faber kérdez, felveszi. Újra nem küldöm, mert kettőzné. Az ügyet tovább "
             "figyelem, és a végén egy jelentésben szólok.")
    return " ".join(s)


async def _atvetel_jelzesek(fid: int, kuldeni: list[dict]) -> None:
    """A határidőn túl sorban álló relék jelzése a Kommandantnak (ahol kérdezte; a kabinból indított csak a kabinba).
    A `kuldendo` jelet a hívó már levette (egyszer megy). Sosem dob."""
    get_db = _get_db()
    for p in kuldeni:
        try:
            szoveg = atvetel_jelzes_szoveg(p, get_db)
            f = await asyncio.to_thread(ff.fokonyv().olvas, fid)
            if f is not None:
                await ff._szol(f, "jelzes", szoveg)
                logger.info("coordinator: %s — a Faber %s perce nem vette át a #%s relét, jelezve", ff.jel(fid),
                            (p.get("atvetel_jelzes") or {}).get("perc"), (p.get("ref") or {}).get("relay"))
        except Exception as e:  # noqa: BLE001
            logger.warning("coordinator: az átvételi jelzés nem ment ki (%s): %s", ff.jel(fid), e)


def _frissit_ai_task(p: dict, get_db) -> None:
    tid = int((p.get("ref") or {}).get("task_id") or 0)
    conn = get_db()
    try:
        t = conn.execute("SELECT status FROM ai_tasks WHERE id = ?", (tid,)).fetchone()
        # H2 (alugynok.py): az újraindulás szakította, automatikusan folytatódó feladat még nem bukott
        if t is None or t["status"] not in ("completed", "failed") or alugynok.varakozik(f"ai_task:{tid}"):
            return
        sorok = conn.execute("SELECT agent, content FROM ai_task_results WHERE task_id = ? ORDER BY id", (tid,)).fetchall()
    finally:
        conn.close()
    szint = [r for r in sorok if str(r["agent"]) in ("szintézis", "szintezis")]
    tartalom = (szint[-1]["content"] if szint else
                "\n\n".join(f"[{r['agent']}] {_rovid(r['content'], 900)}" for r in sorok)) or ""
    p["allapot"] = KESZ if t["status"] == "completed" and tartalom.strip() else HIBA
    p["eredmeny"] = _rovid(tartalom or f"az ai_task #{tid} hibával állt meg", EREDMENY_KAR)
    p["vege"] = _most()


def _frissit_feladat(p: dict) -> None:
    f = ff.fokonyv().olvas(int((p.get("ref") or {}).get("fid") or 0))
    if f is None:
        p["allapot"], p["eredmeny"] = HIBA, "a feladat eltűnt a főkönyvből"
        return
    p["allapot"] = {"kesz": KESZ, "leallitva": ELVETVE, "rad_var": DONTES}.get(f.allapot, FUT)
    if f.allapot in ("kesz", "leallitva"):
        p["eredmeny"] = _rovid(" ".join(x for x in (f.osszegzes, f.eredmeny) if x), EREDMENY_KAR)
        p["vege"] = _most()


def _frissit_ugynok(p: dict) -> None:
    rid = str((p.get("ref") or {}).get("rid"))
    tol = float(p.get("ido") or 0) - 5
    for f in ff.fokonyv().lista(limit=100):
        if f.tipus == "ugynok_futas" and str(f.forras.get("rid")) == rid and float(f.letrehozva or 0) >= tol:
            if f.allapot in ("kesz", "leallitva"):
                p["allapot"] = KESZ if f.allapot == "kesz" and not str(f.osszegzes).startswith("⚠") else HIBA
                p["eredmeny"] = _rovid(f.eredmeny or f.osszegzes, EREDMENY_KAR)
                p["vege"] = _most()
            return


def _frissit(f) -> tuple[list, list[str]]:
    """A résztvevők állapota a forrásaikból (modell nélkül). → (új lista, a változások szövege)."""
    r = copy.deepcopy(f.resztvevok)
    get_db = _get_db()
    valt = []
    foglalt = None
    for p in r:
        if p.get("allapot") in VEGALLAPOT or p.get("fajta") == "coordinator":
            continue
        # 12-04 (Faber #26): a mért kézbesítés váltása (sorban → átvette) is az ügy történetébe kerül
        regi = (p.get("allapot"), (p.get("ref") or {}).get("kerelem"), p.get("faber_allapot"), p.get("kezbesites"))
        try:
            if p["fajta"] == "faber" and get_db:
                if foglalt is None:
                    foglalt = _foglalt_kerelmek()
                _frissit_faber(p, get_db, foglalt)
            elif p["fajta"] == "ai_task" and get_db:
                _frissit_ai_task(p, get_db)
            elif p["fajta"] == "feladat":
                _frissit_feladat(p)
            elif p["fajta"] == "ugynok":
                _frissit_ugynok(p)
        except Exception as e:  # noqa: BLE001 — egy forrás hibája nem viheti el a többit
            logger.warning("coordinator: a(z) %s résztvevő nem frissíthető: %s", p.get("fajta"), e)
            continue
        p["allapot_nev"] = allapot_nev(p)
        p["eredmeny_rovid"] = _rovid(p.get("eredmeny"), 200)
        if (p.get("allapot"), (p.get("ref") or {}).get("kerelem"), p.get("faber_allapot"), p.get("kezbesites")) != regi:
            kid = (p.get("ref") or {}).get("kerelem")
            valt.append(f"{p.get('nev')}{f' #{kid}' if kid and p['fajta'] == 'faber' else ''}: "
                        f"{FABER_ALLAPOT_NEV.get(str(p.get('faber_allapot') or '')) or p.get('faber_allapot') or p['allapot_nev']}")
    return r, valt


# ══ 6. AZ ÖSSZEVETÉS ÉS A DÖNTÉS ═══════════════════════════════════════════════════════════════════════════════

class Osszevetes(BaseModel):
    teljesult: bool = Field(description="a Kommandant kérése TÉNYLEG teljesült-e")
    kovetkezo: Literal["lezar", "vegrehajt", "ujra_faber", "kommandant", "var"]
    jelentes: str = Field(default="", description="lezar-nál: „Kész: …”, rövid kijelentő mondatok, a lényeg elöl, az "
                                                  "EREDMÉNYRŐL — belső útvonal nélkül")
    utasitas: str = Field(default="", description="vegrehajt / ujra_faber: mit tegyen most a végrehajtó (önállóan)")
    kommandant_lepes: str = Field(default="", description="kommandant: mit, hol, milyen számon, milyen sorrendben")
    varj_ig: str = Field(default="", description="var: ISO-időpont (Budapest)")
    indok: str = Field(default="", description="egy mondat: miért ez a döntés (a nyomba)")


OSSZEVETES_RENDSZER = """Te a Coordinator vagy, a Kommandant (dr. Csizmadia Tamás) ügygazdája a Claus-Bridge rendszerben. \
Egy ÜGYET viszel: a Kommandant kérését átadták egy vagy több résztvevőnek, és van, aki végzett. Vesd össze az eredményt \
a Kommandant EREDETI kérésével (szó szerint fent), és dönts. A Kommandant elve: „engem nem érdekel hogyan, de legyen \
végrehajtva.”
- teljesult=true CSAK, ha a kérés tényleg teljesült. Az nem elég, hogy valaki dolgozott rajta, vagy továbbadta. Egy \
képesség megépítése („élesítve”) nem azonos a kért lépés megtételével: ha a kérés egy lépés volt (írd át, nézd meg, \
készítsd el), és az még nincs megtéve, akkor kovetkezo=vegrehajt, és az utasitas mondja meg, mit tegyen most a végrehajtó.
- kovetkezo: lezar (teljesült — a jelentés megy) | vegrehajt (a Coordinator maga megteszi a hiányzó lépést az \
eszközeivel; belső munkát engedély nélkül kiadhat) | ujra_faber (a Faber újra próbálja: az utasitas a javított kívánság, \
az okkal) | kommandant (CSAK olyan lépés maradt, amit csak a Kommandant tehet meg: személyes jelenlét, aláírás, \
telefonhívás a saját nevében) | var (később folytatható: varj_ig).
- Ha a Kommandant elvetette (Mégse), az ügy lezárul: kovetkezo=lezar, teljesult=false, jelentes üres.
- jelentes (lezar, teljesult): EGY rövid üzenet: „Kész: …”, rövid kijelentő mondatok, a lényeg elöl, az EREDMÉNYRŐL. \
Belső útvonal NEM kerül bele: ki kinek adta át, melyik ügynök (Faber, Leutnant, Feldwebel, Kimi…), kérelemszám, \
alügynök, továbbítás. A Kommandant saját azonosítója (pl. a #13-as feladata) maradhat.
- kommandant_lepes: minden előkészítve — mit, hol, milyen számon, milyen sorrendben.
- Kifelé ható lépést (levél, üzenet, fizetés, publikálás) nem indítasz és nem utasítasz: az a Kommandant igenjével megy.
- Magyarul."""

#: a zárójelentés belső útvonal nélkül: ezek a szavak a Kommandantot nem érdeklik (a nyomba és a kabin ügy-nézetébe valók)
_UTVONAL = re.compile(r"\b(faber|leutnant|feldwebel|coordinator|koordinátor|kimi|deepseek|glm\S*|ai_task|"
                      r"al-?ügynök\w*|kérelm\w*|kérelem|továbbít\w*|átadt\w*|átadom|átadta|átadtam|delegál\w*|relay|"
                      r"résztvevő\w*|háttérkör\w*|végrehajtó kör\w*)\b", re.IGNORECASE)


def utvonal_nelkul(szoveg: str) -> str:
    """A jelentés mondatai közül kimarad, amelyik belső útvonalról szól (ügynöknév, átadás, kérelemszám). Ha a „Kész:”
    mondat maga is ilyen volt, a „Kész:” elöl marad. LLM nélkül."""
    s = str(szoveg or "").strip()
    if not s:
        return ""
    elo = ""
    m = re.match(r"^\s*(Kész|Lezárva|Nem sikerült)\s*:\s*", s)
    if m:
        elo, s = m.group(1) + ": ", s[m.end():]
    mondatok = [x for x in re.split(r"(?<=[.!?])\s+|\n+", s) if x.strip()]
    tiszta = [x for x in mondatok if not _UTVONAL.search(x)]
    ki = " ".join(tiszta).strip()
    return (elo + ki).strip() if ki else ""


def _osszevet_kod(f) -> Osszevetes:
    """Modell nélkül: mind kész → lezár; elvetve → csendes lezárás; hiba → egy újrapróba, aztán a Kommandant elé."""
    r = f.resztvevok
    if r and all(p.get("allapot") == ELVETVE for p in r):
        return Osszevetes(teljesult=False, kovetkezo="lezar", indok="a Kommandant elvetette")
    hibas = [p for p in r if p.get("allapot") == HIBA]
    if hibas:
        p = hibas[-1]
        if int(f.ugy.get("probak") or 0) < PROBA_MAX and p.get("fajta") == "faber":
            return Osszevetes(teljesult=False, kovetkezo="ujra_faber", indok="a Faber nem tudta",
                              utasitas=f"{p.get('szoveg') or f.cel}\n\nAz előző próba nem sikerült: "
                                       f"{_rovid(p.get('eredmeny'), 600)}")
        return Osszevetes(teljesult=False, kovetkezo="kommandant", indok="elfogytak a próbák",
                          kommandant_lepes=f"Nem sikerült: {_rovid(utvonal_nelkul(p.get('eredmeny')) or f.cim, 400)}")
    utolso = next((p for p in reversed(r) if p.get("eredmeny")), None)
    lenyeg = utvonal_nelkul(_rovid((utolso or {}).get("eredmeny"), 300)) if utolso else ""
    return Osszevetes(teljesult=True, kovetkezo="lezar", indok="minden résztvevő kész (modell nélkül)",
                      jelentes=f"Kész: {f.cim}." + (f" {lenyeg}" if lenyeg else ""))


async def _osszevet(f) -> Osszevetes:
    obj, hiba = await _llm(OSSZEVETES_RENDSZER, _ugy_szoveg(f), Osszevetes, mi="osszevetes", max_tokens=1200)
    if obj is None:
        logger.info("coordinator: %s összevetése modell nélkül (%s)", ff.jel(f.id), (hiba or {}).get("code"))
        return _osszevet_kod(f)
    return obj


# ══ 7. A LÉPÉS ══════════════════════════════════════════════════════════════════════════════════════════════════

async def lepes(fid: int) -> None:
    """A főkönyv futtatója (`_futtato`) hívja, ha az ügy esedékes (a következő ellenőrzés ideje, a várakozás vége)."""
    await ellenoriz(fid)


async def ellenoriz(fid: int) -> None:
    """Egy ügy egy ellenőrzése. Egy ügyön egyszerre egy fut; a közben jött jelzés után még egyszer. Sosem dob."""
    if not bekapcsolva():
        return
    fid = int(fid)
    if fid in _FUT:
        _UJRA.add(fid)
        return
    _FUT.add(fid)
    try:
        for _ in range(6):
            _UJRA.discard(fid)
            try:
                await _ellenoriz_egyszer(fid)
            except Exception as e:  # noqa: BLE001
                logger.error("coordinator: %s ellenőrzése hibával: %s", ff.jel(fid), e, exc_info=True)
                break
            if fid not in _UJRA:
                break
    finally:
        _FUT.discard(fid)


def _modosit(fid: int, fv):
    return ff.fokonyv().modosit(fid, fv)


async def _ellenoriz_egyszer(fid: int) -> None:
    tar = ff.fokonyv()
    f = await asyncio.to_thread(tar.olvas, fid)
    if f is None or f.tipus != "ugy" or f.allapot not in ff.NYITOTT:
        return
    most = _most()
    if f.ugy.get("kuldendo"):
        await _kuldendo(f)
        return
    uj_r, valt = await asyncio.to_thread(_frissit, f)
    bejott = list(f.bejovo)
    jelzendo: list[dict] = []

    def fv(x):
        # összefésülés sorszám szerint: a frissítés közben hozzáadott résztvevő megmarad (nincs elveszett írás)
        frissek = {p.get("n"): p for p in uj_r}
        x.resztvevok = [frissek.get(p.get("n"), p) for p in x.resztvevok]
        for v in valt:
            x.esemeny(v, "resztvevo", most=most)
        jelzendo.clear()
        for p in x.resztvevok:                 # 12-04 (Faber #26): az átvételi jelzés egyszer megy (a jel itt lekerül)
            j = p.get("atvetel_jelzes")
            if j and j.get("kuldendo"):
                p["atvetel_jelzes"] = {**j, "kuldendo": False}
                jelzendo.append(copy.deepcopy(p))
                x.esemeny(f"{p.get('nev')}: {j.get('perc')} perce nincs mért átvétel és válasz — jelezve a "
                          f"Kommandantnak", "resztvevo", most=most)
        x.bejovo = []
        x.ebresztes = most + KOVETES_S
        return x
    f = await asyncio.to_thread(_modosit, fid, fv)
    if jelzendo:
        await _atvetel_jelzesek(fid, jelzendo)
    if f is None or f.allapot != "dolgozik" or f.varakozas:
        return
    if float(f.ugy.get("deploy_ig") or 0) > most:
        await asyncio.to_thread(_modosit, fid, lambda x: _ebreszt(x, float(f.ugy["deploy_ig"])))
        return
    nyitott = [p for p in f.resztvevok if p.get("allapot") not in VEGALLAPOT]
    fuggo = f.ugy.get("fuggo")
    if fuggo and (not nyitott or fuggo.get("parhuzamos")):
        def le(x):
            x.ugy = {k: v for k, v in x.ugy.items() if k not in ("fuggo", "deploy_ig")}
            return x
        await asyncio.to_thread(_modosit, fid, le)
        if fuggo.get("kovetkezo") == "ujra_faber":
            await _ujra_faber(f, fuggo.get("utasitas") or f.cel)
        else:
            await _vegrehajt(f, fuggo.get("utasitas") or "Hajtsd végre a Kommandant kérését.")
        return
    if nyitott:
        return
    if not f.resztvevok:
        if bejott:          # az időpont elérkezett, de nincs függő lépés: a kérés maga
            await _vegrehajt(f, "Hajtsd végre a Kommandant kérését.")
        return
    if all(p.get("ertekelve") for p in f.resztvevok):
        return
    d = await _osszevet(f)
    await _dont(f, d, {p.get("n") for p in f.resztvevok})


def _ebreszt(x, t: float):
    x.ebresztes = t
    return x


async def _dont(f, d: Osszevetes, ertekelt: set | None = None) -> None:
    most = _most()
    fid = f.id

    def jelol(x):
        for p in x.resztvevok:
            if ertekelt is None or p.get("n") in ertekelt:
                p["ertekelve"] = True
        x.esemeny(f"összevetés: {d.kovetkezo}" + (f" — {_rovid(d.indok, 160)}" if d.indok else ""), "osszevetes",
                  most=most)
        return x
    f = await asyncio.to_thread(_modosit, fid, jelol)
    probak = int(f.ugy.get("probak") or 0)
    kov = d.kovetkezo
    if kov in ("vegrehajt", "ujra_faber") and probak >= PROBA_MAX:
        kov = "kommandant"
        d = Osszevetes(teljesult=False, kovetkezo="kommandant", kommandant_lepes=(
            f"Nem sikerült végigvinnem: {_rovid(utvonal_nelkul(d.indok) or f.cim, 300)}. Mit tegyek?"))
    if kov == "lezar":
        if d.teljesult:
            # MEGÁLLÁSI KAPU (12-02, Hermes 2. hullám, megallasi_kapu.py): igazolás nélkül a „kész” visszamegy
            vissza, cimke = await asyncio.to_thread(megallasi_kapu.ugy_zaras, f, max_proba=PROBA_MAX)
            if vissza:
                await _vegrehajt(f, vissza)
                return
            await _zar(f, f"{d.jelentes} {cimke}".strip())
        else:
            await asyncio.to_thread(_modosit, fid, lambda x: _lezar(x, "leallitva", "lezárva: elvetetted", most))
        return
    if kov == "var":
        t = _ido_iso(d.varj_ig, most) or (most + 3600)

        def v(x):
            x.varakozas = _varakozas(t, most)
            x.ugy = {**x.ugy, "fuggo": {"kovetkezo": "vegrehajt", "utasitas": d.utasitas
                                        or "Elérkezett az időpont: hajtsd végre a Kommandant kérését."}}
            x.esemeny(f"vár: {ff.varakozas_szoveg(x.varakozas)}", "varj", most=most)
            return x
        await asyncio.to_thread(_modosit, fid, v)
        ff._frissult()
        return
    if kov == "kommandant":
        await _kommandantra_var(f, d.kommandant_lepes or f.ugy.get("kommandant_lepes") or f"Döntés kell: {f.cim}")
        return
    if kov == "ujra_faber":
        await _ujra_faber(f, d.utasitas or f.cel)
        return
    # vegrehajt: a Bridge-műhely friss élesítése után a deploy (új folyamat) kell az új képességhez
    friss = [p for p in f.resztvevok if p.get("fajta") == "faber" and p.get("faber_allapot") == "elesitve"
             and (p.get("ref") or {}).get("repo") in (None, "", "bridge") and most - float(p.get("vege") or 0) < DEPLOY_VARAS_S]
    if friss:
        ig = float(friss[-1].get("vege") or most) + DEPLOY_VARAS_S

        def dv(x):
            x.ugy = {**x.ugy, "deploy_ig": ig, "fuggo": {"kovetkezo": "vegrehajt", "utasitas": d.utasitas or
                                                         "Hajtsd végre a Kommandant kérését."}}
            x.ebresztes = ig
            x.esemeny("az élesítés után a deploy-ra várok, aztán végrehajtom a kért lépést", "varj", most=most)
            return x
        await asyncio.to_thread(_modosit, fid, dv)
        ff._frissult()
        return
    await _vegrehajt(f, d.utasitas or "Hajtsd végre a Kommandant kérését.")


def _lezar(x, allapot: str, mi: str, most: float):
    x.allapot, x.kerdes, x.varakozas = allapot, None, None
    x.ugy = {k: v for k, v in x.ugy.items() if k not in ("fuggo", "deploy_ig", "kuldendo")}
    x.ugy["lezarva"] = most
    x.terv = [{**t, "kesz": True} for t in x.terv] if allapot == "kesz" else x.terv
    x.esemeny(mi, "kesz" if allapot == "kesz" else "leallit", most=most)
    return x


def _csendes(most: float) -> float | None:
    """Csendes óra van-e most (a Kommandant beállítása, alap 02:00–06:00) → a vége (epoch), vagy None."""
    try:
        import elokeszites
        orak = elokeszites.csendes_orak()
        t = datetime.fromtimestamp(most, tz=timezone.utc)
        return elokeszites.csendes_vege(t, orak).timestamp() if elokeszites.csendes_most(t, orak) else None
    except Exception as e:  # noqa: BLE001
        logger.debug("coordinator: a csendes órák nem olvashatók: %s", e)
        return None


async def _zar(f, jelentes: str, *, surgos: bool = False) -> None:
    """A zárójelentés: EGY üzenet, ahol a Kommandant kérdezte. Csendes órában (nem sürgős) a vége után."""
    most = _most()
    torzs = utvonal_nelkul(_rovid(jelentes, JELENTES_MAX)) or f"Kész: {f.cim}."
    if not torzs.startswith(("Kész", "Lezárva", "Nem sikerült")):
        torzs = "Kész: " + torzs
    vege = None if surgos else _csendes(most)
    if vege:
        def k(x):
            x.ugy = {**x.ugy, "kuldendo": {"fajta": "kesz", "torzs": torzs}}
            x.ebresztes = vege
            x.esemeny("a zárójelentés a csendes órák után megy", "rendszer", most=most)
            return x
        await asyncio.to_thread(_modosit, f.id, k)
        ff._frissult()
        return
    f2 = await asyncio.to_thread(_modosit, f.id, lambda x: _lezar(_eredmeny(x, torzs), "kesz", "kész — jelentve",
                                                                    most))
    await ff._szol(f2 or f, "kesz", torzs)
    logger.info("coordinator: %s kész, jelentve (%s)", ff.jel(f.id), f.forras.get("csatorna"))


def _eredmeny(x, torzs: str):
    x.eredmeny = torzs
    x.osszegzes = _rovid(torzs, 300)
    return x


async def _kuldendo(f) -> None:
    k = f.ugy.get("kuldendo") or {}
    most = _most()
    vege = _csendes(most)
    if vege:
        await asyncio.to_thread(_modosit, f.id, lambda x: _ebreszt(x, vege))
        return
    if k.get("fajta") == "kerdes":
        def q(x):
            x.ugy = {kk: v for kk, v in x.ugy.items() if kk != "kuldendo"}
            x.allapot = "rad_var"             # a csendes órák után a kérdés kimegy, és az ügy a Kommandantra vár
            return x
        f2 = await asyncio.to_thread(_modosit, f.id, q)
        await ff._szol(f2 or f, "kerdes", k.get("torzs") or "")
        return
    f2 = await asyncio.to_thread(_modosit, f.id, lambda x: _lezar(_eredmeny(x, k.get("torzs") or ""), "kesz",
                                                                   "kész — jelentve (a csendes órák után)", most))
    await ff._szol(f2 or f, "kesz", k.get("torzs") or f"Kész: {f.cim}.")


async def _kommandantra_var(f, lepes_szoveg: str) -> None:
    """Olyan lépés jött, amit csak a Kommandant tehet meg: rád vár, egy előkészített üzenettel."""
    most = _most()
    torzs = f"Ehhez rád van szükség: {_rovid(lepes_szoveg, 900)}\n\n(Ha megvan, válaszolj erre: „kész”, és viszem tovább.)"

    def fv(x):
        x.allapot = "rad_var"
        x.kerdes = {"fajta": "kommandant", "szoveg": torzs, "ido": most}
        x.mond("feladat", torzs, "kerdes", most=most)
        x.esemeny("a Kommandant lépésére vár", "kerdes", most=most)
        vege = _csendes(most)
        if vege:
            x.ugy = {**x.ugy, "kuldendo": {"fajta": "kerdes", "torzs": torzs}}
            x.allapot, x.ebresztes = "dolgozik", vege
        return x
    f2 = await asyncio.to_thread(_modosit, f.id, fv)
    if f2 is not None and f2.allapot == "rad_var":
        await ff._szol(f2, "kerdes", torzs)


async def _ujra_faber(f, utasitas: str) -> None:
    """A Faber újra próbálja (új kívánság a relayen, az okkal), az ügy résztvevőjeként."""
    kuld = _DEPS.get("faber_kivansag")
    repo = next((str((p.get("ref") or {}).get("repo") or "") for p in reversed(f.resztvevok)
                 if p.get("fajta") == "faber"), "") or "bridge"
    if kuld is None:
        await _kommandantra_var(f, f"Nem sikerült: {_rovid(utasitas, 300)}")
        return
    mid = await asyncio.to_thread(kuld, _rovid(utasitas, 3500), repo, f.cel)
    if not mid:
        await _kommandantra_var(f, f"Nem sikerült: {_rovid(utasitas, 300)}")
        return

    def fv(x):
        x.ugy = {**x.ugy, "probak": int(x.ugy.get("probak") or 0) + 1}
        return x
    await asyncio.to_thread(_modosit, f.id, fv)
    await asyncio.to_thread(_resztvevo_hozzaad, f.id, {"fajta": "faber", "ref": {"relay": int(mid), "repo": repo},
                                                       "szoveg": str(utasitas)[:400]})


async def _vegrehajt(f, utasitas: str) -> None:
    """A Coordinator SAJÁT végrehajtó köre (háttérben, az ügyhöz kötve): megteszi a hiányzó lépést, vagy belső munkát ad
    ki. Az eredménye résztvevő („coordinator”); az újonnan átadott munka is az ügy résztvevője lesz."""
    most = _most()

    def fv(x):
        x.ugy = {**x.ugy, "probak": int(x.ugy.get("probak") or 0) + 1}
        x.esemeny(f"végrehajtom: {_rovid(utasitas, 160)}", "munka", most=most)
        return x
    f = await asyncio.to_thread(_modosit, f.id, fv) or f
    vegrehajto = _DEPS.get("vegrehajto") or _vegrehajt_alap
    try:
        szoveg, hiba = await vegrehajto(f, utasitas)
    except Exception as e:  # noqa: BLE001
        szoveg, hiba = "", f"{type(e).__name__}: {str(e)[:300]}"
    await asyncio.to_thread(_resztvevo_hozzaad, f.id, {
        "fajta": "coordinator", "ref": {"kor": int(f.ugy.get("probak") or 0)}, "szoveg": _rovid(utasitas, 300),
        "allapot": KESZ if (szoveg or "").strip() else HIBA, "eredmeny": szoveg or hiba or "üres válasz"})
    _UJRA.add(f.id)


async def _vegrehajt_alap(f, utasitas: str) -> tuple[str, str | None]:
    """A végrehajtó kör a Feldwebel gépezetén, a Coordinator szerepével (Sonnet, csak Claude), háttérkörként, az
    ügyhöz kötve (`ugy`): a belső írás és a belső munkaadás fut, a kifelé ható lépés nem (a kapu és a Kommandant igenje)."""
    from feldwebel import responder
    import nyom
    if not llm_kapu.elerheto():
        return "", "nincs Anthropic-kulcs"
    hk = responder.HatterKor()
    sz = dataclasses.replace(szerep(), cel=cel("vegrehajt"), cel_melyebb=cel("vegrehajt"))
    teljes = (f"{_ugy_szoveg(f)}\n\n---\n\nMOST: {utasitas}\n\nA végén röviden: mit tettél, mi lett az eredménye "
              f"(tény, forrással). Ha valamit csak a Kommandant tehet meg, mondd ki pontosan, mit, hol, milyen sorrendben.")
    valasz = ""
    with nyom.kor(cel("vegrehajt"), f.cel, beszelgetes=f"ugy:{f.id}", csak_claude=True) as gy:
        try:
            valasz = await responder.respond(teljes, f"{KULCS}:ugy:{f.id}", KULCS, szerep=sz, hatter=hk, ugy=f.id)
        except Exception as e:  # noqa: BLE001
            logger.exception("coordinator: a végrehajtó kör (%s) kivétellel állt meg", ff.jel(f.id))
            hk.hibak.append(f"{type(e).__name__}: {str(e)[:300]}")
        gy.valasz = valasz or ""
        await asyncio.to_thread(megallasi_kapu.nyombol, f"ugy:{f.id}", gy.nyom)    # H2: az eszközei bizonyítékok
    valasz = (valasz or "").strip()
    return valasz, (None if valasz else ("; ".join(dict.fromkeys(_rovid(x, 300) for x in hk.hibak if x)) or "üres"))


# ══ 8. EGY HANG: a résztvevők rutinüzenete ═════════════════════════════════════════════════════════════════════

#: a DÖNTÉST kérő Faber-üzenet (a [Mehet]-kártya, a kérdés) mindig kimegy
_DONTES_KERES = re.compile(r"élesítsem\?|mehet\?|jóváhagy|melyiket\?|\?\s*$", re.IGNORECASE)


def _ugy_resztvevoi(fajta: str, egyezik) -> bool:
    most = _most()
    for f in ff.fokonyv().lista(limit=60):
        if f.tipus != "ugy":
            continue
        friss = f.allapot in ff.NYITOTT or (most - float(f.ugy.get("lezarva") or 0) < ELNYEL_UTOLSO_S)
        if friss and any(p.get("fajta") == fajta and egyezik(p.get("ref") or {}) for p in f.resztvevok):
            return True
    return False


def elnyel(fajta: str, **ref) -> bool:
    """Egy nyitott ügy résztvevőjének RUTIN-eredménye-e (feladat, feladat-ügynök futása, ai_task): akkor nem megy a
    Kommandant csatornájára — a Coordinator zárójelentése megy helyette. Kikapcsolva mindig False. Sosem dob."""
    if not bekapcsolva():
        return False
    try:
        kulcs = {"feladat": "fid", "ugynok": "rid", "ai_task": "task_id"}.get(fajta)
        if not kulcs or ref.get(kulcs) is None:
            return False
        return _ugy_resztvevoi(fajta, lambda r: str(r.get(kulcs)) == str(ref.get(kulcs)))
    except Exception:  # noqa: BLE001
        return False


def elnyel_faber(kerelem, szoveg: str = "", *, gombos: bool = False) -> bool:
    """A Faber-üzenet RUTIN-e egy ügyben (megkaptam, dolgozik, élesítve, beolvasztva, nincs mit eldönteni): akkor nem
    megy a Kommandantnak. A döntést kérő üzenet (gombos, kérdés) és az ügyön kívüli kérelem üzenete mindig megy."""
    if not bekapcsolva() or gombos or kerelem in (None, ""):
        return False
    if _DONTES_KERES.search(str(szoveg or "")):
        return False
    try:
        return _ugy_resztvevoi("faber", lambda r: str(r.get("kerelem")) == str(int(kerelem)))
    except Exception:  # noqa: BLE001
        return False


def resztvevo_var(fajta: str, ref: dict) -> bool:
    """H2 (alugynok.py, auto-resume): van-e NYITOTT ügy, amelynek ez (fajta + hivatkozás) a még le nem zárt
    résztvevője — a szülő, aki a megállt alügynököt még „akarja”."""
    return any(p.get("fajta") == fajta and all((p.get("ref") or {}).get(k) == v for k, v in ref.items())
               and not p.get("ertekelve") for f in _nyitott_ugyek() for p in f.resztvevok)


def resztvevo_atkot(fajta: str, regi: dict, uj: dict | None, mi: str) -> int:
    """H2 (alugynok.py, auto-resume): a megállt résztvevő az automatikusan folytatott utódjára köt (`uj`: az új
    hivatkozás, dolgozik), vagy — ha a folytatás feladta (`uj` None) — EGYSZER bukott, az okkal. → hány ügy."""
    most, n = _most(), 0
    for f in _nyitott_ugyek():
        if not any(p.get("fajta") == fajta and all((p.get("ref") or {}).get(k) == v for k, v in regi.items())
                   for p in f.resztvevok):
            continue

        def fv(x):
            for p in x.resztvevok:
                if p.get("fajta") == fajta and all((p.get("ref") or {}).get(k) == v for k, v in regi.items()):
                    if uj is not None:
                        p.update({"ref": {**(p.get("ref") or {}), **uj}, "allapot": FUT, "eredmeny": "",
                                  "eredmeny_rovid": "", "ertekelve": False})
                    else:
                        p.update({"allapot": HIBA, "eredmeny": _rovid(mi, EREDMENY_KAR), "vege": most})
                    p["allapot_nev"] = ALLAPOT_NEV.get(p["allapot"], p["allapot"])
            x.esemeny(f"{FAJTA_NEV.get(fajta, fajta)}: {_rovid(mi, 160)}", "resztvevo", most=most)
            x.ebresztes = min(float(x.ebresztes or most + KOVETES_S), most + 5)
            return x
        ff.fokonyv().modosit(f.id, fv)
        n += 1
    if n:
        ff._frissult()
    return n


def faber_relay_adat(adat: dict, kor: dict | None) -> dict:
    """Az ügyhöz kötendő Faber-kívánság relay-adata: a Faber azonnali nyugtája a kabinba megy (`csatorna: web`), és a
    `csendes` jelzi a Faber-oldalnak, hogy a rutinüzenetét a Coordinator váltja. Ügyön kívül változatlan."""
    if str(adat.get("szandek") or "") == "kivansag" and ugy_lesz(kor):
        return {**adat, "csatorna": "web", "csendes": True}
    return adat


# ══ 9. A KOMMANDANT SZAVA EGY ÜGYHÖZ (válasz, „#F12 …”, „Coordinator, …”) ══════════════════════════════════════

_LEZAR_SZO = re.compile(r"^\W*(?:z[áa]rd\s+le|lez[áa]rom|lez[áa]rhatod|nem\s+kell(?:\s+m[áa]r)?|el[ée]g|[áa]llj(?:\s+le)?|"
                        r"t[öo]r[öo]ld|hagyd(?:\s+abba)?|mondd\s+le)\b", re.IGNORECASE)
_KESZ_SZO = re.compile(r"^\W*(?:k[ée]sz|megvan|megt[öo]rt[ée]nt|megcsin[áa]ltam|al[áa][íi]rtam|felh[íi]vtam|"
                       r"elint[ée]ztem|megtettem)\b", re.IGNORECASE)
_ALLAPOT_KERDES = re.compile(r"\b(hol\s+tart|hogy\s+[áa]ll|mi\s+(?:van|lett|a\s+helyzet)|[áa]llapot|k[ée]sz\s+(?:van|vagy)|"
                             r"mi\s+van\s+nyitva|nyitott)\b", re.IGNORECASE)


async def valasz_fogad(f, sajat: str, *, csatorna: str = "telegram") -> dict:
    """A Kommandant üzenete EGY ügynek (Telegram-válasz, „#F12 …”, kabin „Válasz”). Lezárás („zárd le”, „nem kell”),
    állapot („hol tart?”), a rá váró lépés megtörtént („kész”, „aláírtam”), különben módosítás: a szava szó szerint az
    ügyhöz kerül, és a Coordinator azzal viszi tovább. → {"ok", "uzenet", "feladat"}."""
    most = _most()
    s = str(sajat or "").strip()
    if _LEZAR_SZO.match(s):
        await asyncio.to_thread(_modosit, f.id, lambda x: _lezar(_mond(x, s, most), "leallitva",
                                                                 f"lezárva a Kommandant szavára: «{_rovid(s, 120)}»",
                                                                 most))
        ff._frissult()
        return {"ok": True, "feladat": f.id, "uzenet": f"Lezártam: {ff.jel(f.id)} „{f.cim}”."}
    if len(s) <= 80 and _ALLAPOT_KERDES.search(s) and f.allapot != "rad_var":
        return {"ok": True, "feladat": f.id, "uzenet": allapot_szoveg(f)}
    varta = f.allapot == "rad_var"         # (a lezárt ügy a Kommandant szavára újranyílik, és folytatódik)

    def fv(x):
        _mond(x, s, most)
        x.esemeny(f"a Kommandant: «{_rovid(s, 160)}»", "valasz", most=most)
        if x.allapot in ("rad_var", "kesz", "leallitva"):
            x.allapot, x.kerdes, x.leallitas = "dolgozik", None, None
        for p in x.resztvevok:
            p["ertekelve"] = False if varta else p.get("ertekelve")
        x.varakozas = None
        if not (varta and _KESZ_SZO.match(s)):
            # a Kommandant új szava most hat (a még dolgozó résztvevő mellett is: `parhuzamos`)
            x.ugy = {**x.ugy, "fuggo": {"kovetkezo": "vegrehajt", "parhuzamos": True, "utasitas": (
                f"A Kommandant ehhez az ügyhöz ezt mondta (szó szerint, ez az érvényes): «{s}». Ennek megfelelően vidd "
                f"tovább az ügyet.")}}
        x.ebresztes = 0.0
        return x
    await asyncio.to_thread(_modosit, f.id, fv)
    ff._frissult()
    _inditsd(ellenoriz(f.id))
    return {"ok": True, "feladat": f.id,
            "uzenet": (f"Rendben ({ff.jel(f.id)}): viszem tovább." if varta else
                       f"Megkaptam ({ff.jel(f.id)} „{f.cim}”): ennek megfelelően viszem tovább.")}


def _mond(x, s: str, most: float):
    x.mond("kommandant", s, "", most=most)
    return x


def allapot_szoveg(f) -> str:
    """Az ügy állása egy bekezdésben, modell nélkül (a „hol tart?” válasza)."""
    s = [f"{ff.jel(f.id)} „{f.cim}”: {ff.ALLAPOT_NEV.get(f.allapot, f.allapot)}"]
    if f.terv:
        s.append(f"terv: {sum(1 for t in f.terv if t.get('kesz'))}/{len(f.terv)} kész")
    if f.resztvevok:
        s.append("rajta: " + ", ".join(f"{p.get('nev')} "
                                       f"({kezbesites_nev(p) or ALLAPOT_NEV.get(p.get('allapot'), p.get('allapot'))})"
                                       for p in f.resztvevok[-4:]))
    utolso = next((x for x in reversed(f.lepesek) if x.get("fajta") not in ("rendszer",)), None)
    if utolso:
        s.append(f"legutóbb: {_rovid(utolso.get('mi'), 160)}")
    if f.varakozas:
        s.append(f"vár: {ff.varakozas_szoveg(f.varakozas)}")
    if f.kerdes:
        s.append(f"rád vár: {_rovid((f.kerdes or {}).get('szoveg'), 300)}")
    if f.allapot == "kesz" and f.eredmeny:
        s.append(_rovid(f.eredmeny, 300))
    return " · ".join(s) + "."


_JEL = re.compile(r"(?<![\w#])#\s?F-?(\d{1,7})(?!\d)", re.IGNORECASE)
_SZAM = re.compile(r"(?<![\w#F])#\s?(\d{1,7})(?!\d)")
_TOLTELEK = {"hol", "tart", "mi", "lett", "van", "nyitva", "hogy", "all", "allapot", "ugy", "ugye", "coordinator",
             "koordinator", "kerlek", "most", "akkor", "azzal", "ezzel", "dolog", "helyzet", "zard", "le", "nem", "kell"}


def _tovek(s: str) -> set[str]:
    from feldwebel.eszkoz_ut import ekezet_nelkul
    return {w[:6] for w in re.findall(r"[a-z0-9]{4,}", ekezet_nelkul(s)) if w not in _TOLTELEK}


def ugy_keres(szoveg: str, *, csak_nyitott: bool = False) -> list:
    """Az ügy(ek), amelyről a Kommandant beszél: „#F12”, „#13” (a résztvevő Faber-kérelme, ai_task-ja, vagy a kérés
    szövegében álló szám), vagy szavak („a heti fitnesszel”). Legfrissebb elöl. LLM nélkül."""
    s = str(szoveg or "")
    osszes = [f for f in ff.fokonyv().lista(limit=100) if f.tipus == "ugy"
              and (not csak_nyitott or f.allapot in ff.NYITOTT)]
    m = _JEL.search(s)
    if m:
        return [f for f in osszes if f.id == int(m.group(1))]
    szamok = {int(x) for x in _SZAM.findall(s)}
    if szamok:
        talalt = [f for f in osszes if any(
            int((p.get("ref") or {}).get("kerelem") or (p.get("ref") or {}).get("task_id") or -1) in szamok
            for p in f.resztvevok) or any(re.search(rf"#\s?{n}\b", f.cel or "") for n in szamok)]
        if talalt:
            return talalt
    t = _tovek(s)
    if not t:
        return []
    pont = []
    for f in osszes:
        k = t & (_tovek(f.cel) | _tovek(f.cim))
        if k and len(k) >= max(1, min(2, len(t))):
            pont.append((len(k), f.frissitve, f))
    pont.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [f for _, _, f in pont]


def nyitott_szoveg() -> str:
    ugyek = _nyitott_ugyek()
    if not ugyek:
        return "Nincs nyitott ügy."
    ugyek.sort(key=lambda f: (ff.ALLAPOT_REND.get(f.allapot, 9), -f.frissitve))
    return "Nyitott ügyek:\n" + "\n".join(f"- {allapot_szoveg(f)}" for f in ugyek[:10])


async def szobeli(szoveg: str) -> str | None:
    """„Coordinator, …” — a gyakori kérdés modell nélkül: mi van nyitva, hol tart X, zárd le X. → a válasz, vagy None
    (akkor a Coordinator köre válaszol)."""
    s = str(szoveg or "").strip()
    low = s.lower()
    if re.search(r"\bmi\s+van\s+nyitva\b|\bnyitott\s+[üu]gy|\bmilyen\s+[üu]gyek\b|\bmi\s+van\s+folyamatban\b", low):
        return await asyncio.to_thread(nyitott_szoveg)
    talalt = await asyncio.to_thread(ugy_keres, s)
    if not talalt:
        return None
    f = talalt[0]
    if re.search(r"z[áa]rd\s+le|nem\s+kell\s+m[áa]r|lez[áa]r(?:hatod|om)", low):
        if f.allapot not in ff.NYITOTT:
            return f"{ff.jel(f.id)} már le van zárva."
        r = await valasz_fogad(f, "zárd le", csatorna="telegram")
        return r.get("uzenet")
    if _ALLAPOT_KERDES.search(s):
        return allapot_szoveg(f)
    return None


# ══ 10. MEGSZÓLÍTHATÓ: a Coordinator szerepe a Feldwebel gépezetében (a Leutnant mintájára) ═══════════════════════

FELDWEBEL_FEJ = ("Te a Feldwebel vagy — a Kommandant személyes asszisztense (Telegram és a webes kabin) a Claus-Bridge "
                 "rendszeren belül.")
FEJ = ("Te a Coordinator vagy — a Kommandant ügygazdája a Claus-Bridge rendszeren belül (Telegram és a webes kabin). "
       "Amit egy ügynök a Kommandant kéréséből másnak átad, azt te viszed végig, és a végén egyszer jelentesz. Claude-"
       "modell vagy (Sonnet).")
MUNKAREND = """

A COORDINATOR MUNKARENDJE (a Kommandant, 11-30: „a mi rendszerünknek A FELADAT MEGOLDÁSA a feladata — és nem az, hogy \
mindenkit mindenkihez küldözgessék.”) — a VÉGREHAJTÁS fent, a közös magban; ezen felül:
- Egy ügy, egy gazda: te. Az ügyek a `feladat` eszközben vannak (jelük #F…, típusuk „ügy”): lista, allapot, valasz (a \
Kommandant szava az ügyhöz, szó szerint), leallit (lezárás). „Hol tart…?” → az állása röviden; „mi van nyitva?” → lista.
- A mérce a végrehajtás: az ügy akkor kész, ha a Kommandant kérése TELJESÜLT — az nem elég, hogy valaki dolgozott rajta.
- Belső munkát engedély nélkül kiadhatsz (Faber-kívánság, ai_task, feladat-ügynök, feladat), egyszerre többet is, és \
meg is szüntetheted. A Kommandantot a belső útvonal nem érdekli: a válaszod az eredményről szól.
- Kifelé ható lépés (levél, üzenet, fizetés, publikálás) csak a Kommandant igenjével. A Kommandantot csak az olyan \
lépéssel keresed, amit csak ő tehet meg — akkor mindent előkészítesz: mit, hol, milyen számon, milyen sorrendben.
- Magyarul írsz, rövid kijelentő mondatokkal, a lényeg elöl."""


def rendszer() -> str:
    """A Coordinator stabil magja: a Feldwebel magja a Coordinator fejével és munkarendjével (a Feldwebelé nem változik)."""
    from feldwebel import responder
    alap = responder.SYSTEM_PROMPT_TEMPLATE
    if FELDWEBEL_FEJ not in alap:
        logger.warning("coordinator: a Feldwebel magjának feje megváltozott — a Coordinator feje elé kerül")
        return f"{FEJ}\n\n{alap}{MUNKAREND}"
    return alap.replace(FELDWEBEL_FEJ, FEJ, 1) + MUNKAREND


@functools.lru_cache(maxsize=1)
def szerep():
    """A Coordinator szerepe a Feldwebel gépezetében (`responder.Szerep`), a `feladat` eszközzel előtöltve."""
    from feldwebel import responder
    return responder.Szerep(
        kulcs=KULCS, nev="a Coordinator", rendszer=rendszer(), cel=CEL_BESZELGETES, cel_melyebb=CEL_BESZELGETES,
        csak_claude=True, strategiai=False, modell=modell(), kuldo=KULCS, targy="Re: Coordinator válasz",
        claude_ok="a Coordinator csak Claude-on fut — SiliconFlow-ra nem váltok, kiesésnél sem",
        elotoltes=("feladat_ugynokok",))


def elozmeny(chat_id) -> str:
    """A Coordinator SAJÁT előzménye a `telegram_history`-ban."""
    return f"{KULCS}:{chat_id or ''}"


def hiany() -> str | None:
    if not llm_kapu.elerheto():
        return "nincs Anthropic-kulcs"
    if llm_kapu.keret_kimerult():
        return "a Bridge havi Anthropic-kerete elfogyott"
    return None


_EMLITES = re.compile(r"@coordinator\b[\s,:]*", re.IGNORECASE)


def tiszta_szoveg(szoveg: str) -> str:
    s = str(szoveg or "")
    if cimzett.cimzett(s) == KULCS:
        s = cimzett.megszolitas_nelkul(s)
    s = _EMLITES.sub("", s).strip()
    return s or str(szoveg or "")


async def respond(text: str, chat_id: str) -> str:
    """A Kommandant üzenete a Coordinatornak (Telegram, kabin). Előbb modell nélkül (mi van nyitva, hol tart, zárd le);
    ha az nem dönt, a Coordinator köre (Sonnet, csak Claude, saját előzménnyel)."""
    from feldwebel import get_ctx, responder
    tiszta = tiszta_szoveg(text)
    if bekapcsolva():
        try:
            v = await szobeli(tiszta)
        except Exception as e:  # noqa: BLE001
            logger.warning("coordinator: a szóbeli kezelés hibája (a kör megy): %s", e)
            v = None
        if v is not None:
            from feldwebel.history import add_message
            await asyncio.to_thread(add_message, elozmeny(chat_id), "user", tiszta)
            await asyncio.to_thread(add_message, elozmeny(chat_id), "assistant", v, KULCS)
            responder._store_bridge_reply(get_ctx(), text, v, KULCS, eszkozok=["ugy"], szerep=szerep())
            await get_ctx().telegram_push(f"{cimzett.fejlec(KULCS)}\n\n{html.escape(v)}")
            return v
    h = hiany()
    if h:
        await get_ctx().telegram_push(f"{cimzett.fejlec(KULCS)} — nem érhető el: {html.escape(h)}. A Coordinator csak "
                                      f"Claude-on fut; SiliconFlow-ra nem váltok.")
        return ""
    return await responder.respond(tiszta, elozmeny(chat_id), KULCS, szerep=szerep())
