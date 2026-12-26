"""XLSX-KITÖLTŐ (2026-12-21, Faber #49, panaszból javítás) — a levélhez csatolt táblázat sárga celláit a Bridge kitölti, és
a kitöltött fájlt a válasz-piszkozathoz csatolja. Elküldeni nem tud: a Kommandant nézi át és küldi.

MIÉRT
-----
Egy levélhez táblázat jött, a sárga cellákat kérték kitöltve vissza, és több éjszakai kör sem tudta megcsinálni. A pontos
ok:
  * a LETÖLTÉS működött (`read_gmail_attachment`, `csatolmany_kep.gmail_csatolmany`);
  * a FORMÁZÁS OLVASÁSA hiányzott: a szerver xlsx-olvasója (`server._parse_file_to_text`) `read_only` + `values_only`
    módban csak a cellák szövegét adta, cellacím és kitöltőszín nélkül;
  * az ÍRÁS hiányzott: egyik ügynöknek sem volt eszköze, ami egy xlsx-be ír;
  * a CSATOLÁS hiányzott: a Nachtschicht `gmail_tervezet`-je csak sima szöveges piszkozatot írt, mellékletet nem.
Kódhiány volt, nem emberi teendő.

HOGYAN
------
* OLVASÁS (`olvaso_mezok`): a `read_gmail_attachment` xlsx-nél (a szerver egy hívási pontja) a szöveg MELLÉ cellánként
  adja az értéket és a kitöltőszínt (`cellaterkep`), a sárga cellákat külön (`sarga_cellak`: cella, oszlopfejléc,
  sorcímke). A szín feloldása determinisztikus: közvetlen RGB, a munkafüzet témaszíne árnyalattal (`tint`), az indexelt
  paletta. „Sárga” = a színkör 40–70°-a, legalább 15% telítettség és 75% világosság (FFFF00, FFF2CC, FFEB9C, FFC000).
* ÍRÁS (`kitolt`): openpyxl-lel, a cella stílusához nem nyúl (a kitöltés, a betű, a keret, a számformátum marad).
  Képletet nem ír felül; az „=”-vel kezdődő szöveg szöveg marad (nem képlet); egyesített cellánál a bal felső cellába
  ír. Utána VISSZAOLVAS: minden beírt cella értéke és kitöltőszíne egyezik-e, és nem veszett-e el rész a fájlból (rajz,
  diagram, kép, makró, kimutatás) — ami elveszett, azt kimondja.
* VÉDELEM (`atvizsgal`, 12-26): a melléklet idegen fájl, ezért a megnyitása ELŐTT folyamosan átnézve (`zip_vedelem`:
  kibontott méret, arány, bejegyzések; itt: cellák, egyesített terület, ismételt lapok). Fölötte érthető hiba.
* CSATOLÁS (`csatol`): a meglévő piszkozat (`drafts.get raw` → a régi melléklet azonos nevű példánya ki, az új be →
  `drafts.update`). A meglévő piszkozat szövegéhez SOHA nem nyúl (12-26): lehet, hogy a Kommandant kézzel írta, és
  visszavonás nincs. A kapott `body` ilyenkor a válaszban jön vissza (`javasolt_szoveg`). Utána VISSZAOLVAS: a piszkozat mellékletét letölti, és a
  bájtjai SHA-256-tal egyeznek-e (`ellenorizve`). „Csatolva” csak erre mondható (csatlakozó = ír, olvas, ellenőriz).
* A piszkozat: a `draft_id`, vagy a forráslevél szálának legfrissebb piszkozata; ha nincs, a `body`-val új
  válasz-piszkozat (`nachtschicht.BridgeForras.tervezet`, a meglévő út), és ahhoz csatol.
* EGY ESZKÖZ, EGY ÍRÁSI ÚT: a `gmail_tervezet` (a bizalmi kapuban `tervezet`: belső munkatermék, kifelé nem hat). A
  Nachtschicht és a feladat-ügynök a `SAJAT_DEFS`-ből kapja, a Feldwebel ugyanezt a definíciót a rejtett
  `xlsx_kitoltes` kategóriában (a kitöltés szavára a kód tölti elő, vagy a `levelezes` betöltésével jön), csak
  Claude-körben (a levél és a táblázat tartalma a Kommandanté).
* Küldő hívás ebben a modulban nincs (a teszt a forrásban ellenőrzi).
* KAPCSOLÓ: `XLSX_KITOLTES` — alapból BE (a Kommandant kívánsága, és a hatása csak piszkozat: kifelé semmi nem megy).
  `.xlsm`: olvasni lehet, kitölteni nem (a makró elveszne).
  `0` / `ki`: a melléklet-olvasó a régi (csak szöveg), a kitöltés kimondott hibát ad, a szöveges tervezet marad.

MIT AD
------
A `read_gmail_attachment` xlsx-nél: `sarga_db`, `sarga_cellak`, `cellaterkep` (és a régi `content`). A `gmail_tervezet`
`xlsx` mezővel: `draft_id`, `link`, `csatolmany`, `ellenorizve`, `xlsx` (lap, beírt cellák, kihagyottak az okkal, a
kitöltetlen sárgák, az elveszett részek). Sosem dob: a hiba kimondva az `error` mezőben; ha közben új piszkozat készült,
a `draft_id` és az `allapot` akkor is benne van.
"""
from __future__ import annotations

import asyncio
import base64
import colorsys
import email
import email.policy
import hashlib
import io
import json
import logging
import os
import posixpath
import re
import unicodedata
import zipfile
from datetime import date, datetime, time
from email.message import EmailMessage
from xml.etree import ElementTree
from xml.parsers import expat

import zip_vedelem
from zip_vedelem import CsomagHiba, TulNagy

logger = logging.getLogger("xlsx_kitolto")

ESZKOZ = "gmail_tervezet"
KATEGORIA = "xlsx_kitoltes"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

MAX_BAJT = 15 * 1024 * 1024          # ennél nagyobb munkafüzetet nem nyit meg (memória)
# a megnyitás előtti ellenőrzés korlátai (`atvizsgal`): fölöttük az openpyxl memóriája elszállna
MAX_NYIT_CELLA = 200_000             # cella a munkafüzetben
MAX_TERULET = 200_000                # az egyesített (és egyéb kiterített) tartományok cellái együtt
MAX_EGYEB_ELEM = 250_000             # minden más XML-elem (sor, szabály, rajz, kimutatás)
MAX_NYIT_BAJT = 100 * 1024 * 1024    # kibontott méret
MAX_LAP = 200                        # munkalap
MAX_ELEM = 4_000_000                 # XML-elem összesen — e fölött a szövegolvasó sem nyitja meg
MAX_SZOVEGTAR = 1_000_000            # a közös szövegtár (sharedStrings) elemei
MAX_STILUS = 150_000                 # stílus, név, hivatkozás (az Excel korlátja 65 490 cellaformátum)
MAX_EGY_SZOVEG = 8 * 1024 * 1024     # két elem közti legnagyobb szöveg
MAX_OSZLOP = 16_384
NEV_MAX_KAR = 80                     # a levélből jött lap- és fájlnév legfeljebb ennyi karakter az eredményben
MAX_CELLA = 40_000                   # a cellatérkép legfeljebb ennyi cellát néz végig munkafüzetenként
TERKEP_MAX_KAR = 30_000              # a cellatérkép szövege legfeljebb ennyi karakter (a vágás kimondva)
SARGA_MAX = 300                      # a sárga cellák listája legfeljebb ennyi elem (a többi a térképen)
ERTEK_MAX_KAR = 200                  # egy cella értéke a térképen legfeljebb ennyi karakter
IRAS_MAX = 500                       # egy kitöltés legfeljebb ennyi cellát ír
SZAL_PISZKOZAT_MAX = 10              # a szál piszkozatai közül legfeljebb ennyinek nézi meg az idejét
CSAK_CLAUDE = "a táblázat és a levél a Kommandanté: a kitöltés csak Claude-körben fut"

#: a fájl részei, amiket az openpyxl nem mindig őriz meg — ha az eredetiben megvoltak, és a kitöltöttből hiányoznak,
#: a jelentés kimondja (a Kommandant ne egy csonka táblázatot küldjön el, tudtán kívül)
ORZENDO_RESZEK = ("xl/drawings/", "xl/charts/", "xl/media/", "xl/pivotTables/", "xl/pivotCache/", "xl/vbaProject.bin",
                  "xl/externalLinks/", "xl/activeX/", "xl/ctrlProps/", "xl/threadedComments/", "xl/comments")
ORZENDO_NEV = {"xl/drawings/": "rajz/alakzat", "xl/charts/": "diagram", "xl/media/": "kép", "xl/pivotTables/": "kimutatás",
               "xl/pivotCache/": "kimutatás-gyorstár", "xl/vbaProject.bin": "makró", "xl/externalLinks/": "külső hivatkozás",
               "xl/activeX/": "ActiveX-vezérlő", "xl/ctrlProps/": "űrlapvezérlő", "xl/threadedComments/": "szálas megjegyzés",
               "xl/comments": "megjegyzés"}


def _hiba(szoveg: str) -> str:
    return json.dumps({"error": szoveg}, ensure_ascii=False)


def tiszta(szoveg, hatar: int = NEV_MAX_KAR) -> str:
    """A küldőtől jövő név (lap, fájl) egy sorban, vezérlő- és láthatatlan jelek nélkül, röviden: idegen szöveg, ami
    az eszköz eredményében a gép mondatai közé kerül."""
    s = "".join(" " if unicodedata.category(c)[0] == "C" or c in "\u2028\u2029" else c for c in str(szoveg or ""))
    s = " ".join(s.split())
    return s if len(s) <= hatar else s[:hatar - 1].rstrip() + "…"


KI_ERTEKEK = ("0", "ki", "off", "false", "nem")


def bekapcsolva() -> bool:
    """`XLSX_KITOLTES` (alap: be), hívásonként olvasva."""
    return (os.environ.get("XLSX_KITOLTES") or "1").strip().lower() not in KI_ERTEKEK


def xlsx_e(fajlnev: str | None, mime: str | None = "") -> bool:
    """Office Open XML munkafüzet-e (a fájlnév vagy a MIME szerint). A régi .xls nem (azt az openpyxl nem nyitja)."""
    n = str(fajlnev or "").lower()
    return n.endswith((".xlsx", ".xlsm")) or str(mime or "").lower() == XLSX_MIME


# ══ 1. SZÍNEK ══════════════════════════════════════════════════════════════════════════════════════════════════

#: a témaszín-index sorrendje az Excelben (a `clrScheme` dk1, lt1, dk2, lt2 sorrendjéből az első két pár felcserélve)
_TEMA_SOR = ("lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink",
             "folHlink")
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def tema_szinek(wb) -> list:
    """A munkafüzet témájának színei az Excel indexsorrendjében (RRGGBB vagy None). Hibánál üres lista."""
    xml = getattr(wb, "loaded_theme", None)
    if not xml:
        return []
    try:
        gyoker = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return []
    sema = gyoker.find(f".//{_A}clrScheme")
    if sema is None:
        return []
    szinek = {}
    for el in sema:
        nev = el.tag.split("}")[-1]
        for gy in el:
            ertek = gy.get("val") if gy.tag.endswith("srgbClr") else gy.get("lastClr")
            if ertek:
                szinek[nev] = ertek.upper()[-6:]
    return [szinek.get(n) for n in _TEMA_SOR]


def _arnyal(hex6: str, tint: float) -> str:
    """Az Excel árnyalata (tint) a világosságon: negatív → sötétebb, pozitív → világosabb."""
    if not tint:
        return hex6
    r, g, b = (int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = l * (1 + tint) if tint < 0 else l * (1 - tint) + tint
    r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, l)), s)
    return "".join(f"{round(x * 255):02X}" for x in (r, g, b))


def szin(color, tema: list | None = None) -> str | None:
    """Egy openpyxl-szín → RRGGBB (vagy None, ha nincs, automatikus, vagy nem oldható fel)."""
    if color is None:
        return None
    tipus = getattr(color, "type", None)
    tint = float(getattr(color, "tint", 0) or 0)
    alap = None
    if tipus == "rgb":
        rgb = str(getattr(color, "rgb", "") or "")
        if re.fullmatch(r"[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}", rgb) and rgb.upper() != "00000000":
            alap = rgb.upper()[-6:]
    elif tipus == "theme":
        i = getattr(color, "theme", None)
        if isinstance(i, int) and tema and 0 <= i < len(tema):
            alap = tema[i]
    elif tipus == "indexed":
        from openpyxl.styles.colors import COLOR_INDEX
        i = getattr(color, "indexed", None)
        if isinstance(i, int) and 0 <= i < len(COLOR_INDEX) and i < 64:
            alap = str(COLOR_INDEX[i]).upper()[-6:]
    return _arnyal(alap, tint) if alap else None


def kitoltes_szin(cella, tema: list | None = None) -> str | None:
    """A cella kitöltőszíne (RRGGBB), vagy None, ha nincs kitöltése."""
    f = getattr(cella, "fill", None)
    if f is None or getattr(f, "fill_type", None) in (None, "none"):
        return None
    return szin(getattr(f, "fgColor", None), tema)


def sarga(hex6: str | None) -> bool:
    """Sárga-e (a színkör 40–70°-a, legalább 15% telítettség, 75% világosság) — FFFF00, FFF2CC, FFEB9C, FFC000 igen;
    narancs, zöld, fehér nem."""
    if not hex6 or not re.fullmatch(r"[0-9A-F]{6}", hex6):
        return False
    r, g, b = (int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return 40 / 360 <= h <= 70 / 360 and s >= 0.15 and v >= 0.75


# ══ 2. OLVASÁS ═════════════════════════════════════════════════════════════════════════════════════════════════

def _ertek(v):
    """A cella értéke JSON-ba írható alakban (dátum ISO-szövegként)."""
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


class _Merleg:
    """A munkafüzet számlálói a megnyitás előtt."""

    def __init__(self):
        self.elem = self.cella = self.terulet = self.egyeb = self.szovegtar = self.stilus = self.kep = 0
        self.lapok: list[str] = []           # a munkafüzet lapjainak hivatkozás-azonosítói
        self.celok: list[str] = []           # a lapok, rajzok, táblák, megjegyzések elérési útjai
        self.max_nem_xml = 0


_STILUS_ELEM = frozenset({"xf", "font", "fill", "border", "dxf", "numFmt", "cellStyle", "definedName", "Relationship",
                          "Override", "Default"})
_SZOVEG_ELEM = frozenset({"v", "f", "is", "t", "r", "si"})
#: ezekre a részekre egy valódi fájlban egyetlen hivatkozás van; többszörözve ugyanaz a kis rész sokszor nyílna meg
_EGYSZERI = ("/worksheet", "/drawing", "/comments", "/table", "/pivotTable", "/chart")


def _terulet(ref: str | None) -> int:
    from openpyxl.utils.cell import range_boundaries
    try:
        a, b, c, d = range_boundaries(str(ref or ""))
    except (ValueError, TypeError):
        return 0                            # rossz hivatkozás: a megnyitás mondja ki
    return max(0, (c or MAX_OSZLOP) - (a or 1) + 1) * max(0, (d or 1_048_576) - (b or 1) + 1)


class _Resz:
    """Egy csomagrész számlálója (`zip_vedelem.atnez` fogadója): folyamos XML-olvasás, fa építése nélkül. Ami nem XML
    (kép), azt az első bájtoknál elengedi."""

    def __init__(self, nev: str, m: _Merleg):
        self.nev, self.m, self.bajt, self.utolso, self.sorban, self.tabla = nev, m, 0, 0, 0, 0
        self.p = expat.ParserCreate()
        self.p.StartElementHandler = self._elem
        self.p.StartDoctypeDeclHandler = self._dtd

    def _dtd(self, *_a):
        raise CsomagHiba("DTD van a munkafüzetben (az Excel ilyet nem ír)")

    def _elem(self, nev: str, attr: dict):
        m, e = self.m, nev.rpartition(":")[2]
        self.utolso = self.p.CurrentByteIndex
        m.elem += 1
        if m.elem > MAX_ELEM:
            raise CsomagHiba(f"a munkafüzetben több mint {MAX_ELEM} XML-elem van")
        if e == "c":
            m.cella += 1
            self.sorban += 1
            if self.sorban > MAX_OSZLOP:
                raise CsomagHiba(f"egy sorban több mint {MAX_OSZLOP} cella van")
            return
        if e in _SZOVEG_ELEM:
            m.szovegtar += e == "si"
            if m.szovegtar > MAX_SZOVEGTAR:
                raise CsomagHiba(f"a közös szövegtár {MAX_SZOVEGTAR} elemnél nagyobb")
            return
        m.egyeb += 1
        if e in _STILUS_ELEM:
            m.stilus += 1
            if m.stilus > MAX_STILUS:
                raise CsomagHiba(f"a munkafüzetben több mint {MAX_STILUS} stílus és név van")
        if e == "row":
            self.sorban = 0
        elif e in ("mergeCell", "hyperlink", "comment"):        # az openpyxl a tartomány minden celláját létrehozza
            m.terulet += _terulet(attr.get("ref"))
        elif e == "table":
            self.tabla = _terulet(attr.get("ref"))
        elif e == "tableColumn":
            self.tabla = 0                                      # csak az oszlop nélküli táblát teríti ki a mentés
        elif e == "blip":
            m.kep += 1
        elif e == "sheet":
            m.lapok.append(next((v for k, v in attr.items() if k.endswith(":id")), ""))
        elif e == "Relationship" and str(attr.get("Type", "")).endswith(_EGYSZERI) \
                and attr.get("TargetMode") != "External":
            mappa, cel = posixpath.dirname(posixpath.dirname(self.nev)), str(attr.get("Target") or "")
            m.celok.append(posixpath.normpath(cel[1:] if cel.startswith("/") else posixpath.join(mappa, cel)))

    def tesz(self, d: bytes):
        self.bajt += len(d)
        if self.p is None:
            return
        try:
            self.p.Parse(d, False)
        except expat.ExpatError:            # nem XML (vagy ott elromlik: a megnyitás is addig jut)
            self.p = None
            return
        if self.bajt - self.utolso > MAX_EGY_SZOVEG:
            raise CsomagHiba(f"egyetlen szöveg nagyobb, mint {zip_vedelem.mb(MAX_EGY_SZOVEG)}")

    def vege(self):
        self.m.terulet += self.tabla
        if self.p is None:
            self.m.max_nem_xml = max(self.m.max_nem_xml, self.bajt)


def atvizsgal(adat: bytes) -> None:
    """A munkafüzet a MEGNYITÁSA előtt: a ténylegesen kibontott méret, a cellák, az egyesített terület, az ismételt
    lapok. `CsomagHiba`: semmivel nem nyitható biztonságosan; `TulNagy`: csak a folyamos szövegolvasóval."""
    m = _Merleg()
    bajt = zip_vedelem.atnez(adat, lambda nev: _Resz(nev, m))
    okok = []
    if len(adat) > MAX_BAJT:
        okok.append(f"a fájl {zip_vedelem.mb(len(adat))} (legfeljebb {zip_vedelem.mb(MAX_BAJT)})")
    if bajt > MAX_NYIT_BAJT or m.kep * m.max_nem_xml > MAX_NYIT_BAJT:
        okok.append(f"kibontva több mint {zip_vedelem.mb(MAX_NYIT_BAJT)}")
    if m.cella > MAX_NYIT_CELLA:
        okok.append(f"{m.cella} cella (legfeljebb {MAX_NYIT_CELLA})")
    if m.terulet > MAX_TERULET:
        okok.append(f"az egyesített tartományok {m.terulet} cellát fednek (legfeljebb {MAX_TERULET})")
    if m.egyeb > MAX_EGYEB_ELEM:
        okok.append(f"{m.egyeb} sor, szabály és más elem (legfeljebb {MAX_EGYEB_ELEM})")
    if len(m.lapok) > MAX_LAP:
        okok.append(f"{len(m.lapok)} munkalap (legfeljebb {MAX_LAP})")
    if len(set(m.lapok)) < len(m.lapok) or len(set(m.celok)) < len(m.celok):
        okok.append("ugyanarra a lapra vagy rajzra több hivatkozás mutat")
    if okok:
        raise TulNagy("a munkafüzet túl nagy: " + "; ".join(okok))


def _megnyit(adat: bytes):
    import openpyxl
    atvizsgal(adat)
    return openpyxl.load_workbook(io.BytesIO(adat))


def _letezo(ws) -> list:
    """A lap TÉNYLEGESEN létező cellái, sorfolytonosan. Az `iter_rows` a teljes téglalapot bejárná, és minden üres cellát
    létre is hozna (egyetlen érték az XFD1000-ben: 16 millió cella)."""
    return [ws._cells[k] for k in sorted(ws._cells)]


def _egyesitett(ws) -> dict:
    """Az egyesített tartományok: (sor, oszlop) → (bal felső sor, oszlop, a tartomány szövege). A terület a megnyitás
    előtt korlátos (`MAX_TERULET`)."""
    ki = {}
    for t in ws.merged_cells.ranges:
        for r in range(t.min_row, t.max_row + 1):
            for c in range(t.min_col, t.max_col + 1):
                ki[(r, c)] = (t.min_row, t.min_col, t.coord)
    return ki


def _lap_cellai(ws, tema: list, keret: list) -> tuple[dict, dict]:
    """A lap nem üres vagy kitöltött cellái: (sor, oszlop) → {ertek, szin, keplet}; és az egyesítések. `keret` = [a még
    végignézhető cellák száma] (munkafüzetenként közös)."""
    egy = _egyesitett(ws)
    cellak = {}
    for c in _letezo(ws):
        if keret[0] <= 0:
            return cellak, egy
        keret[0] -= 1
        if (c.row, c.column) in egy and egy[(c.row, c.column)][:2] != (c.row, c.column):
            continue                        # egyesített tartomány nem bal felső cellája: a bal felső képviseli
        szin_ = kitoltes_szin(c, tema)
        if c.value is None and szin_ is None:
            continue
        cellak[(c.row, c.column)] = {"ertek": _ertek(c.value), "szin": szin_, "keplet": c.data_type == "f"}
    return cellak, egy


def _szoveg(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _fejlecsor(cellak: dict, sargak: list) -> int | None:
    """A fejlécsor: az első sárga cella feletti sorok közül az, ahol a legtöbb nem sárga szöveg áll (döntetlennél a
    lejjebb lévő — a táblázat fejléce közvetlenül az adatok fölött van)."""
    if not sargak:
        return None
    elso = min(r for r, _ in sargak)
    db: dict[int, int] = {}
    for (r, _), d in cellak.items():
        if r < elso and _szoveg(d["ertek"]) and not sarga(d["szin"]):
            db[r] = db.get(r, 0) + 1
    if not db:
        return None
    return max(db, key=lambda r: (db[r], r))


def _sorcimkek(cellak: dict) -> dict:
    """Soronként a bal szélső, nem sárga szöveg: sor → (oszlop, szöveg)."""
    ki: dict[int, tuple[int, str]] = {}
    for (r, c), d in cellak.items():
        if _szoveg(d["ertek"]) and not sarga(d["szin"]) and (r not in ki or c < ki[r][0]):
            ki[r] = (c, d["ertek"].strip())
    return ki


def _cimkek(cellak: dict, egy: dict, r: int, c: int, fejlecsor: int | None, sorcimkek: dict) -> tuple[str, str]:
    """(oszlopfejléc, sorcímke) egy cellához: a fejlécsor szövege az oszlopban (egyesített fejlécnél a bal felső), és a
    sor bal szélső, nem sárga szövege a cellától balra."""
    fej = ""
    if fejlecsor:
        hely = egy.get((fejlecsor, c), (fejlecsor, c))[:2]
        d = cellak.get(hely)
        if d and _szoveg(d["ertek"]):
            fej = d["ertek"].strip()
    oszlop, cimke = sorcimkek.get(r, (c, ""))
    return fej[:ERTEK_MAX_KAR], (cimke if oszlop < c else "")[:ERTEK_MAX_KAR]


def cellak(adat: bytes, wb=None) -> dict:
    """A munkafüzet cellái lapként: {lapok: [{nev, tartomany, cellak: [{cella, ertek, szin, sarga, …}]}], sarga_cellak,
    csonka}. Dob, ha a fájl nem nyitható meg (a hívó mondja ki). `wb`: a már megnyitott munkafüzet."""
    from openpyxl.utils import get_column_letter
    wb = wb or _megnyit(adat)
    tema = tema_szinek(wb)
    keret = [MAX_CELLA]
    lapok, sargak_ossz = [], []
    for ws in wb.worksheets:
        cl, egy = _lap_cellai(ws, tema, keret)
        sargak = sorted(k for k, d in cl.items() if sarga(d["szin"]))
        fs, sc = _fejlecsor(cl, sargak), _sorcimkek(cl)
        sorok = []
        for (r, c) in sorted(cl):
            d = cl[(r, c)]
            e = {"cella": f"{get_column_letter(c)}{r}", "ertek": d["ertek"], "szin": d["szin"],
                 "sarga": sarga(d["szin"])}
            if (r, c) in egy:
                e["egyesitett"] = egy[(r, c)][2]
            if d["keplet"]:
                e["keplet"] = True
            sorok.append(e)
            if e["sarga"]:
                fej, cimke = _cimkek(cl, egy, r, c, fs, sc)
                s = {"lap": ws.title, "cella": e["cella"], "ertek": d["ertek"], "szin": d["szin"],
                     "oszlop_fejlec": fej, "sor_cimke": cimke}
                if "egyesitett" in e:
                    s["egyesitett"] = e["egyesitett"]
                sargak_ossz.append(s)
        lapok.append({"nev": ws.title, "tartomany": ws.dimensions, "cellak": sorok})
    return {"lapok": lapok, "sarga_cellak": sargak_ossz, "csonka": keret[0] <= 0}


def _rovid(v) -> str:
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    s = s.replace("\n", " ⏎ ")
    return s if len(s) <= ERTEK_MAX_KAR else s[:ERTEK_MAX_KAR] + "…"


def terkep_szoveg(d: dict) -> tuple[str, bool]:
    """A cellatérkép szövege: lapként, soronként `B12=„érték” [sárga]`; → (szöveg, vágott-e)."""
    reszek = []
    for lap in d["lapok"]:
        db = sum(1 for c in lap["cellak"] if c["sarga"])
        reszek.append(f"## Lap: {lap['nev']} ({lap['tartomany']}) — sárga cella: {db}")
        sor, akt = None, []
        for c in lap["cellak"]:
            r = int(re.sub(r"^[A-Z]+", "", c["cella"]))
            if r != sor and akt:
                reszek.append(f"{sor}: " + " · ".join(akt))
                akt = []
            sor = r
            nev = c["cella"] + (f"({c['egyesitett']})" if c.get("egyesitett") else "")
            ertek = "—" if c["ertek"] is None else f"„{_rovid(c['ertek'])}”"
            jel = " [sárga]" if c["sarga"] else (f" [#{c['szin']}]" if c["szin"] else "")
            akt.append(f"{nev}={ertek}{jel}" + (" [képlet]" if c.get("keplet") else ""))
        if akt:
            reszek.append(f"{sor}: " + " · ".join(akt))
    szoveg = "\n".join(reszek)
    if len(szoveg) > TERKEP_MAX_KAR:
        return szoveg[:TERKEP_MAX_KAR] + "\n… (a cellatérkép itt levágva)", True
    return szoveg, bool(d.get("csonka"))


def olvaso_mezok(adat: bytes) -> dict:
    """A `read_gmail_attachment` xlsx-mezői: a sárga cellák és a cellatérkép. Sosem dob (a hiba kimondva).
    Kikapcsolva (`XLSX_KITOLTES=0`) üres: a régi, csak szöveges olvasó marad."""
    return _olvas(adat)[0]


def csatolmany(adat: bytes, szoveg_fv) -> tuple[dict, str]:
    """A `read_gmail_attachment` xlsx-ága egy lépésben (külön szálon fut): → (mezők, szöveg). A régi szöveges olvasó
    (`szoveg_fv`) csak akkor nyitja meg a fájlt, ha az átnézés biztonságosnak találta. Sosem dob."""
    mezok, akadaly = _olvas(adat)
    if akadaly:
        return mezok, f"(a táblázat szövegét nem olvastam ki: {akadaly})"
    try:
        return mezok, szoveg_fv()
    except Exception as e:  # noqa: BLE001
        return mezok, f"(a táblázat szövegét nem tudtam kiolvasni: {type(e).__name__})"


def _olvas(adat: bytes) -> tuple[dict, str]:
    """(mezők, miért nem nyithatja meg más olvasó sem — üres, ha megnyithatja)."""
    def _hibas(e) -> dict:
        logger.warning("xlsx-cellatérkép: %s: %s", type(e).__name__, str(e)[:200])
        ok = str(e) if isinstance(e, CsomagHiba) else f"{type(e).__name__}: {e}"
        return {"cellaterkep_hiba": f"a cellákat nem tudtam kiolvasni ({ok[:300]})"} if bekapcsolva() else {}
    try:
        if not bekapcsolva():
            atvizsgal(adat)
            return {}, ""
        d = cellak(adat)
        terkep, vagott = terkep_szoveg(d)
    except TulNagy as e:
        return _hibas(e), ""
    except CsomagHiba as e:
        return _hibas(e), str(e)
    except Exception as e:  # noqa: BLE001 — az olvasó többi része (a szöveg) maradjon meg
        return _hibas(e), ""
    s = d["sarga_cellak"]
    ki = {"sarga_db": len(s), "sarga_cellak": s[:SARGA_MAX]}
    if len(s) > SARGA_MAX:
        ki["sarga_cellak_vagva"] = f"az első {SARGA_MAX} sárga cella; a többi a cellatérképen"
    ki["kitoltes"] = ("A kitöltés: gmail_tervezet, xlsx = {message_id, attachment_index, cellak: {\"B12\": …}} — a "
                      "formázás marad, a fájl a piszkozathoz kerül.")
    ki["cellaterkep"] = terkep
    if vagott:
        ki["cellaterkep_vagva"] = True
    return ki, ""


# ══ 3. ÍRÁS ════════════════════════════════════════════════════════════════════════════════════════════════════

_CELLA = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")
#: a számot jelentő szöveg; a vezető nullás (telefonszám, irányítószám-szerű azonosító) szöveg marad
_EGESZ = re.compile(r"^-?(0|[1-9]\d{0,14})$")
_TORT = re.compile(r"^-?(0|[1-9]\d{0,14})[.,]\d{1,15}$")


def _cel_lista(cellak_) -> list[tuple[str | None, str, object]]:
    """A kért beírások: [(lap vagy None, cella, érték)]. Elfogad {"B12": …, "Lap!C3": …} szótárt és
    [{cella, ertek, lap?}] listát (JSON-szövegként is)."""
    if isinstance(cellak_, str):
        try:
            cellak_ = json.loads(cellak_)
        except ValueError:
            return []
    elemek = []
    if isinstance(cellak_, dict):
        elemek = [(None, str(k), v) for k, v in cellak_.items()]
    elif isinstance(cellak_, list):
        elemek = [(x.get("lap"), str(x.get("cella") or ""), x.get("ertek")) for x in cellak_ if isinstance(x, dict)]
    ki = []
    for lap, kulcs, v in elemek:
        kulcs = kulcs.strip()
        if "!" in kulcs:
            lap, kulcs = kulcs.rsplit("!", 1)
            lap = lap.strip().strip("'")
        ki.append((str(lap).strip() if lap else None, kulcs.strip(), v))
    return ki


def _alak(v, cella) -> object:
    """A beírandó érték: a számot jelentő szöveg szám (hacsak a cella nem szöveg-formátumú), a többi változatlan."""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, str) and getattr(cella, "number_format", "") != "@":
        s = v.strip()
        if _EGESZ.match(s):
            return int(s)
        if _TORT.match(s):
            return float(s.replace(",", "."))
    return v


def _reszek(adat: bytes) -> set[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(adat)) as z:
            nevek = z.namelist()
    except zipfile.BadZipFile:
        return set()
    return {p for p in ORZENDO_RESZEK for n in nevek if n.startswith(p)}


MAKROS = ("makrós munkafüzet (.xlsm): kitölteni nem tudom, mert a makró elveszne belőle. Olvasni lehet; kérj a "
          "küldőtől .xlsx-et, vagy a cellákat kézzel kell beírni")


def _lapnev(wb, nev: str) -> str | None:
    """A lap valódi neve: szó szerint, vagy a megtisztított alakja szerint (az eredmény azt mutatja)."""
    if nev in wb.sheetnames:
        return nev
    jo = [n for n in wb.sheetnames if tiszta(n) == nev]
    return jo[0] if len(jo) == 1 else None


def _alap_lap(wb, tema: list):
    """A lap, ahova a lap nélküli cellacím mutat: ha egyetlen lapon van sárga cella, az; különben az aktív lap."""
    sargas = [ws for ws in wb.worksheets
              if any(sarga(kitoltes_szin(c, tema)) for c in ws._cells.values())]
    return sargas[0] if len(sargas) == 1 else wb.active


def kitolt(adat: bytes, cellak_, *, lap: str | None = None) -> tuple[bytes | None, dict]:
    """A megadott cellák beírása, a formázás érintetlenül → (az új fájl bájtjai, jelentés). Ha egy cella sem íródott
    be, az új fájl None, és a jelentésben `error`. A jelentés a visszaolvasás ítéletével (`ellenorizve`)."""
    from openpyxl.cell.cell import MergedCell
    from openpyxl.utils import column_index_from_string, get_column_letter
    keres = _cel_lista(cellak_)
    if not keres:
        return None, {"error": "nincs mit beírni: `cellak` = {\"B12\": \"szöveg\", \"C12\": 3}"}
    if len(keres) > IRAS_MAX:
        return None, {"error": f"egyszerre legfeljebb {IRAS_MAX} cella írható (kért: {len(keres)})"}
    try:
        wb = _megnyit(adat)
    except Exception as e:  # noqa: BLE001
        return None, {"error": f"a munkafüzet nem nyitható meg ({type(e).__name__}: {str(e)[:200]})"}
    if "xl/vbaProject.bin" in _reszek(adat):
        return None, {"error": MAKROS}
    tema = tema_szinek(wb)
    if lap and not _lapnev(wb, lap):
        return None, {"error": f"nincs ilyen lap: {lap!r} (lapok: {', '.join(tiszta(n) for n in wb.sheetnames[:20])})"}
    alap = wb[_lapnev(wb, lap)] if lap else _alap_lap(wb, tema)
    beirva, kihagyva, elotte, irt = [], [], {}, []
    for lapnev, cim, v in keres:
        if lapnev and not _lapnev(wb, lapnev):
            kihagyva.append({"cella": f"{lapnev}!{cim}", "ok": "nincs ilyen lap"})
            continue
        ws = wb[_lapnev(wb, lapnev)] if lapnev else alap
        lapcim = tiszta(ws.title)
        m = _CELLA.match(cim)
        if not m:
            kihagyva.append({"cella": cim, "ok": "nem cellacím (pl. B12)"})
            continue
        r, c = int(m.group(2)), column_index_from_string(m.group(1).upper())
        cel = ws.cell(row=r, column=c)
        egy = None
        if isinstance(cel, MergedCell):
            for t in ws.merged_cells.ranges:
                if t.min_row <= r <= t.max_row and t.min_col <= c <= t.max_col:
                    egy, cel = t.coord, ws.cell(row=t.min_row, column=t.min_col)
                    break
        hely = f"{get_column_letter(cel.column)}{cel.row}"
        if cel.data_type == "f":
            kihagyva.append({"lap": lapcim, "cella": hely, "ok": "képlet van benne — nem írom felül"})
            continue
        elotte[(ws.title, hely)] = (kitoltes_szin(cel, tema), cel.number_format)
        uj = _alak(v, cel)
        try:
            cel.value = uj
        except (ValueError, TypeError) as e:     # pl. vezérlőkarakter: az openpyxl nem írja be
            kihagyva.append({"lap": lapcim, "cella": hely, "ok": f"nem írható be ({type(e).__name__})"})
            continue
        if isinstance(uj, str) and uj.startswith("="):
            cel.data_type = "s"             # szöveg, nem képlet (a levél címzettjének gépén sem fut le)
        sor = {"lap": lapcim, "cella": hely, "ertek": _ertek(uj)}
        if egy:
            sor["egyesitett"] = egy
        beirva.append(sor)
        irt.append((ws.title, hely, sor["ertek"]))
    if not beirva:
        return None, {"error": "egy cellát sem írtam be", "kihagyva": kihagyva}
    ki = io.BytesIO()
    wb.save(ki)
    uj_adat = ki.getvalue()
    jel = {"lap": tiszta(alap.title), "beirva": beirva, "kihagyva": kihagyva}
    jel.update(_visszaolvas(adat, uj_adat, irt, elotte))
    return uj_adat, jel


def _visszaolvas(regi: bytes, uj: bytes, irt: list, elotte: dict) -> dict:
    """Az új fájl újra megnyitva: minden beírt cella értéke és kitöltőszíne egyezik-e, mely sárga cella maradt üres, és
    nem veszett-e el rész az eredetiből."""
    elteres, sarga_ures = [], []
    try:
        wb = _megnyit(uj)
        tema = tema_szinek(wb)
        for lap, cella, ertek in irt:
            c = wb[lap][cella]
            szin_, formatum = elotte.get((lap, cella), (None, None))
            if _ertek(c.value) != ertek:
                elteres.append(f"{tiszta(lap)}!{cella}: az érték nem egyezik")
            if kitoltes_szin(c, tema) != szin_ or c.number_format != formatum:
                elteres.append(f"{tiszta(lap)}!{cella}: a formázás megváltozott")
        d = cellak(uj, wb)
        sarga_ures = [f"{tiszta(s['lap'])}!{s['cella']}" for s in d["sarga_cellak"]
                      if s["ertek"] is None or (isinstance(s["ertek"], str) and not s["ertek"].strip())]
    except Exception as e:  # noqa: BLE001
        elteres.append(f"a kitöltött fájl nem nyitható meg újra ({type(e).__name__}: {str(e)[:200]})")
    elveszett = sorted(ORZENDO_NEV[p] for p in _reszek(regi) - _reszek(uj))
    ki = {"ellenorizve": not elteres, "sarga_ures": sarga_ures[:SARGA_MAX]}
    if elteres:
        ki["elteres"] = elteres[:50]
    if elveszett:
        ki["elveszett"] = elveszett
        ki["figyelem"] = (f"A kitöltött fájlból kimaradt: {', '.join(elveszett)} (az openpyxl nem őrzi meg). Küldés előtt "
                          f"nézd meg, vagy a cellákat az eredetibe kézzel kell átvinni.")
    return ki


# ══ 4. A PISZKOZAT ════════════════════════════════════════════════════════════════════════════════════════════

def _b64(adat: str) -> bytes:
    return base64.urlsafe_b64decode(adat + "=" * (-len(adat) % 4))


def szal(svc, message_id: str) -> str | None:
    """A levél szála (csak olvas)."""
    m = svc.users().messages().get(userId="me", id=message_id, format="minimal").execute()
    return m.get("threadId")


def szal_piszkozatai(svc, thread_id: str | None) -> list[dict]:
    """A szál piszkozatai, a legfrissebb elöl: [{draft_id, message_id, ido}] (csak olvas)."""
    if not thread_id:
        return []
    talalat, lap = [], None
    for _ in range(5):                      # legfeljebb 500 piszkozat
        kw = {"userId": "me", "maxResults": 100}
        if lap:
            kw["pageToken"] = lap
        v = svc.users().drafts().list(**kw).execute()
        talalat += [d for d in v.get("drafts") or [] if (d.get("message") or {}).get("threadId") == thread_id]
        lap = v.get("nextPageToken")
        if not lap:
            break
    ki = []
    for d in talalat[:SZAL_PISZKOZAT_MAX]:
        mid = (d.get("message") or {}).get("id") or ""
        ido = 0
        if mid:
            m = svc.users().messages().get(userId="me", id=mid, format="minimal").execute()
            ido = int(m.get("internalDate") or 0)
        ki.append({"draft_id": d.get("id"), "message_id": mid, "ido": ido})
    return sorted(ki, key=lambda x: x["ido"], reverse=True)


def _csatolmanyok_ki(uz: EmailMessage, fajlnev: str) -> None:
    """A legfelső szintű, azonos nevű mellékletek ki (az új változat lép a helyükre)."""
    if uz.get_content_type() != "multipart/mixed":
        return
    reszek = [r for r in uz.get_payload()
              if not (r.get_content_disposition() == "attachment" and (r.get_filename() or "") == fajlnev)]
    uz.set_payload(reszek)


def uj_uzenet(regi: EmailMessage, *, fajlnev: str, adat: bytes, mime: str = XLSX_MIME) -> EmailMessage:
    """A piszkozat új alakja: a régi üzenet változatlanul (szöveg, HTML, beágyazott képek, minden más melléklet), és
    mellé az új fájl; csak a korábbi, azonos nevű melléklet cserélődik."""
    fo, al = (mime.split("/", 1) + ["octet-stream"])[:2] if "/" in mime else ("application", "octet-stream")
    _csatolmanyok_ki(regi, fajlnev)
    regi.add_attachment(adat, maintype=fo, subtype=al, filename=fajlnev)
    return regi


def ellenoriz(svc, draft_id: str, fajlnev: str, adat: bytes) -> dict:
    """VISSZAOLVASÁS: a piszkozat a Gmailből újra, a melléklete letöltve — a bájtok egyeznek-e (SHA-256)."""
    import csatolmany_kep
    d = svc.users().drafts().get(userId="me", id=draft_id, format="full").execute()
    m = d.get("message") or {}
    mid = m.get("id") or ""
    lista = csatolmany_kep.csatolmanyok(m.get("payload") or {})
    idx = [i for i, a in enumerate(lista) if a["filename"] == fajlnev]
    ki = {"message_id": mid, "csatolmanyok": [tiszta(a["filename"]) for a in lista]}
    if len(idx) != 1:
        return {**ki, "ellenorizve": False,
                "ok": f"a piszkozatban {len(idx)} „{fajlnev}” melléklet van (1 kellene)"}
    vissza, _, _ = csatolmany_kep.gmail_csatolmany(svc, mid, idx[0])
    egyezik = hashlib.sha256(vissza).hexdigest() == hashlib.sha256(adat).hexdigest()
    return {**ki, "ellenorizve": egyezik,
            **({} if egyezik else {"ok": "a visszaolvasott melléklet bájtjai nem egyeznek a kitöltött fájléval"})}


#: a piszkozat tényleges állapota a csatolás után (a hiba is ezt mondja ki, nem csak azt, hogy „nem sikerült”)
CSATOLVA, NEM_IGAZOLT = "csatolva", "frissült, nem igazolt"
MELLEKLET_NELKUL, ISMERETLEN = "melléklet nélkül", "ismeretlen (a visszaolvasás sem sikerült)"
REGI_MELLEKLET = "nem frissült, a korábbi azonos nevű melléklet van benne"


def _piszkozat_link(mid: str) -> str:
    return "https://mail.google.com/mail/u/0/#drafts" + (f"?compose={mid}" if mid else "")


def csatol(svc, draft_id: str, *, fajlnev: str, adat: bytes, mime: str = XLSX_MIME) -> dict:
    """A fájl a meglévő piszkozathoz (drafts.get raw → drafts.update), utána visszaolvasva (`allapot`). A piszkozat
    szövegéhez nem nyúl. Ha a frissítés hibázott, a visszaolvasás akkor is megmondja, mi lett. Küldés nincs."""
    d = svc.users().drafts().get(userId="me", id=draft_id, format="raw").execute()
    m = d.get("message") or {}
    regi = email.message_from_bytes(_b64(m.get("raw") or ""), policy=email.policy.default)
    uz = uj_uzenet(regi, fajlnev=fajlnev, adat=adat, mime=mime)
    uzenet = {"raw": base64.urlsafe_b64encode(uz.as_bytes()).decode()}
    if m.get("threadId"):
        uzenet["threadId"] = m["threadId"]
    u, hiba = {}, ""
    try:
        u = svc.users().drafts().update(userId="me", id=draft_id, body={"id": draft_id, "message": uzenet}).execute()
    except Exception as ex:  # noqa: BLE001 — időtúllépésnél a frissítés átmehetett: a visszaolvasás dönt
        hiba = f"a csatolás hibázott ({type(ex).__name__}: {str(ex)[:200]})"
    draft_id = u.get("id") or draft_id
    try:
        e = ellenoriz(svc, draft_id, fajlnev, adat)
        allapot = (CSATOLVA if e["ellenorizve"] else NEM_IGAZOLT if not hiba
                   else REGI_MELLEKLET if fajlnev in e["csatolmanyok"] else MELLEKLET_NELKUL)
    except Exception as ex:  # noqa: BLE001
        e = {"ellenorizve": False, "ok": f"a visszaolvasás hibázott ({type(ex).__name__}: {str(ex)[:200]})"}
        allapot = ISMERETLEN if hiba else NEM_IGAZOLT
    mid = e.get("message_id") or (u.get("message") or {}).get("id") or ""
    ki = {"draft_id": draft_id, "thread_id": m.get("threadId"), "to": str(uz.get("To") or ""),
          "subject": str(uz.get("Subject") or ""), "csatolmany": fajlnev, **e, "allapot": allapot,
          "link": _piszkozat_link(mid)}
    if hiba and not e["ellenorizve"]:
        ki["error"] = f"{hiba} — a piszkozat ({draft_id}) állapota: {allapot}"
    return ki


# ══ 5. AZ ESZKÖZ (`gmail_tervezet`) ══════════════════════════════════════════════════════════════════════════════

TERVEZET_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": ("Gmail-TERVEZET a Kommandant Piszkozatok mappájába — NEM küldi el, a Kommandant nézi át és küldi. "
                    "Válasznál add meg a `message_id`-t (a címzett, a tárgy és a szál onnan jön); új levélnél a `to` és "
                    "a `subject` kell. Sima szöveg, a Kommandant hangján. XLSX KITÖLTÉSE (`xlsx`): a levél "
                    "xlsx-mellékletébe írja a cellákat (a sárgák: read_gmail_attachment `sarga_cellak`), a formázás "
                    "marad; a kitöltött fájlt a szál meglévő piszkozatához csatolja (vagy a `draft_id`-éhez; ha nincs, "
                    "a `body`-val új válasz-piszkozat készül). A meglévő piszkozat szövege nem változik. "
                    "„Csatoltam” csak `ellenorizve: true` mellett; a `sarga_ures` a kitöltetlen sárga cellák. "
                    "WORD, PDF, PPTX KITÖLTÉSE (`kitoltes`): először `mezok` nélkül (a mezőlistát adja), aztán `mezok`-kel; "
                    "a piszkozat ugyanígy. Amit nem tudsz, hagyd ki, és mondd ki (`uresen`)."),
    "parameters": {"type": "object", "properties": {
        "message_id": {"type": "string", "description": "Válasz esetén: a levél azonosítója, amire válaszol"},
        "to": {"type": "string", "description": "Új levélnél a címzett e-mail-címe"},
        "subject": {"type": "string", "description": "Új levélnél a tárgy"},
        "body": {"type": "string", "description": "A levél szövege (sima szöveg, aláírással)"},
        "draft_id": {"type": "string", "description": "xlsx-nél: a piszkozat, amihez csatol (üresen: a szál piszkozata)"},
        "xlsx": {"type": "object", "description": "Az xlsx-melléklet kitöltése", "properties": {
            "message_id": {"type": "string", "description": "a levél, amelyikben az xlsx jött (üresen: a fenti)"},
            "attachment_index": {"type": "integer", "description": "a melléklet sorszáma (0 = az első)"},
            "cellak": {"type": "object", "description": "{\"B12\": \"szöveg\", \"C12\": 3}; más lapon: \"Lap!B12\""},
            "lap": {"type": "string", "description": "a lap neve (üresen: a sárga cellás lap)"},
            "fajlnev": {"type": "string", "description": "a csatolt fájl neve (üresen: az eredeti)"},
        }, "required": ["cellak"]},
        "kitoltes": {"type": "object", "description": "Word/PDF/pptx-melléklet kitöltése", "properties": {
            "message_id": {"type": "string", "description": "a melléklet levele (üresen: a fenti)"},
            "attachment_index": {"type": "integer"},
            "mezok": {"type": "object", "description": "{mező neve vagy felirata: érték}; nélküle a mezőlista jön"},
            "forrasok": {"type": "object", "description": "személyes adathoz (adószám, születés, bankszámla): {mező: honnan tudod}"},
            "fajlnev": {"type": "string"},
        }},
    }}}}

UTMUTATO = (
    "XLSX KITÖLTÉSE (`read_gmail_attachment` → `gmail_tervezet` xlsx-szel): 1) olvasd el a mellékletet: a `sarga_cellak` "
    "a kitöltendők (cella, oszlopfejléc, sorcímke), a `cellaterkep` minden cellát címmel és színnel mutat. 2) A tartalmat "
    "te írod, utánanézve (levelek, tudásbázis, memória, a korábbi tervezetek); amit nem tudsz, azt ne találd ki: hagyd "
    "üresen, és mondd ki, mi hiányzik. 3) `gmail_tervezet` {message_id: a levél, xlsx: {cellak: {\"B12\": …}}, body: a "
    "kísérőlevél} — a szál meglévő piszkozatához csatolja (annak a szövegéhez nem nyúl: a `body` akkor csak javaslat, "
    "`javasolt_szoveg`), ha nincs, a `body`-val új piszkozat lesz. "
    "4) Csak `ellenorizve: true` mellett mondd, hogy csatoltad; a `sarga_ures` a kitöltetlen sárgák, az `elveszett` a "
    "fájlból kimaradt rész. Ez nem küld. Ha a Kommandant a küldést kéri: `send_email` {to, draft_id}, a kód kérdez, ha kell.\n"
    "WORD, PDF, POWERPOINT: `gmail_tervezet` {message_id, kitoltes: {attachment_index}} a mezőlistát adja; aztán ugyanez "
    "`mezok`: {mező: érték} és `body`. Személyes adatot (születési adat, adószám, TAJ, bankszámla) csak akkor írj be, ha "
    "levélben, tudásbázisban vagy a Kommandant szavában megvan: a `forrasok`-ban nevezd meg, honnan. Ami nincs meg, maradjon "
    "üresen. A válaszodban sorold fel: mit írtál be, mi maradt üresen és miért (`uresen`), mi veszett el (`elveszett`), "
    "melyik piszkozatban van.")
REJTETT_KATEGORIA = {"leiras": "levélmelléklet (xlsx, Word, PDF, pptx) kitöltése a válasz-piszkozathoz", "eszkozok": (ESZKOZ,),
                     "utmutato": UTMUTATO}

#: a táblázat szava és a kitöltés szava együtt (ékezet nélkül): „töltsd ki Márta táblázatát”, „miért nem töltöttük ki?”
#: (a válasz-idézetben: „kitöltött táblázatot”), „írd be a sárga cellákba”, „csatold a kitöltött xlsx-et”
_TABLA = re.compile(r"xlsx|\bexcel|tablazat|munkalap|munkafuzet|\bcell(a|ak|at|akat|aba|akba|aiba|ait|ara|akra)\b|"
                    r"sarga")
_KITOLT = re.compile(r"kitolt|\btolts(d|e|etek|uk)?\s+ki\b|\btolt(ott|ottuk|ottetek|ottek|jem|juk)\b|\bird\s+be\b|"
                     r"\birjuk\s+be\b|\bbeir|csatold|csatolj|sarga\s+cell")


#: 12-26: Word, PDF, pptx — csak a kérő alak („töltsd ki az űrlapot”); a múlt idő („kitöltöttem a nyomtatványt”) nem kérés
_DOK = re.compile(r"urlap|nyomtatvany|kerdoiv|dokumentum|adatlap|jelentkezesi lap|\bword|docx|\bpdf|pptx?\b|powerpoint|"
                  r"prezentacio|diasor|melleklet|csatolmany|sablon")
_DOK_KITOLT = re.compile(r"\btolts(d|e|etek|uk)?\s+ki\b|\bkitolten[di]|\bki\s+(kell|kene|tudnad|tudod)\s+tolteni|\bkitoltve\b|"
                         r"\bkitolt(i|od|hetned|sd|se)\b")


def szandek(szoveg: str) -> bool:
    """Táblázat vagy (12-26) dokumentum kitöltése a kérés — LLM nélkül (a rejtett `xlsx_kitoltes` előtöltéséhez)."""
    from feldwebel.eszkoz_ut import ekezet_nelkul
    s = ekezet_nelkul(szoveg)
    return bool(_TABLA.search(s) and _KITOLT.search(s) or _DOK.search(s) and _DOK_KITOLT.search(s))


def eszkoz_definiciok() -> list:
    """A Feldwebelnek: csak Claude-elsődlegességnél (a levél és a táblázat a Kommandanté)."""
    try:
        import futar_kliens
        return [TERVEZET_DEF] if futar_kliens.claude_elerheto() else []
    except Exception:  # noqa: BLE001
        return []


def tartalom(nev: str, eredmeny) -> bool:
    """A piszkozat elkészült-e (a Kommandant levele és táblázata) — ettől a kör védett (csak Claude-dal megy tovább)."""
    return nev == ESZKOZ and isinstance(eredmeny, str) and not eredmeny.lstrip().startswith('{"error"')


def _xlsx_arg(a: dict) -> dict | None:
    x = a.get("xlsx")
    if isinstance(x, str) and x.strip():
        try:
            x = json.loads(x)
        except ValueError:
            return {"_hiba": "az `xlsx` nem JSON-objektum"}
    return x if isinstance(x, dict) and x else None


async def tervezet(forras, args: dict | None, *, modell: str = "") -> dict:
    """A `gmail_tervezet` egyetlen írási útja (Nachtschicht, feladat-ügynök, Feldwebel). `forras`: a
    `nachtschicht.BridgeForras` (vagy leszármazottja): `tervezet`, `csatolmany`, `_svc`. Sosem dob."""
    a = args if isinstance(args, dict) else {}
    body = str(a.get("body") or "")
    mid = str(a.get("message_id") or "")
    x = _xlsx_arg(a)
    import dok_kitolto                      # 12-26: Word, PDF, pptx — a kitöltés a Studióban, a piszkozat útja ugyanez
    k = dok_kitolto.arg(a)
    if k is not None:
        return {"error": "egyszerre egy: `xlsx` vagy `kitoltes`"} if x is not None else \
            await dok_kitolto.tervezet(forras, a, k, body, mid, modell)
    if x is None:
        if a.get("draft_id"):
            return {"error": "a `draft_id` az xlsx-csatoláshoz kell (`xlsx` mező); új levélhez hagyd üresen"}
        if not body.strip():
            return {"error": "üres a levél szövege"}
        if not mid and not (a.get("to") and a.get("subject")):
            return {"error": "válaszhoz `message_id`, új levélhez `to` és `subject` kell"}
        return await forras.tervezet(message_id=mid, to=str(a.get("to") or ""), subject=str(a.get("subject") or ""),
                                     body=body)
    if "_hiba" in x:
        return {"error": x["_hiba"]}
    if not bekapcsolva():
        return {"error": "az xlsx-kitöltés ki van kapcsolva (XLSX_KITOLTES=0) — a szöveges tervezet a `body`-val megy"}
    try:
        return await _xlsx_tervezet(forras, a, x, body, mid)
    except Exception as e:  # noqa: BLE001 — egy Gmail- vagy fájlhiba ne vigye el a kört
        logger.warning("xlsx-kitöltés: %s: %s", type(e).__name__, str(e)[:200])
        return {"error": f"az xlsx-kitöltés nem sikerült ({type(e).__name__}: {str(e)[:300]})"}


async def _xlsx_tervezet(forras, a: dict, x: dict, body: str, mid: str) -> dict:
    forras_mid = str(x.get("message_id") or mid)
    if not forras_mid:
        return {"error": "az xlsx forrásleveléhez `message_id` kell (gmail_search)"}
    try:
        idx = int(x.get("attachment_index") or 0)
    except (TypeError, ValueError):
        return {"error": "az `attachment_index` egész szám (0 = az első melléklet)"}
    adat, mime, nev = await forras.csatolmany(forras_mid, idx)
    if not xlsx_e(nev, mime):
        return {"error": f"a(z) {idx}. melléklet nem xlsx ({tiszta(nev) or '?'}, {tiszta(mime) or '?'})"}
    if str(nev or "").lower().endswith(".xlsm"):
        return {"error": f"{tiszta(nev)}: {MAKROS}"}
    uj, jel = await asyncio.to_thread(kitolt, adat, x.get("cellak"), lap=str(x.get("lap") or "") or None)
    if uj is None:
        return {"error": jel.get("error") or "a kitöltés nem sikerült", "xlsx": jel}
    if not jel.get("ellenorizve"):
        return {"error": "a kitöltött fájl visszaolvasása eltérést mutat — nem csatoltam", "xlsx": jel}
    return await piszkozathoz(forras, a, body, mid or forras_mid, adat=uj, mime=XLSX_MIME, jel={"xlsx": jel},
                              fajlnev=csatolt_nev(x.get("fajlnev") or nev, "kitoltott", ".xlsx"))


def csatolt_nev(nev, alap: str, kit: str) -> str:
    """A csatolt fájl neve: tiszta, rövid, a formátum kiterjesztésével."""
    n = re.sub(r"\.(xlsx|xlsm)$" if kit == ".xlsx" else re.escape(kit) + "$", "", str(nev or "").strip(), flags=re.I)
    return (tiszta(n, NEV_MAX_KAR - len(kit)) or alap) + kit


async def piszkozathoz(forras, a: dict, body: str, level_id: str, *, adat: bytes, mime: str, fajlnev: str,
                       jel: dict) -> dict:
    """A kész fájl a `draft_id`-hez vagy a szál legfrissebb piszkozatához (a szövegéhez nem nyúl); ha nincs, a `body`-val
    új válasz-piszkozat. `jel`: a kitöltés jelentése (minden válaszban benne van). Félkész piszkozat nem marad szó nélkül."""
    svc = forras._svc("gmail_service")
    draft_id, tobb = str(a.get("draft_id") or ""), 0
    if not draft_id:
        lista = await asyncio.to_thread(szal_piszkozatai, svc, await asyncio.to_thread(szal, svc, level_id))
        if lista:
            draft_id, tobb = lista[0]["draft_id"], len(lista)
    uj_piszkozat = not draft_id
    if uj_piszkozat:
        if not body.strip():
            return {"error": "a levél szálában nincs piszkozat — add meg a `body`-t (a kísérőlevelet), és új "
                             "válasz-piszkozat készül a kitöltött fájllal", **jel}
        r = await forras.tervezet(message_id=level_id, to=str(a.get("to") or ""),
                                  subject=str(a.get("subject") or ""), body=body)
        if "error" in r:
            return {**r, **jel}
        draft_id = r["draft_id"]
    try:
        cs = await asyncio.to_thread(csatol, svc, draft_id, fajlnev=fajlnev, adat=adat, mime=mime)
    except Exception as e:  # noqa: BLE001 — a frissítésig el sem jutott: a piszkozat olyan, amilyen volt
        ok = f"{type(e).__name__}: {str(e)[:200]}"
        if not uj_piszkozat:
            return {"draft_id": draft_id, "allapot": "változatlan", **jel,
                    "error": f"a csatolás nem sikerült ({ok}) — a meglévő piszkozat ({draft_id}) változatlan"}
        cs = {**r, "ellenorizve": False, "allapot": MELLEKLET_NELKUL,
              "error": f"a csatolás nem sikerült ({ok}) — a piszkozat ({draft_id}) állapota: {MELLEKLET_NELKUL}"}
    ki = {**cs, "uj_piszkozat": uj_piszkozat, **jel}
    if uj_piszkozat:
        ki["allapot"] = f"létrejött, {cs['allapot']}"
        ki["body"] = body
        if "error" in ki:
            ki["error"] = "új piszkozat készült, de " + ki["error"]
    elif body.strip():
        ki["javasolt_szoveg"] = body
        ki["szoveg"] = ("a meglévő piszkozat szövegéhez nem nyúltam: a kapott `body` NEM került bele "
                        "(`javasolt_szoveg`), csak a fájlt csatoltam")
    if tobb > 1:
        ki["tobb_piszkozat"] = f"a szálban {tobb} piszkozat van; a legfrissebbhez csatoltam"
    if not cs.get("ellenorizve") and "error" not in ki:
        ki["figyelem"] = "A piszkozat frissült, de a visszaolvasás nem igazolta a mellékletet: " + str(cs.get("ok") or "")
    import piszkozat_kuldes                 # 12-26: mi hiányzik belőle — a küldés előtti kérdéshez
    await asyncio.to_thread(piszkozat_kuldes.feljegyez, ki, adat)
    return ki


async def eszkoz(args: dict | None, ctx, kor: dict | None = None, *, modell: str = "") -> str:
    """A Feldwebel `gmail_tervezet`-je: ugyanaz az út, mint a Nachtschichté (`tervezet`), csak Claude-körben. Sosem dob."""
    import futar_kliens
    if modell and not futar_kliens.claude_modell(modell):
        logger.warning("xlsx_kitolto: a tervezet elutasítva (a kört nem Claude adta: %s)", modell or "?")
        return _hiba(f"{CSAK_CLAUDE} (ezt a kört a(z) {modell} adta)")
    try:
        import nachtschicht
        r = await tervezet(nachtschicht.BridgeForras(ctx, getattr(ctx, "get_db", None)), args, modell=modell)
    except Exception as e:  # noqa: BLE001
        r = {"error": f"{type(e).__name__}: {str(e)[:300]}"}
    return json.dumps({k: v for k, v in r.items() if k != "body"}, ensure_ascii=False)
