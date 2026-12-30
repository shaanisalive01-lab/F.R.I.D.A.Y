"""The vision board: what you want from the year, in words and pictures. It stays on this computer."""

from __future__ import annotations

import re
from typing import Any

from ultron import config, panels, settings, store, undo
from ultron.tools import ToolError, tool

YEAR = 2027
MOST = 60
LARGEST = 12_000_000
KINDS = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png", b"GIF8": "image/gif"}


def kind(picture: bytes) -> str:
    if picture[:4] == b"RIFF" and picture[8:12] == b"WEBP":
        return "image/webp"
    return next((k for start, k in KINDS.items() if picture.startswith(start)), "")


def _file(at: int) -> Any:
    return config.HOME / "board" / str(int(at))


def every() -> list[dict[str, Any]]:
    return [{"id": r["id"], "text": r["text"], "picture": bool(r["picture"]), "done": bool(r["done"])} for r in store.query("SELECT * FROM board ORDER BY place, id")]


def show() -> dict[str, Any]:
    return {"year": YEAR, "look": panels.look()["look"], "name": settings.load()["call_me"], "things": every()}


def add(text: str, picture: bytes = b"") -> int:
    text = re.sub(r"\s+", " ", text).strip()[:200]
    if not text and not picture:
        raise ToolError("What should I put on it?")
    if picture and (not kind(picture) or len(picture) > LARGEST):
        raise ToolError("I can put JPG, PNG, WebP and GIF pictures on it, up to 12 MB.")
    if len(every()) >= MOST:
        raise ToolError(f"It has {MOST} things on it, and that is full. Take something off first.")
    last = store.query("SELECT MAX(place) AS n FROM board")[0]["n"] or 0
    store.run("INSERT INTO board (text, picture, done, place) VALUES (?,?,0,?)", text, int(bool(picture)), last + 1)
    new = store.query("SELECT MAX(id) AS n FROM board")[0]["n"]
    if picture:
        _file(new).parent.mkdir(parents=True, exist_ok=True)
        _file(new).write_bytes(picture)
    return new


def picture(at: int) -> tuple[bytes, str]:
    try:
        data = _file(at).read_bytes()
    except OSError:
        return b"", ""
    return data, kind(data)


def remove(at: int) -> None:
    store.run("DELETE FROM board WHERE id=?", at)
    _file(at).unlink(missing_ok=True)


def change(at: int, text: str | None = None, done: bool | None = None, by: int = 0) -> None:
    if text is not None:
        store.run("UPDATE board SET text=? WHERE id=?", re.sub(r"\s+", " ", text).strip()[:200], at)
    if done is not None:
        store.run("UPDATE board SET done=? WHERE id=?", int(done), at)
    if by:
        ids = [t["id"] for t in every()]
        if at in ids:
            here = ids.index(at)
            ids.insert(max(0, min(len(ids) - 1, here + by)), ids.pop(here))
            for n, i in enumerate(ids, 1):
                store.run("UPDATE board SET place=? WHERE id=?", n, i)


def _find(text: str) -> dict[str, Any]:
    want = set(re.findall(r"\w+", text.lower())) - {"the", "a", "an", "my", "to", "of"}
    hits = [t for t in every() if want and want <= set(re.findall(r"\w+", t["text"].lower()))]
    exact = [t for t in hits if t["text"].lower() == text.strip().lower()]
    hits = exact or hits
    if len(hits) != 1:
        raise ToolError(f'Which one? {", ".join(t["text"] for t in hits[:4])}.' if hits else f'I can\'t find "{text[:60]}" on your vision board.')
    return hits[0]


@tool("The user's vision board for 2027: what they want from the year. action is open, close, add (text is what to put on it), done (text is which one they reached) or list.",
      {"action": "string", "text": "string?"}, effect=True)
def vision_board(action: str = "open", text: str = "") -> str:
    action = action.strip().lower()
    if action == "add":
        new = add(text)
        undo.can("it's off your vision board again", lambda: remove(new))
        return "It's on your vision board."
    if action == "done":
        thing = _find(text)
        change(thing["id"], done=True)
        undo.can("it isn't ticked any more", lambda: change(thing["id"], done=False))
        return f'You did it: {thing["text"]}.'
    if action == "list":
        things = [t["text"] + (", done" if t["done"] else "") for t in every() if t["text"]]
        return "On your vision board: " + "; ".join(things) + "." if things else "Your vision board is still empty. Tell me what you want to put on it."
    if action not in ("open", "close"):
        raise ToolError("I can open your vision board, add to it, or tick something off.")
    return "Closed." if action == "close" else "Here's your vision board."


def _off_card(text: str) -> dict[str, str]:
    return {"title": "Take this off your vision board?", "body": _find(text)["text"], "action": "Take it off"}


@tool("Take something off the user's vision board. text is which one.", {"text": "string"}, confirm=True, preview=_off_card)
def off_the_board(text: str) -> str:
    thing = _find(text)
    remove(thing["id"])
    return f'I took off: {thing["text"]}.'
