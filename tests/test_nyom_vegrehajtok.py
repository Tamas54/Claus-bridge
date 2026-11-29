"""NYOM AZ ESZKÖZVÉGREHAJTÓKBAN (01-es prompt, 2026-11-29) — a Nachtschicht, a feladat-ügynök és a Feldwebel köre.

Amit ezek a tesztek őriznek:
  1. A NACHTSCHICHT: a terv és minden tétel EGY kör (`nachtschicht:terv`, `nachtschicht:<jel_id>`), csak Claude; a
     tétel eszközei sorrendben, a HOPSZ ítéletével (a KeyError hiba, a tiltott küldés elutasítása a Kommandant szabálya,
     nem hiba); körplafonnál `jelek["korplafon"]`; a párhuzamos tételek külön körben (a `contextvars` nem keveredik).
  2. A FELADAT-ÜGYNÖK: egy futás egy kör (`ugynok:<id>`); az eszközök a `hopsz.Kor`-on át EGYSZER számolva (a
     Nachtschicht-végrehajtón át futó is); a körplafon a hurokból; a `csak_claude` a modell és a tudásbázis szerint.
  3. A FELDWEBEL nem nyit kört, csak jelez: az utolsó, eszköz nélküli körnél a hívó körén `korplafon`. A kódból futó
     ág (tweet, naptár-jóváhagyás, stratégiai helyesbítés) is jelent, és a szöveges (DSML) eszközhívás kivétele
     hibaeredmény lesz (HOPSZ, nyom), nem kiesés.
  4. A NYOMTÁR KIESÉSE (dobó tár) nem állít meg semmit: a tétel és a futás eredménye változatlanul megjön.

Hálózat nincs; a hamis forrás és kapu a meglévő Nachtschicht- és feladat-ügynök-tesztekből jön.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import pytest

import feladat_ugynok as F
import nachtschicht as N
import nyom
from server import memoria_ir
from tests.test_feladat_ugynok import Forras as UForras
from tests.test_feladat_ugynok import Kapu as UKapu
from tests.test_feladat_ugynok import _eszkozhivas, _futtat, _letrehoz, _sf_valasz, _szoveg, _zaro
from tests.test_feladat_ugynok import _valasz as _uvalasz
from tests.test_feladat_ugynok import db, feldwebel, sf_kulcs  # noqa: F401 — pytest-fixture-ök
from tests.test_nachtschicht import HIVATALOS, MOST, TERV
from tests.test_nachtschicht import Forras as NForras
from tests.test_nachtschicht import Kapu as NKapu
from tests.test_nachtschicht import _valasz as _nvalasz


def _run(c):
    return asyncio.run(c)


@pytest.fixture
def kulcs(monkeypatch):
    import llm_kapu
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt-TITOK")
    monkeypatch.setattr(llm_kapu, "_KOLTES", {"honap": "", "usd": 0.0, "hivasok": 0, "szintenkent": {}})


@pytest.fixture
def tar(monkeypatch):
    """A nyomtár memóriában (a Postgres-tár helyett): minden kör ide kerül."""
    t = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: t)
    return t


class DoboTar:
    """A kiesett nyomtár (rossz DSN, leállt Postgres): minden írás kivételt dob."""

    def rogzit(self, n):
        raise RuntimeError("a nyomtár nem elérhető (rossz DSN)")


class HibasForras(NForras):
    """A Lexonomics-hívás Python-kivétellel hal el (képesség-hiány a HOPSZ szerint)."""

    async def feldwebel_eszkoz(self, nev, args, modell):
        if nev == "lexonomics":
            raise KeyError("talalatok")
        return await super().feldwebel_eszkoz(nev, args, modell)


def _tetel_munka():
    """Egy tétel öt körben, körönként egy eszközzel (a sorrend így determinisztikus)."""
    return [_nvalasz(hivasok=[("gmail_search", {"query": "from:tarhely.gov.hu"})]),
            _nvalasz(hivasok=[("send_email", {"to": "x@y.hu", "subject": "s", "body": "b"})]),
            _nvalasz(hivasok=[("lexonomics", {"eszkoz": "kereses", "parameterek": {"q": "határozat"}})]),
            _nvalasz(hivasok=[("studio_dokumentum", {"cim": "Háttér", "markdown": "# Háttér\n\nszöveg"})]),
            _nvalasz(json.dumps({"allapot": "kesz", "osszegzes": "Elkészült a háttéranyag."}))]


def _ejszaka(get_db, *, proba=False):
    kapu = NKapu([_nvalasz(json.dumps(TERV), modell="claude-opus-5-5")] + _tetel_munka())
    return _run(N.ejszaka(forras=HibasForras(levelek=[HIVATALOS]), get_db=get_db, memoria_ir=memoria_ir, chat=kapu,
                          most=MOST, proba=proba))


# ══ 1. NACHTSCHICHT ══════════════════════════════════════════════════════════

def test_nachtschicht_terv_es_tetel_egy_egy_kor(get_db, kulcs, tar):
    r = _ejszaka(get_db)
    assert [e["allapot"] for e in r["eredmenyek"]] == ["kesz"]
    assert r["eredmenyek"][0]["elutasitva"] == ["send_email"]
    terv, tetel = tar.listaz()
    # a terv (az Opus-lépés) is kör, eszköz nélkül
    assert terv.cel == N.TERV_CEL and terv.beszelgetes == "nachtschicht:terv" and terv.csak_claude
    assert terv.osztaly.startswith("nachtschicht|") and terv.eszkozok == [] and terv.kimenet == 1.0
    # a tétel: a kapunak adott cél, osztály, beszélgetés, csak Claude
    assert tetel.cel == N.MUNKA_CEL and tetel.osztaly.split("|")[0] == "nachtschicht"
    assert tetel.beszelgetes == "nachtschicht:L:L1" and tetel.csak_claude is True
    assert "Háttér: a Lechner-határozat" in tetel.kerdes
    # az eszközök sorrendben; a KeyError hiba, a tiltott küldés elutasítása NEM (a Kommandant szabálya: zaj)
    assert tetel.eszkozok == ["gmail_search", "send_email", "lexonomics", "studio_dokumentum"]
    assert tetel.eszkoz_hibak == ["lexonomics"]
    assert tetel.jelek.get("eszkozhiba") == ["lexonomics"] and "korplafon" not in tetel.jelek
    assert 0 < tetel.kimenet < 1


def test_nachtschicht_korplafon_a_tetel_nyoman(kulcs, tar, monkeypatch):
    monkeypatch.setattr(N, "MUNKA_MAX_KOR", 3)
    f = NForras()
    t = {"jel_id": "L:L1", "tipus": "hatteranyag", "cim": "Háttér", "miert": "x", "mit": "y"}
    tools = _run(N.eszkoz_definiciok(f))
    kapu = NKapu([_nvalasz(hivasok=[("studio_dokumentum", {"cim": "Háttér", "markdown": "# Háttér\n\nx"})]),
                  _nvalasz(hivasok=[("gmail_search", {"query": "b"})]),
                  _nvalasz(json.dumps({"allapot": "kesz", "osszegzes": "Félig kész háttéranyag."}))])
    e = _run(N.dolgozik(t, N.Anyag(most=MOST), f, szamla=N.Szamla(keret=2.0), chat=kapu, tools=tools))
    assert "tools" not in kapu.hivasok[-1][1]                    # az utolsó kör eszköz nélkül (kényszerített szöveg)
    (n,) = tar.listaz()
    assert e["allapot"] == "kesz" and n.jelek.get("korplafon") is True and n.kimenet < 1
    assert n.eszkozok == ["studio_dokumentum", "gmail_search"]
    # termés nélkül a tétel nem sikerült: a kör válasza üres (a gép ítélete), az állapot jelként
    kapu2 = NKapu([_nvalasz(json.dumps({"allapot": "kesz", "osszegzes": "Megcsináltam."}))])
    e2 = _run(N.dolgozik(dict(t, jel_id="L:L2"), N.Anyag(most=MOST), f, szamla=N.Szamla(keret=2.0), chat=kapu2,
                         tools=tools))
    n2 = tar.utolso("nachtschicht:L:L2")
    assert e2["allapot"] == "nem_sikerult" and n2.kimenet == 0.0 and n2.jelek.get("allapot") == "nem_sikerult"


def test_nachtschicht_parhuzamos_tetelek_kulon_korben(kulcs, tar):
    f, sorrend = NForras(), []

    async def kapu(payload, *, purpose="", batch=None):
        await asyncio.sleep(0)                                   # a két tétel körei váltakozva futnak
        rendszer = payload["messages"][0]["content"]
        naptaras = "Naptár-tétel" in rendszer
        sorrend.append("N" if naptaras else "L")
        n = sum(1 for m in payload["messages"] if m.get("role") == "tool")
        if n == 0:
            return _nvalasz(hivasok=[("naptar", {}) if naptaras else ("gmail_level", {"message_id": "L1"})]), None, []
        if n == 1:
            return _nvalasz(hivasok=[("studio_dokumentum", {"cim": "D", "markdown": "# D\n\nx"})]), None, []
        return _nvalasz(json.dumps({"allapot": "kesz", "osszegzes": "kész"})), None, []
    tetelek = [{"jel_id": "N:E1", "tipus": "hatteranyag", "cim": "Naptár-tétel", "miert": "x", "mit": "y"},
               {"jel_id": "L:L1", "tipus": "levelterv", "cim": "Levél-tétel", "miert": "x", "mit": "y"}]
    eredmenyek = _run(N._tetelek_parhuzamosan(tetelek, N.Anyag(most=MOST), f, szamla=N.Szamla(keret=2.0), chat=kapu,
                                              tools=_run(N.eszkoz_definiciok(f)), vege=time.monotonic() + 600))
    assert [e["allapot"] for e in eredmenyek] == ["kesz", "kesz"]
    assert sorrend[:2] == ["N", "L"]                             # tényleg egyszerre futottak
    sorok = {n.beszelgetes: n for n in tar.listaz()}
    assert sorok["nachtschicht:N:E1"].eszkozok == ["naptar", "studio_dokumentum"]
    assert sorok["nachtschicht:L:L1"].eszkozok == ["gmail_level", "studio_dokumentum"]


def test_a_nachtschicht_vegrehajtoja_alapbol_nem_jelent(tar):
    """A feladat-ügynök a Nachtschicht végrehajtóját a saját `hopsz.Kor`-ján át jelenti: alapból (nyomba=False) a
    végrehajtó nem jelent, különben a hívás kétszer számolna."""
    f = NForras()
    with nyom.kor("ugynok/1/futas", "x", tar=tar):
        _run(N.vegrehajto(f, N.Termes())("gmail_search", {"query": "a"}))
        _run(N.vegrehajto(f, N.Termes(), nyomba=True)("send_email", {"to": "x"}))
    (n,) = tar.listaz()
    assert n.eszkozok == ["send_email"]


# ══ 2. FELADAT-ÜGYNÖK ════════════════════════════════════════════════════════

def test_feladat_ugynok_futas_egy_kor_az_eszkozok_egyszer(db, kulcs, tar):
    rid = _letrehoz(db)
    kapu = UKapu([_uvalasz(hivasok=[("makronom", {"eszkoz": "mnb_releases", "parameterek": {}})]),   # Nachtschicht-út
                  _uvalasz(hivasok=[("web_search", {"query": "MNB kamatdöntés"})]),                  # saját út
                  _uvalasz(hivasok=[("send_email", {"to": "x@y.hu", "subject": "s", "body": "b"})]),  # elutasítva
                  _zaro()])
    e, _, _ = _futtat(db, rid, kapu)
    assert e["allapot"] == "kesz"
    (n,) = tar.listaz()
    assert n.cel == F.cel(rid) and n.beszelgetes == f"ugynok:{rid}" and n.osztaly.startswith("ugynok|")
    assert n.eszkozok == ["makronom", "web_search", "send_email"]       # egyszer, a hopsz.Kor-on át (NEM kétszer)
    assert n.eszkoz_hibak == [] and "korplafon" not in n.jelek
    assert n.csak_claude is True                                          # Claude-modellű ügynök
    assert n.kimenet == 1.0 and "MNB" in n.kerdes


def test_feladat_ugynok_korplafon_a_hurokbol(db, kulcs, tar, monkeypatch):
    monkeypatch.setattr(F, "MAX_KOR", 2)
    rid = _letrehoz(db)
    kapu = UKapu([_uvalasz(hivasok=[("web_search", {"query": "MNB"})]), _zaro()])
    e, _, _ = _futtat(db, rid, kapu)
    assert e["allapot"] == "kesz"
    (n,) = tar.listaz()
    assert n.jelek.get("korplafon") is True and n.eszkozok == ["web_search"]


def test_feladat_ugynok_csak_claude_a_modell_es_a_tudasbazis_szerint(db, kulcs, sf_kulcs, tar):  # noqa: F811
    # SiliconFlow-modellű ügynök, tudásbázis nélkül: a nyom nem csak-Claude
    rid = _letrehoz(db, modell="kimi")
    sf = UKapu([_sf_valasz(json.dumps({"jelzes": True, "osszegzes": "Kész.", "eredmeny": "x"}))])
    _futtat(db, rid, UKapu([]), sf_kapu=sf, sf_extra=lambda mid: {})
    (n,) = tar.listaz()
    assert n.csak_claude is False
    # tudásbázist olvasó (Claude-modellű) futás: csak-Claude
    rid2 = _letrehoz(db, nev="Emlékező")
    f = UForras(tudasbazis="TITKOS-KB-777")
    _futtat(db, rid2, UKapu([_uvalasz(hivasok=[("tudasbazis", {"kerdes": "mit mondtam?"})]), _zaro()]), forras=f)
    n2 = [x for x in tar.listaz() if x.beszelgetes == f"ugynok:{rid2}"][0]
    assert n2.csak_claude is True and n2.eszkozok == ["tudasbazis"]


# ══ 3. FELDWEBEL ═════════════════════════════════════════════════════════════

def test_feldwebel_korplafon_a_hivo_koren(feldwebel, tar, monkeypatch):  # noqa: F811
    responder, hivasok, sor, _ = feldwebel
    monkeypatch.setattr(responder, "MAX_KOR", 3)
    sor += [_eszkozhivas("ugynok", {"muvelet": "lista"}), _eszkozhivas("ugynok", {"muvelet": "lista"}),
            _szoveg("Nincs ügynököd.")]
    with nyom.kor("feldwebel/telegram", "milyen ügynökeim vannak?", beszelgetes="telegram:42") as gy:
        gy.valasz = _run(responder.respond("milyen ügynökeim vannak?", "42"))
    assert len(hivasok) == 3 and "tools" not in hivasok[-1]          # az utolsó kör eszköz nélkül ment
    (n,) = tar.listaz()
    assert n.jelek.get("korplafon") is True
    assert n.eszkozok == ["ugynok", "ugynok"]                         # a hopsz.Kor-on át, egyszer
    # a plafon alatt maradó kör nem jelez
    sor += [_eszkozhivas("ugynok", {"muvelet": "lista"}), _szoveg("Nincs ügynököd.")]
    with nyom.kor("feldwebel/telegram", "és most?", beszelgetes="telegram:42") as gy:
        gy.valasz = _run(responder.respond("és most?", "42"))
    assert "korplafon" not in tar.utolso("telegram:42").jelek


def test_feldwebel_modell_nelkuli_aga_is_jelent(feldwebel, tar, monkeypatch):  # noqa: F811
    """A kódból futó ág (itt a stratégiai helyesbítés, „#31 igaz”) nem megy át a `hopsz.Kor`-on: közvetlenül jelent."""
    responder, hivasok, _, _ = feldwebel
    monkeypatch.delenv("STRATEGIAI_PG_DSN", raising=False)
    monkeypatch.delenv("ELSO_KOZLES_PG_DSN", raising=False)
    with nyom.kor("feldwebel/telegram", "#31 igaz", beszelgetes="telegram:42") as gy:
        gy.valasz = _run(responder.respond("#31 igaz", "42"))
    assert hivasok == []                                              # modell nélkül
    assert tar.utolso("telegram:42").eszkozok == ["strategiai_naplo"]


def test_feldwebel_szoveges_eszkozhivas_kivetele_eredmeny_es_nyom(feldwebel, tar, monkeypatch):  # noqa: F811
    """A szöveges (DSML) eszközhívás kivétele — mint a JSON-ágon — hibaeredmény: a kör megy tovább, a HOPSZ és a nyom
    látja (eddig a kivétel a kört is elvitte, és a nyomba sem jutott)."""
    responder, hivasok, sor, _ = feldwebel

    async def _dob(name, args, ctx, kor=None, *, modell="", vedett=False):
        raise KeyError("talalatok")
    monkeypatch.setattr(responder, "_execute_tool", _dob)
    sor += [_szoveg('<｜DSML｜invoke name="gmail_search"><｜DSML｜parameter name="query" string="true">from:x'
                    '</｜DSML｜parameter>'), _szoveg("Nem találtam levelet.")]
    with nyom.kor("feldwebel/telegram", "keress levelet", beszelgetes="telegram:42") as gy:
        gy.valasz = _run(responder.respond("keress levelet", "42"))
    assert "Nem találtam levelet." in gy.valasz and len(hivasok) == 2
    n = tar.utolso("telegram:42")
    assert n.eszkozok == ["gmail_search"] and n.eszkoz_hibak == ["gmail_search"]


# ══ 4. A NYOMTÁR KIESÉSE ═════════════════════════════════════════════════════

def test_nyomtar_kiesese_a_nachtschichtet_nem_allitja_meg(get_db, kulcs, tar, monkeypatch, caplog):
    jo = _ejszaka(get_db, proba=True)
    monkeypatch.setattr(nyom, "nyomtar", lambda: DoboTar())
    with caplog.at_level(logging.WARNING, logger="nyom"):
        rossz = _ejszaka(get_db, proba=True)
    assert rossz["eredmenyek"] == jo["eredmenyek"] and rossz["jelentes"] == jo["jelentes"]
    assert [e["allapot"] for e in rossz["eredmenyek"]] == ["kesz"]
    assert sum("rögzítése nem sikerült" in r.getMessage() for r in caplog.records) == 2     # terv + tétel


def test_nyomtar_kiesese_a_feladat_ugynokot_nem_allitja_meg(db, kulcs, monkeypatch, caplog):
    monkeypatch.setattr(nyom, "nyomtar", lambda: DoboTar())
    rid = _letrehoz(db)
    kapu = UKapu([_uvalasz(hivasok=[("web_search", {"query": "MNB"})]), _zaro(osszegzes="Nincs kamatdöntés.")])
    with caplog.at_level(logging.WARNING, logger="nyom"):
        e, szolt, _ = _futtat(db, rid, kapu)
    assert e["allapot"] == "kesz" and e["osszegzes"] == "Nincs kamatdöntés." and e["eszkozok"] == ["web_search"]
    assert len(szolt) == 1 and "Kamatfigyelő" in szolt[0]
    assert any("rögzítése nem sikerült" in r.getMessage() for r in caplog.records)


# ══ 5. A VITAPARTNER MELLÉKHÍVÁS (11-29, a vezénylő javítása) ════════════════════════════════════════════════════

class NyomKapu(UKapu):
    """A hamis kapu úgy jelent a nyomnak, mint a valódi (`llm_kapu._konyvel` → `nyom.hivas`): a válasz modellje szerinti
    szinttel és árral."""

    SZINT = {"claude-haiku-5-5": "olcso", "claude-sonnet-5-5": "kozep", "claude-opus-5-5": "okos"}

    async def __call__(self, payload, *, purpose="", **kw):
        d, e, notes = await super().__call__(payload, purpose=purpose, **kw)
        if d is not None:
            m = d.get("model", "")
            nyom.hivas(modell=m, szint=self.SZINT.get(m, ""), tabla_szint=self.SZINT.get(m, ""),
                       usd=d.get("koltes_usd", 0.0))
        return d, e, notes


def test_feladat_ugynok_opus_vitaja_nem_irja_at_a_futas_szintjet(db, kulcs, tar):
    rid = _letrehoz(db)                                     # Sonnet-ügynök (alap); az Opus alapból vitapartner
    kapu = NyomKapu([_uvalasz(hivasok=[("megvitat", {"partner": "opus", "kerdes": "Hol a hiteles forrás?"})]),
                     _uvalasz("A Magyar Közlönyben.", modell="claude-opus-5-5", usd=0.03), _zaro()])
    e, _, _ = _futtat(db, rid, kapu)
    assert e["allapot"] == "kesz" and e["vitak"][0]["partner"] == "opus"
    (n,) = tar.listaz()
    assert (n.szint, n.modell) == ("kozep", "claude-sonnet-5-5")      # a futás az ügynök modelljéé, nem az Opusé
    assert n.jelek.get("mellekhivas") == 1 and n.hivasok == 3
    assert round(n.usd, 4) == round(0.02 + 0.03 + 0.02, 4)            # az Opus-vita ára a futásé
