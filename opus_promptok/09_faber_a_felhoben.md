# 09 — Faber a felhőben: a Bridge-infrastruktúra belső ügynöke

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `01` (nyom + tanuló) és `02` (bizalmi kapu). Olvasd el egészben:
`~/faber/alkotmany.md`, `~/faber/faber.py`, `~/faber/repok.json`, a Bridge-ben `faber_relay.py`, `hopsz.py`,
`onjavitas.py`, és a tudásbázisból az Umbau-tervet:
`tudas.py "Operation Umbau Faber alkotmány őr token" -f bridge_memoria`.

## A Kommandant döntése (11-29)

„Fabernek a teljes Bridge-infrastruktúra »belső« felhős ügynöke kéne legyen.”

Ma Faber a Kommandant gépén él: a `faber-figyel.service` figyel, és a `fut()` fej nélküli Claude Code-ot (`claude -p`)
indít egy helyi git-munkapéldányban. Ha a gép ki van kapcsolva, Faber áll, és a kérelmek a Bridge-en várnak. Ez az
első lépcső volt. A cél: Faber a felhőben él a Bridge mellett, a géptől függetlenül, és a Bridge egész
infrastruktúrájáért felel (Bridge, Echolot, StatData, Studio, Lexonomics — a `repok.json` műhelyei).

## Mi Faber dolga (ezt építsd meg, ne többet)

```
ÉRZÉKEL  →  MEGÍTÉL  →  JAVÍT  →  MÉR  →  KAPU  →  ÉLESÍT  →  VISSZAMÉR
```

- **Érzékel** — öt forrásból, mind kész vagy készül, EGY kérelem-sorba:
  a Kommandant kívánsága (szóban), HOPSZ (egy kör nem tudott valamit), önvizsgálat (`selfdiag` tartós lelete),
  Nachtschicht (a Kommandant bosszúsága), és ÚJ: a **tanuló** (lásd lent).
- **Megítél** — determinisztikusan: zaj-e (hálózat, 4xx/5xx, keret), ismétlés-e (aláírás, 7 nap), belefér-e a napi
  plafonba. A HOPSZ kapuja (`hopsz.jelez`) a minta; a többi forrás ugyanezen a kapun megy át, ne legyen öt külön.
- **Javít** — eldobható homokozóban, a repó friss fő ágáról, saját ágon (`faber/<szám>`).
- **Mér** — a tesztek, a teszt-gyengítés őre (`teszt_gyengites`), és ÚJ: ahol van próbakészlet, a `tanulo.kapu_ok`
  ítélete a javítás előtti és utáni futásról.
- **Kapu** — a Kommandant [Mehet]-je a kabinban vagy a Telegramon. Ez nem változik.
- **Élesít** — a merge-et és a deployt NEM Faber végzi (lásd „Jogok”).
- **Visszamér** — élesítés után `selfdiag` és a nyomok: javult-e, amiért a kérelem született. Ha romlott, egy
  mondatban szól, és felajánlja a visszavonást.

## Előbb mérj és dönts (jelentsd a Kommandantnak, mielőtt építesz)

1. **A motor: Opus** (a Kommandant döntése, 11-29), API-n — „az apit használjuk: azt tudjuk ellenőrizni” (11-22),
   nem előfizetéses parancssoron. A modell tehát eldőlt; a FUTTATÓT te választod ki mérésre, a hivatalos
   dokumentációból (a `claude-api` skill), ne emlékezetből: (a) Claude Agent SDK a saját konténerünkben;
   (b) Anthropic Managed Agents (kezelt homokozó); (c) GitHub-oldali futás (Claude Code GitHub Action). Szempontok:
   van-e fájl- és parancseszköz, hogyan korlátozható az eszközkészlet (a mai `--allowedTools` / `--disallowedTools`
   megfelelője), hol fut a kód, és mennyibe kerül egy átlagos kérelem Opusszal. Mérd meg EGY valódi, már megoldott
   Faber-kérelmen (a `~/faber/log` naplóiból), mennyi lett volna, és jelentsd a havi becslést. A megítélő és
   visszamérő lépések determinisztikusak maradnak: Opus csak a javítást írja.
2. **Hol fut.** Külön szolgáltatás a Bridge mellett (nem a Bridge folyamata: egy elszabadult javítás ne vigye el a
   Telegram-agyat). Railway-szolgáltatás vagy a Hostman-gép (`ssh lexonomics`) — a Kommandant dönt a mérésed alapján.
3. **A tudásbázis a gépen marad** (a Kommandant döntése, 11-29). Az alkotmány munkamódja ezzel kezd („előbb
   keres”): a felhős Faber a futáron át kérdezi (`futar_kliens.py`, a `tudasbazis` művelet), amíg a gép be van
   kapcsolva. Kikapcsolt gépnél tudásbázis nélkül dolgozik a repóból és a Bridge-memóriából, és ezt KIMONDJA a
   jelentésben („a tudásbázist nem értem el: nem tudtam megnézni, megoldottuk-e már máshol”). Tükrözés a felhőbe nincs.
4. **Mely repók vannak GitHubon.** A felhős Faber git-távolról dolgozik. Ami csak a gépen él (ellenőrizd:
   `memoria-rag`, `~/faber`), az a gépi Fabernél marad.

## Jogok — az alkotmány a felhőben is gépi, nem kérés

- **GitHub-token: szűk.** Repónként; tartalom és pull request írása; admin, workflow és titok-jog nélkül. A fő ágra
  Faber nem tud írni: ágvédelem. (Az Umbau-terv F4 kapuja: a tokent a Kommandant hozza létre.)
- **A merge nem Faberé.** A [Mehet] után a Bridge egy kis, külön komponense olvaszt be egy MÁSIK, merge-jogú tokennel:
  ellenőrzi, hogy a jóváhagyott commit azonosítója egyezik a pull request fejével (a jóváhagyás a pontos változathoz
  kötött — a `02` elve), és csak akkor olvaszt. A Railway a `main`-ről magától élesít.
- **Faber homokozójában nincs éles titok:** se Railway-token, se adatbázis-DSN, se `SZEF_KULCS`, se Google-token,
  se a bot tokenje. A tesztek hálózat nélkül futnak. Ha egy feladat éles adatot kívánna, Faber megáll, és megírja.
- **Védett fájlok** (`repok.json` → `vedett`), a kapu, a fizetés, a hitelesítés, a széf, Faber saját futtatókódja és
  az alkotmány: a homokozóból nézve csak olvasható. Az őr a pull request diffjén is ellenőrzi; védett fájlt érintő
  változat nem jut a Kommandant elé jóváhagyható kártyaként, csak jelentésként.
- **Séma és élő adat:** változatlanul tilos. Migrációt Faber megírhat, de lefuttatni csak a Kommandant tudja.
- **Keret:** kérelmenként és havonta, a `nachtschicht.Szamla` mintájára, előre lefoglalva. A kabin mutatja.
- A szabályok tesztjei (mindegyikre egy): fő ágra írás, védett fájl, tesztgyengítés, titok a homokozóban, kereten túl.

## A tanuló mint Faber érzékelője

A tanuló számolása a Bridge-ben marad (kód, modell nélkül). Faber három jelet kap tőle, kérelemként:

1. **„Nem a modell a szűk keresztmetszet”** — egy osztály rossz, és az erősebb szint sem javít (`tanulo.dont` indoka).
   Kérelem: derítse ki, eszköz, prompt vagy adat hibája-e, és javítsa. A kérelem a nyomok összesítését viszi
   (osztály, sikerarány, a leggyakoribb hibázó eszközök), nyers kérdésszöveget nem.
2. **Ismétlődő, sikeres eszközsor** (`tanulo.eljaras_jeloltek`), ahol a modell csak adatot mozgat: kérelem modell
   nélküli lépésre (a `07` D része). Ha eljárás is elég (`04`), előbb az.
3. **Elavult megtanult eljárás** (`Eljarastar.eredmeny` → lefokozva): kérelem a javítására.

És fordítva: Faber MINDEN javítása előtt és után fusson a kérelemhez tartozó próbakészlet (ahol van), és a kártyán
álljon a `kapu_ok` ítélete: mennyit javít a célon, ront-e máshol. Ahol nincs próbakészlet, a kártya ezt kimondja.
A heti jelentés egy sora: hány javítás ment ki, és az élesítés utáni nyomok szerint hány javított valóban.

## A gépi Faber sorsa

Nem tűnik el, hanem **keze** lesz a felhős Fabernek: ami csak a gépen van (helyi repók, a tudásbázis, a videógyártás
gépe), azt a futár-mintára, aláírt kérésre végzi. Műhelyenként egy gazda van (`repok.json` új mezője: `hol`), hogy
ugyanarra a kérelemre soha ne induljon el mindkettő („egy feladat = egy ügynök”).

## Átállás, lépésenként (mindegyik után állj meg)

1. Mérés és döntés (fent). Semmi nem változik élesben.
2. A kérelem-sor a Bridge Postgresébe (`pgtar`), a mai `faber_kerelem` mintájára; a gépi Faber ebből olvas tovább.
3. A felhős Faber árnyékban EGY műhelyen (Bridge): ugyanazt a kérelmet megkapja, pull requestet nyit, de kártyát nem
   küld. Vesd össze öt kérelmen a gépi Faber munkájával (diff, teszt, költség, idő). A Kommandant dönt.
4. A Bridge-műhely gazdája a felhős Faber. A merge-komponens él. A gépi Faber a Bridge-műhelyben leáll.
5. A tanuló három jele és a `kapu_ok` a kártyán.
6. A többi GitHubos műhely, egyenként.

## Elfogadás

- Kikapcsolt gép mellett egy HOPSZ-kérelemből pull request, jóváhagyó kártya, [Mehet], élesítés és visszamérés lesz.
- A jóváhagyás után módosított pull request nem olvad be (teszt).
- A homokozó környezetében és fájljaiban nincs éles titok (teszt keres rá).
- Az alkotmány öt pontjára egy-egy teszt, a felhős úton.
- A kabin Faber-lapja megmondja, hol fut most Faber, mennyit költött, és mi vár.

## Ne csináld

- Ne adj Fabernek éles adatbázis- vagy Railway-hozzáférést „csak a visszaméréshez”: a visszamérés a Bridge dolga,
  Faber az eredményt kapja.
- Ne írd át az alkotmányt. Ha a felhős működéshez új pont kell, javaslatként vidd a Kommandant elé.
