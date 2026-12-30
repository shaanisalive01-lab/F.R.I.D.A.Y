"""What Ultron trains by itself, on this computer. Nothing is sent anywhere, and a model is only used when it proves better.

  Reflex   a one-layer neural network that says which abilities a request needs. It starts from the examples that come with
           Ultron and goes on with what you say. On the exam, which it never learns from, it puts the right ability first for
           about two in three requests; comparing with the nearest example, as before, managed one in two.
  Timing   a decision tree that learns when you want to be offered something. Trees are good with tables like that and bad
           with language: on the exam one found the right ability for only one request in eight."""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ultron import meaning, store
from ultron.safety import redact

log = logging.getLogger(__name__)
store.SCHEMA += """
CREATE TABLE IF NOT EXISTS taught (said TEXT PRIMARY KEY, ts REAL, tool TEXT);
CREATE TABLE IF NOT EXISTS offers (ts REAL, about TEXT, accepted INTEGER);
"""

# -- the network ------------------------------------------------------------------

MOST = 400  # requests of yours
MINE = 2.0  # how much one of them counts against one that came with Ultron
WORSE = 0.02  # how much worse on the exam your own examples may make it before they are left out


class Reflex:
    """Softmax regression: one weight for each number of the meaning and each ability."""

    def __init__(self, x: Any, names: list[str], weight: Any = None, steps: int = 250, rate: float = 0.1, decay: float = 1e-4) -> None:
        import numpy as np

        self.names = sorted(set(names))
        place = {n: i for i, n in enumerate(self.names)}
        x = np.hstack([np.asarray(x, np.float32), np.ones((len(names), 1), np.float32)])
        want = np.zeros((len(names), len(self.names)), np.float32)
        want[np.arange(len(names)), [place[n] for n in names]] = 1
        share = np.ones(len(names), np.float32) if weight is None else np.asarray(weight, np.float32)
        share = (share / share.sum())[:, None]
        w = np.zeros((x.shape[1], len(self.names)), np.float32)
        m, v = np.zeros_like(w), np.zeros_like(w)
        for t in range(1, steps + 1):  # Adam, with all examples at once
            slope = x.T @ ((self._softmax(x @ w) - want) * share) + decay * w
            m, v = 0.9 * m + 0.1 * slope, 0.999 * v + 0.001 * slope * slope
            w -= rate * (m / (1 - 0.9**t)) / (np.sqrt(v / (1 - 0.999**t)) + 1e-8)
        self.w = w

    @staticmethod
    def _softmax(z: Any) -> Any:
        import numpy as np

        z = np.exp(z - z.max(1, keepdims=True))
        return z / z.sum(1, keepdims=True)

    def __call__(self, x: Any) -> Any:
        """How likely each ability is, for each request."""
        import numpy as np

        x = np.atleast_2d(np.asarray(x, np.float32))
        return self._softmax(np.hstack([x, np.ones((len(x), 1), np.float32)]) @ self.w)


def recall(model: Reflex, most: int = 5) -> float:
    """How often the right ability is among the best few, on the exam."""
    import numpy as np

    from ultron import exam

    asked = [q for q in exam.questions() if q.tools[0] not in "-?" and not q.earlier]
    best = np.argsort(-model(meaning.numbers([q.said for q in asked])), 1)[:, :most]
    return sum(any(model.names[i] in q.tools for i in row) for q, row in zip(asked, best)) / len(asked)


_reflex: Reflex | None = None
_made: tuple[Any, ...] = ()
_training = threading.Lock()


def _mine() -> list[tuple[str, str]]:
    """What you said, and what it turned out to need."""
    from ultron.tools import TOOLS

    rows = [(r["said"], r["tool"]) for r in store.query("SELECT said, tool FROM taught ORDER BY ts")]
    rows += [(r["said"], r["tool"]) for r in store.query("SELECT said, tool FROM lessons WHERE tool != ''")]
    return [(s, t) for s, t in rows if t in TOOLS and not TOOLS[t].app]


def train() -> Reflex | None:
    """Make it anew when you taught it something. A second or two, without anyone waiting."""
    global _reflex, _made
    from ultron import abilities

    with _training:
        if not meaning.model():
            return None
        mine = _mine()
        mark = (meaning._model, len(mine), hash(tuple(mine)))
        if _reflex and _made == mark:
            return _reflex
        shipped = [(e, n) for n, some in abilities.examples().items() for e in some]
        base = _reflex if _made and _made[1] == 0 else None
        x = lambda rows: meaning.numbers([s for s, _ in rows])  # noqa: E731
        new = base or Reflex(x(shipped), [n for _, n in shipped])
        if mine:
            both = shipped + mine
            own = Reflex(x(both), [n for _, n in both], [1.0] * len(shipped) + [MINE] * len(mine))
            before, after = recall(new), recall(own)
            log.info("Learned from %d requests: %.0f%% on the exam, %.0f%% without", len(mine), 100 * after, 100 * before)
            if after >= before - WORSE:
                new = own
        _reflex, _made = new, mark
        return new


def guess(said: str) -> dict[str, float]:
    """How likely each ability is. Empty until it is trained."""
    if not _reflex or not (x := meaning.numbers([said])):
        return {}
    return dict(zip(_reflex.names, map(float, _reflex(x)[0])))


def teach(said: str, tool: str) -> None:
    """A request that went well with exactly one ability."""
    said = redact(said.strip())[:200]
    if len(said.split()) < 2:
        return
    store.run("INSERT OR REPLACE INTO taught VALUES (?,?,?)", said, time.time(), tool)
    store.run("DELETE FROM taught WHERE ts < (SELECT ts FROM taught ORDER BY ts DESC LIMIT 1 OFFSET ?)", MOST - 1)


def unteach(said: str) -> None:
    """You said that was wrong."""
    store.run("DELETE FROM taught WHERE said=?", redact(said.strip())[:200])


def forget() -> None:
    global _reflex, _made
    store.run("DELETE FROM taught")
    store.run("DELETE FROM offers")
    _reflex, _made = None, ()


# -- the tree -----------------------------------------------------------------------


@dataclass
class Leaf:
    yes: float  # how often you said yes here
    many: int


@dataclass
class Split:
    column: int
    at: Any
    left: Any
    right: Any


def _mixed(rows: list[tuple[tuple, bool]]) -> float:
    p = sum(y for _, y in rows) / len(rows)
    return 2 * p * (1 - p)


def _sides(rows: list, column: int, at: Any) -> tuple[list, list]:
    test = (lambda v: v == at) if isinstance(at, str) else (lambda v: v <= at)
    return [r for r in rows if test(r[0][column])], [r for r in rows if not test(r[0][column])]


def grow(rows: list[tuple[tuple, bool]], deep: int = 3, least: int = 4) -> Leaf | Split:
    """A small classification tree. Words are split by "is it this one", numbers by "is it at most this"."""
    end = Leaf((sum(y for _, y in rows) + 1) / (len(rows) + 2), len(rows))  # never quite sure
    if deep == 0 or len(rows) < 2 * least or _mixed(rows) == 0:
        return end
    best, split = _mixed(rows) - 0.01, None
    for column in range(len(rows[0][0])):
        for at in {x[column] for x, _ in rows}:
            left, right = _sides(rows, column, at)
            if min(len(left), len(right)) >= least:
                after = (len(left) * _mixed(left) + len(right) * _mixed(right)) / len(rows)
                if after < best:
                    best, split = after, (column, at, left, right)
    if not split:
        return end
    return Split(split[0], split[1], grow(split[2], deep - 1, least), grow(split[3], deep - 1, least))


def follow(tree: Leaf | Split, x: tuple) -> float:
    while isinstance(tree, Split):
        v = x[tree.column]
        tree = tree.left if (v == tree.at if isinstance(tree.at, str) else v <= tree.at) else tree.right
    return tree.yes


ENOUGH = 30  # offers before it dares to say anything
UNWELCOME = 0.2
CLEARLY = 0.05  # how much better than counting it must be for each answer. Without this, 60 answers by pure chance looked like a habit 1 time in 5; now 1 in 20


def _facts(about: str, when: datetime) -> tuple:
    return about.partition(">")[0].partition(":")[0], when.hour + when.minute / 60, "weekend" if when.weekday() > 4 else "weekday"


def _loss(p: float, y: bool) -> float:
    return -math.log(p if y else 1 - p)


def timing() -> Leaf | Split | None:
    """The tree, if it would have known your last answers better than just counting how often you say yes."""
    rows = [(_facts(r["about"], datetime.fromtimestamp(r["ts"])), bool(r["accepted"])) for r in store.query("SELECT * FROM offers ORDER BY ts DESC LIMIT 400")][::-1]
    if len(rows) < ENOUGH:
        return None
    cut = len(rows) * 2 // 3
    tree, usual = grow(rows[:cut]), (sum(y for _, y in rows[:cut]) + 1) / (cut + 2)
    mine, plain = (sum(_loss(p(x), y) for x, y in rows[cut:]) for p in (lambda x: follow(tree, x), lambda x: usual))
    return grow(rows) if mine < plain - CLEARLY * (len(rows) - cut) else None


def offered(about: str, accepted: bool) -> None:
    store.run("INSERT INTO offers VALUES (?,?,?)", time.time(), about, int(accepted))


def welcome(about: str, now: datetime | None = None) -> bool:
    """Whether this is a good moment for this kind of offer. One in ten is made anyway, or it could never notice you changed."""
    tree = timing()
    return not tree or follow(tree, _facts(about, now or datetime.now())) >= UNWELCOME or random.random() < 0.1
