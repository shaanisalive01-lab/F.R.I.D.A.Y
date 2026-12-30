"""The voices of other people: your family and friends, by name. They can ask Ultron harmless things; what is yours stays yours."""

from __future__ import annotations

import re

from ultron import config, people
from ultron.tools import ToolError, tool


def _guests():
    try:
        from ultron.voiceid import Guests
    except ImportError:
        raise ToolError("The voice part isn't installed, so I can't tell voices apart.") from None
    return Guests()


def resolve(name: str) -> str:
    """"my brother" is whoever you said that is."""
    said = re.sub(r"(?:'s|’s)$", "", name.strip())
    name = people.who(said) or said
    if people.role(said) and not people.who(said):
        raise ToolError(f"What's the name of your {people.role(said)}? Say: my {people.role(said)} is, and the name.")
    if not re.fullmatch(r"[^\W\d_][\w' .-]{0,29}", name):
        raise ToolError("What's their name?")
    return name if name != name.lower() else name.title()


@tool("Learn the voice of somebody else, such as a friend or family member, so that Ultron knows them by name. They must be there to read five sentences. For the user's own voice they say: learn my voice.", {"name": "string"}, effect=True, when="voice|speak|know")
def learn_person(name: str) -> str:
    from ultron.voiceid import GUESTS

    name, known = resolve(name), _guests()
    if not (config.HOME / "voice.npz").exists():
        raise ToolError("I have to know your voice first, or I'd take everybody for you. Say: learn my voice.")
    if len(known.prints) >= GUESTS and not known.named(name):
        raise ToolError(f"I can know {GUESTS} other voices. Tell me whose to forget first.")
    return f"{name}, please read the lines on the island out loud."


@tool("Forget the voice of somebody else whom Ultron knew by name.", {"name": "string"}, effect=True, when="voice|speak|know")
def forget_person(name: str) -> str:
    name = resolve(name)
    if not _guests().forget(name):
        raise ToolError(f"I don't know the voice of {name}.")
    return f"I don't know {name}'s voice any more."


@tool("Whose voices Ultron knows.", when="voice|who|speak|know")
def known_voices() -> str:
    names = sorted(_guests().prints)
    mine = "yours" if (config.HOME / "voice.npz").exists() else ""
    every = [*([mine] if mine else []), *(f"{n}'s" for n in names)]
    return f"I know {', '.join(every[:-1]) + ' and ' if len(every) > 1 else ''}{every[-1]}." if every else "I don't know any voice yet. Say: learn my voice."
