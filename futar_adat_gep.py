"""A FUTÁR GÉPI OLDALA az `adat_szinkron` művelethez (Opus-prompt 05, 2026-11-29) — a Kommandant gépén fut.

A Bridge a Railway-n él, a jegyzetmappa (Obsidian / Markdown) a Kommandant gépén. A Bridge aláírt kérése
(`adat_bekotes.futar_kerdez`: forrás + időbélyeg, ÚTVONAL NÉLKÜL) a futárhoz jut; ez a modul:
  1. a forrás nevéből a gépen beállított mappát veszi (`FUTAR_ADAT_MAPPAK`, JSON: {"obsidian": "/út/a/tárhoz"} —
     vagy a `FUTAR_ADAT_MAPPAK_FAJL` fájl, alapból `~/faber/adat_mappak.json`); a Bridge más mappát nem kérhet;
  2. példányosítja az átvett kapcsolót (`ObsidianConnector`, változatlanul), és a `since` óta változott jegyzeteket
     veszi — a tárból KIMUTATÓ szimbolikus linket kihagyja (az upstream követné: visszaküldendő);
  3. aláírt tételekben (`adat_tetel`, a futár HMAC-kulcsával, legfeljebb `TETEL_DOK` jegyzet / `TETEL_KAR` karakter)
     POST-olja a Bridge `/api/adat/futar` útjára, munkáskulccsal;
  4. a végén a futár szokott válasza: {"ok", "szoveg", "darab", "tetelek", "teljes"} (a Bridge ebből zárja a kört).

BEKÖTÉS A FUTÁRBA (~/faber/futar.py — a Kommandant élesíti; itt nem módosítjuk):
    MUVELETEK += ("adat_szinkron",); IDOKORLAT["adat_szinkron"] = 600
    # a `Futar._fut`-ban, a `vegrehajt` helyett ennél a műveletnél:
    import sys; sys.path.insert(0, "<a Bridge-repó útja>"); import futar_adat_gep
    e = futar_adat_gep.vegrehajt(kk["param"], kk["kerdes"], k=self.k, hatarido=kk["hatarido"],
                                 kuldo=futar_adat_gep.kuldo_gyar(faber.BRIDGE_API, faber._munkas_fejlec()))
A futár többi szabálya (egyszer futó kérés, határidő, legfeljebb 2 futás) változatlanul érvényes.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

_ITT = os.path.dirname(os.path.abspath(__file__))
if _ITT not in sys.path:
    sys.path.insert(0, _ITT)

logger = logging.getLogger("futar_adat_gep")

TIPUS = "adat_tetel"
TETEL_DOK = 50
TETEL_KAR = 1_500_000
DOK_MAX_KAR = 400_000
ALAP_FAJL = os.path.expanduser("~/faber/adat_mappak.json")
FORRASOK = ("obsidian",)


def alair(k: bytes, tipus: str, adat: str, ts: str) -> str:
    """A Bridge `faber_relay.alair` párja (a futár `alair`-jával azonos: a „@” \\u0040-ként megy)."""
    torzs = json.dumps({"tipus": tipus, "adat": adat, "ts": ts}, ensure_ascii=False).replace("@", "\\u0040")
    return json.dumps({"torzs": torzs, "sig": hmac.new(k, torzs.encode(), hashlib.sha256).hexdigest()},
                      ensure_ascii=False)


def mappak() -> dict[str, str]:
    """A gépen beállított forrás → mappa (a Bridge-től útvonal nem jön)."""
    nyers = (os.environ.get("FUTAR_ADAT_MAPPAK") or "").strip()
    if not nyers:
        fajl = os.environ.get("FUTAR_ADAT_MAPPAK_FAJL") or ALAP_FAJL
        if os.path.isfile(fajl):
            with open(fajl, encoding="utf-8") as f:
                nyers = f.read()
    try:
        d = json.loads(nyers) if nyers else {}
    except ValueError:
        return {}
    return {str(k): os.path.expanduser(str(v)) for k, v in (d or {}).items() if isinstance(v, str)}


def dokok(forras: str, mappa: str, tol: float | None):
    """A mappa `tol` óta változott jegyzetei a Bridge `adattar.Dok`-alakjában (szótár). A tárból kimutató
    szimbolikus link kimarad."""
    import atvett  # noqa: F401
    from openjarvis.connectors.obsidian import ObsidianConnector
    gyoker = Path(mappa).resolve()
    since = datetime.fromtimestamp(float(tol), tz=timezone.utc) if tol else None
    for d in ObsidianConnector(vault_path=str(gyoker)).sync(since=since):
        rel = d.doc_id.split(":", 1)[1] if ":" in d.doc_id else d.doc_id
        try:
            (gyoker / rel).resolve().relative_to(gyoker)
        except ValueError:
            logger.warning("futar_adat_gep: a tárból kimutató link kimarad: %s", rel[:120])
            continue
        ts = d.timestamp if d.timestamp.tzinfo else d.timestamp.replace(tzinfo=timezone.utc)
        yield {"doc_id": f"{forras}:{rel}", "tipus": d.doc_type or "note", "cim": d.title or rel,
               "szerzo": d.author or "", "idopont": ts.timestamp(), "url": d.url or "",
               "tartalom": (d.content or "")[:DOK_MAX_KAR]}


def kuldo_gyar(bridge_api: str, fejlec: dict, *, ut: str = "/api/adat/futar") -> Callable[[str], dict]:
    """A tétel POST-olója a Bridge felé (munkáskulcs a fejlécben). `bridge_api`: a futár `BRIDGE_API`-ja (…/api)."""
    import urllib.request
    alap = bridge_api.rstrip("/")
    alap = alap[:-4] if alap.endswith("/api") else alap

    def kuld(uzenet: str) -> dict:
        req = urllib.request.Request(alap + ut, json.dumps({"uzenet": uzenet}).encode(),
                                     {"Content-Type": "application/json", **fejlec})
        with urllib.request.urlopen(req, timeout=60) as v:
            return json.load(v)
    return kuld


def vegrehajt(param: dict, kerdes: str, *, k: bytes, kuldo: Callable[[str], dict], hatarido: float | None = None,
              mappak_: dict | None = None) -> dict:
    """Az `adat_szinkron` egy futása. Sosem dob; a válasz a futár szokott alakja."""
    t0 = time.monotonic()

    def ki(ok, szoveg="", hiba=None, **tobb):
        return {"ok": ok, "szoveg": szoveg, "hiba": hiba, "mp": round(time.monotonic() - t0, 1), **tobb}

    forras = str((param or {}).get("forras") or "")
    if forras not in FORRASOK:
        return ki(False, hiba=f"ismeretlen forrás: {forras[:40]}")
    m = (mappak_ if mappak_ is not None else mappak()).get(forras)
    if not m or not os.path.isdir(m):
        return ki(False, hiba=f"a gépen nincs beállítva mappa ehhez: {forras} (FUTAR_ADAT_MAPPAK)")
    tol = (param or {}).get("tol")
    tetel: list[dict] = []
    kar = darab = tetelek = 0
    teljes = True

    def ki_tetel() -> bool:
        nonlocal tetel, kar, tetelek
        if not tetel:
            return True
        uzenet = alair(k, TIPUS, json.dumps({"kerdes": kerdes, "sorszam": tetelek, "dokok": tetel}, ensure_ascii=False),
                       datetime.now(timezone.utc).isoformat())
        try:
            v = kuldo(uzenet)
        except Exception as e:  # noqa: BLE001 — a hiba a válaszba megy
            logger.warning("futar_adat_gep: a tétel nem ment át: %s", e)
            return False
        if not (v or {}).get("ok"):
            logger.warning("futar_adat_gep: a Bridge elutasította a tételt: %s", str((v or {}).get("hiba"))[:200])
            return False
        tetel, kar, tetelek = [], 0, tetelek + 1
        return True

    try:
        for d in dokok(forras, m, tol):
            if hatarido is not None and time.time() > hatarido - 20:
                teljes = False
                break
            tetel.append(d)
            kar += len(d["tartalom"])
            darab += 1
            if len(tetel) >= TETEL_DOK or kar >= TETEL_KAR:
                if not ki_tetel():
                    return ki(False, hiba="a tétel nem ment át a Bridge-re", darab=darab, tetelek=tetelek, teljes=False)
        if not ki_tetel():
            return ki(False, hiba="a tétel nem ment át a Bridge-re", darab=darab, tetelek=tetelek, teljes=False)
    except Exception as e:  # noqa: BLE001
        return ki(False, hiba=f"{type(e).__name__}: {str(e)[:300]}", darab=darab, tetelek=tetelek, teljes=False)
    return ki(True, f"{darab} jegyzet, {tetelek} tétel ({forras})" + ("" if teljes else " — a határidő miatt részleges"),
              darab=darab, tetelek=tetelek, teljes=teljes)
