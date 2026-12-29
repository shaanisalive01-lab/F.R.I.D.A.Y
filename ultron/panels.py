"""What the island can show besides words: a tool's name -> what makes its panel, from what is on this computer."""

from __future__ import annotations

import logging
import os
import shutil
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil

from ultron import day, fitness, jobs, lookout, notice, schedule, settings, status, store, undo
from ultron.tools import TOOLS, ToolError, tool

log = logging.getLogger(__name__)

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


# -- my day, reminders, watches, jobs and the computer --


def _rows(title: str, below: str, rows: list[tuple[str, str]]) -> dict[str, Any]:
    return {"type": "panel", "panel": "rows", "time": title, "day": below, "rows": rows[:6]}


def _many(n: int, what: str) -> str:
    return f"{n} {what}{'s' * (n != 1)}"


def _when(ts: float) -> str:
    then, days = datetime.fromtimestamp(ts), (datetime.fromtimestamp(ts).date() - datetime.now().date()).days
    return ("" if days == 0 else "Tomorrow " if days == 1 else f"{then:%a} " if days < 7 else f"{then.day} {then:%b} ") + then.strftime("%I:%M %p").lstrip("0")


def reminders() -> list[dict[str, Any]]:
    return [{"id": r["id"], "text": r["text"], "due": r["due"], "when": _when(r["due"]), "every": r["every"], "timer": r["kind"] == "timer"}
            for r in store.query("SELECT * FROM reminders WHERE done=0 ORDER BY due LIMIT 12")]


def watches() -> list[str]:
    return [lookout._name(w) + (f", for {w['until']}" if w["until"] else "") for w in store.query("SELECT * FROM watches")]


def working() -> list[dict[str, Any]]:
    return [{"title": j.title, "text": j.text, "done": j.done, "of": j.of} for j in jobs.running]


def computer() -> dict[str, Any]:
    """Quick numbers, without looking at every program."""
    disk, power = shutil.disk_usage(Path.home()), notice.power()
    return {"processor": round(psutil.cpu_percent(None)), "memory": round(psutil.virtual_memory().percent), "disk": round(100 * disk.used / disk.total), "free": round(disk.free / 1e9),
            "battery": power[0] if power else None, "plugged": power[1] if power else True}


_slow: dict[str, Any] = {"at": -1e9, "events": [], "weather": "", "problem": ""}
SLOWLY = 600  # seconds between two looks at the calendar and the weather


def today() -> dict[str, Any]:
    """Today's appointments and the weather, looked up now and then."""
    if time.monotonic() - _slow["at"] < SLOWLY:
        return _slow
    now, out = datetime.now().astimezone(), {"at": time.monotonic(), "events": [], "weather": "", "problem": ""}
    try:
        if os.environ.get("GOOGLE_CALENDAR_ICS"):
            end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(1)
            out["events"] = [{"title": e.title, "when": "All day" if e.whole_day else _when(e.start.timestamp()), "at": 0 if e.whole_day else e.start.timestamp()} for e in day.events(now, end)][:8]
        else:
            out["problem"] = "Connect your calendar in the tray to see your day here."
    except Exception as exc:
        log.info("No calendar for the command centre: %s", type(exc).__name__)
        out["problem"] = "I can't reach your calendar right now."
    if city := settings.load()["city"]:
        try:
            out["weather"] = TOOLS["get_weather"].fn(city=city)
        except Exception as exc:
            log.info("No weather for the command centre: %s", type(exc).__name__)
    _slow.update(out)
    return _slow


def _day() -> dict[str, Any]:
    now = today()
    rows = [(e["when"], e["title"]) for e in now["events"]] + ([("Weather", now["weather"].rstrip("."))] if now["weather"] else [])
    return _rows(_many(len(now["events"]), "appointment"), f"{datetime.now():%A}", rows)


def _reminding() -> dict[str, Any]:
    rows = reminders()
    return _rows(_many(len(rows), "reminder"), "coming up", [(r["when"], r["text"]) for r in rows])


def _watching() -> dict[str, Any]:
    rows = watches()
    return _rows(_many(len(rows), "watch").replace("watchs", "watches"), "I keep an eye on", [("·", w) for w in rows])


def _planned() -> dict[str, Any]:
    rows = schedule.every_one()
    return _rows(_many(len(rows), "task"), "that I do by myself", [("Paused" if r["paused"] else _when(r["due"]), r["task"]) for r in rows])


def _doing() -> dict[str, Any]:
    rows = working()
    return _rows(_many(len(rows), "job"), "in the background", [(f"{j['done']} of {j['of']}" if j["of"] else "Now", f"{j['title']}: {j['text']}") for j in rows])


def _health() -> dict[str, Any]:
    c = computer()
    rows = [("Processor", f"{c['processor']}%"), ("Memory", f"{c['memory']}%"), ("Disk", f"{c['disk']}% full, {c['free']} GB free")]
    if c["battery"] is not None:
        rows.append(("Battery", f"{c['battery']}%{', charging' if c['plugged'] and c['battery'] < 100 else ''}"))
    return _rows(f"{max(c['processor'], c['memory'])}%", "is the busiest part of your computer", rows)


PANELS |= {"calendar_events": _day, "list_reminders": _reminding, "list_watches": _watching, "list_schedules": _planned, "list_jobs": _doing, "diagnose": _health}


def fits(tool: str, args: dict[str, Any]) -> bool:
    """Whether its panel shows what was asked: the one with your day is about today."""
    return tool in PANELS and not (tool == "calendar_events" and (str(args.get("day") or "today").lower() != "today" or float(args.get("days") or 1) > 1))


def centre() -> dict[str, Any]:
    """Everything the command centre shows."""
    now, food = today(), fitness.food_panel()
    return {**look(), "name": settings.load()["call_me"], "events": now["events"], "weather": now["weather"], "problem": now["problem"], "jobs": working(), "reminders": reminders(), "watches": watches(),
            "schedules": [{"task": r["task"], "when": "Paused" if r["paused"] else _when(r["due"]), "often": r["often"]} for r in schedule.every_one()][:6], "computer": computer(),
            "food": {k: food[k] for k in ("calories", "goal")} if food["calories"] or food["goal"] else None, "trained": sum(n >= 1 for n in fitness.worked().values())}


@tool("Open or close Ultron's command centre: a full screen with the user's day, jobs, reminders, watches, music and the computer's health. action is open or close.", {"action": "string?"}, effect=True)
def command_centre(action: str = "open") -> str:
    return "Closed." if action.strip().lower() == "close" else "Here's your command centre."
