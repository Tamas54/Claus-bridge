"""ÜGYINTÉZŐ BÖNGÉSZŐ — a motor illesztője (Opus-prompt 03, 2026-11-29).

A MOTOR: a saját brave-mcp `brave_page` eszköze (izolált inkognitó-kontextus munkamenetenként, `keep_session`).
MÉRVE (11-29, helyi próbaportálon, `probak/bongeszo_meres.py`): (a) tartós, egymástól elzárt munkamenet — megvan;
(b) a mező keretének eredete — eddig NEM volt (a szelektor csak a fő keretben talál, de x/y-kattintás után a
szelektor nélküli gépelés idegen keretbe is írt); (c) beírás naplózás nélkül — a brave-mcp naplója tiszta, de a
`write` eredménye a beírt hosszt is visszaadta; (d) élő kép és bevitel — képkocka ~35 ms, x/y-kattintás ~410 ms
helyben: folyamatos videó nincs, képkocka-lekérés és koordinátás bevitel van. A hiányzót a motor repójában pótoltuk
(`~/bravemcpprojekt`, `feat/bongeszo-03-szef`): `inspect` (az elem leírása érték nélkül + a keret eredete),
`write{secret, expect_origin}` (eredet- és fókusz-ellenőrzött titkos gépelés, hossz nélkül), kitakart képernyőkép.
Régi motoron (ahol ezek nincsenek) a belépés ZÁRVA BUKIK: `MotorRegi`.

A SZABÁLYOK ITT (kódban)
------------------------
* A `beir` útja (a széf titka) SEHOL nem kerül naplóba: a motor-kliens az argumentumot nem naplózza, a hibából csak
  a típust mondja; a titkos gépelés a motorban eredet- és fókusz-ellenőrzött (`expect_origin` = a `mezo_eredet`
  által MOST látott eredet, amit a széf a mentett eredettel már összevetett).
* A munkamenet minden szövege, amit a modell kap (pillanatkép, vezérlő-felirat, hiba), a munkamenet titkain megy át
  (`szef.maszkol`) a munkamenet végéig — a belépés és az átvételben beírt jelszó után is.
* A képernyőkép mindig kitakart jelszómezőkkel kér (`mask_secrets`).
* Oldalelemző reguláris kifejezés nincs: az oldalt a modell olvassa (a pillanatkép szöveg + számozott elemek), a
  kapu a motor megfigyeléséből dönt (`ugyintezes.py`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid

import szef

logger = logging.getLogger("bongeszo_illeszto")

HIVAS_IDO_S = 40.0
SZOVEG_MAX = 3500          # a pillanatkép szövege; a teljes pillanatkép ~6–8 ezer jel (kivonat nélkül megy)
ELEM_MAX = 60
CIMKE_MAX = 80


class MotorHiba(RuntimeError):
    """A motor nem érhető el, vagy a válasza értelmezhetetlen. A szöveg titkot nem tartalmaz."""


class MotorRegi(MotorHiba):
    """A motor nem ismeri a 03-as bővítést (inspect / titkos gépelés) — belépés nincs (zárva bukik)."""


class MunkamenetVege(MotorHiba):
    """A motor oldalán a munkamenet lejárt vagy elveszett (tétlen 5 perc, újraindulás)."""


class LepesHiba(RuntimeError):
    """Egy böngésző-lépés nem sikerült. `bizonytalan`: a lépés részben megtörténhetett (nem ismételjük magától)."""

    def __init__(self, uzenet: str, *, bizonytalan: bool = False):
        super().__init__(uzenet)
        self.bizonytalan = bizonytalan


def _tls_ellenoriz() -> bool:
    return (os.environ.get("BONGESZO_MOTOR_TLS") or "1").strip() not in ("0", "ki", "false")


class BravePage:
    """A brave-mcp `brave_page` eszköze JSON-RPC-n (a `server._brave_mcp_call` mintája), DE: az argumentumot (benne a
    titkos gépelés értékét) SEHOL nem naplózza, és a hibából csak a típust és a HTTP-kódot mondja."""

    def __init__(self, url: str | None = None, *, tls_ellenoriz: bool | None = None, ido_s: float = HIVAS_IDO_S):
        self.url = (url if url is not None else (os.environ.get("BONGESZO_MOTOR_URL")
                                                 or os.environ.get("BRAVE_MCP_URL") or "")).strip()
        self.tls = _tls_ellenoriz() if tls_ellenoriz is None else tls_ellenoriz
        self.ido_s = ido_s

    def elerheto(self) -> bool:
        return bool(self.url)

    async def __call__(self, args: dict) -> dict:
        if not self.url:
            raise MotorHiba("nincs böngészőmotor beállítva (BRAVE_MCP_URL)")
        import httpx
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "brave_page", "arguments": args}}
        try:
            async with httpx.AsyncClient(timeout=self.ido_s, verify=self.tls) as c:
                r = await c.post(self.url, json=payload, headers={"User-Agent": "claus-bridge/ugyintezo",
                                                                  "X-Client-Id": "claus-bridge-ugyintezo"})
        except Exception as e:  # noqa: BLE001 — az üzenet csak a típus: a kérés törzse titkot hordozhat
            raise MotorHiba(f"a böngészőmotor nem válaszolt ({type(e).__name__})") from None
        if r.status_code != 200:
            raise MotorHiba(f"a böngészőmotor hibát adott (HTTP {r.status_code})")
        try:
            d = r.json()
            if "error" in d:
                raise MotorHiba(f"a böngészőmotor elutasította a hívást ({str((d['error'] or {}).get('code'))})")
            szoveg = d["result"]["content"][0]["text"]
            out = json.loads(szoveg)
        except MotorHiba:
            raise
        except Exception:  # noqa: BLE001
            raise MotorHiba("a böngészőmotor válasza értelmezhetetlen") from None
        if not isinstance(out, dict):
            raise MotorHiba("a böngészőmotor válasza értelmezhetetlen")
        return out


# ══ A PILLANATKÉP (a lapon belül fut; érték, rejtett mező, jelszó SOHA nem jön ki) ═════════════════════════════════

PILLANATKEP_JS = r"""
(() => {
  const MAXT = %(szoveg)d, MAXE = %(elem)d, MAXC = %(cimke)d;
  const clip = (s, n) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const esc = (v) => (window.CSS && CSS.escape) ? CSS.escape(v) : String(v).replace(/[^\w-]/g, '\\$&');
  const uniq = (sel) => { try { return document.querySelectorAll(sel).length === 1; } catch (_) { return false; } };
  const sel = (el) => {
    if (el.id && uniq('#' + esc(el.id))) return '#' + esc(el.id);
    const tag = el.tagName.toLowerCase();
    for (const a of ['name', 'data-testid', 'aria-label', 'placeholder']) {
      const v = el.getAttribute(a);
      if (v && v.length < 80) { const s = `${tag}[${a}="${String(v).replace(/"/g, '\\"')}"]`; if (uniq(s)) return s; }
    }
    if (tag === 'a' && el.getAttribute('href')) {
      const s = `a[href="${el.getAttribute('href').replace(/"/g, '\\"')}"]`; if (uniq(s)) return s;
    }
    const path = [];
    for (let n = el; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      if (n.id && uniq('#' + esc(n.id))) { path.unshift('#' + esc(n.id)); break; }
      const t = n.tagName.toLowerCase();
      let i = 1; for (let s = n.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === n.tagName) i++;
      path.unshift(`${t}:nth-of-type(${i})`);
    }
    return path.join(' > ');
  };
  const label = (el) => {
    const t = el.tagName.toLowerCase(), ty = (el.getAttribute('type') || '').toLowerCase();
    const btn = t === 'input' && ['submit', 'button', 'reset', 'image'].includes(ty);
    return clip(el.getAttribute('aria-label') || (el.labels && el.labels.length ? el.labels[0].innerText : '')
      || (btn ? el.value : '') || (['input', 'textarea', 'select'].includes(t) ? '' : el.innerText)
      || el.getAttribute('title') || el.getAttribute('placeholder') || el.getAttribute('alt') || '', MAXC);
  };
  const Q = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], [role=tab], ' +
            '[role=checkbox], [role=menuitem], [contenteditable=""], [contenteditable=true], iframe';
  const elemek = [];
  for (const el of document.querySelectorAll(Q)) {
    if (elemek.length >= MAXE) break;
    if (!vis(el)) continue;
    const t = el.tagName.toLowerCase(), ty = (el.getAttribute('type') || '').toLowerCase();
    const e = { n: elemek.length + 1, elem: t + (ty ? `[${ty}]` : ''), felirat: label(el), valaszto: sel(el) };
    if (t === 'a') { try { const u = new URL(el.href); e.cel = u.origin + u.pathname; } catch (_) {} }
    if (t === 'iframe') { try { e.keret = new URL(el.src, location.href).origin; } catch (_) {} }
    if (el.disabled) e.tiltott = true;
    if (ty === 'password') e.jelszo = true;
    elemek.push(e);
  }
  const txt = document.body ? document.body.innerText : '';
  return { cim: document.title, url: location.origin + location.pathname, szoveg: txt.slice(0, MAXT),
           csonka: txt.length > MAXT, elemek };
})()
""" % {"szoveg": SZOVEG_MAX, "elem": ELEM_MAX, "cimke": CIMKE_MAX}


def _ut_nelkul(url: str) -> str:
    """A lap címe a lekérdezés és a horgony nélkül (abban token, kód lehet)."""
    import urllib.parse
    try:
        u = urllib.parse.urlsplit(url or "")
        return f"{u.scheme}://{u.netloc}{u.path}" if u.scheme else ""
    except ValueError:
        return ""


# ══ A MUNKAMENET (egy feladat böngészője; a széf `Bongeszo` protokollja) ════════════════════════════════════════════

class Munkamenet:
    """Egy feladat (beszélgetés) böngészője. A széf `Bongeszo` protokollját valósítja meg (`oldal_url`, `mezo_eredet`,
    `beir`, `kattint`), és az ügynök műveleteit (megnyit, pillanatkép, vizsgál, kitölt, billentyű, görget, vissza, kép,
    zár). Egyszerre egy motorhívás (a motor munkamenete egyszerre egyet visz: `session_busy`)."""

    def __init__(self, motor, *, kulcs: str, forras: dict | None = None):
        self.motor = motor
        self.kulcs = kulcs
        self.forras = dict(forras or {})
        self.id = uuid.uuid4().hex[:12]
        self.sid: str | None = None
        self.url = ""
        self.cim = ""
        self._titkok: list[str] = []
        self._eredet: dict[str, str] = {}
        self.beirt: dict[str, list[dict]] = {}       # lap (út nélkül) → [{mezo, ertek}] — a kapu látja
        self.bizonytalan: dict | None = None         # megszakadt beküldés: amíg a Kommandant meg nem nézi, nincs újabb
        self.atvetel = None                          # ugyintezes.Atvetel, ha a Kommandant kezében van
        self.letrejott = self.utolso = time.time()
        self._zar = asyncio.Lock()

    # ── titkok és maszk ──
    def titok_hozzaad(self, titkok) -> None:
        for t in titkok or []:
            if t and t not in self._titkok:
                self._titkok.append(t)

    def titkok(self) -> list[str]:
        """A munkamenet titkai (másolat) — a megtanult eljárás maszkolásához (eljaras_bekotes.kor_titkai)."""
        return list(self._titkok)

    def maszk(self, szoveg) -> str:
        return szef.maszkol(str(szoveg if szoveg is not None else ""), self._titkok)

    def _maszk_melyen(self, x):
        if isinstance(x, str):
            return self.maszk(x)
        if isinstance(x, list):
            return [self._maszk_melyen(v) for v in x]
        if isinstance(x, dict):
            return {k: self._maszk_melyen(v) for k, v in x.items()}
        return x

    # ── a motorhívás ──
    async def _hiv(self, *, url: str | None = None, actions: list | None = None, formats: list | None = None,
                   **extra) -> dict:
        args: dict = {"formats": list(formats or [])}
        if actions:
            args["actions"] = actions
        args.update(extra)
        async with self._zar:
            if self.sid:
                args["session_id"] = self.sid
                if url:
                    args["url"] = url
            else:
                if not url:
                    raise MunkamenetVege("nincs nyitott oldal — előbb nyisd meg (bongeszo megnyit)")
                args["url"], args["keep_session"] = url, True
            out = await self.motor(args)
            self.utolso = time.time()
            hiba = str(out.get("error") or "")
            if hiba.startswith(("session_lost", "session_not_found")):
                self.sid = None
                raise MunkamenetVege("a böngésző munkamenete lejárt (5 perc tétlenség vagy újraindulás) — nyisd meg "
                                     "újra az oldalt")
            if out.get("session_id"):
                self.sid = out["session_id"]
            if out.get("final_url"):
                uj = _ut_nelkul(out["final_url"])
                if uj != _ut_nelkul(self.url):
                    self._eredet.clear()        # más lap: a régi mező-eredetek nem érvényesek
                self.url = out["final_url"]
            if out.get("title"):
                self.cim = out["title"]
            return out

    @staticmethod
    def _lepes(out: dict, i: int = 0) -> dict:
        ar = out.get("action_results") or []
        r = ar[i] if len(ar) > i and isinstance(ar[i], dict) else {}
        hiba = str(r.get("error") or "")
        if hiba.startswith("unknown action type"):
            raise MotorRegi("a böngészőmotor nem ismeri a 03-as bővítést (inspect, titkos gépelés) — a "
                            "feat/bongeszo-03-szef ág a brave-mcp-ben még nincs élesítve")
        return r

    # ── a széf Bongeszo-protokollja ──
    async def oldal_url(self) -> str:
        out = await self._hiv(actions=[{"type": "inspect", "active": True}])
        self._lepes(out)
        return out.get("final_url") or self.url

    async def mezo_eredet(self, valaszto: str) -> str | None:
        """A mezőt tartalmazó KERET eredete (a motor `inspect`-je szerint), vagy None, ha nincs ilyen mező. Az itt
        látott eredet lesz a titkos gépelés `expect_origin`-je: ha a lap közben máshová megy, a motor nem ír."""
        out = await self._hiv(actions=[{"type": "inspect", "selector": valaszto}])
        r = self._lepes(out)
        if r.get("error") or not r.get("found"):
            return None
        e = r.get("frame_origin") or "null://idegen"
        if r.get("in_main_frame"):
            self._eredet[valaszto] = e
        return e

    async def beir(self, valaszto: str, ertek: str) -> None:
        """A SZÉF útja: titkos gépelés. Az érték se naplóba, se hibába, se eredménybe nem kerül."""
        elvart = self._eredet.get(valaszto)
        if not elvart:
            raise LepesHiba("a mező eredete nincs ellenőrizve — nem írok be")
        out = await self._hiv(actions=[{"type": "write", "selector": valaszto, "text": ertek, "secret": True,
                                        "expect_origin": elvart}])
        r = self._lepes(out)
        if not r.get("ok"):
            raise LepesHiba(f"a privát beírás nem sikerült ({str(r.get('error') or '?')[:80]})",
                            bizonytalan=bool(r.get("uncertain")))

    async def kattint(self, valaszto: str) -> None:
        out = await self._hiv(actions=[{"type": "click", "selector": valaszto}])
        r = self._lepes(out)
        if not r.get("ok"):
            raise LepesHiba(self.maszk(f"a kattintás nem sikerült ({str(r.get('error') or '?')[:120]})"))

    # ── az ügynök műveletei ──
    async def megnyit(self, url: str) -> dict:
        if self.sid:
            out = await self._hiv(actions=[{"type": "navigate", "url": url}])
            r = self._lepes(out)
            if not r.get("ok"):
                return {"ok": False, "hiba": self.maszk(str(r.get("error") or out.get("error") or "?"))}
        else:
            out = await self._hiv(url=url)
            if out.get("error"):
                return {"ok": False, "hiba": self.maszk(str(out["error"]))}
        return {"ok": True, "oldal": _ut_nelkul(self.url), "cim": self.maszk(self.cim)}

    async def pillanatkep(self) -> dict:
        out = await self._hiv(actions=[{"type": "executeJavascript", "script": PILLANATKEP_JS}])
        r = self._lepes(out)
        p = r.get("js_result") if isinstance(r.get("js_result"), dict) else {}
        if not r.get("ok") or not p:
            return {"ok": False, "hiba": self.maszk(str(r.get("error") or "a pillanatkép nem készült el"))}
        return self._maszk_melyen({"ok": True, "oldal": p.get("url") or _ut_nelkul(self.url), "cim": p.get("cim"),
                                   "szoveg": p.get("szoveg") or "", "csonka": bool(p.get("csonka")),
                                   "elemek": p.get("elemek") or []})

    async def vizsgal(self, *, valaszto: str = "", x: float | None = None, y: float | None = None,
                      aktiv: bool = False) -> dict:
        a: dict = {"type": "inspect"}
        if valaszto:
            a["selector"] = valaszto
        elif x is not None and y is not None:
            a["x"], a["y"] = x, y
        else:
            a["active"] = True
        out = await self._hiv(actions=[a])
        r = dict(self._lepes(out))
        r["oldal"] = _ut_nelkul(out.get("final_url") or self.url)
        return self._maszk_melyen(r)

    async def kitolt(self, valaszto: str, szoveg: str, *, mezo: str = "") -> dict:
        """Nem titkos gépelés (pl. keresőszó, dátum). Ami beíródott, a lap feljegyzésébe kerül — a kapu ezt látja
        egy későbbi beküldésnél („a beírt értékek”)."""
        out = await self._hiv(actions=[{"type": "write", "selector": valaszto, "text": szoveg}])
        r = self._lepes(out)
        if not r.get("ok"):
            return {"ok": False, "hiba": self.maszk(str(r.get("error") or "?"))}
        self.beirt.setdefault(_ut_nelkul(self.url), []).append({"mezo": mezo or valaszto, "ertek": szoveg[:200]})
        return {"ok": True, "megtartva": r.get("kept")}

    async def valaszt(self, valaszto: str, ertek: str, *, mezo: str = "") -> dict:
        out = await self._hiv(actions=[{"type": "select", "selector": valaszto, "value": ertek}])
        r = self._lepes(out)
        if not r.get("ok"):
            return {"ok": False, "hiba": self.maszk(str(r.get("error") or "?"))}
        self.beirt.setdefault(_ut_nelkul(self.url), []).append({"mezo": mezo or valaszto,
                                                                 "ertek": str(r.get("selected") or ertek)[:200]})
        return {"ok": True, "kivalasztva": self.maszk(r.get("selected") or ertek)}

    async def billentyu(self, gomb: str) -> None:
        out = await self._hiv(actions=[{"type": "press", "key": gomb}])
        r = self._lepes(out)
        if not r.get("ok"):
            raise LepesHiba(self.maszk(f"a billentyű nem ment át ({str(r.get('error') or '?')[:120]})"))

    async def gorget(self, irany: str = "down") -> dict:
        out = await self._hiv(actions=[{"type": "scroll", "direction": "up" if irany in ("up", "fel") else "down"}])
        r = self._lepes(out)
        return {"ok": bool(r.get("ok"))}

    async def vissza(self) -> dict:
        out = await self._hiv(actions=[{"type": "executeJavascript", "script": "history.back(); true"},
                                       {"type": "wait", "milliseconds": 800}])
        return {"ok": bool(self._lepes(out).get("ok")), "oldal": _ut_nelkul(self.url)}

    async def kep(self, *, minoseg: int = 60) -> dict:
        """Képernyőkép, MINDIG kitakart jelszómezőkkel (a motor `mask_secrets`-e; titok után a motor magától is)."""
        out = await self._hiv(formats=["screenshot"], screenshot={"quality": minoseg, "mask_secrets": True})
        return {"kep": out.get("screenshot"), "oldal": _ut_nelkul(out.get("final_url") or self.url),
                "cim": self.maszk(out.get("title") or self.cim),
                "https": (out.get("final_url") or self.url).startswith("https://")}

    async def gepel_aktivba(self, szoveg: str) -> dict:
        """Az ÁTVÉTEL gépelése (a Kommandant keze): a fókuszban lévő mezőbe. Az eredmény a mező leírása (jelszómező-e,
        milyen eredeten) — a „Elmentsem a széfbe?” ajánlathoz."""
        elotte = await self._hiv(actions=[{"type": "inspect", "active": True}])
        mezo = dict(self._lepes(elotte))
        out = await self._hiv(actions=[{"type": "write", "text": szoveg}])
        r = self._lepes(out)
        return {"ok": bool(r.get("ok")), "mezo": mezo}

    async def kattint_xy(self, x: float, y: float) -> dict:
        out = await self._hiv(actions=[{"type": "click", "x": x, "y": y}])
        return {"ok": bool(self._lepes(out).get("ok"))}

    async def zar(self) -> None:
        if self.sid:
            try:
                await self._hiv(close=True)
            except MotorHiba:
                pass
        self.sid = None
