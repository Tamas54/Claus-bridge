# Forrás: hermes-agent cron/scheduler_liveness.py (_inactivity_watchdog_loop) + cron/scheduler.py (_cron_inactivity_seconds) @ 90f5ed2 (MIT) — a feladat-ügynök futására illesztve; az aktivitás a kör nyomából (nyom.py) jön, a megállítás a meglévő `feladat_ugynok.megszakit`.
"""TÉTLENSÉGI ŐR (2026-12-02, Hermes 3. hullám) — a hosszú, de dolgozó futást nem vágja el; a megakadtat igen.

MIÉRT
-----
A feladat-ügynök futása ma FALIÓRÁRA áll le: `IDOKERET_S` (10 perc) után `asyncio.wait_for` → „időtúllépés”. Ez két
hibát hord: a hosszú, de dolgozó kutatás (Opus-dosszié, sok forrás) a munka közepén elvész, a valóban megakadt futás
viszont a teljes 10 percet kivárja. A Hermes szabálya (cron/AGENTS.md, „Inactivity watchdog”): a TÉTLENSÉG számít,
nem a falióra — a megakadt futást leállítja, hogy ne foglalja az ütemezőt, a hosszú, de aktív futást soha.

HOGYAN
------
* AZ AKTIVITÁS a futás kör-nyomából (`nyom.py`): minden modellhívás (`hivasok`, `usd`) és minden eszközhívás
  (`eszkozok`) nyomot hagy. Az őr `TETLENSEG_POLL_S`-enként ránéz; ha az ujjlenyomat változott, a futás dolgozik.
* A KÖR NYOMÁT a futás saját kontextusából olvassa (`asyncio.Task.get_context()`, Python 3.12) — a futásba nem kell
  belenyúlni.
* TÉTLEN `limit_s`-ig (alap = a régi falióra, 600 mp; `CRON_TETLENSEG_S`) → a meglévő `feladat_ugynok.megszakit(rid,
  ki="a tétlenségi őr …")`: a futás „megszakítva” állapotba kerül, a kimondott okkal (nem „újraindulás” — nem fut
  újra magától).
* A FALIÓRA bekapcsolt őr mellett a biztonsági plafon (`CRON_PLAFON_S`, alap 2 óra; 0 = 24 óra): a pénzkeret úgyis
  korlátoz (futásonként legfeljebb 5 $), ez csak a végső háló.
* ALVÓ GÉP: a Railway-konténer nem alszik; a Hermes AwakeIdleMeter-e (alvás nem tétlenség) itt nem kell.

KAPCSOLÓ: `CRON_TETLENSEG` (alap BE, a Kommandant, 12-02). `ki` állásban a régi falióra él, pontosan mint korábban
(`idokeret` → üres, `orzo` → semmi). A kifejezetten megadott időkeret (teszt, `beallit(idokeret_s=…)`) elsőbbséget kap.
"""
from __future__ import annotations

import asyncio
import logging
import os

logger = logging.getLogger("tetlenseg")

TETLENSEG_POLL_S = 5.0
ALAP_LIMIT_S = 600.0
ALAP_PLAFON_S = 2 * 3600.0

_KI = ("0", "ki", "off", "false", "nem", "no")


def aktiv() -> bool:
    """Alap BE (a Kommandant, 12-02); `CRON_TETLENSEG=ki` → a régi falióra (10 perc)."""
    return (os.environ.get("CRON_TETLENSEG") or "").strip().lower() not in _KI


def _szam(nev: str, alap: float) -> float:
    try:
        return float((os.environ.get(nev) or "").strip() or alap)
    except ValueError:
        logger.warning("tetlenseg: hibás %s — az alap (%s)", nev, alap)
        return alap


def limit_s() -> float:
    """A tétlenségi határ (CRON_TETLENSEG_S; alap 600 mp). 0 = nincs határ."""
    return max(0.0, _szam("CRON_TETLENSEG_S", ALAP_LIMIT_S))


def plafon_s() -> float:
    """A biztonsági falióra bekapcsolt őr mellett (CRON_PLAFON_S; alap 2 óra; 0 = 24 óra)."""
    p = _szam("CRON_PLAFON_S", ALAP_PLAFON_S)
    return 24 * 3600.0 if p <= 0 else p


def idokeret(regi_s: float) -> dict:
    """A `feladat_ugynok.futas` időkerete: kikapcsolva ÜRES (a régi falióra marad); bekapcsolva a plafon —
    az őr dönt a tétlenségről. → kwargs a futáshoz."""
    return {"idokeret_s": max(float(regi_s), plafon_s())} if aktiv() else {}


def ujjlenyomat(task: asyncio.Task):
    """A futás aktivitás-ujjlenyomata a kör nyomából (modellhívás, költés, eszközhívás). None, ha még nincs kör."""
    try:
        import nyom
        gy = task.get_context().get(nyom._AKTIV)
    except Exception:  # noqa: BLE001
        return None
    if gy is None:
        return None
    n = gy.nyom
    return (int(n.hivasok), round(float(n.usd), 6), len(n.eszkozok))


async def figyel(task: asyncio.Task, *, megallit, limit: float | None = None, poll_s: float = TETLENSEG_POLL_S,
                 ora=None) -> bool:
    """A tétlenségi őr egy futás mellett. → IGAZ, ha megállította. A `megallit()` a futás megszakítása (a hívó adja:
    `feladat_ugynok.megszakit`). Az `ora` (teszthez) a monoton óra. Sosem dob."""
    import time
    ora = ora or time.monotonic
    limit = limit_s() if limit is None else limit
    if limit <= 0:
        return False
    utolso_ujj, utolso_ido = ujjlenyomat(task), ora()
    try:
        while not task.done():
            await asyncio.sleep(poll_s)
            if task.done():
                return False
            ujj = ujjlenyomat(task)
            if ujj != utolso_ujj:
                utolso_ujj, utolso_ido = ujj, ora()
                continue
            tetlen = ora() - utolso_ido
            if tetlen >= limit:
                logger.error("tetlenseg: a futás %.0f mp óta tétlen (határ %.0f mp) — megállítom", tetlen, limit)
                megallit(f"a tétlenségi őr ({int(tetlen)} mp tétlenség után)")
                return True
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 — az őr hibája nem állíthatja meg a futást
        logger.warning("tetlenseg: az őr leállt (%s) — a futás megy tovább", e)
    return False


_ORZOK: set = set()


def orzo(rid: int, task: asyncio.Task) -> None:
    """A feladat-ügynök futása mellé az őr (a `feladat_ugynok.hatterben` hívja). Kikapcsolva semmi. Sosem dob."""
    if not aktiv():
        return
    try:
        import feladat_ugynok
        o = asyncio.get_running_loop().create_task(
            figyel(task, megallit=lambda ok, rid=rid: feladat_ugynok.megszakit(rid, ki=ok)))
        _ORZOK.add(o)
        o.add_done_callback(_ORZOK.discard)
    except Exception as e:  # noqa: BLE001
        logger.warning("tetlenseg: az őr nem indult (#%s): %s", rid, e)
