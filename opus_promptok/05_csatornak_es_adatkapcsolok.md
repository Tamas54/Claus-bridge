# 05 — Csatornák és adatkapcsolók

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a `csatornak.py`, az `adattar.py` és az `atvett/__init__.py` fejléce.
Az átvett kód VÁLTOZATLAN marad az `atvett/openjarvis/` alatt: hibát ott ne javíts helyben. Ha egy illesztő hibás,
írj fölé vékony alosztályt a Bridge-ben, és jegyezd fel, mit kell majd visszaküldeni az upstreamnek.

## A. Csatornák

A Kommandant dönti el, melyik éljen először. Az alap sorrend, ha nem mond mást: **Signal → WhatsApp → Discord →
e-mail-csatorna**. A Telegram marad a meglévő úton (a Bridge az egyetlen Telegram-csatornagazda: `faber_relay.py`,
a 409-es ütközés tanulsága) — az átvett `telegram.py`-t NE indítsd el mellé.

1. **Indítás.** A szerver indulásakor `Kozpont(asszisztens=…)` és `indit(os.environ["CSATORNAK"].split(","))`. Az
   `asszisztens` a `server._asszisztens_kor` köré írt vékony függvény `(szoveg, beszelgetes, csatorna) → válasz`.
   A csatorna saját előzményt kap (`telegram_history` mintájára, a `beszelgetes` kulccsal) — döntsd el a
   Kommandanttal, hogy a Telegrammal KÖZÖS legyen-e az előzmény (a kabin ma közös vele).
2. **Bejövő utak.** A webhookos csatornákhoz (Signal a `signal-cli-rest-api`-n át, WhatsApp Cloud API, Twilio) új
   Starlette-utak: `/hook/<csatorna>`. Mindegyik ELŐBB hitelesít (WhatsApp: `X-Hub-Signature-256` az app-titokkal és
   a `hub.verify_token` kézfogás; Twilio: `X-Twilio-Signature`; Signal: titkos útszakasz + helyi hálózat), és csak
   utána hívja a `Kozpont.bejovo_webhook`-ot. Az `api_kapu.py` nyilvános listájára csak a `/hook/` kerüljön fel.
   A webhook azonnal 200-zal feleljen; a kör háttérfeladatként fusson.
3. **Engedélylista.** `CSATORNA_<NÉV>_ENGEDETT` nélkül a bejövő irány zárva van — ez így jó. A kabin „Csatornák”
   kártyája mutassa a `Kozpont.allapot()`-ot (él, kimaradt és miért, eldobott üzenetek száma).
4. **Kimenő.** A meglévő értesítők (NOTRUF, reggeli jelentés, Nachtschicht, közlés-figyelő) egy közös
   `ertesit(szoveg, surgos=…)` függvényen át menjenek, amely a Kommandant beállított elsődleges csatornájára küld, és
   Telegramra esik vissza. A válasz mindig ott megy, ahol a kérdés jött.
5. **Jóváhagyás csatornán.** Egyszavas igen/nem a legutóbbi javaslatra minden csatornán működjön (a
   `feldwebel/jovahagyas.py` logikája, csatornafüggetlenül). Belépés, fizetés és széf-művelet csak a kabinban.
6. **Hang.** Ha a csatorna hangüzenetet ad, a meglévő `hang.py` átírója kapja meg.
7. **WhatsApp:** a hivatalos Cloud API-t (`whatsapp.py`) kösd be. A `whatsapp_baileys` nem hivatalos kliens, és a
   Node-hídját nem vettük át: csak a Kommandant kifejezett kérésére.

## B. Adatkapcsolók

Az alap sorrend: **Obsidian/Markdown-mappa (a futáron át) → Google Drive → Notion → Outlook → RSS**. A Gmail és a
naptár már megvan a Bridge-ben: ezekhez az átvett kapcsolót NE kösd be párhuzamosan.

1. **Tokenek Postgresbe.** Az átvett `connectors/oauth.py` fájlba menti a tokeneket (`DEFAULT_CONFIG_DIR`), ami a
   Railway-n újraindításkor elvész. Írj `adat_belepes.py`-t: a kapcsoló tokenjei a `szef.lezar` / `kinyit`
   párossal titkosítva a `pgtar.kv`-ban; a kapcsoló példányosítása előtt a token ideiglenes fájlba kerül egy
   folyamat-privát mappában (0600), a szinkron után törlődik. A meglévő Google-belépést (`GOOGLE_REAUTH.md`,
   `reauth.py`) használd újra a Drive-hoz: a Kommandant ne lépjen be kétszer.
2. **OAuth a kabinból.** Az átvett kód helyi böngészőt nyitna (`open_browser` — a pótlás szándékosan hibát dob).
   Helyette: a kabin „Adatforrások” lapján „Csatlakoztatás” gomb → az engedélyező link a Kommandantnak → a
   visszahívás egy `/api/ui/adat/visszahivas` úton érkezik. A link soha ne kerüljön a modellhez vagy csatornára.
3. **Szinkron.** A `server._cron_loop`-ban kapcsolónként 30 percenként `adattar.szinkron(kapcsolo)`, egymás után
   (nem párhuzamosan), `flock`-kal védve. A 429-re és 5xx-re a kapcsoló hibát dob: a `szinkron` ilyenkor nem lépteti
   az időbélyeget — ez kész. Tegyél rá visszalépést: hiba után 1, 2, 4 … legfeljebb 30 percig ne próbálja.
4. **A helyi mappák** (Obsidian, `~/Downloads`): a Bridge a Railway-n fut, a fájlok a Kommandant gépén. A szinkron a
   futáron át menjen (`futar_kliens.py`, új fix művelet: `adat_szinkron`), a gépen futó oldal példányosítja a
   kapcsolót, és aláírt tételekben küldi a `Dok`-okat.
5. **`sajat_adat` eszköz** a Feldwebelnek: `keres(kerdes, forrasok?, tol?)` → `adattar.talalatok_szovege(...)`.
   CSAK Claude-modellű kör kapja meg, és a kör onnantól `vedett` (a `tudasbazis` mintája a `responder.py`-ban).
   Kínai modellű ügynök csak `csak_nyilvanos=True` találatot kaphat.
6. **A tudásbázis és az adattár viszonya.** A `~/memoria-rag` a Kommandant gépén él és a munkájáról szól; az adattár
   a Bridge Postgresében él és a külső szolgáltatásairól. Ne másold egyiket a másikba. A Feldwebel promptjában egy
   mondat mondja meg, melyik mire való.
7. **Törlés.** Kapcsoló leválasztásakor `torol_forras` és a token törlése. A kabinban forrásonként látszik a
   dokumentumszám (`darab()`) és az utolsó szinkron.

## Elfogadás

- Signal vagy WhatsApp: a Kommandant üzenete végigfut és ugyanott kap választ; idegen szám üzenete nem jut a modellhez
  (éles próba két telefonnal). Aláírás nélküli vagy hamis aláírású webhook 401-et kap (teszt).
- Ugyanaz a webhook kétszer → egy kör (teszt, a meglévőre építve).
- Egy kapcsoló végigszinkronizál élő Postgresbe; a keresés ékezet nélkül és ragozott alakra talál; a találat forrást,
  dátumot és linket visz.
- Kínai modellű kör a `sajat_adat` eszközt nem látja, és hívásra kimondott hibát kap (teszt).
- Token a `bridge_kv`-ban csak titkosítva van (teszt keres a nyers értékre).
- Railway-újraindítás után a kapcsoló belépés nélkül megy tovább (helyben: folyamat újraindítása üres `data/atvett/`-tel).

## Ne csináld

- Ne vedd át az OpenJarvis SQLite-tárolóit, beágyazás-tárát vagy ütemezőjét. A vektoros keresés külön döntés
  (a Kommandant a jogi tudásgráfnál már elvetette a vektorindexet): előbb mérd, hol kevés a szöveges kereső.
- Egészségadat (Oura, Strava, Apple Health) csak a Kommandant kifejezett kérésére.
