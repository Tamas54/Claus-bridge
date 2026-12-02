"""A PIACI PULZUS SZÁM-ELLENŐRZŐJE (12-02, Venice-költség 2. kör).

MÉRVE (a Railway-napló, 12-01–02, 6 futás × 12 kiadás): 42 kiadást dobott el a kód „a bemenetben nem szereplő szám”
miatt — a kifizetett hívás kárba ment, a magyar kiadás pulzusa 11-30 óta nem frissült. Az eldobott számok
(-1,59 / -1,37 / -0,76 / -0,56 / -0,30) a LEGROSSZABB US-SZEKTOR napi változásai: a tényblokk kiírja őket, de az
ellenőrző ismert-listája a szektorokat nem tartalmazta; a pozitív szám véletlen különbség-egyezéssel átment, a negatív
soha. A javítás: a szektorok az ismert számok közé kerülnek, és a különbségeket (reálhozam, görbe, szélesség, haza vs.
Európa) a KÓD számolja, a modell csak idézi (`_szamitott_blokk`, PULSE_PROMPT_VERSION 7).

A próba-adat az éles de-kiadás 12-02 18:11-es piaci blokkja (tests/adat/pulzus_1202_1811_de.json).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from plugins import area_briefs as ab

ADAT = json.loads((Path(__file__).parent / "adat" / "pulzus_1202_1811_de.json").read_text(encoding="utf-8"))


def _brief(lang: str = "de") -> dict:
    b = copy.deepcopy(ADAT)
    b["lang"] = lang
    return b


def test_a_legrosszabb_szektor_negativ_valtozasa_mar_nem_ejti_ki_a_pulzust():
    """12-02 18:11: a hu, it, pl, el, zh, ru, uk pulzus a technológiai szektor -0,56%-a miatt esett ki."""
    b = _brief()
    assert b["market"]["sectors"]["technologia"] == -0.56
    mondat = "Die Technologie war mit -0,56% der schwächste der elf US-Sektoren."
    assert ab.validate_review(mondat, b) == []
    # az ok, kimérve: szektorok nélkül ugyanez a mondat elbukik (ez volt az élő ellenőrző viselkedése)
    regi = _brief()
    regi["market"]["sectors"] = {}
    assert any("nem szereplo szam" in h for h in ab.validate_review(mondat, regi))


def test_a_kitalalt_szam_tovabbra_is_kiesik():
    assert ab.validate_review("Der Energiesektor fiel um -3,91% auf 1 234,57 Punkte.", _brief())


def test_a_kulonbsegeket_a_kod_szamolja_es_a_prompt_kozli():
    b = _brief()
    szamolt = {c: v for c, v, _ in ab._szamitott(b)}
    assert szamolt["REAL YIELD: US 10-year yield minus US CPI inflation"] == 1.37        # 5,068 − 3,7
    assert szamolt["CURVE: US 30-year minus 10-year yield, today"] == 0.35              # 5,42 − 5,068
    assert szamolt["BREADTH: equal-weighted S&P 500 minus S&P 500, today"] == 0.54      # 0,74 − 0,20
    assert szamolt["HOME: index_dax minus Euro Stoxx 50, today"] == -0.24               # 0,95 − 1,19
    prompt = ab._pulse_prompt(b, "German")
    assert ab.SZAMITOTT_FEJ in prompt and "REAL YIELD" in prompt and "-0.24 pp" in prompt
    assert "never subtract two numbers yourself" in prompt
    assert ab.PULSE_PROMPT_VERSION == 7
    # a számolt, ELŐJELES különbséget az ellenőrző ismeri (az abszolút különbség-szabály ezt nem fogta)
    assert ab.validate_review("Der DAX lag mit -0,24 Prozentpunkten hinter dem Euro Stoxx 50.", b) == []


def test_hianyzo_adatnal_a_szamolt_blokk_csendben_kimarad():
    assert ab._szamitott({}) == [] and ab._szamitott_blokk({}) == ""
    b = _brief()
    del b["market"]["global"]["us_30y"]
    nevek = [c for c, _, _ in ab._szamitott(b)]
    assert not any(c.startswith("CURVE") for c in nevek) and any(c.startswith("REAL YIELD") for c in nevek)
    assert ab._szamitott({"market": {"global": "nem szótár"}}) == []          # rossz alak: nem dob


def test_magyar_szoveg_nem_magyar_kiadasban_kiesik():
    """12-02 06:11: a pl, el, tr, es, fr pulzus magyarul készült — a szám-ellenőrző javítása után ezt külön kell fogni."""
    # a 12-02 18:11-es hu-pulzus eleje (a napló), számok nélkül; MÉRVE a tárolt kiadásokon: a magyar szöveg jele
    # 21–46, a többi nyelvé 0 — a 18:12-es es- és fr-pulzus, a de-, es- és tr-szemle ma élesben MAGYARUL áll
    hu = ("A világpiacok szerdán csendes, de nem egységes képet mutattak, és a legtöbb kvóta a zajküszöbön belül "
          "maradt. A technológiai szektor viszont gyengült, ezért a széles index alig mozdult, a kisvállalatok pedig "
          "erősödtek.")
    assert "magyar szoveg nem-magyar kiadasban" in ab.validate_review(hu, _brief("pl"))
    assert ab.validate_review(hu, _brief("hu")) == []
    assert ab.validate_review("Rynki światowe zamknęły się wzrostem; najsłabszy był sektor zdrowia.", _brief("pl")) == []


def test_a_tarolt_magyar_szemle_idegen_kiadasban_nem_hasznosul_ujra():
    """12-02: a de/es/tr makró-szemle magyarul állt; változatlan makrónál is újra kell írni."""
    from plugins import area_briefs as A
    magyar = ("A forint gyengült, és az infláció továbbra is magas, de a jegybank nem változtatott a kamaton; "
              "ezért a következő hónapokban lassú javulás várható, és ez a lakosság számára is érezhető lesz.")
    assert A._magyar_jel(magyar) >= 4
    assert A._magyar_jel("Der Forint schwächte sich ab, und die Inflation bleibt hoch.") < 4
