"""MÉRLEG (merleg.py, Opus-prompt 12/3) — hálózat nélkül, HAMIS rétegválaszokkal és SZINTETIKUS iratokkal.

Az elfogadás: 12 kombinált próbafeladat (jog + szám + cég + ár egyben, feedback_kombinalt_peldafeladatok). Mindegyik
regressziós teszt: az útválasztó (bemenettípus → rétegek, KÓD) és a válasz szerkezete (kérdésenként réteg → állítás →
forrás pontos azonosítóval; ahol egy réteg nem tudott válaszolni, „nem tudtam ellenőrizni” + az ok). Személyes adat: a
Kommandant saját irata SiliconFlow-ra soha nem megy. A Kommandant valódi irataihoz nem nyúl.
"""
from __future__ import annotations

import asyncio
import copy
import json
import re
from datetime import date, datetime, timezone

import pytest

import bizalom
import cegtar_bekotes as C
import llm_kapu
import merleg as M

MA = date(2026, 11, 30)
T0 = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)


def _run(c):
    return asyncio.run(c)


# ══ HAMIS RÉTEGEK ═══════════════════════════════════════════════════════════════════════════════════════════════════

def _ceg_ok(eszkoz, adat):
    return C.keret(eszkoz, allapot="ok", adat=adat, most=T0)


#: a Lexonomics hamis találatai hivatkozásonként (szintetikus szöveg)
LEX = {
    "Ptk. 6:155. §": {"path": "tv/2013/5/6:155", "citation": "Ptk. 6:155. §", "label": "6:155. §",
                      "act_title": "2013. évi V. törvény a Polgári Törvénykönyvről", "heading": "[Késedelmi kamat]",
                      "status": "in_force",
                      "text": "(1) Pénztartozás késedelmes teljesítése esetén a kötelezett a jegybanki alapkamattal "
                              "megegyező mértékű késedelmi kamatot köteles fizetni. (2) Vállalkozások közötti "
                              "szerződésnél a késedelmi kamat a jegybanki alapkamat nyolc százalékponttal növelt összege."},
    "Áfa tv. 169. §": {"path": "tv/2007/127/169", "citation": "Áfa tv. 169. §", "label": "169. §",
                       "act_title": "2007. évi CXXVII. törvény az általános forgalmi adóról", "heading": "",
                       "status": "in_force", "text": "A számla kötelező adattartalma: a) a számla kibocsátásának kelte, "
                                                     "b) a számla sorszáma, c) a termékértékesítő adószáma …"},
    "Ptk. 6:64. §": {"path": "tv/2013/5/6:64", "citation": "Ptk. 6:64. §", "label": "6:64. §",
                     "act_title": "2013. évi V. törvény a Polgári Törvénykönyvről", "heading": "[Ajánlati kötöttség]",
                     "status": "in_force", "text": "Az ajánlattevőt az ajánlata az ajánlati kötöttség idején köti."},
    "Ptk. 6:331. §": {"path": "tv/2013/5/6:331", "citation": "Ptk. 6:331. §", "label": "6:331. §",
                      "act_title": "2013. évi V. törvény a Polgári Törvénykönyvről", "heading": "[Bérleti szerződés]",
                      "status": "in_force", "text": "Bérleti szerződés alapján a bérbeadó a dolog időleges használatára "
                                                    "köteles, a bérlő bérleti díj fizetésére."},
    "Ptk. 6:383. §": {"path": "tv/2013/5/6:383", "citation": "Ptk. 6:383. §", "label": "6:383. §",
                      "act_title": "2013. évi V. törvény a Polgári Törvénykönyvről", "heading": "[Kölcsönszerződés]",
                      "status": "in_force", "text": "Kölcsönszerződés alapján a hitelező pénzösszeg rendelkezésre "
                                                    "bocsátására köteles, az adós a kölcsönt visszafizetni."},
    "Ptk. 6:238. §": {"path": "tv/2013/5/6:238", "citation": "Ptk. 6:238. §", "label": "6:238. §",
                      "act_title": "2013. évi V. törvény a Polgári Törvénykönyvről", "heading": "[Vállalkozási szerződés]",
                      "status": "in_force", "text": "Vállalkozási szerződés alapján a vállalkozó valamely eredmény "
                                                    "elérésére, a megrendelő díj fizetésére köteles."},
    "Fttv. 3. §": {"path": "tv/2008/47/3", "citation": "Fttv. 3. §", "label": "3. §",
                   "act_title": "2008. évi XLVII. törvény a fogyasztókkal szembeni tisztességtelen kereskedelmi "
                                "gyakorlat tilalmáról", "heading": "", "status": "in_force",
                   "text": "(1) Tilos a tisztességtelen kereskedelmi gyakorlat."},
}
LEX_TORVENY = {"2013. évi V. törvény": {"type": "act", "act": "tv/2013/5", "citation": "2013. évi V. törvény",
                                        "title": "a Polgári Törvénykönyvről", "last_state": "2026-07-01"}}
STAT = {"policy_rate": {"country": "HU", "indicator": "policy_rate", "value": 6.5, "unit": "% per annum",
                        "period": "2026-11", "status": "fresh", "source_used": "MNB",
                        "source_url": "https://www.mnb.hu/monetaris-politika/alapkamat"},
        "cpi": {"country": "HU", "indicator": "cpi", "value": 4.3, "unit": "annual % change (YoY)",
                "period": "2026-10", "status": "fresh", "source_used": "KSH STADAT ara0039",
                "source_url": "https://www.ksh.hu/stadat_files/ara/hu/ara0039.html"}}
ARF = {"EUR": 391.2, "USD": 352.75}


def _lex(p):
    q = p["q"]
    if q in LEX:
        return json.dumps({"query": q, "exact": [{"type": "provision", **LEX[q]}], "text_hits": []}, ensure_ascii=False)
    if q in LEX_TORVENY:
        return json.dumps({"query": q, "exact": [LEX_TORVENY[q]], "text_hits": []}, ensure_ascii=False)
    return json.dumps({"query": q, "exact": [], "text_hits": []})


def _trace(p):
    return json.dumps({"passport_id": "pp-2026-11-30-77", "verdict": {
        "corroboration_level": "confirmed",
        "one_line": "Covered by 6 sources across 3 independent sphere families."},
        "citations": [{"source": "telex.hu", "url": "https://telex.hu/gazdasag/2026/11/12/infl",
                       "published_utc": "2026-11-12T08:00:00Z"}],
        "coverage_stats": {"time_window_days": 30, "spheres_monitored_live": 63},
        "data_freshness_utc": "2026-11-30T09:00:00Z"})


ALAP = {
    ("cegtar", "cegtar_hu_search"): lambda p: _ceg_ok(
        "cegtar_hu_search", f"## {p['query']}\n- Cégjegyzékszám: 01-09-123456\n- Státusz: Active\n"
                            f"- https://opencorporates.com/companies/hu/0109123456"),
    ("cegtar", "cegtar_vies"): lambda p: _ceg_ok(
        "cegtar_vies", f"- ÁFA-szám: {p['country_code']}{p['vat_number']}\n- Érvényes: ✅ Igen\n**Dátum**: 2026-11-30"),
    ("cegtar", "cegtar_gleif_search"): lambda p: _ceg_ok(
        "cegtar_gleif_search", f"### {p['query'].upper()}\n- LEI: `5493001KJTIIGC8Y1R12` | ACTIVE"),
    ("lexonomics", "search"): _lex,
    ("makronom", "get_macro_indicator"): lambda p: json.dumps({**STAT[p["indicator"]],
                                                              **({"period": p["period"]} if p.get("period") else {})}),
    ("makronom", "mnb_rates"): lambda p: json.dumps({"date": "2026-11-30", "source": "Magyar Nemzeti Bank (MNB)",
                                                     "rates": [{"currency": c, "rate": ARF[c]}
                                                               for c in p["currencies"].split(",")]}),
    ("makronom", "jogszabaly"): lambda p: json.dumps({
        "forras": "Nemzeti Jogszabálytár (njt.jog.gov.hu) — 45/2014. (II. 26.) Korm. rendelet",
        "szoveg": "20. § (1) A fogyasztót a szerződés megkötésétől számított tizennégy napon belül indokolás nélküli "
                  "elállási jog illeti meg.", "url": "https://njt.jog.gov.hu/jogszabaly/2014-45-20-22"},
        ensure_ascii=False),
    ("echolot", "trace"): _trace,
    ("echolot", "search_news"): lambda p: json.dumps({"articles": [
        {"title": f"{p['query']}: új telephely", "source": "portfolio.hu", "published": "2026-11-20",
         "url": "https://portfolio.hu/cegek/2026/11/20/x"}]}, ensure_ascii=False),
    ("kassza", "forecast"): lambda p: ("Anthropic: 42.10 USD, napi ~1.20 (7 nap) → kb. 35 nap, várhatóan 2027-01-04 "
                                       "körül fogy el. Alap: API-mérések."),
}


class Retegek:
    """A rétegek hamisa: (szerver, eszköz) → válasz; a hívások feljegyezve. Kivétel vagy korutin is lehet."""

    def __init__(self, **felulir):
        self.hivasok: list[tuple] = []
        self.valasz = dict(ALAP)
        for k, v in felulir.items():
            self.valasz[tuple(k.split("__"))] = v

    async def __call__(self, f):
        self.hivasok.append((f.szerver, f.eszkoz, copy.deepcopy(f.parameterek)))
        v = self.valasz[(f.szerver, f.eszkoz)]
        v = v(f.parameterek) if callable(v) else v
        if isinstance(v, BaseException):
            raise v
        if asyncio.iscoroutine(v):
            return await v
        return v

    def eszkozok(self) -> set:
        return {(sz, e) for sz, e, _ in self.hivasok}


# ══ HAMIS CLAUDE (kinyerés + megfogalmazás) ═════════════════════════════════════════════════════════════════════════

def _retegek_payloadbol(payload) -> list[dict]:
    tart = payload["messages"][1]["content"]
    m = re.search(r"<retegek [^>]*>\n.*?\n(\{.*\})\n</retegek>", tart, flags=re.S)
    return json.loads(m.group(1))["retegek"] if m else []


class Claude:
    """`kinyeres`: a modell kinyerő JSON-ja; a megfogalmazás minden „ok” rétegre a réteg adatának első szavaiból ír
    állítást (a számai így a forrásban állnak). `allitas_csere`: kulcs-előtag → a modell (rossz) állítása."""

    def __init__(self, kinyeres=None, *, hiba=None, allitas_csere=None, lenyeg="A Mérleg lefutott a rétegeken."):
        self.kinyeres = kinyeres or {}
        self.hiba, self.csere, self.lenyeg = hiba, allitas_csere or {}, lenyeg
        self.hivasok: list[tuple[str, dict]] = []

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, copy.deepcopy(payload)))
        if self.hiba:
            return None, self.hiba, ["anthropic"]
        if purpose.endswith("kinyeres"):
            tartalom = json.dumps(self.kinyeres, ensure_ascii=False)
        else:
            allitasok = {}
            for r in _retegek_payloadbol(payload):
                if r["allapot"] == "ok":
                    csere = next((v for k, v in self.csere.items() if r["kulcs"].startswith(k)), None)
                    allitasok[r["kulcs"]] = csere or f"{r['reteg']}: " + " ".join(r["adat"].split()[:40])
            tartalom = json.dumps({"lenyeg": self.lenyeg, "allitasok": allitasok,
                                   "kovetkeztetes": {"igaz": "A rétegek szerint a cég él.", "ar": "",
                                                     "jog": "A jogszabályhely szövege fent áll."}}, ensure_ascii=False)
        return {"choices": [{"message": {"role": "assistant", "content": tartalom}}], "model": "claude-sonnet-5-5",
                "usage": {}}, None, ["anthropic"]

    def celok(self) -> list[str]:
        return [c for c, _ in self.hivasok]


def _mer(szoveg, *, claude=None, retegek=None, kerdesek=M.KERDESEK, **kw):
    claude = claude or Claude()
    retegek = retegek or Retegek()
    d = _run(M.merleg(szoveg, chat=claude, hivo=retegek, ma=MA, most=T0, kerdesek=kerdesek, **kw))
    return d, claude, retegek


def _blokk(valasz: str, kerdes: str) -> str:
    """A válasz egy kérdés-blokkja (a címtől a következő címig)."""
    cimek = [M.KERDES_NEV[k] for k in M.KERDESEK]
    i = valasz.index(M.KERDES_NEV[kerdes])
    vege = min([valasz.index(c, i + 1) for c in cimek if c in valasz[i + 1:]] + [len(valasz)])
    return valasz[i:vege]


def _szerkezet_rendben(d: dict) -> None:
    """A munka-mérce szerkezete: minden kérdésnek van sora; minden sor vagy „réteg → állítás → forrás: …”, vagy
    „réteg → nem tudtam ellenőrizni: <ok>”, vagy (réteg nélkül) „nem tudtam ellenőrizni: <ok>”. Tiltott fordulat nincs."""
    v = d["valasz"]
    assert not M.TILTOTT.search(v), v
    for k in M.KERDESEK:
        blokk = _blokk(v, k)
        sorok = [s for s in blokk.splitlines() if s.startswith("• ")]
        assert sorok, (k, blokk)
        for s in sorok:
            if " → forrás: " in s:
                assert re.match(r"^• \w+ → .+ → forrás: .+", s), s
            else:
                assert re.match(r"^• (\w+ → )?nem tudtam ellenőrizni: .{8,}", s), s


# ══ 1. A 12 KOMBINÁLT PRÓBAFELADAT ══════════════════════════════════════════════════════════════════════════════════

F1_SZAMLA_EUR = ("Kaptam ezt a számlát. Számlaszám: DE-2026-0815. Kiállító: Beispiel Maschinenbau GmbH, közösségi "
                 "adószám: DE123456789. Fizetendő: 1 250,00 EUR. Fizetési határidő: 2026.12.15. Késedelem esetén a "
                 "Ptk. 6:155. § szerinti késedelmi kamatot számítjuk fel.")


def test_f01_eur_szamla_nemet_cegtol_kesedelmi_kamattal():
    """Cég (VIES + GLEIF) + szám (MNB-árfolyam, alapkamat) + jog (Ptk. 6:155., Áfa tv. 169.) + ár (Ártár, Kassza)."""
    d, cl, r = _mer(F1_SZAMLA_EUR, claude=Claude({"tipus": "szamla", "cegek": [
        {"nev": "Beispiel Maschinenbau GmbH", "szerep": "kiallito"}], "osszegek": [
        {"ertek": 1250, "penznem": "EUR", "mire": "fizetendő", "idezet": "Fizetendő: 1 250,00 EUR"}]}))
    assert (d["tipus"], d["szemelyes"]) == ("szamla", True)
    assert r.eszkozok() == {("cegtar", "cegtar_vies"), ("cegtar", "cegtar_gleif_search"), ("lexonomics", "search"),
                            ("makronom", "mnb_rates"), ("makronom", "get_macro_indicator")}
    assert ("cegtar", "cegtar_vies", {"country_code": "DE", "vat_number": "123456789"}) in r.hivasok
    assert sorted(h[2]["q"] for h in r.hivasok if h[0] == "lexonomics") == ["Ptk. 6:155. §", "Áfa tv. 169. §"]
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "Lexonomics → " in _blokk(v, "jog") and "Ptk. 6:155. § (útvonal: tv/2013/5/6:155)" in v
    assert "[a kód választotta (a számla kötelező adattartalma); az irat nem hivatkozza]" in v
    assert "MNB hivatalos devizaárfolyam (StatData)" in _blokk(v, "ar")
    assert "1 250 EUR = 489 000 Ft" in v and "1 EUR = 391,2 Ft (2026-11-30)" in v                # a kód számolja
    assert "Ártár → nem tudtam ellenőrizni: az árréteg még nincs." in v
    assert "Kassza → nem tudtam ellenőrizni: a Kassza ma (Fázis 0) csak a Bridge szolgáltatóinak" in v
    assert "MNB (StatData) — HU policy_rate, időszak: 2026-11" in _blokk(v, "jog")       # a késedelmi kamathoz
    assert "Echolot — személyes irat, a hírkorpusz ehhez nem kell" in v


F2_ARAJANLAT = ("Árajánlat — Példa Építő Kft. (cégjegyzékszám: 01-09-123456, adószám: 12345678-2-42). Tetőfelújítás: "
                "anyag és munkadíj összesen 3 450 000 Ft + ÁFA. Az ajánlat 30 napig érvényes. A kivitelezés idején az "
                "árakat a KSH fogyasztói árindexével korrigáljuk.")


def test_f02_arajanlat_inflacio_koveto_aremelessel():
    """Cég (cégjegyzékszám + adószám) + szám (KSH-infláció) + jog (Ptk. 6:64.) + ár (Ártár) + a cég hírei."""
    d, cl, r = _mer(F2_ARAJANLAT, claude=Claude({"tipus": "arajanlat", "termekek": [
        {"nev": "tetőfelújítás", "idezet": "Tetőfelújítás"}]}))
    assert (d["tipus"], d["szemelyes"]) == ("arajanlat", True)
    assert r.eszkozok() == {("cegtar", "cegtar_vies"), ("cegtar", "cegtar_hu_search"), ("lexonomics", "search"),
                            ("makronom", "get_macro_indicator"), ("echolot", "search_news")}
    assert [h[2] for h in r.hivasok if h[1] == "get_macro_indicator"] == [{"country": "HU", "indicator": "cpi"}]
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "cegtar_hu_search: „01-09-123456”" in v and "https://opencorporates.com/companies/hu/0109123456" in v
    assert "Ártár → nem tudtam ellenőrizni: az árréteg még nincs. Mit kerestem: a piaci ár (tetőfelújítás)." in v
    assert "KSH STADAT ara0039 (StatData) — HU cpi, időszak: 2026-10" in _blokk(v, "ar")
    assert "Ptk. 6:64. §" in _blokk(v, "jog") and "Kassza — nem számla" in v


F3_BERLET = ("Bérleti szerződés. Bérbeadó: Minta Ingatlan Zrt. (01-10-047000), bérlő: a Kommandant. A havi bérleti díj "
             "280 000 Ft, amelyet évente a KSH által közölt infláció mértékével emelünk. Késedelem esetén havi 5% "
             "késedelmi kamat jár. A felek a 2013. évi V. törvény rendelkezéseit alkalmazzák.")


def test_f03_berleti_szerzodes_indexalassal_es_kesedelmi_kamattal():
    """Cég + szám (infláció, alapkamat) + jog (a hivatkozott törvény + két alapszabály) + ár."""
    d, cl, r = _mer(F3_BERLET)
    assert (d["tipus"], d["szemelyes"]) == ("szerzodes", True)
    assert sorted(h[2]["q"] for h in r.hivasok if h[0] == "lexonomics") == [
        "2013. évi V. törvény", "Ptk. 6:155. §", "Ptk. 6:331. §"]
    assert sorted(h[2]["indicator"] for h in r.hivasok if h[1] == "get_macro_indicator") == ["cpi", "policy_rate"]
    assert ("cegtar", "cegtar_hu_search", {"query": "01-10-047000", "limit": 3}) in r.hivasok
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "a törvény egésze" in v and "(útvonal: tv/2013/5)" in v
    assert "HU policy_rate" in _blokk(v, "jog") and "HU cpi" in _blokk(v, "ar")
    assert "Echolot → " in _blokk(v, "igaz")                      # a bérbeadó cég hírei


F4_HIRDETES = ("Black Friday! Most csak 199 990 Ft (eredeti ár: 333 316 Ft, -40%)! Robotporszívó X200, ingyenes "
               "szállítás, készlet erejéig. Forgalmazó: Akciós Webshop Kft., adószám: 87654321-2-13.")


def test_f04_hirdetes_akcio_fttv_es_a_forgalmazo():
    """Nyilvános irat: a közös kapun megy; cég (adószám + név) + jog (Fttv. 3. §) + ár + a forgalmazó hírei."""
    d, cl, r = _mer(F4_HIRDETES)
    assert (d["tipus"], d["szemelyes"]) == ("hirdetes", False)
    assert all(c.startswith(M.CEL_NYILVANOS) for c in cl.celok())
    assert not any(llm_kapu.SZEMELYES_JEL in json.dumps(p) for _, p in cl.hivasok)
    assert r.eszkozok() == {("cegtar", "cegtar_vies"), ("cegtar", "cegtar_hu_search"), ("lexonomics", "search"),
                            ("echolot", "search_news")}
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "Fttv. 3. §" in _blokk(v, "jog") and "Kassza — nyilvános irat" in v
    assert "StatData — nincs deviza, kamat vagy indexálás a szövegben" in v


F5_CIKK = ("Igaz ez? Az Index írja: a KSH szerint októberben 4,8 százalék volt az infláció, az MNB 6,5 százalékon "
           "tartotta az alapkamatot, a MOL Nyrt. pedig 15 százalékos osztalékemelést jelentett be.")
F5_ALLITASOK = [
    {"allitas": "A KSH szerint októberben 4,8 százalék volt az infláció.",
     "idezet": "a KSH szerint októberben 4,8 százalék volt az infláció"},
    {"allitas": "Az MNB 6,5 százalékon tartotta az alapkamatot.", "idezet": "az MNB 6,5 százalékon tartotta az alapkamatot"},
    {"allitas": "A MOL Nyrt. 15 százalékos osztalékemelést jelentett be.",
     "idezet": "a MOL Nyrt. pedig 15 százalékos osztalékemelést jelentett be"}]


def test_f05_cikk_inflacio_alapkamat_es_ceg_kodos_osszevetessel():
    """Echolot (az állítás útja) + StatData (a szám-állítás a hivatalos sorral, KÓDOS összevetés) + Cégtár."""
    d, cl, r = _mer(F5_CIKK, claude=Claude({"tipus": "cikk", "allitasok": F5_ALLITASOK,
                                            "cegek": [{"nev": "MOL Nyrt.", "szerep": "emlitett"}]}))
    assert (d["tipus"], d["szemelyes"]) == ("cikk", False)
    assert [h[2]["claim_or_url_or_story"] for h in r.hivasok if h[1] == "trace"] == [
        F5_ALLITASOK[0]["allitas"], F5_ALLITASOK[1]["allitas"]]                       # legfeljebb 2 állítás
    stat = [h[2] for h in r.hivasok if h[1] == "get_macro_indicator"]
    assert {"country": "HU", "indicator": "cpi", "period": "2026-10"} in stat
    assert {"country": "HU", "indicator": "policy_rate"} in stat
    assert ("cegtar", "cegtar_hu_search", {"query": "MOL Nyrt.", "limit": 3}) in r.hivasok
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "eltér: az állítás 4,8, a hivatalos 4,3 (különbség 0,5)" in v               # infláció: eltér
    assert "(egyezik)" in v                                                              # alapkamat: egyezik
    assert "útlevél pp-2026-11-30-77" in v and "https://telex.hu/gazdasag/2026/11/12/infl" in v
    assert "nem tudtam ellenőrizni: a szövegben nincs ár, összeg vagy termék." in _blokk(v, "ar")
    assert "nem tudtam ellenőrizni: a cikk nem hivatkozik jogszabályra" in _blokk(v, "jog")


F6_ANTHROPIC = ("Invoice from Anthropic, PBC. Invoice number: INV-2026-11-0042. Amount due: $48.20 USD. Due date: "
                "2026-12-01. Service: Claude API usage, November 2026.")


def test_f06_anthropic_usd_szamla_a_kasszaval():
    """Kassza (a Bridge saját mérése) + szám (USD-árfolyam) + cég (GLEIF) + jog (Áfa tv. 169. alapszabály) + ár."""
    d, cl, r = _mer(F6_ANTHROPIC)
    assert (d["tipus"], d["szemelyes"]) == ("szamla", True)
    assert ("kassza", "forecast", {"szolgaltato": "anthropic"}) in r.hivasok
    assert ("cegtar", "cegtar_gleif_search", {"query": "Anthropic PBC.", "limit": 3}) in r.hivasok
    assert ("makronom", "mnb_rates", {"mode": "current", "currencies": "USD"}) in r.hivasok
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "Kassza → " in _blokk(v, "ar") and "kassza_forecast anthropic" in v and "42.10" in v
    assert "48,2 USD = 17 003 Ft" in v


F7_KOLCSON = ("Kölcsönszerződés. Kölcsönadó: Kovács Béla magánszemély. Kölcsönvevő: a Kommandant. Kölcsönösszeg: "
              "2 000 000 Ft, éves ügyleti kamat 18%, THM 19,6%. Visszafizetés 24 havi részletben.")


def test_f07_kolcson_maganszemelytol_ceg_nelkul_a_kerdes_kimondva():
    """Cég nélkül az „igaz-e” kérdésre egy réteg sem jut — az ok kimondva, nem hallgatás. Jog (Ptk. 6:383.) + kamat."""
    d, cl, r = _mer(F7_KOLCSON)
    assert (d["tipus"], d["szemelyes"]) == ("szerzodes", True)
    assert not any(h[0] == "cegtar" for h in r.hivasok) and not any(h[0] == "echolot" for h in r.hivasok)
    assert [h[2]["q"] for h in r.hivasok if h[0] == "lexonomics"] == ["Ptk. 6:383. §"]
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "• nem tudtam ellenőrizni: nincs ellenőrizhető cég, azonosító vagy állítás a szövegben." in _blokk(v, "igaz")
    assert "HU policy_rate" in _blokk(v, "ar")                        # nem késedelmi kamat: az ár kérdése
    assert "kamat: 18% (ugyleti kamat); 19,6% (thm)" in v


F8_VALLALKOZAS = ("Vállalkozási szerződés — Vállalkozó: Konyhabútor Mester Bt. (13-06-061234). Megrendelő: a Kommandant. "
                  "Vállalási díj: 1 890 000 Ft, előleg 50%. A fogyasztó a 45/2014. (II. 26.) Korm. rendelet szerint 14 "
                  "napon belül elállhat.")


def test_f08_vallalkozasi_szerzodes_rendelet_hivatkozassal():
    """A rendelet az NJT-ből jön (a Makronóm jogszabály-eszközén), a törvény a Lexonomicsból; a rendelet-alapszabály
    nem ismétlődik, mert az irat hivatkozza."""
    d, cl, r = _mer(F8_VALLALKOZAS)
    assert (d["tipus"], d["szemelyes"]) == ("szerzodes", True)
    assert ("makronom", "jogszabaly", {"muvelet": "lekeres", "q": "45/2014. (II. 26.) Korm. rendelet"}) in r.hivasok
    assert [h[2]["q"] for h in r.hivasok if h[0] == "lexonomics"] == ["Ptk. 6:238. §"]
    assert sum(1 for h in r.hivasok if h[1] == "jogszabaly") == 1
    assert not any(h[1] == "get_macro_indicator" for h in r.hivasok)          # az „előleg 50%” nem kamat
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "https://njt.jog.gov.hu/jogszabaly/2014-45-20-22" in _blokk(v, "jog")
    assert ("cegtar", "cegtar_hu_search", {"query": "13-06-061234", "limit": 3}) in r.hivasok


F9_LINK = "Igaz ez? https://pelda-hirportal.hu/gazdasag/2026/11/29/forint-rekord"


def test_f09_cikk_csak_linkkel_az_igazolt_hiany_a_megnezett_forrassal():
    """Az Echolot nem talált egyezést: igazolt hiány (melyik ablak, hány szféra), nem „nem talált”."""
    nincs = json.dumps({"passport_id": "pp-9", "verdict": {"corroboration_level": "not_found", "one_line": "No coverage"},
                        "citations": [], "coverage_stats": {"time_window_days": 30, "spheres_monitored_live": 63},
                        "data_freshness_utc": "2026-11-30T09:00:00Z"})
    d, cl, r = _mer(F9_LINK, retegek=Retegek(echolot__trace=nincs))
    assert (d["tipus"], d["szemelyes"]) == ("cikk", False)
    assert r.hivasok == [("echolot", "trace", {"claim_or_url_or_story": F9_LINK.split()[-1], "time_window_days": 30})]
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert ("Echolot → nem tudtam ellenőrizni: az Echolot 30 napos ablakában, 63 figyelt szférában egy cikk sem közölte"
            in v)
    assert cl.celok() == [M.CEL_NYILVANOS + "kinyeres"]               # nincs „ok” réteg: megfogalmazás nem fut


F10_SZAMLA_HU = ("Számla. Sorszám: PE-2026/0193. Kiállító: Példa Építő Kft., adószám: 12345678-2-42. Teljesítés dátuma: "
                 "2026.11.20. Fizetendő: 1 270 000 Ft. Késedelmi kamat: havi 2%.")


def test_f10_retegek_kiesese_mind_kimondva():
    """A CégTár nincs telepítve (élesben ma így van), a Lexonomics nem válaszol időben, a StatData hibát ad: minden
    sor „nem tudtam ellenőrizni” + az ok — semmi nem marad csendben, és a megfogalmazás nem fut."""

    async def lassu(p):
        await asyncio.sleep(5)
        return "{}"
    nincs_bekotve = C.keret("cegtar_vies", allapot="ismeretlen", most=T0,
                            ok="a(z) cegtar nincs bekötve (hiányzó Railway-változó: CEGTAR_MCP_URL, CEGTAR_MCP_KEY)")
    r = Retegek(cegtar__cegtar_vies=nincs_bekotve, cegtar__cegtar_hu_search=nincs_bekotve,
                lexonomics__search=lambda p: lassu(p),
                makronom__get_macro_indicator=json.dumps({"hiba": "a(z) makronom most nem érhető el"}))
    cl = Claude()
    d = _run(M.merleg(F10_SZAMLA_HU, chat=cl, hivo=r, ma=MA, most=T0))
    # a lassú réteg a rövid határidőn bukik (a valódi 90 mp; itt a futtatót közvetlenül hívjuk rövid határidővel)
    fel, _, _ = M.utvalaszto("szamla", M.kod_mezok(F10_SZAMLA_HU, ma=MA), szoveg=F10_SZAMLA_HU, ma=MA)
    lassu_er = _run(M.futtat([f for f in fel if f.reteg == "lexonomics"], hivo=r, timeout=0.05))
    assert lassu_er[0].allapot == "ismeretlen" and "0 másodperc alatt nem válaszolt" in lassu_er[0].ok
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "Cégtár → nem tudtam ellenőrizni: a(z) cegtar nincs bekötve (hiányzó Railway-változó: CEGTAR_MCP_URL" in v
    assert "StatData → nem tudtam ellenőrizni: a(z) makronom most nem érhető el." in v
    assert "Lexonomics → " in _blokk(v, "jog")
    assert " → forrás: " not in _blokk(v, "igaz") and " → forrás: " not in _blokk(v, "ar")


def test_f10b_a_lassu_reteg_a_teljes_merlegben_is_kimondva(monkeypatch):
    monkeypatch.setattr(M, "RETEG_TIMEOUT_S", 0.05)

    async def lassu(p):
        await asyncio.sleep(5)
        return "{}"
    d = _run(M.merleg(F10_SZAMLA_HU, chat=Claude(), hivo=Retegek(lexonomics__search=lambda p: lassu(p)), ma=MA,
                      most=T0))
    # a `futtat` alapértéke a modul állandója a meghíváskor: a hívó határidőt adhat — itt a modulét cseréljük
    assert "Lexonomics → " in _blokk(d["valasz"], "jog")


F11_SZEMELYES = ("Ezt a számlát kaptam: Számlaszám: KV-2026-77. Kiállító: Kovács Villanyszerelő Bt. (07-06-012345). "
                 "Fizetendő: 186 000 Ft. Fizetési határidő: 2026.12.10.")


def test_f11_szemelyes_szamla_anthropic_kiesesnel_siliconflowra_nem_megy(monkeypatch):
    """Személyes irat + Anthropic-kiesés: a kinyerés kódból megy tovább (kimondva), a közös kapu (és így a
    SiliconFlow) egy hívást sem kap, a megfogalmazás modell nélkül készül (kimondva)."""
    celok = []

    async def bukik(payload, *, purpose="", **kw):
        celok.append((purpose, llm_kapu.SZEMELYES_JEL in json.dumps(payload)))
        return None, {"code": "overloaded", "message": "529 overloaded"}, ["anthropic"]

    async def tilos(*a, **k):
        raise AssertionError("a személyes irat nem mehet a közös kapura")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    monkeypatch.setattr(llm_kapu, "kapun", tilos)
    r = Retegek()
    d = _run(M.merleg(F11_SZEMELYES, hivo=r, ma=MA, most=T0))
    assert (d["tipus"], d["szemelyes"]) == ("szamla", True)
    assert celok == [(M.CEL_SZEMELYES + "kinyeres", True), (M.CEL_SZEMELYES + "valasz", True)]
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "a kinyerés modell nélkül futott (529 overloaded)" in v
    assert "a megfogalmazás modell nélkül készült (529 overloaded)" in v
    assert ("cegtar", "cegtar_hu_search", {"query": "07-06-012345", "limit": 3}) in r.hivasok   # a kód mezőivel
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    celok.clear()
    d = _run(M.merleg(F11_SZEMELYES, hivo=Retegek(), ma=MA, most=T0))
    assert celok == [] and "SiliconFlow-ra nem küldöm" in d["valasz"]          # kulcs nélkül hívás sincs


F12_HALLUCINACIO = ("Számla — Sorszám: SZ-2026-0451. Eladó: Fényes Ablak Kft. (01-09-987654), adószám: 23456789-2-43. "
                    "Bruttó végösszeg: 845 000 Ft. A számla az Áfa tv. 169. § szerinti adatokat tartalmazza.")


def test_f12_hallucinacio_or_a_kinyeresben_es_a_megfogalmazasban():
    """A modell kitalált cégneve kiesik (nincs az iratban); a modell állítása a forrásban nem álló számmal a réteg nyers
    adatára cserélődik; a „nem talált” lényeg nem megy ki."""
    cl = Claude({"tipus": "szamla", "cegek": [{"nev": "Fényes Ablak Kft.", "szerep": "kiallito"},
                                              {"nev": "Árnyék Redőny Zrt.", "szerep": "vevo"}],
                 "osszegek": [{"ertek": 845000, "penznem": "HUF", "mire": "bruttó végösszeg",
                               "idezet": "Bruttó végösszeg: 845 000 Ft"},
                              {"ertek": 999000, "penznem": "HUF", "idezet": "Nettó: 999 000 Ft"}]},
                allitas_csere={"cegtar": "A cég 2019-ben 77 millió forint árbevételt ért el."},
                lenyeg="A Fényes Ablak Kft.-t a CégTár nem találta.")
    d, cl, r = _mer(F12_HALLUCINACIO, claude=cl)
    v = d["valasz"]
    _szerkezet_rendben(d)
    assert "cég: Árnyék Redőny Zrt." in v and "Kiszűrve (nincs az iratban): cég: Árnyék Redőny Zrt." in v
    assert "összeg: Nettó: 999 000 Ft" in v                              # a kitalált összeg kiesett
    assert "77 millió" not in v and "árbevétel" not in v
    assert "állításban a modell olyan számot írt, ami nincs a forrásban" in v
    assert "Lényeg:" not in v                                            # a tiltott fordulatú lényeg kimaradt
    assert [h[2]["q"] for h in r.hivasok if h[0] == "lexonomics"] == ["Áfa tv. 169. §"]   # az irat hivatkozza
    assert "[a kód választotta" not in _blokk(v, "jog")


def test_f12_a_kiszurt_ceg_nem_jut_a_cegtarba():
    _, _, r = _mer(F12_HALLUCINACIO, claude=Claude({"cegek": [{"nev": "Árnyék Redőny Zrt."}]}))
    assert not any("Árnyék" in json.dumps(h[2], ensure_ascii=False) for h in r.hivasok)


# ══ 2. TÍPUS, KÓDOS KINYERÉS, ÚTVÁLASZTÓ ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, tipus", [
    (F1_SZAMLA_EUR, "szamla"), (F2_ARAJANLAT, "arajanlat"), (F3_BERLET, "szerzodes"), (F4_HIRDETES, "hirdetes"),
    (F5_CIKK, "cikk"), (F6_ANTHROPIC, "szamla"), (F7_KOLCSON, "szerzodes"), (F8_VALLALKOZAS, "szerzodes"),
    (F9_LINK, "cikk"), (F12_HALLUCINACIO, "szamla"),
    ("Ez a hirdetés igaz?", "hirdetes"), ("kaptam egy árajánlatot", "arajanlat"),
    ("Szia, holnap találkozunk?", "egyeb"),
])
def test_a_tipus_kodbol(szoveg, tipus):
    assert M.tipus(szoveg)[0] == tipus, M.tipus(szoveg)


def test_a_bizonytalan_tipus_szemelyes_es_a_modell_tippje_nem_lazit():
    d, cl, _ = _mer("Nézd meg ezt: 12 000 Ft a tétel, Példa Kft.", claude=Claude({"tipus": "hirdetes"}))
    assert d["tipus"] == "hirdetes" and d["szemelyes"] is True              # a személyesség a modell előtt dőlt el
    assert all(c.startswith(M.CEL_SZEMELYES) for c in cl.celok())


@pytest.mark.parametrize("szoveg, ertek", [("1 250 000", 1250000), ("12 500,50", 12500.5), ("1,25", 1.25),
                                           ("1.250.000", 1250000), ("48.20", 48.2), ("199 990", 199990)])
def test_a_szam_magyar_alakban(szoveg, ertek):
    assert M.szamot(szoveg) == ertek


def test_a_kodos_mezok():
    m = M.kod_mezok(F1_SZAMLA_EUR + " Teljes: 1,5 millió Ft. Egyéb: €1,200", ma=MA)
    assert (1250.0, "EUR") in {(o["ertek"], o["penznem"]) for o in m.osszegek}
    assert (1_500_000.0, "HUF") in {(o["ertek"], o["penznem"]) for o in m.osszegek}
    assert (1200.0, "EUR") in {(o["ertek"], o["penznem"]) for o in m.osszegek}
    assert m.kozossegi == ["DE123456789"] and m.datumok[0]["datum"] == "2026-12-15"
    assert [j["hivatkozas"] for j in m.jogszabalyok] == ["Ptk. 6:155. §"]
    assert [c["nev"] for c in m.cegek] == ["Beispiel Maschinenbau GmbH"]
    assert [c["nev"] for c in M.kod_mezok("a Példa Építő Kft.-vel", ma=MA).cegek] == ["Példa Építő Kft."]
    k = M.kod_mezok(F5_CIKK, ma=MA).kamatok
    assert [(x["ertek"], x["mire"]) for x in k] == [(6.5, "alapkamatot")]            # a 15%-os osztalék nem kamat


@pytest.mark.parametrize("szoveg, hiv, fajta", [
    ("a Ptk. 6:155. § (2) bekezdése", "Ptk. 6:155. §", "torveny"),
    ("a 6:383. § szerint", "Ptk. 6:383. §", "torveny"),
    ("2007. évi CXXVII. törvény 169. §", "2007. évi CXXVII. törvény 169. §", "torveny"),
    ("45/2014. (II. 26.) Korm. rendelet 20. §", "45/2014. (II. 26.) Korm. rendelet 20. §", "rendelet"),
    ("az Áfa tv. 169. §-a", "Áfa tv. 169. §", "torveny"),
    ("az Mt. 66. § alapján", "Mt. 66. §", "torveny"),
])
def test_a_jogszabalyhely_kodbol(szoveg, hiv, fajta):
    j = M.jogszabalyok(szoveg)
    assert [(x["hivatkozas"], x["fajta"]) for x in j] == [(hiv, fajta)]


def test_a_szamok_normalizalasa():
    assert M.szamok("3 450 000 Ft, 4,80% és 6.5; Ptk. 6:155. § 2026-11-30") == {"3450000", "4.8", "6.5", "155", "2026",
                                                                               "11", "30"}


def test_az_utvalaszto_tablazata_rogzitett():
    """A docstring táblázatának kódja: típusonként, mely rétegek jöhetnek."""
    def retegek(szoveg, t):
        m = M.kod_mezok(szoveg, ma=MA)
        return {f.reteg for f in M.utvalaszto(t, m, szoveg=szoveg, ma=MA)[0]}
    assert retegek(F1_SZAMLA_EUR, "szamla") == {"cegtar", "kassza", "artar", "lexonomics", "statdata"}
    assert retegek(F2_ARAJANLAT, "arajanlat") == {"cegtar", "artar", "lexonomics", "statdata", "echolot"}
    assert retegek(F4_HIRDETES, "hirdetes") == {"cegtar", "artar", "lexonomics", "echolot"}
    assert retegek(F9_LINK, "cikk") == {"echolot"}
    _, nem_kell, hiany = M.utvalaszto("cikk", M.kod_mezok(F9_LINK, ma=MA), szoveg=F9_LINK, ma=MA)
    assert set(nem_kell) == {"cegtar", "kassza", "artar", "lexonomics", "statdata"} and set(hiany) == {"ar", "jog"}


def test_csak_a_kert_kerdes():
    d, _, r = _mer(F3_BERLET, kerdesek=["jog"])
    assert {h[0] for h in r.hivasok} == {"lexonomics", "makronom"}
    assert M.KERDES_NEV["igaz"] not in d["valasz"] and M.KERDES_NEV["jog"] in d["valasz"]


def test_a_cikk_szam_allitasa_a_sajat_tagmondataebol():
    assert M._allitott_szam("októberben 4,8 százalék volt az infláció, és az MNB 6,5 százalékon tartotta az "
                            "alapkamatot", r"inflaci") == 4.8
    assert M._allitott_szam("az infláció 4,8 százalék, az alapkamat 6,5 százalék", r"alapkamat") == 6.5
    assert M.idoszak("2025 októberében", MA) == "2025-10" and M.idoszak("decemberben", MA) == "2025-12"


# ══ 3. SZEMÉLYES ADAT: a saját irat SiliconFlow-ra soha nem megy ══════════════════════════════════════════════════

def test_a_szemelyes_kinyeres_jellel_a_sajat_celon_kozep_szinten():
    _, cl, _ = _mer(F2_ARAJANLAT)
    for cel, payload in cl.hivasok:
        assert cel.startswith(M.CEL_SZEMELYES) and llm_kapu.SZEMELYES_JEL in payload["messages"][1]["content"]
        assert llm_kapu.szemelyes(payload, cel) and "model" not in payload
        assert llm_kapu.szint_valaszt(payload, cel) == ("kozep", "merleg")
    assert "merleg/szemelyes/" in llm_kapu.SZEMELYES_CELOK and "merleg/nyilvanos/" not in llm_kapu.SZEMELYES_CELOK
    assert "<irat " in cl.hivasok[0][1]["messages"][1]["content"]           # az irat adatblokkban


def test_a_nyilvanos_allitas_a_kozos_kapun_jel_nelkul():
    _, cl, _ = _mer(F5_CIKK, claude=Claude({"allitasok": F5_ALLITASOK}))
    for cel, payload in cl.hivasok:
        assert cel.startswith(M.CEL_NYILVANOS) and not llm_kapu.szemelyes(payload, cel)
        assert payload["model"] == M.NYILVANOS_SF_MODELL


def test_a_szemelyes_ut_a_kozvetlen_anthropic_nem_a_kozos_kapu(monkeypatch):
    hivott = []

    async def claude(payload, *, purpose="", **kw):
        hivott.append(("chat", purpose))
        return {"choices": [{"message": {"content": "{}"}}]}, None, []

    async def kapun(payload, *, purpose="", **kw):
        hivott.append(("kapun", purpose))
        return {"choices": [{"message": {"content": "{}"}}]}, None, []
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", claude)
    monkeypatch.setattr(llm_kapu, "kapun", kapun)
    _run(M.merleg(F11_SZEMELYES, hivo=Retegek(), ma=MA, most=T0))
    assert hivott and all(h[0] == "chat" for h in hivott)
    hivott.clear()
    _run(M.merleg(F9_LINK, hivo=Retegek(), ma=MA, most=T0))
    assert hivott == [("kapun", M.CEL_NYILVANOS + "kinyeres"), ("kapun", M.CEL_NYILVANOS + "valasz")]


from tests.test_csonkolas_letra import sf  # noqa: E402,F401 — a hamis SiliconFlow (a kérések másolatban)


def test_a_merleg_szemelyes_celja_a_tolcserben_sem_esik_siliconflowra(sf, monkeypatch):  # noqa: F811
    """Ha a személyes kérés valaha a közös tölcsérbe kerülne: Anthropic-hibánál sem megy SiliconFlow-ra, kulcs nélkül
    pedig kimondott hiba."""
    import server

    async def bukik(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    p = {"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 900,
         "messages": [{"role": "user", "content": F11_SZEMELYES}]}
    data, err, _ = _run(server.sf_chat(p, purpose=M.CEL_SZEMELYES + "kinyeres"))
    assert data is None and sf["kert"] == []
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose=M.CEL_SZEMELYES + "valasz"))
    assert data is None and err["code"] == "szemelyes_adat" and sf["kert"] == []


def test_nem_claude_kor_szemelyes_iratot_nem_kerhet():
    r = json.loads(_run(M.hiv({}, modell="deepseek-ai/DeepSeek-V4-Pro", kor={"text": F2_ARAJANLAT})))
    assert "csak Claude-körben" in r["error"]
    # a nyilvános cikk-állítás nem Claude-körből is mehet (a kinyerés akkor is a közös kapun)
    d = json.loads(_run(M.hiv({}, modell="deepseek-ai/DeepSeek-V4-Pro", kor={"text": F9_LINK}, chat=Claude(),
                              hivo=Retegek())))
    assert d["tipus"] == "cikk" and d["szemelyes"] is False


# ══ 4. AZ ESZKÖZ: bemenet, bizalmi osztály, szándék, védett kör ══════════════════════════════════════════════════

def test_a_bemenet_a_kommandant_uzenete_a_szoveg_vagy_a_melleklet(tmp_path):
    import sqlite3
    ut = tmp_path / "u.db"
    con = sqlite3.connect(ut)
    con.execute("CREATE TABLE uploads (id INTEGER PRIMARY KEY, filename TEXT, content_text TEXT)")
    con.execute("INSERT INTO uploads VALUES (12, 'ajanlat.pdf', ?)", (F2_ARAJANLAT,))
    con.commit()
    con.close()

    def get_db():
        return sqlite3.connect(ut)
    d = json.loads(_run(M.hiv({"melleklet": 12}, modell="claude-haiku-5-5", kor={"text": "jó ár?"}, get_db=get_db,
                              chat=Claude(), hivo=Retegek())))
    assert d["tipus"] == "arajanlat" and d["szemelyes"] is True
    d = json.loads(_run(M.hiv({"szoveg": F4_HIRDETES}, modell="claude-haiku-5-5", kor={"text": "igaz ez?"},
                              chat=Claude(), hivo=Retegek())))
    assert d["tipus"] == "hirdetes"
    d = json.loads(_run(M.hiv({}, modell="claude-haiku-5-5", kor={"text": F7_KOLCSON}, chat=Claude(), hivo=Retegek())))
    assert d["tipus"] == "szerzodes"
    assert "error" in json.loads(_run(M.hiv({"melleklet": 99}, kor={"text": "x"}, get_db=get_db)))
    assert "error" in json.loads(_run(M.hiv({}, kor={"text": "na?"})))
    assert M.tartalom("merleg", json.dumps({"szemelyes": True})) and not M.tartalom("merleg", '{"szemelyes": false}')


def test_a_bizalmi_osztaly_olvas():
    assert bizalom.ESZKOZ_OSZTALY["merleg"] == "olvas" and bizalom.osztaly("merleg", {}) == "olvas"


@pytest.mark.parametrize("szoveg, kell", [
    ("Igaz ez? Az MNB ma kamatot emelt.", True), ("jó ár ez a tetőre?", True), ("Jogszerű, amit a bérbeadó kér?", True),
    ("túlárazott ez a szerelő?", True), ("Megteheti ezt a főbérlő?", True),
    ("[Melléklet #12: szamla.pdf — feltöltve]\nSzámlaszám: 1/2026. Fizetendő: 12 000 Ft. Fizetési határidő: 2026.12.01.",
     True),
    ("---------- Forwarded message ----------\nÁrajánlat: tetőfelújítás 3 450 000 Ft, az ajánlat 30 napig érvényes.",
     True),
    ("[Melléklet #13: kep.jpg — feltöltve]\nEgy kutya a réten.", False),
    ("mi a helyzet a forinttal?", False), ("írj levelet Lacinak", False), ("jó árfolyamon váltottam?", False),
])
def test_a_szandek(szoveg, kell):
    assert M.szandek(szoveg) is kell


def test_a_def_csak_claude_elsodlegessegnel(monkeypatch):
    import futar_kliens
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert M.eszkoz_definiciok() == []
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    assert M.eszkoz_definiciok()[0]["function"]["name"] == "merleg"


# ══ 5. A FELDWEBEL KÖRE: halasztva, a szándékra előtöltve, a plafon alatt ══════════════════════════════════════════

from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_tipikus_kor_nem_dragul_es_a_merleg_halasztva(kor):  # noqa: F811
    futtat, _ = kor
    p, kw = futtat(TIPIKUS["forint"])
    assert becsles(kw)["teljes"] <= TIPIKUS_PLAFON and "merleg" not in _refek(kw)
    assert {t["name"] for t in kw["tools"] if t.get("defer_loading")} >= {"merleg"}


@pytest.mark.parametrize("szoveg", [M.PROBA_KERDESEK[0]["kerdes"], "Igaz ez? Az MNB ma kamatot emelt.",
                                    "Igaz ez? https://pelda.hu/cikk", F4_HIRDETES + " Jó ár?"])
def test_a_nyilvanos_allitas_eloltoti_a_merleget_a_plafon_alatt(kor, szoveg):  # noqa: F811
    """A Mérleg kiváltja a `makro`, a `jog` és a `web_melyebb` előtöltését (mérve: velük 10 411 és 10 928 > 10 000)."""
    futtat, _ = kor
    p, kw = futtat(szoveg)
    refek = _refek(kw)
    assert "merleg" in refek and not {"makronom", "lexonomics", "web_scrape", "cegtar"} & set(refek), refek
    assert "MÉRLEG" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
    assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)


def test_merleg_nelkul_a_makro_eloltes_valtozatlan(kor):  # noqa: F811
    futtat, _ = kor
    _, kw = futtat("mennyi az alapkamat?")
    assert "makronom" in _refek(kw) and "merleg" not in _refek(kw)


from tests.test_futar import _eszkozhivas, _szoveg, feldwebel  # noqa: E402,F401


def test_a_szemelyes_irat_kore_csak_claude_es_az_eszkoz_a_kor_szoveget_kapja(feldwebel, monkeypatch):  # noqa: F811
    """A Kommandant árajánlata: a kör elejétől csak a közvetlen Anthropic-kapu (a közös kapu egy hívást sem kap); a
    `merleg` paraméter nélkül a mostani üzenetet kapja; a Mérleg két modellhívása is személyes jellel megy."""
    responder, get_db, hivasok, sor = feldwebel
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-teszt")
    r = Retegek()
    monkeypatch.setattr(M, "_valodi_hivo", r)
    kinyeres = {"choices": [{"message": {"role": "assistant", "content": json.dumps({"tipus": "arajanlat"})}}],
                "model": "claude-sonnet-5-5"}
    fogalmaz = {"choices": [{"message": {"role": "assistant", "content": json.dumps({"lenyeg": "Árajánlat."})}}],
                "model": "claude-sonnet-5-5"}
    sor["claude"] = [_eszkozhivas("merleg", {}, "claude-haiku-5-5"), kinyeres, fogalmaz,
                     _szoveg("Kész: a Mérleg válasza fent.", "claude-haiku-5-5")]
    kerdes = M.PROBA_KERDESEK[1]["kerdes"]
    assert _run(responder.respond(kerdes, "42")).startswith("Kész")
    assert hivasok["kapu"] == []                                         # a közös kapu (SF-tartalékkal) nem kapott
    assert "merleg" in json.dumps(hivasok["claude"][0]["messages"], ensure_ascii=False)   # előtöltve
    assert llm_kapu.SZEMELYES_JEL in hivasok["claude"][1]["messages"][1]["content"]        # a Mérleg kinyerése
    assert llm_kapu.SZEMELYES_JEL in hivasok["claude"][2]["messages"][1]["content"]        # a megfogalmazás
    assert ("cegtar", "cegtar_hu_search", {"query": "01-09-123456", "limit": 3}) in r.hivasok
    eszkoz_valasz = [m for m in hivasok["claude"][3]["messages"] if m.get("role") == "tool"][-1]["content"]
    assert "MÉRLEG — árajánlat" in eszkoz_valasz and "Ártár → nem tudtam ellenőrizni: az árréteg még nincs" in \
        eszkoz_valasz.replace("\\n", "\n")


# ══ 6. HÁROM IDEIGLENES PRÓBAKÉRDÉS (a Kommandant valódi kérdései jönnek a helyükre) ═══════════════════════════════

@pytest.mark.parametrize("p", M.PROBA_KERDESEK, ids=[p["tema"] for p in M.PROBA_KERDESEK])
def test_ideiglenes_probakerdes(p):
    assert p["ideiglenes"] is True and M.szandek(p["kerdes"])
    d, cl, r = _mer(p["kerdes"])
    assert (d["tipus"], d["szemelyes"]) == (p["tipus"], p["szemelyes"])
    assert {x["reteg"] for x in d["retegek"]} == {M.RETEG_NEV[k] for k in p["retegek"]}
    _szerkezet_rendben(d)
    assert all(c.startswith(M.CEL_SZEMELYES if p["szemelyes"] else M.CEL_NYILVANOS) for c in cl.celok())
