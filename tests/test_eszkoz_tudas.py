"""ESZKÖZ-TUDÁS (12-06): ha van egy eszközünk, a Feldwebel tudjon róla — a hétköznapi kérdés töltse be.

A Kommandant: „általános szabály: ha van egy eszközünk, legalább tudjunk róla, meg használjuk... ha már van :D”
(előtte a bitcoin–arany kérdés: a Makronóm yfinance megvolt, a Feldwebel nem töltötte be). Az eszköz-audit a külső
szerverek (Makronóm, Echolot, Engine, Földgömb, Lexonomics, Medical, Studio, Trivago) képességeire egy-egy hétköznapi
kérdést tett; ez a teszt a kérdés → kategória útválasztást rögzíti, LLM és hálózat nélkül. A mag eszközei (pillanatnyi
ár, árfolyam, webkeresés, Echolot-alapkeresés) kategória nélkül is ott vannak — ezek nincsenek itt."""
from __future__ import annotations

import pytest

from feldwebel import eszkoz_ut as E

PROBAK = [
    # Makronóm (makro)
    ("makro", "Hogy áll a bitcoin árfolyam? Van összefüggésben az arannyal?"),
    ("makro", "Mikor fizet osztalékot a Mol, és mikor lesz a gyorsjelentése?"),
    ("makro", "Mit mondanak az elemzők, mi az Nvidia célára?"),
    ("makro", "Mi ment ma a legjobban a tőzsdén?"),
    ("makro", "Kik shortolják a Teslát, hogy állnak a spekulánsok az aranyban?"),
    ("makro", "Mennyit exportál Magyarország Németországba?"),
    ("makro", "Hogy alakultak a lakásárak az elmúlt húsz évben?"),
    ("makro", "Hogy alakult az olajár az elmúlt fél évben?"),
    # Echolot (hirek)
    ("hirek", "Mit mond ez a YouTube-videó? https://youtu.be/abc"),
    ("hirek", "Mit írnak a Twitteren és a Redditen Orbánról?"),
    ("hirek", "Igaz ez az állítás, hogy a kormány bezárja a határt?"),
    ("hirek", "Melyik lap írta át csendben a címét?"),
    ("hirek", "Mi a mai horoszkópom?"),
    ("hirek", "Adj egy jó receptet vacsorára csirkéből"),
    ("hirek", "Milyen a Telex politikai beállítottsága, mennyire baloldali?"),
    ("hirek", "Írj egy videó-forgatókönyvet a csatornámnak a kurszki csatáról"),
    ("hirek", "Mi a felkapott téma ma a Google-ben és a Wikipédián?"),
    ("hirek", "Készíts sajtószemlét a migrációról"),
    # Engine (web_melyebb)
    ("web_melyebb", "Figyeld ezt az oldalt, és szólj, ha változik az ára: https://x.hu/termek"),
    ("web_melyebb", "Csinálj táblázatot a magyar egyetemek tandíjairól, forrásokkal"),
    ("web_melyebb", "Töltsd le ennek a weboldalnak az összes aloldalát"),
    ("web_melyebb", "Mennyibe kerül egy szálloda Rómában jövő hétvégén?"),
    # Földgömb
    ("foldgomb", "Mikor indul a következő SpaceX rakéta, mi volt az utolsó kilövés?"),
    ("foldgomb", "Van dugó most az M0-son?"),
    ("foldgomb", "Mutass egy friss műholdképet Gázáról"),
    ("foldgomb", "Hol vannak adatközpontok Budapest körül?"),
    ("foldgomb", "Milyen magasan van a Kékes teteje?"),
    ("foldgomb", "Van most hurrikán valahol?"),
    ("foldgomb", "Látom ma este a nemzetközi űrállomást?"),
    # Lexonomics, Medical, Studio
    ("jog", "Mit mond a Ptk. 6:519. §-a?"),
    ("egeszseg", "Milyen mellékhatásai vannak az ibuprofennek?"),
    ("dokumentum", "Csinálj egy diagramot ebből a táblázatból"),
    ("dokumentum", "Állítsd helyre ezt a régi családi fotót"),
]


@pytest.mark.parametrize("kat,kerdes", PROBAK)
def test_a_hetkoznapi_kerdes_betolti_a_meglevo_eszkozt(kat, kerdes):
    assert kat in E.szandek(kerdes), (kerdes, E.szandek(kerdes))


@pytest.mark.parametrize("kerdes", [
    "Szia, hogy vagy?",
    "Köszönöm, rendben.",
    "Állítsd be a figyelőt óránkéntire",          # a „beállítás” nem állítás-ellenőrzés
    "Milyen idő lesz holnap Budapesten?",
])
def test_a_hetkoznapi_beszelgetes_nem_tolt_be_hireket_es_makrot(kerdes):
    k = E.szandek(kerdes)
    assert "hirek" not in k and "makro" not in k and "foldgomb" not in k, (kerdes, k)
