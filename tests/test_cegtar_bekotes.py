"""CÉGTÁR VISSZAKÖTVE (cegtar_bekotes.py, Opus-prompt 12/1) — hálózat nélkül, hamis CégTár-szerverrel.

A valódi CégTár (~/cégtármcp) helyett egy memóriabeli FastMCP-szerver ugyanazokkal az eszköznevekkel és válaszalakkal
(markdown, „❌ …” hiba, „Nincs találat”). A kliens ugyanazt a protokollt beszéli vele, mint élesben.
"""
from __future__ import annotations

import asyncio
import json
import re

import pytest
from fastmcp import Client, FastMCP

import bizalom as B
import cegtar_bekotes as C
import kulso_mcp as k
from tests.test_futar import feldwebel  # noqa: F401 — a Feldwebel-kör hamis környezete (kapu + Claude-kapu)
from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: F401

hamis = FastMCP("CégTárMCP", instructions="A CégTár útmutatója.")
HIVASOK: list[str] = []


@hamis.tool
def cegtar_hu_search(query: str, limit: int = 10) -> str:
    """Magyar cég keresés (OpenCorporates — a hivatalos e-cegjegyzek.hu CAPTCHA-val védett)."""
    HIVASOK.append("cegtar_hu_search")
    return "❌ OpenCorporates: API kulcs szükséges vagy érvénytelen."


@hamis.tool
def cegtar_gleif_search(query: str, country: str = "", limit: int = 10) -> str:
    """Cég keresés a globális LEI adatbázisban (GLEIF, ingyenes)."""
    HIVASOK.append("cegtar_gleif_search")
    if "nincs" in query.lower():
        return f"Nincs LEI találat: '{query}'"
    return ("## 🌐 GLEIF LEI keresés\n### MOL MAGYAR OLAJ- ÉS GÁZIPARI NYRT.\n- **LEI**: `213800R83KX5FQFGXS67` | "
            "🟢 ACTIVE\n- **Regisztráció**: ISSUED")


@hamis.tool
def cegtar_vies(country_code: str, vat_number: str) -> str:
    """EU ÁFA-szám validáció és céginformáció (VIES — EU27, ingyenes)."""
    HIVASOK.append("cegtar_vies")
    return f"## 🇪🇺 VIES\n- **ÁFA-szám**: {country_code}{vat_number}\n- **Érvényes**: ✅ Igen\n**Dátum**: 2026-11-30"


@hamis.tool
def cegtar_hu_beszamolo(query: str) -> str:
    """Magyar cég éves beszámolói (e-beszamolo.im.gov.hu)."""
    HIVASOK.append("cegtar_hu_beszamolo")
    return "nem szabadna meghívni"


@hamis.tool
def cegtar_hu_merleg(query: str, year_index: int = 0) -> str:
    """Mérleg és eredménykimutatás (e-beszamolo.im.gov.hu)."""
    HIVASOK.append("cegtar_hu_merleg")
    return "nem szabadna meghívni"


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def cegtar(monkeypatch):
    """A CégTár bekötve (hamis cím és kulcs), a kliens a memóriabeli szerverhez szól."""
    k._LISTAK.clear()
    k._HIBAK.clear()
    HIVASOK.clear()
    monkeypatch.setattr(k, "_kliens", lambda nev: Client(hamis))
    monkeypatch.setenv("CEGTAR_MCP_URL", "https://cegtar.pelda.hu/mcp")
    monkeypatch.setenv("CEGTAR_MCP_KEY", "cegtar_teszt_kulcs")
    yield
    k._LISTAK.clear()
    k._HIBAK.clear()


# ══ 1. A SOR: cím ÉS kulcs nélkül nincs eszköz ═════════════════════════════════════════════════════════════════

def test_cim_es_kulcs_nelkul_nem_jelenik_meg(monkeypatch):
    k._LISTAK.clear()
    k._HIBAK.clear()
    monkeypatch.setattr(k, "_kliens", lambda nev: Client(hamis))
    assert not k.bekotott("cegtar") and k.hianyzo_valtozok("cegtar") == ["CEGTAR_MCP_URL", "CEGTAR_MCP_KEY"]
    assert "cegtar" not in [d["function"]["name"] for d in _run(k.eszkoz_definiciok())]
    monkeypatch.setenv("CEGTAR_MCP_KEY", "kulcs")              # kulcs van, cím nincs (élesben még nem fut)
    assert not k.bekotott("cegtar") and k.hianyzo_valtozok("cegtar") == ["CEGTAR_MCP_URL"]
    monkeypatch.delenv("CEGTAR_MCP_KEY")
    monkeypatch.setenv("CEGTAR_MCP_URL", "https://cegtar.pelda.hu/mcp")
    assert not k.bekotott("cegtar") and k.hianyzo_valtozok("cegtar") == ["CEGTAR_MCP_KEY"]
    v = json.loads(_run(k.hiv("cegtar", "cegtar_vies", {"country_code": "HU", "vat_number": "1"})))
    assert v["allapot"] == "ismeretlen" and "CEGTAR_MCP_KEY" in v["ok"] and "forras" in v
    assert HIVASOK == []
    k._LISTAK.clear()


def test_bekotve_a_sor_vegen_es_a_beszamolo_eszkozok_nem_latszanak(cegtar):
    nevek = [d["function"]["name"] for d in _run(k.eszkoz_definiciok())]
    assert nevek[-1] == "cegtar"                                  # a végén: a többiek sorrendje (cache) változatlan
    d = [x for x in _run(k.eszkoz_definiciok()) if x["function"]["name"] == "cegtar"][0]["function"]
    enum = d["parameters"]["properties"]["eszkoz"]["enum"]
    assert set(enum) == {"cegtar_hu_search", "cegtar_gleif_search", "cegtar_vies", "sugo"}
    assert k.SZERVEREK["cegtar"]["tiltott"] == C.ALTCHA_ESZKOZOK
    # a leírás kimondja, amit nem tud — a Feldwebel ne ígérje
    for szo in ("ALTCHA", "ne ígérd", "köztartozás", "„ismeretlen”", "forrást és az időpontot"):
        assert szo in d["description"], szo


def test_a_kulcs_bearer_fejlecben_megy(monkeypatch):
    monkeypatch.setenv("CEGTAR_MCP_URL", "https://cegtar.pelda.hu/mcp")
    monkeypatch.setenv("CEGTAR_MCP_KEY", "cegtar_teszt_kulcs")
    kliens = k._kliens("cegtar")
    assert kliens.transport.url == "https://cegtar.pelda.hu/mcp"
    assert kliens.transport.headers["Authorization"] == "Bearer cegtar_teszt_kulcs"


# ══ 2. A KERET: forrás, időpont, „ismeretlen” ══════════════════════════════════════════════════════════════════

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def test_adat_forrassal_es_idoponttal(cegtar):
    v = json.loads(_run(k.hiv("cegtar", "cegtar_gleif_search", {"query": "MOL", "country": "HU"})))
    assert v["allapot"] == "ok" and v["forras"] == "GLEIF LEI-nyilvántartás" and v["forras_cim"] == "https://api.gleif.org"
    assert ISO_Z.match(v["lekerdezve"]) and "213800R83KX5FQFGXS67" in v["adat"]
    assert set(v["nem_fedi"]) == set(C.NEM_FEDI) and v["szabaly"] == C.SZABALY
    v = json.loads(_run(k.hiv("cegtar", "cegtar_vies", {"country_code": "HU", "vat_number": "12345678"})))
    assert v["forras"].startswith("EU VIES") and "Érvényes" in v["adat"]


def test_a_forras_hibaja_ismeretlen_nem_ures_es_nem_nulla(cegtar):
    v = json.loads(_run(k.hiv("cegtar", "cegtar_hu_search", {"query": "Példa Kft"})))
    assert v["allapot"] == "ismeretlen" and "adat" not in v
    assert v["forras"].startswith("OpenCorporates") and "OPENCORPORATES_API_KEY" in v["ok"]
    assert "❌" not in v["ok"] and v["ok"].strip()


def test_nincs_talalat_kulon_allapot_nem_bizonyitek(cegtar):
    v = json.loads(_run(k.hiv("cegtar", "cegtar_gleif_search", {"query": "Nincsilyen Zrt"})))
    assert v["allapot"] == "nincs_talalat" and "nem bizonyítja" in v["megjegyzes"]


def test_altcha_eszkoz_halozat_nelkul_kimondja_az_okot(cegtar):
    for eszkoz in sorted(C.ALTCHA_ESZKOZOK):
        v = json.loads(_run(k.hiv("cegtar", eszkoz, {"query": "01-10-041683"})))
        assert v["allapot"] == "ismeretlen" and "ALTCHA" in v["ok"] and v["link"] == C.EBESZAMOLO_LINK
        assert "Chrome" in v["teendo"] and v["forras"].startswith("e-beszámoló")
    assert HIVASOK == []                                         # a szerverhez nem ment kérés


def test_sugo_valtozatlan_rossz_parameter_semaval_ismeretlen(cegtar):
    sugo = json.loads(_run(k.hiv("cegtar", "sugo", {"nev": "cegtar_vies"})))
    assert sugo["eszkoz"] == "cegtar_vies" and "reteg" not in sugo
    rossz = json.loads(_run(k.hiv("cegtar", "cegtar_vies", {"rossz": 1})))
    assert rossz["allapot"] == "ismeretlen" and rossz["sema"]["required"] == ["country_code", "vat_number"]
    nincs = json.loads(_run(k.hiv("cegtar", "nincs_ilyen", {})))
    assert nincs["allapot"] == "ismeretlen" and "cegtar_vies" in nincs["eszkozok"]


def test_elerhetetlen_szerver_ismeretlen(monkeypatch):
    k._LISTAK.clear()
    k._HIBAK.clear()
    monkeypatch.setenv("CEGTAR_MCP_URL", "http://127.0.0.1:9/mcp")
    monkeypatch.setenv("CEGTAR_MCP_KEY", "kulcs")
    monkeypatch.setattr(k, "_kliens", lambda nev: Client("http://127.0.0.1:9/mcp"))
    v = json.loads(_run(k.hiv("cegtar", "cegtar_vies", {"country_code": "HU", "vat_number": "1"})))
    assert v["allapot"] == "ismeretlen" and "nem érhető el" in v["ok"]
    k._LISTAK.clear()
    k._HIBAK.clear()


def test_a_forras_a_leghosszabb_elotag_szerint():
    assert C.forras("cegtar_uk_psc")[0] == "UK Companies House"
    assert C.forras("cegtar_us_financials")[0] == "SEC EDGAR"
    assert C.forras("cegtar_officers")[0].startswith("OpenCorporates")
    assert C.forras("cegtar_hu_merleg")[0].startswith("e-beszámoló")
    assert C.forras("valami_mas") == ("CégTár", "")


# ══ 3. BIZALMI OSZTÁLY: olvas ═════════════════════════════════════════════════════════════════════════════════

def test_olvaso_osztaly():
    assert B.ismert("cegtar")
    assert B.osztaly("cegtar", {"eszkoz": "cegtar_search", "parameterek": {"query": "x"}}) == "olvas"


# ══ 4. SZÁNDÉK ÉS SZEMÉLYES KÉRDÉS ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg", [
    "Nézd meg a 01-09-123456 cégjegyzékszámú céget", "felszámolás alatt van a Példa Kft.?",
    "van köztartozása?", "Mi a cégadata a Mintának?", "kérek egy cégkivonatot", "ki a Példa Zrt. tulajdonosa?",
    "ellenőrizd a Minta Bt.-t", "mi a LEI-kódja a MOL-nak?", "érvényes ez az ÁFA-szám?", "a 12345678-2-42 adószám",
    "végelszámolás alatt áll?", "nézz utána a cégnek, megbízható-e",
])
def test_a_cegtar_szandek(szoveg):
    assert C.szandek(szoveg), szoveg


@pytest.mark.parametrize("szoveg", [
    "mi a helyzet a forinttal?", "írj levelet a Példa Kft.-nek, hogy csütörtökön ráérek", "hány lei egy euró?",
    "mennyi az alapkamat?", "Kimi, mit gondolsz?", "emlékszel, mit döntöttünk?",
])
def test_nem_cegtar_szandek(szoveg):
    assert not C.szandek(szoveg), szoveg


@pytest.mark.parametrize("szoveg, kell", [
    ("Holnap aláírom a szerződést a Példa Kft.-vel", True), ("akinek holnap fizetek, az a Minta Bt.", True),
    ("a vállalkozóm cége él még?", True), ("szerződést kötök velük jövő héten", True),
    ("számlát kaptam a Minta Kft.-től, rendben van a cég?", True), ("a cégem adószáma", True),
    ("felszámolás alatt áll a MOL?", False), ("mi a LEI-kódja az OTP-nek?", False),
    ("van-e köztartozása a 12345678-2-42 adószámú cégnek?", False),
])
def test_szemelyes_kerdes(szoveg, kell):
    assert C.szemelyes(szoveg) is kell, szoveg


def test_vedett_kor_csak_cegtar_hivasnal():
    assert C.vedett_kor("cegtar", "akinek holnap fizetek")
    assert not C.vedett_kor("cegtar", "felszámolás alatt áll a MOL?")
    assert not C.vedett_kor("makronom", "akinek holnap fizetek")


# ══ 5. A HÁROM PRÓBAKÉRDÉS (IDEIGLENES — a Kommandant valódi kérdései a helyükre jönnek) ══════════════════════════

def test_a_probakerdesek_ideiglenesek_es_harom_tema():
    assert [q["tema"] for q in C.PROBA_KERDESEK] == ["szerződés előtt cégadat", "felszámolás", "köztartozás"]
    assert all(q["ideiglenes"] for q in C.PROBA_KERDESEK)


@pytest.mark.parametrize("q", C.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_probakerdes_szandek_szemelyes_es_keret(q, cegtar):
    assert C.szandek(q["kerdes"]), q["kerdes"]
    assert C.szemelyes(q["kerdes"]) is q["szemelyes"], q["kerdes"]
    par = {"country_code": "HU", "vat_number": "12345678"} if q["eszkoz"] == "cegtar_vies" else {"query": "Minta"}
    v = json.loads(_run(k.hiv("cegtar", q["eszkoz"], par)))
    for kulcs in q["kell"]:
        assert kulcs in v or kulcs in v["nem_fedi"], (q["tema"], kulcs)
    # amit a réteg nem fed, az „ismeretlen” vagy csak a státusz — sosem „nincs”
    assert v["nem_fedi"]["köztartozás"].startswith("ismeretlen")
    assert "Cégközlöny" in v["nem_fedi"]["felszámolás, végelszámolás, csőd"]


# ══ 6. A FELDWEBEL KÖRE ════════════════════════════════════════════════════════════════════════════════════════

def test_makro_es_strategiai_elotoltes_nem_hozza_a_cegtart(kor):
    """A makró-kör (és a stratégiai, amely mindig előtölti a makrót) bájtra ugyanaz: a `cegtar` kimarad."""
    futtat, _ = kor
    p, kw = futtat("mennyi az alapkamat?")
    refek = _refek(kw)
    assert "makronom" in refek and "cegtar" not in refek
    eredmeny = [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert "cegtar" not in eredmeny                               # a „Most nem elérhető” sem említi


def test_cegadat_kerdes_csak_a_cegtart_tolti_elo_a_plafon_alatt(kor):
    futtat, _ = kor
    _, kw = futtat(TIPIKUS_FORINT := "mi a helyzet a forinttal?")
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "cegtar" not in _refek(kw), TIPIKUS_FORINT
    p, kw = futtat(C.PROBA_KERDESEK[2]["kerdes"])
    refek = _refek(kw)
    assert "cegtar" in refek and "policy_rates" not in refek     # csak a CégTár, nem az egész makró
    assert "CÉGTÁR" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


def test_a_modell_a_makroval_maga_is_betoltheti_az_elotoltes_utan_is():
    from feldwebel import eszkoz_ut as U
    elerheto = {"policy_rates", "fred_data", "econ_calendar", "makronom", "cegtar"}
    _, nevek, kat = U.betolt(["makro"], elerheto, elotolt=True)
    assert "cegtar" not in nevek and kat == ["makro"]
    szoveg, nevek, kat = U.betolt(["makro"], elerheto, kesz={"makro"})          # a modell kéri: pótolja
    assert nevek == ["cegtar"] and kat == ["makro", "cegtar"] and "CÉGTÁR" in szoveg
    assert U.betolt(["makro"], elerheto, kesz={"makro", "cegtar"})[1] == []      # nincs újrahivatkozás
    _, nevek, kat = U.betolt(["makro"], elerheto, kesz=set())                    # egészben: a rész is megvan
    assert nevek[-1] == "cegtar" and kat == ["makro", "cegtar"]
    assert "cegtar" not in U.betolt(["makro"], elerheto, kesz={"cegtar"})[1]     # a rejtett már betöltötte


def _cegtar_def():
    class T:
        def __init__(self, n):
            self.name, self.description = n, "Egy CégTár-eszköz."
            self.inputSchema = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}
    return [k.eszkoz_definicio("cegtar", [T("cegtar_hu_search"), T("cegtar_gleif_search")])]


def _valasz(tartalom="", hivas=None):
    msg = {"role": "assistant", "content": tartalom}
    if hivas:
        msg["tool_calls"] = [{"id": "c1", "type": "function", "function": {
            "name": "cegtar", "arguments": json.dumps({"eszkoz": hivas, "parameterek": {"query": "Példa"}})}}]
    return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "tool_calls" if hivas else "stop",
                                                      "message": msg}]}


@pytest.fixture
def fw_cegtar(feldwebel, monkeypatch):  # noqa: F811
    responder, get_db, hivasok, sor = feldwebel

    async def defs():
        return _cegtar_def()

    async def hamis_hiv(nev, eszkoz, parameterek, **_):
        return C.keret(eszkoz, allapot="ok", adat="Példa Kft., működik")
    monkeypatch.setattr(responder, "_kulso_eszkozok", defs)
    monkeypatch.setattr(k, "hiv", hamis_hiv)
    return responder, hivasok, sor


def test_szemelyes_cegkerdes_mar_az_elso_hivastol_csak_claude(fw_cegtar):
    """„akinek holnap fizetek” — a cégadat nyilvános, a kérdés nem: a kör a közvetlen Claude-kapun megy."""
    responder, hivasok, sor = fw_cegtar
    sor["claude"] += [_valasz(hivas="cegtar_hu_search"), _valasz("Kész.")]
    _run(responder.respond(C.PROBA_KERDESEK[0]["kerdes"], "42"))
    assert len(hivasok["claude"]) == 2 and hivasok["kapu"] == []
    elotoltes = [m for m in hivasok["claude"][0]["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]
    assert "cegtar" in elotoltes["tool_reference"]


def test_nem_szemelyes_cegkerdes_a_kozos_kapun_megy(fw_cegtar):
    responder, hivasok, sor = fw_cegtar
    sor["kapu"] += [_valasz(hivas="cegtar_gleif_search"), _valasz("Kész.")]
    _run(responder.respond(C.PROBA_KERDESEK[1]["kerdes"], "42"))
    assert len(hivasok["kapu"]) == 2 and hivasok["claude"] == []
    eredmeny = [m for m in hivasok["kapu"][1]["messages"] if m.get("tool_call_id") == "c1"][0]["content"]
    assert eredmeny.startswith(f"<{B.KULSO_CIMKE} ")           # a szerver válasza adatblokkban
    assert '"forras"' in eredmeny and '"lekerdezve"' in eredmeny


def test_szandek_nelkuli_szemelyes_kor_a_cegtar_hivas_utan_vedett(fw_cegtar):
    """A szándék-minta nem fogta meg, a modell mégis a CégTárt hívta: a személyes kérdés köre innentől csak Claude."""
    responder, hivasok, sor = fw_cegtar
    szoveg = "akinek holnap fizetek, az a Példa — mi a helyzet vele?"
    assert not C.szandek(szoveg) and C.szemelyes(szoveg)
    sor["kapu"] += [_valasz(hivas="cegtar_hu_search")]
    sor["claude"] += [_valasz("Kész.")]
    _run(responder.respond(szoveg, "42"))
    assert len(hivasok["kapu"]) == 1 and len(hivasok["claude"]) == 1
