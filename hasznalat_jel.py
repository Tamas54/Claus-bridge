"""HASZNÁLATI JEL (2026-12-02, Hermes-átvétel 1. hullám, a tanulókör H3-horga) — „ezt háromszor kérte kézzel”.

MIÉRT
-----
A Hermes javaslat-forrásai közt (`cron/suggestions.py`) a „használat” az egyik: amit a felhasználó rendszeresen kézzel
kér, abból automatizmus-javaslat lehet. A javaslat-felület a h3 ágán van (`javaslat.javaslat_felvesz`); ez a modul csak
a JELET adja, LLM nélkül, a nyomokból.

HOGYAN
------
Ugyanaz a fajta kérés (a kérdés szóhalmazának hasonlósága ≥ 0,5) 14 nap alatt legalább háromszor, legalább két külön
napon → EGY javaslat, az ajánlási szabály mérőszámaival (`meres`: cél, adat, nettó, etalon). A nyomtárat csak ez a
modul olvassa a tanulókörből (a kapu-nyom őre, `tests/test_kapu_nyom.py`: a promptot építő modul a nyomhoz nem nyúl);
a kérdésszövegből csak a kitakart, 80 karakteres cím megy a Kommandant javaslat-kártyájára, modellhez semmi.

MIT AD
------
`horog(kerdes, …)` → {"javaslat", "db"} | {"kihagyva", "db"} | None. A tanulókör `be` módban hívja
(`tanulokor.hasznalat_horog`).
"""
from __future__ import annotations

import logging
import re
import time

logger = logging.getLogger("hasznalat_jel")


def _ekezet_nelkul(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _ekezet_nelkul(s)).strip("-")[:60]


def _kitakar(szoveg: str, n: int) -> str:
    try:
        import hopsz
        szoveg = hopsz.kitakar(szoveg)
    except Exception:  # noqa: BLE001
        pass
    return " ".join(str(szoveg or "").split())[:n]


HASZNALAT_NAP = 14
HASZNALAT_MIN = 3
HASZNALAT_HASONLO = 0.5


def _szavak(s: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{4,}", _ekezet_nelkul(s))}


def horog(kerdes: str, *, cel_elotag: str = "feldwebel", most: float | None = None, nyomtar=None,
          felvesz=None) -> dict | None:
    """„Ezt háromszor kérte kézzel”: ugyanaz a fajta kérés (szóhalmaz-hasonlóság ≥ 0,5) 14 nap alatt legalább 3-szor,
    legalább 2 külön napon → javaslat a h3 felületére (`javaslat.javaslat_felvesz`). LLM nélkül. Sosem dob."""
    try:
        import nyom
        most = time.time() if most is None else most
        nt = nyomtar or nyom.nyomtar()
        sz = _szavak(kerdes)
        if len(sz) < 3:
            return None
        hasonlo = [n for n in nt.listaz(tol=most - HASZNALAT_NAP * 86400, cel_elotag=cel_elotag)
                   if (w := _szavak(n.kerdes)) and len(sz & w) / len(sz | w) >= HASZNALAT_HASONLO]
        napok = {time.strftime("%Y-%m-%d", time.gmtime(n.kezdet)) for n in hasonlo}
        if len(hasonlo) < HASZNALAT_MIN or len(napok) < 2:
            return None
        if felvesz is None:
            try:
                import javaslat
                felvesz = javaslat.javaslat_felvesz
            except ImportError:
                return {"kihagyva": "a javaslat modul még nincs ezen az ágon (h3)", "db": len(hasonlo)}
        atlag = sum(float(n.usd or 0) for n in hasonlo) / len(hasonlo)
        # egyesítés (12-02): a h3 VALÓDI API-ja (javaslat.javaslat_felvesz: cim, leiras, dedup_kulcs a terven kívül,
        # a terv típusa „ugynok”) — az előző alak TypeError-t adott, amit a horog elnyelt: a javaslat sosem jött létre.
        # Az ütemezés a kérések szokott órájából, determinisztikusan (munkanap, ha mind munkanapon jött).
        orak = [time.localtime(n.kezdet).tm_hour for n in hasonlo]
        ora = max(set(orak), key=orak.count)
        hetkoznap = all(time.localtime(n.kezdet).tm_wday < 5 for n in hasonlo)
        cim = _kitakar(kerdes, 80)
        havi = round(len(hasonlo) * 30 / HASZNALAT_NAP)
        terv = {"tipus": "ugynok", "nev": f"ismetlodo-{_slug(cim)[:40]}", "feladat": _kitakar(kerdes, 300),
                "utemezes": f"0 {ora} * * {'1-5' if hetkoznap else '*'}", "ertesites": "mindig",
                "meres": {"cel": "a kézi kérés kiváltása ütemezett futással",
                          "adat": f"{len(hasonlo)} azonos fajta kérés {len(napok)} napon (nyom, {HASZNALAT_NAP} nap)",
                          "netto": f"havi ~{havi} kézi kérés kiváltva; a futás költsége a mostanival egyező, ~${atlag:.4f}"
                                   f" / alkalom (mért), a te időd megmarad",
                          "etalon": f"kézi kérés: átlag ${atlag:.4f} / alkalom, plusz a te időd",
                          "felteves": f"a futás {ora}:00-kor, {'munkanapokon' if hetkoznap else 'naponta'} (a kérések "
                                      f"szokott ideje)"}}
        return {"javaslat": felvesz(forras="hasznalat", cim=f"Automatizmus erre a kérésre: {cim}",
                                    leiras=f"{len(hasonlo)}-szor kérted kézzel {len(napok)} napon (14 nap alatt).",
                                    terv=terv, dedup_kulcs=f"hasznalat:{_slug(' '.join(sorted(sz))[:120])}"),
                "db": len(hasonlo)}
    except Exception as e:  # noqa: BLE001
        logger.warning("használati jel: a horog hibázott: %s", e)
        return None
