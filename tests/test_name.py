"""Learning how your name for it is spelled in a noisy room."""

import json

import numpy as np
import pytest

from test_ultron import home, voice  # noqa: F401
from ultron import config, listening


@pytest.mark.parametrize("text,want", [
    ("Old Tron, what's on my calendar?", "oldtron"), ("Altering, open maps", "altering"), ("Ultra, play", ""), ("Control the lights", ""), ("What's on my calendar", ""), ("", ""), ("Ultron open maps", "ultron"), ("Hold on, open maps", ""), ("Old one, play music", ""), ("Trun. Set a timer", "trun")])
def test_what_may_become_its_name(text, want):
    assert listening.spelled(text) == want


def test_your_own_misspellings_count_and_others_do_not():
    assert not voice.split_wake("Alterin, tell me a story")[0]
    (config.HOME / "names.json").write_text('["altering"]')
    assert voice.split_wake("Alterin, tell me a story") == (True, "tell me a story")
    for talk in ("I am altering the curtains", "Eating is altering you", "Water the plants", "Although it rains", "After dinner we walk"):
        assert not voice.split_wake(talk)[0], talk


def test_noise_is_added_and_nothing_you_said_is_kept(tmp_path):
    said = np.sin(np.arange(16000) / 9).astype(np.float32) * 0.1
    noisy = listening.in_noise(said)
    assert len(noisy) == 6 and all(len(n) == len(said) and np.abs(n).max() <= 1 for n in noisy)
    off = [float(np.sqrt(((n - said) ** 2).mean())) for n in noisy]
    assert off[0] < off[2] < off[4]

    class Engine:
        texts = iter(["Old Tron, open maps", "Ultron, open maps", "the cat sat", "", "Altering open maps", "Control it"])
        def text(self, _audio): return next(self.texts)

    (config.HOME / "names.json").write_text('["ultron"]')
    listening.learn_names(Engine(), [said])
    assert json.loads((config.HOME / "names.json").read_text()) == ["altering", "oldtron", "ultron"]
    assert not list(config.HOME.glob("*.wav"))
