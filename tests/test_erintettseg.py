"""ÉRINTETTSÉG (erintettseg.py, Opus-prompt 15, 1. pár: jogszabályváltozás × iratok) — hálózat nélkül, SZINTETIKUS
iratokkal és a RÖGZÍTETT valódi esetekkel (probak/erintettseg/esetek_20.json), hamis Lexonomicsszal.

Az elfogadás (a prompt szerint, az 1. párra):
* találat nélkül nincs modellhívás (a nyomból mérve);
* ugyanarra az eseményre ugyanaz a horog egyszer jelez;
* minden jelzésben ott a világ-oldali forrás pontos azonosítóval ÉS a személyes oldali irat, amiből a horog jött;
* lejárt horog (lezárt szerződés, lezárt ügy) nem jelez;
* a horog kínai modell kontextusába nem kerül, SiliconFlow-ra semmi nem megy;
* a 20 esetes visszajátszás próbapadja a Kommandant ítéletével számol (ma szintetikus elvárással, kimondva).
A Kommandant valódi irataihoz, ügyeihez nem nyúl.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import bizalom
import elokeszites as E
import erintettseg as R
import llm_kapu
import nyom
import pgtar

BP = R.BP
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=BP)
MA = T0.date()
GYOKER = Path(__file__).resolve().parent.parent
ESETEK = json.loads((GYOKER / "probak/erintettseg/esetek_20.json").read_text(encoding="utf-8"))["esetek"]
IRATOK = json.loads((GYOKER / "probak/erintettseg/iratok_szintetikus.json").read_text(encoding="utf-8"))["iratok"]


def _run(c):
    return asyncio.run(c)


def eset(eid: str) -> dict:
    return copy.deepcopy(next(e for e in ESETEK if e["id"] == eid))


class Chat:
    """Hamis Claude-kapu: a válasz JSON-ja (vagy függvény a payloadból); a hívások másolatban."""

    def __init__(self, valasz=None):
        self.valasz = valasz if valasz is not None else {"itelet": "erint", "indok": "A változás a hivatkozott "
                                                                                     "rendelkezést módosítja.",
                                                         "idezet": None}
        self.hivasok = []

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, copy.deepcopy(payload)))
        v = self.valasz(payload) if callable(self.valasz) else dict(self.valasz)
        if isinstance(v, dict) and v.get("idezet") is None:       # alapból a változás szövegéből idéz
            import re
            m = re.search(r"Beillesztett szöveg: (.+)", payload["messages"][1]["content"])
            t = re.search(r"Törölt szöveg: (.+)", payload["messages"][1]["content"])
            alap = max(((m.group(1) if m else "—") + " | " + (t.group(1) if t else "—")).split(" | "), key=len)
            v["idezet"] = " ".join(alap.split()[:6])
        return ({"choices": [{"message": {"role": "assistant", "content": json.dumps(v, ensure_ascii=False)}}],
                 "model": "claude-sonnet-5-5", "koltes_usd": 0.003, "usage": {}}, None, ["anthropic"])


class Lexo(R.EsetHivo):
    """A rögzített esetek hamis Lexonomicsa — a hívások paraméterei megmaradnak (mi megy ki a világ-oldalra)."""


@pytest.fixture
def k(monkeypatch):
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.delenv("ELOKESZITES", raising=False)
    monkeypatch.delenv("BIZALOM_MOD", raising=False)
    monkeypatch.delenv("ERINTETTSEG", raising=False)
    t, kv, ut = R.MemTar(), pgtar.MemKv(), E.MemUgytar()
    monkeypatch.setattr(R, "_MEM_TAR", t)
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    return {"tar": t, "kv": kv, "ugytar": ut}


def _irat(i: dict) -> dict:
    return {"ref": i["ref"], "cim": i["cim"], "ido": i["ido"], "fajta": "feltoltes", "link": "/api/uploads/7/download"}


def _irat_be(k, *refek, most=T0):
    for i in IRATOK:
        if not refek or i["ref"] in refek:
            R.irat_horgok(_irat(i), i["szoveg"], tar_=k["tar"], kv=k["kv"], most=most)


def _kor(k, lexo, chat, most=T0, **kw):
    return _run(R.kor(None, kv=k["kv"], tar_=k["tar"], ugytar=k["ugytar"], most=most, chat=chat, hiv=lexo,
                      ugyek=False, **kw))


# ══ 1. A KULCS: jogszabály + § → a Lexonomics útja (kód) ════════════════════════════════════════════════════════

@pytest.mark.parametrize("hiv, ut, cimke, path", [
    ("Ptk. 6:163. §", "tv/2013/5", "6:163. §", "tv/2013/5/6-0163.md"),
    ("2013. évi V. törvény 6:155. §", "tv/2013/5", "6:155. §", "tv/2013/5/6-0155.md"),
    ("Mt. 66. §", "tv/2012/1", "66. §", "tv/2012/1/0066.md"),
    ("Fgytv. 17/A. §", "tv/1997/155", "17/A. §", "tv/1997/155/0017a.md"),
    ("Áfa tv. 169. §", "tv/2007/127", "169. §", "tv/2007/127/0169.md"),
    ("2012. évi I. törvény 204/A. §", "tv/2012/1", "204/A. §", "tv/2012/1/0204a.md"),
])
def test_a_kulcs_kodbol_a_lexonomics_utjara(hiv, ut, cimke, path):
    import merleg
    [j] = [x for x in merleg.jogszabalyok(hiv) if x["szakasz"]]
    kd = R.kulcs_adat(j)
    assert [x.kulcs_adat["kulcs"] for x in R.jeloltek_szovegbol(hiv)[0]] == [f"{ut}|{cimke}"]
    assert R.jeloltek_szovegbol(hiv)[1] == []
    assert (kd["act_path"], kd["cimke"], kd["provision_path"], kd["kulcs"]) == (ut, cimke, path, f"{ut}|{cimke}")


def test_rendelet_nem_figyelheto_es_kimondja_az_ismeretlen_rovidites_kimarad():
    import merleg
    [j] = merleg.jogszabalyok("45/2014. (II. 26.) Korm. rendelet 20. §")
    kd = R.kulcs_adat(j)
    assert kd["fajta"] == "rendelet" and R.fedes(kd)[0] == "nincs" and "rendelet nincs" in R.fedes(kd)[1]
    assert R.kulcs_adat({"hivatkozas": "Xyz tv. 5. §", "fajta": "torveny", "szakasz": "5"}) is None
    assert R.fedes(R.kulcs_adat(merleg.jogszabalyok("Mt. 66. §")[0]))[0] == "law_events"
    assert R.fedes(R.kulcs_adat(merleg.jogszabalyok("Ptk. 6:155. §")[0]))[0] == "provision"
    assert R.romai("CXXVII") == 127 and R.romai("CLV") == 155 and R.romai("abc") is None


def test_a_szoveg_horgai_kodbol_idezettel_a_tag_hivatkozas_kimarad():
    j, kimaradt = R.jeloltek_szovegbol("A felek az 1997. évi CLV. törvény rendelkezéseit alkalmazzák. Késedelem "
                                       "esetén a Ptk. 6:155. § szerinti kamat jár.")
    assert [x.kulcs_adat["hivatkozas"] for x in j] == ["Ptk. 6:155. §"] and j[0].modszer == "kod"
    assert "Ptk. 6:155. §" in j[0].idezet and "kamat jár" in j[0].kornyezet
    assert kimaradt and "túl tág" in kimaradt[0]["ok"]


def test_hivatkozas_nelkuli_szerzodes_a_tipusa_szerinti_alapszabaly_kimondva():
    i = next(x for x in IRATOK if x["ref"] == "szint:S10")
    assert R.jeloltek_szovegbol(i["szoveg"])[0] == []
    [j] = R.alap_jeloltek(i["szoveg"])
    assert j.kulcs_adat["hivatkozas"] == "Ptk. 6:331. §" and j.modszer == "alap" and "az irat nem hivatkozza" in j.ok
    assert R.alap_jeloltek("Kérem a hiba kijavítását.") == []         # nem szerződés: nincs alapszabály


# ══ 2. MEDDIG ÉL A HOROG ══════════════════════════════════════════════════════════════════════════════════════════

def test_az_irat_kelte_es_a_szerzodes_vege_a_fizetesi_hatarido_nem_veg():
    tol, ig, _ = R.ervenyesseg("BÉRLET\nA szerződés 2028. június 30-ig hatályos.\nKelt: Budapest, 2025. március 2.",
                               {"ido": "2025-04-01"}, ma=MA)
    assert (tol, ig) == ("2025-03-02", "2028-06-30")
    tol, ig, ok = R.ervenyesseg("A bérleti díj fizetési határideje 2027. január 5-ig.\nKelt: 2026.10.01.", {}, ma=MA)
    assert (tol, ig) == ("2026-10-01", "") and "nyitott" in ok
    tol, ig, _ = R.ervenyesseg("Nincs dátum.", {"ido": "Mon, 30 Nov 2026 09:12:00 +0100"}, ma=MA)
    assert tol == "2026-11-30"


def test_az_irat_horgai_forrassal_es_elettartammal_ujrafuttatva_nincs_masodik(k):
    _irat_be(k, "szint:S02")
    hs = k["tar"].horgok()
    assert sorted(h.kulcs_adat["hivatkozas"] for h in hs) == ["Mt. 46. §", "Mt. 64. §", "Mt. 66. §"]
    h = hs[0]
    assert h.forras["fajta"] == "irat" and h.forras_ref == "szint:S02" and h.forras["cim"].startswith("Munkaszerződés")
    assert h.ervenyes_tol == "2021-02-01" and h.ervenyes_ig == "" and h.fedes == "law_events" and h.allapot == "el"
    assert "Mt. 46. §" in hs[0].forras["idezet"] or "Mt. 46. §" in hs[0].forras["kornyezet"]
    _irat_be(k, "szint:S02")
    assert len(k["tar"].horgok()) == 3                                         # ugyanaz az irat: nincs második horog


def test_a_lejart_szerzodes_horga_mar_szuleteskor_lejart(k):
    _irat_be(k, "szint:S06")
    [h] = k["tar"].horgok()
    assert h.ervenyes_ig == "2017-12-31" and h.allapot == "lejart" and "elmúlt" in h.lezaras_ok


def test_kod_nelkuli_jogi_iratot_a_modell_sorba_teszi_csak_a_hivatkozasat(k):
    o = R.irat_horgok({"ref": "feltoltes:9", "cim": "levél.pdf"}, "A Polgári Törvénykönyv hatodik könyvének 155. "
                      "szakasza szerint kamat jár.", tar_=k["tar"], kv=k["kv"], most=T0)
    assert o["modell_sor"] and k["tar"].horgok() == []
    [sor] = k["kv"].olvas(R.KV_KINYERES)["iratok"]
    assert sor["ref"] == "feltoltes:9" and "szoveg" not in sor


def test_a_modell_kinyerese_szo_szerinti_idezettel_es_a_kod_ujraolvasasaval():
    szoveg = "A Polgári Törvénykönyv hatodik könyvének 155. szakasza szerint kamat jár."
    ki, kiesett = R.modell_eredmeny(json.dumps({"hivatkozasok": [
        {"hivatkozas": "Ptk. 6:155. §", "idezet": "hatodik könyvének 155. szakasza szerint kamat jár"},
        {"hivatkozas": "Ptk. 6:999. §", "idezet": "ez nincs az iratban sehol"},
        {"hivatkozas": "valami törvény", "idezet": "A Polgári Törvénykönyv hatodik"}]}), szoveg)
    assert [x.kulcs_adat["hivatkozas"] for x in ki] == ["Ptk. 6:155. §"] and ki[0].modszer == "modell"
    assert {x["ok"] for x in kiesett} == {"a modell idézete nincs az iratban",
                                          "a hivatkozást a kód nem tudja egy §-ra olvasni"}


def test_a_kinyeres_modellhivasa_szemelyes_jellel_a_sajat_celon(k):
    chat = Chat({"hivatkozasok": []})
    szamla = E.KeretSzamla(E.HaviKeret(kv=k["kv"]))
    _run(R.modell_kinyer("A Ptk. hatodik könyve…", "x.pdf", szamla=szamla, chat=chat))
    cel, p = chat.hivasok[0]
    assert cel == R.CEL_KINYERES and llm_kapu.SZEMELYES_JEL in p["messages"][1]["content"]
    assert "<irat " in p["messages"][1]["content"] and llm_kapu.szint_valaszt(p, cel) == ("kozep", "erintettseg")


# ══ 3. A FIGYELŐ: kulcsonként, változásjelzővel ══════════════════════════════════════════════════════════════════

def test_talalat_nelkul_nincs_modellhivas_a_nyombol_merve(k):
    _irat_be(k, "szint:S10", "szint:S09")             # Ptk. 6:331 (alap) és egy rendelet — egyik sem változott
    chat, lexo = Chat(), Lexo(ESETEK)
    o = _kor(k, lexo, chat)
    assert o["uj_talalat"] == 0 and chat.hivasok == []
    assert [n for n in nyom.nyomtar().listaz() if n.cel.startswith("erintettseg/")] == []
    m = R.meres(tar_=k["tar"], ugytar=k["ugytar"], most=T0.timestamp())
    assert m["korok"] == 0 and m["utolso_ora_hivasok"] == 0
    # a rendelet-horog figyelhetetlen, és a világ-oldalra sem megy
    assert all(p.get("path") != "" for _, p in lexo.hivasok)
    assert next(h for h in k["tar"].horgok() if h.kulcs_adat["fajta"] == "rendelet").fedes == "nincs"


def test_valtozasjelzo_friss_kurzornal_nincs_hivas_valtozatlan_vilagnal_nincs_illesztes(k):
    _irat_be(k, "szint:S12")                          # Mt. 55. § (law_events) és Mt. 66. §
    lexo, chat = Lexo(ESETEK), Chat()
    _kor(k, lexo, chat)
    n1 = len(lexo.hivasok)
    assert n1 >= 1 and [x[0] for x in lexo.hivasok].count("law_events") == 1
    _kor(k, lexo, chat, most=T0 + timedelta(hours=1))                     # friss kurzor: semmi nem megy ki
    assert len(lexo.hivasok) == n1
    m = len(chat.hivasok)
    o = _kor(k, lexo, chat, most=T0 + timedelta(hours=7))                 # lejárt kurzor, de a világ nem változott
    assert o["vilag"]["kulcsok"]["tv/2012/1"] == "valtozatlan" and o["uj_talalat"] == 0 and len(chat.hivasok) == m


def test_ugyanarra_az_esemenyre_ugyanaz_a_horog_egyszer_jelez(k):
    _irat_be(k, "szint:S03")
    lexo, chat = Lexo([eset("E04")]), Chat()
    o1 = _kor(k, lexo, chat)
    assert o1["uj_talalat"] == 1 and len(chat.hivasok) == 1
    k["kv"].torol(R.KV_KURZOR + "p:tv/2013/5/6-0216.md")                  # a kurzor elveszett: újra kérdez
    o2 = _kor(k, lexo, chat, most=T0 + timedelta(hours=8))
    assert o2["uj_talalat"] == 0 and len(chat.hivasok) == 1               # a találat egyedi (horog, esemény)
    assert len(k["tar"].talalatok()) == 1 and len(k["ugytar"].lista()) == 1
    u = k["ugytar"].lista()[0]
    assert u.ertesites.get("arnyek_db") == 1                              # árnyékban egyszer „szólt volna”


def test_a_csak_szokoz_valtozas_nem_esemeny(k):
    _irat_be(k, "szint:S03")
    lexo = Lexo([eset("E04")])
    eredeti = lexo.__call__

    async def hiv(sz, eszkoz, p):
        if eszkoz == "diff":
            return json.dumps({"identical": False, "whitespace_only": True, "changed_words": 0, "ops": []})
        return await eredeti(sz, eszkoz, p)
    o = _kor(k, hiv, Chat())
    assert o["esemenyek"] == 0 and o["uj_talalat"] == 0


def test_a_law_events_csonka_valaszat_kettevagja_a_friss_sor_nem_veszik_el(k, monkeypatch):
    _irat_be(k, "szint:S12")
    hivasok = []

    # 450 sor 2024-03 és 2026-10 között (a Lexonomics a régebbit adja előbb, `limit` sorig) — köztük az 55. § változása
    kezd = datetime(2024, 3, 10).date()
    sorok = [{"in_force_date": (kezd + timedelta(days=2 * i)).isoformat(), "act_path": "tv/2012/1",
              "provision_path": f"tv/2012/1/{i + 300:04d}.md", "provision": f"{i + 300}. §", "change_type": "changed",
              "change_size": 3, "source_url": "https://njt"} for i in range(450)]
    sorok.append({"in_force_date": "2026-10-01", "act_path": "tv/2012/1", "provision_path": "tv/2012/1/0055.md",
                  "provision": "55. §", "change_type": "changed", "change_size": 51, "source_url": "https://njt"})

    async def hiv(sz, eszkoz, p):
        if eszkoz != "law_events":
            return json.dumps({"ops": [{"op": "ins", "text": "új szöveg a mentesülésről"}], "changed_words": 4})
        hivasok.append(p.get("period"))
        tol, _, ig = p["period"].partition("..")
        bent = sorted((s for s in sorok if tol <= s["in_force_date"] <= ig), key=lambda s: s["in_force_date"])
        return json.dumps({"status": "ok", "records": bent[:p["limit"]], "truncated": len(bent) > p["limit"],
                           "coverage": {"record_to": "2026-11-29"}})
    o = _kor(k, hiv, Chat())
    assert o["uj_talalat"] == 1 and len(hivasok) >= 3 and o["vilag"]["kulcsok"]["tv/2012/1"] == "ok"
    monkeypatch.setattr(R, "HIVAS_MAX_AKTUS", 2)                          # kifogyó keret: a régebbi sorok számítanak
    k["kv"].torol(R.KV_KURZOR + "le:tv/2012/1")
    o = _kor(k, hiv, Chat(), most=T0 + timedelta(hours=7))
    assert o["vilag"]["kulcsok"]["tv/2012/1"].startswith("részben") and not k["kv"].olvas(R.KV_KURZOR + "le:tv/2012/1")


def test_a_lexonomics_csak_a_kulcsot_kapja_az_iratot_soha(k):
    _irat_be(k)
    lexo = Lexo(ESETEK)
    _kor(k, lexo, Chat())
    kimenet = json.dumps([p for _, p in lexo.hivasok], ensure_ascii=False)
    assert set().union(*(p.keys() for _, p in lexo.hivasok)) <= {"act", "period", "level", "limit", "path", "max_chars",
                                                                 "date_a", "date_b"}
    for i in IRATOK:
        assert i["cim"] not in kimenet and i["ref"] not in kimenet


# ══ 4. LEJÁRT HOROG NEM JELEZ ═════════════════════════════════════════════════════════════════════════════════════

def test_lejart_szerzodes_nem_jelez(k):
    _irat_be(k, "szint:S06")                          # Ptk. 6:155, a szerződés 2017-ben lejárt; az eset 2016-os
    o = _kor(k, Lexo([eset("E01")]), Chat())
    assert o["uj_talalat"] == 0 and k["ugytar"].lista() == []


def test_az_irat_kelte_elotti_valtozas_nem_jelez(k):
    _irat_be(k, "szint:S12")                          # 2024-es munkaszerződés; az Mt. 66. § 2020-ban változott
    o = _kor(k, Lexo([eset("E12")]), Chat())
    assert o["uj_talalat"] == 0


def test_lezart_ugy_horga_lejar_es_nem_jelez(k, monkeypatch):
    import ugy as ugy_mod
    import ugyvivo
    monkeypatch.setattr(ugyvivo, "_DEPS", {"kv": k["kv"]})
    uid = "v1abc"
    k["kv"].ir(ugyvivo.KV_AKTA + uid, {"uid": uid, "n": 1, "allapot": "ugy", "terv": {
        "cim": "Hibás mosógép", "tenyallas": "A webáruház nem válaszolt.", "cel": "csere"},
        "jogi": {"valasz_hatarido": {"allapot": "ok", "keres": "Fgytv. 17/A. §", "hivatkozas": "Fgytv. 17/A. §",
                                     "mit": "a vállalkozás válaszadási határideje", "idezet": "harminc napon belül"},
                 "kulso_forum": {"allapot": "ures", "keres": "Fgytv. 18. §"}}})
    k["kv"].ir(ugyvivo.KV_LISTA, [uid])
    u = ugy_mod.Ugy(cim="Hibás mosógép", megbizo="M", fel="Webshop Kft.", cel="csere", engedely="igen",
                    nyitva=datetime(2025, 3, 1, tzinfo=BP).timestamp(), id=uid)
    ugy_mod.Ugytar(k["kv"]).ment(u)
    o = R.ugy_horgok(tar_=k["tar"], most=T0, kv=k["kv"])
    [h] = k["tar"].horgok()
    assert o["uj"] == 1 and h.kulcs_adat["hivatkozas"] == "Fgytv. 17/A. §" and h.forras["fajta"] == "ugy"
    assert h.forras_ref == f"ugy:{uid}" and h.forras["cim"].startswith("#V1") and h.ervenyes_tol == "2025-03-01"
    assert R.ugy_horgok(tar_=k["tar"], most=T0, kv=k["kv"])["ugyek"] == 0   # változatlan ügy: nem nyúl hozzá
    u.allapot = "lezarva"
    ugy_mod.Ugytar(k["kv"]).ment(u)
    R.ugy_horgok(tar_=k["tar"], most=T0, kv=k["kv"])
    assert k["tar"].horog(h.id).allapot == "lejart" and "lezárult" in k["tar"].horog(h.id).lezaras_ok
    o = _kor(k, Lexo([eset("E15")]), Chat())
    assert o["uj_talalat"] == 0


def test_a_kommandant_lezarta_a_horgot_nem_jelez(k):
    _irat_be(k, "szint:S03")
    [h] = k["tar"].horgok()
    assert R.szobeli(f"#K{h.id} lezárva", tar_=k["tar"], kv=k["kv"], most=T0).startswith("Rendben")
    assert _kor(k, Lexo([eset("E04")]), Chat())["uj_talalat"] == 0


# ══ 5. MEGÍTÉLÉS ÉS JELZÉS ════════════════════════════════════════════════════════════════════════════════════════

def test_a_jelzes_forrassal_es_irattal_mi_tortent_mit_erint_mit_keszitettem_elo(k):
    _irat_be(k, "szint:S03")
    chat = Chat()
    _kor(k, Lexo([eset("E04")]), chat)
    [u] = k["ugytar"].lista()
    e = eset("E04")
    assert u.forras == "erintettseg" and u.fajta == "jogvaltozas" and u.kulcs == "erint:szint:S03|tv/2013/5@2025-01-15"
    # világ-oldal: pontos azonosító (aktus, §, nap, NJT-link, a Lexonomics eszköze és útja)
    assert e["source_url"] in u.tervezet and "tv/2013/5/6-0216.md" in u.tervezet and "`provision`" in u.tervezet
    assert "6:216. §" in u.tervezet and "2025-01-15" in u.tervezet
    # személyes oldal: az irat, amiből a horog jött
    assert "Adásvételi szerződés tulajdonjog-fenntartással" in u.tervezet and "szint:S03" in u.tervezet
    assert {b["id"][:2] for b in u.bizonyitek} == {"W:", "I:"}
    assert u.tervezet.index("## Mi történt") < u.tervezet.index("## Mit érint nálad") < u.tervezet.index(
        "## Mit készítettem elő")
    assert "nem jogi értelmezés" in u.tervezet and "NJT" in u.megallapitas and "iratodat" in u.megallapitas
    [t] = k["tar"].talalatok()
    assert t.ugy_kulcs == u.kulcs and t.itelet == "erint" and t.idezet and t.kor_id == u.kor_id


def test_a_nem_erint_csend_de_a_talalat_megmarad(k):
    _irat_be(k, "szint:S03")
    _kor(k, Lexo([eset("E04")]), Chat({"itelet": "nem_erint", "indok": "Csak formai a változás.", "idezet": None}))
    [t] = k["tar"].talalatok()
    assert t.itelet == "nem_erint" and t.allapot == "megitelve" and k["ugytar"].lista() == []


def test_a_bizonytalan_nem_csorog_csak_a_kabinban_gyulik(k):
    _irat_be(k, "szint:S03")
    _kor(k, Lexo([eset("E04")]), Chat({"itelet": "bizonytalan", "indok": "Nem dönthető el.", "idezet": None}))
    [u] = k["ugytar"].lista()
    assert not u.ertesit_kert and not u.surgos and not u.ertesites.get("arnyek_ids") and u.teendo is None
    assert "talán" in u.megallapitas


def test_kitalalt_idezettel_az_erint_bizonytalanra_valt(k):
    _irat_be(k, "szint:S03")
    _kor(k, Lexo([eset("E04")]), Chat({"itelet": "erint", "indok": "Érinti.", "idezet": "ilyen szöveg nincs benne"}))
    [t] = k["tar"].talalatok()
    assert t.itelet == "bizonytalan" and "nincs a változás szövegében" in t.itelet_ok and t.idezet == ""


def test_kikerult_paragrafus_szabaly_dont_nem_modell(k):
    _irat_be(k, "szint:S14")
    chat = Chat()
    _kor(k, Lexo([eset("E14")]), chat)
    [t] = k["tar"].talalatok()
    assert t.itelet == "erint" and t.itelet_modszer == "szabaly" and chat.hivasok == []
    assert t.idezet.startswith("(1) A munkáltató utasítási joga")


def test_jovobeli_hatalybalepes_naptar_teendo_a_kapun_arnyekban_csak_itelet(k, get_db):
    e = eset("E04")
    e["in_force_date"], e["elozo_allapot"] = "2027-01-01", "2014-03-15"
    _irat_be(k, "szint:S03")
    _run(R.kor(None, kv=k["kv"], tar_=k["tar"], ugytar=k["ugytar"], most=T0, chat=Chat(), hiv=Lexo([e]), ugyek=False,
               get_db=get_db))
    [u] = k["ugytar"].lista()
    assert u.teendo["muvelet"] == "create_calendar_event" and u.teendo["args"]["start"] == "2027-01-01"
    assert u.teendo["itelet"]["arnyek"] and u.hatarido.startswith("2027-01-01") and not u.surgos
    c = get_db()
    assert c.execute("SELECT COUNT(*) FROM action_drafts").fetchone()[0] == 0  # magától semmi nem megy ki
    c.close()


def test_arnyekban_nem_ertesit_elesben_egyszer_szol_csendes_oraban_var(k, monkeypatch):
    _irat_be(k, "szint:S03")
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
        return "telegram"
    _kor(k, Lexo([eset("E04")]), Chat(), ertesit=ertesit)
    assert kuldott == []                                                  # árnyék (ELOKESZITES alapból): csak a kabin
    monkeypatch.setenv("ELOKESZITES", "el")
    k2 = {"tar": R.MemTar(), "kv": pgtar.MemKv(), "ugytar": E.MemUgytar()}
    _irat_be(k2, "szint:S03")
    ejjel = datetime(2026, 11, 30, 3, 0, tzinfo=BP)
    _kor(k2, Lexo([eset("E04")]), Chat(), most=ejjel, ertesit=ertesit)
    assert kuldott == [] and k2["ugytar"].lista()[0].ertesites.get("var")  # csendes óra: vár
    _run(E.ertesit_ha_kell(k2["ugytar"].lista()[0].kulcs, tar=k2["ugytar"], kv=k2["kv"],
                           most=datetime(2026, 11, 30, 7, 0, tzinfo=BP), ertesit=ertesit))
    _run(E.ertesit_ha_kell(k2["ugytar"].lista()[0].kulcs, tar=k2["ugytar"], kv=k2["kv"],
                           most=datetime(2026, 11, 30, 8, 0, tzinfo=BP), ertesit=ertesit))
    assert len(kuldott) == 1 and "ÉRINTETTSÉG" not in kuldott[0] and "6:216" in kuldott[0]


# ══ 6. SZEMÉLYES ADAT: csak Claude, SiliconFlow-ra semmi; a horog kínai modell kontextusába nem kerül ═════════════

def test_a_megiteles_szemelyes_jellel_a_sajat_celon_adatblokkban(k):
    _irat_be(k, "szint:S03")
    chat = Chat()
    _kor(k, Lexo([eset("E04")]), chat)
    [(cel, p)] = chat.hivasok
    tartalom = p["messages"][1]["content"]
    assert cel == R.CEL_MEGITELES and llm_kapu.SZEMELYES_JEL in tartalom and llm_kapu.szemelyes(p, cel)
    assert "erintettseg/" in llm_kapu.SZEMELYES_CELOK and "<valtozas " in tartalom and "<irat " in tartalom
    assert llm_kapu.szint_valaszt(p, cel) == ("kozep", "erintettseg")
    [n] = [n for n in nyom.nyomtar().listaz() if n.cel == R.CEL_MEGITELES]
    assert n.csak_claude and "erintettseg" in n.jelek


from tests.test_csonkolas_letra import sf  # noqa: E402,F401 — a hamis SiliconFlow (a kérések másolatban)


def test_az_erintettseg_celja_anthropic_hibanal_sem_esik_siliconflowra(sf, monkeypatch):  # noqa: F811
    import server

    async def bukik(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    p = {"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 400,
         "messages": [{"role": "user", "content": "Ptk. 6:216. § — Adásvételi szerződés (szint:S03)"}]}
    for cel in (R.CEL_MEGITELES, R.CEL_KINYERES):
        data, err, _ = _run(server.sf_chat(p, purpose=cel))
        assert data is None and sf["kert"] == []                          # a SiliconFlow egy kérést sem kapott
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose=R.CEL_MEGITELES))
    assert data is None and err["code"] == "szemelyes_adat" and sf["kert"] == []


def test_anthropic_nelkul_nincs_modellhivas_a_talalat_var(k, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    _irat_be(k, "szint:S03")
    chat = Chat()
    o = _kor(k, Lexo([eset("E04")]), chat)
    assert chat.hivasok == [] and "SiliconFlow-ra nem váltok" in o["var"]
    assert [t.allapot for t in k["tar"].talalatok()] == ["uj"]            # a következő kör megítéli


@pytest.mark.parametrize("modell", ["deepseek-ai/DeepSeek-V4-Pro", "moonshotai/Kimi-K2.7", "zai-org/GLM-5", ""])
def test_kinai_modell_a_horgot_soha_nem_kapja(k, modell):
    _irat_be(k, "szint:S03")
    s = R.eszkoz({"muvelet": "lista"}, modell=modell, tar_=k["tar"])
    assert json.loads(s)["error"].startswith(R.CSAK_CLAUDE) and "6:216" not in s and "Adásvételi" not in s
    s = R.eszkoz({"muvelet": "lista"}, modell="claude-sonnet-5-5", tar_=k["tar"])
    assert R.tartalom(R.ESZKOZ, s) and "6:216" in s and "Adásvételi" in s


def test_a_szobeli_valasz_az_elozmenybe_csak_claude_jellel_a_messages_tablaba_nem_ir(k, get_db, monkeypatch):
    import feldwebel
    import futar_kliens
    from feldwebel import BridgeContext
    from feldwebel.history import ensure_history_table
    ensure_history_table(get_db)
    push = []

    async def p(s, *a, **kw):
        push.append(s)
    monkeypatch.setattr(feldwebel, "_ctx", BridgeContext(telegram_push=p, get_db=get_db))
    monkeypatch.setattr("feldwebel.history.get_db", get_db, raising=False)
    hely = []
    monkeypatch.setattr("feldwebel.history.add_message", lambda *a: hely.append(a))
    v = _run(R.szobeli_kezel(feldwebel._ctx, "figyeld a Ptk. 6:163-at", "42"))
    assert v.startswith("Rendben.") and "6:163. §" in v and push
    assert hely[-1][3].endswith(futar_kliens.CLAUDE_CSAK_JEL) and futar_kliens.vedett_elozmeny(hely[-1][3])
    c = get_db()
    assert c.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0  # a horog a messages-táblába nem kerül
    c.close()
    assert _run(R.szobeli_kezel(feldwebel._ctx, "mi a helyzet a piacokon?", "42")) is None


# ══ 7. A MEGBÍZÓ SZAVA (LLM nélkül) ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg, muv", [
    ("figyeld a Ptk. 6:163-at", "figyeld"), ("Figyeld az Mt. 66-ot is", "figyeld"),
    ("ne figyeld a Ptk. 6:163-at", "ne_figyeld"), ("#K3 lezárva", "lezar"), ("#K3 nem kell", "lezar"),
    ("#K3", "mutasd"), ("figyeld a piacot", None), ("mi a helyzet?", None)])
def test_szobeli_ertelmezes(szoveg, muv):
    e = R.szobeli_ertelmez(szoveg)
    assert (e[0] if e else None) == muv


def test_szobeli_figyelés_es_leallitas(k):
    v = R.szobeli("figyeld a Ptk. 6:163-at és az Mt. 66-ot", tar_=k["tar"], kv=k["kv"], most=T0)
    hs = k["tar"].horgok()
    assert {h.kulcs_adat["hivatkozas"] for h in hs} == {"Ptk. 6:163. §", "Mt. 66. §"} and "figyelem" in v
    assert all(h.modszer == "kommandant" and h.forras["fajta"] == "szobeli" and h.ervenyes_tol == MA.isoformat()
               for h in hs)
    v = R.szobeli("ne figyeld a Ptk. 6:163-at", tar_=k["tar"], kv=k["kv"], most=T0)
    assert "leállítottam (1)" in v
    assert {h.kulcs_adat["hivatkozas"] for h in k["tar"].horgok(allapot="el")} == {"Mt. 66. §"}
    R.szobeli("figyeld a Ptk. 6:163-at", tar_=k["tar"], kv=k["kv"], most=T0)       # újra figyelteti
    assert len(k["tar"].horgok(allapot="el")) == 2
    v = R.szobeli("figyeld a 45/2014. (II. 26.) Korm. rendelet 20. §-át", tar_=k["tar"], kv=k["kv"], most=T0)
    assert "rendelet nincs" in v


# ══ 8. VISSZAMÉRÉS ═════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kommandant_jele_a_megiteles_koren_es_a_par_merese(k):
    _irat_be(k)
    _kor(k, Lexo(ESETEK), Chat())
    _kor(k, Lexo(ESETEK), Chat(), most=T0 + timedelta(minutes=5))
    ugyek = [u for u in k["ugytar"].lista() if u.forras == R.UGY_FORRAS]
    assert len(ugyek) >= 10
    E.dont(ugyek[0].id, "megnyit", tar=k["ugytar"], kv=k["kv"])
    for u in ugyek[1:10]:
        E.dont(u.id, "elvet", tar=k["ugytar"], kv=k["kv"])
    n = next(x for x in nyom.nyomtar().listaz() if x.kor_id == ugyek[1].kor_id)
    assert n.visszajelzes == -1.0                                          # az elvetés a megítélés körére ment
    m = R.meres(tar_=k["tar"], ugytar=k["ugytar"], most=T0.timestamp())
    p = m["parok"]["jogszabalyhely×lexonomics"]
    assert p["talalat"] == 16 and p["jelzes"] == len(ugyek) and p["megnyitott"] == 1 and p["elvetett"] == 9
    assert p["zaj"] and "küszöböt" in p["javaslat"] and m["korok"] >= 15        # a nyomból: a megítélés körei


def test_a_kuszob_a_kis_valtozast_kiszuri(k):
    _irat_be(k, "szint:S12")
    k["kv"].ir(R.KV_BEALLITAS, {"kuszob": {"jogszabalyhely×lexonomics": 60}})
    o = _kor(k, Lexo([eset("E09")]), Chat())                              # az Mt. 55. § változása 51 szó
    assert o["esemenyek"] == 1 and o["uj_talalat"] == 0


# ══ 9. A PRÓBAPAD: a 20 valódi eset visszajátszása ═══════════════════════════════════════════════════════════════

def test_a_20_eset_valodi_azonositokkal():
    assert len(ESETEK) == 20 and len({e["id"] for e in ESETEK}) == 20
    for e in ESETEK:
        assert e["source_url"].startswith("https://njt.jog.gov.hu/jogszabaly/") and len(e["korpusz_commit"]) == 40
        assert e["provision_path"].startswith(e["act_path"] + "/") and e["change_size"] > 0
        assert e["fedes"] == ("law_events" if e["act_path"] in R.LAW_EVENTS_AKTUSOK else "provision")


def _biro():
    from probak import erintettseg_visszajatszas as V
    return V.szabaly_biro


def test_visszajatszas_szintetikus_iratokon_kimondva(k):
    r = _run(R.visszajatszas(ESETEK, IRATOK, chat=_biro(), most=T0))
    assert r["szintetikus"] and "SZINTETIKUS" in r["minosites"] and "NEM a Kommandant" in r["minosites"]
    assert (r["erintett_elvart"], r["megtalalt"], r["teves_riasztas"], r["kimaradt"]) == (16, 16, 0, [])
    assert r["korok"][1]["hivasok"] == 0                                   # a 2. kör: friss kurzor, nincs hívás
    for k_ in ("szint:S06|E01", "szint:S02|E12", "szint:S04|E16", "szint:S17|E08"):
        assert k_ not in r["talalatok"]                                    # lejárt / a kelte előtti: nem jelez


def test_visszajatszas_a_kommandant_iteletevel_szamol(k):
    itelet = {"szint:S01|E01": False, "szint:S03|E04": True, "szint:S12|E09": True, "szint:S02|E12": True}
    r = _run(R.visszajatszas(ESETEK, IRATOK, chat=_biro(), most=T0, itelet=itelet))
    assert not r["szintetikus"] and r["minosites"] == "a Kommandant minősítése"
    assert r["erintett_elvart"] == 3 and r["megtalalt"] == 2 and r["kimaradt"] == ["szint:S02|E12"]
    assert r["teves_riasztas"] == len(r["talalatok"]) - 2 and "szint:S01|E01" in r["teves"]


def test_a_minta_a_minositendo_parokat_adja():
    from probak import erintettseg_visszajatszas as V
    r = _run(R.visszajatszas(ESETEK, IRATOK, chat=V.szabaly_biro, most=T0))
    m = V.minta_par(ESETEK, IRATOK, r)
    assert "szint:S02|E12" in m["itelet"] and "szint:S01|E01" in m["itelet"] and set(m["itelet"].values()) == {None}


# ══ 10. A FELDWEBEL ESZKÖZE ÉS A BEKÖTÉS ═════════════════════════════════════════════════════════════════════════

def test_az_eszkoz_rejtett_kategoriaban_csak_claude_nal_es_a_kapu_osztalya(monkeypatch):
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.REJTETT_KATEGORIAK["erintettseg"]["eszkozok"] == ("erintettseg",)
    assert "erintettseg" not in eszkoz_ut.KATEGORIAK                       # a karcsú plafon nem nő
    import futar_kliens
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: False)
    assert R.eszkoz_definiciok() == []
    monkeypatch.setattr(futar_kliens, "claude_elerheto", lambda: True)
    assert R.eszkoz_definiciok()[0]["function"]["name"] == "erintettseg"
    assert bizalom.osztaly("erintettseg", {"muvelet": "lista"}) == "olvas"
    assert bizalom.osztaly("erintettseg", {"muvelet": "figyeld"}) == "tervezet"
    assert R.szandek("Mi érint engem a jogszabályváltozásokból?") and R.szandek("#K12 mutasd")
    assert not R.szandek("mi a helyzet a forinttal?")


def test_a_figyeles_eszkozzel_csak_a_kommandant_koreben(k):
    s = R.eszkoz({"muvelet": "figyeld", "hivatkozas": "Ptk. 6:163. §"}, modell="claude-sonnet-5-5",
                 kor={"hatter": True}, tar_=k["tar"])
    assert "háttérkör nem" in json.loads(s)["error"] and k["tar"].horgok() == []
    s = R.eszkoz({"muvelet": "figyeld", "hivatkozas": "Ptk. 6:163. §"}, modell="claude-sonnet-5-5",
                 kor={"chat_id": "42"}, tar_=k["tar"])
    assert json.loads(s)["status"] == "ok" and len(k["tar"].horgok()) == 1


def test_az_elokeszito_kore_hivja_az_erintettseget(monkeypatch):
    hivott = []

    async def kor(forras, **kw):
        hivott.append(kw)
        return {"ok": True}
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(R, "kor", kor)
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)

    class F:
        pass
    o = _run(E.kor(forras=F(), most=T0, kv=pgtar.MemKv(), tar=E.MemUgytar(), chat=Chat()))
    assert o["erintettseg"] == {"ok": True} and hivott and "ugytar" in hivott[0]


def test_az_irattar_feldolgozasa_horgot_ment(k, monkeypatch):
    import irattar as I
    from types import SimpleNamespace
    monkeypatch.setattr(I, "_MEM_TAR", I.MemTar())

    class Ir:
        async def feltoltes_szoveg(self, fid):
            return next(i for i in IRATOK if i["ref"] == "szint:S03")["szoveg"]
    I.sorba(k["kv"], [{"ref": "feltoltes:3", "verzio": "1", "fajta": "feltoltes", "id": 3, "cim": "adasvetel.pdf",
                       "ido": "2023-09-12", "link": "/x"}])
    _run(I.feldolgoz(SimpleNamespace(iratok=Ir()), kv=k["kv"], tar_=I.MemTar(), chat=Chat(), most=T0))
    [h] = R._MEM_TAR.horgok()
    assert h.forras_ref == "feltoltes:3" and h.kulcs_adat["hivatkozas"] == "Ptk. 6:216. §"
    assert k["kv"].olvas(I.KV_IRATOK)["iratok"][0]["horgok"] == 1


def test_kabin_allapot(k):
    _irat_be(k, "szint:S03", "szint:S09")
    _kor(k, Lexo([eset("E04")]), Chat())
    a = R.kabin_allapot(tar_=k["tar"], kv=k["kv"], ugytar=k["ugytar"])
    assert a["elo"] == 2 and a["nem_figyelheto"] == 1 and not a["tartos"] and a["mod"] == "arnyek"
    assert {x["fajta"] for x in a["illesztok"]} == set(R.FAJTAK) and a["illesztok"][0]["reteg"] == "lexonomics"
    assert a["talalatok"][0]["itelet"] == "erint" and a["horgok"][0]["forras"]["ref"].startswith("szint:")


# ══ 11. POSTGRES (eldobható konténeren: ERINTETTSEG_TESZT_DSN) ═══════════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("ERINTETTSEG_TESZT_DSN"), reason="ERINTETTSEG_TESZT_DSN nincs (eldobható PG)")
def test_postgres_horog_es_talalat_egyedi_es_a_teljes_kor(monkeypatch):
    dsn = os.environ["ERINTETTSEG_TESZT_DSN"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.delenv("ELOKESZITES", raising=False)
    with pgtar.kapcsolat(dsn) as kp:
        pgtar.sema(kp, "erintettseg", R.SEMA)
        kp.execute("DELETE FROM horog")
        kp.execute("DELETE FROM erintettseg_talalat")
    t = R.PgTar(dsn)
    kv = pgtar.PgKv(dsn)
    for kulcs in [x for x in ("erintettseg_kurzor:p:tv/2013/5/6-0216.md", R.KV_KINYERES, R.KV_IRATOK)]:
        kv.torol(kulcs)
    i = next(x for x in IRATOK if x["ref"] == "szint:S03")
    R.irat_horgok(_irat(i), i["szoveg"], tar_=t, kv=kv, most=T0)
    R.irat_horgok(_irat(i), i["szoveg"], tar_=t, kv=kv, most=T0)
    [h] = t.horgok()
    assert h.id and h.forras_ref == "szint:S03" and h.kulcs == "tv/2013/5|6:216. §" and t.horog(h.id).ervenyes_tol
    ut = E.PgUgytar(dsn)
    with pgtar.kapcsolat(dsn) as kp:
        pgtar.sema(kp, "elokeszites_ugy", E.SEMA)
        kp.execute("DELETE FROM elokeszites_ugy WHERE kulcs LIKE 'erint:%'")
    chat = Chat()
    o = _run(R.kor(None, kv=kv, tar_=t, ugytar=ut, most=T0, chat=chat, hiv=Lexo([eset("E04")]), ugyek=False))
    assert o["uj_talalat"] == 1 and len(chat.hivasok) == 1
    assert t.talalat_uj(R.Talalat(horog_id=h.id, esemeny_id=t.talalatok()[0].esemeny_id, reteg="lexonomics",
                                  idopont="2025-01-15")) is None                 # (horog, esemény) egyedi a PG-ben is
    [tt] = t.talalatok()
    assert tt.itelet == "erint" and tt.ugy_kulcs.startswith("erint:szint:S03|")
    u = ut.olvas(tt.ugy_kulcs)
    assert u.forras == "erintettseg" and "6:216. §" in u.tervezet
    with pgtar.kapcsolat(dsn) as kp:
        sor = kp.execute("SELECT allapot, itelet FROM erintettseg_talalat WHERE id = %s", [tt.id]).fetchone()
    assert sor == {"allapot": "megitelve", "itelet": "erint"}


def test_a_kabin_ismeri_a_reszt_es_szin_csak_tokenbol():
    gy = GYOKER / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("function erBlokk(", "erBlokk(m.erintettseg)", "'Figyelt jogszabályhelyek'", "'nem figyelhető'",
                "er-erint", "Jogi értelmezést nem adok"):
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── ÉRINTETTSÉG"):css.index("/* ── LEJÁRATOK")]
    szabalyok = resz.split("*/", 1)[1]
    assert "var(--needs)" in szabalyok and "#" not in szabalyok      # színt csak tokenből (mindkét téma)
    kabin = (GYOKER / "ui_kabin.py").read_text(encoding="utf-8")
    assert 'd["erintettseg"] = await asyncio.to_thread(erintettseg.kabin_allapot)' in kabin


def test_a_feldwebel_eszkoz_eloszto_eleri_az_erintettseget(monkeypatch):
    """12-09 (Faber #37, mellékhiba): a responder ága a `_aio`-t import nélkül használta — a `_execute_tool_nyers`-ben a
    `_aio` helyi név (más ágak helyben importálják), így ez az ág UnboundLocalError-ral bukott, az eszköz nem futott."""
    from feldwebel import BridgeContext, responder
    hivott = []

    def eszkoz(args, *, modell="", kor=None):
        hivott.append((args, modell))
        return json.dumps({"ok": True, "horgok": []})
    monkeypatch.setattr(R, "eszkoz", eszkoz)
    out = _run(responder._execute_tool_nyers(R.ESZKOZ, {"muvelet": "lista"}, BridgeContext(),
                                             kor={"chat_id": "42", "text": "mit figyelsz?"}, modell="claude-sonnet-5-5"))
    assert json.loads(out) == {"ok": True, "horgok": []} and hivott == [({"muvelet": "lista"}, "claude-sonnet-5-5")]
