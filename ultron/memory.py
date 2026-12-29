"""What Ultron knows about you. It keeps what you tell it to remember and, once a chat has gone
quiet, lasting things it noticed in your own words. Never from web pages, mail, files or the
screen: those were written by others. See and delete everything under My Ultron in the tray."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from ultron import learning, llm, meaning, settings, store
from ultron.safety import redact
from ultron.tools import tool

log = logging.getLogger(__name__)
QUIET = 45  # seconds without a request before looking back at the chat
IN_PROMPT = 40
# Kept out even if the model picks them: secrets, and what people rarely want written down unasked.
SENSITIVE = re.compile(
    r"password|passcode|\bpin\b|\botp\b|\bcvv\b|card number|account number|aadhaar|\bpan\b|passport|\bssn\b|salary|\bdebt|"
    r"diagnos|disease|illness|medication|medicine|depress|anxi|therap|pregnan|\bhiv\b|disorder|"
    r"religio|\bcaste\b|politic|\bvot(?:e|ed|es|ing)\b|\bgay\b|lesbian|bisexual|transgender|sexual|arrest|convict", re.I)

ASK = """You keep a short list of lasting facts about one user, so an assistant can help them better.
Known facts, with numbers:
{known}

Below is what the user said lately. Pick only what will still matter in a month and is clearly about their life:
people and who they are to the user, work or studies, habits, routines, likes and dislikes, places, projects, plans.
Not one-off requests, moods, questions, guesses, or anything about health, money, religion, politics or secrets.
Write each as one short sentence starting with "The user" or a person's name. If a known fact is now wrong, list its number under "drop".
Answer with JSON only: {{"add": ["..."], "drop": [1]}}. Usually both are empty."""

_heard: list[str] = []
_last = 0.0


def heard(text: str) -> None:
    """Something the user said that needed thinking about."""
    global _last
    if settings.load()["learn"]:
        _heard.append(redact(text[:500]))
        del _heard[:-20]
        _last = time.monotonic()


def facts() -> list[dict[str, Any]]:
    return store.query("SELECT id, text, learned FROM facts ORDER BY id")


def for_prompt(said: str) -> str:
    """Everything, or once there is a lot: what fits this request, then the newest."""
    every = facts()
    if len(every) > IN_PROMPT:
        words = set(re.findall(r"\w{3,}", said.lower()))
        near = dict(zip((f["id"] for f in every), meaning.closest(said, [f["text"] for f in every])))
        score = lambda f: (len(words & set(re.findall(r"\w{3,}", f["text"].lower()))) + 3 * max(0.0, near.get(f["id"], 0.0) - 0.2), not f["learned"], f["id"])  # noqa: E731
        every = sorted(sorted(every, key=score, reverse=True)[:IN_PROMPT], key=lambda f: f["id"])
    return "; ".join(f["text"].rstrip(".") for f in every) or "nothing yet"


def add(text: str, learned: bool = False) -> bool:
    text = re.sub(r"\s+", " ", text).strip()[:200]
    plain = re.sub(r"\W", "", text.lower())
    if not plain or any(re.sub(r"\W", "", f["text"].lower()) == plain for f in facts()):
        return False
    store.run("INSERT OR IGNORE INTO facts (text, learned) VALUES (?,?)", text, int(learned))
    return True


def take(answer: str) -> list[str]:
    """Use the model's answer, as far as it follows the rules."""
    found = re.search(r"\{.*\}", answer, re.S)
    try:
        data = json.loads(found[0]) if found else {}
    except ValueError:
        return []
    fresh, gone = data.get("add"), data.get("drop")
    new = [f for f in (fresh if isinstance(fresh, list) else [])[:5]
           if isinstance(f, str) and 8 <= len(f) <= 200 and not SENSITIVE.search(f) and redact(f) == f and add(f, learned=True)]
    for n in (gone if isinstance(gone, list) else [])[:5]:
        if isinstance(n, int):
            store.run("DELETE FROM facts WHERE id=? AND learned=1", n)  # what you told it yourself stays
    return new


async def look_back() -> list[str]:
    said, _heard[:] = list(_heard), []
    known = "\n".join(f"{f['id']}. {redact(f['text'])}" for f in facts()[-80:]) or "none"

    async def nothing(_text: str) -> None:
        pass

    msg = await llm.chat([{"role": "system", "content": ASK.format(known=known)},
                          {"role": "user", "content": "\n".join(f"- {s}" for s in said)}], [], nothing)
    if not settings.load()["learn"]:  # switched off while it was thinking
        return []
    new = take(msg.get("content") or "")
    if new:
        log.info("Learned %d new things", len(new))
    return new


async def watch(idle: Callable[[], bool]) -> None:
    while True:
        await asyncio.sleep(settings.pace(10))
        if _heard and time.monotonic() - _last > QUIET and idle():
            try:
                await look_back()
            except Exception as exc:
                log.info("Couldn't look back at the chat: %s", type(exc).__name__)


def forget_all() -> None:
    _heard.clear()
    for table in ("facts", "people", "lessons"):
        store.run(f"DELETE FROM {table}")
    learning.forget()
    store.drop_backups()


@tool("Everything remembered about the user.")
def what_i_know() -> str:
    every = facts()
    return "I know: " + "; ".join(f["text"].rstrip(".") for f in every) + "." if every else "Nothing yet."


@tool("Forget everything remembered about the user.", effect=True, confirm=True,
      preview=lambda: {"title": "Forget everything about you?", "body": f"{len(facts())} things. This can't be undone.", "action": "Forget"})
def forget_everything() -> str:
    forget_all()
    return "Done. I've forgotten everything about you."
