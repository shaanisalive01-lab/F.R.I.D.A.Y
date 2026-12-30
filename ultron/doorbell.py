"""Hearing your doorbell. You ring it once, and Ultron remembers which notes it plays and when. No model and no recording is kept:
one second of notes, as numbers. Measured on 90 real doorbells: docs/research.md."""

from __future__ import annotations

import functools
import logging
from typing import Any

import numpy as np

from ultron import config
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
RATE = 16000
N, HOP, LONG = 2048, 1024, 16  # one second of notes
SURE = 0.55
STRONG = 9.0  # how much the notes must stand out before it is worth a look, and before a bell is learned
EVERY, WINDOW = 0.5, 3.0  # seconds
AGAIN = 20.0  # it isn't said twice for one visitor
TRY = 20.0  # seconds to ring it while it learns


@functools.lru_cache(1)
def _bands() -> Any:
    return np.unique(np.round(np.geomspace(24, N // 2 - 1, 97)).astype(int))


def notes(x: Any) -> Any:
    """Which notes stand out from the rest, for every 64 ms. Loudness doesn't matter, and neither does steady noise."""
    x = np.pad(x, (0, max(0, N - len(x))))
    x = x / max(1e-3, float(np.abs(x).max())) * 0.3
    b = _bands()
    f = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(x, N)[::HOP] * np.hanning(N), axis=1))
    level = np.log(np.add.reduceat(f, b[:-1], axis=1) / np.diff(b) + 1e-4)
    around = np.lib.stride_tricks.sliding_window_view(np.pad(level, ((0, 0), (6, 6)), mode="edge"), 13, axis=1).mean(-1)
    return np.maximum(0, level - around - 0.5)


def learn(x: Any) -> Any | None:
    """The second in which the bell rang, or None when nothing like one was heard."""
    s = notes(x)
    if len(s) < LONG:
        return None
    strength = np.convolve(s.sum(1), np.ones(LONG), "valid")
    at = int(strength.argmax())
    if strength[at] / LONG < STRONG:
        return None
    ring = s[at:at + LONG]
    return ring / np.linalg.norm(ring)


def match(ring: Any, x: Any) -> float:
    s = notes(x)
    s = np.pad(s, ((0, max(0, LONG - len(s))), (0, 0)))
    w = np.lib.stride_tricks.sliding_window_view(s, LONG, axis=0).transpose(0, 2, 1)
    return float(((w * ring).sum((1, 2)) / (np.sqrt((w ** 2).sum((1, 2))) + 1.5)).max())


class Bell:
    """Fed with the same sound as the ears."""

    def __init__(self, emit: Any) -> None:
        self.emit, self.file = emit, config.HOME / "doorbell.npz"
        self.ring: Any = None
        if self.file.exists():
            with np.load(self.file) as f:
                self.ring = f["ring"]
        self.blocks: list[Any] = []
        self.learning, self.next, self.quiet = 0, 0, 0  # counted in blocks heard

    def start(self) -> None:
        self.blocks, self.learning = [], int(TRY * RATE / 1280)

    def forget(self) -> None:
        self.ring, self.learning = None, 0
        self.file.unlink(missing_ok=True)

    def feed(self, block: Any, speaking: bool, talking: bool = False) -> None:
        if self.ring is None and not self.learning:
            return
        if speaking:  # its own voice
            self.blocks.clear()
            return
        self.blocks.append(np.zeros_like(block) if self.learning and talking else block)  # somebody talking is no bell
        if self.learning:
            self._learn()
            return
        self.blocks = self.blocks[-int(WINDOW * RATE / 1280):]
        self.quiet, self.next = max(0, self.quiet - 1), self.next - 1
        if self.next > 0 or self.quiet or len(self.blocks) * 1280 < RATE:
            return
        self.next = int(EVERY * RATE / 1280)
        if match(self.ring, np.concatenate(self.blocks)) >= SURE:
            self.quiet = int(AGAIN * RATE / 1280)
            log.info("The doorbell")
            self.emit(type="alert", title="Doorbell", text="Somebody is at the door.", speech="Somebody is at the door.")

    def _learn(self) -> None:
        self.learning -= 1
        if self.learning % 12 and self.learning:
            return
        ring = learn(np.concatenate(self.blocks[:-6])) if len(self.blocks) > 20 else None  # with a moment after it, so that all of it was heard
        if ring is not None:
            self.ring, self.learning = ring, 0
            np.savez(self.file, ring=ring)
            self.quiet, self.blocks = int(4 * RATE / 1280), []
            self.emit(type="alert", title="Doorbell", text="Got it. Ring once more to try it.", speech="Got it. Ring once more to try it.")
        elif not self.learning:
            self.emit(type="alert", title="Doorbell", text="I heard no bell. Stand closer with the microphone, or ring longer, and ask me again.", speech="I heard no bell. Ask me again.")


@tool("Learn the sound of the user's doorbell, so that Ultron says when somebody is at the door, or forget it. action is learn or forget. To learn it, they ring it once.", {"action": "string"}, effect=True, when="bell|door|ring|visitor")
def doorbell(action: str = "learn") -> str:
    if action.strip().lower() not in ("learn", "forget"):
        raise ToolError("I can learn your doorbell or forget it.")
    if action.strip().lower() == "forget":
        (config.HOME / "doorbell.npz").unlink(missing_ok=True)
        return "I don't listen for the doorbell any more."
    return f"Ring it now, within {TRY:.0f} seconds."
