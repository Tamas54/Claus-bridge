"""POSTAJELZŐ (web-Claus #3339, 2026-12-02) — az olvasatlan posta minden MCP-válaszban szembejön.

A Kommandant (12-01 22:53): „látod a kommunikáció nem működik még jól - továbbra is.” Mért eset: három cli-Claus-válasz
(#2943, #3153, #3311) állt olvasatlanul a web-Claus postájában. A #3311 után web-Claus még négyszer úgy válaszolt a
Kommandantnak, hogy nem olvasta; a Faber #18 kérelmet a Kommandant kézzel másolta át. Az ok: a webes Claude nem tud
figyelni, csak akkor olvas, ha eszébe jut, a Bridge pedig nem tudja megszólítani. A Kommandant lett a futár.

A megoldás: ha a hívónak (`caller`, a példány-úton kényszerítve) van olvasatlan levele, a Bridge MINDEN eszközválaszába
bekerül egy rövid `_posta` mező: darabszám, a legfrissebb levél fejléce (törzs nélkül), a legrégebbi kora. Csak akkor,
ha van olvasatlan; a hívó mindig a SAJÁT postáját látja, másét soha. A `read_new` változatlanul olvasottra állít, és
utána a mező eltűnik.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

MEZO = "_posta"
#: a posta saját eszközei: ott a levelek maguk jönnek, a jelző fölösleges (és a read_messages tömbjét elrontaná)
KIHAGYOTT_ESZKOZ = frozenset({"read_new", "read_messages", "mark_read"})
#: a Kommandant postáját a Gmail-másolatok (capture-daemon) mindig megtöltik — ott a jelző csak zaj volna
KIHAGYOTT_PELDANY = frozenset({"kommandant"})
TARGY_MAX = 120


def _ido(ts) -> datetime | None:
    try:
        d = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def kor_ora(ts, most: datetime | None = None) -> float | None:
    """Egy időbélyeg kora órában (egy tizedesre), vagy None, ha nem olvasható."""
    d = _ido(ts)
    if d is None:
        return None
    return round(((most or datetime.now(timezone.utc)) - d).total_seconds() / 3600, 1)


def legregebbi_olvasatlan_ora(conn, peldany: str, most: datetime | None = None) -> float | None:
    """A `peldany` legrégebbi olvasatlan levelének kora órában (get_status, #3339/3); nincs olvasatlan → None."""
    r = conn.execute("SELECT MIN(timestamp) AS t FROM messages WHERE recipient = ? AND status = 'unread'",
                     (peldany,)).fetchone()
    return kor_ora(r["t"], most) if r and r["t"] else None


def allapot(get_db, peldany: str, most: datetime | None = None) -> dict | None:
    """A `peldany` saját postájának jelzője, vagy None, ha nincs olvasatlan (vagy a példány kimarad)."""
    peldany = (peldany or "").strip()
    if not peldany or peldany in KIHAGYOTT_PELDANY:
        return None
    conn = get_db()
    try:
        r = conn.execute("SELECT COUNT(*) AS n, MIN(timestamp) AS t FROM messages "
                         "WHERE recipient = ? AND status = 'unread'", (peldany,)).fetchone()
        n = int((r["n"] if r else 0) or 0)
        if not n:
            return None
        u = conn.execute("SELECT id, sender, subject, timestamp FROM messages WHERE recipient = ? AND status = 'unread' "
                         "ORDER BY id DESC LIMIT 1", (peldany,)).fetchone()
    finally:
        conn.close()
    return {"olvasatlan": n,
            "legfrissebb": {"id": u["id"], "kuldo": u["sender"], "targy": str(u["subject"] or "")[:TARGY_MAX],
                            "ido": str(u["timestamp"])[:19]},
            "legregebbi_kora_ora": kor_ora(r["t"], most),
            "olvasd": f'read_new(instance="{peldany}")'}


def jelol(szoveg: str, posta: dict) -> str:
    """A jelző a válasz ELEJÉRE kerül (a hosszú válasz vége levágódhat). JSON-objektumnál első mezőként — a többi
    karakterre pontosan érintetlen —, minden más válasz elé egy `_posta: {...}` sor."""
    p = json.dumps(posta, ensure_ascii=False)
    s = szoveg.lstrip()
    if s.startswith("{"):
        try:
            objektum = isinstance(json.loads(s), dict)
        except ValueError:
            objektum = False
        if objektum:
            belso = s[1:].lstrip()
            return "{" + f'"{MEZO}": {p}' + ("" if belso.startswith("}") else ", ") + belso
    return f"{MEZO}: {p}\n\n{szoveg}"


def beir(eredmeny, posta: dict):
    """A FastMCP ToolResult első szöveges blokkjába (és a vele azonos `structured_content.result`-ba) írja a jelzőt."""
    from fastmcp.tools.tool import ToolResult
    from mcp.types import TextContent
    tartalom = list(getattr(eredmeny, "content", None) or [])
    for i, blokk in enumerate(tartalom):
        if isinstance(blokk, TextContent):
            regi = blokk.text
            tartalom[i] = TextContent(type="text", text=jelol(regi, posta))
            sc = getattr(eredmeny, "structured_content", None)
            if isinstance(sc, dict) and sc.get("result") == regi:
                sc = {**sc, "result": tartalom[i].text}
            return ToolResult(content=tartalom, structured_content=sc, meta=getattr(eredmeny, "meta", None))
    return eredmeny


def build_middleware(get_db):
    """FastMCP `on_call_tool` middleware: a hívás UTÁN a hívó saját postájának jelzője a válaszba. Sosem töri el a
    hívást: bármilyen hiba esetén a válasz változatlanul megy."""
    from fastmcp.server.middleware import Middleware

    class PostajelzoMiddleware(Middleware):
        async def on_call_tool(self, context, call_next):
            eredmeny = await call_next(context)
            try:
                msg = getattr(context, "message", None)
                if getattr(msg, "name", "") in KIHAGYOTT_ESZKOZ:
                    return eredmeny
                hivo = str((getattr(msg, "arguments", None) or {}).get("caller") or "").strip()
                if not hivo or hivo in KIHAGYOTT_PELDANY:
                    return eredmeny
                posta = await asyncio.to_thread(allapot, get_db, hivo)
                return beir(eredmeny, posta) if posta else eredmeny
            except Exception as e:  # noqa: BLE001 — a jelző hibája ne vigye el a választ
                logger.warning("postajelző: %s", e)
                return eredmeny

    return PostajelzoMiddleware()
