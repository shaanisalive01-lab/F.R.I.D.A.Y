"""Routines: one phrase, like "study mode", that does several things in a row."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from ultron import store
from ultron.tools import PROBLEMS, TOOLS, ToolError, tool

# Only harmless things. Messages, calls and the like can't be put in. Closing an app still lets it ask to save.
ALLOWED = {"open_app", "open_website", "arrange_window", "set_timer", "set_reminder", "media", "set_volume", "set_theme", "close_app"}
LONGEST = 12


def key(name: str) -> str:
    name = re.sub(r"[^\w\s]", "", name.lower()).strip()
    return re.sub(r"^(?:my|the) | (?:routine|mode|protocol)$", "", name).strip()


def find(name: str) -> dict[str, Any] | None:
    want = key(name)
    return next((r for r in store.query("SELECT * FROM routines") if key(r["name"]) == want), None) if want else None


def check(steps: Any) -> list[dict[str, Any]]:
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except ValueError:
            steps = None
    if not isinstance(steps, list) or not 1 <= len(steps) <= LONGEST:
        raise ToolError("A routine needs between 1 and 12 steps.")
    out = []
    for s in steps:
        name = s.get("tool") if isinstance(s, dict) else None
        if name not in ALLOWED:
            raise ToolError(f"A routine can open apps and sites, close apps, arrange windows, set timers and reminders, and change the sound and theme. It can't use {name}.")
        out.append({"tool": name, "args": TOOLS[name].check(s.get("args") or {})})
    return out


def words(step: dict[str, Any]) -> str:
    a = step["args"]
    return {
        "open_app": lambda: f"Open {a['name']}",
        "open_website": lambda: f"Open {a['url']}",
        "arrange_window": lambda: f"{a.get('app') or 'This window'}: {a['place']}" + (f" with {a['other_app']}" if a.get("other_app") else ""),
        "set_timer": lambda: f"Timer for {a['minutes']:g} minutes",
        "set_reminder": lambda: f"Remind me: {a['text']}",
        "set_volume": lambda: f"Volume to {a['percent']:g}%",
        "set_theme": lambda: f"{a['look'].capitalize()} mode for Windows",
        "close_app": lambda: f"Close {a['app']}",
        "media": lambda: a["action"].replace("_", " ").capitalize(),
    }[step["tool"]]()


def _card(name: str, steps: Any) -> dict[str, str]:
    from ultron import instant

    if not key(name) or len(name) > 40:
        raise ToolError("What should I call the routine?")
    if not find(name) and instant.match(name):
        raise ToolError(f"{name} already means something to me. Pick another name.")
    return {"title": f"{'Change' if find(name) else 'Save'} the routine {name}?",
            "body": "\n".join(f"{i}. {words(s)}" for i, s in enumerate(check(steps), 1)), "action": "Save"}


@tool("Save a routine: a phrase that does several steps in order. Steps may use: open_app {name}, open_website {url}, "
      "arrange_window {place, app, other_app}, set_timer {minutes}, set_reminder {text, in_minutes}, media {action}, set_volume {percent}, set_theme {look: dark or light}, close_app {app}. Also when they say mode.",
      effect=True, confirm=True, preview=_card, raw={
          "type": "object", "required": ["name", "steps"], "properties": {
              "name": {"type": "string"},
              "steps": {"type": "array", "items": {"type": "object", "required": ["tool", "args"], "properties": {
                  "tool": {"type": "string", "enum": sorted(ALLOWED)}, "args": {"type": "object"}}}}}})
def save_routine(name: str, steps: Any) -> str:
    from ultron import undo

    steps, old = check(steps), find(name)
    if old:
        store.run("DELETE FROM routines WHERE name=?", old["name"])
    store.run("INSERT INTO routines VALUES (?,?)", name.strip(), json.dumps(steps))

    def back() -> None:
        store.run("DELETE FROM routines WHERE name=?", name.strip())
        if old:
            store.run("INSERT INTO routines VALUES (?,?)", old["name"], old["steps"])

    undo.can(f"{name.strip()} is as it was", back)
    return f"Saved. Say \"{name.strip()}\" any time."


@tool("Run a saved routine by its name.", {"name": "string"}, effect=True)
def run_routine(name: str) -> str:
    r = find(name)
    if not r:
        raise ToolError(f"I don't have a routine called {name}.")
    failed, done, opened = [], 0, False
    for step in check(r["steps"]):
        try:
            if step["tool"] == "media" and opened:  # the player needs a moment before it can play
                time.sleep(4)
            _do(step)
            done += 1
            opened = step["tool"] in ("open_app", "open_website")
        except PROBLEMS as exc:
            if step["tool"] == "close_app" and "can't see a window" in str(exc):
                done += 1  # it wasn't open, which is what was wanted
                continue
            failed.append(str(exc))
        except Exception:
            failed.append(f"{words(step)} didn't work.")
    if not done:
        raise ToolError(" ".join(failed[:2]))
    return f"{r['name'].capitalize()} is on." + (f" Except: {' '.join(failed[:3])}" if failed else "")


def _do(step: dict[str, Any]) -> None:
    fn, args = TOOLS[step["tool"]].fn, step["args"]
    if step["tool"] != "arrange_window":
        fn(**args)
        return
    until = time.monotonic() + 10  # an app opened a moment ago needs time to show its window
    while True:
        try:
            fn(**args)
            return
        except PROBLEMS as exc:
            if "can't see a window" not in str(exc) or time.monotonic() > until:
                raise
            time.sleep(0.5)


@tool("List the saved routines and what they do.", when="routine|mode")
def list_routines() -> str:
    rows = store.query("SELECT * FROM routines ORDER BY name")
    return "\n".join(f"{r['name']}: {', '.join(words(s) for s in check(r['steps']))}" for r in rows) or "No routines yet."


@tool("Delete a saved routine.", {"name": "string"}, effect=True, confirm=True, when="routine|mode",
      preview=lambda name: {"title": f"Delete the routine {name}?", "body": "", "action": "Delete"})
def delete_routine(name: str) -> str:
    r = find(name)
    if not r:
        raise ToolError(f"I don't have a routine called {name}.")
    from ultron import undo

    store.run("DELETE FROM routines WHERE name=?", r["name"])
    undo.can(f"{r['name']} is back", lambda: store.run("INSERT INTO routines VALUES (?,?)", r["name"], r["steps"]))
    return f"Deleted {r['name']}."
