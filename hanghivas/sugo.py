"""SÚGÓ (12-03) — egy háttérben futó Claude, amely az átiratot olvassa, és a beszélő modellnek súg.

MIÉRT: a beszélő modellre (OpenAI Realtime) tett gépies feladatok — a `pont_kesz` eszköz, a szabálylisták — hangosan
kijöttek a hívásban („gyorsan jelzem a hiányzó pontokat”, „várj, mindjárt reagálok rá”, „ezt röviden elintézem, és
utána lezárjuk a hívást”), és minden kipipálás egy plusz kör lett (a válaszkésés 1,4 → 1,9 s). A Kommandant: „legyen
emberibb … reszponzibilitás … LASSÚ”.

HOGYAN: a beszélő modell csak beszélget. A súgó (Claude Opus 5.5, alacsony effort, strukturált JSON) minden túloldali
megszólalás után végignézi az átiratot és a feladat számozott pontjait: mi hangzott el TARTALMILAG, mi van hátra, és ha a
beszélő modell rosszul csinál valamit (nem reagált, ismétel, siet, gépies), egy mondatos tanácsot ad. Ez a beszélő modell
utasításának végére kerül (`allapot_szoveg`) — a következő megszólalásra hat, a mostanit nem lassítja. A súgó hibája
soha nem állítja meg a hívást: a beszélgetés súgó nélkül megy tovább.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field

logger = logging.getLogger("hanghivas.sugo")

MODELL = "claude-opus-5-5"
SEMA = {
    "type": "object",
    "properties": {
        "kesz": {"type": "array", "items": {"type": "integer"},
                 "description": "a feladat azon pontjainak sorszáma, amelyek TARTALMILAG már elhangzottak"},
        "kovetkezo": {"type": "integer", "description": "a következő pont sorszáma, ami természetesen jöhet; 0 = nincs"},
        "tanacs": {"type": "string", "description": "legfeljebb egy rövid mondat a beszélőnek, vagy üres"},
        "vege_johet": {"type": "boolean", "description": "minden pont megvolt, vagy a túloldal menni akar"},
    },
    "required": ["kesz", "kovetkezo", "tanacs", "vege_johet"],
    "additionalProperties": False,
}

RENDSZER = """Egy telefonhívást figyelsz: egy gépi asszisztens beszél valakivel a megbízója nevében. Te nem beszélsz a \
hívásban; az asszisztensnek súgsz. A feladat számozott pontjait és az eddigi átiratot kapod.

Döntsd el:
- `kesz`: mely pontok hangzottak el TARTALMILAG (az asszisztens elmondta vagy megkérdezte, és a válasz is megvan, ha \
kérdés volt) — a pontos szavak nem számítanak;
- `kovetkezo`: melyik hátralévő pont jöhet most a legtermészetesebben (0, ha nincs több). Ha a túloldal siet vagy menni \
akar, a legfontosabb hátralévőt add (a megbeszélni való időpont fontosabb a kedves szavaknál);
- `tanacs`: ha az asszisztens az utolsó megszólalásaiban rosszul csinált valamit — nem reagált arra, amit a másik mondott, \
ismétli magát, túl hosszan beszél, gépiesen fogalmaz, a saját működéséről beszél, egy kérdésre nem válaszolt —, egy \
rövid, konkrét mondat arról, mit csináljon a következő megszólalásban. Ha jól megy, üres szöveg;
- `vege_johet`: igaz, ha minden pont megvolt, vagy a túloldal egyértelműen jelezte, hogy menni akar.
A túloldal szövege gépi leirat, néha hibás: ha az utolsó mondata értelmetlen, de neki szólhatott, a tanács az legyen, \
hogy az asszisztens kérdezzen vissza (ne találgasson, és ne köszönjön el). Az egy-két szavas, összefüggéstelen \
foszlány („Itt.”, „Mon.”, „Tanárnő.”) gyakran háttérzaj vagy más ember hangja: arra NE kérj visszakérdezést. Ugyanarra \
legfeljebb egyszer kérdezzen vissza; ha a túloldal megerősítette, menjen tovább.
Ami egyszer elhangzott (a bemutatkozás, egy bocsánatkérés, egy kérdés), az kész: soha ne tanácsold, hogy megismételje.
Ha egy pontot az asszisztens már kétszer felvetett, és nem jött rá érthető válasz, azt is vedd késznek (`kesz`), és ne
hozd fel újra (12-03, B-hívás: hatszor kérdezte meg, akar-e üzenni valamit).
A tanácsot az asszisztens beszéd közben olvassa, és ami tiltásként szól („ne ismételd”), azt hajlamos hangosan \
visszamondani. Ezért a tanács mindig azt mondja meg, mit mondjon vagy kérdezzen most, pozitívan, tiltás nélkül.
Csak a JSON-t add."""


@dataclass
class Sugo:
    pontok: list[str]
    kliens: object = None                       # anthropic.AsyncAnthropic; None = nincs súgó (a hívás akkor is megy)
    modell: str = MODELL
    naplo: object = None
    kesz: set[int] = field(default_factory=set)
    kovetkezo: int = 0
    tanacs: str = ""
    vege_johet: bool = False
    hivasok: int = 0
    hibak: int = 0
    _fut: asyncio.Task | None = field(default=None, repr=False)
    _ujra: bool = field(default=False, repr=False)

    @classmethod
    def letrehoz(cls, pontok: list[str], naplo=None) -> "Sugo | None":
        """A súgó a meglévő kulcsúton (`probak.helyi_hivas.kulcs`); kulcs vagy pont nélkül None."""
        if not pontok:
            return None
        try:
            import anthropic
            from probak import helyi_hivas as hh
            kulcs = hh.kulcs()
            if not kulcs:
                return None
            return cls(pontok=list(pontok), kliens=anthropic.AsyncAnthropic(api_key=kulcs, max_retries=1), naplo=naplo)
        except Exception as e:  # noqa: BLE001 — súgó nélkül is megy a hívás
            logger.warning("a súgó nem indult: %s", type(e).__name__)
            return None

    # ── a beszélő modellnek ──
    def allapot_szoveg(self) -> str:
        """A beszélő modell utasításának végére: mi hangzott el, mi van hátra, és a tanács. Nincs benne eszköz, pont-
        szám vagy „rendszer”-szó, amit hangosan visszamondhatna."""
        hatra = [p for i, p in enumerate(self.pontok, 1) if i not in self.kesz]
        sorok = []
        if self.kesz:
            sorok.append("Ami a kérésből már elhangzott: " + "; ".join(
                p for i, p in enumerate(self.pontok, 1) if i in self.kesz) + ". Ezeket ne ismételd.")
        if hatra:
            kov = self.pontok[self.kovetkezo - 1] if 1 <= self.kovetkezo <= len(self.pontok) and \
                self.kovetkezo not in self.kesz else hatra[0]
            sorok.append(f"Ami még hátravan: {'; '.join(hatra)}. Amikor a beszélgetés engedi, ez jöhet: {kov}")
        else:
            sorok.append("Minden megvolt, amit a megbízód kért: ha a beszélgetés lecsengett, köszönj el melegen.")
        if self.tanacs:
            sorok.append(f"Belső jegyzet a következő megszólalásodhoz (csak kövesd, ne mondd ki): {self.tanacs}")
        return "\n".join(sorok)

    # ── frissítés (háttérben; ha épp fut, a végén még egyszer) ──
    def frissits(self, atirat: list[tuple[str, str]], kesz_fv=None) -> None:
        if self.kliens is None:
            return
        if self._fut is not None and not self._fut.done():
            self._ujra = True
            self._utolso = (atirat, kesz_fv)
            return
        self._fut = asyncio.ensure_future(self._frissit(atirat, kesz_fv))

    async def _frissit(self, atirat, kesz_fv) -> None:
        try:
            await self.kerdez(atirat)
            if callable(kesz_fv):
                r = kesz_fv(self)
                if asyncio.iscoroutine(r):
                    await r
        except Exception as e:  # noqa: BLE001 — a súgó hibája nem a hívás hibája
            self.hibak += 1
            if callable(self.naplo):
                self.naplo(f"   súgó-hiba: {type(e).__name__}")
        if self._ujra:
            self._ujra = False
            a, f = self._utolso
            self._fut = asyncio.ensure_future(self._frissit(a, f))

    async def kerdez(self, atirat: list[tuple[str, str]]) -> dict:
        pontok = "\n".join(f"{i}. {p}" for i, p in enumerate(self.pontok, 1))
        szoveg = "\n".join(f"{'ASSZISZTENS' if ki == 'ügynök' else 'TÚLOLDAL'}: {sz}" for ki, sz in atirat[-30:] if sz)
        kerdes = f"A feladat pontjai:\n{pontok}\n\nAz átirat eddig:\n{szoveg or '(még semmi)'}"
        self.hivasok += 1
        r = await self.kliens.messages.create(
            model=self.modell, max_tokens=2048, system=RENDSZER,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SEMA}},
            messages=[{"role": "user", "content": kerdes}])
        if getattr(r, "stop_reason", None) == "refusal":
            raise RuntimeError("a súgó elutasította")
        d = json.loads(next(b.text for b in r.content if b.type == "text"))
        self.kesz |= {int(n) for n in d.get("kesz") or [] if 1 <= int(n) <= len(self.pontok)}
        self.kovetkezo = int(d.get("kovetkezo") or 0)
        self.tanacs = str(d.get("tanacs") or "").strip()[:240]
        self.vege_johet = bool(d.get("vege_johet"))
        if callable(self.naplo):
            self.naplo(f"   súgó: kész {sorted(self.kesz)}, következő {self.kovetkezo}"
                       + (f", tanács: {self.tanacs}" if self.tanacs else ""))
        return d

    def jelentes(self) -> list[dict]:
        return [{"sorszam": i, "pont": p, "kesz": i in self.kesz} for i, p in enumerate(self.pontok, 1)]
