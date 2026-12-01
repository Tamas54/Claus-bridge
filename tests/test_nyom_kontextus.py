"""12-01 — a kör nyomában a bemenet bontása (OpenClaw system-prompt-report tanulsága): rendszer / eszközök / előzmény /
eszközeredmény, a halasztott eszköz csak darabszám; a kör legnagyobb hívásáé marad."""
import nyom

_ESZKOZ = {"type": "function", "function": {"name": "web_search", "description": "x" * 100, "parameters": {}}}


def _payload(elozmeny="kérdés", eredmeny="", halasztott=2):
    msgs = [{"role": "system", "content": "R" * 300}, {"role": "user", "content": elozmeny}]
    if eredmeny:
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"function": {"arguments": '{"q":"a"}'}}]},
                 {"role": "tool", "content": eredmeny}]
    return {"messages": msgs, "tools": [_ESZKOZ] + [{**_ESZKOZ, "defer_loading": True}] * halasztott}


def test_bontas_reszenkent():
    b = nyom.kontextus_bontas(_payload(eredmeny="E" * 1000))
    assert b["rendszer"] == 300 and b["eszkoz_eredmeny"] == 1000
    assert b["elozmeny"] == len("kérdés") + len('{"q":"a"}')
    assert b["eszkoz_db"] == 1 and b["halasztott_db"] == 2 and 100 < b["eszkozok"] < 400, "a halasztott séma nem számít"
    assert b["osszes"] == b["rendszer"] + b["eszkozok"] + b["elozmeny"] + b["eszkoz_eredmeny"]
    assert b["becsult_token"] == int(b["osszes"] / 3.5)


def test_anthropic_system_mezo_es_reszlista():
    b = nyom.kontextus_bontas({"system": "S" * 50, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "abc"}, {"type": "text", "text": "de"}]}]})
    assert b["rendszer"] == 50 and b["elozmeny"] == 5 and b["eszkozok"] == 0


def test_a_kor_legnagyobb_hivasa_marad():
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "kérdés", tar=tar) as gy:
        nyom.kontextus(_payload(eredmeny="E" * 5000))
        nyom.kontextus(_payload())
        gy.valasz = "válasz"
    j = gy.nyom.jelek
    assert j["kontextus_hivas"] == 2 and j["kontextus"]["eszkoz_eredmeny"] == 5000


def test_kor_nelkul_es_rossz_bemenetre_csendes():
    nyom.kontextus(_payload())          # nincs aktív kör
    nyom.kontextus(None)                # type: ignore[arg-type]
