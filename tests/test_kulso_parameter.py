"""A LEXONOMICS HÍVÁSÁNAK PARAMÉTEREI (Faber #59, 12-28) — a jó szándékú hívás elsőre lefut, a hiba oka a nyomba kerül.

Memóriabeli FastMCP-szerver a Lexonomics elfogadási szabályaival (`app/law/tools.py`: `q: 1 to 300 characters.`,
`limit: from 1 to 20.`, `date: a date in the form YYYY-MM-DD.`) és hibaborítékával. Hálózat nincs.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date as _date

import pytest
from fastmcp import Client, FastMCP
from fastmcp.tools.tool import Tool, ToolResult

import hasznalat
import kulso_mcp as k
import kulso_parameter as kp
import nyom

HIVASOK: list[tuple[str, dict]] = []
SEMA_SEARCH = {"type": "object", "required": ["q"], "properties": {
    "q": {"type": "string"}, "date": {"type": "string"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10}}}
SEMA_PROVISION = {"type": "object", "required": ["path"], "properties": {
    "path": {"type": "string"}, "date": {"type": "string"}}}


def _itelet(nev: str, a: dict) -> str | None:
    """A Lexonomics szabályai: a hiba szövege, vagy None."""
    if nev == "search" and not str(a.get("q") or "").strip():
        return "q: 1 to 300 characters."
    if nev == "provision" and not str(a.get("path") or "").strip():
        return "path: a corpus path from search (tv/2012/1/0066.md) or one citation (Mt. 66. §)."
    if not 1 <= int(a.get("limit", 10)) <= 20:
        return "limit: from 1 to 20."
    if a.get("date"):
        try:
            _date.fromisoformat(a["date"])
        except ValueError:
            return "date: a date in the form YYYY-MM-DD."
    return None


class LexoEszkoz(Tool):
    async def run(self, arguments: dict) -> ToolResult:
        HIVASOK.append((self.name, dict(arguments)))
        hiba = _itelet(self.name, arguments)
        if hiba:
            from fastmcp.exceptions import ToolError
            raise ToolError(json.dumps({"error": hiba, "disclaimer": {"hu": "Nem hiteles jogforrás."},
                                        "sources": [{"name": "NJT", "url": "https://njt.jog.gov.hu"}]}))
        return ToolResult(content=json.dumps({"query": arguments, "text_hits": ["Ptk. 6:519. §"]}))


szerver = FastMCP("lexo-teszt")
for _n, _s in (("search", SEMA_SEARCH), ("provision", SEMA_PROVISION)):
    szerver.add_tool(LexoEszkoz(name=_n, description=_n, parameters=_s))


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def tiszta(monkeypatch):
    def urit():
        k._LISTAK.clear()
        k._HIBAK.clear()
        k.gyorsitotar_urit()
        HIVASOK.clear()
    urit()
    monkeypatch.setattr(k, "_kliens", lambda nev: Client(szerver))
    monkeypatch.setenv("LEXONOMICS_MCP_KEY", "nxk_teszt")
    monkeypatch.delenv("KULSO_MCP_GYORSITOTAR", raising=False)
    yield
    urit()


def _feldwebel(args: dict) -> dict:
    from feldwebel import responder
    return json.loads(_run(responder._execute_tool("lexonomics", args, None)))


@pytest.mark.parametrize("args, kiment", [
    ({"eszkoz": "search", "parameterek": '{"q": "kártérítés"}'}, {"q": "kártérítés"}),           # JSON szövegként
    ({"eszkoz": "search", "q": "kártérítés"}, {"q": "kártérítés"}),                              # laposan
    ({"eszkoz": "search", "parameterek": {}, "q": "kártérítés"}, {"q": "kártérítés"}),
    ({"eszkoz": "search", "parameterek": {"query": "kártérítés"}}, {"q": "kártérítés"}),         # másik név
    ({"eszkoz": "provision", "parameterek": {"citation": "Mt. 66. §"}}, {"path": "Mt. 66. §"}),
    ({"eszkoz": "search", "parameterek": {"q": "x", "limit": 50}}, {"q": "x", "limit": 20}),     # határon túl
    ({"eszkoz": "provision", "parameterek": {"path": "Mt. 66. §", "date": "2026. 12. 28."}},
     {"path": "Mt. 66. §", "date": "2026-12-28"}),
])
def test_a_jo_szandeku_hivas_elsore_lefut(args, kiment):
    v = _feldwebel(args)
    assert "hiba" not in v and v["text_hits"] == ["Ptk. 6:519. §"]
    assert HIVASOK == [(args["eszkoz"], kiment)]


def test_az_igazitas_kimondva_a_jo_hivas_erintetlen():
    v = _feldwebel({"eszkoz": "search", "parameterek": {"query": "x", "limit": 50}})
    assert v["bridge_javitas"] == "query → q; limit: 50 → 20 (a szerver határa)"
    # a gyorsítótárból jövő ismétlésnél is, és a tiszta hívás nem örökli meg
    assert "bridge_javitas" in _feldwebel({"eszkoz": "search", "parameterek": {"query": "x", "limit": 50}})
    assert "bridge_javitas" not in _feldwebel({"eszkoz": "search", "parameterek": {"q": "x", "limit": 20}})
    assert len(HIVASOK) == 1


def test_ami_nem_egyertelmu_hiba_marad():
    v = _feldwebel({"eszkoz": "search", "parameterek": {"query": "a", "kifejezes": "b"}})      # két jelölt
    assert v["hiba"] == "q: 1 to 300 characters." and v["sema"]["required"] == ["q"]           # a boríték nélkül
    assert "hiba" in _feldwebel({"eszkoz": "search", "parameterek": "nem json"})
    p, j = kp.igazit({"date": "2026. 13. 45.", "limit": True}, SEMA_SEARCH)
    assert p == {"date": "2026. 13. 45.", "limit": True} and j == []


def test_mas_szervernel_csak_az_megy_ki_amit_a_bizalmi_kapu_latott():
    """A kapu az objektum alakú `parameterek`-et ítéli meg: író szervernél a szöveg és a lapos mező nem bontható ki."""
    lapos = {"eszkoz": "files", "action": "delete"}
    for nev in k.SZERVEREK:
        if nev != "lexonomics":
            assert k.hivas_parameterei(nev, lapos) is None, nev
            assert k.hivas_parameterei(nev, {"parameterek": '{"action": "delete"}'}) == '{"action": "delete"}', nev
    import bizalom
    kerok = [n for n, s in k.SZERVEREK.items() if s.get("parameter_igazitas")]
    assert kerok == ["lexonomics"] and bizalom.osztaly("lexonomics", {"eszkoz": "search"}) == "olvas"


def test_az_sf_ugynok_utja_is_kibont():
    import server
    v = json.loads(_run(server._dispatch_subagent_tool("lexonomics", {"eszkoz": "search", "parameterek": '{"q": "x"}'})))
    assert "hiba" not in v and HIVASOK == [("search", {"q": "x"})]


def test_a_hiba_oka_a_nyomba_es_a_hasznalatba_ertek_nelkul():
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "mi a Ptk. 6:519?", tar=tar):
        for p in ({"scope": "titkos-ertek"}, {"q": "jó"}, {"q": "jó2"}):
            nyom.eszkoz_eredmeny("lexonomics", _run(k.hiv("lexonomics", "search", p)))
    n = tar.listaz()[-1]
    assert n.eszkoz_hibak == ["lexonomics"]
    assert n.jelek["eszkoz_hiba_ok"] == {"lexonomics": ["search(scope): q: 1 to 300 characters."]}
    f = hasznalat.faber_hasznalat(tar=tar, ismert=[])
    assert f["hibas"][0]["hiba_okok"] == [["search(scope): q: 1 to 300 characters.", 1]]


def test_a_halozati_hiba_nem_ok_es_kor_nelkul_nem_dob():
    nyom.eszkoz_hiba_ok("lexonomics", "q: 1 to 300 characters.")                                # nincs kör
    tar = nyom.MemNyomtar()
    with nyom.kor("feldwebel/telegram", "x", tar=tar):
        nyom.eszkoz_hiba_ok("lexonomics", "ConnectTimeout: timed out")
    assert "eszkoz_hiba_ok" not in tar.listaz()[-1].jelek
