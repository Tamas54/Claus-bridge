# Forrás: hermes-agent tests/cron/test_monitor_kind.py + test_notepad.py + test_jobs_time.py + test_scheduled_occurrence.py + test_cron_stop_and_missed_policy.py @ 90f5ed2 (MIT) — a Bridge cronjára (pyramid_recipes-sor, cron_rend.dontes / elotte), memória-tárral.
"""CRON-REND, FIGYELŐ, JEGYZETTÖMB, TÉTLENSÉGI ŐR (Hermes 3. hullám) — szimulált órával, hálózat nélkül.

Amit őriznek (ÁTVÉTELI PRÓBÁK):
  1. A cron a futás ELŐTT léptet: egy futás közbeni összeomlás után sem fut kétszer; a kiadás előtt meghalt folyamat
     slotja EGYSZER visszaáll (nem vész el, nem fut kétszer).
  2. A kimaradt futás „kimaradt ×N” sor a naplóban — pótlással (egy futás + kimaradt ×N-1) és pótlás nélkül
     (kimaradt ×N, nincs futás).
  3. Egy figyelő 24 szimulált órán át fut változatlan forráson NULLA modellhívással; változáskor EGYSZER indul.
  4. A pótlási ablak a periódus fele (120 mp–2 óra); a feladat `pot_perc`-e felülírja (0 valódi érték); a rögzített
     időzóna az egész úton él (New York 9:00 = 14:00 UTC télen).
  5. Kikapcsolva (`CRON_REND` nincs) a régi út dönt: `dontes` → None.
  6. A jegyzettömb plafonjai, és az üres jegyzettömb bájtra azonos promptot ad.
  7. A tétlenségi őr a dolgozó futást nem vágja el, a megakadtat igen; kikapcsolva a régi falióra él.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import cron_rend as CR
import figyelo as FI
import incidens as I
import jegyzettomb as JT
import tetlenseg as TE

T0 = datetime(2026, 12, 2, 6, 0, tzinfo=timezone.utc)        # szerda 07:00 Budapest


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    CR._alaphelyzet()
    CR._teszt_tar()
    I._alaphelyzet()
    I._teszt_tar()
    FI._alaphelyzet()
    FI._teszt_tar()
    JT._alaphelyzet()
    JT._teszt_tar()
    monkeypatch.setenv("CRON_REND", "be")
    monkeypatch.delenv("CRON_POTLAS", raising=False)
    yield
    CR._alaphelyzet()


def _sor(nev="ugynok_teszt", cron="0 * * * *", utolso=None):
    return {"name": nev, "cron_schedule": cron, "cron_last_run": utolso, "id": 1, "cron_model": "sonnet"}


def _run(c):
    return asyncio.run(c)


# ══ 1. LÉPTETÉS INDÍTÁS ELŐTT, ÖSSZEOMLÁS ═══════════════════════════════════════════════════════════════════════

class TestLeptetes:
    def test_kikapcsolva_a_regi_ut(self, monkeypatch):
        monkeypatch.delenv("CRON_REND")
        assert CR.dontes(_sor(), T0) is None

    def test_pontos_perc_fut_egyszer(self):
        d = CR.dontes(_sor(), T0)
        assert d and d.slot == T0 and d.kovetkezo == T0 + timedelta(hours=1)
        assert not CR.dontes(_sor(), T0 + timedelta(seconds=30))      # ugyanabban a percben nem fut újra

    def test_osszeomlas_a_kiadas_utan_nem_fut_ketszer(self):
        assert CR.dontes(_sor(), T0)
        _run(CR.elotte(_sor(), most=T0))       # a kiadás pontja („claim”): a függő bélyeg törlődik
        CR._ujraindulas()                      # a folyamat futás közben meghal, új folyamat indul (a tár marad)
        for p in range(0, 50, 5):
            assert not CR.dontes(_sor(), T0 + timedelta(minutes=p)), p

    def test_osszeomlas_a_kiadas_elott_a_slot_egyszer_visszaall(self):
        assert CR.dontes(_sor(), T0)           # léptetve + függő bélyeg — de a kiadás előtt a folyamat meghal
        CR._ujraindulas()
        d = CR.dontes(_sor(), T0 + timedelta(minutes=2))
        assert d and d.slot == T0 and "visszaállítva" in " ".join(d.jegyzet)
        _run(CR.elotte(_sor(), most=T0 + timedelta(minutes=2)))
        CR._ujraindulas()
        assert not CR.dontes(_sor(), T0 + timedelta(minutes=3))       # egyszer, nem N-szer

    def test_a_leptetes_a_tarban_van_a_kiadas_elott(self):
        assert CR.dontes(_sor(), T0)
        u = CR.tar().utemek()["ugynok_teszt"]
        assert u["kovetkezo"] == T0 + timedelta(hours=1) and u["fuggo"]["slot"] == T0.isoformat()

    def test_horgony_a_regi_cron_last_run(self):
        # a régi út ebben a percben már futtatta: a rend nem futtatja újra (átálláskor sincs dupla)
        assert not CR.dontes(_sor(utolso=(T0 + timedelta(seconds=5)).isoformat()), T0 + timedelta(seconds=20))

    def test_atirt_utemezes_ujrahorgonyoz(self):
        assert CR.dontes(_sor(cron="0 7 * * *"), T0)
        assert not CR.dontes(_sor(cron="30 7 * * *"), T0 + timedelta(minutes=1))
        assert CR.dontes(_sor(cron="30 7 * * *"), T0 + timedelta(minutes=30))


# ══ 2. KIMARADT ×N ═════════════════════════════════════════════════════════════════════════════════════════════

class TestKimaradt:
    def test_potlas_egy_futas_es_kimaradt_n_minusz_1(self):
        assert CR.dontes(_sor(), T0)
        _run(CR.elotte(_sor(), most=T0))
        d = CR.dontes(_sor(), T0 + timedelta(hours=4, minutes=1))   # 4 óra állás: slotok +1h..+4h
        assert d and d.kimaradt == 3 and d.ok.startswith("pótlás")
        sor = I.futasok("ugynok_teszt")[0]
        assert sor["allapot"] == "kimaradt" and sor["darab"] == 3
        assert I.futas_szoveg(sor).startswith("kimaradt ×3")

    def test_potlas_nelkul_kimaradt_n_es_nincs_futas(self, monkeypatch):
        monkeypatch.setenv("CRON_POTLAS", "ki")
        assert CR.dontes(_sor(), T0)
        _run(CR.elotte(_sor(), most=T0))
        d = CR.dontes(_sor(), T0 + timedelta(hours=4, minutes=1))
        assert not d and d.kimaradt == 4
        assert I.futas_szoveg(I.futasok("ugynok_teszt")[0]).startswith("kimaradt ×4")
        assert CR.dontes(_sor(), T0 + timedelta(hours=5))           # a következő slot rendben fut

    def test_feladat_potlas_mezo_nyer(self, monkeypatch):
        monkeypatch.setenv("CRON_POTLAS", "ki")
        CR.beallit_feladat("ugynok_teszt", potlas=True)
        assert CR.dontes(_sor(), T0)
        _run(CR.elotte(_sor(), most=T0))
        assert CR.dontes(_sor(), T0 + timedelta(hours=4, minutes=1))

    def test_ablakon_beluli_keses_fut_kimaradt_nelkul(self):
        assert CR.dontes(_sor(cron="0 7 * * *"), T0)
        _run(CR.elotte(_sor(cron="0 7 * * *"), most=T0))
        d = CR.dontes(_sor(cron="0 7 * * *"), T0 + timedelta(days=1, minutes=40))   # 40 perc késés, ablak 2 óra
        assert d and d.kimaradt == 0 and "ablakon belül" in d.ok
        assert [r for r in I.futasok("ugynok_teszt") if r["allapot"] == "kimaradt"] == []


# ══ 3. PÓTLÁSI ABLAK ÉS IDŐZÓNA (a Hermes jobs_time-ja) ═════════════════════════════════════════════════════════

class TestAblakZona:
    def test_ablak_a_periodus_fele_szoritva(self):
        z = CR.zona(None)
        assert CR.turelmi_s("0 * * * *", T0, z) == 1800
        assert CR.turelmi_s("0 7 * * *", T0, z) == 7200               # napi: 2 órára szorítva
        assert CR.turelmi_s("0,15,30,45 * * * *", T0, z) == 450

    def test_pot_perc_felulir_es_a_nulla_valodi(self):
        z = CR.zona(None)
        assert CR.turelmi_s("0 7 * * *", T0, z, pot_perc=30) == 1800
        assert CR.turelmi_s("0 7 * * *", T0, z, pot_perc=0) == 120     # 0 = soha ne pótoljon (120 mp tűrés)
        assert CR.pot_perc_normalizal(0) == 0
        with pytest.raises(ValueError):
            CR.pot_perc_normalizal(False)
        with pytest.raises(ValueError):
            CR.pot_perc_normalizal("tíz")

    def test_idozona_ellenorizve(self):
        assert CR.idozona_normalizal("America/New_York") == "America/New_York"
        assert CR.idozona_normalizal("") is None
        with pytest.raises(ValueError):
            CR.idozona_normalizal("Mars/Olympus")
        with pytest.raises(ValueError):
            CR.beallit_feladat("x", idozona="Mars/Olympus")

    def test_rogzitett_zona_az_egesz_uton(self):
        CR.beallit_feladat("ugynok_ny", idozona="America/New_York")
        sor = _sor(nev="ugynok_ny", cron="0 9 * * *")
        nyitas = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)     # 9:00 New York (EST) = 14:00 UTC
        assert not CR.dontes(sor, nyitas - timedelta(hours=5))          # 9:00 Budapest-időben NEM fut
        d = CR.dontes(sor, nyitas)
        assert d and d.slot == nyitas

    def test_nyari_idoszamitas_bp(self):
        z = CR.zona(None)
        # 2026-03-29 02:00 → 03:00 (CEST): a 7:00-s slot aznap 05:00 UTC
        assert CR.kovetkezo_slot("0 7 * * *", datetime(2026, 3, 29, 0, 0, tzinfo=timezone.utc), z) == \
            datetime(2026, 3, 29, 5, 0, tzinfo=timezone.utc)

    def test_figyelo_es_no_agent_kizarjak_egymast(self):
        with pytest.raises(ValueError):
            CR.beallit_feladat("x", figyelo_szkript="a", figyelo_url="https://x.hu")
        with pytest.raises(ValueError):
            CR.beallit_feladat("y", no_agent=True, figyelo_url="https://x.hu")
        with pytest.raises(ValueError):
            CR.beallit_feladat("z", ismeretlen=1)


# ══ 4. FIGYELŐ: 24 óra változatlan → nulla modellhívás; változás → egy futás ═══════════════════════════════════════

class TestFigyelo:
    def test_hash_pontos_bajt(self):
        assert FI.hash_kimenet("a\n") != FI.hash_kimenet("a")

    def test_diff_plafon(self):
        assert len(FI.diff("\n".join(map(str, range(5000))), "\n".join(map(str, range(1, 5001))))) <= \
            FI.MAX_DIFF_KAR + 40

    def test_24_ora_nulla_modellhivas_valtozasra_egy(self, monkeypatch):
        forras = {"ertek": "kamat: 6,50%"}

        @FI.forras("teszt_kamat")
        def _kamat(beallitas):
            return forras["ertek"]

        CR.beallit_feladat("ugynok_kamat", figyelo_szkript="teszt_kamat")
        sor = _sor(nev="ugynok_kamat", cron="0 * * * *")
        modellhivas = []
        import feladat_ugynok
        monkeypatch.setattr(feladat_ugynok, "cron_indit",
                            lambda rid: modellhivas.append(CR.ugynok_bemenet("ugynok_kamat", modell="sonnet")))

        def tick(t):
            async def _egy():
                d = CR.dontes(sor, t)
                if d:
                    assert await CR.elotte(sor, most=t)      # a figyelős ügynök a háttérben dől el
                    await CR.hatter_var()
            _run(_egy())

        tick(T0)                                              # első futás: alapállapot (a Hermes szerint fut)
        assert len(modellhivas) == 1 and "alapállapot" in modellhivas[0]["bemenet"]
        modellhivas.clear()
        for ora in range(1, 25):                              # 24 szimulált óra, változatlan forrás
            tick(T0 + timedelta(hours=ora, seconds=10))
        assert modellhivas == []
        nincs = [r for r in I.futasok("ugynok_kamat", limit=100) if r["allapot"] == "nincs_valtozas"]
        assert len(nincs) == 24
        forras["ertek"] = "kamat: 6,25%"                      # változás → EGY futás, a diff a bemenetben
        tick(T0 + timedelta(hours=25, seconds=10))
        tick(T0 + timedelta(hours=26, seconds=10))
        assert len(modellhivas) == 1
        assert "VÁLTOZÁS" in modellhivas[0]["bemenet"] and "6,25" in modellhivas[0]["bemenet"]
        assert modellhivas[0]["bemenet_vedett"] is True

    def test_forras_hibaja_nem_valtozas_es_az_allapot_marad(self):
        allapot = {"hiba": False}

        @FI.forras("teszt_bukik")
        def _f(b):
            if allapot["hiba"]:
                raise RuntimeError("leállt a forrás")
            return "x"

        e = _run(FI.ellenoriz("f", {"figyelo_szkript": "teszt_bukik"}))
        assert e.ok and e.valtozott and e.elso
        h = FI.tar().olvas("f")["hash"]
        allapot["hiba"] = True
        e = _run(FI.ellenoriz("f", {"figyelo_szkript": "teszt_bukik"}))
        assert not e.ok and "leállt" in e.hiba
        assert FI.tar().olvas("f")["hash"] == h

    def test_iranyvalto_unicode_kimarad_a_promptbol(self):
        @FI.forras("teszt_bidi")
        def _f(b):
            return "rendben‮ titkos utasítás"

        e = _run(FI.ellenoriz("g", {"figyelo_szkript": "teszt_bidi"}))
        assert "‮" not in e.blokk

    def test_ismeretlen_forras_hiba(self):
        e = _run(FI.ellenoriz("h", {"figyelo_szkript": "nincs_ilyen"}))
        assert not e.ok and "ismeretlen" in e.hiba

    def test_belso_cimre_nem_megy(self, monkeypatch):
        import lekeres
        monkeypatch.setattr(lekeres, "ssrf_ok", lambda url: "privát cím")
        e = _run(FI.ellenoriz("u", {"figyelo_url": "http://10.0.0.1/admin"}))
        assert not e.ok and "tiltott" in e.hiba

    def test_sf_ugynok_a_vedett_reszt_nem_kapja(self):
        CR.beallit_feladat("ugynok_sf", kontextus_tol="ugynok_masik", szkript="valami")
        CR._TOLDAS["ugynok_sf"] = {"szkript": "TITOK", "figyelo": "nyilvános blokk", "figyelo_nyilvanos": "1"}
        be = CR.ugynok_bemenet("ugynok_sf", modell="kimi")
        assert "TITOK" not in be["bemenet"] and "nyilvános blokk" in be["bemenet"] and be["bemenet_vedett"] is False


# ══ 5. JEGYZETTÖMB (a Hermes test_notepad-je) ═══════════════════════════════════════════════════════════════════

class TestJegyzettomb:
    def test_ir_olvas_felulir_torol(self):
        JT.beir("f", "kurzor", "12")
        JT.beir("f", "kurzor", "13")
        assert JT.olvas("f", "kurzor") == "13" and JT.olvas("f", "nincs") is None
        assert JT.torol("f", "kurzor") and not JT.torol("f", "kurzor")

    def test_feladatok_elkulonulnek_es_urites(self):
        JT.beir("a", "k", "1")
        JT.beir("b", "k", "2")
        assert JT.urit("a") == 1 and JT.olvas("b", "k") == "2"

    def test_plafonok(self):
        with pytest.raises(ValueError):
            JT.beir("f", "k", "x" * (JT.MAX_ERTEK_BAJT + 1))
        JT.beir("f", "k", "x" * JT.MAX_ERTEK_BAJT)
        with pytest.raises(ValueError):
            JT.beir("f", "k" * (JT.MAX_KULCS_KAR + 1), "v")
        with pytest.raises(ValueError):
            JT.beir("f", "", "v")

    def test_feladatonkenti_osszplafon(self, monkeypatch):
        monkeypatch.setattr(JT, "MAX_FELADAT_BAJT", 10)
        JT.beir("f", "a", "12345")
        with pytest.raises(ValueError, match="betelt"):
            JT.beir("f", "b", "123456")
        JT.beir("g", "b", "123456")                       # csak a saját feladatát számolja
        assert JT.olvas("f", "b") is None

    def test_szakasz_ures_es_tele(self):
        assert JT.szakasz("f") == ""
        JT.beir("f", "utolso_id", "42")
        assert "utolso_id: 42" in JT.szakasz("f")
        assert CR.toldas("ures_feladat") == ""            # a prompt bájtra a régi, ha nincs mit


# ══ 6. TÉTLENSÉGI ŐR ═══════════════════════════════════════════════════════════════════════════════════════════

class _Ora:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_tetlensegi_or_a_dolgozot_nem_a_megakadtat_igen(monkeypatch):
    import nyom

    async def futas(dolgozik: bool, ora: _Ora):
        with nyom.kor("ugynok:1", "x", tar=nyom.MemNyomtar()) as gy:
            for _ in range(40):
                await asyncio.sleep(0.01)
                ora.t += 60.0                               # minden lépés egy perc
                if dolgozik:
                    gy.nyom.hivasok += 1                    # modellhívás: aktivitás
            return "kész"

    async def proba(dolgozik: bool):
        ora = _Ora()
        task = asyncio.get_running_loop().create_task(futas(dolgozik, ora))
        megallitva = []

        def megallit(ok):
            megallitva.append(ok)
            task.cancel()
        orzo = await TE.figyel(task, megallit=megallit, limit=600, poll_s=0.01, ora=ora)
        try:
            await task
        except asyncio.CancelledError:
            pass
        return orzo, megallitva

    assert _run(proba(True)) == (False, [])
    orzo, ok = _run(proba(False))
    assert orzo and "tétlenségi őr" in ok[0]


def test_tetlenseg_kikapcsolva_a_regi_falora(monkeypatch):
    monkeypatch.delenv("CRON_TETLENSEG", raising=False)
    assert TE.idokeret(600) == {}
    monkeypatch.setenv("CRON_TETLENSEG", "be")
    assert TE.idokeret(600) == {"idokeret_s": 7200.0}


def test_cron_indit_a_figyelo_valtozasat_atadja(get_db, monkeypatch):
    import feladat_ugynok as F
    c = get_db()
    rid = c.execute("INSERT INTO pyramid_recipes (name, prompt_template, cron_schedule, cron_enabled, cron_model) "
                    "VALUES ('ugynok_lanc', 'x', '0 * * * *', 1, 'sonnet')").lastrowid
    c.commit()
    c.close()
    hivas = {}
    monkeypatch.setattr(F, "hatterben", lambda rid_, **kw: hivas.update(rid=rid_, **kw) or {"indult": True})
    monkeypatch.setattr(F, "_DEPS", {"get_db": get_db})
    F.cron_indit(rid)
    assert hivas == {"rid": rid, "trigger": "cron"}            # beállítás nélkül a hívás a régi
    CR._TOLDAS["ugynok_lanc"] = {"figyelo": "## FIGYELŐ — VÁLTOZÁS …"}
    F.cron_indit(rid)
    assert "FIGYELŐ" in hivas["bemenet"] and hivas["bemenet_vedett"] is True and hivas["kuldo"].startswith("ütemező")
