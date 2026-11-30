"""AI-TASK ŐR (2026-12-01) — a félbeszakadt vagy elakadt Pyramid-feladat nem marad némán „fut” állapotban.

MIÉRT
-----
Az OpenMausBot tanulsága (`server/turn-watchdog.ts`): a csendben elhalt futás a legrosszabb hiba — a felhasználó vár,
a rendszer azt mutatja, hogy dolgozik. Nálunk ez az `ai_tasks` táblán élt: az `ai_task` (Kimi, DeepSeek, GLM —
broadcast és dispatch) a folyamat memóriájában fut (asyncio), a sor csak a végén lesz `completed` / `failed`. Egy
Railway-deploy (naponta több) vagy egy beragadt hívás után a sor ÖRÖKRE `pending` / `running` maradt: a
`read_task_results` „még fut”-ot mondott, a Coordinator ügye várt.

A feladat-főkönyv ezt már kezeli (`feladat_fokonyv.indulaskor`); ez a modul az `ai_tasks`-nak ugyanaz:
  * INDULÁSKOR: ami `pending` / `running`, annak a futtatója a régi folyamattal együtt halt meg → `failed`,
    `error_code = "ujraindulas"`.
  * FUTÁS KÖZBEN (a cron-hurok hívja, `PERIODUS_S`-enként): ami `ELAKADT_S`-nél régebben indult és még nyitott →
    `failed`, `error_code = "elakadt"`. A leghosszabb mért futás (deep research, 3 agent + szintézis) ~10 perc; az
    óra bőven a fölött van, tehát élő feladatot nem vág el.
Mindkét esetben EGY értesítés megy a Kommandantnak (a feladatok listájával), és a hibakód a `read_task_results`-ban is
látszik — a csend helyett kimondott bukás.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("ai_task_or")

ELAKADT_S = 3600
PERIODUS_S = 600
NYITOTT = ("pending", "running")
_utolso_kor = 0.0


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def lezar(get_db, *, indulas: bool, most: datetime | None = None) -> list[dict]:
    """A gazdátlan / elakadt `ai_tasks` sorok lezárása. → a lezártak ({id, title, assigned_by, ok}). Sosem dob."""
    most = most or datetime.now(timezone.utc)
    ok = "ujraindulas" if indulas else "elakadt"
    try:
        conn = get_db()
        try:
            if indulas:
                sorok = conn.execute(
                    "SELECT id, title, assigned_by FROM ai_tasks WHERE status IN (?, ?)", NYITOTT).fetchall()
            else:
                hatar = _iso(most - timedelta(seconds=ELAKADT_S))
                sorok = conn.execute(
                    "SELECT id, title, assigned_by FROM ai_tasks WHERE status IN (?, ?) AND created_at < ?",
                    (*NYITOTT, hatar)).fetchall()
            ki = []
            for r in sorok:
                conn.execute("UPDATE ai_tasks SET status = 'failed', error_code = ?, completed_at = ? "
                             "WHERE id = ? AND status IN (?, ?)", (ok, _iso(most), r[0], *NYITOTT))
                ki.append({"id": int(r[0]), "title": str(r[1] or ""), "assigned_by": str(r[2] or ""), "ok": ok})
            conn.commit()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — az őr hibája ne állítsa meg az indulást / a cront
        logger.error("ai_task-őr: a lezárás bukott: %s", e)
        return []
    if ki:
        logger.error("ai_task-őr: %d feladat lezárva (%s): %s", len(ki), ok, ", ".join(f"#{x['id']}" for x in ki))
    return ki


def ertesites(lezartak: list[dict]) -> str:
    """Egy mondat a Kommandantnak (üres, ha nincs mit mondani)."""
    if not lezartak:
        return ""
    miert = ("újraindulás szakította meg" if lezartak[0]["ok"] == "ujraindulas"
             else f"{ELAKADT_S // 60} perc alatt sem fejeződött be")
    sorok = "; ".join(f"#{x['id']} {x['title'][:60]}" for x in lezartak[:8])
    tobb = f" (és még {len(lezartak) - 8})" if len(lezartak) > 8 else ""
    return (f"⚠ Pyramid-feladat {miert}, eredmény nélkül lezártam: {sorok}{tobb}. "
            f"Ha kell, indítsd újra (vagy szólj, és újraindítom).")


async def cron_lepes(get_db, ertesit) -> list[dict]:
    """A cron-hurok lépése: `PERIODUS_S`-enként egyszer az elakadt feladatok lezárása + értesítés."""
    global _utolso_kor
    if time.time() - _utolso_kor < PERIODUS_S:
        return []
    _utolso_kor = time.time()
    ki = lezar(get_db, indulas=False)
    if ki:
        try:
            await ertesit(ertesites(ki))
        except Exception as e:  # noqa: BLE001
            logger.error("ai_task-őr: az értesítés bukott: %s", e)
    return ki
