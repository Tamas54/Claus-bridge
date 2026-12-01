"""
Conversation history for Telegram ↔ DeepSeek sessions.
Stores last N messages per chat_id for context injection.
"""

import html
import logging
import re
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("feldwebel.history")

# ══ PROAKTÍV ÜZENETEK (2026-11-30) ══════════════════════════════════════════════════════════════════════════════
# A Kommandant 11-30-án a „Piac-eltérés — heti fitnesz” jelentésre visszakérdezett („FITNESZ?”), de a Feldwebel nem
# látta, mire: amit a Bridge MAGÁTÓL küld a Telegramra (ütemezett jelentés, jelzés, figyelő), az nem került az
# előzménybe. Most minden ilyen üzenet egy KÖZPONTI úton ide kerül (`server._proaktiv_elozmenybe` → `proaktiv_hozzaad`),
# `proaktiv/<feladó>` jellel, alapból CSAK-CLAUDE (`futar_kliens.CLAUDE_CSAK_JEL`: SiliconFlow-modell nem látja); a
# nyilvános adatot (piac, közlés) a küldője jelöli ki. A meglévő saját előzmény-írók (Nachtschicht, tanuló, reggeli
# nyitó, feladat-ügynök, feladat-főkönyv) változatlanok: ha ugyanazt a szöveget rövid időn belül ők is beírják, az
# egy sor marad (az ő jelükkel).
PROAKTIV_ELOTAG = "proaktiv/"
#: egy proaktív üzenetből ennyi karakter kerül az előzménybe (a következő kör ára miatt)
PROAKTIV_KAR = 2000
#: ennyi másodpercen belül ugyanaz a szöveg egy sor (a központi út és a saját előzmény-író között)
DUPLA_ABLAK_S = 180

# ══ VÉGREHAJTOTT LÉPÉSEK (2026-11-30) ═══════════════════════════════════════════════════════════════════════════
# A Leutnant 10:55-kor `update_task`-kal átírta a #13-at, 10:56-kor letagadta („Ennek nincs nyoma … nincs is ilyen
# eszközöm … kérdezd meg a Fabert”). Az előzményben csak a válasz szövege volt, a lefutott eszközhívás nem. Most a kör
# SIKERES író / kifelé ható lépései a válasz mögé kerülnek ezzel a jellel; a modell a következő körben külön
# rendszer-jegyzetként látja őket (`lepesek_szetvalaszt`). A Telegramra és a kabinba nem mennek (zaj nélkül).
LEPES_JEL = "\n\n⟦VÉGREHAJTOTT LÉPÉSEK⟧\n"
LEPES_MAX = 6
LEPES_KAR = 220


def lepesek_blokk(lepesek: list[str]) -> str:
    """A kör végrehajtott lépései az előzmény-sor végére (üres listára üres szöveg)."""
    sorok = [f"- {str(x)[:LEPES_KAR]}" for x in (lepesek or []) if str(x or "").strip()][:LEPES_MAX]
    return (LEPES_JEL + "\n".join(sorok)) if sorok else ""


def lepesek_szetvalaszt(tartalom) -> tuple[str, str]:
    """(a válasz szövege, a végrehajtott lépések sorai). A régi sorokban nincs jel: (tartalom, "")."""
    s = str(tartalom or "")
    if LEPES_JEL not in s:
        return s, ""
    szoveg, _, lepesek = s.partition(LEPES_JEL)
    return szoveg, lepesek.strip()


def proaktiv(agent_id) -> bool:
    return str(agent_id or "").startswith(PROAKTIV_ELOTAG)


def _norm(s) -> str:
    s = html.unescape(re.sub(r"<[^>]{1,200}>", " ", str(s or "")))
    return " ".join(s.lower().split())


def ugyanaz(a, b) -> bool:
    """Ugyanaz az üzenet-e (a HTML-es Telegram-szöveg és a sima előzmény-szöveg között): az egyik eleje benne van a
    másikban, vagy a szókészletük nagyrészt közös."""
    x, y = _norm(a), _norm(b)
    if not x or not y:
        return False
    k = min(len(x), len(y), 200)
    if x[:k] in y or y[:k] in x:
        return True
    sx, sy = set(x[:2000].split()), set(y[:2000].split())
    return len(sx & sy) >= 0.6 * max(1, min(len(sx), len(sy))) and len(sx & sy) >= 8


def _friss(ts, most: datetime) -> bool:
    try:
        t = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return False
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return most - t <= timedelta(seconds=DUPLA_ABLAK_S)


def proaktiv_hozzaad(chat_id: str, szoveg: str, felado: str = "bridge", *, csak_claude: bool = True) -> bool:
    """A Bridge proaktív üzenete a Feldwebel-előzménybe (HTML nélkül, legfeljebb `PROAKTIV_KAR` karakter). Ha ugyanezt
    a szöveget az elmúlt percekben egy saját előzmény-író már beírta, nem ír újra. → beírta-e. Hibánál kivételt dob (a
    hívó elnyeli)."""
    tiszta = html.unescape(re.sub(r"<[^>]{1,200}>", "", str(szoveg or ""))).strip()
    if not tiszta:
        return False
    if len(tiszta) > PROAKTIV_KAR:
        tiszta = tiszta[:PROAKTIV_KAR].rstrip() + " … (rövidítve; a teljes szöveg a Telegramon ment ki)"
    import futar_kliens
    from feldwebel import get_ctx
    most = datetime.now(timezone.utc)
    conn = get_ctx().get_db()
    try:
        for r in conn.execute("SELECT content, timestamp FROM telegram_history WHERE chat_id = ? AND role = 'assistant' "
                              "ORDER BY timestamp DESC, id DESC LIMIT 3", (str(chat_id),)).fetchall():
            if _friss(r["timestamp"], most) and ugyanaz(r["content"], tiszta):
                return False
        # 12-01 (Faber #16): a hívási láncból kitalált küldő `modul.fuggveny` alakú (forras_cimke.kitalal) — a pont marad
        jel = PROAKTIV_ELOTAG + (re.sub(r"[^a-z0-9_.-]", "", str(felado or "bridge").lower())[:80] or "bridge")
        conn.execute("INSERT INTO telegram_history (chat_id, role, agent_id, content, timestamp) VALUES (?, ?, ?, ?, ?)",
                     (str(chat_id), "assistant", jel + (futar_kliens.CLAUDE_CSAK_JEL if csak_claude else ""), tiszta,
                      most.isoformat()))
        conn.commit()
        return True
    finally:
        conn.close()


def _proaktiv_felulir(conn, chat_id: str, content: str, agent_id: str) -> bool:
    """A saját előzmény-író (Nachtschicht, tanuló, reggeli nyitó…) a központi út UTÁN ír: a friss, egyező proaktív sor
    az ő szövegét és jelét kapja (egy sor marad, a pontosabb jellel). → átírta-e."""
    most = datetime.now(timezone.utc)
    r = conn.execute("SELECT id, role, agent_id, content, timestamp FROM telegram_history WHERE chat_id = ? "
                     "ORDER BY timestamp DESC, id DESC LIMIT 1", (str(chat_id),)).fetchone()
    if r is None or r["role"] != "assistant" or not proaktiv(r["agent_id"]) or not _friss(r["timestamp"], most) \
            or not ugyanaz(r["content"], content):
        return False
    conn.execute("UPDATE telegram_history SET content = ?, agent_id = ? WHERE id = ?", (content, agent_id, r["id"]))
    conn.commit()
    return True


def ensure_history_table(get_db_func):
    """Create telegram_history table if not exists."""
    conn = get_db_func()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS telegram_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            role TEXT NOT NULL,
            agent_id TEXT DEFAULT 'deepseek',
            content TEXT NOT NULL,
            timestamp TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tghist_chat
            ON telegram_history(chat_id, timestamp DESC);
    """)
    conn.commit()
    conn.close()
    logger.info("telegram_history table ensured")


def add_message(chat_id: str, role: str, content: str, agent_id: str = "deepseek"):
    """Store a message in conversation history."""
    from feldwebel import get_ctx
    conn = get_ctx().get_db()
    try:
        if role == "assistant" and not proaktiv(agent_id):
            try:
                if _proaktiv_felulir(conn, chat_id, content, agent_id):
                    return
            except Exception as e:  # noqa: BLE001 — az összevonás hibája ne vigye el az írást
                logger.debug("history: a proaktív sor nem vonható össze: %s", e)
        conn.execute(
            "INSERT INTO telegram_history (chat_id, role, agent_id, content, timestamp) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(chat_id), role, agent_id, content,
             datetime.now(timezone.utc).isoformat())
        )
        conn.commit()
    finally:
        conn.close()


def get_history(chat_id: str, limit: int = 8) -> list:
    """
    Return last `limit` messages for chat_id, oldest first.
    Returns list of {"role": "user"|"assistant", "content": "...", "agent_id": "...", "timestamp": "..."}
    (a `timestamp` a stratégiai folytatáshoz kell — strategiai.elozo_strategiai)
    """
    from feldwebel import get_ctx
    conn = get_ctx().get_db()
    rows = conn.execute(
        "SELECT role, content, agent_id, timestamp FROM telegram_history "
        "WHERE chat_id = ? ORDER BY timestamp DESC LIMIT ?",
        (str(chat_id), limit)
    ).fetchall()
    conn.close()
    # Reverse to get chronological order (oldest first)
    return [{"role": r["role"], "content": r["content"], "agent_id": r["agent_id"], "timestamp": r["timestamp"]}
            for r in reversed(rows)]


def clear_history(chat_id: str):
    """Clear all conversation history for a chat."""
    from feldwebel import get_ctx
    conn = get_ctx().get_db()
    conn.execute("DELETE FROM telegram_history WHERE chat_id = ?", (str(chat_id),))
    conn.commit()
    conn.close()
    logger.info("History cleared for chat %s", chat_id)


def trim_history(chat_id: str, max_entries: int = 30, *, bridge_megtart: int | None = None):
    """Delete oldest entries beyond max_entries for a chat.

    12-01 (Faber #16): a Bridge SAJÁT soraiból (proaktív üzenet, Nachtschicht, tanuló, feladat, reggeli nyitó) a
    legutóbbi `bridge_megtart` (alap: `forras_cimke.MEGTART`) is megmarad — ez a kimenő üzenetek naplója, a `forraskod`
    keresi (`forras_cimke.naplo_keres`). A Feldwebel ablaka (`get_history`, a legutóbbi sorok) ettől nem nő."""
    import forras_cimke
    from feldwebel import get_ctx
    megtart = forras_cimke.MEGTART if bridge_megtart is None else max(0, int(bridge_megtart))
    feltetel, param = forras_cimke.sql_feltetel()
    conn = get_ctx().get_db()
    conn.execute(
        "DELETE FROM telegram_history WHERE chat_id = ? AND id NOT IN "
        "(SELECT id FROM telegram_history WHERE chat_id = ? "
        "ORDER BY timestamp DESC LIMIT ?) AND id NOT IN "
        f"(SELECT id FROM telegram_history WHERE chat_id = ? AND role = 'assistant' AND {feltetel} "
        "ORDER BY timestamp DESC LIMIT ?)",
        (str(chat_id), str(chat_id), max_entries, str(chat_id), *param, megtart)
    )
    conn.commit()
    conn.close()
