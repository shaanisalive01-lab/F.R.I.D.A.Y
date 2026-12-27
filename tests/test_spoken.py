"""Sounding like a person: which voice speaks, and how it says what is written."""

from types import SimpleNamespace

import numpy as np
import pytest

from test_ultron import home  # noqa: F401
from ultron import models, settings, speaking, spoken, voice


@pytest.mark.parametrize("written,said", [
    ("It's 07:05 AM.", "It's seven oh five AM."), ("At 19:30, not 7:00.", "At 7 30 PM, not 7 o'clock."), ("At 6:00 pm", "At 6 PM"), ("At 0:15", "At 12 15 AM"),
    ("31°C, 26–33 today", "31 degrees, 26 to 33 today"), ("It's -5°C and 40 °F", "It's minus 5 degrees and 40 degrees Fahrenheit"),
    ("$4.50 or ₹350", "4 dollars and 50 cents or 350 rupees"), ("$1 and $2.5 million", "1 dollar and 2.5 million dollars"), ("£3.00", "3 pounds"),
    ("Call 555-1234 or +91 98765-43210 on 2026-01-09", "Call 555-1234 or +91 98765-43210 on 2026-01-09"),
    ("Ask Dr. Sharma, e.g. today", "Ask Doctor Sharma, for example today"), ("**Done** — see `notes_v2.pdf`", "Done, see notes v2.pdf"),
    ("I use C# for task #2", "I use C# for task number 2"), ("A well-known, ordinary sentence.", "A well-known, ordinary sentence."),
])
def test_said_like_a_person(written, said):
    assert spoken.aloud(written) == said


def test_where_sentences_end():
    assert spoken.sentences("Call Dr. Sharma at 5 p.m. today. No. I can't! Why?") == ["Call Dr. Sharma at 5 p.m. today.", "No.", "I can't!", "Why?"]
    assert spoken.finished("I called Dr. Sha") == "" and spoken.finished("Done. I called Dr. Sha") == "Done."


class Tts:
    def __init__(self):
        self.asked = []

    def generate(self, text, sid=0, speed=1.0):
        self.asked.append((text, sid))
        return SimpleNamespace(samples=[0.1] * 1000, sample_rate=1000)


def test_it_breathes_between_sentences_but_not_inside_one():
    m = speaking.Mouth(lambda **_: None)
    m.tts, m.human = Tts(), 16
    whole, part, call = (len(m.sound(t, plain=p)[0]) for t, p in (("It's 07:05.", False), ("First we eat,", False), ("Hello.", True)))
    assert whole == 1000 + int(speaking.BREATH * 1000) and part == call == 1000
    assert m.tts.asked[0] == ("It's seven oh five.", 16)
    settings.save({"language": "fr"})
    m.sound("À 07:05.")
    assert m.tts.asked[-1][0] == "À 07:05."


@pytest.mark.parametrize("voice_,english,hindi,small", [("", "michael", "atlas", "norman"), ("heart", "heart", "maya", "kristin"), ("priyamvada", "heart", "priyamvada", "kristin")])
def test_the_nearest_voice_everywhere(voice_, english, hindi, small):
    settings.save({"voice": voice_})
    assert models.voice_name() == english
    settings.save({"language": "hi"})
    assert models.voice_name() == hindi
    settings.save({"language": "en", "light": True})
    assert models.voice_name() == small
    for code in ("es", "fr", "de", "pt", "hi"):
        settings.save({"language": code})
        assert models.voice_name() in models.voices()


def test_it_keeps_talking_while_the_new_voice_downloads(monkeypatch):
    from test_ultron import FakeEngine

    did = []
    (models.folder() / models._NATURAL).mkdir(parents=True)
    monkeypatch.setattr(models, "ensure", lambda _p: did.append("get " + models.voice_name()))
    monkeypatch.setattr(voice, "Engine", lambda: SimpleNamespace(load_language=lambda: None, **vars(FakeEngine(""))))
    monkeypatch.setattr(voice.threading, "Thread", lambda target, args=(), **_: SimpleNamespace(start=lambda: target(*args)))
    v = voice.Voice(SimpleNamespace(listeners=[], emit=None), None, None)
    v._emit = lambda **k: None
    v.mouth.load = lambda: did.append("load " + models.voice_name())
    v.mouth.run = lambda: None
    v.alive = False
    v._run()
    assert did == ["get atlas", "load atlas", "get michael", "load michael"] and models.stand_in == ""


def test_models_packed_anew_are_taken_and_changed_ones_are_not(monkeypatch):
    import io
    import tarfile

    def pack(**files):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:bz2") as tar:
            for name, body in files.items():
                info = tarfile.TarInfo(f"{models._HUMAN}/{name}")
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
        return out.getvalue()

    def serve(data):
        return lambda *_a, **_k: __import__("contextlib").nullcontext(SimpleNamespace(raise_for_status=lambda: None, iter_bytes=lambda _n: [data]))

    monkeypatch.setattr(models, "FILES", {})
    sha = models.hashlib.sha256(b"good").hexdigest()
    monkeypatch.setattr(models, "PARTS", {models._HUMAN: {"model": sha}})
    monkeypatch.setattr(models.httpx, "stream", serve(pack(model=b"evil", readme=b"1")))
    with pytest.raises(RuntimeError):
        models.ensure()
    assert not models.tts().exists()
    monkeypatch.setattr(models.httpx, "stream", serve(pack(model=b"good", readme=b"2")))
    models.ensure()
    assert [p.name for p in models.tts().iterdir()] == ["model"]


def test_effect_and_level_keep_the_length():
    assert len(speaking.level(np.full(5000, 0.1, np.float32), 1000)) == 5000
