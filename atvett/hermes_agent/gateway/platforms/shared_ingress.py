# Forrás: hermes-agent gateway/platforms/shared_ingress.py @ 90f5ed2 (MIT) — pótlás: a Bridge-ben SOHA nincs saját port; az illesztő webhook-útjai a Bridge /hook/<csatorna> útja mögé kerülnek
"""Az upstream `bind_listener` saját aiohttp-portot nyit (WhatsApp :8090, Twilio :8080…), vagy — a „megosztott
figyelő” módban — nem köt semmit. Nálunk MINDIG az utóbbi: a Railway-en egy nyilvános port van, a szerveré, és a
webhook a Bridge útján jön (`csatorna_bekotes.UTAK`), amely ELŐBB hitelesít. Az illesztő aiohttp-kezelőit itt
feljegyezzük (`adapter._kompat_utak`), a Bridge útja ezeket hívja a már hitelesített kéréssel."""
from __future__ import annotations

from typing import Any, Optional


async def bind_listener(adapter: Any, app: Any, host: Optional[str], port: int, path: str, **_kw) -> None:
    utak: dict[tuple[str, str], Any] = {}
    for r in app.router.routes():
        info = r.resource.get_info() if r.resource is not None else {}
        ut = info.get("path") or info.get("formatter") or ""
        utak[(str(r.method).upper(), ut)] = r.handler
    adapter._kompat_utak = utak
    adapter._kompat_ut = path
    adapter._shared_ingress_url = None
    return None
