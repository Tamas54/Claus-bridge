# Viber bekötése — előkészítés (2026-12-06)

A Kommandant, 12-06: „majd a Vibert is csatlakoztassuk be. Ezt is készítsük elő.” Ez a lap nem épít semmit: leírja,
mi lehetséges, mi nem, mit kell a Kommandantnak elintéznie, és hová kötnénk be.

## Röviden

1. **Üzenet igen, külön bot-fiókkal.** A Viber Bot API-n egy *külön* Viber-bot beszélhet a Kommandanttal (mint ma a
   Telegram-bot). 2024. február 5. óta új botot csak kereskedelmi feltételekkel lehet nyitni: a Vibernél vagy egy
   hivatalos partnernél kell igényelni, és jóvá kell hagyniuk. A partnerek havi 100 eurós díjat írnak.
2. **Hívás nem.** A Bot API-ban nincs hanghívás. A „Viber Business Calls” partneren át megy (pl. Infobip), és csak
   bejövő hívás (az ügyfél hívja a céget). A Kommandant SAJÁT Viber-fiókját gép nem kezelheti: a Viber szabályai tiltják.
3. **Bekötés:** a meglévő csatornarétegbe (`csatorna_bekotes.py`) egy `BridgeViber` csatorna és egy aláírt webhook
   (`/hook/viber`) kell. Kód akkor kell, ha a Kommandant megszerezte a bot-tokent.

## Mi lehetséges

- **Bot API, üzenetküldés:** a bot a hitelesítő tokennel küld (`send_message`), a bejövő webhookon jön (`set_webhook`,
  „érvényes, hitelesített” HTTPS-cím) [1].
- **Csak feliratkozóknak:** a bot csak annak írhat, aki feliratkozott. Feliratkozás az, ha a felhasználó írt a botnak;
  a `conversation_started` után egy üdvözlő üzenet mehet [1]. A Kommandant ismerőseinek a bot tehát NEM írhat úgy, mint
  a Signal-tervezet (`signal_kuld`): ez a csatorna a Kommandant és a SIABOT között szól.
- **Díj:** 2024-02-05 óta új bot „csak kereskedelmi feltételekkel” [1][2]. Partneroldalak szerint a havi fenntartási
  díj 100 euró, a bot által kezdeményezett (munkameneten kívüli) üzenetet a címzett országa szerint számlázzák, és
  előzetes jóváhagyás kell, ami nem garantált [3]. A Viber saját díj-GYIK-je [4] és a terms-oldalak gépi lekéréskor
  403-at adtak (12-06): a pontos díjat igényléskor a Vibertől kell megkérdezni.

## Mi nem lehetséges

- **Hanghívás a Bot API-ban:** a Bot API leírása üzenettípusokat sorol (szöveg, kép, videó, fájl, hely, billentyűzet),
  hívást nem [1][3].
- **Business Calls:** üzleti fiókkal, partneren át (Infobip: WebRTC, SIP, Voice API), és csak bejövő irányban: „a
  vállalkozás fogadja a Viber-felhasználók hívásait” [5]. Kimenő hívásról a partner nem ír. Ezzel nem lehet a
  Kommandant nevében felhívni Zolit, ahogy a Signal-hangügynök teszi (`hanghivas`).
- **A saját fiók gépi kezelése:** a Viber méltányos használati szabályzata (2026. március) tiltja, hogy botokkal,
  szkriptekkel vagy más automatizált eszközzel küldjenek üzenetet vagy érjék el a szolgáltatást, kivéve a Viber jóváhagyott
  csatornáit és API-jait [6]. A Signal-gép mintája (összekapcsolt eszköz a laptopon) ezért Viberen NEM követhető. Ez
  egyezik a 12-03-i felméréssel (memória: hanghivas_signal_1203).

## Mit kell a Kommandantnak elintéznie

1. Eldönti, megéri-e a havi díj egy második üzenőcsatornáért (a Telegram és a Signal-gép már megvan).
2. Ha igen: igényel egy botot a Vibernél vagy egy hivatalos partnernél [1][2] (név, avatár, cég / magánszemély
   adatai, a kereskedelmi feltételek elfogadása).
3. A jóváhagyás után a bot adminfelületén („edit info”, vagy a Viber Admin Panel) megjelenik a **hitelesítő token** [1].
   Ezt a Railway-re kell tenni (`VIBER_AUTH_TOKEN`), gitbe soha. Mellé: `VIBER_BOT_NAME`, `VIBER_BOT_AVATAR`.
4. A saját Viberjéből egyszer ír a botnak (ettől feliratkozó); a Viber-azonosítóját a Bridge az első bejövő üzenetből
   kiírja, és ez kerül az engedélylistára (`CSATORNA_VIBER_ENGEDETT`).

## Hogyan kötnénk be (ha meglesz a token)

A meglévő csatornaréteg mintája (`csatorna_bekotes.py`; a WhatsApp és a Signal már így megy):

- **Illesztő:** az átvett `atvett/openjarvis/channels/viber_channel.py` (`ViberChannel`, `@ChannelRegistry.register("viber")`)
  küldeni tud (`viberbot` csomaggal), de a bejövő iránya üres: `on_message` csak regisztrál, webhookot nem kezel.
  Ezért egy `BridgeViber(ViberChannel)` alosztály kell a `_bridge_osztalyok()`-ba, a `BridgeWhatsApp` mintájára. A
  `viberbot` új függőség: a `CSOMAG` táblába kerül, a requirements.txt-be csak a Kommandant döntésével.
- **Webhook:** `/hook/viber` a `csatorna_bekotes.UTAK`-ban (az `api_kapu` a `/hook/*`-ot átengedi, az út maga
  hitelesít). A Viber a kérés törzsének HMAC-SHA256 aláírását küldi az `X-Viber-Content-Signature` fejlécben (kulcs: a
  bot tokenje): hamis aláírás → 401, ahogy a WhatsApp-hooknál. A `message` esemény a `Kozpont.bejovo_webhook`-ba
  megy (engedélylista, ismétlés-szűrő, közös előzmény); a `conversation_started` / `subscribed` csak napló.
- **Beállítás-tábla:** `KELL["viber"]` (`VIBER_AUTH_TOKEN`, `CSATORNA_VIBER_ENGEDETT`), `NEV["viber"] = "Viber (bot)"`,
  és a kabin Csatornák-kártyája. Indulás: `CSATORNAK=…,viber`.
- **Kapu:** a kimenő válasz a gazda-válasz kivételén megy (`gazda_jelzes.valasz_szabad`), mint a többi csatornán;
  másnak a bot nem ír (nem is tudna: csak feliratkozónak küldhet).
- **Hívás:** a `hanghivas/szolgaltatok/viber.py` váz marad, őszinte képesség-jelentéssel (nem támogatott). A `hivas`
  eszköz a Viber-kérésre kimondja az okát (`hivas_utemezo.NEM_MEGY`).

## Források (lekérve 2026-12-06)

1. Viber REST Bot API — https://developers.viber.com/docs/api/rest-bot-api/ („since 5.02.24, Viber bots can only be
   created on commercial terms”; token; `send_message` csak feliratkozónak; `set_webhook`)
2. Viber API access white paper — https://developers.viber.com/docs/general/api-access-white-paper/
3. SleekFlow: Viber API (2026) — https://sleekflow.io/blog/viber-api (havi 100 EUR, jóváhagyás, munkameneten kívüli
   üzenet díja; harmadik fél)
4. Rakuten Viber chatbot commercial model FAQ — https://help.viber.com/hc/en-us/articles/15383950711197 és Bot
   commercial model — https://help.viber.com/hc/articles/15247629658525 (gépi lekéréskor 403)
5. Infobip: Viber Business Calls — https://www.infobip.com/blog/viber-business-calls („receive inbound calls from
   Rakuten Viber end users”)
6. Viber Fair Usage Policy, 2026. március — https://www.viber.com/app/uploads/Viber-Fair-Usage-Policy-EN-March-2026.pdf
   (a keresőben megjelenő szöveg; a PDF gépi letöltése üres választ adott)
