"""A KÉPESSÉGLAP (kepessegek.py, 2026-12-02) — a SIABOT önismerete a futó kódból, hálózat nélkül.

A Kommandant (12-02 23:35): „nem is tudja pontosan milyen eszközei vannak — és azt se tudja, hogy az összevont Claus
Bridge rendszer mire képes.” A Leutnant a régi memóriából mutatta be a rendszert (OpenMausBot-fork, 89 eszköz).

  1. A lap az eszközlistából és a kapcsolókból áll össze: egy új eszköz magától megjelenik, a kapcsoló élőben látszik,
     és a `KAPCSOLOK.md` minden táblás kapcsolója a lapon van.
  2. A „mutasd be a SIABOT-ot” szándék előtölti az `onismeret` kategóriát; a hétköznapi kérdés nem.
  3. A MAG és a rendszerszöveg változatlan; az előtöltött kör a plafon alatt.
  4. Élesítés-napló, lapozás, személyes adat (nem-Claude modell nevek nélkül), a hívás sosem dob.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

import kepessegek as K
import pgtar
from feldwebel import eszkoz_ut
from test_karcsu import ELOTOLTOTT_PLAFON, STABIL_PLAFON, TIPIKUS, _refek, becsles, kor  # noqa: F401 — a `kor` fixture


def _run(c):
    return asyncio.run(c)


def _feldwebel_nevek() -> list[str]:
    from feldwebel import responder
    return [t["function"]["name"] for t in responder.TOOLS]


def _lap(nevek, **kw):
    alap = dict(eszkoz_nevek=nevek, mcp=None, get_db=None, szemelyes=True, kv=pgtar.MemKv(), env={}, git=False)
    return K.szakaszok(**{**alap, **kw})


# ── 1. a lap a forrásból áll össze ─────────────────────────────────────────

def test_uj_eszkoz_magatol_megjelenik_kategoria_nelkul_vagy_a_kategoriajaban(monkeypatch):
    nevek = _feldwebel_nevek() + ["uj_proba_eszkoz"]
    lap = _lap(nevek)
    sor = [s for s in lap["eszkozok"] if s.startswith("KATEGÓRIA NÉLKÜL")]
    assert sor and "uj_proba_eszkoz" in sor[0]
    vart = len(set(nevek) - set(K.KEZELOK))
    assert lap["eszkozok"][0].startswith(f"{vart} eszköz.")
    assert f"Eszközök: {vart} eszköz:" in "\n".join(lap["osszefoglalo"])
    # besorolva: a kategóriája sorában jelenik meg, és a „kategória nélkül” sor eltűnik
    makro = dict(eszkoz_ut.KATEGORIAK["makro"])
    makro["eszkozok"] = tuple(makro["eszkozok"]) + ("uj_proba_eszkoz",)
    monkeypatch.setitem(eszkoz_ut.KATEGORIAK, "makro", makro)
    lap = _lap(nevek)
    assert not [s for s in lap["eszkozok"] if s.startswith("KATEGÓRIA NÉLKÜL")]
    assert "uj_proba_eszkoz" in [s for s in lap["eszkozok"] if s.startswith("- makro —")][0]


def test_a_mag_es_a_kategoriak_a_valodi_listabol_az_osztaly_a_bizalmi_kapubol():
    lap = _lap(_feldwebel_nevek())
    mag = [s for s in lap["eszkozok"] if s.startswith("MAG")][0]
    assert all(n in mag for n in eszkoz_ut.MAG)
    lev = [s for s in lap["eszkozok"] if s.startswith("- levelezes —")][0]
    assert "send_email[küldés]" in lev and "read_gmail_attachment," in lev      # olvasás: jelölés nélkül
    mem = [s for s in lap["eszkozok"] if s.startswith("- memoria —")][0]
    assert "kepessegek" in mem
    assert "send_email" in "\n".join(lap["jovahagyas"]) or "küldés" in "\n".join(lap["jovahagyas"])


def test_a_kapcsolo_elobol_olvasva(monkeypatch):
    def sor(lap, env):
        return [s for s in lap["kapcsolok"] if s.startswith(f"- {env} —")][0]
    monkeypatch.delenv("TANULOKOR", raising=False)
    assert sor(_lap([]), "TANULOKOR").endswith(": ÁRNYÉK")
    monkeypatch.setenv("TANULOKOR", "be")
    lap = _lap([])
    assert sor(lap, "TANULOKOR").endswith(": BE")
    monkeypatch.setenv("TANULOKOR", "ki")
    assert sor(_lap([]), "TANULOKOR").endswith(": KI")
    monkeypatch.setenv("LLM_SZOLGALTATO", "venice")
    lap = _lap([])
    assert sor(lap, "LLM_SZOLGALTATO").endswith(": venice")
    assert "Venice" in "\n".join(lap["ugynokok"])
    monkeypatch.setenv("BIZALOM_MOD", "el")
    lap = _lap([])
    assert sor(lap, "BIZALOM_MOD").endswith(": BE")
    assert lap["jovahagyas"][0].startswith("Kérdés nélkül fut: olvasás, tervezet. Minden más")


def test_a_kapcsolok_md_minden_tablas_kapcsoloja_a_lapon_van_es_kiolvashato():
    md = (Path(K.__file__).parent / "atvett" / "hermes_agent" / "KAPCSOLOK.md").read_text(encoding="utf-8")
    tablas = set()
    for sor in md.splitlines():
        oszlop = [c.strip() for c in sor.split("|")]
        if len(oszlop) > 3 and "**" in oszlop[2]:
            m = re.match(r"`([A-Z_]+)`", oszlop[1])
            if m:
                tablas.add(m.group(1))
    #: a skill-írás kapuja a Hermesből megvan, de nincs bekötve (KAPCSOLOK.md: „nincs bekötve”) — nem él, nem mutatjuk
    nem_el = {"SKILL_IRAS_JOVAHAGYAS"}
    nalunk = {e for e, _, _ in K.KAPCSOLOK}
    assert len(tablas) >= 20 and tablas - nem_el <= nalunk, sorted(tablas - nem_el - nalunk)
    assert {"TANULOKOR", "BIZALOM_MOD", "LLM_SZOLGALTATO", "SIGNAL_KULD"} <= nalunk
    for env, _, fv in K.KAPCSOLOK:
        fv()                                                     # mind a saját modulján át olvasható


def test_a_csatornak_es_a_signal_gep_eletjele_eloben(monkeypatch):
    import csatorna_signal_gep as G
    monkeypatch.setitem(G.ELETJEL, "utolso", None)
    lap = _lap([])
    assert "a gép: nem figyel" in "\n".join(lap["csatornak"])
    import time
    monkeypatch.setitem(G.ELETJEL, "utolso", time.time())
    lap = _lap([])
    assert "a gép: figyel" in "\n".join(lap["csatornak"])
    assert any(s.startswith("- Telegram") for s in lap["csatornak"])
    assert any(s.startswith("- Signal-üzenet másnak") for s in lap["csatornak"])


def test_a_skillek_szama_a_konyvtarbol():
    import skill_kezelo
    b = skill_kezelo.konyvtar().bejegyzesek(vegrehajto=None)
    alvo = sum(1 for x in b.values() if x.vegrehajto != "faber" and x.kimaradt.startswith("alvó"))
    lap = _lap([])
    assert f"{alvo} alvó" in lap["skillek"][0]


def test_mcp_forrasbol_es_a_csoportok():
    nevek = K.mcp_forrasbol()
    assert {"search_memory", "write_memory", "list_tasks"} <= set(nevek) and len(nevek) > 60
    csop, maradek = K.mcp_csoportok(nevek)
    assert ("statdata", sum(1 for n in nevek if n.startswith("statdata_"))) in csop
    assert all(p not in K._IGE_ELOTAG for p, _ in csop) and maradek > 0
    sorok = K.mcp_sorok(nevek, "a forrásból")
    assert sorok[0].startswith(f"{len(nevek)} eszköz") and "statdata_*" in sorok[0]


def test_a_futo_szerver_listaja_elsobbseget_kap(monkeypatch):
    import sys
    import types

    class Eszk:
        def __init__(self, n):
            self.name = n

    class Mcp:
        async def list_tools(self):
            return [Eszk("b_eszkoz"), Eszk("a_eszkoz")]
    monkeypatch.setitem(sys.modules, "server", types.SimpleNamespace(mcp=Mcp()))
    nevek, forras = _run(K.mcp_nevek())
    assert nevek == ["a_eszkoz", "b_eszkoz"] and forras == "a futó szerverből"


# ── 2. a szándék ───────────────────────────────────────────────────────────

IGEN = ["mutasd be a SIABOT-ot", "Mutasd be magad!", "mutasd be a rendszert", "mit tudsz?", "Mik a képességeid?",
        "Milyen eszközeid vannak?", "bemutatkozás", "mutatkozz be röviden", "ki vagy te?", "mire vagy képes?",
        "Mit tud a SIABOT?", "mutasd be a Claus Bridge-et", "Leutnant, mutasd be magad a csoportnak",
        "mutasd be a siabotot ekezet nelkul"]
NEM = ["mi a helyzet a forinttal?", "mit tudsz a forintról?", "mutasd be a Beowulf-filmet", "írj levelet Lacinak",
       "a gép ki vagy be van kapcsolva?", "mutasd be Lacinak a tervet", "mutasd a memóriádat", "ki vagyok én?",
       "Kimi, mit gondolsz?"]


@pytest.mark.parametrize("mondat", IGEN)
def test_a_bemutatkozas_szandeke_elotolti_az_onismeretet(mondat):
    assert K.szandek(mondat), mondat
    assert "onismeret" in eszkoz_ut.szandek(mondat), mondat


@pytest.mark.parametrize("mondat", NEM)
def test_a_hetkoznapi_kerdes_nem_onismeret(mondat):
    assert not K.szandek(mondat), mondat
    assert "onismeret" not in eszkoz_ut.szandek(mondat), mondat


def test_az_elotoltes_csak_a_kepessegek_eszkozt_es_az_utmutatot_hozza():
    uzenetek, kat = eszkoz_ut.elotoltes(["onismeret"], set(_feldwebel_nevek()))
    assert kat == {"onismeret"} and uzenetek[1]["tool_reference"] == ["kepessegek"]
    assert "ÖNISMERET" in uzenetek[1]["content"] and "MEGHALADOTT" in uzenetek[1]["content"]
    # a `memoria` előtöltése (pl. „emlékszel…”) nem hozza a képességlapot; a modell saját betöltése igen
    _, nevek, _ = eszkoz_ut.betolt(["memoria"], set(_feldwebel_nevek()), elotolt=True)
    assert "kepessegek" not in nevek
    _, nevek, _ = eszkoz_ut.betolt(["memoria"], set(_feldwebel_nevek()))
    assert "kepessegek" in nevek


# ── 3. a lábnyom: a MAG és a rendszerszöveg nem nő ──────────────────────────

def test_a_mag_valtozatlan_es_a_rendszerszoveg_nem_emliti():
    from feldwebel import responder
    assert eszkoz_ut.MAG == ("gmail_search", "gmail_poll", "calendar_poll", "list_tasks", "web_search", "web_fetch",
                             "echolot_query", "mnb_rates", "market_quote", "search_memory")
    assert K.ESZKOZ not in eszkoz_ut.MAG and K.ESZKOZ not in responder.SYSTEM_PROMPT_TEMPLATE
    assert "onismeret" not in eszkoz_ut.betolto_def()["function"]["description"]       # rejtett: a menüben nincs


def test_a_bemutatkozo_kor_eloltoltve_a_plafon_alatt_a_tipikus_kor_valtozatlan(kor):
    futtat, _ = kor
    _, kw0 = futtat(TIPIKUS["forint"])
    assert "kepessegek" not in _refek(kw0)
    p, kw = futtat("Leutnant helyett is: mutasd be a SIABOT-ot")
    assert "kepessegek" in _refek(kw)
    b, b0 = becsles(kw), becsles(kw0)
    assert b["stabil"] == b0["stabil"] <= STABIL_PLAFON                 # a stabil előtag bájtra ugyanaz
    assert b["teljes"] <= ELOTOLTOTT_PLAFON, b
    assert K.ESZKOZ in {t["function"]["name"] for t in p["tools"]}       # halasztva, a listában


def test_a_kor_a_lapot_kapja_vissza(kor, monkeypatch):
    futtat, responder = kor
    import feldwebel as fw
    hivasok, sor = [], [
        {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": "", "tool_calls": [{"id": "k1", "type": "function", "function": {
                "name": "kepessegek", "arguments": json.dumps({"resz": "osszefoglalo"})}}]}}]},
        {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Kész."}}]}]

    async def kapu(payload, purpose=""):
        hivasok.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return sor.pop(0), None, []
    monkeypatch.setattr(fw._ctx, "llm_chat", kapu)
    _run(responder.respond("mutasd be magad", "42"))
    m = [x for x in hivasok[1]["messages"] if x.get("tool_call_id") == "k1"][0]
    assert m["content"].startswith("## ÖSSZEFOGLALÓ") and "A SIABOT a Claus Bridge" in m["content"]
    assert "Eszközök:" in m["content"] and "Kapcsolók:" in m["content"]


def test_a_feladat_ugynok_is_kerheti():
    import feladat_ugynok as F
    assert F.engedett("kepessegek") is None and F.engedett("kepessegek", sf=True) is None
    import bizalom
    assert bizalom.osztaly("kepessegek") == "olvas"


# ── 4. élesítés, lapozás, személyes adat, hibatűrés ─────────────────────────

def test_az_elesites_naplo_indulaskor_egyszer_es_a_legujabb_elol():
    kv = pgtar.MemKv()
    assert K.elesites_rogzit(kv=kv, env={}) is None and kv.olvas(K.ELESITES_KULCS) is None
    env = {"RAILWAY_GIT_COMMIT_SHA": "abc1234def", "RAILWAY_GIT_COMMIT_MESSAGE": "Első sor\nmásodik sor"}
    uj = K.elesites_rogzit(kv=kv, env=env)
    assert uj["sha"] == "abc1234" and uj["uzenet"] == "Első sor"
    K.elesites_rogzit(kv=kv, env=env)                                   # újraindulás: nem kerül be újra
    assert len(kv.olvas(K.ELESITES_KULCS)) == 1
    for i in range(K.ELESITES_MAX + 3):
        K.elesites_rogzit(kv=kv, env={"RAILWAY_GIT_COMMIT_SHA": f"{i:07d}", "RAILWAY_GIT_COMMIT_MESSAGE": f"m{i}"})
    lista = kv.olvas(K.ELESITES_KULCS)
    assert len(lista) == K.ELESITES_MAX and lista[0]["sha"] == f"{K.ELESITES_MAX + 2:07d}"
    a = K.elesites_adat(kv=kv, env={}, git=False)
    assert a["sorok"][1].startswith(f"- {K.ELESITES_MAX + 2:07d}") and len(a["sorok"]) == 1 + K.ELESITES_MUTAT


def test_a_meg_nem_naplozott_futo_commit_is_latszik():
    a = K.elesites_adat(kv=pgtar.MemKv(), env={"RAILWAY_GIT_COMMIT_SHA": "fff0000aaa",
                                               "RAILWAY_GIT_COMMIT_MESSAGE": "Képességlap"}, git=False)
    assert "Most fut: fff0000" in a["sorok"][0] and "Képességlap" in a["rovid"]


def test_nem_claude_modell_a_kommandant_neveit_nem_kapja():
    kv = pgtar.MemKv()
    K.elesites_rogzit(kv=kv, env={"RAILWAY_GIT_COMMIT_SHA": "1234567aa", "RAILWAY_GIT_COMMIT_MESSAGE": "Zoli kérése"})
    assert "Zoli" in "\n".join(_lap([], kv=kv, szemelyes=True)["elesitesek"])
    assert "Zoli" not in "\n".join(sum(_lap([], kv=kv, szemelyes=False).values(), []))


def test_lapozas_es_a_resz_valasztas():
    lap = _lap(_feldwebel_nevek())
    egesz = K.szoveg(lap, "teljes", 1)
    assert egesz.startswith("## ÖSSZEFOGLALÓ") and "oldal; folytatás: kepessegek(resz=\"teljes\", oldal=2)" in egesz
    assert len(egesz.splitlines()) == K.OLDAL_SOR + 1
    utolso = K.szoveg(lap, "teljes", 999)
    assert "folytatás" not in utolso and re.search(r"— (\d+)/\1\. oldal$", utolso)
    assert K.szoveg(lap, "kapcsolok").startswith("## KAPCSOLÓK")
    assert K.szoveg(lap, "nincs_ilyen").startswith("## ÖSSZEFOGLALÓ")


def test_a_hivas_sosem_dob_es_a_hibas_szakasz_kimondva(monkeypatch):
    async def rossz_keszlet():
        raise RuntimeError("nincs lista")
    monkeypatch.setattr(K, "skill_adat", lambda **kw: (_ for _ in ()).throw(RuntimeError("tár áll")))
    ki = _run(K.hiv({"resz": "teljes"}, keszlet=rossz_keszlet, modell="claude-sonnet-5-5"))
    assert ki.startswith("## ÖSSZEFOGLALÓ") and "Eszközök: nem olvasható" in ki
    ki = _run(K.hiv({"resz": "skillek"}, keszlet=rossz_keszlet, modell="claude-sonnet-5-5"))
    assert "nem olvasható: RuntimeError: tár áll" in ki
