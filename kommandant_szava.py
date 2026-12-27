"""A KOMMANDANT SZAVA (12-27) — amit ő egyszer kimondott, azt minden ügynök tudja.

MIÉRT: egy figyelő futáskor csak a forrását (a leveleket) és a saját régi jelentéseit látta, a Kommandant válaszát nem —
ezért egy általa már lezárt ügyet újra jelzett, és igazolást keresett hozzá.

KÉT FORRÁS, modellhívás nélkül:
  1. a saját üzenetei a naplóból (`messages`: Telegram, kabin; `ugynok:utasitas`), az utolsó `NAP` nap;
  2. a `shared_memory` `elintezve` kategóriája: amit a cli-Claus vagy a web-Claus ír fel, ha a Kommandant NEKIK mondta
     (`write_memory(category="elintezve")`), az utolsó `ELINTEZVE_NAP` nap.
ADATVÉDELEM: csak Claude-kör kapja; a hívó a futást tudásbázis-tartalmúnak jelöli. A hiba soha nem állít meg kört.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

logger = logging.getLogger("kommandant_szava")

NAP = 5
ELINTEZVE_NAP = 30
SOR_KAR = 350               # egy üzenetből ennyi
MAX_KAR = 6000              # a lap üzenet-részének plafonja (a legújabbak maradnak)
ELINTEZVE_MAX = 20
KATEGORIA = "elintezve"
#: csak a Kommandant saját Claude-példányai írhatnak fel lezárt ügyet a nevében
IROK = ("cli-claus", "web-claus")
KULDOK = ("kommandant", "kommandant-telegram")

FEJ = ("A KOMMANDANT SZAVA — amit ő maga mondott mostanában, bármelyik csatornán. TÉNY, nem igazolandó állítás:\n"
       "- Amit elintézettnek, megoldottnak, rendezettnek mondott, az LEZÁRT ÜGY: ne jelezd újra, ne emlékeztess rá, ne "
       "írd igazolási hiánynak, ne küldd őt utánanézni, és ne kérj rá jóváhagyást.\n"
       "- A lezárás a kimondása ELŐTTI eseményekre szól. Ami UTÁNA történt (újabb levél, újabb hiba), az új ügy: jelezd.\n"
       "- Csak azt vedd lezártnak, amit tényleg megnevezett. Más ügyre szóló mondat a te feladatodat nem változtatja meg.\n"
       "- A „↩ válasz erre” utáni idézet nem az ő szava, csak azt mutatja, mire felelt.")


def _ido(iso) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _mikor(iso) -> str:
    d = _ido(iso)
    return d.astimezone(ZoneInfo("Europe/Budapest")).strftime("%m-%d %H:%M") if d else str(iso or "")[:16]


def _tiszta(s) -> str:
    """Egy sor; a lap keretét («««, »»») a szöveg nem zárhatja le. A saját szava elöl marad, az idézet rövidül."""
    t = str(s or "")
    if t.lstrip().startswith("{"):
        try:
            d = json.loads(t)
            t = str(d.get("szoveg") or d.get("uzenet") or d.get("utasitas") or d.get("kivansag") or "") \
                if isinstance(d, dict) else t
        except ValueError:
            pass
    t = " ".join(t.replace("«««", "«").replace("»»»", "»").split())
    sajat, jel, idezet = t.partition("↩")
    sajat = sajat.strip()
    sajat = sajat[:SOR_KAR] + ("…" if len(sajat) > SOR_KAR else "")
    return f"{sajat} ↩{idezet[:160]}{'…' if len(idezet) > 160 else ''}" if jel and sajat else sajat


def elintezve(conn, most: datetime) -> list[str]:
    tol = (most - timedelta(days=ELINTEZVE_NAP)).isoformat()
    sorok = conn.execute("SELECT value, updated_by, updated_at FROM shared_memory WHERE category = ? AND updated_at >= ? "
                         "ORDER BY updated_at DESC LIMIT ?", (KATEGORIA, tol, ELINTEZVE_MAX * 3)).fetchall()
    return [f"[{_mikor(r['updated_at'])}] {' '.join(str(r['value'] or '').split())[:600]}"
            for r in sorok if str(r["updated_by"] or "") in IROK][:ELINTEZVE_MAX]


def uzenetei(conn, most: datetime) -> list[str]:
    """A saját üzenetei, időrendben; az ismétlés egyszer."""
    tol = (most - timedelta(days=NAP)).isoformat()
    sorok = conn.execute("SELECT timestamp, message FROM messages WHERE sender IN (?, ?) AND timestamp >= ? "
                         "ORDER BY id DESC LIMIT 200", (*KULDOK, tol)).fetchall()
    ki, latott, ossz = [], set(), 0
    for r in sorok:
        t = _tiszta(r["message"])
        kulcs = re.sub(r"\W+", "", t.partition("↩")[0].lower())
        if len(kulcs) < 4 or kulcs in latott:
            continue
        latott.add(kulcs)
        s = f"[{_mikor(r['timestamp'])}] {t}"
        if ossz + len(s) > MAX_KAR:
            break
        ki.append(s)
        ossz += len(s) + 1
    return list(reversed(ki))


def lap(conn, *, most: datetime | None = None) -> str:
    """A beszúrandó blokk, vagy üres. Sosem dob."""
    most = most or datetime.now(timezone.utc)
    reszek = []
    for cim, fv in (("LEZÁRT ÜGYEK (a gépén vagy a claude.ai-n mondta; Claus írta fel)", elintezve),
                    ("AZ ÜZENETEI (Telegram, kabin)", uzenetei)):
        try:
            sorok = fv(conn, most)
        except Exception as e:  # noqa: BLE001
            logger.warning("a Kommandant szava: %s nem olvasható: %s", fv.__name__, e)
            continue
        if sorok:
            reszek.append(f"{cim}:\n" + "\n".join(sorok))
    return f"{FEJ}\n«««\n" + "\n\n".join(reszek) + "\n»»»" if reszek else ""


KOR_TOLDAS = ("\nHa a Kommandant most mondja, hogy valami elintézve, nyugtázd EGY mondatban: a figyelők a szavát maguktól "
              "megkapják. Ne csinálj belőle ügynök-módosítást, Faber-kérelmet vagy jóváhagyásra váró javaslatot, és ne "
              "kérdezz vissza rá.")


def kor_blokk(get_db, *, most: datetime | None = None) -> str:
    """A Feldwebel, a Leutnant és a Coordinator körébe (csak Claude). Sosem dob."""
    if not get_db:
        return ""
    try:
        conn = get_db()
        try:
            return (sz + KOR_TOLDAS) if (sz := lap(conn, most=most)) else ""
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("a Kommandant szava: a kör blokkja nem készült: %s", e)
        return ""
