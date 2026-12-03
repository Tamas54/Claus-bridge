"""KÉPCSATOLMÁNY-OLVASÓ (csatolmany_kep.py, Faber #19) — hálózat nélkül, hamis kapuval és hamis forrással.

A HIBA (HOPSZ 9908745d95e72071, 2026-12-02): a „Fontos levelek figyelője” egy meghívó PNG-csatolmányát nem tudta
elolvasni. A `read_gmail_attachment` képnél csak a „(image — use upload_file …)” jelet adta, az ügynöknek `upload_file`
eszköze nincs, és kimondta: „nincs olyan eszközöm, ami képet olvas”.

Amit ezek a tesztek őriznek:
  1. A hiba reprodukciója: a régi kimenet HOPSZ-hiány volt; a feladat-ügynök most a kép SZÖVEGÉT kapja vissza (nem a
     jelet), a következő körben látja, és a HOPSZ nem jelez.
  2. Az olvasó Claude: az ügynök saját, kötött modellje, a futás keretéből, a közös normalizálón átment JPEG-gel
     (legfeljebb 2048 px, EXIF nélkül). SiliconFlow-modellű ügynök a csatolmányig sem jut.
  3. Nem kép (docx-szöveg, hiba): változatlan; az olvasás hibája kimondva (`error`), a futás megy tovább.
  4. A csatolmány-sorrend a szerverével azonos (`server._extract_attachments`), a letöltés a Gmail API-ból olvas.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json

import pytest
from PIL import Image, ImageDraw

import csatolmany_kep as CK
import feladat_ugynok as F
import hopsz
from tests.test_feladat_ugynok import Forras, Kapu, _futtat, _letrehoz, _valasz, _zaro
from tests.test_feladat_ugynok import db, kulcs  # noqa: F401 — pytest-fixture-ök

#: a szerver képnél pontosan ezt adja (`server.read_gmail_attachment`, `_is_image` ág)
KEP_JEL = json.dumps({"filename": "Szamizdat2.png", "mime_type": "image/png", "size": 4_500_000,
                      "content": "(image — use upload_file to store for AI vision analysis)"}, ensure_ascii=False)
KEP_SZOVEG = ("SZÖVEG: SZAMIZDAT-közönségtalálkozó — 2026. december 3., 20:00, Polgári Mulató. Részvételi szándékodat "
              "december 2-ig jelezd: rsvp@pelda.hu\nLEÍRÁS: rendezvényplakát, négy résztvevő portréjával.")
#: a 12-02-i futás kiegészítő körének mondata (az ügynök szava, amire a HOPSZ jelzett)
REGI_KIMENET = ("A PNG-t nem tudtam elolvasni, mert a `read_gmail_attachment` képnél csak a „image” jelzést adja vissza, "
                "és ehhez nincs olyan eszközöm, ami képet olvas.")
FELADAT = ("Nézd át a Kommandant postafiókját az előző futás óta érkezett levelekre (Gmail). Csak azt jelezd, ami ennek "
           "megfelel: ma választ vár, családtagtól vagy hivataltól jön, vagy határidőt említ.")


def _run(c):
    return asyncio.run(c)


def _kep(meret=(3000, 400), exif=True) -> bytes:
    """Kitalált plakát (JPEG, kamera-EXIF-fel — a normalizálónak le kell vennie)."""
    im = Image.new("RGB", meret, "white")
    ImageDraw.Draw(im).text((20, 20), "SZAMIZDAT 2026.12.03 20:00", fill="black")
    ki = io.BytesIO()
    ex = Image.Exif()
    if exif:
        ex[0x010F] = "TesztKamera"          # Make
    im.save(ki, format="JPEG", exif=ex.tobytes())
    return ki.getvalue()


class ForrasKep(Forras):
    """A hamis forrás: a `read_gmail_attachment` képnél a szerver jelét adja, a bájtokat a `csatolmany`."""

    def __init__(self, *, kep=None, hiba=None, **kw):
        super().__init__(**kw)
        self.kep, self.hiba = kep if kep is not None else _kep(), hiba

    async def feldwebel_eszkoz(self, nev, args, modell):
        if nev == "read_gmail_attachment":
            self.hivasok.append(("feldwebel", nev, modell))
            return KEP_JEL
        return await super().feldwebel_eszkoz(nev, args, modell)

    async def csatolmany(self, message_id, index):
        self.hivasok.append(("csatolmany", message_id, index))
        if self.hiba:
            raise self.hiba
        return self.kep, "image/png", "Szamizdat2.png"


def _kep_valasz(szoveg=KEP_SZOVEG, usd=0.004):
    return {"model": "claude-sonnet-5-5", "koltes_usd": usd,
            "choices": [{"message": {"role": "assistant", "content": szoveg}, "finish_reason": "stop"}]}


def _kep_url(payload) -> str:
    [resz] = [p for p in payload["messages"][1]["content"] if p.get("type") == "image_url"]
    return resz["image_url"]["url"]


# ══ 1. A HIBA REPRODUKCIÓJA ÉS A JAVÍTÁS ═════════════════════════════════════════════════════════════════════

def test_a_regi_kimenet_hopsz_hiany_volt():
    """A 12-02-i futás szava: a HOPSZ jogosan jelzett — a hiány valódi képesség-hiány, nem zaj."""
    lel = hopsz.kimenet_itelet(REGI_KIMENET, FELADAT, "a(z) „Fontos levelek figyelője” feladat-ügynök", vedett=True)
    assert lel is not None and lel.tipus == "hiany" and lel.hibatipus == "kepesseg_hiany"
    assert lel.hiba == "a válasza szerint nincs hozzá eszköze — hiányzó képesség"


def test_a_feladat_ugynok_a_kepcsatolmany_szoveget_kapja(db, kulcs):  # noqa: F811
    rid = _letrehoz(db, nev="Fontos levelek figyelője", feladat=FELADAT, utemezes="0,30 * * * *")
    f = ForrasKep()
    kapu = Kapu([_valasz(hivasok=[("read_gmail_attachment", {"message_id": "1a235e714e52497c",
                                                             "attachment_index": 0})]),
                 _kep_valasz(),
                 _zaro(osszegzes="A SZAMIZDAT-meghívó december 2-ig visszajelzést kér.",
                       eredmeny="Feladó: márton békés; tárgy: Meghívó. A plakát szerint december 2-ig jelezni kell.")])
    e, _, _ = _futtat(db, rid, kapu, forras=f)
    assert e["allapot"] == "kesz", e
    assert ("csatolmany", "1a235e714e52497c", 0) in f.hivasok
    celok = [c for c, _ in kapu.hivasok]
    assert celok[1] == f"ugynok/{rid}/kep-csatolmany"
    # a következő körben a modell a kép SZÖVEGÉT látja, nem a jelet
    eszkoz_eredmeny = [m["content"] for m in kapu.hivasok[2][1]["messages"] if m.get("role") == "tool"]
    assert eszkoz_eredmeny and "december 2-ig jelezd" in eszkoz_eredmeny[0]
    assert "use upload_file" not in json.dumps(kapu.hivasok[2][1], ensure_ascii=False)
    # a kép olvasása a futás keretéből ment (a kapu könyvelt ára benne van)
    assert e["koltes_usd"] == pytest.approx(0.02 + 0.004 + 0.02, abs=1e-6)
    # és a kör végén nincs képesség-hiány
    assert hopsz.kimenet_itelet(e["eredmeny"], FELADAT, "x", vedett=True) is None


# ══ 2. AZ OLVASÓ CLAUDE, NORMALIZÁLT KÉPPEL ══════════════════════════════════════════════════════════════════

def test_az_olvaso_az_ugynok_kotott_claude_modellje_normalizalt_jpeggel(db, kulcs):  # noqa: F811
    rid = _letrehoz(db, nev="Levélfigyelő", feladat=FELADAT, modell="opus")
    kapu = Kapu([_valasz(hivasok=[("read_gmail_attachment", {"message_id": "m1"})], modell="claude-opus-5-5"),
                 _kep_valasz(), _zaro()])
    _futtat(db, rid, kapu, forras=ForrasKep())
    assert kapu.kw[1] == {"modell": "claude-opus-5-5"}                  # kötött Claude, SiliconFlow-tartalék nélkül
    payload = kapu.hivasok[1][1]
    assert payload["messages"][0]["role"] == "system" and "ADAT" in payload["messages"][0]["content"]
    url = _kep_url(payload)
    assert url.startswith("data:image/jpeg;base64,")
    im = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert im.format == "JPEG" and max(im.size) <= 2048                 # a közös normalizáló: legfeljebb 2048 px
    assert len(im.getexif()) == 0                                       # a kamera-EXIF (és a GPS) nem megy ki


def test_sf_modellu_ugynok_a_csatolmanyig_sem_jut():
    assert F.engedett("read_gmail_attachment", {"message_id": "m1"}, sf=True) == F.SF_GMAIL_NAPTAR_ESZKOZ
    assert F.engedett("read_gmail_attachment", {"message_id": "m1"}, sf=False) is None


# ══ 3. NEM KÉP, HIBA ═════════════════════════════════════════════════════════════════════════════════════════

def test_nem_kep_es_hiba_valtozatlan():
    async def hivo(p):
        raise AssertionError("nem képhez nem hívhat modellt")
    for eredmeny in (json.dumps({"filename": "a.docx", "mime_type": "application/vnd.openxmlformats",
                                 "content": "a tanulmány szövege"}),
                     json.dumps({"error": "No attachments in this message"}), "nem JSON", ""):
        assert _run(CK.kiegeszit(eredmeny, {"message_id": "m1"}, ForrasKep(), hivo)) == eredmeny


def test_az_olvasas_hibaja_kimondva_a_futas_megy(db, kulcs):  # noqa: F811
    rid = _letrehoz(db, nev="Levélfigyelő", feladat=FELADAT)
    f = ForrasKep(hiba=RuntimeError("a Google-szolgáltatás nem él (gmail_service) — Google-belépés kell"))
    kapu = Kapu([_valasz(hivasok=[("read_gmail_attachment", {"message_id": "m1"})]), _zaro()])
    e, _, _ = _futtat(db, rid, kapu, forras=f)
    assert e["allapot"] == "kesz" and len(kapu.hivasok) == 2            # képolvasó hívás nem ment
    [eredmeny] = [m["content"] for m in kapu.hivasok[1][1]["messages"] if m.get("role") == "tool"]
    assert "a képcsatolmányt nem tudtam elolvasni (RuntimeError" in eredmeny and "Szamizdat2.png" in eredmeny


def test_ures_valasz_es_nem_kep_bajt_kimondva():
    async def ures(p):
        return _kep_valasz("")
    d = json.loads(_run(CK.kiegeszit(KEP_JEL, {"message_id": "m1"}, ForrasKep(), ures)))
    assert d["error"] == "a képcsatolmány olvasása üres választ adott" and d["filename"] == "Szamizdat2.png"
    d = json.loads(_run(CK.kiegeszit(KEP_JEL, {"message_id": "m1"}, ForrasKep(kep=b"nem kep"), ures)))
    assert d["error"].startswith("a képcsatolmányt nem tudtam elolvasni (")


# ══ 4. A CSATOLMÁNY-SORREND ÉS A LETÖLTÉS ════════════════════════════════════════════════════════════════════

PAYLOAD = {"mimeType": "multipart/mixed", "parts": [
    {"mimeType": "multipart/alternative", "parts": [{"mimeType": "text/plain", "body": {"data": "eA"}},
                                                    {"mimeType": "text/html", "body": {"data": "eA"}}]},
    {"filename": "a.png", "mimeType": "image/png", "body": {"attachmentId": "A1", "size": 10}},
    {"mimeType": "multipart/related", "parts": [
        {"filename": "b.pdf", "mimeType": "application/pdf", "body": {"attachmentId": "B1", "size": 20}}]},
    {"filename": "c.jpg", "mimeType": "image/jpeg",
     "body": {"data": base64.urlsafe_b64encode(b"KEPBAJT").decode().rstrip("="), "size": 7}}]}


def test_a_csatolmany_sorrend_a_szerverevel_azonos():
    import server
    assert [a["filename"] for a in CK.csatolmanyok(PAYLOAD)] == \
        [a["filename"] for a in server._extract_attachments(PAYLOAD)] == ["a.png", "b.pdf", "c.jpg"]


class _Hivas:
    def __init__(self, v):
        self.v = v

    def execute(self):
        return self.v


class _Svc:
    """Hamis Gmail-szolgáltatás: csak olvasó hívások, feljegyezve."""

    def __init__(self):
        self.hivasok = []

    def users(self):
        return self

    def messages(self):
        return self

    def attachments(self):
        return self

    def get(self, **kw):
        self.hivasok.append(kw)
        if "messageId" in kw:
            return _Hivas({"data": base64.urlsafe_b64encode(b"PNGBAJT").decode().rstrip("=")})
        return _Hivas({"payload": PAYLOAD})


def test_a_letoltes_a_gmail_apibol_olvas():
    svc = _Svc()
    assert CK.gmail_csatolmany(svc, "m1", 0) == (b"PNGBAJT", "image/png", "a.png")
    assert svc.hivasok[1] == {"userId": "me", "messageId": "m1", "id": "A1"}
    assert CK.gmail_csatolmany(_Svc(), "m1", 2) == (b"KEPBAJT", "image/jpeg", "c.jpg")     # beágyazott adat
    with pytest.raises(LookupError):
        CK.gmail_csatolmany(_Svc(), "m1", 3)


def test_a_bridge_forras_a_gmail_szolgaltatast_hasznalja():
    import nachtschicht as N

    class Ctx:
        capture_state = {"gmail_service": _Svc()}
    assert _run(N.BridgeForras(Ctx(), get_db=None).csatolmany("m1", 0)) == (b"PNGBAJT", "image/png", "a.png")
