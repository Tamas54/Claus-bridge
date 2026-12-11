"""Viber és WhatsApp hívás-szolgáltató: őszinte képességek, őszinte hibák, dobásmentes és titoktartó diagnózis.

A két szolgáltató ma semmilyen hívásműveletet nem tud (hanghivas/SZOLGALTATOK.md). A tesztek azt őrzik, hogy ezt
ki is mondják: a képesség `False`, a művelet `NemTamogatott` nem üres okkal, a diagnózis hiányzó eszköznél és
időtúllépésnél sem dob, programot nem indít, és a Cloud API titkának értéke soha nem jelenik meg a kimenetben.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess

import pytest

from hanghivas.allapot import NemTamogatott
from hanghivas.szolgaltato import Diagnozis, Kepessegek, Szolgaltato
from hanghivas.szolgaltatok import viber as viber_mod
from hanghivas.szolgaltatok import whatsapp as whatsapp_mod
from hanghivas.szolgaltatok.viber import ViberSzolgaltato
from hanghivas.szolgaltatok.whatsapp import WhatsAppSzolgaltato

SZOLGALTATOK = [ViberSzolgaltato, WhatsAppSzolgaltato]

#: a hívásműveletek és a hívásuk (a kontakt-feloldás is ide tartozik)
MUVELETEK = [
    ("hiv", ("+9912345678",)),
    ("fogad", ("hivas-1",)),
    ("elutasit", ("hivas-1",)),
    ("letesz", ("hivas-1",)),
    ("allapot", ("hivas-1",)),
    ("felold", ("Teszt Elek",)),
]

#: a diagnózis ezeket a lekérdező programokat futtathatja — semmi mást (pl. magát a Vibert vagy böngészőt nem)
ENGEDETT_PARANCSOK = {"flatpak", "snap", "busctl", "gdbus", "pgrep", "loginctl"}


def _fut(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------------------------------------------------
# Képességek
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("osztaly", SZOLGALTATOK)
def test_a_kepesseg_oszinte_minden_hivasmuvelet_hamis_es_a_blokkolo_ki_van_mondva(osztaly):
    sz = osztaly()
    assert isinstance(sz, Szolgaltato)
    k = _fut(sz.kepessegek())
    assert isinstance(k, Kepessegek)
    assert k.nev == sz.nev == osztaly.nev
    assert (k.kimeno, k.bejovo, k.letetel, k.allapot_esemeny, k.kontakt_feloldas) == (False,) * 5
    assert k.hang is None                       # nincs hangút, amíg nincs hívás
    assert k.megjegyzes.strip().startswith("Blokkoló:")
    json.dumps(k.jelentes())                    # a parancssor JSON-ként adja tovább


def test_a_nevek_a_szerzodes_szerint():
    assert ViberSzolgaltato.nev == "viber"
    assert WhatsAppSzolgaltato.nev == "whatsapp"


# ---------------------------------------------------------------------------------------------------------------------
# Műveletek: mind NemTamogatott, az okkal
# ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("osztaly", SZOLGALTATOK)
@pytest.mark.parametrize("muvelet,args", MUVELETEK)
def test_minden_hivasmuvelet_nemtamogatott_nem_ures_okkal(osztaly, muvelet, args):
    sz = osztaly()
    with pytest.raises(NemTamogatott) as hiba:
        _fut(getattr(sz, muvelet)(*args))
    assert hiba.value.szolgaltato == sz.nev
    assert hiba.value.muvelet.strip()
    assert hiba.value.ok.strip()
    assert hiba.value.ok == sz.hiany_oka         # a pontos ok, nem általános szöveg
    assert sz.nev in str(hiba.value) and hiba.value.ok in str(hiba.value)


@pytest.mark.parametrize("osztaly", SZOLGALTATOK)
def test_az_ok_a_valodi_blokkolot_nevezi_meg(osztaly):
    ok = osztaly.hiany_oka
    assert ok != Szolgaltato.hiany_oka           # nem az alaposztály általános szövege
    assert "SZOLGALTATOK.md" in ok               # a forrásokhoz vezet
    if osztaly is ViberSzolgaltato:
        assert "API" in ok and "feltétel" in ok
    else:
        assert "Cloud API Calling" in ok and "engedély" in ok


@pytest.mark.parametrize("osztaly", SZOLGALTATOK)
def test_az_esemenyfolyam_ures_es_az_inditas_zaras_nem_dob(osztaly):
    sz = osztaly()

    async def menet():
        await sz.indit()
        esemenyek = [e async for e in sz.esemenyek()]
        await sz.zar()
        return esemenyek

    assert _fut(menet()) == []


# ---------------------------------------------------------------------------------------------------------------------
# Diagnózis: hiányzó eszköz, időtúllépés, OS-hiba — nem dob
# ---------------------------------------------------------------------------------------------------------------------

class _HamisFuttato:
    """A subprocess.run helyén: rögzíti a hívásokat, és a megadott módon bukik."""

    def __init__(self, mod: str):
        self.mod, self.hivasok = mod, []

    def __call__(self, parancs, **kw):
        self.hivasok.append((list(parancs), kw))
        if self.mod == "hianyzik":
            raise FileNotFoundError(2, "No such file or directory", parancs[0])
        if self.mod == "idotullepes":
            raise subprocess.TimeoutExpired(parancs, kw.get("timeout"))
        if self.mod == "oserror":
            raise PermissionError(13, "Permission denied", parancs[0])
        if self.mod == "hibakod":
            return subprocess.CompletedProcess(parancs, 1, stdout="", stderr="error: not installed")
        raise AssertionError(self.mod)


@pytest.fixture
def ures_gep(monkeypatch, tmp_path):
    """Semmi nincs a gépen: nincs program a PATH-on, nincs munkamenet-változó, üres futási könyvtár és home."""
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    for nev in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY", "XDG_SESSION_ID",
                "QT_LINUX_ACCESSIBILITY_ALWAYS_ON"):
        monkeypatch.delenv(nev, raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(viber_mod, "DEB_PROGRAM", tmp_path / "opt" / "viber" / "Viber")
    monkeypatch.setattr(viber_mod, "DEB_DPKG_LISTA", tmp_path / "dpkg" / "viber.list")
    monkeypatch.setattr(viber_mod, "PROFIL_KONYVTAR", tmp_path / "home" / ".ViberPC")
    monkeypatch.setattr(viber_mod, "DESKTOP_KONYVTARAK", (str(tmp_path / "apps"),))
    monkeypatch.setattr(viber_mod, "APPIMAGE_KONYVTARAK", (str(tmp_path / "Downloads"),))
    for _, nevek in whatsapp_mod.CLOUD_API_VALTOZOK:
        for nev in nevek:
            monkeypatch.delenv(nev, raising=False)
    return tmp_path


@pytest.mark.parametrize("osztaly", SZOLGALTATOK)
@pytest.mark.parametrize("mod", ["hianyzik", "idotullepes", "oserror", "hibakod"])
def test_a_diagnozis_hianyzo_eszkoznel_es_idotullepesnel_sem_dob(osztaly, mod, monkeypatch, ures_gep):
    futtato = _HamisFuttato(mod)
    monkeypatch.setattr(subprocess, "run", futtato)

    d = _fut(osztaly().diagnozis())

    assert isinstance(d, Diagnozis) and d.nev == osztaly.nev
    assert d.ellenorzesek, "üres diagnózis nem lehet"
    assert d.rendben is False                    # üres gépen semmi nem lehet rendben
    for mi, ok, reszlet in d.ellenorzesek:
        assert mi.strip() and reszlet.strip(), (mi, reszlet)
    jel = d.jelentes()
    json.dumps(jel, ensure_ascii=False)
    nevek = {e["mi"]: e for e in jel["ellenorzesek"]}
    assert nevek["grafikus munkamenet"]["rendben"] is False
    assert nevek["AT-SPI busz (org.a11y.Bus)"]["rendben"] is False
    assert nevek["PipeWire hangkiszolgáló"]["rendben"] is False
    if osztaly is ViberSzolgaltato:
        assert nevek["Viber asztali kliens"]["rendben"] is False
        assert "nincs telepítve" in nevek["Viber asztali kliens"]["reszlet"]
    szoveg = json.dumps(jel, ensure_ascii=False)
    if mod == "idotullepes":
        assert "időtúllépés" in szoveg
    if mod == "hianyzik":
        assert "nincs a gépen" in szoveg
    # minden külső parancs rövid időkorláttal, és csak engedett lekérdező program fut
    assert futtato.hivasok, "a diagnózis legalább egy lekérdezést futtat"
    for parancs, kw in futtato.hivasok:
        assert parancs[0] in ENGEDETT_PARANCSOK, parancs
        assert 0 < kw.get("timeout", 0) <= 5, (parancs, kw)
        assert kw.get("stdin") is subprocess.DEVNULL


def test_a_busctl_nem_indithat_el_semmit(monkeypatch, ures_gep):
    futtato = _HamisFuttato("hibakod")
    monkeypatch.setattr(subprocess, "run", futtato)
    _fut(ViberSzolgaltato().diagnozis())
    busctl = [p for p, _ in futtato.hivasok if p[0] == "busctl"]
    assert busctl and all("--auto-start=no" in p for p in busctl)


def test_futtat_soha_nem_dob(monkeypatch):
    for mod in ("hianyzik", "idotullepes", "oserror"):
        monkeypatch.setattr(subprocess, "run", _HamisFuttato(mod))
        kod, ki, hiba = viber_mod.futtat(["valami", "--kapcsolo"], idokorlat=0.5)
        assert kod is None and ki == "" and hiba.strip()


def test_a_telepitett_viber_es_a_bekapcsolt_gep_rendben_sorokat_ad(monkeypatch, ures_gep):
    """A pozitív ág is valós: telepített flatpak, Wayland, futó AT-SPI és PipeWire → ezek a sorok rendben."""
    run = ures_gep / "run"
    run.mkdir()
    (run / "pipewire-0").touch()
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("DISPLAY", ":0")

    def hamis(parancs, **kw):
        if parancs[:2] == ["flatpak", "info"]:
            return subprocess.CompletedProcess(parancs, 0, stdout="Viber\n\n          ID: com.viber.Viber\n"
                                                                  "     Version: 29.7.0.15\n", stderr="")
        if parancs[0] == "busctl":
            return subprocess.CompletedProcess(parancs, 0, stdout="b true\n", stderr="")
        if parancs[0] == "pgrep":
            return subprocess.CompletedProcess(parancs, 0, stdout="123\n", stderr="")
        return subprocess.CompletedProcess(parancs, 1, stdout="", stderr="nincs")

    monkeypatch.setattr(subprocess, "run", hamis)
    d = _fut(ViberSzolgaltato().diagnozis()).jelentes()
    sorok = {e["mi"]: e for e in d["ellenorzesek"]}
    assert sorok["Viber asztali kliens"]["rendben"] is True
    assert "29.7.0.15" in sorok["Viber asztali kliens"]["reszlet"]
    assert sorok["grafikus munkamenet"]["rendben"] is True
    assert sorok["grafikus munkamenet"]["reszlet"].startswith("wayland")
    assert sorok["AT-SPI busz (org.a11y.Bus)"]["rendben"] is True
    assert sorok["PipeWire hangkiszolgáló"]["rendben"] is True
    assert sorok["hivatalos hívás-API"]["rendben"] is False      # a telepített kliens sem ad hívás-API-t
    assert d["rendben"] is False


# ---------------------------------------------------------------------------------------------------------------------
# WhatsApp: a titok értéke soha nem jelenik meg
# ---------------------------------------------------------------------------------------------------------------------

TITKOK = {
    "WHATSAPP_CLOUD_ACCESS_TOKEN": "EAAG-titkos-token-ERTEK-8f3a91",
    "WHATSAPP_CLOUD_TOKEN": "masik-token-ERTEK-77b2",
    "WHATSAPP_CLOUD_PHONE_NUMBER_ID": "109876543210987",
    "WHATSAPP_PHONE_NUMBER_ID": "555000111222333",
    "WHATSAPP_CLOUD_APP_SECRET": "appsecret-ERTEK-c0ffee",
    "WHATSAPP_CLOUD_VERIFY_TOKEN": "verify-ERTEK-1234",
}


def test_a_whatsapp_diagnozis_a_titok_erteket_soha_nem_irja_ki(monkeypatch, ures_gep):
    monkeypatch.setattr(subprocess, "run", _HamisFuttato("hibakod"))
    for nev, ertek in TITKOK.items():
        monkeypatch.setenv(nev, ertek)

    d = _fut(WhatsAppSzolgaltato().diagnozis())
    kimenet = json.dumps(d.jelentes(), ensure_ascii=False) + repr(d) + str(d.ellenorzesek)
    for ertek in TITKOK.values():
        assert ertek not in kimenet
        assert ertek[-6:] not in kimenet          # részlet sem (pl. „utolsó jegyek”)
    sorok = {e["mi"]: e for e in d.jelentes()["ellenorzesek"]}
    cloud = {mi: e for mi, e in sorok.items() if mi.startswith("Cloud API:")}
    assert len(cloud) == len(whatsapp_mod.CLOUD_API_VALTOZOK)
    assert all(e["rendben"] and e["reszlet"].startswith("beállítva (WHATSAPP_") for e in cloud.values())


def test_a_whatsapp_diagnozis_a_hianyzo_es_ures_titkot_nem_rendbennek_jelzi(monkeypatch, ures_gep):
    monkeypatch.setattr(subprocess, "run", _HamisFuttato("hianyzik"))
    monkeypatch.setenv("WHATSAPP_CLOUD_ACCESS_TOKEN", "   ")       # üres = nincs
    d = _fut(WhatsAppSzolgaltato().diagnozis()).jelentes()
    cloud = [e for e in d["ellenorzesek"] if e["mi"].startswith("Cloud API:")]
    assert cloud and all(e["rendben"] is False and "nincs beállítva" in e["reszlet"] for e in cloud)
    nevek = {e["mi"]: e for e in d["ellenorzesek"]}
    assert nevek["hivatalos Linux-alkalmazás"]["rendben"] is False
    assert nevek["böngésző a WhatsApp Webhez"]["rendben"] is False   # a which-et kinulláztuk


def test_a_whatsapp_a_rovid_nevet_is_felismeri(monkeypatch, ures_gep):
    monkeypatch.setattr(subprocess, "run", _HamisFuttato("hibakod"))
    monkeypatch.setenv("WHATSAPP_CLOUD_TOKEN", TITKOK["WHATSAPP_CLOUD_TOKEN"])
    d = _fut(WhatsAppSzolgaltato().diagnozis()).jelentes()
    token = next(e for e in d["ellenorzesek"] if e["mi"] == "Cloud API: hozzáférési token")
    assert token == {"mi": "Cloud API: hozzáférési token", "rendben": True,
                     "reszlet": "beállítva (WHATSAPP_CLOUD_TOKEN)"}


def test_a_webrtc_csomag_keresese_nem_importal(monkeypatch, ures_gep):
    import importlib.util as iu
    kert = []
    monkeypatch.setattr(iu, "find_spec", lambda nev, *a: kert.append(nev) or None)
    monkeypatch.setattr(subprocess, "run", _HamisFuttato("hibakod"))
    d = _fut(WhatsAppSzolgaltato().diagnozis()).jelentes()
    assert kert == [whatsapp_mod.WEBRTC_CSOMAG]
    sor = next(e for e in d["ellenorzesek"] if e["mi"] == "WebRTC-verem a Pythonban")
    assert sor["rendben"] is False and "nincs telepítve" in sor["reszlet"]
