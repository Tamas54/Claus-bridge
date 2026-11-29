"""SZEMÉLYES ADAT — CSAK CLAUDE (2026-11-29).

A 07/D mérése találta: a reggeli brief (`daily_briefing`, `cron_model=deepseek`) a Kommandant leveleit, naptárát és
feladatait név szerinti DeepSeek-ügynöknek címezte, így a SiliconFlow kapta volna. A Kommandant szabálya: kínai modell
nem kap levelet, naptárt, saját adatot. A forrás jelöl (`llm_kapu.SZEMELYES_JEL`), a közös tölcsér (`sf_chat`) dönt.
"""
from __future__ import annotations

import asyncio
import json

import llm_kapu
import server
from plugins import _recipe_prefetch
from tests.test_csonkolas_letra import _valasz, sf  # noqa: F401 — a `sf` fixture

DS = "deepseek-ai/DeepSeek-V4-Pro-0813"


def _kerdes(szoveg: str) -> dict:
    return {"model": DS, "max_tokens": 2000, "messages": [{"role": "user", "content": szoveg}]}


def _anthropic(monkeypatch, valasz=None, hiba=None):
    hivasok = []

    async def chat(payload, *, purpose="", **kw):
        hivasok.append({"purpose": purpose, "payload": payload})
        return (valasz, hiba, ["anthropic"])
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", chat)
    return hivasok


def test_jelolt_keres_csak_claudehoz_megy_a_siliconflow_semmit_nem_kap(sf, monkeypatch):
    hivasok = _anthropic(monkeypatch, valasz=_valasz("brief"))
    szoveg = f"Írd meg a briefet.\n{json.dumps({'adatvedelem': llm_kapu.SZEMELYES_JEL, 'gmail_unread': ['x']})}"
    data, err, notes = asyncio.run(server.sf_chat(_kerdes(szoveg), purpose="dispatch/deepseek"))
    assert err is None and data is not None
    assert sf["kert"] == []                                   # a SiliconFlow egyetlen kérést sem kapott
    assert len(hivasok) == 1
    assert any("SZEMÉLYES ADAT" in n and "Claude" in n for n in notes)   # kimondott, nem néma modellváltás


def test_jelolt_keres_anthropic_nelkul_hiba_es_nem_siliconflow(sf, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, notes = asyncio.run(server.sf_chat(_kerdes(f"x {llm_kapu.SZEMELYES_JEL}"), purpose="ai_task/deepseek"))
    assert data is None and err["code"] == "szemelyes_adat"
    assert sf["kert"] == []


def test_jelolt_keres_anthropic_hibanal_sem_esik_siliconflowra(sf, monkeypatch):
    _anthropic(monkeypatch, hiba={"code": "overloaded", "message": "529"})
    data, err, notes = asyncio.run(server.sf_chat(_kerdes(f"x {llm_kapu.SZEMELYES_JEL}"), purpose="dispatch/deepseek"))
    assert data is None and err["code"] == "overloaded"
    assert sf["kert"] == []
    assert any("SiliconFlow-ra nem esik" in n for n in notes)


def test_jelolt_tartalomresz_is_szamit():
    p = {"messages": [{"role": "user", "content": [{"type": "text", "text": f"a {llm_kapu.SZEMELYES_JEL}"}]}]}
    assert llm_kapu.szemelyes(p)
    assert not llm_kapu.szemelyes({"messages": [{"role": "user", "content": "sima kérdés"}]})
    assert not llm_kapu.szemelyes(None)


def test_jel_nelkul_a_nevesitett_ugynok_marad_a_sajat_modelljen(sf, monkeypatch):
    hivasok = _anthropic(monkeypatch, valasz=_valasz("claude"))
    data, err, _ = asyncio.run(server.sf_chat(_kerdes("sima kérdés"), purpose="dispatch/deepseek"))
    assert err is None and len(sf["kert"]) == 1 and hivasok == []      # a régi viselkedés változatlan


def test_a_reggeli_brief_elotoltese_jeloli_magat(monkeypatch):
    monkeypatch.setattr(_recipe_prefetch, "_fetch_calendar_today", lambda s: [])
    monkeypatch.setattr(_recipe_prefetch, "_fetch_gmail_unread", lambda s, n: [{"subject": "titkos"}])
    monkeypatch.setattr(_recipe_prefetch, "_fetch_open_tasks", lambda g, n: [])
    ki = asyncio.run(_recipe_prefetch.prefetch_daily_briefing({"capture_state": {}, "get_db": None}))
    assert json.loads(ki)["adatvedelem"] == llm_kapu.SZEMELYES_JEL


def test_a_jel_tuleli_az_alapbeallitasu_json_szerializalast():
    """Az ai_task a feladatot `json.dumps`-szal (ensure_ascii=True) adja tovább — az ékezetes jel ott elveszne."""
    ki = json.dumps({"prompt": f"ő {llm_kapu.SZEMELYES_JEL}"})
    assert llm_kapu.SZEMELYES_JEL in ki


# ── A reggeli brief naptára (11-25 óta minden nap BrokenPipeError) ───────────────────────────────────────────────

class _Keres:
    """Google-kérés: a szolgáltatás SAJÁT (halott) kapcsolatán EPIPE-pel bukik, friss kapcsolaton megy."""
    def __init__(self, regi, valasz):
        self.regi, self.valasz = regi, valasz

    def execute(self, http=None, num_retries=0):
        if http is None or http is self.regi:
            raise BrokenPipeError(32, "Broken pipe")
        assert num_retries >= 1
        return self.valasz


class _Naptar:
    def __init__(self, valasz):
        from types import SimpleNamespace
        self._http = SimpleNamespace(credentials=object())
        self.valasz = valasz

    def events(self):
        return self

    def list(self, **kw):
        return _Keres(self._http, self.valasz)


def test_a_naptar_friss_kapcsolaton_megy_a_halott_helyett():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ma = datetime.now(ZoneInfo("Europe/Budapest")).replace(hour=10, minute=0, second=0, microsecond=0)
    ki = _recipe_prefetch._fetch_calendar_today(_Naptar({"items": [
        {"start": {"dateTime": ma.isoformat()}, "summary": "Megbeszélés"}]}))
    assert not any("error" in e for e in ki), ki
    assert any("Megbeszélés" in json.dumps(e, ensure_ascii=False) for e in ki)


def test_a_gmail_is_friss_kapcsolaton_megy():
    from types import SimpleNamespace

    class Gmail:
        def __init__(self):
            self._http = SimpleNamespace(credentials=object())

        def users(self):
            return self

        def messages(self):
            return self

        def list(self, **kw):
            return _Keres(self._http, {"messages": [{"id": "1"}]})

        def get(self, **kw):
            return _Keres(self._http, {"snippet": "szia", "payload": {"headers": [
                {"name": "Subject", "value": "Tárgy"}, {"name": "From", "value": "a@b"}]}})
    ki = _recipe_prefetch._fetch_gmail_unread(Gmail(), 5)
    assert ki == [{"from": "a@b", "subject": "Tárgy", "date": "", "snippet": "szia"}]


def test_a_levelekkel_dolgozo_celok_anthropic_kiesesnel_sem_mennek_siliconflowra(sf, monkeypatch):
    """Az e-mail-osztályozó, a szál-összegző, a válaszvázlat és a feladat-kivonat jel nélkül is személyes."""
    for cel in ("email_triage/besorolas", "email_triage/hatareset", "levelterv/draft_reply",
                "szal_osszegzes/thread_digest", "kinyeres/action_extract"):
        _anthropic(monkeypatch, hiba={"code": "overloaded", "message": "529"})
        data, err, notes = asyncio.run(server.sf_chat(_kerdes("Tárgy: szerződés"), purpose=cel))
        assert data is None and err["code"] == "overloaded", cel
    assert sf["kert"] == []


def test_rendes_esetben_a_levelcel_claude_jegyzet_nelkul(sf, monkeypatch):
    hivasok = _anthropic(monkeypatch, valasz=_valasz("fontos"))
    monkeypatch.setattr(llm_kapu, "elsodleges", lambda: "anthropic")
    data, err, notes = asyncio.run(server.sf_chat(_kerdes("Tárgy: szerződés"), purpose="email_triage/besorolas"))
    assert err is None and len(hivasok) == 1 and sf["kert"] == []
    assert not any("SZEMÉLYES ADAT" in n for n in notes)          # nem volt modellváltás: nincs zaj a jegyzetben
