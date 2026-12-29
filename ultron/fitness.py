"""Food and workouts, logged by voice. Calories are estimates by the AI, and are said as such. All of it stays in the database on
this computer; only what you say while logging goes to your AI."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from typing import Any

from ultron import store, undo
from ultron.tools import ToolError, tool

SCHEMA = """
CREATE TABLE IF NOT EXISTS food (id INTEGER PRIMARY KEY, ts REAL, what TEXT, calories REAL, protein REAL);
CREATE TABLE IF NOT EXISTS sets (id INTEGER PRIMARY KEY, ts REAL, exercise TEXT, sets REAL, reps REAL, weight REAL, minutes REAL);
"""
store.SCHEMA += SCHEMA
LOWEST = 1200  # a daily target below this isn't one to help with
WHEN = r"\b(?:ate|eat|eaten|food|meal|breakfast|lunch|dinner|snack|calori|protein|diet|workout|work(?:ed)? out|gym|exercise|train|sets?|reps?|push|pull|squat|bench|deadlift|curl|run|ran|muscle|fitness|leg day|kg|drank|had)"

# Which muscles an exercise is for. The first part that fits counts, so the special ones come first.
MUSCLES: list[tuple[str, tuple[str, ...]]] = [
    (r"leg curl|hamstring|romanian|rdl|good morning", ("hamstrings", "glutes")),
    (r"leg extension", ("quads",)), (r"leg raise|sit.?up|crunch|plank|\babs?\b|core|hanging", ("abs",)),
    (r"calf|calves", ("calves",)), (r"hip thrust|glute", ("glutes", "hamstrings")),
    (r"squat|lunge|leg press|step.?up|cycl|bike", ("quads", "glutes")),
    (r"dead.?lift", ("back", "glutes", "hamstrings")),
    (r"tricep|skull|push.?down|\bdips?\b", ("triceps",)),
    (r"overhead|shoulder|military|lateral|delt|arnold", ("shoulders", "triceps")),
    (r"bench|push.?up|press.?up|chest|\bfly|\bflies|pec", ("chest", "triceps")),
    (r"pull.?up|chin.?up|lat |pull.?down|\brow", ("back", "biceps")), (r"curl|bicep", ("biceps",)), (r"shrug|trap", ("back",)),
    (r"run|jog|sprint|walk|treadmill|skipping|jump", ("quads", "calves")), (r"swim", ("back", "shoulders")),
]
GROUPS = ("chest", "shoulders", "biceps", "triceps", "abs", "back", "glutes", "quads", "hamstrings", "calves")


def muscles(exercise: str) -> tuple[str, ...]:
    return next((m for words, m in MUSCLES if re.search(words, exercise, re.I)), ())


def _midnight(back: int = 0) -> float:
    return (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=back)).timestamp()


def _target() -> dict[str, float]:
    return json.loads(store.note("food target") or "{}")


def eaten() -> tuple[float, float]:
    rows = store.query("SELECT calories, protein FROM food WHERE ts>=?", _midnight())
    return sum(r["calories"] for r in rows), sum(r["protein"] or 0 for r in rows)


def worked(days: int = 7) -> dict[str, float]:
    """How many sets each muscle had. Something without sets, like a run, counts as three."""
    out = dict.fromkeys(GROUPS, 0.0)
    for r in store.query("SELECT exercise, sets FROM sets WHERE ts>=?", _midnight(days - 1)):
        for n, m in enumerate(muscles(r["exercise"])):
            out[m] += (r["sets"] or 3) * (1 if n == 0 else 0.5)
    return out


def _g(n: float) -> str:
    return f"{n:,.0f}"


def _standing() -> str:
    cal, protein = eaten()
    goal = _target()
    if not goal.get("calories"):
        return f"About {_g(cal)} calories today."
    left = goal["calories"] - cal
    said = f"About {_g(cal)} of {_g(goal['calories'])} calories today, " + (f"{_g(left)} left." if left >= 0 else f"{_g(-left)} over.")
    return said + (f" Protein {_g(protein)} of {_g(goal['protein'])} grams." if goal.get("protein") else "")


def food_panel() -> dict[str, Any]:
    cal, protein = eaten()
    goal = _target()
    return {"type": "panel", "panel": "food", "calories": round(cal), "protein": round(protein), "goal": goal.get("calories", 0), "protein_goal": goal.get("protein", 0),
            "rows": [f"{r['what']}, {_g(r['calories'])}" for r in store.query("SELECT what, calories FROM food WHERE ts>=? ORDER BY ts DESC LIMIT 4", _midnight())]}


def workout_panel() -> dict[str, Any]:
    return {"type": "panel", "panel": "workout", "muscles": worked(), "rows": [_line(r) for r in store.query(
        "SELECT * FROM sets WHERE ts>=? ORDER BY ts DESC LIMIT 4", _midnight())]}


def _line(r: dict[str, Any]) -> str:
    how = f"{r['sets']:g} × {r['reps']:g}" if r["sets"] and r["reps"] else f"{r['sets']:g} sets" if r["sets"] else f"{r['reps']:g} reps" if r["reps"] else ""
    return " ".join(filter(None, [r["exercise"], how, f"at {r['weight']:g} kg" if r["weight"] else "", f"{r['minutes']:g} min" if r["minutes"] else ""]))


PANELS = {"log_food": food_panel, "food_today": food_panel, "set_food_target": food_panel, "log_workout": workout_panel, "workouts": workout_panel}


@tool("Log what the user ate or drank. calories (and protein in grams) are for all of it together: use their number, otherwise your own best estimate.",
      {"what": "string", "calories": "number", "protein": "number?"}, effect=True, when=WHEN)
def log_food(what: str, calories: float, protein: float = 0) -> str:
    if not 0 <= calories <= 6000 or not 0 <= protein <= 400:
        raise ToolError("That number can't be right. How much was it?")
    number = store.run("INSERT INTO food (ts, what, calories, protein) VALUES (?,?,?,?)", time.time(), what.strip()[:120], calories, protein)
    undo.can(f"{what} is off the list", lambda: store.run("DELETE FROM food WHERE id=?", number))
    return f"Logged {what}, about {_g(calories)} calories. {_standing()}"


@tool("How much the user has eaten today: calories, protein and what is left of their target.", when=WHEN)
def food_today() -> str:
    rows = store.query("SELECT what FROM food WHERE ts>=? ORDER BY ts", _midnight())
    return f"{_standing()} You had {', '.join(r['what'] for r in rows)}." if rows else "You haven't logged any food today."


@tool("Set the user's daily target for calories, and protein in grams if they say so.", {"calories": "number", "protein": "number?"}, effect=True, when=WHEN + "|target|goal")
def set_food_target(calories: float, protein: float = 0) -> str:
    if calories < LOWEST:
        raise ToolError(f"That's very little: under {LOWEST:,} calories a day is something to do only with a doctor. Pick a higher target.")
    if calories > 8000 or not 0 <= protein <= 400:
        raise ToolError("That number can't be right.")
    before = store.note("food target") or "{}"
    store.note("food target", json.dumps({"calories": calories, "protein": protein}))
    undo.can("your target is as it was", lambda: store.note("food target", before))
    return f"Your target is {_g(calories)} calories a day" + (f" and {_g(protein)} grams of protein." if protein else ".") + f" {_standing()}"


@tool("Log an exercise the user did, one call for each. weight is in kilograms; minutes is for running and the like.",
      {"exercise": "string", "sets": "number?", "reps": "number?", "weight": "number?", "minutes": "number?"}, effect=True, when=WHEN)
def log_workout(exercise: str, sets: float = 0, reps: float = 0, weight: float = 0, minutes: float = 0) -> str:
    exercise = exercise.strip()[:60]
    if not all(0 <= n <= most for n, most in ((sets, 50), (reps, 1000), (weight, 700), (minutes, 1440))):
        raise ToolError("That number can't be right. Say it again?")
    best = store.query("SELECT max(weight) AS w FROM sets WHERE lower(exercise)=lower(?)", exercise)[0]["w"]
    row = {"exercise": exercise, "sets": sets, "reps": reps, "weight": weight, "minutes": minutes}
    number = store.run("INSERT INTO sets (ts, exercise, sets, reps, weight, minutes) VALUES (?,?,?,?,?,?)", time.time(), *row.values())
    undo.can(f"{exercise} is off the list", lambda: store.run("DELETE FROM sets WHERE id=?", number))
    return f"Logged {_line(row)}." + (f" That's your heaviest yet, {weight - best:g} more than before." if best and weight > best else "")


@tool("What the user trained in the last seven days, which muscles got little, and what their routine says for today.", when=WHEN)
def workouts() -> str:
    rows = store.query("SELECT * FROM sets WHERE ts>=? ORDER BY ts", _midnight(6))
    plan = _plan().get(f"{datetime.now():%A}".lower(), "")
    today = f" Your routine for today: {plan}." if plan else ""
    if not rows:
        return "Nothing logged in the last seven days." + today
    days = len({datetime.fromtimestamp(r["ts"]).date() for r in rows})
    little = [m for m, n in worked().items() if n < 1]
    return (f"{days} day{'s' * (days != 1)} of training this week: {', '.join(dict.fromkeys(r['exercise'] for r in rows))}."
            + (f" Nothing yet for {', '.join(little[:3])}." if little else "") + today)


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _plan() -> dict[str, str]:
    return json.loads(store.note("workout plan") or "{}")


@tool("Save the user's workout routine for one day of the week, e.g. day monday, exercises 'bench press 3x8, dips 3x10'. Empty exercises makes it a rest day.",
      {"day": "string", "exercises": "string?"}, effect=True, when=WHEN + "|routine|plan|rest day")
def set_workout_day(day: str, exercises: str = "") -> str:
    day = day.strip().lower()
    if day not in DAYS:
        raise ToolError("Which day of the week?")
    before = store.note("workout plan") or "{}"
    store.note("workout plan", json.dumps({**_plan(), day: exercises.strip()[:300]}))
    undo.can(f"{day.capitalize()} is as it was", lambda: store.note("workout plan", before))
    return f"{day.capitalize()}: {exercises.strip() or 'rest'}."


# -- without being asked ----------------------------------------------------------


def brief(now: datetime) -> str:
    """One line for the briefing, for whoever uses this."""
    said = []
    plan = _plan().get(f"{now:%A}".lower(), "")
    done = store.query("SELECT id FROM sets WHERE ts>=? LIMIT 1", _midnight())
    if plan and not done:
        said.append(f"Training today: {plan}.")
    if now.hour >= 12 and eaten()[0]:
        said.append(_standing())
    elif goal := _target().get("calories"):
        said.append(f"Your target is {_g(goal)} calories.")
    return " ".join(said)


def remind(now: datetime) -> Any:
    """Forgot to log? Only if you usually do: on three of the last seven days."""
    from ultron.notice import Idea

    if now.hour < 19:
        return None
    for table, text in (("food", "You haven't logged any food today. Tell me what you had."), ("sets", "")):
        days = {datetime.fromtimestamp(r["ts"]).date() for r in store.query(f"SELECT ts FROM {table} WHERE ts>=?", _midnight(7))}
        if now.date() in days:
            continue
        if table == "sets":
            plan = _plan().get(f"{now:%A}".lower(), "")
            if plan:
                return Idea(f"workout {now:%F}", f"Today is a training day: {plan}. Tell me if you did it.")
        elif len(days) >= 3:
            return Idea(f"food {now:%F}", text)
    return None
