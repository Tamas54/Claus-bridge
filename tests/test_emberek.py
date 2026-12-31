"""EMBEREK — SZEMÉLYRÉTEG (emberek.py, Opus-prompt 12/6) — hálózat nélkül, HAMIS levelekkel, naptárral, dokumentumokkal.

Az elfogadás:
* személy-rekord Postgresben: azonosítók, utolsó kapcsolat forrással és időponttal, nyitott ígéretek (ki, mit, mikorra,
  forrásidézet);
* azonos nevűek KÜLÖN rekord; egyezés csak e-mail-címmel vagy a Kommandant igenjével; bizonytalan egyezésnél kérdés.
  A memória csapdája: György László (laszlogyorgy@gmail.com) ≠ Tóth Gy. László (tgylaszlo@gmail.com);
* ígéret-kinyerés: előbb kód; a modell (csak Claude) csak ott, ahol a kód nem döntött, és csak szó szerinti idézettel;
* „ki vár tőlem választ” kódból; előzmény a találkozó előtt az előkészítő ügyeként, kódból;
* személyes adat: SiliconFlow-ra semmi, Anthropic-kiesésnél sem; a tudásbázis jegyzetei nem kerülnek a rétegbe;
* a Feldwebel és a Leutnant eszköze halasztva, a karcsú-plafon alatt; üzenetet a réteg nem küld.
A Kommandant valódi leveleihez, naptárához nem nyúl.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import elokeszites as E
import emberek as M
import llm_kapu
import pgtar

BP = M.BP
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=BP)
SAJAT = "kommandant@gmail.com"
CHAT = "42"
LACI = "György László <laszlogyorgy@gmail.com>"
TOTH = "Tóth Gy. László <tgylaszlo@gmail.com>"


def _run(c):
    return asyncio.run(c)


# ── hamis levelek és források ─────────────────────────────────────────────────────────────────────────────────────

def _level(mid, *, felado, to, cc="", targy="Tárgy", body="", ido=None, sent=False, szal=None, labels=None, fej=None):
    """A `BridgeEmberek.levelek` alakja (a Gmail `format=full` válaszából)."""
    ido = ido or T0
    return {"id": mid, "threadId": szal or mid, "labels": (["SENT"] if sent else ["INBOX"]) + list(labels or []),
            "internalDate": str(int(ido.timestamp() * 1000)),
            "fej": {"from": felado, "to": to, "cc": cc, "subject": targy, "date": "", "list-unsubscribe": "",
                    "precedence": "", "auto-submitted": "", **(fej or {})},
            "snippet": body[:100], "body": body}


class HamisEmberek:
    """Az `emberek.BridgeEmberek` hamisa: levelek, naptár, adattár, feladat-főkönyv, a saját cím."""

    def __init__(self):
        self.levelek_: list[dict] = []
        self.esemenyek_: list[dict] = []
        self.dokok: list[dict] = []
        self.feladatok_: list[dict] = []
        self.hivasok: list[str] = []

    async def sajat_cim(self):
        return SAJAT

    async def levelek(self, tol):
        self.hivasok.append("levelek")
        ki = [l for l in self.levelek_ if int(l["internalDate"]) / 1000 > tol]
        return copy.deepcopy(sorted(ki, key=lambda l: int(l["internalDate"]))[:M.LEVEL_MAX_KOR])

    async def esemenyek(self, tol, ig):
        self.hivasok.append("esemenyek")
        return copy.deepcopy(self.esemenyek_)

    async def adat_utolso(self):
        return 0.0

    async def adat_valtozasok(self, tol):
        return [d for d in self.dokok if d["frissitve"] > tol]

    async def feladatok(self):
        return copy.deepcopy(self.feladatok_)


@pytest.fixture
def kornyezet(monkeypatch):
    """Tiszta tár és kv; a Kommandant címe ismert; árnyék mód, csendes órák alapból."""
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.delenv("ELOKESZITES", raising=False)
    monkeypatch.delenv("ELOKESZITES_CSENDES", raising=False)
    t, kv = M.MemTar(), pgtar.MemKv()
    monkeypatch.setattr(M, "_MEM_TAR", t)
    kv.ir(M.KV_SAJAT, {"emailek": [SAJAT], "nevek": ["Csizmadia Tamás"], "ido": T0.timestamp()})
    return {"tar": t, "kv": kv}


class Chat:
    """A közvetlen Anthropic-kapu hamisa (`llm_kapu.chat` alakja)."""

    def __init__(self, valasz="{}", hiba=None):
        self.valasz, self.hiba, self.hivasok = valasz, hiba, []

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, copy.deepcopy(payload)))
        if self.hiba:
            return None, self.hiba, ["anthropic"]
        return {"choices": [{"message": {"role": "assistant", "content": self.valasz}}], "model": "claude-sonnet-5-5",
                "koltes_usd": 0.003, "usage": {}}, None, ["anthropic"]


def _feldolgoz(k, levelek, *, friss=False, chat=None, most=T0):
    tetelek = []
    for l in levelek:
        t = M.level_tetel(l)
        t["friss"] = friss
        tetelek.append(t)
    M.sorba(k["kv"], tetelek)
    return _run(M.feldolgoz(kv=k["kv"], tar_=k["tar"], chat=chat or Chat(), most=most))


def _teszt_ideje(monkeypatch):
    """Az eszköz a teszt idejéhez (T0) mérjen, ne a mai naphoz: a 30 napos válasz-ablakból a T0 körüli levél kiesne."""
    eredeti = M.lekerdez
    monkeypatch.setattr(M, "lekerdez", lambda *a, **k: eredeti(*a, **{"most": T0, **k}))


def _mind(k):
    with k["tar"].munkamenet(irni=False) as m:
        return m.szemelyek(), m.igeretek(), m.kerdesek()


# ══ 1. AZONOSÍTÓK ÉS NEVEK ══════════════════════════════════════════════════════════════════════════════════════

def test_az_email_norma_a_gmail_pontja_es_pluszcimkeje_egy_postafiok_mas_domainen_nem():
    assert M.email_norm("Laszlo.Gyorgy+robot@gmail.com") == "laszlogyorgy@gmail.com"
    assert M.email_norm("laszlo.gyorgy@googlemail.com") == "laszlogyorgy@gmail.com"
    assert M.email_norm("laszlo.gyorgy@h2di.eu") == "laszlo.gyorgy@h2di.eu"          # más domain: más cím
    assert M.email_norm("nem-cim") == "" and M.azon_tel("06 30 123 4567") == "tel:+36301234567"


@pytest.mark.parametrize("a, b, v", [
    ("György László", "Tóth Gy. László", ""),               # a memória csapdája: más ember
    ("György László", "Laszlo Gyorgy", "azonos"),           # sorrend és ékezet nem számít
    ("dr. György László", "György László", "azonos"),       # a cím nem számít
    ("Gy. László", "György László", "hasonlo"),             # kezdőbetű: csak hasonló — kérdés, nem összevonás
    ("Laci", "Laci", ""),                                   # egyszavas név: túl gyenge
    ("Kovács Péter", "Kovács Pál", ""),
])
def test_a_nevviszony(a, b, v):
    assert M.nev_viszony(a, b) == v


# ══ 2. GYÖRGY LÁSZLÓ ≠ TÓTH GY. LÁSZLÓ (a memória csapdája, 11-22) ══════════════════════════════════════════════════

def _harom_laszlo(k):
    return _feldolgoz(k, [
        _level("m1", felado=LACI, to=SAJAT, targy="Mire a robot megérkezik", body="Szia! Megkaptam, köszönöm.",
               ido=T0 - timedelta(days=5)),
        _level("m2", felado=TOTH, to=SAJAT, targy="Konferencia", body="Kedves Tamás, üdv.", ido=T0 - timedelta(days=4)),
        _level("m3", felado="Laszlo Gyorgy <laszlo.gyorgy@gmail.com>", to=SAJAT, targy="Re: robot", body="Rendben.",
               ido=T0 - timedelta(days=3)),
        _level("m4", felado="György László <laszlo.gyorgy@h2di.eu>", to=SAJAT, targy="H2DI", body="Üdv.",
               ido=T0 - timedelta(days=2)),
    ])


def test_gyorgy_laszlo_es_toth_gy_laszlo_ket_kulon_rekord_es_nincs_kozottuk_kerdes(kornyezet):
    _harom_laszlo(kornyezet)
    szemelyek, _, kerdesek = _mind(kornyezet)
    cimek = {tuple(s.emailek) for s in szemelyek}
    assert cimek == {("laszlogyorgy@gmail.com",), ("tgylaszlo@gmail.com",), ("laszlo.gyorgy@h2di.eu",)}
    laci = next(s for s in szemelyek if "laszlogyorgy@gmail.com" in s.emailek)
    toth = next(s for s in szemelyek if "tgylaszlo@gmail.com" in s.emailek)
    h2di = next(s for s in szemelyek if "laszlo.gyorgy@h2di.eu" in s.emailek)
    # a gmail-es pontos alak ugyanaz a postafiók: az m3 Laci kapcsolata, nem új ember
    assert [k["ref"] for k in laci.kapcsolatok] == ["level:m1", "level:m3"] and laci.utolso["ref"] == "level:m3"
    # az azonos nevű H2DI-cím KÜLÖN rekord, mellette egy kérdés; Tóth Gy. László semmilyen kérdésben nincs benne
    assert [(q.fajta, {q.a, q.b}) for q in kerdesek] == [("egyezes", {laci.id, h2di.id})]
    assert all(toth.id not in (q.a, q.b) for q in kerdesek)


def test_a_kereses_nem_keveri_ossze_oket(kornyezet):
    _harom_laszlo(kornyezet)
    with kornyezet["tar"].munkamenet(irni=False) as m:
        gy = M.keres(m, "György László")
        assert {e for s in gy for e in s.emailek} == {"laszlogyorgy@gmail.com", "laszlo.gyorgy@h2di.eu"}
        assert [s.emailek for s in M.keres(m, "Tóth Gy. László")] == [["tgylaszlo@gmail.com"]]
        ragozva = M.keres(m, "György Lászlóval")                # ragozva is: a két György László, Tóth nem
        assert {e for s in ragozva for e in s.emailek} == {"laszlogyorgy@gmail.com", "laszlo.gyorgy@h2di.eu"}
        assert ragozva[0].emailek == ["laszlo.gyorgy@h2di.eu"]   # egyenlő egyezésnél a frissebb kapcsolat elöl
        assert len(M.keres(m, "Laci")) == 3                     # a becenév: MIND külön jön, egyik sem vonódik össze
        assert [s.emailek for s in M.keres(m, "tgylaszlo@gmail.com")] == [["tgylaszlo@gmail.com"]]


def test_az_eszkoz_a_ket_gyorgy_laszlot_kulon_mutatja_es_kerdez(kornyezet):
    _harom_laszlo(kornyezet)
    s = M.eszkoz({"muvelet": "ki", "kerdes": "György László"}, modell="claude-sonnet-5-5", tar_=kornyezet["tar"],
                 kv=kornyezet["kv"])
    assert "TÖBB KÜLÖN SZEMÉLY" in s and "laszlogyorgy@gmail.com" in s and "laszlo.gyorgy@h2di.eu" in s
    assert "tgylaszlo" not in s                                 # Tóth Gy. László nem jön a György László kérdésre
    assert "KÉRDÉS #U1" in s and "AZONOS VAGY HASONLÓ NEVŰ, KÜLÖN SZEMÉLY" in s
    assert "utolsó kapcsolat:" in s and "levél tőle" in s and "2026-11-27" in s     # forrás és időpont


def test_kulon_valasz_utan_nem_kerdez_ujra_es_nem_von_ossze(kornyezet):
    _harom_laszlo(kornyezet)
    r = M.kerdes_dont("#U1", "kulon", tar_=kornyezet["tar"])
    assert r["ok"] and "külön személyek maradnak" in r["uzenet"]
    _feldolgoz(kornyezet, [_level("m5", felado="György László <laszlo.gyorgy@h2di.eu>", to=SAJAT, body="Újra.",
                                  ido=T0 - timedelta(days=1))])
    szemelyek, _, kerdesek = _mind(kornyezet)
    assert len(szemelyek) == 3 and [q.allapot for q in kerdesek] == ["kulon"]


def test_ugyanaz_valaszra_osszevon_az_igeretekkel_egyutt(kornyezet):
    _harom_laszlo(kornyezet)
    _feldolgoz(kornyezet, [_level("m6", felado="György László <laszlo.gyorgy@h2di.eu>", to=SAJAT,
                                  body="Szia! Péntekig elküldöm a táblázatot.", ido=T0 - timedelta(hours=5))])
    r = M.kerdes_dont(1, "ugyanaz", tar_=kornyezet["tar"])
    assert r["ok"], r
    szemelyek, igeretek, kerdesek = _mind(kornyezet)
    laci = next(s for s in szemelyek if "laszlogyorgy@gmail.com" in s.emailek)
    assert set(laci.emailek) == {"laszlogyorgy@gmail.com", "laszlo.gyorgy@h2di.eu"} and len(szemelyek) == 2
    assert [(i.ember_id, i.ki) for i in igeretek] == [(laci.id, "partner")]
    assert kerdesek[0].allapot == "ugyanaz"
    with kornyezet["tar"].munkamenet(irni=False) as m:
        assert m.szemely_azon("email:laszlo.gyorgy@h2di.eu").id == laci.id


def test_a_kommandant_sajat_cime_nem_szemely_es_a_kimeno_feladot_megtanulja(kornyezet):
    _feldolgoz(kornyezet, [
        _level("k1", felado="Csizmadia Tamás <tamas.masik@gmail.com>", to=LACI, sent=True, body="Szia Laci!"),
        _level("k2", felado=SAJAT, to=SAJAT, body="jegyzet magamnak")])
    szemelyek, _, _ = _mind(kornyezet)
    assert [s.emailek for s in szemelyek] == [["laszlogyorgy@gmail.com"]]
    assert "tamasmasik@gmail.com" in kornyezet["kv"].olvas(M.KV_SAJAT)["emailek"]


def test_gepi_felado_es_korlevel_nem_szemely_de_akinek_irt_az_igen(kornyezet):
    _feldolgoz(kornyezet, [
        _level("g1", felado="Hírlevél <noreply@bolt.hu>", to=SAJAT, body="Akció!"),
        _level("g2", felado="Bolt <hello@bolt.hu>", to=SAJAT, body="x", fej={"list-unsubscribe": "<mailto:x>"}),
        _level("g3", felado="Valaki <valaki@x.hu>", to=", ".join(f"c{i}@x.hu" for i in range(12)), body="Körlevél")])
    assert _mind(kornyezet)[0] == []
    _feldolgoz(kornyezet, [
        _level("g4", felado=SAJAT, to="Szerelő <info@szerelo.hu>", sent=True, body="Mikor jönnek?"),
        _level("g5", felado="Szerelő <info@szerelo.hu>", to=SAJAT, body="Kedden 9-kor megyünk.",
               ido=T0 + timedelta(minutes=5))])
    [s] = _mind(kornyezet)[0]
    assert s.emailek == ["info@szerelo.hu"] and [k["irany"] for k in s.kapcsolatok] == ["kimeno", "bejovo"]


# ══ 3. ÍGÉRET-KINYERÉS KÓDDAL ════════════════════════════════════════════════════════════════════════════════════

def test_a_kimeno_levelben_a_kommandant_iger_hataridovel_a_level_napjahoz_merve(kornyezet):
    pentek = datetime(2026, 11, 27, 18, 0, tzinfo=BP)          # péntek
    _feldolgoz(kornyezet, [_level("i1", felado=SAJAT, to=LACI, sent=True, ido=pentek, targy="v7",
                                  body="Szia Laci!\nA v7-et jövő keddig elküldöm.\nÜdv, T.\n\n"
                                       "2026. nov. 26., Cs 10:00 dátummal György László ezt írta:\n"
                                       "> Elküldöm a jegyzetet is holnap.")])
    [i] = _mind(kornyezet)[1]
    assert (i.ki, i.mikorra, i.bizonyossag, i.modszer) == ("kommandant", "2026-12-01", "biztos", "kod")
    assert i.idezet == "A v7-et jövő keddig elküldöm." and i.mikorra_szo == "keddig"
    assert i.forras["ref"] == "level:i1" and i.forras["fajta"] == "level" and i.forras["ido"]
    # az idézett előzmény („… írta:”, „>”) nem a levél új része: abból nincs ígéret


def test_a_bejovo_levelben_a_partner_iger(kornyezet):
    _feldolgoz(kornyezet, [_level("i2", felado=LACI, to=SAJAT, body="Holnap felhívlak a részletek miatt.")])
    [i] = _mind(kornyezet)[1]
    assert (i.ki, i.mikorra) == ("partner", "2026-12-01")


@pytest.mark.parametrize("body, db, biztos", [
    ("Nem küldöm el, amíg nincs aláírva.", 0, None),            # tagadó
    ("Elküldöd a holnapi anyagot?", 0, None),                   # kérdés
    ("Köszönöm, várom a válaszod.", 0, None),                   # udvariasság
    ("Ha lesz időm, megnézem.", 1, False),                      # feltételes: nem biztos
    ("Megpróbálom péntekig elküldeni.", 1, False),              # szándék, nem vállalás
    ("Majd 3-kor jelentkezem.", 1, True),                       # a „majd” nem május
])
def test_a_tagado_kerdo_es_felteteles_mondat(kornyezet, body, db, biztos):
    _feldolgoz(kornyezet, [_level("i3", felado=LACI, to=SAJAT, body=body)])
    igeretek = _mind(kornyezet)[1]
    assert len(igeretek) == db
    if db:
        assert (igeretek[0].bizonyossag == "biztos") is biztos
        if "Majd" in body:
            assert igeretek[0].mikorra == ""


def test_a_masolatot_kapott_level_nem_kozvetlen(kornyezet):
    _feldolgoz(kornyezet, [_level("i4", felado=LACI, to="Bakk Bálint <bakk@x.hu>", cc=SAJAT,
                                  body="Bálint, holnap elküldöm. Tudnád átnézni?")])
    szemelyek, igeretek, _ = _mind(kornyezet)
    assert igeretek == [] and M.valaszra_var(szemelyek[0], T0.timestamp()) == []


# ══ 4. KI VÁR TŐLEM VÁLASZT ══════════════════════════════════════════════════════════════════════════════════════

def test_a_kerdes_valaszra_var_amig_a_kommandant_nem_valaszol_a_szalban(kornyezet, monkeypatch):
    _teszt_ideje(monkeypatch)
    _feldolgoz(kornyezet, [_level("v1", felado=LACI, to=SAJAT, szal="sz1", targy="Kérdés",
                                  body="Szia! Tudnál küldeni egy példányt a tanulmányból?", ido=T0 - timedelta(days=1))])
    [s] = _mind(kornyezet)[0]
    [v] = M.valaszra_var(s, T0.timestamp())
    assert v["idezet"].startswith("Tudnál küldeni") and v["link"].endswith("sz1")
    s_ = M.eszkoz({"muvelet": "valaszra_var"}, modell="claude-sonnet-5-5", tar_=kornyezet["tar"], kv=kornyezet["kv"])
    assert "Válaszra vár tőled (1" in s_ and "György László" in s_
    _feldolgoz(kornyezet, [_level("v2", felado=SAJAT, to=LACI, sent=True, szal="sz1", body="Küldöm.",
                                  ido=T0 - timedelta(hours=2))])
    [s] = _mind(kornyezet)[0]
    assert M.valaszra_var(s, T0.timestamp()) == []


# ══ 5. A MODELL: csak ha a kód nem döntött; csak Claude; csak szó szerinti idézettel ═════════════════════════════════

MODELLES = "Szia Tamás!\nOké, a szerződés péntekig meglesz nálad.\nÜdv, Laci"


def test_modell_csak_ha_a_kod_nem_talalt_de_jel_van_es_a_level_friss(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    chat = Chat(json.dumps({"igeretek": [
        {"ki": "partner", "mit": "a szerződés péntekig nála", "mikorra": "2026-12-04",
         "idezet": "Oké, a szerződés péntekig meglesz nálad."},
        {"ki": "partner", "mit": "kitalált", "mikorra": "", "idezet": "Ezt nem írta senki sehol."}]}))
    o = _feldolgoz(kornyezet, [_level("mo1", felado=LACI, to=SAJAT, body=MODELLES)], friss=True, chat=chat)
    assert o["modell"] == 1 and len(chat.hivasok) == 1
    cel, payload = chat.hivasok[0]
    assert cel == M.CEL == "emberek/igeret" and llm_kapu.SZEMELYES_JEL in payload["messages"][1]["content"]
    assert llm_kapu.szemelyes(payload, cel) and "<level " in payload["messages"][1]["content"]   # adatblokkban
    [i] = _mind(kornyezet)[1]                                   # a kitalált idézet kiesett
    assert (i.modszer, i.bizonyossag, i.mikorra) == ("modell", "bizonytalan", "2026-12-04")
    assert E.HaviKeret(kv=kornyezet["kv"]).allapot()["usd"] == pytest.approx(0.003)   # az előkészítő keretén


def test_modell_nincs_ha_a_kod_talalt_vagy_a_level_regi(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    chat = Chat("{}")
    _feldolgoz(kornyezet, [_level("mo2", felado=LACI, to=SAJAT, body="Péntekig elküldöm.")], friss=True, chat=chat)
    _feldolgoz(kornyezet, [_level("mo3", felado=LACI, to=SAJAT, body=MODELLES)], friss=False, chat=chat)
    assert chat.hivasok == []


def test_anthropic_nelkul_nincs_modell_es_siliconflowra_sem_megy(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    chat = Chat("{}")
    o = _feldolgoz(kornyezet, [_level("mo4", felado=LACI, to=SAJAT, body=MODELLES)], friss=True, chat=chat)
    assert chat.hivasok == [] and "SiliconFlow-ra nem küldöm" in o["var"]
    assert (kornyezet["kv"].olvas(M.KV_FUGGO) or {}).get("tetelek") == []


from tests.test_csonkolas_letra import sf  # noqa: E402,F401 — a hamis SiliconFlow (a kérések másolatban)


def test_az_emberek_celja_anthropic_hibanal_sem_esik_siliconflowra(sf, monkeypatch):  # noqa: F811
    import server

    async def bukik(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    monkeypatch.setattr(llm_kapu, "chat", bukik)
    p = {"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 700,
         "messages": [{"role": "user", "content": "Péntekig elküldöm a szerződést."}]}
    data, err, _ = _run(server.sf_chat(p, purpose=M.CEL))
    assert data is None and sf["kert"] == []                                  # a SiliconFlow egy kérést sem kapott
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    data, err, _ = _run(server.sf_chat(p, purpose=M.CEL))
    assert data is None and err["code"] == "szemelyes_adat" and sf["kert"] == []
    assert "emberek/" in llm_kapu.SZEMELYES_CELOK and llm_kapu.szint_valaszt({}, M.CEL) == ("kozep", "emberek")


def test_a_bukott_modellhivas_a_sorban_hagyja_a_kod_nem_fut_ujra(kornyezet, monkeypatch):
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    chat = Chat(hiba={"code": "overloaded", "message": "529"})
    _feldolgoz(kornyezet, [_level("mo5", felado=LACI, to=SAJAT, body=MODELLES)], friss=True, chat=chat)
    [t] = kornyezet["kv"].olvas(M.KV_FUGGO)["tetelek"]
    assert t["kod_kesz"] and t["proba"] == 1 and len(_mind(kornyezet)[0]) == 1
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], chat=chat, most=T0))
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], chat=chat, most=T0))
    assert kornyezet["kv"].olvas(M.KV_FUGGO)["tetelek"] == [] and len(chat.hivasok) == 3
    assert (kornyezet["kv"].olvas(M.KV_NYOM) or {}).get("osszes") == 1   # a kód egyszer futott


# ══ 6. FELADAT-FŐKÖNYV, ADATTÁR, NAPTÁR ══════════════════════════════════════════════════════════════════════════

def _feladat(allapot, frissitve):
    return {"fajta": "feladat", "ref": f"feladat:12:{frissitve}", "id": 12, "cim": "Tanulmány Lacinak",
            "cel": "Küldd el Lacinak a v7-et pénteken.", "ido": frissitve,
            "kifele": [{"n": 1, "muvelet": "send_email", "to": "laszlogyorgy@gmail.com", "targy": "v7",
                        "allapot": allapot}]}


def test_a_feladat_level_lepese_iget_amig_le_nem_fut(kornyezet):
    M.sorba(kornyezet["kv"], [_feladat("javaslat", 1.0)])
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], most=T0))
    [i] = _mind(kornyezet)[1]
    assert (i.ki, i.modszer, i.allapot, i.idezet) == ("kommandant", "feladat", "nyitott",
                                                       "Küldd el Lacinak a v7-et pénteken.")
    M.sorba(kornyezet["kv"], [_feladat("kesz", 2.0)])
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], most=T0))
    szemelyek, igeretek, _ = _mind(kornyezet)
    assert igeretek[0].allapot == "teljesitve" and szemelyek[0].utolso["fajta"] == "feladat"


def test_az_adattar_szerzoje_emaillel_kapcsolat_csak_nevvel_kerdes(kornyezet):
    _harom_laszlo(kornyezet)
    M.sorba(kornyezet["kv"], [
        {"fajta": "adat", "ref": "adat:outlook:1:1", "cim": "Re: robot", "szerzo": TOTH, "link": "", "ido": 5.0,
         "adatforras": "outlook"},
        {"fajta": "adat", "ref": "adat:gdrive:1:1", "cim": "HNA v7", "szerzo": "Tóth Gy. László", "link": "https://d/1",
         "ido": 6.0, "adatforras": "gdrive"},
        {"fajta": "adat", "ref": "adat:gdrive:2:1", "cim": "Más", "szerzo": "Ismeretlen Ember", "link": "", "ido": 7.0,
         "adatforras": "gdrive"}])
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], most=T0))
    szemelyek, _, kerdesek = _mind(kornyezet)
    toth = next(s for s in szemelyek if "tgylaszlo@gmail.com" in s.emailek)
    assert any(k["ref"] == "adat:outlook:1:1" for k in toth.kapcsolatok) and len(szemelyek) == 3
    nev = [q for q in kerdesek if q.fajta == "nev"]
    assert [(q.b, q.nev) for q in nev] == [(toth.id, "Tóth Gy. László")]
    assert not any(k["ref"] == "adat:gdrive:1:1" for k in toth.kapcsolatok)   # csak név: nem kötöm magától
    r = M.kerdes_dont(nev[0].id, "ugyanaz", tar_=kornyezet["tar"])
    assert r["ok"] and "kérdés nélkül hozzá kötöm" in r["uzenet"]
    M.sorba(kornyezet["kv"], [{"fajta": "adat", "ref": "adat:gdrive:3:1", "cim": "HNA v8", "szerzo": "Tóth Gy. László",
                               "link": "", "ido": 8.0, "adatforras": "gdrive"}])
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], most=T0))
    szemelyek, _, kerdesek = _mind(kornyezet)
    toth = next(s for s in szemelyek if "tgylaszlo@gmail.com" in s.emailek)
    assert {"adat:gdrive:1:1", "adat:gdrive:3:1"} <= {k["ref"] for k in toth.kapcsolatok}
    assert len([q for q in kerdesek if q.fajta == "nev"]) == 1


def _esemeny(eid, kezdet, veg, cim="Mire a robot megérkezik", resztvevok=None):
    return {"id": eid, "cim": cim, "kezdet": kezdet.isoformat(), "veg": veg.isoformat(), "link": f"https://cal/{eid}",
            "status": "confirmed", "hely": "", "resztvevok": resztvevok or [
                {"email": SAJAT, "nev": "", "self": True, "valasz": "accepted", "szervezo": False},
                {"email": "laszlogyorgy@gmail.com", "nev": "György László", "self": False, "valasz": "accepted",
                 "szervezo": True}]}


def test_az_elozmeny_a_talalkozo_elott_az_elokeszito_ugye_kodbol(kornyezet):
    _feldolgoz(kornyezet, [
        _level("e1", felado=SAJAT, to=LACI, sent=True, targy="v7", ido=T0 - timedelta(days=3),
               body="Szia Laci! Péntekig elküldöm a v7-et."),
        _level("e2", felado=LACI, to=SAJAT, targy="Kérdés", ido=T0 - timedelta(days=1),
               body="Tudnál hozni egy nyomtatott példányt?")])
    holnap = T0 + timedelta(hours=24)
    kornyezet["kv"].ir(M.KV_TALALKOZOK, {"ido": T0.timestamp(), "esemenyek": [
        _esemeny("ev1", holnap, holnap + timedelta(hours=1)),
        _esemeny("ev2", T0 + timedelta(days=3), T0 + timedelta(days=3, hours=1))]})   # 36 órán túl: még nem
    ugytar = E.MemUgytar()
    o = _run(M.elozmenyek(kv=kornyezet["kv"], tar_=kornyezet["tar"], ugytar=ugytar, most=T0))
    assert o["uj"] == 1 and o["kulcsok"] == ["ember:ev1"]
    u = ugytar.olvas("ember:ev1")
    assert (u.forras, u.fajta, u.allapot, u.ertesit_kert) == ("ember", "felkeszules", "nyitott", True)
    assert "holnap 10:00" in u.cim and "1 nyitott ígéret" in u.megallapitas and "1 levél vár" in u.megallapitas
    assert "Péntekig elküldöm a v7-et" in u.tervezet and "Tudnál hozni" in u.tervezet and "Tanú" in u.tervezet
    assert u.bizonyitek[0]["id"] == "N:ev1" and E.ugy_kifele(u)["forras_nev"] == "Emberek (személyréteg)"
    # változatlan előzmény: nem íródik újra; az értesítés az előkészítő módja szerint (árnyék: csak feljegyzi)
    o = _run(M.elozmenyek(kv=kornyezet["kv"], tar_=ugytar and kornyezet["tar"], ugytar=ugytar, most=T0))
    assert o["uj"] == 0 and o["frissitve"] == 0
    r = _run(E.ertesit_ha_kell("ember:ev1", tar=ugytar, kv=kornyezet["kv"], most=T0, ertesit=None))
    assert r == {"kulcs": "ember:ev1", "arnyek": True} and "Előzmény" in ugytar.olvas("ember:ev1").ertesites[
        "arnyek_szoveg"]
    # a találkozó elmúlt: az előzmény lezárul
    o = _run(M.elozmenyek(kv=kornyezet["kv"], tar_=kornyezet["tar"], ugytar=ugytar, most=holnap + timedelta(hours=4)))
    assert o["lezarva"] == 1 and ugytar.olvas("ember:ev1").allapot == "lezarva"


def test_a_lezajlott_talalkozo_kapcsolat(kornyezet):
    tegnap = T0 - timedelta(days=1)
    M.sorba(kornyezet["kv"], [{"fajta": "naptar", "ref": "naptar:ev3:x",
                               **_esemeny("ev3", tegnap, tegnap + timedelta(hours=1)), "ido": tegnap.timestamp()}])
    _run(M.feldolgoz(kv=kornyezet["kv"], tar_=kornyezet["tar"], most=T0))
    [s] = _mind(kornyezet)[0]
    assert s.utolso["fajta"] == "naptar" and s.utolso["irany"] == "talalkozo" and s.emailek == ["laszlogyorgy@gmail.com"]


# ══ 7. AZ ELŐKÉSZÍTŐ FORRÁSA: modell nélkül, visszanézéssel, egyszer ══════════════════════════════════════════════

def _kor(k, forras, most=T0, chat=None):
    return _run(E.kor(forras=forras, most=most, chat=chat or Chat(), kv=k["kv"], tar=E.MemUgytar(), kenyszer=True))


def test_az_ember_forras_az_elokeszito_forrasa(kornyezet, monkeypatch):
    import futar_kliens

    def tilos(*a, **k):
        raise AssertionError("a személyréteg nem kérhet a futártól (a tudásbázis a gépen marad)")
    monkeypatch.setattr(futar_kliens, "kuld", tilos)
    em = HamisEmberek()
    em.levelek_ = [_level("f1", felado=LACI, to=SAJAT, body="Holnap jelentkezem.", ido=T0 - timedelta(days=2))]
    f = SimpleNamespace(emberek=em)
    chat = Chat()
    o = _kor(kornyezet, f, chat=chat)
    assert "ember" in E.FORRASOK and o["uj"]["ember"] == 1 and o["emberek"]["tetelek"] == 1
    assert chat.hivasok == []                                   # a kód elég volt: NULLA modellhívás
    o = _kor(kornyezet, f, chat=chat)                           # változatlan forrás: semmi új
    assert o["uj"].get("ember", 0) == 0 and o["emberek"]["tetelek"] == 0
    [s] = _mind(kornyezet)[0]
    assert s.utolso["ref"] == "level:f1"
    st = E.kabin_allapot(kv=kornyezet["kv"], tar=E.MemUgytar())
    assert any(x["nev"] == "ember" and x["cim"] == "Emberek (személyréteg)" for x in st["forrasok"])


def test_hamis_forrasnal_az_ember_nincs_bekotve_es_a_tobbi_megy(kornyezet):
    from tests.test_elokeszites import Hamis
    _kor(kornyezet, Hamis())
    st = E._allapot(kornyezet["kv"])["forrasok"]["ember"]
    assert st["nincs"] and "nincs bekötve" in st["hiba"]


def test_a_bridge_forras_csak_olvas(kornyezet):
    import inspect
    src = inspect.getsource(M.BridgeEmberek)
    for tilos in (".send(", ".insert(", ".delete(", ".patch(", ".update(", "drafts()", "futar_kliens", "tudasbazis"):
        assert tilos not in src, tilos
    assert isinstance(E.BridgeForras({}, None).emberek, M.BridgeEmberek)


# ══ 8. AZ ESZKÖZ, A SZÓ, A PRÓBAKÉRDÉSEK ══════════════════════════════════════════════════════════════════════════

def test_az_eszkoz_csak_claudenak_es_a_valasz_csak_a_kommandant_koreben(kornyezet):
    _harom_laszlo(kornyezet)
    s = M.eszkoz({"muvelet": "ki", "kerdes": "Laci"}, modell="deepseek-ai/DeepSeek-V4-Pro", tar_=kornyezet["tar"],
                 kv=kornyezet["kv"])
    assert "csak Claude-modellnek" in s and "laszlo" not in s
    r = M.eszkoz({"muvelet": "valasz", "id": "#U1", "dontes": "ugyanaz"}, modell="claude-sonnet-5-5",
                 kor={"hatter": True}, tar_=kornyezet["tar"], kv=kornyezet["kv"])
    assert "csak a Kommandant felelhet" in r
    r = json.loads(M.eszkoz({"muvelet": "valasz", "id": "#U1", "dontes": "kulon"}, modell="claude-sonnet-5-5",
                            kor={"chat_id": CHAT}, tar_=kornyezet["tar"], kv=kornyezet["kv"]))
    assert r["status"] == "rendben" and _mind(kornyezet)[2][0].allapot == "kulon"


def test_ures_retegnel_ismeretlen_nem_nincs(kornyezet):
    s = M.eszkoz({"muvelet": "igeretek"}, modell="claude-haiku-5-5", tar_=kornyezet["tar"], kv=kornyezet["kv"])
    assert "ISMERETLEN" in s and "Ne mondd, hogy nincs" in s
    assert M.tartalom("emberek", s) and not M.tartalom("emberek", '{"error": "x"}')
    _harom_laszlo(kornyezet)
    s = M.eszkoz({"muvelet": "ki", "kerdes": "Nagy Ödön"}, modell="claude-haiku-5-5", tar_=kornyezet["tar"],
                 kv=kornyezet["kv"])
    assert "ISMERETLEN" in s and "Ne mondd, hogy nincs ilyen ember" in s


@pytest.mark.parametrize("szoveg, elvart", [
    ("#U3 ugyanaz", ("u", 3, "ugyanaz")), ("#U3 nem, két külön ember", ("u", 3, "kulon")),
    ("#U3 nem ugyanaz", ("u", 3, "kulon")), ("#I12 kész", ("i", 12, "teljesitve")),
    ("#I12 elküldtem", ("i", 12, "teljesitve")), ("#I12 nem ígéret", ("i", 12, "elvetve")),
    ("#I4 igen, ígéret", ("i", 4, "igeret")), ("#U3 és #U4 ugyanaz", None), ("mi van Lacival?", None),
])
def test_szobeli_ertelmezes(szoveg, elvart):
    assert M.szobeli_ertelmez(szoveg) == elvart


def test_szoban_az_igeret_teljesitve(kornyezet, monkeypatch):
    _feldolgoz(kornyezet, [_level("s1", felado=LACI, to=SAJAT, body="Holnap jelentkezem.")])
    naplo = []

    async def push(s, *a, **k):
        naplo.append(s)
    monkeypatch.setattr("feldwebel.history.add_message", lambda *a, **k: None)
    ctx = SimpleNamespace(telegram_push=push)
    r = _run(M.szobeli_kezel(ctx, "#I1 kész", CHAT))
    assert "#I1 teljesítve" in r and naplo and _mind(kornyezet)[1][0].allapot == "teljesitve"


def test_a_probakerdesek_ideiglenesek():
    assert [q["tema"] for q in M.PROBA_KERDESEK] == ["mi van X-szel", "mit ígértem", "ki vár tőlem választ"]
    assert all(q["ideiglenes"] for q in M.PROBA_KERDESEK)


@pytest.fixture
def toltott(kornyezet):
    _harom_laszlo(kornyezet)
    _feldolgoz(kornyezet, [
        _level("p1", felado=SAJAT, to=LACI, sent=True, targy="v7", ido=T0 - timedelta(days=1),
               body="Szia Laci! Péntekig elküldöm a v7-et."),
        _level("p2", felado=TOTH, to=SAJAT, targy="Konferencia", ido=T0 - timedelta(hours=3),
               body="Mikor tudnál beszélni a konferenciáról?")])
    return kornyezet


@pytest.mark.parametrize("q", M.PROBA_KERDESEK, ids=lambda q: q["tema"])
def test_probakerdes_szandek_es_valasz_forrassal_idoponttal(q, toltott, monkeypatch):
    _teszt_ideje(monkeypatch)
    assert M.szandek(q["kerdes"]), q["kerdes"]
    s = M.eszkoz({"muvelet": q["muvelet"], "kerdes": q["kerdes_arg"]}, modell="claude-sonnet-5-5",
                 tar_=toltott["tar"], kv=toltott["kv"])
    assert "Átnézett megfigyelés" in s and "Tanú" in s
    if q["muvelet"] == "ki":
        assert "utolsó kapcsolat: 2026-11-29" in s and "(levél)" in s
    if q["muvelet"] == "igeretek":
        assert "#I1 te ígérted" in s and "laszlogyorgy@gmail.com" in s and "forrás: levél 2026-11-29" in s
        assert "TÖBB KÜLÖN SZEMÉLY" not in s                   # csak Lacinak (a gmail-es) van ígéret
    if q["muvelet"] == "valaszra_var":
        assert "Tóth Gy. László" in s and "Mikor tudnál beszélni" in s and "tgylaszlo@gmail.com" in s


@pytest.mark.parametrize("szoveg", ["mi a helyzet a forinttal?",
                                    "írj levelet Lacinak, hogy a csütörtöki megbeszélés átkerül péntek 10-re",
                                    "Kimi, mit gondolsz a forint mai gyengüléséről?", "ez egy ígéretes ötlet",
                                    "Mikor jár le a kötelező biztosításom?", "mi az előzménye ennek a törvénynek?"])
def test_nem_szemely_szandek(szoveg):
    assert not M.szandek(szoveg)


@pytest.mark.parametrize("szoveg", ["Mi van Tóth Gy. Lászlóval?", "mit ígért nekem Bálint?", "kinek tartozom válasszal",
                                    "mikor beszéltem utoljára Évával?", "Mi az előzménye a holnapi megbeszélésnek?",
                                    "#P3"])
def test_szemely_szandek(szoveg):
    assert M.szandek(szoveg)


# ══ 9. A FELDWEBEL ÉS A LEUTNANT KÖRE: halasztva, a karcsúsítás plafonja alatt ════════════════════════════════════

from tests.test_karcsu import ELOTOLTOTT_PLAFON, TIPIKUS_PLAFON, _refek, becsles, kor  # noqa: E402,F401


def test_a_szemely_kerdes_csak_az_embereket_tolti_elo_a_tipikus_kor_valtozatlan(kor):  # noqa: F811
    futtat, _ = kor
    _, kw = futtat("mi a helyzet a forinttal?")
    assert "emberek" not in _refek(kw) and becsles(kw)["teljes"] <= TIPIKUS_PLAFON
    for q in M.PROBA_KERDESEK:
        p, kw = futtat(q["kerdes"])
        assert "emberek" in _refek(kw), q
        assert "EMBEREK" in [m for m in p["messages"] if m.get("tool_call_id") == "elotoltes_0"][0]["content"]
        assert becsles(kw)["teljes"] <= ELOTOLTOTT_PLAFON, becsles(kw)
    em = [t for t in kw["tools"] if t["name"] == "emberek"][0]
    assert em.get("defer_loading")                             # halasztva: a stabil előtagba nem kerül


def test_a_leutnant_is_megkapja_elotoltve_halasztva_es_csak_claude(tmp_path, monkeypatch):
    """A Leutnant valódi köre (Sonnet, a hamis Anthropic-kapun): az `emberek` a készletben, halasztva, a szándékra
    előtöltve; a SiliconFlow-kapu egy hívást sem kap."""
    import feldwebel as fw
    import futar_kliens
    import leutnant
    from feldwebel import BridgeContext, responder
    from tests.test_karcsu import _db, _kulso_defs
    from tests.test_leutnant import HamisAnthropic
    get_db = _db(tmp_path)
    sf = []

    async def sf_kapu(payload, purpose="", **kw):
        sf.append(purpose)
        return {"model": "x", "choices": [{"finish_reason": "stop", "message": {"content": "SF"}}]}, None, []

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
    _run(leutnant.respond("Leutnant, " + M.PROBA_KERDESEK[1]["kerdes"], "42"))
    kw = anth.hivasok[0]
    assert kw["model"].startswith("claude-sonnet") and sf == []
    em = [t for t in kw["tools"] if t["name"] == "emberek"][0]
    assert em.get("defer_loading") and "emberek" in _refek(kw)


def test_a_bizalmi_osztaly_tervezet_az_eszkoz_nem_kuld():
    import bizalom
    assert bizalom.ESZKOZ_OSZTALY["emberek"] == "tervezet"
    from feldwebel import eszkoz_ut
    assert eszkoz_ut.REJTETT_KATEGORIAK["emberek"]["eszkozok"] == ("emberek",)
    assert "emberek" not in eszkoz_ut.KATEGORIAK                  # a betöltő leírása (stabil előtag) nem nő


# ══ 10. A KABIN ══════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kabin_lapja_es_jelvenye(toltott):
    st = M.kabin_allapot(tar_=toltott["tar"], kv=toltott["kv"], ugytar=E.MemUgytar())
    assert st["mod"] == "arnyek" and not st["tartos"] and st["osszes_szemely"] == 3 and "Tanú" in st["tanu"]
    assert [k["fajta"] for k in st["kerdesek"]] == ["egyezes"]
    k = st["kerdesek"][0]
    assert {k["a"]["emailek"][0], k["b"]["emailek"][0]} == {"laszlogyorgy@gmail.com", "laszlo.gyorgy@h2di.eu"}
    [i] = st["igeretek"]
    assert i["ki"] == "kommandant" and i["forras"]["fajta_nev"] == "levél" and i["szemely"]["nev"] == "György László"
    laci = next(x for x in st["szemelyek"] if "laszlogyorgy@gmail.com" in x["emailek"])
    assert laci["igeret_te"] == 1 and laci["azonos_nevu"] and laci["utolso"]["irany_nev"] == "levél tőled"
    assert M.kabin_jelzes(tar_=toltott["tar"]) == {"var": 1, "db": 3}


def test_a_kabin_vegpontjai_belepve(toltott, get_db, monkeypatch):
    from tests.test_irattar import _kabin_app, _keres
    monkeypatch.setattr(M, "_MEM_TAR", toltott["tar"])
    monkeypatch.setattr(pgtar, "kv", lambda: toltott["kv"])
    app = _kabin_app(get_db)
    for m, ut in (("GET", "/api/ui/emberek"), ("POST", "/api/ui/emberek/dont")):
        assert _run(_keres(app, m, ut, suti=False, json={})).status_code == 401, ut
    st = _run(_keres(app, "GET", "/api/ui/emberek")).json()
    assert st["osszes_szemely"] == 3 and st["kerdesek"]
    kid = st["kerdesek"][0]["id"]
    r = _run(_keres(app, "POST", "/api/ui/emberek/dont", json={"fajta": "kerdes", "id": kid, "muvelet": "torol"}))
    assert r.status_code == 400
    r = _run(_keres(app, "POST", "/api/ui/emberek/dont", json={"fajta": "level", "id": kid, "muvelet": "kulon"}))
    assert r.status_code == 400
    r = _run(_keres(app, "POST", "/api/ui/emberek/dont", json={"fajta": "kerdes", "id": kid, "muvelet": "kulon"}))
    assert r.status_code == 200 and r.json()["ok"]
    allapot = _run(_keres(app, "GET", "/api/ui/allapot")).json()
    assert allapot["emberek"] == {"var": 0, "db": 3}


def test_a_kliens_ismeri_a_lapot_es_szin_csak_tokenbol():
    import pathlib
    gy = pathlib.Path(M.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/emberek'", "'/api/ui/emberek/dont'", "tipus === 'emberek'", "a.emberek", "Ugyanaz",
                "Külön személy", "Igen, ígéret", "Nem ígéret", "Teljesítve", "Válaszra vár tőled",
                "Azonos vagy hasonló nevű, KÜLÖN személy", "emberekRajzol(m, n.id)"):
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    resz = css[css.index("/* ── EMBEREK"):css.index("/* FABER-LAP")]
    szabalyok = resz.split("*/", 1)[1]
    assert "var(--needs)" in szabalyok and "#" not in szabalyok      # színt csak tokenből (mindkét téma)


# ══ 11. POSTGRES (eldobható konténeren: EMBEREK_TESZT_DSN) ═════════════════════════════════════════════════════════

@pytest.mark.skipif(not os.environ.get("EMBEREK_TESZT_DSN"), reason="EMBEREK_TESZT_DSN nincs (eldobható PG)")
def test_postgres_tar_osszevonas_es_egyedi_azonosito(monkeypatch):
    dsn = os.environ["EMBEREK_TESZT_DSN"]
    t = M.PgTar(dsn)
    with pgtar.kapcsolat(dsn) as k:
        pgtar.sema(k, "emberek", M.SEMA)
        k.execute("TRUNCATE ember, ember_azonosito, ember_igeret, ember_kerdes RESTART IDENTITY CASCADE")
    kv = pgtar.MemKv()
    kv.ir(M.KV_SAJAT, {"emailek": [SAJAT]})
    k = {"tar": t, "kv": kv}
    _harom_laszlo(k)
    _feldolgoz(k, [_level("pg1", felado="György László <laszlo.gyorgy@h2di.eu>", to=SAJAT,
                          body="Péntekig elküldöm a táblázatot.", ido=T0 - timedelta(hours=1))])
    szemelyek, igeretek, kerdesek = _mind(k)
    assert len(szemelyek) == 3 and len(igeretek) == 1 and [q.fajta for q in kerdesek] == ["egyezes"]
    with t.munkamenet() as m:
        s = m.szemely_azon("email:tgylaszlo@gmail.com")
        s.azonositok.append("email:laszlogyorgy@gmail.com")
        with pytest.raises(M.Utkozes):
            m.szemely_ir(s)                                     # egy azonosító egy személyé
    r = M.kerdes_dont(kerdesek[0].id, "ugyanaz", tar_=t)
    assert r["ok"], r
    szemelyek, igeretek, kerdesek = _mind(k)
    laci = next(s for s in szemelyek if "laszlogyorgy@gmail.com" in s.emailek)
    assert len(szemelyek) == 2 and igeretek[0].ember_id == laci.id and kerdesek[0].allapot == "ugyanaz"
    with pgtar.kapcsolat(dsn) as kk:
        sor = kk.execute("SELECT ember_id FROM ember_azonosito WHERE azonosito = 'email:laszlo.gyorgy@h2di.eu'").fetchone()
        assert int(sor["ember_id"]) == laci.id
        assert kk.execute("SELECT count(*) AS n FROM ember").fetchone()["n"] == 2
