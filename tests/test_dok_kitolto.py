"""WORD, PDF, PPTX KITÖLTÉSE (dok_kitolto.py) — hamis Studióval, ami a fájlt tényleg kitölti, és hamis Gmaillel.

A levél, a szál és a piszkozat a `test_xlsx_kitolto` hamis Gmailje; minden név és adat kitalált.
"""
from __future__ import annotations

import asyncio
import io
import json
from types import SimpleNamespace

import pytest

import csatolmany_szoveg as CS
import dok_kitolto as D
import feladat_ugynok as F
import futar_kliens
import nachtschicht as N
import xlsx_kitolto as X
from tests.test_xlsx_kitolto import _Gmail, _HibasGmail, _kezi_piszkozat, _melleklet, _minta, _piszkozat, _reszek

CLAUDE = "claude-sonnet-5-5"
MEZOK = [("nev", "Név", "text"), ("intezmeny", "Intézmény", "text"), ("szuletesi_datum", "Születési dátum", "date"),
         ("adoazonosito", "Adóazonosító jel", "hu_tax_id"), ("kezdes", "Kezdés napja", "date"), ("alairas", "Aláírás", "signature")]
CIM = "https://ai-conversioneditor-production.up.railway.app"


def _run(c):
    return asyncio.run(c)


# ══ FÁJLOK ÉS A HAMIS STUDIO ═══════════════════════════════════════════════════════════════════════════════════

def _docx() -> bytes:
    from docx import Document
    d = Document()
    d.add_paragraph("Jelentkezési lap a tanfolyamra")
    t = d.add_table(len(MEZOK), 2)
    for i, (_, felirat, _t) in enumerate(MEZOK):
        t.cell(i, 0).text = felirat
    ki = io.BytesIO()
    d.save(ki)
    return ki.getvalue()


def _pdf(jelszo: str = "") -> bytes:
    import pymupdf
    d = pymupdf.open()
    lap = d.new_page()
    lap.insert_text((50, 40), "Jelentkezesi lap")
    for i, (_, felirat, _t) in enumerate(MEZOK):
        lap.insert_text((50, 80 + 30 * i), felirat.encode("latin-1", "replace").decode("latin-1"))
    return d.tobytes(**({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": jelszo, "owner_pw": "x"} if jelszo else {}))


def _pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches as I
    p = Presentation()
    d = p.slides.add_slide(p.slide_layouts[5])
    d.shapes.title.text = "Előadás címe"
    t = d.shapes.add_table(3, 2, I(1), I(2), I(6), I(2)).table
    for i, s in enumerate(("Előadó", "Időtartam", "Bankszámlaszám")):
        t.cell(i, 0).text = s
    ki = io.BytesIO()
    p.save(ki)
    return ki.getvalue()


class Studio:
    """A Studio három művelete; a kitöltés valódi fájlt ad. `hazudik`: ezeket beírtnak mondja, de nem írja be."""

    def __init__(self, *, hibak=None, hazudik=(), bukik="", host=CIM, eldob=False, mezok=MEZOK):
        self.hibak, self.hazudik, self.bukik, self.host = hibak or {}, hazudik, bukik, host
        self.eldob, self.mezok, self.tar, self.hivasok, self.letoltve = eldob, mezok, {}, [], []

    async def hiv(self, eszkoz, p):
        self.hivasok.append((eszkoz, p.get("action") or p.get("app"), p))
        if self.bukik and self.bukik in (eszkoz, p.get("action")):
            return json.dumps({"hiba": "TimeoutError: a szerver nem válaszolt"})
        if eszkoz == "files":
            return json.dumps({"url": f"{CIM}/api/upload/TITOK-LINK", "nev": p["title"]})
        if eszkoz == "forms" and p["action"] == "recognize":
            return json.dumps({"file_id": "sema.json", "data": {"kind": "docx", "fields": [
                {"name": n, "label": f, "type": t, "page": 1, "box": [0, 0, 1, 1]} for n, f, t in self.mezok]}})
        adat, nev = self.tar[p["file_id"]]
        kit = nev.rsplit(".", 1)[-1]
        if eszkoz == "forms":
            irni = {k: v for k, v in p["values"].items() if k not in self.hibak}
            uj = getattr(self, "_" + kit)(adat, {k: v for k, v in irni.items() if k not in self.hazudik})
            data = {"filled": list(irni), "errors": self.hibak, "skipped": [], "kind": kit}
        else:
            uj, data = self._pptx(adat, p["commands"]), None
        self.tar["kesz." + kit] = (uj, nev)
        return json.dumps({"file_id": "kesz." + kit, "url": f"{self.host}/files/kesz.{kit}?t=TITOK-ALAIRAS", "data": data,
                           "check": {"status": "ok"}})

    async def feltolt(self, url, adat, mime):
        assert url.endswith("TITOK-LINK") and mime in D.MIME.values()
        nev = self.hivasok[-1][2]["title"]
        self.tar["be-1"] = (adat, nev)
        return {"file_id": "be-1"}

    def letolt(self, url):
        self.letoltve.append(url)
        return self.tar[url.split("/files/")[1].split("?")[0]][0]

    def _docx(self, adat, v):
        from docx import Document
        d = Document(io.BytesIO(adat))
        for i, (n, _, _t) in enumerate(self.mezok):
            if n in v:
                d.tables[0].cell(i, 1).text = str(v[n])
        if self.eldob:
            d.paragraphs[0].text = ""
        ki = io.BytesIO()
        d.save(ki)
        return ki.getvalue()

    def _pdf(self, adat, v):
        import pymupdf
        d = pymupdf.open(stream=adat, filetype="pdf")
        for i, (n, _, _t) in enumerate(self.mezok):
            if n in v:
                d[0].insert_text((250, 80 + 30 * i), str(v[n]))
        return d.tobytes()

    def _pptx(self, adat, parancsok):
        from pptx import Presentation
        p = Presentation(io.BytesIO(adat))
        for c in parancsok:
            assert c["command"] == "text.set"
            q = c["params"]
            a = next(s for s in p.slides[q["on_slide"] - 1].shapes if s.shape_id == q["id"])
            (a.table.cell(*q["cell"]) if "cell" in q else a.text_frame).text = q["text"]
        ki = io.BytesIO()
        p.save(ki)
        return ki.getvalue()


FAJLOK = {"docx": ("jelentkezesi_lap.docx", _docx), "pdf": ("jelentkezesi_lap.pdf", _pdf), "pptx": ("eloadas.pptx", _pptx)}


def _level(g, nev: str, adat: bytes, mid: str = "L-uj") -> None:
    g.uzenetek[mid]["payload"]["parts"][-1].update({"filename": nev, "mimeType": "application/octet-stream"})
    g.tar[(mid, g.uzenetek[mid]["payload"]["parts"][-1]["body"]["attachmentId"])] = adat


def _hely(kit="docx", studio=None, gmail=None, mid="L-uj"):
    g, st = gmail or _Gmail(_minta()), studio or Studio()
    nev, fv = FAJLOK[kit]
    _level(g, nev, fv(), mid)
    f = N.BridgeForras(SimpleNamespace(capture_state={"gmail_service": g}), None)
    f.studio_kitolto, f.feltolt, f.letolt = st.hiv, st.feltolt, st.letolt
    return g, st, f


ERTEKEK = {"Név": "Minta Gábor", "intezmeny": "Példa Kft.", "Kezdés napja": "2027-02-01"}
PPTX_ERTEKEK = {"1/2": "Mérések a gyakorlatban", "1/3/1,2": "Minta Gábor"}


def _tolt(f, kit="docx", mid="L-uj", body="Szia Béla!\n\nCsatolom.\n\nGábor", modell=CLAUDE, **k):
    ertek = {"mezok": PPTX_ERTEKEK if kit == "pptx" else ERTEKEK} | k
    return _run(X.tervezet(f, {"message_id": mid, "body": body, "kitoltes": ertek}, modell=modell))


# ══ 1. A KÖZÖS ÚT ══════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("kit", ["docx", "pdf", "pptx"])
def test_melleklet_mezolista_kitoltes_piszkozat_visszaolvasas(kit):
    g, st, f = _hely(kit)
    lista = _run(X.tervezet(f, {"message_id": "L-uj", "kitoltes": {"attachment_index": 0}}, modell=CLAUDE))
    assert g.irasok == [] and "draft_id" not in lista and "semmi nem készült el" in lista["teendo"]
    nevek = {m["mezo"]: m for m in lista["mezok"]}
    if kit == "pptx":
        assert nevek["1/2"]["most"] == "Előadás címe" and nevek["1/3/1,2"]["felirat"] == "Előadó"
    else:
        assert nevek["nev"]["felirat"] == "Név" and nevek["adoazonosito"]["fajta"] == "szemelyes"
        assert nevek["alairas"]["fajta"] == "alairas"
    r = _tolt(f, kit)
    assert r["ellenorizve"] is True and r["uj_piszkozat"] is True and r["draft_id"] in g.piszkozatok, r
    k = r["kitoltes"]
    assert k["ellenorizve"] is True and len(k["beirva"]) == len(PPTX_ERTEKEK if kit == "pptx" else ERTEKEK)
    assert k["kihagyva"] == [] and "elveszett" not in k, k
    [(nev, adat)] = _melleklet(_piszkozat(g, r["draft_id"]))
    assert nev == FAJLOK[kit][0] and adat == st.tar["kesz." + kit][0]
    assert "Minta Gábor" in CS.kinyer(adat, nev).szoveg
    kimenet = json.dumps([lista, r], ensure_ascii=False)
    assert "TITOK" not in kimenet and all(u.startswith(CIM) for u in st.letoltve)
    assert {(e, m) for e, m, _ in st.hivasok} <= {("files", "upload_link"), ("forms", "recognize"), ("forms", "fill"), ("office", "deck")}


def test_a_kezi_piszkozat_erintetlen_csak_a_fajl_kerul_hozza():
    g, st, f = _hely(mid="L-marta")
    g._uj_piszkozat("r-kezi", "T-marta", _kezi_piszkozat(), ido=1768000000000)
    elotte = _reszek(_piszkozat(g, "r-kezi"))
    r = _tolt(f, mid="L-marta", body="Ezt javaslom.")
    assert r["draft_id"] == "r-kezi" and r["allapot"] == "csatolva" and r["javasolt_szoveg"] == "Ezt javaslom."
    assert _reszek(_piszkozat(g, "r-kezi"))[:-1] == elotte


# ══ 2. KITALÁLÁS ELLEN, RÉSZLEGES KITÖLTÉS ═════════════════════════════════════════════════════════════════════

def test_szemelyes_adat_csak_forrassal_alairas_soha():
    g, st, f = _hely()
    r = _tolt(f, mezok=ERTEKEK | {"Születési dátum": "1980-01-01", "Adóazonosító jel": "8000000000", "Aláírás": "Minta Gábor",
                                  "Nincs ilyen": "x"}, forrasok={"Születési dátum": "Béla levele, 2026-12-20"})
    k = r["kitoltes"]
    assert {b["mezo"] for b in k["beirva"]} == {"nev", "intezmeny", "kezdes", "szuletesi_datum"}
    ok = {x["mezo"]: x["ok"] for x in k["kihagyva"]}
    assert "forrás nélkül" in ok["Adóazonosító jel"] and "Kommandant írja alá" in ok["Aláírás"] and "nincs ilyen mező" in ok["Nincs ilyen"]
    assert {u["mezo"] for u in k["uresen"]} == {"Adóazonosító jel", "Aláírás"} and all(u["ok"] for u in k["uresen"])
    [fill] = [p for e, m, p in st.hivasok if m == "fill"]
    assert not {"adoazonosito", "alairas"} & set(fill["values"])
    [(_, adat)] = _melleklet(_piszkozat(g, r["draft_id"]))
    assert "8000000000" not in CS.kinyer(adat, "a.docx").szoveg


def test_a_pptx_bankszamlaja_is_forrast_ker():
    _, st, f = _hely("pptx")
    k = _tolt(f, "pptx", mezok=PPTX_ERTEKEK | {"1/3/3,2": "11111111-22222222"})["kitoltes"]
    assert "forrás nélkül" in k["kihagyva"][0]["ok"] and "Bankszámlaszám" in {u["mezo"] for u in k["uresen"]}


def test_az_elbukott_es_a_nem_igazolt_mezo_nem_kitoltott():
    g, st, f = _hely(studio=Studio(hibak={"kezdes": "invalid date"}, hazudik=("intezmeny",)))
    r = _tolt(f)
    k = r["kitoltes"]
    assert [b["mezo"] for b in k["beirva"]] == ["nev"] and r["ellenorizve"] is True
    ok = {x["mezo"]: x["ok"] for x in k["kihagyva"]}
    assert "elbukott: invalid date" in ok["Kezdés napja"] and "nem találtam meg" in ok["Intézmény"]
    assert {"Kezdés napja", "Intézmény"} <= {u["mezo"] for u in k["uresen"]}


@pytest.mark.parametrize("kit", ["docx", "pdf"])
def test_ha_semmi_nem_igazolt_nincs_csatolas(kit):
    g, st, f = _hely(kit, studio=Studio(hazudik=("nev", "intezmeny", "kezdes")))
    r = _tolt(f, kit)
    assert "egy mezőt sem tudtam igazoltan" in r["error"] and g.irasok == [] and r["kitoltes"]["beirva"] == []


def test_a_jelolonegyzet_nem_igazolt_es_ez_kimondva():
    """A jelölés a fájl szövegéből nem olvasható vissza: beírva, de nem ellenőrzöttként."""
    _, _, f = _hely(studio=Studio(mezok=MEZOK + [("hozzajarulok", "Hozzájárulok", "checkbox")]))
    f.studio_kitolto.__self__._docx = lambda adat, v: Studio._docx(SimpleNamespace(mezok=MEZOK, eldob=False), adat, v)
    r = _tolt(f, mezok=ERTEKEK | {"Hozzájárulok": True})
    k = r["kitoltes"]
    assert len(k["beirva"]) == 4 and k["ellenorizve"] is False and "nézd meg: Hozzájárulok" in k["figyelem"]
    assert any("Hozzájárulok" in m for m in N.tervezet_sor(r)["megjegyzesek"])


def test_ami_elveszett_kimondva():
    _, _, f = _hely(studio=Studio(eldob=True))
    k = _tolt(f)["kitoltes"]
    assert "Jelentkezési" in k["elveszett"][0] and "2 szó" in k["elveszett"][0]


# ══ 3. HIBÁK ═══════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("bukik", ["files", "recognize", "fill"])
def test_a_studio_hibaja_kimondva_piszkozat_nelkul(bukik):
    g, _, f = _hely(studio=Studio(bukik=bukik))
    r = _tolt(f)
    assert "a Studio hibát adott: TimeoutError" in r["error"] and "piszkozat nem készült" in r["error"] and g.irasok == []


@pytest.mark.parametrize("host", ["https://gonosz.pelda.hu", "http://ai-conversioneditor-production.up.railway.app",
                                  CIM + ".gonosz.hu", "https://x@gonosz.hu"])
def test_csak_a_studio_sajat_cimerol_tolt_le(host):
    g, st, f = _hely(studio=Studio(host=host))
    r = _tolt(f)
    assert "nem a Studio címéről" in r["error"] and st.letoltve == [] and g.irasok == [] and "TITOK" not in r["error"]


@pytest.mark.parametrize("nev,adat,ok", [
    ("regi.doc", b"\xd0\xcf\x11\xe0", "régi Word-formátum"), ("regi.ppt", b"\xd0\xcf\x11\xe0", "régi PowerPoint-formátum"),
    ("zart.pdf", None, "jelszóval védett"), ("rossz.docx", b"semmi", "sérült"), ("kep.png", b"\x89PNG", "ismeretlen formátum"),
    ("t.xlsx", b"PK", "az `xlsx` mezővel")])
def test_a_nem_kitoltheto_fajl_erthetoen(nev, adat, ok):
    g, st, f = _hely()
    _level(g, nev, adat if adat is not None else _pdf("titok"))
    r = _tolt(f)
    assert ok in r["error"] and nev in r["error"] and st.hivasok == [] and g.irasok == []


def test_mezo_nelkuli_fajl_es_a_hibas_argumentum():
    g, _, f = _hely(studio=Studio(mezok=[]))
    assert "nem találtam benne kitölthető mezőt" in _tolt(f)["error"]
    assert "JSON" in _run(X.tervezet(f, {"message_id": "L-uj", "kitoltes": "{nem"}))["error"]
    assert "egyszerre egy" in _run(X.tervezet(f, {"message_id": "L-uj", "kitoltes": {"a": 1}, "xlsx": {"cellak": {"A1": 1}}}))["error"]


def test_a_kapcsolo(monkeypatch):
    monkeypatch.setenv("DOK_KITOLTES", "0")
    g, st, f = _hely()
    assert "ki van kapcsolva" in _tolt(f)["error"] and st.hivasok == []


# ══ 4. A JELENTÉSEK ════════════════════════════════════════════════════════════════════════════════════════════

def test_a_felkesz_piszkozat_a_jelentesekben_sem_marad_szo_nelkul():
    """A piszkozat létrejött, a melléklet nem igazolt / nem került rá: azonosító, állapot, és mind a négy jelentés viszi."""
    g, _, f = _hely(gmail=_HibasGmail(_minta(), "update"))
    t = N.Termes()
    v = N.vegrehajto(f, t)
    r = json.loads(_run(v("gmail_tervezet", {"message_id": "L-uj", "kitoltes": {"attachment_index": 0}}, CLAUDE)))
    assert r["mezok"] and t.tervezetek == []                          # a mezőlista nem tervezet
    r = json.loads(_run(v("gmail_tervezet", {"message_id": "L-uj", "body": "Szia!", "kitoltes": {"mezok": ERTEKEK}}, CLAUDE)))
    assert r["error"].startswith("új piszkozat készült, de ") and r["draft_id"] in g.piszkozatok
    [sor] = [N.tervezet_sor(x) for x in t.tervezetek]
    assert sor["draft_id"] == r["draft_id"] and any("melléklet nélkül" in m for m in sor["megjegyzesek"])
    assert any("üresen maradt mező: 3" in m and "Aláírás" in m for m in sor["megjegyzesek"])
    e = {"allapot": "kesz", "osszegzes": "Kész.", "tervezetek": [sor], "koltes_usd": 0.1, "keret_usd": 1.0, "modell": CLAUDE}
    assert "melléklet nélkül" in F.jelentes("Levelező", e, None) and "Aláírás" in F.jelentes("Levelező", e, None)
    import feladat_fokonyv
    import ui_kabin
    fel = SimpleNamespace(osszegzes="", eredmeny="", dokumentumok=[], tervezetek=[sor], kifele=[], koltes={}, lepesszam=1)
    assert "melléklet nélkül" in feladat_fokonyv._eredmeny_uzenet(fel)
    assert "melléklet nélkül" in ui_kabin._futas_szoveg(e)
    assert N.feltetel_kell({"tervezetek": t.tervezetek})


def test_a_rendben_kesz_tervezetnek_nincs_figyelmeztetese():
    assert N.tervezet_sor({"subject": "a", "to": "b", "link": "l", "draft_id": "d", "ellenorizve": True}) == {
        "subject": "a", "to": "b", "link": "l", "draft_id": "d"}


# ══ 5. ENGEDÉLYEK: CLAUDE, KÍNAI MODELL, STUDIO-MŰVELETEK ══════════════════════════════════════════════════════

def test_kinai_modell_nem_tolt_ki():
    import server
    g, st, f = _hely()
    assert "csak Claude" in _tolt(f, modell="moonshotai/Kimi-K2.7")["error"] and st.hivasok == [] and g.irasok == []
    assert F.engedett("gmail_tervezet", {}, sf=True) == F.SF_GMAIL_NAPTAR_ESZKOZ
    par = {"eszkoz": "forms", "parameterek": {"action": "fill", "file_id": "x", "values": {}}}
    assert "nem tölt ki" in F.engedett("studio", par, sf=True) and F.engedett("studio", par) is None
    assert server._sf_kulso_elutasitas("studio", "forms", {"action": "fill"}) and "forms" not in N.STUDIO_ENGEDETT


@pytest.mark.parametrize("eszkoz,par,jo", [
    ("forms", {"action": "recognize"}, True), ("forms", {"action": "fill"}, True), ("forms", {"action": "bulk_fill"}, False),
    ("forms", {"action": "template_register"}, False), ("forms", {}, False), ("office", {"app": "deck"}, True),
    ("office", {"app": "pdf"}, False), ("office", {}, False), ("files", {"action": "upload_link"}, True),
    ("files", {"action": "share"}, False), ("fill_assistant", {}, False), ("signature", {"action": "place"}, False)])
def test_csak_a_kitoltes_muveletei(eszkoz, par, jo):
    assert (N.kitolto_engedett(eszkoz, par) is None) == jo


def test_a_forms_gepi_muvelete_tudasbazis_korben_is_mehet():
    for m, ai in (("recognize", False), ("fill", False), ("bulk_fill", True), ("template_fill", True)):
        assert futar_kliens.studio_ai_lepes({"eszkoz": "forms", "parameterek": {"action": m}}) is ai
    assert futar_kliens.studio_ai_lepes({"eszkoz": "fill_assistant", "parameterek": {}})


def test_a_szandek_a_dokumentumra_is():
    for s in ("Töltsd ki az űrlapot, amit Béla küldött", "ki tudnád tölteni a pdf-et?", "töltsd ki a pptx-et is"):
        assert X.szandek(s), s
    for s in ("kitöltöttem a nyomtatványt", "Olvasd el a mellékletet", "Küldd el a dokumentumot"):
        assert not X.szandek(s), s
