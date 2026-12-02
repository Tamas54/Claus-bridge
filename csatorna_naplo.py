"""CSATORNA-NAPLÓ (2026-12-02, Hermes-átvétel „CSATORNÁK”) — egy bejövő üzenet egyszer fut, egy válasz egyszer megy ki.

MIÉRT
-----
A webhookok ismételnek (a Meta 7 napig, a Twilio percekig), a Bridge újraindul (Railway-deploy, két példány egy
pillanatra együtt él), a szolgáltató visszautasít (sebességkorlát, átmeneti hiba). A `csatornak.Kozpont` eddig csak a
memóriájában jegyezte a látott üzenetet: újraindulás után ugyanaz az üzenet újra lefutott, a bukott válasz pedig
elveszett. A Hermes erre a kézbesítés-naplót használja (`gateway/delivery_ledger.py`, a gateway SQLite-tárában) — nálunk
POSTGRES (házi szabály), a tiszta logika szó szerint az övé (`atvett/hermes_agent/gateway/delivery_ledger.py`).

HOGYAN
------
* BEJÖVŐ FOGLALÁS (`bejovo_foglal`): (csatorna, üzenetazonosító) elsődleges kulcs; `INSERT … ON CONFLICT DO NOTHING`.
  Aki elsőnek foglal, az futtatja a kört — a második példány, a második webhook, az újraindulás utáni ismétlés nem.
* KIMENŐ KÖTELEZETTSÉG (a Hermes négy állapota, magyar néven): `fuggo` (felvéve, még nem küldtük) → `probal` (a küldés
  előtt, a próbaszám nő) → `kezbesitve` (csak sikeres küldés után) | `bukott` (a szolgáltató visszautasította).
  Az azonosító a Hermesé: sha256(beszélgetés | a bejövő üzenet azonosítója | a válasz szövege) — ugyanaz a válasz
  ugyanarra az üzenetre UGYANAZ a sor, így egy kézbesített válasz soha nem megy ki kétszer.
* ÚJRAKÜLDÉS (`esedekes`): a bukott sor a Hermes ütemén (30 s, 120 s; áradásnál a szolgáltató kért várakozása; halott
  cél soha) jön újra; a más futásé maradt `fuggo`/`probal` sor (újraindulás közben szakadt meg) `UJRAINDULAS_TURELEM`
  után. Legfeljebb `MAX_ATTEMPTS` próba, 24 óra után `feladva`. Ami esetleg már megérkezett (`probal`/`bukott`), az
  jelöléssel megy újra (`JEL_*`, magyarul — a SIABOT-szabály: a Kommandantnak szóló szöveg magyar).
* A napló hibája SOHA nem állítja meg a küldést (a Hermes elve: „ledger failures must never block a send”).

MIT AD
------
`naplo()` → `PgNaplo` (ha van Postgres) vagy egy ÚJ `MemNaplo` (teszt, DSN nélkül — kimondva: `tartos` hamis).
Az új táblák (`csatorna_bejovo`, `csatorna_kezbesites`) a `pgtar.sema`-val maguktól létrejönnek.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid

import atvett  # noqa: F401
import pgtar
from atvett.hermes_agent.gateway import delivery_ledger as hl

logger = logging.getLogger("csatorna_naplo")

#: Folyamatonként egyedi futás-azonosító (a Hermes pid + indulási ideje helyett: konténerben a pid mindig 1).
FUTAS = uuid.uuid4().hex[:16]
#: A más futás `fuggo`/`probal` sora ennyi másodperc után vehető át (deploy-átfedés: a régi példány még küldhet).
UJRAINDULAS_TURELEM = 120.0
BEJOVO_MEGORZES_NAP = 30
KEZBESITETT_MEGORZES_NAP = 7

JEL_UJRAINDULAS = "♻️ Újraküldött válasz — a Bridge küldés közben újraindult, lehet, hogy már megkaptad:\n\n"
JEL_UJRAPROBA = "♻️ Újraküldött válasz — az első küldést a szolgáltató visszautasította, lehet, hogy már megkaptad:\n\n"
JEL_ARADAS = ("♻️ Újraküldött válasz — a szolgáltató sebességkorlátja az eredetit visszautasította, egy része már "
              "megjöhetett:\n\n")

SEMA = """
CREATE TABLE IF NOT EXISTS csatorna_bejovo (
    csatorna  text NOT NULL,
    uzenet_id text NOT NULL,
    futas     text NOT NULL DEFAULT '',
    erkezett  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (csatorna, uzenet_id)
);
CREATE TABLE IF NOT EXISTS csatorna_kezbesites (
    kot_id      text PRIMARY KEY,
    beszelgetes text NOT NULL,
    csatorna    text NOT NULL,
    cimzett     text NOT NULL,
    valasz_erre text NOT NULL DEFAULT '',
    szoveg      text NOT NULL,
    allapot     text NOT NULL DEFAULT 'fuggo',
    probak      integer NOT NULL DEFAULT 0,
    utolso_hiba text NOT NULL DEFAULT '',
    futas       text NOT NULL DEFAULT '',
    letrejott   timestamptz NOT NULL DEFAULT now(),
    frissitve   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS csatorna_kezbesites_allapot ON csatorna_kezbesites (allapot, frissitve);
"""

NYITOTT = ("fuggo", "probal", "bukott")


def kot_id(beszelgetes: str, valasz_erre: str, szoveg: str) -> str:
    return hl.compute_obligation_id(beszelgetes, valasz_erre or "", szoveg)


def jel(sor: dict) -> str:
    """A sor újraküldésének jelölése: ami biztosan nem ment ki (`fuggo`), jelölés nélkül megy."""
    if sor.get("allapot") == "fuggo":
        return ""
    if hl.is_flood_error(sor.get("utolso_hiba")):
        return JEL_ARADAS
    return JEL_UJRAINDULAS if sor.get("futas") != FUTAS else JEL_UJRAPROBA


def esedekes_e(sor: dict, most: float) -> str:
    """'kuld' | 'var' | 'felad' — a Hermes `retry_not_before`-ja és a futás-tulajdon alapján."""
    if int(sor.get("probak") or 0) >= hl.MAX_ATTEMPTS or most - float(sor["letrejott"]) > hl.STALE_AFTER_SECONDS:
        return "felad"
    if sor["allapot"] in ("fuggo", "probal"):
        if sor.get("futas") == FUTAS:
            return "var"                                         # ez a futás épp küldi
        return "kuld" if most - float(sor["frissitve"]) >= UJRAINDULAS_TURELEM else "var"
    # bukott
    if sor.get("futas") != FUTAS:                                 # újraindulás: a boot-söprés, az utolsó próbára is
        return "kuld" if not hl.classify_dead_error(str(sor.get("utolso_hiba") or "")) else "felad"
    hatar = hl.retry_not_before(float(sor["frissitve"]), sor.get("utolso_hiba"), sor.get("probak"))
    if hatar is None:
        return "felad" if hl.classify_dead_error(str(sor.get("utolso_hiba") or "")) else "var"
    return "kuld" if most >= hatar else "var"


class MemNaplo:
    """Memória-napló (teszt, DSN nélkül): újraindulásig él — a hívó kimondja (`tartos` hamis)."""
    tartos = False

    def __init__(self):
        self._zar = threading.Lock()
        self._be: dict[tuple[str, str], float] = {}
        self._ki: dict[str, dict] = {}

    def bejovo_foglal(self, csatorna: str, uzenet_id: str) -> bool:
        with self._zar:
            k = (csatorna, uzenet_id)
            if k in self._be:
                return False
            self._be[k] = time.time()
            return True

    def felvesz(self, kid: str, *, beszelgetes: str, csatorna: str, cimzett: str, valasz_erre: str,
                szoveg: str) -> dict:
        with self._zar:
            if kid not in self._ki:
                most = time.time()
                self._ki[kid] = {"kot_id": kid, "beszelgetes": beszelgetes, "csatorna": csatorna, "cimzett": cimzett,
                                 "valasz_erre": valasz_erre or "", "szoveg": szoveg, "allapot": "fuggo", "probak": 0,
                                 "utolso_hiba": "", "futas": FUTAS, "letrejott": most, "frissitve": most}
            return dict(self._ki[kid])

    def foglal_kuldesre(self, kid: str, elozo_allapot: str, elozo_frissitve: float, *, ujraproba: bool = True) -> bool:
        """Atomi átvétel: csak ha a sor még pontosan olyan, amilyennek láttuk (két söprés ne küldje kétszer). A Hermes
        szerint az ELSŐ küldés nem fogyaszt a próbakeretből (`ujraproba=False`), csak az újraküldés."""
        with self._zar:
            s = self._ki.get(kid)
            if s is None or s["allapot"] != elozo_allapot or s["frissitve"] != elozo_frissitve:
                return False
            s.update(allapot="probal", probak=s["probak"] + (1 if ujraproba else 0), futas=FUTAS, frissitve=time.time())
            return True

    def kezbesitve(self, kid: str) -> None:
        with self._zar:
            if kid in self._ki:
                self._ki[kid].update(allapot="kezbesitve", frissitve=time.time())

    def bukott(self, kid: str, hiba: str) -> None:
        with self._zar:
            if kid in self._ki:
                self._ki[kid].update(allapot="bukott", utolso_hiba=str(hiba or "")[:500], frissitve=time.time())

    def feladva(self, kid: str) -> None:
        with self._zar:
            if kid in self._ki:
                self._ki[kid].update(allapot="feladva", frissitve=time.time())

    def nyitott_sorok(self, csatornak: list[str] | None = None) -> list[dict]:
        with self._zar:
            return [dict(s) for s in self._ki.values()
                    if s["allapot"] in NYITOTT and (csatornak is None or s["csatorna"] in csatornak)]

    def sor(self, kid: str) -> dict | None:
        with self._zar:
            return dict(self._ki[kid]) if kid in self._ki else None

    def allapot(self) -> dict:
        with self._zar:
            d: dict[str, int] = {}
            for s in self._ki.values():
                d[s["allapot"]] = d.get(s["allapot"], 0) + 1
            return {"bejovo": len(self._be), "kimeno": d, "tartos": False}


class PgNaplo:
    tartos = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn
        self._utolso_tisztitas = 0.0

    def _k(self):
        return pgtar.kapcsolat(self.dsn)

    @staticmethod
    def _sor(r) -> dict:
        d = dict(r)
        for m in ("letrejott", "frissitve"):
            if d.get(m) is not None and hasattr(d[m], "timestamp"):
                d[m] = d[m].timestamp()
        return d

    def _tisztit(self, k) -> None:
        if time.time() - self._utolso_tisztitas < 3600:
            return
        self._utolso_tisztitas = time.time()
        k.execute("DELETE FROM csatorna_bejovo WHERE erkezett < now() - make_interval(days => %s)",
                  [BEJOVO_MEGORZES_NAP])
        k.execute("DELETE FROM csatorna_kezbesites WHERE allapot IN ('kezbesitve', 'feladva') "
                  "AND frissitve < now() - make_interval(days => %s)", [KEZBESITETT_MEGORZES_NAP])

    def bejovo_foglal(self, csatorna: str, uzenet_id: str) -> bool:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            r = k.execute("INSERT INTO csatorna_bejovo (csatorna, uzenet_id, futas) VALUES (%s, %s, %s) "
                          "ON CONFLICT DO NOTHING RETURNING uzenet_id", [csatorna, uzenet_id, FUTAS]).fetchone()
            self._tisztit(k)
        return r is not None

    def felvesz(self, kid: str, *, beszelgetes: str, csatorna: str, cimzett: str, valasz_erre: str,
                szoveg: str) -> dict:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            k.execute("INSERT INTO csatorna_kezbesites (kot_id, beszelgetes, csatorna, cimzett, valasz_erre, szoveg, "
                      "futas) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (kot_id) DO NOTHING",
                      [kid, beszelgetes, csatorna, cimzett, valasz_erre or "", szoveg, FUTAS])
            r = k.execute("SELECT * FROM csatorna_kezbesites WHERE kot_id = %s", [kid]).fetchone()
        return self._sor(r)

    def foglal_kuldesre(self, kid: str, elozo_allapot: str, elozo_frissitve: float, *, ujraproba: bool = True) -> bool:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            r = k.execute("UPDATE csatorna_kezbesites SET allapot = 'probal', probak = probak + %s, futas = %s, "
                          "frissitve = now() WHERE kot_id = %s AND allapot = %s "
                          "AND abs(extract(epoch FROM frissitve) - %s) < 0.001 RETURNING kot_id",
                          [1 if ujraproba else 0, FUTAS, kid, elozo_allapot, elozo_frissitve]).fetchone()
        return r is not None

    def _allit(self, kid: str, allapot: str, hiba: str | None = None) -> None:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            if hiba is None:
                k.execute("UPDATE csatorna_kezbesites SET allapot = %s, frissitve = now() WHERE kot_id = %s",
                          [allapot, kid])
            else:
                k.execute("UPDATE csatorna_kezbesites SET allapot = %s, utolso_hiba = %s, frissitve = now() "
                          "WHERE kot_id = %s", [allapot, str(hiba)[:500], kid])

    def kezbesitve(self, kid: str) -> None:
        self._allit(kid, "kezbesitve")

    def bukott(self, kid: str, hiba: str) -> None:
        self._allit(kid, "bukott", hiba or "")

    def feladva(self, kid: str) -> None:
        self._allit(kid, "feladva")

    def nyitott_sorok(self, csatornak: list[str] | None = None) -> list[dict]:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            if csatornak is None:
                rs = k.execute("SELECT * FROM csatorna_kezbesites WHERE allapot IN ('fuggo', 'probal', 'bukott') "
                               "ORDER BY letrejott LIMIT 200").fetchall()
            else:
                rs = k.execute("SELECT * FROM csatorna_kezbesites WHERE allapot IN ('fuggo', 'probal', 'bukott') "
                               "AND csatorna = ANY(%s) ORDER BY letrejott LIMIT 200", [list(csatornak)]).fetchall()
        return [self._sor(r) for r in rs]

    def sor(self, kid: str) -> dict | None:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            r = k.execute("SELECT * FROM csatorna_kezbesites WHERE kot_id = %s", [kid]).fetchone()
        return self._sor(r) if r else None

    def allapot(self) -> dict:
        with self._k() as k:
            pgtar.sema(k, "csatorna_naplo", SEMA)
            rs = k.execute("SELECT allapot, count(*) AS n FROM csatorna_kezbesites GROUP BY allapot").fetchall()
            be = k.execute("SELECT count(*) AS n FROM csatorna_bejovo").fetchone()
        return {"bejovo": int(be["n"]), "kimeno": {r["allapot"]: int(r["n"]) for r in rs}, "tartos": True}


def naplo():
    """Postgres, ha van; különben egy ÚJ memória-napló (példányonként — a tesztek egymásét nem látják)."""
    return PgNaplo() if pgtar.van() else MemNaplo()
