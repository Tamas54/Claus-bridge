"""TERMÉK-ŐR — a kért Studio-dokumentum / felkészítő anyag nélkül a Feldwebel köre nem zárul (2026-12-08 este).

A valós eset: a Kommandant „Az anyagokra és a témákra kérek egy felkészítő anyagot a stúdióba.” kérésére a Feldwebel
egyetlen keresés után, utánanézés és Studio-dokumentum nélkül 7–8 ezer karakteres szöveget írt a csevegésbe, és a
Telegramon a válasz 3800 karakternél némán levágódott.

Amit ezek a tesztek őriznek:
  1. a kérés felismerése (kérő ige + dokumentum / felkészítő) — a „mi van a Studióban?” nem kérés;
  2. a kész Studio-fájl (`edit_url` / `file_id`) és az utánanézés felismerése az eszközök eredményéből;
  3. a Feldwebel köre: termék nélkül EGYSZER újrafut a javító jegyzettel (eszközökkel); rendes kérdésnél nincs
     újrafutás; másodszor sem tol vissza;
  4. a hosszú válasz a Telegramra vágás nélkül megy (a küldő darabol), csak egy elszabadult válasz plafonja kimondva.
A modell hamis (előre megírt válaszok); hálózat nincs.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import nyom
from feldwebel import termek_or as T
from tests.test_karcsu import kor  # noqa: F401

VALOS = "Az anyagokra és a témákra kérek egy felkészítő anyagot a stúdióba."


def _run(c):
    return asyncio.run(c)


# ── 1. a kérés felismerése ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("szoveg, elvart", [
    (VALOS, {"dokumentum", "felkeszito"}),
    ("Kérek egy háttéranyagot a holnapi tárgyalásra.", {"dokumentum", "felkeszito"}),
    ("Készíts egy Word-dokumentumot a jegyzetekből.", {"dokumentum"}),
    ("csinálj belőle diasort", {"dokumentum"}),
    ("mi van a Studióban?", set()),
    ("mi a helyzet a forinttal?", set()),
    ("küldd el a pdf-et Lacinak", set()),
])
def test_a_keres_felismerese(szoveg, elvart):
    assert set(T.keres(szoveg)) == elvart


def test_a_termek_es_az_utananezes_felismerese():
    assert T.termek("studio", json.dumps({"file_id": "f1", "edit_url": "https://studio/x"}))
    assert not T.termek("studio", json.dumps({"error": "nincs ilyen fájl", "file_id": ""}))
    assert not T.termek("studio", json.dumps({"files": []}))
    assert not T.termek("gmail_search", json.dumps({"edit_url": "x"}))
    assert T.termek("studio_dokumentum", '{"edit_url": "https://studio/y"}')
    assert T.utananezes("echolot_query") and T.utananezes("web_search") and not T.utananezes("gmail_search")


@pytest.mark.parametrize("kert, termek, kutatott, elvart", [
    ({"dokumentum", "felkeszito"}, False, False, ["utananezes", "dokumentum"]),
    ({"dokumentum", "felkeszito"}, False, True, ["dokumentum"]),
    ({"dokumentum", "felkeszito"}, True, True, []),
    ({"dokumentum"}, False, False, ["dokumentum"]),
    ({"dokumentum"}, True, False, []),
    (set(), False, False, []),
])
def test_a_hiany(kert, termek, kutatott, elvart):
    assert T.hiany(frozenset(kert), termek, kutatott) == elvart


# ── 2. a Feldwebel köre ─────────────────────────────────────────────────────────────────────────────────────────

def _kor(valaszok: list[str], szoveg: str):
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


def test_termek_nelkul_a_kor_egyszer_ujrafut_a_javito_jegyzettel(kor):  # noqa: F811
    elso, masodik = "Felkészítő: 1. Kalinyingrád …", "Kész: a felkészítő a Studióban, https://studio/x"
    valasz, hivasok, _, n = _kor([elso, masodik], VALOS)
    assert valasz == masodik and len(hivasok) == 2
    utolso = hivasok[1]["messages"]
    assert utolso[-2] == {"role": "assistant", "content": elso}
    assert utolso[-1]["role"] == "system" and utolso[-1]["content"].startswith("TERMÉK-ŐR")
    assert "utánanézés" in utolso[-1]["content"] and "DOKUMENTUM a Studióban" in utolso[-1]["content"]
    assert hivasok[1].get("tools"), "az újrafutás eszközökkel megy"
    assert n.jelek["termek_or"]["hianyzik"] == ["utananezes", "dokumentum"]


def test_masodszor_nem_tol_vissza(kor):  # noqa: F811
    valasz, hivasok, _, _ = _kor(["első szöveg", "második szöveg", "harmadik"], VALOS)
    assert len(hivasok) == 2 and valasz == "második szöveg"


def test_rendes_kerdesnel_nincs_ujrafutas(kor):  # noqa: F811
    valasz, hivasok, _, n = _kor(["A forint 395 körül áll."], "mi a helyzet a forinttal?")
    assert len(hivasok) == 1 and "termek_or" not in n.jelek


# ── 3. a Telegram: vágás nélkül ───────────────────────────────────────────────────────────────────────────────

def test_a_hosszu_valasz_vagas_nelkul_megy_a_telegramra(kor):  # noqa: F811
    from feldwebel import responder
    hosszu = "\n\n".join(f"{i}. bekezdés " + "x" * 400 for i in range(20))       # ~8 400 jel
    assert 3800 < len(hosszu) < responder.TG_VALASZ_MAX
    _, _, kuldott, _ = _kor([hosszu], "mi a helyzet a forinttal?")
    assert kuldott and "19. bekezdés" in kuldott[-1] and "[… a teljes válasz a kabinban]" not in kuldott[-1]


def test_elszabadult_valasz_plafonja_kimondva(kor):  # noqa: F811
    from feldwebel import responder
    _, _, kuldott, _ = _kor(["y" * (responder.TG_VALASZ_MAX + 500)], "mi a helyzet a forinttal?")
    assert kuldott[-1].rstrip().endswith("[… a teljes válasz a kabinban]")


# ── 4. a Feldwebel Studio-dokumentuma: egy hívás, AI-lépés nélkül (12-08 este: a nyers wordcraft háromszor bukott) ──

def test_a_dokumentum_kategoria_hozza_a_studio_dokumentumot():
    from feldwebel import eszkoz_ut, responder
    assert any(t["function"]["name"] == "studio_dokumentum" for t in responder.TOOLS)
    assert "dokumentum" in eszkoz_ut.szandek(VALOS)                       # a valós kérés előtölti a kategóriát
    assert eszkoz_ut.KATEGORIAK["dokumentum"]["eszkozok"][0] == "studio_dokumentum"


def test_a_studio_dokumentum_a_nachtschicht_determinisztikus_utjan_megy(kor, monkeypatch):  # noqa: F811
    import nachtschicht
    from feldwebel import get_ctx, responder
    kapott = {}

    async def hamis(forras, cim, markdown, modell=""):
        kapott.update(cim=cim, markdown=markdown, forras=type(forras).__name__)
        return {"file_id": "f9", "name": f"{cim}.docx", "edit_url": "https://studio/edit/f9"}
    monkeypatch.setattr(nachtschicht, "studio_dokumentum", hamis)
    ki = _run(responder._execute_tool("studio_dokumentum", {"cim": "Felkészítő", "markdown": "# Felkészítő\n\n- egy"},
                                      get_ctx(), kor={"chat_id": "42", "text": VALOS}))
    assert kapott == {"cim": "Felkészítő", "markdown": "# Felkészítő\n\n- egy", "forras": "BridgeForras"}
    assert json.loads(ki)["edit_url"] == "https://studio/edit/f9"
    assert T.termek("studio_dokumentum", ki)


# ── 5. a sor eleji évszám nem lesz számozott lista (12-08 este: a felkészítő dátumsora így csúszott el) ─────────

@pytest.mark.parametrize("be, ki", [
    ("2026. december 9. (szerda), 13–14", "2026\\. december 9. (szerda), 13–14"),
    ("1. Kalinyingrád\n2. NATO\n10. pont", "1. Kalinyingrád\n2. NATO\n10. pont"),      # a valódi lista marad
    ("A 2026. év vége", "A 2026. év vége"),                                             # nem sor eleji
    ("# Cím\n\n1999. május 1.", "# Cím\n\n1999\\. május 1."),
])
def test_evszam_vedve(be, ki):
    import nachtschicht
    assert nachtschicht.evszam_vedve(be) == ki


def test_a_studio_dokumentum_a_vedett_szoveget_tolti_fel():
    import nachtschicht

    class Forras:
        feltoltott = b""

        async def studio(self, eszkoz, parameterek, modell):
            if parameterek.get("action") == "upload_link":
                return json.dumps({"url": "https://studio/upload/x"})
            return json.dumps({"file_id": "f1", "edit_url": "https://studio/edit/f1"})

        async def feltolt(self, url, tartalom):
            Forras.feltoltott = tartalom
            return {"file_id": "md1"}
    r = _run(nachtschicht.studio_dokumentum(Forras(), "Felkészítő", "# Felkészítő\n\n2026. december 9."))
    assert r["edit_url"] == "https://studio/edit/f1"
    assert Forras.feltoltott.decode() == "# Felkészítő\n\n2026\\. december 9."
