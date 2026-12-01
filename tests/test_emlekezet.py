"""12-01 — BESZÉLGETÉS-EMLÉKEZET (OpenClaw memory-flush tanulsága): ami kiesik az ablakból, annak a lényege nem vész el."""
import asyncio

import emlekezet as E
import pgtar


def _run(c):
    return asyncio.run(c)


def _sorok(n, vedett_idx=()):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": f"üzenet {i}",
             "agent_id": "feldwebel:claude-csak" if i in vedett_idx else "feldwebel",
             "timestamp": f"2026-12-01T10:{i:02d}:00+00:00"} for i in range(n)]


class Chat:
    def __init__(self, valasz="ÖSSZEFOGLALÓ: a Kommandant a forint-elemzést kérte holnapra.", hiba=None):
        self.hivasok, self.valasz, self.hiba = [], valasz, hiba

    async def __call__(self, payload, *, purpose=""):
        self.hivasok.append((purpose, payload))
        if self.hiba:
            return None, {"code": self.hiba}, []
        return {"choices": [{"message": {"content": self.valasz}}], "model": "claude-sonnet-5-5"}, None, []


def test_kieso_az_ablakon_kivul_es_csak_az_uj():
    s = _sorok(14)
    assert [x["content"] for x in E.kieso(s, "")] == [f"üzenet {i}" for i in range(6)]
    assert [x["content"] for x in E.kieso(s, s[3]["timestamp"])] == ["üzenet 4", "üzenet 5"]
    assert E.kieso(_sorok(8), "") == []


def test_kuszob_alatt_nem_hiv_modellt():
    kv, chat = pgtar.MemKv(), Chat()
    assert _run(E.frissit("c1", _sorok(11), chat=chat, kv=kv)) is None      # 3 kieső < küszöb
    assert chat.hivasok == [] and E.olvas("c1", kv) == {}


def test_frissit_a_regi_osszefoglalobol_es_a_kiesokbol():
    kv, chat = pgtar.MemKv(), Chat()
    kv.ir(E._kulcs("c1"), {"szoveg": "RÉGI: a Lightpanda bekötve.", "eddig": "", "vedett": False})
    s = _sorok(14)
    b = _run(E.frissit("c1", s, chat=chat, kv=kv, vedett_e=lambda a: a.endswith(":claude-csak")))
    assert b["szoveg"].startswith("ÖSSZEFOGLALÓ") and b["eddig"] == s[5]["timestamp"] and b["vedett"] is False
    cel, payload = chat.hivasok[0]
    bemenet = payload["messages"][1]["content"]
    assert cel == E.CEL and "RÉGI: a Lightpanda bekötve." in bemenet and "üzenet 0" in bemenet and "üzenet 6" not in bemenet
    # ugyanazokat még egyszer nem foglalja bele
    assert _run(E.frissit("c1", s, chat=chat, kv=kv)) is None and len(chat.hivasok) == 1


def test_vedett_kieso_vedett_osszefoglalo_es_nem_claude_korbe_nem_kerul():
    kv = pgtar.MemKv()
    b = _run(E.frissit("c2", _sorok(14, vedett_idx=(2,)), chat=Chat(), kv=kv,
                       vedett_e=lambda a: str(a).endswith(":claude-csak")))
    assert b["vedett"] is True
    assert E.blokk("c2", claude_kor=False, kv=kv) == ""
    assert "forint-elemzést" in E.blokk("c2", claude_kor=True, kv=kv)


def test_modellhiba_nem_ir_es_nem_dob():
    kv = pgtar.MemKv()
    assert _run(E.frissit("c3", _sorok(14), chat=Chat(hiba="overloaded"), kv=kv)) is None
    assert E.olvas("c3", kv) == {}


def test_a_plafon_tartja():
    kv = pgtar.MemKv()
    b = _run(E.frissit("c4", _sorok(14), chat=Chat(valasz="x" * 10_000), kv=kv))
    assert len(b["szoveg"]) == E.MAX_KAR


def test_ures_blokk_ha_nincs_osszefoglalo():
    assert E.blokk("nincs-ilyen", claude_kor=True, kv=pgtar.MemKv()) == ""


# ── a Feldwebel-körben: az összefoglaló a mostani üzenet előtt, a cache-töréspont mögött ─────────────────────────

from tests.test_karcsu import kor  # noqa: E402,F401 — a költségőr kör-fixture-je (élő kör, elkapott kapu)


def test_a_kor_latja_az_osszefoglalot_a_mag_utan(kor, monkeypatch):
    futtat, responder = kor
    kv = pgtar.MemKv()
    kv.ir(E._kulcs("42"), {"szoveg": "DÖNTÉS: a heti riport hétfőn megy.", "eddig": "", "vedett": False})
    monkeypatch.setattr(pgtar, "kv", lambda: kv)
    monkeypatch.setattr(E, "frissit_hatterben", lambda *a, **kw: None)
    p, _ = futtat("Mi volt a riporttal?")
    msgs = p["messages"]
    hol = [i for i, m in enumerate(msgs) if m["role"] == "system" and "KORÁBBI BESZÉLGETÉS" in str(m["content"])]
    assert hol, "az összefoglaló nem került a körbe"
    assert hol[0] > 0 and "DÖNTÉS: a heti riport hétfőn megy." in msgs[hol[0]]["content"]
    assert "KORÁBBI BESZÉLGETÉS" not in str(msgs[0]["content"]), "a mag (cache-elt rész) nem változhat"
