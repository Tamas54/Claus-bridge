"""Hanghívás: a kezelő (állapotgép, kapuk, időkorlátok, takarítás), az ügynök-adapter és a Signal-kliens — telefon,
hálózat és kulcs nélkül: mock szolgáltató, hamis beszédszerver (`HamisKapcsolat`), hamis relé."""
from __future__ import annotations

import asyncio
import json
import os
import stat

import pytest

from hanghivas.allapot import Allapot, AllapotHiba, HivasAdat, NemTamogatott, NincsEngedely, SzolgaltatoHiba
from hanghivas.kezelo import Kezelo, KezeloBeallitas
from hanghivas.szolgaltato import HangVeg
from hanghivas.szolgaltatok import signal as sg
from hanghivas.szolgaltatok.mock import Forgatokonyv, MockSzolgaltato
from hanghivas.ugynok import Cel, Ugynok, UgynokBeallitas, nyito_mondat, utasitas
from probak import elo_hivas_realtime as er

GYORS = 8.0          # a hamis óra gyorsítása


class CsendTunnel:
    """A mock szolgáltató hangja a tesztben: csak egy út (a cső helyett a teszt saját forrása megy)."""
    def __init__(self):
        self.ut, self.zarva = "/nincs/cso.sock", False

    async def zar(self):
        self.zarva = True


async def csend_tunnel():
    return CsendTunnel()


class CsendForras:
    """Valós idejű csend 20 ms-onként (a túloldal hallgat); a nyitómondatot az ügynök a várakozás után mondja."""
    async def fut(self, h):
        b = h.b
        while not h.vege.is_set():
            await h.hang_be(b.csend_keret, veg=h.ora.most())
            await h.ora.alszik(0.02)


def hang_gyar(lezarva: list):
    async def gyar(hang, ora, b):
        assert isinstance(hang, HangVeg) and hang.mod == "pipe"
        kimenet = er.VirtualisKimenet(ora, b)
        return CsendForras(), kimenet, (lambda: {"alulfutas": 0}), (lambda: lezarva.append(hang.cim))
    return gyar


def ugynok_gyar(valaszok, ub=None):
    def gyar(cel):
        async def kapcs(modell):
            return er.HamisKapcsolat(er.Ora(GYORS), valaszok=list(valaszok), elso_hang_s=0.05, ms_per_szo=60)
        return Ugynok(cel, ub or UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=60), kapcsolat_gyar=kapcs)
    return gyar


def cel(**kw):
    alap = dict(feladat="Köszönd meg a levelét, és egyeztess egy találkozót csütörtökre.", megbizo="Elek",
                engedely="Kommandant, teszt", partner="Próba Péter", tegezo=True, megszolitas="Peti")
    alap.update(kw)
    return Cel(**alap)


def kezelo(forgatokonyv=None, *, valaszok=("Szia, köszi, csütörtök jó, szia! [letesz]",), lezarva=None, **kb):
    f = forgatokonyv or Forgatokonyv(felvesz_s=0.05)
    f.kontaktok = f.kontaktok or {"Próba Péter": "+99301234567"}
    sz = MockSzolgaltato(f, tunnel_gyar=csend_tunnel)
    b = KezeloBeallitas(engedelyezett=("Próba Péter", "+99301234567"), **kb)
    b.ugynok = UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=60)
    k = Kezelo({"mock": sz}, b, ugynok_gyar=ugynok_gyar(valaszok), hang_gyar=hang_gyar(lezarva if lezarva is not None
                                                                                        else []), naplo=None)
    return k, sz


def allapotok(h: HivasAdat) -> list[str]:
    return [a for _, a, _ in h.tortenet]


# ── állapotgép ──
def test_allapotgep_tiltott_atmenet_es_meres():
    h = HivasAdat("mock", "ki")
    h.atmegy(Allapot.DIALING)
    assert h.atmegy(Allapot.DIALING) is False            # ugyanaz kétszer: üres művelet
    h.atmegy(Allapot.ACTIVE)
    assert "felepites_s" in h.meres
    h.atmegy(Allapot.ENDED, "letette")
    with pytest.raises(AllapotHiba):
        h.atmegy(Allapot.ACTIVE)
    assert h.jelentes()["cim"] == "?"


# ── a teljes kimenő hívás ──
async def test_kimeno_hivas_vegig_az_ugynok_leteszi():
    lezarva: list = []
    k, sz = kezelo(lezarva=lezarva)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 20)
    assert allapotok(h)[:3] == ["IDLE", "DIALING", "RINGING"]
    assert "ACTIVE" in allapotok(h) and h.allapot == Allapot.ENDED
    assert "az ügynök letette" in h.ok
    e = k.eredmenyek[h.id]
    ugynok_sorok = [a["szoveg"] for a in e["atirat"] if a["ki"] == "ügynök"]
    assert ugynok_sorok[0] == "Szia Peti! Claus vagyok, Elek gépi asszisztense, az ő kérésére hívlak."
    assert ("letesz", h.szolgaltato_id) in sz.naplo
    assert lezarva == ["/nincs/cso.sock"]                # a cső minden úton bezárul
    assert h.meres["felepites_s"] >= 0 and "ugynok" in h.meres
    await k.zar()


async def test_engedely_es_partner_kapuk():
    k, _ = kezelo()
    await k.indit()
    with pytest.raises(NincsEngedely, match="felhatalmazás"):
        await k.start("mock", "Próba Péter", cel(engedely=""))
    with pytest.raises(NincsEngedely, match="engedélyezett"):
        await k.start("mock", "Idegen Ilona", cel())
    with pytest.raises(NincsEngedely, match="szolgáltató"):
        await k.start("nincs-ilyen", "Próba Péter", cel())
    assert k.hivasok == {}                                # kapun megállt: hívás nem indult
    await k.zar()


async def test_egyszerre_egy_hivas():
    k, _ = kezelo(Forgatokonyv(felvesz_s=None, csengetes_s=5))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    with pytest.raises(NincsEngedely, match="már fut"):
        await k.start("mock", "+99301234567", cel())
    await k.end(h.id)
    assert h.allapot == Allapot.ENDED
    await k.zar()


async def test_nem_veszik_fel():
    k, _ = kezelo(Forgatokonyv(felvesz_s=None, csengetes_s=0.3))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 5)
    assert h.allapot == Allapot.ENDED and "nem vették fel" in h.ok and "ACTIVE" not in allapotok(h)
    await k.zar()


async def test_elutasitva():
    k, _ = kezelo(Forgatokonyv(elutasit=True))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 5)
    assert h.allapot == Allapot.ENDED and h.ok == "elutasítva"
    await k.zar()


async def test_kicsengesi_idotullepes_a_kezeloe():
    k, sz = kezelo(Forgatokonyv(felvesz_s=None, csengetes_s=60), csengetes_s=0.4)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 5)
    assert h.allapot == Allapot.ENDED and ("letesz", h.szolgaltato_id) in sz.naplo
    assert any("nem vették fel" in o for _, _, o in h.tortenet)
    await k.zar()


async def test_vonal_megszakad_beszelgetes_kozben():
    lezarva: list = []
    k, _ = kezelo(Forgatokonyv(felvesz_s=0.05, megszakad_s=0.6), valaszok=("Mondd csak, figyelek.",) * 5,
                  lezarva=lezarva)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 10)
    assert h.allapot == Allapot.FAILED and "megszakadt" in h.ok
    assert lezarva, "a cső a hibás végen is bezárul"
    assert k._ugynok[h.id].hivas.vege.is_set()
    await k.zar()


async def test_hivas_kerese_hibat_ad():
    k, _ = kezelo(Forgatokonyv(hiv_hiba="a relé nem fut"))
    await k.indit()
    with pytest.raises(SzolgaltatoHiba):
        await k.start("mock", "Próba Péter", cel())
    (h,) = k.hivasok.values()
    assert h.allapot == Allapot.FAILED and "relé nem fut" in h.ok
    await k.zar()


async def test_hang_hiba_letesz_es_failed_ok():
    k, sz = kezelo()

    async def rossz_hang(hang, ora, b):
        raise OSError("a cső nem nyílt meg")
    k.hang_gyar = rossz_hang
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 5)
    assert h.vegso and "OSError" in h.ok and ("letesz", h.szolgaltato_id) in sz.naplo
    await k.zar()


# ── bejövő ──
async def test_bejovo_alapbol_nem_veszi_fel():
    k, sz = kezelo(csengetes_s=0.3)
    await k.indit()
    await sz.bejovo_hivas("+99301234567")
    await asyncio.sleep(0.1)
    (h,) = k.hivasok.values()
    assert h.irany == "be" and h.allapot == Allapot.RINGING
    await k.var(h.id, 3)
    assert h.allapot == Allapot.ENDED and not any(m == "fogad" for m, _ in sz.naplo)
    await k.zar()


async def test_bejovo_automatikus_fogadas_engedelyezett_hivonak():
    k, sz = kezelo(bejovo_fogad=True, bejovo_cel=cel(bejovo=True))
    await k.indit()
    await sz.bejovo_hivas("+99301234567")
    await asyncio.sleep(0.1)
    (h,) = k.hivasok.values()
    await k.var(h.id, 20)
    assert ("fogad", h.szolgaltato_id) in sz.naplo and "ACTIVE" in allapotok(h)
    elso = [a["szoveg"] for a in k.eredmenyek[h.id]["atirat"] if a["ki"] == "ügynök"][0]
    assert elso.startswith("Szia! Claus vagyok, Elek gépi asszisztense")
    await k.zar()


async def test_bejovo_ismeretlen_hivot_nem_veszi_fel():
    k, sz = kezelo(bejovo_fogad=True, bejovo_cel=cel(bejovo=True), csengetes_s=0.3)
    await k.indit()
    await sz.bejovo_hivas("+99709999999")
    await asyncio.sleep(0.1)
    (h,) = k.hivasok.values()
    with pytest.raises(NincsEngedely):
        await k.answer(h.id, cel(bejovo=True))
    assert not any(m == "fogad" for m, _ in sz.naplo)
    await k.zar()


# ── átirat-megőrzés ──
async def test_atirat_csak_kerésre_marad(tmp_path):
    k, _ = kezelo(adat=tmp_path / "hivasok")
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 20)
    assert not (tmp_path / "hivasok").exists()
    h2 = await k.start("mock", "Próba Péter", cel(atirat_megorzes=True))
    await k.var(h2.id, 20)
    (f,) = (tmp_path / "hivasok").iterdir()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and stat.S_IMODE(f.parent.stat().st_mode) == 0o700
    adat = json.loads(f.read_text(encoding="utf-8"))
    assert adat["eredmeny"]["atirat"][0]["szoveg"].endswith("A beszélgetésről átirat készül neki.")
    await k.zar()


# ── a cél ──
def test_cel_nyitomondat_es_nyelv():
    assert nyito_mondat(cel(tegezo=False)) == "Jó napot kívánok! Claus vagyok, Elek gépi asszisztense, az ő megbízásából hívom."
    assert nyito_mondat(cel(tegezo=False, nev="")) == "Jó napot kívánok! Elek megbízásából hívom, a gépi asszisztense vagyok."
    assert nyito_mondat(cel(nyelv="en", tegezo=False)).startswith("Hello! I'm Claus, Elek's AI assistant")
    c = cel(veglegesithet=False)
    u = utasitas(c, c.megbizas())
    assert "nem véglegesítesz" in u and "Gép vagy, és ha kérdezik" in u and "tegeződtök" in u
    with pytest.raises(NincsEngedely):
        cel(nyelv="de").megbizas()


def test_cel_kezdes_nem_napirend():
    from hanghivas.ugynok import cel_kezdes
    assert "ELSŐ pontjával" in cel_kezdes(cel()) and "ne sorold fel" in cel_kezdes(cel())
    assert "Do not list the agenda" in cel_kezdes(cel(nyelv="en"))


def test_engedelyezett_lista_kornyezetbol():
    b = KezeloBeallitas.kornyezetbol({"HANGHIVAS_ENGEDELYEZETT": "Próba Péter; +99 30 123 4567"})
    assert b.engedett("próba péter") and b.engedett("+99301234567") and b.engedett("06301234567")
    assert not b.engedett("Próba") and not b.engedett("+99309999999")
    assert not b.bejovo_fogad


# ── Signal: az eseményfordítás és a kliens egy hamis relé ellen ──
def test_signal_esemenyek():
    e = sg.esemenybol({"callId": -42, "state": "CONNECTED", "isOutgoing": True,
                       "outputDeviceName": "unix:/run/user/1/claus-hang/hivas/signal-call-42.sock"})
    assert e.allapot == Allapot.ACTIVE and e.irany == "ki" and e.szolgaltato_id == "-42"
    assert e.hang == HangVeg(mod="pipe", cim="/run/user/1/claus-hang/hivas/signal-call-42.sock")
    assert sg.esemenybol({"callId": 1, "state": "RINGING_INCOMING", "number": "+991"}).irany == "be"
    assert sg.esemenybol({"callId": 1, "state": "RECONNECTING"}).allapot == Allapot.CONNECTING
    assert sg.esemenybol({"callId": 1, "state": "ENDED", "reason": "ice failed"}).allapot == Allapot.FAILED
    assert sg.esemenybol({"callId": 1, "state": "ENDED", "reason": "remote hangup"}).allapot == Allapot.ENDED
    assert sg.esemenybol({"callId": 1, "state": "IDLE"}) is None


async def test_signal_kliens_hamis_rele_ellen(tmp_path):
    ut = str(tmp_path / "rele.sock")
    kapott: list = []

    async def rele(r, w):
        while sor := await r.readline():
            q = json.loads(sor)
            kapott.append(q)
            m, p = q["method"], q.get("params") or {}
            if m == "subscribeCallEvents":
                v = {"result": 0}
            elif m == "listContacts":            # sok névjegy: a sor jóval 64 KB fölött (12-03, élesben ez bukott)
                v = {"result": [{"number": "+99301234567", "name": "Próba Péter"},
                                {"number": "+99705555555", "profile": {"givenName": "Más", "familyName": "Valaki"}},
                                {"number": "+99206666666", "name": "Teszt Elek Saját"}]
                     + [{"number": f"+9920{i:07d}", "name": f"Kitöltő {i}", "about": "x" * 200} for i in range(800)]}
            elif m == "startCall":
                v = {"result": {"callId": 77, "state": "RINGING_OUTGOING", "inputDeviceName": "unix:/x.sock",
                                "outputDeviceName": "unix:/x.sock"}}
            elif m in ("hangupCall", "unsubscribeCallEvents"):
                v = {"result": {}}
            else:
                v = {"error": {"code": -32601, "message": "nem engedett"}}
            w.write((json.dumps({"jsonrpc": "2.0", "id": q["id"], **v}) + "\n").encode())
            if m == "startCall":
                w.write((json.dumps({"jsonrpc": "2.0", "method": "callEvent", "params": {
                    "callId": 77, "state": "CONNECTED", "isOutgoing": True, "outputDeviceName": "unix:/x.sock"}})
                         + "\n").encode())
            await w.drain()

    szerver = await asyncio.start_unix_server(rele, path=ut)
    s = sg.SignalSzolgaltato(ut, ido_s=3)
    await s.indit()
    assert kapott[0]["method"] == "subscribeCallEvents"
    assert await s.felold("Próba Péter") == "+99301234567"
    assert await s.felold("más valaki") == "+99705555555"
    with pytest.raises(SzolgaltatoHiba):
        await s.felold("Senki")
    # 12-10: a rövidebben mondott név (a névjegy „Teszt Elek Saját”) — minden szava benne, egyetlen ilyen névjegy
    assert await s.felold("Teszt Elek") == "+99206666666"
    with pytest.raises(SzolgaltatoHiba):
        await s.felold("Kitöltő")                         # 800 névjegyre illik: nem tippel
    e = await s.hiv("+99301234567")
    assert kapott[-1]["params"] == {"recipient": "+99301234567"}
    assert e.allapot == Allapot.RINGING and e.szolgaltato_id == "77"
    jott = await asyncio.wait_for(s.esemenyek().__anext__(), 3)
    assert jott.allapot == Allapot.ACTIVE and jott.hang.cim == "/x.sock"
    await s.letesz("77")
    assert kapott[-1] == {"jsonrpc": "2.0", "id": kapott[-1]["id"], "method": "hangupCall", "params": {"callId": 77}}
    with pytest.raises(NemTamogatott.__mro__[1]):        # a relé hibája a kliensben SzolgaltatoHiba (HanghivasHiba)
        await s.elutasit("77")
    await s.zar()
    szerver.close()


async def test_signal_rele_nelkul_tiszta_hiba_es_diagnozis(tmp_path):
    s = sg.SignalSzolgaltato(str(tmp_path / "nincs.sock"))
    with pytest.raises(SzolgaltatoHiba, match="hívásreléje nem érhető el"):
        await s.indit()
    d = await s.diagnozis()
    rele = [x for x in d.jelentes()["ellenorzesek"] if x["mi"] == "hívásrelé"][0]
    assert rele["rendben"] is False and "hivas" in rele["reszlet"]
    assert os.path.basename(sg.rele_ut()) == "signal-rele.sock"


# ── 12-03, az első élő hívás tanulságai ──
async def test_nema_tuloldal_rakerdez_majd_elkoszon():
    """Az A-hívásban 3 percig csend volt: az ügynök csak a túloldal szavára szólt. Most rákérdez, háromszor, aztán elköszön."""
    valaszok = ["Köszönöm a leveled.", "Hallasz?", "Hallasz?", "Hallasz?", "Akkor most leteszem. Szia, minden jót! [letesz]"]
    k, sz = kezelo(valaszok=valaszok)
    k.b.ugynok = UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=120, csend_noszogat_s=2.0)
    k.ugynok_gyar = (lambda cel: Ugynok(cel, k.b.ugynok, kapcsolat_gyar=lambda m: _hamis(valaszok)))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    ugynok = [a["szoveg"] for a in e["atirat"] if a["ki"] == "ügynök"]
    assert ugynok.count("Hallasz?") == 3 and ugynok[-1].startswith("Akkor most leteszem")
    assert any("3 rákérdezés után sem szólt" in x for x in e["esemenyek"])
    assert h.allapot == Allapot.ENDED and "az ügynök letette" in h.ok
    await k.zar()


async def _hamis(valaszok):
    return er.HamisKapcsolat(er.Ora(GYORS), valaszok=list(valaszok), elso_hang_s=0.05, ms_per_szo=60)


def test_ferfihang_es_gyorsabb_fordulovaltas():
    ub = UgynokBeallitas()
    assert ub.hang == "cedar" and ub.realtime().hang == "cedar"
    assert ub.realtime().csend_ms == 350 and ub.csend_noszogat_s == 8.0
    assert KezeloBeallitas.kornyezetbol({}).ugynok.hang == "cedar"


def test_halozati_kapu():
    from hanghivas import halozat
    assert halozat.ellenoriz(meres={"atlag_ms": 12.0, "max_ms": 20.0, "veszteseg_pct": 0.0})[0] is True
    jo, mondat, _ = halozat.ellenoriz(meres={"atlag_ms": 1186.7, "max_ms": 1525.6, "veszteseg_pct": 0.0})
    assert jo is False and "lassú" in mondat and "1187" in mondat
    assert halozat.ellenoriz(meres={"atlag_ms": 20.0, "max_ms": 30.0, "veszteseg_pct": 40.0})[0] is False
    assert halozat.ellenoriz(meres={"hiba": "nincs válasz"})[0] is False


async def test_beszedmodell_mar_kicsengeskor_kapcsolodik_es_bezarul_ha_nem_veszik_fel():
    """12-03: a felvétel után 2–3 s ment el a Realtime-kapcsolódásra (az első válasz 3,4 s volt)."""
    nyitott, zart = [], []

    class Kapcs(er.HamisKapcsolat):
        async def zar(self):
            zart.append(1)
            await super().zar()

    def gyar(cel):
        async def kapcs(modell):
            nyitott.append(1)
            return Kapcs(er.Ora(GYORS), valaszok=["Szia! [letesz]"], elso_hang_s=0.05, ms_per_szo=60)
        return Ugynok(cel, UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=60), kapcsolat_gyar=kapcs)

    k, _ = kezelo(Forgatokonyv(felvesz_s=None, csengetes_s=0.4))
    k.ugynok_gyar = gyar
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await asyncio.sleep(0.1)
    assert h.allapot == Allapot.RINGING and nyitott == [1]          # kicsengés alatt már nyitva
    await k.var(h.id, 5)
    await asyncio.sleep(0.1)
    assert h.allapot == Allapot.ENDED and zart == [1]               # nem vették fel: bezárva
    await k.zar()


def test_utasitas_szemely_feladat_peldak_szabalylista_nelkul():
    """12-03: a hosszú szabálylistát a modell hangosan visszamondta — most személy + feladat + példák."""
    c = cel(feladat="1. Köszönd meg a levelét.\n2. Beszéljetek meg egy időpontot.")
    u = utasitas(c, c.megbizas())
    assert "kedves, figyelmes titkár" in u and "Így szoktál beszélni" in u and "a kérdéssel fejezed be" in u
    assert "pont_kesz" not in u and "kapcsolódj" not in u and "SOHA" not in u     # nincs visszamondható gépezet
    assert len(u) < 2200
    assert "pont_kesz" in utasitas(c, c.megbizas(), pont_eszkoz=True)
    e = utasitas(cel(nyelv="en"), cel(nyelv="en").megbizas())
    assert "kind, attentive assistant" in e and "end with the question" in e


# ── a pontok nyilvántartása (12-03: „minden megbeszélt pontot átadtam” — a kód ellenőrzi) ──
def test_pontok_kiolvasasa():
    from hanghivas.ugynok import pontok
    assert pontok("Bevezető.\n1. Köszönd meg.\n2) Mondd el a hírt.\n  3. A szomszéd okos.\nZárás.") == [
        "Köszönd meg.", "Mondd el a hírt.", "A szomszéd okos."]
    assert pontok("Csak egy mondat, számozás nélkül.") == []


def _pont_kezelo(valaszok):
    k, sz = kezelo(valaszok=valaszok)
    k.b.ugynok = UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=120, csend_noszogat_s=1.5, pont_eszkoz=True)
    k.ugynok_gyar = (lambda c: Ugynok(c, k.b.ugynok, kapcsolat_gyar=lambda m: _hamis(valaszok)))
    return k


async def test_letetel_visszautasitva_amig_pont_hianyzik():
    valaszok = ["Köszönöm a leveled. [pont:1]", "Na jó, szia! [letesz]", "És a szomszéd nagyon okos. [pont:2]",
                "Szia, szép napot! [letesz]"]
    k = _pont_kezelo(valaszok)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg a levelét.\n2. Mondd el, hogy a szomszéd okos."))
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    assert [p["kesz"] for p in e["pontok"]] == [True, True]
    assert any("letétel visszautasítva, hiányzó pont: 2" in x for x in e["esemenyek"])
    assert "szomszéd nagyon okos" in " ".join(a["szoveg"] for a in e["atirat"] if a["ki"] == "ügynök")
    assert h.allapot == Allapot.ENDED and "az ügynök letette" in h.ok
    await k.zar()


async def test_masodik_letetel_atmegy_a_hiany_jelentve():
    valaszok = ["Mennem kell, minden jót! [letesz]", "Bocs, tényleg mennem kell, minden jót! [letesz]"]
    k = _pont_kezelo(valaszok)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg.\n2. A szomszéd okos."))
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    assert [p["kesz"] for p in e["pontok"]] == [False, False]
    assert any("letétel a hiányzó pontok ellenére" in x for x in e["esemenyek"])
    assert h.allapot == Allapot.ENDED
    await k.zar()


async def test_csak_pont_valasz_utan_azonnal_folytatja():
    """12-03, helyi próba: a válasz csak a pont_kesz hívás volt, beszéd nélkül → 8 s csend. Most a kód kér folytatást."""
    valaszok = ["[pont:1]", "Folytatom a második ponttal. [pont:2]", "Szia, szép napot! [letesz]"]
    k, _ = kezelo(valaszok=valaszok)
    k.b.ugynok = UgynokBeallitas(nyito_varakozas_s=0.3, max_hivas_s=120, csend_noszogat_s=3.0, pont_eszkoz=True)
    k.ugynok_gyar = (lambda c: Ugynok(c, k.b.ugynok, kapcsolat_gyar=lambda m: _hamis(valaszok)))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg.\n2. A szomszéd okos."))
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    ugynok = [(a["t"], a["szoveg"]) for a in e["atirat"] if a["ki"] == "ügynök"]
    t_nyito = ugynok[0][0]
    t_folyt = next(t for t, sz in ugynok if sz.startswith("Folytatom"))
    assert t_folyt - t_nyito < 2.0, ugynok                 # nem a 3 s-os csend-rákérdezés hozta
    assert [p["kesz"] for p in e["pontok"]] == [True, True]
    await k.zar()


def test_bucsu_felismerese():
    from probak.elo_hivas_realtime import bucsu_e
    assert bucsu_e("Köszönöm a beszélgetést. Szia, további szép napot!")
    assert bucsu_e("Rendben. Bye, have a nice day!")
    assert not bucsu_e("Szia Peti! Elek gépi asszisztense vagyok, az ő kérésére hívlak. Hogy vagy?")
    assert not bucsu_e("Neked melyik nap lenne jó?")
    assert not bucsu_e("Szia Peti!")                         # 12-03: a köszönés nem búcsú
    assert not bucsu_e("Szia Peti, jó hallani.")


async def test_elkoszon_de_nem_tesz_le_a_kod_leteszi():
    """12-03, helyi próba: elköszönt, de a letesz elmaradt → 8 s csend, két rákérdezés, gépies mondat."""
    valaszok = ["Köszönöm a leveled. [pont:1]", "Örülök, hogy beszéltünk. Szia, további szép napot!"]  # búcsú
    k = _pont_kezelo(valaszok)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg.\n2. A szomszéd okos."))
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    assert e["letesz_ok"].startswith("elköszönt")
    assert any("kipipálatlan pont: 2" in x for x in e["esemenyek"])
    ugynok = [a["szoveg"] for a in e["atirat"] if a["ki"] == "ügynök"]
    assert ugynok[-1].endswith("Szia, további szép napot!") and len(ugynok) == 3     # nyitó, pont, búcsú — több nem
    await k.zar()


def test_kerdes_utolso_mondat_szabaly_szigoru():
    c = cel()
    u = utasitas(c, c.megbizas())
    assert "a kérdéssel fejezed be, aztán meghallgatod" in u


def test_d_hivas_tanulsagai():
    """12-03, D-hívás: a működéséről beszélt („jelzem a hiányzó pontokat”), nem köszönt vissza, újrakezdte."""
    from probak.elo_hivas_realtime import _TULOLDAL_BUCSU
    c = cel()
    u = utasitas(c, c.megbizas())
    assert "pont_kesz" not in u and "vagy ő egyértelműen elköszön vagy letenné: akkor melegen" in u
    assert _TULOLDAL_BUCSU.search("Minden jót!") and _TULOLDAL_BUCSU.search("Bocs, most mennem kell")
    assert not _TULOLDAL_BUCSU.search("Szervusz!")             # a köszönés nem búcsú


# ── a háttér-súgó és a kód kényszerei (12-03, A-hívás #5 után) ──
class HamisClaude:
    """Az Anthropic async kliens helyett: `messages.create` a megadott JSON-okat adja sorban."""
    def __init__(self, valaszok, hiba=None):
        self.valaszok, self.hiba, self.kerdesek = list(valaszok), hiba, []
        self.messages = self

    async def create(self, **kw):
        from types import SimpleNamespace
        self.kerdesek.append(kw)
        if self.hiba:
            raise self.hiba
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.valaszok.pop(0)))])


async def test_sugo_allapot_es_tanacs():
    from hanghivas.sugo import Sugo
    k = HamisClaude([{"kesz": [1], "kovetkezo": 3, "tanacs": "Előbb reagálj arra, amit mondott.", "vege_johet": False}])
    s = Sugo(pontok=["köszönd meg a levelét", "a szomszéd okos", "időpont csütörtökre"], kliens=k)
    await s.kerdez([("ügyintéző", "Halló?"), ("ügynök", "Szia Peti, köszi a leveled!")])
    a = s.allapot_szoveg()
    assert "már elhangzott: köszönd meg a levelét" in a and "Ami még hátravan: a szomszéd okos; időpont csütörtökre" in a
    assert "ez jöhet: időpont csütörtökre" in a and "Előbb reagálj arra, amit mondott." in a
    assert "pont_kesz" not in a and "sorszám" not in a
    kw = k.kerdesek[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert [p["kesz"] for p in s.jelentes()] == [True, False, False]


async def test_sugo_hibaja_nem_allitja_meg_a_hivast():
    from hanghivas.sugo import Sugo
    s = Sugo(pontok=["a"], kliens=HamisClaude([], hiba=RuntimeError("hálózat")))
    s.frissits([("ügyintéző", "Halló")])
    await asyncio.sleep(0.05)
    assert s.hibak == 1 and s.hivasok == 1 and s.allapot_szoveg().startswith("Ami még hátravan: a")


async def test_ugynok_a_sugot_kapja_nem_a_pont_eszkozt():
    from hanghivas.sugo import Sugo
    letrejott = []

    def sugo_gyar(pl, naplo):
        letrejott.append(pl)
        return Sugo(pontok=pl, kliens=HamisClaude([]))
    k, _ = kezelo(valaszok=("Szia Peti, minden jót! [letesz]",))
    k.ugynok_gyar = (lambda c: Ugynok(c, k.b.ugynok, kapcsolat_gyar=lambda m: _hamis(["Szia Peti, minden jót! [letesz]"]),
                                      sugo_gyar=sugo_gyar))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg.\n2. A szomszéd okos."))
    await k.var(h.id, 20)
    e = k.eredmenyek[h.id]
    assert letrejott == [["Köszönd meg.", "A szomszéd okos."]] and e["sugo"] == {"hivasok": 0, "hibak": 0}
    assert [p["kesz"] for p in e["pontok"]] == [False, False]
    munkamenet = k._ugynok[h.id].hivas.kapcs.munkamenet
    assert [t["name"] for t in munkamenet["tools"]] == ["letesz"]                # nincs pont_kesz
    await k.zar()


async def test_bucsu_nelkuli_letetel_elott_elkoszon():
    """12-03, A-hívás #5: „ezt röviden elintézem, és utána lezárjuk a hívást” — és búcsú nélkül letette."""
    valaszok = ["Rendben, ezt elintézem. [letesz]", "Szia Peti, minden jót!"]
    k, _ = kezelo(valaszok=valaszok)
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel())
    await k.var(h.id, 20)
    ugynok = [a["szoveg"] for a in k.eredmenyek[h.id]["atirat"] if a["ki"] == "ügynök"]
    assert ugynok[-1] == "Szia Peti, minden jót!" and h.allapot == Allapot.ENDED
    await k.zar()


async def test_felbeszakadt_nyitomondat_utan_ujra_nyit():
    """12-03, A-hívás #5: a „Halló?” belevágott a nyitómondatba, és a gépi mivolt kimaradt."""
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None, nyito="Szia Peti! Elek gépi asszisztense vagyok.")
    v = er.Valasz(id="r1", letrejott=0.0, szerep="nyito")
    v.levagva, v.atirat = True, "Szia Peti!"
    h.valaszok["r1"], h.szakasz, h.nyito_probak = v, "nyito", 1
    await h._valasz_kesz({"id": "r1", "status": "cancelled"}, 0.0)
    assert h.szakasz == "felvetel" and any("nem hangzott el teljesen" in x for x in h.esemenyek)


def test_csendora_nem_jar_amig_a_tuloldal_beszel():
    """12-03 (szimulátor): a 8 mp-nél hosszabb túloldali mondat közepén kérdezett rá („Halló, hallasz?”)."""
    ora = er.Ora()
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None, csend_noszogat_s=8.0)
    h.szakasz, h.utolso_tuloldal, h.var_valaszra = "beszelgetes", -100.0, False
    h._utolso_noszogatas, h.kimenet.vege = -100.0, -100.0
    h._tuloldal_beszel = True
    assert h._noszogat_kell() is False
    h._tuloldal_beszel = False
    assert h._noszogat_kell() is True


def test_c_hivas_tanulsagai():
    """12-03, C-hívás: „és hogy hívnak?” (kétszer); érthetetlen mondatra („Tűzsd a mákot be egylit!”) elköszönt és letette."""
    c = cel()
    u = utasitas(c, c.megbizas())
    assert u.startswith("Te Claus vagy, Elek gépi asszisztense") and "Claus vagyok, Elek gépi asszisztense" in u
    assert "kérdezz vissza; erre soha ne köszönj el" in u and "Megismételnéd?" in u
    assert "csak azt írd, ami tényleg elhangzott" in u
    assert "I'm Claus" in nyito_mondat(cel(nyelv="en")) and "You are Claus" in utasitas(cel(nyelv="en"), c.megbizas())


async def test_sugo_szerint_hatralevo_pontnal_nem_teszi_le():
    """A súgó szerint még van hátra: az első letesz-t visszaküldi (visszakérdez/folytat), a második már leteszi."""
    from hanghivas.sugo import Sugo

    def sugo_gyar(pl, naplo):
        s = Sugo(pontok=pl, kliens=HamisClaude([]))
        s.hivasok, s.kesz = 1, {1}                       # a súgó már szólt: az 1. megvolt, a 2. hátravan
        return s
    valaszok = ["Szia Peti, minden jót! [letesz]", "Jaj, várj, ezt nem értettem. Megismételnéd?",
                "Értem, átadom neki. Szia Peti, minden jót! [letesz]"]
    k, _ = kezelo(valaszok=valaszok)
    k.ugynok_gyar = (lambda c: Ugynok(c, k.b.ugynok, kapcsolat_gyar=lambda m: _hamis(valaszok), sugo_gyar=sugo_gyar))
    await k.indit()
    h = await k.start("mock", "Próba Péter", cel(feladat="1. Köszönd meg.\n2. Kérdezd meg, mit üzen."))
    await k.var(h.id, 30)
    e = k.eredmenyek[h.id]
    assert any("letétel visszautasítva (súgó" in x for x in e["esemenyek"]), e["esemenyek"]
    ugynok = [a["szoveg"] for a in e["atirat"] if a["ki"] == "ügynök"]
    assert any("Megismételnéd?" in x for x in ugynok) and h.allapot == Allapot.ENDED
    await k.zar()


async def test_valasz_kozben_a_sugo_var():
    """12-03, C-hívás: a válasz közbeni utasításcsere után ugyanazt kétszer mondta (két hang-item) — a súgó a végén lép be."""
    from hanghivas.sugo import Sugo
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    kapcs = er.HamisKapcsolat(ora)
    sugo = Sugo(pontok=["a"], kliens=None)
    h = er.Hivas(kapcs, c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora, keret=er.Keret(),
                 naplo=lambda s: None, sugo=sugo)
    h.szakasz = "beszelgetes"
    kuldott = []

    async def kuld(x):
        kuldott.append(x)
    h.kapcs.kuld = kuld
    await h._esemeny({"type": "response.created", "response": {"id": "r9"}})
    assert h._general
    await h._sugo_alkalmaz(sugo)
    assert kuldott == [] and h._sugo_fuggo
    await h._valasz_kesz({"id": "r9", "status": "completed"}, 1.0)
    assert [x["type"] for x in kuldott][:1] == ["session.update"] and not h._sugo_fuggo


async def test_ket_hang_item_egy_valaszban_mind_az_atiratba():
    """12-03, C-hívás: „Oké, akkor nézzük…” + „Rendben, mit szeretnél…” egy válaszban — mindkettő elhangzott."""
    import base64 as b64
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None)
    h.szakasz = "beszelgetes"
    hang = b64.b64encode(b"\0" * 960).decode()
    await h._esemeny({"type": "response.created", "response": {"id": "r1"}})
    for item, szoveg in (("i1", "Oké, akkor nézzük."), ("i2", "Mit üzensz Eleknek?")):
        await h._esemeny({"type": "response.output_audio.delta", "response_id": "r1", "item_id": item, "delta": hang})
        await h._esemeny({"type": "response.output_audio_transcript.done", "response_id": "r1", "item_id": item,
                          "transcript": szoveg})
    assert [a["szoveg"] for a in h.atirat if a["ki"] == "ügynök"] == ["Oké, akkor nézzük.", "Mit üzensz Eleknek?"]
    assert h.valaszok["r1"].atirat == "Oké, akkor nézzük. Mit üzensz Eleknek?"


def test_c_hivas_masodik_tanulsagai():
    """12-03, C-hívás #2: háromszor kért bocsánatot és mutatkozott be; a súgó „ne ismételd” tanácsát kimondta („elteszem, és
    nem ismétlem”); a bolti háttérzaj foszlányaira („Itt.”, „Mon.”) újra és újra visszakérdezett; hangosan gondolkodott."""
    from hanghivas.sugo import RENDSZER, Sugo
    c = cel()
    u = utasitas(c, c.megbizas())
    assert "egyszer kérdezel vissza" in u and "háttérzaj" in u and "Nem gondolkodsz hangosan" in u
    assert "soha ne tanácsold, hogy megismételje" in RENDSZER and "tiltás nélkül" in RENDSZER and "háttérzaj" in RENDSZER
    s = Sugo(pontok=["a", "b"])
    s.tanacs = "Kérdezd meg, mit vett a boltban."
    assert "csak kövesd, ne mondd ki" in s.allapot_szoveg()


# ── 12-03, B-hívás: rossz vonal, elfogyott egyenleg, ismétlés ──
_TUNNEL_MINTA = """\
[2026-12-03T16:52:52.405Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,connection,call_id,timestamp_us,current_round_trip_time,available_outgoing_bitrate,requests_sent
[2026-12-03T16:52:52.405Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,audio,recv,ssrc,packets_per_second,packets_lost_pct,bitrate,jitter,audio_energy
[2026-12-03T16:53:03.113Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,connection,0xabc,1,45ms,300000bps,9
[2026-12-03T16:53:03.113Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,audio,recv,2002,14.2,0.0%,25234.4bps,12ms,0.064
[2026-12-03T16:53:13.122Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,connection,0xabc,2,1489ms,277148bps,13
[2026-12-03T16:53:13.122Z INFO  ringrtc::webrtc::stats_observer] ringrtc_stats!,audio,recv,2002,6.1,37.8%,9917.9bps,169ms,0.025
"""


def test_vonalfigyelo_ket_rossz_minta_utan_szol(tmp_path):
    from hanghivas.vonal import VonalFigyelo
    f = VonalFigyelo(mappa=tmp_path, kezdet=0)
    for s in _TUNNEL_MINTA.splitlines():
        f.sor(s)
    assert [m.veszteseg for m in f.mintak] == [0.0, 37.8] and [m.rtt_ms for m in f.mintak] == [45.0, 1489.0]
    assert not f.rossz()                                    # egy rossz minta még nem elég
    f.sor("x ringrtc_stats!,audio,recv,2002,3.6,56.1%,5765.9bps,236ms,0.019")
    assert f.rossz() and "56%" in f.leiras() and "1.5 s" in f.leiras()


async def test_vonalfigyelo_a_naplot_koveti(tmp_path):
    from hanghivas.vonal import VonalFigyelo
    naplo = tmp_path / "tunnel-20261203-175248-1.log"
    naplo.write_text(_TUNNEL_MINTA, encoding="utf-8")
    jelzesek = []
    f = VonalFigyelo(mappa=tmp_path, kezdet=0, minta_ido=0.01)
    t = asyncio.ensure_future(f.fut(jelzesek.append))
    await asyncio.sleep(0.05)
    assert jelzesek == []
    with open(naplo, "a", encoding="utf-8") as h:
        h.write("x ringrtc_stats!,audio,recv,2002,3.6,56.1%,5765.9bps,236ms,0.019\n")
    await asyncio.sleep(0.05)
    t.cancel()
    assert len(jelzesek) == 1 and "elveszett" in jelzesek[0]


async def test_rossz_vonalnal_egyszer_elkoszon_es_leteszi():
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None)
    h.szakasz = "beszelgetes"
    kuldott = []

    async def kuld(x):
        kuldott.append(x)
    h.kapcs.kuld = kuld
    await h.rossz_vonal("a túloldal hangjának 56%-a elveszett")
    await h.rossz_vonal("még egyszer")                       # csak egyszer
    keresek = [x for x in kuldott if x["type"] == "response.create"]
    assert len(keresek) == 1 and keresek[0]["response"]["metadata"] == {"szerep": "bucsu_kotelezo"}
    assert "nagyon rossz a vonal" in keresek[0]["response"]["instructions"]
    assert h._bucsu_utan_letesz.startswith("rossz a vonal")
    h.valaszok["r1"] = er.Valasz(id="r1", letrejott=0.0, szerep="bucsu_kotelezo")
    await h._valasz_kesz({"id": "r1", "status": "completed"}, 1.0)
    assert h.letesz_ok.startswith("rossz a vonal")            # a búcsú után a kód leteszi


async def test_valasz_kozben_a_rossz_vonal_a_vegen_jon():
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None)
    h.szakasz = "beszelgetes"
    kuldott = []

    async def kuld(x):
        kuldott.append(x)
    h.kapcs.kuld = kuld
    await h._esemeny({"type": "response.created", "response": {"id": "r1"}})
    await h.rossz_vonal("a késés 5.7 s")
    assert not [x for x in kuldott if x["type"] == "response.create"]
    await h._valasz_kesz({"id": "r1", "status": "completed"}, 1.0)
    assert [x["response"]["metadata"]["szerep"] for x in kuldott if x["type"] == "response.create"] == ["bucsu_kotelezo"]


async def test_elfogyott_egyenlegnel_azonnal_leteszi():
    """12-03, B-hívás #5: credit_balance_exhausted — az ügynök néma maradt, a túloldal csendet hallott."""
    ora = er.Ora(GYORS)
    b = UgynokBeallitas().realtime()
    c = cel()
    h = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                 keret=er.Keret(), naplo=lambda s: None)
    h.szakasz = "beszelgetes"
    await h._esemeny({"type": "conversation.item.input_audio_transcription.failed",
                      "error": {"code": "credit_balance_exhausted"}})
    assert h.vege.is_set() and "credit_balance_exhausted" in h.vege_ok
    h2 = er.Hivas(er.HamisKapcsolat(ora), c.megbizas(), b, CsendForras(), er.VirtualisKimenet(ora, b), ora=ora,
                  keret=er.Keret(), naplo=lambda s: None)
    h2.szakasz = "beszelgetes"
    for rid in ("a", "b"):
        h2.valaszok[rid] = er.Valasz(id=rid, letrejott=0.0)
        await h2._valasz_kesz({"id": rid, "status": "failed", "status_details": {"type": "failed"}}, 1.0)
    assert h2.vege.is_set() and "két válasz egymás után hibás" in h2.vege_ok


def test_ugyanazt_legfeljebb_ketszer_kerdezi():
    from hanghivas.sugo import RENDSZER
    c = cel()
    assert "legfeljebb kétszer teszed fel" in utasitas(c, c.megbizas())
    assert "kétszer felvetett" in RENDSZER


def test_vonalfigyelo_csak_signal_hivasnal():
    from hanghivas.allapot import HivasAdat
    k, _ = kezelo()
    assert k._vonalfigyelo(HivasAdat(szolgaltato="mock", irany="ki"), None) is None
    assert UgynokBeallitas().vonal_figyelo is True


# a repó tesztjei pytest-asyncio nélkül futnak: az aszinkron tesztek `asyncio.run`-nal (a fixture-ök megmaradnak)
def _szinkron(f):
    import functools

    @functools.wraps(f)
    def w(*a, **k):
        return asyncio.run(asyncio.wait_for(f(*a, **k), timeout=60))
    return w


for _n, _f in list(globals().items()):
    if _n.startswith("test_") and asyncio.iscoroutinefunction(_f):
        globals()[_n] = _szinkron(_f)
