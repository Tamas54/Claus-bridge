"""WORD, PDF, POWERPOINT KITÖLTÉSE (2026-12-26) — a levélben jött űrlap kitöltve a válasz-piszkozathoz.

MIÉRT
-----
A Kommandant: „most már végre ki is tud tölteni bármit, ha kell? nem csak excelt, hanem mondjuk dokumentumot, esetleg
formátumos pdf-et is? vagy mondjuk ppt-t?” Az xlsx helyben megy (`xlsx_kitolto`); a Wordhöz, a PDF-hez és a PowerPointhoz a
motor a saját Studióban kész, csak a levél és a piszkozat felé nem volt út.

HOGYAN
------
A `gmail_tervezet` `kitoltes` mezője (Nachtschicht, feladat-ügynök, Feldwebel: ugyanaz az egy út), két lépésben:
  1. `mezok` nélkül: letölti a mellékletet, és felsorolja a kitölthető mezőket. Nem ír semmit.
  2. `mezok`-kel: levélmelléklet → Studio (`files upload_link` + PUT) → kitöltés (`forms fill`; pptx: `office deck text.set`)
     → letöltés a Studio saját címéről → a fájl visszaolvasása → a piszkozathoz csatolás SHA-256-tal
     (`xlsx_kitolto.piszkozathoz`: a meglévő, kézi piszkozat szövegéhez nem nyúl).
Kitalálás ellen: aláírást nem ír be; személyes adatot (születési adat, adószám, TAJ, bankszámla, igazolványszám) csak
megnevezett forrással (`forrasok`). Ami kimarad, a jelentésben áll, okkal. Csak determinisztikus Studio-művelet megy
(`nachtschicht.kitolto_engedett`); a `fill_assistant` és a mentett személyes profil nem.

MIT AD
------
`kitoltes`: {fajl, formatum, beirva, kihagyva, uresen, elveszett, ellenorizve}. „Beírva” csak az, amit a kész fájl
szövegéből is visszaolvasott. Kapcsoló: `DOK_KITOLTES` (alap: be). Titok (a feltöltő és a letöltő link) sem a naplóba, sem
az eredménybe nem kerül.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import unicodedata
import zipfile
from collections import Counter
from urllib.parse import urlsplit

import csatolmany_szoveg
from csatolmany_szoveg import Olvashatatlan
from xlsx_kitolto import csatolt_nev, piszkozathoz, tiszta

logger = logging.getLogger("dok_kitolto")

MIME = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".pdf": "application/pdf",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
MAX_BAJT = 25 * 1024 * 1024              # a Gmail csatolmánykorlátja
MAX_MEZO = 200
LETOLTES_S = 60
#: a mező típusa (Studio `formkit`), ami személyes adat; és ugyanez a feliratból (ékezet nélkül)
SZEMELYES_TIPUS = frozenset({"hu_tax_id", "taj", "hu_vat", "hu_bank", "iban"})
_SZEMELYES = re.compile(r"adoazonosito|adoszam|\badojel|\btaj\b|taj[- ]?szam|szulet|anyja|leanykori|szemelyi (?:ig|szam|azon)|"
                        r"szig\.? ?szam|igazolvany|utlevel|bankszamla|szamlaszam|\biban\b|tax id|date of birth|birth|passport")
_ALAIRAS = re.compile(r"\balair|\bsignature\b|\bsigned\b|\bszigno")
NINCS_FORRAS = "személyes adat forrás nélkül: üresen hagytam (a `forrasok`-ban nevezd meg, honnan tudod)"
ALAIRAS_OK = "aláírás: a Kommandant írja alá"


def bekapcsolva() -> bool:
    return os.environ.get("DOK_KITOLTES", "1").strip().lower() not in ("0", "ki", "off", "false", "nem")


def _norm(s) -> str:
    """Összevetéshez: ékezet nélkül, kisbetűvel."""
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())


def _tomor(s) -> str:
    """Csak a betűk és a számok: a tördelés, az elválasztójel és a dátum írásmódja ne számítson."""
    return "".join(c for c in unicodedata.normalize("NFC", str(s or "").lower()) if c.isalnum())


# ══ A STUDIO ═══════════════════════════════════════════════════════════════════════════════════════════════════

async def _studio(forras, eszkoz: str, parameterek: dict) -> dict:
    """Egy engedett Studio-hívás → a válasz objektuma. A Studio hibája kivétel, a saját szavával."""
    import nachtschicht
    ok = nachtschicht.kitolto_engedett(eszkoz, parameterek)
    if ok:
        raise PermissionError(ok)
    nyers = await forras.studio_kitolto(eszkoz, parameterek)
    try:
        d = json.loads(nyers)
    except (TypeError, ValueError):
        raise RuntimeError(f"a Studio válasza nem értelmezhető ({str(nyers)[:120]})") from None
    if not isinstance(d, dict) or d.get("hiba") or d.get("error"):
        raise RuntimeError("a Studio hibát adott: " + str((d.get("hiba") or d.get("error")) if isinstance(d, dict) else d)[:300])
    if d.get("status") in ("queued", "running"):
        raise RuntimeError("a Studio 45 másodperc alatt nem készült el, még dolgozik; próbáld újra pár perc múlva")
    return d


async def _fel(forras, adat: bytes, nev: str, mime: str) -> tuple[str, set[str]]:
    """A fájl a Studióba → (file_id, a Studio saját címei: honnan tölthető le az eredmény)."""
    import kulso_mcp
    link = await _studio(forras, "files", {"action": "upload_link", "title": nev})
    fel = await forras.feltolt(link["url"], adat, mime)
    if not (fel or {}).get("file_id"):
        raise RuntimeError("a Studio nem vette át a fájlt")
    return fel["file_id"], {urlsplit(u).hostname or "" for u in (kulso_mcp._url("studio"), link["url"])} - {""}


async def _le(forras, url: str, cimek: set[str]) -> bytes:
    """Az eredmény letöltése — csak https-en, csak a Studio saját címéről, átirányítás nélkül."""
    r = urlsplit(str(url or ""))
    if r.scheme != "https" or r.hostname not in cimek or r.username or r.port not in (None, 443):
        raise PermissionError(f"az eredmény nem a Studio címéről jönne ({r.hostname or 'nincs cím'}) — nem töltöttem le")
    return await asyncio.to_thread(getattr(forras, "letolt", None) or letolt, url)


def letolt(url: str) -> bytes:
    """urllib, nem httpx: a httpx a teljes URL-t naplózza, és az aláírt link titok."""
    import urllib.request

    class _NincsAtiranyitas(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(_NincsAtiranyitas).open(url, timeout=LETOLTES_S) as v:
            adat = v.read(MAX_BAJT + 1)
    except Exception as e:  # noqa: BLE001 — a hibaüzenetben se legyen ott a link
        raise RuntimeError(f"a kitöltött fájl letöltése nem ment ({type(e).__name__})") from None
    if len(adat) > MAX_BAJT:
        raise RuntimeError(f"a kitöltött fájl nagyobb {MAX_BAJT // 1024 // 1024} MB-nál, levélhez nem csatolható")
    return adat


# ══ A MEZŐK ════════════════════════════════════════════════════════════════════════════════════════════════════

def _fajta(felirat: str, tipus: str = "") -> str:
    """„alairas” | „szemelyes” | „”."""
    f = _norm(felirat)
    if tipus == "signature" or _ALAIRAS.search(f):
        return "alairas"
    return "szemelyes" if tipus in SZEMELYES_TIPUS or _SZEMELYES.search(f) else ""


def _urlap_mezok(d: dict) -> list[dict]:
    """A `forms recognize` mezőlistája a mi alakunkban."""
    ki = []
    for f in ((d.get("data") or {}).get("fields") or [])[:MAX_MEZO]:
        nev = str(f.get("name") or "")
        if nev:
            felirat = str(f.get("label") or nev)
            ki.append({"mezo": nev, "felirat": tiszta(felirat, 120), "tipus": str(f.get("type") or "text"),
                       "fajta": _fajta(f"{felirat} {nev}", str(f.get("type") or "")),
                       **({"valaszthato": [str(o)[:80] for o in f["options"][:20]]} if f.get("options") else {})})
    return ki


def _dia_helyek(adat: bytes) -> list[dict]:
    """A pptx írható helyei: `dia/alakzat` és `dia/alakzat/sor,oszlop` (1-től), a mostani szöveggel. Az alakzat száma a
    pptx saját azonosítója — a Studio `text.set`-je ugyanezt kéri."""
    from pptx import Presentation
    ki: list[dict] = []

    def jar(alakzatok, dia: int):
        for a in alakzatok:
            if hasattr(a, "shapes"):
                jar(a.shapes, dia)
            elif getattr(a, "has_table", False):
                racs = [[c.text.strip() for c in s.cells] for s in a.table.rows]
                for r, sor in enumerate(racs):
                    for o, t in enumerate(sor):
                        cimke = " / ".join(x for x in (sor[0] if o else "", racs[0][o] if r else "") if x)
                        ki.append({"mezo": f"{dia}/{a.shape_id}/{r + 1},{o + 1}", "felirat": tiszta(cimke, 120), "most": t,
                                   "parancs": {"on_slide": dia, "id": a.shape_id, "cell": [r, o]}})
            elif getattr(a, "has_text_frame", False):
                ki.append({"mezo": f"{dia}/{a.shape_id}", "felirat": tiszta(a.name, 80), "most": a.text_frame.text.strip(),
                           "parancs": {"on_slide": dia, "id": a.shape_id}})
    for i, dia in enumerate(Presentation(io.BytesIO(adat)).slides, 1):
        jar(dia.shapes, i)
    for m in ki:
        m["tipus"], m["fajta"] = "text", _fajta(f"{m['felirat']} {m['most']}")
    return ki


def valogat(mezok: list[dict], ertekek: dict, forrasok: dict) -> tuple[dict, list[dict]]:
    """A kapott értékek a mezőkhöz: → ({mező: érték}, kihagyva [{mezo, ok}]). Kulcs a mező neve vagy a felirata."""
    nev = {m["mezo"]: m for m in mezok}
    felirat: dict[str, list] = {}
    for m in mezok:
        felirat.setdefault(_norm(m["felirat"]).rstrip(" :"), []).append(m)
    forras = {_norm(k).rstrip(" :"): str(v).strip() for k, v in (forrasok or {}).items() if str(v or "").strip()}
    irni, kihagyva = {}, []
    for k, v in ertekek.items():
        jelolt = [nev[k]] if k in nev else felirat.get(_norm(k).rstrip(" :"), [])
        ok = ""
        if len(jelolt) != 1:
            ok = "nincs ilyen mező a fájlban" if not jelolt else \
                f"több ilyen feliratú mező van: a nevével add meg ({', '.join(m['mezo'] for m in jelolt[:5])})"
        elif jelolt[0]["fajta"] == "alairas":
            ok = ALAIRAS_OK
        elif v is None or (isinstance(v, str) and not v.strip()):
            continue                                        # üres érték: a mező üresen marad, az `uresen` sorolja
        elif not isinstance(v, (str, int, float, bool)):
            ok = "az érték szöveg, szám vagy igaz/hamis lehet"
        elif jelolt[0]["fajta"] == "szemelyes" and not (
                forras.get(_norm(k).rstrip(" :")) or forras.get(_norm(jelolt[0]["mezo"]))
                or forras.get(_norm(jelolt[0]["felirat"]).rstrip(" :"))):
            ok = NINCS_FORRAS
        if ok:
            kihagyva.append({"mezo": jelolt[0]["felirat"] or jelolt[0]["mezo"] if len(jelolt) == 1 else tiszta(k, 80), "ok": ok})
        else:
            irni[jelolt[0]["mezo"]] = v
    return irni, kihagyva


def _reszek(adat: bytes, kit: str) -> Counter:
    """A fájl nem szöveges részei fajtánként (kép, beágyazott fájl, diagram, megjegyzés; PDF: lap, kép)."""
    if kit == ".pdf":
        with csatolmany_szoveg._PDF_ZAR, csatolmany_szoveg._pdf_nyit(adat) as d:
            return Counter({"lap": d.page_count, "kép": sum(len(lap.get_images()) for lap in d)})
    nevek = {"media/": "kép", "embeddings/": "beágyazott fájl", "charts/chart": "diagram", "comments": "megjegyzés",
             "footnotes": "lábjegyzet", "slides/slide": "dia", "notesslides/": "előadói jegyzet", "header": "élőfej",
             "footer": "élőláb"}
    with zipfile.ZipFile(io.BytesIO(adat)) as z:
        return Counter(cimke for n in z.namelist() for r, cimke in nevek.items()
                       if "/_rels/" not in n.lower() and "/" + r in n.lower())


def _elveszett(regi: bytes, uj: bytes, kit: str, regi_sz: str, uj_sz: str, felulirt: str = "") -> list[str]:
    """Mi volt az eredetiben, ami a kitöltött fájlból hiányzik: részek és szavak (a felülírt hely régi szövege nélkül)."""
    a, b = _reszek(regi, kit), _reszek(uj, kit)
    ki = [f"{n - b[k]} {k}" for k, n in a.items() if b[k] < n]
    szavak = {w for w in re.findall(r"[^\W\d_]{4,}", regi_sz)} - set(re.findall(r"[^\W\d_]{4,}", felulirt))
    tomor = _tomor(uj_sz)
    hianyzik = [w for w in sorted(szavak) if _tomor(w) not in tomor]
    if hianyzik:
        ki.append(f"{len(hianyzik)} szó ({', '.join(hianyzik[:6])}{' …' if len(hianyzik) > 6 else ''})")
    return ki


# ══ KITÖLTÉS ═══════════════════════════════════════════════════════════════════════════════════════════════════

async def _kitolt_urlap(forras, fid: str, irni: dict) -> tuple[dict, dict]:
    """`forms fill` → (a Studio válasza, {mező: miért nem}) — amit a Studio elutasított vagy nem jelentett beírtnak."""
    v = await _studio(forras, "forms", {"action": "fill", "file_id": fid, "values": irni})
    d = v.get("data") or {}
    hiba = {str(k): f"az ellenőrzésen elbukott: {str(m)[:150]}" for k, m in (d.get("errors") or {}).items()}
    kesz = {str(x) for x in d.get("filled") or []}
    for k in irni:
        if k not in kesz and k not in hiba:
            hiba[k] = "a Studio nem írta be"
    return v, hiba


async def _kitolt_diak(forras, fid: str, irni: dict, helyek: dict) -> tuple[dict, dict]:
    parancsok = [{"command": "text.set", "params": {**helyek[k]["parancs"], "text": str(v)}} for k, v in irni.items()]
    return await _studio(forras, "office", {"app": "deck", "file_id": fid, "commands": parancsok}), {}


def _jeloles(v, mezo: dict) -> bool:
    return isinstance(v, bool) or mezo["tipus"] == "checkbox"


def _visszaolvas(kit: str, uj: bytes, uj_sz: str, regi_sz: str, irni: dict, mezok: dict) -> dict:
    """{mező: miért nem igazolt} — a beírt érték ott van-e a kész fájlban."""
    if kit == ".pptx":
        most = {m["mezo"]: m["most"] for m in _dia_helyek(uj)}
        return {k: "a kész fájlban nincs ott" for k, v in irni.items() if _tomor(most.get(k)) != _tomor(v)}
    uj_t, regi_t, ki = _tomor(uj_sz), _tomor(regi_sz), {}
    for k, v in irni.items():
        if _jeloles(v, mezok[k]):
            continue                                        # a jelölés nem szöveg: `figyelem` mondja ki, hogy nem igazolt
        t = _tomor(v)
        # ha az érték már az eredetiben is ott állt, a darabszámnak nőnie kell
        if t and uj_t.count(t) <= (regi_t.count(t) if t in regi_t else 0):
            ki[k] = "a kész fájl szövegében nem találtam meg"
    return ki


async def kitolt(forras, adat: bytes, nev: str, kit: str, ertekek: dict, forrasok: dict) -> tuple[bytes | None, dict]:
    """A fájl kitöltve → (bájtok vagy None, jelentés). A jelentés mindig teljes; `error`, ha nincs mit csatolni."""
    regi_sz = (await asyncio.to_thread(csatolmany_szoveg.kinyer, adat, nev)).szoveg
    fid, cimek = await _fel(forras, adat, nev, MIME[kit])
    mezok = await _mezok(forras, adat, kit, fid)
    szerint = {m["mezo"]: m for m in mezok}
    irni, kihagyva = valogat(mezok, ertekek, forrasok)
    jel: dict = {"fajl": tiszta(nev), "formatum": kit[1:], "beirva": [], "kihagyva": kihagyva, "ellenorizve": False}

    def felirat(k: str) -> str:
        return szerint[k]["felirat"] or k
    uj = None
    if irni:
        v, hiba = await (_kitolt_diak(forras, fid, irni, szerint) if kit == ".pptx"
                         else _kitolt_urlap(forras, fid, irni))
        jo = {k: x for k, x in irni.items() if k not in hiba}
        if jo:
            uj = await _le(forras, v.get("url"), cimek)
            uj_sz = (await asyncio.to_thread(csatolmany_szoveg.kinyer, uj, nev)).szoveg
            hiba |= await asyncio.to_thread(_visszaolvas, kit, uj, uj_sz, regi_sz, jo, szerint)
            felulirt = " ".join(szerint[k].get("most", "") for k in jo)
            elveszett = await asyncio.to_thread(_elveszett, adat, uj, kit, regi_sz, uj_sz, felulirt)
            if elveszett:
                jel["elveszett"] = elveszett
        jel["beirva"] = [{"mezo": k, "felirat": felirat(k), "ertek": x} for k, x in irni.items() if k not in hiba]
        jel["kihagyva"] = kihagyva + [{"mezo": felirat(k), "ok": ok} for k, ok in hiba.items() if k in szerint]
        figyelem = []
        jelolt = [felirat(b["mezo"]) for b in jel["beirva"] if _jeloles(b["ertek"], szerint[b["mezo"]])]
        if jelolt:
            figyelem.append(f"a jelölőnégyzetet csak a Studio jelezte késznek, nézd meg: {', '.join(jelolt)}")
        if (v.get("check") or {}).get("status") == "failed":
            figyelem.append("a Studio ellenőrzése hibát talált: "
                            + "; ".join(map(str, (v["check"].get("findings") or [])[:3]))[:400])
        if figyelem:
            jel["figyelem"] = "; ".join(figyelem)
    kesz = {b["mezo"] for b in jel["beirva"]}
    okok = {k["mezo"]: k["ok"] for k in jel["kihagyva"]}
    jel["uresen"] = [{"mezo": felirat(m["mezo"]), "ok": okok.get(felirat(m["mezo"]))
                      or (ALAIRAS_OK if m["fajta"] == "alairas" else "nem kaptam rá adatot")}
                     for m in mezok if m["mezo"] not in kesz and not m.get("most")]
    if not jel["beirva"]:
        return None, {**jel, "error": "egy mezőt sem tudtam igazoltan kitölteni, nem csatoltam semmit"}
    jel["ellenorizve"] = not jel.get("figyelem")
    return uj, jel


async def _mezok(forras, adat: bytes, kit: str, fid: str) -> list[dict]:
    if kit == ".pptx":
        return await asyncio.to_thread(_dia_helyek, adat)
    mezok = _urlap_mezok(await _studio(forras, "forms", {"action": "recognize", "file_id": fid}))
    if not mezok:
        raise Olvashatatlan("nem találtam benne kitölthető mezőt",
                            "írd a választ a levélbe, vagy készíts belőle új dokumentumot a Studióban")
    return mezok


# ══ A `gmail_tervezet` ÁGA ═════════════════════════════════════════════════════════════════════════════════════

def arg(a: dict) -> dict | None:
    k = a.get("kitoltes")
    if isinstance(k, str) and k.strip():
        try:
            k = json.loads(k)
        except ValueError:
            return {"_hiba": "a `kitoltes` nem JSON-objektum"}
    return k if isinstance(k, dict) and k else None


async def tervezet(forras, a: dict, k: dict, body: str, mid: str, modell: str = "") -> dict:
    """A `gmail_tervezet` `kitoltes` ága. Sosem dob."""
    if "_hiba" in k:
        return {"error": k["_hiba"]}
    if not bekapcsolva():
        return {"error": "a dokumentum-kitöltés ki van kapcsolva (DOK_KITOLTES=0)"}
    import futar_kliens
    if modell and not futar_kliens.claude_modell(modell):
        return {"error": f"a levél mellékletét csak Claude-modellű kör töltheti ki (ezt a kört a(z) {modell} adta)"}
    nev = ""
    try:
        forras_mid = str(k.get("message_id") or mid)
        if not forras_mid:
            return {"error": "a kitöltendő melléklet leveléhez `message_id` kell (gmail_search)"}
        adat, mime, nev = await forras.csatolmany(forras_mid, int(k.get("attachment_index") or 0))
        kit = csatolmany_szoveg.kiterjesztes(nev, mime)
        if kit in (".xlsx", ".xlsm"):
            return {"error": f"a(z) „{tiszta(nev)}” Excel-fájl: az `xlsx` mezővel töltsd ki"}
        if kit not in MIME:
            await asyncio.to_thread(csatolmany_szoveg.kinyer, adat, nev, mime)       # .doc, .ppt: a kimondott hiba onnan jön
            raise Olvashatatlan(f"{kit or 'ismeretlen'} fájlt nem tudok kitölteni", "kérd .docx-ben, PDF-ben vagy .pptx-ben")
        if not nev.lower().endswith(kit):
            nev += kit
        await asyncio.to_thread(csatolmany_szoveg.kinyer, adat, nev)                 # jelszó, sérült fájl, zip-bomba: itt áll meg
        ertekek = k.get("mezok")
        if not isinstance(ertekek, dict) or not ertekek:
            fid = "" if kit == ".pptx" else (await _fel(forras, adat, nev, MIME[kit]))[0]
            mezok = await _mezok(forras, adat, kit, fid)
            return {"fajl": tiszta(nev), "mezok": [{x: y for x, y in m.items() if x != "parancs" and y} for m in mezok[:MAX_MEZO]],
                    **({"csonka": f"{len(mezok)} mező van, az első {MAX_MEZO} látszik"} if len(mezok) > MAX_MEZO else {}),
                    "teendo": ("ez csak a mezőlista, semmi nem készült el. Kitöltés: ugyanez a hívás, `mezok` = {mező: érték}. "
                               "Amit nem tudsz, hagyd ki. „szemelyes” mezőhöz a `forrasok`-ban írd meg, honnan az adat; "
                               "az „alairas” üresen marad. Dátum: ÉÉÉÉ-HH-NN")}
        uj, jel = await kitolt(forras, adat, nev, kit, ertekek,
                               k.get("forrasok") if isinstance(k.get("forrasok"), dict) else {})
    except Olvashatatlan as e:
        return {"error": csatolmany_szoveg.hiba(nev, e).replace("elolvasni", "kitölteni", 1)}
    except Exception as e:  # noqa: BLE001 — egy Studio-, Gmail- vagy fájlhiba ne vigye el a kört
        logger.warning("dok-kitöltés: %s: %s", type(e).__name__, str(e)[:200])
        return {"error": f"a(z) „{tiszta(nev) or '?'}” kitöltése nem sikerült ({type(e).__name__}: {str(e)[:300]}) — "
                         "piszkozat nem készült, a meglévő nem változott"}
    if uj is None:
        return {"error": jel.pop("error"), "kitoltes": jel}
    try:
        return await piszkozathoz(forras, a, body, mid or forras_mid, adat=uj, mime=MIME[kit], jel={"kitoltes": jel},
                                  fajlnev=csatolt_nev(k.get("fajlnev") or nev, "kitoltott", kit))
    except Exception as e:  # noqa: BLE001
        logger.warning("dok-kitöltés: a csatolás bukott (%s: %s)", type(e).__name__, str(e)[:200])
        return {"error": f"a fájl kitöltve, de a piszkozathoz nem jutott el ({type(e).__name__}: {str(e)[:300]})", "kitoltes": jel}
