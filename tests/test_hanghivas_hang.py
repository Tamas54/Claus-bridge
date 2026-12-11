"""A hangösszekötés (`hanghivas/hang.py`) tesztjei — hálózat és valódi hívás nélkül, a hamis tunnelen, valós időben.

A valós idejű tesztek rövidek (≤ ~5 mp). A PipeWire-tesztek csak élő PipeWire-munkamenetben futnak (`skipif`), és a
gép beállításához nem nyúlnak: ideiglenes, néma csomóponton mérnek, és igazolják, hogy utána semmi nem maradt.
"""
from __future__ import annotations

import asyncio
import os
import statistics
import sys
import time

import numpy as np
import pytest

from hanghivas import hang as H
from hanghivas.allapot import HanghivasHiba
from hanghivas.szolgaltato import HangVeg
from probak import elo_hivas_realtime as er
from probak import helyi_hivas as hh

PW = H.pipewire_elerheto()


def _szinusz(hz: int, f: float, s: float, a: float = 10000.0) -> np.ndarray:
    t = np.arange(int(hz * s)) / hz
    return np.rint(np.sin(2 * np.pi * f * t) * a).astype("<i2")


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if x.size else 0.0


class HamisHivas:
    """A `Hivas` forrás felé mutatott része: ora, b, vege, befejez, hang_be."""

    def __init__(self, b: er.Beallitas | None = None):
        self.ora, self.b = er.Ora(), b or er.Beallitas()
        self.vege = asyncio.Event()
        self.vege_ok = ""
        self.keretek: list[tuple[bytes, float]] = []

    def befejez(self, ok: str) -> None:
        if not self.vege.is_set():
            self.vege_ok = ok
            self.vege.set()

    async def hang_be(self, keret: bytes, *, veg: float) -> None:
        self.keretek.append((keret, veg))


# ══ újramintavételezés ══════════════════════════════════════════════════════════════════════════════════════════

def test_atmintazo_48_24_48_szinusz_korrelacio_es_kerethatar():
    x = _szinusz(48000, 1000, 1.0)
    xb = x.tobytes()
    le, fel = H.Atmintazo(48000, 24000), H.Atmintazo(24000, 48000)
    y24 = b"".join(le.feldolgoz(xb[i:i + 960]) for i in range(0, len(xb), 960))          # 10 ms-os ablakok
    assert len(y24) == len(xb) // 2
    y48b = b"".join(fel.feldolgoz(y24[i:i + 960]) for i in range(0, len(y24), 960))     # 20 ms-os keretek
    assert len(y48b) == len(xb)
    y = np.frombuffer(y48b, dtype="<i2")
    d = round((le.keses_ms + fel.keses_ms) * 48)                                         # állandó késés, mintában
    assert d == 40
    eredeti, vissza = x[200:-d].astype(float), y[200 + d:].astype(float)
    assert np.corrcoef(eredeti, vissza)[0, 1] > 0.99
    assert 0.97 < _rms(vissza) / _rms(eredeti) < 1.03
    # kerethatáron nincs ugrás: a darabolt feldolgozás bitre egyezik az egyben végzettel (páratlan darabbal is)
    assert H.Atmintazo(48000, 24000).feldolgoz(xb) == y24
    a = H.Atmintazo(48000, 24000)
    assert b"".join(a.feldolgoz(xb[i:i + 333]) for i in range(0, len(xb), 333)) == y24
    assert H.Atmintazo(24000, 48000).feldolgoz(y24) == y48b
    # és a lépésköz a határokon sem nagyobb, mint egy tiszta szinusznál bárhol
    hatarok = np.arange(960, len(y) - 1, 960)
    max_lepes = 2 * np.pi * 1000 / 48000 * 10000
    assert np.abs(np.diff(y.astype(int)))[hatarok - 1].max() <= max_lepes * 1.05


@pytest.mark.parametrize("be,ki", [(48000, 24000), (24000, 48000), (48000, 8000), (8000, 48000), (44100, 48000)])
def test_atmintazo_altalanos_arany(be, ki):
    x = _szinusz(be, 440, 0.5)
    a = H.Atmintazo(be, ki)
    xb = x.tobytes()
    darab = be // 100 * 2
    y = np.frombuffer(b"".join(a.feldolgoz(xb[i:i + darab]) for i in range(0, len(xb), darab)), dtype="<i2")
    assert abs(len(y) - len(x) * ki / be) <= 1
    t = np.arange(len(y)) / ki - a.keses_ms / 1000
    ref = np.sin(2 * np.pi * 440 * t) * 10000
    kihagy = ki // 50                                                                    # 20 ms bemelegedés
    assert np.corrcoef(ref[kihagy:], y[kihagy:].astype(float))[0, 1] > 0.99


# ══ hamis tunnel + PipeHang ═════════════════════════════════════════════════════════════════════════════════════

def test_pipehang_visszhang_korut_sorrend_es_szam():
    N = 40
    irva: dict[int, float] = {}
    kapott: list[tuple[int, float]] = []

    async def fut():
        async with H.HamisTunnel(visszhang_ms=50) as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)

            async def iro():
                t0 = time.monotonic()
                for k in range(N):
                    irva[k] = time.monotonic()
                    assert await cso.ir(np.full(480, 100 + k, dtype="<i2").tobytes())
                    await asyncio.sleep(max(0.0, t0 + (k + 1) * 0.01 - time.monotonic()))

            feladat = asyncio.ensure_future(iro())
            hatar = time.monotonic() + 1.5
            while time.monotonic() < hatar and len(kapott) < N:
                ablak = await asyncio.wait_for(cso.olvas(), 1.0)
                v = np.frombuffer(ablak, dtype="<i2")
                if v.any():
                    assert (v == v[0]).all(), "az ablak nem ép"
                    kapott.append((int(v[0]) - 100, time.monotonic()))
            await feladat
            m = cso.meres()
            cso.zar()
            return m, t.meres()

    m, tm = asyncio.run(fut())
    assert [k for k, _ in kapott] == list(range(N)), "a keretek sorrendje vagy száma sérült"
    korut = statistics.median((t - irva[k]) * 1000 for k, t in kapott)
    assert 45 <= korut <= 90, korut
    assert m["keretek_ki"] == N and m["eldobott_be"] == 0 and m["eldobott_ki"] == 0
    assert tm["eldobott_be_ms"] == 0 and tm["eldobott_ki_ms"] == 0


def test_pipehang_var_a_socketre_es_idokorlat():
    async def fut():
        async with H.HamisTunnel(kesleltetes_s=0.3) as t:          # a socket csak 0,3 mp múlva jelenik meg
            cso = H.PipeHang()
            t0 = time.monotonic()
            await cso.nyit(t.ut, 2.0)
            varakozas = time.monotonic() - t0
            assert await cso.olvas() is not None
            cso.zar()
        with pytest.raises(H.HangHiba, match="nem nyílt meg"):
            await H.PipeHang().nyit("/nincs/ilyen/claus.sock", 0.2)
        return varakozas

    assert asyncio.run(fut()) >= 0.25


def test_hamis_tunnel_async_eletciklus_a_mocknak():
    async def fut():
        t = H.HamisTunnel()
        assert await t.indit() is t
        letezett = os.path.exists(t.ut)
        await t.zar()
        await t.zar()                                              # többször is biztonságos
        return letezett, os.path.exists(t.ut)

    assert asyncio.run(fut()) == (True, False)


# ══ SocketKimenet ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_socket_kimenet_elony_torol_es_lejatszott_ms():
    async def fut():
        async with H.HamisTunnel() as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)
            k = H.SocketKimenet(cso, er.Ora(), er.Beallitas())
            await k.indit()
            k.fogad("i1", _szinusz(24000, 1000, 1.0, 8000).tobytes())
            assert k.szol()
            await asyncio.sleep(0.3)
            kozben = k.lejatszva_ms()
            t_torol = time.monotonic()
            ms = k.torol()
            await asyncio.sleep(0.2)
            szol_utana = k.szol()
            k.zar()
            cso.zar()
        return t, k, ms, kozben, t_torol, szol_utana

    t, k, ms, kozben, t_torol, szol_utana = asyncio.run(fut())
    m, tm = k.meres(), t.meres()
    assert not szol_utana
    assert m["max_elony_ms"] <= 41                      # soha nem ír 40 ms-nál többel előre
    assert tm["felvetel_max_ms"] <= 50                  # a tunnel puffere messze a 80 ms-os csúcs alatt
    assert tm["eldobott_be_ms"] == 0
    assert m["torlesek"][0]["keret_utana"] == 0         # a torol() után a levágott itemből egy keret sem megy ki
    _, bejovo, idok = t.pillanatkep()
    ablakok = bejovo[:len(idok) * 480].reshape(-1, 480)
    hangos = [j for j in range(len(ablakok)) if _rms(ablakok[j]) > 300]
    elotte = sum(1 for j in hangos if idok[j] <= t_torol) * 10
    utana = [j for j in hangos if idok[j] > t_torol]
    assert len(utana) <= 5                              # a vonalban ülő előny (≤ 40 ms) + egy tick fázisa
    assert abs(ms - elotte) <= 20, (ms, elotte)         # a lejátszott ms = amit a túloldal ténylegesen hallott
    assert 250 <= ms <= 310 and abs(ms - kozben) <= 15


@pytest.mark.parametrize("vonal_var_s", [3.0, 0.0])
def test_socket_kimenet_megvarja_hogy_a_tunnel_eljen(vonal_var_s):
    """A tunnel a socketet már kötötte, de a hangeszköze csak 0,3 mp múlva fogad: a nyitómondat eleje nem veszhet el.
    (vonal_var_s=0: az ellenpróba — várakozás nélkül a tunnel az elfogadáskor eldobja a felgyűlt hang elejét.)"""
    async def fut():
        async with H.HamisTunnel(elfogad_s=0.3) as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)
            k = H.SocketKimenet(cso, er.Ora(), er.Beallitas(), vonal_var_s=vonal_var_s)
            await k.indit()
            k.fogad("nyito", _szinusz(24000, 1000, 0.5, 8000).tobytes())
            await asyncio.sleep(1.2)
            k.zar()
            cso.zar()
        return k.meres(), t

    m, t = asyncio.run(fut())
    _, bejovo, idok = t.pillanatkep()
    ablakok = bejovo[:len(idok) * 480].reshape(-1, 480)
    hallott_ms = sum(_rms(a) > 300 for a in ablakok) * 10
    if vonal_var_s:
        assert m["vonalra_vart_ms"] >= 250
        assert t.meres()["eldobott_be_ms"] == 0 and abs(hallott_ms - 500) <= 20
    else:
        assert t.meres()["eldobott_be_ms"] >= 150 and hallott_ms <= 350


def test_socket_kimenet_alulfutas_kenyszeritett_akadassal():
    async def fut():
        async with H.HamisTunnel() as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)
            k = H.SocketKimenet(cso, er.Ora(), er.Beallitas())
            await k.indit()
            k.fogad("i1", _szinusz(24000, 1000, 0.6, 8000).tobytes())
            await asyncio.sleep(0.15)
            time.sleep(0.08)                            # az eseményciklus megakad: az ütemező elkésik
            await asyncio.sleep(0.15)
            k.zar()
            cso.zar()
        return k.meres(), t.meres()

    m, tm = asyncio.run(fut())
    assert m["alulfutas"] >= 1
    assert tm["eldobott_be_ms"] == 0                    # az elkésés után sem ír a csúcs fölé (nincs felzárkózó löket)


# ══ SocketForras ════════════════════════════════════════════════════════════════════════════════════════════════

def test_socket_forras_24khz_20ms_keretek_es_a_vonal_bezarulasa():
    async def fut():
        async with H.HamisTunnel(hang=_szinusz(48000, 1000, 0.5).tobytes(), vege_s=0.8) as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)
            h = HamisHivas()
            await asyncio.wait_for(H.SocketForras(cso).fut(h), 3.0)
            cso.zar()
            return h

    h = asyncio.run(fut())
    assert h.vege_ok == "a vonal bezárult"
    assert 38 <= len(h.keretek) <= 41
    assert all(len(k) == 960 for k, _ in h.keretek)     # 20 ms 24 kHz-en, s16le
    vegek = [v for _, v in h.keretek]
    assert all(b >= a for a, b in zip(vegek, vegek[1:]))
    pcm = np.frombuffer(b"".join(k for k, _ in h.keretek[2:22]), dtype="<i2").astype(float)
    spektrum = np.abs(np.fft.rfft(pcm))
    assert abs(np.argmax(spektrum) * 24000 / len(pcm) - 1000) < 5


# ══ alulfutás és eldobás a csőben ═══════════════════════════════════════════════════════════════════════════════

def test_pipehang_alulfutas_tunnel_akadasnal():
    async def fut():
        async with H.HamisTunnel() as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)

            async def olvaso():
                while await cso.olvas() is not None:
                    pass

            f = asyncio.ensure_future(olvaso())
            await asyncio.sleep(0.2)
            alap = cso.meres()["alulfutas"]
            t.akadas(80)
            await asyncio.sleep(0.3)
            m = cso.meres()
            cso.zar()
            await asyncio.wait_for(f, 1.0)
            return alap, m, t.meres()

    alap, m, tm = asyncio.run(fut())
    assert alap == 0
    assert m["alulfutas"] >= 1 and m["legnagyobb_res_ms"] >= 70
    assert tm["lemaradas"] >= 1


def test_pipehang_eldob_ha_nem_olvasunk_es_a_tunnel_eldob_ha_tul_elore_irunk():
    async def fut():
        async with H.HamisTunnel() as t:
            cso = H.PipeHang(max_puffer_ms=50)
            await cso.nyit(t.ut, 2.0)
            await asyncio.sleep(0.3)                    # nem olvasunk: a puffer nem nőhet 50 ms fölé
            m = cso.meres()
            for _ in range(20):                         # 200 ms egyszerre: a tunnel 80 ms fölött az elejét dobja
                await cso.ir(np.full(480, 1000, dtype="<i2").tobytes())
            await asyncio.sleep(0.1)
            cso.zar()
        return m, t.meres()

    m, tm = asyncio.run(fut())
    assert m["eldobott_be"] >= 20 and m["puffer_ms"] <= 50
    assert tm["eldobott_be_ms"] >= 100


# ══ a Hivas tényleges osztálya a csövön ═════════════════════════════════════════════════════════════════════════

def test_hivas_valodi_osztaly_socket_forrassal_kimenettel_kozbevagassal():
    ora = er.Ora()

    def tuloldal(n: int) -> bytes | None:
        if 20 <= n < 90 or 240 <= n < 290:               # 0,2–0,9 mp: „Tessék”; 2,4–2,9 mp: közbevág
            t = (np.arange(480) + n * 480) / 48000
            return np.rint(np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2").tobytes()
        return None

    async def fut():
        async with H.HamisTunnel(generator=tuloldal, vege_s=4.2) as t:
            cso = H.PipeHang()
            await cso.nyit(t.ut, 2.0)
            b = er.Beallitas()
            kimenet = H.SocketKimenet(cso, ora, b)
            await kimenet.indit()
            kapcs = er.HamisKapcsolat(ora)
            naplo: list[str] = []
            h = er.Hivas(kapcs, hh.megbizas(), b, H.SocketForras(cso), kimenet, ora=ora, keret=er.Keret(),
                         naplo=naplo.append)
            await asyncio.wait_for(h.fut(), 8.0)
            cso.zar()
            return h, kapcs, kimenet, t, naplo

    h, kapcs, kimenet, t, naplo = asyncio.run(fut())
    assert h.vege_ok == "a vonal bezárult", naplo
    levagas = [e for e in kapcs.kapott if e.get("type") == "conversation.item.truncate"]
    assert levagas, naplo
    km = kimenet.meres()
    assert levagas[0]["audio_end_ms"] == km["torlesek"][0]["lejatszva_ms"]
    assert 300 <= levagas[0]["audio_end_ms"] <= 1200
    assert km["torlesek"][0]["keret_utana"] == 0
    assert km["max_elony_ms"] <= 41 and t.meres()["eldobott_be_ms"] == 0
    hangok = [e for e in kapcs.kapott if e.get("type") == "input_audio_buffer.append"]
    assert hangok and all(e["bajt"] == 960 for e in hangok)
    assert len(hangok) * 20 >= 3800                     # a teljes hívás hangja átment, 20 ms-os keretekben
    assert h.nyito_egyezes is not None                  # a nyitómondat (közbevágva is) lezárult


# ══ belépési pont a kezelőnek ═══════════════════════════════════════════════════════════════════════════════════

def test_hivas_hang_belepesi_pont():
    async def fut():
        async with H.HamisTunnel(kesleltetes_s=0.2, hang=_szinusz(48000, 1000, 1.0).tobytes()) as t:
            forras, kimenet, meres_fv, lezaro = await asyncio.wait_for(
                H.hivas_hang(HangVeg(mod="pipe", cim=t.ut), er.Ora(), er.Beallitas()), 5.0)
            assert isinstance(forras, H.SocketForras) and isinstance(kimenet, H.SocketKimenet)
            h = HamisHivas()
            f = asyncio.ensure_future(forras.fut(h))
            await asyncio.sleep(0.2)
            kimenet.fogad("x", _szinusz(24000, 1000, 0.1, 8000).tobytes())
            await asyncio.sleep(0.3)
            m = meres_fv()
            lezaro()
            lezaro()                                    # többször is biztonságos
            await asyncio.wait_for(f, 2.0)
            return m, h

    m, h = asyncio.run(fut())
    assert m["keretek_be"] > 0 and m["forras_keretek"] > 0 and m["kimenet"]["keretek_ki"] == 10
    assert h.vege_ok == "a vonal bezárult"

    async def pipewire():
        await H.hivas_hang(HangVeg(mod="pipewire", be="x.monitor", ki="x"), er.Ora(), er.Beallitas())

    with pytest.raises(HanghivasHiba, match="csak csöves mód"):
        asyncio.run(pipewire())

    async def nincs_socket():
        await H.hivas_hang(HangVeg(mod="pipe", cim="/nincs/ilyen/claus.sock"), er.Ora(), er.Beallitas(), ido_s=0.2)

    with pytest.raises(H.HangHiba, match="nem nyílt meg"):
        asyncio.run(nincs_socket())


# ══ hangpróba ═══════════════════════════════════════════════════════════════════════════════════════════════════

def test_hangproba_meres():
    e = asyncio.run(H.hangproba())
    assert e["rendben"], e
    assert 10 <= e["korut_ms"] <= 100
    assert e["epseg"] > 0.95
    assert e["kozbevagas_ms"] <= 50
    assert abs(e["torol_lejatszva_ms"] - e["mert_elhangzott_ms"]) <= 20
    assert e["eldobott"] == {"cso_be": 0, "cso_ki": 0, "tunnel_be_ms": 0.0, "tunnel_ki_ms": 0.0}


# ══ lehallgató (hamis lejátszóval: hallható hang nincs) ═════════════════════════════════════════════════════════

def test_lehallgato_osszekeveri_a_ket_iranyt(tmp_path):
    ki = tmp_path / "lehallgatott.raw"
    l = H.Lehallgato(parancs=[sys.executable, "-c",
                              "import sys, shutil; shutil.copyfileobj(sys.stdin.buffer, open(sys.argv[1], 'wb'))",
                              str(ki)])
    assert l.indit()
    l.ugynok(np.full(480, 500, dtype="<i2").tobytes())
    l.tuloldal(np.full(480, 1000, dtype="<i2").tobytes())
    l.tuloldal(np.full(480, 1000, dtype="<i2").tobytes())
    l.zar(var=True)
    adat = ki.read_bytes()
    assert adat[:4] == b"RIFF" and adat[8:12] == b"WAVE"
    pcm = np.frombuffer(adat[44:], dtype="<i2")
    assert len(pcm) == 960 and (pcm[:480] == 1500).all() and (pcm[480:] == 1000).all()
    assert l.meres()["lejatszott"] == 2 and not l.aktiv


def test_lehallgato_leallo_lejatszonal_magatol_megszunik():
    l = H.Lehallgato(parancs=[sys.executable, "-c", "pass"])
    assert l.indit()
    hatar = time.monotonic() + 3.0
    while l.aktiv and time.monotonic() < hatar:
        l.tuloldal(bytes(960))
        time.sleep(0.01)
    assert not l.aktiv and l.leallt_ok == "a lejátszó leállt"
    l.tuloldal(bytes(960))                              # utána csendben semmit nem csinál
    l.zar(var=True)


def test_lehallgato_tele_sornal_eldob_es_nem_akaszt():
    l = H.Lehallgato(parancs=[sys.executable, "-c", "import time; time.sleep(5)"], sor_meret=5)
    assert l.indit()
    leghosszabb = 0.0
    for _ in range(200):                                # 2 mp hang; a lejátszó nem olvas
        t0 = time.perf_counter()
        l.tuloldal(np.full(480, 1000, dtype="<i2").tobytes())
        l.ugynok(np.full(480, 500, dtype="<i2").tobytes())
        leghosszabb = max(leghosszabb, time.perf_counter() - t0)
    assert l.meres()["eldobott"] >= 100
    assert leghosszabb < 0.02
    t0 = time.monotonic()
    l.zar(var=True)
    assert time.monotonic() - t0 < 3.5 and l.p.poll() is not None


# ══ PipeWire ════════════════════════════════════════════════════════════════════════════════════════════════════

MINTA_DUMP = [
    {"id": 0, "type": "PipeWire:Interface:Core", "info": {"props": {}}},
    {"id": 40, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
     "metadata": [{"subject": 0, "key": "default.audio.sink", "type": "Spa:String:JSON", "value": {"name": "hangszoro"}},
                  {"subject": 0, "key": "default.audio.source", "type": "Spa:String:JSON",
                   "value": '{"name": "mikrofon"}'}]},
    {"id": 50, "type": "PipeWire:Interface:Node",
     "info": {"state": "running", "props": {"node.name": "hangszoro", "node.description": "Hangszóró",
                                            "media.class": "Audio/Sink", "object.serial": 501}}},
    {"id": 51, "type": "PipeWire:Interface:Node",
     "info": {"state": "suspended", "props": {"node.name": "hdmi", "node.description": "HDMI",
                                              "media.class": "Audio/Sink"}}},
    {"id": 52, "type": "PipeWire:Interface:Node",
     "info": {"state": "idle", "props": {"node.name": "mikrofon", "node.description": "Mikrofon",
                                         "media.class": "Audio/Source"}}},
    {"id": 53, "type": "PipeWire:Interface:Node",
     "info": {"props": {"node.name": "firefox", "media.class": "Stream/Output/Audio"}}},
]


def test_eszkozok_a_pw_dump_mintajabol():
    e = H.eszkozok(MINTA_DUMP)
    assert [(x["nev"], x["osztaly"], x["alapertelmezett"]) for x in e] == [
        ("hangszoro", "Audio/Sink", True), ("hdmi", "Audio/Sink", False), ("mikrofon", "Audio/Source", True)]
    assert e[0]["leiras"] == "Hangszóró"
    assert H.alapertelmezettek(MINTA_DUMP)["bemenet"] == "mikrofon"


def test_pipewire_nelkul_tiszta_hiba_nem_kivetel(monkeypatch):
    monkeypatch.setenv("PIPEWIRE_REMOTE", "claus-nincs-ilyen-pipewire-munkamenet")
    e = asyncio.run(H.pipewire_proba())
    assert e["rendben"] is False and e["hiba"].startswith("nincs PipeWire-munkamenet")
    with pytest.raises(H.NincsPipeWire, match="nincs PipeWire-munkamenet"):
        H.eszkozok()


@pytest.mark.skipif(not PW, reason="nincs PipeWire-munkamenet")
def test_eszkozok_elo_pipewire():
    e = H.eszkozok()
    assert e and all(x["osztaly"] in H.HANG_OSZTALYOK for x in e)
    assert any(x["alapertelmezett"] for x in e)


@pytest.mark.skipif(not PW, reason="nincs PipeWire-munkamenet")
def test_pipewire_proba_elo_nema_csomoponttal():
    e = asyncio.run(H.pipewire_proba())
    print("\npipewire_proba:", e)
    assert e["rendben"], e
    assert e["csomopontok_eltuntek"] is True
    assert e["alapertelmezett_valtozatlan"] is True and e["elotte"] == e["utana"]
    assert 0 < e["keses_ms"] < 500
    assert e["epseg"] > 0.9


def test_szintkiegyenlito_halk_beszedet_emel_csendet_nem():
    """12-03: a hívott fél hangenergiája a hívás közepén 0,03–0,1 volt, a szerver nem vette beszédnek."""
    import numpy as np
    from hanghivas.hang import Szintkiegyenlito
    sz = Szintkiegyenlito()
    t = np.arange(480) / 48000
    halk = (np.sin(2 * np.pi * 300 * t) * 600).astype("<i2").tobytes()          # ~ -38 dBFS
    for _ in range(200):
        ki = sz.feldolgoz(halk)
    rms_be = np.sqrt(np.mean(np.frombuffer(halk, "<i2").astype(float) ** 2))
    rms_ki = np.sqrt(np.mean(np.frombuffer(ki, "<i2").astype(float) ** 2))
    assert 3.5 < rms_ki / rms_be <= 4.01                                       # felerősítve, a plafonig
    csend = Szintkiegyenlito()
    zaj = (np.random.default_rng(1).normal(0, 20, 480)).astype("<i2").tobytes()  # ~ -64 dBFS: zaj, nem beszéd
    for _ in range(200):
        assert csend.feldolgoz(zaj) == zaj
    hangos = (np.sin(2 * np.pi * 300 * t) * 30000).astype("<i2").tobytes()
    ki = Szintkiegyenlito().feldolgoz(hangos)
    assert ki == hangos                                                         # hangosat nem bánt
