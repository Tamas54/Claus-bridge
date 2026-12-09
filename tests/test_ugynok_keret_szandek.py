"""AZ ÜGYNÖK KERETE A BRIDGE-É, NEM A FABERÉ (2026-12-09, Faber #36).

Az eset: a Kommandant a kabinba írta: „emeld a levélfigyelő keretét 20-ra” — szó szerint azt, amit a keret-jelzés
ajánl („Szóban is megy: …”, `feladat_ugynok._keret_szoveg`). A Faber-szándékfelismerő modellje kívánságnak sorolta,
a kérés a műhelybe ment (#36), a keret maradt, a levélfigyelő állt.

Amit ezek a tesztek őriznek:
  1. a keret-jelzés ajánlotta mondat a Bridge rendes beszélgetése (None), a modell meg sem kérdezett — akkor is, ha a
     modell kívánságot mondana;
  2. a keret állításának más szórendjei, összegei is a Bridge-éi;
  3. ami kódot kér („javítsd, hogy a keret…”), a Fabert szólítja („Faber, …”), kérelemszámot mond („#36”), vagy a
     keret szó nem az ügynöké („keretrendszer”), az változatlanul a modell / a Faber útján megy;
  4. a modell promptja is kimondja, hogy az ügynök beállítása `egyeb`.
"""
import asyncio
import re

import pytest

import faber_relay as f
import feladat_ugynok


def _run(coro):
    return asyncio.run(coro)


def _llm(szandek="kivansag"):
    hivasok = []

    async def llm(system, szoveg, sema, **kw):
        hivasok.append(szoveg)
        return sema(szandek=szandek, repo="bridge", kerelem=None), None
    llm.hivasok = hivasok
    return llm


def _ajanlott_mondat(nev: str, osszeg: float) -> str:
    """A keret-jelzés szóbeli ajánlata, a forrásból (nem beégetve)."""
    szoveg = feladat_ugynok._keret_szoveg(nev, 1.4, osszeg, 29)
    m = re.search(r"Szóban is megy: „([^”]+)”", szoveg)
    assert m, szoveg
    return m.group(1)


def test_a_keret_jelzes_ajanlotta_mondat_a_bridge_e():
    mondat = _ajanlott_mondat("Fontos levelek figyelője", 20)
    llm = _llm("kivansag")
    assert _run(f.szandek(mondat, llm=llm)) is None
    assert llm.hivasok == []                                   # modell nélkül, kódból dönt


def test_a_mai_eset_szo_szerint():
    # a kabinba beírt szöveg, a záró idézőjellel együtt (a Telegram-üzenetből másolva)
    llm = _llm("kivansag")
    assert _run(f.szandek("emeld a levélfigyelő keretét 20-ra”", llm=llm)) is None
    assert llm.hivasok == []


@pytest.mark.parametrize("szoveg", [
    "emeld a levélfigyelő keretét 20-ra",
    "Emeld a levélfigyelő havi keretét 20 dollárra",
    "a kamatfigyelő keretét emeld 15-re",
    "növeld a levélfigyelő keretét $25-re",
    "csökkentsd a kamatfigyelő keretét 5-re",
    "állítsd a levélfigyelő havi keretét 30-ra",
    "a 30-as keretet emeld 40-re",
])
def test_a_keret_allitasa_a_bridge_e(szoveg):
    assert f.ugynok_keret(szoveg), szoveg
    assert _run(f.szandek(szoveg, llm=_llm("kivansag"))) is None


@pytest.mark.parametrize("szoveg", [
    "Faber, emeld a levélfigyelő keretét 20-ra",                     # a Fabert szólította
    "javítsd ki, hogy a keret emelése 20 után újraindítsa az ügynököt",  # kódot kér
    "tanuld meg, hogy a keretet 20-ra emelje magától",
    "#36: emeld a keretet 20-ra",                                    # kérelemszám
    "emeld a Django keretrendszert 5-re",                            # nem az ügynök kerete
    "emeld a levélfigyelő keretét",                                  # összeg nélkül: a modell dönt
    "mennyi a levélfigyelő kerete?",                                 # kérdés, nincs változtató ige
])
def test_ami_nem_keret_allitas_azt_a_modell_dont(szoveg):
    assert not f.ugynok_keret(szoveg), szoveg
    llm = _llm("kivansag")
    d = _run(f.szandek(szoveg, llm=llm))
    assert llm.hivasok == [szoveg]                             # a modell döntött, a szűrő nem nyelte el
    assert d is not None and d["szandek"] == "kivansag"


def test_a_kabin_faber_ablaka_valtozatlan():
    # a Faber-ablak „Faber, ” előtaggal kérdez (ui_kabin._faber_kor): ott minden a Faberé marad
    assert not f.ugynok_keret("Faber, emeld a levélfigyelő keretét 20-ra")


def test_a_prompt_is_kimondja():
    assert "keretét" in f.SZANDEK_PROMPT and "egyeb" in f.SZANDEK_PROMPT
    assert len(f.SZANDEK_PROMPT) < 1500                        # olcsó, rövid (test_faber_szandek)


def test_hibas_bemenet_nem_dob():
    for t in ("", None, "   ", "20"):
        assert f.ugynok_keret(t) is False
