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
| **ntfy** | **Hermes** (ÚJ) | Push a telefonra (ntfy.sh vagy saját szerver). Új függőség nem kell (httpx). 12-02: **csak kimenő**, a bejövő irány zárva (7. pont). |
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
| **ntfy** | **ÁTVÉVE** | Olcsó push a telefonra. 12-02: ez a kabin-jelzés útja (`kabin_jelzes.py`, a gazda-jelzés kivételén: 7. pont). Alapból KI. |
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
- (12-02, 7. pont) `gazda_jelzes.py`: a bizalmi kapu szűk kivétele (a gazda-jelzés). `kabin_jelzes.py`: a kabin-jelzés és
  az olvasás-nyugta útja. `csatorna_hermes._ntfy_alosztaly`: az ntfy csak kimenő, a cím és a link a sablonból.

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
8. **Az ntfy csak kimenő (12-02):** a Hermes-illesztő kétirányú (a téma figyelése + visszhang-címke). Nálunk a téma
   figyelése nem indul, a Kozpont az ntfy-ról jövő üzenetet eldobja. Ok: a témára bárki írhat, aki ismeri, tehát onnan
   nem jöhet parancs. A „hermes-agent” címke sem megy ki (nincs bejövő irány, amit szűrne; a telefonon a mi nevünk áll).
9. **A gazda-jelzés kivétele (12-02):** lásd 7. pont.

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
| **ntfy** (push a telefonra) | Hermes (csak kimenő) | Az ntfy app a telefonra, feliratkozás egy 32 jeles véletlen témára (`python gazda_jelzes.py tema`). Env: `CSATORNAK=ntfy`, `NTFY_TOPIC`, `CSATORNA_NTFY_KULDES=1`, a kabin-jelzéshez `KABIN_JELZES=ntfy`. Engedélylista nem kell (bejövő nincs). A kabin-jelzéshez a bizalmi kapu élesítése NEM kell (7. pont). Ha minden értesítés ide menjen: `ERTESITES_CSATORNA=ntfy` — az tartalmat visz, ezért az a kapu élesítésével jár. | 10 perc | A téma neve a jelszó. Az ntfy.sh nem végpont-titkosított, ezért pushban csak a tartalom nélküli jelzés megy. Webhook nem kell. |
| **E-mail** | Hermes | Egy SAJÁT postafiók a Bridge-nek (nem a Kommandant Gmailje), alkalmazásjelszóval. Env: `EMAIL_ADDRESS`, `EMAIL_PASSWORD`, `EMAIL_IMAP_HOST`, `EMAIL_SMTP_HOST`, `EMAIL_AUTHSERV_ID` (a fogadó szerver neve, pl. `mx.google.com`), `CSATORNA_EMAIL_ENGEDETT=<a Kommandant címe>`. | 30 perc | Csak igazolt (DMARC/SPF/DKIM) feladó jut be. Az idegen levelet a postafiókban olvasottra állítja, ezért kell saját fiók. A levél személyes, csak Claude kapja. |
| **SMS** (Twilio) | Hermes | Twilio-fiók és szám (fizetős, ezt a Kommandant intézi). Env: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `BRIDGE_PUBLIC_URL`. Webhook: `https://<bridge>/hook/twilio`. A `requirements.txt`-be fel kell venni: `aiohttp`. | 30–60 perc | Üzenetenként díjas, és az SMS nem titkosított. |
| **Signal** | Hermes (signal-cli démon) | Egy külön szám a Bridge-nek (SIM vagy virtuális, ezt a Kommandant szerzi be). Egy új Railway-szolgáltatás: `signal-cli daemon --http`, belső hálózaton. A regisztrációs kód a Kommandant telefonjára jön, tehát jelen kell lennie. Env: `SIGNAL_HTTP_URL`, `SIGNAL_ACCOUNT`, `CSATORNA_SIGNAL_ENGEDETT=+36…`. Webhook nem kell. | 1–2 óra | A signal-cli nem hivatalos kliens, protokollváltásnál frissíteni kell. A legbiztonságosabb csatorna (végpont-titkosított). |
| **WhatsApp** (Meta Cloud API) | Hermes (aiohttp nélkül OpenJarvis) | Meta Business-fiók, WhatsApp-app és egy szám (a Kommandant saját WhatsApp-száma nem lehet). Env: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`. Webhook: `https://<bridge>/hook/whatsapp`. A Hermeshez: `aiohttp` a requirements-be. | 2–4 óra (a Meta-ellenőrzés napokig is tarthat) | Kezdeményezni csak sablonnal lehet (24 órás ablak). Beszélgetésenként díjas. |
| Discord | OpenJarvis | Discord-bot a Developer Portalon, meghívva a Kommandant szerverére. Env: `DISCORD_BOT_TOKEN`. Új függőség: `discord.py`. | 30 perc | Csak szöveg. Új függőség. |
| Slack | OpenJarvis | Slack-app (socket mode) és két kulcs. Új függőség: `slack_sdk`. | 30–60 perc | Csak szöveg. A saját üzenetét az engedélylista és a bot-hurok-őr fogja meg. |
| Matrix, Google Chat, Mattermost, LINE, IRC, BlueBubbles | OpenJarvis (csak küldés) | Csak értesítésre alkalmasak. A Hermes-változat a következő körben jön. | — | Válaszolni rajtuk nem lehet. |
| Teams | OpenJarvis — **hibás** | Ne kapcsoljuk be: a küldés mindig 401-et kap. | — | — |
| Telegram | a meglévő út | Változatlan. | — | — |
| **Signal — a SAJÁT fiókod** (8. pont) | signal-cli összekapcsolt eszközként a LAPTOPON (`~/faber/signal_gep.py`) | A telefonnal egy QR-kód beolvasása (a gépen: `signal_gep.py osszekapcsol`), a gépen a `signal-gep` szolgáltatás. Env: `CSATORNAK=signal-gep`, `CSATORNA_SIGNALGEP_ENGEDETT=<a saját számod>`, `CSATORNA_SIGNALGEP_KULDES=1`. Új szám, új Railway-szolgáltatás, webhook nem kell; a bizalmi kapu élesítése sem (8. pont). | 10 perc | Csak a „Megjegyzés magamnak” megy fel; ha a laptop ki van kapcsolva, a csatorna hallgat. |

**Javaslat a sorrendre:** az **ntfy** elsőnek (10 perc, nem kell webhook és új függőség, és megoldja a kabin-jelzést).
Utána a **Signal**, ha a Kommandant kéri a legbiztonságosabb kétirányú csatornát. Az **e-mail** akkor, ha a Bridge-nek
saját postafiókot nyitunk.

---

## 7. Az első próba: az ntfy (12-02)

A Kommandant, 12-02: „A csatornák közül valamit ki kéne próbálni.” Az első az ntfy: push a telefonra, fiók, webhook
és új függőség nélkül. Az első dolga a kabin-jelzés (az OpenBot-szabály, `~/Claus/refs/openbot_frissites_20261202.md`).

### A bizalmi kapu kivétele: a GAZDA-JELZÉS (`gazda_jelzes.py`)

A Kommandant, 11-29: „A bizalmi kaput még nem élesítjük.” A kapu célja, hogy kifelé, MÁSNAK semmi ne menjen a
jóváhagyása nélkül. A Kommandant saját telefonjára menő, tartalom nélküli jelzés nem ilyen cselekvés: ugyanaz, mint ma
a Telegram-értesítés neki (a kapu `tervezet` osztálya: „a Kommandant elé kerül … kifelé nem hat”). Ezért ez az egy
fajta küldés `BIZALOM_MOD=el` nélkül is mehet, ha MIND a három igaz:

1. a csatorna a Kommandant saját jelzőcsatornája: ma csak az ntfy, a `CSATORNA_NTFY_KULDES=1` kapcsolóval;
2. a címzett a gazda: a `NTFY_TOPIC` téma (a kiadási téma és az élő illesztő témája is ez);
3. a szöveg a gépi jelzés-sablonból jön (`gazda_jelzes.SABLONOK`), nem a modell szövegéből. A hívó csak `Jelzes`-t
   adhat (a sablon kulcsa + egy fehérlistás nézet-azonosító); a szöveget, a címet és a linket a kód rakja össze.

A 3. pont oka: az ntfy.sh nyilvános szerver. A téma titkos, de a tartalom ott átmegy. Ezért SZEMÉLYES TARTALOM NEM
MEHET KI: se a kérdés, se a válasz, se név. Minden más küldés (más címzett, más csatorna, a modell szövege, a közös
értesítő `ERTESITES_CSATORNA=ntfy`-jal) változatlanul a kapura vár. A tesztek mindkét irányt őrzik
(`tests/test_gazda_jelzes.py`).

### Bejövő irány NINCS

Az ntfy-témán bárki írhat, aki ismeri. Az onnan jövő üzenet ezért nem lehet a Kommandant parancsa. A kód zárja: a téma
figyelése el sem indul (`csatorna_hermes._ntfy_alosztaly`), és ha mégis jönne valami, a Kozpont az engedélylistától
függetlenül eldobja (`csatornak.CSAK_KIMENO`). Teszt: `test_ntfy_csak_kimeno_a_figyelo_nem_indul_es_a_kozpont_is_eldobja`.

### A kabin-jelzés (`kabin_jelzes.py`)

Ha a kabinból indított kör véget ér, és `KABIN_JELZES_MP` (alap 45) mp után is olvasatlan, EGY jelzés megy: „Kész a
válasz a kabinban · Claus” (hibánál: „A kör hibával állt meg, a részlet a kabinban · Claus”). Koppintásra a kabin annak
az ügynöknek az ablakával nyílik. Körönként egyszer, ismétlés nincs. Kapcsoló: `KABIN_JELZES=ntfy|ki`, alap KI.

Olvasottság: a kabin eddig nem tudta. A kliens 0,9 mp-enként kérdezi a kör állapotát, de ezt a háttérben futó lap is
megteszi, SSE nincs, a „látott” jel csak a böngészőben él. Ezért új az olvasás-nyugta: a kabin-JS a kész kört akkor
nyugtázza (`POST /api/ui/chat/{kor_id}/olvasva`), amikor a lap látható, és épp annak a beszélgetésnek a nézete van
nyitva. Ha nem, akkor amikor azzá válik.

### A próbapush

`python gazda_jelzes.py proba`, 12-02: egy egyszer használatos, véletlen témára, „próba” tartalommal, a teljes úton
(Kozpont → Hermes ntfy-illesztő), árnyékban lévő bizalmi kapuval. Az ntfy.sh válasza: **HTTP 200**.

---

## 8. A saját Signal a gépen (12-02)

A Kommandant, 12-02: „nekem van signalom. de hogyan tudom a saját signalomat erre kötni?” A választott út („mehet”):
a signal-cli ÖSSZEKAPCSOLT ESZKÖZKÉNT (mint a Signal Desktop) a LAPTOPON fut, a futár mellett, nem a Railway-en. A
Signal-fiók kulcsai és a többi beszélgetés így soha nem hagyják el a gépet.

### Felülírás: miben tér el a Hermes Signal-illesztőjétől (a SIABOT-elv nyert)
| Hermes (`plugins/platforms/signal/adapter.py`) | Nálunk | Melyik elv |
|---|---|---|
| A signal-cli démon a szerver mellett fut, a bot SAJÁT számával; minden engedett feladó beszélhet vele. | A Kommandant SAJÁT fiókja, összekapcsolt eszközként a laptopon. A gép a legelső lépésben eldob mindent, ami nem a „Megjegyzés magamnak”; csak az megy fel. | Személyes adat csak a gépen; a kapu felül |
| A Note to Self egy a sok beszélgetés közül (`_unwrap_sync_message`), a csoport is bejöhet. | CSAK a Note to Self: a saját eszközről, magának, nem csoportba küldött, sima szöveges, friss (24 óra) üzenet. Melléklet le sem töltődik. | Személyes adat |
| A válasz bárkinek mehet, akitől kérdés jött. | A válasz CSAK a Note to Self-be megy: a gép kódja a címzettet rögzíti (`noteToSelf`), a Bridge nem tudja máshová irányítani. | A mi kapunk felül |
| Visszhang-szűrő: az elküldött időbélyegek (LRU + TTL). | ÁTVÉVE (`Visszhang`), és mellé egy láthatatlan jel a válasz elején (U+2063): a saját válasz akkor sem megy fel, ha a gép újraindult. | — |

Átvett minta (nem a fájl): a `_unwrap_sync_message` (a Note to Self felismerése a `syncMessage.sentMessage`-ből) és a
`_track_sent_timestamp`/`_consume_sent_timestamp` (visszhang-szűrő). A gépi fájl első sora a forrást megnevezi.

### Az út
- **A gép** (`~/faber/signal_gep.py`, systemd: `signal-gep.service`): a signal-cli `jsonRpc` módban, KÜLÖN
  FOLYAMATKÉNT (stdin/stdout, soronként egy JSON). Kapcsolói: `--ignore-attachments --ignore-stories --ignore-avatars
  --ignore-stickers`, `--disable-send-log` (az elküldött szöveget a signal-cli nem tárolja újraküldésre), `--scrub-log`
  (a saját naplójából a szám kitakarva). Olvasási nyugta nincs (`--send-read-receipts` nincs).
- **Fel:** `POST /api/signal-gep/be` a gép munkáskulcsával (sha256("munkas:" + bot-token)) — CSAK azzal: a kabin
  sütije, a DELPHOI-kulcs, a `BRIDGE_MUNKAS_KULCSOK` ezen az úton nem nyit. A `csatornak.Kozpont`-ba megy
  (engedélylista: `CSATORNA_SIGNALGEP_ENGEDETT`; ismétlés-szűrő; közös előzmény a kabinnal és a Telegrammal).
  A kör MINDIG személyes (`csatornak.MINDIG_SZEMELYES`): csak Claude kapja.
- **Le:** a válasz a `signal_gep_kimeno` sorba (Postgres, a `pgtar.sema` hozza létre), a gép `GET /api/signal-gep/ki`
  hosszú lekérdezéssel veszi fel, elküldi, `POST /api/signal-gep/nyugta`. Bérlet 120 mp, legfeljebb 5 próba, 24 óra után
  elavul; a kézbesített sor szövege törlődik. Az OpenUI szöveges tartaléka itt is fut (`Kozpont._kuld`).

### A bizalmi kapu MÁSODIK kivétele: a GAZDA-VÁLASZ (`gazda_jelzes.valasz_szabad`)
A gazda-jelzés (7. pont) tartalom nélküli. Itt a szöveg TARTALOM (a kör válasza), mert a Signal végponttól végpontig
titkosít, és a címzett maga a Kommandant. A Kommandant ezt is jóváhagyta (12-02). Élesített kapu nélkül CSAK akkor megy,
ha MIND a négy igaz: (1) a csatorna a `signal-gep`; (2) `CSATORNA_SIGNALGEP_KULDES=1`; (3) a címzett az engedélylistán
van (a gazda); (4) a szöveg a kör válasza a gazda üzenetére (a `Kozpont.kuld_naplozva` és a napló újraküldése; a
közvetlen `kuld` — értesítés, jelentés, a modell saját küldése — NEM). Minden más a kapura vár; a közös értesítő
(`ERTESITES_CSATORNA=signal-gep`) élesítetlen kapuval Telegramra esik vissza. Tesztek: `tests/test_csatorna_signal_gep.py`
(a Bridge, mindkét irány) és `~/faber/teszt/teszt_signal_gep.py` (a gépi szűrő).

### Licenc
A signal-cli GPL-3.0 (github.com/AsamK/signal-cli). Külön folyamatként futtatjuk, a parancssorán és a JSON-RPC-jén át;
nem importáljuk, nem linkeljük, nem módosítjuk, és a repóba nem kerül. A telepített kiadás: 0.14.10, a natív Linux-build
(`~/.local/opt/signal-cli-0.14.10/`, a `~/.local/bin/signal-cli` erre mutat), az aláírása ellenőrizve (AsamK,
FA10 826A 7490 7F9E C6BB B7FC 2BA2 CD21 B5B0 9570). Java nem kell. A QR-képhez a `segno` (BSD-3, tiszta Python) a
`~/memoria-rag/.venv`-ben.

### Mi marad a gépen
- A signal-cli kulcstára és a fiók adatai: `~/.local/share/signal-cli` (könyvtár 700, fájl 600; a `signal_gep.py` minden
  indításkor rendbe teszi, a szolgáltatás `UMask=0077`-tel fut). A signal-cli ezt a saját formátumában tartja; ez a
  signal-cli belügye, a mi adatunk Postgresben van.
- A helyi beállítás (a szám, az összekapcsolás ideje): `~/.config/signal-gep/beallitas.json` (600, nincs gitben).
- A gép naplója (journal): csak óránkénti számsor (hány üzenet esett ki és miért); szöveg, szám, név nem.


---

## 9. Signal-üzenet MÁSNAK, a Kommandant jóváhagyásával (12-02 éjjel)

A Kommandant, 12-02 22:50: „nem tud küldeni üzenetet a Signalon” — „most az volt a kérés, hogy Leutnant néven küldje”.
Aznap a Leutnant Signal-eszköz híján szó nélkül e-mailt írt helyette (Bridge-posta #3508): „NEM emailt akartam küldeni,
hanem signal üzenetet.” 22:55: „csoportnak is kéne tudnia küldenie.”

### A SZABÁLY
1. **Másnak — személynek vagy csoportnak — Signal-üzenet CSAK a Kommandant kifejezett jóváhagyásával megy ki.** Az ügynök
   (Feldwebel, Leutnant, Coordinator) eszköze (`signal_kuld`) TERVEZETET ír, nem küld.
2. **A bizalmi kapu (`BIZALOM_MOD`) árnyékban marad. Ez nem a kapu élesítése, és nem új kivétel.** A levél és a naptár
   meglévő kódkapuja ez: a kapu árnyékában a `send_email` is a Kommandant „mehet”-jére megy ki, a naptár
   (`feldwebel/jovahagyas.py`) és a tweet (`twitter_poszt.py`) tervezete is csak az igenje után íródik ki. A
   `signal_kuld` osztálya a kapuban `tervezet` (mint a `calendar_create` és a `tweet_tervezet`), a tényleges küldés
   (`signal_kuldes`) `kuld`, és a „Mit tettem” lapra a Kommandant jóváhagyásával kerül (`bizalom.naplo_igen`).
3. **A Kommandant a meglévő úton dönt:** egy szó a legutóbbi kör tervezetére („mehet” / „nem”, bármelyik csatornán — a
   `bizalom.igen_kezel` mintájára, LLM nélkül), a Telegram-kártya gombja ([Mehet] / [Mégse], több jelöltnél
   jelöltenként egy gomb; a gomb-adat HMAC-aláírt, mint a javaslat-gombé), vagy a kabin munkapadja. MCP-kliens
   (web-Claus) nem hagyhatja jóvá (`action_draft_decide`: csak elvetni lehet).
4. **Amit a Kommandant megnevez, azt használjuk:** ha Signalt mond, az ügynök a `signal_kuld`-ot használja; ha nincs rá
   eszköze vagy nem megy, egy mondatban kimondja, és magától nem cseréli másik csatornára (mást csak javasolhat). A
   „Signalon írd meg …” szándékra a determinisztikus előtöltés (`eszkoz_ut.szandek`) a rejtett `signal_uzenet`
   kategóriát hozza, a levelezést (`send_email`) NEM — hacsak az e-mailt is ki nem mondja.
5. **Aláírás:** a saját nevében az ügynök neve áll a szöveg végén („Leutnant (Csizmadia Tamás MI-hadnagya)”), a Kommandant
   nevében „Csizmadia Tamás” (a levél aláírás-szabálya). Ha hiányzik, a kód teszi oda (`signal_kuld.alairassal`).
6. **Csoport:** jóváhagyással ugyanígy megy; a kártya kimondja: „CSOPORTBA megy: <név> (<N> tag)”. A BEJÖVŐ
   csoportüzenetet a gépi szűrő továbbra is eldobja: **a SIABOT a csoportok tartalmát nem látja, csak küldeni tud oda.**

### Az út
- **Tervezet** (`signal_kuld.py`): `action_drafts`, `kind='signal'` (a meglévő tábla, a `twitter_poszt.schema_biztosit`
  bővíti a CHECK-et — új SQLite-tábla nincs). Csak Claude-kör hívhatja (a névjegy személyes adat; a kör ettől védett).
- **Címzett-feloldás a GÉPEN** (`~/faber/signal_gep.py`, `masnak_felold`): a Bridge a NEVET adja, a gép a signal-cli
  helyi névjegyei (`listContacts`, a profilnevekkel) vagy csoportjai (`listGroups`, amelynek tagja) közül keresi ki.
  Fel CSAK a jelöltek mennek: név + a szám utolsó 2 jegye („Kovács Zoltán (…42)”), csoportnál név + tagszám, és egy
  átlátszatlan hivatkozás (HMAC a gép saját titkával — a számot a Bridge ebből sem tudja meg). **A névjegylista és a
  csoportlista nem megy fel.** Egy találat: mehet; több: a Kommandant választ (a szám, a gomb vagy a kabin); nulla:
  „nem találtam” (és hogy hol kereste).
- **Jóváhagyás → aláírt kimenő tétel** (Postgres: `signal_masnak`, a `pgtar.sema` hozza létre): HMAC-SHA256 a relay-kulcs
  mintáján (sha256("signal-masnak:" + bot-token); ugyanaz a forrás, mint a `faber_relay` és a munkáskulcs, külön
  címkével). Az aláírás a tervezet azonosítóját, a címzett NEVÉT, a TÍPUSÁT (személy / csoport), a választott jelöltet,
  a szöveg hash-ét és a jóváhagyás idejét fedi: **személyre jóváhagyott tervezet csoportba nem mehet, és fordítva.**
- **A gép** (`masnak_kuld`): a fő szabály változatlan (magától CSAK a „Megjegyzés magamnak”). Másnak csak érvényes
  aláírásra, a jóváhagyás után 30 percen belül, a szöveg hash-ét újraszámolva, és csak ha a név most is pontosan egy
  címzettre (a választott jelöltre) illik. **Egy tervezet egyszer megy ki:** a Bridge tervezetenként egy élő küldést
  enged (egyedi index), a tételt egyszer adja ki; ha a gép nem nyugtáz, „bizonytalan” lesz, és SOHA nem ismétlődik
  magától; a gép maga is zárja az ismétlést. Lejárt tétel nem megy ki, és ezt jelezzük.
- **Visszajelzés:** egy mondat a kártyára és oda, ahol a Kommandant jóváhagyta (a jóváhagyó kör válasza: Telegram, kabin,
  vagy a Signal-kör „Megjegyzés magamnak”-ja — ez a kör válasza a gazda üzenetére, a 8. pont kivételén). Ha a gép a
  várakozási időn (20 mp) túl nyugtáz, a közös értesítő viszi (`csatorna_bekotes.ertesit`; élesítetlen kapuval
  Telegram — a meglévő szabály). A szöveg és a szám naplóba nem kerül; a kézbesített tétel szövege törlődik.
- **A régi gép** (a `masnak=1` nélkül) a másnak szóló sort nem kapja: a gép frissítése nélkül semmi nem változik.

### Kapcsolók
`SIGNAL_KULD` (alap: BE — csak tervezetet ír; a küldés a jóváhagyáson és a frissített gépen múlik; `ki` = az eszköz
hibát ad, a gép nem kap másnak szóló sort); `SIGNAL_KULD_FELOLD_VAR_MP` (8), `SIGNAL_KULD_VAR_MP` (20).

### Mi marad a gépen (kiegészítés a 8. ponthoz)
A jelölt-hivatkozás saját titka: `ref_titok` a `~/.config/signal-gep/beallitas.json`-ban (600; az első indításkor jön
létre). A névjegyeket és a csoportokat a gép minden feloldásnál a signal-cli-től kérdezi, nem tárolja.
