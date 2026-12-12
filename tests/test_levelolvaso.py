"""A Gmail-keresés a levél TELJES szövegét hozza, nem a kivonatát — 2026-12-08 (Faber #35).

A hiba: a Feldwebel egy tévés producerlevélből (adásnap, témák, érkezés, taxi) csak az első témát látta. A
`gmail_search` → `server.capture_inbox` a levelet teljes alakban letöltötte, de csak a Gmail ~200 jeles kivonatát
(`snippet`) adta tovább; a többi téma és a logisztika a kivonaton túl volt.

Amit ezek a tesztek őriznek:
  1. `torzs`-szal a `capture_inbox` minden levél TELJES szövegét adja (`body`), és a beérkezés idejét (`erkezett_utc`);
  2. `torzs` nélkül a válasz a régi (kivonat) — a web-Claus és a többi hívó nem kap mást;
  3. a csak HTML-es levél szövege címkék nélkül jön; a túl hosszú levél vágása kimondva;
  4. a Feldwebel `gmail_search`-e a teljes szöveget kéri, és a levelet hozó kör innentől csak Claude-dal megy.
A levelek kitaláltak (feladó, tárgy, tartalom); hálózat nincs: a Gmail-szolgáltatás és a modell hamis.
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import feldwebel
import levelolvaso as L
import server
from feldwebel import BridgeContext
from feldwebel import responder
from feldwebel.history import ensure_history_table

CHAT = "35"
FELADO = "Minta Producer <producer@example.com>"
TARGY = "Holnapi élő adás — vendégfelkérés részletei"
LEVEL = ("Kedves Tamás!\n\nKöszönjük, hogy holnap a vendégünk leszel a délutáni élő műsorban (2026. december 9., "
         "13:00–14:00).\n\nA témák:\n"
         "1. A balti tengeri átkelők körüli vita és a francia cáfolat\n"
         "2. Az uniós költségvetési tárgyalások állása\n"
         "3. A forint árfolyama és a kamatdöntés\n"
         "4. A karácsonyi kiskereskedelmi forgalom\n\n"
         "Logisztika: kérlek, 12:15-re érkezz a stúdióba (a portán a nevedet kell mondani). A taxit 11:30-ra küldjük "
         "a címedre, a sofőr hívni fog.\n\nÜdvözlettel:\nMinta Producer")
#: a Gmail-kivonat (~200 jel): pontosan így jött — az első téma után véget ér
KIVONAT = LEVEL[:LEVEL.index("\n2. ")].replace("\n", " ")
#: 2026-12-08 18:24 UTC ezredmásodpercben, ahogy a Gmail `internalDate`-je adja (szövegként)
ERKEZETT_MS = str(int(datetime(2026, 12, 8, 18, 24, tzinfo=timezone.utc).timestamp() * 1000))


def _b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode()


def _gmail(payload: dict | None = None, snippet: str = KIVONAT) -> MagicMock:
    """Hamis Gmail: egy találat, a megadott törzzsel (alapból: text/plain + text/html, mint a valódi leveleknél)."""
    payload = payload or {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": _b64(LEVEL)}},
        {"mimeType": "text/html", "body": {"data": _b64("<div>" + LEVEL.replace("\n", "<br>") + "</div>")}}]}
    payload.setdefault("headers", [{"name": "From", "value": FELADO}, {"name": "Subject", "value": TARGY},
                                   {"name": "Date", "value": "Tue, 8 Dec 2026 19:24:00 +0100"}])
    svc = MagicMock()
    uz = svc.users.return_value.messages.return_value
    uz.list.return_value.execute.return_value = {"messages": [{"id": "lev-1"}]}
    uz.get.return_value.execute.return_value = {"id": "lev-1", "snippet": snippet, "internalDate": ERKEZETT_MS,
                                                "payload": payload}
    return svc


@pytest.fixture
def gmail(monkeypatch):
    """A `server.capture_inbox` egy hamis Gmail-szolgáltatáson (a jogosultság-ellenőrzés kikapcsolva)."""
    monkeypatch.setattr(server, "_enforce", lambda *a, **k: None)

    def beallit(svc: MagicMock | None = None) -> MagicMock:
        svc = svc or _gmail()
        monkeypatch.setitem(server._capture_state, "gmail_service", svc)
        return svc
    return beallit


def _inbox(**kw) -> dict:
    return json.loads(asyncio.run(server.capture_inbox(**kw)))


# ── 1–2. A capture_inbox: torzs-szal a teljes levél, nélküle a régi válasz ────────────────────────────────────────

def test_torzzsel_a_teljes_level_jon_nem_a_kivonat(gmail):
    gmail()
    m = _inbox(query="from:producer@example.com", torzs=L.TORZS_MAX_KAR)["messages"][0]
    # a hiba ellenkezője: a kivonatban csak az első téma van, a válaszban MIND, a logisztikával együtt
    assert "2. Az uniós" not in KIVONAT and "taxit" not in KIVONAT
    for resz in ("1. A balti", "2. Az uniós", "3. A forint", "4. A karácsonyi", "12:15-re érkezz", "taxit 11:30-ra"):
        assert resz in m["body"], resz
    assert m["body"] == LEVEL                      # a text/plain rész, szó szerint (sortörésekkel)
    assert m["erkezett_utc"] == "2026-12-08 18:24 UTC"
    assert "snippet" not in m and "body_levagva" not in m
    assert m["subject"] == TARGY and m["from_email"] == "producer@example.com" and m["id"] == "lev-1"


def test_torzs_nelkul_a_valasz_valtozatlan(gmail):
    gmail()
    m = _inbox(query="from:producer@example.com")["messages"][0]
    assert m["snippet"] == KIVONAT
    assert "body" not in m and "erkezett_utc" not in m


# ── 3. HTML-levél és túl hosszú levél ──────────────────────────────────────────────────────────────────────────

def test_csak_html_level_szovege_cimkek_nelkul(gmail):
    html = "<html><body><p>A taxi <b>11:30</b>-kor indul.</p><p>Érkezés: 12:15 &amp; portán bejelentkezés.</p></body></html>"
    gmail(_gmail({"mimeType": "text/html", "parts": [{"mimeType": "text/html", "body": {"data": _b64(html)}}]},
                 snippet="A taxi 11:30-kor indul."))
    body = _inbox(query="x", torzs=L.TORZS_MAX_KAR)["messages"][0]["body"]
    assert "<" not in body and "&amp;" not in body
    assert "A taxi 11:30 -kor indul." in body and "Érkezés: 12:15 & portán bejelentkezés." in body


def test_hosszu_level_vagasa_kimondva(gmail):
    gmail()
    m = _inbox(query="x", torzs=100)["messages"][0]
    assert m["body"] == LEVEL[:100]
    assert m["body_hossz"] == len(LEVEL) and m["body_levagva"] == f"a levél {len(LEVEL)} karakter, itt az első 100"


@pytest.mark.parametrize("ertek, varhato", [
    (ERKEZETT_MS, "2026-12-08 18:24 UTC"), (int(ERKEZETT_MS), "2026-12-08 18:24 UTC"),
    (None, None), ("", None), ("nem-szam", None), ("0", None)])
def test_erkezett_utc(ertek, varhato):
    assert L.erkezett_utc(ertek) == varhato


def test_torzs_mezok_ures_szovegnel_sem_dob():
    assert L.torzs_mezok(None, "nem-szam") == {"body": ""}


# ── 4. A Feldwebel: a teljes szöveget kéri, és a levelet hozó kör csak Claude-dal megy ───────────────────────────

@pytest.mark.parametrize("nev, eredmeny, varhato", [
    ("gmail_search", json.dumps({"count": 1, "messages": [{"id": "a", "body": "x"}]}), True),
    ("gmail_search", json.dumps({"count": 0, "messages": []}), False),
    ("gmail_search", json.dumps({"error": "Gmail not initialized."}), False),
    ("gmail_search", "nem json, de \"messages\" van benne", False),
    ("web_search", json.dumps({"messages": [{"id": "a"}]}), False),
    ("gmail_search", None, False)])
def test_tartalom(nev, eredmeny, varhato):
    assert L.tartalom(nev, eredmeny) is varhato


@pytest.fixture
def fw(monkeypatch, get_db, gmail):
    """Feldwebel-környezet: a valódi `capture_inbox` a hamis Gmailen, a hívásai naplózva; Telegram hamis."""
    import bizalom
    import nyom
    import pgtar
    monkeypatch.delenv("BIZALOM_MOD", raising=False)
    monkeypatch.setattr(bizalom, "_MEM_TAR", bizalom.MemSzabalyTar())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    ensure_history_table(get_db)
    gmail()
    hivasok: list[dict] = []

    async def inbox(**kw):
        hivasok.append(kw)
        return await server.capture_inbox(**kw)

    async def push(*a, **k):
        pass
    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={"_capture_inbox_func": inbox})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    return ctx, hivasok


def test_feldwebel_gmail_search_a_teljes_szoveget_keri(fw):
    ctx, hivasok = fw
    ki = json.loads(asyncio.run(responder._execute_tool("gmail_search", {"query": "from:producer@example.com"}, ctx,
                                                        kor={"chat_id": CHAT, "text": "mit írt a producer?"})))
    assert hivasok[0]["torzs"] == L.TORZS_MAX_KAR and hivasok[0]["caller"] == "feldwebel"
    assert ki["messages"][0]["body"] == LEVEL


class _Modell:
    """A Feldwebel modellje: előre megírt körök; megjegyzi, mit kapott, és hogy a kör csak-Claude volt-e."""

    def __init__(self, korok):
        self.korok, self.kapott, self.csak_claude = list(korok), [], []

    async def __call__(self, ctx, model_id, messages, **kw):
        self.kapott.append(json.loads(json.dumps(messages, ensure_ascii=False, default=str)))
        self.csak_claude.append(bool(kw.get("csak_claude")))
        k = self.korok.pop(0)
        if isinstance(k, str):
            return {"model": "claude-sonnet-5-5", "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": k}}]}
        return {"model": "claude-sonnet-5-5", "choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": "", "tool_calls": [
                {"id": f"t{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
                for i, (n, a) in enumerate(k)]}}]}


def test_a_feldwebel_kore_a_teljes_levelet_latja_es_csak_claude_dal_megy(fw, monkeypatch):
    async def ures():
        return []
    monkeypatch.setattr(responder, "_kulso_eszkozok", ures)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    modell = _Modell([[("gmail_search", {"query": "from:producer@example.com"})],
                      "Holnap 13–14 között élő adás, négy témával; 12:15-re kell érni, a taxi 11:30-kor jön."])
    monkeypatch.setattr(responder, "_call_deepseek", modell)
    asyncio.run(responder.respond("Mit írt a producer a holnapi adásról? Mik a témák, és mikor jön a taxi?", CHAT))
    # a levél a modellhez adatblokkban, TELJES szöveggel ment: minden téma és a logisztika látszik
    level = [m for m in modell.kapott[1] if m.get("tool_call_id") == "t0"][0]["content"]
    assert level.startswith('<kulso_adat forras="gmail_search">')
    for resz in ("4. A karácsonyi", "12:15-re érkezz", "taxit 11:30-ra", "2026-12-08 18:24 UTC"):
        assert resz in level, resz
    # a levélszöveg személyes adat: a levelet hozó eszközkör után a kör csak Claude-dal megy (kínai modell nem kapja)
    assert modell.csak_claude == [False, True]


# ── 5. EGY levél egészben (12-08 este): „ha érdekes, egészben olvassa” — a valódi producerlevél 17 606 karakter volt ──
#: a 12-08-i producerlevél hossza: a kereső (8000) és a régi gmail_level (8000, némán) is csonkolta
VALODI_HOSSZ = 17_606
HOSSZU = (LEVEL + "\n\n" + "3. téma háttere: " + "x" * VALODI_HOSSZ)[:VALODI_HOSSZ - 10] + "\nVÉGE-TÉMA"


def test_egy_level_egeszben_a_message_id_vel(gmail):
    gmail(_gmail({"mimeType": "text/plain", "body": {"data": _b64(HOSSZU)}}))
    m = _inbox(message_id="lev-1")["messages"][0]
    assert len(HOSSZU) == VALODI_HOSSZ
    assert m["body"] == HOSSZU and m["body"].endswith("VÉGE-TÉMA")     # a levél vége is megvan
    assert m["body_hossz"] == VALODI_HOSSZ and "kovetkezo_tol" not in m
    assert m["erkezett_utc"] == "2026-12-08 18:24 UTC" and m["subject"] == TARGY and m["id"] == "lev-1"


def test_egy_level_lapozva_nema_vagas_nelkul(gmail, monkeypatch):
    gmail()
    monkeypatch.setattr(L, "LAP_KAR", 100)
    m1 = _inbox(message_id="lev-1")["messages"][0]
    assert m1["body"] == LEVEL[:100] and m1["kovetkezo_tol"] == 100 and m1["body_hossz"] == len(LEVEL)
    assert m1["body_folytatas"] == f"a levél {len(LEVEL)} karakter, ez a 1–100. karakter; a folytatás: tol=100"
    reszek, tol = [m1["body"]], m1["kovetkezo_tol"]
    while tol:
        m = _inbox(message_id="lev-1", tol=tol)["messages"][0]
        reszek.append(m["body"])
        tol = m.get("kovetkezo_tol")
    assert "".join(reszek) == LEVEL                                  # a lapok együtt pontosan a levél


def test_a_vagott_keresosor_megmondja_hogyan_jon_egeszben(gmail):
    gmail()
    m = _inbox(query="x", torzs=100)["messages"][0]
    assert 'message_id="lev-1"' in m["teljes_szoveg"]


@pytest.mark.parametrize("tol, body, kov", [(0, "abcdef", None), (4, "ef", None), (99, "", None), ("x", "abcdef", None),
                                            (-3, "abcdef", None)])
def test_lap_szelei(tol, body, kov):
    d = L.lap("abcdef", tol, 10)
    assert d["body"] == body and d["body_hossz"] == 6 and d.get("kovetkezo_tol") == kov


def test_feldwebel_egy_levelet_egeszben_ker(fw, gmail):
    ctx, hivasok = fw
    gmail(_gmail({"mimeType": "text/plain", "body": {"data": _b64(HOSSZU)}}))
    ki = json.loads(asyncio.run(responder._execute_tool("gmail_search", {"message_id": "lev-1"}, ctx,
                                                        kor={"chat_id": CHAT, "text": "kérek felkészítő anyagot"})))
    assert hivasok[-1]["message_id"] == "lev-1" and hivasok[-1]["caller"] == "feldwebel"
    assert ki["messages"][0]["body"] == HOSSZU
    assert L.tartalom("gmail_search", json.dumps(ki))                 # a kör védett: csak Claude-dal megy tovább


def test_az_ugynokok_gmail_level_je_egeszben_hozza():
    """nachtschicht.BridgeForras.level (a feladat-ügynök, a Nachtschicht és az előkészítés gmail_level-je): a régi
    8000-es néma vágás helyett egészben, lapozva."""
    import nachtschicht
    svc = _gmail({"mimeType": "text/plain", "body": {"data": _b64(HOSSZU)}})

    class Ctx:
        capture_state = {"gmail_service": svc}
    d = asyncio.run(nachtschicht.BridgeForras(Ctx(), None).level("lev-1"))
    assert d["body"] == HOSSZU and d["body_hossz"] == VALODI_HOSSZ and "kovetkezo_tol" not in d
    d2 = asyncio.run(nachtschicht.BridgeForras(Ctx(), None).level("lev-1", 17_000))
    assert d2["body"] == HOSSZU[17_000:] and d2["body_tol"] == 17_000


# ── 6. Néma kivonat sehol (12-12, Faber #44): ugyanaz a producerlevél újra „csak ~300 karakteres snippet” volt ────────
#
# A hívó (a #44 kérelme) azt kérte: legyen teljes-törzs mód, és ha a szöveg csonka, az mondja ki. A levél kitalált, de
# a szerkezete a valódié: Outlook-levél (multipart/mixed → multipart/alternative + csatolmány), a témalista a
# kivonaton túl folytatódik, alatta beérkezés és taxi, legalul az idézett előzmény.
TEMAK = ("1. Franciaország cáfolja egy balti blokád hírét", "2. A litván kormányrendelet a határátkelőkről",
         "3. Ukrán törvényjavaslat a mozgósításról", "4. Uniós költségvetési vita", "5. Kamatdöntés és forint",
         "6. Karácsonyi kiskereskedelmi forgalom")
LANC = ("261209 Lánc Minta Vendég, Próba Elemző\n" + "\n".join(TEMAK) + "\n\n"
        "Beérkezés: 12:20-ra a stúdióba, a portán a nevedet kell mondani.\n"
        "Taxi: 11:35-kor indul a címedről, a sofőr hívni fog.\n\nÜdv:\nMinta Szerkesztő\n\n"
        "________________________________\n"
        "From: Minta Vendég <vendeg@example.com>\n"
        "Sent: Monday, 07 December 2026 20:11\n"
        "To: Minta Szerkesztő <szerkeszto@example.com>\n"
        "Subject: RE: 1209 Lánc\n\n"
        "Köszönöm, ott leszek. A korábbi témákat átnéztem.\n")
#: a Gmail-kivonat: az első téma közepén ér véget (ahogy a #44 jelentette)
LANC_KIVONAT = "261209 Lánc Minta Vendég, Próba Elemző 1. Franciaország cáfolja egy balti blokád"
VONAL = "________________________________"


def _lanc_payload(szoveg: str = LANC) -> dict:
    return {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": _b64(szoveg)}},
            {"mimeType": "text/html", "body": {"data": _b64("<div>" + szoveg.replace("\n", "<br>") + "</div>")}}]},
        {"mimeType": "application/pdf", "filename": "forgatokonyv.pdf", "body": {"attachmentId": "att-1", "size": 900}}]}


def test_a_44_es_level_minden_temaja_latszik_egeszben(gmail):
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    assert "2. A litván" not in LANC_KIVONAT and "Taxi" not in LANC_KIVONAT      # a hiba: a kivonat az első témánál vág
    m = _inbox(message_id="lev-1")["messages"][0]
    for resz in TEMAK + ("Beérkezés: 12:20", "Taxi: 11:35"):
        assert resz in m["body"], resz
    assert m["body"] == LANC.strip() and m["body_hossz"] == len(LANC.strip())
    assert "body_levagva" not in m and "body_forras" not in m and "idezet_levagva" not in m   # teljes, text/plain
    assert m["attachments"][0]["filename"] == "forgatokonyv.pdf"
    # a válasz megmondja, hogy az idézett előzmény is benne van, és hogyan marad ki (a sémában ez nincs: plafon)
    n = len(LANC.strip()) - len(LANC[:LANC.index(VONAL)].strip())
    assert m["idezet"] == (f"a levélben a szál idézett előzménye is benne van ({n} karakter); "
                           "nélküle: idezet_nelkul=true")


def test_a_44_es_level_a_keresesben_is_minden_temaval(gmail):
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    m = _inbox(query="subject:Lánc", torzs=L.TORZS_MAX_KAR)["messages"][0]
    for resz in TEMAK + ("Beérkezés: 12:20", "Taxi: 11:35"):
        assert resz in m["body"], resz
    assert "idezet" not in m                                         # a keresés sorai nem hízhatnak levelenként


def test_kivonatos_kereses_kimondja_hogy_csonka_es_hogyan_jon_egeszben(gmail):
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    m = _inbox(query="subject:Lánc")["messages"][0]
    assert m["snippet"] == LANC_KIVONAT and "body" not in m          # a kivonatos mód kivonatot ad, nem törzset
    assert m["body_hossz"] == len(LANC.strip())
    assert m["snippet_levagva"] == f"ez a Gmail kivonata ({len(LANC_KIVONAT)} jel), a levél {len(LANC.strip())} karakter"
    assert 'message_id="lev-1"' in m["teljes_szoveg"]


def test_rovid_levelnel_a_kivonat_a_teljes_level_nincs_jelzes(gmail):
    rovid = "Holnap 10-kor jó?\nÜdv, M."
    gmail(_gmail({"mimeType": "text/plain", "body": {"data": _b64(rovid)}}, snippet="Holnap 10-kor jó? Üdv, M."))
    m = _inbox(query="x")["messages"][0]
    assert not {"snippet_levagva", "body_hossz", "teljes_szoveg"} & set(m)


@pytest.mark.parametrize("mod", ["egy", "kereses"])
def test_ha_a_szoveg_nem_nyerheto_ki_a_kivonat_jelolve_jon(gmail, mod):
    """A régi néma út: nincs text/plain vagy HTML rész (pl. a szöveg csak csatolmányban) → a body a kivonat, de most
    kimondva, hogy csak kivonat."""
    csak_csatolmany = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "application/pdf", "filename": "temak.pdf", "body": {"attachmentId": "att-9", "size": 5000}}]}
    gmail(_gmail(csak_csatolmany, snippet=LANC_KIVONAT))
    m = (_inbox(message_id="lev-1") if mod == "egy" else _inbox(query="x", torzs=L.TORZS_MAX_KAR))["messages"][0]
    assert m["body"] == LANC_KIVONAT
    assert m["body_forras"] == "kivonat" and "csak a Gmail ~200 jeles kivonata" in m["body_levagva"]
    k = _inbox(query="x")["messages"][0]                               # a kivonatos mód is kimondja
    assert k["snippet_levagva"] == "a levél szövege nem volt kinyerhető: ez csak a Gmail kivonata"


def test_csak_html_level_forrasa_jelolve(gmail):
    gmail(_gmail({"mimeType": "text/html", "body": {"data": _b64("<p>A taxi 11:35-kor indul.</p>")}}, snippet="A taxi"))
    m = _inbox(message_id="lev-1")["messages"][0]
    assert m["body"] == "A taxi 11:35-kor indul." and m["body_forras"] == "html" and "body_levagva" not in m


# ── 7. A szál idézett része nélkül (kérésre, kimondva) ──────────────────────────────────────────────────────────────

def test_idezet_nelkul_az_elozmeny_kimarad_es_kimondja(gmail):
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    m = _inbox(message_id="lev-1", idezet_nelkul=True)["messages"][0]
    assert "From: Minta Vendég" not in m["body"] and "Köszönöm, ott leszek" not in m["body"]
    for resz in TEMAK + ("Taxi: 11:35", "Minta Szerkesztő"):
        assert resz in m["body"], resz
    assert m["body"] == LANC[:LANC.index(VONAL)].strip()
    n = len(LANC.strip()) - len(m["body"])
    assert m["idezet_levagva"] == f"a szál idézett része ({n} karakter) kimaradt; egészben: idezet_nelkul nélkül"


VALASZ = "Rendben, 10-kor ott vagyok."


@pytest.mark.parametrize("idezet", [
    "On Tue, Dec 8, 2026 at 7:19 PM Minta Vendég <vendeg@example.com> wrote:\n> Jó a 10?",
    "On Tue, Dec 8, 2026 at 7:19 PM Minta Vendég <\nvendeg@example.com> wrote:\n> Jó?",
    "Minta Vendég <vendeg@example.com> ezt írta (időpont: 2026. dec. 8., K, 19:19):\n> Jó a 10?",
    "-----Original Message-----\nFrom: Minta Vendég\nSent: Tuesday\n\nJó a 10?",
    "Feladó: Minta Vendég <vendeg@example.com>\nElküldve: 2026. december 8. 19:19\nTárgy: Időpont\n\nJó a 10?",
])
def test_idezet_levag_a_szokasos_valaszfejeknel(idezet):
    teljes = VALASZ + "\n\n" + idezet
    szoveg, n = L.idezet_levag(teljes)
    assert szoveg == VALASZ and n == len(teljes.strip()) - len(VALASZ)


def test_idezet_levag_a_gt_sorokat_kiveszi_a_valaszt_megtartja():
    szoveg, n = L.idezet_levag("> Jó a 10?\nIgen, jó.\n> És a taxi?\nKell, köszönöm.")
    assert szoveg == "Igen, jó.\nKell, köszönöm." and n > 0


@pytest.mark.parametrize("szoveg, varhato", [("> csak idézet\n> semmi más", "> csak idézet\n> semmi más"),
                                             ("", ""), (None, ""),
                                             ("Nincs benne idézet.\nKét sor.", "Nincs benne idézet.\nKét sor.")])
def test_idezet_levag_ha_nincs_mit_vagy_semmi_nem_maradna(szoveg, varhato):
    assert L.idezet_levag(szoveg) == (varhato, 0)


def test_html_level_idezete_kimarad(gmail):
    html = ('<div dir="ltr">Rendben, a taxi 11:35-kor jöhet.</div><br><div class="gmail_quote gmail_quote_container">'
            '<div dir="ltr" class="gmail_attr">On Tue, Dec 8 … wrote:</div><blockquote>Kell taxi?</blockquote></div>')
    gmail(_gmail({"mimeType": "text/html", "body": {"data": _b64(html)}}, snippet="Rendben"))
    teljes = _inbox(message_id="lev-1")["messages"][0]
    assert "Kell taxi?" in teljes["body"] and "idezet_levagva" not in teljes          # alapból a teljes levél
    assert teljes["idezet"].endswith("nélküle: idezet_nelkul=true")
    m = _inbox(message_id="lev-1", idezet_nelkul=True)["messages"][0]
    assert m["body"] == "Rendben, a taxi 11:35-kor jöhet." and "Kell taxi?" not in m["body"]
    assert m["idezet_levagva"].startswith("a szál idézett része (")


# ── 8. Kódlap: a latin-2 / windows-1250 levél ékezetei épen jönnek ─────────────────────────────────────────────────

@pytest.mark.parametrize("kodlap, fejlec", [("iso-8859-2", 'text/plain; charset="iso-8859-2"'),
                                            ("windows-1250", "text/plain; charset=windows-1250"),
                                            ("windows-1250", "text/plain")])
def test_nem_utf8_level_ekezetei_epek(kodlap, fejlec):
    from plugins.draft_reply import _decode_part_body
    szoveg = "Tűzijáték előtt őrült hűvös: árvíztűrő tükörfúrógép."
    part = {"mimeType": "text/plain", "headers": [{"name": "Content-Type", "value": fejlec}],
            "body": {"data": base64.urlsafe_b64encode(szoveg.encode(kodlap)).decode()}}
    assert _decode_part_body(part) == szoveg


def test_utf8_level_valtozatlan():
    from plugins.draft_reply import _decode_part_body
    szoveg = "Árvíztűrő tükörfúrógép — „idézet”"
    part = {"mimeType": "text/plain", "headers": [{"name": "Content-Type", "value": 'text/plain; charset="iso-8859-2"'}],
            "body": {"data": _b64(szoveg)}}
    assert _decode_part_body(part) == szoveg                         # az érvényes UTF-8 marad UTF-8


# ── 9. A Feldwebel: a séma kimondja a teljes-levél módot, az idézet-kapcsoló átmegy ─────────────────────────────────

def test_a_gmail_search_semaja_kimondja_a_teljes_level_modot():
    """A #44 hívója külön „gmail_read”-et kért, mert a séma nem mondta, hogy a message_id egy levelet egészben hoz.
    A tipikus kör plafonja (test_karcsu) miatt tokensemlegesen: az `idezet_nelkul` a válaszból derül ki."""
    sema = [t for t in responder.TOOLS if t["function"]["name"] == "gmail_search"][0]["function"]
    props = sema["parameters"]["properties"]
    assert props["message_id"]["description"] == "egy levél egészben"
    assert "szövegével" in sema["description"] and "idezet_nelkul" not in props


def test_feldwebel_idezet_nelkul_atmegy_alapbol_nem(fw, gmail):
    ctx, hivasok = fw
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    ki = json.loads(asyncio.run(responder._execute_tool("gmail_search", {"message_id": "lev-1", "idezet_nelkul": True},
                                                        ctx, kor={"chat_id": CHAT, "text": "a témák?"})))
    assert hivasok[-1]["idezet_nelkul"] is True and "idezet_levagva" in ki["messages"][0]
    asyncio.run(responder._execute_tool("gmail_search", {"query": "subject:Lánc"}, ctx,
                                        kor={"chat_id": CHAT, "text": "a témák?"}))
    assert "idezet_nelkul" not in hivasok[-1]                         # alapból a régi kwargok (a hamis inboxok is)


def test_a_regi_inbox_kereso_kimondja_a_kivonatot(fw, gmail):
    from feldwebel import actions
    ctx, _ = fw
    gmail(_gmail(_lanc_payload(), snippet=LANC_KIVONAT))
    ki = asyncio.run(actions._run_action("inbox_search", {"original_text": "keresd meg a Lánc levelet"}, ctx))
    assert LANC_KIVONAT[:100] in ki
    assert f"[csak kivonat: ez a Gmail kivonata ({len(LANC_KIVONAT)} jel)" in ki and 'message_id="lev-1"' in ki


def test_a_gmail_ertesites_kinyeroje_ugyanaz():
    """A „🟠 GMAIL —” értesítés (server._gmail_torzs_szoveg) is a közös kinyerőt használja: ugyanaz a szöveg."""
    assert server._gmail_torzs_szoveg(_lanc_payload(), LANC_KIVONAT) == L.kinyer(
        _lanc_payload(), LANC_KIVONAT, server._regex_strip)["szoveg"] == LANC.strip()
    assert server._gmail_torzs_szoveg({"mimeType": "multipart/mixed", "parts": []}, "a &amp; b") == "a & b"


@pytest.mark.parametrize("rossz", [None, {}, {"forras": "kivonat"}, {"idezet_levagva": "x"}, "nem dict"])
def test_jelzo_fuggvenyek_nem_dobnak(rossz):
    L.forras_mezok(rossz)
    L.kivonat_mezok(None, rossz, "")
    assert L.kinyer(None, None)["forras"] == L.FORRAS_KIVONAT
