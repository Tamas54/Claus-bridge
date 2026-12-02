# Hermes Agent — átvétel (2026-12-02)

Forrás: NousResearch/hermes-agent @ `90f5ed2c426c6eb41f8975d243e4f697033ee760`, MIT (a `LICENSE` változatlan másolat).
A Kommandant parancsa (12-02, 12:48): „VEGYÜK ÁT MÁSOLVA — tehát másoljuk és építsük be.” Ukáz: web-Claus #3382–3385.

Minden átvett vagy átalakított fájl elején egysoros megjegyzés áll: `# Forrás: hermes-agent <útvonal> @ 90f5ed2 (MIT) — <mi változott>`.

Csomagonként egy fájl (fájlonként: forrásútvonal, commit, mit változtattunk, mi maradt ki és miért):

| Csomag | Fájl |
|---|---|
| 1. hullám — skill-gépezet (kezelő, őrök, napló, használat, szkenner, kurátor) | `atvetel/h1_skill.md` |
| 1. hullám — memória (USER/MEMORY), beszélgetés-kereső, írás-jóváhagyás | `atvetel/h1_memoria.md` |
| 1. hullám — tanulókör (háttér-felülvizsgálat, ütem, /learn) | `atvetel/h1_tanulokor.md` |
| 2. hullám — munkasor (kanban → Postgres) | `atvetel/h2_munkasor.md` |
| 2. hullám — megállási kapu, bizonyítéknapló, alügynök-fegyelem, teendőlista | `atvetel/h2_kapu.md` |
| 3. hullám — kezdeményezés (javaslatok, tervrajzok, figyelő, jegyzettömb, incidensek) | `atvetel/h3_kezdemenyezes.md` |
| 4. hullám — biztonság és fegyelem (padlók, eredet, őr-modell, prompt-felület, insights) | `atvetel/h4_biztonsag.md` |
| Faber önfejlesztő (#3383–3384) | `atvetel/faber.md` |
| Skillek (#3382 3. pont) | `atvetel/skillek.md` |

## Kimarad (licenc vagy ukáz szerint)
- Apache-2.0 a fában: `plugins/security-guidance`; `optional-skills/finance/{3-statement-model, comps-analysis, dcf-model, excel-author, lbo-model, merger-model, pptx-author}`; `optional-skills/creative/{hyperframes, impeccable}`.
- Tiltott: `optional-skills/security/godmode`, `optional-skills/mlops/obliteratus`, `optional-skills/security/sherlock`, `optional-skills/security/web-pentest`, `optional-skills/research/scrapling`.
- Gateway, desktop, TUI, platform-pluginok, a piactér közösségi pluginjai (külön repó, külön licenc).
