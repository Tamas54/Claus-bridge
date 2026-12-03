"""FABER-KÉZBESÍTÉS (2026-12-03, Faber #23) — mért állapot a Fabernek szóló reléről és a Faber életéről.

MIÉRT
-----
12-02 19:44 (Bridge #3467), a Kommandant: „@coordinator Valamiért nem jut el az üzenet a Fabernek?” A Coordinator a
`faber` eszköz `allapot` hívására a #3468-as relét kapta, és azt mondta: „eljutott, a rendszer visszaigazolta”; utána:
„ha nem szól, a gépén nem fut a Claude Code ablak”. Mindkettő találgatás volt. Mérve:
  * a relé azonosítója CSAK SORBA ÁLLÍTÁS: egy sor a `messages` táblában (`faber_relay.tovabbit`). A #3468 `unread`
    maradt, és a Faber válasza (a telekkönyv) csak 21:21-kor jött — a gép akkor nem kérdezett (12-02-én a wifi állt);
  * a gépi Faber (`~/faber/faber.py figyel`, a `faber-figyel` szolgáltatás — nem Claude Code-ablak) 10 mp-enként
    kérdezi a Bridge-et (`GET /api/messages?recipient=faber`, munkáskulccsal), de ebből a Bridge semmit nem jegyzett,
    és a Faber az átvételt nem nyugtázza (a saját gépi táblájába írja: `faber_bejovo`);
  * a felhős Faber életjele (`faber_sor.eletjel`) megvolt, de a Coordinator nem kérdezte;
  * a „Claude Code” kép a `faber` eszköz leírásából és a rendszerszöveg címjegyzékéből jött.

HOGYAN
------
* ÉLETJEL + ÁTADÁS (`lekerdezes`): a gépi Faber hitelesített (`api_kapu.munkas_e`) lekérdezése a Bridge-en jegyzi,
  mikor kérdezett, és a válaszban melyik volt a legnagyobb 'faber' címzettű azonosító (`atadva_ig`). A közös kv-tárba
  (`pgtar.kv()`: Postgres; DSN nélkül memória, és ezt az `allapot()` kimondja). Fojtva: `IRAS_FOJTAS_S`-enként egy írás,
  kivéve, ha a lekérdezés új relét adott át. A lekérdezés a legutóbbi 100 'faber' tételt adja: egy kiesés alatt ennél
  több függő relé nem fordult elő (a relé ritka: néhány naponta).
* AZ ÜZENET ÁLLAPOTA három külön lépés (`relay_allapot`):
  - `elkuldve` — a relé sora a Bridge-en van (sorba állt). Ennyit jelent a relé száma;
  - `atveve` — a gépi Faber egy hitelesített lekérdezése megkapta (azonosító ≤ `atadva_ig`);
  - `feldolgozva` — a Faber az átvétel után írt a Bridge-re (`sender='faber'`). A Faber a válaszát nem köti a reléhez
    (`reply_to` nélkül ír), ezért a kötés kimondott: `idezet` (a „megkaptam” a kívánság elejét idézi — ugyanaz a szabály,
    mint a Coordinatoré), vagy `sorrend` (az átvétel utáni első Faber-sor).
* FABER-ÁLLAPOT (`allapot`): hol fut (gép: a lekérdezés; felhő: a `faber_sor` életjele), mikor jelzett utoljára, az
  utolsó átadott relé, a még át nem vett relék, a legutóbbi relék állapota, az utolsó Faber-sor. Ahol nincs mérés:
  None és kimondott „nincs mért adat” — nem találgatás.

MIT AD
------
`lekerdezes(request, sorok)` (a server.py GET-útjának egy hívási pontja), `relay_allapot`, `allapot`, `nyugta` (a
`faber` eszköz eredménye), `szoveg` (kész kijelentő mondatok a modellnek). Egyik sem dob: a mérés kiegészítő réteg,
a hibája nem viheti el a postát.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone

import pgtar

logger = logging.getLogger("faber_kezbesites")

KV_KULCS = "faber_posta:gep"
#: a gépi Faber 10 mp-enként kérdez; ennél régebbi lekérdezés: most nem kérdez (lehet ki, lehet egy hosszú lépésben)
GEP_ELO_S = 120
#: a felhős Faber percenként jelez (`faber_sor.ELETJEL_PERC` a kabin küszöbe)
FELHO_ELO_S = 5 * 60
#: ennyi másodpercenként legfeljebb egy kv-írás (a lekérdezés 10 mp-es: óránként 60 írás, nem 360)
IRAS_FOJTAS_S = 60
#: az `allapot` ennyi legutóbbi relét mutat
UTOLSO_RELEK = 5
#: a gépi Faber futási módja — a Kommandant, 12-02: „A Faber nem csak claude Code ablakon megy”
GEP_MOD = "a Kommandant gépén, a faber-figyel szolgáltatás (10 mp-enként kérdezi a Bridge-et; nem Claude Code-ablak)"
FELHO_MOD = "a felhőben (faber_felho, a Bridge kérelem-sorából dolgozik)"
SZABALY = "Csak ezt a mért állapotot jelentsd; amiről itt nincs adat, arról mondd ki, hogy nincs mért adat."
ALLAPOT_NEV = {"elkuldve": "elküldve — sorban áll, a Faber még nem vette át",
               "atveve": "átvéve — a Faber lekérdezése megkapta, válasza még nincs",
               "feldolgozva": "feldolgozva — a Faber az átvétel után válaszolt",
               "nincs": "nincs ilyen Fabernek szóló relé"}

_zar = threading.Lock()
#: a fojtás folyamaton belüli állapota (tárolónként): {tár-kulcs: (utolsó írás ideje, atadva_ig)}
_FOJTAS: dict[object, tuple[datetime, int | None]] = {}


def _tar_kulcs(tar) -> object:
    """A fojtás kulcsa: a `pgtar.kv()` hívásonként új `PgKv`-t ad, ezért a Postgres-tár a DSN-jével azonosul (az
    `id()` minden lekérdezésnél más volna, és a fojtás sosem fogna); a memória-tár a példányával."""
    return ("pg", tar.dsn) if isinstance(tar, pgtar.PgKv) else id(tar)


def _fojtas_nullaz() -> None:
    """Tesztekhez: a folyamaton belüli fojtás felejt."""
    with _zar:
        _FOJTAS.clear()


def _most(most: datetime | None) -> datetime:
    return most or datetime.now(timezone.utc)


def _ido(v) -> datetime | None:
    if not v:
        return None
    try:
        t = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _helyi(t: datetime | None) -> str:
    """A Kommandant órája szerint (Budapest): „12-02 20:44”."""
    if t is None:
        return "?"
    try:
        from zoneinfo import ZoneInfo
        t = t.astimezone(ZoneInfo("Europe/Budapest"))
    except Exception:  # noqa: BLE001
        pass
    return t.strftime("%m-%d %H:%M")


def _kor(mp: float | None) -> str:
    """Eltelt idő magyarul: „14 mp”, „7 perc”, „3 óra 12 perc”."""
    if mp is None:
        return "?"
    mp = max(0, int(mp))
    if mp < 120:
        return f"{mp} mp"
    if mp < 3600:
        return f"{mp // 60} perc"
    ora, perc = divmod(mp // 60, 60)
    return f"{ora} óra {perc} perc" if perc else f"{ora} óra"


def _kora(mp: float | None) -> str:
    """Birtokos alak („… -e kérdezte”): „14 mp-e”, „7 perce”, „3 órája”, „3 óra 12 perce”."""
    k = _kor(mp)
    if k.endswith("mp"):
        return k + "-e"
    if k.endswith("óra"):
        return k[:-1] + "ája"
    return k + "e" if k != "?" else k


def _tar(tar):
    return tar if tar is not None else pgtar.kv()


# ══ 1. A GÉPI FABER LEKÉRDEZÉSE: életjel + átadás ════════════════════════════════════════════════════════════════

def jegyez(sorok: list[dict], *, most: datetime | None = None, tar=None) -> bool:
    """A gépi Faber hitelesített lekérdezése: az életjel (most) és a válaszban átadott legnagyobb 'faber' azonosító.
    Fojtva (`IRAS_FOJTAS_S`), kivéve, ha új relét adott át. → írt-e. Sosem dob."""
    try:
        most = _most(most)
        tar = _tar(tar)
        ids = [int(r["id"]) for r in sorok or [] if r.get("recipient") == "faber" and r.get("id") is not None]
        ig = max(ids) if ids else None
        kulcs = _tar_kulcs(tar)
        with _zar:                      # csak a döntés a záron belül; a tár írása kívül (lassú DB ne tartsa a zárat)
            utolso = _FOJTAS.get(kulcs)
            if utolso is not None:
                t, regi_ig = utolso
                uj_tetel = ig is not None and (regi_ig is None or ig > regi_ig)
                if not uj_tetel and (most - t).total_seconds() < IRAS_FOJTAS_S:
                    return False
            ismert = [x for x in (ig, utolso[1] if utolso else None) if x is not None]
            _FOJTAS[kulcs] = (most, max(ismert) if ismert else None)
        regi = tar.olvas(KV_KULCS) or {}
        regi_ig = regi.get("atadva_ig")
        jeloltek = [int(x) for x in (regi_ig, ig) if x is not None]
        uj_ig = max(jeloltek) if jeloltek else None
        tar.ir(KV_KULCS, {"ido": most.isoformat(), "atadva_ig": uj_ig,
                          "atadva_ido": most.isoformat() if uj_ig is not None and uj_ig != regi_ig
                          else regi.get("atadva_ido")})
        return True
    except Exception as e:  # noqa: BLE001 — a mérés hibája a postát nem viheti el
        logger.warning("faber_kezbesites: a lekérdezés nem jegyezhető: %s", e)
        return False


def lekerdezes(request, sorok: list[dict], *, most: datetime | None = None, tar=None) -> bool:
    """A server.py `GET /api/messages?recipient=faber` útja: csak a munkáskulccsal hitelesített lekérdezés számít a
    Faber életjelének (a kabin sütis olvasása nem). Sosem dob."""
    try:
        import api_kapu
        if not api_kapu.munkas_e(request):
            return False
    except Exception as e:  # noqa: BLE001
        logger.debug("faber_kezbesites: a lekérdező nem azonosítható (%s)", e)
        return False
    return jegyez(sorok, most=most, tar=tar)


def gep_posta(tar=None) -> dict | None:
    """A gépi Faber utolsó jegyzett lekérdezése ({ido, atadva_ig, atadva_ido}), vagy None. Hibánál None."""
    try:
        return _tar(tar).olvas(KV_KULCS)
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_kezbesites: a tár nem olvasható: %s", e)
        return None


# ══ 2. EGY RELÉ ÁLLAPOTA: elküldve → átvéve → feldolgozva ═══════════════════════════════════════════════════════

def _tartalom(message: str) -> tuple[str, dict]:
    """A relé törzse (tipus, adat). Csak megjelenítéshez és a válasz kötéséhez — döntés nem épül rá, ezért az aláírást
    itt nem nézzük (a Faber nézi). Hibánál ("ismeretlen", {})."""
    try:
        t = json.loads(json.loads(message)["torzs"])
        if t.get("tipus") == "szandek":
            a = json.loads(t.get("adat") or "{}")
            return str(a.get("szandek") or "szandek"), a
        return str(t.get("tipus") or "ismeretlen"), {"adat": t.get("adat")}
    except (ValueError, KeyError, TypeError):
        return "ismeretlen", {}


_IDEZETT = re.compile(r"„([^”]{8,})")


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _sorok(get_db, sql: str, param: tuple) -> list[dict]:
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute(sql, param).fetchall()]
    finally:
        conn.close()


def _valasz(get_db, relay_id: int, fajta: str, adat: dict, *, sorrend: bool = True) -> dict | None:
    """Az átvétel utáni Faber-sor, ami a reléhez köthető: kívánságnál az idézett szöveg (`idezet`), különben — ha a
    hívó a lekérdezésből tudja, hogy a Faber átvette (`sorrend=True`) — az első Faber-sor a relé után (`sorrend`)."""
    sorok = _sorok(get_db, "SELECT id, timestamp, subject, message FROM messages WHERE sender = 'faber' AND id > ? "
                           "ORDER BY id LIMIT 60", (int(relay_id),))
    if not sorok:
        return None
    szoveg = _norm(adat.get("szoveg"))
    if fajta == "kivansag" and szoveg:
        for r in sorok:
            msg = str(r.get("message") or "")
            if r["subject"] == "faber:uzenet":
                m = _IDEZETT.search(msg)
                eleje = _norm(m.group(1))[:60] if m else ""
                if eleje and szoveg.startswith(eleje):
                    return {"id": r["id"], "ido": r["timestamp"], "targy": r["subject"], "kotes": "idezet"}
            elif r["subject"] == "faber:kapu":
                try:
                    kv = _norm(json.loads(msg).get("kivansag"))
                except (ValueError, AttributeError):
                    kv = ""
                if kv and szoveg[:80] and kv.startswith(szoveg[:80]):
                    return {"id": r["id"], "ido": r["timestamp"], "targy": r["subject"], "kotes": "idezet"}
    if not sorrend:
        return None
    r = sorok[0]
    return {"id": r["id"], "ido": r["timestamp"], "targy": r["subject"], "kotes": "sorrend"}


def _relay_allapot_sorbol(get_db, r: dict, posta: dict | None) -> dict:
    """A lekérdezés (`atadva_ig`) mondja meg az átvételt; a kívánságot idéző Faber-válasz maga is bizonyítja (akkor is,
    ha a lekérdezést a Bridge nem jegyezte — pl. a mérés előtti relé). Sorrend szerinti kötés csak mért átvétel után."""
    fajta, adat = _tartalom(str(r.get("message") or ""))
    d = {"relay": int(r["id"]), "fajta": fajta, "elkuldve": r.get("timestamp"), "allapot": "elkuldve"}
    ig = (posta or {}).get("atadva_ig")
    atveve = ig is not None and int(r["id"]) <= int(ig)
    if atveve:
        d["allapot"] = "atveve"
        d["atveve_legkesobb"] = (posta or {}).get("atadva_ido")
    v = _valasz(get_db, int(r["id"]), fajta, adat, sorrend=atveve)
    if v is not None:
        d["allapot"] = "feldolgozva"
        d["valasz"] = v
    return d


def relay_allapot(get_db, relay_id: int, *, tar=None) -> dict:
    """Egy Fabernek szóló relé állapota: elkuldve | atveve | feldolgozva | nincs, a mért időkkel és a mondattal.
    Sosem dob: hibánál `allapot: None` és a hiba."""
    try:
        sor = _sorok(get_db, "SELECT id, timestamp, subject, message FROM messages WHERE id = ? AND "
                             "recipient = 'faber'", (int(relay_id),))
        if not sor:
            d = {"relay": int(relay_id), "allapot": "nincs"}
        else:
            d = _relay_allapot_sorbol(get_db, sor[0], gep_posta(tar))
        d["mondat"] = relay_mondat(d)
        return d
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_kezbesites: a #%s relé állapota nem mérhető: %s", relay_id, e)
        return {"relay": relay_id, "allapot": None, "hiba": f"{type(e).__name__}: {e}",
                "mondat": f"A #{relay_id} relé állapotáról nincs mért adat (a mérés hibázott)."}


def relay_mondat(d: dict) -> str:
    """Egy relé állapota egy kijelentő mondatban, a Kommandant órája szerint."""
    rid, a = d.get("relay"), d.get("allapot")
    if a == "nincs":
        return f"A #{rid} nem Fabernek szóló relé, vagy nincs ilyen sor a Bridge-en."
    fej = f"A #{rid} ({d.get('fajta') or '?'}, {_helyi(_ido(d.get('elkuldve')))})"
    if a == "elkuldve":
        return f"{fej}: elküldve, sorban áll; a gépi Faber még nem vette át."
    if a == "atveve":
        return f"{fej}: átvéve (legkésőbb {_helyi(_ido(d.get('atveve_legkesobb')))}); a Faber válasza még nincs a Bridge-en."
    if a == "feldolgozva":
        v = d.get("valasz") or {}
        kotes = ("a válasz idézi a kívánságot" if v.get("kotes") == "idezet"
                 else "az átvétel utáni első Faber-sor; a Faber a válaszát nem köti a reléhez")
        return f"{fej}: feldolgozva — a Faber a #{v.get('id')} sorban válaszolt ({v.get('targy')}, " \
               f"{_helyi(_ido(v.get('ido')))}; {kotes})."
    return d.get("mondat") or f"A #{rid} relé állapotáról nincs mért adat."


# ══ 3. A FABER ÁLLAPOTA: él-e, hol fut, mit vett át ═════════════════════════════════════════════════════════════

def allapot(get_db, *, most: datetime | None = None, tar=None, sor=None, n: int = UTOLSO_RELEK) -> dict:
    """A Faber mért állapota: a gépi Faber lekérdezése, a felhős Faber életjele, a futás helye, a műhelyek gazdája, a
    legutóbbi relék állapota, a függő relék, az utolsó Faber-sor, és a mondatok. Sosem dob; ahol nincs mérés, None."""
    most = _most(most)
    d: dict = {"meres": most.isoformat(), "tar": "postgres" if pgtar.van() else "memoria", "hibak": []}

    posta = gep_posta(tar)
    t = _ido((posta or {}).get("ido"))
    kor = (most - t).total_seconds() if t else None
    d["gep"] = None if t is None else {
        "utolso_lekerdezes": t.isoformat(), "kora_mp": int(kor), "el": kor <= GEP_ELO_S,
        "atadva_ig": (posta or {}).get("atadva_ig"), "atadva_ido": (posta or {}).get("atadva_ido"), "mod": GEP_MOD}

    d["felho"] = None
    d["muhelyek"] = {}
    try:
        import faber_sor
        s = sor or faber_sor.sor()
        jel = (s.eletjel_olvas() or {}).get("felho")
        ft = _ido((jel or {}).get("ido"))
        if ft is not None:
            fk = (most - ft).total_seconds()
            d["felho"] = {"utolso": ft.isoformat(), "kora_mp": int(fk), "el": fk <= FELHO_ELO_S,
                          "info": (jel or {}).get("info") or {}, "mod": FELHO_MOD}
        d["muhelyek"] = {r: faber_sor.gazda(r) for r in ("bridge", "echolot", "statdata", "studio", "memoria-rag")}
    except Exception as e:  # noqa: BLE001
        d["hibak"].append(f"a felhős Faber életjele nem olvasható: {type(e).__name__}")

    d["hely"] = [h for h, x in (("gep", d["gep"]), ("felho", d["felho"])) if x and x.get("el")]

    d["relek"], d["fuggo"], d["utolso_faber_sor"] = [], None, None
    try:
        relek = _sorok(get_db, "SELECT id, timestamp, subject, message FROM messages WHERE recipient = 'faber' "
                               "ORDER BY id DESC LIMIT ?", (int(n),))
        d["relek"] = [_relay_allapot_sorbol(get_db, r, posta) for r in relek]
        for r in d["relek"]:
            r["mondat"] = relay_mondat(r)
        ig = (posta or {}).get("atadva_ig")
        if posta is not None:
            fuggo = _sorok(get_db, "SELECT id, timestamp FROM messages WHERE recipient = 'faber' AND id > ? "
                                   "ORDER BY id", (int(ig or 0),))
            d["fuggo"] = {"db": len(fuggo), "legregebbi": fuggo[0]["id"] if fuggo else None,
                          "legregebbi_ido": fuggo[0]["timestamp"] if fuggo else None}
        u = _sorok(get_db, "SELECT id, timestamp, subject FROM messages WHERE sender = 'faber' ORDER BY id DESC "
                           "LIMIT 1", ())
        d["utolso_faber_sor"] = u[0] if u else None
    except Exception as e:  # noqa: BLE001
        d["hibak"].append(f"a Bridge postája nem olvasható: {type(e).__name__}")

    d["mondatok"] = _mondatok(d, most)
    return d


def _mondatok(d: dict, most: datetime) -> list[str]:
    m: list[str] = []
    g = d.get("gep")
    if g is None:
        m.append("A gépi Faber lekérdezéséről nincs mért adat: a Bridge még egyet sem jegyzett"
                 + (" (a tár memória: újraindulásig él)." if d.get("tar") == "memoria" else "."))
    elif g["el"]:
        m.append(f"A gépi Faber él: {_kora(g['kora_mp'])} kérdezte a Bridge-et ({GEP_MOD}).")
    else:
        m.append(f"A gépi Faber {_kor(g['kora_mp'])} óta nem kérdezte a Bridge-et (utolsó lekérdezés: "
                 f"{_helyi(_ido(g['utolso_lekerdezes']))}); a neki szóló relé addig sorban áll.")
    f = d.get("felho")
    if f is None:
        m.append("A felhős Faberről nincs életjel.")
    else:
        m.append(f"A felhős Faber utolsó életjele {_kora(f['kora_mp'])} volt"
                 + ("" if f["el"] else " — most nem jelez") + ".")
    if d.get("hely"):
        m.append("Most él: " + " és ".join("a gépen" if h == "gep" else "a felhőben" for h in d["hely"]) + ".")
    elif g is not None or f is not None:
        m.append("Most egyik helyen sem mértem élő Fabert.")
    felhos = sorted(r for r, gz in (d.get("muhelyek") or {}).items() if gz == "felho")
    if felhos:
        m.append("A felhős Faber műhelyei: " + ", ".join(felhos) + "; a többit a gépi Faber viszi.")
    fu = d.get("fuggo")
    if fu and fu.get("db"):
        lt = _ido(fu.get("legregebbi_ido"))
        m.append(f"{fu['db']} relé vár átvételre; a legrégebbi a #{fu['legregebbi']} "
                 f"({_kora((most - lt).total_seconds()) if lt else '?'} állt sorba).")
    for r in (d.get("relek") or [])[:3]:
        m.append(r["mondat"])
    u = d.get("utolso_faber_sor")
    if u:
        m.append(f"A Faber utolsó sora a Bridge-en: #{u['id']} ({u['subject']}, {_helyi(_ido(u['timestamp']))}).")
    for h in d.get("hibak") or []:
        m.append(f"Nincs mért adat: {h}.")
    m.append(SZABALY)
    return m


def szoveg(d: dict) -> str:
    return " ".join(d.get("mondatok") or [])


#: a régi nyugták mérés nélküli ígérete („pár másodpercen belül jelentkezik / felveszi”)
_IGERET = re.compile(r"(?:,| \(a gépeden fut,)? pár másodpercen belül (?:jelentkezik|felveszi)\)?")


def nyugta_meres(alap: str, *, most: datetime | None = None, tar=None) -> str:
    """A Kommandant közvetlen Faber-üzenetének nyugtája (Telegram, kabin). Ha a mérés szerint a gépi Faber most NEM
    kérdez, a „pár másodpercen belül” ígéret helyett a mért állapot: mióta nem kérdezett, és hogy a kérés sorban áll.
    Élő Fabernél és mérés nélkül (még nincs jegyzett lekérdezés) a nyugta változatlan. Sosem dob."""
    try:
        t = _ido((gep_posta(tar) or {}).get("ido"))
        if t is None:
            return alap
        kor = (_most(most) - t).total_seconds()
        if kor <= GEP_ELO_S:
            return alap
        return (f"{_IGERET.sub('', alap)} A gépi Faber {_kor(kor)} óta nem kérdezte a Bridge-et (utolsó: {_helyi(t)}): "
                f"a kérés sorban áll, és amint kérdez, felveszi.")
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_kezbesites: a nyugta mérése hibázott: %s", e)
        return alap


# ══ 4. A `faber` ESZKÖZ EREDMÉNYE ═══════════════════════════════════════════════════════════════════════════════

def nyugta(get_db, relay_id: int, szandek: str, *, tar=None, most: datetime | None = None) -> dict:
    """A Feldwebel/Leutnant/Coordinator `faber` eszközének eredménye a relé után: a relé száma, a MÉRT kézbesítés
    (most: elküldve), és a Faber állapota (`allapot` szándéknál teljesen, különben egy mondatban). Az `uzenet` kimondja,
    hogy a relé száma még nem átvétel. Sosem dob."""
    d: dict = {"ok": True, "relay": int(relay_id),
               "uzenet": (f"Sorba állítva a Fabernek (relé #{relay_id}; ez még nem átvétel). Ha él, felveszi, és "
                          f"Telegramon ő maga válaszol.")}
    try:
        d["kezbesites"] = relay_allapot(get_db, relay_id, tar=tar)
        a = allapot(get_db, most=most, tar=tar)
        if szandek == "allapot":
            d["faber"] = {k: a.get(k) for k in ("gep", "felho", "hely", "fuggo", "utolso_faber_sor", "tar")}
            d["faber"]["relek"] = [{k: r.get(k) for k in ("relay", "fajta", "allapot", "mondat")} for r in a["relek"]]
            d["jelentes"] = szoveg(a)
        else:
            d["jelentes"] = " ".join([a["mondatok"][0], d["kezbesites"]["mondat"], SZABALY])
    except Exception as e:  # noqa: BLE001
        logger.warning("faber_kezbesites: a nyugta mérése hibázott: %s", e)
        d["jelentes"] = f"A relé sorba állt (#{relay_id}); a Faber állapotáról most nincs mért adat. {SZABALY}"
    return d
