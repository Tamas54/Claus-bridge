"""12-02 — TANULÓKÖR (Hermes-átvétel 1. hullám, tanulokor.py): az átvételi próbák, hamis Claude-kapuval.

(a) a Kommandant kijavít valamit („ne így, rövidebben”) → a kör után a megfelelő skillben ott a lecke, és a következő
    session már úgy indul (az illesztő a skillt hozza, a szövegében a lecke);
(b) betelt memóriánál az írás hibát ad, a kör köteges kidobással megoldja;
(c) „tanuld meg ezt” → új skill a feladat OSZTÁLYÁRA (a learn-prompt megy, nem a mai esetre elnevezve);
(d) a személyes tartalmú kör nem megy nem-Claude modellhez: a SiliconFlow/Venice-tartaléknál kimarad, és kimondja;
(e) a tanulság jegyzetformában, `[[kapcsolatokkal]]` (lásd még tests/test_memoria_jegyzet.py);
(f) a keresés előbb a tudásbázis, a futár kiesésekor a Bridge-index (tests/test_memoria_jegyzet.py);
(g) a kód-hiányt jelző leckéből Faber-jel lesz.
Plusz: az ütem, a szóbeli szándék, az árnyékmód (másolaton ír, élesben semmi), a napi sor, a kabin visszavonása, a
háttérkör nem tanul, a H3-horog.
"""
from __future__ import annotations

import asyncio
import copy
import json
import sys
import types
from types import SimpleNamespace

import pytest

import eljaras as E
import eljaras_bekotes as EB
import llm_kapu
import memoria_jegyzet as J
import memoria_mag as M
import nyom
import pgtar
import skill_kezelo as SK
import tanulokor as T

ELOZMENY = [
    {"role": "user", "content": "Kérek egy piaci összefoglalót a forintról."},
    {"role": "assistant", "content": "Részletes piaci összefoglaló: " + "hosszú elemzés, " * 40},
    {"role": "user", "content": "ne így, rövidebben"},
    {"role": "assistant", "content": "Forint: 402,1 / EUR. Kamat: 6,5%. Kockázat: alacsony."},
]
SKILL_TORZS = "## Lépések\n1. Árfolyamok lekérése (mnb_rates).\n2. Összefoglaló írása."


class HamisClaude:
    """A hamis Anthropic-kapu: a megadott lépéseket adja sorban (eszközhívás vagy szöveg), és rögzít minden kérést."""

    def __init__(self, lepesek, modell="claude-sonnet-5-5"):
        self.lepesek, self.modell, self.keresek = list(lepesek), modell, []

    async def __call__(self, payload, *, purpose=""):
        self.keresek.append((purpose, copy.deepcopy(payload)))      # a hurok helyben bővíti az üzenetlistát
        assert purpose.startswith("tanulokor/")
        assert llm_kapu.SZEMELYES_JEL in payload["messages"][0]["content"]      # csak Claude-nak mehet
        lepes = self.lepesek.pop(0) if self.lepesek else "Nothing to save."
        if isinstance(lepes, str):
            msg = {"role": "assistant", "content": lepes}
        else:
            msg = {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"c{len(self.keresek)}_{i}", "type": "function",
                 "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}} for i, (n, a) in
                enumerate(lepes)]}
        return {"choices": [{"message": msg}], "model": self.modell, "koltes_usd": 0.001}, None, []


@pytest.fixture
def k(tmp_path, monkeypatch):
    monkeypatch.setenv("TANULOKOR", "be")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teszt-kulcs")
    monkeypatch.delenv("LLM_ELSODLEGES", raising=False)
    monkeypatch.delenv("MEMORIA_MAG", raising=False)
    monkeypatch.delenv("MEMORIA_IRAS_JOVAHAGYAS", raising=False)
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    mt, jt, nt = M.MemTar(), J.MemJegyzettar(), T.MemNaplo()
    M.tar_beallit(mt)
    J.tar_beallit(jt)
    T.naplo_beallit(nt)
    M._TANULO_TAR.clear()
    et = E.Eljarastar(pgtar.MemKv(), utmutato_mappa=tmp_path / "utmutatok")
    EB.beallit(tar=et)
    SK.beallit(et.konyvtar)
    et.ment("piaci-osszefoglalo", "Piaci összefoglaló a forintról és a kamatokról.", SKILL_TORZS, irhat=True)
    monkeypatch.setattr(T, "_elozmeny", lambda chat_id, limit=24: [dict(m) for m in ELOZMENY])
    T._FUTO.clear()
    yield SimpleNamespace(mt=mt, jt=jt, nt=nt, et=et)
    M.tar_beallit(None)
    J.tar_beallit(None)
    T.naplo_beallit(None)
    EB.beallit()
    SK.beallit(None)
    M._TANULO_TAR.clear()


FELDWEBEL = SimpleNamespace(kulcs="feldwebel")


def _kor(szoveg, chat, *, ek=None, chat_id="42", hatter=None):
    async def fut():
        T.kor_utan(szoveg, chat_id, szerep=FELDWEBEL, hatter=hatter, ek=ek, valasz="—", chat=chat)
        await T.varakozok(30)
    asyncio.run(fut())
    return T.naplo().lista(limit=5)


def _tool_json(szoveg):
    """Az eszköz-eredmény JSON-ja (a memória eredménye adatblokkban jön: `bizalom.eszkoz_eredmeny`)."""
    return json.loads(szoveg[szoveg.index("{"): szoveg.rindex("}") + 1])


def _skill_md(nev):
    return json.loads(SK.konyvtar().skill_view(nev))["content"]


# ── (a) a javításból lecke a betöltött skillbe, és a következő session már úgy indul ──────────────────────────────

def test_a_javitasbol_lecke_a_betoltott_skillbe_es_a_kovetkezo_session_ugy_indul(k):
    lecke = "0. Legfeljebb öt sor, számmal kezdve: a Kommandant a rövid változatot kéri."
    claude = HamisClaude([
        [("skill_view", {"name": "piaci-osszefoglalo"})],
        [("skill_manage", {"action": "patch", "name": "piaci-osszefoglalo", "old_string": "## Lépések\n",
                           "new_string": f"## Lépések\n{lecke}\n"})],
        "Patched piaci-osszefoglalo: the Kommandant wants five lines, numbers first."])
    ek = SimpleNamespace(olvasott=["piaci-osszefoglalo"], lepesek=[("mnb_rates", "{}", "402,1", False)])
    sorok = _kor("ne így, rövidebben", claude, ek=ek)
    r = sorok[0]
    assert (r["ok"], r["allapot"], r["mod"]) == ("javitas", "kesz", "be")
    assert lecke in _skill_md("piaci-osszefoglalo")
    # a kör látta a betöltött skillt és a Kommandant javítását (a prompt a Hermes skill-szabályaival)
    utolso = claude.keresek[0][1]["messages"][-1]["content"]
    assert "piaci-osszefoglalo" in utolso and "FIRST-CLASS" in utolso and "ne így, rövidebben" in utolso
    assert "UPDATE A CURRENTLY-LOADED SKILL" in utolso and "BRIDGE RULES" in utolso
    # a napló: mit, miből, visszavonható
    muv = r["muveletek"][0]
    assert muv["fajta"] == "skill" and muv["visszavon"]["fajta"] == "skill" and not muv["arnyek"]
    # a következő session: az illesztő a skillt hozza, és a beolvasott szövegben ott a lecke
    illok = k.et.illok("Kérek egy piaci összefoglalót a forintról")
    assert illok and illok[0]["nev"] == "piaci-osszefoglalo"
    assert lecke in k.et.olvas("piaci-osszefoglalo")
    # a kabinból egy gombbal visszavonható
    v = T.kabin_visszavon(r["id"], 0)
    assert v.get("ok") and lecke not in _skill_md("piaci-osszefoglalo")
    assert T.kabin_sorok()["korok"][0]["muveletek"][0]["visszavonva"] is True


def test_a_olvasas_iras_elott_az_or_megallitja(k):
    claude = HamisClaude([
        [("skill_manage", {"action": "patch", "name": "piaci-osszefoglalo", "old_string": "## Lépések",
                           "new_string": "## Lépések (rövid)"})],
        "Nothing to save."])
    _kor("ne így, rövidebben", claude)
    tool_valasz = [m for m in claude.keresek[1][1]["messages"] if m.get("role") == "tool"][0]["content"]
    assert "has not been loaded in this review turn" in tool_valasz
    assert "(rövid)" not in _skill_md("piaci-osszefoglalo")


# ── (b) betelt memória: hiba, aztán köteges kidobás ─────────────────────────────────────────────────────────────────

def test_b_betelt_memoria_hiba_majd_koteges_kidobas(k, monkeypatch):
    import memoria_mag as _mm
    monkeypatch.setattr(_mm, "USER_CHAR_LIMIT", _mm.HERMES_USER_CHAR_LIMIT)   # a próba szövegei a Hermes-plafonra
    regi = ["Elavult: a Venice még nem éles. " * 10, "Régi tény a Haiku-szintről. " * 10,
            "A Kommandant tömör, kijelentő mondatokat kér. " * 8, "Budapesti időzóna. " * 6]
    k.mt.modosit("user", "kommandant", lambda r, z: (list(regi), z))
    uj = "Hétfőn reggel nincs edzés: a Kommandant ilyenkor a heti tervet nézi át, ne tegyél rá időpontot. " * 4
    note = {"type": "user", "name": "user_hetfo_reggel_heti_terv", "description": "Hétfő reggel a heti terv ideje.",
            "body": uj.strip()}
    claude = HamisClaude([
        [("memory", {"target": "user", "operations": [{"action": "add", "content": uj.strip(), "note": note}]})],
        [("memory", {"target": "user", "operations": [
            {"action": "remove", "old_text": "Elavult: a Venice"},
            {"action": "remove", "old_text": "Régi tény a Haiku"},
            {"action": "add", "content": uj.strip(), "note": note}]})],
        "Memory updated."])
    sorok = _kor("Jegyezd meg, hogy hétfőn reggel nincs edzés, akkor a heti tervet nézem át.", claude)
    r = sorok[0]
    assert r["ok"] == "jegyezd" and r["allapot"] == "kesz"
    elso = _tool_json([m for m in claude.keresek[1][1]["messages"] if m.get("role") == "tool"][0]["content"])
    assert elso["success"] is False and "would exceed the limit" in elso["error"]               # HIBA, nem csonkol
    assert "Retry as ONE 'operations' batch" in elso["error"] and len(elso["current_entries"]) == 4
    bej = k.mt.olvas("user", "kommandant")[0]
    assert not any("Venice" in b for b in bej) and any("[[user_hetfo_reggel_heti_terv]]" in b for b in bej)
    assert k.jt.olvas("kommandant", "user_hetfo_reggel_heti_terv") is not None
    assert [m["fajta"] for m in r["muveletek"]] == ["memoria", "jegyzet"]


# ── (c) „tanuld meg ezt” → új skill a feladat osztályára ──────────────────────────────────────────────────────────

def test_c_tanuld_meg_uj_skill_az_osztalyra(k):
    tartalom = ("---\nname: heti-piaci-jelentes\ndescription: Heti piaci jelentés a forintról, kamatról, kockázatról.\n"
                "---\n# Heti piaci jelentés\n## Lépések\n1. Árfolyam (mnb_rates).\n2. Öt sor, számmal kezdve.\n")
    alkalmi = tartalom.replace("heti-piaci-jelentes", "piaci-jelentes-2026-12-02")
    claude = HamisClaude([
        [("skills_list", {})],
        [("skill_manage", {"action": "create", "name": "piaci-jelentes-2026-12-02", "category": "piac",
                           "content": alkalmi})],
        [("skill_manage", {"action": "create", "name": "heti-piaci-jelentes", "category": "piac",
                           "content": tartalom})],
        "Saved skill heti-piaci-jelentes (category piac)."])
    sorok = _kor("Ezt tanuld meg: így kell a piaci jelentést csinálni.", claude)
    r = sorok[0]
    assert r["ok"] == "tanuld" and r["allapot"] == "kesz"
    prompt = claude.keresek[0][1]["messages"][-1]["content"]
    assert "[/learn]" in prompt and "Ezt tanuld meg" in prompt and "BRIDGE RULES" in prompt
    assert "memory" not in {t["function"]["name"] for t in claude.keresek[0][1]["tools"]}   # a learn csak skill
    assert "Öt sor" in _skill_md("heti-piaci-jelentes")
    # a mai esetre szóló nevet a kód visszadobja (a Hermes szabálya, determinisztikusan), az osztály neve megy át
    elso = [m for m in claude.keresek[2][1]["messages"] if m.get("role") == "tool"][-1]["content"]
    assert "one-session artifact" in elso and "CLASS level" in elso
    with pytest.raises(KeyError):
        _skill_md("piaci-jelentes-2026-12-02")
    assert T.alkalmi_nev("fix-forint-hiba") and T.alkalmi_nev("mai-osszefoglalo") and not T.alkalmi_nev("heti-terv")


def test_szobeli_szandek_es_a_hatterkor_nem_tanul(k):
    assert T.szandek("ebből csinálj skillt") == "tanuld" and T.szandek("Tanuld meg ezt!") == "tanuld"
    assert T.szandek("jegyezd meg, hogy a kassza hétfőn zár") == "jegyezd"
    assert T.szandek("mostantól mindig magyarul írj") == "jegyezd"
    assert T.szandek("mi a helyzet a forinttal?") is None
    claude = HamisClaude([])
    assert _kor("ne így, rövidebben", claude, hatter=object()) == [] and not claude.keresek


# ── (d) csak Claude: a SiliconFlow/Venice-tartaléknál a kör kimarad, és kimondja ─────────────────────────────────────

def test_d_nem_claude_eseten_a_kor_kimarad_es_kimondja(k, monkeypatch):
    monkeypatch.setenv("LLM_ELSODLEGES", "siliconflow")
    claude = HamisClaude(["Nothing to save."])
    r = _kor("ne így, rövidebben", claude)[0]
    assert r["allapot"] == "kimaradt" and not claude.keresek
    assert "csak Claude-on fut" in r["miert"] and "SiliconFlow/Venice" in r["miert"]
    monkeypatch.delenv("LLM_ELSODLEGES")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    r = _kor("ne így, rövidebben", claude)[0]
    assert r["allapot"] == "kimaradt" and "nincs Anthropic-kulcs" in r["miert"]
    # ha a kapu mégis nem Claude-dal válaszolna, az eszközök nem futnak
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teszt-kulcs")
    rossz = HamisClaude([[("skill_view", {"name": "piaci-osszefoglalo"})], "x"], modell="deepseek-ai/DeepSeek-V4")
    r = _kor("ne így, rövidebben", rossz)[0]
    tool = [m for m in rossz.keresek[1][1]["messages"] if m.get("role") == "tool"][0]["content"]
    assert "runs only on Claude" in tool and r["allapot"] == "hiba"


# ── (e) a tanulság a mi jegyzetformánkban, kapcsolatokkal (a kör útján) ─────────────────────────────────────────────

def test_e_a_kor_jegyzetformaban_ir(k):
    note = {"type": "feedback", "name": "feedback_piaci_osszefoglalo_rovid",
            "description": "A piaci összefoglaló öt sor, számmal kezdve.",
            "body": "A hosszú változatot visszaküldte.\n\n**Why:** „ne így, rövidebben”.\n\n**How to apply:** minden "
                    "piaci összefoglalónál.", "links": ["feedback_ne_labjegyzetelj"]}
    claude = HamisClaude([
        [("memory", {"target": "user", "operations": [
            {"action": "add", "content": "Piaci összefoglaló: öt sor.", "note": note}]})], "Saved."])
    _kor("ne így, rövidebben", claude)
    j = k.jt.olvas("kommandant", "feedback_piaci_osszefoglalo_rovid")
    md = J.md(j)
    assert "**Why:**" in md and "**How to apply:**" in md and "[[feedback_ne_labjegyzetelj]]" in md
    assert j["forras"] == "tanulokor" and j["munkamenet"] == "feldwebel:42"


# ── (g) a kódot kívánó leckéből Faber-jel ──────────────────────────────────────────────────────────────────────────

def test_g_kod_hiany_faber_jel(k, monkeypatch):
    kapott = []
    modul = types.ModuleType("faber_fejleszt")

    def jelez(**kw):
        kapott.append(kw)
        return {"ok": True, "relay": 77, "kihagyva": "", "alairas": kw["alairas"]}
    modul.jelez = jelez
    monkeypatch.setitem(sys.modules, "faber_fejleszt", modul)
    claude = HamisClaude(["No skill fits: the Bridge cannot read the bank statement PDF.\n"
                          "FABER[hiany]: nincs banki kivonat-olvasó || PDF-kivonat olvasó eszköz a kasszához || eszkoz "
                          "|| a Kommandant kétszer kérte a kivonat összegzését, és nem volt rá eszköz || a kivonat "
                          "kérdésre a Feldwebel számmal felel\n"
                          "FABER[tanulsag]: skill elég || — || skill || x || y"])
    r = _kor("ne így, rövidebben", claude)[0]
    assert len(kapott) == 1 and kapott[0]["forras"] == "hiany" and kapott[0]["letrafok"] == "eszkoz"
    assert kapott[0]["bizonyitek"] and kapott[0]["alairas"].startswith("tanulokor|")
    assert r["faber"][0]["kuldve"] is True and len(r["faber"]) == 1          # a skill-fok nem megy a Fabernek


def test_g_faber_jel_arnyekban_es_modul_nelkul_kimarad_kimondva(k, monkeypatch):
    sor = ("FABER[hiany]: nincs X || X eszköz || eszkoz || a kérés kétszer elakadt || a kérés lefut")
    # egyesítés (12-02): a Faber-csomag ezen az ágon VAN — a jel a valódi kapura megy (faber_fejleszt.jelez)
    import faber_fejleszt
    hivas = []
    monkeypatch.setattr(faber_fejleszt, "jelez", lambda **kw: hivas.append(kw) or {"ok": True, "relay": 7})
    r = _kor("ne így, rövidebben", HamisClaude([sor]), chat_id="41")[0]
    assert r["faber"][0]["kuldve"] is True and hivas[0]["forras"] == "hiany" and hivas[0]["bizonyitek"]
    monkeypatch.setitem(sys.modules, "faber_fejleszt", None)          # modul nélkül: kimarad, kimondva
    r = _kor("ne így, rövidebben", HamisClaude([sor]))[0]
    assert r["faber"][0]["kuldve"] is False and "még nincs ezen az ágon" in r["faber"][0]["kihagyva"]
    monkeypatch.setenv("TANULOKOR", "arnyek")
    r = _kor("ne így, rövidebben", HamisClaude([sor]), chat_id="43")[0]
    assert "árnyékmód" in r["faber"][0]["kihagyva"]


# ── árnyék: a kör lefut, másolaton ír, élesben semmi nem változik ──────────────────────────────────────────────────

def test_arnyekmod_masolaton_ir_elesben_semmi(k, monkeypatch):
    monkeypatch.setenv("TANULOKOR", "arnyek")
    lecke = "0. Öt sor."
    claude = HamisClaude([
        [("skill_view", {"name": "piaci-osszefoglalo"})],
        [("skill_manage", {"action": "patch", "name": "piaci-osszefoglalo", "old_string": "## Lépések\n",
                           "new_string": f"## Lépések\n{lecke}\n"})],
        [("memory", {"target": "user", "operations": [{"action": "add", "content": "Rövid választ kér."}]})],
        "Patched."])
    r = _kor("ne így, rövidebben", claude)[0]
    assert r["mod"] == "arnyek" and r["allapot"] == "kesz"
    assert [m["fajta"] for m in r["muveletek"]] == ["skill", "memoria", "jegyzet"]
    assert all(m["arnyek"] and m["visszavon"] is None for m in r["muveletek"])
    tool = [m for m in claude.keresek[2][1]["messages"] if m.get("role") == "tool"][-1]["content"]
    assert _tool_json(tool)["success"] is True                     # a modell valódi választ kapott (a másolaton)
    assert lecke not in _skill_md("piaci-osszefoglalo")             # élesben semmi
    assert k.mt.olvas("user", "kommandant")[0] == [] and k.jt.lista("kommandant") == []
    assert "Árnyékban" in T.napi_sor()


# ── az ütem (Hermes review_signals: N kör / N iteráció) ────────────────────────────────────────────────────────────

def test_utem_memoria_n_korenkent_skill_n_iteracionkent(k, monkeypatch):
    monkeypatch.setenv("TANULOKOR_MEMORIA_N", "3")
    monkeypatch.setenv("TANULOKOR_SKILL_N", "5")
    d = [T.dontes("mi újság?", "", utem_kulcs="feldwebel:9", iteraciok=1) for _ in range(3)]
    assert d[0] is None and d[1] is None and (d[2].review_memory, d[2].review_skills) == (True, False)
    d = T.dontes("és a forint?", "", utem_kulcs="feldwebel:9", iteraciok=4)
    assert d is not None and d.review_skills and not d.review_memory      # 3 + 4 ≥ 5 iteráció
    assert d.jelek["skill_review_due"] is True and d.jelek["skill_nudge_interval"] == 5
    # a `memory` használata nullázza a memória-számlálót (Hermes tool_executor)
    T.dontes("x", "", utem_kulcs="feldwebel:9")
    T.dontes("y", "", utem_kulcs="feldwebel:9")
    assert T.dontes("z", "", utem_kulcs="feldwebel:9", eszkozok=["memory"]) is None


# ── a napi sor és a kabin ──────────────────────────────────────────────────────────────────────────────────────────

def test_napi_sor_a_reggeli_jelentesbe(k):
    claude = HamisClaude([
        [("skill_view", {"name": "piaci-osszefoglalo"})],
        [("skill_manage", {"action": "patch", "name": "piaci-osszefoglalo", "old_string": "## Lépések\n",
                           "new_string": "## Lépések\n0. Öt sor.\n"})], "ok"])
    _kor("ne így, rövidebben", claude)
    sor = T.napi_sor()
    assert "1 skillt javított vagy írt (piaci-osszefoglalo)" in sor and "visszavonható" in sor
    import nachtschicht as ns
    html_ = ns.jelentes(datum=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
                        eredmenyek=[], panaszok=[], szamla=ns.Szamla(keret=1.0), proba=False, tanult=sor)
    assert "🧠" in html_ and "piaci-osszefoglalo" in html_
    kab = M.kabin_allapot()
    assert kab["tanulokor"]["korok"][0]["miert_indult"] == "a javításodból"


# ── a feladat-ügynök és a Faber utáni kör ──────────────────────────────────────────────────────────────────────────

def test_ugynok_es_faber_utani_kor(k, monkeypatch):
    monkeypatch.setenv("TANULOKOR_SKILL_N", "3")
    claude = HamisClaude(["Nothing to save."] * 3)

    async def fut():
        T.ugynok_utan(12, "Piacfigyelő", "Figyeld a forintot.", "Forint 402.", eszkozok=["mnb_rates"] * 4,
                      chat=claude)
        await T.varakozok(30)
        T.faber_utan({"arnyek": False, "allapot": "bukott", "kerelem_id": 5, "megjegyzes": "a teszt bukott"},
                     {"id": 5, "repo": "bridge", "kivansag": "Javítsd a kassza-olvasót.", "jelentes": "pytest: 1 hiba"},
                     chat=claude)
        await T.varakozok(30)
    asyncio.run(fut())
    sorok = T.naplo().lista(limit=5)
    assert {r["szerep"] for r in sorok} == {"ugynok:12", "faber"}
    ugynok = next(r for r in sorok if r["szerep"] == "ugynok:12")
    eszkozok = {t["function"]["name"] for t in claude.keresek[0][1]["tools"]}
    assert ugynok["ok"] == "utem" and "memory" not in eszkozok                # skill-ütem: memória-eszköz nélkül


# ── a H3-horog (használati jel → javaslat) ─────────────────────────────────────────────────────────────────────────

def test_hasznalat_horog_harom_kezi_keresbol_javaslat(k):
    nt = nyom.MemNyomtar()
    import time
    most = time.time()
    for i, nap in enumerate((5, 3, 1)):
        n = nyom.Nyom(kor_id=f"k{i}", cel="feldwebel/telegram", kerdes="kérem a heti forint árfolyam összefoglalót",
                      kezdet=most - nap * 86400, usd=0.02)
        nt.rogzit(n)
    kapott = []
    r = T.hasznalat_horog("kérem a heti forint árfolyam összefoglalót", most=most, nyomtar=nt,
                          felvesz=lambda **kw: kapott.append(kw) or {"id": 1})
    assert r and r["db"] == 3 and kapott[0]["forras"] == "hasznalat"
    m = kapott[0]["terv"]["meres"]
    assert {"cel", "adat", "netto", "etalon"} <= set(m) and all(str(m[x]).strip() for x in ("cel", "adat", "netto",
                                                                                           "etalon"))
    assert kapott[0]["cim"] and kapott[0]["dedup_kulcs"].startswith("hasznalat:") and kapott[0]["terv"]["tipus"] == "ugynok"
    assert T.hasznalat_horog("teljesen más kérdés a kertről és a fákról", most=most, nyomtar=nt) is None
    # egyesítés (12-02): a VALÓDI h3-felület — a horog tényleg javaslatot vesz fel (az előző alak TypeError-t nyelt el)
    import javaslat
    javaslat._alaphelyzet()
    javaslat._teszt_tar()
    try:
        r = T.hasznalat_horog("kérem a heti forint árfolyam összefoglalót", most=most, nyomtar=nt)
        assert r["javaslat"]["forras"] == "hasznalat" and javaslat.fuggok()[0]["terv"]["utemezes"].startswith("0 ")
    finally:
        javaslat._alaphelyzet()


# ── a huzalozás (az egyesítésnél a horog el ne vesszen) ─────────────────────────────────────────────────────────────

def test_a_horgok_be_vannak_kotve():
    import inspect

    import faber_api
    import feladat_ugynok
    import nachtschicht
    from feldwebel import responder
    assert "_tanulokor.kor_utan(" in inspect.getsource(responder._eljaras_kor)
    assert "tanulokor.ugynok_utan(" in inspect.getsource(feladat_ugynok._futas_egy)   # 12-06: a futás törzse
    assert ".faber_utan(f, sor=_sor())" in inspect.getsource(faber_api)
    assert "tanult=" in inspect.getsource(nachtschicht.ejszaka)
    assert "tanulokor/" in llm_kapu.SZEMELYES_CELOK and llm_kapu.szint_valaszt({}, "tanulokor/feldwebel")[1] == \
        "tanulokor"
