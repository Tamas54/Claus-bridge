"""A tanuló bekötése (tanulo_bekotes.py, 2026-11-29): éjszakai lépés, Faber-kérelem a HOPSZ kapuján át, heti jelentés,
havi körszám, a kabin „Tanuló” kártyája — hálózat és Postgres nélkül (MemNyomtar, MemKv, a sandbox messages-tábla).

Futtatás: ~/Claus/claus-bridge-mcp/.venv/bin/python -m pytest -q tests/test_tanulo_bekotes.py"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import faber_relay
import hopsz as H
import pgtar
import tanulo
import tanulo_bekotes as TB
from nyom import MemNyomtar, Nyom
from server import memoria_ir

TOKEN = "123456789:AATanuloTesztBotTokenNagyonTitkos_xyz"
NAP = 24 * 3600
MOST = datetime(2026, 11, 30, 2, 30, tzinfo=timezone.utc).timestamp()       # 03:30 Budapest
EGYEDI = "Zsiráfpaprikás"      # a Kommandant nyers kérdésének egyedi szava: SEHOL nem jelenhet meg

SHARED_MEMORY = ("CREATE TABLE IF NOT EXISTS shared_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, "
                 "value TEXT NOT NULL, category TEXT DEFAULT 'general', tags TEXT DEFAULT '', updated_by TEXT NOT NULL, "
                 "created_at TEXT NOT NULL, updated_at TEXT NOT NULL); "
                 "CREATE UNIQUE INDEX IF NOT EXISTS idx_sm_key ON shared_memory(key);")

KULCSOK = {"mod", "felfedezes", "pg", "nyomok", "nyomok_30nap", "minositett_30nap", "visszajelzes_30nap", "osztalyok",
           "keszult", "elteresek", "gyanus", "jelentes"}


_SZAMLALO = [0]


def _ny(osztaly, szint, siker, *, tabla="", usd=0.01, eszkozok=(), hibak=(), jelek=None, vj=None, kor=1.0,
        kerdes=f"Mondd meg, mi a {EGYEDI} titka, részletesen"):
    _SZAMLALO[0] += 1
    return Nyom(kor_id=f"tb{_SZAMLALO[0]}", cel=osztaly.split("|")[0], osztaly=osztaly, szint=szint,
                tabla_szint=tabla or szint, kimenet=siker, usd=usd, eszkozok=list(eszkozok), eszkoz_hibak=list(hibak),
                jelek=dict(jelek or {}), visszajelzes=vj, kerdes=kerdes, kezdet=MOST - kor * NAP)


def _tar(*nyomok):
    t = MemNyomtar()
    for n in nyomok:
        t.rogzit(n)
    return t


def _szuk(osztaly="feldwebel|elemzes"):
    """A tábla szintje rossz, és az erősebb sem jobb: „nem a modell a szűk keresztmetszet”."""
    rossz = [_ny(osztaly, "olcso", 0.2, eszkozok=["web_fetch", "studio"], hibak=["web_fetch"],
                 jelek={"eszkozhiba": ["web_fetch"], "hiany": True}, vj=-1.0 if i < 4 else None) for i in range(40)]
    ugyanolyan = [_ny(osztaly, "kozep", 0.25, tabla="olcso", eszkozok=["studio"], hibak=["studio"],
                      jelek={"csonka": True}) for _ in range(25)]
    return rossz + ugyanolyan


def _le(osztaly="a|adat"):
    """Az olcsóbb szint mérten ugyanolyan jó: eltérés lefelé."""
    return ([_ny(osztaly, "kozep", 1.0, usd=0.03) for _ in range(30)]
            + [_ny(osztaly, "olcso", 1.0, tabla="kozep", usd=0.005) for _ in range(120)])


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    monkeypatch.delenv("TANULO_MOD", raising=False)
    monkeypatch.delenv("TANULO_FELFEDEZES", raising=False)
    TB.gyorstar_urit()
    yield
    TB.gyorstar_urit()


@pytest.fixture
def bridge(get_db, monkeypatch):
    c = get_db()
    c.executescript(SHARED_MEMORY)
    c.commit()
    c.close()
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    monkeypatch.delenv("HOPSZ_NAPI_MAX", raising=False)
    elozo = dict(H._DEPS)
    H.beallit(get_db=get_db, memoria_ir=memoria_ir, bot_token=lambda: TOKEN)
    yield get_db
    H._DEPS.clear()
    H._DEPS.update(elozo)


def _kerelmek(get_db) -> list[dict]:
    c = get_db()
    try:
        sorok = c.execute("SELECT subject, message FROM messages WHERE recipient = 'faber' ORDER BY id").fetchall()
    finally:
        c.close()
    out = []
    for r in sorok:
        t = faber_relay.ellenoriz(faber_relay.kulcs(TOKEN), r["message"])
        assert t is not None and t["tipus"] == "szandek" and r["subject"] == "faber:szandek"     # aláírt, a meglévő úton
        out.append({**json.loads(t["adat"]), "_nyers": r["message"]})
    return out


# ══ 1. AZ ÉJSZAKAI LÉPÉS ════════════════════════════════════════════════════════════════════════════════════════

def test_ejszakai_frissit_es_egy_kerelem_osszesitessel(bridge):
    nt, kv = _tar(*_szuk(), *_le()), pgtar.MemKv()
    ki = TB.ejszakai(nyomtar=nt, tar=kv, most=MOST)
    assert kv.olvas(tanulo.TABLA_KULCS) is not None                     # a tábla elmentve
    assert ki["nyomok"] == 215 and ki["osztalyok"] == 2 and ki["elteresek"] == 1
    assert len(ki["kerelmek"]) == 1 and ki["kihagyva"] == []
    (k,) = _kerelmek(bridge)
    assert k["forras"] == "tanulo" and k["szandek"] == "kivansag" and k["repo"] == "bridge"
    assert k["eszkoz"] == "tanuló · feldwebel|elemzes"
    s = k["szoveg"]
    assert EGYEDI.lower() not in k["_nyers"].lower() and "titka" not in s          # nyers kérdésszöveg nincs
    assert "szűk keresztmetszet" in s and "feldwebel|elemzes" in s
    assert "olcso n=40" in s and "kozep n=25" in s                                  # szintenként n és arány
    assert "web_fetch 40×" in s and "studio 25×" in s                               # a hibázó eszközök, gyakoriság
    assert "hiany 40" in s and "csonka 25" in s and "eszkozhiba 40" in s           # a jelek gyakorisága
    assert "−1-es jele: 4 körön" in s
    assert "eszköz, prompt vagy adat" in s and "teszt a hibára" in s


def test_ejszakai_masnap_ugyanarra_nem_megy_ujra(bridge):
    nt, kv = _tar(*_szuk()), pgtar.MemKv()
    assert len(TB.ejszakai(nyomtar=nt, tar=kv, most=MOST)["kerelmek"]) == 1
    ki = TB.ejszakai(nyomtar=nt, tar=kv, most=MOST + NAP)
    assert ki["kerelmek"] == [] and "7 napon belül" in ki["kihagyva"][0]
    assert ki["kihagyva"][0].startswith("feldwebel|elemzes: ")
    assert len(_kerelmek(bridge)) == 1
    assert len(TB.ejszakai(nyomtar=nt, tar=kv, most=MOST + 8 * NAP)["kerelmek"]) == 1    # 7 nap után újra szólhat


def test_ejszakai_napi_plafon_kozos_a_hopsz_szal(bridge, monkeypatch):
    monkeypatch.setenv("HOPSZ_NAPI_MAX", "1")
    nt, kv = _tar(*_szuk("feldwebel|elemzes"), *_szuk("ugynok|kereses")), pgtar.MemKv()
    ki = TB.ejszakai(nyomtar=nt, tar=kv, most=MOST)
    assert len(ki["kerelmek"]) == 1 and len(ki["kihagyva"]) == 1 and "napi plafon (1)" in ki["kihagyva"][0]
    assert len(_kerelmek(bridge)) == 1


def test_ejszakai_hopsz_nelkul_kimondja_es_nem_dob(monkeypatch):
    monkeypatch.setenv("HOPSZ_AUTO", "1")
    elozo = dict(H._DEPS)
    H._DEPS.clear()
    try:
        ki = TB.ejszakai(nyomtar=_tar(*_szuk()), tar=pgtar.MemKv(), most=MOST)
    finally:
        H._DEPS.update(elozo)
    assert ki["kerelmek"] == [] and "nincs bekötve" in ki["kihagyva"][0]
    monkeypatch.setenv("HOPSZ_AUTO", "0")
    ki = TB.ejszakai(nyomtar=_tar(*_szuk()), tar=pgtar.MemKv(), most=MOST)
    assert ki["kerelmek"] == [] and "HOPSZ_AUTO=0" in ki["kihagyva"][0]


def test_ejszakai_nyomtar_hibaja_ures_eredmeny():
    class Rossz:
        def listaz(self, **_):
            raise RuntimeError("nincs adatbázis")
    ki = TB.ejszakai(nyomtar=Rossz(), tar=pgtar.MemKv(), most=MOST)
    assert (ki["nyomok"], ki["kerelmek"]) == (0, []) and "frissítés nem sikerült" in ki["kihagyva"][0]


# ══ 2. A HETI JELENTÉS ══════════════════════════════════════════════════════════════════════════════════════════

def _jelolt_nyomok():
    """Hat különböző, sikeres eszközsor (6, 5, 5, 4, 4, 3 kör): csak az első öt kerülhet a jelentésbe."""
    ki = []
    for i, db in enumerate((6, 5, 5, 4, 4, 3)):
        ki += [_ny("b|kereses", "kozep", 1.0, eszkozok=[f"e{i}_keres", f"e{i}_olvas"]) for _ in range(db)]
    return ki


def test_heti_jelentes_elteressel_es_az_elso_5_jelolttel():
    nt, kv = _tar(*_le(), *_jelolt_nyomok()), pgtar.MemKv()
    tanulo.frissit(nt, kv, most=MOST)
    s = TB.heti_jelentes(nyomtar=nt, tar=kv, most=MOST)
    assert "↓ a|adat: közép → olcsó" in s and "Havi hatás:" in s
    assert "Eljárás-jelöltek" in s
    sorok = [x for x in s.splitlines() if x.startswith("• ")]
    assert len(sorok) == 5 and sorok[0] == "• e0_keres → e0_olvas: 6 kör, átlagos siker 100%, osztály: b|kereses."
    assert "e5_keres" not in s
    assert EGYEDI.lower() not in s.lower() and "titka" not in s                     # példakérdés nincs


def test_heti_jelentes_elteres_es_jelolt_nelkul_egy_mondat():
    nt, kv = _tar(*[_ny("a|adat", "kozep", 1.0) for _ in range(30)]), pgtar.MemKv()
    tanulo.frissit(nt, kv, most=MOST)
    s = TB.heti_jelentes(nyomtar=nt, tar=kv, most=MOST)
    assert "\n" not in s and s.endswith(".") and s.count(". ") == 0
    assert "nincs eltérés" in s and "30 nyom" in s


def test_heti_jelentes_ures_nyomtarral():
    kv = pgtar.MemKv()
    assert TB.heti_jelentes(nyomtar=MemNyomtar(), tar=kv, most=MOST) == "Tanuló: még nincs elég nyom."


def test_heti_jelentes_tarolt_tabla_nelkul_a_nyomokbol_mentes_nelkul():
    nt, kv = _tar(*_le()), pgtar.MemKv()
    s = TB.heti_jelentes(nyomtar=nt, tar=kv, most=MOST)
    assert "↓ a|adat: közép → olcsó" in s
    assert kv.olvas(tanulo.TABLA_KULCS) is None


def test_heti_jelentes_a_tarolt_tablat_hasznalja():
    nt, kv = _tar(*_le()), pgtar.MemKv()
    tanulo.frissit(nt, kv, most=MOST)
    ures = MemNyomtar()     # a nyomok közben eltűntek: a jelentés a tárolt táblából szól
    assert "↓ a|adat: közép → olcsó" in TB.heti_jelentes(nyomtar=ures, tar=kv, most=MOST)


# ══ 3. HAVI KÖRSZÁM ═════════════════════════════════════════════════════════════════════════════════════════════

def test_havi_korok_csak_az_utolso_30_nap():
    nyomok = ([_ny("a|adat", "kozep", 1.0, kor=29.5) for _ in range(3)] + [_ny("a|adat", "kozep", 1.0, kor=31)]
              + [_ny("b|level", "olcso", None, kor=1)] + [_ny("c|kod", "olcso", 1.0, kor=40)])
    assert TB.havi_korok(nyomok, most=MOST) == {"a|adat": 3, "b|level": 1}
    assert TB.havi_korok(None, most=MOST) == {}                                     # hibánál üres, nem kivétel


# ══ 4. A KABIN ══════════════════════════════════════════════════════════════════════════════════════════════════

class _Szamlalo(MemNyomtar):
    def __init__(self, *nyomok):
        super().__init__()
        self.olvasas = 0
        for n in nyomok:
            self.rogzit(n)

    def listaz(self, **kw):
        self.olvasas += 1
        return super().listaz(**kw)


def test_kabin_allapot_kulcsai_es_tartalma():
    nyomok = _szuk() + _le()
    nyomok[0].visszajelzes, nyomok[-1].visszajelzes = -1.0, 1.0
    nt, kv = _Szamlalo(*nyomok), pgtar.MemKv()
    tanulo.frissit(nt, kv, most=MOST)
    a = TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST)
    assert set(a) == KULCSOK and set(a["visszajelzes_30nap"]) == {"plusz", "minusz"}
    assert (a["mod"], a["felfedezes"], a["nyomok"], a["osztalyok"]) == ("arnyek", 0, 215, 2)
    assert a["nyomok_30nap"] == 215 and a["minositett_30nap"] == 215
    assert a["visszajelzes_30nap"] == {"plusz": 1, "minusz": 4}
    assert a["keszult"].startswith("2026-11-30T03:30")                              # budapesti idő, ISO
    (e,) = a["elteresek"]
    assert set(e) == {"osztaly", "tabla_szint", "javasolt", "irany", "indok", "megtakaritas_usd"}
    assert (e["osztaly"], e["javasolt"], e["irany"]) == ("a|adat", "olcso", "le")
    assert a["gyanus"] == [{"osztaly": "feldwebel|elemzes", "indok": a["gyanus"][0]["indok"]}]
    assert "szűk keresztmetszet" in a["gyanus"][0]["indok"]
    assert "↓ a|adat" in a["jelentes"] and EGYEDI.lower() not in json.dumps(a, ensure_ascii=False).lower()
    json.dumps(a)                                                                   # JSON-ba írható (az /api/ui/allapot)


def test_kabin_gyorstar_60_mp_en_belul_nem_olvas_ujra():
    nt, kv = _Szamlalo(*_le()), pgtar.MemKv()
    a1 = TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST)
    nt.rogzit(_ny("a|adat", "kozep", 1.0))
    a2 = TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST + 59)
    assert nt.olvasas == 1 and a2 == a1
    a2["elteresek"].append("x")                                                     # a hívó nem írja át a gyorstárat
    assert TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST + 30)["elteresek"] == a1["elteresek"]
    a3 = TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST + 61)
    assert nt.olvasas == 2 and a3["nyomok_30nap"] == a1["nyomok_30nap"] + 1
    TB.gyorstar_urit()
    TB.kabin_allapot(nyomtar=nt, tar=kv, most=MOST + 62)
    assert nt.olvasas == 3


def test_kabin_nyomtar_es_tar_hibaja_ertelmes_ures_allapot():
    class Rossz:
        def listaz(self, **_):
            raise RuntimeError("rossz DSN")

    class RosszKv:
        def olvas(self, *_a, **_k):
            raise RuntimeError("rossz DSN")
    a = TB.kabin_allapot(nyomtar=Rossz(), tar=RosszKv(), most=MOST)
    assert set(a) == KULCSOK
    assert (a["nyomok"], a["nyomok_30nap"], a["osztalyok"], a["keszult"], a["elteresek"]) == (0, 0, 0, None, [])
    assert a["jelentes"] == "Tanuló: még nincs elég nyom."
    # a tábla él, csak a nyomtár esett ki: a tábla adata megmarad
    nt, kv = _tar(*_le()), pgtar.MemKv()
    tanulo.frissit(nt, kv, most=MOST)
    b = TB.kabin_allapot(nyomtar=Rossz(), tar=kv, most=MOST)
    assert b["nyomok"] == 150 and b["nyomok_30nap"] == 0 and len(b["elteresek"]) == 1


# ══ 5. A HOPSZ KAPUJA: a régi hívás változatlan ═════════════════════════════════════════════════════════════════

def test_a_regi_hopsz_jelez_hivas_valtozatlan(bridge):
    lel = H.Lelet("hiany", "read_gmail_attachment", "ParseError", "Parse error: no content type for partname", "x")
    assert H.jelez(lel, feladat="a docx olvasása", probalt="read_gmail_attachment → hiba", most=MOST)
    (k,) = _kerelmek(bridge)
    assert k["forras"] == "hopsz" and k["szoveg"].startswith("HOPSZ (automatikus): read_gmail_attachment nem ment")
    assert k["szoveg"] == H.kivansag(lel, feladat="a docx olvasása", probalt="read_gmail_attachment → hiba")


def test_a_hopsz_jelez_sajat_szoveggel_kitakarva(bridge, monkeypatch):
    monkeypatch.setenv("VALAMI_API_KEY", "kornyezetiTitok-98765")
    lel = H.Lelet("hiany", "tanuló · x|y", "szuk_keresztmetszet", "összesítés", kulcs="tanulo|x|y|olcso")
    assert H.jelez(lel, feladat="—", probalt="—", most=MOST, forras="tanulo",
                   szoveg="TANULÓ: kornyezetiTitok-98765 nélkül")
    (k,) = _kerelmek(bridge)
    assert k["forras"] == "tanulo" and k["szoveg"] == "TANULÓ: *** nélkül"
    assert "kornyezetiTitok" not in k["_nyers"]
