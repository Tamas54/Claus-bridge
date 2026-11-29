# 03 — Ügyintéző böngésző a széffel

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a `szef.py` fejléce, és a kész `02` (bizalmi kapu). Forrás: Nod
`docs/use/browser.mdx`, `docs/trust/vault.mdx`, `docs/how-it-works/sandbox-and-browser.md`, `src/server/vault-use.ts`.

## Cél

A Bridge végigvisz egy ügyet egy weboldalon: belép a Kommandant mentett fiókjával, űrlapot tölt, letölt, feltölt,
lemond, foglal. A jelszót a modell soha nem látja. Ha elakad, a Kommandant átveszi a böngészőt a kabinban, aztán
visszaadja.

## Előbb mérj

1. Keresd meg, mi van már: `tudas.py "böngésző session bejelentkezés"` `-f kod -f jegyzet`. Ismert jelöltek: az
   Engine (`engine_client.py`: `interact`, `agent`), a brave-mcp (`brave_login`, `brave_session_action`,
   `brave_marked_snapshot`), a `browser_use_local` jegyzet. Döntsd el MÉRÉSSEL, melyik motor tud: (a) tartós
   munkamenetet feladatonként külön profillal, (b) mező KERETÉNEK eredetét visszaadni, (c) beírást naplózás és
   képernyőkép nélkül, (d) élő képet és bevitelt továbbítani. Ami hiányzik, azt a motor repójában pótold, ne a
   Bridge-ben kerüld meg.
2. Ha egyik sem alkalmas, a Nod megoldása: külön Chromium-konténer, `agent-browser` vezérléssel. Ezt csak a mérés
   után, a Kommandant döntésével.

## Feladatok

1. **`bongeszo_illeszto.py`**: a kiválasztott motor fölé a `szef.Bongeszo` protokoll (`oldal_url`, `mezo_eredet`,
   `beir`, `kattint`) és az ügynöknek szóló műveletek (megnyit, pillanatkép, kattint, kitölt, letölt, feltölt).
   A `beir` útja ne írjon értéket naplóba; a motor saját naplóját is ellenőrizd.
2. **Feldwebel-eszközök** (új kategória az `eszkoz_ut.py`-ban, halasztott betöltéssel):
   - `bongeszo`: a fenti műveletek. Minden oldaltartalom adatblokkban megy vissza.
   - `belepes(muvelet="lista" | "illok" | "belep", …)`: `Szef.lista()`, `Szef.illok(url)`,
     és belépés: a modell rekord-azonosítót és mezőválasztókat ad; a kód hívja a `Szef.kitoltes(…, engedely=…)` →
     `Kitoltes.vegrehajt(…)` párost. Az `engedely` a bizalmi kapu ítéletéből jön (`belep` osztály). Kapu-igen nélkül
     nincs kitöltés.
   - Belépés után a következő pillanatképek szövege `szef.maszkol(szoveg, kitoltes.titkok())`-on megy át, a feladat
     végéig. A képernyőképen a jelszómezőt takard ki.
3. **Lépésenkénti kapu.** Olvasás, keresés, navigáció, sütibanner: fut. Ami beküld, rendel, töröl, fiókot módosít: a
   bizalmi kapun megy át (a `02` műveletosztályai). A kapu a lépésről ennyit lát: weboldal, a vezérlő felirata, a
   beírt értékek — az oldal szövegét nem.
4. **Élő átvétel a kabinban.** Ha a feladat a Kommandantra vár (belépés mentett fiók nélkül, captcha, e-mailes kód):
   a feladat megáll, a kabinban megnyílik a böngésző képe, a Kommandant kattint és gépel, majd „Visszaadom”. Ha közben
   jelszót írt egy https-oldalon, ajánld fel: „Elmentsem a széfbe?” — csak igenre ment. Telegramról indított
   feladatnál a Bridge linket küld a kabinba, és a válasz végül a Telegramra megy vissza.
5. **Széf-lap a kabinban.** Lista (a modell-nézet mezői), új belépés felvétele, törlés, és a használati napló
   (`Szef.naplo()`). Jelszó megjelenítése nincs. A felvétel hitelesített POST; a jelszó a kérés törzsében, naplózás
   nélkül (ellenőrizd az `api_kapu` és a szerver hozzáférési naplóját).
6. **Kulcs.** A `SZEF_KULCS` hiányát a kabin mondja ki egy mondatban, és adja a teendőt. Kulcsot ne generálj a
   Kommandant nélkül, és ne tedd fájlba.
7. **Hitelesítő kód.** Ha a belépéshez TOTP-kulcs is mentve van, a `kod_mezo` paraméterrel a széf írja be. E-mailben
   vagy SMS-ben jövő kódot mindig a Kommandant ír be az átvételben.
8. **Nyom és eljárás.** A böngésző-lépések `nyom.eszkoz`-ként jelentkeznek. A sikeres ügyintézés végén a Bridge
   megtanult eljárást menthet (`04`).

## Elfogadás

- Végigvitt próba egy saját tesztoldalon (a repóban egy kis statikus bejelentkező oldal, helyi szerverrel a tesztben):
  belépés → adat kiolvasása → kijelentkezés. A teljes kör átirata, a napló és a nyom egyetlen pontján sincs meg a
  jelszó (teszt keres rá).
- Idegen eredetű keretben lévő jelszómezőbe nem ír (teszt). Más aldomainen nem ajánlja fel a belépést (teszt).
- Megszakadt beküldés után „bizonytalan” állapot, és a Bridge nem próbálja újra magától.
- Átvétel: kézi próba a kabinban Chrome-ban, a Kommandanttal közösen megnézve.
- Egy valódi, alacsony tétű ügy élesben, a Kommandant jelenlétében (ő választja ki).

## Ne csináld

- Ne adj a modellnek olyan eszközt, amely jelszót, kódot vagy sütit ad vissza.
- Kártyaadatot ne tegyél a széfbe: a fizetés a `06` (AgentWallet).
- Ne írj oldalelemző reguláris kifejezéseket a motor köré: az oldalt a modell olvassa, a kód a kaput tartja.
