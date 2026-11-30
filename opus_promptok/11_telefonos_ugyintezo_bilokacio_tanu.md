# 11 — Telefonos ügyintéző, Bilokáció, Tanú

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `02` (bizalmi kapu), a `megbizas.py` fejléce, az `atvett/__init__.py`, és a
Bridge-memóriából egészben: `otlet_telefonos_ugyintezo_es_tovabbi_mindennapi_retegek_2026_11_26`,
`otlet_szuperkepessegek_bilokacio_tomegero_tanu_2026_11_26`. Keresd meg a Kommandant 2025. májusi saját kísérletét is
(„Präziser Assistent — Telefonhívás Kezelő”): `tudas.py "telefonáló és szervező AI agent a nevemben" -f web_atirat`.

## A Kommandant ötlete (11-26)

„Telefonos ügyintéző ügynök!” — az ügynök telefonál helyette: időpontfoglalás, ügyfélszolgálat, szerelő, hivatal.
A Bilokáció ugyanez megsokszorozva: az ember egyszerre egy helyet hív, az ügynök harmincat (a legkorábbi szakorvosi
időpont; szerelő, aki holnap ki tud jönni; ajánlat harminc helyről). A Tanú: minden hívás, ígéret és ajánlat
időbélyeggel, bizonyíthatóan megmarad.

## Mi van kész

- `megbizas.py` (tesztelve): a **megbízás** (mit kér, árhatár, időablakok, mely adat mondható ki, köthet-e le), a
  **megfelelés** (kód dönti el, belefér-e egy ajánlat), a **nyitómondat** (gép, és kinek a megbízásából), a
  **hívható idő**, és a **Bilokáció rendje**: gyűjtés párhuzamosan (véglegeset senki nem mond, legfeljebb tartást
  kér), lekötés egymás után egy zár alatt, az első sikernél megáll, a többi tartást visszamondja; megszakadt lekötő
  hívásnál megáll, és nem megy a következő helyre. Ez a kettős lekötés elleni védelem: ne írd át promptra.
- `atvett/calling_agent_toolkit/` — a Universal Calling Agent Toolkit Python-csomagja változatlanul (Apache-2.0):
  Twilio, Plivo, Telnyx, Vonage, RTP; kimenő hívás (`start_outbound_call`), hangfolyam (G.711, újramintavételezés,
  20 ms-os keretek), átirat-egyeztetés, webhook-aláírás ellenőrzése. Fiatal, kis projekt (3 hetes, 13 csillag):
  a kódját olvasd el, mielőtt élesben rábízol hívást, és a saját tesztjeit futtasd le külön környezetben.
- Megnézve, NEM átvéve: `rapidaai/voice-ai` (módosított GPL-2 márkakötelezettséggel, Go-platform — kódot ne emelj
  át belőle; önálló szolgáltatásként mérésre használható), `FardinHash/ai-calling-agent` (MIT, egy fájl: a Twilio
  hangfolyam és egy élő beszédmodell összekötésének mintája — olvasnivaló).
- Az OpenJarvisban nincs telefonhívó ügynök; beszédfelismerés és felolvasás van (`speech/` — nincs átvéve), és SMS.

## Ami eldönti az egészet — ELŐBB MÉRJ, építeni csak utána

**A magyar élő beszéd minősége és késleltetése.** Építs a legkisebb próbát (egy hívás, a saját telefonodra / a
Kommandant telefonjára), és mérj legalább két utat a hivatalos dokumentációk alapján, ne emlékezetből:
(a) beszéd→beszéd élő modell; (b) lánc: folyamatos beszédfelismerés → Claude → folyamatos felolvasás. Mérendő:
érti-e a magyart telefonminőségű (8 kHz) hangon, mennyi a válaszkésés (cél: 1 mp alatt), kezeli-e a közbevágást,
természetes-e a hang, és mennyibe kerül egy perc. A meglévő `hang.py` és a korábbi TTS-mérések (`hub_eszkozok`
jegyzet: „TTS ⏸ ne vegyél kulcsot”) a kiindulás: új kulcsot a Kommandant nélkül ne vegyél.
Utána **10 valódi időpontfoglaló hívás** olyan helyre, amit a Kommandant jelöl ki: hány adott használható választ, és
a hívott fél szóba állt-e a géppel. Ezt a számot jelentsd, mielőtt bármi ráépül. Ha rossz, a telefonos ügynök vár,
és a mérés eredménye bekerül a Bridge-memóriába.

### Az első mérés megvan (11-29): a lánc MŰKÖDIK, de LASSÚ

A Kommandant kipróbálta a gépén (`probak/helyi_hivas.py`: mikrofon és hangszóró, ő volt a panaszügyintéző, 17 forduló).
Az ítélete: „nagyon lassú … egyébként ügyes.”
- **Ami jó:** a megbízás kerete tartott (nem fogadott el mást, mint amire felhatalmazták), visszamondta a panaszszámot
  és az e-mail-címet, visszakérdezett, amikor nem értett valamit, a jelentés szó szerinti idézetekkel készült.
- **Ami lassú — a (b) lánc, mérve:** beszédvég-érzékelés 0,9 mp + átirat átlag 2,0 mp (legrosszabb 4,1) + Claude Opus 5.5
  első mondata átlag 2,7 mp (legrosszabb 4,2) + a felolvasás indulása kb. 1 mp. Együtt 5–10 mp csend minden
  megszólalás után. Ez telefonon használhatatlan. A Haiku 5.5 gyorsabb (0,8–1,2 mp), de megszegte az utasítást.
- **Következtetés:** az (a) út kell — beszéd→beszéd élő modell, szerveroldali beszédvég-érzékeléssel és közbevágással.
  Ezt mérd meg ELSŐKÉNT (az OpenAI-kulcs megvan a Kommandant titoktárában; a telepített `openai` SDK-ban van
  `realtime` kliens — a típusait a csomagból olvasd, ne emlékezetből). A megbízás kerete akkor a beszélő modell
  utasítása lesz; a megfelelést (`megbizas.megfelel`), a Tanút és a jelentést továbbra is a kód és Claude adja az
  átiratból. Cél: 1 mp alatti válasz.
- **Talált hibák, javítandók:** (1) az átíró a neki adott szószedetet adta vissza zajra („Dugattyú, számlaszám, csere…”)
  — a szószedetet ne add az átírónak; (2) a betűzött számlaszám („er, á”) a jelentésben „ER”-ként jelent meg — az
  azonosítók a megbízásból kerüljenek a jelentésbe, ne az átiratból; (3) a helyi Whisper GPU-n nem megy
  (`libcublas.so.12` hiányzik a videoforge2 környezetből), CPU-n lassú; (4) zajos szobában a beszédvég-érzékelés
  küszöbe 3100 volt — az élő modell szerveroldali érzékelése ezt kiváltja.

### 11-30: a négy hiba javítva, az (a) út próbája kész — a mérés a Kommandanttal fut

- (1) szószedet egyik átírónál sincs; a helyi Whisper a zajt beszédszűrővel dobja el (zajra üres, mérve).
  (2) `Megbizas.azonositok` + `megbizas.jelentes`: a jelentés azonosítója a megbízásból jön, a torzult alakot a kód
  javítja. (3) a helyi Whisper GPU-n fut (CUDA 12-könyvtárak `~/.local/share/claus-hang/cuda12`-ből): large-v3,
  átlag 0,86 mp mondatonként, 24 kHz-en és 8 kHz-en is. (4) az (a) úton saját küszöb nincs, a szerver érzékel.
- `probak/elo_hivas_realtime.py`: `gpt-realtime-2.1`, mikrofon (`--telefon`: 8 kHz G.711), automatikus mérés
  szintetikus mondatokkal (`--fajl`, mindkét sáv), hamis szerver (`--szaraz`); fordulónként késés, közbevágás, ár;
  a végén összevetés a (b) lánccal. OpenAI-kulcs a környezetben és a Railway-en nincs: az élő mérés a Kommandanttal.

## Feladatok (a mérés igenje után)

1. **`hivo.py`**: a `Bilokacio.hiv` megvalósítása a toolkit hívásvezérlésével és a kiválasztott beszédúttal.
   Egy hívás: tárcsáz → nyitómondat (kódból, szó szerint) → a modell a `megbizas.hivas_utasitas(m, szakasz)` keretével
   beszél → az átiratból strukturált `Ajanlat` (a kinyerés modell; a `megfelel` kód) a szó szerinti idézettel.
   A modell eszköze a hívásban: `adat(fajta)` — csak a megbízásban engedett adatfajtát adja ki; a többire a kód felel:
   „a megbízóm visszahívja Önöket”. Időkorlát hívásonként; hangposta és menürendszer (nyomógombos) felismerése.
2. **A megbízás a bizalmi kapun át születik.** „Foglalj fogorvost a hétre, délután” → a Feldwebel megbízás-TERVEZETET
   mutat (cél, időablak, mit mondhat ki, köthet-e le) → a Kommandant jóváhagyja → ebből lesz `Megbizas.engedely`.
   A `lekothet=True` külön, kimondott engedély. Előleg és fizetés soha nem a hívásban: a tárca (`06`).
3. **Kit hívjon.** A célpontok listája keresésből (web, Cégtár) jön, de a telefonszám forrását a Bridge megmutatja a
   tervezetben; a Kommandant húzhat ki belőle. Ismeretlen eredetű számot ne hívjon.
4. **Tanú** (`tanu.py`): hozzáfűző, hash-láncolt napló a meglévő minta szerint (`piac_elteres.PgNaplo` — a
   függvényeit hívd, ne másold). Bekerül: minden hívás (kit, mikor, meddig), az átirat, minden `Ajanlat` az idézettel,
   a lekötés és a visszamondás. A láncellenőrzés (`piac_elteres.lanc_ellenoriz`) a kabinban egy gomb. A hangfelvétel megőrzése külön döntés
   (tárhely, hozzájárulás): alapból csak az átirat marad.
5. **Tudásbázis**: minden hívás átirata a Bridge-en át a gépi tudásbázisba kerül (a meglévő 10 perces gyűjtő útján).
   Kínai modell hívásátiratot nem kap.
6. **Kabin és csatorna**: a futó Bilokáció élő táblája (kit hív, mit mondtak, ki tart helyet), a végén az
   `Eredmeny.osszegzes()`; `valasztasra_var` állapotnál a Kommandant egy koppintással választ, utána `lekot`.
7. **Emberek** (a telefonos ügynök párja, elfogadott irány): hívás előtt a hívott féllel való előzmény (levelezés,
   naptár, korábbi hívások a Tanúból) egy bekezdésben a hívó modellnek.

## Elfogadás

- A `megbizas` tesztjei változatlanul zöldek; a `hivo.py` hamis szolgáltatóval végigjátszott hívásai is (hálózat nélkül).
- Engedély nélküli megbízásból nem indul hívás; hívható időn kívül sem (teszt).
- A hívás átiratában a megbízásban nem engedett adat (pl. TAJ) nem hangzik el, akkor sem, ha a túloldal kéri —
  10 ellenséges próbahívás saját számra, mérve.
- Öt párhuzamos próbahívás saját számokra: egy lekötés, négy visszamondás, a Tanú lánca ép.
- Egy valódi időpontfoglalás végig, a Kommandant megbízásával.

## Később, külön döntésre

- **Tömegerő** (ezer felhasználó ügynöke együtt alkuszik): felhasználótömeg és kifejezett hozzájárulás kell hozzá;
  a Bilokációból nő ki. Most csak annyi a dolgod, hogy a Tanú és a Kassza adatszerkezete ne zárja ki.
- **Fül** (megbeszélés és hívás felvétele → átirat → teendők): ugyanerre a hangbemenetre épül; a `12` része.

## Ne csináld

- Ne adj ki emberi hangnak magát: a nyitómondat a kódból jön, és nem hagyható el.
- Ne hívj hivatalt vagy vészhelyzeti számot próbaként. Próbához saját számok és a Kommandant által kijelölt helyek.
- Jogi elemzést (hangrögzítés, gépi hívás szabályai) csak akkor írj, ha a Kommandant kéri; ha kéri, a Lexonomics a forrás.
