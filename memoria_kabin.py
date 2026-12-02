"""A KABIN „MEMÓRIA” NÉZETÉNEK VÉGPONTJAI (2026-12-02, Hermes-átvétel 1. hullám) — a `memoria_mag.kabin_*` HTTP-rétege.

MIÉRT
-----
A Kommandant mai videójából (a Hermes tippjei): a memóriafájlok LÁTHATÓK, SZERKESZTHETŐK, NULLÁZHATÓK és MENTHETŐK. A
kabinban ezért egy „Memória” lap: a Rólad (USER) és az ügynökök Jegyzetei (MEMORY) tár, szerkesztés (a Kommandant
mentése zárolja az új és átírt bejegyzést, mint az eljárásoknál), nullázás (a régi tartalom a naplóban marad),
letöltés .md-ként, és — ha az írás-jóváhagyás be van kapcsolva — a függő írások Jóváhagyom / Elvetem gombbal.
12-02 (tanulókör): ugyanitt „Mit tanult a rendszer” (körönként mikor, miből, mit; írásonként Visszavonom) és a Bridge-
oldali jegyzetek (a mi jegyzetformánkban, megnyithatóan).

HOGYAN
------
A `ui_kabin.py` egy sorral köti be (`API_UTAK += memoria_kabin.utak(_vedett, _torzs)`): minden út a kabin sütis
kapuja (`_vedett`) mögött. A Postgres-munka szálon fut. A kliens: `static/app/memoria.js`.
"""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response


def _valasz(out: dict) -> JSONResponse:
    return JSONResponse(out, status_code=400 if out.get("hiba") else 200)


def utak(vedett, torzs) -> list[tuple]:
    """A Memória nézet útjai a kabin kapujával (`vedett`) és törzs-olvasójával (`torzs`)."""
    import memoria_mag as mm

    @vedett
    async def api_memoria(request: Request):
        return JSONResponse(await asyncio.to_thread(mm.kabin_allapot))

    @vedett
    async def api_memoria_ment(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(mm.kabin_ment, str(b.get("hatokor") or ""), str(b.get("gazda") or ""),
                                               str(b.get("szoveg") or "")))

    @vedett
    async def api_memoria_nullaz(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(mm.kabin_nullaz, str(b.get("hatokor") or ""),
                                               str(b.get("gazda") or "")))

    @vedett
    async def api_memoria_letolt(request: Request):
        q = request.query_params
        out = await asyncio.to_thread(mm.kabin_letolt, str(q.get("hatokor") or ""), str(q.get("gazda") or ""))
        if out.get("hiba"):
            return _valasz(out)
        return Response(out["szoveg"], media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{out["fajlnev"]}"',
                                 "Cache-Control": "no-store"})

    @vedett
    async def api_memoria_fuggo(request: Request):
        b = await torzs(request)
        return _valasz(await asyncio.to_thread(mm.kabin_fuggo_dont, str(b.get("id") or ""), bool(b.get("igen"))))

    @vedett
    async def api_tanulokor_visszavon(request: Request):
        import tanulokor
        b = await torzs(request)
        try:
            idx = int(b.get("idx"))
        except (TypeError, ValueError):
            return _valasz({"hiba": "hiányzik az írás sorszáma"})
        return _valasz(await asyncio.to_thread(tanulokor.kabin_visszavon, b.get("kor"), idx))

    return [
        ("/api/ui/memoria", ["GET"], api_memoria),
        # 12-02 (tanulókör): egy tanulókör-írás visszavonása (skill / memória / jegyzet — a saját naplójából)
        ("/api/ui/memoria/tanulokor/visszavon", ["POST"], api_tanulokor_visszavon),
        ("/api/ui/memoria/ment", ["POST"], api_memoria_ment),
        ("/api/ui/memoria/nullaz", ["POST"], api_memoria_nullaz),
        ("/api/ui/memoria/letolt", ["GET"], api_memoria_letolt),
        ("/api/ui/memoria/fuggo", ["POST"], api_memoria_fuggo),
    ]
