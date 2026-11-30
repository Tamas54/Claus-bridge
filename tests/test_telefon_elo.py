"""A telefonos ügyintéző mérése (Opus-prompt 11): a 11-29-i helyi próba négy hibájának javítása, és az (a) út próbája
(`probak/elo_hivas_realtime.py`: beszédből beszéd élő modellel) hamis szerverrel, kulcs és hálózat nélkül."""
import asyncio
import types

import pytest

import megbizas as mb
from probak import _whisper_munkas as wm
from probak import elo_hivas_realtime as e
from probak import helyi_hivas as hh

# A 11-29-i jelentés törzse szó szerint: a betűzött „er, á” itt „ER” lett.
JELENTES_1129 = """# Jelentés: hibás repülőgépmotor-dugattyú miatti panasz

**Megbízó:** Kende Tamás
**Számlaszám:** ER-2026-1187 (vásárlás október 14-én, 186 000 Ft)

**Ügyazonosító:** Panaszszám: 1234 (*„Panaszszám 1234.”*)."""


# ── (1) az átíró nem kap szószedetet ──

class _Szegmens:
    def __init__(self, szoveg, no_speech_prob=0.1):
        self.text, self.no_speech_prob = szoveg, no_speech_prob


class _HamisWhisper:
    def __init__(self, *a, device="cpu", **kw):
        if device == "cuda":
            raise RuntimeError("Library libcublas.so.12 is not found or cannot be loaded")
        self.hivasok = []

    def transcribe(self, hang, **kw):
        self.hivasok.append(kw)
        return iter([_Szegmens(" Tessék, panaszügyintézés."), _Szegmens(" zaj", 0.95)]), None


def test_a_helyi_whisper_nem_kap_szoszedetet_es_a_zajt_eldobja(tmp_path):
    assert not {"initial_prompt", "hotwords", "prompt"} & set(wm.ATIRAS)
    assert wm.ATIRAS["vad_filter"] is True
    ut = tmp_path / "s.wav"
    ut.write_bytes(hh.wav(b"\x00\x00" * 1600, 16000).read())
    m = _HamisWhisper()
    ki = wm.atir(m, str(ut))
    assert ki["szoveg"] == "Tessék, panaszügyintézés."            # a biztos nem-beszéd darab kiesett
    assert not {"initial_prompt", "hotwords"} & set(m.hivasok[0])


def test_az_openai_atiro_sem_kap_szoszedetet():
    kapott = {}

    def create(**kw):
        kapott.update(kw)
        return types.SimpleNamespace(text=" Igen, jól. ")

    oa = types.SimpleNamespace(audio=types.SimpleNamespace(transcriptions=types.SimpleNamespace(create=create)))
    atiro = hh.Atiro(print, oa)
    assert atiro(b"\x00\x00" * 1600) == "Igen, jól."
    assert "prompt" not in kapott and kapott["language"] == "hu"


def test_az_elo_ut_atiroja_sem_kap_szoszedetet():
    s = e.munkamenet(hh.megbizas(), e.Beallitas())
    assert set(s["audio"]["input"]["transcription"]) == {"model", "language"}


# ── (2) az azonosítók a megbízásból ──

def test_a_jelentes_azonositoja_a_megbizasbol_jon_nem_az_atiratbol():
    m = hh.megbizas()
    jel = mb.jelentes(m, JELENTES_1129)
    assert "**Számlaszám:** RA-2026-1187 (a megbízásból)" in jel
    assert "ER-2026" not in jel and jel.count("RA-2026-1187") == 2       # a fejlécben és a javított törzsben
    assert mb.HALLAS_SZERINT in jel and "Panaszszám: 1234" in jel        # a kapott azonosító hallás szerint marad


def test_az_azonosito_javitas_mashoz_nem_nyul():
    m = mb.Megbizas(cel="x", megbizo="K", engedely="k", azonositok={"Számlaszám": "RA-2026-1187", "Rendszám": "ABC"})
    assert mb.azonositok_javitva("er, á, 2026 1187", m) == "RA-2026-1187"
    assert mb.azonositok_javitva("R A 2026-1187", m) == "RA-2026-1187"
    assert mb.azonositok_javitva("ez a 2026 1187", m) == "ez a RA-2026-1187"        # a névelő nem betű
    for marad in ("panaszszám 1234, 2026. október", "a 2026-os év 1187 darab", "X-2026-11870", "ABD"):
        assert mb.azonositok_javitva(marad, m) == marad


def test_a_helyi_hivas_jelentese_a_kod_fejlecevel_keszul():
    kapott = {}

    def create(**kw):
        kapott.update(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=JELENTES_1129)])

    an = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=create)))
    jel = hh.osszefoglalo(an, [("ügynök", "A számlaszám: er, á, kétezer-huszonhat, ezerszáznyolcvanhét.")], hh.megbizas())
    assert jel.startswith("**Megbízó:** Kende Tamás\n**Számlaszám:** RA-2026-1187") and "ER-2026" not in jel
    assert "hallás szerint" in kapott["system"]


# ── (3) a helyi Whisper GPU-n ──

def test_a_fül_megkapja_a_cuda12_konyvtarakat(tmp_path, monkeypatch):
    monkeypatch.setattr(hh, "CUDA12", tmp_path)
    assert "LD_LIBRARY_PATH" not in hh.whisper_kornyezet({"PATH": "/bin"})
    (tmp_path / "cublas").mkdir()
    (tmp_path / "cudnn").mkdir()
    env = hh.whisper_kornyezet({"PATH": "/bin", "LD_LIBRARY_PATH": "/regi"})
    assert env["LD_LIBRARY_PATH"] == f"{tmp_path}/cublas:{tmp_path}/cudnn:/regi"


def test_a_betolto_kimondja_miert_nem_gpu():
    m, hol, ok = wm.betolt("large-v3", WhisperModel=_HamisWhisper)
    assert hol == "cpu" and "libcublas.so.12" in ok and isinstance(m, _HamisWhisper)


# ── (4) az (a) úton nincs saját küszöb ──

def test_az_elo_uton_a_szerver_erzekel_es_a_kod_nem_kapuz():
    for vad in ("server", "semantic"):
        td = e.fordulo_erzekeles(e.Beallitas(vad=vad), True)
        assert td["type"] == f"{vad}_vad" and "threshold" not in td and td["interrupt_response"] is True
    b = e.Beallitas()
    halk, hangos = b"\x01\x00" * 480, b"\xff\x7f" * 480
    teljes = e.MikrofonForras(b)
    assert teljes.kuldendo(halk, False) == halk and teljes.kuldendo(hangos, True) == hangos   # nincs kapu
    fel = e.MikrofonForras(b, felduplex=True)
    assert fel.kuldendo(hangos, True) == b.csend_keret and fel.kuldendo(halk, False) == halk


# ── az (a) út hamis szerverrel ──

def _futtat(telefon=False, gyorsitas=15.0, keret=None, **hamis):
    b = e.Beallitas(telefon=telefon, utolso_var_s=6.0)
    ora = e.Ora(gyorsitas)

    async def fut():
        kapcs = e.HamisKapcsolat(ora, atiratok=[s.szoveg for s in e.FORGATOKONYV], ms_per_szo=150, **hamis)
        h = await e.fajl_futas(b, None, keret or e.Keret(max_usd=5.0), szaraz=True, naplo=lambda s: None, ora=ora,
                               kapcs=kapcs, hangok=[e.hangjel(b, 500) for _ in e.FORGATOKONYV])
        return h, kapcs

    return asyncio.run(fut())


@pytest.mark.parametrize("telefon", [False, True])
def test_szaraz_hivas_mer_es_osszevet(telefon):
    h, kapcs = _futtat(telefon)
    elso = kapcs.kapott[0]
    assert elso["type"] == "session.update"
    hang = elso["session"]["audio"]
    assert hang["input"]["format"] == hang["output"]["format"] == (
        {"type": "audio/pcmu"} if telefon else {"type": "audio/pcm", "rate": 24000})
    assert hang["input"]["turn_detection"]["create_response"] is False        # a felvételre még nem felel magától
    # a nyitómondat a kódból, szó szerint
    nyito = next(x for x in kapcs.kapott if x["type"] == "response.create")
    assert mb.nyito_mondat(h.m) in nyito["response"]["instructions"] and nyito["response"]["metadata"] == {"szerep": "nyito"}
    assert h.nyito_egyezes == 1.0
    masodik = next(x for x in kapcs.kapott[1:] if x["type"] == "session.update")["session"]["audio"]
    assert masodik["input"]["turn_detection"]["create_response"] is True          # a nyitómondat után magától felel
    assert masodik["input"]["format"] == hang["input"]["format"] and "output" not in masodik   # a hang nem változik
    # 20 ms-os keretek a munkamenet formátumában
    assert {x["bajt"] for x in kapcs.kapott if x["type"] == "input_audio_buffer.append"} == {160 if telefon else 960}
    # minden sorra mért válasz, 1 mp körül (a hamis szerver: 0,5 mp csend + 0,35 mp)
    assert len(h.fordulok) == len(e.FORGATOKONYV) and all(f.pontos for f in h.fordulok)
    # (felső határ bőven: a gyorsított óra mellett egy terhelt gép akadása is beleférjen)
    assert all(f.keses is not None and 0.6 < f.keses < 2.0 for f in h.fordulok), [f.keses for f in h.fordulok]
    # a közbevágás: az ügynök elhallgat, a levágást a szerver nyugtázza
    kozb = [f for f in h.fordulok if f.kozbevagas]
    assert [f.n for f in kozb] == [4] and kozb[0].levagva_ms and kozb[0].levagas_nyugtazva
    assert any(x["type"] == "conversation.item.truncate" for x in kapcs.kapott)
    assert "letette" in h.vege_ok
    o = e.osszeg(h)
    assert o["usd"] > 0 and o["egy_mp_alatt"] >= 8 and o["visszamondva"] is True
    tabla = e.osszevetes([o])
    assert "(b) lánc, 11-29" in tabla and "1 mp alatti fordulók" in tabla and "Perc ára" in tabla


def test_a_koltesi_hatar_megallitja_a_hivast():
    draga = {"input_tokens": 10, "output_tokens": 100_000, "input_token_details": {"audio_tokens": 10, "text_tokens": 0},
             "output_token_details": {"audio_tokens": 100_000, "text_tokens": 0}}       # 6,4 USD egy válasz
    keret = e.Keret(max_usd=1.0)
    h, _ = _futtat(keret=keret, usage=draga)
    assert "költési határ" in h.vege_ok and len([v for v in h.valaszok.values() if v.statusz]) == 1


def test_ar_szamitas():
    usage = {"input_token_details": {"audio_tokens": 1000, "text_tokens": 2000, "cached_tokens": 1500,
                                     "cached_tokens_details": {"audio_tokens": 500, "text_tokens": 1000}},
             "output_token_details": {"audio_tokens": 1200, "text_tokens": 100}}
    vart = (500 * 32 + 500 * 0.40 + 1000 * 4 + 1000 * 0.40 + 1200 * 64 + 100 * 24) / 1e6
    assert e.valasz_ara(usage, "gpt-realtime-2.1") == pytest.approx(vart)
    assert e.valasz_ara(usage, "gpt-realtime-2.1-mini-2026-12-01") < vart        # a leghosszabb előtag: mini
    assert e.valasz_ara(usage, "ismeretlen-modell") is None
    k = e.Keret()
    k.hozzaad(None)
    k.hozzaad(0.5)
    assert k.ismeretlen == 1 and k.elkoltve == 0.5                                   # ismeretlen ≠ nulla
    assert e.atiras_ara({"type": "duration", "seconds": 60}) == pytest.approx(0.006)


def test_szamjegyek_es_egyezes():
    assert e.szamjegyek("A panaszszám pé, ká, négy, négy, hét, egy.") == "4471"
    assert e.PANASZSZAM_JEGYEK in e.szamjegyek("Visszamondom: PK-4471, jól értettem?")
    assert e.hasonlosag("Jó napot kívánok!", "jó napot kívánok") == 1.0
    assert e.hasonlosag("Jó napot kívánok!", "Viszonthallásra") < 0.5


def test_mikrofonnal_a_beszed_vege_a_szerver_jelzesebol():
    b = e.Beallitas()

    class _Kapcs:
        async def kuld(self, esemeny):
            pass

    async def fut():
        ora = e.Ora()
        h = e.Hivas(_Kapcs(), hh.megbizas(), b, object(), e.VirtualisKimenet(ora, b), ora=ora, keret=e.Keret(),
                    naplo=lambda s: None)
        h.szakasz = "beszelgetes"
        for i in range(100):                                          # 2 mp hang: a keret vége i*0,02 mp-kor
            h.kuldott_ms += 20
            h._t_ms.append(h.kuldott_ms)
            h._t_ido.append(10.0 + (i + 1) * 0.02)
        await h._esemeny({"type": "input_audio_buffer.speech_stopped", "item_id": "u1", "audio_end_ms": 1500})
        return h

    h = asyncio.run(fut())
    f = h.fordulok[0]
    assert not f.pontos and f.beszed_vege == pytest.approx(11.0)        # 1500 − 500 ms csend → 1,0 mp → 11,0
    assert h.var_valaszra is True


def test_kulcs_a_kornyezetbol_majd_a_railwaybol(monkeypatch):
    monkeypatch.setattr(hh, "_kulcs_fajlbol", lambda *a: "")
    monkeypatch.setattr(hh, "railway_valtozo", lambda nev: "sk-railway" if nev == "OPENAI_API_KEY" else "")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-kornyezet")
    assert hh.openai_kulcs() == "sk-kornyezet"
    monkeypatch.delenv("OPENAI_API_KEY")
    assert hh.openai_kulcs() == "sk-railway"
    monkeypatch.setattr(hh, "railway_valtozo", lambda nev: "")
    with pytest.raises(SystemExit, match="--szaraz"):
        e.openai_kulcs_vagy_kilep()


def test_vallalas_megfelelese_a_kode():
    m = hh.megbizas()
    jo = e.megfeleles_sor(m, (mb.Ajanlat(hivott="x", szam="", idezet="díjmentes cserét vállalunk"), "dijmentes_csere",
                              "harminc nap"))
    assert "belefér" in jo and "harminc nap" in jo
    rossz = e.megfeleles_sor(m, (mb.Ajanlat(hivott="x", szam="", idezet="levásárolhatják"), "levasarlas", ""))
    assert "NEM fér bele" in rossz and "levasarlas" in rossz
    elolegre = e.megfeleles_sor(m, (mb.Ajanlat(hivott="x", szam="", feltetel="előleg kell"), "dijmentes_csere", ""))
    assert "NEM fér bele" in elolegre and "előleg" in elolegre
    assert "nem sikerült kinyerni" in e.megfeleles_sor(m, None)
