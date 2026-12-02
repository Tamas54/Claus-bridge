"""A KAPU ÉS A NYOM (2026-11-29, 01): a kapu jelent a kör nyomának, a tanuló a kapuban — hálózat nélkül.

Amit ezek a tesztek őriznek (a 01-es prompt elfogadásából a kapura eső rész):
  1. egy körön belüli Anthropic-hívás után a nyomon helyes a szint, a táblaszint, a modell, az ár és a tokenek; a
     csonkolás miatti újrapróbálás minden fizetett hívása számít, de csonkának csak a VÉGÜL csonkán átadott válasz;
  2. a SiliconFlow-ág (`llm_kapu.nyom_sf`) a kért és a válaszoló modellből ad szintet, árat, tartalék- és csonka-jelet;
     a kínai modellű kör nyoma is rögzül;
  3. `TANULO_MOD=ki` és `arnyek` mellett egy rögzített kéréssorozat kérései BITRE azonosak a tanuló nélküli kapuéval —
     akkor is, ha a tárolt tábla eltérést javasol (árnyékban csak megjegyzés lesz);
  4. `TANULO_MOD=el` mellett a nem védett osztály lejjebb megy, a védett (stratégiai, Nachtschicht, tanács) SOHA —
     kézzel hamisított „le” döntéssel sem;
  5. kötött modellnél, batch-ben és kimerült stratégiai keretnél a tanuló nem szól bele;
  6. a nyomtár kiesése (rossz DSN) nem állít meg kört: a válasz megjön, a naplóban egy figyelmeztetés;
  7. adatvédelem: a nyom táblát csak a megengedett modulok olvassák; prompt-építő modul nem.

Az Anthropic-hívást (`llm_kapu._kuld` / `_parse`) mindenhol hamisítjuk, a `tests/test_llm_kapu.py` mintájára.
"""
import asyncio
import json
import logging
import os
import pathlib
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from anthropic.types.beta import BetaMessage

import llm_kapu as k
import nyom
import pgtar
import tanulo
from nyom import MemNyomtar


def _run(coro):
    return asyncio.run(coro)


USAGE = {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 200, "cache_creation_input_tokens": 50}


def _msg(content, stop="end_turn", model="claude-haiku-5-5", usage=None):
    return BetaMessage.model_validate({
        "id": "msg_teszt", "type": "message", "role": "assistant", "model": model, "content": content,
        "stop_reason": stop, "stop_sequence": None, "usage": usage or dict(USAGE)})


class Visszhang:
    """Hamis Anthropic: minden hívásra a KÉRT modell nevében felel (vagy a megadott sorból), és naplózza a kéréseket."""

    def __init__(self, sor=None):
        self.sor = list(sor or [])
        self.calls = []

    async def __call__(self, kw):
        self.calls.append(json.loads(json.dumps(kw, default=str)))
        if self.sor:
            return self.sor.pop(0)
        return _msg([{"type": "text", "text": f"válasz ({kw['model']})"}], model=kw["model"])


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for nev in pgtar.DSN_VALTOZOK:
        monkeypatch.delenv(nev, raising=False)
    for nev in ("TANULO_MOD", "TANULO_FELFEDEZES", "STRATEGIAI_NAPI_KERET_USD"):
        monkeypatch.delenv(nev, raising=False)
    monkeypatch.setattr(k, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    monkeypatch.setattr(k, "_STRATEGIAI", {"nap": "", "usd": 0.0, "hivasok": 0})
    monkeypatch.setattr(nyom, "_MEM", MemNyomtar())
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setitem(tanulo._GYORSTAR, "tabla", None)
    monkeypatch.setitem(tanulo._GYORSTAR, "olvasva", 0.0)
    k._GONDOLAT_TAR.clear()
    yield
    k._GONDOLAT_TAR.clear()
    nyom.urit(5)


@pytest.fixture
def kulcs(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")


def _wire(monkeypatch, sor=None) -> Visszhang:
    fake = Visszhang(sor)
    monkeypatch.setattr(k, "_kuld", fake)
    return fake


def _payload(szoveg, model=""):
    return {"model": model, "messages": [{"role": "system", "content": "Te a Bridge al-ügynöke vagy."},
                                         {"role": "user", "content": szoveg}]}


def _tabla_ir(*dontesek: tanulo.Dontes) -> None:
    """A tárolt tanuló-tábla (a kv-táron át, ahogy a `frissit` írja), és a gyorstár ürítése."""
    t = tanulo.Tabla(keszult=1.0, nyomok=999, dontesek={d.osztaly: d for d in dontesek})
    pgtar.kv().ir(tanulo.TABLA_KULCS, t.szotar())
    tanulo._GYORSTAR.update(tabla=None, olvasva=0.0)


def _dontes(purpose, szoveg, javasolt, irany):
    osztaly = nyom.osztalyoz(purpose, szoveg)
    tabla_szint = k.szint_valaszt(_payload(szoveg), purpose)[0]
    return tanulo.Dontes(osztaly=osztaly, tabla_szint=tabla_szint, javasolt=javasolt, irany=irany, indok="teszt")


# ── 1. AZ ANTHROPIC-ÁG A NYOMBAN ──────────────────────────────────────────

def test_korbeli_kapuhivas_nyoma(monkeypatch, kulcs):
    _wire(monkeypatch)
    tar = MemNyomtar()

    async def kor():
        with nyom.kor("feldwebel/telegram", "Szia, mi újság?", beszelgetes="telegram:42", tar=tar) as gy:
            d, e, _ = await k.chat(_payload("Szia, mi újság?"), purpose="feldwebel/telegram")
            gy.valasz = k.valasz_szoveg(d)
    _run(kor())
    (n,) = tar.listaz()
    # a nyom 6 tizedesre kerekít (`Gyujto.lezar`)
    elvart_usd = (1000 * 0.10 + 100 * 0.50 + 200 * 0.01 + 50 * 0.125) / 1_000_000
    assert (n.szint, n.tabla_szint, n.modell, n.hivasok) == ("olcso", "olcso", "claude-haiku-5-5", 1)
    assert n.usd == pytest.approx(elvart_usd, abs=1e-6) and (n.be_token, n.ki_token) == (1250, 100)
    assert n.osztaly == "feldwebel|csevej" and n.kimenet == 1.0 and "csonka" not in n.jelek
    assert n.beszelgetes == "telegram:42"


def test_csonkolas_ujraproba_ket_fizetett_hivas_es_csak_a_vegso_csonka_szamit(monkeypatch, kulcs):
    """Az újrapróbálás minden fizetett hívása egy `hivas` (a gyűjtő összegez); csonka csak a VÉGÜL csonkán átadott
    válasz („… keretén is csonkolt”) — a köztes, sikeresen újrapróbált csonkolás nem."""
    tar = MemNyomtar()

    def kor(sor):
        _wire(monkeypatch, sor)

        async def _k():
            with nyom.kor("ugynok/3/futas", "Írd meg a tételt", tar=tar) as gy:
                d, e, notes = await k.chat({**_payload("Írd meg a tételt"), "max_tokens": 8000},
                                           purpose="ugynok/3/futas")
                gy.valasz = k.valasz_szoveg(d)
                return notes
        return _run(_k())

    son = "claude-sonnet-5-5"
    notes = kor([_msg([{"type": "text", "text": "fél"}], stop="max_tokens", model=son),
                 _msg([{"type": "text", "text": "egész"}], model=son)])
    assert any("KEVÉS" in n for n in notes)
    n = tar.listaz()[-1]
    egy = k.koltes_usd(_msg([], model=son).usage, son)
    assert n.hivasok == 2 and n.usd == pytest.approx(2 * egy, abs=1e-6) and n.ki_token == 200
    assert "csonka" not in n.jelek and n.kimenet == 1.0

    notes = kor([_msg([{"type": "text", "text": "fél"}], stop="max_tokens", model=son),
                 _msg([{"type": "text", "text": "még mindig fél"}], stop="max_tokens", model=son)])
    assert any("is csonkolt" in n for n in notes)
    n = tar.listaz()[-1]
    assert n.hivasok == 2 and n.jelek["csonka"] is True and n.kimenet == 0.5
    assert (n.szint, n.tabla_szint, n.modell) == ("kozep", "kozep", son)


def test_szerveroldali_tartalek_jele_es_a_valaszolo_modell(monkeypatch, kulcs):
    _wire(monkeypatch, [_msg([{"type": "text", "text": "válasz"}], model="claude-opus-4-8", usage={
        "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "iterations": [{"type": "message", "model": "claude-opus-5-5", "input_tokens": 1000, "output_tokens": 0,
                        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
                       {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 1000,
                        "output_tokens": 10, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}]})])
    tar = MemNyomtar()

    async def kor():
        with nyom.kor("ai_query/kimi/synth", "Foglald össze", tar=tar) as gy:
            d, e, notes = await k.chat(_payload("Foglald össze"), purpose="ai_query/kimi/synth")
            gy.valasz = k.valasz_szoveg(d)
            return notes
    notes = _run(kor())
    assert any("MODELLVÁLTÁS (Anthropic-tartalék)" in n for n in notes)
    (n,) = tar.listaz()
    assert n.jelek["tartalek"] is True and n.modell == "claude-opus-4-8" and (n.szint, n.tabla_szint) == ("okos", "okos")


def test_strukturalt_hivas_is_jelent(monkeypatch, kulcs):
    from pydantic import BaseModel

    class S(BaseModel):
        a: int

    class P:
        stop_reason = "end_turn"
        parsed_output = S(a=1)
        model = "claude-haiku-5-5"
        usage = type("U", (), {"input_tokens": 300, "output_tokens": 10, "cache_read_input_tokens": 0,
                               "cache_creation_input_tokens": 0, "iterations": None})

    async def fake_parse(kw):
        return P
    monkeypatch.setattr(k, "_parse", fake_parse)
    tar = MemNyomtar()
    with nyom.kor("szandek/telegram", "élesítsd", tar=tar) as gy:
        obj, err = _run(k.strukturalt("rendszer", "szöveg", S, purpose="szandek/telegram"))
        gy.valasz = str(obj.a)
    (n,) = tar.listaz()
    assert (n.szint, n.tabla_szint, n.modell, n.hivasok, n.be_token, n.ki_token) == (
        "olcso", "olcso", "claude-haiku-5-5", 1, 300, 10)


def test_kor_nelkul_a_kapu_nyoma_nema(monkeypatch, kulcs):
    _wire(monkeypatch)
    d, e, _ = _run(k.chat(_payload("szia"), purpose="feldwebel/telegram"))
    assert e is None and nyom.aktiv() is None and nyom.nyomtar().listaz() == []


# ── 2. A SILICONFLOW-ÁG: nyom_sf ──────────────────────────────────────────

def _sf(model, *, finish="stop", be=1000, ki=200, **extra):
    return {"model": model, "usage": {"prompt_tokens": be, "completion_tokens": ki},
            "choices": [{"message": {"content": "válasz"}, "finish_reason": finish}], **extra}


def _sf_kor(data, kert, notes, *, csak_claude=False):
    tar = MemNyomtar()
    with nyom.kor("dispatch/kimi", "Mi a véleményed?", csak_claude=csak_claude, tar=tar) as gy:
        k.nyom_sf(data, kert, notes)
        gy.valasz = "válasz"
    (n,) = tar.listaz()
    return n


def test_nyom_sf_kinai_modellu_kor_nyoma_rogzul():
    n = _sf_kor(_sf("moonshotai/Kimi-K3.1-Pro"), "moonshotai/Kimi-K3.1-Pro", [])
    assert (n.modell, n.szint, n.tabla_szint, n.hivasok) == ("moonshotai/Kimi-K3.1-Pro", "kozep", "kozep", 1)
    assert n.usd == pytest.approx((1000 * 2.70 + 200 * 13.50) / 1_000_000, abs=1e-6) and (n.be_token, n.ki_token) == (1000, 200)
    assert not n.jelek.get("tartalek") and not n.jelek.get("csonka") and n.kimenet == 1.0


def test_nyom_sf_modellvaltas_a_lancon_tartalek_es_a_valaszolo_szintje():
    notes = ["MODELLVÁLTÁS: a kért `moonshotai/Kimi-K3.1-Pro` nem volt elérhető (server_error), a választ "
             "`deepseek-ai/DeepSeek-V4-Pro-0813` adta"]
    n = _sf_kor(_sf("deepseek-ai/DeepSeek-V4-Pro-0813"), "moonshotai/Kimi-K3.1-Pro", notes)
    assert (n.szint, n.tabla_szint, n.modell) == ("okos", "kozep", "deepseek-ai/DeepSeek-V4-Pro-0813")
    assert n.jelek["tartalek"] is True and n.kimenet == 0.9
    # jegyzet nélkül is: a válaszoló azonosítója más, mint a kérté
    assert _sf_kor(_sf("zai-org/GLM-5.3"), "moonshotai/Kimi-K3.1-Pro", []).jelek["tartalek"] is True
    # aliasra kért modellnél (kimi) az azonosító nem vethető össze: csak a jegyzet dönt
    assert not _sf_kor(_sf("moonshotai/Kimi-K3.1-Pro"), "kimi", []).jelek.get("tartalek")


@pytest.mark.parametrize("jegyzet", [
    "ANTHROPIC-KIESÉS (havi_keret: az Anthropic havi kerete elérve) — a választ a SiliconFlow adja (`kimi`)",
])
def test_nyom_sf_anthropic_kieses_utani_sf_valasz_tartalek(jegyzet):
    assert _sf_kor(_sf("moonshotai/Kimi-K3.1-Pro"), "moonshotai/Kimi-K3.1-Pro", [jegyzet]).jelek["tartalek"] is True


@pytest.mark.parametrize("data,notes,csonka", [
    (_sf("zai-org/GLM-5.3-Flash", finish="length"), [], True),
    (_sf("zai-org/GLM-5.3-Flash"), ["a válasz a(z) `zai-org/GLM-5.3-Flash` 16000 tokenes keretén is csonkolt "
                                    "(legfeljebb egy újrapróbálás) — CSONKA válasz"], True),
    (_sf("zai-org/GLM-5.3-Flash"), ["a(z) `zai-org/GLM-5.3-Flash` újrapróbálása nem sikerült — a korábbi CSONKA "
                                    "válasz megy tovább"], True),
    # a köztes, sikeresen újrapróbált csonkolás nem csonka válasz
    (_sf("zai-org/GLM-5.3-Flash"), ["a 8000 tokenes keret KEVÉS volt a(z) `zai-org/GLM-5.3-Flash`-nek (csonkolt "
                                    "válasz) — 16000-re emelve, újrapróbálva (egyszer)"], False),
])
def test_nyom_sf_csonka_jel(data, notes, csonka):
    n = _sf_kor(data, "zai-org/GLM-5.3-Flash", notes)
    assert bool(n.jelek.get("csonka")) is csonka and (n.szint, n.tabla_szint) == ("olcso", "olcso")


def test_nyom_sf_ismeretlen_modell_az_alap_szint_es_a_legdragabb_ar():
    n = _sf_kor(_sf("valami/Uj-Modell"), "valami/Uj-Modell", [])
    assert (n.szint, n.tabla_szint) == (k._TABLA_SZINT["alap"], k._TABLA_SZINT["alap"])
    assert n.usd == pytest.approx((1000 * k.SF_ISMERETLEN_AR[0] + 200 * k.SF_ISMERETLEN_AR[1]) / 1_000_000, abs=1e-6)
    # `model` nélküli válasz: a kért modell szintje és ára
    n = _sf_kor({"usage": {"prompt_tokens": 1000, "completion_tokens": 0}, "choices": [{"message": {}}]},
                "zai-org/GLM-5.3-Flash", [])
    assert n.szint == "olcso" and n.modell == "zai-org/GLM-5.3-Flash" and n.usd == pytest.approx(0.15 / 1000, abs=1e-6)


def test_nyom_sf_anthropic_valasznal_nem_szamol_ketszer_csak_a_valtast_jelzi(monkeypatch, kulcs):
    """Az `sf_chat` SiliconFlow-kiesés után az Anthropicot hívja: azt a kapu `_konyvel`-je jelenti; a `nyom_sf` erre a
    válaszra csak a váltás jelét teszi a körre (nem ad új hívást)."""
    _wire(monkeypatch)
    tar = MemNyomtar()

    async def kor():
        with nyom.kor("dispatch/kimi", "Mi a véleményed?", tar=tar) as gy:
            d, e, notes = await k.chat(_payload("Mi a véleményed?", "moonshotai/Kimi-K3.1-Pro"), purpose="dispatch/kimi")
            k.nyom_sf(d, "moonshotai/Kimi-K3.1-Pro", notes + ["SILICONFLOW-KIESÉS (payment) — a választ az Anthropic adja"])
            gy.valasz = k.valasz_szoveg(d)
    _run(kor())
    (n,) = tar.listaz()
    assert n.hivasok == 1 and n.modell.startswith("claude-") and n.jelek["tartalek"] is True


def test_nyom_sf_sosem_dob_es_kor_nelkul_nema():
    k.nyom_sf(_sf("moonshotai/Kimi-K3.1-Pro"), "kimi", [])         # kör nélkül
    with nyom.kor("x", "y", tar=MemNyomtar()) as gy:
        for rossz in (None, "nem szótár", {"choices": "rossz"}, {"usage": "rossz", "model": 5}, {"choices": [None]}):
            k.nyom_sf(rossz, None, None)
        gy.valasz = "ok"


# ── 3. TANULÓ: ki / árnyék → a kérések bitre azonosak ───────────────────

SOROZAT = [
    ("feldwebel/telegram", "Szia, mi újság?"),
    ("feldwebel/telegram", "Elemezd alaposan a mai briefet"),
    ("feldwebel/telegram", "Mit tegyek, felmondott a bérlő?"),
    ("ugynok/3/futas", "Mennyi az euró árfolyama?"),
    ("email_triage/besorolas", "Számla érkezett a szolgáltatótól"),
    ("strategiai/reggeli/terv", "Mi a mai helyzetkép?"),
    ("feldwebel/strategiai/telegram", "Értékeld a helyzetet"),
    ("nachtschicht/terv", "Mit kér holnap a Kommandant?"),
    ("nachtschicht/munka", "Készítsd el a háttéranyagot"),
    ("ai_query/kimi/synth", "Foglald össze a három választ"),
    ("levelterv/draft_reply", "Írj neki választ"),
]


def _elteres_tabla() -> None:
    """Minden sorozat-osztályra eltérő javaslat: okos → közép (le), olcsó → közép (fel), közép → olcsó (le)."""
    dontesek = []
    for purpose, szoveg in SOROZAT:
        sz = k.szint_valaszt(_payload(szoveg), purpose)[0]
        javasolt, irany = {"okos": ("kozep", "le"), "olcso": ("kozep", "fel"), "kozep": ("olcso", "le")}[sz]
        dontesek.append(_dontes(purpose, szoveg, javasolt, irany))
    _tabla_ir(*dontesek)


def _sorozat(monkeypatch, tar: MemNyomtar | None = None) -> tuple[list, list]:
    fake = _wire(monkeypatch)
    jegyzetek = []
    for purpose, szoveg in SOROZAT:
        with nyom.kor(purpose, szoveg, tar=tar or MemNyomtar()) as gy:
            d, e, notes = _run(k.chat(_payload(szoveg), purpose=purpose))
            assert e is None
            gy.valasz = k.valasz_szoveg(d)
        jegyzetek += notes
    k._GONDOLAT_TAR.clear()
    return fake.calls, jegyzetek


@pytest.mark.parametrize("mod", ["ki", "arnyek"])
def test_ki_es_arnyek_modban_a_keresek_bitre_azonosak_a_tanulo_nelkulivel(monkeypatch, kulcs, mod):
    _elteres_tabla()
    with monkeypatch.context() as m:
        m.setattr(k, "_tanulo_szint", lambda payload, purpose, szint, indok, notes: (szint, indok))
        alap, _ = _sorozat(monkeypatch)            # a tanuló nélküli kapu
    monkeypatch.setenv("TANULO_MOD", mod)
    tar = MemNyomtar()
    kapott, jegyzetek = _sorozat(monkeypatch, tar)
    assert kapott == alap
    assert [c["model"] for c in kapott] == [k.SZINTEK[k.szint_valaszt(_payload(s), p)[0]]["modell"] for p, s in SOROZAT]
    # a válaszon semmi nem változik: a `notes`-ot a Feldwebel a válasz alá írja, oda árnyékban nem kerül tanuló-jegyzet
    assert [n for n in jegyzetek if n.startswith("tanulo")] == []
    arnyek = [n.jelek["tanulo"] for n in tar.listaz() if "tanulo" in n.jelek]
    if mod == "ki":
        assert arnyek == []
    else:   # a tábla tényleg szólt: árnyékban a megjegyzés a kör nyomára került, de a kérés nem változott
        assert arnyek and all(a.startswith("tanulo-arnyek:") for a in arnyek)


# ── 4. TANULÓ ÉLESBEN: le igen, a védett soha ───────────────────────────

def test_el_modban_a_nem_vedett_osztaly_lejjebb_megy(monkeypatch, kulcs):
    monkeypatch.setenv("TANULO_MOD", "el")
    _tabla_ir(_dontes("ugynok/3/futas", "Mennyi az euró árfolyama?", "olcso", "le"))
    fake = _wire(monkeypatch)
    tar = MemNyomtar()
    with nyom.kor("ugynok/3/futas", "Mennyi az euró árfolyama?", tar=tar) as gy:
        d, e, notes = _run(k.chat(_payload("Mennyi az euró árfolyama?"), purpose="ugynok/3/futas"))
        gy.valasz = k.valasz_szoveg(d)
    assert fake.calls[0]["model"] == "claude-haiku-5-5"
    assert any(n.startswith("tanulo:le(") for n in notes)                 # néma modellváltás nincs
    (n,) = tar.listaz()
    assert (n.szint, n.tabla_szint, n.modell) == ("olcso", "kozep", "claude-haiku-5-5")


VEDETT = [
    ("strategiai/reggeli/terv", "Mi a mai helyzetkép?", "olcso"),
    ("feldwebel/strategiai/telegram", "Értékeld a helyzetet", "kozep"),
    ("nachtschicht/terv", "Mit kér holnap a Kommandant?", "kozep"),
    ("nachtschicht/munka", "Készítsd el a háttéranyagot", "olcso"),
    ("feldwebel/telegram", "Mit tegyek, felmondott a bérlő?", "olcso"),
    ("ugynok/3/futas", "Véleményezd a szerződést", "olcso"),
]


@pytest.mark.parametrize("purpose,szoveg,hamis", VEDETT)
def test_el_modban_a_vedett_osztaly_soha_nem_megy_lejjebb(monkeypatch, kulcs, caplog, purpose, szoveg, hamis):
    """Kézzel hamisított „le” döntés a tárolt táblában (a `dont` ilyet védettre nem ad): a kapu akkor sem megy lejjebb,
    és a felfedezés sem viszi le (25%)."""
    osztaly = nyom.osztalyoz(purpose, szoveg)
    assert tanulo.vedett(osztaly), osztaly
    monkeypatch.setenv("TANULO_MOD", "el")
    monkeypatch.setenv("TANULO_FELFEDEZES", "25")
    _tabla_ir(_dontes(purpose, szoveg, hamis, "le"))
    tabla_modell = k.SZINTEK[k.szint_valaszt(_payload(szoveg), purpose)[0]]["modell"]
    fake = _wire(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="tanulo"):
        for i in range(12):
            with nyom.kor(purpose, szoveg, kor_id=f"vedett-{i}", tar=MemNyomtar()) as gy:
                d, e, notes = _run(k.chat(_payload(szoveg), purpose=purpose))
                gy.valasz = k.valasz_szoveg(d)
            assert not any(n.startswith("tanulo") for n in notes)
    assert {c["model"] for c in fake.calls} == {tabla_modell}
    assert any("VÉDETT" in r.getMessage() for r in caplog.records)


def test_el_modban_ismeretlen_javasolt_szint_a_tablat_hagyja(monkeypatch, kulcs):
    monkeypatch.setenv("TANULO_MOD", "el")
    _tabla_ir(_dontes("ugynok/3/futas", "Mennyi az euró árfolyama?", "szuper", "le"))
    fake = _wire(monkeypatch)
    d, e, notes = _run(k.chat(_payload("Mennyi az euró árfolyama?"), purpose="ugynok/3/futas"))
    assert e is None and fake.calls[0]["model"] == "claude-sonnet-5-5"


# ── 5. A TANULÓ NEM SZÓL BELE: kötött modell, batch, kimerült stratégiai keret ──

@pytest.fixture
def tanulo_figyelo(monkeypatch):
    hivasok = []

    def figyel(osztaly, tabla_szint, *, kor_id="", t=None):
        hivasok.append(osztaly)
        return "olcso", "tanulo:le(teszt)"
    monkeypatch.setattr(tanulo, "szint", figyel)
    monkeypatch.setenv("TANULO_MOD", "el")
    return hivasok


def test_a_tanulo_rendes_kerdesnel_szol(monkeypatch, kulcs, tanulo_figyelo):
    fake = _wire(monkeypatch)
    _run(k.chat(_payload("Elemezd alaposan a mai briefet"), purpose="feldwebel/telegram"))
    assert tanulo_figyelo == ["feldwebel|elemzes"] and fake.calls[0]["model"] == "claude-haiku-5-5"


def test_kotott_modellnel_a_tanulo_nem_szol(monkeypatch, kulcs, tanulo_figyelo):
    fake = _wire(monkeypatch)
    _run(k.chat(_payload("Elemezd alaposan a mai briefet"), purpose="szim/backteszt", modell="claude-opus-5-5"))
    assert tanulo_figyelo == [] and fake.calls[0]["model"] == "claude-opus-5-5"


def test_batchben_a_tanulo_nem_szol(monkeypatch, kulcs, tanulo_figyelo):
    fake = _wire(monkeypatch)
    lejart = k.BatchMenet(datetime.now(timezone.utc) - timedelta(hours=1))      # a batch rögtön sima útra vált
    d, e, notes = _run(k.chat(_payload("Készítsd el a háttéranyagot"), purpose="nachtschicht/munka", batch=lejart))
    assert e is None and tanulo_figyelo == [] and fake.calls[0]["model"] == "claude-sonnet-5-5"
    assert any("BATCH-TARTALÉK" in n for n in notes)


def test_kimerult_strategiai_keretnel_a_tanulo_nem_szol(monkeypatch, kulcs, tanulo_figyelo):
    monkeypatch.setenv("STRATEGIAI_NAPI_KERET_USD", "0")
    assert k.strategiai_kimerult()
    fake = _wire(monkeypatch)
    _run(k.chat(_payload("Elemezd alaposan a mai briefet"), purpose="feldwebel/telegram"))
    assert tanulo_figyelo == [] and fake.calls[0]["model"] == "claude-sonnet-5-5"


def test_a_tanulo_hibaja_a_kezi_tablat_hagyja(monkeypatch, kulcs, caplog):
    def rossz(*a, **kw):
        raise RuntimeError("elromlott")
    monkeypatch.setattr(tanulo, "szint", rossz)
    fake = _wire(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="llm_kapu"):
        d, e, _ = _run(k.chat(_payload("Elemezd alaposan a mai briefet"), purpose="feldwebel/telegram"))
    assert e is None and fake.calls[0]["model"] == "claude-sonnet-5-5"
    assert any("a tanuló nem szólhatott" in r.getMessage() for r in caplog.records)


# ── 6. A NYOMTÁR KIESÉSE ──────────────────────────────────────────────────

def test_rossz_dsn_mellett_a_kor_lefut_es_egy_figyelmeztetes_marad(monkeypatch, kulcs, caplog):
    monkeypatch.setenv("BRIDGE_PG_DSN", "postgresql://x:y@127.0.0.1:1/z")
    assert pgtar.van() and isinstance(nyom.nyomtar(), nyom.PgNyomtar)
    _wire(monkeypatch)
    with caplog.at_level(logging.WARNING):
        with nyom.kor("feldwebel/telegram", "Szia, mi újság?", beszelgetes="telegram:1") as gy:
            d, e, _ = _run(k.chat(_payload("Szia, mi újság?"), purpose="feldwebel/telegram"))
            gy.valasz = k.valasz_szoveg(d)
        assert nyom.urit(10)
    assert e is None and gy.valasz.startswith("válasz")
    nyom_figy = [r for r in caplog.records if r.name == "nyom" and r.levelno == logging.WARNING]
    assert len(nyom_figy) == 1 and "rögzítése nem sikerült" in nyom_figy[0].getMessage()
    # a tanuló táblája sem olvasható — az is csak figyelmeztetés, a kézi tábla dönt
    assert all(r.levelno <= logging.WARNING for r in caplog.records)


# ── 7. ADATVÉDELEM: a nyomot csak a megengedett modulok olvassák ───────────

GYOKER = pathlib.Path(__file__).resolve().parent.parent
KIHAGYOTT_MAPPAK = {".claude", ".git", "tests", ".venv", "venv", "node_modules", "__pycache__", "atvett"}
#: a nyom tábla SQL-je csak a nyomtárban él (más modul a `nyom.nyomtar()`-on át jut hozzá)
NYOM_SQL = re.compile(r"\b(FROM|JOIN|UPDATE|INTO)\s+nyom\b", re.IGNORECASE)
NYOMTAR = re.compile(r"\bnyomtar\s*\(|\bPgNyomtar\b|\bMemNyomtar\b|\bnyom\._MEM\b")
#: aki a nyomtárhoz nyúlhat, és miért. Az új sor csak indokkal.
NYOMTAR_ENGEDETT = {
    "nyom.py": "maga a nyomtár",
    "hasznalat_jel.py": "12-02 (tanulókör H3-horga): „ezt háromszor kérte kézzel” — determinisztikus, LLM nélkül; a "
                        "kérdésekből csak a hasonlóság számít, a javaslat-kártyára a kitakart, 80 karakteres cím megy, "
                        "modellhez semmi (a promptot építő tanulokor.py a nyomhoz nem nyúl)",
    "hasznalat.py": "12-02 (h4, a Hermes insights-a): a használati jelentés — eszközönkénti, osztályonkénti, modellenkénti "
                    "számok, költség, idő; a kérdésszöveg NEM kerül ki, modellhez semmi (a Kassza, a Pult és a heti "
                    "Faber-bemenet: siabot_bekotes)",
    "tanulo.py": "a tanuló: determinisztikus tábla a nyomokból, LLM nélkül",
    "tanulo_bekotes.py": "az éjszakai frissítés, a heti jelentés és a kabin-kártya adata (összesítés, kérdésszöveg nélkül)",
    "ui_kabin.py": "a kabin 👍/👎 visszajelzése (`visszajelez`)",
    "csatornak.py": "a következő üzenet jele az előző körre (`utolso`, `visszajelez_utolso`)",
    "server.py": "a kör eleji visszajelzés (01/4: `utolso`, `visszajelez_utolso`)",
    "bizalom.py": "a kabin „Mit tettem” lapja: csak a bizalmi kapu jelével bíró körök (`listaz_jellel`), kérdésszöveg "
                  "nélkül",
    "elokeszites.py": "a 08/A mérése (a prompt kéri: „a nyomból”): csak a saját körei az `elokeszites` jellel "
                      "(`listaz_jellel`), azokból csak számok a kabinnak; és a Kommandant jele a megfigyelő körére "
                      "(`visszajelez`). A nyom tartalma promptba nem kerül",
    "erintettseg.py": "a 15 visszamérése (a prompt kéri: „a nyomból”): csak a saját körei az `erintettseg` jellel "
                      "(`listaz_jellel`), azokból csak számok (körök, hívások, költés) a kabinnak és a mérésnek; a "
                      "Kommandant jele az ügyén át (`elokeszites.dont`). A nyom tartalma promptba nem kerül",
}
#: tömeges olvasás (`listaz`: sok kör kérdésszövege) csak a tanuló moduljaiban
TOMEGES_ENGEDETT = {"nyom.py", "tanulo.py", "tanulo_bekotes.py", "hasznalat_jel.py", "hasznalat.py"}
#: prompt-építők és a SiliconFlow-kontextus építői: ezek a nyomhoz semmilyen úton nem nyúlnak
PROMPT_EPITOK = ("feldwebel/briefing.py", "feldwebel/responder.py", "feldwebel/history.py", "futar_kliens.py",
                 "feladat_ugynok.py", "nachtschicht.py", "strategiai.py", "youngereka_chat.py")


def _sajat_fajlok():
    for gyoker, mappak, fajlok in os.walk(GYOKER):
        mappak[:] = [m for m in mappak if m not in KIHAGYOTT_MAPPAK]
        for f in fajlok:
            if f.endswith(".py"):
                ut = pathlib.Path(gyoker) / f
                try:
                    yield ut.relative_to(GYOKER).as_posix(), ut.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue


def test_a_nyom_tabla_sqlje_csak_a_nyomtarban_van():
    sertes = [rel for rel, forras in _sajat_fajlok() if rel != "nyom.py" and NYOM_SQL.search(forras)]
    assert not sertes, f"a `nyom` táblát közvetlen SQL-lel olvassa: {sertes} — a `nyom.nyomtar()`-on át kell"


def test_a_nyomtarhoz_csak_a_megengedett_modulok_nyulnak():
    sertes, tomeges = [], []
    for rel, forras in _sajat_fajlok():
        if not NYOMTAR.search(forras):
            continue
        if rel not in NYOMTAR_ENGEDETT:
            sertes.append(rel)
        elif rel not in TOMEGES_ENGEDETT and re.search(r"\.listaz\s*\(", forras):
            tomeges.append(rel)
    assert not sertes, f"a nyomtárhoz nyúl (nincs a NYOMTAR_ENGEDETT-ben): {sertes}"
    assert not tomeges, f"tömegesen olvassa a nyomot (`listaz`), pedig csak visszajelzésre kapott engedélyt: {tomeges}"


@pytest.mark.parametrize("rel", PROMPT_EPITOK)
def test_prompt_epito_modul_nem_olvas_nyomot(rel):
    ut = GYOKER / rel
    if not ut.exists():
        pytest.skip(f"{rel} nincs ebben a fában")
    forras = ut.read_text(encoding="utf-8")
    assert not NYOMTAR.search(forras) and not NYOM_SQL.search(forras), rel
    assert "tanulo_bekotes" not in forras and "eljaras_jeloltek" not in forras, rel


def test_a_nyom_tartalma_nem_kerul_siliconflow_kontextusba(monkeypatch):
    """Viselkedési próba a `futar_kliens.SF_KIZARAS_SQL`-tesztek mintájára: egy titkos jelet hordozó kör nyoma a tárban;
    utána egy SiliconFlow-kör (név szerint szólított Kimi) a kapun át — a kért kontextusban a jel nincs ott."""
    tar = nyom.nyomtar()
    with nyom.kor("feldwebel/telegram", "TITKOS-NYOM-JEL: a bérleti szerződésem", beszelgetes="telegram:9", tar=tar) as gy:
        gy.valasz = "ok"
    assert any("TITKOS-NYOM-JEL" in n.kerdes for n in tar.listaz())
    kapott = []

    async def kapu(payload, purpose="", **kw):
        kapott.append(json.dumps(payload, ensure_ascii=False))
        data = _sf("moonshotai/Kimi-K3.1-Pro")
        k.nyom_sf(data, payload.get("model", ""), [])
        return data, None, []
    k.kapu_beallit(kapu)
    with nyom.kor("dispatch/kimi", "Mi a véleményed a piacról?", beszelgetes="telegram:9", tar=tar) as gy:
        d, e, _ = _run(k.kapun(_payload("Mi a véleményed a piacról?", "moonshotai/Kimi-K3.1-Pro"),
                               purpose="dispatch/kimi"))
        gy.valasz = k.valasz_szoveg(d)
    assert kapott and not any("TITKOS-NYOM-JEL" in p for p in kapott)
    assert tar.utolso("telegram:9").modell == "moonshotai/Kimi-K3.1-Pro"     # a kínai modellű kör nyoma megvan


# ── 8. ÉLŐ POSTGRES (eldobható konténer; DSN nélkül kimarad) ───────────────

@pytest.mark.skipif(not os.environ.get("NYOM_TESZT_DSN"), reason="NYOM_TESZT_DSN nincs (eldobható PG)")
def test_pg_hatteriras_es_a_kor_utani_azonnali_visszajelzes(monkeypatch, kulcs):
    """Háttérírás mellett a kör utáni AZONNALI visszajelzés (a kabin 👍/👎, a következő üzenet jele) a friss sort látja:
    a tár olvasója előbb kivárja a háttér-írót (a futó írást is)."""
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["NYOM_TESZT_DSN"])
    _wire(monkeypatch)
    tar = nyom.nyomtar()
    assert isinstance(tar, nyom.PgNyomtar) and tar.hatter
    b = f"kabin:{uuid.uuid4().hex}"
    with nyom.kor("feldwebel/telegram", "Szia, mi újság?", beszelgetes=b) as gy:
        d, e, _ = _run(k.chat(_payload("Szia, mi újság?"), purpose="feldwebel/telegram"))
        gy.valasz = k.valasz_szoveg(d)
    assert tar.visszajelez_utolso(b, -1.0)                       # azonnal, urit nélkül
    n = tar.utolso(b)
    assert n.kor_id == gy.nyom.kor_id and n.visszajelzes == -1.0 and n.modell == "claude-haiku-5-5"
    assert tar.visszajelez(gy.nyom.kor_id, 1.0) and tar.utolso(b).visszajelzes == 1.0
