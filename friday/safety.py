"""Hide secrets before text goes to a cloud model or into the action log.

Pattern-based, so an unusual format can slip through. It is a seat belt, not a vault.
"""

from __future__ import annotations

import os
import re

HIDDEN = "[hidden]"
_SHAPES = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:sk|pk|rk|nvapi)-[\w-]{16,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{35}|\bxox[abpr]-[\w-]{10,}"
    r"|\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"
)
_NAMED = re.compile(r"(?i)\b(password|passcode|pin|cvv|secret|api[ _-]?key)(\s*(?:is|:|=)\s*)\S+")
_CODE = re.compile(r"(?i)\b(otp|one[- ]time|verification|security|login)(\b[^.\n\d]{0,40})\b\d{4,8}\b")
_CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")


def _is_card(digits: str) -> bool:
    total = 0
    for i, d in enumerate(map(int, reversed(digits))):
        total += d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2)
    return total % 10 == 0


def redact(text: str) -> str:
    for name, value in os.environ.items():
        if re.search(r"KEY|TOKEN|PASSWORD|SECRET", name) and len(value) >= 8:
            text = text.replace(value, HIDDEN)
    text = _SHAPES.sub(HIDDEN, text)
    text = _NAMED.sub(rf"\1\2{HIDDEN}", text)
    text = _CODE.sub(rf"\1\2{HIDDEN}", text)
    return _CARD.sub(lambda m: HIDDEN if _is_card(re.sub(r"\D", "", m[0])) else m[0], text)
