"""STUDIO-DOKUMENTUM GYORSÍTÁS (Faber #50, 2026-12-21) — hálózat nélkül, hamis Studio-forrással.

Amit ezek a tesztek őriznek:
  1. Az azonos (cím, Markdown, modell) hívás a kész fájlt adja vissza: a második hívás a Studióig nem jut el, és
     ugyanaz a `file_id` jön (`gyorsitotarbol: true`). Más szöveg, más cím vagy más modell újra elkészül.
  2. A hiba nem kerül a tárba: a bukás után az újrapróba valóban fut.
  3. A tár a VALÓDI `BridgeContext`-tel is működik (sima @dataclass, nem hash-elhető), és mivel a `ctx` közös, a
     beszélgetés is a kulcs része: másik beszélgetés nem kap belőle. A tár hatóköre a hívó környezete: két külön forrás (két külön `ctx`) nem lát egymásba; a Feldwebel hívásonként
     új BridgeForras-t épít, de ugyanazzal a `ctx`-szel, így ott is talál. `ctx` nélkül nincs tár.
  4. Lejárat (`DOK_GYT_S`) és kapcsoló (`STUDIO_DOKUMENTUM_GYORSITOTAR=0`).
  5. A saját idő a kör nyomába megy (`jelek.eszkoz_ido["studio_dokumentum"]`), a találat külön számolva, és a
     használat-jelentés `sajat_atlag_ido_s`-e látja.
  6. A Nachtschicht-végrehajtó a gyorsítótárból jött ugyanazt a fájlt egyszer veszi fel a tétel termésébe.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import hasznalat
import nachtschicht as N
import nyom


def _run(c):
    return asyncio.run(c)


class Studio:
    """A BridgeForras Studio-szerződése (files → feltolt → convert), kitalált adattal; minden hívást feljegyez."""

    def __init__(self, *, ctx=None, bukik: int = 0):
        self.ctx, self.hivasok, self._bukik, self._szam = ctx, [], bukik, 0

    async def studio(self, eszkoz, parameterek, modell):
        self.hivasok.append(("studio", eszkoz))
        if eszkoz == "files":
            return json.dumps({"url": "https://studio/upload-link/TITKOS-EGYSZERI", "method": "PUT"})
        if self._bukik:
            self._bukik -= 1
            raise TimeoutError("a convert nem válaszolt")
        self._szam += 1
        return json.dumps({"file_id": f"d{self._szam}.docx", "name": "Felkészítő.docx",
                           "edit_url": f"https://studio/app/file/d{self._szam}/edit", "check": {"status": "ok"}})

    async def feltolt(self, url, tartalom):
        self.hivasok.append(("feltolt", len(tartalom)))
        return {"file_id": "f1.md"}


@pytest.fixture(autouse=True)
def _ures_tar(monkeypatch):
    monkeypatch.delenv("STUDIO_DOKUMENTUM_GYORSITOTAR", raising=False)


MD = "# Felkészítő\n\n2026. december 22.\n\n- első pont\n- második pont"


def test_azonos_hivas_a_kesz_fajlt_adja_halozat_nelkul():
    f = Studio()
    elso = _run(N.studio_dokumentum(f, "Felkészítő", MD, "claude-opus-5-5"))
    hivas_utana = len(f.hivasok)
    masodik = _run(N.studio_dokumentum(f, "Felkészítő", MD, "claude-opus-5-5"))
    assert hivas_utana == 3                                   # files, feltolt, convert
    assert len(f.hivasok) == hivas_utana                      # a második a Studióig nem jutott
    assert masodik["file_id"] == elso["file_id"] == "d1.docx"
    assert masodik["edit_url"] == elso["edit_url"] and masodik["gyorsitotarbol"] is True
    assert "gyorsitotarbol" not in elso


@pytest.mark.parametrize("cim,md,modell", [("Felkészítő", MD + "\n- harmadik", "claude-opus-5-5"),
                                           ("Más cím", MD, "claude-opus-5-5"),
                                           ("Felkészítő", MD, "claude-sonnet-5-5")])
def test_mas_szoveg_cim_vagy_modell_ujra_elkeszul(cim, md, modell):
    f = Studio()
    _run(N.studio_dokumentum(f, "Felkészítő", MD, "claude-opus-5-5"))
    r = _run(N.studio_dokumentum(f, cim, md, modell))
    assert r["file_id"] == "d2.docx" and "gyorsitotarbol" not in r
    assert len(f.hivasok) == 6


def test_a_hiba_nem_kerul_a_tarba_az_ujraproba_fut():
    f = Studio(bukik=1)
    rossz = _run(N.studio_dokumentum(f, "Felkészítő", MD))
    assert "error" in rossz
    jo = _run(N.studio_dokumentum(f, "Felkészítő", MD))
    assert jo["file_id"] == "d1.docx" and "gyorsitotarbol" not in jo
    assert [h for h in f.hivasok if h == ("studio", "convert")] == [("studio", "convert")] * 2


def test_ket_kulon_forras_nem_lat_egymasba():
    a, b = Studio(), Studio()
    _run(N.studio_dokumentum(a, "Felkészítő", MD))
    r = _run(N.studio_dokumentum(b, "Felkészítő", MD))
    assert "gyorsitotarbol" not in r and len(b.hivasok) == 3


def test_a_bridge_forras_hatokore_a_ctx(monkeypatch):
    """A Feldwebel minden hívásra új BridgeForras-t épít ugyanazzal a `ctx`-szel: a tár ott is talál."""
    hivasok = []

    async def studio(self, eszkoz, parameterek, modell):
        hivasok.append(eszkoz)
        if eszkoz == "files":
            return json.dumps({"url": "https://studio/upload-link/TITKOS", "method": "PUT"})
        return json.dumps({"file_id": "b1.docx", "edit_url": "https://studio/app/file/b1/edit"})

    async def feltolt(self, url, tartalom):
        return {"file_id": "f1.md"}
    monkeypatch.setattr(N.BridgeForras, "studio", studio)
    monkeypatch.setattr(N.BridgeForras, "feltolt", feltolt)

    from feldwebel import BridgeContext
    ctx, masik = BridgeContext(), BridgeContext()              # a valódi környezet: a régi tár itt sosem talált

    def keszit(c, beszelgetes: str | None = "chat:1") -> dict:
        async def _egy():
            return await N.studio_dokumentum(N.BridgeForras(c, None), "Felkészítő", MD)
        if beszelgetes is None:
            return _run(_egy())
        with nyom.kor("feldwebel/telegram", "felkészítő", beszelgetes=beszelgetes, tar=nyom.MemNyomtar()):
            return _run(_egy())
    keszit(ctx)
    assert keszit(ctx).get("gyorsitotarbol") is True and hivasok == ["files", "convert"]
    assert "gyorsitotarbol" not in keszit(masik) and len(hivasok) == 4
    # a `ctx` a folyamaté, minden beszélgetés ugyanazt kapja: más beszélgetés nem lát bele
    assert "gyorsitotarbol" not in keszit(ctx, "chat:2") and len(hivasok) == 6
    # beszélgetés vagy ctx nélkül nincs hatókör, nincs tár: mindig elkészül
    for c, b in ((ctx, None), (ctx, ""), (None, "chat:1")):
        elott = len(hivasok)
        keszit(c, b)
        assert "gyorsitotarbol" not in keszit(c, b) and len(hivasok) == elott + 4


def test_a_tar_nem_valtoztatja_a_kornyezet_egyenloseget():
    from feldwebel import BridgeContext
    a = BridgeContext(telegram_chat_id="1")
    b = BridgeContext(telegram_chat_id="1", get_db=a.get_db)
    N._dok_ir(a, "k", {"file_id": "x"})
    assert N._dok_olvas(a, "k")["file_id"] == "x" and N._dok_olvas(b, "k") is None and a == b


def test_lejarat_utan_ujra_elkeszul(monkeypatch):
    most = [1_000_000.0]
    monkeypatch.setattr(N.time, "time", lambda: most[0])
    f = Studio()
    _run(N.studio_dokumentum(f, "Felkészítő", MD))
    most[0] += N.DOK_GYT_S - 1
    assert _run(N.studio_dokumentum(f, "Felkészítő", MD)).get("gyorsitotarbol") is True
    most[0] += 2
    r = _run(N.studio_dokumentum(f, "Felkészítő", MD))
    assert "gyorsitotarbol" not in r and r["file_id"] == "d2.docx"


def test_kapcsolo_kikapcsolja(monkeypatch):
    monkeypatch.setenv("STUDIO_DOKUMENTUM_GYORSITOTAR", "0")
    f = Studio()
    _run(N.studio_dokumentum(f, "Felkészítő", MD))
    r = _run(N.studio_dokumentum(f, "Felkészítő", MD))
    assert "gyorsitotarbol" not in r and len(f.hivasok) == 6


def test_a_tar_meretkorlatos():
    f = Studio()
    for i in range(N.DOK_GYT_MAX + 5):
        _run(N.studio_dokumentum(f, f"Dok {i}", MD))
    assert len(getattr(f, N._DOK_GYT)) == N.DOK_GYT_MAX
    assert _run(N.studio_dokumentum(f, "Dok 0", MD)).get("gyorsitotarbol") is None      # a legrégebbi kiesett
    assert _run(N.studio_dokumentum(f, f"Dok {N.DOK_GYT_MAX + 4}", MD))["gyorsitotarbol"] is True


def test_a_sajat_ido_a_kor_nyomaba_megy_es_a_jelentes_latja():
    tar = nyom.MemNyomtar()
    f = Studio()
    with nyom.kor("feladat/ugynok", "felkészítő a holnapi megbeszélésre", tar=tar):
        for _ in range(2):
            v = json.dumps(_run(N.studio_dokumentum(f, "Felkészítő", MD)), ensure_ascii=False)
            nyom.eszkoz_eredmeny("studio_dokumentum", v)
    n = tar.listaz()[-1]
    db, mp, gyt = n.jelek["eszkoz_ido"]["studio_dokumentum"]
    assert (db, gyt) == (2, 1) and mp >= 0
    e = next(x for x in hasznalat.osszesit([n])["eszkozok"] if x["eszkoz"] == "studio_dokumentum")
    assert e["hivas"] == 2 and e["gyorsitotar_talalat"] == 1 and e["sajat_atlag_ido_s"] is not None


def test_ures_dokumentum_nem_mer_es_nem_tarol():
    tar = nyom.MemNyomtar()
    with nyom.kor("feladat/ugynok", "x", tar=tar):
        assert "error" in _run(N.studio_dokumentum(Studio(), "x", "   "))
    assert "eszkoz_ido" not in (tar.listaz()[-1].jelek or {})


def test_a_vegrehajto_a_termesbe_egyszer_veszi_fel(monkeypatch):
    async def kapu(nev, args, hatter, fut):
        return await fut()
    monkeypatch.setattr(N.bizalom, "kapu", kapu)
    f = Studio()
    termes = N.Termes()
    v = N.vegrehajto(f, termes)
    for _ in range(2):
        e = json.loads(_run(v("studio_dokumentum", {"cim": "Felkészítő", "markdown": MD})))
        assert e["file_id"] == "d1.docx" and "url" not in e
    assert [d["file_id"] for d in termes.dokumentumok] == ["d1.docx"]
