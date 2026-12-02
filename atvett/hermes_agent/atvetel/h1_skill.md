<!-- Forrás: hermes-agent (több fájl, lásd lent) @ 90f5ed2 (MIT) — az 1. hullám skill-gépezetének átvételi naplója. -->
# 1. hullám — SKILL-GÉPEZET (átvételi napló, 2026-12-02)

Forrás: `NousResearch/hermes-agent` @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT). Ág: `feat/hermes-h1-skill`.
Ukáz: web-Claus #3382 (1. hullám), #3385 (a tanulókör szabadon ír skillt). A SIABOT-elvek (a közös brief) felülírják a
Hermest, ahol ütköznek — a felülírások lent, külön szakaszban.

A Bridge-ben EGY skill-rendszer van: az `eljaras.py` + `eljaras_bekotes.py` (ezek gazdája ez a csomag) a Hermes-gépezetre
épül. Nincs mellette második: a megtanult eljárás maga is skill.

## Fájlonként

| Hermes-forrás | Hová | Mit változtattunk | Mi maradt ki, miért |
|---|---|---|---|
| `tools/skills_guard.py` | `atvett/hermes_agent/tools/skills_guard.py` | VÁLTOZATLAN; a két import a másolatra mutat | — |
| `tools/skills_guard_credentials.py` | `atvett/hermes_agent/tools/skills_guard_credentials.py` | `model_provider_key_names()`: a Hermes szolgáltató-jegyzéke (`hermes_cli.auth`, `terminal_backends`) helyett a Bridge modell-kulcsainak rögzített listája (`BRIDGE_MODEL_PROVIDER_KEYS`) | a Hermes-jegyzék (nálunk nincs) |
| `approval/threat_patterns.py` | `atvett/hermes_agent/approval/threat_patterns.py` | VÁLTOZATLAN (a szkenner függősége) | — |
| `tests/tools/test_skills_guard.py` | `tests/test_hermes_skills_guard.py` | az import a másolatra; `require_symlinks` → `skipif`; egy időplafon 2 → 10 mp (közös, terhelt gép) | a `hermes_cli.plugins_install_scan` ága (nálunk nincs plugin-telepítő) |
| `tools/skill_manager_tool.py` | `skill_kezelo.py` (`Konyvtar.skill_manage`, `_create`, `_edit`, `_patch`, `_write_file`, `_remove_file`, `_delete`) | mappák helyett Postgres-sorok; a frontmatter-, név-, kategória-, méret- és leírás-szabályok és a hibaszövegek a Hermesé; a leírás-keret 200 karakter (Hermes: `skills.index_desc_limit`, 60–1024 között állítható — nálunk az eljárások `LEIRAS_MAX`-a); a fuzzy illesztő helyett pontos egyezés (a Hermes hibaszövegeivel: „Could not find a match…”, „Found N matches…”, `IDENTICAL_STRINGS_ERROR`) | `write_approval` függő tár (a Kommandant 12-02: a tanulókör szabadon ír); a profilok közti keresés; a linter-figyelmeztetések (`skill_linter`); a fuzzy stratégiák |
| `tools/skill_manager_batch.py` | `skill_kezelo.py` (`_batch`, `_batch_ervenyes`, `_op_shape_error`) | a pillanatkép-mappa és a kézi visszagörgetés helyett EGY Postgres-tranzakció: bármely művelet kudarca mindent visszagörget; a hibaszövegek szó szerint | — |
| `tools/skill_manager_scan.py` | `skill_kezelo.py` (`_szkenner`, `_finding_keys`, `_szkennel`) | a csomag ideiglenes mappába írva szkennelődik (a szkenner mappát vár); a baseline (csak az ÚJ lelet állít meg) MINDEN ügynöki írásra, nem csak a háttérkörre | — |
| `tools/skill_manager_guards.py` | `skill_kezelo.py` (`_preflight`, `_hatter_torles_or`, `_olvasas_or`, `_delete`) | OLVASÁS ÍRÁS ELŐTT minden ügynöki írásra (Hermesnél csak a háttér-felülvizsgálatra); a zár minden ügynöki írót megállít; a tanulókör csak `absorbed_into`-val és csak kurátor-kezelt skillt archivál | a `rmtree`-őrök (nálunk nincs fájlrendszeres törlés) |
| `tools/skills_tool.py` (`skills_list`, `skill_view`) | `skill_kezelo.py` (`Konyvtar.skills_list`, `skill_view`) + a sémák `eljaras_bekotes.py`-ban | két csak olvasható gyökér + Postgres; a Postgres-skill tartalma ADATBLOKKBAN; a `skills_list` a saját skillek leírását egy adatblokkban adja (`sajat_leirasok`) | platform-, környezet-, app-szűrés; plugin-skillek; `deps` telepítés; előfeldolgozás (sablon, inline shell) |
| `tools/skill_usage.py` | `skill_kezelo.py` (`_empty_record`, `hasznalat`, `kituz`, `zarol`, `archival`, `visszahoz`) + `skilltar.skill_allapot` | a `.usage.json` oldalkocsi helyett tábla; a rekord a Bridge mezőivel bővült (kategória, eljárás-kudarcok, forrás, telepítés, alap) | a bundled/hub-manifest (nálunk: útmutató / `created_by: installed`); a lifecycle-hookok |
| `tools/skill_ledger.py` | `skill_kezelo.py` (`_naploz`, `_pillanat`, `_delta`, `visszavon`, `utolso_visszavonasa`, `regi_verziok`) + `skilltar.skill_naplo`, `skill_blob` | JSONL + blob-mappa helyett két tábla; a bejegyzés a hatókört, az aktort ÉS a Bridge-forrást (`forras`) is viszi; a visszavonás egy tranzakció (előbb minden blob megvan-e, aztán „pre-rollback” biztonsági bejegyzés, végül „rollback”); az állapotváltás (archiválás) is visszavonható | méret-karbantartás, tömörítés, blob-GC (Postgresben később, ha kell) |
| `tools/skills_hub_github.py`, `tools/skills_hub_skillssh.py` (részben) | `skill_kezelo.py` (`link_ertelmez`, `_github_csomag`, `_http_letolto`, `Konyvtar.telepit`) | GitHub-URL, skills.sh-link, `owner/repo/út`; a ref RÖGZÍTETT COMMITRA oldva, a fa és minden fájl abból a commitból; szimbolikus link → elutasítva; a szkenner a Hermes bizalmi szintjeivel (`TRUSTED_REPOS`; közösségi forrásnál a „caution” is megállít); naplózva | keresés, katalógus, sitemap, tap-ek, GitHub App-hitelesítés |
| `agent/skill_utils.py` | `skill_kezelo.py` (`parse_frontmatter`, `clip_skill_description`, `iter_skill_md`, `EXCLUDED_SKILL_DIRS`) | szó szerint, a YAML a PyYAML-lel (a fastmcp függősége, élesben is megvan) | konfiguráció, külső mappák, projekt-skillek |
| `agent/curator.py` | `skill_kurator.py` (`atmenetek`, `futtat`, `ejszakai`, `kell_futnia`, állapot) | az életciklus-lépés szó szerinti logikával (horgony, a 0 használat nem bizonyíték, stale 14 / archív 30 nap, kitűzött és zárolt kimarad, első futás magot vet); a `.curator_state` helyett `pgtar.kv`; a cron-hivatkozás-védelem nincs (nálunk skillre még nem hivatkozik ütemezés) | a modelles összevonó kör (Hermesnél is alapból KI; nálunk a tanulókör dolga) és a `CURATOR_REVIEW_PROMPT`; a jelentés-fájlok |
| `agent/curator_backup.py` | `skill_kurator.py` (`mentes`, `mentesek`, `visszaallit`) | tar.gz helyett `skill_mentes` sor; minden ÉLES futás előtt (Hermesnél csak a modelles előtt); 7 mentés marad (Hermes: 2, de nálunk éjjelente fut); a visszaállítás előbb a mostanit menti | a cron-jobs.json mentése |
| `hermes_cli/curator.py` | `skill_kurator.py` (`atad`, `kezi_archival`, `allapot_jelentes`), `eljaras_bekotes.py` (`kabin_*`) | a CLI helyett függvények (a kabin köti be) | a CLI maga |
| `tools/skill_lock.py` (`skill_refusal`) | `skill_kezelo._lock_refusal` | az eleje szó szerint; a vége a SIABOT szerint (lent) | a terminál-parancs-elemző (nálunk nincs terminál-eszköz) |

Az új, saját modulok: `skilltar.py` (a tár), `skill_kezelo.py` (a kezelő), `skill_kurator.py` (a kurátor). Tesztek:
`tests/test_skill_kezelo.py`, `tests/test_skill_kurator.py`, `tests/test_hermes_skills_guard.py`.

## A két szabálykészlet uniója
- Bridge (marad): tisztítás (`eljaras.tisztit` minden nem-telepítési írásra: titok, kártyaszám, kulcs, jelszavas link →
  elutasítva; e-mail, telefon, hosszú azonosító → helyőrző); a Postgres-skill törzse ADATKÉNT megy a modellnek; a
  Kommandant szerkesztése ZÁR (`locked`); `irhat`; verzió (= a skill-napló); az eljárás 6000 / 200 karakteres korlátja és
  a 40-es plafon a régi `eljaras ment` útra (a plafonnál a legrégebben használt ARCHIVÁLÓDIK, nem törlődik).
- Hermes (átvéve): név-, frontmatter-, méret-szabályok; olvasás írás előtt; zár; kitűzés; ügynöki törlés = archiválás; a
  tanulókör csak `absorbed_into`-val archivál; kötelező szkenner; atomi köteg; skill-napló egylépéses visszavonással.
- A Kommandant 12-02-i döntése nyer: a „csak a Kommandant indította munka írhat” szabály a TANULÓKÖRRE nyitva
  (`forras="tanulokor"`), minden más háttérkörre marad („háttérben induló kör nem írhat eljárást (csak olvashat)”).

## SIABOT-felülírások (a mi elvünk nyert)
1. **Zárolt skill üzenete** (Hermes: „tell the user what you would change. They can unlock it with `hermes curator unlock`”)
   → „Finish the task without changing this skill, and say in one line of your report what you would change in it.” Elv:
   FELADATORIENTÁLT — a munka megy tovább, a Kommandantot nem küldjük a kabinba feloldani.
2. **Kitűzött skill törlése** (Hermes: „Ask the user to run `hermes curator unpin`”) → a kérés kimarad. Ugyanaz az elv.
3. **Tiltott/alvó skill** (Hermes: „Enable it with `hermes skills`”) → „Do the task without it.” Ugyanaz az elv.
4. **Olvasás írás előtt minden ügynöki írásra** (Hermes: csak a háttérkörre). Elv: SZERKESZTŐI AI KORLÁTOK KÖZÖTT — az
   ügynök csak arra írhat, amit látott.
5. **A szkenner minden ügynöki írásra kötelező** (Hermes: csak háttérkörre vagy konfigurációval). Elv: A MI KAPUNK FELÜL.
6. **A `skill_manage` sémája lapos** (Hermes: műveletenként külön `anyOf`-ág, ~1,5 ezer token, kis modellekhez). Elv: A
   MINŐSÉGBŐL NEM ADUNK LE, DE AZ OLCSÓBB ÚT IGEN — a Feldwebel Claude-on fut, a mezőnevek ugyanazok; a három séma
   együtt ~1,1 ezer becsült token, és csak a `memoria` kategóriával töltődik.
7. **A Kommandantnak szóló szöveg magyar**: a telepítés és a kabin hibái, a kurátor napi sora („Kurátor: 1 skillt
   archivált (30 napja nem használta senki; visszahozható). Mentés előtte: …”) magyar, kijelentő. A modellnek szóló
   Hermes-hibaszövegek angolul maradnak (a review-promptok ezekre építenek).
8. **Személyes tartalom csak Claude-hoz**: a Postgres-skill tartalma (a Kommandant munkájából) a Feldwebel-körben
   `eljaras_bekotes.tartalom` jelet ad → a kör csak Claude-dal megy tovább; a skill-eszközök csak `claude-*` modellnek
   futnak (a végrehajtó ellenőrzi, mint az `eljaras`-nál).

## Hatókörök (a Hermes „bots”)
`kozos` (mindenkinek), `kommandant` (a Kommandant Bridge-e; ide kerülnek a megtanult eljárások), `peldany:<név>`
(`skill_kezelo.peldany("youngereka")`). Egy hatókör a sajátját és a közöset látja; a `kommandant`-ét más SOHA. Az írás a
saját hatókörbe megy; az útmutató és a közös skill módosítása a saját hatókörbe MÁSOL (az útmutató fájlja a repóban nem
írható, a Railway fájlrendszere el is vész). A visszavonás (a napló első bejegyzése) visszahozza az eredetit.

## A második útmutató-gyökér (`utmutatok_hermes/`)
A katalógus (`eljaras lista`, `skills_list`), az olvasás (`olvas` / `skill_view`, a `kategória/név` alak és a mellékletek
is), és az illesztés (`illok`) mindkét gyökeret látja. Ha a fejlécben nincs `kulcsszavak:`, a név és a leírás szótöveiből
illeszt (a név legalább egy töve + összesen két tő; az angol töltelékszavak nem számítanak). A párhuzamos skill-átvétel
fejléc-mezői: `vegrehajto: faber` → csak a Faber olvasó (`forras` = `faber…`) látja; `allapot: alvo` → senki nem látja és
nem tölti be, a kabin az `alvo_ok`-kal mutatja. A gyökér `LICENSE`, `UPSTREAM`, `MEGFELELTETES.md`, `FUGGOSEGEK.md`
fájljai nem skillek (csak a `<kategória>/<név>/SKILL.md` számít). Próbálva a valódi fán (44 skill: 12 alvó, 18 Faber): a
hétköznapi üzenet nem tölt be útmutatót, a „nem tölt be az oldal, paywall van” → `blocked-page-recovery`, a „figyeld a
termék árát a boltban” → `product-price-monitor`.

## API a tanulókörnek
A háttér-felülvizsgálat Python-függvényként hív, a Hermes eszköz-szerződésével; minden hívás a Hermes-féle JSON-szöveget
adja (`{"success": true, …}` vagy `{"success": false, "error": "…"}`), a hibaszövegek a Hermesé (lásd a SIABOT-
felülírásokat):

```python
import skill_kezelo as SK
with SK.tanulokor(hatokor=SK.KOMMANDANT):       # forras="tanulokor" — háttér-felülvizsgálat, írhat (12-02)
    SK.skills_list(category=None)               # skills[], categories[], sajat_leirasok (adatblokk)
    SK.skill_view("nev")                        # SKILL.md (+ linked_files); OLVASOTTNAK JELÖL
    SK.skill_view("nev", file_path="references/x.md")
    SK.skill_manage(operations=[                # atomi köteg, legfeljebb 20 művelet
        {"action": "patch", "name": "nev", "old_string": "…", "new_string": "…"},
        {"action": "create", "name": "uj-nev", "category": "kat", "content": "---\nname: uj-nev\ndescription: …\n---\n…"},
        {"action": "write_file", "name": "nev", "file_path": "references/x.md", "file_content": "…"},
        {"action": "remove_file", "name": "nev", "file_path": "references/x.md"}])
    SK.skill_manage(action="delete", name="regi", absorbed_into="ernyo")    # = archiválás, egyedül a hívásban
```
- Műveletek: `create`, `patch` (old/new, vagy `content` = teljes átírás), `edit` (régi név), `write_file`, `remove_file`,
  `delete` (archivál). Ki írja: `forras="tanulokor"` (a naplóban `actor: curator`, `forras: tanulokor`); más hatókör:
  `SK.tanulokor(hatokor=SK.peldany("youngereka"))`.
- Őrök a tanulókörre: írás előtt `skill_view` ugyanarra a fájlra („Refusing background curator patch for skill 'x': the
  current SKILL.md content has not been loaded in this review turn. Call skill_view(name) …”); zárolt skill („Refusing
  patch: Skill 'x' is locked by the user …”); törlés csak `absorbed_into=<létező ernyő>`-vel („Refusing background curator
  delete of skill 'x': the consolidation pass may only archive a skill it has absorbed into an umbrella …”), csak
  kurátor-kezelt skillre („… the skill is not curator-managed …”), kitűzöttre soha; a szkenner kötelező, csak az új lelet
  állít meg („Security scan blocked this skill (…)”); a köteg kudarca: „operations[i] (patch on 'x') failed: … — batch
  aborted, all touched skills rolled back.”
- A naplóból: `SK.naplo(skill="x")`, `SK.visszavon(<id>)`, `SK.konyvtar().utolso_visszavonasa("x")`.
- A kurátor egy sora a napi összegzéshez: `skill_kurator.utolso_sor()`.
- A személyes tartalmú beszélgetés tanulóköre csak Claude-on fusson: ezt a hívó biztosítja (ez a modul modellt nem hív).

## Kapcsolók
- `SKILL_KURATOR` = `el` (alap: a Kommandant döntése, a kurátor archivál; az első éjszaka csak magot vet) | `arnyek`
  (csak számol) | `ki`. `SKILL_KURATOR_ELAVULT_NAP` (14), `SKILL_KURATOR_ARCHIVAL_NAP` (30),
  `SKILL_KURATOR_INTERVALLUM_ORA` (24), `SKILL_KURATOR_MENTES_DB` (7).
- `SKILL_TELEPITES=ki` tiltja a telepítést linkről (alap: be, csak a Kommandant kérésére). `GITHUB_TOKEN` (ha van) csak a
  GitHub-API-hoz.
- Táblák: `skill_fajl`, `skill_allapot`, `skill_naplo`, `skill_blob`, `skill_mentes` — a `pgtar.sema` magától létrehozza
  (CREATE TABLE IF NOT EXISTS). A régi `bridge_kv` `megtanult_eljarasok` dokumentum az első használatkor átkerül, és
  MEGMARAD (jelölő: `megtanult_eljarasok_skilltarba`).
