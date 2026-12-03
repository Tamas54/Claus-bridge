"""HOPSZ ÉS A HIÁNY-ŐR (Faber #25, HOPSZ c12bed6822af39d0) — hálózat nélkül, hamis kapuval, kitalált levelekkel.

A HIBA (2026-12-03 11:00, „Fontos levelek figyelője”, Sonnet): az első jelentés azt írta: „A képet nem tudtam
elolvasni, mert nincs képolvasó eszközöm.” A hiány-őr ezt nyitott tételként visszaküldte, a kiegészítő kör a
`read_gmail_attachment`-tel elolvasta a képet („→ Elolvastam …”), az ügynök tehát MENT. A HOPSZ mégis az első jelentés
mondatára riasztott („a válasza szerint nincs hozzá eszköze — hiányzó képesség”), és a Faber-kérelem kiment.
Két ok volt:
  1. a feladat-ügynök a `read_gmail_attachment` közös leírását kapta („docx, pdf, txt”): a modell nem tudta, hogy
     12-02 óta (Faber #19) a képet is elolvassa — ezért mondta az első körben, hogy nincs képolvasója;
  2. a HOPSZ a teljes kimenetet ítélte, a hiány-őr által MEGVÁLASZOLT tételt is.

Amit ezek a tesztek őriznek:
  1. A reprodukció: a régi ítélet a kitalált, de a valódival azonos szerkezetű kimenetre hiányt mond; a javítás után
     nem. A teljes futás (hamis kapu, hiány-őr, képolvasás) Faber-kérelem nélkül zárul.
  2. A HOPSZ nem vakul meg: ha a kiegészítés nyitva hagyja a tételt (megismétli, „igazolt hiány” ugyanarról, vagy a
     saját hiány-mondata), a kérelem ugyanúgy megy.
  3. A feladat-ügynök leírása kimondja a képolvasást; a Feldwebel közös leírása érintetlen.
"""
from __future__ import annotations

import json

import pytest

import csatolmany_kep as CK
import feladat_ugynok as F
import hopsz
from tests.test_csatolmany_kep import FELADAT, ForrasKep, _kep_valasz
from tests.test_feladat_ugynok import Forras, Kapu, _futtat, _letrehoz, _run, _valasz, _zaro
from tests.test_feladat_ugynok import db, kulcs  # noqa: F401 — pytest-fixture-ök

FORRAS = "a(z) „Fontos levelek figyelője” feladat-ügynök"
#: a 12-03-i első jelentés szerkezete, kitalált feladóval (a hiány-mondat szó szerint a valódi)
ELSO = ("A Gmailben az előző futás óta érkezett leveleket a fejlécek és a snippetek alapján néztem át.\n\n"
        "- **Kovács Béla (bela.kovacs@pelda.hu):** három levél jött tőle: „Üdvözlet”, „Re: Üdvözlet” és „A kosárlabda "
        "fontosságáról”. Nem igazolt, hogy családtag. Egyik levél sem kér választ, és határidőt sem említ.\n"
        "- **Saját levél:** a „Képernyőfotó. 2026-12-03 9.52.35” a Kommandant saját címéről jött, egy "
        "PNG-csatolmánnyal. A képet nem tudtam elolvasni, mert nincs képolvasó eszközöm. Nem jelzés.\n"
        "- **Zaj:** hírlevél, légitársasági reklám, szállásajánlat.")
OSSZEGZES = "Nincs új levél, ami eléri a mércét, ezért nem szólok."
#: a hiány-őr kiegészítése: a képet elolvasta, a családi kapcsolat igazolt hiány
KIEG = ("- A feladó Kovács Béla (bela.kovacs@pelda.hu). A tudásbázis szerint régi ismerős (tudásbázis #1001).\n"
        "  - Igazolt hiány: a kapcsolat jellegét nem rögzíti dokumentum. Megnéztem a Gmailt (a régi levelek) és a "
        "tudásbázist.\n"
        "- **A kép tartalma** → Elolvastam a `read_gmail_attachment`-tel (üzenet: m-kep-1). A Kommandant saját "
        "képernyőfotója egy Telegram-beszélgetésről.\n"
        "  - Nem hivatali levél, nincs benne határidő, és nem vár választ.")
HIANY_MONDAT = "A képet nem tudtam elolvasni, mert nincs képolvasó eszközöm."


def _elso_json() -> str:
    return json.dumps({"jelzes": False, "osszegzes": OSSZEGZES, "eredmeny": ELSO}, ensure_ascii=False)


def _kimenet(kieg: str = KIEG) -> str:
    """Amit a futás végén a HOPSZ kap: az első jelentés + a kiegészítés (a kód fűzi) + az összegzés."""
    return f"{F.kiegeszites_fuz(ELSO, kieg, 2)}\n{OSSZEGZES}"


# ══ 1. A REPRODUKCIÓ ÉS A JAVÍTÁS ═════════════════════════════════════════════════════════════════════════════

def test_a_hiany_or_ezt_a_ket_tetelt_kuldte_vissza():
    assert F.hiany_sorok(_elso_json()) == ["Nem igazolt, hogy családtag.", HIANY_MONDAT]


def test_a_regi_itelet_a_potolt_tetelre_riasztott():
    """A hiba: a teljes kimenet ítélete a 12-03-i HOPSZ-szöveget adja, pedig a kiegészítés a képet elolvasta."""
    lel = hopsz.kimenet_itelet(_kimenet(), FELADAT, FORRAS, vedett=True)
    assert lel is not None and lel.tipus == "hiany"
    assert lel.hiba == "a válasza szerint nincs hozzá eszköze — hiányzó képesség"


def test_a_megvalaszolt_tetel_nem_hiany():
    szoveg = hopsz.potolt_nelkul(_kimenet(), F.hiany_sorok(_elso_json()), KIEG)
    assert HIANY_MONDAT not in szoveg and "eszközöm" not in szoveg
    assert "Nem jelzés." in szoveg and "Elolvastam" in szoveg and "## Kiegészítés" in szoveg   # a többi marad
    assert hopsz.kimenet_itelet(szoveg, FELADAT, FORRAS, vedett=True) is None


def test_kiegeszites_nelkul_valtozatlan():
    hianyok = F.hiany_sorok(_elso_json())
    assert hopsz.potolt_nelkul(_kimenet(), hianyok, "") == _kimenet()
    assert hopsz.potolt_nelkul(_kimenet(), [], KIEG) == _kimenet()


@pytest.fixture
def jelzesek(monkeypatch):
    kuldott = []
    monkeypatch.setattr(hopsz, "aktiv", lambda: True)
    monkeypatch.setattr(hopsz, "_eljaras_ajanlas", lambda feladat: None)
    monkeypatch.setattr(hopsz, "jelez", lambda lel, **kw: kuldott.append((lel, kw)) or 77)
    return kuldott


def test_a_kor_vege_a_kiegeszitessel_nem_ker_fabert(jelzesek):
    k = hopsz.Kor(FORRAS, FELADAT)
    assert k.vege(_kimenet(), vedett=True) == 77                                    # a régi hívás: a hiba
    jelzesek.clear()
    k = hopsz.Kor(FORRAS, FELADAT)
    assert k.vege(_kimenet(), vedett=True, hianyok=F.hiany_sorok(_elso_json()), kiegeszites=KIEG) is None
    assert jelzesek == []


def _kepes_futas(db):  # noqa: F811
    """A 12-03-i futás menete: az első kör képolvasás nélkül zár, a hiány-őr köre a képet elolvassa."""
    rid = _letrehoz(db, nev="Fontos levelek figyelője", feladat=FELADAT, utemezes="0 * * * *")
    f = ForrasKep()
    kapu = Kapu([_valasz(_elso_json()),
                 _valasz(hivasok=[("read_gmail_attachment", {"message_id": "m-kep-1", "attachment_index": 0})]),
                 _kep_valasz("SZÖVEG: Claus Kommandant Bot — üzenetek\nLEÍRÁS: képernyőfotó egy Telegram-beszélgetésről."),
                 _valasz(json.dumps({"kiegeszites": KIEG}, ensure_ascii=False))])
    e, _, _ = _futtat(db, rid, kapu, forras=f)
    assert e["allapot"] == "kesz" and e["kiegeszites"] is True, e
    assert ("csatolmany", "m-kep-1", 0) in f.hivasok                                # a képet tényleg elolvasta
    assert HIANY_MONDAT in e["eredmeny"]                                            # az első jelentés változatlan
    return e


def test_a_teljes_futas_a_regi_iteletel_kerelmet_kuldott(db, kulcs, jelzesek, monkeypatch):  # noqa: F811
    """A hiba a teljes úton: a pótolt-szűrő nélkül (a 12-03-i kód) ugyanez a futás Faber-kérelmet küld."""
    monkeypatch.setattr(hopsz, "potolt_nelkul", lambda kimenet, hianyok, kiegeszites: kimenet)
    _kepes_futas(db)
    [(lel, _)] = jelzesek
    assert lel.tipus == "hiany" and lel.hibatipus == "kepesseg_hiany" and "nincs képolvasó eszközöm" in lel.hiba


def test_a_teljes_futas_a_kep_elolvasasaval_faber_kerelem_nelkul_zarul(db, kulcs, jelzesek):  # noqa: F811
    _kepes_futas(db)
    assert jelzesek == []                                                           # a HOPSZ nem riasztott


def test_a_teljes_futas_ha_a_kiegeszito_kor_sem_olvassa_el_a_kerelem_megy(db, kulcs, jelzesek):  # noqa: F811
    rid = _letrehoz(db, nev="Fontos levelek figyelője", feladat=FELADAT, utemezes="0 * * * *")
    nyitott = "- A kép → igazolt hiány: a képet most sem tudtam elolvasni (m-kep-1 csatolmánya)."
    kapu = Kapu([_valasz(_elso_json()), _valasz(json.dumps({"kiegeszites": nyitott}, ensure_ascii=False))])
    e, _, _ = _futtat(db, rid, kapu, forras=Forras())
    assert e["allapot"] == "kesz" and e["kiegeszites"] is True, e
    [(lel, kw)] = jelzesek
    assert lel.tipus == "hiany" and lel.hibatipus == "kepesseg_hiany"


# ══ 2. A HOPSZ NEM VAKUL MEG ══════════════════════════════════════════════════════════════════════════════════

def test_nyitva_marad_ha_a_kiegeszites_szo_szerint_megismetli():
    kieg = f"- A kép → {HIANY_MONDAT}"
    assert hopsz.nyitva_marad(HIANY_MONDAT, kieg)
    assert HIANY_MONDAT in hopsz.potolt_nelkul(_kimenet(kieg), [HIANY_MONDAT], kieg)


def test_nyitva_marad_ha_igazolt_hiany_ugyanarrol():
    tetel = "A diasort nem tudtam elkészíteni, mert nincs diasor-eszközöm."
    kieg = "- A diasor → igazolt hiány: a studio súgója szerint pptx_build ebben a futásban nincs."
    assert hopsz.nyitva_marad(tetel, kieg)
    szoveg = hopsz.potolt_nelkul(f"Kész a vázlat. {tetel}\n\n## Kiegészítés\n{kieg}", [tetel], kieg)
    lel = hopsz.kimenet_itelet(szoveg, "Készíts diasort a tanulmányból.", "a(z) „Bemutató” feladat-ügynök")
    assert lel is not None and lel.tipus == "hiany"


def test_a_kiegeszites_sajat_hiany_mondata_tovabbra_is_riaszt():
    kieg = "- A kép → most sem ment: nincs képolvasó eszközöm, a csatolmány csak jelet ad."
    szoveg = hopsz.potolt_nelkul(_kimenet(kieg), [HIANY_MONDAT], kieg)
    lel = hopsz.kimenet_itelet(szoveg, FELADAT, FORRAS, vedett=True)
    assert lel is not None and lel.tipus == "hiany"


def test_a_masik_tetelrol_szolo_igazolt_hiany_nem_tartja_nyitva():
    assert not hopsz.nyitva_marad(HIANY_MONDAT, KIEG)                    # a valódi eset: a kapcsolatról szól
    assert not hopsz.nyitva_marad("", KIEG)


def test_a_vagott_tetel_a_mondat_vegeig_kimarad():
    hosszu = ("A csatolt képet nem tudtam elolvasni, mert " + "nagyon " * 40 + "nincs képolvasó eszközöm a listámon.")
    tetel = " ".join(hosszu.split())[:200]                              # a hiány-őr így vágja (hiany_sorok)
    szoveg = hopsz.potolt_nelkul(f"Eleje. {hosszu} Vége.", [tetel], "- A kép → Elolvastam (m-kep-1).")
    assert szoveg == "Eleje. Vége."


# ══ 3. A LEÍRÁS ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_a_feladat_ugynok_leirasa_kimondja_a_kepolvasast_a_feldwebele_erintetlen():
    from feldwebel.responder import TOOLS
    [kozos] = [t for t in TOOLS if t["function"]["name"] == CK.ESZKOZ]
    elotte = json.dumps(kozos, ensure_ascii=False, sort_keys=True)
    defs = _run(F.eszkoz_definiciok(Forras()))
    [sajat] = [t for t in defs if t["function"]["name"] == CK.ESZKOZ]
    assert sajat["function"]["description"] == CK.LEIRAS and "KÉP" in CK.LEIRAS
    assert sajat["function"]["parameters"] == kozos["function"]["parameters"]
    assert json.dumps(kozos, ensure_ascii=False, sort_keys=True) == elotte          # a közös TOOLS nem módosult
    assert "KÉP" not in kozos["function"]["description"]
    assert _run(F.eszkoz_definiciok(Forras())) == defs                              # bájtra ugyanaz (prompt-cache)
    assert CK.ESZKOZ not in {t["function"]["name"] for t in _run(F.eszkoz_definiciok(Forras(), sf=True))}


def test_a_modell_a_futasban_a_kepolvaso_leirast_latja(db, kulcs):  # noqa: F811
    rid = _letrehoz(db, nev="Fontos levelek figyelője", feladat=FELADAT)
    kapu = Kapu([_zaro(jelzes=False, osszegzes="Nincs új.", eredmeny="Nincs új levél.")])
    _futtat(db, rid, kapu)
    [leiras] = [t["function"]["description"] for t in kapu.hivasok[0][1]["tools"]
                if t["function"]["name"] == CK.ESZKOZ]
    assert leiras == CK.LEIRAS
