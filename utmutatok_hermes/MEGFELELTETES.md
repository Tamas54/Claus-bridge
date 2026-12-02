# Megfeleltető tábla: Hermes-eszköz → Bridge-eszköz

A 44 átvett skill (hermes-agent @ `90f5ed2`, MIT) a Hermes eszközneveire hivatkozik. Ez a tábla mondja meg, mi felel meg
nekik nálunk. A nevek gépi kereséssel jöttek a 44 skill összes `.md`-fájljából (kódszelet, `név(` hívás, „X tool”);
a számok a 44-ből azok a skillek, amelyekben a név előfordul.

## Két végrehajtó, két oszlop

Minden skill fejlécében `vegrehajto:` áll — ez dönti el, melyik oszlop szerint cseréltük a neveket:

- **`bridge`** — a Bridge ügynökei (Feldwebel, Leutnant, feladat-ügynök, Nachtschicht): a `feldwebel/eszkoz_ut.py`
  kategóriáinak eszközei, a Bridge MCP-eszközei (`server.py` `@mcp.tool`) és a mai `utmutatok/` nevei.
- **`faber`** — a gépi Faber-műhely és a cli-Claus: Claude Code (`claude -p`). A Faber-műhely engedélylistája
  (`~/faber/faber.py`, `fut()`): `Read`, `Edit`, `Write`, `Glob`, `Grep`, `Bash` a repó pythonjára, `git add / commit /
  diff / status / log`, `ls`, `cat`, `grep`, `tudas.py`; tiltva: `git push / merge / checkout / reset`, `rm`. A cli-Claus
  a teljes Claude Code-készlettel dolgozik (`Agent`, `WebSearch`, `WebFetch`, `TodoWrite` is).

## Szabály a szövegcseréhez

- Csak ott cseréltünk, ahol a végrehajtó oszlopában VAN megfelelő eszköz, és csak a nevet (a paramétereket nem): a
  kódszeletben (`` `név` ``, `` `név(…)` ``), a `név(` hívásban (kódblokkban is) és a „név tool / toolset” szókapcsolatban.
- Ahol „nincs”, a Hermes-név a szövegben MARAD; az ügynök innen tudja, hogy nálunk nincs, és mi a legközelebbi.
- A `memory`, `session_search`, `skills_list`, `skill_view`, `skill_manage` eszköznél a Hermes-név és a mi nevünk
  ugyanaz — ott nincs mit cserélni.
- EGYESÍTÉS (12-02): a `todo` nálunk `teendo` (a h2-kapu EGY eszközt csinált a Hermes `todo`-logikájából); a `kanban_*`
  nálunk a `munkasor` eszköz egy bejáraton, a művelet a `muvelet` mező. A skillek szövegében az írásmód `munkasor:<művelet>`
  (kódszeletben), a hívás `munkasor(muvelet="<művelet>", …)` — a Hermes paraméternevei maradtak (csak a név változott).
  A megfeleltetés: create → `uj`, show → `mutat`, list → `lista`, complete → `kesz`, block → `blokk`, comment →
  `megjegyzes`, heartbeat → `eletjel`, request_changes → `valtoztatas`, request_review → `atnezes`, unblock → `felold`,
  link → `kapcsol`; a tábla `tabla`, a bontás `bont`, a pontosítás `pontosit`, a raj `raj`, az archiválás `lezar`.
- Minden SKILL.md első törzssora (a frontmatter után) a forrás-komment; „eszköznevek a Bridge-re igazítva” = volt csere.

## 1. Eszközök

| Hermes-eszköz | Náluk | `bridge` (Bridge-ügynök) | `faber` (Faber-műhely / cli-Claus) | Skill (db) |
|---|---|---|---|---|
| `web_search` | webes keresés | `web_search` (MAG; SearXNG → brave-mcp → DDG) — azonos név | `WebSearch` (cli-Claus; a Faber-műhely listáján ma NINCS) | 9 |
| `web_extract` | oldal(ak) szövege markdownban | `web_fetch` (MAG); JS-oldal: `web_scrape`; sok oldal, szerkezett kinyerés: `engine` (`web_melyebb`) | `WebFetch` (cli-Claus; a Faber-műhelyben NINCS) | 16 |
| `terminal` | héj-parancs (háttérben is) | **nincs** — legközelebb `python_futtatas` (homokozó: csak Python, 45 s, új programot nem indít, hálózat alapból nélkül: `GEP_HALOZAT` KI) | `Bash` (a Faber-műhelyben a fenti engedélylistával) | 24 |
| `process` / `process_manage` | háttérfolyamat figyelése, leállítása | **nincs** | **nincs** (cli-Claus: a `Bash` háttérfuttatása) | 5 |
| `read_file` | fájl olvasása | `helyi_fajl` (a Kommandant gépéről, a futáron át: `~/Downloads`, `~/Desktop`, `~/adatexport`); a Bridge saját forrása: `forraskod` | `Read` | 16 |
| `write_file` | fájl írása | **nincs** — legközelebb `studio` (dokumentum), a homokozó `ki/` mappája (Bridge-feltöltés) | `Write` | 6 |
| `patch` | célzott szövegcsere fájlban | **nincs** — dokumentumon `studio` `wordcraft` (követett változás) | `Edit` | 3 |
| `search_files` | tartalom- és fájlnévkeresés | **nincs** — fájlnévre `helyi_fajl` (`lista` + `minta`), a Bridge forrására `forraskod` | `Grep` (fájlnévre `Glob`) | 8 |
| `browser_exec`, `browser_cdp`, `browser_dialog` (régi: `browser_navigate`, `_click`, `_type`, `_snapshot`…) | valódi böngésző CDP-n | `bongeszo` (ügyintéző böngésző: `megnyit`, `pillanatkep`, `kep`, `vizsgal`, `gorget`, `kitolt`, `valaszt`; a `kattint` / `billentyu` a bizalmi kapun megy) — más a művelet-készlet, a Python-segédek (`new_tab`, `goto_url`…) nincsenek | **nincs** (cli-Claus: claude-in-chrome) | 6 |
| `browser_vault` | mentett belépés | `belepes` (a Bridge széfje) | **nincs** | 0 |
| `vision_analyze` | kép elemzése | `analyze_upload` (feltöltött kép, #ID; MCP: `analyze_image`) | `Read` (a Claude Code a képfájlt látja) | 3 |
| `video_analyze` | videó elemzése | **nincs** — legközelebb az Echolot `youtube_transcript` / `youtube_frames` (`echolot`), a Studio `video` átirata | **nincs** | 1 |
| `image_generate` | AI-kép | **nincs** — legközelebb `studio` `generate_image` (stockfotó); AI-kép a VideoForge-ban, a gépen | **nincs** | 1 |
| `text_to_speech` | hang | **nincs** (TTS szünetel, kulcsot nem veszünk) | **nincs** | 1 |
| `execute_code` | Python-szkript, ami eszközöket hív | `python_futtatas` (eszközt NEM hívhat) | **nincs** (a `Bash`-ban futó Python eszközhívás nélkül) | 2 |
| `delegate_task` | alügynök(ök) elszigetelt kontextussal | **nincs** közvetlen alügynök (az alügynök-fegyelem kész: h2-kapu, `alugynok`) — legközelebb `feladat` (feladat-főkönyv, önálló többlépéses munka) vagy `ai_task` / `ai_query` (Kimi, DeepSeek, GLM: KÜLÖN memória, személyes tartalom NEM mehet) | `Agent` (cli-Claus; a Faber-műhely listáján ma NINCS → ott egy ügynökkel, sorban) | 10 |
| `cronjob` / `cronjob_manage` | ütemezett feladat | `ugynok` (feladat-ügynök; `muvelet="indit"`, `nev`, `feladat`, `utemezes` cron-alakban; az eredmény a Kommandant csatornáján); a recept-ütemezés: `schedule_recipe`. A Hermes `monitor` mezője (olcsó előszűrés) épül: h3 | **nincs** | 6 |
| `memory` | tartós memória (USER / MEMORY) | `memory` — **kész** (h1-memoria, egyesítve 12-02); mellette `search_memory`, `read_memory` | **nincs** (a `tudas.py` a `Bash`-listán) | 2 |
| `session_search` | régi beszélgetések keresése | `session_search` — **kész** (h1-memoria, egyesítve 12-02); mellette `tudasbazis` (a Kommandant átiratai), `search_discussions` | `tudas.py -f atirat` (`Bash`) | 0 |
| `skills_list`, `skill_view`, `skill_manage` | skill-katalógus, olvasás, írás | **kész** (h1-skill, egyesítve 12-02), azonos névvel; mellette `eljaras` (`lista`, `olvas`) | a skill fájlja `Read`-del: `utmutatok_hermes/<kategória>/<név>/SKILL.md` | 1 |
| `todo` | teendőlista a hosszú feladathoz | `teendo` — **kész** (h2-kapu, egyesítve 12-02; a Hermes `todo`-logikája, egy eszköz) | `TodoWrite` | 1 |
| `kanban_create`, `_show`, `_list`, `_complete`, `_block`, `_comment`, `_heartbeat`, `_request_changes`, `_request_review`, `_unblock`, `_link`, `_attach…` | munkasor (többügynökös tábla) | `munkasor` — **kész** (h2-munkasor, egyesítve 12-02), egy bejárat: `munkasor:uj` / `mutat` / `lista` / `kesz` / `blokk` / `megjegyzes` / `eletjel` / `valtoztatas` / `atnezes` / `felold` / `kapcsol` (fent a megfeleltetés); a csatolmány (`_attach…`) **nincs** | a Faber a `/api/faber/sor/munkasor/<művelet>` úton (a sávja `MUNKASOR_FABER=be`-vel kerül a bontó névsorába) | 3 |
| `send_message` | üzenet egy csevegő-platformra | **nincs megfelelő**: a Bridge `send_message`-e a Claus-postára megy (cli-Claus / web-Claus), NEM a Kommandantnak. A Kommandantnak a válasz maga, ütemezett ügynöknél az ügynök kimenete (Telegram / kabin), fájl: `telegram_fajl` | **nincs** | 1 |
| `clarify` | kérdés a felhasználónak | **nincs** eszköz — a kérdés a válaszban (legfeljebb 3, számozva), a Kommandant a következő üzenetben felel | **nincs** | 1 |
| `manage_connections`, `computer_use` | fiók-összekötés, asztalvezérlés | **nincs** | **nincs** | 0 |

Kifelé ható lépés (küldés, fizetés, hívás, közzététel, push / merge / deploy) a fenti eszközök egyikével sem megy át a
kapun: a Bridge-ben tervezetig (`action_draft`, `feldwebel/jovahagyas.py`, `bizalom.py`), a Faber-műhelyben a második
kapuig ([Mehet]). A kifelé ható skillek SKILL.md-jének elején ezt a ⛔ SIABOT-szabály blokk ki is mondja.

## 2. A Hermes környezete → a Bridge

| Hermes | Nálunk |
|---|---|
| `SKILL_DIR`, `$HERMES_HOME/skills/<…>/` | `utmutatok_hermes/<kategória>/<név>/` |
| `~/.hermes/<…>/*.json` állapotfájl (árfigyelés, versenytárs-figyelés, vízjel, dashboard) | tartós állapot csak Postgresben: a feladatonkénti jegyzettömb (h3, kész: `jegyzettomb`); addig az ügynök az előző futás kimenetéből dolgozik |
| `~/.hermes/.env` kulcsai | a Railway környezete (Bridge) vagy a gép `~/Claus/claus-bridge-mcp/.env`-je; új kulcsot NEM veszünk (FUGGOSEGEK.md) |
| `hermes kanban …`, `hermes profile …`, `hermes dashboard` | `munkasor` (kész, h2-munkasor); profilok nincsenek |
| `hermes cron create`, `cronjob(…, deliver=…)` | `ugynok` (a kimenet a Kommandant csatornáján: Telegram / kabin) |
| `/suggestions`, Automation Blueprint | a javaslat-felület és a tervrajzok (h3, kész: `javaslat`, `tervrajz`) |
| `hermes skills install …`, `hermes plugins install …`, `hermes mcp add …` | nincs: a skill már bent van; új MCP a Kommandant jóváhagyásával (`kulso_eszkoz`, `mcp_bekotes.py`) |
| `hermes chat -q` (egylövetű futás) | a Bridge-ben `ai_query` / `llm_kapu`; a gépen `claude -p` (csak a Faber-műhely) |
| Hermes desktop (kártyák, `desktop_preview`) | nincs: a kabin és a Telegram Markdownt kap |

## 3. Hivatkozott Hermes-skillek → a Bridge

| Hermes-skill | Nálunk |
|---|---|
| `google-workspace` (levél, naptár, Drive) | `gmail_search`, `gmail_poll`, `read_gmail_attachment`, `calendar_poll`, `calendar_create` (javaslat; a beírás a Kommandant igenje) |
| `himalaya` (IMAP-levelezés) | `gmail_search`, `gmail_poll`; válaszvázlat: `draft_reply` (MCP); küldés: `send_email` (jóváhagyással) |
| `pdf`, `docx`, `xlsx`, `microsoft-office` | `studio` (Word, PDF, táblázat; `wordcraft`, `validate_document`) |
| `obsidian`, Notion | `sajat_adat` (a Kommandant külső szolgáltatásai) |
| `github-issues` | nincs a Bridge-ben; a gépen `gh` (a Kommandant fiókja) |
| `arxiv` | `web_search` + `web_fetch` |
| `teams-meeting-pipeline` | nincs; a Kommandant felvételeinek átirata: `ful` |
| `humanizer`, `rss-feeds`, `reddit-reading`, `blogwatcher` | bent vannak: `utmutatok_hermes/` |
| `comfyui`, `manim-video`, `ascii-video`, `p5js`, `excalidraw`, `songsee`, `claude-design`… (a videós orkesztrátor szerepei) | nincsenek; a videógyártás a gépen, a VideoForge-ban |
| `gsd-spike`, `gsd-sketch` (get-shit-done) | nincsenek (archivált közösségi projekt) |
