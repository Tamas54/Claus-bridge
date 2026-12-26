"""ZIP-VÉDELEM (2026-12-26) — a levélben jött zip-alapú fájl (xlsx, docx, pptx, odt, zip) átnézése a MEGNYITÁSA előtt.

MIÉRT
-----
A csatolmány idegen fájl. Egy 5 KB-os xlsx (A1:XFD1048576 egyesítve, vagy egyetlen érték az XFD1000-ben) az openpyxl-ben
gigabájtokat foglal, egy 9,7 MB-os 5,2 millió cellát bont ki — és a Bridge egy folyamat, a memóriája közös.

HOGYAN
------
`atnez(adat, resz_fv)`: minden bejegyzést folyamosan kibont, és a TÉNYLEGESEN kibontott bájtokat számolja (nem a fejléc
számát); korlát: a bejegyzések száma, az összméret, a tömörítési arány. Csak a „stored” és a „deflate” tömörítés engedett
(a bzip2 és az lzma egy lépésben korlátlanul bont ki). `resz_fv(név)` egy bejegyzés fogadója lehet (`tesz(bájtok)`,
`vege()`): a formátum saját számlálója ugyanabban az egy bejárásban fut (xlsx: `xlsx_kitolto.atvizsgal`).

MIT AD
------
`CsomagHiba`: a fájl nem bontható ki biztonságosan (más olvasó sem nyithatja meg). `TulNagy`: kibontani lehet, de a teljes
megnyitáshoz túl nagy — a folyamos, korlátos szövegolvasó még mehet.
"""
from __future__ import annotations

import io
import zipfile
import zlib
from typing import Callable

MAX_RESZ = 5000                          # bejegyzés a csomagban
MAX_OSSZES = 200 * 1024 * 1024           # a kibontott összméret
ARANY_FOLOTT = 10 * 1024 * 1024          # e fölött nézi a tömörítési arányt
MAX_ARANY = 200                          # kibontott / tömörített (egy valódi táblázat 10–60)
KOTEG = 256 * 1024


class CsomagHiba(ValueError):
    """A csomag nem bontható ki biztonságosan."""


class TulNagy(CsomagHiba):
    """Kibontani biztonságos, de a teljes megnyitáshoz túl nagy."""


def mb(bajt: int) -> str:
    return f"{bajt / 1024 / 1024:.0f} MB"


def atnez(adat: bytes, resz_fv: Callable | None = None) -> int:
    """A csomag átnézése → a ténylegesen kibontott bájtok száma. `CsomagHiba`, ha nem biztonságos vagy sérült."""
    osszes = 0
    try:
        with zipfile.ZipFile(io.BytesIO(adat or b"")) as z:
            lista = z.infolist()
            if len(lista) > MAX_RESZ:
                raise CsomagHiba(f"a csomagban {len(lista)} bejegyzés van (legfeljebb {MAX_RESZ})")
            for i in lista:
                if i.flag_bits & 1:
                    raise CsomagHiba("a fájl jelszóval védett")
                if i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise CsomagHiba(f"szokatlan tömörítés a csomagban ({i.compress_type})")
                fogado = resz_fv(i.filename) if resz_fv else None
                with z.open(i) as f:
                    while d := f.read(KOTEG):
                        osszes += len(d)
                        if osszes > MAX_OSSZES:
                            raise CsomagHiba(f"kibontva több mint {mb(MAX_OSSZES)}")
                        if osszes > ARANY_FOLOTT and osszes > MAX_ARANY * len(adat):
                            raise CsomagHiba(f"a tömörítési aránya {MAX_ARANY}-szoros fölött van (zip-bomba)")
                        if fogado is not None:
                            fogado.tesz(d)
                if fogado is not None:
                    fogado.vege()
    except CsomagHiba:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError, RuntimeError) as e:
        raise CsomagHiba(f"a fájl sérült, vagy nem az, aminek a neve mondja ({type(e).__name__})") from e
    return osszes
