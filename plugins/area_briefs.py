"""NYELVTERÜLETI MAKRÓ-BRIEFEK — 12 kiadás, mindegyik a SAJÁT országával.

MIÉRT ÍGY (Kommandant, 2026-08-31)
----------------------------------
"A magyarra vonatkozó politikai és gazdasági adatok nem fognak egy törököt
érdekelni — vagy épp egy olaszt. Őt a sajátja érdekelné."
"A globális rész közös, de a nyelvterületi rész különböző."

Ezért NEM egy brief tizenkét fordítása készül, hanem tizenkét kiadás:
  * HAZAI blokk — a nyelvterület saját országának makró-számai,
  * KÖZÖS horgony — eurózóna + USA, minden kiadásban ugyanaz, hogy a hazai
    szám viszonyítható legyen.

MIÉRT NULLA LLM
---------------
Ebben a briefben csak SZÁMOK és CÍMKÉK vannak. A számok nyelvfüggetlenek; a
címkéket az Echolot 12 nyelvű, kézzel írt `t()` szótára adja. Modell nem kell
hozzá — és ez nem csak olcsóbb, hanem BIZTONSÁGOSABB is: egy táblázat, amit
nem modell tölt ki, nem tud kitalálni egy sort.
(Ma reggel épp ez történt a Telegram-válaszban: a modell két jegybankot
hozzáírt egy háromsoros tool-válaszhoz, mindkettőt rosszul.)

MIÉRT EGY HÍVÁS
---------------
A `get_macro_panel` ország × mutató mátrixot ad EGY kérésre, cellánként
forrással, időszakkal és MÉRTÉKEGYSÉGGEL. Tizenkét kiadás adata így egyetlen
StatData-hívás — nem tizenkettő, és nem 12×N.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger("bridge.area_briefs")

#: Meddig tartható meg a TEGNAPI hazai blokk, ha a mai futás üresen jön.
#: ⚠️ MÉRT INCIDENS (2026-09-07): 09-06-ig mind a 12 kiadás hazai blokkja
#: teljes volt (hu=12 mutató), 09-07 04:43-kor MIND kinullázódott — egyetlen
#: átmeneti panel-bukás miatt. A kód 09-01 óta változatlan volt, tehát nem
#: regresszió: a rendszer NEM VOLT ELLENÁLLÓ. A rossz futás felülírta a jót,
#: és a `load_area_brief` mindig a legutolsó sort veszi, tehát a termék
#: tartósan csonka maradt, amíg valaki észre nem vette.
#:
#: A makró-adat HAVI/NEGYEDÉVES ütemű, és minden cella hordozza a saját
#: `period`-ját — egy-két nap csúszás az olvasó számára láthatatlan, egy üres
#: táblázat viszont nagyon is látható. Ezért a tegnapi adat megtartása a
#: helyes válasz. De NEM korlátlanul: e fölött inkább legyen üres, mint
#: észrevétlenül elavult.
HOME_MEGTARTAS_NAP = float(os.environ.get("AREA_HOME_STALE_MAX_DAYS", "7") or 7)

#: nyelv → a kiadás SAJÁT országa. Ahol nincs megbízható hazai forrás, üres:
#: az a kiadás CSAK a közös horgonyt kapja. A bevallott hiány jobb, mint egy
#: találati listából szedett szám (mérve 2026-08-31: ru/uk web-keresés vagy
#: semmi).
AREA_COUNTRY: dict[str, str] = {
    "hu": "HU", "de": "DE", "es": "ES", "fr": "FR", "it": "IT",
    "pl": "PL", "el": "GR", "tr": "TR", "zh": "CN", "en": "GB",
    "ru": "", "uk": "",
}

#: A HAZAI blokk mutatói, megjelenítési sorrendben. Ami egy országra nem
#: oldódik fel, az egyszerűen kimarad — nem lesz üres sor, és nem lesz
#: helyettesítő szám sem.
HOME_INDICATORS = ("cpi", "core_cpi", "policy_rate", "unemployment",
                   "gdp_growth", "bond_yield_10y", "wages", "gov_debt",
                   "house_prices", "retail_trade", "industrial_production")

#: OPCIONÁLIS hazai mutatók: megjelennek, ahol vannak, de a hiányuk NEM hiány.
#:
#: Kommandant, 2026-08-31: "tegyük hozzá a magyarokhoz a szar saját KSH-s
#: adatokat is." — a harmonizált marad a mérce (mert csak az hasonlítható
#: össze a 12 kiadás között), de a HAZAI olvasó a saját statisztikai hivatala
#: számát látja a hírekben, és a kettő MESSZE eltérhet:
#:     HU maginfláció, harmonizált (Eurostat HICP): 3,7%
#:     HU maginfláció, nemzeti     (KSH):           1,9%
#: Mindkettő igaz — MÁS KOSÁR. Ha csak az egyiket mutatnánk, az olvasó azt
#: hinné, tévedünk; ha címke nélkül mutatnánk mindkettőt, azt, hogy egyikük
#: hibás. Ezért külön mutatónév és külön sor.
#:
#: Miért nem kerülnek a `gaps`-be: nemzeti maginfláció-sorozat CSAK ott van,
#: ahol a hivatal külön közli (mérve: HU, FR, IT). Ha ezt hiányként
#: jelentenénk, kilenc kiadás kapna egy örökre kitölthetetlen hiánysort — a
#: hiánylista pedig pontosan attól hasznos, hogy MEGJAVÍTHATÓ dolgokat sorol.
HOME_OPTIONAL = ("core_cpi_national",)

#: A KÖZÖS horgony — szűkebb, mert viszonyítás, nem önálló szemle.
ANCHOR_COUNTRIES = ("EA", "US")
ANCHOR_INDICATORS = ("cpi", "core_cpi", "policy_rate", "unemployment")


# ══════════════════════════════════════════════════════════════════════════
# NAPI PIACI RÉTEG — ENÉLKÜL A BLOKK NEM NAPI, HANEM HAVI
# ══════════════════════════════════════════════════════════════════════════
#
# Kommandant, 2026-08-31: "ez a Brief lényegében a hét minden napján
# megjelenhet ugyanezzel — ugyanis nem rendelkezik aktuális információval …
# a statok gyorstájékoztatók előző havi adatait taglalja. Másrészt nincs
# nemzetközi része."
#
# Igaza volt, és a kritika PONTOS. A makró-táblázat júliusi CPI-t, Q2 GDP-t
# és Q1 béreket mutat: ugyanez a szöveg augusztus 5. és 25. között bármelyik
# nap megállta volna a helyét. Egy NAPI briefben kell lennie valaminek, ami
# MA más, mint tegnap volt — és a havi statisztikai kiadványokban ilyen
# nincs.
#
# A Telegramra menő Economic Brief azért napi, mert PIACI adatai vannak:
# deviza, tőzsdeindexek, olaj, arany, hozamok, VIX. Ugyanez hiányzott innen.
#
# A VÁLTOZÁS GÉPI. A yfinance `price` és `previous_close` mezőt is ad, tehát
# a napi elmozdulás SZÁMOLHATÓ — nem a modell mondja meg, hanem a két szám.
# Ugyanaz az elv, mint a makró-nyilaknál.

#: A KÖZÖS piaci blokk — mind a 12 kiadásban UGYANAZ. Ez a "nemzetközi rész",
#: ami eddig hiányzott: nem viszonyítási pont a hazai számok mellett, hanem
#: önálló világgazdasági kép.
MARKET_GLOBAL: tuple[tuple[str, str], ...] = (
    # ⚠️ 6 → 19 ESZKOZ (Kommandant, 2026-09-01: "MEG MINDIG KEVES — tehat
    # TOBB informacio kell"). Hat szammal nem lehet piaci kepet festeni:
    # harom kontinens reszvenypiaca, hat nyersanyag, harom deviza, ket
    # hozam es a bitcoin egyutt mar ELLENTMONDHAT egymasnak — es a szemle
    # ereje pont abbol jon, ha van mit egymashoz merni.
    # Mind a 19 MERVE el (2026-09-01).
    # ── reszvenypiacok, harom kontinens ───────────────────────────────
    ("sp500",        "^GSPC"),
    ("nasdaq",       "^IXIC"),
    ("russell2000",  "^RUT"),
    ("stoxx50",      "^STOXX50E"),
    ("nikkei",       "^N225"),
    ("hangseng",     "^HSI"),
    # ── kockazat ──────────────────────────────────────────────────────
    ("vix",          "^VIX"),
    # ── nyersanyagok ──────────────────────────────────────────────────
    ("oil_wti",      "CL=F"),
    ("oil_brent",    "BZ=F"),
    ("gas",          "NG=F"),
    ("gold",         "GC=F"),
    ("silver",       "SI=F"),
    ("copper",       "HG=F"),
    # ── deviza ────────────────────────────────────────────────────────
    ("eur_usd",      "EURUSD=X"),
    ("usd_jpy",      "JPY=X"),
    ("dxy",          "DX-Y.NYB"),
    # ── kamat + kripto ────────────────────────────────────────────────
    ("us_10y",       "^TNX"),
    ("us_30y",       "^TYX"),
    ("us_2y",        "^FVX"),
    ("bitcoin",      "BTC-USD"),
    # ── SZELESSEG: a Yahoo NEM ad advance/decline-t, uj csucs/melypont
    #    szamot, sem put/call ratat (mind a 15 szimbolum MERVE halott:
    #    ^ADD ^ADV ^DECL ^TRIN ^TICK ^NAHL ^BPSPX ^CPC …). Helyette az
    #    EGYENSULYOZOTT index a kapitalizacio-sulyozott ellen: ha az
    #    egyensulyozott alulteljesit, a piacot nehany nagy papir tartja.
    ("sp500_ew",     "^SPXEW"),
    # ── VOLATILITAS-KOMPLEXUM: nem csak a reszvenye ──────────────────
    ("move",         "^MOVE"),   # kotvenypiaci volatilitas
    ("ovx",          "^OVX"),    # olaj-volatilitas
    ("gvz",          "^GVZ"),    # arany-volatilitas
    # ── KOCKAZATI ETVAGY devizaban ───────────────────────────────────
    ("eur_chf",      "EURCHF=X"),
    ("aud_usd",      "AUDUSD=X"),
)

#: ⚠️ A YAHOO `name` MEZOJE HAZUDIK A ^MOVE-RA: "Northern Trust iBoxx
#: 5-Year Tar"-t ad vissza. Merve. Ezert a nevet MI adjuk, nem a szolgaltato.
INSTRUMENT_FELIRAT = {
    "move": "ICE BofA MOVE (kotvenypiaci volatilitas)",
    "ovx": "CBOE olaj-volatilitas (OVX)",
    "gvz": "CBOE arany-volatilitas (GVZ)",
    "sp500_ew": "S&P 500 egyensulyozott",
    "us_2y": "amerikai 5 eves hozam",
}

#: SZEKTOROK — a szelesseg masodik merteke: hany szektor zold. Nem kerulnek
#: a fo tablazatba (11 sor elnyomna), csak az OSSZESITESUK megy a promptba.
MARKET_SECTORS: tuple[tuple[str, str], ...] = (
    ("energia", "XLE"), ("technologia", "XLK"), ("egeszsegugy", "XLV"),
    ("ciklikus", "XLY"), ("nem_ciklikus", "XLP"), ("penzugy", "XLF"),
    ("ingatlan", "XLRE"), ("alapanyag", "XLB"), ("ipar", "XLI"),
    ("kozmu", "XLU"), ("kommunikacio", "XLC"),
)

#: A HAZAI piaci blokk kiadásonként. Mérve 2026-08-31, mind él.
#: ⚠️ Magyarországra a `^BUX` és a `BUX.BD` is HALOTT a Yahoo-n (STALE / not
#: found), ezért a legnagyobb tőzsdei papír áll helyette. Oroszra az
#: `IMOEX.ME` szintén halott — az ru/uk kiadásnak amúgy sincs hazai országa.
MARKET_HOME: dict[str, tuple[tuple[str, str], ...]] = {
    # ⚠️ A BUX a StatData `bet_index` tooljabol jon (lasd `INDEX_TOOL_HOME`),
    # mert annak nincs elo Yahoo-szimboluma. A negy blue chip MELLETTE all.
    "hu": (("stocks_otp", "OTP.BD"), ("stocks_mol", "MOL.BD"),
           ("stocks_richter", "RICHT.BD"), ("stocks_mtel", "MTEL.BD"),
           ("fx_eur", "EURHUF=X")),
    "de": (("index_dax", "^GDAXI"), ("stocks_sap", "SAP.DE"),
           ("stocks_siemens", "SIE.DE"), ("stocks_allianz", "ALV.DE")),
    "it": (("index_ftsemib", "FTSEMIB.MI"), ("stocks_enel", "ENEL.MI"),
           ("stocks_eni", "ENI.MI"), ("stocks_intesa", "ISP.MI")),
    "fr": (("index_cac", "^FCHI"), ("stocks_lvmh", "MC.PA"),
           ("stocks_total", "TTE.PA"), ("stocks_sanofi", "SAN.PA")),
    "es": (("index_ibex", "^IBEX"), ("stocks_santander", "SAN.MC"),
           ("stocks_iberdrola", "IBE.MC"), ("stocks_inditex", "ITX.MC")),
    "pl": (("index_wig20", "WIG20.WA"), ("stocks_pko", "PKO.WA"),
           ("stocks_orlen", "PKN.WA"), ("stocks_pzu", "PZU.WA"),
           ("fx_eur", "EURPLN=X")),
    "el": (("index_athex", "GD.AT"), ("stocks_alpha", "ALPHA.AT"),
           ("stocks_ete", "ETE.AT"), ("stocks_ote", "HTO.AT")),
    "tr": (("index_bist", "XU100.IS"), ("stocks_isctr", "ISCTR.IS"),
           ("stocks_kchol", "KCHOL.IS"), ("stocks_tcell", "TCELL.IS"),
           ("fx_usd", "USDTRY=X")),
    "zh": (("index_sse", "000001.SS"), ("stocks_icbc", "601398.SS"),
           ("stocks_moutai", "600519.SS"), ("stocks_petrochina", "601857.SS"),
           ("fx_usd", "USDCNY=X")),
    "en": (("index_ftse", "^FTSE"), ("stocks_shell", "SHEL.L"),
           ("stocks_astrazeneca", "AZN.L"), ("stocks_hsbc", "HSBA.L"),
           ("fx_usd", "GBPUSD=X")),
    "ru": (),
    "uk": (),
}

#: Melyik jegyzeshez kerjunk TORTENETET is. A tavlat (1h/1ho/3ho) ertekes,
#: de minden tickerre lekerni MEGDUPLAZNA a hivasokat — es a teljes futas
#: mar igy is a hataron van. Az INDEXEK es a globalis eszkozok kapjak meg;
#: az egyedi reszvenyeknel a napi mozgas a lenyeg.
def _kell_tavlat(cimke: str) -> bool:
    return not cimke.startswith("stocks_")


#: Kiadások, ahol a hazai INDEX nem a yfinance-ről jön, hanem sajat
#: StatData-toolbol. Ma egy ilyen van; a szerkezet viszont keszen all, ha
#: mas tozsdenel is kiderul, hogy a Yahoo nem viszi.
INDEX_TOOL_HOME: dict[str, tuple[str, str, dict]] = {
    "hu": ("index_bux", "bet_index", {"index": "BUX"}),
}


#: A piaci jegyzések memória-cache-e. A tőzsde percenként mozog, de egy napi
#: briefhez a tíz perces frissesség bőven elég — és megvéd attól, hogy tizenkét
#: kiadás tizenkétszer kérje le ugyanazt a hat globális tickert.
_MARKET_CACHE: dict[str, tuple[float, dict]] = {}
_MARKET_TTL = 600.0


async def fetch_quote(statdata_call, symbol: str) -> dict | None:
    """Egy jegyzés + a NAPI VÁLTOZÁS. Sose dob; hibánál None.

    A változás a `price` és a `previous_close` hányadosa — gépi szám, nem
    modell-állítás. Ha bármelyik hiányzik, a `change_pct` None marad, és a
    megjelenítés nem rajzol irányt: a "nem tudom" itt is teljes értékű.
    """
    import time as _t
    hit = _MARKET_CACHE.get(symbol)
    if hit and (_t.time() - hit[0]) < _MARKET_TTL:
        return hit[1]
    try:
        res = await statdata_call("yfinance", {"symbol": symbol, "action": "quote"})
        if isinstance(res, str):
            res = json.loads(res)
    except Exception as e:  # noqa: BLE001
        logger.warning("piaci jegyzes (%s) elbukott: %s", symbol, e)
        return None
    if not isinstance(res, dict) or res.get("error") or res.get("price") is None:
        logger.info("piaci jegyzes (%s) ures: %s", symbol,
                    str((res or {}).get("error"))[:90])
        return None
    ar, elozo = res.get("price"), res.get("previous_close")
    valtozas = None
    try:
        if elozo:
            valtozas = round((float(ar) / float(elozo) - 1.0) * 100.0, 2)
    except (TypeError, ValueError, ZeroDivisionError):
        valtozas = None
    ki = {"symbol": symbol, "name": res.get("name") or symbol,
          "price": ar, "prev_close": elozo, "change_pct": valtozas,
          "currency": res.get("currency"),
          # ⚠️ AZ 52 HETES SAV NELKUL A MAI SZAM NEM MOND SEMMIT. Egy 15,02-es
          # VIX onmagaban ures adat; hogy az az EVES SAV ALJAN van, mar allitas
          # a piac allapotarol. Enelkul a szemle felsorolas marad.
          "low_52w": res.get("52w_low"), "high_52w": res.get("52w_high"),
          "as_of": res.get("last_trade_at")}
    _MARKET_CACHE[symbol] = (_t.time(), ki)
    return ki


async def fetch_tavlat(statdata_call, symbol: str) -> dict | None:
    """1 HETES es 1 HAVI valtozas — a napi mozgas ONMAGABAN nem elemzes.

    ⚠️ EZ A KULCS A "KEVES" PANASZRA (Kommandant, 2026-08-31). Egy "az olaj
    ma 3,49%-kal emelkedett" mondat leiras; egy "ma 3,49%, egy honap alatt
    12%" mondat ALLITAS a trendrol — es abbol mar lehet kerdezni, hogy a mai
    nap folytatas-e vagy fordulat. Ket szambol nem lesz elemzes, harombol
    igen.
    """
    import time as _t
    kulcs = f"hist:{symbol}"
    hit = _MARKET_CACHE.get(kulcs)
    if hit and (_t.time() - hit[0]) < _MARKET_TTL:
        return hit[1]
    try:
        res = await statdata_call("yfinance", {"symbol": symbol,
                                              "action": "history",
                                              "period": "3mo", "interval": "1d"})
        if isinstance(res, str):
            res = json.loads(res)
    except Exception as e:  # noqa: BLE001
        logger.info("tavlat (%s) elbukott: %s", symbol, e)
        return None
    import math
    sorok = (res or {}).get("data") or []
    # ⚠️ NaN-SZURES, ES EZ NEM ELOVIGYAZATOSSAG.
    #
    # ⚠️⚠️ AZ ELSO MAGYARAZATOM ROSSZ VOLT, ES A KOMMANDANT FOGTA MEG:
    # "unnepnapokat" irtam ide, holott 2026-08-31 HETFO volt. MEGMERVE: az
    # OTP.BD harom honapos soraban PONTOSAN EGY hianyzo zaroar van, es az az
    # UTOLSO sor — a MEG FUTO kereskedesi nap (`open=nan`, de
    # `volume=489584`). A yfinance a le nem zart napot NaN zaroarral adja.
    # Tehat nem unnepnap: a MAI nap az, ami nincs kesz.
    # (A "hihető magyarazat meres helyett" ma tobbszor is megfogott — ezert
    # all itt a MERES, nem a feltevés.)
    #
    # A szazalekszamitas a NaN-bol NaN-t ad —
    # az pedig BENNMARAD a payloadban, mert a `json.dumps` alapertelmezesben
    # elfogadja.
    #
    # ELESBEN EZ TORTENT (2026-09-01): a Starlette JSONResponse
    # `allow_nan=False`-szal kodol, tehat a `/api/brief/area/hu` HTTP 500-at
    # adott — CSAK a magyarra, mert csak ott vannak egyedi RESZVENYEK, a tobbi
    # kiadasban index all. Az Echolot orankenti frissitoje igy tizenegy
    # kiadast frissitett es a magyart kihagyta; a lapon a tobbi nyelven ott
    # volt a napi szoveg, magyarul nem.
    def _szam(x):
        try:
            f = float(x)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None

    zarok = [z for z in (_szam(r.get("close")) for r in sorok) if z is not None]
    if len(zarok) < 6:
        return None

    def _valt(n: int):
        if len(zarok) <= n or not zarok[-1 - n]:
            return None
        e = (zarok[-1] / zarok[-1 - n] - 1) * 100
        return round(e, 2) if math.isfinite(e) else None

    ki = {"w1": _valt(5), "m1": _valt(21), "m3": _valt(len(zarok) - 1)}
    ki = {k: v for k, v in ki.items() if v is not None}
    if not ki:
        return None
    _MARKET_CACHE[kulcs] = (_t.time(), ki)
    return ki


#: Szferak, ahonnan a piaci hireket huzzuk. Az Echolot forrasai kozott ott
#: van a CNBC, az Investing.com, a Seeking Alpha es a Bloomberg HT.
#:
#: ⚠️ A StreetAccount (Kommandant kerdezte) NEM epitheto be: FactSet-termek,
#: elofizeteses, nincs nyilvanos feedje. Ami helyette van, az a fenti nevsor.
#: ⚠️ EGY SZFERA, NEM LISTA. Merve 2026-09-01, harom kulon hibaval:
#:   1. A `global_business` szfera NEM LETEZIK (a regiszterben 106 szfera van,
#:      ez nincs kozottuk) — a lekeres rá nullat ad.
#:   2. `query` mellett az `echolot_query` CSAK AZ ELSO szferat hasznalja
#:      (`sphere_list[0]`), tehat a vesszos listam csendben egyetlen szferara
#:      szukult. Az API a vesszos listat amugy is elutasitja: 0 talalat.
#:   3. A `global_press` NEM piaci szfera — kamionbaleset, "cutest arrivals".
#: A merheto hatas ORIASI: a "copper" szfera nelkul rezt lopo tolvajokat es
#: egy alpesi bobpalya-balesetet hoz; `global_economy`-val 10/10 piaci
#: talalatot (Bloomberg, COPX, Rio Tinto).
GLOBAL_NEWS_SPHERE = "global_economy"

#: A HAZAI eszkozok sajat szferabol jonnek, ahol van ilyen. Merve: a "BUX"
#: `global_economy`-val NULLA talalat, `hu_economy`-val 8/8 tiszta
#: (PrivatBankar, TozsdeForum, Portfolio, Penzcentrum). Az "OTP" pedig
#: szfera nelkul Aadhaar-OTP-t es bankkartya-OTP-t hoz.
HOME_NEWS_SPHERE = {"hu": "hu_economy"}

#: Ezek a kifejezesek RITKAK — nekik hosszabb ablak kell. Merve (d1/d2/d3):
#: Treasury yield 3/4/4, ECB 11/15/25.
SZELES_ABLAK = {"us_10y", "us_30y", "eur_usd"}

#: A NAP ATFOGO lekerdezesei. TOBB rovid, ESEMENYT leiro kifejezes — merve
#: 2026-09-01:
#:   "close lower" → 2/2 talalat, mindketto pont ez: "US stocks close lower
#:                   as oil prices…"
#:   "stocks fell" → 2/2: "U.S. Stocks Fall as Iran War Inflation Heats Up"
#:   "Wall Street" → 6, koztuk "Wall Street apre in calo, Dj -0,56%"
#:   "selloff"     → 6, elso: "Treasury Selloff Sends Yields Jumping"
#: ⚠️ A korabbi egyetlen "stocks" horgony TIPPEKET hozott: "Software Is Back:
#: 5 Stocks To Buy", "4 Stocks to Go ALL IN September 2026‼️". Egy esemenyt
#: leiro IGE (fell, close, selloff) esemenyt talal; egy fonev (stocks)
#: ajanlocikket.
BROAD_NEWS_QUERIES = ("close lower", "stocks fell", "Wall Street", "selloff")

#: ⚠️ ES A VALODI GAZDASAGI HIREK (Kommandant, 2026-09-01: "hozza be a rendes
#: gazd/piaci hireket is, nyilvanvaloan szukseges ez is").
#: Az eddigi lekeres CSAK ESZKOZOKROL kerdezett — arrol, ami mozgott. De egy
#: kamatdontes, egy inflacios adat vagy egy vamhatarozat MAGA a hir, akkor is,
#: ha aznap egyetlen szam sem mozdult miatta. Merve (sphere=global_economy):
#:   "inflation"       → 50 talalat, piaci (Bloomberg ECB, nemet CPI)
#:   "Federal Reserve" → 50, tiszta (Bloomberg Markets, CNBC, RealClearMarkets)
#:   "ECB"             → 11/15/25 (Bloomberg Economics, FT) — 3 napos ablak
THEMATIC_NEWS: tuple[tuple[str, int], ...] = (
    ("inflation", 2), ("Federal Reserve", 2), ("ECB", 3),
    ("interest rate", 2), ("central bank", 3), ("OPEC", 3),
    ("tariffs", 2), ("earnings", 2),
)

#: Cim-mintak, amikbol VELEMENY/AJANLAS latszik, nem esemeny. A talalatot NEM
#: dobjuk el — a Kommandant dontese (2026-09-01): "a befektetesi tippek is
#: elofordulhatnak, de JELEZNI KELL, hogy ezek befektetesi tippek hirekbol".
#: Egy megjelolt velemeny hasznos (mutatja, mirol beszel a piac); egy
#: megjeloletlen velemeny TENYNEK latszik.
_VELEMENY_MINTAK = (
    "stocks to buy", "to buy", "to sell", "best stocks", "top picks",
    "top stocks", "should you buy", "go all in", "strong buy", "buy now",
    "undervalued", "overvalued", "price target", "rating", "upgrade",
    "downgrade", "deserves a", "why i", "my top", "picks for", "watchlist",
    "outlook for", "forecast", "prediction", "could run", "set to soar",
    "best etf", "dividend picks",
)
_VELEMENY_FORRASOK = ("seeking alpha", "zacks", "motley fool", "投资建议",
                      "insider monkey", "benzinga insights")


def _hir_tipus(cim: str, forras: str) -> str:
    """Esemeny vagy velemeny? A megkulonboztetes az OLVASOE.

    Egy "5 Stocks To Buy" cim nem arrol szol, MI TORTENT, hanem arrol, mit
    AJANL valaki. Ha a szemle ezt tenykent idezi, befektetesi tanacsot ad
    egy hirportal nevében — ami se nem igaz, se nem tisztesseges.
    """
    c = (cim or "").lower()
    f = (forras or "").lower()
    # ⚠️ A FORRAS ONMAGABAN NEM DONTHET. Az elso valtozat a Seeking Alpha
    # minden cikket velemenynek jelolte — igy a "German Inflation Edges Up In
    # August" TENYKOZLES kapott ⟨OPINION⟩ cimket. Egy esemenyt velemenynek
    # belyegezni ugyanolyan hiba, mint forditva: az elso elrejti a hirt, a
    # masodik tanacsot ad tenykent.
    # A CIM dont; a forras csak SULYOSBIT, ha a cim maga is gyanus.
    if any(m in c for m in _VELEMENY_MINTAK):
        return "opinion"
    # velemeny-forrasnal eleg egy gyengebb jel is (elso szemely, kerdojel)
    if any(m in f for m in _VELEMENY_FORRASOK) and (
            c.startswith(("why ", "is ", "should ", "can ", "will "))
            or c.endswith("?") or " my " in c or c.startswith("i ")):
        return "opinion"
    return "event"

#: ⚠️ LEGFELJEBB KET SZO. Az FTS a tobbszavas kifejezest ES-kapcsolatnak
#: veszi: az "S&P 500 Wall Street stocks equities" NULLA talalatot adott.
#: Merve: tobbszavas → 0, "oil" → 5, "crude oil" → 5. A hosszabb kerdes nem
#: pontosabb, hanem URES.
#:
#: A kulcsszavak MERT valasztasok (2026-09-01):
#:   "Hang Seng" → 3/4/4 talalat, fele nem is tozsdei → "Hong Kong stocks"
#:   "Russell"   → keves → "small caps"
#:   "yen"       → 8/8 tiszta (Bessent/BOJ, Bloomberg)
#:   "Treasury yield" → 4/4, a legjobb pontossag, de ritka: 3 napos ablak
NEWS_QUERY: dict[str, str] = {
    "sp500": "Wall Street", "nasdaq": "Nasdaq", "russell2000": "small caps",
    "stoxx50": "Euro Stoxx", "nikkei": "Nikkei", "hangseng": "Hong Kong",
    "vix": "volatility",
    "oil_wti": "crude oil", "oil_brent": "Brent", "gas": "natural gas",
    "gold": "gold", "silver": "silver", "copper": "copper",
    "eur_usd": "euro dollar", "usd_jpy": "yen", "dxy": "dollar index",
    "us_10y": "Treasury yield", "us_30y": "long bond", "us_2y": "short end",
    "bitcoin": "bitcoin", "sp500_ew": "market breadth", "move": "bond volatility",
    "ovx": "oil volatility", "gvz": "gold volatility",
    "eur_chf": "Swiss franc", "aud_usd": "Australian dollar",
    "index_bux": "BUX", "index_dax": "DAX", "index_ftse": "FTSE",
    "index_cac": "CAC", "index_ibex": "IBEX", "index_ftsemib": "Piazza Affari",
    "index_wig20": "WIG20", "index_athex": "Χρηματιστήριο",
    "index_bist": "Borsa Istanbul", "index_sse": "上证",
    "stocks_otp": "OTP", "stocks_mol": "MOL", "stocks_richter": "Richter",
    "stocks_mtel": "Magyar Telekom", "stocks_sap": "SAP",
    "stocks_siemens": "Siemens", "stocks_allianz": "Allianz",
    "stocks_lvmh": "LVMH", "stocks_total": "TotalEnergies",
    "stocks_sanofi": "Sanofi", "stocks_enel": "Enel", "stocks_eni": "Eni",
    "stocks_intesa": "Intesa", "stocks_santander": "Santander",
    "stocks_iberdrola": "Iberdrola", "stocks_inditex": "Inditex",
    "stocks_pko": "PKO", "stocks_orlen": "Orlen", "stocks_pzu": "PZU",
    "stocks_alpha": "Alpha Bank", "stocks_ete": "Εθνική", "stocks_ote": "OTE",
    "stocks_isctr": "İş Bankası", "stocks_kchol": "Koç",
    "stocks_tcell": "Turkcell", "stocks_icbc": "工商银行",
    "stocks_moutai": "茅台", "stocks_petrochina": "中国石油",
    "stocks_shell": "Shell", "stocks_astrazeneca": "AstraZeneca",
    "stocks_hsbc": "HSBC",
}


def _mozgatok(market: dict, db: int = 8) -> list[str]:
    """A nap LEGNAGYOBB elmozdulasai — errol kerdezunk hirt.

    ⚠️ AZONOS SULY (Kommandant, 2026-09-01): "a magyar ES nemzetkozi MINDEN
    SZEMPONTBOL AZONOS SULLYAL kell latba esnie". Az elso valtozat 1,4x
    elonyt adott a hazai piacnak azzal az indoklassal, hogy "egy magyar
    olvasonak az OTP esese fontosabb" — ez viszont ELDONTOTTE volna helyette,
    mi a fontos. A nap legnagyobb elmozdulasa szamit, barhol tortent.
    """
    tetelek = []
    for resz in ((market or {}).get("global") or {},
                 (market or {}).get("home") or {}):
        for kulcs, q in resz.items():
            v = q.get("change_pct")
            if isinstance(v, (int, float)) and kulcs in NEWS_QUERY:
                tetelek.append((abs(v), kulcs))
    tetelek.sort(reverse=True)
    return [k for _, k in tetelek[:db]]


async def fetch_piaci_hirek(echolot_query, lang: str, market: dict | None = None,
                            limit: int = 26) -> list:
    """CELZOTT piaci hirek: arrol, ami ma mozgott. Sose dob.

    ⚠️ A HIR MEGVALTOZTATJA A SZABALYT. Amig a pulzus csak szamokat latott,
    a promptban abszolut tilalom allt az ok kimondasara — helyesen, mert nem
    volt mibol. Hirekkel okot mondani SZABAD, de kizarolag olyat, ami egy
    cimben BENNE VAN.

    A parameterek MIND MERESBOL valok (2026-09-01, 40 hivas):
      * EGY szfera hivasonkent — a lista nem mukodik (lasd fent),
      * `days=2` (a ritka kifejezeseknek 3): a d1 tul szuk, a d7 elavult,
      * `limit` legfeljebb 50 — a szerver ott vag, a 100 sose ad tobbet,
      * `language` URESEN: az `en`-szures a Nikkei talalatait 22-rol 12-re
        vitte le, es epp az ANSA/Infobae/FinanzNachrichten piaci jelenteseket
        dobta ki. A szures nem tisztit, hanem CSONKIT.
    """
    if not echolot_query:
        return []
    hazai_szfera = HOME_NEWS_SPHERE.get(lang)
    kulcsok = _mozgatok(market or {}) or ["sp500", "oil_wti", "us_10y"]
    # A szeles lekeres ELOL: ez adja a nap atfogo tozsdei kepet.
    # ⚠️ CSOPORT-KVOTA, ES A MOZGATOK MENNEK ELOL. Kvota nelkul a tizenket
    # FIX kerdes (negy szeles + nyolc tematikus) haromszor haromig kitoltotte
    # a huszonhatos keretet, es a MOZGATOKROL — a nap tenyleges sztorijarol —
    # egyetlen hir sem fert be. Merve: a kimenetben csak "market" es "macro"
    # cimke szerepelt, egyetlen eszkoz-specifikus sem.
    tervek = []
    for kulcs in kulcsok:                       # 1. a nap mozgatoi
        szfera = (hazai_szfera if (hazai_szfera and kulcs.startswith(
            ("stocks_", "index_", "fx_"))) else GLOBAL_NEWS_SPHERE)
        napok = 3 if kulcs in SZELES_ABLAK else 2
        tervek.append((NEWS_QUERY[kulcs], szfera, napok, kulcs, "mover", 12))
    for q, d in THEMATIC_NEWS:                  # 2. a valodi gazdasagi hirek
        tervek.append((q, GLOBAL_NEWS_SPHERE, d, "macro", "macro", 10))
    for q in BROAD_NEWS_QUERIES:                # 3. a nap atfogo kepe
        tervek.append((q, GLOBAL_NEWS_SPHERE, 2, None, "broad", 6))
    latott, ki = set(), []
    import time as _t
    csoport_db: dict[str, int] = {}
    for kerdes, szfera, napok, kulcs, csoport, kvota in tervek:
        if csoport_db.get(csoport, 0) >= kvota:
            continue
        # ⚠️ CACHE. A globalis kerdesek (szeles horgony + tematikus + a
        # globalis mozgatok) MIND A 12 KIADASNAK AZONOSAK. Cache nelkul
        # tizenketszer kerdeznenk meg ugyanazt — huszonket kerdes × tizenket
        # kiadas = kettoszazhatvannegy felesleges hivas naponta haromszor.
        gyorsito = f"news:{szfera}:{kerdes}:{napok}"
        hit = _MARKET_CACHE.get(gyorsito)
        if hit and (_t.time() - hit[0]) < _MARKET_TTL:
            res = hit[1]
        else:
            try:
                res = await echolot_query(spheres=szfera, query=kerdes,
                                          days=napok, limit=30, format="json",
                                          caller="feldwebel")
                if isinstance(res, str):
                    res = json.loads(res)
            except Exception as e:  # noqa: BLE001
                logger.info("piaci hirek (%s/%s) elbukott: %s", lang, kerdes, e)
                continue
            _MARKET_CACHE[gyorsito] = (_t.time(), res)
        nyers = res if isinstance(res, list) else (
            (res or {}).get("articles") or (res or {}).get("items")
            or (res or {}).get("results") or [])
        # Kerdesenkent legfeljebb harom cim, kulonben egy bo talalatu
        # kifejezes (a "stocks" 50-et ad) elnyomna az osszes tobbit.
        felvett = 0
        for a in nyers:
            if not isinstance(a, dict) or felvett >= 3:
                continue
            cim = (a.get("title") or a.get("headline") or "").strip()
            if not cim or cim.lower() in latott:
                continue
            latott.add(cim.lower())
            felvett += 1
            csoport_db[csoport] = csoport_db.get(csoport, 0) + 1
            forras = (a.get("source") or a.get("source_name") or "")[:40]
            ki.append({"title": cim[:180], "about": kulcs or "market",
                       "source": forras,
                       "kind": _hir_tipus(cim, forras)})
            if len(ki) >= limit:
                return ki
    return ki


async def fetch_naptar(statdata_call) -> list:
    """A kovetkezo napok makro-esemenyei — ELORE nezo, tehat naponta mas.

    Egy szemle, ami csak a mult havi adatokat magyarazza, nem mondja meg az
    olvasonak, mire figyeljen holnap. A Telegramra meno Economic Brief ezt
    hasznalja; itt hianyzott.
    """
    import time as _t
    hit = _MARKET_CACHE.get("naptar")
    if hit and (_t.time() - hit[0]) < _MARKET_TTL:
        return hit[1]
    ki = []
    # ⚠️ 4 → 14 NAP, ES "all" REGIO. Merve 2026-09-01:
    #   * a `region` CSAK "all" | "EU" | "US" erteket ismer; a "HU", "DE",
    #     "GLOBAL" es az URES STRING mind NULLA esemenyt ad — az ures string
    #     tehat NEM azonos az elhagyassal, hanem hibas bemenet;
    #   * 3 nap → 3 esemeny, 7 nap → 3, 14 nap → 9. A negy napos ablak
    #     KIHAGYTA a 09-10-i EKB-KAMATDONTEST — a honap legfontosabb
    #     eurozonai esemenyet —, mert az kilenc nappal volt.
    # Egy "elore nezo" blokk, ami a kamatdontest nem latja, nem elore nezo.
    for regio in ("all",):
        try:
            res = await statdata_call("get_economic_calendar",
                                      {"days_ahead": 14, "region": regio})
            if isinstance(res, str):
                res = json.loads(res)
        except Exception as e:  # noqa: BLE001
            logger.info("naptar (%s) elbukott: %s", regio, e)
            continue
        for ev in (res or {}).get("events") or []:
            ki.append({"date": ev.get("date"), "time": ev.get("time"),
                       "indicator": ev.get("indicator"),
                       "importance": ev.get("importance"),
                       "region": ev.get("region")})
    # A legkozelebbi esemenyek elol; a `high` fontossaguak azonos napon
    # elorebb, mert azok mozgatjak a piacot.
    ki.sort(key=lambda e: (str(e.get("date") or "9999"),
                           0 if e.get("importance") == "high" else 1))
    _MARKET_CACHE["naptar"] = (_t.time(), ki)
    return ki


async def fetch_market(statdata_call, lang: str, echolot_query=None) -> dict:
    """A kiadás piaci blokkja: KÖZÖS globális + hazai + naptár + hírek."""
    ki: dict = {"global": {}, "home": {}, "sectors": {},
                "calendar": [], "news": []}
    for cimke, sym in MARKET_GLOBAL:
        q = await fetch_quote(statdata_call, sym)
        if q:
            t = await fetch_tavlat(statdata_call, sym)
            if t:
                q = {**q, **t}
            ki["global"][cimke] = q
    # A sajat toolbol jovo index ELOL all: az a nyelvterulet fo mutatoja.
    tool = INDEX_TOOL_HOME.get(lang)
    if tool:
        cimke, tool_nev, args = tool
        q = await fetch_index_tool(statdata_call, tool_nev, args)
        if q:
            ki["home"][cimke] = q
    for cimke, sym in MARKET_HOME.get(lang, ()):
        q = await fetch_quote(statdata_call, sym)
        if q:
            if _kell_tavlat(cimke):
                t = await fetch_tavlat(statdata_call, sym)
                if t:
                    q = {**q, **t}
            ki["home"][cimke] = q
    # SZEKTOROK: csak a napi valtozas kell, tortenet nem — a szelesseg
    # merteke az, hogy hany zold, nem az egyes szektorok trendje.
    for cimke, sym in MARKET_SECTORS:
        q = await fetch_quote(statdata_call, sym)
        if q and q.get("change_pct") is not None:
            ki["sectors"][cimke] = q["change_pct"]
    ki["calendar"] = await fetch_naptar(statdata_call)
    ki["news"] = await fetch_piaci_hirek(echolot_query, lang, ki)
    return ki


async def fetch_index_tool(statdata_call, tool_nev: str, args: dict) -> dict | None:
    """Tozsdeindex sajat StatData-toolbol (ma: `bet_index` a BUX-hoz).

    A visszaadott alak AZONOS a `fetch_quote`-eval, hogy a renderelo es a
    szemle ne tudja megkulonboztetni, honnan jott — kulonben minden fogyasztot
    ket agra kellene bontani.

    ⚠️ A `market_cap_bnft` mezot SZANDEKOSAN nem vesszuk at. A bet.hu lapjan
    az a baziskapitalizacio (14.639.314.708 Ft), es az elso probam pont azt
    szedte fel indexertekkent. Ami nem kell, azt ne is hozzuk magunkkal.
    """
    import time as _t
    kulcs = f"{tool_nev}:{json.dumps(args, sort_keys=True)}"
    hit = _MARKET_CACHE.get(kulcs)
    if hit and (_t.time() - hit[0]) < _MARKET_TTL:
        return hit[1]
    try:
        res = await statdata_call(tool_nev, args)
        if isinstance(res, str):
            res = json.loads(res)
    except Exception as e:  # noqa: BLE001
        logger.warning("index-tool (%s) elbukott: %s", tool_nev, e)
        return None
    if not isinstance(res, dict) or res.get("error") or res.get("value") is None:
        logger.info("index-tool (%s) ures: %s", tool_nev,
                    str((res or {}).get("error"))[:120])
        return None
    ki = {"symbol": res.get("index") or tool_nev,
          "name": res.get("index") or tool_nev,
          "price": res.get("value"),
          "prev_close": res.get("prev_close"),
          "change_pct": res.get("change_pct"),
          "low_52w": res.get("low_52w"), "high_52w": res.get("high_52w"),
          "currency": "pont",
          "as_of": None,
          "source": res.get("source")}
    _MARKET_CACHE[kulcs] = (_t.time(), ki)
    return ki


def _fresh_only(rows: list) -> list:
    """Csak FRISS és RÁTA típusú cellák.

    ⚠️ KÉT SZŰRŐ, KÉT KÜLÖN OK:
      * `status != fresh` — egy 8 hónapos nemzeti maginfláció rosszabb, mint
        a hiánya: az olvasó nem tudja, hogy régi (mérve: az ECB nemzeti
        core-sorozatai 2025-12-nél állnak).
      * `unit_kind != rate` — egy SZINT (millió EUR, USD/óra) ugyanúgy szám,
        de az olvasó százalékként olvasná.
      * `confidence != official` — a StatData webkeresésből is tud értéket
        regexelni, és az UGYANÚGY NÉZ KI, mint egy hivatalos sorozat: ugyanaz
        a mező, ugyanaz a "fresh". Mérve 2026-08-31: a kínai munkanélküliségre
        12,5%-ot adott — az az IFJÚSÁGI ráta egy találati listáról, az
        országos ~5%. Egy tizenkét kiadásban megjelenő táblázatba csak az
        kerülhet, aminek NEVE VAN a forrásoldalon.
    """
    return [r for r in rows
            if r.get("status") == "fresh" and r.get("unit_kind") == "rate"
            and r.get("confidence", "official") == "official"]


def iranyok(rows: list) -> list:
    """`delta` mezo minden cellara, ahol VAN elozo ertek.

    Nulla token: a nyil a szamokbol adodik, nem modellbol. Ahol nincs elozo
    megfigyeles, ott a `delta` None marad — es a megjelenites NEM rajzol
    nyilat. A "nem tudom" itt is teljes erteku valasz.
    """
    for r in rows:
        e, u = r.get("prev_value"), r.get("value")
        try:
            r["delta"] = round(float(u) - float(e), 2) if e is not None else None
        except (TypeError, ValueError):
            r["delta"] = None
    return rows


async def build_area_briefs(statdata_call, piaccal: bool = True,
                            echolot_query=None) -> dict:
    """Mind a 12 kiadás makró-adata. `statdata_call(tool, args)` a hívó dolga.

    Visszaad: {lang: {country, home: [...], anchor: [...], asof, gaps: [...]}}
    Sose dob — hibánál üres dict, és a hívó ezt LÁTJA.
    """
    orszagok = [c for c in dict.fromkeys(
        [v for v in AREA_COUNTRY.values() if v] + list(ANCHOR_COUNTRIES))]
    mutatok = list(dict.fromkeys(HOME_INDICATORS + HOME_OPTIONAL + ANCHOR_INDICATORS))

    # ⚠️ KOTEGELES. A panel cella-plafonja 120, es az NEM onkenyes: minden
    # cella kulon kulso lekeres, a forrasoknal (FRED, Eurostat) rate limit
    # van. 12 orszag × 11 mutato = 132 — ELUTASITVA, es jol tette: elesben
    # pontosan ez tortent az elso futasnal.
    # Orszagonkent kotegelunk, mert a mutato-lista fix; egy kotegben legfeljebb
    # 100 cella.
    KOTEG = max(1, 100 // max(1, len(mutatok)))
    kotegek = [orszagok[i:i + KOTEG] for i in range(0, len(orszagok), KOTEG)]
    sorok: list[dict] = []
    for koteg in kotegek:
        try:
            res = await statdata_call("get_macro_panel", {
                "countries": ",".join(koteg),
                "indicators": ",".join(mutatok),
            })
            if isinstance(res, str):
                res = json.loads(res)
        except Exception as e:  # noqa: BLE001
            logger.error("area_briefs: panel-hivas elbukott (%s): %s", koteg, e)
            continue
        if not res or not res.get("rows"):
            logger.error("area_briefs: ures koteg (%s): %s", koteg, str(res)[:180])
            continue
        sorok += res["rows"]
    if not sorok:
        logger.error("area_briefs: egyetlen koteg sem adott adatot")
        return {}

    per: dict[str, dict[str, dict]] = {}
    for sor in sorok:
        per.setdefault(sor["country"], {})[sor["indicator"]] = sor

    now = datetime.now(timezone.utc).isoformat()
    out: dict[str, dict] = {}
    for lang, cc in AREA_COUNTRY.items():
        # A nemzeti maginfláció közvetlenül a harmonizált MÖGÉ kerül: így a
        # két szám egymás mellett olvasható, és az eltérés magyarázza magát.
        sorrend = []
        for i in HOME_INDICATORS:
            sorrend.append(i)
            if i == "core_cpi":
                sorrend += list(HOME_OPTIONAL)
        hazai = iranyok(_fresh_only([per.get(cc, {})[i] for i in sorrend
                                     if i in per.get(cc, {})])) if cc else []
        horgony = []
        for ac in ANCHOR_COUNTRIES:
            horgony += iranyok(_fresh_only(
                [per.get(ac, {})[i] for i in ANCHOR_INDICATORS
                 if i in per.get(ac, {})]))
        out[lang] = {
            "lang": lang, "country": cc,
            "home": hazai, "anchor": horgony,
            "asof": now,
            # A HIÁNYT KIMONDJUK: melyik hazai mutató nem került be és miért.
            # Enélkül egy rövidebb táblázat úgy nézne ki, mintha az az ország
            # kevesebb mutatót ismerne — pedig csak nekünk nincs meg.
            "gaps": [i for i in HOME_INDICATORS
                     if cc and i not in {r["indicator"] for r in hazai}],
        }
    if piaccal:
        # A PIACI BLOKK a makró UTÁN jön, külön ágon: ha a tőzsdei lekérés
        # bukik, a makró-táblázat akkor is teljes. Fordítva nem igaz —
        # ezért nem közös try-ág.
        for lang in out:
            try:
                out[lang]["market"] = await fetch_market(
                    statdata_call, lang, echolot_query)
            except Exception as e:  # noqa: BLE001
                logger.warning("piaci blokk (%s) elbukott: %s", lang, e)
    return out


# ══════════════════════════════════════════════════════════════════════════
# SZÖVEGES MAKRÓ-SZEMLE KIADÁSONKÉNT
# ══════════════════════════════════════════════════════════════════════════
#
# Kommandant, 2026-08-31: "és a gazdasági elemzés? Nem kerül alá?" —
# "mármint a szöveges?"
#
# A táblázat megmondja, MENNYI. Ez a blokk megmondja, MIT JELENT. A kettő
# között az a különbség, hogy a második ÍTÉLET, tehát el lehet rontani —
# ezért a szabályok szigorúbbak, mint bárhol máshol a rendszerben.
#
# NÉGY SZABÁLY, MIND EGY-EGY MÉRT HIBÁBÓL
# ---------------------------------------
# 1. AZ IRÁNYT NEM TALÁLJUK KI. Egy 3,7%-os maginflációról nem lehet tudni,
#    emelkedik-e. A prompt CSAK ott engedi az irány kimondását, ahol a cella
#    hozza az előző megfigyelést is. Ahol nincs `prev`, ott a modellnek
#    tilos irányt állítania — és ezt a validátor is ellenőrzi.
# 2. AZ OKOT SEM TALÁLHATJUK KI. A Telegram-briefben a modell egyszer egy
#    Warsh-narratívát írt a Fed kamata mellé, egy háromsoros tool-válaszból.
#    Itt nincs hírkontextus, tehát ok sincs — csak az, ami a számokból
#    LEVEZETHETŐ (pl. reálbér = bér − infláció).
# 3. AMI NINCS A BEMENETBEN, AZ NEM KERÜLHET A SZÖVEGBE. A validátor
#    kiszedi a szövegből a számokat, és ha olyan van, ami egyik cellában sem
#    szerepel, a szemle ELDOBÓDIK. Két korábbi élesben megjelent kitalált
#    táblázatsor (NBP 3,5 / BNR 3,3) pontosan így keletkezett.
# 4. FORRÁSMEGJELÖLÉS NEM MEGY A SZÖVEGBE. A táblázat minden sora hozza a
#    saját forrását — a mondatba tett hivatkozás csak zavar (a Kommandant
#    ezt a Telegram-briefnél külön kérte).

#: Legfeljebb ennyi mondat.
#:
#: Kommandant, 2026-08-31: "amit el tudott nekem küldeni a bridge szöveget
#: miért a tizede van ott?" — igaza volt. Az öt mondat egy chat-buborékra
#: volt szabva, a lap viszont OLVASÓFELÜLET: van hely egy rendes szemlére,
#: és a Telegramra menő Economic Brief makró-része is 6-10 mondat.
#:
#: A korlát értelme nem a rövidség, hanem az, hogy a szemle NE csússzon át
#: értelmezésbe, amihez nincs adatunk. Ezt viszont a tartalmi szabályok
#: (irány csak `prev`-vel, ok SOHA, kitalált szám tilos) tartják meg, nem a
#: mondatszám. Tizenkét mondatban is lehet fegyelmezett — és tizenkét
#: mutatóhoz öt mondat kevés: a felét meg sem említi.
#: A SZEMLE-PROMPT VERZIOJA. Emelese ujrairatja a mai szemleket.
#:
#: ⚠️ ENELKUL EGY PROMPT-JAVITAS SOSE ER CELBA. Merve 2026-08-31: atirtam a
#: promptot (tiltas a tablazat felmondasara, 52 hetes sav, harmadik
#: bekezdes), deployoltam, ujragenraltam — es a szemle valtozatlan maradt.
#: A sajat "ami nem valtozott, azt ne irjuk ujra" logikam tartotta vissza: a
#: makro-ujjlenyomat ugyanaz volt, a piac csendes, tehat a tarolt szoveg
#: maradt. Elesben ez a HELYES viselkedes — de a promptot is valtozasnak kell
#: tekinteni, kulonben a javitas csendben elvesz.
#:
#: v1: ket bekezdes (vilag + hazai)
#: v2: harom bekezdes, tiltas a tablazat felmondasara, 52 hetes sav
#: v3: 1 hetes / 1 havi / 3 havi tavlat + gazdasagi naptar (elore nezes)
#: v4: ket MERT ok-kitalalas nevesitve a piaci bekezdesbol
#: v5: harom belso ellentmondas javitva (ket/harom bekezdes, csonka
#:     mondat, es a 2. szabaly TAGADTA a sajat hir-bemenetet);
#:     a naptar atkerult a napi pulzushoz
REVIEW_PROMPT_VERSION = 5

REVIEW_MAX_MONDAT = 30

#: Hány karakteren felül vágjuk el biztonságból (a modell néha "elszabadul").
REVIEW_MAX_KAR = 11000  # harom BO bekezdes; a lap olvasofelulet, nem chat-buborek


# ══════════════════════════════════════════════════════════════════════════
# AMI NEM VÁLTOZOTT, AZT NE ÍRJUK ÚJRA
# ══════════════════════════════════════════════════════════════════════════
#
# Kommandant, 2026-08-31: "ami állandó, azt meg se kell csinálni többször,
# addig amíg új adat nem jön (mondjuk a jegybanki alapkamat változása) — ami
# érdekes, az a VÁLTOZÁS, és az azonnali hír."
#
# Két dolgot old meg egyszerre:
#
# 1. KÖLTSÉG. Egy havi statisztika a hónap huszonöt napján ugyanaz. Tizenkét
#    kiadás × naponta kétszer újraíratni róla ugyanazt a szöveget tiszta
#    pazarlás — és a kimenet MÉG INGADOZIK is, mert a modell nem
#    determinisztikus: ugyanabból az adatból naponta más megfogalmazás jön,
#    ami az olvasónak VÁLTOZÁSNAK látszik, holott nem az.
#
# 2. ÚJSÁGÍRÁS. Ami hír, az a változás. Ha az MNB kamatot vág, annak a szemle
#    ELEJÉN a helye — nem elveszve a tizenkét mutató között.
#
# Ezért a makró-tények ujjlenyomatot kapnak. Változatlan ujjlenyomatnál a
# tárolt szemle marad (nulla token); ha változott, az ÚJ prompt megkapja,
# PONTOSAN MI változott, és azzal kell kezdenie.

def makro_ujjlenyomat(brief: dict) -> str:
    """A kiadás makró-tényeinek lenyomata: mutató → érték + időszak.

    A piaci adat SZÁNDÉKOSAN nincs benne: a tőzsde minden nap mozog, tehát
    ha beleszámítana, sose lenne „változatlan" — és pont az elv veszne el.
    A piaci mozgás külön kaput kap (`_piac_mozdult`).
    """
    import hashlib
    tetelek = sorted(
        (r.get("country", ""), r.get("indicator", ""), r.get("value"),
         r.get("period"))
        for r in (brief.get("home") or []) + (brief.get("anchor") or []))
    return hashlib.sha256(
        json.dumps(tetelek, sort_keys=True, default=str).encode()).hexdigest()[:16]


def valtozasok(uj: dict, regi: dict | None) -> list[dict]:
    """MI VÁLTOZOTT az előző kiadás óta — gépi összevetés, nulla token.

    Új mutató (korábban hiányzott) is változás: az olvasónak az is hír, hogy
    egy adat végre megjött.
    """
    if not regi:
        return []
    def _map(b):
        return {(r.get("country", ""), r.get("indicator", "")): r
                for r in (b.get("home") or []) + (b.get("anchor") or [])}
    r_map, u_map = _map(regi), _map(uj)
    ki = []
    for kulcs, r in u_map.items():
        elozo = r_map.get(kulcs)
        if elozo is None:
            ki.append({"country": kulcs[0], "indicator": kulcs[1],
                       "new_value": r.get("value"), "new_period": r.get("period"),
                       "kind": "uj"})
            continue
        if (elozo.get("value") != r.get("value")
                or elozo.get("period") != r.get("period")):
            ki.append({"country": kulcs[0], "indicator": kulcs[1],
                       "old_value": elozo.get("value"),
                       "old_period": elozo.get("period"),
                       "new_value": r.get("value"),
                       "new_period": r.get("period"),
                       "kind": "valtozott"})
    return ki


#: Ekkora napi piaci elmozdulás fölött akkor is új szemle kell, ha a makró
#: változatlan. A küszöbök a szokásos napi szórás fölött vannak: egy 0,3%-os
#: indexmozgás nem hír.
_PIAC_KUSZOB = {"sp500": 1.0, "vix": 10.0, "oil_wti": 2.0, "gold": 1.5,
                "eur_usd": 0.8, "us_10y": 3.0}


def _piac_mozdult(brief: dict) -> list[str]:
    """Volt-e ma ÉRDEMI piaci mozgás? Visszaadja, melyik eszközön."""
    m = (brief.get("market") or {}).get("global") or {}
    ki = []
    for kulcs, kuszob in _PIAC_KUSZOB.items():
        v = (m.get(kulcs) or {}).get("change_pct")
        if isinstance(v, (int, float)) and abs(v) >= kuszob:
            ki.append(f"{kulcs} {v:+.2f}%")
    return ki


def _valtozas_blokk(valt: list[dict], piac: list[str]) -> str:
    if not valt and not piac:
        return "(no macro figure changed since the previous edition)"
    sorok = []
    for v in valt:
        if v["kind"] == "uj":
            sorok.append(f"NEW DATA {v['country']} {v['indicator']}: "
                         f"{v['new_value']} @{v['new_period']} (was missing)")
        else:
            sorok.append(f"CHANGED {v['country']} {v['indicator']}: "
                         f"{v['old_value']} @{v['old_period']} → "
                         f"{v['new_value']} @{v['new_period']}")
    for x in piac:
        sorok.append(f"LARGE MARKET MOVE {x}")
    return "\n".join(sorok)


def _piac_tenyek(brief: dict) -> str:
    """A NAPI piaci tények a szemle promptjához.

    Enélkül a szemle havi statisztikákból dolgozik, és — ahogy a Kommandant
    kimondta — "augusztus 5. és 25. között bármelyik nap" megírható lenne.
    """
    m = brief.get("market") or {}
    sorok = []
    for cimke, tetelek in (("VILAGPIAC", m.get("global") or {}),
                           ("HAZAI PIAC", m.get("home") or {})):
        for kulcs, q in tetelek.items():
            v = q.get("change_pct")
            valt = f"{v:+.2f}% ma" if isinstance(v, (int, float)) else "napi valtozas: NINCS"
            sav = ""
            lo, hi, ar = q.get("low_52w"), q.get("high_52w"), q.get("price")
            try:
                if lo is not None and hi is not None and float(hi) > float(lo):
                    hely = (float(ar) - float(lo)) / (float(hi) - float(lo)) * 100
                    sav = (f" | 52-week range {lo}-{hi}, "
                           f"currently {hely:.0f}% of the way up that range")
            except (TypeError, ValueError, ZeroDivisionError):
                sav = ""
            tav = []
            for mezo, nev in (("w1", "1 week"), ("m1", "1 month"), ("m3", "3 months")):
                v2 = q.get(mezo)
                if isinstance(v2, (int, float)):
                    tav.append(f"{nev} {v2:+.2f}%")
            tavlat = (" | " + ", ".join(tav)) if tav else ""
            # ⚠️ A HOZAM NEM DOLLARBAN VAN. A yfinance `currency` mezoje a
            # ^TNX-re is "USD"-t ad, es a ténysorban "4.758 (USD)" allt —
            # a modell ebbol dollart ert. A kamat-tipusu eszkozok "%"-ot
            # kapnak, es a tavlat mellett kiirjuk, hogy az RELATIV valtozas,
            # nem szazalekpont (a "+6.32% 3 months" valojaban 4,475 → 4,758,
            # azaz +28 bazispont).
            felirat = INSTRUMENT_FELIRAT.get(kulcs)
            kulcs_ki = f"{kulcs} ({felirat})" if felirat else kulcs
            kamat = kulcs in ("us_10y", "us_30y", "us_2y", "bond_yield_10y")
            egys = "%" if kamat else (q.get("currency") or "")
            megj = " [relative change, NOT percentage points]" if (kamat and tav) else ""
            ido = f" | as of {q.get('as_of')}" if q.get("as_of") else ""
            sorok.append(f"{cimke} {kulcs_ki}: {q.get('price')} "
                         f"({egys}) | {valt}{tavlat}{megj}{sav}{ido}")
    # ⚠️ GEPI RANGSOR. A modell "a legmarkansabb emelkedo aramlat" allitast
    # tett a WTI havi +7,87%-ara, majd a KOVETKEZO mondatban leirta az arany
    # +11,16%-at — sajat magat cafolta ket mondaton belul, mert a 19 eszkoz
    # `m1` mezoit nem vetette ossze. A szuperlativuszt tehat NE a modell
    # allitsa: itt rendezzuk, es a prompt csak erre hivatkozhat.
    def _rang(mezo: str, cimke: str, forras: dict, zajjal: bool = False) -> None:
        """⛔ A VILAG ES A HAZA KULON SZAMOL — ES EZ NEM RENDEZESI KERDES.

        Kommandant, 2026-09-01: „a nemzetkozi piaci resz az nyilvan egyseges.
        A »nyelvteruleti« az meg nem." Es szo szerint: „2 napja szopunk ezzel."

        A MERT HIBA: ez a fuggveny eddig a `global` ES a `home` jegyzeseket
        EGYBE szamolta. Mivel a hazai keszlet kiadasonkent MAS MERETU, egy
        VILAGPIACI allitas kiadasfuggove valt. Elesben merve, ugyanaz a nap,
        ugyanaz a vilagpiac:

            hu: „32 jegyzesbol 9 a zajkuszob alatt"
            de: „9 von 30 Notierungen"
            tr: „31 kotasyonun 10'u"

        A modell NEM szamolt rosszul — helyesen adta vissza azt, amit kapott.
        A tenyblokk volt kiadasfuggo. Ezert a javitas nem prompt-utasitas
        („irj mindenhol ugyanazt"), hanem a TENYEK szetvalasztasa: a WORLD
        sorok mostantol BITRE AZONOSAK mind a 12 kiadasban.

        ⚠️ ES A ZAJKUSZOB CSAK A MAI NAPRA ERTELMES. A 0,3%-os kuszob NAPI
        fogalom; egy harom honapos +0,2% nem „zaj", hanem egy lapos negyedev.
        Eddig mindharom ablak (TODAY / ONE MONTH / THREE MONTHS) kiirta a
        sajat zaj-sorat — HAROM kulonbozo szammal (32/9, 27/3, 27/0) —, a
        prompt viszont egyetlenkent hivatkozott rajuk („all given to you").
        A modell valasztott egyet. Mostantol csak a napi ablak kap zaj-sort.
        """
        tetelek = []
        for k, q in (forras or {}).items():
            v = q.get(mezo)
            if isinstance(v, (int, float)):
                tetelek.append((v, k))
        if len(tetelek) < 3:
            return
        tetelek.sort(reverse=True)
        fel = ", ".join(f"{k} {v:+.2f}%" for v, k in tetelek[:3])
        le = ", ".join(f"{k} {v:+.2f}%" for v, k in tetelek[-3:])
        sorok.append(f"{cimke} — largest gains: {fel} | largest falls: {le}")
        if zajjal:
            zaj = sum(1 for v, _ in tetelek if abs(v) < 0.3)
            sorok.append(f"{cimke} — {len(tetelek)} quotes, {zaj} of them "
                         f"moved less than 0.3% (noise threshold)")

    szektorok = (brief.get("market") or {}).get("sectors") or {}
    if szektorok:
        zold = sum(1 for v in szektorok.values() if v > 0)
        rend = sorted(szektorok.items(), key=lambda x: x[1], reverse=True)
        sorok.append("")
        sorok.append(f"US SECTOR BREADTH: {zold} of {len(szektorok)} sectors "
                     f"closed higher. Best: {rend[0][0]} {rend[0][1]:+.2f}% · "
                     f"worst: {rend[-1][0]} {rend[-1][1]:+.2f}%")
        sorok.append("  " + " · ".join(f"{k} {v:+.2f}%" for k, v in rend))
    sorok.append("")
    sorok.append("RANKINGS (computed, do not recompute — use these for any "
                 "superlative):")
    _vilag = (brief.get("market") or {}).get("global") or {}
    _haza = (brief.get("market") or {}).get("home") or {}
    # A WORLD sorok minden kiadasban AZONOSAK — ez a szerzodes.
    _rang("change_pct", "WORLD TODAY", _vilag, zajjal=True)
    _rang("m1", "WORLD ONE MONTH", _vilag)
    _rang("m3", "WORLD THREE MONTHS", _vilag)
    # A HOME sorok kiadasonkent kulonboznek — ez a lenyeguk.
    _rang("change_pct", "HOME TODAY", _haza, zajjal=True)
    _rang("m1", "HOME ONE MONTH", _haza)
    hirek = (brief.get("market") or {}).get("news") or []
    if hirek:
        sorok.append("")
        sorok.append("MARKET HEADLINES FROM THE LAST 24 HOURS:")
        for h in hirek[:26]:
            forr = f" [{h.get('source')}]" if h.get("source") else ""
            tema = f" (about: {h.get('about')})" if h.get("about") else ""
            jel = " ⟨OPINION/RECOMMENDATION, not an event⟩" if h.get("kind") == "opinion" else ""
            sorok.append(f"  · {h.get('title')}{forr}{tema}{jel}")
    naptar = (brief.get("market") or {}).get("calendar") or []
    if naptar:
        sorok.append("")
        sorok.append("UPCOMING RELEASES (next few days):")
        for ev in naptar[:12]:
            sorok.append(f"  {ev.get('date')} {ev.get('time') or ''} "
                         f"{ev.get('region') or ''} {ev.get('indicator')} "
                         f"[{ev.get('importance') or '?'}]")
    return "\n".join(sorok)


def _tenyblokk(brief: dict) -> str:
    """A modellnek átadott TÉNYEK — és semmi más.

    Minden sor egy cella: mutató, érték, időszak, és ha van, az ELŐZŐ érték.
    Ahol nincs előző, ott ezt KIÍRJUK (`elozo: NINCS`), mert a hiány
    csendben ugyanúgy néz ki, mint a nulla.
    """
    sorok = []
    for cimke, tetelek in (("HAZAI", brief.get("home") or []),
                           ("HORGONY", brief.get("anchor") or [])):
        for r in tetelek:
            elozo = (f"{r['prev_value']} ({r.get('prev_period')})"
                     if r.get("prev_value") is not None else "NINCS")
            sorok.append(
                f"{cimke} {r.get('country', '')} {r['indicator']}: "
                f"{r['value']} @{r.get('period')} | elozo: {elozo}")
    return "\n".join(sorok)


def _szam_jeloltek(szoveg: str) -> list[tuple[str, set]]:
    """Szám-TOKENENKÉNT az összes érvényes olvasat.

    ⚠️ MIÉRT TOKENENKÉNT, ÉS NEM EGY LAPOS HALMAZBAN. A „2.467" (amerikai
    maginfláció) KÉTÉRTELMŰ: angolul 2,467 — németül 2467. Mindkét olvasat
    érvényes alak, tehát mindkettőt elő kell állítani. Ha viszont laposan
    ellenőrizzük őket, a 2467 külön számként bukik el, és a validátor eldobja
    a HELYES szemlét. Élesben ez 12-ből 9-et vitt el.

    A helyes szabály: egy TOKEN akkor rendben, ha BÁRMELYIK olvasata ismerős.
    """
    import re
    # Az ezres SZÓKÖZT előbb tüntetjük el — de csak ha tényleg tagoló: három
    # számjegy áll utána, és nem több. Enélkül a minta a szóközön keresztül
    # összeolvasna két szomszédos számot („S&P 500 7683,24").
    # ⚠️ TOBBFELE SZOKOZ LETEZIK. Az orosz szemle "4 494,0"-t irt keskeny
    # nem-toro szokozzel (U+202F), amit az elso valtozat nem ismert fel —
    # igy "494,0" maradt belole, es a helyes szemle eldobodott.
    tiszta = re.sub(r"(?<=\d)[ \u00a0\u202f\u2009\u2007](?=\d{3}(?!\d))",
                    "", szoveg or "")
    ki = []
    for tok in re.findall(r"-?\d+(?:[.,]\d+)+", tiszta):
        def _olvasat(tizedes: str, ezres: str) -> str | None:
            if tok.count(tizedes) > 1:
                return None                    # ket tizedesjel: ertelmetlen
            if tizedes in tok:
                egesz, _, tort = tok.rpartition(tizedes)
            else:
                egesz, tort = tok, ""
            if ezres in tort:
                return None                    # tagolo a tizedes reszben
            reszek = egesz.split(ezres)
            if len(reszek) > 1 and any(len(r) != 3 for r in reszek[1:]):
                return None                    # az ezres csoport 3 jegyu
            mag = egesz.replace(ezres, "")
            return f"{mag}.{tort}" if tort else mag

        jeloltek = set()
        for j in (_olvasat(",", "."), _olvasat(".", ",")):
            if not j:
                continue
            try:
                jeloltek.add(round(float(j), 2))
            except ValueError:
                continue
        if jeloltek:
            ki.append((tok, jeloltek))
    return ki


def _szamok(szoveg: str) -> set:
    """Minden olvasat laposan — csak diagnosztikara es teszthez."""
    ki = set()
    for _, jeloltek in _szam_jeloltek(szoveg):
        ki |= jeloltek
    return ki


def _ismert_szamok(brief: dict) -> set:
    """Minden szám, amit a szemle JOGGAL leírhat.

    Három forrásból: a cellák értékei, az ELŐZŐ megfigyelések, és a köztük
    számolt KÜLÖNBSÉGEK (a „2,1 ponttal magasabb" típusú mondatokhoz).

    ⚠️ Mindegyik EGY TIZEDESRE kerekítve is bekerül, mert a modell az
    OLVASÓNAK kerekít: a török infláció a panelben 31,754, a szemlében 31,8.
    Az első változatom emiatt dobta el a török, a görög és a kínai szemlét —
    a mérőeszköz volt szigorúbb a valóságnál, nem a modell pontatlanabb.
    """
    ertekek = []
    m = brief.get("market") or {}
    for tetelek in ((m.get("global") or {}), (m.get("home") or {})):
        for q in tetelek.values():
            for k in ("price", "prev_close", "change_pct",
                      "low_52w", "high_52w", "w1", "m1", "m3"):
                if q.get(k) is not None:
                    try:
                        ertekek.append(float(q[k]))
                    except (TypeError, ValueError):
                        pass
            # ⚠️ AMIT KEREK, AZT EL IS KELL FOGADNOM. A prompt 10. szabalya
            # kifejezetten arra biztat, hogy az arat az EVES SAVHOZ merje
            # ("2%-kal a csucs alatt", "a sav aljan"). Ezek SZARMAZTATOTT
            # szazalekok — es a validator elutasitotta oket, mert nem
            # szerepeltek a nyers ertekek kozott. Elesben ez vitte el az
            # olasz es a lengyel napi helyzetjelentest.
            try:
                ar = float(q.get("price"))
                lo, hi = float(q.get("low_52w")), float(q.get("high_52w"))
                if hi > lo:
                    ertekek.append((ar / hi - 1) * 100)   # tavolsag a csucstol
                    ertekek.append((ar / lo - 1) * 100)   # tavolsag az aljatol
                    ertekek.append((ar - lo) / (hi - lo) * 100)  # hely a savban
            except (TypeError, ValueError, ZeroDivisionError):
                pass
    for r in (brief.get("home") or []) + (brief.get("anchor") or []):
        for k in ("value", "prev_value"):
            if r.get(k) is not None:
                try:
                    ertekek.append(float(r[k]))
                except (TypeError, ValueError):
                    pass
    # ⚠️ A SZEKTOROK IS A TENYBLOKKBAN VANNAK (12-02, mérve): a `_piac_tenyek`
    # kiírja őket („worst: egeszsegugy -1.37%”), de ez a lista nem ismerte —
    # a pozitív szektor-szám véletlen különbség-egyezéssel átment, a NEGATÍV
    # soha. Élesben 12-01–02-én a 6 pulzus-futás 42 eldobásából 41-et a
    # legrosszabb szektor napi változása okozott (-1,59 / -1,37 / -0,76 / -0,56).
    for v in ((m.get("sectors") or {}).values()):
        try:
            ertekek.append(float(v))
        except (TypeError, ValueError):
            pass
    ismert = set()

    def _felvesz(x: float) -> None:
        # ⚠️ ABSZOLÚT ÉRTÉKKEL IS. Egy negatív rátát a próza pozitív
        # nagyságként ír le, és az előjelet az IGE hordozza: „房价下跌6.3%",
        # „az ipari termelés 0,5 százalékkal csökkent". Előjel-szigorúan a
        # kínai szemle bukott el, pedig helyes volt.
        #
        # ⚠️ ES MINDEN KEREKITESI SZINTEN. A spanyol szemle az IBEX 19 974,1-et
        # "19.974"-kent irta — levagta a tizedest, ahogy egy ujsagiro is tenne
        # egy otjegyu indexnel. Ha csak ket- es egytizedes alakot ismernenk el,
        # a helyes szemle bukna el.
        for y in (x, abs(x)):
            for tizedes in (2, 1, 0):
                ismert.add(round(y, tizedes))

    for a in ertekek:
        _felvesz(a)
        for b in ertekek:
            _felvesz(abs(a - b))
    # A KÓD SZÁMOLTA különbségek ELŐJELESEN is (a `_szamitott` blokk ezeket adja
    # a pulzusnak: reálhozam, hozamgörbe, egyensúlyozott vs. tőkesúlyozott…).
    for _, ertek, _ in _szamitott(brief):
        _felvesz(ertek)
    return ismert


#: A pulzus SZÁMOLT sorai — a kód számolja, a modell csak idézi (adat → determinisztikus → AI). MÉRVE 12-02: a
#: prompt a különbségeket a modellre bízta („the 30-year minus the 10-year”, „the equal-weighted S&P against the
#: cap-weighted one”), a modell előjelesen írta le őket, és az ellenőrző csak az ABSZOLÚT különbséget ismerte.
SZAMITOTT_FEJ = ("COMPUTED BY CODE — quote these numbers as they are; never subtract or divide two numbers "
                 "yourself (pp = percentage points):")


def _q(brief: dict, hol: str, kulcs: str, mezo: str):
    try:
        v = (((brief.get("market") or {}).get(hol) or {}).get(kulcs) or {}).get(mezo)
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _szamitott(brief: dict) -> list[tuple[str, float, str]]:
    """A pulzushoz a kód számolta különbségek: (felirat, érték két tizedesre, egység). Ami nem számolható, kimarad.
    Sosem dob."""
    ki: list[tuple[str, float, str]] = []
    try:
        def tesz(cimke: str, a, b, egys: str = "pp") -> None:
            if a is not None and b is not None:
                ki.append((cimke, round(a - b, 2), egys))

        us_cpi = next((float(r["value"]) for r in (brief.get("anchor") or [])
                       if r.get("country") == "US" and r.get("indicator") == "cpi" and r.get("value") is not None),
                      None)
        y10, y30 = _q(brief, "global", "us_10y", "price"), _q(brief, "global", "us_30y", "price")
        tesz("REAL YIELD: US 10-year yield minus US CPI inflation", y10, us_cpi)
        tesz("CURVE: US 30-year minus 10-year yield, today", y30, y10)
        m10, m30 = _q(brief, "global", "us_10y", "m1"), _q(brief, "global", "us_30y", "m1")
        if None not in (y10, y30, m10, m30) and m10 > -100 and m30 > -100:
            elotte = y30 / (1 + m30 / 100) - y10 / (1 + m10 / 100)
            tesz("CURVE: change of the 30y-10y spread over one month", y30 - y10, elotte)
        for mezo, nev in (("change_pct", "today"), ("m1", "one month")):
            tesz(f"BREADTH: equal-weighted S&P 500 minus S&P 500, {nev}",
                 _q(brief, "global", "sp500_ew", mezo), _q(brief, "global", "sp500", mezo))
            tesz(f"SIZE: Russell 2000 minus S&P 500, {nev}",
                 _q(brief, "global", "russell2000", mezo), _q(brief, "global", "sp500", mezo))
        szekt = (brief.get("market") or {}).get("sectors") or {}
        if len(szekt) >= 2:
            tesz("US SECTORS: best minus worst sector, today", max(szekt.values()), min(szekt.values()))
        haza = (brief.get("market") or {}).get("home") or {}
        index = next((k for k in haza if k.startswith("index_")), None)
        reszveny = next((k for k in haza if k.startswith("stocks_")), None)
        if index:
            for mezo, nev in (("change_pct", "today"), ("m1", "one month")):
                tesz(f"HOME: {index} minus Euro Stoxx 50, {nev}",
                     _q(brief, "home", index, mezo), _q(brief, "global", "stoxx50", mezo))
            if reszveny:
                tesz(f"HOME: {reszveny} minus {index}, today",
                     _q(brief, "home", reszveny, "change_pct"), _q(brief, "home", index, "change_pct"))
    except Exception as e:  # noqa: BLE001 — a számolt blokk hiánya nem állíthatja meg a pulzust
        logger.warning("area_briefs._szamitott: %s", e)
    return ki


def _szamitott_blokk(brief: dict) -> str:
    sorok = [f"  {c}: {v:+.2f} {e}" for c, v, e in _szamitott(brief)]
    return ("\n\n" + SZAMITOTT_FEJ + "\n" + "\n".join(sorok)) if sorok else ""


_MAGYAR_SZO = __import__("re").compile(r"(?<![\w])(?:és|hogy|pedig|volt|között|amely|viszont|egyaránt|ezért|"
                                      r"mindössze|zártak|emelkedett|csökkent)(?![\w])", __import__("re").I)


def _magyar_jel(szoveg: str) -> int:
    """A magyar nyelv jelei: ő/ű betű + magyar kötő- és igeszavak száma."""
    return sum(szoveg.count(c) for c in "őűŐŰ") + len(_MAGYAR_SZO.findall(szoveg or ""))


def validate_review(szoveg: str, brief: dict) -> list[str]:
    """A szemle ellenőrzése. Üres lista = rendben.

    Fail-closed: ha bármi gyanús, a szemle NEM jelenik meg. Egy hiányzó
    bekezdés bosszantó; egy kitalált szám a tizenkét kiadásban hazugság.
    """
    hibak = []
    if not szoveg or not szoveg.strip():
        return ["ures"]
    if len(szoveg) > REVIEW_MAX_KAR:
        hibak.append(f"tul hosszu ({len(szoveg)} kar)")
    # ── kitalált szám ──────────────────────────────────────────────────
    ismert = _ismert_szamok(brief)
    idegen = []
    for tok, jeloltek in _szam_jeloltek(szoveg):
        # EGY TOKEN akkor rendben, ha BARMELYIK olvasata ismeros.
        if any(j in ismert or round(j, 1) in ismert for j in jeloltek):
            continue
        idegen.append(tok)
    if idegen:
        hibak.append(f"a bemenetben nem szereplo szam(ok): {idegen[:6]}")
    # ── CJK-szivargas nem-kinai kiadasban ──────────────────────────────
    if brief.get("lang") != "zh" and any("一" <= ch <= "鿿" for ch in szoveg):
        hibak.append("CJK karakter nem-kinai kiadasban")
    # ── MAGYAR SZÖVEG NEM-MAGYAR KIADÁSBAN (12-02, mérve) ──────────────
    # 12-02 06:11-kor a pl, el, tr, es, fr pulzus MAGYARUL készült (az eszköz-
    # direktíva miatt; az okot a venice_koltseg.eszkoz_direktiva_kell javította).
    # Akkor a szám-ellenőrző dobta el őket, de egy jó számú magyar szöveg a
    # lengyel kiadásban is hiba. Az ő/ű csak a magyarban van a 12 nyelv közül, a
    # kötőszavak (és, hogy, pedig…) a rövid szövegben is jelzik.
    if brief.get("lang") not in (None, "", "hu") and _magyar_jel(szoveg) >= 4:
        hibak.append("magyar szoveg nem-magyar kiadasban")
    return hibak


def _review_prompt(brief: dict, nyelv_nev: str, valtozas: str = "") -> str:
    orszag = brief.get("country") or "-"
    valtozas = valtozas or "(not computed)"
    piac = _piac_tenyek(brief)
    return f"""MONTHLY / QUARTERLY STATISTICS (the ONLY macro numbers you may use):
{_tenyblokk(brief)}

TODAY'S MARKETS (these are the numbers that changed since yesterday):
{piac or "(no market data available today)"}

WHAT IS NEW SINCE THE PREVIOUS EDITION:
{valtozas}

TASK: Write a macro commentary in {nyelv_nev} for readers in {orszag},
in THREE paragraphs separated by blank lines:

  PARAGRAPH 1 — THE WORLD. What moved on global markets today and what it
  says about the state of the world economy, together with the euro-area and
  US figures. This paragraph stands on its own, NOT as a set of yardsticks
  for the home country.

  PARAGRAPH 2 — HOME. The home economy: its own statistics and its own
  market, and where it stands against the anchor.

  PARAGRAPH 3 — WHAT TO WATCH. The tensions the numbers themselves reveal,
  and what is coming. Where two indicators point in opposite directions;
  where a rate sits against inflation; whether real wages are rising;
  whether an index is near the top or bottom of its yearly range; whether
  today continued the month's trend or broke it; and which of the upcoming
  releases actually matters given all of the above. Four to six sentences.

⚠️ DO NOT RECITE THE TABLE. Every figure you are given is ALREADY printed in
a table directly below your text, with its period and its source. A sentence
that says "gold fell 0.68% and the S&P 500 fell 0.33% and the VIX rose 3.88%"
adds NOTHING — the reader has just read that. Your job is what the numbers
MEAN TOGETHER: which move is the day's real signal and which is noise, where
two figures contradict each other, what a level implies when set against its
yearly range. Name a number only when the sentence needs it as evidence.

⚠️ LEAD WITH WHAT IS NEW. If the "WHAT IS NEW" block names a changed figure
— a rate decision, a fresh inflation print — that is the news, and it belongs
in the FIRST sentence of the paragraph it concerns. A reader who saw
yesterday's commentary must be able to tell in one sentence what is different.
If nothing changed, say so plainly in one clause and move on; do not
manufacture novelty out of a figure that stood still.

⚠️ THE FIRST PARAGRAPH MUST CARRY TODAY. Monthly statistics (a July CPI, a
Q2 GDP) are the same on every day of the month — a commentary built only on
them could be published any day between the 5th and the 25th, and would tell
the reader nothing about today. The market numbers ARE today's: lead with
what actually moved.

Use {REVIEW_MAX_MONDAT} sentences at most — but WRITE A FULL COMMENTARY, not a
summary: the reader has the table right below, so repeating three numbers adds
nothing. Cover the indicators that actually say something, and where several
move together, say what they say together. Plain prose, no headings, no bullet
points, no markdown.

HARD RULES — breaking any of these makes the whole commentary unusable:
1. DIRECTION: you may say a figure rose or fell ONLY where the fact line
   gives an `elozo` value. Where it says `elozo: NINCS`, you do NOT know the
   direction — state the level only, never imply a trend.
2. CAUSE: never explain WHY a MACRO number is what it is. A monthly
   inflation print comes with no explanation attached, and an invented cause
   ("driven by energy prices", "after the central bank's decision") is the
   worst error you can make here.
   ⚠️ If a MARKET HEADLINES block appears above, it covers MARKET moves, not
   the monthly statistics — you may use it for a market sentence, never to
   explain a CPI or GDP figure. (The earlier wording claimed "you have no
   news", which the same prompt then contradicted by handing over headlines.)
3. NUMBERS: use ONLY numbers from the FACTS block, or differences you
   compute between two of them. Never introduce a figure that is not there.
4. NO SOURCES in the text: the table above already carries a source for
   every row. Do not name datasets, agencies or URLs.
5. If two measures of the same thing differ (e.g. harmonised vs national
   core inflation), say plainly that they are DIFFERENT MEASURES, not that
   one is wrong.
6. MARKET MOVES: the daily change is given for each quote. Use it as given;
   never infer a move from a price alone, and never explain WHY a market
   moved — you have no news here, only numbers.
   ⚠️ TWO REAL FAILURES OF THIS RULE, both from the market paragraph:
     * "gold fell 0.72%, but in EURO terms it barely moved because the dollar
       strengthened" — we have NO gold price in euro. A currency you were not
       given is an invented number, however plausible the sentence sounds.
     * "the BUX fell 1%, REFLECTING THE OIL NEWS" — nothing links them. Two
       things moving on the same day is not one causing the other, and a
       reader cannot tell the difference between your inference and a fact.
   You may say two things moved together. You may NOT say one moved BECAUSE
   of the other, and you may NOT convert a price into a currency you were not
   given.
7. A move under about 0.3% on an index or 0.5% on a commodity is noise. Say
   the market was quiet rather than dressing up a rounding difference as an
   event.
8. USE THE HORIZONS. Each quote carries the 1-week, 1-month and 3-month
   change alongside today's. A single day is a data point; the day AGAINST
   the month is a story. Say whether today continued a trend or broke it —
   that is the difference between describing and analysing, and it is what
   the reader cannot see from the table.
9. THE CALENDAR BELONGS TO THE DAILY REPORT, NOT HERE. A separate, shorter
   market text on the same page covers what is due in the coming days. Your
   closing paragraph is about the MACRO TENSIONS instead: the real policy
   rate, real wages, harmonised versus national core inflation, and where
   two real-economy indicators point opposite ways. Repeating the calendar
   would duplicate the other text — the two must not overlap.
10. USE THE 52-WEEK RANGE. Where a fact line gives it, the position within the
   range is often the more telling number: an index 2% off its yearly high
   after a small down day is a different story from the same day near the
   low. The range is given to you — use it, and do not invent one.
11. RELATIONSHIPS THE NUMBERS SUPPORT, and no others: policy rate minus
   inflation (is policy tight in real terms?); wages minus inflation (are
   real wages rising?); harmonised versus national core (different baskets);
   an index against its own yearly range; two real-economy indicators
   pointing opposite ways. These are arithmetic, not speculation.

WHAT IS WORTH SAYING in the HOME paragraph, roughly in this order:
  - prices: headline vs core, and where the two diverge;
  - the policy rate against inflation (is policy tight or loose in real
    terms?) and against the euro-area/US anchor;
  - the real economy: growth, unemployment, industry, retail — and whether
    they point the same way or contradict each other;
  - incomes: wages against inflation is the real-wage direction, and that is
    what a reader feels;
  - anything that stands out sharply against the anchor, in either direction;
  - where the same quantity has two measures (harmonised vs national core),
    say plainly that they are DIFFERENT MEASURES, not that one is wrong.
Skip an indicator rather than padding a sentence about it. Write for an
ordinary newspaper reader, not an economist.

Return ONLY the commentary text. No JSON, no preamble."""


#: nyelv → a modellnek adott nyelvnév. A modell a nyelv NEVÉT érti, nem a
#: kódot — "el" helyett "Greek".
_NYELV_NEV = {
    "hu": "Hungarian", "en": "English", "de": "German", "es": "Spanish",
    "zh": "Chinese", "fr": "French", "pl": "Polish", "ru": "Russian",
    "uk": "Ukrainian", "it": "Italian", "el": "Greek", "tr": "Turkish",
}

#: A szemle modellje. Flash, mert ez rövid, kötött feladat — és a
#: gondolkodás KI, ugyanazon a mért alapon, mint az Economic Briefnél.
REVIEW_MODEL = os.environ.get("AREA_REVIEW_MODEL", "dsflash").strip() or "dsflash"


async def build_area_review(brief: dict, ai_query, valtozas: str = "") -> str:
    """Egy kiadás szöveges makró-szemléje. Sose dob; hibánál ÜRES sztring.

    Az üres sztring itt teljes értékű kimenet: a táblázat ugyanúgy megjelenik,
    csak kommentár nélkül. Egy hibás szemle rosszabb, mint a hiánya — ezért
    minden hibaágon eldobjuk, nem "javítjuk".
    """
    if not ai_query:
        return ""
    tenyek = (brief.get("home") or []) + (brief.get("anchor") or [])
    if len(tenyek) < 4:
        # Négy szám alatt nincs mit összevetni; egy kétsoros "szemle" csak
        # újramondaná a táblázatot.
        return ""
    nyelv = _NYELV_NEV.get(brief.get("lang"), "English")
    try:
        # ⚠️ ALAK-SZERZODES: az `ai_query` elso parametere a MODELL, nem a
        # prompt. Elesben ez "got multiple values for argument 'model'"-t
        # adott mind a 12 kiadasra — es a fail-closed ag miatt szo nelkul
        # ures szemle lett belole. A nevesitett atadas ezt kizarja.
        nyers = await ai_query(
            model=REVIEW_MODEL,
            prompt=_review_prompt(brief, nyelv, valtozas),
            max_tokens=1200,
            # ⚠️ A `caller` EGYBEN IDENTITAS is: a permissions-kapu ebbol
            # dont. Az "area_briefs" nev nem volt regisztralva, ezert a
            # kapu mind a 12 hivast megtagadta ("Unbekannter Soldat").
            # A javitas NEM uj core-instance mintazasa — ez ugyanolyan
            # utemezett Bridge-belso generator, mint az Economic Brief,
            # tehat ugyanazt az identitast hasznalja. Egy uj korlatlan
            # identitas egyetlen tool kedveert rossz csere lenne.
            caller="feldwebel",
            no_thinking=True,   # rövid, kötött feladat — nem elmélkedés
            no_tools=True,      # minden adat a promptban van; a tool itt csábítás
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("area_review(%s): a hivas elbukott: %s",
                       brief.get("lang"), e)
        return ""
    szoveg = _valasz_szovege(nyers).strip()
    hibak = validate_review(szoveg, brief)
    if hibak:
        logger.warning("area_review(%s) ELDOBVA: %s | szoveg: %s",
                       brief.get("lang"), "; ".join(hibak), szoveg[:200])
        return ""
    return szoveg


def _valasz_szovege(nyers) -> str:
    """A modell válaszának kibontása — az `ai_query` alakja hívónként eltér.

    ⚠️ A HIBÁT KI KELL MONDANI. Az `ai_query` a hozzáférés-megtagadást
    NORMÁL VÁLASZKÉNT adja vissza (`{"error": "ZUGANG VERWEIGERT…",
    "status": "denied"}`), nem kivételként. Az első változatom erre üres
    sztringet adott, a fail-closed ág pedig szó nélkül elhagyta a szemlét —
    tizenkét kiadás maradt kommentár nélkül, és a log annyit mondott, hogy
    "ures". A hibaüzenet ELVESZETT a hibatűrésben.
    """
    if isinstance(nyers, str):
        try:
            d = json.loads(nyers)
        except (ValueError, TypeError):
            return nyers
    elif isinstance(nyers, dict):
        d = nyers
    else:
        return str(nyers or "")
    if d.get("error") or d.get("status") == "denied":
        logger.error("area_review: a modellhivas ELUTASITVA — %s",
                     str(d.get("error") or d)[:200])
        return ""
    for kulcs in ("response", "content", "text", "answer", "result"):
        v = d.get(kulcs)
        if isinstance(v, str) and v.strip():
            return v
    logger.warning("area_review: ismeretlen valasz-alak, kulcsok: %s",
                   sorted(d)[:8])
    return ""


# ══════════════════════════════════════════════════════════════════════════
# NAPI PIACI HELYZET — KULON RETEG, KULON FRISSESSEGGEL
# ══════════════════════════════════════════════════════════════════════════
#
# Kommandant, 2026-08-31: "most mar eleg hosszu, de ez meg mindig egy HETES
# ervenyessegu. Tehat ezt eleg hetente cserelni (vagy ha jon vmilyen friss
# adat) — nekunk kell a NAPI piaci helyzet is hozza, ami PLUSZ FRISSESSEGU."
#
# Ez a diagnozis architekturalis: a ket szoveg MAS UTEMU, tehat nem lehet
# egy szoveg.
#
#   MAKRO-SZEMLE   havi/negyedeves statisztikakbol → hetekig ervenyes.
#                  Ujrairas CSAK valtozasra (ujjlenyomat) — es ez helyes:
#                  ugyanabbol az adatbol naponta mas megfogalmazast adni az
#                  olvasonak VALTOZASNAK latszana, holott nem az.
#
#   PIACI HELYZET  a mai kereskedesbol → holnap mar nem igaz.
#                  Naponta tobbszor frissul, es SEMMI kozе a havi
#                  statisztikahoz: ha ujra elmondana az inflaciot, megint
#                  csak ismetles lenne.
#
# A ket szoveg tehat NEM ATFEDO. A promptja is ezt kenyszeriti ki.

#: A napi piaci szoveg promptjanak verzioja — kulon a makro-szemleetol,
#: mert kulon is fejlodik.
#: ⚠️ A VERZIO-BUMP NEM ADMINISZTRACIO. A tarolt pulzus ujrahasznalodik, ha a
#: verzio egyezik — prompt-valtozas verzio-emeles NELKUL tehat NEM LEP ELETBE.
#: 5 → 6: a vilag es a haza szetvalasztva (ket bekezdes, kulon tenysorok).
#: 6 → 7 (12-02): a kulonbsegeket (realhozam, gorbe, szelesseg, haza vs. Europa) a KOD szamolja
#: (`_szamitott_blokk`), a modell csak idezi.
PULSE_PROMPT_VERSION = 7

#: Rovid. Ez nem elemzes, hanem HELYZETJELENTES: mi tortent ma, mi a jel es
#: mi a zaj, mire figyelj. Ami ennel hosszabb, az mar a makro-szemle dolga.
PULSE_MAX_MONDAT = 20
PULSE_MAX_KAR = 4800


def _horgony_roviden(brief: dict) -> str:
    """SZUK makro-horgony a pulzusnak — CSAK viszonyitasra.

    ⚠️ MIERT KELL. A pulzus eddig KIZAROLAG piaci szamokat latott, es ettol
    olyat allitott, amirol adata sem volt: "a kamatkornyezet fokozatos
    szigorodasat mutatja" — miközben egyetlen jegybanki kamatot sem kapott.
    A reálhozam (10 eves hozam minusz inflacio) a legfontosabb egyetlen
    allitas egy hozamrol, es enelkul kimondhatatlan volt.

    ⚠️ ES MIERT CSAK SZUKEN. A teljes makro-tenylista visszahozna az
    atfedest a hetes ervenyessegu szemlevel — pont az ellen keszult a ket
    kulon szoveg.
    """
    sorok = []
    for r in (brief.get("anchor") or []):
        if r.get("indicator") in ("cpi", "core_cpi", "policy_rate",
                                  "unemployment") and r.get("value") is not None:
            sorok.append(f"  {r.get('country')} {r['indicator']}: {r['value']}"
                         + (f" (prev {r['prev_value']})"
                            if r.get("prev_value") is not None else ""))
    if not sorok:
        return ""
    return ("\n\nMACRO ANCHOR — FOR REFERENCE ONLY, do NOT comment on it as a "
            "topic. Use it to place a market number in context (e.g. a bond "
            "yield against inflation = the real yield):\n" + "\n".join(sorok))


def _pulse_prompt(brief: dict, nyelv_nev: str) -> str:
    orszag = brief.get("country") or "-"
    return f"""TODAY'S MARKET DATA (the ONLY numbers you may use):
{_piac_tenyek(brief)}{_horgony_roviden(brief)}{_szamitott_blokk(brief)}

TASK: Write a short market situation report in {nyelv_nev} for readers in
{orszag} — {PULSE_MAX_MONDAT} sentences at most, one paragraph, plain prose.

WHAT THIS IS: a report on TODAY. What moved, what did not, which move is the
day's real signal and which is rounding noise, how today sits against the
week and the month, and what is due in the next few days.

WHAT THIS IS NOT: it is NOT a macro commentary. A separate, longer text on
the same page already covers inflation, GDP, wages and the policy rate from
the monthly statistics. Do NOT repeat those — if you find yourself writing
about last month's inflation print, you are writing the wrong text.

HARD RULES — breaking any of these makes the report unusable:
1. Use ONLY the numbers above. Never introduce a figure that is not there,
   and never convert a price into a currency you were not given. Every
   spread, gap and real yield is already in the COMPUTED BY CODE block —
   quote it from there; never subtract two numbers yourself.
2. CAUSE — READ THIS CAREFULLY, THE RULE DEPENDS ON WHAT YOU WERE GIVEN.
   If a MARKET HEADLINES block is present above, you MAY name a cause — but
   ONLY one that a headline actually states. Quote the substance, not the
   outlet. If there is no headlines block, or no headline covers the move,
   you may NOT explain it: two things moving on the same day is not one
   causing the other, and the reader cannot tell your inference from a fact.
   Never write "probably because" — either a headline says it or you say
   nothing.
   ⚠️ HEADLINES MARKED ⟨OPINION/RECOMMENDATION⟩ ARE NOT EVENTS. They are
   someone's advice ("5 Stocks To Buy", "Why the rally could run"). You MAY
   mention them — what the market is talking about is itself information —
   but ONLY as what they are: attribute them ("one analysis argues…",
   "commentary is calling for…") and NEVER state them as fact or as a cause
   of a move. An unlabelled recommendation reads as a market fact, and that
   is you giving investment advice in a newspaper's name.
3. A move under about 0.3% on an index or 0.5% on a commodity is noise. Say
   the session was quiet rather than dressing up a rounding difference.
4. The daily change and the 1-week / 1-month figures are given. Use them as
   given; the day AGAINST the month is the story — say whether today
   continued a trend or broke it.
5. USE EVERY QUOTE, NAME THE ONES THAT CARRY THE POINT. You are given ~25
   quotes; consider all of them when reaching a conclusion, and name the ones
   your sentence rests on. (The earlier wording — "do not list every
   instrument" — was read as "mention few", and the report named 8 of 25
   while using a quarter of the space. Do not recite the table; DO use it.)
6. TWO THINGS MOVING TOGETHER IS NOT ONE CAUSING THE OTHER. "The BUX fell,
   dragged down by OTP" needs index weights, which you do not have. Say they
   moved together. And a PRICE IS NOT DEMAND: "gold is up 11% in a month,
   showing strong demand" invents a cause — you have no volume, no
   positioning. Say what moved, not why, unless a headline says why.
7. SUPERLATIVES COME FROM THE RANKINGS BLOCK ONLY. Never write "the biggest
   move" from memory: the rankings are computed for you. (Measured failure:
   the report called oil's +7.87% month "the strongest flow on the market"
   and then named gold's +11.16% in the very next sentence.)
8. A QUIET DAY IS NOT AN EMPTY REPORT. If nothing moved much, the report is
   about POSITION and TREND, not about the day: where things sit in their
   52-week range, what the month and quarter say, which trends are intact.
9. No headings, no bullet points, no markdown, no source names.
10. ⛔ TWO PARAGRAPHS, IN THIS ORDER, AND THEY DO NOT MIX.
    FIRST the WORLD: written ONLY from the WORLD lines and the US sector,
    volatility, curve and currency measures. Every reader of every edition
    gets the same world, so this paragraph must contain NOTHING that depends
    on which country reads it — no home index, no home currency, no local
    share. The world facts you are given are identical in every edition;
    if your world paragraph differs between editions, you invented something.
    THEN the HOME: written ONLY from the HOME lines, and placed against the
    world (the home index against the European benchmark, the home currency,
    the largest home share). If there are no HOME lines, write the world
    paragraph only and stop — do NOT pad it with world numbers a second time.

WHAT THE NUMBERS LET YOU SAY — these are ARITHMETIC, not speculation, and
they are what makes this a report rather than a list. Use the ones the day
actually supports:
  · BREADTH — THREE MEASURES, all given to you: the WORLD TODAY line (how
    many world quotes there are and how many stayed inside the noise
    threshold — use THAT line, never your own count, and never the HOME
    line for a world statement); how many of the eleven US sectors closed
    higher; and the equal-weighted S&P against the cap-weighted one. If the
    equal-weighted index lags, a handful of large companies is holding the
    market up — that is a narrow advance, and it is worth saying.
  · RISK APPETITE: the VIX, small caps against large caps, bitcoin, gold, and
    the two risk-sensitive currencies (a stronger Swiss franc means caution,
    a stronger Australian dollar the opposite) — do they agree? Agreement is a
    regime; disagreement is the story.
  · VOLATILITY BEYOND EQUITIES: bond, oil and gold volatility are given
    separately. Equity calm alongside bond stress is a warning the equity
    index alone will not show you.
  · THE CURVE: the 30-year yield minus the 10-year. Whether it widened or
    narrowed over the month says more than either level alone.
  · REAL YIELD: the 10-year against US inflation from the macro anchor. A
    yield means little until it is set against prices.
  · CORRELATION BREAKS: gold and yields usually move opposite ways; copper
    and equities usually move together. When they do not, that is the single
    most informative thing on the page.
  · CURRENCY CONSISTENCY: if the dollar index rose but EUR/USD also rose,
    the move is somewhere else. And if the home currency is flat while
    EUR/USD moved, then it was the EURO that moved, not the home currency.
  · THE YEAR IN ONE LINE: which quotes sit at the top of their 52-week range
    (above 90%) and which at the bottom (below 10%).
  · TREND LADDER: today against the week, the month and the quarter. Four
    signs pointing one way is a trend; today against the other three is a
    break.
  · HOME AGAINST THE WORLD (the SECOND paragraph only): the home index
    against the European benchmark, the largest home share against the home
    index. Never in the world paragraph.
  · WHAT IS DUE: the upcoming release measured against the CURRENT level of
    that same indicator from the macro anchor.

⚠️ WHAT A LEVEL MEANS — DIRECTION IS NOT THE SAME AS GOOD OR BAD:
  · VIX at the top of its range = fear; at the bottom = calm.
  · A yield at the top of its range = tight financial conditions.
  · The home currency at the top of an EUR/xxx range = a WEAK home currency
    (more units per euro), not a strong one.
  · A rising dollar index = a strong dollar, which pressures commodities.
  · An index at the top of its range = near its yearly high.

Return ONLY the report text."""


async def build_market_pulse(brief: dict, ai_query, valid_review=None) -> str:
    """A kiadás NAPI piaci helyzetjelentése. Sose dob; hibánál üres sztring."""
    if not ai_query:
        return ""
    m = brief.get("market") or {}
    if len((m.get("global") or {})) + len((m.get("home") or {})) < 3:
        # Harom jegyzes alatt nincs mirol "helyzetet" irni.
        return ""
    nyelv = _NYELV_NEV.get(brief.get("lang"), "English")
    try:
        nyers = await ai_query(
            model=REVIEW_MODEL,
            prompt=_pulse_prompt(brief, nyelv),
            max_tokens=900,
            caller="feldwebel",
            no_thinking=True,
            no_tools=True,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("market_pulse(%s): a hivas elbukott: %s",
                       brief.get("lang"), e)
        return ""
    szoveg = _valasz_szovege(nyers).strip()
    hibak = (valid_review or validate_review)(szoveg, brief)
    # A hosszkorlat itt SZIGORUBB, mint a makro-szemlenel.
    if szoveg and len(szoveg) > PULSE_MAX_KAR:
        hibak = list(hibak) + [f"tul hosszu ({len(szoveg)} kar)"]
    if hibak:
        logger.warning("market_pulse(%s) ELDOBVA: %s | szoveg: %s",
                       brief.get("lang"), "; ".join(hibak), szoveg[:200])
        return ""
    return szoveg


def _nan_mentes(o):
    """NaN/Infinity kiszurese a teljes payloadbol — VEGSO vedohalo.

    ⚠️ MIERT KELL A FORRAS-SZINTU SZURES MELLE IS. Egy NaN nem robban:
    a `json.dumps` alapertelmezesben `NaN`-t ir ki, a `json.loads` vissza is
    olvassa, es a hiba CSAK a HTTP-hataron jelentkezik, ahol a Starlette
    `allow_nan=False`-szal kodol — HTTP 500 formajaban, egyetlen nyelven.
    Ket napig is elelhet eszrevetlenul.
    """
    import math
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _nan_mentes(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_nan_mentes(v) for v in o]
    return o


def store_area_briefs(get_db, briefs: dict) -> int:
    """A 12 kiadás eltárolása a `briefs` táblába, kiadásonként egy sor.

    Ugyanaz a tábla, mint az Economic Briefé (kind='area'), mert ugyanaz a
    kérdés: "mi a legutóbbi X?" — es a fajl-archivum EFEMER, minden deploy
    elmossa. Ami nincs a /data koteten, az nincs.
    """
    if not briefs:
        return 0
    n = 0
    try:
        conn = get_db()
        conn.execute(
            "CREATE TABLE IF NOT EXISTS briefs ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,"
            " session TEXT NOT NULL, asof TEXT NOT NULL,"
            " lang TEXT NOT NULL DEFAULT 'hu', payload TEXT NOT NULL,"
            " created_at TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_briefs_kind_asof "
                     "ON briefs(kind, session, asof DESC)")
        most = datetime.now(timezone.utc).isoformat()
        for lang, payload in briefs.items():
            conn.execute(
                "INSERT INTO briefs (kind, session, asof, lang, payload, created_at) "
                "VALUES ('area','daily',?,?,?,?)",
                (payload.get("asof", most), lang,
                 json.dumps(_nan_mentes(payload), ensure_ascii=False,
                            allow_nan=False), most))
            n += 1
        conn.commit()
        conn.close()
    except Exception as e:  # noqa: BLE001
        logger.error("area_briefs: tarolas sikertelen: %s", e)
        return 0
    return n


def load_area_brief(get_db, lang: str) -> dict | None:
    """A `lang` kiadas LEGUTOBBI makro-briefje. Sose dob."""
    try:
        conn = get_db()
        r = conn.execute(
            "SELECT payload, asof, created_at FROM briefs "
            "WHERE kind='area' AND lang=? ORDER BY id DESC LIMIT 1",
            (lang,)).fetchone()
        conn.close()
        if not r:
            return None
        d = json.loads(r["payload"])
        d["created_at"] = r["created_at"]
        return d
    except Exception as e:  # noqa: BLE001
        logger.warning("area_briefs: betoltes sikertelen (%s): %s", lang, e)
        return None


async def cron_pulse(get_db, statdata_call, ai_query=None,
                     echolot_query=None) -> dict:
    """CSAK a napi piaci helyzet frissitese — a makro-szemle valtozatlan.

    ⚠️ EZ A LENYEG (Kommandant, 2026-08-31): a makro-szemle HETES
    ervenyessegu, a piaci helyzet NAPI. Ket kulon utem, ket kulon cron.
    Egy kozos futas vagy feleslegesen iratna ujra a makrot, vagy elavultan
    hagyna a piacot — a ketto nem hozhato kozos nevezore.

    A tarolt kiadas tobbi mezojet NEM banthatjuk: a makro-tablazat, a
    hianylista es a szemle ugy marad, ahogy a napi cron hagyta.

    ARCHIVALAS (Kommandant dontese, 2026-09-01: "A nap zarokepe az
    erdekes."): a napon beluli pulzusok FELULIRJAK egymast — az Echolot
    `macro_area` tablaja (nyelv, datum) kulcsu —, tehat az archivumban a nap
    UTOLSO helyzetjelentese marad. Ez szandekos: egy visszaolvasonak a nap
    zarokepe kell, nem harom reszlet.
    ⚠️ Ebbol kovetkezik, hogy az UTOLSO futasnak zaras UTAN kell lennie
    (21:30 UTC) — kulonben az archivum sose latna a zaroerteket.
    """
    if not ai_query:
        return {"updated": 0, "ok": False, "error": "nincs ai_query"}
    n = 0
    for lang in AREA_COUNTRY:
        regi = load_area_brief(get_db, lang)
        if not regi:
            continue
        try:
            regi["market"] = await fetch_market(
                    statdata_call, lang, echolot_query)
        except Exception as e:  # noqa: BLE001
            logger.warning("cron_pulse(%s): piaci lekeres elbukott: %s", lang, e)
            continue
        pulzus = await build_market_pulse(regi, ai_query)
        if not pulzus:
            continue
        regi["market_pulse"] = pulzus
        regi["pulse_prompt_version"] = PULSE_PROMPT_VERSION
        regi["pulse_asof"] = datetime.now(timezone.utc).isoformat()
        if store_area_briefs(get_db, {lang: regi}):
            n += 1
    logger.info("cron_pulse: %d/%d kiadas piaci helyzete frissitve",
                n, len(AREA_COUNTRY))
    return {"updated": n, "ok": n > 0}


def _orzo(get_db, briefs: dict) -> int:
    """Ne veszítsük el a tegnapi jó hazai blokkot egy üres futás miatt.

    Visszaadja, hány kiadás ÖRÖKÖLTE a korábbi adatot. A megtartott blokk
    JELÖLVE van (`home_stale` + `home_asof`), hogy a megjelenítés kimondhassa
    — egy csendben átvett tegnapi táblázat ugyanaz a hazugság-osztály lenne,
    mint az üres.
    """
    orokolt = 0
    for lang, uj in briefs.items():
        if uj.get("home") or not AREA_COUNTRY.get(lang):
            continue                     # van adat, vagy nincs is hazai ág
        regi = load_area_brief(get_db, lang)
        regi_home = (regi or {}).get("home") or []
        if not regi_home:
            continue                     # nem volt mit menteni
        kor_nap = None
        try:
            elozo = datetime.fromisoformat(
                str(regi.get("home_asof") or regi.get("asof") or ""))
            if elozo.tzinfo is None:
                elozo = elozo.replace(tzinfo=timezone.utc)
            kor_nap = (datetime.now(timezone.utc) - elozo).total_seconds() / 86400
        except (TypeError, ValueError):
            kor_nap = None
        if kor_nap is not None and kor_nap > HOME_MEGTARTAS_NAP:
            logger.error(
                "area_briefs(%s): a hazai blokk URES, es a tarolt is REGI "
                "(%.1f nap > %.1f) — NEM oroklunk, inkabb legyen ures",
                lang, kor_nap, HOME_MEGTARTAS_NAP)
            continue
        uj["home"] = regi_home
        uj["home_stale"] = True
        uj["home_asof"] = regi.get("home_asof") or regi.get("asof")
        orokolt += 1
        logger.error(
            "area_briefs(%s): a mai panel URES hazai blokkot adott — a "
            "%s-i adatot ORÖKÖLTUK (%d mutato), `home_stale` jelolessel. "
            "A PANEL-HIVAST KI KELL VIZSGALNI.",
            lang, str(uj["home_asof"])[:10], len(regi_home))
    return orokolt


async def cron_entry(get_db, statdata_call, ai_query=None,
                     echolot_query=None) -> dict:
    """Napi futas: 12 kiadas eloallitasa, szemleje es tarolasa. Sose dob.

    Az `ai_query` OPCIONALIS: nelkule a szamok ugyanugy elkeszulnek, csak a
    szoveges szemle marad el. A tablazat a termek, a szemle a raadas — ha a
    modell nem elerheto, az elsotol nem eshetunk el.
    """
    briefs = await build_area_briefs(statdata_call, echolot_query=echolot_query)
    # ⚠️ A TAROLAS ELOTT: egy atmeneti panel-bukas ne nullazza ki a tegnapi
    # jo adatot. Lasd `_orzo` es `HOME_MEGTARTAS_NAP`.
    orokolt = _orzo(get_db, briefs)
    if ai_query:
        for lang, b in briefs.items():
            # ── AMI NEM VÁLTOZOTT, AZT NE ÍRJUK ÚJRA ──────────────────
            regi = load_area_brief(get_db, lang)
            b["fingerprint"] = makro_ujjlenyomat(b)
            valt = valtozasok(b, regi)
            piac = _piac_mozdult(b)
            b["changes"] = valt
            valtozatlan = (regi is not None
                           and regi.get("fingerprint") == b["fingerprint"]
                           and regi.get("review_prompt_version")
                               == REVIEW_PROMPT_VERSION
                           and not piac and (regi.get("review") or "")
                           # 12-02: a november végi hiba magyarul írt néhány idegen kiadást; a tárolt
                           # magyar szövegű szemle nem hasznosítható újra, a következő futás újraírja
                           and not (lang != "hu" and _magyar_jel(regi.get("review") or "") >= 4))
            if valtozatlan:
                # A tárolt szemle marad. NULLA token — és stabilabb is: a
                # modell nem determinisztikus, tehát ugyanabból az adatból
                # naponta MÁS megfogalmazást adna, ami az olvasónak
                # változásnak látszana, holott nem az.
                b["review"] = regi["review"]
                b["review_prompt_version"] = REVIEW_PROMPT_VERSION
                b["review_reused"] = True
                logger.info("area_review(%s): valtozatlan makro es csendes "
                            "piac — a tarolt szemle marad", lang)
            else:
                # ⚠️ `else`, NEM `continue`. Eredetileg `continue` allt itt, de
                # a napi piaci pulzus ALATTA keszul — a `continue` atugrotta
                # volna, es a valtozatlan makroju kiadasok NEM kaptak volna
                # napi piaci szoveget. Pont azok, ahol a makro nem valtozik:
                # a honap kozepetol a legtobb kiadas.
                b["review"] = await build_area_review(
                    b, ai_query, _valtozas_blokk(valt, piac))
                b["review_prompt_version"] = REVIEW_PROMPT_VERSION
            # A NAPI PIACI HELYZET MINDIG UJRAIRODIK — ez a lenyege. A
            # makro-szemle hetekig ervenyes, ez holnap mar nem igaz.
            #
            # ⚠️ A BEHUZAS ITT NEM STILUS. Elso valtozatban ez a harom sor a
            # CIKLUSON KIVUL allt, igy csak az UTOLSO kiadas kapott napi
            # piaci szoveget — a masik tizenegy nemaan kimaradt, es a
            # `with_pulse` szamlalo 1-et mutatott volna 12 helyett.
            b["market_pulse"] = await build_market_pulse(b, ai_query)
            b["pulse_prompt_version"] = PULSE_PROMPT_VERSION
            b["pulse_asof"] = datetime.now(timezone.utc).isoformat()
    n = store_area_briefs(get_db, briefs)
    teljes = sum(1 for b in briefs.values() if b.get("home"))
    pulzusok = sum(1 for b in briefs.values() if b.get("market_pulse"))
    szemles = sum(1 for b in briefs.values() if b.get("review"))
    ujrahasznalt = sum(1 for b in briefs.values() if b.get("review_reused"))
    logger.info("area_briefs: %d kiadas tarolva, ebbol %d-nek van HAZAI blokkja "
                "(a tobbi csak a kozos horgonyt kapja), %d-nek szoveges szemleje",
                n, teljes, szemles)
    return {"stored": n, "with_home": teljes, "with_review": szemles,
            "with_pulse": pulzusok, "review_reused": ujrahasznalt,
            "home_inherited": orokolt,
            "langs": sorted(briefs), "ok": n > 0}
