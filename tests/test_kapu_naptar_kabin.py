"""A JÓVÁHAGYOTT NAPTÁR-JAVASLAT A KABINBÓL (Faber #37, 12-09) — a Mónikás karácsonyi ebéd esete.

12-09 18:13:20 és 18:13:25: a #26-os kapu-javaslat (az Előkészítés naptárbejegyzése, `create_calendar_event`
{summary, start, end}) a kabin gombjára kétszer is „Ismeretlen tool: create_calendar_event”-tel bukott, a kabin 409-et
adott, a javaslat függőben maradt. Az ok: a kabin végrehajtója (`responder._kapu_vegrehajto`) a Feldwebel
eszköz-elosztójára futott, ami csak a `calendar_create`-et (a javaslat-utat) ismeri.

Amit ezek a tesztek őriznek:
  1. a TELJES kabin-út (POST /api/ui/draft/dont → server._ui_draft_dont → bizalom.dont → _kapu_vegrehajto) a
     jóváhagyott naptár-lépést EGYSZER beírja, az argumentumok változatlanul, budapesti zónával; a második koppintás
     409, és nem ír újra;
  2. az írás után a Google-től visszaolvassuk (`ellenorizve`); eltérésnél kimondva, de a javaslat nem lesz újra
     függő (az újra-jóváhagyás duplán írna);
  3. a másik TEENDO_MUVELET (`send_email`) ugyanezen az úton lefut; a Telegram-igen is beírja a naptárat;
  4. a modell a `create_calendar_event`-et közvetlenül most sem hívhatja (az eszköz-elosztó nem ismeri);
  5. a feladat-főkönyv kifelé ható útja ugyanazt a függvényt hívja (egy írási út).
Hálózat nincs: a Google-naptár és a levelező hamis.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import bizalom as B
import elokeszites as E
import feldwebel
import nyom
from feldwebel import BridgeContext
from feldwebel import jovahagyas as J
from feldwebel import responder
from feldwebel.history import add_message, ensure_history_table

CHAT = "42"
TOKEN = "123456:TESZT-BOT-TOKEN"
#: a #26 argumentumai (ahogy az Előkészítés leírta)
EBED = {"summary": "Karácsonyi ebéd Mónikával", "start": "2026-12-17T12:30:00", "end": "2026-12-17T14:30:00"}
LEVEL = {"to": "monika@pelda.hu", "subject": "Re: karácsonyi ebéd", "body": "Kedves Mónika!\n\nOtt leszek.\n\nTamás"}


def _run(c):
    return asyncio.run(c)


class HamisNaptar:
    """A Google Calendar szolgáltatás hamisítványa: `events().insert(...)` és `events().get(...)` + `.execute()`.
    Ahogy a Google: a zónás, eltolás nélküli időpontot eltolással adja vissza."""

    def __init__(self):
        self.esemenyek: dict[str, dict] = {}
        self.beszurt: list[dict] = []
        self.olvasott: list[str] = []
        self._muv = None
        self.atir_cimet = ""          # a visszaolvasáskor más cím (a nem igazolt eset)

    def events(self):
        return self

    def insert(self, calendarId, body):
        self._muv = ("insert", calendarId, body)
        return self

    def get(self, calendarId, eventId):
        self._muv = ("get", calendarId, eventId)
        return self

    @staticmethod
    def _google_ido(t: dict) -> dict:
        if "dateTime" in t and t.get("timeZone") and "+" not in t["dateTime"][10:]:
            dt = datetime.fromisoformat(t["dateTime"]).replace(tzinfo=ZoneInfo(t["timeZone"]))
            return {"dateTime": dt.isoformat(), "timeZone": t["timeZone"]}
        return dict(t)

    def execute(self):
        fajta, naptar, mi = self._muv
        if fajta == "insert":
            eid = f"e{len(self.esemenyek) + 1}"
            self.beszurt.append(mi)
            self.esemenyek[eid] = {**mi, "start": self._google_ido(mi["start"]), "end": self._google_ido(mi["end"]),
                                   "id": eid, "status": "confirmed", "htmlLink": f"https://calendar.google.com/{eid}"}
            return dict(self.esemenyek[eid])
        self.olvasott.append(mi)
        if mi not in self.esemenyek:
            raise RuntimeError("HttpError 404: Not Found")
        e = dict(self.esemenyek[mi])
        if self.atir_cimet:
            e["summary"] = self.atir_cimet
        return e


@pytest.fixture
def kabin(monkeypatch, get_db):
    """Élesített kapu, a valódi `server.create_calendar_event` hamis Google-naptárral, hamis levelező, és a kabin
    valódi végpontja a server valódi döntés-útjára (`_ui_draft_dont`) kötve."""
    import pgtar
    import server
    import ui_kabin as ui
    from fastmcp import FastMCP

    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setattr(B, "_MEM_TAR", B.MemSzabalyTar())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    ensure_history_table(get_db)
    n = HamisNaptar()
    monkeypatch.setitem(server._capture_state, "calendar_service", n)
    kuldott, push = [], []

    async def kuld(**kw):
        kuldott.append(kw)
        return json.dumps({"status": "sent", "to": kw.get("to")}, ensure_ascii=False)

    async def tg(s, *a, **k):
        push.append(s)

    ctx = BridgeContext(telegram_push=tg, get_db=get_db,
                        capture_state={"_create_calendar_func": server.create_calendar_event,
                                       "calendar_service": n, "_send_email_func": kuld})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    monkeypatch.setattr(server, "get_db", get_db)

    async def tilos(*a, **k):
        raise AssertionError("a kapu-javaslat nem az action_draft_decide-on megy")
    monkeypatch.setattr(server.mcp, "call_tool", tilos)

    async def semmi(*a, **k):
        return None
    deps = {"get_db": get_db, "bot_token": lambda: TOKEN, "chat_id": lambda: CHAT, "telegram_kuld": semmi,
            "asszisztens": semmi, "ugynokok": lambda: {}, "llm_allapot": lambda: {"elerheto": False},
            "jelenlet": lambda rows: {}, "draft_dont": server._ui_draft_dont}
    monkeypatch.setattr(ui, "_DEPS", ui._DEPS)               # a teszt után a server saját bekötése marad
    app = FastMCP("ui-teszt-kapu-naptar")
    ui.regisztral(app, deps)
    return {"ctx": ctx, "naptar": n, "kuldott": kuldott, "push": push, "app": app.http_app(stateless_http=True),
            "get_db": get_db}


async def _gomb(app, did: int, dontes: str = "approve"):
    import httpx

    import ui_kabin as ui
    fej = {"cookie": f"{ui.SUTI_NEV}={ui.suti_ertek(ui.kulcs(TOKEN))}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
        return await c.post("/api/ui/draft/dont", headers=fej, json={"id": did, "dontes": dontes})


def _elokeszites_javasol(get_db, muvelet: str, args: dict) -> int:
    """Ahogy élesben: az Előkészítés ügyének teendője a kapu elé (`teendo_kezel`) → kapu-javaslat a munkapadon."""
    tar = E.MemUgytar()
    u = tar.modosit("level:monika", lambda r: r or E.Ugy(kulcs="level:monika", cim="Karácsonyi ebéd",
                                                        teendo={"muvelet": muvelet, "args": dict(args),
                                                                "miert": "Mónika december 17-re hívott"}))
    t = _run(E.teendo_kezel(u, tar=tar, get_db=get_db))
    assert t["itelet"]["dontes"] == "kerdez" and t.get("draft_id"), t
    return int(t["draft_id"])


def _sor(get_db, did: int) -> dict:
    conn = get_db()
    try:
        r = dict(conn.execute("SELECT * FROM action_drafts WHERE id = ?", (did,)).fetchone())
    finally:
        conn.close()
    r["payload"] = json.loads(r.get("payload_json") or "{}")
    return r


# ── 1–2. A kabin gombja: egyszer, változatlanul, visszaolvasva ─────────────────────────────────────────────────

def test_a_kabin_gombja_a_naptar_javaslatot_egyszer_beirja(kabin):
    get_db, n = kabin["get_db"], kabin["naptar"]
    did = _elokeszites_javasol(get_db, "create_calendar_event", EBED)
    assert _sor(get_db, did)["status"] == "pending" and n.beszurt == []          # a javaslat magától nem ír

    r = _run(_gomb(kabin["app"], did))
    assert r.status_code == 200, r.text
    ered = json.loads(r.json()["eredmeny"]["eredmeny"])
    assert ered["status"] == "created" and ered["ellenorizve"] is True and "ellenorzes" not in ered
    assert len(n.beszurt) == 1 and n.olvasott == [ered["event_id"]]
    b = n.beszurt[0]
    assert b["summary"] == EBED["summary"]                                        # az argumentumok változatlanul
    assert b["start"] == {"dateTime": "2026-12-17T12:30:00", "timeZone": "Europe/Budapest"}
    assert b["end"] == {"dateTime": "2026-12-17T14:30:00", "timeZone": "Europe/Budapest"}
    s = _sor(get_db, did)
    assert s["status"] == "created" and s["payload"]["args"] == EBED and "utolso_hiba" not in s["payload"]

    # a második koppintás (18:13:25 mintájára): 409, és NEM ír újra
    r2 = _run(_gomb(kabin["app"], did))
    assert r2.status_code == 409 and "nem futtatom újra" in r2.json()["hiba"]
    assert len(n.beszurt) == 1


def test_a_kabin_gombja_utan_a_mit_tettem_naploban_ott_van(kabin):
    get_db = kabin["get_db"]
    did = _elokeszites_javasol(get_db, "create_calendar_event", EBED)
    with nyom.kor("kabin", "jóváhagyás") as gy:
        assert _run(_gomb(kabin["app"], did)).status_code == 200
    bejegy = gy.nyom.jelek["bizalom"]
    assert bejegy[-1]["muvelet"] == "create_calendar_event" and bejegy[-1]["dontes"] == "fut"
    assert bejegy[-1]["lefutott"] is True


def test_ha_a_naptar_nem_erheto_el_a_javaslat_fuggo_marad_es_kimondja(kabin, monkeypatch):
    import server
    get_db = kabin["get_db"]
    monkeypatch.delitem(server._capture_state, "calendar_service")
    did = _elokeszites_javasol(get_db, "create_calendar_event", EBED)
    r = _run(_gomb(kabin["app"], did))
    assert r.status_code == 409 and "Calendar not initialized" in r.json()["hiba"]
    assert _sor(get_db, did)["status"] == "pending"                               # újra jóváhagyható
    assert "Ismeretlen tool" not in r.text


def test_a_nem_igazolt_iras_kimondva_de_nem_lesz_ujra_fuggo(kabin):
    """A Google az azonosítót visszaadta (az esemény létrejött), de a visszaolvasott cím más: a válasz kimondja; a
    javaslat NEM megy vissza függőbe (az újra-jóváhagyás duplán írna)."""
    get_db, n = kabin["get_db"], kabin["naptar"]
    n.atir_cimet = "valami más"
    did = _elokeszites_javasol(get_db, "create_calendar_event", EBED)
    r = _run(_gomb(kabin["app"], did))
    assert r.status_code == 200
    ered = json.loads(r.json()["eredmeny"]["eredmeny"])
    assert ered["ellenorizve"] is False and "cím más" in ered["ellenorzes"]
    assert _sor(get_db, did)["status"] == "created" and len(n.beszurt) == 1


def test_idopont_nelkuli_javaslat_hibat_ad_es_a_google_t_nem_hivja(kabin):
    get_db, n = kabin["get_db"], kabin["naptar"]
    did = _elokeszites_javasol(get_db, "create_calendar_event", {"summary": "időpont nélkül"})
    r = _run(_gomb(kabin["app"], did))
    assert r.status_code == 409 and "summary és start" in r.json()["hiba"] and n.beszurt == []


# ── 3. A másik teendő (send_email), és a Telegram-igen ──────────────────────────────────────────────────────────

def test_a_tobbi_teendo_muvelet_is_lefut_a_kabin_gombjarol(kabin):
    get_db = kabin["get_db"]
    assert set(E.TEENDO_MUVELETEK) == {"send_email", "create_calendar_event"}   # ha bővül, ide is kell eset
    did = _elokeszites_javasol(get_db, "send_email", LEVEL)
    r = _run(_gomb(kabin["app"], did))
    assert r.status_code == 200, r.text
    assert kabin["kuldott"] == [{**LEVEL, "caller": "feldwebel"}] and _sor(get_db, did)["status"] == "created"
    assert _run(_gomb(kabin["app"], did)).status_code == 409 and len(kabin["kuldott"]) == 1
    assert kabin["naptar"].beszurt == []


def test_a_telegram_igen_is_beirja_a_naptar_javaslatot(kabin):
    """Ugyanaz a végrehajtó a Kommandant egyszavas igenjén (bizalom.igen_kezel): a legutóbbi kör javaslata."""
    ctx, get_db, n = kabin["ctx"], kabin["get_db"], kabin["naptar"]
    add_message(CHAT, "user", "Mónika ebédje?")
    it = B.Itelet("kerdez", osztaly=B.osztaly("create_calendar_event", EBED), muvelet="create_calendar_event")
    did = B.javaslat(get_db, "create_calendar_event", dict(EBED), it, B.Kor(chat_id=CHAT))
    add_message(CHAT, "assistant", "Beírjam a naptárba a karácsonyi ebédet? (igen / nem)", "feldwebel")
    valasz = _run(B.igen_kezel(ctx, "igen", CHAT, responder._kapu_vegrehajto(ctx, CHAT, "igen")))
    assert valasz and "✅ Megtörtént" in valasz and "Ismeretlen tool" not in valasz
    assert len(n.beszurt) == 1 and _sor(get_db, did)["status"] == "created"


def test_a_kifele_hato_javaslatforrasok_minden_neve_ismert_a_vegrehajtonak(kabin):
    """Őr: az Előkészítés és a feladat-főkönyv kifelé ható műveletei (a forrás listájából) a jóváhagyott lépés
    végrehajtójánál nem „Ismeretlen tool” — argumentum nélkül kimondott hibát adnak, és semmit nem írnak, küldenek."""
    import feladat_fokonyv
    nevek = set(E.TEENDO_MUVELETEK) | set(feladat_fokonyv.KIFELE_MUVELETEK)
    v = responder._kapu_vegrehajto(kabin["ctx"], CHAT)
    for nev in sorted(nevek):
        out = json.loads(_run(v(nev, {})))
        assert "error" in out and "Ismeretlen tool" not in out["error"], (nev, out)
    assert kabin["naptar"].beszurt == [] and kabin["kuldott"] == []


# ── 4. A modell közvetlenül nem hívhatja ─────────────────────────────────────────────────────────────────────────

def test_a_modell_kozvetlenul_most_sem_hivhatja(kabin):
    """A javítás csak a jóváhagyott lépés végrehajtójában van: a modell eszköz-elosztója továbbra sem ismeri, és a
    Feldwebel eszközlistáján sincs (ott a `calendar_create` a javaslat-út)."""
    ctx, n = kabin["ctx"], kabin["naptar"]
    out = json.loads(_run(responder._execute_tool_nyers("create_calendar_event", dict(EBED), ctx,
                                                        kor={"chat_id": CHAT, "text": "írd be"})))
    assert "Ismeretlen tool" in out["error"] and n.beszurt == []
    assert "create_calendar_event" not in {t["function"]["name"] for t in responder.TOOLS}


# ── 5. Egy írási út ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_feladat_fokonyv_kifele_utja_ugyanazt_a_fuggvenyt_hivja(monkeypatch):
    import feladat_fokonyv
    import server
    hivott = []

    async def kifele_beir(cs, args, *, create_func=None):
        hivott.append((args, create_func))
        return json.dumps({"status": "created", "event_id": "x", "ellenorizve": True})
    monkeypatch.setattr(J, "kifele_beir", kifele_beir)
    regi, regi_indito = dict(feladat_fokonyv._DEPS), E.FELADAT_INDITO
    try:
        server._feladat_fokonyv_bekot()
        out = json.loads(_run(feladat_fokonyv._DEPS["kifele_vegrehajto"]("create_calendar_event", dict(EBED))))
    finally:
        feladat_fokonyv._DEPS.clear()
        feladat_fokonyv._DEPS.update(regi)
        E.FELADAT_INDITO = regi_indito
    assert out["status"] == "created" and hivott == [(EBED, server.create_calendar_event)]


def test_kifele_adat_valtozatlan_es_a_feldwebel_mezoneveit_is_ismeri():
    assert J.kifele_adat(EBED) == {**EBED, "description": "", "location": "", "reminder_minutes": None}
    a = J.kifele_adat({"summary": "x", "start_time": "2026-12-17", "end_time": "2026-12-18", "location": "Gundel"})
    assert a["start"] == "2026-12-17" and a["end"] == "2026-12-18" and a["location"] == "Gundel"


def test_a_helyszin_is_beirodik(kabin):
    get_db, n = kabin["get_db"], kabin["naptar"]
    did = _elokeszites_javasol(get_db, "create_calendar_event", {**EBED, "location": "Gundel"})
    assert _run(_gomb(kabin["app"], did)).status_code == 200
    assert n.beszurt[0]["location"] == "Gundel"


@pytest.mark.parametrize("google,kert,elvart", [
    ({"date": "2026-12-17"}, "2026-12-17", True),
    ({"date": "2026-12-18"}, "2026-12-17", False),
    ({"dateTime": "2026-12-17T12:30:00+01:00", "timeZone": "Europe/Budapest"}, "2026-12-17T12:30:00", True),
    ({"dateTime": "2026-12-17T11:30:00Z"}, "2026-12-17T12:30:00", True),
    ({"dateTime": "2027-07-15T15:00:00+02:00"}, "2027-07-15T15:00:00", True),          # nyáron is
    ({"dateTime": "2026-12-17T13:30:00+01:00"}, "2026-12-17T12:30:00", False),
    ({"dateTime": "2026-12-17T12:30:00+01:00"}, "2026-12-17T12:30:00+01:00", True),
    ({}, "2026-12-17T12:30:00", False),
])
def test_a_visszaolvasott_kezdes_osszevetese(google, kert, elvart):
    assert J._ido_egyezik(google, kert) is elvart
