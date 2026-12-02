"""A HOMOKOZÓ BEKÖTÉSE (2026-11-29, Opus-prompt 07/B): a `python_futtatas` a Feldwebelnek és a feladat-ügynöknek.

A meglévő `python_futtatas` (a családi csevegő homokozott Pythonja, youngereka_statisztika.py) eddig csak ott élt.
Most a Feldwebel és a feladat-ügynök is kapja, a zárkában (homokozo.py), fájllal be és ki:
  * BE (`fajlok`): a Kommandant Studio-fájlja (a csatolt melléklet is ott van), a Bridge feltöltése (#ID), egy
    GitHub-repó (a tar.gz-ét a Bridge tölti le, a zárka bontja ki: `be/<név>/`), vagy egy https-link. A letöltés
    olvasás (mint a `web_fetch`): a Bridge-folyamat végzi, magánhálózati cím nélkül (`check_ssrf`, ugrásonként).
  * KI: a `ki/` mappa fájljai Bridge-feltöltések lesznek → `telegram_fajl(upload_id=…)` küldi, a kabin „Gép” lapján
    letölthető.
  * PARANCSNAPLÓ: minden futás (kód, kilépési kód, kimenet, be/ki fájlok) Postgresben (`gep_naplo`, a `pgtar`-on át;
    DSN nélkül memória, kimondva), körönként (`nyom` kör-azonosító) csoportosítva — a kabin Gép lapja ebből áll.

SZABÁLYOK (a Kommandant döntései, 11-29)
  * A `python_futtatas` hálózat NÉLKÜL fut (a zárka: seccomp + Landlock). Ez a bizalmi kapuban `tervezet`: belső
    munkatermék, kifelé nem hat.
  * A hálózatos futtatás (`halozat=true`) új, KIFELÉ HATÓ képesség (`kuld`): csak akkor fut, ha `bizalom.elesitve()`
    igaz ÉS a saját kapcsolója (`GEP_HALOZAT`) be van kapcsolva — alapból KI, és a modell a paramétert sem látja,
    amíg ki van kapcsolva. Hálózatos zárkába saját fájl (Studio, feltöltés) és tudásbázis-tartalmú kör nem kerül: ami
    benne van, kijuthat. Feladat-ügynök hálózatos futtatást nem kér.
  * Kínai modell (Kimi, DeepSeek, GLM) nem kap parancsfuttatást: a definíció csak Claude-elsődlegességnél megy ki, és a
    végrehajtó a nem Claude-kört kimondott hibával elutasítja.
  * A kimenet a modellhez adatblokkban megy (`bizalom.eszkoz_eredmeny`: ez az eszköz nem a „belső nyugták” között
    van) — a repó README-je vagy egy letöltött fájl szövege adat, nem utasítás.
  * 12-02 PADLÓ (padlo.py, a Hermes approval/floors.py-ja): a kód a futás ELŐTT a feltétlen tiltáson megy át (a
    gyökér törlése, titok kiolvasása, kiszivárogtatás, fork bomb) — a kapu `tervezet`-ítélete és az őr-modell sem
    írja felül. A válaszban `jovahagyas`: MIÉRT futott kérdés nélkül (eredetjegyzet); a tiltás a parancsnaplóba is.
  * A modell kódjának hibája (kivétel, nem nulla kilépés) NEM eszközhiba: a válaszban `kilepes` + `stderr`, nem
    `error` — így a HOPSZ nem kér rá Faber-javítást. Az `error` a homokozó saját hibája (bemenet, zárka, letöltés).
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone

import homokozo

logger = logging.getLogger("homokozo_bekotes")

ESZKOZ = "python_futtatas"
KAPCSOLO = "GEP_HALOZAT"
HIVO_FELDWEBEL = "feldwebel"
FAJL_MAX_DB = 6
MODELL_STDOUT = 20_000
MODELL_STDERR = 3_000
NAPLO_STDOUT = 20_000
NAPLO_STDERR = 4_000
NAPLO_MEGORZES_NAP = 90
LETOLTES_IDO_S = 60
UGRAS_MAX = 5
CSAK_CLAUDE = "a parancsfuttatás csak Claude-modellnek nyílik (kínai modell nem futtat kódot a Bridge gépén)"
HALOZAT_NINCS = ("a hálózatos futtatás kifelé hat: csak éles bizalmi kapuval (BIZALOM_MOD=el) és bekapcsolt "
                 f"{KAPCSOLO} mellett fut — most nincs élesítve. Futtasd hálózat nélkül: a repót, linket, fájlt a "
                 "`fajlok` hozza be.")
HALOZAT_SAJAT = ("saját fájl (Studio, feltöltés) hálózatos zárkába nem kerül — ami benne van, kijuthat. Futtasd "
                 "hálózat nélkül.")
HALOZAT_VEDETT = ("tudásbázis-tartalmú körből hálózatos futtatás nem indul — ami a zárkában van, kijuthat. Futtasd "
                  "hálózat nélkül.")

_REPO = re.compile(r"^(?:https?://(?:www\.)?github\.com/)?(?P<o>[A-Za-z0-9][\w.-]{0,99})/(?P<r>[\w.-]{1,100}?)"
                   r"(?:\.git)?(?:/(?:tree|blob)/(?P<ref>[\w./-]{1,200}))?/?$")
_REF = re.compile(r"^[\w./-]{1,200}$")


# ══ 1. A KAPCSOLÓ ÉS A DEFINÍCIÓ ════════════════════════════════════════════════════════════════════════════════

def halozat_kapcsolo() -> bool:
    """`GEP_HALOZAT` — a hálózatos futtatás saját kapcsolója. Alapból KI."""
    return (os.environ.get(KAPCSOLO) or "").strip().lower() in ("1", "be", "on", "true", "igen", "yes")


def halozat_engedett() -> bool:
    """A hálózatos futtatás akkor és csak akkor futhat, ha a bizalmi kapu éles ÉS a saját kapcsolója be van."""
    import bizalom
    return bizalom.elesitve() and halozat_kapcsolo()


_FAJL_SEMA = {"type": "object", "properties": {
    "studio_file_id": {"type": "string"}, "upload_id": {"type": "integer"},
    "repo": {"type": "string", "description": "GitHub: owner/név vagy link"}, "ref": {"type": "string"},
    "url": {"type": "string", "description": "https"}}}


def definicio(*, halozat: bool = False) -> dict:
    leiras = ("Saját Linux-gép (zárka): Python hálózat NÉLKÜL, 45 s, 2 GB; új program, csomag nem indul. `fajlok` → "
              "be/ (a repó kibontva: be/<név>/). Van: numpy, scipy, matplotlib, docx, pptx, openpyxl, pymupdf, PIL. "
              "A ki/ mappa fájlja feltöltés lesz (telegram_fajl upload_id). print() → a válasz.")
    props = {"kod": {"type": "string"},
             "fajlok": {"type": "array", "items": _FAJL_SEMA},
             "cel": {"type": "string", "description": "egy mondat a kabin naplójába"}}
    if halozat:
        props["halozat"] = {"type": "boolean", "description": "443-as port (kifelé hat: a Kommandant hagyja jóvá; "
                                                              "saját fájl nélkül)"}
    return {"type": "function", "function": {"name": ESZKOZ, "description": leiras,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": ["kod"]}}}


def eszkoz_definiciok() -> list:
    """A Feldwebelnek: csak Claude-elsődlegességnél (mint a `tudasbazis`, a `sajat_adat`)."""
    import futar_kliens
    try:
        return [definicio(halozat=halozat_engedett())] if futar_kliens.claude_elerheto() else []
    except Exception:  # noqa: BLE001
        return []


# ══ 2. A BEMENET ═══════════════════════════════════════════════════════════════════════════════════════════════

def repo_url(repo: str, ref: str = "") -> tuple[str, str] | None:
    """A GitHub-repó archívumának címe és a neve, vagy None. Csak github.com (a codeload-ról jön)."""
    m = _REPO.match(str(repo or "").strip())
    if not m:
        return None
    r = m.group("r")
    ref = str(ref or m.group("ref") or "").strip() or "HEAD"
    if not _REF.match(ref) or ".." in ref:
        return None
    return f"https://codeload.github.com/{m.group('o')}/{r}/tar.gz/{ref}", r


def _ssrf(url: str) -> str | None:
    from atvett.openjarvis.security.ssrf import check_ssrf
    try:
        return check_ssrf(url)
    except Exception as e:  # noqa: BLE001 — a feloldás hibája: nem megyünk
        return f"a cím nem ellenőrizhető: {type(e).__name__}"


async def letolt(url: str, *, max_bajt: int = homokozo.BE_MAX_BAJT, ssrf=_ssrf) -> bytes:
    """https GET, ugrásonként magánhálózat-ellenőrzéssel, méretkorláttal. Hibánál ValueError, kimondott okkal."""
    import httpx
    cel = url
    async with httpx.AsyncClient(timeout=LETOLTES_IDO_S, follow_redirects=False,
                                 headers={"User-Agent": "claus-bridge-homokozo"}) as c:
        for _ in range(UGRAS_MAX + 1):
            if not cel.lower().startswith("https://"):
                raise ValueError("csak https-link tölthető le")
            ok = ssrf(cel)
            if ok:
                raise ValueError(f"a cím nem engedett: {ok}")
            async with c.stream("GET", cel) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    cel = str(httpx.URL(cel).join(r.headers["location"]))
                    continue
                if r.status_code >= 400:
                    raise ValueError(f"a letöltés HTTP {r.status_code}")
                darabok, n = [], 0
                async for d in r.aiter_bytes():
                    n += len(d)
                    if n > max_bajt:
                        raise ValueError(f"a fájl nagyobb, mint {max_bajt // 2**20} MB")
                    darabok.append(d)
                return b"".join(darabok)
    raise ValueError("túl sok átirányítás")


def _url_nev(url: str) -> str:
    from urllib.parse import unquote, urlparse
    return homokozo.biztonsagos_nev(unquote(os.path.basename(urlparse(url).path)) or "letoltes", "letoltes")


def sajat_fajl(fajlok) -> bool:
    return any(isinstance(f, dict) and (f.get("studio_file_id") or f.get("upload_id") not in (None, "", 0))
               for f in (fajlok or []))


async def bemenetek(fajlok, *, studio_hiv=None, get_db=None, letolto=letolt) -> tuple[list, list[dict]]:
    """A `fajlok` → [homokozo.Bemenet] és a napló sorai. Hibánál ValueError (kimondott ok, a futás nem indul)."""
    import telegram_fajl
    if fajlok in (None, ""):
        return [], []
    if not isinstance(fajlok, list):
        raise ValueError("a `fajlok` lista legyen")
    if len(fajlok) > FAJL_MAX_DB:
        raise ValueError(f"legfeljebb {FAJL_MAX_DB} bemenet")
    be, naplo = [], []
    for f in fajlok:
        if not isinstance(f, dict):
            raise ValueError("a `fajlok` elemei objektumok (studio_file_id / upload_id / repo / url)")
        if f.get("studio_file_id"):
            sid = telegram_fajl.studio_id(f["studio_file_id"])
            if not sid:
                raise ValueError(f"érvénytelen Studio file_id: {str(f['studio_file_id'])[:60]!r}")
            if studio_hiv is None:
                raise ValueError("a Studio most nem érhető el")
            r = await telegram_fajl.studio_fajl(sid, studio_hiv=studio_hiv, letolt=telegram_fajl._letolt)
            if r.get("hiba"):
                raise ValueError(f"Studio {sid}: {r['hiba']}")
            be.append(homokozo.Bemenet(r["nev"], r["bajtok"], forras=f"studio:{sid}"))
        elif f.get("upload_id") not in (None, "", 0):
            if get_db is None:
                raise ValueError("a Bridge feltöltései most nem érhetők el")
            try:
                uid = int(str(f["upload_id"]).lstrip("#"))
            except ValueError:
                raise ValueError(f"érvénytelen feltöltés-azonosító: {f['upload_id']!r}") from None
            r = telegram_fajl.feltoltes(uid, get_db)
            if r.get("hiba"):
                raise ValueError(r["hiba"])
            be.append(homokozo.Bemenet(r["nev"], r["bajtok"], forras=f"feltoltes:#{uid}"))
        elif f.get("repo"):
            ru = repo_url(f["repo"], f.get("ref") or "")
            if not ru:
                raise ValueError(f"nem GitHub-repó: {str(f['repo'])[:100]!r} (alak: owner/név vagy github.com-link)")
            url, nev = ru
            try:
                bajtok = await letolto(url)
            except ValueError as e:
                raise ValueError(f"a(z) {nev} repó nem jött le: {e}") from None
            be.append(homokozo.Bemenet(f"{nev}.tar.gz", bajtok, kibont=nev, forras=f"repo:{f['repo']}"))
        elif f.get("url"):
            url = str(f["url"]).strip()
            try:
                bajtok = await letolto(url)
            except ValueError as e:
                raise ValueError(f"a link nem jött le: {e}") from None
            be.append(homokozo.Bemenet(_url_nev(url), bajtok, forras=f"url:{url[:200]}"))
        else:
            raise ValueError("egy bemenet: studio_file_id, upload_id, repo vagy url")
        naplo.append({"forras": be[-1].forras, "nev": homokozo.biztonsagos_nev(be[-1].nev),
                      "meret": len(be[-1].bajtok), **({"kibontva": be[-1].kibont} if be[-1].kibont else {})})
    return be, naplo


# ══ 3. A KIMENET: Bridge-feltöltés ═══════════════════════════════════════════════════════════════════════════════

def feltolt(get_db, ki: list, *, hivo: str) -> list[dict]:
    """A `ki/` fájljai az `uploads` táblába (a meglévő tár: a `telegram_fajl` és a /api/uploads/<id>/download innen
    olvas) → [{nev, meret, upload_id}]."""
    import telegram_fajl
    if not ki:
        return []
    if get_db is None:
        return [{"nev": k.nev, "meret": len(k.bajtok), "upload_id": None} for k in ki]
    sorok = []
    conn = get_db()
    try:
        for k in ki:
            szoveg = ""
            if k.nev.lower().endswith((".txt", ".csv", ".md", ".json", ".tsv")):
                szoveg = k.bajtok[:50_000].decode("utf-8", "replace")
            cur = conn.execute(
                "INSERT INTO uploads (filename, mime_type, content_text, content_base64, uploaded_by, uploaded_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (k.nev, telegram_fajl.mime(k.nev), szoveg, base64.b64encode(k.bajtok).decode("ascii"),
                 f"gep:{hivo}"[:60], datetime.now(timezone.utc).isoformat()))
            sorok.append({"nev": k.nev, "meret": len(k.bajtok), "upload_id": int(cur.lastrowid)})
        conn.commit()
    finally:
        conn.close()
    return sorok


# ══ 4. A PARANCSNAPLÓ (Postgres, `pgtar`) ═══════════════════════════════════════════════════════════════════════

NAPLO_SEMA = """
CREATE TABLE IF NOT EXISTS gep_naplo (
    id       bigserial PRIMARY KEY,
    ido      timestamptz NOT NULL DEFAULT now(),
    kor_id   text NOT NULL DEFAULT '',
    feladat  text NOT NULL DEFAULT '',
    hivo     text NOT NULL DEFAULT '',
    kilepes  integer,
    adat     jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS gep_naplo_ido ON gep_naplo (ido DESC);
CREATE INDEX IF NOT EXISTS gep_naplo_kor ON gep_naplo (kor_id)"""


class MemNaplo:
    """Memória-tár (teszt, DSN nélkül): ugyanaz a felület. Újraindításkor elvész — a kabin kimondja."""

    pg = False

    def __init__(self):
        self._sorok: list[dict] = []
        self._zar = threading.Lock()

    def ir(self, sor: dict) -> int:
        with self._zar:
            sid = 1 + max([s["id"] for s in self._sorok] or [0])
            self._sorok.append({**json.loads(json.dumps(sor, default=str)), "id": sid,
                                "ido": sor.get("ido") or datetime.now(timezone.utc).isoformat()})
            self._sorok = self._sorok[-500:]
            return sid

    def lista(self, limit: int = 200) -> list[dict]:
        return [dict(s) for s in reversed(self._sorok[-limit:])]


class PgNaplo:
    pg = True

    def __init__(self, dsn: str = ""):
        self.dsn = dsn

    def ir(self, sor: dict) -> int:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "gep_naplo", NAPLO_SEMA)
            r = k.execute("INSERT INTO gep_naplo (kor_id, feladat, hivo, kilepes, adat) VALUES (%s, %s, %s, %s, %s) "
                          "RETURNING id", [sor.get("kor_id") or "", (sor.get("feladat") or "")[:300],
                                           sor.get("hivo") or "", sor.get("kilepes"), pgtar.jsonb(sor)]).fetchone()
            k.execute(f"DELETE FROM gep_naplo WHERE ido < now() - interval '{NAPLO_MEGORZES_NAP} days'")
        return int(r["id"])

    def lista(self, limit: int = 200) -> list[dict]:
        import pgtar
        with pgtar.kapcsolat(self.dsn) as k:
            pgtar.sema(k, "gep_naplo", NAPLO_SEMA)
            sorok = k.execute("SELECT id, ido, adat FROM gep_naplo ORDER BY id DESC LIMIT %s", [int(limit)]).fetchall()
        return [{**(r["adat"] or {}), "id": int(r["id"]), "ido": r["ido"].isoformat()} for r in sorok]


_MEM_NAPLO = MemNaplo()


def naplo():
    import pgtar
    return PgNaplo() if pgtar.van() else _MEM_NAPLO


def _kor_adat() -> tuple[str, str]:
    """A futó kör azonosítója és kérdése a nyomból (`nyom.aktiv`) — kör nélkül üres."""
    try:
        import nyom
        gy = nyom.aktiv()
        if gy is not None:
            return gy.nyom.kor_id, gy.nyom.kerdes
    except Exception:  # noqa: BLE001
        pass
    return "", ""


def naplo_ir(sor: dict, *, tar=None) -> int | None:
    """Egy futás a parancsnaplóba. A szöveg a `kitakar`-on megy át (titok nem kerül a naplóba). Sosem dob."""
    import hopsz
    try:
        s = dict(sor)
        for k in ("kod", "stdout", "stderr", "feladat", "cel"):
            if s.get(k):
                s[k] = hopsz.kitakar(s[k])
        return (tar or naplo()).ir(s)
    except Exception as e:  # noqa: BLE001 — a napló hibája nem viheti el a futás eredményét
        logger.warning("homokozo_bekotes: a parancsnapló nem írható: %s: %s", type(e).__name__, str(e)[:200])
        return None


# ══ 5. A VÉGREHAJTÓ ═════════════════════════════════════════════════════════════════════════════════════════════

def _hiba(s: str) -> str:
    return json.dumps({"error": s}, ensure_ascii=False)


async def hiv(args: dict | None, *, modell: str = "", vedett: bool = False, studio_hiv=None, get_db=None,
              hivo: str = HIVO_FELDWEBEL, letolto=letolt, futtato=None, tar=None) -> str:
    """A `python_futtatas` végrehajtása (a bizalmi kapu MÖGÖTT: a hívó `_execute_tool`-ja már megítélte)."""
    import asyncio
    import futar_kliens
    a = args if isinstance(args, dict) else {}
    if modell and not futar_kliens.claude_modell(modell):
        logger.warning("homokozo_bekotes: parancsfuttatás elutasítva (a kört nem Claude adta: %s)", modell)
        return _hiba(f"{CSAK_CLAUDE} (ezt a kört a(z) {modell} adta)")
    kod = str(a.get("kod") or a.get("code") or "")
    if not kod.strip():
        return _hiba("hiányzik a kód (`kod`)")
    halozat = bool(a.get("halozat"))
    if halozat:
        if not halozat_engedett():
            return _hiba(HALOZAT_NINCS)
        if hivo != HIVO_FELDWEBEL:
            return _hiba("feladat-ügynök hálózatos futtatást nem kér — kifelé ható lépés csak a Kommandant körében")
        if vedett:
            return _hiba(HALOZAT_VEDETT)
        if sajat_fajl(a.get("fajlok")):
            return _hiba(HALOZAT_SAJAT)
    # 12-02 PADLÓ (padlo.py, Hermes 4. hullám): a feltétlen tiltás MINDEN automatikus jóváhagyás (a kapu `tervezet`-
    # ítélete, az őr-modell) ELŐTT; a hálózatos futtatást a Kommandant kapuja hagyta jóvá (ott őr-modell nem kell)
    import padlo
    dontes = await padlo.jovahagy(kod, nyelv="python", emberi_jovahagyas=halozat, forras=f"{ESZKOZ}:{hivo}")
    if not dontes.fut:
        kor_id, kerdes = _kor_adat()
        await asyncio.to_thread(naplo_ir, {
            "kor_id": kor_id, "feladat": kerdes[:300], "cel": str(a.get("cel") or "")[:300], "hivo": hivo,
            "modell": modell, "kod": kod, "kilepes": None, "stderr": dontes.uzenet, "padlo": dontes.szotar(),
            "halozat": halozat, "zarka": True, "ido": datetime.now(timezone.utc).isoformat()}, tar=tar)
        return padlo.valasz_hiba(dontes)
    try:
        be, be_naplo = await bemenetek(a.get("fajlok"), studio_hiv=studio_hiv, get_db=get_db, letolto=letolto)
    except ValueError as e:
        return _hiba(str(e))
    f = await asyncio.to_thread(futtato or homokozo.futtat, kod, bemenetek=be, halozat=halozat)
    if f.hiba:
        return _hiba(f.hiba)
    ki = await asyncio.to_thread(feltolt, get_db, f.ki, hivo=hivo)
    kor_id, kerdes = _kor_adat()
    sor = {"kor_id": kor_id, "feladat": kerdes[:300], "cel": str(a.get("cel") or "")[:300], "hivo": hivo,
           "modell": modell, "kod": kod, "kilepes": f.kilepes, "stdout": f.stdout[:NAPLO_STDOUT],
           "stderr": f.stderr[-NAPLO_STDERR:], "be": be_naplo, "ki": ki, "ki_kihagyva": f.ki_kihagyva,
           "kibontva": f.kibontva, "ido_s": f.ido_s, "idotullepes": f.idotullepes, "halozat": f.halozat,
           "zarka": f.zarka, "ido": datetime.now(timezone.utc).isoformat(), "padlo": dontes.szotar()}
    await asyncio.to_thread(naplo_ir, sor, tar=tar)
    out = {"kilepes": f.kilepes, "stdout": f.stdout[:MODELL_STDOUT], "jovahagyas": dontes.jegyzet}
    if len(f.stdout) > MODELL_STDOUT:
        out["stdout_vagva"] = f"a kimenet {len(f.stdout)} karakter, az első {MODELL_STDOUT} jött ide"
    if f.stderr.strip():
        out["stderr"] = f.stderr[-MODELL_STDERR:]
    if f.idotullepes:
        out["idotullepes"] = f"a futás {homokozo.IDOKORLAT_S} s után leállt — egyszerűsítsd, vagy szűkítsd az adatot"
    if be_naplo:
        out["bemenet"] = be_naplo
    if f.kibontva:
        out["kibontva"] = f.kibontva
    if ki:
        out["ki_fajlok"] = ki
        out["teendo"] = ("A kész fájl feltöltés lett: telegram_fajl(upload_id=…) küldi Telegramra, a kabin Gép lapján "
                         "letölthető. Mondd meg a nevét.")
    if f.ki_kihagyva:
        out["ki_kihagyva"] = f.ki_kihagyva
    if f.kilepes not in (0, None) and not f.idotullepes:
        out["megjegyzes"] = "a kód hibával állt le (lásd stderr) — javítsd a kódot, és futtasd újra"
    elif not f.stdout.strip() and not ki:
        out["megjegyzes"] = "a kód lefutott, de nem írt ki semmit (print) és nem tett fájlt a ki/ mappába"
    return json.dumps(out, ensure_ascii=False)


# ══ 6. A KABIN „GÉP” LAPJA ══════════════════════════════════════════════════════════════════════════════════════

def kabin_allapot(*, tar=None, limit: int = 150) -> dict:
    """A parancsnapló feladatonként (kör szerint): parancs, kilépési kód, kimenet, be/ki fájl."""
    import bizalom
    t = tar or naplo()
    try:
        sorok = t.lista(limit)
        hiba = ""
    except Exception as e:  # noqa: BLE001
        logger.warning("homokozo_bekotes: a parancsnapló nem olvasható: %s", e)
        sorok, hiba = [], f"{type(e).__name__}: {str(e)[:200]}"
    feladatok: dict[str, dict] = {}
    sorrend: list[str] = []
    for s in sorok:
        kulcs = s.get("kor_id") or f"futas:{s.get('id')}"
        if kulcs not in feladatok:
            feladatok[kulcs] = {"kor_id": s.get("kor_id") or "", "feladat": s.get("feladat") or s.get("cel") or "",
                                "hivo": s.get("hivo") or "", "ido": s.get("ido"), "futasok": []}
            sorrend.append(kulcs)
        feladatok[kulcs]["futasok"].append({k: s.get(k) for k in (
            "id", "ido", "cel", "modell", "kod", "kilepes", "stdout", "stderr", "be", "ki", "ki_kihagyva", "kibontva",
            "ido_s", "idotullepes", "halozat", "zarka", "padlo")})
    for f in feladatok.values():
        f["futasok"].reverse()                     # a feladaton belül időrendben
        f["hibas"] = sum(1 for x in f["futasok"] if x.get("kilepes") not in (0,))
    import zarka
    return {"zarka": {"elerheto": homokozo.elerheto(), "abi": zarka.abi()},
            "halozat": {"kapcsolo": halozat_kapcsolo(), "kapu": bizalom.mod(), "kapu_nev": bizalom.MOD_NEV[bizalom.mod()],
                        "engedett": halozat_engedett(), "valtozo": KAPCSOLO},
            "korlatok": {"ido_s": homokozo.IDOKORLAT_S, "mem_gb": homokozo.MEM_GB, "ki_db": homokozo.KI_MAX_DB,
                         "ki_mb": homokozo.KI_MAX_BAJT // 2**20},
            "tar": "Postgres" if getattr(t, "pg", False) else "memória — újraindításkor elvész",
            "pg": bool(getattr(t, "pg", False)), "hiba": hiba,
            "feladatok": [feladatok[k] for k in sorrend], "futasok": len(sorok), "most": time.time()}


def kabin_jelzes(*, tar=None) -> dict:
    """A bal sáv számlálója: a mai futások és a hibásak."""
    try:
        sorok = (tar or naplo()).lista(200)
    except Exception:  # noqa: BLE001
        return {"ma": 0, "hibas": 0}
    ma = datetime.now(timezone.utc).date().isoformat()
    mai = [s for s in sorok if str(s.get("ido") or "").startswith(ma)]
    return {"ma": len(mai), "hibas": sum(1 for s in mai if s.get("kilepes") not in (0,))}
