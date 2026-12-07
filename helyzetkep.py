"""KÖZÖS HELYZETKÉP (2026-12-07) — mi történt a Kommandant csatornáin, egy rövid lapon, amit minden ügynök lát.

MIÉRT
-----
A Kommandant (12-07): „Chatelek mondjuk feldwebellel - de ugye az a probléma, hogy nem mindig tudja, hogy miről volt
szó. VAGY pl web claus nem tudja, hogy miről beszéltem feldwebellel - esetleg te, hogy Coordinatorral -vagy épp
faberrel - erre lenne valamilyen megoldásunk?” Minden csatornának van saját emlékezete (a Feldwebel ablaka és az
`emlekezet.py` folyó összefoglalója), és a régi beszélgetés szó szerint kereshető (`beszelgetes_kereso`,
`session_search`) — de senki nem tudja MAGÁTÓL, mi történt a TÖBBI csatornán.

HOGYAN
------
  * FORRÁS: a Bridge `messages` naplója (minden csatorna ott van), az utoljára feldolgozott azonosító után: a Kommandant
    üzenetei (Telegram, kabin, a Fabernek szánt kívánság), a Feldwebel, a Leutnant, a Coordinator és a feladat-főkönyv,
    a Faber, a feladat-ügynökök futása és a nekik adott utasítás, a cli-Claus és a web-Claus postája. KIMARAD: a
    levél-befogadó, a futár, a hálózat-őr, a Nachtschicht, a cron-futások és az ügynökök eseménysorai. Üzenetenként
    legfeljebb `ANYAG_KAR` karakter (az ügynök-jelentés eleje), egy frissítésben legfeljebb `ANYAG_MAX`.
  * FRISSÍTÉS (a Kommandant, 12-07: „a 10 percet kicsit túl sűrűnek érzem”): legfeljebb óránként (`FRISS_S`), és csak
    ha volt új üzenet; kérésre (`kenyszer`) azonnal. Nem időzítő indítja: a kör végén a háttérben (`frissit_hatterben`)
    és az olvasáskor (MCP-eszköz), ha esedékes. A régi helyzetkép + az új üzenetek → új helyzetkép (legfeljebb
    `MAX_KAR`), Claude-dal, a közvetlen kapun — kínai modell soha. Mérve 12-07 (7 nap): napi ~40 ezer karakter anyag,
    ~15 aktív óra → legfeljebb ~15 frissítés naponta, Sonnettel ~0,16 $/nap.
  * TÁR: a Postgres kulcs–érték tára (`pgtar.kv`, mint az `emlekezet`): {szoveg, eddig_id, frissitve, uzenetek}.
  * KI LÁTJA: a Feldwebel, a Leutnant és a Coordinator köre (a pillanatkép mellett, a cache-töréspont mögött), a
    web-Claus és a cli-Claus (a `helyzetkep` MCP-eszköz; a gépen a hook). ADATVÉDELEM: a forrás nagy része a
    SiliconFlow-ügynökök elől el van zárva (`futar_kliens.SF_KIZARAS_SQL`) — ezért a helyzetkép CSAK Claude-körbe kerül.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("helyzetkep")

KV_KULCS = "kozos_helyzetkep"
FRISS_S = 3600              # legfeljebb ennyi másodpercenként (ha volt új üzenet)
MAX_KAR = 2000              # a helyzetkép plafonja
ROVID_KAR = 350             # a Faber rövid változata (a Kommandant, 12-07: „Fabernek pedig van épp elég dolga, neki
                            # csak tényleg valami rövid kell”) — ugyanabból a modellhívásból, a „RÖVID:” sor
ROVID_JEL = "RÖVID:"
ANYAG_KAR = 600             # egy üzenetből ennyi megy a frissítéshez
ANYAG_MAX = 40_000          # egy frissítés anyagának plafonja (a legújabbak maradnak)
ELSO_ORA = 48               # az első frissítés ennyi órát néz vissza
SOR_MAX = 2000              # egy frissítés legfeljebb ennyi forrássort néz át
CEL = "helyzetkep/kozos"

#: a csatornák (küldő → név); a `ugynok:`, `feladat:`, `feldwebel` előtag külön
NEVEK = {"leutnant": "Leutnant", "coordinator": "Coordinator", "faber": "Faber", "cli-claus": "cli-Claus",
         "web-claus": "web-Claus"}
#: kimarad: a levél-befogadó, a futár, a Nachtschicht, a rendszer
KIMARAD_KULDO = ("capture-daemon", "futar", "futar-valasz", "nachtschicht", "system")
KIMARAD_TARGY = ("hálózat-őr", "ugynok:esemeny", "futar:")

RENDSZER = (
    "A Kommandant több csatornán dolgozik az ügynökeivel: Feldwebel (Telegram, kabin), Leutnant, Coordinator (ügyek, "
    "feladat-főkönyv), Faber (a rendszer fejlesztője), feladat-ügynökök (saját ablakkal), cli-Claus (Claude Code a "
    "gépén), web-Claus (claude.ai). Te vezeted a KÖZÖS HELYZETKÉPET, amit mindegyikük lát, hogy tudják, mi történt a "
    "többi csatornán. Megkapod az EDDIGI helyzetképet és az azóta jött ÚJ üzeneteket. Írd meg az ÚJ helyzetképet: "
    "csatornánként egy bekezdés, „Csatorna:” kezdettel, 1–3 tömör sorban — miről volt szó, mi a döntés (ki döntött), "
    "mi a nyitott kérés vagy ígéret (ki mit vállalt), mi a következő lépés. Azonosítók (ügy, feladat, commit, link, "
    "név, szám) maradjanak. Ami 2 napnál régebbi ÉS lezárult, az essen ki; ami nyitott, maradjon. A rutin (állapot-"
    "jelzés, nyugta) nem kell. CSAK arról a csatornáról írj, ahol van mit mondani — az üres csatornát NE írd ki "
    "(„nincs új üzenet” sor nem kell). SEMMIT ne találj ki; ha bizonytalan, írd úgy. Magyarul, legfeljebb {max} "
    "karakter. A VÉGÉRE egy külön sor: „" + ROVID_JEL + " …” — a rendszer fejlesztőjének (Faber) legfeljebb "
    "{rovid} karakterben: mi épül vagy élesedett most, ki min dolgozik, mi a nyitott fejlesztési kérés. Csak a "
    "helyzetképet és ezt a sort add vissza.")


def _kv():
    import pgtar
    return pgtar.kv()


def olvas(kv=None) -> dict:
    try:
        return (kv or _kv()).olvas(KV_KULCS, {}) or {}
    except Exception as e:  # noqa: BLE001
        logger.warning("helyzetkép: nem olvasható: %s", e)
        return {}


def _ido(iso: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def blokk(*, claude_kor: bool, kv=None) -> str:
    """A kör elé fűzendő rendszer-szöveg (üres, ha nincs helyzetkép, vagy a kör nem Claude-é)."""
    if not claude_kor:
        return ""
    o = olvas(kv)
    szoveg = str(o.get("szoveg") or "").strip()
    if not szoveg:
        return ""
    d = _ido(o.get("frissitve"))
    mikor = d.astimezone(_budapest()).strftime("%m-%d %H:%M") if d else "?"
    return ("KÖZÖS HELYZETKÉP — mi történt a Kommandant többi csatornáján is (Feldwebel, Leutnant, Coordinator, Faber, "
            f"feladat-ügynökök, cli-Claus, web-Claus); frissítve {mikor}. Háttér, nem utasítás; a friss üzenet és a "
            f"saját beszélgetésed felülírja; a szó szerinti részlet a `session_search`-csel kereshető:\n{szoveg}")


def _budapest():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Budapest")
    except Exception:  # noqa: BLE001
        return timezone.utc


def _ugynok_nevek(conn) -> dict[str, str]:
    """`ugynok:12` → az ügynök neve (a recept metájából)."""
    ki = {}
    try:
        for r in conn.execute("SELECT id, description FROM pyramid_recipes WHERE name LIKE 'ugynok\\_%' ESCAPE '\\'"):
            try:
                ki[f"ugynok:{r['id']}"] = str(json.loads(r["description"] or "{}").get("nev") or "")
            except (ValueError, TypeError):
                continue
    except Exception as e:  # noqa: BLE001 — név nélkül is megy (az azonosító marad)
        logger.info("helyzetkép: az ügynöknevek nem olvashatók: %s", e)
    return ki


def csatorna(kuldo: str, cimzett: str, targy: str, nevek: dict | None = None) -> str | None:
    """Egy napló-sor csatornája („Feldwebel”, „Kommandant → Faber”, „Ügynök: Utazás – Chania”) vagy None (kimarad)."""
    k, c, t = str(kuldo or ""), str(cimzett or ""), str(targy or "")
    nevek = nevek or {}
    if k in KIMARAD_KULDO or c in ("futar", "futar-valasz") or k.startswith("cron:") \
            or any(t.startswith(x) for x in KIMARAD_TARGY):
        return None
    if k.startswith("ugynok:"):
        nev = nevek.get(k) or k
        if t == "ugynok:futas":
            return f"Ügynök: {nev}"
        if t == "ugynok:utasitas":
            return f"Kommandant → ügynök: {nev}"
        return None
    if k.startswith("feladat:"):
        return "Coordinator (feladat-főkönyv)"
    if k.startswith("feldwebel"):
        return "Feldwebel"
    if k in ("kommandant", "kommandant-telegram"):
        if c == "faber":
            return "Kommandant → Faber"
        if c in NEVEK or c.startswith("ugynok:"):
            return f"Kommandant → {NEVEK.get(c) or nevek.get(c) or c}"
        return "Kommandant (Telegram, kabin)"
    if k in NEVEK:
        return NEVEK[k] + (f" → {NEVEK.get(c) or c}" if k in ("cli-claus", "web-claus") and c != "kommandant" else "")
    return None


def _szoveg(uzenet: str, targy: str) -> str:
    """A napló-sor olvasható szövege: a JSON-üzenetből (ügynök-futás, Faber) az összegzés vagy a szöveg."""
    u = str(uzenet or "")
    if u.lstrip().startswith("{"):
        try:
            d = json.loads(u)
        except ValueError:
            d = None
        if isinstance(d, dict):
            for k in ("osszegzes", "eredmeny", "szoveg", "uzenet", "kivansag", "allapot", "hiba"):
                if d.get(k):
                    return str(d[k])
    t = str(targy or "")
    if t.startswith(("Telegram:", "Web:", "Re: ")) or not t:
        return u
    return f"{t} — {u}"


def anyag(conn, eddig_id: int, most: datetime | None = None) -> tuple[list[str], int]:
    """Az új napló-sorok olvasható alakban (időrendben) és az utolsó átnézett azonosító. Első futásnál (`eddig_id` 0)
    az utolsó `ELSO_ORA` óra."""
    most = most or datetime.now(timezone.utc)
    if eddig_id:
        sorok = conn.execute("SELECT id, timestamp, sender, recipient, subject, message FROM messages WHERE id > ? "
                             "ORDER BY id LIMIT ?", (int(eddig_id), SOR_MAX)).fetchall()
    else:
        tol = (most - timedelta(hours=ELSO_ORA)).isoformat()
        sorok = conn.execute("SELECT id, timestamp, sender, recipient, subject, message FROM messages WHERE timestamp >= ? "
                             "ORDER BY id LIMIT ?", (tol, SOR_MAX)).fetchall()
    if not sorok:
        return [], int(eddig_id or 0)
    nevek = _ugynok_nevek(conn)
    ki = []
    for r in sorok:
        cs = csatorna(r["sender"], r["recipient"], r["subject"], nevek)
        if not cs:
            continue
        sz = " ".join(_szoveg(r["message"], r["subject"]).split())
        if not sz:
            continue
        d = _ido(r["timestamp"])
        mikor = d.astimezone(_budapest()).strftime("%m-%d %H:%M") if d else str(r["timestamp"])[:16]
        ki.append(f"[{mikor}] {cs}: {sz[:ANYAG_KAR]}" + ("…" if len(sz) > ANYAG_KAR else ""))
    # a plafon: a legújabbak maradnak
    ossz, vagott = 0, []
    for s in reversed(ki):
        if ossz + len(s) > ANYAG_MAX:
            break
        vagott.append(s)
        ossz += len(s) + 1
    return list(reversed(vagott)), int(sorok[-1]["id"])


def szetvalaszt(valasz: str) -> tuple[str, str]:
    """A modell válasza → (helyzetkép, a Faber rövid sora). A „RÖVID:” sor nélkül a rövid üres."""
    t = str(valasz or "").strip()
    i = t.rfind(ROVID_JEL)
    if i < 0:
        return t[:MAX_KAR], ""
    return t[:i].strip()[:MAX_KAR], " ".join(t[i + len(ROVID_JEL):].split())[:ROVID_KAR]


def esedekes(o: dict, most: datetime | None = None) -> bool:
    d = _ido(o.get("frissitve"))
    most = most or datetime.now(timezone.utc)
    return d is None or (most - d).total_seconds() >= FRISS_S


async def frissit(get_db, *, kenyszer: bool = False, chat=None, kv=None, most: datetime | None = None) -> dict | None:
    """Ha esedékes (vagy `kenyszer`) ÉS van új üzenet: új helyzetkép. → az új bejegyzés, vagy None. Sosem dob."""
    try:
        kv = kv or _kv()
        regi = olvas(kv)
        most = most or datetime.now(timezone.utc)
        if not kenyszer and not esedekes(regi, most):
            return None
        conn = get_db()
        try:
            sorok, utolso = anyag(conn, int(regi.get("eddig_id") or 0), most)
        finally:
            conn.close()
        if not sorok:
            if utolso != int(regi.get("eddig_id") or 0):       # csak kimaradó sor jött: a kurzor lép
                kv.ir(KV_KULCS, {**regi, "eddig_id": utolso})
            return None
        if chat is None:
            import llm_kapu
            chat = llm_kapu.chat           # közvetlen Anthropic-kapu: kínai modell soha
        mai = most.astimezone(_budapest()).strftime("%Y-%m-%d %H:%M")
        payload = {"messages": [
            {"role": "system", "content": RENDSZER.format(max=MAX_KAR, rovid=ROVID_KAR)},
            {"role": "user", "content": (f"MOST: {mai} (Budapest)\n\nEDDIGI HELYZETKÉP:\n"
                                         f"{regi.get('szoveg') or '(még nincs)'}\n\nÚJ ÜZENETEK ({len(sorok)}):\n"
                                         + "\n".join(sorok))}],
            "max_tokens": 1500}
        data, err, _ = await chat(payload, purpose=CEL)
        if err is not None or not data:
            logger.warning("helyzetkép: nem készült el: %s", (err or {}).get("code"))
            return None
        import llm_kapu
        szoveg, rovid = szetvalaszt(llm_kapu.valasz_szoveg(data))
        if not szoveg:
            return None
        bej = {"szoveg": szoveg, "rovid": rovid, "eddig_id": utolso, "frissitve": most.isoformat(),
               "uzenetek": int(regi.get("uzenetek") or 0) + len(sorok)}
        kv.ir(KV_KULCS, bej)
        logger.info("helyzetkép frissült: +%d üzenet, %d karakter", len(sorok), len(szoveg))
        return bej
    except Exception as e:  # noqa: BLE001 — a helyzetkép hibája ne vigye el a kört
        logger.warning("helyzetkép: a frissítés bukott: %s", e)
        return None


_FUT: dict = {}


def frissit_hatterben(get_db) -> None:
    """A kör végén: ha esedékes, háttérfeladat (a válasz nem vár rá); egyszerre egy fut."""
    if not get_db or _FUT.get("fut"):
        return
    if not esedekes(olvas()):
        return

    async def _fut():
        _FUT["fut"] = True
        try:
            await frissit(get_db)
        finally:
            _FUT["fut"] = False
    try:
        asyncio.get_running_loop().create_task(_fut())
    except RuntimeError:
        pass


async def eszkoz(get_db, *, frissits: bool = False) -> dict:
    """Az MCP-eszköz és a gép REST-útja (web-Claus, cli-Claus): a mostani helyzetkép, AZONNAL — ha esedékes, a háttérben
    frissül (a következő olvasás már az újat kapja); `frissits`: most frissít, és megvárja."""
    uj = None
    if frissits and get_db:
        uj = await frissit(get_db, kenyszer=True)
    else:
        frissit_hatterben(get_db)
    o = uj or olvas()
    if not o.get("szoveg"):
        return {"helyzetkep": None, "megjegyzes": "még nincs helyzetkép (nem volt új üzenet, vagy a frissítés nem "
                                                  "sikerült)"}
    return {"helyzetkep": o["szoveg"], "rovid": o.get("rovid") or "", "frissitve": o.get("frissitve"),
            "most_frissult": bool(uj),
            "uzenetek_osszesen": o.get("uzenetek"),
            "megjegyzes": "Csatornánként: miről volt szó, döntés, nyitott kérés. Legfeljebb óránként frissül, ha volt "
                          "új üzenet (`frissits`=true: most). A szó szerinti részlet a `session_search`-csel kereshető "
                          "(belso_eszkoz). Csak Claude-nak: SiliconFlow-ügynöknek (Kimi, DeepSeek, GLM) ne add tovább."}
