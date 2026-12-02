"""A KABIN SKILL-MŰVELETEI (2026-12-02, a Hermes-átvétel egyesítése) — az `eljaras_bekotes.kabin_*` HTTP-rétege.

MIÉRT
-----
A skill-gépezet (h1-skill) a Hermes `hermes curator …` parancsai helyett függvényeket adott a kabinnak (telepítés
linkről, zár, kitűzés, archivált skill visszahozása, a skill-napló és egy bejegyzés visszavonása), de a felületre nem
került ki: a Kommandant nem látta, mit archivált a kurátor, és nem tudta egy gombbal visszavonni, amit a tanulókör írt.
„Minden gomb vigyen valahova és vissza”: itt kap mindegyik egy utat, az Eljárások lapon pedig egy gombot.

HOGYAN
------
A `memoria_kabin.py` mintája: a `ui_kabin.py` egy sorral köti be (`API_UTAK += skill_kabin.utak(_vedett, _torzs)`),
minden út a kabin sütis kapuja mögött, a Postgres-munka szálon. A Kommandant keze (`forras = kommandant`): a zárat, a
kitűzést és a visszavonást ő teheti meg (a zárolt skill visszavonását ügynök nem). A kliens: `static/app/skillek.js`.

MIT AD
------
`utak(vedett, torzs)` → a kabin útjai: `/api/ui/skill/allapot`, `naplo`, `visszavon`, `telepit`, `zarol`, `kituz`,
`archivaltak`, `visszahoz`.
"""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse


def _valasz(out) -> JSONResponse:
    return JSONResponse(out, status_code=400 if isinstance(out, dict) and out.get("hiba") else 200)


def allapot(nev: str, *, tar=None) -> dict:
    """Egy skill kabin-állapota: zárolt-e, kitűzött-e, hány bejegyzése van a naplóban."""
    import eljaras_bekotes as EB
    t = tar or EB.tar_()
    b = t.konyvtar.keres(nev, t.hatokor, archivalt=True)
    if b is None:
        return {"hiba": "nincs ilyen skill"}
    rek = b.rekord or {}
    return {"nev": b.nev, "zarolva": bool(rek.get("locked")), "kituzve": bool(rek.get("pinned")),
            "allapot": rek.get("state") or "active", "hasznalat": int(rek.get("use_count") or 0),
            "naplo": len(t.konyvtar.naplo(hatokor=t.hatokor, skill=b.nev, limit=50)) if b.pg else 0,
            "gyoker": b.gyoker}


def utak(vedett, torzs) -> list[tuple]:
    import eljaras_bekotes as EB

    def _q(request, k):
        return str(request.query_params.get(k) or "")

    @vedett
    async def api_allapot(request: Request):
        return _valasz(await asyncio.to_thread(allapot, _q(request, "nev")))

    @vedett
    async def api_naplo(request: Request):
        return JSONResponse({"naplo": await asyncio.to_thread(EB.kabin_naplo, _q(request, "nev"))})

    @vedett
    async def api_visszavon(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(EB.kabin_visszavon, str(b.get("id") or "")))

    @vedett
    async def api_telepit(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(EB.kabin_telepit, str(b.get("url") or ""),
                                               kategoria=str(b.get("kategoria") or "") or None))

    @vedett
    async def api_zarol(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(EB.kabin_zarol, str(b.get("nev") or ""), bool(b.get("zarolva", True))))

    @vedett
    async def api_kituz(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(EB.kabin_kituz, str(b.get("nev") or ""), bool(b.get("kituzve", True))))

    @vedett
    async def api_archivaltak(request: Request):
        return JSONResponse({"archivaltak": await asyncio.to_thread(EB.kabin_archivaltak)})

    @vedett
    async def api_visszahoz(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(EB.kabin_visszahoz, str(b.get("nev") or "")))

    return [
        ("/api/ui/skill/allapot", ["GET"], api_allapot),
        ("/api/ui/skill/naplo", ["GET"], api_naplo),
        ("/api/ui/skill/visszavon", ["POST"], api_visszavon),
        ("/api/ui/skill/telepit", ["POST"], api_telepit),
        ("/api/ui/skill/zarol", ["POST"], api_zarol),
        ("/api/ui/skill/kituz", ["POST"], api_kituz),
        ("/api/ui/skill/archivaltak", ["GET"], api_archivaltak),
        ("/api/ui/skill/visszahoz", ["POST"], api_visszahoz),
    ]
