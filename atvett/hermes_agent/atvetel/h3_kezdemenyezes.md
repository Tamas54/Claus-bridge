<!-- Forrás: hermes-agent cron/ @ 90f5ed2 (MIT) — a 3. hullám (a kezdeményezés) átvételi naplója -->
# 3. hullám — A KEZDEMÉNYEZÉS (2026-12-02)

Forrás: `~/Claus/refs/hermes-agent` @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT), a `cron/` alól, a `cron/AGENTS.md`
invariánsaival. Ág: `feat/hermes-h3-kezdemenyezes`. Ukáz: web-Claus #3382 (3. hullám) + a közös brief SIABOT-szakasza.

## 1. Fájlonként: forrás → hová, mi változott

| Hermes-forrás | Hová | Mi változott |
|---|---|---|
| `cron/blueprint_catalog.py` | `atvett/hermes_agent/cron/blueprint_catalog.py` | A logika SZÓ SZERINT (slot-séma, `fill_blueprint`, `_resolve_schedule`, `blueprint_form_schema`, `blueprint_prefill`). A `CATALOG` itt üres: a Bridge katalógusa a `tervrajz.py`-ban (magyarul). Kimaradt: `blueprint_plugins` (nincs pluginrendszerünk), `blueprint_slash_command` (nincs /parancs), `blueprint_deeplink` (hermes:// séma), a docs-generátor. |
| `cron/skill_blueprints.py` | `atvett/hermes_agent/cron/skill_blueprints.py` | A frontmatter-elemzés szó szerint (PyYAML a `hermes_yaml` helyett). A `blueprint_spec_for_installed` a skillek forrását paraméterként kapja (`(név, SKILL.md)` párok); a `register_blueprint_suggestion` a `javaslat.skill_magvetes`-be költözött. A skill-formátum VÁLTOZATLAN. |
| `cron/blueprint_catalog.py` (CATALOG) | `tervrajz.py` (`KATALOGUS`) | A 15 tervrajzból 11 a mi világunkra fordítva + 1 saját (`oldalfigyelo`). Lásd a 3. pontot. A kézbesítés `origin/local/telegram/discord/email` helyett `telegram / kabin / level` — a `level` CSAK Gmail-TERVEZET. A lépés-szintaxis (`*/30`) felsorolás lesz (`lepes_kifejt`): a mi cron-motorunk (`server._cron_matches`) nem ismeri a lépést; ellenőrzés a közös `plugins.recipes.validate_cron_schedule`-lal (legsűrűbb 15 perc). |
| `cron/prompt_scan.py` | `tervrajz.py` (`prompt_szures`) | A szigorú minták szó szerint (+2 magyar megfelelő), a láthatatlan / irányváltó unicode tiltva. A `approval/threat_patterns` importja nélkül (az a 4. hullám dolga; ha bejön, egy forrásból adja). |
| `cron/suggestions.py` | `javaslat.py` | JSON-fájl helyett Postgres-tár (`javaslat` tábla, `pgtar`), memória-párral. A dedup-latch, a `MAX_PENDING = 5` plafon, az „elfogadottak törlése, az elvetett marad” szó szerint. Források: `catalog, blueprint, usage, integration` → `katalogus, tervrajz, hasznalat, fiok` + **`faber`** (a Faber fejlesztési ötlete, #3383–3384). Az elfogadás `cron.jobs.create_job` helyett a terv-típus végrehajtója (`ELFOGADOK`: tervrajz → feladat-ügynök, ugynok → feladat-ügynök, faber → az első kapu). A hivatkozás id / „#J3” / cím (a Hermes 1-alapú függő-indexe helyett: a szóbeli „#J3 kérem” stabil szám kell). Bukott végrehajtásnál a javaslat függő marad (nálunk nincs „tartós, de nem regisztrált” köztes állapot). |
| `cron/suggestion_catalog.py` | `javaslat.py` (`KATALOGUS`, `katalogus_magvetes`) | A 4 kezdőcsomag-elem (napi brief, fontos levél, heti áttekintés, munkanap-kezdés) helyett 5, a bekötött fiókhoz és a MÉRT ADATHOZ kötve (lásd SIABOT 1.). A `standup-reminder` a katalógusból kimaradt (a reggeli összefoglalóval átfed; tervrajzként megmaradt: `munkanap-kezdes`). A `classify_items.py` (LLM-pontozó szkript) nem jött át: a feladat-ügynök a `jelzes` mezővel dönt arról, szóljon-e. |
| `cron/monitor.py` | `figyelo.py` | A hash pontos bájtokon, a diff 4000 / a kimenet 8000 karakteres plafonja, az első futás alapállapota, a „forrás hibája sosem változás”, az állapot írása az ügynök ELŐTT — szó szerint. Az állapot a `cron_figyelo` táblában (jobs.json + fájl helyett). A `monitor_script` regisztrált Python-függvény (`@figyelo.forras`), nem fájl és nem parancssor. A `monitor_url` a `lekeres.ssrf_ok`-on át minden ugrásnál; 256 KiB / 5 átirányítás / 30 mp. Az irányváltó unicode a promptba menő szövegből kiszűrve (a Hermes `test_bidi_monitor_output_is_sanitized` szerint). A „figyelő + no_agent kizárja egymást” és a „szkript VAGY cím” szabály a `cron_rend.beallit_feladat`-ban. |
| `cron/notepad.py` | `jegyzettomb.py` | SQLite helyett Postgres (`cron_jegyzettomb`). A plafonok (16 KB / kulcs, 64 KB / feladat, 128 karakteres kulcs) és az „üres jegyzettömb = bájtra azonos prompt” szerződés szó szerint; a szakasz magyarul. A CLI-írás (`hermes cron notepad …`) kimaradt (nincs /parancs, nincs terminál-eszköz): a figyelő, a modell nélküli lépés és a modulok írnak. |
| `cron/incidents.py` | `incidens.py` | SQLite helyett Postgres (`cron_incidens`). Az aláírás (normalizálás, az időtartam maszkolása, 200 karakter, sha256/12) szó szerint, +a magyar időegységek és ékezet-függetlenség. Az állapotok magyarul (`eszlelt / riasztva / megoldva / lezarva`), a lezárt végleges, a megoldott újranyílik — szó szerint. A hibafajták +magyar kulcsszavak, +`penz` (402). A kitakarás a `hopsz.kitakar`-ral. A `riasszon` a Hermes ütemezőjének riasztás-kapuja (`_upsert_incident_for_failure`). |
| `cron/missed_runs.py` | `cron_rend.py` + `incidens.py` (`kimaradt`, `cron_futas`) | A slot-számolás (1000-es plafonnal), a pótlás-szabály (`job_catches_up`), a „kimaradt ×N” sor szó szerint; a végrehajtás-napló helyett egy kis futásnapló (`cron_futas`: kész / hiba / üres / nem változott / kimaradt). |
| `cron/inbox.py` | `incidens.py` (`postaladaba`, `postalada_var`) | A futás-session jelölője helyett egy olvasatlan `messages`-sor (küldő `cron:<név>`, címzett `kommandant`) — a kabin postaládája, a meglévő csatornán; a SiliconFlow-kontextusból kizárva (`futar_kliens.SF_KIZARAS_SQL`). A műszerfalra kért (`cron_delivery = dashboard`) recept futását a cron háttérben kivárja. |
| `cron/jobs_time.py` | `cron_rend.py` (`idozona_normalizal`, `pot_perc_normalizal`, `zona`) | Szó szerinti szemantika: a 0 valódi pótlási érték (nem „nincs”), a bool tiltva, a hibás tárolt zóna egyszer szól és a profil-zónára esik vissza. |
| `cron/occurrences.py` (pending_slot) | `cron_rend.py` (`_dontes`, `kiadva`) | A függő slot bélyege a léptetéssel együtt íródik, a kiadás pontján (`kiadva`) törlődik; más folyamat bélyegét EGYSZER állítja vissza. A „live owner within lease” ág nem kell: egy folyamat futtat cront. |
| `cron/jobs.py` (`_compute_grace_seconds`) | `cron_rend.py` (`turelmi_s`) | Szó szerint: a periódus fele, [120 mp, 2 óra], a `pot_perc` felülírja, 120 mp-es alsó határral. |
| `cron/scheduler_liveness.py` + `scheduler.py` (`_cron_inactivity_seconds`) | `tetlenseg.py` | A tétlenségi őr logikája; az aktivitás a futás kör-nyomából (`nyom.py`: modellhívás, költés, eszközhívás) az `asyncio.Task.get_context()`-en át; a megállítás a meglévő `feladat_ugynok.megszakit` (a futás „megszakítva”, a kimondott okkal — nem fut újra magától). Az alvás-mérő (`AwakeIdleMeter`) nem kell (a Railway-konténer nem alszik). |
| `tests/cron/test_suggestions.py`, `test_blueprint_catalog.py`, `test_skill_blueprints.py`, `test_notepad.py`, `test_monitor_kind.py`, `test_cron_incidents*.py`, `test_cron_stop_and_missed_policy.py`, `test_jobs_time.py`, `test_scheduled_occurrence.py` | `tests/test_h3_javaslat.py`, `tests/test_h3_cron_rend.py`, `tests/test_h3_incidens.py`, `tests/test_h3_pg.py` | A Hermes-esetek a mi felületünkre írva (memória-tár; az élő PG-ág `KEZDEMENYEZES_TESZT_DSN`-nel), + a Bridge saját próbái. |

Új, saját illesztő modulok: `kezdemenyezes.py` (a bekötés: cron, Feldwebel, Telegram-gomb, kabin), `static/app/javaslatok.js`
(a munkapad kártyája).

## 2. Ami kimaradt, és miért

* `cron/jobs.py` (a JSON-tár, 3430 sor), `scheduler*.py`, `executions.py`, `lifecycle_guard.py`, `delivery_queue.py`,
  `scheduler_delivery*`, `scheduler_gateway_gate.py`, `scheduler_provider.py` (több profil), `worker_bootstrap.py`, a külső
  munkás, `quota_hold.py`, `unreachable_retry.py`, `extra_fire.py`, `store_health.py`, `dispatch_hold.py`, `cancellation.py`,
  `job_args.py`, `scheduler_worktree_maintenance.py`: a Hermes saját futtatókörnyezete (gateway, profilok, folyamat-munkás).
  Nálunk a cron EGY folyamat EGY szála, a tár a `pyramid_recipes`, és második ütemező nem lehet (a Hermes is: „no second
  job engine”) — a meglévő `_cron_loop` kapta meg az invariánsokat.
* A profilonkénti tick-zár: egy példány fut (Railway). Ha valaha kettő futna, a `cron_utem` írása nem zárol — ezt akkor kell
  pótolni (advisory lock a döntés köré).
* `scripts/classify_items.py`: a modell-pontozó a feladat-ügynök `jelzes` mezőjével kiváltva.
* Kanban (a `cron/AGENTS.md` második fele): a 2. hullám (munkasor) csomagja.
* A katalógusból: `hydration-move` (víz- és mozgás-noszogatás), `habit-checkin` (szokás-ellenőrzés), `meal-plan` (heti
  étrend és bevásárlólista), `gratitude-journal` (hála-napló). Indok: a Bridge a Kommandant vezérkari munkájának eszköze;
  ezekhez nincs adatunk (SIABOT 1.: adat nélkül nincs javaslat), és óránkénti noszogatásként zajt adnának a saját
  csatornáján (ALAPELV: „minden gomb vigyen valahova” — a cél nélküli üzenet zaj). Tervrajzként sem vettük át: ha a
  Kommandant kéri, az `emlekezteto` tervrajz ugyanezt adja a saját szavaival.
* A láncolás (`context_from`) és az előfutó szkript kimenete SiliconFlow-on futó receptbe NEM megy (lásd SIABOT 5.).

## 3. A katalógus a mi világunkra (tervrajz.py)

| Hermes | Nálunk | Mi változott |
|---|---|---|
| morning-brief | `reggeli-osszefoglalo` | +napok mező (a Kommandant: „minden hétköznap 7-kor”), Itthon-időjárás, Echolot-hírek, Gmail, Naptár |
| important-mail | `fontos-level` | 15/30/60 perc (felsorolással), a mérce a Kommandant szavával |
| weekly-review | `heti-attekintes` | + a Bridge feladatai és ügyei |
| workday-start | `munkanap-kezdes` | változatlan tartalom, magyarul |
| custom-reminder | `emlekezteto` | szóból kinyert szöveg („…, hogy igyak vizet”) |
| evening-winddown | `esti-lezaras` | változatlan tartalom, magyarul |
| news-digest | `hirosszefoglalo` | Echolot + webes keresés, a jegyzettömbbel dedup |
| bill-renewal-watch | `szamla-megujitas` | CSAK emlékeztető — fizetni nem tud (a mi kapunk) |
| price-watch | `arfigyelo` | az Utazás eszköz, a jegyzettömb a skill állapotfájlja helyett |
| competitor-watch | `ceg-hirfigyelo` | + CégTár a cégadatra |
| learn-daily | `napi-tanulas` | alap: a bizánci pénzverés; „a szakértő is olvassa” (ALAPELV: átlagember + pontosság) |
| on-this-day | `e-napon` | alap: „e napon a hadtörténelemben” |
| — | `oldalfigyelo` (saját) | a `figyelo.py`-jal: amíg az oldal ugyanaz, modellhívás sincs |

## 4. SIABOT — ahol a miénk nyert (a közös brief „EZ A SIABOT” szakasza)

1. **AJÁNLÁSI SZABÁLY** (`prompts/ajanlasi_szabaly.md`): a Hermes a katalógust feltétel nélkül ajánlja. Nálunk minden
   javaslat terve `meres`-t visz: CÉL (egy mondat), ADAT (mért szám a Bridge saját tábláiból: a capture-daemon levél- és
   naptársorai 7 napra, a Kommandant hír-kérdései 30 napra), NETTÓ (megtakarított perc hetente és a TELJES költség: a
   Claude-ügynökök mért futásköltség-átlaga legalább 5 futásból, különben a futás kerete mint felső határ), ETALON (kézzel:
   0 $, ennyi perc), FELTEVÉS (a kézi ráfordítás — nem mért, kimondva). A `javaslat_felvesz` mérés nélkül hibát dob; a
   katalógus-elem adat nélkül kimarad; a skill-tervrajzból csak használati adattal (≥3 futás) lesz javaslat.
2. **ELŐBB ADAT → DETERMINISZTIKUS → AI:** a kezdeményezés (a napi magvetés) modell nélkül; a szóbeli ütemezés-felismerés
   reguláris kifejezés (a `feldwebel/eszkoz_ut.szandek()` mintája); a figyelő hash-sel dönt; modell csak a feladat-ügynök
   futásában van. A Hermes „fontos levél” automatizmusa félóránként egy teljes ügynök-futás; nálunk a tervrajz egy
   modell nélküli figyelőt kap (`kezdemenyezes.uj_levelek`: a capture-daemon legutóbbi levelei), és az ügynök CSAK új
   levélnél indul — a javaslat nettója ezért a mért levélszámmal számol (hetente legfeljebb annyi futás, ahány levél jött).
3. **FELADATORIENTÁLT:** a Kommandant kimondott ütemezése („minden hétköznap 7-kor futtasd a reggeli összefoglalót és
   küldd Telegramra”) AZONNAL végrehajtódik — nem javaslat-kártya. A Kommandant döntése (12-02): „a daily briefing az
   alap, ha másik időpontra kérem, ugyanaz megy, csak máskor.” Ezért ha a kért tervrajzra MEGLÉVŐ recept vagy
   feladat-ügynök illik (`tervrajz.illo_meglevo`: az alap-recept, pl. `daily_briefing`; az ebből a tervrajzból
   született ügynök; az azonos nevű; a nevére-leírására illő — LLM nélkül), CSAK az időpontja változik
   (`tervrajz.atutemez`: a recept a `plugins.recipes.apply_schedule`-lal, a modell, a kézbesítés, a tartalom marad),
   és a válasz egy mondat: „A reggeli összefoglaló mostantól hétköznap 7:00-kor megy.” Új ügynök csak akkor jön létre,
   ha nincs illő.
4. **NINCS /PARANCS:** a Hermes `/blueprint`, `/suggestions` parancsa helyett szóban: „#J3 kérem”, „#J3 nem kell”,
   „javaslatok?”, és a tervrajz-szándék.
5. **KÍNAI MODELLEK: KÜLÖN MEMÓRIA:** a tervrajzból született ügynök Claude-on fut (Sonnet); a láncolt kimenet és az
   előfutó szkript kimenete csak Claude-futásnak megy (`ugynok_bemenet`, `bemenet_vedett`); a postaláda sora a
   SiliconFlow-kontextusból kizárva; a SiliconFlow-receptbe csak a nyilvános figyelt oldal változása és a jegyzettömb
   kerülhet.
6. **A MI KAPUNK FELÜL:** a `level` kézbesítés Gmail-TERVEZET; a számla-tervrajz csak emlékeztet; a feladat-ügynök
   eszközkészlete kifelé eleve csak tervezetet ír.
7. **A HALLGATÁS A LEGROSSZABB HIBAJELZÉS:** a Hermes egyszer riaszt, aztán N óráig hallgat; nálunk az alap a mai
   viselkedés (minden alkalommal szól, `INCIDENS_ISMETLES_ORA=0`), és CSAK a Kommandant kifejezett nyugtázása némít.
   Az incidens-tár hibájánál a riasztás megy.
8. **MINDEN GOMB VIGYEN VALAHOVA + VISSZA:** a Kérem / Nem kell válasza a kabin címével jön; a kabin kártyája a
   döntés után frissül, az új ügynök a bal sávban megjelenik.
9. **MAGYAR, KIJELENTŐ SZÖVEG:** a kártyák, a válaszok, a napló magyarul, számmal; a belső nevek (suggestion, blueprint,
   incident, notepad, monitor, inbox) a mi neveinken: javaslat, tervrajz, incidens, jegyzettömb, figyelő, postaláda.
10. **POSTGRES:** hét új tábla, mind a `pgtar.sema`-n át; SQLite-tábla nem jött létre (a meglévő `messages` és
    `pyramid_recipes` sorait használjuk, ALTER nélkül).

## 5. Kapcsolók és táblák

| Kapcsoló | Alap | Mit tesz |
|---|---|---|
| `CRON_REND` | BE (a Kommandant, 12-02) | léptetés indítás előtt + függő slot, pótlási ablak, kimaradt ×N, feladatonkénti időzóna a régi percre-illesztés helyett; `ki` = a régi út |
| `CRON_POTLAS` | KI | az ablakon TÚLI késés kihagyás („kimaradt ×N”) — egy hosszabb leállás után az élesítés pillanatában nem indul minden egyszerre; az ablakon belüli (egy szokásos újraindulás) lefut. `be`: egy pótló futás. Az `agora_*` ablaka 6 óra (a régi pótlásuk). |
| `CRON_TETLENSEG` | BE (a Kommandant, 12-02) | a feladat-ügynök futását a tétlenség állítja meg (`CRON_TETLENSEG_S`, 600 mp), a falióra plafon `CRON_PLAFON_S` (2 óra); `ki` = a régi 10 perces falióra |
| `INCIDENS` | be | a hibák incidensbe; a nyugtázott nem csörög; `ki` = pontosan a régi viselkedés |
| `INCIDENS_ISMETLES_ORA` | 0 | a már riasztott incidens ennyi óra után szól újra (0 = minden alkalommal, mint ma) |
| `KEZDEMENYEZES` | be | a napi javaslat-magvetés és a szóbeli felismerés; `ki` = egyik sem |
| `KEZDEMENYEZES_ORA` | 10 | a napi magvetés órája (Budapest) |
| `JAVASLAT_TELEGRAM` | BE (a Kommandant, 12-02: „Javaslat jöhet.”) | az új javaslat Telegram-kártyája gombokkal; `ki`: csak a kabinban |

**Első indulás (`CRON_REND` alapból be):** üres `cron_utem` mellett minden recept következő slotja a MOSTANI perctől
számít — a múlt nem pótlódik, a deploy pillanatában nem fut le minden egyszerre; a mostani perc slotja lefut, mint a régi
úton. Nyári időszámításkor a nem létező időpont (02:30) egyszer fut 03:30-kor; télen a kétszer előforduló időpont egyszer
fut (a régi percre-illesztés kétszer futtatta); óránkénti feladatnál a visszaállított óra egyszer. Tesztek:
`TestElsoIndulas` (`tests/test_h3_cron_rend.py`).

Új Postgres-táblák (mind `CREATE TABLE IF NOT EXISTS`, a `pgtar.sema` az első használatkor létrehozza; DSN: a meglévő
`BRIDGE_PG_DSN` / tartalékai): `javaslat`, `cron_incidens`, `cron_futas`, `cron_jegyzettomb`, `cron_figyelo`,
`cron_beallitas`, `cron_utem`. Új Railway-változó nem kell.

## 6. API a többi csomagnak

* **Faber (önfejlesztő, első kapu):** `javaslat.javaslat_felvesz(forras="faber", cim=…, leiras=…, terv={"tipus": "faber",
  "hiany": …, "mit_epit": …, "letrafok": "skill"|"eszkoz"|"szolgaltatas"|"mag", "koltseg_usd": …, "repo": …,
  "meres": {"cel", "adat", "netto", "etalon"}}, dedup_kulcs="faber:<…>")`. Elfogadáskor `ELFOGADOK["faber"]` fut; a
  Faber-csomag a sajátját köti be: `javaslat.elfogado_beallit("faber", fv)` (`fv(rekord, ki=…)` → `{ok, uzenet}` vagy
  `{error}`). Tartalékként a jóváhagyott ötlet aláírt kívánságként megy a relayen (`forras="faber_javaslat"`).
* **Tanulókör (használat):** `javaslat_felvesz(forras="hasznalat", …, terv={"tipus": "ugynok", "nev", "feladat",
  "utemezes", "ertesites", "meres": …}, dedup_kulcs="hasznalat:<…>")`.
* **Skill-gépezet:** `tervrajz.skill_forras_beallit(lambda: [(név, SKILL.md szöveg), …])` és
  `javaslat.skill_hasznalat_beallit(lambda név: futásszám)` (a `skill_usage` számlálója). Nélküle a skill-tervrajzból
  nincs javaslat.
* **Bármely modul:** `incidens.riasszon(feladat, hiba, forras=…)` (szóljon-e), `incidens.ures_futas(…)`,
  `incidens.megoldva(feladat)`, `incidens.postaladaba(feladat, szoveg, get_db=…)`, `jegyzettomb.beir/olvas/szakasz`,
  `@figyelo.forras("név")` (figyelő- és előfutó-szkript), `cron_rend.beallit_feladat(recept, idozona=…, pot_perc=…,
  potlas=…, szkript=…, no_agent=…, kontextus_tol=…, figyelo_szkript=…, figyelo_url=…)`.
