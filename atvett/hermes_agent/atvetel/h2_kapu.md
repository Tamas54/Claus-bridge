# 2. hullám — megállási kapu, bizonyítéknapló, alügynök-fegyelem, teendőlista

Forrás: NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT). A teendőlistához az OpenBot
(CopilotKit) `shared/plan.ts` @ `953383d6` (MIT, `~/Claus/refs/openbot-upstream/LICENSE`: „MIT License, Copyright (c)
2026 CopilotKit”). Ág: `feat/hermes-h2-kapu`. Dátum: 2026-12-02.

## A SIABOT elvei, ahol felülírtuk a Hermest

| Hermes-megoldás | A mi megoldásunk | Melyik elv |
|---|---|---|
| A napló kódmunkaterületre szól (session + git-gyökér), csak parancsot ismer | A kulcs a MUNKA (`ugynok:<rid>:<ms>`, `ugy:<id>`, `nachtschicht:<jel>`, `munkasor:<id>`); bizonyíték az eszköz-kimenet, a termék és a résztvevő kódból olvasott vége is | FELADATORIENTÁLT, MUNKA-MÉRCE |
| A visszatoló üzenet kódra szól („futtasd a tesztet”) | Kutatásnál: döntő forrás megnyitva, **pontos azonosítóval**, a hiány **igazolt hiányként** („hol kerestem”); termékes munkánál: a termék elkészítése; ügynél: a lépés tényleg megtörtént — és „ne a Kommandantot kérd meg rá” | MUNKA-MÉRCE (#7), FELADATORIENTÁLT (#1) |
| A kapu csak kódszerkesztés után tol vissza | A kapu ott tol vissza, ahol a „kész” állításnak tétje van (feladat-ügynök futás, Coordinator-zárás, Nachtschicht-tétel); a beszélgetés rövid köreit nem lassítja | FELADATORIENTÁLT, A FELADAT MEGOLDÁSA |
| `forras_kell`: nincs | Új: a feladat-ügynök válaszában a forrás pontos azonosítója kell (determinisztikus minta, LLM nélkül), különben visszatol | MUNKA-MÉRCE, ELŐBB ADAT → DETERMINISZTIKUS → AI |
| Coordinator-szerű zárás nincs; a Hermes a usernek szól | A Coordinator „kész”-e igazolás nélkül a VÉGREHAJTÓ KÖRNEK megy vissza (nem a Kommandantnak); a zárójelentés egy mondatban kimondja, mi igazolt | A FELADAT MEGOLDÁSA, NEM KÜLDÖZGETÉS; A KOMMANDANTNAK SZÓLÓ SZÖVEG |
| SQLite (`verification_evidence.db`, `resumable_subagents`) | Postgres (`pgtar`): `bizonyitek_esemeny`, `bizonyitek_allapot`, `alugynok_folytatas` | NINCS SQLite |
| Az auto-resume a usernek „indítsd újra” helyett csendben vár | + az ai_task-őr induláskori „indítsd újra” üzenetéből kikerül, amit a rendszer magától folytat | A KOMMANDANTOT SOHA NEM KÜLDJÜK |
| A todo a session memóriájában, a tömörítés után visszaírva | EGY eszköz (Hermes-logika + OpenBot-szabályok), a futás/kör állapotában, ÚJ TÁBLA NÉLKÜL; a tartós terv a feladat-főkönyvé (`terv`) | „egy eszköz legyen, ne kettő” (cli-Claus, 12-02); NINCS SPANYOLVIASZ |
| Szövegek angolul | A modellnek és a Kommandantnak szóló szöveg magyarul, a jelentés változatlan; az eredeti angol szöveg konstansként megmaradt (`megallasi_kapu.EREDETI_*`) | A KOMMANDANTNAK SZÓLÓ SZÖVEG |

## Fájlonként

### `atvett/hermes_agent/agent/verification_evidence.py` ← `agent/verification_evidence.py`
- SZÓ SZERINT: a shell-szegmentáló (`_split_shell_segments`), a saját kilépési kód kiolvasása (`_segment_status`:
  `;`, `&&`, `||`, cső + PIPESTATUS, háttérbe tett), a burkolók (`timeout`, `nice`, `env`, `stdbuf`…), az értelmező-
  normalizálás (`python3.12` = `python`), a kanonikus egyezés (`pytest` ≡ `python -m pytest`, `npm run x` ≡ `npm x`),
  a fajta (lint / typecheck / build / format / check / test) és a hatókör (célzott ↔ teljes), az eseti szkript
  (`hermes-verify-…` a temp alatt), a kimenet-összegzés.
- VÁLTOZOTT: a `project_facts_for` helyett a hívó adja a tényeket (`facts={"verifyCommands", "root"}`); új tiszta
  függvény: `is_unattributed_verify_run` (a `record_terminal_result` „nem számított” ágából).
- KIMARADT: a SQLite-tár (`_connect`, `_transaction`, `_ensure_schema`, `_prune_old_events`, `_insert_evidence`,
  `mark_workspace_edited`, `verification_status`, `record_verify_run`, `_newest_workspace_verify`) — a Bridge-tár a
  `bizonyiteknaplo.py`; a `hermes verify` futtató és a munkaterület-felismerő (`agent.coding_context`) — nálunk nincs.

### `bizonyiteknaplo.py` ← `agent/verification_evidence.py` (a tár és az állapot)
- ÁTVÉVE: az invariánsok — csak gépi megfigyelés bizonyíték; a célzott ellenőrzés soha nem „minden zöld”; a
  szerkesztés utáni bizonyíték elavult (`stale`); a héj által elrejtett kilépési kódú futás nem számít, de megjegyezzük
  (a kapu megmondja, miért); a plafonok (munkánként 100 esemény, 30 nap); a kikapcsolt napló = „disabled”, a kapu nyitva.
- ÚJ (Bridge): fajták `eszkoz` (mindig részleges), `termek` (teljes, ha a munka kért eredménye a termék), `resztvevo`
  (a Coordinator résztvevőjének kódból olvasott vége; a Faber „élesítve” teljes); az állapot kulcsonként a legutóbbit
  nézi (a Hermes egyetlen mutatója helyett, mert egy munkában többféle bizonyíték él együtt); magyar minősítés:
  igazolt / részben igazolt / bukott / elavult / igazolatlan; kitakarás (`hopsz.kitakar`); `MemNaplo` mint futás-puffer
  (egy PG-írás a futás végén, háttérszálon).
- KIMARADT: a munkaterületek közötti megosztás (egy teljes `hermes verify` más session szerkesztését is igazolja) —
  nálunk a munka kulcsa egyedi, közös munkaterület nincs.
- **A munkasor horga (h2-munkasor):** `ok, indok = bizonyiteknaplo.kesz_kapu(kartya, bizonyitek)` — a kártya szöveg /
  szótár (`id` vagy `munka`, opcionálisan `ellenorzo_parancsok`, `elvart_hatokor="teljes"`) / objektum (`.id`); a
  bizonyíték a FUTTATÓ által látott kimenet: `{"parancs", "exit_code", "kimenet", "pipeline_status"?}` |
  `{"teszt": {"ok", "osszes"?, "bukott"?, "celzott"?}}` | `{"eszkoz", "eredmeny", "args"?}` |
  `{"termek", "hivatkozas", "teljes"?}`. A modell szövege nem számít. Sosem dob; a saját hibája zárt (False).

### `megallasi_kapu.py` ← `agent/turn_stop_gates.py` + `agent/verification_stop.py`
- ÁTVÉVE: a `apply_stop_gates` menete (a jelölt válasz KÖZBENSŐ üzenet lesz, a visszatoló üzenet user-szerepben
  utána, a kör folytatódik; a jelölt a keret/idő/kapu bukásakor megy — `pending_verification_response`); a
  `build_verify_on_stop_nudge` (legfeljebb 2 kísérlet; csak prózát érintő szerkesztésnél nincs visszatolás; a
  „nem számított” figyelmeztetés; az állapot-részletek vágása); a szövegek jelentése szó szerint, magyarul (az eredeti
  angol szöveg: `EREDETI_NUDGE`, `EREDETI_PARANCS`, `EREDETI_ADHOC`, `EREDETI_NEM_SZAMITOTT`).
- ÚJ (Bridge): `hurok()` a `nachtschicht._hurok` köré (feladat-ügynök, Nachtschicht), `figyelo()` (a végrehajtó
  csomagolása: az eszköz-kimenet a futás pufferébe; az eredményt nem változtatja), `termek_kell`, `forras_kell`,
  `ugy_zaras()` + `nyombol()` (Coordinator), `lezar()` + `jelentes_sor()` (a futás naplója és a jelentés egy sora).
- KIMARADT: a késői LSP-ítélet (`_late_lsp_verdicts`) és a `pre_verify` plugin-horog — nálunk nincs nyelvi szerver
  és plugin-rendszer; a kanban-záróeszköz őre (`agent/kanban_stop.py`) — a munkasoré (h2-munkasor).

### `alugynok.py` ← `agent/subagents/{config,spawn,child_run,registry,results,redaction,auto_resume}.py`
- ÁTVÉVE: `MAX_DEPTH = 1`, a szerep a mélységből (`leaf` / `orchestrator`), `max_concurrent_children = 10` (a túl nagy
  köteg elutasítva, nem sorba állítva), a vészfék (`set_spawn_paused`), az elutasító szövegek jelentése; a gyerek
  nyilvántartása és a leállítás továbbadása (`_attach_child`, interrupt); az eredmény-bejegyzés szerződése (status,
  exit_reason, a strukturált bukás győz); a kitakarás (`redact_child_value`, a metaadat érintetlen; a kitakarás hibája
  zárt). AUTO-RESUME: opt-in, `MAX_AUTO_ATTEMPTS = 2`, a próba a futás ELŐTT számít, határidő az első megállástól (360
  perc), csak amíg a szülő akarja (különben `superseded`), az átmeneti visszautasítás visszaadja a próbát, a végleges
  leállítja az automatikát, végpontonként egy folytatás körönként, EGY feladás-jelentés, a folytatás üzenete
  („ELAKADT:”, ha a legutóbbi eszközhívás kimenete ismeretlen); a gazda mezői a futtatóé, a foglalás csak a sajátját írja.
- ÚJ (Bridge): `ai_task_elott` / `szalban` / `ai_task_bukott` (az ai_task szála kivételnél azonnal bukott sor, nem egy
  óra múlva), `kontextus` + `csatol` (a feladat-ügynök futása a lánc mélységén), `cron_lepes` (az ai_task folytatása a
  Coordinator nyitott ügyében, a résztvevő átkötésével), a tár Postgresen.
- KIMARADT: a gateway, a profilok, a worktree-gyerekek, a háttér-egységek SQLite-főkönyve, a hitelesítő-kölcsönzés,
  a prompt-cache előmelegítés (`prefix_gate`), az élő átirat (`live_log`), a `continue`/`steer` kézi műveletek, a
  `output_schema` (strukturált kimenet a gyereknek) — a Bridge alügynökei ma nem kérnek sémát; ha a munkasor kéri,
  a Hermes `output_schema.py` változatlanul átvehető.

### `teendolista.py` + `atvett/hermes_agent/tools/todo_tool.py` ← `tools/todo_tool.py` (+ OpenBot `shared/plan.ts`)
- SZÓ SZERINT (`atvett/…/todo_tool.py`): `TodoStore` (csere / merge, egy `in_progress`, a szülő-gyerek, a lógó szülő és a
  kör levágása, 256 elem és 4000 karakter plafon, a verzió csak valódi változásnál nő, `restore` új verzió nélkül,
  `format_for_injection`), `todo_tool`, `TODO_SCHEMA`. A Hermes tesztjei is: `tests/test_h2_hermes_todo.py` (27 eset).
- VÁLTOZOTT: EGY eszköz (`teendo`) — a Hermes logikája + az OpenBot költség-szabályai a leírásban (csak 3+ lépésnél;
  az első lépés előtt; a frissítés a következő hívással együtt, nem külön lépésként; a listát ne ismételje el szövegben;
  „completed” csak igazoltan kész). Új: `verzio` (a legutóbb látott verzió) — ütközésnél HIBA, a lista érintetlen.
- ÁLLAPOT: az OpenBot mintája szerint a futás / kör állapotában (folyamatonkénti LRU, kulcs: `ugy:<id>` vagy
  `kor:<chat_id>`), ÚJ TÁBLA NÉLKÜL: minden válasz a teljes listát és a verziót hordozza; `hidratal()` a beszélgetés
  legutolsó `teendo`-eredményéből állít vissza (a Hermes `_hydrate_todo_store`-ja). A napokig tartó, beszélgetésen
  kívüli munka tartós terve a feladat-főkönyv `terv`-e — második tár nem kell.
- AZ OPENBOTBÓL ÁTVÉVE: a leírás szabályai (fent) és az elv („a terv a beszélgetésben él”). NEM VETTÜK ÁT: a 8 lépéses
  plafont (a Hermes 256-ja marad, mert „mind az N tétel” feladatnál minden tétel külön sor), a `failed` állapotot (a
  Hermes `cancelled` + javított elem mintája marad), a kliensoldali checklista-rajzolást (kabin: később).
- ESZKÖZ-LÁBNYOM: a rejtett `teendolista` kategória; a `feladat_ugynokok` betöltésekor a modell kérésére jön, az
  előtöltés kihagyja (`elotoltes_nelkul`); a betöltő leírása (stabil előtag) változatlan; nincs a MAG-ban.

## Bekötés (a közös fájlokban — import + egy hívási pont horgonként)
- `server.py`: `import alugynok`; `_ai_task_kor` (a szál `alugynok.szalban`-nal); `ai_task` első sora
  (`alugynok.ai_task_elott(locals())`); `_cron_loop` (`alugynok.cron_lepes(...)` az ai_task-őr értesítése ELŐTT).
- `feladat_ugynok.py`: `futas` (a `hurok` szótár végrehajtója `megallasi_kapu.figyelo`-val; az első kör
  `megallasi_kapu.hurok`-on; `e["bizonyitek"] = megallasi_kapu.lezar(...)`), `jelentes` (egy sor, be-módban),
  `hatterben` (`alugynok.indithat` + `kontextus` + `csatol`).
- `feldwebel/responder.py`: `import teendolista as _teendo`; `_eszkozkeszlet` (+ definíció); a végrehajtó ága
  (`name == _teendo.ESZKOZ`).
- `feldwebel/eszkoz_ut.py`: `feladat_ugynokok` (+ `teendo`, `elotoltes_nelkul`); `REJTETT_KATEGORIAK["teendolista"]`.
- Nem forró fájlok: `coordinator.py` (`_frissit_ai_task`: a folytatásra váró nem bukott; `_dont`: a kapu a zárás előtt;
  `_vegrehajt_alap`: a kör eszközei bizonyítékok; új: `resztvevo_var`, `resztvevo_atkot`), `nachtschicht.py`
  (`dolgozik`: a kapu, `termek_kell`), `pyramid/vita.py` (`letrehoz`: `alugynok.indithat("vita", …)`).

## Kapcsolók (alapállás és miért)
- `MEGALLASI_KAPU` = `arnyek` (ALAP) | `be` | `ki`. Árnyékban a bizonyíték gyűlik, az ítélet a futás adatába kerül
  (`bizonyitek.visszatolt_volna`), visszatolás és jelentés-sor nincs. Miért: a visszatolás plusz modellkör (pénz), és
  előbb mérni kell, hányszor tolna vissza.
- `BIZONYITEKNAPLO` = be (ALAP) | `ki`.
- `ALUGYNOK_FEGYELEM` = `arnyek` (ALAP) | `be` | `ki`. Árnyékban a nyilvántartás, a mélység-kontextus, a zárt hibázás
  és a takarítás fut (csak tényleges bukásra hat); a korlátok csak naplóba. Miért: a Hermes-mélység (1) a mai
  feladat-ügynök láncot (A → B → C, `MAX_LANC=3`) A → B-re vágja — a Kommandant döntése.
- `ALUGYNOK_MAX_MELYSEG` (1), `ALUGYNOK_MAX_GYEREK` (10), `ALUGYNOK_SZUNET` (ki).
- `ALUGYNOK_FOLYTATAS` = KI (ALAP, mint a Hermesben) | `be`; `ALUGYNOK_FOLYTATAS_HATARIDO_PERC` (360).
- Új táblák (a `pgtar.sema` magától létrehozza, ALTER nincs): `bizonyitek_esemeny`, `bizonyitek_allapot`,
  `alugynok_folytatas`. A teendőlistának NINCS táblája.

## Tesztek
- `tests/test_h2_kapu.py` (49 eset; a PG-eset `H2_KAPU_TESZT_DSN`-nel fut, eldobható Postgresen lefuttatva),
  `tests/test_h2_hermes_todo.py` (27, a Hermesé), + 2 a `test_coordinator.py`-ban, + 1 a `test_feladat_ugynok.py`-ban;
  a `test_karcsu.py` ismert-eszköz listája a `teendo`-val bővült.
