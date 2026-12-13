"""Paths and global settings."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ECOSYSTEM_DIR = ASSETS / "data" / "ecosystems"
TEXTURES = ASSETS / "textures"
FONTS = ASSETS / "fonts"
AUDIO = ASSETS / "audio"
IMAGES = ASSETS / "images"
MODELS = ASSETS / "models"
import os

# Overridable so tests/tools never touch the user's real settings.
SETTINGS_FILE = Path(os.environ.get("ECO_EXPLORE_SETTINGS", ROOT / "user_settings.json"))

APP_TITLE = "EARTH EXPLORE"

DEFAULT_SETTINGS = {
    "master_volume": 0.9,
    "ambient_volume": 0.7,
    "music_volume": 0.35,
    "narration_volume": 1.0,
    "sfx_volume": 0.7,
    "ambient_enabled": True,
    "music_enabled": True,
    "narration_enabled": True,
    "sfx_enabled": True,
    "guided_mode": True,
    "render_quality": "sharp",      # 3D sharpness: standard (1x) / sharp (1.5x) / ultra (2x supersampling)
    "favorites": [],
}


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    settings["favorites"] = []
    if os.environ.get("ECO_EXPLORE_SETTINGS") == "none":
        return settings
    try:
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            settings.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[eco-explore] could not read settings ({exc}); using defaults")
    return settings


def save_settings(settings: dict) -> None:
    if os.environ.get("ECO_EXPLORE_SETTINGS") == "none":
        return
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, indent=2)
    except OSError as exc:
        print(f"[eco-explore] could not save settings: {exc}")


def asset_path(*parts: str) -> Path:
    return ASSETS.joinpath(*parts)


def first_existing(*paths: Path) -> Path | None:
    for p in paths:
        if p and Path(p).exists():
            return Path(p)
    return None


# ------------------------------------------------------------------------------------------- log
LOG_FILE = Path(os.environ.get("ECO_EXPLORE_LOG", ROOT / "logs" / "eco_explore.log"))
_log_started = False


def log(message: str) -> None:
    """Append a line to logs/eco_explore.log (started fresh each run) and echo it to the console.
    Used for things that fail silently otherwise - mainly audio - so a problem on someone's machine
    can be diagnosed from the file afterwards."""
    global _log_started
    import time
    line = f"{time.strftime('%H:%M:%S')}  {message}"
    print(f"[eco-explore] {message}")
    if os.environ.get("ECO_EXPLORE_LOG") == "none":
        return
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "w" if not _log_started else "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _log_started = True
    except OSError:
        pass
