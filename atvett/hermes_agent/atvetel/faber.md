<!-- Forrás: hermes-agent AGENTS.md + website/docs/developer-guide/contributing.md @ 90f5ed2 (MIT) — a Faber önfejlesztő csomagjának átvételi naplója. -->
# Faber önfejlesztő (web-Claus #3383–3384) — átvételi napló

A Kommandant (12-02, 12:53): „a fabrica koncepciónk a FABER-koncepciónk javított változatává váljon: tehát ő nem csak
önjavító, hanem önfejlesztő agentté is váljon”; (12:55): „igen, kapjon, ha megkérdez, és jóváhagyom, mehessen vele
előre - de beépítés előtt kérdezzen meg.” Forrás: NousResearch/hermes-agent @ `90f5ed2`, MIT.

Ez a csomag NAGYRÉSZT SAJÁT kód: a Hermesben nincs önfejlesztő ügynök két kapuval. Ami a Hermesből jön, az a lábnyom-
létra (Footprint Ladder); a többi a mi alapelveinkből (SIABOT) és a mai Faberből épül.

## Fájlonként

| Forrás (hermes-agent) | Hová | Mit változtattunk |
|---|---|---|
| `website/docs/developer-guide/contributing.md` — „The Footprint Ladder” (119–138. sor) | `atvett/hermes_agent/website/docs/developer-guide/contributing.md` (szó szerint) és `faber_fejleszt.HERMES_LETRA` (szó szerint; a teszt őrzi) | semmit; a szakaszon kívüli rész kimaradt (a Hermes hozzájárulási szabályai, nem a mi dolgunk) |
| `AGENTS.md` — „Footprint ladder” (58–61. sor) | `faber_fejleszt.LETRA`, `LETRA_UTASITAS`; a gépi Faber `FEJLESZT_UTASITAS`-a (`~/faber/faber.py`) | a hat fok a mi NÉGY fokunkra szűkítve: skill → eszközkészlet / külső eszköz → új szolgáltatás → a Bridge magja (#3383, 3.); a „highest (least-footprint) rung” = nálunk „a legolcsóbb fok, ami megoldja” |

Saját (nem átvett) fájlok, a Hermes-csomag részeként:
- `faber_alkotmany.py` — az ALKOTMÁNY, KÓDBAN (#3383): védett útvonallista (`VEDETT_UTAK`), a jóváhagyási út nevei a közös
  fájlokban (`VEDETT_AZONOSITOK`), a forrás-szabályok, a kapu, a lenyomat. A gépi Faber a Bridge FŐ ÁGÁN élő példányt
  olvassa (`git show main:faber_alkotmany.py`), a `repok.json` „bridge” profiljában tartalék másolattal.
- `faber_fejleszt.py` — három munkamód, a létra, az (a) kártya mezői (ajánlási szabály), a bemenet (`jelez`), az
  éjszakai keret, a „magadnak” felismerés, a skill-beépítés (eljárás-tár + napló, egylépéses visszavonás).
- horgok: `faber_sor.py` (új források az EGY kapun, `inditasra_var`, alkotmány, árnyékfutás-kizárás), `faber_relay.py`
  (determinisztikus „állítsd be magadnak…” → FEJLESZT; a relay viszi a `mod`/`fejleszt` mezőt), `hopsz.py` (`jelez`:
  kimondott `repo` és `extra`), `faber_api.py` (`POST /api/faber/sor/skill`, `skill/vissza`), `faber_or.py` (`itelet(…,
  gepi=)`), `faber_merge.py`, `faber_felho/muhely.py` (a `gepi` jel), `server.py` (egy feltétel: a Feldwebelnek címzett
  „…magadnak az X eszközt” is a Faberé).
- gépi Faber (`~/faber`, ág `feat/onfejleszto`): `faber.py` (alkotmány, FEJLESZT, két kapu, létra, keret, skill-út),
  `repok.json` (bridge: `alkotmany`, `alkotmany_forras`, `mag`), `teszt/teszt_alkotmany.py`, `teszt/teszt_onfejleszto.py`.

## Ahol a mi elveink felülírták a Hermes-mintát (SIABOT, a Kommandant 12-02)
- **Ügynök írta skill.** A Hermesben az ügynök a `skill_manage`-dzsel szabadon hoz létre skillt. A Fabernél (fejlesztés)
  NEM: két kapu (#3384) — indulás előtt kártya, beépítés előtt kártya; gomb nélküli élesítés nincs, skillnél sem. (A
  tanulókör szabad skill-írása a h1-csomagé — #3385 —, az nem ez az út.)
- **Ajánlási szabály az (a) kártyán:** cél mérőszámmal, adat (bizonyíték), teljes költség (pénz + idő + a Kommandant két
  gombnyomása), nettó haszon, etalon („marad, ahogy van”), döntő kockázat, mérce. Gépi forrásból ADAT NÉLKÜL NINCS
  JAVASLAT (`jelez`: „adat hiányzik, nem javaslom”; a gépi Faber is kihagyja).
- **Munka-mérce a (b) kártyán:** a termék pontos neve (skill neve / ág és commit), a gép bizonyítéka (a tesztparancs és az
  eredménye), mit tanult, kockázat, mérce, diffstat; mindkét gomb megmondja, hova visz, és utána egy mondat jön vissza.
- **„Nincs második papír”:** a Kommandant saját FEJLESZT-kérése maga az indulás jóváhagyása (a terv tájékoztatásul megy
  ki); a beépítés előtt viszont ott is kérdez (`FABER_FEJLESZT_KERDEZ_MINDIG=1`: az indulásnál is).
- **Szóban, nincs /parancs:** az „állítsd be magadnak az X eszközt” felismerése determinisztikus (`magadnak`), modell nélkül.

## Kimaradt (párhuzamos csomagoké, vagy később)
- tanulókör, háttér-felülvizsgálat (`agent/background_review.py`) — h1-tanulokor; ő hívja a `faber_fejleszt.jelez()`-t.
- skill-gépezet (`tools/skill_manager_tool.py`, `skill_ledger.py`, `curator.py`) — h1-skill; a `skill_beepit` ma az
  `eljaras.Eljarastar`-ral dolgozik, ott kell átkötni (H1-SKILL).
- munkasor (`hermes_cli/kanban_*`) — h2-munkasor; a gépi Faber `fejleszt_indit()`-ja a bekötési pont (H2-MUNKASOR).
- megállási kapu, bizonyítéknapló (`agent/turn_stop_gates.py`, `verification_evidence.py`) — h2-kapu; a gépi Faber
  `fut()`-jában a (b) kártya előtti „kész”-döntés a bekötési pont (H2-KAPU).
- javaslat-felület (`cron/suggestions.py`) — h3; az (a) kártya ott is megjelenik majd (H3-JAVASLAT).
- ÉPÍT mód (önálló termék éjszaka) — #3383: „külön terv kell rá, ne most”; ma csak a mód jele, a két kapun megy.
