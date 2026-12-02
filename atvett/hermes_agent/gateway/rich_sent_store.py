# Forrás: hermes-agent gateway/rich_sent_store.py @ 90f5ed2 (MIT) — átírva: a JSON-fájl helyett korlátos memória (gyorsítótár, nem tartós tár)
"""Elküldött/fogadott üzenetek szövege és melléklete üzenet-azonosító szerint, hogy a válasz-idézet („erre válaszolt”)
feloldható legyen. Az upstream a `HERMES_HOME` alatti JSON-fájlba írja; nálunk folyamaton belüli, korlátos gyorsítótár
(újraindulás után egy régi üzenetre adott válasz idézete üres marad — a válasz maga megy)."""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Optional

MAX = 2000
_T: "OrderedDict[tuple[str, str], dict]" = OrderedDict()
_ZAR = threading.Lock()


def _update(chat_id, message_id, fields: dict) -> bool:
    if not chat_id or not message_id:
        return False
    with _ZAR:
        kulcs = (str(chat_id), str(message_id))
        sor = _T.pop(kulcs, {})
        sor.update(fields)
        _T[kulcs] = sor
        while len(_T) > MAX:
            _T.popitem(last=False)
    return True


def record(chat_id, message_id, text: Optional[str]) -> bool:
    return bool(text) and _update(chat_id, message_id, {"text": text})


async def record_async(chat_id, message_id, text: Optional[str]) -> bool:
    return record(chat_id, message_id, text)


def record_media(chat_id, message_id, media: list[tuple[str, str]]) -> None:
    _update(chat_id, message_id, {"media": [list(m) for m in media or []]})


async def record_media_async(chat_id, message_id, media: list[tuple[str, str]]) -> None:
    record_media(chat_id, message_id, media)


def _entry(chat_id, message_id) -> dict:
    with _ZAR:
        return dict(_T.get((str(chat_id), str(message_id)), {}))


def lookup(chat_id, message_id) -> Optional[str]:
    return _entry(chat_id, message_id).get("text")


def record_marker(chat_id, message_ids, key: str, value: str) -> None:
    for mid in message_ids or []:
        _update(chat_id, mid, {key: value})


def lookup_marker(chat_id, message_id, key: str) -> Optional[str]:
    return _entry(chat_id, message_id).get(key)


def lookup_media(chat_id, message_id) -> list[tuple[str, str]]:
    return [tuple(m) for m in _entry(chat_id, message_id).get("media") or []]
