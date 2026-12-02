# feldwebel/ — a Kommandant asszisztense (és a Leutnant, a Coordinator: ugyanez a gépezet)

Egy eszközhurok van (`responder.respond`), a szerep (`Szerep`) csak a nevet, a stabil magot, a kapu célját és a
csak-Claude jelzőt adja. Második eszközhurkot ne írj; új szereplő = új `Szerep`.

## Invariánsok

- **Az eszközlista állandó: MAG + egy betöltő (`eszkoztar`) + a többi `defer_loading`-gel** (`eszkoz_ut.keszlet`). Új
  eszköz kategóriába megy (`eszkoz_ut.KATEGORIAK`), a magba csak mért ok miatt. — *Eset:* 11-23, `2232322` + `8c7a7b9`:
  45 eszköz 17,2k + rendszerszöveg 32k = 49 775 token/üzenet; utána 7 554, ebből 6 336 cache-ből.
- **A költségplafon teszt (`tests/test_karcsu.py`) és a prompt-felület pillanatkép (`tests/test_prompt_felulet.py`)
  bukik minden mag- vagy promptbővítésre**; újrarögzítés: `~/Claus/claus-bridge-mcp/.venv/bin/python prompt_felulet.py
  rogzit` (a kimenete a változás összefoglalója — az a jelentésbe megy). — *Eset:* 11-25, `8ec3057`: a tipikus kör
  7 966/8 000 tokenen állt; 12-01, `622e81c`: 119 ezer tokenes prompt (web-Claus #3153).
- **A változó rész (dátum, RAG, nyitott feladat) a cache-töréspont MÖGÖTT** (`_pillanatkep`), a stabil mag
  (`SYSTEM_PROMPT_TEMPLATE`) előtte. — *Eset:* 11-23, `2232322`: a változó rész a rendszerszövegben ült, ezért üzenetek
  között semmi nem jött cache-ből.
- **Minden nem-olvasó eszköz a bizalmi kapun át** (`_execute_tool` → `bizalom.kapu`); a nyers végrehajtó
  (`_execute_tool_nyers`) csak a kapu mögül hívható. — *Eset:* 11-30, `bffb3da`: a visszadobás-őr javító jegyzete nem
  oldhatja fel a `send_email` megerősítését (megelőző).
- **Tudásbázis-, levél-, személyes tartalom után a kör csak Claude** (`vedett`, `tudasbazis_kor`; a `tartalom()`
  detektorok sora a hurokban). Új adatréteg → új `tartalom()` a sorba. — *Eset:* 11-23, `d7afc40`: a képfeltöltés-
  elemzés tudásbázis-körben SF-tartalékon kimehetett.
- **A kívülről jött eszköz-eredmény adatblokkban** (`_bizalom.eszkoz_eredmeny`), a nagy eredmény kivonatban
  (`kivonat.EredmenyTar`), a teljes szöveg lapozható; a gyanús tartalom jelölve (`fenyegetes.py`). — *Eset:* 08-29,
  `b183f29`: eszköz nélkül hívott ügynök szövegként írta ki a keresést, a szintézis kitalált adattal pótolt.
- **Kiírt (szöveges) eszközhívás hiba, nem válasz.** — *Eset:* 12-01, `622e81c`: az eszközlista nélküli szintézis-kör
  „[Eszközhívás: …]” szöveget adott vissza válaszként.
- **Visszadobás-őr**: a kész válasz nem adhatja vissza a feladatot a Kommandantnak; egyszer újrafut. — *Eset:* 11-30,
  `2f13c62`: a Leutnant a kabinba küldte a Kommandantot, és letagadta a saját `update_task`-ját.
- **A stratégiai kör védett osztály** (`nyom.KIEMELT_CSALAD`): a tanuló lefelé nem viheti. — *Eset:* 11-26, `bbeb655`:
  a stratégiai nyitóra küldött link műveleti kérésként a Haikuhoz került, a válasz-idézet elveszett.
- **A védett kör kapuja címzett szerint dönt** (Claude-posta mehet, kínai ügynök nem). — *Eset:* 11-27, `6e633f5`: a
  `send_message` címzettől függetlenül tiltva volt, a cli-Claus-nak szóló kérés kétszer sem ment ki.

## Hol mi

`responder.py` (hurok, `TOOLS`, `_execute_tool*`), `eszkoz_ut.py` (mag, kategóriák, `szandek()`), `jovahagyas.py`
(a Kommandant jóváhagyása), `visszadobas.py` (az őr). A rendszerszöveg és az eszközlista változása mindig a
pillanatkép újrarögzítésével együtt commitolandó.
