# Forrás: hermes-agent hermes_cli/kanban_db.py, hermes_cli/kanban_db_dispatch.py, hermes_cli/kanban_db_graph.py, hermes_cli/kanban_swarm.py @ 90f5ed2 (MIT) — Postgresre írva (pgtar; teszt alatt és DSN nélkül memória-tár ugyanazzal a logikával), a PID helyett példány + munkás + indulás + életjel, a „kész” egy befecskendezhető kesz_kapun át.
"""MUNKASOR (2026-12-02, Hermes-átvétel 2. hullám) — egy feladat BONTÁSA több munkásra: kártyák, függőségek, foglalás,
életjel, kudarc-zár, átnézés. A Hermes Agent kanban-magja (`hermes_cli/kanban_db*.py`), SQLite helyett Postgresen.

MIÉRT
-----
A Kommandant (12-02): „fel, a hermes agent szintjére!” — az önálló munka motorja. A feladat-főkönyv (`feladat_fokonyv`)
EGY munkát visz lépésenként; a Coordinator (`coordinator.py`) az ügygazda. Ami hiányzott: egy munkát több munkásra
BONTANI úgy, hogy (1) két munkás soha ne fogja meg ugyanazt, (2) a lehalt munkás kártyája visszakerüljön, (3) a rossz
kártya ne pörögjön a végtelenségig a Kommandant pénzén, (4) a „kész” ne a munkás szavára menjen át. A Hermes ezt évek
hibáiból tanulta meg; az invariánsok mellett a kódban ott a hiba, amit őriznek.

HOGYAN (párhuzamos gépezet nincs)
--------------------------------
* TÁBLA (`munkasor_tabla`) = KEMÉNY HATÁR: egy tábla egy főkönyvi feladathoz/ügyhöz köthető (`fokonyv_id`); a kártyák
  csak a saját táblájukon belül kapcsolhatók, a munkás csak a saját tábláját látja. A BÉRLŐ (`berlo`) PUHA névtér: a
  szülőtől öröklődik, szűrni lehet rá, de nem határ.
* KÁRTYA (`munkasor_kartya`) a Hermes `tasks` sora, a Hermes állapotaival (`triage | todo | scheduled | ready | running
  | blocked | review | done | archived`, az átvett `kanban_workflow` szerint). FUTÁS (`munkasor_futas`) = egy próbálkozás
  (a `task_runs`): foglaláskor nyílik, záráskor kimenettel zárul — a teljes próbálkozás-történet megmarad.
* FOGLALÁS: egy tranzakció, sorzárral (`SELECT … FOR UPDATE`, a kihúzásnál `SKIP LOCKED`) + a régi állapot ellenőrzése
  (a Hermes CAS-a): két egyidejű foglalóból egy nyer.
* MUNKÁS-ÉLETJEL: PID helyett `munkas` (azonosító) + `munkas_indult` + `eletjel` a futáson, és a Bridge-PÉLDÁNY
  (`munkasor_peldany`: a Railway-folyamat, saját életjellel). A Bridge saját munkása egy asyncio-feladat ebben a
  folyamatban (`munkasor_bekotes`); a külső munkás (a felhős vagy gépi Faber) API-n foglal, és maga küld életjelet.
* KUDARC-ZÁR: minden nem-sikeres kimenet EGY úton (`kudarc`) számol; `MUNKASOR_KUDARC_HATAR` (alap 2) egymás utáni
  kudarc után a kártya `blocked` + `gave_up` esemény + JELZÉS (a horog: `jelzes_horog_hozzaad`).
* „KÉSZ” CSAK IGAZOLÁSSAL: a `kesz` a kernel invariánsai (szülők, élő foglalás kerítése) után a KÉSZ-KAPUN megy át
  (`kesz_kapu_hozzaad`); alapból a Hermes saját szemantikája (`hermes_kesz_kapu`: nem üres összegzés, nem kitalált
  kártyaszám). Ellenőrös kártyán a munkás `kesz`-e átnézést kér: a kártyát csak az ellenőr zárhatja.
* KERET: futásonként és éjszakánként pénzben és időben, ELŐRE LEFOGLALVA (a `faber_sor` mintája): a keret elfogyása
  MEGÁLLÁS (a kártya `blocked`, fajta `keret`, nem kudarc), nem hiba.

MIT AD (a hívók API-ja — a Faber és a Bridge többi része ezt hívja; részletek a `munkasor_bekotes` docstringjében)
  tabla_letrehoz, letrehoz, kapcsol, bont, pontosit, raj, kartya, kartyak, foglal, foglal_atnezes, felvesz, eletjel,
  kesz, blokk, atnezest_ker, valtoztatast_ker, felold, kudarc, lejart_foglalasok, visszavesz, ujraszamol,
  megjegyzes, munkas_kontextus, keret_foglal, keret_elszamol, peldany_eletjel, tick (a diszpécser egy köre).

TÁR: Postgres (`pgtar`), ha van; különben memória ugyanazzal a logikával (a `pgtar` szabálya: kimondva). A logika
EGYSZER van megírva egy kis tár-felületen (`_Tx`): a két tár csak a sorokat tárolja, a döntés közös.
"""
from __future__ import annotations

import contextlib
import copy
import json
import logging
import os
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

import pgtar
from atvett.hermes_agent.hermes_cli.kanban_db_graph import _validate_children_graph, initial_task_state
from atvett.hermes_agent.hermes_cli.kanban_workflow import DEFAULT_STATUSES as STATUSZOK

logger = logging.getLogger("munkasor")

# ══ 1. ÁLLANDÓK (a Hermes értékei; a forrás sora a megjegyzésben) ══════════════════════════════════════════════

ALLAPOT_NEV = {"triage": "pontosításra vár", "todo": "függőségre vár", "scheduled": "ütemezve", "ready": "indulhat",
               "running": "dolgozik", "blocked": "elakadt", "review": "átnézésre vár", "done": "kész",
               "archived": "archiválva"}
NYITOTT = ("triage", "todo", "scheduled", "ready", "running", "blocked", "review")
LEZART = ("done", "archived")

#: a blokk fajtái (kanban_db.VALID_BLOCK_KINDS) + a Bridge saját `keret`-je (a keret elfogyása megállás, nem hiba)
VALID_BLOCK_KINDS = {"dependency", "needs_input", "capability", "transient"}
BLOKK_KERET = "keret"
BLOKK_FAJTAK = VALID_BLOCK_KINDS | {BLOKK_KERET}
#: ugyanaz az ok → feloldás → újra blokk ennyiszer: a kártya `triage`-be megy (kanban_db.BLOCK_RECURRENCE_LIMIT)
BLOCK_RECURRENCE_LIMIT = 2
#: ennyi egymás utáni nem-sikeres próbálkozás után a kártya zárolva (kanban_db_dispatch.DEFAULT_FAILURE_LIMIT)
DEFAULT_FAILURE_LIMIT = 2
#: a foglalás ideje; a munkás életjele hosszabbítja (kanban_db.DEFAULT_CLAIM_TTL_SECONDS)
DEFAULT_CLAIM_TTL_S = 15 * 60
#: élő munkás, de ennél régebbi életjel: beragadt, visszavesszük (kanban_db.DEFAULT_CLAIM_HEARTBEAT_MAX_STALE_SECONDS)
HEARTBEAT_MAX_STALE_S = 60 * 60
#: a Bridge-példány ennyi életjel nélkül halottnak számít (a Hermes PID-ellenőrzésének megfelelője)
PELDANY_HALOTT_S = 180
#: az átnézésből visszadobott kártya ennyiszer mehet vissza a munkásához (a Bridge kiegészítése, lásd `valtoztatast_ker`)
EREDMENY_MAX = 20_000
OSSZEGZES_MAX = 8_000
MEGJEGYZES_MAX = 8_000
HIBA_MAX = 500

#: a futás kimenetei (task_runs.outcome) — a Bridge kiegészítései: `keret`, `ujraindulas`, `protokoll`
KIMENETEK = ("completed", "blocked", "crashed", "timed_out", "spawn_failed", "gave_up", "reclaimed", "review_requested",
             "changes_requested", "dependency_wait", "stale", "keret", "ujraindulas", "protocol_violation")

KI_ERTEKEK = ("0", "ki", "off", "nem", "false")


def _most() -> float:
    """Az óra (a tesztek cserélik)."""
    return time.time()


def _env_int(nev: str, alap: int, *, minimum: int = 0) -> int:
    try:
        return max(minimum, int(str(os.environ.get(nev) or alap).strip()))
    except ValueError:
        return alap


def _env_float(nev: str, alap: float, *, minimum: float = 0.0) -> float:
    try:
        return max(minimum, float(str(os.environ.get(nev) or alap).replace(",", ".").strip()))
    except ValueError:
        return alap


def kudarc_hatar() -> int:
    """`MUNKASOR_KUDARC_HATAR` (alap 2): ennyi egymás utáni kudarc után zár a kártya."""
    return _env_int("MUNKASOR_KUDARC_HATAR", DEFAULT_FAILURE_LIMIT, minimum=1)


def foglalas_ttl_s(ttl: Optional[float] = None) -> float:
    """Explicit > `MUNKASOR_FOGLALAS_TTL_S` > 15 perc (kanban_db._resolve_claim_ttl_seconds)."""
    if ttl is not None:
        return max(1.0, float(ttl))
    return float(_env_int("MUNKASOR_FOGLALAS_TTL_S", DEFAULT_CLAIM_TTL_S, minimum=1))


def _rovid(s, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def _elso_sor(s, n: int = 400) -> str:
    return _rovid((str(s or "").strip().splitlines() or [""])[0], n)


def jel(kid) -> str:
    """A kártya jele a szövegben: „#M12”."""
    return f"#M{int(kid)}"


_JEL_RE = re.compile(r"(?<![\w#])#\s?M-?(\d{1,9})(?!\d)", re.IGNORECASE)


# ══ 2. A PÉLDÁNY (a Bridge-folyamat azonossága — a PID megfelelője) ════════════════════════════════════════════

#: EGY Bridge-folyamat azonosítója: gép + pid + véletlen. A Railway-deploy új folyamatot indít (új azonosító), és egy
#: ideig a régi is fut (átfedés): ezért NEM elég „nem én vagyok” alapon visszavenni a futást — a régi példány
#: életjele dönt (`PELDANY_HALOTT_S`). Valós hiba, amit őriz (Hirmagnet, 07-14 „lease fail-closed”): a hostname:pid
#: azonosító a konténeren belüli újraindulás után idegennek látta a SAJÁT munkáját; itt a példány életjele a bíró.
PELDANY = f"{(socket.gethostname() or 'gep')[:40]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
PELDANY_INDULT = time.time()


def _claimer(munkas: str, peldany: Optional[str] = PELDANY) -> str:
    """A foglalás zárja: `<példány>|<munkás>` (Bridge-munkás) vagy `kulso|<munkás>` (API-n foglaló külső munkás)."""
    return f"{peldany or 'kulso'}|{munkas}"


# ══ 3. A TÁR (egy logika, két tár) ═══════════════════════════════════════════════════════════════════════════

#: táblák → (oszlopok, jsonb-oszlopok, szöveges kulcs-e)
TABLAK: dict[str, tuple[tuple[str, ...], tuple[str, ...], bool]] = {
    "munkasor_tabla": (("id", "cim", "cel", "fokonyv_id", "berlo", "letrehozta", "letrehozva", "status", "lezarva",
                        "keret_usd", "koltes_usd", "zaro_id", "idempotencia", "adat"), ("adat",), False),
    "munkasor_kartya": (("id", "tabla_id", "cim", "leiras", "szerep", "ellenor", "status", "prioritas", "letrehozta",
                         "letrehozva", "elkezdve", "befejezve", "berlo", "eredmeny", "idempotencia", "claim_lock",
                         "claim_expires", "consecutive_failures", "last_failure_error", "max_futas_s", "max_retries",
                         "last_heartbeat_at", "current_run_id", "block_kind", "block_recurrences", "adat"),
                        ("adat",), False),
    "munkasor_kapcsolat": (("id", "tabla_id", "szulo", "gyerek"), (), False),
    "munkasor_futas": (("id", "kartya_id", "tabla_id", "szerep", "status", "forras_status", "claim_lock",
                        "claim_expires", "munkas", "peldany", "munkas_indult", "eletjel", "max_futas_s", "kezdet",
                        "veg", "kimenet", "osszegzes", "metaadat", "hiba", "usd", "bizonyitek"), ("metaadat", "bizonyitek"),
                       False),
    "munkasor_esemeny": (("id", "kartya_id", "tabla_id", "futas_id", "fajta", "adat", "ido"), ("adat",), False),
    "munkasor_megjegyzes": (("id", "kartya_id", "tabla_id", "szerzo", "szoveg", "ido"), (), False),
    "munkasor_peldany": (("id", "gep", "indult", "eletjel"), (), True),
    "munkasor_keret": (("id", "foglalt_usd", "koltott_usd", "foglalt_s", "koltott_s"), (), True),
}

SEMA = """
CREATE TABLE IF NOT EXISTS munkasor_tabla (
    id            bigserial PRIMARY KEY,
    cim           text NOT NULL,
    cel           text,
    fokonyv_id    bigint,
    berlo         text,
    letrehozta    text,
    letrehozva    double precision NOT NULL,
    status        text NOT NULL DEFAULT 'nyitott',
    lezarva       double precision,
    keret_usd     double precision,
    koltes_usd    double precision NOT NULL DEFAULT 0,
    zaro_id       bigint,
    idempotencia  text,
    adat          jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE UNIQUE INDEX IF NOT EXISTS munkasor_tabla_idem ON munkasor_tabla (idempotencia) WHERE idempotencia IS NOT NULL;
CREATE INDEX IF NOT EXISTS munkasor_tabla_fokonyv ON munkasor_tabla (fokonyv_id);
CREATE TABLE IF NOT EXISTS munkasor_kartya (
    id                   bigserial PRIMARY KEY,
    tabla_id             bigint NOT NULL,
    cim                  text NOT NULL,
    leiras               text,
    szerep               text,
    ellenor              text,
    status               text NOT NULL,
    prioritas            integer NOT NULL DEFAULT 0,
    letrehozta           text,
    letrehozva           double precision NOT NULL,
    elkezdve             double precision,
    befejezve            double precision,
    berlo                text,
    eredmeny             text,
    idempotencia         text,
    claim_lock           text,
    claim_expires        double precision,
    consecutive_failures integer NOT NULL DEFAULT 0,
    last_failure_error   text,
    max_futas_s          integer,
    max_retries          integer,
    last_heartbeat_at    double precision,
    current_run_id       bigint,
    block_kind           text,
    block_recurrences    integer NOT NULL DEFAULT 0,
    adat                 jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS munkasor_kartya_tabla ON munkasor_kartya (tabla_id, status);
CREATE INDEX IF NOT EXISTS munkasor_kartya_sor ON munkasor_kartya (status, szerep, prioritas DESC, id);
CREATE INDEX IF NOT EXISTS munkasor_kartya_idem ON munkasor_kartya (idempotencia) WHERE idempotencia IS NOT NULL;
CREATE TABLE IF NOT EXISTS munkasor_kapcsolat (
    id        bigserial PRIMARY KEY,
    tabla_id  bigint NOT NULL,
    szulo     bigint NOT NULL,
    gyerek    bigint NOT NULL,
    UNIQUE (szulo, gyerek)
);
CREATE INDEX IF NOT EXISTS munkasor_kapcsolat_gyerek ON munkasor_kapcsolat (gyerek);
CREATE TABLE IF NOT EXISTS munkasor_futas (
    id             bigserial PRIMARY KEY,
    kartya_id      bigint NOT NULL,
    tabla_id       bigint NOT NULL,
    szerep         text,
    status         text NOT NULL,
    forras_status  text,
    claim_lock     text,
    claim_expires  double precision,
    munkas         text,
    peldany        text,
    munkas_indult  double precision,
    eletjel        double precision,
    max_futas_s    integer,
    kezdet         double precision NOT NULL,
    veg            double precision,
    kimenet        text,
    osszegzes      text,
    metaadat       jsonb,
    hiba           text,
    usd            double precision NOT NULL DEFAULT 0,
    bizonyitek     jsonb
);
CREATE INDEX IF NOT EXISTS munkasor_futas_kartya ON munkasor_futas (kartya_id, kezdet);
CREATE TABLE IF NOT EXISTS munkasor_esemeny (
    id         bigserial PRIMARY KEY,
    kartya_id  bigint NOT NULL,
    tabla_id   bigint,
    futas_id   bigint,
    fajta      text NOT NULL,
    adat       jsonb,
    ido        double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS munkasor_esemeny_kartya ON munkasor_esemeny (kartya_id, id);
CREATE TABLE IF NOT EXISTS munkasor_megjegyzes (
    id         bigserial PRIMARY KEY,
    kartya_id  bigint NOT NULL,
    tabla_id   bigint,
    szerzo     text NOT NULL,
    szoveg     text NOT NULL,
    ido        double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS munkasor_megjegyzes_kartya ON munkasor_megjegyzes (kartya_id, id);
CREATE TABLE IF NOT EXISTS munkasor_peldany (
    id       text PRIMARY KEY,
    gep      text,
    indult   double precision NOT NULL,
    eletjel  double precision NOT NULL
);
CREATE TABLE IF NOT EXISTS munkasor_keret (
    id           text PRIMARY KEY,
    foglalt_usd  double precision NOT NULL DEFAULT 0,
    koltott_usd  double precision NOT NULL DEFAULT 0,
    foglalt_s    double precision NOT NULL DEFAULT 0,
    koltott_s    double precision NOT NULL DEFAULT 0
)"""


def _ellenoriz_oszlop(t: str, oszlopok: Iterable[str]) -> None:
    """Az oszlopnevek CSAK a kódból jönnek; ami nincs a sémában, az programhiba (és SQL-be soha nem kerül)."""
    ismert = TABLAK[t][0]
    for o in oszlopok:
        if o not in ismert:
            raise KeyError(f"munkasor: ismeretlen oszlop {t}.{o}")


def _illik(ertek, felt) -> bool:
    """Egy `where`-feltétel a memória-tárban (ugyanaz a jelentés, mint a Postgres-ágon)."""
    if isinstance(felt, tuple) and felt and felt[0] in ("<", ">", "<=", ">=", "!=", "nn", "nin"):
        op = felt[0]
        if op == "nn":
            return ertek is not None
        if op == "nin":
            return ertek not in felt[1]
        if op == "!=":
            return ertek != felt[1]
        if ertek is None:
            return False
        return {"<": ertek < felt[1], ">": ertek > felt[1], "<=": ertek <= felt[1], ">=": ertek >= felt[1]}[op]
    if isinstance(felt, (list, set, frozenset)):
        return ertek in felt
    if felt is None:
        return ertek is None
    return ertek == felt


class _MemTx:
    def __init__(self, tar: "MemTar"):
        self.t = tar

    def sor(self, t: str, sid, *, zarol: bool = False) -> Optional[dict]:
        r = self.t.adat[t].get(sid if TABLAK[t][2] else int(sid))
        return copy.deepcopy(r) if r is not None else None

    def sorok(self, t: str, where: Optional[dict] = None, *, rend: Optional[list] = None, limit: Optional[int] = None,
              zarol: bool = False, kihagy_zarolt: bool = False) -> list[dict]:
        where = where or {}
        _ellenoriz_oszlop(t, where)
        ki = [r for r in self.t.adat[t].values() if all(_illik(r.get(k), v) for k, v in where.items())]
        for o, irany in reversed(rend or [("id", "asc")]):
            ki.sort(key=lambda r, o=o: (r.get(o) is None, r.get(o) if r.get(o) is not None else 0),
                    reverse=(irany == "desc"))
        if limit is not None:
            ki = ki[: int(limit)]
        return copy.deepcopy(ki)

    def uj(self, t: str, sor: dict) -> Any:
        _ellenoriz_oszlop(t, sor)
        r = {o: None for o in TABLAK[t][0]}
        r.update(copy.deepcopy(sor))
        if TABLAK[t][2]:
            sid = r["id"]
        else:
            self.t.seq[t] += 1
            sid = r["id"] = self.t.seq[t]
        self.t.adat[t][sid] = r
        return sid

    def ir(self, t: str, sid, **mezok) -> bool:
        _ellenoriz_oszlop(t, mezok)
        r = self.t.adat[t].get(sid if TABLAK[t][2] else int(sid))
        if r is None:
            return False
        r.update(copy.deepcopy(mezok))
        return True

    def biztosit(self, t: str, sid, alap: dict) -> None:
        """Szöveges kulcsú sor, ha még nincs (Postgresben `ON CONFLICT DO NOTHING`)."""
        if sid not in self.t.adat[t]:
            self.uj(t, {**alap, "id": sid})

    def torol(self, t: str, where: dict) -> int:
        _ellenoriz_oszlop(t, where)
        ki = [k for k, r in self.t.adat[t].items() if all(_illik(r.get(o), v) for o, v in where.items())]
        for k in ki:
            del self.t.adat[t][k]
        return len(ki)


class MemTar:
    """Memória-tár (teszt, DSN nélküli futás) — a Postgres-ág felülete. Egy tranzakció = a tár zárja végig (így a
    foglalás atomos), hibánál a tranzakció előtti állapot áll vissza (a raj és a bontás atomos)."""

    nev = "memória"

    def __init__(self):
        self.adat: dict[str, dict] = {t: {} for t in TABLAK}
        self.seq: dict[str, int] = {t: 0 for t in TABLAK}
        self.zar = threading.RLock()

    @contextlib.contextmanager
    def tx(self):
        with self.zar:
            mentes = copy.deepcopy((self.adat, self.seq))
            try:
                yield _MemTx(self)
            except BaseException:
                self.adat, self.seq = mentes
                raise


class _PgTx:
    def __init__(self, k):
        self.k = k

    @staticmethod
    def _ki(t: str, r: Optional[dict]) -> Optional[dict]:
        if r is None:
            return None
        return dict(r)

    def _be(self, t: str, mezok: dict) -> dict:
        jsonok = TABLAK[t][1]
        return {o: (pgtar.jsonb(v) if o in jsonok and v is not None else v) for o, v in mezok.items()}

    @staticmethod
    def _where(where: dict) -> tuple[str, list]:
        from psycopg import sql
        reszek, ertekek = [], []
        for o, felt in where.items():
            idf = sql.Identifier(o)
            if isinstance(felt, tuple) and felt and felt[0] in ("<", ">", "<=", ">=", "!=", "nn", "nin"):
                if felt[0] == "nn":
                    reszek.append(sql.SQL("{} IS NOT NULL").format(idf))
                elif felt[0] == "nin":
                    reszek.append(sql.SQL("NOT ({} = ANY(%s))").format(idf))
                    ertekek.append(list(felt[1]))
                elif felt[0] == "!=":
                    reszek.append(sql.SQL("{} IS DISTINCT FROM %s").format(idf))
                    ertekek.append(felt[1])
                else:
                    reszek.append(sql.SQL("{} " + felt[0] + " %s").format(idf))
                    ertekek.append(felt[1])
            elif isinstance(felt, (list, set, frozenset)):
                reszek.append(sql.SQL("{} = ANY(%s)").format(idf))
                ertekek.append(list(felt))
            elif felt is None:
                reszek.append(sql.SQL("{} IS NULL").format(idf))
            else:
                reszek.append(sql.SQL("{} = %s").format(idf))
                ertekek.append(felt)
        if not reszek:
            return sql.SQL("TRUE"), []
        return sql.SQL(" AND ").join(reszek), ertekek

    def sor(self, t: str, sid, *, zarol: bool = False) -> Optional[dict]:
        from psycopg import sql
        q = sql.SQL("SELECT * FROM {} WHERE id = %s" + (" FOR UPDATE" if zarol else "")).format(sql.Identifier(t))
        return self._ki(t, self.k.execute(q, [sid]).fetchone())

    def sorok(self, t: str, where: Optional[dict] = None, *, rend: Optional[list] = None, limit: Optional[int] = None,
              zarol: bool = False, kihagy_zarolt: bool = False) -> list[dict]:
        from psycopg import sql
        where = where or {}
        _ellenoriz_oszlop(t, where)
        w, ertekek = self._where(where)
        rendek = rend or [("id", "asc")]
        _ellenoriz_oszlop(t, [o for o, _ in rendek])
        rend_sql = sql.SQL(", ").join(sql.SQL("{} " + ("DESC" if i == "desc" else "ASC")).format(sql.Identifier(o))
                                      for o, i in rendek)
        q = sql.SQL("SELECT * FROM {} WHERE {} ORDER BY {}").format(sql.Identifier(t), w, rend_sql)
        if limit is not None:
            q = q + sql.SQL(" LIMIT %s")
            ertekek.append(int(limit))
        if zarol:
            q = q + sql.SQL(" FOR UPDATE" + (" SKIP LOCKED" if kihagy_zarolt else ""))
        return [self._ki(t, r) for r in self.k.execute(q, ertekek).fetchall()]

    def uj(self, t: str, sor: dict) -> Any:
        from psycopg import sql
        _ellenoriz_oszlop(t, sor)
        b = self._be(t, sor)
        oszl = list(b)
        q = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
            sql.Identifier(t), sql.SQL(", ").join(sql.Identifier(o) for o in oszl),
            sql.SQL(", ").join(sql.Placeholder() for _ in oszl))
        return self.k.execute(q, [b[o] for o in oszl]).fetchone()["id"]

    def ir(self, t: str, sid, **mezok) -> bool:
        from psycopg import sql
        _ellenoriz_oszlop(t, mezok)
        if not mezok:
            return True
        b = self._be(t, mezok)
        q = sql.SQL("UPDATE {} SET {} WHERE id = %s").format(
            sql.Identifier(t), sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(o)) for o in b))
        return self.k.execute(q, [*b.values(), sid]).rowcount == 1

    def biztosit(self, t: str, sid, alap: dict) -> None:
        from psycopg import sql
        sor = self._be(t, {**alap, "id": sid})
        _ellenoriz_oszlop(t, sor)
        oszl = list(sor)
        q = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT (id) DO NOTHING").format(
            sql.Identifier(t), sql.SQL(", ").join(sql.Identifier(o) for o in oszl),
            sql.SQL(", ").join(sql.Placeholder() for _ in oszl))
        self.k.execute(q, [sor[o] for o in oszl])

    def torol(self, t: str, where: dict) -> int:
        from psycopg import sql
        _ellenoriz_oszlop(t, where)
        w, ertekek = self._where(where)
        return self.k.execute(sql.SQL("DELETE FROM {} WHERE {}").format(sql.Identifier(t), w), ertekek).rowcount


class PgTar:
    """A munkasor a Bridge Postgresében (`pgtar`). Egy tranzakció = egy `pgtar.kapcsolat()` (hibánál visszagörget)."""

    nev = "Postgres"

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    @contextlib.contextmanager
    def tx(self):
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "munkasor", SEMA)
            yield _PgTx(k)


_MEM_TAR = MemTar()
_TAR_FELULIR: dict = {}


def tar():
    """A folyamat tára: Postgres, ha van (`pgtar.van()`); különben memória (újraindulásig él — a kabin kimondja)."""
    t = _TAR_FELULIR.get("tar")
    if t is not None:
        return t
    return PgTar() if pgtar.van() else _MEM_TAR


def tar_beallit(t) -> None:
    """Tesztnek és a bekötésnek: a tár cseréje (None → a valódi választó)."""
    if t is None:
        _TAR_FELULIR.pop("tar", None)
    else:
        _TAR_FELULIR["tar"] = t


def pg() -> bool:
    return isinstance(tar(), PgTar)


# ══ 4. HORGOK: kész-kapu és jelzés ═════════════════════════════════════════════════════════════════════════════

class MunkasorHiba(ValueError):
    """Érvénytelen kérés (ismeretlen kártya, két tábla közti kapcsolat, kör a gráfban…) — olvasható hiba, nem 500."""


class LiveClaimError(MunkasorHiba):
    """Élő munkás foglalását csak a saját futása (`futas_id`) vagy a kifejezett felülbírálás (`eroltetett`) zárhatja.
    Valós hiba, amit őriz (Hermes #: „a second session can no longer close a live worker's run underneath it”)."""

    def __init__(self, kid):
        super().__init__(f"{jel(kid)} élő foglalás alatt fut: csak a saját futása zárhatja (futas_id), vagy kifejezett "
                         f"felülbírálás (eroltetett)")


class KeszElutasitva(MunkasorHiba):
    """A „kész” nem ment át a kész-kapun: a kártya ÉRINTETLEN (fut tovább), a munkás javíthat és újra próbálhatja.
    Valós hiba, amit őriz (Hermes #22923): ha a modell nem tudja, hogy semmi nem változott, a hibát végzetesnek
    veszi, és blokkol vagy összeomlik ahelyett, hogy újrapróbálná."""

    def __init__(self, kid, ok: str, kapu: str = ""):
        self.kartya_id, self.ok, self.kapu = int(kid), str(ok), kapu
        super().__init__(f"{jel(kid)} nem zárható le ({kapu or 'kapu'}): {ok}. A kártya érintetlen, fut tovább — "
                         f"javítsd, és hívd újra a `kesz`-t.")


@dataclass
class KeszKontextus:
    """Amit a kész-kapu lát. A kernel előre kiszámolja, ami adatbázist kíván (a `fantom` kártyaszámok), így a horog
    tiszta függvény lehet. `atnezesbol`: az ellenőr hagyja jóvá (review → done)."""
    kartya: dict
    tabla: dict
    futas: Optional[dict]
    osszegzes: Optional[str]
    eredmeny: Optional[str]
    metaadat: Optional[dict]
    letrehozott: list = field(default_factory=list)
    fantom: list = field(default_factory=list)
    atnezesbol: bool = False
    ki: Optional[str] = None
    #: a FUTTATÓ által látott kimenetek (a modell szava nem az): a kártya korábbi futásaié + a mostanié — a
    #: bizonyítéknapló (h2-kapu) alakjában: {eszkoz, eredmeny, args} | {parancs, exit_code, kimenet} | {teszt: {...}}
    #: | {termek, hivatkozas}
    bizonyitek: list = field(default_factory=list)


def _erdemi(s) -> bool:
    return bool(s is not None and str(s).strip())


def hermes_kesz_kapu(k: KeszKontextus) -> Optional[str]:
    """A Hermes saját befejezési szemantikája (kanban_db.complete_task kapui), az ALAP kész-kapu. → None (átmegy) vagy
    az elutasítás oka.

    1. Kitalált kártyaszám (`_gate_created_cards`): a munkás által „létrehozottnak” mondott kártya nem létezik, vagy nem
       ő hozta létre. Valós hiba: a hallucinált azonosító a lefelé futó automatizmusba szivárgott.
    2. Üres bizonyíték (`_gate_empty_completion`): összegzés, eredmény és tárolt eredmény nélkül nincs „kész”. Valós
       hiba: kártyák zárultak úgy, hogy semmi nem maradt utánuk. Az átnézésből jövő jóváhagyás kivétel (az ellenőr
       a tanú)."""
    if k.fantom:
        return ("a `letrehozott` listában olyan kártya van, ami nem létezik, vagy nem ez a munkás hozta létre: "
                + ", ".join(jel(x) if str(x).isdigit() else str(x) for x in k.fantom))
    if not k.atnezesbol and not (_erdemi(k.osszegzes) or _erdemi(k.eredmeny) or _erdemi(k.kartya.get("eredmeny"))):
        return "üres bizonyíték: adj érdemi `osszegzes`-t (mit végeztél, miből látszik)"
    return None


#: a kész-kapuk láncolata: mind átmegy → kész. Alapból a Hermes szemantikája; a bizonyítéknapló (h2-kapu) ide kötődik.
_KESZ_KAPUK: list[tuple[str, Callable[[KeszKontextus], Optional[str]]]] = [("hermes", hermes_kesz_kapu)]
#: a jelzés-horgok: (fajta, adat) — a zárolás, az elakadás, a keret, a tábla vége. Az incidens-csomag (h3) ide kötődik.
_JELZES_HORGOK: list[tuple[str, Callable[[str, dict], None]]] = []


def kesz_kapu_hozzaad(nev: str, fn: Callable[[KeszKontextus], Optional[str]]) -> None:
    """Egy kész-kapu a lánc végére (ugyanazzal a névvel a régit cseréli). `fn(KeszKontextus) → None | ok-szöveg`.
    A kapu hibája ELUTASÍTÁS (zárt hibázás): ellenőrizetlen munka nem mehet át egy elromlott ellenőrön."""
    global _KESZ_KAPUK
    _KESZ_KAPUK = [(n, f) for n, f in _KESZ_KAPUK if n != nev] + [(nev, fn)]


def kesz_kapuk_beallit(kapuk: list[tuple[str, Callable]] | None) -> None:
    """A teljes lánc cseréje (None → az alap: a Hermes-kapu és a raj ellenőr-kapuja)."""
    global _KESZ_KAPUK
    _KESZ_KAPUK = list(kapuk) if kapuk is not None else [("hermes", hermes_kesz_kapu), ("raj", raj_kesz_kapu)]


def kesz_kapuk() -> list[str]:
    return [n for n, _ in _KESZ_KAPUK]


def bizonyitek_kartya(k: KeszKontextus) -> dict:
    """A kártya a bizonyítéknapló alakjában: `munka` = `munkasor:<id>` (a napló kulcsa), és ha a kártya adata
    megadja, `ellenorzo_parancsok` / `elvart_hatokor`."""
    adat = k.kartya.get("adat") or {}
    d = {"id": k.kartya.get("id"), "munka": f"munkasor:{k.kartya.get('id')}", "cim": k.kartya.get("cim"),
         "atnezesbol": k.atnezesbol}
    for x in ("ellenorzo_parancsok", "elvart_hatokor"):
        if adat.get(x):
            d[x] = adat[x]
    return d


def kesz_kapu_bizonyitekkal(nev: str, fn: Callable[[dict, list], tuple]) -> None:
    """Egy `(kartya, bizonyitek) → (ok, indok)` alakú kapu (a h2-kapu `bizonyiteknaplo.kesz_kapu`-ja) a láncba —
    a bekötés egy sor: `munkasor.kesz_kapu_bizonyitekkal("bizonyitek", bizonyiteknaplo.kesz_kapu)`."""
    def kapu(k: KeszKontextus) -> Optional[str]:
        ok, indok = fn(bizonyitek_kartya(k), list(k.bizonyitek or []))
        return None if ok else (str(indok or "nincs igazolva"))
    kesz_kapu_hozzaad(nev, kapu)


_BIZONYITEK_KULCSOK = ("eszkoz", "eredmeny", "args", "parancs", "exit_code", "kimenet", "pipeline_status", "teszt",
                       "termek", "hivatkozas", "teljes")
BIZONYITEK_MAX = 30
BIZONYITEK_KAR = 2_000


def bizonyitek_tisztit(elemek) -> list[dict]:
    """A futtató bizonyítékai tárolható alakban: csak a napló alakjai, mezőnként 2000 karakter, futásonként 30."""
    ki = []
    for x in (elemek or [])[-BIZONYITEK_MAX:]:
        if not isinstance(x, dict):
            continue
        d = {}
        for kulcs in _BIZONYITEK_KULCSOK:
            if kulcs in x:
                v = x[kulcs]
                d[kulcs] = _rovid(v, BIZONYITEK_KAR) if isinstance(v, str) else v
        if d.get("eszkoz") or d.get("parancs") is not None or isinstance(d.get("teszt"), dict) or d.get("termek"):
            ki.append(json.loads(json.dumps(d, ensure_ascii=False, default=str)))
    return ki


def _kapu_itel(ctx: KeszKontextus) -> tuple[Optional[str], str]:
    for nev, fn in list(_KESZ_KAPUK):
        try:
            ok = fn(ctx)
        except Exception as e:  # noqa: BLE001 — zárt hibázás: a kapu hibája elutasítás
            logger.warning("munkasor: a(z) %s kész-kapu hibát adott: %s", nev, e)
            return f"a(z) {nev} kész-kapu hibát adott ({type(e).__name__}) — ellenőrzés nélkül nincs kész", nev
        if ok:
            return str(ok), nev
    return None, ""


def jelzes_horog_hozzaad(nev: str, fn: Callable[[str, dict], None]) -> None:
    """Jelzés-horog: `fn(fajta, adat)`, fajta ∈ zarolva | elakadt | hurok | keret | tabla_kesz. Sosem dobhat
    (a hibája naplózva, a kártya állapota már véglegesítve)."""
    global _JELZES_HORGOK
    _JELZES_HORGOK = [(n, f) for n, f in _JELZES_HORGOK if n != nev] + [(nev, fn)]


def jelzes_horog_torol(nev: str) -> None:
    global _JELZES_HORGOK
    _JELZES_HORGOK = [(n, f) for n, f in _JELZES_HORGOK if n != nev]


def _jelez_most(fajta: str, adat: dict) -> None:
    for nev, fn in list(_JELZES_HORGOK):
        try:
            fn(fajta, dict(adat))
        except Exception as e:  # noqa: BLE001 — a horog hibája nem állíthatja meg a munkasort
            logger.warning("munkasor: a(z) %s jelzés-horog hibát adott: %s", nev, e)


def _jelez(t, fajta: str, kartya: Optional[dict], **adat) -> None:
    """Jelzés a tranzakció VÉGÉRE ütemezve (a véglegesítés után megy ki; visszagörgetésnél el sem indul)."""
    d = {"fajta": fajta, **adat}
    if kartya is not None:
        d.update(kartya_id=kartya.get("id"), tabla_id=kartya.get("tabla_id"), cim=kartya.get("cim"),
                 szerep=kartya.get("szerep"))
        _esemeny(t, kartya, "jelzes", {k: v for k, v in d.items() if k not in ("cim",)})
    fuggo = getattr(t, "_fuggo_jelzes", None)
    if fuggo is None:
        fuggo = []
        setattr(t, "_fuggo_jelzes", fuggo)
    fuggo.append((fajta, d))


@contextlib.contextmanager
def _tx(tx=None):
    """EGY írási tranzakció (a Hermes `write_txn`-je). Ha a hívó már tranzakcióban van, azt használja (a gráf-építés
    így egyetlen véglegesítés: a diszpécser soha nem lát félkész gráfot). A jelzések a legkülső véglegesítés után."""
    if tx is not None:
        yield tx
        return
    with tar().tx() as t:
        yield t
    for fajta, d in getattr(t, "_fuggo_jelzes", None) or []:
        _jelez_most(fajta, d)


# ══ 5. KIS SEGÉDEK (a Hermes privát függvényei) ════════════════════════════════════════════════════════════════

K, F, E, M, T, KAP = ("munkasor_kartya", "munkasor_futas", "munkasor_esemeny", "munkasor_megjegyzes",
                      "munkasor_tabla", "munkasor_kapcsolat")


def _esemeny(t, k: dict, fajta: str, adat: Optional[dict] = None, *, futas_id=None) -> int:
    return t.uj(E, {"kartya_id": int(k["id"]), "tabla_id": k.get("tabla_id"), "futas_id": futas_id, "fajta": fajta,
                    "adat": adat, "ido": _most()})


def _utolso_esemeny(t, kid, fajtak, futas_id=None) -> Optional[dict]:
    w = {"kartya_id": int(kid), "fajta": list(fajtak) if not isinstance(fajtak, str) else fajtak}
    if futas_id is not None:
        w["futas_id"] = int(futas_id)
    r = t.sorok(E, w, rend=[("id", "desc")], limit=1)
    return r[0] if r else None


def _nyitott_szulok(t, kid) -> list[tuple[int, str]]:
    """`(szülő, állapot)` minden nem lezárt (done/archived) közvetlen szülőre, szám szerint (kanban_db.unsatisfied_parents)."""
    ki = []
    for l in t.sorok(KAP, {"gyerek": int(kid)}):
        p = t.sor(K, l["szulo"])
        if p is not None and p["status"] not in LEZART:
            ki.append((int(p["id"]), p["status"]))
    return sorted(ki)


def _szulok_rendben(t, kid) -> bool:
    return not _nyitott_szulok(t, kid)


def _gyerekek(t, kid) -> list[int]:
    return [int(l["gyerek"]) for l in t.sorok(KAP, {"szulo": int(kid)})]


def _szulok(t, kid) -> list[int]:
    return [int(l["szulo"]) for l in t.sorok(KAP, {"gyerek": int(kid)})]


def _vegez_futast(t, k: dict, *, kimenet: str, status: Optional[str] = None, osszegzes=None, hiba=None,
                  metaadat=None, bizonyitek=None) -> Optional[int]:
    """A futó próbálkozás zárása (kanban_db._end_run); None, ha nem volt futás. A kártya `current_run_id`-je nullázódik:
    az invariáns („current_run_id NULL ⇔ a futás lezárt”) minden úton tart."""
    rid = k.get("current_run_id")
    if rid is None:
        return None
    r = t.sor(F, rid)
    if r is not None and r.get("veg") is None:
        t.ir(F, rid, status=status or kimenet, kimenet=kimenet, veg=_most(), claim_expires=None,
             osszegzes=_rovid(osszegzes, OSSZEGZES_MAX) if osszegzes is not None else r.get("osszegzes"),
             hiba=_rovid(hiba, HIBA_MAX * 8) if hiba is not None else r.get("hiba"),
             metaadat=metaadat if metaadat is not None else r.get("metaadat"),
             **({"bizonyitek": bizonyitek_tisztit(bizonyitek)} if bizonyitek else {}))
    t.ir(K, k["id"], current_run_id=None)
    k["current_run_id"] = None
    return int(rid)


_NINCS = object()


def _szintetikus_futas(t, k: dict, *, kimenet: str, osszegzes=None, hiba=None, metaadat=None, szerep=_NINCS) -> int:
    """Nulla hosszú lezárt futás a sosem foglalt kártya lezárásához (kanban_db._synthesize_ended_run): az átadás mezői
    így nem vesznek el a próbálkozás-történetből."""
    most = _most()
    return t.uj(F, {"kartya_id": int(k["id"]), "tabla_id": k["tabla_id"],
                    "szerep": k.get("szerep") if szerep is _NINCS else szerep, "status": kimenet,
                    "kimenet": kimenet, "kezdet": most, "veg": most,
                    "osszegzes": _rovid(osszegzes, OSSZEGZES_MAX) if osszegzes is not None else None,
                    "hiba": hiba, "metaadat": metaadat})


def _vegez_vagy_szintetikus(t, k, *, kimenet, status, osszegzes=None, metaadat=None, szintetikus: bool,
                            szerep=_NINCS, bizonyitek=None) -> Optional[int]:
    rid = _vegez_futast(t, k, kimenet=kimenet, status=status, osszegzes=osszegzes, metaadat=metaadat,
                        bizonyitek=bizonyitek)
    if rid is None and szintetikus:
        rid = _szintetikus_futas(t, k, kimenet=kimenet, osszegzes=osszegzes, metaadat=metaadat, szerep=szerep)
    return rid


def _ujra_status(t, k: dict, futas_id=None) -> str:
    """`review`, ha a futást átnézésből foglalták, különben `ready` (kanban_db._retry_status_for_run). Valós hiba,
    amit őriz: az összeomlás, az időtúllépés vagy a visszavétel csendben megvalósítói futássá tette az ellenőrit."""
    rid = futas_id if futas_id is not None else k.get("current_run_id")
    if rid is None:
        return "ready"
    r = t.sor(F, rid)
    return "review" if r and r.get("forras_status") == "review" else "ready"


def _ragados_blokk(t, kid) -> bool:
    """Igaz, ha a blokkot embernek kell feloldania (kanban_db._has_sticky_block): a legutóbbi blocked/unblocked esemény
    egy kifejezett blokk, vagy a feloldás óta egy `sticky` jelű kudarc-zár. Valós hiba (#28712): enélkül az
    `ujraszamol` ugyanabban a körben visszaengedte, és a kártya örökké újraindult."""
    e = _utolso_esemeny(t, kid, ("blocked", "unblocked"))
    if e and e["fajta"] == "blocked":
        return True
    felold = _utolso_esemeny(t, kid, "unblocked")
    gu = t.sorok(E, {"kartya_id": int(kid), "fajta": "gave_up", "id": (">", felold["id"] if felold else 0)},
                 rend=[("id", "desc")], limit=1)
    return bool(gu) and bool((gu[0].get("adat") or {}).get("sticky"))


def _folytatas_status(t, kid) -> str:
    """`review`, ha a legutóbbi életciklus-esemény átnézésre utal, különben `ready` (kanban_db._resume_status_from_events)."""
    e = _utolso_esemeny(t, kid, ("blocked", "block_loop_detected", "dependency_wait", "gave_up", "unblocked",
                                 "changes_requested", "status", "reclaimed", "stale", "timed_out", "crashed",
                                 "spawn_failed", "ujraindulas"))
    adat = (e or {}).get("adat") or {}
    for kulcs in ("resume_status", "retry_status", "source_status"):
        if adat.get(kulcs) == "review":
            return "review"
    return "ready"


def _foglalas_el(k: dict) -> bool:
    """Élő-e a futó kártya foglalása (a `_claim_is_live` megfelelője: a PID helyett a lejárat a tanú; a lejárt, de élő
    munkásét a diszpécser meghosszabbítja, így a lejárat itt megbízható)."""
    return bool(k.get("status") == "running" and k.get("claim_lock") and (k.get("claim_expires") or 0) >= _most())


def _hatar(k: dict, failure_limit: Optional[int]) -> tuple[int, str]:
    if k.get("max_retries") is not None:
        return int(k["max_retries"]), "kartya"
    return int(failure_limit if failure_limit is not None else kudarc_hatar()), "diszpecser"


# ══ 6. TÁBLÁK ═══════════════════════════════════════════════════════════════════════════════════════════════════

def tabla_letrehoz(cim: str, *, cel: str = "", fokonyv_id=None, berlo: Optional[str] = None, letrehozta: str = "",
                   keret_usd: Optional[float] = None, idempotencia: Optional[str] = None, adat: Optional[dict] = None,
                   tx=None) -> dict:
    """Új tábla (a kemény határ). `fokonyv_id`: a főkönyvi feladat/ügy, ahová a kész munka eredménye visszafut.
    `idempotencia`: ugyanazzal a kulccsal a meglévőt adja (az újrapróbált automatizmus nem kettőz)."""
    if not str(cim or "").strip():
        raise MunkasorHiba("a tábla címe kötelező")
    with _tx(tx) as t:
        if idempotencia:
            r = t.sorok(T, {"idempotencia": idempotencia}, limit=1)
            if r:
                return r[0]
        tid = t.uj(T, {"cim": _rovid(cim.strip(), 200), "cel": cel or "", "fokonyv_id": fokonyv_id,
                       "berlo": berlo, "letrehozta": letrehozta or "", "letrehozva": _most(), "status": "nyitott",
                       "keret_usd": keret_usd, "koltes_usd": 0.0, "idempotencia": idempotencia, "adat": adat or {}})
        return t.sor(T, tid)


def tabla(tid) -> Optional[dict]:
    with _tx() as t:
        return t.sor(T, int(tid))


def tablak(*, nyitott: bool = True, fokonyv_id=None, limit: int = 50) -> list[dict]:
    w: dict = {}
    if nyitott:
        w["status"] = "nyitott"
    if fokonyv_id is not None:
        w["fokonyv_id"] = int(fokonyv_id)
    with _tx() as t:
        return t.sorok(T, w, rend=[("id", "desc")], limit=limit)


def _tabla_ellenoriz(t, tabla_id) -> Optional[dict]:
    """A tábla vége: a ZÁRÓ kártya (`zaro_id`: bontásnál a gyökér, rajnál az összegző, kézzel `zaro_beallit`) kész →
    a tábla `kesz`. Záró kártya nélkül a tábla NEM zárul magától: a fokozatosan töltött tábla (a Faber) nem csukódhat
    be az első üres pillanatban. → a lezárt tábla vagy None."""
    tb = t.sor(T, tabla_id, zarol=True)
    if tb is None or tb["status"] != "nyitott" or not tb.get("zaro_id"):
        return None
    g = t.sor(K, tb["zaro_id"])
    if not (g and g["status"] == "done"):
        return None
    t.ir(T, tb["id"], status="kesz", lezarva=_most())
    tb.update(status="kesz")
    return tb


def zaro_beallit(tabla_id, kid) -> bool:
    """A tábla záró kártyája: ha ez kész, a tábla kész, és az eredménye visszafut a főkönyvi feladatba."""
    with _tx() as t:
        tb = t.sor(T, int(tabla_id), zarol=True)
        k = t.sor(K, int(kid))
        if tb is None or k is None or int(k["tabla_id"]) != int(tabla_id):
            return False
        t.ir(T, tb["id"], zaro_id=int(kid))
        return True


def tabla_lezar(tid, *, ok: str = "") -> bool:
    """A tábla archiválása: a nyitott kártyák `archived`, a futó futás `reclaimed` kimenettel zárul (a Hermes
    `archive_task`-ja kártyánként). A futó Bridge-munkást a bekötés szakítja meg."""
    with _tx() as t:
        tb = t.sor(T, int(tid), zarol=True)
        if tb is None or tb["status"] == "lezarva":
            return False
        for k in t.sorok(K, {"tabla_id": int(tid), "status": list(NYITOTT)}, zarol=True):
            t.ir(K, k["id"], status="archived", claim_lock=None, claim_expires=None)
            rid = _vegez_futast(t, k, kimenet="reclaimed", status="reclaimed", osszegzes="a tábla lezárva")
            _esemeny(t, k, "archived", {"ok": ok or None}, futas_id=rid)
        t.ir(T, tb["id"], status="lezarva", lezarva=_most(), adat={**(tb.get("adat") or {}), "lezaras_oka": ok})
    return True


# ══ 7. KÁRTYA: létrehozás, kapcsolat ═══════════════════════════════════════════════════════════════════════════

def letrehoz(tabla_id, cim: str, *, leiras: Optional[str] = None, szerep: Optional[str] = None,
             ellenor: Optional[str] = None, szulok: Iterable = (), triage: bool = False, berlo: Optional[str] = None,
             prioritas: int = 0, letrehozta: Optional[str] = None, idempotencia: Optional[str] = None,
             max_retries: Optional[int] = None, max_futas_s: Optional[int] = None, kezdo: Optional[str] = None,
             adat: Optional[dict] = None, tx=None) -> int:
    """Új kártya (kanban_db.create_task). Állapot: `ready`, ha minden szülő kész, különben `todo`; `triage=True` →
    `triage`; `kezdo="blocked"` → emberre parkolva. `idempotencia`: nem archivált kártya ugyanazzal a kulccsal → az.

    A TÁBLA KEMÉNY HATÁR: szülő csak ugyanarról a tábláról lehet (más tábla kártyája → `MunkasorHiba`). Valós hiba,
    amit a Hermes ezzel őriz: a munkás csak a saját tábláját láthatja, a táblák közti kapcsolat ezt átszúrná. A BÉRLŐ
    puha: explicit > az első szülőé > a tábláé."""
    if not str(cim or "").strip():
        raise MunkasorHiba("a kártya címe kötelező")
    if kezdo not in (None, "blocked", "scheduled"):
        raise MunkasorHiba("kezdo: None, 'blocked' vagy 'scheduled'")
    szulok = tuple(dict.fromkeys(int(p) for p in (szulok or ()) if p))
    with _tx(tx) as t:
        tb = t.sor(T, int(tabla_id))
        if tb is None:
            raise MunkasorHiba(f"ismeretlen tábla: {tabla_id}")
        if tb["status"] != "nyitott":
            raise MunkasorHiba(f"a tábla #{tabla_id} már {tb['status']}: új kártya nem kerülhet rá")
        if idempotencia:
            r = t.sorok(K, {"idempotencia": idempotencia, "status": ("!=", "archived")}, rend=[("id", "desc")],
                        limit=1)
            if r:
                return int(r[0]["id"])
        sorok = {}
        for p in szulok:
            r = t.sor(K, p)
            if r is None:
                continue
            if int(r["tabla_id"]) != int(tabla_id):
                raise MunkasorHiba(f"a tábla kemény határ: {jel(p)} a #{r['tabla_id']} tábláé, nem a #{tabla_id}-é")
            sorok[p] = {"status": r["status"], "tenant": r.get("berlo")}
        try:
            status, berlo = initial_task_state(sorok, szulok, kezdo or "running", triage, berlo)
        except ValueError as e:
            raise MunkasorHiba(str(e)) from e
        if kezdo == "scheduled":
            status = "scheduled"
        berlo = berlo if berlo is not None else tb.get("berlo")
        most = _most()
        kid = t.uj(K, {"tabla_id": int(tabla_id), "cim": _rovid(cim.strip(), 200), "leiras": leiras,
                       "szerep": (szerep or "").strip() or None, "ellenor": (ellenor or "").strip() or None,
                       "status": status, "prioritas": int(prioritas or 0), "letrehozta": letrehozta,
                       "letrehozva": most, "berlo": berlo, "idempotencia": idempotencia,
                       "consecutive_failures": 0, "max_retries": max_retries, "max_futas_s": max_futas_s,
                       "block_recurrences": 0, "adat": adat or {}})
        k = t.sor(K, kid)
        for p in szulok:
            t.uj(KAP, {"tabla_id": int(tabla_id), "szulo": p, "gyerek": kid})
        _esemeny(t, k, "created", {"szerep": k["szerep"], "status": status, "parents": list(szulok),
                                   "berlo": berlo, "letrehozta": letrehozta})
        if status == "blocked":
            _esemeny(t, k, "blocked", {"reason": "initial_status", "status": "blocked",
                                       "actor": letrehozta or "user"})
        if status == "todo":
            # Nyitott szülő mögé parkolva: az ok kimondva, ahogy a kapcsolásnál — a tábla soha nem mutat megmagyarázatlan
            # várakozót (kanban_db.create_task).
            gating = [p for p in szulok if sorok.get(p, {}).get("status") not in LEZART]
            if gating:
                _esemeny(t, k, "dependency_wait", {"reason": "parent_not_done", "parent": gating[0]})
        return int(kid)


def _korlesz(t, szulo: int, gyerek: int) -> bool:
    """Igaz, ha `szulo` már leszármazottja `gyerek`-nek (kanban_db._would_cycle) — a kör minden érintettet örökre
    `todo`-ban hagyna."""
    lattam, verem = set(), [gyerek]
    while verem:
        n = verem.pop()
        if n == szulo:
            return True
        if n in lattam:
            continue
        lattam.add(n)
        verem.extend(_gyerekek(t, n))
    return False


def kapcsol(szulo, gyerek, *, futas_id=None, tx=None) -> dict:
    """`szulo → gyerek` függőség (kanban_db.link_tasks). → {"gated": True}, ha egy `ready` gyereket `todo`-ba tett.

    Futó gyereket nem kapcsol (a már elkezdett munkát utólag nem kapuzhatja) — kivéve a saját futását (`futas_id`).
    Két tábla kártyája nem kapcsolható (kemény határ)."""
    szulo, gyerek = int(szulo), int(gyerek)
    if szulo == gyerek:
        raise MunkasorHiba("egy kártya nem függhet önmagától")
    with _tx(tx) as t:
        p = t.sor(K, szulo)
        c = t.sor(K, gyerek, zarol=True)
        if p is None or c is None:
            raise MunkasorHiba(f"ismeretlen kártya: {', '.join(jel(x) for x, y in ((szulo, p), (gyerek, c)) if y is None)}")
        if int(p["tabla_id"]) != int(c["tabla_id"]):
            raise MunkasorHiba("a tábla kemény határ: két tábla kártyája nem kapcsolható")
        if c["status"] == "running" and (futas_id is None or c.get("current_run_id") != int(futas_id)):
            raise MunkasorHiba(f"{jel(szulo)} → {jel(gyerek)} nem kapcsolható: a gyerek már fut")
        if _korlesz(t, szulo, gyerek):
            raise MunkasorHiba(f"{jel(szulo)} → {jel(gyerek)} kört csinálna")
        if not t.sorok(KAP, {"szulo": szulo, "gyerek": gyerek}, limit=1):
            t.uj(KAP, {"tabla_id": int(c["tabla_id"]), "szulo": szulo, "gyerek": gyerek})
        gated = False
        if p["status"] not in LEZART and c["status"] == "ready":
            t.ir(K, gyerek, status="todo")
            gated = True
            _esemeny(t, c, "dependency_wait", {"reason": "parent_not_done", "demoted": True, "parent": szulo})
        _esemeny(t, c, "linked", {"parent": szulo, "child": gyerek})
        return {"gated": gated}


# ══ 8. FÜGGŐSÉG-FELOLDÁS (todo → ready) ════════════════════════════════════════════════════════════════════════

def ujraszamol(*, failure_limit: Optional[int] = None, tabla_id=None, tx=None) -> int:
    """`todo`/`blocked` → `ready` (vagy `review`), ha minden szülő kész/archivált (kanban_db.recompute_ready); → a
    száma.

    A `blocked` kimarad, ha (a) ragadós (kifejezett blokk vagy a keret — csak `felold` engedi ki), vagy (b) a kudarc-
    számláló elérte a határt. Valós hiba, amit (b) őriz: határon túli automatikus visszaengedés nélkül a zár sosem
    zárna (blokk → vissza → újraindul → elfogy → blokk, örökké). A számláló megmarad, a ciklusok közt gyűlik."""
    w: dict = {"status": ["todo", "blocked"]}
    if tabla_id is not None:
        w["tabla_id"] = int(tabla_id)
    db = 0
    with _tx(tx) as t:
        for r in t.sorok(K, w, zarol=True, kihagy_zarolt=True):
            if r["status"] == "blocked" and _ragados_blokk(t, r["id"]):
                continue
            if not _szulok_rendben(t, r["id"]):
                continue
            folyt = _folytatas_status(t, r["id"])
            if r["status"] == "blocked":
                hatar, _ = _hatar(r, failure_limit)
                if int(r.get("consecutive_failures") or 0) >= hatar:
                    continue
            t.ir(K, r["id"], status=folyt)
            _esemeny(t, r, "promoted", {"status": folyt} if folyt != "ready" else None)
            db += 1
    return db


# ══ 9. FOGLALÁS, ÉLETJEL, KIHÚZÁS ═════════════════════════════════════════════════════════════════════════════

def _foglal_tx(t, kid: int, forras: str, *, munkas: str, peldany: Optional[str], ttl_s: Optional[float],
               szerep: Optional[str]) -> Optional[dict]:
    """`forras → running` sorzár alatt; None, ha vesztett (a Hermes CAS-a: `WHERE status = forras AND claim_lock IS
    NULL`). ATOMOS FOGLALÁS — valós hiba, amit őriz: két diszpécser (a Railway-deploy átfedésében két Bridge-példány)
    ugyanazt a kártyát kétszer indítaná. Postgresben a `FOR UPDATE` sorzár: a második foglaló megvárja az elsőt, és
    utána már `running`-ot lát."""
    k = t.sor(K, kid, zarol=True)
    if k is None or k["status"] != forras or k.get("claim_lock") is not None:
        return None
    if szerep is not None and k.get("szerep") != szerep:
        return None       # azóta máshoz rendelték: a kapuk után a CAS veszít (#147534)
    if not _szulok_rendben(t, kid):
        # EGY kényszerítési pont: soha nem ready → running nyitott szülővel, bárki tette is `ready`-be (RCA t_a6acd07d).
        t.ir(K, kid, status="todo")
        if forras == "ready":
            _esemeny(t, k, "claim_rejected", {"reason": "parents_not_done"})
        else:
            _esemeny(t, k, "dependency_wait", {"reason": "parent_reopened", "source_status": "review"})
        return None
    if forras == "ready" and k.get("current_run_id"):
        # szivárgó korábbi futás zárása, hogy a foglalás ne hagyja árván (kanban_db._reclaim_dangling_run)
        _vegez_futast(t, k, kimenet="reclaimed", status="reclaimed", osszegzes="invariant recovery on re-claim")
    most = _most()
    zar = _claimer(munkas, peldany)
    lejar = most + foglalas_ttl_s(ttl_s)
    rid = t.uj(F, {"kartya_id": kid, "tabla_id": k["tabla_id"], "szerep": k.get("szerep"), "status": "running",
                   "forras_status": forras, "claim_lock": zar, "claim_expires": lejar, "munkas": munkas,
                   "peldany": peldany, "munkas_indult": most, "eletjel": most, "max_futas_s": k.get("max_futas_s"),
                   "kezdet": most, "usd": 0.0})
    t.ir(K, kid, status="running", claim_lock=zar, claim_expires=lejar, elkezdve=k.get("elkezdve") or most,
         current_run_id=rid, last_heartbeat_at=most)
    _esemeny(t, k, "claimed", {"lock": zar, "expires": lejar, "run_id": rid, "munkas": munkas,
                               **({"source_status": "review"} if forras == "review" else {})}, futas_id=rid)
    return t.sor(K, kid)


def foglal(kid, *, munkas: str, peldany: Optional[str] = PELDANY, ttl_s: Optional[float] = None,
           szerep: Optional[str] = None) -> Optional[dict]:
    """`ready → running` (kanban_db.claim_task): a frissített kártya (benne `current_run_id`, `claim_lock`), vagy None."""
    with _tx() as t:
        return _foglal_tx(t, int(kid), "ready", munkas=munkas, peldany=peldany, ttl_s=ttl_s, szerep=szerep)


def foglal_atnezes(kid, *, munkas: str, peldany: Optional[str] = PELDANY, ttl_s: Optional[float] = None,
                   szerep: Optional[str] = None) -> Optional[dict]:
    """`review → running` ÚJ futással (kanban_db.claim_review_task): az ellenőr futása külön a megvalósítóétól."""
    with _tx() as t:
        return _foglal_tx(t, int(kid), "review", munkas=munkas, peldany=peldany, ttl_s=ttl_s, szerep=szerep)


def felvesz(*, munkas: str, szerepek: Iterable[str], tabla_id=None, peldany: Optional[str] = None,
            ttl_s: Optional[float] = None) -> Optional[dict]:
    """A KÖVETKEZŐ kártya kihúzása egy munkásnak (külső munkás API-ja, a Faber): az átnézésre váró előbb, aztán az
    induló, prioritás és sorszám szerint, `FOR UPDATE SKIP LOCKED`-del — két egyidejű kihúzó nem várja egymást, és
    nem kapja ugyanazt. → a foglalt kártya vagy None."""
    szerepek = [s for s in dict.fromkeys(str(x).strip() for x in (szerepek or ())) if s]
    if not szerepek:
        return None
    with _tx() as t:
        for sav in ("review", "ready"):
            probalt: list[int] = []
            for _ in range(10):
                w: dict = {"status": sav, "szerep": szerepek, "claim_lock": None}
                if tabla_id is not None:
                    w["tabla_id"] = int(tabla_id)
                if probalt:
                    w["id"] = ("nin", probalt)
                # EGYSZERRE EGY sor zárolása: a `LIMIT 10 FOR UPDATE SKIP LOCKED` mind a tízet zárolná, és a második
                # kihúzó üres kézzel menne el, miközben volt szabad kártya (mérve az eldobható PG-n, 12-02)
                jelolt = t.sorok(K, w, rend=[("prioritas", "desc"), ("id", "asc")], limit=1, zarol=True,
                                 kihagy_zarolt=True)
                if not jelolt:
                    break
                jelolt = jelolt[0]
                probalt.append(int(jelolt["id"]))
                tb = t.sor(T, jelolt["tabla_id"])
                if tb is None or tb["status"] != "nyitott":
                    continue
                k = _foglal_tx(t, int(jelolt["id"]), sav, munkas=munkas, peldany=peldany, ttl_s=ttl_s,
                               szerep=jelolt.get("szerep"))
                if k is not None:
                    return k
    return None


def eletjel(kid, *, futas_id=None, megjegyzes: Optional[str] = None, ttl_s: Optional[float] = None) -> bool:
    """Életjel: a foglalás hosszabbítása + `last_heartbeat_at` (kanban_db.heartbeat_claim + heartbeat_worker). Hamis, ha
    a kártya nem fut, vagy a futás már nem az övé. Valós hiba, amit a `futas_id` őriz (Hermes: „stale run cannot block
    or heartbeat new attempt”): a visszavett régi munkás életjele a NEW futást tartaná életben."""
    with _tx() as t:
        k = t.sor(K, int(kid), zarol=True)
        if k is None or k["status"] != "running" or not k.get("current_run_id"):
            return False
        if futas_id is not None and int(k["current_run_id"]) != int(futas_id):
            return False
        most = _most()
        lejar = most + foglalas_ttl_s(ttl_s)
        t.ir(K, k["id"], last_heartbeat_at=most, claim_expires=lejar)
        t.ir(F, k["current_run_id"], eletjel=most, claim_expires=lejar)
        if megjegyzes:
            _esemeny(t, k, "heartbeat", {"note": _rovid(megjegyzes, 400)}, futas_id=k["current_run_id"])
        return True


def futas_koltes(futas_id, usd: float) -> None:
    """A futás költése (a munkás számlájából, menet közben vagy a végén)."""
    with _tx() as t:
        r = t.sor(F, int(futas_id), zarol=True)
        if r is not None:
            t.ir(F, r["id"], usd=round(float(usd or 0), 6))


# ══ 10. KÉSZ (a kész-kapun át) ═════════════════════════════════════════════════════════════════════════════════

_JEL_PROZA = re.compile(r"(?<![\w#])#M(\d{1,9})\b")
REVIEW_APPROVED_NOTE = "Review approved without additional evidence."


def _letrehozott_ellenoriz(t, k: dict, ids) -> tuple[list, list]:
    """`(igazolt, fantom)` (kanban_db._verify_created_cards): igazolt, ha létezik, ugyanazon a táblán van, és ez a
    munkás hozta létre (a szerepe vagy a kártyája jele), vagy a kártya gyereke. Nem módosít."""
    rendezett = list(dict.fromkeys(str(x).strip().lstrip("#").lstrip("Mm") for x in (ids or []) if str(x).strip()))
    if not rendezett:
        return [], []
    gyerekek = set(_gyerekek(t, k["id"]))
    igazolt, fantom = [], []
    for c in rendezett:
        r = t.sor(K, int(c)) if c.isdigit() else None
        ok = r is not None and int(r["tabla_id"]) == int(k["tabla_id"]) and (
            (k.get("szerep") and r.get("letrehozta") == k.get("szerep")) or r.get("letrehozta") == jel(k["id"])
            or int(r["id"]) in gyerekek)
        (igazolt if ok else fantom).append(int(c) if c.isdigit() else c)
    return igazolt, fantom


def kesz(kid, *, osszegzes: Optional[str] = None, eredmeny: Optional[str] = None, metaadat: Optional[dict] = None,
         letrehozott: Optional[Iterable] = None, futas_id=None, eroltetett: bool = False,
         ki: Optional[str] = None, bizonyitek: Optional[list] = None) -> dict:
    """`running|ready|blocked|review → done` (kanban_db.complete_task), a kész-kapun át. → {"ok", "status", "ok_szoveg"}.

    * Nyitott szülővel nem zár (a szülő közben újranyílhatott) — a válasz megnevezi a szülőket.
    * Élő foglalást csak a saját futása (`futas_id`) vagy `eroltetett` zárhat (`LiveClaimError`).
    * ELLENŐRÖS kártyán a megvalósító „kész”-e ÁTNÉZÉS-KÉRÉS lesz (`atiranyitva`): a `done`-t csak az ellenőr futása
      (review → running) vagy az átnézésből jövő emberi jóváhagyás adhatja. (Bridge-kiegészítés: a Hermesben ezt csak
      a prompt kéri; nálunk a „kész csak igazolással” gépi.)
    * A KÉSZ-KAPU elutasítása `KeszElutasitva`: az esemény megmarad, a kártya érintetlen, a munkás újrapróbálhat.
    * Siker: a kudarc-számláló nullázódik, a gyerekek felszabadulnak (`ujraszamol`), és ha ez volt a tábla záró
      kártyája, a tábla kész — `tabla_kesz` jelzés (a főkönyvi feladatba itt fut vissza az eredmény)."""
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid)
        if k is None:
            return {"ok": False, "status": None, "ok_szoveg": "ismeretlen kártya"}
        nyitott = _nyitott_szulok(t, kid)
        if nyitott:
            return {"ok": False, "status": k["status"], "ok_szoveg": "nyitott szülők: " + ", ".join(
                f"{jel(p)} ({s})" for p, s in nyitott) + " — előbb azok zárjanak (done vagy archived)"}
        futas = t.sor(F, k["current_run_id"]) if k.get("current_run_id") else None
        atnezesbol = k["status"] == "review" or bool(futas and futas.get("forras_status") == "review")
        atiranyit = bool(k.get("ellenor")) and not atnezesbol and k["status"] in ("running", "ready")
        igazolt, fantom = _letrehozott_ellenoriz(t, k, letrehozott)
        tb = t.sor(T, k["tabla_id"]) or {}
        # a kártya korábbi futásainak bizonyítéka (a megvalósítóé az ellenőr jóváhagyásakor) + a mostani futásé
        korabbi = [b for r in t.sorok(F, {"kartya_id": kid}) for b in (r.get("bizonyitek") or [])]
    if atiranyit:
        if fantom:
            _kesz_elutasit(kid, hermes_kesz_kapu(KeszKontextus(k, tb, futas, osszegzes, eredmeny, metaadat,
                                                               fantom=fantom)) or "fantom", "hermes")
        ok, ok_szoveg = atnezest_ker(kid, osszegzes=osszegzes or eredmeny, metaadat=metaadat, futas_id=futas_id,
                                     eroltetett=eroltetett, bizonyitek=bizonyitek)
        return {"ok": ok, "status": "review" if ok else k["status"], "atiranyitva": True, "ok_szoveg": ok_szoveg}
    ctx = KeszKontextus(kartya=k, tabla=tb, futas=futas, osszegzes=osszegzes, eredmeny=eredmeny, metaadat=metaadat,
                        letrehozott=igazolt, fantom=fantom, atnezesbol=atnezesbol, ki=ki,
                        bizonyitek=korabbi + bizonyitek_tisztit(bizonyitek))
    elutasitas, kapu = _kapu_itel(ctx)
    if elutasitas:
        _kesz_elutasit(kid, elutasitas, kapu, osszegzes=osszegzes)
    most = _most()
    with _tx() as t:
        if not _szulok_rendben(t, kid):      # kemény invariáns az átnézés jóváhagyásánál is (szülő újranyílt)
            return {"ok": False, "status": None, "ok_szoveg": "egy szülő közben újranyílt"}
        k = t.sor(K, kid, zarol=True)
        elozo = k["status"]
        if futas_id is None and not eroltetett and _foglalas_el(k):
            raise LiveClaimError(kid)
        if elozo not in ("running", "ready", "blocked", "review"):
            return {"ok": False, "status": elozo, "ok_szoveg": "ismeretlen futás, vagy már lezárt"}
        if futas_id is not None and k.get("current_run_id") != int(futas_id):
            return {"ok": False, "status": elozo, "ok_szoveg": "a futás már nem a kártyáé (visszavették)"}
        t.ir(K, kid, status="done", eredmeny=_rovid(eredmeny, EREDMENY_MAX) if eredmeny is not None else k.get(
            "eredmeny"), befejezve=most, claim_lock=None, claim_expires=None, block_kind=None, block_recurrences=0,
             consecutive_failures=0, last_failure_error=None)
        atadas = osszegzes if osszegzes is not None else eredmeny
        rid = _vegez_futast(t, k, kimenet="completed", status="done", osszegzes=atadas, metaadat=metaadat,
                            bizonyitek=bizonyitek)
        if rid is None and (osszegzes or metaadat or eredmeny or elozo == "review"):
            s_o, s_m = atadas, metaadat
            if elozo == "review" and not s_o and not s_m:
                s_o, s_m = REVIEW_APPROVED_NOTE, {"source_status": "review", "approval": "manual"}
            rid = _szintetikus_futas(t, k, kimenet="completed", osszegzes=s_o, metaadat=s_m)
        esem = atadas or (REVIEW_APPROVED_NOTE if elozo == "review" else None)
        _esemeny(t, k, "completed", {"result_len": len(eredmeny or ""), "summary": _elso_sor(esem) or None,
                                     "created_cards": igazolt or None, "ki": ki}, futas_id=rid)
        # tanácsadó jel: a prózában hivatkozott, nem létező kártyaszám (kanban_db._flag_phantom_prose_refs)
        hiv = [int(x) for x in dict.fromkeys(_JEL_PROZA.findall(f"{osszegzes or ''}\n{eredmeny or ''}"))]
        fantom_proza = [x for x in hiv if t.sor(K, x) is None]
        if fantom_proza:
            _esemeny(t, k, "phantom_hivatkozas", {"ids": fantom_proza}, futas_id=rid)
    ujraszamol(tabla_id=k["tabla_id"])          # külön tranzakció: a gyerekek már `done`-t látnak
    with _tx() as t:
        tb = _tabla_ellenoriz(t, k["tabla_id"])
        if tb is not None:
            zaro = t.sor(K, kid)
            _jelez(t, "tabla_kesz", zaro, fokonyv_id=tb.get("fokonyv_id"), tabla_cim=tb.get("cim"),
                   eredmeny=_rovid(eredmeny or osszegzes or "", EREDMENY_MAX))
    return {"ok": True, "status": "done", "ok_szoveg": ""}


def _kesz_elutasit(kid: int, ok: str, kapu: str, *, osszegzes: Optional[str] = None):
    """Az elutasítás saját kis tranzakcióban marad meg (auditálható), aztán `KeszElutasitva` — a kártya érintetlen."""
    with _tx() as t:
        k = t.sor(K, kid)
        if k is not None:
            _esemeny(t, k, "kesz_elutasitva", {"ok": _rovid(ok, 600), "kapu": kapu,
                                               "summary_preview": _elso_sor(osszegzes, 200) or None},
                     futas_id=k.get("current_run_id"))
    raise KeszElutasitva(kid, ok, kapu)


def raj_kesz_kapu(k: KeszKontextus) -> Optional[str]:
    """A raj ellenőre CSAK `{"gate": "pass"}` metaadattal zárhat (kanban_swarm: „complete only with metadata
    {"gate": "pass"} when evidence is sufficient; otherwise block”). A Hermesben ez prompt; nálunk gépi (a Bridge
    kiegészítése: az összegző soha nem indul ellenőrizetlen rajon)."""
    if (k.kartya.get("adat") or {}).get("raj_szerep") == "ellenor":
        if (k.metaadat or {}).get("gate") != "pass":
            return 'a raj ellenőre csak `metaadat: {"gate": "pass"}`-szal zárhat; ha hiányos, `blokk` a pontos hiánnyal'
    return None


_KESZ_KAPUK.append(("raj", raj_kesz_kapu))


# ══ 11. BLOKK (fajta szerinti útválasztás) ════════════════════════════════════════════════════════════════════

def _route_block(kind: Optional[str], reason: Optional[str], source_status: str, *, prev_kind: Optional[str],
                 prev_recurrences: int) -> tuple[str, str, dict, dict]:
    """`(új állapot, esemény, mezők, adat)` (kanban_db._route_block). A `dependency` soha nem kerül az emberi `blocked`
    vödörbe: `todo`-ban vár (a cron soha nem látja „feloldandónak”). A többi fajta számolja az ismétlődést: a blokk
    csak running/ready-ből jöhet (egy feloldás UTÁN), így ugyanaz a tárolt fajta = blokk → feloldás → újra blokk
    ugyanazért. `BLOCK_RECURRENCE_LIMIT`-nél `triage` (ember kell). A `keret` (Bridge) nem a kártya hibája: nem számol."""
    payload: dict = {"reason": reason, "kind": kind, "source_status": source_status}
    if kind == "dependency":
        return "todo", "dependency_wait", {"block_kind": kind}, payload
    if kind == BLOKK_KERET:
        return "blocked", "blocked", {"block_kind": kind}, payload
    recurrences = prev_recurrences + 1 if prev_kind == kind else 1
    payload = {"reason": reason, "kind": kind, "recurrences": recurrences, "source_status": source_status}
    mezok = {"block_kind": kind, "block_recurrences": recurrences}
    if recurrences >= BLOCK_RECURRENCE_LIMIT:
        payload["limit"] = BLOCK_RECURRENCE_LIMIT
        return "triage", "block_loop_detected", mezok, payload
    return "blocked", "blocked", mezok, payload


def blokk(kid, *, ok: Optional[str] = None, fajta: Optional[str] = None, futas_id=None) -> bool:
    """`running|ready → blocked` (vagy `todo` / `triage`, `_route_block` szerint) (kanban_db.block_task). Igaz, ha
    átment.

    * `dependency` nyitott szülő nélkül → `needs_input` (ragadós): `todo`-ban az `ujraszamol` a következő körben
      kontextus nélkül újraindítaná.
    * A kudarc-zár által TÍPUS NÉLKÜL parkolt kártya a helyén besorolható (`fajta` megadva, nincs futás): állapot és
      bizonyíték marad (#117363).
    * `keret` (Bridge): a futás vagy az éjszaka kerete elfogyott — MEGÁLLÁS, nem hiba: ragadós, nem számol."""
    if fajta is not None and fajta not in BLOKK_FAJTAK:
        raise MunkasorHiba(f"a blokk fajtája: {sorted(BLOKK_FAJTAK)} vagy üres")
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid, zarol=True)
        if k is None:
            return False
        if k["status"] == "blocked":
            if fajta is None or futas_id is not None or k.get("block_kind") is not None or k.get("current_run_id"):
                return False
            t.ir(K, kid, block_kind=fajta, block_recurrences=1)
            _esemeny(t, k, "blocked", {"kind": fajta, "reason": ok, "classified_in_place": True})
            return True
        if k["status"] not in ("running", "ready"):
            return False
        if futas_id is not None and k.get("current_run_id") != int(futas_id):
            return False
        forras = _ujra_status(t, k) if k["status"] == "running" else "ready"
        kert, uj_fajta, at_ok = fajta, fajta, None
        if fajta == "dependency" and _szulok_rendben(t, kid):
            uj_fajta, at_ok = "needs_input", "no_open_parent"
        status, esem, mezok, payload = _route_block(uj_fajta, ok, forras, prev_kind=k.get("block_kind"),
                                                    prev_recurrences=int(k.get("block_recurrences") or 0))
        if at_ok:
            payload.update(requested_kind=kert, rekind_reason=at_ok)
        t.ir(K, kid, status=status, claim_lock=None, claim_expires=None, **mezok)
        kimenet = "keret" if uj_fajta == BLOKK_KERET else "blocked"
        rid = _vegez_vagy_szintetikus(t, k, kimenet=kimenet, status="blocked", osszegzes=ok, szintetikus=bool(ok))
        _esemeny(t, k, esem, payload, futas_id=rid)
        if status == "blocked":
            _jelez(t, "keret" if uj_fajta == BLOKK_KERET else "elakadt", k, ok=ok, blokk_fajta=uj_fajta)
        elif status == "triage":
            _jelez(t, "hurok", k, ok=ok, blokk_fajta=uj_fajta, ismetles=payload.get("recurrences"))
        return True


# ══ 12. ÁTNÉZÉS ════════════════════════════════════════════════════════════════════════════════════════════════

def _elozo_ellenor(t, kid):
    """A legutóbbi `changes_requested` futás eseményének ellenőre (kanban_db._prior_reviewer). None = első átnézés;
    False = van ilyen futás, de a származása hiányos."""
    r = t.sorok(F, {"kartya_id": int(kid), "kimenet": "changes_requested"}, rend=[("id", "desc")], limit=1)
    if not r:
        return None
    e = _utolso_esemeny(t, kid, "changes_requested", futas_id=r[0]["id"])
    ell = ((e or {}).get("adat") or {}).get("reviewer")
    return ell if isinstance(ell, str) and ell.strip() else False


def atnezest_ker(kid, *, osszegzes: Optional[str], metaadat: Optional[dict] = None, ellenor: Optional[str] = None,
                 futas_id=None, eroltetett: bool = False, bizonyitek: Optional[list] = None
                 ) -> tuple[bool, Optional[str]]:
    """`running|ready → review` (kanban_db.request_review): a kártya az ellenőré lesz (`szerep` = ellenőr), a
    megvalósító az eseményen marad (a visszadobás hozzá talál vissza). A blokk-ismétlődést nem érinti — az átnézés
    nem blokk. Élő foglalást csak a saját futás vagy `eroltetett` zárhat."""
    if not _erdemi(osszegzes):
        return False, "az átnézéshez összegzés kell: mit készítettél, és miből látszik, hogy jó"
    kid = int(kid)
    with _tx() as t:
        if not _szulok_rendben(t, kid):
            return False, "nyitott szülők"
        k = t.sor(K, kid, zarol=True)
        if k is None:
            return False, "ismeretlen kártya"
        if futas_id is None and not eroltetett and _foglalas_el(k):
            return False, ("élő foglalás alatt fut: a saját futása (futas_id) vagy kifejezett felülbírálás "
                           "(eroltetett) kell")
        ell = ellenor or k.get("ellenor")
        if not ell:
            elozo = _elozo_ellenor(t, kid)
            if elozo is False:
                return False, "az újra-átnézésnek nincs ellenőr-származása; add meg az ellenőrt"
            ell = elozo
        megval = None
        if k.get("current_run_id"):
            r = t.sor(F, k["current_run_id"])
            megval = (r or {}).get("szerep")
        if megval is None and k.get("szerep") != ell:
            megval = k.get("szerep")
        if k["status"] not in ("running", "ready") or (futas_id is not None
                                                        and k.get("current_run_id") != int(futas_id)):
            return False, "a kártya nem running/ready, vagy a futás már nem az övé"
        t.ir(K, kid, status="review", claim_lock=None, claim_expires=None,
             **({"szerep": ell} if ell else {}))
        rid = _vegez_vagy_szintetikus(t, k, kimenet="review_requested", status="review", osszegzes=osszegzes,
                                      metaadat=metaadat, szintetikus=True, szerep=megval, bizonyitek=bizonyitek)
        _esemeny(t, k, "review_requested", {"summary": _elso_sor(osszegzes) or None, "implementer": megval,
                                            "reviewer": ell}, futas_id=rid)
    return True, None


def valtoztatast_ker(kid, *, ok: str, futas_id=None, failure_limit: Optional[int] = None) -> tuple[bool, str]:
    """Az ellenőr VISSZADOBJA (kanban_db.request_changes): az átnézésből foglalt futás zárul, a kártya a legutóbbi
    `review_requested` megvalósítójához megy vissza, a szülő-kapu újra él. → (ok, megvalósító | ok-szöveg).

    BRIDGE-ELTÉRÉS (indokolt): a visszadobás KUDARCNAK számít. A Hermes megőrzi, de nem növeli a számlálót — ott a
    rossz kártya a végtelenségig járhat megvalósító és ellenőr között, mindkét futás a Kommandant pénzén. Nálunk a
    `MUNKASOR_KUDARC_HATAR`-adik (alap: 2.) visszadobásnál a kártya zárolva (`blocked` + `gave_up`) és jelez. A siker
    (`kesz`) nullázza."""
    ok = str(ok or "").strip()
    if not ok:
        return False, "az ok kötelező (pontosan mit kell javítani)"
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid, zarol=True)
        if k is None:
            return False, "ismeretlen kártya"
        rid0 = k.get("current_run_id")
        if k["status"] != "running" or rid0 is None:
            return False, "a kártya nincs aktív átnézésben"
        if futas_id is not None and int(rid0) != int(futas_id):
            return False, "a futás azonosítója nem egyezik"
        r = t.sor(F, rid0)
        if (r or {}).get("forras_status") != "review":
            return False, "az aktív futást nem átnézésből foglalták"
        kert = _utolso_esemeny(t, kid, "review_requested")
        megval = ((kert or {}).get("adat") or {}).get("implementer")
        if not (isinstance(megval, str) and megval.strip()):
            return False, "az átnézés-kérésnek nincs megvalósító-származása"
        ellenor = k.get("szerep")
        uj = "ready" if _szulok_rendben(t, kid) else "todo"
        kudarcok = int(k.get("consecutive_failures") or 0) + 1
        hatar, forras = _hatar(k, failure_limit)
        zar = kudarcok >= hatar
        t.ir(K, kid, status="blocked" if zar else uj, szerep=megval, claim_lock=None, claim_expires=None,
             consecutive_failures=kudarcok, last_failure_error=_rovid(f"átnézés: {ok}", HIBA_MAX))
        rid = _vegez_futast(t, k, kimenet="changes_requested", status="blocked" if zar else uj, osszegzes=ok)
        _esemeny(t, k, "changes_requested", {"reason": _rovid(ok, 2000), "implementer": megval, "reviewer": ellenor,
                                             "status": uj, "failures": kudarcok}, futas_id=rid)
        if zar:
            _esemeny(t, k, "gave_up", {"failures": kudarcok, "effective_limit": hatar, "limit_source": forras,
                                       "error": _rovid(ok, HIBA_MAX), "trigger_outcome": "changes_requested",
                                       "retry_status": "ready"}, futas_id=rid)
            _jelez(t, "zarolva", k, hiba=_rovid(ok, HIBA_MAX), kudarcok=kudarcok, hatar=hatar,
                   kimenet="changes_requested")
    return True, megval


# ══ 13. FELOLDÁS, VISSZAVÉTEL ═════════════════════════════════════════════════════════════════════════════════

def felold(kid) -> bool:
    """`blocked|scheduled →` a folytatható fázis (kanban_db.unblock_task): a szülő-kapu újra él; `review`, ha onnan
    jött. A kudarc-számláló NULLÁZÓDIK (a szándékos feloldás friss próbálkozási keret), a blokk-fajta és -ismétlődés
    MEGMARAD — a nullázásuk volt az az amnézia, amitől a cron-feloldás ↔ újra-blokk hurok korlátlanul futott."""
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid, zarol=True)
        if k is None or k["status"] not in ("blocked", "scheduled"):
            return False
        folyt = _folytatas_status(t, kid) if k["status"] == "blocked" else "ready"
        if k.get("current_run_id"):
            _vegez_futast(t, k, kimenet="reclaimed", status="reclaimed", osszegzes="invariant recovery on unblock")
        le = "ready" if _szulok_rendben(t, kid) else "todo"
        uj = "review" if le == "ready" and folyt == "review" else le
        t.ir(K, kid, status=uj, current_run_id=None, consecutive_failures=0, last_failure_error=None)
        _esemeny(t, k, "unblocked", {"status": uj, "resume_status": folyt}
                 if uj != "ready" or folyt != "ready" else None)
        return True


def visszavesz(kid, *, ok: Optional[str] = None) -> bool:
    """Kezelői visszavétel a lejárattól függetlenül (kanban_db.reclaim_task): a foglalás felszabadul, a forrás-fázis
    visszaáll, a kudarc-számláló nullázódik (kezelői beavatkozás = friss keret). A futó Bridge-munkást a bekötés
    szakítja meg."""
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid, zarol=True)
        if k is None or (k["status"] != "running" and k.get("claim_lock") is None):
            return False
        ujra = _ujra_status(t, k)
        elozo = k.get("claim_lock")
        t.ir(K, kid, status=ujra, claim_lock=None, claim_expires=None, consecutive_failures=0, last_failure_error=None)
        rid = _vegez_futast(t, k, kimenet="reclaimed", status="reclaimed",
                            hiba=f"manual_reclaim: {ok}" if ok else f"manual_reclaim lock={elozo}")
        _esemeny(t, k, "reclaimed", {"manual": True, "reason": ok, "prev_lock": elozo, "retry_status": ujra},
                 futas_id=rid)
        return True


# ══ 14. KUDARC ÉS ZÁR (az egyetlen út) ════════════════════════════════════════════════════════════════════════

def kudarc(kid, hiba: str, *, kimenet: str, failure_limit: Optional[int] = None, force_trip: bool = False,
           release_claim: bool = False, end_run: bool = False, extra: Optional[dict] = None,
           infrastruktura: bool = False, tx=None) -> bool:
    """Egy nem-sikeres kimenet könyvelése, és ha kell, a ZÁR (kanban_db_dispatch._record_task_failure). → igaz, ha
    zárolt. Minden nem-sikeres út ide fut, így a `consecutive_failures` egységes.

    KÉT EGYMÁS UTÁNI KUDARC UTÁN ZÁR (alap 2, `MUNKASOR_KUDARC_HATAR`, kártyánként `max_retries`): a kártya `blocked`,
    `gave_up` esemény, `zarolva` jelzés. Valós hiba, amit őriz: az újrapróbálási vihar — a nem létező szerepű, a
    mindig elbukó kártya percenként újraindult. `release_claim`+`end_run`: az indítás kudarca (a kártya még fut).
    `infrastruktura`: a kártyán semmi nem futott (a példány leállt / a gazda nem tudta elhelyezni) — a számláló nem
    nő, a zár nem old ki, csak a nyom marad."""
    hiba = _rovid(hiba, HIBA_MAX)
    with _tx(tx) as t:
        k = t.sor(K, int(kid), zarol=True)
        if k is None:
            return False
        ujra = _ujra_status(t, k) if release_claim else ("review" if k["status"] == "review" else "ready")
        kudarcok = int(k.get("consecutive_failures") or 0) + (0 if infrastruktura else 1)
        hatar, forras = _hatar(k, failure_limit)
        if infrastruktura or not (force_trip or kudarcok >= hatar):
            if release_claim and k["status"] == "running":
                t.ir(K, k["id"], status=ujra, claim_lock=None, claim_expires=None, consecutive_failures=kudarcok,
                     last_failure_error=hiba)
            else:
                t.ir(K, k["id"], consecutive_failures=kudarcok, last_failure_error=hiba)
            if end_run:
                adat = {"failures": kudarcok, "retry_status": ujra, **({"infrastructure": True}
                                                                         if infrastruktura else {})}
                rid = _vegez_futast(t, k, kimenet=kimenet, status=kimenet, hiba=hiba, metaadat=adat)
                _esemeny(t, k, kimenet, {"error": hiba, **adat}, futas_id=rid)
            return False
        mezok = {"consecutive_failures": kudarcok, "last_failure_error": hiba}
        if k["status"] in ("running", "ready", "review"):
            mezok["status"] = "blocked"
            if release_claim:
                mezok.update(claim_lock=None, claim_expires=None)
        t.ir(K, k["id"], **mezok)
        payload = {"failures": kudarcok, "effective_limit": hatar, "limit_source": forras, "error": hiba,
                   "trigger_outcome": kimenet, "retry_status": ujra}
        rid = None
        if end_run:
            rid = _vegez_futast(t, k, kimenet="gave_up", status="gave_up", hiba=hiba,
                                metaadat={"failures": kudarcok, "trigger_outcome": kimenet})
        if force_trip:
            payload["sticky"] = True      # a hívó saját korlátos politikája: a számláló nem ítélheti meg
        if extra:
            payload.update(extra)
        _esemeny(t, k, "gave_up", payload, futas_id=rid)
        _jelez(t, "zarolva", k, hiba=hiba, kudarcok=kudarcok, hatar=hatar, kimenet=kimenet)
        return True


def munkas_bukott(kid, futas_id, hiba: str, *, kimenet: str = "crashed", szamol: Any = True,
                  failure_limit: Optional[int] = None, adat: Optional[dict] = None) -> dict:
    """Egy futás bukása (összeomlás, időtúllépés, protokollsértés, a példány leállása, lejárt foglalás): a kártya
    visszakerül a forrás-fázisába (ready / review), a futás zárul, és a kudarc könyvelődik (`szamol`: True; "infra" =
    nyom igen, számláló nem; False = semmi). CAS a futás azonosítójára: a már visszavett futás bukása nem ír felül
    egy újat. → {"ok", "zarolva", "status"}"""
    with _tx() as t:
        k = t.sor(K, int(kid), zarol=True)
        if k is None or k["status"] != "running" or k.get("current_run_id") != int(futas_id):
            return {"ok": False, "zarolva": False, "status": (k or {}).get("status")}
        ujra = _ujra_status(t, k)
        t.ir(K, k["id"], status=ujra, claim_lock=None, claim_expires=None)
        rid = _vegez_futast(t, k, kimenet=kimenet, status=kimenet, hiba=hiba, metaadat=adat)
        _esemeny(t, k, kimenet, {"error": _rovid(hiba, HIBA_MAX), "retry_status": ujra, **(adat or {})},
                 futas_id=rid)
        zar = False
        if szamol:
            zar = kudarc(k["id"], hiba, kimenet=kimenet, failure_limit=failure_limit,
                         infrastruktura=(szamol == "infra"), tx=t)
        st = t.sor(K, k["id"])["status"]
    return {"ok": True, "zarolva": zar, "status": st}


# ══ 15. A LEJÁRT, A HALOTT ÉS A BERAGADT FOGLALÁS ════════════════════════════════════════════════════════════

def peldany_eletjel(peldany: str = PELDANY) -> None:
    """A Bridge-példány életjele (a diszpécser minden körében). Ebből tudja a MÁSIK példány, hogy az itteni futások
    élnek-e — a Hermes PID-ellenőrzésének megfelelője több folyamatra."""
    most = _most()
    with _tx() as t:
        t.biztosit("munkasor_peldany", peldany, {"gep": peldany.split(":", 1)[0], "indult": most, "eletjel": most})
        t.ir("munkasor_peldany", peldany, eletjel=most)


def _peldany_el(t, pid: str, most: float) -> bool:
    if pid == PELDANY:
        return True
    r = t.sor("munkasor_peldany", pid)
    return bool(r) and most - float(r.get("eletjel") or 0) <= PELDANY_HALOTT_S


@dataclass
class VisszavetelEredmeny:
    visszavett: list = field(default_factory=list)       # lejárt foglalás (külső munkás) — kudarc
    meghosszabbitva: list = field(default_factory=list)  # élő Bridge-munkás, lejárt foglalás — hosszabbítva
    osszeomlott: list = field(default_factory=list)      # a saját munkás eltűnt, a kártya fut — kudarc
    ujraindulas: list = field(default_factory=list)      # a futás példánya leállt (deploy) — egyszer ingyen
    idotullepes: list = field(default_factory=list)      # a futás túllépte a max idejét — kudarc
    beragadt: list = field(default_factory=list)         # élő, de 1 órája nincs életjel — nem kudarc
    rendezett: list = field(default_factory=list)        # futó kártya futás nélkül (árva) — vissza ready-be
    zarolva: list = field(default_factory=list)


def lejart_foglalasok(*, elo: Optional[Callable[[dict], Optional[bool]]] = None,
                      megszakit: Optional[Callable[[dict], None]] = None,
                      failure_limit: Optional[int] = None) -> VisszavetelEredmeny:
    """A futó kártyák átnézése (kanban_db.release_stale_claims + kanban_db_dispatch.detect_crashed_workers /
    enforce_max_runtime / detect_stale_running / reconcile_orphaned_running egyben). `elo(futas)`: a SAJÁT példány
    munkásáról mondja meg, él-e (True/False; None = nem tudja). `megszakit(futas)`: a saját munkás leállítása.

    * SAJÁT, ÉLŐ munkás, lejárt foglalás → HOSSZABBÍTÁS (nem visszavétel). Valós hiba (#23025): a lassú modell egy
      eszköz nélküli hívásban túlélte a lejáratot, visszavették, és mellé indult egy második.
    * SAJÁT, élő munkás, de 1 órája nincs életjel → BERAGADT: leállítás, vissza (nem kudarc; #29747, 3. rés).
    * SAJÁT munkás ELTŰNT, a kártya fut → ÖSSZEOMLOTT (kudarc).
    * MÁSIK példány futása: amíg a példány él (átfedő deploy), hozzá sem nyúl — kettős futás lenne; ha a példány
      `PELDANY_HALOTT_S` óta néma → ÚJRAINDULÁS: vissza, és ez az első alkalommal NEM kudarc (a deploy nem a kártya
      hibája — a `feladat_ugynok` újraindulás-őrének mintája), a másodiknál egymás után igen (nincs pörgés).
    * KÜLSŐ munkás (nincs példány): lejárt foglalás → VISSZAVÉTEL, ami KUDARC (#111306: enélkül a soha el nem
      indult munkás foglalása örökké járt foglal → visszavesz → foglal körben, a számláló 0-n).
    * Bárkinél: a `max_futas_s` túllépése → IDŐTÚLLÉPÉS (kudarc).
    * Futó kártya futás vagy zár nélkül (összeomlás foglalás közben, kézi SQL) → RENDEZÉS: vissza `ready`-be."""
    e = VisszavetelEredmeny()
    most = _most()
    with _tx() as t:
        futok = t.sorok(K, {"status": "running"})
        futasok = {k["id"]: (t.sor(F, k["current_run_id"]) if k.get("current_run_id") else None) for k in futok}
        peldany_el = {}
        for r in futasok.values():
            if r and r.get("peldany") and r["peldany"] not in peldany_el:
                peldany_el[r["peldany"]] = _peldany_el(t, r["peldany"], most)
    for k in futok:
        r = futasok.get(k["id"])
        if r is None or not k.get("claim_lock") or k.get("claim_expires") is None:
            if _rendez(k):
                e.rendezett.append(k["id"])
            continue
        eltelt = most - float(r.get("kezdet") or most)
        max_s = r.get("max_futas_s")
        sajat = r.get("peldany") == PELDANY
        if max_s and eltelt > float(max_s) + 30:
            if sajat and megszakit:
                _csendben(megszakit, r)
            if r.get("peldany") and not sajat and peldany_el.get(r["peldany"]):
                continue            # a másik, élő példány maga kezeli a saját időkorlátját
            if _bukas(k, r, "timed_out", f"időtúllépés: {int(eltelt)} s > {max_s} s", True, failure_limit, e):
                e.idotullepes.append(k["id"])
            continue
        if sajat:
            el = None
            if elo is not None:
                try:
                    el = elo(r)
                except Exception:  # noqa: BLE001
                    el = None
            if el is False:
                if _bukas(k, r, "crashed", "a munkás eltűnt, a kártya még fut (záró hívás nélkül)", True,
                          failure_limit, e):
                    e.osszeomlott.append(k["id"])
                continue
            if el is True:
                hb = float(r.get("eletjel") or r.get("kezdet") or most)
                if most - hb > HEARTBEAT_MAX_STALE_S:
                    if megszakit:
                        _csendben(megszakit, r)
                    if _bukas(k, r, "stale", f"beragadt: {int(most - hb)} s óta nincs életjel", False,
                              failure_limit, e):
                        e.beragadt.append(k["id"])
                elif float(k["claim_expires"]) < most and _hosszabbit(k, r):
                    e.meghosszabbitva.append(k["id"])
                continue
            # el is None: a saját futásról sem tudjuk, él-e → a lejárat dönt (mint a külsőnél)
        elif r.get("peldany"):
            if peldany_el.get(r["peldany"]):
                continue
            szamol = "infra"
            with _tx() as t:
                elozo = t.sorok(F, {"kartya_id": k["id"], "veg": ("nn",)}, rend=[("id", "desc")], limit=1)
            if elozo and elozo[0].get("kimenet") == "ujraindulas":
                szamol = True       # egymás után másodszor: már a kártya gyanús (pl. maga dönti le a példányt)
            if _bukas(k, r, "ujraindulas", f"a futás példánya ({r['peldany']}) leállt", szamol, failure_limit, e):
                e.ujraindulas.append(k["id"])
            continue
        if float(k["claim_expires"]) < most:
            if _bukas(k, r, "reclaimed", f"lejárt foglalás ({k.get('claim_lock')})", True, failure_limit, e):
                e.visszavett.append(k["id"])
    return e


def _csendben(fn, *a) -> None:
    try:
        fn(*a)
    except Exception as ex:  # noqa: BLE001
        logger.warning("munkasor: a megszakítás hibát adott: %s", ex)


def _bukas(k, r, kimenet, hiba, szamol, failure_limit, e: VisszavetelEredmeny) -> bool:
    out = munkas_bukott(k["id"], r["id"], hiba, kimenet=kimenet, szamol=szamol, failure_limit=failure_limit,
                        adat={"munkas": r.get("munkas"), "peldany": r.get("peldany"),
                              "last_heartbeat_at": r.get("eletjel")})
    if out.get("zarolva"):
        e.zarolva.append(k["id"])
    return bool(out.get("ok"))


def _hosszabbit(k: dict, r: dict) -> bool:
    """Lejárt foglalás, élő saját munkás: hosszabbítás CAS-sal ugyanarra a lejárt zárra (`claim_extended`), így egy
    egyidejű visszavevő tisztán nyer (kanban_db._extend_live_stale_claim)."""
    most = _most()
    with _tx() as t:
        x = t.sor(K, k["id"], zarol=True)
        if (x is None or x["status"] != "running" or x.get("claim_lock") != k.get("claim_lock")
                or x.get("current_run_id") != r["id"] or float(x.get("claim_expires") or most) >= most):
            return False
        uj = most + foglalas_ttl_s()
        t.ir(K, x["id"], claim_expires=uj)
        t.ir(F, r["id"], claim_expires=uj)
        _esemeny(t, x, "claim_extended", {"reason": "munkas_el", "claim_lock": x.get("claim_lock"),
                                          "claim_expires_was": x.get("claim_expires"), "claim_expires_now": uj,
                                          "last_heartbeat_at": r.get("eletjel")}, futas_id=r["id"])
        return True


def _rendez(k: dict) -> bool:
    """Árva futó kártya (zár vagy futás nélkül) → `ready`, megjegyzéssel (kanban_db_dispatch.reconcile_orphaned_running)."""
    with _tx() as t:
        x = t.sor(K, k["id"], zarol=True)
        if x is None or x["status"] != "running" or (x.get("claim_lock") and x.get("current_run_id")
                                                      and x.get("claim_expires") is not None):
            return False
        if x.get("current_run_id"):
            _vegez_futast(t, x, kimenet="reclaimed", status="reclaimed", osszegzes="árva futás rendezése")
        t.ir(K, x["id"], status="ready", claim_lock=None, claim_expires=None)
        _esemeny(t, x, "reconciled", {"reason": "running_without_claim", "claim_lock": x.get("claim_lock"),
                                      "claim_expires": x.get("claim_expires")})
        t.uj(M, {"kartya_id": x["id"], "tabla_id": x["tabla_id"], "szerzo": "munkasor",
                 "szoveg": "A kártya futó állapotban volt foglalás nélkül (megszakadt foglalás); újra sorba állítva.",
                 "ido": _most()})
        return True


# ══ 16. BONTÁS, PONTOSÍTÁS, RAJ ═════════════════════════════════════════════════════════════════════════════════

def pontosit(kid, *, cim: Optional[str] = None, leiras: Optional[str] = None, szerep: Optional[str] = None,
             szerzo: Optional[str] = None) -> bool:
    """`triage → todo` a pontosított címmel/leírással/szereppel, egy tranzakcióban (kanban_db.specify_triage_task).
    `todo`-ba érkezik (a szülő-kapu él), és utána rögtön `ujraszamol`: a szülő nélküli kártya nem tétlenkedik a
    következő körig. A megjegyzés csak akkor, ha valami tényleg változott. Hamis, ha nem triage."""
    if cim is not None and not cim.strip():
        raise MunkasorHiba("a cím nem lehet üres")
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid, zarol=True)
        if k is None or k["status"] != "triage":
            return False
        mezok: dict = {"status": "todo"}
        valtozott = []
        if cim is not None and cim.strip() != (k.get("cim") or ""):
            mezok["cim"] = _rovid(cim.strip(), 200)
            valtozott.append("cim")
        if leiras is not None and (leiras or "") != (k.get("leiras") or ""):
            mezok["leiras"] = leiras
            valtozott.append("leiras")
        if szerep is not None and szerep.strip() and szerep.strip() != (k.get("szerep") or None):
            mezok["szerep"] = szerep.strip()
            valtozott.append("szerep")
        t.ir(K, kid, **mezok)
        if valtozott and szerzo and szerzo.strip():
            t.uj(M, {"kartya_id": kid, "tabla_id": k["tabla_id"], "szerzo": szerzo.strip(),
                     "szoveg": "Pontosítva — változott: " + ", ".join(valtozott) + "; todo-ba lépett.",
                     "ido": _most()})
        _esemeny(t, k, "specified", {"changed_fields": valtozott} if valtozott else None)
    ujraszamol(tabla_id=k["tabla_id"])
    return True


def bont(kid, gyerekek: list[dict], *, gyoker_szerep: Optional[str] = None, szerzo: Optional[str] = None,
         auto_elo: bool = True, alap_ellenor: Optional[str] = None) -> Optional[list[int]]:
    """Egy `triage` kártya szétbontása gyerek-kártyák gráfjára (kanban_db_graph.decompose_triage_task). → a gyerekek
    száma a bemenet sorrendjében, vagy None (nem triage, már bontva).

    `gyerekek`: {title, body, assignee, parents: [indexek], ellenor?} — a bontó (LLM) kimenete, a Hermes kulcsaival.
    ATOMOS: egy tranzakció, a hibás elem az egész bontást elveti (a diszpécser soha nem lát félkész gráfot); a
    testvérgráf körellenőrzése előtte (a kör minden érintettet örökre `todo`-ban hagyna). A gyökér MINDEN gyerek alá
    kerül (a levelek kiszámolása helyett), `todo`-ba lép a `gyoker_szerep`-pel, és a gráf végén felébred; a tábla
    záró kártyája a gyökér (ha még nincs). `alap_ellenor`: minden gyerek ellenőre, ha a gyerek maga nem mond mást."""
    if not gyerekek:
        return None
    try:
        _validate_children_graph(gyerekek)
    except ValueError as e:
        raise MunkasorHiba(str(e)) from e
    kid = int(kid)
    most = _most()
    with _tx() as t:
        g = t.sor(K, kid, zarol=True)
        if g is None or g["status"] != "triage":
            return None
        if _utolso_esemeny(t, kid, "decomposed") is not None:
            return None     # a függőségi élek magukban nem jelentenek leszármazást; a bontás eseménye igen
        ids: list[int] = []
        for c in gyerekek:
            uj = t.uj(K, {"tabla_id": g["tabla_id"], "cim": _rovid(str(c["title"]).strip(), 200),
                          "leiras": c.get("body") if isinstance(c.get("body"), str) else None,
                          "szerep": (c.get("assignee") or "").strip() or None,
                          "ellenor": (c.get("ellenor") if "ellenor" in c else alap_ellenor) or None,
                          "status": "todo", "prioritas": int(g.get("prioritas") or 0),
                          "letrehozta": szerzo or "bonto", "letrehozva": most, "berlo": g.get("berlo"),
                          "consecutive_failures": 0, "block_recurrences": 0, "adat": {}})
            _esemeny(t, {"id": uj, "tabla_id": g["tabla_id"]}, "created",
                     {"by": szerzo or "bonto", "from_decompose_of": kid})
            ids.append(int(uj))
        for i, c in enumerate(gyerekek):
            for p in c.get("parents") or []:
                t.uj(KAP, {"tabla_id": g["tabla_id"], "szulo": ids[p], "gyerek": ids[i]})
                _esemeny(t, {"id": ids[i], "tabla_id": g["tabla_id"]}, "linked", {"parent": ids[p], "child": ids[i]})
        for c in ids:
            t.uj(KAP, {"tabla_id": g["tabla_id"], "szulo": c, "gyerek": kid})
        t.ir(K, kid, status="todo", **({"szerep": gyoker_szerep} if gyoker_szerep else {}))
        if szerzo and szerzo.strip():
            t.uj(M, {"kartya_id": kid, "tabla_id": g["tabla_id"], "szerzo": szerzo.strip(),
                     "szoveg": "Szétbontva: " + ", ".join(jel(x) for x in ids)
                               + ". A gyökér akkor ébred, amikor minden gyerek kész.", "ido": most})
        _esemeny(t, g, "decomposed", {"child_ids": ids, "root_assignee": gyoker_szerep})
        tb = t.sor(T, g["tabla_id"], zarol=True)
        if tb is not None and not tb.get("zaro_id"):
            t.ir(T, tb["id"], zaro_id=kid)
    if auto_elo:
        ujraszamol(tabla_id=g["tabla_id"])
    return ids


def raj(tabla_id, *, cel: str, munkasok: list, ellenor_szerep: str, osszegzo_szerep: str,
        gyoker_cim: Optional[str] = None, ellenor_cim: str = "A raj eredményeinek ellenőrzése",
        osszegzo_cim: str = "A raj eredményeinek összegzése", berlo: Optional[str] = None,
        letrehozta: str = "raj-szervezo", prioritas: int = 0, idempotencia: Optional[str] = None):
    """Kanban Swarm v1 (kanban_swarm.create_swarm): tervező gyökér (azonnal kész) → párhuzamos szakértők → ellenőr (az
    összes szakértőre vár) → összegző (az ellenőrre vár). A közös jegyzet a gyökér strukturált megjegyzései.
    ATOMOS: a diszpécser és az olvasó vagy semmit, vagy a teljes topológiát látja. → `SwarmCreated`.

    Bridge-kiegészítés: az ellenőr kártyáján `raj_szerep="ellenor"` — a `raj_kesz_kapu` csak `{"gate": "pass"}`-szal
    engedi zárni; a tábla záró kártyája az összegző."""
    from atvett.hermes_agent.hermes_cli import kanban_swarm as ks
    cel = ks._require_text(cel, "cel")
    ellenor_szerep = ks._require_text(ellenor_szerep, "ellenor_szerep")
    osszegzo_szerep = ks._require_text(osszegzo_szerep, "osszegzo_szerep")
    specs = [m if isinstance(m, ks.SwarmWorkerSpec) else ks.SwarmWorkerSpec(**m) for m in (munkasok or [])]
    if not specs:
        raise MunkasorHiba("legalább egy szakértő kell")
    for i, s in enumerate(specs, start=1):
        ks._require_text(s.profile, f"munkasok[{i}].profile")
        ks._require_text(s.title, f"munkasok[{i}].title")
    with _tx() as t:
        gyoker = letrehoz(tabla_id, gyoker_cim or f"Raj: {cel.splitlines()[0][:80]}", leiras=ks.ROOT_BODY.format(goal=cel),
                          szerep=letrehozta, berlo=berlo, prioritas=prioritas, letrehozta=letrehozta,
                          idempotencia=idempotencia, kezdo="blocked", tx=t)
        # az idempotencia a meglévő gyökeret adhatja vissza: a topológia a jegyzetből, nem kettőzünk
        meglevo = ks.merge_blackboard(t.sorok(M, {"kartya_id": gyoker})).get("topology")
        if isinstance(meglevo, dict) and meglevo.get("worker_ids") and meglevo.get("verifier_id"):
            return ks.SwarmCreated(gyoker, [int(x) for x in meglevo["worker_ids"]], int(meglevo["verifier_id"]),
                                   int(meglevo["synthesizer_id"]))
        ctx = ks._swarm_context(gyoker, cel)
        munk = [letrehoz(tabla_id, s.title, leiras=(s.body or "") + ctx, szerep=s.profile, szulok=[gyoker],
                         prioritas=s.priority or prioritas, max_futas_s=s.max_runtime_seconds, berlo=berlo,
                         letrehozta=letrehozta, tx=t) for s in specs]
        ell = letrehoz(tabla_id, ellenor_cim, leiras=ks.VERIFIER_BODY + ctx, szerep=ellenor_szerep, szulok=munk,
                       prioritas=prioritas, berlo=berlo, letrehozta=letrehozta, adat={"raj_szerep": "ellenor"}, tx=t)
        ossz = letrehoz(tabla_id, osszegzo_cim, leiras=ks.SYNTHESIZER_BODY + ctx, szerep=osszegzo_szerep,
                        szulok=[ell], prioritas=prioritas, berlo=berlo, letrehozta=letrehozta,
                        adat={"raj_szerep": "osszegzo"}, tx=t)
        kesz_ = ks.SwarmCreated(gyoker, munk, ell, ossz)
        g = t.sor(K, gyoker)
        t.uj(M, {"kartya_id": gyoker, "tabla_id": g["tabla_id"], "szerzo": letrehozta,
                 "szoveg": ks.blackboard_body("topology", {**kesz_.as_dict(), "goal": cel}), "ido": _most()})
        # a gyökér aktiválása a tranzakción BELÜL (blocked → done), nem a `kesz`-szel: annak saját tranzakciója és
        # véglegesítés utáni mellékhatásai a még visszagörgethető gráfra futnának (kanban_swarm._activate_root_inline)
        t.ir(K, gyoker, status="done", befejezve=_most(), claim_lock=None, claim_expires=None)
        rid = _szintetikus_futas(t, g, kimenet="completed", osszegzes=ks.ACTIVATION_SUMMARY,
                                 metaadat={"kind": "kanban_swarm_v1", "goal": cel, "worker_count": len(munk)})
        _esemeny(t, g, "completed", {"result_len": 0, "summary": ks.ACTIVATION_SUMMARY}, futas_id=rid)
        tb = t.sor(T, int(tabla_id), zarol=True)
        if tb is not None and not tb.get("zaro_id"):
            t.ir(T, tb["id"], zaro_id=ossz)
    ujraszamol(tabla_id=tabla_id)       # a véglegesítés UTÁN: saját tranzakció, soha nem nyitott írás alatt
    return kesz_


def jegyzet_ir(gyoker_id, *, szerzo: str, kulcs: str, ertek: Any) -> int:
    """Egy strukturált bejegyzés a raj közös jegyzetére (kanban_swarm.post_blackboard_update)."""
    from atvett.hermes_agent.hermes_cli import kanban_swarm as ks
    return megjegyzes(gyoker_id, szerzo, ks.blackboard_body(kulcs, ertek))


def jegyzet(gyoker_id) -> dict:
    """A raj közös jegyzete összefésülve (kanban_swarm.latest_blackboard)."""
    from atvett.hermes_agent.hermes_cli import kanban_swarm as ks
    return ks.merge_blackboard(megjegyzesek(gyoker_id))


# ══ 17. OLVASÁS, MEGJEGYZÉS, KONTEXTUS ══════════════════════════════════════════════════════════════════════════

def kartya(kid) -> Optional[dict]:
    with _tx() as t:
        return t.sor(K, int(kid))


def kartyak(*, tabla_id=None, status=None, szerep=None, berlo=None, limit: int = 200,
            archivalt: bool = False) -> list[dict]:
    """Kártyák szűrve (kanban_db.list_tasks). A `berlo` puha szűrő: a bérlő névtér, nem határ."""
    w: dict = {}
    if tabla_id is not None:
        w["tabla_id"] = int(tabla_id)
    if status:
        w["status"] = list(status) if isinstance(status, (list, tuple, set)) else status
    elif not archivalt:
        w["status"] = ("!=", "archived")
    if szerep:
        w["szerep"] = szerep
    if berlo:
        w["berlo"] = berlo
    with _tx() as t:
        return t.sorok(K, w, rend=[("prioritas", "desc"), ("id", "asc")], limit=limit)


def szulok(kid) -> list[int]:
    with _tx() as t:
        return _szulok(t, int(kid))


def gyerekek(kid) -> list[int]:
    with _tx() as t:
        return _gyerekek(t, int(kid))


def nyitott_szulok(kid) -> list[tuple[int, str]]:
    with _tx() as t:
        return _nyitott_szulok(t, int(kid))


def esemenyek(kid) -> list[dict]:
    with _tx() as t:
        return t.sorok(E, {"kartya_id": int(kid)})


def futasok(kid) -> list[dict]:
    with _tx() as t:
        return t.sorok(F, {"kartya_id": int(kid)})


def futas(fid) -> Optional[dict]:
    with _tx() as t:
        return t.sor(F, int(fid))


def megjegyzesek(kid) -> list[dict]:
    with _tx() as t:
        return t.sorok(M, {"kartya_id": int(kid)})


def megjegyzes(kid, szerzo: str, szoveg: str) -> int:
    """Megjegyzés a kártya szálára (kanban_db.add_comment) — a munkások közti protokoll; az újraindított munkás a
    teljes szálat olvassa."""
    if not str(szoveg or "").strip():
        raise MunkasorHiba("üres megjegyzés")
    with _tx() as t:
        k = t.sor(K, int(kid))
        if k is None:
            raise MunkasorHiba(f"ismeretlen kártya: {kid}")
        mid = t.uj(M, {"kartya_id": k["id"], "tabla_id": k["tabla_id"], "szerzo": _rovid(szerzo or "?", 80),
                       "szoveg": _rovid(szoveg, MEGJEGYZES_MAX), "ido": _most()})
        _esemeny(t, k, "commented", {"szerzo": _rovid(szerzo, 80)})
        return int(mid)


def munkas_kontextus(kid) -> str:
    """Minden, amit a munkásnak a kártyájáról olvasnia kell (kanban_db.build_worker_context): fejléc, leírás, korábbi
    próbálkozások, a kész szülők átadása, a szerep legutóbbi munkái (CSAK ugyanezen a táblán — kemény határ), a
    megjegyzés-szál. A listák végükön, a mezők karakterre korlátozva."""
    from atvett.hermes_agent.hermes_cli import kanban_db_context as kc
    kid = int(kid)
    with _tx() as t:
        k = t.sor(K, kid)
        if k is None:
            raise MunkasorHiba(f"ismeretlen kártya: {kid}")
        futasok_ = t.sorok(F, {"kartya_id": kid})
        szulo_adat = []
        for p in sorted(_szulok(t, kid)):
            pk = t.sor(K, p)
            if pk is None or pk["status"] != "done":
                continue
            kesz_ = t.sorok(F, {"kartya_id": p, "kimenet": "completed"}, rend=[("kezdet", "desc")], limit=1)
            szulo_adat.append((pk, kesz_[0] if kesz_ else None))
        szerep_sor = []
        if k.get("szerep"):
            for r in t.sorok(F, {"tabla_id": k["tabla_id"], "szerep": k["szerep"], "kimenet": "completed",
                                 "kartya_id": ("!=", kid)}, rend=[("veg", "desc")], limit=5):
                ck = t.sor(K, r["kartya_id"])
                szerep_sor.append({"kartya_id": r["kartya_id"], "cim": (ck or {}).get("cim"),
                                   "osszegzes": r.get("osszegzes"), "veg": r.get("veg")})
        megj = t.sorok(M, {"kartya_id": kid})
    return kc.render_worker_context(k, runs=futasok_, parents=szulo_adat, role_rows=szerep_sor, comments=megj,
                                    now=_most())


def osszkep(tabla_id) -> dict:
    """Egy tábla összképe (a kabinnak, a Fabernek, a jelentésnek): állapotonként a kártyák, a költés, a záró kártya."""
    with _tx() as t:
        tb = t.sor(T, int(tabla_id))
        if tb is None:
            return {}
        kk = t.sorok(K, {"tabla_id": int(tabla_id)}, rend=[("id", "asc")])
    db: dict[str, int] = {}
    for k in kk:
        db[k["status"]] = db.get(k["status"], 0) + 1
    return {"tabla": {x: tb.get(x) for x in ("id", "cim", "status", "fokonyv_id", "berlo", "keret_usd", "koltes_usd",
                                              "zaro_id")},
            "allapotok": db,
            "kartyak": [{"id": k["id"], "jel": jel(k["id"]), "cim": k["cim"], "szerep": k.get("szerep"),
                         "ellenor": k.get("ellenor"), "status": k["status"],
                         "allapot": ALLAPOT_NEV.get(k["status"], k["status"]),
                         "kudarcok": k.get("consecutive_failures") or 0, "hiba": k.get("last_failure_error")}
                        for k in kk]}


# ══ 18. KERET (pénz és idő, futásonként és éjszakánként — ELŐRE LEFOGLALVA) ═════════════════════════════════════

try:
    from zoneinfo import ZoneInfo
    _BP = ZoneInfo("Europe/Budapest")
except Exception:  # noqa: BLE001
    _BP = timezone(timedelta(hours=1))


def ejszaka(most: Optional[float] = None) -> str:
    """A keret-időszak kulcsa: az „éjszaka” DÉLTŐL DÉLIG tart (Budapest), így az esti indítás és a hajnali befejezés
    egy keretbe esik. Pl. 12-02 22:00 és 12-03 05:00 → „2026-12-02”."""
    d = datetime.fromtimestamp(most if most is not None else _most(), _BP) - timedelta(hours=12)
    return d.date().isoformat()


def keret_foglal(idoszak: str, *, usd: float, s: float, plafon_usd: float, plafon_s: float) -> Optional[str]:
    """Egy futás keretének ELŐZETES lefoglalása az időszak keretéből (a `faber_sor` mintája). → None (lefoglalva)
    vagy az ok. Valós hiba, amit őriz: párhuzamos munkások külön-külön nézik a maradékot, és együtt túlköltik — a
    foglalás sorzár alatt, a már futók foglalásával együtt számol."""
    with _tx() as t:
        t.biztosit("munkasor_keret", idoszak, {"foglalt_usd": 0.0, "koltott_usd": 0.0, "foglalt_s": 0.0,
                                               "koltott_s": 0.0})
        r = t.sor("munkasor_keret", idoszak, zarol=True)
        if float(r["foglalt_usd"]) + float(r["koltott_usd"]) + usd > plafon_usd + 1e-9:
            return (f"az éjszakai pénzkeret elfogyott (${float(r['koltott_usd']):.2f} elköltve, "
                    f"${float(r['foglalt_usd']):.2f} lefoglalva, plafon ${plafon_usd:.2f})")
        if float(r["foglalt_s"]) + float(r["koltott_s"]) + s > plafon_s + 1e-9:
            return (f"az éjszakai időkeret elfogyott ({int(float(r['koltott_s']) // 60)} perc elhasználva, "
                    f"plafon {int(plafon_s // 60)} perc)")
        t.ir("munkasor_keret", idoszak, foglalt_usd=float(r["foglalt_usd"]) + usd, foglalt_s=float(r["foglalt_s"]) + s)
    return None


def keret_elszamol(idoszak: str, *, foglalt_usd: float, foglalt_s: float, usd: float, s: float) -> None:
    """A futás vége: a foglalás felszabadul, a valós költés és idő könyvelődik."""
    with _tx() as t:
        t.biztosit("munkasor_keret", idoszak, {"foglalt_usd": 0.0, "koltott_usd": 0.0, "foglalt_s": 0.0,
                                               "koltott_s": 0.0})
        r = t.sor("munkasor_keret", idoszak, zarol=True)
        t.ir("munkasor_keret", idoszak, foglalt_usd=max(0.0, float(r["foglalt_usd"]) - foglalt_usd),
             foglalt_s=max(0.0, float(r["foglalt_s"]) - foglalt_s), koltott_usd=float(r["koltott_usd"]) + usd,
             koltott_s=float(r["koltott_s"]) + s)


def keret_allapot(idoszak: Optional[str] = None) -> dict:
    with _tx() as t:
        r = t.sor("munkasor_keret", idoszak or ejszaka())
    return dict(r) if r else {"id": idoszak or ejszaka(), "foglalt_usd": 0.0, "koltott_usd": 0.0, "foglalt_s": 0.0,
                              "koltott_s": 0.0}


def tabla_koltes(tabla_id, usd: float) -> None:
    """A tábla saját költése (a `keret_usd`-hez)."""
    with _tx() as t:
        tb = t.sor(T, int(tabla_id), zarol=True)
        if tb is not None:
            t.ir(T, tb["id"], koltes_usd=round(float(tb.get("koltes_usd") or 0) + float(usd or 0), 6))


# ══ 19. A DISZPÉCSER EGY KÖRE ═══════════════════════════════════════════════════════════════════════════════════

@dataclass
class TickEredmeny:
    visszavetel: VisszavetelEredmeny = field(default_factory=VisszavetelEredmeny)
    elolepett: int = 0
    inditott: list = field(default_factory=list)          # [(kártya, futás, szerep, sáv)]
    arnyek: list = field(default_factory=list)            # árnyékban: ezeket indítaná
    kihagyva: list = field(default_factory=list)          # [(kártya, ok)] — keret, tábla-keret
    zarolva: list = field(default_factory=list)           # az indítás kudarca zárolta


def tick(*, szerepek: Iterable[str], inditas: Optional[Callable[[dict], None]] = None,
         elo: Optional[Callable[[dict], Optional[bool]]] = None, megszakit: Optional[Callable[[dict], None]] = None,
         max_futo: int = 3, failure_limit: Optional[int] = None, munkas_nev: Optional[Callable[[dict], str]] = None,
         arnyek: bool = False, elofoglal: Optional[Callable[[dict], Optional[str]]] = None,
         visszaad: Optional[Callable[[dict], None]] = None) -> TickEredmeny:
    """Egy diszpécser-kör (kanban_db_dispatch.dispatch_once): (1) a példány életjele, (2) a lejárt / halott /
    beragadt futások, (3) a függőségek feloldása, (4) a kapacitáson belül a `szerepek` induló kártyái — előbb az
    átnézésre várók egy helye fenntartva (különben a tartós ready-sor kiéheztetné az ellenőrt), aztán a ready-sáv.

    `elofoglal(kártya) → None | ok`: a keret ELŐZETES lefoglalása (ok = kihagyás, nem hiba); `visszaad(kártya)`: ha a
    foglalás elveszett. `inditas(kártya)`: a munkás indítása (hibája = indítási kudarc, a számlálóba). `arnyek`: csak
    kiírja, mit indítana (kártyánként egyszer) — a modell nem fut, pénz nem megy."""
    e = TickEredmeny()
    try:
        peldany_eletjel()
    except Exception as ex:  # noqa: BLE001 — az életjel írása maga is bukhat (Hirmagnet 08-03): a kör megy tovább
        logger.warning("munkasor: a példány életjele nem íródott: %s", ex)
    e.visszavetel = lejart_foglalasok(elo=elo, megszakit=megszakit, failure_limit=failure_limit)
    e.elolepett = ujraszamol(failure_limit=failure_limit)
    szerepek = [s for s in dict.fromkeys(szerepek or ()) if s]
    if not szerepek:
        return e
    with _tx() as t:
        # a kapacitás a SAJÁT példány futó munkásaié (a másik példány a sajátjait számolja)
        futo = sum(1 for r in t.sorok(K, {"status": "running"}) if r.get("current_run_id")
                   and (t.sor(F, r["current_run_id"]) or {}).get("peldany") == PELDANY)
        review = t.sorok(K, {"status": "review", "szerep": szerepek, "claim_lock": None},
                         rend=[("prioritas", "desc"), ("id", "asc")], limit=50)
        ready = t.sorok(K, {"status": "ready", "szerep": szerepek, "claim_lock": None},
                        rend=[("prioritas", "desc"), ("id", "asc")], limit=50)
        tablak_ = {x: t.sor(T, x) for x in {k["tabla_id"] for k in review + ready}}
    hely = max(0, int(max_futo) - futo)
    if hely <= 0:
        return e
    ready_hely = hely - 1 if (review and hely > 1) else hely
    indult = 0
    for sav, sor in (("ready", ready), ("review", review)):
        for k in sor:
            if indult >= (ready_hely if sav == "ready" else hely):
                break
            tb = tablak_.get(k["tabla_id"]) or {}
            if tb.get("status") != "nyitott":
                continue
            if tb.get("keret_usd") is not None and float(tb.get("koltes_usd") or 0) >= float(tb["keret_usd"]):
                e.kihagyva.append((k["id"], "a tábla kerete elfogyott"))
                continue
            if arnyek:
                _arnyek_jel(k)
                e.arnyek.append(k["id"])
                indult += 1
                continue
            if elofoglal is not None:
                ok = elofoglal(k)
                if ok:
                    e.kihagyva.append((k["id"], ok))
                    continue
            nev = munkas_nev(k) if munkas_nev else f"bridge-{k['id']}"
            fog = (foglal_atnezes if sav == "review" else foglal)(k["id"], munkas=nev, peldany=PELDANY,
                                                                   szerep=k.get("szerep"))
            if fog is None:
                if visszaad is not None:
                    _csendben(visszaad, k)
                continue
            try:
                if inditas is not None:
                    inditas(fog)
                e.inditott.append((fog["id"], fog["current_run_id"], fog.get("szerep"), sav))
                indult += 1
            except Exception as ex:  # noqa: BLE001 — az indítás kudarca a kártyán látszik és számol
                if visszaad is not None:
                    _csendben(visszaad, fog)
                if kudarc(fog["id"], f"indítás: {type(ex).__name__}: {ex}", kimenet="spawn_failed",
                          failure_limit=failure_limit, release_claim=True, end_run=True):
                    e.zarolva.append(fog["id"])
    return e


def _arnyek_jel(k: dict) -> None:
    """Árnyékban a kártyára EGYSZER kerül „ezt indítaná” esemény (nem percenként)."""
    with _tx() as t:
        utolso = t.sorok(E, {"kartya_id": k["id"]}, rend=[("id", "desc")], limit=1)
        if utolso and utolso[0]["fajta"] == "arnyek_inditana":
            return
        _esemeny(t, k, "arnyek_inditana", {"szerep": k.get("szerep"), "status": k["status"]})
