"""CSATOLMÁNY-SZÖVEG (2026-12-26) — egy levélben jött fájl teljes szövege, lapozva, kimondott hibával.

MIÉRT
-----
A Kommandant: „ne kelljen bosszankodni, ha egy emailről van szó — tudja elolvasni a tartalmat is, ha kérem, és a
csatolmányt is.” A régi olvasó (`server._parse_file_to_text`) minden pptx-en elhalt („'list' object has no attribute
'rId'”), a PDF-ből 50 oldalt, az Excelből 10 lapot és 200 sort, mindenből 50 000 karaktert adott, SZÓ NÉLKÜL; az .eml, az
.rtf, az .odt „unsupported format” lett, és ez a tartalom helyén állt, mintha a levélben ez lenne.

HOGYAN
------
* `kinyer(adat, fajlnev, mime)`: a bájtokból dolgozik, ideiglenes fájl nélkül (nincs útvonal, amit a küldő fájlneve
  kivezethetne, és nincs mit törölni). A zip-alapú fájlt megnyitás előtt a `zip_vedelem` átnézi.
* A teljes szöveg kijön (legfeljebb `MAX_SZOVEG` karakter), a `mezok` ebből egy lapot ad (`tol`, mint a
  `levelolvaso.lap`), és kimondja, mekkora az egész és mi a folytatás.
* PDF: PyMuPDF. Amelyik lapon nincs szövegréteg, csak kép, annak a száma a `kep_lapok`-ban jön; azokat a
  `csatolmany_kep` olvassa el Claude-dal (`pdf_lapkep`). Itt nincs LLM-hívás és nincs hálózat.

MIT AD
------
`Kinyert` (szöveg, megjegyzések, képként olvasandó lapok) vagy `Olvashatatlan`: mi nem ment, és mit lehet tenni. A hiba
soha nem a `content` helyén áll.
"""
from __future__ import annotations

import io
import itertools
import mimetypes
import re
import threading
import time
from dataclasses import dataclass, field

import zip_vedelem

LAP_KAR = 50_000                 # egy válasz ennyi karaktert ad (a régi vágás helye)
MAX_SZOVEG = 2_000_000           # a teljes kinyert szöveg
MAX_XML = 40 * 1024 * 1024       # docx, pptx, odt: a kibontott XML együtt (a teljes fa a memóriába épül)
MAX_CELLAHELY = 5_000_000        # xlsx: a bejárt cellahelyek (egy üres, de XFD1048576-ig érő lap 17 milliárd)
MAX_DIA = 500
MAX_PDF_LAP = 2000
MAX_PDF_MP = 90.0
MAX_ZIP_SOR = 500
KEP_EL = 2048                    # a lapkép hosszabb éle (youngereka_docs.MAX_EDGE)

SZOVEGES = (".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".py", ".js", ".ts", ".log", ".yaml", ".yml")
KEPES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff")
REGI = {".doc": ("régi Word-formátum (.doc)", ".docx vagy PDF"), ".xls": ("régi Excel-formátum (.xls)", ".xlsx"),
        ".ppt": ("régi PowerPoint-formátum (.ppt)", ".pptx vagy PDF")}
#: a fájlnév nélküli vagy furcsa nevű csatolmány formátuma a MIME-ból (a `mimetypes` ezeket nem, vagy másként tudja)
MIME_KIT = {"message/rfc822": ".eml", "text/calendar": ".ics", "application/ics": ".ics", "application/rtf": ".rtf",
            "text/rtf": ".rtf", "application/zip": ".zip", "application/x-zip-compressed": ".zip",
            "application/pdf": ".pdf", "image/svg+xml": ".svg", "text/html": ".html", "text/plain": ".txt",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
            "application/vnd.oasis.opendocument.text": ".odt", "application/vnd.oasis.opendocument.spreadsheet": ".ods",
            "application/msword": ".doc", "application/vnd.ms-excel": ".xls", "application/vnd.ms-powerpoint": ".ppt"}
#: a MuPDF nem szálbiztos, a csatolmány-olvasás külön szálon fut
_PDF_ZAR = threading.Lock()


class Olvashatatlan(ValueError):
    """A fájlból nem jön szöveg. `teendo`: mit lehet tenni; `ismeretlen`: nem hiba, csak nem ismert formátum."""

    def __init__(self, ok: str, teendo: str = "", *, ismeretlen: bool = False):
        super().__init__(ok)
        self.teendo, self.ismeretlen = teendo, ismeretlen


@dataclass
class Kinyert:
    szoveg: str = ""
    megjegyzes: list[str] = field(default_factory=list)
    kep_lapok: list[int] = field(default_factory=list)     # PDF: szövegréteg nélküli, képet tartalmazó lapok (1-től)
    lapok: int = 0                                         # PDF: az összes lap


def kiterjesztes(fajlnev: str, mime: str = "") -> str:
    """A formátum: az ismert kiterjesztés, különben a MIME szerint."""
    m = re.search(r"\.[A-Za-z0-9]{1,8}$", str(fajlnev or "").strip())
    kit = m.group(0).lower() if m else ""
    if kit in _OLVASOK or kit in SZOVEGES or kit in KEPES or kit in REGI:
        return kit
    mime = str(mime or "").split(";")[0].strip().lower()
    a_mime = MIME_KIT.get(mime) or (mimetypes.guess_extension(mime) or "" if mime.startswith("image/") else "")
    return a_mime or (".txt" if mime.startswith("text/") else kit)


def kep_e(fajlnev: str, mime: str = "") -> bool:
    """Képolvasónak való kép-e. Az SVG nem: az XML, a szövege kiolvasható."""
    kit = kiterjesztes(fajlnev, mime)
    return kit in KEPES or (kit != ".svg" and str(mime or "").lower().startswith("image/"))


class _Gyujto:
    """Szöveggyűjtő a `MAX_SZOVEG` határig."""

    def __init__(self):
        self.reszek, self.hossz, self.tele = [], 0, False

    def __call__(self, s) -> bool:
        """Hozzáteszi; hamis, ha betelt."""
        s = str(s or "")
        if self.hossz + len(s) > MAX_SZOVEG:
            s, self.tele = s[:MAX_SZOVEG - self.hossz], True
        self.reszek.append(s)
        self.hossz += len(s) + 1
        return not self.tele

    def kesz(self, *megj: str) -> Kinyert:
        m = [x for x in megj if x]
        if self.tele:
            m.append(f"a fájl szövege hosszabb {MAX_SZOVEG} karakternél, a többit nem olvastam ki")
        return Kinyert("\n".join(self.reszek).strip(), m)


# ══ ZIP-ALAPÚ FÁJLOK ═══════════════════════════════════════════════════════════════════════════════════════════

class _XmlMeret:
    """A csomag XML-részeinek együttes mérete (zip_vedelem-fogadó)."""

    def __init__(self):
        self.n = 0

    def __call__(self, nev: str):
        return self if nev.lower().endswith((".xml", ".rels")) else None

    def tesz(self, d: bytes):
        self.n += len(d)
        if self.n > MAX_XML:
            raise zip_vedelem.TulNagy(f"a dokumentum XML-je kibontva több mint {zip_vedelem.mb(MAX_XML)}")

    def vege(self):
        pass


def _xml(adat: bytes):
    from lxml import etree
    return etree.fromstring(adat, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))


def _docx_bek(p) -> str:
    """Egy bekezdés szövege, az űrlapmező (`w:sdt`) és a követett beszúrás (`w:ins`) szövegével — a python-docx
    `Paragraph.text`-je ezeket szó nélkül kihagyja."""
    from docx.text.run import Run
    return "".join(Run(r, None).text for r in p.xpath("./w:r | ./w:hyperlink//w:r | ./w:sdt//w:r | ./w:ins//w:r"))


def _docx(adat: bytes) -> Kinyert:
    zip_vedelem.atnez(adat, _XmlMeret())
    from docx import Document
    from docx.oxml.ns import qn
    try:
        torzs = Document(io.BytesIO(adat)).element.body
    except Exception as e:  # noqa: BLE001 — sérült/szabálytalan csomag (11-23): a szöveg a zipből még kiolvasható
        szoveg = docx_zipbol(io.BytesIO(adat))
        if not szoveg:
            raise Olvashatatlan(f"a Word-fájl sérült ({type(e).__name__})", "kérd újra a feladótól") from e
        return Kinyert(szoveg, ["a fájl szabálytalan, a szövege közvetlenül a csomagból jött"])
    gy, tablak = _Gyujto(), []
    kint = {qn("w:tbl"), "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"}
    for e in torzs.iter(qn("w:p"), qn("w:tbl")):
        if any(x.tag in kint for x in e.iterancestors()):
            continue
        if e.tag == qn("w:tbl"):
            tablak.append(e)
        elif not gy(_docx_bek(e)):
            break
    for i, t in enumerate(tablak, 1):          # a valódi adat sokszor a táblában van
        gy(f"\n[Táblázat #{i}]")
        for sor in t.iter(qn("w:tr")):
            cellak = sor.xpath("./w:tc | ./w:sdt//w:tc")
            if not gy(" | ".join(" ".join(_docx_bek(p) for p in c.iter(qn("w:p"))).strip() for c in cellak)):
                break
    return gy.kesz()


def docx_zipbol(forras) -> str:
    """A .docx szövege közvetlenül a zipből (`word/document.xml`), a python-docx nélkül — TARTALÉK (11-23).

    A Word sok hibát elnéz, a python-docx nem: egy tanulmány azért nem volt olvasható, mert egy képe nincs bejegyezve a
    `[Content_Types].xml`-ben. A szöveghez a képekre nincs szükség: bekezdésenként a `<w:t>` elemek; a tabulátor és a
    sortörés `<w:t>`-ként kerül a helyére, a táblázatcellák bekezdései sorban jönnek."""
    import html
    import zipfile
    with zipfile.ZipFile(forras) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = xml[:xml.rfind("</w:p>") + 6]        # lezáratlan bekezdésen a kereső ne fusson végig újra meg újra
    sorok = []
    for bek in re.findall(r"<w:p[ >].*?</w:p>|<w:p/>", xml, re.S):
        bek = re.sub(r"<w:t(?:\s[^>]*)?/>", "", bek)   # 11-23 este: az üres <w:t …/> a következő futás XML-jét nyelte el
        bek = re.sub(r"<w:tab/>", "<w:t>\t</w:t>", bek)
        bek = re.sub(r"<w:br[^>]*/>", "<w:t>\n</w:t>", bek)
        sorok.append(html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", bek, re.S))))
    return "\n".join(sorok).strip()


def _pptx(adat: bytes) -> Kinyert:
    zip_vedelem.atnez(adat, _XmlMeret())
    from pptx import Presentation
    diak = Presentation(io.BytesIO(adat)).slides
    gy = _Gyujto()

    def alakzatok(lista):
        for a in lista:
            if hasattr(a, "shapes"):                       # csoport: a benne lévők is
                alakzatok(a.shapes)
            elif getattr(a, "has_table", False):
                for sor in a.table.rows:
                    gy(" | ".join(c.text.strip() for c in sor.cells))
            elif getattr(a, "has_text_frame", False) and a.text_frame.text.strip():
                gy(a.text_frame.text)
    for i, dia in enumerate(itertools.islice(diak, MAX_DIA), 1):
        if not gy(f"\n## Dia #{i}"):
            break
        alakzatok(dia.shapes)
        jegyzet = dia.notes_slide.notes_text_frame if dia.has_notes_slide else None
        if jegyzet is not None and jegyzet.text.strip():
            gy(f"[Előadói jegyzet] {jegyzet.text}")
    return gy.kesz(f"{len(diak)} dia van, az első {MAX_DIA} diát olvastam ki" if len(diak) > MAX_DIA else "")


def _xlsx_atnezve(adat: bytes) -> Kinyert:
    import xlsx_kitolto
    xlsx_kitolto.atvizsgal(adat)
    return xlsx(adat)


def xlsx(adat: bytes) -> Kinyert:
    """A munkafüzet szövege lapról lapra. A hívó előbb nézesse át (`xlsx_kitolto.atvizsgal`)."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(adat), data_only=True, read_only=True)
    gy, hely, megj = _Gyujto(), MAX_CELLAHELY, ""
    for nev in wb.sheetnames:
        ws = wb[nev]
        if not hasattr(ws, "iter_rows"):                   # diagramlap
            continue
        gy(f"\n## Munkafüzet: {nev}")
        for i, sor in enumerate(ws.iter_rows(values_only=True), 1):
            hely -= len(sor) + 1
            if hely <= 0:
                megj = f"a „{nev[:40]}” lap {i}. soránál megálltam (a táblázat kiterjedése túl nagy), további sorok kihagyva"
                break
            cellak = [str(c) if c is not None else "" for c in sor]
            if any(cellak) and not gy(" | ".join(cellak).rstrip(" |")):
                break
        if megj or gy.tele:
            break
    wb.close()
    return gy.kesz(megj)


def _odf(adat: bytes) -> Kinyert:
    """OpenDocument (.odt, .ods): a `content.xml`. Az ismételt sor és cella (`number-*-repeated`) egyszer íródik ki."""
    import zipfile
    zip_vedelem.atnez(adat, _XmlMeret())
    with zipfile.ZipFile(io.BytesIO(adat)) as z:
        gyoker = _xml(z.read("content.xml"))
    T, X = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}", "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    gy, ismetelt = _Gyujto(), False

    def bek(e) -> str:
        ki = [e.text or ""]
        for g in e:
            if isinstance(g.tag, str):
                ki.append({X + "tab": "\t", X + "line-break": "\n", X + "s": " "}.get(g.tag) or bek(g))
            ki.append(g.tail or "")
        return "".join(ki)
    for e in gyoker.iter(X + "p", X + "h", T + "table", T + "table-row"):
        if e.tag == T + "table":
            gy(f"\n## Táblázat: {e.get(T + 'name') or ''}")
        elif e.tag == T + "table-row":
            cellak = [" ".join(bek(p) for p in c.iter(X + "p", X + "h")) for c in e if isinstance(c.tag, str)]
            if any(cellak):
                ismetelt = ismetelt or int(e.get(T + "number-rows-repeated") or 1) > 1
                gy(" | ".join(cellak).rstrip(" |"))
        elif not any(x.tag == T + "table-row" for x in e.iterancestors()):
            gy(bek(e))
        if gy.tele:
            break
    return gy.kesz("az azonos tartalmú, ismételt sorok egyszer szerepelnek" if ismetelt else "")


def _zip(adat: bytes) -> Kinyert:
    """Csak a tartalomjegyzék: semmi nem bomlik ki."""
    import zipfile
    if adat.count(b"PK\x01\x02") > 50_000:
        raise Olvashatatlan("a zip tartalomjegyzéke túl hosszú", "nyisd meg a saját gépeden")
    try:
        with zipfile.ZipFile(io.BytesIO(adat)) as z:
            lista = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, NotImplementedError, ValueError) as e:
        raise Olvashatatlan("a zip sérült", "kérd újra a feladótól") from e
    gy = _Gyujto()
    gy(f"ZIP-csomag, {len(lista)} fájl (csak a tartalomjegyzék, nem bontottam ki):")
    for i in lista[:MAX_ZIP_SOR]:
        gy(f"- {i.filename[:300]} ({i.file_size} bájt{', jelszóval védve' if i.flag_bits & 1 else ''})")
    return gy.kesz("a zipben lévő fájlok szövege nincs kiolvasva: ha kell, kérd a feladótól külön mellékletben",
                   f"az első {MAX_ZIP_SOR} fájl látszik" if len(lista) > MAX_ZIP_SOR else "")


# ══ PDF ════════════════════════════════════════════════════════════════════════════════════════════════════════

def _pdf_nyit(adat: bytes):
    import pymupdf
    try:
        doc = pymupdf.open(stream=adat, filetype="pdf")
    except Exception as e:  # noqa: BLE001 — a MuPDF saját kivételei
        raise Olvashatatlan("a PDF sérült, nem nyílik meg", "kérd újra a feladótól") from e
    if doc.needs_pass:
        doc.close()
        raise Olvashatatlan("a PDF jelszóval védett", "kérd el a feladótól jelszó nélkül")
    return doc


def _pdf(adat: bytes) -> Kinyert:
    gy, kepes, hibas, megj, t0 = _Gyujto(), [], [], "", time.monotonic()
    with _PDF_ZAR, _pdf_nyit(adat) as doc:
        n = doc.page_count
        for i in range(n):
            if i >= MAX_PDF_LAP or time.monotonic() - t0 > MAX_PDF_MP:
                megj = f"a PDF {n} lapos, az első {i} lapot olvastam ki"
                break
            try:
                lap = doc.load_page(i)
                t = (lap.get_text() or "").strip()
                if len(t) < 20 and (lap.get_images() or (not t and lap.get_cdrawings())):
                    kepes.append(i + 1)
            except Exception:  # noqa: BLE001 — egy hibás lap ne vigye el a többit
                hibas.append(i + 1)
                continue
            if t and not gy(f"[{i + 1}. lap]\n{t}" if n > 1 else t):
                break
    k = gy.kesz(megj, f"nem olvasható lap: {_felsorol(hibas)}" if hibas else "")
    k.kep_lapok, k.lapok = kepes, n
    return k


def pdf_lapkep(adat: bytes, lapok: list[int]) -> list[bytes]:
    """A kért lapok (1-től) képe PNG-ben, 150 dpi, legfeljebb `KEP_EL` képpontos éllel."""
    import pymupdf
    ki = []
    with _PDF_ZAR, _pdf_nyit(adat) as doc:
        for n in lapok:
            lap = doc.load_page(n - 1)
            nagyitas = min(150 / 72, KEP_EL / max(lap.rect.width, lap.rect.height, 1))
            ki.append(lap.get_pixmap(matrix=pymupdf.Matrix(nagyitas, nagyitas)).tobytes("png"))
    return ki


def _felsorol(lapok: list[int], legfeljebb: int = 20) -> str:
    return ", ".join(map(str, lapok[:legfeljebb])) + (f" … (összesen {len(lapok)})" if len(lapok) > legfeljebb else "")


# ══ LEVÉL, NAPTÁR, RTF, SZÖVEG ═════════════════════════════════════════════════════════════════════════════════

def dekodol(adat: bytes) -> str:
    """UTF-8 (BOM-mal is), UTF-16 a BOM-járól, különben cp1250 (a régi magyar táblázatkezelők CSV-je)."""
    if adat[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return adat.decode("utf-16", "replace")
    try:
        return adat.decode("utf-8-sig")
    except UnicodeDecodeError:
        return adat.decode("cp1250", "replace")


def _szoveges(adat: bytes) -> Kinyert:
    if b"\x00" in adat[:4096] and adat[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise Olvashatatlan("a fájl a neve szerint szöveg, de bináris tartalmú", "kérd más formátumban")
    gy = _Gyujto()
    gy(dekodol(adat))
    return gy.kesz()


def _html(s: str) -> str:
    from levelolvaso import _alap_tisztito
    return _alap_tisztito(s)


def _eml(adat: bytes) -> Kinyert:
    import email
    from email import policy
    m = email.message_from_bytes(adat, policy=policy.default)
    gy = _Gyujto()
    for nev, cim in (("from", "Feladó"), ("to", "Címzett"), ("cc", "Másolat"), ("date", "Dátum"), ("subject", "Tárgy")):
        if m[nev]:
            gy(f"{cim}: {m[nev]}")
    torzs = m.get_body(preferencelist=("plain", "html"))
    if torzs is not None:
        try:
            t = torzs.get_content()
        except (LookupError, ValueError):                  # ismeretlen kódolás
            t = dekodol(torzs.get_payload(decode=True) or b"")
        gy("\n" + (_html(t) if torzs.get_content_type() == "text/html" else t).strip())
    mell = [r for r in m.walk() if r.get_filename()]
    if mell:
        gy("\nMellékletek ebben a levélben:")
        for r in mell[:100]:
            gy(f"- {r.get_filename()} ({r.get_content_type()}, {len(r.get_payload(decode=True) or b'')} bájt)")
    return gy.kesz("a csatolt levél saját mellékleteinek csak a neve látszik" if mell else "")


ICS_MEZO = {"SUMMARY": "Esemény", "DTSTART": "Kezdés", "DTEND": "Vége", "DUE": "Határidő", "LOCATION": "Hely",
            "ORGANIZER": "Szervező", "ATTENDEE": "Résztvevő", "STATUS": "Állapot", "RRULE": "Ismétlődés",
            "URL": "Link", "DESCRIPTION": "Leírás", "METHOD": "Típus"}


def _ics(adat: bytes) -> Kinyert:
    gy, melyseg = _Gyujto(), []
    for sor in re.sub(r"\r?\n[ \t]", "", dekodol(adat)).splitlines():      # a hajtogatott sorok össze
        fej, _, ertek = sor.partition(":")
        nev, *param = fej.split(";")
        nev = nev.upper()
        if nev == "BEGIN":
            melyseg.append(ertek.strip().upper())
            if melyseg[-1] in ("VEVENT", "VTODO"):
                gy("")
        elif nev == "END":
            melyseg = melyseg[:-1]
        elif nev in ICS_MEZO and (melyseg[-1:] or [""])[0] in ("VCALENDAR", "VEVENT", "VTODO"):
            ertek = re.sub(r"\\([,;\\])", r"\1", re.sub(r"\\[nN]", "\n", ertek))
            d = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)\d\d(Z?))?", ertek)
            if d:
                zona = next((p[5:] for p in param if p.upper().startswith("TZID=")), "UTC" if d[6] else "")
                ertek = f"{d[1]}-{d[2]}-{d[3]}" + (f" {d[4]}:{d[5]}" if d[4] else "") + (f" ({zona})" if zona else "")
            gy(f"{ICS_MEZO[nev]}: {ertek}")
    if not gy.hossz:
        raise Olvashatatlan("a naptárfájlban nincs esemény", "kérd újra a feladótól")
    return gy.kesz()


#: az RTF nem látható csoportjai (betűkészlet, stílus, kép, beágyazott objektum …)
RTF_KIMARAD = frozenset("fonttbl colortbl stylesheet info pict object themedata colorschememapping latentstyles datastore "
                        "listtable listoverridetable rsidtbl generator filetbl revtbl xmlnstbl fldinst header footer "
                        "headerl headerr headerf footerl footerr footerf bkmkstart bkmkend nonshppict".split())
RTF_JEL = {"par": "\n", "line": "\n", "sect": "\n", "page": "\n", "row": "\n", "tab": "\t", "cell": " | ", "emdash": "—",
           "endash": "–", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”", "bullet": "•"}
_RTF = re.compile(r"\\([a-z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.I)


def _rtf(adat: bytes) -> Kinyert:
    if not adat.lstrip().startswith(b"{\\rtf"):
        raise Olvashatatlan("a fájl nem RTF, bár a neve az", "kérd más formátumban")
    s = adat.decode("latin-1")
    kod = re.search(r"\\ansicpg(\d{3,5})", s)
    kod = f"cp{kod.group(1)}" if kod else "cp1250"
    ki, verem, rejt, uc, ugor, hossz = [], [], False, 1, 0, 0
    for m in _RTF.finditer(s):
        szo, szam, hexa, jel, zarojel, sima = m.groups()
        uj = ""
        if zarojel == "{":
            verem.append((rejt, uc))
        elif zarojel == "}":
            rejt, uc = verem.pop() if verem else (False, 1)
        elif szo:
            if szo in RTF_KIMARAD:
                rejt = True
            elif szo == "uc":
                uc = int(szam or 1)
            elif szo == "u" and szam:
                uj, ugor = chr(int(szam) % 65536), uc
            elif szo == "bin":                             # nyers bináris: az RTF többi része nem értelmezhető biztosan
                raise Olvashatatlan("az RTF nyers bináris részt tartalmaz", "kérd .docx-ben vagy PDF-ben")
            else:
                uj, ugor = RTF_JEL.get(szo, ""), 0
        elif hexa:
            if ugor:
                ugor -= 1
            else:
                try:
                    uj = bytes.fromhex(hexa).decode(kod, "replace")
                except LookupError:
                    uj = bytes.fromhex(hexa).decode("cp1250", "replace")
        elif jel:
            if jel == "*":
                rejt = True
            uj = {"~": "\u00a0", "_": "-"}.get(jel, jel if jel in "\\{}" else "")
        elif sima:
            uj, ugor = sima[ugor:], max(0, ugor - len(sima))
        if uj and not rejt:
            ki.append(uj)
            hossz += len(uj)
            if hossz > MAX_SZOVEG:
                break
    gy = _Gyujto()
    gy("".join(ki).encode("utf-16", "surrogatepass").decode("utf-16", "replace"))
    return gy.kesz()


def _svg(adat: bytes) -> Kinyert:
    gy = _Gyujto()
    for e in _xml(adat).iter():
        if isinstance(e.tag, str) and e.tag.rsplit("}", 1)[-1] in ("text", "title", "desc"):
            gy(" ".join("".join(e.itertext()).split()))
    return gy.kesz("SVG-rajz: csak a benne lévő szöveg, a rajz maga nincs leírva")


_OLVASOK = {".docx": _docx, ".docm": _docx, ".dotx": _docx, ".pptx": _pptx, ".pptm": _pptx, ".ppsx": _pptx,
            ".xlsx": _xlsx_atnezve, ".xlsm": _xlsx_atnezve, ".pdf": _pdf, ".odt": _odf, ".ods": _odf, ".odp": _odf,
            ".zip": _zip, ".eml": _eml, ".ics": _ics, ".rtf": _rtf, ".svg": _svg}


# ══ BELÉPŐK ════════════════════════════════════════════════════════════════════════════════════════════════════

def kinyer(adat: bytes, fajlnev: str, mime: str = "") -> Kinyert:
    """A fájl teljes szövege. `Olvashatatlan`, ha nem megy — más kivétel nem jön ki belőle."""
    kit = kiterjesztes(fajlnev, mime)
    if not adat:
        raise Olvashatatlan("a fájl üres (0 bájt)", "kérd újra a feladótól")
    if kit in REGI:
        nev, helyette = REGI[kit]
        raise Olvashatatlan(f"{nev}, ezt a Bridge nem tudja megnyitni", f"kérd {helyette} formátumban, vagy mentsd át")
    fv = _OLVASOK.get(kit) or (_szoveges if kit in SZOVEGES else None)
    if fv is None:
        raise Olvashatatlan(f"ismeretlen formátum ({kit or mime or 'nincs kiterjesztése'})",
                            "kérd PDF-ben, .docx-ben vagy .xlsx-ben", ismeretlen=True)
    try:
        return fv(adat)
    except Olvashatatlan:
        raise
    except zip_vedelem.CsomagHiba as e:
        raise Olvashatatlan(str(e), "kérd újra, jelszó nélkül és kisebb méretben") from e
    except Exception as e:  # noqa: BLE001 — sérült idegen fájl: bármi jöhet az olvasóból
        raise Olvashatatlan(f"a fájl sérült, vagy nem az, aminek a neve mondja ({type(e).__name__}: {str(e)[:150]})",
                            "kérd újra a feladótól, vagy PDF-ben") from e


def hiba(fajlnev: str, e: Exception) -> str:
    """„a(z) „x.pdf” csatolmányt nem tudtam elolvasni: <ok>. Teendő: <mit lehet tenni>.”"""
    from xlsx_kitolto import tiszta
    teendo = getattr(e, "teendo", "")
    return (f"a(z) „{tiszta(fajlnev) or 'névtelen'}” csatolmányt nem tudtam elolvasni: {e}."
            + (f" Teendő: {teendo}." if teendo else ""))


def lap(szoveg: str, tol=0) -> dict:
    """`content`: a szöveg egy lapja; ha nem az egész, `content_hossz`, `kovetkezo_tol` és `folytatas` (kimondva)."""
    import levelolvaso
    m = levelolvaso.lap(szoveg, tol, LAP_KAR)
    ki = {"content": m["body"]}
    if m.get("body_tol") or m.get("kovetkezo_tol"):
        eleje, n = m.get("body_tol", 0), m["body_hossz"]
        ki["content_hossz"] = n
        if m.get("kovetkezo_tol"):
            ki["kovetkezo_tol"] = m["kovetkezo_tol"]
            ki["folytatas"] = (f"CSONKA: a szöveg {n} karakter, ez a {eleje + 1}–{m['kovetkezo_tol']}. karakter; a "
                               f"folytatás ugyanez a hívás, tol={m['kovetkezo_tol']}")
        elif eleje >= n:
            ki["folytatas"] = f"a szöveg {n} karakter, a(z) {eleje}. karakter után nincs több"
    return ki


def mezok(adat: bytes, fajlnev: str, mime: str = "", tol=0) -> dict:
    """A `read_gmail_attachment` tartalom-mezői (külön szálon fut). Sosem dob: hibánál `error`, `content` nélkül."""
    import xlsx_kitolto
    ki: dict = {}
    try:
        if xlsx_kitolto.xlsx_e(fajlnev, mime):
            kinyert: list[Kinyert] = []

            def szoveg() -> str:
                kinyert.append(xlsx(adat))
                return kinyert[0].szoveg
            # az átnézés egyszer fut (a cellatérképpel együtt); ha a fájl nem nyitható, a szövegolvasó sem kapja meg
            ki, sz = xlsx_kitolto.csatolmany(adat, szoveg)
            if not kinyert:
                raise Olvashatatlan(sz.strip("() "), "kérd újra a feladótól, kisebb fájlban")
            k = kinyert[0]
        else:
            k = kinyer(adat, fajlnev, mime)
    except Olvashatatlan as e:
        return {**ki, "error": hiba(fajlnev, e)}
    if k.kep_lapok:
        ki |= {"lapok": k.lapok, "kep_lapok": k.kep_lapok}
        if not k.szoveg:
            return {**ki, "error": hiba(fajlnev, Olvashatatlan(
                f"szkennelt PDF ({k.lapok} lap), nincs benne szövegréteg, a lapjai képek",
                "kérd a Feldwebeltől, Claude-modellű körben képként elolvassa"))}
        k.megjegyzes.append(f"szövegréteg nélküli, képként álló lap: {_felsorol(k.kep_lapok)}")
    if not k.szoveg:
        return {**ki, "error": hiba(fajlnev, Olvashatatlan("megnyílt, de nincs benne szöveg",
                                                         "nyisd meg, vagy kérdezd meg a feladót, mi van benne"))}
    if k.megjegyzes:
        ki["megjegyzes"] = k.megjegyzes
    return ki | lap(k.szoveg, tol)


def fajl_szoveg(ut, mime: str = "") -> str:
    """A feltöltések olvasója (`server._parse_file_to_text`): a szöveg eleje, a vágás kimondva. Ismeretlen formátumnál
    üres; hibánál a „(File parse error: …)” jel (a HOPSZ erről ismeri fel)."""
    try:
        k = kinyer(ut.read_bytes(), ut.name, mime)
    except Olvashatatlan as e:
        return "" if e.ismeretlen else f"(File parse error: {e})"
    jegyzet = "".join(f"\n[{m}]" for m in k.megjegyzes)
    if not k.szoveg and k.kep_lapok:
        return f"(File parse error: szkennelt PDF, {k.lapok} lap, nincs benne szövegréteg)"
    if len(k.szoveg) + len(jegyzet) > LAP_KAR:
        jegyzet += f"\n[CSONKA: a fájl szövege {len(k.szoveg)} karakter, ez az eleje]"
    return k.szoveg[:LAP_KAR - len(jegyzet)] + jegyzet
