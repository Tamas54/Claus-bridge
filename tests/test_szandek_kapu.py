"""A SZÁNDÉK-MONDAT NEM KÉSZ EREDMÉNY (12-02, Venice-költség 2. kör, 3. pont).

A Bari-út két első körének (ai_task #622, #623) végeredménye bejelentés lett, nem válasz. AZ OK, a Railway-naplóból:
mindkét szintézis a körplafonig minden körben eszközt hívott (#622: 0–2. kör, a 4 körös plafon; #623: 0–4. kör, a
6 körös plafon), és az utolsó, eszköz nélküli kör nem kapott záró kérést — a modell a munkát folytatta volna
(„… indítom a radius-szálláskeresést”, „Még egy fontos dolgot leellenőrzök”), és ez ment ki szintézisként.

Amit ez a fájl őriz (hálózat nélkül):
  * a felismerő (`megallasi_kapu.csak_szandek`) a négy valódi esetet fogja (#596, #622, #623 al-agent és szintézis),
    és a valódi kimeneteken (196 ai_task-eredmény + 42 feladat-ügynök jelentés, 12-02) mást nem — az ütemezett
    ígéret („holnap 7-kor újra megnézem”), a hosszú eredmény és a lábjegyzet nem téveszti meg;
  * a megállási kapu (`itel`) be-módban minden bizonyíték-állapotnál visszatolja a szándékot, árnyékban csak naplóz;
  * a `_run_agent_with_tools` körplafonos utolsó köre záró kérést kap;
  * a szintézis záró köre után is szándék → a lánc következő modellje; az osztályozó a rövid szándékot kiszűri.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import bizonyiteknaplo as bn
import megallasi_kapu as mk

ADAT = Path(__file__).parent / "adat"

#: a négy valódi szándék (ai_task_results, a vége szó szerint)
VALODI = (
    "… a piaci konszenzus „AI-kockázat elmúlt” narratívája körül ellenőrzöm: itt a piaci konszenzus és a még nyitott "
    "vizsgálatok között lehet valódi döntési eltérés.\n\n---\n_[KÖLTSÉG: 4 modellhívás, 98 760 token ≈ $0.281]_",
    "A repjegyek megerősítve mindkét forrásból: márc. 5→9. = 17 754 Ft/fő. Most Barinak a belvárosi koordinátáit "
    "lekérve indítom a radius-szálláskeresést a 4 és a 7 éjszakás variánsra.\n\n---\n"
    "_[A FELADAT ÖSSZESEN: 13 modellhívás, 343 077 token ≈ $0.668 (becslés)]_",
    "Nincs arbitrazs lehetőség erre a szállásra. Még egy fontos dolgot leellenőrzök: a korábbi Trivago-árakat, hogy "
    "tudjam, mennyivel drágábbak a Bookingos.\n\n---\n_[A FELADAT ÖSSZESEN: 15 modellhívás ≈ $0.575 (becslés)]_",
)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for v in ("MEGALLASI_KAPU", "BIZONYITEKNAPLO"):
        monkeypatch.delenv(v, raising=False)
    bn.beallit(bn.MemNaplo())
    mk._PUFFEREK.clear()
    mk._PUFFER_NUDGE.clear()
    yield
    bn.beallit(None)


# ══ 1. A FELISMERŐ ══════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg", VALODI)
def test_a_valodi_szandekokat_felismeri(szoveg):
    assert mk.csak_szandek(szoveg)


def test_az_engedelykeres_is_szandek_623():
    assert mk.csak_szandek((ADAT / "utazas" / "kimi_engedelykeres_623.txt").read_text(encoding="utf-8"))


@pytest.mark.parametrize("szoveg", (
    "Nincs új MNB-közlemény a mai napon. Holnap 7-kor újra megnézem.",              # ütemezett ígéret: nem félbehagyott
    "Javaslat: márc. 5–9., 2 főre 239 398 Ft. A szállást Bookingon ellenőriztem.",   # múlt idő: elvégzett munka
    "## Javaslat\nMárc. 5–9., Ryanair 17 755 Ft/fő, JR Oriente 203 890 Ft. " * 60 + "Most megnézem a többit is.",
    "",
    None,
))
def test_ami_nem_szandek(szoveg):
    assert not mk.csak_szandek(szoveg)


def test_a_lagjegyzet_nem_takarja_el_a_szandekot():
    """A Bridge költség- és szolgáltató-jegyzete a szöveg végén van; a döntés az előttük álló mondaton múlik."""
    t = ("Még egy dolgot megnézek: a Wizz Air áprilisi árait.\n\n---\n_[SILICONFLOW-KIESÉS — a választ az Anthropic "
         "adja]_\n_[KÖLTSÉG: 3 modellhívás ≈ $0.04 (becslés)]_")
    assert mk.csak_szandek(t)


def test_a_server_ugyanazt_a_felismerot_hasznalja():
    import server
    assert server.csak_szandek is mk.csak_szandek


# ══ 2. A MEGÁLLÁSI KAPU ═════════════════════════════════════════════════════════════════════════════════════════

def test_be_modban_a_szandek_visszatol_akkor_is_ha_van_bizonyitek(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    monkeypatch.setattr(mk, "_allapot", lambda munka: {"status": "passed", "minosites": "igazolt"})
    it = mk.itel("ugynok:9:1", VALODI[1], kiserlet=0)
    assert it.tovabb and it.nudge == mk.U_SZANDEK and "Hajtsd végre MOST" in it.nudge
    assert "ne kérd meg a Kommandantot" in it.nudge
    assert not mk.itel("ugynok:9:1", VALODI[1], kiserlet=mk.MAX_NUDGE).tovabb      # legfeljebb kétszer
    # a valódi eredmény a régi úton megy (igazolt bizonyítékkal: átmegy)
    assert not mk.itel("ugynok:9:1", "Az alapkamat 6,50% (https://mnb.hu, 2026-11-25).", kiserlet=0).tovabb


def test_arnyekban_csak_naplo(monkeypatch):
    it = mk.itel("ugynok:9:2", VALODI[2], kiserlet=0)          # alap: árnyék
    assert not it.tovabb and it.arnyek and it.nudge == mk.U_SZANDEK


def test_a_hurok_a_szandekot_vegrehajtatja(monkeypatch):
    """A feladat-ügynök hurkán: a bejelentés után a visszatoló kör eszközzel dolgozik, és a kész eredmény megy ki."""
    import nachtschicht as N
    from tests.test_h2_kapu import TOOLS, Kapu, _valasz, _vegrehajto
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz("Most megnézem az MNB oldalát, és utána jelentek."),
                 _valasz(hivasok=[("web_fetch", {"url": "https://mnb.hu/alapkamat"})]),
                 _valasz("Kész: az alapkamat 6,50% — forrás: https://mnb.hu/alapkamat (2026-11-25).")])
    vh = _vegrehajto({"web_fetch": json.dumps({"szoveg": "Az MNB alapkamata 6,50%."})})
    szoveg, _ = asyncio.run(mk.hurok(N._hurok, [{"role": "system", "content": "f"}, {"role": "user", "content": "r"}],
                                     TOOLS, purpose="ugynok/1", szamla=N.Szamla(keret=5.0), chat=kapu, vegrehajto=vh,
                                     max_kor=4, munka="ugynok:9:3"))
    assert "6,50%" in szoveg and vh.hivott
    assert kapu.hivasok[1]["messages"][-1]["content"] == mk.U_SZANDEK


# ══ 3. A SZINTÉZIS ÉS A KÖRPLAFON (server.py) ═══════════════════════════════════════════════════════════════════

def test_a_korplafon_utolso_kore_zaro_kerest_kap(monkeypatch):
    import rizs_koltseg
    import server
    hivasok = []
    valaszok = [{"content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
        "name": "web_search", "arguments": json.dumps({"query": "Bari szállás"})}}]},
        {"content": "## Szintézis\nMárc. 5–9., 153 011 Ft."}]

    async def sf_chat(payload, *, purpose="", **kw):
        hivasok.append(json.loads(json.dumps(payload, default=str)))
        return {"choices": [{"message": valaszok.pop(0), "finish_reason": "stop"}], "model": "m"}, None, []

    async def web(q, engine="auto"):
        return "találat"
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    monkeypatch.setattr(server, "_web_search", web)
    ki = asyncio.run(server._run_agent_with_tools("kimi", [{"role": "user", "content": "FELADAT"}], max_rounds=2))
    assert ki.startswith("## Szintézis")
    assert "tools" in hivasok[0] and "tools" not in hivasok[1]
    assert hivasok[1]["messages"][-1] == {"role": "user", "content": rizs_koltseg.ZARO_KOR_KERES}
    assert hivasok[0]["messages"][-1]["content"] == "FELADAT"            # az első kör érintetlen


def test_egy_koros_hivas_nem_kap_zaro_kerest(monkeypatch):
    import server
    hivasok = []

    async def sf_chat(payload, *, purpose="", **kw):
        hivasok.append(payload)
        return {"choices": [{"message": {"content": "kész"}, "finish_reason": "stop"}], "model": "m"}, None, []
    monkeypatch.setattr(server, "sf_chat", sf_chat)
    asyncio.run(server._run_agent_with_tools("kimi", [{"role": "user", "content": "ZÁRÓ"}], max_rounds=1))
    assert hivasok[0]["messages"][-1]["content"] == "ZÁRÓ"


def test_ha_a_zaro_kor_is_szandek_a_lanc_tovabbmegy(monkeypatch):
    import server
    hivasok = []

    async def futtat(model_id, messages, max_rounds=4, max_tokens=8000):
        hivasok.append(max_rounds)
        return VALODI[1]
    monkeypatch.setattr(server, "_run_agent_with_tools", futtat)
    assert asyncio.run(server._szintezis_futtat("kimi", [{"role": "user", "content": "F"}])) == ""
    assert hivasok == [server.SZINTEZIS_KOROK, 1]


def test_az_osztalyozo_a_rovid_szandekot_kiszuri_a_hosszu_eredmenyt_nem():
    import server
    assert server._classify_agent_result(VALODI[2])[0] == "placeholder"
    assert server._classify_agent_result(
        (ADAT / "utazas" / "kimi_engedelykeres_623.txt").read_text(encoding="utf-8"))[0] == "placeholder"
    hosszu = "## Javaslat\nMárc. 5–9., Ryanair 17 754 Ft/fő, összesen 153 011 Ft 2 főre. " * 25 + \
             "Ha kéred, megnézem az áprilisi időpontokat is."
    assert server._classify_agent_result(hosszu)[0] == "ok"
