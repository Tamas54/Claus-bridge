# Geo-ár: függ-e a repülőjegy és a szállás ára a kérdező IP-országától? (mérés: 2026-12-10/11)

A kérdés (a Kommandant, 12-10): az Echolot IP-rotációjával és más kijáratokkal mérjük meg, hogy a repülőjegy és a szállás
ára függ-e attól, melyik ország IP-címéről kérdezünk. Háttér: egy ismerős Srí Lankára olcsóbb repjegyet foglalt, mint
amit az utazó ügynök talált.

## Röviden

- **Repülő (Google Flights): az IP-ország NEM mozdítja az árat.** Ugyanaz a járat ugyanannyiba kerül a HU, DE, TR, IN
  {{GF_TOVABBI}} kijáratról (a Google a lapon vissza is írja, melyik országnak vett minket: „Location: India” stb.), és
  a `gl` piacparaméter 8 piacon sem mozdít. Az IP csak azt változtatja, MELYIK járatokat teszi a Google az első lapra
  (DE- és IN-kijáratról pl. Lufthansa+SriLankan is feljön, HU-ról nem).
  {{GF_KIVETEL}}
- **Szállás (Booking.com): a látogató országa számít, de nem egy irányba, és a HU-ár többnyire a legjobbak közt van.**
  Szobaszinten (a foglalható végösszeg): Párizs, OKKO — a reggelis árak US-piacon −23%, IN-piacon −18% (a szoba-csak
  árak azonosak); Athén, Connect Suites — a HU a legolcsóbb, US +7%, TR +17%; Mirissa, Mermaid Inn — a HU (EU) ár
  12%-kal olcsóbb, mint az LK; Mirissa többi mért szállása és Narbonne (Hotel de France, 5 piac) — azonos.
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
| Ingyenes országcímkés proxylisták (proxifly, iplocate) | {{PROXY_ORSZAGOK}} | jelöltek: DE 435, US 2719, TR 89, IN 286, TH 186, AE 35, PL 79, LK 1; percek alatt kihalnak, ezért ellenőrzés után AZONNAL mérünk, utána újra-ellenőrzünk |
| Echolot ingyenes proxykészlet (`echolot_proxy.py`) | országot nem választ | az iplocate „all” listát mintázza |
| NordVPN | **nem használható** | a gépen van alkalmazás, de szolgáltatási (SOCKS/HTTPS) hitelesítő adat nincs; a gép hálózatát nem kapcsoltuk át |
| Bridge `utazas` (Railway) | nem mérhető | „az utazas csak a Kommandant saját példányainak érhető el” |
| Booking.com MCP `user_country_code` | bármely ország (paraméter) | nem IP, de a Booking ugyanazt a piaci árat adja vele (NL-ellenpróba) |

