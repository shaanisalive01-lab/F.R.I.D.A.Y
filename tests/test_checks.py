"""Check Ultron: every part, working and not. Windows, its apps and the sound devices are stand-ins here."""

import asyncio
import json
import sys
import types
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_ultron import home, providers, sse  # noqa: F401

from ultron import checks, config, look, screen, settings, voice, whatsapp
from ultron.checks import BROKEN, MISSING, WORKS
from ultron.server import create_app


class Mic:
    level = 0.1

    def read(self):
        return np.full(voice.BLOCK, self.level, np.float32)

    def close(self):
        self.closed = True


def test_microphone(monkeypatch):
    monkeypatch.setattr(voice, "_mics", lambda: [(0, "Mic")])
    monkeypatch.setattr(voice, "Microphone", Mic)
    assert checks.microphone(0.3)[0] == WORKS
    monkeypatch.setattr(Mic, "level", 0.0)
    state, found, fix = checks.microphone(0.3)
    assert state == BROKEN and "silence" in found and "Privacy" in fix
    monkeypatch.setattr(voice, "Microphone", lambda: 1 / 0)
    assert checks.microphone()[0] == BROKEN
    monkeypatch.setattr(voice, "_mics", lambda: [])
    assert checks.microphone()[0] == MISSING
    settings.save({"listening": False})
    assert checks.microphone()[0] == BROKEN and "muted" in checks.microphone()[1]


def test_speaker(monkeypatch):
    played = []

    class Out:
        def __init__(self, **_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def write(self, x): played.append(x)

    sd = types.ModuleType("sounddevice")
    sd.query_devices, sd.OutputStream = lambda *_: {"default_samplerate": 48000.0}, Out
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    assert checks.speaker()[0] == WORKS and 0.1 < np.abs(played[0]).max() < 0.3
    sd.OutputStream = lambda **_: 1 / 0
    assert checks.speaker()[0] == BROKEN and checks.speaker()[2]
    sd.query_devices = lambda *_: 1 / 0
    assert checks.speaker()[0] == MISSING


def test_ai(monkeypatch, providers):  # noqa: F811
    answers, _ = providers
    answers.update({"integrate.api.nvidia.com": 401, "api.openai.com": sse({"content": "ok"}), "generativelanguage.googleapis.com": 429})
    state, found, _ = asyncio.run(checks.ai())
    assert state == WORKS and "api.openai.com answered" in found and "nvidia.com says this key isn't valid" in found
    answers["api.openai.com"] = 500
    state, found, fix = asyncio.run(checks.ai())
    assert state == BROKEN and "500" in found and fix and "secret" not in found
    for _, env, _ in config.PROVIDERS.values():
        monkeypatch.delenv(env, raising=False)
    assert asyncio.run(checks.ai())[0] == MISSING
    answers["127.0.0.1"] = sse({"content": "ok"})
    assert "Ollama" in asyncio.run(checks.ai())[1]


class Desk:
    """A desktop that remembers if anything was pressed or typed."""

    def __init__(self, app="", items=(), boxes=()):
        self.open, self.shown, self.typed, self.touched = app, list(items), list(boxes), []

    def windows(self):
        return [SimpleNamespace(hwnd=1, title="Private title", app=self.open)] if self.open else []

    def items(self, _win):
        return [SimpleNamespace(kind="button", name=n, enabled=True) for n in self.shown]

    def boxes(self, _win):
        return self.typed

    def __getattr__(self, name):  # click, press, type, focus...
        return lambda *_a, **_k: self.touched.append(name)


@pytest.fixture
def windows(monkeypatch):
    opened = []
    monkeypatch.setattr(screen, "AVAILABLE", True)
    monkeypatch.setattr(screen, "WINDOWS", True)
    monkeypatch.setattr(checks, "PATIENCE", 0.05)
    monkeypatch.setattr(checks.system, "open_link", opened.append)
    monkeypatch.setattr(whatsapp, "installed", lambda: True)
    monkeypatch.setattr(checks, "phone_link_installed", lambda: True)

    def use(desk):
        monkeypatch.setattr(screen, "desktop", lambda: desk)
        return desk

    use.opened = opened
    return use


def test_screen_reading(monkeypatch, windows):
    monkeypatch.setattr(look, "read_picture", lambda png: "Ultron can read this" if png[:4] == b"\x89PNG" else "")
    windows(Desk("notepad", ["File", "Edit"]))
    assert checks.screen_reading()[0] == WORKS
    monkeypatch.setattr(look, "read_picture", lambda _png: "")
    assert checks.screen_reading()[0] == BROKEN and "character recognition" in checks.screen_reading()[2]
    windows(Desk("notepad"))
    assert checks.screen_reading()[0] == BROKEN
    settings.save({"screen": False})
    assert "switched off" in checks.screen_reading()[1]
    monkeypatch.setattr(screen, "AVAILABLE", False)
    assert checks.screen_reading()[0] == MISSING


def test_whatsapp(monkeypatch, windows):
    desk = windows(Desk("whatsapp.root", ["Send", "Call"], [("box", "")]))
    assert checks.whatsapp()[0] == WORKS and not desk.touched and not windows.opened
    desk = windows(Desk("whatsapp.root", ["Get started"]))
    assert checks.whatsapp()[0] == BROKEN and "Sign in" in checks.whatsapp()[2] and not desk.touched
    windows(Desk())
    assert "didn't open" in checks.whatsapp()[1] and set(windows.opened) == {"whatsapp://"}  # no number, no text
    settings.save({"whatsapp": False})
    assert "switched off" in checks.whatsapp()[1]
    monkeypatch.setattr(whatsapp, "installed", lambda: False)
    assert checks.whatsapp()[0] == MISSING and "Store" in checks.whatsapp()[2]


def test_phone_link(monkeypatch, windows):
    desk = windows(Desk("phoneexperiencehost", ["Messages", "Calls", "Call"]))
    assert checks.phone_link()[0] == WORKS and not desk.touched
    desk = windows(Desk("phoneexperiencehost", ["Get started"]))
    assert checks.phone_link()[0] == BROKEN and not desk.touched
    windows(Desk())
    assert "didn't open" in checks.phone_link()[1] and set(windows.opened) == {"ms-phone:"}
    monkeypatch.setattr(checks, "phone_link_installed", lambda: False)
    assert checks.phone_link()[0] == MISSING


def test_music():
    def player(answer):
        async def now():
            return answer() if callable(answer) else answer
        return SimpleNamespace(now=now)

    state, found, _ = asyncio.run(checks.music(player({"title": "Secret song"})))
    assert state == WORKS and "Secret song" not in found
    assert "nothing is playing" in asyncio.run(checks.music(player(None)))[1]
    assert asyncio.run(checks.music(player(lambda: 1 / 0)))[0] == BROKEN

    def gone():
        raise ImportError("winrt")

    assert asyncio.run(checks.music(player(gone)))[0] == MISSING
    settings.save({"playing": False})
    assert asyncio.run(checks.music(player(None)))[0] == BROKEN


def test_all_of_them_run_even_when_one_breaks(monkeypatch):
    async def fine():
        return WORKS, "Fine.", ""

    async def broken():
        raise RuntimeError("Rahul's number")

    monkeypatch.setattr(checks, "CHECKS", {"Microphone": broken, "Speaker": fine})
    with TestClient(create_app()) as c:
        assert c.post("/check").status_code == 403
        out = c.post("/check", headers={"x-ultron-token": config.token()}).json()["checks"]
    assert [(x["name"], x["state"]) for x in out] == [("Microphone", BROKEN), ("Speaker", WORKS)] and "Rahul" not in json.dumps(out)
