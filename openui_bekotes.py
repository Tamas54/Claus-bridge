"""OPENUI A KABINBAN (2026-12-02) — generatív felület minden ügynöknek: a válaszban egy ```openui blokk, a kabin rajzol.

MIÉRT
-----
A Kommandant (12-02): „https://github.com/thesysdev/openui oké — és a kabinba minden agent tudja használni ezt is.”
Majd: „és a stúdióba mehessen anyagként is, ha szép!” Az OpenUI Lang (MIT) egy tömör nyelv, amiben a modell felületet ír
(táblázat, diagram, összevetés, idővonal, űrlap); a felsőbb könyvtár a komponensekből a modell útmutatóját is adja.

HOGYAN
------
* RAJZOLÁS: a kabin (static/app/openui.js) a felsőbb lang-core elemzőjével (előre buildelt bundle,
  static/app/openui/) bármelyik üzenet ```openui blokkját kirajzolja — a Feldwebel, a Leutnant, a Coordinator, a
  feladat-ügynökök, a Nachtschicht és a Faber szövegében egyaránt (a kabin közös `md()`-jén át).
* LÁBNYOM: az útmutató (atvett/openui/prompt.txt, ~7 ezer karakter) NEM megy minden hívással. A rejtett `felulet`
  kategória (feldwebel/eszkoz_ut.py) hozza, és csak a kód tölti elő (`kell_elotoltes`, LLM nélkül): a kör a kabinba
  megy (vagy háttérkör, vagy diasor/dokumentum készül), ÉS a kérés felületet kíván (táblázat, diagram, összevetés,
  idővonal, űrlap). A rendszerszöveg és az eszközlista bájtra ugyanaz marad (a cache-töréspont mögött jön).
* SZÖVEGES TARTALÉK: a Telegram (`server._telegram_kuld`) és a többi csatorna (`csatornak.Kozpont.kuld`) a blokk helyett
  olvasható szöveget kap (`tg_tartalek`, `tartalek`): táblázat szövegként, diagram helyett a számok. Nyers Lang soha.
* GOMB ÉS ŰRLAP = ESEMÉNY: a generált gomb semmit nem csinál közvetlenül; a kabin a gomb mondatát (és az űrlap
  értékeit) a Bridge-nek küldi (`api_esemeny`), az a Kommandant üzeneteként fut egy körben, ahol MINDEN nem-olvasó,
  nem-tervezet lépés javaslat lesz a munkapadon (`kapu_elott` → `bizalom.javaslat`, a mai jóváhagyó gombok útja). A
  kifelé ható cselekvés így tervezetig megy, akármelyik módban áll a bizalmi kapu.
* STUDIO: `felulet_studio` (a `felulet` kategória eszköze) és a kabin „Studióba” gombja (`api_studio`): a blokk képpé
  (PNG + SVG, világos/sötét) és adattá alakul (openui_kep.py), a minőségkapu után a `melleklet.studioba` úton (a
  meglévő Studio-feltöltés) a Kommandant Studiójába megy.

KAPCSOLÓ
--------
`OPENUI_KABIN` = be (alap) | ki. Ki: nincs előtöltés és nincs Studio-eszköz (a modell nem ír blokkot); a rajzolás, a
szöveges tartalék és a gomb kapuja ettől függetlenül mindig él (biztonsági és olvashatósági réteg).

MIT AD
------
`van_blokk`, `tartalek`, `tg_tartalek`, `szandek`, `kell_elotoltes`, `utmutato`, `eszkoz_definiciok`, `hiv`,
`kapu_elott`, `kabin_utak` (a ui_kabin regisztrálja, `_vedett`-tel).
"""
from __future__ import annotations

import contextvars
import html
import json
import logging
import os
import re
import unicodedata

import openui_lang as L

logger = logging.getLogger("openui_bekotes")

KAPCSOLO = "OPENUI_KABIN"
KATEGORIA = "felulet"
ESZKOZ = "felulet_studio"
PROMPT_UT = L.KONYVTAR_UT.parent / "prompt.txt"
KABIN_LINK = "/app/"


def aktiv() -> bool:
    return (os.environ.get(KAPCSOLO) or "be").strip().lower() not in ("ki", "0", "off", "false", "nem")


def van_blokk(szoveg: str) -> bool:
    return bool(szoveg) and "```openui" in szoveg


# ══ 1. SZÖVEGES TARTALÉK ════════════════════════════════════════════════════════════════════════════════════════
# A Telegram és a többi csatorna a blokk helyett ezt kapja. Markdown-szerű köztes alak (**félkövér**, ```táblázat```),
# a Telegram ebből HTML-t kap. Keskeny képernyőre (≈ 36 jel) a túl széles táblázat soronkénti listává alakul.

TABLA_MAX_SZEL = 36
SOR_MAX = 40
_JEL = {"info": "ℹ️", "warning": "⚠️", "error": "⛔", "success": "✅", "neutral": "•"}
_ALLAPOT = {"done": "✓", "current": "▶", "next": "○"}


def hu_szam(v) -> str:
    """Szám magyarul: ezres tagolás szóközzel, tizedesvessző, legfeljebb két tizedes. Szövegnél maga a szöveg."""
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "igen" if v else "nem"
    if isinstance(v, str):
        return v
    if not isinstance(v, (int, float)):
        return str(v)
    f = float(v)
    if f != f:
        return "–"
    k = round(f, 2)
    if k == int(k):
        s = f"{int(k):,}"
    else:
        tized = 1 if round(k, 1) == k else 2
        s = f"{k:,.{tized}f}"
    return s.replace(",", " ").replace(".", ",")


def _cella(v) -> str:
    if L._elem(v):
        return " ".join(_szoveg_sorok(v)).strip()
    if isinstance(v, list):
        return ", ".join(_cella(x) for x in v)
    return hu_szam(v) if not isinstance(v, str) else v


def _tabla(fejlec: list[str], sorok: list[list[str]], jobbra: list[bool]) -> list[str]:
    """Egyforma szélességű oszlopok (```kódblokk```) — vagy, ha a telefonon nem férne el, soronkénti lista."""
    szel = [max([len(h)] + [len(r[i]) for r in sorok if i < len(r)]) for i, h in enumerate(fejlec)]
    if sum(szel) + 3 * (len(szel) - 1) <= TABLA_MAX_SZEL:
        def sor(cellak):
            return " │ ".join((c.rjust(szel[i]) if jobbra[i] else c.ljust(szel[i])) for i, c in enumerate(cellak)).rstrip()
        return ["```", sor(fejlec), "─" * (sum(szel) + 3 * (len(szel) - 1))] + [sor(r + [""] * (len(fejlec) - len(r)))
                                                                              for r in sorok] + ["```"]
    out = []
    for r in sorok:
        if not r:
            continue
        reszek = [f"{fejlec[i]}: {c}" for i, c in enumerate(r[1:], start=1) if c and i < len(fejlec)]
        out.append(f"• **{r[0]}**" + (f" — {'; '.join(reszek)}" if reszek else ""))
    return out


def _cimke(cim: str | None, egyseg: str | None) -> str:
    return (cim or "Diagram") + (f" ({egyseg})" if egyseg else "")


def _szoveg_sorok(n) -> list[str]:
    """Egy elem (és gyerekei) szöveges alakja, soronként."""
    if isinstance(n, list):
        out = []
        for x in n:
            out += _szoveg_sorok(x)
        return out
    if not L._elem(n):
        return [hu_szam(n)] if isinstance(n, (int, float, str)) and n != "" else []
    t, p = n["typeName"], n["props"]
    if t in ("Card", "Stack"):
        return _szoveg_sorok(p.get("children") or [])
    if t == "CardHeader":
        return [f"**{p['title']}**" + (f" — {p['subtitle']}" if p.get("subtitle") else "")] if p.get("title") else (
            [p["subtitle"]] if p.get("subtitle") else [])
    if t == "TextContent":
        return [str(p.get("text") or "")]
    if t == "Callout":
        return [f"{_JEL.get(p.get('variant'), '•')} **{p.get('title', '')}**: {p.get('description', '')}"]
    if t == "Stat":
        s = f"**{p.get('label', '')}**: {hu_szam(p.get('value'))}" + (f" {p['unit']}" if p.get("unit") else "")
        return [s + (f" ({p['delta']})" if p.get("delta") else "")]
    if t == "TagBlock":
        return [" · ".join(f"[{x}]" for x in (p.get("tags") or []))]
    if t == "ListBlock":
        szam = p.get("variant") == "number"
        tetelek = [x for x in (p.get("items") or []) if L._elem(x)]
        return [(f"{i}. " if szam else "• ") + it["props"].get("title", "")
                + (f" — {it['props']['subtitle']}" if it["props"].get("subtitle") else "")
                for i, it in enumerate(tetelek, start=1)]
    if t == "Timeline":
        return [f"{_ALLAPOT.get(it['props'].get('status'), '•')} {it['props'].get('date', '')} — "
                f"**{it['props'].get('title', '')}**" + (f": {it['props']['details']}" if it["props"].get("details") else "")
                for it in (p.get("items") or []) if L._elem(it)]
    if t == "Table":
        cols = [c for c in (p.get("columns") or []) if L._elem(c)]
        if not cols:
            return []
        fej = [c["props"].get("label", "") + (f" ({c['props']['unit']})" if c["props"].get("unit") else "") for c in cols]
        adat = [c["props"].get("data") if isinstance(c["props"].get("data"), list) else [] for c in cols]
        n_sor = max((len(d) for d in adat), default=0)
        sorok = [[_cella(d[i]) if i < len(d) else "" for d in adat] for i in range(min(n_sor, SOR_MAX))]
        jobbra = [c["props"].get("type") == "number" for c in cols]
        tobb = [f"(+{n_sor - SOR_MAX} sor a kabinban)"] if n_sor > SOR_MAX else []
        return _tabla(fej, sorok, jobbra) + tobb
    if t == "CompareTable":
        tetelek = [str(x) for x in (p.get("items") or [])]
        out = []
        for r in (p.get("rows") or []):
            if not L._elem(r):
                continue
            rp = r["props"]
            ertekek = rp.get("values") or []
            legjobb = _legjobb(ertekek, rp.get("better"))
            reszek = [f"{tetelek[i] if i < len(tetelek) else i + 1} {_cella(v)}{' ✓' if i == legjobb else ''}"
                      for i, v in enumerate(ertekek)]
            out.append(f"• **{rp.get('label', '')}**" + (f" ({rp['unit']})" if rp.get("unit") else "") + ": "
                       + " · ".join(reszek))
        if p.get("best"):
            out.append(f"Javasolt: **{p['best']}**")
        return out
    if t in ("BarChart", "LineChart", "HorizontalBarChart"):
        cimkek = [str(x) for x in (p.get("labels") or [])]
        out = [f"📊 **{_cimke(p.get('title'), p.get('unit'))}**"]
        sorozatok = [s for s in (p.get("series") or []) if L._elem(s)]
        for s in sorozatok:
            ert = s["props"].get("values") or []
            elo = f"{s['props'].get('category', '')}: " if len(sorozatok) > 1 else ""
            out.append(elo + " · ".join(f"{c} {hu_szam(ert[i]) if i < len(ert) else '–'}" for i, c in enumerate(cimkek)))
        return out
    if t == "PieChart":
        cimkek, ert = p.get("labels") or [], p.get("values") or []
        ossz = sum(float(x) for x in ert if isinstance(x, (int, float))) or 1.0
        return [f"🥧 **{_cimke(p.get('title'), p.get('unit'))}**",
                " · ".join(f"{c} {hu_szam(ert[i])} ({hu_szam(round(100 * float(ert[i]) / ossz, 1))}%)"
                           for i, c in enumerate(cimkek) if i < len(ert) and isinstance(ert[i], (int, float)))]
    if t == "Form":
        mezok = [f["props"].get("label", "") for f in (p.get("fields") or []) if L._elem(f)]
        return [f"📝 Űrlap a kabinban ({', '.join(mezok)}): {KABIN_LINK}"]
    if t == "Buttons":
        cimkek = [b["props"].get("label", "") for b in (p.get("buttons") or []) if L._elem(b)]
        return [f"Gombok a kabinban: {', '.join('«' + c + '»' for c in cimkek)}"] if cimkek else []
    if t == "Button":
        return [f"Gomb a kabinban: «{p.get('label', '')}»"]
    return []


def _legjobb(ertekek: list, irany: str | None) -> int | None:
    if irany not in ("higher", "lower"):
        return None
    szamok = [(i, float(v)) for i, v in enumerate(ertekek) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not szamok:
        return None
    return (max if irany == "higher" else min)(szamok, key=lambda x: x[1])[0]


def blokk_szoveg(forras: str) -> str:
    """Egy blokk forrása → olvasható szöveg (markdown-szerű). Elemezhetetlen blokkból is csak utalás lesz, nem Lang."""
    try:
        r = L.elemez(forras)
    except Exception as e:  # noqa: BLE001 — a tartalék sosem dob
        logger.warning("openui: a blokk nem elemezhető: %s", e)
        r = None
    sorok = _szoveg_sorok(r.gyoker) if r is not None and r.gyoker else []
    sorok = [s for s in sorok if s is not None]
    if not sorok:
        return f"(A felület a kabinban látható: {KABIN_LINK})"
    return "\n".join(sorok)


def tartalek(szoveg: str) -> str:
    """A szöveg minden ```openui blokkja helyett a szöveges alakja (sima csatornákra: Signal, WhatsApp, e-mail…)."""
    if not van_blokk(szoveg):
        return szoveg
    try:
        out, i = [], 0
        for b in L.kinyer(szoveg):
            out.append(szoveg[i:b.eleje])
            out.append(blokk_szoveg(b.forras).replace("**", "").replace("```\n", "").replace("\n```", ""))
            i = b.vege
        out.append(szoveg[i:])
        return "".join(out)
    except Exception as e:  # noqa: BLE001
        logger.warning("openui: a tartalék nem készült el: %s", e)
        return re.sub(r"```openui[\s\S]*?(```|$)", f"(A felület a kabinban látható: {KABIN_LINK})", szoveg)


def _tg_html(md: str) -> str:
    """A köztes alak → Telegram-HTML: escape, ```…``` → <pre>, **x** → <b>."""
    reszek = re.split(r"(```\n?[\s\S]*?```)", md)
    out = []
    for r in reszek:
        if r.startswith("```"):
            out.append("<pre>" + html.escape(r.strip("`").strip("\n")) + "</pre>")
        else:
            e = html.escape(r)
            out.append(re.sub(r"\*\*([^*\n]+?)\*\*", r"<b>\1</b>", e))
    return "".join(out)


def tg_tartalek(tg_html: str) -> str:
    """A Telegramra menő (HTML-escape-elt) szöveg blokkjai helyett a szöveges alak, Telegram-HTML-ben. Sosem dob."""
    if not van_blokk(tg_html):
        return tg_html
    try:
        out, i = [], 0
        for b in L.kinyer(tg_html):
            out.append(tg_html[i:b.eleje])
            forras = html.unescape(re.sub(r"</?(b|i|code|pre|u|s)>", "", b.forras))
            out.append(_tg_html(blokk_szoveg(forras)))
            i = b.vege
        out.append(tg_html[i:])
        return "".join(out)
    except Exception as e:  # noqa: BLE001
        logger.warning("openui: a Telegram-tartalék nem készült el: %s", e)
        return re.sub(r"```openui[\s\S]*?(```|$)", f"(A felület a kabinban látható: {KABIN_LINK})", tg_html)


# ══ 2. ELŐTÖLTÉS (a lábnyom) ════════════════════════════════════════════════════════════════════════════════════

#: a felületet kívánó kérés (ékezet nélkül): táblázat, diagram, összevetés, idővonal, űrlap, KPI-kártyák
_SZANDEK = re.compile(
    r"tablazat|diagram|grafikon|\bchart|kimutatas|abran\b|abrat\b|"
    r"osszevet|osszehasonlit|vesd\s+ossze|hasonlitsd\s+ossze|egymas\s+mellett|"
    r"idovonal|timeline|utemterv|menetrend\b|"
    r"\burlap|kitoltheto|\bkpi\b|mutatoszam|dashboard|muszerfal|"
    r"\bvizualis|szemleltes|\bmutasd\s+(be\s+)?(egy\s+)?(abran|tablaban|kartyan|grafikonon)")


def _ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def szandek(szoveg: str) -> bool:
    """A kérés felületet kíván-e (LLM nélkül)."""
    return bool(_SZANDEK.search(_ekezet_nelkul(szoveg)))


def kabin_kor() -> bool:
    """A kör válasza a kabinba megy-e (nyitott webes `Kimenet`)."""
    try:
        import kimenet
        k = kimenet.AKTUALIS.get()
        return k is not None and k.nyitva and k.csatorna == "web"
    except Exception:  # noqa: BLE001
        return False


#: diasor, prezentáció, dokumentum készül (a blokk a Studióba mehet anyagként) — a puszta „táblázat” szó nem ilyen
_STUDIO = re.compile(r"diasor|prezentaci|\bpptx|\bdocx|keynote|\bpakli|\bdiak(at|ba|on)?\b|\bdia(ra|ba)\b|studio|"
                     r"word\s*(dokumentum|fajl)|dokumentumba|jelentesbe|anyagkent")


def kell_elotoltes(szoveg: str, kategoriak=(), *, hatter: bool = False) -> bool:
    """Előtöltődjön-e a `felulet` kategória: a kapcsoló be, a kérés felületet kíván, és a válasz a kabinba megy (kabin-
    kör vagy háttérkör, amelynek eredményét a kabin mutatja), vagy diasor/dokumentum készül (Studio-anyag). Telegram-
    körben (a kérdés ott hangzott el) nem: ott a szöveg a jó válasz, és a kör nem drágul. `kategoriak`: a kör eddigi
    előtöltése (a hívó adja; a döntés ma a szövegből jön)."""
    if not aktiv() or not szandek(szoveg):
        return False
    return kabin_kor() or hatter or bool(_STUDIO.search(_ekezet_nelkul(szoveg)))


def utmutato() -> str:
    """A rejtett kategória útmutatója: a felsőbb generátor kimenete (prompt.txt) + a Studio-eszköz egy mondata."""
    try:
        alap = PROMPT_UT.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return ("FELÜLET (OpenUI): ha a kérés táblázatot, diagramot, összevetést, idővonalat vagy űrlapot kér, a válaszodban "
            "egy ```openui blokk rajzolja ki a kabinban. Diasorhoz, dokumentumhoz a kész blokkot a `felulet_studio` teszi "
            "képként a Studióba.\n\n" + alap)


def toldas(lap: str, szoveg: str) -> str:
    """A saját hurkú ügynök (feladat-ügynök) futáslapja: ha a feladata vagy a bemenete felületet kér (táblázat,
    diagram, összevetés…), az útmutató a lap végére kerül (a rendszerszöveg-mag változatlan); különben a lap marad."""
    if not aktiv() or not szandek(szoveg):
        return lap
    u = utmutato()
    return f"{lap}\n\n{u}" if u else lap


# ══ 3. ESZKÖZ: a blokk a Studióba ════════════════════════════════════════════════════════════════════════════════

ESZKOZ_DEF = {"type": "function", "function": {
    "name": ESZKOZ,
    "description": ("Egy ```openui blokk (diagram, táblázat, kártya, idővonal) a Kommandant Studiójába: tiszta, nagy "
                    "felbontású kép (PNG + SVG) és mellé az adatai. Diasorhoz, dokumentumhoz. Előtte gépi minőségkapu "
                    "(kirajzolódott, nincs kilógó felirat, olvasható, a diagramnak címe és egysége van); ha bukik, egyszer "
                    "javít, és ha így sem jó, a válasz megmondja, mi a baj — akkor javítsd a blokkot. A válasz `file_id`-je "
                    "és `edit_url`-je a Studio-eszközöknek (insert_image, pptx_build) megy tovább."),
    "parameters": {"type": "object", "properties": {
        "lang": {"type": "string", "description": "a blokk OpenUI Lang forrása (kerítéssel vagy anélkül)"},
        "tema": {"type": "string", "enum": ["vilagos", "sotet"], "description": "alap: vilagos (diához, dokumentumhoz)"},
        "nev": {"type": "string", "description": "fájlnév a Studióban (kiterjesztés nélkül)"},
    }, "required": ["lang"]}}}


def eszkoz_definiciok() -> list:
    return [ESZKOZ_DEF] if aktiv() else []


async def studioba(forras: str, *, tema: str = "vilagos", nev: str = "") -> dict:
    """A blokk → kép + adat → minőségkapu → a Kommandant Studiója (a meglévő `melleklet.studioba` úton). Sosem dob."""
    import asyncio
    import openui_kep
    try:
        ex = await asyncio.to_thread(openui_kep.export, forras, tema=tema)
    except Exception as e:  # noqa: BLE001
        logger.exception("openui: az export hibával állt meg")
        return {"ok": False, "hiba": f"a kép nem készült el: {type(e).__name__}: {str(e)[:200]}"}
    if not ex.get("ok"):
        return {"ok": False, "minoseg": ex.get("minoseg"), "adat": ex.get("adat"),
                "hiba": "a minőségkapu nem engedte a Studióba: " + "; ".join(ex.get("minoseg", {}).get("hibak") or [])}
    import melleklet
    alap = re.sub(r"[^\w.-]+", "_", nev or ex.get("cim") or "felulet").strip("_")[:60] or "felulet"
    png = await melleklet.studioba(ex["png"], f"{alap}.png")
    if not png:
        return {"ok": False, "minoseg": ex["minoseg"], "adat": ex["adat"],
                "hiba": "a Studio most nem érhető el (nincs bekötve vagy hibát adott) — a kép elkészült, de nem ment fel"}
    svg = await melleklet.studioba(ex["svg"].encode("utf-8"), f"{alap}.svg")
    return {"ok": True, "file_id": png.get("file_id"), "edit_url": png.get("edit_url"),
            "svg_file_id": (svg or {}).get("file_id"), "tema": tema, "meret": ex.get("meret"),
            "minoseg": ex["minoseg"], "adat": ex["adat"]}


async def hiv(args: dict) -> str:
    """A `felulet_studio` eszköz."""
    forras = str((args or {}).get("lang") or "")
    if not forras.strip():
        return json.dumps({"error": "üres a blokk: a `lang` mezőbe a ```openui blokk kell"}, ensure_ascii=False)
    tema = "sotet" if (args or {}).get("tema") == "sotet" else "vilagos"
    v = await studioba(forras, tema=tema, nev=str((args or {}).get("nev") or ""))
    if not v.get("ok"):
        return json.dumps({"error": v.get("hiba"), "minoseg": v.get("minoseg")}, ensure_ascii=False)
    return json.dumps(v, ensure_ascii=False)


# ══ 4. A GENERÁLT GOMB: esemény a kapun át ═══════════════════════════════════════════════════════════════════════

#: a generált felület gombjának köre: benne minden nem-olvasó, nem-tervezet lépés javaslat lesz
FELULET_KOR: contextvars.ContextVar[dict | None] = contextvars.ContextVar("openui_felulet_kor", default=None)
ESEMENY_ELOTAG = "[Felület · "
GOMB_MAX, UZENET_MAX, MEZO_MAX, ERTEK_MAX = 120, 2000, 30, 2000
_MEZO_NEV = re.compile(r"^[\w.\- ]{1,40}$")
_BLOKK_ID = re.compile(r"^[0-9a-f]{8}$")


def esemeny_szoveg(gomb: str, uzenet: str, urlap: dict | None = None, blokk: str = "") -> str:
    """A gombnyomás a Kommandant üzeneteként (a kabin és a modell ugyanezt látja). Az első sor a kabin jegyzet-sora: a
    blokk azonosítójával (`ou:<8 hex>`) a kabin visszaugrik a felülethez."""
    fej = f"{ESEMENY_ELOTAG}«{gomb}»" + (f" · ou:{blokk}" if blokk else "") + "]"
    sorok = [fej, uzenet.strip() or gomb]
    if urlap:
        sorok.append("Űrlap:")
        sorok += [f"- {k}: {v}" for k, v in urlap.items()]
    return "\n".join(sorok)


def esemeny_ellenoriz(body) -> tuple[dict | None, str]:
    """A kabin eseménye → (tiszta adat, hiba). Méret- és alakkorlát: a gomb szövege a modell írta, az űrlapot a
    Kommandant töltötte — mindkettő adat, korláttal."""
    if not isinstance(body, dict):
        return None, "JSON-objektum kell"
    gomb = str(body.get("gomb") or "").strip()
    uzenet = str(body.get("uzenet") or "").strip()
    if not gomb or len(gomb) > GOMB_MAX:
        return None, f"a gomb felirata 1–{GOMB_MAX} jel"
    if len(uzenet) > UZENET_MAX:
        return None, f"a gomb mondata legfeljebb {UZENET_MAX} jel"
    urlap_be = body.get("urlap") or {}
    if not isinstance(urlap_be, dict) or len(urlap_be) > MEZO_MAX:
        return None, f"az űrlap legfeljebb {MEZO_MAX} mező"
    urlap = {}
    for k, v in urlap_be.items():
        if not _MEZO_NEV.match(str(k)):
            return None, f"rossz mezőnév: {str(k)[:40]}"
        if v is None:
            continue
        s = str(v) if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)
        urlap[str(k)] = s[:ERTEK_MAX].replace("\n", " ")
    blokk = str(body.get("blokk") or "")
    return {"gomb": gomb.replace("\n", " "), "uzenet": uzenet, "urlap": urlap,
            "blokk": blokk if _BLOKK_ID.match(blokk) else "", "ugynok": str(body.get("ugynok") or "feldwebel")}, ""


async def kapu_elott(nev: str, args, ctx=None, kor: dict | None = None) -> str | None:
    """A Feldwebel `_execute_tool`-jának első lépése. A generált gomb körében (`FELULET_KOR`) minden nem-olvasó, nem-
    tervezet lépés a bizalmi kapu JAVASLATA lesz (a munkapad jóváhagyó gombja / a Kommandant „igen”-je futtatja), a
    kapu módjától függetlenül. Más körben None: minden a régi úton megy. Sosem dob (hibánál a lépés NEM fut)."""
    jel = FELULET_KOR.get()
    if not jel:
        return None
    try:
        import bizalom
        a = args if isinstance(args, dict) else {}
        o = bizalom.osztaly(nev, a)
        if o in bizalom.FUTO_OSZTALY:
            return None
        get_db = getattr(ctx, "get_db", None)
        kerdes = bizalom.kerdes_szoveg(nev, a)
        it = bizalom.Itelet(dontes="kerdez", forras="kabin:felulet", idezet=jel.get("gomb", ""), kerdes=kerdes,
                            osztaly=o, ut="felulet", muvelet=nev, cimzettek=bizalom.cimzettek(nev, a),
                            indok="a generált felület gombja indította: kifelé ható lépés csak tervezet")
        if get_db is None:
            return json.dumps({"status": "nem_futott", "ok": it.indok,
                               "teendo": "NEM futott le, és javaslat sem készült. Mondd el a Kommandantnak, mit tennél."},
                              ensure_ascii=False)
        k = bizalom.Kor(hatter=False, chat_id=str((kor or {}).get("chat_id") or ""), forras="kabin:felulet")
        it.draft_id = bizalom.javaslat(get_db, nev, a, it, k)
        return json.dumps({"status": "jovahagyasra_var", "draft_id": it.draft_id, "kerdes": kerdes, "ok": it.indok,
                           "teendo": "MÉG NEM futott le: javaslat lett a kabin munkapadján. Mondd el a Kommandantnak, "
                                     "mit javasolsz; ott hagyja jóvá. Ne írd, hogy megtörtént."}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001 — a kapu hibája sem enged át semmit
        logger.exception("openui: a gomb-kapu hibával állt meg (%s)", nev)
        return json.dumps({"error": f"a felület-kapu hibája miatt a(z) `{nev}` NEM futott le: {type(e).__name__}"},
                          ensure_ascii=False)


# ══ 5. A KABIN ÚTJAI (a ui_kabin `_vedett`-tel regisztrálja) ══════════════════════════════════════════════════

async def api_esemeny(request):
    """POST /api/ui/openui/esemeny {ugynok, gomb, uzenet, urlap, blokk} → {kor_id, szoveg}. A kör a Kommandant
    üzeneteként fut (a `ui_kabin` körgépezetén), a gomb-kapuval (`FELULET_KOR`)."""
    from starlette.responses import JSONResponse
    import ui_kabin as U
    try:
        body = await request.json()
    except ValueError:
        body = None
    adat, hiba = esemeny_ellenoriz(body)
    if adat is None:
        return JSONResponse({"hiba": hiba}, status_code=400)
    if adat["ugynok"] not in U.UGYNOKOK or adat["ugynok"] == "faber":
        return JSONResponse({"hiba": f"ennek az ablaknak nem megy felület-esemény: {adat['ugynok'][:40]}"},
                            status_code=400)
    szoveg = esemeny_szoveg(adat["gomb"], adat["uzenet"], adat["urlap"], adat["blokk"])
    kor = kor_indit(szoveg, adat["ugynok"], {"gomb": adat["gomb"], "blokk": adat["blokk"]})
    return JSONResponse({"kor_id": kor["id"], "allapot": "fut", "szoveg": szoveg})


def kor_indit(szoveg: str, ugynok: str, jel: dict) -> dict:
    """Egy kabin-kör (ugyanúgy, mint a `ui_kabin.api_chat`), a gomb-kapu jelével a kör kontextusában."""
    import asyncio
    import uuid
    import kimenet as kimenet_mod
    import ui_kabin as U
    most = U._most()
    with U._ZAR:
        for kid, kk in list(U._KOROK.items()):
            if kk.get("vege") and most - kk["vege"] > 1800:
                del U._KOROK[kid]
    kor = {"id": uuid.uuid4().hex[:16], "ugynok": ugynok, "szoveg": szoveg, "allapot": "fut",
           "kimenet": kimenet_mod.Kimenet("web"), "indult": most, "indult_iso": U._iso()}
    kor["kimenet"].kor_id = kor["id"]
    kor["kimenet"].beszelgetes = f"kabin:{ugynok}"

    async def _fut():
        FELULET_KOR.set(dict(jel))
        await U._kor_fut(kor)
    kor["task"] = asyncio.get_running_loop().create_task(_fut())
    with U._ZAR:
        U._KOROK[kor["id"]] = kor
    return kor


async def api_studio(request):
    """POST /api/ui/openui/studio {forras, tema} → a Studióba (a Kommandant „Studióba” gombja)."""
    from starlette.responses import JSONResponse
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not str(body.get("forras") or "").strip():
        return JSONResponse({"hiba": "a blokk forrása kell"}, status_code=400)
    forras = str(body["forras"])[:60000]
    v = await studioba(forras, tema="sotet" if body.get("tema") == "sotet" else "vilagos")
    if not v.get("ok"):
        return JSONResponse({"ok": False, "hiba": v.get("hiba"), "minoseg": v.get("minoseg")}, status_code=422)
    return JSONResponse({"ok": True, "edit_url": v.get("edit_url"), "file_id": v.get("file_id"),
                         "svg_file_id": v.get("svg_file_id"), "minoseg": v.get("minoseg")})


def kabin_utak() -> list[tuple[str, list[str], object]]:
    """A kabin útjai (a ui_kabin `API_UTAK`-jába, `_vedett`-tel)."""
    return [("/api/ui/openui/esemeny", ["POST"], api_esemeny), ("/api/ui/openui/studio", ["POST"], api_studio)]
