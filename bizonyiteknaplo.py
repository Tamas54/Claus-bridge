# Forrás: hermes-agent agent/verification_evidence.py @ 90f5ed2 (MIT) — a napló Postgresen (pgtar), a munka (nem a kódmappa) a kulcs, és a Bridge saját bizonyítékai (eszköz-kimenet, termék, résztvevő) is ide kerülnek; az osztályozó változatlanul az atvett/ alatt.
"""BIZONYÍTÉKNAPLÓ (2026-12-02, Hermes 2. hullám) — mit IGAZOLT tényleg egy munka: eszköz-kimenet, teszteredmény, termék.

MIÉRT
-----
A Kommandant (11-30): „engem nem érdekel hogyan, de legyen végrehajtva.” Ehhez tudni kell, hogy a „kész” igaz-e. A
modell szava nem bizonyíték: a Hermes Agent (NousResearch) naplója CSAK azt rögzíti, amit az ügynök gépileg igazolt
(lefutott ellenőrzés a saját kilépési kódjával, eszköz-kimenet), és a részellenőrzésből SOHA nem csinál „minden zöldet”.
Ezt vesszük át szó szerint, a Bridge munkáira illesztve.

HOGYAN
------
  * EGY MUNKA = egy kulcs (`munka`): `ugynok:<rid>:<ms>` (egy feladat-ügynök futás), `ugy:<id>` (a Coordinator ügye),
    `nachtschicht:<jel>`, `munkasor:<id>` (a kanban kártyája). A Hermesben ez a (session, workspace-gyökér) pár volt.
  * BIZONYÍTÉK csak gépi megfigyelésből lesz (a modell szövegéből soha):
      - PARANCS (`rogzit_parancs`): a Hermes osztályozója (atvett/hermes_agent/agent/verification_evidence.py) dönti el,
        ellenőrzés-e (pytest, lint, típus, build…), és csak a SAJÁT kilépési kódja számít (`pytest | tail` PIPESTATUS
        nélkül nem bizonyíték; az ilyen futást megjegyzi, és a kapu megmondja, miért nem számított);
      - TESZT (`rogzit_teszt`): kész teszteredmény (ok, összes, bukott) a futtatótól;
      - ESZKÖZ (`rogzit_eszkoz`): egy eszköz hibátlan kimenete (`hopsz.hiba_szoveg` dönt) — mindig RÉSZLEGES: egy
        letöltött oldal nem igazolja az egész választ;
      - TERMÉK (`rogzit_termek`): gépileg létrejött eredmény (dokumentum-link, levéltervezet); TELJES csak akkor, ha a
        munka kért eredménye maga a termék (a Nachtschicht tétele);
      - RÉSZTVEVŐ (`rogzit_resztvevo`): egy ügy résztvevőjének KÓDBÓL olvasott állapota (a Faber „élesítve” a saját zöld
        tesztje után: teljes; a többi részleges).
  * AZ ÁLLAPOT (`allapot`, a Hermes `verification_status`-a): a legutóbbi szerkesztés (`szerkesztve`) előtti bizonyíték
    ELAVULT. A friss bizonyítékok közül kulcsonként a legutóbbi számít (a megismételt pytest felülírja az előzőt):
    bármelyik döntő (nem eszköz) bukott → `failed`; különben van átment → `passed`, a hatókör `full`, ha legalább egy
    átment döntő bizonyíték teljes, különben `targeted`. Magyarul: igazolt / részben igazolt / bukott / elavult /
    igazolatlan — a „részben igazolt” SOHA nem lesz „igazolt”.
  * TÁR: Postgres (`pgtar`, két új tábla: `bizonyitek_esemeny`, `bizonyitek_allapot`; a séma magától jön létre). Teszt
    alatt és DSN nélkül memória-tár ugyanazzal a felülettel. A napló nő, de korlátos (a Hermes plafonjai: munkánként 100
    esemény, 30 nap).
  * KAPCSOLÓ: `BIZONYITEKNAPLO=ki` leállítja (a kapuk ilyenkor nyitva: a Hermes „disabled” állapota).

MIT AD (más csomagoknak is)
---------------------------
  * `kesz_kapu(feladat, bizonyitek) -> (ok, indok)` — a munkasor (h2-munkasor) befecskendezhető horga, EGY sorral:
        ok, indok = bizonyiteknaplo.kesz_kapu(kartya, futtato_altal_latott_bizonyitekok)
    A `bizonyitek` a FUTTATÓ által látott kimenet (lista vagy egy elem): {"parancs", "exit_code", "kimenet",
    "pipeline_status"?, "ellenorzo_parancsok"?} | {"teszt": {"ok", "osszes"?, "bukott"?, "parancs"?, "celzott"?}} |
    {"eszkoz", "eredmeny", "args"?} | {"termek", "hivatkozas", "teljes"?}. A modell állítása („lefuttattam, zöld”) NEM
    számít: a kapu kimondja, hogy kihagyta. Sosem dob; a saját hibája zárt (False).
  * `allapot(munka)`, `szoveg(allapot)` — a kabin és a jelentés egy sora („részben igazolt: 3 eszköz-kimenet, …”).
  * `MemNaplo()` — egy futás saját puffere (a hurok minden eszközhívása egy PG-kapcsolat helyett memóriába, a végén
    egyben ment: `ment(puffer)`).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

import pgtar

logger = logging.getLogger("bizonyiteknaplo")

KI_ERTEKEK = ("0", "ki", "off", "nem", "false")

#: a Hermes fajtái (az osztályozó adja) — ezek DÖNTŐ ellenőrzések
ELLENORZO_FAJTAK = frozenset({"test", "lint", "typecheck", "build", "format", "check", "verify", "ad_hoc"})
#: a Bridge saját fajtái
ESZKOZ, TERMEK, RESZTVEVO = "eszkoz", "termek", "resztvevo"
TELJES, RESZLEGES = "full", "targeted"
ATMENT, BUKOTT = "passed", "failed"

#: a Hermes plafonjai (_MAX_EVENTS_PER_SESSION_ROOT, _MAX_EVIDENCE_AGE_DAYS)
MAX_ESEMENY_MUNKANKENT = 100
MAX_KOR_NAP = 30
_MAX_KIMENET = 2000                         # a Hermes _MAX_OUTPUT_SUMMARY_CHARS-a
_MAX_NEM_SZAMITOTT = 256                    # a Hermes _MAX_UNATTRIBUTED_RUNS-a

#: az alapértelmezett ellenőrző parancsok (a Hermes a projektből olvassa: `verifyCommands`); a hívó felülírhatja
ALAP_ELLENORZO_PARANCSOK = ("pytest", "ruff check", "ruff format --check", "mypy", "pyright", "npm test",
                            "npm run test", "npm run lint", "npm run build", "npm run typecheck", "pnpm test",
                            "pnpm run test", "yarn test", "cargo test", "cargo clippy", "go test", "go vet",
                            "make test")

#: eszközök, amelyek nem érintik a világot — a kimenetük semmit nem igazol
NEM_BIZONYITO_ESZKOZOK = frozenset({"eszkoztar", "eredmeny_lapoz", "teendo", "todo_list"})

MINOSITES = {"igazolt": "igazolt", "reszben": "részben igazolt", "bukott": "bukott", "elavult": "elavult",
             "igazolatlan": "igazolatlan", "ki": "a bizonyítéknapló ki van kapcsolva"}


def bekapcsolva() -> bool:
    return (os.environ.get("BIZONYITEKNAPLO") or "be").strip().lower() not in KI_ERTEKEK


def _osztalyozo():
    import atvett  # noqa: F401 — az atvett/ a sys.path-ra kerül
    from hermes_agent.agent import verification_evidence
    return verification_evidence


def _rovid(s, n: int = _MAX_KIMENET) -> str:
    """A Hermes `_summarize_output`-ja: az eleje és a vége marad, középen a kihagyás jele."""
    try:
        return _osztalyozo()._summarize_output(str(s or ""))[: n + 80]
    except Exception:  # noqa: BLE001
        t = str(s or "").strip()
        return t if len(t) <= n else t[: n // 3] + "\n…\n" + t[-(n - n // 3):]


def _kitakar(s: str) -> str:
    try:
        import hopsz
        return hopsz.kitakar(s)
    except Exception:  # noqa: BLE001
        return s


# ══ 1. A BIZONYÍTÉK ═══════════════════════════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Bizonyitek:
    """Egy gépileg megfigyelt eredmény (a Hermes `VerificationEvidence`-e, a munka kulcsával)."""
    munka: str
    fajta: str                      # ELLENORZO_FAJTAK | eszkoz | termek | resztvevo
    hatokor: str                    # full | targeted
    allapot: str                    # passed | failed
    parancs: str                    # a futott parancs / az eszköz neve / a termék fajtája
    kanonikus: str                  # a kulcs, amin belül a legutóbbi számít (pl. "pytest", "web_fetch:https://…")
    exit_code: int = 0
    kimenet: str = ""
    ido: float = field(default_factory=time.time)

    def szotar(self) -> dict:
        return asdict(self)


def _bizonyitek(munka: str, fajta: str, hatokor: str, allapot: str, parancs: str, kanonikus: str, *,
                exit_code: int = 0, kimenet: str = "", ido: float | None = None) -> Bizonyitek:
    return Bizonyitek(munka=str(munka), fajta=fajta, hatokor=TELJES if hatokor == TELJES else RESZLEGES,
                      allapot=ATMENT if allapot == ATMENT else BUKOTT, parancs=_kitakar(str(parancs or ""))[:500],
                      kanonikus=str(kanonikus or parancs or fajta)[:300], exit_code=int(exit_code or 0),
                      kimenet=_kitakar(_rovid(kimenet)), ido=float(ido if ido is not None else time.time()))


# ══ 2. AZ ÁLLAPOT (tiszta függvény) ════════════════════════════════════════════════════════════════════════════════

def allapot_szamol(esemenyek: Iterable[Bizonyitek], utolso_szerk: float | None = None, *,
                   munka: str = "", utak: Iterable[str] = ()) -> dict:
    """A Hermes `verification_status`-ának Bridge-alakja. → {status, minosites, hatokor, evidence, igazolt, bukott,
    elavult, darab, munka, changed_paths}. `status`: passed | failed | stale | unverified (Hermes-nevek)."""
    ev = sorted(esemenyek, key=lambda b: b.ido)
    alap = {"munka": munka, "changed_paths": list(utak), "darab": len(ev), "igazolt": [], "bukott": [],
            "elavult": 0, "hatokor": None, "evidence": None}
    if not ev:
        return {**alap, "status": "unverified", "minosites": MINOSITES["igazolatlan"]}
    friss = [b for b in ev if utolso_szerk is None or b.ido > utolso_szerk]
    alap["elavult"] = len(ev) - len(friss)
    if not friss:
        return {**alap, "status": "stale", "minosites": MINOSITES["elavult"], "evidence": ev[-1].szotar()}
    # kulcsonként a legutóbbi (a megismételt ellenőrzés felülírja az előzőt — a Hermes állapot-mutatója)
    utolso: dict[tuple[str, str], Bizonyitek] = {}
    for b in friss:
        utolso[(b.fajta, b.kanonikus)] = b
    dontok = [b for b in utolso.values() if b.fajta != ESZKOZ]
    eszk = [b for b in utolso.values() if b.fajta == ESZKOZ]
    bukott = [b for b in dontok if b.allapot == BUKOTT]
    atment = [b for b in dontok if b.allapot == ATMENT] + [b for b in eszk if b.allapot == ATMENT]
    alap["igazolt"] = [_rovid_sor(b) for b in sorted(atment, key=lambda b: b.ido)]
    alap["bukott"] = [_rovid_sor(b) for b in sorted(bukott + [b for b in eszk if b.allapot == BUKOTT],
                                                       key=lambda b: b.ido)]
    if bukott:
        legutobb = max(bukott, key=lambda b: b.ido)
        return {**alap, "status": "failed", "minosites": MINOSITES["bukott"], "evidence": legutobb.szotar()}
    if not atment:
        # csak hibázó eszközhívás volt: semmi nem igazolt
        return {**alap, "status": "failed", "minosites": MINOSITES["bukott"], "evidence": friss[-1].szotar()}
    teljes = any(b.hatokor == TELJES for b in atment if b.fajta != ESZKOZ)
    legutobb = max(atment, key=lambda b: b.ido)
    return {**alap, "status": "passed", "hatokor": TELJES if teljes else RESZLEGES,
            "minosites": MINOSITES["igazolt" if teljes else "reszben"], "evidence": legutobb.szotar()}


def _rovid_sor(b: Bizonyitek) -> str:
    fajta = {ESZKOZ: "eszköz", TERMEK: "termék", RESZTVEVO: "résztvevő"}.get(b.fajta, b.fajta)
    kor = "" if b.fajta == ESZKOZ else (" (teljes)" if b.hatokor == TELJES else " (részleges)")
    return f"{fajta}: {b.kanonikus[:120]}{kor}"


def szoveg(a: dict | None) -> str:
    """Egy sor a kabinnak és a jelentésnek: mi igazolt és mi nem. Belső útvonal (ügynöknév) nincs benne."""
    if not a:
        return ""
    m = a.get("minosites") or ""
    if a.get("status") == "disabled":
        return MINOSITES["ki"]
    if a.get("status") in ("unverified", "stale"):
        return f"{m}: nincs friss, gépileg igazolt eredmény" if a.get("status") == "unverified" else \
            f"{m}: a bizonyíték a legutóbbi változtatás előtti"
    n_ig, n_bu = len(a.get("igazolt") or []), len(a.get("bukott") or [])
    reszek = []
    if n_ig:
        reszek.append(f"{n_ig} igazolt eredmény")
    if n_bu:
        reszek.append(f"{n_bu} bukott")
    if a.get("status") == "passed" and a.get("hatokor") == RESZLEGES:
        reszek.append("a teljes ellenőrzés nem futott")
    return f"{m}: " + ", ".join(reszek) if reszek else m


# ══ 3. A TÁR (memória és Postgres, ugyanazzal a felülettel) ═════════════════════════════════════════════════════════

class MemNaplo:
    """Memória-tár (teszt, DSN nélkül, és egy futás saját puffere). Ugyanaz a felület, mint a `PgNaplo`-é."""

    def __init__(self):
        self._esemenyek: dict[str, list[Bizonyitek]] = {}
        self._allapot: dict[str, dict] = {}
        self._zar = threading.Lock()

    def rogzit(self, b: Bizonyitek) -> dict:
        with self._zar:
            sor = self._esemenyek.setdefault(b.munka, [])
            sor.append(b)
            del sor[:-MAX_ESEMENY_MUNKANKENT]
        return b.szotar()

    def rogzit_sok(self, bs: Iterable[Bizonyitek]) -> int:
        n = 0
        for b in bs:
            self.rogzit(b)
            n += 1
        return n

    def szerkesztve(self, munka: str, utak: Iterable[str] = (), *, ido: float | None = None) -> dict:
        with self._zar:
            a = self._allapot.setdefault(str(munka), {"utolso_szerk": None, "utak": [], "kapu_nudge": 0})
            a["utolso_szerk"] = float(ido if ido is not None else time.time())
            a["utak"] = sorted(set(a["utak"]) | {str(p) for p in utak if p})[-200:]
            return {"munka": munka, "last_edit_at": a["utolso_szerk"], "changed_paths": list(a["utak"])}

    def esemenyek(self, munka: str) -> tuple[list[Bizonyitek], float | None, list[str]]:
        with self._zar:
            a = self._allapot.get(str(munka)) or {}
            return list(self._esemenyek.get(str(munka), [])), a.get("utolso_szerk"), list(a.get("utak") or [])

    def nudge(self, munka: str, *, novel: bool = False) -> int:
        """A megállási kapu visszatolásainak száma ennél a munkánál (`novel`: eggyel több)."""
        with self._zar:
            a = self._allapot.setdefault(str(munka), {"utolso_szerk": None, "utak": [], "kapu_nudge": 0})
            if novel:
                a["kapu_nudge"] = int(a.get("kapu_nudge") or 0) + 1
            return int(a.get("kapu_nudge") or 0)

    def mind(self) -> list[Bizonyitek]:
        with self._zar:
            return [b for sor in self._esemenyek.values() for b in sor]


SEMA = """
CREATE TABLE IF NOT EXISTS bizonyitek_esemeny (
    id         bigserial PRIMARY KEY,
    munka      text NOT NULL,
    fajta      text NOT NULL,
    hatokor    text NOT NULL,
    allapot    text NOT NULL,
    parancs    text NOT NULL,
    kanonikus  text NOT NULL,
    exit_code  integer NOT NULL DEFAULT 0,
    kimenet    text NOT NULL DEFAULT '',
    ido        timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS bizonyitek_esemeny_munka ON bizonyitek_esemeny (munka, id DESC);
CREATE TABLE IF NOT EXISTS bizonyitek_allapot (
    munka        text PRIMARY KEY,
    utolso_szerk timestamptz,
    utak         jsonb NOT NULL DEFAULT '[]'::jsonb,
    kapu_nudge   integer NOT NULL DEFAULT 0,
    frissitve    timestamptz NOT NULL DEFAULT now()
)"""


class PgNaplo:
    """Postgres-tár (`pgtar`). Minden művelet egy tranzakció; a plafon (munkánként 100, 30 nap) beszúráskor fut."""

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def _k(self):
        return pgtar.kapcsolat(self.dsn)

    def rogzit(self, b: Bizonyitek) -> dict:
        self.rogzit_sok([b])
        return b.szotar()

    def rogzit_sok(self, bs: Iterable[Bizonyitek]) -> int:
        bs = list(bs)
        if not bs:
            return 0
        with self._k() as k:
            pgtar.sema(k, "bizonyiteknaplo", SEMA)
            for b in bs:
                k.execute("INSERT INTO bizonyitek_esemeny (munka, fajta, hatokor, allapot, parancs, kanonikus, "
                          "exit_code, kimenet, ido) VALUES (%s,%s,%s,%s,%s,%s,%s,%s, to_timestamp(%s))",
                          [b.munka, b.fajta, b.hatokor, b.allapot, b.parancs, b.kanonikus, b.exit_code, b.kimenet,
                           b.ido])
            for munka in {b.munka for b in bs}:
                # a Hermes _prune_old_events-e: munkánként a legutóbbi 100, és semmi 30 napnál régebbi
                k.execute("DELETE FROM bizonyitek_esemeny WHERE munka = %s AND id NOT IN (SELECT id FROM "
                          "bizonyitek_esemeny WHERE munka = %s ORDER BY id DESC LIMIT %s)",
                          [munka, munka, MAX_ESEMENY_MUNKANKENT])
            k.execute("DELETE FROM bizonyitek_esemeny WHERE ido < now() - make_interval(days => %s)", [MAX_KOR_NAP])
            k.execute("DELETE FROM bizonyitek_allapot WHERE frissitve < now() - make_interval(days => %s)",
                      [MAX_KOR_NAP])
        return len(bs)

    def szerkesztve(self, munka: str, utak: Iterable[str] = (), *, ido: float | None = None) -> dict:
        t = float(ido if ido is not None else time.time())
        uj = sorted({str(p) for p in utak if p})
        with self._k() as k:
            pgtar.sema(k, "bizonyiteknaplo", SEMA)
            r = k.execute("SELECT utak FROM bizonyitek_allapot WHERE munka = %s", [munka]).fetchone()
            osszes = sorted(set((r or {}).get("utak") or []) | set(uj))[-200:]
            k.execute("INSERT INTO bizonyitek_allapot (munka, utolso_szerk, utak) VALUES (%s, to_timestamp(%s), %s) "
                      "ON CONFLICT (munka) DO UPDATE SET utolso_szerk = EXCLUDED.utolso_szerk, utak = EXCLUDED.utak, "
                      "frissitve = now()", [munka, t, pgtar.jsonb(osszes)])
        return {"munka": munka, "last_edit_at": t, "changed_paths": osszes}

    def esemenyek(self, munka: str) -> tuple[list[Bizonyitek], float | None, list[str]]:
        with self._k() as k:
            pgtar.sema(k, "bizonyiteknaplo", SEMA)
            sorok = k.execute("SELECT munka, fajta, hatokor, allapot, parancs, kanonikus, exit_code, kimenet, "
                              "extract(epoch FROM ido) AS ido FROM bizonyitek_esemeny WHERE munka = %s "
                              "ORDER BY id DESC LIMIT %s", [munka, MAX_ESEMENY_MUNKANKENT]).fetchall()
            a = k.execute("SELECT extract(epoch FROM utolso_szerk) AS utolso_szerk, utak FROM bizonyitek_allapot "
                          "WHERE munka = %s", [munka]).fetchone()
        ev = [Bizonyitek(**{**r, "ido": float(r["ido"]), "exit_code": int(r["exit_code"])}) for r in reversed(sorok)]
        szerk = float(a["utolso_szerk"]) if a and a.get("utolso_szerk") is not None else None
        return ev, szerk, list((a or {}).get("utak") or [])

    def nudge(self, munka: str, *, novel: bool = False) -> int:
        with self._k() as k:
            pgtar.sema(k, "bizonyiteknaplo", SEMA)
            if novel:
                r = k.execute("INSERT INTO bizonyitek_allapot (munka, kapu_nudge) VALUES (%s, 1) ON CONFLICT (munka) "
                              "DO UPDATE SET kapu_nudge = bizonyitek_allapot.kapu_nudge + 1, frissitve = now() "
                              "RETURNING kapu_nudge", [munka]).fetchone()
            else:
                r = k.execute("SELECT kapu_nudge FROM bizonyitek_allapot WHERE munka = %s", [munka]).fetchone()
        return int((r or {}).get("kapu_nudge") or 0)


_MEM = MemNaplo()
_TAR = None


def naplo():
    """A folyamat tára: Postgres, ha van (`pgtar.van()`); különben memória (újraindulásig él)."""
    if _TAR is not None:
        return _TAR
    return PgNaplo() if pgtar.van() else _MEM


def beallit(tar=None) -> None:
    """Teszt: saját tár (None: vissza az alapra)."""
    global _TAR
    _TAR = tar


# a nem számított (állapotát a héj elrejtette) ellenőrző futások — a Hermes `_UNATTRIBUTED_RUNS`-a, folyamatonként
_NEM_SZAMITOTT: dict[str, tuple[str, float]] = {}


def nem_szamitott(munka: str, *, ota: float | None = None) -> str | None:
    """A munka legutóbbi ellenőrző futása, aminek a saját kilépési kódját a héj elrejtette (`pytest || true`) — ha
    nem jött utána számított bizonyíték (`ota`)."""
    r = _NEM_SZAMITOTT.get(str(munka))
    if r is None or (ota is not None and ota >= r[1]):
        return None
    return r[0]


# ══ 4. RÖGZÍTÉS ══════════════════════════════════════════════════════════════════════════════════════════════════

def _tar(tar):
    return tar if tar is not None else naplo()


def _biztos(fv, *a, **kw):
    """A rögzítés SOHA nem állíthatja meg a munkát."""
    try:
        return fv(*a, **kw)
    except Exception as e:  # noqa: BLE001
        logger.warning("bizonyiteknaplo: a rögzítés kimaradt (%s): %s", getattr(fv, "__name__", "?"), e)
        return None


def rogzit_parancs(munka: str, parancs: str, exit_code: int, kimenet: str = "", *,
                   ellenorzo_parancsok: Iterable[str] | None = None, pipeline_status: list[int] | None = None,
                   gyoker: str | None = None, tar=None) -> dict | None:
    """Egy lefutott parancs eredménye, HA ellenőrzés (a Hermes `record_terminal_result`-ja). → a bizonyíték, vagy None.
    A héj által elrejtett állapotú ellenőrző futás (`pytest || true`) nem bizonyíték: megjegyezzük, hogy a kapu
    megmondhassa, miért nem számított."""
    if not bekapcsolva() or not parancs or not isinstance(parancs, str):
        return None
    ve = _osztalyozo()
    facts = {"verifyCommands": list(ellenorzo_parancsok or ALAP_ELLENORZO_PARANCSOK), "root": gyoker or str(munka)}
    ev = ve.classify_verification_command(parancs, facts=facts, exit_code=int(exit_code), output=kimenet or "",
                                          pipeline_status=pipeline_status)
    if ev is None:
        if ve.is_unattributed_verify_run(parancs, facts, int(exit_code)):
            _NEM_SZAMITOTT.pop(str(munka), None)
            _NEM_SZAMITOTT[str(munka)] = (parancs, time.time())
            while len(_NEM_SZAMITOTT) > _MAX_NEM_SZAMITOTT:
                _NEM_SZAMITOTT.pop(next(iter(_NEM_SZAMITOTT)))
        return None
    _NEM_SZAMITOTT.pop(str(munka), None)
    b = _bizonyitek(munka, ev.kind, ev.scope, ev.status, parancs, ev.canonical_command, exit_code=ev.exit_code,
                    kimenet=ev.output_summary)
    return _tar(tar).rogzit(b)


def rogzit_teszt(munka: str, ok: bool, *, parancs: str = "teszt", osszes: int | None = None,
                 bukott: int | None = None, celzott: bool = False, kimenet: str = "", tar=None) -> dict | None:
    """Kész teszteredmény a futtatótól. `celzott` (egy fájl, egy eset): részleges — sosem „minden zöld”."""
    if not bekapcsolva():
        return None
    sor = kimenet or (f"{osszes} teszt, {bukott or 0} bukott" if osszes is not None else "")
    b = _bizonyitek(munka, "test", RESZLEGES if celzott else TELJES, ATMENT if ok and not bukott else BUKOTT,
                    parancs, parancs, exit_code=0 if ok and not bukott else 1, kimenet=sor)
    return _tar(tar).rogzit(b)


def _eszkoz_cel(eszkoz: str, args: dict | None) -> str:
    a = args if isinstance(args, dict) else {}
    for k in ("url", "query", "q", "kerdes", "cim", "title", "id", "eszkoz"):
        if a.get(k):
            return f"{eszkoz}:{str(a[k])[:160]}"
    return eszkoz


def eszkoz_bizonyitek(munka: str, eszkoz: str, eredmeny, args: dict | None = None) -> Bizonyitek | None:
    """Egy eszközhívás eredményéből a bizonyíték (tiszta függvény), vagy None (a világot nem érintő eszköz)."""
    nev = str(eszkoz or "?")
    if nev in NEM_BIZONYITO_ESZKOZOK:
        return None
    try:
        import hopsz
        hiba = hopsz.hiba_szoveg(eredmeny)
    except Exception:  # noqa: BLE001
        hiba = None
    szoveg_ = eredmeny if isinstance(eredmeny, str) else json.dumps(eredmeny, ensure_ascii=False, default=str)
    if hiba is None and not str(szoveg_ or "").strip():
        hiba = "üres eredmény"
    return _bizonyitek(munka, ESZKOZ, RESZLEGES, BUKOTT if hiba else ATMENT, nev, _eszkoz_cel(nev, args),
                       exit_code=1 if hiba else 0, kimenet=hiba or szoveg_)


def rogzit_eszkoz(munka: str, eszkoz: str, eredmeny, args: dict | None = None, *, tar=None) -> dict | None:
    """Egy eszköz kimenete (mindig részleges bizonyíték). Hibás kimenet: bukott eszközhívás (a döntést nem billenti)."""
    if not bekapcsolva():
        return None
    b = eszkoz_bizonyitek(munka, eszkoz, eredmeny, args)
    return _tar(tar).rogzit(b) if b is not None else None


def rogzit_termek(munka: str, mi: str, hivatkozas: str, *, teljes: bool = False, ok: bool = True,
                  tar=None) -> dict | None:
    """Gépileg létrejött eredmény (dokumentum-link, levéltervezet). `teljes`: a munka kért eredménye maga a termék."""
    if not bekapcsolva():
        return None
    b = _bizonyitek(munka, TERMEK, TELJES if teljes else RESZLEGES, ATMENT if ok and hivatkozas else BUKOTT,
                    mi, f"{mi}:{str(hivatkozas or '')[:200]}", kimenet=str(hivatkozas or ""))
    return _tar(tar).rogzit(b)


def rogzit_resztvevo(munka: str, nev: str, kesz: bool, eredmeny: str = "", *, teljes: bool = False,
                     tar=None) -> dict | None:
    """Egy ügy résztvevőjének KÓDBÓL olvasott vége (kész / nem sikerült)."""
    if not bekapcsolva():
        return None
    b = _bizonyitek(munka, RESZTVEVO, TELJES if teljes else RESZLEGES, ATMENT if kesz else BUKOTT, nev, nev,
                    exit_code=0 if kesz else 1, kimenet=eredmeny)
    return _tar(tar).rogzit(b)


def szerkesztve(munka: str, utak: Iterable[str] = (), *, tar=None) -> dict | None:
    """A munka megváltozott (kód, dokumentum): az eddigi bizonyíték elavul (a Hermes `mark_workspace_edited`-je)."""
    if not bekapcsolva():
        return None
    return _biztos(_tar(tar).szerkesztve, str(munka), list(utak))


def allapot(munka: str, *, tar=None) -> dict:
    """A munka igazolási állapota (a Hermes `verification_status`-a). Sosem dob: a tár hibája „igazolatlan”."""
    if not bekapcsolva():
        return {"status": "disabled", "minosites": MINOSITES["ki"], "munka": munka, "evidence": None}
    try:
        ev, szerk, utak = _tar(tar).esemenyek(str(munka))
    except Exception as e:  # noqa: BLE001
        logger.warning("bizonyiteknaplo: az állapot nem olvasható (%s): %s", munka, e)
        ev, szerk, utak = [], None, []
    return allapot_szamol(ev, szerk, munka=str(munka), utak=utak)


def ment(puffer: MemNaplo, *, tar=None, hatterben: bool = False) -> int:
    """Egy futás pufferének bizonyítékai egyben a tárba (egy tranzakció). `hatterben`: külön szálon (a hurok ne
    várjon a PG-re). Sosem dob."""
    bs = puffer.mind() if puffer is not None else []
    if not bs:
        return 0
    cel = _tar(tar)
    if cel is puffer:
        return len(bs)

    def _ir():
        _biztos(cel.rogzit_sok, bs)
    if hatterben and isinstance(cel, PgNaplo):
        threading.Thread(target=_ir, name="bizonyiteknaplo-ment", daemon=True).start()
    else:
        _ir()
    return len(bs)


# ══ 5. A KÉSZ-KAPU (a munkasor horga) ════════════════════════════════════════════════════════════════════════════

def munka_kulcs(feladat) -> str:
    """A munka kulcsa: szöveg → maga; szótár → `munka`, különben `munkasor:<id|kulcs>`; objektum → `munkasor:<id>`."""
    if isinstance(feladat, str):
        return feladat
    if isinstance(feladat, dict):
        if feladat.get("munka"):
            return str(feladat["munka"])
        return f"munkasor:{feladat.get('id') or feladat.get('kulcs') or '?'}"
    return f"munkasor:{getattr(feladat, 'id', None) or getattr(feladat, 'kulcs', '?')}"


def _jellemzo(feladat, kulcs: str, alap=None):
    if isinstance(feladat, dict):
        return feladat.get(kulcs, alap)
    return getattr(feladat, kulcs, alap)


def _egy_bizonyitek(munka: str, x, ellenorzo, kihagyva: list[str], tar) -> None:
    if isinstance(x, dict) and x.get("parancs") is not None and x.get("exit_code") is not None:
        r = rogzit_parancs(munka, str(x["parancs"]), int(x["exit_code"]), str(x.get("kimenet") or ""),
                           ellenorzo_parancsok=x.get("ellenorzo_parancsok") or ellenorzo,
                           pipeline_status=x.get("pipeline_status"), tar=tar)
        if r is None:
            kihagyva.append(f"`{str(x['parancs'])[:80]}`: nem ellenőrző parancs, vagy a saját kilépési kódja "
                            f"nem olvasható")
        return
    if isinstance(x, dict) and isinstance(x.get("teszt"), dict):
        t = x["teszt"]
        rogzit_teszt(munka, bool(t.get("ok")), parancs=str(t.get("parancs") or "teszt"), osszes=t.get("osszes"),
                     bukott=t.get("bukott"), celzott=bool(t.get("celzott")), kimenet=str(t.get("kimenet") or ""),
                     tar=tar)
        return
    if isinstance(x, dict) and x.get("eszkoz"):
        rogzit_eszkoz(munka, str(x["eszkoz"]), x.get("eredmeny"), x.get("args"), tar=tar)
        return
    if isinstance(x, dict) and x.get("termek"):
        rogzit_termek(munka, str(x["termek"]), str(x.get("hivatkozas") or x.get("link") or ""),
                      teljes=bool(x.get("teljes")), tar=tar)
        return
    kihagyva.append("a modell állítása nem bizonyíték (csak a futtató által látott kimenet számít)")


def kesz_kapu(feladat, bizonyitek=None, *, tar=None) -> tuple[bool, str]:
    """A „kész” csak igazolással megy át. → (ok, indok). Sosem dob; a saját hibája zárt (False).

    `feladat`: a kártya (szöveg-kulcs, szótár vagy objektum; lásd `munka_kulcs`). Opcionális mezői:
    `ellenorzo_parancsok` (a projekt ellenőrző parancsai), `elvart_hatokor="teljes"` (csak a teljes ellenőrzés nyit).
    `bizonyitek`: a futtató által látott kimenet(ek) — lásd a modul leírását. A napló korábbi bizonyítékai is
    számítanak (a munka kulcsán)."""
    if not bekapcsolva():
        return True, MINOSITES["ki"]
    try:
        munka = munka_kulcs(feladat)
        ellenorzo = _jellemzo(feladat, "ellenorzo_parancsok")
        kihagyva: list[str] = []
        elemek = bizonyitek if isinstance(bizonyitek, (list, tuple)) else ([bizonyitek] if bizonyitek else [])
        for x in elemek:
            _egy_bizonyitek(munka, x, ellenorzo, kihagyva, tar)
        a = allapot(munka, tar=tar)
        teljes_kell = str(_jellemzo(feladat, "elvart_hatokor") or "").lower() in ("teljes", "full")
        megj = ("; kihagyva: " + "; ".join(dict.fromkeys(kihagyva))) if kihagyva else ""
        if a.get("status") == "passed" and (not teljes_kell or a.get("hatokor") == TELJES):
            return True, szoveg(a) + megj
        if a.get("status") == "passed":
            return False, (f"{szoveg(a)} — ehhez a feladathoz a TELJES ellenőrzés kell (a részellenőrzés nem "
                           f"„minden zöld”){megj}")
        nsz = nem_szamitott(munka, ota=(a.get("evidence") or {}).get("ido"))
        figy = (f"; a legutóbbi ellenőrzés (`{nsz[:120]}`) nem számított: a héj elrejtette a saját kilépési kódját — "
                f"futtasd közvetlenül") if nsz else ""
        return False, f"nincs igazolva — {szoveg(a)}{figy}{megj}"
    except Exception as e:  # noqa: BLE001 — zárt hibázás: a kapu hibája nem enged át
        logger.error("bizonyiteknaplo: a kész-kapu hibával (zárt): %s", e, exc_info=True)
        return False, f"a kész-kapu hibája (zárt hibázás): {type(e).__name__}: {str(e)[:200]}"
