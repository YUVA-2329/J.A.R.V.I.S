"""Where JARVIS keeps its own data."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "JARVIS"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "jarvis"
    base.mkdir(parents=True, exist_ok=True)
    (base / "logs").mkdir(exist_ok=True)
    return base


def voice_dirs() -> list[Path]:
    """Downloaded voice models first, then the ones that came with JARVIS."""
    return [data_dir() / "models", Path(sys.base_prefix).resolve().parent / "voice"]


UI_DIR = Path(__file__).parent / "ui"
