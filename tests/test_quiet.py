"""Not answering videos, sleeping, and an island that is really gone."""

import asyncio

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_ultron import ME, OTHER, FakeEngine, FakeMouth, go, home, make  # noqa: F401

from ultron import config, instant, voice
from ultron.server import create_app

TALK, HUSH = np.full(voice.BLOCK, 0.1, np.float32), np.zeros(voice.BLOCK, np.float32)


def room(words, known=False, who=ME, wakes=False):
    owner = voice.Owner()
    owner.forget()
    if known:
        owner.learn([ME] * 5)
    asked, events = [], []
    ears = voice.Ears(FakeEngine(words, wakes=wakes, who=who), owner, lambda t, o: asked.append(t), lambda **e: events.append(e), FakeMouth())
    return ears, asked, events


def play(ears, *parts):
    for block, seconds in parts:
        for _ in range(int(seconds * voice.SEC)):
            ears.feed(block)


def answered(ears):
    """Ultron just finished talking."""
    ears.mouth.speaking = True
    play(ears, (HUSH, 0.5))
    ears.mouth.speaking = False


def test_a_video_is_not_answered_again_and_again():
    ears, asked, _ = room("he had never been a father")
    for _ in range(12):
        answered(ears)
        play(ears, (HUSH, 0.4), (TALK, 4), (HUSH, 1.2))
    assert len(asked) <= 1 and ears.chatter


def test_you_can_still_follow_up_in_a_quiet_room():
    ears, asked, _ = room("and what about tomorrow")
    answered(ears)
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 12))
    answered(ears)
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 12))
    assert len(asked) == 2
    answered(ears)
    play(ears, (HUSH, 1), (TALK, 1.5), (HUSH, 3))
    assert len(asked) == 2  # a voice it can't check has to say its name now and then


def test_only_the_owner_may_follow_up_while_others_talk():
    for who, n in ((ME, 3), (OTHER, 0)):
        ears, asked, _ = room("And what about tomorrow?", known=True, who=who)
        play(ears, (TALK, 12), (HUSH, 1.5))
        for _ in range(3):
            answered(ears)
            play(ears, (HUSH, 0.5), (TALK, 1.5), (HUSH, 1.5))
        assert len(asked) == n


def test_a_scrap_too_short_to_know_the_voice_by_counts_only_as_yes_or_no():
    for words, n in (("yes", 1), ("the way", 0)):
        ears, asked, _ = room(words, known=True, who=OTHER)
        answered(ears)
        play(ears, (HUSH, 0.5), (TALK, 0.4), (HUSH, 2))
        assert len(asked) == n


def test_a_video_cannot_cut_it_off_but_its_name_can():
    for wakes, stops in ((False, False), ("STOP", True), ("ULTRON", True)):
        ears, *_ = room("completely other words here", wakes=wakes)
        ears.others.extend([True] * len(ears.others))
        ears.mouth.speaking = True
        play(ears, (TALK, 3))
        assert ears.mouth.stopped is stops


@pytest.mark.parametrize("said", ["go to sleep", "Ultron, go to sleep.", "sleep", "goes asleep", "go back to sleep now", "stand by", "सो जाओ"])
def test_sleep_is_understood(said):
    assert instant.match(said) == ("voice", {"action": "sleep"})


@pytest.mark.parametrize("said", ["put the computer to sleep mode settings", "how long should I sleep", "sleep timer 10 minutes"])
def test_other_talk_of_sleep_is_not(said):
    assert instant.match(said) != ("voice", {"action": "sleep"})


def test_asleep_it_ignores_everything_but_wake_up():
    for words, n in (("Ultron, what time is it", 0), ("open the door please", 0), ("Ultron, wake up", 1)):
        ears, asked, events = room(words, wakes=True)
        ears.asleep = True
        play(ears, (HUSH, 1), (TALK, 2), (HUSH, 2))
        assert len(asked) == n and not any(e.get("state") == "listening" for e in events)


def test_sleeping_and_waking_reach_every_part(monkeypatch):
    b, events = make()
    assert "wake up" in go(b.say("go to sleep"))
    assert {"type": "voice", "action": "sleep"} in events

    class Loop:
        def call_soon_threadsafe(self, fn, *a): fn(*a)

    class Hub:
        listeners = []

    v = voice.Voice(Hub(), None, Loop())
    sent = []
    monkeypatch.setattr(v, "_emit", lambda **e: sent.append(e))
    v.ears, *_ = room("")
    v._on_event({"type": "voice", "action": "sleep"})
    assert v.asleep and v.ears.asleep and sent == [{"type": "asleep", "on": True}]
    v._on_event({"type": "voice", "action": "listen"})  # the key wakes it
    assert not v.asleep and not v.ears.asleep
    v._on_event({"type": "tool", "name": "open_website"})
    assert v.ears.nameless == voice.IN_A_ROW


def test_an_island_opened_while_asleep_knows_it():
    app = create_app()
    with TestClient(app) as c:
        asyncio.run(app.state.hub.emit({"type": "asleep", "on": True}))
        url = f"/ws?token={config.token()}"
        with c.websocket_connect(url, headers={"origin": f"http://127.0.0.1:{config.PORT}"}) as ws:
            seen = [ws.receive_json() for _ in range(3)]
    assert {"type": "asleep", "on": True} in seen


def test_an_update_shows_its_own_pages():
    """The window used to keep the pages of the version before."""
    from pathlib import Path

    with TestClient(create_app()) as c:
        assert all(c.get(p).headers["cache-control"] == "no-store" for p in ("/island", "/home"))
    main = (Path(__file__).parent.parent / "shell/main.js").read_text(encoding="utf-8")
    assert main.index("clearCache()") < main.index("    createWindow();")


@pytest.mark.parametrize("said,action", [
    ("Ultron, I want you to learn my voice.", "learn"), ("learned my voice", "learn"), ("Ultron, learn my voice now, please.", "learn"), ("start learning by voice", "learn"),
    ("can you learn my voice now please", "learn"), ("learn to recognize my voice", "learn"),
    ("I want you to go to sleep", "sleep"), ("you can go to sleep now", "sleep"), ("fell to sleep", "sleep"), ("please stop listening to me", "mute"),
    ("remind me to go to sleep at 11", None), ("how do I go to sleep faster", None), ("did you learn my voice", None),
    ("play music until I go to sleep", None), ("how does learning my voice work", None), ("don't go to sleep", None), ("I can't sleep", None),
])
def test_commands_said_the_way_people_say_them(said, action):
    found = instant.match(said)
    assert (found[1].get("action") if isinstance(found, tuple) else None) == action


def test_the_tray_can_start_the_voice_lesson():
    app = create_app()
    seen, slept = [], []
    with TestClient(app) as c:
        app.state.hub.listeners.append(seen.append)
        app.state.ears = type("E", (), {"sleep": lambda _s, on: slept.append(on), "listening": False, "asleep": False, "ready": False,
                                        "apply": lambda _s, changes: seen.append(changes)})()
        c.post("/settings", json={"learn_voice": True}, headers={"x-ultron-token": config.token()})
        app.state.ears = None
    assert {"type": "voice", "action": "learn"} in seen and slept == [False] and any(e.get("listening") is True for e in seen)


def test_an_update_never_installs_itself_unseen():
    from pathlib import Path

    main = (Path(__file__).parent.parent / "shell/main.js").read_text(encoding="utf-8")
    assert "autoInstallOnAppQuit = false" in main and "quitAndInstall(false, true)" in main
    assert main.index("not completely installed") < main.index("if (!(await ensureBackend()))")
