"""A cron-szál kapcsolója (2026-11-29).

A `server.py` importja indította a valódi cron-szálat a tesztsor alatt is; a percenkénti `kozles_figyelo.cron_lepes`
a tesztek bekötésével figyelőt indított, és a test_kozles_figyelo időzítéstől függően bukott. `BRIDGE_CRON=0`
(a conftest beállítja) → nem indul; a változó nélkül indul, mint eddig (élesben nincs beállítva).
"""
import os

import server


class _HamisSzal:
    indult: list = []

    def __init__(self, target=None, daemon=None, **kw):
        self.target = target

    def start(self):
        _HamisSzal.indult.append(self.target)


def test_a_tesztsorban_a_cron_kapcsolo_ki():
    assert os.environ.get("BRIDGE_CRON") == "0"


def test_kikapcsolva_nem_indul_szal(monkeypatch):
    _HamisSzal.indult = []
    monkeypatch.setattr(server.threading, "Thread", _HamisSzal)
    monkeypatch.setenv("BRIDGE_CRON", "0")
    server._start_cron_scheduler()
    assert _HamisSzal.indult == []


def test_valtozo_nelkul_indul_mint_eddig(monkeypatch):
    _HamisSzal.indult = []
    monkeypatch.setattr(server.threading, "Thread", _HamisSzal)
    monkeypatch.delenv("BRIDGE_CRON", raising=False)
    server._start_cron_scheduler()
    assert len(_HamisSzal.indult) == 1
