"""12-07 este — KÖZÖS HELYZETKÉP. A Kommandant: „web claus nem tudja, hogy miről beszéltem feldwebellel - esetleg te,
hogy Coordinatorral -vagy épp faberrel - erre lenne valamilyen megoldásunk?” — és: „a 10 percet kicsit túl sűrűnek
érzem” (legfeljebb óránként, csak ha volt új üzenet)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import helyzetkep as H
import pgtar

MOST = datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc)


def _run(c):
    return asyncio.run(c)


class Chat:
    def __init__(self, valasz="Feldwebel: Chania-út, 2+2 fő; az utazási ügynök fut.\nFaber: #34 élesítve.", hiba=None):
        self.hivasok, self.valasz, self.hiba = [], valasz, hiba

    async def __call__(self, payload, *, purpose=""):
        self.hivasok.append((purpose, payload))
        if self.hiba:
            return None, {"code": self.hiba}, []
        return {"choices": [{"message": {"content": self.valasz}}], "model": "claude-sonnet-5-5"}, None, []


def _uzen(get_db, sorok):
    c = get_db()
    for ts, k, r, t, m in sorok:
        c.execute("INSERT INTO messages (timestamp, sender, recipient, subject, message) VALUES (?, ?, ?, ?, ?)",
                  (ts, k, r, t, m))
    c.commit()
    c.close()


def _ugynok(get_db, nev):
    c = get_db()
    cur = c.execute("INSERT INTO pyramid_recipes (name, description, prompt_template, created_by, created_at, "
                    "updated_at) VALUES (?, ?, '{}', 'x', '2026-12-07', '2026-12-07')",
                    ("ugynok_" + nev.lower().replace(" ", "-"), json.dumps({"nev": nev})))
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid


def _ts(perc):
    return (MOST - timedelta(minutes=perc)).isoformat()


def test_a_csatornak_es_ami_kimarad():
    n = {"ugynok:34": "Utazás – Chania"}
    assert H.csatorna("feldwebel-deepseek", "kommandant", "Re: Feldwebel válasz") == "Feldwebel"
    assert H.csatorna("kommandant", "bridge", "Telegram: x") == "Kommandant (Telegram, kabin)"
    assert H.csatorna("kommandant-telegram", "faber", "faber:szandek") == "Kommandant → Faber"
    assert H.csatorna("ugynok:34", "ugynok:34", "ugynok:futas", n) == "Ügynök: Utazás – Chania"
    assert H.csatorna("ugynok:34", "ugynok:34", "ugynok:utasitas", n) == "Kommandant → ügynök: Utazás – Chania"
    assert H.csatorna("feladat:13", "kommandant", "Feladat #F13 · kerdes") == "Coordinator (feladat-főkönyv)"
    assert H.csatorna("cli-claus", "web-claus", "#3883") == "cli-Claus → web-Claus"
    assert H.csatorna("faber", "kommandant", "faber:uzenet") == "Faber"
    for k, r, t in (("capture-daemon", "kommandant", "📧 Gmail: x"), ("futar", "futar-valasz", "futar:valasz"),
                    ("feldwebel", "futar", "futar:tudasbazis"), ("cli-claus", "kommandant", "hálózat-őr: kiesés"),
                    ("ugynok:34", "ugynok:34", "ugynok:esemeny"), ("nachtschicht", "nachtschicht", "x"),
                    ("cron:7", "kommandant", "x"), ("ismeretlen", "kommandant", "x")):
        assert H.csatorna(k, r, t) is None, (k, t)


def test_az_anyag_csatornankent_olvashato_es_az_ugynok_jelentesebol_az_osszegzes(get_db):
    rid = _ugynok(get_db, "Utazás – Chania")
    _uzen(get_db, [
        (_ts(50), "kommandant", "bridge", "Telegram: üzenet", "Négyen mennénk Krétára márciusban"),
        (_ts(49), "capture-daemon", "kommandant", "📧 Gmail: hírlevél", "reklám"),
        (_ts(48), f"ugynok:{rid}", f"ugynok:{rid}", "ugynok:futas",
         json.dumps({"allapot": "kesz", "osszegzes": "Ajánlott: Tellus City, 282 588 Ft. " + "x" * 2000})),
        (_ts(47), "faber", "kommandant", "faber:uzenet", json.dumps({"szoveg": "#34 élesítve"}))])
    sorok, utolso = H.anyag(get_db(), 0, MOST)
    assert len(sorok) == 3 and utolso == 4
    assert sorok[0].endswith("Kommandant (Telegram, kabin): Négyen mennénk Krétára márciusban")
    assert "Ügynök: Utazás – Chania: Ajánlott: Tellus City, 282 588 Ft." in sorok[1] and sorok[1].endswith("…")
    assert len(sorok[1]) < H.ANYAG_KAR + 60 and "Faber: #34 élesítve" in sorok[2]
    assert H.anyag(get_db(), utolso, MOST) == ([], 4)                       # nincs új


def test_legfeljebb_oranként_es_csak_uj_uzenetnel_kerésre_azonnal(get_db):
    kv, chat = pgtar.MemKv(), Chat()
    _uzen(get_db, [(_ts(30), "kommandant", "bridge", "Telegram: x", "Kettesben mennénk Olaszországba")])
    b = _run(H.frissit(get_db, chat=chat, kv=kv, most=MOST))
    assert b and b["eddig_id"] == 1 and "Chania-út" in b["szoveg"] and len(chat.hivasok) == 1
    purpose, payload = chat.hivasok[0]
    assert purpose == H.CEL and "Kettesben mennénk Olaszországba" in payload["messages"][1]["content"]
    # 20 perc múlva, új üzenettel: még nem esedékes
    _uzen(get_db, [(_ts(10), "feldwebel-deepseek", "kommandant", "Re: Feldwebel válasz", "Elindítottam az ügynököt")])
    assert _run(H.frissit(get_db, chat=chat, kv=kv, most=MOST + timedelta(minutes=20))) is None
    # kérésre azonnal, az előző helyzetképpel együtt
    b2 = _run(H.frissit(get_db, chat=chat, kv=kv, kenyszer=True, most=MOST + timedelta(minutes=21)))
    assert b2["eddig_id"] == 2 and "EDDIGI HELYZETKÉP:\nFeldwebel: Chania-út" in chat.hivasok[1][1]["messages"][1]["content"]
    # egy óra múlva, de új üzenet nélkül: nincs modellhívás
    assert _run(H.frissit(get_db, chat=chat, kv=kv, most=MOST + timedelta(hours=2))) is None and len(chat.hivasok) == 2
    # csak kimaradó sor jött (levél): nincs modellhívás, de a kurzor lép
    _uzen(get_db, [(_ts(-200), "capture-daemon", "kommandant", "📧 Gmail: x", "reklám")])
    assert _run(H.frissit(get_db, chat=chat, kv=kv, most=MOST + timedelta(hours=3))) is None
    assert kv.olvas(H.KV_KULCS)["eddig_id"] == 3 and len(chat.hivasok) == 2


def test_modellhiba_nem_ir_es_a_plafon_tart(get_db):
    kv = pgtar.MemKv()
    _uzen(get_db, [(_ts(5), "kommandant", "bridge", "Telegram: x", "kérdés")])
    assert _run(H.frissit(get_db, chat=Chat(hiba="overloaded"), kv=kv, most=MOST)) is None and not kv.olvas(H.KV_KULCS)
    b = _run(H.frissit(get_db, chat=Chat(valasz="y" * 5000), kv=kv, most=MOST))
    assert len(b["szoveg"]) == H.MAX_KAR


def test_csak_claude_korbe_kerul():
    kv = pgtar.MemKv()
    assert H.blokk(claude_kor=True, kv=kv) == ""
    kv.ir(H.KV_KULCS, {"szoveg": "Faber: #34 élesítve.", "frissitve": MOST.isoformat()})
    assert "KÖZÖS HELYZETKÉP" in H.blokk(claude_kor=True, kv=kv) and "Faber: #34 élesítve." in H.blokk(claude_kor=True, kv=kv)
    assert H.blokk(claude_kor=False, kv=kv) == ""            # a forrás SiliconFlow elől elzárt


def test_az_mcp_eszkoz_kerere_frissit_es_kimondja_az_idot(get_db, monkeypatch):
    kv, chat = pgtar.MemKv(), Chat()
    monkeypatch.setattr(pgtar, "kv", lambda: kv)
    import llm_kapu
    monkeypatch.setattr(llm_kapu, "chat", chat)
    hatter = []
    monkeypatch.setattr(H, "frissit_hatterben", lambda gd: hatter.append(gd))
    assert _run(H.eszkoz(get_db))["helyzetkep"] is None and hatter == [get_db]   # azonnal válaszol, a frissítés háttérben
    _uzen(get_db, [(_ts(5), "web-claus", "cli-claus", "kérdés", "Mit beszélt a Kommandant a Feldwebellel?")])
    v = _run(H.eszkoz(get_db, frissits=True))
    assert v["most_frissult"] and "Chania-út" in v["helyzetkep"] and v["frissitve"] and v["rovid"] == ""
    v2 = _run(H.eszkoz(get_db))
    assert not v2["most_frissult"] and v2["helyzetkep"] == v["helyzetkep"] and len(chat.hivasok) == 1


# ── a Feldwebel-körben: a helyzetkép a mag után, a töréspont mögött ─────────────────────────────────────────────

from tests.test_karcsu import kor  # noqa: E402,F401 — a költségőr kör-fixture-je (élő kör, elkapott kapu)


def test_a_feldwebel_kor_latja_a_kozos_helyzetkepet(kor, monkeypatch):
    futtat, responder = kor
    kv = pgtar.MemKv()
    kv.ir(H.KV_KULCS, {"szoveg": "Coordinator: az F13-as ügy a Kommandant válaszára vár.",
                       "frissitve": datetime.now(timezone.utc).isoformat()})
    monkeypatch.setattr(pgtar, "kv", lambda: kv)
    monkeypatch.setattr(H, "frissit_hatterben", lambda *a, **kw: None)
    p, _ = futtat("Mi a helyzet az F13-mal?")
    msgs = p["messages"]
    hol = [i for i, m in enumerate(msgs) if m["role"] == "system" and "KÖZÖS HELYZETKÉP" in str(m["content"])]
    assert hol and hol[0] > 0 and "F13-as ügy" in msgs[hol[0]]["content"]
    assert "KÖZÖS HELYZETKÉP" not in str(msgs[0]["content"]), "a mag (cache-elt rész) nem változhat"


def test_a_gep_rest_utja_vedett():
    """A cli-Claus hookja munkáskulccsal olvassa (`X-Bridge-Key`) — belépés vagy kulcs nélkül nem nyílik."""
    import api_kapu
    assert api_kapu.vedett_e("/api/helyzetkep")


def test_az_ures_csatorna_kimarad_es_a_fabernek_rovid_sor_jon(get_db):
    """A Kommandant (12-07): az üres csatornát „nem kell kiírni”; „Fabernek … csak tényleg valami rövid kell”."""
    kv = pgtar.MemKv()
    _uzen(get_db, [(_ts(5), "faber", "kommandant", "faber:uzenet", "#34 élesítve")])
    chat = Chat(valasz="Faber: #34 élesítve.\n\nRÖVID: a #34 (echolot ReadTimeout) élesítve; cli-Claus a helyzetképen dolgozik.")
    b = _run(H.frissit(get_db, chat=chat, kv=kv, most=MOST))
    assert b["szoveg"] == "Faber: #34 élesítve." and b["rovid"].startswith("a #34 (echolot ReadTimeout) élesítve")
    rendszer = chat.hivasok[0][1]["messages"][0]["content"]
    assert "üres csatornát NE írd ki" in rendszer and "RÖVID:" in rendszer
    assert "RÖVID" not in H.blokk(claude_kor=True, kv=kv)                # a Feldwebel a teljeset látja, a sort nem
    assert H.szetvalaszt("csak helyzetkép") == ("csak helyzetkép", "")
    assert len(H.szetvalaszt("x\nRÖVID: " + "y" * 900)[1]) == H.ROVID_KAR
