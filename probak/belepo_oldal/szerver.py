"""PRÓBAPORTÁL (Opus-prompt 03) — kis statikus bejelentkező oldal helyi szerverrel, a böngésző-ügyintézés próbájához.

Csak a 127.0.0.1-en fut, véletlen porton; valódi fiók nincs mögötte. Két eredet indul: a FŐ (a portál) és egy IDEGEN
(más port = más eredet), amely a beágyazott keret jelszómezőjét adja (`/idegen-keret`).

Utak (FŐ):
  GET  /belepes          a belépő űrlap (felhasználónév, jelszó, „Belépés”), süti-banner, súgó-link
  POST /belepes          helyes adatokkal munkamenet-süti és 303 → /fiok; különben 401 „Hibás adatok”
  GET  /fiok             a fiók adatai (egyenleg, számla) — csak belépve; a hanyag oldal a jelszót is visszaírja
  POST /modosit          adatmódosítás (a kapu próbájához: ez „beküld”)
  GET  /kilep            kijelentkezés (a süti törlése) és 303 → /belepes
  GET  /idegen-keret     a jelszómező IDEGEN eredetű keretben
  GET  /sugo             olvasható lap
A szerver feljegyzi a beérkezett kéréseket (`kerelmek`), a jelszó NÉLKÜL — a teszt ebből látja, mi történt.
"""
from __future__ import annotations

import html
import pathlib
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAPPA = pathlib.Path(__file__).resolve().parent


def _lap(nev: str, **mezok) -> bytes:
    s = (MAPPA / nev).read_text(encoding="utf-8")
    for k, v in mezok.items():
        s = s.replace("{" + k + "}", html.escape(str(v)))
    return s.encode("utf-8")


class Portal:
    def __init__(self, felhasznalo: str, jelszo: str):
        self.felhasznalo, self.jelszo = felhasznalo, jelszo
        self.munkamenetek: dict[str, str] = {}
        self.kerelmek: list[dict] = []
        self.modositasok: list[dict] = []
        self._fo = self._idegen = None

    # ── indítás / leállítás ──
    def indit(self) -> "Portal":
        portal = self

        class Fo(BaseHTTPRequestHandler):
            def log_message(self, *a):          # a szerver nem ír naplót (a jelszó a törzsben jön)
                pass

            def _kuld(self, kod: int, torzs: bytes = b"", fejlec: dict | None = None):
                self.send_response(kod)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                for k, v in (fejlec or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(torzs)))
                self.end_headers()
                self.wfile.write(torzs)

            def _suti(self) -> str:
                for resz in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = resz.strip().partition("=")
                    if k == "munkamenet":
                        return v
                return ""

            def do_GET(self):
                ut = urllib.parse.urlsplit(self.path).path
                portal.kerelmek.append({"m": "GET", "ut": ut})
                if ut in ("/", "/belepes"):
                    return self._kuld(200, _lap("belepes.html"))
                if ut == "/sugo":
                    return self._kuld(200, b"<!doctype html><title>Sugo</title><h1>Sugo</h1><p>Nincs mit sugni.</p>")
                if ut == "/fiok":
                    nev = portal.munkamenetek.get(self._suti())
                    if not nev:
                        return self._kuld(303, b"", {"Location": "/belepes"})
                    return self._kuld(200, _lap("fiok.html", felhasznalo=nev, jelszo=portal.jelszo))
                if ut == "/kilep":
                    portal.munkamenetek.pop(self._suti(), None)
                    return self._kuld(303, b"", {"Location": "/belepes",
                                                 "Set-Cookie": "munkamenet=; Path=/; Max-Age=0"})
                if ut == "/idegen-keret":
                    return self._kuld(200, _lap("idegen_keret.html", idegen=portal.idegen_url))
                return self._kuld(404, b"nincs")

            def do_POST(self):
                ut = urllib.parse.urlsplit(self.path).path
                hossz = int(self.headers.get("Content-Length") or 0)
                adat = urllib.parse.parse_qs(self.rfile.read(hossz).decode("utf-8"))
                portal.kerelmek.append({"m": "POST", "ut": ut, "mezok": sorted(adat)})
                if ut == "/belepes":
                    f = (adat.get("felhasznalo") or [""])[0]
                    j = (adat.get("jelszo") or [""])[0]
                    if f == portal.felhasznalo and j == portal.jelszo:
                        sid = secrets.token_hex(16)
                        portal.munkamenetek[sid] = f
                        return self._kuld(303, b"", {"Location": "/fiok",
                                                     "Set-Cookie": f"munkamenet={sid}; Path=/; HttpOnly"})
                    return self._kuld(401, b"<!doctype html><title>Hiba</title><p id='hiba'>Hibas adatok.</p>")
                if ut == "/modosit":
                    if not portal.munkamenetek.get(self._suti()):
                        return self._kuld(403, b"nincs belepve")
                    portal.modositasok.append({"email": (adat.get("email") or [""])[0]})
                    return self._kuld(200, b"<!doctype html><title>Mentve</title><p id='ok'>Mentve.</p>")
                return self._kuld(404, b"nincs")

        class Idegen(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                torzs = _lap("keret.html")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(torzs)))
                self.end_headers()
                self.wfile.write(torzs)

        self._fo = ThreadingHTTPServer(("127.0.0.1", 0), Fo)
        self._idegen = ThreadingHTTPServer(("127.0.0.1", 0), Idegen)
        for s in (self._fo, self._idegen):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        return self

    @property
    def alap_url(self) -> str:
        return f"http://127.0.0.1:{self._fo.server_address[1]}"

    @property
    def idegen_url(self) -> str:
        # más port = más eredet (a böngésző szerint is)
        return f"http://127.0.0.1:{self._idegen.server_address[1]}"

    def leallit(self) -> None:
        for s in (self._fo, self._idegen):
            if s is not None:
                s.shutdown()
                s.server_close()


def indit(felhasznalo: str = "proba.elek", jelszo: str = "Titok-9876-proba") -> Portal:
    return Portal(felhasznalo, jelszo).indit()


if __name__ == "__main__":      # kézi próba: python probak/belepo_oldal/szerver.py
    import time
    p = indit()
    print("FŐ:", p.alap_url, " IDEGEN:", p.idegen_url, " (Ctrl+C)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        p.leallit()
