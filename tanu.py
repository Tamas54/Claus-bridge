"""TANÚ (2026-11-30, Opus-prompt 14 — a 11-es prompt 4. pontja szerint) — hozzáfűző, hash-láncolt napló.

A Kommandant (11-26): „a Tanú: minden hívás, ígéret és ajánlat időbélyeggel, bizonyíthatóan megmarad.” Az ügyvivő
(ugyvivo.py, 14) minden lépése, minden válasz, értékelés és döntés ide kerül; az `ugy.Esemeny.bizonyitek` a sor
azonosítójára hivatkozik (`tanu:<id>`). A telefonos ügyintéző (11) ugyanerre épül majd: a hívás, az átirat, az ajánlat
az idézettel, a lekötés és a visszamondás.

EGY MEGVALÓSÍTÁS. A lánc a `piac_elteres` naplójáé: `kanon`, `sor_hash`, `lanc_ellenoriz`, `NULLA_HASH`, és maga a
`PgNaplo` / `MemoriaNaplo` — itt HÍVJUK, nem másoljuk. A Tanú saját táblája `tanu_naplo` (a `piac_elteres.sema_sql`
szerint: csak hozzáfűzés, triggerrel; minden sor hash-e az előző sor hash-ét is fedi). A sor kulcsa `<tárgy>:<saját
kulcs>`, és (típus, kulcs) egyedi: ugyanaz az esemény másodszor NEM kerül be (a második rögzítés `None`).

TÁROLÁS: Postgres a közös DSN-en (`pgtar.dsn()`: `BRIDGE_PG_DSN`, tartalék a már élő naplóké); DSN nélkül (teszt,
helyi futás) memória — ezt a `tartos` hamis értéke KIMONDJA, és a kabin is kiírja.

LÁNCELLENŐRZÉS (`ellenoriz`): az egész tábla láncát nézi végig (a lánc közös, nem tárgyanként ágazik). Egy átírt
payload, egy kihagyott vagy betoldott sor → `ep: False` és a hibás sor azonosítója. A kabin „Ügyek” lapján egy gomb.

A HANGFELVÉTEL megőrzése külön döntés (tárhely, hozzájárulás, 11): alapból csak az átirat kerül ide.
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timezone

import pgtar
import piac_elteres as pe

logger = logging.getLogger("tanu")

TABLA = "tanu_naplo"
ZAR = 7_720_261_141                 # a lánc advisory lockja (a piac_elteres-é …123, a strategiai-é …124)
#: Mi kerülhet a Tanúba. Az ügyvivő: megnyitas, lepes, tervezet, valasz, ertekeles, dontes, figyelmeztetes, kerdes,
#: megjegyzes. A telefonos ügyintéző (11): hivas, atirat, ajanlat, lekotes, visszamondas.
TIPUSOK = ("megnyitas", "lepes", "tervezet", "valasz", "ertekeles", "dontes", "figyelmeztetes", "kerdes", "megjegyzes",
           "hivas", "atirat", "ajanlat", "lekotes", "visszamondas")
_TARGY = re.compile(r"^[a-z_]{2,20}:[A-Za-z0-9_.-]{1,64}$")


class TanuHiba(ValueError):
    pass


def kulcs(targy: str, sajat: str) -> str:
    return f"{targy}:{sajat}"


class Tanu:
    """A napló felülete. `naplo`: `piac_elteres.PgNaplo(tabla=TABLA)` vagy `piac_elteres.MemoriaNaplo`."""

    def __init__(self, naplo, *, tartos: bool):
        self.naplo = naplo
        self.tartos = tartos

    def rogzit(self, targy: str, tipus: str, sajat_kulcs: str, adat: dict, *, ido: float | None = None) -> dict | None:
        """Egy sor a láncba. → a sor (`id`, `sor_hash`…), vagy None, ha ugyanez a (típus, kulcs) már benne van."""
        if tipus not in TIPUSOK:
            raise TanuHiba(f"ismeretlen Tanú-típus: {tipus!r}")
        if not _TARGY.match(targy or ""):
            raise TanuHiba(f"a tárgy alakja: <fajta>:<azonosító> (kaptam: {targy!r})")
        if not str(sajat_kulcs or "").strip():
            raise TanuHiba("a sor kulcsa nem lehet üres")
        payload = {"targy": targy, "ido": float(ido) if ido is not None else None, **(adat or {})}
        return self.naplo.hozzafuz(tipus, kulcs(targy, str(sajat_kulcs)), payload)

    def sorok(self, targy: str | None = None) -> list[dict]:
        """A sorok időrendben; `targy`: csak az adott tárgyé (pl. `ugy:ab12`)."""
        sorok = sorted(self.naplo.sorok(), key=lambda s: s["id"])
        if targy:
            elo = targy + ":"
            sorok = [s for s in sorok if str(s["kulcs"]).startswith(elo)]
        return sorok

    def ellenoriz(self, targy: str | None = None) -> dict:
        """Az EGÉSZ lánc ellenőrzése (`piac_elteres.lanc_ellenoriz`). `targy`: a válasz azt is megmondja, hány sor az
        adott tárgyé, és mi az utolsó sor hash-e."""
        osszes = self.naplo.sorok()
        e = pe.lanc_ellenoriz(osszes)
        e["tartos"] = self.tartos
        e["ido"] = datetime.now(timezone.utc).isoformat()
        if targy:
            sajat = [s for s in sorted(osszes, key=lambda s: s["id"]) if str(s["kulcs"]).startswith(targy + ":")]
            e["targy"], e["targy_n"] = targy, len(sajat)
            e["targy_utolso_hash"] = sajat[-1]["sor_hash"] if sajat else ""
        return e


_ZAR = threading.Lock()
_TANUK: dict[str, Tanu] = {}
_MEM: Tanu | None = None


def tanu() -> Tanu:
    """A folyamat Tanúja: Postgres a közös DSN-en, ha van; különben memória (újraindulásig — kimondva)."""
    global _MEM
    with _ZAR:
        if pgtar.van():
            d = pgtar.dsn()
            if d not in _TANUK:
                _TANUK[d] = Tanu(pe.PgNaplo(d, tabla=TABLA, zar=ZAR, sema=pe.sema_sql(
                    TABLA, megjegyzes="a Tanú sora nem írható felül")), tartos=True)
            return _TANUK[d]
        if _MEM is None:
            _MEM = Tanu(pe.MemoriaNaplo(), tartos=False)
        return _MEM


def alaphelyzet() -> None:
    """Teszt: új, üres memória-Tanú."""
    global _MEM
    with _ZAR:
        _MEM = None
        _TANUK.clear()


def bizonyitek(sor: dict | None) -> str:
    """Az `ugy.Esemeny.bizonyitek` hivatkozása a sorra (`tanu:<id>`), vagy üres, ha nem került be."""
    return f"tanu:{sor['id']}" if sor and sor.get("id") is not None else ""
