"""CSATORNÁK A BRIDGE-BEN (Opus-prompt 05, 2026-11-29) — a `csatornak.Kozpont` bekötése: indítás, webhook-utak,
közös értesítő, kabin-állapot.

A KOMMANDANT DÖNTÉSEI (11-29)
-----------------------------
* A bizalmi kapu tesztfunkció (`BIZALOM_MOD` alapból `arnyek`). Új csatornán KÜLDENI — a válaszra is értve — csak
  akkor lehet, ha `bizalom.elesitve()` igaz ÉS a csatorna saját kapcsolója be van kapcsolva:
  `CSATORNA_<NÉV>_KULDES=1`. Alapból minden KI. Ha a válasz nem mehet ki, a kör NEM fut (`csatornak.Kozpont`).
* KIVÉTEL — GAZDA-JELZÉS (12-02, `gazda_jelzes.py`; a Kommandant 12-02: „A csatornák közül valamit ki kéne
  próbálni.”): a Kommandant SAJÁT telefonjára (ntfy, a `NTFY_TOPIC`-ra, `CSATORNA_NTFY_KULDES=1`) menő, gépi sablonú,
  TARTALOM NÉLKÜLI jelzés élesített kapu nélkül is megy (`Kozpont.jelez`). A kapu a MÁSNAK menő küldést őrzi; ez olyan,
  mint a Telegram-értesítés neki. Más címzett, más csatorna, a modell szövege → változatlanul ez a `kuldhet` dönt.
  Ma egy használója van: a KABIN-JELZÉS (`kabin_jelzes.py`, `KABIN_JELZES=ntfy`).
* Az ntfy CSAK KIMENŐ (`csatornak.CSAK_KIMENO`): a témára bárki írhat, aki ismeri — onnan nem jön parancs.
* Üres `CSATORNAK` mellett semmi nem indul: se szál, se kapcsolat. A bejövő irány az engedélylista
  (`CSATORNA_<NÉV>_ENGEDETT`) nélkül zárva marad.
* Alap sorrend (`SORREND`): Signal → WhatsApp → Discord → e-mail, amíg a Kommandant mást nem mond.
* Közös előzmény a Telegrammal: alapból KÖZÖS, mint a kabinnál (a Feldwebel ugyanazt a beszélgetést folytatja).
  Beállítás: `CSATORNA_ELOZMENY=kozos|kulon`, vagy a `pgtar.kv` `csatorna_beallitas` kulcsa (`{"elozmeny": …}`).
  A végleges döntés a Kommandanté.
* A Telegram marad a meglévő úton (a Bridge az egyetlen Telegram-csatornagazda: `faber_relay.py`, a 409-es ütközés
  tanulsága): az átvett `telegram.py` itt NEM indul, a `CSATORNAK`-ban a `telegram` név kimondva kimarad.

BEJÖVŐ UTAK (`/hook/<csatorna>`) — minden út ELŐBB hitelesít, csak utána hívja a központot
---------------------------------------------------------------------------------------------
* WhatsApp Cloud API: `GET /hook/whatsapp` a `hub.verify_token` kézfogás (`WHATSAPP_VERIFY_TOKEN`);
  `POST /hook/whatsapp` az `X-Hub-Signature-256` fejléc (HMAC-SHA256 a nyers törzsre az app-titokkal,
  `WHATSAPP_APP_SECRET`).
* Twilio: `POST /hook/twilio`, `X-Twilio-Signature` (HMAC-SHA1 a nyilvános URL-re és a rendezett paraméterekre a
  `TWILIO_AUTH_TOKEN`-nel). A nyilvános cím `BRIDGE_PUBLIC_URL` / `RAILWAY_PUBLIC_DOMAIN` — a Host-fejléc nem számít.
* Signal (`signal-cli-rest-api`): `POST /hook/signal/<titok>` — a titkos útszakasz (`CSATORNA_SIGNAL_HOOK_TITOK`)
  ÉS a helyi hálózat (magánhálózati vagy visszacsatolt forráscím, továbbító proxy fejléce nélkül: a nyilvános él
  felől jövő kérés `X-Forwarded-For`-t hoz).
Hiányzó titok → 503 (zárva bukik, kimondva); hiányzó vagy hamis aláírás → 401; hiteles, de a csatorna nem él → 200
(a szolgáltató ne ismételje), a kör nem fut. A hiteles kérésre AZONNAL 200 megy; a kör a csatorna-szál eseményhurkán,
háttérben fut. Ugyanaz az üzenet kétszer → egy kör (`Kozpont`, üzenetazonosító szerint).

SIGNAL A GÉPRŐL (12-02, `csatorna_signal_gep.py`): a Kommandant SAJÁT Signalja, összekapcsolt eszközként a laptopon
(`~/faber/signal_gep.py`). A gép csak a „Megjegyzés magamnak” üzeneteit engedi fel (`/api/signal-gep/be`, a gép
munkáskulcsával), a válasz a kimenő sorba megy, a gép onnan veszi fel (`/api/signal-gep/ki`). A kör válasza a
GAZDA-VÁLASZ kivételén élesítetlen kapuval is megy (`gazda_jelzes.valasz_szabad`, `CSATORNA_SIGNALGEP_KULDES=1`).

HANG: a WhatsApp `audio` üzenete és a Signal hangmelléklete a meglévő `hang.py` átírójához megy — csak a gazda
üzeneténél (az engedélylista UTÁN tölti le).

JÓVÁHAGYÁS CSATORNÁN: az egyszavas igen / nem a legutóbbi javaslatra minden csatornán ugyanaz az út (a kör a
`_handle_telegram_message`-be fut, a Feldwebel `bizalom.igen_kezel`-je dönt). Belépés, fizetés és széf-művelet csak
a kabinban: a `bizalom.KABIN_OSZTALYOK` javaslata új csatornáról nem hagyható jóvá (`csak_kabinban`).

KIMENŐ (`ertesit`): a NOTRUF, a reggeli helyzet, a Nachtschicht és a közlés-figyelő ezen át szól. Ha nincs beállított
elsődleges csatorna (`ERTESITES_CSATORNA`), PONTOSAN a mai Telegram-út fut (ugyanaz a függvény). Ha van, és a küldés
élesítve, oda megy (a címzett `CSATORNA_<NÉV>_GAZDA`, vagy az engedélylista első tagja); ha nem megy ki, Telegramra
esik vissza. `surgos=True` (NOTRUF): a visszaesés a szigorú Telegram-út (bukásnál dob).

HERMES-ILLESZTŐK (12-02, Hermes-átvétel „CSATORNÁK”, `csatorna_hermes.py`): a Signal, a WhatsApp, az SMS (`twilio`), az
e-mail és az új `ntfy` alapból a Hermes Agent illesztőjével fut (`CSATORNA_<NÉV>_ILLESZTO=openjarvis`: a régi). A
webhookos Hermes-illesztő (WhatsApp, SMS) a kérést a mi utunk hitelesítése UTÁN, háttérben kapja (és maga is
ellenőriz). A Hermes-Signal a signal-cli démonhoz kapcsolódik (SSE): a `/hook/signal/<titok>` út csak az OpenJarvis-módé.

AZ ÁTVETT ILLESZTŐK HIBÁI (vékony alosztály itt; az upstreamnek visszaküldendő):
  * `SignalChannel.connect` csak az URL-t nézi: telefonszám nélkül „connected”, a küldés `"number": ""`-val bukik.
  * `WhatsAppChannel.connect` csak a tokent nézi: `WHATSAPP_PHONE_NUMBER_ID` nélkül a küldési URL `…//messages`.
  * Mindkettő `send`-je a hibát `debug` szinten nyeli el.
  * `EmailChannel`: a `smtp_host` / `imap_host` nem jön környezeti változóból; a bejövő irány a hamisítható `From`
    fejlécre engedélyez (SPF/DKIM nélkül), és a postafiók MINDEN olvasatlan levelét olvasottra állítja. A Bridge-ben
    ezért csak kimenő (`BridgeEmail`): a bejövő irány kimondva zárva.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html as html_mod
import ipaddress
import json
import logging
import os
import re
import threading
from typing import Awaitable, Callable

import atvett  # noqa: F401 — az `openjarvis` csomag importálhatósága
import bizalom
import csatorna_hermes
import csatorna_signal_gep
import csatornak
import pgtar

logger = logging.getLogger("csatorna_bekotes")

#: A Kommandant alap sorrendje (11-29), amíg mást nem mond. A Twilio (SMS) a webhookos csatornák között van.
SORREND = ("signal", "whatsapp", "discord", "email")
WEBHOOKOS = ("whatsapp", "signal", "twilio")
NEV = {"signal": "Signal", "whatsapp": "WhatsApp", "discord": "Discord", "email": "E-mail", "twilio": "SMS (Twilio)",
       "ntfy": "ntfy (push a telefonra)", "signal-gep": "Signal — a saját fiókod, a gépen át (Megjegyzés magamnak)"}
#: A kabin listája: az alap sorrend, utána a többi bekötött csatorna.
KABIN_LISTA = SORREND + ("signal-gep", "twilio", "ntfy")
#: A Telegram a meglévő úton marad: az átvett illesztő mellé nem indul.
KIZART = frozenset({"telegram", "whatsapp_baileys"})
KV_BEALLITAS = "csatorna_beallitas"
IGEN_ERTEKEK = ("1", "be", "igen", "true", "on")

#: Ami a csatornához hiányozhat, és mi a teendő — a kabin ebből mondja ki (a Kommandant jelenlétét kérő lépések).
KELL: dict[str, list[tuple[str, str]]] = {
    "signal": [
        ("SIGNAL_API_URL", "a signal-cli-rest-api szolgáltatás címe (helyi hálózaton, pl. Railway-belső cím)"),
        ("SIGNAL_PHONE_NUMBER", "a Bridge Signal-száma — regisztrálni kell a signal-cli-rest-api-ban (SMS- vagy "
                                "hívás-kód a Kommandant telefonjára: a jelenléte kell)"),
        ("CSATORNA_SIGNAL_HOOK_TITOK", "a webhook titkos útszakasza (véletlen, legalább 24 jel); a továbbító ide "
                                       "POST-olja a borítékot: /hook/signal/<titok>"),
    ],
    "whatsapp": [
        ("WHATSAPP_ACCESS_TOKEN", "Meta Business-fiók + WhatsApp-app, tartós (rendszerfelhasználói) hozzáférési kulcs"),
        ("WHATSAPP_PHONE_NUMBER_ID", "a WhatsApp-szám azonosítója a Meta fejlesztői felületén"),
        ("WHATSAPP_APP_SECRET", "az app titka (az aláírás-ellenőrzéshez) — a Meta fejlesztői felületéről"),
        ("WHATSAPP_VERIFY_TOKEN", "saját véletlen szöveg; ugyanezt kell beírni a Meta webhook-beállításába "
                                  "(cím: https://<bridge>/hook/whatsapp)"),
    ],
    "twilio": [
        ("TWILIO_ACCOUNT_SID", "Twilio-fiók"), ("TWILIO_AUTH_TOKEN", "Twilio-fiók (az aláírás-ellenőrzéshez is)"),
        ("TWILIO_PHONE_NUMBER", "Twilio-szám; a bejövő SMS webhookja: https://<bridge>/hook/twilio"),
    ],
    "discord": [("DISCORD_BOT_TOKEN", "Discord-bot a Developer Portalon, meghívva a Kommandant szerverére")],
    "signal-gep": [("CSATORNA_SIGNALGEP_ENGEDETT", "a Kommandant Signal-száma (+36…): a gépen az összekapcsolás után a "
                                                   "`signal_gep.py szam` írja ki")],
    "email": [("EMAIL_SMTP_HOST", "SMTP-kiszolgáló (csak kimenő)"), ("EMAIL_USERNAME", "a küldő fiók"),
              ("EMAIL_PASSWORD", "alkalmazásjelszó")],
}
#: Új függőség, ami nélkül a csatorna nem indul (a requirements.txt-ben NINCS — a Kommandant döntése).
CSOMAG = {"discord": ("discord", "discord.py"), "twilio": ("twilio", "twilio")}


# ══ 1. BEÁLLÍTÁSOK ══════════════════════════════════════════════════════════════════════════════════════════════

def kapcsolo(nev: str) -> bool:
    return (os.environ.get(nev) or "").strip().lower() in IGEN_ERTEKEK


def kuldes_valtozo(csatorna: str) -> str:
    return f"CSATORNA_{csatornak.env_nev(csatorna)}_KULDES"


def kuldhet(csatorna: str) -> bool:
    """Új csatornán küldeni (a válasz is ez) csak élesített kapuval ÉS a csatorna saját kapcsolójával lehet."""
    return csatorna not in KIZART and bizalom.elesitve() and kapcsolo(kuldes_valtozo(csatorna))


def nevek() -> list[str]:
    """A `CSATORNAK` csatornái (vesszővel). Üres = semmi nem indul. A Telegram kimondva kimarad."""
    ki = []
    for n in (os.environ.get("CSATORNAK") or "").split(","):
        n = n.strip().lower()
        if not n or n in ki:
            continue
        if n in KIZART:
            logger.warning("csatorna_bekotes: a %r a meglévő úton marad (a Bridge az egyetlen gazdája) — kihagyva", n)
            continue
        ki.append(n)
    return ki


def _kv_beallitas() -> dict:
    try:
        b = pgtar.kv().olvas(KV_BEALLITAS) or {}
        return b if isinstance(b, dict) else {}
    except Exception as e:  # noqa: BLE001 — a beállítás hiánya: az alap él
        logger.warning("csatorna_bekotes: a beállítás nem olvasható (%s) — az alap él", type(e).__name__)
        return {}


def elozmeny_mod() -> tuple[str, str]:
    """(`kozos` | `kulon`, honnan). Alapból KÖZÖS a Telegrammal, mint a kabin."""
    env = (os.environ.get("CSATORNA_ELOZMENY") or "").strip().lower()
    if env in ("kozos", "kulon"):
        return env, "CSATORNA_ELOZMENY"
    kv = str(_kv_beallitas().get("elozmeny") or "").strip().lower()
    if kv in ("kozos", "kulon"):
        return kv, f"pgtar:{KV_BEALLITAS}"
    return "kozos", "alap"


def elsodleges() -> str:
    """A Kommandant elsődleges értesítő csatornája (`ERTESITES_CSATORNA`); üres = a Telegram (a mai út)."""
    n = (os.environ.get("ERTESITES_CSATORNA") or "").strip().lower()
    return "" if not n or n == "telegram" or n in KIZART else n


def gazda(csatorna: str) -> str:
    """A Kommandant címe a csatornán: `CSATORNA_<NÉV>_GAZDA`, különben az engedélylista első tagja; az ntfy-n (csak
    kimenő, engedélylista nélkül) a `NTFY_TOPIC` téma."""
    g = (os.environ.get(f"CSATORNA_{csatornak.env_nev(csatorna)}_GAZDA") or "").strip()
    if g:
        return g
    lista = [s.strip() for s in (os.environ.get(f"CSATORNA_{csatornak.env_nev(csatorna)}_ENGEDETT") or "").split(",")
             if s.strip()]
    if not lista and csatorna == "ntfy":
        return (os.environ.get("NTFY_TOPIC") or "").strip()
    return lista[0] if lista else ""


def hianyzik(csatorna: str) -> list[dict]:
    """A csatornához hiányzó beállítás és csomag, a teendővel. Titkot nem ír ki (csak a nevét). A Hermes-módban futó
    csatornánál a Hermes-illesztő igénye (`csatorna_hermes.KELL`)."""
    if csatorna_hermes.illeszto(csatorna) == "hermes":
        return csatorna_hermes.hianyzik(csatorna)
    ki = [{"valtozo": v, "teendo": t} for v, t in KELL.get(csatorna, []) if not (os.environ.get(v) or "").strip()]
    cs = CSOMAG.get(csatorna)
    if cs:
        try:
            __import__(cs[0])
        except ImportError:
            ki.append({"valtozo": f"csomag: {cs[1]}", "teendo": f"új függőség a requirements.txt-be ({cs[1]})"})
    return ki


# ══ 2. VÉKONY ALOSZTÁLYOK az átvett illesztők fölé (az átvett kód változatlan) ═══════════════════════════════════

def _osztalyok() -> dict:
    from openjarvis.channels._stubs import ChannelStatus
    from openjarvis.channels.email_channel import EmailChannel
    from openjarvis.channels.signal_channel import SignalChannel
    from openjarvis.channels.whatsapp import WhatsAppChannel

    class BridgeSignal(SignalChannel):
        """Telefonszám nélkül nem „connected” (upstream: csak az URL-t nézi)."""

        def connect(self) -> None:
            super().connect()
            if not self._phone_number:
                logger.warning("csatorna_bekotes: Signal — nincs SIGNAL_PHONE_NUMBER")
                self._status = ChannelStatus.ERROR

    class BridgeWhatsApp(WhatsAppChannel):
        """A számazonosító nélkül nem „connected” (upstream: csak a tokent nézi)."""

        def connect(self) -> None:
            super().connect()
            if not self._phone_number_id:
                logger.warning("csatorna_bekotes: WhatsApp — nincs WHATSAPP_PHONE_NUMBER_ID")
                self._status = ChannelStatus.ERROR

    class BridgeEmail(EmailChannel):
        """CSAK KIMENŐ: a beállítás környezeti változóból; az IMAP-figyelő nem indul (a `From` hamisítható, és az
        upstream minden olvasatlan levelet olvasottra állítana)."""

        def __init__(self, **kw) -> None:
            super().__init__(smtp_host=kw.pop("smtp_host", "") or os.environ.get("EMAIL_SMTP_HOST", ""),
                             smtp_port=int(kw.pop("smtp_port", 0) or os.environ.get("EMAIL_SMTP_PORT") or 587), **kw)

        def connect(self) -> None:
            if not self._smtp_host or not self._username:
                self._status = ChannelStatus.ERROR
                return
            self._status = ChannelStatus.CONNECTED

        def on_message(self, handler) -> None:
            logger.info("csatorna_bekotes: az e-mail csatorna bejövő iránya zárva (csak kimenő)")

    return {"signal": BridgeSignal, "whatsapp": BridgeWhatsApp, "email": BridgeEmail,
            "signal-gep": csatorna_signal_gep.SignalGepCsatorna}


# ══ 3. AZ ASSZISZTENS (a Bridge agya csatornán) ═══════════════════════════════════════════════════════════════════

def sima_szoveg(tetelek: list[dict]) -> str:
    """A kör kimondott szövegei (Telegram-HTML) → sima szöveg a csatornának."""
    reszek = []
    for t in tetelek or []:
        s = str(t.get("html") or "")
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
        s = re.sub(r"<[^>]+>", "", s)
        s = html_mod.unescape(s).strip()
        if s:
            reszek.append(s)
    return "\n\n".join(reszek)


def asszisztens_gyar(kor_fv: Callable[..., Awaitable], chat_id_fv: Callable[[], str]):
    """`kor_fv(szoveg, chat_id, csatorna)`: a Bridge köre (`server._handle_telegram_message`, a nyommal együtt).
    A kimondott szavak egy `Kimenet`-be mennek (nem Telegramra), a válasz ezek sima szövege."""
    import kimenet

    async def asszisztens(szoveg: str, beszelgetes: str, csatorna: str) -> str:
        k = kimenet.Kimenet(csatorna)
        k.beszelgetes = beszelgetes             # a kör nyoma ehhez a beszélgetéshez köt (`signal:<feladó>`)
        mod, _ = elozmeny_mod()
        chat_id = (chat_id_fv() or "web") if mod == "kozos" else beszelgetes
        tok = kimenet.AKTUALIS.set(k)
        try:
            await kor_fv(szoveg, chat_id, csatorna)
        finally:
            k.nyitva = False
            kimenet.AKTUALIS.reset(tok)
        return sima_szoveg(k.tetelek)
    return asszisztens


async def hang_atiro(m) -> str:
    """A hangüzenet → szöveg (a `hang.py` átírója, a Studióban). `m.metadata["hang"]`: async () → (bájtok, név)."""
    import hang
    letolto = (m.metadata or {}).get("hang")
    raw, nev = await letolto()
    return await hang.atir(raw, nev)


# ══ 4. A KÖZPONT (saját szálon, saját eseményhurokkal — mint a Telegram-lekérdező) ════════════════════════════════

_KOZPONT: "csatornak.Kozpont | None" = None
_HUROK: asyncio.AbstractEventLoop | None = None
_INDULT = threading.Event()


def kozpont() -> "csatornak.Kozpont | None":
    return _KOZPONT


def beallit_kozpont(k, hurok=None) -> None:
    """Teszthez és a szál indításához: a futó központ és a hurka."""
    global _KOZPONT, _HUROK
    _KOZPONT, _HUROK = k, hurok


def uj_kozpont(asszisztens) -> "csatornak.Kozpont":
    return csatornak.Kozpont(asszisztens, kuldhet=kuldhet, sajat_nyom=False, hang_atiro=hang_atiro)


def indit_hatterben(kor_fv, chat_id_fv) -> bool:
    """A szerver indulásakor. Üres `CSATORNAK` → semmi (se szál, se kapcsolat). Igaz, ha a szál elindult."""
    n = nevek()
    if not n:
        logger.info("csatorna_bekotes: CSATORNAK üres — új csatorna nem indul")
        return False
    if any(t.name == "csatornak" and t.is_alive() for t in threading.enumerate()):
        logger.warning("csatorna_bekotes: a csatorna-szál már fut — második indítás kihagyva")
        return False

    def _fut():
        hurok = asyncio.new_event_loop()
        asyncio.set_event_loop(hurok)
        kp = uj_kozpont(asszisztens_gyar(kor_fv, chat_id_fv))

        async def _start():         # 12-02: a Hermes-illesztők (aszinkron) is; a háttérkör az újraküldő
            return await kp.indit_async(n, osztalyok={**_osztalyok(), **csatorna_hermes.osztalyok(n)}, hatter=True)
        allapot = hurok.run_until_complete(_start())
        beallit_kozpont(kp, hurok)
        _INDULT.set()
        logger.info("csatorna_bekotes: csatornák — él: %s · kimaradt: %s · küldés élesítve: %s",
                    ", ".join(allapot["elo"]) or "—", ", ".join(allapot["kimaradt"]) or "—",
                    ", ".join(c for c in allapot["elo"] if kuldhet(c)) or "egyiken sem")
        hurok.run_forever()

    threading.Thread(target=_fut, daemon=True, name="csatornak").start()
    return True


def _atad(coro) -> bool:
    """A kör a központ hurkán, háttérben (a webhook nem vár rá). Igaz, ha átadtuk."""
    if _KOZPONT is None:
        coro.close()
        return False
    if _HUROK is not None and _HUROK.is_running():
        asyncio.run_coroutine_threadsafe(coro, _HUROK)
        return True
    try:
        asyncio.get_running_loop().create_task(coro)        # teszt: egy hurkon fut minden
        return True
    except RuntimeError:
        coro.close()
        return False


# ══ 5. HITELESÍTÉS ════════════════════════════════════════════════════════════════════════════════════════════════

def whatsapp_alairas_ok(titok: str, torzs: bytes, fejlec: str) -> bool:
    if not titok or not fejlec or not fejlec.startswith("sha256="):
        return False
    vart = hmac.new(titok.encode(), torzs, hashlib.sha256).hexdigest()
    return hmac.compare_digest(vart, fejlec[7:].strip().lower())


def twilio_alairas(titok: str, url: str, parameterek: dict) -> str:
    adat = url + "".join(f"{k}{parameterek[k]}" for k in sorted(parameterek))
    return base64.b64encode(hmac.new(titok.encode(), adat.encode(), hashlib.sha1).digest()).decode()


def twilio_alairas_ok(titok: str, url: str, parameterek: dict, fejlec: str) -> bool:
    if not titok or not fejlec:
        return False
    return hmac.compare_digest(twilio_alairas(titok, url, parameterek), fejlec.strip())


def helyi_halozat(request) -> bool:
    """A kérés a helyi hálózatból jön-e: magánhálózati / visszacsatolt forráscím, és NEM a nyilvános él felől
    (továbbító proxy fejléce nélkül)."""
    if request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip") or request.headers.get("forwarded"):
        return False
    host = (request.client.host if request.client else "") or ""
    try:
        cim = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return cim.is_private or cim.is_loopback


def _nyilvanos_url(request) -> str:
    alap = (os.environ.get("BRIDGE_PUBLIC_URL") or "").strip().rstrip("/")
    if not alap and (os.environ.get("RAILWAY_PUBLIC_DOMAIN") or "").strip():
        alap = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip().strip("/")
    if not alap:
        alap = str(request.base_url).rstrip("/")
    return alap + request.url.path


# ══ 6. A WEBHOOK-UTAK ═════════════════════════════════════════════════════════════════════════════════════════════

def _json(d: dict, kod: int = 200):
    from starlette.responses import JSONResponse
    return JSONResponse(d, status_code=kod)


def _el(csatorna: str) -> bool:
    return _KOZPONT is not None and csatorna in _KOZPONT.csatornak


async def _whatsapp_media(media_id: str) -> tuple[bytes, str]:
    import httpx
    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
    fej = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://graph.facebook.com/v21.0/{media_id}", headers=fej)
        r.raise_for_status()
        meta = r.json()
        r2 = await c.get(meta["url"], headers=fej)
        r2.raise_for_status()
    ext = (meta.get("mime_type") or "audio/ogg").split(";")[0].split("/")[-1] or "ogg"
    return r2.content, f"whatsapp-hang.{ext}"


def whatsapp_uzenetek(adat: dict) -> list[dict]:
    """A WhatsApp-webhook törzséből a bejövő üzenetek: {felado, id, szoveg, hang_id}. Az állapotjelzés kimarad."""
    ki = []
    for entry in (adat or {}).get("entry") or []:
        for ch in entry.get("changes") or []:
            for m in (ch.get("value") or {}).get("messages") or []:
                tipus = m.get("type")
                szoveg = (m.get("text") or {}).get("body", "") if tipus == "text" else ""
                if tipus == "button":
                    szoveg = (m.get("button") or {}).get("text", "")
                hang_id = (m.get("audio") or {}).get("id", "") if tipus == "audio" else ""
                if szoveg or hang_id:
                    ki.append({"felado": str(m.get("from") or ""), "id": str(m.get("id") or ""),
                               "szoveg": szoveg, "hang_id": hang_id})
    return ki


async def hook_whatsapp(request):
    from starlette.responses import PlainTextResponse
    if request.method == "GET":
        vart = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
        q = request.query_params
        if not vart:
            return _json({"hiba": "a WhatsApp-webhook nincs beállítva (WHATSAPP_VERIFY_TOKEN)"}, 503)
        if q.get("hub.mode") == "subscribe" and hmac.compare_digest(q.get("hub.verify_token", ""), vart):
            return PlainTextResponse(q.get("hub.challenge", ""))
        return _json({"hiba": "hibás kézfogás"}, 403)
    titok = os.environ.get("WHATSAPP_APP_SECRET", "")
    if not titok:
        return _json({"hiba": "a WhatsApp-webhook nincs beállítva (WHATSAPP_APP_SECRET)"}, 503)
    torzs = await request.body()
    if not whatsapp_alairas_ok(titok, torzs, request.headers.get("x-hub-signature-256", "")):
        logger.warning("csatorna_bekotes: WhatsApp-webhook hamis vagy hiányzó aláírással — 401")
        return _json({"hiba": "hibás aláírás"}, 401)
    try:
        adat = json.loads(torzs or b"{}")
    except ValueError:
        return _json({"hiba": "nem JSON"}, 400)
    uzenetek = whatsapp_uzenetek(adat)
    if not _el("whatsapp"):
        logger.warning("csatorna_bekotes: WhatsApp-üzenet jött (%d), de a csatorna nem él — kihagyva", len(uzenetek))
        return _json({"ok": False, "ok_szoveg": "a csatorna nem él"})
    if csatorna_hermes.hermes_e(_KOZPONT, "whatsapp"):       # 12-02: a Hermes-illesztő kapja (háttérben, a hurkán)
        csatorna_hermes.webhook_tovabb(_KOZPONT, "whatsapp", request, torzs, _HUROK)
        return _json({"ok": True, "atadva": len(uzenetek)})
    for u in uzenetek:
        meta = {"hang": (lambda mid=u["hang_id"]: _whatsapp_media(mid))} if u["hang_id"] else {}
        _atad(_KOZPONT.bejovo_webhook("whatsapp", u["felado"], u["szoveg"], uzenet_id=u["id"], metadata=meta))
    return _json({"ok": True, "atadva": len(uzenetek)})


async def _signal_melleklet(mid: str, tipus: str) -> tuple[bytes, str]:
    import httpx
    url = os.environ.get("SIGNAL_API_URL", "").rstrip("/")
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{url}/v1/attachments/{mid}")
        r.raise_for_status()
    return r.content, f"signal-hang.{(tipus or 'audio/aac').split('/')[-1].split(';')[0] or 'aac'}"


def signal_uzenet(adat: dict) -> dict | None:
    """A signal-cli borítéka (`envelope`) → {felado, id, szoveg, hang}. Csoport- és nem-szöveges esemény: None."""
    env = (adat or {}).get("envelope") or {}
    dm = env.get("dataMessage") or {}
    if not dm or "groupInfo" in dm or "groupV2" in dm:      # a csoportüzenet sosem a Kommandant személyes kérése
        return None
    felado = str(env.get("sourceNumber") or env.get("source") or "")
    hang = next(({"id": a.get("id"), "tipus": a.get("contentType")} for a in dm.get("attachments") or []
                 if str(a.get("contentType") or "").startswith("audio/") and a.get("id")), None)
    szoveg = str(dm.get("message") or "")
    if not felado or (not szoveg and not hang):
        return None
    return {"felado": felado, "id": f"{felado}:{dm.get('timestamp') or env.get('timestamp') or ''}",
            "szoveg": szoveg, "hang": hang}


async def hook_signal(request):
    titok = os.environ.get("CSATORNA_SIGNAL_HOOK_TITOK", "")
    if len(titok) < 24:
        return _json({"hiba": "a Signal-webhook nincs beállítva (CSATORNA_SIGNAL_HOOK_TITOK, legalább 24 jel)"}, 503)
    if not hmac.compare_digest(str(request.path_params.get("titok") or ""), titok) or not helyi_halozat(request):
        logger.warning("csatorna_bekotes: Signal-webhook rossz útszakasszal vagy nem a helyi hálózatból — 401")
        return _json({"hiba": "nem hiteles"}, 401)
    try:
        adat = json.loads(await request.body() or b"{}")
    except ValueError:
        return _json({"hiba": "nem JSON"}, 400)
    u = signal_uzenet(adat)
    if u is None:
        return _json({"ok": True, "atadva": 0})
    if not _el("signal"):
        return _json({"ok": False, "ok_szoveg": "a csatorna nem él"})
    meta = {"hang": (lambda h=u["hang"]: _signal_melleklet(h["id"], h["tipus"]))} if u["hang"] and not u["szoveg"] else {}
    _atad(_KOZPONT.bejovo_webhook("signal", u["felado"], u["szoveg"], uzenet_id=u["id"], metadata=meta))
    return _json({"ok": True, "atadva": 1})


async def hook_twilio(request):
    from starlette.responses import Response
    titok = os.environ.get("TWILIO_AUTH_TOKEN", "")
    if not titok:
        return _json({"hiba": "a Twilio-webhook nincs beállítva (TWILIO_AUTH_TOKEN)"}, 503)
    torzs = await request.body()                             # előbb a nyers törzs (a Hermes-illesztő újra ellenőriz)
    form = dict((await request.form()).items())
    if not twilio_alairas_ok(titok, _nyilvanos_url(request), form, request.headers.get("x-twilio-signature", "")):
        logger.warning("csatorna_bekotes: Twilio-webhook hamis vagy hiányzó aláírással — 401")
        return _json({"hiba": "hibás aláírás"}, 401)
    if csatorna_hermes.hermes_e(_KOZPONT, "twilio"):
        csatorna_hermes.webhook_tovabb(_KOZPONT, "twilio", request, torzs, _HUROK)
    elif _el("twilio") and (form.get("Body") or "").strip():
        _atad(_KOZPONT.bejovo_webhook("twilio", str(form.get("From") or ""), str(form.get("Body") or ""),
                                      uzenet_id=str(form.get("MessageSid") or "")))
    return Response('<?xml version="1.0" encoding="UTF-8"?><Response></Response>', media_type="text/xml")


#: A szerver ezeket köti be. A `/hook/` kívül esik az `/api/`-n: az `api_kapu` nem zárja, az út maga hitelesít.
UTAK = [
    ("/hook/whatsapp", ["GET", "POST"], hook_whatsapp),
    ("/hook/signal/{titok}", ["POST"], hook_signal),
    ("/hook/twilio", ["POST"], hook_twilio),
    *csatorna_signal_gep.UTAK,          # /api/signal-gep/*: az api_kapu mögött, és csak a gép munkáskulcsával
    *__import__("hivas_utemezo").UTAK,  # 12-06: /api/hivas-gep/*: az időzített hívás gépi sora (ugyanazzal a kulccsal)
]


def regisztral(app) -> None:
    for ut, modok, fn in UTAK:
        app.custom_route(ut, methods=modok)(fn)


# ══ 7. A KÖZÖS ÉRTESÍTŐ ═══════════════════════════════════════════════════════════════════════════════════════════

_TG: dict[str, Callable | None] = {"rendes": None, "szigoru": None, "elozmeny": None}


def beallit(*, telegram: Callable[[str], Awaitable], telegram_szigoru: Callable[[str], Awaitable],
            elozmeny: Callable[[str], object] | None = None) -> None:
    """A Bridge Telegram-útja (a server késői kötésű burkai: a tesztek a server függvényeit cserélhetik). `elozmeny`
    (11-30): a más csatornán kiment értesítés a Feldwebel-előzménybe (a Telegram-út maga írja: `server._telegram_push`)."""
    _TG.update(rendes=telegram, szigoru=telegram_szigoru, elozmeny=elozmeny)


async def ertesit(szoveg: str, *, surgos: bool = False) -> str:
    """Értesítés a Kommandantnak. → hova ment („csatorna:<név>” | „telegram”). Elsődleges csatorna nélkül PONTOSAN a
    mai Telegram-út fut. `surgos`: a Telegram-visszaesés szigorú (bukásnál dob — NOTRUF)."""
    cs = elsodleges()
    if cs and _KOZPONT is not None and cs in _KOZPONT.csatornak and kuldhet(cs):
        cel = gazda(cs)
        if cel:
            try:
                if await _KOZPONT.kuld(cs, cel, sima_szoveg([{"html": szoveg}])):
                    if _TG.get("elozmeny") is not None:
                        try:
                            _TG["elozmeny"](szoveg)
                        except Exception as e:  # noqa: BLE001 — az előzmény hibája a küldést nem állítja meg
                            logger.warning("csatorna_bekotes: az értesítés nem került az előzménybe: %s", e)
                    return f"csatorna:{cs}"
            except Exception as e:  # noqa: BLE001 — a visszaesés visz
                logger.warning("csatorna_bekotes: az értesítés a %s csatornán bukott: %s", cs, e)
        logger.warning("csatorna_bekotes: az értesítés a %s csatornán nem ment ki — Telegramra esik vissza", cs)
    fv = _TG["szigoru"] if surgos else _TG["rendes"]
    if fv is None:
        raise RuntimeError("a csatorna_bekotes nincs bekötve (beallit)")
    await fv(szoveg)
    return "telegram"


async def ertesit_rendes(szoveg: str):
    await ertesit(szoveg)


async def ertesit_surgos(szoveg: str):
    await ertesit(szoveg, surgos=True)


# ══ 8. A KABIN „CSATORNÁK” KÁRTYÁJA ═══════════════════════════════════════════════════════════════════════════════

def _gazda_jelzes_sor() -> str:
    """Az ntfy sorának kiegészítője: a gazda-jelzés (a kapu kivétele) és a kabin-jelzés állása."""
    try:
        import kabin_jelzes
        jel = "be" if kapcsolo(kuldes_valtozo("ntfy")) else "ki"
        return (f" · saját jelzés a telefonodra (tartalom nélkül, kapu nélkül is): {jel}"
                f" · kabin-jelzés: {kabin_jelzes.allapot_szoveg()}")
    except Exception as e:  # noqa: BLE001 — a kártya sora nem állíthatja meg a kártyát
        return f" · (a jelzés állapota nem olvasható: {type(e).__name__})"


def kabin_allapot() -> dict:
    kert = nevek()
    kp = _KOZPONT.allapot() if _KOZPONT is not None else {"elo": {}, "kimaradt": {}, "eldobott_uzenet": 0,
                                                          "nem_eles_uzenet": 0, "korok": 0}
    mod, honnan = elozmeny_mod()
    lista = []
    for n in KABIN_LISTA:
        engedettek = csatornak.engedett(n)
        if n in kp["elo"]:
            allapot = "él"
        elif n in kp["kimaradt"]:
            allapot = "kimaradt"
        elif n in kert:
            allapot = "indul…" if _KOZPONT is None else "nem indult"
        else:
            allapot = "nincs kérve"
        kuld = kuldhet(n)
        hermes = csatorna_hermes.illeszto(n) == "hermes"
        gep = n == csatorna_signal_gep.NEV
        if n == "email" and not hermes:
            bejovo = "zárva (csak kimenő)"
        elif n in csatornak.CSAK_KIMENO:
            bejovo = "zárva — csak kimenő jelzés (a témára bárki írhat, aki ismeri: onnan nem jön parancs)"
        else:
            bejovo = (f"nyitva · {len(engedettek)} engedett feladó" if engedettek else "zárva (nincs engedélylista)")
        hook = {"whatsapp": "/hook/whatsapp", "twilio": "/hook/twilio"}.get(n, "")
        if n == "signal":
            hook = "nem kell (a Bridge kapcsolódik a signal-cli démonhoz)" if hermes else "/hook/signal/<titok>"
        if gep:
            hook = "nem kell (a laptop hozza: ~/faber/signal_gep.py, a signal-gep szolgáltatás)"
        kuldes = "élesítve" if kuld else (
            f"nincs élesítve (kapu: {bizalom.MOD_NEV.get(bizalom.mod(), bizalom.mod())}; "
            f"{kuldes_valtozo(n)}: {'be' if kapcsolo(kuldes_valtozo(n)) else 'ki'})")
        if n == "ntfy":
            kuldes += _gazda_jelzes_sor()
        if gep:
            kuldes += csatorna_signal_gep.kabin_sor()
        lista.append({
            "nev": n, "cim": NEV.get(n, n), "kert": n in kert, "allapot": allapot, "ok": kp["kimaradt"].get(n, ""),
            "illeszto": "signal-cli a gépen" if gep else "Hermes" if hermes else "OpenJarvis", "bejovo": bejovo,
            "kuldes": kuldes,
            "kuldes_el": kuld, "hook": hook,
            "hianyzik": hianyzik(n),
        })
    return {"kert": kert, "sorrend": list(SORREND), "lista": lista, "elsodleges": elsodleges() or "telegram",
            "elozmeny": mod, "elozmeny_forras": honnan, "kapu": bizalom.mod(),
            "kapu_nev": bizalom.MOD_NEV.get(bizalom.mod(), bizalom.mod()),
            "eldobott": kp["eldobott_uzenet"], "nem_eles": kp["nem_eles_uzenet"], "korok": kp["korok"],
            "fut": _KOZPONT is not None}
