# 08 — Eseményvezérelt előkészítés és feladat-főkönyv

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `01`, `02`, `05`. Forrás: Nod `docs/how-it-works/proactivity.md`,
`docs/use/nudges.md`, `docs/how-it-works/task-sessions.md`, `docs/use/spending.md`, `src/ports/proactivity.ts`.

## A. Előkészítés napközben (a Nachtschicht nappali párja)

A Nachtschicht éjjel egyszer néz körül. Ez a rész napközben, változásra indul: új levél, naptárváltozás, adatforrás-
változás, lezárult feladat. A cél ugyanaz: kész munka várja a Kommandantot, és csak akkor szól, ha megéri.

1. **Változásjelző kódból.** Forrásonként olcsó jel (Gmail history-azonosító, naptár sync-token, az adattár új
   dokumentumai, feladat-állapot). Változatlan forrásnál NINCS modellhívás. A Nachtschicht `jelek` listájának
   logikáját (erős jel / nincs jel) emeld közös függvénybe, ne írd meg másodszor.
2. **Kétlépcsős modell.** Egy olcsó lépés a változott tételek kötegére: „van itt nyitott teendő?” — csak igen/nem.
   Igen vagy bizonytalan → a megfigyelő (Sonnet) elolvassa és előkészít. A megfigyelőnek NINCS író, küldő, böngésző-
   és parancseszköze: olvas és tervezetet ment. Ami cselekvést kíván, abból külön feladat lesz a bizalmi kapun át,
   az állandó utasítások (`02`) szerint.
3. **Ügyenként egy rekord** (Postgres): stabil kulcs a forrásrekordból, a kész tervezet, a bizonyíték hivatkozásai,
   határidő, állapot (nyitott / halasztva / lezárva / elvetve). Ugyanaz a jel nem nyit második ügyet.
4. **Mikor szól.** Ügyenként egyszer; újra csak akkor, ha a bizonyíték érdemben változott. Csendes órák (a Kommandant
   éjszakai bagoly: a határokat tőle kérdezd meg, ne találd ki). „Halaszd holnapig”, „ez nem kell”, „kevesebb ilyet”
   szóban működik, és a megfigyelő tanul belőle. Az értesítés a megállapítást mondja, és linket ad a kész munkára a
   kabinban. Nem ismétel azért, mert nem jött válasz.
5. **Keret.** Külön havi keret az előkészítésre (alap: 5 USD), a `nachtschicht.Szamla` mintájára, ELŐRE lefoglalt
   becsült költséggel: párhuzamos kérés nem költi el kétszer ugyanazt. Ár nélküli modellre nem indul.
6. **Mérés.** A nyomból: hány előkészítés készült, hányat nyitott meg a Kommandant, hányat vetett el. Ha az elvetés
   aránya két hét után 50% fölött van, a megfigyelő promptja és a szűrő javítandó — a `tanulo.kapu_ok` ítéletével.

## B. Feladat-főkönyv

A feladat-ügynök ma egy recept a `pyramid_recipes` táblában, a futásai a `messages` táblában. Ez ütemezett munkára jó;
az egyszeri, több körös, a Kommandantra váró feladatra nem.

1. **`feladat` tábla Postgresben:** cél, TELJESÜLÉSI FELTÉTEL (mikor kész), lépések, állapot (dolgozik / rád vár /
   kész / leállítva), eredmény, a forrásüzenet, a saját előzménye. A meglévő feladat-ügynök ütemezése marad, ahol van;
   a főkönyv mellé kerül, és a feladat-ügynök futása is ide ír egy sort.
2. **A fő beszélgetés koordinál.** Rövid kérés a beszélgetésben marad; önálló, több lépéses munka feladat lesz, és a
   Bridge ezt maga dönti el. A feladat kérdése és eredménye ugyanabba a beszélgetésbe jön. Ha a Kommandant egy feladat
   üzenetére VÁLASZOL (Telegram-válasz, kabin-idézet), az a feladathoz megy, nem a fő körhöz. Több feladat párhuzamosan
   fut — de a gépet kímélve: a Bridge a Railway-n fut, a korlát a modellköltség, nem a vas.
3. **Bejelentkezés költésnél.** Ha egy feladat a Kommandant utolsó üzenete óta 5 USD-t költött (állítható, szóban is),
   megáll, megmutatja, amit addig talált, megmondja, mennyibe került és mennyi lenne még, és megkérdezi. Igen →
   megy tovább a következő 5 USD-ig.
4. **Várakozás modell nélkül.** `varj(url_valtozas | fajl_megjelenik | idopont)`: a szerver kódból ellenőriz, és a
   modellt csak akkor ébreszti, ha történt valami. (Oldalfigyelés már van az Engine-ben: azt hívd.)
5. **Leállítás és újraindulás.** „Állítsd le” egy feladatot vagy mindet; a már elindult kifelé ható művelet
   befejeződhet, új nem indul. Újraindulás után a feladat állapota megmarad; ami kifelé ható lépés közben szakadt
   meg, az `bizonytalan`, és nem ismétlődik.
6. **Kabin.** A meglévő munkapad feladatlistája ebből a táblából olvasson: állapot, lépések, teljesülési feltétel,
   „Válasz” és „Leállít”.

## Elfogadás

- A: változatlan források mellett egy óra alatt nulla modellhívás (nyomból mérve). Ugyanaz a levél kétszer → egy ügy,
  egy értesítés (teszt). A megfigyelő eszközkészletében nincs író eszköz (teszt).
- A: egy hét árnyékfutás (értesítés nélkül, csak a kabinban gyűlnek az ügyek), utána a Kommandant dönt az élesítésről.
- B: egy feladat kérdez, a Kommandant a feladat üzenetére válaszol, a feladat folytatódik, közben egy másik kérés a fő
  beszélgetésben lefut (teszt). 5 USD-nél megáll és kérdez (teszt hamis számlával).
- B: folyamat-újraindítás egy várakozó feladat közben: a kérdés megmarad, a válasz után folytatódik.
