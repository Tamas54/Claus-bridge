"""ELŐKÉSZÍTÉS NAPKÖZBEN (Opus-prompt 08/A) — elokeszites.py.

Az Elfogadás: változatlan források mellett egy óra alatt nulla modellhívás (a nyomból mérve); ugyanaz a levél kétszer →
egy ügy, egy értesítés; a megfigyelő eszközkészletében nincs író eszköz. Mellette: a kód- és a modellszűrő, a keret
(előre foglalva, ár nélküli modellre nem indul), a csendes órák (a Kommandanté — amíg nincs megadva, nincs értesítés),
az árnyék mód, a teendő a bizalmi kapun (javaslat, soha nem fut le magától), a személyes adat (csak Claude), a szóbeli
parancsok, a mérés, a kabin. Hamis Gmail-, naptár- és adattár-forrással: valódi levélhez, naptárhoz nem nyúl.
"""
from __future__ import annotations

import asyncio
import copy
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import bizalom
import elokeszites as E
import llm_kapu
import nachtschicht
import nyom
import pgtar

BP = E.BP
T0 = datetime(2026, 11, 30, 10, 0, tzinfo=BP)


def _run(coro):
    return asyncio.run(coro)


# ── hamis forrás és hamis kapu ──────────────────────────────────────────────────────────────────────────────────

LEVEL = {"id": "m1", "threadId": "s1", "from": "Fővárosi Törvényszék", "from_email": "ugyfel@fovtorv.birosag.hu",
         "from_raw": "Fővárosi Törvényszék <ugyfel@fovtorv.birosag.hu>",
         "subject": "Hiánypótlási felhívás — határidő: 2026. december 5.", "date": "Mon, 30 Nov 2026 09:12:00 +0100",
         "snippet": "Felhívjuk, hogy a hiánypótlást 2026. december 5-ig nyújtsa be.", "labels": ["INBOX"]}
HIRLEVEL = {"id": "m9", "threadId": "s9", "from": "Bolt", "from_email": "newsletter@bolt.hu", "from_raw": "",
            "subject": "Heti ajánlataink", "date": "", "snippet": "Most 20% kedvezmény", "labels": ["INBOX"]}


class Hamis:
    """Hamis forrás: a Gmail-jel, a naptár sync-tokenje, az adattár és a feladatok — hívásszámlálóval."""

    def __init__(self):
        self.jel, self.uj_levelek = "100", []
        self.token, self.naptar_valt = "t0", []
        self.dokok, self.feladatok = [], []
        self.hivasok = Counter()

    async def gmail_jel(self):
        self.hivasok["gmail_jel"] += 1
        return self.jel

    async def gmail_ujak(self, tol):
        self.hivasok["gmail_ujak"] += 1
        return copy.deepcopy(self.uj_levelek)

    async def naptar_alapvonal(self):
        self.hivasok["naptar_alapvonal"] += 1
        return self.token

    async def naptar_valtozasok(self, token):
        self.hivasok["naptar_valtozasok"] += 1
        return copy.deepcopy(self.naptar_valt), token

    async def naptar(self, tol, ig):
        self.hivasok["naptar"] += 1
        return []

    async def adat_utolso(self):
        return 0.0

    async def adat_valtozasok(self, tol):
        self.hivasok["adat_valtozasok"] += 1
        return [d for d in self.dokok if d["frissitve"] > tol]

    async def feladat_utolso(self):
        return "2026-11-30T00:00:00"

    async def feladat_valtozasok(self, tol):
        self.hivasok["feladat_valtozasok"] += 1
        return [f for f in self.feladatok if f["updated_at"] > tol]

    async def level(self, mid):
        self.hivasok["level"] += 1
        return {"id": mid, "threadId": "s1", "subject": LEVEL["subject"], "body": "A hiánypótlás határideje dec. 5."}

    def tudasbazis_elerheto(self):
        return False

    def sajat_adat_elerheto(self):
        return False

    async def feldwebel_eszkoz(self, nev, args, modell):
        self.hivasok[f"fw:{nev}"] += 1
        return "[]"

    async def sajat_adat(self, args, modell):
        return "Nincs találat a saját adatforrásokban."


def _valasz(szoveg: str, modell: str = "claude-haiku-5-5", usd: float = 0.001) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": szoveg}, "finish_reason": "stop"}],
            "model": modell, "koltes_usd": usd, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}


def _eszkozhivas(nev: str, args: dict) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": "t1", "type": "function", "function": {"name": nev, "arguments": json.dumps(args, ensure_ascii=False)}}]},
        "finish_reason": "tool_calls"}], "model": "claude-sonnet-5-5", "koltes_usd": 0.01, "usage": {}}


def ugy_args(elsodleges="L:m1", **kw) -> dict:
    a = {"elsodleges": elsodleges, "cim": "Hiánypótlás a Törvényszéknek", "bizonyitek": [elsodleges],
         "megallapitas": "A Törvényszék hiánypótlást kér december 5-ig; a válaszlevél tervezete kész.",
         "tervezet": "# Hiánypótlás\n\nMi ez: …\n\nNem tudtam ellenőrizni: az ügyszámot.",
         "hatarido": "2026-12-05T16:00:00+01:00", "fajta": "hatarido", "ertesit": True}
    a.update(kw)
    return a


class Chat:
    """Hamis kapu (`llm_kapu.chat` alak). A szűrő a beállított döntést adja; a megfigyelő az első körben `ugy_ment`-et
    hív (ha van mit), a másodikban szöveggel zár."""

    def __init__(self, szuro="igen", ugy=None, hiba=None):
        self.szuro, self.ugy, self.hiba = szuro, ugy, hiba
        self.hivasok: list[tuple[str, dict]] = []

    def cel(self, c):
        return [p for p, _ in self.hivasok if p == c]

    async def __call__(self, payload, *, purpose="", **kw):
        self.hivasok.append((purpose, copy.deepcopy(payload)))
        if self.hiba:
            return None, self.hiba, ["anthropic"]
        if purpose == E.SZURO_CEL:
            d = _valasz(json.dumps({"dontes": self.szuro}))
        elif purpose == E.MEGFIGYELO_CEL and payload["messages"][-1]["role"] != "tool" and self.ugy is not None:
            d = _eszkozhivas("ugy_ment", self.ugy)
        elif purpose == E.MEGFIGYELO_CEL:
            d = _valasz("Egy ügyet mentettem.", "claude-sonnet-5-5", 0.02)
        else:
            d = _valasz("kivonat")
        # mint a valódi kapu (`llm_kapu._konyvel` → `nyom.hivas`): a hívás a kör nyomába
        nyom.hivas(modell=d["model"], szint=llm_kapu.szint_valaszt(payload, purpose)[0], usd=d["koltes_usd"])
        return d, None, []


@pytest.fixture
def k(monkeypatch):
    """Tiszta kv, ügytár és nyomtár tesztenként; a kapu elérhető; az előkészítés árnyékban (az alap)."""
    nt = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: nt)
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    for v in ("ELOKESZITES", "ELOKESZITES_CSENDES", "ELOKESZITES_MAX_USD", "BIZALOM_MOD"):
        monkeypatch.delenv(v, raising=False)
    return SimpleNamespace(kv=pgtar.MemKv(), tar=E.MemUgytar(), nyomtar=nt)


def kor(k, f, chat, most, **kw):
    return _run(E.kor(forras=f, most=most, chat=chat, kv=k.kv, tar=k.tar, **kw))


def _alapvonal(k, f, chat):
    """Az első kör minden forrásnál csak alapvonalat vesz (a meglévő levél, esemény nem „változás”)."""
    ki = kor(k, f, chat, T0)
    assert chat.hivasok == [] and not (k.kv.olvas(E.KV_FUGGO) or {}).get("tetelek")
    return ki


# ══ ELFOGADÁS ═════════════════════════════════════════════════════════════════════════════════════════════════════

def test_valtozatlan_forrasok_mellett_egy_oran_at_nulla_modellhivas(k):
    f, chat = Hamis(), Chat()
    for perc in range(61):
        kor(k, f, chat, T0 + timedelta(minutes=perc))
    assert chat.hivasok == []                                        # egyetlen modellhívás sem
    assert f.hivasok["gmail_ujak"] == 0                              # a jel nem változott: a history.list sem fut
    assert 12 <= f.hivasok["gmail_jel"] <= 13                        # 5 percenként egy olcsó getProfile
    assert f.hivasok["naptar_valtozasok"] == 4                       # 15 percenként egy sync-tokenes lista
    m = E.meres(tar=k.tar, nyomtar=k.nyomtar)
    assert m["korok"] == 0 and m["utolso_ora_hivasok"] == 0 and m["hivasok"] == 0     # a nyomból mérve


def test_ugyanaz_a_level_ketszer_egy_ugy_egy_ertesites(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "01:00-07:00")        # a Kommandant beállítása (itt a teszté)
    kuldott = []

    async def ertesit(szoveg):
        kuldott.append(szoveg)
        return "telegram"
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = kor(k, f, chat, T0 + timedelta(minutes=5), ertesit=ertesit)
    assert ki["szuro"] == "igen" and len(ki["ugyek"]) == 1
    assert len(kuldott) == 1 and "#E1" in kuldott[0] and "nezet=elokeszites&amp;ugy=1" in kuldott[0]
    hivas_elotte = len(chat.hivasok)
    # ugyanaz a levél másodszor (a history újra hozza): a kód kiszűri — modell sem, értesítés sem
    f.jel = "102"
    ki = kor(k, f, chat, T0 + timedelta(minutes=10), ertesit=ertesit)
    assert len(chat.hivasok) == hivas_elotte and len(kuldott) == 1
    # akkor is egy, ha a „látott” emlék elveszett: a megfigyelő ugyanazt az ügyet frissíti, a bizonyíték nem új
    k.kv.torol(E.KV_LATOTT)
    f.jel = "103"
    ki = kor(k, f, chat, T0 + timedelta(minutes=15), ertesit=ertesit)
    assert ki["szuro"] is None                                       # élő ügy új jele: a szűrő kimarad
    assert chat.cel(E.MEGFIGYELO_CEL) and len(kuldott) == 1
    ugyek = k.tar.lista()
    assert len(ugyek) == 1 and ugyek[0].kulcs == "level:s1" and ugyek[0].ertesites["db"] == 1


TILOS = ("send_email", "send_message", "send_file_email", "capture_send_email", "gmail_tervezet", "calendar_create",
         "create_calendar_event", "bongeszo", "belepes", "python_futtatas", "studio", "studio_dokumentum",
         "create_task", "execute_recipe", "ai_task", "web_fetch", "ugynok", "faber", "utasit", "fizetes")


def test_a_megfigyelonek_nincs_iro_kuldo_bongeszo_es_parancseszkoze(k):
    f = Hamis()
    f.tudasbazis_elerheto = lambda: True
    f.sajat_adat_elerheto = lambda: True
    nevek = {d["function"]["name"] for d in E.eszkoz_definiciok(f)}
    assert nevek <= E.ESZKOZOK and "ugy_ment" in nevek and "gmail_level" in nevek
    for n in E.ESZKOZOK:
        assert bizalom.osztaly(n) in ("olvas", "tervezet"), n
        assert n not in TILOS and n not in nachtschicht.TILTOTT, n
    assert bizalom.osztaly("ugy_ment") == "tervezet"
    # a modellnek ténylegesen átadott eszközlista is (a hurok a belső lapozót teszi hozzá — az is olvas)
    chat = Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    atadott = {t["function"]["name"] for p, pl in chat.hivasok if p == E.MEGFIGYELO_CEL for t in pl.get("tools") or []}
    assert atadott and atadott <= E.ESZKOZOK | {"eredmeny_lapoz"} and not atadott & set(TILOS)
    assert all(bizalom.osztaly(n) in ("olvas", "tervezet") for n in atadott)


def test_a_vegrehajto_minden_mast_elutasit_es_a_forrashoz_sem_nyul(k):
    f = Hamis()
    v = E.megfigyelo_vegrehajto(f, koteg={}, tar=k.tar, mentett=[], most=T0.timestamp())
    for n in TILOS:
        r = json.loads(_run(v(n, {"to": "x@y.hu", "body": "szia"})))
        assert "error" in r and "nincs" in r["error"], n
    assert sum(f.hivasok.values()) == 0


# ══ A KÓDSZŰRŐ ÉS AZ OLCSÓ LÉPÉS ═════════════════════════════════════════════════════════════════════════════════

def test_a_gepi_level_hatarido_nelkul_a_kodban_kiesik_modell_nelkul(k):
    f, chat = Hamis(), Chat()
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [HIRLEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    assert chat.hivasok == [] and not (k.kv.olvas(E.KV_FUGGO) or {}).get("tetelek")


def test_a_szuro_nem_je_csend_es_nincs_megfigyelo(k):
    f, chat = Hamis(), Chat(szuro="nem", ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = kor(k, f, chat, T0 + timedelta(minutes=5))
    assert ki["szuro"] == "nem" and chat.cel(E.MEGFIGYELO_CEL) == [] and k.tar.lista() == []
    assert not (k.kv.olvas(E.KV_FUGGO) or {}).get("tetelek")      # a „nem” után a tétel nem vár tovább


def test_ertelmezhetetlen_szuro_valasz_bizonytalan_es_a_megfigyelohoz_megy(k):
    f, chat = Hamis(), Chat(szuro="talán", ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = kor(k, f, chat, T0 + timedelta(minutes=5))
    assert ki["szuro"] == "bizonytalan" and chat.cel(E.MEGFIGYELO_CEL)


def test_a_bukott_szuro_fuggoben_hagyja_a_koteget_es_harom_proba_utan_kiesik(k):
    f, chat = Hamis(), Chat(hiba={"code": "overloaded", "message": "529"})
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    fuggo = k.kv.olvas(E.KV_FUGGO)["tetelek"]
    assert len(fuggo) == 1 and fuggo[0]["proba"] == 1
    for i in range(2):
        kor(k, f, chat, T0 + timedelta(minutes=6 + i))
    assert not k.kv.olvas(E.KV_FUGGO)["tetelek"] and k.kv.olvas(E.KV_FUGGO)["kiesett"] == 1


def test_a_kozos_jelfelismero_gyenge_jellel_es_nelkule():
    most = T0
    szemelyes = {"id": "x", "from": "Anna", "from_email": "anna@gmail.com", "subject": "Szia", "snippet": "hogy vagy?"}
    assert nachtschicht.jelek(most=most, levelek=[szemelyes]) == []                     # a Nachtschicht változatlan
    j = nachtschicht.jelek(most=most, levelek=[szemelyes], gyenge=True)
    assert [x.erosseg for x in j] == ["gyenge"]
    assert nachtschicht.jelek(most=most, levelek=[HIRLEVEL], gyenge=True) == []         # gépi zaj: gyengén sem
    assert nachtschicht.jelek(most=most, feladatok=[{"id": 3, "title": "x", "status": "completed"}],
                              gyenge=True)[0].erosseg == "kozepes"
    hat = nachtschicht.jelek(most=most, dokumentumok=[{"doc_id": "gdrive:1", "cim": "Bérleti szerződés",
                                                       "reszlet": "a felmondási határidő 30 nap"}])
    assert hat[0].erosseg == "eros" and hat[0].id == "D:gdrive:1"


def test_naptar_esemeny_valtozasa_es_a_lemondott_nem(k):
    f, chat = Hamis(), Chat(szuro="nem")
    _alapvonal(k, f, chat)
    kezd = (T0 + timedelta(days=1)).isoformat()
    f.naptar_valt = [{"id": "ev1", "summary": "Tárgyalás a bérbeadóval", "start": kezd, "end": kezd, "allday": False,
                      "attendees": ["Kovács Béla"], "location": "Iroda", "updated": "u1", "status": "confirmed"},
                     {"id": "ev2", "summary": "Elmarad", "start": kezd, "status": "cancelled", "updated": "u1"},
                     {"id": "ev3", "summary": "Szülinap", "start": kezd, "status": "confirmed", "updated": "u1"}]
    kor(k, f, chat, T0 + timedelta(minutes=15))
    kotegek = [pl for p, pl in chat.hivasok if p == E.SZURO_CEL]
    assert len(kotegek) == 1
    szoveg = kotegek[0]["messages"][1]["content"]
    assert "[N:ev1]" in szoveg and "N:ev2" not in szoveg and "N:ev3" not in szoveg


def test_az_adattar_uj_dokumentuma_es_a_hirfolyam_nem():
    import adattar
    t = adattar.MemAdattar()
    t.felvesz(adattar.Dok(doc_id="news_rss:1", forras="news_rss", cim="Hír", tartalom="x", idopont=1.0))
    t.felvesz(adattar.Dok(doc_id="gdrive:1", forras="gdrive", cim="Szerződés", tartalom="határidő", idopont=1.0))
    ujak = t.valtozott(0.0)
    assert [d["doc_id"] for d in ujak] == ["gdrive:1"] and ujak[0]["reszlet"] == "határidő"
    tol = t.utolso_frissites()
    assert t.valtozott(tol) == []
    assert not t.felvesz(adattar.Dok(doc_id="gdrive:1", forras="gdrive", cim="Szerződés", tartalom="határidő"))
    assert t.valtozott(tol) == []                                 # változatlan tartalom: nincs jel


# ══ KERET ════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_a_havi_keret_elore_foglal_a_parhuzamos_keres_nem_kolti_el_ketszer():
    kv = pgtar.MemKv()
    h = E.HaviKeret(keret=0.01, kv=kv)
    a = h.foglal(0.006)
    assert a and h.foglal(0.006) is None                          # a második nem fér el a foglalás mellett
    h.elszamol(a, 0.002)
    b = h.foglal(0.006)
    assert b and h.allapot()["usd"] == 0.002 and h.allapot()["foglalt"] == 0.006
    assert E.HaviKeret(keret=0.01, kv=kv).foglal(0.003) is None    # a hónap sora közös (új példány is látja)


def test_az_alap_keret_5_usd(monkeypatch):
    monkeypatch.delenv("ELOKESZITES_MAX_USD", raising=False)
    assert E.keret_usd() == 5.0


def test_ar_nelkuli_modellre_nem_indul(k, monkeypatch):
    monkeypatch.setitem(llm_kapu.SZINTEK, "olcso", {**llm_kapu.SZINTEK["olcso"], "modell": "claude-ismeretlen"})
    chat = Chat()
    with pytest.raises(E.ArNelkul):
        _run(E.KeretSzamla(E.HaviKeret(kv=k.kv)).hiv(chat, {"messages": [{"role": "user", "content": "x"}]},
                                                     E.SZURO_CEL))
    assert chat.hivasok == []


def test_kimerult_keretnel_nincs_hivas_es_a_tetel_var(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES_MAX_USD", "0.0001")
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = kor(k, f, chat, T0 + timedelta(minutes=5))
    assert chat.hivasok == [] and ki["var"].startswith("keret")
    assert len(k.kv.olvas(E.KV_FUGGO)["tetelek"]) == 1            # a tétel megmarad a következő hónapra / keretre


def test_a_valodi_koltes_valtja_a_foglalast(k):
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    a = E.HaviKeret(kv=k.kv).allapot()
    assert a["foglalt"] == 0 and a["usd"] == pytest.approx(0.001 + 0.01 + 0.02) and a["hivasok"] == 3


# ══ MÓD, CSENDES ÓRÁK, ÉRTESÍTÉS ═════════════════════════════════════════════════════════════════════════════════

def _egy_ugy(k, monkeypatch, *, mod="el", csendes=None, most=None, ertesit=None):
    if mod:
        monkeypatch.setenv("ELOKESZITES", mod)
    if csendes:
        monkeypatch.setenv("ELOKESZITES_CSENDES", csendes)
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    return f, chat, kor(k, f, chat, most or T0 + timedelta(minutes=5), ertesit=ertesit)


def test_arnyekban_nincs_ertesites_de_az_ugyon_ott_mit_kuldott_volna(k, monkeypatch):
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
    _egy_ugy(k, monkeypatch, mod="", csendes="01:00-07:00", ertesit=ertesit)
    assert E.mod() == "arnyek" and kuldott == []
    u = k.tar.lista()[0]
    assert u.ertesites["arnyek_ids"] == ["L:m1"] and "ELŐKÉSZÍTÉS" in u.ertesites["arnyek_szoveg"]
    # 12-16 (Faber #48): rögzített idő mindkét oldalon — az ügy T0+5 perckor készült, a mérés 14 napos ablaka a valódi
    # „most”-tól 12-14 10:05 óta kihagyta (assert 0 == 1, a GitHub `teszt` bukása); az elvárás változatlan
    assert E.meres(tar=k.tar, nyomtar=k.nyomtar, most=(T0 + timedelta(minutes=10)).timestamp())["arnyek_ertesites"] == 1


def test_csendes_orak_nelkul_az_eles_mod_sem_kuld(k, monkeypatch):
    kuldott = []
    monkeypatch.setenv("ELOKESZITES_CSENDES", "")                  # kifejezetten üres = nincs megadva (az alap 02–06)

    async def ertesit(s):
        kuldott.append(s)
    _egy_ugy(k, monkeypatch, ertesit=ertesit)
    assert kuldott == []
    e = k.tar.lista()[0].ertesites
    assert e["var"] and "csendes órák nincsenek beállítva" in e["ok"]
    assert E.kabin_allapot(tar=k.tar, kv=k.kv, nyomtar=k.nyomtar)["csendes"]["beallitva"] is False


def test_csendes_oraban_a_felmeres_is_var_a_vegen_egyszer_fut_es_egyszer_szol(k, monkeypatch):
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
        return "telegram"
    ejjel = datetime(2026, 11, 30, 23, 30, tzinfo=BP)
    f, chat, _ = _egy_ugy(k, monkeypatch, csendes="23:00-08:00", most=ejjel, ertesit=ertesit)
    # a csendes órában az új felmérés is vár: a tétel függőben, modellhívás nincs
    assert chat.hivasok == [] and len(k.kv.olvas(E.KV_FUGGO)["tetelek"]) == 1
    reggel = datetime(2026, 12, 1, 8, 1, tzinfo=BP)
    kor(k, f, chat, reggel, ertesit=ertesit)
    assert len(kuldott) == 1
    n = len(chat.hivasok)
    kor(k, f, chat, reggel + timedelta(minutes=1), ertesit=ertesit)
    assert len(kuldott) == 1 and len(chat.hivasok) == n            # nem ismétel azért, mert nem jött válasz


def test_csendes_oraban_kesz_ugy_varo_ertesitese_a_vegen_modell_nelkul_megy(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "23:00-08:00")
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
    E.ugy_ment(ugy_args(), koteg={"L:m1": E.level_tetel(LEVEL)}, tar=k.tar)
    r = _run(E.ertesit_ha_kell("level:s1", tar=k.tar, kv=k.kv, most=datetime(2026, 11, 30, 23, 30, tzinfo=BP),
                               ertesit=ertesit))
    assert r["var"].startswith("csendes órák") and kuldott == []
    f, chat = Hamis(), Chat()
    _alapvonal(k, f, chat)                                          # változatlan források
    kor(k, f, chat, datetime(2026, 12, 1, 8, 1, tzinfo=BP), ertesit=ertesit)
    assert len(kuldott) == 1 and chat.hivasok == []                 # a kész munka értesítése: modell nélkül
    kor(k, f, chat, datetime(2026, 12, 1, 8, 2, tzinfo=BP), ertesit=ertesit)
    assert len(kuldott) == 1


def test_lejart_halasztas_utan_egyszer_ujra_szolhat(k, monkeypatch):
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
    monkeypatch.setenv("ELOKESZITES", "el")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "23:00-08:00")
    _egy_ugy(k, monkeypatch, mod="el", most=datetime(2026, 11, 30, 22, 0, tzinfo=BP), ertesit=ertesit)
    assert len(kuldott) == 1
    # a halasztás vége csendes órába esik: a várakozó értesítés a csend végén megy, egyszer
    E.dont(1, "halaszt", tar=k.tar, kv=k.kv, most=datetime(2026, 11, 30, 22, 30, tzinfo=BP))
    assert k.tar.lista()[0].allapot == "halasztva"
    f = Hamis()
    kor(k, f, Chat(), datetime(2026, 12, 1, 8, 5, tzinfo=BP), ertesit=ertesit)
    assert k.tar.lista()[0].allapot == "nyitott" and len(kuldott) == 2


def test_a_csendes_orak_ertelmezese(monkeypatch):
    monkeypatch.delenv("ELOKESZITES_CSENDES", raising=False)
    assert E.csendes_orak() == ((2, 0), (6, 0))                    # a Kommandant, 11-30: hajnali 2 és 6 között csend
    monkeypatch.setenv("ELOKESZITES_CSENDES", "")
    assert E.csendes_orak() is None
    kv = pgtar.MemKv()
    kv.ir(E.KV_BEALLITAS, {"csendes": "01:30-09:00"})
    o = E.csendes_orak(kv)
    assert o == ((1, 30), (9, 0)) and E.csendes_most(datetime(2026, 11, 30, 3, 0, tzinfo=BP), o)
    assert not E.csendes_most(datetime(2026, 11, 30, 9, 0, tzinfo=BP), o)
    ej = ((23, 0), (8, 0))
    assert E.csendes_most(datetime(2026, 11, 30, 23, 59, tzinfo=BP), ej)
    assert E.csendes_most(datetime(2026, 12, 1, 7, 59, tzinfo=BP), ej)
    kv.ir(E.KV_BEALLITAS, {"csendes": "éjjel"})
    assert E.csendes_orak(kv) is None                              # hibás érték = nincs megadva


def test_a_surgos_ugy_hatarido_elott_csendes_oraban_is_mehet(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES_CSENDES", "23:00-08:00")
    u = E.Ugy(kulcs="x", surgos=True, hatarido=datetime(2026, 12, 1, 6, 0, tzinfo=BP).isoformat())
    assert E.mehet_most(u, datetime(2026, 11, 30, 23, 30, tzinfo=BP), k.kv) == (True, "")
    u.surgos = False
    assert not E.mehet_most(u, datetime(2026, 11, 30, 23, 30, tzinfo=BP), k.kv)[0]


def test_ujra_csak_erdemben_uj_bizonyitekra_szol(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "el")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "01:00-07:00")
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5), ertesit=ertesit)
    # új levél ugyanabban a szálban (a hivatal pontosít): új bizonyíték → egy új értesítés
    masik = {**LEVEL, "id": "m2", "subject": "Re: Hiánypótlás — a határidő módosul"}
    chat.ugy = ugy_args(elsodleges="L:m2", bizonyitek=["L:m2"])
    f.jel, f.uj_levelek = "102", [masik]
    ki = kor(k, f, chat, T0 + timedelta(minutes=10), ertesit=ertesit)
    assert ki["szuro"] is None and len(kuldott) == 2 and len(k.tar.lista()) == 1
    assert {b["id"] for b in k.tar.lista()[0].bizonyitek} == {"L:m1", "L:m2"}


def test_bukott_kuldes_bizonytalan_es_nem_ismetlodik(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES_CSENDES", "01:00-07:00")

    async def rossz(s):
        raise RuntimeError("Telegram 502")
    _egy_ugy(k, monkeypatch, ertesit=rossz)
    u = k.tar.lista()[0]
    assert u.ertesites["allapot"] == "bizonytalan"
    assert _run(E.ertesit_ha_kell(u.kulcs, tar=k.tar, kv=k.kv, most=T0 + timedelta(minutes=9), ertesit=rossz)) is None


# ══ AZ ÜGY ═══════════════════════════════════════════════════════════════════════════════════════════════════════

def test_ugy_ment_csak_a_kotegbol_hivatkozhat(k):
    koteg = {"L:m1": E.level_tetel(LEVEL)}
    r = E.ugy_ment(ugy_args(elsodleges="L:kitalalt"), koteg=koteg, tar=k.tar)
    assert "error" in r and k.tar.lista() == []
    r = E.ugy_ment(ugy_args(bizonyitek=["L:m1", "N:kitalalt"]), koteg=koteg, tar=k.tar)
    assert r["ok"] and [b["id"] for b in k.tar.olvas("level:s1").bizonyitek] == ["L:m1"]
    assert "error" in E.ugy_ment(ugy_args(tervezet=""), koteg=koteg, tar=k.tar)


# ── Faber #45 (12-14): a `ugy_ment` hívásainak 40%-a hibás volt (8/20, 7 nap) — a listából másolt hivatkozás ─────────

def _ket_tetel():
    return {"L:m1": E.level_tetel(LEVEL),
            "N:e5": E.naptar_tetel({"id": "e5", "summary": "Tárgyalás a Törvényszéken", "start": "2026-12-05T10:00"})}


@pytest.mark.parametrize("hivatkozas", ["[L:m1]", "L:m1 (levél)", "`L:m1`", "„L:m1”", "l:m1", "m1", "level:s1",
                                        " L:m1. "])
def test_ugy_ment_a_listabol_masolt_hivatkozast_igazitja(k, hivatkozas):
    r = E.ugy_ment(ugy_args(elsodleges=hivatkozas, bizonyitek=[hivatkozas]), koteg=_ket_tetel(), tar=k.tar)
    assert r["ok"] and r["kulcs"] == "level:s1", r
    assert any("L:m1" in j for j in r["javitas"])                  # kimondva, nem némán
    u = k.tar.olvas("level:s1")
    assert [b["id"] for b in u.bizonyitek] == ["L:m1"] and "a gép igazította" in u.tortenet[-1]["mi"]


def test_ugy_ment_a_pontos_hivatkozast_nem_jeloli_javitasnak(k):
    r = E.ugy_ment(ugy_args(), koteg=_ket_tetel(), tar=k.tar)
    assert r["ok"] and "javitas" not in r


def test_ugy_ment_a_szovegben_adott_bizonyitekot_listanak_veszi(k):
    r = E.ugy_ment(ugy_args(bizonyitek="[L:m1], N:e5"), koteg=_ket_tetel(), tar=k.tar)
    assert r["ok"] and [b["id"] for b in k.tar.olvas("level:s1").bizonyitek] == ["L:m1", "N:e5"]


def test_ugy_ment_a_nyitott_ugy_szamaval_is_frissit_ha_a_tetele_a_kotegben_van(k):
    koteg = _ket_tetel()
    assert E.ugy_ment(ugy_args(), koteg=koteg, tar=k.tar)["ugy"] == "#E1"
    r = E.ugy_ment(ugy_args(elsodleges="#E1", bizonyitek=["#E1", "N:e5"]), koteg=koteg, tar=k.tar)
    assert r["ok"] and r["ugy"] == "#E1" and len(k.tar.lista()) == 1
    # a #E1 tétele (level:s1) nincs ebben a kötegben → hiba, a mostani lista azonosítóival
    r = E.ugy_ment(ugy_args(elsodleges="#E1"), koteg={"N:e5": _ket_tetel()["N:e5"]}, tar=k.tar)
    assert "error" in r and "N:e5" in r["error"]


def test_ugy_ment_kotegen_kivuli_forras_tovabbra_is_hiba(k):
    koteg = _ket_tetel()
    for rossz in ("L:m2", "m2", "#E99", "level:s2", "19b1c2d3e4f5"):
        r = E.ugy_ment(ugy_args(elsodleges=rossz, bizonyitek=[rossz]), koteg=koteg, tar=k.tar)
        assert "error" in r and "L:m1, N:e5" in r["error"], rossz
    assert k.tar.lista() == []


def test_ugy_ment_hianyzo_elsodleges_a_bizonyitekbol_ha_egyertelmu(k):
    koteg = _ket_tetel()
    r = E.ugy_ment(ugy_args(elsodleges="", bizonyitek=["L:m1"]), koteg=koteg, tar=k.tar)
    assert r["ok"] and r["kulcs"] == "level:s1" and "bizonyíték" in r["javitas"][0]
    r = E.ugy_ment(ugy_args(elsodleges="", bizonyitek=["L:m1", "N:e5"]), koteg=koteg, tar=k.tar)
    assert "error" in r and "hiányzik" in r["error"]                 # két ügyre mutat: a gép nem választ


def test_ugy_ment_hianyzo_cim_es_megallapitas_a_forrasbol(k):
    a = ugy_args(tervezet="# Hiánypótlás\n\nA Törvényszék december 5-ig hiánypótlást kér; a válasz kész.\n\nTöbbi…")
    del a["cim"], a["megallapitas"]
    r = E.ugy_ment(a, koteg=_ket_tetel(), tar=k.tar)
    assert r["ok"] and len(r["javitas"]) == 2
    u = k.tar.olvas("level:s1")
    assert u.cim == LEVEL["subject"]
    assert u.megallapitas == "A Törvényszék december 5-ig hiánypótlást kér; a válasz kész."


def test_ugy_ment_ures_argumentum_a_csonkolast_mondja(k):
    for args in ({}, None, "nem json"):
        r = E.ugy_ment(args, koteg=_ket_tetel(), tar=k.tar)
        assert "error" in r and "csonkol" in r["error"]


def test_ugy_ment_a_szovegkent_jott_false_hamis(k):
    E.ugy_ment(ugy_args(ertesit="false", surgos="nem"), koteg=_ket_tetel(), tar=k.tar)
    u = k.tar.olvas("level:s1")
    assert u.ertesit_kert is False and u.surgos is False
    E.ugy_ment(ugy_args(ertesit="true"), koteg=_ket_tetel(), tar=k.tar)
    assert k.tar.olvas("level:s1").ertesit_kert is True


def test_ugy_ment_hibaja_es_igazitasa_a_nyomba_kerul(k):
    """A #45-ös 8/20 hiba oka a nyomból nem volt kiolvasható (csak az eszköz neve) — most a szövege is ott van."""
    v = E.megfigyelo_vegrehajto(Hamis(), koteg=_ket_tetel(), tar=k.tar, mentett=[], most=T0.timestamp())

    async def futas():
        with nyom.kor(E.MEGFIGYELO_CEL, "próba", kor_id="k45") as gy:
            jo = json.loads(await v("ugy_ment", ugy_args(elsodleges="[L:m1]")))
            rossz = json.loads(await v("ugy_ment", ugy_args(elsodleges="L:kitalalt")))
            gy.valasz = "kész"
        return jo, rossz

    jo, rossz = _run(futas())
    assert jo["ok"] and "error" in rossz
    n = next(x for x in k.nyomtar.listaz() if x.kor_id == "k45")
    assert n.eszkozok == ["ugy_ment", "ugy_ment"] and n.eszkoz_hibak == ["ugy_ment"]
    assert "L:kitalalt" in n.jelek[E.JEL_UGY_HIBAK][0] and "L:m1" in n.jelek[E.JEL_UGY_JAVITAS][0]


def test_az_elvetett_ugyet_csak_uj_bizonyitek_nyitja_ujra(k):
    koteg = {"L:m1": E.level_tetel(LEVEL)}
    E.ugy_ment(ugy_args(), koteg=koteg, tar=k.tar)
    E.dont(1, "elvet", tar=k.tar, kv=k.kv)
    r = E.ugy_ment(ugy_args(), koteg=koteg, tar=k.tar)
    assert r["ok"] is False and k.tar.olvas("level:s1").allapot == "elvetve"
    k2 = {"L:m2": E.level_tetel({**LEVEL, "id": "m2"})}
    assert E.ugy_ment(ugy_args(elsodleges="L:m2", bizonyitek=["L:m2"]), koteg=k2, tar=k.tar)["ok"]
    assert k.tar.olvas("level:s1").allapot == "nyitott" and len(k.tar.lista()) == 1


def test_halasztas_holnapig_es_ebredes(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES_CSENDES", "")                  # csendes órák nélkül: holnap ugyanekkor
    koteg = {"L:m1": E.level_tetel(LEVEL)}
    E.ugy_ment(ugy_args(), koteg=koteg, tar=k.tar)
    r = E.dont("#E1", "halaszt", tar=k.tar, kv=k.kv, most=T0)
    assert r["ok"] and "halasztva" in r["uzenet"]
    u = k.tar.olvas("level:s1")
    assert u.allapot == "halasztva" and u.halasztva_ig == (T0 + timedelta(days=1)).timestamp()
    assert E.ebreszt(k.tar, (T0 + timedelta(hours=23)).timestamp()) == []
    assert E.ebreszt(k.tar, (T0 + timedelta(days=1, minutes=1)).timestamp()) == ["level:s1"]
    assert k.tar.olvas("level:s1").allapot == "nyitott"


def test_megnyitas_es_elvetes_a_nyomba_es_a_visszajelzesbe_megy(k):
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    u = k.tar.lista()[0]
    kor_nyom = next(n for n in k.nyomtar.listaz() if n.cel == E.MEGFIGYELO_CEL)
    assert u.kor_id == kor_nyom.kor_id and kor_nyom.jelek["elokeszites_ugyek"] == ["level:s1"]
    E.dont(u.id, "megnyit", tar=k.tar, kv=k.kv)
    assert k.nyomtar.utolso(kor_nyom.beszelgetes).visszajelzes == 1.0
    E.dont(u.id, "elvet", tar=k.tar, kv=k.kv)
    assert k.nyomtar.utolso(kor_nyom.beszelgetes).visszajelzes == -1.0
    E.dont(u.id, "kevesebb", tar=k.tar, kv=k.kv)
    v = E.visszajelzes_szoveg(k.kv)
    assert "kevesebb ilyet" in v and "elvetve 1×" in v and "Hiánypótlás" in v
    # a következő szűrő és megfigyelő látja (így tanul)
    f.jel, f.uj_levelek = "102", [{**LEVEL, "id": "m5", "threadId": "s5"}]
    kor(k, f, chat, T0 + timedelta(minutes=10))
    assert "kevesebb ilyet" in [pl for p, pl in chat.hivasok if p == E.SZURO_CEL][-1]["messages"][1]["content"]


# ══ A TEENDŐ A BIZALMI KAPUN ═════════════════════════════════════════════════════════════════════════════════════

TEENDO = {"muvelet": "send_email", "args": {"to": "ugyfel@fovtorv.birosag.hu", "subject": "Hiánypótlás",
                                            "body": "Tisztelt Törvényszék! …"}, "miert": "a határidő december 5."}


def test_arnyek_kapunal_a_teendo_csak_itelet_es_semmi_nem_fut(k, get_db):
    f, chat = Hamis(), Chat(ugy=ugy_args(teendo=TEENDO))
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    _run(E.kor(forras=f, most=T0 + timedelta(minutes=5), chat=chat, kv=k.kv, tar=k.tar, get_db=get_db))
    t = k.tar.lista()[0].teendo
    assert t["itelet"]["arnyek"] and t["itelet"]["dontes"] == "kerdez" and "draft_id" not in t
    conn = get_db()
    try:
        assert conn.execute("SELECT COUNT(*) FROM action_drafts").fetchone()[0] == 0
    finally:
        conn.close()
    assert sum(v for n, v in f.hivasok.items() if n.startswith("fw:")) == 0


def test_eles_kapunal_a_teendobol_javaslat_lesz_a_munkapadon_es_nem_fut_le(k, get_db, monkeypatch):
    monkeypatch.setenv("BIZALOM_MOD", "el")
    f, chat = Hamis(), Chat(ugy=ugy_args(teendo=TEENDO))
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    _run(E.kor(forras=f, most=T0 + timedelta(minutes=5), chat=chat, kv=k.kv, tar=k.tar, get_db=get_db))
    t = k.tar.lista()[0].teendo
    assert t["itelet"]["dontes"] == "kerdez" and not t["itelet"]["arnyek"] and t["draft_id"]
    conn = get_db()
    try:
        r = conn.execute("SELECT kind, status, payload_json FROM action_drafts WHERE id = ?", (t["draft_id"],)).fetchone()
    finally:
        conn.close()
    assert r["kind"] == "kapu" and r["status"] == "pending"
    assert "ugyfel@fovtorv.birosag.hu" in r["payload_json"]
    assert sum(v for n, v in f.hivasok.items() if n.startswith("fw:")) == 0    # semmi nem futott le


def test_a_kapu_a_kivalto_level_fejlecet_kapja_a_torzset_nem(k):
    u = E.Ugy(kulcs="level:s1", bizonyitek=[{"id": "L:m1"}])
    fej = E._esemeny_fejlec(u, {"L:m1": E.level_tetel(LEVEL)})
    assert fej == {"felado": LEVEL["from_raw"], "targy": LEVEL["subject"]}


# ══ SZEMÉLYES ADAT — CSAK CLAUDE ═════════════════════════════════════════════════════════════════════════════════

def test_minden_keres_szemelyes_jelolt_es_a_cel_is_szemelyes(k):
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    assert chat.hivasok
    for purpose, payload in chat.hivasok:
        assert purpose.startswith("elokeszites/") and llm_kapu.szemelyes(payload, purpose)
        assert llm_kapu.szemelyes(payload)                          # a jel a szövegben is ott van
    assert all(llm_kapu.szemelyes({"messages": []}, c) for c in (E.SZURO_CEL, E.MEGFIGYELO_CEL))


def test_anthropic_kieseskor_sem_megy_siliconflowra(k, monkeypatch):
    from tests.test_csonkolas_letra import _valasz as sf_valasz  # noqa: F401
    import server
    import tests.test_csonkolas_letra as cl
    allapot = {"kert": []}

    async def post(client, body, key=""):
        allapot["kert"].append(body)
        return cl._valasz("kész"), None
    monkeypatch.setattr(server, "_sf_post_once", post)
    monkeypatch.setattr(server, "SILICONFLOW_API_KEY", "k")

    async def hibas(payload, *, purpose="", **kw):
        return None, {"code": "overloaded", "message": "529"}, ["anthropic"]
    monkeypatch.setattr(llm_kapu, "chat", hibas)
    f = Hamis()
    _run(E.kor(forras=f, most=T0, kv=k.kv, tar=k.tar))
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = _run(E.kor(forras=f, most=T0 + timedelta(minutes=5), kv=k.kv, tar=k.tar))      # az alap kapu: llm_kapu.chat
    assert ki["hiba"] == "kapuhiba: overloaded" and allapot["kert"] == []
    # ha valaha a közös tölcsérbe kerülne: a cél személyes, a SiliconFlow akkor sem kapja meg
    for cel in (E.SZURO_CEL, E.MEGFIGYELO_CEL):
        data, err, _ = _run(server.sf_chat({"model": "deepseek-ai/DeepSeek-V4-Pro-0813", "max_tokens": 100,
                                            "messages": [{"role": "user", "content": "levél"}]}, purpose=cel))
        assert data is None and err["code"] == "overloaded"
    assert allapot["kert"] == []


def test_nincs_anthropic_kulcs_nincs_hivas_es_kimondja(k, monkeypatch):
    f, chat = Hamis(), Chat()
    _alapvonal(k, f, chat)
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: False)
    f.jel, f.uj_levelek = "101", [LEVEL]
    ki = kor(k, f, chat, T0 + timedelta(minutes=5))
    assert chat.hivasok == [] and "SiliconFlow-ra nem váltok" in ki["var"]


# ══ SZÓBAN ═══════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg,vart", [
    ("#E3 halaszd holnapig", (3, "halaszt")),
    ("kevesebb ilyet #E3", (3, "kevesebb")),
    ("Az E12 nem kell", (12, "elvet")),
    ("#e7 kész, elintéztem", (7, "lezar")),
    ("mutasd az #E4-et", (4, "megnyit")),
    ("nem kell már a holnapi megbeszélés", None),           # hivatkozás nélkül: a rendes kör
    ("#31 igaz", None),                                      # a stratégiai napló helyesbítése, nem ez
    ("#E3", None),                                           # parancs nélkül: a rendes kör
])
def test_szobeli_parancs_ertelmezese(szoveg, vart):
    assert E.szobeli_ertelmez(szoveg) == vart


def test_valasz_az_ertesitesre_idezettel(k):
    idezet = bizalom.IDEZET_ELOTAG + "🗂 ELŐKÉSZÍTÉS · #E7\nHiánypótlás a Törvényszéknek\n…»)"
    assert E.szobeli_ertelmez("ez nem kell" + idezet) == (7, "elvet")
    assert E.szobeli_ertelmez("köszi" + idezet) is None
    assert E.szobeli_ertelmez("nem kell" + bizalom.IDEZET_ELOTAG + "🌙 NACHTSCHICHT · E7»)") is None


def test_szobeli_kezel_valaszol_es_az_elozmenybe_ir(k, monkeypatch):
    import feldwebel.history as fh
    monkeypatch.setattr(E, "ugytar", lambda: k.tar)
    monkeypatch.setattr(pgtar, "kv", lambda: k.kv)
    E.ugy_ment(ugy_args(), koteg={"L:m1": E.level_tetel(LEVEL)}, tar=k.tar)
    irt, kuldott = [], []
    monkeypatch.setattr(fh, "add_message", lambda *a, **kw: irt.append(a))

    async def push(s):
        kuldott.append(s)
    ctx = SimpleNamespace(telegram_push=push)
    v = _run(E.szobeli_kezel(ctx, "#E1 nem kell", "42"))
    assert "nem kell" in v and k.tar.olvas("level:s1").allapot == "elvetve"
    assert [a[1] for a in irt] == ["user", "assistant"] and len(kuldott) == 1
    assert _run(E.szobeli_kezel(ctx, "mi a helyzet a piacokon?", "42")) is None


# ══ MÉRÉS ════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_ket_het_utan_50_szazalek_folotti_elvetes_javitando_es_a_kapu_ok_itel(k):
    most = T0.timestamp()
    for i in range(6):
        u = E.Ugy(kulcs=f"level:{i}", forras="level", fajta="valasz", letrehozva=most - 15 * 86400 + i,
                  allapot="elvetve" if i < 4 else "nyitott", prompt_verzio="regi")
        k.tar.modosit(u.kulcs, lambda r, u=u: u)
    m = E.meres(tar=k.tar, nyomtar=k.nyomtar, most=most, nap=30)
    assert m["javitando"] and m["elvetesi_arany"] == pytest.approx(4 / 6, abs=1e-3)
    assert m["valtozas"] is None                                       # egy promptverzió: nincs mit összevetni
    for i in range(5):
        u = E.Ugy(kulcs=f"level:u{i}", forras="level", fajta="valasz", letrehozva=most - 86400 + i,
                  allapot="elvetve" if i == 0 else "nyitott", prompt_verzio=E.PROMPT_VERZIO)
        k.tar.modosit(u.kulcs, lambda r, u=u: u)
    v = E.meres(tar=k.tar, nyomtar=k.nyomtar, most=most, nap=30)["valtozas"]
    assert v["cel"] == "level/valasz" and v["ok"] is True              # a tanulo.kapu_ok ítélete: marad


def test_friss_meresnel_meg_nem_javitando(k):
    for i in range(5):
        u = E.Ugy(kulcs=f"x{i}", letrehozva=T0.timestamp(), allapot="elvetve")
        k.tar.modosit(u.kulcs, lambda r, u=u: u)
    assert not E.meres(tar=k.tar, nyomtar=k.nyomtar, most=T0.timestamp() + 3600)["javitando"]


# ══ A VALÓDI FORRÁS: friss kapcsolat hívásonként ═════════════════════════════════════════════════════════════════

class _Keres:
    """Google-kérés: a szolgáltatás SAJÁT (halott) kapcsolatán EPIPE-pel bukik, friss kapcsolaton megy."""

    def __init__(self, valasz=None, hiba=None):
        self.valasz, self.hiba = valasz, hiba

    def execute(self, http=None, num_retries=0):
        if http is None:
            raise BrokenPipeError(32, "Broken pipe")
        if self.hiba:
            raise self.hiba
        return self.valasz


class _HttpHiba(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.resp = SimpleNamespace(status=status)


class _Gmail:
    def __init__(self, history=None, hiba=None):
        self._http = SimpleNamespace(credentials=object())
        self.history_valasz, self.hiba = history, hiba

    def users(self):
        return self

    def getProfile(self, **kw):
        return _Keres({"historyId": "777"})

    def history(self):
        return self

    def messages(self):
        return self

    def list(self, **kw):
        return _Keres(self.history_valasz, self.hiba)

    def get(self, id, **kw):
        return _Keres({"id": id, "threadId": "s" + id, "snippet": "szia", "labelIds": ["INBOX"], "payload": {
            "headers": [{"name": "From", "value": "Anna <anna@ceg.hu>"}, {"name": "Subject", "value": "Kérdés"}]}})


def test_a_valodi_gmail_jel_friss_kapcsolaton_es_csak_a_beerkezett_uj_level():
    gm = _Gmail(history={"history": [{"messagesAdded": [
        {"message": {"id": "1", "labelIds": ["INBOX", "UNREAD"]}},
        {"message": {"id": "2", "labelIds": ["INBOX", "CATEGORY_PROMOTIONS"]}},
        {"message": {"id": "3", "labelIds": ["SENT"]}}]}]})
    f = E.BridgeForras({"gmail_service": gm}, get_db=None)
    assert _run(f.gmail_jel()) == "777"
    ujak = _run(f.gmail_ujak("700"))
    assert [l["id"] for l in ujak] == ["1"] and ujak[0]["from_email"] == "anna@ceg.hu" and ujak[0]["threadId"] == "s1"


def test_lejart_jel_uj_alapvonalat_kap():
    f = E.BridgeForras({"gmail_service": _Gmail(hiba=_HttpHiba(404))}, get_db=None)
    with pytest.raises(E.ElavultJel):
        _run(f.gmail_ujak("1"))

    class Naptar:
        _http = SimpleNamespace(credentials=object())

        def events(self):
            return self

        def list(self, **kw):
            return _Keres(hiba=_HttpHiba(410)) if kw.get("syncToken") else _Keres({"nextSyncToken": "uj"})
    f = E.BridgeForras({"calendar_service": Naptar()}, get_db=None)
    with pytest.raises(E.ElavultJel):
        _run(f.naptar_valtozasok("regi"))
    assert _run(f.naptar_alapvonal()) == "uj"


def test_google_belepes_nelkul_a_forras_kimondja(k):
    f = E.BridgeForras({}, get_db=None)
    with pytest.raises(E.NincsForras):
        _run(f.gmail_jel())
    _run(E.valtozasok(f, kv=k.kv, tar=k.tar, most=T0))
    st = k.kv.olvas(E.KV_ALLAPOT)["forrasok"]["level"]
    assert st["nincs"] and "Google-belépés" in st["hiba"]


# ══ KABIN, ÜTEMEZÉS ══════════════════════════════════════════════════════════════════════════════════════════════

def test_a_kabin_lapja_vedett_es_szin_csak_tokenbol():
    import pathlib
    import re

    import ui_kabin
    ut = {u: fn for u, _, fn in ui_kabin.API_UTAK}
    assert getattr(ut["/api/ui/elokeszites"], "vedett", False)
    assert getattr(ut["/api/ui/elokeszites/dont"], "vedett", False)
    gy = pathlib.Path(ui_kabin.__file__).parent / "static" / "app"
    js = (gy / "app.js").read_text(encoding="utf-8")
    for jel in ("'/api/ui/elokeszites'", "elokeszitesRajzol(m, n.id)", "'Megnyitom'", "'Halaszd'", "'Nem kell'",
                "v === 'elokeszites'", "A csendes óráid még nincsenek megadva — a te döntésed."):
        assert jel in js, jel
    css = (gy / "app.css").read_text(encoding="utf-8")
    ek = css[css.index("/* ── ELŐKÉSZÍTÉS"):]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", ek)
    assert ".ek-ugy.var { box-shadow: inset 3px 0 0 var(--needs)" in ek


def test_kabin_allapot_es_jelzes(k):
    E.ugy_ment(ugy_args(), koteg={"L:m1": E.level_tetel(LEVEL)}, tar=k.tar)
    a = E.kabin_allapot(tar=k.tar, kv=k.kv, nyomtar=k.nyomtar)
    assert a["mod"] == "arnyek" and a["keret"]["keret"] == 5.0 and len(a["ugyek"]) == 1
    u = a["ugyek"][0]
    assert u["var_dontesre"] and u["bizonyitek"][0]["link"].startswith("https://mail.google.com/")
    assert E.kabin_jelzes(tar=k.tar)["var"] == 1
    E.dont(1, "megnyit", tar=k.tar, kv=k.kv)
    assert E.kabin_jelzes(tar=k.tar)["var"] == 0


def test_a_cron_lepes_ki_modban_es_bekotes_nelkul_semmit_nem_indit(monkeypatch):
    monkeypatch.setattr(E, "_DEPS", {})
    assert E.cron_lepes() is False
    monkeypatch.setenv("ELOKESZITES", "ki")
    monkeypatch.setattr(E, "_DEPS", {"forras": Hamis()})
    assert E.cron_lepes() is False


def test_ki_modban_a_kor_nem_nyul_a_forrashoz(k, monkeypatch):
    monkeypatch.setenv("ELOKESZITES", "ki")
    f = Hamis()
    assert kor(k, f, Chat(), T0) == {"kihagyva": "ki"} and sum(f.hivasok.values()) == 0


def test_a_szinttabla_a_szurot_olcson_a_megfigyelot_kozepen_kuldi():
    assert llm_kapu.szint_valaszt({"messages": []}, E.SZURO_CEL)[0] == "olcso"
    assert llm_kapu.szint_valaszt({"messages": []}, E.MEGFIGYELO_CEL)[0] == "kozep"


# ══ POSTGRES (eldobható konténeren: ELOKESZITES_TESZT_DSN) ═══════════════════════════════════════════════════════

PG = pytest.mark.skipif(not __import__("os").environ.get("ELOKESZITES_TESZT_DSN"),
                        reason="ELOKESZITES_TESZT_DSN nincs (eldobható PG)")


@PG
def test_pg_ugytar_keret_es_adattar_parhuzamosan(monkeypatch):
    import os
    import threading
    import uuid

    import adattar
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["ELOKESZITES_TESZT_DSN"])
    tar = E.ugytar()
    assert isinstance(tar, E.PgUgytar)
    kulcs = f"level:pg-{uuid.uuid4().hex[:8]}"
    # két egyidejű első mentés ugyanarra a kulcsra: egy sor, mindkettő ugyanazt az azonosítót kapja
    ids, hibak = [], []

    def ment(i):
        try:
            u = tar.modosit(kulcs, lambda r: r or E.Ugy(kulcs=kulcs, cim=f"szál {i}", letrehozva=time.time()))
            ids.append(u.id)
        except Exception as e:  # noqa: BLE001
            hibak.append(e)
    import time
    sz = [threading.Thread(target=ment, args=(i,)) for i in range(6)]
    [s.start() for s in sz]
    [s.join() for s in sz]
    assert not hibak and len(set(ids)) == 1
    assert tar.azonositoval(ids[0]).kulcs == kulcs and any(u.kulcs == kulcs for u in tar.lista())
    # a havi keret a sorzárral: tíz párhuzamos foglalásból csak annyi megy át, amennyi belefér
    kv = pgtar.kv()
    assert isinstance(kv, pgtar.PgKv)
    monkeypatch.setattr(E, "KV_KOLTES", f"elokeszites_koltes_proba_{uuid.uuid4().hex[:6]}:")
    h = E.HaviKeret(keret=0.03, kv=kv)
    jo = []
    sz = [threading.Thread(target=lambda: jo.append(h.foglal(0.01))) for _ in range(10)]
    [s.start() for s in sz]
    [s.join() for s in sz]
    assert sum(1 for x in jo if x) == 3 and h.allapot()["foglalt"] == pytest.approx(0.03)
    # az adattár változásjelzője
    at = adattar.adattar()
    elotte = at.utolso_frissites()
    did = f"notion:{uuid.uuid4().hex[:8]}"
    at.felvesz(adattar.Dok(doc_id=did, forras="notion", cim="Projektterv", tartalom="határidő: péntek", idopont=1.0))
    ujak = at.valtozott(elotte)
    assert did in [d["doc_id"] for d in ujak] and at.utolso_frissites() > elotte
    assert did not in [d["doc_id"] for d in at.valtozott(at.utolso_frissites())]


@PG
def test_pg_ugyanaz_a_level_ketszer_egy_ugy_egy_ertesites(monkeypatch):
    import os
    import uuid
    monkeypatch.setenv("BRIDGE_PG_DSN", os.environ["ELOKESZITES_TESZT_DSN"])
    monkeypatch.setenv("ELOKESZITES", "el")
    monkeypatch.setenv("ELOKESZITES_CSENDES", "01:00-07:00")
    monkeypatch.setattr(llm_kapu, "elerheto", lambda: True)
    elotag = f"proba{uuid.uuid4().hex[:6]}_"
    for nev in ("KV_KURZOR", "KV_FUGGO", "KV_LATOTT", "KV_ALLAPOT", "KV_VISSZAJELZES", "KV_KOLTES"):
        monkeypatch.setattr(E, nev, elotag + getattr(E, nev))
    szal = uuid.uuid4().hex[:8]
    level = {**LEVEL, "id": f"m{szal}", "threadId": szal}
    kuldott = []

    async def ertesit(s):
        kuldott.append(s)
    f, chat = Hamis(), Chat(ugy=ugy_args(elsodleges=f"L:m{szal}", bizonyitek=[f"L:m{szal}"]))
    _run(E.kor(forras=f, most=T0, chat=chat))
    f.jel, f.uj_levelek = "101", [level]
    _run(E.kor(forras=f, most=T0 + timedelta(minutes=5), chat=chat, ertesit=ertesit))
    pgtar.kv().torol(E.KV_LATOTT)
    f.jel = "102"
    _run(E.kor(forras=f, most=T0 + timedelta(minutes=10), chat=chat, ertesit=ertesit))
    u = E.ugytar().olvas(f"level:{szal}")
    assert u is not None and u.ertesites["db"] == 1 and len(kuldott) == 1


def test_pgtar_sema_veglegesit_mielott_kesznek_jelol(monkeypatch):
    """Regresszió (11-29, a PG-próbán mérve): a „kész” jel a DDL véglegesítése előtt állt be — a második szál első
    használata kihagyta a DDL-t, és a még nem látható táblába futott."""
    monkeypatch.setattr(pgtar, "_SEMA_KESZ", set())
    sorrend = []

    class K:
        info = SimpleNamespace(dsn="host=proba")

        def execute(self, ddl):
            sorrend.append("ddl")

        def commit(self):
            sorrend.append("commit" if ("host=proba", "t") not in pgtar._SEMA_KESZ else "kesz_elott_nem")
    pgtar.sema(K(), "t", "CREATE TABLE IF NOT EXISTS t ()")
    pgtar.sema(K(), "t", "CREATE TABLE IF NOT EXISTS t ()")
    assert sorrend == ["ddl", "commit"] and ("host=proba", "t") in pgtar._SEMA_KESZ


def test_a_meres_csak_szamokat_ad_kerdesszoveget_nem(k):
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    m = E.meres(tar=k.tar, nyomtar=k.nyomtar)
    assert m["korok"] == 2 and m["szuro_korok"] == 1 and m["megfigyelo_korok"] == 1 and m["nyom_ugyek"] == 1
    assert m["hivasok"] == 3 and m["usd"] == pytest.approx(0.031)
    assert "Előkészítés" not in json.dumps(m, ensure_ascii=False)      # a körök kérdésszövege nem jön ki


def test_a_megfigyelo_a_level_teljes_szoveget_kodbol_kapja_adatblokkban(k):
    """Egy `gmail_level`-kör (egy Sonnet-hívás) helyett a törzs kódból jön — a Nachtschicht mintájára, adatblokkban."""
    f, chat = Hamis(), Chat(ugy=ugy_args())
    _alapvonal(k, f, chat)
    f.jel, f.uj_levelek = "101", [LEVEL]
    kor(k, f, chat, T0 + timedelta(minutes=5))
    elso = [pl for p, pl in chat.hivasok if p == E.MEGFIGYELO_CEL][0]["messages"][1]["content"]
    assert "TELJES SZÖVEG" in elso and "A hiánypótlás határideje dec. 5." in elso and f.hivasok["level"] == 1
    assert "<valtozott_tetelek" in elso                               # a külső tartalom jelölt adatblokkban


def test_ugyanannak_az_esemenynek_ket_valtozata_ket_fuggo_tetel(k):
    kv = k.kv
    kv.ir(E.KV_FUGGO, {"tetelek": [{"id": "N:ev1", "verzio": "u1"}, {"id": "N:ev1", "verzio": "u2"}]})
    E._fuggo_kivesz(kv, {"N:ev1|u1"})
    assert kv.olvas(E.KV_FUGGO)["tetelek"] == [{"id": "N:ev1", "verzio": "u2"}]



def test_a_kommandant_csendes_orai_hajnal_2_es_6_kozott_a_surgos_atmegy(monkeypatch):
    """A Kommandant, 11-30: „hajnali 2 és 6 között nem túl okos dolog írogatni nekem… VISZONT ha valami tényleg sürgős
    azért írhat.” Beállítatlan változóval ez az alap; csendes órában csak a sürgős, a csend vége előtti határidejű megy."""
    monkeypatch.delenv("ELOKESZITES_CSENDES", raising=False)
    o = E.csendes_orak()
    assert E.csendes_most(datetime(2026, 12, 1, 3, 0, tzinfo=BP), o)
    assert not E.csendes_most(datetime(2026, 12, 1, 6, 0, tzinfo=BP), o)
    assert not E.csendes_most(datetime(2026, 12, 1, 1, 59, tzinfo=BP), o)



def test_halasztas_holnapig_az_alap_csendes_orakkal_holnap_6_kor(k):
    """Beállítatlan változóval (a Kommandant 02–06-os csendje): a „halaszd holnapig” holnap 06:00-kor ébred."""
    E.ugy_ment(ugy_args(), koteg={"L:m1": E.level_tetel(LEVEL)}, tar=k.tar)
    E.dont("#E1", "halaszt", tar=k.tar, kv=k.kv, most=T0)
    ig = datetime.fromtimestamp(k.tar.olvas("level:s1").halasztva_ig, BP)
    assert (ig.date(), ig.hour, ig.minute) == ((T0 + timedelta(days=1)).date(), 6, 0)
