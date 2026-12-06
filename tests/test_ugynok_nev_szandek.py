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
