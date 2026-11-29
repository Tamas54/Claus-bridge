# 15 — Érintettség: a világ rád vonatkozó része

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `01` (nyom), `08` (előkészítés), `12` (mindennapi rétegek — legalább az
Irattár), és ha megvan, a `14` (Ügyvivő). A Kommandant ítélete (11-29): „mind jó” — az Ügyvivő az első, ez a második.

## Az ötlet

Minden asszisztens a gazdája postaládáját olvassa. A Bridge-nek két oldala van, és ma semmi nem köti össze őket:

- **A világ:** Echolot (12 nyelv sajtója, entitások), Lexonomics (jogszabályváltozások, `law_events`), StatData és
  Makronóm (közlések), Cégtár, Földgömb (hajó, repülő, katasztrófa), a közlés-figyelő.
- **A megbízó:** szerződései, előfizetései, pozíciói, emberei, ügyei, projektjei, útjai.

Az Érintettség a kettőt illeszti: nem azt mondja meg, mi történt, hanem azt, hogy **ami történt, a megbízót hol éri**,
és mellé teszi az előkészített lépést. Minden új réteg bármelyik oldalon az összes másikkal párosul.

## A szerkezet — az illesztés KÓD, a megítélés modell

1. **Horgok a személyes oldalról** (`horog` tábla, `pgtar`): amit a megbízó világából gépileg azonosítani lehet.
   Fajták: cég (cégjegyzékszám, adószám), jogszabályhely (jogszabály + §), entitás (az Echolot QID-je: személy,
   szervezet, hely), hely (város, repülőtér), ticker/eszköz, dátumos esemény (út, határidő), tárgy (gyűjtési terület,
   termék). Minden horog viszi, MIBŐL jött (melyik szerződés, levél, pozíció, jegyzet) és meddig él.
   A horgok forrása: az Irattár kinyert mezői, a naptár, a Kassza ismétlődő partnerei, az Ügyvivő nyitott ügyei, és
   amit a megbízó kimond („figyeld a bizánci solidusok aukcióit”). Modell csak a kinyeréshez kell; a horog maga adat.
2. **Figyelők a világ-oldalon**, rétegenként egy kis illesztő, amely a horgok kulcsaira kérdez: a Lexonomics
   `law_events` a jogszabályhelyekre; a Cégtár a cégekre (felszámolás, végrehajtás, vezetőváltás); az Echolot az
   entitásokra (`entity_trend`, `entity_new_edges`, új cikk); a Földgömb a helyekre és dátumokra; a közlés-figyelő a
   tickerekre. Változásjelzővel: ami nem változott, ahhoz nem nyúlunk. Találat = (horog, esemény, forrás, időpont).
3. **Megítélés** — csak találatra fut modell (Claude; a horog személyes adat): tényleg érinti-e, hogyan, mennyire
   sürgős, és mi az ELSŐ lépés. Kimenet: érint / nem érint / bizonytalan, egy mondat indokkal, és a forrásból szó
   szerinti idézet. „Nem érint” → csend, de a találat megmarad (a tanulónak).
4. **Előkészítés és jelzés** — a `08` gépezetén: ügyenként egy rekord, egyszer szól, csendes órák, keret. A jelzés
   alakja mindig: *mi történt (forrás, dátum) → mit érint nálad (melyik irat, pozíció, út) → mit készítettem elő.*
   Ami cselekvést kíván, az javaslat (`action_drafts`) vagy ügy-javaslat (`14`); magától semmi nem megy ki.
5. **Visszamérés** (`01`): minden jelzésre — megnyitotta-e, lépett-e, elvetette-e. A horogfajta × világréteg párok
   találati és hasznossági aránya a heti jelentésben; ami tartósan zaj, annak a küszöbét emeld, ne a modellt cseréld.

## Sorrend — egy pár egyszerre, mindegyik után mérés

1. **Jogszabályváltozás × iratok.** A megbízó szerződéseiben és ügyeiben hivatkozott vagy rájuk irányadó
   jogszabályhelyek → `law_events`. Ez a legtisztább kulcs (jogszabály + §), és a megbízó jogász: azonnal látja, jó-e.
2. **Cégtár × partnerek.** Akivel szerződése, számlája, ügye van: felszámolás, végrehajtás, székhelyváltás.
3. **Sajtó × a megbízó és projektjei.** Róla, a termékeiről, a szűk témáiról bármely nyelven: ki írta, hogyan keretezi.
4. **Földgömb × utak és helyek.** Sztrájk, lezárás, vihar az útja idején és helyén. A lakóhely kerületi szintnél
   pontosabban nem horog, és külső szolgáltatásnak nem megy ki.
5. **Piac és közlések × pozíciók** — csak a Kommandant külön kérésére (a trading saját szabályok alatt fut).
6. **Tárgy × kínálat** (gyűjtés: aukciók, hirdetések) — forrásfelmérés után.

## Elfogadás

- Az 1. párra: 20 valódi múltbeli jogszabályváltozást visszajátszva a megbízó irataira, a megbízó maga minősíti, melyik
  érintette. Jelentsd: hányat talált meg, hány volt téves riasztás. Ez a regressziós készlet marad.
- Találat nélkül nulla modellhívás (nyomból mérve). Ugyanarra az eseményre ugyanaz a horog egyszer jelez.
- Minden jelzésben ott a világ-oldali forrás pontos azonosítóval ÉS a személyes oldali irat, amiből a horog jött.
- Horog kínai modell kontextusába nem kerül (teszt, a `futar_kliens.SF_KIZARAS_SQL` mintájára).
- Lejárt horog (lezárt szerződés, elmúlt út) nem jelez.

## Ne csináld

- Ne futtass modellt a világ teljes hírfolyamán „hátha érinti”: az illesztés kulcsokon megy, kódban.
- Ne jelezz bizonytalan érintettséget sürgősként; a bizonytalan a kabinban gyűlik, nem csörög.
- Jogi értelmezést a megbízónak ne adj: a jelzés azt mondja, MI változott és MELYIK iratát érinti, a forrással.
