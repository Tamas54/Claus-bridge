"""H2 (2026-12-02, Hermes 2. hullám) — megállási kapu, bizonyítéknapló, alügynök-fegyelem, teendőlista.

Az átvételi próbák (hamis LLM-mel, hálózat nélkül):
  * a modell „kész”-t mond bizonyíték nélkül → a kapu visszatolja; a második körben a bizonyítékkal átmegy;
  * részellenőrzés után a napló „részben igazolt”-at mond, nem „minden zöld”-et (nem „igazolt”);
  * mélység-2 alügynök-indítás elutasítva; a 11. gyerek elutasítva;
  * bukott gyerek → a szülő zárt hibát kap, a gyerek feladata takarítva;
  * megállt alügynök auto-resume-mal folytatódik;
  * a teendőlista verziója ütközésnél hibát ad.
A Hermes saját tesztjeiből átvett esetek (verification_evidence) a Bridge-felületen.
"""
import asyncio
import json
import os
import sqlite3
import time

import pytest

import alugynok as al
import bizonyiteknaplo as bn
import megallasi_kapu as mk
import nachtschicht as N
import teendolista as tl


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    """Minden teszt saját memória-tárral és alapállású kapcsolókkal."""
    for v in ("MEGALLASI_KAPU", "BIZONYITEKNAPLO", "ALUGYNOK_FEGYELEM", "ALUGYNOK_MAX_MELYSEG", "ALUGYNOK_MAX_GYEREK",
              "ALUGYNOK_SZUNET", "ALUGYNOK_FOLYTATAS", "ALUGYNOK_FOLYTATAS_HATARIDO_PERC"):
        monkeypatch.delenv(v, raising=False)
    bn.beallit(bn.MemNaplo())
    al.beallit_tar(al.MemFolytatasTar())
    al.szunet(False)
    al._ELO.clear()
    mk._PUFFEREK.clear()
    mk._PUFFER_NUDGE.clear()
    bn._NEM_SZAMITOTT.clear()
    yield
    bn.beallit(None)
    al.beallit_tar(None)
    al._ELO.clear()


# ══ hamis kapu (a test_nachtschicht mintája) ═════════════════════════════════════════════════════════════════════

def _valasz(szoveg="", hivasok=None, usd=0.0, modell="claude-sonnet-5-5"):
    msg = {"role": "assistant", "content": szoveg}
    if hivasok:
        msg["tool_calls"] = [{"id": f"t{i}-{time.monotonic_ns()}", "type": "function",
                              "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
                             for i, (n, a) in enumerate(hivasok)]
    return {"model": modell, "koltes_usd": usd,
            "choices": [{"message": msg, "finish_reason": "tool_calls" if hivasok else "stop"}]}


class Kapu:
    def __init__(self, valaszok):
        self.valaszok, self.hivasok = list(valaszok), []

    async def __call__(self, payload, *, purpose="", batch=None):
        self.hivasok.append(json.loads(json.dumps(payload, default=str)))
        v = self.valaszok.pop(0)
        if isinstance(v, Exception):
            raise v
        return v, None, []


def _vegrehajto(kimenetek: dict):
    hivott = []

    async def vh(nev, args, modell=""):
        hivott.append((nev, args))
        return kimenetek.get(nev, json.dumps({"ok": True}))
    vh.hivott = hivott
    return vh


TOOLS = [{"type": "function", "function": {"name": "web_fetch", "description": "x", "parameters": {
    "type": "object", "properties": {"url": {"type": "string"}}}}}]


def _hurok(kapu, vh, munka, **kw):
    return _run(mk.hurok(N._hurok, [{"role": "system", "content": "feladat"}, {"role": "user", "content": "rajta"}],
                         TOOLS, purpose="ugynok/1", szamla=N.Szamla(keret=5.0), chat=kapu, vegrehajto=vh,
                         max_kor=4, munka=munka, **kw))


# ══ 1. A MEGÁLLÁSI KAPU ═════════════════════════════════════════════════════════════════════════════════════════════

def test_kesz_bizonyitek_nelkul_visszatolva_masodik_korben_bizonyitekkal_atmegy(monkeypatch):
    """ÁTVÉTELI PRÓBA: „kész” bizonyíték nélkül → visszatoló üzenet; a második körben eszközzel igazol → átmegy."""
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([
        _valasz("Kész: az alapkamat 6,50% (https://mnb.hu)."),                            # emlékezetből, eszköz nélkül
        _valasz(hivasok=[("web_fetch", {"url": "https://mnb.hu/alapkamat"})]),            # a visszatolás után igazol
        _valasz("Kész: az alapkamat 6,50% — forrás: https://mnb.hu/alapkamat (2026-11-25)."),
    ])
    vh = _vegrehajto({"web_fetch": json.dumps({"szoveg": "Az MNB alapkamata 6,50%."})})
    szoveg, _ = _hurok(kapu, vh, "ugynok:1:1")
    assert "2026-11-25" in szoveg                               # a második, igazolt válasz ment ki
    assert len(kapu.hivasok) == 3 and vh.hivott == [("web_fetch", {"url": "https://mnb.hu/alapkamat"})]
    nudge = kapu.hivasok[1]["messages"][-1]
    assert nudge["role"] == "user" and nudge["content"].startswith("[Rendszer: Késznek mondtad a munkát")
    assert "mondd ki a konkrét akadályt" in nudge["content"]
    assert kapu.hivasok[1]["messages"][-2] == {"role": "assistant", "content": "Kész: az alapkamat 6,50% (https://mnb.hu)."}
    b = mk.lezar("ugynok:1:1")
    assert b["status"] == "passed" and b["nudge"] == 1
    assert b["minosites"] == "részben igazolt"                  # egy letöltött oldal nem „minden zöld”
    assert "részben igazolt" in mk.jelentes_sor(b)


def test_a_visszatolas_legfeljebb_ketszer_utana_a_jelolt_megy(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz("Kész, emlékezetből."), _valasz("Kész, még mindig."), _valasz("Kész, harmadszor.")])
    szoveg, _ = _hurok(kapu, _vegrehajto({}), "ugynok:1:2")
    assert szoveg == "Kész, harmadszor." and len(kapu.hivasok) == 3          # MAX_NUDGE = 2
    assert mk.lezar("ugynok:1:2")["minosites"] == "igazolatlan"


def test_ha_a_visszatolo_kor_keretet_bukik_a_jelolt_valasz_megy(monkeypatch):
    """A Hermes `pending_verification_response`-a: a kapu soha nem nyel el választ."""
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz("Kész: az első válasz."), N.KeretElfogyott("elfogyott")])
    szoveg, _ = _hurok(kapu, _vegrehajto({}), "ugynok:1:3")
    assert szoveg == "Kész: az első válasz."


def test_arnyekban_nincs_visszatolas_csak_a_naplo_tudja(monkeypatch):
    kapu = Kapu([_valasz("Kész: emlékezetből.")])               # alap: árnyék
    szoveg, _ = _hurok(kapu, _vegrehajto({}), "ugynok:1:4")
    assert szoveg == "Kész: emlékezetből." and len(kapu.hivasok) == 1
    b = mk.lezar("ugynok:1:4")
    assert b["visszatolt_volna"] is True and b["mod"] == "arnyek"
    assert mk.jelentes_sor(b) == ""                            # a Kommandant üzenete változatlan


def test_kikapcsolva_a_hurok_erintetlen(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "ki")
    vh = _vegrehajto({})
    assert mk.figyelo(vh, "x") is vh
    kapu = Kapu([_valasz("Kész.")])
    assert _hurok(kapu, vh, "ugynok:1:5")[0] == "Kész." and mk.lezar("ugynok:1:5") == {}


def test_munka_merce_forras_azonosito_nelkul_visszatol(monkeypatch):
    """SIABOT MUNKA-MÉRCE: dolgozott eszközzel, de a válaszban nincs a forrás pontos azonosítója → visszatol."""
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz(hivasok=[("web_fetch", {"url": "https://mnb.hu"})]),
                 _valasz("Kész: az alapkamat 6,50%."),
                 _valasz("Kész: az alapkamat 6,50% (https://mnb.hu, 2026-11-25).")])
    szoveg, _ = _hurok(kapu, _vegrehajto({"web_fetch": "Az alapkamat 6,50%."}), "ugynok:1:6", forras_kell=True)
    assert "https://mnb.hu" in szoveg
    assert "nincs a forrás pontos azonosítója" in kapu.hivasok[2]["messages"][-1]["content"]


def test_nachtschicht_tetel_termek_nelkul_visszamegy_termekkel_igazolt(monkeypatch):
    """A Nachtschicht tételének kért eredménye a termék: „kesz” dokumentum nélkül → visszatol; a dokumentummal teljes."""
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz('{"allapot": "kesz", "osszegzes": "Megírtam."}'),
                 _valasz(hivasok=[("studio_dokumentum", {"cim": "Beadvány", "markdown": "# x"})]),
                 _valasz('{"allapot": "kesz", "osszegzes": "A beadvány kész."}')])
    vh = _vegrehajto({"studio_dokumentum": json.dumps({"file_id": "f1", "edit_url": "https://studio/x"})})
    kesz = lambda sz: (N.json_kivesz(sz) or {}).get("allapot", "kesz") == "kesz"  # noqa: E731
    szoveg, _ = _hurok(kapu, vh, "nachtschicht:j1", termek_kell=True, kesz_allitas=kesz)
    assert "beadvány kész" in szoveg
    assert "TERMÉK" in kapu.hivasok[1]["messages"][-1]["content"]
    b = mk.lezar("nachtschicht:j1")
    assert b["minosites"] == "igazolt" and b["hatokor"] == "full"


def test_nachtschicht_nem_sikerult_nem_kesz_allitas(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    kapu = Kapu([_valasz('{"allapot": "nem_sikerult", "osszegzes": "Nem volt forrás."}')])
    kesz = lambda sz: (N.json_kivesz(sz) or {}).get("allapot", "kesz") == "kesz"  # noqa: E731
    _hurok(kapu, _vegrehajto({}), "nachtschicht:j2", termek_kell=True, kesz_allitas=kesz)
    assert len(kapu.hivasok) == 1                               # nem mondta késznek: nincs mit visszatolni


def test_a_hibas_eszkozkimenet_nem_igazol():
    b = bn.eszkoz_bizonyitek("m", "web_fetch", json.dumps({"error": "403"}), {"url": "https://x"})
    assert b.allapot == bn.BUKOTT
    assert bn.eszkoz_bizonyitek("m", "eszkoztar", "bármi") is None          # a világot nem érintő eszköz
    assert bn.eszkoz_bizonyitek("m", "web_fetch", "   ").allapot == bn.BUKOTT


# ══ 2. A BIZONYÍTÉKNAPLÓ (a Hermes verification_evidence tesztjei a Bridge-felületen) ═════════════════════════════

def test_reszellenorzes_utan_reszben_igazolt_nem_minden_zold():
    """ÁTVÉTELI PRÓBA: a célzott ellenőrzés átment → „részben igazolt”; a teljes futás után lesz „igazolt”."""
    bn.rogzit_parancs("munkasor:7", "pytest tests/test_a.py", 0, "3 passed")
    a = bn.allapot("munkasor:7")
    assert a["status"] == "passed" and a["hatokor"] == "targeted"
    assert a["minosites"] == "részben igazolt" and a["minosites"] != "igazolt"
    assert "a teljes ellenőrzés nem futott" in bn.szoveg(a)
    bn.rogzit_parancs("munkasor:7", "python -m pytest -q", 0, "120 passed")
    assert bn.allapot("munkasor:7")["minosites"] == "igazolt"


def test_a_celzott_futas_nem_irja_felul_a_teljes_bukast_zoldre():
    bn.rogzit_parancs("m:1", "pytest -q", 1, "3 failed")
    bn.rogzit_parancs("m:1", "pytest tests/test_x.py", 0, "1 passed")
    a = bn.allapot("m:1")
    assert a["minosites"] == "részben igazolt"                 # a kulcs ugyanaz („pytest”): a legutóbbi számít


def test_lint_es_tipus_nem_teljes_teszt():
    """Hermes: test_lint_and_typecheck_are_not_reported_as_full_tests."""
    lint = bn.rogzit_parancs("m:2", "npm run lint", 0)
    teszt = bn.rogzit_parancs("m:2", "npm run test -- tests/button.test.tsx", 0)
    assert lint["fajta"] == "lint" and lint["hatokor"] == "full"
    assert teszt["fajta"] == "test" and teszt["hatokor"] == "targeted"


def test_az_echo_nem_bizonyitek_a_burkolo_igen():
    """Hermes: test_shell_wrappers_match_but_echo_does_not."""
    assert bn.rogzit_parancs("m:3", "echo pytest tests/test_widget.py", 0) is None
    r = bn.rogzit_parancs("m:3", "env CI=1 timeout 300 pytest tests/test_widget.py", 0)
    assert r["kanonikus"] == "pytest" and r["hatokor"] == "targeted"


@pytest.mark.parametrize("pipeline_status, vart", [([0, 0], "passed"), ([1, 0], "failed")])
def test_csovezett_ellenorzes_a_sajat_allapotaval(pipeline_status, vart):
    """Hermes: test_piped_verifier_uses_its_own_pipeline_status."""
    r = bn.rogzit_parancs("m:4", "pytest -q 2>&1 | tail -20", 0, "12 passed", pipeline_status=pipeline_status)
    assert r["allapot"] == vart


def test_pipestatus_nelkul_a_csovezett_futas_nem_szamit_es_a_kapu_megmondja():
    """Hermes: test_piped_verifier_without_pipeline_status_is_not_evidence + az unattributed-figyelmeztetés."""
    ok, indok = bn.kesz_kapu("m:5", [{"parancs": "pytest -q | tail -5", "exit_code": 0, "kimenet": "12 passed"}])
    assert not ok and "nem számított" in indok
    n = mk.nudge("m:5", fajta="kod")
    assert n and "nem számított" in n and "ELSŐ parancsa" in n


def test_a_szerkesztes_utan_a_bizonyitek_elavul():
    bn.rogzit_parancs("m:6", "pytest -q", 0)
    time.sleep(0.01)
    bn.szerkesztve("m:6", ["/x/app.py"])
    a = bn.allapot("m:6")
    assert a["status"] == "stale" and a["minosites"] == "elavult"
    time.sleep(0.01)
    bn.rogzit_parancs("m:6", "pytest -q", 0)
    assert bn.allapot("m:6")["minosites"] == "igazolt"


def test_csak_prozat_erinto_szerkesztesnel_nincs_visszatolas():
    """Hermes: a markdown/README/LICENSE szerkesztés nem kér ellenőrző szkriptet."""
    assert mk.nudge("m:7", valtozott_utak=["/x/README.md", "/x/LICENSE"]) is None
    assert mk.nudge("m:7", valtozott_utak=["/x/app.py"], ellenorzo_parancsok=["pytest"])


def test_kesz_kapu_a_modell_allitasat_kihagyja_a_futtatoet_elfogadja():
    ok, indok = bn.kesz_kapu({"id": 11}, ["lefuttattam a teszteket, minden zöld"])
    assert not ok and "a modell állítása nem bizonyíték" in indok
    ok, indok = bn.kesz_kapu({"id": 11}, [{"parancs": "pytest -q", "exit_code": 0, "kimenet": "40 passed"}])
    assert ok and indok.startswith("igazolt")


def test_kesz_kapu_teljes_ellenorzest_kerhet():
    k = {"id": 12, "elvart_hatokor": "teljes"}
    ok, indok = bn.kesz_kapu(k, [{"teszt": {"ok": True, "osszes": 3, "celzott": True}}])
    assert not ok and "részellenőrzés nem „minden zöld”" in indok
    ok, _ = bn.kesz_kapu(k, [{"teszt": {"ok": True, "osszes": 300}}])
    assert ok


def test_kesz_kapu_zartan_hibazik(monkeypatch):
    monkeypatch.setattr(bn, "allapot", lambda *a, **k: 1 / 0)
    ok, indok = bn.kesz_kapu("m:8", [])
    assert ok is False and "zárt hibázás" in indok


def test_kesz_kapu_kikapcsolva_nyitva(monkeypatch):
    monkeypatch.setenv("BIZONYITEKNAPLO", "ki")
    assert bn.kesz_kapu("m:9", []) == (True, "a bizonyítéknapló ki van kapcsolva")


def test_a_napló_kitakarja_a_titkot(monkeypatch):
    monkeypatch.setenv("VALAMI_API_KEY", "titkos-kulcs-123456789")
    r = bn.rogzit_parancs("m:10", "pytest -q", 1, "hiba: titkos-kulcs-123456789 rossz")
    assert "titkos-kulcs-123456789" not in r["kimenet"]


@pytest.mark.skipif(not os.environ.get("H2_KAPU_TESZT_DSN"), reason="H2_KAPU_TESZT_DSN nincs (eldobható PG)")
def test_pg_naplo_es_folytatas_tar(monkeypatch):
    import uuid
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["H2_KAPU_TESZT_DSN"])
    bn.beallit(None)
    assert isinstance(bn.naplo(), bn.PgNaplo)
    m = f"pg:{uuid.uuid4().hex[:8]}"
    bn.rogzit_parancs(m, "pytest tests/a.py", 0)
    assert bn.allapot(m)["minosites"] == "részben igazolt"
    p = bn.MemNaplo()
    p.rogzit(bn.eszkoz_bizonyitek(m, "web_fetch", "ok", {"url": "https://a"}))
    assert bn.ment(p) == 1 and bn.allapot(m)["darab"] == 2
    assert bn.naplo().nudge(m, novel=True) == 1 and bn.naplo().nudge(m) == 1
    bn.szerkesztve(m, ["a.py"])
    assert bn.allapot(m)["status"] == "stale"
    al.beallit_tar(None)
    t = al.folytatas_tar()
    assert isinstance(t, al.PgFolytatasTar)
    az = f"ai_task:{uuid.uuid4().int % 10**9}"
    al.nyilvantart(az, fajta="ai_task", szulo="fo", args={"title": "x"})
    assert t.olvas(az)["state"] == "running"


# ══ 3. A COORDINATOR ZÁRÁSA ═════════════════════════════════════════════════════════════════════════════════════════

class _Ugy:
    def __init__(self, fid, resztvevok, probak=1):
        self.id, self.resztvevok, self.ugy = fid, resztvevok, {"probak": probak}


def test_ugy_zarasa_kodbol_olvasott_faber_elesitessel_igazolt(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    f = _Ugy(1, [{"fajta": "faber", "ref": {"kerelem": 13}, "allapot": "kesz", "faber_allapot": "elesitve",
                  "eredmeny": "élesítve"}])
    vissza, cimke = mk.ugy_zaras(f)
    assert vissza is None and cimke.startswith("Igazolás: igazolt")


def test_ugy_zarasa_igazolas_nelkul_visszamegy_a_vegrehajtonak_aztan_cimkevel_zarul(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")
    f = _Ugy(2, [{"fajta": "coordinator", "ref": {"kor": 1}, "allapot": "kesz", "eredmeny": "megcsináltam"}],
             probak=1)
    vissza, cimke = mk.ugy_zaras(f)
    assert vissza and "TÉNYLEG megtörtént" in vissza and "ne a Kommandantot kérd meg" in vissza
    f.ugy["probak"] = 2                                        # a végrehajtó kör lefutott: a próbák elfogytak
    vissza, cimke = mk.ugy_zaras(f)
    assert vissza is None and "igazolatlan" in cimke           # a jelölt zárás megy, kimondva


def test_ugy_zarasa_a_vegrehajto_kor_eszkozeivel_reszben_igazolt(monkeypatch):
    monkeypatch.setenv("MEGALLASI_KAPU", "be")

    class Ny:
        eszkozok = ["web_fetch", "web_fetch", "eszkoztar"]
        eszkoz_hibak = ["web_fetch"]
    assert mk.nyombol("ugy:3", Ny()) == 1
    vissza, cimke = mk.ugy_zaras(_Ugy(3, []))
    assert vissza is None and "részben igazolt" in cimke


def test_ugy_zarasa_arnyekban_valtozatlan():
    vissza, cimke = mk.ugy_zaras(_Ugy(4, []))
    assert (vissza, cimke) == (None, "")


# ══ 4. AZ ALÜGYNÖK-FEGYELEM ════════════════════════════════════════════════════════════════════════════════════════

def test_melyseg_2_inditas_elutasitva(monkeypatch):
    """ÁTVÉTELI PRÓBA: a fő ügynök (0) gyereke (1) levél: unokát nem indíthat."""
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    assert al.szerep() == "orchestrator" and al.indithat("ai_task") is None
    with al.gyerek("ai_task", "ai_task:1") as g:
        assert g.melyseg == 1 and g.szerep == "leaf" and al.szerep() == "leaf"
        ok = al.indithat("ai_task")
        assert ok and "mélységkorlátja elérve (mélység=1, legfeljebb=1)" in ok
        hiba = json.loads(al.ai_task_elott({"title": "x", "description": "y"}))
        assert "mélységkorlát" in hiba["error"]
    assert al.melyseg() == 0                                   # a kontextus visszaáll


def test_feladat_ugynok_lanc_harmadik_tagja_elutasitva(monkeypatch):
    import feladat_ugynok as fu
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    monkeypatch.setattr(fu, "_DEPS", {"get_db": lambda: None})
    r = fu.hatterben(3, trigger="ugynok:2", lanc=("ugynok:1", "ugynok:2"))
    assert r["indult"] is False and "mélységkorlát" in r["hiba"]


def test_a_11_gyerek_elutasitva(monkeypatch):
    """ÁTVÉTELI PRÓBA: legfeljebb 10 gyerek egyszerre; a 11. elutasítva (nem sorba állítva)."""
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    for i in range(10):
        assert al.indithat("ai_task", szulo="ugy:9") is None
        al.regisztral("ai_task", f"ai_task:{i}", szulo="ugy:9")
    ok = al.indithat("ai_task", szulo="ugy:9")
    assert ok and "kapacitás betelt (10 fut, legfeljebb 10)" in ok
    tizenegy = {f"a{i}": {"prompt": "x"} for i in range(11)}
    hiba = json.loads(al.ai_task_elott({"title": "x", "agent_tasks": json.dumps(tizenegy)}))
    assert "Túl sok feladat: 11 jött" in hiba["error"]


def test_vita_tul_sok_szoloval_elutasitva(monkeypatch):
    from pyramid import vita
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    monkeypatch.setattr(vita, "bekapcsolva", lambda: True)
    r = vita.letrehoz("téma", resztvevok=[f"r{i}" for i in range(11)], indit=False)
    assert r["ok"] is False and "Túl sok feladat" in r["hiba"]


def test_arnyekban_a_korlat_csak_naplo(caplog):
    import logging
    caplog.set_level(logging.INFO, logger="alugynok")
    with al.gyerek("ai_task", "ai_task:2"):
        assert al.indithat("ai_task") is None                  # alap: árnyék — engedi, de a napló tudja
    assert any("árnyék" in r.getMessage() for r in caplog.records)


def test_a_fo_ugynok_szuloje_a_beszelgetes_es_a_kapacitas_beszelgetesenkent_szamit(monkeypatch):
    import nyom
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    monkeypatch.setattr(nyom, "nyomtar", lambda: nyom.MemNyomtar())
    for i in range(10):
        al.regisztral("ai_task", f"ai_task:{100 + i}", szulo="kor:telegram:1")
    with nyom.kor("feldwebel/telegram", "x", beszelgetes="telegram:2"):
        assert al.szulo_azon() == "kor:telegram:2"
        assert al.indithat("ai_task") is None                   # a másik beszélgetés gyerekei nem számítanak
    with nyom.kor("feldwebel/telegram", "x", beszelgetes="telegram:1"):
        assert "kapacitás betelt" in al.indithat("ai_task")
    assert al.szulo_azon() == "fo"                              # kör nélkül (cron): a fő


def test_szunet_uj_inditast_nem_enged(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    al.szunet(True)
    assert "szünetel" in al.indithat("ugynok", melyseg_=-1)
    al.szunet(False)
    assert al.indithat("ugynok", melyseg_=-1) is None


def test_a_fegyelem_hibaja_zart(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FEGYELEM", "be")
    monkeypatch.setattr(al, "_indok", lambda *a: 1 / 0)
    assert "zárt hibázás" in al.indithat("ai_task")


def test_bukott_gyerek_a_szulo_zart_hibat_kap_es_a_gyerek_feladata_takaritva(monkeypatch):
    """ÁTVÉTELI PRÓBA: a gyerek kivétellel áll meg → a szülő EGY bukott bejegyzést kap, a gyerek saját (futó)
    feladata leáll, és a nyilvántartásból kikerül."""
    kapott = []

    async def fo():
        unoka = asyncio.get_running_loop().create_task(asyncio.sleep(30))
        with pytest.raises(RuntimeError):
            with al.gyerek("ai_task", "ai_task:5", hibanal=kapott.append):
                al.csatol("ugynok", "ugynok:55", unoka)            # a gyerek saját gyereke
                assert [g["azon"] for g in al.elo_gyerekek("ai_task:5")] == ["ugynok:55"]
                raise RuntimeError("a SiliconFlow 500-at adott")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return unoka
    unoka = _run(fo())
    assert unoka.cancelled()
    assert len(kapott) == 1 and kapott[0]["status"] == "failed" and kapott[0]["exit_reason"] == "error"
    assert "SiliconFlow 500" in kapott[0]["error"] and kapott[0]["subagent_id"] == "ai_task:5"
    assert al.elo_gyerekek() == []


def test_ai_task_szal_kivetele_azonnal_bukott_sor(monkeypatch, tmp_path):
    db = tmp_path / "b.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE ai_tasks (id INTEGER PRIMARY KEY, status TEXT, error_code TEXT, completed_at TEXT)")
    c.execute("INSERT INTO ai_tasks (id, status) VALUES (7, 'running')")
    c.commit()
    c.close()

    def get_db():
        return sqlite3.connect(db)

    def fut():
        raise ValueError("elhalt a szál")
    _szal = al.szalban(fut, "ai_task", 7, cel="x", hibanal=al.ai_task_bukott(get_db, 7))
    _szal()                                                    # a szál teteje: nem dob tovább (elnyel), de jelent
    assert sqlite3.connect(db).execute("SELECT status, error_code FROM ai_tasks").fetchone() == \
        ("failed", "alugynok_hiba")


def test_a_csatolt_feladat_bukasa_a_szulonek_jelent():
    kapott = []

    async def fo():
        async def rossz():
            raise KeyError("x")
        t = asyncio.get_running_loop().create_task(rossz())
        al.csatol("ugynok", "ugynok:9", t, szulo="fo", hibanal=kapott.append)
        with pytest.raises(KeyError):
            await t
        await asyncio.sleep(0)
    _run(fo())
    assert kapott and kapott[0]["status"] == "failed" and al.elo_gyerekek() == []


def test_eredmeny_bejegyzes_kitakarva(monkeypatch):
    monkeypatch.setenv("VALAMI_TOKEN", "abcdefgh12345678")
    e = al.eredmeny_bejegyzes(azon="ai_task:1", fajta="ai_task", status="completed",
                              osszegzes="a kulcs: abcdefgh12345678", mp=1.5, modell="kimi")
    assert "abcdefgh12345678" not in e["summary"] and e["model"] == "kimi" and e["duration_seconds"] == 1.5
    assert al.eredmeny_bejegyzes(azon="a", fajta="x", status="completed", osszegzes="")["status"] == "failed"


# ══ 5. AUTO-RESUME ═════════════════════════════════════════════════════════════════════════════════════════════════

def _halott_gazda(azon, **kw):
    al.nyilvantart(azon, fajta="ai_task", szulo="ugy:1", cel="kutatás", args={"title": "kutatás"}, **kw)
    al.folytatas_tar().modosit(azon, lambda r: {**r, "owner_pid": 1, "owner_started_at": 1.0})   # egy elhalt folyamat


def test_megallt_alugynok_auto_resume_mal_folytatodik(monkeypatch):
    """ÁTVÉTELI PRÓBA: az újraindulás megállította; a szülő még akarja → ember nélkül folytatódik, a folytatás
    üzenetével, és a próba a futás ELŐTT számít."""
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    _halott_gazda("ai_task:21")
    assert al.boot() == ["ai_task:21"]
    assert al.varakozik("ai_task:21")
    inditott = []

    def start(rekord, uzenet):
        inditott.append((rekord["subagent_id"], rekord["auto_attempts"], uzenet))
        return None
    assert al.tick(start, szulo_akarja=lambda r: None, capacity=10) == ["ai_task:21"]
    sid, proba, uzenet = inditott[0]
    assert (sid, proba) == ("ai_task:21", 1)
    assert "a Bridge újraindulása" in uzenet and "ELAKADT:" in uzenet and "NE ismételd" in uzenet
    assert al.folytatas_tar().olvas("ai_task:21")["state"] == "claimed"


def test_ha_a_szulo_mar_nem_akarja_nem_folytatodik(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    _halott_gazda("ai_task:22")
    al.boot()
    start = []
    assert al.tick(lambda r, u: start.append(r), szulo_akarja=lambda r: "az ügy lezárult", capacity=10) == []
    assert not start and al.folytatas_tar().olvas("ai_task:22")["state"] == "superseded"


def test_ket_proba_utan_egyszer_jelent_bukast(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    _halott_gazda("ai_task:23")
    jelentes = []
    for _ in range(2):                                         # két folytatás, mindkettő újra megáll
        al.boot()
        assert al.tick(lambda r, u: None, szulo_akarja=lambda r: None, capacity=10, jelent=lambda r, ok:
                       jelentes.append(ok)) == ["ai_task:23"]
        al.folytatas_tar().modosit("ai_task:23", lambda r: {**r, "state": "running", "owner_pid": 1,
                                                            "owner_started_at": 1.0})
    al.boot()
    for _ in range(2):
        assert al.tick(lambda r, u: None, szulo_akarja=lambda r: None, capacity=10,
                       jelent=lambda r, ok: jelentes.append(ok)) == []
    assert len(jelentes) == 1 and "2 automatikus próba" in jelentes[0]


def test_atmeneti_visszautasitas_visszaadja_a_probat(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    _halott_gazda("ai_task:24")
    al.boot()
    al.tick(lambda r, u: "a kapacitás betelt", szulo_akarja=lambda r: None, capacity=10)
    r = al.folytatas_tar().olvas("ai_task:24")
    assert r["state"] == "resumable" and r["auto_attempts"] == 0
    al.tick(lambda r, u: "a hívás paraméterei hibásak", szulo_akarja=lambda r: None, capacity=10)
    r = al.folytatas_tar().olvas("ai_task:24")
    assert r["auto_off"] and r["auto_attempts"] == 1           # végleges ok: nincs több automatikus próba


def test_a_hatarido_utan_feladja(monkeypatch):
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS_HATARIDO_PERC", "1")
    _halott_gazda("ai_task:25")
    al.boot()
    jel = []
    al.tick(lambda r, u: None, szulo_akarja=lambda r: None, capacity=10, jelent=lambda r, ok: jel.append(ok),
            now=time.time() + 3600)
    assert jel and "határideje" in jel[0]


def test_kikapcsolt_folytatasnal_semmi_nem_indul():
    _halott_gazda("ai_task:26")
    assert al.tick(lambda r, u: None, szulo_akarja=lambda r: None, capacity=10) == []
    assert al.folytatas_tar().olvas("ai_task:26")["state"] == "running"


def test_cron_lepes_ai_task_ujra_es_az_ugy_atkotodik(monkeypatch):
    """A cron-lépés: a nyitott ügy újraindulás szakította ai_task-ja új feladatként indul ugyanazokkal az args-okkal,
    az ügy résztvevője átkötődik, és az ai_task-őr induláskori „indítsd újra” üzenetéből kikerül."""
    import coordinator
    monkeypatch.setenv("ALUGYNOK_FOLYTATAS", "be")
    monkeypatch.setattr(al, "_BOOT_KESZ", False)
    _halott_gazda("ai_task:31")
    atkotes = []
    monkeypatch.setattr(coordinator, "resztvevo_var", lambda fajta, ref: ref == {"task_id": 31})
    monkeypatch.setattr(coordinator, "resztvevo_atkot", lambda *a: atkotes.append(a) or 1)
    hivasok = []

    async def ai_task(**kw):
        hivasok.append(kw)
        return json.dumps({"status": "task_created", "task_id": 32})
    indulaskor = [{"id": 31, "title": "kutatás", "ok": "ujraindulas"}, {"id": 40, "title": "más", "ok": "ujraindulas"}]
    assert _run(al.cron_lepes(ai_task=ai_task, indulaskor=indulaskor)) == ["ai_task:31"]
    assert [x["id"] for x in indulaskor] == [40]
    assert hivasok[0]["title"] == "kutatás" and "folytasd ott, ahol abbahagytad" in hivasok[0]["context"]
    assert atkotes == [("ai_task", {"task_id": 31}, {"task_id": 32}, "az újraindulás után automatikusan folytatva (#32)")]
    assert al.folytatas_tar().olvas("ai_task:32")["auto_attempts"] == 1        # a próba öröklődik


# ══ 6. A TEENDŐLISTA ═══════════════════════════════════════════════════════════════════════════════════════════════

def test_teendolista_verzio_utkozes_hibat_ad():
    """ÁTVÉTELI PRÓBA: a régi verzióra épített írás hibát ad, a lista érintetlen."""
    t = tl.TeendoTar()
    r = json.loads(tl.eszkoz({"todos": [{"id": "1", "content": "gyűjtés", "status": "in_progress"},
                                        {"id": "2", "content": "írás", "status": "pending"}]}, kulcs="ugy:1",
                             teendo_tar=t))
    assert r["revision"] == 1
    r2 = json.loads(tl.eszkoz({"todos": [{"id": "1", "content": "gyűjtés", "status": "completed"}], "merge": True,
                               "verzio": 1}, kulcs="ugy:1", teendo_tar=t))
    assert r2["revision"] == 2 and r2["todos"][0]["status"] == "completed"
    hiba = json.loads(tl.eszkoz({"todos": [{"id": "2", "content": "írás", "status": "completed"}], "merge": True,
                                 "verzio": 1}, kulcs="ugy:1", teendo_tar=t))
    assert "verzió-ütközés" in hiba["error"] and hiba["revision"] == 2
    assert t.olvas("ugy:1")["todos"][1]["status"] == "pending"   # az elutasított írás nem változtatott


def test_teendolista_kulcs_a_kor_ugye_es_hidratalas_uj_verzio_nelkul():
    t = tl.TeendoTar()
    assert tl.kor_kulcs({"ugy": 7, "chat_id": "x"}) == "ugy:7" and tl.kor_kulcs({"chat_id": "c"}) == "kor:c"
    eredmeny = json.dumps({"todos": [{"id": "a", "content": "lépés", "status": "in_progress"}], "revision": 5})
    msgs = [{"role": "assistant", "tool_calls": [{"id": "x1", "function": {"name": "teendo", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "x1", "content": eredmeny}]
    assert tl.hidratal("kor:c", msgs, teendo_tar=t)
    assert t.olvas("kor:c")["revision"] == 5                      # restore: nem gyárt új verziót
    assert "lépés" in tl.injekcio("kor:c", teendo_tar=t)
    assert not tl.hidratal("kor:d", [{"role": "tool", "tool_call_id": "zz", "content": eredmeny}], teendo_tar=t)


def test_teendo_eszkoz_halasztott_rejtett_kategoriaban_nem_a_magban():
    from feldwebel import eszkoz_ut
    assert tl.ESZKOZ not in eszkoz_ut.MAG
    assert eszkoz_ut.REJTETT_KATEGORIAK[tl.KATEGORIA]["eszkozok"] == (tl.ESZKOZ,)
    assert eszkoz_ut.KATEGORIAK["feladat_ugynokok"]["leiras"] == "feladat, ügynök, Pyramid-vita, bizalmi szabály"
    el = {"ugynok", "vita", "bizalmi_szabaly", "feladat", tl.ESZKOZ}
    assert tl.ESZKOZ not in eszkoz_ut.betolt(["feladat_ugynokok"], el, kesz=set(), elotolt=True)[1]   # előtöltés: nem
    assert tl.ESZKOZ in eszkoz_ut.betolt(["feladat_ugynokok"], el, kesz=set())[1]                     # kérésre: igen
    d = tl.eszkoz_definiciok()[0]
    assert d["function"]["name"] == "teendo" and "verzio" in d["function"]["parameters"]["properties"]
    assert eszkoz_ut.keszlet(d and [d])[-1].get("defer_loading") is True
