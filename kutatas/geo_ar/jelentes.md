# Geo-ár: függ-e a repülőjegy és a szállás ára a kérdező IP-országától? (mérés: 2026-12-10/11)

A kérdés (a Kommandant, 12-10): az Echolot IP-rotációjával és más kijáratokkal mérjük meg, hogy a repülőjegy és a szállás
ára függ-e attól, melyik ország IP-címéről kérdezünk. Háttér: egy ismerős Srí Lankára olcsóbb repjegyet foglalt, mint
amit az utazó ügynök talált.

## Röviden

- **Repülő (Google Flights): az IP-ország NEM mozdítja az árat.** Ugyanaz a járat ugyanannyiba kerül a HU, DE, TR, IN
  (proxy és Echolot Engine), PL, TH kijáratról (a Google a lapon vissza is írja, melyik országnak vett minket: „Location: India” stb.), és
  a `gl` piacparaméter 8 piacon sem mozdít. Az IP csak azt változtatja, MELYIK járatokat teszi a Google az első lapra
  (DE- és IN-kijáratról pl. Lufthansa+SriLankan is feljön, HU-ról nem).
  Egyetlen eltérés, nem igazolt: 12-10 22:55 és 22:59 UTC-kor az IN-kijáratról az „Austrian+Etihad, 7:50 → 8:10”
  járat 1179 EUR volt, a HU-ról ugyanekkor 2722 EUR. Az átszállóhelyet akkor még nem rögzítettük, így nem bizonyos,
  hogy ugyanaz a termék. 23:30-kor a HU-ról még 2717 EUR volt (Bécs + Abu-Dzabi, 19 ó 50 p), 23:40 után már egyik
  kijáratról sem jelent meg az első lapon; a 23:45-ös IN-mérés 9/9 járatban egyezett a HU-val. Ez jel, nem bizonyíték.
- **Szállás (Booking.com): a látogató országa számít, de nem egy irányba, és a HU-ár többnyire a legjobbak közt van.**
  Szobaszinten (a foglalható végösszeg): Párizs, OKKO — a reggelis árak US-piacon −23%, IN-piacon −18% (a szoba-csak
  árak azonosak); Athén, Connect Suites — a HU a legolcsóbb, US +7%, TR +17%; Mirissa, Mermaid Inn — a HU (EU) ár
  12%-kal olcsóbb, mint az LK; Mirissa többi szobaszinten mért szállása (Reef Serenity hu=lk, PearlDrop hu=in,
  Fin Mirissa us=hu) és Narbonne (Hotel de France, 5 piac) — azonos.
- **A Booking IP-útja és paramétere ugyanazt adja:** az NL-IP-ről (brave-mcp) megnyitott weboldal soronként egyezik a
  Booking MCP `user_country_code=nl` (és a hu/de) árával. A piaci ár tehát IP-váltás nélkül, a Booking saját
  paraméterével lekérdezhető.
- **Csapda: a Booking kereső-kártyájának ára piaconként más adótartalmú.** Fin Mirissa: a kártyán US-ra 452.67 EUR,
  a szobaszinten 534.15 EUR (= a HU ár; 534.15/1.18 = 452.67, a Srí Lanka-i 18% áfa). Összevetésre csak a szobaszintű
  végösszeg jó.
- **Kiwi, Skyscanner, Momondo/Kayak, Agoda, Hotels.com, Trip.com és a légitársaságok (Emirates, Qatar, flydubai,
  Turkish) oldala belépés és captcha-kerülés nélkül nem mérhető** (captcha/Akamai-fal, vagy az ár csak böngésző-JS-ből
  jön, a fej nélküli böngésző üres szobalistát kap). A Booking weboldala a HU-gépről fej nélküli böngészővel levágja a
  keresési paramétereket (dátum nélküli lapra irányít) — ott sem mentünk tovább.

## Melyik IP-forrás milyen országot adott ténylegesen

Ellenőrzés minden kijáraton ugyanazon az úton: Cloudflare `/cdn-cgi/trace` (`loc=`, `colo=`); a Google Flights-nál a lap
saját „Location” felirata is.

| Forrás | Ország (mérve) | Megjegyzés |
|---|---|---|
| A gép saját kijárata | **HU** (colo BUD) | alapvonal |
| Echolot Engine `proxy: basic` (http@direct) | **DE** (Hostman, colo FRA) | a GF-lap csak `html` formátumban jön át (a `rawHtml`-t 1 MB-nál vágja) |
| Echolot Engine `location.country` | **nem vált országot** (DE/US kérésre is DE) | a motorban nincs országcímkés fizetős proxy (`ENGINE_PROXY_URLS cc=`) |
| Echolot Engine `proxy: enhanced` | NL vagy DE, nem választható | az ingyenes készlet / a brave-végpont; országot nem lehet kérni |
| Echolot Engine `proxy: stealth` | nem működik | „ECHOLYT_STEALTH_STATE is disabled” (opt-in, ki van kapcsolva) |
| brave-mcp (Bravebrowser) | **NL** (Amszterdam, colo AMS) | fix; a Booking weboldalát ez betölti |
| Ingyenes országcímkés proxylisták (proxifly, iplocate) | mérésre ténylegesen: **DE, TR, IN, TH, PL** (a Google is ezt az országot írta vissza); **US: nem** (két futásban sem élte túl egy jelölt sem a második ellenőrzést); **AE, LK: nincs** élő kijárat | jelöltek: DE 435, US 2719, TR 89, IN 286, TH 186, AE 35, PL 79, LK 1; percek alatt kihalnak, ezért ellenőrzés után AZONNAL mérünk, utána újra-ellenőrzünk |
| Echolot ingyenes proxykészlet (`echolot_proxy.py`) | országot nem választ | az iplocate „all” listát mintázza |
| NordVPN | **nem használható** | a gépen van alkalmazás, de szolgáltatási (SOCKS/HTTPS) hitelesítő adat nincs; a gép hálózatát nem kapcsoltuk át |
| Bridge `utazas` (Railway) | nem mérhető | „az utazas csak a Kommandant saját példányainak érhető el” |
| Booking.com MCP `user_country_code` | bármely ország (paraméter) | nem IP, de a Booking ugyanazt a piaci árat adja vele (NL-ellenpróba) |

## Mért táblák

(Generálva: `python3 osszegzes.py`.)

### Booking.com — látogatói ország, SZOBASZINT (EUR, foglalható végösszeg, teljes tartózkodás, 2 fő)

| eset | szállás | tétel | lemondás | hu | de | nl | NL-IP | us | tr | in | lk | a HU-hoz képest |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Athen Connect Suites | Connect Suites | Family Suite [447176406_348472637_2] | ingyenes 04-25-ig | 416 |  |  |  | 445 | 488 |  |  | a HU a legolcsóbb (tr: +17.3%) |
| Athen Connect Suites | Connect Suites | Family Suite [447176406_415334993_2] | vissza nem teritheto | 367 |  |  |  | 392 | 430 |  |  | a HU a legolcsóbb (tr: +17.3%) |
| Athen Connect Suites | Connect Suites | One-Bedroom Suite [447176405_348472637_2] | ingyenes 04-25-ig | 331 |  |  |  | 354 | 388 |  |  | a HU a legolcsóbb (tr: +17.2%) |
| Athen Connect Suites | Connect Suites | One-Bedroom Suite [447176405_415334993_2] | vissza nem teritheto | 292 |  |  |  | 312 | 342 |  |  | a HU a legolcsóbb (tr: +17.2%) |
| Athen Connect Suites | Connect Suites | Suite with City View [447176407_348472637_2] | ingyenes 04-25-ig | 348 |  |  |  | 372 | 408 |  |  | a HU a legolcsóbb (tr: +17.2%) |
| Athen Connect Suites | Connect Suites | Suite with City View [447176407_415334993_2] | vissza nem teritheto | 307 |  |  |  | 328 | 360 |  |  | a HU a legolcsóbb (tr: +17.2%) |
| Mirissa | MIRISSA Reef Serenity | Deluxe Double Sea View reggelivel | ingyenes 02-04-ig | 595 |  |  |  |  |  |  | 595 | mind azonos |
| Mirissa | MIRISSA Reef Serenity | Luxury Double Sea View reggelivel | ingyenes 02-04-ig | 670 |  |  |  |  |  |  | 670 | mind azonos |
| Mirissa | MIRISSA Reef Serenity | Superior Double Room reggelivel | ingyenes 02-04-ig | 595 |  |  |  |  |  |  | 595 | mind azonos |
| Mirissa | Mermaid Inn | Deluxe Triple Room [127624905_338876197_0] | ingyenes 02-05-ig | 157 |  |  |  |  |  |  | 178 | a HU a legolcsóbb (lk: +13.6%) |
| Mirissa | Mermaid Inn | Standard Double Room with Fan [127624901_338876197_2] | ingyenes 02-05-ig | 87 |  |  |  |  |  |  | 99 | a HU a legolcsóbb (lk: +13.6%) |
| Mirissa | PearlDrop Waves Mirissa | Family Room with Balcony felpanzio [1083028402_394350834_1_17] | ingyenes 02-06-ig | 504 |  |  |  |  |  | 504 |  | mind azonos |
| Mirissa | PearlDrop Waves Mirissa | Family Room with Balcony reggelivel [1083028402_394350834_1_1] | ingyenes 02-06-ig | 340 |  |  |  |  |  | 340 |  | mind azonos |
| Mirissa | PearlDrop Waves Mirissa | Family Room with Balcony reggelivel [1083028402_394350834_2_1] | ingyenes 02-06-ig | 360 |  |  |  |  |  | 360 |  | mind azonos |
| Mirissa | PearlDrop Waves Mirissa | Family Room with Balcony reggelivel [1083028402_394350834_3_1] | ingyenes 02-06-ig | 400 |  |  |  |  |  | 400 |  | mind azonos |
| Mirissa | PearlDrop Waves Mirissa | Family Room with Balcony teljes panzio [1083028402_394350834_1_21] | ingyenes 02-06-ig | 630 |  |  |  |  |  | 630 |  | mind azonos |
| Narbonne | Hotel de France | Double Room | ingyenes 05-13-ig | 438 | 438 |  |  | 438 | 438 | 438 |  | mind azonos |
| Narbonne | Hotel de France | Large Double Room | ingyenes 05-13-ig | 510 | 510 |  |  | 510 | 510 | 510 |  | mind azonos |
| Narbonne | Hotel de France | Superior Double Room | ingyenes 05-13-ig | 438 | 438 |  |  | 438 | 438 | 438 |  | mind azonos |
| Narbonne | Hotel de France | Superior King Room | ingyenes 05-13-ig | 458 | 458 |  |  | 458 | 458 | 458 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Classic Room reggelivel [452357301_137263396_41] | vissza nem teritheto | 812 | 812 | 812 | 812 | 626 |  | 663 |  | us: -22.9% |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Classic Room reggelivel [452357301_383308057_41] | ingyenes 04-10-ig | 892 | 892 | 892 | 892 | 686 |  | 727 |  | us: -23.1% |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Classic Room szoba [452357301_137263396_42] | vissza nem teritheto | 652 | 652 | 652 | 652 | 652 |  | 652 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Classic Room szoba [452357301_383308057_42] | ingyenes 04-10-ig | 732 | 732 | 732 |  | 732 |  | 732 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Family Room szoba [452357305_137263396_0] | vissza nem teritheto | 972 | 972 |  |  | 972 |  | 972 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Premium Room reggelivel [452357303_137263396_41] | vissza nem teritheto | 966 | 966 | 966 |  | 741 |  | 786 |  | us: -23.2% |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Premium Room reggelivel [452357303_383308057_41] | ingyenes 04-10-ig | 1048 | 1048 | 1048 |  | 803 |  | 852 |  | us: -23.4% |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Premium Room szoba [452357303_137263396_42] | vissza nem teritheto | 806 | 806 |  |  | 806 |  | 806 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Premium Room szoba [452357303_383308057_42] | ingyenes 04-10-ig | 888 | 888 |  |  | 888 |  | 888 |  | mind azonos |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Twin Room reggelivel [452357304_137263396_41] | vissza nem teritheto | 812 | 812 |  |  | 626 |  | 663 |  | us: -22.9% |
| Paris OKKO | OKKO Hotels Paris Gare de l'Est | Twin Room reggelivel [452357304_383308057_41] | ingyenes 04-10-ig | 892 | 892 |  |  | 686 |  | 727 |  | us: -23.1% |

### Booking.com — kereső-kártya ára (csak tájékoztató: a kártya adótartalma piaconként eltér)

| eset | szállás | tétel | lemondás | hu | de | us | in | th | ae | lk | a HU-hoz képest |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Mirissa | Amanda Mirissa | legolcsobb (book) |  | 182 | 182 | 170 | 187 | 187 | 187 | 187 | us: -6.5% |
| Mirissa | Fin Mirissa by Morning star | legolcsobb (book) |  | 534 | 534 | 453 | 534 | 534 | 534 | 534 | us: -15.3% |
| Mirissa | IMAGINE Villa Hotel | legolcsobb (book) |  | 748 | 748 | 748 | 748 | 788 | 788 | 748 | a HU a legolcsóbb (ae: +5.3%) |
| Mirissa | Kalan Mirissa | legolcsobb (book) |  | 185 | 185 | 185 | 185 | 185 | 185 | 185 | mind azonos |
| Mirissa | MIRISSA Reef Serenity | legolcsobb (book) |  | 601 | 601 | 653 | 594 | 594 | 594 | 546 | lk: -9.1% |
| Mirissa | Mermaid Inn | legolcsobb (book) |  | 88 | 88 | 100 | 100 | 100 | 100 | 100 | a HU a legolcsóbb (lk: +13.6%) |
| Mirissa | PearlDrop Waves Mirissa | legolcsobb (book) |  | 360 | 360 | 324 | 324 | 324 | 324 | 361 | us: -9.9% |

### Google Flights — kijárat országa vs a legközelebbi HU-mérés (EUR, oda-vissza, 1 felnőtt)

| kijárat | mérés (UTC) | párosított ajánlat | azonos ár (±2 EUR) | eltérő ár | csak itt látszó járat |
|---|---|---|---|---|---|
| DE-IP (Echolot Engine) | 23:31 | 9 | 9 | – | – |
| DE-IP (proxy; Google: Germany) | 23:34, 23:35 | 9 | 9 | – | Emirates 3:10 PM, Lufthansa and SriLankan 10:00 AM, Lufthansa and SriLankan 1:30 PM |
| IN-IP (proxy; Google: India) | 22:55, 22:59, 23:45 | 29 | 27 | BUD-CMB Austrian and Etihad 7:50 AM→8:10 AM: 1179 vs HU 2722<br>BUD-CMB Austrian and Etihad 7:50 AM→8:10 AM: 1179 vs HU 2722 | Emirates 3:10 PM, Lufthansa and SriLankan 10:00 AM |
| PL-IP (proxy; Google: Poland) | 23:43 | 10 | 10 | – | – |
| TH-IP (proxy; Google: Thailand) | 23:39, 23:40 | 9 | 9 | – | SWISS and Etihad 6:15 AM |
| TR-IP (proxy; Google: Türkiye) | 23:38 | 9 | 9 | – | SWISS and Etihad 9:40 AM |
| HU-IP, gl=AE | 22:57 | 10 | 10 | – | – |
| HU-IP, gl=DE | 22:56 | 10 | 10 | – | – |
| HU-IP, gl=IN | 22:56 | 10 | 10 | – | – |
| HU-IP, gl=LK | 22:57 | 10 | 10 | – | – |
| HU-IP, gl=PL | 22:57 | 10 | 10 | – | – |
| HU-IP, gl=TH | 22:56 | 9 | 9 | – | – |
| HU-IP, gl=TR | 22:56 | 10 | 10 | – | – |
| HU-IP, gl=US | 22:56 | 10 | 10 | – | – |

## Módszer és korlátok

- **Szállás:** Booking.com MCP (`accommodations_room_search`, `user_country_code`, EUR, `en-gb`), ugyanaz a szálloda,
  dátum, 2 fő; a sorokat a Booking szoba-ajánlat azonosítója (`highlighted_blocks`) párosítja, így a szoba, az ellátás
  és a lemondási feltétel is azonos. Egy IP-alapú ellenpróba: a Booking weboldala a brave-mcp NL-kijáratáról (OKKO).
  Esetek: Narbonne, Hotel de France (2027-05-16–20); Mirissa, 7 jól értékelt szállás (2027-02-08–12); Athén, Connect
  Suites (2027-05-10–14); Párizs, OKKO Gare de l'Est (2027-04-12–16).
- **Repülő:** Google Flights, `curr=EUR`, `hl=en`, SOCS-süti (a 12-07-i Engine-út mintája), BUD–CMB 2027-02-03/17 és
  BUD–TLS 2027-05-16/20, oda-vissza, **1 felnőtt** (2 főre a GF a kétszeresét adja; az ország-összevetést ez nem érinti).
  Egy sor = egy járat (légitársaság + indulás + érkezés, a 12-11-i futásban időtartam + átszállóhely is). Az ár a GF
  „legolcsóbb foglalási lehetőség” ára; azt, hogy melyik eladótól jön, a lap első szintje nem mutatja.
- **Mérésszám:** szállás ~40 MCP-hívás, repülő ~40 GF-lap; belépés, captcha-megoldás és böngésző-álcázás nélkül.
- **Időbeli zaj:** a HU alapvonalat minden GF-futás elején és végén újramértük (964 → 963 EUR egy óra alatt: ez zaj,
  nem ország-hatás). A Booking kártya-áraiban két mérés között 1 órán belül is volt elmozdulás (Fin Mirissa HU
  529.36 → 534.15).
- **Nem mértük (nem ment tisztességes úton):** Kiwi (captcha), Skyscanner (708 bájtos tiltólap), Momondo/Kayak (az ár
  XHR-ből jön), Emirates/Qatar/Turkish (Akamai-fal), flydubai (captcha), Agoda/Hotels.com/Trip.com (a fej nélküli
  böngésző üres szobalistát kap). Az ingyenes proxyk közül AE és LK kijárat nem akadt (AE 35 jelöltből 0, LK 1-ből 0).

## Javaslat: beépítés az utazó ügynökbe

1. **Repülőnél NE építsünk IP-rotációt** a Google Flights-ra: 6 országból mérve azonos járat = azonos ár, a `gl` sem
   mozdít. Az ismerős olcsóbb jegyének valószínűbb okai: más dátum/repülőtér, vagy olyan eladó (online utazási iroda,
   „virtuális átszállásos” Kiwi-jegy), amelyet a GF első lapja nem mutat. Ehhez a **Kiwi.com-csatlakozó** a jó második
   forrás (a claude.ai-ban megvan, a Kommandant egyszeri hitelesítése kell: `Kiwi_com authenticate`), és a GF
   foglalási-lehetőség lapja (melyik eladó, mennyiért).
2. **Szállásnál a piaci ár a Booking saját paraméterével kérhető, proxy nélkül.** A `utazas.py` 12-10 óta a Trivago
   `country` paraméterével már 10 piacon keres (`arbitrazs_szallas`, `ALAP_SZALLAS_PIACOK`); ezt egészítené ki a
   Booking szobaszintű piac-ellenőrzés a VÉGSŐ jelöltekre (3–5 szállás):
   - piacok: **HU + US + IN + a cél ország** (a mért árosztályok: EU = hu/de/nl; US; „Ázsia–Öböl” = in/th/ae; a cél
     ország, pl. lk) — szállásonként 4 hívás;
   - összevetés a szoba-ajánlat azonosítójával (`highlighted_blocks` első két tagja + ellátás + lemondás), csak a
     szobaszintű `price_total`-lal, **soha a kereső-kártya árával**;
   - csak az ≥5%-os eltérést jelezzük, az ország nevével és a feltétellel: „ez az ár a(z) X piacon látszik; a szálloda
     kérheti a lakóhely igazolását — a foglalás előtt a feltételt el kell olvasni”;
   - útja: a Booking.com MCP csak claude.ai-csatlakozóként érhető el, a Bridge szerveroldalról nem hívja — ezért az
     utazó ügynök (Claude-oldal) végezze a jelentés véglegesítésekor, ha a csatlakozó él; a szerveroldali `utazas`
     a Trivago-piacokkal marad.
3. **Echolot Engine ország-kijárat csak fizetős, országcímkés proxyval** (`ENGINE_PROXY_URLS` `cc=XX|…` elemek) lenne;
   a mért eredmények alapján erre utazási célból nincs szükség, ezért nem javasoljuk a megvételét.

## Fájlok

- `kijarat.py` — országcímkés ingyenes proxyk ellenőrzése (Cloudflare-trace); a kimenet (proxycímek) nem kerül a repóba.
- `gf_meres.py`, `gf_elo.py` — Google Flights ország-kijáratonként (friss ellenőrzés → azonnali mérés → utó-ellenőrzés);
  `gf_engine.py` — ugyanez az Echolot Engine DE-kijáratán.
- `osszegzes.py` — a táblázatok a nyers CSV-kből (`python3 osszegzes.py`).
- `booking_mcp_nyers.csv`, `gf_nyers.csv` — minden mért sor, UTC-időbélyeggel.
