<!-- Forrás: hermes-agent agent/background_review.py, agent/review_signals.py, agent/learn_prompt.py (+ agent/review_idle_queue.py átnézve) @ 90f5ed2 (MIT) — az 1. hullám tanulókörének átvételi naplója, a memória végső illesztésével. -->
# 1. hullám — TANULÓKÖR és a memória a mi rendszerünkön (átvételi napló, 2026-12-02)

Forrás: `NousResearch/hermes-agent` @ `90f5ed2c426c6eb41f8975d243e4f697033ee760` (MIT). Ág: `feat/hermes-h1-tanulokor`
(a h1-skill, a h1-memoria és a 44 skill egyesítése fölött). Ukáz: web-Claus #3382–3385, a közös brief („⛔ EZ A SIABOT”),
és a Kommandant 12-02-i szava: „a mi új memóriarendszerünk amúgy az alap!”

## Fájlonként

| Hermes-forrás | Hová | Mit változtattunk | Mi maradt ki, miért |
|---|---|---|---|
| `agent/background_review.py` (a három prompt és az építőkockáik: `_MEMORY_ROUTING_BLOCK`, `_LESSON_LAYER_BLOCK`, `_DO_NOT_CAPTURE_BLOCK`, `_SKILL_REVIEW_PROMPT`, `_COMBINED_REVIEW_PROMPT`, `_MEMORY_REVIEW_PROMPT`; `_digest_history`; `summarize_background_review_actions` és segédei; `_classify_review_result`; `_PROMPT_NAME_BY_SCOPE`; a whitelist- és a fókusz-szöveg) | `atvett/hermes_agent/agent/background_review.py` | SZÓ SZERINT (a forráskódból kivágva, nem átírva). A `t()` (i18n) helyett a Hermes MAGYAR szövegei (`locales/hu.yaml`, `display.review.*`) a mi neveinkkel („Rólad (USER)”, „Jegyzetei (MEMORY)”, „Tanulókör”). A tiltó szöveg a `read_file/search_files` helyett a `session_search`-öt nevezi (nálunk nincs fájl-eszköz: a nem létező név újrapróbálásra csábítana). | A fork építése, a cache-paritás, a szolgáltató-útválasztás, a szál- és megszakítás-kézfogás, a használat szülőhöz könyvelése: a Bridge-ben a saját eszközhurok fut (`nachtschicht._hurok`), a könyvelés az `llm_kapu`-é. |
| `agent/review_signals.py` | `atvett/hermes_agent/agent/review_signals.py` | Szó szerint (`ReviewSignals`, `skill_review_due`, `build_review_signals`); a `background_review_enabled` a Hermes-konfig helyett az ügynök-objektum jelzőjét nézi (a kapcsoló a `TANULOKOR`). A számlálók a `tanulokor.utem_lep`-ben, Postgresben (`pgtar.kv`), beszélgetésenként. | — |
| `agent/learn_prompt.py` | `atvett/hermes_agent/agent/learn_prompt.py` | Szó szerint; a leírás-keret a Bridge skill-indexéből (`skill_kezelo.SKILL_DESC_LIMIT` = 200). | — |
| `agent/review_idle_queue.py` | — | Átnézve, NEM kell: a Hermes a saját gépén futó modellnél (llama-server) a kört a gép tétlenségéig halasztja. Nálunk a kör felhős API-n fut, nincs mit kivárni. | az egész |
| (a fork + a szál + a ütem bekötése: `turn_context._tick_memory_nudge`, `turn_iteration_prep`, `tool_executor`, `turn_finalizer`) | `tanulokor.py` | A Hermes-logika: memória-due N felhasználói körönként, skill-due N eszközhívó iterációnként (10 / 10), a `memory` / `skill_manage` használata nullázza a sajátját, a due skill-számláló nullázódik; a fork helyett a Bridge eszközhurka a közvetlen Anthropic-kapun, a Hermes „routed” visszajátszásával (`_digest_history`: a régi fordulók tömör kivonata, a legutóbbiak szó szerint), a dispatch-oldali whitelisttel (skill, memória, keresés), egy beszélgetésre egyszerre egy kör (Hermes `prepare_background_review_run`), a hibája semmit nem állít meg. | A cache-meleg fork (a szülő bájtra azonos előtagja): nálunk a kör másik modellen (Sonnet) fut, mint a Feldwebel (Haiku) — a cache hideg, ezért a Hermes is kivonatot játszik vissza ilyenkor. |

A Bridge-be illesztő modulok (saját, házi stílus): `tanulokor.py` (a kör, a döntés, a napló, a horgok, a napi sor, a
kabin), `memoria_jegyzet.py` (a jegyzetháló a Bridge-ben, az export, a MEMORY.md-átemelő), `hasznalat_jel.py` (a H3
használati jele a nyomokból — külön modul, mert a promptot építő `tanulokor.py` a nyomtárhoz nem nyúlhat: a
`tests/test_kapu_nyom.py` engedélylistáján indokkal). Tesztek:
`tests/test_tanulokor.py` (15), `tests/test_memoria_jegyzet.py` (10); igazítva: `tests/test_memoria_mag.py`,
`tests/test_beszelgetes_kereso.py`.

## Az átvételi próbák (hamis Claude-kapuval)

| Próba | Teszt |
|---|---|
| (a) „ne így, rövidebben” → a betöltött skillben a lecke; a következő session úgy indul | `test_a_javitasbol_lecke_a_betoltott_skillbe_es_a_kovetkezo_session_ugy_indul` (az illesztő a skillt hozza, a beolvasott szövegben ott a lecke; a kabinból visszavonható); `test_a_olvasas_iras_elott_az_or_megallitja` |
| (b) betelt memória: hiba, köteges kidobás | `test_b_betelt_memoria_hiba_majd_koteges_kidobas` |
| (c) „tanuld meg ezt” → új skill az osztályra | `test_c_tanuld_meg_uj_skill_az_osztalyra` (a learn-prompt megy, memória-eszköz nélkül) |
| (d) nem-Claude: a kör kimarad, kimondva | `test_d_nem_claude_eseten_a_kor_kimarad_es_kimondja` (SiliconFlow/Venice-elsődlegesség, kulcs nélkül, és ha mégis nem Claude felelne: az eszközök nem futnak) |
| (e) jegyzetforma, `[[kapcsolatok]]` | `test_e_a_kor_jegyzetformaban_ir`, `test_e_a_tanulsag_jegyzetformaban_kapcsolatokkal` |
| (f) előbb a tudásbázis, kieséskor a Bridge-index, kimondva | `test_f_elobb_a_tudasbazis_mellette_a_friss_bridge_uzenet`, `test_f_a_futar_kiesesekor_a_bridge_index_es_kimondja` |
| (g) kód-hiányból Faber-jel | `test_g_kod_hiany_faber_jel`, `test_g_faber_jel_arnyekban_es_modul_nelkul_kimarad_kimondva` |

## A memória a mi rendszerünkön

A Kommandant: „a mi új memóriarendszerünk amúgy az alap!” A mi rendszerünk a TUDÁSBÁZIS (pgvector, `~/memoria-rag`) +
a JEGYZETHÁLÓ (egy tény = egy jegyzet, frontmatter, Why / How to apply, `[[kapcsolatok]]`) + a rövid index (`MEMORY.md`,
az „⛔ ALAPELVEK” mindig a promptban). A Hermes USER/MEMORY-tára ezért nem második igazságforrás.

### Mit változtattam a `memoria_mag`-on
1. **A mag a mi indexünk mintája.** Egy bejegyzés = egy jegyzet egysoros indexe. A promptba írt alak (`JegyzetesStore.
   _render_block`): „## Ki a Kommandant, mit vár (USER) · 41% — 568/1,375 chars” és alatta „- <sor>” — mint a `MEMORY.md`.
   A Hermes `MemoryStore` (plafon, köteges kidobás, zár, befagyasztott pillanatkép, fenyegetésszűrés) VÁLTOZATLAN; csak
   a megjelenítés alosztály.
2. **A tartós tény a jegyzet** (`memoria_jegyzet.py`, Postgres: `memoria_jegyzet`, `memoria_jegyzet_naplo`). A `memory`
   eszköz `add`-ja mellé `note` = {name, type, description, body, links}: a jegyzet a mi formánkban íródik (a feedback- és
   projektjegyzetből a **Why:** / **How to apply:** sor nem hiányozhat — különben HIBA, és semmi nem íródik), a
   bejegyzés végére `[[név]]` kerül. Ha a modell nem ad `note`-ot, a kód a bejegyzésből user- / reference-jegyzetet ír
   (egy tény = egy jegyzet mindig). A jegyzet olvasása: `memory(action="view", read_note="<cím vagy [[név]]>")`.
3. **A plafon miatt kidobott bejegyzés jegyzete megmarad**: a mindig-promptból a kereshetőbe lép át (a kabinban és a
   tudásbázisban él) — ahogy a gépi memóriában az indexből kimaradt jegyzet.
4. **Zár**: a Kommandant írta és a gépi memóriából átemelt jegyzethez ügynök nem nyúl; archiválás és visszavonás van,
   törlés nincs.
5. **Visszavonás napló-sorból**: `memoria_mag.visszaallit(naplo_id)` (a `memoria_naplo` sorai mostantól azonosítóval),
   `memoria_jegyzet.visszavon(naplo_id)`.
6. **Kezdőtartalom determinisztikusan** a `MEMORY.md`-ből: `memoria_jegyzet.atemel_terv()` / `atemel(eles=True)` —
   a „Ki kicsoda” és az „⛔ ALAPELVEK” minden linkje jegyzetként (forrás: `atemelt`, zárolva), és a USER-sorok: a „Ki
   kicsoda” sorainak alanya, ha user- vagy feedback-jegyzet („<cím>: <rövid leírás>”, 400 karakteres kereten belül),
   aztán az alapelvek címe sorrendben, a Hermes-plafonig. ÉLESBEN NEM FUTOTT. Mérve a mai `MEMORY.md`-n: 69 jegyzet
   (4 gondolat-fonal túl nagy — 64–84 ezer karakter —, az átemelés kihagyja, a tudásbázisban megvan), 32 sor (1373 /
   1375 karakter): 4 Ki-sor + 28 / 40 alapelv; kimarad 19 (köztük „Magyarul válaszolj”, „⛔ NE LÁBJEGYZETELJ”).
   Indítás (cli-Claus, a Kommandant rábólintására; a Bridge Postgresét a gépről a publikus DSN-nel éri el):
   `BRIDGE_PG_DSN=… python -m memoria_jegyzet atemel ~/.claude/projects/-home-tamas1/memory/MEMORY.md` (terv), `--eles`.
7. **A régi beszélgetések keresése: EGY bejárat, két forrás** (`beszelgetes_kereso.kereses` / `kereses_async`, a
   Feldwebel `session_search`-e és a tanulókör is ezt hívja):
   - az ALAP a tudásbázis a futáron át (`tudasbazis`, szűrők: `atirat`, `bridge_uzenet`, `web_atirat`, `cm_kerdes`,
     `bridge_vita`);
   - mellé a Bridge-index a legutóbbi éjszakai indexelés (04:30, Budapest) óta jött üzenetekre (azok még nincsenek a
     tudásbázisban);
   - ha a futár nem él (kikapcsolt gép, nincs csatorna, nem Claude-kör): minden a Bridge-indexből, és a kikapcsolt gépre
     10 percig nem várunk újra (`FUTAR_SZUNET_S`);
   - a nem-keresés alakok (egy nap, görgetés, böngészés) csak a Bridge-indexben vannak;
   - a válasz minden darabja kimondja a forrását (`forras`, `miert`, `forras_megjegyzes`).
8. **Csak Claude** (változatlan): a mag csak Claude-körbe, jelek között (a SiliconFlow/Venice-alakból kimarad); a
   memória-, a jegyzet- és a keresés-találat a kört védetté teszi (`memoria_mag.tartalom`: a `note` és a `forrasok` is).

### Mi kell a `~/memoria-rag`-ban (cli-Claus köti be; én nem módosítottam)
A Bridge jegyzetei a gépi memória PONTOS formájában exportálhatók: `python -m memoria_jegyzet export <mappa>` (a Bridge-
konténerben fut, a `BRIDGE_PG_DSN`-nel; csak az aktív, NEM átemelt jegyzetek — az átemelt a gépi memóriában már megvan).
1. `bridge_pillanatkep.sh` — a SQLite-pillanatkép után egy második lépés, ugyanúgy hibatűrően (ha nem sikerül, a régi
   mappa marad):
   ```bash
   timeout 300 railway ssh -s web "python3 -m memoria_jegyzet export /tmp/bj >/dev/null && tar czf - -C /tmp bj | base64 -w0; rm -rf /tmp/bj" > "$CEL/bj.b64" 2>>"$CEL/ssh.err" \
     && rm -rf "$CEL/bj.uj" && mkdir -p "$CEL/bj.uj" && base64 -d "$CEL/bj.b64" | tar xzf - -C "$CEL/bj.uj" --strip-components=1 \
     && rm -rf "$CEL/bridge_jegyzetek" && mv "$CEL/bj.uj" "$CEL/bridge_jegyzetek" && echo "jegyzetek: $(ls $CEL/bridge_jegyzetek | wc -l)" \
     || echo "Bridge-jegyzetek kihagyva (railway/letöltés hiba)"
   rm -f "$CEL/bj.b64"
   ```
   (Ellenőrizni: a `railway ssh` a konténer munkakönyvtárában nyit-e — ott van a `memoria_jegyzet.py`; ha nem, `cd` elé.)
2. `gyujtok.py` — egy gyűjtő, a `jegyzetek()` másolata a mappára, saját forrásnévvel (a `jegyzet` forrás törlési
   logikája a hook futásában a Bridge-jegyzetet törölné, ha ugyanazt a nevet kapná):
   ```python
   BRIDGE_JEGYZETEK = os.path.join(HOME, "Claus", "claus-bridge-mcp", "backups", "auto", "bridge_jegyzetek")
   def bridge_jegyzetek(mappa=None):
       """A Bridge saját jegyzetei (tanulókör, Feldwebel): a mi jegyzetformánkban, az éjszakai pillanatkép hozza."""
       for ut in sorted(glob.glob(os.path.join(mappa or BRIDGE_JEGYZETEK, "*.md"))):
           szoveg = open(ut, encoding="utf-8").read()
           nev, leiras, torzs = _frontmatter(szoveg)
           m = re.search(r"^\s*modified:\s*(\S+)", szoveg, re.M)        # a jegyzet ideje, nem az exporté
           datum = datetime.fromisoformat(m.group(1)) if m else _iso(os.path.getmtime(ut))
           fej = f"{nev or os.path.basename(ut)} — {leiras}".strip(" —")
           yield dict(forras="bridge_jegyzet", kulcs=f"claus-bridge/{os.path.basename(ut)}", projekt="claus-bridge",
                      cim=leiras or nev, hely=ut, datum=datum,
                      darabok=[fej] + darabol_szoveg(fej, torzs)[0 if torzs.strip() else 1:])
   GYUJTOK["bridge_jegyzet"] = bridge_jegyzetek
   ```
3. `kozos.py` — `FORRASOK["bridge_jegyzet"] = (1.00, "Bridge-jegyzet (a tanulókör és az ügynökök tanulsága, a mi
   jegyzetformánkban)")`, és a `TOROLHETO` halmazba (a Bridge-en archivált jegyzet a tudásbázisból is kikerül).
4. `kereses_hook.py` — a jegyzet-keresés forrásai `["jegyzet", "bridge_jegyzet"]`, a `x["forras"] == "jegyzet"` szűrők
   `in ("jegyzet", "bridge_jegyzet")`, és a `[[link]]`-háló (`_kapcsolatok`) a `bridge_jegyzetek` mappát is olvassa.
5. Az éjszakai `indexelo.py --mind` a `GYUJTOK`-on megy végig: az új forrás magától benne van.
6. Utána a Bridge-en: `futar_kliens.FORRASOK` += `"bridge_jegyzet"` (a futár a gépi listával ellenőriz; előbb ott kell).

## A SIABOT-elvek szerint felülírt Hermes-megoldások
1. **A memória a mi jegyzethálónk** (a Kommandant 12-02) — a Hermes MEMORY.md/USER.md két szabad szöveges fájl; nálunk
   a bejegyzés egy jegyzet indexe, a tény a jegyzet (Why / How to apply, `[[kapcsolatok]]`), és a tudásbázis
   kereshetővé teszi. A Hermes-prompt szó szerint marad, a mi szabályunk a végén (`SIABOT_TOLDAT`).
2. **Csak Claude** (5. elv) — a Hermes a fork modelljét a szülőtől örökli vagy konfigurációból választja (bármely
   szolgáltató). Nálunk a kör a közvetlen Anthropic-kapun megy (`tanulokor/…` cél a `SZEMELYES_CELOK`-ban, a
   rendszerszövegben a `SZEMELYES_JEL`), az eszközök csak `claude-*` modellnek futnak, és ha nincs Claude, a kör
   kimarad, kimondva.
3. **Előbb adat → determinisztikus → AI** (3. elv) — a Hermes a szóbeli „tanuld meg”-et perjeles parancsként (`/learn`,
   `/refine`) ismeri; nálunk a kód ismeri fel a szándékot (`szandek`), és a Kommandant javítását is (`javitas`: a
   `nyom` −1-e és a Hermes bosszúság-jelei magyarul). A Faber-jel sorát a kód olvassa ki.
4. **Az árnyékmód** — a Hermes azonnal ír; nálunk az első héten (`TANULOKOR=arnyek`, alap) a kör másolaton ír, a modell
   valódi választ kap, élesben semmi nem változik (lásd DÖNTÉS).
5. **A Faber egy kapuja** (#3383–3384) — a Hermesben nincs ilyen: a kódot kívánó lecke nálunk nem skill (a Hermes
   „Unresolved failures” szabálya szerint sem), hanem Faber-jel (`faber_fejleszt.jelez`, a két kapu mögött).
6. **A Kommandantnak szóló szöveg magyar** (8. elv) — a napi sor, a kabin, a napló okai; a Hermes saját magyar
   szövegei a mi neveinkkel.
7. **Nincs SQLite / JSONL** — a számlálók, a napló, a jegyzetek Postgresben (`pgtar`).

## Kapcsolók és alapállás
- `TANULOKOR` = `be` | `arnyek` | `ki`. **Alap: `arnyek`** — a kör lefut, MÁSOLATON ír (a skill-tár, a memória és a
  jegyzettár egy példánya memóriában): a modell a valódi plafon-hibát, olvasás-írás-előtt őrt, szkennert kapja, a napló
  rögzíti, mit írt VOLNA; élesben nem változik semmi, Faber-jel és H3-javaslat nem megy. Egy hét mérés után `be`.
- `TANULOKOR_MEMORIA_N` (10), `TANULOKOR_SKILL_N` (10) — a Hermes ütemszámai. `TANULOKOR_KERET_USD` (0,40 / kör),
  `TANULOKOR_NAPI_KERET_USD` (3,0 / nap): fék; a valódi könyvelés az `llm_kapu`-é (`tanulokor/<szerep>` cél, Sonnet).
- A meglévők: `MEMORIA_MAG` (be), `MEMORIA_IRAS_JOVAHAGYAS` és `SKILL_IRAS_JOVAHAGYAS` (alap: ki — a Kommandant
  döntése; a tanulókör eredete `tanulokor`).
- Új táblák (a `pgtar.sema` magától létrehozza, CREATE TABLE IF NOT EXISTS): `tanulokor_naplo`, `memoria_jegyzet`,
  `memoria_jegyzet_naplo`. A számlálók a `bridge_kv`-ben (`tanulokor:utem:<beszélgetés>`). Új env nem kell.

## A közös fájlokban (az egyesítéshez)
- `feldwebel/responder.py`: egy import (`import tanulokor as _tanulokor`) és egy hívás a `_eljaras_kor` burkában, a
  `_eljaras.zar(ek, valasz)` után (`_tanulokor.kor_utan(...)`) — a Feldwebel, a Leutnant és a Coordinator előtérbeli
  körére; a háttérkörre nem fut.
- `feladat_ugynok.py`: egy import, és a `futas`-ban az `eljaras_bekotes.zar(ek, gy.valasz)` után egy hívás
  (`tanulokor.ugynok_utan(...)`).
- `faber_api.py` `api_futas_zar`: egy sor a `futas_zar` után (`tanulokor.faber_utan(f, sor=_sor())`).
- `llm_kapu.py`: a `SZINT_TABLA` „tanulokor” sora (közép), a `szint_valaszt` egy `elif`-je, a `SZEMELYES_CELOK` +
  `"tanulokor/"`.
- `nachtschicht.py`: `_tanulokor_sor()` és a `jelentes(..., tanult=…)` kulcsszó (a reggeli jelentés egy sora).
- `kivonat.py`: a `KIVETEL` + `skill_view`, `skills_list`, `skill_manage`, `memory` — a skill szövegét SZÓ SZERINT kell
  látni (a patch pontos egyezést keres); ez a Feldwebel h1-skill útját is javítja (4000 karakter fölötti skillnél a
  kivonat miatt az írás előtti olvasás után a patch nem talált volna egyezést).
- `tests/test_kapu_nyom.py`: a `NYOMTAR_ENGEDETT` és a `TOMEGES_ENGEDETT` + `hasznalat_jel.py` (indokkal).
- `skill_kezelo.py`: `IrasKor.lat_faber` és `tanulokor(..., faber=)` (a Faber-futás tanulóköre a „faber” útmutatókat
  is látja).
- `memoria_mag.py`, `beszelgetes_kereso.py`, `memoria_kabin.py`, `static/app/memoria.js`: a csomag saját területe (lásd
  fent).

## API (amit mások hívhatnak)
```python
import tanulokor as T
T.kor_utan(text, chat_id, szerep=sz, hatter=None, ek=ek, valasz=v)       # a kör után (sosem dob, háttérben fut)
T.ugynok_utan(rid, nev, feladat, eredmeny, ek=ek, allapot="kesz", eszkozok=[...])
T.faber_utan(futas, kerelem=None, sor=faber_sor.sor())
T.szandek(szoveg) -> "tanuld" | "jegyezd" | None;  T.javitas(szoveg, elozo_kerdes) -> bool
T.napi_sor() -> str;  T.kabin_sorok() -> dict;  T.kabin_visszavon(kor_id, idx) -> dict
T.hasznalat_horog(kerdes) -> javaslat.javaslat_felvesz(forras="hasznalat", terv={..., "meres": {cel, adat, netto, etalon}})
import memoria_jegyzet as J   # J.ir / J.keres / J.archival / J.visszavon / J.md / J.export / J.atemel(eles=False)
import beszelgetes_kereso as B  # await B.kereses_async({"query": ...}, modell=..., get_db=...) — egy bejárat, két forrás
```
A Faber-jel a párhuzamos csomag API-ját hívja: `faber_fejleszt.jelez(forras="hiany"|"tanulsag", hiany, epit,
bizonyitek=…, letrafok=…, repo="bridge", koltseg_usd=None, ido_perc=None, merce=…, cel=…, haszon=…, kockazat=…,
alairas="tanulokor|<osztály>|<hiány>", most=…)` — amíg a modul nincs ezen az ágon, a jel kimarad, és a napló kimondja.
A H3 horga: `javaslat.javaslat_felvesz(forras="hasznalat", terv=…)` — ugyanígy tűri a hiányát.
