---
name: makro-brief
description: Makrogazdasági brief (árfolyam, kamat, infláció, GDP): minden szám forrással és dátummal, kitalált ok és emlékezetből írt adat nélkül.
kulcsszavak: !makrogazdasag, !makro brief, makro, inflaci, alapkamat, kamatdont, arfolyam, jegybank, munkanelkul, konjunktur
meres: 2026-11-29, A=0.6667, B=0.8889, olvasta 3/3
---

# Makró-brief

Minden szám egy eszközből jön, forrással és dátummal. A betanított tudás elavult: a jegybankok havonta döntenek.

## 1. Az adat
1. Hívd AZONNAL a dedikált eszközt, ne `ai_task`-ot:
   - árfolyam: `mnb_rates` (napi EKB-árfolyamok: EUR/HUF, USD/HUF); piaci ár, hozam, index: `market_quote`;
   - makrószám: a `makronom` `get_macro_indicator`-a az első hívás; a `source_used` mondja meg a forrást;
   - jegybanki kamatok: `policy_rates`; amerikai sorok: `fred_data`; a következő adatközlések: `econ_calendar`.
2. A magyar alapkamatot a `makronom` adja: `get_macro_indicator(country="HU", indicator="policy_rate")`. A `policy_rates` BIS-sorának nézd meg az időszakát: 2026 novemberében a magyar sor 2025 júniusánál állt. Elavult sort ne használj, és mondd ki, miért maradt ki.
3. A `makronom` `mnb_rates`-e devizaárfolyam, nem alapkamat.
4. Múltbeli kérdéshez add meg az időszakot (`period="2026-03"`, `"2026-Q2"`, `"2025-12-31"`). A legfrissebb érték nem helyettesíti a kért időszakot.
5. Az egységet ne találd ki: indexszint, szint vagy éves változás %. Ha nem derül ki, `statdata_help`.
6. Inflációnál a nemzeti CPI és a HICP két külön szám: mindkettőt írd ki, a nevével.
7. A független lekéréseket egy körben, egyszerre hívd.

## 2. A szabályok
1. Amit az eszköz nem adott vissza, az nem kerül a táblázatba. Ha egy ország hiányzik, hívd újra azzal az országgal. Ha akkor sincs, írd oda: „nincs rá friss adatunk”.
2. Okot sem találsz ki. Piaci mozgást csak akkor köss eseményhez, névhez vagy beszédhez, ha a hír (`echolot_query`, `echolot`) kimondja; a forrással együtt.
3. A szám dátuma az eszköz eredményében álló dátum vagy a `_bridge_fetched_at`. Ha mára nincs közölt adat, mondd ki, melyik napé a szám.
4. Az előrejelzés (`forecast`, `forecast_path`) külön sorban áll, sávval és forrással, nem tényként.

## 3. A brief formája
1. Elöl a lényeg 1–2 kijelentő mondatban: mi változott, mennyit.
2. Utána táblázat: mutató · érték · időszak · előző érték · forrás · a közlés dátuma.
3. Hírkapcsolat csak forrással, egy rövid bekezdésben.
4. A végén a következő adatközlések (`econ_calendar`) és az igazolt hiány: mit kértél le, mi nem jött vissza.
5. Magyar számírás: tizedesvessző, ezres tagolás szóközzel. Rövid, egyértelmű mondatok, -hat/-het nélkül.
6. Ha dokumentumot kér a Kommandant: `studio`, átadás előtt `validate_document`, a válaszban az edit_url.

## 4. Ismétlődő brief
A meglévő receptek: `economic_brief_morning`, `economic_brief_afternoon`, `weekly_macro_report`; futtatás: `execute_recipe`. Új figyelés (például kamatdöntés-figyelő) `ugynok`-kal indul, a Kommandant igenjére.
