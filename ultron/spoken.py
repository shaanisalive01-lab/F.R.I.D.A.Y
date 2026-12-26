"""From written to spoken: where a sentence really ends, and how a person would say the numbers and signs in it."""

from __future__ import annotations

import re

# "Dr. Sharma" is not the end of a sentence.
_SHORT = "".join(rf"(?<!\b{s}\.)" for s in ("Dr", "Mr", "Ms", "Mrs", "St", "vs", "e\\.g", "i\\.e", "a\\.m", "p\\.m", "approx"))
END = rf"[.!?।]{_SHORT}"
_BREAK = re.compile(rf"(?<=[.!?।]){_SHORT}\s+|\n+")
_WHOLE = re.compile(rf"[\s\S]*{END}(?=\s)")


def sentences(text: str) -> list[str]:
    return [s for s in _BREAK.split(text.strip()) if re.search(r"\w", s)]


def finished(text: str) -> str:
    """The part of a reply still being written that is made of whole sentences."""
    m = _WHOLE.match(text)
    return m[0] if m else ""


_COINS = {"$": ("dollar", "cent"), "€": ("euro", "cent"), "£": ("pound", "pence"), "₹": ("rupee", "paise")}


def _money(m: re.Match[str]) -> str:
    unit, small = _COINS[m[1]]
    whole, part, size = m[2], m[3], m[4]
    if size:  # "$2.5 million"
        return f"{whole}{'.' + part if part else ''} {size} {unit}s"
    out = f"{whole} {unit}{'s' * (whole != '1')}"
    if part and int(part):
        cents = int(part.ljust(2, "0"))
        out += f" and {cents} {small}{'s' * (small == 'cent' and cents != 1)}"
    return out


OCLOCK = "o'clock"
_NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()


def _clock(m: re.Match[str]) -> str:
    hour, minute, half = int(m[1]), m[2], (m[3] or "").upper()
    if hour > 23:
        return m[0]
    if not half:
        if hour > 12 or hour == 0:
            half, hour = ("PM", hour - 12) if hour > 12 else ("AM", 12)
    if minute == "00":
        return f"{hour} {half or OCLOCK}"
    # In words, so no voice has to guess what "7 oh 5" is.
    said = f"{_NUMBERS[hour]} oh {_NUMBERS[int(minute)]}" if minute[0] == "0" else f"{hour} {minute}"
    return f"{said} {half}".strip()


_SAY = [
    (re.compile(r"\b(\d{1,2}):([0-5]\d)(?::\d\d)?(?:\s*([ap]m)\b)?", re.I), _clock),
    (re.compile(r"([$€£₹])\s?(\d[\d,]*)(?:\.(\d{1,2}))?(?:\s(million|billion|thousand|lakh|crore)s?)?\b"), _money),
    (re.compile(r"(?<=\d)\s?°\s?C\b"), " degrees"),
    (re.compile(r"(?<=\d)\s?°\s?F\b"), " degrees Fahrenheit"),
    (re.compile(r"(?<=\d)\s?°"), " degrees"),
    (re.compile(r"(?<=\d)\s?km/h\b"), " kilometres an hour"),
    (re.compile(r"(?<![\d+-])(\d{1,3})\s?[–-]\s?(\d{1,3})(?![\d-])"), r"\1 to \2"),  # not in phone numbers and dates
    (re.compile(r"(?<!\S)[-−](?=\d)"), "minus "),
    (re.compile(r"\bDr\.(?=\s)"), "Doctor"), (re.compile(r"\be\.g\.(?=\s)"), "for example"), (re.compile(r"\bi\.e\.(?=\s)"), "that is"),
    (re.compile(r"\bvs\.?(?=\s)"), "versus"),
    (re.compile(r"https?://(?:www\.)?"), ""),
    (re.compile(r"(?<=\w)_(?=\w)"), " "), (re.compile(r"(?<!\w)#(?=\d)"), "number "), (re.compile(r"[*_`]|(?<!\S)#+\s?"), ""),
    (re.compile(r"\s&\s"), " and "),
    (re.compile(r"\s*(?:—|–|\s-\s)\s*"), ", "),
]


def aloud(text: str) -> str:
    """English only: other languages have their own ways."""
    for pattern, said in _SAY:
        text = pattern.sub(said, text)
    return re.sub(r"\s+", " ", text).strip()
