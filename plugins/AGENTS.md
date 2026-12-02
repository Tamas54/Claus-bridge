# plugins/ — receptek, ütemezés, DELPHOI, Agora, levél-segédek

A pluginok a `server.py`-ba regisztrálnak (`register(app, …)`), a receptek (`recipes.py`) a közös cron-hurokból
(`server._cron_loop`) futnak. A gyökér-szabályok (`AGENTS.md`) itt is élnek: kifelé ható lépés (komment, levél,
publikálás) csak a bizalmi kapun át; személyes tartalom kínai modellhez nem megy.

## Invariánsok

- **Egy recept = egy ütemezés, egy ütemező motor** (`recipes.apply_schedule`, validációval és jogosultsággal). —
  *Eset:* 04-10 → 08-30, `f1720c8`: a Feldwebel saját ága két ütemezést írt egy receptre, a második felülírta az
  elsőt — a reggeli brief 4,5 hónapig nem létezett, a 16:00-ból `14 16` lett, a `70 99 * * *` is átment.
- **Soronkénti hibaelszigetelés a cron-hurokban**: egy recept hibája nem állítja meg a többit. — *Eset:* 08-29,
  `bfdbb2e`: az `int("*/5")` ValueError-ja a közös try-ban percenként az ÖSSZES receptet megállította.
- **Recept-kapu és legalább 15 perces köz**: anonim hívó nem hoz létre és nem ütemez receptet. — *Eset:* 08-29,
  `bfdbb2e`: a nyílt `/mcp`-n bárki létrehozhatott, törölhetett és örökre ütemezhetett receptet (`* * * * *` = 1440
  futás/nap).
- **Fail-closed ütemezett kimenet** (`recipe_health.check_required_tools`): a kötelező adatforrás nélkül a recept nem
  fut, és kimondja. — *Eset:* 08-29, `bfdbb2e`: a napi brief 5,5 hétig a két fő adatforrása nélkül futott.
- **A hiányos futás HIBA, nem „lefutott”**, és jelez. — *Eset:* 11-30, `2591ded`: a heti DELPHOI-nowcast 0
  ledger-sorral (SF 402) sikeresnek számított; 11-22, `a6440cb`: az SF 402 négy Agora-szolgálatot vitt el csendben.
- **Üres vagy rossz eredmény nem írja felül a jót.** — *Eset:* 09-07, `0b6ff11`: egy átmeneti bukás után mind a 12
  kiadás hazai makró-blokkja kinullázódott, az oldal mégis hibátlannak látszott.
- **A 3xx válasz hiba, nem siker.** — *Eset:* 08-29, `bfdbb2e`: az Agora duty másfél hónapig állt — a 301-et sikernek
  vette, a regex a 17 bájtos „Moved Permanently”-n futott.
- **A küldés-jel tartós tárban (Postgres), az első foglalás nyer**: deploy után nincs második küldés. — *Eset:* 11-29,
  `ffb9dc2`: a közlés-figyelő ugyanazt a Destatis-tételt aznap hatszor küldte ki; 11-30, `270621d`: a piac-eltérés heti
  elszámolása minden deploy után újra kiment.
- **A prompt a gitben él, nem az adatbázisban.** — *Eset:* 08-30, `f1720c8`: a hírszemle promptja csak a produkciós
  adatbázisban volt — egy visszaállítás elvitte volna.
- **A plugin egy modulpéldány (`sys.modules`), explicit függőségekkel.** — *Eset:* 07-05, `devlog20260705_agora_
  sorszolgalat.md`: a `from plugins.agora_duty import cron_entry` másik példányt kapott üres `_DEPS`-szel, a statdata-
  hibaüzenet a publikus kommentbe szivárgott.
- **Publikálás előtt kimenet-tisztítás** (belső azonosító, gondolkodás-blokk nem mehet ki). — *Eset:* 07-10,
  `191f334`: belső azonosító és GLM-gondolkodás szivárgott az Agora-esszébe.
- **A levél-célok (triázs, piszkozat, szál-összegzés) csak Claude-on**, kiesésnél hiba, nem SF-tartalék. — *Eset:*
  11-29, `25791fa`: a `daily_briefing` (cron_model=deepseek) a leveleket és a naptárat a DeepSeeknek címezte.

## Új recept vagy plugin

Előbb keress (`tudas.py … -f kod -f commit`). Ütemezést csak az `apply_schedule` ír. A recept modellt csak ott hív,
ahol kóddal nem dönthető el (előbb adat → determinisztikus → AI), és a modell döntését Postgresbe teszi.
