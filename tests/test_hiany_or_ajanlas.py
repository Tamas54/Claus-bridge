"""HIÁNY-ŐR + AJÁNLÁSI SZABÁLY (12-01): a #30-as „Utazás-összevető” (Hurghada, csomag vs. repülő + szálloda) a keret
37%-ánál, 115 mp után leállt: „**adat hiányzik**, nem javaslom”, „egyik oldalról sem tudtam kiolvasni”, „Nem igazolt”
— és a végén „Mit tegyél, hogy a válasz kész legyen” listával a Kommandantot küldte el. A hiány-őr mintája ezeket a
kifejezéseket nem ismerte, a kiegészítő kör el sem indult. Valódi jelentés-részletből."""
from __future__ import annotations

import json

import feladat_ugynok as F
from pyramid.prompt_layers import load_ajanlasi_szabaly

JELENTES_30 = {
    "jelzes": True,
    "osszegzes": "A két oldal teljes ára nem hasonlítható össze igazolt adatból. A csomag április 2027-es dátumos árát "
                 "és a szálloda áprilisi szobaárát egyik oldalról sem tudtam kiolvasni, ezért nem mondom meg, melyik "
                 "olcsóbb.",
    "eredmeny": (
        "### Lényeg\n"
        "- **Nincs igazolt válasz arra, hogy a külön foglalás olcsóbb-e.** A csomag áprilisi dátumos árát és a "
        "szálloda április 2027-es szobaárát sem tudtam hivatalos vagy dátumos lekérésből kiolvasni.\n"
        "| Poggyász és járatidők | Nem igazolt. A Wizz-útvonaloldal 6:10-es indulást említ. | közepes |\n"
        "| Repülő | benne van (charter) | **adat hiányzik**, nem javaslom |\n"
        "| **Összesen** | 503 234 Ft + vízum | nem számolható |\n"
        "- **Hiányzik:** a csomag dátumos ára és az iroda neve, a szálloda áprilisi szobaára all inclusive-val.\n"),
}


def test_a_30_as_jelentes_hianyai_kiegeszito_kort_inditanak():
    sorok = F.hiany_sorok(json.dumps(JELENTES_30, ensure_ascii=False))
    assert len(sorok) >= 4, sorok
    egyben = " | ".join(sorok)
    for jel in ("sem tudtam", "adat hiányzik", "Nem igazolt", "Hiányzik:"):
        assert jel in egyben, jel


def test_a_teljes_valasz_nem_hiany():
    kesz = {"jelzes": True, "osszegzes": "A csomag 2 főre 503 234 Ft, a külön foglalás 541 800 Ft; a csomag olcsóbb.",
            "eredmeny": "A csomag olcsóbb 38 566 Ft-tal (Booking, wizzair.com, 2026-12-01)."}
    assert F.hiany_sorok(json.dumps(kesz, ensure_ascii=False)) == []


def test_a_mag_tiltja_a_kuldozgetest_es_megadja_a_datumos_arcimet():
    assert "SOHA ne küldd a Kommandantot" in F.MAG and "nincs „Mit tegyél” lista" in F.MAG
    assert "checkin=ÉÉÉÉ-HH-NN&checkout=ÉÉÉÉ-HH-NN&" in F.MAG and "az `utazas` eszköz" in F.MAG
    assert "`trivago`" in F.MAG and "Csak magyar forrás nem elég" in F.MAG


def test_a_szabaly_4_pontja_elobb_megszerezteti_az_adatot():
    sz = load_ajanlasi_szabaly()
    negy = sz[sz.index("4. Hiányzó adatra"):sz.index("5. Nézd meg")]
    assert "Előbb szerezd meg" in negy and "a felhasználót ne küldd el érte" in negy
