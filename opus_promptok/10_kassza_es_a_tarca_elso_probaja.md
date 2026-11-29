# 10 — Kassza: a saját pénz mint adatréteg, és a tárca első éles köre

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a `kassza.py` fejléce, és a terv EGÉSZBEN a Bridge-memóriából:
`read_memory(key="terv_kassza_penzreteg_2026_11_26")` és `otlet_mindennapi_retegek_kassza_itthon_cegtar_irattar_artar_2026_11_26`.
A terv a Kommandant által elfogadott irány (11-26: „Igen”); a fázisok web-Claus javaslata, a *-os pontjai nincsenek
ellenőrizve — azokat neked kell megmérned, mielőtt építesz rájuk.

## Cél egy mondatban

A Bridge tudja, mennyi pénz van hol, milyen ütemben fogy, és mi terhelődik ismétlődően — és szól, mielőtt elfogy.
Az ok: a SiliconFlow 11-20-án és 11-25-én is 402-re futott, mert senki nem figyelte az egyenleget.

## Mi van kész

A `kassza.py` a Fázis 0 SZÁMOLÁSA, tesztelve (`tests/test_megbizas_kassza.py`): fogyási ütem (a feltöltést kihagyja),
napok hátra, „ismeretlen ≠ nulla”, riasztás 7 és 3 napnál küszöbönként egyszer, 402 azonnal, lejárat 30 és 7 napnál,
kézi egyenlegből becslés. Szolgáltató-adapter, tárolás, ütemezés és eszköz nincs. Ezt használd, ne írd újra.

## Fázis 0 — egyenleg-őr (ezt szállítsd először, önmagában hasznos)

1. **Mérd meg, mit lehet lekérdezni** — hivatalos dokumentációból és egy-egy valódi hívással, kulcsot nem naplózva:
   SiliconFlow (egyenleg-végpont; a tudásbázis szerint a `/v1/user/info` 410-et ad — nézd meg, mi él helyette),
   Anthropic (költés az Admin API-ból; az előre fizetett egyenleg lekérdezhető-e), Railway (használat, becsült havi
   költség), Hostman (kredit), domainek (lejárat RDAP-ból). Ahol nincs egyenleg-API: kézi egyenleg + a mért napi
   költés (`kassza.becsult_egyenleg`; az Anthropic-költést az `llm_kapu` már könyveli). Jelentsd táblázatban, mi mérhető.
2. **Hol él.** A terv külön szolgáltatást mond saját Postgresszel; a kérdés a Kommandanthoz: Railway vagy Hostman.
   Amíg nincs döntés, a Fázis 0 a Bridge-ben fut modulként a `pgtar`-on (mérések tábla + a `RiasztasNaplo` a
   kulcs–érték tárban), úgy megírva, hogy kiemelhető legyen: a Bridge többi része csak a három eszközön át érje el.
3. **Adapterek**: szolgáltatónként egy kis függvény → `kassza.Meres`. Hiba esetén `osszeg=None` és a hiba oka
   (HTTP-státusz), soha nem 0. Kulcs csak környezeti változóból.
4. **Ütemezés**: a `server._cron_loop`-ban naponta egyszer mérés + `kassza.riasztasok` → az új riasztások a
   Kommandant csatornájára. A 402-jel forrása a kapu: `llm_kapu` és `sf_chat` 402-es hibája (a `MEGSZAKITO_AZONNAL`
   ága) azonnal hívja a riasztást, a napi kört nem várja meg.
5. **Eszközök** a Feldwebelnek (új kategória, halasztva): `kassza_status` (`kassza.tabla`), `kassza_forecast`,
   `kassza_set_balance` (kézi egyenleg — ez `beallit` osztályú művelet a bizalmi kapuban).
6. **Önvizsgálat**: a `selfdiag` kap egy „kassza” szervet; a SiliconFlow-hiba mellé kiírja, hány napja fogyott el.
7. **Kabin**: a munkapad LLM-költés kártyája alá „Kassza” kártya a táblával. A skin tokenjeivel.

Elfogadás: (a) küszöb alá állított teszt-egyenlegre egy körön belül megy riasztás, másodszor nem; (b) elérhetetlen
szolgáltatónál „ismeretlen” áll, nem 0; (c) a naplóban és a nyomban nincs kulcs (teszt keres rá); (d) feltöltés után a
küszöb újra éles.

## A tárca első éles köre (a `06` 0. szakaszával együtt)

A Kommandant (11-26): „be kell fejezni és tesztelni kell az agent walletet — IS”; (11-29): „még sose próbáltuk ki”.
A terv zárt köre a legjobb első próba, mert kicsi, valódi és mérhető:

Kassza látja, hogy a SiliconFlow néhány napon belül kifogy → feltöltési TERVEZET (összeg, szolgáltató) → a Kommandant
jóváhagyja → a tárca fizet (a `06` sínjén: ma ez kosárból koppintásig) → a Kassza VISSZAMÉRI, hogy az egyenleg
tényleg nőtt. A tárca akkor „kész”, ha ez a kör egyszer valódi pénzzel végigment.

## Fázis 1–3 (külön munkamenetek, a Kommandant jelére)

- **Fázis 1 — kivonat és ismétlődő terhelések.** Bankkivonat feltöltése (CSV/PDF) → a Studio kinyerője →
  tranzakciótábla. Ismétlődés: azonos partner, periódus ±3 nap, összeg ±10%; tartós emelkedésnél áremelés-jelzés.
  Kérdés a Kommandanthoz: melyik bank kivonatával induljon. Bankkártyaszám, banki belépés, számlaszám nem kerül a
  rendszerbe. Elfogadás: három ismert előfizetést tartalmazó próbakivonatból mindhárom megvan, téves találat nélkül.
- **Fázis 2 — vállalkozói oldal** (az egyéni vállalkozás indulásakor): NAV Online Számla lekérdezés*, kintlévőség,
  adónaptár a Lexonomics `law_events` jelzéseivel; fizetési emlékeztető csak tervezetként.
- **Fázis 3 — általános felhasználó**: belépéskori átnézés → „évi X Ft ismétlődő terhelés, ebből Y kérdéses”.

## Ne csináld

- A Kassza csak OLVAS. Fizetni a tárca fizet, a kapun át.
- Ne becsülj egyenleget ott, ahol nincs se API, se kézi adat: „ismeretlen”.
- Adó- és jogi elemzést ne írj; a Fázis 2 jogszabályi részéhez a Lexonomics a forrás.
