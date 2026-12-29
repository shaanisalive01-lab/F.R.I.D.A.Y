"""Learning from mistakes. When you say "no, I meant ...", what you said and what you meant are kept on this computer: the AI
sees the ones that fit your next requests, and each one becomes a question in the exam."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from ultron import meaning, store
from ultron.safety import redact

MOST = 200
_START = r"\W*(?:ultron\W+)?"
CORRECT = re.compile(
    _START + r"(?:(?:no+|nope|wrong|not that(?: one)?|that(?:'s| is| was) (?:wrong|not (?:it|right|what i (?:asked|meant|wanted|said)(?: for)?)))\W+)+"
    r"(?:i (?:meant|said|wanted|asked for|asked you to|mean)|you should have) (?P<meant>.{2,200}?)\W*|" + _START + r"i (?:meant|actually meant) (?P<meant2>.{2,200}?)\W*", re.I)
WRONG = re.compile(
    _START + r"(?:no+\W+)?(?:(?:that|it)(?:'s| is| was) (?:wrong|not (?:it|right|what i (?:asked|meant|wanted|said)(?: for)?))|you (?:misunderstood(?: me)?|got (?:that|it|me) wrong|misheard(?: me)?)|"
    r"wrong (?:one|app|person|song|window|file))\W*", re.I)
# What is written to others isn't kept with a lesson.
_PRIVATE = {"text", "subject", "goal", "notes", "fact"}


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def meant(said: str) -> str:
    """What somebody says they meant, or nothing when this isn't a correction."""
    m = CORRECT.fullmatch(said)
    return (m["meant"] or m["meant2"]).strip() if m else ""


def add(said: str, wanted: str, tool: str = "", args: dict[str, Any] | None = None) -> None:
    kept = {k: v for k, v in (args or {}).items() if k not in _PRIVATE}
    said, wanted = redact(said[:300]), redact(wanted[:300])
    before = store.query("SELECT meant, times FROM lessons WHERE lower(said)=lower(?)", said)
    times = before[0]["times"] + 1 if before and _plain(before[0]["meant"]) == _plain(wanted) else 1
    store.run("DELETE FROM lessons WHERE lower(said)=lower(?)", said)
    store.run("INSERT INTO lessons (ts, said, meant, tool, args, times) VALUES (?,?,?,?,?,?)", time.time(), said, wanted, tool, redact(json.dumps(kept)), times)
    store.run("DELETE FROM lessons WHERE id <= (SELECT id FROM lessons ORDER BY id DESC LIMIT 1 OFFSET ?)", MOST)


def every() -> list[dict[str, Any]]:
    return store.query("SELECT * FROM lessons ORDER BY id DESC")


def exactly(said: str) -> str:
    """You corrected this very sentence the same way twice: what you mean by it. Once may have been a change of mind."""
    return next((x["meant"] for x in every() if x["meant"] and x["times"] > 1 and _plain(x["said"]) == _plain(said)), "")


def for_prompt(said: str, most: int = 3) -> str:
    known = [x for x in every() if x["meant"]]
    if not known:
        return ""
    near = meaning.closest(said, [x["said"] for x in known])
    if near:
        fit = [(n, x) for n, x in zip(near, known) if n >= 0.55]
    else:
        words = set(re.findall(r"\w{3,}", said.lower()))
        fit = [(len(words & have) / max(1, len(words | have)), x) for x in known if (have := set(re.findall(r"\w{3,}", x["said"].lower()))) & words]
        fit = [f for f in fit if f[0] >= 0.4]
    lines = [f'"{x["said"]}" meant "{x["meant"]}"' + (f" ({x['tool']})" if x["tool"] else "") for _, x in sorted(fit, key=lambda f: -f[0])[:most]]
    return "\nEarlier corrections, which may or may not fit now: " + "; ".join(lines) + "." if lines else ""


def questions() -> list[Any]:
    """Your own part of the exam."""
    from ultron.exam import Question

    return [Question(x["said"], (x["tool"],), part="your corrections", mine=True) for x in every() if x["tool"]]
