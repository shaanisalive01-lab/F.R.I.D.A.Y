"""Who people are to you ("my brother"), and names that were heard a little differently."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

from ultron import store, undo
from ultron.tools import ToolError, tool

ROLES = {
    "mother": "mum mom mummy mommy mama ma amma", "father": "dad daddy papa pa appa", "brother": "bro", "sister": "sis", "wife": "", "husband": "",
    "girlfriend": "gf", "boyfriend": "bf", "partner": "", "boss": "manager", "teacher": "", "best friend": "bestie", "grandmother": "grandma granny nana nani dadi",
    "grandfather": "grandpa granddad nanu dada", "uncle": "", "aunt": "auntie aunty", "cousin": "", "roommate": "flatmate", "son": "", "daughter": "", "tutor": "", "coach": "trainer"}
_WORDS = {w: role for role, others in ROLES.items() for w in (role, *others.split())}
ANY = "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True))


def role(said: str) -> str:
    """"my mum" -> "mother"."""
    return _WORDS.get(re.sub(r"^(?:my|our|the) ", "", said.strip().lower()), "")


def who(said: str) -> str:
    """The name behind "my brother", or nothing."""
    is_role = role(said)
    rows = store.query("SELECT name FROM people WHERE role=?", is_role) if is_role else []
    return rows[0]["name"] if rows else ""


def sound(name: str) -> str:
    """Roughly how a name sounds, so Raoul and Rahul, or Priya and Preeya, are close."""
    n = "".join(c for c in unicodedata.normalize("NFD", name.lower()) if c.isalpha() and unicodedata.category(c) != "Mn")
    for a, b in (("ph", "f"), ("sh", "s"), ("ck", "k"), ("ch", "c"), ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "u"), ("aa", "a"), ("w", "v"), ("z", "s"), ("q", "k"), ("y", "i")):
        n = n.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"(?<!^)h", "", n))


def alike(a: str, b: str) -> float:
    x, y = sound(a), sound(b)
    if not x or not y:
        return 0.0
    if x == y:
        return 1.0
    return difflib.SequenceMatcher(None, x, y).ratio() if min(len(x), len(y)) >= 4 else 0.0


def heard_as(name: str, everyone: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The contact a misheard name most likely stands for. The card always shows the real name before anything happens."""
    def fit(c: dict[str, Any]) -> float:
        parts = c["name"].split()
        return max([alike(name, c["name"]), *([alike(name, p) for p in parts] if " " not in name.strip() else [])])

    best = sorted(((fit(c), c) for c in everyone), key=lambda f: -f[0])
    if not best or best[0][0] < 0.8:
        return []
    return [c for f, c in best if best[0][0] - f < 0.08]


@tool("Save who somebody is to the user, e.g. role brother and name Rahul Sharma, so 'text my brother' works.", {"role": "string", "name": "string"}, effect=True)
def know_person(role: str, name: str) -> str:
    from ultron import memory

    what, name = globals()["role"](role), name.strip()
    if not what or not name or len(name) > 60:
        raise ToolError("I can keep who your family, friends, boss or teachers are. Who is it?")
    before = store.query("SELECT name FROM people WHERE role=?", what)
    found = store.find_contacts(name)
    name = found[0]["name"] if len(found) == 1 else name
    store.run("INSERT OR REPLACE INTO people VALUES (?,?)", what, name)
    memory.add(f"{name} is the user's {what}")

    def back() -> None:
        store.run("DELETE FROM people WHERE role=?", what)
        for r in before:
            store.run("INSERT INTO people VALUES (?,?)", what, r["name"])
        store.run("DELETE FROM facts WHERE text=?", f"{name} is the user's {what}")

    undo.can(f"{name} is your {what}", back)
    return f"Got it: {name} is your {what}." + ("" if found else f" I don't have a number for {name} yet.")
