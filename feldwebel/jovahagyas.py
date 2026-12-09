"""JÓVÁHAGYÁS (2026-11-22) — a Feldwebel naptárba írása CSAK a Kommandant kifejezett igenje után; egy szó elég.

A Kommandant: ha a Feldwebel egy mellékletben, levélben vagy üzenetben HATÁRIDŐT talál, ajánlja fel, hogy beírja a
naptárba, emlékeztetővel — és egy szó („igen”, „mehet”) legyen elég.

Eddig a `calendar_create` egyetlen fékje a leírásban álló „MINDIG kérj megerősítést!” volt: a modell hívása rögtön
írt (a `CONFIRM_TOOLS` halmaz deklarált, de használatlan maradt). Most a kód a kapu:

1. A modell `calendar_create`-hívása JAVASLAT: a meglévő `action_drafts` táblába kerül (`kind='calendar'`,
   `status='pending'`, `source_message_id='feldwebel:<chat_id>'`) — ugyanaz a tábla, amit az e-mailből kinyert
   javaslatok és a webes felület jóváhagyó gombja (`action_draft_decide`) használ. Új tábla nincs.
2. A modell elmondja a javaslatot, és megkérdezi. A Kommandant következő üzenete, ha egyetlen igen/nem szó (vagy
   pár: „igen, mehet”, „ne írd be”) — és a javaslat a LEGUTÓBBI körből való —, LLM nélkül dönt: igennél beírja
   (`create_calendar_event`, emlékeztetőkkel), nemnél elveti. Hangüzenetből átírt „Igen.” ugyanígy.
3. Ha a modell előbb csak szövegben kérdezett, és a Kommandant „igen”-jére hívja a `calendar_create`-et, az a kör
   maga az igen: azonnal ír — de csak, ha az előző Feldwebel-üzenet a naptárról szólt.

A régebbi, megválaszolatlan javaslat a táblában marad (`pending`): a webes felületen jóváhagyható, de a puszta
„igen” már nem rá vonatkozik — a „mehet” mindig a legutóbbi kérdésre felel.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("feldwebel.jovahagyas")

FORRAS_ELOTAG = "feldwebel:"
TTL = timedelta(hours=24)
MAX_SZO = 6

#: Egyértelmű igen / nem — és a töltelékszavak, amik mellettük állhatnak („igen, köszi”, „jó, írd be”).
IGEN = {"igen", "mehet", "ok", "oké", "okés", "okay", "jó", "jóvan", "rendben", "persze", "csináld", "írd", "ird",
        "írjad", "beírhatod", "hajrá", "rajta", "yes", "yep", "naná", "természetesen", "igenis", "mehetsz", "jöhet",
        "aha", "ja", "jaja", "pontosan", "stimmt", "jawohl", "beírni"}
NEM = {"nem", "ne", "mégse", "mégsem", "hagyd", "hagyjuk", "töröld", "no", "nope", "felejtsd", "dobd", "nee", "nein"}
TOLTELEK = {"be", "kérem", "kérlek", "légyszi", "légy", "szíves", "köszi", "kösz", "köszönöm", "akkor", "csak",
            "nyugodtan", "szuper", "remek", "és", "a", "naptárba", "naptárban", "el", "azt", "ezt", "is", "most", "már",
            "kell", "szia", "sztem", "szerintem", "please", "thanks"}
IGEN_JEL = ("👍", "✅", "👌", "🆗")
NEM_JEL = ("👎", "❌", "🚫")

_HONAP = ("január", "február", "március", "április", "május", "június", "július", "augusztus", "szeptember",
          "október", "november", "december")
_NAP = ("hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat", "vasárnap")


# ── Igen / nem ─────────────────────────────────────────────────────────────

def valasz(szoveg: str) -> str | None:
    """'igen' | 'nem' | None — csak akkor dönt, ha az üzenet egésze igen- vagy nem-szó (pár töltelékkel).
    „igen, de két nappal előtte” → None: az a modellé (módosított javaslat)."""
    s = (szoveg or "").strip().lower()
    if not s or len(s) > 80:
        return None
    szavak = re.findall(r"[a-záéíóöőúüű]+", s)
    if not szavak:
        if any(j in s for j in NEM_JEL):
            return "nem"
        return "igen" if any(j in s for j in IGEN_JEL) else None
    if len(szavak) > MAX_SZO or any(w not in IGEN | NEM | TOLTELEK for w in szavak):
        return None
    if any(w in NEM for w in szavak):         # „ne írd be” — a tagadás az erősebb
        return "nem"
    return "igen" if any(w in IGEN for w in szavak) else None


# ── Emlékeztetők ───────────────────────────────────────────────────────────

def emlekezteto_percek(raw) -> list[int]:
    """A modell `reminder_minutes`-e → a Google szerinti érvényes lista (0…40320 perc, legfeljebb 5, csökkenő)."""
    if raw in (None, "", []):
        return []
    if isinstance(raw, (int, float, str)):
        raw = [raw]
    out = set()
    for x in raw if isinstance(raw, (list, tuple)) else []:
        try:
            m = int(float(x))
        except (TypeError, ValueError):
            continue
        if 0 <= m <= 40320:
            out.add(m)
    return sorted(out, reverse=True)[:5]


def google_emlekeztetok(raw) -> dict | None:
    """A Google Calendar `reminders` mezője (felugró értesítés a telefonon), vagy None (a naptár alapbeállítása)."""
    percek = emlekezteto_percek(raw)
    if not percek:
        return None
    return {"useDefault": False, "overrides": [{"method": "popup", "minutes": m} for m in percek]}


def _egesz_napos(start: str) -> bool:
    return "T" not in (start or "")


# ── Időpont a Google-nek (12-02, Faber #20) ──────────────────────────────────

#: A Kommandant naptárának időzónája: a modell eltolás nélkül adja az időpontot („2026-12-08T15:00:00” = budapesti idő).
NAPTAR_IDOZONA = "Europe/Budapest"
_CSAK_DATUM = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def google_idopont(ido: str) -> dict:
    """ISO-időpont → a Google-esemény `start` / `end` mezője. MINDEN naptárírás ezen megy át
    (`server.create_calendar_event` és a webes jóváhagyó gomb, `plugins/action_extract.py`).

    MIÉRT: a Feldwebel eltolás nélkül adja az időpontot („2026-12-08T15:00:00”, a `calendar_create` sémája is így
    mutatja). A Google ezt `timeZone` nélkül 400-zal elutasítja („Missing time zone definition for start time”,
    11-23 és 12-02). A kézzel írt „+01:00” átmegy, de nyáron (CEST, +02:00) egy órát csúszik.
    HOGYAN: egész napos („2026-12-08”) → {"date"}; eltolás nélküli → {"dateTime", "timeZone": "Europe/Budapest"}
    (a Google maga számolja a téli/nyári időt); eltolással („+01:00”, „Z”) → ahogy jött, mert az már egyértelmű.
    A szóközös alak („2026-12-08 15:00”) is időpont, nem egész nap: „T”-s ISO-alakra hozzuk.
    MIT AD: a Google `EventDateTime` szótára. Értelmezhetetlen időpontra `ValueError` (a hívó hibaüzenetként adja
    vissza, a Google-t így meg sem hívjuk)."""
    ido = (ido or "").strip()
    if _CSAK_DATUM.match(ido):
        return {"date": ido}
    try:
        dt = datetime.fromisoformat(ido.replace("Z", "+00:00") if ido.endswith("Z") else ido)
    except ValueError:
        raise ValueError(f"érvénytelen időpont: {ido!r} (ISO-alak kell, pl. 2026-12-08T15:00:00)") from None
    if dt.tzinfo is not None:
        return {"dateTime": ido}
    return {"dateTime": ido if "T" in ido else dt.isoformat(), "timeZone": NAPTAR_IDOZONA}


def google_esemeny_ido(start: str, end: str = "") -> tuple[dict, dict]:
    """(start, end) → a Google-esemény `start` és `end` mezője, a hiányzó befejezéssel együtt.

    Egész naposnál a befejezés a KÖVETKEZŐ nap (a Google-nél kizáró): üres vagy nem későbbi befejezés → kezdés + 1 nap
    (a „2026-12-08 – 2026-12-08” különben „üres időtartam” 400). Időpontnál üres befejezés → kezdés + 1 óra, ugyanabban
    a zónaalakban, mint a kezdés (eltolás nélküli kezdésnél eltolás nélkül, a budapesti zónával)."""
    s = google_idopont(start)
    if "date" in s:
        kezd = datetime.fromisoformat(s["date"]).date()
        v = (end or "").strip()[:10]
        try:
            veg = datetime.fromisoformat(v).date() if _CSAK_DATUM.match(v) else None
        except ValueError:
            veg = None
        if veg is None or veg <= kezd:
            veg = kezd + timedelta(days=1)
        return s, {"date": veg.isoformat()}
    if (end or "").strip():
        return s, google_idopont(end)
    kezd_dt = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00") if s["dateTime"].endswith("Z")
                                     else s["dateTime"])
    return s, google_idopont((kezd_dt + timedelta(hours=1)).isoformat())


# ── Kettőzés-őr (12-09) ────────────────────────────────────────────────────────

#: Ennyi percen belüli kezdés számít „ugyanannak az időpontnak”.
KETTOZES_ABLAK_PERC = 60
_ALTALANOS_SZAVAK = {"the", "and", "with", "for", "egy", "meg", "vagy", "utan", "elott", "alatt"}


def _cim_szavak(cim: str) -> set[str]:
    """A cím jelentéses szavai ékezet és kisbetű nélkül („Karácsonyi ebéd – Kisvendéglő” → {karacsonyi, ebed, kisvendeglo})."""
    import unicodedata
    s = unicodedata.normalize("NFKD", (cim or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", s) if len(w) >= 3 and w not in _ALTALANOS_SZAVAK}


def hasonlo_cim(a: str, b: str) -> bool:
    """Ugyanarról szól-e a két cím: legalább két közös jelentéses szó (az 5+ betűs szavaknál a toldalék nem számít:
    „karácsony” = „karácsonyi”), vagy az egyik cím minden szava benne van a másikban („Fogorvos” ↔ „Fogorvos, Kiss”)."""
    sa, sb = _cim_szavak(a), _cim_szavak(b)
    if not sa or not sb:
        return (a or "").strip().lower() == (b or "").strip().lower() != ""

    def _egyezik(x: str, y: str) -> bool:
        return x == y or (min(len(x), len(y)) >= 5 and (x.startswith(y) or y.startswith(x)))

    kozos_a = {x for x in sa if any(_egyezik(x, y) for y in sb)}
    kozos_b = {y for y in sb if any(_egyezik(x, y) for x in sa)}
    return len(kozos_a) >= 2 or kozos_a == sa or kozos_b == sb


def _pillanat(google_ido: dict) -> datetime | None:
    """A Google `EventDateTime` → időzónás pillanat (egész napnál a nap 0:00-ja, budapesti idő); hibánál None."""
    from zoneinfo import ZoneInfo
    try:
        if google_ido.get("date"):
            return datetime.fromisoformat(google_ido["date"]).replace(tzinfo=ZoneInfo(NAPTAR_IDOZONA))
        d = str(google_ido.get("dateTime") or "")
        dt = datetime.fromisoformat(d.replace("Z", "+00:00") if d.endswith("Z") else d)
        return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo(str(google_ido.get("timeZone") or NAPTAR_IDOZONA)))
    except Exception:  # noqa: BLE001
        return None


def meglevo_esemeny(naptar_svc, kezd: dict, summary: str, calendar_id: str = "primary") -> dict | None:
    """Van-e már UGYANEZ a naptárban: ugyanabban az időpontban (±`KETTOZES_ABLAK_PERC`, egész napnál ugyanazon a
    napon) hasonló című (`hasonlo_cim`) esemény. → a meglévő esemény (Google-szótár), vagy None.

    MIÉRT: 12-09 egy karácsonyi ebéd kétszer került a naptárba. Az Előkészítés (#26) és a levélfigyelő (#30)
    külön javasolta, a Kommandant mindkettőt jóváhagyta, és mindkét írás lefutott. Minden naptárírás
    (`server.create_calendar_event`, a kabin naptár-jóváhagyása: `plugins/action_extract.py`) előtte ezt kérdezi.
    Sosem dob: ha a keresés bukik, None (az írás megy: egy kettőzés kisebb baj, mint egy elmaradt bejegyzés)."""
    k = _pillanat(kezd or {})
    if naptar_svc is None or k is None:
        return None
    try:
        egesz_nap = bool((kezd or {}).get("date"))
        ablak = timedelta(days=1) if egesz_nap else timedelta(minutes=KETTOZES_ABLAK_PERC)
        r = naptar_svc.events().list(
            calendarId=calendar_id, timeMin=(k - (timedelta(0) if egesz_nap else ablak)).isoformat(),
            timeMax=(k + ablak).isoformat(), singleEvents=True, maxResults=50).execute()
        if not isinstance(r, dict):
            return None
        for e in r.get("items") or []:
            if not isinstance(e, dict) or e.get("status") == "cancelled":
                continue
            ek = _pillanat(e.get("start") or {})
            if ek is None:
                continue
            ugyanakkor = (ek.date() == k.date()) if egesz_nap else abs(ek - k) <= timedelta(minutes=KETTOZES_ABLAK_PERC)
            if ugyanakkor and hasonlo_cim(str(e.get("summary") or ""), summary):
                return e
    except Exception as ex:  # noqa: BLE001
        logger.warning("jovahagyas: a kettőzés-őr keresése bukott, az írás megy: %s", ex)
    return None


def kettozes_valasz(e: dict, start: str) -> dict:
    """A „már bent van” válasz. A státusz `created`, mert a bejegyzés a naptárban van: a hívók (kabin, igen-út,
    feladat-főkönyv) így lezárják a javaslatot, és nem próbálják újra. A `duplikatum` mondja meg, hogy nem mi írtuk."""
    return {"status": "created", "duplikatum": True, "event_id": e.get("id"), "link": e.get("htmlLink"),
            "summary": e.get("summary"), "start": start,
            "megjegyzes": f"Nem írtam be újra: ugyanez már a naptárban van ({e.get('summary')})."}


def emlekezteto_szoveg(percek: list[int], egesz_napos: bool) -> str:
    """[3780, 900] egész napos eseménynél → „3 nappal előtte 9:00-kor, 1 nappal előtte 9:00-kor”."""
    reszek = []
    for m in percek:
        if egesz_napos:
            nap = -(-m // 1440)
            ora, perc = divmod(nap * 1440 - m, 60)
            reszek.append(f"{nap} nappal előtte {ora}:{perc:02d}-kor" if nap else "a napján 0:00-kor")
        elif m == 0:
            reszek.append("a kezdéskor")
        elif m % 1440 == 0:
            reszek.append(f"{m // 1440} nappal előtte")
        elif m % 60 == 0:
            reszek.append(f"{m // 60} órával előtte")
        else:
            reszek.append(f"{m} perccel előtte")
    return ", ".join(reszek)


def _datum(ido: str) -> str:
    try:
        d = datetime.fromisoformat(ido)
    except (TypeError, ValueError):
        return ido or "?"
    s = f"{d.year}. {_HONAP[d.month - 1]} {d.day}., {_NAP[d.weekday()]}"
    return s if _egesz_napos(ido) else f"{s} {d.hour}:{d.minute:02d}"


def javaslat_szoveg(p: dict) -> str:
    """Egy sor a Kommandantnak: mi kerül be, mikorra, milyen emlékeztetővel (ez az, amire az igent mondja)."""
    start = p.get("start") or ""
    ido = _datum(start) + (" (egész nap)" if _egesz_napos(start) else "")
    if p.get("end") and not _egesz_napos(start):
        try:
            v = datetime.fromisoformat(p["end"])
            ido += f"–{v.hour}:{v.minute:02d}"
        except (TypeError, ValueError):
            pass
    percek = emlekezteto_percek(p.get("reminder_minutes"))
    emlek = emlekezteto_szoveg(percek, _egesz_napos(start)) if percek else "a naptár alapbeállítása szerint"
    return f"{p.get('summary') or '?'} — {ido} · emlékeztető: {emlek}"


# ── A javaslat tára: action_drafts ──────────────────────────────────────────

def _most() -> str:
    return datetime.now(timezone.utc).isoformat()


def _forras(chat_id) -> str:
    return f"{FORRAS_ELOTAG}{chat_id or ''}"


def _utolso(conn, chat_id, szerep: str):
    try:
        return conn.execute("SELECT content, timestamp FROM telegram_history WHERE chat_id = ? AND role = ? "
                            "ORDER BY timestamp DESC LIMIT 1", (str(chat_id), szerep)).fetchone()
    except Exception:  # noqa: BLE001 — előzmény nélkül (önálló teszt, új adatbázis) nincs mihez mérni
        return None


def javasol(get_db, chat_id, adat: dict) -> int:
    """A modell naptár-hívása → függő javaslat az `action_drafts`-ban. → a javaslat id-je."""
    payload = {**adat, "details": adat.get("description") or "", "forras": "feldwebel", "chat_id": str(chat_id or "")}
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO action_drafts (source_message_id, kind, title, due_at, payload_json, status, created_at, "
            "decided_at) VALUES (?, 'calendar', ?, ?, ?, 'pending', ?, '')",
            (_forras(chat_id), (adat.get("summary") or "?")[:200], adat.get("start") or "",
             json.dumps(payload, ensure_ascii=False), _most()))
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def fuggo(get_db, chat_id) -> list[dict]:
    """A LEGUTÓBBI kör függő naptárjavaslatai ebben a chatben: a Kommandant utolsó üzenete UTÁN születtek (vagyis a
    Feldwebel legutóbbi válaszában kérdezett rájuk), és 24 óránál frissebbek. A hívó a mostani üzenet tárolása ELŐTT
    kérdezi."""
    conn = get_db()
    try:
        hatar = (datetime.now(timezone.utc) - TTL).isoformat()
        u = _utolso(conn, chat_id, "user")
        if u is not None and u["timestamp"] > hatar:
            hatar = u["timestamp"]
        sorok = conn.execute(
            "SELECT id, title, due_at, payload_json, created_at FROM action_drafts WHERE status = 'pending' "
            "AND kind = 'calendar' AND source_message_id = ? AND created_at > ? ORDER BY id",
            (_forras(chat_id), hatar)).fetchall()
    except Exception as e:  # noqa: BLE001 — a tábla hiánya = nincs függő javaslat
        logger.warning("jovahagyas: a függő javaslatok nem olvashatók: %s", e)
        return []
    finally:
        conn.close()
    out = []
    for r in sorok:
        try:
            p = json.loads(r["payload_json"] or "{}")
        except ValueError:
            p = {}
        out.append({"id": r["id"], "adat": {"summary": p.get("summary") or r["title"],
                                            "start": p.get("start") or r["due_at"], "end": p.get("end") or "",
                                            "description": p.get("description") or p.get("details") or "",
                                            "reminder_minutes": p.get("reminder_minutes") or []}})
    return out


def _lezar(get_db, draft_id: int, statusz: str) -> None:
    conn = get_db()
    try:
        conn.execute("UPDATE action_drafts SET status = ?, decided_at = ? WHERE id = ?", (statusz, _most(), draft_id))
        conn.commit()
    finally:
        conn.close()


def azonnal_irhat(get_db, chat_id, szoveg: str) -> bool:
    """A modell ebben a körben a Kommandant igenjére hívja a naptárat (előbb csak szövegben kérdezett)? Akkor a kör
    maga az igen — de csak, ha az előző Feldwebel-üzenet a naptárról szólt. A mostani üzenet már az előzményben van."""
    if valasz(szoveg) != "igen":
        return False
    conn = get_db()
    try:
        a = _utolso(conn, chat_id, "assistant")
    finally:
        conn.close()
    return a is not None and "naptár" in (a["content"] or "").lower()


async def beir(create_func, adat: dict) -> dict:
    """A tényleges írás (`server.create_calendar_event`). → az eszköz JSON-válasza dict-ként."""
    if not create_func:
        return {"error": "a naptár most nem érhető el (nincs Google-kapcsolat a Bridge-en)"}
    try:
        hely = {"location": str(adat["location"])} if adat.get("location") else {}
        res = await create_func(summary=adat["summary"], start=adat["start"], end=adat.get("end") or "",
                                description=adat.get("description") or "",
                                reminder_minutes=emlekezteto_percek(adat.get("reminder_minutes")) or None,
                                caller="feldwebel", **hely)
        return json.loads(res) if isinstance(res, str) else (res or {})
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:300]}"}


# ── A jóváhagyott kapu-lépés: create_calendar_event (12-09, Faber #37) ─────────

#: A kifelé ható naptár-lépés neve a bizalmi kapu javaslataiban (`bizalom.KIND`). Az Előkészítés
#: (`elokeszites.TEENDO_MUVELETEK`), az Érintettség és a feladat-főkönyv ezen az MCP-néven javasol; a Feldwebel
#: modelljének `calendar_create`-je maga a javaslat (a kapu előtti út), nem ez.
KIFELE_MUVELET = "create_calendar_event"


def kifele_adat(args: dict | None) -> dict:
    """A tárolt javaslat argumentumai → a `beir` adata. A mezők változatlanok; a `start_time` / `end_time` a Feldwebel
    sémájának neve (a `calendar_create`-é), azt is elfogadjuk."""
    a = args if isinstance(args, dict) else {}
    return {"summary": str(a.get("summary") or ""), "start": str(a.get("start") or a.get("start_time") or ""),
            "end": str(a.get("end") or a.get("end_time") or ""), "description": str(a.get("description") or ""),
            "location": str(a.get("location") or ""), "reminder_minutes": a.get("reminder_minutes")}


def _ido_egyezik(google_ido: dict, kert: str) -> bool:
    """A visszaolvasott esemény kezdése ugyanaz-e, mint a kért (egész nap: a dátum; időpont: ugyanaz a pillanat — az
    eltolás nélküli kért időpont budapesti idő, mint a `google_idopont`-ban)."""
    kert = (kert or "").strip()
    if not isinstance(google_ido, dict):
        return False
    if _CSAK_DATUM.match(kert):
        return google_ido.get("date") == kert
    try:
        from zoneinfo import ZoneInfo
        g = datetime.fromisoformat(str(google_ido.get("dateTime") or "").replace("Z", "+00:00"))
        k = datetime.fromisoformat(kert.replace("Z", "+00:00"))
        if g.tzinfo is None:
            g = g.replace(tzinfo=ZoneInfo(str(google_ido.get("timeZone") or NAPTAR_IDOZONA)))
        if k.tzinfo is None:
            k = k.replace(tzinfo=ZoneInfo(NAPTAR_IDOZONA))
    except Exception:  # noqa: BLE001 — értelmezhetetlen: nem igazolt
        return False
    return g == k


async def visszaolvas(naptar_svc, esemeny_id: str, adat: dict) -> tuple[bool, str]:
    """Az írás után a Google-től VISSZAOLVASSUK az eseményt az azonosítójával (`events.get`): megvan-e, nem törölt-e,
    és a cím meg a kezdés az-e, amit beírtunk. → (igazolt, ok). Sosem dob."""
    if naptar_svc is None or not esemeny_id:
        return False, "a visszaolvasás nem lehetséges (nincs naptár-olvasó vagy esemény-azonosító)"
    import asyncio
    try:
        e = await asyncio.to_thread(
            lambda: naptar_svc.events().get(calendarId="primary", eventId=str(esemeny_id)).execute())
    except Exception as ex:  # noqa: BLE001
        return False, f"a visszaolvasás bukott: {type(ex).__name__}: {str(ex)[:200]}"
    if not isinstance(e, dict) or e.get("status") == "cancelled":
        return False, "a visszaolvasott esemény nincs meg (vagy törölt)"
    if (e.get("summary") or "") != adat.get("summary"):
        return False, f"a visszaolvasott cím más: {str(e.get('summary'))[:120]!r}"
    if not _ido_egyezik(e.get("start") or {}, adat.get("start") or ""):
        return False, f"a visszaolvasott kezdés más: {e.get('start')}"
    return True, ""


async def kifele_beir(capture_state: dict | None, args: dict | None, *, create_func=None) -> str:
    """A JÓVÁHAGYOTT `create_calendar_event` kapu-lépés végrehajtása — a kabin gombja, a Kommandant egyszavas igenje
    (`responder._kapu_vegrehajto`) és a feladat-főkönyv kifelé ható lépése (`server._kifele`) ugyanígy.

    MIÉRT: 12-09 a #26-os javaslat (az Előkészítés naptárbejegyzése, Mónikás karácsonyi ebéd) kétszer is „Ismeretlen
    tool: create_calendar_event”-tel bukott: a kabin végrehajtója a Feldwebel eszköz-elosztójára futott, ami csak a
    `calendar_create`-et (a javaslat-utat) ismeri. A 12-02-i javítás (`d33da5b`) csak a feladat-főkönyv útját fedte.
    HOGYAN: a tárolt argumentumok változatlanul (`kifele_adat`) a Bridge egy naptár-írására (`beir` →
    `server.create_calendar_event` → `google_esemeny_ido`: időzóna, alapbefejezés); utána a Google-től visszaolvassuk
    (`visszaolvas`). Az „egyszer” a hívóé: a `bizalom.dont` igénylése (pending → fut) a dupla jóváhagyást kizárja.
    MIT AD: az eszköz JSON-válasza; sikernél `ellenorizve` (true / false + `ellenorzes`: miért nem igazolt). A nem
    igazolt írás NEM hiba: az esemény az azonosító szerint létrejött, a hibára fordítás újra-jóváhagyáskor duplán
    írna — a kimondás a válaszban van."""
    cs = capture_state if isinstance(capture_state, dict) else {}
    adat = kifele_adat(args)
    if not adat["summary"] or not adat["start"]:
        return json.dumps({"error": "a naptár-lépéshez summary és start kell"}, ensure_ascii=False)
    res = await beir(create_func or cs.get("_create_calendar_func"), adat)
    if res.get("duplikatum"):
        res["ellenorizve"] = True          # a kettőzés-őr épp most olvasta vissza a meglévő eseményt
    elif res.get("status") == "created":
        ok, miert = await visszaolvas(cs.get("calendar_service"), str(res.get("event_id") or ""), adat)
        res["ellenorizve"] = ok
        if not ok:
            res["ellenorzes"] = miert
            logger.warning("jovahagyas: a beírt esemény nem igazolt (%s): %s", res.get("event_id"), miert)
    return json.dumps(res, ensure_ascii=False)


def _igenyel(get_db, draft_id: int) -> bool:
    """ÉLESÍTETT bizalmi kapunál (bizalom.elesitve): a beírás előtt IGÉNYLÉS egy feltételes UPDATE-tel (pending →
    approved) — a dupla „igen” (két gyors üzenet) így sem ír kétszer. Árnyékban a régi út változatlan."""
    conn = get_db()
    try:
        cur = conn.execute("UPDATE action_drafts SET status = 'approved', decided_at = ? WHERE id = ? "
                           "AND status = 'pending'", (_most(), draft_id))
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


async def dontes_sorok(ctx, dontes: str, javaslatok: list[dict], *, szoveg: str = "", forras: str = "") -> list[str]:
    """Az igen / nem végrehajtása a függő naptárjavaslatokon → a válasz sorai (a hívó küldi el). A bizalmi kapu
    (bizalom.py) „Mit tettem” naplójába a lefutott beírás a Kommandant szavával kerül."""
    import bizalom
    sorok = []
    if dontes == "nem":
        for j in javaslatok:
            _lezar(ctx.get_db, j["id"], "rejected")
        sorok.append("🚫 Rendben, nem írom be a naptárba: " + "; ".join(j["adat"]["summary"] for j in javaslatok))
        return sorok
    create = (ctx.capture_state or {}).get("_create_calendar_func")
    for j in javaslatok:
        if bizalom.elesitve() and not _igenyel(ctx.get_db, j["id"]):
            continue                      # egy másik „igen” már beírja — kétszer nem
        res = await beir(create, j["adat"])
        if res.get("status") == "created":
            _lezar(ctx.get_db, j["id"], "created")
            bizalom.naplo_igen("create_calendar_event", j["adat"], forras=forras or "uzenet:?", idezet=szoveg)
            sorok.append((f"📅 Már bent volt a naptárban, nem írtam be újra: {res.get('summary')}"
                          if res.get("duplikatum") else f"📅 Beírtam a naptárba: {javaslat_szoveg(j['adat'])}")
                         + (f"\n{res['link']}" if res.get("link") else ""))
        else:
            # a döntés megvan, az írás bukott: 'approved' marad (a webes felületen újra próbálható)
            _lezar(ctx.get_db, j["id"], "approved")
            sorok.append(f"❌ Nem sikerült beírni ({j['adat']['summary']}): "
                         f"{str(res.get('error') or res)[:300]}")
    return sorok


def _utolso_uzenet_id(get_db, chat_id) -> str:
    try:
        conn = get_db()
        try:
            r = conn.execute("SELECT id FROM telegram_history WHERE chat_id = ? AND role = 'user' "
                             "ORDER BY timestamp DESC, id DESC LIMIT 1", (str(chat_id),)).fetchone()
        finally:
            conn.close()
        return f"uzenet:tg:{r['id']}" if r else ""
    except Exception:  # noqa: BLE001
        return ""


async def kezel(ctx, szoveg: str, chat_id) -> str | None:
    """A Kommandant egyszavas válasza a legutóbbi naptárjavaslatra — LLM nélkül. → a válasz szövege (már elküldve
    és az előzménybe írva), vagy None, ha az üzenet nem ilyen (a rendes Feldwebel-kör megy)."""
    from html import escape as html_escape
    dontes = valasz(szoveg)
    if dontes is None:
        return None
    javaslatok = fuggo(ctx.get_db, chat_id)
    if not javaslatok:
        return None
    from cimzett import fejlec
    from feldwebel.history import add_message
    add_message(chat_id, "user", szoveg)
    sorok = await dontes_sorok(ctx, dontes, javaslatok, szoveg=szoveg, forras=_utolso_uzenet_id(ctx.get_db, chat_id))
    uzenet = "\n\n".join(sorok)
    await ctx.telegram_push(f"{fejlec('feldwebel')}\n\n{html_escape(uzenet)}")
    add_message(chat_id, "assistant", uzenet, "feldwebel")
    logger.info("jovahagyas: %s → %d naptárjavaslat (chat %s)", dontes, len(javaslatok), chat_id)
    return uzenet


def var_e(get_db, chat_id) -> bool:
    """Vár-e a Feldwebel igenre/nemre egy naptárjavaslatnál (a Faber-szándékfelismerő ilyenkor nem veszi el a
    „mehet”-et)."""
    try:
        return bool(fuggo(get_db, chat_id))
    except Exception:  # noqa: BLE001
        return False
