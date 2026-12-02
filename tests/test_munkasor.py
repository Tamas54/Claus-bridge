# Forrás: hermes-agent tests/hermes_cli/test_kanban_db.py, test_kanban_core_functionality.py, test_kanban_block_kinds.py, test_kanban_empty_completion.py, test_kanban_review_lifecycle.py, test_kanban_decompose_db.py, test_kanban_swarm.py @ 90f5ed2 (MIT) — a kernel-invariánsok tesztjei a mi kernelünkre (munkasor.py) írva, a memória-táron ÉS (MUNKASOR_TESZT_DSN mellett) az eldobható Postgresen.
"""A MUNKASOR kernele (munkasor.py) — hálózat nélkül; a Postgres-ág eldobható konténeren (`MUNKASOR_TESZT_DSN`).

Amit őriznek (mindegyik mellett a Hermes-hiba, ahonnan jön):
  1. a tábla KEMÉNY határ, a bérlő PUHA névtér;
  2. ATOMOS foglalás (két egyidejű foglalóból egy nyer; a kihúzás SKIP LOCKED-del különbözőt ad);
  3. a nyitott szülő a foglaláskor is visszatart (RCA t_a6acd07d);
  4. a „kész” a kész-kapun át: üres bizonyíték, kitalált kártyaszám, befecskendezett kapu, a kapu hibája = elutasítás;
  5. élő foglalás kerítése; a régi futás nem ír az újba;
  6. két kudarc után zár + jelzés; a határon a függőség-feloldás nem engedi vissza (#35072);
  7. a lejárt foglalás visszavétele kudarc (#111306); az élő munkásé hosszabbítás (#23025); a beragadt nem kudarc;
     a leállt példányé egyszer ingyen;
  8. blokk-fajták: dependency → todo; nyitott szülő nélkül needs_input; ismétlődés → triage; ragadós blokk;
  9. átnézés: a megvalósító kész-e átnézés; a visszadobás a megvalósítóhoz megy, és kudarcnak számít;
 10. bontás és raj atomosan; a raj ellenőre csak gate=pass-szal zár;
 11. keret előzetes foglalással; a diszpécser-kör (árnyék, átnézés-hely, indítási kudarc).
"""
import os
import threading
from types import SimpleNamespace

import pytest

import munkasor as ms
import pgtar

DSN = os.environ.get("MUNKASOR_TESZT_DSN", "")
TABLAK = ("munkasor_tabla, munkasor_kartya, munkasor_kapcsolat, munkasor_futas, munkasor_esemeny, "
          "munkasor_megjegyzes, munkasor_peldany, munkasor_keret")


def _tarak():
    yield "mem"
    if DSN:
        yield "pg"


def uj_tar(nev):
    if nev == "mem":
        return ms.MemTar()
    import psycopg
    with psycopg.connect(DSN, autocommit=True) as k:      # eldobható konténer: tiszta lap tesztenként
        k.execute(f"DROP TABLE IF EXISTS {TABLAK}")
    pgtar._SEMA_KESZ.clear()
    return ms.PgTar(DSN)


@pytest.fixture(params=list(_tarak()))
def m(request, monkeypatch):
    for v in ("MUNKASOR_KUDARC_HATAR", "MUNKASOR_FOGLALAS_TTL_S"):
        monkeypatch.delenv(v, raising=False)
    t = uj_tar(request.param)
    ms.tar_beallit(t)
    jelzesek = []
    ms.jelzes_horog_hozzaad("teszt", lambda f, d: jelzesek.append((f, d)))
    ns = SimpleNamespace(tar=t, jelzesek=jelzesek, nev=request.param)
    ns.tabla = ms.tabla_letrehoz("Teszt-tábla", cel="próba", letrehozta="teszt")["id"]
    yield ns
    ms.tar_beallit(None)
    ms.jelzes_horog_torol("teszt")
    ms.kesz_kapuk_beallit(None)


def esemenyfajtak(kid):
    return [e["fajta"] for e in ms.esemenyek(kid)]


def foglal(kid, munkas="w1", peldany=None):
    return ms.foglal(kid, munkas=munkas, peldany=peldany)


# ── 1. tábla és bérlő ─────────────────────────────────────────────────────────

def test_letrehozas_allapota_es_a_fuggoseg_oka(m):
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    b = ms.letrehoz(m.tabla, "B", szerep="kutato", szulok=[a])
    tr = ms.letrehoz(m.tabla, "C", triage=True)
    assert ms.kartya(a)["status"] == "ready"
    assert ms.kartya(b)["status"] == "todo"
    assert ms.kartya(tr)["status"] == "triage"
    assert "dependency_wait" in esemenyfajtak(b)        # a tábla soha nem mutat megmagyarázatlan várakozót
    assert ms.szulok(b) == [a] and ms.gyerekek(a) == [b]


def test_idempotens_letrehozas(m):
    a = ms.letrehoz(m.tabla, "A", idempotencia="kulcs-1")
    assert ms.letrehoz(m.tabla, "A másodszor", idempotencia="kulcs-1") == a
    t1 = ms.tabla_letrehoz("X", idempotencia="tk")
    assert ms.tabla_letrehoz("Y", idempotencia="tk")["id"] == t1["id"]


def test_a_tabla_kemeny_hatar(m):
    masik = ms.tabla_letrehoz("Másik tábla")["id"]
    a = ms.letrehoz(m.tabla, "A")
    b = ms.letrehoz(masik, "B")
    with pytest.raises(ms.MunkasorHiba, match="kemény határ"):
        ms.letrehoz(masik, "C", szulok=[a])
    with pytest.raises(ms.MunkasorHiba, match="kemény határ"):
        ms.kapcsol(a, b)
    assert [k["id"] for k in ms.kartyak(tabla_id=masik)] == [b]


def test_a_berlo_puha_nevter_oroklodik_es_szurheto(m):
    a = ms.letrehoz(m.tabla, "A", berlo="ceg-a")
    b = ms.letrehoz(m.tabla, "B", szulok=[a])
    c = ms.letrehoz(m.tabla, "C", berlo="ceg-b")
    d = ms.letrehoz(m.tabla, "D", berlo="ceg-b", szulok=[a])     # puha: más bérlő is függhet tőle
    assert ms.kartya(b)["berlo"] == "ceg-a"
    assert {k["id"] for k in ms.kartyak(tabla_id=m.tabla, berlo="ceg-b")} == {c, d}


def test_kapcsolas_kor_futo_gyerek_es_visszaminosites(m):
    a, b = ms.letrehoz(m.tabla, "A"), ms.letrehoz(m.tabla, "B")
    assert ms.kapcsol(a, b) == {"gated": True}                    # ready gyerek todo-ba lép
    assert ms.kartya(b)["status"] == "todo"
    with pytest.raises(ms.MunkasorHiba, match="kört"):
        ms.kapcsol(b, a)
    c = ms.letrehoz(m.tabla, "C")
    foglal(c)
    with pytest.raises(ms.MunkasorHiba, match="már fut"):
        ms.kapcsol(a, c)


# ── 2. atomos foglalás ────────────────────────────────────────────────────────

def test_egy_foglalo_nyer(m):
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    k = foglal(a, "w1")
    assert k["status"] == "running" and k["current_run_id"]
    assert foglal(a, "w2") is None
    assert esemenyfajtak(a).count("claimed") == 1


def test_ket_egyideju_foglalo_kozul_csak_egy_nyer(m):
    """Párhuzamos szálak ugyanarra a kártyára (Postgresen saját kapcsolattal, sorzárral). Valós hiba: két diszpécser
    (a deploy átfedésében két Bridge-példány) ugyanazt kétszer indította volna."""
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    nyertesek, gat = [], threading.Barrier(8)

    def proba(i):
        gat.wait()
        if ms.foglal(a, munkas=f"w{i}", peldany=None) is not None:
            nyertesek.append(i)
    szalak = [threading.Thread(target=proba, args=(i,)) for i in range(8)]
    [s.start() for s in szalak]
    [s.join() for s in szalak]
    assert len(nyertesek) == 1
    assert len(ms.futasok(a)) == 1


def test_a_kihuzas_kulonbozo_kartyat_ad_es_atnezes_elobb(m):
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    b = ms.letrehoz(m.tabla, "B", szerep="kutato")
    eredm, gat = [], threading.Barrier(2)

    def huz(i):
        gat.wait()
        k = ms.felvesz(munkas=f"f{i}", szerepek=["kutato"])
        eredm.append(k["id"] if k else None)
    szalak = [threading.Thread(target=huz, args=(i,)) for i in range(2)]
    [s.start() for s in szalak]
    [s.join() for s in szalak]
    assert sorted(eredm) == sorted([a, b])
    assert ms.felvesz(munkas="f3", szerepek=["kutato"]) is None
    # átnézésre váró előbb
    c = ms.letrehoz(m.tabla, "C", szerep="iro")
    d = ms.letrehoz(m.tabla, "D", szerep="iro", ellenor="ellenor")
    k = foglal(d, "iro1")
    assert ms.atnezest_ker(d, osszegzes="kész a vázlat", futas_id=k["current_run_id"])[0]
    assert ms.kartya(d)["szerep"] == "ellenor"
    assert ms.felvesz(munkas="e1", szerepek=["ellenor", "iro"])["id"] == d
    assert ms.felvesz(munkas="e2", szerepek=["ellenor", "iro"])["id"] == c


def test_nyitott_szulo_a_foglalaskor_is_visszatart(m):
    a = ms.letrehoz(m.tabla, "A")
    b = ms.letrehoz(m.tabla, "B", szulok=[a])
    with ms._tx() as t:                     # valaki (kézi írás, régi kód) ready-be tette
        t.ir(ms.K, b, status="ready")
    assert foglal(b) is None
    assert ms.kartya(b)["status"] == "todo"
    assert "claim_rejected" in esemenyfajtak(b)


# ── 3. életjel és a régi futás ────────────────────────────────────────────────

def test_eletjel_hosszabbit_es_a_regi_futas_nem_ir_az_ujba(m, monkeypatch):
    a = ms.letrehoz(m.tabla, "A")
    k = foglal(a)
    regi = k["current_run_id"]
    monkeypatch.setattr(ms, "_most", lambda: k["claim_expires"] + 100)
    assert ms.eletjel(a, futas_id=regi, megjegyzes="félúton")
    assert ms.kartya(a)["claim_expires"] > k["claim_expires"]
    assert ms.visszavesz(a, ok="kezelő")
    uj = foglal(a, "w2")
    assert not ms.eletjel(a, futas_id=regi)
    assert not ms.blokk(a, ok="régi", futas_id=regi)
    assert ms.kartya(a)["current_run_id"] == uj["current_run_id"]


# ── 4. a kész-kapu ────────────────────────────────────────────────────────────

def test_ures_bizonyitekkal_nincs_kesz_es_utana_atmegy(m):
    a = ms.letrehoz(m.tabla, "A")
    k = foglal(a)
    with pytest.raises(ms.KeszElutasitva):
        ms.kesz(a, osszegzes="   ", futas_id=k["current_run_id"])
    assert ms.kartya(a)["status"] == "running"                    # érintetlen, újrapróbálható
    assert "kesz_elutasitva" in esemenyfajtak(a)
    assert ms.kesz(a, osszegzes="megvan: 3 forrás", futas_id=k["current_run_id"])["status"] == "done"
    assert ms.futasok(a)[-1]["kimenet"] == "completed"


def test_kitalalt_kartyaszam_elutasitva(m):
    a = ms.letrehoz(m.tabla, "A", szerep="tervezo")
    k = foglal(a)
    gy = ms.letrehoz(m.tabla, "gyerek", letrehozta="tervezo")
    with pytest.raises(ms.KeszElutasitva, match="nem létezik"):
        ms.kesz(a, osszegzes="bontva", letrehozott=[gy, 99999], futas_id=k["current_run_id"])
    out = ms.kesz(a, osszegzes=f"bontva: {ms.jel(gy)}", letrehozott=[gy], futas_id=k["current_run_id"])
    assert out["ok"]


def test_befecskendezett_kesz_kapu_es_zart_hibazas(m):
    a = ms.letrehoz(m.tabla, "A")
    k = foglal(a)
    ms.kesz_kapu_hozzaad("bizonyitek", lambda c: None if (c.metaadat or {}).get("ellenorzes") else
                         "nincs igazolt ellenőrzés")
    with pytest.raises(ms.KeszElutasitva, match="igazolt ellenőrzés"):
        ms.kesz(a, osszegzes="kész", futas_id=k["current_run_id"])
    assert ms.kesz(a, osszegzes="kész", metaadat={"ellenorzes": ["pytest -q: 12 zöld"]},
                   futas_id=k["current_run_id"])["ok"]
    b = ms.letrehoz(m.tabla, "B")
    kb = foglal(b)

    def rossz(c):
        raise RuntimeError("a napló nem elérhető")
    ms.kesz_kapu_hozzaad("bizonyitek", rossz)
    with pytest.raises(ms.KeszElutasitva, match="hibát adott"):
        ms.kesz(b, osszegzes="kész", metaadat={"ellenorzes": ["x"]}, futas_id=kb["current_run_id"])
    assert ms.kesz_kapuk() == ["hermes", "raj", "bizonyitek"]


def test_elo_foglalast_csak_a_sajat_futas_zarhat(m):
    a = ms.letrehoz(m.tabla, "A")
    k = foglal(a)
    with pytest.raises(ms.LiveClaimError):
        ms.kesz(a, osszegzes="kívülről")
    assert ms.kesz(a, osszegzes="kezelő zárja", eroltetett=True)["ok"]


def test_nyitott_szuloval_nem_zar_es_megnevezi(m):
    a = ms.letrehoz(m.tabla, "A")
    b = ms.letrehoz(m.tabla, "B", szulok=[a])
    out = ms.kesz(b, osszegzes="x")
    assert not out["ok"] and ms.jel(a) in out["ok_szoveg"]


def test_siker_nullaz_es_felszabaditja_a_gyereket(m):
    a = ms.letrehoz(m.tabla, "A")
    b = ms.letrehoz(m.tabla, "B", szulok=[a])
    k = foglal(a)
    ms.munkas_bukott(a, k["current_run_id"], "hiba", kimenet="crashed")
    assert ms.kartya(a)["consecutive_failures"] == 1
    k = foglal(a)
    ms.kesz(a, osszegzes="jó", futas_id=k["current_run_id"])
    assert ms.kartya(a)["consecutive_failures"] == 0
    assert ms.kartya(b)["status"] == "ready"


# ── 5. kudarc-zár ─────────────────────────────────────────────────────────────

def test_ket_kudarc_utan_zar_es_jelez(m):
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    for i in (1, 2):
        k = foglal(a)
        out = ms.munkas_bukott(a, k["current_run_id"], f"összeomlás {i}", kimenet="crashed")
    assert out["zarolva"] and ms.kartya(a)["status"] == "blocked"
    assert esemenyfajtak(a)[-2:] == ["gave_up", "jelzes"]
    assert [f for f, _ in m.jelzesek] == ["zarolva"]
    assert m.jelzesek[0][1]["kartya_id"] == a and m.jelzesek[0][1]["kudarcok"] == 2
    assert ms.ujraszamol() == 0 and ms.kartya(a)["status"] == "blocked"          # nincs pörgés


def test_ujraszamol_a_diszpecser_hatarat_koveti(m):
    """Hermes #35072: a visszaengedés határa ugyanaz, mint a záré (kártya `max_retries` > diszpécser > alap)."""
    a = ms.letrehoz(m.tabla, "engedékeny")
    with ms._tx() as t:
        t.ir(ms.K, a, status="blocked", consecutive_failures=ms.DEFAULT_FAILURE_LIMIT)
    assert ms.ujraszamol() == 0
    assert ms.ujraszamol(failure_limit=ms.DEFAULT_FAILURE_LIMIT + 2) == 1
    assert ms.kartya(a)["status"] == "ready" and ms.kartya(a)["consecutive_failures"] == ms.DEFAULT_FAILURE_LIMIT
    b = ms.letrehoz(m.tabla, "szigorú")
    with ms._tx() as t:
        t.ir(ms.K, b, status="blocked", consecutive_failures=1)
    assert ms.ujraszamol(failure_limit=1) == 0


def test_kartya_max_retries_elsobbsege(m):
    a = ms.letrehoz(m.tabla, "A", max_retries=1)
    k = foglal(a)
    assert ms.munkas_bukott(a, k["current_run_id"], "x")["zarolva"]


# ── 6. lejárt, halott, beragadt ───────────────────────────────────────────────

def test_lejart_kulso_foglalas_kudarcnak_szamit_es_zar(m, monkeypatch):
    """Hermes #111306: a soha el nem indult munkás foglalása nem járhat körbe 0-s számlálóval."""
    a = ms.letrehoz(m.tabla, "soha nem indult")
    most = ms._most()
    for vart in (1, 2):
        k = ms.foglal(a, munkas="kulso", peldany=None)
        monkeypatch.setattr(ms, "_most", lambda k=k: k["claim_expires"] + 1)
        e = ms.lejart_foglalasok()
        monkeypatch.setattr(ms, "_most", lambda: most)
        assert e.visszavett == [a]
        assert ms.kartya(a)["consecutive_failures"] == vart
    assert ms.kartya(a)["status"] == "blocked"
    assert esemenyfajtak(a)[-3:] == ["reclaimed", "gave_up", "jelzes"]


def test_elo_sajat_munkas_lejart_foglalasa_hosszabbodik(m, monkeypatch):
    a = ms.letrehoz(m.tabla, "lassú modell")
    k = ms.foglal(a, munkas="b", peldany=ms.PELDANY)
    monkeypatch.setattr(ms, "_most", lambda: k["claim_expires"] + 5)
    e = ms.lejart_foglalasok(elo=lambda r: True)
    assert e.meghosszabbitva == [a]
    x = ms.kartya(a)
    assert x["status"] == "running" and x["consecutive_failures"] == 0 and x["claim_expires"] > k["claim_expires"]
    assert "claim_extended" in esemenyfajtak(a)


def test_eltunt_sajat_munkas_osszeomlas(m):
    a = ms.letrehoz(m.tabla, "A")
    ms.foglal(a, munkas="b", peldany=ms.PELDANY)
    e = ms.lejart_foglalasok(elo=lambda r: False)
    assert e.osszeomlott == [a] and ms.kartya(a)["status"] == "ready"
    assert ms.kartya(a)["consecutive_failures"] == 1


def test_beragadt_munkas_vissza_de_nem_kudarc(m, monkeypatch):
    a = ms.letrehoz(m.tabla, "A")
    k = ms.foglal(a, munkas="b", peldany=ms.PELDANY)
    megszakitva = []
    monkeypatch.setattr(ms, "_most", lambda: k["last_heartbeat_at"] + ms.HEARTBEAT_MAX_STALE_S + 10)
    e = ms.lejart_foglalasok(elo=lambda r: True, megszakit=lambda r: megszakitva.append(r["id"]))
    assert e.beragadt == [a] and megszakitva == [k["current_run_id"]]
    assert ms.kartya(a)["status"] == "ready" and ms.kartya(a)["consecutive_failures"] == 0


def test_masik_peldany_futasa_amig_el_erintetlen_halal_utan_egyszer_ingyen(m, monkeypatch):
    a = ms.letrehoz(m.tabla, "A")
    most = ms._most()
    ms.peldany_eletjel("regi-peldany")
    k = ms.foglal(a, munkas="b", peldany="regi-peldany")
    assert ms.lejart_foglalasok().ujraindulas == []                # átfedő deploy: hozzá sem nyúl
    assert ms.kartya(a)["status"] == "running"
    monkeypatch.setattr(ms, "_most", lambda: most + ms.PELDANY_HALOTT_S + 5)
    e = ms.lejart_foglalasok()
    assert e.ujraindulas == [a]
    assert ms.kartya(a)["status"] == "ready" and ms.kartya(a)["consecutive_failures"] == 0
    ms.foglal(a, munkas="b", peldany="regi-peldany")               # újra ugyanott (a példány még nem jelentkezett)
    monkeypatch.setattr(ms, "_most", lambda: most + 2 * ms.PELDANY_HALOTT_S + 10)
    ms.lejart_foglalasok()
    assert ms.kartya(a)["consecutive_failures"] == 1               # egymás után másodszor: már számol


def test_idotullepes_kudarc(m, monkeypatch):
    a = ms.letrehoz(m.tabla, "A", max_futas_s=60)
    k = ms.foglal(a, munkas="kulso", peldany=None)
    monkeypatch.setattr(ms, "_most", lambda: k["elkezdve"] + 200)
    ms.eletjel(a, futas_id=k["current_run_id"])
    e = ms.lejart_foglalasok()
    assert e.idotullepes == [a] and ms.kartya(a)["consecutive_failures"] == 1


def test_arva_futo_kartya_rendezodik(m):
    a = ms.letrehoz(m.tabla, "A")
    with ms._tx() as t:
        t.ir(ms.K, a, status="running")
    assert ms.lejart_foglalasok().rendezett == [a]
    assert ms.kartya(a)["status"] == "ready" and "reconciled" in esemenyfajtak(a)


# ── 7. blokk-fajták ───────────────────────────────────────────────────────────

def test_dependency_nyitott_szuloval_todo_nelkule_needs_input(m):
    a = ms.letrehoz(m.tabla, "A")
    b = ms.letrehoz(m.tabla, "B")
    ms.kapcsol(a, b)
    with ms._tx() as t:
        t.ir(ms.K, b, status="ready")
    ms.foglal(b, munkas="w")                       # nyitott szülő: visszatart → todo
    c = ms.letrehoz(m.tabla, "C")
    k = foglal(c)
    assert ms.blokk(c, ok="várok valamire", fajta="dependency", futas_id=k["current_run_id"])
    x = ms.kartya(c)
    assert x["status"] == "blocked" and x["block_kind"] == "needs_input"      # különben kontextus nélkül újraindulna
    assert m.jelzesek[-1][0] == "elakadt"
    d = ms.letrehoz(m.tabla, "D", szulok=[a])
    with ms._tx() as t:
        t.ir(ms.K, d, status="running")
    assert ms.blokk(d, ok="A kell", fajta="dependency")
    assert ms.kartya(d)["status"] == "todo"


def test_blokk_hurok_triage_es_ragados_blokk(m):
    a = ms.letrehoz(m.tabla, "A")
    assert ms.blokk(a, ok="kulcs kell", fajta="capability")
    assert ms.ujraszamol() == 0                    # kifejezett blokk: csak feloldás engedi ki (#28712)
    assert ms.felold(a)
    assert ms.kartya(a)["block_recurrences"] == 1          # a feloldás nem felejt
    assert ms.blokk(a, ok="kulcs kell", fajta="capability")
    assert ms.kartya(a)["status"] == "triage"
    assert "block_loop_detected" in esemenyfajtak(a) and m.jelzesek[-1][0] == "hurok"


def test_keret_blokk_megallas_nem_hiba(m):
    a = ms.letrehoz(m.tabla, "A")
    k = foglal(a)
    assert ms.blokk(a, ok="a futás kerete elfogyott", fajta=ms.BLOKK_KERET, futas_id=k["current_run_id"])
    x = ms.kartya(a)
    assert x["status"] == "blocked" and x["consecutive_failures"] == 0
    assert ms.futasok(a)[-1]["kimenet"] == "keret"
    assert ms.ujraszamol() == 0 and m.jelzesek[-1][0] == "keret"


def test_kudarc_zar_utan_tipus_a_helyen(m):
    a = ms.letrehoz(m.tabla, "A", max_retries=1)
    k = foglal(a)
    ms.munkas_bukott(a, k["current_run_id"], "x")
    assert ms.blokk(a, ok="valójában kulcs hiányzik", fajta="capability")
    x = ms.kartya(a)
    assert x["status"] == "blocked" and x["block_kind"] == "capability" and x["consecutive_failures"] == 1


# ── 8. átnézés ────────────────────────────────────────────────────────────────

def test_ellenoros_kartyan_a_kesz_atnezes_es_a_visszadobas_kudarc(m):
    a = ms.letrehoz(m.tabla, "rész", szerep="kutato", ellenor="ellenor")
    k = foglal(a, "kutato-1")
    out = ms.kesz(a, osszegzes="kész az anyag", futas_id=k["current_run_id"])
    assert out == {"ok": True, "status": "review", "atiranyitva": True, "ok_szoveg": None}
    assert ms.kartya(a)["szerep"] == "ellenor"
    e = ms.foglal_atnezes(a, munkas="ellenor-1", peldany=None)
    ok, megval = ms.valtoztatast_ker(a, ok="hiányzik a forrás", futas_id=e["current_run_id"])
    assert ok and megval == "kutato"
    x = ms.kartya(a)
    assert x["status"] == "ready" and x["szerep"] == "kutato" and x["consecutive_failures"] == 1
    k = foglal(a, "kutato-2")
    assert "hiányzik a forrás" in ms.munkas_kontextus(a)           # a próbálkozások története a munkás előtt
    ms.kesz(a, osszegzes="javítva, forrással", futas_id=k["current_run_id"])
    e = ms.foglal_atnezes(a, munkas="ellenor-2", peldany=None)
    ok, _ = ms.valtoztatast_ker(a, ok="még mindig rossz", futas_id=e["current_run_id"])
    x = ms.kartya(a)
    assert x["status"] == "blocked" and x["consecutive_failures"] == 2
    assert [f for f, _ in m.jelzesek] == ["zarolva"]


def test_az_ellenor_jovahagyasa_zar_bizonyitek_nelkul_is(m):
    a = ms.letrehoz(m.tabla, "rész", szerep="kutato", ellenor="ellenor")
    k = foglal(a)
    ms.atnezest_ker(a, osszegzes="kész", futas_id=k["current_run_id"])
    e = ms.foglal_atnezes(a, munkas="e", peldany=None)
    assert ms.kesz(a, osszegzes="megfelel", futas_id=e["current_run_id"])["status"] == "done"
    b = ms.letrehoz(m.tabla, "kézi jóváhagyás", ellenor="ellenor")
    ms.atnezest_ker(b, osszegzes="kész")
    assert ms.kesz(b)["status"] == "done"                          # review → done: az ellenőr a tanú
    assert ms.futasok(b)[-1]["osszegzes"] == ms.REVIEW_APPROVED_NOTE


def test_az_atnezo_osszeomlasa_az_atnezesbe_ter_vissza(m):
    a = ms.letrehoz(m.tabla, "rész", szerep="kutato", ellenor="ellenor")
    ms.atnezest_ker(a, osszegzes="kész")
    e = ms.foglal_atnezes(a, munkas="e", peldany=None)
    ms.munkas_bukott(a, e["current_run_id"], "elszállt")
    assert ms.kartya(a)["status"] == "review"


# ── 9. bontás, pontosítás, raj ────────────────────────────────────────────────

def test_bontas_gyerekek_es_gyoker(m):
    g = ms.letrehoz(m.tabla, "nagy feladat", triage=True)
    ids = ms.bont(g, [{"title": "kutatás", "body": "x", "assignee": "kutato", "parents": []},
                      {"title": "írás", "body": "y", "assignee": "iro", "parents": [0]}],
                  gyoker_szerep="osszegzo", szerzo="bonto", alap_ellenor="ellenor")
    assert len(ids) == 2
    assert ms.kartya(g)["status"] == "todo" and ms.kartya(g)["szerep"] == "osszegzo"
    assert ms.kartya(ids[0])["status"] == "ready" and ms.kartya(ids[1])["status"] == "todo"
    assert ms.kartya(ids[0])["ellenor"] == "ellenor"
    assert "decomposed" in esemenyfajtak(g) and ms.megjegyzesek(g)
    assert ms.tabla(m.tabla)["zaro_id"] == g
    assert ms.bont(g, [{"title": "z"}]) is None                     # egyszer bontható


def test_bontas_kor_es_hibas_elem_semmit_nem_ir(m):
    g = ms.letrehoz(m.tabla, "nagy", triage=True)
    with pytest.raises(ms.MunkasorHiba, match="cyclic"):
        ms.bont(g, [{"title": "a", "parents": [1]}, {"title": "b", "parents": [0]}])
    with pytest.raises(ms.MunkasorHiba):
        ms.bont(g, [{"title": "a"}, {"title": " "}])
    assert ms.kartya(g)["status"] == "triage" and ms.gyerekek(g) == []


def test_pontositas(m):
    g = ms.letrehoz(m.tabla, "ötlet", triage=True)
    assert ms.pontosit(g, cim="Pontos cím", leiras="**Goal** …", szerep="kutato", szerzo="pontosito")
    x = ms.kartya(g)
    assert x["status"] == "ready" and x["cim"] == "Pontos cím" and x["szerep"] == "kutato"
    assert not ms.pontosit(g, cim="újra")


def test_raj_topologia_es_a_kapu(m):
    r = ms.raj(m.tabla, cel="Piaci térkép és döntési javaslat", munkasok=[
        {"profile": "kutato", "title": "Versenytársak", "body": "keresd meg"},
        {"profile": "kutato", "title": "Vevők", "body": "fájdalompontok"}],
        ellenor_szerep="ellenor", osszegzo_szerep="iro")
    assert ms.kartya(r.root_id)["status"] == "done"
    assert [ms.kartya(x)["status"] for x in r.worker_ids] == ["ready", "ready"]
    assert ms.kartya(r.verifier_id)["status"] == "todo" and ms.kartya(r.synthesizer_id)["status"] == "todo"
    assert set(ms.szulok(r.verifier_id)) == set(r.worker_ids)
    assert ms.jegyzet(r.root_id)["topology"]["verifier_id"] == r.verifier_id
    assert ms.tabla(m.tabla)["zaro_id"] == r.synthesizer_id
    for w in r.worker_ids:
        k = foglal(w)
        ms.kesz(w, osszegzes="megvan", futas_id=k["current_run_id"])
    k = foglal(r.verifier_id)
    with pytest.raises(ms.KeszElutasitva, match="gate"):
        ms.kesz(r.verifier_id, osszegzes="jó", futas_id=k["current_run_id"])
    ms.kesz(r.verifier_id, osszegzes="jó", metaadat={"gate": "pass"}, futas_id=k["current_run_id"])
    k = foglal(r.synthesizer_id)
    ms.kesz(r.synthesizer_id, osszegzes="döntési javaslat", eredmeny="# Javaslat", futas_id=k["current_run_id"])
    assert ms.tabla(m.tabla)["status"] == "kesz"
    assert m.jelzesek[-1][0] == "tabla_kesz" and m.jelzesek[-1][1]["eredmeny"] == "# Javaslat"


def test_raj_atomos(m, monkeypatch):
    eredeti, hivas = ms.letrehoz, {"n": 0}

    def figyelt(*a, **kw):
        hivas["n"] += 1
        if hivas["n"] == 3:
            raise RuntimeError("szintetikus hiba a gráf építése közben")
        return eredeti(*a, **kw)
    monkeypatch.setattr(ms, "letrehoz", figyelt)
    with pytest.raises(RuntimeError):
        ms.raj(m.tabla, cel="x", munkasok=[{"profile": "a", "title": "A", "body": "A"},
                                           {"profile": "b", "title": "B", "body": "B"}],
               ellenor_szerep="e", osszegzo_szerep="o")
    assert ms.kartyak(tabla_id=m.tabla, archivalt=True) == []


# ── 10. keret, diszpécser ─────────────────────────────────────────────────────

def test_keret_elozetes_foglalas(m):
    ej = "2026-12-02"
    assert ms.keret_foglal(ej, usd=0.5, s=300, plafon_usd=1.0, plafon_s=3600) is None
    assert ms.keret_foglal(ej, usd=0.5, s=300, plafon_usd=1.0, plafon_s=3600) is None
    assert "pénzkeret" in ms.keret_foglal(ej, usd=0.5, s=300, plafon_usd=1.0, plafon_s=3600)
    ms.keret_elszamol(ej, foglalt_usd=0.5, foglalt_s=300, usd=0.1, s=60)
    assert ms.keret_foglal(ej, usd=0.4, s=300, plafon_usd=1.0, plafon_s=3600) is None
    assert ms.ejszaka(1764716400.0) == "2025-12-02"            # 2025-12-02 23:00 Budapest → az aznapi éjszaka


def test_tick_arnyekban_csak_kiirja_egyszer(m):
    a = ms.letrehoz(m.tabla, "A", szerep="kutato")
    for _ in range(3):
        e = ms.tick(szerepek=["kutato"], arnyek=True)
    assert e.arnyek == [a] and ms.kartya(a)["status"] == "ready"
    assert esemenyfajtak(a).count("arnyek_inditana") == 1


def test_tick_indit_atnezes_helyet_tart_es_inditasi_kudarc(m):
    for i in range(3):
        ms.letrehoz(m.tabla, f"R{i}", szerep="kutato")
    rev = ms.letrehoz(m.tabla, "rev", szerep="kutato", ellenor="ellenor")
    ms.atnezest_ker(rev, osszegzes="kész")
    inditott = []
    e = ms.tick(szerepek=["kutato", "ellenor"], inditas=lambda k: inditott.append(k["id"]), max_futo=2)
    assert len(e.inditott) == 2 and rev in inditott                # egy hely az ellenőré
    rossz = ms.letrehoz(m.tabla, "rossz", szerep="iro", max_retries=1)

    def bukik(k):
        raise OSError("nincs hely")
    e = ms.tick(szerepek=["iro"], inditas=bukik, max_futo=5)
    assert e.zarolva == [rossz] and ms.kartya(rossz)["status"] == "blocked"


def test_tick_tabla_kerete(m):
    tb = ms.tabla_letrehoz("Drága tábla", keret_usd=1.0)["id"]
    a = ms.letrehoz(tb, "A", szerep="kutato")
    ms.tabla_koltes(tb, 1.2)
    e = ms.tick(szerepek=["kutato"], inditas=lambda k: None)
    assert e.kihagyva == [(a, "a tábla kerete elfogyott")] and ms.kartya(a)["status"] == "ready"


# ── 11. a bizonyítéknapló alakja (h2-kapu: kesz_kapu(kartya, bizonyitek) → (ok, indok)) ──────────────────────

def test_bizonyitekos_kapu_a_futtato_bizonyitekat_latja_a_megvalositoet_is(m):
    latott = []

    def naplo_kapu(kartya, bizonyitek):
        latott.append((kartya, bizonyitek))
        ok = any(b.get("eszkoz") == "web_fetch" for b in bizonyitek)
        return ok, "igazolva" if ok else "nincs igazolva — eszköz-bizonyíték nélkül"
    ms.kesz_kapu_bizonyitekkal("bizonyitek", naplo_kapu)
    a = ms.letrehoz(m.tabla, "rész", szerep="kutato", ellenor="ellenor",
                    adat={"ellenorzo_parancsok": ["pytest -q"], "elvart_hatokor": "teljes"})
    k = foglal(a)
    ms.kesz(a, osszegzes="kész", futas_id=k["current_run_id"],
            bizonyitek=[{"eszkoz": "web_fetch", "args": {"url": "https://x.hu"}, "eredmeny": "x" * 5000},
                        {"modell_szerint": "minden zöld"}])
    assert len(ms.futasok(a)[-1]["bizonyitek"][0]["eredmeny"]) == ms.BIZONYITEK_KAR                 # tárolva, vágva
    assert len(ms.futasok(a)[-1]["bizonyitek"]) == 1                                      # az állítás nem bizonyíték
    e = ms.foglal_atnezes(a, munkas="e", peldany=None)
    assert ms.kesz(a, osszegzes="megfelel", futas_id=e["current_run_id"])["status"] == "done"
    kartya, bizonyitek = latott[-1]
    assert kartya["munka"] == f"munkasor:{a}" and kartya["elvart_hatokor"] == "teljes"
    assert kartya["ellenorzo_parancsok"] == ["pytest -q"] and kartya["atnezesbol"] is True
    assert bizonyitek[0]["eszkoz"] == "web_fetch"            # a megvalósító futásáé, az ellenőr jóváhagyásakor
    b = ms.letrehoz(m.tabla, "bizonyíték nélkül")
    kb = foglal(b)
    with pytest.raises(ms.KeszElutasitva, match="eszköz-bizonyíték nélkül"):
        ms.kesz(b, osszegzes="kész", futas_id=kb["current_run_id"])
