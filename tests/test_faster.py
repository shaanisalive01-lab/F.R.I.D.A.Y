"""Answering sooner without cutting you off, and the parts that differ on a Mac and on Linux."""

import asyncio
import json
import time
from concurrent.futures import Future
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from test_ultron import FakeEngine, FakeMouth, go, home, sse  # noqa: F401
from ultron import brain, config, listening, llm, report, settings, speaking, stopwatch, system, voice


@pytest.mark.parametrize("words,wait", [
    ("turn the volume up", listening.COMPLETE), ("what time is it", listening.COMPLETE), ("open Visual", listening.PERHAPS), ("play", listening.PERHAPS),
    ("remind me to", listening.HANGING), ("Text Rahul and.", listening.HANGING), ("I think that, um", listening.HANGING), ("First,", listening.HANGING),
    ("what should I cook tonight", listening.SENTENCE), ("", listening.DONE)])
def test_how_long_it_waits_for_more(words, wait):
    assert listening.patience(words) == wait
    settings.save({"language": "es"})
    assert listening.patience(words) == listening.DONE


class Now:
    """Reads ahead at once, so the test doesn't depend on speed."""

    def submit(self, fn, *args):
        f = Future()
        try:
            f.set_result(fn(*args))
        except Exception as exc:
            f.set_exception(exc)
        return f


class Grows(FakeEngine):
    """Hears more of the sentence the longer the sound is."""

    def __init__(self, *parts):
        super().__init__("")
        self.parts, self.reads = parts, 0

    def text(self, audio):
        self.reads += 1
        loud = np.abs(audio).reshape(-1, voice.BLOCK).max(axis=1) > .01
        return self.parts[int(np.sum(np.diff(loud.astype(int)) == 1)) - (not loud[0])]


def hear(engine, *blocks):
    """(what it understood, blocks of silence before it did)"""
    got, quiet, owner = [], 0, voice.Owner()
    owner.forget()
    ears = voice.Ears(engine, owner, lambda t, o: got.append((t, quiet)), lambda **_: None, FakeMouth())
    for loud, n in [(0, 10), *blocks]:
        for _ in range(n):
            quiet = 0 if loud else quiet + 1
            ears.feed(np.full(voice.BLOCK, 0.1 * loud, np.float32))
    return got


def test_a_clear_command_is_answered_during_the_pause(monkeypatch):
    monkeypatch.setattr(listening, "AHEAD", Now())
    e = Grows("Ultron, turn the volume up.")
    (said, waited), = hear(e, (1, 20), (0, 40))
    assert said == "turn the volume up" and waited <= 6 and e.reads == 1  # under half a second, and read only once


def test_an_unfinished_sentence_gets_time(monkeypatch):
    monkeypatch.setattr(listening, "AHEAD", Now())
    assert [t for t, _ in hear(Grows("Ultron, remind me to", "Ultron, remind me to call Rahul."), (1, 15), (0, 16), (1, 20), (0, 40))] == ["remind me to call Rahul"]


def test_reading_ahead_that_fails_changes_nothing(monkeypatch):
    monkeypatch.setattr(listening, "AHEAD", SimpleNamespace(submit=lambda *_: Now().submit(lambda: 1 / 0)))
    assert [t for t, _ in hear(Grows("Ultron, open maps."), (1, 20), (0, 40))] == ["open maps"]


def test_a_long_first_sentence_starts_sooner():
    long = "Honestly, if I were you, I'd do the biology first because it is due tomorrow and the essay can easily wait until Friday."
    first, rest = speaking.opening(long)
    assert len(first) < 60 and f"{first} {rest}" == long and speaking.opening("Yes, it's open.") == ["Yes, it's open."]


def test_only_times_reach_the_report(monkeypatch):
    clock = iter([10.5, 12.0, 12.8])
    monkeypatch.setattr(stopwatch, "waits", stopwatch.collections.deque())
    monkeypatch.setattr(stopwatch, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    stopwatch._now.clear()
    stopwatch.mark("sound")  # a reminder: nobody waited for it
    stopwatch.begin(10.0)
    stopwatch.mark("answered")
    stopwatch.mark("sound")
    assert stopwatch.usual()[1:] == ["0.5 s to understand you", "1.5 s for the AI's first words", "0.8 s to make the first sound", "2.8 s in all"]
    monkeypatch.undo()
    assert "SPEED" in report.text()


def test_one_connection_and_a_stale_one_is_tried_again(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "openai")
    monkeypatch.setenv("ULTRON_ORDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "secret-key-of-mine")
    monkeypatch.setattr(llm, "_resting", {})
    monkeypatch.setattr(llm, "_warmed", {})
    seen, made, real = [], [], httpx.AsyncClient

    def reply(r):
        seen.append((r.method, r.headers.get("authorization")))
        if len(seen) == 2:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return httpx.Response(200, text=sse({"content": "Hi."}))

    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: made.append(1) or real(transport=httpx.MockTransport(reply)))

    async def nothing(_t): pass

    async def run():
        await llm.warm_up()
        await llm.warm_up()
        return [(await llm.chat([], [], nothing))["content"] for _ in range(2)]

    assert go(run()) == ["Hi.", "Hi."] and len(made) == 1 and not llm._resting
    assert [m for m, _ in seen] == ["HEAD", "POST", "POST", "POST"] and seen[0][1] is None  # the hello has no key


# -- other systems --


def test_apps_on_linux(monkeypatch, tmp_path):
    apps = tmp_path / "applications"
    apps.mkdir()
    for file, text in {"org.zen.desktop": "[Desktop Entry]\nType=Application\nName=Zen Browser\nExec=zen\n[Desktop Action new]\nName=New Window\n",
                       "hidden.desktop": "[Desktop Entry]\nType=Application\nName=Hidden\nNoDisplay=true\n", "link.desktop": "[Desktop Entry]\nType=Link\nName=Site\n"}.items():
        (apps / file).write_text(text)
    ran = []
    monkeypatch.setattr(system.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "none"))
    monkeypatch.setattr(system, "_apps", (-1e9, {}))
    monkeypatch.setattr(system.subprocess, "run", lambda cmd, **_: ran.append(cmd) or SimpleNamespace(returncode=0))
    assert "Zen Browser" in system.installed() and not {"Hidden", "Site", "New Window"} & set(system.installed())
    assert system.open_app("zen") == "Opening Zen Browser." and ran == [["gtk-launch", "org.zen"]]


def test_apps_and_sound_on_a_mac(monkeypatch):
    ran = []
    monkeypatch.setattr(system.sys, "platform", "darwin")
    monkeypatch.setattr(system, "_apps", (system.time.monotonic(), {"Claude": "/Applications/Claude.app"}))
    monkeypatch.setattr(system.subprocess, "run", lambda cmd, **_: ran.append(cmd) or SimpleNamespace(returncode=0))
    monkeypatch.setattr(system.subprocess, "Popen", lambda cmd, **_: ran.append(cmd))
    assert system.open_app("cloud") == "Opening Claude." and system.open_app("finder") == "Opening Finder." and system.volume(30) == "Volume at 30."
    assert system.quit_app("claude") == "Closing Claude."
    assert ran[0] == ["open", "/Applications/Claude.app"] and ran[1] == ["open", system._FINDER] and "30" in ran[2][-1] and ran[3][-1] == "Claude"


def test_a_missing_program_is_said_plainly(monkeypatch):
    def missing(*_a, **_k):
        raise FileNotFoundError

    monkeypatch.setattr(system.sys, "platform", "linux")
    monkeypatch.setattr(system.subprocess, "run", missing)
    for ask in (lambda: system.volume(20), lambda: system.media("play_pause"), lambda: system.theme(True)):
        with pytest.raises(system.CantDo):
            ask()


def test_the_model_is_not_offered_eyes_it_does_not_have(monkeypatch):
    async def emit(_e): pass

    names = lambda: {t.name for t in brain.Brain(emit)._tools_for("click the button and read my screen")}  # noqa: E731
    monkeypatch.setattr(brain.pilot.screen, "AVAILABLE", False)
    assert not names() & brain.NEEDS_SCREEN
    monkeypatch.setattr(brain.pilot.screen, "AVAILABLE", True)
    assert brain.NEEDS_SCREEN <= names()


@pytest.mark.parametrize("request_,heard,want", [
    ("text Rahul that I'm late", "Ultron, text Rahul that I'm late.", listening.SENTENCE), ("I was wondering about the difference", "I was wondering about the difference", listening.HANGING),
    ("the problem is, well", "The problem is, well.", listening.HANGING), ("what do you think", "What do you think?", listening.SENTENCE), ("is everything going well", "Is everything going well?", listening.SENTENCE),
    ("volume up", "Volume up", listening.COMPLETE), ("he said no", 'He said "no."', listening.SENTENCE), ("tell me about Rome", "", listening.SENTENCE)])
def test_the_full_stop_says_whether_you_are_done(request_, heard, want):
    assert listening.patience(request_, heard) == want


def test_the_small_model_writes_no_full_stops_so_there_they_do_not_count(monkeypatch):
    import numpy as np

    from test_ultron import FakeEngine, listen, voice

    def silence(small):
        monkeypatch.setattr(listening.models, "small", lambda: small)
        said = []
        _, _, ears = listen(FakeEngine("tell me something about old Rome", wakes=False), seconds=0)
        ears.say = lambda text, owner: said.append(text)
        ears.listen()
        for _ in range(int(1.5 * voice.SEC)):
            ears.feed(np.full(voice.BLOCK, 0.1, np.float32))
        for n in range(60):
            ears.feed(np.zeros(voice.BLOCK, np.float32))
            time.sleep(0.002)
            if said:
                return n / voice.SEC

    assert silence(True) < 1.0 < silence(False)
