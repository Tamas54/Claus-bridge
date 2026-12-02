# Forrás: hermes-agent tools/session_search_tool.py @ 90f5ed2 (MIT) — a SQLite/FTS5 session-DB helyett Postgres teljes szöveges index (magyar + angol + ékezet nélküli szókezdet) a Bridge `messages`-táblája fölött; a profilok és a tömörítési leszármazás helyett szál + nap a „beszélgetés”.
"""BESZÉLGETÉS-KERESŐ (2026-12-02, Hermes-átvétel 1. hullám) — a régi beszélgetések teljes szöveges keresése.

MIÉRT
-----
A Feldwebel a beszélgetésből csak az utolsó 8 üzenetet látja, az `emlekezet.py` összefoglalója a kiesett rész lényegét
tartja — a RÉGI beszélgetés szó szerint elérhetetlen volt („mit mondtam a múlt héten a felmondásról?”). A Hermes
`session_search` eszköze (`tools/session_search_tool.py`) erre való: a régi beszélgetésekben keres, LLM nélkül, és a
valódi üzeneteket adja vissza, öt alakban.

HOL ÉLNEK MA A BESZÉLGETÉSEK (12-02, mérve a kódban)
---------------------------------------------------
  * `messages` (a régi Bridge-adatbázis, a közös `get_db` rétegen át): MINDEN — a Kommandant üzenetei (Telegram és
    kabin, `sender='kommandant'`), a Feldwebel / Leutnant / ügynökök válaszai, a Claude-példányok postája, az
    ügynökök futásnaplója. Nem vágjuk: ez a teljes beszélgetés-napló. EZT indexeljük.
  * `telegram_history`: a Feldwebel ablaka — csak az utolsó 30 sor + a Bridge 60 saját sora marad (`trim_history`);
    a tartalma a `messages`-ben is megvan. Nem indexeljük.
  * `nyom.py` (Postgres): körönként a kérdés első 600 karaktere + modell, eszközök, költség — a válasz nincs benne.
    Nem indexeljük (a kérdés a `messages`-ben teljesen megvan).

HOGYAN
------
  * INDEX, NEM MÁSOLAT: a Postgres-tábla (`beszelgetes_index`, `pgtar.sema`) csak a keresővektort (tsvector, GIN) és a
    mutatót tartja (az üzenet azonosítója, a szál, a küldő, a címzett, az idő); a szöveget a találat megjelenítésekor a
    forrásból olvassuk. A vektor három részből áll: `hungarian` (szótő: „szerződésben” → „szerződés”), `english`, és
    ékezet nélküli `simple` (a kérdés szókezdete a magyar toldalék levágásával: „szerzodesrol” → „szerzodes:*”).
    Ugyanaz a felület memóriában (`MemIndex`) DSN nélkül és teszt alatt.
  * SZINKRON a keresés előtt, lustán: a kurzor (az utoljára átnézett azonosító) után jövő sorok, időkerettel
    (`SZINKRON_KERET_S`); ha az index lemarad, a válasz kimondja („index_rebuild”, a Hermes mintája).
  * „BESZÉLGETÉS” = szál + nap (Budapest): a szál a résztvevőpár (a Kommandant és a Bridge oldala egy szál:
    `kommandant|bridge`; a posta: `cli-claus|kommandant`, `cli-claus|web-claus`; az ügynöknapló: `ugynok:12`).
    A `session_id` alakja: `kommandant|bridge@2026-12-02`.
  * KIMARAD az indexből: a levél-befogadó (`capture-daemon`: a Kommandant levelei — azokra a `gmail_search` való) és a
    futár (`futar`, `futar-valasz`: a gép fájljai). HÁTRA SOROLVA (Hermes: cron): az ügynöknapló és a rendszer szála.
  * HATÓKÖR: core hívó (a Kommandant oldala) mindent lát, ami indexelt; nem-core példány (pl. Réka) CSAK a saját
    soraira talál (küldő vagy címzett ő maga) — a `permissions.filter_messages` szabálya.
  * ÉLŐ ABLAK: a hívó mostani szálának utolsó `ABLAK` üzenete már a kontextusban van — a találatok közül kimarad, és a
    válasz kimondja (Hermes: „hidden_same_lineage”).
  * SZEMÉLYES ADAT: a találat a Kommandant beszélgetése → az eszköz csak Claude-modellnek fut, és a találat után a kör
    védett (`memoria_mag.tartalom`). A visszaadott szövegből a Bridge ismert kulcsai és a szokásos kulcs-alakok
    kimaszkolva (Hermes: `redact_derived_text`).

MIT AD
------
  `session_search(...)` — a Hermes öt alakja: DISCOVERY (`query`), SCROLL (`session_id` + `around_message_id`),
  SEARCH-IN-SESSION (`query` + `session_id`), READ (`session_id`), BROWSE (argumentum nélkül). JSON-szöveg.
  `ESZKOZ_DEF` + `eszkoz(args, kor=, modell=, get_db=)` — a Feldwebel eszköze. `szinkron(get_db)` — az index frissítése.
  `kereses` / `kereses_async` (12-02, tanulókör) — EGY bejárat, két forrás: előbb a TUDÁSBÁZIS (a futáron át, a
  Kommandant gépén — „a mi memóriarendszerünk az alap”), mellé a Bridge-index a legutóbbi éjszakai indexelés óta jött
  üzenetekre; ha a futár nem él, a Bridge-index a tartalék. A válasz kimondja, honnan jött (lásd a 7. szakaszt).
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Optional

logger = logging.getLogger("beszelgetes_kereso")

ESZKOZ = "session_search"
ABLAK = 8                       # a Feldwebel ennyit lát (feldwebel/responder.py: get_history(limit=8))
SZINKRON_KERET_S = 8.0          # egy keresés előtti szinkron időkerete
SZINKRON_ADAG = 1000            # egy szinkron-lépés ennyi forrássort néz át
INDEX_MAX_KAR = 100_000         # egy üzenetből ennyi karakter kerül a keresővektorba
#: a forrás sorai, amelyek NEM kerülnek az indexbe (Hermes: a rejtett források)
REJTETT_KULDO = ("capture-daemon", "futar", "futar-valasz")
#: hátra sorolt szálak (Hermes: a cron — a sok ismétlődő szó kiszorítaná a Kommandant saját beszélgetéseit)
HATRA_SOROLT = ("ugynok:", "feladat:", "system", "nachtschicht")
#: a Kommandant párbeszédének másik oldala külön szál marad: a Claude-példányok postája
KULON_SZAL = ("cli-claus", "web-claus")
SAJAT_SZAL = "kommandant|bridge"

# ── Hermes-számok ──
# Read-shape per-message content cap (#114344): a single archived message could come back verbatim.
_READ_MAX_CONTENT = 2000
# Scroll caps (#147548): user/assistant text keeps 8,000.
_SCROLL_TEXT_MAX = 8000
# FTS rows scanned before dedup-by-session — well above the distinct sessions a query returns, so interactive
# matches buried under demoted hits survive the demotion pass.
_DISCOVER_SCAN_LIMIT = 300
# exclude_session_ids: ids already inspected this task; capped so a runaway list can't fan out.
_EXCLUDE_SESSION_IDS_CAP = 20
# Relative time bounds: "7d" / "24h" / "2w" = now minus N hours/days/weeks.
_RELATIVE_BOUND_RE = re.compile(r"^(\d+)\s*(h|d|w)$", re.IGNORECASE)
_RELATIVE_UNIT_SECONDS = {"h": 3600, "d": 86400, "w": 604800}
_BOOKEND_MAX, _WINDOW_MAX = 1200, 4000
_SNIPPET_BEFORE, _SNIPPET_AFTER = 100, 200


def _ok(**payload) -> str:
    return json.dumps({"success": True, **payload}, ensure_ascii=False)


def tool_error(message: str, success: bool = False) -> str:
    return json.dumps({"success": success, "error": message}, ensure_ascii=False)


# ══ 1. SZÖVEG: ékezet, szókezdet, maszk ════════════════════════════════════════════════════════════════════════════

def hajt(s: str) -> str:
    """Kisbetű, ékezet nélkül (NFD + a kombináló jelek nélkül): az index `simple` része és a kérdés ugyanígy megy."""
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


#: a magyar toldalékok (ékezet nélkül), a hosszabb előbb — a levágás után a szókezdet a szóalakokat fedi
#: („szerzodesrol” → „szerzodes”, „lacinak” → „laci”, „levelet” → „level”); a tő legalább `TO_MIN` betű
_TOLDALEK = tuple(sorted((
    "aitokat", "eiteket", "jaitok", "jeitek", "ainak", "einek", "aikat", "eiket", "aiban", "eiben", "okban", "ekben",
    "okbol", "ekbol", "okkal", "ekkel", "oknak", "eknek", "okrol", "ekrol", "jaban", "jeben", "abol", "ebol",
    "akat", "eket", "okat", "oket", "nak", "nek", "ban", "ben", "bol", "rol", "tol", "hoz", "hez", "val", "vel",
    "nal", "nel", "ert", "kor", "ra", "re", "ba", "be", "on", "en", "ig", "ak", "ek", "ok", "at", "et", "ot", "t",
    "k"), key=len, reverse=True))
TO_MIN = 4
_STOP = frozenset({"a", "az", "egy", "es", "is", "hogy", "de", "meg", "ez", "the", "and", "or", "of", "to", "in"})


def tove(szo: str) -> str:
    """Egy szó ékezet nélküli szókezdete a magyar toldalék levágásával (determinisztikus, a `hungarian` szótövező
    mellé — teszt alatt és a memória-indexben ez az egyetlen)."""
    w = hajt(szo)
    for t in _TOLDALEK:
        if w.endswith(t) and len(w) - len(t) >= TO_MIN:
            return w[:-len(t)]
    return w


@dataclass(frozen=True)
class Szo:
    eredeti: str
    to: str


def szavak(kerdes: str) -> list[Szo]:
    """A kérdés szavai (legfeljebb 12): az eredeti alak (a szótövezőnek) és a szókezdet. Csak [a-z0-9] kerül a
    `simple` lekérdezésbe, így a tsquery-szöveg biztonságos."""
    ki: list[Szo] = []
    for m in re.finditer(r"[^\W_]+", str(kerdes or "").lower()):
        w = m.group(0)
        h = hajt(w)
        if len(h) < 2 or h in _STOP or not re.fullmatch(r"[a-z0-9]+", h):
            continue
        ki.append(Szo(w, tove(w)))
    return list(dict.fromkeys(ki))[:12]


_TITOK_NEV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|DSN|CREDENTIAL|COOKIE", re.I)
_TITOK_MINTA = re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}|\bsk-[A-Za-z0-9]{20,}|\bgh[pousr]_[A-Za-z0-9]{20,}|"
                          r"\bAKIA[0-9A-Z]{16}\b|\bxox[abp]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{30,}")


def _redakt(szoveg: str) -> str:
    """A Bridge ismert kulcsai (a környezet titkos változói) és a szokásos kulcs-alakok kimaszkolva."""
    s = str(szoveg or "")
    try:
        import szef
        titkok = [v for k, v in os.environ.items() if _TITOK_NEV.search(k) and isinstance(v, str) and len(v) >= 8]
        s = szef.maszkol(s, titkok)
    except Exception:  # noqa: BLE001 — a maszkolás a minta-alakra még fut
        pass
    return _TITOK_MINTA.sub("[TITOK]", s)


# ══ 2. SZÁL, NAP, BESZÉLGETÉS ════════════════════════════════════════════════════════════════════════════════════

def _kulon_peldany(nev: str) -> bool:
    """Bejegyzett, nem-core példány (pl. YoungeReka) — a vele folytatott beszélgetés SOHA nem kerül a Kommandant és a
    Bridge szálába (különben a találat ablaka a másik fél sorait is mutatná)."""
    try:
        import permissions
        return any(str(k).lower() == nev and not permissions.is_core_instance(k) for k in permissions.INSTANCE_PROFILES)
    except Exception:  # noqa: BLE001
        return False


def szal(kuldo: str, cimzett: str) -> str:
    """A résztvevőpár: a Kommandant és a Bridge oldala (`kommandant|bridge`), a posta párja, az ügynöknapló."""
    k, c = str(kuldo or "").strip().lower(), str(cimzett or "").strip().lower()
    if KOMMANDANT_NEV in (k, c):
        masik = c if k == KOMMANDANT_NEV else k
        if masik in KULON_SZAL or _kulon_peldany(masik):
            return "|".join(sorted((KOMMANDANT_NEV, masik)))
        return SAJAT_SZAL
    for x in (k, c):
        if x.startswith(("ugynok:", "feladat:")):
            return x
    return "|".join(sorted({k or "?", c or "?"}))


KOMMANDANT_NEV = "kommandant"


def _ido(ts) -> float:
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return 0.0
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).timestamp()


def _nap(epoch: float) -> str:
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(epoch, ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d")


def session_id(sz: str, nap: str) -> str:
    return f"{sz}@{nap}"


def session_bont(sid: str) -> tuple[str, str] | None:
    s = str(sid or "").strip()
    if "@" not in s:
        return None
    sz, _, nap = s.rpartition("@")
    return (sz, nap) if sz and re.fullmatch(r"\d{4}-\d{2}-\d{2}", nap) else None


def _hatra(sz: str) -> bool:
    return any(h in sz for h in HATRA_SOROLT)


def _format_timestamp(ts: float | None) -> str:
    """Unix timestamp -> readable date (Budapest)."""
    if not ts:
        return "unknown"
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(float(ts), ZoneInfo("Europe/Budapest")).strftime("%Y-%m-%d %H:%M")


def _parse_iso_bound(value: Optional[str]) -> Optional[int]:
    """Parse an ISO date/datetime OR a relative duration into a UTC unix timestamp.

    ISO: a date-only value (``YYYY-MM-DD``) is midnight UTC on that day (the ``before``
    predicate is exclusive, so ``before=2026-07-01`` keeps June and drops July 1 00:00).
    Relative: ``"7d"``, ``"24h"``, ``"2w"`` = now minus N hours/days/weeks, so ``after="7d"``
    is the last week and ``before="7d"`` is everything older than a week.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if rel := _RELATIVE_BOUND_RE.match(text):
        return int(time.time()) - int(rel.group(1)) * _RELATIVE_UNIT_SECONDS[rel.group(2).lower()]
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"invalid time bound: {value!r} (expected ISO date/datetime like "
                         "2026-07-01, or a relative duration like 7d, 24h, 2w)") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return int(parsed.timestamp())


def _normalize_exclude_session_ids(raw: Any) -> list[str]:
    """Deduped, stripped session ids from a str or list, capped at ``_EXCLUDE_SESSION_IDS_CAP``."""
    items = [raw] if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple)) else []
    out: list[str] = []
    for item in items:
        sid = item.strip() if isinstance(item, str) else ""
        if sid and sid not in out:
            out.append(sid)
        if len(out) >= _EXCLUDE_SESSION_IDS_CAP:
            break
    return out


def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
    return max(lo, min(value, hi))


# ══ 3. AZ INDEX (Postgres; memória DSN nélkül és teszt alatt) ═════════════════════════════════════════════════════

@dataclass
class Talalat:
    id: int
    szal: str
    nap: str
    ido: float
    kuldo: str
    pont: float = 0.0


SEMA = """
CREATE TABLE IF NOT EXISTS beszelgetes_index (
    forras_id bigint PRIMARY KEY,
    szal      text NOT NULL,
    kuldo     text NOT NULL,
    cimzett   text NOT NULL,
    ido       timestamptz NOT NULL,
    nap       date NOT NULL,
    kereso    tsvector NOT NULL
);
CREATE INDEX IF NOT EXISTS beszelgetes_index_kereso ON beszelgetes_index USING gin (kereso);
CREATE INDEX IF NOT EXISTS beszelgetes_index_szal ON beszelgetes_index (szal, forras_id);
CREATE INDEX IF NOT EXISTS beszelgetes_index_nap ON beszelgetes_index (szal, nap)"""
KURZOR_KULCS = "beszelgetes_kereso:kurzor"


class MemIndex:
    """Az index a folyamat memóriájában — a szókezdet-egyezés (a `simple` rész) ugyanaz, mint a Postgresé; a
    `hungarian`/`english` szótövező itt nincs (azt a probak/memoria_pg_proba.py méri az eldobható Postgresen)."""

    nev = "memória (újraindulásig)"

    def __init__(self):
        self._sor: dict[int, dict] = {}
        self._kurzor = 0
        self._zar = threading.Lock()

    def kurzor(self) -> int:
        return self._kurzor

    def felvesz(self, sorok: list[dict], kurzor: int) -> None:
        with self._zar:
            for s in sorok:
                self._sor.setdefault(int(s["id"]), {**s, "tokenek": re.findall(r"[a-z0-9]+", hajt(s["szoveg"]))})
            self._kurzor = max(self._kurzor, int(kurzor))

    def _szur(self, s: dict, *, resztvevo, szalak, tol, ig) -> bool:
        if resztvevo and resztvevo not in (s["kuldo"], s["cimzett"]):
            return False
        if szalak is not None and s["szal"] not in szalak:
            return False
        if tol is not None and s["ido"] < tol:
            return False
        return not (ig is not None and s["ido"] >= ig)

    def keres(self, sz: list[Szo], *, mind: bool, limit: int, sort: str | None, tol=None, ig=None,
              resztvevo: str = "", szalak: set | None = None) -> list[Talalat]:
        ki = []
        with self._zar:
            for s in self._sor.values():
                if not self._szur(s, resztvevo=resztvevo, szalak=szalak, tol=tol, ig=ig):
                    continue
                egyezes = [sum(t.startswith(w.to) for t in s["tokenek"]) for w in sz]
                if all(egyezes) if mind else any(egyezes):
                    ki.append(Talalat(int(s["id"]), s["szal"], s["nap"], s["ido"], s["kuldo"],
                                      float(sum(egyezes)) / (1 + len(s["tokenek"]) / 50)))
        if sort in ("newest", "oldest"):
            ki.sort(key=lambda t: (t.ido, t.id), reverse=sort == "newest")
        else:
            ki.sort(key=lambda t: (-t.pont, -t.id))
        return ki[:limit]

    def ablak(self, sz: str, horgony: int, w: int) -> tuple[list[int], int, int]:
        """A szál `horgony` körüli ±w azonosítója (a horgony is), és hány üzenet van előtte/utána az ablakon kívül."""
        with self._zar:
            idk = sorted(i for i, s in self._sor.items() if s["szal"] == sz)
        return _ablak_idk(idk, horgony, w)

    def nap_idk(self, sz: str, nap: str) -> list[int]:
        with self._zar:
            return sorted(i for i, s in self._sor.items() if s["szal"] == sz and s["nap"] == nap)

    def utolsok(self, sz: str, n: int) -> list[int]:
        with self._zar:
            return sorted(i for i, s in self._sor.items() if s["szal"] == sz)[-n:]

    def bongeszes(self, limit: int, *, resztvevo: str = "") -> list[dict]:
        csop: dict[tuple[str, str], dict] = {}
        with self._zar:
            for s in self._sor.values():
                if resztvevo and resztvevo not in (s["kuldo"], s["cimzett"]):
                    continue
                c = csop.setdefault((s["szal"], s["nap"]), {"szal": s["szal"], "nap": s["nap"], "db": 0,
                                                             "elso_id": s["id"], "utolso": 0.0})
                c["db"] += 1
                c["elso_id"] = min(c["elso_id"], s["id"])
                c["utolso"] = max(c["utolso"], s["ido"])
        return sorted(csop.values(), key=lambda c: -c["utolso"])[:limit]

    def egy(self, azon: int) -> Optional[dict]:
        with self._zar:
            s = self._sor.get(int(azon))
            return {k: s[k] for k in ("id", "szal", "nap", "ido", "kuldo", "cimzett")} if s else None


def _ablak_idk(idk: list[int], horgony: int, w: int) -> tuple[list[int], int, int]:
    if not idk:
        return [], 0, 0
    import bisect
    i = bisect.bisect_left(idk, horgony)
    eleje, vege = max(0, i - w), min(len(idk), i + w + 1)
    return idk[eleje:vege], eleje, len(idk) - vege


class PgIndex:
    nev = "Postgres"

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    def _k(self):
        import pgtar
        return pgtar.kapcsolat(self.dsn)

    def kurzor(self) -> int:
        import pgtar
        return int((pgtar.PgKv(self.dsn).olvas(KURZOR_KULCS, {}) or {}).get("id") or 0)

    def felvesz(self, sorok: list[dict], kurzor: int) -> None:
        import pgtar
        if sorok:
            with self._k() as k:
                pgtar.sema(k, "beszelgetes_index", SEMA)
                with k.cursor() as c:
                    c.executemany(
                        "INSERT INTO beszelgetes_index (forras_id, szal, kuldo, cimzett, ido, nap, kereso) VALUES "
                        "(%s, %s, %s, %s, to_timestamp(%s), %s, setweight(to_tsvector('hungarian', %s), 'A') || "
                        "setweight(to_tsvector('english', %s), 'B') || setweight(to_tsvector('simple', %s), 'C')) "
                        "ON CONFLICT (forras_id) DO NOTHING",
                        [[s["id"], s["szal"], s["kuldo"], s["cimzett"], s["ido"], s["nap"], s["szoveg"], s["szoveg"],
                          hajt(s["szoveg"])] for s in sorok])
        pgtar.PgKv(self.dsn).ir(KURZOR_KULCS, {"id": int(kurzor), "ido": time.time()})

    @staticmethod
    def _tsq(sz: list[Szo], mind: bool) -> tuple[str, list]:
        reszek, par = [], []
        for w in sz:
            reszek.append("(plainto_tsquery('hungarian', %s) || plainto_tsquery('english', %s) || "
                          "to_tsquery('simple', %s))")
            par += [w.eredeti, w.eredeti, f"{w.to}:*"]
        return "(" + (" && " if mind else " || ").join(reszek) + ")", par

    def keres(self, sz: list[Szo], *, mind: bool, limit: int, sort: str | None, tol=None, ig=None,
              resztvevo: str = "", szalak: set | None = None) -> list[Talalat]:
        import pgtar
        q, par = self._tsq(sz, mind)
        felt, fpar = [], []
        if resztvevo:
            felt.append("(i.kuldo = %s OR i.cimzett = %s)")
            fpar += [resztvevo, resztvevo]
        if szalak is not None:
            felt.append("i.szal = ANY(%s)")
            fpar.append(list(szalak))
        if tol is not None:
            felt.append("i.ido >= to_timestamp(%s)")
            fpar.append(tol)
        if ig is not None:
            felt.append("i.ido < to_timestamp(%s)")
            fpar.append(ig)
        rend = ("i.ido DESC, i.forras_id DESC" if sort == "newest" else "i.ido ASC, i.forras_id ASC"
                if sort == "oldest" else "pont DESC, i.forras_id DESC")
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            sorok = k.execute(
                f"WITH q AS (SELECT {q} AS q) SELECT i.forras_id, i.szal, i.nap::text AS nap, "
                "extract(epoch FROM i.ido) AS ido, i.kuldo, ts_rank(i.kereso, q.q) AS pont "
                "FROM beszelgetes_index i, q WHERE i.kereso @@ q.q"
                + "".join(f" AND {f}" for f in felt) + f" ORDER BY {rend} LIMIT %s", [*par, *fpar, limit]).fetchall()
        return [Talalat(int(r["forras_id"]), r["szal"], r["nap"], float(r["ido"]), r["kuldo"], float(r["pont"]))
                for r in sorok]

    def ablak(self, sz: str, horgony: int, w: int) -> tuple[list[int], int, int]:
        import pgtar
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            elotte = [r["forras_id"] for r in k.execute(
                "SELECT forras_id FROM beszelgetes_index WHERE szal = %s AND forras_id < %s ORDER BY forras_id DESC "
                "LIMIT %s", [sz, horgony, w]).fetchall()]
            utana = [r["forras_id"] for r in k.execute(
                "SELECT forras_id FROM beszelgetes_index WHERE szal = %s AND forras_id >= %s ORDER BY forras_id "
                "LIMIT %s", [sz, horgony, w + 1]).fetchall()]
            n = k.execute("SELECT count(*) FILTER (WHERE forras_id < %s) AS e, count(*) FILTER (WHERE forras_id >= %s)"
                          " AS u FROM beszelgetes_index WHERE szal = %s", [horgony, horgony, sz]).fetchone()
        idk = sorted(elotte) + list(utana)
        return idk, int(n["e"]) - len(elotte), int(n["u"]) - len(utana)

    def nap_idk(self, sz: str, nap: str) -> list[int]:
        import pgtar
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            return [r["forras_id"] for r in k.execute(
                "SELECT forras_id FROM beszelgetes_index WHERE szal = %s AND nap = %s::date ORDER BY forras_id",
                [sz, nap]).fetchall()]

    def utolsok(self, sz: str, n: int) -> list[int]:
        import pgtar
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            return sorted(r["forras_id"] for r in k.execute(
                "SELECT forras_id FROM beszelgetes_index WHERE szal = %s ORDER BY forras_id DESC LIMIT %s",
                [sz, n]).fetchall())

    def bongeszes(self, limit: int, *, resztvevo: str = "") -> list[dict]:
        import pgtar
        felt, par = ("WHERE kuldo = %s OR cimzett = %s", [resztvevo, resztvevo]) if resztvevo else ("", [])
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            return [{"szal": r["szal"], "nap": r["nap"], "db": int(r["db"]), "elso_id": int(r["elso_id"]),
                     "utolso": float(r["utolso"])} for r in k.execute(
                f"SELECT szal, nap::text AS nap, count(*) AS db, min(forras_id) AS elso_id, "
                f"extract(epoch FROM max(ido)) AS utolso FROM beszelgetes_index {felt} GROUP BY szal, nap "
                f"ORDER BY max(ido) DESC LIMIT %s", [*par, limit]).fetchall()]

    def egy(self, azon: int) -> Optional[dict]:
        import pgtar
        with self._k() as k:
            pgtar.sema(k, "beszelgetes_index", SEMA)
            r = k.execute("SELECT forras_id AS id, szal, nap::text AS nap, extract(epoch FROM ido) AS ido, kuldo, "
                          "cimzett FROM beszelgetes_index WHERE forras_id = %s", [int(azon)]).fetchone()
        return {**r, "ido": float(r["ido"])} if r else None


_MEM = MemIndex()
_INDEX: dict[str, Any] = {"index": None}
_PG: dict[str, PgIndex] = {}
_SZINKRON_ZAR = threading.Lock()


def index():
    if _INDEX["index"] is not None:
        return _INDEX["index"]
    import pgtar
    if not pgtar.van():
        return _MEM
    return _PG.setdefault(pgtar.dsn(), PgIndex())


def index_beallit(ix) -> None:
    """Teszt és próba: az index cseréje (None: vissza az alaphoz)."""
    _INDEX["index"] = ix


# ══ 4. A FORRÁS (a régi `messages` tábla a közös `get_db` rétegen át) ═════════════════════════════════════════════

def _get_db(get_db=None):
    if get_db is not None:
        return get_db
    from feldwebel import get_ctx
    return get_ctx().get_db


def forras_max(get_db) -> int:
    conn = get_db()
    try:
        r = conn.execute("SELECT MAX(id) AS m FROM messages").fetchone()
        return int((r["m"] if r is not None else 0) or 0)
    finally:
        conn.close()


def forras_szovegek(get_db, idk: list[int]) -> dict[int, dict]:
    if not idk:
        return {}
    conn = get_db()
    try:
        jel = ",".join("?" * len(idk))
        sorok = conn.execute(f"SELECT id, timestamp, sender, recipient, subject, message FROM messages "
                             f"WHERE id IN ({jel})", [int(i) for i in idk]).fetchall()
    finally:
        conn.close()
    return {int(r["id"]): dict(r) for r in sorok}


def szinkron(get_db=None, ix=None, *, keret_s: float = SZINKRON_KERET_S, adag: int = SZINKRON_ADAG) -> dict:
    """Az index a forrás után: a kurzor utáni sorok, időkerettel. → {"indexelt", "kurzor", "max", "kesz"}. Egyszerre
    egy fut (a többi a meglévő indexszel keres). A hibája nem állítja meg a keresést."""
    get_db, ix = _get_db(get_db), ix or index()
    if not _SZINKRON_ZAR.acquire(blocking=False):
        return {"indexelt": 0, "kurzor": ix.kurzor(), "max": None, "kesz": False, "folyik": True}
    try:
        kezd, uj = time.monotonic(), 0
        kurzor = ix.kurzor()
        while True:
            conn = get_db()
            try:
                sorok = [dict(r) for r in conn.execute(
                    "SELECT id, timestamp, sender, recipient, subject, message FROM messages WHERE id > ? "
                    "ORDER BY id LIMIT ?", (kurzor, adag)).fetchall()]
            finally:
                conn.close()
            if not sorok:
                break
            be = []
            for r in sorok:
                kuldo = str(r.get("sender") or "").strip().lower()
                cimzett = str(r.get("recipient") or "").strip().lower()
                if kuldo in REJTETT_KULDO or cimzett in REJTETT_KULDO:
                    continue
                ido = _ido(r.get("timestamp"))
                szoveg = (f"{r.get('subject') or ''}\n{r.get('message') or ''}")[:INDEX_MAX_KAR].replace("\x00", "")
                be.append({"id": int(r["id"]), "szal": szal(kuldo, cimzett), "kuldo": kuldo, "cimzett": cimzett,
                           "ido": ido, "nap": _nap(ido) if ido else "1970-01-01", "szoveg": szoveg})
            kurzor = int(sorok[-1]["id"])
            ix.felvesz(be, kurzor)
            uj += len(be)
            if time.monotonic() - kezd > keret_s:
                break
        m = forras_max(get_db)
        return {"indexelt": uj, "kurzor": kurzor, "max": m, "kesz": kurzor >= m}
    finally:
        _SZINKRON_ZAR.release()


# ══ 5. AZ ALAKOK (a Hermes session_search mintája) ══════════════════════════════════════════════════════════════

def _szerep(kuldo: str, hivo_ember: str) -> str:
    return "user" if kuldo == hivo_ember else "assistant"


def _shape(r: dict, *, horgony: Optional[int] = None, max_kar: Optional[int] = None, ember: str = KOMMANDANT_NEV,
           derived: bool = True) -> dict:
    """Egy tárolt sor karcsú alakja: azonosító, szerep, küldő, idő, szöveg (maszkolva, plafonnal)."""
    tartalom = str(r.get("message") or "")
    if derived:
        tartalom = _redakt(tartalom)
    kuldo = str(r.get("sender") or "").lower()
    e = {"id": int(r["id"]), "role": _szerep(kuldo, ember), "sender": kuldo, "timestamp": r.get("timestamp"),
         "content": tartalom}
    if r.get("subject") and not str(r["subject"]).startswith(("Re:", "Telegram:", "Web:")):
        e["subject"] = _redakt(str(r["subject"]))[:200]
    if horgony is not None and e["id"] == horgony:
        e["anchor"] = True
    if max_kar and len(tartalom) > max_kar:
        e.update(content=tartalom[:max_kar] + "…", content_truncated=True, original_content_chars=len(tartalom))
    return e


def _snippet(r: Optional[dict], sz: list[Szo]) -> str:
    """A találat környezete a MASZKOLT horgony-szövegből, a kérdés szavai `>>> <<<` közé téve (Hermes: _derived_snippet)."""
    if not r:
        return ""
    text = _redakt(str(r.get("message") or ""))
    folded = hajt(text)
    if len(folded) != len(text):          # egzotikus kis/nagybetű-váltás: a pozíció nem visszavihető
        return text[:_SNIPPET_AFTER] + ("..." if len(text) > _SNIPPET_AFTER else "")
    tok = [m for m in re.finditer(r"[a-z0-9]+", folded) if any(m.group(0).startswith(w.to) for w in sz)]
    pos = tok[0].start() if tok else -1
    start = max(0, pos - _SNIPPET_BEFORE) if pos >= 0 else 0
    end = min(len(text), max(pos, 0) + _SNIPPET_AFTER)
    window, darabok, utolso = text[start:end], [], 0
    for m in tok:
        if m.start() < start or m.end() > end:
            continue
        a, b = m.start() - start, m.end() - start
        darabok.append(window[utolso:a] + f">>>{window[a:b]}<<<")
        utolso = b
    window = "".join(darabok) + window[utolso:]
    return ("..." if start else "") + window + ("..." if end < len(text) else "")


def _ido_ablak(after, before) -> tuple[Optional[int], Optional[int]]:
    return _parse_iso_bound(after), _parse_iso_bound(before)


@dataclass
class _Ctx:
    ix: Any
    get_db: Any
    ember: str          # a hívó embere (a szerep-jelöléshez): kommandant / YoungeReka
    resztvevo: str      # nem-core hívónál: csak a saját sorai ("" = minden)
    sajat_szal: str     # a hívó mostani szála (az élő ablakhoz)
    elo_idk: set


def _keres_rel(c: _Ctx, sz: list[Szo], **kw) -> tuple[list[Talalat], bool]:
    """ÉS-keresés; ha nincs találat, egyszer VAGY (Hermes: any-term retry, `relaxed_from`)."""
    t = c.ix.keres(sz, mind=True, resztvevo=c.resztvevo, **kw)
    if t or len(sz) < 2:
        return t, False
    return c.ix.keres(sz, mind=False, resztvevo=c.resztvevo, **kw), True


def _bookend(c: _Ctx, idk: list[int], szovegek: dict) -> list[dict]:
    return [_shape(szovegek[i], max_kar=_BOOKEND_MAX, ember=c.ember) for i in idk if i in szovegek]


def _hydrate(c: _Ctx, t: Talalat, sz: list[Szo], full: bool) -> Optional[dict]:
    """Egy felfedezési találat: a horgony ±5 üzenetes ablaka (a legjobb találatnál, vagy `full`), a beszélgetés eleje és
    vége (3-3 üzenet), a snippet."""
    try:
        idk, elotte, utana = c.ix.ablak(t.szal, t.id, 5)
        nap_idk = c.ix.nap_idk(t.szal, t.nap) if full else []
    except Exception as e:  # noqa: BLE001
        logger.warning("beszélgetés-kereső: az ablak nem tölthető (%s): %s", t.id, e)
        return None
    if c.resztvevo:
        # nem-core hívó: az ablakban is csak a saját sorai (a szál szabálya mellett második zár)
        idk = [i for i in idk if c.resztvevo in ((c.ix.egy(i) or {}).get("kuldo"), (c.ix.egy(i) or {}).get("cimzett"))]
        nap_idk = [i for i in nap_idk if c.resztvevo in ((c.ix.egy(i) or {}).get("kuldo"),
                                                         (c.ix.egy(i) or {}).get("cimzett"))]
    kell = (set(idk) if full else {t.id}) | (set(nap_idk[:3] + nap_idk[-3:]) if full else set())
    szovegek = forras_szovegek(c.get_db, sorted(kell))
    if t.id not in szovegek:
        return None
    eleje = [i for i in nap_idk[:3] if i not in idk]
    vege = [i for i in nap_idk[-3:] if i not in idk and i not in eleje]
    return {"session_id": session_id(t.szal, t.nap), "when": _format_timestamp(t.ido), "source": t.szal,
            "matched_role": _szerep(t.kuldo, c.ember), "match_message_id": t.id,
            "snippet": _snippet(szovegek.get(t.id), sz),
            "bookend_start": _bookend(c, eleje, szovegek) if full else [],
            "messages": [_shape(szovegek[i], horgony=t.id, max_kar=_WINDOW_MAX, ember=c.ember)
                         for i in idk if i in szovegek and (full or i == t.id)],
            "bookend_end": _bookend(c, vege, szovegek) if full else [],
            "messages_before": elotte, "messages_after": utana, "detail": "full" if full else "compact"}


def _discover_payload(c: _Ctx, query: str, detail: str, results: list, allapot: dict, **extra) -> str:
    """Discovery response; notes index backfill progress so the agent can explain thin results instead of treating
    them as ground truth."""
    rebuild = {}
    if allapot and allapot.get("max") and not allapot.get("kesz"):
        pct = int(100 * min(1.0, (allapot.get("kurzor") or 0) / max(1, allapot["max"])))
        rebuild = {"index_rebuild": {"percent": pct, "note": (
            f"The search index is rebuilding in the background ({pct}% done, up to message id "
            f"{allapot.get('kurzor'):,} of {allapot['max']:,}). Results from older messages may be incomplete until "
            f"it finishes.")}}
    return _ok(mode="discover", query=query, detail=detail, results=results, count=len(results),
               index=getattr(c.ix, "nev", "?"), **extra, **rebuild)


def _discover(c: _Ctx, query: str, limit: int, sort: Optional[str], detail: str, tol, ig, kizart: list[str],
              allapot: dict) -> str:
    sz = szavak(query)
    if not sz:
        return tool_error("A keresőkérdésben nincs kereshető szó (legalább két betű, nem töltelékszó).")
    talalatok, laza = _keres_rel(c, sz, limit=_DISCOVER_SCAN_LIMIT, sort=sort, tol=tol, ig=ig)
    # Demote agent-log / system rows below the Kommandant's own conversation BEFORE dedup, so a high-volume log
    # corpus can't starve his sessions out of the top `limit`; stable sort keeps the rank order within each class.
    talalatok = sorted(talalatok, key=lambda t: _hatra(t.szal))
    kizart_set = set(kizart)
    latott: dict[str, Talalat] = {}
    rejtett, rejtett_sesszio = 0, set()
    for t in talalatok:
        if len(latott) >= limit:
            break
        sid = session_id(t.szal, t.nap)
        if sid in kizart_set:
            continue
        if t.id in c.elo_idk:
            # already in the caller's live window: skipped, but disclosed (Hermes #103184)
            rejtett += 1
            rejtett_sesszio.add(sid)
            continue
        latott.setdefault(sid, t)
    eredmeny = []
    for t in latott.values():
        e = _hydrate(c, t, sz, detail == "full" or not eredmeny)
        if e is not None:
            eredmeny.append(e)
    extra: dict[str, Any] = {"sessions_searched": len(latott)}
    if laza:
        extra.update(relaxed_from=query, message="No session matched every term; showing sessions that match any term.")
    if not eredmeny and not rejtett:
        extra["message"] = ("No matching conversations found. All terms must match (word starts, Hungarian "
                            "suffixes folded); try fewer or other words, or a time bound (after/before).")
    if rejtett:
        extra["hidden_live_context"] = {"count": rejtett, "sessions": sorted(rejtett_sesszio), "note": (
            f"{rejtett} matching message(s) are among the last {ABLAK} messages of this conversation — already in "
            f"your context, so they are not repeated here.")}
    extra["hint"] = ("To read more around a compact result, scroll: session_search(session_id=..., "
                     "around_message_id=match_message_id). To read a whole conversation day: session_id alone.")
    return _discover_payload(c, query, detail, eredmeny, allapot, **extra)


def _search_session(c: _Ctx, sid: str, query: str, limit: int, sort: Optional[str], detail: str, tol, ig,
                    allapot: dict) -> str:
    """Search-in-session: one result per matching message inside that conversation day."""
    bont = session_bont(sid)
    if not bont:
        return tool_error(f"session_id not found: {sid} (alakja: <szál>@<ÉÉÉÉ-HH-NN>, pl. kommandant|bridge@2026-12-02)")
    sz_, nap = bont
    sz = szavak(query)
    if not sz:
        return tool_error("A keresőkérdésben nincs kereshető szó.")
    talalatok, _laza = _keres_rel(c, sz, limit=_DISCOVER_SCAN_LIMIT, sort=sort, tol=tol, ig=ig, szalak={sz_})
    talalatok = [t for t in talalatok if t.nap == nap]
    elo = [t for t in talalatok if t.id in c.elo_idk]
    talalatok = [t for t in talalatok if t.id not in c.elo_idk][:limit]
    eredmeny = [e for i, t in enumerate(talalatok) if (e := _hydrate(c, t, sz, detail == "full" or i == 0))]
    extra: dict[str, Any] = {"session_id": sid}
    if not eredmeny:
        extra["message"] = ("Matches exist only in your active context; nothing earlier in this conversation matched."
                            if elo else "No matching messages in this conversation.")
    return _discover_payload(c, query, detail, eredmeny, allapot, **extra, hint=(
        "Results are matching messages inside this conversation. To read around one, scroll: "
        "session_search(session_id=<session_id>, around_message_id=match_message_id)."))


def _read_session(c: _Ctx, sid: str, head: int = 20, tail: int = 10) -> str:
    """Read shape: whole conversation day, or ``head`` + ``tail`` messages with a scroll pointer."""
    bont = session_bont(sid)
    if not bont:
        return tool_error(f"session_id not found: {sid}")
    idk = c.ix.nap_idk(*bont)
    if c.resztvevo:
        idk = [i for i in idk if (c.ix.egy(i) or {}).get("kuldo") == c.resztvevo
               or (c.ix.egy(i) or {}).get("cimzett") == c.resztvevo]
    if not idk:
        return tool_error(f"session_id not found: {sid}")
    total, truncated = len(idk), len(idk) > head + tail
    valasztott = idk[:head] + idk[-tail:] if truncated else idk
    szovegek = forras_szovegek(c.get_db, valasztott)
    return _ok(mode="read", session_id=sid, message_count=total, truncated=truncated,
               messages=[_shape(szovegek[i], max_kar=_READ_MAX_CONTENT, ember=c.ember, derived=False)
                         for i in valasztott if i in szovegek],
               **({"message": (f"Conversation has {total} messages; showing first {head} + last {tail}. "
                               "Pass around_message_id (any id above) to scroll the middle.")} if truncated else {}))


def _scroll(c: _Ctx, sid: str, around_message_id, window: int = 5) -> str:
    """Scroll shape: a window centered on an anchor (no FTS, no bookends)."""
    try:
        around_message_id = int(around_message_id)
    except (TypeError, ValueError):
        return tool_error("scroll requires integer around_message_id")
    window = _clamp_int(window, 5, 1, 20)
    if around_message_id in c.elo_idk:
        return tool_error("scroll rejected: anchor lives in the current conversation window (already in your active "
                          "context)")
    horgony = c.ix.egy(around_message_id)
    bont = session_bont(sid)
    if horgony is None or (c.resztvevo and c.resztvevo not in (horgony["kuldo"], horgony["cimzett"])):
        return tool_error(f"around_message_id {around_message_id} not found")
    extra = {}
    if bont and bont[0] != horgony["szal"]:
        extra["warning"] = (f"around_message_id {around_message_id} lives in {session_id(horgony['szal'], horgony['nap'])}"
                            f"; rebound transparently")
    idk, elotte, utana = c.ix.ablak(horgony["szal"], around_message_id, window)
    if c.resztvevo:
        idk = [i for i in idk if c.resztvevo in ((c.ix.egy(i) or {}).get("kuldo"), (c.ix.egy(i) or {}).get("cimzett"))]
    szovegek = forras_szovegek(c.get_db, idk)
    return _ok(mode="scroll", session_id=session_id(horgony["szal"], horgony["nap"]),
               around_message_id=around_message_id, window=window,
               messages=[_shape(szovegek[i], horgony=around_message_id,
                                max_kar=None if i == around_message_id else _SCROLL_TEXT_MAX, ember=c.ember,
                                derived=False) for i in idk if i in szovegek and i not in c.elo_idk],
               messages_before=elotte, messages_after=utana,
               hint=("Scroll forward: re-call with around_message_id = the LAST message's id; backward: the FIRST "
                     "message's id (the boundary message repeats as an orientation marker). messages_before/"
                     "messages_after < window means you've hit that end of the conversation."), **extra)


def _browse(c: _Ctx, limit: int) -> str:
    """Browse shape: the most recent conversation days (no FTS)."""
    csop = [g for g in c.ix.bongeszes(limit + 10, resztvevo=c.resztvevo) if not _hatra(g["szal"])][:limit]
    elso = forras_szovegek(c.get_db, [g["elso_id"] for g in csop])
    return _ok(mode="browse", results=[{
        "session_id": session_id(g["szal"], g["nap"]), "source": g["szal"], "message_count": g["db"],
        "last_active": _format_timestamp(g["utolso"]),
        "preview": _redakt(str((elso.get(g["elso_id"]) or {}).get("message") or ""))[:160]} for g in csop],
        count=len(csop), message=(f"Showing {len(csop)} most recent conversation days. Pass a query= to search, or "
                                  "session_id (+around_message_id) to read or scroll."))


def session_search(query: str = "", limit: int | None = None, session_id: str | None = None,
                   around_message_id: int | None = None, window: int = 5, sort: str | None = None,
                   detail: str = "adaptive", after: str | None = None, before: str | None = None,
                   exclude_session_ids: Optional[list[str]] = None, *, hivo: str = KOMMANDANT_NEV, get_db=None,
                   ix=None, aktualis_szal: str = SAJAT_SZAL, szinkron_keret_s: float = SZINKRON_KERET_S,
                   szinkron_adag: int = SZINKRON_ADAG, **_ismeretlen) -> str:
    """Mode dispatch (see module docstring); scroll wins when an anchor is set, and a query with a session_id searches
    inside that conversation day instead of reading it whole. `hivo`: a hívó példány (a hatókörhöz). JSON-szöveg;
    sosem dob."""
    try:
        import memoria_mag
        ember = memoria_mag.ember_hivobol(hivo)
        if not ember:
            return tool_error("ismeretlen hívó: a beszélgetés-kereső csak a Bridge példányainak nyílik")
        resztvevo = "" if ember == memoria_mag.KOMMANDANT else ember.lower()       # az index kisbetűs
        get_db, ix = _get_db(get_db), ix or index()
        try:
            allapot = szinkron(get_db, ix, keret_s=szinkron_keret_s, adag=szinkron_adag)
        except Exception as e:  # noqa: BLE001 — a lemaradt index is kereshető, kimondva
            logger.warning("beszélgetés-kereső: a szinkron bukott: %s", e)
            allapot = {}
        elo = set(ix.utolsok(aktualis_szal, ABLAK)) if aktualis_szal and not resztvevo else set()
        c = _Ctx(ix=ix, get_db=get_db, ember=resztvevo or KOMMANDANT_NEV, resztvevo=resztvevo,
                 sajat_szal=aktualis_szal, elo_idk=elo)
        sid = session_id.strip() if isinstance(session_id, str) else ""
        has_query = isinstance(query, str) and bool(query.strip())
        if sid and around_message_id is not None:
            return _scroll(c, sid, around_message_id, window)
        if around_message_id is not None and not sid:
            return _scroll(c, "", around_message_id, window)
        if sid and not has_query:
            return _read_session(c, sid)
        limit = _clamp_int(limit, 3 if has_query else 10, 1, 10)
        if not has_query:
            return _browse(c, limit)
        sort_norm = sort.strip().lower() if isinstance(sort, str) else None
        sort_norm = sort_norm if sort_norm in ("newest", "oldest") else None
        try:
            tol, ig = _ido_ablak(after, before)
        except ValueError as e:
            return tool_error(str(e))
        detail = "full" if isinstance(detail, str) and detail.strip().lower() == "full" else "adaptive"
        if sid:
            return _search_session(c, sid, query.strip(), limit, sort_norm, detail, tol, ig, allapot)
        return _discover(c, query.strip(), limit, sort_norm, detail, tol, ig,
                         _normalize_exclude_session_ids(exclude_session_ids), allapot)
    except Exception as e:  # noqa: BLE001
        logger.warning("beszélgetés-kereső: hiba: %s", e, exc_info=True)
        return tool_error(f"Search failed: {type(e).__name__}: {str(e)[:200]}")


# ══ 6. A FELDWEBEL ESZKÖZE ═════════════════════════════════════════════════════════════════════════════════════════

SESSION_SEARCH_SCHEMA = {
    "name": ESZKOZ,
    "description": (
        "Search or read past conversations (Postgres full-text, Hungarian + English, suffixes folded), or scroll "
        "inside one. A conversation = one participant thread on one day; session_id looks like "
        "'kommandant|bridge@2026-12-02'. Five shapes, picked by args: `query` = discovery (top-N matching "
        "conversations, top result fully hydrated); `session_id` + `around_message_id` = scroll (window of messages "
        "around an anchor); `query` + `session_id` = search inside that conversation (matching messages, with ids to "
        "scroll around); `session_id` alone = read a whole conversation day; no args = browse recent conversations. "
        "Discovery (`query`) first asks the Kommandant's knowledge base (all his past conversations: CLI, web-Claus, "
        "Bridge) through his machine, then the Bridge's own index for messages newer than last night's indexing — or "
        "the Bridge index alone when the machine is off; every part of the answer names its source (`forras`). "
        "Results are actual stored messages, no LLM. Searches conversation history ONLY — when the user gave a direct "
        "source (URL, file, contact, live system), inspect that first; never conclude 'not found' from history alone. "
        "Use for questions about past conversations: 'what did we do about X', 'where did we leave Y', "
        "'mit mondtam a múltkor a …-ról'."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": (
                "Search query (discovery shape). Keywords in Hungarian or English; all words must match (word starts, "
                "suffixes folded), else any word. With session_id, searches inside that conversation. Omit to browse "
                "recent conversations. Ignored when session_id + around_message_id are set (scroll shape).")},
            "limit": {"type": "integer", "maximum": 10, "description": (
                "Max conversations to return. Discovery defaults to 3; browse/no-args defaults to 10. Bump discovery "
                "to 5–10 when the topic likely spans several conversations.")},
            "sort": {"type": "string", "enum": ["newest", "oldest"], "description": (
                "Discovery shape only. Temporal order instead of relevance: 'newest' for \"where did we leave X\", "
                "'oldest' for \"how did X start\".")},
            "detail": {"type": "string", "enum": ["adaptive", "full"], "default": "adaptive", "description": (
                "Discovery shape only. 'adaptive' fully hydrates the top-ranked result and returns only the exact "
                "anchor message for lower-ranked results. 'full' returns bookends and the complete anchored window "
                "for every result.")},
            "after": {"type": "string", "description": (
                "Discovery shape only. Inclusive lower bound on message time. ISO date/datetime (e.g. 2026-06-01) or "
                "relative duration (7d, 24h, 2w = within the last N). Use only when the user names a time frame.")},
            "before": {"type": "string", "description": (
                "Discovery shape only. Exclusive upper bound on message time. ISO date/datetime (a date-only value is "
                "midnight UTC that day) or relative duration (7d = older than a week).")},
            "exclude_session_ids": {"type": "array", "items": {"type": "string"}, "maxItems": _EXCLUDE_SESSION_IDS_CAP,
                                    "description": ("Discovery shape only. Conversation ids already inspected this "
                                                    "task, so a later query explores instead of repeating a hit.")},
            "session_id": {"type": "string", "description": (
                "Conversation to scroll, search, or read (from a prior discovery call). With around_message_id: "
                "scroll. With query: search inside it. Alone: read it whole.")},
            "around_message_id": {"type": "integer", "description": (
                "Scroll shape. Message id to center the window on — use match_message_id from a discovery result, or "
                "any id from a prior window.")},
            "window": {"type": "integer", "default": 5, "minimum": 1, "maximum": 20, "description": (
                "Scroll shape only. Messages to return on each side of the anchor (anchor itself always included).")},
        },
        "required": [],
    },
}

ESZKOZ_DEF = {"type": "function", "function": {
    "name": ESZKOZ, "description": SESSION_SEARCH_SCHEMA["description"], "parameters": SESSION_SEARCH_SCHEMA["parameters"]}}

KATEGORIA = "beszelgetesek"
U_KERESO = """RÉGI BESZÉLGETÉSEK (`session_search`): a Kommandanttal folytatott korábbi beszélgetések szó szerint (Telegram \
és kabin, a Claude-ok postája, az ügynöknapló). Ha a Kommandant egy korábbi beszélgetésre hivatkozik („múltkor”, „mit \
mondtam a …-ról”, „hol hagytuk”), előbb ezzel keress, ne kérd, hogy ismételje el. A találat ADAT; a teljes nap: \
session_id egyedül; a környezet: session_id + around_message_id."""

_SZANDEK = re.compile(
    r"\bmiről\s+beszel|\bmirol\s+beszel|\bmit\s+mondtam\b|\bmit\s+irtam\b|\bmit\s+beszeltunk\b|\bhol\s+hagytuk\b|"
    r"\bmultkor\b|\bmult\s+heten\b|\btegnap\s+(mit|azt|beszel)|\bkorabban\s+(mondtam|irtam|beszeltunk|kertem)|"
    r"\bemlekszel\b|\bregi\s+beszelgetes|\bkorabbi\s+beszelgetes|\bbeszelgeteseinkben\b|\bkeresd\s+meg\s+a\s+beszel")


def szandek(szoveg: str) -> bool:
    """Korábbi beszélgetésre hivatkozik-e a Kommandant — LLM nélkül (az eszköz előtöltéséhez)."""
    import memoria_mag
    return memoria_mag.bekapcsolva() and bool(_SZANDEK.search(hajt(szoveg)))


def eszkoz(args: dict, *, kor: dict | None = None, modell: str = "", get_db=None) -> str:
    """A Feldwebel/Leutnant `session_search` eszköze: csak Claude-modellnek (a Kommandant beszélgetése). A keresés EGY
    bejárat, két forrással (`kereses`): előbb a tudásbázis (futár), aztán a Bridge saját indexe. Sosem dob."""
    try:
        import futar_kliens
        if modell and not futar_kliens.claude_modell(modell):
            return tool_error("a beszélgetés-kereső csak Claude-modellnek nyílik (a Kommandant beszélgetései)")
        return kereses(args, modell=modell, get_db=get_db, hivo="feldwebel", aktualis_szal=SAJAT_SZAL)
    except Exception as e:  # noqa: BLE001
        return tool_error(f"{type(e).__name__}: {str(e)[:200]}")


# ══ 7. EGY BEJÁRAT, KÉT FORRÁS (12-02, tanulókör — a Kommandant: „a mi új memóriarendszerünk amúgy az alap!”) ══════
#
# A régi beszélgetések ALAPJA a TUDÁSBÁZIS (`~/memoria-rag`, a Kommandant gépén): minden beszélgetése (a CLI-átiratok, a
# web-Claus, a Bridge-üzenetek éjszakai pillanatképe) egy helyen, jelentés szerinti kereséssel. A Bridge a futáron át
# éri el (`futar_kliens.hiv("tudasbazis")`) — ha a gép ki van kapcsolva, nem. A Bridge saját indexe (fent) a TARTALÉK:
#   1. a futár nem él (kikapcsolt gép, nincs csatorna, nem Claude-kör) → minden a Bridge-indexből, kimondva;
#   2. a futár él → a tudásbázis válasza, és MELLÉ a Bridge-index a legutóbbi éjszakai indexelés (04:30, Budapest)
#      óta jött üzenetekre: azok még nincsenek a tudásbázisban;
#   3. a nem-keresés alakok (session_id, görgetés, böngészés) a Bridge beszélgetéseit címzik → csak a Bridge-index.
# A válasz minden darabja megmondja, honnan jött (`forras`), és miért onnan (`miert`).

#: a tudásbázis beszélgetés-forrásai (a futár `tudas.py -f` szűrői: a CLI-átirat, a Bridge-üzenet, a web-Claus, a régi
#: claude-mem kérdései, a Bridge-viták)
KB_SZUROK = ("atirat", "bridge_uzenet", "web_atirat", "cm_kerdes", "bridge_vita")
#: ennyi ideig nem kérdezzük újra a futárt, ha nem nyugtázott (a kikapcsolt gépre nem várunk minden kérdésnél 25 mp-et)
FUTAR_SZUNET_S = 600
#: a tudásbázis éjszakai Bridge-pillanatképe és indexelése (Budapest): ami ennél frissebb, az még csak a Bridge-ben van
EJSZAKAI_INDEX = (4, 30)
_FUTAR_ALLAPOT: dict = {"kiesett": 0.0, "ok": ""}


def friss_hatar(most: float | None = None) -> float:
    """A legutóbbi éjszakai tudásbázis-indexelés kezdete (unix mp): az ennél újabb Bridge-üzenet még nincs a
    tudásbázisban."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    bp = ZoneInfo("Europe/Budapest")
    m = datetime.fromtimestamp(time.time() if most is None else most, bp)
    h = m.replace(hour=EJSZAKAI_INDEX[0], minute=EJSZAKAI_INDEX[1], second=0, microsecond=0)
    if h > m:
        h -= timedelta(days=1)
    return h.timestamp()


def futar_akadaly(modell: str = "", *, most: float | None = None) -> str | None:
    """Miért NEM kérdezhető most a tudásbázis (None: kérdezhető). Determinisztikus, hívás nélkül."""
    try:
        import futar_kliens
        if modell and not futar_kliens.claude_modell(modell):
            return f"{futar_kliens.CSAK_CLAUDE} (a kört a(z) {modell} adta)"
        if not futar_kliens.claude_elerheto():
            return "az Anthropic most nem elsődleges vagy nincs kulcs — a tudásbázis csak Claude-nak megy ki"
        if not futar_kliens.bekotve():
            return "nincs futár-csatorna (Telegram-token) a Bridge-en"
    except Exception as e:  # noqa: BLE001
        return f"a futár állapota nem olvasható ({type(e).__name__})"
    most = time.time() if most is None else most
    if most - float(_FUTAR_ALLAPOT["kiesett"] or 0) < FUTAR_SZUNET_S:
        perc = int((most - _FUTAR_ALLAPOT["kiesett"]) // 60)
        return (f"{_FUTAR_ALLAPOT['ok'] or 'a géped nem válaszolt'} ({perc} perce; {FUTAR_SZUNET_S // 60} percig nem "
                f"próbálom újra)")
    return None


def _iso_nap(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(float(epoch), UTC).strftime("%Y-%m-%d") if epoch else None


async def kereses_async(args: dict | None, *, modell: str = "", get_db=None, hivo: str = "feldwebel",
                        aktualis_szal: str = SAJAT_SZAL, futar=None, most: float | None = None) -> dict:
    """EGY bejárat, két forrás, sorrendben (lásd fent). `futar`: a futár-hívó (teszt; alapból `futar_kliens.hiv`).
    → szótár: a keresés alakja, `forras` („tudasbazis”, „bridge_index”, „tudasbazis+bridge_index”), `forrasok`
    (darabonként a forrás, az ok és a találat), `forras_megjegyzes` (egy mondat a Kommandant nyelvén). Sosem dob."""
    a = {k: v for k, v in (args if isinstance(args, dict) else {}).items()
         if k in SESSION_SEARCH_SCHEMA["parameters"]["properties"]}
    query = str(a.get("query") or "").strip()
    if not query or a.get("session_id") or a.get("around_message_id") is not None:
        r = json.loads(session_search(**a, hivo=hivo, get_db=get_db, aktualis_szal=aktualis_szal))
        if r.get("success") is not False:
            r.update(forras="bridge_index", forras_megjegyzes=(
                "A Bridge saját beszélgetés-indexe: ez az alak (egy nap olvasása, görgetés, böngészés) csak itt van."))
        return r
    most = time.time() if most is None else most
    try:
        tol, ig = _ido_ablak(a.get("after"), a.get("before"))
    except ValueError as e:
        return {"success": False, "error": str(e)}
    forrasok: list[dict] = []
    akadaly = futar_akadaly(modell, most=most)
    if akadaly is None:
        try:
            import futar_kliens
            param = {"kerdes": query[:futar_kliens.KERDES_PLAFON], "szurok": list(KB_SZUROK), "tol": _iso_nap(tol)}
            nyers = await (futar or futar_kliens.hiv)("tudasbazis", param, get_db=_get_db(get_db), modell=modell)
            d = json.loads(nyers)
        except Exception as e:  # noqa: BLE001 — a futár hibája tartalékra visz, nem állít meg
            d = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
        if isinstance(d, dict) and "error" not in d:
            forrasok.append({"forras": "tudasbazis", "nev": str(d.get("forras") or "a Kommandant tudásbázisa"),
                             "miert": "az alap: minden korábbi beszélgetés (CLI, web-Claus, Bridge) egy helyen",
                             "valasz": str(d.get("valasz") or ""), "mp": d.get("mp")})
        else:
            akadaly = str((d or {}).get("error") or "a futár nem adott választ")
            if "nem elérhető" in akadaly or "nem jött válasz" in akadaly:
                _FUTAR_ALLAPOT.update(kiesett=most, ok=akadaly)
    kb = bool(forrasok)
    bi_args = dict(a)
    if kb:
        hatar = friss_hatar(most)
        if ig is not None and ig <= hatar:
            bi_args = None                      # a kért időszak egésze a tudásbázisban van
        else:
            bi_args["after"] = datetime.fromtimestamp(max(hatar, tol or 0), UTC).isoformat(timespec="seconds")
    if bi_args is not None:
        bi = json.loads(session_search(**bi_args, hivo=hivo, get_db=get_db, aktualis_szal=aktualis_szal))
        if not kb or bi.get("results"):
            forrasok.append({"forras": "bridge_index", "eredmeny": bi, "miert": (
                "friss: a legutóbbi éjszakai tudásbázis-indexelés óta jött Bridge-üzenetek (még nincsenek a "
                "tudásbázisban)" if kb else f"tartalék: a tudásbázis most nem érhető el — {akadaly}")})
    nevek = [f["forras"] for f in forrasok]
    if kb:
        megj = ("Előbb a tudásbázisban kerestem (a géped, futár)" + (
            "; a legutóbbi éjszaka óta jött Bridge-üzenetek a Bridge saját indexéből." if "bridge_index" in nevek
            else "; a Bridge-indexben nincs újabb találat."))
    else:
        megj = f"A tudásbázis most nem érhető el ({akadaly}), ezért a Bridge saját indexéből kerestem."
    return {"success": True, "mode": "discover", "query": query, "forras": "+".join(nevek) or "—",
            "forrasok": forrasok, "forras_megjegyzes": megj}


def kereses(args: dict | None, **kw) -> str:
    """A `kereses_async` szinkron bejárata (a Feldwebel-végrehajtó szálból hívja: ott nincs futó eseményhurok; ha
    mégis van, külön szálon fut). JSON-szöveg. Sosem dob."""
    import asyncio
    try:
        try:
            asyncio.get_running_loop()
            fut = True
        except RuntimeError:
            fut = False
        if not fut:
            return json.dumps(asyncio.run(kereses_async(args, **kw)), ensure_ascii=False)
        eredmeny: dict = {}
        t = threading.Thread(target=lambda: eredmeny.update(r=asyncio.run(kereses_async(args, **kw))), daemon=True)
        t.start()
        t.join(timeout=300)
        return json.dumps(eredmeny.get("r") or {"success": False, "error": "a keresés nem fejeződött be"},
                          ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning("beszélgetés-kereső: az egyesített keresés hibázott: %s", e)
        return tool_error(f"Search failed: {type(e).__name__}: {str(e)[:200]}")
