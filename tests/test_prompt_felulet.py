# Forrás: hermes-agent tests/ci/test_prompt_surface.py @ 90f5ed2 (MIT) — a fa-összevetés és a „frissítsd és commitold” üzenet a Hermesé; a felületek a Feldwebel és a Leutnant, a bukás-próba a Bridge eszközlistáján.
"""A rögzített prompt-felület pontosan az, amit a kód renderel (prompt_felulet.py).

Hermes: „A code change that alters either must carry the regenerated snapshot, so the change shows up in review as real
prompt text and real schemas.” Nálunk: a Feldwebel és a Leutnant rendszerszövege és eszközlistája (név + séma +
sorrend). Valós előzmény: a 11-23-i ~50 ezer tokenes üzenet (2232322) és a 12-01-i 119 ezer tokenes prompt
(622e81c, web-Claus #3153). Újrarögzítés, a repó gyökeréből (a kimenete a változás összefoglalója):

    ~/Claus/claus-bridge-mcp/.venv/bin/python prompt_felulet.py rogzit
"""
from __future__ import annotations

import filecmp
import shutil

import prompt_felulet as pf


def _fa_elteresek(bal, jobb) -> list[str]:
    cmp = filecmp.dircmp(bal, jobb)
    ki = [f"csak a rögzítettben: {n}" for n in cmp.left_only] + [f"nincs rögzítve: {n}" for n in cmp.right_only]
    _, elter, hibas = filecmp.cmpfiles(bal, jobb, cmp.common_files, shallow=False)
    return ki + [f"elavult: {n}" for n in elter + hibas]


def test_a_rogzitett_prompt_felulet_naprakesz(tmp_path):
    uj = tmp_path / "prompt_felulet"
    assert pf.kirajzol(uj) == 0
    elteresek = _fa_elteresek(pf.PILLANATKEP, uj)
    assert not elteresek, (
        "A Feldwebel vagy a Leutnant rendszerszövege vagy eszközlistája változott. Rögzítsd újra, és commitold a "
        f"változással együtt (az összefoglaló a jelentésbe megy):\n    {pf.UJRAROGZITES}\n"
        + "\n".join(elteresek[:20]) + "\n\n" + pf.osszevet(pf.PILLANATKEP, uj)[:6000])


def test_atvetel_eszkozlista_valtozasra_bukik_ujrarogzites_utan_zold(tmp_path, monkeypatch):
    from feldwebel import eszkoz_ut, responder
    rogzitett, alap = tmp_path / "rogzitett", tmp_path / "alap"
    pf.ir(rogzitett, pf.kirajzol_itt())
    pf.ir(alap, pf.kirajzol_itt())
    assert _fa_elteresek(rogzitett, alap) == [] and pf.osszevet(rogzitett, alap) == ""      # determinisztikus

    # egy új mag-eszköz és egy promptsor: a felület változik → a teszt bukna
    uj_eszkoz = {"type": "function", "function": {"name": "proba_eszkoz", "description": "Egy új eszköz. " * 20,
                                                  "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}}
    monkeypatch.setattr(responder, "TOOLS", responder.TOOLS + [uj_eszkoz])
    monkeypatch.setattr(eszkoz_ut, "MAG", eszkoz_ut.MAG + ("proba_eszkoz",))
    monkeypatch.setattr(responder, "SYSTEM_PROMPT_TEMPLATE", responder.SYSTEM_PROMPT_TEMPLATE + "\nÚj szabály: próba.")
    valtozott = tmp_path / "valtozott"
    pf.ir(valtozott, pf.kirajzol_itt())
    elteresek = _fa_elteresek(rogzitett, valtozott)
    assert "elavult: eszkozok.json" in elteresek and "elavult: feldwebel.rendszer.txt" in elteresek
    osszefoglalo = pf.osszevet(rogzitett, valtozott)
    assert "`proba_eszkoz` ÚJ" in osszefoglalo and "a MAGBAN" in osszefoglalo
    assert "+Új szabály: próba." in osszefoglalo and "## feldwebel:" in osszefoglalo

    # újrarögzítés (a `rogzit` ugyanígy cseréli a mappát) → zöld
    shutil.rmtree(rogzitett)
    shutil.copytree(valtozott, rogzitett)
    assert _fa_elteresek(rogzitett, valtozott) == [] and pf.osszevet(rogzitett, valtozott) == ""


def test_az_eszkoz_sorrend_valtozasa_is_latszik(tmp_path):
    import json
    a, b = tmp_path / "a", tmp_path / "b"
    shutil.copytree(pf.PILLANATKEP, a)
    shutil.copytree(pf.PILLANATKEP, b)
    eszk = json.loads((b / pf.KOZOS_ESZKOZOK).read_text(encoding="utf-8"))
    eszk[0], eszk[1] = eszk[1], eszk[0]
    (b / pf.KOZOS_ESZKOZOK).write_text(json.dumps(eszk, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
                                       encoding="utf-8")
    assert "a SORREND változott" in pf.osszevet(a, b)


def test_a_pillanatkep_lf_es_utf8():
    for f in pf.PILLANATKEP.iterdir():
        b = f.read_bytes()
        assert b"\r\n" not in b and b.decode("utf-8"), f.name
    assert {"feldwebel", "leutnant"} <= set(__import__("json").loads((pf.PILLANATKEP / pf.JEGYZEK).read_text()))
