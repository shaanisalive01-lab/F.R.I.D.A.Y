"""Quicker answers, and an AI that is helped to pick the right action. Measured with a real free key: docs/research.md."""

import numpy as np
import pytest

from test_ultron import NV, OA, call, do, go, home, make, providers, script, sse  # noqa: F401
from ultron import abilities, brain, config, learning, speaking
from ultron.tools import TOOLS


@pytest.fixture
def mouth(monkeypatch):
    m, made = speaking.Mouth(lambda **_: None), []
    monkeypatch.setattr(m, "_sound", lambda text, plain=False: made.append(text) or (np.ones(3, np.float32), 24000))
    return m, made


def test_a_sentence_is_only_made_once(mouth):
    m, made = mouth
    for _ in range(3):
        m.sound("Opening Spotify.")
    m.sound("x" * 200)
    m.sound("x" * 200)
    assert made == ["Opening Spotify.", "x" * 200, "x" * 200]  # a long one is not kept
    m.human = 26  # another voice
    m.sound("Opening Spotify.")
    assert len(made) == 4
    for n in range(speaking.KEEP + 5):
        m.sound(f"Number {n}.")
    assert len(m._made_before) == speaking.KEEP


def test_common_sentences_are_made_beforehand(mouth):
    m, made = mouth
    m.warm()
    assert made == list(speaking.OFTEN)


def test_the_result_is_said_before_the_ai_is_asked_again(monkeypatch):
    monkeypatch.setattr(TOOLS["set_timer"], "fn", lambda **k: "Timer set for 5 minutes.")
    order = []
    sent = script(monkeypatch, do(call("set_timer", minutes=5)), {"content": "Your timer for five minutes is running now."})
    b, events = make()
    real = b.emit

    async def emit(e):
        order.append((e["type"], e.get("speech"), len(sent)))
        await real(e)

    b.emit = emit
    assert go(b.say("could my pasta get a five minute timer")) == "Timer set for 5 minutes."
    assert ("partial", "Timer set for 5 minutes.", 1) in order  # spoken when the AI had been asked once
    assert [s for _, s, _ in order if s] == ["Timer set for 5 minutes."]  # and only once


def test_two_things_asked_get_the_whole_answer(monkeypatch):
    monkeypatch.setattr(TOOLS["set_timer"], "fn", lambda **k: "Timer set for 5 minutes.")
    script(monkeypatch, do(call("set_timer", minutes=5)), {"content": "Timer is on. And pasta needs salt."})
    b, _ = make()
    assert "salt" in go(b.say("start a pasta timer for five and tell me what it needs"))


def test_a_next_step_is_still_offered(monkeypatch):
    monkeypatch.setattr(TOOLS["set_timer"], "fn", lambda **k: "Timer set for 5 minutes.")
    script(monkeypatch, do(call("set_timer", minutes=5)), do(call("offer_next_step", question="Remind you to drain it?", tool="set_reminder", args={"text": "Drain", "in_minutes": 5})), {"content": "ok"})
    b, events = make()
    assert go(b.say("could my pasta get a five minute timer")) == "Timer set for 5 minutes."
    assert [e for e in events if e["type"] == "suggest"]


@pytest.fixture
def knows(monkeypatch):
    monkeypatch.setattr(learning, "guess", lambda said: {"set_volume": 0.8, "media": 0.1} if "loud" in said else {"set_volume": 0.02})


def test_saying_it_is_done_without_doing_it_gets_a_second_look(monkeypatch, knows):
    monkeypatch.setattr(TOOLS["set_volume"], "fn", lambda **k: "Volume at 20.")
    sent = script(monkeypatch, {"content": "Volume at 20."}, do(call("set_volume", percent=20)), {"content": "ok"})
    b, events = make()
    assert go(b.say("still too loud, make it 20")) == "Volume at 20."
    assert "set_volume" in sent[0][0]["content"] and "has not happened" in str(sent[1]) and b._did == [("set_volume", {"percent": 20.0})]
    script(monkeypatch, {"content": "Volume at 20."}, {"content": "Volume at 20."})
    b, events = make()
    assert "couldn't" in go(b.say("still too loud, make it 20"))


def test_an_answer_that_needed_no_action_survives_the_second_look(monkeypatch, knows):
    script(monkeypatch, {"content": "Concerts are loud because of the big speakers."}, {"content": "Concerts are loud because of the big speakers."})
    b, _ = make()
    assert "big speakers" in go(b.say("concerts are so loud"))


def test_the_hint(monkeypatch, knows):
    assert "probably set_volume" in abilities.hint("too loud") and abilities.hint("hello") == "" and abilities.likely("hello") == ""


@pytest.mark.parametrize("tool,said,meant", [("media", {"action": "pause"}, {"action": "play_pause"}), ("media", {"action": "volume up"}, {"action": "volume_up"}), ("arrange_window", {"place": "Split Screen", "app": "Word"}, {"place": "side by side", "app": "Word"}),
                                             ("arrange_window", {"place": "left third"}, {"place": "left third"}), ("close_app", {"name": "chrome"}, {"app": "chrome"})])
def test_other_words_for_the_same_choice(tool, said, meant):
    assert TOOLS[tool].check(said) == meant


def test_the_second_model_of_the_same_key_steps_in(monkeypatch, providers):
    monkeypatch.setattr(config, "BACKUPS", {"nvidia": "small/one"})
    answers, asked = providers
    answers[NV] = [502, sse({"content": "Hi."})]
    b, _ = make()
    assert go(b.say("tell me about forces")) == "Hi." and [(h, body["model"]) for h, body, _ in asked] == [(NV, config.PROVIDERS["nvidia"][2]), (NV, "small/one")]
    monkeypatch.setenv("ULTRON_MODEL", "my/own")
    assert [m.name for m in config.models()][:2] == ["my/own", config.PROVIDERS["openai"][2]]


# -- the fast voice --


def test_the_fast_voice(monkeypatch):
    from ultron import models, settings

    good = models.stt()
    assert models.voice_name() == "michael"
    settings.save({"quick": True})
    assert models.voice_name() == "norman" and models.stt() == good and not models.small()  # it hears as well as before
    settings.save({"voice": "heart"})
    assert models.voice_name() == "kristin"
    settings.save({"quick": False})
    assert models.voice_name() == "heart"


def test_changing_it_by_voice(monkeypatch):
    from ultron import settings, voice

    b, events = make()
    assert "changing" in go(b.say("use the fast voice")) and {"type": "voice", "action": "quick"} in events

    class Hub:
        listeners = []

    v, new = voice.Voice(Hub(), None, None), []
    v.ready = True
    monkeypatch.setattr(voice.threading, "Thread", lambda target, args=(), **k: type("T", (), {"start": lambda s: new.append(args)})())
    v._on_event({"type": "voice", "action": "quick"})
    assert settings.load()["quick"] and new[0][0]["quick"] is False  # what to go back to when it can't be fetched


def test_it_says_once_that_its_voice_is_slow(monkeypatch):
    from ultron import settings, stopwatch, voice

    class Loop:
        later = []
        def call_later(self, _s, fn): self.later.append(fn)

    class Hub:
        listeners = []

    v = voice.Voice(Hub(), type("B", (), {"idle": True})(), Loop())
    said = []
    monkeypatch.setattr(v, "_emit", lambda **e: said.append(e))
    monkeypatch.setattr(stopwatch, "waits", [{"understood": 0.7, "answered": 0.8, "sound": 0.6}] * 12)
    v._on_event({"type": "reply", "text": "Hi.", "speech": ""})
    assert not Loop.later
    monkeypatch.setattr(stopwatch, "waits", [{"understood": 0.7, "answered": 0.8, "sound": 2.2}] * 12)
    for _ in range(3):
        v._on_event({"type": "reply", "text": "Hi.", "speech": ""})
    assert len(Loop.later) == 1
    Loop.later[0]()
    assert "2 seconds" in said[-1]["text"] and settings.load()["quick_told"]
