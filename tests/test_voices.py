"""Other people whose voice it knows: named, answered, and kept away from what is yours."""

import asyncio

import numpy as np
import pytest

from test_quiet import HUSH, TALK, play
from test_ultron import FakeEngine, FakeMouth, call, do, go, home, make, script  # noqa: F401
from ultron import brain, config, instant, store, voice, voices
from ultron.tools import TOOLS, ToolError
from ultron.voiceid import Guests, Owner

ME, RAHUL, STRANGER, ASHA = np.eye(4, dtype=np.float32)
mix = lambda **k: (lambda v: v / np.linalg.norm(v))(sum(np.float32(w) * globals()[n] for n, w in k.items()))  # noqa: E731


def room(words, who, wakes=True):
    owner = Owner()
    owner.learn([ME] * 5)
    asked, events = [], []
    ears = voice.Ears(FakeEngine(words, wakes=wakes, who=who), owner, lambda t, o: asked.append((t, o, ears.who)), lambda **e: events.append(e), FakeMouth())
    ears.guests.learn("Rahul", [RAHUL] * 5)
    return ears, asked, events


@pytest.mark.parametrize("who,want", [(ME, [("what time is it?", True, "")]), (RAHUL, [("what time is it?", False, "Rahul")]), (STRANGER, []),
                                      (mix(ME=1, RAHUL=0.97), []), (mix(ME=0.45, RAHUL=1), [("what time is it?", False, "Rahul")])])
def test_who_is_speaking(who, want):
    ears, asked, _ = room("Ultron, what time is it?", who)
    play(ears, (HUSH, 1), (TALK, 2), (HUSH, 3))
    assert [(t.rstrip("?") + "?", o, w) for t, o, w in asked] == want  # somebody between two voices is nobody


def test_too_little_speech_names_nobody():
    ears, asked, _ = room("Ultron, stop.", RAHUL)
    play(ears, (HUSH, 1), (TALK, 0.5), (HUSH, 3))
    assert all(w == "" and o is not True for _, o, w in asked)


def enrol(ears, who):
    ears.e = FakeEngine("whatever.", wakes=False, who=who)
    for _ in range(5):
        play(ears, (HUSH, 0.5), (TALK, 3), (HUSH, 4))


def test_learning_somebody_else_leaves_your_voice_alone():
    ears, _, events = room("x", ME)
    before = Owner().print
    ears.learn("Asha")
    assert "Asha, read" in events[-1]["hint"]
    enrol(ears, ASHA)
    assert "Hello Asha" in events[-1]["text"] and set(Guests().prints) == {"Rahul", "Asha"} and np.array_equal(Owner().print, before)
    for name, who, said in (("Tom", ME, "sounds like you"), ("Tom", RAHUL, "another name")):
        ears.learn(name)
        enrol(ears, who)
        assert said in events[-1]["text"] and "Tom" not in Guests().prints
    assert ears.guests.forget("rahul") and set(Guests().prints) == {"Asha"} and not ears.guests.forget("Nobody")


def test_a_guest_sees_nothing_of_yours(monkeypatch):
    b, events = make()
    store.save_chat("my secret plan", "Noted.")
    store.run("INSERT INTO facts (text) VALUES ('Likes tea')")
    sent = script(monkeypatch, {"content": "Hi Rahul."}, do(call("check_email")), {"content": "I can't."})
    ran = []
    for name in ("check_email", "briefing", "forget_everything"):
        monkeypatch.setattr(TOOLS[name], "fn", lambda name=name, **k: ran.append(name) or "secret")
    guest = b.for_guest("Rahul")

    async def run():
        await guest.say("tell me about yourself", owner=False)
        await guest.say("any new thing in there", owner=False)
        for said in ("good morning", "forget our conversations", "open youtube", "learn asha's voice", "forget everything about me", "what's my schedule tomorrow", "full control"):
            assert "private, Rahul" in await guest.say(said, owner=False), said
        assert (await guest.say("who am i", owner=False)) == "You're Rahul."

    go(run())
    text = str(sent)
    assert "secret plan" not in text and "Likes tea" not in text and "talking with Rahul" in text and not ran
    assert len(store.query("SELECT * FROM chat")) == 1 and not store.query("SELECT * FROM actions")
    assert [e["text"] for e in events if e["type"] == "heard"][0] == "Rahul: tell me about yourself"


def test_a_guest_may_do_harmless_things_and_nothing_else(monkeypatch):
    b, _ = make()
    monkeypatch.setattr(TOOLS["media"], "fn", lambda action: "Done.")
    assert go(b.for_guest("Rahul").say("next song", owner=False)) == "Done."
    assert not any(TOOLS[n].confirm for n in brain.FOR_GUESTS) and {t.name for t in b.for_guest("Rahul")._tools_for("anything", "x")} == brain.FOR_GUESTS


def test_your_question_waits_for_you():
    b, _ = make()

    async def run():
        await b._suggest("Open it?", "open_app", {"name": "notes"}, after="x")
        card = b.card
        await b.for_guest("Rahul").say("yes", owner=False)
        assert b.card is card and not b.idle

    try:
        go(run())
    except Exception as exc:  # no model answers a plain yes here
        raise AssertionError from exc


def test_whose_voice_to_learn(monkeypatch):
    with pytest.raises(ToolError, match="your voice first"):
        voices.learn_person("rahul")
    Owner().learn([ME])
    b, events = make()
    assert "Rahul, please read" in go(b.say("learn rahul's voice"))
    assert {"type": "voice", "action": "learn:Rahul"} in events
    with pytest.raises(ToolError, match="name of your brother"):
        voices.learn_person("my brother")
    store.run("INSERT INTO people VALUES ('brother', 'Arjun')")
    assert voices.resolve("my brother's") == "Arjun" and voices.known_voices() == "I know yours."
    Guests().learn("Arjun", [RAHUL])
    assert voices.known_voices() == "I know yours and Arjun's." and "any more" in voices.forget_person("my brother") and not (config.HOME / "guests.npz").exists()
    for n in range(5):
        Guests().learn(f"P{n}", [ASHA])
    with pytest.raises(ToolError, match="5 other voices"):
        voices.learn_person("rahul")


def test_you_are_asked_first(monkeypatch):
    """While Ultron works for you or waits for your answer, a guest has to wait."""
    b, events = make()
    v = voice.Voice(type("Hub", (), {"listeners": []})(), b, asyncio.new_event_loop())
    said = []
    v._emit = lambda **e: said.append(e)
    v.ears = type("E", (), {"who": "Rahul"})()
    b.card = brain.Card("confirm", "send_message", {}, {"title": "x"})
    v._say("yes", False)
    assert said == [{"type": "state", "state": "idle"}] and b.card and v.talking_to is b


def test_asking_who():
    b, _ = make()
    assert "tell voices apart" in go(b.say("who am i")) and instant.match("who am i") == ("voice", {"action": "whoami"})
    assert "listen to first" in go(b.say("who am i", owner=True))
