---
name: jogi-beadvany
description: Jogi beadvány, fellebbezés vagy kérelem vázlata a tényállásból: határidő elöl, forrásolt jogszabályhely, Word-vázlat követett változással.
kulcsszavak: !beadvany, !fellebbez, !jogorvoslat, !fizetesi meghagyas, kerelem, kerelm, hatarozat, vegzes, birsag, hatarido
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Jogi beadvány

A Kommandant jogász. A Bridge vázlatot ír; a döntés, az aláírás és a beküldés a Kommandanté. Kéretlen kockázatelemzés nincs.

## 1. Az irat és a határidő
1. Olvasd be az iratot: a `[Melléklet #ID]` blokk Studio-file_id-je, levélből `read_gmail_attachment`, a gépéről `helyi_fajl`. A fotót vagy a szkennelt oldalt a `studio` `digitize`-a alakítja Word-dokumentummá.
2. Írd le 2–3 mondatban: mi ez az irat, ki kinek küldte, mit akar.
3. A határidő áll elöl: a dátum, és az, honnan számít (kézbesítés, közlés). A határidő szabályát a `lexonomics` adja, jogszabályhellyel. Ha a kézbesítés napja hiányzik, ne találd ki: kérdezd meg.
4. Ajánld fel a naptárt: `calendar_create`, egész napos esemény a határidő napjára, „⏰ Határidő: <mi>”, a leírásban a forrás, `reminder_minutes=[3780, 900]`. Ez javaslat: a Kommandant igenje írja be.

## 2. Tényállás és kérelem
1. Tényállásból indulj, nem paragrafusból: ki, mit, mikor, mi a sérelem, mit akar elérni a Kommandant. A gép fordítja jogintézményre és hivatkozásra.
2. Ha egy döntő tény hiányzik, kérdezz: legfeljebb 3 kérdés, számozva. Amit a meglévőből már tudsz, azt előbb mondd el.
3. Egyszerű kérdésre előbb egyszerű válasz (igen/nem, mennyi, meddig), utána az indok, végül a bonyolultabb részletek.

## 3. Forrás
1. Minden jogi szabályt (határidő, illetékesség, jogorvoslat, bírság, illeték, kedvezmény) a `lexonomics`-ban nézz meg (search, provision), és add meg a forrást: jogszabályhely, döntés száma, link. Ne ígérd, hogy majd megnézed: nézd meg most.
2. Szó szerinti idézet előtt `verify_citation`.
3. Hivatalos lapban megjelent döntés, kinevezés, közlemény: `magyar_kozlony`, lapszámmal és oldallal.
4. A kulcsszám (határidő, díj, illeték, plafon) a lényeg: soha nem marad ki, és nem homályos. Gyakran mellékletben vagy táblázatban áll: ott is keresd.
5. „Nem talált” nincs. A hiány állítás, forrással: mit néztél meg, mi nincs benne, milyen állapot szerint.

## 4. A vázlat a Studióban
1. A beadvány Word-dokumentum a `studio`-ban. Szerkezet: címzett hatóság vagy bíróság, <ügyszám>, beadványozó (<a Kommandant neve>), a kérelem egy mondatban, tényállás, jogi indokolás forrással, bizonyítékok és mellékletek listája, keltezés, az aláírás helye.
2. Meglévő iratot vagy korábbi vázlatot a `wordcraft` szerkeszt, követett változással és megjegyzéssel (author="Claus"). A Kommandant fogadja el vagy veti el.
3. Kijelentő mondatok: „a határozat jogszabálysértő, mert…”. Ahol az állítás feltételes, a feltételt mondd ki. Rövid, egyértelmű mondatok, név a névmás helyett.
4. Formázva készüljön (címsor, számozott pontok). Átadás előtt `validate_document`; a hibát javítsd, és ellenőrizd újra.
5. A válaszban az edit_url és a határidő. Telefonra `telegram_fajl`.

## 5. Ami a Kommandanté
A beküldés (`bongeszo`, Ügyfélkapu, `send_email`) kifelé ható lépés: a bizalmi kapu és a Kommandant kifejezett igenje dönt. A vázlat nem jóváhagyás. A Bridge nem ír alá, és nem tesz nyilatkozatot a Kommandant nevében.
