"""A levélfigyelő egyetlen némítása (12-25, Faber #54 és #55, a Kommandant: „Godaddy: csak ez a trendinghubra vonatkozó
nem érdekel, a többi level később is jöhet.”) — kitalált levelekkel, hálózat nélkül. Az őr fele arról szól, ami NEM
némul."""
from __future__ import annotations

import asyncio
import base64

import pytest

import figyelo
import kezdemenyezes as K

GD = "GoDaddy <donotreply@godaddy.com>"
CSAK_TH = "Your domain trendinghub.co has expired and is now parked. Renew: https://click.godaddy.com/x?d=mas.hu"


class _Keres:
    def __init__(self, valasz):
        self.valasz = valasz

    def execute(self, http=None, num_retries=0):
        return self.valasz


class _Gmail:
    """levelek: id → (feladó, tárgy, törzs, mime); a sorrend: a legújabb elől."""

    def __init__(self, levelek):
        self.levelek, self.teljes = levelek, []

    def users(self):
        return self

    messages = users

    def list(self, userId, q, maxResults):
        return _Keres({"messages": [{"id": i} for i in list(self.levelek)[:maxResults]]})

    def get(self, userId, id, format, metadataHeaders=None):
        felado, targy, torzs, mime = self.levelek[id]
        p = {"mimeType": mime, "headers": [{"name": "From", "value": felado}, {"name": "Subject", "value": targy}]}
        if format == "full":
            self.teljes.append(id)
            if torzs is not None:
                p["body"] = {"data": base64.urlsafe_b64encode(torzs.encode()).decode()}
        return _Keres({"id": id, "snippet": (torzs or CSAK_TH)[:40], "payload": p})


@pytest.fixture(autouse=True)
def _tiszta():
    elozo = dict(K._DEPS)
    K._LEVEL_FEJ.clear()
    yield
    K._DEPS.clear()
    K._DEPS.update(elozo)
    K._LEVEL_FEJ.clear()
    figyelo._alaphelyzet()


def _azonositok(levelek):
    g = _Gmail(levelek)
    K._DEPS["gmail"] = lambda: g
    return [s.split("\t")[0] for s in K.uj_levelek().splitlines()], g


@pytest.mark.parametrize("felado, targy, torzs, mime", [
    (GD, "Your products are at risk", CSAK_TH, "text/plain"),
    (GD, "trendinghub.co has expired", "Renew now. Sent to valaki@pelda.hu", "text/plain"),
    ("GoDaddy <x@e.godaddy.com>", "Expired", "<html><body><p>TrendingHub.co</p><a href='https://mas.hu'>Renew</a>"
     "<p>www.godaddy.com</p></body></html>", "text/html"),
])
def test_a_csak_trendinghubra_vonatkozo_godaddy_level_nema(felado, targy, torzs, mime):
    assert _azonositok({"n1": (felado, targy, torzs, mime)})[0] == []


@pytest.mark.parametrize("felado, targy, torzs", [
    (GD, "Your products are at risk", "Your payment failed. Update your payment method."),       # nincs domainnév
    (GD, "pelda-domain.com expires soon", "Renew pelda-domain.com today."),                      # másik domain
    (GD, "Your domains expired", "trendinghub.co and pelda-domain.com are parked."),             # az is, más is
    (GD, "Your domain expired", "mytrendinghub.co is parked."),                                  # csak hasonló név
    (GD, "trendinghub.co expired", None),                                                        # a szöveg nem olvasható
    ("Réka <reka@pelda.hu>", "trendinghub.co", CSAK_TH),                                         # nem a GoDaddy írta
    ("GoDaddy <x@godaddy.com.pelda.hu>", "trendinghub.co expired", CSAK_TH),                     # álfeladó
])
def test_minden_mas_level_atmegy(felado, targy, torzs):
    assert _azonositok({"a1": (felado, targy, torzs, "text/plain")})[0] == ["a1"]


def test_a_nemitott_level_nem_indit_kort_es_a_torzse_egyszer_jon_le():
    regi = {f"r{i}": ("Valaki <v@pelda.hu>", f"Levél {i}", "szia", "text/plain") for i in range(25)}
    elotte, _ = _azonositok(regi)
    utana, g = _azonositok({"n1": (GD, "Expired", CSAK_TH, "text/plain"), **regi})
    assert utana == elotte and len(utana) == K.UJ_LEVELEK_DB       # a sorok ugyanazok: az ügynök el sem indul
    K.uj_levelek()
    assert g.teljes == ["n1"]                                      # csak a GoDaddy-levél törzse, egyszer


def test_a_szabaly_a_figyelo_ugynokehez_is_eljut():
    """A napi teljes kör maga is keres a Gmailben: a szabály a bemenetében, az adat-részen kívül áll."""
    figyelo._teszt_tar()
    _, g = _azonositok({"a1": ("Valaki <v@pelda.hu>", "Egy", "szia", "text/plain")})
    b = {"figyelo_szkript": "uj_levelek"}
    elso = asyncio.run(figyelo.ellenoriz("ugynok_x", b))
    g.levelek = {"a2": ("Valaki <v@pelda.hu>", "Kettő", "szia", "text/plain"), **g.levelek}
    masodik = asyncio.run(figyelo.ellenoriz("ugynok_x", b))
    for e in (elso, masodik):
        assert e.valtozott and e.blokk.endswith(K.NEMITAS_SZABALY)
    assert masodik.blokk.startswith("## FIGYELŐ — VÁLTOZÁS")       # a változás-kör felismerése változatlan
    assert "minden más GoDaddy-levelet" in K.NEMITAS_SZABALY


def test_mas_forras_blokkja_valtozatlan(monkeypatch):
    monkeypatch.setattr(figyelo, "_FORRASOK", {"masik": lambda b: "x"})
    figyelo._teszt_tar()
    e = asyncio.run(figyelo.ellenoriz("f", {"figyelo_szkript": "masik"}))
    assert e.blokk.endswith("```")
