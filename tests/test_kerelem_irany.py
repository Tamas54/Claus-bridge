"""A FABER-KÉRELEM IRÁNYA (2026-12-02, kerelem_irany.py) — melyik repó, és kérelem-e egyáltalán. Modell nélkül.

A két mai eset:
  * #20 „Akkor javítsuk a hibát” — válasz a Feldwebel naptár-üzenetére, `repo: null` → a gépi Faber memoria-rag-nak
    vette; a hiba a Bridge-ben volt. Most: a válasz-láncolat (Bridge-ügynök idézete) → bridge.
  * #21 „Te vagy faber” (kabin, előtte #3473 „Faber, úgy tűnik nem reagalsz”) — kívánság lett belőle. Most: a puszta
    megszólítás ÁLLAPOT, kérelem nem nyílik.
Szabály: a Kommandant kimondott repója dönt; Bridge-ügynök üzenetére adott válasz vagy Bridge-funkció → bridge; a
tudásbázis, a hook, az indexelés → memoria-rag; kétes esetben bridge (nem memoria-rag).
Hálózat és LLM nincs.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import faber_relay
import kerelem_irany as K

ELOTAG = K.IDEZET_ELOTAG
#: A mai #20 szó szerint (a Telegram „Válasz” gombjával; az idézet a Feldwebel naptár-üzenete)
MAI_20 = ("Akkor javítsuk a hibát" + ELOTAG + "🪖 FELDWEBEL · Sonnet 5.5\n\nMindkettő bekerült a naptárba (kedd, "
          "2026. 12. 08.):\n\n1. **⏰ Határidő: tárhely át nem vett irat (LTKEING) átvétele**: egész napos esemény. "
          "Emlékeztető 3 nappal és 1 nappal előtte, reggel 9-kor.\n2. **Sipiviel: előzetes időpont megbeszélésre**: "
          "15:00–16:00, emlékeztető 1 nappal és 1 órával előtte.\n\nAz első próbálkozás időzóna-hiba miatt elbukott, "
          "ezért a másodikat +01:00 időzónával adtam be.\n\n⚠️ Ne…»)")


def _run(c):
    return asyncio.run(c)


# ── 1. A repó ────────────────────────────────────────────────────────────

def test_mai_20_valasz_a_feldwebelnek_bridge():
    assert K.sajat_szoveg(MAI_20) == "Akkor javítsuk a hibát"
    assert K.bridge_valasz(MAI_20)
    assert K.repo_dontes(MAI_20) == "bridge"
    # a felismerő (Haiku) repója nem számít: null és memoria-rag helyett is bridge
    for llm_repo in (None, "memoria-rag"):
        d = K.igazit({"szandek": "kivansag", "szoveg": MAI_20, "repo": llm_repo, "kerelem": None}, MAI_20)
        assert d["szandek"] == "kivansag" and d["repo"] == "bridge"


@pytest.mark.parametrize("fej", ["⭐ LEUTNANT · Sonnet 5.5", "🧭 COORDINATOR", "🤖 ÜGYNÖK · Fontos levelek figyelője",
                                 "🌙 NACHTSCHICHT", "📁 IRATTÁR", "🔭 KIMI · Kimi-K2.7"])
def test_minden_bridge_ugynok_valaszlanca_bridge(fej):
    assert K.repo_dontes("javítsd meg" + ELOTAG + fej + "\n\nvalami nem ment»)") == "bridge"


@pytest.mark.parametrize("szoveg, repo", [
    ("A ChatGPT-export beolvasása a tudásbázisba", "memoria-rag"),
    ("a hook nem hozza a jegyzeteket", "memoria-rag"),
    ("az indexelés lassú éjjel", "memoria-rag"),
    ("javítsd a memoria-rag gyűjtőjét", "memoria-rag"),
    ("Tanítsd meg az Echolotot, hogy a 403-as oldalt is megpróbálja újra", "echolot"),
    ("Tanítsd meg a Studiónak a feliratozást", "studio"),
    ("oldja meg a GKI konjunktúra-indexet, és a KSH táblát", "statdata"),   # a „-index” nem indexelés
    ("a naptárbejegyzés elbukik", "bridge"),
    ("a levél csatolmánya nem megy át", "bridge"),
    ("a kabinban nem látszik a gomb", "bridge"),
    ("a Feldwebel nem tudja beírni", "bridge"),
    ("a tudásbázis-eszköz a Feldwebelnél hibát ad", "bridge"),             # Bridge-eszköz: a Bridge-é
    ("Mozgó verzió kell nekem, javítsd.", "bridge"),                       # kétes: bridge, NEM memoria-rag
    ("", "bridge"),
])
def test_kulcsszo_es_alap(szoveg, repo):
    assert K.repo_dontes(szoveg) == repo


def test_a_kimondott_repo_erosebb_a_valaszlancnal():
    assert K.repo_dontes("ezt a statdatában javítsd" + ELOTAG + "🪖 FELDWEBEL\n\nA KSH-adat hibás»)") == "statdata"


def test_faber_uzenetere_adott_valasz_az_idezetbol_dont():
    """A Faber (🔧) vagy a cli-Claus üzenete nem Bridge-ügynöké: ott az idézet tárgya dönt, alapból bridge."""
    faber = "nézd meg még egyszer" + ELOTAG + "🔧 Faber #15: a tudásbázis gyűjtője kész»)"
    assert not K.bridge_valasz(faber) and K.repo_dontes(faber) == "memoria-rag"
    assert K.repo_dontes("nézd meg" + ELOTAG + "🔧 Faber #3: kész»)") == "bridge"


def test_a_feldwebel_osszefoglaloja_tovabbi_szovegkent():
    assert K.repo_dontes("", "A tudásbázis indexelője kihagyja a PDF-eket") == "memoria-rag"
    assert K.repo_dontes("", "valami nem megy") == "bridge"
    # a Kommandant szava (válasz-lánc) elsőbb, mint a Feldwebel összefoglalója
    assert K.repo_dontes(MAI_20, "a tudásbázisban is nézd meg") == "bridge"


# ── 2. A puszta megszólítás: állapot, nem kérelem ───────────────────────

@pytest.mark.parametrize("szoveg", ["Te vagy faber", "Faber, itt vagy?", "Faber, úgy tűnik nem reagálsz",
                                    "Faber, úgy tűnik nem reagalsz", "Hahó Faber!", "Fáber, élsz?"])
def test_puszta_megszolitas(szoveg):
    assert K.csak_megszolitas(szoveg)
    d = K.igazit({"szandek": "kivansag", "szoveg": szoveg, "repo": None, "kerelem": None}, szoveg)
    assert d["szandek"] == "allapot" and d["kerelem"] is None


@pytest.mark.parametrize("szoveg", ["Faber, javítsd a naptárt", "Faber, itt vagy? Nézd meg a levél-eszközt",
                                    "itt vagy?", "Te vagy az?", "Faber, tanuld meg a KSH-táblát"])
def test_cselekvessel_vagy_nev_nelkul_nem_megszolitas(szoveg):
    assert not K.csak_megszolitas(szoveg)


def test_a_cselekveses_kivansag_kivansag_marad():
    d = K.igazit({"szandek": "kivansag", "szoveg": "x", "repo": None, "kerelem": None}, "Faber, javítsd a naptárt")
    assert d == {"szandek": "kivansag", "szoveg": "x", "repo": "bridge", "kerelem": None}


def test_a_jovahagyas_es_az_onfejleszto_nem_valtozik():
    assert K.igazit({"szandek": "elvet", "repo": None, "kerelem": None}, "Faber, nem")["szandek"] == "elvet"
    d = K.igazit({"szandek": "kivansag", "mod": "fejleszt", "repo": None}, "Faber, te vagy?")
    assert d["szandek"] == "kivansag"
    assert K.igazit(None, "Te vagy faber") is None


def test_igazit_sosem_dob(monkeypatch):
    def bumm(*a, **k):
        raise RuntimeError("bumm")
    monkeypatch.setattr(K, "repo_dontes", bumm)
    sz = {"szandek": "kivansag", "repo": "echolot"}
    assert K.igazit(sz, "Faber, javítsd") == sz



# ── 2b. Jóváhagyás egy Bridge-ügynök üzenetére (12-11) ──────────────────
# A mai három eset: a Kommandant a Feldwebel hívástervezetére a Telegram „Válasz” gombjával felelt. Az idézetben állt a
# „#6-os hívás” / „A #6 tervezet”: a felismerő kérelemszámnak és Faber-jelnek vette, a jóváhagyás a Faberhez ment
# („Faber #6: nincs mit eldönteni”), a hívás nem indult el. (A név kitalált: a repó nyilvános.)
HIVAS_16_15 = ("16:15kor" + ELOTAG + "🪖 FELDWEBEL · Sonnet 5.5\n\nA #6-os hívás tervezetként megvan, és most 16:13 "
               "van. Az időpont (ma 16:20) még a jövőben van, ezért nem kell újraterveznem.\n\n**Ma 16:20, Signalon "
               "hívom X Y-t.**\n\nMondd, hogy **„mehet”**, és jóváhagyom. Ha még az indu…»)")
HIVAS_17_40 = ("Mehet, 17:40-kor" + ELOTAG + "🪖 FELDWEBEL · Sonnet 5.5\n\nAzért nem hívtam, mert a hívás sosem "
               "indult el. Az én hibám.\n\nA #6 tervezet azóta is jóváhagyásra vár, és nem is ütemeztem be. Most 17:35 "
               "van, így a 16:20 régen elmúlt.\n\nHa most hívjam, mondd, hogy **„mehet”**…»)")


@pytest.mark.parametrize("szoveg", [HIVAS_16_15, HIVAS_17_40])
def test_a_feldwebelnek_adott_jovahagyas_a_bridge_e(szoveg):
    assert K.bridge_valasz(szoveg)
    assert K.igazit({"szandek": "jovahagy", "szoveg": szoveg, "repo": None, "kerelem": 6}, szoveg) is None
    assert K.igazit({"szandek": "elvet", "szoveg": szoveg, "repo": None, "kerelem": None}, szoveg) is None


def test_a_kimondott_faber_jel_a_faberhez_viszi_de_a_szam_a_sajat_szavakbol_jon():
    sz = "Faber, mehet" + HIVAS_17_40[len("Mehet, 17:40-kor"):]
    d = K.igazit({"szandek": "jovahagy", "szoveg": sz, "repo": None, "kerelem": 6}, sz)
    assert d["szandek"] == "jovahagy" and d["kerelem"] is None         # a #6 az idézeté, nem a Kommandanté
    sz = "a #41-et élesítsd" + HIVAS_17_40[len("Mehet, 17:40-kor"):]
    d = K.igazit({"szandek": "jovahagy", "szoveg": sz, "repo": None, "kerelem": 6}, sz)
    assert d["szandek"] == "jovahagy" and d["kerelem"] == 41


def test_a_faber_kartyajara_adott_mehet_a_faberhez_megy_a_kartya_szamaval():
    sz = "mehet" + ELOTAG + "🔧 Faber #41: kész, nézd meg — [Mehet] vagy [Mégse]»)"
    assert not K.bridge_valasz(sz)
    d = K.igazit({"szandek": "jovahagy", "szoveg": sz, "repo": None, "kerelem": 41}, sz)
    assert d == {"szandek": "jovahagy", "szoveg": sz, "repo": None, "kerelem": 41}


def test_idezet_nelkuli_jovahagyas_valtozatlan():
    d = K.igazit({"szandek": "jovahagy", "szoveg": "mehet", "repo": None, "kerelem": None}, "mehet")
    assert d["szandek"] == "jovahagy"

# ── 3. Bekötés: a Telegram-út, a kabin Faber-ablaka, a Feldwebel faber-eszköze ──

import server  # noqa: E402

TOKEN = "123:TOKEN"


@pytest.fixture
def telegram(monkeypatch, get_db):
    pushed = []

    async def push(szoveg, *a, **kw):
        pushed.append(szoveg)
    monkeypatch.setattr(server, "get_db", get_db)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setattr(server, "FELDWEBEL_ENABLED", False)
    monkeypatch.setattr(server, "PYRAMID_ENABLED", False)
    return get_db, pushed


def _relay_adat(get_db) -> list[dict]:
    c = get_db()
    try:
        sorok = c.execute("SELECT message FROM messages WHERE recipient = 'faber' ORDER BY id").fetchall()
    finally:
        c.close()
    return [json.loads(faber_relay.ellenoriz(faber_relay.kulcs(TOKEN), r["message"])["adat"]) for r in sorok]


def test_telegram_mai_20_a_bridge_re_megy(monkeypatch, telegram):
    get_db, pushed = telegram

    async def haiku(text, **kw):            # ma ezt adta a felismerő: kívánság, repó nélkül
        return {"szandek": "kivansag", "szoveg": text, "repo": None, "kerelem": None}
    monkeypatch.setattr(server.faber_relay, "szandek", haiku)
    _run(server._handle_telegram_message(MAI_20, "42"))
    [adat] = _relay_adat(get_db)
    assert adat["szandek"] == "kivansag" and adat["repo"] == "bridge"
    assert adat["kommandant_szava"] == "Akkor javítsuk a hibát"
    assert pushed == ["Rendben, szólok a Fabernek, hogy tanulja meg."]


def test_telegram_te_vagy_faber_allapot(monkeypatch, telegram):
    get_db, pushed = telegram

    async def haiku(text, **kw):
        return {"szandek": "kivansag", "szoveg": text, "repo": None, "kerelem": None}
    monkeypatch.setattr(server.faber_relay, "szandek", haiku)
    _run(server._handle_telegram_message("Te vagy faber", "42"))
    [adat] = _relay_adat(get_db)
    assert adat["szandek"] == "allapot" and "kommandant_szava" not in adat
    assert pushed == [faber_relay.NYUGTA["allapot"]]


def test_kabin_faber_ablak_te_vagy_faber_allapot(monkeypatch, get_db):
    """A mai #3474 a kabin Faber-ablakából jött (`forras: kabin`): ott a fel nem ismert szöveg is kívánság lett."""
    import ui_kabin as ui
    monkeypatch.setitem(ui._DEPS, "bot_token", lambda: TOKEN)
    monkeypatch.setitem(ui._DEPS, "get_db", get_db)
    for haiku_valasz in ({"szandek": "kivansag", "szoveg": "x", "repo": None, "kerelem": None}, None):
        async def haiku(text, _v=haiku_valasz, **kw):
            return dict(_v) if _v else None
        monkeypatch.setattr(ui.faber_relay, "szandek", haiku)
        k = SimpleNamespace(nyom={}, tetelek=[])
        _run(ui._faber_kor("Te vagy faber", k))
        assert k.nyom["faber"]["szandek"] == "allapot"
    k = SimpleNamespace(nyom={}, tetelek=[])

    async def haiku2(text, **kw):
        return None
    monkeypatch.setattr(ui.faber_relay, "szandek", haiku2)
    _run(ui._faber_kor("a naptárbejegyzés időzónája hibás, javítsd", k))
    assert k.nyom["faber"] == {"szandek": "kivansag", "repo": "bridge", "kerelem": None}
    adatok = _relay_adat(get_db)
    assert [a["szandek"] for a in adatok] == ["allapot", "allapot", "kivansag"]
    assert adatok[-1]["forras"] == "kabin" and adatok[-1]["repo"] == "bridge"


def test_feldwebel_faber_eszkoze_repo_nelkul_bridge(monkeypatch, get_db):
    from feldwebel import responder
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setattr(responder, "faber_nyitott_azonos", lambda *a, **k: None)
    ctx = SimpleNamespace(get_db=get_db)
    out = json.loads(responder._faber_uzen({"tipus": "kivansag", "szoveg": "A naptárba írás időzóna nélkül elbukik"},
                                           ctx, kor={"chat_id": "42", "text": MAI_20}))
    assert out["ok"]
    responder._faber_uzen({"tipus": "kivansag", "szoveg": "a tudásbázis indexelője kihagyja a PDF-eket"}, ctx,
                          kor={"chat_id": "42", "text": "nézd meg a PDF-eket"})
    responder._faber_uzen({"tipus": "kivansag", "szoveg": "x", "repo": "statdata"}, ctx, kor=None)
    assert [a["repo"] for a in _relay_adat(get_db)] == ["bridge", "memoria-rag", "statdata"]


def test_telegram_mai_hivas_jovahagyas_a_bridge_be_megy(monkeypatch, telegram):
    """A 12-11-i 17:35-ös eset végig a Telegram-úton: a felismerő (Haiku) jóváhagyást és kérelemszámot (6) adott —
    most a Bridge-be (Feldwebel) megy, nem a Faberhez."""
    get_db, pushed = telegram

    async def haiku(text, **kw):
        return {"szandek": "jovahagy", "szoveg": text, "repo": None, "kerelem": 6}
    monkeypatch.setattr(server.faber_relay, "szandek", haiku)
    _run(server._handle_telegram_message(HIVAS_17_40, "42"))
    assert _relay_adat(get_db) == []
    sorok = get_db().execute("SELECT recipient FROM messages").fetchall()
    assert [r["recipient"] for r in sorok] == ["bridge"]
    assert faber_relay.NYUGTA["jovahagy"] not in pushed
