"""Hold a key, talk, let go: what you said appears where the cursor is, in any app. The same speech model as always, on this computer.

Never in password boxes, terminals or banking, and it never presses Enter: sending is yours."""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

import numpy as np

from ultron import linux, look, pilot, screen, settings
from ultron.pilot import NotAllowed
from ultron.safety import redact
from ultron.system import CantDo
from ultron.tools import ToolError

log = logging.getLogger(__name__)
KEYS = {"right ctrl": 0xA3, "f8": 0x77, "f9": 0x78}  # what can be held -> its number on Windows
HOLD = 0.18  # seconds before it counts: a tap is only a tap
LONGEST = 300  # seconds of talking
EVERY = 0.03
FAST = 0.012  # while the key is down


def available() -> bool:
    return screen.AVAILABLE and not (linux.possible() and linux.wayland())


def tidy(text: str) -> str:
    """As it goes on the page: no names of sounds, and a space so that the next sentence can follow."""
    text = re.sub(r"\s+", " ", re.sub(r"[\[(][^\])]*[\])]", " ", text)).strip()
    text = re.sub(r"(?:^|(?<=[.!?,] ))(?:um+|uh+|er+|hmm+)[,.]? ", "", text, flags=re.I)
    if not re.search(r"\w", text):
        return ""
    return text + " " if text[-1] in ".!?।" else text


def put(text: str) -> str:
    """Type it where the cursor is. Returns what to say on the island when that wasn't possible."""
    try:
        if redact(text) != text:
            raise NotAllowed("I don't type passwords, codes or card numbers.")
        return screen.THREAD.submit(_put, text).result()
    except NotAllowed as exc:
        return str(exc)
    except CantDo as exc:
        log.info("Dictation: %s", exc)
        try:
            look.copy_text(text.strip())
        except ToolError:
            return "I found no text box here"
        return "No text box here. Copied: press Ctrl V"


def _put(text: str) -> str:
    desk = screen.desktop()
    pilot.allowed_window(desk.find(""))
    box = desk.focused()
    if box and box.password:
        raise NotAllowed("That's a password box, so I'll leave it to you.")
    if not box or box.kind not in screen.TEXT_KINDS:  # letters are shortcuts in many apps
        raise CantDo("no text box has the cursor")
    desk.type(text)
    return ""


class Hold:
    """Watches the one key. Pressing anything else with it means that it was a shortcut."""

    def __init__(self, voice: Any) -> None:
        self.voice = voice
        self.since = 0.0
        self.on = self.spoilt = False

    def look(self, desk: Any, key: str, now: float) -> None:
        down = desk.held(key)
        if not down:
            if self.on:
                self.voice.dictate("stop")
            self.since, self.on, self.spoilt = 0.0, False, False
            return
        if self.spoilt:
            return
        self.since = self.since or now
        if desk.other_keys(key):
            self.spoilt = True
            if self.on:
                self.voice.dictate("cancel")
                self.on = False
        elif not self.on and now - self.since >= HOLD:
            self.on = True
            self.voice.dictate("start")
        elif self.on and now - self.since > LONGEST:
            self.spoilt, self.on = True, False
            self.voice.dictate("stop")


def run(voice: Any) -> None:
    """On a thread of its own, as long as the voice is there."""
    hold, desk, key, checked = Hold(voice), None, "", 0.0
    while voice.alive:
        try:
            if time.monotonic() - checked > 2:
                checked, now = time.monotonic(), settings.load()
                key = now["dictate"] if now["screen"] and now["dictate"] in KEYS else ""
                desk = desk or (screen.desktop() if key else None)
            if key and hasattr(desk, "held"):
                hold.look(desk, key, time.monotonic())
        except Exception as exc:
            log.info("Can't watch the key: %s", type(exc).__name__)
            time.sleep(5)
        time.sleep(FAST if hold.since else EVERY if key else 1)


class Take:
    """What you are saying while the key is down. Long dictation is read in pieces, at your pauses, so the text is there soon after you let go."""
    PIECE = 18.0  # seconds

    def __init__(self, before: list[np.ndarray], read: Any, pool: Any, seconds: float) -> None:
        self.blocks, self.quiet, self.read, self.pool, self.seconds = list(before), 0, read, pool, seconds
        self.talked, self.pieces = False, []

    def add(self, block: np.ndarray, talking: bool) -> None:
        self.blocks.append(block)
        self.talked = self.talked or talking
        self.quiet = 0 if talking else self.quiet + 1
        if self.talked and len(self.blocks) * self.seconds > self.PIECE and self.quiet * self.seconds >= 0.3 or len(self.blocks) * self.seconds > 28:
            self._cut()

    def _cut(self) -> None:
        if self.talked:
            self.pieces.append(self.pool.submit(self.read, np.concatenate(self.blocks)))
        self.blocks, self.talked, self.quiet = [], False, 0

    def text(self) -> str:
        if self.blocks:
            self._cut()
        return tidy(" ".join(p.result() for p in self.pieces))


def finish(take: Take, voice: Any) -> None:
    """After you let go."""
    began = time.monotonic()
    try:
        text = take.text()
        problem = put(text) if text else ""
        log.info("Dictated %d words, %.1f s after letting go%s", len(text.split()), time.monotonic() - began, f": {problem}" if problem else "")
    except Exception:
        log.exception("Dictation failed")
        problem = "That didn't work"
    voice._emit(type="state", state="idle")
    if problem:
        voice._emit(type="missed", text=problem)


def begin(take: Take, voice: Any) -> None:
    threading.Thread(target=finish, args=(take, voice), daemon=True, name="dictation").start()
