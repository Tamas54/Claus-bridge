"""LEVÉL-CSATOLMÁNYOK OLVASÁSA (csatolmany_szoveg.py, csatolmany_kep.korben) — hálózat nélkül, kódból épített fájlokkal.

A HIBÁK (2026-12-26): minden pptx elhalt („'list' object has no attribute 'rId'”), a kép a Feldwebelben csak egy angol
jelzést adott, a PDF 50 oldalnál, az Excel 200 sornál, minden 50 000 karakternél szó nélkül megállt, az .eml/.rtf/.odt/
.ics olvashatatlan volt, és a hibaüzenet a tartalom helyén állt.
"""
from __future__ import annotations

import asyncio
import base64
import email.message
import io
import json
import threading
import zipfile

import pytest
from PIL import Image

import csatolmany_kep as CK
import csatolmany_szoveg as CS
import llm_kapu
import server


def _run(c):
    return asyncio.run(c)


class _Exe:
    def __init__(self, v, naplo=None):
        self.v, self.naplo = v, naplo

    def execute(self):
        if self.naplo is not None:
            self.naplo.append(threading.current_thread() is threading.main_thread())
        return self.v


class _Gmail:
    """Egy levél a megadott csatolmányokkal: [(fájlnév, mime, bájtok)]."""

    def __init__(self, *csat, payload=None):
        self.csat, self.szalak = csat, []
        self.payload = payload or {"parts": [
            {"filename": n, "mimeType": m, "body": {"attachmentId": f"A{i}", "size": len(b)}}
            for i, (n, m, b) in enumerate(csat)]}

    def users(self):
        return self

    messages = attachments = users

    def get(self, userId, id, format=None, messageId=None):
        if messageId is None:
            return _Exe({"id": id, "payload": self.payload}, self.szalak)
        return _Exe({"data": base64.urlsafe_b64encode(self.csat[int(id[1:])][2]).decode()}, self.szalak)


@pytest.fixture
def olvas(monkeypatch):
    def f(nev, adat, mime="application/octet-stream", **kw):
        monkeypatch.setitem(server._capture_state, "gmail_service", _Gmail((nev, mime, adat)))
        return json.loads(_run(server.read_gmail_attachment("m1", 0, caller="feldwebel", **kw)))
    return f


# ══ FÁJLOK ═════════════════════════════════════════════════════════════════════════════════════════════════════

def _pptx() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches as I
    p = Presentation()
    for i in range(3):
        d = p.slides.add_slide(p.slide_layouts[5])
        d.shapes.title.text = f"Cím {i + 1}"
    cs = d.shapes.add_group_shape()
    cs.shapes.add_textbox(I(1), I(1), I(2), I(1)).text_frame.text = "csoportban lévő szöveg"
    t = d.shapes.add_table(2, 2, I(1), I(3), I(4), I(1)).table
    t.cell(0, 0).text, t.cell(1, 1).text = "tétel", "42 db"
    d.notes_slide.notes_text_frame.text = "Ezt lassan mondd."
    ki = io.BytesIO()
    p.save(ki)
    return ki.getvalue()


def _docx(bekezdesek=("Első bekezdés",), extra="") -> bytes:
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    d = Document()
    for b in bekezdesek:
        d.add_paragraph(b)
    if extra:
        d.element.body.insert(0, parse_xml(extra.replace("<w:sdt>", f"<w:sdt {nsdecls('w')}>", 1)))
    ki = io.BytesIO()
    d.save(ki)
    return ki.getvalue()


def _pdf(lapok, kepes=(), jelszo=None) -> bytes:
    """Lapok szöveggel; a `kepes` sorszámú (0-tól) lapokon a szöveg helyett kép van."""
    import pymupdf
    kep = io.BytesIO()
    Image.new("RGB", (600, 800), "gray").save(kep, "PNG")
    d = pymupdf.open()
    for i, t in enumerate(lapok):
        lap = d.new_page()
        if i in kepes:
            lap.insert_image(lap.rect, stream=kep.getvalue())
        elif t:
            lap.insert_text((50, 60), t)
    return d.tobytes(**({"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": jelszo, "owner_pw": "x"} if jelszo
                        else {}))


def _xlsx(lapok: int, sorok: int) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for n in range(lapok):
        ws = wb.create_sheet(f"Lap{n + 1}")
        for r in range(sorok):
            ws.append([f"L{n + 1}S{r + 1}", r])
    ki = io.BytesIO()
    wb.save(ki)
    return ki.getvalue()


def _odf(xml: str) -> bytes:
    ki = io.BytesIO()
    with zipfile.ZipFile(ki, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.xml", '<?xml version="1.0"?><office:document-content '
                   'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                   'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                   'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">' + xml + "</office:document-content>")
    return ki.getvalue()


def _eml() -> bytes:
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"] = "Minta Márta <marta@pelda.hu>", "gabor@pelda.hu", "Továbbított kérés"
    m.set_content("Kérem a táblát péntekig.")
    m.add_attachment(b"12345", maintype="application", subtype="pdf", filename="melléklet.pdf")
    return m.as_bytes()


# ══ A–E: FORMÁTUMOK ════════════════════════════════════════════════════════════════════════════════════════════

def test_a_pptx_minden_szovege(olvas):
    d = olvas("bemutató.pptx", _pptx())
    assert "error" not in d
    for s in ("## Dia #1", "Cím 3", "csoportban lévő szöveg", "tétel | ", "42 db", "[Előadói jegyzet] Ezt lassan mondd."):
        assert s in d["content"], (s, d["content"])


def test_a_docx_urlapmezoje_es_tablaja_is_olvashato(olvas):
    sdt = "<w:sdt><w:sdtContent><w:p><w:r><w:t>Űrlapmező: név</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    d = olvas("a.docx", _docx(extra=sdt))
    assert "Űrlapmező: név" in d["content"] and "Első bekezdés" in d["content"]


def test_a_pdf_minden_lapja(olvas):
    d = olvas("hosszu.pdf", _pdf([f"A(z) {i}. lap tartalma ez itt" for i in range(1, 71)]))
    assert "70. lap tartalma" in d["content"] and "[70. lap]" in d["content"] and "kep_lapok" not in d


@pytest.mark.parametrize("nev,adat,kell", [
    ("level.eml", _eml(), ["Feladó: Minta Márta", "Tárgy: Továbbított kérés", "péntekig", "melléklet.pdf (application/pdf, 5"]),
    ("hivas.ics", ("BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VTIMEZONE\r\nDTSTART:19700101T000000\r\nEND:VTIMEZONE\r\n"
                   "BEGIN:VEVENT\r\nSUMMARY:Egyeztetés\\, második\r\n  kör\r\n"
                   "DTSTART;TZID=Europe/Budapest:20270105T093000\r\nLOCATION:2. emelet\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
                   ).encode(), ["Esemény: Egyeztetés, második kör", "Kezdés: 2027-01-05 09:30 (Europe/Budapest)", "Hely: 2. emelet"]),
    ("a.rtf", rb"{\rtf1\ansi\ansicpg1250{\fonttbl{\f0 Arial;}}{\*\generator Riched20;}\pard \'e1rv\'edzt\u369\'fbr\'f5\par "
              rb"m\'e1sodik {\b sor}\tab v\'e9ge}", ["árvíztűrő\nmásodik sor\tvége"]),
    ("a.odt", _odf('<office:body><office:text><text:h>Cím</text:h><text:p>Szia<text:tab/>világ <text:span>vége</text:span>'
                   '</text:p></office:text></office:body>'), ["Cím\nSzia\tvilág vége"]),
    ("a.ods", _odf('<office:body><office:spreadsheet><table:table table:name="Ár"><table:table-row table:number-rows-repeated='
                   '"1048576"><table:table-cell><text:p>alma</text:p></table:table-cell><table:table-cell '
                   'table:number-columns-repeated="16384"/><table:table-cell><text:p>5</text:p></table:table-cell>'
                   '</table:table-row></table:table></office:spreadsheet></office:body>'), ["## Táblázat: Ár", "alma |  | 5"]),
    ("rajz.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><title>Alaprajz</title><text>A <tspan>terem</tspan></text></svg>',
     ["Alaprajz", "A terem"]),
    ("regi.csv", "név;összeg\nőr;5".encode("cp1250"), ["név;összeg", "őr;5"]),
])
def test_a_tobbi_formatum(olvas, nev, adat, kell):
    d = olvas(nev, adat, "image/svg+xml" if nev.endswith(".svg") else "application/octet-stream")
    assert "error" not in d, d
    for k in kell:
        assert k in d["content"], (k, d["content"])


def test_a_zip_csak_tartalomjegyzek(olvas, monkeypatch):
    ki = io.BytesIO()
    with zipfile.ZipFile(ki, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("titok/szerzodes.docx", b"\0" * 5_000_000)
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("a zip nem bontható ki"))
    d = olvas("csomag.zip", ki.getvalue())
    assert "titok/szerzodes.docx (5000000 bájt)" in d["content"] and "külön mellékletben" in d["megjegyzes"][0]


def test_a_mime_dont_ha_a_nev_nem(olvas):
    assert "Kérem a táblát" in olvas("noname", _eml(), "message/rfc822")["content"]


# ══ D: NINCS CSENDES VÁGÁS ═════════════════════════════════════════════════════════════════════════════════════

def test_a_hosszu_szoveg_lapozhato_es_a_vagas_kimondva(olvas):
    teljes = "".join(f"{i:06d}\n" for i in range(18_000))                    # 126 000 karakter
    d = olvas("a.txt", teljes.encode())
    assert d["content"] == teljes[:50_000] and d["kovetkezo_tol"] == 50_000 and d["content_hossz"] == len(teljes.strip())
    assert d["folytatas"].startswith("CSONKA: ") and "tol=50000" in d["folytatas"]
    ossze = d["content"]
    while d.get("kovetkezo_tol"):
        d = olvas("a.txt", teljes.encode(), tol=d["kovetkezo_tol"])
        ossze += d["content"]
    assert ossze == teljes.strip() and "folytatas" not in d
    assert "folytatas" not in olvas("r.txt", b"rovid") and "content_hossz" not in olvas("r.txt", b"rovid")


def test_az_xlsx_minden_lapja_es_sora(olvas):
    d = olvas("nagy.xlsx", _xlsx(12, 300))
    assert "L12S300" in d["content"] and "L1S300" in d["content"]


def test_a_feltoltes_olvasoja_is_kimondja_a_vagast(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x" * 80_000)
    s = server._parse_file_to_text(f, "text/plain")
    assert len(s) == 50_000 and s.endswith("[CSONKA: a fájl szövege 80000 karakter, ez az eleje]")
    f = tmp_path / "a.bin"
    f.write_bytes(b"\0\1")
    assert server._parse_file_to_text(f, "") == ""


# ══ F: ÚTVONAL, EGYIDEJŰSÉG, SZÁL ══════════════════════════════════════════════════════════════════════════════

def test_a_kuldo_fajlneve_nem_kerul_utvonalba(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "UPLOAD_DIR", tmp_path / "fel" / "toltes")
    server.UPLOAD_DIR.mkdir(parents=True)
    g = _Gmail(("../../kint.txt", "text/plain", b"elso"), ("a.txt", "text/plain", b"masodik"), ("a.txt", "text/plain", b"3."))
    monkeypatch.setitem(server._capture_state, "gmail_service", g)

    async def mind():
        return await asyncio.gather(*(server.read_gmail_attachment("m1", i, caller="feldwebel") for i in range(3)))
    assert [json.loads(x).get("content") for x in _run(mind())] == ["elso", "masodik", "3."]
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    assert g.szalak and not any(g.szalak)                                    # letöltés nem az eseményhurok szálán


def test_az_egyreszes_level_csatolmanya(monkeypatch):
    """A levél maga a PDF (nincs `parts`): eddig „No attachments in this message” volt."""
    p = {"filename": "szamla.txt", "mimeType": "text/plain", "body": {"data": base64.urlsafe_b64encode(b"5 db").decode()}}
    monkeypatch.setitem(server._capture_state, "gmail_service", _Gmail(payload=p))
    assert json.loads(_run(server.read_gmail_attachment("m1", 0, caller="feldwebel")))["content"] == "5 db"
    assert [a["filename"] for a in server._extract_attachments(p)] == ["szamla.txt"]


# ══ G: A HIBA NEM TARTALOM ═════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("nev,adat,ok", [
    ("regi.doc", b"\xd0\xcf\x11\xe0", ".docx vagy PDF"), ("regi.ppt", b"\xd0\xcf", ".pptx vagy PDF"),
    ("rossz.pdf", b"nem pdf", "sérült"), ("zart.pdf", _pdf(["titok"], jelszo="abc"), "jelszóval védett"),
    ("rossz.pptx", b"PK\x03\x04semmi", "sérült"), ("rossz.docx", b"semmi", "sérült"), ("rossz.xlsx", b"semmi", "sérült"),
    ("ures.pdf", _pdf(["", ""]), "nincs benne szöveg"),
    ("kod.dat", b"\0\1\2", "ismeretlen formátum"), ("kep.txt", b"\0\1\2", "bináris"), ("rossz.svg", b"<svg><text>", "sérült"),
    ("szkennelt.pdf", _pdf(["", ""], kepes=(0, 1)), "szkennelt PDF (2 lap)")])
def test_a_hiba_kimondva_melyik_fajl_es_mit_lehet_tenni(olvas, nev, adat, ok):
    d = olvas(nev, adat)
    assert "content" not in d and d["filename"] == nev, d
    assert d["error"].startswith(f"a(z) „{nev}” csatolmányt nem tudtam elolvasni: ") and ok in d["error"]
    assert "Teendő: " in d["error"]


def test_a_letoltes_hibaja_kimondva(olvas, monkeypatch):
    monkeypatch.setitem(server._capture_state, "gmail_service", _Gmail(("a.txt", "text/plain", b"x")))
    for i in (5, -1):
        d = json.loads(_run(server.read_gmail_attachment("m1", i, caller="feldwebel")))
        assert f"nincs {i}. csatolmány (a levélben 1 van)" in d["error"]
    d = olvas("ures.txt", b"")
    assert "content" not in d and "„ures.txt” csatolmány üres" in d["error"]


@pytest.mark.parametrize("nev,resz", [("b.docx", "word/document.xml"), ("b.pptx", "ppt/presentation.xml"), ("b.odt", "content.xml")])
def test_a_zip_bomba_megnyitas_elott_megall(olvas, nev, resz):
    ki = io.BytesIO()
    with zipfile.ZipFile(ki, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(resz, b" " * (60 * 1024 * 1024))
    d = olvas(nev, ki.getvalue())
    assert "content" not in d and ("zip-bomba" in d["error"] or "kibontva több mint" in d["error"])


def test_a_docx_gridspan_nem_szaporit(olvas):
    """Egy cella `gridSpan=99999999`-cel: a `row.cells` ennyi cellát adna."""
    from docx import Document
    from docx.oxml.ns import qn
    d = Document()
    t = d.add_table(1, 1)
    t.cell(0, 0).text = "egy"
    t.cell(0, 0)._tc.get_or_add_tcPr().get_or_add_gridSpan().set(qn("w:val"), "99999999")
    ki = io.BytesIO()
    d.save(ki)
    assert olvas("t.docx", ki.getvalue())["content"].endswith("[Táblázat #1]\negy")


# ══ B–C: KÉP ÉS SZKENNELT PDF A FELDWEBEL KÖRÉBEN ══════════════════════════════════════════════════════════════

class _Kapu:
    """`bukik`: a bukó LAPOK száma (a kérés fájlnevéből). A hívás sorszáma nem jó: a lapok egyszerre mennek, a képet
    külön szál készíti elő, a 2. lap néha megelőzi az 1.-t (12-28: a #59 GitHub-futása ezen bukott, 20-ból 2)."""

    def __init__(self, bukik=()):
        self.hivasok, self.bukik = [], bukik

    async def __call__(self, payload, *, purpose="", modell=None):
        self.hivasok.append((payload, purpose, modell))
        nev = payload["messages"][1]["content"][0]["text"].split("„")[1].split("”")[0]
        if any(nev.endswith(f", {n}. lap") for n in self.bukik):
            return None, {"code": "keret", "message": "elfogyott a keret"}, []
        return {"model": modell or "claude-haiku-5-5", "choices": [{"finish_reason": "stop", "message": {
            "role": "assistant", "content": f"SZÖVEG: {nev}"}}]}, None, []


@pytest.fixture
def feldwebel(monkeypatch):
    from feldwebel import BridgeContext, responder

    async def push(_):
        return None

    def f(nev, mime, adat, *, modell="claude-haiku-5-5", kor={"chat_id": "42", "text": "x"}, kapu=None, **args):
        kapu = kapu or _Kapu()
        svc = _Gmail((nev, mime, adat))
        monkeypatch.setattr(llm_kapu, "chat", kapu)
        monkeypatch.setitem(server._capture_state, "gmail_service", svc)
        ctx = BridgeContext(telegram_push=push, get_db=lambda: None, llm_chat=None, capture_state={
            "gmail_service": svc, "_read_gmail_attachment_func": server.read_gmail_attachment})
        r = _run(responder._execute_tool_nyers("read_gmail_attachment", {"message_id": "m1", **args}, ctx, kor, modell=modell))
        return json.loads(r), kapu
    return f


def _png() -> bytes:
    ki = io.BytesIO()
    Image.new("RGB", (300, 200), "white").save(ki, "PNG")
    return ki.getvalue()


def test_a_feldwebel_a_kepet_a_kor_modelljevel_olvassa(feldwebel):
    d, kapu = feldwebel("meghivo.png", "application/octet-stream", _png())
    assert d["content"] == "SZÖVEG: meghivo.png" and "error" not in d
    [(payload, cel, modell)] = kapu.hivasok
    assert (cel, modell) == ("feldwebel/kep-csatolmany", "claude-haiku-5-5")
    assert payload["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_kinai_modellu_korben_a_kep_tiltva_marad(feldwebel):
    for nev, mime, adat in (("a.png", "image/png", _png()), ("s.pdf", "application/pdf", _pdf([""], kepes=(0,)))):
        d, kapu = feldwebel(nev, mime, adat, modell="moonshotai/Kimi-K2.7")
        assert kapu.hivasok == [] and "content" not in d and "csak Claude olvashatja" in d["error"]
        assert "moonshotai/Kimi-K2.7" in d["error"]


def test_a_feladat_ugynok_hivasa_itt_nem_olvastat(feldwebel):
    """`kor` nélkül (feladat-ügynök, Nachtschicht): a saját keretéből, a saját hívásával olvastat."""
    d, kapu = feldwebel("a.png", "image/png", _png(), kor=None)
    assert kapu.hivasok == [] and d["content"].startswith("(image")


def test_a_szkennelt_pdf_lapjai_kepkent_es_lapozhatoan(feldwebel):
    pdf = _pdf([""] * 13, kepes=range(13))
    d, kapu = feldwebel("s.pdf", "application/pdf", pdf)
    assert len(kapu.hivasok) == CK.MAX_LAP and "error" not in d
    assert d["content"].startswith("[1. lap, képként olvasva]\nSZÖVEG: s.pdf, 1. lap") and "[10. lap" in d["content"]
    assert d["kep_lapok_folytatas"].startswith("CSONKA: ") and d["kep_lapok_folytatas"].endswith("lap=11")
    d, kapu = feldwebel("s.pdf", "application/pdf", pdf, lap=11)
    assert len(kapu.hivasok) == 3 and "[13. lap" in d["content"] and "kep_lapok_folytatas" not in d


def test_a_vegyes_pdf_szovege_es_a_kepes_lapja_egyutt(feldwebel):
    d, kapu = feldwebel("v.pdf", "application/pdf", _pdf(["Az elején rendes szöveg van.", "", "A harmadik is az itt."], kepes=(1,)))
    assert "Az elején rendes szöveg van." in d["content"] and "képként álló lap: 2" in d["megjegyzes"][0]
    assert d["kep_lapok_szovege"].startswith("[2. lap, képként olvasva]") and len(kapu.hivasok) == 1


def test_egy_lap_hibaja_kimondva_mind_hibaja_error(feldwebel):
    pdf = _pdf(["", ""], kepes=(0, 1))
    d, _ = feldwebel("s.pdf", "application/pdf", pdf, kapu=_Kapu(bukik=(1,)))
    assert "[2. lap" in d["content"] and "elfogyott a keret" in d["nem_olvasott_lapok"]["1"]
    d, _ = feldwebel("s.pdf", "application/pdf", pdf, kapu=_Kapu(bukik=(1, 2)))
    assert "content" not in d and "elfogyott a keret" in d["error"]


def test_a_csatolmany_tartalma_vedi_a_kort():
    import levelolvaso
    assert levelolvaso.tartalom("read_gmail_attachment", '{"filename": "a.pdf", "content": "x"}')
    assert not levelolvaso.tartalom("read_gmail_attachment", '{"error": "x"}')
