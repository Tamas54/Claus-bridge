"""PIACI KÉRDÉS: a MEGLÉVŐ eszköz (Makronóm yfinance) és a NÉVELŐ SZÁM ELŐTT (12-06) — hálózat nélkül.

A Kommandant (Telegram, 12-06 17:07): „Hogy áll a bitcoin árfolyam? Mik a tendenciák? Van összefüggésben az arannyal?”
— a Feldwebel csak pillanatnyi árat kért le, a korrelációt egy harmadik fél cikkéből idézte, a válaszban négyszer
„a 52 hetes” állt. A Kommandant: „VANNAK eszközeink, és fel se merült benne, hogy használja” — külön eszköz nem kell.
Az ígéretek: (1) a piaci kérdés a makró-kategóriát (Makronóm, econ_calendar) betölti, és az útmutató a Makronóm
yfinance history-jára és `compare`-jére mutat; nincs külön piaci idősor-eszköz; (2) a szám előtti „a” a kiejtés
szerint „az” lesz, fordítva és angol szövegben nem.
"""
from __future__ import annotations

import nevelo


# ── (1) útválasztás: a meglévő eszköz ────────────────────────────────────────────────────────────────────────────

def test_a_piaci_kerdes_a_makro_kategoriat_is_betolti():
    from feldwebel import eszkoz_ut
    assert "makro" in eszkoz_ut.szandek("Hogy áll a bitcoin árfolyam ? Mik a tendenciák? Van összefüggésben az arannyal?")
    assert "makro" in eszkoz_ut.szandek("Mennyi most az euró árfolyama?")
    assert "makro" in eszkoz_ut.szandek("Mi a korreláció a Nasdaq és a DAX között?")
    assert "makro" not in eszkoz_ut.szandek("Milyen idő lesz holnap Budapesten?")


def test_az_utmutato_a_makronom_idosorara_mutat_kulon_eszkoz_nincs():
    from feldwebel import eszkoz_ut, responder as r
    u = eszkoz_ut.KATEGORIAK["makro"]["utmutato"]
    assert "yfinance" in u and "history" in u and "compare" in u and "econ_calendar" in u
    assert "makronom" in eszkoz_ut.KATEGORIAK["makro"]["eszkozok"]
    nevek = {t["function"]["name"] for t in r.TOOLS}
    assert "piac_idosor" not in nevek                                    # nincs spanyolviasz
    mq = next(t["function"] for t in r.TOOLS if t["function"]["name"] == "market_quote")
    assert set(mq["parameters"]["properties"]) == {"symbol"}             # a mag-eszköz bájtra ugyanaz


# ── (2) névelő ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_nevelo_a_feldwebel_valaszabol():
    be = ("A 52 hetes csúcstól (97 861) −52,3%. Mindkettő a 52 hetes mélypont közelében jár. A 50 napos korreláció "
          "kb. 65%. A 90 napos korreláció 0,14. a 2026-os éves érték 0,43. A 105,3-es csúcs közelében.")
    ki = nevelo.javit(be)
    assert ki.count("Az 52 hetes") == 1 and "az 52 hetes mélypont" in ki and "Az 50 napos" in ki
    assert "A 90 napos" in ki and "a 2026-os" in ki and "A 105,3-es" in ki


def test_nevelo_szabalyai():
    for szam, kell in (("1", True), ("5", True), ("50", True), ("500", True), ("5000", True), ("1000", True),
                       ("1 200", True), ("1990", True), ("1,5", True), ("10", False), ("11", False), ("100", False),
                       ("15", False), ("12 000", False), ("150 000", False), ("1000000", True), ("2", False),
                       ("8", False), ("0", False)):
        assert nevelo.kell_z(szam) is kell, szam
    assert nevelo.javit("a 1. pont és a 5. helyen, a 10. körben") == "az 1. pont és az 5. helyen, a 10. körben"
    assert nevelo.javit("a 1990-es években, a 15:00-s futás") == "az 1990-es években, a 15:00-s futás"


def test_nevelo_nem_nyul_ahhoz_ami_nem_nevelo():
    assert nevelo.javit("a lényeg az 3 pont") == "a lényeg az 3 pont"          # névmás: fordítva nem javít
    assert nevelo.javit("This is a 5-year plan, a 50 percent chance") == "This is a 5-year plan, a 50 percent chance"
    assert nevelo.javit("`a 5` és https://x.hu/a 5") == "`a 5` és https://x.hu/a 5"
    assert nevelo.javit("kód: ```\nx = a 5\n```") == "kód: ```\nx = a 5\n```"
    assert nevelo.javit("vita 5 percig, Béla 5 pontot kapott") == "vita 5 percig, Béla 5 pontot kapott"
    assert nevelo.javit("a 5x szorzó") == "a 5x szorzó"                       # nem szám-határ: nem nyúl hozzá
    assert nevelo.javit("") == "" and nevelo.javit(None) == ""
