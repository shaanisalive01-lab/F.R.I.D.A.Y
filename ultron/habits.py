"""Your habits: what you usually do around this time, and what you always do together. Learned from the list of things Ultron
did for you, which stays on this computer. It only ever offers, and stops offering what you turn down three times in a row."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import Any

from ultron import routines, store
from ultron.notice import Idea

DAYS = 21
OFTEN = 3  # different days before it is a habit
NEAR = 20  # minutes
TOGETHER = 300  # seconds
LEARNED = {"open_app", "open_website", "arrange_window", "set_volume", "set_theme", "set_timer"}
Step = tuple[str, str]  # the tool, its arguments as text


def _past(now: datetime) -> list[tuple[datetime, Step]]:
    out = []
    for r in store.query("SELECT ts, tool, args, result FROM actions WHERE ts>? ORDER BY ts", now.timestamp() - DAYS * 86400):
        if r["tool"] not in LEARNED or r["result"].startswith(("I couldn't", "I can't", "This computer", "That didn't", "There's no")):
            continue
        try:
            args = json.loads(r["args"])
            routines.words({"tool": r["tool"], "args": args})
        except (ValueError, KeyError, TypeError):
            continue
        out.append((datetime.fromtimestamp(r["ts"], now.tzinfo), _step(r["tool"], args)))
    return out


def _step(name: str, args: dict[str, Any]) -> Step:
    """The same whichever way it was written: "Zen" and "zen". An address keeps its capitals, they can matter."""
    text = json.dumps({k: float(v) if isinstance(v, int) else v for k, v in args.items()}, sort_keys=True)
    return name, text if name == "open_website" else text.lower()


def _say(step: Step) -> str:
    words = routines.words({"tool": step[0], "args": json.loads(step[1])})
    return {"set_timer": "start a ", "set_volume": "set the "}.get(step[0], "") + words[0].lower() + words[1:]


def around_now(now: datetime) -> Idea | None:
    """Something you did around this time on at least three days, and not yet today."""
    days: dict[Step, set[str]] = {}
    for then, step in _past(now):
        apart = abs((then.hour * 60 + then.minute) - (now.hour * 60 + now.minute))
        if step[0] in ("open_app", "open_website") and (then.date() == now.date() or min(apart, 1440 - apart) <= NEAR):
            days.setdefault(step, set()).add(f"{then:%F}")
    for step, when in sorted(days.items(), key=lambda kv: -len(kv[1])):
        if len(when) >= OFTEN and f"{now:%F}" not in when:
            what = _say(step)
            return Idea(f"habit:{what.replace(' ', '_')} {now:%F}", f"You usually {what} around now.", "Shall I?", step[0], json.loads(step[1]))
    return None


def _in_a_mode() -> set[Step]:
    return {_step(s["tool"], s["args"]) for r in store.query("SELECT steps FROM routines") for s in json.loads(r["steps"])}


def together(now: datetime) -> Idea | None:
    """Two things you keep doing right after each other: worth one phrase."""
    past, days = _past(now), {}
    for i, (then, one) in enumerate(past):
        for later, two in past[i + 1:]:
            if (later - then).total_seconds() > TOGETHER:
                break
            if one != two:
                days.setdefault((one, two), set()).add(f"{then:%F}")
    have = _in_a_mode()
    for pair, when in sorted(days.items(), key=lambda kv: -len(kv[1])):
        if len(when) < OFTEN or set(pair) <= have:
            continue
        steps: list[dict[str, Any]] = [{"tool": t, "args": json.loads(a)} for t, a in pair]
        hours = Counter(then.hour for then, s in past if s == pair[0]).most_common(1)[0][0]
        part = "morning" if 4 <= hours < 12 else "afternoon" if hours < 18 and hours >= 12 else "evening"
        name = next((n for n in (f"{part} setup", f"{part} setup two") if not routines.find(n)), "")
        if name:
            a, b = map(_say, pair)
            return Idea(f"together:{a}+{b}".replace(" ", "_"), f"You often {a} and then {b}.", f"Shall I make that one phrase, {name}?", "save_routine", {"name": name, "steps": steps})
    return None
