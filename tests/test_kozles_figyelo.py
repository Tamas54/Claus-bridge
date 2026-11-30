"""KÖZLÉS-FIGYELŐ (kozles_figyelo.py, 11-23) — hálózat nélkül: a Makronóm hamis, az óra hamis.

1. A napi terv: a következő 24 óra figyelt közlései, hivatalos időponttal, előrejelzés-pillanatképpel, alapvonallal;
   a hivatalos lista győz a StatData becslése fölött; a már megjelent közlést nem figyeli.
2. Az észlelés az új érték megjelenésekor történik, és nem előtte; az ablak végén lezár.
3. Idempotencia: egy közlés = egy jelzés (újraindulás után is).
4. Az `elso_kozles`-be írás (a B-felület ebből olvas).
5. A sablon szövege (Telegram, X EN/HU, 280 jel).
6. A késés-mérés és a heti összesítő.
7. Kapcsoló KI → semmi.
"""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta, timezone

import pytest

import elso_kozles as ek
import kozles_figyelo as kf
import twitter_poszt


def _run(c):
    return asyncio.run(c)


def _t(s: str) -> datetime:
    """'2026-12-08T08:30:00+01:00' → UTC."""
    return datetime.fromisoformat(s).astimezone(timezone.utc)


CFG = kf.konfig()


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    kf._alaphelyzet()
    monkeypatch.delenv("ELSO_KOZLES_PG_DSN", raising=False)
    monkeypatch.delenv("ELSO_KOZLES_NAPLO", raising=False)
    monkeypatch.delenv("KOZLES_FIGYELO", raising=False)
    monkeypatch.delenv("KOZLES_FIGYELO_TERV", raising=False)
    # 11-30: a tweet a SAJÁT Agora-közleményünkre linkel — a tesztekben az Agora-közzététel sikeres (álpéldány);
    # az Agora-út saját tesztjei (`test_agora_*`) a valódi `agora_kozlemeny`-t hívják, ál-közzétevővel.
    monkeypatch.setattr(kf, "agora_kozlemeny", _agora_ok)
    yield
    kf._alaphelyzet()


AGORA_LINK = {"en": "https://echolotnews.com/en/agora/a1/x", "hu": "https://echolotnews.com/hu/agora/a2/y"}
_VALODI_AGORA = kf.agora_kozlemeny


async def _agora_ok(get_db, s, e, **kw):
    return dict(AGORA_LINK), None


class Ora:
    def __init__(self, t: datetime):
        self.t = t

    def most(self) -> datetime:
        return self.t

    async def alvas(self, s: float) -> None:
        self.t += timedelta(seconds=s)


def macro(ertek, period, *, url=None, source="Eurostat", **tobb) -> dict:
    return {"value": ertek, "period": period, "period_returned": period, "status": "fresh", "confidence": "official",
            "source_used": source, "source_url": url, **tobb}


KSH = "https://www.ksh.hu/gyorstajekoztatok"
PALYAK = {("HU", "inflation"): [{"period": "2026-11", "value": 2.62, "low": 2.11, "high": 3.13}],
          ("HU", "unemployment"): [{"period": "2026-10", "value": 4.6, "low": 4.5, "high": 4.7}],
          ("DE", "inflation"): [{"period": "2026-11", "value": 2.8, "low": 2.6, "high": 3.1}],
          ("US", "inflation"): [{"period": "2026-11", "value": 3.53, "low": 3.27, "high": 3.78}],
          ("EA", "inflation"): [{"period": "2026-11", "value": 3.9, "low": 3.6, "high": 4.2}]}


class Makronom:
    """Hamis Makronóm: a `kozles` szótár (ország, mutató) → (régi, új, mikor jelenik meg UTC-ben)."""

    def __init__(self, ora: Ora, kozles: dict | None = None, naptar: list | None = None):
        self.ora, self.kozles, self.naptar = ora, kozles or {}, naptar or []
        self.hivasok: list[tuple] = []

    async def __call__(self, eszkoz: str, par: dict) -> dict:
        self.hivasok.append((eszkoz, dict(par)))
        if eszkoz == "get_economic_calendar":
            return {"events": self.naptar}
        if eszkoz == "forecast_path":
            return {"status": "ok", "generated_at": "2026-11-23T20:00:00Z",
                    "path": PALYAK.get((par["country"], par["indicator"]), [])}
        k = (par.get("country"), par.get("indicator")) if eszkoz == "get_macro_indicator" else (eszkoz, par.get("query")
                                                                                             or par.get("series_id"))
        if k not in self.kozles:
            raise kf.KozlesHiba(f"nincs minta: {k}")
        regi, uj, mikor = self.kozles[k]
        return uj if (mikor is not None and self.ora.t >= mikor) else regi

    def db(self, eszkoz: str) -> int:
        return sum(1 for e, _ in self.hivasok if e == eszkoz)


HU_CPI = {("HU", "cpi"): (macro(2.0, "2026-10", url=f"{KSH}/far/far2610.html", source="KSH flash far 2026-10",
                                period_is_fetch_date=True),
                          macro(2.4, "2026-11", url=f"{KSH}/far/far2611.html", source="KSH flash far 2026-11",
                                period_is_fetch_date=True),
                          _t("2026-12-08T08:30:31+01:00"))}


def _terv(most: str, makronom: Makronom, orak: int = 24) -> dict:
    return _run(kf.tervez(most=_t(most), hiv=makronom, cfg=CFG, orak=orak))


def _hu_cpi_esemeny(ora: Ora, makronom: Makronom) -> dict:
    t = _terv("2026-12-08T07:00:00+01:00", makronom)
    [e] = [e for e in t["esemenyek"] if e["sorozat"] == "HU_CPI"]
    return e


class Telegram:
    def __init__(self):
        self.uzenetek: list[str] = []

    async def __call__(self, szoveg: str) -> None:
        self.uzenetek.append(szoveg)


# ── 1. A NAPI TERV ────────────────────────────────────────────────────────────

def test_napi_terv_a_kovetkezo_24_ora_figyelt_kozlesei():
    ora = Ora(_t("2026-11-25T09:00:00+01:00"))
    m = Makronom(ora, {("HU", "unemployment"): (macro(4.6, "2026-09", source="Eurostat une_rt_m"), None, None)},
                 naptar=[{"date": "2026-11-25", "time": "08:30 CET", "indicator": "Hitelintézetek mérlege",
                          "source": "MNB", "region": "HU"},
                         {"date": "2026-11-26", "time": "10:00 ET", "indicator": "US Consumer Sentiment (UMich)",
                          "series_id": "UMCSENT", "source": "FRED"}])
    t = _terv("2026-11-25T09:00:00+01:00", m)
    assert [e["sorozat"] for e in t["esemenyek"]] == ["HU_MUNKANELKULISEG"]        # a nem figyelt naptár-tétel kimarad
    [e] = t["esemenyek"]
    assert e["allapot"] == "tervezett" and e["idoszak"] == "2026-10"
    assert e["tervezett"] == "2026-11-26T07:30:00+00:00"                          # 08:30 Budapest = 07:30 UTC
    assert e["idopont_forras"].startswith("hivatalos: KSH fem2609")
    assert e["elozo"]["ertek"] == 4.6 and e["elozo"]["idoszak"] == "2026-09"
    assert e["elorejelzes"] == {"pont": 4.6, "also": 4.5, "felso": 4.7, "idoszak": "2026-10",
                                "mertek": CFG["sorozatok"][1]["elorejelzes"]["mertek"],
                                "forras": "Makronóm forecast_path", "keszult": "2026-11-23T20:00:00Z"}
    # 7 nap: a Destatis-közlés is benne van — 11-24 óta olvasható (StatData: Destatis VPI); az előrejelzésünk HICP,
    # vagyis eltérő mérték: kiírjuk, de nem vetjük össze
    t7 = _terv("2026-11-25T09:00:00+01:00", m, orak=24 * 7)
    de = [e for e in t7["esemenyek"] if e["sorozat"] == "DE_CPI"]
    assert de and de[0]["allapot"] == "tervezett" and de[0]["mertek"] == "nemzeti CPI (Destatis VPI)"
    assert de[0]["elorejelzes"]["pont"] == 2.8 and de[0]["elorejelzes"]["mertek"] == "HICP"
    assert ("get_macro_indicator", {"country": "DE", "indicator": "cpi"}) in m.hivasok


def test_a_hivatalos_idopont_gyoz_a_statdata_becslese_folott():
    ora = Ora(_t("2026-12-13T09:00:00+01:00"))
    m = Makronom(ora, {}, naptar=[{"date": "2026-12-14", "time": "08:30 ET", "indicator": "US CPI",
                                   "series_id": "CPIAUCSL", "source": "FRED"}])
    t = _terv("2026-12-13T09:00:00+01:00", m, orak=48)
    assert not [e for e in t["esemenyek"] if e["sorozat"] == "US_CPI"]          # BLS: 12-10, nem 12-14
    assert any("US_CPI: a StatData-naptár 12-14 14:30" in x for x in t["figyelmeztetesek"])
    # ahol a hivatalos lista már nem fedi az ablakot, a StatData becslése jön — kimondva
    t2 = _terv("2027-05-01T09:00:00+02:00", Makronom(ora, {}, naptar=[
        {"date": "2027-05-12", "time": "08:30 ET", "indicator": "US CPI", "series_id": "CPIAUCSL", "source": "FRED"}]),
        orak=24 * 14)
    [us] = [e for e in t2["esemenyek"] if e["sorozat"] == "US_CPI"]
    assert us["idopont_forras"].startswith("StatData-naptár") and us["idoszak"] == "2027-04"
    assert us["tervezett"] == "2027-05-12T12:30:00+00:00"                         # 08:30 EDT


def test_a_mar_megjelent_kozlest_nem_figyeli():
    ora = Ora(_t("2026-12-08T09:00:00+01:00"))
    m = Makronom(ora, {("HU", "cpi"): (HU_CPI[("HU", "cpi")][1], None, None)})     # már a novemberi látszik
    t = _terv("2026-12-08T07:00:00+01:00", m)
    [e] = [e for e in t["esemenyek"] if e["sorozat"] == "HU_CPI"]
    assert e["allapot"] == "korabban_megjelent"


def _ksh(datum, nev, mi, per, becsles=None, url=""):
    """A StatData KSH-naptárának tétele (élő alak, 11-24)."""
    return {"date": datum, "time": "08:30 CET", "indicator": nev, "importance": "high", "region": "HU", "source": "KSH",
            "reference_period": per, "estimate": becsles, "macro_indicator": mi, "url": url,
            "calendar_url": "https://www.ksh.hu/katalogus/#/gyorstajekoztatok/naptar"}


def test_a_ksh_naptar_hivatalos_tetelei_a_tervben():
    """A KSH-naptár (StatData, 11-24) hivatalos: a konfig ebből bővül (az ipar második becslése 12-15), ugyanaz a közlés
    nem duplázódik, a nem figyelt KSH- és MNB-tétel kimarad, és a hivatal naptára a „bővíteni kell” jelzést is kiváltja."""
    ora = Ora(_t("2026-12-14T09:00:00+01:00"))
    naptar = [_ksh("2026-12-15", "Ipar, 2026. október (második becslés)", "industrial_production", "2026-10",
                   "második becslés", f"{KSH}/ipa/ipa2610.html"),
              _ksh("2026-12-18", "Népmozgalom, 2026. november", None, "2026-11"),
              _ksh("2026-12-08", "Fogyasztói árak, 2026. november", "cpi", "2026-11"),
              {"date": "2026-12-15", "time": "08:30 CET", "indicator": "Pénzforgalmi táblakészlet", "source": "MNB",
               "region": "HU", "reference_period": "2026-Q3"}]
    elso = macro(8.0, "2026-10", url=f"{KSH}/ipe/ipe2610.html", source="KSH flash ipe 2026-10 (első becslés)")
    m = Makronom(ora, {("HU", "industrial_production"): (elso, None, None)}, naptar=naptar)
    t = _terv("2026-12-14T09:00:00+01:00", m, orak=48)
    ipar = [e for e in t["esemenyek"] if e["sorozat"] == "HU_IPAR"]
    assert len(ipar) == 1
    [e] = ipar
    assert (e["idoszak"], e["kiadas"], e["ugyanaz_az_idoszak"]) == ("2026-10", "második becslés", True)
    assert e["tervezett"] == "2026-12-15T07:30:00+00:00" and e["idopont_forras"] == "hivatalos: KSH-naptár (StatData)"
    assert e["allapot"] == "tervezett" and e["elozo"]["ertek"] == 8.0                # nem „korábban megjelent”
    assert not [x for x in t["figyelmeztetesek"] if x.startswith("HU_")], t["figyelmeztetesek"]
    assert {x["sorozat"] for x in t["esemenyek"]} == {"HU_IPAR", "HU_MNB"}
    # az első becsléshez képest más az ujjlenyomat (ipe → ipa): a második becslés új közlés
    masodik = macro(8.2, "2026-10", url=f"{KSH}/ipa/ipa2610.html", source="KSH flash ipa 2026-10 (második becslés)")
    s = kf.sorozat_cfg(CFG, "HU_IPAR")
    assert kf.uj_kozles(e, kf.olvasat(s, masodik), e["elozo"]) and not kf.uj_kozles(e, kf.olvasat(s, elso), e["elozo"])


def test_a_naptar_es_a_konfig_ugyanaz_vagy_mas_idopont():
    ora = Ora(_t("2026-12-07T09:00:00+01:00"))
    cpi = {("HU", "cpi"): (HU_CPI[("HU", "cpi")][0], None, None)}
    # ugyanaz az időpont: egy esemény, a konfig forrása marad
    t = _terv("2026-12-07T09:00:00+01:00", Makronom(ora, cpi, naptar=[
        _ksh("2026-12-08", "Fogyasztói árak, 2026. november", "cpi", "2026-11")]))
    [e] = [x for x in t["esemenyek"] if x["sorozat"] == "HU_CPI"]
    assert e["idopont_forras"].startswith("hivatalos: KSH far2610") and e["tervezett"] == "2026-12-08T07:30:00+00:00"
    # más időpont: a naptár (az élő, újabb forrás) győz, kimondva — és a régi időpontra nincs esemény
    t = _terv("2026-12-07T09:00:00+01:00", Makronom(ora, cpi, naptar=[
        _ksh("2026-12-09", "Fogyasztói árak, 2026. november", "cpi", "2026-11")]), orak=72)
    hu = [x for x in t["esemenyek"] if x["sorozat"] == "HU_CPI"]
    assert [(x["tervezett"], x["idopont_forras"]) for x in hu] == [("2026-12-09T07:30:00+00:00",
                                                                    "hivatalos: KSH-naptár (StatData)")]
    assert any("HU_CPI 2026-11: a hivatalos naptár (StatData) 12-09 08:30-t mond, a konfig 12-08 08:30-t" in x
               for x in t["figyelmeztetesek"])


def test_a_bls_hivatalos_naptara_a_fred_becslese_helyett():
    """A konfig listáján túl (2027-05): a BLS hivatalos naptára adja az időpontot; a FRED becslése ugyanarra a
    hónapra nem kerül be."""
    ora = Ora(_t("2027-05-01T09:00:00+02:00"))
    naptar = [{"date": "2027-05-07", "time": "08:30 ET", "indicator": "US Employment Situation (BLS)",
               "importance": "high", "region": "US", "source": "BLS", "official": True,
               "url": "https://www.bls.gov/schedule/news_release/bls.ics"},
              {"date": "2027-05-04", "time": "08:30 ET", "indicator": "US Non-Farm Payrolls", "series_id": "PAYEMS",
               "importance": "high", "region": "US", "source": "FRED"},
              {"date": "2027-05-07", "time": "10:00 ET", "indicator": "US Real Earnings (BLS)", "source": "BLS",
               "official": True, "region": "US"}]
    t = _terv("2027-05-01T09:00:00+02:00", Makronom(ora, {}, naptar=naptar), orak=24 * 14)
    [nfp] = [e for e in t["esemenyek"] if e["sorozat"] == "US_NFP"]
    assert nfp["tervezett"] == "2027-05-07T12:30:00+00:00" and nfp["idoszak"] == "2027-04"
    assert nfp["idopont_forras"] == "hivatalos: BLS-naptár (StatData)"
    assert not [e for e in t["esemenyek"] if e["sorozat"] == "US_CPI"]           # a Real Earnings nem CPI
    # az amerikai sorok a BLS-ablakkal figyelnek (a FRED-tartalék miatt hosszú, a BLS-gyorsítótár miatt percenként)
    a = kf.ablak(CFG, kf.sorozat_cfg(CFG, "US_CPI"))
    assert (a["elotte_perc"], a["utana_perc"], a["lekerdezes_s"]) == (1, 180, 60)
    assert kf.sorozat_cfg(CFG, "US_NFP")["olvaso"]["parameterek"] == {"country": "US", "indicator": "nfp"}


def test_ea_gdp_hivatalos_idopontjai_az_eurostat_naptarabol():
    ora = Ora(_t("2027-01-28T12:00:00+01:00"))
    t = _terv("2027-01-28T12:00:00+01:00", Makronom(ora, {}), orak=24 * 20)
    gdp = [e for e in t["esemenyek"] if e["sorozat"] == "EA_GDP"]
    assert [(e["tervezett"], e["idoszak"], e["kiadas"], e["ugyanaz_az_idoszak"]) for e in gdp] == [
        ("2027-01-29T10:00:00+00:00", "2026-Q4", "előzetes gyorsbecslés", False),
        ("2027-02-15T10:00:00+00:00", "2026-Q4", "gyorsbecslés", True)]
    assert all(e["idopont_forras"].startswith("hivatalos: Eurostat release calendar") for e in gdp)
    assert not [x for x in t["figyelmeztetesek"] if x.startswith(("EA_GDP", "EA_HICP"))], t["figyelmeztetesek"]
    s = kf.sorozat_cfg(CFG, "EA_GDP")
    x = kf.x_szovegek(s, {**gdp[0], "ertek": 0.3, "elozo": {"ertek": 0.4, "idoszak": "2026-Q3"}})
    assert x["en"].startswith("🇪🇺 Euro area flash GDP (q/q), Q4 2026 (preliminary flash): 0.3%")


# ── 2. AZ ÉSZLELÉS ────────────────────────────────────────────────────────────

def test_eszleles_az_uj_ertek_megjelenesekor_es_nem_elotte(get_db):
    ora = Ora(_t("2026-12-08T07:00:00+01:00"))
    m = Makronom(ora, dict(HU_CPI))
    e = _hu_cpi_esemeny(ora, m)
    tar, tg, naplo = kf.MemoriaTar(), Telegram(), ek.MemoriaNaplo()
    tar.beszur(e)
    ora.t = _t("2026-12-08T08:27:00+01:00")
    hivas_elotte = m.db("get_macro_indicator")
    v = _run(kf.figyel(e, cfg=CFG, hiv=m, tar=tar, telegram=tg, get_db=get_db, naplo=naplo, most_fn=ora.most,
                       alvas=ora.alvas))
    assert v == "eszlelve"
    sor = tar.esemeny(e["kulcs"])
    # T−1 perctől 25 mp-enként: 08:29:00, :25, :50, 08:30:15 (még régi), 08:30:40 (az új, 08:30:31-kor jelent meg)
    assert m.db("get_macro_indicator") - hivas_elotte == 5
    assert sor["eszleles"] == _t("2026-12-08T08:30:40+01:00").isoformat()
    assert sor["ertek"] == 2.4 and sor["allapot"] == "eszlelve"
    assert sor["hivatalos_ido"] == _t("2026-12-08T08:30:00+01:00").isoformat() and sor["hivatalos_ido_forras"] == "naptár"
    assert sor["keses_mp"] == 40.0
    assert len(tg.uzenetek) == 1


def test_az_ablak_vegen_lezar_jelzes_nelkul(get_db):
    ora = Ora(_t("2026-12-08T07:00:00+01:00"))
    m = Makronom(ora, {("HU", "cpi"): (HU_CPI[("HU", "cpi")][0], None, None)})    # meg sem jelenik
    e = _hu_cpi_esemeny(ora, m)
    tar, tg = kf.MemoriaTar(), Telegram()
    tar.beszur(e)
    ora.t = _t("2026-12-08T08:29:00+01:00")
    assert _run(kf.figyel(e, cfg=CFG, hiv=m, tar=tar, telegram=tg, get_db=get_db, naplo=ek.MemoriaNaplo(),
                          most_fn=ora.most, alvas=ora.alvas)) == "nem_jelent_meg"
    assert ora.t >= _t("2026-12-08T08:50:00+01:00") and ora.t < _t("2026-12-08T08:51:00+01:00")
    assert tar.esemeny(e["kulcs"])["allapot"] == "nem_jelent_meg" and tg.uzenetek == []


def test_potlas_kesve_lattuk_kimondva(get_db):
    ora = Ora(_t("2026-12-08T07:00:00+01:00"))
    m = Makronom(ora, dict(HU_CPI))
    e = _hu_cpi_esemeny(ora, m)
    tar, tg = kf.MemoriaTar(), Telegram()
    tar.beszur(e)                                                    # az ablak kimaradt (pl. újraindulás)
    ora.t = _t("2026-12-08T12:00:00+01:00")
    assert _run(kf.potlas(most=ora.t, cfg=CFG, hiv=m, tar=tar, telegram=tg, get_db=get_db,
                          naplo=ek.MemoriaNaplo())) == [e["kulcs"]]
    sor = tar.esemeny(e["kulcs"])
    assert sor["kesve"] is True and sor["keses_mp"] == 3.5 * 3600
    assert "Késve" in tg.uzenetek[0] and "+3 ó 30 p" in tg.uzenetek[0]


def test_kamatdontes_valtozas_es_valtozatlan(get_db):
    ora = Ora(_t("2026-12-15T10:00:00+01:00"))
    regi = macro(5.5, "2026-12-15", url="https://www.mnb.hu/Jegybanki_alapkamat_alakulasa", source="scrape mnb",
                 decision_date="2026-11-17", period_is_fetch_date=True)
    uj = {**regi, "value": 5.25, "decision_date": "2026-12-15"}
    m = Makronom(ora, {("HU", "policy_rate"): (regi, uj, _t("2026-12-15T14:00:20+01:00"))})
    [e] = _terv("2026-12-15T10:00:00+01:00", m)["esemenyek"]
    assert e["sorozat"] == "HU_MNB" and e["idoszak"] == "2026-12-15" and e["tipus"] == "kamat"
    tar, tg = kf.MemoriaTar(), Telegram()
    tar.beszur(e)
    ora.t = _t("2026-12-15T13:59:00+01:00")
    assert _run(kf.figyel(e, cfg=CFG, hiv=m, tar=tar, telegram=tg, get_db=get_db, naplo=ek.MemoriaNaplo(),
                          most_fn=ora.most, alvas=ora.alvas)) == "eszlelve"
    assert tg.uzenetek[0].startswith("🇭🇺 MNB kamatdöntés: 5,25% (−25 bp; előző 5,50%) · 14:00-kor jelent meg (naptár), "
                                     "14:00:40-kor láttuk (+40 mp).")
    # változatlan kamat: a forrás nem mutat változást → kimondott, igazolatlan állapot, X-tervezet nélkül
    ora2 = Ora(_t("2026-12-15T10:00:00+01:00"))
    m2 = Makronom(ora2, {("HU", "policy_rate"): (regi, None, None)})
    [e2] = _terv("2026-12-15T10:00:00+01:00", m2)["esemenyek"]
    tar2, tg2 = kf.MemoriaTar(), Telegram()
    tar2.beszur(e2)
    ora2.t = _t("2026-12-15T13:59:00+01:00")
    assert _run(kf.figyel(e2, cfg=CFG, hiv=m2, tar=tar2, telegram=tg2, get_db=get_db, naplo=ek.MemoriaNaplo(),
                          most_fn=ora2.most, alvas=ora2.alvas)) == "valtozatlan_nem_igazolt"
    assert len(tg2.uzenetek) == 1 and "nem mutatott változást (5,50%)" in tg2.uzenetek[0]
    assert len(twitter_poszt.fuggok(get_db)) == 2                     # csak a változás két tervezete (EN, HU)


# ── 3. IDEMPOTENCIA ───────────────────────────────────────────────────────────

def test_egy_kozles_egy_jelzes_ujrainditas_utan_is(get_db):
    ora = Ora(_t("2026-12-08T07:00:00+01:00"))
    m = Makronom(ora, dict(HU_CPI))
    e = _hu_cpi_esemeny(ora, m)
    tar, tg = kf.MemoriaTar(), Telegram()
    tar.beszur(e)
    olv = kf.olvasat(kf.sorozat_cfg(CFG, "HU_CPI"), HU_CPI[("HU", "cpi")][1])
    t1 = _t("2026-12-08T08:30:40+01:00")
    assert _run(kf.eszlelt(dict(e), olv, t1, cfg=CFG, tar=tar, telegram=tg, get_db=get_db, naplo=ek.MemoriaNaplo()))
    assert not _run(kf.eszlelt(dict(e), olv, t1 + timedelta(seconds=25), cfg=CFG, tar=tar, telegram=tg, get_db=get_db,
                               naplo=ek.MemoriaNaplo()))
    assert len(tg.uzenetek) == 1
    assert tar.esemeny(e["kulcs"])["eszleles"] == t1.isoformat()                # az első észlelés marad
    assert len(twitter_poszt.fuggok(get_db)) == 2                               # EN + HU, egyszer
    # újraindulás Postgres nélkül: üres memória-tár, de az action_drafts-ban már ott a tervezet → nincs új jelzés
    tar2 = kf.MemoriaTar()
    tar2.beszur(e)
    assert not _run(kf.eszlelt(dict(e), olv, t1 + timedelta(minutes=5), cfg=CFG, tar=tar2, telegram=tg,
                               get_db=get_db, naplo=ek.MemoriaNaplo()))
    assert len(tg.uzenetek) == 1 and len(twitter_poszt.fuggok(get_db)) == 2


# ── 4. AZ ELSO_KOZLES-BE ÍRÁS ÉS A B-FELÜLET ──────────────────────────────────

def test_elso_kozles_naplo_es_a_b_felulet(get_db):
    ora = Ora(_t("2026-12-08T07:00:00+01:00"))
    m = Makronom(ora, dict(HU_CPI))
    e = _hu_cpi_esemeny(ora, m)
    tar, naplo = kf.MemoriaTar(), ek.MemoriaNaplo()
    tar.beszur(e)
    olv = kf.olvasat(kf.sorozat_cfg(CFG, "HU_CPI"), HU_CPI[("HU", "cpi")][1])
    t1 = _t("2026-12-08T08:30:40+01:00")
    _run(kf.eszlelt(e, olv, t1, cfg=CFG, tar=tar, telegram=None, get_db=get_db, naplo=naplo))
    [sor] = naplo.sorok("kozles:HU:cpi", "2026-11")
    assert sor["ertek"] == 2.4 and sor["elso_lattuk"] == t1 and sor["forras_url"].endswith("far2611.html")
    assert kf.tenyleges_ertek("HU", "cpi", "2026-11", naplo=naplo) == {
        "sorozat": "kozles:HU:cpi", "idoszak": "2026-11", "ertek": 2.4, "elso_lattuk": t1.isoformat(),
        "forras_url": f"{KSH}/far/far2611.html"}
    [lz] = kf.lezart_kozlesek(sorozat="HU_CPI", tar=tar)
    assert lz["ertek"] == 2.4 and lz["idoszak"] == "2026-11" and lz["keses_mp"] == 40.0
    assert lz["elorejelzes"]["pont"] == 2.62 and lz["elorejelzes"]["mertek"] == "HICP"
    assert lz["mertek"] == "nemzeti CPI (KSH)" and lz["elozo"]["ertek"] == 2.0
    k = _run(kf.kozelgo_kozlesek(orak=24 * 7, most=_t("2026-11-25T09:00:00+01:00"), hiv=Makronom(ora), cfg=CFG))
    assert [(x["sorozat"], x["olvashato"]) for x in k] == [("HU_MUNKANELKULISEG", True), ("DE_CPI", True),
                                                            ("HU_GDP", True), ("EA_HICP", True)]
    assert k[0]["elorejelzes"]["also"] == 4.5 and k[0]["tervezett"] == "2026-11-26T07:30:00+00:00"


# ── 5. A SABLON ───────────────────────────────────────────────────────────────

def _kesz_esemeny(cfg: dict, **tobb) -> dict:
    e = {"kulcs": "HU_CPI|2026-10|2026-11-11", "sorozat": "HU_CPI", "orszag": "HU", "mutato": "cpi", "tipus": "szint",
         "idoszak": "2026-10", "tervezett": _t("2026-11-11T10:00:00+01:00").isoformat(),
         "mertek": kf.sorozat_cfg(cfg, "HU_CPI")["olvaso"]["mertek"], "ertek": 4.1,
         "elozo": {"ertek": 4.3, "idoszak": "2026-09"},
         "elorejelzes": {"pont": 4.2, "also": 3.9, "felso": 4.5, "mertek": "nemzeti CPI (KSH)"},
         "hivatalos_ido": _t("2026-11-11T10:00:08+01:00").isoformat(), "hivatalos_ido_forras": "forrás",
         "eszleles": _t("2026-11-11T10:00:31+01:00").isoformat(), "keses_mp": 23.0,
         "forras_url": f"{KSH}/far/far2610.html"}
    e.update(tobb)
    return e


def test_a_telegram_sablon_szovege():
    s = kf.sorozat_cfg(CFG, "HU_CPI")
    e = _kesz_esemeny(CFG, konszenzus=4.3)
    assert kf.telegram_szoveg(s, e, tervezetek=[{"nyelv": "en", "draft_id": 7}, {"nyelv": "hu", "draft_id": 8}]) == (
        "🇭🇺 KSH infláció (okt.): 4,1% — várakozás 4,3%, a mi előrejelzésünk 4,2% (sáv 3,9–4,5) · előző 4,3% (szept.) · "
        "meglepetés: −0,2 százalékpont a várakozáshoz képest, a sávunkon belül · 10:00:08-kor jelent meg, "
        "10:00:31-kor láttuk (+23 mp).\n"
        f"{KSH}/far/far2610.html\n"
        "X-tervezet: #7 (en), #8 (hu) — a saját Agora-közleményünkre linkel; jóváhagyás a kabinban.")
    # eltérő mérték (KSH nemzeti CPI ↔ HICP-pálya): kiírja a mértéket, és nem vet össze
    e2 = _kesz_esemeny(CFG, elorejelzes={"pont": 2.62, "also": 2.11, "felso": 3.13, "mertek": "HICP"})
    t2 = kf.telegram_szoveg(s, e2)
    assert "a mi előrejelzésünk (HICP) 2,6% (sáv 2,1–3,1)" in t2 and "meglepetés" not in t2


def test_az_x_tervezet_szovege_es_hossza():
    s = kf.sorozat_cfg(CFG, "HU_CPI")
    x = kf.x_szovegek(s, _kesz_esemeny(CFG))
    assert x["en"] == ("🇭🇺 Hungary CPI, Oct 2026: 4.1% (Sep 2026: 4.3%). Our forecast: 4.2%, 80% band 3.9–4.5. "
                       "Source: KSH")
    assert x["hu"] == ("🇭🇺 KSH infláció, 2026. október: 4,1% (2026. szeptember: 4,3%). A mi előrejelzésünk: 4,2%, "
                       "80%-os sáv 3,9–4,5. Forrás: KSH")
    # minden figyelt sorozat tervezete a linkkel együtt belefér a 280 jelbe
    for sc in CFG["sorozatok"]:
        e = _kesz_esemeny(CFG, sorozat=sc["kulcs"], tipus=sc.get("tipus", "szint"), mertek="x", ertek=-123.45,
                          konszenzus=-123.4, kiadas="második becslés",
                          elorejelzes={"pont": -123.4, "also": -125.5, "felso": -120.25, "mertek": "nagyon hosszú mérték"},
                          elozo={"ertek": -124.0, "idoszak": "2026-09"})
        for szoveg in kf.x_szovegek(sc, e).values():
            osszes = twitter_poszt.osszerak(szoveg, "https://ec.europa.eu/eurostat/product?code=2-04112026-ap")
            assert twitter_poszt.ellenoriz(osszes) is None, (sc["kulcs"], twitter_poszt.hossz(osszes))


# ── 6. KÉSÉS-MÉRÉS, HETI ÖSSZESÍTŐ, OLVASÓK ───────────────────────────────────

def test_keses_meres_forras_idovel_es_heti_osszesito(get_db):
    ora = Ora(_t("2026-12-01T09:00:00+01:00"))
    regi = {"items": [{"title": "Euro area annual inflation up to 4.0%", "link": "https://ec.europa.eu/x/2-04112026-ap",
                       "pub_date": "2026-11-04T10:00:00Z", "description": "Euro area annual inflation is expected to be "
                       "4.0% in October 2026, up from 3.8% in September according to a flash estimate from Eurostat."}]}
    uj = {"items": [{"title": "Euro area annual inflation down to 3.7%", "link": "https://ec.europa.eu/x/2-01122026-ap",
                     "pub_date": "2026-12-01T10:00:02Z", "description": "Euro area annual inflation is expected to be "
                     "3.7% in November 2026, down from 4.0% in October according to a flash estimate from Eurostat."}]
          + regi["items"]}
    m = Makronom(ora, {("get_flash_releases", "inflation"): (regi, uj, _t("2026-12-01T11:00:02+01:00"))})
    [e] = [x for x in _terv("2026-12-01T09:00:00+01:00", m)["esemenyek"] if x["sorozat"] == "EA_HICP"]
    tar, tg = kf.MemoriaTar(), Telegram()
    tar.beszur(e)
    ora.t = _t("2026-12-01T10:59:00+01:00")
    _run(kf.figyel(e, cfg=CFG, hiv=m, tar=tar, telegram=tg, get_db=get_db, naplo=ek.MemoriaNaplo(), most_fn=ora.most,
                   alvas=ora.alvas))
    sor = tar.esemeny(e["kulcs"])
    # a hivatalos idő a forrásé (Eurostat pub_date 10:00:02Z), nem a naptári 11:00:00
    assert sor["hivatalos_ido"] == "2026-12-01T10:00:02+00:00" and sor["hivatalos_ido_forras"] == "forrás"
    assert sor["eszleles"] == _t("2026-12-01T11:00:15+01:00").isoformat() and sor["keses_mp"] == 13.0
    assert "11:00:02-kor jelent meg, 11:00:15-kor láttuk (+13 mp)" in tg.uzenetek[0]
    assert "meglepetés: −0,2 százalékpont a mi előrejelzésünkhöz képest, a sávunkon belül" in tg.uzenetek[0]
    h = kf.heti_osszesito(tar, most=_t("2026-12-03T12:00:00+01:00"))
    assert h["eszlelt"] == 1 and h["keses_median_mp"] == 13.0 and h["keses_max_mp"] == 13.0
    assert h["kozlesek"][0]["sorozat"] == "EA_HICP" and h["tartos_tar"] is False


def test_olvasok():
    hu = kf.sorozat_cfg(CFG, "HU_CPI")
    assert kf.olvasat(hu, macro(2.0, "2026-11-23", url=f"{KSH}/far/far2610.html", period_is_fetch_date=True)
                      )["idoszak"] == "2026-10"                                  # a KSH-cím hónapja, nem a lekérés napja
    assert kf.olvasat(hu, macro(3.0, "2026-11-23", url="https://www.bls.gov/", period_is_fetch_date=True)) is None
    assert kf.olvasat(hu, {**macro(3.0, "2026-10"), "confidence": "web_unverified"}) is None
    gdp = kf.sorozat_cfg(CFG, "HU_GDP")
    assert kf.olvasat(gdp, macro(1.5, "x", url=f"{KSH}/gdp/gdp2609.html"))["idoszak"] == "2026-Q3"
    # 11-24: a US CPI / NFP a BLS-ből közvetlenül, a DE CPI a Destatisból (StatData get_macro_indicator, élő alak)
    us = kf.sorozat_cfg(CFG, "US_CPI")
    o = kf.olvasat(us, macro(3.7, "2026-09", url="https://data.bls.gov/timeseries/CUUR0000SA0",
                             source="BLS CUUR0000SA0 (12-month change)"))
    assert (o["idoszak"], o["ertek"], o["forras"]) == ("2026-09", 3.7, "BLS CUUR0000SA0 (12-month change)")
    nfp = kf.sorozat_cfg(CFG, "US_NFP")
    o = kf.olvasat(nfp, macro(165.0, "2026-10", url="https://data.bls.gov/timeseries/CES0000000001",
                              source="BLS CES0000000001 (monthly change)", unit_kind="level"))
    assert (o["idoszak"], o["ertek"]) == ("2026-10", 165.0)
    de = kf.sorozat_cfg(CFG, "DE_CPI")
    o = kf.olvasat(de, macro(2.8, "2026-10", source="Destatis VPI (endgültig)",
                             url="https://www.destatis.de/DE/Presse/Pressemitteilungen/2026/11/PD26_392_611.html"))
    assert (o["idoszak"], o["ertek"]) == ("2026-10", 2.8)
    # a FRED-olvasó megmaradt (más sorozatnak): a legújabb nem üres megfigyelés
    fred = {"kulcs": "X", "gyakorisag": "M", "olvaso": {"kinyero": "fred"}}
    o = kf.olvasat(fred, {"series": {"id": "CPIAUCNS", "last_updated": "2026-11-10 08:12:46-06"},
                          "data": [{"date": "2026-10-01", "value": None}, {"date": "2026-09-01", "value": 3.74}]})
    assert o["idoszak"] == "2026-09" and o["ertek"] == 3.74                     # az üres (null) megfigyelés kimarad
    ea = kf.sorozat_cfg(CFG, "EA_GDP")
    o = kf.olvasat(ea, {"items": [{"link": "u", "pub_date": "2026-10-30T10:00:00Z", "description":
                                   "In the third quarter of 2026, seasonally adjusted GDP increased by 0.4% in the euro "
                                   "area and by 0.5% in the EU, compared with the previous quarter, according to a "
                                   "preliminary flash estimate published by Eurostat"}]})
    assert (o["ertek"], o["idoszak"], o["hivatalos_ido"]) == (0.4, "2026-Q3", "2026-10-30T10:00:00+00:00")


# ── 7. KAPCSOLÓ ÉS ÜTEMEZŐ ────────────────────────────────────────────────────

def test_kapcsolo_ki_semmi_nem_fut(monkeypatch, get_db):
    monkeypatch.setenv("KOZLES_FIGYELO", "0")
    m, tg = Makronom(Ora(_t("2026-11-26T08:29:00+01:00"))), Telegram()
    kf.beallit(get_db=get_db, telegram=tg, hiv=m, tar=kf.MemoriaTar(), cfg=CFG)

    async def lep():
        n = kf.cron_lepes(_t("2026-11-26T08:29:00+01:00").astimezone(kf._zona(kf.BP)))
        await asyncio.sleep(0)
        return n
    assert _run(lep()) == 0 and m.hivasok == [] and tg.uzenetek == [] and not kf._FUTO


def test_utemezo_terv_induleskor_es_ablak_inditas(monkeypatch, get_db):
    ora = Ora(_t("2026-11-26T06:00:00+01:00"))
    m = Makronom(ora, {("HU", "unemployment"): (macro(4.6, "2026-09", source="Eurostat une_rt_m"), None, None)})
    tg, tar = Telegram(), kf.MemoriaTar()
    kf.beallit(get_db=get_db, telegram=tg, hiv=m, tar=tar, cfg=CFG)
    indult = []

    async def hamis_figyel(e, **kw):
        indult.append(e["kulcs"])
        kw["tar"].frissit(e["kulcs"], {"allapot": "eszlelve"})
        return "eszlelve"
    monkeypatch.setattr(kf, "figyel", hamis_figyel)

    async def kivar():
        while kf._FUTO:
            await asyncio.gather(*list(kf._FUTO))

    async def menet():
        bpz = kf._zona(kf.BP)
        monkeypatch.setattr(kf, "_most", lambda: _t("2026-11-26T06:00:00+01:00"))
        assert kf.cron_lepes(_t("2026-11-26T06:00:00+01:00").astimezone(bpz)) == 1       # induláskor: terv
        await kivar()                    # a tervkör azonnal elindítja a figyelőt (az ablakig alszik)
        assert indult == ["HU_MUNKANELKULISEG|2026-10|2026-11-26"]
        assert kf.cron_lepes(_t("2026-11-26T06:01:00+01:00").astimezone(bpz)) == 0       # se terv, se új figyelő
        assert kf.cron_lepes(_t("2026-11-26T07:00:00+01:00").astimezone(bpz)) == 1       # a 07:00-s tervkör
        await kivar()
    _run(menet())
    assert indult == ["HU_MUNKANELKULISEG|2026-10|2026-11-26"]                         # egyszer
    assert len(tg.uzenetek) == 1 and tg.uzenetek[0].startswith("📅 Közlés-figyelő — a következő 24 óra:\n"
                                                               "• 11-26 08:30 🇭🇺 KSH munkanélküliség (okt.)")


def test_ujrainditas_utan_a_terv_nem_megy_ki_ujra(monkeypatch, get_db):
    """A Kommandant, 11-29: „valamiért dadog” — a „következő 24 óra” üzenet minden deploy után újra kiment (aznap
    hatszor ugyanaz a Destatis-tétel), mert a bejelentettek halmaza csak a folyamatban élt. A tartós tár sora a jel:
    újraindulás (= üres folyamat-állapot, ugyanaz a tár) után a már felvett esemény nem megy ki újra; új esemény igen."""
    ora = Ora(_t("2026-11-26T06:00:00+01:00"))
    m = Makronom(ora, {("HU", "unemployment"): (macro(4.6, "2026-09", source="Eurostat une_rt_m"), None, None)})
    tar = kf.MemoriaTar()                              # a tartós tár szerepében: túléli az „újraindulást”
    monkeypatch.setattr(kf, "figyel", lambda e, **kw: asyncio.sleep(0))
    monkeypatch.setattr(kf, "_most", lambda: _t("2026-11-26T06:00:00+01:00"))

    def folyamat():
        kf._alaphelyzet()                              # új folyamat: üres memória-állapot
        tg = Telegram()
        kf.beallit(get_db=get_db, telegram=tg, hiv=m, tar=tar, cfg=CFG)
        _run(kf.terv_kor())
        return tg

    elso = folyamat()
    assert len(elso.uzenetek) == 1 and "KSH munkanélküliség" in elso.uzenetek[0]
    for _ in range(3):                                  # három deploy egymás után
        assert folyamat().uzenetek == []



# ── 7. SAJÁT FORRÁS: AGORA-KÖZLEMÉNY (11-30) ───────────────────────────────────

def test_agora_kozlemeny_szovege_destatis():
    """A Kommandant (11-30): „a Destatis eredményről, de a saját forrásunkon” — a közlemény a mi oldalunkon: szám,
    előző, előrejelzésünk sávval, a mérték-eltérés kimondva, a forrás linkkel."""
    s = kf.sorozat_cfg(CFG, "DE_CPI")
    e = _kesz_esemeny(CFG, sorozat="DE_CPI", idoszak="2026-11", ertek=2.6, mertek="nemzeti CPI (Destatis VPI)",
                      elozo={"ertek": 2.8, "idoszak": "2026-10"},
                      elorejelzes={"pont": 2.8, "also": 2.6, "felso": 3.1, "mertek": "HICP"},
                      hivatalos_ido=_t("2026-11-30T14:00:00+01:00").isoformat(),
                      eszleles=_t("2026-11-30T14:00:08+01:00").isoformat(), keses_mp=8.0,
                      forras_url="https://www.destatis.de/DE/Presse/Pressemitteilungen/2026/11/PD26_417_611.html")
    t = kf.agora_szovegek(s, e)
    assert t["hu"]["cim"] == "Destatis infláció (előzetes), 2026. november: 2,6%"      # zászló nélkül: az OG-kártya
    assert t["hu"]["torzs"].startswith("A Destatis 14:00-kor (CET) közölte, mi 14:00:08-kor láttuk (+8 mp). "
                                       "Előző (2026. október): 2,8%.")      # nem ismétli a címet (OG-kivonat)
    assert "A mi előrejelzésünk (HICP): 2,8%, 80%-os sáv 2,6–3,1." in t["hu"]["torzs"]
    assert "a kettő nem ugyanaz, ezért eltérést nem számolunk" in t["hu"]["torzs"]
    assert t["hu"]["torzs"].endswith("Forrás: Destatis — https://www.destatis.de/DE/Presse/Pressemitteilungen/2026/11/"
                                     "PD26_417_611.html")
    assert t["en"]["cim"] == "Germany flash CPI, Nov 2026: 2.6%"
    assert "Our forecast (HICP): 2.8%, 80% band 2.6–3.1." in t["en"]["torzs"]
    assert t["en"]["torzs"].startswith("Destatis released it at 14:00 CET; we saw it at 14:00:08 (+8 s). "
                                       "Previous (Oct 2026): 2.8%.")
    assert "The published figure is national CPI (Destatis VPI), our forecast is for HICP" in t["en"]["torzs"]
    assert "nemzeti" not in t["en"]["torzs"]                              # 11-30: magyar mértéknév az angolban
    assert "LLM nélkül" in t["hu"]["jegyzet"] and "no LLM" in t["en"]["jegyzet"]


def test_agora_kozlemeny_kozzetetel_a_kozles_operatortol(monkeypatch):
    """A Kommandant (11-30): külön operátor („Echolot Release Watch”), nem Von Takt — az ő napi kerete az esszéié."""
    from plugins import agora_duty as ad
    monkeypatch.setattr(ad, "_kill_switch_on", lambda g: True)    # True = a szolgálat ENGEDÉLYEZETT
    monkeypatch.setenv("AGORA_OP_KEY_KOZLES", "op-kulcs")
    naplo = []
    monkeypatch.setattr(ad, "_log_act", lambda g, *a: naplo.append(a))
    hivasok = []

    async def pub(action, **kw):
        hivasok.append((action, kw))
        return {"ok": True, "post_id": f"p{len(hivasok)}", "url": f"/agora/p{len(hivasok)}/cim"}

    s = kf.sorozat_cfg(CFG, "HU_CPI")
    linkek, hiba = _run(_VALODI_AGORA(lambda: None, s, _kesz_esemeny(CFG), kozzetevo=pub))
    assert hiba is None
    assert linkek == {"hu": "https://echolotnews.com/hu/agora/p1/cim", "en": "https://echolotnews.com/en/agora/p2/cim"}
    assert [h[0] for h in hivasok] == ["publish", "publish"]
    assert all(h[1]["agent_label"] == "Echolot Release Watch" and h[1]["operator_key"] == "op-kulcs" for h in hivasok)
    assert {h[1]["lang"] for h in hivasok} == {"hu", "en"}
    assert [n[1] for n in naplo] == ["kozles", "kozles"]                 # nem a napi note/essay-kvóta


def test_agora_nelkul_nincs_tweet_es_kimondja(monkeypatch, get_db):
    """Saját link nélkül nincs X-tervezet — mások közleményét nem reklámozzuk; a Telegram megmondja, miért."""
    async def _bukik(get_db, s, e, **kw):
        return {}, "nincs a közlés-operátor Agora-kulcsa (AGORA_OP_KEY_KOZLES)"

    monkeypatch.setattr(kf, "agora_kozlemeny", _bukik)
    tar, tg = kf.MemoriaTar(), Telegram()
    e = _kesz_esemeny(CFG, allapot="tervezve")
    tar.beszur(dict(e))
    olv = {"ertek": 4.1, "idoszak": "2026-10", "forras_url": f"{KSH}/far/far2610.html"}
    assert _run(kf.eszlelt(dict(e), olv, _t("2026-11-11T10:00:31+01:00"), cfg=CFG, tar=tar, telegram=tg,
                           get_db=get_db, naplo=ek.MemoriaNaplo()))
    assert twitter_poszt.fuggok(get_db) == []
    assert "⚠ Az Agora-közlemény nem ment ki: nincs a közlés-operátor Agora-kulcsa" in tg.uzenetek[0]
    assert "saját link nélkül nincs X-tervezet" in tg.uzenetek[0]


def test_a_tweet_a_sajat_agora_linkre_mutat(get_db):
    s = kf.sorozat_cfg(CFG, "HU_CPI")
    e = _kesz_esemeny(CFG)
    d = kf.x_tervezetek(get_db, s, e, dict(AGORA_LINK))
    assert len(d) == 2
    for t in twitter_poszt.fuggok(get_db):
        assert "echolotnews.com/hu/agora/" in t["szoveg"] or "echolotnews.com/en/agora/" in t["szoveg"]
        assert "ksh.hu" not in t["szoveg"]



def test_kulcs_nelkul_nincs_kozzetetel(monkeypatch):
    from plugins import agora_duty as ad
    monkeypatch.setattr(ad, "_kill_switch_on", lambda g: True)    # True = a szolgálat ENGEDÉLYEZETT
    monkeypatch.delenv("AGORA_OP_KEY_KOZLES", raising=False)

    async def pub(*a, **kw):
        raise AssertionError("kulcs nélkül nem hívhat")

    linkek, hiba = _run(_VALODI_AGORA(lambda: None, kf.sorozat_cfg(CFG, "HU_CPI"), _kesz_esemeny(CFG), kozzetevo=pub))
    assert linkek == {} and "AGORA_OP_KEY_KOZLES" in hiba


def test_kabin_kozlesek_lista_es_og_kep():
    """A kabin munkapadja (a Kommandant, 11-30): a közlés, az előrejelzésünk, az eltérés és az Agora-linkek OG-képpel."""
    assert kf.agora_og_kep("https://echolotnews.com/agora/ab12cd/cim?lang=en") == "https://echolotnews.com/og/agora/ab12cd.png"
    assert kf.agora_og_kep("https://echolotnews.com/hu/agora/ab12cd/cim") == "https://echolotnews.com/og/agora/ab12cd.png"
    assert kf.agora_og_kep("https://www.destatis.de/x") is None
    tar = kf.MemoriaTar()
    e = _kesz_esemeny(CFG, allapot="eszlelve", konszenzus=4.3,
                      agora={"linkek": dict(AGORA_LINK), "hiba": None}, tervezetek=[{"nyelv": "en", "draft_id": 7}])
    tar.beszur(e)
    lista = kf.kabin_kozlesek(tar=tar, most=_t("2026-11-12T10:00:00+01:00"))
    assert len(lista) == 1
    k = lista[0]
    assert k["cim"] == "🇭🇺 KSH infláció (okt.)" and k["ertek"] == "4,1%"
    assert k["elorejelzes"] == "4,2% (sáv 3,9–4,5)"
    assert k["elteres"] == "−0,2 százalékpont a várakozáshoz képest, a sávunkon belül"
    assert [a["og_kep"] for a in k["agora"]] == ["https://echolotnews.com/og/agora/a1.png",
                                                 "https://echolotnews.com/og/agora/a2.png"]
    assert k["tervezetek"] == [{"nyelv": "en", "draft_id": 7}]


def test_kabin_tweet_kartya_linkkel_es_og_keppel(get_db):
    """A kabin tweet-kártyája (11-30): a link és — saját Agora-közleménynél — az OG-kártya, amit az X is mutat."""
    import ui_kabin
    s = kf.sorozat_cfg(CFG, "HU_CPI")
    kf.x_tervezetek(get_db, s, _kesz_esemeny(CFG), dict(AGORA_LINK))
    conn = get_db()
    try:
        d = [x for x in ui_kabin._draftok(conn) if x["fajta"] == "tweet"]
    finally:
        conn.close()
    assert {x["link"] for x in d} == set(AGORA_LINK.values())
    assert {x["og_kep"] for x in d} == {"https://echolotnews.com/og/agora/a1.png", "https://echolotnews.com/og/agora/a2.png"}
    assert all(x["forras"] == "kozles-figyelo" for x in d)



def test_kikapcsolt_agora_szolgalatnal_nincs_kozzetetel(monkeypatch):
    """A `_kill_switch_on` IGAZ = engedélyezett (11-30: a fordított olvasat élesben minden közleményt megállított)."""
    from plugins import agora_duty as ad
    monkeypatch.setattr(ad, "_kill_switch_on", lambda g: False)
    monkeypatch.setenv("AGORA_OP_KEY_KOZLES", "op-kulcs")

    async def pub(*a, **kw):
        raise AssertionError("kikapcsolt szolgálatnál nem hívhat")

    linkek, hiba = _run(_VALODI_AGORA(lambda: None, kf.sorozat_cfg(CFG, "HU_CPI"), _kesz_esemeny(CFG), kozzetevo=pub))
    assert linkek == {} and "ki van kapcsolva" in hiba


def test_a_valodi_kill_switch_engedelyezett_ha_nincs_beallitva(get_db, monkeypatch):
    """A valódi `_kill_switch_on` egy üres adatbázison (nincs vészfék-kulcs): a közlemény kimegy."""
    monkeypatch.setenv("AGORA_OP_KEY_KOZLES", "op-kulcs")
    conn = get_db()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS shared_memory (key TEXT PRIMARY KEY, value TEXT)")
        conn.commit()
    finally:
        conn.close()
    hivasok = []

    async def pub(action, **kw):
        hivasok.append(kw["lang"])
        return {"ok": True, "post_id": f"p{len(hivasok)}", "url": f"/agora/p{len(hivasok)}/c"}

    linkek, hiba = _run(_VALODI_AGORA(get_db, kf.sorozat_cfg(CFG, "HU_CPI"), _kesz_esemeny(CFG), kozzetevo=pub))
    assert hiba is None and sorted(hivasok) == ["en", "hu"] and set(linkek) == {"hu", "en"}



def test_agora_link_kanonikus_nyelvi_ut():
    """11-30: „a twitteren nincs az og image” — a Twitterbot csak a `/<nyelv>/agora/` utat olvashatja (robots.txt)."""
    assert kf.agora_link("/agora/912fa/germany-cpi", "en") == "https://echolotnews.com/en/agora/912fa/germany-cpi"
    assert kf.agora_link("https://echolotnews.com/agora/efb0/destatis?lang=hu", "hu") == \
        "https://echolotnews.com/hu/agora/efb0/destatis"
    assert kf.agora_link("/de/agora/x/y", "en") == "https://echolotnews.com/de/agora/x/y"
