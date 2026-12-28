"""A JÓVÁHAGYÁSI ŐR VISSZAKÉRDEZÉSE NEM ESZKÖZHIBA (12-28, Faber #58).

Az éles eset (12-25, Bridge #6011 és #6016): a modell a `faber` eszközt `jovahagy`-gyal hívta a #51-re, de a Kommandant
üzenete nem mondta ki az igent; az őr megállította, és visszakérdezett. A nyom ezt a `faber` hibájának vette: 2/6
hívás, 33%.

Amit ezek a tesztek őriznek:
  1. az őr megállít (relay nem megy ki), és a nyomban a hívás ott van, de nem hiba — a JSON- és a szöveges ágon is;
  2. a `faber` VALÓDI hibája hiba marad, és a használati jelentés továbbra is jelzi.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import hasznalat
import hopsz
import nyom
from tests.test_feladat_ugynok import _eszkozhivas, _szoveg
from tests.test_feladat_ugynok import db, feldwebel  # noqa: F401 — pytest-fixture-ök

KERES = "A heti hírlevél: ki. A számla maradjon."
DSML = ('<｜DSML｜invoke name="faber"><｜DSML｜parameter name="tipus" string="true">{tipus}</｜DSML｜parameter>'
        '<｜DSML｜parameter name="kerelem" string="false">51</｜DSML｜parameter></｜DSML｜invoke>')


@pytest.fixture
def tar(monkeypatch):
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


def _kor(responder, keres=KERES):
    with nyom.kor("feldwebel/telegram", keres, beszelgetes="telegram:42") as gy:
        gy.valasz = asyncio.run(responder.respond(keres, "42"))
    return gy.valasz


def _faber_uzenetek(get_db) -> int:
    conn = get_db()
    try:
        return conn.execute("SELECT COUNT(*) FROM messages WHERE recipient = 'faber'").fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize("tipus", ["jovahagy", "elvet"])
@pytest.mark.parametrize("ag", ["json", "szoveges"])
def test_az_or_visszakerdezese_nem_hiba_a_nyomban(feldwebel, db, tar, monkeypatch, tipus, ag):  # noqa: F811
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:teszt")
    responder, hivasok, sor, _ = feldwebel
    hivas = (_eszkozhivas("faber", {"tipus": tipus, "kerelem": 51}) if ag == "json"
             else _szoveg(DSML.format(tipus=tipus)))
    sor += [hivas, _szoveg("Élesítsem a #51-et? (igen / nem)")]
    _kor(responder)
    # az őr változatlanul megállít: a Fabernek semmi nem ment ki, a modell a visszakérdezést kapta
    assert _faber_uzenetek(db) == 0
    assert "kizárólag a Kommandanté" in json.dumps(hivasok[-1]["messages"], ensure_ascii=False)
    n = tar.utolso("telegram:42")
    assert n.eszkozok == ["faber"] and n.eszkoz_hibak == []
    assert "eszkozhiba" not in n.jelek


def test_a_faber_valodi_hibaja_hiba_marad(feldwebel, tar, monkeypatch):  # noqa: F811
    responder, _, sor, _ = feldwebel

    def _dob(*a, **k):
        raise KeyError("szandek")
    monkeypatch.setattr(responder, "_faber_uzen", _dob)
    for _ in range(3):
        sor += [_eszkozhivas("faber", {"tipus": "allapot"}), _szoveg("Nem értem el a Fabert.")]
        _kor(responder, "mi van a Faberrel?")
    assert all(n.eszkoz_hibak == ["faber"] for n in tar.listaz())
    # a mérce továbbra is jelzi: a valódi hiba a Faber bemenetére kerül
    assert [(h["nev"], h["hiba"], h["hivas"]) for h in hasznalat.faber_hasznalat(7, tar=tar)["hibas"]] == [("faber", 3, 3)]


def test_a_regi_szoveg_hibanak_szamitott():
    """Az ok maga: ugyanaz a mondat a „nem engedett” szó nélkül bizonytalan (= hiba), azzal szabály (= nem hiba)."""
    regi = ("a Faber-kérelem jóváhagyása és elvetése kizárólag a Kommandanté: a mostani üzenete nem mondja ki erre a "
            "kérelemre — kérdezz rá egy mondatban")
    assert hopsz.eszkoz_itelet("faber", regi).tipus == "bizonytalan" and not nyom.eszkoz_ok("faber", regi)
    assert hopsz.eszkoz_itelet("faber", "nem engedett: " + regi).tipus == "zaj"
