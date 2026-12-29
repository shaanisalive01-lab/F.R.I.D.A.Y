"""How things stand: a spoken briefing, a check-up of the computer, and early warnings. No AI is needed for any of it."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil

from ultron import day, notice, settings, store, undo
from ultron.tools import PROBLEMS, TOOLS, ToolError, tool

log = logging.getLogger(__name__)
GB = 1e9


@dataclass
class Health:
    cpu: float  # percent in use
    memory: float
    free: float  # bytes left on the disk
    disk: float  # percent in use
    greedy: str  # the app that uses the most memory
    share: float  # and how much of all memory
    battery: int | None = None
    plugged: bool = True

    def worries(self) -> list[str]:
        out = []
        if self.disk >= 95 or self.free < 5 * GB:
            out.append(f"your disk is nearly full, with {self.free / GB:.0f} gigabytes left")
        if self.memory >= 92:
            out.append(f"memory is {self.memory:.0f} percent full" + (f", mostly from {self.greedy}" if self.share >= 20 else ""))
        if self.cpu >= 90:
            out.append(f"the processor is at {self.cpu:.0f} percent")
        if self.battery is not None and not self.plugged and self.battery <= 20:
            out.append(f"the battery is at {self.battery} percent")
        return out


def health(seconds: float = 1.0) -> Health:
    memory, disk = psutil.virtual_memory(), shutil.disk_usage(Path.home())
    by_app: Counter[str] = Counter()
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"] and p.info["name"]:
            by_app[p.info["name"].removesuffix(".exe")] += p.info["memory_info"].rss
    name, used = by_app.most_common(1)[0] if by_app else ("", 0)
    power = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    return Health(psutil.cpu_percent(seconds), memory.percent, disk.free, 100 * disk.used / disk.total, name, 100 * used / memory.total,
                  None if power is None else round(power.percent), power is None or bool(power.power_plugged))


def online() -> float | None:
    """Seconds to reach the internet, or None."""
    began = time.monotonic()
    try:
        socket.create_connection(("1.1.1.1", 443), 3).close()
    except OSError:
        return None
    return time.monotonic() - began


def _list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


@tool("Check how the user's computer is doing: processor, memory, disk, battery, internet and what uses the most.")
def diagnose() -> str:
    h, net = health(), online()
    worries = h.worries() + ([] if net else ["there is no internet connection"])
    first = f"One thing: {worries[0]}." if len(worries) == 1 else f"{len(worries)} things: {_list(worries)}." if worries else "All systems are fine."
    rest = f"Processor at {h.cpu:.0f} percent, memory at {h.memory:.0f}, {h.free / GB:.0f} gigabytes free."
    if h.battery is not None:
        rest += f" Battery at {h.battery} percent{', charging' if h.plugged and h.battery < 100 else ''}."
    if h.greedy and h.share >= 10:
        rest += f" {h.greedy} uses the most memory."
    return f"{first} {rest}" + (" The internet is slow to answer." if net and net > 0.5 else "")


def _clock(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0")


def _weather() -> str:
    city = settings.load()["city"]
    return TOOLS["get_weather"].fn(city=city) if city else ""


def _calendar(now: datetime) -> str:
    if not os.environ.get("GOOGLE_CALENDAR_ICS"):
        return ""
    late = now.hour >= 20  # in the evening, tomorrow is what matters
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(1) if late else now
    end = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(1)
    found = [e for e in day.events(start, end) if e.whole_day or e.start >= start]
    when = "tomorrow" if late else "today"
    if not found:
        return f"Nothing {'more ' if not late and now.hour >= 10 else ''}on your calendar {when}."
    said = [e.title + ("" if e.whole_day else f" at {_clock(e.start)}") for e in found[:3]]
    return f"{when.capitalize()} you have {_list(said)}" + (f", and {len(found) - 3} more." if len(found) > 3 else ".")


def _reminders(now: datetime) -> str:
    end = (now + timedelta(1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    rows = store.query("SELECT text, due FROM reminders WHERE done=0 AND kind!='timer' AND due<? ORDER BY due", end)
    if not rows:
        return ""
    return "Reminders: " + _list([f"{r['text']} at {_clock(datetime.fromtimestamp(r['due']))}" for r in rows[:3]]) + "."


def _mail(_now: datetime) -> str:
    if not os.environ.get("GMAIL_ADDRESS") or not os.environ.get("GMAIL_APP_PASSWORD"):
        return ""
    first = TOOLS["check_email"].fn(count=1).split(" ")[0]
    return f"{first} unread email{'s' * (first != '1')}." if first.isdigit() else "No unread mail."


def _calls(now: datetime) -> str:
    n = len(store.query("SELECT ts FROM calls WHERE made=0 AND ts>?", now.timestamp() - 12 * 3600))
    return f"I took {n} call{'s' * (n != 1)} for you." if n else ""


def _fitness(now: datetime) -> str:
    from ultron import fitness

    return fitness.brief(now)


def _computer(_now: datetime) -> str:
    worries = health(0.3).worries()
    return f"One more thing: {_list(worries)}." if worries else ""


@tool("The user's spoken briefing: time, weather, calendar, reminders, mail, calls and anything wrong with the computer. "
      "For 'good morning', 'brief me', 'status report' or 'what did I miss'.", untrusted=True)
def briefing() -> str:
    now = datetime.now().astimezone()
    hello = "Good morning" if 4 <= now.hour < 12 else "Good afternoon" if now.hour < 18 and now.hour >= 12 else "Good evening"
    name = settings.load()["call_me"]
    said = [f"{hello}{', ' + name if name else ''}. It's {_clock(now)} on {now:%A}."]
    rows = []
    for what, part in (("Weather", lambda _n: _weather()), ("Calendar", _calendar), ("Reminders", _reminders), ("Mail", _mail), ("Calls", _calls), ("Fitness", _fitness), ("Computer", _computer)):
        try:
            words = part(now)
        except PROBLEMS as exc:
            words = str(exc)
        except Exception as exc:  # no internet, for one: the rest still counts
            log.info("Briefing without one part: %s", type(exc).__name__)
            continue
        if words:
            said.append(words)
            rows.append((what, _short(what, words)))
    if not settings.load()["city"]:
        said.append("Tell me your city once, like: my city is Pune, and I'll add the weather.")
    _shown.update(time=_clock(now), day=f"{hello}{', ' + name if name else ''}. {now:%A} {now.day} {now:%B}", rows=rows)
    return " ".join(said)


_shown: dict[str, Any] = {}  # the latest briefing, for the island


def _short(what: str, words: str) -> str:
    """The same without what the row is called: "Reminders: call the bank" is only "call the bank" there."""
    words = words.removeprefix(f"{what}: ").removeprefix("Today you have ").removeprefix("One more thing: ").rstrip(".")
    return words[:1].upper() + words[1:]


def panel() -> dict[str, Any]:
    return {"type": "panel", "panel": "briefing", **_shown}


@tool("Set the user's city, for the weather in their briefing.", {"city": "string"}, effect=True)
def set_city(city: str) -> str:
    said = TOOLS["get_weather"].fn(city=city)  # also proves that there is such a place
    before = settings.load()["city"]
    settings.save({"city": said.partition(":")[0][:60]})
    undo.can("your city is as it was", lambda: settings.save({"city": before}))
    return f"Got it. {said}"


@tool("Set what to call the user, such as boss or their first name. Empty stops it.", {"name": "string?"}, effect=True)
def set_call_me(name: str = "") -> str:
    name = name.strip(" .,!")
    if len(name) > 30 or not all(c.isalpha() or c in " '-." for c in name):
        raise ToolError("That's not something I can call you.")
    before = settings.load()["call_me"]
    settings.save({"call_me": name})
    undo.can("I'll call you what I did before", lambda: settings.save({"call_me": before}))
    return f"As you wish, {name}." if name else "Okay, no more names."


def strain(now: datetime) -> notice.Idea | None:
    """Something is about to go wrong with the computer. Said once a day at most."""
    h = health(0.3)
    worries = [w for w in h.worries() if "battery" not in w and "processor" not in w]  # those have their own, or pass by themselves
    if not worries:
        return None
    what = "disk" if "disk" in worries[0] else "memory"
    return notice.Idea(f"{what} {now:%F}", f"Careful, {worries[0]}.")
