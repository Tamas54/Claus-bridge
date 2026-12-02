"""OPENUI → KÉP ÉS ADAT A STUDIÓNAK, MINŐSÉGKAPUVAL (2026-12-02) — böngésző nélkül, a szerveren.

MIÉRT
-----
A Kommandant (12-02): „és a stúdióba mehessen anyagként is, ha szép!” A kabinban kirajzolt blokk (diagram, táblázat,
kártya, idővonal) diasorba, dokumentumba, videóba mehessen: tiszta, nagy felbontású KÉP (PNG + SVG, világos és sötét
téma) és mellé az ADAT. A mérce a „főnök diasora mindig lenyűgöző” szabály: ami csúnya, az nem megy át csendben.
A Railway-gépen nincs böngésző és node: a kép matplotlibbel készül (a requirements-ben már benne van), a kabin betűjével
(Atkinson Hyperlegible Next — a woff2-ből a fontTools ad TTF-et, egyszer, a gyorsítótárba) és színeivel (app.css).

HOGYAN
------
1. `openui_lang.elemez` → a fa; a függőleges szakaszok (fejléc, KPI-sor, diagram, táblázat, összevetés, idővonal,
   lista, szöveg, kiemelés); a gomb és az űrlap nem kerül a képre (interaktív — a minőségjelentés kimondja).
2. Rajz hüvelykben számolt, pontos elrendezéssel (13,33" széles = 16:9 dia szélessége; a PNG 150 dpi → 2000 px).
   Minden kiírt szöveg a saját „dobozával” (cella, csempe, ábra) együtt kerül a nyilvántartásba.
3. MINŐSÉGKAPU (`kapu`): kirajzolódott és nem üres (a háttértől eltérő képpontok aránya), nincs kilógó vagy levágott
   felirat (minden szöveg a doboza belsejében; a tengelyfeliratok nem fedik egymást), olvasható (betűméret ≥ 10 pt, a
   WCAG-kontraszt ≥ 4,5, nagy betűnél ≥ 3), a diagramnak címe és egysége van.
4. Ha a kapu bukik, EGYSZER javít (tengelyfelirat döntése és tördelése, cellatördelés, cím tördelése, a hiányzó
   címet a kártya fejlécéből), újrarajzol és újramér; ha így sem jó, az eredmény kimondja, mi a baj (`ok: False`).

MIT AD
------
`export(forras, tema)` → {ok, png, svg, adat, minoseg: {ok, hibak, javitva, kihagyva}, meret, cim};
`adatok(fa)` → a diagramok és táblázatok adatai (a Studio natív diagramjához is: kategóriák + sorozatok).
"""
from __future__ import annotations

import io
import logging
import math
import pathlib
import tempfile
import textwrap
import threading

import openui_lang as L
from openui_bekotes import hu_szam, _legjobb

logger = logging.getLogger("openui_kep")

SZELESSEG = 13.333            # hüvelyk (16:9 dia)
MARGO = 0.45
DPI_PNG = 150
MIN_PONT = 10.0
KONTRASZT_KICSI, KONTRASZT_NAGY = 4.5, 3.0
URES_ARANY = 0.003            # ennél kevesebb nem-háttér képpont: üres kép

#: a kabin színei (static/app/app.css, a „solidus” bőr) — a diagram-paletta a négy állapotszínből és az aranyból
TEMAK = {
    "vilagos": {"bg": "#ffffff", "card": "#ffffff", "card2": "#e8ebf4", "zebra": "#f5f6fb", "ink": "#141a2d",
                "ink2": "#454e6b", "ink3": "#5a6380", "hair": "#d7dbe7", "accent": "#7d5800", "accent_bg": "#fbf1d6",
                "done": "#14774a", "problem": "#b3261e", "working": "#2647c0",
                "paletta": ["#2647c0", "#7d5800", "#14774a", "#8b2c82", "#b3261e", "#626b88"]},
    "sotet": {"bg": "#121a2e", "card": "#1a2440", "card2": "#222e50", "zebra": "#1e2948", "ink": "#eef1f8",
              "ink2": "#b6bed4", "ink3": "#a3abc4", "hair": "#2d3a5e", "accent": "#e6b84a", "accent_bg": "#3a3220",
              "done": "#62d6a0", "problem": "#ff9288", "working": "#93b2ff",
              "paletta": ["#e6b84a", "#93b2ff", "#62d6a0", "#e29ad8", "#ff9288", "#a9c0ff"]},
}
_BETU_ZAR = threading.Lock()
_BETU: dict = {}


def _betu() -> str:
    """Az Atkinson Hyperlegible Next két példánya (400, 700) TTF-ként a matplotlibnek; hiba esetén DejaVu Sans."""
    with _BETU_ZAR:
        if "csalad" in _BETU:
            return _BETU["csalad"]
        csalad = "DejaVu Sans"
        try:
            from fontTools.ttLib import TTFont
            from fontTools.varLib import instancer
            from matplotlib import font_manager as fm
            forras = pathlib.Path(__file__).parent / "static" / "app" / "atkinson-next.woff2"
            hely = pathlib.Path(tempfile.gettempdir()) / "bridge-openui-betu"
            hely.mkdir(parents=True, exist_ok=True)
            for w in (400, 700):
                ut = hely / f"atkinson-next-{w}.ttf"
                if not ut.exists():
                    f = TTFont(str(forras))
                    f.flavor = None
                    g = instancer.instantiateVariableFont(f, {"wght": w})
                    g["OS/2"].usWeightClass = w
                    g.save(str(ut))
                fm.fontManager.addfont(str(ut))
            csalad = "Atkinson Hyperlegible Next"
        except Exception as e:  # noqa: BLE001 — betű nélkül is rajzol (a jelentés kimondja)
            logger.warning("openui_kep: az Atkinson-betű nem tölthető (%s) — DejaVu Sans", e)
        _BETU["csalad"] = csalad
        return csalad


# ══ 1. ADAT ═════════════════════════════════════════════════════════════════════════════════════════════════════

def adatok(fa) -> list[dict]:
    """A blokk adatai: diagramonként a kategóriák + sorozatok, táblázatonként a fejléc + sorok (a Studio natív
    diagramjához, táblázatához is jó)."""
    out = []

    def egy(n):
        t, p = n["typeName"], n["props"]
        if t in ("BarChart", "LineChart", "HorizontalBarChart"):
            out.append({"fajta": t, "cim": p.get("title"), "egyseg": p.get("unit"), "kategoriak": p.get("labels") or [],
                        "sorozatok": [{"nev": s["props"].get("category"), "ertekek": s["props"].get("values") or []}
                                      for s in (p.get("series") or []) if L._elem(s)]})
        elif t == "PieChart":
            out.append({"fajta": t, "cim": p.get("title"), "egyseg": p.get("unit"), "kategoriak": p.get("labels") or [],
                        "sorozatok": [{"nev": p.get("title") or "", "ertekek": p.get("values") or []}]})
        elif t == "Table":
            cols = [c["props"] for c in (p.get("columns") or []) if L._elem(c)]
            n_sor = max((len(c.get("data") or []) for c in cols if isinstance(c.get("data"), list)), default=0)
            out.append({"fajta": t, "fejlec": [c.get("label") for c in cols], "egysegek": [c.get("unit") for c in cols],
                        "sorok": [[(c.get("data") or [None] * n_sor)[i] if isinstance(c.get("data"), list)
                                   and i < len(c["data"]) and not L._elem(c["data"][i]) else None for c in cols]
                                  for i in range(n_sor)]})
        elif t == "CompareTable":
            out.append({"fajta": t, "tetelek": p.get("items") or [], "legjobb": p.get("best"),
                        "sorok": [{"szempont": r["props"].get("label"), "ertekek": r["props"].get("values") or [],
                                   "jobb": r["props"].get("better"), "egyseg": r["props"].get("unit")}
                                  for r in (p.get("rows") or []) if L._elem(r)]})
        elif t == "Stat":
            out.append({"fajta": t, "cimke": p.get("label"), "ertek": p.get("value"), "egyseg": p.get("unit"),
                        "valtozas": p.get("delta")})
        elif t == "Timeline":
            out.append({"fajta": t, "esemenyek": [{k: it["props"].get(k) for k in ("date", "title", "details", "status")}
                                                  for it in (p.get("items") or []) if L._elem(it)]})
    L.bejar(fa, egy)
    return out


# ══ 2. SZAKASZOK ════════════════════════════════════════════════════════════════════════════════════════════════

def szakaszok(fa) -> tuple[list[dict], list[str], str | None]:
    """A fa függőleges szakaszai, a kihagyott (interaktív) elemek, és a blokk címe (az első CardHeader)."""
    out, kihagy, cim = [], [], []

    def jar(n, kartya_cim=None):
        if isinstance(n, list):
            for x in n:
                jar(x, kartya_cim)
            return
        if not L._elem(n):
            if isinstance(n, str) and n.strip():
                out.append({"f": "szoveg", "szoveg": n, "meret": "default"})
            return
        t, p = n["typeName"], n["props"]
        if t == "Card":
            gy = p.get("children") or []
            fej = next((x["props"].get("title") for x in gy if L._elem(x) and x["typeName"] == "CardHeader"), None)
            jar(gy, fej or kartya_cim)
        elif t == "Stack":
            gy = [x for x in (p.get("children") or []) if L._elem(x)]
            if gy and all(x["typeName"] == "Stat" for x in gy):
                out.append({"f": "statsor", "statok": [x["props"] for x in gy]})
            else:
                jar(gy, kartya_cim)
        elif t == "CardHeader":
            if p.get("title") and not cim:
                cim.append(p["title"])
            out.append({"f": "fejlec", "cim": p.get("title") or "", "al": p.get("subtitle") or ""})
        elif t == "Stat":
            out.append({"f": "statsor", "statok": [p]})
        elif t in ("BarChart", "LineChart", "HorizontalBarChart", "PieChart"):
            out.append({"f": "diagram", "t": t, "p": p, "kartya_cim": kartya_cim})
        elif t in ("Table", "CompareTable", "Timeline", "ListBlock", "TagBlock", "Callout"):
            out.append({"f": t, "p": p})
        elif t == "TextContent":
            out.append({"f": "szoveg", "szoveg": str(p.get("text") or ""), "meret": p.get("size") or "default"})
        elif t in ("Form", "Buttons", "Button", "FormControl", "Input", "TextArea", "Select"):
            if t not in kihagy:
                kihagy.append(t)
    jar(fa)
    return out, kihagy, (cim[0] if cim else None)


# ══ 3. RAJZ ═════════════════════════════════════════════════════════════════════════════════════════════════════

class _Rajz:
    """Egy rajzolás állapota: a figura, a nyilvántartott szövegek (dobozzal és háttérrel), a diagramok."""

    def __init__(self, tema: str, beall: dict):
        import matplotlib
        matplotlib.use("Agg", force=False)
        self.plt = __import__("matplotlib.pyplot", fromlist=["pyplot"])
        self.T = TEMAK[tema]
        self.b = beall
        self.csalad = _betu()
        self.szovegek: list[dict] = []      # {"a": artist, "doboz": (x0,y0,x1,y1) hüvelyk, "hatter": szín, "nev": …}
        self.diagramok: list[dict] = []
        self.hibak_elore: list[str] = []

    # ── méretbecslés (hüvelyk) ──
    def magassag(self, sz: dict) -> float:
        f = sz["f"]
        if f == "fejlec":
            sorok = len(textwrap.wrap(sz.get("cim") or "", self.b["cim_tord"])) if self.b.get("cim_tord") else 1
            return 0.45 * sorok + (0.35 if sz.get("al") else 0.1)
        if f == "statsor":
            return 1.55
        if f == "diagram":
            return 4.6 + (1.1 if self.b.get("forgat") else 0.0)
        if f == "Table":
            sorok = self._tabla_sorok(sz["p"])
            return 0.2 + sum(self._sor_magassag(r) for r in sorok)
        if f == "CompareTable":
            return 0.2 + 0.46 * (1 + len([r for r in sz["p"].get("rows") or [] if L._elem(r)]))
        if f == "Timeline":
            return 0.15 + 0.62 * len([x for x in sz["p"].get("items") or [] if L._elem(x)])
        if f == "ListBlock":
            return 0.15 + 0.42 * len([x for x in sz["p"].get("items") or [] if L._elem(x)])
        if f == "TagBlock":
            return 0.55
        if f == "Callout":
            return 0.95
        if f == "szoveg":
            sorok = textwrap.wrap(sz["szoveg"], 120) or [""]
            return 0.12 + 0.3 * len(sorok)
        return 0.0

    def _tabla_sorok(self, p) -> list[list[str]]:
        cols = [c["props"] for c in (p.get("columns") or []) if L._elem(c)]
        fej = [str(c.get("label") or "") + (f" ({c['unit']})" if c.get("unit") else "") for c in cols]
        adat = [c.get("data") if isinstance(c.get("data"), list) else [] for c in cols]
        n = max((len(d) for d in adat), default=0)
        sorok = [fej] + [[self._cella(d[i]) if i < len(d) else "" for d in adat] for i in range(min(n, 40))]
        tord = self.b.get("cella_tord")
        if tord:
            sorok = [[("\n".join(textwrap.wrap(c, tord[j], break_long_words=True)) or c) if j < len(tord) else c
                      for j, c in enumerate(r)] for r in sorok]
        return sorok

    @staticmethod
    def _sor_magassag(r: list[str]) -> float:
        return 0.42 + 0.24 * (max((c.count("\n") for c in r), default=0))

    @staticmethod
    def _cella(v) -> str:
        if L._elem(v):
            from openui_bekotes import _cella
            return _cella(v)
        return hu_szam(v) if not isinstance(v, str) else v

    # ── szöveg nyilvántartással ──
    def szoveg(self, ax, x, y, s, *, meret=12.0, suly="normal", szin=None, ha="left", va="center", doboz=None,
               hatter=None, nev="", **kw):
        a = ax.text(x, y, s, fontsize=meret, fontweight=suly, color=szin or self.T["ink"], ha=ha, va=va,
                    family=self.csalad, transform=kw.pop("transform", ax.transAxes), **kw)
        self.szovegek.append({"a": a, "doboz": doboz, "hatter": hatter or self.T["card"], "nev": nev or s[:40],
                              "meret": meret})
        return a

    def ax(self, fig, y_felso: float, magas: float, x0: float = MARGO, szeles: float | None = None, tengely=False):
        H = self.H
        w = szeles if szeles is not None else SZELESSEG - 2 * MARGO
        a = fig.add_axes([x0 / SZELESSEG, (H - y_felso - magas) / H, w / SZELESSEG, magas / H])
        if not tengely:
            a.set_axis_off()
            a.set_xlim(0, 1)
            a.set_ylim(0, 1)
        return a, (x0, H - y_felso - magas, x0 + w, H - y_felso)

    # ── a teljes kép ──
    def rajzol(self, szak: list[dict]):
        plt = self.plt
        T = self.T
        magassagok = [self.magassag(s) for s in szak]
        koz = 0.22
        self.H = H = max(1.5, MARGO * 2 + sum(magassagok) + koz * max(0, len(szak) - 1))
        fig = plt.figure(figsize=(SZELESSEG, H), facecolor=T["bg"])
        fig.patches.append(self.plt.Rectangle((0, 0), 1, 1, transform=fig.transFigure, facecolor=T["bg"], zorder=-10))
        y = MARGO
        for s, m in zip(szak, magassagok):
            getattr(self, "_r_" + s["f"].lower())(fig, s, y, m)
            y += m + koz
        self.fig = fig
        return fig

    def _r_fejlec(self, fig, s, y, m):
        ax, d = self.ax(fig, y, m)
        meret = 24.0 * self.b.get("cim_szorzo", 1.0)
        cim = s["cim"]
        if self.b.get("cim_tord"):
            cim = "\n".join(textwrap.wrap(cim, self.b["cim_tord"]))
        self.szoveg(ax, 0, 1.0, cim, meret=meret, suly="bold", va="top", doboz=d, hatter=self.T["bg"], nev="cím")
        if s.get("al"):
            self.szoveg(ax, 0, 0.0, s["al"], meret=14, szin=self.T["ink2"], va="bottom", doboz=d, hatter=self.T["bg"])

    def _r_statsor(self, fig, s, y, m):
        statok = s["statok"][:4]
        n = len(statok)
        szel = (SZELESSEG - 2 * MARGO - 0.3 * (n - 1)) / max(n, 1)
        for i, p in enumerate(statok):
            x0 = MARGO + i * (szel + 0.3)
            ax, d = self.ax(fig, y, m, x0=x0, szeles=szel)
            ax.add_patch(self.plt.Rectangle((0, 0), 1, 1, transform=ax.transAxes, facecolor=self.T["card2"],
                                            edgecolor="none", zorder=0))
            belso = (d[0] + 0.15, d[1] + 0.08, d[2] - 0.15, d[3] - 0.08)
            self.szoveg(ax, 0.06, 0.82, str(p.get("label") or ""), meret=13, szin=self.T["ink2"], doboz=belso,
                        hatter=self.T["card2"])
            ertek = hu_szam(p.get("value")) + (f" {p['unit']}" if p.get("unit") else "")
            self.szoveg(ax, 0.06, 0.45, ertek, meret=30 * self.b.get("stat_szorzo", 1.0), suly="bold", doboz=belso,
                        hatter=self.T["card2"], nev="KPI-érték")
            if p.get("delta"):
                szin = {"up": self.T["done"], "down": self.T["problem"]}.get(p.get("trend"), self.T["ink2"])
                self.szoveg(ax, 0.06, 0.14, str(p["delta"]), meret=12.5, szin=szin, doboz=belso, hatter=self.T["card2"])

    def _r_diagram(self, fig, s, y, m):
        T, p, t = self.T, s["p"], s["t"]
        x0 = MARGO + (0.0 if t == "PieChart" else 0.75)
        szel = SZELESSEG - 2 * MARGO - (0.0 if t == "PieChart" else 0.75)
        also = 1.7 if self.b.get("forgat") else 0.6          # hely a tengelyfeliratoknak az ábra alatt
        ax, d = self.ax(fig, y + 0.55, m - 0.55 - also, x0=x0, szeles=szel, tengely=True)
        szakasz = (0.0, self.H - y - m, SZELESSEG, self.H - y)
        ax.set_facecolor(T["bg"])
        cim = p.get("title") or (s.get("kartya_cim") if self.b.get("cim_kartyabol") else None)
        egyseg = p.get("unit")
        self.diagramok.append({"t": t, "cim": cim, "egyseg": egyseg, "ax": ax})
        cim_s = (cim or "") + (f" ({egyseg})" if egyseg else "")
        if self.b.get("cim_tord"):
            cim_s = "\n".join(textwrap.wrap(cim_s, self.b["cim_tord"]))
        cax, cd = self.ax(fig, y, 0.5)
        if cim_s:
            self.szoveg(cax, 0, 0.5, cim_s, meret=17, suly="bold", doboz=cd, hatter=T["bg"], nev="diagramcím")
        cimkek = [str(c) for c in (p.get("labels") or [])]
        tord = self.b.get("tengely_tord")
        if tord:
            cimkek = ["\n".join(textwrap.wrap(c, tord, break_long_words=True)) for c in cimkek]
        for sp in ax.spines.values():
            sp.set_color(T["hair"])
        ax.tick_params(colors=T["ink2"], labelsize=12)
        for lab in ax.get_xticklabels() + ax.get_yticklabels():
            lab.set_family(self.csalad)
        from matplotlib.ticker import FuncFormatter
        fmt = FuncFormatter(lambda v, _p: hu_szam(round(v, 2)))
        if t == "PieChart":
            ertek = [float(v) for v in (p.get("values") or []) if isinstance(v, (int, float))]
            if ertek and sum(ertek) > 0:
                ek, sz = ax.pie(ertek, labels=None, colors=T["paletta"][:len(ertek)] * 3, startangle=90,
                                counterclock=False, wedgeprops={"width": 0.42 if p.get("variant") == "donut" else 1,
                                                                "edgecolor": T["bg"]})
                ax.set_aspect("equal")
                ossz = sum(ertek)
                leg = ax.legend(ek, [f"{c} — {hu_szam(v)} ({hu_szam(round(100 * v / ossz, 1))}%)"
                                     for c, v in zip(cimkek, ertek)], loc="center left", bbox_to_anchor=(1.0, 0.5),
                                frameon=False, labelcolor=T["ink"], prop={"family": self.csalad, "size": 13})
                for tx in leg.get_texts():
                    self.szovegek.append({"a": tx, "doboz": (0, 0, SZELESSEG, self.H), "hatter": T["bg"],
                                          "nev": "jelmagyarázat", "meret": 13})
            ax.set_xlim(-1.2, 1.2)
            ax.set_ylim(-1.2, 1.2)
            self.tengely_cimkek = []
            return
        sorozatok = [x["props"] for x in (p.get("series") or []) if L._elem(x)]
        n, k = len(cimkek), max(len(sorozatok), 1)
        idx = list(range(n))
        if t == "LineChart":
            for j, sr in enumerate(sorozatok):
                v = [float(x) if isinstance(x, (int, float)) else math.nan for x in (sr.get("values") or [])][:n]
                ax.plot(idx[:len(v)], v, color=T["paletta"][j % 6], linewidth=3, marker="o", markersize=6,
                        label=sr.get("category"))
            ax.set_xticks(idx)
            ax.set_xticklabels(cimkek)
            ax.yaxis.set_major_formatter(fmt)
        else:
            vizsz = t == "HorizontalBarChart"
            halmoz = p.get("variant") == "stacked"
            szel_b = 0.72 / (1 if halmoz else k)
            alap = [0.0] * n
            for j, sr in enumerate(sorozatok):
                v = [float(x) if isinstance(x, (int, float)) else 0.0 for x in (sr.get("values") or [])][:n]
                v += [0.0] * (n - len(v))
                pos = [i + (0 if halmoz else (j - (k - 1) / 2) * szel_b) for i in idx]
                if vizsz:
                    rud = ax.barh(pos, v, height=szel_b, left=alap if halmoz else None, color=T["paletta"][j % 6],
                                  label=sr.get("category"))
                else:
                    rud = ax.bar(pos, v, width=szel_b, bottom=alap if halmoz else None, color=T["paletta"][j % 6],
                                 label=sr.get("category"))
                if halmoz:
                    alap = [a + b for a, b in zip(alap, v)]
                if k == 1 and n <= 14:
                    for r_, ertek in zip(rud, v):
                        if vizsz:
                            xx, yy, ha, va = r_.get_width(), r_.get_y() + r_.get_height() / 2, "left", "center"
                        else:
                            xx, yy, ha, va = r_.get_x() + r_.get_width() / 2, r_.get_height(), "center", "bottom"
                        a = ax.annotate(" " + hu_szam(ertek) + " " if vizsz else hu_szam(ertek), (xx, yy),
                                        xytext=(0, 4 if not vizsz else 0), textcoords="offset points", ha=ha, va=va,
                                        fontsize=12, color=T["ink"], family=self.csalad, annotation_clip=False)
                        self.szovegek.append({"a": a, "doboz": d, "hatter": T["bg"], "nev": "értékcímke", "meret": 12})
            if vizsz:
                ax.set_yticks(idx)
                ax.set_yticklabels(cimkek)
                ax.invert_yaxis()
                ax.xaxis.set_major_formatter(fmt)
                ax.margins(x=0.14)
            else:
                ax.set_xticks(idx)
                ax.set_xticklabels(cimkek)
                ax.yaxis.set_major_formatter(fmt)
                ax.margins(y=0.14)
        if self.b.get("forgat") and t != "HorizontalBarChart":
            for lab in ax.get_xticklabels():
                lab.set_rotation(30)
                lab.set_ha("right")
        ax.grid(axis="x" if t == "HorizontalBarChart" else "y", color=T["hair"], linewidth=0.8)
        ax.set_axisbelow(True)
        if k > 1:
            leg = ax.legend(frameon=False, labelcolor=T["ink"], prop={"family": self.csalad, "size": 12}, loc="best")
            for tx in leg.get_texts():
                self.szovegek.append({"a": tx, "doboz": d, "hatter": T["bg"], "nev": "jelmagyarázat", "meret": 12})
        if p.get("xLabel"):
            ax.set_xlabel(p["xLabel"], color=T["ink2"], fontsize=12, family=self.csalad)
        # a tengelyfeliratok: a diagram szakaszán belül kell maradniuk (nem lóghatnak a következőbe), és nem fedhetik
        # egymást
        for lab in (ax.get_yticklabels() if t == "HorizontalBarChart" else ax.get_xticklabels()):
            self.szovegek.append({"a": lab, "doboz": szakasz, "hatter": T["bg"], "nev": "tengelyfelirat", "meret": 12,
                                  "tengely": id(ax), "vizszintes": t != "HorizontalBarChart"})

    def _tabla(self, fig, y, m, sorok: list[list[str]], jobbra: list[bool], kiemel: dict | None = None):
        T = self.T
        ax, d = self.ax(fig, y, m)
        oszlop = len(sorok[0]) if sorok else 0
        if not oszlop:
            return
        # oszlopszélesség a tartalom hosszából (karakter), legalább 8%
        hossz = [max(max((len(x) for x in sorok[r][j].split("\n")), default=0) for r in range(len(sorok)))
                 for j in range(oszlop)]
        osszes = sum(max(h, 4) for h in hossz)
        aranyok = [max(max(h, 4) / osszes, 0.08) for h in hossz]
        s_ = sum(aranyok)
        aranyok = [a / s_ for a in aranyok]
        teljes_m = sum(self._sor_magassag(r) for r in sorok)
        y_rel = 1.0
        for ri, r in enumerate(sorok):
            mh = self._sor_magassag(r) / teljes_m
            hatter = T["card2"] if ri == 0 else (T["zebra"] if ri % 2 == 0 else T["card"])
            ax.add_patch(self.plt.Rectangle((0, y_rel - mh), 1, mh, transform=ax.transAxes, facecolor=hatter,
                                            edgecolor="none", zorder=0))
            x_rel = 0.0
            for j, c in enumerate(r):
                w = aranyok[j]
                cella = (d[0] + x_rel * (d[2] - d[0]) + 0.04, d[1] + (y_rel - mh) * (d[3] - d[1]),
                         d[0] + (x_rel + w) * (d[2] - d[0]) - 0.04, d[1] + y_rel * (d[3] - d[1]))
                kiem = kiemel and kiemel.get((ri, j))
                hb = T["accent_bg"] if kiem else hatter
                if kiem:
                    ax.add_patch(self.plt.Rectangle((x_rel, y_rel - mh), w, mh, transform=ax.transAxes,
                                                    facecolor=hb, edgecolor="none", zorder=0.5))
                jobb = j < len(jobbra) and jobbra[j]
                self.szoveg(ax, x_rel + (w - 0.012 if jobb else 0.012), y_rel - mh / 2, c,
                            meret=13 * self.b.get("tabla_szorzo", 1.0), suly="bold" if ri == 0 or kiem else "normal",
                            szin=T["ink"] if ri else T["ink2"], ha="right" if jobb else "left", doboz=cella, hatter=hb,
                            nev=f"cella {ri}/{j}", linespacing=1.15)
                x_rel += w
            y_rel -= mh

    def _r_table(self, fig, s, y, m):
        p = s["p"]
        cols = [c["props"] for c in (p.get("columns") or []) if L._elem(c)]
        self._tabla(fig, y, m, self._tabla_sorok(p), [c.get("type") == "number" for c in cols])

    def _r_comparetable(self, fig, s, y, m):
        p = s["p"]
        tetelek = [str(x) for x in (p.get("items") or [])]
        legjobb_nev = p.get("best")
        sorok = [["Szempont"] + [t + (" (javasolt)" if t == legjobb_nev else "") for t in tetelek]]
        kiemel = {}
        for ri, r in enumerate([x["props"] for x in (p.get("rows") or []) if L._elem(x)], start=1):
            ert = r.get("values") or []
            lj = _legjobb(ert, r.get("better"))
            sorok.append([str(r.get("label") or "") + (f" ({r['unit']})" if r.get("unit") else "")]
                         + [self._cella(ert[i]) if i < len(ert) else "–" for i in range(len(tetelek))])
            if lj is not None:
                kiemel[(ri, lj + 1)] = True
        tord = self.b.get("cella_tord")
        if tord:
            sorok = [[("\n".join(textwrap.wrap(c, tord[j], break_long_words=True)) or c) if j < len(tord) else c
                      for j, c in enumerate(r)] for r in sorok]
        self._tabla(fig, y, m, sorok, [False] + [True] * len(tetelek), kiemel)

    def _r_timeline(self, fig, s, y, m):
        T = self.T
        ax, d = self.ax(fig, y, m)
        tetel = [x["props"] for x in (s["p"].get("items") or []) if L._elem(x)]
        n = max(len(tetel), 1)
        ax.plot([0.012, 0.012], [0.02, 0.98], color=T["hair"], linewidth=3, transform=ax.transAxes)
        for i, it in enumerate(tetel):
            yy = 1 - (i + 0.5) / n
            szin = {"done": T["done"], "current": T["accent"], "next": T["ink3"]}.get(it.get("status"), T["working"])
            ax.plot([0.012], [yy], marker="o", markersize=13, color=szin, transform=ax.transAxes)
            sav = (d[0], d[1] + (1 - (i + 1) / n) * (d[3] - d[1]), d[2], d[1] + (1 - i / n) * (d[3] - d[1]))
            self.szoveg(ax, 0.04, yy + 0.12 / n, str(it.get("date") or ""), meret=12, szin=T["ink2"], doboz=sav,
                        hatter=T["bg"])
            fo = str(it.get("title") or "") + (f" — {it['details']}" if it.get("details") else "")
            self.szoveg(ax, 0.18, yy + 0.12 / n, fo, meret=14, suly="bold" if it.get("status") == "current" else "normal",
                        doboz=sav, hatter=T["bg"], nev="esemény")

    def _r_listblock(self, fig, s, y, m):
        ax, d = self.ax(fig, y, m)
        tetel = [x["props"] for x in (s["p"].get("items") or []) if L._elem(x)]
        n = max(len(tetel), 1)
        for i, it in enumerate(tetel):
            jel = f"{i + 1}." if s["p"].get("variant") == "number" else "•"
            fo = str(it.get("title") or "") + (f" — {it['subtitle']}" if it.get("subtitle") else "")
            self.szoveg(ax, 0.0, 1 - (i + 0.5) / n, f"{jel}  {fo}", meret=14, doboz=d, hatter=self.T["bg"])

    def _r_tagblock(self, fig, s, y, m):
        ax, d = self.ax(fig, y, m)
        self.szoveg(ax, 0.0, 0.5, "   ".join(f"[{t}]" for t in (s["p"].get("tags") or [])), meret=13,
                    szin=self.T["ink2"], doboz=d, hatter=self.T["bg"])

    def _r_callout(self, fig, s, y, m):
        T, p = self.T, s["p"]
        ax, d = self.ax(fig, y, m)
        szin = {"warning": T["accent"], "error": T["problem"], "success": T["done"]}.get(p.get("variant"), T["working"])
        ax.add_patch(self.plt.Rectangle((0, 0), 1, 1, transform=ax.transAxes, facecolor=T["card2"], edgecolor="none"))
        ax.add_patch(self.plt.Rectangle((0, 0), 0.006, 1, transform=ax.transAxes, facecolor=szin, edgecolor="none"))
        self.szoveg(ax, 0.02, 0.68, str(p.get("title") or ""), meret=15, suly="bold", doboz=d, hatter=T["card2"])
        self.szoveg(ax, 0.02, 0.28, str(p.get("description") or ""), meret=13, szin=T["ink"], doboz=d, hatter=T["card2"])

    def _r_szoveg(self, fig, s, y, m):
        ax, d = self.ax(fig, y, m)
        kicsi = str(s.get("meret") or "").startswith("small")
        szoveg = "\n".join(textwrap.wrap(s["szoveg"].replace("**", ""), 120)) or " "
        self.szoveg(ax, 0, 0.5, szoveg, meret=12 if kicsi else 14, szin=self.T["ink2"] if kicsi else self.T["ink"],
                    suly="bold" if "heavy" in str(s.get("meret")) else "normal", doboz=d, hatter=self.T["bg"])


# ══ 4. MINŐSÉGKAPU ══════════════════════════════════════════════════════════════════════════════════════════════

def _rgb(szin: str) -> tuple[float, float, float]:
    from matplotlib.colors import to_rgb
    return to_rgb(szin)


def kontraszt(a: str, b: str) -> float:
    """WCAG 2.1 kontrasztarány két szín között."""
    def lum(c):
        def ch(x):
            return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
        r, g, b_ = _rgb(c)
        return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b_)
    l1, l2 = sorted((lum(a), lum(b)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def kapu(rajz: _Rajz, fa) -> dict:
    """A kép mérése: üres-e, kilóg-e vagy fed-e felirat, olvasható-e, van-e a diagramnak címe és egysége."""
    import numpy as np
    from matplotlib.colors import to_hex
    fig = rajz.fig
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    dpi = fig.dpi
    hibak, jelek = [], {"kilog": [], "atfed": [], "olvas": [], "diagram": []}
    # 1. üres-e
    kep = np.asarray(fig.canvas.buffer_rgba())[..., :3].astype(int)
    hatter = np.array([int(x * 255) for x in _rgb(rajz.T["bg"])])
    arany = float((np.abs(kep - hatter).sum(axis=2) > 30).mean())
    if arany < URES_ARANY:
        hibak.append("a kép üres: nem rajzolódott ki semmi")
    # 2. kilógó / levágott felirat, 3. olvashatóság
    tengelyek: dict[int, list] = {}
    for sz in rajz.szovegek:
        a = sz["a"]
        if not a.get_visible() or not str(a.get_text()).strip():
            continue
        bb = a.get_window_extent(rend)
        x0, y0, x1, y1 = bb.x0 / dpi, bb.y0 / dpi, bb.x1 / dpi, bb.y1 / dpi
        d = sz.get("doboz")
        tur = 0.02
        if d and (x0 < d[0] - tur or x1 > d[2] + tur or y0 < d[1] - tur or y1 > d[3] + tur):
            jelek["kilog"].append(sz["nev"])
        if x0 < -tur or y0 < -tur or x1 > SZELESSEG + tur or y1 > rajz.H + tur:
            if sz["nev"] not in jelek["kilog"]:
                jelek["kilog"].append(sz["nev"])
        meret = float(a.get_fontsize())
        if meret < MIN_PONT:
            jelek["olvas"].append(f"{sz['nev']}: {meret:.0f} pt")
        k = kontraszt(to_hex(a.get_color()), sz["hatter"])
        nagy = meret >= 18 or (meret >= 14 and str(a.get_fontweight()) in ("bold", "700"))
        if k < (KONTRASZT_NAGY if nagy else KONTRASZT_KICSI):
            jelek["olvas"].append(f"{sz['nev']}: kontraszt {k:.1f}")
        if sz.get("tengely") is not None:
            tengelyek.setdefault(sz["tengely"], []).append((x0, y0, x1, y1, sz.get("vizszintes")))
    for dobozok in tengelyek.values():
        dobozok.sort()
        for (a0, b0, a1, b1, vizsz), (c0, d0, c1, d1, _v) in zip(dobozok, dobozok[1:]):
            if (vizsz and c0 < a1 - 0.01) or (not vizsz and min(b1, d1) - max(b0, d0) > 0.01 and c0 < a1):
                jelek["atfed"].append("tengelyfelirat")
                break
    for dg in rajz.diagramok:
        if not dg.get("cim"):
            jelek["diagram"].append(f"{dg['t']}: nincs címe")
        if not dg.get("egyseg") and dg["t"] != "PieChart":
            jelek["diagram"].append(f"{dg['t']}: nincs egysége")
        elif not dg.get("egyseg"):
            jelek["diagram"].append(f"{dg['t']}: nincs egysége")
    if jelek["kilog"]:
        hibak.append("kilógó vagy levágott felirat: " + ", ".join(dict.fromkeys(jelek["kilog"]))[:300])
    if jelek["atfed"]:
        hibak.append("egymásra csúszó tengelyfeliratok")
    if jelek["olvas"]:
        hibak.append("nehezen olvasható: " + ", ".join(dict.fromkeys(jelek["olvas"]))[:300])
    for h in jelek["diagram"]:
        hibak.append("a diagramnak " + h.split(": ", 1)[1] + f" ({h.split(':')[0]})")
    return {"ok": not hibak, "hibak": hibak, "jelek": jelek, "tartalom_arany": round(arany, 4)}


def _javitas(m: dict, rajz: _Rajz) -> tuple[dict, list[str]]:
    """Egy javító kör beállításai a kapu jelei szerint, és hogy mit javított (a jelentésbe)."""
    b, mit = dict(rajz.b), []
    j = m["jelek"]
    if j["atfed"] or any(n == "tengelyfelirat" for n in j["kilog"]):
        b["forgat"] = True
        b["tengely_tord"] = 14
        mit.append("tengelyfeliratok döntve és tördelve")
    if any(n.startswith("cella") for n in j["kilog"]):
        b["cella_tord"] = None   # a tábla rajzolásakor számoljuk (lent)
        b["_cella_jav"] = True
        mit.append("táblázatcellák tördelve")
    if any(n in ("cím", "diagramcím") for n in j["kilog"]):
        b["cim_tord"] = 60
        b["cim_szorzo"] = 0.85
        mit.append("cím tördelve")
    if "KPI-érték" in j["kilog"]:
        b["stat_szorzo"] = 0.7
        mit.append("KPI-érték kisebb betűvel")
    if any("nincs címe" in h for h in j["diagram"]):
        b["cim_kartyabol"] = True
        mit.append("a diagram címe a kártya fejlécéből")
    return b, mit


# ══ 5. EXPORT ═══════════════════════════════════════════════════════════════════════════════════════════════════

def _rajzolj(szak, tema, beall):
    r = _Rajz(tema, beall)
    if beall.get("_cella_jav"):
        # a táblázat oszlopai karakterkorlátot kapnak: a teljes szélesség arányában (13 pt ≈ 0,105" / jel)
        beall = dict(beall)
        for s in szak:
            if s["f"] in ("Table", "CompareTable"):
                n_oszlop = len([c for c in (s["p"].get("columns") or s["p"].get("items") or [])]) + (
                    1 if s["f"] == "CompareTable" else 0)
                kapac = max(6, int((SZELESSEG - 2 * MARGO) / max(n_oszlop, 1) / 0.115))
                beall["cella_tord"] = [kapac] * max(n_oszlop, 1)
        r.b = beall
    r.rajzol(szak)
    return r


def export(forras: str, tema: str = "vilagos", *, javit: bool = True) -> dict:
    """A blokk → {ok, png, svg, adat, minoseg, meret, cim}. `ok` csak akkor igaz, ha a minőségkapu átengedte."""
    tema = tema if tema in TEMAK else "vilagos"
    r = L.elemez(forras)
    if not r.gyoker:
        return {"ok": False, "adat": [], "minoseg": {"ok": False, "hibak": ["a blokk nem elemezhető (nincs gyökér)"],
                                                     "javitva": [], "kihagyva": []}}
    szak, kihagy, cim = szakaszok(r.gyoker)
    adat = adatok(r.gyoker)
    if not szak:
        return {"ok": False, "adat": adat, "minoseg": {"ok": False, "hibak": ["nincs a képre tehető elem (csak gomb "
                                                                               "vagy űrlap)"], "javitva": [],
                                                        "kihagyva": kihagy}}
    plt = __import__("matplotlib.pyplot", fromlist=["pyplot"])
    rajz = _rajzolj(szak, tema, {})
    m = kapu(rajz, r.gyoker)
    javitva: list[str] = []
    if not m["ok"] and javit:
        b, javitva = _javitas(m, rajz)
        if javitva:
            plt.close(rajz.fig)
            rajz = _rajzolj(szak, tema, b)
            m = kapu(rajz, r.gyoker)
    png, svg = io.BytesIO(), io.StringIO()
    try:
        rajz.fig.savefig(png, format="png", dpi=DPI_PNG, facecolor=rajz.T["bg"])
        import matplotlib
        with matplotlib.rc_context({"svg.fonttype": "path"}):
            rajz.fig.savefig(svg, format="svg", facecolor=rajz.T["bg"])
        meret = (int(round(SZELESSEG * DPI_PNG)), int(round(rajz.H * DPI_PNG)))
    finally:
        plt.close(rajz.fig)
    minoseg = {"ok": m["ok"], "hibak": m["hibak"], "javitva": javitva, "kihagyva": kihagy,
               "betu": rajz.csalad, "tema": tema}
    return {"ok": m["ok"], "png": png.getvalue(), "svg": svg.getvalue(), "adat": adat, "minoseg": minoseg,
            "meret": meret, "cim": cim}
