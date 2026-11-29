"""Pótlás az eredeti `core/config.py` helyett (az a teljes TOML-konfigot és a hardverfelderítést hozná).

Az átvett kód innen csak a `DEFAULT_CONFIG_DIR`-t kéri: oda menti az OAuth-tokeneket és a kapcsolók állapotát.
⚠ Railway-n a fájlrendszer újraindításkor elvész: éles használat előtt a tokeneknek Postgresbe kell kerülniük
(Opus-prompt 05). Addig: `BRIDGE_ATVETT_MAPPA`, alapból a repó `data/atvett/` mappája.
"""
import os
from pathlib import Path

DEFAULT_CONFIG_DIR = Path(os.environ.get("BRIDGE_ATVETT_MAPPA")
                          or Path(__file__).resolve().parents[3] / "data" / "atvett")


def load_config():
    raise RuntimeError("az OpenJarvis TOML-konfigja nincs átvéve: a beállítás a Bridge környezeti változóiból jön")
