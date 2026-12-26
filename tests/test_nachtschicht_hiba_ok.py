"""A BUKOTT TÉTEL PONTOS OKA (nachtschicht.py, 2026-12-22, Faber #53, panaszból javítás) — hálózat nélkül.

Az eset: ugyanaz a tétel két éjszakán is „Nem sikerült” lett. A jelentés a modell összegzését 160 karakternél szó
közben vágta el, és a gép által látott eszközhiba be sem került a tétel eredményébe (csak az `allapot` állt ott).

Amit ezek a tesztek őriznek:
  1. A VÉGREHAJTÓ minden hibás eszközeredményt feljegyez (`Termes.hibak`: eszköz + ok), az elutasítottat is.
  2. A BUKOTT TÉTEL `hiba` mezője a gép ítélete: melyik eszköz, milyen hibával; ha hiba nem volt, az, hogy nem készült
     termék, és mit hívott a modell. A kész tételen nincs `hiba`.
  3. A JELENTÉS „Nem sikerült” sora a modell szavát mondathatáron vágja, és mellé írja a gép ítéletét.
  4. A napló sora is viszi a pontos okot (`hiba`, `eszkozhibak`).
"""
from __future__ import annotations

import asyncio
import json

import pytest

import nachtschicht as N
import nyom
from tests.test_nachtschicht import MOST
from tests.test_nachtschicht import Forras as NForras
from tests.test_nachtschicht import Kapu as NKapu
from tests.test_nachtschicht import _valasz

#: kitalált összegzés; a 160. karakter a „[TERVEZET]” szóba esik
MARTA_OSSZEGZES = ("A kitöltött xlsx nem készült el. Nincs Excel-szerkesztő eszközöm, és a Gmail-piszkozathoz sem tudok "
                   "fájlt csatolni, ezért a levél olyan maradt, mint volt, a [TERVEZET] jelölésű sorok külön "
                   "dokumentumban vannak. A székek számát a raktárral egyeztetni kell, mielőtt bármit beírunk.")
TETEL = {"jel_id": "L:L9", "tipus": "levelterv", "cim": "Márta táblázata kitöltve: xlsx a meglévő piszkozat mellé",
         "miert": "Márta a sárga cellákat kérte kitöltve vissza", "mit": "a kitöltött xlsx a piszkozathoz"}


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def tar(monkeypatch):
    """A nyomtár memóriában (a Postgres-tár helyett)."""
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


def _dolgozik(valaszok):
    f = NForras()
    tools = _run(N.eszkoz_definiciok(f))
    return _run(N.dolgozik(TETEL, N.Anyag(most=MOST), f, szamla=N.Szamla(keret=2.0), chat=NKapu(valaszok),
                           tools=tools))


# ── 1. A VÉGREHAJTÓ FELJEGYZI ───────────────────────────────────────────

@pytest.mark.parametrize("eredmeny,ok", [
    ('{"error": "üres a levél szövege"}', "üres a levél szövege"),
    ({"error": {"code": "insufficientPermissions", "message": "Request had insufficient authentication scopes."}},
     "Request had insufficient authentication scopes."),
    ({"error": {"code": "keret"}}, "keret"),
    ('{"draft_id": "d1"}', None), ('{"error": ""}', None), ("nem JSON", None), ("[1, 2]", None), (None, None),
])
def test_eszkoz_hiba(eredmeny, ok):
    assert N.eszkoz_hiba(eredmeny) == ok


def test_a_vegrehajto_a_hibat_es_az_elutasitast_is_feljegyzi():
    f, t = NForras(), N.Termes()
    v = N.vegrehajto(f, t)
    _run(v("gmail_tervezet", {"message_id": "L9", "body": "  "}, "claude-sonnet-5-5"))
    _run(v("xlsx_iras", {"cellak": {"B13": "x"}}, "claude-sonnet-5-5"))
    _run(v("gmail_search", {"query": "from:pelda.hu"}, "claude-sonnet-5-5"))          # sikeres: nem kerül a listára
    assert [h["eszkoz"] for h in t.hibak] == ["gmail_tervezet", "xlsx_iras"]
    assert t.hibak[0]["ok"] == "üres a levél szövege"
    assert "nem engedett" in t.hibak[1]["ok"]


def test_a_hibalista_plafonos():
    f, t = NForras(), N.Termes(plafon=100)
    v = N.vegrehajto(f, t)
    for _ in range(N.HIBA_MAX + 4):
        _run(v("gmail_tervezet", {"message_id": "L9", "body": ""}, "claude-sonnet-5-5"))
    assert len(t.hibak) == N.HIBA_MAX


# ── 2. A BUKOTT TÉTEL OKA ───────────────────────────────────────────────

def test_eszkozhibanal_a_tetel_hibaja_megnevezi_az_eszkozt_es_az_okot(tar):
    e = _dolgozik([_valasz(hivasok=[("gmail_tervezet", {"message_id": "L9", "body": ""})]),
                   _valasz(hivasok=[("xlsx_iras", {"cellak": {"B13": "x"}})]),
                   _valasz(json.dumps({"allapot": "nem_sikerult", "osszegzes": MARTA_OSSZEGZES}))])
    assert e["allapot"] == "nem_sikerult"
    assert e["hiba"].startswith("eszközhiba — ")
    assert "`gmail_tervezet`: üres a levél szövege" in e["hiba"] and "`xlsx_iras`" in e["hiba"]
    assert [h["eszkoz"] for h in e["eszkozhibak"]] == ["gmail_tervezet", "xlsx_iras"]


def test_hiba_nelkul_a_tetel_hibaja_a_termek_hianya_es_a_hivott_eszkozok(tar):
    """Az eset: a modell elolvasta a mellékletet, de eszköze nem volt az íráshoz — hiba nem jött vissza."""
    e = _dolgozik([_valasz(hivasok=[("read_gmail_attachment", {"message_id": "L9", "attachment_index": 0})]),
                   _valasz(json.dumps({"allapot": "nem_sikerult", "osszegzes": MARTA_OSSZEGZES}))])
    assert e["allapot"] == "nem_sikerult" and e["eszkozhibak"] == []
    assert e["hiba"] == ("nem készült termék (se dokumentum, se levéltervezet); eszközhiba nem volt, hívott eszközök: "
                         "read_gmail_attachment")


def test_eszkoz_nelkul_is_kimondja(tar):
    e = _dolgozik([_valasz(json.dumps({"allapot": "nem_sikerult", "osszegzes": "Nem volt forrás."}))])
    assert e["hiba"].endswith("eszközt sem hívott")


def test_termekkel_de_nem_sikerult_jelzessel():
    t = N.Termes(dokumentumok=[{"file_id": "f1"}])
    assert "a modell maga jelezte" in N.hiba_ok(t, van_termes=True)


def test_ismetlodo_hiba_egyszer_es_a_tobbi_szamolva():
    t = N.Termes(hibak=[{"eszkoz": "a", "ok": "x"}, {"eszkoz": "a", "ok": "x"}, {"eszkoz": "b", "ok": "y"},
                        {"eszkoz": "c", "ok": "z"}, {"eszkoz": "d", "ok": "w"}, {"eszkoz": "e", "ok": "v"}])
    ok = N.hiba_ok(t, van_termes=False)
    assert ok.count("`a`") == 1 and "`d`" not in ok and "(+2 további)" in ok


def test_a_kesz_tetelen_nincs_hiba(tar):
    e = _dolgozik([_valasz(hivasok=[("gmail_tervezet", {"message_id": "L9", "body": ""})]),
                   _valasz(hivasok=[("studio_dokumentum", {"cim": "Háttér", "markdown": "# Háttér\n\nszöveg"})]),
                   _valasz(json.dumps({"allapot": "kesz", "osszegzes": "Elkészült."}))])
    assert e["allapot"] == "kesz" and "hiba" not in e and "eszkozhibak" not in e


# ── 3. A JELENTÉS ───────────────────────────────────────────────────────

def _jelentes(eredmenyek):
    return N.jelentes(datum=MOST, eredmenyek=eredmenyek, panaszok=[], szamla=N.Szamla(keret=2.0), proba=False)


def test_a_jelentes_mondathataron_vag_es_a_gep_iteletet_is_kimondja():
    hiba = "nem készült termék (se dokumentum, se levéltervezet); eszközhiba nem volt, hívott eszközök: gmail_level"
    sz = _jelentes([dict(TETEL, allapot="nem_sikerult", osszegzes=MARTA_OSSZEGZES, hiba=hiba)])
    sor = next(s for s in sz.split("\n") if "Nem sikerült" in s)
    assert "[TERV" not in sor.replace("[TERVEZET]", "")                 # nincs szó közbeni vágás
    assert "A kitöltött xlsx nem készült el." in sor and "Nincs Excel-szerkesztő eszközöm" in sor
    assert "— gép: nem készült termék" in sor and "gmail_level)" in sor


def test_a_jelentes_csak_gepi_okkal_es_ok_nelkul():
    sz = _jelentes([dict(TETEL, allapot="nem_sikerult", hiba="időtúllépés"),
                    dict(TETEL, cim="Másik", allapot="nem_sikerult")])
    assert "(időtúllépés)" in sz and "Másik (nincs eredmény)" in sz


def test_a_jelentes_a_hibat_html_biztosan_irja():
    sz = _jelentes([dict(TETEL, allapot="nem_sikerult", hiba="eszközhiba — `x`: <b>rossz</b> & más")])
    assert "&lt;b&gt;rossz&lt;/b&gt; &amp; más" in sz


# ── 4. A NAPLÓ ──────────────────────────────────────────────────────────

def test_a_naplo_sora_viszi_a_pontos_okot(tar, monkeypatch):
    sorok = []
    monkeypatch.setattr(N, "naplo", lambda get_db, targy, adat: sorok.append((targy, adat)) or len(sorok))
    terv = {"tetelek": [{"jel_id": "L:L1", "tipus": "levelterv", "cim": "Márta táblázata", "miert": "kérés",
                         "mit": "xlsx"}], "panaszok": [], "megjegyzes": ""}
    from tests.test_nachtschicht import HIVATALOS
    kapu = NKapu([_valasz(json.dumps(terv), modell="claude-opus-5-5"),
                  _valasz(hivasok=[("gmail_tervezet", {"message_id": "L1", "body": ""})]),
                  _valasz(json.dumps({"allapot": "nem_sikerult", "osszegzes": "Nem ment."}))])
    import llm_kapu
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    r = _run(N.ejszaka(forras=NForras(levelek=[HIVATALOS]), get_db=lambda: None, memoria_ir=lambda *a, **k: None,
                       chat=kapu, most=MOST))
    tetel = next(a for t, a in sorok if t.startswith("nachtschicht:tetel"))
    assert tetel["allapot"] == "nem_sikerult"
    assert "`gmail_tervezet`: üres a levél szövege" in tetel["hiba"]
    assert tetel["eszkozhibak"] == [{"eszkoz": "gmail_tervezet", "ok": "üres a levél szövege"}]
    assert "gép: eszközhiba" in r["jelentes"]
