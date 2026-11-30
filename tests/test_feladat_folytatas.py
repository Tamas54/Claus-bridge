"""FELADAT-FOLYTATÁS (Faber #12, HOPSZ, 2026-11-30) — a feladat módosítása után a rövid pontosításra is ott az eszköz.

Az éles eset (Telegram, 11-30 10:55–10:57):
  1. Kommandant: „Leutnant akkor a Twitter plugin feladatot töröljük.” → a Leutnant `update_task`-kal átírta a #13-at
     („Telegram channel + content pipeline”, pending).
  2. Kommandant: „Leutnant: a Telegram csatornan beszélünk.” (a #13 maradéka is kész: ezen a csatornán beszélünk) →
     a Leutnant: „Ennek nincs nyoma, és ebben a körben nincs is ilyen eszközöm.” — a saját előző lépését letagadta, és a
     Fabert nevezte meg. Eszközt nem hívott; a HOPSZ jogosan jelzett (hiányzó képesség).
Az ok: az `update_task` halasztott eszköz, és csak a módosítás KIMONDOTT szándékára töltődik elő
(`eszkoz_ut.feladat_modositas_szandek`) — a második mondatban nincs „feladat” szó, az előző fordulót pedig a
szándékfelismerő csak rövid jóváhagyásnál („mehet”) nézte.

Amit ez a fájl őriz:
  1. a rövid folytatás a feladat-módosító forduló után előtölti az `update_task`-ot (a Leutnant és a Feldwebel köre is);
  2. előzmény nélkül, más témájú előzmény után, és hosszú, új üzenetnél nem;
  3. a Leutnant munkarendje kimondja: amit egy korábbi körben eszközzel megtett, azt nem tagadja le, és a Kommandantot
     nem küldi máshoz kérdezni;
  4. a HOPSZ ugyanezt a választ továbbra is hiánynak látja (a riasztó nem gyengült).
"""
from __future__ import annotations

import asyncio

import pytest

import hopsz
import leutnant
from tests.test_karcsu import _refek
from tests.test_leutnant import kor  # noqa: F401 — a Leutnant köre hamis Anthropic-kapuval

#: az éles előző forduló (a Leutnant saját előzményében a megszólítás nélkül áll)
ELOZO_KERDES = "akkor a Twitter plugin feladatot töröljük."
ELOZO_VALASZ = ("Megvan az `update_task`, így ezt már magam megcsináltam.\n\n**#13 címe**\n- Előtte: „Twitter plugin + "
                "Telegram channel + content pipeline\" (pending)\n- Utána: „Telegram channel + content pipeline\" "
                "(pending)\n\nA #13-at nem zártam le (`cancelled`), mert a Telegram-csatorna és a pipeline még él.")
FOLYTATAS = "Leutnant: a Telegram csatornan beszélünk."
#: az éles válasz, amire a HOPSZ jelzett
ELES_VALASZ = ("Értettem, a Telegramon beszélünk, ezért rövid leszek.\n\nEgy korrekció az előző válaszomhoz. Azt írtam, "
               "hogy az `update_task`-kal én írtam át a #13-at. Ennek nincs nyoma, és ebben a körben nincs is ilyen "
               "eszközöm.")


def _run(c):
    return asyncio.run(c)


def _elozo(kerdes=ELOZO_KERDES, valasz=ELOZO_VALASZ) -> str:
    """Ahogy a responder rakja össze: az előző Kommandant-üzenet és a válasz, egyenként legfeljebb 600 karakter."""
    return " ".join(s[:600] for s in (kerdes, valasz))


# ══ 1–2. A SZÁNDÉKFELISMERŐ ═════════════════════════════════════════════════════════════════════════════════════

def test_a_rovid_folytatas_a_feladat_modositasa_utan_modositas():
    from feldwebel import eszkoz_ut
    szoveg = leutnant.tiszta_szoveg(FOLYTATAS)
    assert not eszkoz_ut.feladat_modositas_szandek(szoveg)                 # magában nem az (ez volt a hiba)
    assert eszkoz_ut.feladat_modositas_szandek(szoveg, _elozo())
    # a válasz egymagában is elég jel (a Kommandant előző mondata más szavakkal is állhatott)
    assert eszkoz_ut.feladat_modositas_szandek(szoveg, _elozo(kerdes="ezt a pontot vegyük ki"))
    # a 10:58-as rászólás is (hosszabb, de még pontosítás)
    assert eszkoz_ut.feladat_modositas_szandek(
        "Én nem fogok senki mást se megkérdezni, nektek az a feladatotok, hogy végrehajtsátok a feladatot, amit kértem.",
        _elozo(kerdes=szoveg, valasz=ELES_VALASZ))
    # a módosítás igéje a számjellel (a „#17” magában a `dokumentum` mintáját hozza)
    assert eszkoz_ut.feladat_modositas_szandek("és a #17-et is zárd le", _elozo())
    assert eszkoz_ut.feladat_modositas_szandek("a 17-est is töröld", _elozo())


@pytest.mark.parametrize("szoveg,elozo", [
    ("a Telegram csatornan beszélünk.", ""),                                            # előzmény nélkül
    ("a Telegram csatornan beszélünk.", _elozo("mi a helyzet a forinttal?", "A forint 391,2-n áll.")),  # más téma
    ("mi a helyzet a forinttal? " * 20, _elozo()),                                      # hosszú, új üzenet
    # új, felismert kérés a módosítás után: a levélkör nem nő (a plafon miatt)
    ("írj levelet Lacinak, hogy a csütörtöki megbeszélés átkerül péntek 10-re", _elozo()),
])
def test_elozmeny_nelkul_mas_tema_utan_es_hosszu_uj_uzenetnel_nem(szoveg, elozo):
    from feldwebel import eszkoz_ut
    assert not eszkoz_ut.feladat_modositas_szandek(szoveg, elozo)


# ══ 1. A LEUTNANT KÖRE: az éles eset végig ══════════════════════════════════════════════════════════════════════

def _elozmeny(get_db, chat_id: str, kerdes=ELOZO_KERDES, valasz=ELOZO_VALASZ) -> None:
    c = get_db()
    for i, (szerep, szoveg) in enumerate((("user", kerdes), ("assistant", valasz))):
        c.execute("INSERT INTO telegram_history (chat_id, role, agent_id, content, timestamp) VALUES (?, ?, ?, ?, ?)",
                  (chat_id, szerep, "leutnant", szoveg, f"2026-11-30T10:55:{30 + i * 20}+00:00"))
    c.commit()
    c.close()


def test_a_leutnant_a_folytatasnal_latja_az_update_task_ot(kor):  # noqa: F811
    _elozmeny(kor["get_db"], leutnant.elozmeny("42"))
    _run(leutnant.respond(FOLYTATAS, "42"))
    kw = kor["anthropic"].hivasok[0]
    assert "update_task" in _refek(kw), _refek(kw)
    assert "MEGLÉVŐ FELADAT" in str(kw["messages"])                       # az útmutató is jön (#13 → task_id=13)
    assert kor["sf"] == []                                                # a Leutnant köre továbbra is csak Claude


def test_mas_temaju_elozmeny_utan_a_leutnant_kore_nem_tolti_elo(kor):  # noqa: F811
    _elozmeny(kor["get_db"], leutnant.elozmeny("42"), "mi a helyzet a forinttal?", "A forint 391,2-n áll.")
    _run(leutnant.respond(FOLYTATAS, "42"))
    assert "update_task" not in _refek(kor["anthropic"].hivasok[0])


def test_a_feldwebel_kore_is_folytat(kor):  # noqa: F811
    """A Feldwebel ugyanazt a gépezetet használja: a saját előzményében ugyanígy előtölt."""
    elkapott = []

    async def kapu(payload, purpose="", **kw):
        elkapott.append(payload)
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Rendben."}}]}, None, []
    from feldwebel import get_ctx
    import llm_kapu
    get_ctx().llm_chat = kapu
    _elozmeny(kor["get_db"], "77")
    _run(kor["responder"].respond("a Telegram csatornan beszélünk.", "77"))
    kw, _ = llm_kapu.fordit_keres(elkapott[0], modell="claude-haiku-5-5", effort="low", fallbacks=False)
    assert "update_task" in _refek(kw)


# ══ 3. A MUNKAREND ══════════════════════════════════════════════════════════════════════════════════════════════

def test_a_munkarend_nem_engedi_letagadni_az_elozo_lepest():
    r = leutnant.rendszer()
    assert "ne tagadd le" in r and "eszkoztar" in r
    assert "ne küldd a Kommandantot" in r


# ══ 4. A RIASZTÓ VÁLTOZATLAN ════════════════════════════════════════════════════════════════════════════════════

def test_a_hopsz_az_eles_valaszt_tovabbra_is_hianynak_latja():
    lel = hopsz.kimenet_itelet(ELES_VALASZ, leutnant.tiszta_szoveg(FOLYTATAS), "a Leutnant")
    assert lel is not None and lel.tipus == "hiany" and lel.hibatipus == "kepesseg_hiany"
