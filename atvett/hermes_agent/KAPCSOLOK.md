<!-- Forrás: a Hermes-átvétel csomagjainak átvételi naplói (atvetel/*.md, 5. pont) + az egyesítés (siabot_bekotes.py) — a kapcsolók egy táblában, 2026-12-02. -->
# A Hermes-átvétel kapcsolói — egy helyen (SIABOT, 2026-12-02)

Minden új viselkedés környezeti kapcsoló mögött van. A tábla az alapállást (amit a Railway-változó NÉLKÜL tesz) és az
okát mondja meg. Új Railway-változó az élesítéshez NEM kell: minden alapállás a Kommandant döntése vagy a biztonságos
(árnyék / KI) út. Az új táblákat a `pgtar.sema` magától létrehozza (CREATE TABLE IF NOT EXISTS), ALTER nincs.

Jelek: **BE** = élőben hat · **ÁRNYÉK** = mér és naplóz, nem változtat · **KI** = nem fut.

## Skill és memória (h1)

A tanulókör (2. kör): `TANULOKOR` = **ÁRNYÉK** (alap; a kör lefut, másolaton ír, élesben semmi nem változik, Faber-jel
és H3-javaslat nem megy) | `be` | `ki`; `TANULOKOR_MEMORIA_N` / `_SKILL_N` (10 / 10, a Hermes ütemszámai),
`TANULOKOR_KERET_USD` (0,40 $ / kör), `TANULOKOR_NAPI_KERET_USD` (3 $ / nap). Miért árnyék: egy hét mérés után `be`.

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `SKILL_KURATOR` | **BE** (`el`) | az éjszakai kurátor: aktív → elavult (14 nap) → archivált (30 nap); soha nem töröl, előtte mentés; `arnyek`: csak számol; `ki` | a Kommandant 12-02: a kurátor archivál; az első éjszaka csak magot vet |
| `SKILL_KURATOR_ELAVULT_NAP` / `_ARCHIVAL_NAP` / `_INTERVALLUM_ORA` / `_MENTES_DB` | 14 / 30 / 24 / 7 | a kurátor küszöbei, gyakorisága, a megőrzött mentések | a Hermes értékei (a mentés 2 → 7: nálunk éjjelente fut) |
| `SKILL_TELEPITES` | **BE** | skill telepítése linkről (GitHub / skills.sh, rögzített commit, szkenner, napló); `ki` tiltja | csak a Kommandant kérésére fut (kabin) |
| `MEMORIA_MAG` | **BE** | a tartós memória (Rólad / Jegyzetek) a beszélgetés elején, befagyasztva, csak Claude-körben | a Kommandant videója (a Hermes tippjei); a tár üresen 0 token |
| `MEMORIA_IRAS_JOVAHAGYAS` | **KI** | `torles`: a felügyelet nélküli író (tanulókör) csak hozzáad, a javítás/törlés függő (a kabin dönt); `be`: minden írás függő | a Kommandant 12-02: a tanulókör szabadon ír |
| `SKILL_IRAS_JOVAHAGYAS` | KI — **nincs bekötve** | a Hermes skill-kapuja (`write_approval`, SKILLS) megvan, de a skill-kezelő nem hívja: a skill-írás helyett a skill-napló egylépéses visszavonása véd | a Kommandant 12-02 (szabad tanulókör); ha függő tár kell, a tanulókör (2. kör) köti be — addig a kapcsoló hatástalan |
| `GITHUB_TOKEN` | — | ha van, a skill-telepítés GitHub-API-hívásaihoz | nélküle is megy (nyilvános repó, alacsonyabb limit) |

## A megállási kapu, az alügynökök, a teendőlista (h2-kapu)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `MEGALLASI_KAPU` | **ÁRNYÉK** | a „kész” csak gépi bizonyítékkal: `be`: visszatol (a feladat-ügynök, a Coordinator, a Nachtschicht és a munkasor kártyája); árnyékban az ítélet a futás adatába kerül | a visszatolás plusz modellkör (pénz): előbb mérni, hányszor tolna vissza |
| `BIZONYITEKNAPLO` | **BE** | a bizonyítékok gyűjtése (`bizonyitek_esemeny`, `bizonyitek_allapot`) | csak napló, nem változtat semmin |
| `ALUGYNOK_FEGYELEM` | **ÁRNYÉK** | mélység és gyerekszám plafon, szünet; árnyékban csak napló (a zárt hibázás és a takarítás fut) | a Hermes-mélység (1) a mai A → B → C láncot A → B-re vágná — a Kommandant döntése |
| `ALUGYNOK_MAX_MELYSEG` / `_MAX_GYEREK` / `_SZUNET` | 1 / 10 / ki | a plafonok és a vészfék | a Hermes értékei |
| `ALUGYNOK_FOLYTATAS` | **KI** | az újraindulás szakította ai_task magától folytatódik (legfeljebb 2 próba, 360 perces határidő: `ALUGYNOK_FOLYTATAS_HATARIDO_PERC`) | a Hermesben is opt-in |

## A munkasor (h2-munkasor)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `MUNKASOR_MOD` | **ÁRNYÉK** | `el`: a feladat bontása kártyákra, párhuzamos munkásokkal; árnyékban a diszpécser számol, munkás nem indul; `ki` | új motor: előbb árnyékban |
| `MUNKASOR_PARHUZAMOS` / `_FUTAS_USD` / `_FUTAS_S` | 3 / 0,50 $ / 480 mp | egyszerre futó munkás, futásonkénti pénz- és időkeret | a feladat-ügynök keretei szerint |
| `MUNKASOR_EJ_USD` / `_EJ_PERC` | 5 $ / 240 perc | az éjszakai keret; elfogyva megállás (`keret`), nem hiba | a Kommandant kérése (a keret megállás) |
| `MUNKASOR_KUDARC_HATAR` / `_FOGLALAS_TTL_S` / `_ALAP_SZEREP` | 2 / 900 mp / kutato | két kudarc után zár; a foglalás élettartama; a gazda nélküli kártya szerepe | a Hermes invariánsai |
| `MUNKASOR_FABER` | **KI** (egyesítés) | a Faber sávja a bontó névsorába | amíg a gépi Faber nem húz a munkasorból, a neki bontott kártyát senki nem vinné |

## A kezdeményezés (h3)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `CRON_REND` | **BE** | léptetés indítás előtt, függő slot, pótlási ablak, „kimaradt ×N”, feladatonkénti időzóna; `ki` = a régi percre-illesztés | a Kommandant 12-02 |
| `CRON_POTLAS` | **KI** | az ablakon túli késés egy pótló futással (`be`); KI: „kimaradt ×N” | egy hosszabb leállás után ne induljon minden egyszerre |
| `CRON_TETLENSEG` / `_S` / `CRON_PLAFON_S` | **BE** / 600 mp / 2 óra | a feladat-ügynököt a tétlenség állítja meg a falióra helyett; a plafon a végső háló | a Kommandant 12-02 |
| `INCIDENS` / `INCIDENS_ISMETLES_ORA` | **BE** / 0 | a hibák incidensbe, a nyugtázott nem csörög; 0 = minden alkalommal szól (mint ma) | a hallgatás a legrosszabb hibajelzés |
| `KEZDEMENYEZES` / `KEZDEMENYEZES_ORA` | **BE** / 10 | a napi javaslat-magvetés (adat nélkül nincs javaslat) és a szóbeli felismerés | a Kommandant 12-02 |
| `JAVASLAT_TELEGRAM` | **BE** | a napi javaslatok a Nachtschicht REGGELI BLOKKJÁBAN (a „mit tanult” sorral együtt, egy üzenetben; döntés szóban „#J3 kérem” vagy a kabinban); ha a reggeli jelentés elmaradt, 10 órakor Telegram-kártya gombokkal, az első kártyán a napi sorral; `ki`: csak a kabin | a Kommandant 12-02: „Javaslat jöhet.”; a simítás: egy reggeli blokk, nem három üzenet |

## Biztonság és használat (h4)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `PADLO_MOD` | **BE** (`el`) | a feltétlen tiltás (gyökér törlése, titok kiolvasása, kiszivárogtatás) minden automatikus futás előtt; `arnyek`: csak napló | a mi automatikus útjainkon nincs ember, aki jóváhagyna |
| `PADLO_OR_MODELL` | **KI** | a jelölt kódnál a Claude-őr (APPROVE/DENY, Postgresbe; ESCALATE → erősebb Claude) | plusz modellhívás: előbb a padló mérése |
| `PADLO_TILTAS` | üres | a Kommandant saját tiltólistája (glob) | — |
| `FENYEGETES_JELOLES` | **BE** | a kívülről jött szöveg prompt-injekciója megjelölve (adatblokk, kivonat, MCP-válasz, csatorna), eldobás nélkül | csak jelöl, nem dob el |

## Faber (önfejlesztő)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `FABER_EJJELI_KERET_USD` / `_PERC` | 5 $ / 120 perc | a FEJLESZT-munka éjszakai kerete; elfogyva megállás, a következő éjszaka folytatja | #3383 |
| `FABER_FEJLESZT_KERDEZ_MINDIG` (gépi Faber) | KI | a Kommandant saját FEJLESZT-kérésére is (a) kártya | „nincs második papír”: az ő kérése maga a jóváhagyás; beépítés előtt mindig kérdez |
| `HOPSZ_AUTO` / `HOPSZ_NAPI_MAX` | BE / a régi | minden gépi Faber-kérelem egy kapun (7 napos ismétlés-tiltás, napi plafon) | meglévő |
| `HASZNALAT_FABER` / `_MAX` (egyesítés) | **BE** / 3 | hétfőn 07:30 után a mérten lassú / drága / hibás tételekből legfeljebb 3 FEJLESZT-ötlet; `arnyek`: csak napló | a Faber első kapuja úgyis megkérdezi a Kommandantot; a plafon és a 7 napos tiltás a zaj ellen |

## Csatornák

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `CSATORNAK` | üres | az induló csatornák (signal, whatsapp, twilio, email, ntfy, …); üres = semmi nem indul | minden csatorna alapból KI |
| `CSATORNA_<NÉV>_ENGEDETT` / `_KULDES` / `_GAZDA` / `_ILLESZTO` / `_BOTOK` | — | engedélylista (a Kommandant címe), a küldés kapcsolója, a cél, Hermes vagy OpenJarvis illesztő, a bot-lista | a küldés csak élesített bizalmi kapuval (`BIZALOM_MOD=el`) ÉS a csatorna kapcsolójával |
| `ERTESITES_CSATORNA` | üres = Telegram | a közös értesítő (`csatorna_bekotes.ertesit`) elsődleges csatornája, pl. `ntfy`; ha az nem él vagy nem küldhet, Telegramra esik vissza | a kabin-jelzés kérdése a Kommandantnál — NINCS bekapcsolva |
| `CSATORNA_OSSZEVONAS` / `CSATORNA_BOTHUROK` (+ `_MAX_UZENET`, `_ABLAK_MP`, `_SZUNET_MP`, `_MAX_UGRAS`) | BE / BE (20, 300, 600, 4) | a foglalt beszélgetés üzenetei egy körben; két bot nem pingpongozhat | a Hermes értékei |
| `CSATORNA_GEPELES` / `CSATORNA_MEDIA_KONYVTAR` / `CSATORNA_MEDIA_MAX_BAJT` | BE / temp / — | gépelés-jelzés; a média-gyorsítótár helye és plafonja | — |
| `SZEMELYES_CSATORNAK` | `email` | ezeken minden üzenet személyes jelet kap (csak Claude) | a levél személyes |
| `NTFY_TOPIC` / `NTFY_TOKEN`, `SIGNAL_*`, `WHATSAPP_*`, `TWILIO_*`, `EMAIL_*` | — | a csatornák beállításai (csatornak.md 6. pont) | a Kommandant szerzi be őket |
| `KABIN_JELZES` / `KABIN_JELZES_MP` (12-02) | **KI** / 45 | `ntfy`: ha a kabinból indított kör véget ér, és ennyi mp után is olvasatlan, egy tartalom nélküli push megy a Kommandant ntfy-témájára (a gazda-jelzés kivételén, élesített bizalmi kapu NÉLKÜL is) | új csatorna a telefonon: cli-Claus kapcsolja be, amikor a Kommandant feliratkozott |

**A gazda-jelzés (12-02, `gazda_jelzes.py`, csatornak.md 7. pont):** a bizalmi kapu szűk kivétele. Kapu nélkül CSAK
akkor megy, ha (1) a csatorna az ntfy és `CSATORNA_NTFY_KULDES=1`, (2) a címzett a `NTFY_TOPIC`, (3) a szöveg gépi
sablonból jön. Az ntfy CSAK KIMENŐ: a témára írt üzenet nem jut a Bridge-hez. **Az ntfy-próba útja:** `CSATORNAK=ntfy`,
`NTFY_TOPIC=<python gazda_jelzes.py tema>`, `CSATORNA_NTFY_KULDES=1`, `KABIN_JELZES=ntfy`. Engedélylista nem kell.

**ntfy mint értesítő (`ERTESITES_CSATORNA=ntfy`) — az út, ha a Kommandant kéri:** `CSATORNAK=ntfy`, `NTFY_TOPIC` (+
ajánlott `NTFY_TOKEN`), `CSATORNA_NTFY_KULDES=1`, és **`BIZALOM_MOD=el`** (az értesítő TARTALMAT visz, ezért a küldés
csak élesített bizalmi kapuval megy; ma nem éles → minden értesítés a Telegramra esik vissza). Ekkor a közös értesítő
(`csatorna_bekotes.ertesit`, a cron-hibák, az automatizmus, a közlés-figyelő, az ügyvivő, a Kassza) ntfy-pushként megy
(próba: `test_ertesites_a_szerver_hurkarol_a_csatorna_szal_hurkan_megy_ki_ntfy_pushkent`). NEM megy rajta: a javaslat-
kártya (gombos Telegram-üzenet, `kezdemenyezes`) és a Faber kártyái — ezek Telegramon maradnak. **`aiohttp`**: a
WhatsApp Cloud és az SMS Hermes-illesztője kéri, a `requirements.txt`-ben NINCS (a Railway-buildet érinti, a Kommandant
dönt); nélküle a WhatsApp az OpenJarvis-illesztőn megy, az ntfy-hoz nem kell.

## OpenUI a kabinban (2. kör, `openui_bekotes.py`)

| Kapcsoló | Alap | Mit tesz | Miért ez az alap |
|---|---|---|---|
| `OPENUI_KABIN` | **BE** | táblázat, diagram, összevetés, idővonal, űrlap a kabinban (az OpenUI Lang útmutatója a rejtett `felulet` kategóriában, a `felulet_studio` eszköz); `ki`: nincs előtöltés és Studio-eszköz — a rajzolás, a Telegram/csatorna szöveges tartaléka és a gomb kapuja ettől függetlenül él | csak a kabinba menő, felületet kívánó körben tölt elő; Telegramra nyers Lang soha nem megy |

## A SIABOT-bekötés (egyesítés, `siabot_bekotes.py`)

| Kapcsoló | Alap | Mit tesz |
|---|---|---|
| (nincs saját) | — | a munkasor kész-kapuja a `MEGALLASI_KAPU`-t követi; a munkasor incidense az `INCIDENS`-t; a napi sor a `JAVASLAT_TELEGRAM`-ot; a Faber-kártya javaslata a `KEZDEMENYEZES`-t (a javaslat-tár) |
| `HASZNALAT_FABER`, `HASZNALAT_FABER_MAX`, `MUNKASOR_FABER` | lásd fent | |

## Tesztkapcsolók (élesben nincs szerepük)

`MEMORIA_TESZT_DSN`, `SKILL_TESZT_DSN`, `H2_KAPU_TESZT_DSN`, `MUNKASOR_TESZT_DSN`, `KEZDEMENYEZES_TESZT_DSN`,
`CSATORNA_TESZT_DSN`, `FOKONYV_TESZT_DSN`, `FABER_SOR_TESZT_DSN` — eldobható Postgres a PG-ágak próbájához.
