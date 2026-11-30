"""AZ ÜGY JOGI TARTALMA (2026-11-30, Opus-prompt 14) — a Lexonomicsból, forrással; ha nem biztos, a mező ÜRES.

A Kommandant jogász (11-30): „pontatlan hivatkozás rosszabb, mint a hiányzó.” Ezért:
  * A KÓD csak azt választja meg, MIT kérdez (`KERDESEK`: melyik jogszabályhely hatályos szövegét kéri le) — ez a kód
    választása, és az ügy lapja ki is mondja. A merleg.py (12/3) `JOG_ALAP`-jának mintája.
  * A SZÁMOT (hány nap, hány év) a Lexonomics által visszaadott HATÁLYOS SZÖVEGBŐL veszi ki a kód, szó szerint: csak
    abból a mondatból, amelyben a kérdés kulcsszavai is állnak (pl. „panasz” + „megválaszol”), és csak ha pontosan EGY
    időtartam áll ott (számmal vagy betűvel: „harminc napon belül”). Ha nincs, vagy több van, a mező üres, és az ok
    kimondva. Egy téves táblasor így üres mezőt ad, nem téves hivatkozást.
  * A dátumot a kód számolja (`munkanaptar.hatarido`): naptári nap, munkanap, hónap, év — a szövegben álló egység
    szerint. A munkaszüneti napra eső utolsó napot NEM tolja el magától (kimondja).
  * Az ELÉVÜLÉS csak akkor kerül be, ha az igény fajtáját a megbízó megadta (kellékszavatosság / általános): a
    kellékszavatosság, a jótállás és a kártérítés más-más szabály, és a választás az övé. Kezdőnap nélkül (a teljesítés
    napja, a számláról) a dátum üres.
  * Ha a válaszadási határidő nem állapítható meg, az ügy lapja ezt mondja: „a jogi határidőt nem tudtam megállapítani”
    (`HATARIDO_HIANY`), és a létra az általános értékekkel megy.

Nem jogi tanács: az ügyvivő a megbízónak tényt, forrást és határidőt mutat; a másik félnek tényt, igényt és határidőt
közöl, fenyegetés nélkül. A Lexonomics hívása a meglévő bekötésen (`kulso_mcp.nyers_hiv`, a merleg útja).
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import date, datetime, timezone
from typing import Awaitable, Callable

import munkanaptar

logger = logging.getLogger("ugy_jog")

HATARIDO_HIANY = "a jogi határidőt nem tudtam megállapítani"
FORRAS_ALAP = "Lexonomics (hatályos magyar jog; a hiteles szöveg az NJT, njt.jog.gov.hu)"
#: a másik fél vállalkozás-e — a névből, kódból (a fogyasztóvédelmi szabály csak vállalkozással szemben él)
VALLALKOZAS = re.compile(r"\b(kft|zrt|nyrt|bt|kkt|ev|e\.v|kht|nonprofit|ltd|gmbh|inc|llc|plc|ag|sa|s\.a|srl|sro|bv|"
                         r"kereskedelmi|szolgaltato|aruhaz|webaruhaz|webshop|uzlet|szerviz)\b")


def hajt(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


#: A kérdések: mező → (melyik szöveget kérjük le, milyen kulcsszavak kellenek A MONDATBAN, mely egységek jók, mit jelent).
#: A KÓD VÁLASZTÁSA (a lap kimondja). Csak olyan kérdés áll itt, amely az igény fajtájától független.
KERDESEK: dict[str, dict] = {
    "valasz_hatarido": {
        "q": "Fgytv. 17/A. §", "kontextus": (r"panasz", r"valaszol"), "egysegek": ("nap", "munkanap"),
        "mit": "a vállalkozás válaszadási határideje az írásbeli fogyasztói panaszra",
        "feltetel": "fogyaszto",
    },
    "kulso_forum": {
        "q": "Fgytv. 18. §", "kontextus": (r"bekelteto\s+testulet",), "egysegek": (),
        "mit": "a fogyasztói jogvita bíróságon kívüli rendezésének fóruma",
        "feltetel": "fogyaszto", "nev_minta": r"bekelteto\s+testulet\w*",
    },
}
#: Az elévülés az igény fajtája szerint — csak ha a megbízó megadta.
ELEVULES: dict[str, dict] = {
    "kellekszavatossag": {"q": "Ptk. 6:163. §", "kontextus": (r"fogyaszt", r"elevul|evul\s+el"), "egysegek": ("ev", "honap"),
                          "mit": "a fogyasztó kellékszavatossági igényének elévülése", "kezdet": "teljesites"},
    "altalanos": {"q": "Ptk. 6:22. §", "kontextus": (r"elevul|evul\s+el",), "egysegek": ("ev",),
                  "mit": "az általános elévülési idő", "kezdet": "esedekesseg"},
}
IGENY_FAJTAK = {"kellekszavatossag": "kellékszavatosság", "altalanos": "általános (más szabály híján)",
                "jotallas": "jótállás", "karterites": "kártérítés", "": "nincs megadva"}

# ── időtartam a szövegből ──
_EGYES = {"egy": 1, "ket": 2, "ketto": 2, "harom": 3, "negy": 4, "ot": 5, "hat": 6, "het": 7, "nyolc": 8,
          "kilenc": 9}
_TIZES = {"tiz": 10, "husz": 20, "harminc": 30, "negyven": 40, "otven": 50, "hatvan": 60, "hetven": 70,
          "nyolcvan": 80, "kilencven": 90}
_TIZES_ELO = {"tizen": 10, "huszon": 20}
_SZAM_SZO = (r"(?:(?:tizen|huszon|harminc|negyven|otven|hatvan|hetven|nyolcvan|kilencven)"
             r"(?:egy|ket|ketto|harom|negy|ot|hat|het|nyolc|kilenc)?|tiz|husz|egy|ketto|ket|harom|negy|ot|hat|het|"
             r"nyolc|kilenc|szaz)")
_EGYSEG = (r"(munkanap|nap|het|honap|ev)(?:on|en|ra|re|ot|et|ig|i|en)?\b")
_IDOTARTAM = re.compile(r"\b(\d{1,4}|" + _SZAM_SZO + r")\s*-?\s*" + _EGYSEG)
_MONDAT = re.compile(r"(?<=[.;:!?])\s+(?=[A-ZÁÉÍÓÖŐÚÜŰ(\d])|\n+")


def szam_szobol(s: str) -> int | None:
    s = hajt(s).strip()
    if s.isdigit():
        return int(s)
    if s == "szaz":
        return 100
    if s in _EGYES:
        return _EGYES[s]
    if s in _TIZES:
        return _TIZES[s]
    for elo, ertek in list(_TIZES_ELO.items()) + list(_TIZES.items()):
        if s.startswith(elo) and s[len(elo):] in _EGYES:
            return ertek + _EGYES[s[len(elo):]]
    return None


def idotartamok(mondat: str) -> list[tuple[int, str, str]]:
    """A mondat időtartamai: (szám, egység, a szó szerinti szelet). A „hét” egységként csak szám után számít."""
    h = hajt(mondat)
    ki = []
    for m in _IDOTARTAM.finditer(h):
        n = szam_szobol(m.group(1))
        if n is None:
            continue
        egyseg = m.group(2)
        if egyseg == "het":
            n, egyseg = n * 7, "nap"
        ki.append((n, egyseg, mondat[m.start():m.end()] if len(mondat) == len(h) else m.group(0)))
    return ki


def mondatok(szoveg: str) -> list[str]:
    return [m.strip() for m in _MONDAT.split(str(szoveg or "")) if m and m.strip()]


# ── a Lexonomics válasza ──

def _json(s):
    try:
        return json.loads(s) if isinstance(s, str) else s
    except (TypeError, ValueError):
        return None


def _elso_url(s: str) -> str:
    m = re.search(r"https?://[^\s\"'<>)]+", str(s or ""))
    return m.group(0) if m else ""


def talalatok(nyers) -> list[dict]:
    """A Lexonomics `search` válaszának jogszabályhely-találatai (a merleg._lexonomics olvasata)."""
    d = _json(nyers)
    if not isinstance(d, dict):
        return []
    osszes = [h for h in (d.get("exact") or []) + (d.get("text_hits") or []) if isinstance(h, dict)]
    return [h for h in osszes if h.get("type", "provision") == "provision" and (h.get("text") or h.get("snippet"))]


def _hivatkozas(h: dict, q: str) -> str:
    c = str(h.get("citation") or q).strip()
    if h.get("status") and h.get("status") != "in_force":
        c += f" (állapot: {h['status']})"
    return c


def kivesz(nyers, kerdes: dict) -> dict:
    """Egy kérdés mezője a Lexonomics válaszából, kódból. → {allapot: ok | ures, …}."""
    q = kerdes["q"]
    d = _json(nyers)
    if isinstance(d, dict) and (d.get("hiba") or d.get("error")):
        return {"allapot": "ures", "ok": f"a Lexonomics most nem adott választ ({str(d.get('hiba') or d.get('error'))[:160]})",
                "keres": q}
    hits = talalatok(nyers)
    if not hits:
        return {"allapot": "ures", "ok": f"a Lexonomics a(z) „{q}” lekérdezésre nem adott hatályos jogszabályhelyet",
                "keres": q}
    talalt: list[tuple[dict, str, tuple]] = []
    for h in hits[:3]:
        for mondat in mondatok(h.get("text") or h.get("snippet") or ""):
            hm = hajt(mondat)
            if not all(re.search(k, hm) for k in kerdes["kontextus"]):
                continue
            if not kerdes["egysegek"]:
                nm = re.search(kerdes.get("nev_minta") or kerdes["kontextus"][0], hm)
                talalt.append((h, mondat, ("nev", nm.group(0) if nm else "")))
                continue
            for n, egyseg, szelet in idotartamok(mondat):
                if egyseg in kerdes["egysegek"]:
                    talalt.append((h, mondat, (n, egyseg, szelet)))
    if not talalt:
        return {"allapot": "ures", "keres": q,
                "ok": f"a(z) „{q}” hatályos szövegében nem találtam olyan mondatot, amely ezt kimondja ({kerdes['mit']})"}
    if not kerdes["egysegek"]:
        h, mondat, (_, nev) = talalt[0]
        eredeti = re.search(re.escape(nev).replace(r"\ ", r"\s+"), hajt(mondat))
        return {"allapot": "ok", "nev": mondat[eredeti.start():eredeti.end()] if eredeti else nev,
                "hivatkozas": _hivatkozas(h, q), "idezet": mondat[:500], "link": _elso_url(json.dumps(h, ensure_ascii=False)),
                "mit": kerdes["mit"], "keres": q}
    kulonbozo = {(n, e) for _, _, (n, e, _) in talalt}
    if len(kulonbozo) != 1:
        return {"allapot": "ures", "keres": q,
                "ok": f"a(z) „{q}” szövegében több időtartam áll erre ({', '.join(f'{n} {munkanaptar.EGYSEG_NEV[e]}' for n, e in sorted(kulonbozo))}) — nem választok"}
    h, mondat, (n, egyseg, szelet) = talalt[0]
    return {"allapot": "ok", "n": n, "egyseg": egyseg, "egyseg_nev": munkanaptar.EGYSEG_NEV[egyseg],
            "hivatkozas": _hivatkozas(h, q), "idezet": mondat[:500], "szelet": szelet,
            "link": _elso_url(json.dumps(h, ensure_ascii=False)), "mit": kerdes["mit"], "keres": q}


def fogyasztoi(fel: str, fel_tipus: str = "") -> bool | None:
    """A másik fél vállalkozás-e: a megbízó szava (`fel_tipus`) vagy a cégforma a névben; különben None (nem tudom)."""
    if fel_tipus in ("vallalkozas", "ceg"):
        return True
    if fel_tipus in ("maganszemely", "hatosag"):
        return False
    return True if VALLALKOZAS.search(hajt(fel)) else None


Hivo = Callable[[str, str, dict], Awaitable[str]]


async def _alap_hivo(szerver: str, eszkoz: str, parameterek: dict) -> str:
    import kulso_mcp
    return await kulso_mcp.nyers_hiv(szerver, eszkoz, parameterek, max_kar=20_000)


async def lekerdez(*, fel: str, fel_tipus: str = "", igeny_fajta: str = "", teljesites: str = "",
                   hiv: Hivo | None = None, most: datetime | None = None) -> dict:
    """Az ügy jogi tartalma a megnyitáskor. Soha nem dob: a hiba üres mező, kimondott okkal."""
    hiv = hiv or _alap_hivo
    most = most or datetime.now(timezone.utc)
    ki: dict = {"ido": most.isoformat(), "forras_alap": FORRAS_ALAP, "kod_valasztotta": True,
                "igeny_fajta": igeny_fajta, "igeny_nev": IGENY_FAJTAK.get(igeny_fajta, igeny_fajta)}
    fogy = fogyasztoi(fel, fel_tipus)
    for mezo, k in KERDESEK.items():
        if k.get("feltetel") == "fogyaszto" and fogy is not True:
            ki[mezo] = {"allapot": "ures", "keres": k["q"],
                        "ok": ("a másik fél nem vállalkozás — a fogyasztóvédelmi szabály nem él" if fogy is False else
                               "nem tudom, hogy a másik fél vállalkozás-e (a nevéből nem derül ki) — mondd meg")}
            continue
        try:
            nyers = await hiv("lexonomics", "search", {"q": k["q"], "read": True, "limit": 3})
        except Exception as e:  # noqa: BLE001
            nyers = json.dumps({"hiba": f"{type(e).__name__}: {str(e)[:150]}"})
        ki[mezo] = kivesz(nyers, k)
    e = ELEVULES.get(igeny_fajta)
    if e is None:
        ki["elevules"] = {"allapot": "ures", "ok": (
            "az elévülést nem állapítottam meg: az igény fajtája (kellékszavatosság, jótállás, kártérítés) a te "
            "döntésed" if not igeny_fajta else f"a(z) „{IGENY_FAJTAK.get(igeny_fajta, igeny_fajta)}” elévülésére nincs "
                                               f"forrásolt szabály a táblában (a jótállás rendeleti szabály)")}
    else:
        try:
            nyers = await hiv("lexonomics", "search", {"q": e["q"], "read": True, "limit": 3})
        except Exception as ex:  # noqa: BLE001
            nyers = json.dumps({"hiba": f"{type(ex).__name__}: {str(ex)[:150]}"})
        ev = kivesz(nyers, e)
        if ev["allapot"] == "ok":
            try:
                kezd = date.fromisoformat(str(teljesites)[:10]) if teljesites else None
            except ValueError:
                kezd = None
            if kezd is None:
                ev["datum"], ev["datum_ok"] = None, "a kezdőnap (a teljesítés napja, a számláról) hiányzik — a dátumot nem számoltam"
            else:
                h = munkanaptar.hatarido(kezd, ev["n"], ev["egyseg"])
                ev["datum"], ev["datum_ok"], ev["kezd"] = h["datum"], h["ok"], kezd.isoformat()
        ki["elevules"] = ev
    ki["megallapitva"] = ki["valasz_hatarido"].get("allapot") == "ok"
    return ki


def letrara(letra: list, jogi: dict, *, kezd: date | None = None) -> list:
    """A forrásolt jogi tartalom a létra `varakozas_nap`, `jogalap`, `forras` mezőibe (a lépcsők másolatán). Ami
    nincs megállapítva, ott a létra az általános értékekkel megy."""
    from dataclasses import replace
    v = (jogi or {}).get("valasz_hatarido") or {}
    f = (jogi or {}).get("kulso_forum") or {}
    ki = []
    for l in letra:
        if l.kulcs == "megkereses" and v.get("allapot") == "ok":
            nap = float(v["n"])
            if v["egyseg"] == "munkanap":
                h = munkanaptar.hatarido(kezd or date.today(), v["n"], "munkanap")
                if h["datum"]:
                    nap = float((date.fromisoformat(h["datum"]) - (kezd or date.today())).days)
            l = replace(l, varakozas_nap=nap, jogalap=f"{v['mit']}: {v['n']} {v['egyseg_nev']}",
                        forras=f"{v['hivatkozas']} — {FORRAS_ALAP}" + (f" {v['link']}" if v.get("link") else ""))
        elif l.kulcs == "kulso_forum" and f.get("allapot") == "ok":
            l = replace(l, jogalap=f"{f['mit']}: {f['nev']}",
                        forras=f"{f['hivatkozas']} — {FORRAS_ALAP}" + (f" {f['link']}" if f.get("link") else ""))
        ki.append(l)
    return ki


def vegso(jogi: dict) -> tuple[float | None, str]:
    """Az `Ugy.vegso_hatarido` / `vegso_forras` pár az elévülésből — csak forrással és kiszámolt dátummal."""
    e = (jogi or {}).get("elevules") or {}
    if e.get("allapot") != "ok" or not e.get("datum"):
        return None, ""
    d = datetime.fromisoformat(e["datum"]).replace(hour=0, tzinfo=timezone.utc)
    return d.timestamp(), f"{e['hivatkozas']} ({e['mit']}: {e['n']} {e['egyseg_nev']} a(z) {e.get('kezd')} naptól) — {FORRAS_ALAP}"


def lap_sorok(jogi: dict) -> list[dict]:
    """A jogi tartalom sorai az ügy lapjára: {cim, ertek, forras, ok}. A hiányzó határidő kimondva."""
    if not jogi:
        return [{"cim": "Válaszadási határidő", "ertek": "", "ok": HATARIDO_HIANY + " (a jogi tartalom nem készült el)"}]
    sorok = []
    v = jogi.get("valasz_hatarido") or {}
    sorok.append({"cim": "Válaszadási határidő",
                  "ertek": f"{v['n']} {v['egyseg_nev']}" if v.get("allapot") == "ok" else "",
                  "forras": v.get("hivatkozas", ""), "idezet": v.get("idezet", ""), "link": v.get("link", ""),
                  "ok": "" if v.get("allapot") == "ok" else f"{HATARIDO_HIANY}: {v.get('ok', '')}"})
    f = jogi.get("kulso_forum") or {}
    sorok.append({"cim": "Külső fórum", "ertek": f.get("nev", "") if f.get("allapot") == "ok" else "",
                  "forras": f.get("hivatkozas", ""), "idezet": f.get("idezet", ""), "link": f.get("link", ""),
                  "ok": "" if f.get("allapot") == "ok" else f"nem állapítottam meg — {f.get('ok', '')}"})
    e = jogi.get("elevules") or {}
    sorok.append({"cim": "Elévülés", "ertek": (f"{e['n']} {e['egyseg_nev']}" + (f" → {e['datum']}" if e.get("datum") else ""))
                  if e.get("allapot") == "ok" else "", "forras": e.get("hivatkozas", ""), "idezet": e.get("idezet", ""),
                  "link": e.get("link", ""),
                  "ok": (e.get("datum_ok") or "") if e.get("allapot") == "ok" else
                  (e.get("ok", "") if str(e.get("ok", "")).startswith("az elévülést") else f"nem állapítottam meg — {e.get('ok', '')}")})
    return sorok
