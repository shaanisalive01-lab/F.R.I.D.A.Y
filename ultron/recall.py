"""Finding old conversations again."""

from __future__ import annotations

import re
from datetime import datetime

from ultron import meaning, store
from ultron.tools import tool

SHELF = meaning.Shelf("chat")
SMALL = re.compile(r"\W*(?:ok(?:ay)?|yes|no|thanks?|thank you|stop|cancel|\(.*\))\W*", re.I)


def _rows() -> list[tuple[float, str]]:
    return [(c["ts"], f"{c['user']}\n{c['answer']}") for c in store.query("SELECT ts, user, answer FROM chat ORDER BY ts") if not SMALL.fullmatch(c["user"])]


def refresh() -> None:
    SHELF.fill([t for _, t in _rows()])


@tool("Search earlier conversations with the user, for 'what did we say about...', 'what did I decide on...' or 'that idea I had last week'. words is what it was about.",
      {"words": "string"}, untrusted=True)
def search_chats(words: str) -> str:
    rows = _rows()
    texts = [t for _, t in rows]
    if len(texts) < 400:  # quick enough to do while you wait
        SHELF.fill(texts, gently=False)
    near = {i: s for i, s in SHELF.nearest(words, texts, 8, 0.3)}
    want = {w for w in re.findall(r"\w{4,}", words.lower())}
    for i, t in enumerate(texts):
        same = len(want & set(re.findall(r"\w{4,}", t.lower())))
        if same:
            near[i] = near.get(i, 0.0) + 0.3 * same / len(want)
    best = sorted(sorted(near, key=lambda i: -near[i])[:5])
    if not best:
        return "I found no earlier conversation about that."
    out = []
    for i in best:
        you, _, me = texts[i].partition("\n")
        out.append(f"{datetime.fromtimestamp(rows[i][0]):%A %d %B, %H:%M}: the user said: {you[:300]} You answered: {me[:300]}")
    return "\n".join(out)
