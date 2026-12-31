"""How long you wait for an answer, and for what. Only times are kept, never words, so the problem report can show them."""

from __future__ import annotations

import collections
import logging
import statistics
import time

log = logging.getLogger("ultron.voice")
STEPS = {"understood": "to understand you", "answered": "for the AI's first words", "sound": "to make the first sound"}
waits: collections.deque[dict[str, float]] = collections.deque(maxlen=40)
_now: dict[str, float] = {}


def begin(ended: float) -> None:
    """A request is understood. `ended` is when you stopped talking."""
    _now.clear()
    _now.update(ended=ended, understood=time.monotonic())


def mark(step: str) -> None:
    """The first time each step is reached. The sound is the last one."""
    if not _now or step in _now:
        return
    now = time.monotonic()
    if now - _now["understood"] > 60:  # that request had no spoken answer: this is something else
        _now.clear()
        return
    _now[step] = now
    if step == "sound" and "answered" in _now:
        times = [_now[k] for k in ("ended", *STEPS)]
        waits.append({k: b - a for k, a, b in zip(STEPS, times, times[1:])})
        log.info("Waited: %s", ", ".join(f"{v:.1f} s {STEPS[k]}" for k, v in waits[-1].items()))
        _now.clear()


def slow_voice() -> float:
    """How long making the first sentence usually takes, when that is long. 0 while it is fine or not known yet."""
    took = [w["sound"] for w in list(waits)[-12:]]
    return statistics.median(took) if len(took) >= 6 and statistics.median(took) >= 1.5 else 0.0


def usual() -> list[str]:
    if not waits:
        return ["Nothing measured since Ultron started."]
    rows = [f"{statistics.median(w[k] for w in waits):.1f} s {name}" for k, name in STEPS.items()]
    return [f"Usual wait after you stop talking, over {len(waits)} answers:", *rows,
            f"{statistics.median(sum(w.values()) for w in waits):.1f} s in all"]
