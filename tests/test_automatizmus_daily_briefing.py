"""A `daily_briefing` modell nélküli lépésének ÁTVÉTELI tesztjei (07/D) — a Faber-kérelem szerződése.

A lépés (`automatizmus_lepesek.py`, `@automatizmus.lepes("daily_briefing", kifele=True)`) MÉG NINCS meg: a Faber írja
meg, és amíg nincs, ez a fájl kimarad. A lépés a recept modelljének munkáját végzi el determinisztikusan: a meglévő
prefetch (`plugins._recipe_prefetch.run_prefetch("daily_briefing", k.deps)`) három listájából sablonnal írja a reggeli
briefet, modellhívás nélkül. A kimenet Telegram-HTML: csak <b>…</b> címke, minden változó szöveg escape-elve
(`automatizmus.esc`).

MÉRVE (11-24–11-29): a recept ma naponta egy Opus-hívás (~0,194 $), eszközhívás nélkül, és a kimenete pontosan ez a
három lista. Ezek a tesztek rögzítik a sablont; ha a Kommandant mást kér, a tesztet kell előbb módosítani.
"""
import asyncio
import json
import re
from datetime import datetime, timezone

import pytest

pytest.importorskip("automatizmus_lepesek", reason="a daily_briefing lépését a Faber írja meg (07/D)")

import automatizmus as A  # noqa: E402
import nyom  # noqa: E402
from plugins import _recipe_prefetch as P  # noqa: E402

MOST = datetime(2026, 11, 29, 9, 20, 12, tzinfo=timezone.utc)        # Budapesten 10:20, vasárnap

ADAT = {
    "calendar_today": [
        {"time": "14:30", "summary": "Tárgyalás <Kovács & Tsa>", "location": "Budapest, Fő u. 1."},
        {"time": "egesz nap", "summary": "Születésnap", "location": ""},
        {"time": "09:00", "summary": "Reggeli egyeztetés", "location": ""},
    ],
    "gmail_unread": [
        {"from": '"Kovács Anna" <anna@pelda.hu>', "subject": "Re: szerződés", "date": "Sun, 29 Nov 2026 08:01:00 +0100",
         "snippet": "Csatolom a &#39;végleges&#39; változatot"},
        {"from": "hirlevel@pelda.com", "subject": "Heti <hírek>", "date": "Sun, 29 Nov 2026 07:00:00 +0100",
         "snippet": ""},
    ],
    "open_tasks": [
        {"id": 14, "title": "Feldwebel bővítés", "status": "pending", "priority": "high"},
        {"id": 9, "title": "claw-code elemzés", "status": "in_progress", "priority": ""},
    ],
    "fetched_at": "2026-11-29T09:20:12.007232+00:00",
}

VART = """<b>NAPI BRIEF — 2026. november 29., vasárnap</b>

<b>1) MAI NAPTÁR</b>
• egész nap — Születésnap
• 09:00 — Reggeli egyeztetés
• 14:30 — Tárgyalás &lt;Kovács &amp; Tsa&gt; (Budapest, Fő u. 1.)

<b>2) OLVASATLAN LEVELEK</b>
• Kovács Anna — Re: szerződés
  Csatolom a 'végleges' változatot
• hirlevel@pelda.com — Heti &lt;hírek&gt;

<b>3) NYITOTT FELADATOK</b>
• #14 Feldwebel bővítés (high)
• #9 claw-code elemzés

Forrás: élő lekérés (Google Naptár, Gmail, Bridge-feladatok), 10:20 (Budapest)"""


def _run(c):
    return asyncio.run(c)


class TilosChat:
    """A lépés NEM hívhat modellt: minden hívás buktatja a tesztet."""

    async def __call__(self, *a, **kw):
        raise AssertionError("a daily_briefing lépése modellt hívott")


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    A._alaphelyzet()
    for v in ("AUTOMATIZMUS", "AUTOMATIZMUS_ARNYEK", "BIZALOM_MOD"):
        monkeypatch.delenv(v, raising=False)
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    yield t
    A._alaphelyzet()


@pytest.fixture
def prefetch(monkeypatch):
    """A meglévő prefetch helyén a mintaadat; a lépés a `run_prefetch`-et hívja a futás `deps`-ével."""
    hivasok = []

    async def hamis(nev, deps):
        hivasok.append((nev, deps))
        return json.dumps(hamis.adat, ensure_ascii=False)
    hamis.adat = json.loads(json.dumps(ADAT))
    monkeypatch.setattr(P, "run_prefetch", hamis)
    return hamis, hivasok


def _lepes():
    return A.lepesek()["daily_briefing"]


def _futtat(**kw):
    k = A.Kornyezet("daily_briefing", deps={"get_db": "GET_DB", "capture_state": {"x": 1}}, most=MOST,
                    chat=TilosChat(), **kw)
    e = _run(_lepes().fv(k))
    return k, e


def test_regisztralva_kifele_hato_lepeskent():
    lep = A.lepesek().get("daily_briefing")
    assert lep is not None and lep.kifele is True


def test_a_brief_pontosan_a_sablon_modell_nelkul(prefetch):
    hamis, hivasok = prefetch
    k, e = _futtat()
    assert isinstance(e, A.Eredmeny)
    assert e.szoveg == VART
    assert e.hianyok == [] and e.kuld is True
    assert k.hivasok == 0 and k.usd == 0.0
    (nev, deps), = hivasok
    assert nev == "daily_briefing" and deps["get_db"] == "GET_DB" and deps["capture_state"] == {"x": 1}


def test_csak_b_cimke_es_minden_valtozo_szoveg_escapelve(prefetch):
    _, e = _futtat()
    assert set(re.findall(r"<[^>]*>", e.szoveg)) <= {"<b>", "</b>"}
    assert "&lt;Kovács &amp; Tsa&gt;" in e.szoveg and "&#39;" not in e.szoveg


def test_ures_szakaszok_rogzitett_szovege(prefetch):
    hamis, _ = prefetch
    hamis.adat.update(calendar_today=[], gmail_unread=[], open_tasks=[])
    _, e = _futtat()
    assert "<b>1) MAI NAPTÁR</b>\nTiszta nap — nincsenek események a naptárban." in e.szoveg
    assert "<b>2) OLVASATLAN LEVELEK</b>\nNincs új olvasatlan levél." in e.szoveg
    assert "<b>3) NYITOTT FELADATOK</b>\nNincs nyitott feladat." in e.szoveg
    assert e.hianyok == []


def test_hibas_szakasz_kimondva_es_a_hianyok_kozott(prefetch):
    hamis, _ = prefetch
    hamis.adat["calendar_today"] = [{"error": "Calendar service not initialized"}]
    hamis.adat["gmail_unread"] = [{"error": "HttpError 401 <invalid_grant>"}]
    _, e = _futtat()
    assert "<b>1) MAI NAPTÁR</b>\n[naptár: adat nem elérhető — Calendar service not initialized]" in e.szoveg
    assert "<b>2) OLVASATLAN LEVELEK</b>\n[Gmail: adat nem elérhető — HttpError 401 &lt;invalid_grant&gt;]" in e.szoveg
    assert "• #14 Feldwebel bővítés (high)" in e.szoveg          # a jó szakasz megmarad
    assert e.hianyok == ["naptár", "Gmail"]


def test_az_adatgyujtes_teljes_hibaja_nem_gyart_briefet(prefetch):
    hamis, _ = prefetch
    hamis.adat = {"error": "prefetch failed: RuntimeError: nincs Google-belépés"}
    _, e = _futtat()
    assert e.szoveg == ("HIBA: az adatgyűjtés nem futott le (prefetch failed: RuntimeError: nincs Google-belépés) — "
                        "a brief nem készült el.")
    assert e.hianyok == ["adatgyűjtés"]
    assert "MAI NAPTÁR" not in e.szoveg


def test_a_lablec_ideje_a_lekeresbol_jon_ha_hianyzik_a_futas_idejebol(prefetch):
    hamis, _ = prefetch
    hamis.adat["fetched_at"] = "2026-06-01T05:05:00+00:00"           # nyári idő: Budapesten 07:05
    _, e = _futtat()
    assert e.szoveg.endswith("Forrás: élő lekérés (Google Naptár, Gmail, Bridge-feladatok), 07:05 (Budapest)")
    del hamis.adat["fetched_at"]
    _, e = _futtat()
    assert e.szoveg.endswith("Bridge-feladatok), 10:20 (Budapest)")


def test_a_cronbol_elesitve_kivaltja_a_receptet(monkeypatch, prefetch, tiszta):
    kuldve, tarolva = [], []

    async def ertesit(sz):
        kuldve.append(sz)
        return "telegram"
    A.beallit(get_db=None, capture_state={}, ertesit=ertesit, tarol=lambda n, d: tarolva.append((n, d)) or 1)
    monkeypatch.setenv("AUTOMATIZMUS", "daily_briefing")
    monkeypatch.setenv("BIZALOM_MOD", "el")
    assert _run(A.cron_lepes("daily_briefing")) is True
    assert kuldve == [f"📋 <b>daily_briefing</b> (ütemezett · modell nélkül)\n\n{VART}"]
    assert tarolva[0][1]["modell_hivasok"] == 0 and tarolva[0][1]["koltes_usd"] == 0.0
    n, = tiszta.listaz(cel_elotag="automatizmus/")
    assert n.hivasok == 0 and n.usd == 0.0 and n.csak_claude


def test_alapallapotban_a_recept_a_regi_uton_megy(prefetch):
    """Üres kapcsoló: a lépés megvan, de semmi nem változik."""
    assert _run(A.cron_lepes("daily_briefing")) is False
    _, hivasok = prefetch
    assert hivasok == []
