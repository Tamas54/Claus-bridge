# 07 — Kódmód, saját gép, beszélgetésből beköthető szolgáltatás, automatizmus-gyártás

Előbb: `00_OLVASD_EL_ELOSZOR.md` és a kész `02` (bizalmi kapu). Négy külön képesség; egyenként szállítsd, ebben a
sorrendben, és mindegyik után állj meg átadásra. Forrás: Nod `docs/how-it-works/agent-runtime.md` („Codemode”,
„Connected MCP server tools”), `docs/use/workspace.md`, `docs/connect/mcp-api-cli.md`, `docs/use/n8n.md`.

## A. Kódmód — egy körben sok eszközhívás

Ma minden eszközhívás egy modellkör. A kódmódban a modell rövid szkriptet ír, amely sok eszközt hív, szűr, összesít,
és csak az eredményt adja vissza. Ez a kombinált feladatoknál (hír + szám + jog + dokumentum) kevesebb kör és kevesebb
token.

1. Mérd meg előbb a nyomokból (`01`): hány kör megy el ma átlagosan egy kombinált feladatra, és mennyi belőle a
   puszta adatmozgatás. Ha kevés, ez a rész kimarad — mondd meg.
2. Az Anthropic API-nak van saját megoldása (programmatic tool calling / code execution eszköz). Nézd meg a hivatalos
   dokumentációban (a `claude-api` skill), és azt használd, ha a Bridge eszközeit el tudja érni; saját homokozót csak
   akkor írj, ha nem. A meglévő `python_futtatas` (hálózat nélkül, 45 mp, 768 MB) a kiindulás.
3. Szabályok: a szkriptből hívott MINDEN eszköz ugyanazon a végrehajtón megy át, mint a közvetlen hívás (engedélylista,
   bizalmi kapu, kínai-őr, `nyom.eszkoz`). Ha a kapu kérdezne, a szkript megáll, és a kérdés a Kommandanthoz megy.
   A szkriptnek nincs saját hálózata, fájlrendszere és modell-API-ja. A kimenete adatblokkban megy vissza.

## B. Saját Linux-gép az ügynöknek

A Nod ügynökének van egy konténere: parancsot futtat, csomagot telepít, fájlt alakít (LibreOffice, qpdf, ffmpeg).
Nálunk a Studio adja a dokumentum-oldalt, a futár a Kommandant gépét.

1. Előbb gyűjtsd ki a HOPSZ-naplóból és a nyomokból: milyen kérések buktak el azért, mert nem volt hol futtatni
   valamit. Ha a lista rövid, bővítsd a `python_futtatas`-t és a Studiót, és ne építs konténert.
2. Ha kell: külön szolgáltatás (nem a Bridge folyamata), feladatonként eldobható munkamappával. A konténerbe SOHA nem
   kerül kulcs, token, a széf, a Bridge adatbázis-DSN-je. Fájl be: amit a Kommandant csatolt vagy az ügynök letöltött.
   Fájl ki: a meglévő `telegram_fajl` / kabin-letöltés. A konténernek van internete, ezért ami benne van, kijuthat:
   tudásbázis-tartalom és saját adat nem mehet be.
3. A parancsok listája a kabinban feladatonként megnézhető (parancs, kilépési kód, kimenet).

## C. Beszélgetésből beköthető szolgáltatás

Ma egy új MCP-szerver bekötése kódmódosítás (`kulso_mcp.SZERVEREK`). Legyen adat.

1. A `SZERVEREK` beépített sorai mellé Postgresben tárolt, a Kommandant által felvett szerverek (`pgtar`): név, URL,
   hitelesítés módja. A token a `szef.lezar`-ral titkosítva.
2. „Kösd be az X-et” → a Bridge linket ad a kabin privát beállítólapjára; a Kommandant ott írja be az URL-t és a
   tokent. A token soha nem megy a modellhez vagy csatornára. Helyi (privát) cím csak akkor, ha a Kommandant maga
   gépelte be — a modell javaslatára soha (SSRF: az átvett `openjarvis/security/ssrf.py` `check_ssrf`-je használható).
3. Az új szerver eszközei halasztva töltődnek (az `eszkoztar` mintája), a szerver saját útmutatója adatblokkban megy.
   Minden eszköze `ir` osztályú a bizalmi kapuban, amíg a Kommandant vagy egy szabály olvasónak nem minősíti.
4. HTTP API és parancssoros eszköz bekötése: csak ha a B rész megvan; addig az MCP elég.

## D. Automatizmus-gyártás

A Nod n8n-munkafolyamatot ír, teszteli mintaadattal, és vázlatként átadja: ami így készül, utána modell nélkül fut.
Nálunk az ismétlődő munka ma recept vagy feladat-ügynök — mindkettő minden futáskor modellt hív.

1. A nyomokból (`tanulo.eljaras_jeloltek` + a feladat-ügynökök futásai) válaszd ki, mely ismétlődő futások
   DETERMINISZTIKUSAK valójában (ugyanaz az eszközsor, a modell csak adatot mozgat). Ezek jelöltek.
2. Egy jelöltből a Faber írjon kis, tesztelt Python-lépést a Bridge-be (a meglévő Faber-úton, jóváhagyással), amely
   a cronból modell nélkül fut, és csak akkor hív modellt, ha a kimenet megfogalmazást kér. A minta megvan: a
   Nachtschicht anyaggyűjtése és a közlés-figyelő is így működik.
3. Az n8n bekötése (a Kommandantnak van n8n-kapcsolata a claude.ai-ban) külön döntés: ha kéri, az n8n saját
   MCP-szervere a C rész útján köthető be, és a Bridge azon át épít munkafolyamatot.
4. Mérd: a kiváltott feladat-ügynök havi modellköltsége előtte és utána.

## Elfogadás (részenként)

- A: egy rögzített kombinált feladat kódmóddal kevesebb körből és olcsóbban fut, azonos eredménnyel (nyomból mérve);
  a szkriptből indított kifelé ható hívás ugyanúgy megáll a kapunál, mint a közvetlen (teszt).
- B: a konténerben futó `env` és fájlkeresés nem talál kulcsot (teszt); az elbukott kérések listájából legalább három
  most lefut.
- C: szerver felvétele a kabinból, eszközhívás, leválasztás — újraindítás után is megvan; a token a tárban csak
  titkosítva (teszt).
- D: legalább egy valódi ismétlődő futás kiváltva, a költségkülönbség kimutatva.
