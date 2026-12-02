"""SZÁNDÉKOK (2026-12-02, a Hermes-átvétel egyesítése) — a Kommandant szóbeli kéréseinek determinisztikus felismerői
EGY jegyzékben.

MIÉRT
-----
„Nincs /parancs, szóban mondja” (a Kommandant, 11-22) — ezért minden csomag hozott egy-egy felismerőt: a h3 a szóbeli
ütemezést („minden hétköznap 7-kor…”) és a javaslat-választ („#J3 kérem”), a Faber a „csináld meg magadnak az X
eszközt”-öt, a h1 a „jegyezd meg”-et és a „mit mondtam múltkor”-t, a h2 a „bontsd szét”-et; a 2. körben jön a
tanulókör „tanuld meg”-je. Mindegyik reguláris kifejezés (előbb adat → determinisztikus → AI), mind kicsi, és a
helyük a saját moduljuk mellett van — egy közös réteg EGYETLEN regexbe gyúrva többet ártana (a mondatok sorrendje
és a mellékhatásuk más-más). Ami viszont hiányzott: egy hely, ahol mind fel van sorolva, a sorrendjükkel, és egy
próba, hogy két felismerő ne kapja el ugyanazt a mondatot. Ez az.

HOGYAN
------
`JEGYZEK`: név → (felismerő, hol hívódik, a sorrend a körben, példa). A felismerő itt MELLÉKHATÁS NÉLKÜLI (a
javaslatnál a `szobeli_szandek`, nem a döntő `szobeli`). `mind(szoveg)` → mely felismerők kapják el. A próba
(`tests/test_szandekok.py`) a példamondatokkal ellenőrzi, hogy mindegyiket pontosan a saját felismerője kapja.

A SORREND A KÖRBEN (ki kapja előbb a Kommandant üzenetét):
  1. `server._handle_telegram_message`: a Faber („…magadnak az X eszközt” → FEJLESZT, `faber_relay.onfejleszto_e`),
     a Faber-relay szándéka (modell: Haiku, kulcsszavas tartalékkal — NEM determinisztikus, ezért nincs a jegyzékben);
  2. `feldwebel/responder.respond`: a kezdeményezés (`kezdemenyezes.szobeli_kezel`: javaslat-válasz, aztán szóbeli
     ütemezés) — a bizalmi kapu „igen”-je (`bizalom.igen_kezel`, a legutóbbi kör javaslatára) — aztán az eszköz-
     kategóriák előtöltése (`eszkoz_ut.szandek`, a memória, a régi beszélgetés, a munkasor): ezek nem válaszolnak,
     csak eszközt töltenek elő, ezért többen is egyszerre illhetnek.
  3. a kör UTÁN (`responder._eljaras_kor` → `tanulokor.kor_utan`): a tanulókör „tanuld meg / ebből csinálj skillt” és
     „jegyezd meg” szándéka (a „jegyezd meg” a körbe a memória-eszközt is előtölti: szándékos kettős réteg, `PAROK`).

SAJÁT ESZKÖZ ELŐBB (egyesítés, 2. kör): ha egy átvett útmutató ugyanazt tudja, mint a Bridge saját eszköze (pl. a
Hermes `meeting-action-items` skillje és a Fül: a megbeszélés teendői), az útmutató fejlécében `helyette: <eszköz>`; ha
az eszköz szándéka elkapja a mondatot, az útmutató NEM töltődik elő (`eljaras.illok`) — a saját eszköz viszi, a kör nem
drágul. Az eszközök: `SAJAT_ESZKOZ`.

MIT AD
------
`JEGYZEK`, `mind(szoveg)`, `valaszolo(szoveg)` (az első VÁLASZOLÓ felismerő a sorrend szerint, vagy None),
`sajat_eszkoz(nev, szoveg)` (a Bridge saját eszközének szándéka elkapja-e).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Felismero:
    nev: str
    fv: Callable[[str], bool]
    hol: str
    valaszol: bool          # True: a kör helyett válaszol (elnyeli az üzenetet); False: előtölt vagy a kör UTÁN fut
    pelda: str
    reteg: str = "elotoltes"   # „valasz” | „elotoltes” (eszközt tölt elő a körbe) | „utana” (a kör után, háttérben)


def _faber(s: str) -> bool:
    import faber_relay
    return faber_relay.onfejleszto_e(s)


def _javaslat(s: str) -> bool:
    import javaslat
    return javaslat.szobeli_szandek(s) is not None


def _utemezes(s: str) -> bool:
    import tervrajz
    return tervrajz.felismer(s) is not None


def _memoria(s: str) -> bool:
    import memoria_mag
    return memoria_mag.szandek(s)


def _beszelgetes(s: str) -> bool:
    import beszelgetes_kereso
    return beszelgetes_kereso.szandek(s)


def _munkasor(s: str) -> bool:
    import munkasor_bekotes
    return munkasor_bekotes.szandek(s)


def _tanuld(s: str) -> bool:
    import tanulokor
    return tanulokor.szandek(s) == "tanuld"


def _jegyezd_utana(s: str) -> bool:
    import tanulokor
    return tanulokor.szandek(s) == "jegyezd"


def _felulet(s: str) -> bool:
    import openui_bekotes
    return openui_bekotes.szandek(s)


def _onismeret(s: str) -> bool:
    import kepessegek
    return kepessegek.szandek(s)


JEGYZEK: tuple[Felismero, ...] = (
    Felismero("faber_onfejleszto", _faber, "server._handle_telegram_message → Faber FEJLESZT", True,
              "állítsd be magadnak az árfolyam-figyelő eszközt", "valasz"),
    Felismero("javaslat_valasz", _javaslat, "responder → kezdemenyezes.szobeli_kezel → javaslat.szobeli", True,
              "#J3 kérem", "valasz"),
    Felismero("szobeli_utemezes", _utemezes, "responder → kezdemenyezes.szobeli_kezel → tervrajz.felismer", True,
              "minden hétköznap 7-kor küldd el a reggeli összefoglalót Telegramra", "valasz"),
    Felismero("tartos_memoria", _memoria, "responder → memoria_mag.kategoriak (előtöltés)", False,
              "mutasd a memóriádat", "elotoltes"),
    Felismero("regi_beszelgetes", _beszelgetes, "responder → memoria_mag.kategoriak (előtöltés)", False,
              "mit mondtam múltkor a Lexonomicsról?", "elotoltes"),
    Felismero("munkasor", _munkasor, "responder → munkasor_bekotes.szandek (előtöltés)", False,
              "bontsd szét ezt a kutatást, és csinálják párhuzamosan", "elotoltes"),
    Felismero("felulet", _felulet, "responder → openui_bekotes.kell_elotoltes (előtöltés, csak kabin-körben)", False,
              "mutasd táblázatban a három ajánlatot", "elotoltes"),
    Felismero("onismeret", _onismeret, "responder → eszkoz_ut.szandek (előtöltés: a képességlap, kepessegek.py)", False,
              "mutasd be a SIABOT-ot", "elotoltes"),
    Felismero("tanulokor_tanuld", _tanuld, "responder._eljaras_kor → tanulokor.kor_utan (a kör UTÁN: skill)", False,
              "ebből csinálj skillt", "utana"),
    # a „jegyezd meg” KÉT réteget indít, szándékosan: a körbe a memória-eszköz (tartos_memoria, előtöltés) ÉS a kör után
    # a tanulókör jegyzete (tanulokor_jegyezd) — ez nem ütközés, a próba ezt egy párként engedi
    Felismero("tanulokor_jegyezd", _jegyezd_utana, "responder._eljaras_kor → tanulokor.kor_utan (a kör UTÁN: jegyzet)",
              False, "jegyezd meg, hogy kedden nem érek rá", "utana"),
)
#: szándékos kettős réteg: ugyanaz a mondat a körbe előtölt ÉS a kör után tanul
PAROK = {frozenset({"tartos_memoria", "tanulokor_jegyezd"})}


def mind(szoveg: str) -> list[str]:
    """Mely felismerők kapják el a mondatot (a jegyzék sorrendjében). Sosem dob: a hibás felismerő kimarad."""
    ki = []
    for f in JEGYZEK:
        try:
            if f.fv(szoveg):
                ki.append(f.nev)
        except Exception:  # noqa: BLE001
            continue
    return ki


def valaszolo(szoveg: str) -> str | None:
    """Az első felismerő, amelyik a kör HELYETT válaszol (a sorrend a körben), vagy None."""
    for f in JEGYZEK:
        if f.valaszol:
            try:
                if f.fv(szoveg):
                    return f.nev
            except Exception:  # noqa: BLE001
                continue
    return None


def _ful(s: str) -> bool:
    import ful
    return ful.szandek(s)


#: a Bridge saját eszközei, amelyek egy átvett útmutatót kiváltanak (`helyette:` a fejlécben) — név → szándék
SAJAT_ESZKOZ: dict[str, Callable[[str], bool]] = {"ful": _ful}


def sajat_eszkoz(nev: str, szoveg: str) -> bool:
    """A Bridge `nev` eszközének szándéka elkapja-e a mondatot. Ismeretlen név vagy hiba: False (az útmutató marad)."""
    fv = SAJAT_ESZKOZ.get(str(nev or "").strip())
    try:
        return bool(fv and fv(szoveg))
    except Exception:  # noqa: BLE001
        return False
