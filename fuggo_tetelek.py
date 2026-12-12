"""FÜGGŐ TÉTELEK (2026-12-12) — AMI A KOMMANDANT DÖNTÉSÉRE VÁR: egy gyűjtő, egy számozás, egy döntési út.

MIÉRT
-----
A Kommandant (12-12, a ChatGPT „dots” összevetése után): egy helyen lássa, mi vár rá, egyértelmű jóváhagyással. Eddig a
döntésre váró tételek öt helyen éltek (a munkapad tervezetei és Faber-kártyái, a hívás-tervezetek, a feladat-főkönyv
kérdései, a Pyramid-viták), mindegyik a saját azonosítójával (#12, #F7, Faber #43, Hívás #5). Ez a modul az EGYETLEN
forrás arra, hogy „mi vár rád”: a kabin Áttekintés nézete ebből rajzol, és egy későbbi lépés (NEM ez — a Telegram-út és
a jóváhagyási szemantika érintetlen) ebből dönti el, hogy egy puszta „mehet” melyik tételre vonatkozik: ha pontosan egy
vár, arra; különben visszakérdez a számokkal.

HOGYAN
------
1. GYŰJTÉS (`gyujt`): forrásonként egy tiszta illesztő (`*_fuggo`) a meglévő modul adatából; egy forrás bukása (kivétel,
   időtúllépés) nem viszi el a többit — a bukott forrás kimondva (`Gyujtes.forrasok`, „ez a forrás most nem elérhető”).
   Az átnyúló tények: a hívás-tervezet kapu-javaslata a hívás tételébe olvad (nem áll kétszer), a kártyás Faber-kérelem a
   kártyán dől el (a Faber-sor tétele ekkor kimarad).
2. SZÁMOZÁS (`SzamTar`): egy GLOBÁLIS, soha újra nem osztott sorszám („R12”) Postgresben (`fuggo_szam`, a `pgtar`-on;
   DSN nélkül és teszt alatt memória-tár, kimondva: `tartos` hamis). A szám egy DÖNTÉSI ALKALOMÉ, nem a forrás-
   tételé: a kulcs a forrás + azonosító + a döntési kör jele (a Faber új [Mehet]-kártyája, a feladat új kérdése, a hívás
   új kapu-javaslata új számot kap). Így egy régi üzenetben látott „R5” soha nem mutathat egy újabb, más tartalmú
   döntésre — a „mehet R5” vagy a kért tételre hat, vagy semmire. A szám a gyűjtéskor születik, a régebbi tétel kisebbet
   kap. Ha a számtár nem érhető el, a tételek szám nélkül jönnek (`Gyujtes.szamozas` = "nem elérhető"): a számos
   „mehet” ilyenkor nem dönthet.
3. DÖNTÉS (`dont`): a szám → friss gyűjtés (még vár-e?) → a tétel saját leírója (`Dontes`) → a MEGLÉVŐ függvény:
      draft_dont      → `server._ui_draft_dont` (a kabin `/api/ui/draft/dont` útja: kapu, X-poszt, HOG, naptár…)
      signal_dont     → `signal_kuld.dont` (a `/api/ui/signal/dont` útja)
      (Faber [Mehet] / Mégse: NINCS Python-oldali út — a Faber jóváhagyási útja alkotmányos, védett
       (`faber_alkotmany`); a kabin gombja a meglévő `/api/ui/faber/dont`-ra megy, mint a munkapadé, a `dont` pedig
       kimondja, hogy ez a kártyán dől el)
      hivas_torol     → a `hivas` eszköz `torol` művelete (`hivas_utemezo.eszkoz`)
      fokonyv_valasz  → `feladat_fokonyv.kabin_valasz` („igen” / „nem” a feladat kérdésére)
      fokonyv_leallit → `feladat_fokonyv.leallit`
   A leíró egyben a kabin gombja (`ut`, `body`): a kabin és a későbbi szóbeli döntés UGYANAZT hívja.

A TÉTEL (`FuggoTetel`): `szam`, `jel` („R12”), `fajta`, `forras` (a tár: action_drafts | hivas_terv | faber_kapu |
faber_sor | feladat | discussions), `forras_id`, `cim`, `letrehozva`, `jovahagy` / `elutasit` (a leíró, vagy None, ha
ilyen döntés innen nincs), `valasztasok` (több jelölt: mindegyik egy jóváhagyás), `egy_szoval` (egy „igen” eldöntheti-e:
van Python-oldali jóváhagyás, nincs választás és nem nyilvános poszt), `egyeb` (a többi gomb: törlés, válasz,
megnyitás).

MIT AD
------
* `gyujt(deps_vagy_get_db, chat_id=None)` [async] → `Gyujtes` (lista a tételekkel; `.forrasok`, `.szamozas`)
* `dont(szam, dontes, deps, *, jelolt=None, ki="kabin")` [async] → {"ok", "uzenet", …} | {"hiba"}
* `muvelet(...)` — egy gomb / döntés-leíró (a kabin Áttekintése is ezt használja); `hivas_torol(kid, get_db)`
* `SzamTar`: `PgSzamTar` | `MemSzamTar`; `szamtar()` / `beallit_szamtar()`
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import types
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

import pgtar

logger = logging.getLogger("fuggo_tetelek")

JEL_ELOTAG = "R"
FORRAS_IDOKORLAT_S = 6.0
CIM_MAX, RESZLET_MAX = 140, 320
NEM_ELERHETO = "ez a forrás most nem elérhető"

UT_DRAFT = "/api/ui/draft/dont"
UT_SIGNAL = "/api/ui/signal/dont"
UT_FABER = "/api/ui/faber/dont"
UT_FK_VALASZ = "/api/ui/fokonyv/valasz"
UT_FK_LEALLIT = "/api/ui/fokonyv/leallit"
UT_HIVAS_TOROL = "/api/ui/attekintes/hivas/torol"

DRAFT_FORRAS_NEV = {"irattar": "Irattár", "ful": "Fül", "kozles-figyelo": "Közlés-figyelő", "feldwebel": "Claus"}
SZEREP_NEV = {"feldwebel": "Claus", "leutnant": "Leutnant", "coordinator": "Coordinator", "elokeszites": "Előkészítés"}
#: a feladat kérdései, amelyekre egy „igen” / „nem” a válasz (a főkönyv `valasz_fogad` így érti őket)
IGEN_NEM_KERDES = ("koltes", "lepes", "kifele", "hiba")
PYRAMID_VAR = {"var_ra": "vár rád", "parancsra_var": "döntésre vár"}


# ══ 1. APRÓSÁGOK ══════════════════════════════════════════════════════════════════════════════════════════════════

def _egysor(s) -> str:
    return " ".join(str(s or "").split())


def _rovid(s, n: int) -> str:
    s = _egysor(s)
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def iso(v) -> str | None:
    """Időpont ISO-8601 alakban (UTC): epoch-szám, datetime vagy már szöveg. Üres / rossz → None."""
    if v in (None, "", 0):
        return None
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    if isinstance(v, (int, float)):
        try:
            return datetime.fromtimestamp(float(v), tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    s = str(v).strip()
    return s or None


def muvelet(fajta: str, cimke: str, *, ut: str | None = None, body: dict | None = None, fv: str | None = None,
            args: dict | None = None, megerosit: str | None = None, fo: bool = False, vesz: bool = False,
            nezet: dict | None = None, siker: str | None = None) -> dict:
    """Egy gomb — és ha döntés, a döntés leírója. `fajta`: jovahagy | elvet | torol | leallit | kikapcsol | valasz |
    megnyit. A kabin a `ut`-ra küldi a `body`-t; a Python-oldali döntés (`dont`) az `fv`-t hívja az `args`-szal (a
    kettő ugyanaz az út). `megerosit`: a kliens előbb ezt kérdezi (helyben, „Mégse”-vel). `fo`: elsődleges (arany),
    `vesz`: romboló. `nezet`: a `megnyit` célja a kabinban."""
    m = {"fajta": fajta, "cimke": cimke, "fo": fo, "vesz": vesz}
    if ut:
        m.update(ut=ut, body=dict(body or {}))
    if fv:
        m.update(fv=fv, args=dict(args if args is not None else body or {}))
    if megerosit:
        m["megerosit"] = megerosit
    if nezet:
        m["nezet"] = dict(nezet)
    if siker:
        m["siker"] = siker
    return m


@dataclass
class FuggoTetel:
    """Egy döntésre váró tétel. `kulcs` = a számozás kulcsa (forrás + azonosító + a döntési kör jele)."""
    kulcs: str
    fajta: str
    fajta_nev: str
    forras: str
    forras_id: str
    cim: str
    letrehozva: str | None = None
    reszlet: str = ""
    mikor: str | None = None
    mikor_cimke: str = ""
    gazda: str = ""
    allapot: str = "rád vár"
    jovahagy: dict | None = None
    elutasit: dict | None = None
    valasztasok: list = field(default_factory=list)
    egyeb: list = field(default_factory=list)
    nyilvanos: bool = False
    chat: str | None = None
    extra: dict = field(default_factory=dict)
    szam: int | None = None

    @property
    def jel(self) -> str:
        return f"{JEL_ELOTAG}{self.szam}" if self.szam is not None else ""

    @property
    def egy_szoval(self) -> bool:
        """Eldöntheti-e egy puszta „igen” / „mehet”: van Python-oldali jóváhagyás (a Faber kártyáján nincs), nincs
        jelölt-választás, és nem nyilvános poszt (az X-posztnál a kabin is külön megerősítést kér)."""
        return (self.jovahagy is not None and bool(self.jovahagy.get("fv")) and not self.valasztasok
                and not self.nyilvanos)

    def kifele(self) -> dict:
        d = asdict(self)
        d.update(jel=self.jel, egy_szoval=self.egy_szoval, cim=_rovid(self.cim, CIM_MAX) or self.fajta_nev,
                 reszlet=_rovid(self.reszlet, RESZLET_MAX), letrehozva=iso(self.letrehozva), mikor=iso(self.mikor))
        return d


class Gyujtes(list):
    """A gyűjtés eredménye: a tételek listája (a legrégebben váró elöl), és mellette a források állapota."""

    def __init__(self, tetelek=(), forrasok=None, szamozas: str = "tartos"):
        super().__init__(tetelek)
        self.forrasok: list[dict] = list(forrasok or [])
        self.szamozas = szamozas            # tartos | memoria | nem elérhető

    def szammal(self, szam) -> FuggoTetel | None:
        s = szam_ertelmez(szam)
        return next((t for t in self if s is not None and t.szam == s), None)


def szam_ertelmez(v) -> int | None:
    """„R12”, „r12”, „#R12”, 12, „12” → 12; más → None."""
    if isinstance(v, int):
        return v if v > 0 else None
    s = str(v or "").strip().lstrip("#").upper()
    if s.startswith(JEL_ELOTAG):
        s = s[len(JEL_ELOTAG):]
    return int(s) if s.isdigit() and int(s) > 0 else None


# ══ 2. A SZÁMTÁR (Postgres `fuggo_szam`; DSN nélkül memória) ═══════════════════════════════════════════════════════

SEMA = """
CREATE TABLE IF NOT EXISTS fuggo_szam (
    szam        bigserial PRIMARY KEY,
    kulcs       text NOT NULL UNIQUE,
    letrehozva  timestamptz NOT NULL DEFAULT now()
)"""


class MemSzamTar:
    """Memória-tár (teszt, DSN nélkül): újraindulásig él — kimondva (`tartos` hamis)."""
    tartos = False

    def __init__(self):
        self._zar = threading.Lock()
        self._d: dict[str, int] = {}
        self._kov = 0

    def szamok(self, kulcsok: list[str]) -> dict[str, int]:
        with self._zar:
            for k in kulcsok:
                if k not in self._d:
                    self._kov += 1
                    self._d[k] = self._kov
            return {k: self._d[k] for k in kulcsok}


class PgSzamTar:
    """Postgres-tár: egy globális sorozat, a kulcs egyedi — a szám soha nem kerül másik tételhez. Az új kulcs
    csak akkor kér számot, ha még nincs (a `ON CONFLICT` a sorozatot akkor is léptetné: a meglévőt előbb kiolvassuk)."""
    tartos = True

    def __init__(self, cel_dsn: str = ""):
        self.dsn = cel_dsn

    def szamok(self, kulcsok: list[str]) -> dict[str, int]:
        if not kulcsok:
            return {}
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "fuggo_szam", SEMA)
            van = {r["kulcs"]: int(r["szam"]) for r in
                   k.execute("SELECT kulcs, szam FROM fuggo_szam WHERE kulcs = ANY(%s)", [list(kulcsok)]).fetchall()}
            for kl in kulcsok:
                if kl in van:
                    continue
                r = k.execute("INSERT INTO fuggo_szam (kulcs) VALUES (%s) ON CONFLICT (kulcs) DO NOTHING RETURNING szam",
                              [kl]).fetchone()
                if r is None:        # egy másik folyamat épp most adta ki: az övé az érvényes
                    r = k.execute("SELECT szam FROM fuggo_szam WHERE kulcs = %s", [kl]).fetchone()
                van[kl] = int(r["szam"])
        return van


_SZAMTAR = None
_SZ_ZAR = threading.Lock()


def szamtar():
    """A folyamat számtára: Postgres, ha van (`pgtar.van()`); különben EGY memória-tár (újraindulásig él)."""
    global _SZAMTAR
    with _SZ_ZAR:
        if _SZAMTAR is None:
            _SZAMTAR = PgSzamTar() if pgtar.van() else MemSzamTar()
        return _SZAMTAR


def beallit_szamtar(t) -> None:
    global _SZAMTAR
    with _SZ_ZAR:
        _SZAMTAR = t


# ══ 3. A TISZTA ILLESZTŐK (forrás nyers adata → függő tételek) ═════════════════════════════════════════════════════

def _draft_gazda(d: dict) -> str:
    f = str(d.get("forras") or "")
    if f.startswith("ügynök"):
        return f[len("ügynök"):].strip() or "feladat-ügynök"
    if d.get("fajta") == "kapu":
        return "háttérmunka" if d.get("hatter") else "Claus"
    if d.get("fajta") == "signal":
        return (d.get("signal") or {}).get("ugynok") or "Claus"
    return DRAFT_FORRAS_NEV.get(f, f or "Claus")


def draft_fuggo(draftok: list, elnyelt: set | None = None, chatek: dict | None = None) -> list[FuggoTetel]:
    """A munkapad jóváhagyásra váró tervezetei (`ui_kabin._draftok`): kapu, levél, Signal, X-poszt, HOG, naptár,
    emlékeztető. A döntés ugyanazon az úton, mint a munkapad kártyáján. `elnyelt`: a hívás tételébe olvadt javaslatok;
    `chatek`: draft-id → a forrás-chat (a kapu-javaslatnál)."""
    out = []
    elnyelt, chatek = elnyelt or set(), chatek or {}
    for d in draftok or []:
        did = int(d["id"])
        if did in elnyelt:
            continue
        fajta = str(d.get("fajta") or "")
        jovahagy_ut = {"ut": UT_DRAFT, "body": {"id": did, "dontes": "approve"}, "fv": "draft_dont"}
        elvet = muvelet("elvet", "Elutasítom", ut=UT_DRAFT, body={"id": did, "dontes": "reject"}, fv="draft_dont",
                        siker="Elutasítva — nem történt semmi.")
        t = FuggoTetel(kulcs=f"action_drafts:{did}", fajta=fajta or "javaslat", fajta_nev="jóváhagyás",
                       forras="action_drafts", forras_id=str(did), cim=d.get("cim") or "javaslat",
                       letrehozva=d.get("ido"), mikor=d.get("ido"), mikor_cimke="kérte", gazda=_draft_gazda(d),
                       elutasit=elvet, chat=chatek.get(did))
        if fajta == "kapu":
            kinek = ", ".join(d.get("cimzettek") or [])
            level = str(d.get("muvelet") or "").startswith(("send_email", "gmail"))
            t.fajta, t.fajta_nev = ("level" if level else "kapu"), ("levél" if level else "jóváhagyás")
            t.cim = f"{d.get('muvelet_nev') or d.get('cim') or 'művelet'}" + (f" → {kinek}" if kinek else "")
            t.reszlet = d.get("kerdes") or d.get("cim") or ""
            t.jovahagy = muvelet("jovahagy", "Jóváhagyom", fo=True,
                                 siker=f"Megtörtént: {d.get('muvelet_nev') or 'a lépés'}.", **jovahagy_ut)
            t.extra = {k: v for k, v in (("kivonat", _rovid(d.get("kivonat"), 900)), ("ok", _rovid(d.get("ok"), 300)),
                                         ("hiba", _rovid(d.get("hiba"), 300))) if v}
        elif fajta == "signal":
            s = d.get("signal") or {}
            t.fajta_nev = "Signal-üzenet"
            t.cim = f"Signal → {s.get('cimzett_sor') or s.get('cimzett') or '?'}"
            t.reszlet = f"«{_egysor(s.get('szoveg'))}»"
            t.elutasit = muvelet("elvet", "Elutasítom", ut=UT_SIGNAL, body={"id": did, "dontes": "reject"},
                                 fv="signal_dont", siker="Elutasítva — nem megy ki.")
            if s.get("feloldas") == "tobb":
                t.valasztasok = [muvelet("jovahagy", f"Küldés: {j.get('cimke')}", ut=UT_SIGNAL, fv="signal_dont",
                                         body={"id": did, "dontes": "approve", "jelolt": j.get("sorszam")}, fo=True,
                                         siker="Jóváhagyva — elküldöm.") for j in s.get("jeloltek") or []]
                t.allapot = "válassz címzettet"
            elif s.get("feloldas") != "nincs":
                t.jovahagy = muvelet("jovahagy", "Jóváhagyom", ut=UT_SIGNAL, body={"id": did, "dontes": "approve"},
                                     fv="signal_dont", fo=True, siker="Jóváhagyva — elküldöm.")
            else:
                t.allapot = "nincs ilyen címzett"
            if s.get("hiba"):
                t.extra["hiba"] = _rovid(s["hiba"], 300)
        elif fajta in ("tweet", "hog"):
            if fajta == "tweet":
                szoveg = _egysor(d.get("szoveg"))
                t.fajta_nev, t.cim = "X-poszt", f"X-poszt: {szoveg}"
                kerdes = f"Kiposztoljam az X-re?\n\n{szoveg}" + (
                    "\n\nA kétnyelvű párja is vele megy ki." if d.get("par") else "")
            else:
                h = d.get("hog") or {}
                t.fajta_nev, t.cim = "HOG-poszt", f"HOG: {h.get('cim') or d.get('cim') or ''}"
                t.reszlet = h.get("komment") or h.get("idezet") or ""
                kerdes = (f"Újra próbáljam a tweetet? Az oldal már él: {h['oldal_url']}" if h.get("oldal_url") else
                          f"Kiteszem az állandó, nyilvános oldalt, és kiposztolom?\n\n«{h.get('cim') or ''}»")
            t.nyilvanos = True
            t.jovahagy = muvelet("jovahagy", "Jóváhagyom — kiposztolom", fo=True, megerosit=kerdes,
                                 siker="Jóváhagyva — kiposztolom.", **jovahagy_ut)
            if d.get("hiba"):
                t.extra["hiba"] = _rovid(d["hiba"], 300)
        else:
            naptar = fajta in ("calendar", "reminder")
            t.fajta = {"calendar": "naptar", "reminder": "emlekezteto"}.get(fajta, fajta or "javaslat")
            t.fajta_nev = {"calendar": "naptár-javaslat", "reminder": "emlékeztető"}.get(fajta, "javaslat")
            t.reszlet = d.get("reszlet") or ""
            t.jovahagy = muvelet("jovahagy", "Jóváhagyom", fo=True,
                                 siker="Jóváhagyva — beírom a naptárba." if naptar else "Jóváhagyva.", **jovahagy_ut)
            if d.get("mikor"):
                t.mikor, t.mikor_cimke = d["mikor"], "időpont"
        if d.get("felvetel_id"):
            t.egyeb.append(muvelet("megnyit", "A felvétel", nezet={"tipus": "ful", "id": str(int(d["felvetel_id"]))}))
        out.append(t)
    return out


def hivas_torol_muvelet(kid: int, nev: str, ido_szo: str, *, cimke: str = "Törlés", ige: str = "Törlöm") -> dict:
    return muvelet("torol", cimke, ut=UT_HIVAS_TOROL, body={"id": int(kid)}, fv="hivas_torol", vesz=True,
                   megerosit=f"{ige} a #{kid} hívást ({nev}{', ' + ido_szo if ido_szo else ''})? Nem hívom fel.",
                   siker=f"Kész: a #{kid} hívást nem hívom fel.")


def hivas_fuggo(sorok: list, fuggo_draftok: set, most: float | None = None) -> tuple[list[FuggoTetel], set]:
    """A hívás-tervezetek (`hivas_utemezo.tar().lista()`, `tervezet` állapot). → (tételek, az ide olvadt kapu-javaslatok).
    Jóváhagyás: a tervezet függő kapu-javaslata a meglévő úton (`draft_dont`); elutasítás: a hívás törlése (a `hivas`
    eszköz `torol` művelete — a javaslatot is elveti). Hiányos tervezetnél jóváhagyás nincs: Claus kérdez."""
    import hivas_utemezo as H
    most = time.time() if most is None else most
    out, elnyelt = [], set()
    for s in sorok or []:
        if s.get("allapot") != "tervezet":
            continue
        kid = int(s["id"])
        nev = H.nev_sor(s)
        ido_szo = H.ido_cimke(float(s["ido"]), most) if s.get("ido") else ""
        did = (s.get("jovahagyas") or {}).get("javaslat")
        did = int(did) if did and int(did) in fuggo_draftok else None
        if did:
            elnyelt.add(did)
        t = FuggoTetel(kulcs=f"hivas_terv:{kid}:{did or 'nincs'}", fajta="hivas", fajta_nev="hívás",
                       forras="hivas_terv", forras_id=str(kid), cim=f"Hívás #{kid} · {nev}",
                       letrehozva=s.get("letrejott"), mikor=s.get("ido"), mikor_cimke="tervezett időpont",
                       gazda="Claus · hangügynök",
                       reszlet=(f"Hiányzik: {_egysor(s['hianyzik'])}" if s.get("hianyzik")
                                else f"Téma: {_egysor(s.get('cel'))}" if s.get("cel") else ""),
                       allapot="hiányos tervezet" if s.get("hianyzik") else "jóváhagyásra vár",
                       elutasit=hivas_torol_muvelet(kid, nev, ido_szo, cimke="Törlés"))
        if did and not s.get("hianyzik"):
            t.jovahagy = muvelet("jovahagy", "Jóváhagyom", ut=UT_DRAFT, body={"id": did, "dontes": "approve"},
                                 fv="draft_dont", fo=True, siker=f"Jóváhagyva: {ido_szo} hívom ({nev}).")
        else:
            t.egyeb.append(muvelet("megnyit", "Claus ablaka", nezet={"tipus": "ugynok", "id": "feldwebel"}))
        out.append(t)
    return out, elnyelt


def faber_kartya_fuggo(kartyak: list) -> list[FuggoTetel]:
    """A Faber [Mehet]-kártyái (`ui_kabin.faber_kartyak`, csak olvasva). A szám a KÁRTYÁÉ (a kapu-sor), nem a
    kérelemé: a javított változat új kártyája új számot kap. A gomb a kabin meglévő útja (`/api/ui/faber/dont`); Python-
    oldali döntő út (`fv`) szándékosan nincs: a Faber jóváhagyási útja alkotmányos (`faber_alkotmany`)."""
    out = []
    for c in kartyak or []:
        if not c.get("var_dontesre"):
            continue
        kid = int(c["id"])
        out.append(FuggoTetel(
            kulcs=f"faber_kapu:{kid}:{c.get('kapu_sor') or ''}", fajta="faber", fajta_nev="Faber-kérelem",
            forras="faber_kapu", forras_id=str(kid), cim=f"Faber #{kid} · {c.get('kivansag') or ''}",
            letrehozva=c.get("ido"), mikor=c.get("ido"), mikor_cimke="kérte", gazda="Faber",
            reszlet=c.get("szoveg") or c.get("jelentes") or "", allapot="jóváhagyásra vár",
            jovahagy=muvelet("jovahagy", "Mehet", ut=UT_FABER, body={"id": kid, "dontes": "mehet"}, fo=True,
                             siker=f"Mehet — továbbítva a Fabernek (#{kid})."),
            elutasit=muvelet("elvet", "Mégse", ut=UT_FABER, body={"id": kid, "dontes": "megse"},
                             siker=f"Mégse — továbbítva a Fabernek (#{kid})."),
            egyeb=[muvelet("megnyit", "Faber ablaka", nezet={"tipus": "ugynok", "id": "faber"})],
            extra={"repo": c.get("repo")} if c.get("repo") else {}))
    return out


FABER_SOR_VAR = {"jovahagyasra_var": "jóváhagyásra vár", "inditasra_var": "indításra vár"}


def faber_sor_fuggo(nyitott: list, kartya_idk: set | None = None) -> list[FuggoTetel]:
    """A Faber-sor döntésre váró kérelmei, amelyeknek a kabinban NINCS kártyájuk (a kártyás a kártyán dől el). Innen
    döntő út nincs (a gomb a Faber Telegram-kártyáján van): jóváhagyás nélkül, a Faber ablakára mutatva, kimondva."""
    out = []
    kartya_idk = kartya_idk or set()
    for x in nyitott or []:
        a = x.get("allapot")
        kid = int(x["id"])
        if a not in FABER_SOR_VAR or kid in kartya_idk:
            continue
        out.append(FuggoTetel(
            kulcs=f"faber_sor:{kid}:{a}", fajta="faber", fajta_nev="Faber-kérelem", forras="faber_sor",
            forras_id=str(kid), cim=f"Faber #{kid} · {x.get('kivansag') or ''}", letrehozva=iso(x.get("letrehozva")),
            mikor=iso(x.get("letrehozva")), mikor_cimke="kérte", gazda="Faber", allapot=FABER_SOR_VAR[a],
            reszlet="A döntés gombja a Faber Telegram-kártyáján van; a kabinba még nem jött kártya.",
            egyeb=[muvelet("megnyit", "Faber ablaka", nezet={"tipus": "ugynok", "id": "faber"})],
            extra={"repo": x.get("repo")} if x.get("repo") else {}))
    return out


def fokonyv_fuggo(fk: dict) -> list[FuggoTetel]:
    """A feladat-főkönyv kérdései (`feladat_fokonyv.kabin_lista()`, `rad_var`) — a Coordinator ügyei is. Igen / nem
    kérdésnél (költés-bejelentkezés, folytassam, kifelé ható lépés, újrapróba) a válasz egy szó a meglévő úton
    (`kabin_valasz`); nyitott kérdésnél szöveg kell (`valasz` gomb). A szám a KÉRDÉSÉ (a feladat új kérdése új szám)."""
    out = []
    for f in (fk or {}).get("feladatok") or []:
        if f.get("allapot") != "rad_var" or f.get("tipus") == "ugynok_futas":
            continue
        fid = int(f["id"])
        jel = f.get("jel") or f"#F{fid}"
        ugy = f.get("tipus") == "ugy"
        q = f.get("kerdes") or {}
        t = FuggoTetel(
            kulcs=f"feladat:{fid}:{q.get('ido') or f.get('frissitve') or ''}", fajta="ugy" if ugy else "feladat",
            fajta_nev="ügy" if ugy else (f.get("tipus_nev") or "feladat"), forras="feladat", forras_id=str(fid),
            cim=f"{jel} · {f.get('cim') or ''}", letrehozva=q.get("ido") or f.get("frissitve"),
            mikor=q.get("ido") or f.get("frissitve"), mikor_cimke="kérdezte",
            gazda="Coordinator" if ugy else SZEREP_NEV.get((f.get("forras") or {}).get("szerep") or "", "Claus"),
            reszlet=q.get("szoveg") or f.get("cel") or "", allapot=f.get("allapot_nev") or "rád vár")
        leallit_kerdes = (f"Leállítsam a {jel} feladatot? A már elindult kifelé ható lépés befejeződik, új nem "
                          "indul.")
        if not ugy and q.get("fajta") in IGEN_NEM_KERDES:
            igen = "Igen, próbáld újra" if q.get("fajta") == "hiba" else "Igen"
            t.jovahagy = muvelet("jovahagy", igen, ut=UT_FK_VALASZ, body={"id": fid, "szoveg": "igen"},
                                 fv="fokonyv_valasz", fo=True, siker="Megkaptam: igen.")
            if q.get("fajta") == "hiba":
                t.elutasit = muvelet("leallit", "Leállítom", ut=UT_FK_LEALLIT, body={"id": fid}, fv="fokonyv_leallit",
                                     vesz=True, megerosit=leallit_kerdes, siker="Leállítva.")
            elif q.get("fajta") in ("koltes", "lepes"):
                # a bejelentkezésre / „folytassam?”-ra a „nem” LEÁLLÍTJA a feladatot (`valasz_fogad`): ezt mondja ki
                t.elutasit = muvelet("elvet", "Nem, leállítom", ut=UT_FK_VALASZ, body={"id": fid, "szoveg": "nem"},
                                     fv="fokonyv_valasz", vesz=True, siker="Megkaptam: nem — leállítva.")
            else:
                t.elutasit = muvelet("elvet", "Nem", ut=UT_FK_VALASZ, body={"id": fid, "szoveg": "nem"},
                                     fv="fokonyv_valasz", siker="Megkaptam: nem.")
        t.egyeb.append(muvelet("valasz", "Válaszolok", ut=UT_FK_VALASZ, body={"id": fid}, fo=t.jovahagy is None,
                               siker="Megkaptam — a feladat folytatódik."))
        if not t.elutasit or t.elutasit["body"].get("szoveg") == "nem" and q.get("fajta") == "kifele":
            t.egyeb.append(muvelet("leallit", "Leállítás", ut=UT_FK_LEALLIT, body={"id": fid}, vesz=True,
                                   megerosit=leallit_kerdes, siker="Leállítva."))
        t.egyeb.append(muvelet("megnyit", "Részletek", nezet={"tipus": "fokonyv", "id": fid}))
        out.append(t)
    return out


def vita_fuggo(vitak: list) -> list[FuggoTetel]:
    """A Pyramid-viták, amelyek a Kommandant szavára várnak (döntésre vár / várlak). A döntés szöveg (hozzászólás vagy
    parancs) a vita ablakában — egy szóval nem dönthető."""
    out = []
    for v in vitak or []:
        st = v.get("st") or {}
        a = st.get("allapot")
        if a not in PYRAMID_VAR:
            continue
        vid = int(v["id"])
        out.append(FuggoTetel(
            kulcs=f"discussions:{vid}:{a}:{st.get('kor', '')}", fajta="vita", fajta_nev="Pyramid-vita",
            forras="discussions", forras_id=str(vid), cim=f"Vita #{vid} · {v.get('cim') or ''}",
            letrehozva=v.get("ido"), mikor=v.get("ido"), mikor_cimke="indult", gazda="Pyramid",
            allapot=PYRAMID_VAR[a], reszlet="A vita a szavadra vár: hozzászólás vagy parancs.",
            egyeb=[muvelet("megnyit", "Megnyitom a vitát", fo=True, nezet={"tipus": "vita", "id": vid})]))
    return out


# ══ 4. A FORRÁSOK OLVASÁSA ════════════════════════════════════════════════════════════════════════════════════════

class Kornyezet:
    """Egy gyűjtés közös adatai: a tár, a Faber-kulcs, a pillanat és a forrásokon átnyúló tények."""

    def __init__(self, deps, most: float | None = None, chat_id=None):
        if callable(deps) and not isinstance(deps, dict):
            deps = {"get_db": deps}
        elif not isinstance(deps, dict):
            deps = {"get_db": getattr(deps, "get_db")}
        self.deps = deps
        self.get_db = deps["get_db"]
        self.token = (deps.get("bot_token") or (lambda: ""))() or ""
        self.most = time.time() if most is None else most
        self.chat_id = chat_id
        self.draftok: list | None = None
        self.elnyelt: set = set()
        self.kartya_idk: set = set()


def _draftok_olvas(k: Kornyezet) -> list:
    import ui_kabin
    conn = k.get_db()
    try:
        return ui_kabin._draftok(conn)
    finally:
        conn.close()


def _draft_chatek(k: Kornyezet) -> dict:
    """A függő kapu-javaslatok forrás-chatje (`source_message_id` = „kapu:feldwebel:<chat>”). Hibánál üres."""
    try:
        conn = k.get_db()
        try:
            sorok = conn.execute("SELECT id, source_message_id FROM action_drafts WHERE status = 'pending'").fetchall()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for r in sorok:
        src = str(r["source_message_id"] or "")
        if src.startswith("kapu:"):
            out[int(r["id"])] = src.rsplit(":", 1)[-1] or None
    return out


def _forras_hivas(k: Kornyezet) -> list:
    import hivas_utemezo
    tetelek, elnyelt = hivas_fuggo(hivas_utemezo.tar().lista(100), {int(d["id"]) for d in (k.draftok or [])}, k.most)
    k.elnyelt |= elnyelt
    return tetelek


def _forras_faber_kartyak(k: Kornyezet) -> list:
    import faber_relay
    import ui_kabin
    conn = k.get_db()
    try:
        kartyak = ui_kabin.faber_kartyak(conn, faber_relay.kulcs(k.token))
    finally:
        conn.close()
    k.kartya_idk |= {int(c["id"]) for c in kartyak if c.get("var_dontesre")}
    return faber_kartya_fuggo(kartyak)


def _forras_draftok(k: Kornyezet) -> list:
    if k.draftok is None:
        raise RuntimeError("a jóváhagyások nem olvashatók")
    return draft_fuggo(k.draftok, k.elnyelt, _draft_chatek(k))


def _forras_faber_sor(k: Kornyezet) -> list:
    import faber_sor
    return faber_sor_fuggo(faber_sor.sor().lista(60, allapotok=faber_sor.NYITOTT), k.kartya_idk)


def _forras_fokonyv(k: Kornyezet) -> list:
    import feladat_fokonyv
    fk = feladat_fokonyv.kabin_lista()
    if fk.get("hiba"):
        raise RuntimeError(fk["hiba"])
    return fokonyv_fuggo(fk)


def _forras_vitak(k: Kornyezet) -> list:
    from pyramid import vita as pv
    conn = k.get_db()
    try:
        sorok = conn.execute("SELECT id, topic, created_at, resolution FROM discussions WHERE status = 'open' "
                             "ORDER BY created_at DESC LIMIT 30").fetchall()
    finally:
        conn.close()
    return vita_fuggo([{"id": r["id"], "cim": r["topic"], "ido": r["created_at"],
                        "st": pv.allapot_ertelmez(r["resolution"])} for r in sorok])


#: (kulcs, a Kommandantnak szóló név, olvasó, hullám) — az 1. hullám tényei kellenek a 2.-nak: a hívás a tervezetek
#: ELŐTT (a kapu-javaslata a hívás tételébe olvad), a Faber-kártya a Faber-sor ELŐTT (a kártyás kérelem ott dől el)
FORRASOK = (
    ("hivas", "Hívások", _forras_hivas, 1),
    ("faber_kartyak", "Faber-kártyák", _forras_faber_kartyak, 1),
    ("draftok", "Jóváhagyások", _forras_draftok, 2),
    ("faber_sor", "Faber-sor", _forras_faber_sor, 2),
    ("fokonyv", "Feladatok és ügyek", _forras_fokonyv, 2),
    ("vitak", "Pyramid-viták", _forras_vitak, 2),
)


async def _szalon(fv, *a, idokorlat: float):
    return await asyncio.wait_for(asyncio.to_thread(fv, *a), idokorlat)


async def gyujt(deps, chat_id=None, *, most: float | None = None, forrasok=FORRASOK, tar=None,
                idokorlat: float = FORRAS_IDOKORLAT_S) -> Gyujtes:
    """Minden, ami a Kommandant döntésére vár — számozva, a legrégebben váró elöl. `deps`: a kabin függőségei (dict:
    get_db, bot_token), egy `get_db` hívható, vagy egy kontextus `.get_db`-vel. `chat_id`: a hívó csatornája; a kapu-
    javaslat tételén a forrás-chat a `chat` mező (szűrés nincs: minden csatorna tétele a Kommandanté). Sosem dob."""
    k = Kornyezet(deps, most, chat_id)
    try:
        k.draftok = await _szalon(_draftok_olvas, k, idokorlat=idokorlat)
    except Exception as e:  # noqa: BLE001
        logger.warning("fuggo_tetelek: a jóváhagyások nem olvashatók (%s)", type(e).__name__)
    eredmeny: dict[str, list | Exception] = {}

    async def egy(kulcs, fv):
        try:
            eredmeny[kulcs] = await _szalon(fv, k, idokorlat=idokorlat)
        except Exception as e:  # noqa: BLE001 — a forrás bukása nem viszi el a többit
            logger.warning("fuggo_tetelek: a(z) %s forrás nem olvasható (%s: %s)", kulcs, type(e).__name__, str(e)[:200])
            eredmeny[kulcs] = e

    for hullam in (1, 2):
        await asyncio.gather(*(egy(kl, fv) for kl, _, fv, h in forrasok if h == hullam))
    tetelek: list[FuggoTetel] = []
    allapot = []
    for kulcs, nev, _, _ in forrasok:
        r = eredmeny.get(kulcs)
        if isinstance(r, list):
            tetelek.extend(r)
            allapot.append({"kulcs": kulcs, "nev": nev, "ok": True})
        else:
            allapot.append({"kulcs": kulcs, "nev": nev, "ok": False, "hiba": NEM_ELERHETO,
                            "ok_nev": type(r).__name__ if r is not None else "nincs adat"})
    tetelek.sort(key=lambda t: (iso(t.letrehozva) or "9999", t.kulcs))
    t_ = tar or szamtar()
    szamozas = "tartos" if getattr(t_, "tartos", False) else "memoria"
    try:
        szamok = await _szalon(t_.szamok, [t.kulcs for t in tetelek], idokorlat=idokorlat)
        for t in tetelek:
            t.szam = szamok.get(t.kulcs)
    except Exception as e:  # noqa: BLE001 — szám nélkül is látszik minden; a számos döntés ilyenkor nem megy
        logger.warning("fuggo_tetelek: a számtár nem érhető el (%s)", type(e).__name__)
        szamozas = "nem elérhető"
    return Gyujtes(tetelek, allapot, szamozas)


# ══ 5. A DÖNTÉS (a szám → a tétel saját leírója → a meglévő függvény) ══════════════════════════════════════════════

async def hivas_torol(kid: int, get_db) -> tuple[dict, int]:
    """A `hivas` eszköz `torol` művelete (`hivas_utemezo.eszkoz`): a még nem futó hívás törölve, a futónál újrapróba
    nincs (Faber #43), a függő kapu-javaslat elvetve. → (válasz, HTTP-kód)."""
    import hivas_utemezo
    nyers = await hivas_utemezo.eszkoz({"muvelet": "torol", "id": int(kid)}, types.SimpleNamespace(get_db=get_db), {})
    try:
        d = json.loads(nyers)
    except (TypeError, ValueError):
        return {"hiba": "a hívás-tár nem válaszolt érthetően"}, 502
    if d.get("error"):
        return {"hiba": d["error"]}, 409
    return {"ok": True, "status": d.get("status"), "uzenet": d.get("uzenet") or f"Törölve: #{kid}."}, 200


def _deps(deps) -> dict:
    if isinstance(deps, dict):
        return deps
    import ui_kabin
    return ui_kabin._DEPS


async def _hiv(m: dict, deps: dict, *, ki: str) -> dict:
    """Egy döntés-leíró végrehajtása a meglévő függvénnyel. → {"ok", "uzenet", "eredmeny"} | {"hiba"}."""
    fv, a = m.get("fv"), dict(m.get("args") or {})
    get_db = deps["get_db"]
    if fv == "draft_dont":
        r = await deps["draft_dont"](int(a["id"]), a["dontes"])
        if isinstance(r, dict) and r.get("error"):
            return {"hiba": r["error"], "eredmeny": r}
        return {"ok": True, "uzenet": m.get("siker") or "Kész.", "eredmeny": r}
    if fv == "signal_dont":
        import signal_kuld
        r = await signal_kuld.dont(get_db, int(a["id"]), a["dontes"], jelolt=a.get("jelolt"), ki=ki)
        if r.get("error"):
            return {"hiba": r.get("uzenet") or r["error"], "eredmeny": r}
        return {"ok": True, "uzenet": r.get("uzenet") or m.get("siker") or "Kész.", "eredmeny": r}
    if fv == "hivas_torol":
        r, kod = await hivas_torol(int(a["id"]), get_db)
        return r if kod != 200 else {"ok": True, "uzenet": r.get("uzenet"), "eredmeny": r}
    if fv == "fokonyv_valasz":
        import feladat_fokonyv
        r = await feladat_fokonyv.kabin_valasz(int(a["id"]), str(a.get("szoveg") or ""))
        return {"hiba": r["error"]} if r.get("error") else {"ok": True, "uzenet": r.get("uzenet"), "eredmeny": r}
    if fv == "fokonyv_leallit":
        import feladat_fokonyv
        r = await feladat_fokonyv.leallit(int(a["id"]), ki="kommandant", ok=ki)
        return {"hiba": r["error"]} if r.get("error") else {"ok": True, "uzenet": r.get("uzenet"), "eredmeny": r}
    return {"hiba": f"ismeretlen döntési út: {fv!r}"}


async def dont(szam, dontes: str, deps=None, *, jelolt=None, ki: str = "kabin", gyujtes: Gyujtes | None = None) -> dict:
    """Döntés egy számozott tételről: `dontes` = approve | reject. Előbb FRISS gyűjtés (még vár-e — egy régi számra
    nem hat semmi más), aztán a tétel saját leírója a meglévő függvénnyel. Több jelöltnél (`valasztasok`) a jóváhagyás
    `jelolt`-tal megy (a jelölt sorszáma). → {"ok", "uzenet", "tetel", …} | {"hiba", "tetel"?}. Sosem dob."""
    if dontes not in ("approve", "reject"):
        return {"hiba": "a döntés 'approve' vagy 'reject'"}
    s = szam_ertelmez(szam)
    if s is None:
        return {"hiba": f"nem értem a számot: {szam!r} (pl. R12)"}
    d = _deps(deps)
    try:
        g = gyujtes if gyujtes is not None else await gyujt(d)
    except Exception as e:  # noqa: BLE001
        return {"hiba": f"a függő tételek most nem olvashatók ({type(e).__name__})"}
    t = g.szammal(s)
    if t is None:
        return {"hiba": f"{JEL_ELOTAG}{s} már nem vár döntésre (eldőlt, vagy nincs ilyen)."}
    m = t.jovahagy if dontes == "approve" else t.elutasit
    if dontes == "approve" and t.valasztasok:
        m = next((v for v in t.valasztasok if str((v.get("args") or {}).get("jelolt")) == str(jelolt)), None)
        if m is None:
            return {"hiba": f"{t.jel}: több címzett jöhet szóba — melyik? "
                            + "; ".join(v["cimke"] for v in t.valasztasok), "tetel": t.kifele()}
    if m is None or not m.get("fv"):
        hol = (" A Faber-kártya a saját gombján dől el (a kabinban vagy a Telegramon): a jóváhagyási útja védett."
               if t.forras in ("faber_kapu", "faber_sor") else "")
        return {"hiba": f"{t.jel}: ennél a tételnél ez a döntés innen nem megy ({t.fajta_nev}).{hol}",
                "tetel": t.kifele()}
    try:
        out = await _hiv(m, d, ki=ki)
    except Exception as e:  # noqa: BLE001
        logger.exception("fuggo_tetelek: a(z) %s döntése hibára futott", t.jel)
        out = {"hiba": f"a döntés hibára futott ({type(e).__name__}) — ellenőrizd a munkapadon"}
    out["tetel"] = t.kifele()
    return out
