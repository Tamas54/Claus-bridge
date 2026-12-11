# Hívás-szolgáltatók: mit tud ma a gép (2026-12-03)

A hangügynök hívást a Signalon indít és fogad. A Viber és a WhatsApp ma csak jelent: a `kepessegek()` minden
hívásműveletre `False`-t ad, a művelet `NemTamogatott` hibát dob az okkal, a `diagnozis()` megmondja, mi hiányzik a
gépen. Ez a fájl a döntés forrása; minden link lekérése 2026-12-03.

## Táblázat

| Szolgáltató | Kimenő | Bejövő | Letétel | Állapotjelzés | Hang útja | Blokkoló | Első lépés |
|---|---|---|---|---|---|---|---|
| **Signal** | igen, kísérleti | igen, kísérleti | igen | protokoll: a signal-cli `callEvent` JSON-RPC eseménye (RINGING_OUTGOING / RINGING_INCOMING / CONNECTING / CONNECTED / RECONNECTING / ENDED) | a `signal-call-tunnel` csöves módja: Unix-socket, 48 kHz, mono, s16le, 10 ms-os keretek | a signal-cli 0.14.10 hívásfunkciója kísérleti; a tunnel fordításra vár | a tunnel lefordítása, utána próbahívás a Kommandant engedélyével |
| **Viber** | nem | nem | nem | nincs: hívás-esemény sem API-ban, sem a kliensből (csak a képernyőről lehetne kitalálni) | elvben a kliens PipeWire-folyama (`HangVeg(mod="pipewire")`); ma nincs | hívásra nincs nyilvános API; a kliens gépi kezelését a Viber feltételei tiltják; a kliens nincs telepítve | a Kommandant döntése; hivatalos út csak a Rakuten Viber írásos jóváhagyásával („expressly approved channels, APIs”), ezt kérdezzük meg tőlük |
| **WhatsApp** | nem (Cloud API-val: igen, a hívott fél engedélyével) | nem (Cloud API-val: igen, ingyenes) | nem (Cloud API-val: igen, `terminate`) | Cloud API-val protokoll: a `calls` webhook (RINGING, ACCEPTED, REJECTED, végül COMPLETED / FAILED) | Cloud API-val saját WebRTC-verem: ICE + DTLS + SRTP, Opus; asztali kliens nem kell | nincs Meta üzleti fiók, Cloud API-ra regisztrált üzleti szám, kulcs a környezetben és WebRTC-csomag (`aiortc`); a Calling-réteg nincs megírva | Meta fejlesztői alkalmazás nyilvános tesztszámmal, a `calls` webhook a meglévő Hermes-adapteren, utána egy ingyenes, a Kommandant telefonjáról indított próbahívás a tesztszámra |

## Viber

- **Van hivatalos Linux-kliens, hív is.** A gyártó kiadási jegyzéke 29.7.0.15-öt ad 2026-12-01-i dátummal: deb,
  AppImage, rpm ([latest.json][v-cdn]). A Flathub `com.viber.Viber` ugyanezt a gyártói .deb-et csomagolja
  (Wayland, X11, PulseAudio, PipeWire hozzáféréssel), a leírása szerint „HD audio and video calls” ([Flathub][v-fh],
  [manifest][v-fh-git]). A Viber súgója szerint Linuxon Fedora és Ubuntu (64 bit) támogatott, de „Regular updates and
  support are limited for Linux”, és az asztali kliens csak a telefonon regisztrált fiók párjaként megy ([súgó][v-help]).
- **Hívásra nincs API.** A REST bot API szöveget, képet, videót, fájlt, helyet, névjegyet, matricát, linket küld, és
  üzenet-eseményeket ad. Hívásról egy szót sem ír. 2024-02-05 óta bot csak kereskedelmi feltételekkel készülhet ([bot API][v-bot]).
- **A maradék út tilos és gyenge.** A kliens gépi kezelése (AT-SPI-gombnyomás vagy képernyő) + a hang PipeWire-folyamként
  maradna. A Viber felhasználási feltételei (2026-08-18) 7. pontja tiltja: „use any robot, spider, crawler, scraper, or
  other automated means or interface to access the Services” ([ToS][v-tos]). A Fair Usage Policy (2026-03-23; hatálya a Viber
  Out, az üzleti fiók és az eSIM) a botot, az MI-t és az „automated or predictive dialing” jellegű elérést is kizárja,
  kivéve „Viber's expressly approved channels, APIs, or authorized interfaces” ([FUP][v-fup]). Technikai gyengeség: Waylanden
  gépi bemenet csak a RemoteDesktop-portálon át megy, a portál a munkamenet indításakor párbeszédablakban kér engedélyt
  ([portál][p-rd]); a Qt-alkalmazás akadálymentességi fát csak bekapcsolt AT-SPI-nál vagy
  `QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1`-gyel ad ([Qt][qt-a11y]); a kapcsolódást (ACTIVE) protokoll-esemény helyett a
  képernyőről kellene kitalálni. Ez a Signal-út három előnyét (nincs képernyő-automatizálás, nincs virtuális hangeszköz,
  az állapot a protokollból jön) mind elvenné.
- **Ha a Rakuten Viber írásban jóváhagy egy felületet**, az első technikai próba hívás nélkül: a Flathub-csomag
  telepítése, összekötés a telefonnal, és egy csak olvasó AT-SPI-fa-lekérdezés bekapcsolt akadálymentességgel — kiadja-e
  a Viber a hívás gombjait és állapotát. A `diagnozis()` ennek a feltételeit már méri.

## WhatsApp

- **Személyes fiók.** Linuxra nincs natív alkalmazás (a súgó csak Windowst és Macet kínál), a WhatsApp Web viszont
  2026-07-28 óta hív, a súgó szerint Windowson, Linuxon és macOS-en, fokozatos élesítéssel ([súgó][w-faq],
  [blog][w-blog]). Hívás-API a személyes fiókhoz nincs. A feltételek (EGT, hatályos 2026-08-17) tiltják a szolgáltatás
  „directly, indirectly, through automated or other means” történő, nem engedélyezett használatát ([ToS][w-tos]); a
  böngésző gépi kezelése ide esik, ezért ügynök-útnak nem használjuk.
- **A hivatalos gépi út: WhatsApp Business Platform, Cloud API Calling.** VoIP-hívás mindkét irányban: felhasználó által
  kezdeményezett és vállalat által kezdeményezett ([áttekintés][w-call]). Kimenő: `POST /<PHONE_NUMBER_ID>/calls`,
  `action=connect` és SDP-ajánlat; a válasz-SDP a webhookon jön; állapot: RINGING, ACCEPTED, REJECTED, a végén
  COMPLETED vagy FAILED ([kimenő][w-bic]). Bejövő: a webhook SDP-ajánlatot hoz, `pre_accept` / `accept`, 30–60 mp a
  felvételre, a hívó csak iPhone vagy Android lehet ([bejövő][w-uic]). A médiát a vállalat saját verme kezeli; Meta nem
  ad STUN/TURN-t, és a Meta GYIK szerint a WhatsApp Web nem fogad üzleti hívást ([GYIK][w-gyik]). (Ugyanez a GYIK
  azt is írja, hogy a Web fogyasztói hívást sem tud; ez ellentmond a súgónak és a 2026-07-28-i blognak, azok az újabbak.)
- **Feltételek.** Cloud API-ra regisztrált ÜZLETI szám: a hívó nem a Kommandant személyes WhatsAppja. Kell a `calls`
  webhook, a `whatsapp_business_messaging` engedély, napi ≥2000 címzettes üzenetkeret (teszt- és sandbox-számnál nem),
  bekapcsolt hívás. Kimenő hívás nem mehet USA-, kanadai, egyiptomi, vietnámi és nigériai számról ([áttekintés][w-call]).
  Kimenő hívás előtt a hívott fél engedélye kell: ideiglenes (7 nap) vagy tartós; kérés legfeljebb 1 / 24 óra és 2 / 7
  nap; 100 kapcsolt hívás / 24 óra; 4 egymás utáni fel nem vett hívás visszavonja az engedélyt ([engedély][w-perm]).
- **Díj.** A felhasználó által kezdeményezett hívás ingyenes. A vállalat által kezdeményezett hívás percdíjas:
  6 mp-es egységek, a hívott szám országa és havi sávok szerint; a díjtáblák 2026-04-01-től élnek ([díjak][w-price]).
- **MI-kikötés.** Meta 2026-01-15 óta tiltja az „AI Providers” hozzáférését, ha az MI a kínált fő funkció (Meta
  mérlegelése szerint); a saját ügyfelek MI-vel való kiszolgálását nem érinti ([TechCrunch, a kikötés szövegével][w-ai];
  a Meta feltétel-oldala gépi lekéréssel nem töltődött be). A mi esetünk, a Kommandant asszisztense hív a nevében, egyik
  mintába sem illik tisztán; erről Meta dönt.
- **Ami már megvan.** A repóban élő Hermes-adapter (`atvett/hermes_agent/plugins/platforms/whatsapp_cloud/adapter.py`)
  a Cloud API üzenetküldését és webhookját kezeli (`WHATSAPP_CLOUD_*` változók). A Calling erre a webhookra kerül
  (`calls` mező); a diagnózis ezeket a neveket ismeri fel.

## A gép állapota (diagnozis, 2026-12-03)

Viber: kliens nincs (deb, flatpak, snap, AppImage, .desktop, PATH: mind üres), `~/.ViberPC` nincs. WhatsApp: natív
kliens nincs, böngésző van (Chrome, Chromium, Firefox), a négy Cloud API-változó nincs beállítva, `aiortc` nincs.
Közös: Wayland-munkamenet (XWayland: `DISPLAY=:0`), az AT-SPI busz fut, de `IsEnabled=false`, `ScreenReaderEnabled=false`;
a PipeWire, a pipewire-pulse és a wireplumber fut.

## Források (lekérés: 2026-12-03)

[v-cdn]: https://download.cdn.viber.com/desktop/Linux/latest.json
[v-fh]: https://flathub.org/apps/com.viber.Viber
[v-fh-git]: https://github.com/flathub/com.viber.Viber/blob/master/com.viber.Viber.yml
[v-help]: https://help.viber.com/hc/en-us/articles/9210039148189-Supported-platforms
[v-bot]: https://developers.viber.com/docs/api/rest-bot-api/
[v-tos]: https://www.viber.com/en/terms/viber-terms-use/
[v-fup]: https://www.viber.com/en/terms/fair-usage-policy/
[p-rd]: https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html
[qt-a11y]: https://doc.qt.io/qt-6/qaccessible.html
[w-faq]: https://faq.whatsapp.com/2092488194268012
[w-blog]: https://blog.whatsapp.com/introducing-web-calling-on-whatsapp-plus-more-new-updates
[w-tos]: https://www.whatsapp.com/legal/terms-of-service-eea
[w-call]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling
[w-bic]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/business-initiated-calls
[w-uic]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/user-initiated-calls
[w-perm]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/user-call-permissions
[w-price]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/pricing/
[w-gyik]: https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/faq/
[w-ai]: https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform/

- Viber kiadási jegyzék (gyártói CDN): <https://download.cdn.viber.com/desktop/Linux/latest.json>
- Viber a Flathubon és a csomag manifestje: <https://flathub.org/apps/com.viber.Viber>, <https://github.com/flathub/com.viber.Viber/blob/master/com.viber.Viber.yml>
- Viber súgó, támogatott platformok: <https://help.viber.com/hc/en-us/articles/9210039148189-Supported-platforms>
- Viber REST bot API: <https://developers.viber.com/docs/api/rest-bot-api/>
- Viber felhasználási feltételek (2026-08-18) és Fair Usage Policy (2026-03-23): <https://www.viber.com/en/terms/viber-terms-use/>, <https://www.viber.com/en/terms/fair-usage-policy/>
- xdg-desktop-portal RemoteDesktop: <https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html>
- Qt QAccessible (Linux AT-SPI): <https://doc.qt.io/qt-6/qaccessible.html>
- WhatsApp súgó, Web-hívás: <https://faq.whatsapp.com/2092488194268012>; blog (2026-07-28): <https://blog.whatsapp.com/introducing-web-calling-on-whatsapp-plus-more-new-updates>
- WhatsApp feltételek, EGT (2026-08-17): <https://www.whatsapp.com/legal/terms-of-service-eea>
- Meta Cloud API Calling: áttekintés, kimenő, bejövő, engedélyek, díjak, GYIK: <https://developers.facebook.com/documentation/business-messaging/whatsapp/calling> és alatta `/business-initiated-calls`, `/user-initiated-calls`, `/user-call-permissions`, `/pricing/`, `/faq/`
- Meta „AI Providers” kikötés (másodlagos forrás, a kikötés szó szerinti szövegével): <https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform/>
