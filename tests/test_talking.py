"""Talking over Ultron, its voices, and reading pages that have no text in them."""

import collections
import threading
import time

import numpy as np
import pytest

from test_ultron import ME, OTHER, FakeEngine, FakeMouth, home, listen  # noqa: F401
from ultron import echo, look, models, screen, settings, voice


class Clear:
    """An echo canceller for a perfect room."""

    someone = True

    def clean(self, block, when):
        return block

    def likeness(self):
        return 0.1


def over(words, saying="The lab report is due on Friday.", who=ME, known=False, seconds=2.5, **kw):
    mouth = FakeMouth()
    mouth.speaking, mouth.saying, mouth.echo, mouth.soft_until = True, saying, Clear(), 0.0
    mouth.lately = collections.deque([saying])
    owner = voice.Owner()
    owner.forget()
    if known:
        owner.learn([ME] * 5)
    asked = []
    ears = voice.Ears(FakeEngine(words, who=who, wakes=False, **kw), owner, lambda t, o: asked.append(t), lambda **e: None, mouth)
    listen(ears.e, seconds, ears=ears)
    return mouth, asked


def test_just_talking_stops_it_and_is_heard():
    mouth, asked = over("open the maps please")
    assert mouth.stopped and mouth.soft_until and asked == ["open the maps please"]
    assert over("wait")[0].stopped


@pytest.mark.parametrize("words", ["report is due on Friday", "mhm", "the lab reports are do Friday", "", "et je"])
def test_its_own_voice_and_mumbles_do_not(words):
    assert not over(words, seconds=0.6)[0].stopped


class Doubtful(Clear):
    """Echo that is never quite gone: speech, but nothing says whose."""

    someone = False

    def likeness(self):
        return 0.42


def talk_over(monkeypatch, person, words, seconds=8, known=False, who=ME):
    """Ultron talks for a while. Its echo stops when it does; a person's voice doesn't."""
    clock = [100.0]
    monkeypatch.setattr(voice.time, "monotonic", lambda: clock[0])
    mouth = FakeMouth()
    mouth.speaking, mouth.saying, mouth.echo, mouth.soft_until, mouth.hush_until = True, "", Doubtful(), 0.0, 0.0
    mouth.lately = collections.deque(["The lab report is due on Friday."])
    owner = voice.Owner()
    owner.forget()
    if known:
        owner.learn([ME] * 5)
    ears = voice.Ears(FakeEngine(words, wakes=False, who=who), owner, lambda *_: None, lambda **_: None, mouth)
    for _ in range(10):  # a quiet room first
        ears.hiss = 0.001
    silences, was = 0, 0.0
    for _ in range(int(seconds * voice.SEC)):
        clock[0] += voice.BLOCK / voice.RATE
        silent = clock[0] < mouth.hush_until
        silences += silent and not was
        was = silent
        ears.feed(np.full(voice.BLOCK, 0.02 if person else 0.0005 if silent else 0.1, np.float32))
        if mouth.stopped:
            break
    return mouth, silences, clock[0] - 100


def test_a_moment_of_silence_tells_a_quiet_voice_from_echo(monkeypatch):
    mouth, silences, took = talk_over(monkeypatch, True, "open maps")
    assert mouth.stopped and silences == 1 and took < 2
    mouth, silences, _ = talk_over(monkeypatch, False, "open maps", seconds=20)
    assert not mouth.stopped and silences <= 5  # and it doesn't keep stopping for nothing
    assert not talk_over(monkeypatch, True, "mhm yeah")[0].stopped
    assert not talk_over(monkeypatch, True, "the lab report is due")[0].stopped


def test_someone_else_talking_neither_stops_it_nor_makes_it_stutter(monkeypatch):
    mouth, silences, _ = talk_over(monkeypatch, True, "welcome back to the show", seconds=20, known=True, who=OTHER)
    assert not mouth.stopped and silences <= 5
    assert talk_over(monkeypatch, True, "open maps", known=True)[0].stopped


def test_only_you_can_talk_over_it_once_it_knows_you():
    assert over("open the maps please", known=True)[0].stopped
    assert not over("open the maps please", known=True, who=OTHER)[0].stopped


def test_echo_is_removed_and_you_are_not():
    rng = np.random.default_rng(1)
    far = np.convolve(rng.normal(0, 0.15, 16000 * 8), np.ones(4) / 4, "same").astype(np.float32)
    room = np.zeros(4000)
    room[1600], room[2100], room[3000] = 0.6, 0.2, 0.1  # 100 ms late, and it rings
    mic = np.convolve(far, room)[:len(far)].astype(np.float32)
    you = np.zeros_like(mic)
    t = np.arange(16000) / 16000
    you[16000 * 6:16000 * 7] = 0.02 * sum(np.sin(2 * np.pi * 150 * k * t) for k in range(1, 25)) * (1 + np.sin(2 * np.pi * 4 * t))  # a buzz like a voice
    e, out, someone = echo.Echo(), [], []
    for i in range(0, len(far), voice.BLOCK):
        e.play(far[i:i + voice.BLOCK], 50 + i / 16000)
        out.append(e.clean((mic + you)[i:i + voice.BLOCK], 50 + (i + voice.BLOCK) / 16000))
        someone.append(e.someone)
    out, at = np.concatenate(out), lambda s: int(s * voice.SEC)
    assert np.std(out[16000 * 4:16000 * 6]) < 0.2 * np.std(mic[16000 * 4:16000 * 6])
    heard, said = out[16000 * 6:16000 * 7], you[16000 * 6:16000 * 7]
    assert np.corrcoef(heard, said)[0, 1] > 0.9
    assert not any(someone[at(3):at(6) - 1]) and sum(someone[at(6) + 1:at(7)]) > 8


def test_ordinary_listening_is_untouched():
    x = np.ones(voice.BLOCK, np.float32)
    e = echo.Echo()
    assert e.clean(x, 100.0) is x and e.someone  # a pause while it thinks: you can still cut in
    e.play(np.ones(8000, np.float32), 100.0)
    e.cut(100.1)
    assert e.active(100.5) and not e.active(101.5)


def test_sentences_are_prepared_ahead_and_a_stop_drops_them(monkeypatch):
    m, played = voice.Mouth(lambda **_: None), []
    monkeypatch.setattr(m, "sound", lambda t: (t, 1))

    def play(t, _rate, turn):
        played.append(t)
        if t == "Two.":
            m.stop()

    monkeypatch.setattr(m, "_play", play)
    threading.Thread(target=m.run, daemon=True).start()
    m.say("One. Two. Three.")
    time.sleep(0.3)
    m.say("Four.")
    time.sleep(0.3)
    assert played == ["One.", "Two.", "Four."] and not m.speaking


def test_long_sentences_start_sooner():
    long = "First we go to the market, " * 12 + "and then home."
    parts = voice.clauses(long)
    assert " ".join(parts) == long and all(len(p) <= 190 for p in parts) and voice.clauses("Short, and sweet.") == ["Short, and sweet."]


def test_an_old_voice_becomes_a_natural_one_once():
    settings.save({"voice": "cori"})
    models.more_natural()
    assert models.voice_name() == "maya"
    settings.save({"voice": "norman"})  # picked on purpose afterwards
    models.more_natural()
    assert models.voice_name() == "norman"


class Scan:
    def __init__(self, text):
        self.text, self.shots = text, 0

    def find(self, name=""):
        return screen.Window(1, "Scan.pdf - Reader", "reader")

    def read(self, win, limit=0):
        return self.text

    def picture(self, win, widest=0):
        self.shots += 1
        return b"png"


def test_pages_without_text_are_read_from_how_they_look(monkeypatch):
    scan, page = Scan("File\nEdit\nView"), Scan("On the screen now:\n" + "A long and ordinary sentence about nothing in particular at all. " * 5)
    monkeypatch.setattr(look, "read_picture", lambda png: "Mitosis has four phases, and each takes its time.")
    monkeypatch.setattr(screen, "desktop", lambda: scan)
    assert "Mitosis has four phases" in look.look_at_screen()
    monkeypatch.setattr(screen, "desktop", lambda: page)
    assert "ordinary sentence" in look.look_at_screen() and page.shots == 0


def test_a_headset_switched_off_does_not_lose_the_sentence(monkeypatch):
    sd = pytest.importorskip("sounddevice") if __import__("ctypes.util").util.find_library("portaudio") else None
    if sd is None:
        pytest.skip("no sound library here")
    opened, wrote = [], []

    class Out:
        def __init__(self, **_):
            opened.append(self)

        def start(self):
            pass

        def write(self, x):
            if len(opened) == 1 and len(wrote) == 2:
                raise sd.PortAudioError("gone")
            wrote.append(len(x))

        abort = stop = close = lambda self, ignore_errors=True: None

    monkeypatch.setattr(sd, "OutputStream", Out)
    m = voice.Mouth(lambda **_: None)
    m._play(np.zeros(8000, np.float32), 16000, m.turn)
    m._play(np.zeros(1600, np.float32), 16000, m.turn)
    assert sum(wrote) == 9600 and len(opened) == 2
