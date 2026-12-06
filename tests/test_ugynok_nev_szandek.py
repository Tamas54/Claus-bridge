"""12-06, a Kommandant valódi mondata (próbakérdés = hibakereső): „A Fontos levelek figyelője: óránként 7 és 22 óra
között, előfeltétel új levél, előszűrő haiku.” — a Feldwebel a levélküldést töltötte be („Mit kell küldeni, kinek?”), az
`ugynok` eszközt nem: a minta a „figyelője” alakot nem fogta, és az ügynök nevét senki nem nézte."""
from __future__ import annotations

import feladat_ugynok as F
from feldwebel import eszkoz_ut
from tests.test_ugynok_elofeltetel import db  # noqa: F401 — a fixture
from tests.test_feladat_ugynok import _letrehoz

MONDAT = "A Fontos levelek figyelője: óránként 7 és 22 óra között, előfeltétel új levél, előszűrő haiku."


def test_a_valodi_mondat_az_ugynokot_tolti_elo():
    assert "feladat_ugynokok" in eszkoz_ut.szandek(MONDAT)


def test_toldalekos_alakok():
    for s in ("állítsd le a kamatfigyelőt", "a levélfigyelőnek legyen előszűrője", "mit csinál a figyelője?"):
        assert "feladat_ugynokok" in eszkoz_ut.szandek(s), s


def test_az_ugynok_neve_felismerve(db):  # noqa: F811
    _letrehoz(db, nev="Fontos levelek figyelője", feladat="Nézd át az új leveleket, és szólj, ha valami fontos.",
              utemezes="0 * * * *")
    F._NEV_CACHE["t"] = 0.0
    assert F.nev_szerepel(db, "a fontos levelek figyeloje fusson ritkabban")
    assert F.nev_szerepel(db, MONDAT)
    assert not F.nev_szerepel(db, "küldj egy levelet Zolinak")


def test_az_ugynok_a_targy_a_levelezes_nem_toltodik_elo():
    """12-06 10:59, másodszor: mindkét kategória betöltődött, a Haiku-szintű Feldwebel a LEVELEZÉS útmutatót olvasta elöl."""
    assert "levelezes" not in eszkoz_ut.szandek(MONDAT)
    assert "levelezes" not in eszkoz_ut.szandek("szólj, ha jön levél a NAV-tól")
    for s in ("küldj levelet Zolinak, és szólj, ha válaszolt", "írj egy e-mailt a figyelőnek",
              "válaszolj a levélre, és indíts egy figyelőt"):
        k = eszkoz_ut.szandek(s)
        assert "levelezes" in k and "feladat_ugynokok" in k, s
    assert "levelezes" in eszkoz_ut.szandek("írj levelet Bélának")


def test_az_ures_visszakerdezes_visszadobas():
    """12-06 10:37, 10:59, 11:13 — mindháromszor ez jött vissza a Kommandant mondatára."""
    from feldwebel import visszadobas as v
    for valasz in ("A levelezés eszközök betöltődtek. Mit kell küldeni, kinek, és mi legyen a tárgya?",
                   "Rendben, az eszközök betöltődtek. Mit intézzek, és kinek?",
                   "Az ügynök-, vita-, bizalmi-szabály-, feladat- és eljárás-eszközök betöltődtek. Mit intézzek?"):
        assert v.visszadob(valasz) == "ures_visszakerdezes", valasz
    # a konkrét tisztázó kérdés továbbra sem visszadobás
    assert v.visszadob("Két Fontos levelek figyelője van: melyikre gondolsz, a 31-esre vagy a 34-esre?") is None
    assert v.visszadob("Beállítottam: óránként 7 és 22 között fut, előfeltétel új levél, előszűrő Haiku.") is None
