"""Undo: the last things Ultron did, and how to take them back."""

from __future__ import annotations

import collections
import time
from collections.abc import Callable

from ultron.tools import ToolError, tool

SECONDS = 900
_done: collections.deque[tuple[float, str, Callable[[], object] | None]] = collections.deque(maxlen=20)
FINAL = {"send_message": "A message can't be taken back from here", "send_email": "An email can't be taken back", "call_contact": "A call can't be taken back",
         "call_for_me": "A call can't be taken back", "forget_everything": "What I forgot is really gone", "control_screen": "I can't undo what I did inside an app. Try Control Z there"}


def can(what: str, back: Callable[[], object]) -> None:
    """Something was done, and this takes it back."""
    _done.append((time.monotonic(), what, back))


def last() -> object:
    """To notice whether something new was added."""
    return _done[-1] if _done else None


def cannot(tool_name: str) -> None:
    """Something was done that can't be taken back. It stays on the list, so "undo that" never undoes something older by mistake."""
    _done.append((time.monotonic(), FINAL.get(tool_name, "I can't undo that one"), None))


@tool("Take back the last thing Ultron did, for 'undo that' or 'put it back'.", effect=True)
def undo_last() -> str:
    if not _done or time.monotonic() - _done[-1][0] > SECONDS:
        raise ToolError("There's nothing I can undo.")
    _, what, back = _done.pop()
    if not back:
        raise ToolError(f"{what}.")
    back()
    return f"Undone: {what}."
