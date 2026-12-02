# Forrás: thesysdev/openui spec/language.md 1.1 + packages/lang-core/src/parser (lexer, statements, expressions, builtins) @ 32062d6 (MIT) — Python-port a nyelv kabinban használt részére (állapotkötés, Query/Mutation és folyamatos elemzés nélkül).
"""OPENUI LANG PYTHONBAN (2026-12-02) — a generált felület a szerveren is olvasható: szöveges tartalék, kép, minőségkapu.

MIÉRT
-----
A Kommandant (12-02): „a kabinba minden agent tudja használni ezt is”, és „a stúdióba mehessen anyagként is, ha szép!”
Az ügynök válaszában egy ```openui blokk felületet ír; a kabin a böngészőben a felsőbb lang-core elemzőjével rajzolja
ki (static/app/openui/). A szervernek is értenie kell ugyanazt a szöveget, böngésző nélkül:
  * a Telegram és a többi csatorna SZÖVEGES TARTALÉKOT kap (táblázat szövegként, diagram helyett számok) — a nyers
    Lang soha nem megy ki;
  * a Studióba menő kép (SVG/PNG) és az adat (openui_kep.py) a szerveren készül;
  * a minőségkapu a fát nézi (van-e címe, egysége a diagramnak).
A Railway csak Pythont futtat (nincs node), ezért a nyelv a specifikáció szerint ide is át van ültetve.

HOGYAN
------
A spec sorrendje: kerítés-kinyerés → megjegyzés-levágás (a lexerben) → tokenek → utasítások (sor végén, ha nincs nyitott
zárójel, sztring vagy ternáris) → kifejezésfa (precedencia: ?: || && == != < > <= >= + - * / % unáris, tag/index) →
kiértékelés. A hivatkozás bárhol definiált utasításra mutathat (hoisting); a kör null. A komponenshívás pozicionális
argumentumait a KÖNYVTÁR (atvett/openui/konyvtar.json, a JS-könyvtárból generálva) nevesíti — ugyanaz a sorrend, amit a
böngésző elemzője lát. A kimenet ugyanaz az alak, mint a böngészőé: {"type":"element","typeName","props"}; a gomb
akciója {"steps":[{"type":"continue_conversation","message"}|{"type":"open_url","url"}]}.

MIT AD
------
`kinyer(szoveg)` → a blokkok; `elemez(forras, konyvtar)` → `Eredmeny(gyoker, hibak, feloldatlan, arvak)`;
`kabin_konyvtar()` → a kabin könyvtára. A felsőbb spec-tesztek (spec/fixtures/1.0) nyelvtani és kiértékelési esetei
a tests/test_openui.py-ban futnak ezen a porton; a böngésző-bundle-lel azonos fát a node-os keresztpróba őrzi.
"""
from __future__ import annotations

import json
import math
import pathlib
import re
from dataclasses import dataclass, field
from functools import cmp_to_key, lru_cache

KONYVTAR_UT = pathlib.Path(__file__).parent / "atvett" / "openui" / "konyvtar.json"

# ══ 1. KÖNYVTÁR ═════════════════════════════════════════════════════════════════════════════════════════════════


@dataclass
class Konyvtar:
    """Komponens → pozicionális paraméterek (sorrendben), kötelezők és a paraméter JSON-sémája."""
    komponensek: dict[str, dict]
    gyoker: str | None = None

    @classmethod
    def sema_bol(cls, sema: dict, gyoker: str | None) -> "Konyvtar":
        defs = sema.get("$defs") or {}
        k = {}
        for nev in (sema.get("properties") or {}):
            d = defs.get(nev) or {}
            k[nev] = {"parameterek": list((d.get("properties") or {}).keys()), "kotelezo": list(d.get("required") or []),
                      "semak": dict(d.get("properties") or {})}
        return cls(k, gyoker)


@lru_cache(maxsize=1)
def kabin_konyvtar() -> Konyvtar:
    d = json.loads(KONYVTAR_UT.read_text(encoding="utf-8"))
    return Konyvtar.sema_bol(d["sema"], d.get("gyoker"))


# ══ 2. KERÍTÉS ══════════════════════════════════════════════════════════════════════════════════════════════════

#: a kabin és a csatornák ezt a kerítést ismerik fel (```openui és ```openui-lang); a lezáratlan a szöveg végéig tart
BLOKK_RE = re.compile(r"```openui(?:-lang)?[ \t]*\n?([\s\S]*?)(?:```|$)")


@dataclass
class Blokk:
    eleje: int
    vege: int
    forras: str
    lezart: bool


def kinyer(szoveg: str) -> list[Blokk]:
    """A szöveg ```openui blokkjai, helyükkel (a tartalék ezeket cseréli)."""
    out = []
    for m in BLOKK_RE.finditer(szoveg or ""):
        out.append(Blokk(m.start(), m.end(), m.group(1), m.group(0).endswith("```") and m.end() > m.start(1)))
    return out


def program_szoveg(szoveg: str) -> str:
    """A spec 1.2 kerítés-szabálya: ha van ```openui / ```openui-lang blokk, a program a blokkok összefűzése; különben
    a teljes szöveg (`openui-js` blokk nem program). A sztringbe zárt ``` a blokk része."""
    s = szoveg or ""
    if "```" not in s:
        return s
    blokkok, kint, i = [], [], 0
    sorok = s.split("\n")
    benn, nyelv, aktualis, idezoben = False, "", [], False
    for sor in sorok:
        if not benn:
            m = re.match(r"^\s*```([\w-]*)[ \t]*(.*)$", sor)
            if m and "```" not in m.group(2):
                benn, nyelv, aktualis, idezoben = True, m.group(1), [], False
                if m.group(2):
                    aktualis.append(m.group(2))
                    idezoben = _idezo_nyitva(m.group(2), False)
                continue
            kint.append(sor)
            continue
        if not idezoben and re.match(r"^\s*```", sor):
            blokkok.append((nyelv, aktualis))
            benn = False
            continue
        aktualis.append(sor)
        idezoben = _idezo_nyitva(sor, idezoben)
    if benn:
        blokkok.append((nyelv, aktualis))
    prog = [b for n, b in blokkok if n != "openui-js"]
    if prog and _utasitast_kezd(prog[0]):
        return "\n".join("\n".join(b) for b in prog)
    kint_szoveg = "\n".join(kint)
    if re.search(r"^\s*[\w$]+\s*=", kint_szoveg, re.M):
        return kint_szoveg
    return "\n".join("\n".join(b) for b in prog)


def _idezo_nyitva(sor: str, nyitva: bool) -> bool:
    i = 0
    while i < len(sor):
        c = sor[i]
        if nyitva:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                nyitva = False
        elif c == '"':
            nyitva = True
        i += 1
    return nyitva


def _utasitast_kezd(sorok: list[str]) -> bool:
    for sor in sorok:
        t = sor.strip()
        if not t or t.startswith("//") or t.startswith("#"):
            continue
        return bool(re.match(r"^[\w$]+\s*=", t))
    return False


# ══ 3. LEXER ════════════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Tok:
    t: str          # nev | allapot | fv | str | szam | op | nl | kulcsszo
    v: object
    nyitott: bool = False


_OP3 = ("==", "!=", ">=", "<=", "&&", "||")
_OP1 = set("=><+-*/%!?:.,()[]{}")
_ERTEK_TIPUS = {"nev", "allapot", "str", "szam", "kulcsszo"}


def _ertek_utan(elozo: Tok | None) -> bool:
    if elozo is None:
        return False
    return elozo.t in _ERTEK_TIPUS or (elozo.t == "op" and elozo.v in (")", "]"))


def tokenek(s: str) -> list[Tok]:
    out: list[Tok] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\r" and i + 1 < n and s[i + 1] == "\n":
            i += 1
            continue
        if c == "\n":
            out.append(Tok("nl", "\n"))
            i += 1
            continue
        if c in " \t":
            i += 1
            continue
        if c == "/" and i + 1 < n and s[i + 1] == "/" or c == "#":
            while i < n and s[i] != "\n":
                i += 1
            continue
        if c in "\"'":
            v, i, nyitott = _sztring(s, i)
            out.append(Tok("str", v, nyitott))
            continue
        elozo = out[-1] if out else None
        if c.isdigit() or (c == "-" and i + 1 < n and s[i + 1].isdigit() and not _ertek_utan(elozo)):
            m = re.match(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]*)?", s[i:])
            txt = m.group(0)
            try:
                v = float(txt)
            except ValueError:
                v = float(re.match(r"-?[0-9]+(\.[0-9]+)?", txt).group(0))
            out.append(Tok("szam", v))
            i += len(txt)
            continue
        if c.isalpha() or c == "_" or (c in "$@" and i + 1 < n and (s[i + 1].isalpha() or s[i + 1] == "_")):
            j = i + 1
            while j < n and (s[j].isalnum() or s[j] == "_") and s[j].isascii():
                j += 1
            nev = s[i:j]
            if c == "$":
                out.append(Tok("allapot", nev))
            elif c == "@":
                out.append(Tok("fv", nev[1:]))
            elif nev in ("true", "false", "null"):
                out.append(Tok("kulcsszo", {"true": True, "false": False, "null": None}[nev]))
            else:
                out.append(Tok("nev", nev))
            i = j
            continue
        ket = s[i:i + 2]
        if ket in _OP3:
            out.append(Tok("op", ket))
            i += 2
            continue
        if c == "&":
            out.append(Tok("op", "&&"))
            i += 1
            continue
        if c == "|":
            out.append(Tok("op", "||"))
            i += 1
            continue
        if c in _OP1:
            out.append(Tok("op", c))
        i += 1
    return out


_ESC_DUPLA = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_ESC_SZIMPLA = {"'": "'", "\\": "\\", "n": "\n", "t": "\t"}


def _sztring(s: str, i: int) -> tuple[str, int, bool]:
    q = s[i]
    i += 1
    buf = []
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            e = s[i + 1]
            if q == '"' and e == "u" and re.match(r"[0-9a-fA-F]{4}", s[i + 2:i + 6]):
                buf.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            tabla = _ESC_DUPLA if q == '"' else _ESC_SZIMPLA
            buf.append(tabla.get(e, e))
            i += 2
            continue
        if c == q:
            return "".join(buf), i + 1, False
        buf.append(c)
        i += 1
    return "".join(buf), i, True


# ══ 4. UTASÍTÁSOK ═══════════════════════════════════════════════════════════════════════════════════════════════

def utasitasok(toks: list[Tok]) -> list[list[Tok]]:
    """Sorvég = utasításhatár, ha nincs nyitott zárójel, nincs nyitott ternáris (a `?`-től a `:` utáni első teljes
    operandusig), és a következő sor nem `?`-lel kezdődik (spec 1.4)."""
    out, akt, mely, ternaris, ag_var = [], [], 0, 0, False
    for idx, t in enumerate(toks):
        if t.t == "nl":
            if mely > 0:
                continue
            kov = next((x for x in toks[idx + 1:] if x.t != "nl"), None)
            if ternaris > 0 or ag_var or (kov is not None and kov.t == "op" and kov.v == "?"):
                continue
            if akt:
                out.append(akt)
            akt, ternaris, ag_var = [], 0, False
            continue
        akt.append(t)
        if t.t == "op" and t.v in "([{":
            mely += 1
        elif t.t == "op" and t.v in ")]}":
            mely = max(0, mely - 1)
            if mely == 0:
                ag_var = False
        elif mely == 0 and t.t == "op" and t.v == "?":
            ternaris += 1
        elif mely == 0 and t.t == "op" and t.v == ":" and ternaris > 0:
            ternaris -= 1
            ag_var = True
        elif mely == 0 and t.t in _ERTEK_TIPUS:
            ag_var = False
    if akt:
        out.append(akt)
    return out


# ══ 5. KIFEJEZÉSFA ══════════════════════════════════════════════════════════════════════════════════════════════
# Csomópontok: ("lit", v) ("ref", nev) ("allapot", nev) ("tomb", [..]) ("obj", [(k, n)]) ("hivas", nev, [args])
# ("fv", nev, [args]) ("bin", op, a, b) ("un", op, a) ("tern", c, a, b) ("tag", obj, mezo) ("index", obj, kif)

class _Hiba(Exception):
    pass


class _Elemzo:
    def __init__(self, toks: list[Tok]):
        self.t, self.i = toks, 0

    def kov(self) -> Tok | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def op(self, *v) -> bool:
        k = self.kov()
        return k is not None and k.t == "op" and k.v in v

    def vesz(self) -> Tok:
        k = self.kov()
        if k is None:
            raise _Hiba("váratlan vég")
        self.i += 1
        return k

    def var(self, v: str):
        if not self.op(v):
            raise _Hiba(f"„{v}” kell")
        self.i += 1

    def kif(self):
        c = self.vagy()
        if self.op("?"):
            self.i += 1
            a = self.kif()
            self.var(":")
            b = self.kif()
            return ("tern", c, a, b)
        return c

    def _bal(self, kov, ops):
        a = kov()
        while self.op(*ops):
            o = self.vesz().v
            a = ("bin", o, a, kov())
        return a

    def vagy(self):
        return self._bal(self.es, ("||",))

    def es(self):
        return self._bal(self.egyenlo, ("&&",))

    def egyenlo(self):
        return self._bal(self.hasonlit, ("==", "!="))

    def hasonlit(self):
        return self._bal(self.osszead, (">", "<", ">=", "<="))

    def osszead(self):
        return self._bal(self.szoroz, ("+", "-"))

    def szoroz(self):
        return self._bal(self.unaris, ("*", "/", "%"))

    def unaris(self):
        if self.op("!", "-"):
            o = self.vesz().v
            return ("un", o, self.unaris())
        return self.utotag()

    def utotag(self):
        a = self.elsodleges()
        while True:
            if self.op("."):
                self.i += 1
                k = self.vesz()
                mezo = k.v if k.t != "szam" else _jsszam(k.v)
                a = ("tag", a, str(mezo) if not isinstance(mezo, str) else mezo)
            elif self.op("["):
                self.i += 1
                ix = self.kif()
                self.var("]")
                a = ("index", a, ix)
            else:
                return a

    def argumentumok(self, zaro: str) -> list:
        args = []
        while not self.op(zaro):
            if self.kov() is None:
                raise _Hiba("lezáratlan")
            if self.op(","):
                self.i += 1
                continue
            args.append(self.kif())
        self.i += 1
        return args

    def elsodleges(self):
        k = self.vesz()
        if k.t in ("str", "szam", "kulcsszo"):
            return ("lit", k.v)
        if k.t == "allapot":
            return ("allapot", k.v)
        if k.t == "fv":
            self.var("(")
            return ("fv", k.v, self.argumentumok(")"))
        if k.t == "nev":
            if self.op("(") and (k.v[:1].isupper()):
                self.i += 1
                return ("hivas", k.v, self.argumentumok(")"))
            return ("ref", k.v)
        if k.t == "op" and k.v == "(":
            a = self.kif()
            self.var(")")
            return a
        if k.t == "op" and k.v == "[":
            return ("tomb", self.argumentumok("]"))
        if k.t == "op" and k.v == "{":
            par = []
            while not self.op("}"):
                if self.kov() is None:
                    raise _Hiba("lezáratlan objektum")
                if self.op(","):
                    self.i += 1
                    continue
                kt = self.vesz()
                kulcs = (kt.v[1:] if kt.t == "allapot" else _jsszam(kt.v) if kt.t == "szam"
                         else kt.v if kt.t in ("nev", "str") else "?")
                self.var(":")
                par.append((str(kulcs), self.kif()))
            self.i += 1
            return ("obj", par)
        raise _Hiba(f"váratlan elem: {k.v!r}")


def _lezar(toks: list[Tok]) -> list[Tok]:
    """A spec 4. pontja (implicit lezárás): a nyitott zárójelek fordított sorrendben zárulnak."""
    verem = []
    par = {"(": ")", "[": "]", "{": "}"}
    for t in toks:
        if t.t == "op" and t.v in par:
            verem.append(par[t.v])
        elif t.t == "op" and t.v in ")]}" and verem and verem[-1] == t.v:
            verem.pop()
    return toks + [Tok("op", z) for z in reversed(verem)]


# ══ 6. KIÉRTÉKELÉS ══════════════════════════════════════════════════════════════════════════════════════════════

@dataclass
class Eredmeny:
    gyoker: dict | None
    hibak: list[dict] = field(default_factory=list)
    feloldatlan: list[str] = field(default_factory=list)
    arvak: list[str] = field(default_factory=list)
    allapot: dict = field(default_factory=dict)


def _jsszam(v) -> str:
    """ECMA Number::toString (a gyakorlati esetekre): 30.0 → "30", 1e21 → "1e+21", 1e-7 → "1e-7"."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if v != v:
        return "NaN"
    if math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    if v == int(v) and abs(v) < 1e21:
        return str(int(v))
    r = repr(v)
    if "e" in r:
        mant, kit = r.split("e")
        kit = int(kit)
        return f"{mant}e{'+' if kit > 0 else '-'}{abs(kit)}"
    return r


def szam(v) -> float:
    """toNumber a spec 3.1 szerint (NaN soha: 0)."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v) if v == v else 0.0
    if isinstance(v, str):
        t = v.strip()
        if t == "":
            return 0.0
        try:
            if re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?|[+-]?Infinity", t):
                return float(t.replace("Infinity", "inf"))
            if re.fullmatch(r"0[xX][0-9a-fA-F]+", t):
                return float(int(t, 16))
        except ValueError:
            return 0.0
        return 0.0
    return 0.0


def _igaz(v) -> bool:
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0 and v == v
    if isinstance(v, str):
        return v != ""
    return True


def szoveg_js(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return _jsszam(v)
    if isinstance(v, list):
        return ",".join("" if x is None else szoveg_js(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def _laza_egyenlo(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool):
        a = 1.0 if a else 0.0
    if isinstance(b, bool):
        b = 1.0 if b else 0.0
    if isinstance(a, (int, float)) and isinstance(b, str):
        return float(a) == szam(b) if b.strip() or True else False
    if isinstance(a, str) and isinstance(b, (int, float)):
        return szam(a) == float(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a is b


def _szamossag(v):
    """Egész-e: a JS-ben nincs int/float különbség; a fán a 30.0 egész számként jelenik meg (JSON: 30)."""
    if isinstance(v, float) and v == v and not math.isinf(v) and v == int(v) and abs(v) < 2 ** 53:
        return int(v)
    return v


def _normal(v):
    if isinstance(v, list):
        return [_normal(x) for x in v]
    if isinstance(v, dict):
        return {k: _normal(x) for k, x in v.items()}
    return _szamossag(v)


def _mezo(obj, ut: str):
    v = obj
    for resz in str(ut).split("."):
        if isinstance(v, dict):
            v = v.get(resz)
        else:
            return None
    return v


def _hasonlit_rendez(a, b) -> int:
    na = isinstance(a, (int, float)) and not isinstance(a, bool) or (isinstance(a, str) and _szamszeru(a))
    nb = isinstance(b, (int, float)) and not isinstance(b, bool) or (isinstance(b, str) and _szamszeru(b))
    if na and nb:
        x, y = szam(a), szam(b)
        return (x > y) - (x < y)
    sa, sb = ("" if a is None else szoveg_js(a)), ("" if b is None else szoveg_js(b))
    ka, kb = _kollacio(sa), _kollacio(sb)
    return (ka > kb) - (ka < kb)


def _szamszeru(s: str) -> bool:
    return bool(re.fullmatch(r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*", s))


def _kollacio(s: str):
    """A localeCompare közelítése: ékezet és kisbetű-nagybetű előbb nélkülük, döntetlennél kisbetű előre."""
    import unicodedata
    alap = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold()
    return (alap, s.swapcase())


class _Kiertekelo:
    def __init__(self, utasitasok_: dict, konyvtar: Konyvtar, allapot: dict):
        self.u, self.k, self.allapot = utasitasok_, konyvtar, allapot
        self.verem: list[str] = []
        self.feloldatlan: set[str] = set()
        self.hibak: list[dict] = []
        self.elert: set[str] = set()
        self.aktualis = ""

    def ref(self, nev: str, hatokor: dict):
        if nev in hatokor:
            return hatokor[nev]
        if nev not in self.u or nev in self.verem:
            self.feloldatlan.add(nev)
            return None
        self.elert.add(nev)
        self.verem.append(nev)
        try:
            return self.ert(self.u[nev], {})
        finally:
            self.verem.pop()

    def ert(self, n, h: dict):
        f = n[0]
        if f == "lit":
            return n[1]
        if f == "ref":
            return self.ref(n[1], h)
        if f == "allapot":
            return self.allapot.get(n[1])
        if f == "tomb":
            out = []
            for x in n[1]:
                if x[0] == "ref" and x[1] not in h and (x[1] not in self.u or x[1] in self.verem):
                    self.feloldatlan.add(x[1])
                    continue
                out.append(self.ert(x, h))
            return out
        if f == "obj":
            return {k: self.ert(x, h) for k, x in n[1]}
        if f == "hivas":
            return self.hivas(n[1], n[2], h)
        if f == "fv":
            return self.fv(n[1], n[2], h)
        if f == "un":
            v = self.ert(n[2], h)
            return (not _igaz(v)) if n[1] == "!" else -szam(v)
        if f == "tern":
            return self.ert(n[2], h) if _igaz(self.ert(n[1], h)) else self.ert(n[3], h)
        if f == "tag":
            return self.tag(self.ert(n[1], h), n[2])
        if f == "index":
            o, ix = self.ert(n[1], h), self.ert(n[2], h)
            if isinstance(o, list) and isinstance(ix, (int, float)) and not isinstance(ix, bool):
                j = int(ix)
                return o[j] if 0 <= j < len(o) and j == ix else None
            if isinstance(o, dict) and ix is not None:
                return o.get(szoveg_js(ix))
            return None
        if f == "bin":
            return self.binaris(n[1], n[2], n[3], h)
        return None

    def tag(self, o, mezo: str):
        if isinstance(o, list):
            if mezo == "length":
                return len(o)
            return [_mezo1(x, mezo) for x in o]
        return _mezo1(o, mezo)

    def binaris(self, op, an, bn, h):
        if op == "&&":
            a = self.ert(an, h)
            return self.ert(bn, h) if _igaz(a) else a
        if op == "||":
            a = self.ert(an, h)
            return a if _igaz(a) else self.ert(bn, h)
        a, b = self.ert(an, h), self.ert(bn, h)
        if op == "+":
            if isinstance(a, str) or isinstance(b, str):
                return ("" if a is None else szoveg_js(a)) + ("" if b is None else szoveg_js(b))
            return szam(a) + szam(b)
        if op in "-*/%":
            x, y = szam(a), szam(b)
            if op == "-":
                return x - y
            if op == "*":
                return x * y
            if y == 0:
                return 0.0
            return x / y if op == "/" else math.fmod(x, y)
        if op == "==":
            return _laza_egyenlo(a, b)
        if op == "!=":
            return not _laza_egyenlo(a, b)
        x, y = szam(a), szam(b)
        return {">": x > y, "<": x < y, ">=": x >= y, "<=": x <= y}[op]

    # ── komponens ──
    def hivas(self, nev: str, args: list, h: dict):
        if nev == "Action":
            lepesek = []
            for a in args:
                v = self.ert(a, h)
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, dict) and "steps" in x:
                        lepesek += x["steps"]
            return {"steps": lepesek}
        d = self.k.komponensek.get(nev)
        if d is None:
            self.hibak.append({"code": "unknown-component", "component": nev, "statementId": self.aktualis})
            return None
        props = {}
        for i, p in enumerate(d["parameterek"]):
            if i >= len(args):
                break
            v = self.ert(args[i], h)
            v = self.ellenoriz(nev, p, v, d)
            if v is not None:
                props[p] = v
        for p in d["kotelezo"]:
            if props.get(p) is None:
                self.hibak.append({"code": "missing-required", "component": nev, "prop": p,
                                   "statementId": self.aktualis})
                return None
        return {"type": "element", "typeName": nev, "props": props}

    def ellenoriz(self, komp: str, p: str, v, d: dict):
        """Könnyű ellenőrzés: az enum- és a skalártípus-eltérés az opcionális propot elhagyja (a böngésző is)."""
        s = (d.get("semak") or {}).get(p) or {}
        if v is None:
            return None
        if "enum" in s and v not in s["enum"]:
            self.hibak.append({"code": "type-mismatch", "component": komp, "prop": p, "statementId": self.aktualis})
            return None
        t = s.get("type")
        if t == "string" and not isinstance(v, str):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return _jsszam(v)
            self.hibak.append({"code": "type-mismatch", "component": komp, "prop": p, "statementId": self.aktualis})
            return None
        if t == "number" and (isinstance(v, bool) or not isinstance(v, (int, float))):
            self.hibak.append({"code": "type-mismatch", "component": komp, "prop": p, "statementId": self.aktualis})
            return None
        if t == "array" and not isinstance(v, list):
            self.hibak.append({"code": "type-mismatch", "component": komp, "prop": p, "statementId": self.aktualis})
            return None
        return v

    # ── beépített függvények és akciók ──
    def fv(self, nev: str, args: list, h: dict):
        if nev == "Each":
            if len(args) < 3:
                return []
            tomb, valt = self.ert(args[0], h), self.ert(args[1], h)
            if not isinstance(tomb, list) or not isinstance(valt, str):
                return []
            return [self.ert(args[2], {**h, valt: x}) for x in tomb]
        v = [self.ert(a, h) for a in args]
        a0 = v[0] if v else None
        if nev == "ToAssistant":
            lep = {"type": "continue_conversation", "message": szoveg_js(a0) if a0 is not None else ""}
            if len(v) > 1 and v[1] is not None:
                lep["context"] = v[1]
            return {"steps": [lep]}
        if nev == "OpenUrl":
            return {"steps": [{"type": "open_url", "url": szoveg_js(a0) if a0 is not None else ""}]}
        if nev in ("Set", "Reset", "Run"):
            return {"steps": []}                       # állapotkötés és lekérdezés a kabinban nincs
        lista = a0 if isinstance(a0, list) else None
        if nev == "Count":
            return len(lista) if lista is not None else 0
        if nev in ("First", "Last"):
            return (lista[0] if nev == "First" else lista[-1]) if lista else None
        if nev in ("Sum", "Avg", "Min", "Max"):
            if lista is None:
                return 0
            sz = [szam(x) for x in lista]
            if not sz:
                return 0
            return {"Sum": sum(sz), "Avg": sum(sz) / len(sz), "Min": min(sz), "Max": max(sz)}[nev]
        if nev in ("Round", "Abs", "Floor", "Ceil"):
            tized = int(szam(v[1])) if nev == "Round" and len(v) > 1 and v[1] is not None else 0

            def egy(x):
                if isinstance(x, list):
                    return [egy(y) for y in x]
                f = szam(x)
                if nev == "Round":
                    m = 10 ** tized
                    return math.floor(f * m + 0.5) / m
                return {"Abs": abs, "Floor": math.floor, "Ceil": math.ceil}[nev](f)
            return egy(a0)
        if nev == "Filter":
            if lista is None:
                return []
            mezo = v[1] if len(v) > 1 else ""
            op = v[2] if len(v) > 2 and v[2] is not None else "=="
            ertek = v[3] if len(v) > 3 else None
            return [x for x in lista if _szur(x if not mezo else _mezo(x, mezo), op, ertek)]
        if nev == "Sort":
            if lista is None:
                return a0
            mezo = v[1] if len(v) > 1 else ""
            csokk = len(v) > 2 and v[2] == "desc"
            kulcs = (lambda x: x) if not mezo else (lambda x: _mezo(x, mezo))
            r = sorted(lista, key=cmp_to_key(lambda a, b: _hasonlit_rendez(kulcs(a), kulcs(b))))
            return list(reversed(r)) if csokk else r
        self.hibak.append({"code": "unknown-function", "statementId": self.aktualis, "function": nev})
        return None


def _mezo1(x, mezo: str):
    """Egy mező egy értéken: objektumon a kulcs, tömbön a számjegyes mező index (a `m.0` pluck, spec 3.3)."""
    if isinstance(x, dict) and not _elem(x):
        return x.get(mezo)
    if isinstance(x, list) and mezo.isdigit():
        j = int(mezo)
        return x[j] if j < len(x) else None
    return None


def _szur(x, op, ertek) -> bool:
    if op == "==":
        return _laza_egyenlo(x, ertek)
    if op == "!=":
        return not _laza_egyenlo(x, ertek)
    if op == "contains":
        return isinstance(ertek, str) and szoveg_js(x if x is not None else "").find(ertek) >= 0
    if op in (">", "<", ">=", "<="):
        a, b = szam(x), szam(ertek)
        return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
    return False


def _elem(v) -> bool:
    return isinstance(v, dict) and v.get("type") == "element" and "typeName" in v


def elemez(forras: str, konyvtar: Konyvtar | None = None) -> Eredmeny:
    """A program (kerítéssel vagy anélkül) → az kiértékelt fa. Sosem dob: a hibás utasítás kimarad, a hiba listában."""
    k = konyvtar or kabin_konyvtar()
    prog = program_szoveg(forras)
    u: dict[str, tuple] = {}
    sorrend: list[str] = []
    allapot_decl: dict[str, tuple] = {}
    hibak: list[dict] = []
    for st in utasitasok(tokenek(prog)):
        if len(st) < 3 or st[0].t not in ("nev", "allapot") or not (st[1].t == "op" and st[1].v == "="):
            continue
        try:
            e = _Elemzo(_lezar(st[2:]))
            fa = e.kif()
        except (_Hiba, RecursionError) as ex:
            hibak.append({"code": "parse-error", "statementId": str(st[0].v), "message": str(ex)})
            continue
        nev = str(st[0].v)
        if st[0].t == "allapot":
            allapot_decl[nev] = fa
            continue
        u[nev] = fa
        if nev in sorrend:
            sorrend.remove(nev)
        sorrend.append(nev)
    # állapot-alapértékek (egyszer, az addig deklaráltakkal)
    allapot: dict = {}
    for nev, fa in allapot_decl.items():
        try:
            allapot[nev] = _Kiertekelo(u, k, allapot).ert(fa, {})
        except RecursionError:
            allapot[nev] = None
    ki = _Kiertekelo(u, k, allapot)
    ki.hibak = hibak
    belepo = "root" if "root" in u else None
    if belepo is None and k.gyoker:
        for nev in sorrend:
            if u[nev][0] == "hivas" and u[nev][1] == k.gyoker:
                belepo = nev
                hibak.append({"code": "no-root", "fatal": False})
                break
    gyoker = None
    if belepo is not None:
        try:
            ki.aktualis = belepo
            ki.elert.add(belepo)
            ki.verem.append(belepo)
            v = ki.ert(u[belepo], {})
            ki.verem.pop()
            gyoker = v if _elem(v) else None
        except RecursionError:
            hibak.append({"code": "runtime-error", "statementId": belepo, "message": "túl mély"})
        if gyoker is None:
            hibak.append({"code": "no-root", "fatal": True})
    elif sorrend:
        hibak.append({"code": "no-root", "fatal": True})
    arvak = [n for n in sorrend if n not in ki.elert] if belepo else []
    return Eredmeny(_normal(gyoker) if gyoker else None, hibak, sorted(ki.feloldatlan), arvak, _normal(allapot))


def bejar(n, fv) -> None:
    """A fa minden eleme (mélységi sorrendben) — a tartalék, a kép és a kapu ezt járja be."""
    if isinstance(n, list):
        for x in n:
            bejar(x, fv)
    elif _elem(n):
        fv(n)
        for v in n["props"].values():
            bejar(v, fv)
    elif isinstance(n, dict) and "steps" not in n:
        for v in n.values():
            bejar(v, fv)
