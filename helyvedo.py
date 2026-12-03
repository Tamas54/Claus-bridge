"""HELYVÉDŐ (2026-12-03) — a Földgömb (`foldgomb`) helyneveinek előkészítése és a táv kiegészítése, LLM nélkül.

MIÉRT
-----
A Kommandant (12-03): „VAN földgömbünk, nem találja mi a táv és hogy mit kell keresni.” A kérdés: „Milyen távban van a
<a lakcíme, „Stny” rövidítéssel> a Képviselői irodaháztól?” A Feldwebel a földgömböt be sem töltötte (a „táv” szóra nem
figyelt), a címet szó szerint a webes keresőbe küldte, és nem talált semmit. A földgömbnek van útvonal-
eszköze (`plan_route`: autó, gyalog, bicikli; km és perc, OpenStreetMap), csak nem jutott el hozzá.

A cím ráadásul a Kommandant lakcíme. A szabálya (`user_lakohely` jegyzet, `itthon.py`): külső szolgáltatásnak a
kerületnél pontosabb hely SOHA nem megy. A webes keresés ezt megsértette.

HOGYAN
------
  * LAKCÍM: a Kommandant utcájának NEVE nincs a repóban, csak a lenyomata (`OTTHON_UTCA_HASH`, sha256 a normalizált
    alakra: ékezet nélkül, kisbetűvel, a rövidítés feloldva). A helynév 2–4 szavas ablakait hasonlítjuk. Ha illik, a
    hely HELYETT a kerület pontja megy ki (`KERULET_PONT`, a jegyzet kerekített koordinátája), és a válaszhoz megjegyzés
    kerül: a lakás helyett a kerület pontjából számoltunk (±1–2 km).
  * MÁS CÍM: a magyar rövidítést feloldjuk (stny → sétány, u. → utca, krt. → körút, rkp. → rakpart …), és a HÁZSZÁMOT
    levesszük: a geokódoló az utca szintjén keres. A házszámos cím így sosem hagyja el a Bridge-et (bárkié lehet).
  * TÁV: a `plan_route` válaszához a Bridge a légvonalat is hozzáírja (a két végpont koordinátájából, helyben számolva).
  * WEBES KERESÉS: a lakcímet tartalmazó keresőkifejezés nem megy ki (`web_search`), a modell az okát és a helyes utat
    kapja (`foldgomb` plan_route).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import unicodedata

#: a Kommandant utcája — csak a lenyomat (`user_lakohely`); normalizált alak: ékezet nélkül, kisbetű, szóközzel
OTTHON_UTCA_HASH = "ee970f1fe766b8e40b792f9fd0bdcf52a23ac0e3e076407a8c2064ff176033c1"
#: a kerület kerekített pontja (a jegyzet szerint ennél pontosabb hely nem megy ki)
KERULET_PONT = {"lat": 47.43, "lon": 19.19}
KERULET_NEV = "Budapest XVIII. kerület"
#: területet kérő eszköznél (`area`) a kerület köre
KERULET_SUGAR_KM = 3.0
#: a lakás és a kerület pontja közti eltérés, ahogy a válaszban kimondjuk
KERULET_HIBA = "±1–2 km"

#: magyar rövidítések → teljes alak (a geokódoló a teljeset ismeri)
ROVIDITESEK = (
    (r"\bstny\b\.?", "sétány"), (r"\bkrt\b\.?", "körút"), (r"\brkp\b\.?", "rakpart"), (r"\bsgt\b\.?", "sugárút"),
    (r"\bltp\b\.?", "lakótelep"), (r"\bker\.", "kerület"),
)
_ROVID = [(re.compile(m, re.IGNORECASE), t) for m, t in ROVIDITESEK] + [
    # kisbetűsen és szóköz előtt: az „U.S. Capitol” nem utca, a „BP” nem Budapest
    (re.compile(r"\bu\.(?=\s)"), "utca"), (re.compile(r"\bBp\b\.?"), "Budapest")]
#: közterület-típusok: a házszám ezek után áll
TIPUSOK = ("utca", "út", "útja", "sétány", "körút", "rakpart", "tér", "tere", "köz", "sor", "fasor", "sugárút",
           "lakótelep", "liget", "park", "dűlő", "lépcső", "udvar", "sétaút", "telep", "lejtő", "lejtője", "árok",
           "part", "sziget", "major", "kert", "körönd", "hrsz")
_TIPUS = "|".join(sorted(TIPUSOK, key=len, reverse=True))
#: a típus után álló házszám (+ betű, tört, tartomány, emelet, ajtó)
_HAZSZAM = re.compile(
    rf"(\b(?:{_TIPUS})\b)\.?\s*\d+\s*(?:[/\-]\s*\w+|\.?\s*[a-zA-Z]\b)?\.?"
    rf"(?:\s+\d+\s*\.?(?:\s*(?:em(?:elet)?|ajtó|lph|lépcsőház)\b\.?)?)*", re.IGNORECASE)
_EMELET = re.compile(r"[\s,]*\b(?:fsz|földszint|\d+\s*\.?\s*em(?:elet)?|\d+\s*\.?\s*ajtó)\b\.?", re.IGNORECASE)

FOLDGOMB_ROUTE = "plan_route"


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def rovidites_feloldva(szoveg: str) -> str:
    s = str(szoveg or "")
    for m, t in _ROVID:
        s = m.sub(t, s)
    return re.sub(r"\s{2,}", " ", s).strip()


def normal(szoveg: str) -> str:
    """Ékezet nélkül, kisbetűvel, a rövidítés feloldva, csak betű és szám (a lenyomathoz)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _ekezet_nelkul(rovidites_feloldva(szoveg))).split())


def _lenyomat(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def otthon_e(szoveg: str) -> bool:
    """A szövegben a Kommandant utcája áll-e (2–4 szavas ablakok lenyomata). Sosem dob."""
    try:
        szavak = normal(szoveg).split()
        for n in (2, 3, 4):
            for i in range(len(szavak) - n + 1):
                if _lenyomat(" ".join(szavak[i:i + n])) == OTTHON_UTCA_HASH:
                    return True
    except Exception:  # noqa: BLE001
        return False
    return False


def hazszam_nelkul(hely: str) -> str:
    """A helynév a rövidítés feloldásával és a házszám (emelet, ajtó) nélkül."""
    s = rovidites_feloldva(hely)
    s = _HAZSZAM.sub(r"\1", s)
    s = _EMELET.sub("", s)
    s = re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", s)).strip(" ,")
    return s


def elokeszit(eszkoz: str, parameterek) -> tuple[dict, list[str]]:
    """A földgömb-hívás paraméterei a kimenő hely-szabály szerint: (az új paraméterek, megjegyzések a válaszhoz).
    Minden `place` mező (area, from, to, location, bárhol): a lakcím helyett a kerület pontja, más címből a házszám
    kimarad. Sosem dob; ha nincs mit tenni, a paraméterek változatlanok."""
    if not isinstance(parameterek, dict):
        return parameterek, []
    uj = copy.deepcopy(parameterek)
    megj: list[str] = []

    def _jar(obj, kulcs: str = ""):
        if isinstance(obj, dict):
            hely = obj.get("place")
            if isinstance(hely, str) and hely.strip():
                if otthon_e(hely):
                    obj.pop("place", None)
                    obj.update(KERULET_PONT)
                    if kulcs == "area" and obj.get("bbox") is None:
                        obj.setdefault("radius_km", KERULET_SUGAR_KM)
                    uzenet = (f"A Kommandant lakása helyett a kerület pontja ment ki ({KERULET_NEV}, "
                              f"{KERULET_PONT['lat']}, {KERULET_PONT['lon']}): a lakcím nem hagyja el a Bridge-et. "
                              f"A táv ennyivel bizonytalan: {KERULET_HIBA}. Mondd ki a válaszban.")
                    if uzenet not in megj:
                        megj.append(uzenet)
                else:
                    tiszta = hazszam_nelkul(hely)
                    if tiszta and tiszta != hely.strip():
                        obj["place"] = tiszta
                        if re.search(r"\d", hely) and _HAZSZAM.search(rovidites_feloldva(hely)):
                            megj.append(f"„{hely.strip()}” helyett „{tiszta}” ment ki: házszámot nem küldünk külső "
                                        f"szolgáltatásnak, a hely az utca szintjén pontos.")
            for k, v in list(obj.items()):
                if isinstance(v, (dict, list)):
                    _jar(v, k)
        elif isinstance(obj, list):
            for v in obj:
                _jar(v, kulcs)

    try:
        _jar(uj)
    except Exception:  # noqa: BLE001
        return parameterek, []
    return uj, megj


def legvonal_km(a: dict, b: dict) -> float | None:
    """Gömbi távolság km-ben (haversine, a GEV földsugarával) két {lat, lon} között; hibás adatra None."""
    try:
        la1, lo1, la2, lo2 = (math.radians(float(x)) for x in (a["lat"], a["lon"], b["lat"], b["lon"]))
    except (KeyError, TypeError, ValueError):
        return None
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(h)))


def _vegpontok(sc) -> tuple[dict, dict] | None:
    for d in (sc, (sc or {}).get("data") if isinstance(sc, dict) else None):
        if isinstance(d, dict) and isinstance(d.get("from"), dict) and isinstance(d.get("to"), dict):
            return d["from"], d["to"]
    return None


def kiegeszit(eszkoz: str, sc, szoveg: str, megjegyzesek: list[str]) -> str:
    """A földgömb válasza a Bridge megjegyzéseivel: útvonalnál a légvonal, és a kimenő hely-szabály lépései."""
    sorok = []
    if eszkoz == FOLDGOMB_ROUTE:
        vp = _vegpontok(sc)
        km = legvonal_km(*vp) if vp else None
        if km is not None:
            sorok.append(f"Légvonalban: {km:.1f} km (a két végpont között, a Bridge számolta).")
    sorok += megjegyzesek or []
    if not sorok:
        return szoveg
    return f"{szoveg}\n\nBRIDGE: " + "\n".join(sorok)


WEB_OTTHON_HIBA = json.dumps({"error": (
    "A Kommandant lakcímét külső keresőnek nem küldöm (lakóhely-szabály: a kerületnél pontosabb hely nem megy ki). "
    "Távhoz, útvonalhoz a `foldgomb` eszköz kell: eszkoz=\"plan_route\", from/to: {\"place\": …} — a Bridge a lakás "
    f"helyett a kerület pontját küldi ki ({KERULET_NEV}). Ha a Kommandant a saját címét kérdezi, ez az otthona.")},
    ensure_ascii=False)
