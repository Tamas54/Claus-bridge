# 1. hullám — MEMÓRIA, BESZÉLGETÉS-KERESŐ, ÍRÁS-JÓVÁHAGYÁS (2026-12-02)

Forrás: NousResearch/hermes-agent @ `90f5ed2` (MIT). Ág: `feat/hermes-h1-memoria`. Ukáz: web-Claus #3382–3385, a közös brief
(benne „⛔ EZ A SIABOT”).

## Mi került át (fájlonként)

| Forrás (hermes-agent) | Hová | Mi változott |
|---|---|---|
| `approval/threat_patterns.py` | ~~`atvett/hermes_agent/tools/memory_threat_scan.py`~~ → az EGYETLEN `atvett/hermes_agent/approval/threat_patterns.py` (egyesítés, 12-02) | A memória-tár szkennere (`scope="strict"` = mind a 40 minta + a láthatatlan Unicode). A h1-skill és a h4 ugyanezt a fájlt hozta (bájtra azonos); az egyesítéskor egy példány maradt, a `memory_tool_store` onnan importál. |
| `tools/memory_tool_store.py` | `atvett/hermes_agent/tools/memory_tool_store.py` | A logika szó szerint (plafon-hiba a mostani bejegyzésekkel, köteges konszolidáció a VÉGSŐ kereten, tűrő `old_text`-egyezés, körönként 3 sikertelen konszolidáció után terminális válasz, `patch` egy szakaszra, „ne ürítsd ki” köteg-őr, a pillanatkép betöltéskor befagyasztva, a mérgezett bejegyzés a pillanatképben `[BLOCKED: …]`). A fájl + `fcntl`-zár helyett cserélhető tár (`tar.olvas` / `tar.modosit`, atomi olvasás–módosítás–írás). ÚJ: a Kommandant zárolt bejegyzése (`locked` hiba). |
| `tools/memory_tool.py` | `atvett/hermes_agent/tools/memory_tool.py` | A belépő, a séma, a staged-replay (`apply_memory_pending`, `matched_entry`-rögzítés), a `replace` kivezetése szó szerint. A registry/config/metrika helyett a hívó adja a tárat; ÚJ olvasó alak: `action="view"`. A két Hermes-kapu (write_approval + háttér-törlés #105921) egy módban (`ki`/`torles`/`be`). A séma szövegéből a `skill_manage` név kikerült („the task's skill/procedure”), mert nálunk az eljárás/skill eszköz neve más lehet. |
| `approval/write_approval.py` | `atvett/hermes_agent/approval/write_approval.py` | A kapu-döntés és a skill-segédek (`skill_gist`, `skill_pending_diff` kötegre is) szó szerint; a fájlos függő tár (`pending/*.json`) helyett Postgres (`iras_fuggo`, `pgtar.sema`), memória DSN nélkül; config.yaml helyett környezeti kapcsoló; CLI-prompt nincs (ahol a Hermes kérdez, mi függő tárba teszünk, a kabin dönt); az elvetett / jóváhagyott rekord jelölve marad (nem töröljük). A skill-diff olvasóját és illesztőjét a hívó (h1-skill) adja. |
| `tools/session_search_tool.py` | `beszelgetes_kereso.py` (gyökér) | A MINTA átvéve: az öt alak (discover / scroll / search-in-session / read / browse), a Hermes-plafonok (2000 / 4000 / 8000 / 1200 karakter, 300 sor átnézés, 20 kizárt id), a relatív időkorlát (`7d`, `24h`, `2w`), a VAGY-lazítás (`relaxed_from`), a hátra sorolás (cron → ügynöknapló), a rejtett források, az élő ablak kimondott elrejtése, az index-újraépítés jelzése, a snippet `>>> <<<` jelöléssel a MASZKOLT horgonyszövegből. A SQLite FTS5 helyett Postgres-index. |
| `tests/tools/test_memory_tool.py`, `test_memory_patch_action.py` | `tests/test_hermes_memory_tool.py` | 40 teszt, a memória-tárra igazítva. |
| `tests/tools/test_write_approval.py` | `tests/test_write_approval.py` | A replay-tesztek (változott bejegyzés, rögzítés nélküli régi rekord, érvénytelen írás nem kerül a tárba) + a Bridge-módok + a skill-diff. |

A Bridge-be illesztő modulok (saját, házi stílus): `memoria_mag.py` (tár, hatókör, befagyasztott mag, eszköz, kabin- és
tanulókör-API, kezdő-USER javaslat), `memoria_kabin.py` (a kabin végpontjai), `static/app/memoria.js` (a nézet),
tesztek: `tests/test_memoria_mag.py`, `tests/test_beszelgetes_kereso.py`.

## Mi maradt ki és miért
- A fájl-drift őr (#26045), a zárfájl-jogosultság, a BOM-kezelés, a „hosted agent” kapcsoló: nincs fájl, a tár strukturált sor.
- A memória-szolgáltató pluginok (Honcho stb.), a `/memory` CLI-parancsok: nálunk a kabin és a szóbeli kérés.
- A session_search profil-kezelése (`profile=`, `@session:` link) és a tömörítési leszármazás (lineage): nálunk nincs
  profil; a beszélgetés = szál + nap. A cím-találat (session title): nincs cím.
- A `write_approval` inline CLI-promptja és a felület-függő súgó (#98330): nincs terminál a Kommandant oldalán.
- Az angol nyelvű fenyegetésminták magyar megfelelője: a Hermes mintái angolok; magyar injekció ellen nem véd (külön döntés).

## A SIABOT-elvek szerint felülírt Hermes-megoldások
1. **A Kommandant szerkesztése zár** (a mi eljárás-szabályunk) — a Hermesben bármelyik író felülírhat bármit. Nálunk az ő
   kabinbeli új/átírt bejegyzését ügynök nem írja át, nem törli (`locked`).
2. **Írás-jóváhagyás alapból KI** (a Kommandant 12-02-i döntése: a tanulókör szabadon ír) — a Hermesben a háttér-törlés kapuja
   (#105921) mindig él. Nálunk `MEMORIA_IRAS_JOVAHAGYAS=torles` kapcsolja be.
3. **Személyes adat csak Claude-hoz** (5. elv) — a Hermes a memóriát minden szolgáltatónak elküldi. Nálunk a mag csak
   Claude-körbe kerül, jelek között, és a SiliconFlow/Venice-alakból kimarad (`llm_kapu.sf_tisztit`); az eszköz nem-Claude
   modellnek nem fut; a találat után a kör védett.
4. **Háttérkörben a memória csak olvasható** — a recept, az említés, a feladatkiosztás külső tartalmat is feldolgoz; onnan
   ellenőrzés nélkül nem kerül szöveg a Kommandant promptjába. A tartós tanulságot a tanulókör írja be (a Hermesben is csak a
   felülvizsgáló fork ír háttérben; a levél-ügynökök memóriát nem kapnak).
5. **A Kommandantnak szóló szöveg magyar, a mi neveinkkel** (8. elv) — a kabin: „Rólad (USER)”, „Jegyzetei (MEMORY)”,
   „tanulókör”, „függő írás”, a műveletek magyarul. A modellnek szóló eszközszöveg és hibaüzenet angol maradt (a Hermes
   szövege, a tanulókör review-promptja erre épít).
6. **Előbb adat → determinisztikus → AI** (3. elv) — a szándék (`jegyezd meg`, `mit mondtam múltkor`) kóddal dől el; a kereső
   LLM nélkül fut; a kezdő-USER javaslat determinisztikus.
7. **Nincs SQLite** — a Hermes session-DB SQLite + FTS5; nálunk Postgres. A régi `messages` táblát (a Bridge örökölt tára) csak
   OLVASSUK a közös `get_db` rétegen át, új SQLite-szerkezet nincs.

## Hová került a mag a promptban — és a tokenhatás (mérve)
A mag a Feldwebel és a Leutnant körében a pillanatkép mellé kerül, a cache-töréspont MÖGÉ (ahogy az `emlekezet.py`
összefoglalója): a stabil mag és az eszközlista bájtra ugyanaz marad (a `test_karcsu` és a `test_emlekezet` őrei
változatlanul zöldek). A szöveg beszélgetésenként befagyasztott: az első körben készül, közben nem változik; új beszélgetés
60 perc csend után (az 1 órás prompt-cache élettartama) vagy újraindulás után. A Kommandant kabinbeli írása a következő
körtől él.

Mérés (`tests/test_memoria_mag.py::test_a_tokenhatas_merese`, a `test_karcsu` becslőjével: magyar szöveg 1,85 kar/token):
- üres tár: **0 token** (nincs blokk);
- mindkét tár a Hermes-plafonig tele (USER 1375 + MEMORY 2200 karakter magyar szöveg): a blokk **4012 karakter ≈ 2170 becsült
  token / kör**, a töréspont mögött; a stabil előtag (eszközök + mag) **8698 becsült token, változatlan**;
- egy tipikus forint-kérdés köre 10 124 → 12 129 becsült token (+20%). A körön belüli további eszközkörökben a blokk az
  automatikus 5 perces cache-ből jön (0,1×).
- A Hermes karakterplafonjai angolra szabottak (~4 kar/token → ~900 token); magyarul ugyanaz a plafon ~2× annyi token.

Alternatíva (nem választottuk): a mag a stabil rendszerszöveg végén, befagyasztva — beszélgetésenként egy cache-írás (2×),
utána 0,1×; kb. fele annyi token-egység, de a stabil mag szerepenként és emberenként eltérne (a `test_karcsu` „a mag statikus
szöveg” invariánsa sérülne). Mindkét út költsége beszélgetésenként fillér nagyságrendű.

## Eszköz-lábnyom (döntés méréssel)
- A MAG-ba NEM: a `memory` definíció 2,9 ezer, a `session_search` 3,5 ezer karakter JSON → ~3,2 ezer becsült token MINDEN kör
  stabil előtagjához (+37%), a karcsúsítás plafonja nem engedi.
- A látható `memoria` kategóriába kerültek (a betöltő leírása nem nőtt → a stabil előtag nem változott), `elotoltes_nelkul`-lal:
  a régi `memoria`-előtöltés („emlékszel, mit döntöttünk?”) nem drágul. A szándékra a kód EGY eszközt tölt elő: a rejtett
  `tartos_memoria` (`memory`) és `beszelgetesek` (`session_search`) kategória. A modell a `memoria` betöltésével maga is
  megkapja őket. Az eszközlista sorrendje állandó (a `TOOLS` végére kerültek).
- MCP-eszköz nincs (a webes Claude-nak a `shared_memory`-eszközei megvannak).

## API a tanulókörnek
A modul fejléce (`memoria_mag.py`, „API A TANULÓKÖRNEK”) a pontos leírás. Röviden:

```python
import memoria_mag
r = memoria_mag.tanulokor_memoria(
    [{"action": "add", "content": "…"}, {"action": "patch", "old_text": "…", "content": "…"},
     {"action": "remove", "old_text": "…"}],
    cel="user" | "memory",          # kinek a tárába: az ember (USER) vagy az ügynök (MEMORY)
    gazda="kommandant" | "feldwebel" | "leutnant" | "ugynok:12" | …,
    ki="tanulokor/feldwebel",       # ki írja (napló)
    forras="tanulokor",             # eredet (a jóváhagyási mód ezt nézi)
    uj_kor=True)                    # a kör első hívása: a konszolidációs számláló nullázódik
# → a Hermes eredmény-szótára változatlanul. A plafon-hiba szövege SZÓ SZERINT a Hermesé:
#   "Memory at X/Y chars; adding this entry (N chars) would exceed the limit by Z chars. Retry as ONE 'operations'
#    batch that removes or shortens (patch) stale entries from current_entries below to free at least Z chars AND
#    adds this entry — the limit is checked only on the batch result." + current_entries + usage
#   (köteg: "Applying all N operations would put memory at X/Y chars: free at least Z chars more. …")
# Olvasás: tanulokor_memoria(None, action="view", cel=…, gazda=…, ki=…) → {"entries", "locked_entries", "usage"}
k = memoria_mag.tanulokor_kereses(query="…", hivo="kommandant", get_db=ctx.get_db, after="7d", limit=5)
# → beszelgetes_kereso.session_search eredménye szótárként (discover / scroll / search-in-session / read / browse)
```
Az írás-jóváhagyás a h1-skillnek: `from atvett.hermes_agent.approval import write_approval as wa;
wa.evaluate_gate(wa.SKILLS, origin=…, destructive=…)`, `wa.stage_write(wa.SKILLS, payload, summary=…, origin=…)`,
`wa.skill_pending_diff(rec, alap_olvaso=…, folt=…)`; a tanulókör az eredetet `wa.set_current_write_origin("tanulokor")`-ral
jelöli.

## Kezdőtartalom
Nem írtunk semmit a tárakba. `memoria_mag.kezdo_user_javaslat(sorok)` a `shared_memory` sorokból determinisztikusan
JAVASLATOT készít (a `doktrina_`/`alapelv_`/`feedback_`/`elv_` kulcsú vagy alapelv-/kommandant-döntés-címkéjű döntés-sorok, a
legfrissebbtől, „<cím>: <első mondat>”, a 1375 karakteres plafonig). Élesben nem fut. Mérve a Bridge mai kulcslistáján (356
kulcs, a `list_memory` olvasásával): 21 sor illeszkedik (15 `doktrina_*`, a többi `kommandant-dontes` címkéjű), 2026-08-23 és
08-29 közöttiek, és a SIA/Bridge tervezési doktrínái — nem az, hogy „ki a Kommandant, mit vár”. A Kommandant valódi,
személyre szóló alapelvei a gépi `~/.claude/projects/-home-tamas1/memory/MEMORY.md` „⛔ ALAPELVEK” szakaszában élnek; a jó
kezdő-USER onnan jönne (DÖNTÉS KELL: a Kommandant mondja meg, melyik 5–8 sor kerüljön be).
