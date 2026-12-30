"""One look through the webcam, after your click. The island takes the picture, and the camera goes off right after it."""

from __future__ import annotations

import asyncio
import secrets
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import Future, TimeoutError as TooLate
from typing import Any

from ultron import config, look
from ultron.tools import ToolError, tool

WAIT = 25.0  # seconds, with the question of the system for the camera the first time
LARGEST = 3_000_000
emit: Callable[[dict[str, Any]], Awaitable[None]] | None = None  # set while Ultron runs
loop: asyncio.AbstractEventLoop | None = None
_asked: dict[str, Future[bytes]] = {}
_one = threading.Lock()


def got(ticket: str, picture: bytes, problem: str = "") -> bool:
    """What the island sends back. Only an answer to a question that is still open counts."""
    wanted = _asked.pop(ticket, None)
    if not wanted or wanted.done():
        return False
    if problem or not picture.startswith(b"\xff\xd8\xff") or len(picture) > LARGEST:
        wanted.set_exception(ToolError({"NotAllowedError": "I'm not allowed to use the camera. Allow it for Ultron in your system's privacy settings.",
                                        "NotFoundError": "I can't find a camera.",
                                        "NotReadableError": "The camera is busy. Close the app that uses it and ask me again."}.get(problem, "The camera didn't give me a picture.")))
    else:
        wanted.set_result(picture)
    return True


def _take() -> bytes:
    if not emit or not loop:
        raise ToolError("I can only use the camera while the island is open.")
    ticket, answer = secrets.token_urlsafe(16), Future()
    with _one:
        _asked[ticket] = answer
        try:
            asyncio.run_coroutine_threadsafe(emit({"type": "camera", "ticket": ticket}), loop)
            return answer.result(WAIT)
        except TooLate:
            raise ToolError("The camera didn't answer.") from None
        finally:
            _asked.pop(ticket, None)


def _card(question: str) -> dict[str, str]:
    m = config.vision()
    where = "It stays on this computer." if m.local else f"It goes to {m.host}, your AI provider."
    return {"title": "Take one picture with your camera?", "body": f"{question[:120]}\n{where} It isn't saved.", "action": "Take it"}


@tool("Look through the user's webcam once, for 'what am I holding', 'read this label' or 'how do I look'. question is what they want to know.",
      {"question": "string"}, confirm=True, untrusted=True, preview=_card)
def look_at_camera(question: str) -> str:
    seen = look.ask_about(_take(), "image/jpeg", "This is one picture from the user's webcam. Don't guess who anyone is.", question)
    if seen:
        return seen
    m = config.vision()
    raise ToolError("I took the picture, but nobody here can look at it. Add a Gemini key in the AI tab: it is free and can see pictures."
                    if m.local else f"I took the picture, but {m.host} couldn't look at it just now. Try again in a minute.")
