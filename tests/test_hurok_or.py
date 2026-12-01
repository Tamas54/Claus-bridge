"""12-01 — HUROK-ŐR (OpenMausBot repeat-detector, OpenClaw tool-loop-detection): az azonos eszközhívás a harmadiktól
figyelmeztet, az ötödiktől nem fut le — a Feldwebel, a feladat-ügynök/főkönyv és a rizsrakéta hurkában egyaránt."""
import asyncio
import json

import kivonat


def _run(c):
    return asyncio.run(c)


def test_kulcs_normalizal():
    assert kivonat.hurok_kulcs("web_search", {"query": "a  b", "n": 1}) == \
        kivonat.hurok_kulcs("web_search", {"n": 1, "query": "a b"})
    assert kivonat.hurok_kulcs("web_search", {"query": "a"}) != kivonat.hurok_kulcs("web_search", {"query": "b"})


def test_figyelmeztet_majd_megall():
    t = kivonat.EredmenyTar()
    a = {"query": "forint árfolyam"}
    for i in range(1, kivonat.HUROK_ALLJ):
        assert t.hurok("web_search", a) is None, f"a(z) {i}. hívást megállította"
        fig = _run(t.feldolgoz("web_search", a, "eredmény"))
        assert ("HUROK-ŐR" in fig) == (i >= kivonat.HUROK_FIGYEL), (i, fig)
    v = json.loads(t.hurok("web_search", a))
    assert "NEM futtatom" in v["error"] and t.hurok_megallitva == 1


def test_mas_parameter_nem_szamit_ismetlesnek():
    t = kivonat.EredmenyTar()
    for i in range(10):
        assert t.hurok("web_search", {"query": f"kérdés {i}"}) is None
    assert t.hurok_megallitva == 0


def test_lapozo_nem_szamit():
    t = kivonat.EredmenyTar()
    for _ in range(10):
        assert t.hurok(kivonat.LAPOZ_NEV, {"azon": "e1", "resz": 1}) is None


def test_feladat_ugynok_hurka_nem_futtatja_az_otodiket(monkeypatch):
    import nachtschicht as ns
    futott = []

    async def vegrehajto(n, a, modell):
        futott.append(n)
        return json.dumps({"ok": True})

    hivas = {"id": "x", "type": "function", "function": {"name": "web_search", "arguments": json.dumps({"query": "q"})}}
    korok = iter([{"model": "m", "choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [hivas]}}]}]
                 * 6 + [{"model": "m", "choices": [{"message": {"role": "assistant", "content": "KÉSZ"}}]}])

    class Szamla:
        async def hiv(self, chat, payload, purpose, **kw):
            return next(korok)

    szoveg, _ = _run(ns._hurok([{"role": "system", "content": "f"}, {"role": "user", "content": "k"}],
                               [{"type": "function", "function": {"name": "web_search", "parameters": {}}}],
                               purpose="teszt", szamla=Szamla(), chat=None, vegrehajto=vegrehajto, max_kor=8))
    assert szoveg == "KÉSZ"
    assert len(futott) == kivonat.HUROK_ALLJ - 1, f"{len(futott)} azonos hívás futott le"


def test_rizsraketa_hurka_nem_futtatja_az_otodiket(monkeypatch):
    import server
    futott = []

    async def dispatch(nev, args):
        futott.append(nev)
        return json.dumps({"ok": True})

    async def defs():
        return [{"type": "function", "function": {"name": "web_search", "parameters": {}}}]

    hivas = {"id": "x", "type": "function", "function": {"name": "web_search", "arguments": json.dumps({"query": "q"})}}
    valaszok = iter([{"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [hivas]},
                                   "finish_reason": "tool_calls"}]}] * 6
                    + [{"choices": [{"message": {"role": "assistant", "content": "KÉSZ"}, "finish_reason": "stop"}]}])

    async def sf_chat(*a, **kw):
        return next(valaszok), None, []

    monkeypatch.setattr(server, "_dispatch_subagent_tool", dispatch)
    monkeypatch.setattr(server, "subagent_tool_defs", defs)
    monkeypatch.setattr(server, "sf_chat", sf_chat, raising=False)
    monkeypatch.setattr(server, "SUBAGENT_TOOL_NAMES", ("web_search",))
    szoveg = _run(server._rizs_eszkozhurok("m", [{"role": "user", "content": "k"}], purpose="teszt", max_kor=8,
                                           max_hivas=20, ido_s=60))[0]
    assert szoveg == "KÉSZ"
    assert len(futott) == kivonat.HUROK_ALLJ - 1, f"{len(futott)} azonos hívás futott le"


# ── 12-01: ZÁRÓ LÉPÉS — eszközkörök után üres válasz helyett jelentés abból, ami megvan ─────

def test_ures_zaro_valasz_utan_meg_egyszer_kerdez_eszkoz_nelkul():
    import nachtschicht as ns
    hivas = {"id": "x", "type": "function", "function": {"name": "web_fetch", "arguments": json.dumps({"url": "u"})}}
    korok = iter([{"model": "m", "choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [hivas]}}]},
                  {"model": "m", "choices": [{"message": {"role": "assistant", "content": "  "}}]},     # üres zárás
                  {"model": "m", "choices": [{"message": {"role": "assistant", "content": "JELENTÉS: 6 sor, 2 hiány"}}]}])
    payloadok = []

    class Szamla:
        async def hiv(self, chat, payload, purpose, **kw):
            payloadok.append(payload)
            return next(korok)

    async def vegrehajto(n, a, modell):
        return json.dumps({"content": "lap"})
    szoveg, _ = _run(ns._hurok([{"role": "system", "content": "f"}, {"role": "user", "content": "k"}],
                               [{"type": "function", "function": {"name": "web_fetch", "parameters": {}}}],
                               purpose="teszt", szamla=Szamla(), chat=None, vegrehajto=vegrehajto, max_kor=8))
    assert szoveg == "JELENTÉS: 6 sor, 2 hiány"
    zaro = payloadok[-1]
    assert zaro["messages"][-1] == {"role": "user", "content": ns.ZARO_KERES} and zaro.get("tool_choice") == "none"


def test_eszkoz_nelkuli_ures_valasznal_nincs_zaro_lepes():
    import nachtschicht as ns
    hivasok = []

    class Szamla:
        async def hiv(self, chat, payload, purpose, **kw):
            hivasok.append(payload)
            return {"model": "m", "choices": [{"message": {"role": "assistant", "content": ""}}]}
    szoveg, _ = _run(ns._hurok([{"role": "user", "content": "k"}], [], purpose="teszt", szamla=Szamla(), chat=None,
                               vegrehajto=None, max_kor=3))
    assert szoveg == "" and len(hivasok) == 1
