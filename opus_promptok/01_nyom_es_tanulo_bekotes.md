# 01 — A nyom és a tanuló bekötése

Előbb: `00_OLVASD_EL_ELOSZOR.md`, aztán a `nyom.py` és a `tanulo.py` fejléce.

## Cél

Minden kör (egy kérés → egy válasz) nyomot hagy a Postgresben. A tanuló éjjel táblát készít belőle, árnyék módban
jelenti, hol térne el a kézi szinttáblától, és mennyit érne. Élesben semmi nem változik a válaszokon, amíg a
Kommandant nem élesít.

## Feladatok

1. **A kapu jelentsen a nyomnak.** `llm_kapu._konyvel` (856. sor körül) végén: `nyom.hivas(modell=…, szint=…, usd=…,
   be=…, ki=…, tabla_szint=…, csonka=…, tartalek=…)`. A SiliconFlow-ágon is (`sf_koltes_usd`, a `kapun` / `sf_chat`
   útja): ott a `szint` a `SF_SZINT` → `_TABLA_SZINT` szerinti. A csonkolás és a tartalékra váltás jele a `chat`
   meglévő `notes`-aiból jön; ne találj ki új állapotot.
2. **Az eszközvégrehajtók jelentsenek.** A Feldwebel (`feldwebel/responder.py`, az `_egy` belső függvény, 645. sor
   körül), a Nachtschicht-hurok (`nachtschicht._hurok`), a feladat-ügynök és a `server._rizs_eszkozhurok`:
   `nyom.eszkoz(nev, ok=…)`. Az „ok” megítélésére a `hopsz.eszkoz_itelet` már létezik: azt használd.
3. **A kör köré a gyűjtő.** `server._asszisztens_kor` (12026. sor), a feladat-ügynök egy futása, a Nachtschicht egy
   tétele, a Pyramid-vita egy szólója: `with nyom.kor(cel, kerdes, beszelgetes=…, csak_claude=…) as gy:` és a végén
   `gy.valasz = …`; körplafonnál `gy.korplafon = True`. A `beszelgetes` formája: `<csatorna>:<azonosító>`
   (Telegram: `telegram:<chat_id>`, kabin: `kabin:<…>`), hogy a visszajelzés a jó körre menjen.
4. **A Kommandant jele.** A kör ELEJÉN, a bejövő üzenetre: `nyom.visszajelzes_szovegbol(uzenet, elozo.kerdes)` →
   `tar.visszajelez_utolso(beszelgetes, jel)`. A minta a `csatornak.Kozpont.bejovo`-ban megvan. A kabinban legyen
   👍 / 👎 a válaszokon: az ugyanide ír (`+1` / `−1`), hitelesített POST-tal.
5. **A tanuló a kapuban.** `llm_kapu.chat`-ben a `szint, indok = szint_valaszt(payload, purpose)` (1273. sor) után:
   `szint2, megj = tanulo.szint(nyom.osztalyoz(purpose, <utolsó Kommandant-szöveg>), szint, kor_id=…)`. Ha `megj`
   nem üres, kerüljön a `notes`-ba és a naplóba. Árnyék módban `szint2 == szint`. KÖTÖTT modellnél (`modell=`),
   batch-ben és a stratégiai keret kimerülésekor a tanuló ne szóljon bele.
6. **Éjszakai frissítés.** A `server._cron_loop`-ban naponta egyszer (03:30 Budapest): `tanulo.frissit()`. Hétfőn
   reggel a `tanulo.jelentes(t, havi_korok=…)` menjen a reggeli jelentésbe (a Nachtschicht-jelentés mintájára), a
   `havi_korok` a nyomtárból számolva. Ha nincs eltérés, egy mondat.
7. **Kabin.** A munkapad LLM-költés blokkja mellé egy „Tanuló” kártya: mód, nyomok száma, eltérések listája a
   jelentés szövegével. Csak olvasás.
8. **Eljárás-jelöltek.** A heti jelentésbe: `tanulo.eljaras_jeloltek(nyomok)` első 5 eleme. A mentésüket a `04`-es
   prompt köti be.

9. **A tanuló jelei a Fabernek.** A tanulónak nincs saját ügynöke: a számolás a Bridge-ben fut, a cselekvés Faberé
   (a Kommandant, 11-29). Az éjszakai frissítés után a „nem a modell a szűk keresztmetszet” ítéletű osztályokból
   kérelem megy a Fabernek a meglévő aláírt úton (`faber_relay.tovabbit`, forrás: `tanulo`), a HOPSZ kapuján át
   (ismétlés-tiltás, napi plafon). A kérelem összesítést visz, nyers kérdésszöveget nem. A részletek: `09`.

## Elfogadás

- Egy Telegram-kör után a `nyom` táblában egy sor van: helyes `osztaly`, `szint`, `tabla_szint`, `eszkozok`, `usd`.
- „nem ezt kértem” a következő üzenetben → az előző sor `visszajelzes = -1`.
- `TANULO_MOD=ki` és `arnyek` mellett egy rögzített kéréssorozat válaszmodelljei bitre azonosak a mostanival (teszt).
- `TANULO_MOD=el` mellett a védett osztály (`strategiai`, `nachtschicht`, `tanacs` jelleg) soha nem megy lejjebb (teszt).
- A nyomtár kiesése (rossz DSN) nem állít meg kört: a válasz megjön, a naplóban egy figyelmeztetés (teszt).
- Kínai modellű kör nyoma is rögzül, de a nyom tartalma semmilyen SiliconFlow-hívás kontextusába nem kerül (teszt a
  `futar_kliens.SF_KIZARAS_SQL` mintájára).
- Mérd meg és jelentsd: mennyi időt ad egy körhöz a nyomírás (cél: 20 ms alatt; ha több, írj háttérszálból).

## Ne csináld

- Ne adj LLM-bírót a minősítéshez ebben a körben. Előbb a determinisztikus jelek fussanak két hétig.
- Ne nyúlj a `SZINT_TABLA` soraihoz: a tanuló mellette dönt, nem helyette.
