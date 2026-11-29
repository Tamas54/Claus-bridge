# 13 — Generáladapter v1: „Kézfogás”

Ez a munka NEM a Bridge-ben, hanem a **Studióban** folyik (az `ai-conversioneditor` repó; a helyét és a szabályait a
tudásbázisból vedd: `tudas.py "Studio conversioneditor repó deploy" -f jegyzet`, és olvasd el a `hub_studio`,
`conversioneditor_wordcraft` jegyzeteket). A Bridge-oldali `00` vasszabályai itt is érvényesek.

## A terv kész — azt hajtsd végre

Az építési terv teljes egészében a Bridge-memóriában van, a Kommandant jóváhagyásával (11-26, 21:08: „Igen”):
`read_memory(key="terv_generaladapter_v1_kezfogas_2026_11_26")`. Az ötlet a Kommandanté:
`otlet_altalanos_adapter_szerelo_app_sia_2026_11_26`, `otlet_generaladapter_kezfogas_adaptergraf_2026_11_26` —
mindhármat olvasd el egészben, mielőtt bármit írsz. A terv tartalmazza a folyamat kilenc lépését, a fázisokat
(F0–F3) és a gépileg ellenőrizhető elfogadást (a–h). Azt ne írd újra; ha eltérnél tőle, előbb mondd meg, miért.

**Cél egy mondatban:** bedobok egy fájlt, a túloldal megnyit egy rövid címet, és megy — telepítés, kábel és
kérdezősködés nélkül. (A Kommandant diasorai iPhone-ról, idegen gépen: `feedback_fonok_diasora_lenyugozo`.)

## Amit a terv nyitva hagy, és neked kell megmérned (a *-os pontok)

1. A Telegram-bot letöltési korlátja nagy fájlnál — a hivatalos Bot API-dokumentációból.
2. Tud-e a Studio mozgó elemes diasorból videóváltozatot renderelni — mérd a meglévő renderelőn egy valódi anyaggal.
3. A fogadóoldal régi böngészőn (keretrendszer nélkül, ES5): a célkörnyezeteket a terv F3-a sorolja; a gépi
   próbához böngésző-utánzat kell (felhasználói ügynök és letiltott képességek), a terepi próbához a Kommandant.

## Két döntés a Kommandanttól, mielőtt élesedik

- Rövid, begépelhető domain a kódhoz.
- Az engedély-koppintás maradjon-e alapból bekapcsolva (a terv szerint igen: ez véd a kódtalálgatás ellen).

## Amire figyelj

- **A kézfogás-napló az első naptól megy** — ebből tanul a rendszer, és ez köti a Faberhez: a „hiányzó él”
  (ismeretlen formátum, elakadt megjelenítés) a tárolt esettel együtt Faber-kérelem lesz (`09`), és a javítás után
  ugyanazon az eseten próbálódik újra. A v1-ben csak a napló és a tárolt eset kell; a kérelem-küldés a `09` után.
- **Az útválasztás adattábla, nem kód** (forrástípus × a túloldal képessége → megjelenítések sorrendje).
- **Őszinte kudarc:** a feltétel-módnál („PDF, legfeljebb 2 MB”) a rendszer visszaméri az eredményt, és ha nem megy,
  megmondja a legkisebb elérhető méretet. Nem hazudik.
- **Biztonság:** engedély nélkül a túloldal semmit nem lát; tíz rossz kód után korlátozás; lejárat; a linkek nem
  indexelhetők; a fogadóoldal a feladó fájljain kívül semmit nem ér el a Studióból.
- **Előnézet a Kommandantnak:** a fogadóoldal és a távirányító a Studio szabálya szerint élő előnézettel
  (`feedback_studio_elo_elonezet`), közös megnézés Chrome-ban és iPhone-on merge előtt.
- Postgres, a Studio adatbázisában, saját táblákkal. SQLite nem.

## Sorrend

F0 (munkamenet, rövid kód + QR, fogadóoldal felméréssel, PDF- és lapkép-létra, napló) → megállás és bemutatás →
F1 (távirányító, engedély-koppintás, szinkron-létra, videó, feltétel-mód) → F2 (befelé irány, Telegram-bejárat,
„ment / nem ment”, próbaesetek) → F3 a Kommandanttal, öt valódi környezetben. A terepi cél: ötből legalább négy helyen
10 másodpercen belül megy, telepítés nélkül.
