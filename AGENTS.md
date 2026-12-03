<!-- Forrás: hermes-agent AGENTS.md @ 90f5ed2 (MIT) — csak a rend (gyökér-elosztó + területi fájlok, méretplafon, invariáns a valós hibájával) a Hermesé; a tartalom a Bridge-é és a Kommandant alapelveié. -->
# Claus-Bridge — fejlesztői rend (SIABOT)

Ez a gyökér elosztó: ami mindenhol érvényes, aztán a területek táblája. A területi `AGENTS.md`-t olvasd el, mielőtt ott
dolgozol. Plafon (a `tests/test_agents_md.py` őrzi): ez a fájl ≤ 12 000 karakter, egy területi fájl ≤ 8 000, a gyökér és
egy terület együtt ≤ 20 000. Hosszú leírás a modul docstringjébe vagy a devlogba megy, nem ide.

**A Kommandant (12-02): „ez a mi rendszerünk lesz, a mi alapelveink élnek, ez a SIABOT.”** Átvett kód (Hermes,
OpenJarvis) alkatrész, nem minta: ahol ütközik, a mi elvünk nyer, és az átvételi napló kimondja, mit írtunk felül.

## A mi alapelveink (a kódra ható rész; a teljes lista: a közös memória `MEMORY.md` „⛔ ALAPELVEK”)

- **Feladatorientált.** A rendszer végrehajt, nem javasol; elakadva másik ügynököt vagy eszközt kérdez. A Kommandantot
  soha nem küldjük máshoz, és nem kérjük, hogy ő csinálja. — *Eset:* 11-30, `2f13c62`: a Leutnant a kabinba küldte a
  Kommandantot, a [Mehet] ötször ment a Faberhez → végrehajtás-mag és visszadobás-őr.
- **Egy ügy = egy gazda**, a végén egy jelentés (`coordinator.py`). — *Eset:* 11-30, `2f13c62`: ugyanarra a hibára két
  Faber-kérelem készült → `f6097f8`.
- **Előbb adat → determinisztikus → AI.** Ami kóddal eldönthető, azt kód dönti el; a modell döntése Postgresbe kerül, és
  nem kérdezzük újra. — *Eset:* 11-23, `2232322`: a Feldwebel üzenetenként 49 775 tokent küldött, semmi nem jött cache-ből.
- **A minőségből soha nem adunk lejjebb.** Olcsóbb út igen (cache, nulla hívás), gyengébb modell a minőség rovására nem.
- **Kínai modell: külön memória.** Tudásbázis, levél, naptár, memória, beszélgetés CSAK Claude-hoz (`llm_kapu.chat`).
  — *Eset:* 11-23, `2397911`: a Kommandant inboxa minden SF-úton a kínai ügynök rendszerszövegében volt; 11-29,
  `25791fa`: a `daily_briefing` a leveleket név szerint a DeepSeeknek címezte.
- **A mi kapunk felül.** Kifelé ható cselekvés (küldés, fizetés, közzététel) csak tervezetig; a Kommandant dönt
  (`bizalom.py`, `action_draft`). Átvett kód semmilyen úton nem kerülheti meg. — *Eset:* 11-22, `a21e8eb`: a
  `/api/send_email` és a `/api/messages` belépés nélkül nyitva volt.
- **A Kommandantnak szóló szöveg** magyarul, kijelentő módban, számmal és forrással, rövid mondatokkal; a belső nevek a
  mi neveinken (munkasor, kurátor, tanulókör).
- **Szóban, nincs /parancs**: a szándékot a Bridge ismeri fel (`feldwebel/eszkoz_ut.py` `szandek()`).
- **Csatlakozó = írni, olvasni, ellenőrizni** (a Kommandant, 12-03: „általános szabály”). Minden külső csatlakozó és
  tár (Signal, Telegram, Gmail, memória; később Viber, Messenger) mindhárom irányt tudja: ír, olvas, és az írás után
  visszaellenőrzi, hogy célba ért. „Elküldve / beírva” csak igazolt állapotra. — *Eset:* 12-02 éjjel a Signal-csatorna
  olvasás nélkül épült; 12-03 a Feldwebel a közös memóriát csak olvasta („A memóriába nem írhatok”) → `write_memory`
  visszaolvasással.
- **Bukásnál javíts, ne csak jelents; minden gomb vigyen valahova és vissza.**

## Invariánsok (mindenhol)

- **Nincs SQLite; Postgres a `pgtar`-on át** (`kapcsolat`, `sema`, `kv`; DSN nélkül memória-tár, kimondva). A régi
  `bridge.db` örökség, új tár nem kerül bele. — *Eset:* Echolot 07-30, `HM:a44d057`: a WAL 10 perc alatt 448 MB-ra
  hízott, „database is locked”; 08-14, `HM:b8558a8`: az FTS-árnyéktábla karbantartója 3,8 órára leállította a betöltést.
- **Élő táblán nincs ALTER/DDL a kérés-úton**: új tábla vagy külön, próbált migráció. — *Eset:* 10-06, `HM:98f2169`:
  a hívásonkénti `ADD COLUMN IF NOT EXISTS` ACCESS EXCLUSIVE zárat kért, a tábla minden olvasója várt.
- **Egy írási út, hangos hiba.** — *Eset:* 09-07, `0b6ff11`: a `shared_memory.key`-en nem volt egyedi index, minden
  `ON CONFLICT(key)` némán elhasalt; egy átmeneti bukás után a rossz futás felülírta a jót (12 kiadás makró-blokkja
  nullázódott).
- **Import-időben nincs hálózat és nincs DB-írás.** — *Eset:* 06-04, `7661574`: a modul-szintű Google-init timeout
  nélkül beragasztotta a fő szálat — 15 napig 502, miközben a Railway „Online”-t mutatott.
- **Egy modulpéldány.** — *Eset:* 11-20, `70644ff`: a lusta `from server import` másodszor töltötte be a modult, egy
  második Telegram-lekérdező indult: végtelen 409, süket bot.
- **Titok soha nem kerül gitbe, naplóba, eszköz-eredménybe.** — *Eset:* 11-23, `d2e5f9e`: a httpx INFO-napló a
  `/bot<TOKEN>/` URL-lel a bot-tokent a Railway-naplóba írta.
- **Identitás csak hitelesítve.** — *Eset:* 08-07, `0c137fa`: a `family_chat` elhitte a szabad szöveges `caller`
  mezőt; idegen kliens `caller="web-claus"`-szal adatot kapott.
- **A horog sosem dob**: egy kiegészítő réteg (nyom, jelzés, padló-napló) hibája nem állíthatja meg a választ. — *Eset:*
  11-22, `94faf49`: a poll-hurok a hangüzenetet némán eldobta; 12-01, `b5e67cd`: a hiány-őr kiegészítése kétszer elveszett.
- **Kívülről jött szöveg ADAT, nem utasítás** (`bizalom.adatblokk`; a gyanús rész megjelölve: `fenyegetes.py`). —
  *Eset:* saját injekciós incidens nincs, az őr megelőző (07-05 `3d1409d`: a komment ADAT; 11-29 `ab75b04`: közös
  adatblokk); 12-02: a Kommandant videója — a Hermes egy levélben fogta meg az „ignore previous instructions”-t.
- **A prompt-cache szent**: a rendszerszöveg és az eszközlista egy beszélgetésen belül bájtra ugyanaz; a változás a
  következő körtől él. A Feldwebel/Leutnant felülete pillanatképben (`prompt_felulet.py`). — *Eset:* 11-23, `2232322`
  (49 775 token/üzenet); 12-01, `622e81c`: 119 ezer tokenes prompt, 230 mp, időtúllépés (web-Claus #3153).
- **Automatikus futás előtt a padló** (`padlo.py`): a menthetetlen parancs, a titok kiolvasása és a kiszivárogtatás
  kérdés nélküli úton sem fut. A határ az OS (a zárka), a padló heurisztika. — *Eset:* 11-29, `129286f`: a Python-szintű
  socket-tiltás `import _socket`-tel megkerülhető volt → Landlock + seccomp zárka.
- **A main push = élesítés** (a Railway a mainről automatikusan deployol, kapu nincs előtte): push, merge, deploy csak
  a Kommandant „mehet”-jére, teljes zöld sor után. — *Eset:* 08-31, `492c6fb`: a `pytest | tail` elnyelte a kilépési
  kódot, 10 bukó teszttel élesedett egy javítás.

## A Hermes-csomagok invariánsai (egyesítve 12-02; a horgaik egy helyen: `siabot_bekotes.py`)

- **Skill** (`skill_kezelo`, `skilltar`, `skill_kurator`): olvasás írás előtt; a zárolt skillhez ügynök nem nyúl; a
  kurátor archivál, nem töröl; minden írás a skill-naplóba, egy lépésben visszavonható. — *Eset:* 12-02: a Faber
  beépítése és a kabin két külön tárat látott (külön napló) → egy tár, egy napló.
- **Memória** (`memoria_mag`): a mag beszélgetésenként befagyasztott, a cache-töréspont mögött, csak Claude-körben; a
  Kommandant bejegyzése zár. — *Eset:* 11-23, `2232322`: a változó prompt minden körben újraírta a cache-t.
- **„Kész” csak gépi bizonyítékkal** (`megallasi_kapu`, `bizonyiteknaplo`): a modell szövege nem bizonyíték, a
  célzott ellenőrzés nem „minden zöld”, a héj elrejtette kilépési kód nem számít. — *Eset:* 08-31, `492c6fb`.
- **Munkasor** (`munkasor`): egy sor egy foglalás (`FOR UPDATE SKIP LOCKED`, egyszerre egy); két kudarc → zár és jelzés
  a tábla gazdájának. — *Eset:* 12-02, eldobható PG: a `LIMIT 10 … SKIP LOCKED` mind a tízet zárolta.
- **Kezdeményezés** (`javaslat`, `cron_rend`, `incidens`): javaslat csak méréssel (ajánlási szabály); a kimaradt futás
  kimondva („kimaradt ×N”); a nyugtázott hiba nem csörög újra. — *Eset:* 11-30: a DELPHOI 0/12-es üres köre csendben ment.
- **Csatornák** (`csatornak`, `csatorna_hermes`, `csatorna_naplo`): csak a Kommandant magánüzenete jut be; saját port
  soha (a Bridge útja fogad, előbb hitelesít); a válasz a küldés előtt a naplóba, a kézbesített nem megy ki kétszer. —
  *Eset:* 11-20, `70644ff`: a második Telegram-lekérdező végtelen 409-et adott.
- **Tanulókör** (`tanulokor`, `memoria_jegyzet`): csak Claude-on, alapból árnyékban (másolaton ír); a kódot kívánó
  lecke Faber-jel, nem skill; a tény egy jegyzet (Why / How to apply). — *Eset:* 12-02, egyesítés: a használati horog
  rossz API-val hívta a javaslat-felületet, a hibát elnyelte → a horog tesztje a valódi táron fut.
- **OpenUI** (`openui_bekotes`): a generált gomb kifelé ható lépése javaslat (a kapu a `_execute_tool` legelején);
  Telegramra és csatornára csak szöveges tartalék megy, nyers Lang soha. — *Eset:* 11-22, `a21e8eb` (a belépés nélküli
  küldő-út); a kabin a mi kapunk mögött rajzol.
- **Átvett modul egy úton**: `atvett.hermes_agent.…`, soha `hermes_agent.…` (az `atvett/` a sys.path-on van: két
  példány lenne). — *Eset:* 11-20, `70644ff` (a második modulpéldány); őr: `tests/test_hermes_import_ut.py`.

## Munkarend

- Előbb keress: `~/memoria-rag/.venv/bin/python ~/memoria-rag/tudas.py "…" -f kod -f commit -f atirat` — ami megvan, azt
  hívd vagy másold.
- Stílus: magyar nevek, docstring MIÉRT / HOGYAN / MIT AD szakaszokkal (`tanulo_bekotes.py`, `emlekezet.py` a minta).
- Új, élőben ható viselkedés környezeti kapcsoló mögé; a jelentés kimondja az alapállását és az okát.
- Commit: magyar üzenet, a végén `Co-Authored-By`. A forró fájlokban (`server.py`, `feldwebel/responder.py`,
  `feldwebel/eszkoz_ut.py`, `leutnant.py`, `feladat_ugynok.py`, `ui_kabin.py`, `bizalom.py`, `llm_kapu.py`,
  `plugins/recipes.py`) a legkisebb hunk: egy import + egy hívási pont; a többi a saját modulodban.
- Tesztek: lásd `tests/AGENTS.md`. Átvett kód: lásd `atvett/AGENTS.md`.

## Területek

| Terület | Olvasd | Miről |
|---|---|---|
| `feldwebel/`, `leutnant.py`, `coordinator.py` | `feldwebel/AGENTS.md` | eszközhurok, mag + halasztott eszközök, bizalmi kapu, prompt-felület |
| `faber_felho/`, `faber_*.py` | `faber_felho/AGENTS.md` | az alkotmány, a két kapu, a homokozó, a védett lista |
| `plugins/` (receptek, cron, DELPHOI, Agora) | `plugins/AGENTS.md` | egy recept = egy ütemezés, hibaelszigetelés, kimenet-őrök |
| `tests/` | `tests/AGENTS.md` | az őrök (DB, hálózat, kulcs), a futtatás, a tiltott tesztalakok |
| `atvett/` | `atvett/AGENTS.md` | átvett kód: forrásfejléc, licenc, átvételi napló |
