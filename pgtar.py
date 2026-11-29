"""PGTÁR (2026-11-29) — az új modulok EGY közös Postgres-kapuja (nyom, tanuló, széf, eljárás, adattár).

Házi szabály: SQLite nincs. Az új tárolás Postgres; teszt alatt és DSN nélkül memória-tár fut ugyanazzal a
felülettel, és ezt a hívó KIMONDJA (`van()` hamis) — néma, félig működő tárolás nincs.

DSN: `BRIDGE_PG_DSN`; tartalék a már élő naplók DSN-je (`PIAC_ELTERES_PG_DSN`, `ELSO_KOZLES_PG_DSN`), így új
Railway-változó nélkül is működik ott, ahol azok már be vannak állítva.

A séma modulonként egy DDL-szöveg (`CREATE TABLE IF NOT EXISTS …`), folyamatonként egyszer fut (`sema`). Élő
tábla módosítása (ALTER) ide NEM kerül: az külön, jóváhagyott migráció.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager

logger = logging.getLogger("pgtar")

DSN_VALTOZOK = ("BRIDGE_PG_DSN", "PIAC_ELTERES_PG_DSN", "ELSO_KOZLES_PG_DSN")
_SEMA_KESZ: set[tuple[str, str]] = set()
_ZAR = threading.Lock()


def dsn() -> str:
    for nev in DSN_VALTOZOK:
        ertek = (os.environ.get(nev) or "").strip()
        if ertek:
            return ertek
    return ""


def van() -> bool:
    """Van-e használható Postgres (DSN és psycopg). Ha nincs, a modulok memória-tárat adnak, és kimondják."""
    if not dsn():
        return False
    try:
        import psycopg  # noqa: F401
    except ImportError:
        logger.warning("pgtar: van DSN, de a psycopg nincs telepítve")
        return False
    return True


@contextmanager
def kapcsolat(cel_dsn: str = ""):
    """Egy tranzakció: hibánál visszagörget, különben véglegesít. A sorok szótárként jönnek."""
    import psycopg
    from psycopg.rows import dict_row
    k = psycopg.connect(cel_dsn or dsn(), connect_timeout=5, row_factory=dict_row)
    try:
        yield k
        k.commit()
    except Exception:
        k.rollback()
        raise
    finally:
        k.close()


def sema(k, nev: str, ddl: str) -> None:
    """A `ddl` folyamatonként és adatbázisonként egyszer fut. A DDL idempotens legyen (IF NOT EXISTS), és a hívó
    tranzakciójának ELEJÉN fusson (minden hívó így teszi).

    11-29 (08/A, mérve az eldobható PG-n): a DDL azonnal véglegesítődik, és csak UTÁNA kerül a „kész” készletbe. Előtte
    a jel a véglegesítés előtt állt be: egy második szál első használata kihagyta a DDL-t, és a még nem látható táblába
    futott (`UndefinedTable`)."""
    kulcs = (k.info.dsn, nev)
    if kulcs in _SEMA_KESZ:
        return
    with _ZAR:
        if kulcs not in _SEMA_KESZ:
            k.execute(ddl)
            k.commit()
            _SEMA_KESZ.add(kulcs)


def jsonb(ertek):
    from psycopg.types.json import Jsonb
    return Jsonb(ertek)


# ══ KULCS–ÉRTÉK TÁR: kis, ritkán írt állapot (a tanuló táblája, szinkron-kurzorok) ═══════════════════════════════

KV_SEMA = """
CREATE TABLE IF NOT EXISTS bridge_kv (
    kulcs     text PRIMARY KEY,
    ertek     jsonb NOT NULL,
    frissitve timestamptz NOT NULL DEFAULT now()
)"""


class MemKv:
    def __init__(self):
        self._d: dict[str, tuple[object, float]] = {}

    def olvas(self, kulcs: str, alap=None):
        return json.loads(json.dumps(self._d[kulcs][0])) if kulcs in self._d else alap

    def ir(self, kulcs: str, ertek) -> None:
        self._d[kulcs] = (json.loads(json.dumps(ertek)), time.time())

    def torol(self, kulcs: str) -> None:
        self._d.pop(kulcs, None)


class PgKv:
    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def olvas(self, kulcs: str, alap=None):
        with kapcsolat(self.dsn) as k:
            sema(k, "bridge_kv", KV_SEMA)
            r = k.execute("SELECT ertek FROM bridge_kv WHERE kulcs = %s", [kulcs]).fetchone()
        return r["ertek"] if r else alap

    def ir(self, kulcs: str, ertek) -> None:
        with kapcsolat(self.dsn) as k:
            sema(k, "bridge_kv", KV_SEMA)
            k.execute("INSERT INTO bridge_kv (kulcs, ertek) VALUES (%s, %s) ON CONFLICT (kulcs) DO UPDATE "
                      "SET ertek = EXCLUDED.ertek, frissitve = now()", [kulcs, jsonb(ertek)])

    def torol(self, kulcs: str) -> None:
        with kapcsolat(self.dsn) as k:
            sema(k, "bridge_kv", KV_SEMA)
            k.execute("DELETE FROM bridge_kv WHERE kulcs = %s", [kulcs])


_MEM_KV = MemKv()


def kv():
    """A folyamat kulcs–érték tára: Postgres, ha van; különben memória (újraindulásig él)."""
    return PgKv() if van() else _MEM_KV
