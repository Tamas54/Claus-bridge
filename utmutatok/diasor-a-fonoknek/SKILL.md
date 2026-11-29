---
name: diasor-a-fonoknek
description: Diasor a főnöknek: lenyűgöző, fejezetdiás, nagy számos pakli a Studióban; kiadás előtt mindig keynote_safe.
kulcsszavak: !diasor, !pakli, !prezentaci, !powerpoint, eloadas, keynote, bemutato, slide
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (-0.055, a mérce +0.020))
meres: 2026-11-29, A=0.8333, B=0.7778, olvasta 3/3
---

# Diasor a főnöknek

A szabály (Kommandant): „a főnök diasora legyen mindig szexi”. A tárgyi hibátlanság a minimum, a mérce a lenyűgöző kinézet. Sablonos pakli nem megy ki.

## 1. Előtte
1. Ha a kérés nem mondja meg, kérdezd meg (legfeljebb 3 kérdés, számozva): kinek szól, mennyi idő, mi a fő állítás.
2. A forrásanyagot olvasd végig: `helyi_fajl` a gépéről; nagy fájlnál fejezetenként, az `eredmeny_lapoz`-zal. Mondd meg, melyik változatot olvastad.
3. A paklit Opus tervezi. Ha a kör nem Opuson fut, add ki `ugynok`-nak `modell="opus"`-szal.

## 2. A szerkezet
1. Egy dia = egy üzenet. Elöl a fő állítás és a tét.
2. Fejezetdia: sötétkék alap, nagy arany római szám (`section`, `number`).
3. Nagy számok rövid címkével (`stats`, 40–170 pt). A grafikonon a lényeg kiemelve (`chart`). Táblázat helyett idővonal.
4. Minden számdián alul egy forrássor (9 pt); az előadói jegyzetben (`notes`) a forrás.
5. Paletta a `theme`-ben: sötétkék `0B1F3A` (primary), arany `C9A227` (accent), papír alap `F6F4EF` (bg); világos alapon az arany szöveg `86680A`. Betű: Cambria a cím, Calibri a szöveg.
6. Mozgás: áttűnés; a számok kattintás nélkül, egymás után jönnek; a háttérvideó néma, ismétlődik, magától indul. Mindig készül ÁLLÓ tartalékváltozat is (a terem gépe).

## 3. Az építés
1. A `studio` `pptx_build`-je kész `spec`-kel: a diák szövegét te írod. Diatípusok: cover, section, bullets (≤6 pont), stats (≤4), chart, table, quote, image_left / image_right, closing; 4–30 dia.
2. A Studio alapkinézete (fehér lap, szürke kártyák, négy hosszú mondat egy dián) nem elég: a palettát és a szerkezetet add meg.
3. Kép: `{"stock": "angol keresőszavak"}`, csak ahol a kép visz.

## 4. Ellenőrzés
1. `validate_document`: 0 hiba. A nyíl alakú elem (chevron, pentagon) kitöltését tévesen jelzi.
2. Minden diát nézz meg képben (`files` preview). A hibát javítsd, és nézd meg újra.

## 5. Kiadás: mindig keynote_safe
1. A Kommandant iPhone-on, Keynote-ban vetít. A javítatlan pptx-et a Keynote nem nyitja meg, a tömörített videó nem indul.
2. A Studio minden pptx-kimenetét (`pptx_build`, `office`, `convert`) a `keynote_safe` javítás viszi át. Saját generátorból vagy kívülről jött pakli előbb a `keynote_safe.fix`-en megy át (a Studio `app/tools/keynote_safe.py`-ja; ezt a Faber futtatja). Javítatlan fájl nem megy ki.
3. Animáció csak szöveges alakzaton; a videó a dia megjelenésekor indul.
4. Telefonra `telegram_fajl`-lal megy, dokumentumként. Az eszköz a legújabb Studio-verziót küldi; a válasz szól, ha a kért helyett újabb ment.
5. A válaszban a mozgó és az álló változat edit_url-je, és egy mondat arról, mit néztél meg.
