"""TANULÓ (2026-11-29) — a Bridge a saját nyomaiból tanul: melyik kéréshez melyik modellszint KELL, és melyik ELÉG.

HONNAN
------
Az OpenJarvis (Stanford, Apache-2.0) tanuló hurkából három dolgot veszünk át, a Bridge-re szabva:
  1. tanult modellválasztó (`learning/routing/learned_router.py`) — ott: osztályonként a legjobb sikerarányú
     modell. ITT szigorúbb: a kézi tábla (`llm_kapu.SZINT_TABLA`) marad az alap, és a tanuló csak BIZONYÍTÉKKAL tér
     el tőle, mindkét irányban:
       FEL  — ha a tábla szintje az osztályban mérten rossz (a minőség az első: „a minőségből soha nem adunk lejjebb”);
       LE   — ha egy olcsóbb szint mérten ugyanolyan jó (Wilson-alsó határ, nem átlag: kevés mintából nem dönt).
  2. elfogadó kapu (`learning/spec_search/gate/regression.py`, GateOK) — `kapu_ok`: egy változtatás (prompt, eszköz,
     szint) csak akkor marad, ha a célklaszteren javít, és máshol nem ront a tűrésnél többet. A Faber és a prompt-
     hangolás ezt hívja, mielőtt jóváhagyást kér.
  3. eljárás-felfedezés (`learning/agents/skill_discovery.py`) — `eljaras_jeloltek`: a sikeres körökben ismétlődő
     eszközsorok. Ezekből lesz megtanult eljárás (`eljaras.py`).

ÜZEMMÓD (`TANULO_MOD`)
----------------------
  ki      — a tanuló nem szól bele (a tábla dönt);
  arnyek  — ALAP: a tábla dönt, a tanuló csak naplózza és jelenti, mit tenne és mennyit érne (a Kommandant ebből dönt);
  el      — a tanuló javaslata érvényes (a védett osztályok lefelé soha nem mennek).
Felfedezés (`TANULO_FELFEDEZES`, százalék, alap 0): a nem védett körök ekkora részét egy szinttel lejjebb futtatja,
hogy legyen mérés az olcsóbb szintről. Alapból KI: gyengébb modellt próbára is csak a Kommandant döntésére küldünk.

A tábla éjjel frissül (`frissit`), és a kulcs–érték tárban él (`pgtar.kv`, kulcs: `tanulo_tabla`).
"""
from __future__ import annotations

import logging
import math
import os
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field

import nyom as _nyom
import pgtar

logger = logging.getLogger("tanulo")

SZINTEK = _nyom.SZINTEK
TABLA_KULCS = "tanulo_tabla"

MIN_MINTA = 20          # ennyi minősített kör alatt egy szintről nincs ítélet
ABS_MIN = 0.80          # lefelé csak akkor, ha az olcsóbb szint alsó határa legalább ennyi
TURES = 0.03            # az olcsóbb szint alsó határa legfeljebb ennyivel maradhat a tábla szintjének aránya alatt
ROSSZ = 0.60            # ha a tábla szintjének FELSŐ határa ez alatt van, a szint az osztályban mérten rossz
FEL_KULONBSEG = 0.10    # felfelé akkor, ha a magasabb szint ennyivel jobb (vagy még nincs róla mérés)
Z = 1.645               # egyoldali 95%
ABLAK_NAP = 45          # a tábla az utolsó ennyi nap nyomaiból készül (a modellek és a promptok változnak)

#: Ezek az osztályok lefelé SOHA nem mennek (a Kommandant kimondott döntései: stratégiai mód Opus, a Nachtschicht
#: terve Opus, tanácskérésnél „a minőség a lényeg, nem a fél cent”, és 11-30: a Leutnant és a Coordinator Sonnettel
#: dolgozik).
VEDETT_CSALAD = ("strategiai", "nachtschicht", "leutnant", "coordinator")
VEDETT_JELLEG = ("tanacs",)

#: A szint neve a Kommandantnak szóló szövegben (a kulcs ékezet nélküli, a jelentés ékezetes, névelővel).
SZINT_NEV = {"olcso": "olcsó", "kozep": "közép", "okos": "okos"}
#: A mód neve a jelentésben (a kapcsoló értéke ékezet nélkül van: TANULO_MOD=ki|arnyek|el).
MOD_NEV = {"ki": "kikapcsolva", "arnyek": "árnyék", "el": "éles"}


def mod_nev() -> str:
    return MOD_NEV.get(mod(), mod())


def _sz(szint: str) -> str:
    """„az okos”, „a közép”, „az olcsó” — névelővel, ékezettel (ismeretlen szint változatlanul)."""
    nev = SZINT_NEV.get(szint, szint)
    return ("az " if nev[:1].lower() in "aáeéiíoóöőuúüű" else "a ") + nev


#: Ha egy szintről nincs költségmérés, ezzel az aránnyal becsülünk (olcsó : közép : okos).
AR_ARANY = {"olcso": 1.0, "kozep": 3.0, "okos": 5.0}


def mod() -> str:
    m = (os.environ.get("TANULO_MOD") or "arnyek").strip().lower()
    return m if m in ("ki", "arnyek", "el") else "arnyek"


def felfedezes_szazalek() -> int:
    try:
        return max(0, min(25, int(os.environ.get("TANULO_FELFEDEZES") or 0)))
    except ValueError:
        return 0


def vedett(osztaly: str) -> bool:
    csalad, _, jelleg = osztaly.partition("|")
    return csalad in VEDETT_CSALAD or jelleg in VEDETT_JELLEG


# ══ 1. STATISZTIKA ══════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Stat:
    n: int = 0
    siker: float = 0.0      # a `Nyom.siker()` összege (0..1 súlyok)
    usd: float = 0.0

    @property
    def arany(self) -> float:
        return self.siker / self.n if self.n else 0.0

    @property
    def atlag_usd(self) -> float:
        return self.usd / self.n if self.n else 0.0


def wilson(siker: float, n: int, z: float = Z) -> tuple[float, float]:
    """A sikerarány (alsó, felső) Wilson-határa. Kevés mintánál széles: ezért nem dönt a tanuló pár esetből."""
    if n <= 0:
        return 0.0, 1.0
    p = min(1.0, max(0.0, siker / n))
    nev = 1 + z * z / n
    kozep = (p + z * z / (2 * n)) / nev
    fel = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / nev
    return max(0.0, kozep - fel), min(1.0, kozep + fel)


def osszesit(nyomok) -> dict[str, dict[str, Stat]]:
    """osztály → szint → Stat. Csak a minősített (siker() nem None), ismert szintű nyomok számítanak."""
    ki: dict[str, dict[str, Stat]] = defaultdict(lambda: defaultdict(Stat))
    for n in nyomok:
        s = n.siker()
        if s is None or n.szint not in SZINTEK or not n.osztaly:
            continue
        st = ki[n.osztaly][n.szint]
        st.n += 1
        st.siker += s
        st.usd += n.usd
    return {o: dict(sz) for o, sz in ki.items()}


# ══ 2. DÖNTÉS OSZTÁLYONKÉNT ═════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Dontes:
    osztaly: str
    tabla_szint: str
    javasolt: str
    irany: str = "marad"            # marad | le | fel | fel_proba
    indok: str = ""
    megtakaritas_usd: float = 0.0   # hívásonként; felfelé negatív (többe kerül)
    bizonyitek: dict = field(default_factory=dict)


def _becsult_usd(stat: dict[str, Stat], szint: str, viszonyitas: str) -> float:
    """A szint átlagos körköltsége: mérésből, vagy a viszonyítási szint méréséből az `AR_ARANY` szerint."""
    if stat.get(szint) and stat[szint].n:
        return stat[szint].atlag_usd
    alap = stat.get(viszonyitas)
    if alap and alap.n:
        return alap.atlag_usd * AR_ARANY[szint] / AR_ARANY[viszonyitas]
    return 0.0


def dont(osztaly: str, stat: dict[str, Stat], tabla_szint: str) -> Dontes:
    """Egy osztály ítélete a tábla szintjéhez képest. A sorrend: előbb a minőség (FEL), csak utána az ár (LE)."""
    d = Dontes(osztaly=osztaly, tabla_szint=tabla_szint, javasolt=tabla_szint,
               bizonyitek={sz: {"n": st.n, "arany": round(st.arany, 3), "usd": round(st.atlag_usd, 5)}
                           for sz, st in stat.items()})
    if tabla_szint not in SZINTEK:
        d.indok = "ismeretlen táblaszint"
        return d
    i = SZINTEK.index(tabla_szint)
    t = stat.get(tabla_szint) or Stat()
    t_also, t_felso = wilson(t.siker, t.n)

    # FEL: a tábla szintje mérten rossz
    if t.n >= MIN_MINTA and t_felso < ROSSZ and i + 1 < len(SZINTEK):
        fel = SZINTEK[i + 1]
        f = stat.get(fel) or Stat()
        if f.n < MIN_MINTA:
            d.javasolt, d.irany = fel, "fel_proba"
            d.indok = (f"{_sz(tabla_szint)} szint itt mérten rossz ({t.arany:.0%}, n={t.n}); {_sz(fel)} szintről még nincs "
                       f"elég mérés — próbára fel")
        elif f.arany - t.arany >= FEL_KULONBSEG:
            d.javasolt, d.irany = fel, "fel"
            d.indok = f"{_sz(fel)} szint {f.arany:.0%} (n={f.n}), {_sz(tabla_szint)} {t.arany:.0%} (n={t.n})"
        else:
            d.indok = (f"{_sz(tabla_szint)} szint rossz ({t.arany:.0%}), de {_sz(fel)} sem jobb ({f.arany:.0%}): nem a modell "
                       f"a szűk keresztmetszet (eszköz? prompt?)")
        if d.javasolt != tabla_szint:
            d.megtakaritas_usd = round(_becsult_usd(stat, tabla_szint, tabla_szint)
                                       - _becsult_usd(stat, d.javasolt, tabla_szint), 5)
        return d

    # LE: egy olcsóbb szint mérten ugyanolyan jó (a legolcsóbbtól felfelé nézzük)
    if vedett(osztaly):
        d.indok = "védett osztály: lefelé nem megy"
        return d
    cel = max(ABS_MIN, (t.arany - TURES) if t.n >= MIN_MINTA else ABS_MIN + 0.05)
    for j in range(i):
        o = stat.get(SZINTEK[j]) or Stat()
        if o.n < MIN_MINTA:
            continue
        o_also, _ = wilson(o.siker, o.n)
        if o_also >= cel:
            d.javasolt, d.irany = SZINTEK[j], "le"
            d.megtakaritas_usd = round(_becsult_usd(stat, tabla_szint, SZINTEK[j])
                                       - _becsult_usd(stat, SZINTEK[j], SZINTEK[j]), 5)
            d.indok = (f"{_sz(SZINTEK[j])} szint alsó határa {o_also:.0%} (n={o.n}), a mérce {cel:.0%}"
                       + (f"; {_sz(tabla_szint)} {t.arany:.0%} (n={t.n})" if t.n else ""))
            return d
    d.indok = "nincs elég bizonyíték az eltérésre"
    return d


# ══ 3. A TÁBLA ══════════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Tabla:
    keszult: float = 0.0
    nyomok: int = 0
    dontesek: dict[str, Dontes] = field(default_factory=dict)   # osztály → Dontes (a KÉSZÍTÉSKORI táblaszintre)

    def szotar(self) -> dict:
        return {"keszult": self.keszult, "nyomok": self.nyomok,
                "dontesek": {o: asdict(d) for o, d in self.dontesek.items()}}

    @classmethod
    def szotarbol(cls, d: dict | None) -> "Tabla":
        if not d:
            return cls()
        return cls(keszult=d.get("keszult", 0.0), nyomok=d.get("nyomok", 0),
                   dontesek={o: Dontes(**v) for o, v in (d.get("dontesek") or {}).items()})


def tabla_keszit(nyomok, *, most: float | None = None) -> Tabla:
    """A nyomokból tábla. A tábla szintje osztályonként a nyomokon LEGGYAKORIBB `tabla_szint` (ezt mondta a kézi tábla)."""
    nyomok = list(nyomok)
    stat = osszesit(nyomok)
    tabla_szint: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for n in nyomok:
        if n.osztaly and (n.tabla_szint or n.szint) in SZINTEK and not n.jelek.get("felfedezes"):
            tabla_szint[n.osztaly][n.tabla_szint or n.szint] += 1
    t = Tabla(keszult=most or time.time(), nyomok=len(nyomok))
    for osztaly, szintek in stat.items():
        gyakori = tabla_szint.get(osztaly)
        if not gyakori:
            continue
        alap = max(gyakori.items(), key=lambda kv: kv[1])[0]
        t.dontesek[osztaly] = dont(osztaly, szintek, alap)
    return t


_GYORSTAR: dict = {"tabla": None, "olvasva": 0.0}
GYORSTAR_S = 300


def tabla(tar=None, *, most: float | None = None) -> Tabla:
    most = most or time.time()
    if tar is None and _GYORSTAR["tabla"] is not None and most - _GYORSTAR["olvasva"] < GYORSTAR_S:
        return _GYORSTAR["tabla"]
    try:
        t = Tabla.szotarbol((tar or pgtar.kv()).olvas(TABLA_KULCS))
    except Exception as e:
        logger.warning("tanulo: a tábla nem olvasható (%s) — a kézi tábla dönt", e)
        t = Tabla()
    if tar is None:
        _GYORSTAR.update(tabla=t, olvasva=most)
    return t


def frissit(nyomtar=None, tar=None, *, most: float | None = None) -> Tabla:
    """Az éjszakai lépés: az utolsó `ABLAK_NAP` nap nyomaiból új tábla, elmentve. A cron hívja naponta egyszer."""
    most = most or time.time()
    nyomok = (nyomtar or _nyom.nyomtar()).listaz(tol=most - ABLAK_NAP * 86400)
    t = tabla_keszit(nyomok, most=most)
    (tar or pgtar.kv()).ir(TABLA_KULCS, t.szotar())
    _GYORSTAR.update(tabla=None, olvasva=0.0)
    return t


# ══ 4. FUTÁSIDEJŰ DÖNTÉS (a kapu hívja a kézi tábla UTÁN) ═══════════════════════════════════════════════════════

def szint(osztaly: str, tabla_szint: str, *, kor_id: str = "", t: Tabla | None = None) -> tuple[str, str]:
    """`(szint, megjegyzés)`. A megjegyzés üres, ha a tanuló nem szólt bele. Hibánál MINDIG a tábla szintje jön vissza.

    A tárolt döntés csak akkor érvényes, ha ugyanarra a táblaszintre készült (ha a kézi tábla közben változott, a
    régi ítélet nem vihető át). ŐR (11-29): a tárolt döntést nem hisszük el vakon — ismeretlen szintre nem megyünk, és
    védett osztály (`vedett`) a táblaszint alá SOHA, akkor sem, ha a tárolt tábla (kézzel, hibásan) így szól; ilyenkor
    a táblaszint jön vissza, figyelmeztetéssel a naplóban (árnyékban sem jelentünk be ilyen „javaslatot”).
    """
    try:
        m = mod()
        if m == "ki" or tabla_szint not in SZINTEK:
            return tabla_szint, ""
        d = (t or tabla()).dontesek.get(osztaly)
        if d is not None and d.tabla_szint == tabla_szint and d.javasolt != tabla_szint:
            if d.javasolt not in SZINTEK:
                logger.warning("tanulo: a(z) %s tárolt döntése ismeretlen szintre mutat (%r) — a táblaszint (%s) marad",
                               osztaly, d.javasolt, tabla_szint)
                return tabla_szint, ""
            if vedett(osztaly) and SZINTEK.index(d.javasolt) < SZINTEK.index(tabla_szint):
                logger.warning("tanulo: VÉDETT osztály (%s) — a tárolt döntés lefelé vinné (%s → %s, %s); a táblaszint "
                               "marad", osztaly, tabla_szint, d.javasolt, d.irany)
                return tabla_szint, ""
            if m == "el":
                return d.javasolt, f"tanulo:{d.irany}({d.indok})"
            return tabla_szint, f"tanulo-arnyek:{d.irany}->{d.javasolt}"
        szazalek = felfedezes_szazalek()
        i = SZINTEK.index(tabla_szint)
        if (m == "el" and szazalek and i > 0 and kor_id and not vedett(osztaly)
                and _nyom.stabil_szazalek(kor_id) < szazalek):
            _nyom.jel("felfedezes", SZINTEK[i - 1])
            return SZINTEK[i - 1], f"tanulo:felfedezes({szazalek}%)"
        return tabla_szint, ""
    except Exception as e:
        logger.warning("tanulo.szint: %s — a kézi tábla dönt", e)
        return tabla_szint, ""


# ══ 5. JELENTÉS (a Kommandantnak: ebből dönt az élesítésről) ════════════════════════════════════════════════════

def jelentes(t: Tabla, *, havi_korok: dict[str, int] | None = None) -> str:
    """Rövid, kijelentő jelentés. `havi_korok`: osztály → havi körszám, ha van; ebből lesz havi megtakarítás."""
    elteres = [d for d in t.dontesek.values() if d.javasolt != d.tabla_szint]
    if not t.dontesek:
        return "Tanuló: még nincs elég nyom."
    sorok = [f"Tanuló ({mod_nev()}): {t.nyomok} nyom, {len(t.dontesek)} osztály, {len(elteres)} eltérés a kézi táblától."]
    for d in sorok_rendez(elteres):
        havi = (havi_korok or {}).get(d.osztaly)
        penz = (f" Havi hatás: {d.megtakaritas_usd * havi:+.2f} USD." if havi and d.megtakaritas_usd else
                (f" Körönként {d.megtakaritas_usd:+.4f} USD." if d.megtakaritas_usd else ""))
        nyil = {"le": "↓", "fel": "↑", "fel_proba": "↑?"}.get(d.irany, "·")
        sorok.append(f"{nyil} {d.osztaly}: {SZINT_NEV.get(d.tabla_szint, d.tabla_szint)} → "
                     f"{SZINT_NEV.get(d.javasolt, d.javasolt)}. {d.indok[:1].upper() + d.indok[1:]}.{penz}")
    gyanus = [d for d in t.dontesek.values() if d.javasolt == d.tabla_szint and "szűk keresztmetszet" in d.indok]
    for d in gyanus:
        sorok.append(f"⚠ {d.osztaly}: {d.indok}.")
    return "\n".join(sorok)


def sorok_rendez(dontesek):
    rang = {"fel": 0, "fel_proba": 1, "le": 2}
    return sorted(dontesek, key=lambda d: (rang.get(d.irany, 3), -abs(d.megtakaritas_usd)))


# ══ 6. ELFOGADÓ KAPU (GateOK) ═══════════════════════════════════════════════════════════════════════════════════

@dataclass
class KapuItelet:
    ok: bool
    indok: str
    javulas: float = 0.0
    romlott: dict[str, float] = field(default_factory=dict)


def kapu_ok(elotte: dict[str, float], utana: dict[str, float], cel: str, *, min_javulas: float = 0.02,
            max_romlas: float = 0.05) -> KapuItelet:
    """Egy változtatás csak akkor marad, ha a `cel` klaszteren legalább `min_javulas`-t javít, és SEMELYIK másik
    klaszter nem romlik `max_romlas`-nál többet. `elotte` / `utana`: klaszter → pont (0..1) ugyanazon a félretett
    próbakészleten. Ami az `utana`-ból hiányzik, az 0-nak számít (egy eltűnt klaszter romlás, nem semleges)."""
    if cel not in elotte:
        return KapuItelet(False, f"a célklaszter ({cel}) nincs az előtte-mérésben")
    javulas = utana.get(cel, 0.0) - elotte[cel]
    romlott = {k: round(utana.get(k, 0.0) - v, 4) for k, v in elotte.items()
               if k != cel and utana.get(k, 0.0) - v < -max_romlas}
    if romlott:
        return KapuItelet(False, "máshol ront: " + ", ".join(f"{k} {v:+.2f}" for k, v in sorted(romlott.items())),
                          round(javulas, 4), romlott)
    if javulas < min_javulas:
        return KapuItelet(False, f"a célon nem javít eleget ({javulas:+.3f}, a mérce {min_javulas:+.3f})",
                          round(javulas, 4))
    return KapuItelet(True, f"a célon {javulas:+.3f}, máshol nincs {max_romlas:.2f}-nál nagyobb romlás",
                      round(javulas, 4))


def klaszter_pontok(nyomok) -> dict[str, float]:
    """osztály → átlagos siker a nyomokból: a `kapu_ok` bemenete, ha a próbakészlet nyomként futott le."""
    stat = osszesit(nyomok)
    ki = {}
    for osztaly, szintek in stat.items():
        n = sum(s.n for s in szintek.values())
        ki[osztaly] = round(sum(s.siker for s in szintek.values()) / n, 4) if n else 0.0
    return ki


# ══ 7. ELJÁRÁS-FELFEDEZÉS: ismétlődő, sikeres eszközsorok ═══════════════════════════════════════════════════════

@dataclass
class EljarasJelolt:
    eszkozsor: tuple[str, ...]
    gyakorisag: int
    atlag_siker: float
    osztalyok: list[str]
    peldak: list[str]       # legfeljebb 3 kérés, ahol előfordult


def eljaras_jeloltek(nyomok, *, min_gyakorisag: int = 3, min_hossz: int = 2, max_hossz: int = 5,
                     min_siker: float = 0.7, lefedes: float = 0.8) -> list[EljarasJelolt]:
    """A körökben ismétlődő, összefüggő eszközsorok, amelyek jó kimenetellel jártak.

    Az OpenJarvis változatához képest: (1) körönként egy sor csak egyszer számít (egy hurok ne fújja fel);
    (2) a rövidebb sor kiesik, ha egy hosszabb, őt tartalmazó sor a gyakoriságának legalább `lefedes` részét adja
    (különben a „keres → olvas → ír” mellett a „keres → olvas” és az „olvas → ír” is külön jelölt lenne);
    (3) az egyetlen eszköz ismétlése (keres → keres) nem eljárás.
    """
    adat: dict[tuple[str, ...], list] = defaultdict(list)
    for n in nyomok:
        s = n.siker()
        sor = list(n.eszkozok)
        if s is None or len(sor) < min_hossz:
            continue
        latott = set()
        for hossz in range(min_hossz, min(max_hossz, len(sor)) + 1):
            for i in range(len(sor) - hossz + 1):
                resz = tuple(sor[i:i + hossz])
                if len(set(resz)) < 2 or resz in latott:
                    continue
                latott.add(resz)
                adat[resz].append((s, n.osztaly, n.kerdes))
    jeloltek = {}
    for resz, esetek in adat.items():
        atlag = sum(e[0] for e in esetek) / len(esetek)
        if len(esetek) >= min_gyakorisag and atlag >= min_siker:
            jeloltek[resz] = EljarasJelolt(resz, len(esetek), round(atlag, 3),
                                           sorted({e[1] for e in esetek if e[1]}), [e[2] for e in esetek[:3]])

    def tartalmazza(hosszu: tuple, rovid: tuple) -> bool:
        return any(hosszu[i:i + len(rovid)] == rovid for i in range(len(hosszu) - len(rovid) + 1))

    marad = [j for resz, j in jeloltek.items()
             if not any(len(h) > len(resz) and tartalmazza(h, resz) and jh.gyakorisag >= lefedes * j.gyakorisag
                        for h, jh in jeloltek.items())]
    return sorted(marad, key=lambda j: (-j.gyakorisag * j.atlag_siker, -len(j.eszkozsor)))
