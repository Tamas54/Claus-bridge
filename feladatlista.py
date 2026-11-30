"""FELADATLISTA (2026-11-30, Faber #11) — a Bridge-feladatok (`tasks` tábla) EGY módosító útja.

A Kommandant (#11 kérelem): „A Leutnant nem tud módosítani a feladatlistán: csak create_task és list_tasks van,
meglévő feladat címét, állapotát vagy lezárását nem lehet átírni.”

Az MCP-eszköz (`server.update_task`) megvolt, a 07-04-i hozzáfűzés-javítással (e46dc646: a leírás nem íródik felül,
a két példány egyidejű jegyzete sem radírozza egymást). Három hiánya volt: a CÍMET nem írta; nem nézte, létezik-e a
feladat (nem létezőre is „updated”-et mondott); és a Feldwebel / Leutnant eszközkészletében nem volt benne. Most EGY út
van: az MCP-eszköz és a Feldwebel / Leutnant `update_task`-ja is ezt hívja.

  * CÍM: átírás; üres cím nem lehet, a hossza legfeljebb `CIM_MAX`.
  * ÁLLAPOT: csak az `ALLAPOTOK` egyike. Más érték hibát ad: a Feldwebel listája csak a nyitottakat (pending,
    in_progress) mutatja, egy elírt állapot a feladatot némán eltüntetné.
  * LEÍRÁS: alapból HOZZÁFŰZÉS időbélyeges, a hívót megnevező elválasztóval, SQL-oldali konkatenációval (atomi). A teljes
    felülírás (`replace_description`) csak szándékosan, és csak az MCP-eszközön át.
  * TÖRLÉS NINCS. A lezárás a `completed` (kész) vagy a `cancelled` (elvetve) állapot: a sor és az előzménye megmarad.

Saját tárolása nincs: a hívó `get_db`-jén (a Bridge meglévő rétegén) dolgozik.
"""
from __future__ import annotations

from datetime import datetime, timezone

ALLAPOTOK = ("pending", "in_progress", "completed", "cancelled")
CIM_MAX = 300


def _sor(conn, task_id: int):
    r = conn.execute("SELECT id, title, status FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return None if r is None else {"title": r[1], "status": r[2]}


def modosit(get_db, task_id, *, title: str | None = None, status: str | None = None,
            description: str | None = None, replace_description: bool = False, caller: str = "") -> dict:
    """Egy meglévő feladat módosítása. `{"status": "updated", "task_id", "description_mode", "elotte", "utana"}`, vagy
    hibánál `{"error": …}` (ilyenkor semmi nem változik). `title=None` / `status=None` / üres `description`: az a mező
    marad."""
    try:
        tid = int(task_id)
    except (TypeError, ValueError):
        return {"error": f"érvénytelen feladatszám: {task_id!r}"}
    cim = None if title is None else " ".join(str(title).split())
    if cim is not None and not cim:
        return {"error": "a feladat címe nem lehet üres"}
    if cim is not None and len(cim) > CIM_MAX:
        return {"error": f"a cím túl hosszú ({len(cim)} karakter, legfeljebb {CIM_MAX}) — a részlet a leírásba való"}
    allapot = str(status).strip().lower() if status else None
    if allapot is not None and allapot not in ALLAPOTOK:
        return {"error": f"ismeretlen állapot: {status!r} — lehet: {', '.join(ALLAPOTOK)}"}
    leiras = str(description) if description else None
    if cim is None and allapot is None and leiras is None:
        return {"error": "nincs mit módosítani: cím, állapot vagy jegyzet kell"}

    conn = get_db()
    try:
        elotte = _sor(conn, tid)
        if elotte is None:
            return {"error": f"nincs ilyen feladat: #{tid}"}
        ts = datetime.now(timezone.utc).isoformat()
        if cim is not None:
            conn.execute("UPDATE tasks SET title = ?, updated_at = ? WHERE id = ?", (cim, ts, tid))
        if allapot is not None:
            conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (allapot, ts, tid))
        if leiras is not None:
            if replace_description:
                conn.execute("UPDATE tasks SET description = ?, updated_at = ? WHERE id = ?", (leiras, ts, tid))
            else:
                # SQL-oldali konkatenáció: atomi, így két példány egyidejű jegyzete sem radírozza egymást (07-04)
                elvalaszto = f"\n\n--- [{ts} · {caller or 'unknown'}] ---\n{leiras}"
                conn.execute("UPDATE tasks SET description = CASE WHEN description IS NULL OR description = '' "
                             "THEN ? ELSE description || ? END, updated_at = ? WHERE id = ?",
                             (leiras, elvalaszto, ts, tid))
        conn.commit()
        utana = _sor(conn, tid)
    finally:
        conn.close()
    mod = "unchanged" if leiras is None else ("replaced" if replace_description else "appended")
    return {"status": "updated", "task_id": tid, "description_mode": mod, "elotte": elotte, "utana": utana}
