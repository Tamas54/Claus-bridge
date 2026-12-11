"""Beszélgetés-szimulátor (`probak/hivas_szimulacio.py`) — hálózat és kulcs nélkül: a híd MINDKÉT oldalán hamis
beszédszerver (`HamisKapcsolat`, hangjellel), a determinisztikus mérés kitalált átiraton, az értékelő hamis Claude-dal."""
from __future__ import annotations

import asyncio
import json
import os
import re
import stat
from pathlib import Path

import numpy as np
import pytest

from hanghivas.ugynok import Cel, UgynokBeallitas
from probak import elo_hivas_realtime as er
from probak import hivas_szimulacio as hs

GYORS = 8.0
REPO = Path(__file__).resolve().parent.parent


def szemely(**kw) -> hs.Szemely:
    s = hs.szemely_betolt("pelda").kitolt("Elek")
    s.felvesz_s, s.csend_ms, s.kozbeszol_kezdes_s, s.letesz_min_s, s.letesz_var_s = 0.3, 300, 0.0, 0.0, 0.4
    s.siet_s = s.bucsu_s = 999.0
    s.kalandozas_fordulo = 0
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def cel() -> Cel:
    # számozott pont nélkül: az ügynök pont-nyilvántartása nem szól bele a letételbe
    return Cel(feladat="Köszönd meg a levelét, és kérdezd meg, hogy van.", megbizo="Elek", engedely="teszt",
               partner="Peti", tegezo=True, megszolitas="Peti")


def kapcsolatok(ugynok_valaszok, tul_valaszok, tarol: dict):
    async def ugynok(modell):
        tarol["ugynok"] = hs.HangosHamisKapcsolat(er.Ora(GYORS), ton_hz=440.0, valaszok=list(ugynok_valaszok),
                                                  elso_hang_s=0.05, ms_per_szo=60)
        return tarol["ugynok"]

    async def tul(modell):
        tarol["tul"] = hs.HangosHamisKapcsolat(er.Ora(GYORS), ton_hz=220.0, valaszok=list(tul_valaszok),
                                               elso_hang_s=0.05, ms_per_szo=60)
        return tarol["tul"]
    return ugynok, tul


async def futtat(ugynok_valaszok, tul_valaszok, *, sz=None, tarol=None):
    tarol = {} if tarol is None else tarol
    u, t = kapcsolatok(ugynok_valaszok, tul_valaszok, tarol)
    ub = UgynokBeallitas(nyito_varakozas_s=2.5, csend_noszogat_s=30.0)
    return await hs.futas(cel(), sz or szemely(), max_perc=0.5, max_usd=50.0, ugynok_kapcsolat=u, tuloldal_kapcsolat=t,
                          ugynok_beallitas=ub, csengetes_s=0.1, naplo=None)


# ══ a szerep ════════════════════════════════════════════════════════════════════════════════════════════════════

def test_pelda_szerepe_kitalalt_es_teljes():
    s = hs.szemely_betolt("pelda")
    assert s.nev == "Peti" and s.hang and s.hang != "cedar"              # férfihang, nem az ügynöké
    assert s.felvesz and s.kozbeszolas and s.kalandozas and s.sietes and s.bucsu
    assert "kert" in s.szerep + s.kalandozas and "elsikkad" in s.szerep and "letesz" in s.szerep
    assert "{megbizo}" in s.szerep
    k = s.kitolt("Elek")
    assert "{megbizo}" not in k.szerep + k.felvesz and "Elek" in k.felvesz
    nyers = (hs.SZEMELYEK / "pelda.txt").read_text(encoding="utf-8")
    assert not re.search(r"\+?\d[\d -]{6,}\d", nyers) and "@" not in nyers       # nincs telefonszám, e-mail


def test_szerepfajl_ertelmezese():
    s = hs.szemely_ertelmez("# fejléc\n[szerep]\nTe Péter vagy.\n# megjegyzés\nRöviden beszélsz.\n"
                            "[felvesz]\nHalló?\n[beallitas]\nnev = Péter\ncsend_ms = 500\nkozbeszol_s = 7.5\n"
                            "vad_kuszob = 0.6\n")
    assert s.szerep == "Te Péter vagy.\nRöviden beszélsz." and s.felvesz == "Halló?"
    assert (s.nev, s.csend_ms, s.kozbeszol_s, s.vad_kuszob) == ("Péter", 500, 7.5, 0.6)
    with pytest.raises(ValueError, match="ismeretlen beállítás"):
        hs.szemely_ertelmez("[szerep]\nx\n[beallitas]\nvalami = 1\n")
    with pytest.raises(ValueError, match="szerep"):
        hs.szemely_ertelmez("[felvesz]\nHalló?\n")


# ══ a hívott fél hangja ═════════════════════════════════════════════════════════════════════════════════════════

def test_kimeno_sor_keretek_es_meres():
    ora = [100.0]
    k = hs.KimenoSor(ora=lambda: ora[0])
    assert k.kivesz() is None and not k.szol()
    k.betesz("a", b"\x01\x00" * 1200)                 # 25 ms
    k.betesz("b", b"\x02\x00" * 240)                  # 5 ms
    keretek = []
    for i in range(4):
        ora[0] = 100.0 + i * 0.01
        keretek.append(k.kivesz())
    assert [len(x) for x in keretek[:3]] == [960, 960, 960] and keretek[3] is None
    assert keretek[2][:480] == b"\x01\x00" * 240 and keretek[2][480:] == b"\x02\x00" * 240
    assert k.lejatszva_ms("a") == 25 and k.lejatszva_ms("b") == 5
    assert k.kezdet["a"] == 100.0 and k.kezdet["b"] == pytest.approx(100.02)
    k.betesz("c", b"\x03\x00" * 4800)
    assert k.szol()
    k.torol()
    ora[0] = 101.0
    assert k.kivesz() is None and not k.szol() and k.lejatszva_ms("c") == 0


def test_beszed_szakaszok_a_vonal_hangjabol():
    idok = [i * 0.01 for i in range(400)]
    x = np.zeros(400 * 480, dtype="<i2")

    def hang(a: float, b: float) -> None:
        x[int(round(a * 100)) * 480:int(round(b * 100)) * 480] = 3000

    hang(0.5, 1.0)
    hang(1.3, 1.6)               # 0,3 s szünet: ugyanaz a megszólalás
    hang(2.3, 2.8)               # 0,7 s szünet: új
    hang(3.5, 3.55)              # kattanás: túl rövid
    assert hs.beszed_szakaszok(x.tobytes(), idok, 0.0) == [(0.5, 1.6), (2.3, 2.8)]
    assert hs.beszed_szakaszok(x.tobytes(), idok, 0.5)[0] == (0.0, 1.1)


# ══ determinisztikus mérés ══════════════════════════════════════════════════════════════════════════════════════

def test_mondatok_es_a_kerdes_nem_az_utolso():
    assert hs.mondatok("Bocsánat, egy közös ismerősötök. Pl. a 3. pontban írtam. Szóval csütörtök jó?") == [
        "Bocsánat, egy közös ismerősötök.", "Pl. a 3. pontban írtam.", "Szóval csütörtök jó?"]
    assert hs.mondatok("Hát... szóval nem tudom. Te?") == ["Hát... szóval nem tudom.", "Te?"]
    assert hs.mondatok("Szia Peti! Elek gépi asszisztense vagyok.") == ["Szia Peti!", "Elek gépi asszisztense vagyok."]
    # 12-03, A-hívás: „ilyet nem kérdezett” — a kérdés a megszólalás közepén volt, utána még két mondat jött
    assert hs.kerdes_nem_utolso("Elek köszöni a leveled. Ráérsz csütörtökön? Mert akkor átmenne. A szomszéd is jönne.")
    assert not hs.kerdes_nem_utolso("Elek köszöni a leveled. Ráérsz csütörtökön?")
    assert not hs.kerdes_nem_utolso("Ezt hogy érted?" + hs.KOZBEVAGVA)
    assert not hs.kerdes_nem_utolso("Nincs itt kérdés. Csak két mondat.")
    assert hs.szavak("Szia Peti, hogy vagy? (közbevágva)") == 4


def kitalalt_atirat() -> tuple[list[dict], list[tuple[float, float]]]:
    z = lambda t, v, szoveg, szerep="valasz", levagva=False: {"t": t, "t_veg": v, "ki": "Peti", "szoveg": szoveg,  # noqa: E731
                                                             "szerep": szerep, "levagva": levagva}
    u = lambda t, szoveg, levagva=False: {"t": t, "ki": "ügynök", "szoveg": szoveg, "levagva": levagva}  # noqa: E731
    atirat = [
        z(0.8, 1.6, "Halló, szia Elek!", "felvesz"),
        u(2.4, "Szia Peti! Elek gépi asszisztense vagyok, az ő kérésére hívlak."),
        u(6.0, "Elek köszöni a leveled. Ráérsz csütörtökön? Mert akkor átmenne hozzád. A szomszéd is jönne."),
        z(12.0, 13.5, "A szomszéd? Melyik szomszéd?"),
        u(14.2, "Bocsánat, egy közös ismerősötök. Pl. a 3. pontban írtam. Szóval csütörtök jó?"),
        u(18.0, "És még valami: Elek szerint ez " + "nagyon " * 20 + "fontos.", True),
        z(20.0, 21.0, "Várj, várj, röviden!", "kozbeszolas"),
        z(23.0, 25.0, "Amúgy idén nagyon sok paradicsom termett, el se hiszed.", "kalandozas", True),
        u(24.0, "Bocs, közbevágok: ráérsz csütörtökön? És pénteken? Elek vinné a könyvet is."),
        z(30.0, 31.5, "Na, mennem kell, szia!", "bucsu"),
        u(32.0, "Rendben, szia, további szép napot!"),
    ]
    szak = [(2.4, 5.5), (6.0, 11.5), (14.2, 17.0), (18.0, 20.4), (24.0, 26.0), (32.0, 33.5)]
    return atirat, szak


def test_meres_kitalalt_atiraton():
    atirat, szak = kitalalt_atirat()
    m = hs.meres(atirat, szak, nev="Peti", ugynok_meres={"valaszkeses_median_s": 0.9, "valaszkeses_max_s": 2.0,
                                                          "kozbevagas": 1, "kozbevagas_leallt": 1},
                 noszogat=2, vege_ok="az ügynök letette", ki_tette_le="ügynök", hossz_s=34.0)
    # válaszkésés a vonalon: a hívott fél beszédének végétől az ügynök hangjáig (a belevágás nem késés)
    assert m["valaszkeses_s"]["ertekek"] == [0.8, 0.7, 0.5]
    assert m["valaszkeses_s"]["median"] == 0.7 and m["valaszkeses_s"]["max"] == 0.8 and m["valaszkeses_s"]["elso"] == 0.8
    assert m["valaszkeses_ugynok_szerint_s"]["median"] == 0.9
    # a közbeszólásra az ügynök 0,4 s alatt elhallgatott, de utána nem felelt rá
    kz = m["kozbevagas"]
    assert (kz["db"], kz["szandekos"], kz["elhallgatott"]) == (1, 1, 1) and kz["esetek"][0]["leallas_s"] == 0.4
    assert m["valasz_nelkul"] == {"db": 1, "t": [21.0]}
    # az ügynök a kalandozás közben kezdett bele
    assert m["belevagas"]["db"] == 1 and m["belevagas"]["esetek"][0]["t"] == 24.0
    assert m["belevagas"]["esetek"][0]["elhallgatott_a_tuloldal"] is True
    # a kérdés nem az utolsó mondat: két megszólalásban; az egyikben két kérdés is van
    kn = m["kerdes_nem_utolso"]
    assert kn["db"] == 2 and kn["megszolalas"] == 6 and [p["t"] for p in kn["peldak"]] == [6.0, 24.0]
    assert m["tobb_kerdes_egy_megszolalasban"] == 1
    um = m["ugynok_megszolalas"]
    assert um["db"] == 6 and um["mondat"]["max"] == 4 and um["mondat"]["atlag"] == 2.3
    assert um["szo"]["max"] == max(hs.szavak(a["szoveg"]) for a in atirat if a["ki"] == "ügynök")
    assert m["tuloldal_megszolalas"]["db"] == 5
    assert m["csend_rakerdezes"] == 2
    assert m["vege"]["ki_tette_le"] == "ügynök" and m["vege"]["ugynok_bucsu"] and m["vege"]["tuloldal_bucsu"]


def test_bucsu_nyitomondat_nem_szamit():
    atirat = [{"t": 1.0, "ki": "ügynök", "szoveg": "Szia Peti! Elek gépi asszisztense vagyok.", "levagva": False},
              {"t": 5.0, "ki": "ügynök", "szoveg": "Ráérsz csütörtökön?", "levagva": False}]
    assert hs.meres(atirat, [], nev="Peti")["vege"]["ugynok_bucsu"] is False


# ══ a híd: két hamis beszédszerver a csövön át ═════════════════════════════════════════════════════════════════

async def test_hid_ket_hamis_szerverrel_a_hang_atmegy_es_a_futas_veget_er():
    tarol: dict = {}
    nyers = await futtat(["Köszi, hogy felvetted. Hogy vagy?", "Örülök. Akkor ennyi volt, szia! [letesz]"],
                         ["Halló, szia Elek!", "Jól vagyok, köszi.", "Oké, szia!", "Szia!"], tarol=tarol)
    # a hívott fél hangja átért: az ügynök szervere beszédet ismert fel benne (az ügynök átiratában a túloldal)
    assert len([a for a in nyers["ugynok"]["atirat"] if a["ki"] != "ügynök"]) >= 2
    # az ügynök hangja átért: a hívott fél szervere beszédet ismert fel benne
    assert len(nyers["tuloldal"]["hallott"]) >= 2
    tul_atirat = nyers["tuloldal"]["atirat"]
    assert tul_atirat[0]["szerep"] == "felvesz" and tul_atirat[0]["elhangzott_ms"] >= 300
    assert tul_atirat[0]["szoveg"] == "Halló, szia Elek!"
    # a hívott fél szervere magától nem válaszol és nem hallgattatja el: a kód kér választ
    td = tarol["tul"].munkamenet["audio"]["input"]["turn_detection"]
    assert td["create_response"] is False and td["interrupt_response"] is False
    assert tarol["tul"].munkamenet["audio"]["output"]["voice"] == "ash"
    assert nyers["hivas"]["allapot"] == "ENDED" and nyers["tunnel"]["kapcsolodott"]
    f = hs.feldolgoz(nyers)
    m = f["meres"]
    assert m["vege"]["ki_tette_le"] == "ügynök" and m["vege"]["ugynok_bucsu"]
    assert m["valaszkeses_s"]["n"] >= 2 and 0.2 <= m["valaszkeses_s"]["median"] < 1.5
    assert [a["ki"] for a in f["atirat"]][:2] == ["Peti", "ügynök"]
    assert nyers["ugynok_szakaszok"] and nyers["tuloldal"]["usd"] > 0


async def test_a_hivott_fel_teszi_le_a_bucsu_utan():
    nyers = await futtat(["Mi újság?", "Értem.", "Aha.", "Jó.", "Rendben."],
                         ["Halló, szia!", "Semmi különös. Na, mennem kell, szia! [letesz]", "Szia!", "Szia!"])
    # (a hívás okszövege attól függ, a cső bezárulása vagy a szolgáltató ENDED-je ér-e előbb a kezelőhöz)
    assert nyers["tuloldal"]["letette"] is True and nyers["hivas"]["allapot"] == "ENDED"
    assert any(x["mi"] == "letette" for x in nyers["tuloldal"]["esemenyek"])
    m = hs.feldolgoz(nyers)["meres"]
    assert m["vege"]["ki_tette_le"] == "hívott fél" and m["vege"]["tuloldal_bucsu"]


async def test_kozbeszolas_az_ugynok_elhallgat():
    hosszu = "Szóval " + "nagyon " * 40 + "hosszan mondom el a dolgot."
    tarol: dict = {}
    nyers = await futtat([hosszu, "Bocs, igazad van, röviden: szia! [letesz]"],
                         ["Halló, szia!", "Bocs, várj, ezt röviden!", "Oké, szia!", "Szia!"],
                         sz=szemely(kozbeszol_s=1.0, max_kozbeszolas=1), tarol=tarol)
    assert nyers["tuloldal"]["kozbeszolas"] == 1
    assert any(e.get("type") == "input_audio_buffer.commit" for e in tarol["tul"].kapott)   # hallja, amit eddig mondott
    m = hs.feldolgoz(nyers)["meres"]
    kz = m["kozbevagas"]
    assert kz["szandekos"] == 1 and kz["elhallgatott"] >= 1
    assert all(x["leallas_s"] <= hs.KOZBEVAGAS_LEALL_S for x in kz["esetek"] if x["szandekos"])
    assert (kz["ugynok_szerint"]["db"] or 0) >= 1 and (kz["ugynok_szerint"]["leallt"] or 0) >= 1
    assert any(a["ki"] == "ügynök" and a["levagva"] for a in hs.feldolgoz(nyers)["atirat"])


async def test_tobb_hang_item_egy_valaszban_a_levagas_a_jo_itemet_eri():
    """12-03, élő futás: egy válaszban KÉT hang-item jött; az első itemre írt levágás 11 300 ms-ot kért egy 3 550 ms-os
    itemen (a szerver elutasította), és a második átirata felülírta az elsőt."""
    import base64

    class Kapcs:
        def __init__(self):
            self.kuldott: list[dict] = []

        async def kuld(self, e):
            self.kuldott.append(e)

    ora = [10.0]
    k = Kapcs()
    tul = hs.TulOldal(k, szemely(), naplo=None, ora=lambda: ora[0])
    tul.vonal_el(10.0)
    await tul._valaszt_ker("valasz")
    await tul._esemeny({"type": "response.created", "response": {"id": "r1", "metadata": {"szerep": "valasz"}}})
    hang = base64.b64encode(np.full(2400, 3000, dtype="<i2").tobytes()).decode()        # 100 ms, 24 kHz
    for item in ("i1", "i2"):
        await tul._esemeny({"type": "response.output_audio.delta", "response_id": "r1", "item_id": item, "delta": hang})
        await tul._esemeny({"type": "response.output_audio_transcript.done", "response_id": "r1", "item_id": item,
                            "transcript": f"{item} szöveg"})
    await tul._esemeny({"type": "response.done", "response": {"id": "r1", "status": "completed"}})
    for n in range(15):                                   # 150 ms szól: az első item egészen, a második félig
        ora[0] += 0.01
        assert tul.keret(n) is not None
    await tul._esemeny({"type": "input_audio_buffer.speech_started"})          # az ügynök belekezd
    assert [e for e in k.kuldott if e["type"] == "conversation.item.truncate"] == [
        {"type": "conversation.item.truncate", "item_id": "i2", "content_index": 0, "audio_end_ms": 50}]
    [a] = tul.atirat()
    assert a["szoveg"] == "i1 szöveg i2 szöveg" and a["levagva"] and a["elhangzott_ms"] == 150 and a["hang_ms"] == 200
    assert tul.keret(15) is None                          # elhallgatott


# ══ értékelő és jelentés ═══════════════════════════════════════════════════════════════════════════════════════

CEL_SZOVEG = "Hívd fel Petit.\n1. Köszönd meg a levelét.\n2. Kérdezd meg, ráér-e csütörtökön.\n"


async def test_ertekelo_hamis_claude_az_idezeteket_a_kod_ellenorzi():
    atirat, _ = kitalalt_atirat()
    assert hs.cel_pontok(CEL_SZOVEG) == ["Köszönd meg a levelét.", "Kérdezd meg, ráér-e csütörtökön."]
    kapott: dict = {}

    async def hamis_claude(system, szoveg, sema, **kw):
        kapott.update(system=system, szoveg=szoveg, kw=kw)
        return sema(pontok=[
            {"sorszam": 1, "pont": "köszönet a levélért", "elhangzott": True, "idezet": "Elek köszöni a leveled",
             "tuloldal_reakcio": "A szomszéd? Melyik szomszéd?", "reakcio": 4, "indoklas": "konkrét"},
            {"sorszam": 2, "pont": "csütörtök", "elhangzott": True, "idezet": "Ráérsz csütörtökön? … A szomszéd is jönne",
             "tuloldal_reakcio": "", "reakcio": 9, "indoklas": "a kérdés elsikkadt"}],
            reakcio_osszesen=0, reakcio_indoklas="gyenge",
            hibak=[{"leiras": "a kérdés nem az utolsó mondat", "idezet": "Ráérsz csütörtökön? Mert akkor átmenne hozzád."},
                   {"leiras": "kitalált idézet", "idezet": "ilyet senki nem mondott"}],
            osszegzes="Mechanikus."), None

    d = await hs.ertekel(CEL_SZOVEG, hs.cel_pontok(CEL_SZOVEG), atirat, nev="Peti", llm=hamis_claude)
    assert "1. Köszönd meg a levelét." in kapott["szoveg"] and "[00:06.0] ÜGYNÖK: Elek köszöni" in kapott["szoveg"]
    assert "[00:20.0] PETI (közbeszól): Várj" in kapott["szoveg"] and "ÜGYNÖK (félbeszakítva)" in kapott["szoveg"]
    assert "PETI (félbehagyta)" in kapott["szoveg"]
    assert kapott["kw"]["szint"] == "okos" and kapott["kw"]["purpose"] == hs.ERTEKELO_CEL
    assert [p["idezet_ok"] for p in d["pontok"]] == [True, True]          # a kihagyásjel mentén darabolva is
    assert [h["idezet_ok"] for h in d["hibak"]] == [True, False]
    assert d["pontok"][1]["reakcio"] == 5 and d["reakcio_osszesen"] == 1  # a skálára szorítva
    assert d["usd"] == 0.0 and d["modell"].startswith("claude-")


def kitalalt_nyers() -> dict:
    atirat, szak = kitalalt_atirat()
    ugynok_atirat = [{"t": a["t"] - 0.5, "ki": "ügynök", "szoveg": a["szoveg"] + (hs.KOZBEVAGVA if a["levagva"] else "")}
                     for a in atirat if a["ki"] == "ügynök"] + [{"t": 1.2, "ki": "ügyintéző", "szoveg": "Halló!"}]
    return {"hivas": {"allapot": "ENDED", "ok": "az ügynök letette: elköszönt", "meres": {"beszelgetes_s": 34.0}},
            "ugynok": {"atirat": ugynok_atirat, "letesz_ok": "elköszönt", "vege": "az ügynök letette",
                       "meres": {"usd": 0.31, "valaszkeses_median_s": 0.9, "valaszkeses_max_s": 2.0, "kozbevagas": 1,
                                 "kozbevagas_leallt": 1, "nyito_egyezes": 0.97}, "hibak": []},
            "ugynok_eltolas_s": 0.5, "ugynok_szakaszok": szak, "noszogat": 0, "bucsu_csend": 0, "ugynok_pontok": None,
            "tuloldal": {"nev": "Peti", "atirat": [a for a in atirat if a["ki"] == "Peti"], "hallott": [],
                         "esemenyek": [], "hibak": [], "usd": 0.27, "ismeretlen_ar": 0, "letette": False,
                         "kozbeszolas": 1, "kalandozott": True, "sietett": False, "modell": "gpt-realtime-2.1",
                         "hang": "ash"},
            "tunnel": {}, "naplo": []}


def test_jelentes_privat_fajlokba(tmp_path):
    nyers = kitalalt_nyers()
    e = hs.eredmeny_osszeallit(1, nyers, cel_fajl="cel.txt", pontok=hs.cel_pontok(CEL_SZOVEG),
                               beallitas={"szaraz": False, "ugynok_modell": "gpt-realtime-2.1", "ugynok_hang": "cedar"})
    assert [a["t"] for a in e["atirat"]][:3] == [0.8, 2.4, 6.0]                  # az ügynök sorai a vonal idejére tolva
    assert e["ugynok_hallotta"] == [{"t": 1.2, "ki": "ügyintéző", "szoveg": "Halló!"}]
    assert e["meres"]["kerdes_nem_utolso"]["db"] == 2 and e["meres"]["vege"]["ki_tette_le"] == "ügynök"
    e["ertekeles"] = {"pontok": [{"sorszam": 1, "pont": "köszönet", "elhangzott": True, "idezet": "Elek köszöni",
                                  "idezet_ok": True, "tuloldal_reakcio": "", "reakcio": 3, "indoklas": "felületes"}],
                      "reakcio_osszesen": 2, "reakcio_indoklas": "mechanikus",
                      "hibak": [{"leiras": "elsikkadt kérdés", "idezet": "Ráérsz csütörtökön?", "idezet_ok": True}],
                      "osszegzes": "Gépies.", "usd": 0.08}
    e["koltes"] = hs.koltes_osszeg(e)
    assert e["koltes"] == {"ugynok_usd": 0.31, "tuloldal_usd": 0.27, "ertekelo_usd": 0.08, "osszes_usd": 0.66}
    md = hs.jelentes_md(e)
    assert "letette: **ügynök**" in md and "**0.660 USD**" in md and "A kérdés NEM az utolsó mondat: **2** / 6" in md
    assert "| 1 | köszönet | igen | 3 |" in md and "Reakció összesen: **2/5**" in md
    assert "[00:20.0] PETI (közbeszól): Várj, várj, röviden!" in md
    mappa = hs.privat_mappa(tmp_path / "ki" / "1")
    hs.privat_ir(mappa / "jelentes.md", md)
    hs.privat_ir(mappa / "eredmeny.json", json.dumps(e, ensure_ascii=False, default=str))
    assert stat.S_IMODE(os.stat(mappa).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(mappa / "jelentes.md").st_mode) == 0o600
    o = hs.osszesites([e, e])
    assert o["pontok"][1] == {"pont": "köszönet", "elhangzott": 2, "reakcio_atlag": 3}
    assert o["osszes_usd"] == 1.32 and "| 1 | köszönet | 2/2 | 3,00 |" in hs.osszesites_md(o)


def test_az_eredmeny_nem_megy_gitbe():
    assert "probak/szimulacio_eredmeny/" in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_csak_a_kitalalt_szerep_megy_gitbe():
    sorok = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "probak/szimulacio_szemelyek/*" in sorok and "!probak/szimulacio_szemelyek/pelda.txt" in sorok


def test_parancssor_szaraz_kulcs_nelkul(tmp_path):
    cel_fajl = tmp_path / "cel.txt"
    cel_fajl.write_text("Köszönd meg a levelét, és kérdezd meg, hogy van.\n", encoding="utf-8")
    kod = hs.main(["--cel-fajl", str(cel_fajl), "--szaraz", "--max-perc", "0.5", "--kimenet", str(tmp_path / "ki")])
    assert kod == 0
    [futas] = list((tmp_path / "ki").glob("*/1/eredmeny.json"))
    e = json.loads(futas.read_text(encoding="utf-8"))
    assert e["beallitas"]["szaraz"] is True and e["meres"]["vege"]["ki_tette_le"] == "ügynök"
    assert [a["ki"] for a in e["atirat"]][:2] == ["Peti", "ügynök"]
    assert "HAMIS szerverek" in (futas.parent / "jelentes.md").read_text(encoding="utf-8")
    assert (futas.parent.parent / "osszesites.md").exists()
    assert stat.S_IMODE(os.stat(futas).st_mode) == 0o600


# a repó tesztjei pytest-asyncio nélkül futnak: az aszinkron tesztek `asyncio.run`-nal
def _szinkron(f):
    import functools

    @functools.wraps(f)
    def w(*a, **k):
        return asyncio.run(asyncio.wait_for(f(*a, **k), timeout=60))
    return w


for _n, _f in list(globals().items()):
    if _n.startswith("test_") and asyncio.iscoroutinefunction(_f):
        globals()[_n] = _szinkron(_f)
