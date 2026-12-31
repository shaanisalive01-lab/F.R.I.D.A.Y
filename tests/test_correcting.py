"""Putting Ultron right while it thinks, works or talks, without saying its name every time."""

import pytest

from test_quiet import HUSH, TALK, answered, play, room
from test_ultron import ME, OTHER, home  # noqa: F401
from ultron import listening, voice


def working(words, **k):
    ears, asked, events = room(words, **k)
    ears.busy = True
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 2))
    return asked


@pytest.mark.parametrize("words", ["No, I meant Chrome.", "Wait, the other one.", "Stop.", "not that, the left one", "Actually make it ten minutes.", "Cancel."])
def test_you_can_put_it_right_while_it_works(words):
    assert len(working(words)) == 1 and len(working(words, known=True)) == 1


@pytest.mark.parametrize("words", ["Mum, where are my shoes?", "nobody knows that", "I think we should go", "hmm", "the door is open"])
def test_other_talk_does_not_stop_its_work(words):
    assert not working(words) and not working(words, known=True)


def test_only_you_can_when_it_knows_your_voice():
    assert not working("No, I meant Chrome.", known=True, who=OTHER)


def test_not_when_it_does_nothing_or_sleeps_or_a_video_plays():
    for change in ({"busy": False}, {"asleep": True}, {"noisy": True}):
        ears, asked, _ = room("No, I meant Chrome.")
        ears.busy = True
        for k, v in change.items():
            setattr(ears, k, v)
        play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 2))
        assert not asked, change


def test_a_follow_up_after_an_answer_that_was_only_shown():
    ears, asked, _ = room("and what about tomorrow")
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 2))
    assert not asked
    ears.invite = True
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 2))
    assert len(asked) == 1


class Hub:
    def __init__(self): self.listeners = []


def test_the_voice_tells_the_ears(monkeypatch):
    v = voice.Voice(Hub(), None, None)
    monkeypatch.setattr(v, "_emit", lambda **e: None)
    v.ears, *_ = room("")
    v.ready = True
    v._on_event({"type": "heard", "text": "x"})
    assert v.ears.busy
    v._on_event({"type": "reply", "text": "Done.", "speech": ""})
    assert not v.ears.busy and v.ears.invite
    for name, noisy in (("open_app", False), ("open_website", True)):  # opening an app no longer makes it deaf to follow-ups
        v.ears.noisy, v.ears.nameless = False, 0
        v._on_event({"type": "tool", "name": name})
        assert v.ears.noisy is noisy and (v.ears.nameless > 0) is noisy


def test_it_counts_how_hearing_goes():
    listening.counts.clear()
    ears, asked, _ = room("and what about tomorrow")
    answered(ears)
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 2))
    assert listening.counts == {"requests heard": 1} and asked


def test_no_and_wait_cut_in_even_after_many_follow_ups():
    from test_talking import Clear  # an echo that says somebody is talking

    for words, stops in (("no wait the other one", True), ("completely different words here", False)):
        ears, *_ = room(words)
        ears.echo, ears.nameless, ears.mouth.lately = Clear(), 5, ["Here is the weather"]
        ears.mouth.speaking, ears.mouth.saying = True, "Here is the weather"
        play(ears, (TALK, 3))
        assert ears.mouth.stopped is stops
