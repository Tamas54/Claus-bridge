"""A levél-aláírás (12-02): áprilisi sablonhiba miatt a Feldwebel és a Leutnant „Kende Tamás” nevében írt alá — a
Kommandant: „Ez a hülye rendszer valamiért Kende Tamásnak hisz.” A helyes: a Kommandant nevében Csizmadia Tamás."""
from pathlib import Path

GYOKER = Path(__file__).resolve().parent.parent


def test_sehol_nincs_kende_tamas_a_promptban_es_az_eszkozokben():
    for ut in ("feldwebel/eszkoz_ut.py", "feldwebel/responder.py", "leutnant.py", "feladat_ugynok.py",
               "coordinator.py", "nachtschicht.py", "server.py"):
        szoveg = (GYOKER / ut).read_text(encoding="utf-8")
        assert "Kende" not in szoveg, ut


def test_a_level_utmutato_a_kommandant_nevet_irja():
    from feldwebel import eszkoz_ut
    assert "Csizmadia Tamás" in eszkoz_ut.U_LEVEL
