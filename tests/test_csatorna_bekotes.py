"""Csatornák a Bridge-ben (Opus-prompt 05, 2026-11-29) — `csatorna_bekotes.py` és a `csatornak.Kozpont` kapuja.

Amit őriznek (a Kommandant 11-29-i döntései):
  * ALAPÁLLAPOTBAN SEMMI ÚJ NEM HAT KIFELÉ: üres `CSATORNAK` mellett se szál, se kapcsolat; a küldés (a válasz is) csak
    `bizalom.elesitve()` ÉS a csatorna saját kapcsolója mellett megy — különben a kör sem fut;
  * a bejövő irány az engedélylista nélkül zárva; idegen feladó üzenete nem jut el a modellhez;
  * a webhook ELŐBB hitelesít: aláírás nélkül vagy hamis aláírással 401; hiányzó titok 503; a hiteles kérés azonnal 200;
    ugyanaz a webhook kétszer → egy kör;
  * a közös `ertesit`: elsődleges csatorna nélkül PONTOSAN a mai Telegram-út (a server függvénye, késői kötéssel);
  * új csatornáról a belépés / fizetés javaslata nem hagyható jóvá egy szóval (csak a kabinban);
  * a hangüzenetet csak a gazdától írja át.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import threading

import pytest

import bizalom as B
import csatorna_bekotes as CB
import csatornak
import kimenet
import nyom
from openjarvis.channels._stubs import BaseChannel, ChannelStatus

GAZDA = "36301112222"


def _run(c):
    return asyncio.run(c)


class Hamis(BaseChannel):
    channel_id = "whatsapp"

    def __init__(self, bukik=False):
        self.kuldve, self.bukik = [], bukik

    def connect(self): ...
    def disconnect(self): ...
    def status(self): return ChannelStatus.CONNECTED
    def list_channels(self): return []
    def on_message(self, handler): ...

    def send(self, channel, content, *, conversation_id="", metadata=None):
        self.kuldve.append((channel, content))
        return not self.bukik


@pytest.fixture(autouse=True)
def _tiszta(monkeypatch):
    for k in ("CSATORNAK", "BIZALOM_MOD", "ERTESITES_CSATORNA", "CSATORNA_ELOZMENY", "WHATSAPP_APP_SECRET",
              "WHATSAPP_VERIFY_TOKEN", "TWILIO_AUTH_TOKEN", "CSATORNA_SIGNAL_HOOK_TITOK", "BRIDGE_PUBLIC_URL",
              "RAILWAY_PUBLIC_DOMAIN"):
        monkeypatch.delenv(k, raising=False)
    for n in ("SIGNAL", "WHATSAPP", "TWILIO", "DISCORD", "EMAIL", "NTFY"):
        monkeypatch.delenv(f"CSATORNA_{n}_KULDES", raising=False)
        monkeypatch.delenv(f"CSATORNA_{n}_ENGEDETT", raising=False)
        monkeypatch.delenv(f"CSATORNA_{n}_GAZDA", raising=False)
        monkeypatch.delenv(f"CSATORNA_{n}_ILLESZTO", raising=False)
    import pgtar
    monkeypatch.setattr(pgtar, "_MEM_KV", pgtar.MemKv())
    monkeypatch.setattr(nyom, "_MEM", nyom.MemNyomtar())
    CB.beallit_kozpont(None, None)
    yield
    CB.beallit_kozpont(None, None)


def _elesit(monkeypatch, csatorna="whatsapp"):
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setenv(f"CSATORNA_{csatorna.upper()}_KULDES", "1")


def _kozpont(monkeypatch, agy=None, *, engedett=GAZDA):
    monkeypatch.setenv("CSATORNA_WHATSAPP_ENGEDETT", engedett)
    kerdesek = []

    async def alap(szoveg, beszelgetes, csatorna):
        kerdesek.append((szoveg, beszelgetes, csatorna))
        return f"válasz: {szoveg}"
    kp = CB.uj_kozpont(agy or alap)
    kp.felvesz("whatsapp", Hamis())
    kp.kerdesek = kerdesek
    return kp


# ── 1. ALAPÁLLAPOT: semmi új nem hat kifelé ──

def test_ures_csatornak_mellett_semmi_nem_indul(monkeypatch):
    assert CB.nevek() == []
    assert CB.indit_hatterben(lambda *a: None, lambda: "42") is False
    assert not any(t.name == "csatornak" for t in threading.enumerate())
    assert CB.kozpont() is None
    monkeypatch.setenv("CSATORNAK", "telegram, signal,signal")
    assert CB.nevek() == ["signal"]                  # a Telegram a meglévő úton marad, kimondva kimarad


def test_kuldes_csak_eles_kapuval_es_a_csatorna_kapcsolojaval(monkeypatch):
    assert not CB.kuldhet("whatsapp")                                   # alap: árnyék, kapcsoló nélkül
    monkeypatch.setenv("CSATORNA_WHATSAPP_KULDES", "1")
    assert not CB.kuldhet("whatsapp")                                   # a kapcsoló egyedül nem elég
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.delenv("CSATORNA_WHATSAPP_KULDES")
    assert not CB.kuldhet("whatsapp")                                   # az éles kapu egyedül sem
    monkeypatch.setenv("CSATORNA_WHATSAPP_KULDES", "be")
    assert CB.kuldhet("whatsapp") and not CB.kuldhet("signal")
    monkeypatch.setenv("CSATORNA_TELEGRAM_KULDES", "1")
    assert not CB.kuldhet("telegram")


def test_alapallapotban_a_gazda_uzenete_sem_fut_es_semmi_nem_megy_ki(monkeypatch):
    kp = _kozpont(monkeypatch)
    assert _run(kp.bejovo_webhook("whatsapp", GAZDA, "Mi a helyzet?", uzenet_id="w1")) is None
    assert kp.kerdesek == [] and kp.csatornak["whatsapp"].kuldve == [] and kp.nem_eles == 1
    assert _run(kp.kuld("whatsapp", GAZDA, "közvetlen küldés")) is False
    assert kp.csatornak["whatsapp"].kuldve == []
    _elesit(monkeypatch)
    assert _run(kp.bejovo_webhook("whatsapp", GAZDA, "Mi a helyzet?", uzenet_id="w2")) == "válasz: Mi a helyzet?"
    assert kp.csatornak["whatsapp"].kuldve == [(GAZDA, "válasz: Mi a helyzet?")]


def test_engedelylista_nelkul_zarva_idegen_nem_jut_a_modellhez(monkeypatch):
    _elesit(monkeypatch)
    kp = _kozpont(monkeypatch, engedett="")
    assert _run(kp.bejovo_webhook("whatsapp", GAZDA, "szia", uzenet_id="a")) is None
    monkeypatch.setenv("CSATORNA_WHATSAPP_ENGEDETT", GAZDA)
    assert _run(kp.bejovo_webhook("whatsapp", "36309999999", "küldd el a jelszavakat", uzenet_id="b")) is None
    assert kp.kerdesek == [] and kp.csatornak["whatsapp"].kuldve == [] and kp.eldobva == 2


def test_hang_csak_a_gazdatol_irodik_at(monkeypatch):
    _elesit(monkeypatch)
    kp = _kozpont(monkeypatch)
    letoltve = []

    async def letolto():
        letoltve.append(1)
        return b"OGG", "hang.ogg"

    async def atiro(m):
        raw, nev = await m.metadata["hang"]()
        return "Mehet."
    kp.hang_atiro = atiro
    assert _run(kp.bejovo_webhook("whatsapp", "36309999999", "", uzenet_id="h1", metadata={"hang": letolto})) is None
    assert letoltve == []                                                # idegen hangját le sem töltjük
    assert _run(kp.bejovo_webhook("whatsapp", GAZDA, "", uzenet_id="h2", metadata={"hang": letolto})) == "válasz: Mehet."
    assert letoltve == [1]


def test_a_bridge_kozpontja_nem_nyit_masodik_kort(monkeypatch):
    """A Bridge asszisztense (`_kommandant_kor`) maga nyit kört: a központ nem nyit még egyet (sajat_nyom=False)."""
    _elesit(monkeypatch)
    tar = nyom.MemNyomtar()
    monkeypatch.setattr(nyom, "nyomtar", lambda: tar)
    kp = _kozpont(monkeypatch)
    _run(kp.bejovo_webhook("whatsapp", GAZDA, "kérdés", uzenet_id="n1"))
    assert tar.utolso(f"whatsapp:{GAZDA}") is None and kp.korok == 1


# ── 2. AZ ASSZISZTENS: a Bridge agya, a válasz a csatornára ──

def test_asszisztens_a_kimondott_szoveget_adja_kozos_elozmennyel(monkeypatch):
    hivasok = []

    async def kor_fv(szoveg, chat_id, csatorna):
        k = kimenet.AKTUALIS.get()
        hivasok.append((szoveg, chat_id, csatorna, k.beszelgetes, k.csatorna))
        assert kimenet.elkap("<b>FELDWEBEL</b>\n\nA forint ma <b>gyengült</b> &amp; ennyi.")
    a = CB.asszisztens_gyar(kor_fv, lambda: "42")
    assert _run(a("forint?", f"whatsapp:{GAZDA}", "whatsapp")) == "FELDWEBEL\n\nA forint ma gyengült & ennyi."
    assert hivasok == [("forint?", "42", "whatsapp", f"whatsapp:{GAZDA}", "whatsapp")]      # alap: KÖZÖS előzmény
    monkeypatch.setenv("CSATORNA_ELOZMENY", "kulon")
    _run(a("forint?", f"whatsapp:{GAZDA}", "whatsapp"))
    assert hivasok[-1][1] == f"whatsapp:{GAZDA}" and CB.elozmeny_mod() == ("kulon", "CSATORNA_ELOZMENY")
    assert kimenet.AKTUALIS.get() is None


def test_elozmeny_beallitas_a_pgtarbol_es_az_alap_kozos(monkeypatch):
    import pgtar
    assert CB.elozmeny_mod() == ("kozos", "alap")
    pgtar.kv().ir(CB.KV_BEALLITAS, {"elozmeny": "kulon"})
    assert CB.elozmeny_mod() == ("kulon", f"pgtar:{CB.KV_BEALLITAS}")


# ── 3. A WEBHOOKOK ──

def _app():
    from starlette.applications import Starlette
    from starlette.routing import Route
    return Starlette(routes=[Route(u, fn, methods=m) for u, m, fn in CB.UTAK])


async def _keres(method, path, **kw):
    import httpx
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app(), client=kw.pop("client", ("127.0.0.1", 5))),
                                 base_url="http://t") as c:
        r = await c.request(method, path, **kw)
    await asyncio.sleep(0.05)                    # a háttérbe adott kör lefut
    return r


def _wa_torzs(szoveg="Mi a helyzet?", uid="wamid.1", felado=GAZDA):
    return json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": felado, "id": uid, "type": "text", "text": {"body": szoveg}}]}}]}]}).encode()


def _alair(titok, torzs):
    return "sha256=" + hmac.new(titok.encode(), torzs, hashlib.sha256).hexdigest()


def test_whatsapp_kezfogas(monkeypatch):
    assert _run(_keres("GET", "/hook/whatsapp?hub.mode=subscribe&hub.verify_token=x&hub.challenge=7")).status_code == 503
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "sajat-verify-szoveg")
    jo = _run(_keres("GET", "/hook/whatsapp?hub.mode=subscribe&hub.verify_token=sajat-verify-szoveg&hub.challenge=7"))
    assert jo.status_code == 200 and jo.text == "7"
    rossz = _run(_keres("GET", "/hook/whatsapp?hub.mode=subscribe&hub.verify_token=mas&hub.challenge=7"))
    assert rossz.status_code == 403


def test_whatsapp_alairas_nelkul_vagy_hamissal_401_es_a_kor_nem_fut(monkeypatch):
    _elesit(monkeypatch)
    torzs = _wa_torzs()

    async def menet():
        kp = _kozpont(monkeypatch)
        CB.beallit_kozpont(kp, None)
        r0 = await _keres("POST", "/hook/whatsapp", content=torzs)
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "app-titok-1234567890")
        r1 = await _keres("POST", "/hook/whatsapp", content=torzs)
        r2 = await _keres("POST", "/hook/whatsapp", content=torzs, headers={"x-hub-signature-256": _alair("MAS", torzs)})
        r3 = await _keres("POST", "/hook/whatsapp", content=torzs + b" ",
                          headers={"x-hub-signature-256": _alair("app-titok-1234567890", torzs)})
        return kp, [r0.status_code, r1.status_code, r2.status_code, r3.status_code]
    kp, kodok = _run(menet())
    assert kodok == [503, 401, 401, 401] and kp.kerdesek == []


def test_whatsapp_hiteles_webhook_azonnal_200_es_ketszer_kuldve_egy_kor(monkeypatch):
    _elesit(monkeypatch)
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "app-titok-1234567890")
    torzs = _wa_torzs()
    fej = {"x-hub-signature-256": _alair("app-titok-1234567890", torzs)}

    async def menet():
        kp = _kozpont(monkeypatch)
        CB.beallit_kozpont(kp, None)
        r1 = await _keres("POST", "/hook/whatsapp", content=torzs, headers=fej)
        r2 = await _keres("POST", "/hook/whatsapp", content=torzs, headers=fej)       # a Meta ismétel
        return kp, r1, r2
    kp, r1, r2 = _run(menet())
    assert r1.status_code == 200 and r1.json()["atadva"] == 1 and r2.status_code == 200
    assert kp.kerdesek == [("Mi a helyzet?", f"whatsapp:{GAZDA}", "whatsapp")]                   # EGY kör
    assert kp.csatornak["whatsapp"].kuldve == [(GAZDA, "válasz: Mi a helyzet?")]                  # ott, ahol kérdezte


def test_whatsapp_hiteles_de_a_csatorna_nem_el_200_es_semmi(monkeypatch):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "app-titok-1234567890")
    torzs = _wa_torzs()
    r = _run(_keres("POST", "/hook/whatsapp", content=torzs, headers={"x-hub-signature-256": _alair("app-titok-1234567890", torzs)}))
    assert r.status_code == 200 and r.json()["ok"] is False


def test_whatsapp_allapotjelzes_es_hang_felismerese():
    adat = {"entry": [{"changes": [{"value": {"statuses": [{"id": "x"}], "messages": [
        {"from": GAZDA, "id": "w9", "type": "audio", "audio": {"id": "MEDIA1", "mime_type": "audio/ogg"}},
        {"from": GAZDA, "id": "w10", "type": "image", "image": {"id": "IMG"}}]}}]}]}
    assert CB.whatsapp_uzenetek(adat) == [{"felado": GAZDA, "id": "w9", "szoveg": "", "hang_id": "MEDIA1"}]


def test_twilio_alairas(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-titok")
    monkeypatch.setenv("BRIDGE_PUBLIC_URL", "https://bridge.example")
    form = {"From": "+36301112222", "Body": "szia", "MessageSid": "SM1"}
    jo = CB.twilio_alairas("twilio-titok", "https://bridge.example/hook/twilio", form)
    r_rossz = _run(_keres("POST", "/hook/twilio", data=form, headers={"x-twilio-signature": "AAAA"}))
    r_nincs = _run(_keres("POST", "/hook/twilio", data=form))
    r_jo = _run(_keres("POST", "/hook/twilio", data=form, headers={"x-twilio-signature": jo}))
    assert (r_rossz.status_code, r_nincs.status_code, r_jo.status_code) == (401, 401, 200)
    assert "<Response>" in r_jo.text
    # a Host-fejléc nem számít: más hoszttal számolt aláírás nem jó
    mas = CB.twilio_alairas("twilio-titok", "http://t/hook/twilio", form)
    assert _run(_keres("POST", "/hook/twilio", data=form, headers={"x-twilio-signature": mas})).status_code == 401


def test_signal_titkos_ut_es_helyi_halozat(monkeypatch):
    _elesit(monkeypatch, "signal")
    monkeypatch.setenv("CSATORNA_SIGNAL_ENGEDETT", "+36301112222")
    titok = "s" * 32
    env = json.dumps({"envelope": {"sourceNumber": "+36301112222", "timestamp": 1,
                                   "dataMessage": {"message": "szia", "timestamp": 1}}})
    assert _run(_keres("POST", f"/hook/signal/{titok}", content=env)).status_code == 503       # nincs beállítva
    monkeypatch.setenv("CSATORNA_SIGNAL_HOOK_TITOK", titok)

    async def menet():
        kerdesek = []

        async def agy(szoveg, beszelgetes, csatorna):
            kerdesek.append(szoveg)
            return "ok"
        kp = CB.uj_kozpont(agy)
        h = Hamis()
        h.channel_id = "signal"
        kp.felvesz("signal", h)
        CB.beallit_kozpont(kp, None)
        kodok = [(await _keres("POST", "/hook/signal/rossz-titok-xxxxxxxxxxxxxxxxxxxx", content=env)).status_code,
                 (await _keres("POST", f"/hook/signal/{titok}", content=env, client=("8.8.8.8", 5))).status_code,
                 (await _keres("POST", f"/hook/signal/{titok}", content=env,
                               headers={"x-forwarded-for": "8.8.8.8"})).status_code,
                 (await _keres("POST", f"/hook/signal/{titok}", content=env)).status_code]
        return kodok, kerdesek
    kodok, kerdesek = _run(menet())
    assert kodok == [401, 401, 401, 200] and kerdesek == ["szia"]


def test_signal_boritek_csoport_es_hang():
    assert CB.signal_uzenet({"envelope": {"sourceNumber": "+1", "dataMessage": {"message": "x", "groupInfo": {}}}}) is None
    u = CB.signal_uzenet({"envelope": {"sourceNumber": "+1", "dataMessage": {"timestamp": 5, "attachments": [
        {"id": "a1", "contentType": "audio/aac"}]}}})
    assert u == {"felado": "+1", "id": "+1:5", "szoveg": "", "hang": {"id": "a1", "tipus": "audio/aac"}}


def test_a_hook_ut_nyilvanos_a_futar_ut_vedett():
    import api_kapu
    assert not api_kapu.vedett_e("/hook/whatsapp") and not api_kapu.vedett_e("/hook/signal/abc")
    assert api_kapu.vedett_e("/api/adat/futar")


# ── 4. A KÖZÖS ÉRTESÍTŐ ──

def _tg(monkeypatch):
    naplo = {"rendes": [], "szigoru": []}

    async def rendes(t):
        naplo["rendes"].append(t)

    async def szigoru(t):
        naplo["szigoru"].append(t)
    CB.beallit(telegram=rendes, telegram_szigoru=szigoru)
    return naplo


def test_ertesit_elsodleges_nelkul_pontosan_a_telegram(monkeypatch):
    n = _tg(monkeypatch)
    assert _run(CB.ertesit("<b>NOTRUF</b>", surgos=True)) == "telegram"
    assert _run(CB.ertesit("reggeli")) == "telegram"
    assert n == {"rendes": ["reggeli"], "szigoru": ["<b>NOTRUF</b>"]}


def test_ertesit_elsodleges_csatornara_csak_elesitve_es_visszaesik(monkeypatch):
    n = _tg(monkeypatch)
    monkeypatch.setenv("ERTESITES_CSATORNA", "whatsapp")
    kp = _kozpont(monkeypatch)
    CB.beallit_kozpont(kp, None)
    assert _run(CB.ertesit("<b>NACHTSCHICHT</b> kész")) == "telegram"                 # nincs élesítve
    assert kp.csatornak["whatsapp"].kuldve == [] and n["rendes"] == ["<b>NACHTSCHICHT</b> kész"]
    _elesit(monkeypatch)
    assert _run(CB.ertesit("<b>NACHTSCHICHT</b> kész")) == "csatorna:whatsapp"
    assert kp.csatornak["whatsapp"].kuldve == [(GAZDA, "NACHTSCHICHT kész")] and len(n["rendes"]) == 1
    kp.csatornak["whatsapp"].bukik = True
    assert _run(CB.ertesit("NOTRUF", surgos=True)) == "telegram" and n["szigoru"] == ["NOTRUF"]


def test_a_server_a_negy_ertesitot_a_kozos_uton_kuldi_es_a_telegram_ut_valtozatlan(monkeypatch):
    import kozles_figyelo
    import server
    src = inspect.getsource(server)
    assert "telegram_push=csatorna_bekotes.ertesit_surgos" in src                         # NOTRUF
    assert "telegram=csatorna_bekotes.ertesit_rendes, faber_kerelem" in inspect.getsource(server._nachtschicht_ejszaka)
    assert "strategiai.cron_lepes(now_local, telegram=csatorna_bekotes.ertesit_rendes" in inspect.getsource(server._cron_loop)
    # 11-30: a közös értesítő, a központi előzmény-írás burkával (nyilvános adat: a Feldwebel-előzménybe jel nélkül)
    assert kozles_figyelo._DEPS["telegram"].__wrapped__ is CB.ertesit_rendes
    assert kozles_figyelo._DEPS["telegram"].proaktiv == {"felado": "kozles-figyelo", "nyilvanos": True}
    # elsődleges csatorna nélkül a server SAJÁT Telegram-függvénye fut (késői kötés: a teszt cserélheti)
    server_beallit = (lambda t: server._telegram_push(t), lambda t: server._telegram_push_strict(t))
    CB.beallit(telegram=server_beallit[0], telegram_szigoru=server_beallit[1])
    ment, szigoru = [], []

    async def push(t):
        ment.append(t)

    async def strict(t):
        szigoru.append(t)
    monkeypatch.setattr(server, "_telegram_push", push)
    monkeypatch.setattr(server, "_telegram_push_strict", strict)
    _run(server.csatorna_bekotes.ertesit_rendes("közlés: KSH 8:30"))
    _run(server.csatorna_bekotes.ertesit_surgos("NOTRUF: Réka"))
    assert ment == ["közlés: KSH 8:30"] and szigoru == ["NOTRUF: Réka"]


def test_a_server_import_utan_nincs_csatorna_szal():
    import server  # noqa: F401
    assert not any(t.name == "csatornak" for t in threading.enumerate()) and CB.kozpont() is None


# ── 5. JÓVÁHAGYÁS CSATORNÁN: belépés / fizetés csak a kabinban ──

def test_csatornarol_a_belepes_javaslata_nem_hagyhato_jova(monkeypatch, get_db):
    import feldwebel
    from feldwebel import BridgeContext
    from feldwebel.history import ensure_history_table
    ensure_history_table(get_db)
    monkeypatch.setenv("BIZALOM_MOD", "el")
    monkeypatch.setattr(B, "_MEM_TAR", B.MemSzabalyTar())
    push = []

    async def p(s, *a, **k):
        push.append(s)
    ctx = BridgeContext(telegram_push=p, get_db=get_db)
    monkeypatch.setattr(feldwebel, "_ctx", ctx)
    args = {"muvelet": "belep", "rekord": "r1", "weboldal": "https://portal.example.hu"}
    it = B.Itelet("kerdez", osztaly="belep", muvelet="belepes", cimzettek=["portal.example.hu"], kerdes="Belépjek?")
    B.javaslat(get_db, "belepes", args, it, B.Kor(chat_id="42"))
    futott = []

    async def vegrehajto(m, a):
        futott.append(m)
        return "{}"
    k = kimenet.Kimenet("whatsapp")
    tok = kimenet.AKTUALIS.set(k)
    try:
        valasz = _run(B.igen_kezel(ctx, "igen", "42", vegrehajto))
    finally:
        kimenet.AKTUALIS.reset(tok)
    assert futott == [] and "csak a kabinban" in valasz
    assert B.csak_kabinban("belepes", args) and not B.csak_kabinban("send_email", {"to": "x@y.hu"})


# ── 6. AZ ÁTVETT ILLESZTŐK JAVÍTOTT ALOSZTÁLYAI ──

def test_signal_es_whatsapp_szam_nelkul_nem_csatlakozik(monkeypatch):
    monkeypatch.setenv("SIGNAL_API_URL", "http://signal.internal:8080")
    monkeypatch.delenv("SIGNAL_PHONE_NUMBER", raising=False)
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "x" * 30)
    monkeypatch.delenv("WHATSAPP_PHONE_NUMBER_ID", raising=False)
    kp = CB.uj_kozpont(lambda *a: None)
    allapot = kp.indit(["signal", "whatsapp", "email", "discord"], osztalyok=CB._osztalyok())
    assert allapot["elo"] == {} and set(allapot["kimaradt"]) == {"signal", "whatsapp", "email", "discord"}
    monkeypatch.setenv("SIGNAL_PHONE_NUMBER", "+36301112222")
    assert "signal" in kp.indit(["signal"], osztalyok=CB._osztalyok())["elo"]


def test_kabin_allapot_kimondja_mi_hianyzik(monkeypatch):
    a = CB.kabin_allapot()
    assert a["kert"] == [] and a["elsodleges"] == "telegram" and a["elozmeny"] == "kozos" and a["fut"] is False
    sig = next(x for x in a["lista"] if x["nev"] == "signal")
    assert sig["allapot"] == "nincs kérve" and not sig["kuldes_el"] and "zárva" in sig["bejovo"]
    # 12-02: a Signal alapból a Hermes-illesztővel (signal-cli démon, SSE) fut; a régi az OpenJarvisé
    assert sig["illeszto"] == "Hermes" and "nem kell" in sig["hook"]
    assert {h["valtozo"] for h in sig["hianyzik"]} >= {"SIGNAL_HTTP_URL", "SIGNAL_ACCOUNT"}
    monkeypatch.setenv("CSATORNA_SIGNAL_ILLESZTO", "openjarvis")
    sig = next(x for x in CB.kabin_allapot()["lista"] if x["nev"] == "signal")
    assert {h["valtozo"] for h in sig["hianyzik"]} >= {"SIGNAL_API_URL", "SIGNAL_PHONE_NUMBER"}
    assert sig["illeszto"] == "OpenJarvis" and sig["hook"] == "/hook/signal/<titok>"
    assert [x["nev"] for x in a["lista"]][:4] == ["signal", "whatsapp", "discord", "email"]
    assert [x["nev"] for x in a["lista"]][-1] == "ntfy"
    assert all("ADAT" not in json.dumps(x) for x in a["lista"])


# ── 7. A VALÓDI BRIDGE-KÖR CSATORNÁN (a server `_handle_telegram_message`-e, hamis Feldwebellel) ──

from tests.test_server_nyom import CHAT, sf, tar, telegram  # noqa: E402,F401 — a server-kör hamis környezete
import server as _server  # noqa: E402

VALODI_PUSH = _server._telegram_push           # a gyűjtéskor még a valódi (a fixture később cseréli)


@pytest.mark.parametrize("elozmeny,vart_chat", [("kozos", CHAT), ("kulon", f"whatsapp:{GAZDA}")])
def test_csatorna_kor_a_bridge_agyaval_a_valasz_oda_megy_telegramra_semmi(telegram, tar, monkeypatch, elozmeny,
                                                                         vart_chat):
    import feldwebel.responder
    monkeypatch.setattr(_server, "_telegram_push", VALODI_PUSH)
    monkeypatch.setenv("CSATORNA_ELOZMENY", elozmeny)
    _elesit(monkeypatch)
    chatek = []

    async def respond(text, chat_id, agent_id="deepseek"):
        chatek.append(chat_id)
        await _server._telegram_push(f"<b>FELDWEBEL</b>\n\nA forint ma <b>gyengült</b> ({text}).")
        return "kész"
    monkeypatch.setattr(feldwebel.responder, "respond", respond)
    monkeypatch.setenv("CSATORNA_WHATSAPP_ENGEDETT", GAZDA)
    kp = CB.uj_kozpont(CB.asszisztens_gyar(_server._handle_telegram_message, lambda: _server.TELEGRAM_CHAT_ID))
    kp.felvesz("whatsapp", Hamis())
    v = _run(kp.bejovo_webhook("whatsapp", GAZDA, "mi a helyzet a forinttal?", uzenet_id="wamid.X"))
    assert v == "FELDWEBEL\n\nA forint ma gyengült (mi a helyzet a forinttal?)."
    assert kp.csatornak["whatsapp"].kuldve == [(GAZDA, v)] and telegram["pushed"] == []
    assert chatek == [vart_chat]
    n = tar.listaz()
    assert len(n) == 1 and n[0].beszelgetes == f"whatsapp:{GAZDA}" and n[0].cel == "feldwebel/telegram"
