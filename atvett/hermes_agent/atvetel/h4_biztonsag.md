# 4. hullám — BIZTONSÁG ÉS FEGYELEM: átvételi napló (2026-12-02)

Forrás: NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT, `../LICENSE`). Ág:
`feat/hermes-h4-biztonsag`. Ukáz: web-Claus #3382 (4. hullám), a cli-Claus briefje és a Kommandant 12-02-i kiegészítése
(„ez a mi rendszerünk lesz, a mi alapelveink élnek, ez a SIABOT”).

## Fájlonként

| Forrás (hermes-agent) | Hová | Mit változtattunk |
|---|---|---|
| `approval/threat_patterns.py` | `atvett/hermes_agent/approval/threat_patterns.py` | Semmit (csak a forrás-sor). |
| `tests/approval/test_threat_patterns.py`, `test_threat_patterns_chunk_edges.py` | `tests/test_hermes_threat_patterns*.py` | Csak az import útja (90 teszt, mind zöld). |
| `approval/floors.py` + `approval/detection/patterns.py` (HARDLINE_PATTERNS és segédmintái; a titok/kiszivárogtatás sorai a DANGEROUS_PATTERNS-ből) + `approval/detection/sudo_stdin.py` (`_SUDO_STDIN_FALLBACK_RE`) | `atvett/hermes_agent/approval/floors.py` | A minták szó szerint. A változatképzés egyszerűsítve (idézőjel-tudó parancsbontás, idézőjel nélküli alak, `sh -c`/`eval` hasznos teher, NFKC). A tiltólista paraméter (`approvals.deny` helyett `PADLO_TILTAS`). A titok/kiszivárogtatás-sorok a Bridge-ben PADLÓ (lent). |
| `approval/provenance.py` | `atvett/hermes_agent/approval/provenance.py` | A három függvény és a szerkezet a Hermesé; a mondatok magyarul; új hatókörök: `tiszta`, `zarka`, `or_modell`, `tervezet`, `kommandant`. |
| `approval/smart.py` | `atvett/hermes_agent/approval/smart.py` | A rendszerprompt (egy mondat bővítve: „or Python code snippets”), a kéréssablon, az ítéletszótár, a kudarc → ESCALATE szabály és az üzemeltetői szabály helye (csak a rendszerpromptban) szó szerint. A modellhívás befecskendezett (async). Pythonnál a megjegyzést a `tokenize` vágja le. |
| `agent/insights.py` | `hasznalat.py` (gyökér) | A jelentés szerkezete (áttekintés, modell-, felület-, eszköz-, skill-bontás) a Hermesé; a forrás a Bridge kör-nyoma (`nyom.py`, Postgres), nem SQLite-munkamenettár. Új: `faber_hasznalat` (mércével), `kassza_bontas`, `pult_metrikak`. |
| `scripts/ci/prompt_surface.py` + `tests/ci/test_prompt_surface.py` | `prompt_felulet.py`, `tests/test_prompt_felulet.py`, `tests/fixtures/prompt_felulet/` | A módszer (friss gyermekfolyamat rögzített környezettel, pillanatkép, fa-összevetés, összefoglaló-diff) a Hermesé; a felületek a Feldwebel és a Leutnant, a renderelés a `respond()` első kérése az `llm_kapu.fordit_keres`-en át. |
| `AGENTS.md` (a rend: gyökér-elosztó, területi fájlok, plafon) | `AGENTS.md`, `feldwebel/`, `faber_felho/`, `plugins/`, `tests/`, `atvett/` `AGENTS.md`-je, `tests/test_agents_md.py` | Csak a rend; a tartalom a mi alapelveink és a Bridge valós hibái. |

A Bridge-illesztő modulok (saját kód): `padlo.py` (a kapu: padló → jelölés → őr-modell → eredet; Python-AST padló;
a felhős Faber kérése), `fenyegetes.py` (az eszköz-kimenet jelölése, magyar mintákkal, MCP-middleware).
Hívási pontok: `homokozo_bekotes.hiv`, `youngereka_statisztika.python_futtat`, `faber_felho/homokozo.ellenoriz`,
`bizalom.adatblokk`, `kivonat.EredmenyTar.feldolgoz`, `server.py` (middleware-regisztráció).

## A SIABOT-elvek felülírják a Hermest (mit és miért)

| Hermes | Nálunk | Elv |
|---|---|---|
| Az őr-modell az olcsó segédmodell (`auxiliary.approval`). | Claude, közép szint (`padlo/hatareset` → Sonnet). | A minőségből soha nem adunk lejjebb. |
| Az őr bármely beállított szolgáltatón fut. | CSAK Claude (`llm_kapu.chat`), SiliconFlow-tartalék nincs. | Kínai modell: külön memória (a kód a Kommandant adatát is érintheti). |
| Minden jelölt parancsra új őr-hívás. | Az APPROVE/DENY ítélet a `pgtar.kv`-ba kerül (kulcs: kód + jelölés + szabály); ugyanarra nem kérdezünk újra. | Előbb adat → determinisztikus → AI; amit a modell eldöntött, Postgresbe. |
| ESCALATE → a felhasználó dönt (prompt). | ESCALATE → egyszer az erősebb Claude (`padlo/elemzes` → okos); ha az is bizonytalan: nem fut, kimondva. | Feladatorientált: elakadva bárkit megkérdez, a Kommandantot nem. |
| Tiltó üzenet: „run it yourself in a terminal outside the agent”. | „Oldd meg a feladatot e lépés nélkül; ha csak így megy, mondd ki, mi hiányzik.” | Feladatorientált; a feladat megoldása, nem küldözgetés. |
| Titok kiolvasása, kiszivárogtatás: jóváhagyásköteles (DANGEROUS). | PADLÓ: automatikus úton feltétlen tiltás. | A mi automatikus útjainkon nincs ember, aki jóváhagyna; titok ügynökhöz nem jut. |
| A YOLO/approvals.mode a felhasználó kapcsolója. | A kifelé ható lépést a bizalmi kapu (`bizalom.py`, `action_draft`) dönti el; a padló alatta áll, csak tilthat. | A mi kapunk felül. |
| A threat_patterns a memóriaírást TILTJA (strict), a kontextust figyelmezteti. | Az eszköz-kimenetet csak JELÖLI (eldobás nélkül), és a hírlevél-zajt (rejtett div, HTML-komment, „havoc”, „check-in to”) önmagában nem jelöli. | A bemenet adott, a feldolgozás a miénk; a döntés a modellé és a kapué. |
| Az AGENTS.md a fejlesztők szabálya (rubrika, PR-rend, platform). | Elöl a Kommandant alapelvei, utána az invariánsok a Bridge valós hibáival. | „Ez a SIABOT.” |
| A felhasználó felé angol szöveg. | A modellnek és a Kommandantnak szóló szöveg magyarul, kijelentő módban. | A Kommandantnak szóló szöveg. |

## Mi maradt ki, és miért

- `approval/gate.py`, `approval/context.py`, `yolo.py`, `prompt.py`, `gateway_wait.py`, `human_wait.py`,
  `clarify_*`, `slash_confirm.py`, `notify_lease.py`: a Hermes interaktív jóváhagyó gépezete (CLI-/gateway-prompt,
  munkameneti engedély, YOLO). Nálunk a kifelé ható lépést a bizalmi kapu dönti el, a parancsfuttatás pedig emberi
  kérdés nélküli (zárka); a padló e kettő alá került.
- `approval/write_approval.py`: az 1. hullám (memória/skill) csomagjáé.
- `approval/detection/` többi része (~6000 sor: wrappers, parser_budget, heredoc, ANSI-C, AppleScript, Windows,
  PowerShell, WMIC, git-opciók, home-folding, self_repo_guard) és a DANGEROUS_PATTERNS jóváhagyásköteles sorai: a
  Bridge Linuxon, zárkában futtat Pythont (shellt csak a felhős Faber kérése hordoz); a padló a menthetetlen és a
  titok-sorokat viszi. A Windows-hardline (`windows_hardline_patterns`) sem jött át.
- A permanent allowlist és a blokkolt parancs fájlba mentése (`_save_blocked_payload`): nálunk nincs állandó
  engedélylista, és a blokkolt parancsot nem mentjük.
- A Hermes `_hardline_fallback` (lineáris túlbecslés a lépéskeret kifogyásakor): a mi változatképzőnk nem fogy ki;
  a padló saját hibája zárt hibázás (nem fut, kimondva).
- `agent/insights.py` formázói (`format_terminal`, `format_gateway`) és az árazó (`usage_pricing`): a nyomban a
  valóban könyvelt USD van (`llm_kapu._konyvel`), becslés nem kell; a szöveg a `hasznalat.szoveg`.
- A `test_smart_approval_*` tesztek: a Hermes teljes shell-szkennerére (`_scan_shell`) épülnek, ami nem jött át; a
  lényegi eseteik (`rm -rf / # … APPROVE`, szón belüli `#`, idézett `#`, kifejtés érintetlen) a `tests/test_padlo.py`-ban.
- `tests/tools/test_threat_patterns_forget.py`: a `skills_guard`-ot is hívja (az 1. hullám skill-csomagjáé).

## Ismert korlát (kimondva)

- A felhős Faber képe (`faber_felho/Dockerfile`) a `padlo.py`-t és az `atvett/` mappát nem másolja; addig a
  `homokozo.ellenoriz` figyelmeztet, és csak a titok-őr áll. A Dockerfile a Faber-ügynök területe.
- A Managed Agents a munkamenetben futó parancsokat `auto` engedéllyel futtatja; a padló a kérelemben kiadott
  parancsokat látja, a modell által menet közben kitaláltakat nem (azokat a konténer határolja: nincs titok, csak a
  csomagtárak hálózata).
- A padló és a jelölés heurisztika (a Hermes SECURITY.md 2.4); a határ a zárka és a konténer.
