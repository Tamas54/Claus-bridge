"""AJÁNLÁSI SZABÁLY (a Kommandant, 2026-12-01; web-Claus fogalmazványa: Bridge #3138 + #3139).

A #26-os feladat-ügynök 17 M Ft-os portfóliója az adómentes állampapír alatt teljesítő, hozamadat nélküli alapokat is
javasolt, bruttó, nominális hozammal. A Kommandant: a tanulság általános — minden ügynök így járjon el, ha javaslatot
ad. Ezek a tesztek őrzik:
  1. EGY forrás (`prompts/ajanlasi_szabaly.md`), hét ponttal, nem pénzügy-specifikusan (#3139: terület-megfeleltetés);
  2. MINDENKI a stabil magjában kapja: a globál réteggel a Kimi, DeepSeek, GLM, az ai_task, a receptek és a cron; a
     Feldwebel magjával a Feldwebel, a Leutnant és a Coordinator; a feladat-ügynökök és a Nachtschicht a sajátjukban;
  3. a kínai modellek is kapják, ezért személyes adat nincs benne.
"""
from __future__ import annotations

import asyncio
import json

from pyramid import prompt_layers as P
from tests.test_rizs_eszkozok import kulso, sf  # noqa: F401 — pytest-fixture-ök

SZ = P.load_ajanlasi_szabaly()


# ══ 1. EGY FORRÁS ═══════════════════════════════════════════════════════════

def test_egy_forras_het_ponttal():
    assert SZ.startswith("AJÁNLÁSI SZABÁLY — minden kimenetre, ami javaslat, ajánlás, választás vagy terv")
    assert P.ajanlasi_ellenorzo() == [
        "Cél először.", "Azt számold, ami a felhasználónál marad.", "Mérd az etalonhoz.",
        "Hiányzó adatra nincs javaslat.", "Nézd meg, kié a polc.", "Dönts és rangsorolj.",
        "Ellenőrizd magad küldés előtt."]
    assert "adat hiányzik, nem javaslom" in SZ
    assert '"Ez nettóban, a valóságban mennyi?"' in SZ and '"Miért nem az egyszerűbb megoldást javaslod?"' in SZ


def test_nem_penzugy_specifikus():
    """#3139: a 2. pont területenként mást jelent, és az etalon is területfüggő."""
    for terulet in ("- pénz:", "- idő:", "- technika (eszköz, szolgáltató, architektúra):", "- vásárlás:",
                    "- utazás:", "- ügyintézés, jog:", "- tartalom, kommunikáció:"):
        assert terulet in SZ, terulet
    assert SZ.index("- pénz:") > SZ.index("2. Azt számold") and SZ.index("- tartalom") < SZ.index("3. Mérd")
    for etalon in ('"maradok a mostaninál"', '"a legolcsóbb, ami elég"', '"nem csinálok semmit"'):
        assert etalon in SZ


def test_nincs_benne_szemelyes_adat():
    """A Kimi, a DeepSeek és a GLM is kapja (globál réteg): név, cím, intézmény, e-mail nem lehet benne."""
    for tilos in ("Csizmadia", "Tamás", "Kommandant", "Makronóm", "@", "XVIII", "Beáta"):
        assert tilos not in SZ, tilos


# ══ 2. MINDENKI A STABIL MAGJÁBAN ═══════════════════════════════════════════

def test_a_globalis_reteg_viszi():
    g = P.load_global_rules()
    assert g.startswith("# Globális szabályrendszer") and g.endswith(SZ) and g.count(SZ) == 1
    teljes = P.prepend_global_rules("SAJÁT SZEREP")
    assert teljes.index(SZ) < teljes.index("SAJÁT SZEREP")      # az előtagban, a hívó szövege előtt


def test_ai_query_kimi_megkapja(kulso, sf):  # noqa: F811
    import server
    asyncio.run(server.ai_query(model="kimi", prompt="Melyik tárhelyre költözzünk?", system_prompt="teszt"))
    assert SZ in sf[0][1]["messages"][0]["content"]


def test_a_feldwebel_magja_es_aki_orokli():
    import coordinator
    import leutnant
    from feldwebel import responder
    for nev, szoveg in (("feldwebel", responder.SYSTEM_PROMPT_TEMPLATE), ("leutnant", leutnant.rendszer()),
                        ("coordinator", coordinator.rendszer())):
        assert szoveg.count(SZ) == 1, nev
    t = responder.SYSTEM_PROMPT_TEMPLATE      # a stabil magban: a VÉGREHAJTÁS után, a CÍMJEGYZÉK előtt
    assert t.index(responder.VEGREHAJTAS) < t.index(SZ) < t.index("CÍMJEGYZÉK")


def test_a_feladat_ugynok_magja():
    import feladat_ugynok as F
    assert F.MAG.count(SZ) == 1
    assert F.MAG.index(SZ) < F.MAG.index(F.KIMENET)          # a záró JSON-forma marad a mag végén


def test_a_nachtschicht_tetele():
    import nachtschicht as N
    from tests.test_nachtschicht import MOST
    from tests.test_nachtschicht import Forras as NForras
    from tests.test_nachtschicht import Kapu as NKapu
    from tests.test_nachtschicht import _valasz
    kapu = NKapu([_valasz(json.dumps({"allapot": "kesz", "osszegzes": "Kész."}))])
    t = {"jel_id": "L:L1", "tipus": "hatteranyag", "cim": "Háttér", "miert": "x", "mit": "y"}
    asyncio.run(N.dolgozik(t, N.Anyag(most=MOST), NForras(), szamla=N.Szamla(keret=2.0), chat=kapu, tools=[]))
    assert SZ in kapu.hivasok[0][1]["messages"][0]["content"]
