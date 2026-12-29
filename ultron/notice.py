"""Speaks up by itself when something useful comes up: a meeting about to start, a nearly empty
battery, a disk or memory that is almost full, or a routine you usually start around now. At most one every ten minutes, never while
you are busy with it, and it drops an idea you keep turning down."""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from ultron import day, routines, settings, store

log = logging.getLogger(__name__)
BEFORE = timedelta(minutes=15)
GAP = 600


@dataclass
class Idea:
    key: str  # never said twice
    text: str
    question: str = ""
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)

    @property
    def about(self) -> str:
        """What you turn down when you say no: this routine, not every routine."""
        return self.key.rsplit(" ", 1)[0] if self.tool == "run_routine" else self.key.split()[0]


def meeting(now: datetime, said: Callable[[str], bool] = lambda key: False) -> Idea | None:
    if not os.environ.get("GOOGLE_CALENDAR_ICS"):
        return None
    for e in day.events(now, now + BEFORE):
        if e.whole_day or not now <= e.start <= now + BEFORE:
            continue
        minutes = max(1, round((e.start - now).total_seconds() / 60))
        idea = Idea(f"meeting {e.title} {e.start:%F %R}", f"{e.title} starts in {minutes} minute{'s' * (minutes != 1)}.")
        if e.link:
            idea.question, idea.tool, idea.args = "Open the meeting link?", "open_website", {"url": e.link}
        if not said(idea.key):
            return idea
    return None


class _Power(ctypes.Structure):
    _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_ubyte),
                ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]


def power() -> tuple[int, bool] | None:
    """(battery percent, plugged in), or None without a battery."""
    if sys.platform != "win32":
        import psutil

        got = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        return (round(got.percent), bool(got.power_plugged)) if got else None
    p = _Power()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)) or p.percent > 100 or p.flag & 128:
        return None
    return p.percent, p.ac == 1


def battery(now: datetime) -> Idea | None:
    got = power()
    if not got or got[1] or got[0] > 15:
        return None
    return Idea(f"battery {now:%F %H}", f"Your battery is at {got[0]} percent. Time to plug in.")


def usual(now: datetime) -> Idea | None:
    """A routine you started around this time on at least three different days lately."""
    days: dict[str, set[str]] = {}
    for r in store.query("SELECT ts, args, result FROM actions WHERE tool='run_routine' AND ts>?", now.timestamp() - 15 * 86400):
        then = datetime.fromtimestamp(r["ts"])
        apart = abs((then.hour * 60 + then.minute) - (now.hour * 60 + now.minute))
        if " is on." in r["result"] and min(apart, 1440 - apart) <= 20:
            days.setdefault(routines.key(json.loads(r["args"]).get("name", "")), set()).add(f"{then:%F}")
    for name, when in sorted(days.items(), key=lambda kv: -len(kv[1])):
        found = routines.find(name)
        if found and len(when) >= 3 and f"{now:%F}" not in when:
            return Idea(f"routine {name} {now:%F}", f"You usually start {found['name']} around now.", "Start it?", "run_routine", {"name": found["name"]})
    return None


def presenting() -> bool:
    """In a full-screen app or while you are presenting is no time to talk."""
    from ultron import screen

    if sys.platform != "win32":
        try:
            return screen.AVAILABLE and bool(screen.THREAD.submit(lambda: screen.desktop().busy_screen()).result(5))
        except Exception:
            return False
    state = ctypes.c_int()
    return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3, 4)


class Said:
    """What was already mentioned, also across restarts."""

    def __call__(self, key: str) -> bool:
        return key in json.loads(store.note("said") or "[]")

    def add(self, key: str) -> None:
        store.note("said", json.dumps([*json.loads(store.note("said") or "[]"), key][-40:]))


async def watch(brain: Any, allowed: Callable[[], bool]) -> None:
    last = -GAP
    said = Said()
    while True:
        await asyncio.sleep(settings.pace(30))
        try:
            if allowed() and brain.idle and not await asyncio.to_thread(presenting):
                last = await once(brain, said, last)
        except Exception:
            log.info("Couldn't check for something useful", exc_info=True)


async def once(brain: Any, said: Said, last: float) -> float:
    from ultron import fitness, habits, status

    now = datetime.now().astimezone()
    for look in (lambda: meeting(now, said), lambda: battery(now), lambda: status.strain(now), lambda: usual(now),
                 lambda: fitness.remind(now), lambda: habits.around_now(now), lambda: habits.together(now)):
        try:
            idea = await asyncio.to_thread(look)
        except Exception as exc:  # e.g. no internet for the calendar: the others still count
            log.info("Couldn't check: %s", type(exc).__name__)
            continue
        if not idea or said(idea.key) or (idea.key[0] != "m" and time.monotonic() - last < GAP):  # a meeting can't wait
            continue
        if await brain.nudge(idea.text, idea.question, idea.tool, idea.args, idea.about):
            said.add(idea.key)
            return time.monotonic()
    return last
