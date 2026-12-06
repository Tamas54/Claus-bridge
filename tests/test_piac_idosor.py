"""PIACI IDŐSOR + KORRELÁCIÓ és a NÉVELŐ SZÁM ELŐTT (12-06) — hálózat nélkül.

A Kommandant (Telegram, 12-06 17:07): „Hogy áll a bitcoin árfolyam? Mik a tendenciák? Van összefüggésben az arannyal?”
— a Feldwebel csak pillanatnyi árat kérhetett le, a korrelációt egy harmadik fél cikkéből idézte, a válaszban négyszer
„a 52 hetes” állt. Az ígéretek: (1) a `market_quote` `period`-dal napi záróárakból összegez, `compare`-rel a két eszköz
korrelációját a közös napokon számolja (hétvége: a kripto igen, az arany nem); (2) a piaci kérdés a makró-kategóriát
(econ_calendar, Makronóm) is betölti; (3) a szám előtti „a” a kiejtés szerint „az” lesz, fordítva és angol szövegben nem.
"""
from __future__ import annotations

import asyncio
import json
import math
from datetime import date, timedelta

import nevelo
import piac_idosor as pi


def _sor(kezd: str, arak: list[float], hetvege: bool = True) -> list[tuple[str, float]]:
    d, ki, i = date.fromisoformat(kezd), [], 0
    while i < len(arak):
        if hetvege or d.weekday() < 5:
            ki.append((d.isoformat(), arak[i]))
            i += 1
        d += timedelta(days=1)
    return ki


# ── (1) idősor és korreláció ─────────────────────────────────────────────────────────────────────────────────────

def test_zaroarak_a_history_valaszbol_hibas_sorok_nelkul():
    v = {"symbol": "GC=F", "data": [{"date": "2026-12-02", "close": 3679.5}, {"date": "2026-12-01", "close": 3627.7},
                                   {"date": "2026-12-03", "close": None}, {"date": "", "close": 1.0},
                                   {"date": "2026-12-04", "close": "3783.3"}]}
    assert pi.zaroarak(v) == [("2026-12-01", 3627.7), ("2026-12-02", 3679.5), ("2026-12-04", 3783.3)]
    assert pi.zaroarak(None) == [] and pi.zaroarak("hiba") == []


def test_osszegzes_valtozas_csucs_melypont():
    arak = [100.0] * 20 + [120.0] + [90.0] * 10 + [99.0]
    s = pi.osszegez("BTC-USD", _sor("2026-11-01", arak))
    assert s["valtozas_szazalek"] == -1.0
    assert s["csucs"]["zaro"] == 120.0 and s["csucs"]["datum"] == "2026-11-21"
    assert s["melypont"]["zaro"] == 90.0 and s["csucs"]["tavolsag_szazalek"] == -17.5
    assert s["trend_mintapontok"][-1] == {"datum": "2026-12-02", "zaro": 99.0}
    assert len(s["trend_mintapontok"]) <= pi.MINTAPONT + 1
    assert s["valtozas_7_nap_szazalek"] == 10.0          # 7 nappal korábban 90 volt
    assert pi.osszegez("X", [("2026-12-01", 1.0)])["hiba"]


def test_korrelacio_tokeletes_es_ellentetes():
    a = [100 * math.exp(0.01 * math.sin(i)) for i in range(60)]
    b = [50 * math.exp(0.02 * math.sin(i)) for i in range(60)]          # ugyanaz a mozgás, kétszeres
    c = [50 * math.exp(-0.01 * math.sin(i)) for i in range(60)]         # ellentétes
    sa, sb, sc = _sor("2026-09-01", a), _sor("2026-09-01", b), _sor("2026-09-01", c)
    assert pi.korrelacio("A", sa, "B", sb)["korrelacio_teljes"] == 1.0
    k = pi.korrelacio("A", sa, "C", sc)
    assert k["korrelacio_teljes"] == -1.0 and k["korrelacio_utolso_30"] == -1.0
    assert "korrelacio_utolso_90" not in k                               # 59 hozam: a 90 napos nem jár


def test_korrelacio_csak_a_kozos_napokon_hetvege_nelkul():
    btc = _sor("2026-10-01", [100 + i for i in range(70)], hetvege=True)      # minden nap
    arany = _sor("2026-10-01", [200 + 2 * i for i in range(50)], hetvege=False)  # csak hétköznap
    k = pi.korrelacio("BTC-USD", btc, "GC=F", arany)
    kozos = {d for d, _ in btc} & {d for d, _ in arany}
    assert k["kozos_napok"] == len(kozos)
    assert all(date.fromisoformat(d).weekday() < 5 for d in kozos)
    assert k["korrelacio_teljes"] is not None


def test_keves_kozos_napnal_nincs_szam():
    k = pi.korrelacio("A", _sor("2026-12-01", [1, 2, 3, 4, 5.0]), "B", _sor("2026-12-01", [2, 3, 4, 5, 6.0]))
    assert "korrelacio_teljes" not in k and "kevés" in k["hiba"]


def test_idoszak_csak_a_megengedett():
    assert pi.idoszak("3mo") == "3mo" and pi.idoszak("3 hónap") == pi.ALAP_IDOSZAK and pi.idoszak(None) == "6mo"


def test_market_quote_perioddal_es_comparerel_history_t_ker(monkeypatch):
    from feldwebel import responder as r
    hivasok = []
    btc = _sor("2026-06-01", [40000 + 100 * math.sin(i / 3) + 10 * i for i in range(180)])
    # az arany UGYANAZT a naptári hullámot követi, csak hétköznap van ára
    arany = [(d, 3500 + 5 * math.sin(i / 3) + i) for i, (d, _) in enumerate(btc)
             if date.fromisoformat(d).weekday() < 5]

    async def hamis(name, args):
        hivasok.append((name, dict(args)))
        sor = btc if args["symbol"] == "BTC-USD" else arany
        return json.dumps({"symbol": args["symbol"], "data": [{"date": d, "close": c} for d, c in sor]})

    monkeypatch.setattr(r, "_econ_via_statdata", hamis)
    ki = json.loads(asyncio.run(r._piac_idosor({"symbol": "BTC-USD", "compare": "GC=F", "period": "6mo"})))
    assert [(n, a["action"], a["period"]) for n, a in hivasok] == [("market_quote", "history", "6mo")] * 2
    assert [e["symbol"] for e in ki["eszkozok"]] == ["BTC-USD", "GC=F"]
    assert ki["osszefugges"]["korrelacio_teljes"] > 0.9                  # ugyanaz a hullám mindkettőben
    assert "Yahoo" in ki["forras"]


def test_a_piac_idosor_eszkoz_a_history_utat_hivja(monkeypatch):
    from feldwebel import responder as r
    hivasok = []

    async def hamis(name, args):
        hivasok.append(dict(args))
        return json.dumps({"symbol": args["symbol"], "data": []})

    monkeypatch.setattr(r, "_econ_via_statdata", hamis)
    ki = json.loads(asyncio.run(r._execute_tool("piac_idosor", {"symbol": "BTC-USD", "period": "kicsi"}, None)))
    assert hivasok == [{"symbol": "BTC-USD", "action": "history", "period": "6mo", "interval": "1d"}]
    assert ki["eszkozok"][0]["hiba"]                                     # üres sor: kimondott hiány, nem kitalált szám


def test_market_quote_valtozatlanul_quote(monkeypatch):
    from feldwebel import responder as r
    hivasok = []

    async def hamis(name, args):
        hivasok.append(dict(args))
        return json.dumps({"symbol": args["symbol"], "price": 1.0})

    monkeypatch.setattr(r, "_econ_via_statdata", hamis)
    asyncio.run(r._execute_tool("market_quote", {"symbol": "BTC-USD"}, None))
    assert hivasok == [{"symbol": "BTC-USD", "action": "quote"}]


def test_a_piac_idosor_halasztott_a_makro_kategoriaban_a_mag_valtozatlan():
    from feldwebel import eszkoz_ut, responder as r
    d = next(t["function"] for t in r.TOOLS if t["function"]["name"] == "piac_idosor")
    assert {"symbol", "period", "compare"} <= set(d["parameters"]["properties"])
    assert eszkoz_ut.kategoria("piac_idosor") == "makro" and "piac_idosor" not in eszkoz_ut.MAG
    mq = next(t["function"] for t in r.TOOLS if t["function"]["name"] == "market_quote")
    assert set(mq["parameters"]["properties"]) == {"symbol"}             # a mag-eszköz bájtra ugyanaz


# ── (2) útválasztás ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_piaci_kerdes_a_makro_kategoriat_is_betolti():
    from feldwebel import eszkoz_ut
    assert "makro" in eszkoz_ut.szandek("Hogy áll a bitcoin árfolyam ? Mik a tendenciák? Van összefüggésben az arannyal?")
    assert "makro" in eszkoz_ut.szandek("Mennyi most az euró árfolyama?")
    assert "makro" in eszkoz_ut.szandek("Mi a korreláció a Nasdaq és a DAX között?")
    assert "makro" not in eszkoz_ut.szandek("Milyen idő lesz holnap Budapesten?")


# ── (3) névelő ───────────────────────────────────────────────────────────────────────────────────────────────────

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
