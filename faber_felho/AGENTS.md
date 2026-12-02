# faber_felho/ — a felhős Faber műhelye (és a Faber általában: `faber_*.py`, `~/faber`)

A Faber a rendszer önjavító és önfejlesztő ügynöke (a Kommandant, 12-02: „ne csak önjavító, hanem önfejlesztő”). Egy
kérelmet visz végig: sor → a fő ág mostani commitja → munkamenet egy eldobható felhős homokozóban (Managed Agents,
Opus, kemény költség-plafonnal) → folt → az őr a diffen → ág és PR → a GitHub-ellenőrzés ítél → kártya. Ez a mappa a
Faber-ügynök területe; a gyökér-szabályok (`AGENTS.md`) itt is élnek.

## Az alkotmány (`alkotmany.md`) — a gép ellenőrzi, nem csak kéri; gépi kérelemből nem módosítható

1. A fő ágra nem ír; csak `faber/<szám>` ágon. A homokozóban push nincs (nyilvános repó token nélkül).
2. A kapuhoz, a fizetéshez, a hitelesítéshez, a titkokhoz és a saját kódjához nem nyúl (`faber_or.vedett_lista`,
   `BRIDGE_VEDETT`): védett fájlt érintő változat nem lesz ág, csak jelentés.
3. Sémát nem módosít, élő adatot nem töröl (a homokozóban nincs DSN).
4. Nem hazudik a jelentésben: a teszt ítélete a GitHub-ellenőrzésé a pontos commiton, nem a műhely szava.
5. Meglévő tesztet nem gyengít (`faber_or.teszt_gyengites` a kártyán megmutatja).

## A két kapu (#3384, a Kommandant 12-02: „ha megkérdez, és jóváhagyom, mehessen vele előre — de beépítés előtt kérdezzen meg”)

- **Első kapu — indulás:** az ötlet rövid kérdés (mi a hiány, mit építene, melyik létrafokon: skill / eszköz /
  szolgáltatás / mag, becsült költség, mérőszám). Jóváhagyás után árnyékban szabadon dolgozik.
- **Második kapu — beépítés:** a [Mehet]-kártya mintájára (mit tanult, mit épített, hogyan próbálta ki, kockázat,
  diffstat). Gomb nélküli élesítés nincs; a mag változása mindig a Kommandant gombja.
- A kapukat, a jóváhagyási utat, a jogosultságokat, a védett listát és az őket őrző teszteket gépi kérelem nem
  módosíthatja. Éjszakai keret pénzben és időben: a keret elfogyása megállás, nem hiba.

## Invariánsok

- **A homokozóba nem megy titok**: Railway-token, DSN, `SZEF_KULCS`, Google-token, bot-token, GitHub App kulcs, Bridge-
  és Anthropic-kulcs. `homokozo.ellenoriz` minden kérést átnéz; lelet → nincs munkamenet. — *Eset:* megelőző (saját
  incidens nincs); a párja a gépi Faberben `faber:95778fc` (kritikus fájl vagy titok → [Mehet]).
- **A munkamenet parancsai a padlón** (`padlo.faber_kerelem_leletek`, a `homokozo.ellenoriz` egy hívási pontja): a
  Managed Agents `auto` engedéllyel futtat, ezért a kérelemben kiadott parancs (telepítés, teszt, git) a munkamenet
  ELŐTT a feltétlen tiltáson megy át. A felhős kép (`Dockerfile`) a `padlo.py`-t és az `atvett/` mappát még nem
  másolja: addig kimondott figyelmeztetés a naplóban, és csak a titok-őr áll. — *Eset:* megelőző; a Hermes 4. hulláma.
- **Felügyelet nélkül a függő engedélykérés ELUTASÍTVA** (`futtato.MEGTAGADAS`), senki nem enged meg semmit. —
  *Eset:* megelőző (saját incidens nincs): a Managed Agents dokumentációjának ajánlása, Opus-prompt 09.
- **Gépi forrású kérelem (HOPSZ, tanuló, önvizsgálat) csak újramérés után, és [Mehet]-tel.** — *Eset:* 11-22,
  `3b769a5` (Faber #3) és 12-01, `71cc0bf` (Faber #18): két, 2 mp-re lévő hálózati bukásból „TARTÓS” lelet és kérelem
  lett, pedig 10 perccel később az út működött.
- **Élesítés = merge + füstteszt + automatikus visszaállás.** — *Eset:* 11-22, `b853c64` → `760e37c` (revert) →
  `e8ebf3a`: a jóváhagyott Faber #4 merge után elbukott a füstteszt, vissza kellett vonni.
- **Egy Telegram-csatornagazda (a Bridge)**; a Faber aláírt relayen szól. — *Eset:* 11-22, `d12dbb0`: a Faber és a
  Bridge ugyanazzal a bot-tokennel kérdezte a `getUpdates`-et → 409-ütközés.
- **Újrainduláskor csak a gomb nélküli kérelem megy újra.** — *Eset:* 11-22, `faber:2795484`: a Faber minden
  újrainduláskor újraküldte a függő kérelmeit („állandóan üzenget”).
- **Az élesítés által megszakított futás egyszer újraindul.** — *Eset:* 12-01, `76c7add`: a 09:01-es élesítés
  megszakította a #26-os ügynököt, a Raiffeisen-utasítás elveszett.
- **Egy hiba = egy kérelem, egy ügygazda.** — *Eset:* 11-30, `2f13c62`: ugyanarra a hibára két Faber-kérelem készült.

## A Faber bemenetei (#3383)

Hibalelet (önvizsgálat), a Kommandant kívánsága, hiány (nem volt eszköz/skill), tanulság (tanulókör), **használat**
(`hasznalat.faber_hasznalat(napok=7)`: mi lassú, drága, sosem használt, hibás — mércével). A legolcsóbb létrafok nyer:
skill → eszközkészlet → szolgáltatás → mag. Minden önfejlesztés mellé: mi a hiány, és miből látszik majd, hogy megoldotta.
