"""VISSZADOBÁS-ŐR (2026-11-30) — a kész válasz nem dobhatja vissza a feladatot a Kommandantnak. LLM nélkül.

A Kommandant (11-30, Telegram): „ha én valamit kérek, akkor azt ÉN KÉRTEM, felőlem az atyaúristen és a pityi palkó is
végrehajthatja, engem nem érdekel hogyan, de legyen végrehajtva.” Korábban: „Én nem fogok senki mást se megkérdezni,
nektek az a feladatotok, hogy végrehajtsátok a feladatot, amit kértem.”

AMI AZNAP ELROMLOTT (mind éles válasz volt):
  * Leutnant 09:34: „Te zárod le vagy írod át a kabinban. Ez a legegyszerűbb.”
  * Leutnant 10:56: „… valószínűleg Faber csinálta … Ezt kérdezd meg tőle.”
  * Feldwebel 11:22: „Ehhez két dolog kell tőled: 1. Másold be az üzenetet…”

HOGYAN: a `responder` körében a kész válasz mondatait SZŰK mintalista nézi (`MINTAK`). Ha a válasz visszadob, a kör
EGYSZER újrafut a `JEGYZET` rendszer-jegyzettel (a nyomban jel: `visszadobas`). A kérdő mondat nem visszadobás (a
legfeljebb 3 pontos tisztázó kérdés: „melyik X-re gondolsz?”), és az idézet („…”) sem — az lehet a Kommandant szava.
A „kell tőled” csak akkor visszadobás, ha utána nem csupa kérdés jön (a „két dolog kell tőled: 1. Melyik…? 2. Mikor?”
tisztázás; a „… kell tőled: 1. Másold be…” munka-visszadobás).
"""
from __future__ import annotations

import re
import unicodedata

#: (név, minta) — a minták a kisbetűs, ékezet nélküli mondaton futnak
MINTAK: tuple[tuple[str, re.Pattern], ...] = tuple((n, re.compile(m)) for n, m in (
    # „Ezt kérdezd meg tőle.”, „kérdezd meg a Fabert” — de „kérdezd meg tőlem” nem (az nem máshoz küld)
    ("kerdezd_meg", r"\bkerdezd\s+meg\b(?!\s+tolem)"),
    # „kérd tőle”, „kérd el tőle”, „kérd meg a Fabert, hogy…”
    ("kerd_tole", r"\bkerd\s+(el\s+|meg\s+)?tole\b|\bkerd\s+meg\s+(a|az|ot|oket)\b"),
    # „fordulj a Faberhez”, „szólj a Fabernek”
    ("fordulj", r"\bfordulj\s+(a|az|hozza|ahhoz)\b|\bszolj\s+(a|az)\s+\w+(nak|nek)\b"),
    # „Te zárod le vagy írod át a kabinban.”
    # (a „te írod alá” — az aláírás a Kommandanté — nem ilyen)
    ("te_csinalod", r"\bte\s+(zarod\s+le|irod\s+at|torlod|modositod|allitod\s+(at|be)|csinalod\s+meg|intezed)\b"),
    # „zárd le / írd át a kabinban”, „a kabinban írd át” (a jóváhagyás — „hagyd jóvá a kabinban” — NEM ilyen)
    ("kabinban", r"\b(zard\s+le|ird\s+at|torold|modositsd|allitsd\s+at|csinald\s+meg|nevezd\s+at)\b[^\n]{0,60}"
                 r"\bkabin|\bkabin\w*\b[^\n]{0,60}\b(zard\s+le|ird\s+at|torold|modositsd|allitsd\s+at|csinald\s+meg|"
                 r"nevezd\s+at)\b"),
    # „csináld meg te”, „te csináld meg”
    ("csinald_te", r"\bcsinald\s+meg\s+(te|magad)\b|\bte\s+csinald\s+meg\b"),
    # „Másold be az üzenetet”, „illeszd be ide”
    ("masold_be", r"\b(masold|illeszd)\s+(be|ide)\b"),
))
#: „Ehhez két dolog kell tőled:” — a folytatástól függ (lásd `_kell_toled`)
KELL_TOLED = re.compile(r"\bkell\s+toled\b|\btoled\s+kell\b")

#: az idézet (a Kommandant szava, egy üzenet szövege) nem a válasz saját mondata
_IDEZET = re.compile(r"„[^”\n]{0,400}”|“[^”\n]{0,400}”|\"[^\"\n]{0,400}\"|»[^«\n]{0,400}«|`[^`\n]{0,200}`")
#: mondathatár: írásjel + szóköz, vagy sorvég (a felsorolás minden sora külön mondat)
_MONDAT = re.compile(r"(?<=[.!?:;])\s+|\n+")

JEGYZET = ("RENDSZER-JEGYZET (a Bridge kódja, nem a Kommandant szava): a válaszod visszadobta a feladatot a "
           "Kommandantnak ({minta}). A Kommandant nem kérdez meg mást, és nem csinálja meg maga. Hajtsd végre most: "
           "töltsd be a hiányzó eszközt (`eszkoztar`), keress a Bridge forrásában (`forraskod`) és az előzményben; ha "
           "nincs eszközöd, add át annak, akinek van (`faber` kívánság, `ai_task`, másik ügynök), és mondd meg, ki "
           "csinálja. Kérdezni csak egy döntő hiányzó tényről szabad: legfeljebb 3 számozott kérdés. Kifelé ható "
           "lépést (e-mail, üzenet, publikálás, fizetés) ettől még csak a Kommandant igenjével indíts: arra a "
           "megerősítés-kérés nem visszadobás. Írd meg az új, teljes választ.")


def ekezet_nelkul(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _mondatok(szoveg: str) -> list[str]:
    s = _IDEZET.sub(" ", str(szoveg or ""))
    return [m.strip() for m in _MONDAT.split(s) if m and m.strip()]


def _kerdes(mondat: str) -> bool:
    return mondat.rstrip(" )*_»”\"").endswith("?")


def _kell_toled(mondatok: list[str], i: int) -> bool:
    """A „kell tőled” visszadobás, hacsak utána csupa kérdés nem jön (a tisztázás). Ha maga a mondat kérdés, nem az."""
    if _kerdes(mondatok[i]):
        return False
    utana = [m for m in mondatok[i + 1:i + 5] if re.sub(r"^[\s\d.)*•-]+", "", m)]
    return not utana or not all(_kerdes(m) for m in utana)


#: ÜRES VISSZAKÉRDEZÉS (12-06, háromszor egymás után, a Kommandant: „na jó, ezt még egyszer nem írom be. Intézd.”):
#: „Az ügynök-, vita-… eszközök betöltődtek. Mit intézzek?” — a modell a betöltést vette feladatnak, a Kommandant
#: mondatát nem. A válasz csak a betöltést jelenti, és általános „mit tegyek” kérdéssel zár: ez nem tisztázás (az egy
#: konkrét hiányra kérdez), hanem visszadobás.
_BETOLTES = re.compile(r"\b(betoltod(tek|ott)|betoltve|betoltottem|elerhetoek?\s+(az\s+)?eszkoz)")
_ALTALANOS_KERDES = re.compile(r"\bmit\s+(intezzek|csinaljak|tegyek|kell\s+(tennem|intezni|csinalni|kuldeni)|"
                               r"szeretnel|kersz)\b|\bmiben\s+segithetek\b|\bmit\s+kell\s+kuldeni\b")


def ures_visszakerdezes(szoveg: str) -> bool:
    """A válasz csak az eszközök betöltését jelenti, és általánosan visszakérdez („Mit intézzek?”)."""
    t = ekezet_nelkul(szoveg)
    return bool(_BETOLTES.search(t) and _ALTALANOS_KERDES.search(t))


def visszadob(szoveg: str) -> str | None:
    """A válasz visszadobja-e a feladatot a Kommandantnak → az első illeszkedő minta neve, vagy None."""
    if ures_visszakerdezes(szoveg):
        return "ures_visszakerdezes"
    mondatok = _mondatok(szoveg)
    for i, m in enumerate(mondatok):
        if _kerdes(m):
            continue
        t = ekezet_nelkul(m)
        for nev, minta in MINTAK:
            if minta.search(t):
                return nev
        if KELL_TOLED.search(t) and _kell_toled(mondatok, i):
            return "kell_toled"
    return None


def jegyzet(minta: str) -> str:
    return JEGYZET.format(minta=minta)
