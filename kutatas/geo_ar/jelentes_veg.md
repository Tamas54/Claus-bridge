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
