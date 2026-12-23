"""Opciones del usuario guardadas en ~/.config/ytm-term/config.json."""
import json
import os
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ytm-term" / "config.json"
DEFAULTS = {"transparent": False, "theme": "textual-dark", "autoplay": True}


def load():
    try:
        return {**DEFAULTS, **json.loads(PATH.read_text())}
    except (OSError, ValueError):     # no existe o está corrupto: valores por defecto
        return dict(DEFAULTS)


def save(options):
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(options, indent=2))
    except OSError:                   # sin permiso o disco lleno: la app sigue, solo no se guarda
        pass
