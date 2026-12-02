"""JEGYZETHÁLÓZAT A BRIDGE-BEN (2026-12-02, Hermes-átvétel 1. hullám, tanulókör) — a tartós tanulság a MI jegyzetformánkban.

MIÉRT
-----
A Kommandant (12-02): „a mi új memóriarendszerünk amúgy az alap!” A mi rendszerünk a TUDÁSBÁZIS + a JEGYZETHÁLÓZAT
(`~/.claude/projects/-home-tamas1/memory/`): egy tény = egy jegyzet, frontmatterrel (`name`, `description`,
`metadata.type`: user / feedback / project / reference), a feedback- és projektjegyzetben **Why:** és **How to apply:**
sor, a kapcsolatok `[[név]]` alakban; fölötte egy rövid index (`MEMORY.md`), aminek az „⛔ ALAPELVEK” része mindig a
promptban van; a pgvector-tudásbázis (`~/memoria-rag`) minden jegyzetet kereshetővé tesz. A Hermes USER/MEMORY tára
(`memoria_mag.py`) ezért NEM második igazságforrás: a mindig-promptban rész a mi indexünk mintája (egy sor = egy jegyzet
címe), a tartós tény maga EZ a jegyzet.

HOGYAN
------
* TÁR: Postgres (`pgtar`): `memoria_jegyzet` (gazdánként és nevenként egy jegyzet) és `memoria_jegyzet_naplo` (minden
  írás előtte–utána: egylépéses visszavonás). DSN nélkül és teszt alatt memória-tár ugyanazzal a felülettel.
* GAZDA: egy ember jegyzethálózata — a Kommandanté (`kommandant`: a Feldwebel, a Leutnant, az ügynökök, a tanulókör
  mind ide ír), egy nem-core példányé (Réka) külön. A hatókör a `memoria_mag.hozzafer` szabálya.
* FORMA: `md()` pontosan a mi jegyzetünket adja (frontmatter + törzs + „Kapcsolódó: [[…]]”), `md_bol()` visszaolvassa
  (a régi lapos `type:` és az új `metadata.type` alakot is). `ervenyes()` a formaszabály: a feedback/projekt
  jegyzetből nem hiányozhat a **Why:** és a **How to apply:**; fenyegetésminta (a memória-szkenner) és titok
  (`eljaras.tisztit`) nem kerülhet be.
* ZÁR: a Kommandant írta (`kommandant`) és a gépi memóriából átemelt (`atemelt`) jegyzethez ügynök nem nyúl (a
  „Kommandant szerkesztése zár” szabály); mellé új jegyzetet írhat.
* TÖRLÉS NINCS: az archiválás és a visszavonás is naplózott állapotváltás.

MIT AD
------
* `tar()` / `tar_beallit()`, `JegyzetHiba`, `ervenyes()`, `md()`, `md_bol()`, `nev_slug()`.
* `export(mappa)` és `python -m memoria_jegyzet export <mappa>` — a Bridge saját jegyzetei .md-fájlként, pontosan a
  gépi memória formájában: a `~/memoria-rag` éjszakai gyűjtője ebből veszi fel őket (`bridge_jegyzet` forrás; mi kell
  hozzá: `atvett/hermes_agent/atvetel/h1_tanulokor.md`, „A memória a mi rendszerünkön”).
* `memory_md_szakaszok()`, `atemel_terv()`, `atemel()` — a kezdőtartalom determinisztikusan a `MEMORY.md` „⛔ ALAPELVEK”
  és „Ki kicsoda” szakaszából (a jegyzetek + a mindig-promptban sorok). ÉLESBEN NEM FUT MAGÁTÓL: cli-Claus indítja, ha a
  Kommandant rábólint (`python -m memoria_jegyzet atemel <MEMORY.md> --eles`; alapból csak a tervet írja ki).
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("memoria_jegyzet")

TIPUSOK = ("user", "feedback", "project", "reference")
#: a Why / How to apply sor kötelező (a mi formánk: a feedback- és a projektjegyzet indoklással és alkalmazással él)
INDOKOLT_TIPUSOK = ("feedback", "project")
WHY_JEL, HOW_JEL = "**Why:**", "**How to apply:**"
KOMMANDANT = "kommandant"
#: ezt a jegyzetet ügynök nem írhatja át (a Kommandant keze, vagy a gépi memóriából átemelt jegyzete)
ZAROLT_FORRAS = ("kommandant", "atemelt")
LEIRAS_MAX = 300
TORZS_MAX = 6000
NEV_MAX = 80
_NEV_MINTA = re.compile(r"^[a-z0-9][a-z0-9_-]{2,79}$")
_LINK = re.compile(r"\[\[([^\[\]\n|]{2,100})\]\]")

SEMA = """
CREATE TABLE IF NOT EXISTS memoria_jegyzet (
    gazda       text NOT NULL,
    nev         text NOT NULL,
    cim         text NOT NULL DEFAULT '',
    leiras      text NOT NULL,
    tipus       text NOT NULL,
    torzs       text NOT NULL,
    kapcsolatok jsonb NOT NULL DEFAULT '[]'::jsonb,
    forras      text NOT NULL DEFAULT '',
    ki          text NOT NULL DEFAULT '',
    munkamenet  text NOT NULL DEFAULT '',
    eredeti     text NOT NULL DEFAULT '',
    allapot     text NOT NULL DEFAULT 'aktiv',
    letrehozva  timestamptz NOT NULL DEFAULT now(),
    modositva   timestamptz NOT NULL DEFAULT now(),
    verzio      integer NOT NULL DEFAULT 1,
    PRIMARY KEY (gazda, nev)
);
CREATE TABLE IF NOT EXISTS memoria_jegyzet_naplo (
    id      bigserial PRIMARY KEY,
    ido     timestamptz NOT NULL DEFAULT now(),
    gazda   text NOT NULL,
    nev     text NOT NULL,
    ki      text NOT NULL DEFAULT '',
    forras  text NOT NULL DEFAULT '',
    muvelet text NOT NULL,
    elotte  jsonb,
    utana   jsonb
);
CREATE INDEX IF NOT EXISTS memoria_jegyzet_naplo_nev ON memoria_jegyzet_naplo (gazda, nev, id DESC)"""

#: a jegyzet mezői (a tárban és a naplóban ugyanez a szótár)
MEZOK = ("nev", "cim", "leiras", "tipus", "torzs", "kapcsolatok", "forras", "ki", "munkamenet", "eredeti", "allapot",
         "letrehozva", "modositva", "verzio")


class JegyzetHiba(ValueError):
    """A jegyzet nem felel meg a formának (a szöveg angol: a modellnek szól, mint a memória-eszköz hibái)."""


# ══ 1. FORMA ══════════════════════════════════════════════════════════════════════════════════════════════════════

def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def nev_slug(szoveg: str, *, tipus: str = "", max_kar: int = 60) -> str:
    """Szövegből jegyzetnév a gépi memória fájlnév-alakjában: `<típus>_<szavak>` (kisbetű, ékezet nélkül, aláhúzás)."""
    s = re.sub(r"[^a-z0-9]+", "_", _ekezet_nelkul(szoveg)).strip("_")
    s = "_".join(s.split("_")[:8])[:max_kar].strip("_") or "jegyzet"
    if tipus and not s.startswith(f"{tipus}_"):
        s = f"{tipus}_{s}"
    return s[:NEV_MAX].strip("_")


def linkek(szoveg: str) -> list[str]:
    """A szöveg `[[név]]` kapcsolatai, sorrendben, ismétlés nélkül."""
    return list(dict.fromkeys(m.group(1).strip() for m in _LINK.finditer(str(szoveg or ""))))


def _iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else float(t), timezone.utc).isoformat(timespec="seconds")


def ervenyes(adat: dict, *, titkok=(), szigoru: bool = True) -> dict:
    """A jegyzet a mi formánkban (normalizálva), vagy `JegyzetHiba` (angol szöveg a modellnek). Nem ír semmit.
    `szigoru=False`: a Why / How to apply sort nem követeli meg (az átemelt régi gépi jegyzet szövegét nem írjuk át)."""
    a = dict(adat or {})
    tipus = str(a.get("tipus") or a.get("type") or "").strip().lower()
    if tipus not in TIPUSOK:
        raise JegyzetHiba(f"Bridge note: type must be one of {', '.join(TIPUSOK)} (got '{tipus[:40]}').")
    leiras = " ".join(str(a.get("leiras") or a.get("description") or "").split())
    if len(leiras) < (8 if szigoru else 1):
        raise JegyzetHiba("Bridge note: 'description' is required — one line that states the fact (min 8 chars).")
    if len(leiras) > LEIRAS_MAX:
        raise JegyzetHiba(f"Bridge note: 'description' is {len(leiras)} chars; keep it to one line of at most "
                          f"{LEIRAS_MAX} chars (the detail goes into the body).")
    torzs = str(a.get("torzs") or a.get("body") or "").strip() or leiras
    if len(torzs) > (TORZS_MAX if szigoru else 10 * TORZS_MAX):
        raise JegyzetHiba(f"Bridge note: the body is {len(torzs)} chars (limit {TORZS_MAX}); one fact = one note — "
                          f"split it or tighten it.")
    if szigoru and tipus in INDOKOLT_TIPUSOK and (WHY_JEL not in torzs or HOW_JEL not in torzs):
        raise JegyzetHiba(
            f"Bridge note format ({tipus}): the body needs a '{WHY_JEL}' line (the reason, grounded in this "
            f"conversation — a user message or tool result you can point to) and a '{HOW_JEL}' line (when and how the "
            f"rule applies). Nothing was written.")
    nev = str(a.get("nev") or a.get("name") or "").strip()
    nev = nev_slug(nev or leiras, tipus="" if nev else tipus) if not _NEV_MINTA.match(nev) else nev
    kapcs = [str(x).strip().strip("[]").strip() for x in (a.get("kapcsolatok") or a.get("links") or [])]
    kapcs = [x for x in dict.fromkeys(kapcs + linkek(torzs)) if x and x != nev and len(x) <= 100]
    from atvett.hermes_agent.approval.threat_patterns import first_threat_message
    for resz in (leiras, torzs, " ".join(kapcs)):
        tilt = first_threat_message(resz, scope="strict")
        if tilt:
            raise JegyzetHiba(f"Bridge note blocked: {tilt}")
    try:
        import eljaras
        leiras, torzs = eljaras.tisztit(leiras, titkok=titkok), eljaras.tisztit(torzs, titkok=titkok)
    except ImportError:
        pass
    except Exception as e:  # noqa: BLE001 — az eljárás-tisztító elutasítása (kártyaszám, kulcs, jelszavas link)
        raise JegyzetHiba(f"Bridge note refused: {e}") from None
    return {"nev": nev, "cim": " ".join(str(a.get("cim") or "").split())[:200], "leiras": leiras, "tipus": tipus,
            "torzs": torzs, "kapcsolatok": kapcs}


def md(j: dict) -> str:
    """A jegyzet a gépi memória pontos formájában (frontmatter + törzs + a kapcsolatok, ha a törzsben nincsenek)."""
    nev = str(j.get("nev") or "")
    leiras = str(j.get("leiras") or "").replace('"', "'")
    fej = ["---", f"name: {nev.replace('_', '-')}", f'description: "{leiras}"', "metadata:", "  node_type: memory",
           f"  type: {j.get('tipus') or 'reference'}"]
    if j.get("munkamenet"):
        fej.append(f"  originSessionId: {j['munkamenet']}")
    mod = j.get("modositva")
    fej.append(f"  modified: {mod if isinstance(mod, str) else _iso(mod)}")
    if j.get("forras"):
        fej.append(f"  source: bridge/{j['forras']}")
    torzs = str(j.get("torzs") or "").strip()
    hianyzo = [k for k in (j.get("kapcsolatok") or []) if f"[[{k}]]" not in torzs]
    if hianyzo:
        torzs += "\n\nKapcsolódó: " + " · ".join(f"[[{k}]]" for k in hianyzo)
    return "\n".join(fej + ["---", "", torzs, ""])


def _fej_ertek(sor: str) -> str:
    return sor.split(":", 1)[1].strip().strip('"').strip("'") if ":" in sor else ""


def md_bol(szoveg: str, fajlnev: str = "") -> dict:
    """Egy jegyzetfájl → jegyzet-szótár (a régi lapos `type:` és az új `metadata.type` alak is). A név a fájlnév
    törzse (a hook a fájlnévre is mutat), ha van; különben a frontmatter `name`-je."""
    nev = leiras = tipus = munkamenet = ""
    torzs = str(szoveg or "")
    m = re.match(r"^---\n(.*?)\n---\n?", torzs, re.S)
    if m:
        for sor in m.group(1).splitlines():
            s = sor.strip()
            if s.startswith("name:"):
                nev = _fej_ertek(s)
            elif s.startswith("description:"):
                leiras = _fej_ertek(s)
            elif s.startswith("type:"):
                tipus = _fej_ertek(s)
            elif s.startswith("originSessionId:"):
                munkamenet = _fej_ertek(s)
        torzs = torzs[m.end():]
    torzs = torzs.strip()
    if fajlnev:
        nev = Path(fajlnev).stem
    return {"nev": nev, "leiras": " ".join(leiras.split()), "tipus": tipus if tipus in TIPUSOK else "reference",
            "torzs": torzs, "kapcsolatok": linkek(torzs), "munkamenet": munkamenet, "eredeti": fajlnev}


# ══ 2. A TÁR ══════════════════════════════════════════════════════════════════════════════════════════════════════

def _zarolt_hiba(nev: str, forras: str) -> JegyzetHiba:
    return JegyzetHiba(f"Refusing to change note '{nev}': it was written by the Kommandant or imported from his own "
                       f"memory ({forras}). Leave it as it is — write a separate note and link it with [[{nev}]].")


class MemJegyzettar:
    """A tár a folyamat memóriájában — ugyanaz a felület, mint a `PgJegyzettar` (újraindulásig él)."""

    nev = "memória (újraindulásig)"

    def __init__(self):
        self._j: dict[tuple[str, str], dict] = {}
        self._naplo: list[dict] = []
        self._zar = threading.RLock()

    def olvas(self, gazda: str, nev: str) -> dict | None:
        with self._zar:
            j = self._j.get((gazda, nev))
            return copy.deepcopy(j) if j else None

    def lista(self, gazda: str, *, allapot: str | None = "aktiv", limit: int = 500) -> list[dict]:
        with self._zar:
            ki = [copy.deepcopy(j) for (g, _), j in self._j.items()
                  if g == gazda and (allapot is None or j["allapot"] == allapot)]
        return sorted(ki, key=lambda j: str(j["modositva"]), reverse=True)[:limit]

    def _napl(self, gazda, nev, ki, forras, muvelet, elotte, utana) -> int:
        azon = len(self._naplo) + 1
        self._naplo.append({"id": azon, "ido": time.time(), "gazda": gazda, "nev": nev, "ki": ki, "forras": forras,
                            "muvelet": muvelet, "elotte": copy.deepcopy(elotte), "utana": copy.deepcopy(utana)})
        return azon

    def modosit(self, gazda: str, nev: str, fv, *, ki: str, forras: str, muvelet: str) -> tuple[dict | None, int]:
        """Atomi olvasás–módosítás–írás: `fv(régi | None) → új | None` (None: nincs írás). → (új, napló-azonosító)."""
        with self._zar:
            regi = copy.deepcopy(self._j.get((gazda, nev)))
            uj = fv(copy.deepcopy(regi))
            if uj is None:
                return None, 0
            self._j[(gazda, nev)] = copy.deepcopy(uj)
            return uj, self._napl(gazda, nev, ki, forras, muvelet, regi, uj)

    def naplo(self, gazda: str | None = None, nev: str | None = None, limit: int = 30) -> list[dict]:
        with self._zar:
            return [copy.deepcopy(n) for n in reversed(self._naplo)
                    if (gazda is None or n["gazda"] == gazda) and (nev is None or n["nev"] == nev)][:limit]

    def naplo_egy(self, azon) -> dict | None:
        with self._zar:
            return copy.deepcopy(next((n for n in self._naplo if str(n["id"]) == str(azon)), None))


class PgJegyzettar:
    """A tár Postgresben: az írás `SELECT … FOR UPDATE` alatt, a napló ugyanabban a tranzakcióban."""

    nev = "Postgres"

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    @staticmethod
    def _sor(r) -> dict:
        d = {k: r[k] for k in MEZOK if k in r}
        for k in ("letrehozva", "modositva"):
            if d.get(k) is not None and not isinstance(d[k], str):
                d[k] = d[k].isoformat(timespec="seconds")
        d["kapcsolatok"] = list(d.get("kapcsolatok") or [])
        return d

    def olvas(self, gazda: str, nev: str) -> dict | None:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "memoria_jegyzet", SEMA)
            r = k.execute("SELECT * FROM memoria_jegyzet WHERE gazda = %s AND nev = %s", [gazda, nev]).fetchone()
        return self._sor(r) if r else None

    def lista(self, gazda: str, *, allapot: str | None = "aktiv", limit: int = 500) -> list[dict]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "memoria_jegyzet", SEMA)
            sorok = k.execute("SELECT * FROM memoria_jegyzet WHERE gazda = %s AND (%s::text IS NULL OR allapot = %s) "
                              "ORDER BY modositva DESC LIMIT %s", [gazda, allapot, allapot, int(limit)]).fetchall()
        return [self._sor(r) for r in sorok]

    def modosit(self, gazda: str, nev: str, fv, *, ki: str, forras: str, muvelet: str) -> tuple[dict | None, int]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "memoria_jegyzet", SEMA)
            r = k.execute("SELECT * FROM memoria_jegyzet WHERE gazda = %s AND nev = %s FOR UPDATE",
                          [gazda, nev]).fetchone()
            regi = self._sor(r) if r else None
            uj = fv(copy.deepcopy(regi))
            if uj is None:
                return None, 0
            k.execute(
                "INSERT INTO memoria_jegyzet (gazda, nev, cim, leiras, tipus, torzs, kapcsolatok, forras, ki, munkamenet, "
                "eredeti, allapot, letrehozva, modositva, verzio) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s) ON CONFLICT (gazda, nev) DO UPDATE SET cim = EXCLUDED.cim, leiras = EXCLUDED.leiras, "
                "tipus = EXCLUDED.tipus, torzs = EXCLUDED.torzs, kapcsolatok = EXCLUDED.kapcsolatok, forras = "
                "EXCLUDED.forras, ki = EXCLUDED.ki, munkamenet = EXCLUDED.munkamenet, eredeti = EXCLUDED.eredeti, "
                "allapot = EXCLUDED.allapot, modositva = EXCLUDED.modositva, verzio = EXCLUDED.verzio",
                [gazda, nev, uj.get("cim") or "", uj["leiras"], uj["tipus"], uj["torzs"],
                 pgtar.jsonb(list(uj.get("kapcsolatok") or [])), uj.get("forras") or "", uj.get("ki") or "",
                 uj.get("munkamenet") or "", uj.get("eredeti") or "", uj.get("allapot") or "aktiv",
                 uj.get("letrehozva") or _iso(), uj.get("modositva") or _iso(), int(uj.get("verzio") or 1)])
            azon = k.execute("INSERT INTO memoria_jegyzet_naplo (gazda, nev, ki, forras, muvelet, elotte, utana) "
                             "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                             [gazda, nev, ki, forras, muvelet, pgtar.jsonb(regi), pgtar.jsonb(uj)]).fetchone()["id"]
            return uj, int(azon)

    def naplo(self, gazda: str | None = None, nev: str | None = None, limit: int = 30) -> list[dict]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "memoria_jegyzet", SEMA)
            sorok = k.execute(
                "SELECT id, extract(epoch FROM ido) AS ido, gazda, nev, ki, forras, muvelet, elotte, utana FROM "
                "memoria_jegyzet_naplo WHERE (%s::text IS NULL OR gazda = %s) AND (%s::text IS NULL OR nev = %s) "
                "ORDER BY id DESC LIMIT %s", [gazda, gazda, nev, nev, int(limit)]).fetchall()
        return [{**r, "ido": float(r["ido"])} for r in sorok]

    def naplo_egy(self, azon) -> dict | None:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "memoria_jegyzet", SEMA)
            r = k.execute("SELECT id, extract(epoch FROM ido) AS ido, gazda, nev, ki, forras, muvelet, elotte, utana "
                          "FROM memoria_jegyzet_naplo WHERE id = %s", [int(azon)]).fetchone()
        return {**r, "ido": float(r["ido"])} if r else None


_MEM = MemJegyzettar()
_TAR: dict = {"tar": None}
_PG: dict[str, PgJegyzettar] = {}


def tar():
    """A folyamat jegyzettára: Postgres, ha van DSN; különben memória (és ezt a kabin kimondja)."""
    if _TAR["tar"] is not None:
        return _TAR["tar"]
    import pgtar
    if not pgtar.van():
        return _MEM
    return _PG.setdefault(pgtar.dsn(), PgJegyzettar())


def tar_beallit(t) -> None:
    """Teszt és próba: a tár cseréje (None: vissza az alaphoz)."""
    _TAR["tar"] = t


# ══ 3. MŰVELETEK (írás, archiválás, visszavonás, keresés) ═════════════════════════════════════════════════════════

def ir(gazda: str, adat: dict, *, ki: str, forras: str, munkamenet: str = "", t=None, titkok=(),
       ervenyesitve: bool = False) -> tuple[dict, int]:
    """Egy jegyzet írása (új vagy átírás). A zárolt (a Kommandant / átemelt) jegyzetet csak a Kommandant írhatja át.
    → (a jegyzet, napló-azonosító); formahibánál vagy zárnál `JegyzetHiba`."""
    t = t or tar()
    a = dict(adat) if ervenyesitve else {**adat, **ervenyes(adat, titkok=titkok)}
    nev = a["nev"]

    def _fv(regi):
        if regi and regi.get("forras") in ZAROLT_FORRAS and forras != "kommandant" and forras != regi.get("forras"):
            raise _zarolt_hiba(nev, regi["forras"])
        uj = {**(regi or {}), **{k: a[k] for k in ("cim", "leiras", "tipus", "torzs", "kapcsolatok") if k in a}}
        if not uj.get("cim") and regi:
            uj["cim"] = regi.get("cim") or ""
        uj.update(nev=nev, forras=forras, ki=ki, allapot="aktiv", modositva=_iso(),
                  munkamenet=munkamenet or (regi or {}).get("munkamenet") or "",
                  eredeti=a.get("eredeti") or (regi or {}).get("eredeti") or "",
                  letrehozva=(regi or {}).get("letrehozva") or _iso(), verzio=int((regi or {}).get("verzio") or 0) + 1)
        if regi and all(regi.get(k) == uj.get(k) for k in ("cim", "leiras", "tipus", "torzs", "kapcsolatok",
                                                           "allapot")):
            return None      # nincs változás: nincs napló-sor
        return uj
    uj, azon = t.modosit(gazda, nev, _fv, ki=ki, forras=forras, muvelet="ir")
    return (uj or t.olvas(gazda, nev) or {}), azon


def archival(gazda: str, nev: str, *, ki: str, forras: str, t=None) -> int:
    """Archiválás (soha nem töröl): a jegyzet kikerül a keresésből és az exportból, a naplóból visszahozható."""
    t = t or tar()

    def _fv(regi):
        if not regi or regi.get("allapot") == "archivalt":
            return None
        if regi.get("forras") in ZAROLT_FORRAS and forras != "kommandant":
            raise _zarolt_hiba(nev, regi["forras"])
        return {**regi, "allapot": "archivalt", "modositva": _iso()}
    return t.modosit(gazda, nev, _fv, ki=ki, forras=forras, muvelet="archival")[1]


def visszavon(azon, *, ki: str = KOMMANDANT, t=None) -> tuple[bool, str]:
    """Egy napló-sor visszavonása: a jegyzet az írás ELŐTTI állapotba kerül (új jegyzetnél: archivált). Naplózott."""
    t = t or tar()
    n = t.naplo_egy(azon)
    if not n:
        return False, "nincs ilyen napló-sor"
    elotte = n.get("elotte")

    def _fv(regi):
        if elotte:
            return {**elotte, "modositva": _iso(), "verzio": int((regi or elotte).get("verzio") or 1) + 1}
        return {**(regi or n.get("utana") or {}), "allapot": "archivalt", "modositva": _iso()}
    t.modosit(n["gazda"], n["nev"], _fv, ki=ki, forras="kommandant" if ki == KOMMANDANT else ki,
              muvelet=f"visszavonas:{azon}")
    return True, f"Visszavonva: a(z) {n['nev']} jegyzet a(z) {azon}. írás előtti állapotban."


def keres(gazda: str, kulcs: str, *, t=None) -> dict | None:
    """Egy jegyzet név (`[[név]]`, a frontmatter kötőjeles alakja is) vagy cím szerint — az aktívak közül."""
    t = t or tar()
    k = str(kulcs or "").strip().strip("[]").strip()
    if not k:
        return None
    for jel in (k, k.replace("-", "_")):
        j = t.olvas(gazda, jel)
        if j and j.get("allapot") == "aktiv":
            return j
    kk = _ekezet_nelkul(k)
    for j in t.lista(gazda):
        if kk in (_ekezet_nelkul(j.get("cim") or ""), _ekezet_nelkul(j.get("leiras") or "")):
            return j
    return None


def egyedi_nev(gazda: str, nev: str, *, t=None) -> str:
    """A név, ha szabad; különben `_2`, `_3`… (az automatikus jegyzet ne írja felül a meglévőt)."""
    t = t or tar()
    if t.olvas(gazda, nev) is None:
        return nev
    for i in range(2, 100):
        uj = f"{nev[:NEV_MAX - 4]}_{i}"
        if t.olvas(gazda, uj) is None:
            return uj
    return f"{nev[:NEV_MAX - 12]}_{int(time.time())}"


# ══ 4. EXPORT A TUDÁSBÁZISNAK (a ~/memoria-rag éjszakai gyűjtője veszi fel) ════════════════════════════════════

def export(mappa, *, gazda: str = KOMMANDANT, t=None) -> list[str]:
    """A Bridge SAJÁT, aktív jegyzetei `<név>.md`-ként a mappába (a gépi memória formájában). Az átemelt jegyzet kimarad:
    az a gépi memóriában már megvan (a tudásbázisban kétszer szerepelne). → az írt fájlnevek."""
    t = t or tar()
    p = Path(mappa)
    p.mkdir(parents=True, exist_ok=True)
    irt = []
    for j in t.lista(gazda):
        if j.get("forras") == "atemelt":
            continue
        fajl = f"{j['nev']}.md"
        (p / fajl).write_text(md(j), encoding="utf-8")
        irt.append(fajl)
    return irt


# ══ 5. KEZDŐTARTALOM A MEMORY.md-BŐL (determinisztikus; élesben cli-Claus indítja, a Kommandant rábólintására) ═══

#: a „ki a Kommandant” sorok kerete a USER-tár plafonján belül (a többi az alapelveké) — lásd a DÖNTÉS KELL pontot
KI_KERET = 400
KI_LEIRAS_MAX = 70
_LINK_MD = re.compile(r"\[([^\]]+)\]\(([^)\s]+\.md)\)")


def memory_md_szakaszok(szoveg: str) -> dict:
    """A `MEMORY.md` két szakasza: „Ki kicsoda” és „⛔ ALAPELVEK” → {"ki": [...], "elvek": [...]}, linkenként
    {cim, fajl, leiras, elso} (a leírás a link utáni szöveg a következő linkig vagy „·”-ig; `elso`: a sor alanya — az
    index egy sora egy jegyzet, a sor többi linkje a kapcsolódó jegyzetek)."""
    ki: dict[str, list] = {"ki": [], "elvek": []}
    akt = None
    for sor in str(szoveg or "").splitlines():
        if sor.startswith("# "):
            fej = sor[2:].strip()
            akt = "ki" if fej.lower().startswith("ki kicsoda") else ("elvek" if "ALAPELVEK" in fej else None)
            continue
        if akt is None or not sor.lstrip().startswith("- "):
            continue
        talalatok = list(_LINK_MD.finditer(sor))
        for i, m in enumerate(talalatok):
            vege = talalatok[i + 1].start() if i + 1 < len(talalatok) else len(sor)
            leiras = sor[m.end():vege].strip().strip("·").strip()
            ki[akt].append({"cim": m.group(1).strip(), "fajl": m.group(2).strip(), "leiras": " ".join(leiras.split()),
                            "elso": i == 0})
    return ki


def _rovid(s: str, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1].rstrip(" ,;:—-") + "…"


def atemel_terv(memory_md: str, olvaso, *, limit: int | None = None, ki_keret: int = KI_KERET) -> dict:
    """A kezdőtartalom TERVE (semmit nem ír). `olvaso(fajlnev) → szöveg | None` a jegyzetfájlt adja.

    * jegyzetek: MINDEN link jegyzete a két szakaszból (az átemelt jegyzet a Bridge-ben is kereshető, ha a gép áll);
    * a mindig-promptban (USER) sorok: a „Ki kicsoda” sorainak alanya, ha user- vagy feedback-típusú jegyzet („<cím>:
      <rövid leírás>”, a `ki_keret`-ig; a sor többi linkje kapcsolódó jegyzet, pl. Réka a Kommandant sorában), aztán az alapelvek címe sorrendben (a „FŐ ALAPELV” elöl), a Hermes-plafonig; ami nem fér be, a
      `kimaradt`-ba (jegyzetként megvan). A sorrend az index sorrendje."""
    from atvett.hermes_agent.tools.memory_tool_store import ENTRY_DELIMITER
    from memoria_mag import USER_CHAR_LIMIT
    limit = USER_CHAR_LIMIT if limit is None else int(limit)
    sz = memory_md_szakaszok(memory_md)
    jegyzetek, hianyzik, latott = [], [], set()
    jeloltek = []        # (szakasz, cím, bejegyzés, fájl)
    for szakasz in ("ki", "elvek"):
        for x in sz[szakasz]:
            if x["fajl"] in latott:
                continue
            latott.add(x["fajl"])
            szoveg = olvaso(x["fajl"])
            if szoveg is None:
                hianyzik.append(x["fajl"])
                continue
            j = {**md_bol(szoveg, x["fajl"]), "cim": x["cim"], "forras": "atemelt"}
            leiras = j["leiras"] if len(j["leiras"]) >= 8 else f"{x['cim']}: {j['leiras'] or x['leiras']}".strip(": ")
            j["leiras"] = _rovid(leiras, LEIRAS_MAX)
            jegyzetek.append(j)
            if szakasz == "ki" and x["elso"] and j["tipus"] in ("user", "feedback"):
                jeloltek.append(("ki", x["cim"], f"{x['cim']}: {_rovid(x['leiras'], KI_LEIRAS_MAX)}"
                                 if x["leiras"] else x["cim"], x["fajl"]))
            elif szakasz == "elvek":
                jeloltek.append(("elvek", x["cim"], x["cim"], x["fajl"]))
    valasztott, kimaradt = set(), []

    def _hossz(idx):
        return len(ENTRY_DELIMITER.join(jeloltek[i][2] for i in sorted(idx)))
    ki_hossz = 0
    for i, (szak, _, bej, _f) in enumerate(jeloltek):       # 1. a Kommandant maga, a saját keretéig
        if szak == "ki" and ki_hossz + len(bej) + 3 <= ki_keret and _hossz(valasztott | {i}) <= limit:
            valasztott.add(i)
            ki_hossz += len(bej) + 3
    for i, (szak, _, _b, _f) in enumerate(jeloltek):        # 2. az alapelvek, sorrendben, a plafonig
        if szak == "elvek" and _hossz(valasztott | {i}) <= limit:
            valasztott.add(i)
    for i, (szak, _, _b, _f) in enumerate(jeloltek):        # 3. ha maradt hely, a többi Ki-sor
        if szak == "ki" and i not in valasztott and _hossz(valasztott | {i}) <= limit:
            valasztott.add(i)
    for i, (szak, cim, _b, fajl) in enumerate(jeloltek):
        if i not in valasztott:
            kimaradt.append({"szakasz": szak, "cim": cim, "fajl": fajl})
    bejegyzesek = [jeloltek[i][2] for i in sorted(valasztott)]
    return {"jegyzetek": jegyzetek, "user_bejegyzesek": bejegyzesek, "kimaradt": kimaradt, "hianyzik": hianyzik,
            "karakter": len(ENTRY_DELIMITER.join(bejegyzesek)), "limit": limit,
            "osszes_jelolt": len(jeloltek), "alapelv_jelolt": sum(1 for x in jeloltek if x[0] == "elvek")}


def atemel(memory_md_ut, *, mappa=None, eles: bool = False, gazda: str = KOMMANDANT, jt=None, mt=None,
           limit: int | None = None) -> dict:
    """A kezdőtartalom átemelése. `eles=False` (alap): csak a terv. `eles=True`: a jegyzetek a jegyzettárba
    (`forras="atemelt"`, zárolva az ügynökök elől), a sorok a USER-tárba (a meglévő bejegyzések megmaradnak, az új
    sorok mögéjük, a plafonig; ami nem fér, a `kimaradt`-ba — csonkolás nincs). Élesben cli-Claus indítja."""
    ut = Path(memory_md_ut)
    mappa = Path(mappa) if mappa else ut.parent

    def _olvaso(fajl):
        p = (mappa / fajl).resolve()
        if mappa.resolve() not in p.parents or not p.is_file():
            return None
        return p.read_text(encoding="utf-8")
    terv = atemel_terv(ut.read_text(encoding="utf-8"), _olvaso, limit=limit)
    terv["eles"] = bool(eles)
    if not eles:
        return terv
    jt = jt or tar()
    irt, hibas = [], []
    for j in terv["jegyzetek"]:
        try:
            # a régi gépi jegyzetben a Why / How to apply néha más alakú: az átemelés a Kommandant szövegét nem írja át
            adat = {**j, **ervenyes(j, szigoru=False)}
            adat["nev"], adat["cim"], adat["eredeti"] = j["nev"], j["cim"], j["eredeti"]
            ir(gazda, adat, ki="atemelo", forras="atemelt", munkamenet=j.get("munkamenet") or "", t=jt,
               ervenyesitve=True)
            irt.append(j["nev"])
        except JegyzetHiba as e:
            hibas.append({"fajl": j["eredeti"], "hiba": str(e)[:200]})
    import memoria_mag
    from atvett.hermes_agent.tools.memory_tool_store import ENTRY_DELIMITER
    from memoria_mag import USER_CHAR_LIMIT
    plafon = USER_CHAR_LIMIT if limit is None else int(limit)
    kimaradt_tarbol = []

    def _fv(regi, zarolt):
        uj = list(regi)
        for b in terv["user_bejegyzesek"]:
            if b in uj:
                continue
            if len(ENTRY_DELIMITER.join(uj + [b])) > plafon:
                kimaradt_tarbol.append(b)
                continue
            uj.append(b)
        return uj, zarolt
    (mt or memoria_mag.tar()).modosit("user", gazda, _fv, ki="atemelo", forras="atemelt",
                                      muvelet={"action": "atemeles", "target": "user"})
    memoria_mag.pillanatkep_elavul(hatokor="user", gazda=gazda)
    terv.update(irt_jegyzetek=irt, hibas=hibas, kimaradt_tarbol=kimaradt_tarbol)
    return terv


def _cli(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "export":
        print("\n".join(export(argv[1])))
        return 0
    if len(argv) >= 2 and argv[0] == "atemel":
        r = atemel(argv[1], eles="--eles" in argv)
        r["jegyzetek"] = [j["nev"] for j in r["jegyzetek"]]
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print("használat: python -m memoria_jegyzet export <mappa> | atemel <MEMORY.md> [--eles]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    logging.basicConfig(level=os.environ.get("LOGLEVEL", "WARNING"))
    sys.exit(_cli(sys.argv[1:]))
