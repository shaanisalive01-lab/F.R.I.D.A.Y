"""Holding a key to dictate: when it counts, what is written, and where it never writes."""

from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from test_ultron import FakeDesk, FakeEngine, home, listen, voice  # noqa: F401
from ultron import dictate, instant, look, screen, settings
from ultron.screen import Item

BOX = Item(1, "textbox", "Note", (0, 0, 9, 9))
POOL = ThreadPoolExecutor(1)


class Keys:
    down = other = False

    def held(self, _key): return self.down
    def other_keys(self, _key): return self.other


@pytest.fixture
def hold():
    said = []
    h = dictate.Hold(type("V", (), {"dictate": lambda s, what: said.append(what)})())
    k = Keys()

    def look(now, down, other=False):
        k.down, k.other = down, other
        h.look(k, "right ctrl", now)
        return said

    return look


def test_a_hold_counts_and_a_tap_does_not(hold):
    hold(1, True), hold(1.1, True), hold(1.12, False)
    assert hold(2, False) == []
    hold(3, True), hold(3.3, True), hold(4, True)
    assert hold(5, False) == ["start", "stop"]


def test_a_shortcut_with_the_key_is_no_dictation(hold):
    hold(1, True), hold(1.05, True, other=True), hold(1.5, True)
    assert hold(2, False) == []
    hold(3, True), hold(3.5, True), hold(3.6, True, other=True), hold(3.7, True)
    assert hold(4, False) == ["start", "cancel"]


def test_nobody_talks_for_ever(hold):
    hold(1, True), hold(2, True), hold(3 + dictate.LONGEST, True), hold(4 + dictate.LONGEST, True)
    assert hold(5 + dictate.LONGEST, False) == ["start", "stop"]


@pytest.mark.parametrize("said,want", [
    ("See you at five.", "See you at five. "), ("  hello   there", "hello there"), ("[noise]", ""), ("...", ""), ("Um, I think so. Uh, maybe.", "I think so. maybe. "), ("The umbrella", "The umbrella")])
def test_what_goes_on_the_page(said, want):
    assert dictate.tidy(said) == want


def put(monkeypatch, d, text="Hello. "):
    copied = []
    monkeypatch.setattr(screen, "desktop", lambda: d)
    monkeypatch.setattr(look, "copy_text", copied.append)
    return dictate.put(text), d.did, copied


def test_it_types_in_a_box_and_never_where_it_must_not(monkeypatch):
    assert put(monkeypatch, FakeDesk(focus=BOX)) == ("", [("type", "Hello. ")], [])
    said, did, copied = put(monkeypatch, FakeDesk(focus=Item(1, "textbox", "Password", (0, 0, 9, 9), password=True)))
    assert "password box" in said and not did and not copied
    for d in (FakeDesk(app="windowsterminal", focus=BOX), FakeDesk(app="1password", focus=BOX), FakeDesk(title="Net banking - Zen", focus=BOX)):
        said, did, copied = put(monkeypatch, d)
        assert "don't touch" in said and not did and not copied
    said, did, copied = put(monkeypatch, FakeDesk(focus=BOX), "my password is hunter2")
    assert "don't type passwords" in said and not did and not copied
    said, did, copied = put(monkeypatch, FakeDesk(focus=Item(1, "button", "Delete", (0, 0, 9, 9))))  # letters are shortcuts there
    assert "Copied" in said and not did and copied == ["Hello."]


def test_while_the_key_is_down_nothing_is_a_request():
    engine = FakeEngine("Ultron, delete everything.")
    _, _, ears = listen(engine, seconds=0)
    take = dictate.Take([], engine.text, POOL, 1 / voice.SEC)
    ears.dictate(take)
    asked, _, _ = listen(engine, ears=ears)
    assert asked == [] and ears.dictate(None) is take and take.text() == "Ultron, delete everything. "
    quiet = dictate.Take([], lambda a: "made up", POOL, 1 / voice.SEC)
    for _ in range(20):
        quiet.add(np.zeros(voice.BLOCK, np.float32), False)
    assert quiet.text() == ""  # you said nothing, so nothing is written


def test_long_dictation_is_read_in_pieces_at_your_pauses():
    read = []
    take = dictate.Take([], lambda a: read.append(len(a) / voice.RATE) or f"Part {len(read)}.", POOL, 1 / voice.SEC)
    loud, quiet = np.full(voice.BLOCK, 0.1, np.float32), np.zeros(voice.BLOCK, np.float32)
    for _ in range(3):
        for _ in range(int(19 * voice.SEC)):
            take.add(loud, True)
        for _ in range(5):
            take.add(quiet, False)
    assert take.text() == "Part 1. Part 2. Part 3. " and all(18 < s < 21 for s in read)


def test_the_choice_of_key():
    assert settings.load()["dictate"] in dictate.KEYS
    assert instant.match("dictate hello everyone") == ("type_here", {"text": "hello everyone"})
