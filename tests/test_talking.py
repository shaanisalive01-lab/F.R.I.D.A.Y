"""Talking over Ultron, its voices, and reading pages that have no text in them."""

import collections
import sys
import threading
import time
import types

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
    mouth.speaking, mouth.saying, mouth.echo = True, saying, Clear()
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
    assert mouth.stopped and asked == ["open the maps please"]
    assert over("wait")[0].stopped


@pytest.mark.parametrize("words", ["report is due on Friday", "mhm", "the lab reports are do Friday", "", "et je"])
def test_its_own_voice_and_mumbles_do_not(words):
    assert not over(words, seconds=0.6)[0].stopped


class Doubtful(Clear):
    """Sound under Ultron's voice that may be echo. When it is a person, it stops moving with the echo."""

    someone = False

    def __init__(self, person):
        self.person, self.n = person, 0

    def likeness(self):
        self.n += 1
        return 0.2 if self.person and self.n > 8 else 0.45


def talk_over(monkeypatch, person, words, seconds=8, known=False, who=ME):
    """Ultron talks for a while, with a person or only its echo underneath."""
    clock = [100.0]
    monkeypatch.setattr(voice.time, "monotonic", lambda: clock[0])
    heard = iter(words) if isinstance(words, list) else None
    mouth = FakeMouth()
    mouth.speaking, mouth.saying, mouth.echo = True, "", Doubtful(person)
    mouth.lately = collections.deque(["The lab report is due on Friday."])
    owner = voice.Owner()
    owner.forget()
    if known:
        owner.learn([ME] * 5)
    engine = FakeEngine(words, wakes=False, who=who)
    if heard:
        engine.text = lambda _audio: next(heard, "")
    ears = voice.Ears(engine, owner, lambda *_: None, lambda **_: None, mouth)
    for _ in range(int(seconds * voice.SEC)):
        clock[0] += voice.BLOCK / voice.RATE
        ears.feed(np.full(voice.BLOCK, 0.02, np.float32))
        if mouth.stopped:
            break
    return mouth, clock[0] - 100


def test_a_quiet_voice_is_told_from_echo(monkeypatch):
    mouth, took = talk_over(monkeypatch, True, "open maps")
    assert mouth.stopped and took < 2
    assert talk_over(monkeypatch, True, ["open maps", "maps now", "now"])[0].stopped
    assert not talk_over(monkeypatch, False, ["take care", "", "screen thing", "gonna green", ""], seconds=20)[0].stopped
    for own in ("", "mhm yeah", "the lab report is due"):
        assert not talk_over(monkeypatch, True, own)[0].stopped, own


def test_only_the_owners_quiet_voice_stops_it(monkeypatch):
    assert not talk_over(monkeypatch, True, "welcome back to the show", seconds=20, known=True, who=OTHER)[0].stopped
    assert talk_over(monkeypatch, True, "open maps", known=True)[0].stopped


def test_its_voice_never_goes_up_and_down(monkeypatch):
    """It used to turn itself down at every sound that might be a person. What reaches the speaker is the sentence, untouched."""
    played = []

    class Out:
        def __init__(self, **_): pass
        def start(self): pass
        def write(self, x): played.append(x[:, 0])

    sd = types.ModuleType("sounddevice")
    sd.OutputStream, sd.PortAudioError = Out, OSError
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    m = voice.Mouth(lambda **_: None)
    x = np.sin(np.arange(24000) / 20).astype(np.float32) * 0.2
    m._play(x, 24000, m.turn)
    assert np.array_equal(np.concatenate(played), x)


def test_every_sentence_is_equally_loud():
    from ultron import speaking

    t = np.arange(24000) / 24000
    out = [speaking.level((k * np.sin(2 * np.pi * 200 * t)).astype(np.float32), 24000) for k in (0.05, 0.2, 0.9)]
    assert np.ptp([20 * np.log10(np.sqrt(np.mean(x * x))) for x in out]) < 0.5 and max(np.abs(x).max() for x in out) < 1
    assert not speaking.level(np.zeros(24000, np.float32), 24000).any()


def test_no_voice_is_metallic_unless_asked(monkeypatch):
    from ultron import speaking

    x = np.sin(np.arange(24000) / 20).astype(np.float32) * 0.2
    monkeypatch.delenv("ULTRON_FX", raising=False)
    assert speaking.effect(x, 24000) is x
    monkeypatch.setenv("ULTRON_FX", "1")
    assert not np.array_equal(speaking.effect(x, 24000), x)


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


def test_who_had_a_voice_that_is_gone_gets_the_nearest():
    for old, new in (("cori", "heart"), ("maya", "heart"), ("fenrir", "michael"), ("norman", "michael"), ("george", "george")):
        settings.save({"voice": old})
        assert models.voice_name() == new and set(models.voices()) == {"michael", "george", "heart"}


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
