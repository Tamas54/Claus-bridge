"""A kabin skill-műveletei (skill_kabin.py + static/app/skillek.js, egyesítés 2026-12-02).

Mit őriz:
  1. minden kabin-JS a `ui_kabin.FAJLOK` fehérlistáján (nélküle az app.js importja 404 → az egész kabin elhasal; a
     h1-memória egyszer elfelejtette), és az app.js minden helyi importja létező, fehérlistás fájl;
  2. a skill-utak a kabin kapuja mögött vannak, és az Eljárások lapról elérhetők (az app.js hívja őket);
  3. a zár, a kitűzés, a napló, a visszavonás és az archívum a Kommandant kezével működik (memória-tárral);
  4. a Kommandantnak szóló feliratokban nincs angol Hermes-fogalom.
"""
from __future__ import annotations

import re
from pathlib import Path

import pgtar

GYOKER = Path(__file__).resolve().parent.parent
APP = GYOKER / "static" / "app"


def test_minden_kabin_js_a_feherlistan_es_az_importok_leteznek():
    import ui_kabin
    js = {p.name for p in APP.glob("*.js")}
    assert js <= set(ui_kabin.FAJLOK), f"hiányzik a FAJLOK-ból: {sorted(js - set(ui_kabin.FAJLOK))}"
    for p in APP.glob("*.js"):
        for imp in re.findall(r"from\s+'\./([\w.-]+\.js)'", p.read_text(encoding="utf-8")):
            assert imp in js and imp in ui_kabin.FAJLOK, (p.name, imp)


def test_a_skill_utak_a_kabin_kapuja_mogott_es_a_lap_hivja_oket():
    import ui_kabin
    utak = {u for u, _, _ in ui_kabin.API_UTAK if u.startswith("/api/ui/skill/")}
    assert utak == {f"/api/ui/skill/{x}" for x in ("allapot", "naplo", "visszavon", "telepit", "zarol", "kituz",
                                                   "archivaltak", "visszahoz")}
    skillek = (APP / "skillek.js").read_text(encoding="utf-8")
    for u in utak:
        assert u.rsplit("/", 1)[1] in skillek, u
    app = (APP / "app.js").read_text(encoding="utf-8")
    assert "skillMuveletek(lap" in app and app.count("skillReszlet(lap, d") == 2


def test_zar_kituzes_naplo_visszavonas_archivum(monkeypatch):
    import eljaras
    import eljaras_bekotes as EB
    import skill_kabin
    kv = pgtar.MemKv()
    t = eljaras.Eljarastar(kv)
    monkeypatch.setattr(EB, "tar_", lambda: t)
    t.ment("ksh-letolto", "KSH-tábla CSV-be", "1. tábla\n2. CSV", irhat=True, forras="teszt")
    t.ment("ksh-letolto", "KSH-tábla CSV-be, 2.", "1. tábla\n2. CSV\n3. ellenőrzés", irhat=True, forras="teszt")
    a = skill_kabin.allapot("ksh-letolto")
    assert a["zarolva"] is False and a["kituzve"] is False and a["naplo"] == 2
    assert EB.kabin_zarol("ksh-letolto", True) == {"ok": True} and skill_kabin.allapot("ksh-letolto")["zarolva"]
    assert EB.kabin_kituz("ksh-letolto", True) == {"ok": True} and skill_kabin.allapot("ksh-letolto")["kituzve"]
    naplo = EB.kabin_naplo("ksh-letolto")
    assert [e["action"] for e in naplo][:2] == ["edit", "create"] and "before" not in naplo[0]
    assert EB.kabin_visszavon(naplo[0]["id"])["ok"]                        # a Kommandant a zárolt skillt is visszavonja
    assert t.reszlet("ksh-letolto")["leiras"] == "KSH-tábla CSV-be"
    assert skill_kabin.allapot("nincs-ilyen") == {"hiba": "nincs ilyen skill"}


def test_a_feliratokban_nincs_angol_hermes_fogalom():
    tiltott = re.compile(r"\b(kanban|curator|background review|blueprint|suggestion|incident|notepad)\b", re.I)
    for nev in ("skillek.js", "javaslatok.js", "memoria.js"):
        szoveg = (APP / nev).read_text(encoding="utf-8")
        feliratok = re.findall(r"'([^'\n]*)'|`([^`\n]*)`", szoveg)
        for a, b in feliratok:
            s = a or b
            if s.startswith(("/api/", "./")) or not re.search(r"[áéíóöőúüű ]", s):
                continue                                          # út, osztálynév, azonosító — nem felirat
            assert not tiltott.search(s), (nev, s)
