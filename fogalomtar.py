"""BRIDGE-SZÓTÁR (2026-11-30, Faber #13, HOPSZ c7ae015e35ee54ae): a Bridge SAJÁT szavai. Ezeket a gép magától
küldi a Kommandantnak egy jelentésben vagy jelzésben, de a Feldwebel máshol nem találja meg őket.

AZ ESET (11-30, hétfő): 12 óra után kiment a „Piac-eltérés — heti fitnesz” jelentés (piac_elteres.py). A Kommandant
visszakérdezett: „FITNESZ? Az meg mi a macska?” A Feldwebel keresett (search_memory, search_discussions, tudasbazis,
list_recipes), aztán azt felelte, hogy nem ismeri. Két oka volt:
  1. a szó csak a Bridge kódjában van, a memóriában és a tudásbázisban nincs;
  2. a jelentés nem volt a Feldwebel előzményében, mert az ütemezett üzenet csak Telegramra ment.

A JAVÍTÁS, LLM nélkül (11-30 délután a jelentés új neve „heti elszámolás” — Faber #14 —, a szótár mindkét
nevet ismeri):
  * Ha a Kommandant üzenetében Bridge-szó van, a magyarázata a Feldwebel pillanatképébe kerül (`pillanatkep_sor`).
    A magyarázat egy rövid, laikusnak is érthető mondat, mellette a pontos jelentés és a forrásmodul. Más üzenetnél a
    pillanatkép nem nő, ezért a tipikus kör nem drágul.
  * A piac-eltérés üzenetei a Feldwebel előzményébe is bekerülnek — 11-30-tól a központi úton: MINDEN proaktív
    Telegram-üzenet (server.py, `_proaktiv_elozmenybe`); a piac-eltérés nyilvános adatként, jel nélkül.

BŐVÍTÉS: ha egy új automatikus jelentés új szakszót hoz, ide kell egy sor: minta, magyarázat, modul. A teszt
(tests/test_fogalomtar.py) ellenőrzi, hogy a modul létezik, és hogy a minta illik a szóra.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: egy körben legfeljebb ennyi magyarázat kerül a pillanatképbe (a token-plafon miatt)
FOGALOM_MAX = 3


@dataclass(frozen=True)
class Fogalom:
    nev: str            # ahogy a Bridge üzenetében áll
    minta: str          # regex a kisbetűs, ékezet nélküli szövegen
    roviden: str        # egy-két könnyű mondat, a laikusnak
    pontosan: str       # a pontos jelentés (a forrásmodul docstringje szerint)
    modul: str          # ahol a szó születik


FOGALMAK: tuple[Fogalom, ...] = (
    Fogalom(
        # Faber #14 (11-30): a jelentés neve „heti elszámolás: mi vagy a piac?” lett; a Kommandant a régi néven is kérdez
        "heti elszámolás (11-30-ig „heti fitnesz”)", r"fitne(?:sz|ss)|heti\s+elszamol",
        "A piac-eltérés heti bizonyítványa, hétfőn 12 óra után jön. Azt mutatja, hogy a lezárult gazdasági "
        "eseményeknél (pl. az amerikai inflációnál) a mi előrejelzésünk vagy a fogadási piac (Kalshi, Polymarket) "
        "tippelt jobban.",
        "Sorozatonként: n = a lezárult összevetések száma; Δlog = a mi log-pontszámunk mínusz a piacé (pozitív = mi "
        "voltunk jobbak); p = előjelcserés próba; CI = 95%-os bootstrap-intervallum; CRPS a naiv ellen (negatív = "
        "jobbak vagyunk a „marad, ami volt” becslésnél); a jelzések száma és az árnyék-PnL. Öt időszaknál kevesebb: "
        "„kevés pár”, ilyenkor a szám még keveset mond. Árnyék-mód: nem kereskedünk, nem befektetési tanács.",
        "piac_elteres.py"),
    Fogalom(
        "piac-eltérés / árnyék-jelzés", r"piac[- ]?elteres|arnyek[- ]?(?:jelzes|mod)",
        "Naponta 12 órakor a Bridge összeveti a saját gazdasági előrejelzésünkből számolt esélyt a fogadási piacok "
        "(Kalshi, Polymarket) árával. Ha nagyon eltér, és abban a mutatóban mérhetően jók voltunk, árnyék-jelzést küld.",
        "Él = a mi valószínűségünk mínusz a piac közép-ára, százalékpontban; jelzés alapból 10 pont fölött, és csak "
        "ott, ahol a képesség-mérleg engedi. Minden összevetés a feloldás előtt a naplóba kerül (hash-lánc), a pontozás "
        "az első hivatalos közléssel történik. Csak napló és pontozás: nincs kereskedés, tőzsdei fiók és LLM-hívás.",
        "piac_elteres.py"),
    Fogalom(
        "Δlog (log-pontszám)", r"δ ?log|\bdlog\b|delta ?log|log-?pontsz",
        "Azt méri, melyik tipp adott nagyobb esélyt annak, ami végül tényleg megtörtént. A pozitív Δlog azt jelenti, "
        "hogy mi voltunk jobbak a piacnál.",
        "Eseményenként a több kategóriás log-pontszám (a sávok 0,001-es padlóval), nekünk és a piacnak ugyanazokon a "
        "sávokon; Δlog = log_mi − log_piac.",
        "piac_elteres.py"),
    Fogalom(
        "CRPS", r"\bcrps\b",
        "Pontszám a teljes előrejelzési sávra: mennyire esett közel a valódi szám ahhoz, amit vártunk. Minél kisebb, "
        "annál jobb.",
        "A heti elszámolásban a naiv sáv ellen, skálázva: (CRPS_mi − CRPS_naiv) / skála; negatív = jobbak vagyunk a naiv "
        "becslésnél (a legutóbbi érték, plusz a múltbeli változások 10–90%-os sávja).",
        "piac_elteres.py"),
    Fogalom(
        "árnyék-PnL", r"\bpnl\b",
        "Képzeletbeli nyereség vagy veszteség dollárban: ennyit hozott volna, ha minden jelzésnél tényleg fogadunk. "
        "Valódi pénz nem mozdul.",
        "Jelzésenként 1 szerződés az él irányába, (a) közép-áron, (b) a spreaden át (ask / 1 − bid), mindkettő díjjal "
        "(díj = együttható · p · (1 − p) szerződésenként).",
        "piac_elteres.py"),
    Fogalom(
        "képesség-mérleg", r"kepesseg[- ]?merleg",
        "Azt mutatja meg, melyik mutatóban vagyunk mérhetően jók. Jelzés csak ott megy ki, ahol a múltbeli "
        "pontszámunk jobb az alapvonalnál.",
        "Sorozat × előrejelző: CRPS-különbség az alapvonaltól (vagy log-pontszám a piac ellen), legalább min_n pár, "
        "előjelcserés p ≤ max_p. Források: a szimulátor backtesztje és a saját feloldott árnyék-napló.",
        "piac_elteres.py"),
    Fogalom(
        "HOPSZ", r"\bhopsz\b",
        "Ha egy ügynökünk élesben elakad, mert hiányzik egy képessége vagy hibás egy eszköze, a Bridge magától "
        "kérelmet küld a Fabernek, hogy javítsa meg.",
        "LLM nélküli felismerés; a hálózati hiba, a keret és a Kommandant szabálya nem megy. Ugyanaz a hiba 7 napig "
        "egyszer, naponta legfeljebb HOPSZ_NAPI_MAX (alapból 3). A Faber javítása csak a Kommandant [Mehet]-jére "
        "élesedik.",
        "hopsz.py"),
)

_MINTAK = tuple((f, re.compile(f.minta)) for f in FOGALMAK)


def ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def illok(szoveg: str, n: int = FOGALOM_MAX) -> list[Fogalom]:
    """A szövegben szereplő Bridge-szavak (legfeljebb n), a szótár sorrendjében."""
    t = ekezet_nelkul(szoveg)
    if not t.strip():
        return []
    return [f for f, m in _MINTAK if m.search(t)][:n]


def pillanatkep_sor(szoveg: str) -> str:
    """A Feldwebel pillanatképének sora, ha a Kommandant üzenetében Bridge-szó van. Ha nincs benne, üres szöveg."""
    fs = illok(szoveg)
    if not fs:
        return ""
    sorok = ["A BRIDGE SAJÁT SZAVAI a kérdésben (a Bridge kódjából, ADAT): ezt a Bridge maga küldte vagy használja. "
             "Ha a Kommandant erre kérdez, magyarázd el röviden, egyszerűen, és ne mondd, hogy nem ismered:"]
    sorok += [f"- {f.nev} ({f.modul}): {f.roviden} Pontosan: {f.pontosan}" for f in fs]
    return "\n".join(sorok)
