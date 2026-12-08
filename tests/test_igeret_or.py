"""ÍGÉRET-ŐR — a Feldwebel nem állíthat olyan lépést, amit a körben nem hajtott végre (2026-12-08 este).

A valós esetek (két kör egy felkészítő-kérésre): „A #F123-at lezárom a Coordinatornál: a teljes levél most látszik, a
felkészítő kész.” (eszköz: gmail_search) és „A wordcraft hibáját Faber elé teszem, hogy a dokumentum utána elkészüljön.”
(eszközök: web_search, echolot_query, studio). Egyik mögött sem volt eszközhívás.

Amit ezek a tesztek őriznek:
  1. a két valós mondat teljesítetlen állítás, ha a teljesítő eszköz nem futott; ha futott, nem az;
  2. a múlt idejű beszámoló, a kérdés, a feltételes ajánlat és az idézet nem állítás;
  3. a Feldwebel köre egyszer újrafut a jegyzettel; ha az újrafutás után is marad, a válasz végére kimondva kerül.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import nyom
from feldwebel import igeret_or as I
from tests.test_karcsu import kor  # noqa: F401

F123 = "A #F123-at lezárom a Coordinatornál: a teljes levél most látszik, a felkészítő kész."
FABER = "A wordcraft hibáját Faber elé teszem, hogy a dokumentum utána elkészüljön."


def _run(c):
    return asyncio.run(c)


@pytest.mark.parametrize("mondat, eszkozok, szabaly", [
    (F123, ["gmail_search"], "ugy_lezaras"),
    (FABER, ["web_search", "echolot_query", "studio"], "faber"),
    ("Beírom a naptárba holnap 9-re.", [], "naptar"),
    ("Elindítom az ügynököt a kamatfigyelésre.", ["web_search"], "ugynok"),
    ("Megírom a választ Theónak.", [], "level"),
])
def test_a_teljesitetlen_allitas(mondat, eszkozok, szabaly):
    assert [n for n, _ in I.hianyzo(mondat, eszkozok)] == [szabaly]


@pytest.mark.parametrize("mondat, eszkozok", [
    (F123, ["feladat"]),
    (FABER, ["faber"]),
    ("Beírom a naptárba holnap 9-re.", ["calendar_create"]),
])
def test_ha_az_eszkoz_futott_nem_hianyzik(mondat, eszkozok):
    assert I.hianyzo(mondat, eszkozok) == []


@pytest.mark.parametrize("mondat", [
    "Taxi nem kell, Theónak megírtam.",                              # múlt: egy korábbi kör beszámolója
    "Szóljak a Fabernek?",                                           # kérdés: nincs benne első személyű ige
    "A Faber 20:46-kor élesítette a javítást.",
    "Azt írtad: „a #F123-at lezárom”.",                              # idézet
    "Kalinyingrád: blokádról nincs szó.",
])
def test_nem_allitas(mondat):
    assert I.hianyzo(mondat, []) == []


def _kor(valaszok: list[str], szoveg: str = "mi a helyzet a Láncreakció-felkészítővel?"):
    from feldwebel import get_ctx, responder
    hivasok, kuldott = [], []

    async def kapu(payload, purpose="", **kw):
        hivasok.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return {"model": "claude-sonnet-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": valaszok.pop(0) if valaszok else "Rendben."}}]}, None, []

    async def push(t):
        kuldott.append(t)
    get_ctx().llm_chat = kapu
    get_ctx().telegram_push = push
    with nyom.kor("feldwebel/telegram", szoveg, tar=nyom.MemNyomtar()) as gy:
        valasz = _run(responder.respond(szoveg, "42"))
    return valasz, hivasok, kuldott, gy.nyom


def test_a_kor_egyszer_ujrafut_a_jegyzettel(kor):  # noqa: F811
    javitott = "A #F123 nyitva maradt: lezárni a Coordinator tudja, ezt most nem tettem meg."
    valasz, hivasok, _, n = _kor([F123, javitott])
    assert valasz == javitott and len(hivasok) == 2
    utolso = hivasok[1]["messages"][-1]
    assert utolso["role"] == "system" and utolso["content"].startswith("ÍGÉRET-ŐR") and "#F123" in utolso["content"]
    assert hivasok[1].get("tools"), "az újrafutás eszközökkel megy"
    assert n.jelek["igeret_or"]["szabalyok"] == ["ugy_lezaras"]


def test_ha_marad_a_valasz_vegen_kimondva(kor):  # noqa: F811
    valasz, hivasok, kuldott, _ = _kor([FABER, FABER])
    assert len(hivasok) == 2
    assert valasz.startswith(FABER) and "⚠️ Nem történt meg (eszköz nem futott)" in valasz
    assert "⚠️ Nem történt meg" in kuldott[-1]
