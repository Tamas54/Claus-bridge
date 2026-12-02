# 2. hullám — MUNKASOR (kanban → Postgres) — átvételi napló

Forrás: NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760`, MIT. Ág: `feat/hermes-h2-munkasor`.
Ukáz: web-Claus #3382 (2. hullám), #3383 (a munkasor a Faber és a Fabrica-módszer motorja).

## Mi lett belőle (egy mondatban)

A Hermes kanban-magja Postgresen (`munkasor.py`), a Bridge gépezetébe kötve (`munkasor_bekotes.py`): egy főkönyvi
feladat bontása kártyákra, párhuzamos munkásokkal, ellenőrrel, kudarc-zárral, és az eredmény visszafut a feladatba.

## Fájlonként

| Forrás (hermes-agent) | Hová | Mi változott |
|---|---|---|
| `hermes_cli/kanban_workflow.py` | `atvett/hermes_agent/hermes_cli/kanban_workflow.py` | Változatlan (+ forrás-sor). Az állapotok innen jönnek. |
| `hermes_cli/kanban_db.py` | `munkasor.py` (kernel) | Postgresre írva a `pgtar`-on; DSN nélkül memória-tár UGYANAZZAL a logikával (a logika egyszer van megírva egy kis tár-felületen, `_MemTx` / `_PgTx`). Megfeleltetés: `create_task`→`letrehoz`, `link_tasks`→`kapcsol`, `recompute_ready`→`ujraszamol`, `claim_task`→`foglal`, `claim_review_task`→`foglal_atnezes`, `heartbeat_claim`+`heartbeat_worker`→`eletjel`, `complete_task`→`kesz`, `block_task`/`_route_block`→`blokk`/`_route_block`, `request_review`→`atnezest_ker`, `request_changes`→`valtoztatast_ker`, `unblock_task`→`felold`, `reclaim_task`→`visszavesz`, `release_stale_claims`→`lejart_foglalasok`, `specify_triage_task`→`pontosit`, `build_worker_context`→`munkas_kontextus`, `add_comment`→`megjegyzes`, `list_tasks`→`kartyak`, `archive_task`→`tabla_lezar` (táblánként). Az állapotnevek és a Hermes-mezők (status, claim_lock, consecutive_failures, block_kind…) angolul maradtak, hogy a Hermes-kóddal sorról sorra összevethető legyen. |
| `hermes_cli/kanban_db_dispatch.py` | `munkasor.py` | `_record_task_failure`→`kudarc` (az egyetlen út), `detect_crashed_workers` / `enforce_max_runtime` / `detect_stale_running` / `reconcile_orphaned_running` → `lejart_foglalasok` + `munkas_bukott`, `dispatch_once`→`tick` (az átnézés egy hely-fenntartásával). A PID + indulási ujjlenyomat helyett: futásonként `munkas` + `munkas_indult` + `eletjel`, és a Bridge-PÉLDÁNY életjele (`munkasor_peldany`). |
| `hermes_cli/kanban_db_graph.py` | `atvett/hermes_agent/hermes_cli/kanban_db_graph.py` + `munkasor.bont` | A gráf-ellenőrzés (Kahn) szó szerint; a kezdőállapot szótárra írva; a `decompose_triage_task` a kernelben, egy tranzakcióban. |
| `hermes_cli/kanban_db_context.py` | `atvett/hermes_agent/hermes_cli/kanban_db_context.py` | A plafonok, a relatív kor, a szakaszok szó szerint; sorok helyett szótárak; a csatolmány-szakasz kimaradt. A szerep előzményei CSAK ugyanarról a tábláról (kemény határ). |
| `hermes_cli/kanban_specify.py` | `atvett/hermes_agent/hermes_cli/kanban_specify.py` + `munkasor_bekotes.pontosit_llm` | A prompt és a laza JSON-olvasás szó szerint (a rendszer neve: Claus-Bridge; +1 sor: „a cím és a leírás az eredeti nyelvén”). A hívás Claude Sonnet, kötve. |
| `hermes_cli/kanban_decompose.py` | `atvett/hermes_agent/hermes_cli/kanban_decompose.py` + `munkasor_bekotes.bont_llm` | A prompt, a névsor-formázás, a gyerekek tisztítása szó szerint (+1 sor a nyelvről). A „profilok” helyett a munkasor SZEREPEI (`SZEREPEK`). |
| `hermes_cli/kanban_swarm.py` | `atvett/hermes_agent/hermes_cli/kanban_swarm.py` + `munkasor.raj` | A topológia, a protokoll-szöveg és a közös jegyzet szó szerint; a gráf atomos létrehozása a kernelben. |
| `hermes_cli/kanban_ops.py` | `munkasor_bekotes.py` (`cron_lepes`, `egy_kor`) | Csak a diszpécser-kör; a CLI-igék (tail, watch, gc, repair) nem. |
| `tools/kanban_tools.py` + `tools/kanban_tools_schemas.py` | `munkasor_bekotes.py` (`ESZKOZ_DEF`, `vegrehajt`, `Hatokor`) | A 15 eszköz EGY `munkasor` bejáraton (`muvelet`). A munkás hatóköre a saját kártyája és táblája (a `_worker_guard` megfelelője); a szervező futó kártyát nem zár. |
| `agent/prompt_builder.py` (`KANBAN_GUIDANCE`) | `atvett/hermes_agent/agent/kanban_guidance.py` | Magyarra fordítva, a SIABOT-elvek szerint felülírva (lásd lent). |
| `tests/hermes_cli/test_kanban_*.py` | `tests/test_munkasor.py` | A kernel-invariánsok tesztjei a mi kernelünkre írva (memória ÉS eldobható Postgres): stale-reclaim a breakerbe (#111306), élő munkás hosszabbítása (#23025), failure_limit a visszaengedésnél (#35072), blokk-fajták, üres kész, fantom kártyaszám, élő foglalás kerítése, átnézés, bontás, raj (atomosság is). |

Új, saját: `tests/test_munkasor_atvetel.py` (az ukáz átvételi próbája, hamis kapuval, mindkét táron).

## Ami kimaradt, és miért

- `kanban_db_boards.py`, `kanban_boards.py` — táblánként külön SQLite-fájl és könyvtár, „current board” mutató: nálunk a tábla egy sor (`munkasor_tabla`).
- `kanban_db_connect.py` — SQLite-kapcsolat, WAL, zár, javítás: a `pgtar` váltja (házi szabály: nincs SQLite).
- `kanban_db_workspace.py`, csatolmányok (`kanban_attach*`) — fájlrendszeres munkahely (scratch, worktree, dir): a Bridge-munkásnak nincs fájlrendszere; a Faber a saját munkapéldányában dolgozik. Az átadható termék a feladat-ügynök eszközein megy (Studio, feltöltés).
- `kanban_db_notify.py`, `kanban_notify_thread.py` — értesítés-feliratkozás a gateway-csatornákra: SIABOT „egy ügy = egy gazda” — a jelzés a tábla gazdájához, a főkönyvi feladathoz megy (és a jelzés-horogra), nem közvetlenül a Kommandanthoz.
- `kanban_db_respawn_guard.py`, `kanban_resume_guard.py` — részben: az átmeneti kapuhiba (transport, rate_limit, server_error) nem számol, a végzetes (auth, model_missing, szemelyes_adat…) azonnal zár; külön várakozási idő nincs (a kör percenként fut).
- `kanban_db_project_link.py`, `kanban_pr_acceptance*.py` — Hermes-projektek és GitHub-PR befejezési szerződés: a Faber saját beépítési kapuja (két Kommandant-kapu, `faber_merge`) ezt fedi.
- `kanban_transfer.py`, `kanban_diagnostics.py`, `kanban_output.py`, `kanban_parser.py`, `kanban.py` (CLI), `kanban_owner_recovery.py`, `kanban_worker_*.py` — CLI, gateway-tulajdonos, alfolyamat-munkás (környezet, napló, előellenőrzés): nálunk a munkás asyncio-feladat.
- Goal-mód (bíró-hurok) — most nem: a „kész csak igazolással” az átnézési sáv + a kész-kapu (+ a h2-kapu bizonyítéknaplója) adja.
- `scheduled` időzítővel — az állapot megvan (`kezdo="scheduled"`), ébresztő nincs: időre várni a főkönyv `varj`-ja tud.
- A protokollsértés külön 3-as kerete — beolvadt a közös kudarc-zárba (2).
- Gazdagép-szintű kapacitás (memórianyomás, `max_in_progress` gépenként) — `MUNKASOR_PARHUZAMOS` (példányonként).

## Felülírva a SIABOT-elvek szerint (a miénk nyer)

1. **Elakadás** — Hermes: „Block on genuine ambiguity … Don't guess” (rögtön az emberhez). Nálunk előbb maga oldja meg (más eszköz, forrás, gyerek-kártya), a blokk az utolsó eszköz, és a kész kérdéssel; a Kommandantot nem küldi máshoz. *Elv: FELADATORIENTÁLT RENDSZER.*
2. **Értesítés** — Hermes: a feliratkozott embernek megy a blokk és a kész. Nálunk a tábla gazdájának (a főkönyvi feladat `bejovo`-jába és lépései közé); a jelentés a feladaté, egyszer. *Elv: A FELADAT MEGOLDÁSA, NEM KÜLDÖZGETÉS (egy ügy = egy gazda).*
3. **Az átnézési hurok** — Hermes: a visszadobás nem növeli a számlálót (a rossz kártya korlátlanul járhat). Nálunk kudarc: a második visszadobás zárol és jelez. *Elv: nincs pörgés a Kommandant pénzén; AJÁNLÁSI SZABÁLY (teljes költség).*
4. **Nyelv és nevek** — a munkás protokollja és a Kommandant elé kerülő szöveg magyar, kijelentő, a mi neveinkkel (munkasor, kártya, tábla). *Elv: A KOMMANDANTNAK SZÓLÓ SZÖVEG.*
5. **A bontó és a pontosító modellje** — Hermes: olcsó segéd-modell. Nálunk Claude Sonnet, kötve, `feladat/` célon. *Elv: A MINŐSÉGBŐL SOHA NEM ADUNK LEJJEBB; KÍNAI MODELLEK: KÜLÖN MEMÓRIA.*
6. **A raj ellenőre** — Hermes: a `{"gate": "pass"}` csak a prompt kérése. Nálunk gépi kapu (`raj_kesz_kapu`). *Elv: MUNKA-MÉRCE (megállási kapu).*
7. **Ellenőrös kártya** — Hermes: a munkás dönti el, `complete` vagy `request_review`. Nálunk az ellenőrös kártyán a munkás `kesz`-e átnézés-kérés, a `done`-t csak az ellenőr adhatja. *Elv: a „kész” csak igazolással.*
8. **A keret elfogyása** — Hermes: a kifutott iterációs keret kudarc. Nálunk megállás (`blocked`, fajta `keret`, nem számol). *A Kommandant kérése (a brief).*
9. **Deploy-újraindítás** — Hermes: összeomlás = kudarc. Nálunk az első példány-halál ingyen, a második egymás után számol (a `feladat_ugynok` újraindulás-őrének mintája).
10. **Előbb adat → determinisztikus → AI** — a diszpécser, a szándék (`szandek`, regex), a kész gyerek-listás tábla és bontás modell nélkül; modell csak a triage-kártya bontásához/pontosításához és a munkához. A bontás eredménye Postgresben marad, a bukott bontást (`bontas_hiba`) nem kérdezzük újra.

## Megtartott invariánsok (mindegyiknél teszt, a kódban mellette a valós hiba)

- Atomos foglalás: sorzár + a régi állapot ellenőrzése (CAS); a kihúzás `FOR UPDATE SKIP LOCKED`, EGYSZERRE EGY sor (az eldobható PG-n mért hiba: a `LIMIT 10 FOR UPDATE SKIP LOCKED` mind a tízet zárolta, a második kihúzó üres kézzel ment el — javítva).
- A lejárt foglalás visszavétele kudarc (#111306); az élő saját munkásé hosszabbítás (#23025); a beragadt (1 óra életjel nélkül) vissza, nem kudarc (#29747).
- Két egymás utáni kudarc után zár + jelzés; a határon a visszaengedés nem engedi vissza (#35072); a kifejezett blokk ragadós (#28712); ugyanaz a blokk másodszor → `triage`.
- Munkás-életjel: példány + munkás + indulás + életjel; a másik, élő példány futásához nem nyúl (deploy-átfedés); az életjel írásának hibája nem állítja meg a munkást (Hirmagnet, 08-03).
- A tábla kemény határ (két tábla kártyája nem kapcsolható; a munkás eszköze a saját táblájára szűkül); a bérlő puha névtér (öröklődik, szűrhető).
- A „kész” a kész-kapun át; alapból a Hermes szemantikája (üres bizonyíték, fantom kártyaszám); a kapu hibája elutasítás (zárt hibázás); a futtató bizonyítéka a futás során tárolva, a h2-kapu alakjában.

## Kapcsolók

`MUNKASOR_MOD` (ki | **arnyek** | el), `MUNKASOR_PARHUZAMOS` (3), `MUNKASOR_FUTAS_USD` (0,50), `MUNKASOR_FUTAS_S` (480),
`MUNKASOR_EJ_USD` (5), `MUNKASOR_EJ_PERC` (240), `MUNKASOR_KUDARC_HATAR` (2), `MUNKASOR_FOGLALAS_TTL_S` (900),
`MUNKASOR_ALAP_SZEREP` (kutato). Teszt: `MUNKASOR_TESZT_DSN` (eldobható Postgres).
