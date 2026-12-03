"""A SIABOT két 12-03-i hibája (a Kommandant képernyőképe, 09:52):

1. „nem tud beírni a memóba” — a Feldwebel azt írta: „A memóriába nem írhatok. A két új tényt Faberrel vagy egy
   ügynökkel tudom rögzíttetni.” A közös memóriának (shared_memory) csak az olvasó eszközei voltak meg nála.
2. „VAN földgömbünk, nem találja mi a táv és hogy mit kell keresni” — „Milyen távban van a <lakcím, „Stny”-vel> a
   Képviselői irodaháztól?”: a földgömb nem töltődött be, a lakcím a webes keresőbe ment, és nem lett
   eredmény.

A valódi lakcím a repóban sehol nincs (a kód csak a lenyomatát tartja): a próbák egy kitalált utcával mennek
(`proba_otthon`, a lenyomat erre cserélve).
"""
from __future__ import annotations

import asyncio
import json

import pytest

import helyvedo as H

#: kitalált utca a valódi lakcím helyett (a próbák alatt a lenyomat erre mutat)
PROBA_UTCA = "Próba Péter sétány"
KERDES = "Milyen távban van a Próba Péter Stny 32 a Képviselői irodaháztól?"


@pytest.fixture(autouse=True)
def proba_otthon(monkeypatch):
    monkeypatch.setattr(H, "OTTHON_UTCA_HASH", H._lenyomat(H.normal(PROBA_UTCA)))


def _run(c):
    return asyncio.run(c)


# ── 1. A LAKCÍM ÉS A HÁZSZÁM ────────────────────────────────────────────────

@pytest.mark.parametrize("szoveg", ["Próba Péter Stny 32", "proba peter sétány 32, Budapest", "PRÓBA PÉTER SÉTÁNY",
                                    "Próba Péter stny. 32. 2. em. 3.", KERDES])
def test_a_lakcimet_felismeri_rovidites_es_ekezet_nelkul_is(szoveg):
    assert H.otthon_e(szoveg)


@pytest.mark.parametrize("szoveg", ["Andrássy út 60", "Péter utca 3", "Próba utca", "Képviselői Irodaház, Budapest",
                                    "Strait of Hormuz", ""])
def test_mas_hely_nem_lakcim(szoveg):
    assert not H.otthon_e(szoveg)


def test_a_valodi_lakcim_csak_lenyomatkent_van_meg(monkeypatch):
    monkeypatch.undo()
    assert len(H.OTTHON_UTCA_HASH) == 64 and int(H.OTTHON_UTCA_HASH, 16)
    assert not H.otthon_e(PROBA_UTCA)


@pytest.mark.parametrize("be,ki", [
    ("Andrássy út 60.", "Andrássy út"), ("Váci utca 12/B, Budapest", "Váci utca, Budapest"),
    ("Kossuth tér 1-3", "Kossuth tér"), ("Fő u. 5. 2. em. 3.", "Fő utca"),
    ("Üllői út 400, 1186 Budapest", "Üllői út, 1186 Budapest"),
    ("Bp. XVIII. ker. Thököly út 5/a", "Budapest XVIII. kerület Thököly út"),
    ("Képviselői Irodaház, Budapest", "Képviselői Irodaház, Budapest"), ("U.S. Capitol", "U.S. Capitol"),
    ("Route 66", "Route 66"), ("Strait of Hormuz", "Strait of Hormuz")])
def test_a_hazszam_lemarad_a_rovidites_feloldva(be, ki):
    assert H.hazszam_nelkul(be) == ki


def test_az_utvonalban_a_lakcim_helyett_a_kerulet_pontja_megy_ki():
    par = {"from": {"place": "Próba Péter Stny 32"}, "to": {"place": "Képviselői Irodaház, Budapest"}, "mode": "drive"}
    uj, megj = H.elokeszit("plan_route", par)
    assert uj["from"] == H.KERULET_PONT and uj["to"] == {"place": "Képviselői Irodaház, Budapest"}
    assert "peter" not in H.normal(json.dumps(uj)) and par["from"] == {"place": "Próba Péter Stny 32"}   # az eredeti ép
    assert len(megj) == 1 and "kerület pontja" in megj[0] and H.KERULET_HIBA in megj[0]


def test_teruletnel_a_kerulet_kore_megy_ki():
    uj, _ = H.elokeszit("situation_brief", {"area": {"place": "Próba Péter sétány 32"}})
    assert uj == {"area": {**H.KERULET_PONT, "radius_km": H.KERULET_SUGAR_KM}}


def test_mas_cimbol_a_hazszam_marad_ki_es_kimondja():
    uj, megj = H.elokeszit("plan_route", {"from": {"place": "Andrássy út 60, Budapest"}, "to": {"lat": 1, "lon": 2}})
    assert uj["from"] == {"place": "Andrássy út, Budapest"} and "házszám" in megj[0]
    uj, megj = H.elokeszit("situation_brief", {"area": {"place": "Strait of Hormuz"}})
    assert uj == {"area": {"place": "Strait of Hormuz"}} and megj == []


def test_a_legvonal_es_a_megjegyzes_a_valasz_vegere_kerul():
    sc = {"mode": "drive", "from": {"label": "47.4300, 19.1900", "lat": 47.43, "lon": 19.19},
          "to": {"label": "Képviselői irodaház", "lat": 47.5122, "lon": 19.0473}, "distance_m": 17000}
    ki = H.kiegeszit("plan_route", sc, "Drive from … : 17.0 km, about 25 minutes.", ["M1"])
    assert ki.startswith("Drive from") and "Légvonalban: 14.1 km" in ki and ki.endswith("M1")
    assert H.kiegeszit("get_weather", {}, "szöveg", []) == "szöveg"
    assert H.legvonal_km({"lat": "x"}, {}) is None


def test_a_foldgomb_hivasa_a_helyvedon_at_megy(monkeypatch):
    import kulso_mcp
    kapott = {}

    async def nyers(nev, eszkoz, parameterek, *, max_kar=0, utomunka=None):
        kapott.update(nev=nev, eszkoz=eszkoz, par=parameterek)
        sc = {"from": {"lat": 47.43, "lon": 19.19}, "to": {"lat": 47.5122, "lon": 19.0473}}
        return utomunka(sc, "Drive: 17.0 km") if utomunka else "nyers"
    monkeypatch.setattr(kulso_mcp, "nyers_hiv", nyers)
    ki = _run(kulso_mcp.hiv("foldgomb", "plan_route", {"from": {"place": "Próba Péter Stny 32"},
                                                       "to": {"place": "Képviselői Irodaház, Budapest"}}))
    assert kapott["par"]["from"] == H.KERULET_PONT and "Légvonalban" in ki and "kerület pontja" in ki
    # a súgó és más szerver érintetlen
    assert _run(kulso_mcp.hiv("foldgomb", kulso_mcp.SUGO, {"nev": "plan_route"})) == "nyers"
    assert _run(kulso_mcp.hiv("medical", "x", {"place": "Próba Péter Stny 32"})) == "nyers"


def test_a_lakcim_nem_megy_webes_keresobe(monkeypatch):
    import server
    from feldwebel import responder
    hivva = []

    async def kereso(q, engine="auto"):
        hivva.append(q)
        return "{}"
    monkeypatch.setattr(server, "_web_search", kereso)

    class Ctx:
        capture_state = {}
        get_db = None
    v = json.loads(_run(responder._execute_tool_nyers("web_search", {"query": "Próba Péter Stny 32"}, Ctx())))
    assert hivva == [] and "foldgomb" in v["error"] and "plan_route" in v["error"]
    _run(responder._execute_tool_nyers("web_search", {"query": "Képviselői Irodaház címe"}, Ctx()))
    assert hivva == ["Képviselői Irodaház címe"]


# ── 2. A SZÁNDÉK: A TÁV A FÖLDGÖMBÖT HOZZA ──────────────────────────────────

@pytest.mark.parametrize("szoveg", [KERDES, "milyen messze van Debrecen?", "hány km Bécs?", "hogy jutok el a Keletibe?",
                                    "mekkora a távolság Pécs és Szeged között?", "gyalog mennyi idő a Parlamentig?"])
def test_a_tav_kerdese_utvonal(szoveg):
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.utvonal_szandek(szoveg)


@pytest.mark.parametrize("szoveg", ["hosszú távon mi lesz a forinttal?", "rövid távra kölcsönöz", "tavasszal megyünk",
                                    "a gyalogság támadott", "eljutott hozzám a levél", "mi a helyzet a forinttal?"])
def test_nem_tav_kerdes_nem_utvonal(szoveg):
    from feldwebel import eszkoz_ut
    assert not eszkoz_ut.utvonal_szandek(szoveg)


from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_tav_kerdes_eloltoti_a_foldgombot_a_plafon_alatt(kor):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(KERDES)
    assert "foldgomb" in _refek(kw)
    elotoltes = [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert "TÁV, ÚTVONAL" in elotoltes and "plan_route" in elotoltes
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


def test_a_tipikus_kor_nem_dragul(kor):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(TIPIKUS["forint"])
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "foldgomb" not in _refek(kw)


# ── 3. A KÖZÖS MEMÓRIA ÍRÁSA ────────────────────────────────────────────────

def _memoria_ctx(tar: dict):
    async def olvas(key=None, category=None, caller=""):
        return json.dumps({"key": key, "value": tar[key]} if key in tar else {"error": f"Key '{key}' not found"})

    async def ir(key, value, category="general", tags="", instance="unknown"):
        tar[key] = value
        return json.dumps({"status": "saved", "key": key})

    class Ctx:
        capture_state = {"_read_memory_func": olvas, "_write_memory_func": ir}
        get_db = None
    return Ctx()


def test_a_feldwebel_ir_a_kozos_memoriaba():
    from feldwebel import responder
    tar = {}
    v = json.loads(_run(responder._execute_tool_nyers(
        "write_memory", {"key": "ugy_44", "value": "Közpénz, minisztériumi táblázat (forrás: …, 12-03)"},
        _memoria_ctx(tar), {"chat_id": "42"})))
    assert v == {"status": "saved", "key": "ugy_44", "ellenorizve": True} and tar["ugy_44"].startswith("Közpénz")


def test_meglevo_kulcsot_csak_kimondva_ir_felul():
    from feldwebel import responder
    tar = {"ugy_44": "régi tény"}
    ctx = _memoria_ctx(tar)
    v = json.loads(_run(responder._execute_tool_nyers("write_memory", {"key": "ugy_44", "value": "új"}, ctx, {})))
    assert "már létezik" in v["error"] and v["meglevo"] == "régi tény" and tar["ugy_44"] == "régi tény"
    v = json.loads(_run(responder._execute_tool_nyers(
        "write_memory", {"key": "ugy_44", "value": "régi tény + új", "felulir": True}, ctx, {})))
    assert v["status"] == "saved" and v["ellenorizve"] and tar["ugy_44"] == "régi tény + új"


def test_ha_a_visszaolvasas_nem_egyezik_nem_mondja_beirtnak():
    from feldwebel import responder
    tar = {}
    ctx = _memoria_ctx(tar)
    iro = ctx.capture_state["_write_memory_func"]

    async def csonkito(key, value, **kw):           # a tár mást őriz meg, mint amit kértünk
        return await iro(key, value[:3], **kw)
    ctx.capture_state["_write_memory_func"] = csonkito
    v = json.loads(_run(responder._execute_tool_nyers("write_memory", {"key": "k", "value": "hosszú tény"}, ctx, {})))
    assert "NEM igazolt" in v["error"] and v["key"] == "k"


def test_hatterkorben_es_ures_ertekkel_nem_ir():
    from feldwebel import responder
    tar = {}
    v = json.loads(_run(responder._execute_tool_nyers("write_memory", {"key": "k", "value": "v"}, _memoria_ctx(tar),
                                                      {"hatter": True})))
    assert "háttérkörben" in v["error"] and tar == {}
    v = json.loads(_run(responder._execute_tool_nyers("write_memory", {"key": "k"}, _memoria_ctx(tar), {})))
    assert v["error"] == "key és value szükséges"


def test_a_write_memory_a_keszletben_halasztva_es_a_memoria_kategoriaban():
    from feldwebel import eszkoz_ut, responder
    assert "write_memory" in {t["function"]["name"] for t in responder.TOOLS}
    assert "write_memory" in eszkoz_ut.KATEGORIAK["memoria"]["eszkozok"]
    assert "write_memory" in eszkoz_ut.REJTETT_KATEGORIAK["tartos_memoria"]["eszkozok"]
    assert "write_memory" not in eszkoz_ut.MAG


@pytest.mark.parametrize("szoveg", ["írd be a memóba", "írd be a memóriába a két új tényt", "jegyezd fel ezt",
                                    "rögzítsd a két tényt"])
def test_a_beiras_szandeka_eloltoti_az_irast(szoveg):
    import memoria_mag
    from feldwebel import eszkoz_ut
    assert memoria_mag.szandek(szoveg)
    assert memoria_mag.kategoriak(szoveg, claude_kor=True, elerheto={"memory", "write_memory"}) == ["tartos_memoria"]
    _, nevek, _ = eszkoz_ut.betolt(["tartos_memoria"], {"memory", "write_memory"}, kesz=set(), elotolt=True)
    assert "write_memory" in nevek
