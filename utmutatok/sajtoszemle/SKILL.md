---
name: sajtoszemle
description: Sajtószemle több forrásból: mi történt, ki hogyan keretezi (bal, közép, jobb), forráslinkkel és dátummal.
kulcsszavak: !sajtoszemle, !hirszemle, !sajtovisszhang, keretez, mit irnak, narrativ, tudosit, lapok
meres: 2026-11-29, A=0.8889, B=0.9444, olvasta 3/3
---

# Sajtószemle

A mérce a sajtófőnök kérdése: „Mit írnak X-ről az újságok? Se több, se kevesebb.”

## 1. Téma és ablak
1. Rögzítsd: miről (személy, intézmény, ügy), melyik időszak, melyik nyelvterület. Ha a kérés nem mondja meg, az elmúlt 3 nap magyar sajtója a nemzetközi visszhanggal; a feltételezést mondd ki.
2. Csak a kért témáról írj. A szomszédos hír nem kerül bele.

## 2. Az anyag
1. Elsőként az Echolot: `echolot` `press_review` (több téma vesszővel, egy hívásban); a címek és a leadek szféra szerint: `echolot_query` (1–21 nap).
2. A keretezéshez: `echolot` `frame_divergence`, `narrative_divergence`, `regional_framing`; egy lap besorolása: `source_profile`.
3. A teljes cikket `web_fetch` olvassa (JS-oldal: `web_scrape`). Idézethez a cím és a lead nem elég.
4. Webes keresés (`web_search`) csak ott, ahol az Echolot nem fed.

## 3. A tengely
1. A lapokat a bal–közép–jobb tengelyen írd le (L/C/R). Kormánypárti, ellenzéki vagy „kormányzati” címke nincs: az állami és kormányközeli média a jobb (R) oszlopba számít.
2. Ki van kormányon, azt ne a betanult tudásból írd: Magyarországon 2026 májusa óta a Tisza-kormány kormányoz.
3. A nemzetközi és regionális kép része a szemlének: hogyan tálalta a többi nyelvterület. A külföld nem nyomja el a hazai képet.

## 4. Tételenként
1. **Mi történt:** egy-két kijelentő mondat a tényről, forrással.
2. **Ki hogyan keretezi:** egy-egy mondat arról, mit állít a bal, a közép és a jobb oldal, és a külföld, ha van. Csak azt írd, ami a szövegben áll; a lap szándékát ne találd ki.
3. **Forrás:** minden állítás mellett a lap neve, a dátum és a link.
4. Az önálló szerkesztőség számít, nem a kiadó. Egy személy több csatornája egy forrás. Ugyanaz az ügynökségi szöveg több lapban átvétel: írd ki.

## 5. A forma
1. Elöl a lényeg: 2–3 mondat a teljes képről, a források teljes számával.
2. Minden forrás száma és linkje látszik. Hosszú listánál a linkek a végére kerülnek, de nem maradnak ki.
3. Rövid, egyértelmű mondatok, név a névmás helyett. Pontos tény, nem pártpolitikai hangütés; a „NER” típusú címkét kerüld.
4. Hiány csak igazoltan: melyik eszközzel, milyen ablakon néztél, és mi nem jött vissza.
5. Dokumentumként: `studio` Word, átadás előtt `validate_document`, a válaszban az edit_url; telefonra `telegram_fajl`.
6. Ismétlődő szemle `ugynok`-kal, ütemezéssel indul, a Kommandant igenjére. A napi hírösszefoglaló receptje: `daily_news_brief`.
