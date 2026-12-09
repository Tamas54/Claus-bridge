"""A „Fontos levelek figyelője” forrása (12-09, a Kommandant: „túl drága, oldjuk meg okosabban”): a Gmail saját
osztályozója szűr, modell nélkül; a sor feladót, tárgyat, kivonatot visz; a fejlécet egyszer kérjük le."""
from __future__ import annotations

import pytest

import kezdemenyezes as K


class _Keres:
    def __init__(self, valasz, naplo, mit):
        self.valasz, self.naplo, self.mit = valasz, naplo, mit

    def execute(self, http=None, num_retries=0):
        self.naplo.append(self.mit)
        return self.valasz


class _Uzenetek:
    def __init__(self, levelek, naplo):
        self.levelek, self.naplo, self.q = levelek, naplo, None

    def list(self, userId, q, maxResults):
        self.q = q
        return _Keres({"messages": [{"id": i} for i in self.levelek][:maxResults]}, self.naplo, "list")

    def get(self, userId, id, format, metadataHeaders):
        felado, targy, kivonat = self.levelek[id]
        return _Keres({"id": id, "snippet": kivonat, "payload": {"headers": [
            {"name": "From", "value": felado}, {"name": "Subject", "value": targy}]}}, self.naplo, f"get:{id}")


class _Gmail:
    def __init__(self, levelek):
        self.naplo = []
        self.u = _Uzenetek(levelek, self.naplo)

    def users(self):
        return self

    def messages(self):
        return self.u


@pytest.fixture(autouse=True)
def _tiszta():
    elozo = dict(K._DEPS)
    K._LEVEL_FEJ.clear()
    yield
    K._DEPS.clear()
    K._DEPS.update(elozo)
    K._LEVEL_FEJ.clear()


LEVELEK = {"b2": ("Szajlai Mónika <monika@pelda.hu>", "RE: karácsony előtti tali", "Csütörtök 12:30 jó?"),
           "a1": ("Google Cloud <cloudplatform-noreply@google.com>", "Action required: billing account past due",
                  "Your billing account is past due")}


def test_a_gmail_szuron_atjutott_levelek_felado_targy_kivonat():
    g = _Gmail(LEVELEK)
    K._DEPS["gmail"] = lambda: g
    ki = K.uj_levelek()
    assert ki.splitlines() == [
        "b2\t📧 Szajlai Mónika <monika@pelda.hu>\tRE: karácsony előtti tali\tCsütörtök 12:30 jó?",
        "a1\t📧 Google Cloud <cloudplatform-noreply@google.com>\tAction required: billing account past due\t"
        "Your billing account is past due"]
    q = g.u.q
    assert "-category:promotions" in q and "-from:notifications@github.com" in q and "is:important" in q
    assert "in:inbox" not in q                        # az archiválás ne indítson kört
    # a fejlécet egyszer kérjük le: a második ellenőrzés csak a listát kéri, a kimenet bájtra ugyanaz (nincs kör)
    g.naplo.clear()
    assert K.uj_levelek() == ki and g.naplo == ["list"]


def test_gmail_nelkul_a_capture_lista_marad(get_db):
    K._DEPS["gmail"] = lambda: None
    K._DEPS["get_db"] = get_db
    c = get_db()
    c.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message, priority, status) "
              "VALUES ('2026-12-09T08:00:00+00:00', 'capture-daemon', 'kommandant', '📧 Gmail: Teszt', 'x', "
              "'normal', 'unread')")
    c.commit()
    c.close()
    assert K.uj_levelek().endswith("\t📧 Gmail: Teszt")


def test_gmail_hiba_a_figyelonek_hiba_nem_valtozas():
    class _Rossz(_Gmail):
        def messages(self):
            raise RuntimeError("Gmail 503")
    K._DEPS["gmail"] = lambda: _Rossz({})
    with pytest.raises(RuntimeError):
        K.uj_levelek()
