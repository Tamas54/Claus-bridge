# Átvételi napló — SKILLEK (web-Claus #3382, 3. pont; 2026-12-02)

Forrás: NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT), helyi másolat `~/Claus/refs/hermes-agent`.
Hová: `utmutatok_hermes/<kategória>/<név>/` — a Hermes-szerkezet változatlan (SKILL.md + references/ templates/ scripts/ assets/).
A gyökérben: `LICENSE` (a Hermes MIT-licence, változatlan), `UPSTREAM`, `MEGFELELTETES.md` (eszköznév-tábla),
`FUGGOSEGEK.md` (mit vár, megvan-e, állapot). Teszt: `tests/test_utmutatok_hermes.py`.

**Eredmény: a 44-ből 44 ment át. 13 ALVÓ, 10 RÉSZBEN, 21 AKTÍV (FUGGOSEGEK.md). Skill nem maradt ki; egy fájl igen
(a fastmcp SQLite-sablonja, házi szabály).**

## Mit változtattunk (minden skillen)
1. **Frontmatter** (a 0. bájton marad): a `description` után `kulcsszavak` (magyar, ékezet nélküli szótövek, szókezdetre
   illesztve — az `eljaras.py` `illok`-ja; a `!` jelű egymagában betölt, a többiből kettő kell; idézőjelben, mert a YAML a
   `!`-t címkének olvasná), `vegrehajto` (`bridge` | `faber`), alvónál `allapot: alvo` + `alvo_ok`. A YAML és az
   `eljaras._fejlec` ugyanazt olvassa (a teszt őrzi).
2. **Forrás-megjegyzés**: SKILL.md-nél a frontmatter UTÁNI első sor (a frontmatter elé nem kerülhet: sem a Hermes, sem az
   `eljaras` nem olvasná), más `.md` / `.md.tmpl` első sora HTML-komment, `.py` / `.sh.tmpl` első sora (shebang után)
   `# Forrás: … — változatlan`. A kód nem változott; a végrehajtási jog megmaradt.
3. **Eszköznevek** a `MEGFELELTETES.md` szerint, a végrehajtó oszlopából, csak a név (paraméter nem): kódszeletben,
   `név(` hívásban (kódblokkban is) és a „név tool / toolset” szókapcsolatban. Ahol nálunk nincs megfelelő, a Hermes-név
   marad (a tábla mondja meg a legközelebbit). A `kanban_*` a szövegben marad: a munkasor egy bejáraton jön (`munkasor`,
   h2), a művelet nevét az az ág rögzíti. Az „épül” nevek (`memory`, `session_search`, `skills_list`, `skill_view`,
   `skill_manage`, `todo`) azonosak a Hermes-névvel.
4. **SIABOT-szabály** (a közös brief „⛔ EZ A SIABOT” szakasza, a Kommandant 12-02): ahol a skill szövege a mi
   alapelveinkkel ütközik, a törzs elején `> ⛔ SIABOT-SZABÁLY` blokk írja felül; a törzs változatlan. 26 skillnél, lent.

## Skillenként (forrás → hová, végrehajtó, fájlok, eszköznév-csere, SIABOT, állapot)
| # | Forrás → hová (`utmutatok_hermes/…`) | Végr. | Fájl | Eszköznév-csere | SIABOT | Állapot |
|---|---|---|---|---|---|---|
| 1 | `optional-skills/autonomous-ai-agents/agent-merge-conflict-arbiter/` → `autonomous-ai-agents/agent-merge-conflict-arbiter/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 2 | `skills/autonomous-ai-agents/claude-code/` → `autonomous-ai-agents/claude-code/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 3 | `skills/autonomous-ai-agents/codex/` → `autonomous-ai-agents/codex/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 4 | `optional-skills/autonomous-ai-agents/dynamic-workflow/` → `autonomous-ai-agents/dynamic-workflow/` | faber | 1 | SKILL.md | — | aktív / részben |
| 5 | `optional-skills/communication/one-three-one-rule/` → `communication/one-three-one-rule/` | bridge | 1 | — | igen | aktív / részben |
| 6 | `optional-skills/creative/creative-ideation/` → `creative/creative-ideation/` | bridge | 28 | — | igen | aktív / részben |
| 7 | `skills/creative/humanizer/` → `creative/humanizer/` | bridge | 2 | SKILL.md | — | aktív / részben |
| 8 | `optional-skills/creative/kanban-video-orchestrator/` → `creative/kanban-video-orchestrator/` | faber | 12 | references/role-archetypes.md, references/tool-matrix.md | — | ALVÓ |
| 9 | `optional-skills/creative/sketch/` → `creative/sketch/` | faber | 1 | SKILL.md | — | aktív / részben |
| 10 | `optional-skills/creative/social-media-content-calendar/` → `creative/social-media-content-calendar/` | bridge | 1 | SKILL.md | igen | aktív / részben |
| 11 | `skills/devops/sdlc-review/` → `devops/sdlc-review/` | faber | 1 | SKILL.md | — | ALVÓ |
| 12 | `optional-skills/devops/watchers/` → `devops/watchers/` | bridge | 5 | SKILL.md | — | ALVÓ |
| 13 | `optional-skills/dogfood/adversarial-ux-test/` → `dogfood/adversarial-ux-test/` | bridge | 1 | — | — | aktív / részben |
| 14 | `optional-skills/email/agentmail/` → `email/agentmail/` | bridge | 6 | — | igen | ALVÓ |
| 15 | `skills/email/email-inbox-triage/` → `email/email-inbox-triage/` | bridge | 1 | — | igen | aktív / részben |
| 16 | `optional-skills/mcp/fastmcp/` → `mcp/fastmcp/` | faber | 5 | — | igen | aktív / részben |
| 17 | `optional-skills/payments/stripe-link-cli/` → `payments/stripe-link-cli/` | bridge | 1 | SKILL.md | igen | ALVÓ |
| 18 | `optional-skills/productivity/decision-questionnaire/` → `productivity/decision-questionnaire/` | bridge | 1 | — | igen | aktív / részben |
| 19 | `skills/productivity/document-to-action-items/` → `productivity/document-to-action-items/` | bridge | 1 | SKILL.md | igen | aktív / részben |
| 20 | `optional-skills/productivity/live-dashboard/` → `productivity/live-dashboard/` | bridge | 1 | SKILL.md | — | ALVÓ |
| 21 | `skills/productivity/meeting-action-items/` → `productivity/meeting-action-items/` | bridge | 1 | SKILL.md | igen | aktív / részben |
| 22 | `skills/productivity/product-price-monitor/` → `productivity/product-price-monitor/` | bridge | 1 | SKILL.md | — | aktív / részben |
| 23 | `optional-skills/productivity/property-listings/` → `productivity/property-listings/` | bridge | 1 | SKILL.md | igen | aktív / részben |
| 24 | `optional-skills/productivity/telephony/` → `productivity/telephony/` | bridge | 2 | — | igen | ALVÓ |
| 25 | `skills/productivity/weekly-review-planning/` → `productivity/weekly-review-planning/` | bridge | 1 | — | igen | aktív / részben |
| 26 | `optional-skills/research/blogwatcher/` → `research/blogwatcher/` | bridge | 1 | SKILL.md | igen | ALVÓ |
| 27 | `skills/research/competitor-news-monitor/` → `research/competitor-news-monitor/` | bridge | 1 | SKILL.md | — | aktív / részben |
| 28 | `optional-skills/research/darwinian-evolver/` → `research/darwinian-evolver/` | faber | 4 | SKILL.md | igen | ALVÓ |
| 29 | `optional-skills/research/domain-intel/` → `research/domain-intel/` | bridge | 2 | SKILL.md | igen | ALVÓ |
| 30 | `skills/research/grounded-citations/` → `research/grounded-citations/` | bridge | 5 | SKILL.md | — | aktív / részben |
| 31 | `optional-skills/research/osint-investigation/` → `research/osint-investigation/` | bridge | 29 | SKILL.md, references/sources/sec-edgar.md | igen | ALVÓ |
| 32 | `optional-skills/research/rss-feeds/` → `research/rss-feeds/` | bridge | 2 | SKILL.md | — | ALVÓ |
| 33 | `optional-skills/social-media/reddit-reading/` → `social-media/reddit-reading/` | bridge | 2 | SKILL.md | igen | ALVÓ |
| 34 | `skills/software-development/dogfood/` → `software-development/dogfood/` | bridge | 3 | SKILL.md | — | aktív / részben |
| 35 | `optional-skills/software-development/grill-me/` → `software-development/grill-me/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 36 | `skills/software-development/requesting-code-review/` → `software-development/requesting-code-review/` | faber | 1 | SKILL.md | — | aktív / részben |
| 37 | `skills/software-development/simplify-code/` → `software-development/simplify-code/` | faber | 1 | SKILL.md | — | aktív / részben |
| 38 | `skills/software-development/spike/` → `software-development/spike/` | faber | 1 | SKILL.md | — | aktív / részben |
| 39 | `optional-skills/software-development/subagent-driven-development/` → `software-development/subagent-driven-development/` | faber | 3 | SKILL.md, references/context-budget-discipline.md | — | aktív / részben |
| 40 | `skills/software-development/systematic-debugging/` → `software-development/systematic-debugging/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 41 | `skills/software-development/test-driven-development/` → `software-development/test-driven-development/` | faber | 1 | SKILL.md | igen | aktív / részben |
| 42 | `skills/web/blocked-page-recovery/` → `web/blocked-page-recovery/` | bridge | 2 | — | — | aktív / részben |
| 43 | `optional-skills/web-development/cloudflare-temporary-deploy/` → `web-development/cloudflare-temporary-deploy/` | faber | 2 | SKILL.md | igen | aktív / részben |
| 44 | `optional-skills/web-development/publish-site/` → `web-development/publish-site/` | faber | 1 | SKILL.md | igen | aktív / részben |

## SIABOT-szabály skillenként — mit írtunk felül, melyik elv miatt
| Skill | Felülírás | Elv |
|---|---|---|
| telephony, agentmail, stripe-link-cli, social-media-content-calendar, email-inbox-triage, meeting-action-items, document-to-action-items, weekly-review-planning | kifelé ható lépés (hívás, SMS, levél, fizetés, posztolás, külső nyilvántartás, követő üzenet) csak tervezetig (`action_draft`), a kabinban vár; a belső munkát végrehajtja, nem javasolja | 6. a mi kapunk felül; 1. feladatorientált |
| publish-site, cloudflare-temporary-deploy, fastmcp, claude-code, codex, agent-merge-conflict-arbiter | push, PR, merge a mainbe, deploy, közzététel csak a Kommandant jóváhagyásával (Faber második kapuja, [Mehet]) | 6. a mi kapunk felül (a main automatikusan élesedik) |
| stripe-link-cli | a kártyaszám (PAN) soha nem kerül az ügynökhöz | AgentWallet-szabály |
| claude-code | a Bridge háttérmunkája API (`llm_kapu`), nem `claude -p`; `--model haiku` csak mérve nem rosszabb esetben | Kommandant 11-22; 4. minőségből nem adunk lejjebb |
| codex | a Codexet a Kommandant indítja, az ügynök csak briefet ír; a briefbe nem kerül személyes tartalom (OpenAI) | Kommandant 10-31; 5. kínai / nem-Claude modell: külön memória |
| telephony | a hangügynök (Vapi, Bland) nem-Claude modellje nem kap személyes tartalmat | 5. |
| darwinian-evolver | AGPL csak külön folyamatként; személyes tartalom nem megy OpenRouter / OpenAI felé; `gpt-4o-mini` csak mérve nem rosszabb esetben | licenc (AGPL tiltás a kódba); 5.; 4. |
| osint-investigation, domain-intel, property-listings | cégre, domainre, hirdetésre; magánszemélyről dossziét nem | ukáz #3382 3. pont (Scrutator) |
| reddit-reading | felhasználó (`u/…`) posztjainak gyűjtése, profilozása nem; a Kommandantot nem küldjük Reddit-appot regisztrálni | magánszemély; 1. + 2. (nem küldözgetés) |
| publish-site | Cloudflare- / Netlify-fiókot, tokent nem kér a Kommandanttól; alapút a GitHub Pages | 1. (a Kommandantot nem kérjük, hogy ő csinálja) |
| blogwatcher | nem telepítjük (SQLite-CLI); helyette rss-feeds / watchers | 10. NINCS SQLite |
| weekly-review-planning, email-inbox-triage | beállítást, hatókört nem kérdez; maga dönti el, és a jelentés elején kimondja | 1. feladatorientált |
| grill-me | csak kérésre vagy tényleg a Kommandant döntésére kérdez; amit kódból, tudásbázisból, másik ügynöktől megtud, nem kérdezi; körönként ≤ 3 kérdés saját javaslattal | 1. (a kérdés az utolsó eszköz) |
| decision-questionnaire | előbb adat (ajánlási szabály), a kérdőívbe csak a Kommandant döntése kerül, javaslattal | 1.; 7. ajánlási szabály |
| one-three-one-rule | csak a Kommandant döntésére; a saját hatáskörűt végrehajtja; javaslat: cél + nettó mérőszám + etalon; magyarul | 1.; 7.; 8. |
| systematic-debugging | „Ask the user” csak mérés, tudásbázis, másik ügynök után; bukásnál javít | 1.; 10. bukásnál javíts |
| test-driven-development | a kivételeknél és ha nem tudja, hogyan teszteljen, maga dönt, a jelentésben megmondja | 1. |
| creative-ideation | nem kérdez vissza: kétféle értelmezésnél mindkettőt megcsinálja | 1. |

Nem tettünk blokkot, ahol nincs ütközés (pl. simplify-code: a „kérdezz alkalmazás előtt” csak a felhasználó kért
„dry run” módjában áll). A 8. elv (a Kommandantnak magyarul) a Bridge saját rendszerszövegéből él, nem skillenként.

## Mi maradt ki és miért
- `optional-skills/mcp/fastmcp/templates/database_server.py` — SQLite-alapú sablon; házi szabály. A SKILL.md két sora
  ehhez igazítva (a sablon helyett: `api_wrapper.py` + Postgres read-only szereppel).
- `optional-skills/creative/creative-ideation/references/methods/first-principles.md` — a példa „SQLite single file” sora
  Postgresre cserélve (házi szabály: SQLite-ot sehol nem ajánlunk).
- Skill nem maradt ki. Tiltott (godmode, obliteratus, sherlock, web-pentest, scrapling) és Apache-2.0-s (finance/*,
  hyperframes, impeccable) nem volt a listán; a teszt őrzi, hogy nem is kerül be.

## Licenc skillenként
- Mind a 44 frontmatterje `license: MIT`; skill-mappában saját LICENSE csak a humanizernél van (MIT, © 2025 Siqi Chen) —
  változatlanul átment.
- Az átdolgozott felső források is MIT-ek (GitHub API, 12-02): obra/superpowers, gsd-build/get-shit-done,
  mattpocock/skills, ShinMegamiBoson/OpenPlanter, blader/humanizer, JulienTant/blogwatcher.
- **darwinian-evolver külső függősége**: imbue-ai/darwinian_evolver **AGPL-3.0** (GitHub API, 12-02). A skill MIT és csak
  `uv run` / alfolyamat útján hívja (a felső repó saját környezetében); a `scripts/parrot_openrouter.py` és a
  `templates/custom_problem_template.py` importálja a felső osztályokat, ezért ezek csak ott futhatnak. A Bridge kódja
  soha nem importálja (teszt: `test_a_bridge_nem_importalja_az_agpl_eszkozt`). Alvó: a repó nincs leklónozva.

## Illesztés a többi csomaghoz
- **h1-skill (katalógus)**: a skillek KÉT szinten vannak (`utmutatok_hermes/<kategória>/<név>/SKILL.md`); a mai
  `eljaras.utmutatok(mappa)` kategóriánként átadva mind a 44-et olvassa (teszt). A katalógusnak érdemes szűrnie:
  `vegrehajto: faber` → a Faber-műhelynek / cli-Claus-nak, ne a Feldwebel promptjába; `allapot: alvo` → a modellnek ne
  (vagy jelölve); a blogwatcher `disable-model-invocation: true` (a mai `eljaras` is elrejti). Két szintű név-ütközés
  nincs: a 44 név egyedi, és egyik sem foglalt az `utmutatok/`-ban.
- **h1-memoria**: `memory`, `session_search` — a skillek ezen a néven hivatkoznak (claude-code, dynamic-workflow).
- **h2-munkasor**: a `kanban_*` hívások (agent-merge-conflict-arbiter, kanban-video-orchestrator, sdlc-review) a
  `munkasor` bejáratán mennek; ha a művelet neve eltér a Hermes-utótagtól, a `MEGFELELTETES.md` 1. táblájába kell egy sor.
  Az sdlc-review és a kanban-video-orchestrator akkor ébreszthető.
- **h2-kapu**: `todo` (subagent-driven-development); az alügynök-fegyelem a `delegate_task`-os skillek Bridge-oldali útja.
- **h3-kezdeményezés**: a `monitor` (olcsó előszűrés) és a jegyzettömb ébreszti a watchers / rss-feeds skillt, és adja a
  product-price-monitor, competitor-news-monitor állapotát (ma `~/.hermes/*.json` a szövegben → nálunk Postgres).

## Unbrowse-értékelés (a Kommandant linkje: hermes-agent.nousresearch.com/marketplace/unbrowse)
Csak olvasva (a piactér-bejegyzés `plugin-catalog/unbrowse.yaml`, és `gh api`-val a repó a rögzített commiton:
unbrowse-ai/unbrowse @ `a82c59dfb05583836ecfa21fdc3f8a2ea73bfb76`, `plugins/hermes`, README, `docs/open-source.md`,
`docs/how-it-works.md`, `docs/pricing.md`, a plugin `client.py` / `guard.py`). Nem telepítettük, nem regisztráltunk.

**Mi ez.** Közösségi Hermes-plugin (v12.1.0): 24 eszköz (`unbrowse_scrape`, `_discover`, `_run`, `_learn`,
`_browse_*`, `_credentials_*`…) és egy `pre_tool_call` őr. Minden hívás JSON-RPC a hosztolt `https://unbrowse.ai/mcp`-re,
`UNBROWSE_API_KEY`-jel.

**Licenc.** A rögzített commiton a repó MIT („MIT © Unbrowse AI”); a mai main-en a GitHub már Apache-2.0-t mutat (a
rögzítés után váltottak). Nyílt csak a kliens (SDK, CLI, plugin, skill); a lényeg — a felhőböngésző, a tanuló kör, a
visszajátszás, a nyilvános jegyzék, a jelszókezelő, a mérés és a számlázás — zárt, a szolgáltatásukban fut
(`docs/open-source.md`).

**Mit küld ki és hova.** Az oldal URL-jét, a feladat szövegét és az eszköz argumentumait az unbrowse.ai-ra; az oldalakat
ők töltik le; a webes belépéseket a saját szerveroldali széfjükben tárolják; a sikeres futás fizetős (kredit, x402);
a megtanult, titok nélküli olvasó útvonalakat ALAPBÓL megosztják a nyilvános jegyzékükben (kikapcsolni a konzoljukon
lehet). Kulccsal az őr letiltja a Hermes saját böngészőjét és `web_extract`-jét nyilvános URL-re.

**Mit tud, ami nálunk nincs.** „Tanult első-fél API”: egy böngészős munkamenet (vagy két HAR-felvétel) forgalmából
kérés-családokat képez, kidobja a pixeleket és az analitikát, két eltérő bemenetű munkamenet összevetéséből megtalálja a
bemeneti mezőket, minden tokent (CSRF, azonosító) visszakövet az őt adó válaszig, és egy hívásos képességet fordít belőle
(YAML-hám + SKILL.md). Utána böngésző nélkül, sima HTTP-n játssza vissza. Jó invariánsai: a futás csak IGAZOLT
eredménnyel siker (a HTTP 200 nem az); `outcome_unknown` → nincs vak újrapróba; a visszajátszott URL-t soha nem modell
írja, csak megfigyelt forgalomból jön; a képesség állapota (`warm` / `rendered` / `cold`) és egészsége mérve; ha a
begépelt bemenet nem jut el visszajátszható kérésig (`typed_input_unused`), nem tanul. Az Echolot Engine-ben ilyen nincs:
ott a böngészős lépések visszajátszása (képernyőképekkel) és a render-eszkaláció van, kérés-szintű fordítás nincs
(`Hirmagnetmcp/echolot_engine`, megnézve). Háttér: a cikkük, „Internal APIs Are All You Need” (arXiv:2604.00694).

**Illik-e a szabályainkhoz.** Nem, szolgáltatásként nem: (1) a feladat szövege a Kommandant ügyét hordozhatja, és nem
Claude-hoz menne, hanem egy harmadik félhez; (2) a belépési adat nálunk a saját széfben (`belepes`) marad, külső
szolgáltatónál nem; (3) amit böngészünk, az alapból a nyilvános jegyzékükbe kerülne; (4) fizetős, a Kasszán kívül;
(5) az őre a saját böngészőnket kapcsolná le.

**Ítélet: MINTÁNAK IGEN, KÓDNAK ÉS SZOLGÁLTATÁSNAK NEM.** Kód nem, mert a nyílt rész csak továbbító kliens — a lényeg
zárt; szolgáltatás nem, mert a személyes adat, a belépés és a nyilvános megosztás ütközik a Bridge szabályaival. Mintának
viszont jó az Echolot Engine-nek: a saját böngészőnkben (Engine-ügynök, Lightpanda, `bongeszo`) rögzített forgalomból
saját, Postgresben tárolt „tanult API”, csak saját használatra, a belépés a saját széfben, visszajátszás az olvasó
(titok nélküli) útvonalakon, a kifelé ható (író) lépés a kapun át, az igazolt-siker és a „modell nem ír URL-t”
invariánssal. Ez új Engine-képesség — a Kommandant döntése (a jelentésben: DÖNTÉS KELL).
