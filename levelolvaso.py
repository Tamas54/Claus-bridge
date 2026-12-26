"""A LEVÉL TELJES SZÖVEGE A GMAIL-KERESÉSBEN — 2026-12-08 (Faber #35).

MIÉRT
-----
A Feldwebel a Hír TV Láncreakció-adásának (12-09, 13–14, élő) producerleveléből csak az első témát látta
(„1. Franciaország cáfolja Kalinyingrád blokádjának…”). Az ok: a `gmail_search` a `server.capture_inbox`-ot hívja, az a
levelet teljes alakban (`format="full"`) letöltötte, de csak a Gmail ~200 jeles kivonatát (`snippet`) adta vissza. A
többi téma, a beérkezési idő és a logisztika (taxi, érkezés) a kivonaton túl volt.

HOGYAN
------
  * A `capture_inbox` új paramétere a `torzs` (karakter). Ha nem nulla, minden levél sorában a kivonat helyett a TELJES
    szöveg áll (`body`), mellette a beérkezés pontos ideje (`erkezett_utc`, a Gmail `internalDate`-jéből). A szöveg
    ugyanazzal a kinyerővel jön, mint a Gmail-értesítésé (`server._gmail_torzs_szoveg`: text/plain, különben a HTML
    szövege, végül a kivonat). Alapból 0: a web-Claus és a többi hívó a régi választ kapja.
  * Levelenként legfeljebb `TORZS_MAX_KAR` karakter (mint a Nachtschicht `gmail_level`-jénél). Ha a levél hosszabb, a
    vágás kimondva (`body_hossz`, `body_levagva`); néma csonkolás nincs.
  * Sok levél együtt nagy lehet: a hurok kivonatolója (`kivonat.py`, 4000 karakter fölött) a feladathoz sűríti, és a
    teljes szöveg lapozható (`eredmeny_lapoz`). Ezért itt nincs külön összplafon.
  * A levélszöveg személyes adat (AGENTS.md: „Kínai modell: külön memória”). Ha a keresés levelet hozott (`tartalom`),
    a Feldwebel köre innentől csak Claude-dal megy, SiliconFlow-tartalék nélkül, mint a tudásbázis-találatnál.

MIT AD
------
`torzs_mezok(szoveg, max_kar, internal_date)`: a levél sorába kerülő mezők. `tartalom(nev, eredmeny)`: a kör védett-e
(a `gmail_search` levelet hozott). Egyik sem dob.

EGY LEVÉL EGÉSZBEN (12-08 este, a Kommandant: „akkor kell a levelet olvasni tudni, ha tényleg érdekes — annak ítéli,
vagy jelzem”). A Faber #35 után is csonka maradt a producerlevél: 17 606 karakter, a kereső és a `gmail_level` is
8000-nél vágott — az utóbbi szó nélkül. Ezért a felkészítő anyag nem készült el. Most:
  * a keresés (`gmail_search`) marad átfutásnak, levelenként `TORZS_MAX_KAR`; a vágott levél sora megmondja, hogyan
    jön egészben (`teljes_szoveg`: a `message_id`-vel);
  * EGY levél (`capture_inbox(message_id=…)`, a Feldwebel `gmail_search(message_id=…)`-ja, az ügynökök `gmail_level`-je)
    a TELJES szövegét adja, `LAP_KAR`-os lapokban: `body_hossz`, és ha van még, `kovetkezo_tol` — néma vágás nincs.
`lap(szoveg, tol, lap_kar)`: egy lap mezői. Nem dob.

NÉMA KIVONAT SEHOL (12-12, Faber #44). Ugyanarról a producerlevélről (1a256e698550fabe) újra az jött: „a gmail_search
csak ~300 karakteres snippetet ad”. A #35 óta a Feldwebel keresése a törzset hozza, de három út még szó nélkül a
kivonatot adta:
  * ha a levélből nem jött ki szöveg (nincs text/plain vagy HTML rész), a `body` helyén a Gmail kivonata állt,
    jelölés nélkül — a hívó azt hitte, ez a levél;
  * a `capture_inbox` alapmódja (`torzs=0`: a web-Claus és a régi hívók) a kivonatot adta, és nem mondta, hogy a
    levél hosszabb, sem azt, hogyan jön egészben;
  * a `gmail_search` sémája nem mondta, hogy a `message_id` EGY levelet egészben hoz — a hívó ezért kért külön
    „gmail_read”-et.
Most a szöveget egy kinyerő adja (`kinyer`: text/plain; ha csak HTML van, annak szövege; végül a kivonat), és
megmondja a forrását. A sorban a `body_levagva` mondja ki, ha a szöveg csak kivonat; kivonatos keresésnél a
`snippet_levagva` és a `body_hossz` mondja meg, mekkora a levél. A szál idézett részei (válasz alatti „On … wrote:”,
Outlook „From: … Sent: …”, „>” sorok, HTML-ben gmail_quote / blockquote / divRplyFwdMsg) kérésre kimaradnak
(`idezet_nelkul`). Ez is kimondva (`idezet_levagva`), és alapból ki van kapcsolva: alapból a teljes levél jön.
A Feldwebel `gmail_search`-sémája a `message_id`-t írja le („egy levél egészben”), tokensemlegesen: a tipikus kör
plafonja (`tests/test_karcsu.py`) előtte ~1 token tartalékot hagyott. Az `idezet_nelkul` ezért nem a sémában van:
EGY levél válasza mondja meg (`idezet`), ha a levélben idézett előzmény van, és hogyan marad ki.
`kinyer`, `idezet_levag`, `html_idezet_levag`, `forras_mezok`, `kivonat_mezok`: egyik sem dob.
"""
from __future__ import annotations

import html as _html
import json
import logging
import re
from datetime import datetime, timezone
from typing import Callable

logger = logging.getLogger("levelolvaso")

#: A Feldwebel levélkereső eszköze (feldwebel/responder.py `_execute_tool`).
ESZKOZ = "gmail_search"
#: A KERESÉSBEN egy levél szövegéből legfeljebb ennyi karakter megy (átfutás; egészben: `lap`).
TORZS_MAX_KAR = 8_000
#: EGY levél egészben: ennyi karakteres lapokban (egy 17 606 karakteres producerlevél egy lapon elfér).
LAP_KAR = 30_000

#: A szöveg forrása (a `kinyer` adja): a text/plain rész, a HTML szövege, vagy ha egyik sincs, a Gmail kivonata.
FORRAS_SIMA, FORRAS_HTML, FORRAS_KIVONAT = "text/plain", "html", "kivonat"
#: A kinyert szöveg HTML-e (a Gmail-értesítés régi próbája, változatlanul).
_HTML_JEL = re.compile(r"<(?:html|head|body|div|p|br|table|span|a)\b", re.IGNORECASE)
#: A kivonat és a levél hossza ennyi karakterig „ugyanaz” (a Gmail a kivonatban a szóközöket összevonja).
KIVONAT_TURES = 5

#: A válasz alatti idézett előzmény kezdete egy sorban (Gmail angolul és magyarul, Outlook, Apple, Thunderbird).
_IDEZET_FEJ = re.compile(
    r"^\s*(?:On\b.{0,250}\bwrote:"                        # Gmail / Apple: „On Tue, Dec 8, 2026 … <x@y> wrote:”
    r"|.{0,250}\bezt írta\b.{0,80}:"                      # Gmail magyarul: „Név <x@y> ezt írta (időpont: …):”
    r"|-{2,}\s*(?:Original Message|Eredeti üzenet|Ursprüngliche Nachricht)\s*-{2,}"
    r"|_{10,})\s*$", re.IGNORECASE)
#: Outlook-fejléc: „From:” / „Feladó:” sor, és utána négy soron belül „Sent:” / „Elküldve:” / „Date:”.
_OUTLOOK_FELADO = re.compile(r"^\s*\*?(?:From|Feladó|Von|De)\s*:\*?\s*\S", re.IGNORECASE)
_OUTLOOK_KULDVE = re.compile(r"^\s*\*?(?:Sent|Elküldve|Küldve|Gesendet|Date|Dátum|Envoyé)\s*:", re.IGNORECASE)
#: HTML-ben az idézett előzmény tárolója (Gmail, Outlook, Thunderbird, általános blockquote).
_HTML_IDEZET = re.compile(
    r"<div\b[^>]*\bclass=[\"']?[^\"'>]*\bgmail_quote"
    r"|<div\b[^>]*\bid=[\"']?(?:divRplyFwdMsg|appendonsend|mail-editor-reference-message-container)"
    r"|<div\b[^>]*\bclass=[\"']?[^\"'>]*\bmoz-cite-prefix"
    r"|<blockquote\b", re.IGNORECASE)


def _teljes_szoveg_ut(message_id: str) -> str:
    return (f"ha ez a levél számít a feladathoz: egészben a message_id=\"{message_id}\" "
            f"paraméterrel (gmail_search / gmail_level / capture_inbox)")


def idezet_levag(szoveg: str) -> tuple[str, int]:
    """A sima szöveg a szál idézett része nélkül: az első idézet-fejléctől („On … wrote:”, „… ezt írta:”, Outlook
    „From: … Sent:”, „-----Original Message-----”) a végéig kimarad, és a „>”-rel kezdődő sorok is. → (szöveg, a
    kimaradt karakterek száma). Ha semmi nem maradna (a levél maga csak idézet), a teljes szöveg jön, 0-val. Nem dob."""
    eredeti = str(szoveg or "")
    sorok = eredeti.split("\n")
    vege = len(sorok)
    for i, s in enumerate(sorok):
        ket_sor = s + " " + (sorok[i + 1] if i + 1 < len(sorok) else "")   # a Gmail a „wrote:”-ot néha átviszi
        if _IDEZET_FEJ.match(s) or (s.strip().startswith("On ") and _IDEZET_FEJ.match(ket_sor)):
            vege = i
            break
        if _OUTLOOK_FELADO.match(s) and any(_OUTLOOK_KULDVE.match(t) for t in sorok[i + 1:i + 5]):
            vege = i
            break
    maradt = "\n".join(s for s in sorok[:vege] if not s.lstrip().startswith(">")).strip()
    if not maradt:
        return eredeti, 0
    return maradt, max(0, len(eredeti.strip()) - len(maradt))


def html_idezet_levag(html: str) -> str:
    """A HTML a szál idézett tárolója nélkül (az első `gmail_quote` / `blockquote` / Outlook-válaszfej előtt vágva).
    Ha nincs ilyen, változatlan. Nem dob."""
    html = str(html or "")
    m = _HTML_IDEZET.search(html)
    return html[:m.start()] if m else html


def _alap_tisztito(html: str) -> str:
    """Tartalék HTML → szöveg (ha a hívó nem adott tisztítót): címkék ki, entitások vissza, szóközök össze."""
    szoveg = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", szoveg))).strip()


def kinyer(payload: dict, snippet: str = "", html_tisztito: Callable[[str], str] | None = None,
           idezet_nelkul: bool = False) -> dict:
    """A levél szövege és a forrása: `{"szoveg", "forras", "idezet_levagva"}`. A forrás `FORRAS_SIMA` (text/plain),
    `FORRAS_HTML` (csak HTML volt, a szövege jön; a tisztító a hívóé, alapból `_alap_tisztito`) vagy `FORRAS_KIVONAT`
    (semmi nem jött ki: a Gmail kivonata, ezt a sor kimondja). `idezet_nelkul`: a szál idézett része kimarad (a
    kimaradt karakterek száma az `idezet_levagva`). Sosem dob."""
    tisztito = html_tisztito or _alap_tisztito
    nyers = ""
    try:
        from plugins.draft_reply import _extract_plain_text   # ugyanaz, mint a Nachtschichté (nachtschicht._level_szoveg)
        nyers = _extract_plain_text(payload or {}) or ""
    except Exception as e:  # noqa: BLE001 — a kinyerés hibája ne vigye el a választ: a kivonat megy, kimondva
        logger.warning("levelolvaso: a levél szövege nem nyerhető ki (%s) — a kivonat megy, jelölve", e)
    forras, levagva, idezet = FORRAS_SIMA, 0, 0
    try:
        if nyers and _HTML_JEL.search(nyers):
            forras = FORRAS_HTML
            teljes = tisztito(nyers).strip()
            if _HTML_IDEZET.search(nyers):
                vagott = tisztito(html_idezet_levag(nyers)).strip()
                if vagott and len(vagott) < len(teljes):
                    idezet = len(teljes) - len(vagott)
                    if idezet_nelkul:
                        teljes, levagva = vagott, idezet
            nyers = teljes
        elif nyers:
            vagott, idezet = idezet_levag(nyers)
            if idezet_nelkul and idezet:
                nyers, levagva = vagott, idezet
    except Exception as e:  # noqa: BLE001
        logger.warning("levelolvaso: a HTML / idézet feldolgozása nem ment (%s) — a nyers szöveg megy", e)
        levagva = idezet = 0
    szoveg = str(nyers or "").strip()
    if not szoveg:
        return {"szoveg": _html.unescape(snippet or ""), "forras": FORRAS_KIVONAT, "idezet_levagva": 0,
                "idezet_hossz": 0}
    return {"szoveg": szoveg, "forras": forras, "idezet_levagva": levagva, "idezet_hossz": idezet}


def forras_mezok(kinyert: dict, egy: bool = False) -> dict:
    """A sor jelzései a szöveg forrásáról: ha csak a kivonat jött (`body_forras` + `body_levagva`, kimondva), ha HTML
    volt a forrás (`body_forras`), és ha az idézett rész kimaradt (`idezet_levagva`). EGY levélnél (`egy`) azt is,
    hogy a szál idézett előzménye benne van, és hogyan marad ki (`idezet`): a Feldwebel sémájában ez nincs (a tipikus
    kör plafonja), a válasz mondja meg, ha számít. Sosem dob."""
    k = kinyert if isinstance(kinyert, dict) else {}
    mezok: dict = {}
    if k.get("forras") == FORRAS_KIVONAT:
        mezok["body_forras"] = FORRAS_KIVONAT
        mezok["body_levagva"] = ("a levél szövege nem volt kinyerhető (nincs text/plain vagy HTML rész): ez csak a "
                                 "Gmail ~200 jeles kivonata; ha csatolmánya van, read_gmail_attachment")
    elif k.get("forras") == FORRAS_HTML:
        mezok["body_forras"] = FORRAS_HTML
    try:
        n = int(k.get("idezet_levagva") or 0)
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        mezok["idezet_levagva"] = (f"a szál idézett része ({n} karakter) kimaradt; egészben: idezet_nelkul nélkül")
    elif egy:
        try:
            h = int(k.get("idezet_hossz") or 0)
        except (TypeError, ValueError):
            h = 0
        if h > 0:
            mezok["idezet"] = f"a levélben a szál idézett előzménye is benne van ({h} karakter); nélküle: idezet_nelkul=true"
    return mezok


def kivonat_mezok(snippet: str, kinyert: dict, message_id: str = "") -> dict:
    """Kivonatos keresésnél (`torzs=0`) a sor jelzése: ha a levél hosszabb a Gmail kivonatánál, `snippet_levagva`
    (kimondva), `body_hossz` és `teljes_szoveg` (hogyan jön egészben). Ha a szöveg nem nyerhető ki, azt mondja ki.
    Ha a kivonat a teljes levél, üres. Sosem dob."""
    k = kinyert if isinstance(kinyert, dict) else {}
    if k.get("forras") == FORRAS_KIVONAT:
        return {"snippet_levagva": "a levél szövege nem volt kinyerhető: ez csak a Gmail kivonata"}
    szoveg = str(k.get("szoveg") or "")
    kiv_hossz = len(" ".join(_html.unescape(str(snippet or "")).split()))
    if len(" ".join(szoveg.split())) <= kiv_hossz + KIVONAT_TURES:
        return {}
    mezok = {"body_hossz": len(szoveg),
             "snippet_levagva": f"ez a Gmail kivonata ({kiv_hossz} jel), a levél {len(szoveg)} karakter"}
    if message_id:
        mezok["teljes_szoveg"] = _teljes_szoveg_ut(message_id)
    return mezok


def erkezett_utc(internal_date) -> str | None:
    """A Gmail `internalDate`-je (ezredmásodperc, szövegként) → „2026-12-08 18:24 UTC”; értelmezhetetlenül None."""
    try:
        ms = int(internal_date)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def torzs_mezok(szoveg: str, max_kar: int = TORZS_MAX_KAR, internal_date=None, message_id: str = "") -> dict:
    """A levél sorának szöveg-mezői: `body` (legfeljebb `max_kar`), vágásnál `body_hossz` + `body_levagva` (és ha az
    azonosító megvan, `teljes_szoveg`: hogyan jön egészben), és ha a Gmail megadta, `erkezett_utc`. Sosem dob."""
    szoveg = str(szoveg or "").strip()
    try:
        max_kar = max(1, int(max_kar))
    except (TypeError, ValueError):
        max_kar = TORZS_MAX_KAR
    mezok: dict = {"body": szoveg[:max_kar]}
    if len(szoveg) > max_kar:
        mezok["body_hossz"] = len(szoveg)
        mezok["body_levagva"] = f"a levél {len(szoveg)} karakter, itt az első {max_kar}"
        if message_id:
            mezok["teljes_szoveg"] = _teljes_szoveg_ut(message_id)
    erk = erkezett_utc(internal_date)
    if erk:
        mezok["erkezett_utc"] = erk
    return mezok


def lap(szoveg: str, tol=0, lap_kar: int | None = None) -> dict:
    """EGY levél szövegének egy lapja: `body` (a `tol`-tól legfeljebb `lap_kar` karakter), `body_hossz`, és ha van még,
    `kovetkezo_tol` + `body_folytatas` (kimondva, hányadik karakterig ment). Sosem dob."""
    szoveg = str(szoveg or "")
    try:
        tol = max(0, int(tol or 0))
    except (TypeError, ValueError):
        tol = 0
    try:
        lap_kar = max(1, int(LAP_KAR if lap_kar is None else lap_kar))
    except (TypeError, ValueError):
        lap_kar = LAP_KAR
    vege = min(len(szoveg), tol + lap_kar)
    mezok: dict = {"body": szoveg[tol:vege], "body_hossz": len(szoveg)}
    if tol:
        mezok["body_tol"] = tol
    if vege < len(szoveg):
        mezok["kovetkezo_tol"] = vege
        mezok["body_folytatas"] = (f"a levél {len(szoveg)} karakter, ez a {tol + 1}–{vege}. karakter; a folytatás: "
                                   f"tol={vege}")
    return mezok


def tartalom(nev: str, eredmeny) -> bool:
    """A `gmail_search` levelet, vagy (12-26) a `read_gmail_attachment` tartalmat hozott-e — ettől a kör védett (csak
    Claude-dal megy tovább). Sosem dob."""
    if nev == "read_gmail_attachment" and isinstance(eredmeny, str) and '"content"' in eredmeny:
        return True
    if nev != ESZKOZ or not isinstance(eredmeny, str) or '"messages"' not in eredmeny:
        return False
    try:
        d = json.loads(eredmeny)
    except (TypeError, ValueError):
        return False
    return isinstance(d, dict) and any(isinstance(m, dict) for m in (d.get("messages") or []))
