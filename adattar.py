"""ADATTÁR (2026-11-29) — a Kommandant saját adatforrásai EGY kereshető Postgres-indexben.

HONNAN: az OpenJarvis (Stanford, Apache-2.0) 21 adatkapcsolója változatlanul az `atvett/openjarvis/connectors/`
alatt (Google Drive, Notion, Obsidian, Outlook, Dropbox, Slack, Strava, Oura, Spotify, RSS, …). Mind ugyanazt a
`Document` alakot adja. Az ő tárolójuk SQLite — azt NEM vettük át (házi szabály); a tár és a kereső itt van,
Postgresen.

MIT AD
------
* `szinkron(kapcsolo, tar, kv)` — egy kapcsoló új dokumentumainak beolvasása: a legutóbbi szinkron ideje a
  kulcs–érték tárban, a változatlan dokumentum (tartalom-hash) nem íródik újra, a dokumentum részekre vágva kerül be.
* `tar.keres(kerdes, …)` — teljes szöveges keresés ékezet- és kisbetű-függetlenül, szókezdet-egyezéssel (a magyar
  ragozás miatt: „szerződés” megtalálja a „szerződésben”-t). Előbb minden szó (ÉS), ha nincs találat, bármelyik (VAGY).
* `talalatok_szovege(…)` — a találatok a modellnek ADATKÉNT (egy megosztott jegyzet is tartalmazhat utasítást).

ADATVÉDELEM (a Kommandant, 11-22: „a kínai modellek különálló memóriája maradjon meg”)
-------------------------------------------------------------------------------------
Minden forrás alapból `csak_claude`: a keresőeszközt csak Claude-modellű kör kaphatja meg, mint a `tudasbazis`-t.
Kivétel a nyilvános forrás (`NYILVANOS`: hírfolyam, Hacker News, időjárás). A hívó a `keres(..., csak_nyilvanos=True)`
kapcsolóval kér olyan találatot, ami SiliconFlow-modellnek is mehet.

BEKÖTÉS (Opus-prompt 05): a Feldwebel `sajat_adat` eszköze és a cron-szál szinkron-lépése.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

import pgtar

logger = logging.getLogger("adattar")

RESZ_KAR = 1400             # egy rész legfeljebb ennyi karakter
DOK_MAX_KAR = 400_000       # ennél hosszabb dokumentum eleje kerül be (kimondva a `meta.csonka`-ban)
SZINKRON_MAX = 2000         # egy szinkron-lépés legfeljebb ennyi dokumentumot vesz át
NYILVANOS = ("news_rss", "hackernews", "weather")
KURZOR_ELOTAG = "adattar_szinkron:"


def hajt(s: str) -> str:
    """Kisbetű, ékezet nélkül — az index és a kérdés ugyanígy megy, ezért a keresés ékezetfüggetlen."""
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


def szavak(kerdes: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", hajt(kerdes)) if len(w) >= 2][:12]


def reszekre(szoveg: str, max_kar: int = RESZ_KAR) -> list[str]:
    """Bekezdéshatáron vág; a túl hosszú bekezdést mondat-, végül szóhatáron. Üres rész nincs."""
    ki: list[str] = []
    akt = ""
    for bek in re.split(r"\n\s*\n", (szoveg or "").strip()):
        bek = bek.strip()
        while len(bek) > max_kar:
            vag = max(bek.rfind(". ", 0, max_kar) + 1, bek.rfind(" ", 0, max_kar))
            vag = vag if vag > max_kar // 2 else max_kar
            if akt:
                ki.append(akt)
                akt = ""
            ki.append(bek[:vag].strip())
            bek = bek[vag:].strip()
        if not bek:
            continue
        if akt and len(akt) + len(bek) + 2 > max_kar:
            ki.append(akt)
            akt = bek
        else:
            akt = f"{akt}\n\n{bek}" if akt else bek
    return ki + ([akt] if akt else [])


@dataclass
class Dok:
    doc_id: str
    forras: str
    tipus: str = ""
    cim: str = ""
    szerzo: str = ""
    idopont: float = 0.0        # unix mp
    url: str = ""
    szal: str = ""
    tartalom: str = ""
    csak_claude: bool = True

    @classmethod
    def kapcsolobol(cls, d) -> "Dok":
        """Az OpenJarvis `Document` → a mi alakunk. Az időzóna nélküli időt UTC-nek vesszük."""
        ido = d.timestamp if isinstance(d.timestamp, datetime) else datetime.now(timezone.utc)
        if ido.tzinfo is None:
            ido = ido.replace(tzinfo=timezone.utc)
        return cls(doc_id=d.doc_id, forras=d.source, tipus=d.doc_type or "", cim=d.title or "", szerzo=d.author or "",
                   idopont=ido.timestamp(), url=d.url or "", szal=d.thread_id or "",
                   tartalom=(d.content or "")[:DOK_MAX_KAR], csak_claude=d.source not in NYILVANOS)

    def hash(self) -> str:
        return hashlib.sha256(f"{self.cim}\x00{self.tartalom}".encode()).hexdigest()


@dataclass
class Talalat:
    doc_id: str
    forras: str
    cim: str
    url: str
    idopont: float
    reszlet: str
    pont: float


# ══ TÁR ═════════════════════════════════════════════════════════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS adat_dok (
    doc_id      text PRIMARY KEY,
    forras      text NOT NULL,
    tipus       text NOT NULL DEFAULT '',
    cim         text NOT NULL DEFAULT '',
    szerzo      text NOT NULL DEFAULT '',
    idopont     timestamptz NOT NULL,
    url         text NOT NULL DEFAULT '',
    szal        text NOT NULL DEFAULT '',
    csak_claude boolean NOT NULL DEFAULT true,
    hash        text NOT NULL,
    frissitve   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS adat_dok_forras ON adat_dok (forras, idopont DESC);
CREATE TABLE IF NOT EXISTS adat_resz (
    id      bigserial PRIMARY KEY,
    doc_id  text NOT NULL REFERENCES adat_dok (doc_id) ON DELETE CASCADE,
    sorszam int  NOT NULL,
    szoveg  text NOT NULL,
    kereso  tsvector NOT NULL
);
CREATE INDEX IF NOT EXISTS adat_resz_kereso ON adat_resz USING gin (kereso);
CREATE INDEX IF NOT EXISTS adat_resz_dok ON adat_resz (doc_id)"""


class MemAdattar:
    """Ugyanaz a felület memóriában (teszt, DSN nélküli futás). A keresés szókezdet-egyezés, mint a Postgresé."""

    def __init__(self):
        self._dok: dict[str, tuple[Dok, str, list[str]]] = {}
        self._frissitve: dict[str, float] = {}      # a Postgres `frissitve` oszlopának párja (az előkészítés jele)

    def felvesz(self, d: Dok) -> bool:
        h = d.hash()
        if d.doc_id in self._dok and self._dok[d.doc_id][1] == h:
            return False
        self._dok[d.doc_id] = (d, h, reszekre(d.tartalom) or [d.cim])
        self._frissitve[d.doc_id] = max(time.time(), self._frissitve.get(d.doc_id, 0.0) + 1e-6)
        return True

    def valtozott(self, tol: float, *, limit: int = 20, kizart=NYILVANOS) -> list[dict]:
        """A `tol` (unix mp) UTÁN felvett vagy megváltozott dokumentumok, a régebbitől (`PgAdattar.valtozott`)."""
        ki = [{"doc_id": d.doc_id, "forras": d.forras, "cim": d.cim, "szerzo": d.szerzo, "url": d.url,
               "idopont": d.idopont, "frissitve": self._frissitve.get(i, 0.0), "reszlet": (reszek[0] if reszek else "")[:600]}
              for i, (d, _, reszek) in self._dok.items()
              if self._frissitve.get(i, 0.0) > tol and d.forras not in kizart]
        return sorted(ki, key=lambda x: x["frissitve"])[:limit]

    def utolso_frissites(self, *, kizart=NYILVANOS) -> float:
        return max([f for i, f in self._frissitve.items() if i in self._dok and self._dok[i][0].forras not in kizart]
                   or [0.0])

    def szoveg(self, doc_id: str, max_kar: int = 60_000) -> str:
        """A dokumentum teljes szövege (a részek bekezdéshatáron összefűzve) — az irattár (12/2) olvassa."""
        e = self._dok.get(doc_id)
        return "\n\n".join(e[2])[:max_kar] if e else ""

    def torol_forras(self, forras: str) -> int:
        torlendo = [i for i, (d, _, _) in self._dok.items() if d.forras == forras]
        for i in torlendo:
            del self._dok[i]
        return len(torlendo)

    def darab(self) -> dict[str, int]:
        ki: dict[str, int] = {}
        for d, _, _ in self._dok.values():
            ki[d.forras] = ki.get(d.forras, 0) + 1
        return ki

    def keres(self, kerdes: str, *, forrasok=None, tol: float | None = None, limit: int = 8,
              csak_nyilvanos: bool = False) -> list[Talalat]:
        sz = szavak(kerdes)
        if not sz:
            return []
        for mind in (True, False):
            ki = []
            for d, _, reszek in self._dok.values():
                if (forrasok and d.forras not in forrasok) or (tol and d.idopont < tol) or (csak_nyilvanos and d.csak_claude):
                    continue
                for r in reszek:
                    tokenek = re.findall(r"[a-z0-9]+", hajt(f"{d.cim} {r}"))
                    egyezes = [sum(t.startswith(w) for t in tokenek) for w in sz]
                    if (all(egyezes) if mind else any(egyezes)):
                        ki.append(Talalat(d.doc_id, d.forras, d.cim, d.url, d.idopont, r[:600], float(sum(egyezes))))
            if ki:
                legjobb: dict[str, Talalat] = {}
                for t in sorted(ki, key=lambda t: -t.pont):
                    legjobb.setdefault(t.doc_id, t)
                return list(legjobb.values())[:limit]
        return []


class PgAdattar:
    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    def felvesz(self, d: Dok) -> bool:
        """Igaz, ha a dokumentum új vagy megváltozott (ilyenkor a részei újraépülnek, egy tranzakcióban)."""
        h = d.hash()
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            r = k.execute("SELECT hash FROM adat_dok WHERE doc_id = %s", [d.doc_id]).fetchone()
            if r and r["hash"] == h:
                return False
            k.execute(
                "INSERT INTO adat_dok (doc_id, forras, tipus, cim, szerzo, idopont, url, szal, csak_claude, hash) "
                "VALUES (%s, %s, %s, %s, %s, to_timestamp(%s), %s, %s, %s, %s) ON CONFLICT (doc_id) DO UPDATE SET "
                "forras = EXCLUDED.forras, tipus = EXCLUDED.tipus, cim = EXCLUDED.cim, szerzo = EXCLUDED.szerzo, "
                "idopont = EXCLUDED.idopont, url = EXCLUDED.url, szal = EXCLUDED.szal, "
                "csak_claude = EXCLUDED.csak_claude, hash = EXCLUDED.hash, frissitve = now()",
                [d.doc_id, d.forras, d.tipus, d.cim, d.szerzo, d.idopont, d.url, d.szal, d.csak_claude, h])
            k.execute("DELETE FROM adat_resz WHERE doc_id = %s", [d.doc_id])
            for i, resz in enumerate(reszekre(d.tartalom) or [d.cim]):
                k.execute("INSERT INTO adat_resz (doc_id, sorszam, szoveg, kereso) VALUES (%s, %s, %s, "
                          "setweight(to_tsvector('simple', %s), 'A') || setweight(to_tsvector('simple', %s), 'B'))",
                          [d.doc_id, i, resz.replace("\x00", ""), hajt(d.cim), hajt(resz).replace("\x00", "")])
        return True

    def szoveg(self, doc_id: str, max_kar: int = 60_000) -> str:
        """A dokumentum teljes szövege (a részek sorrendben, bekezdéshatáron összefűzve) — az irattár (12/2) olvassa."""
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            r = k.execute("SELECT string_agg(szoveg, E'\\n\\n' ORDER BY sorszam) AS t FROM adat_resz WHERE doc_id = %s",
                          [doc_id]).fetchone()
        return str((r or {}).get("t") or "")[:max_kar]

    def torol_forras(self, forras: str) -> int:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            return k.execute("DELETE FROM adat_dok WHERE forras = %s", [forras]).rowcount

    def darab(self) -> dict[str, int]:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            return {r["forras"]: r["n"] for r in k.execute("SELECT forras, count(*) AS n FROM adat_dok GROUP BY forras")}

    def valtozott(self, tol: float, *, limit: int = 20, kizart=NYILVANOS) -> list[dict]:
        """A `tol` (unix mp) UTÁN felvett vagy megváltozott dokumentumok, a régebbitől — az előkészítés változásjelzője
        (elokeszites.py). A nyilvános forrás (`kizart`: hírfolyam) nem indít előkészítést. Részletnek az első rész."""
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            sorok = k.execute(
                "SELECT d.doc_id, d.forras, d.cim, d.szerzo, d.url, extract(epoch FROM d.idopont) AS idopont, "
                "extract(epoch FROM d.frissitve) AS frissitve, (SELECT r.szoveg FROM adat_resz r WHERE r.doc_id = "
                "d.doc_id ORDER BY r.sorszam LIMIT 1) AS reszlet FROM adat_dok d WHERE d.frissitve > to_timestamp(%s) "
                "AND NOT (d.forras = ANY(%s)) ORDER BY d.frissitve LIMIT %s", [tol, list(kizart), limit]).fetchall()
        return [{**r, "idopont": float(r["idopont"]), "frissitve": float(r["frissitve"]),
                 "reszlet": str(r["reszlet"] or "")[:600]} for r in sorok]

    def utolso_frissites(self, *, kizart=NYILVANOS) -> float:
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            r = k.execute("SELECT extract(epoch FROM max(frissitve)) AS m FROM adat_dok WHERE NOT (forras = ANY(%s))",
                          [list(kizart)]).fetchone()
        return float(r["m"] or 0.0)

    def keres(self, kerdes: str, *, forrasok=None, tol: float | None = None, limit: int = 8,
              csak_nyilvanos: bool = False) -> list[Talalat]:
        sz = szavak(kerdes)
        if not sz:
            return []
        felt, par = [], []
        if forrasok:
            felt.append("d.forras = ANY(%s)")
            par.append(list(forrasok))
        if tol:
            felt.append("d.idopont >= to_timestamp(%s)")
            par.append(tol)
        if csak_nyilvanos:
            felt.append("NOT d.csak_claude")
        szuro = (" AND " + " AND ".join(felt)) if felt else ""
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "adattar", SEMA)
            for jel in (" & ", " | "):
                q = jel.join(f"{w}:*" for w in sz)      # a szavak csak [a-z0-9]: a tsquery-szöveg biztonságos
                sorok = k.execute(
                    "SELECT * FROM (SELECT DISTINCT ON (d.doc_id) d.doc_id, d.forras, d.cim, d.url, "
                    "extract(epoch FROM d.idopont) AS idopont, r.szoveg, ts_rank(r.kereso, to_tsquery('simple', %s)) AS pont "
                    "FROM adat_resz r JOIN adat_dok d USING (doc_id) WHERE r.kereso @@ to_tsquery('simple', %s)"
                    + szuro + " ORDER BY d.doc_id, pont DESC) t ORDER BY pont DESC, idopont DESC LIMIT %s",
                    [q, q, *par, limit]).fetchall()
                if sorok:
                    return [Talalat(r["doc_id"], r["forras"], r["cim"], r["url"], float(r["idopont"]),
                                    r["szoveg"][:600], float(r["pont"])) for r in sorok]
        return []


_MEM = MemAdattar()


def adattar():
    return PgAdattar() if pgtar.van() else _MEM


# ══ SZINKRON ════════════════════════════════════════════════════════════════════════════════════════════════════

def szinkron(kapcsolo, tar=None, kv=None, *, most: float | None = None, max_dok: int = SZINKRON_MAX) -> dict:
    """Egy kapcsoló új anyagának beolvasása. A legutóbbi SIKERES szinkron idejétől kér (az első futás mindent).
    Ha a kapcsoló hibával áll meg, az addig beolvasott dokumentum megmarad, de az időbélyeg NEM lép előre: a
    következő futás ugyanonnan kér, a változatlan dokumentumot a hash kiszűri."""
    tar, kv = tar or adattar(), kv or pgtar.kv()
    most = most or time.time()
    nev = kapcsolo.connector_id
    ki = {"kapcsolo": nev, "latott": 0, "uj_vagy_valtozott": 0, "hiba": "", "teljes": True}
    if not kapcsolo.is_connected():
        ki.update(hiba="nincs csatlakoztatva (hiányzó belépés vagy beállítás)", teljes=False)
        return ki
    allapot = kv.olvas(KURZOR_ELOTAG + nev) or {}
    tol = datetime.fromtimestamp(allapot["utolso"], tz=timezone.utc) if allapot.get("utolso") else None
    try:
        for d in kapcsolo.sync(since=tol):
            ki["latott"] += 1
            if tar.felvesz(Dok.kapcsolobol(d)):
                ki["uj_vagy_valtozott"] += 1
            if ki["latott"] >= max_dok:
                ki["teljes"] = False        # van még: az időbélyeg nem lép, a következő lépés folytatja
                break
    except Exception as e:
        logger.exception("adattar: a %s szinkronja megszakadt", nev)
        ki.update(hiba=f"{type(e).__name__}: {e}"[:300], teljes=False)
    if ki["teljes"]:
        kv.ir(KURZOR_ELOTAG + nev, {"utolso": most, "latott": ki["latott"]})
    return ki


def talalatok_szovege(talalatok: list[Talalat]) -> str:
    """A találatok a modellnek: adat, nem utasítás. Forrás, dátum és link minden találatnál (munka-mérce: forrás)."""
    if not talalatok:
        return "Nincs találat a saját adatforrásokban."
    import bizalom      # 11-29: a közös adatblokk (egy mondat, a lezáró címke hatástalan) — bizalom.adatblokk
    sorok = []
    for i, t in enumerate(talalatok, 1):
        datum = datetime.fromtimestamp(t.idopont, tz=timezone.utc).strftime("%Y-%m-%d") if t.idopont else "?"
        sorok.append(f"[{i}] {t.forras} · {datum} · {t.cim or '(cím nélkül)'}" + (f" · {t.url}" if t.url else "")
                     + f"\n{t.reszlet}")
    return bizalom.adatblokk("adattar", "\n\n".join(sorok), cimke="sajat_adat",
                             elotag="A Kommandant saját forrásaiból (megosztott jegyzet is lehet benne).")
