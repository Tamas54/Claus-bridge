# 06 — Fizetés: az AgentWallet a sín, nem a Nod kártyatára

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `02` és `03`, és az AgentWallet állapota:
`~/.claude/projects/-home-tamas1/memory/agentwallet_state.md` és `agentwallet_design_dontesek.md` (teljes egészében),
a repó: `~/agentwallet` (`README.md`, `agentwallet/rails/`, a tesztek).

## A döntés (a Kommandant, 11-29)

A Nod fizetése: a kártyaszám a Nod széfjében ül, minden fizetésnél a Kommandant beírja a biztonsági kódot, és a
szerver tölti ki a pénztárat. A Nod maga írja le a gyengéjét: az összeget a kártyakibocsátónál nem tudja
kikényszeríteni. **Ezt NEM vesszük át.** A mi AgentWalletünk jobb modell, és félig kész:

| | Nod | AgentWallet |
|---|---|---|
| Hol a kártyaszám | a saját széfjében | nálunk SEHOL (tokenizált `pm_…`, vagy hálózati token) |
| Keret | nincs; fizetésenkénti igen | előre jóváhagyott megbízás (összeg, pénznem, lejárat), visszavonható |
| Ki tartja a plafont | senki a hálózaton | SPT-nél a kártyahálózat; különben a mi főkönyvünk, kimondva |
| Könyvelés | használati napló | főkönyv, foglalás → teljesítés → elszámolás |
| Hol fut | az ügynökkel egy folyamatban | külön szerver, MCP-n át |

A `szef.py`-ban ezért szándékosan nincs kártya, és nem is lesz.

## Előbb mérj (az AgentWallet 09-06 óta nem mozdult)

1. Él-e: `https://agentwallet-production.up.railway.app` állapota, a 132 teszt helyben, a Stripe-kulcsok érvényessége.
2. Mi változott a külvilágban: a Stripe Shared Payment Token még preview-e, megvan-e már a hálózati üzleti profil
   (a 09-es akadály: „This API key does not correspond to an Stripe profile”). Hivatalos Stripe-doksiból, mérve —
   a `stripe:stripe-docs` skill erre való.
3. Az MCP-felület ma: `wallet_status`, `request_mandate`, `check_mandate`, `authorize_spend`, `execute_payment`,
   `release`, `report_outcome`, `list_transactions`. Egyik sem fogad és nem ad vissza kártyaszámot (teszt őrzi).

Írd le a Kommandantnak három mondatban, mi él és mi nem, MIELŐTT bármit bekötsz.

## 0. szakasz — az AgentWallet ELSŐ kipróbálása (ez megelőz minden bekötést)

A Kommandant, 11-29: „az agentwallet FÉLKÉSZ: még sose próbáltuk ki, egyszer még ki is kéne próbálni.” A főkönyvben
nincs `livemode=true` sor. Amíg a tárca önmagában nem bizonyított, a Bridge-be kötni nincs mit. Ez a szakasz a
`~/agentwallet` repóban folyik, nem a Bridge-ben.

1. **Állapotfelmérés a repóban:** tesztek helyben, a deploy állapota, a nyitott végek a devlogokból
   (`devlog20260905.md`, `devlog20260906.md`, `MERESEK_20260906_ebay.md`). Lista: mi működik mérve, mi csak megírva.
2. **Sandbox-végigjárás emberi szemmel**, a tárca saját felületén, Chrome-ban, a Kommandanttal: megbízás kérése →
   jóváhagyás → foglalás → teljesítés → elszámolás → visszaadás (`release`). Minden lépésnél: érthető-e, mit lát, és
   vissza tud-e lépni. A hibákat javítsd és teszteld, ne csak sorold.
3. **Ügynökkel, MCP-n át:** egy Claude-kliens (ez a munkamenet) a tárca MCP-jén végigviszi ugyanezt sandbox-sínen.
   Jegyezd fel, hol akadt el az ügynök az eszközleírások miatt, és javítsd a leírást.
4. **Az első valódi vásárlás, kosárból koppintásig:** a Kommandant választ egy kis összegű, visszaküldhető vagy
   digitális tételt. Az ügynök összerakja a kosarat, a Kommandant koppint, a tárca lekönyveli. Utána a főkönyv, a
   Stripe-oldal és a bankszámla három száma egyezik-e — ezt mérd, és mutasd meg.
5. **Döntési pont:** a Kommandant megmondja, elég jó-e a tárca a bekötéshez, vagy előbb javítani kell. Csak igen
   után jön a lenti „Feladatok”.

Ha a 0. szakaszban a tárca alapjaiban hibásnak bizonyul, állj meg, és mondd meg: a Bridge-bekötés addig vár.

## Feladatok (csak a 0. szakasz igenje után)

1. **AgentWallet mint külső MCP a Bridge-ben.** A `kulso_mcp.py` `SZERVEREK` táblájába új sor (`agentwallet`), a
   meglévő mintára: egy eszköz a Feldwebelnek (`tarca`), a szerver eszközei név szerint a leírásban, séma kérésre.
   Kulcs: `AGENTWALLET_MCP_KEY` Railway-változó; nélküle az eszköz nem jelenik meg.
2. **Műveletosztályok a bizalmi kapuban.** `wallet_status`, `check_mandate`, `list_transactions` = `olvas`.
   `request_mandate` = javaslat: a megbízást a Kommandant hagyja jóvá (az AgentWallet saját felületén vagy a kabin
   kártyáján — egy helyen, ne kettőn). `authorize_spend` és `execute_payment` = `fizet`: csak élő, jóváhagyott
   megbízáson belül fut, és a kapu a kereskedőt és az összeget a Kommandant kéréséhez méri. Háttérkör soha nem fizet.
3. **Kosárból koppintásig (ma ez szállít).** A `03` böngészője összerakja a kosarat és megáll a pénztárnál; a Bridge
   foglalást kér a tárcától; a Kommandant az élő átvételben egyszer koppint; a Bridge `report_outcome`-mal lekönyveli
   a ténylegesen fizetett összeget az oldalról kiolvasva. A pénztár oldalán a Bridge kártyamezőbe SOHA nem ír.
4. **SPT-sín**, ha a mérés szerint elérhető: a Bridge a tárcától tokent kér a megbízás keretére, és azt adja a
   kereskedőnek, aki támogatja. Ha a kereskedő nem támogatja, a 3. pont fut. A választás determinisztikus, és a
   Bridge kimondja, melyik sín ment.
5. **Kabin: „Tárca” kártya.** Élő megbízások, foglalások, az utolsó tranzakciók, és a függő jóváhagyás. Az adat a
   tárcából jön; a Bridge nem tart saját másolatot a pénzügyi állapotról.
6. **Költés-összesítő.** A heti jelentésben egy sor: mennyit költött a Bridge a megbízásokból, hány foglalás maradt
   nyitva. A modellköltség (`llm_kapu`) és a vásárlás külön sor.

## Elfogadás

- Sandbox-sínen végigfutó kör: megbízás → foglalás → teljesítés → elszámolás, a Bridge-ből indítva (teszt, hálózat
  nélkül, hamis MCP-szerverrel a `tests/test_kulso_mcp.py` mintájára).
- Megbízás nélkül, lejárt megbízással, kereten túl: a `fizet` művelet elutasítva, és ezt a Bridge megmondja (teszt).
- A Bridge teljes átirata, naplója és nyoma egyetlen ponton sem tartalmaz kártyaszámot (teszt keres 13–19 jegyű,
  Luhn-érvényes számra — az `eljaras._luhn` megvan).
- Egy valódi, kis összegű vásárlás kosárból koppintásig, a Kommandanttal közösen. Ez lenne az AgentWallet első
  `livemode=true` sora: a Kommandant választja ki, mit és hol.

## Ne csináld

- Ne javasolj kártyakibocsátást (Stripe Issuing) — eldöntött NEM, három okkal a jegyzetben.
- Ne tegyél a Bridge-be saját pénzügyi főkönyvet: az a tárca dolga.
- Jogi és megfelelési elemzést csak akkor írj, ha a Kommandant kéri.
