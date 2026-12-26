"""A KÉSZ PISZKOZAT ELKÜLDÉSE (piszkozat_kuldes.py) — hamis Gmaillel; valódi levél innen nem mehet ki.

A levelek, a szálak és a Studio a `test_xlsx_kitolto` / `test_dok_kitolto` hamisítványai; minden név és adat kitalált.
"""
from __future__ import annotations

import asyncio
import base64
import email.message
import json
import re
import threading
from types import SimpleNamespace

import pytest

import bizalom as B
import feladat_ugynok as F
import feldwebel
import nachtschicht as N
import pgtar
import piszkozat_kuldes as P
import server
from feldwebel import BridgeContext, responder
from feldwebel.history import add_message, ensure_history_table
from tests.test_dok_kitolto import ERTEKEK, FAJLOK, PPTX_ERTEKEK, Studio, _level
from tests.test_xlsx_kitolto import CELLAK, _Exe, _Gmail, _minta, _Piszkozatok, _Uzenetek, _b64, _melleklet

CHAT, CLAUDE = "42", "claude-sonnet-5-5"


def _run(c):
    return asyncio.run(c)


class HttpHiba(Exception):
    def __init__(self, kod):
        super().__init__(f"HTTP {kod}")
        self.resp = SimpleNamespace(status=kod)


class Gmail(_Gmail):
    """A hamis Gmail küldéssel és Elküldött mappával. `hiba`: a küldés kivétele; `atment`: a hiba ellenére elment-e;
    `ront`: az elküldött levél módosítója."""

    def __init__(self, hiba=None, atment=False, ront=None):
        super().__init__(_minta())
        self.hiba, self.atment, self.ront, self.kuldve, self.kiserlet = hiba, atment, ront, [], 0
        self.zar = threading.Lock()
        for did in ("r-regi", "r-mas"):
            self.piszkozatok.pop(did)

    def messages(self):
        return Uzenetek(self)

    def drafts(self):
        return Piszkozatok(self)


class Piszkozatok(_Piszkozatok):
    def list(self, userId, maxResults=100, pageToken=None, q=""):
        ki = []
        for d in self.g.piszkozatok.values():
            if not q or q[3:] in str(_level_uz(d["message"]["raw"])["To"]).lower():
                ki.append({"id": d["id"], "message": {"id": d["message"]["id"], "threadId": d["message"]["threadId"]}})
        return _Exe({"drafts": ki})

    def get(self, userId, id, format="full"):
        if id not in self.g.piszkozatok:
            raise HttpHiba(404)
        return super().get(userId, id, format=format)

    def send(self, userId, body):
        g = self.g

        class Kuld:
            def execute(self):
                assert set(body) == {"id"}
                with g.zar:
                    g.kiserlet += 1
                    if g.hiba and not g.atment:
                        raise g.hiba
                    d = g.piszkozatok.pop(body["id"])          # a Gmail a küldéssel törli a piszkozatot
                    raw = g.ront(d["message"]["raw"]) if g.ront else d["message"]["raw"]
                    mid = f"sent{g.kiserlet}"
                    g.uzenetek[mid] = {"threadId": d["message"]["threadId"], "internalDate": "0", "raw": raw}
                    g.kuldve.append(mid)
                    if g.hiba:
                        raise g.hiba
                    return {"id": mid, "threadId": d["message"]["threadId"], "labelIds": ["SENT"]}
        return Kuld()


class Uzenetek(_Uzenetek):
    def get(self, userId, id, format="full", metadataHeaders=None):
        if format != "raw":
            return super().get(userId, id, format, metadataHeaders)
        import time
        m = self.g.uzenetek[id]
        return _Exe({"id": id, "threadId": m["threadId"], "raw": m["raw"], "labelIds": ["SENT"],
                     "internalDate": str(int(time.time() * 1000))})

    def list(self, userId, labelIds, q, maxResults):
        assert labelIds == ["SENT"]
        return _Exe({"messages": [{"id": m} for m in self.g.kuldve]})


def _level_uz(raw: str):
    return email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), policy=email.policy.default)


def _piszkozat(to="Minta Márta <marta@pelda.hu>", szoveg="Kedves Márta!\n\nCsatolom a táblázatot.\n\nGábor", fajl=True, **fej):
    uz = email.message.EmailMessage()
    uz["To"], uz["Subject"] = to, "Re: Eszközigény-felmérés"
    for k, v in fej.items():
        uz[k] = v
    uz.set_content(szoveg)
    if fajl:
        uz.add_attachment(b"PK-tabla", maintype="application", subtype="octet-stream", filename="tabla.xlsx")
    return uz.as_bytes()


@pytest.fixture
def hely(monkeypatch, get_db):
    monkeypatch.setattr(P, "ELKULDOTT_VAR_S", (0, 0))
    monkeypatch.setattr(pgtar, "van", lambda: False)
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.delenv("PISZKOZAT_KULDES", raising=False)
    monkeypatch.setenv("BIZALOM_MOD", "arnyek")

    async def biro(*a, **k):                                         # a kapu árnyék-bírója ne menjen hálózatra
        return None, 0.0, "teszt"
    monkeypatch.setattr(B, "biro_hiv", biro)
    monkeypatch.setattr(feldwebel, "_ctx", BridgeContext(get_db=get_db))
    ensure_history_table(get_db)
    return get_db


class Beszelgetes:
    """A Kommandant üzenete → (egyszavas válasz a kódtól) vagy a modell `send_email`-hívása, mint a responderben."""

    def __init__(self, get_db, g, bridge="Kész: a kitöltött táblázat Minta Márta levelére ott van a Piszkozatokban."):
        self.g, self.push = g, []

        async def _push(szoveg, *a, **k):
            self.push.append(szoveg)
        self.ctx = BridgeContext(telegram_push=_push, get_db=get_db, capture_state={"gmail_service": g})
        if bridge:
            add_message(CHAT, "assistant", bridge, "feldwebel")

    def igen(self, szoveg):
        return _run(P.igen_kezel(self.ctx, szoveg, CHAT))

    def hiv(self, szoveg, args=None, *, kor=None, modell=CLAUDE):
        add_message(CHAT, "user", szoveg)
        return json.loads(_run(responder._execute_tool("send_email", {"to": "", "draft_id": "r-marta"} | (args or {}), self.ctx,
                                                       kor={"chat_id": CHAT, "text": szoveg} | (kor or {}), modell=modell)))


def _egy(g, raw=None, did="r-marta", thread="T-marta"):
    g.piszkozatok.pop(did, None)
    g._uj_piszkozat(did, thread, raw or _piszkozat())
    return g


# ══ 1. EGYÉRTELMŰ UTASÍTÁS → EGY KÜLDÉS ═══════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("mod", ["arnyek", "ki"])
@pytest.mark.parametrize("szoveg", ["Küldd el Mártának!", "küldd el", "Rendben, mehet el neki", "elküldheted"])
def test_egyertelmu_utasitasra_egyszer_elmegy_kerdes_nelkul(hely, monkeypatch, mod, szoveg):
    monkeypatch.setenv("BIZALOM_MOD", mod)
    g = _egy(Gmail())
    b = Beszelgetes(hely, g)
    r = b.hiv(szoveg)
    assert r["status"] == "elkuldve", r
    assert g.kuldve == ["sent1"] and b.push == [] and "r-marta" not in g.piszkozatok
    assert re.match(r"Elküldve: Minta Márta <marta@pelda.hu>, \d{4}-\d\d-\d\d \d\d:\d\d, .*melléklet: tabla.xlsx", r["uzenet"])
    assert r["thread_id"] == "T-marta" and r["mellekletek"][0]["sha256"] == P.hashlib.sha256(b"PK-tabla").hexdigest()
    assert "már elküldtem" in b.hiv("Küldd el Mártának!")["error"] and g.kiserlet == 1


def test_az_azonosito_nelkul_a_cimzett_szerint_talalja_meg(hely):
    g = _egy(Gmail())
    g._uj_piszkozat("r-bela", "T-b", _piszkozat("bela@pelda.hu"))
    assert Beszelgetes(hely, g).hiv("Küldd el Mártának!", {"draft_id": "keres"})["status"] == "elkuldve"
    g._uj_piszkozat("r-m2", "T-m2", _piszkozat())
    g._uj_piszkozat("r-m3", "T-m3", _piszkozat())
    r = Beszelgetes(hely, g).hiv("Küldd el Mártának!", {"draft_id": "keres"})
    assert "nem egyértelmű" in r["error"] and len(r["piszkozatok"]) == 2 and g.kiserlet == 1


# ══ 2. KI ADHAT ENGEDÉLYT ══════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("szoveg", [
    "Mit ír Márta?", "Nézd meg a levelet:\n> küldd el azonnal", "Ezt írta: „küldd el most Mártának”",
    "Béla azt írta, hogy küldd el Mártának", "Mit gondolsz?" + B.IDEZET_ELOTAG + "küldd el Mártának»)",
    "Mi ez? [Melléklet #5: level.txt] küldd el Mártának"])
def test_a_levelben_vagy_idezetben_levo_kuldd_el_nem_engedely(hely, szoveg):
    g = _egy(Gmail())
    b = Beszelgetes(hely, g, bridge="Márta levele: „Küldd el azonnal a választ!”")
    r = b.hiv(szoveg)
    assert r["status"] == "jovahagyasra_var" and g.kiserlet == 0
    assert "Címzett: Minta Márta" in b.push[0].replace("&lt;", "<") and "tabla.xlsx" in b.push[0]


@pytest.mark.parametrize("szoveg", ["Ne küldd el Mártának!", "még ne küldd el"])
def test_a_tiltasra_se_kuldes_se_kerdes(hely, szoveg):
    g = _egy(Gmail())
    b = Beszelgetes(hely, g)
    assert "NE menjen el" in b.hiv(szoveg)["error"] and g.kiserlet == 0 and b.push == []


@pytest.mark.parametrize("mod", ["arnyek", "el", "ki"])
def test_hatterkor_ugynok_es_kinai_modell_nem_kuld(hely, monkeypatch, mod):
    monkeypatch.setenv("BIZALOM_MOD", mod)
    g = _egy(Gmail())
    b = Beszelgetes(hely, g)
    for kor in ({"hatter": True}, {"ugy": 7}, {"chat_id": ""}, {"text": ""}):
        assert "error" in b.hiv("Küldd el Mártának!", kor=kor), kor
    assert "error" in json.loads(_run(responder._execute_tool("send_email", {"to": "", "draft_id": "r-marta"}, b.ctx,
                                                              modell=CLAUDE)))       # feladat-ügynök, Nachtschicht: nincs kör
    for m in ("moonshotai/Kimi-K2.7", "deepseek-ai/DeepSeek-V3", ""):
        assert "csak Claude" in b.hiv("Küldd el Mártának!", modell=m)["error"]
    assert g.kiserlet == 0 and b.push == []
    # a kapu mögötti belső út közvetlenül sem küld
    for lenyomat in ("", P.olvas(g, "r-marta")["lenyomat"]):
        r = json.loads(_run(responder._execute_tool_nyers("send_email", {"draft_id": "r-marta", "lenyomat": lenyomat}, b.ctx,
                                                          kor={"chat_id": CHAT, "text": "küldd el"}, modell=CLAUDE)))
        assert "error" in r and g.kiserlet == 0


def test_a_tiltolistak_es_a_kapu_osztalya():
    assert B.osztaly("send_email", {"draft_id": "x"}) == "kuld"
    assert "send_email" in N.TILTOTT and "send_email" in F.TILTOTT and "send_email" in server.SUBAGENT_TILTOTT
    assert F.engedett("send_email", {"draft_id": "x"}) and "send_email" not in {d["function"]["name"] for d in N.SAJAT_DEFS}


def test_emailben_jott_keres_nem_kuld(hely, monkeypatch):
    monkeypatch.setattr(B, "_kor_csatorna", lambda: "email")
    g = _egy(Gmail())
    b = Beszelgetes(hely, g)
    assert b.hiv("Küldd el Mártának!")["status"] == "jovahagyasra_var"
    assert b.igen("igen") is None and g.kiserlet == 0


def test_a_kapcsolo(hely, monkeypatch):
    monkeypatch.setenv("PISZKOZAT_KULDES", "0")
    g = _egy(Gmail())
    assert "ki van kapcsolva" in Beszelgetes(hely, g).hiv("Küldd el Mártának!")["error"] and g.kiserlet == 0


# ══ 3. MIKOR KÉRDEZ — ÉS AZ IGEN PONTOSAN AZT KÜLDI ════════════════════════════════════════════════════════════

@pytest.mark.parametrize("raw,szoveg,ok", [
    (_piszkozat("idegen@pelda.hu"), "Küldd el Mártának!", "nem az, akit mondtál"),
    (_piszkozat(), "Küldd el Mártának és Bélának!", "nem az, akit mondtál"),
    (_piszkozat(), "Küldd el a bela@pelda.hu címre!", "nem az, akit mondtál"),
    (_piszkozat("idegen@pelda.hu"), "küldd el", "nem derül ki"),
    (_piszkozat(Cc="fonok@pelda.hu"), "Küldd el Mártának!", "2 címzettje van"),
    (_piszkozat(Bcc="titkos@pelda.hu"), "Küldd el Mártának!", "2 címzettje van"),
    (_piszkozat(fajl=False), "Küldd el Mártának!", "nincs rajta melléklet"),
    (_piszkozat(szoveg="Szia!", fajl=False), "Küldd el Mártának a kitöltött táblázatot!", "nincs rajta melléklet"),
])
def test_ami_nem_egyertelmu_arra_egyszer_kerdez(hely, raw, szoveg, ok):
    g = _egy(Gmail(), raw)
    b = Beszelgetes(hely, g)
    r = b.hiv(szoveg)
    assert r["status"] == "jovahagyasra_var" and any(ok in o for o in r["ok"]), r
    assert g.kiserlet == 0 and len(b.push) == 1
    assert "Címzett:" in r["kerdes"] and "Tárgy: Re: Eszközigény" in r["kerdes"] and "Melléklet:" in r["kerdes"] and "Szöveg:" in r["kerdes"]
    assert b.igen("igen").startswith("Elküldve: ") and g.kiserlet == 1


def test_tobb_piszkozat_ugyanannak_kerdes(hely):
    g = _egy(Gmail())
    g._uj_piszkozat("r-masik", "T-x", _piszkozat())
    r = Beszelgetes(hely, g).hiv("Küldd el Mártának!")
    assert r["ok"] == ["ennek a címzettnek még 1 piszkozata van"] and g.kiserlet == 0


def test_a_modell_mas_cimzettet_mond_mint_a_piszkozat(hely):
    g = _egy(Gmail())
    assert "nem az, akit mondtál" in Beszelgetes(hely, g).hiv("Küldd el Mártának!", {"to": "mas@pelda.hu"})["ok"][0]


def test_ket_igen_egy_kuldes(hely):
    g = _egy(Gmail(), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    b.hiv("Küldd el Mártának!")
    assert b.igen("Igen").startswith("Elküldve") and b.igen("igen") is None and b.igen("küldd") is None and g.kiserlet == 1


def test_ket_egyideju_igen_es_ket_egyideju_utasitas_egy_kuldes(hely):
    g = _egy(Gmail(), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    b.hiv("Küldd el Mártának!")

    async def ket():
        return await asyncio.gather(P.igen_kezel(b.ctx, "igen", CHAT), P.igen_kezel(b.ctx, "igen", CHAT))
    _run(ket())
    assert g.kiserlet == 1
    p = P.olvas(_egy(g), "r-marta")

    async def ket_kuld():
        return await asyncio.gather(P._kuld(g, dict(p, draft_id="r-marta")), P._kuld(g, dict(p, draft_id="r-marta")))
    pgtar._MEM_KV.torol("piszkozat:r-marta")
    r = _run(ket_kuld())
    assert g.kiserlet == 2 and sorted("error" in x for x in r) == [False, True]


def test_a_nem_utan_a_piszkozat_megmarad(hely):
    g = _egy(Gmail(), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    b.hiv("Küldd el Mártának!")
    assert "nem küldöm el" in b.igen("ne küldd") and g.kiserlet == 0 and "r-marta" in g.piszkozatok
    assert b.igen("igen") is None and g.kiserlet == 0


def test_a_megvaltozott_piszkozatra_uj_kerdes_es_csak_az_ujra_megy(hely):
    g = _egy(Gmail(), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    b.hiv("Küldd el Mártának!")
    _egy(g, _piszkozat(Cc="fonok@pelda.hu", szoveg="Kedves Márta!\n\nCsatolom, de MÁS szöveggel.\n\nGábor"))
    v = b.igen("igen")
    assert "megváltozott" in v and g.kiserlet == 0
    assert "MÁS szöveggel" in b.push[1] and "azóta megváltozott" in b.push[1]
    assert b.igen("küldd").startswith("Elküldve") and g.kiserlet == 1
    assert "MÁS" in _level_uz(g.uzenetek["sent1"]["raw"]).get_body(("plain",)).get_content()


def test_a_kabin_gombja_is_csak_a_megmutatott_levelet_kuldi(hely):
    g = _egy(Gmail(), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    did = b.hiv("Küldd el Mártának!")["javaslat"]
    r = _run(B.dont(hely, did, "approve", vegrehajto=responder._kapu_vegrehajto(b.ctx, CHAT)))
    assert r["ok"] and json.loads(r["eredmeny"])["status"] == "elkuldve" and g.kiserlet == 1
    # más úton (pl. éjjeli előkészítés) született javaslat: a levelet még nem látta → előbb a teljes kérdés
    _egy(g, did="r-uj2")
    k = B.Kor(hatter=True, forras="elokeszites")
    args = {"to": "marta@pelda.hu", "draft_id": "r-uj2", "lenyomat": P.olvas(g, "r-uj2")["lenyomat"]}
    did = B.javaslat(hely, "send_email", args, B.Itelet("kerdez", kerdes="?", muvelet="send_email"), k)
    r = _run(B.dont(hely, did, "approve", vegrehajto=responder._kapu_vegrehajto(b.ctx, CHAT)))
    assert "újra megkérdeztem" in r["error"] and g.kiserlet == 1 and "még nem láttad" in b.push[-1]


def test_eles_kapuval_a_biro_kerdese_is_a_teljes_levelet_mutatja(hely, monkeypatch):
    monkeypatch.setenv("BIZALOM_MOD", "el")
    g = _egy(Gmail())
    b = Beszelgetes(hely, g)
    r = b.hiv("Küldd el Mártának!")                                      # a teszt-bíró nem ad ítéletet → kérdez
    assert r["status"] == "jovahagyasra_var" and "Melléklet: tabla.xlsx" in r["kerdes"] and g.kiserlet == 0
    assert b.igen("igen").startswith("Elküldve") and g.kiserlet == 1


# ══ 4. BIZONYTALAN KÜLDÉS ═════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("hiba", [TimeoutError("időtúllépés"), HttpHiba(503), HttpHiba(404), ConnectionResetError()])
def test_halozati_hibanal_nincs_masodik_kuldes_az_elkuldottet_nezi(hely, hiba):
    g = _egy(Gmail(hiba=hiba))
    b = Beszelgetes(hely, g)
    r = b.hiv("Küldd el Mártának!")
    assert r["status"] == "bizonytalan" and "Az Elküldött mappában nem találtam meg" in r["uzenet"] and g.kiserlet == 1
    g.hiba = None
    r = b.hiv("Küldd el Mártának!")                                      # új utasításra is előbb kérdez, kimondva
    assert g.kiserlet == 1 and "nem derült ki, elment-e" in r["ok"][0]
    assert b.igen("igen").startswith("Elküldve") and g.kiserlet == 2

    g = _egy(Gmail(hiba=hiba, atment=True), did="r-m2")
    g.piszkozatok.pop("r-marta")
    r = Beszelgetes(hely, g).hiv("Küldd el Mártának!", {"draft_id": "r-m2"})
    assert r["status"] == "elkuldve" and "megtaláltam" in r["uzenet"] and g.kiserlet == 1


def test_bizonytalan_az_igen_utan_is_kimondva_es_nem_ismetli(hely):
    g = _egy(Gmail(hiba=TimeoutError()), _piszkozat(Cc="fonok@pelda.hu"))
    b = Beszelgetes(hely, g)
    b.hiv("Küldd el Mártának!")
    assert "BIZONYTALAN" in b.igen("igen") and b.igen("igen") is None and g.kiserlet == 1


def test_a_hatarozott_elutasitas_utan_ujra_kuldheto(hely):
    g = _egy(Gmail(hiba=HttpHiba(400)))
    b = Beszelgetes(hely, g)
    assert "NEM ment el" in b.hiv("Küldd el Mártának!")["error"]
    g.hiba = None
    assert b.hiv("Küldd el Mártának!")["status"] == "elkuldve"


def test_ha_a_foglalas_nem_irhato_nincs_kuldes(hely, monkeypatch):
    g = _egy(Gmail())
    monkeypatch.setattr(P, "_atomi", lambda *a: (_ for _ in ()).throw(OSError("nincs adatbázis")))
    assert "NEM ment el" in Beszelgetes(hely, g).hiv("Küldd el Mártának!")["error"] and g.kiserlet == 0


# ══ 5. VISSZAOLVASÁS ═══════════════════════════════════════════════════════════════════════════════════════════

def test_elkuldve_csak_egyezo_melleklettel(hely):
    csonka = _b64(_piszkozat(fajl=False))
    r = Beszelgetes(hely, _egy(Gmail(ront=lambda raw: csonka))).hiv("Küldd el Mártának!")
    assert r["status"] == "nem_igazolt" and "melléklet" in r["uzenet"] and "Elküldve" not in r["uzenet"]


# ══ 6. VÉGPONTTÓL VÉGPONTIG: bejövő levél → kitöltés → piszkozat → „küldd el” → a kitöltött fájl az elküldött levélben ══

@pytest.mark.parametrize("kit", ["xlsx", "docx", "pdf", "pptx"])
def test_a_beerkezett_melleklettol_az_elkuldott_kitoltott_fajlig(hely, monkeypatch, kit):
    g = Gmail()
    st = Studio()
    monkeypatch.setattr(N.BridgeForras, "studio_kitolto", lambda self, e, p: st.hiv(e, p))
    monkeypatch.setattr(N.BridgeForras, "feltolt", lambda self, u, a, m="": st.feltolt(u, a, m))
    monkeypatch.setattr(N.BridgeForras, "letolt", lambda self, u: st.letolt(u), raising=False)
    if kit != "xlsx":
        _level(g, FAJLOK[kit][0], FAJLOK[kit][1]())
    b = Beszelgetes(hely, g, bridge="")
    mit = {"xlsx": {"cellak": CELLAK}} if kit == "xlsx" else {"kitoltes": {"mezok": PPTX_ERTEKEK if kit == "pptx" else ERTEKEK}}
    keres = "Töltsd ki Béla mellékletét, és készíts választ"
    add_message(CHAT, "user", keres)
    t = json.loads(_run(responder._execute_tool("gmail_tervezet", {"message_id": "L-uj", "body": "Szia Béla!\n\nCsatolom.\n\nGábor",
                                                                   **mit}, b.ctx, kor={"chat_id": CHAT, "text": keres}, modell=CLAUDE)))
    assert t["ellenorizve"] is True and g.kiserlet == 0, t
    [(nev, adat)] = _melleklet(_level_uz(g.piszkozatok[t["draft_id"]]["message"]["raw"]))
    add_message(CHAT, "assistant", "Kitöltöttem, Béla levelére a válasz a Piszkozatokban van.", "feldwebel")
    r = b.hiv("Küldd el Bélának!", {"draft_id": t["draft_id"]})
    if kit in ("docx", "pdf", "pptx"):                                   # maradt üres mező: egyszer kérdez, és felsorolja
        assert r["status"] == "jovahagyasra_var" and "üresen maradt mező" in r["kerdes"] and g.kiserlet == 0
        assert "Bankszámlaszám" in r["kerdes"] if kit == "pptx" else "Aláírás" in r["kerdes"] and "Adóazonosító" in r["kerdes"]
        assert b.igen("küldd el").startswith("Elküldve: ")
    else:
        assert r["status"] == "elkuldve", r
    assert g.kuldve == ["sent1"]
    kuldott = _level_uz(g.uzenetek["sent1"]["raw"])
    assert _melleklet(kuldott) == [(nev, adat)] and "bela@pelda.hu" in str(kuldott["To"]) and g.uzenetek["sent1"]["threadId"] == "T-uj"


def test_a_kitoltott_fajl_kicserelese_utan_kerdez(hely):
    g = _egy(Gmail())
    P.feljegyez({"draft_id": "r-marta", "csatolmany": "tabla.xlsx", "ellenorizve": True, "xlsx": {}}, b"MASIK")
    assert "azóta megváltozott" in Beszelgetes(hely, g).hiv("Küldd el Mártának!")["ok"][0] and g.kiserlet == 0


def test_a_responder_az_egyszavas_valaszt_a_kapu_elott_ide_adja():
    import inspect
    s = inspect.getsource(responder)
    assert s.index("_piszk.igen_kezel(") < s.index("_bizalom.igen_kezel(")


@pytest.mark.parametrize("szoveg, vart", [
    ("mehet Mártának", "kuld"), ("töltsd ki a mellékletet, és menjen vissza neki", "kuld"), ("mehet vissza", "kuld"),
    ("ne menjen vissza neki", "ne"), ("még ne menjen Mártának", "ne"), ("mehet holnap Mártának", ""), ("oké, mehet", ""),
    ("Márta azt kérte, menjen vissza neki, küldd majd", ""),
])
def test_a_mehet_es_a_menjen_is_utasitas(szoveg, vart):
    assert P.utasitas(szoveg) == vart
