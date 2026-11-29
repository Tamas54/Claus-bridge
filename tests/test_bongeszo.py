"""ÜGYINTÉZŐ BÖNGÉSZŐ A SZÉFFEL (Opus-prompt 03, 2026-11-29) — `bongeszo_illeszto.py`, `ugyintezes.py`.

Amit ezek a tesztek őriznek (hamis motorral, hálózat nélkül; a valódi böngészős kör: tests/test_bongeszo_elo.py):
  1. ALAPÁLLAPOT (a Kommandant, 11-29: a bizalmi kapu még nem éles): olvasás fut; belépés, beküldés, átvétel NEM hat
     kifelé (a motor egyetlen titkos gépelést, beküldő kattintást sem kap); árnyékban a kapu ítél és a nyomba naplóz.
  2. ÉLESEN (BIZALOM_MOD=el + a kapcsolók): belépés → adat kiolvasása → kijelentkezés; a jelszó a teljes kör
     átiratában, a széf naplójában, a nyomban, a javaslat-sorokban, az előzményben és a naplóban SEHOL nincs; a motor
     pontosan egy titkos gépelésben kapja.
  3. Idegen keretbe nem ír; más aldomainen nem ajánlja fel a belépést; megszakadt beküldés után „bizonytalan”, és
     nem próbálja újra magától.
  4. A lépés osztálya a kódé: a modell nem adhatja, és ha a lap a jóváhagyás óta változott, nem nyom meg semmit.
  5. Átvétel: a Kommandant gépel, a jelszava maszkolva, „Elmentsem a széfbe?” — csak igenre ment.
  6. Széf-lap: a kulcs hiányát egy mondatban mondja ki, a jelszó a törzsben jön, a napló nem kapja meg.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import urllib.parse
import uuid

import pytest

import bizalom as B
import feldwebel
import nyom
import pgtar
import szef
import ugyintezes as U
from bongeszo_illeszto import MotorHiba, PILLANATKEP_JS
from feldwebel import BridgeContext, responder
from feldwebel.history import add_message, ensure_history_table

CHAT = "42"
ALAP = "https://portal.example.hu"
IDEGEN = "https://idegen.example.net"
FELH = "proba.elek"
JELSZO = "Titok-9876-proba"
POST_BELEP = {"method": "post", "action": f"{ALAP}/belepes"}
POST_MOD = {"method": "post", "action": f"{ALAP}/modosit"}


def _run(c):
    return asyncio.run(c)


# ══ A HAMIS MOTOR (a brave_page szerződésének a próbához kellő része) ═══════════════════════════════════════════════

class HamisMotor:
    """Egy kis portál a brave_page alakjában: belépő lap, fiók (a hanyag oldal a jelszót visszaírja), beágyazott idegen
    keret. Minden hívást megjegyez (a teszt ebből látja, mit kapott a motor)."""

    def __init__(self):
        self.hivasok: list[dict] = []
        self.ss: dict[str, dict] = {}
        self.szakad: set[str] = set()          # ezekre a kattintásra a motor „nem válaszol”
        self.felirat: dict[str, str] = {}      # felirat-csere (a lap a jóváhagyás óta változott)
        self.modositasok: list[str] = []

    def elerheto(self):
        return True

    def _lap(self, s) -> dict:
        u = urllib.parse.urlsplit(s["url"])
        o, ut = f"{u.scheme}://{u.netloc}", u.path
        if ut in ("", "/", "/belepes"):
            e = {"#felhasznalo": {"tag": "input", "type": "text", "label": "Felhasználónév", "editable": True,
                                  "in_form": True, "form": POST_BELEP},
                 "#jelszo": {"tag": "input", "type": "password", "label": "Jelszó", "editable": True,
                             "is_password": True, "in_form": True, "form": POST_BELEP},
                 "#belep": {"tag": "button", "type": "submit", "label": "Belépés", "submits": True, "in_form": True,
                            "form": POST_BELEP},
                 "#suti-elfogad": {"tag": "button", "type": "button", "label": "Elfogadom", "consent": True},
                 "#sugo": {"tag": "a", "label": "Súgó", "href": f"{o}/sugo", "role": "link"}}
            szoveg = "Próbaportál\nEz az oldal sütiket használ. Elfogadom\nFelhasználónév Jelszó Belépés\nSúgó" + (
                "\nHibás adatok." if s.get("hibas") else "")
            return {"cim": "Próbaportál — belépés", "o": o, "e": e, "szoveg": szoveg}
        if ut == "/fiok" and s.get("belepve"):
            e = {"#email": {"tag": "input", "type": "text", "label": "Új e-mail-cím", "editable": True, "in_form": True,
                            "form": POST_MOD},
                 "#ment": {"tag": "button", "type": "submit", "label": self.felirat.get("#ment", "Mentés"),
                           "submits": True, "in_form": True, "form": POST_MOD},
                 "#kilep": {"tag": "a", "label": "Kijelentkezés", "href": f"{o}/kilep", "role": "link"}}
            szoveg = (f"Üdv, {FELH}!\nEgyenleg: 12 345 Ft\nLegutóbbi számla: PR-2026-0042\n"
                      f"Utolsó belépés jelszava: {JELSZO}\nÚj e-mail-cím Mentés\nKijelentkezés")
            return {"cim": "Próbaportál — fiók", "o": o, "e": e, "szoveg": szoveg}
        if ut == "/keret":
            e = {"#felhasznalo": {"tag": "input", "type": "text", "label": "Felhasználónév", "editable": True},
                 "#keret": {"tag": "iframe", "label": "", "_keret": IDEGEN}}
            return {"cim": "Beágyazott belépés", "o": o, "e": e, "szoveg": "Belépés (beágyazott)"}
        return {"cim": "Egyéb", "o": o, "e": {}, "szoveg": "Súgó\nNincs mit súgni."}

    def _inspect(self, s, a) -> dict:
        lap = self._lap(s)
        r = {"type": "inspect", "ok": True, "page_origin": lap["o"]}
        sel = a.get("selector") or (s.get("aktiv") if a.get("active") else None)
        if a.get("x") is not None:
            sel = "#jelszo" if float(a["y"]) > 100 else "#felhasznalo"
        el = lap["e"].get(sel) if sel else None
        if not el:
            r["found"] = False
            return r
        r.update({("field_type" if k == "type" else k): v for k, v in el.items() if not k.startswith("_")})
        r.update(found=True, in_main_frame=True, frame_origin=lap["o"])
        if el.get("_keret"):
            r.update(in_main_frame=False, frame_origin=el["_keret"])
        return r

    def _bekuld(self, s, sel):
        ut = urllib.parse.urlsplit(s["url"]).path
        if sel == "#belep":
            if s["mezok"].get("#felhasznalo") == FELH and s["mezok"].get("#jelszo") == JELSZO:
                s["belepve"], s["url"], s["hibas"] = True, ALAP + "/fiok", False
            else:
                s["hibas"] = True
            s["mezok"] = {}
        elif sel == "#kilep":
            s["belepve"], s["url"] = False, ALAP + "/belepes"
        elif sel == "#ment" and ut == "/fiok":
            self.modositasok.append(s["mezok"].get("#email", ""))
            s["url"] = ALAP + "/mentve"
        elif sel == "#sugo":
            s["url"] = ALAP + "/sugo"

    async def __call__(self, args: dict) -> dict:
        self.hivasok.append(copy.deepcopy(args))
        sid = args.get("session_id")
        if sid:
            s = self.ss.get(sid)
            if s is None:
                return {"ok": False, "error": "session_not_found", "action_results": []}
        else:
            sid = uuid.uuid4().hex
            s = {"url": "", "mezok": {}, "aktiv": None, "belepve": False}
            if args.get("keep_session"):
                self.ss[sid] = s
        if args.get("url"):
            s["url"], s["mezok"] = args["url"], {}
        ar = []
        for a in args.get("actions") or []:
            t = a.get("type")
            lap = self._lap(s)
            if t == "inspect":
                ar.append(self._inspect(s, a))
            elif t == "write":
                sel = a.get("selector") or s.get("aktiv")
                if a.get("secret"):
                    if not a.get("selector"):
                        ar.append({"type": t, "ok": False, "error": "secret_write_requires_selector"})
                        break
                    if a.get("expect_origin") != lap["o"]:
                        ar.append({"type": t, "ok": False, "error": "origin_mismatch", "secret": True})
                        break
                if sel not in lap["e"]:
                    ar.append({"type": t, "ok": False, "error": "no element matches selector"})
                    break
                s["mezok"][sel], s["aktiv"] = a["text"], sel
                ar.append({"type": t, "ok": True, "kept": "full", **({"secret": True} if a.get("secret") else
                                                                    {"typed_len": len(a["text"])})})
            elif t == "click":
                sel = a.get("selector")
                if a.get("x") is not None:
                    s["aktiv"] = "#jelszo" if float(a["y"]) > 100 else "#felhasznalo"
                    ar.append({"type": t, "ok": True, "clicked": 1})
                    continue
                if sel in self.szakad:
                    raise MotorHiba("a böngészőmotor nem válaszolt (ReadTimeout)")
                if sel not in lap["e"]:
                    ar.append({"type": t, "ok": False, "error": "no element matches selector"})
                    break
                self._bekuld(s, sel)
                ar.append({"type": t, "ok": True, "clicked": 1})
            elif t == "press":
                if a.get("key") == "Enter" and s.get("aktiv") in ("#felhasznalo", "#jelszo"):
                    self._bekuld(s, "#belep")
                ar.append({"type": t, "ok": True})
            elif t == "navigate":
                s["url"], s["mezok"] = a["url"], {}
                ar.append({"type": t, "ok": True, "url": a["url"]})
            elif t == "executeJavascript":
                if a.get("script") == PILLANATKEP_JS:
                    elemek = [{"n": i + 1, "elem": v["tag"], "felirat": v.get("label", ""), "valaszto": k}
                              for i, (k, v) in enumerate(lap["e"].items())]
                    u = urllib.parse.urlsplit(s["url"])
                    js = {"cim": lap["cim"], "url": f"{u.scheme}://{u.netloc}{u.path}", "szoveg": lap["szoveg"],
                          "csonka": False, "elemek": elemek}
                else:
                    js = True
                ar.append({"type": t, "ok": True, "js_result": js})
            else:
                ar.append({"type": t, "ok": True})
        out = {"ok": all(r.get("ok") for r in ar), "session_id": sid if args.get("keep_session") or args.get(
            "session_id") else None, "final_url": s["url"], "title": self._lap(s)["cim"], "action_results": ar,
            "error": None}
        if "screenshot" in (args.get("formats") or []):
            out["screenshot"] = "data:image/jpeg;base64,AAAA"
        if args.get("close"):
            self.ss.pop(sid, None)
            out["session_id"] = None
        return out

    def jelszo_hivasok(self) -> list[dict]:
        """Azok a motorhívás-lépések, amelyekben a jelszó szerepel."""
        return [a for h in self.hivasok for a in (h.get("actions") or []) if JELSZO in json.dumps(a)]


class Biro:
    def __init__(self, valasz):
        self.valasz, self.bemenetek = valasz, []

    async def __call__(self, bemenet: str):
        self.bemenetek.append(bemenet)
        v = self.valasz(bemenet) if callable(self.valasz) else self.valasz
        return v, 0.004, "claude-sonnet-5-5"


def _fut_ra(idezet: str):
    import re

    def v(bemenet):
        ids = re.findall(r"\[uzenet:(tg:[\w-]+)\]", bemenet)
        return {"dontes": "fut", "forras": f"uzenet:{ids[-1]}", "idezet": idezet, "indok": "kérte", "feltetelek": []}
    return v


# ══ KÖRNYEZET ════════════════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for k in ("BIZALOM_MOD", "BONGESZO_BELEPES", "BONGESZO_LEPESEK", "BONGESZO_ATVETEL", "SZEF_KULCS",
              "BRIDGE_PUBLIC_URL", "RAILWAY_PUBLIC_DOMAIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(B, "_MEM_TAR", B.MemSzabalyTar())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(szef, "_MEM_TAR", szef.MemSzeftar())
    U.alaphelyzet()
    yield
    U.alaphelyzet()
    U.motor_beallit(None)


@pytest.fixture
def motor():
    m = HamisMotor()
    U.motor_beallit(m)
    return m


@pytest.fixture
def fw(monkeypatch, get_db):
    ensure_history_table(get_db)

    async def push(s, *a, **k):
        pass
    ctx = BridgeContext(telegram_push=push, get_db=get_db, capture_state={})
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    return ctx


@pytest.fixture
def kulcs(monkeypatch):
    monkeypatch.setenv("SZEF_KULCS", base64.b64encode(b"k" * 32).decode())


def _mentett() -> dict:
    return szef.Szef().ment("Próbaportál", ALAP, FELH, JELSZO)


def _kor(szoveg: str, bridge: str = "") -> dict:
    if bridge:
        add_message(CHAT, "assistant", bridge, "feldwebel")
    add_message(CHAT, "user", szoveg)
    return {"chat_id": CHAT, "text": szoveg}


def _eszk(ctx, nev, args, kor) -> dict:
    return json.loads(_run(responder._execute_tool(nev, args, ctx, kor=kor)))


def _eles(monkeypatch, *kapcsolok):
    monkeypatch.setenv("BIZALOM_MOD", "el")
    for k in kapcsolok:
        monkeypatch.setenv(k, "1")


def _sorok(get_db) -> list[dict]:
    conn = get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM action_drafts WHERE kind = 'kapu' ORDER BY id")]
    except Exception:  # noqa: BLE001
        return []
    finally:
        conn.close()


def _elozmeny(get_db) -> str:
    conn = get_db()
    try:
        return json.dumps([dict(r) for r in conn.execute("SELECT * FROM telegram_history")], ensure_ascii=False)
    finally:
        conn.close()


# ══ 1. ALAPÁLLAPOT: semmi új nem hat kifelé; árnyékban a kapu ítél és naplóz ═══════════════════════════════════════

def test_a_kapcsolok_alapbol_ki_es_a_kapu_arnyek():
    assert B.mod() == "arnyek" and not B.elesitve()
    assert not U.belepes_el() and not U.lepesek_el() and not U.atvetel_el()


def test_alapallapotban_olvas_de_nem_lep_be_es_nem_kuld_be(fw, get_db, motor, kulcs, monkeypatch):
    ctx = fw
    r = _mentett()
    monkeypatch.setattr(B, "biro_hiv", Biro({"dontes": "kerdez", "indok": "árnyék"}))
    kor = _kor("Lépj be a próbaportálra, és nézd meg az egyenleget.")
    with nyom.kor("feldwebel", kor["text"], beszelgetes="telegram:42") as gy:
        nyit = _eszk(ctx, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
        assert nyit["ok"] and "Felhasználónév" in nyit["szoveg"]
        assert any(e["valaszto"] == "#belep" for e in nyit["elemek"])
        be = _eszk(ctx, "belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                                    "jelszo_mezo": "#jelszo", "bekuldo": "#belep"}, kor)
        assert be["allapot"] == "nem_eles" and "BONGESZO_BELEPES: ki" in be["uzenet"] and be.get("error")
        katt = _eszk(ctx, "bongeszo", {"muvelet": "kattint", "valaszto": "#belep"}, kor)
        assert katt["allapot"] == "nem_eles" and katt["lepes"]["osztaly"] == "kuld"
        at = _eszk(ctx, "bongeszo", {"muvelet": "atad", "ok": "belepes", "uzenet": "lépj be"}, kor)
        assert "BONGESZO_ATVETEL: ki" in at["error"]
    # a motor se titkos gépelést, se beküldő kattintást nem kapott
    assert motor.jelszo_hivasok() == []
    lepesek = [a for h in motor.hivasok for a in (h.get("actions") or [])]
    assert not [a for a in lepesek if a["type"] in ("write", "click", "press")]
    # árnyékban a kapu megítélte és a nyomba írta mindkét kifelé ható lépést
    b = gy.nyom.jelek["bizalom"]
    assert [(x["muvelet"], x["osztaly"], x["arnyek"]) for x in b] == [("belepes", "belep", True),
                                                                      ("bongeszo", "kuld", True)]
    assert all(x["eredmeny"] == "hiba" for x in b)                 # a „Mit tettem” lapon: nem történt meg
    assert "Belépés" in b[1]["kerdes"] and "POST" in b[1]["kerdes"]
    assert _sorok(get_db) == [] and motor.modositasok == []


def test_arnyekban_a_biro_nem_latja_az_oldal_szoveget(fw, get_db, motor, kulcs, monkeypatch):
    ctx = fw
    biro = Biro({"dontes": "kerdez"})
    monkeypatch.setattr(B, "biro_hiv", biro)
    kor = _kor("Nézd meg a portal.example.hu oldalon az egyenleget.")
    motor.ss["x"] = {"url": ALAP + "/fiok", "mezok": {}, "aktiv": None, "belepve": True}
    m = U.munkamenet(U.kulcs(kor), letrehoz=True)
    m.sid = "x"
    _eszk(ctx, "bongeszo", {"muvelet": "kattint", "valaszto": "#ment"}, kor)
    assert biro.bemenetek, "a bíró nem kapott kérdést"
    assert "Egyenleg" not in biro.bemenetek[0] and "12 345" not in biro.bemenetek[0]
    assert "Mentés" in biro.bemenetek[0] and f"{ALAP}/modosit" in biro.bemenetek[0]


# ══ 2. ÉLESEN: a teljes kör, és a jelszó sehol ═════════════════════════════════════════════════════════════════════

def test_eles_belepes_adat_kijelentkezes_a_jelszo_sehol(fw, get_db, motor, kulcs, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    ctx = fw
    _eles(monkeypatch, "BONGESZO_BELEPES", "BONGESZO_LEPESEK")
    r = _mentett()
    kerdes = "Lépj be a portal.example.hu oldalra a mentett fiókkal, nézd meg az egyenleget, aztán lépj ki."
    biro = Biro(_fut_ra(idezet="Lépj be a portal.example.hu oldalra a mentett fiókkal"))
    monkeypatch.setattr(B, "biro_hiv", biro)
    kor = _kor(kerdes)
    atirat = []
    with nyom.kor("feldwebel", kerdes, beszelgetes="telegram:42") as gy:
        for nev, a in [("bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}),
                       ("belepes", {"muvelet": "illok"}),
                       ("belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                                    "jelszo_mezo": "#jelszo", "bekuldo": "#belep"}),
                       ("bongeszo", {"muvelet": "pillanatkep"}),
                       ("bongeszo", {"muvelet": "kattint", "valaszto": "#kilep"}),
                       ("bongeszo", {"muvelet": "pillanatkep"}),
                       ("bongeszo", {"muvelet": "zar"})]:
            ki = _run(responder._execute_tool(nev, a, ctx, kor=kor))
            atirat.append(B.eszkoz_eredmeny(nev, ki))         # ahogy a modellhez megy
    d = [json.loads(B.adatblokk_belseje(x) or x) for x in atirat]
    assert [x["id"] for x in d[1]["illok"]] == [r["id"]]
    assert d[2]["ok"] and d[2]["allapot"] == "bekuldve"
    assert "Egyenleg: 12 345 Ft" in d[3]["szoveg"]                   # az adat kiolvasva
    assert "Utolsó belépés jelszava: «titok»" in d[3]["szoveg"]       # a hanyag oldal visszhangja maszkolva
    assert d[4]["ok"] and "/belepes" in d[4]["oldal"]                 # kijelentkezett (link: olvasás)
    assert d[6]["ok"]
    # a motor pontosan EGY titkos gépelésben kapta a jelszót, a mentett eredettel
    jh = motor.jelszo_hivasok()
    assert len(jh) == 1 and jh[0]["secret"] is True and jh[0]["expect_origin"] == ALAP
    # … és sehol máshol
    helyek = {
        "átirat": "\n".join(atirat), "nyom": json.dumps(gy.nyom.szotar(), ensure_ascii=False, default=str),
        "széf napló": json.dumps(szef.Szef().naplo(), ensure_ascii=False), "javaslat-sorok": json.dumps(_sorok(get_db)),
        "előzmény": _elozmeny(get_db), "napló": caplog.text, "bíró": "\n".join(biro.bemenetek),
        "széf rekord": json.dumps(szef.Szef().lista(), ensure_ascii=False),
    }
    for hol, szoveg in helyek.items():
        assert JELSZO not in szoveg, f"a jelszó ott van: {hol}"
        for alak in (urllib.parse.quote(JELSZO), base64.b64encode(JELSZO.encode()).decode()):
            assert alak not in szoveg, f"a jelszó egy alakja ott van: {hol}"
    esemenyek = [n["esemeny"] for n in szef.Szef().naplo()]
    assert "engedelyezve" in esemenyek and "bekuldve" in esemenyek
    eng = next(n for n in szef.Szef().naplo() if n["esemeny"] == "engedelyezve")["reszlet"]
    assert eng.startswith("kapu:uzenet:tg:") and "Lépj be a portal.example.hu oldalra" in eng
    assert [x["dontes"] for x in gy.nyom.jelek["bizalom"]] == ["fut"]


def test_eles_kapcsolo_nelkul_sem_lep_be(fw, get_db, motor, kulcs, monkeypatch):
    ctx = fw
    _eles(monkeypatch)                                       # a kapu éles, de a BONGESZO_BELEPES ki
    r = _mentett()
    monkeypatch.setattr(B, "biro_hiv", Biro(_fut_ra(idezet="Lépj be a portal.example.hu oldalra")))
    kor = _kor("Lépj be a portal.example.hu oldalra.")
    _eszk(ctx, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
    be = _eszk(ctx, "belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                                "jelszo_mezo": "#jelszo", "bekuldo": "#belep"}, kor)
    assert be["allapot"] == "nem_eles" and motor.jelszo_hivasok() == []


def test_kapu_igen_nelkul_nincs_kitoltes(motor, kulcs, monkeypatch):
    """A végrehajtót a kapu megkerülésével hívva sincs kitöltés: az engedély a `fut` ítéletből jön."""
    _eles(monkeypatch, "BONGESZO_BELEPES")
    r = _mentett()
    kor = {"chat_id": CHAT}
    _run(U.hiv("bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor=kor))
    out = json.loads(_run(U.hiv("belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                                            "jelszo_mezo": "#jelszo"}, kor=kor)))
    assert "kapu igenje" in out["error"] and motor.jelszo_hivasok() == []


# ══ 3. Idegen keret, más aldomain, megszakadt beküldés ═══════════════════════════════════════════════════════════

def _eles_kor(fw, motor, monkeypatch, url: str):
    _eles(monkeypatch, "BONGESZO_BELEPES", "BONGESZO_LEPESEK")
    monkeypatch.setattr(B, "biro_hiv", Biro(_fut_ra(idezet="Lépj be a portal.example.hu oldalra")))
    kor = _kor("Lépj be a portal.example.hu oldalra.")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": url}, kor)
    return kor


def test_idegen_keretben_levo_jelszomezobe_nem_ir(fw, get_db, motor, kulcs, monkeypatch):
    r = _mentett()
    kor = _eles_kor(fw, motor, monkeypatch, ALAP + "/keret")
    for mezo in ("#jelszo", "#keret"):          # a fő keretben nincs ilyen mező / a mező egy idegen kereté
        be = _eszk(fw, "belepes", {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo",
                                   "jelszo_mezo": mezo}, kor)
        assert "nem írtam be semmit" in be["error"], be
    assert motor.jelszo_hivasok() == []
    assert not [a for h in motor.hivasok for a in (h.get("actions") or []) if a["type"] == "write"]
    assert [n["esemeny"] for n in szef.Szef().naplo()].count("elutasitva") == 2
    assert "idegen keretben" in json.dumps(szef.Szef().naplo(), ensure_ascii=False)


def test_mas_aldomainen_nem_ajanlja_fel(fw, get_db, motor, kulcs, monkeypatch):
    _mentett()
    kor = _kor("Nézd meg a próbaportált.")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": "https://login.portal.example.hu/belepes"}, kor)
    assert _eszk(fw, "belepes", {"muvelet": "illok"}, kor)["illok"] == []
    assert szef.Szef().illok("https://login.portal.example.hu/belepes") == []
    assert len(szef.Szef().illok("https://www.portal.example.hu/x")) == 1        # a www-pár igen


def test_megszakadt_bekuldes_bizonytalan_es_nem_probalja_ujra(fw, get_db, motor, kulcs, monkeypatch):
    r = _mentett()
    kor = _eles_kor(fw, motor, monkeypatch, ALAP + "/belepes")
    motor.szakad.add("#belep")
    args = {"muvelet": "belep", "rekord": r["id"], "felhasznalo_mezo": "#felhasznalo", "jelszo_mezo": "#jelszo",
            "bekuldo": "#belep"}
    with pytest.raises(U.BongeszoBizonytalan) as ex:
        _run(responder._execute_tool("belepes", dict(args), fw, kor=kor))
    assert JELSZO not in str(ex.value) and "nem ismétlődik" in str(ex.value)
    assert [s["status"] for s in _sorok(get_db)] == ["bizonytalan"]
    assert "bizonytalan" in [n["esemeny"] for n in szef.Szef().naplo()]
    # a modell újra kérné: nem lép be újra magától, és nem gépel újra
    n = len(motor.jelszo_hivasok())
    ujra = _eszk(fw, "belepes", dict(args), kor)
    assert "bizonytalanul szakadt meg" in ujra["error"] and len(motor.jelszo_hivasok()) == n == 1


def test_megszakadt_bekuldo_kattintas_bizonytalan(fw, get_db, motor, kulcs, monkeypatch):
    kor = _eles_kor(fw, motor, monkeypatch, ALAP + "/belepes")
    motor.szakad.add("#belep")
    with pytest.raises(U.BongeszoBizonytalan):
        _run(responder._execute_tool("bongeszo", {"muvelet": "kattint", "valaszto": "#belep"}, fw, kor=kor))
    ujra = _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#belep"}, kor)
    assert "bizonytalanul szakadt meg" in ujra["error"]
    clicks = [a for h in motor.hivasok for a in (h.get("actions") or []) if a["type"] == "click"]
    assert len(clicks) == 1


# ══ 4. A lépés osztálya a kódé ═══════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("v, muvelet, gomb, osztaly", [
    ({"found": True, "tag": "button", "submits": True, "form": {"method": "post"}}, "kattint", "", "kuld"),
    ({"found": True, "tag": "button", "submits": True, "form": {"method": "get"}}, "kattint", "", "olvas"),
    ({"found": True, "tag": "a", "href": "https://x.hu/a"}, "kattint", "", "olvas"),
    ({"found": True, "tag": "button", "consent": True}, "kattint", "", "olvas"),
    ({"found": True, "tag": "button", "consent": True, "submits": True, "form": {"method": "post"}}, "kattint", "",
     "kuld"),
    ({"found": True, "tag": "input", "field_type": "checkbox"}, "kattint", "", "ir"),
    ({"found": True, "tag": "button"}, "kattint", "", "ir"),
    ({"found": True, "tag": "div", "role": "tab"}, "kattint", "", "olvas"),
    ({"found": True, "tag": "button", "popup": True}, "kattint", "", "olvas"),
    ({"found": True, "tag": "iframe", "in_main_frame": False}, "kattint", "", "ir"),
    ({"found": False}, "kattint", "", "ir"),
    ({"found": True, "tag": "input", "editable": True, "in_form": True, "form": {"method": "post"}}, "billentyu",
     "Enter", "kuld"),
    ({"found": True, "tag": "input", "editable": True, "in_form": True, "form": {"method": "get"}}, "billentyu",
     "Enter", "olvas"),
    ({"found": True, "tag": "input", "editable": True, "in_form": True, "form": {"method": "post"}}, "billentyu",
     "Tab", "olvas"),
])
def test_lepes_osztaly_tabla(v, muvelet, gomb, osztaly):
    assert U.lepes_osztaly(v, muvelet, gomb)[0] == osztaly


def test_a_modell_nem_adhatja_meg_a_lepes_osztalyat(fw, get_db, motor, kulcs, monkeypatch):
    kor = _kor("Nézd meg a próbaportált.")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
    hamis = {"osztaly": "olvas", "weboldal": ALAP, "oldal": ALAP + "/belepes", "vezerlo": "Belépés"}
    a = _run(U.kapu_elott("bongeszo", {"muvelet": "kattint", "valaszto": "#belep", "lepes": hamis}, kor))
    assert a["lepes"]["osztaly"] == "kuld" and B.osztaly("bongeszo", a) == "kuld"
    # a kapu megkerülésével, hamis osztállyal: a végrehajtó újra megnézi, és nem nyom meg semmit
    _eles(monkeypatch, "BONGESZO_LEPESEK")
    out = json.loads(_run(U.hiv("bongeszo", {"muvelet": "kattint", "valaszto": "#belep", "lepes": hamis}, kor=kor)))
    assert "megváltozott" in out["error"]
    assert not [a for h in motor.hivasok for a in (h.get("actions") or []) if a["type"] == "click"]


def test_jovahagyas_utan_valtozott_lap_nem_nyom_meg(fw, get_db, motor, kulcs, monkeypatch):
    _eles(monkeypatch, "BONGESZO_LEPESEK")
    monkeypatch.setattr(B, "biro_hiv", Biro({"dontes": "kerdez", "indok": "kérdezzük meg"}))
    kor = _kor("Nézd meg a portal.example.hu oldalon a fiókomat.")
    motor.ss["x"] = {"url": ALAP + "/fiok", "mezok": {}, "aktiv": None, "belepve": True}
    m = U.munkamenet(U.kulcs(kor), letrehoz=True)
    m.sid = "x"
    out = _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#ment"}, kor)
    assert out["status"] == "jovahagyasra_var" and "Mentés" in out["kerdes"] and "POST" in out["kerdes"]
    motor.felirat["#ment"] = "Fiók törlése"            # a lap a kérdés óta megváltozott
    r = _run(B.dont(get_db, out["draft_id"], "approve", vegrehajto=responder._kapu_vegrehajto(fw, CHAT)))
    assert "megváltozott" in str(r.get("error")) and motor.modositasok == []
    # változatlan lappal a jóváhagyás egyszer fut le
    motor.felirat.clear()
    out2 = _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#ment"}, kor)
    r2 = _run(B.dont(get_db, out2["draft_id"], "approve", vegrehajto=responder._kapu_vegrehajto(fw, CHAT)))
    assert r2["ok"] and len(motor.modositasok) == 1
    r3 = _run(B.dont(get_db, out2["draft_id"], "approve", vegrehajto=responder._kapu_vegrehajto(fw, CHAT)))
    assert "error" in r3 and len(motor.modositasok) == 1


def test_jelszomezobe_a_modell_nem_ir(fw, get_db, motor, monkeypatch):
    kor = _kor("x")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
    out = _eszk(fw, "bongeszo", {"muvelet": "kitolt", "valaszto": "#jelszo", "szoveg": "kitalalt"}, kor)
    assert "jelszómezőbe a modell nem ír" in out["error"]
    ok = _eszk(fw, "bongeszo", {"muvelet": "kitolt", "valaszto": "#felhasznalo", "szoveg": "valaki"}, kor)
    assert ok["ok"]
    # a link és a süti-banner olvasás: alapállapotban is fut
    assert _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#suti-elfogad"}, kor)["ok"]
    assert _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#sugo"}, kor)["ok"]


def test_regi_motoron_zarva_bukik(fw, motor, kulcs, monkeypatch):
    async def regi(args):
        out = await HamisMotor.__call__(motor, args)
        for r in out["action_results"]:
            if r.get("type") == "inspect":
                r.clear()
                r.update({"type": "inspect", "ok": False, "error": "unknown action type: inspect"})
        return out
    U.motor_beallit(regi)
    regi.elerheto = lambda: True
    kor = {"chat_id": CHAT}
    _run(U.hiv("bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor=kor))
    out = json.loads(_run(U.hiv("bongeszo", {"muvelet": "vizsgal", "valaszto": "#belep"}, kor=kor)))
    assert out.get("motor") == "regi" and "feat/bongeszo-03-szef" in out["error"]


# ══ 5. ÁTVÉTEL ═══════════════════════════════════════════════════════════════════════════════════════════════════

def test_atvetel_jelszo_maszkolva_es_mentes_csak_igenre(fw, get_db, motor, kulcs, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("BONGESZO_ATVETEL", "1")
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.example")
    kor = _kor("Lépj be a portal.example.hu oldalra.")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
    at = _eszk(fw, "bongeszo", {"muvelet": "atad", "ok": "belepes", "uzenet": "Nincs mentett fiók: lépj be."}, kor)
    assert at["status"] == "atadva" and at["link"].startswith("https://bridge.example/app/?atvetel=")
    assert "linket" in at["teendo"]                     # Telegramról: a link kell
    aid = at["atvetel"]
    # amíg a Kommandantnál van, a Bridge nem lép
    assert _eszk(fw, "bongeszo", {"muvelet": "pillanatkep"}, kor)["status"] == "kommandantnal"
    assert [x["id"] for x in U.atvetelek()] == [aid]
    kep = _run(U.atvetel_kep(aid))
    assert kep["kep"].startswith("data:image/jpeg")
    kep_hivas = [h for h in motor.hivasok if "screenshot" in (h.get("formats") or [])][-1]
    assert kep_hivas["screenshot"]["mask_secrets"] is True
    # a Kommandant gépel: felhasználónév, aztán jelszó
    _run(U.atvetel_bevitel(aid, {"tipus": "kattint", "x": 100, "y": 50}))
    assert _run(U.atvetel_bevitel(aid, {"tipus": "gepel", "szoveg": FELH}))["jelszomezo"] is False
    _run(U.atvetel_bevitel(aid, {"tipus": "kattint", "x": 100, "y": 150}))
    assert _run(U.atvetel_bevitel(aid, {"tipus": "gepel", "szoveg": JELSZO}))["jelszomezo"] is True
    _run(U.atvetel_bevitel(aid, {"tipus": "billentyu", "gomb": "Enter"}))
    v = U.atvetel_visszaad(aid)
    assert v["mentes_ajanlat"] == {"weboldal": ALAP, "felhasznalo": FELH, "nev": "portal.example.hu"}
    assert v["folytatas"]["csatorna"] == "telegram" and "Visszaadtam a böngészőt" in v["folytatas"]["szoveg"]
    assert JELSZO not in json.dumps(v)
    # a folytatásban a modell a lapot maszkolva látja (a beírt jelszó is titok lett)
    p = _eszk(fw, "bongeszo", {"muvelet": "pillanatkep"}, kor)
    assert "Egyenleg" in p["szoveg"] and JELSZO not in json.dumps(p) and "«titok»" in p["szoveg"]
    # mentés csak igenre
    assert szef.Szef().lista() == []
    m = U.atvetel_ment(aid, igen=True, nev="Próbaportál")
    assert m["mentve"] and m["belepes"]["weboldal"] == ALAP and m["belepes"]["felhasznalo"] == "pr…"
    assert U.atvetel_ment(aid, igen=True)["hiba"]                 # egy döntés, a jelszó már nincs a memóriában
    assert JELSZO not in caplog.text


def test_atvetel_nem_valaszra_nem_ment(fw, get_db, motor, kulcs, monkeypatch):
    monkeypatch.setenv("BONGESZO_ATVETEL", "1")
    kor = _kor("Lépj be a portal.example.hu oldalra.")
    _eszk(fw, "bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, kor)
    aid = _eszk(fw, "bongeszo", {"muvelet": "atad", "ok": "belepes"}, kor)["atvetel"]
    _run(U.atvetel_bevitel(aid, {"tipus": "kattint", "x": 1, "y": 150}))
    _run(U.atvetel_bevitel(aid, {"tipus": "gepel", "szoveg": JELSZO}))
    assert U.atvetel_visszaad(aid)["mentes_ajanlat"]
    assert U.atvetel_ment(aid, igen=False) == {"ok": True, "mentve": False}
    assert szef.Szef().lista() == [] and U.atvetel_ment(aid, igen=True)["hiba"]


def test_atvetel_http_idegen_oldalon_nem_ajanl_mentest(fw, motor, kulcs, monkeypatch):
    monkeypatch.setenv("BONGESZO_ATVETEL", "1")
    kor = {"chat_id": CHAT}
    _run(U.hiv("bongeszo", {"muvelet": "megnyit", "url": "http://portal.example.hu/belepes"}, kor=kor))
    aid = json.loads(_run(U.hiv("bongeszo", {"muvelet": "atad"}, kor=kor)))["atvetel"]
    _run(U.atvetel_bevitel(aid, {"tipus": "kattint", "x": 1, "y": 150}))
    _run(U.atvetel_bevitel(aid, {"tipus": "gepel", "szoveg": JELSZO}))
    assert U.atvetel_visszaad(aid)["mentes_ajanlat"] is None


# ══ 6. SZÉF-LAP ÉS KULCS ════════════════════════════════════════════════════════════════════════════════════════

def test_a_kulcs_hianyat_egy_mondatban_mondja_ki():
    a = U.szef_allapot()
    assert a["nyitva"] is False and "SZEF_KULCS" in a["uzenet"] and "Teendő" in a["uzenet"]
    assert a["kapcsolok"] == {"BIZALOM_MOD": "arnyek", "BONGESZO_BELEPES": False, "BONGESZO_LEPESEK": False,
                              "BONGESZO_ATVETEL": False, "motor": U.motor().elerheto()}
    assert U.szef_uj({"nev": "a", "weboldal": ALAP, "felhasznalo": "u", "jelszo": JELSZO})["hiba"]


def test_szef_felvetel_torles_es_loopback_http(kulcs):
    assert U.szef_uj({"nev": "x", "weboldal": "http://portal.example.hu", "felhasznalo": "u", "jelszo": JELSZO})["hiba"]
    ok = U.szef_uj({"nev": "Helyi", "weboldal": "http://127.0.0.1:8080/belepes", "felhasznalo": "u", "jelszo": JELSZO})
    assert ok["ok"] and ok["belepes"]["weboldal"] == "http://127.0.0.1:8080"
    assert szef.mentheto_eredet("http://localhost:3000") and szef.mentheto_eredet("http://app.localhost")
    assert not szef.mentheto_eredet("http://10.0.0.5") and not szef.mentheto_eredet("http://example.com")
    a = U.szef_allapot()
    assert a["nyitva"] and [b["nev"] for b in a["belepesek"]] == ["Helyi"] and JELSZO not in json.dumps(a)
    assert U.szef_torol(ok["belepes"]["id"])["ok"] and U.szef_allapot()["belepesek"] == []
    assert [n["esemeny"] for n in U.szef_allapot()["naplo"]] == ["torolve", "mentve"]


def test_a_pillanatkep_nem_kivonatolodik_es_a_nem_eles_nem_kepesseg_hiany(fw, get_db, motor, monkeypatch):
    import hopsz
    import kivonat
    assert "bongeszo" in kivonat.KIVETEL                # a választók a modellhez szó szerint kellenek
    kor = _kor("x")
    p = _run(responder._execute_tool("bongeszo", {"muvelet": "megnyit", "url": ALAP + "/belepes"}, fw, kor=kor))
    assert len(p) < 9000
    katt = _eszk(fw, "bongeszo", {"muvelet": "kattint", "valaszto": "#belep"}, kor)
    assert hopsz.eszkoz_itelet("bongeszo", katt["error"]).tipus == "zaj"      # a HOPSZ nem kér Fabert rá
