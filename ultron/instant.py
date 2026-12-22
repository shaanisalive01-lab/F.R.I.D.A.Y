"""Commands simple enough to answer without any AI, so they feel immediate."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

SITES = {
    "youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "github": "github.com",
    "whatsapp": "web.whatsapp.com", "maps": "maps.google.com", "calendar": "calendar.google.com",
}
_UNIT = {"s": 1 / 60, "m": 1, "h": 60}
_POLITE = re.compile(r"^\W*(?:(?:hey |ok(?:ay)? )?ultron\W+)?(?:please |can you |could you )?|(?:\s+please)?[\s.!?]*$", re.I)


def _open(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    name = {"you tube": "youtube", "you too": "youtube", "u2": "youtube"}.get(m[1].strip().lower(), m[1].strip())
    if name.lower() in SITES:
        return "open_website", {"url": SITES[name.lower()]}
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", name):
        return "open_website", {"url": name}
    return "open_app", {"name": name}


def _media(action: str):
    return lambda m: ("media", {"action": action})


def _voice(action: str):
    return lambda m: ("voice", {"action": action})


RULES: list[tuple[str, Any]] = [
    (r"(?:learn|train|remember|set ?up|teach you) my voice|learn (?:how )?i sound", _voice("learn")),
    (r"(?:forget|delete|remove) my voice", _voice("forget")),
    (r"stop|quiet|be quiet|shut up|enough|never ?mind", _voice("hush")),
    (r"(?:what(?:'s| is) the time|what time is it)(?: now)?",
     lambda m: f"It's {datetime.now().strftime('%I:%M %p').lstrip('0')}."),
    (r"what(?:'s| is) (?:the date|today'?s date)(?: today)?|what day is it(?: today)?",
     lambda m: f"It's {datetime.now():%A, %d %B}."),
    (r"(?:set |start )?(?:a )?(?:timer (?:for )?)?(\d+(?:\.\d+)?)[ -]?(s|m|h)(?:ec(?:ond)?|in(?:ute)?|(?:ou)?r)?s?(?: timer)?",
     lambda m: ("set_timer", {"minutes": float(m[1]) * _UNIT[m[2].lower()]}) if "timer" in m[0].lower() else None),
    (r"(?:turn )?(?:the )?volume up|(?:turn it up|louder)", _media("volume_up")),
    (r"(?:turn )?(?:the )?volume down|(?:turn it down|quieter)", _media("volume_down")),
    (r"(?:un)?mute", _media("mute")),
    (r"play|pause|resume|(?:play|pause|resume) (?:the )?(?:music|song|video)", _media("play_pause")),
    (r"(?:next|skip)(?: (?:the )?(?:song|track))?", _media("next")),
    (r"previous(?: (?:song|track))?", _media("previous")),
    (r"(?:open|launch|start) ((?!the\b|my\b|a\b)[\w.+/-]+(?: [\w.+-]+){0,2})", _open),
]
_RULES = [(re.compile(p, re.I), act) for p, act in RULES]


def match(said: str) -> str | tuple[str, dict[str, Any]] | None:
    """A finished answer, a (tool, args) call, or None to let the model handle it."""
    text = _POLITE.sub("", said.strip())
    for pattern, act in _RULES:
        if m := pattern.fullmatch(text):
            if (out := act(m)) is not None:
                return out
    return None
