"""KETTŐZÉS-ŐR (12-09): ugyanaz az esemény ne kerüljön kétszer a naptárba.

12-09-én egy karácsonyi ebéd kétszer került be. Az Előkészítés (#26) és a levélfigyelő (#30) külön javasolta,
a Kommandant mindkettőt jóváhagyta, és mindkét írás lefutott. Most minden naptárírás előtte megnézi, van-e már
ugyanabban az időpontban hasonló című esemény. Ha van, nem ír, és a meglévőt adja vissza.
Hálózat nincs, a naptár hamisítvány.
"""
from __future__ import annotations

import asyncio
import json

from feldwebel import jovahagyas as J

CHAT = "42"
#: a valódi 12-09-i eset: a levélfigyelő bejegyzése (#30) már bent van, az Előkészítésé (#26) jön
BENT = {"id": "ohnl", "htmlLink": "https://calendar.google.com/ohnl", "status": "confirmed",
        "summary": "Karácsony előtti ebéd (Anna, Bence, Cili) – Kisvendéglő",
        "start": {"dateTime": "2026-12-17T12:30:00+01:00", "timeZone": "Europe/Budapest"},
        "end": {"dateTime": "2026-12-17T14:30:00+01:00", "timeZone": "Europe/Budapest"}}
JON = {"summary": "Karácsonyi ebéd – Kisvendéglő (Anna, Dénes, Cili)", "start": "2026-12-17T12:30:00",
       "end": "2026-12-17T14:30:00"}


def _run(c):
    return asyncio.run(c)


class _Naptar:
    """events().list / insert / get hamisítvány; a `list` az időablakra szűr, mint a Google."""

    def __init__(self, esemenyek=(), list_bukik=False):
        self.esemenyek, self.list_bukik = list(esemenyek), list_bukik
        self.beirt, self.lista_hivas = [], []
        self._mi = None

    def events(self):
        return self

    def list(self, **kw):
        self.lista_hivas.append(kw)
        self._mi = ("list", kw)
        return self

    def insert(self, calendarId, body):
        self._mi = ("insert", body)
        return self

    def get(self, calendarId, eventId):
        self._mi = ("get", eventId)
        return self

    def execute(self):
        mi, adat = self._mi
        if mi == "list":
            if self.list_bukik:
                raise RuntimeError("Google 503")
            tol, ig = J._pillanat({"dateTime": adat["timeMin"]}), J._pillanat({"dateTime": adat["timeMax"]})
            return {"items": [e for e in self.esemenyek if tol <= J._pillanat(e["start"]) < ig]}
        if mi == "insert":
            self.beirt.append(adat)
            e = {"id": f"uj{len(self.beirt)}", "htmlLink": "https://calendar.google.com/uj", "status": "confirmed",
                 **adat}
            self.esemenyek.append(e)
            return e
        return next(e for e in self.esemenyek if e["id"] == adat)


# ── 1. Cím-hasonlóság ─────────────────────────────────────────────────

def test_hasonlo_cim_a_valodi_esetben():
    assert J.hasonlo_cim(BENT["summary"], JON["summary"])          # ebéd, Kisvendéglő, Anna, Cili, karácsony(i)


def test_hasonlo_cim_kulonbozo_esemenyek():
    assert not J.hasonlo_cim("Találkozó Bencével", "Találkozó Cilivel")
    assert not J.hasonlo_cim("Fogorvos", "Ebéd Annával")
    assert not J.hasonlo_cim("", "Fogorvos")


def test_hasonlo_cim_reszhalmaz_es_ekezet():
    assert J.hasonlo_cim("Fogorvos", "fogorvos (Dr. Kiss)")
    assert J.hasonlo_cim("Láncreakció – HírTV", "lancreakcio hirtv adas")


# ── 2. A keresés ─────────────────────────────────────────────────────

def test_meglevo_esemeny_ugyanakkor():
    n = _Naptar([BENT])
    kezd, _ = J.google_esemeny_ido(JON["start"], JON["end"])
    assert J.meglevo_esemeny(n, kezd, JON["summary"])["id"] == "ohnl"


def test_mas_idopontban_nem_kettozes():
    n = _Naptar([BENT])
    kezd, _ = J.google_esemeny_ido("2026-12-17T18:00:00")
    assert J.meglevo_esemeny(n, kezd, JON["summary"]) is None     # este 6: más esemény (pl. vacsora)


def test_mas_cim_ugyanakkor_nem_kettozes():
    n = _Naptar([BENT])
    kezd, _ = J.google_esemeny_ido("2026-12-17T12:30:00")
    assert J.meglevo_esemeny(n, kezd, "Fogorvos") is None


def test_torolt_esemeny_nem_szamit():
    n = _Naptar([{**BENT, "status": "cancelled"}])
    kezd, _ = J.google_esemeny_ido(JON["start"])
    assert J.meglevo_esemeny(n, kezd, JON["summary"]) is None


def test_egesz_napos():
    n = _Naptar([{"id": "h1", "summary": "⏰ Határidő: fellebbezés", "start": {"date": "2026-12-15"},
                  "end": {"date": "2026-12-16"}}])
    assert J.meglevo_esemeny(n, {"date": "2026-12-15"}, "⏰ Határidő: fellebbezés a végzés ellen")["id"] == "h1"
    assert J.meglevo_esemeny(n, {"date": "2026-12-16"}, "⏰ Határidő: fellebbezés a végzés ellen") is None


def test_bukott_kereses_nem_akadalyoz():
    n = _Naptar([BENT], list_bukik=True)
    kezd, _ = J.google_esemeny_ido(JON["start"])
    assert J.meglevo_esemeny(n, kezd, JON["summary"]) is None     # az írás megy


# ── 3. A két írási út ────────────────────────────────────────────────

def test_create_calendar_event_nem_ir_ketszer(monkeypatch):
    import server
    n = _Naptar([BENT])
    monkeypatch.setitem(server._capture_state, "calendar_service", n)
    out = json.loads(_run(server.create_calendar_event(**JON)))
    assert out["status"] == "created" and out["duplikatum"] is True and out["event_id"] == "ohnl"
    assert n.beirt == [] and "már a naptárban van" in out["megjegyzes"]
    # ami még nincs bent, az bekerül — és másodszorra már nem
    uj = {"summary": "Élő felvétel a stúdióban", "start": "2026-12-10T14:30:00"}
    assert json.loads(_run(server.create_calendar_event(**uj)))["status"] == "created" and len(n.beirt) == 1
    assert json.loads(_run(server.create_calendar_event(**uj)))["duplikatum"] is True and len(n.beirt) == 1


def test_kabin_kapu_lepes_a_valodi_esetben(monkeypatch):
    """A #26 útja: a kabinban jóváhagyott kapu-lépés (`kifele_beir` → `create_calendar_event`)."""
    import server
    n = _Naptar([BENT])
    monkeypatch.setitem(server._capture_state, "calendar_service", n)
    out = json.loads(_run(J.kifele_beir(server._capture_state, dict(JON), create_func=server.create_calendar_event)))
    assert out["duplikatum"] is True and out["ellenorizve"] is True and n.beirt == []


def test_kabin_naptar_jovahagyas(fake_app, get_db):
    """A #30 útja: a naptár-javaslat jóváhagyása (`action_draft_decide`), ami közvetlenül ír."""
    import plugins.action_extract as ax
    n = _Naptar([BENT])
    ax.register_tools(fake_app, {"get_db": get_db, "capture_state": {"calendar_service": n}})
    did = J.javasol(get_db, CHAT, dict(JON))
    out = json.loads(_run(fake_app.tools["action_draft_decide"](draft_id=did, decision="approve")))
    assert out["calendar_created"] is False and out["duplikatum"] is True and out["link"] == BENT["htmlLink"]
    assert n.beirt == []
    conn = get_db()
    try:
        assert conn.execute("SELECT status FROM action_drafts WHERE id = ?", (did,)).fetchone()["status"] == "created"
    finally:
        conn.close()
