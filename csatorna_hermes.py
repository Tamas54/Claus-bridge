"""HERMES-CSATORNÁK A BRIDGE-BEN (2026-12-02, Hermes-átvétel „CSATORNÁK”) — a Hermes Agent illesztői a Kozpont mögött.

MIÉRT
-----
A Kommandant (12-02): „a WhatsApptól a mindenig van Hermesben konnektor, gyorsan vegyük át azokat is.” Csatornánként
összevetettük a Hermes-illesztőt a ma futó OpenJarvis-illesztővel (napló: `atvett/hermes_agent/atvetel/csatornak.md`).
Ahol a Hermesé jobb ÉS a gateway nélkül is fut, az került át — változatlanul (`atvett/hermes_agent/plugins/platforms/`,
a `csatorna_masolo.py` másolja), a gateway kis felületét a kompat-réteg adja (`atvett/hermes_agent/gateway/`).

* SIGNAL — a `signal-cli` HTTP-démon (SSE be, JSON-RPC ki): webhook-továbbító NEM kell, a Bridge kifelé kapcsolódik;
  sebességkorlát-ütemező, Retry-After, saját üzenet és „Jegyzet magamnak” szűrése, 👀/✅ reakció, gépelés-jelzés,
  a markdown Signal-stílusra (darabolva is), csatolmány AAC→M4A. (Más háttér, mint az OJ `signal-cli-rest-api`-ja.)
* WHATSAPP — a Meta Cloud API (`whatsapp_cloud`): média be/ki, olvasott-jelzés + gépelés, WhatsApp-formázás, darabolás,
  a webhook a konfigurált számhoz kötve (`_webhook_identity_matches`), a csoport-üzenet elutasítva, az idegen feladó a
  média letöltése ELŐTT kiszűrve.
* SMS (Twilio, a Bridge-ben `twilio`) — REST, MessageSid-ismétlésszűrés, saját szám szűrése, a markdown lecsupaszítva.
* E-MAIL — IMAP + SMTP; a feladó csak SPF/DKIM/DMARC-igazolással (a fogadó szerver rögzített `authserv-id`-jére,
  `EMAIL_AUTHSERV_ID`), a fejléc alapján a levél letöltése ELŐTT; automatikus feladók (noreply, bounce) kiszűrve;
  szál-követés (In-Reply-To). CSAK saját, a Bridge-nek nyitott postafiókkal (a Kommandant Gmailjével SOHA: a
  visszautasított idegen levelet olvasottra állítja).
* NTFY — ÚJ: push-értesítés a telefonra (ntfy.sh vagy saját szerver). 12-02: CSAK KIMENŐ — a téma figyelése nem
  indul (`_ntfy_alosztaly`): a témára bárki írhat, aki ismeri, az onnan jövő üzenet nem a Kommandant parancsa. A
  kiadásnál a cím és a koppintásra nyíló link a gazda-jelzés sablonjából jön (`gazda_jelzes.py`).

A MI SZABÁLYAINK MARADNAK FELÜL (SIABOT): a bejövő üzenet a `csatornak.Kozpont`-on megy (engedélylista, egyszer, válasz
ott, egy kör, küldés csak élesítve, bot-hurok-őr, kézbesítés-napló); a Hermes saját engedélylistáját a MI listánkra
állítjuk (`kompat.atfedes_beallit`), így a két kapu ugyanazt mondja; csoportüzenet nem megy a körbe; a webhook-utakon
a Bridge útja hitelesít ELŐBB (`csatorna_bekotes`), az illesztő csak utána kapja (és újra ellenőriz).

MIT AD
------
* `illeszto(nev)` — 'hermes' | 'openjarvis' (`CSATORNA_<NÉV>_ILLESZTO`; alap: a Hermes, ahol átvettük).
* `osztalyok(nevek)` — a Kozpont `osztalyok` paramétere: név → gyár (`HermesCsatorna`).
* `HermesCsatorna` — `BaseChannel` a Hermes-illesztő fölött (`acsatlakozik`, `asend`, `sajat_darabolas`).
* `webhook_tovabb(nev, request, torzs, hurok)` — a Bridge már hitelesített webhook-kérése az illesztő kezelőjének,
  a csatorna-szál hurkán, háttérben.
* `KELL` — csatornánként a bekapcsoláshoz kellő beállítás (a kabin és a kész-lista ebből mondja ki).
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
from pathlib import Path

import atvett  # noqa: F401
import csatornak
from atvett.hermes_agent.gateway import _kompat as kompat
from atvett.hermes_agent.gateway.config import PlatformConfig
from openjarvis.channels._stubs import BaseChannel, ChannelMessage, ChannelStatus

logger = logging.getLogger("csatorna_hermes")

_P = "atvett.hermes_agent.plugins.platforms"
#: Bridge-név → (modul, osztály). A `twilio` a Bridge régi neve az SMS-re (a webhook-út `/hook/twilio` marad).
ILLESZTOK: dict[str, tuple[str, str]] = {
    "signal": (f"{_P}.signal.adapter", "SignalAdapter"),
    "whatsapp": (f"{_P}.whatsapp_cloud.adapter", "WhatsAppCloudAdapter"),
    "twilio": (f"{_P}.sms.adapter", "SmsAdapter"),
    "email": (f"{_P}.email.adapter", "EmailAdapter"),
    "ntfy": (f"{_P}.ntfy.adapter", "NtfyAdapter"),
}
#: Csak Hermes-illesztője van (OpenJarvis-megfelelő nincs).
CSAK_HERMES = frozenset({"ntfy"})
#: A webhookos Hermes-illesztők: a Bridge útja után az illesztő kezelője kapja a kérést.
WEBHOOK_UT = {"whatsapp": "/whatsapp/webhook", "twilio": "/webhooks/twilio"}

#: A bekapcsoláshoz kellő beállítás a HERMES-illesztőkhöz (a kabin és a kész-lista ebből mondja ki).
KELL: dict[str, list[tuple[str, str]]] = {
    "signal": [
        ("SIGNAL_HTTP_URL", "a signal-cli démon címe HTTP-módban (`signal-cli daemon --http`), belső hálózaton — "
                            "külön Railway-szolgáltatás; a Bridge kapcsolódik hozzá, webhook nem kell"),
        ("SIGNAL_ACCOUNT", "a Bridge Signal-száma (+36…), a signal-cli-ben regisztrálva (SMS- vagy hívás-kód a "
                           "Kommandant telefonjára: a jelenléte kell); régi név: SIGNAL_PHONE_NUMBER"),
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
        ("BRIDGE_PUBLIC_URL", "a Bridge nyilvános címe (vagy RAILWAY_PUBLIC_DOMAIN) — az aláírás erre a címre szól"),
    ],
    "email": [
        ("EMAIL_ADDRESS", "a Bridge SAJÁT postafiókja (nem a Kommandant Gmailje); régi név: EMAIL_USERNAME"),
        ("EMAIL_PASSWORD", "alkalmazásjelszó"),
        ("EMAIL_IMAP_HOST", "IMAP-kiszolgáló (a bejövő levél)"), ("EMAIL_SMTP_HOST", "SMTP-kiszolgáló (a kimenő)"),
        ("EMAIL_AUTHSERV_ID", "a fogadó levelezőszerver azonosítója az Authentication-Results fejlécben (pl. "
                              "mx.google.com) — nélküle MINDEN bejövő levél elutasítva (zárva bukik)"),
    ],
    "ntfy": [
        ("NTFY_TOPIC", "egy 32 jeles véletlen témanév (`python gazda_jelzes.py tema`); a Kommandant erre iratkozik fel "
                       "az ntfy appban — CSAK KIMENŐ: a témára írt üzenet nem jut a Bridge-hez"),
        ("NTFY_TOKEN", "ajánlott: hozzáférési kulcs (ntfy.sh fiók vagy saját szerver), hogy más ne olvassa/írja"),
    ],
}


#: A Hermes-illesztő csomag-igénye (a webhook-kezelő és az SMS-küldés aiohttp-n megy). Az `aiohttp` a Bridge
#: requirements.txt-jében NINCS (a fejlesztőgépen a rendszer csomagjaiból jön) — felvétele a Kommandant döntése.
CSOMAG: dict[str, tuple[str, str]] = {"whatsapp": ("aiohttp", "aiohttp"), "twilio": ("aiohttp", "aiohttp")}


def csomag_van(nev: str) -> bool:
    import importlib.util
    cs = CSOMAG.get(nev)
    return cs is None or importlib.util.find_spec(cs[0]) is not None


def illeszto(nev: str) -> str:
    """'hermes' | 'openjarvis'. `CSATORNA_<NÉV>_ILLESZTO` dönt; alap: a Hermes, ahol átvettük — kivéve, ha a Hermes-
    illesztő csomagja hiányzik és van működő OpenJarvis-megfelelő (WhatsApp: az OJ csak httpx-et kér). Így a csatorna
    akkor is megy, ha az új függőség még nincs felvéve; a kabin kimondja, mi hiányzik a Hermeshez."""
    nev = (nev or "").lower()
    if nev not in ILLESZTOK:
        return "openjarvis"
    if nev in CSAK_HERMES:
        return "hermes"
    v = (os.environ.get(f"CSATORNA_{nev.upper()}_ILLESZTO") or "").strip().lower()
    if v in ("openjarvis", "oj"):
        return "openjarvis"
    if v == "hermes":
        return "hermes"
    return "openjarvis" if nev == "whatsapp" and not csomag_van(nev) else "hermes"


def _env(*nevek: str) -> str:
    for n in nevek:
        v = (os.environ.get(n) or "").strip()
        if v:
            return v
    return ""


def nyilvanos_alap() -> str:
    alap = _env("BRIDGE_PUBLIC_URL").rstrip("/")
    if not alap and _env("RAILWAY_PUBLIC_DOMAIN"):
        alap = "https://" + _env("RAILWAY_PUBLIC_DOMAIN").strip("/")
    return alap


def beallitas(nev: str) -> tuple[PlatformConfig, dict[str, str]]:
    """A csatorna PlatformConfig-ja (a mi környezeti neveinkből) és a kompat-átfedés: a Hermes saját engedélylistái a MI
    listánkra állítva, a csoportok kikapcsolva."""
    lista = sorted(csatornak.engedett(nev))
    if nev == "signal":
        extra = {"http_url": _env("SIGNAL_HTTP_URL"), "account": _env("SIGNAL_ACCOUNT", "SIGNAL_PHONE_NUMBER")}
        return PlatformConfig(extra=extra), {"SIGNAL_ALLOWED_USERS": ",".join(lista), "SIGNAL_GROUP_ALLOWED_USERS": ""}
    if nev == "whatsapp":
        extra = {"phone_number_id": _env("WHATSAPP_PHONE_NUMBER_ID"), "access_token": _env("WHATSAPP_ACCESS_TOKEN"),
                 "app_secret": _env("WHATSAPP_APP_SECRET"), "verify_token": _env("WHATSAPP_VERIFY_TOKEN"),
                 "waba_id": _env("WHATSAPP_WABA_ID"), "dm_policy": "allowlist", "allow_from": lista,
                 "group_policy": "disabled", "group_allow_from": []}
        if _env("WHATSAPP_API_VERSION"):
            extra["api_version"] = _env("WHATSAPP_API_VERSION")
        return PlatformConfig(extra=extra), {"WHATSAPP_CLOUD_ALLOW_ALL_USERS": "", "WHATSAPP_ALLOW_ALL_USERS": "",
                                             "GATEWAY_ALLOW_ALL_USERS": ""}
    if nev == "twilio":
        alap = nyilvanos_alap()
        return PlatformConfig(), {"SMS_WEBHOOK_URL": f"{alap}/hook/twilio" if alap else "",
                                  "SMS_INSECURE_NO_SIGNATURE": ""}
    if nev == "email":
        atf = {"EMAIL_ALLOWED_USERS": ",".join(x.lower() for x in lista), "GATEWAY_ALLOWED_USERS": "",
               "GATEWAY_ALLOW_ALL_USERS": "", "EMAIL_TRUST_FROM_HEADER": ""}
        if not _env("EMAIL_ADDRESS") and _env("EMAIL_USERNAME"):
            atf["EMAIL_ADDRESS"] = _env("EMAIL_USERNAME")
        return PlatformConfig(), atf
    if nev == "ntfy":       # bejövő nincs (CSAK KIMENŐ): az engedélylista üres, a „mindenkit enged” kapcsoló üres
        return PlatformConfig(), {"NTFY_ALLOW_ALL_USERS": "", "NTFY_ALLOWED_USERS": ""}
    raise KeyError(nev)


def hianyzik(nev: str) -> list[dict]:
    """A Hermes-illesztőhöz hiányzó beállítás, a teendővel. Titkot nem ír ki (csak a nevét)."""
    regi = {"SIGNAL_ACCOUNT": "SIGNAL_PHONE_NUMBER", "EMAIL_ADDRESS": "EMAIL_USERNAME",
            "BRIDGE_PUBLIC_URL": "RAILWAY_PUBLIC_DOMAIN"}
    ki = []
    for v, teendo in KELL.get(nev, []):
        if nev == "ntfy" and v == "NTFY_TOKEN":
            continue                                        # ajánlott, nem kötelező
        if not _env(v, regi.get(v, v)):
            ki.append({"valtozo": v, "teendo": teendo})
    if not csomag_van(nev):
        ki.append({"valtozo": f"csomag: {CSOMAG[nev][1]}",
                   "teendo": f"új függőség a requirements.txt-be ({CSOMAG[nev][1]}) — a Hermes-illesztőhöz"})
    return ki


# ══ A VÉKONY RÉTEG ══════════════════════════════════════════════════════════════════════════════════════════════

class HermesCsatorna(BaseChannel):
    """`BaseChannel` a Hermes-illesztő fölött: az illesztő szállít, a kör a Kozpontban fut (a mi szabályainkkal)."""

    sajat_darabolas = True          # a Hermes-illesztő maga formáz és darabol (a Kozpont nem vág bele)

    def __init__(self, nev: str, adapter) -> None:
        self.channel_id = nev
        self.nev = nev
        self.adapter = adapter
        self.hiba_ok = ""
        self._kezelok: list = []
        self._hurok: asyncio.AbstractEventLoop | None = None
        self._gepeles: dict[str, asyncio.Task] = {}
        adapter.set_message_handler(self._atad)
        adapter.set_authorization_check(self._jogosult)

    # életciklus
    async def acsatlakozik(self) -> bool:
        self._hurok = asyncio.get_running_loop()
        try:
            ok = bool(await self.adapter.connect())
        except Exception as e:  # noqa: BLE001 — kimondva kimarad, a többi csatorna megy
            ok, self.hiba_ok = False, f"{type(e).__name__}: {e}"[:300]
        if not ok and not self.hiba_ok:
            self.hiba_ok = (getattr(self.adapter, "fatal_error_message", None)
                            or "nem csatlakozott (hiányzó beállítás vagy elérhetetlen szolgáltatás)")[:300]
        return ok

    def connect(self) -> None:
        raise RuntimeError("aszinkron illesztő: a Kozpont.indit_async indítja")

    def disconnect(self) -> None:
        for t in self._gepeles.values():
            t.cancel()
        self._gepeles.clear()
        h = self._hurok
        if h is not None and h.is_running():
            asyncio.run_coroutine_threadsafe(self.adapter.disconnect(), h)

    def status(self) -> ChannelStatus:
        if getattr(self.adapter, "has_fatal_error", False):
            return ChannelStatus.ERROR
        return ChannelStatus.CONNECTED if self.adapter.is_connected else ChannelStatus.DISCONNECTED

    def list_channels(self) -> list[str]:
        return []

    def on_message(self, handler) -> None:
        self._kezelok.append(handler)

    # kimenő
    async def asend(self, cimzett: str, szoveg: str, *, conversation_id: str = "", metadata: dict | None = None):
        """Az illesztő HTTP-kliense a csatorna-szál hurkán él: más hurokról (a szerver cron-értesítője: `ertesit`)
        a küldés oda megy át, és itt várjuk meg. `metadata`: az illesztő kiegészítői (ntfy: cím, link)."""
        kw = {"metadata": metadata} if metadata else {}
        coro = self.adapter.send(cimzett, szoveg, reply_to=conversation_id or None, **kw)
        h = self._hurok
        try:
            sajat = asyncio.get_running_loop() is h
        except RuntimeError:
            sajat = False
        if h is not None and h.is_running() and not sajat:
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, h))
        return await coro

    def send(self, channel: str, content: str, *, conversation_id: str = "", metadata=None) -> bool:
        """Szinkron út (a Kozpont az `asend`-et hívja): a csatorna hurkán fut — a hurok saját szálából nem hívható."""
        h = self._hurok
        if h is None or not h.is_running():
            return False
        try:
            if asyncio.get_running_loop() is h:
                raise RuntimeError("a HermesCsatorna.send a saját hurkáról holtpont lenne: asend kell")
        except RuntimeError as e:
            if "holtpont" in str(e):
                raise
        r = asyncio.run_coroutine_threadsafe(self.asend(channel, content, conversation_id=conversation_id), h)
        return bool(getattr(r.result(timeout=90), "success", False))

    # bejövő
    def _jogosult(self, user_id, chat_type=None, chat_id=None, *, is_bot: bool = False) -> bool:
        """Az illesztő kérdése (média letöltése, reakció előtt): csak a gazda, csak magánbeszélgetésben."""
        return (chat_type or "dm") == "dm" and csatornak.engedett_e(str(user_id or ""), self.nev)

    async def _atad(self, event) -> None:
        m = self.uzenet(event)
        if m is None:
            return
        for h in self._kezelok:
            try:
                h(m)
            except Exception as e:  # noqa: BLE001
                logger.warning("csatorna_hermes: a %s kezelője hibát dobott: %s", self.nev, e)

    def uzenet(self, e) -> ChannelMessage | None:
        """A Hermes `MessageEvent` → a Kozpont `ChannelMessage`-e. Csoportüzenet nem megy a körbe."""
        src = getattr(e, "source", None)
        if src is None or (src.chat_type or "dm") != "dm":
            logger.debug("csatorna_hermes: %s — csoport- vagy forrás nélküli üzenet, kihagyva", self.nev)
            return None
        felado = str(src.user_id or "")
        raw = e.raw_message if isinstance(e.raw_message, dict) else {}
        uid = e.message_id or (f"{felado}:{raw.get('timestamp_ms')}" if raw.get("timestamp_ms") else "")
        szoveg = (e.text or "").strip()
        media = list(zip(e.media_urls or [], e.media_types or []))
        hangos_tipus = getattr(e.message_type, "value", "") in ("voice", "audio")
        hangok = [(p, t) for p, t in media if str(t or "").startswith("audio/") or (hangos_tipus and len(media) == 1)]
        egyeb = [x for x in media if x not in hangok]
        meta: dict = {"is_bot": bool(src.is_bot), "hermes": True, "chat_type": src.chat_type}
        if hangok and not szoveg:
            meta["hang"] = lambda ut=hangok[0][0]: self._hang_olvas(ut)
        if egyeb or (hangok and szoveg):
            fajtak = ", ".join(sorted({str(t or "fájl") for _, t in (egyeb or hangok)}))
            szoveg = (f"{szoveg}\n\n" if szoveg else "") + (
                f"[Melléklet érkezett ({fajtak}). A csatornáról a melléklet tartalma még nem jut a modellhez — "
                f"ha kell, kérd a Kommandantot, hogy a kabinba töltse fel.]")
        if media or any(x is True for x in (e.media_text_inlined or [])):
            meta["szemelyes"] = True                      # a csatolt irat személyes: csak Claude kaphatja
        if e.reply_to_text:
            szoveg = f"[Erre válaszol: „{str(e.reply_to_text)[:300]}”]\n{szoveg}"
        if kompat_kapcsolo("CSATORNA_GEPELES", True):
            meta["kor_kezdet"] = lambda e=e: self._kezdet(e)
            meta["kor_vege"] = lambda siker, e=e: self._vege(e, siker)
        return ChannelMessage(channel=self.nev, sender=felado, content=szoveg, message_id=str(uid or ""),
                              conversation_id=str(src.chat_id or felado), metadata=meta)

    async def _hang_olvas(self, ut: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(Path(ut).read_bytes), Path(ut).name

    # a kör alatt: gépelés-jelzés és reakció (a Hermes `_keep_typing` / `on_processing_*` mintája)
    async def _kezdet(self, e) -> None:
        await self.adapter.on_processing_start(e)
        chat = e.source.chat_id
        regi = self._gepeles.pop(chat, None)
        if regi is not None:
            regi.cancel()
        self._gepeles[chat] = asyncio.get_running_loop().create_task(self._gepel(chat))

    async def _gepel(self, chat: str) -> None:
        try:
            while True:
                try:
                    await self.adapter.send_typing(chat)
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            return

    async def _vege(self, e, siker: bool) -> None:
        from atvett.hermes_agent.gateway.platforms.event import ProcessingOutcome
        t = self._gepeles.pop(e.source.chat_id, None)
        if t is not None:
            t.cancel()
        try:
            await self.adapter.stop_typing(e.source.chat_id)
        except Exception:  # noqa: BLE001
            pass
        await self.adapter.on_processing_complete(e, ProcessingOutcome.SUCCESS if siker else ProcessingOutcome.FAILURE)


def kompat_kapcsolo(nev: str, alap: bool) -> bool:
    v = (os.environ.get(nev) or "").strip().lower()
    return True if v in csatornak.IGEN else False if v in csatornak.NEM else alap


def _email_alosztaly(cls):
    class BridgeHermesEmail(cls):
        """Az upstream a szál nélküli levél tárgyát „Hermes Agent”-re állítja — nálunk a mi nevünk (SIABOT)."""

        def _new_reply(self, to_addr, body, reply_to_msg_id=None, *, attach_empty_body=False):
            msg, msg_id, subject = super()._new_reply(to_addr, body, reply_to_msg_id,
                                                      attach_empty_body=attach_empty_body)
            if subject == "Re: Hermes Agent":
                del msg["Subject"]
                msg["Subject"] = subject = "Claus"
            return msg, msg_id, subject
    return BridgeHermesEmail


def _ntfy_alosztaly(cls):
    from atvett.hermes_agent.plugins.platforms.ntfy import adapter as up

    class BridgeNtfy(cls):
        """CSAK KIMENŐ (12-02): a téma figyelése (`_run_stream`) NEM indul — az ntfy-témán bárki írhat, aki ismeri, az
        onnan jövő üzenet nem lehet a Kommandant parancsa. A kiadás mindig a beállított témára megy (a hívó nem
        irányíthatja máshová); a cím és a koppintásra nyíló link a `metadata`-ból (a gazda-jelzés sablonjából). A
        Hermes „hermes-agent” visszhang-címkéje nem kell (nincs bejövő irány, amit szűrne), és a Kommandant telefonján
        a mi nevünk áll (SIABOT). Az utolsó kiadás HTTP-kódja: `utolso_http_kod`."""

        utolso_http_kod: int | None = None

        async def connect(self, *, is_reconnect: bool = False) -> bool:
            if not up.HTTPX_AVAILABLE or not self._topic:
                logger.warning("csatorna_hermes: ntfy — nincs httpx vagy NTFY_TOPIC")
                return False

            async def _jegyez(valasz):
                self.utolso_http_kod = valasz.status_code
            self._http_client = up.httpx.AsyncClient(timeout=None, event_hooks={"response": [_jegyez]})
            self._stream_task = None
            self._mark_connected()
            logger.info("csatorna_hermes: ntfy él — CSAK KIMENŐ, a téma figyelése nem indul")
            return True

        async def _run_stream(self) -> None:   # védőkorlát: ha valaha bárki elindítaná, azonnal kilép
            logger.warning("csatorna_hermes: ntfy — a bejövő figyelő zárva, nem indul")

        async def send(self, chat_id, content, reply_to=None, metadata=None):
            if not self._http_client:
                return up.SendResult(success=False, error="HTTP client not initialized")
            meta = dict(metadata or {})
            fej = {**up._build_auth_header(self._token), "Content-Type": "text/plain; charset=utf-8"}
            for kulcs, nev in (("title", "Title"), ("click", "Click")):
                ertek = str(meta.get(kulcs) or "").strip()
                if ertek and ertek.isascii() and "\n" not in ertek and "\r" not in ertek:
                    fej[nev] = ertek
            torzs = str(content or "")[:up.MAX_MESSAGE_LENGTH].encode("utf-8")
            try:
                r = await self._http_client.post(f"{self._server}/{self._publish_topic}", content=torzs, headers=fej,
                                                 timeout=15.0)
            except up.httpx.TimeoutException:
                return up.SendResult(success=False, error="ntfy: időtúllépés")
            except Exception as e:  # noqa: BLE001
                return up.SendResult(success=False, error=f"{type(e).__name__}: {str(e)[:200]}")
            if r.status_code < 300:
                return up.SendResult(success=True, message_id=up._response_message_id(r))
            logger.warning("csatorna_hermes: ntfy — a kiadás HTTP %d", r.status_code)
            return up.SendResult(success=False, error=f"HTTP {r.status_code}")
    return BridgeNtfy


#: A Bridge vékony alosztályai az átvett osztályok fölé (az átvett fájl változatlan marad).
ALOSZTALY = {"email": _email_alosztaly, "ntfy": _ntfy_alosztaly}


def letrehoz(nev: str) -> HermesCsatorna:
    """A Hermes-illesztő példánya a mi beállításunkkal, a vékony réteggel."""
    modul, osztaly = ILLESZTOK[nev]
    config, atfedes = beallitas(nev)
    kompat.atfedes_beallit(atfedes)
    cls = getattr(importlib.import_module(modul), osztaly)
    if nev in ALOSZTALY:
        cls = ALOSZTALY[nev](cls)
    return HermesCsatorna(nev, cls(config))


def osztalyok(nevek) -> dict:
    """A Kozpont `osztalyok` paramétere: a Hermes-módban futó csatornák gyára (a többi az OpenJarvisé marad)."""
    return {n: (lambda n=n, **_kw: letrehoz(n)) for n in nevek if illeszto(n) == "hermes"}


# ══ WEBHOOK: a Bridge már hitelesített kérése az illesztő kezelőjének ════════════════════════════════════════════

class _Tartalom:
    def __init__(self, torzs: bytes):
        self._b = torzs

    async def readexactly(self, n: int) -> bytes:
        if len(self._b) < n:
            raise asyncio.IncompleteReadError(self._b, n)
        return self._b[:n]

    async def read(self, n: int = -1) -> bytes:
        return self._b if n < 0 else self._b[:n]


class KeresBurok:
    """aiohttp-szerű kérés a Starlette-kérés már beolvasott törzsével (az illesztő kezelője ezt olvassa)."""

    def __init__(self, request, torzs: bytes):
        self.headers = request.headers
        self.query = request.query_params
        self.method = request.method
        self.path = request.url.path
        self.remote = request.client.host if request.client else ""
        self.content_length = len(torzs)
        self.content = _Tartalom(torzs)
        self._torzs = torzs

    async def read(self) -> bytes:
        return self._torzs

    async def text(self) -> str:
        return self._torzs.decode("utf-8", "replace")

    async def json(self):
        return json.loads(self._torzs or b"{}")

    async def post(self) -> dict:
        from urllib.parse import parse_qsl
        return dict(parse_qsl(self._torzs.decode("utf-8", "replace"), keep_blank_values=True))


def hermes_e(kozpont, nev: str) -> bool:
    return kozpont is not None and isinstance(kozpont.csatornak.get(nev), HermesCsatorna)


async def _kezelonek(cs: HermesCsatorna, metodus: str, burok: KeresBurok):
    utak = getattr(cs.adapter, "_kompat_utak", None) or {}
    fn = utak.get((metodus, WEBHOOK_UT.get(cs.nev, "")))
    if fn is None:
        logger.warning("csatorna_hermes: a %s illesztőnek nincs %s kezelője", cs.nev, metodus)
        return None
    try:
        valasz = await fn(burok)
        status = getattr(valasz, "status", 200)
        if status >= 400:
            logger.warning("csatorna_hermes: a %s illesztő %d-et adott a hitelesített webhookra", cs.nev, status)
        return valasz
    except Exception as e:  # noqa: BLE001
        logger.warning("csatorna_hermes: a %s webhook-kezelője hibát dobott: %s", cs.nev, e)
        return None


def webhook_tovabb(kozpont, nev: str, request, torzs: bytes, hurok=None) -> bool:
    """A hitelesített kérés az illesztő kezelőjének — HÁTTÉRBEN, a csatorna-szál hurkán (az illesztő HTTP-kliense ott
    él). A webhook nem vár rá (a szolgáltató azonnal 200-at kap). Igaz, ha átadtuk."""
    cs = kozpont.csatornak.get(nev) if kozpont is not None else None
    if not isinstance(cs, HermesCsatorna):
        return False
    coro = _kezelonek(cs, request.method.upper(), KeresBurok(request, torzs))
    if hurok is not None and hurok.is_running():
        asyncio.run_coroutine_threadsafe(coro, hurok)
        return True
    try:
        asyncio.get_running_loop().create_task(coro)        # teszt: egy hurkon fut minden
        return True
    except RuntimeError:
        coro.close()
        return False
