"""Choices made in the tray menu, kept in ~/.ultron/settings.json. They win over .env."""

from __future__ import annotations

import json
from typing import Any

from ultron import config

DEFAULTS: dict[str, Any] = {"listening": True, "mic": "", "voice": "", "screen": True, "free": False, "aloud": True, "calls": True,
                            "nudges": True, "ideas": False, "city": "", "call_me": "", "language": "en", "folders": [], "learn": True, "whatsapp": True, "playing": True, "dictate": "right ctrl", "look": "red", "sounds": True, "see": False, "quick": False, "quick_told": False, "alone": False, "light": False}


def load() -> dict[str, Any]:
    try:
        saved = json.loads((config.HOME / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {k: saved[k] if isinstance(saved, dict) and type(saved.get(k)) is type(v) else v for k, v in DEFAULTS.items()}


def pace(seconds: float) -> float:
    """How long to wait between background checks: longer in light mode."""
    return seconds * 4 if load()["light"] else seconds


def save(changes: dict[str, Any]) -> dict[str, Any]:
    """Keep known settings of the right type; ignore anything else."""
    now = load()
    now.update({k: v for k, v in changes.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    config.HOME.mkdir(parents=True, exist_ok=True)
    file = config.HOME / "settings.json"
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(now, indent=2), encoding="utf-8")
    tmp.replace(file)
    return now
