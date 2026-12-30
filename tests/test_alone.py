"""Plain commands without the name: only exact ones, only in your voice, only when you want that."""

import pytest

from test_quiet import HUSH, TALK, play
from test_ultron import ME, OTHER, go, home, make  # noqa: F401
from test_quiet import room
from ultron import listening, settings, system
from ultron.voiceid import Owner


@pytest.fixture(autouse=True)
def apps(monkeypatch):
    monkeypatch.setattr(system, "installed", lambda fresh=False: {"Spotify": "x"})


@pytest.mark.parametrize("said", ["Turn the volume up.", "Set a timer for ten minutes.", "Pause the music", "Open Spotify.", "switch to dark mode", "Volume to 30", "next song"])
def test_clear_commands(said):
    assert listening.alone(said)


@pytest.mark.parametrize("said", ["next", "Stop.", "start over", "open relationships", "Open the window", "text Rahul hi", "close Spotify", "play is important for kids", "Can you go to the next slide please?", "Good morning.",
                                  "send it", "delete everything", "What time is it?", "he said turn the volume up", "I opened Spotify"])
def test_talk_and_everything_that_matters_needs_the_name(said):
    assert not listening.alone(said)


def test_only_your_voice_and_only_when_switched_on():
    for on, known, who, n in ((True, True, ME, 1), (False, True, ME, 0), (True, True, OTHER, 0), (True, False, ME, 0)):
        settings.save({"alone": on})
        ears, asked, events = room("Turn the volume up.", known=known, who=who)
        play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 3))
        assert asked == ["Turn the volume up"] * n, (on, known)
    settings.save({"alone": True})
    ears, asked, _ = room("Turn the volume up.", known=True)
    ears.asleep = True
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 3))
    assert not asked


def test_switching_it_on_needs_your_voice():
    b, _ = make()
    Owner().forget()
    assert "learn my voice" in go(b.say("you don't need your name")) and not settings.load()["alone"]
    Owner().learn([ME])
    assert "without my name" in go(b.say("you don't need your name")) and settings.load()["alone"]
    go(b.say("only listen when I say your name"))
    assert not settings.load()["alone"]
