"""WHATSAPP — képesség-jelentés és gépi diagnózis; hívást NEM indít, NEM fogad (2026-12-03).

A VALÓS HELYZET (forrásokkal: hanghivas/SZOLGALTATOK.md):
  * Személyes fiók: Linuxra nincs natív WhatsApp-alkalmazás (csak Windowsra és Macre); a WhatsApp Web a böngészőben
    2026-07-28 óta hív (a súgó szerint Linuxon is, fokozatosan élesítve). Hívás-API a személyes fiókhoz nincs; a
    böngésző gépi kezelését a WhatsApp feltételei („automated or other means … in impermissible or unauthorized
    manners”) tiltják.
  * A HIVATALOS gépi út a WhatsApp Business Platform Cloud API Calling: felhasználó által kezdeményezett (ingyenes) és
    vállalat által kezdeményezett (percdíjas, 6 mp-es egységekben) VoIP-hívás; jelzés a Graph API-n és a `calls`
    webhookon (SDP ajánlat/válasz), a médiát (ICE + DTLS + SRTP, Opus) a vállalat SAJÁT WebRTC-veremje kezeli. Feltétel:
    Cloud API-ra regisztrált ÜZLETI szám (nem a Kommandant személyes száma), napi ≥2000 címzettes üzenetkeret (teszt-
    számnál nem kell), bekapcsolt hívás, és kimenő hívásnál a hívott fél előzetes engedélye (7 napos ideiglenes vagy
    tartós). Meta 2026-01-15 óta tiltja az „AI Providers” használatát, ha az MI a fő funkció; a saját ügyfélkiszolgálás
    MI-vel ezt nem érinti.
  * Ma egyik feltétel sincs meg a gépen (fiók, szám, kulcs, WebRTC-verem), és a Calling-réteg nincs megírva: minden
    hívásművelet `NemTamogatott`, az okkal.

A `diagnozis()` csak lekérdez: böngésző a PATH-on, a Cloud API környezeti változóinak MEGLÉTE (az értéküket soha nem
írja ki), a WebRTC-csomag megléte (`importlib.util.find_spec`, import nélkül), és a közös asztali ellenőrzések
(munkamenet, AT-SPI, PipeWire) a `viber` modulból. Hálózatra nem megy, programot nem indít.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil

from hanghivas.szolgaltato import Diagnozis, Kepessegek, Szolgaltato
from hanghivas.szolgaltatok.viber import atspi_sor, munkamenet_sor, pipewire_sor

#: (mi kell, a felismert környezeti nevek). Elöl a repóban már élő Hermes-adapter nevei
#: (atvett/hermes_agent/plugins/platforms/whatsapp_cloud/adapter.py), utána a rövid alak.
CLOUD_API_VALTOZOK: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("hozzáférési token", ("WHATSAPP_CLOUD_ACCESS_TOKEN", "WHATSAPP_CLOUD_TOKEN")),
    ("üzleti szám azonosítója", ("WHATSAPP_CLOUD_PHONE_NUMBER_ID", "WHATSAPP_PHONE_NUMBER_ID")),
    ("alkalmazás-titok (a webhook X-Hub-Signature-256 aláírásához)", ("WHATSAPP_CLOUD_APP_SECRET",)),
    ("webhook-ellenőrző token (hub.verify_token)", ("WHATSAPP_CLOUD_VERIFY_TOKEN",)),
)
BONGESZOK = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "firefox",
             "microsoft-edge", "microsoft-edge-stable")
WEBRTC_CSOMAG = "aiortc"


def _beallitott(nevek: tuple[str, ...]) -> str | None:
    """Az első nem üres változó NEVE (az értéke soha nem hagyja el ezt a függvényt)."""
    for nev in nevek:
        if (os.environ.get(nev) or "").strip():
            return nev
    return None


def _csomag_megvan(nev: str) -> bool:
    try:
        return importlib.util.find_spec(nev) is not None
    except (ImportError, ValueError):
        return False


class WhatsAppSzolgaltato(Szolgaltato):
    nev = "whatsapp"
    hiany_oka = ("a személyes WhatsApp-fiókhoz nincs hívás-API, Linuxra nincs natív kliens, a WhatsApp Web gépi "
                 "kezelését pedig a feltételek tiltják; a hivatalos út a WhatsApp Business Platform Cloud API Calling "
                 "(üzleti számról, a hívott fél engedélyével, saját WebRTC-veremmel), ami nincs beállítva és nincs "
                 "megírva — ezért ez a szolgáltató csak jelent, hívást nem kezel (hanghivas/SZOLGALTATOK.md)")

    async def kepessegek(self) -> Kepessegek:
        return Kepessegek(
            nev=self.nev, kimeno=False, bejovo=False, letetel=False, allapot_esemeny=False, kontakt_feloldas=False,
            hang=None, kiserleti=False,
            megjegyzes="Blokkoló: hívásra csak a Cloud API Calling hivatalos, ehhez Meta üzleti fiók, Cloud API-ra "
                       "regisztrált üzleti szám, a hívott fél engedélye és saját WebRTC-verem kell, és ma egyik "
                       "sincs meg.")

    async def diagnozis(self) -> Diagnozis:
        return await asyncio.to_thread(self._diagnozis)

    def _diagnozis(self) -> Diagnozis:
        diag = Diagnozis(self.nev)
        diag.ad("hivatalos Linux-alkalmazás", False,
                "nincs: natív WhatsApp csak Windowsra és Macre van; Linuxon a WhatsApp Web a hivatalos kliens "
                "(faq.whatsapp.com/2092488194268012)")

        talalt = [b for b in BONGESZOK if shutil.which(b)]
        diag.ad("böngésző a WhatsApp Webhez", bool(talalt),
                (f"megvan: {', '.join(talalt)} — a Web hív, de gépi kezelése a feltételekbe ütközik, "
                 "ezért ügynök-útnak nem használjuk") if talalt else "nincs Chrome/Chromium/Firefox/Edge a PATH-on")

        for mi, nevek in CLOUD_API_VALTOZOK:
            nev = _beallitott(nevek)
            diag.ad(f"Cloud API: {mi}", nev is not None,
                    f"beállítva ({nev})" if nev else f"nincs beállítva a környezetben ({' / '.join(nevek)})")

        megvan = _csomag_megvan(WEBRTC_CSOMAG)
        diag.ad("WebRTC-verem a Pythonban", megvan,
                f"`{WEBRTC_CSOMAG}` {'telepítve' if megvan else 'nincs telepítve'} — a Cloud API Calling médiáját "
                "(ICE + DTLS + SRTP, Opus) a vállalat saját verme kezeli, Meta nem ad hozzá STUN/TURN-t")

        munkamenet_sor(diag)
        atspi_sor(diag)
        pipewire_sor(diag)
        return diag
