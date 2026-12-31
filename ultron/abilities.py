"""Which abilities fit a request. A model that sees ten to choose from makes fewer mistakes than one that sees forty, and
answers sooner. When the right one was left out after all, the AI can ask for the rest."""

from __future__ import annotations

import functools

from ultron import learning, meaning
from ultron.exam import DATA

SHOWN = 10
# What people want most, however they say it
ALWAYS = ("web_search", "open_app", "send_message", "set_reminder", "control_screen", "look_at_screen")
MORE = {"type": "function", "function": {
    "name": "more_abilities", "description": "Get the rest of your abilities, when none of the ones you see now can do what the user wants. Always try this before saying you can't.",
    "parameters": {"type": "object", "properties": {"for_what": {"type": "string"}}, "required": ["for_what"]}}}


@functools.lru_cache(1)
def examples() -> dict[str, list[str]]:
    out = {}
    for line in (DATA / "abilities.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, said = line.partition(": ")
            out[name] = [s.strip() for s in said.split(";")]
    return out


def scores(said: str) -> dict[str, float]:
    """How well each ability fits: what the trained network says, or until then the most similar thing people say for it.
    Empty without the meaning model."""
    if known := learning.guess(said):
        return known
    names = [(n, e) for n, some in examples().items() for e in some]
    near = meaning.closest(said, [e for _, e in names])
    out: dict[str, float] = {}
    for (n, _), s in zip(names, near):
        out[n] = max(s, out.get(n, -1.0))
    return out


SURE = 0.3  # above this the network is right 9 times in 10, more often than the AI by itself: docs/research.md


def likely(said: str) -> str:
    """The one ability this request most probably needs, or nothing when that isn't clear."""
    now = learning.guess(said)
    best = max(now, key=lambda n: now[n], default="")
    return best if best and now[best] >= SURE else ""


def hint(said: str) -> str:
    """What the AI is told about it."""
    now = learning.guess(said)
    best = sorted(now, key=lambda n: -now[n])[:3]
    if not best or now[best[0]] < 0.12:
        return ""
    if now[best[0]] >= SURE:
        return f"For the latest request the right tool is probably {best[0]}. Use it unless that is clearly wrong or you only have to answer.\n"
    return f"If the latest request needs a tool, it is probably one of: {', '.join(n for n in best if now[n] >= 0.05)}.\n"


def fitting(said: str, before: str = "", lately: tuple[str, ...] = ()) -> set[str] | None:
    """The abilities to show for a request, or None for all of them. `before` is what was asked just before, for "and in Mumbai?"."""
    now = scores(said)
    if not now:
        return None
    if before:
        for name, s in scores(before).items():
            now[name] = max(now.get(name, 0.0), s / 2 if learning._reflex else s - 0.1)
    best = sorted(now, key=lambda n: -now[n])[:SHOWN]
    return {*best, *ALWAYS, *lately}
