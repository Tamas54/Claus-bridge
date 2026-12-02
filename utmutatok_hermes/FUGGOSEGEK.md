# Függőségek: mit vár a 44 skill, és megvan-e nálunk

Mérve 2026-12-02-én: a Bridge `requirements.txt`-je és Railway-konténere (Python, Node nélkül; a Bridge-ügynöknek nincs
parancssora, a homokozó `python_futtatas` csak Python, hálózat alapból nélkül: `GEP_HALOZAT` KI), a gép (`command -v`,
a belépések megléte — kulcsot nem olvastunk ki), a meglévő integrációk és a memóriajegyzetek (`hub_eszkozok`,
`hub_egyeb_projektek`, `agentmail_inbox`, `agentwallet_state`). **Semmit nem telepítettünk, kulcsot nem vettünk.**

A gépen MEGVAN: `claude` 2.1.334 (OAuth-belépés), `codex` 0.172.0 (`~/.codex/auth.json`), `gh` (bejelentkezve), `git`,
`node` v18.19.1 (+ Node 22 a `~/.local/opt/node22`-ben), `npm` / `npx`, `uv`, `docker`, `ffmpeg` / `ffprobe`, `yt-dlp`,
`dig`, `tmux`, `eslint`, Chrome / Chromium, `fastmcp` 3.2.4, Python 3.12. NINCS: `go`, `wrangler` (npx-szel hívható),
`netlify`, `link-cli`, `agentmail` CLI, `blogwatcher-cli`, `whois`, `sox`, `whisper`, `ruff`, `mypy`, `tsc`, `cloudflared`.
Kulcs, ami NINCS: OpenRouter, ElevenLabs, Jina, Reddit-app, Twilio (ismert fiók nincs), CourtListener, OpenCorporates,
Senate LDA, Cloudflare-token, Stripe Link-fiók; a Bridge-ben AgentMail-kulcs sincs (a gépen egy inbox-scope-os van).

**Állapot:** AKTÍV = a fő útja megy nálunk · RÉSZBEN = megy, egy része hiányzik (a megjegyzés mondja, mi) · ALVÓ = a fő
útja hiányzó programot, fiókot vagy kulcsot vár; a fejlécében `allapot: alvo` + `alvo_ok:` (a katalógus ebből tudja).
Az ALVÓ skillt ébreszteni a Kommandant döntése (telepítés, fiók, kulcs).

| # | Skill | Végrehajtó | Mit vár | Nálunk | Állapot |
|---|---|---|---|---|---|
| 1 | dynamic-workflow | faber | alügynök-eszköz (`delegate_task` → `Agent`), programozott eszközhívás (`execute_code`) | cli-Claus: `Agent` van; a Faber-műhely listáján nincs; `execute_code`-megfelelő nincs | RÉSZBEN (cli-Claus) |
| 2 | agent-merge-conflict-arbiter | faber | git, `Agent`, munkasor (opcionális) | git van; a Faber-műhelyben a `git merge` tiltva → a merge-et a cli-Claus futtatja; munkasor kész (h2, egyesítve 12-02) | RÉSZBEN |
| 3 | subagent-driven-development | faber | `Agent`, `TodoWrite` | cli-Claus: van; Faber-műhely: egy ügynökkel, sorban | AKTÍV |
| 4 | darwinian-evolver | faber | imbue-ai/darwinian_evolver (git clone + `uv sync`, **AGPL-3.0**, csak külön folyamatként), Python ≥ 3.11, `OPENROUTER_API_KEY` vagy `ANTHROPIC_API_KEY` vagy `OPENAI_API_KEY`, `openai` + `jinja2` (`uv run --with`) | uv, git van; a felső repó nincs leklónozva; OpenRouter-kulcs nincs; OpenAI-kulcs a gép `.env`-jében, Anthropic a Railway-en | ALVÓ |
| 5 | sdlc-review | faber | munkasor (Hermes kanban), git, a projekt tesztjei | a munkasor kész (h2, egyesítve 12-02); a Faber még nem húz belőle (`MUNKASOR_FABER=ki`) | ALVÓ |
| 6 | kanban-video-orchestrator | faber | `hermes` CLI (kanban, profile, dashboard), `ruamel.yaml==0.18.17`, ElevenLabs- és OpenRouter-kulcs, ffmpeg / ffprobe, Whisper, sox (opcionális), a szerepek Hermes-skilljei (comfyui, manim-video…) | ffmpeg / ffprobe van; a többi nincs; munkasor épül | ALVÓ |
| 7 | simplify-code | faber | git, `Agent` (négy párhuzamos átnéző) | git van; `Agent` a cli-Claus-nál; a Faber-műhelyben sorban | AKTÍV |
| 8 | spike | faber | `Bash`, `Write`, `WebSearch` / `WebFetch` | Faber-műhely: `Bash`, `Write`; web csak a cli-Claus-nál | AKTÍV |
| 9 | systematic-debugging | faber | `Read`, `Grep`, `Bash`, (`WebSearch`) | van | AKTÍV |
| 10 | test-driven-development | faber | tesztfuttató (pytest) | pytest a Bridge venv-jében | AKTÍV |
| 11 | requesting-code-review | faber | git, `Agent`; opcionális: ruff, mypy, eslint, tsc (npx) | git, eslint, npx van; ruff, mypy, tsc nincs (a lépés `which`-csel kimarad) | AKTÍV |
| 12 | dogfood | bridge | böngésző (CDP, Python-segédek), képelemzés, kimeneti mappa (`screenshots/`, `report.md`) | `bongeszo` + `analyze_upload`; fájlt nem ír → a jelentés a válaszban vagy a `studio`-ban | RÉSZBEN |
| 13 | adversarial-ux-test | bridge | az alkalmazás elérése | `bongeszo`, `web_fetch` | AKTÍV |
| 14 | grill-me | faber | kódbázis olvasása (`Read` / `Grep` / `Bash`), `Agent` (opcionális) | van | AKTÍV |
| 15 | claude-code | faber | Claude Code CLI, belépés (OAuth vagy `ANTHROPIC_API_KEY`), tmux | `claude` 2.1.334 OAuth-tal, tmux van | AKTÍV — a Bridge háttérmunkája NEM `claude -p` |
| 16 | codex | faber | Codex CLI, OpenAI-belépés (`~/.codex/auth.json` vagy `OPENAI_API_KEY`) | `codex` 0.172.0 + auth.json van | AKTÍV — csak brief: a Codexet a Kommandant indítja |
| 17 | weekly-review-planning | bridge | naptár, feladatkezelő, jegyzetek, levél | `calendar_poll`, `list_tasks`, `sajat_adat`, `gmail_search`; írás csak javaslatként | AKTÍV |
| 18 | document-to-action-items | bridge | fájl- és PDF-olvasás, OCR, cél-nyilvántartás | `helyi_fajl`, melléklet, `studio` (`digitize`, OCR); javaslat: `action_drafts`, `create_task` | AKTÍV |
| 19 | meeting-action-items | bridge | jegyzet vagy átirat, feladatkezelő | `helyi_fajl`, `ful` (felvétel átirata), `create_task`, `draft_reply` | AKTÍV |
| 20 | email-inbox-triage | bridge | levelezés (keresés, teljes szál, elküldöttek), címkézés / archiválás | `gmail_search`, `gmail_poll`, `read_gmail_attachment`, `draft_reply`; címkézésre, archiválásra, törlésre nincs eszköz | RÉSZBEN |
| 21 | product-price-monitor | bridge | oldal-letöltés, böngésző, ütemezés, állapotfájl | `web_fetch`, `bongeszo`, `utazas`, `trivago`, `ugynok`; az állapot (utolsó jó ár, riasztás-ujjlenyomat) helye épül (h3 jegyzettömb) | RÉSZBEN |
| 22 | competitor-news-monitor | bridge | webes keresés, oldal, RSS, ütemezés, állapot | `web_search`, `web_fetch`, `echolot`, `ugynok`; állapot: h3 jegyzettömb (kész) | RÉSZBEN |
| 23 | watchers | bridge | Python 3 + hálózat (három szkript), vízjelfájl, `GITHUB_TOKEN` (opcionális), cron | a Bridge-ügynöknek nincs parancssora; a Postgres-alapú figyelő épül (h3 `monitor`) | ALVÓ |
| 24 | rss-feeds | bridge | Python 3.10+ + hálózat (`feed.py`, csak stdlib) | parancssor nincs; addig `web_fetch` a feed URL-jére | ALVÓ |
| 25 | blogwatcher | bridge | `blogwatcher-cli` (Go vagy Docker), **SQLite**-adatbázis | nincs; a házi szabály szerint nem is lesz | ALVÓ, kikapcsolva (`disable-model-invocation: true`) |
| 26 | reddit-reading | bridge | Python 3 + hálózat (`reddit.py`), opcionális Reddit-app (`REDDIT_CLIENT_ID` / `_SECRET`) | parancssor nincs; Reddit-app nincs; kulcs nélkül ~1 kérés / perc / IP (mérve 09-16) | ALVÓ |
| 27 | blocked-page-recovery | bridge | `recover_page.py` (stdlib), opcionális `JINA_API_KEY`, böngésző | a létra kézzel megy: `web_fetch` (Wayback API, archive.today), `web_scrape`, `bongeszo`; Jina-kulcs nincs | AKTÍV (szkript nélkül) |
| 28 | live-dashboard | bridge | fájlírás a HERMES_HOME-ba (`dashboard.json`, `index.html`), Hermes desktop-előnézet, cron, forrás-összekötők | fájlírás és előnézet nincs; a tartós állapot Postgresbe kellene | ALVÓ |
| 29 | one-three-one-rule | bridge | — | — | AKTÍV |
| 30 | decision-questionnaire | bridge | dokumentum (kérdőív) | `studio` | AKTÍV |
| 31 | grounded-citations | bridge | `sources.py` jegyzék (stdlib), webes keresés | `web_search`, `web_fetch`; a jegyzék-szkript parancssor nélkül nem fut → a számozást az ügynök vezeti | RÉSZBEN |
| 32 | creative-ideation | bridge | — | — | AKTÍV |
| 33 | humanizer | bridge | fájlnál olvasás / írás | `helyi_fajl` olvas; írás: `studio` | AKTÍV |
| 34 | telephony | bridge | Twilio-fiók (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, szám), opcionálisan Vapi / Bland.ai, `telephony.py`, TTS | a Bridge Twilio-csatornájának kódja megvan, fiók nincs; Vapi, Bland, TTS nincs | ALVÓ |
| 35 | agentmail | bridge | `agentmail-cli` (npm), `AGENTMAIL_API_KEY` | CLI nincs; a Bridge-ben kulcs nincs (a gépen inbox-scope-os, `~/Documents/agentmail.md`) | ALVÓ |
| 36 | stripe-link-cli | bridge | `@stripe/link-cli` (npm), Link-fiók (app.link.com), opcionális MCP | nincs; AgentWallet-szabály: PAN soha az ügynöknek | ALVÓ |
| 37 | publish-site | faber | git + `gh` (GitHub Pages), vagy wrangler (`CLOUDFLARE_API_TOKEN`), vagy netlify-cli; opcionális `cloudflared` | `gh` bejelentkezve; wrangler npx-szel, fiók nélkül; netlify, cloudflared nincs | RÉSZBEN (GitHub Pages; közzététel jóváhagyással) |
| 38 | cloudflare-temporary-deploy | faber | `npx wrangler@latest` (≥ 4.102.0), Node, Cloudflare-belépés NÉLKÜL | npx, Node 18.19 (Node 22 a `~/.local/opt/node22`-ben, ha a wrangler újabbat kér) | AKTÍV (élesítés jóváhagyással) |
| 39 | sketch | faber | `Write`, böngésző a képernyőképhez | `Write` van; böngésző a cli-Claus-nál (claude-in-chrome), a Faber-műhelyben nincs | RÉSZBEN |
| 40 | fastmcp | faber | `fastmcp`, `httpx`; opcionális Prefect Horizon | `fastmcp` 3.2.4 a gépen (a Bridge 3.4.0-ra pinel), `httpx`; az SQLite-sablon kimaradt | AKTÍV (telepítés jóváhagyással) |
| 41 | social-media-content-calendar | bridge | platformfiókok (X, LinkedIn, Instagram, TikTok), képgenerálás, humanizer | X: `tweet_tervezet` (tervezet); a többi platform nincs bekötve; AI-kép nincs | RÉSZBEN |
| 42 | osint-investigation | bridge | Python 3 + hálózat (`fetch_*` szkriptek); opcionális: `COURTLISTENER_TOKEN`, `OPENCORPORATES_API_TOKEN`, `SENATE_LDA_TOKEN`, `SEC_USER_AGENT` | parancssor nincs, tokenek nincsenek; kézi út: `web_fetch` a `references/sources/*.md` végpontjaira, hazai cégre `cegtar` | ALVÓ |
| 43 | domain-intel | bridge | Python 3 + hálózat (DNS, WHOIS, SSL, crt.sh) | parancssor nincs; a crt.sh `web_fetch`-csel elérhető | ALVÓ |
| 44 | property-listings | bridge | Hermes desktop (kártyák) | Markdown-tartalék (a skill maga írja elő); `web_search`, `web_fetch`, `bongeszo` | AKTÍV |

Összesen: AKTÍV 21 · RÉSZBEN 10 · ALVÓ 13 (ebből a blogwatcher végleg kikapcsolva).

## Licenc-megjegyzés a külső függőségekhez
- **darwinian_evolver** (imbue-ai): AGPL-3.0 (GitHub API, 12-02). A skill MIT; a felső eszköz csak külön folyamatként
  futhat (`uv run`), a Bridge kódjába soha nem importálható. A skill `scripts/` és `templates/` fájljai importálják,
  ezért ezek csak a felső repó saját környezetében futtathatók (a Bridge-teszt őrzi, hogy a Bridge nem importálja).
- **blogwatcher-cli** (JulienTant/blogwatcher, MIT): SQLite-ban tárol → házi szabály miatt kimarad.
- **fastmcp** (Apache-2.0 könyvtár): a Bridge már használja; a skill szövege MIT.
- Az átdolgozott skillek felső forrásai (obra/superpowers, gsd-build/get-shit-done, mattpocock/skills,
  ShinMegamiBoson/OpenPlanter, blader/humanizer): mind MIT (GitHub API, 12-02).
