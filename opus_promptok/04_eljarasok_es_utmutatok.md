# 04 — Megtanult eljárások és útmutatók

Előbb: `00_OLVASD_EL_ELOSZOR.md`, az `eljaras.py` fejléce, és a kész `01` (nyom). Forrás: Nod
`docs/how-it-works/skills.md`, `docs/how-it-works/memory.md` („Learned skills”), `src/server/learned-skills.ts`.

## Cél

A Bridge két helyről kap „hogyan kell” tudást, mindkettőt csak akkor olvassa be, amikor kell:
kézzel írt útmutatókból (`utmutatok/`), és a saját feljegyzéseiből (megtanult eljárás), amelyeket feladat után ír,
és javít, ha egy oldal megváltozott.

## Feladatok

1. **`eljaras` eszköz a Feldwebelnek és a Claude-modellű feladat-ügynöknek** (mag-készlet, mert olcsó):
   `lista` | `olvas(nev, fajl?)` | `ment(nev, leiras, torzs)` | `javit(nev, regi, uj)`. Mögötte az `Eljarastar`.
   - `irhat` = a kört a Kommandant indította (üzenet, általa indított feladat-ügynök, általa létrehozott ütemezés).
     Eseményre vagy a Nachtschichtből induló kör csak olvas.
   - `titkok` = a körben használt széf-kitöltések titkai és a Bridge ismert kulcsai (a maszkoláshoz).
   - `atiro`: Sonnet-hívás, amely a nyers lépéssort újrahasználható eljárássá írja (nevek, összegek, azonosítók
     helyett helyőrző; a kifelé küldő lépés kimarad, hacsak nem az a folyamat célja). A gépi `tisztit` utána is fut —
     ez már a kódban van, ne kerüld meg.
2. **A katalógus a promptban.** A Feldwebel rendszerszövegébe az `Eljarastar.katalogus()` kerül (nevek és egysoros
   leírások, most ~5 400 karakter). Mérd meg a tokenköltségét (`count_tokens`), és tartsd a `test_karcsu` plafonja
   alatt: ha nem fér, a katalógus is halasztva töltődjön (az `eszkoztar` mintájára), és csak a megtanult eljárások
   nevei maradjanak a promptban.
3. **Az útmutatók hozzáigazítása.** A 25 átvett útmutató angol, és a Nod eszközneveit használja (`apps`, `browser`,
   `sign_in`, `pay`, `task`, `ask_user`, `share_file`, `flights`). Készíts megfeleltetési táblát a Bridge eszközeire,
   és írd át a hivatkozásokat. Amihez nincs Bridge-eszköz, azt a mondatot hagyd ki, ne találj ki eszközt. A nyelv
   maradhat angol (a modell olvassa). Tegyél mellé 5 sajátot a Kommandant tényleges munkájából (a `tudas.py`-ból és a
   nyomokból derítsd ki, mi ismétlődik): jogi beadvány-vázlat, makró-brief, sajtószemle, diasor a főnöknek
   (`keynote_safe`!), Echolot-szerkesztés. Ezeket magyarul, a `feedback_*` jegyzetek szabályaival.
4. **Írás feladat után.** A Feldwebel promptjába egy rövid szabály: ha a kör több lépést, kerülőutat vagy a
   Kommandant javítását igényelte, és nincs rá eljárás, mentsen egyet; ha egy követett eljárás rossz volt, javítsa.
   Csendben ment, nem jelenti be.
5. **Visszamérés.** Ha egy körben `eljaras.olvas(nev)` történt, a kör végén `Eljarastar.eredmeny(nev, siker)` a nyom
   `siker()` értékéből (≥ 0,7 = siker). Ha ettől elavult lett, a heti jelentés megnevezi.
6. **Felfedezett jelöltek.** Hetente a `tanulo.eljaras_jeloltek` → `eljaras.vazlat_jeloltbol` → egy Sonnet-lépés
   kitölti a példákból → a kabinban jóváhagyásra váró kártya lesz. Csak a Kommandant igenjére mentődik.
7. **Kabin: „Eljárások” lap.** Lista, törzs megtekintése és szerkesztése (a mentés `kommandant=True` — ez zárolja az
   ügynök elől), előző verzió visszaállítása, törlés, „elavult” jelzés.
8. **Kapcsolat a Faberrel.** Ha a HOPSZ képesség-hiányt lát, és van olyan megtanult eljárás, amely a kérdésre illik,
   előbb azt ajánlja; kód csak akkor készül, ha eljárás nem elég.

## Elfogadás

- Megtanult eljárás törzse mindig adatblokkban jut a modellhez (teszt a promptépítőn).
- Háttérkör mentési kísérlete elutasítva (teszt). A Kommandant szerkesztette eljárást az ügynök nem írja felül (teszt).
- Egy valódi többlépéses feladat után a Bridge eljárást ment; ugyanarra a feladatra másodszor beolvassa, és a kör
  mérhetően rövidebb (kevesebb eszközhívás a nyomban). Jelentsd a két nyom számait.
- Mérd az útmutatók hatását: 30 feladat útmutatóval és nélkül, a `tanulo.klaszter_pontok` + `tanulo.kapu_ok`
  ítéletével. A Nod saját mérése kicsi és bizonytalan nyereséget mutatott (71% → 76,7%, független bíró szerint
  semmi), ezért itt a mérés dönt: amelyik útmutató nem javít, az kimarad.

## Ne csináld

- Az eljárás soha nem engedély: a bizalmi kapu nem látja, és nem is láthatja.
- Ne ments eljárást olyan körből, amelynek a nyoma rossz (`siker() < 0,7`).
