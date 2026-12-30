"""Hearing the doorbell: a pretend bell in a pretend room."""

import numpy as np
import pytest

from test_ultron import go, home, make, voice  # noqa: F401
from ultron import config, doorbell
from ultron.doorbell import RATE, Bell

R = np.random.default_rng(0)


def bell(*notes, long=0.6):
    t = np.arange(int(long * RATE)) / RATE
    return np.concatenate([sum(a * np.sin(2 * np.pi * f * k * t) for k, a in ((1, 1), (2.76, .4), (5.4, .2))) * np.exp(-t * 5) for f in notes]).astype(np.float32) * 0.2


DING, OTHER = bell(988, 784), bell(523, 659, 440)


def play(b, *parts, noise=0.003, talking=False, speaking=False):
    x = np.concatenate([np.zeros(int(p * RATE), np.float32) if isinstance(p, (int, float)) else p for p in parts])
    x = (x + R.normal(0, noise, len(x))).astype(np.float32)
    for i in range(0, len(x) - 1279, 1280):
        b.feed(x[i:i + 1280], speaking, talking)


@pytest.fixture
def ears():
    said = []
    b = Bell(lambda **k: said.append(k["text"]))
    return b, said


def taught(ears):
    b, said = ears
    b.start()
    play(b, 2, DING, 3)
    assert said == ["Got it. Ring once more to try it."] and not b.learning
    play(b, 5)
    said.clear()
    return b, said


def test_your_bell_is_learned_and_heard_again(ears):
    b, said = taught(ears)
    play(b, 3, DING * 0.2, 2, noise=0.006)
    assert said == ["Somebody is at the door."]
    play(b, 1, DING, 2)
    assert len(said) == 1  # once for one visitor
    play(b, 25, DING, 2)
    assert len(said) == 2
    assert Bell(None).ring is not None and [f.name for f in config.HOME.glob("doorbell*")] == ["doorbell.npz"]  # known after a restart, without a recording


def test_other_sounds_are_no_doorbell(ears):
    b, said = taught(ears)
    play(b, 1, OTHER, 1, bell(1500), 1, R.normal(0, 0.2, RATE * 3).astype(np.float32), 1)
    play(b, 1, DING, 1, speaking=True)  # its own voice, or a sound it plays while talking
    assert said == []


def test_learning_gives_up_and_ignores_talk(ears):
    b, said = ears
    b.start()
    play(b, 2, DING, DING, talking=True)  # somebody talks
    play(b, 21)
    assert "no bell" in said[0] and b.ring is None and not b.file.exists()
    said.clear()
    b2, _ = taught((b, said))
    b2.forget()
    play(b2, 1, DING, 2)
    assert said == [] and not b2.file.exists()


def test_asking_for_it():
    b, events = make()
    assert "Ring it now" in go(b.say("learn my doorbell")) and {"type": "voice", "action": "bell:learn"} in events
    go(b.say("stop listening for the doorbell"))
    assert events[-2]["type"] in ("voice", "clear", "tool") and any(e.get("action") == "bell:forget" for e in events)
    assert doorbell.SURE > 0.5
