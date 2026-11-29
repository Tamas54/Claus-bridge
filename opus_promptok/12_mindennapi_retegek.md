# 12 — Mindennapi rétegek: Cégtár, Irattár, Mérleg, Itthon, Ártár, Emberek, Fül, Pult, Ház

Előbb: `00_OLVASD_EL_ELOSZOR.md`, a kész `02`, `05`, `10`, és a Bridge-memóriából egészben:
`otlet_mindennapi_retegek_kassza_itthon_cegtar_irattar_artar_2026_11_26`,
`otlet_telefonos_ugyintezo_es_tovabbi_mindennapi_retegek_2026_11_26`. Mind a Kommandant által elfogadott irány
(11-26: „Igen”, „Oké”, „Mind jó”); a részletek web-Claus javaslatai, nem döntések.

A Bridge-nek van rétege a jogra (Lexonomics), a gazdaságra (StatData/Makronóm), a hírekre (Echolot), a fizikai világra
(Földgömb), az egészségre, a webre (Engine) és az iratgyártásra (Studio). Ezek a rétegek a HÉTKÖZNAPOKRA szólnak.
Egy munkamenet EGY réteget szállít, ebben a sorrendben; mindegyik adatszolgáltató, nem szintézis (a StatData mintája):
a réteg számot és forrást ad, az ügynök gondolkodik. Minden válaszban: mikori, honnan, becsült-e.

## 1. Cégtár visszakötve (a legolcsóbb: a szerver megvan)

A Kommandant CégTár MCP-je (`~/cégtármcp`) nincs a Bridge külső szerverei között. Kösd be a `kulso_mcp.SZERVEREK`
mintájára (a `07` C része után adatból, addig sorként). Tudnivaló (`cegtar_mcp_ebeszamolo_altcha` jegyzet): a beszámoló-
eszközök szkriptből nem keresnek (ALTCHA) — ezeket ne ígérje a Feldwebel, mondja ki. Használat: szerződés, számla vagy
telefonos megbízás (`11`) előtt cégadat, felszámolás, köztartozás.

## 2. Irattár lejáratokkal

A beérkező iratokból (levélmelléklet, feltöltés, a `05` adatforrásai) kiolvasott határidők: biztosítási évforduló,
garancia, műszaki vizsga, okmánylejárat, szerződéses határidő → naptár-JAVASLAT emlékeztetővel. A minta megvan:
`feldwebel/jovahagyas.py` (határidő → `calendar_create` javaslat, egy szavas igen). Új: az iratok rendszeres átnézése
(a `08` előkészítőjének egy forrása), a lejárat típusa és a forrásirat hivatkozása a javaslaton, és egy „Lejáratok”
lista a kabinban. A dátumot a kód ellenőrzi (múltbeli, értelmetlen); ami nem biztos, kérdés lesz, nem bejegyzés.

## 3. Mérleg — egy mozdulat, minden réteg

Bármit továbbít vagy lefotóz a Kommandant (árajánlat, számla, szerződés, hirdetés, egy cikk állítása), három kérdésre
kap forrásolt választ: **igaz-e, jó ár-e, jogszerű-e.**
- Az útválasztó DETERMINISZTIKUS: a bemenet típusa (kinyert mezők: cégnév, összeg, dátum, jogszabály-hivatkozás,
  termék) dönti el, mely rétegek kellenek (Cégtár, Kassza, Ártár, Lexonomics, StatData, Echolot). Modell csak a
  kinyeréshez és a végső megfogalmazáshoz.
- A válasz a munka-mérce szerint: réteg → állítás → forrás pontos azonosítóval; ahol egy réteg nem tudott válaszolni,
  „nem tudtam ellenőrizni”, nem hallgatás.
- Elfogadás: 12 kombinált próbafeladat (jog + szám + cég + ár egyben, a `feedback_kombinalt_peldafeladatok` szerint),
  mindegyik regressziós teszt marad.

## 4. Itthon — magyar „itt és most”

Menetrend és késés, útinfo, hazai időjárás-riasztás, üzemanyagár, ügyeletes patika. A Földgömb globális, ezt nem fedi.
Előbb forrásfelmérés: mihez van hivatalos, gépileg olvasható adat és mit enged a felhasználási feltétele (MÁV/Volán
menetrendi adat, Útinform, a meteorológiai szolgálat riasztásai). Ami csak kaparással menne, azt jelentsd, ne építsd.
A Kommandant lakóhelyét kérésbe, naplóba, külső szolgáltatásnak ne tedd: kerületi szintnél pontosabbat soha.

## 5. Ártár — ár-adatréteg és „a te inflációd”

A lyuk: a StatData megmondja, mennyi az infláció; azt senki, mennyi a TE kosarad. Forrásjelölt: a GVH online
Árfigyelője. **Az első lépés kizárólag ellenőrzés:** van-e gépi hozzáférés vagy letöltés, és mit enged a felhasználási
feltétel. Jelentsd a Kommandantnak; építeni csak az igenje után. Ha megy: napi ár terméken és láncon; kereszt a
Kasszával (mit vettél) és a StatDatával (hivatalos CPI) → személyes infláció, és a kosár legolcsóbb boltja aznap.

## 6. Emberek — személyréteg

Mindenki, akivel a Kommandantnak dolga van: utolsó kapcsolat, nyitott ígéretek mindkét irányban, előzmény egy hívás
vagy találkozó előtt. Forrás: levelezés, naptár, a `05` adattára, a Tanú (`11`). Személyes adat: CSAK Claude-modell
látja, kínai modell soha; a tudásbázis `kapcsolat_*` jegyzetei a gépen maradnak. A névegyezés csapdája ismert
(György László ≠ Tóth Gy. László): azonos nevűek külön rekord, bizonytalan egyezésnél kérdés.

## 7. Fül — az élet kimondott fele

Megbeszélés vagy hívás felvétele → átirat → teendők → tudásbázis. Ma a capture csak a levelet és a naptárat látja.
A hangbemenet a `11` mérésére épül (ugyanaz a felismerő). A felvételt a Kommandant indítja kifejezetten; magától
semmi nem hallgat. A teendők az `action_drafts`-ba mennek javaslatként.

## 8. Pult — a saját termékek telemetriája

Ki lépett be a Lexonomicsba, mit kerestek, Echolot-forgalom, hibák, regisztrációk — a rendszer ma a világot látja, a
saját felhasználóit nem. Termékenként egy kis, csak olvasó végpont összesített számokkal (személyes adat nélkül), és
egy `pult` eszköz. Ez egyben Faber érzékelője (`09`): a hibák és a visszaesések kérelemmé válhatnak.

## 9. Ház — a saját fizikai világ

Otthoni érzékelők és kamera (fagy, áramszünet, ajtó). Csak akkor kezdd el, ha a Kommandant megmondja, milyen eszköze
van; eszköz nélkül nincs mit bekötni.

## Közös elfogadás minden rétegre

- A réteg eszköze forrást és időpontot ad minden számhoz; az elérhetetlen forrás „ismeretlen”, nem üres és nem nulla.
- A Feldwebel eszközkategóriája halasztva töltődik; a `test_karcsu` plafonja nem sérül.
- Három valódi kérdés a Kommandanttól, mindegyik regressziós próba lesz.
