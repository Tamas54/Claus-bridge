"""BESZÉLGETÉS-EMLÉKEZET (2026-12-01) — ami kiesik az ablakból, annak a lényege nem vész el.

MIÉRT
-----
A Feldwebel (és a Leutnant) a beszélgetésből csak az utolsó `ABLAK` üzenetet látja (`get_history(limit=8)`): ami
régebbi, az NÉMÁN kiesik — a délutáni döntés, a megígért lépés, a kimondott preferencia. Ez a „hosszú kontextust
felejtő ügynök” gyökere. Az OpenClaw tanulsága (`auto-reply/reply/memory-flush.ts`, `compaction-safeguard.ts`):
MIELŐTT valami kiesik, a lényege tartós jegyzetbe kerül, és a következő körök azt is látják.

HOGYAN
------
  * Beszélgetésenként EGY folyó összefoglaló a Postgres kulcs–érték tárban (`pgtar.kv`, `bridge_kv`):
    `{szoveg, eddig (az utolsó belefoglalt üzenet ideje), vedett, frissitve}`.
  * A kör VÉGÉN, a háttérben (`frissit_hatterben`): ha az ablakon kívül legalább `KUSZOB` még be nem foglalt üzenet van,
    a régi összefoglaló + a kieső üzenetek → új összefoglaló (legfeljebb `MAX_KAR`). Claude-dal (közvetlen kapu,
    `emlekezet/…` cél → közép szint), SOHA kínai modellel: az előzményben tudásbázis-tartalom is lehet.
  * A következő körben a mostani üzenet ELÉ kerül (a pillanatkép mellé, a cache-töréspont mögött — a mag és az
    eszközlista bájtra ugyanaz marad).
  * ADATVÉDELEM: ha a kieső üzenetek közt tudásbázis-tartalmú (Claude-csak jelölt) volt, az összefoglaló is az
    (`vedett`): nem-Claude körbe nem kerül be.
  * Determinisztikus határok: mit foglal bele (időbélyeg szerint), mikor fut (küszöb), mekkora (plafon) — a modell
    csak a szöveget írja. Hiba, hiányzó kulcs: nincs összefoglaló, a kör ugyanúgy megy.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

logger = logging.getLogger("emlekezet")

ABLAK = 8               # ennyit lát a kör (feldwebel/responder.py: get_history(limit=8))
KUSZOB = 4              # ennyi új kieső üzenet után frissül (két váltás)
MAX_KAR = 2_500         # az összefoglaló plafonja
UZENET_MAX_KAR = 3_000  # egy kieső üzenetből ennyi megy az összefoglalóhoz
KV_ELOTAG = "beszelgetes_osszefoglalo:"
CEL = "emlekezet/beszelgetes"

RENDSZER = (
    "Egy beszélgetés folyó összefoglalóját vezeted (a Kommandant és az asszisztense, Claus/Feldwebel között). "
    "Megkapod az EDDIGI összefoglalót és az ablakból most KIESŐ üzeneteket. Írd meg az ÚJ összefoglalót: az eddigi "
    "lényeg + a kiesők lényege, egyben. Ami MEGMARAD: döntések (ki mit döntött), nyitott kérések és ígéretek (mit "
    "kell még megcsinálni, mit ígért az asszisztens, határidővel), kimondott preferenciák és tiltások, nevek, számok, "
    "fájlok, linkek, azonosítók (feladat-, ügy-, task-szám). Ami NEM kell: udvariasság, ismétlés, a válaszok "
    "kifejtése. Ami elintéződött, az egy rövid sor („kész: …”). SEMMIT ne találj ki, ne értelmezz túl; ha "
    "bizonytalan, írd le úgy. Magyarul, tömör pontokban, legfeljebb {max} karakter. Csak az összefoglalót add vissza.")


def _kulcs(chat_id: str) -> str:
    return f"{KV_ELOTAG}{chat_id}"


def _kv():
    import pgtar
    return pgtar.kv()


def olvas(chat_id: str, kv=None) -> dict:
    try:
        return (kv or _kv()).olvas(_kulcs(chat_id), {}) or {}
    except Exception as e:  # noqa: BLE001
        logger.warning("emlékezet: nem olvasható (%s): %s", chat_id, e)
        return {}


def blokk(chat_id: str, *, claude_kor: bool, kv=None) -> str:
    """A kör elé fűzendő rendszer-szöveg (üres, ha nincs összefoglaló, vagy védett és a kör nem Claude-é)."""
    o = olvas(chat_id, kv)
    szoveg = str(o.get("szoveg") or "").strip()
    if not szoveg or (o.get("vedett") and not claude_kor):
        return ""
    return ("KORÁBBI BESZÉLGETÉS — összefoglaló az ablakból már kiesett előzményről (a régebbi döntések, ígéretek, "
            f"nyitott kérések; a friss üzenetek felülírják):\n{szoveg}")


def kieso(sorok: list[dict], eddig: str, ablak: int = ABLAK) -> list[dict]:
    """Az ablakon kívüli, még be nem foglalt üzenetek (időrendben). `sorok`: a beszélgetés üzenetei időrendben."""
    kint = sorok[:-ablak] if len(sorok) > ablak else []
    return [s for s in kint if str(s.get("timestamp") or "") > (eddig or "")]


def _uzenet_sor(s: dict) -> str:
    ki = "Kommandant" if s.get("role") == "user" else "Asszisztens"
    return f"[{str(s.get('timestamp') or '')[:16]}] {ki}: {str(s.get('content') or '')[:UZENET_MAX_KAR]}"


async def frissit(chat_id: str, sorok: list[dict], *, chat=None, kv=None, vedett_e=None) -> dict | None:
    """Ha kell, új összefoglaló. → az új bejegyzés, vagy None (nem kellett / nem sikerült). Sosem dob."""
    try:
        kv = kv or _kv()
        regi = olvas(chat_id, kv)
        uj = kieso(sorok, str(regi.get("eddig") or ""))
        if len(uj) < KUSZOB:
            return None
        if vedett_e is None:
            import futar_kliens
            vedett_e = futar_kliens.vedett_elozmeny
        vedett = bool(regi.get("vedett")) or any(vedett_e(s.get("agent_id")) for s in uj)
        if chat is None:
            import llm_kapu
            chat = llm_kapu.chat           # közvetlen Anthropic-kapu: kínai modell soha
        payload = {"messages": [
            {"role": "system", "content": RENDSZER.format(max=MAX_KAR)},
            {"role": "user", "content": (f"EDDIGI ÖSSZEFOGLALÓ:\n{regi.get('szoveg') or '(még nincs)'}\n\n"
                                         "KIESŐ ÜZENETEK:\n" + "\n\n".join(_uzenet_sor(s) for s in uj))}],
            "max_tokens": 1500}
        data, err, _ = await chat(payload, purpose=CEL)
        if err is not None or not data:
            logger.warning("emlékezet: az összefoglaló nem készült (%s): %s", chat_id, (err or {}).get("code"))
            return None
        import llm_kapu
        szoveg = llm_kapu.valasz_szoveg(data).strip()[:MAX_KAR]
        if not szoveg:
            return None
        bej = {"szoveg": szoveg, "eddig": str(uj[-1].get("timestamp") or ""), "vedett": vedett,
               "frissitve": datetime.now(timezone.utc).isoformat(), "uzenetek": int(regi.get("uzenetek") or 0) + len(uj)}
        kv.ir(_kulcs(chat_id), bej)
        logger.info("emlékezet: %s összefoglalója frissült (+%d üzenet, %d karakter%s)", chat_id, len(uj), len(szoveg),
                    ", védett" if vedett else "")
        return bej
    except Exception as e:  # noqa: BLE001 — az emlékezet hibája ne vigye el a kört
        logger.warning("emlékezet: a frissítés bukott (%s): %s", chat_id, e)
        return None


_FUTO: set[str] = set()


def frissit_hatterben(chat_id: str, sorok_fv) -> None:
    """A kör végén: háttérfeladat (a válasz nem vár rá). Beszélgetésenként egyszerre egy fut. `sorok_fv`: a teljes
    tárolt előzmény időrendben (a hívó adja, a saját tárából)."""
    if chat_id in _FUTO:
        return

    async def _fut():
        _FUTO.add(chat_id)
        try:
            sorok = await asyncio.to_thread(sorok_fv)
            await frissit(chat_id, sorok)
        finally:
            _FUTO.discard(chat_id)
    try:
        asyncio.get_running_loop().create_task(_fut())
    except RuntimeError:
        pass
