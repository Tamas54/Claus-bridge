"""OPENUI A KABINBAN (2026-12-02) — a generatív felület: nyelv, tartalék, lábnyom, kapu, Studio-kép, böngészős próba.

Amit ezek a tesztek őriznek:
  1. A NYELV: a Python-port a felsőbb spec-esetekre (atvett/openui/spec_fixtures) és a kabin könyvtárára ugyanazt a fát
     adja, mint a böngésző bundle-je (node-os keresztpróba); a blokk felismerése a szövegben.
  2. EGY FORRÁS: a bundle sémája, a Python-oldal konyvtar.json-ja és a modell útmutatója ugyanabból a könyvtárból van;
     az útmutatóban nincs külső URL; a statikus fájlok fehérlistán, a licenc és az eredet mellettük.
  3. SZÖVEGES TARTALÉK: a Telegram és a többi csatorna sosem kap nyers Lang-ot; táblázat szövegként, diagram helyett a
     számok; az ügynök szövege Telegram-HTML-ben escape-elve (XSS-próba).
  4. LÁBNYOM: az útmutató csak kabinba menő, felületet kívánó körben töltődik (kapcsolóval), a rendszerszöveg és az
     eszközlista bájtra ugyanaz; a tokenhatás mérve (a karcsúsági becslővel).
  5. A GOMB KAPUJA: a generált gomb köre kifelé ható lépést nem futtat — javaslat lesz a munkapadon; olvasás megy;
     az esemény ellenőrzött (méret, mezőnév), és a kabin útján a Kommandant üzeneteként fut.
  6. STUDIO: a jó blokk képpé (PNG + SVG, világos/sötét) és adattá alakul; a szándékosan rossz (kilógó feliratú)
     blokkot a minőségkapu megfogja, egyszer javít; ami így sem jó (egység nélküli diagram), az nem megy át, és a
     válasz kimondja, miért. A Studio-hívás hamis.
  7. BÖNGÉSZŐ (node, build nélkül): a bundle elemez, a rajzoló DOM-ot épít, innerHTML-írás és kép/iframe/szkript nincs,
     a veszélyes link gombja tiltva.
"""
from __future__ import annotations

import asyncio
import html
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import openui_bekotes as B
import openui_lang as L

GYOKER = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = GYOKER / "atvett" / "openui" / "spec_fixtures"

MINTA = '''root = Card([head, kpi, chart, tbl, btns, src, frm, cmp, ido])
head = CardHeader("Havi LLM-költés", "2026. augusztus–november")
kpi = Stack([Stat("November", 41.2, "USD", "+18% okt.", "up"), Stat("Átlag", @Round(@Avg(usd), 1), "USD")], "row")
months = ["aug.", "szept.", "okt.", "nov."]
usd = [28.4, 30.0, 34.9, 41.2]
chart = BarChart(months, [Series("Költés", usd)], "Havi LLM-költés", "USD")
tbl = Table([Col("Hónap", months), Col("Költés", usd, "number", "USD")])
btns = Buttons([Button("Részletek", @ToAssistant("Mutasd részletesen")), Button("Kabin", @OpenUrl("/app/?nezet=utazas"))])
frm = Form("uj", Buttons([Button("Mentés", @ToAssistant("Vedd fel a feladatot"))]), [FormControl("Cím", Input("cim", "pl. számla", "text", {required: true}))])
cmp = CompareTable(["A", "B"], [CompareRow("Ár", [120, 95], "lower", "EUR")], "B")
ido = Timeline([TimelineItem("12-01", "Indult", null, "done"), TimelineItem("12-02", "Kabin", "OpenUI", "current")])
src = TextContent("Forrás: llm_kapu könyvelés, **2026-12-02**", "small")
'''
XSS = '''root = Card([CardHeader("<img src=x onerror=alert(1)>"), t, tbl, Buttons([b1, b2, b3])])
t = TextContent("<script>alert(1)</script> **vastag** `kód`")
tbl = Table([Col("<b>fej</b>", ["<iframe src=//rossz.hu>", "javascript:alert(1)"])])
b1 = Button("Veszélyes link", @OpenUrl("javascript:alert(1)"))
b2 = Button("Külső", @OpenUrl("https://pelda.hu/x"))
b3 = Button("Saját", @OpenUrl("/app/?nezet=gep"))
'''
ROSSZ = '''root = Card([CardHeader("Rossz"), ch, tbl])
ch = BarChart(["Ez egy nagyon hosszú kategórianév, ami kilóg", "Még egy igen-igen hosszú kategórianév", "Harmadik hosszú, hosszú, hosszú név", "Negyedik nagyon hosszú kategória neve itt"], [Series("A", [1, 2, 3, 4])], "Cím", "db")
tbl = Table([Col("Azonosító", ["https://pelda.hu/''' + "x" * 260 + '''"]), Col("Érték", [12], "number")])
'''


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def db(get_db):
    """A kabin tesztjeinek adatbázisa (a test_ui_kabin mintája)."""
    import test_ui_kabin as T
    c = get_db()
    c.executescript(T._TOVABBI_DDL)
    c.commit()
    c.close()
    return get_db


def _valasz(blokk: str, elotte: str = "A novemberi költés 41,2 USD.") -> str:
    return f"{elotte}\n\n```openui\n{blokk}```\n\nMást is mutassak?"


# ══ 1. A NYELV ══════════════════════════════════════════════════════════════════════════════════════════════════

def _osszeg(n):
    """A spec-esetek összegzése (spec_fixtures/README.md): {type, props}, akció: {actions: [{action, args}]}."""
    if isinstance(n, list):
        return [_osszeg(x) for x in n]
    if L._elem(n):
        return {"type": n["typeName"], "props": {p: _osszeg(v) for p, v in n["props"].items() if v is not None}}
    if isinstance(n, dict) and "steps" in n:
        nev = {"continue_conversation": "ToAssistant", "open_url": "OpenUrl"}
        return {"actions": [{"action": nev.get(s["type"], s["type"]),
                             "args": [s.get("message", s.get("url"))] + ([s["context"]] if "context" in s else [])}
                            for s in n["steps"]]}
    if isinstance(n, dict):
        return {k: _osszeg(v) for k, v in n.items()}
    return n


_ESETEK = sorted(p.parent for p in FIXTURES.glob("*/*/input.oui"))


@pytest.mark.parametrize("eset", _ESETEK, ids=[f"{p.parent.name}/{p.name}" for p in _ESETEK])
def test_a_felsobb_spec_esetei_a_python_porton(eset):
    spec = json.loads((FIXTURES / "library.json").read_text(encoding="utf-8"))
    k = L.Konyvtar.sema_bol(spec["schema"], spec.get("root"))
    vart = json.loads((eset / "expected.json").read_text(encoding="utf-8"))
    r = L.elemez((eset / "input.oui").read_text(encoding="utf-8"), k)
    assert (_osszeg(r.gyoker) if r.gyoker else None) == vart.get("root")
    if "unresolved" in vart and not vart.get("errors"):
        assert set(r.feloldatlan) == set(vart["unresolved"])


def test_legalabb_husz_spec_eset_fut():
    assert len(_ESETEK) >= 20


def test_a_blokk_felismerese_es_kinyerese():
    sz = _valasz(MINTA)
    assert B.van_blokk(sz) and not B.van_blokk("sima ```python\nx=1\n``` szöveg")
    bl = L.kinyer(sz)
    assert len(bl) == 1 and bl[0].lezart and bl[0].forras.startswith("root = Card(")
    # lezáratlan (a Telegram 3800 jelnél vágott) blokk is blokk
    vagott = sz[:sz.index("tbl = Table")]
    b2 = L.kinyer(vagott)
    assert len(b2) == 1 and not b2[0].lezart
    r = L.elemez(b2[0].forras)
    assert r.gyoker and r.gyoker["typeName"] == "Card"


def test_a_minta_fa_a_kabin_konyvtaraval():
    r = L.elemez(MINTA)
    assert not [h for h in r.hibak if h["code"] != "no-root"], r.hibak
    gy = r.gyoker["props"]["children"]
    tipusok = [x["typeName"] for x in gy]
    assert tipusok == ["CardHeader", "Stack", "BarChart", "Table", "Buttons", "TextContent", "Form", "CompareTable",
                       "Timeline"]
    assert gy[1]["props"]["children"][1]["props"]["value"] == 33.6          # @Round(@Avg(usd), 1)
    assert gy[2]["props"]["series"][0]["props"]["values"] == [28.4, 30, 34.9, 41.2]
    gomb = gy[4]["props"]["buttons"][0]["props"]
    assert gomb["action"] == {"steps": [{"type": "continue_conversation", "message": "Mutasd részletesen"}]}


# ══ 2. EGY FORRÁS ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_a_konyvtar_a_bundle_es_az_utmutato_egy_forrasbol():
    d = json.loads(L.KONYVTAR_UT.read_text(encoding="utf-8"))
    nevek = set(d["komponensek"])
    assert d["forras"]["commit"].startswith("32062d6") and d["forras"]["licenc"] == "MIT"
    bundle = (GYOKER / "static/app/openui/openui-lang.min.js").read_text(encoding="utf-8")
    assert d["forras"]["commit"][:7] in bundle.splitlines()[0]
    for nev in nevek:                                                  # minden komponens a bundle sémájában
        assert f'"{nev}"' in bundle or f"{nev}:" in bundle, nev
    prompt = B.PROMPT_UT.read_text(encoding="utf-8")
    for nev in nevek:                                                  # és az útmutató aláírásai között
        assert f"\n{nev}(" in prompt, nev
    for tiltott in ("Image", "Iframe", "Query(", "Mutation(", "http://", "https://", "<script"):
        assert tiltott not in prompt, tiltott
    # a pozicionális sorrend a konyvtar.json-ból: a diagram címe és egysége a 3–4. argumentum
    assert d["komponensek"]["BarChart"]["parameterek"][:4] == ["labels", "series", "title", "unit"]


def test_a_statikus_fajlok_feherlistan_licenccel_es_eredettel():
    import ui_kabin
    for nev in ("openui.js", "openui/openui-lang.min.js"):
        assert nev in ui_kabin.FAJLOK and (ui_kabin.STATIC_DIR / nev).is_file()
    lic = (GYOKER / "static/app/openui/LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in lic and "Thesys" in lic
    up = (GYOKER / "static/app/openui/UPSTREAM.md").read_text(encoding="utf-8")
    assert "32062d69950eed7cbd2503781342fba5f7b66976" in up and "MIT" in up and "build.mjs" in up
    # a CSP változatlan: saját szkript, nincs inline, nincs külső kapcsolat
    csp = ui_kabin._BIZTONSAGI_FEJLECEK["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp


def test_a_rajzolo_nem_ir_html_t_es_nem_tolt_kulso_eroforrast():
    js = "\n".join(s for s in (GYOKER / "static/app/openui.js").read_text(encoding="utf-8").splitlines()
                   if not s.lstrip().startswith("//"))                # a megjegyzések nem kód
    for tiltott in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "createElement('img'", "createElement('iframe'", "createElement('script'", "fetch("):
        assert tiltott not in js, tiltott
    app = (GYOKER / "static/app/app.js").read_text(encoding="utf-8")
    assert "openuiHely(kod)" in app and "/api/ui/openui/esemeny" in app


# ══ 3. SZÖVEGES TARTALÉK ═════════════════════════════════════════════════════════════════════════════════════════

def test_a_telegram_sosem_kap_nyers_langot():
    tg = B.tg_tartalek(html.escape(_valasz(MINTA)))
    assert "```" not in tg and "root =" not in tg and "Card(" not in tg
    assert tg.startswith("A novemberi költés 41,2 USD.") and tg.rstrip().endswith("Mást is mutassak?")
    assert "<pre>Hónap" in tg and "28,4" in tg and "41,2" in tg             # táblázat szövegként
    assert "📊 <b>Havi LLM-költés (USD)</b>" in tg                           # diagram helyett a számok
    assert "aug. 28,4 · szept. 30 · okt. 34,9 · nov. 41,2" in tg
    assert "Gombok a kabinban: «Részletek», «Kabin»" in tg and "Űrlap a kabinban (Cím)" in tg
    assert "<b>Ár</b> (EUR): A 120 · B 95 ✓" in tg and "Javasolt: <b>B</b>" in tg
    assert "✓ 12-01 — <b>Indult</b>" in tg and "▶ 12-02 — <b>Kabin</b>: OpenUI" in tg


def test_a_tartalek_escapeli_az_ugynok_szoveget():
    tg = B.tg_tartalek(html.escape(_valasz(XSS)))
    assert "<img" not in tg and "<script" not in tg and "<iframe" not in tg and "<b>fej</b>" not in tg
    assert "&lt;img src=x onerror=alert(1)&gt;" in tg and "&lt;script&gt;" in tg
    sima = B.tartalek(_valasz(XSS))
    assert "```" not in sima and "root =" not in sima


def test_elemezhetetlen_blokkbol_is_csak_utalas():
    tg = B.tg_tartalek("Nézd:\n```openui\nez nem program\n```")
    assert "ez nem program" not in tg and "kabinban" in tg
    assert B.tartalek("nincs blokk") == "nincs blokk" and B.tg_tartalek("<b>x</b>") == "<b>x</b>"


def test_szeles_tablazat_telefonra_soronkent():
    blokk = 'root = Card([Table([Col("Szolgáltató", ["Anthropic", "SiliconFlow"]), Col("Modell", ["claude-sonnet-5-5", "kimi"]), Col("Költés", [31.5, 9.7], "number", "USD")])])'
    sz = B.blokk_szoveg(blokk)
    assert "```" not in sz and "• **Anthropic** — Modell: claude-sonnet-5-5; Költés (USD): 31,5" in sz


def test_a_telegram_kuldes_a_tartalekon_at_megy(monkeypatch):
    import server
    elkuldott = []

    class _V:
        status_code = 200

    class _Kliens:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            elkuldott.append(json["text"])
            return _V()
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _Kliens)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(server, "TELEGRAM_CHAT_ID", "42")
    assert _run(server._telegram_kuld(html.escape(_valasz(MINTA))))
    assert elkuldott and all("```openui" not in d and "root =" not in d for d in elkuldott)
    assert any("<pre>Hónap" in d for d in elkuldott)


def test_a_tobbi_csatorna_is_tartalekot_kap():
    import csatornak
    kuldott = []

    class _Cs:
        def send(self, cimzett, szoveg, conversation_id=""):
            kuldott.append(szoveg)
            return True
    k = csatornak.Kozpont.__new__(csatornak.Kozpont)
    k.csatornak = {"signal": _Cs()}
    k.kuldes_szabad = lambda cs: True
    assert _run(k.kuld("signal", "+36", _valasz(MINTA)))
    assert kuldott and "```" not in "".join(kuldott) and "Hónap" in "".join(kuldott)


# ══ 4. LÁBNYOM ══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_szandek_es_az_elotoltes_feltetele(monkeypatch):
    import kimenet
    assert B.szandek("mutasd táblázatban és diagramon a havi LLM-költést")
    assert B.szandek("vesd össze a három ajánlatot") and B.szandek("kérek egy idővonalat")
    assert not B.szandek("mi a helyzet a forinttal?") and not B.szandek("írj levelet Lacinak")
    kerdes = "mutasd táblázatban a havi költést"
    assert not B.kell_elotoltes(kerdes)                                   # Telegram-kör: nem
    assert not B.kell_elotoltes(kerdes, ["dokumentum"])                    # a „táblázat” szó a dokumentumot is hozza
    assert B.kell_elotoltes("csinálj diasort, benne diagrammal a költésről")   # diasor + diagram: Studio-anyag
    assert B.kell_elotoltes(kerdes, hatter=True)                           # háttérkör (a kabin mutatja)
    k = kimenet.Kimenet("web")
    tok = kimenet.AKTUALIS.set(k)
    try:
        assert B.kell_elotoltes(kerdes)                                    # kabin-kör: igen
        assert not B.kell_elotoltes("mi a helyzet a forinttal?")           # felület nélküli kérés: nem
        monkeypatch.setenv(B.KAPCSOLO, "ki")
        assert not B.kell_elotoltes(kerdes) and B.eszkoz_definiciok() == []
    finally:
        kimenet.AKTUALIS.reset(tok)
    k2 = kimenet.Kimenet("whatsapp")
    tok = kimenet.AKTUALIS.set(k2)
    try:
        monkeypatch.setenv(B.KAPCSOLO, "be")
        assert not B.kell_elotoltes(kerdes)                                # más csatorna: nem
    finally:
        kimenet.AKTUALIS.reset(tok)


def test_a_feladat_ugynok_lapja_csak_feluletes_feladatnal_kapja_az_utmutatot(monkeypatch):
    assert B.toldas("LAP", "minden hétfőn gyűjtsd össze a forint árfolyamát") == "LAP"
    t = B.toldas("LAP", "minden hétfőn táblázatban és diagramon mutasd a heti LLM-költést")
    assert t.startswith("LAP\n\nFELÜLET (OpenUI)") and "BarChart(" in t
    monkeypatch.setenv(B.KAPCSOLO, "ki")
    assert B.toldas("LAP", "táblázatban kérem") == "LAP"
    src = (GYOKER / "feladat_ugynok.py").read_text(encoding="utf-8")
    assert 'toldas(lap, f"{u[\'feladat\']} {bemenet}")' in src


def test_a_rejtett_kategoria_az_utmutatoval():
    from feldwebel import eszkoz_ut
    assert "felulet" in eszkoz_ut.REJTETT_KATEGORIAK and "felulet" not in eszkoz_ut.KATEGORIAK
    szoveg, nevek, kat = eszkoz_ut.betolt(["felulet"], {"felulet_studio"}, elotolt=True)
    assert kat == ["felulet"] and nevek == ["felulet_studio"]
    assert "OpenUI Lang" in szoveg and "BarChart(labels: string[]" in szoveg
    import bizalom
    assert bizalom.osztaly("felulet_studio", {}) == "tervezet"


@pytest.fixture
def feldwebel_kor(tmp_path, monkeypatch):
    """A Feldwebel első kérése hamis kapuval (a test_karcsu mintája) — Telegram- vagy kabin-körként."""
    import test_karcsu as TK
    import feldwebel as fw
    import futar_kliens
    import kimenet
    import llm_kapu
    from feldwebel import BridgeContext, responder
    get_db = TK._db(tmp_path)
    elkapott = []

    async def kapu(payload, purpose=""):
        elkapott.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        return {"model": "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": "Rendben."}}]}, None, []

    async def push(_):
        return None

    async def kulso():
        return TK._kulso_defs()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)

    def futtat(szoveg, kabin=False):
        elkapott.clear()
        tok = kimenet.AKTUALIS.set(kimenet.Kimenet("web")) if kabin else None
        try:
            _run(responder.respond(szoveg, "42"))
        finally:
            if tok is not None:
                kimenet.AKTUALIS.reset(tok)
        kw, _ = llm_kapu.fordit_keres(elkapott[0], modell="claude-haiku-5-5", effort="low", fallbacks=False)
        return elkapott[0], kw
    return futtat, TK


def test_tokenhatas_csak_a_kabin_feluletes_koreben(feldwebel_kor, monkeypatch, capsys):
    """A mérés: a stabil előtag (rendszerszöveg + eszközlista) bájtra ugyanaz; az útmutató és a Studio-eszköz csak a
    kabinba menő, felületet kívánó körben jön (a cache-töréspont mögött). A számot a jelentés idézi."""
    futtat, TK = feldwebel_kor
    kerdes = "mutasd táblázatban és diagramon a havi LLM-költést"
    p_tg, kw_tg = futtat(kerdes)                    # Telegram-kör
    p_al, kw_al = futtat("mi a helyzet a forinttal?", kabin=True)
    p_kb, kw_kb = futtat(kerdes, kabin=True)        # kabin-kör, felületes kérés
    monkeypatch.setenv(B.KAPCSOLO, "ki")
    p_ki, kw_ki = futtat(kerdes, kabin=True)        # ugyanaz kikapcsolva (az előzmény egy körrel hosszabb)
    b_tg, b_kb, b_al, b_ki = (TK.becsles(k) for k in (kw_tg, kw_kb, kw_al, kw_ki))
    assert b_tg["stabil"] == b_kb["stabil"] == b_al["stabil"]
    assert kw_tg["system"] == kw_kb["system"] and json.dumps(kw_tg["tools"]) == json.dumps(kw_kb["tools"])
    assert "felulet_studio" in {t["name"] for t in kw_kb["tools"]}
    van = lambda kw: "OpenUI Lang" in json.dumps(kw["messages"], ensure_ascii=False)   # noqa: E731
    assert van(kw_kb) and not van(kw_tg) and not van(kw_al) and not van(kw_ki)
    utmutato = len(B.utmutato()) / TK.SZOVEG_OSZTO
    eszkoz = len(json.dumps(B.ESZKOZ_DEF["function"], ensure_ascii=False)) / TK.ESZKOZ_OSZTO
    tobblet = b_kb["teljes"] - b_ki["teljes"]
    assert utmutato < tobblet < utmutato + eszkoz + 250, (tobblet, utmutato, eszkoz)
    with capsys.disabled():
        print(f"\n[OpenUI tokenhatás, becslő: {TK.SZOVEG_OSZTO} jel/token] útmutató {len(B.utmutato())} jel ≈ "
              f"{utmutato:.0f} token, Studio-eszköz ≈ {eszkoz:.0f} token; a kabin felületes köre +{tobblet} "
              f"({b_ki['teljes']} → {b_kb['teljes']}); Telegram-kör {b_tg['teljes']} (nincs többlet); "
              f"stabil előtag {b_kb['stabil']} minden körben")


# ══ 5. A GOMB KAPUJA ════════════════════════════════════════════════════════════════════════════════════════════

def test_az_esemeny_ellenorzese_es_szovege():
    ok, h = B.esemeny_ellenoriz({"gomb": "Mentés", "uzenet": "Vedd fel a feladatot", "urlap": {"cim": "Számla\nbefizetés"},
                                 "blokk": "1a2b3c4d", "ugynok": "feldwebel"})
    assert h == "" and ok["urlap"] == {"cim": "Számla befizetés"}
    assert B.esemeny_szoveg(ok["gomb"], ok["uzenet"], ok["urlap"], ok["blokk"]) == (
        "[Felület · «Mentés» · ou:1a2b3c4d]\nVedd fel a feladatot\nŰrlap:\n- cim: Számla befizetés")
    for rossz in ({"gomb": ""}, {"gomb": "x" * 200}, {"gomb": "a", "uzenet": "x" * 3000},
                  {"gomb": "a", "urlap": {"<script>": "x"}}, {"gomb": "a", "urlap": {f"m{i}": "x" for i in range(40)}}, None):
        assert B.esemeny_ellenoriz(rossz)[0] is None, rossz
    assert B.esemeny_ellenoriz({"gomb": "a", "blokk": "<img>"})[0]["blokk"] == ""


def test_a_gomb_kore_kifele_csak_javaslat(get_db):
    import bizalom
    from feldwebel import BridgeContext, responder
    kuldve = []

    async def push(_):
        return None
    ctx = BridgeContext(telegram_push=push, get_db=get_db, llm_chat=None)

    async def _nyers(name, args, ctx_, kor=None, **kw):
        kuldve.append(name)
        return '{"ok": true}'
    orig = responder._execute_tool_nyers
    responder._execute_tool_nyers = _nyers
    try:
        async def kor():
            B.FELULET_KOR.set({"gomb": "Küldd el"})
            a = await responder._execute_tool("send_email", {"to": "anna@pelda.hu", "subject": "x", "body": "y"}, ctx,
                                              {"chat_id": "42", "text": "x"})
            b = await responder._execute_tool("web_search", {"query": "forint"}, ctx, {"chat_id": "42", "text": "x"})
            return a, b
        a, b = _run(kor())
    finally:
        responder._execute_tool_nyers = orig
    v = json.loads(a)
    assert v["status"] == "jovahagyasra_var" and v["draft_id"] and "send_email" not in kuldve
    assert kuldve == ["web_search"]                                   # az olvasás megy
    c = get_db()
    try:
        sor = c.execute("SELECT kind, status, payload_json FROM action_drafts WHERE id = ?", (v["draft_id"],)).fetchone()
    finally:
        c.close()
    assert sor["kind"] == bizalom.KIND and sor["status"] == "pending"
    assert json.loads(sor["payload_json"])["args"]["to"] == "anna@pelda.hu"
    # a gomb körén kívül a kapu semmit nem változtat
    assert _run(B.kapu_elott("send_email", {"to": "x@y.hu"}, ctx, {})) is None


def test_a_kabin_esemeny_utja_a_kapuval(db):
    import test_ui_kabin as T
    import ui_kabin as ui
    latott = {}

    async def asszisztens(szoveg, k, csatorna):
        latott["szoveg"], latott["jel"] = szoveg, B.FELULET_KOR.get()
        k.tetelek.append({"ido": "2026-12-02T12:00:00+00:00", "html": "<b>FELDWEBEL</b>\n\nRendben."})
    app, _ = T._app(db, asszisztens=asszisztens)

    async def menet():
        r0 = await T._keres(app, "POST", "/api/ui/openui/esemeny", suti=False, json={"gomb": "x"})
        r = await T._keres(app, "POST", "/api/ui/openui/esemeny",
                           json={"gomb": "Mentés", "uzenet": "Vedd fel", "urlap": {"cim": "Számla"},
                                 "blokk": "1a2b3c4d", "ugynok": "feldwebel"})
        j = r.json()
        await ui._KOROK[j["kor_id"]]["task"]
        r2 = await T._keres(app, "GET", f"/api/ui/chat/{j['kor_id']}")
        r3 = await T._keres(app, "POST", "/api/ui/openui/esemeny", json={"gomb": "x", "ugynok": "faber"})
        return r0, r, r2, r3
    r0, r, r2, r3 = _run(menet())
    assert r0.status_code == 401
    assert r.status_code == 200 and r.json()["szoveg"].startswith("[Felület · «Mentés» · ou:1a2b3c4d]")
    assert latott["szoveg"].endswith("- cim: Számla") and latott["jel"] == {"gomb": "Mentés", "blokk": "1a2b3c4d"}
    assert r2.json()["allapot"] == "kesz" and r2.json()["valaszok"][0]["szoveg"] == "Rendben."
    assert r3.status_code == 400
    assert B.FELULET_KOR.get() is None                               # a jel csak a kör kontextusában él


# ══ 6. STUDIO ═══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_jo_blokk_kepe_es_adata_mindket_temaban():
    import openui_kep as K
    for tema in ("vilagos", "sotet"):
        e = K.export(MINTA, tema)
        assert e["ok"], e["minoseg"]
        assert e["png"][:8] == b"\x89PNG\r\n\x1a\n" and len(e["png"]) > 20_000 and e["meret"][0] == 2000
        assert e["svg"].lstrip().startswith("<?xml") and "<svg" in e["svg"] and "<script" not in e["svg"]
        assert set(e["minoseg"]["kihagyva"]) == {"Buttons", "Form"}
    diag = next(a for a in e["adat"] if a["fajta"] == "BarChart")
    assert diag["kategoriak"] == ["aug.", "szept.", "okt.", "nov."] and diag["egyseg"] == "USD"
    assert diag["sorozatok"][0]["ertekek"] == [28.4, 30, 34.9, 41.2]
    tabla = next(a for a in e["adat"] if a["fajta"] == "Table")
    assert tabla["fejlec"] == ["Hónap", "Költés"] and tabla["sorok"][3] == ["nov.", 41.2]


def test_a_kilogo_feliratu_blokkot_a_kapu_megfogja_es_javitja():
    import openui_kep as K
    e0 = K.export(ROSSZ, javit=False)
    assert not e0["ok"]
    assert any(h.startswith("kilógó vagy levágott felirat") for h in e0["minoseg"]["hibak"])
    assert "egymásra csúszó tengelyfeliratok" in e0["minoseg"]["hibak"]
    e1 = K.export(ROSSZ)
    assert e1["ok"], e1["minoseg"]
    assert "tengelyfeliratok döntve és tördelve" in e1["minoseg"]["javitva"]
    assert "táblázatcellák tördelve" in e1["minoseg"]["javitva"]


def test_ami_javitva_sem_jo_az_nem_megy_at_es_kimondja():
    import openui_kep as K
    e = K.export('root = Card([BarChart(["a", "b"], [Series("x", [1, 2])])])')
    assert not e["ok"]
    assert "a diagramnak nincs egysége (BarChart)" in e["minoseg"]["hibak"]
    assert K.kontraszt("#ffffff", "#ffffff") == 1.0 and K.kontraszt("#000000", "#ffffff") > 20


def test_a_studio_hivas_hamis_kapuval(monkeypatch):
    import melleklet
    feltolt = []

    async def studioba(raw, nev):
        feltolt.append((nev, raw[:8]))
        return {"file_id": f"f{len(feltolt)}", "edit_url": f"https://studio.pelda/edit/f{len(feltolt)}"}
    monkeypatch.setattr(melleklet, "studioba", studioba)
    v = json.loads(_run(B.hiv({"lang": _valasz(MINTA), "nev": "LLM koltes"})))
    assert v["ok"] and v["file_id"] == "f1" and v["svg_file_id"] == "f2" and v["edit_url"].startswith("https://")
    assert [n for n, _ in feltolt] == ["LLM_koltes.png", "LLM_koltes.svg"] and feltolt[0][1] == b"\x89PNG\r\n\x1a\n"
    feltolt.clear()
    rossz = json.loads(_run(B.hiv({"lang": 'root = Card([LineChart(["a"], [Series("x", [1])])])'})))
    assert "error" in rossz and "minőségkapu" in rossz["error"] and not feltolt
    assert "error" in json.loads(_run(B.hiv({"lang": " "})))

    async def nincs(raw, nev):
        return None
    monkeypatch.setattr(melleklet, "studioba", nincs)
    v = json.loads(_run(B.hiv({"lang": MINTA})))
    assert "Studio most nem érhető el" in v["error"]


def test_a_kabin_studio_gombja(db, monkeypatch):
    import melleklet
    import test_ui_kabin as T

    async def studioba(raw, nev):
        return {"file_id": "f9", "edit_url": "https://studio.pelda/edit/f9"}
    monkeypatch.setattr(melleklet, "studioba", studioba)
    app, _ = T._app(db)

    async def menet():
        jo = await T._keres(app, "POST", "/api/ui/openui/studio", json={"forras": MINTA, "tema": "sotet"})
        rossz = await T._keres(app, "POST", "/api/ui/openui/studio",
                               json={"forras": 'root = Card([BarChart(["a"], [Series("x", [1])])])'})
        return jo, rossz
    jo, rossz = _run(menet())
    assert jo.status_code == 200 and jo.json()["edit_url"] == "https://studio.pelda/edit/f9"
    assert rossz.status_code == 422 and rossz.json()["minoseg"]["hibak"]


# ══ 7. BÖNGÉSZŐ (node, build nélkül) ═════════════════════════════════════════════════════════════════════════════

def _node(tmp_path, bemenet: dict) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("nincs node a gépen: a JS-próba kimarad (a Python-oldal teljes)")
    r = subprocess.run([node, str(GYOKER / "tests/js/openui_proba.mjs"), str(tmp_path / "munka")],
                       input=json.dumps(bemenet), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_a_bundle_es_a_python_port_ugyanazt_a_fat_adja(tmp_path):
    programok = {"minta": MINTA, "xss": XSS, "rossz": ROSSZ,
                 "kifejezes": 'root = Card([TextContent("Össz: " + @Sum(rows.n) + " db"), Table([Col("n", @Sort(rows, "n", "desc").n, "number")])])\nrows = [{n: 3}, {n: 10}, {n: 2}]'}
    ki = _node(tmp_path, {"programok": programok})

    def nullak_nelkul(v):           # a kifejezett `null` argumentum a böngészőben null prop, a portban hiányzó: egyenértékű
        if isinstance(v, list):
            return [nullak_nelkul(x) for x in v]
        if isinstance(v, dict):
            return {k: nullak_nelkul(x) for k, x in v.items() if not (x is None and k not in ("type",))}
        return v
    for nev, forras in programok.items():
        assert nullak_nelkul(ki["fak"][nev]["gyoker"]) == nullak_nelkul(L.elemez(forras).gyoker), nev
    assert set(ki["sema_komponensek"]) == set(L.kabin_konyvtar().komponensek)


def test_a_rajzolo_dom_ja_xss_probaval(tmp_path):
    ki = _node(tmp_path, {"xss": XSS})
    d = ki["dom"]
    assert d["htmlIras"] == []                                         # semmi innerHTML
    assert not {"SCRIPT", "IMG", "IFRAME", "OBJECT", "EMBED", "A"} & set(d["elemek"])
    szoveg = "".join(d["szovegek"])
    assert "<img src=x onerror=alert(1)>" in szoveg and "<script>alert(1)</script>" in szoveg   # adatként, szövegként
    assert "<iframe src=//rossz.hu>" in szoveg
    assert "Külső ↗ pelda.hu" in szoveg and "Saját →" in szoveg      # kifelé jelölve, a saját út nyíllal
    assert not any(k in ("href", "src", "onerror", "onclick") for _t, k, _v in d["attr"])
    assert re.fullmatch(r"[0-9a-f]{8}", ki["blokkId"])
