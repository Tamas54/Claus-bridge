"""BRIDGE-SZÓTÁR (Faber #13, HOPSZ c7ae015e35ee54ae, 11-30), hálózat nélkül.

Az eset: hétfőn 12 óra után kiment a „Piac-eltérés — heti fitnesz” jelentés. A Kommandant: „FITNESZ? Az meg mi a
macska?” A Feldwebel azt felelte, hogy nem ismeri (HOPSZ: hiányzó képesség). Két ok volt: a jelentés nem volt az
előzményében, és a Bridge saját szavát sehol nem találta meg.

  1. A HIBA: a régi válasz ugyanazt a HOPSZ-aláírást adja, mint élesben.
  2. A JAVÍTÁS, végig a Feldwebel körén (hamis kapu, a test_karcsu `kor` fixture-je): a piac-eltérés üzenete az
     előzménybe kerül, és a kérdésben szereplő Bridge-szó magyarázata a pillanatképbe.
  3. Őrök: a tipikus üzenet pillanatképe nem nő, a szótár minden sora él (a modul létezik, a név illik a mintára), a
     heti jelentés szakszavai a szótárban vannak, és a jelentés maga is megmondja, mi ez.

11-30 délután (fix/vegrehajtas): a jelentés neve „heti elszámolás” lett (Faber #14) — a szótár mindkét nevet ismeri;
a piac-eltérés üzenete a KÖZPONTI úton kerül az előzménybe (`server._proaktiv_elozmenybe`, minden proaktív üzenet),
ezért a hamis Telegram a nyers küldő (`server._telegram_kuld`) helyére kerül.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import fogalomtar
import hopsz
import piac_elteres as pe
import server
from tests.test_karcsu import ELOTOLTOTT_PLAFON, becsles, kor  # noqa: F401

KERDES = "FITNESZ? Az meg mi a macska?"
GYOKER = Path(__file__).resolve().parent.parent


def _run(c):
    return asyncio.run(c)


def _heti() -> str:
    """Egy hétfői jelentés, ahogy a piac_elteres.heti_szoveg kiírja (kitalált számokkal)."""
    return pe.heti_szoveg({"most": "2026-11-30T11:05:00+00:00", "ervenytelen": 0, "sorozatok": {"US:inflation": {
        "n": 2, "n_idoszak": 2, "uj_a_heten": 1, "kevés_par": True, "dlog_atlag": 0.21, "dbrier_atlag": 0.03,
        "crps_naiv_ellen_norm": -0.12, "jelzesek": 1, "pnl_kozepen": 0.31, "pnl_spreaddel": 0.27,
        "pnl_likviditas_nelkul_spreaddel": 0.27, "p": 0.5, "ci95": [-0.1, 0.5]}}})


# ── 1. A HIBA ─────────────────────────────────────────────────────────────

def test_a_regi_valasz_ugyanazt_a_hopszot_adja_mint_elesben():
    regi = "Nem tudom, mi a FITNESZ. Kerestem a memóriában, a vitákban és a tudásbázisban, de nem találtam."
    lel = hopsz.kimenet_itelet(regi, KERDES, "a Feldwebel", vedett=True)
    assert lel is not None and lel.tipus == "hiany" and lel.hibatipus == "kepesseg_hiany"
    assert lel.eszkoz == "a Feldwebel („FITNESZ”)"
    assert lel.hiba.startswith("a válasza szerint nem ismeri ezt: „FITNESZ” (a kérésben szerepelt)")
    # a javított kör válasza (magyarázat) már nem HOPSZ
    jo = ("A heti fitnesz a piac-eltérés heti bizonyítványa: azt mutatja, hogy a lezárult eseményeknél a mi "
          "előrejelzésünk vagy a Kalshi és a Polymarket tippelt jobban.")
    assert hopsz.kimenet_itelet(jo, KERDES, "a Feldwebel", vedett=True) is None


# ── 2. A JAVÍTÁS a Feldwebel körén ────────────────────────────────────────

@pytest.fixture
def kuldott(monkeypatch):
    """A szerver piac-eltérés-küldője hamis Telegrammal (a nyers küldő; a központi előzmény-írás a valódi
    `_telegram_push`-ban fut); az előzmény a `kor` fixture adatbázisába megy."""
    ki = []

    async def push(t):
        ki.append(t)
        return True
    monkeypatch.setattr(server, "_telegram_kuld", push)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", True)
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "42")
    return ki


def test_a_feldwebel_latja_a_jelentest_es_a_szo_magyarazatat(kor, kuldott):
    futtat, _ = kor
    _run(server._piac_elteres_kuld(_heti()))
    assert len(kuldott) == 1 and "<b>Piac-eltérés — heti elszámolás" in kuldott[0]

    p, kw = futtat(KERDES)
    uzenetek = p["messages"]
    # a jelentés az előzményben van, HTML nélkül, a Kommandant kérdése előtt
    elozmeny = [m["content"] for m in uzenetek if m["role"] == "assistant"]
    assert any(c.startswith("Piac-eltérés — heti elszámolás") and "<b>" not in c for c in elozmeny), elozmeny
    # a pillanatkép elmagyarázza a szót: mi ez, honnan jön, és hogy ne mondja, hogy nem ismeri
    pk = [m["content"] for m in uzenetek if m["role"] == "system" and str(m["content"]).startswith("PILLANATKÉP")]
    assert len(pk) == 1
    assert "A BRIDGE SAJÁT SZAVAI" in pk[0] and "heti elszámolás (11-30-ig „heti fitnesz”) (piac_elteres.py)" in pk[0]
    assert "Kalshi, Polymarket" in pk[0] and "ne mondd, hogy nem ismered" in pk[0]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


def test_a_piac_elteres_uzenete_jel_nelkul_kerul_az_elozmenybe(kor, kuldott):
    _run(server._piac_elteres_kuld("<b>Árnyék-jelzés — piac-eltérés</b> (csak napló &amp; pontozás)"))
    from feldwebel import get_ctx
    c = get_ctx().get_db()
    sor = c.execute("SELECT role, agent_id, content FROM telegram_history WHERE chat_id = '42' ORDER BY id DESC "
                    "LIMIT 1").fetchone()
    assert tuple(sor) == ("assistant", "proaktiv/piac-elteres", "Árnyék-jelzés — piac-eltérés (csak napló & pontozás)")
    import futar_kliens
    assert not futar_kliens.vedett_elozmeny(sor["agent_id"])     # nyilvános piaci adat: SiliconFlow is láthatja


def test_az_elozmeny_hibaja_nem_allitja_meg_a_kuldest(monkeypatch, kuldott):
    import feldwebel.history as fh

    def hibas(*_, **__):
        raise RuntimeError("nincs adatbázis")
    monkeypatch.setattr(fh, "proaktiv_hozzaad", hibas)
    _run(server._piac_elteres_kuld("jelzés"))
    assert kuldott == ["jelzés"]


def test_az_utemezo_a_piac_elteres_kuldojet_hivja():
    forras = (GYOKER / "server.py").read_text(encoding="utf-8")
    assert "piac_elteres.cron_lepes(now_local, telegram=_piac_elteres_kuld)" in forras


# ── 3. Őrök ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("szoveg", ["mi a helyzet a forinttal?", "írj levelet Lacinak a csütörtöki megbeszélésről",
                                    "Kimi, mit gondolsz a forint mai gyengüléséről?", "mennyi az alapkamat?",
                                    "nézd meg a naptáramat holnapra", ""])
def test_a_tipikus_uzenetnel_nincs_szotar_sor(szoveg):
    assert fogalomtar.illok(szoveg) == [] and fogalomtar.pillanatkep_sor(szoveg) == ""


def test_a_tipikus_kor_pillanatkepe_nem_no(kor):
    futtat, _ = kor
    p, _ = futtat("mi a helyzet a forinttal?")
    assert not any("BRIDGE SAJÁT SZAVAI" in str(m.get("content")) for m in p["messages"])


@pytest.mark.parametrize("f", fogalomtar.FOGALMAK, ids=lambda f: f.nev)
def test_a_szotar_minden_sora_el(f):
    assert (GYOKER / f.modul).is_file(), f.modul
    assert f in fogalomtar.illok(f.nev, n=len(fogalomtar.FOGALMAK)), f.nev
    assert f.roviden.strip() and f.pontosan.strip()


@pytest.mark.parametrize("szoveg", ["FITNESZ?", "mi az a fitnesz", "a heti fitnesszel mi van?", "Δlog?",
                                    "mit jelent a CRPS", "árnyék-PnL??", "mi az az arnyek-jelzes", "HOPSZ?"])
def test_a_kommandant_irasmodjai_illenek(szoveg):
    assert fogalomtar.illok(szoveg), szoveg


def test_a_heti_jelentes_szakszavai_a_szotarban_vannak():
    nevek = {f.nev for f in fogalomtar.illok(_heti(), n=len(fogalomtar.FOGALMAK))}
    assert {"heti elszámolás (11-30-ig „heti fitnesz”)", "Δlog (log-pontszám)", "CRPS", "árnyék-PnL"} <= nevek, nevek


def test_a_pillanatkep_sor_legfeljebb_harom_szot_magyaraz():
    sor = fogalomtar.pillanatkep_sor(_heti())
    assert sor.count("\n- ") == fogalomtar.FOGALOM_MAX == 3


def test_a_heti_jelentes_maga_is_megmondja_mi_ez():
    s = _heti()
    assert pe.HETI_MI_EZ in s and s.index(pe.HETI_MI_EZ) < s.index("US:inflation")
