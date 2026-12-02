<!-- Forrás: hermes-agent plugins/platforms/* + gateway/ @ 90f5ed2 (MIT) — a CSATORNÁK csomag átvételi naplója -->
# Hermes-átvétel — CSATORNÁK (2026-12-02)

**A parancs.** A Kommandant (12-02): „a WhatsApptól a mindenig van Hermesben konnektor, gyorsan vegyük át azokat is.”
Az ukáz (#3382) a gatewayt kihagyta. Ez a kérés felülírja, de csak a csatorna-illesztőkre: a Hermes gateway-futtatóját
(ülések, profil-multiplex, slash-parancsok, jóváhagyó gombok) NEM vettük át. Annak a dolgát nálunk a `csatornak.Kozpont`
végzi, a mi szabályainkkal.

**Forrás.** NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760`, MIT. Helyi másolat:
`~/Claus/refs/hermes-agent`. Minden átvett fájl első sora: `# Forrás: hermes-agent <útvonal> @ 90f5ed2 (MIT) — <mi változott>`.

**Ismételhető másolás.** `python atvett/hermes_agent/csatorna_masolo.py` írja újra a másolatokat. Az upstream fájlhoz
csak két dolgot ad: egy fejlécsort és az import-sorok átírását a kompat-rétegre. Minden saját eltérésünk a kompat-rétegben
(`atvett/hermes_agent/gateway/_kompat.py`, `base.py`, `config.py` …) vagy a Bridge vékony rétegében (`csatorna_hermes.py`)
van. Ezért egy újramásolás nem írja felül. A `test_a_masolat_az_upstream_fejleccel_es_import_atirassal_…` teszt őrzi,
hogy a másolatot kézzel senki nem írta át.

---

## 1. Csatornánkénti összevetés: Hermes vagy OpenJarvis

A mai csatornák az OpenJarvis illesztői (`atvett/openjarvis/channels/`, Apache-2.0). Ezek kicsik, többségük csak küldeni tud.
Nincs bennük média, darabolás, ismétlésszűrés, sebességkorlát-kezelés, és a hibát `debug` szinten nyelik el. A Hermes
illesztője minden csatornán teljesebb. Az átvétel azon múlt, hogy a gateway nélkül is fut-e, és kell-e hozzá új függőség.

| Csatorna | Ami fut | Indok (egy sor) |
|---|---|---|
| **WhatsApp** (Meta Cloud API) | **Hermes** `whatsapp_cloud` (aiohttp nélkül: OJ) | Média be/ki, olvasott-jelzés és gépelés, WhatsApp-formázás, darabolás. A webhook a beállított számhoz kötve, csoportüzenet elutasítva, idegen feladó a média letöltése ELŐTT kiszűrve. Az OJ csak küldeni tud, és szám nélkül is „csatlakozottnak” mondja magát. |
| WhatsApp (Baileys, nem hivatalos) | — (kizárva, mint eddig) | WhatsApp-Web protokoll Node-híddal: tiltás kockázata, és egy második WhatsApp-kliens a Kommandant számán. A `KIZART`-ban marad. |
| **Signal** | **Hermes** (signal-cli démon) | SSE-vel fogad, így nem kell webhook-továbbító: a Bridge kapcsolódik ki. Van benne sebességkorlát-ütemező, Retry-After, saját visszhang és „Jegyzet magamnak” szűrés, 👀/✅ reakció, gépelés, Signal-stílusok darabolva, AAC→M4A. Más háttér, mint az OJ `signal-cli-rest-api`-ja (`CSATORNA_SIGNAL_ILLESZTO=openjarvis`: a régi). |
| **SMS** (Twilio, Bridge-név: `twilio`) | **Hermes** `sms` | REST SDK nélkül, aláírás port-változattal, MessageSid-ismétlésszűrés, saját szám szűrése, markdown lecsupaszítva. Nyilvános cím nélkül nem indul. Az OJ-nak a `twilio` SDK kell, és az aláírást nem nézi. |
| **E-mail** | **Hermes** `email` | A feladót SPF/DKIM/DMARC igazolja (rögzített `authserv-id`), a levél törzse csak a fejléc-engedély után töltődik le, automatikus feladók kiszűrve, szál-követés. Az OJ bárkit beengedne hamis `From`-mal, ezért nálunk eddig csak kimenő volt. |
| **ntfy** | **Hermes** (ÚJ) | Push a telefonra (ntfy.sh vagy saját szerver), és vissza is lehet írni. Új függőség nem kell (httpx). |
| Discord | OpenJarvis (marad) | A Hermesé jobb, de 9,7 ezer sor, és mélyen a gatewayhez kötött (slash-parancs-szinkron, jóváhagyó nézetek, hangcsatorna, HERMES_HOME). Az OJ két hibáját a Kozpont fedi: a kezelő nem blokkol (`_szalrol`), a 2000 jeles darabolást a `HOSSZ` adja. |
| Slack | OpenJarvis (marad) | A Hermesé 8,5 ezer sor, Block Kit-jóváhagyással és slash-parancsokkal. Az OJ saját-üzenet hurkát az engedélylista és a bot-hurok-őr fogja meg. |
| Matrix | OpenJarvis (marad, csak küldés) | A Hermesé E2EE-vel jár, és a kripto-tár SQLite/asyncpg. Az OJ hibája: a tranzakció-azonosító újraindulás után ismétlődik (lásd 5., nyitott). |
| Google Chat | OpenJarvis (marad, egy szobás értesítő) | A Hermesé szolgáltatásfiókot és Pub/Sub-ot kér, a HTTP-mód a gateway `api_server`-ére épül. |
| Teams | OpenJarvis (**hibás**, nem ajánlott) | Az OJ `Bearer app_password`-dal küld, ez mindig 401. A Hermesé a `microsoft-teams-apps` SDK-t és Adaptive Card-jóváhagyást kér. Következő kör. |
| Mattermost | OpenJarvis (marad, csak küldés) | A Hermesé könnyű, de SSRF-védett letöltő segédeket kér (`ssrf_checked_aiohttp_get`, `read_httpx_body_with_limit`). Következő kör. |
| LINE | OpenJarvis (marad, csak küldés) | A Hermesé könnyű–közepes (válasz-token, saját média-URL-ek). Következő kör. |
| IRC | OpenJarvis (marad, csak küldés) | A Hermesé könnyű. Az OJ-é CRLF-befecskendezésre érzékeny (többsoros szöveg = nyers IRC-parancs). Következő kör, ha a Kommandant IRC-t akar. |
| BlueBubbles (iMessage) | OpenJarvis (marad, csak küldés) | Mac-en futó BlueBubbles-szerver kell hozzá. A Hermesé könnyű, következő kör. |
| Telegram | a meglévő út (`faber_relay.py`) | A 409-es ütközés tanulsága: a Bridge az EGYETLEN Telegram-lekérdező. Hermes-Telegram-illesztő nem indul. |

### Ami nálunk nem volt (a brief 2. pontja)

| Hermes-platform | Döntés | Indok |
|---|---|---|
| **ntfy** | **ÁTVÉVE** | Olcsó push a telefonra, ez lehet a kabin-jelzés útja (`ERTESITES_CSATORNA=ntfy`, vagy közvetlenül `Kozpont.kuld("ntfy", …)`). Alapból KI. |
| simplex | nem | Külön, mindig futó `simplex-chat` démon kellene hitelesítetlen helyi sockettel, a helyi tára (valószínűleg) SQLite. A privát üzenetet a Signal lefedi. |
| a2a (ügynök–ügynök) | most nem (lásd 6.) | Csatornaként sértené a kaput: a bejövő ügynök-kérésre az élő, memóriás ülés tervezet nélkül válaszolna, és az `a2a_call` azonnal küld. A protokoll-réteg (`protocol.py`: agent card, JSON-RPC, feladat-állapotok; `card_signature.py`; a `security.py` hitelesítése) a mi Starlette-utunk mögé tehető: a `_rpc_*` metódusok szótárt adnak, csak a stream és a subscribe ír közvetlenül a socketre. Ha kell, külön csomag, kimenő hívás tervezetig. |
| raft | nem | Egy szűk réteget kiszolgáló SaaS, a gépre telepített `raft` parancssor kell hozzá, és válaszolni csak shellből lehet. |
| photon (iMessage felhőn) | nem | Node-mellékfolyamat kell foltozott SDK-val, és egy harmadik fél minden szöveget olvas. |
| buzz (Nostr-közösség) | nem | Többtagú közösségekhez készült, Rust-bináris kell, és az aláírást maga nem ellenőrzi. |

---

## 2. Fájlonként: forrás → hová, mi változott

### Egész fájlok (az upstream + fejléc + import-átírás)
| Forrás | Hová | Változás |
|---|---|---|
| `plugins/platforms/signal/{adapter,signal_format,signal_rate_limit}.py` | `atvett/hermes_agent/plugins/platforms/signal/` | csak import |
| `plugins/platforms/whatsapp_cloud/adapter.py` | `…/plugins/platforms/whatsapp_cloud/` | csak import |
| `plugins/platforms/sms/adapter.py` | `…/plugins/platforms/sms/` | csak import |
| `plugins/platforms/email/adapter.py` | `…/plugins/platforms/email/` | csak import |
| `plugins/platforms/ntfy/adapter.py` | `…/plugins/platforms/ntfy/` | csak import |
| `gateway/platforms/{event,media_cache,send_targets,base_chunking,access_policy_mixin,whatsapp_common,_http_client_limits}.py` | `atvett/hermes_agent/gateway/platforms/` | csak import |
| `gateway/bot_loop_guard.py` | `atvett/hermes_agent/gateway/` | csak import (az óra a kompaté; a beállítás a `csatornak.bothurok_beallitas`) |
| `agent/markdown_tables.py` | `gateway/agent_markdown_tables.py` | a `wcwidth` helyett a kompat szélességmérője (a csomag nincs a Bridge-ben) |
| `speech/audio_container.py` | `gateway/speech_audio_container.py` | változatlan |

### Kivonatok (a kért nevek szó szerint, a függőségi zárlatukkal — a másoló generálja)
| Forrás | Hová | Mi |
|---|---|---|
| `gateway/platforms/helpers.py` (1416 sor) | `gateway/platforms/helpers.py` | ismétlésszűrő, `cancel_task`, `strip_markdown`, `send_chunks`, `redact_phone`, `hash_for_log`, a táblázat-tudatos darabolás segédei |
| `gateway/platforms/base.py` (4643 sor) | `gateway/platforms/_base_kivonat.py` | `SendResult`, `ExecApprovalPrompt`, `utf16_len`, a küldési hiba osztályozója, Ogg/Opus-átkódoló |
| `gateway/platforms/_shared.py` | `gateway/platforms/_shared.py` | titok- és beállítás-olvasók, `secrets_match`, `send_error`, `coerce_port` |
| `gateway/delivery_ledger.py` | `gateway/delivery_ledger.py` | a tiszta logika: azonosító, újrapróba-ütem (30 s, 120 s), áradás-várakozás, halott cél, jelölők |
| `gateway/dead_targets.py` | `gateway/dead_targets.py` | csak `classify_dead_error` |
| `utils/env.py`, `agent/async_utils.py`, `agent/retry_utils.py` | `gateway/_kivonat_*.py` | igaz-érték halmaz, szálbiztos ütemező, Retry-After értelmező |

### Pótlás (kézzel, a gateway helyett) — `atvett/hermes_agent/gateway/`
- `platforms/base.py`: a `BasePlatformAdapter` TÉNYLEG használt felülete: `build_source`, `handle_message` (a Bridge
  kezelőjének adja), állapotjelzés, `_is_sender_authorized` (a Bridge engedélylistáját kérdezi), `truncate_message`,
  média-gyorsítótár (`<tmp>/bridge-csatorna`, 0700, 24 órás takarítás), proxy-segédek üresen.
- `config.py` (`Platform`, `PlatformConfig`), `session.py` (`SessionSource` mezői), `rich_sent_store.py` (korlátos
  memória a JSON-fájl helyett), `base_exec_approval.py` (csak a fejléc — a Hermes parancs-jóváhagyása nálunk nem fut),
  `platforms/shared_ingress.py` (saját port SOHA: a kezelőket feljegyzi, a Bridge útja hívja), `_kompat.py` (titok-átfedés,
  fájl-utak, óra, `wcswidth`, napló-só, MAGYAR szövegek).

### A Bridge oldalán
- `csatorna_hermes.py`: `HermesCsatorna` (BaseChannel a Hermes-illesztő fölött), beállítás a MI env-neveinkből
  (`WHATSAPP_ACCESS_TOKEN`, `SIGNAL_ACCOUNT` …), a Hermes engedélylistája a mienkre állítva, webhook-továbbítás,
  `KELL` (a kész-lista adata). Az e-mail vékony alosztálya: a szál nélküli levél tárgya „Claus”, nem „Hermes Agent”.
- `csatorna_naplo.py`: a kézbesítés-napló Postgresen (`csatorna_bejovo`, `csatorna_kezbesites`; a `pgtar.sema` hozza létre).
- `csatornak.py` (Kozpont): `indit_async`, bot-hurok-őr, összevonás, napló, bejövő-jelölő horog, személyes jel.
- `csatorna_bekotes.py`: Hermes-gyárak az indításban, webhook → Hermes-illesztő, kabin-kártya (ntfy, illesztő-név).
- `server.py`: NEM változott (a `csatorna_bekotes.regisztral()` köti az utakat).

---

## 3. A gateway közös erősségei — mi került át, mi nem

| Erősség | Döntés | Hogyan |
|---|---|---|
| Kézbesítés-napló (`delivery_ledger`, `base_delivery_ledger`) | **ÁT** | Postgres (`csatorna_naplo.py`). A válasz a küldés előtt kerül a naplóba, a kézbesített nem megy ki kétszer, a bukott a Hermes ütemén megy újra. Ha már megérkezhetett, magyar jelöléssel megy újra. A bejövő üzenetet is foglalja (két példány, újraindulás, ismételt webhook esetén is egyszer fut). Futás-azonosító a pid helyett (konténerben a pid 1); deploy-átfedésnél 120 s türelem. |
| Darabolás (`base_chunking`) | **ÁT** | A Hermes-illesztő maga darabol (fence- és táblázat-tudatosan, `(1/3)` jelöléssel); a Kozpont ilyenkor nem vág bele (`sajat_darabolas`). Az OJ-csatornákon marad a `darabol`. |
| Bot-hurok-őr (`bot_loop_guard`) | **ÁT** | Szó szerint. Lánc legfeljebb 4 ugrással, ugyanaz a kérés kétszer nem, a válaszunkra adott válaszra nem felelünk, 5 percenként legfeljebb 20. Bot az, akit az illesztő annak jelöl, vagy aki a `CSATORNA_<NÉV>_BOTOK` listán van. |
| Média-gyorsítótár | **ÁT** (kompat) | Átmeneti könyvtár, 0700, 24 óránként takarítva (`media_takaritas` a háttérkörben). |
| Hangüzenet automatikus átírása | **ÁT** | A Hermes-illesztő letölti a hangot (csak a gazdától), a Kozpont a meglévő `hang.py` átírójának adja. |
| Webhook-összevonás (`webhook_coalesce`) | **nem**, helyette a csatorna-megfelelője | A `webhook_coalesce` az általános webhook-utak eseményeit vonja össze (PR-pusholások), ilyet a csatornák nem használnak. A csatornák megfelelője a Hermes `merge_pending_message_event`-je (merge_text), ez ÁT került: egy foglalt beszélgetésbe érkező üzenetek egy következő körben futnak (`CSATORNA_OSSZEVONAS`). |
| Némítás (`chat_mute`) | **nem** | Csoportban figyelő botnak való. Nálunk a csatornán csak a Kommandant magánüzenete jut be, és a saját üzenetét nem némítjuk. Az értesítés-némítás (NOTRUF kivételével) külön döntés lenne. |

---

## 4. Felülírások — ahol a SIABOT elve nyert

1. **A mi kapunk felül:** a Hermes saját engedélylistáját (`SIGNAL_ALLOWED_USERS`, `allow_from`, `EMAIL_ALLOWED_USERS`)
   a MI listánkra állítjuk, a csoportokat kikapcsoljuk, az „engedj mindenkit” kapcsolókat üresre tesszük. A Kozpont
   minden üzenetnél újra ellenőriz. A küldés csak élesítve megy (`bizalom.elesitve()` és a csatorna kapcsolója).
2. **A Hermes parancs-jóváhagyó gombjai nem futnak** (WhatsApp-gomb, slash-confirm). A kifelé ható cselekvés kapuja a
   `bizalom.py` / `action_draft`; csatornán a belépés és a fizetés javaslata egy szóval nem hagyható jóvá (csak a kabinban).
3. **Saját port soha:** a Hermes webhookos illesztője saját aiohttp-portot nyitna. Nálunk a Bridge útja fogad, ELŐBB
   hitelesít, és csak utána adja tovább (az illesztő újra ellenőriz).
4. **Postgres:** a kézbesítés-napló és a bejövő foglalás Postgresben van. A Hermes JSON-fájljai (`rich_sent_store`,
   napló-só, halott célok) memóriába kerültek vagy kimaradtak.
5. **Személyes tartalom csak Claude-hoz:** az e-mail csatorna minden üzenete, és minden melléklettel érkező üzenet
   `SZEMELYES_JEL`-lel megy a körbe (`SZEMELYES_CSATORNAK`, alap: `email`).
6. **Magyar szöveg:** a Kommandantnak szóló illesztő-szövegek (Signal-ütemezés, újraküldés-jelölés) magyarul vannak,
   a levél tárgya „Claus”.
7. **Csoport nem kör:** a csoportüzenet sosem a Kommandant személyes kérése, a Kozpont elé sem jut.

---

## 5. Mi maradt ki, és mi a következő lépés

- **Mellékletek a modellhez:** ma a kép és az irat csak jelzésként jut a körbe („Melléklet érkezett…”), a hang átíródik.
  Következő lépés: bekötés a meglévő `analyze_image`-hez és az irattárhoz.
- **Mattermost, LINE, IRC, BlueBubbles Hermes-illesztője:** könnyű, a következő körben jön. A Mattermosthoz az SSRF-védett
  letöltő két segédje kell.
- **Teams:** a Hermes-illesztőhöz a `microsoft-teams-apps` SDK kell. Az OJ-é hibás, ne kapcsoljuk be.
- **Matrix (OJ):** a tranzakció-azonosító újraindulás után ismétlődik. Javítás: vékony alosztály véletlen azonosítóval,
  ha a Matrix sorra kerül.
- **WhatsApp 24 órás ablak:** a Bridge-kezdeményezett üzenethez (értesítés) a Meta sablont kér, ez nincs bekötve. Válasz
  24 órán belül megy.
- **a2a:** most nem került át (lásd 1.).

---

## 6. Kész-lista a Kommandantnak — melyik csatorna induljon először

Minden csatorna alapból KI. A bekapcsolás minden soron három lépés: a beállítás a Railway-en, a `CSATORNAK` listába
a név, és két kapcsoló (`CSATORNA_<NÉV>_ENGEDETT` a Kommandant azonosítója, `CSATORNA_<NÉV>_KULDES=1`). Küldeni csak
élesített bizalmi kapuval lehet (`BIZALOM_MOD=el`).

| Csatorna | Melyik illesztő fut | Mi kell a bekapcsoláshoz | Becsült idő | Kockázat |
|---|---|---|---|---|
| **ntfy** (push a telefonra) | Hermes | Az ntfy app a telefonra, feliratkozás egy hosszú, véletlen témára. Ajánlott egy ingyenes ntfy.sh-fiók a hozzáférési kulcshoz. Env: `NTFY_TOPIC`, `NTFY_TOKEN` (ajánlott), `CSATORNA_NTFY_ENGEDETT=<téma>`. Ha minden értesítés ide menjen: `ERTESITES_CSATORNA=ntfy`. | 10 perc | A téma neve a jelszó. Kulcs nélkül aki kitalálja, olvashatja és írhatja. Az ntfy.sh nem végpont-titkosított, ezért személyes adat ne menjen pushban. Webhook nem kell. |
| **E-mail** | Hermes | Egy SAJÁT postafiók a Bridge-nek (nem a Kommandant Gmailje), alkalmazásjelszóval. Env: `EMAIL_ADDRESS`, `EMAIL_PASSWORD`, `EMAIL_IMAP_HOST`, `EMAIL_SMTP_HOST`, `EMAIL_AUTHSERV_ID` (a fogadó szerver neve, pl. `mx.google.com`), `CSATORNA_EMAIL_ENGEDETT=<a Kommandant címe>`. | 30 perc | Csak igazolt (DMARC/SPF/DKIM) feladó jut be. Az idegen levelet a postafiókban olvasottra állítja, ezért kell saját fiók. A levél személyes, csak Claude kapja. |
| **SMS** (Twilio) | Hermes | Twilio-fiók és szám (fizetős, ezt a Kommandant intézi). Env: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `BRIDGE_PUBLIC_URL`. Webhook: `https://<bridge>/hook/twilio`. A `requirements.txt`-be fel kell venni: `aiohttp`. | 30–60 perc | Üzenetenként díjas, és az SMS nem titkosított. |
| **Signal** | Hermes (signal-cli démon) | Egy külön szám a Bridge-nek (SIM vagy virtuális, ezt a Kommandant szerzi be). Egy új Railway-szolgáltatás: `signal-cli daemon --http`, belső hálózaton. A regisztrációs kód a Kommandant telefonjára jön, tehát jelen kell lennie. Env: `SIGNAL_HTTP_URL`, `SIGNAL_ACCOUNT`, `CSATORNA_SIGNAL_ENGEDETT=+36…`. Webhook nem kell. | 1–2 óra | A signal-cli nem hivatalos kliens, protokollváltásnál frissíteni kell. A legbiztonságosabb csatorna (végpont-titkosított). |
| **WhatsApp** (Meta Cloud API) | Hermes (aiohttp nélkül OpenJarvis) | Meta Business-fiók, WhatsApp-app és egy szám (a Kommandant saját WhatsApp-száma nem lehet). Env: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`. Webhook: `https://<bridge>/hook/whatsapp`. A Hermeshez: `aiohttp` a requirements-be. | 2–4 óra (a Meta-ellenőrzés napokig is tarthat) | Kezdeményezni csak sablonnal lehet (24 órás ablak). Beszélgetésenként díjas. |
| Discord | OpenJarvis | Discord-bot a Developer Portalon, meghívva a Kommandant szerverére. Env: `DISCORD_BOT_TOKEN`. Új függőség: `discord.py`. | 30 perc | Csak szöveg. Új függőség. |
| Slack | OpenJarvis | Slack-app (socket mode) és két kulcs. Új függőség: `slack_sdk`. | 30–60 perc | Csak szöveg. A saját üzenetét az engedélylista és a bot-hurok-őr fogja meg. |
| Matrix, Google Chat, Mattermost, LINE, IRC, BlueBubbles | OpenJarvis (csak küldés) | Csak értesítésre alkalmasak. A Hermes-változat a következő körben jön. | — | Válaszolni rajtuk nem lehet. |
| Teams | OpenJarvis — **hibás** | Ne kapcsoljuk be: a küldés mindig 401-et kap. | — | — |
| Telegram | a meglévő út | Változatlan. | — | — |

**Javaslat a sorrendre:** az **ntfy** elsőnek (10 perc, nem kell webhook és új függőség, és megoldja a kabin-jelzést).
Utána a **Signal**, ha a Kommandant kéri a legbiztonságosabb kétirányú csatornát. Az **e-mail** akkor, ha a Bridge-nek
saját postafiókot nyitunk.
