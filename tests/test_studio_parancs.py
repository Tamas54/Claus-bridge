"""A `studio` parancslista alakja (studio_parancs.py, Faber #46, 12-14).

A hiba a nyomban (12-08, a Láncreakció-felkészítő köre): a Feldwebel háromszor hívta a `studio` → `wordcraft`-ot, és
mindháromszor a parancsok ALAKJA bukott:
  1. „text.paragraphs: … nothing to insert” — a paraméter `params` nélkül, laposan;
  2. „Command id missing: {'text.paragraphs': {'paragraphs': [...]}}” — a parancsnév kulcsként;
  3. „unknown command `p1`” — lépés-címke az `id`-ben, a parancsnév kulcsként.
A tesztben a Studio elfogadási szabálya (`_studio_elfogadja`) a Studio kódjának másolata
(ai-conversioneditor `app/tools/wordcraft.py` `expand` + `_cmd_arg`, `app/tools/crafts.py` `split_command`).
Hálózat nincs: a `kulso_mcp.nyers_hiv` helyén álszerver.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import studio_parancs as S


def _run(coro):
    return asyncio.run(coro)


def _studio_elfogadja(c) -> bool:
    """A Studio szabálya: szöveg („id={json}”) vagy {"command"|"id": név, "params": {...}}; a text.paragraphs-nál a
    `paragraphs` lista vagy a nem üres `text` kell (különben „nothing to insert”). A név pontozott parancs."""
    if isinstance(c, str):
        return bool(c.strip())
    nev = c.get("command") or c.get("id")
    if not nev or not S._nev_e(nev):
        return False
    p = c.get("params") or {}
    if nev == "text.paragraphs":
        return isinstance(p.get("paragraphs"), list) or bool(str(p.get("text") or "").strip())
    return True


BEKEZDESEK = ["Felkészítő – Láncreakció, Hír TV, 2026. dec. 9. (szerda) 13–14, élő", "Témák"]

#: a 12-08-i három bukott alak (a nyom hibaszövegéből visszafejtve)
BUKOTT = [
    {"command": "text.paragraphs", "paragraphs": BEKEZDESEK},                 # 1. lapos paraméter
    {"text.paragraphs": {"paragraphs": BEKEZDESEK}},                          # 2. a parancsnév kulcsként
    {"id": "p1", "text.paragraphs": {"paragraphs": BEKEZDESEK}},              # 3. lépés-címke az id-ben
]


@pytest.mark.parametrize("rossz", BUKOTT)
def test_a_12_08_i_bukott_alakok_a_studio_alakjaban_mennek_ki(rossz):
    assert not _studio_elfogadja(rossz)
    ki, jav = S.elokeszit("wordcraft", {"file_id": "f1", "commands": [rossz]})
    c = ki["commands"][0]
    assert _studio_elfogadja(c), c
    assert c == {"command": "text.paragraphs", "params": {"paragraphs": BEKEZDESEK}}
    assert jav and ki["file_id"] == "f1"


@pytest.mark.parametrize("rossz,jo", [
    ({"command": "text.paragraphs", "params": {"paragraphs": "első\nmásodik"}},
     {"command": "text.paragraphs", "params": {"text": "első\nmásodik"}}),
    ({"command": "text.paragraphs", "params": {"text": ["a", "b"]}},
     {"command": "text.paragraphs", "params": {"paragraphs": ["a", "b"]}}),
    ({"cmd": "format.bold", "args": {"value": True}}, {"command": "format.bold", "params": {"value": True}}),
    ({"name": "edit.goto", "paragraph": 3}, {"command": "edit.goto", "params": {"paragraph": 3}}),
    ({"text.insert": "szia"}, {"command": "text.insert", "params": {"text": "szia"}}),
    ({"para.normal": {}}, {"command": "para.normal"}),
])
def test_a_tobbi_felrecimkezes_is_helyre_kerul(rossz, jo):
    c, jav = S.normal_parancs(rossz)
    assert c == jo and jav and _studio_elfogadja(c)


def test_a_jo_alak_erintetlen_ugyanaz_az_objektum():
    jo = [{"command": "review.trackChanges", "params": {"value": True}},
          {"command": "select.text", "params": {"text": "régi"}},
          {"id": "text.insert", "params": {"text": "új"}},
          'text.insert={"text": "x"}',
          {"command": "para.normal"},
          {"command": "text.paragraphs", "params": {"paragraphs": ["a"]}}]
    par = {"file_id": "f1", "commands": jo}
    ki, jav = S.elokeszit("wordcraft", par)
    assert ki is par and jav == []


def test_a_gepi_ut_parancsai_erintetlenek():
    # a Bridge saját, gépi wordcraft-útja (dontes_szimulator.wordcraft_parancsok) üres `params`-szal is küld: marad
    par = {"commands": [{"command": "para.normal", "params": {}}, {"command": "text.insert", "params": {"text": "x"}},
                        {"command": "caret.docEnd", "params": {}}]}
    assert S.elokeszit("wordcraft", par) == (par, [])


def test_amit_nem_ert_valtozatlan_marad():
    for c in ({"foo": 1}, {"id": "p1"}, {"a.b": 1, "c.d": 2}, {"text.insert": 5}, 42):
        assert S.normal_parancs(c) == (c, None)


def test_csak_a_parancsos_eszkozoknel_es_commands_mellett():
    par = {"commands": [{"text.insert": {"text": "x"}}]}
    assert S.elokeszit("files", par) == (par, [])
    assert S.elokeszit("wordcraft", {"read": "text", "file_id": "f"}) == ({"read": "text", "file_id": "f"}, [])
    assert S.elokeszit("wordcraft", None) == (None, [])
    for e in ("photocraft", "vectorcraft", "office"):
        assert S.elokeszit(e, par)[0]["commands"] == [{"command": "text.insert", "params": {"text": "x"}}]


def test_szovegkent_kuldott_lista_es_egyetlen_parancs():
    ki, jav = S.elokeszit("wordcraft", {"commands": json.dumps([{"command": "text.insert", "text": "x"}])})
    assert ki["commands"] == [{"command": "text.insert", "params": {"text": "x"}}] and len(jav) == 2
    ki, jav = S.elokeszit("wordcraft", {"commands": {"command": "text.insert", "params": {"text": "x"}}})
    assert ki["commands"] == [{"command": "text.insert", "params": {"text": "x"}}] and jav
    par = {"commands": "nem json"}
    assert S.elokeszit("wordcraft", par) == (par, [])


def test_bukaskor_a_helyes_alak_jon_a_hiba_marad():
    import hopsz
    hiba = json.dumps({"hiba": "Error executing tool wordcraft: Command id missing: {'x': 1}",
                       "sema": {"type": "object"}})
    ki = json.loads(S.kiegeszit("wordcraft", hiba, []))
    assert ki["hiba"].startswith("Error executing tool") and '"command": "text.paragraphs"' in ki["helyes_alak"]
    assert hopsz.hiba_szoveg(json.dumps(ki))          # a nyom és a HOPSZ ugyanúgy hibának látja


def test_a_jo_valasz_bajtra_valtozatlan_a_javitas_kimondva():
    jo = '{"file_id": "f2", "edit_url": "https://x/e/f2", "steps": []}'
    assert S.kiegeszit("wordcraft", jo, []) is jo
    ki = json.loads(S.kiegeszit("wordcraft", jo, ["text.paragraphs: a paraméterek a params-ba"]))
    assert ki["file_id"] == "f2" and ki["bridge_javitas"] == ["text.paragraphs: a paraméterek a params-ba"]
    csonka = '{"file_id": "f2", "steps": [{"ok": tr'
    assert S.kiegeszit("wordcraft", csonka, ["x"]) == csonka
    assert S.kiegeszit("files", '{"hiba": "x"}', []) == '{"hiba": "x"}'


def test_a_studio_hivasa_a_javiton_at_megy(monkeypatch):
    import kulso_mcp
    kapott = []

    async def nyers(nev, eszkoz, parameterek, *, max_kar=0, utomunka=None):
        kapott.append((nev, eszkoz, parameterek))
        if not all(_studio_elfogadja(c) for c in (parameterek or {}).get("commands") or []):
            return json.dumps({"hiba": "Error executing tool wordcraft: Command id missing"})
        return json.dumps({"file_id": "uj", "edit_url": "https://studio/e/uj"})
    monkeypatch.setattr(kulso_mcp, "nyers_hiv", nyers)

    # a 12-08-i három hívás most átmegy
    for rossz in BUKOTT:
        v = json.loads(_run(kulso_mcp.hiv("studio", "wordcraft", {"file_id": "f1", "commands": [rossz]})))
        assert v["file_id"] == "uj" and v["bridge_javitas"]
    # amit nem ért: a Studio hibája kimondva jön vissza, a helyes alakkal
    v = json.loads(_run(kulso_mcp.hiv("studio", "wordcraft", {"commands": [{"id": "p1"}]})))
    assert v["hiba"] and "helyes_alak" in v
    # a súgó, más Studio-eszköz és más szerver érintetlen
    for nev, eszkoz, par in (("studio", kulso_mcp.SUGO, {"nev": "wordcraft"}), ("studio", "files", {"action": "list"}),
                             ("medical", "x", {"commands": [{"text.insert": "x"}]})):
        kapott.clear()
        _run(kulso_mcp.hiv(nev, eszkoz, par))
        assert kapott == [(nev, eszkoz, par)]
