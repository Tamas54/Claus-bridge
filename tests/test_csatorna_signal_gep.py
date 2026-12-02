"""SIGNAL A GÉPRŐL (2026-12-02) — a „signal-gep” csatorna: a Kommandant saját Signalja a laptopon át.

Amit őriznek:
  1. A BEJÖVŐ ÚT csak a gép munkáskulcsával nyílik: kulcs nélkül az `api_kapu` zár, a kabin sütije, a DELPHOI-kulcs és a
     `BRIDGE_MUNKAS_KULCSOK` az úton sem nyit; hibás törzs 400; nem élő csatorna 503 (a gép újrapróbál).
  2. CSAK A GAZDÁTÓL: idegen feladó üzenete nem jut a modellhez; ugyanaz az üzenet kétszer → egy kör.
  3. A KÖR a Kommandant köre: személyes jel (csak Claude) MINDIG, a beállítástól függetlenül; közös előzmény (alap).
  4. A GAZDA-VÁLASZ KIVÉTEL ÁLL: élesítetlen kapuval, `CSATORNA_SIGNALGEP_KULDES=1`-gyel a kör válasza a kimenő sorba
     kerül, a gép felveszi (címzett nélkül), nyugtázza, a szöveg törlődik; a napló újraküldése is a kivételen megy.
  5. A KAPU MARAD minden másra: kapcsoló nélkül a kör sem fut; az értesítés (`kuld`) ezen a csatornán sem megy; más
     címzett, más csatorna nem; a közös értesítő Telegramra esik vissza; a szabály mind a négy feltétele kell.
  6. Az OpenUI szöveges tartaléka erre a csatornára is: nyers Lang nem kerül a sorba.
  7. A kimenő sor: kiadás bérlettel, lejárt bérlet után újra, legfeljebb `MAX_PROBA`-szor; az elavult nem megy ki; a
     hosszú lekérdezés új sorra felébred; az életjel a kabinba kerül.
"""
from __future__ import annotations

import asyncio
import hashlib
import time

import httpx
import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Route

import api_kapu
import csatorna_bekotes as CB
import csatorna_naplo
import csatorna_signal_gep as CSG
import csatornak
import gazda_jelzes as GJ
import llm_kapu
import nyom
import ui_kabin as ui
from openjarvis.channels._stubs import BaseChannel, ChannelStatus

TOKEN = "123456:TESZT-BOT-TOKEN"
MUNKAS = hashlib.sha256(("munkas:" + TOKEN).encode()).hexdigest()
GAZDA = "+36301112222"
IDEGEN = "+36309998888"
FEJ = {"X-Bridge-Key": MUNKAS}


def _run(c):
    return asyncio.run(c)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for k in ("CSATORNAK", "BIZALOM_MOD", "ERTESITES_CSATORNA", "CSATORNA_ELOZMENY", "SZEMELYES_CSATORNAK",
              "DELPHOI_BRIDGE_KEY", "BRIDGE_MUNKAS_KULCSOK", "SIGNALGEP_ELAVUL_ORA"):
        monkeypatch.delenv(k, raising=False)
    for n in ("SIGNALGEP", "WHATSAPP"):
        for v in ("KULDES", "ENGEDETT", "GAZDA", "BOTOK"):
            monkeypatch.delenv(f"CSATORNA_{n}_{v}", raising=False)
    monkeypatch.setitem(ui._DEPS, "bot_token", lambda: TOKEN)
    import pgtar
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    CSG.beallit_tar(CSG.MemKimeno())
    CSG.ELETJEL["utolso"] = None
    CB.beallit_kozpont(None, None)
    tg_elotte = dict(CB._TG)
    yield
    CB._TG.clear()
    CB._TG.update(tg_elotte)
    CB.beallit_kozpont(None, None)
    CSG.beallit_tar(None)
    CSG.ELETJEL["utolso"] = None


def _gazda(monkeypatch, *, kuldes: bool = True):
    monkeypatch.setenv("CSATORNA_SIGNALGEP_ENGEDETT", GAZDA)
    if kuldes:
        monkeypatch.setenv("CSATORNA_SIGNALGEP_KULDES", "1")


def _kozpont(agy=None):
    """A valódi kapuval (`csatorna_bekotes.kuldhet`; a bizalmi kapu árnyékban, ahogy ma élesben)."""
    kerdesek = []

    async def alap(szoveg, beszelgetes, csatorna):
        kerdesek.append((szoveg, beszelgetes, csatorna))
        return f"FELDWEBEL\n\nválasz: {szoveg.split(chr(10))[0]}"
    kp = csatornak.Kozpont(agy or alap, kuldhet=CB.kuldhet, sajat_nyom=False, naplo=csatorna_naplo.MemNaplo())
    kp.felvesz(CSG.NEV, CSG.SignalGepCsatorna())
    kp.kerdesek = kerdesek
    CB.beallit_kozpont(kp, None)
    return kp


def _app():
    return Starlette(routes=[Route(u, fn, methods=m) for u, m, fn in CB.UTAK],
                     middleware=[Middleware(api_kapu.ApiKapuMiddleware)])


async def _keres(method, path, *, varj=0.05, **kw):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=("8.8.8.8", 5)),
                                 base_url="https://t") as c:
        r = await c.request(method, path, **kw)
    await asyncio.sleep(varj)                       # a háttérbe adott kör lefut
    return r


def _be(szoveg="Mi a helyzet a forinttal?", uid="1733140000000", felado=GAZDA):
    return {"id": uid, "szoveg": szoveg, "felado": felado}


# ══ 1. A BEJÖVŐ ÚT: csak a gép munkáskulcsával ════════════════════════════════════════════════════════════════════

def test_a_bejovo_ut_csak_a_gep_munkaskulcsaval_nyilik(monkeypatch):
    _gazda(monkeypatch)
    monkeypatch.setenv("DELPHOI_BRIDGE_KEY", "delphoi-kulcs-1234567890")
    monkeypatch.setenv("BRIDGE_MUNKAS_KULCSOK", "masik-munkas-kulcs-123456")

    def ki(r):          # ki zárt: az api_kapu („nincs_munkamenet”) vagy maga az út (a gép kulcsa kell)
        return r.status_code, "kapu" if r.json().get("kod") == "nincs_munkamenet" else "ut"

    async def menet():
        kp = _kozpont()
        kodok = [ki(await _keres("POST", CSG.UT_BE, json=_be())),
                 ki(await _keres("POST", CSG.UT_BE, json=_be(), headers={"X-Bridge-Key": "delphoi-kulcs-1234567890"})),
                 ki(await _keres("POST", CSG.UT_BE, json=_be(),
                                 headers={"Authorization": "Bearer masik-munkas-kulcs-123456"}))]
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=("8.8.8.8", 5)), base_url="https://t")
        c.cookies.set(ui.SUTI_NEV, ui.suti_ertek(ui.kulcs(TOKEN)))
        async with c:
            kodok.append(ki(await c.post(CSG.UT_BE, json=_be())))                                   # a kabin sütije
            kodok.append(ki(await c.get(CSG.UT_KI)))
        kodok.append(ki(await _keres("GET", CSG.UT_KI, headers={"X-Bridge-Key": "delphoi-kulcs-1234567890"})))
        kodok.append(ki(await _keres("POST", CSG.UT_NYUGTA, json={"id": 1, "ok": True})))
        return kp, kodok
    kp, kodok = _run(menet())
    assert kodok == [(401, "kapu"), (401, "ut"), (401, "ut"), (401, "ut"), (401, "ut"), (401, "ut"), (401, "kapu")]
    assert kp.kerdesek == [] and kp.korok == 0 and CSG.ELETJEL["utolso"] is None
    assert api_kapu.vedett_e(CSG.UT_BE) and api_kapu.vedett_e(CSG.UT_KI) and api_kapu.vedett_e(CSG.UT_NYUGTA)


def test_hibas_torzs_400_es_nem_elo_csatorna_503(monkeypatch):
    _gazda(monkeypatch)

    async def menet():
        nem_el = await _keres("POST", CSG.UT_BE, json=_be(), headers=FEJ)                           # nincs központ
        _kozpont()
        rossz = [(await _keres("POST", CSG.UT_BE, json=b, headers=FEJ)).status_code for b in (
            {"id": "abc", "szoveg": "x", "felado": GAZDA}, {"id": "1", "szoveg": "", "felado": GAZDA},
            {"id": "1", "szoveg": "x"}, {"id": "1", "szoveg": 5, "felado": GAZDA})]
        return nem_el, rossz
    nem_el, rossz = _run(menet())
    assert nem_el.status_code == 503 and "CSATORNAK" in nem_el.json()["hiba"]
    assert rossz == [400, 400, 400, 400]


# ══ 2–4. A KÖR ÉS A GAZDA-VÁLASZ ═════════════════════════════════════════════════════════════════════════════════

def test_a_kor_a_kapu_elesitese_nelkul_fut_es_a_valasz_a_sorba_kerul_a_gep_felveszi(monkeypatch):
    _gazda(monkeypatch)
    monkeypatch.setenv("SZEMELYES_CSATORNAK", "")            # a beállítás sem veheti ki: a Signal MINDIG személyes

    async def menet():
        kp = _kozpont()
        assert not CB.kuldhet(CSG.NEV)                                       # a bizalmi kapu zárva (árnyék)
        r = await _keres("POST", CSG.UT_BE, json=_be(), headers=FEJ)
        ki = await _keres("GET", f"{CSG.UT_KI}?varj=0", headers=FEJ)
        uzenetek = ki.json()["uzenetek"]
        ny = await _keres("POST", CSG.UT_NYUGTA, json={"id": uzenetek[0]["id"], "ok": True, "signal_ts": 99},
                          headers=FEJ)
        ujra = await _keres("GET", f"{CSG.UT_KI}?varj=0", headers=FEJ)
        return kp, r, uzenetek, ny, ujra
    kp, r, uzenetek, ny, ujra = _run(menet())
    assert r.status_code == 200 and r.json()["atadva"] is True
    assert len(kp.kerdesek) == 1
    szoveg, beszelgetes, csatorna = kp.kerdesek[0]
    assert szoveg.startswith("Mi a helyzet a forinttal?") and llm_kapu.SZEMELYES_JEL in szoveg
    assert (beszelgetes, csatorna) == (f"signal-gep:{GAZDA}", "signal-gep")
    assert uzenetek == [{"id": 1, "szoveg": "FELDWEBEL\n\nválasz: Mi a helyzet a forinttal?",
                         "valasz_erre": "1733140000000"}]                    # a címzett NEM megy ki: a gép rögzíti
    assert ny.json() == {"ok": True, "talalt": True} and ujra.json()["uzenetek"] == []
    s = CSG.tar().sor(1)
    assert s["allapot"] == "kezbesitve" and s["szoveg"] == "" and s["signal_ts"] == 99    # a szöveg nem marad
    assert kp.nem_eles == 0 and kp.korok == 1


def test_csak_a_gazdatol_es_egyszer(monkeypatch):
    _gazda(monkeypatch)

    async def menet():
        kp = _kozpont()
        await _keres("POST", CSG.UT_BE, json=_be(felado=IDEGEN, uid="5"), headers=FEJ)
        await _keres("POST", CSG.UT_BE, json=_be(uid="6"), headers=FEJ)
        await _keres("POST", CSG.UT_BE, json=_be(uid="6"), headers=FEJ)       # a gép újrapróbált: ugyanaz
        return kp
    kp = _run(menet())
    assert kp.eldobva == 1 and len(kp.kerdesek) == 1 and kp.korok == 1
    assert CSG.tar().allapot()["kimeno"] == {"var": 1}


def test_kapcsolo_nelkul_a_kor_sem_fut_es_semmi_nem_kerul_a_sorba(monkeypatch):
    _gazda(monkeypatch, kuldes=False)

    async def menet():
        kp = _kozpont()
        r = await _keres("POST", CSG.UT_BE, json=_be(), headers=FEJ)
        return kp, r
    kp, r = _run(menet())
    assert r.status_code == 200 and kp.kerdesek == [] and kp.nem_eles == 1
    assert CSG.tar().allapot()["kimeno"] == {}


def test_a_kivetel_csak_a_kor_valaszara_szol_minden_mas_a_kapura_var(monkeypatch):
    _gazda(monkeypatch)
    tg = []

    async def telegram(t):
        tg.append(t)
    CB.beallit(telegram=telegram, telegram_szigoru=telegram)

    async def menet():
        kp = _kozpont()
        ertesites = await kp.kuld(CSG.NEV, GAZDA, "Reggeli helyzet: …")                 # nem a kör válasza
        mas_cimzett = await kp.kuld_naplozva(CSG.NEV, IDEGEN, "titok", valasz_erre="1", beszelgetes="x")
        monkeypatch.setenv("ERTESITES_CSATORNA", CSG.NEV)
        hova = await CB.ertesit("<b>NOTRUF</b> teszt")
        return kp, ertesites, mas_cimzett, hova
    kp, ertesites, mas_cimzett, hova = _run(menet())
    assert ertesites is False and mas_cimzett is False and hova == "telegram" and tg == ["<b>NOTRUF</b> teszt"]
    assert CSG.tar().allapot()["kimeno"] == {}
    # a csatorna maga is csak a gazdának tesz a sorba
    assert CSG.SignalGepCsatorna().send(IDEGEN, "x") is False and CSG.tar().allapot()["kimeno"] == {}


def test_mas_csatornan_nincs_kivetel(monkeypatch):
    _gazda(monkeypatch)
    monkeypatch.setenv("CSATORNA_WHATSAPP_ENGEDETT", GAZDA)
    monkeypatch.setenv("CSATORNA_WHATSAPP_KULDES", "1")

    class Hamis(BaseChannel):
        channel_id = "whatsapp"

        def __init__(self):
            self.kuldve = []

        def connect(self): ...
        def disconnect(self): ...
        def status(self): return ChannelStatus.CONNECTED
        def list_channels(self): return []
        def on_message(self, handler): ...

        def send(self, channel, content, *, conversation_id="", metadata=None):
            self.kuldve.append(content)
            return True

    async def menet():
        kp = _kozpont()
        kp.felvesz("whatsapp", Hamis())
        v = await kp.bejovo_webhook("whatsapp", GAZDA, "szia", uzenet_id="w1")
        k = await kp.kuld_naplozva("whatsapp", GAZDA, "válasz", valasz_erre="w1", beszelgetes="whatsapp:x")
        return kp, v, k
    kp, v, k = _run(menet())
    assert v is None and k is False and kp.nem_eles == 1 and kp.csatornak["whatsapp"].kuldve == []


def test_a_szabaly_mind_a_negy_feltetele_kell(monkeypatch):
    assert GJ.valasz_szabad(CSG.NEV, GAZDA, kor_valasz=True) == (False, "a signal-gep kapcsolója ki "
                                                                         "(CSATORNA_SIGNALGEP_KULDES)")
    monkeypatch.setenv("CSATORNA_SIGNALGEP_KULDES", "1")
    assert GJ.valasz_szabad(CSG.NEV, GAZDA, kor_valasz=True) == (False, "nincs gazda (üres engedélylista)")
    monkeypatch.setenv("CSATORNA_SIGNALGEP_ENGEDETT", GAZDA)
    assert GJ.valasz_szabad(CSG.NEV, GAZDA, kor_valasz=True) == (True, "")
    assert not GJ.valasz_szabad(CSG.NEV, IDEGEN, kor_valasz=True)[0]
    assert not GJ.valasz_szabad(CSG.NEV, GAZDA, kor_valasz=False)[0]
    assert not GJ.valasz_szabad(CSG.NEV, GAZDA, kor_valasz="igen")[0]           # csak a valódi True
    for mas in ("signal", "ntfy", "whatsapp", "email", "signalgep", "SIGNAL-GEP"):
        monkeypatch.setenv(f"CSATORNA_{csatornak.env_nev(mas)}_KULDES", "1")
        monkeypatch.setenv(f"CSATORNA_{csatornak.env_nev(mas)}_ENGEDETT", GAZDA)
        assert not GJ.valasz_szabad(mas, GAZDA, kor_valasz=True)[0], mas
    assert csatornak.env_nev("signal-gep") == "SIGNALGEP" and csatornak.env_nev("whatsapp_baileys") == "WHATSAPP_BAILEYS"
    assert CB.kuldes_valtozo(CSG.NEV) == "CSATORNA_SIGNALGEP_KULDES" and CB.gazda(CSG.NEV) == GAZDA


def test_elesitett_kapuval_a_rendes_ut_megy(monkeypatch):
    _gazda(monkeypatch)
    monkeypatch.setenv("BIZALOM_MOD", "el")

    async def menet():
        kp = _kozpont()
        assert CB.kuldhet(CSG.NEV)
        await _keres("POST", CSG.UT_BE, json=_be(), headers=FEJ)
        ertesites = await kp.kuld(CSG.NEV, GAZDA, "értesítés élesített kapuval")
        return kp, ertesites
    kp, ertesites = _run(menet())
    assert kp.korok == 1 and ertesites is True and CSG.tar().allapot()["kimeno"] == {"var": 2}


def test_a_naplo_ujrakuldese_is_a_kivetelen_megy_kapcsolo_nelkul_nem(monkeypatch):
    _gazda(monkeypatch)

    class Bukos(CSG.MemKimeno):
        bukik = True

        def betesz(self, cimzett, szoveg, valasz_erre=""):
            if self.bukik:
                raise RuntimeError("a sor épp nem írható")
            return super().betesz(cimzett, szoveg, valasz_erre)
    sor = Bukos()
    CSG.beallit_tar(sor)

    async def menet():
        kp = _kozpont()
        await kp.bejovo_webhook(CSG.NEV, GAZDA, "kérdés", uzenet_id="77", metadata={"szemelyes": True})
        assert kp.naplo.nyitott_sorok([CSG.NEV])[0]["allapot"] == "bukott"
        sor.bukik = False
        monkeypatch.delenv("CSATORNA_SIGNALGEP_KULDES")
        nem = await kp.ujrakuld(most=time.time() + 3600)
        monkeypatch.setenv("CSATORNA_SIGNALGEP_KULDES", "1")
        igen = await kp.ujrakuld(most=time.time() + 3600)
        return nem, igen
    nem, igen = _run(menet())
    assert (nem, igen) == (0, 1) and sor.allapot()["kimeno"] == {"var": 1}


def test_kozos_elozmeny_alapbol_kulon_kerheto(monkeypatch):
    import kimenet
    _gazda(monkeypatch)
    chatek = []

    async def kor_fv(szoveg, chat_id, csatorna):
        chatek.append((chat_id, csatorna))
        assert kimenet.elkap("<b>FELDWEBEL</b>\n\nRendben.")

    async def menet():
        kp = _kozpont(CB.asszisztens_gyar(kor_fv, lambda: "42"))
        await kp.bejovo_webhook(CSG.NEV, GAZDA, "első", uzenet_id="1")
        monkeypatch.setenv("CSATORNA_ELOZMENY", "kulon")
        await kp.bejovo_webhook(CSG.NEV, GAZDA, "második", uzenet_id="2")
    _run(menet())
    assert chatek == [("42", CSG.NEV), (f"signal-gep:{GAZDA}", CSG.NEV)]
    assert [s["szoveg"] for s in CSG.tar().kiad()] == ["FELDWEBEL\n\nRendben.", "FELDWEBEL\n\nRendben."]


def test_openui_tartalek_erre_a_csatornara_is(monkeypatch):
    from tests.test_openui import MINTA, _valasz
    _gazda(monkeypatch)

    async def agy(szoveg, beszelgetes, csatorna):
        return _valasz(MINTA)

    async def menet():
        kp = _kozpont(agy)
        await kp.bejovo_webhook(CSG.NEV, GAZDA, "mutasd táblázatban", uzenet_id="3")
    _run(menet())
    kiadott = "".join(s["szoveg"] for s in CSG.tar().kiad())
    assert kiadott and "```" not in kiadott and "openui" not in kiadott and "Hónap" in kiadott


# ══ 7. A KIMENŐ SOR ════════════════════════════════════════════════════════════════════════════════════════════════

def test_kiadas_berlettel_ujra_legfeljebb_max_proba_es_az_elavult_nem_megy(monkeypatch):
    s = CSG.MemKimeno()
    a = s.betesz(GAZDA, "egy", "1")
    t0 = time.time()
    assert [x["id"] for x in s.kiad(t0)] == [a]
    assert s.kiad(t0 + 10) == []                                             # bérlet alatt nem jön újra
    assert s.nyugta(a, False, "signal-cli: hálózati hiba") and s.sor(a)["allapot"] == "kiadva"
    for i in range(1, CSG.MAX_PROBA):
        assert [x["id"] for x in s.kiad(t0 + i * (CSG.KIADVA_LEJAR_MP + 1))] == [a]
    assert s.kiad(t0 + CSG.MAX_PROBA * (CSG.KIADVA_LEJAR_MP + 1)) == []
    assert s.sor(a)["allapot"] == "bukott" and s.sor(a)["szoveg"] == ""
    regi = s.betesz(GAZDA, "régi válasz")
    s._sorok[regi]["letrejott"] -= 25 * 3600
    assert s.kiad() == [] and s.sor(regi)["allapot"] == "lejart" and s.sor(regi)["szoveg"] == ""
    assert not s.nyugta(regi, True) and not s.nyugta(12345, True)


def test_a_hosszu_lekerdezes_uj_sorra_felebred_es_az_eletjel_a_kabinba_kerul(monkeypatch):
    _gazda(monkeypatch)

    async def menet():
        _kozpont()

        async def kesobb():
            await asyncio.sleep(0.4)
            CSG.tar().betesz(GAZDA, "kész a válasz", "9")
        t = asyncio.get_running_loop().create_task(kesobb())
        t0 = time.monotonic()
        r = await _keres("GET", f"{CSG.UT_KI}?varj=10", headers=FEJ, varj=0)
        await t
        return r, time.monotonic() - t0
    r, eltelt = _run(menet())
    assert r.status_code == 200 and [u["szoveg"] for u in r.json()["uzenetek"]] == ["kész a válasz"]
    assert eltelt < 3 and CSG.gep_figyel()
    sor = next(x for x in CB.kabin_allapot()["lista"] if x["nev"] == CSG.NEV)
    assert "a gép: figyel" in sor["kuldes"] and "Megjegyzés magamnak" in sor["kuldes"]


def test_a_kabin_kimondja_mi_kell_es_hogy_a_gep_nem_figyel(monkeypatch):
    sor = next(x for x in CB.kabin_allapot()["lista"] if x["nev"] == CSG.NEV)
    assert sor["allapot"] == "nincs kérve" and sor["illeszto"] == "signal-cli a gépen" and "nem kell" in sor["hook"]
    assert {h["valtozo"] for h in sor["hianyzik"]} == {"CSATORNA_SIGNALGEP_ENGEDETT"}
    assert "a gép: nem figyel" in sor["kuldes"] and "kapu nélkül is, CSATORNA_SIGNALGEP_KULDES): ki" in sor["kuldes"]
    _gazda(monkeypatch)
    sor = next(x for x in CB.kabin_allapot()["lista"] if x["nev"] == CSG.NEV)
    assert sor["hianyzik"] == [] and "bejövő" not in sor["bejovo"] and sor["bejovo"].startswith("nyitva")
    assert "KULDES): be" in sor["kuldes"] and GAZDA not in str(sor)              # a szám nem kerül a kártyára


def test_a_bridge_inditas_a_csatornat_a_signalgep_osztallyal_hozza_letre(monkeypatch):
    monkeypatch.setenv("CSATORNAK", "signal-gep")
    assert CB.nevek() == ["signal-gep"]

    async def menet():
        kp = CB.uj_kozpont(lambda *a: None)
        return await kp.indit_async(CB.nevek(), osztalyok=CB._osztalyok()), kp
    allapot, kp = _run(menet())
    assert allapot["elo"] == {"signal-gep": ("connected", "bejövő ZÁRVA (nincs engedélylista)")}
    assert isinstance(kp.csatornak["signal-gep"], CSG.SignalGepCsatorna)


# ══ 8. POSTGRES (eldobható konténeren: CSATORNA_TESZT_DSN) ═══════════════════════════════════════════════════════

PG = pytest.mark.skipif(not __import__("os").environ.get("CSATORNA_TESZT_DSN"),
                        reason="CSATORNA_TESZT_DSN nincs (eldobható PG)")


@PG
def test_pg_kimeno_sor_kiadas_berlet_nyugta_ket_kiado_egyszer(monkeypatch):
    import os
    import threading
    import pgtar
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["CSATORNA_TESZT_DSN"])
    CSG.beallit_tar(None)
    s = CSG.tar()
    assert isinstance(s, CSG.PgKimeno) and s.tartos
    s.allapot()                                                  # a tábla a pgtar.sema-val magától létrejön
    with pgtar.kapcsolat() as k:
        k.execute("DELETE FROM signal_gep_kimeno")
    ids = [s.betesz(GAZDA, f"válasz {i}", str(i)) for i in range(6)]
    # két párhuzamos kiadó (két lekérdezés egyszerre): minden sor pontosan egyszer jön ki
    kapott: list[list[dict]] = []
    sz = [threading.Thread(target=lambda: kapott.append(s.kiad())) for _ in range(2)]
    [t.start() for t in sz]
    [t.join() for t in sz]
    egyben = sorted(x["id"] for adag in kapott for x in adag)
    assert egyben == ids and s.kiad() == []
    assert s.nyugta(ids[0], True, signal_ts=123) and s.sor(ids[0])["szoveg"] == ""
    assert s.nyugta(ids[1], False, "hálózati hiba") and s.sor(ids[1])["allapot"] == "kiadva"
    with pgtar.kapcsolat() as k:             # a bérlet lejárt: újra kiadható, a próbaszám nő
        k.execute("UPDATE signal_gep_kimeno SET kiadva = kiadva - interval '1 hour' WHERE id = %s", [ids[1]])
        k.execute("UPDATE signal_gep_kimeno SET letrejott = now() - interval '2 days' WHERE id = %s", [ids[2]])
    ujra = s.kiad()
    assert [x["id"] for x in ujra] == [ids[1]] and s.sor(ids[1])["probak"] == 2
    assert s.sor(ids[2])["allapot"] == "lejart" and s.sor(ids[2])["szoveg"] == ""
    assert s.allapot()["kimeno"] == {"kezbesitve": 1, "kiadva": 4, "lejart": 1}
