"""What the island can show besides words: a tool's name -> what makes its panel, from what is on this computer."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ultron import fitness, settings, status, undo
from ultron.tools import ToolError, tool

PANELS: dict[str, Callable[[], dict[str, Any]]] = {**fitness.PANELS, "briefing": status.panel}
LOOKS = ("red", "blue", "clean")


def look() -> dict[str, Any]:
    now = settings.load()
    return {"type": "look", "look": now["look"] if now["look"] in LOOKS else "red", "sounds": now["sounds"]}


@tool("Change how Ultron's island looks: red, blue or clean. sounds is on or off, for its quiet sounds.", {"look": "string?", "sounds": "string?"}, effect=True)
def island_look(look: str = "", sounds: str = "") -> str:
    look, sounds = look.strip().lower(), sounds.strip().lower()
    if look and look not in LOOKS or sounds not in ("", "on", "off") or not (look or sounds):
        raise ToolError("I can look red, blue or clean, with sounds on or off.")
    before = {k: settings.load()[k] for k in ("look", "sounds")}
    settings.save({**({"look": look} if look else {}), **({"sounds": sounds == "on"} if sounds else {})})
    undo.can("I look the way I did", lambda: settings.save(before))
    return " ".join(filter(None, [f"This is my {look} look." if look else "", f"My sounds are {sounds}." if sounds else ""]))
