"""PULT (Opus-prompt 12/8): a saját termékek telemetriája — lekérdezés, védelem, válasz, Faber-érzékelő, bekötés.

A tesztek hálózat nélkül futnak: a termékek végpontját a `pult._HTTP` cseréje adja. A Postgres-tár próbája eldobható
konténeren fut (`PULT_TESZT_DSN`), különben kimarad.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import pytest

import pult as P

MOST = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
KULCS = "pult-teszt-kulcs-0123456789"
CLAUDE = "claude-sonnet-5-5"


def _run(c):
    return asyncio.run(c)


def _valasz(termek="echolot", **felulir):
    d = {
        "pult": 1, "termek": termek, "generalva": "2026-11-30T09:59:00+00:00", "inditas": "2026-11-28T08:00:00+00:00",
        "metrikak": {
            "belepesek": {"24h": 12, "7d": 80, "egyseg": "egyedi belépett felhasználó", "forras": "users.last_login_at"},
            "regisztraciok": {"24h": 1, "7d": 5, "osszes": 230, "forras": "users.created_at"},
            "keresesek": {"24h": 340, "7d": 2100, "forras": "memória", "bontas": {"oldal": {"24h": 300, "7d": 2000},
                                                                               "mcp": {"24h": 40, "7d": 100}}},
            "forgalom": {"24h": 15300, "7d": 99000, "egyseg": "HTTP-kérés", "forras": "memória"},
            "hibak": {"24h": 3, "7d": 20, "forras": "memória"},
        },
        "nem_mert": {},
        "top_szavak": [{"szo": "ukrajna", "db": 40}, {"szo": "infláció", "db": 7}, {"szo": "ritka", "db": 2}],
        "top_szavak_kuszob": 3,
    }
    d.update(felulir)
    return d


class Halo:
    """A termékek végpontjai: url-részlet → (status, törzs) vagy kivétel. Minden hívást feljegyez."""

    def __init__(self, valaszok: dict):
        self.valaszok = valaszok
        self.hivasok: list[tuple[str, dict]] = []

    async def __call__(self, cim, fejlec, ido):
        self.hivasok.append((cim, dict(fejlec)))
        for resz, v in self.valaszok.items():
            if resz in cim:
                if isinstance(v, BaseException):
                    raise v
                status, torzs = v
                return status, (json.dumps(torzs, ensure_ascii=False).encode() if isinstance(torzs, dict)
                                else (torzs or b""))
        return 404, b""


@pytest.fixture
def halo(monkeypatch):
    for t in P.TERMEKEK.values():
        monkeypatch.delenv(t["kulcs_env"], raising=False)
        monkeypatch.delenv(t["url_env"], raising=False)
    monkeypatch.setenv("PULT_KULCS", KULCS)
    monkeypatch.delenv("PULT_FABER", raising=False)

    def keszit(valaszok):
        h = Halo(valaszok)
        monkeypatch.setattr(P, "_HTTP", h)
        return h
    return keszit


def _osszes_rendben():
    return {"echolotnews.com": (200, _valasz("echolot")), "lexonomics": (200, _valasz("lexonomics")),
            "ai-conversioneditor": (200, _valasz("studio")), "statadatokmcp": (200, _valasz("statdata"))}


# ══ 1. SZÁNDÉK ═════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, kell", [
    ("Hányan léptek be a Lexonomicsba tegnap?", ["lexonomics"]),
    ("Mekkora az Echolot forgalma?", ["echolot"]),
    ("Mit kerestek a legtöbben a Lexonomicsban?", ["lexonomics"]),
    ("Vannak hibák a Studióban?", ["studio"]),
    ("hány regisztráció jött a StatData-ba?", ["statdata"]),
    ("mutasd a pultot", ["lexonomics", "echolot", "studio", "statdata"]),
    ("Mi a telemetria az Echolotnál?", ["echolot"]),
    ("hogy állnak a felhasználóink?", ["lexonomics", "echolot", "studio", "statdata"]),
])
def test_szandek(szoveg, kell):
    assert P.szandek(szoveg) == kell


@pytest.mark.parametrize("szoveg", [
    "keress az Echolotban ukrán híreket", "mi a helyzet a forinttal?", "írj a Studióval egy diasort",
    "a bárpultnál ültem", "Lexonomics: mit mond a Ptk. 6:519?", ""])
def test_nem_pult_szandek(szoveg):
    assert P.szandek(szoveg) == []


# ══ 2. LEKÉRDEZÉS: állapotok, a kulcs csak fejlécben, „ismeretlen”, nem 0 ═════════════════════════════════════════

def test_rendben_kulcs_csak_a_fejlecben_es_az_alapcim(halo):
    h = halo(_osszes_rendben())
    b = _run(P.lekerdez("echolot", most=MOST))
    assert b.allapot == "rendben" and b.adat["metrikak"]["forgalom"]["24h"] == 15300
    [(cim, fejlec)] = h.hivasok
    assert cim == "https://echolotnews.com/api/pult" and KULCS not in cim
    assert fejlec == {"Authorization": f"Bearer {KULCS}"}


def test_termekkulcs_elsobb_a_kozosnel_es_az_url_felulirhato(halo, monkeypatch):
    monkeypatch.setenv("PULT_KULCS_STUDIO", "sajat-studio-kulcs-xyz")
    monkeypatch.setenv("PULT_STUDIO_URL", "https://studio.pelda/api/pult")
    h = halo({"studio.pelda": (200, _valasz("studio"))})
    assert _run(P.lekerdez("studio", most=MOST)).allapot == "rendben"
    assert h.hivasok == [("https://studio.pelda/api/pult", {"Authorization": "Bearer sajat-studio-kulcs-xyz"})]


def test_kulcs_nelkul_nincs_bekotve_es_nincs_hivas(halo, monkeypatch):
    monkeypatch.delenv("PULT_KULCS")
    h = halo(_osszes_rendben())
    b = _run(P.lekerdez("lexonomics", most=MOST))
    assert b.allapot == "nincs_bekotve" and "PULT_KULCS_LEXONOMICS" in b.ok and h.hivasok == []


@pytest.mark.parametrize("valasz, resz", [
    ((404, b""), "HTTP 404"),
    ((401, b""), "nem ugyanaz a kulcs"),
    ((503, b"Service Unavailable"), "HTTP 503"),
    ((302, b""), "átirányít"),
    ((200, b"<html>nem json</html>"), "nem olvasható"),
    ((200, {"pult": 1, "termek": "lexonomics", "metrikak": {}}), "Pult-szerződés"),
    (asyncio.TimeoutError(), "nem válaszolt"),
    (ConnectionError(f"https://echolotnews.com/api/pult?key={KULCS}"), "ConnectionError"),
])
def test_hibak_ismeretlen_okkal_titok_nelkul(halo, valasz, resz):
    halo({"echolotnews.com": valasz})
    b = _run(P.lekerdez("echolot", most=MOST))
    assert b.allapot == "ismeretlen" and resz in b.ok and KULCS not in b.ok
    s = P.osszeall([b], MOST)
    assert "ismeretlen (nem 0)" in s and KULCS not in s


@pytest.mark.parametrize("szennyezes, minta", [
    ({"forras": "users: kovacs.janos@pelda.hu"}, "e-mail-cím"),
    ({"megjegyzes": "utolsó kliens 84.2.11.190"}, "IP-cím"),
    ({"megjegyzes": "kliens 2001:db8:85a3:0:0:8a2e:370:7334"}, "IP-cím"),
])
def test_szemelyes_adatnak_lato_minta_egesz_valaszt_eldobja(halo, szennyezes, minta, caplog):
    d = _valasz("echolot")
    d["metrikak"]["hibak"].update(szennyezes)
    halo({"echolotnews.com": (200, d)})
    with caplog.at_level(logging.ERROR, logger="pult"):
        b = _run(P.lekerdez("echolot", most=MOST))
    assert b.allapot == "ismeretlen" and minta in b.ok and b.adat == {}
    s = P.osszeall([b], MOST)
    assert "@" not in s and "84.2.11.190" not in s and "kovacs" not in s
    assert "kovacs" not in caplog.text and "84.2" not in caplog.text


def test_tisztit_csak_a_szerzodes_mezoi_es_a_szokuszob():
    d = _valasz("echolot")
    d["metrikak"]["forgalom"]["felhasznalok"] = ["x", "y"]          # idegen mező: el
    d["metrikak"]["hibak"]["24h"] = -5                              # negatív: nem szám
    d["metrikak"]["belepesek"]["24h"] = True                        # bool: nem szám
    d["metrikak"]["regisztraciok"] = "sok"                         # nem szótár: nem mért
    d["extra"] = {"emailek": ["a"]}
    d["top_szavak"] = [{"szo": "ukrajna", "db": 40}, {"szo": "2024", "db": 30}, {"szo": "ab", "db": 30},
                       {"szo": "kovács2", "db": 9}, {"szo": "ritka", "db": 2}, {"szo": "Jogszabály", "db": 3},
                       {"szo": "x" * 60, "db": 9}]
    d["top_szavak_kuszob"] = 1                                      # a termék lazább küszöbe sem enged 3 alá
    t = P.tisztit(d, "echolot")
    assert set(t) == {"metrikak", "nem_mert", "top_szavak", "top_szavak_kuszob", "generalva", "inditas"}
    assert "felhasznalok" not in t["metrikak"]["forgalom"] and t["metrikak"]["hibak"]["24h"] is None
    assert t["metrikak"]["belepesek"]["24h"] is None and "regisztraciok" not in t["metrikak"]
    assert t["nem_mert"]["regisztraciok"] == "a termék nem adta meg"
    assert t["top_szavak"] == [{"szo": "ukrajna", "db": 40}, {"szo": "jogszabály", "db": 3}]
    assert t["top_szavak_kuszob"] == P.SZO_KUSZOB


# ══ 3. A VÁLASZ: forrás és időpont termékenként, „nem mért”, részleges ═════════════════════════════════════════════

def test_valasz_forras_idopont_nem_mert_reszleges(halo):
    d = _valasz("statdata", metrikak={
        "keresesek": {"24h": 50, "7d": None, "forras": "memória", "reszleges": True},
        "forgalom": {"24h": 900, "7d": 900, "egyseg": "eszközhívás", "reszleges": True},
        "hibak": {"24h": 0, "7d": 0}},
        nem_mert={"belepesek": "a StatData-nak nincs felhasználói fiókja",
                  "regisztraciok": "a StatData-nak nincs felhasználói fiókja"},
        inditas="2026-11-30T06:00:00+00:00")
    halo({"statadatokmcp": (200, d), "echolotnews.com": (503, b"")})
    d2 = json.loads(_run(P.hiv({"termek": ["statdata", "echolot"]}, modell=CLAUDE, most=MOST)))
    s = d2["valasz"]
    assert "▸ StatData\n" in s and "▸ Echolot — ISMERETLEN" in s
    assert "Belépések: nem mért (nem 0) — a StatData-nak nincs felhasználói fiókja" in s
    assert "Keresések: 24 óra 50 · 7 nap ismeretlen" in s and "részleges" in s and "2026-11-30 07:00" in s
    assert "Hibák: 24 óra 0 · 7 nap 0" in s                     # a valódi 0 nulla, az ismeretlen nem
    assert "Forrás: https://statadatokmcp-production.up.railway.app/api/pult" in s
    assert "a termék számolta: 2026-11-30 10:59" in s and s.count("lekérdezve: 2026-11-30 11:00") == 2
    assert "Keresőszó: egy sem érte el a küszöböt" not in s       # a „ritka” (2) és társai: lásd lent


def test_keresoszavak_a_kuszob_folott_es_a_bontas(halo):
    halo(_osszes_rendben())
    s = json.loads(_run(P.hiv({"termek": ["echolot"]}, modell=CLAUDE, most=MOST)))["valasz"]
    assert "Leggyakoribb keresőszavak (7 nap, legalább 3 különböző keresőtől): ukrajna 40, infláció 7" in s
    assert "ritka" not in s and "oldal: 24 óra 300, 7 nap 2 000" in s and "Forgalom: 24 óra 15 300" in s


@pytest.mark.parametrize("modell", ["deepseek-ai/DeepSeek-V4-Pro", "moonshotai/Kimi-K2.7", "zai-org/GLM-5", ""])
def test_kinai_modell_nem_kapja(halo, modell):
    h = halo(_osszes_rendben())
    s = _run(P.hiv({}, modell=modell, most=MOST))
    assert json.loads(s)["error"].startswith(P.CSAK_CLAUDE) and h.hivasok == []


def test_termek_nelkul_a_szoveg_dont_kulonben_mind(halo):
    h = halo(_osszes_rendben())
    d = json.loads(_run(P.hiv({}, modell=CLAUDE, kor={"text": "Hányan léptek be a Lexonomicsba?"}, most=MOST)))
    assert d["termekek"] == ["lexonomics"] and len(h.hivasok) == 1
    d = json.loads(_run(P.hiv({}, modell=CLAUDE, kor={"text": "szia"}, most=MOST)))
    assert d["termekek"] == list(P.TERMEKEK)
    assert P.tartalom(P.ESZKOZ, json.dumps(d)) and not P.tartalom(P.ESZKOZ, '{"error": "x"}')


# ══ 4. AZ ÍTÉLET (determinisztikus) ═══════════════════════════════════════════════════════════════════════════════

def _p(ora_elotte: float, *, allapot="rendben", http=200, ok="", **met):
    m = {k: (v if isinstance(v, dict) else {"24h": v}) for k, v in met.items()}
    return P.Pillanat(MOST - timedelta(hours=ora_elotte), "echolot", allapot, http, ok, m)


def test_tartos_hiba_harom_meresen_ket_oran_at():
    t = [_p(3, hibak=60, forgalom=1000), _p(2, hibak=55, forgalom=1000), _p(1, hibak=50, forgalom=1000),
         _p(0, hibak=50, forgalom=1000)]
    [j] = P.itel("echolot", t, most=MOST)
    assert j.jel == "tartos_hiba" and j.alairas == "pult|echolot|tartos_hiba|hibak" and "50" in j.leiras


@pytest.mark.parametrize("t", [
    [_p(1, hibak=50, forgalom=1000), _p(0, hibak=50, forgalom=1000)],                         # csak két mérés
    [_p(1.5, hibak=50, forgalom=1000), _p(1, hibak=50, forgalom=1000), _p(0, hibak=50, forgalom=1000)],  # 1,5 óra
    [_p(3, hibak=60, forgalom=10000), _p(2, hibak=60, forgalom=10000), _p(0, hibak=60, forgalom=10000)],  # 0,6%
    [_p(3, hibak=10), _p(2, hibak=10), _p(0, hibak=10)],                                       # 20 alatt
    [_p(3, hibak=60, forgalom=100), _p(2, hibak=60, forgalom=100), _p(1, hibak=2, forgalom=100),
     _p(0, hibak=60, forgalom=100)],                                                            # megszakadt sor
])
def test_nem_tartos_hiba(t):
    assert P.itel("echolot", t, most=MOST) == []


def test_elerhetetlen_hat_oran_at_de_a_404_es_a_401_beallitas():
    ki = [_p(h, allapot="ismeretlen", http=None, ok="a végpont 15 mp alatt nem válaszolt") for h in (7, 5, 3, 1, 0)]
    [j] = P.itel("echolot", ki, most=MOST)
    assert j.jel == "elerhetetlen" and "7.0 órája" in j.leiras
    assert P.itel("echolot", ki[1:], most=MOST) == []                                          # csak 5 óra
    for http in (404, 401):
        assert P.itel("echolot", [_p(h, allapot="ismeretlen", http=http) for h in (7, 5, 3, 1, 0)], most=MOST) == []


def _het(ertek_ma, *, alap=100, reszleges=False, nap=7):
    t = [_p(24 * n, keresesek=alap, forgalom=5000) for n in range(nap, 0, -1)]
    t += [_p(24 * n - 1, keresesek=alap, forgalom=5000) for n in range(nap, 0, -1)]
    t = sorted(t, key=lambda p: p.ido)
    t.append(_p(1, keresesek={"24h": ertek_ma, "reszleges": reszleges}, forgalom=5000))
    t.append(_p(0, keresesek={"24h": ertek_ma, "reszleges": reszleges}, forgalom=5000))
    return t


def test_visszaeses_a_het_medianjanak_fele_alatt_ket_meresen():
    [j] = P.itel("echolot", _het(30), most=MOST)
    assert j.jel == "visszaeses" and j.metrika == "keresesek" and "30%" in j.leiras and "mediánja 100" in j.leiras


@pytest.mark.parametrize("t", [
    _het(60),                                  # 60%: nem esés
    _het(30, alap=15),                         # a medián 20 alatt: kis szám, zaj
    _het(30, reszleges=True),                  # újraindulás utáni szám: nem ítél
    _het(30, nap=4),                           # 5 napnál kevesebb összevetés
])
def test_nem_visszaeses(t):
    assert P.itel("echolot", t, most=MOST) == []


def test_egyetlen_mereses_zuhanas_nem_visszaeses():
    t = _het(100)
    t[-1] = _p(0, keresesek=10, forgalom=5000)
    assert P.itel("echolot", t, most=MOST) == []


# ══ 5. A FABER-ÉRZÉKELŐ: árnyék, 7 napos tiltás, élő mód a HOPSZ kapuján ═══════════════════════════════════════════

@pytest.fixture
def erzekelo(halo, monkeypatch):
    """Egy tár elő-töltve: az Echolot 3 órája tartósan hibás; a hívások a hopsz.jelez felé feljegyezve."""
    import hopsz
    t = P.MemTar()
    for h in (3, 2, 1):
        t.ment(_p(h, hibak=80, forgalom=1000))
    d = _valasz("echolot")
    d["metrikak"]["hibak"] = {"24h": 80, "7d": 300}
    d["metrikak"]["forgalom"] = {"24h": 1000, "7d": 7000}
    halo({"echolotnews.com": (200, d), "lexonomics": (200, _valasz("lexonomics"))})
    monkeypatch.delenv("PULT_KULCS")
    monkeypatch.setenv("PULT_KULCS_ECHOLOT", KULCS)
    hivasok = []

    def jelez(lelet, **kw):
        hivasok.append((lelet, kw))
        return 4242
    monkeypatch.setattr(hopsz, "jelez", jelez)
    return t, hivasok


def test_arnyekban_csak_a_naplo_kerelem_nem_megy(erzekelo):
    t, hivasok = erzekelo
    ki = _run(P.kor(most=MOST, tar_=t))
    assert ki["mod"] == "arnyek" and ki["termekek"] == ["echolot:rendben"]
    assert ki["naplozva"] == ["pult|echolot|tartos_hiba|hibak:arnyek"] and ki["kerelmek"] == [] and hivasok == []
    [j] = t.jelzesek()
    assert j["kimenet"] == "arnyek" and j["mod"] == "arnyek" and "ukrajna" not in j["leiras"]
    # a tárolt pillanat csak a számokat viszi, a keresőszót nem
    assert all("top_szavak" not in json.dumps(p.metrikak) and "ukrajna" not in json.dumps(p.metrikak)
               for p in t.pillanatok)


def test_het_napos_ismetles_tiltas(erzekelo):
    t, _ = erzekelo
    _run(P.kor(most=MOST, tar_=t))
    ki = _run(P.kor(most=MOST + timedelta(hours=1), tar_=t))
    assert ki["naplozva"] == [] and "7 napon belül már jelezve" in ki["kihagyva"][0]
    ki = _run(P.kor(most=MOST + timedelta(days=6, hours=23), tar_=t))
    assert ki["naplozva"] == []
    # a hiba hét nap múlva is áll: a jelzés egyszer megismétlődik, aztán megint hét napig csend
    ki = _run(P.kor(most=MOST + timedelta(days=7, minutes=1), tar_=t))
    assert ki["naplozva"] == ["pult|echolot|tartos_hiba|hibak:arnyek"]
    assert _run(P.kor(most=MOST + timedelta(days=7, hours=1), tar_=t))["naplozva"] == []
    assert len(t.jelzesek()) == 2


def test_elo_modban_a_hopsz_kapujan_at_osszesitessel(erzekelo, monkeypatch):
    t, hivasok = erzekelo
    monkeypatch.setenv("PULT_FABER", "el")
    ki = _run(P.kor(most=MOST, tar_=t))
    assert ki["kerelmek"] == [4242] and ki["naplozva"] == ["pult|echolot|tartos_hiba|hibak:kerelem"]
    [(lelet, kw)] = hivasok
    import hopsz
    assert hopsz.repo_eszkozhoz(lelet.eszkoz) == "echolot" and lelet.kulcs == "pult|echolot|tartos_hiba|hibak"
    # a gépi Faber kapuja csak a hopsz/tanulo forrást ismeri — más forrás ott kapu nélkül futna
    assert kw["forras"] == P.FABER_FORRAS and kw["forras"] in P.GEPI_FABER_FORRASOK
    assert kw["szoveg"].startswith("PULT (automatikus): Echolot: a 24 órás hibaszám 80")
    assert "ukrajna" not in kw["szoveg"] and KULCS not in kw["szoveg"]
    assert t.jelzesek()[0]["kerelem"] == 4242


def test_a_lexonomicsnak_nincs_muhelye_csak_naplo(halo, monkeypatch):
    import hopsz
    monkeypatch.setenv("PULT_FABER", "el")
    t = P.MemTar()
    for h in (3, 2, 1):
        t.ment(P.Pillanat(MOST - timedelta(hours=h), "lexonomics", "rendben", 200, "", {"hibak": {"24h": 99}}))
    d = _valasz("lexonomics")
    d["metrikak"]["hibak"] = {"24h": 99}
    del d["metrikak"]["forgalom"]
    halo({"lexonomics": (200, d)})
    monkeypatch.setattr(hopsz, "jelez", lambda *a, **k: pytest.fail("a Lexonomicsnak nincs Faber-műhelye"))
    monkeypatch.setenv("PULT_KULCS", KULCS)
    for nev in ("echolot", "studio", "statdata"):
        monkeypatch.setenv(P.TERMEKEK[nev]["url_env"], "")
    ki = _run(P.kor(most=MOST, tar_=t))
    assert "pult|lexonomics|tartos_hiba|hibak:nincs_muhely" in ki["naplozva"]


def test_ki_modban_nem_fut_es_kulcs_nelkul_sem(halo, monkeypatch):
    h = halo(_osszes_rendben())
    monkeypatch.setenv("PULT_FABER", "ki")
    assert _run(P.kor(most=MOST, tar_=P.MemTar()))["termekek"] == [] and h.hivasok == []
    assert P.cron_lepes(MOST) is False
    monkeypatch.setenv("PULT_FABER", "arnyek")
    monkeypatch.delenv("PULT_KULCS")
    assert "egy termék sincs bekötve" in _run(P.kor(most=MOST, tar_=P.MemTar()))["kihagyva"][0]
    assert P.cron_lepes(MOST) is False and h.hivasok == []


def test_a_jelzesek_nezet(erzekelo):
    t, _ = erzekelo
    _run(P.kor(most=MOST, tar_=t))
    d = json.loads(_run(P.hiv({"nezet": "jelzesek"}, modell=CLAUDE, most=MOST, tar_=t)))
    assert d["mod"] == "arnyek" and "árnyék — kérelem nem ment" in d["valasz"] and "Echolot: a 24 órás" in d["valasz"]


# ══ 6. BEKÖTÉS: bizalom, rejtett kategória, Feldwebel és Leutnant, plafon ═══════════════════════════════════════════

def test_a_bizalmi_osztaly_olvas_es_a_kategoria_rejtett():
    import bizalom
    from feldwebel import eszkoz_ut
    assert bizalom.ESZKOZ_OSZTALY["pult"] == "olvas" and bizalom.osztaly("pult", {}) == "olvas"
    assert eszkoz_ut.REJTETT_KATEGORIAK["pult"]["eszkozok"] == ("pult",)
    assert "pult" not in eszkoz_ut.KATEGORIAK


def test_csak_claude_elsodlegessegnel_van_a_keszletben(monkeypatch):
    import futar_kliens
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert P.eszkoz_definiciok() == []
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    assert P.eszkoz_definiciok()[0]["function"]["name"] == "pult"


def test_a_feldwebel_es_a_leutnant_keszleteben_halasztva(monkeypatch):
    import futar_kliens
    from feldwebel import responder
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)

    async def ures():
        return []
    monkeypatch.setattr(responder, "_kulso_eszkozok", ures)
    k = {t["function"]["name"]: t for t in _run(responder._eszkozkeszlet())}
    assert k["pult"].get("defer_loading") is True


from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_tipikus_kor_nem_dragul_es_a_pult_halasztva(kor):  # noqa: F811
    futtat, _ = kor
    _, kw = futtat(TIPIKUS["forint"])
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "pult" not in _refek(kw)
    assert {t["name"] for t in kw["tools"] if t.get("defer_loading")} >= {"pult"}


@pytest.mark.parametrize("q", P.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_a_szandek_eloltoti_a_pultot_a_plafon_alatt(kor, q):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(q["kerdes"])
    assert "pult" in _refek(kw)
    assert "PULT" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)
    # a termék neve („Echolot forgalma”) a hír-eszközt nem tölti elő: a kérdés a termék számairól szól
    assert not ({"echolot", "lexonomics", "studio", "makronom"} & set(_refek(kw))), _refek(kw)


def test_a_leutnant_is_megkapja_elotoltve_halasztva(tmp_path, monkeypatch):
    import feldwebel as fw
    import futar_kliens
    import leutnant
    import llm_kapu
    from feldwebel import BridgeContext, responder
    from tests.test_karcsu import _db, _kulso_defs
    from tests.test_leutnant import HamisAnthropic
    get_db = _db(tmp_path)

    async def sf_kapu(payload, purpose="", **kw):
        raise AssertionError("a Leutnant köre nem mehet SiliconFlow-ra")

    async def push(_):
        return None

    async def kulso():
        return _kulso_defs()
    anth = HamisAnthropic([])
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(fw, "_ctx", BridgeContext(telegram_push=push, get_db=get_db, llm_chat=sf_kapu))
    monkeypatch.setattr(responder, "_kulso_eszkozok", kulso)
    monkeypatch.setattr(responder, "_rag_top", lambda q, n=3: [])
    monkeypatch.setattr(futar_kliens, "bekotve", lambda: True)
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})
    monkeypatch.setattr(llm_kapu, "_kuld", anth)
    _run(leutnant.respond("Leutnant, " + P.PROBA_KERDESEK[0]["kerdes"], "42"))
    kw = anth.hivasok[0]
    assert kw["model"].startswith("claude-sonnet")
    fd = [t for t in kw["tools"] if t["name"] == "pult"][0]
    assert fd.get("defer_loading") and "pult" in _refek(kw)


# ══ 7. HÁROM IDEIGLENES PRÓBAKÉRDÉS (a Kommandant valódi kérdései jönnek a helyükre) ═════════════════════════════

@pytest.mark.parametrize("q", P.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_ideiglenes_probakerdes(q, halo):
    assert q["ideiglenes"] is True and P.szandek(q["kerdes"]) == q["termekek"]
    v = _osszes_rendben()
    v["statadatokmcp"] = (503, b"")                       # egy termék kiesik: ismeretlen, nem 0
    halo(v)
    d = json.loads(_run(P.hiv({}, modell=CLAUDE, kor={"text": q["kerdes"]}, most=MOST)))
    assert d["termekek"] == q["termekek"]
    s = d["valasz"]
    for t in q["termekek"]:
        assert f"▸ {P.TERMEKEK[t]['nev']}" in s
    assert s.count("lekérdezve: 2026-11-30 11:00") == len(q["termekek"]) and "Forrás: https://" in s
    if "statdata" in q["termekek"]:
        assert "▸ StatData — ISMERETLEN" in s and "ismeretlen (nem 0)" in s
    assert "@" not in s and not P.szemelyes_minta(json.dumps(d, ensure_ascii=False))


# ══ 8. POSTGRES (eldobható konténeren: PULT_TESZT_DSN) ══════════════════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("PULT_TESZT_DSN"), reason="PULT_TESZT_DSN nincs (eldobható PG)")
def test_postgres_tar_pillanat_jelzes_megorzes():
    import pgtar
    dsn = os.environ["PULT_TESZT_DSN"]
    t = P.PgTar(dsn)
    with pgtar.kapcsolat(dsn) as k:
        pgtar.sema(k, "pult", P.SEMA)
        k.execute("TRUNCATE pult_pillanat, pult_jelzes RESTART IDENTITY")
    t.ment(P.Pillanat(MOST - timedelta(days=40), "echolot", "rendben", 200, "", {"hibak": {"24h": 1}}))
    for h in (3, 2, 1, 0):
        t.ment(_p(h, hibak=80, forgalom={"24h": 1000, "reszleges": False}))
    tort = t.tortenet("echolot", MOST - timedelta(days=60))
    assert len(tort) == 4 and tort[-1].metrikak["hibak"]["24h"] == 80          # a 40 napos kiesett (30 nap)
    [j] = P.itel("echolot", tort, most=MOST)
    assert not t.volt_jelzes(j.alairas, MOST - timedelta(days=7))
    t.naploz({"ido": MOST, "termek": "echolot", "jel": j.jel, "metrika": j.metrika, "alairas": j.alairas,
              "mod": "arnyek", "kimenet": "arnyek", "leiras": j.leiras, "kerelem": None})
    assert t.volt_jelzes(j.alairas, MOST - timedelta(days=7)) and t.jelzesek()[0]["kimenet"] == "arnyek"
