"""A meglévő hangügynök a hívásra kötve (VoiceAgentCore-adapter).

NEM új beszédszolgáltatás: a telefonos ügyintéző próbájának élő útja megy tovább (`probak/elo_hivas_realtime.py`,
11-30): OpenAI Realtime (`gpt-realtime-2.1`), beszédből beszéd, a beszéd végét és a közbevágást a SZERVER érzékeli
(`server_vad`, `interrupt_response`), közbevágáskor az ügynök azonnal elhallgat, és a szerver megtudja, mennyi hangzott el
(`conversation.item.truncate`). Ehhez a hívás egy forrást és egy kimenetet ad (`hanghivas.hang`: a tunnel csöve), és egy
CÉLT (`Cel`) a megbízás helyett.

A CÉL a Kommandant felhatalmazása erre az egy hívásra: mit intézzen, kinek a nevében, kivel, milyen nyelven, mit mondhat
ki róla, véglegesíthet-e. Engedély nélkül nincs cél (`NincsEngedely`). A nyitómondat a kódból jön, szó szerint: kimondja,
hogy gépi asszisztens beszél, és kinek a megbízásából; rögzítést csak akkor említ, ha az átirat tényleg megmarad.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

import megbizas as mb
from hanghivas.allapot import NincsEngedely
from probak import elo_hivas_realtime as er

NYELVEK = ("hu", "en")


@dataclass
class Cel:
    feladat: str                                # mit intézzen, a Kommandant szavaival
    megbizo: str                                # kinek a nevében (a nyitómondatba)
    engedely: str                               # honnan a felhatalmazás (ki, mikor, milyen csatornán) — kötelező
    partner: str = ""                           # kivel beszél (név), a modell tudja, kit hívott
    nyelv: str = "hu"
    kiadhato: tuple[str, ...] = ("nev",)        # mely adatfajták mondhatók ki a megbízóról (`megbizas.ADATFAJTAK`)
    veglegesithet: bool = False                 # megállapodhat-e véglegesen; alapból csak javaslatot egyeztet
    atirat_megorzes: bool = False               # megmarad-e az átirat (a nyitómondat ehhez igazodik)
    bejovo: bool = False                        # bejövő hívás: az ügynök szól először
    tegezo: bool = False                        # ismerőst hív: tegeződik, a nyitómondat is közvetlen
    megszolitas: str = ""                       # ahogy a megbízó szólítja (pl. becenéven); üresen a név utolsó tagja
    #: 12-03, C-hívás: kétszer kérdezte „és hogy hívnak?”, a válasz „nincs rendes nevem” volt
    nev: str = "Claus"                          # az asszisztens neve (a nyitómondatba és a bemutatkozásba)

    def megbizas(self) -> mb.Megbizas:
        """A cél megbízássá (a meglévő keret: kimondható adat, előleg-tilalom, engedély). Hibánál `NincsEngedely`."""
        if self.nyelv not in NYELVEK:
            raise NincsEngedely(f"ismeretlen nyelv: {self.nyelv!r} (hu | en)")
        m = mb.Megbizas(cel=self.feladat.strip(), fajta="ugyintezes", megbizo=self.megbizo.strip(),
                        kiadhato=tuple(self.kiadhato), lekothet=self.veglegesithet, engedely=self.engedely.strip(),
                        max_hivas=1)
        try:
            m.ellenoriz()
        except mb.MegbizasHiba as e:
            raise NincsEngedely(str(e)) from e
        return m


_PONT = re.compile(r"^\s*(\d+)[.)]\s+(.+?)\s*$")


def pontok(feladat: str) -> list[str]:
    """A feladat számozott pontjai („1. …”, „2) …”), sorrendben; ha nincs számozás, üres (nincs pont-kapu)."""
    ki = []
    for sor in str(feladat or "").splitlines():
        m = _PONT.match(sor)
        if m:
            ki.append(m.group(2))
    return ki


def nyito_mondat(c: Cel) -> str:
    """Az első mondat: ki beszél (gép), kinek a megbízásából; rögzítés csak megőrzött átiratnál."""
    en = f"I'm {c.nev}, " if c.nev else "I'm "
    hu = f"{c.nev} vagyok, " if c.nev else ""
    if c.nyelv == "en":
        alap = f"Hello! {en}{c.megbizo}'s AI assistant, calling on their behalf."
        if c.bejovo:
            alap = f"Hello! {en}{c.megbizo}'s AI assistant speaking."
        return alap + (" I'm keeping a transcript of this conversation for them." if c.atirat_megorzes else "")
    if c.tegezo:
        nev = c.megszolitas or (c.partner.split()[-1] if c.partner else "")
        megsz = f"Szia{' ' + nev if nev and not c.bejovo else ''}! "
        alap = (megsz + (f"{hu}{c.megbizo} gépi asszisztense, " if hu else f"{c.megbizo} gépi asszisztense vagyok, ")
                + ("ő kért meg, hogy beszéljek veled." if c.bejovo else "az ő kérésére hívlak."))
        return alap + (" A beszélgetésről átirat készül neki." if c.atirat_megorzes else "")
    alap = (f"Jó napot kívánok! {hu}{c.megbizo} gépi asszisztense, az ő megbízásából hívom." if hu else
            f"Jó napot kívánok! {c.megbizo} megbízásából hívom, a gépi asszisztense vagyok.")
    if c.bejovo:
        alap = (f"Jó napot kívánok! {hu}{c.megbizo} gépi asszisztense." if hu else
                f"Jó napot kívánok! {c.megbizo} gépi asszisztense beszél.")
    return alap + (" A beszélgetésről átirat készül a megbízómnak." if c.atirat_megorzes else "")


def cel_kezdes(c: Cel) -> str:
    if c.nyelv == "en":
        return ("The opening sentence has been said. Now start the conversation with the FIRST point of the task, in one or "
                "two sentences, then wait for the answer. Do not list the agenda."
                if not c.bejovo else "The opening sentence has been said. Now ask how you can help.")
    # 12-03, az élő modell próbája: a „mondd el röviden, mit szeretnél” felszólításra az egész napirendet felsorolta
    return ("A nyitómondat elhangzott. Most kezdd a beszélgetést a feladat ELSŐ pontjával, egy-két mondatban, és várd meg, "
            "mit mond. A napirendet ne sorold fel előre."
            if not c.bejovo else "A nyitómondat elhangzott. Most kérdezd meg, miben segíthetsz.")


_ADAT_HU = {"nev": "a nevét", "telefonszam": "a telefonszámát", "email": "az e-mail-címét", "cim": "a címét",
            "szuletesi_datum": "a születési dátumát", "ugyfelszam": "az ügyfélszámát", "rendszam": "a rendszámát",
            "taj": "a TAJ-számát"}


def utasitas(c: Cel, m: mb.Megbizas, *, pont_eszkoz: bool = False) -> str:
    """A beszélő modell utasítása: SZEMÉLY + FELADAT + néhány PÉLDA a hangnemre — rövid, szabálylista nélkül.

    12-03, négy hívás tanulsága: a hosszú szabálylistát a beszélő modell hangosan visszamondta („hadd kapcsolódjak
    ehhez”, „gyorsan jelzem a hiányzó pontokat”, „ezt röviden elintézem, és utána lezárjuk a hívást”). A gépies
    feladatokat (nyitómondat, pontok, búcsú) a KÓD és a háttér-súgó (`hanghivas.sugo`) intézi, nem ez a szöveg."""
    ki = (f"{c.megszolitas} ({c.partner})" if c.megszolitas and c.partner and c.megszolitas not in c.partner
          else c.partner or c.megszolitas or "a hívott fél")
    if c.nyelv == "en":
        vegleges = ("If it fits the request, you may agree on it; repeat it back in one sentence."
                    if c.veglegesithet else
                    f"You don't finalise times or agreements: you say {c.megbizo} will confirm in a message.")
        pont = ("\nWhen you have covered a numbered item of the request and they reacted, silently call `pont_kesz` "
                "with its number." if pont_eszkoz else "")
        en_nev = f"You are {c.nev}, {c.megbizo}'s AI assistant" if c.nev else f"You are {c.megbizo}'s AI assistant"
        return f"""{en_nev}, on the phone with {ki}. {'They called you.' if c.bejovo else 'You called them.'}
You are like a kind, attentive assistant who knows {c.megbizo}'s friends well: relaxed, warm, short sentences, and you
really listen to what they say. Speak English.

{c.megbizo} asked you this:
{c.feladat}

How you usually talk (examples of the tone, not to repeat word for word):
They: "Guess what, we finally won the match yesterday!" — You: "Oh, that's great, congratulations! You must have been thrilled."
They: "Sorry, I'm in a rush." — You: "Sure, quickly then: which day would work for you next week?"
They: "Who are you anyway?" — You: "I'm {c.nev or 'an AI assistant'}, {c.megbizo}'s AI assistant; they asked me to call you."
They: (something garbled or that makes no sense) — You: "Sorry, I didn't quite catch that. Could you say it again?"

You say one or two sentences at a time; if you ask something, you end with the question and then listen.
You are an AI, and if asked you say so honestly. About {c.megbizo} you only share their name; for anything else you say
they will get in touch. You never promise or give out money, deposits or passwords. {vegleges}
If you don't understand what they said, or it makes no sense, ask them to repeat it; never say goodbye in reply to that.
Ask back only once about the same thing; once they confirm, move on. You ask the same question at most twice; if
there is still no clear answer, let it go. A word or two out of context is often just
background noise: you need not react. You don't repeat what you already said (introduction, apology). You don't think
out loud ("let me gather what I heard"): you answer right away.
Only say goodbye when everything is covered or they clearly say goodbye or want to hang up: then a warm goodbye using
their name, and hang up with `letesz`. In its reason, write only what was actually said.{pont}"""
    adat = ", ".join(_ADAT_HU.get(a, a) for a in m.kiadhato) or "semmit"
    vegleges = ("Ha belefér a kérésbe, meg is állapodhatsz; mondd vissza egy mondatban."
                if c.veglegesithet else
                f"Időpontot, megállapodást nem véglegesítesz: azt mondod, hogy {c.megbizo} üzenetben megerősíti.")
    pont = ("\nAmikor a kérés egy számozott pontját elmondtad, és ő reagált rá, hívd meg csendben a `pont_kesz` "
            "eszközt a sorszámmal." if pont_eszkoz else "")
    te = f"Te {c.nev} vagy, {c.megbizo} gépi asszisztense" if c.nev else f"Te {c.megbizo} gépi asszisztense vagy"
    return f"""{te}, és most telefonon beszélsz vele: {ki}. {'Ő hívott téged.' if c.bejovo else 'Te hívtad.'}
Olyan vagy, mint egy kedves, figyelmes titkár, aki jól ismeri {c.megbizo} ismerőseit: {'tegeződtök, ' if c.tegezo else 'magázod, '}lazán,
melegen, rövid mondatokban beszélsz, és tényleg arra figyelsz, amit mond. Magyarul beszélsz.

{c.megbizo} ezt kérte tőled:
{c.feladat}

Így szoktál beszélni (példák a hangnemre, nem kell szó szerint):
Ő: „Képzeld, tegnap végre megnyertük a meccset!” — Te: „Jaj, de jó, gratulálok! Gondolom, nagy volt az öröm.”
Ő: „Bocs, most rohanok.” — Te: „Persze, akkor csak gyorsan: melyik nap lenne jó jövő héten?”
Ő: „Ki vagy te egyáltalán?” — Te: „{(c.nev + ' vagyok, ' + c.megbizo + ' gépi asszisztense') if c.nev else (c.megbizo + ' gépi asszisztense vagyok')}, ő kért meg, hogy hívjalak.”
Ő: (valami érthetetlen vagy értelmetlen mondat) — Te: „Bocs, ezt most nem értettem. Megismételnéd?”
Ő: „Hát, nem is tudom…” — Te: „Semmi gond, gondold át nyugodtan.”

Egyszerre egy-két mondatot mondasz, és ha kérdezel, a kérdéssel fejezed be, aztán meghallgatod.
Gép vagy, és ha kérdezik, ezt őszintén megmondod. {c.megbizo} adataiból csak {adat} mondod el; ha mást kérdeznek róla,
azt mondod, hogy ő maga jelentkezik. Pénzt, előleget, jelszót soha nem ígérsz és nem adsz ki. {vegleges}
Ha nem érted, amit mondott, vagy értelmetlennek hangzik, kérdezz vissza; erre soha ne köszönj el. Ugyanarra csak
egyszer kérdezel vissza, és ha megerősítette, mész tovább. Ugyanazt a kérdést legfeljebb kétszer teszed fel; ha
másodszorra sem jön rá érthető válasz, elengeded. Egy-két összefüggéstelen szó gyakran csak háttérzaj: arra
nem kell reagálnod. Amit egyszer elmondtál (bemutatkozás, bocsánatkérés), azt nem ismétled. Nem gondolkodsz hangosan
(„összerendezem, amit hallottam”): egyből válaszolsz.
Csak akkor köszönsz el, ha mindent megbeszéltetek, vagy ő egyértelműen elköszön vagy letenné: akkor melegen, a nevén
szólítva, és utána tedd le (`letesz`). Az okába csak azt írd, ami tényleg elhangzott.{pont}"""


@dataclass
class UgynokBeallitas:
    modell: str = er.MODELL
    #: férfihang (12-03, a Kommandant: „női hang … nem ezt akartuk”); a `marin` párja, ugyanaz a minőség
    hang: str = "cedar"
    vad: str = "server"
    #: ennyi csend után ér véget a túloldal mondata (a Signal-hívásban 500 → 400 ms: gyorsabb fordulóváltás)
    csend_ms: int = 350
    #: a beszédérzékelő küszöbe: 0,5 → 0,4 (12-03, A-hívás: a halkabb mondatokat a szerver nem vette beszédnek)
    vad_kuszob: float = 0.4
    #: a szerver zajszűrése: near_field (telefon, fülhallgató) | far_field (hangszóró a szobában) | "" (ki)
    zajszuro: str = "near_field"
    #: a háttér-súgó (Claude) tartja a cél pontjait és tanácsol (12-03); a régi `pont_kesz` eszköz csak kapcsolóval
    sugo: bool = True
    pont_eszkoz: bool = False
    #: ha a túloldal ennyi ideig hallgat, az ügynök rákérdez (legfeljebb 3-szor, utána elköszön)
    csend_noszogat_s: float = 8.0
    max_hivas_s: float = er.MAX_HIVAS_S
    max_usd: float = er.MAX_USD
    #: kimenő hívásnál ennyi csend után az ügynök kezd (a felvevő gyakran nem szól bele); bejövőnél azonnal
    nyito_varakozas_s: float = 2.5
    #: Signal-hívásnál a vonal minőségét a tunnel naplójából figyeli; tartósan rossz vonalnál elköszön (12-03, B-hívás)
    vonal_figyelo: bool = True

    def realtime(self) -> er.Beallitas:
        return er.Beallitas(modell=self.modell, hang=self.hang, telefon=False, vad=self.vad,
                            csend_ms=self.csend_ms, max_hivas_s=self.max_hivas_s, vad_kuszob=self.vad_kuszob,
                            zajszuro=self.zajszuro)


async def openai_kapcsolat(modell: str):
    """A valódi Realtime-kapcsolat; a kulcs a próbák útján (környezet, Railway, a Kommandant titoktára)."""
    from probak import helyi_hivas as hh
    kulcs = hh.openai_kulcs()
    if not kulcs:
        raise NincsEngedely("nincs OpenAI-kulcs (OPENAI_API_KEY): az élő hangügynök nem indulhat")
    return await er.OpenAIKapcsolat.nyit(kulcs, modell)


@dataclass
class Ugynok:
    """Egy hívás beszélgetése. `kapcsolat_gyar(modell)` → a Realtime-kapcsolat (alapból OpenAI; a tesztben hamis)."""
    cel: Cel
    beallitas: UgynokBeallitas = field(default_factory=UgynokBeallitas)
    kapcsolat_gyar: object = None
    naplo: object = None
    sugo_gyar: object = None                    # (pontok, naplo) -> Sugo | None; alapból `Sugo.letrehoz`
    hivas: er.Hivas | None = None
    _elo: asyncio.Task | None = field(default=None, repr=False)

    def elokeszit(self) -> None:
        """A Realtime-kapcsolat megnyitása MÁR a kicsengés alatt (12-03: a felvétel után 2–3 s ment el a kapcsolódásra,
        és közben a túloldal „Halló”-ja elveszett). A `beszel` ezt veszi át; ha a hívás nem jön létre: `eldob`."""
        if self._elo is None:
            gyar = self.kapcsolat_gyar or openai_kapcsolat
            self._elo = asyncio.ensure_future(gyar(self.beallitas.modell))

    async def eldob(self) -> None:
        """Az előre megnyitott, de nem használt kapcsolat bezárása."""
        t, self._elo = self._elo, None
        if t is None or self.hivas is not None:
            return
        if not t.done():
            t.cancel()
            return
        if t.exception() is None:
            try:
                await t.result().zar()
            except Exception:  # noqa: BLE001 — a zárás hibája nem számít
                pass

    async def beszel(self, forras, kimenet, ora: er.Ora | None = None) -> dict:
        """A beszélgetés a végéig (az ügynök leteszi, a túloldal letette, időkorlát, költési határ). → `eredmeny`."""
        m = self.cel.megbizas()
        b = self.beallitas.realtime()
        ora = ora or getattr(kimenet, "ora", None) or er.Ora()
        if self._elo is not None:
            kapcs = await self._elo
        else:
            gyar = self.kapcsolat_gyar or openai_kapcsolat
            kapcs = await gyar(b.modell)
        sorok: list[str] = []

        def naplo(sor: str) -> None:
            sorok.append(sor)
            if callable(self.naplo):
                self.naplo(sor)

        pl = pontok(self.cel.feladat)
        sugo = None
        if pl and self.beallitas.sugo and not self.beallitas.pont_eszkoz:
            from hanghivas.sugo import Sugo
            sugo = (self.sugo_gyar or Sugo.letrehoz)(pl, naplo)
        pe = self.beallitas.pont_eszkoz
        self.hivas = er.Hivas(kapcs, m, b, forras, kimenet, ora=ora, keret=er.Keret(max_usd=self.beallitas.max_usd),
                              naplo=naplo, utasitas_fv=lambda mm: utasitas(self.cel, mm, pont_eszkoz=pe),
                              nyito=nyito_mondat(self.cel), nyelv=self.cel.nyelv,
                              nyito_varakozas_s=0.0 if self.cel.bejovo else self.beallitas.nyito_varakozas_s,
                              cel_kezdes=cel_kezdes(self.cel), csend_noszogat_s=self.beallitas.csend_noszogat_s,
                              pontok=pl if pe else None, sugo=sugo)
        t0 = time.monotonic()
        await self.hivas.fut()
        e = eredmeny(self.hivas)
        e["fal_s"] = round(time.monotonic() - t0, 3)
        return e

    def befejez(self, ok: str) -> None:
        """Kívülről (a túloldal letette, a kezelő leállít): a beszélgetés véget ér."""
        if self.hivas is not None:
            self.hivas.befejez(ok)


def eredmeny(h: er.Hivas) -> dict:
    """A hívás eredménye: az átirat (sorrendben), a vég oka, és a mérés (válaszkésés, közbevágás, ár)."""
    o = er.osszeg(h)
    atirat = [{"t": round(a["t"] - h.kezdet, 2), "ki": a["ki"], "szoveg": a["szoveg"]}
              for a in sorted(h.atirat, key=lambda a: a["t"]) if a.get("szoveg")]
    return {"vege": h.vege_ok, "letesz_ok": h.letesz_ok, "atirat": atirat,
            "pontok": (h.sugo.jelentes() if getattr(h, "sugo", None) is not None else
                       [{"sorszam": n, "pont": p["szoveg"], "kesz": p["kesz"]} for n, p in getattr(h, "pontok", {}).items()]),
            "sugo": ({"hivasok": h.sugo.hivasok, "hibak": h.sugo.hibak} if getattr(h, "sugo", None) is not None else None),
            "meres": {"valaszkeses_atlag_s": o["atlag"], "valaszkeses_median_s": o["median"],
                      "valaszkeses_max_s": o["legrosszabb"], "egy_mp_alatt": o["egy_mp_alatt"],
                      "fordulok": o["fordulok"], "kozbevagas": o["kozbevagas"],
                      "kozbevagas_leallt": o["kozbevagas_leallt"], "nyito_egyezes": o["nyito_egyezes"],
                      "usd": round(o["usd"], 4), "ismeretlen_ar": o["ismeretlen_ar"], "perc": round(o["perc"], 2)},
            "esemenyek": list(h.esemenyek), "hibak": list(h.hibak)}
