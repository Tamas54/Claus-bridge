# Forrás: hermes-agent tools/skill_usage.py, tools/skill_ledger.py, agent/curator_backup.py @ 90f5ed2 (MIT) — a fájlrendszeres tár (.usage.json, JSONL-napló, blob-mappa, tar.gz-mentés) helyett Postgres-táblák, egy tranzakciós felülettel.
"""SKILL-TÁR (2026-12-02, Hermes-átvétel 1. hullám, web-Claus #3382) — a skillek Postgres-tára.

MIÉRT
-----
A Hermes a skilleket mappákban tartja (`~/.hermes/skills/<kategória>/<név>/SKILL.md` + references/ templates/ scripts/
assets/), a használatot egy `.usage.json` oldalkocsiban, a módosítások naplóját JSONL-ben, a mentést tar.gz-ben. Nálunk
SQLite és JSONL tartós tárnak tilos (házi szabály), a Railway fájlrendszere pedig minden deploynál elvész. Ezért a skill
FÁJLJAI SOROK, és minden, ami a Hermesnél oldalkocsi volt, saját tábla. Teszt alatt és DSN nélkül memória-tár fut
ugyanazzal a felülettel (`pgtar.van()` hamis → a hívó kimondja).

HOGYAN
------
Öt új tábla (CREATE TABLE IF NOT EXISTS, a `pgtar.sema` egyszer futtatja; élő táblát nem módosít):
  * `skill_fajl`    — (hatókör, név, út) → tartalom. Az út a skill mappáján belüli relatív út (`SKILL.md`,
                       `references/x.md`). Egy skill = a sorai; a SKILL.md sor léte maga a skill léte.
  * `skill_allapot` — (hatókör, név) → a Hermes használati rekordja (számlálók, állapot active/stale/archived, pinned,
                       locked, created_by) és a Bridge mezői (kategória, eljárás-kudarcok, forrás, telepítés).
  * `skill_naplo`   — a Hermes skill-naplója: minden módosítás egy sor, előtte/utána fájl-jegyzékkel (út + sha256).
  * `skill_blob`    — a jegyzékek tartalma, sha256 szerint egyszer (a Hermes `.curator_backups/blobs/` mappája).
  * `skill_mentes`  — a kurátor futás előtti mentése (a Hermes tar.gz-je): minden skill-sor és állapot egy jsonb-ben.

EGY TRANZAKCIÓ = EGY MŰVELET. Minden írás `tranzakcio(ir=True)` alatt fut: Postgresen egy kapcsolat, egy tranzakció és egy
tranzakciós tanácsadó zár (`pg_advisory_xact_lock`) — a skill-írások sorosak (kevés van belőlük), a hiba mindent
visszagörget. Ez adja a Hermes „atomi köteg” (batch) és a fájlonkénti zár szemantikáját egyszerre: a köteg egy
tranzakció, a kudarc visszagörgeti az összes érintett skillt. A memória-tár ugyanezt egy zárral és egy pillanatképpel
teszi.

MIT AD
------
`tar()` — a folyamat tára; `MemSkilltar` / `PgSkilltar` — a két megvalósítás; a tranzakció műveletei (`fajlok`, `fajl_ir`,
`allapot`, `naplo_ir`, `blob_ir`, `mentes_ir`, …). A szabályok (ki írhat, mit, milyen őrökkel) NEM itt vannak, hanem a
`skill_kezelo.py`-ban és a `skill_kurator.py`-ban.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from contextlib import contextmanager

import pgtar

SEMA = """
CREATE TABLE IF NOT EXISTS skill_fajl (
    hatokor   text NOT NULL,
    nev       text NOT NULL,
    ut        text NOT NULL,
    tartalom  text NOT NULL,
    sha256    text NOT NULL,
    modositva timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (hatokor, nev, ut)
);
CREATE TABLE IF NOT EXISTS skill_allapot (
    hatokor   text NOT NULL,
    nev       text NOT NULL,
    adat      jsonb NOT NULL,
    frissitve timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (hatokor, nev)
);
CREATE TABLE IF NOT EXISTS skill_naplo (
    sor       bigserial PRIMARY KEY,
    id        text NOT NULL UNIQUE,
    ido       timestamptz NOT NULL DEFAULT now(),
    hatokor   text NOT NULL,
    skill     text NOT NULL,
    adat      jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS skill_naplo_skill ON skill_naplo (hatokor, skill, sor DESC);
CREATE TABLE IF NOT EXISTS skill_blob (
    sha256    text PRIMARY KEY,
    tartalom  text NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_mentes (
    id        text PRIMARY KEY,
    ido       timestamptz NOT NULL DEFAULT now(),
    ok        text NOT NULL,
    adat      jsonb NOT NULL
)"""

#: a skill-írások sorosítása (Postgres tranzakciós tanácsadó zár) — a Hermes `.locks/<sha>.lock` fájljainak helyén
ZAR_KULCS = 7_242_0122


def sha(tartalom: str) -> str:
    return hashlib.sha256(str(tartalom).encode("utf-8", "surrogatepass")).hexdigest()


def _most() -> float:
    return time.time()


# ══ MEMÓRIA-TÁR (teszt, DSN nélküli futás) ══════════════════════════════════════════════════════════════════════

class MemSkilltar:
    """Ugyanaz a felület memóriában. Az írás-tranzakció pillanatképet vesz, és hibánál visszaállítja."""

    postgres = False

    def __init__(self):
        self.fajl: dict[tuple[str, str, str], str] = {}
        self.allapot: dict[tuple[str, str], dict] = {}
        self.naplo: list[dict] = []          # a legrégebbi elöl
        self.blob: dict[str, str] = {}
        self.mentes: dict[str, dict] = {}
        self._zar = threading.RLock()

    @contextmanager
    def tranzakcio(self, ir: bool = False):
        with self._zar:
            if not ir:
                yield _MemT(self)
                return
            elotte = copy.deepcopy((self.fajl, self.allapot, self.naplo, self.blob, self.mentes))
            try:
                yield _MemT(self)
            except BaseException:
                self.fajl, self.allapot, self.naplo, self.blob, self.mentes = elotte
                raise


class _MemT:
    def __init__(self, t: MemSkilltar):
        self.t = t

    # ── fájlok ──
    def fajlok(self, h: str, n: str) -> dict[str, str]:
        return {u: c for (hh, nn, u), c in sorted(self.t.fajl.items()) if hh == h and nn == n}

    def fajl(self, h: str, n: str, ut: str) -> str | None:
        return self.t.fajl.get((h, n, ut))

    def fajl_ir(self, h: str, n: str, ut: str, tartalom: str) -> None:
        self.t.fajl[(h, n, ut)] = str(tartalom)

    def fajl_torol(self, h: str, n: str, ut: str) -> bool:
        return self.t.fajl.pop((h, n, ut), None) is not None

    def skill_fajlok_torol(self, h: str, n: str) -> int:
        kulcsok = [k for k in self.t.fajl if k[0] == h and k[1] == n]
        for k in kulcsok:
            del self.t.fajl[k]
        return len(kulcsok)

    def skillek(self, hatokorok=None) -> list[tuple[str, str]]:
        return sorted({(h, n) for (h, n, u) in self.t.fajl if u == "SKILL.md"
                       and (hatokorok is None or h in hatokorok)})

    # ── állapot ──
    def allapot(self, h: str, n: str) -> dict | None:
        d = self.t.allapot.get((h, n))
        return copy.deepcopy(d) if d is not None else None

    def allapot_ir(self, h: str, n: str, adat: dict) -> None:
        self.t.allapot[(h, n)] = json.loads(json.dumps(adat))

    def allapot_torol(self, h: str, n: str) -> None:
        self.t.allapot.pop((h, n), None)

    def allapotok(self, hatokorok=None) -> dict[tuple[str, str], dict]:
        return {k: copy.deepcopy(v) for k, v in self.t.allapot.items() if hatokorok is None or k[0] in hatokorok}

    # ── blob ──
    def blob_ir(self, tartalom: str) -> str:
        s = sha(tartalom)
        self.t.blob.setdefault(s, str(tartalom))
        return s

    def blob(self, s: str) -> str | None:
        return self.t.blob.get(s)

    # ── napló ──
    def naplo_ir(self, e: dict) -> None:
        self.t.naplo.append(json.loads(json.dumps(e)))

    def naplo_lista(self, *, hatokor: str | None = None, skill: str | None = None, limit: int | None = None) -> list[dict]:
        sor = [copy.deepcopy(e) for e in reversed(self.t.naplo)
               if (hatokor is None or e.get("hatokor") == hatokor) and (skill is None or e.get("skill") == skill)]
        return sor[:limit] if limit is not None else sor

    def naplo_egy(self, azon: str) -> dict | None:
        return next((copy.deepcopy(e) for e in self.t.naplo if e.get("id") == azon), None)

    # ── mentés ──
    def mentes_ir(self, azon: str, ok: str, adat: dict) -> None:
        self.t.mentes[azon] = {"id": azon, "ok": ok, "ido": _most(), "adat": json.loads(json.dumps(adat))}

    def mentesek(self) -> list[dict]:
        return [{k: v for k, v in m.items() if k != "adat"} | {"darab": len(m["adat"].get("fajlok") or [])}
                for m in sorted(self.t.mentes.values(), key=lambda m: (m["ido"], m["id"]), reverse=True)]

    def mentes(self, azon: str) -> dict | None:
        m = self.t.mentes.get(azon)
        return copy.deepcopy(m) if m else None

    def mentes_torol(self, azon: str) -> None:
        self.t.mentes.pop(azon, None)


# ══ POSTGRES ═══════════════════════════════════════════════════════════════════════════════════════════════════

class PgSkilltar:
    postgres = True

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    @contextmanager
    def tranzakcio(self, ir: bool = False):
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "skill", SEMA)
            if ir:
                k.execute("SELECT pg_advisory_xact_lock(%s)", [ZAR_KULCS])
            yield _PgT(k)


class _PgT:
    def __init__(self, k):
        self.k = k

    def fajlok(self, h: str, n: str) -> dict[str, str]:
        return {r["ut"]: r["tartalom"] for r in self.k.execute(
            "SELECT ut, tartalom FROM skill_fajl WHERE hatokor = %s AND nev = %s ORDER BY ut", [h, n]).fetchall()}

    def fajl(self, h: str, n: str, ut: str) -> str | None:
        r = self.k.execute("SELECT tartalom FROM skill_fajl WHERE hatokor = %s AND nev = %s AND ut = %s",
                           [h, n, ut]).fetchone()
        return r["tartalom"] if r else None

    def fajl_ir(self, h: str, n: str, ut: str, tartalom: str) -> None:
        self.k.execute("INSERT INTO skill_fajl (hatokor, nev, ut, tartalom, sha256) VALUES (%s, %s, %s, %s, %s) "
                       "ON CONFLICT (hatokor, nev, ut) DO UPDATE SET tartalom = EXCLUDED.tartalom, "
                       "sha256 = EXCLUDED.sha256, modositva = now()", [h, n, ut, str(tartalom), sha(tartalom)])

    def fajl_torol(self, h: str, n: str, ut: str) -> bool:
        return self.k.execute("DELETE FROM skill_fajl WHERE hatokor = %s AND nev = %s AND ut = %s",
                              [h, n, ut]).rowcount > 0

    def skill_fajlok_torol(self, h: str, n: str) -> int:
        return self.k.execute("DELETE FROM skill_fajl WHERE hatokor = %s AND nev = %s", [h, n]).rowcount

    def skillek(self, hatokorok=None) -> list[tuple[str, str]]:
        if hatokorok is None:
            sorok = self.k.execute("SELECT hatokor, nev FROM skill_fajl WHERE ut = 'SKILL.md' ORDER BY 1, 2").fetchall()
        else:
            sorok = self.k.execute("SELECT hatokor, nev FROM skill_fajl WHERE ut = 'SKILL.md' AND hatokor = ANY(%s) "
                                   "ORDER BY 1, 2", [list(hatokorok)]).fetchall()
        return [(r["hatokor"], r["nev"]) for r in sorok]

    def allapot(self, h: str, n: str) -> dict | None:
        r = self.k.execute("SELECT adat FROM skill_allapot WHERE hatokor = %s AND nev = %s", [h, n]).fetchone()
        return r["adat"] if r else None

    def allapot_ir(self, h: str, n: str, adat: dict) -> None:
        self.k.execute("INSERT INTO skill_allapot (hatokor, nev, adat) VALUES (%s, %s, %s) ON CONFLICT (hatokor, nev) "
                       "DO UPDATE SET adat = EXCLUDED.adat, frissitve = now()", [h, n, pgtar.jsonb(adat)])

    def allapot_torol(self, h: str, n: str) -> None:
        self.k.execute("DELETE FROM skill_allapot WHERE hatokor = %s AND nev = %s", [h, n])

    def allapotok(self, hatokorok=None) -> dict[tuple[str, str], dict]:
        if hatokorok is None:
            sorok = self.k.execute("SELECT hatokor, nev, adat FROM skill_allapot").fetchall()
        else:
            sorok = self.k.execute("SELECT hatokor, nev, adat FROM skill_allapot WHERE hatokor = ANY(%s)",
                                   [list(hatokorok)]).fetchall()
        return {(r["hatokor"], r["nev"]): r["adat"] for r in sorok}

    def blob_ir(self, tartalom: str) -> str:
        s = sha(tartalom)
        self.k.execute("INSERT INTO skill_blob (sha256, tartalom) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       [s, str(tartalom)])
        return s

    def blob(self, s: str) -> str | None:
        r = self.k.execute("SELECT tartalom FROM skill_blob WHERE sha256 = %s", [s]).fetchone()
        return r["tartalom"] if r else None

    def naplo_ir(self, e: dict) -> None:
        self.k.execute("INSERT INTO skill_naplo (id, hatokor, skill, adat) VALUES (%s, %s, %s, %s)",
                       [e["id"], e.get("hatokor") or "", e.get("skill") or "", pgtar.jsonb(e)])

    def naplo_lista(self, *, hatokor: str | None = None, skill: str | None = None, limit: int | None = None) -> list[dict]:
        felt, param = [], []
        if hatokor is not None:
            felt.append("hatokor = %s")
            param.append(hatokor)
        if skill is not None:
            felt.append("skill = %s")
            param.append(skill)
        sql = "SELECT adat FROM skill_naplo" + (" WHERE " + " AND ".join(felt) if felt else "") + " ORDER BY sor DESC"
        if limit is not None:
            sql += " LIMIT %s"
            param.append(int(limit))
        return [r["adat"] for r in self.k.execute(sql, param).fetchall()]

    def naplo_egy(self, azon: str) -> dict | None:
        r = self.k.execute("SELECT adat FROM skill_naplo WHERE id = %s", [azon]).fetchone()
        return r["adat"] if r else None

    def mentes_ir(self, azon: str, ok: str, adat: dict) -> None:
        self.k.execute("INSERT INTO skill_mentes (id, ok, adat) VALUES (%s, %s, %s)", [azon, ok, pgtar.jsonb(adat)])

    def mentesek(self) -> list[dict]:
        return [{"id": r["id"], "ok": r["ok"], "ido": r["ido"].timestamp(), "darab": r["darab"]}
                for r in self.k.execute("SELECT id, ok, ido, jsonb_array_length(adat->'fajlok') AS darab "
                                        "FROM skill_mentes ORDER BY ido DESC, id DESC").fetchall()]

    def mentes(self, azon: str) -> dict | None:
        r = self.k.execute("SELECT id, ok, ido, adat FROM skill_mentes WHERE id = %s", [azon]).fetchone()
        return {"id": r["id"], "ok": r["ok"], "ido": r["ido"].timestamp(), "adat": r["adat"]} if r else None

    def mentes_torol(self, azon: str) -> None:
        self.k.execute("DELETE FROM skill_mentes WHERE id = %s", [azon])


_MEM = MemSkilltar()


def tar():
    """A folyamat tára: Postgres, ha van (`pgtar.van()`); különben memória — újraindulásig él."""
    return PgSkilltar() if pgtar.van() else _MEM
