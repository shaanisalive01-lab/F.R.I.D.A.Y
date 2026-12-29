"""The island's looks and the briefing it shows."""

import pytest
from fastapi.testclient import TestClient

from test_ultron import go, home, make  # noqa: F401
from ultron import config, panels, server, settings, status, undo
from ultron.tools import TOOLS, ToolError


def test_a_look_by_voice_and_back():
    b, events = make()
    assert "blue" in go(b.say("use the blue look")) and settings.load()["look"] == "blue"
    assert [e for e in events if e["type"] == "look"] == [{"type": "look", "look": "blue", "sounds": True}]
    go(b.say("turn off the beeps"))
    assert not panels.look()["sounds"] and panels.look()["look"] == "blue"
    undo.undo_last()
    assert panels.look()["sounds"]
    with pytest.raises(ToolError):
        panels.island_look("green")


def test_the_window_can_pick_one_and_nothing_else():
    with TestClient(server.create_app()) as c:
        post = lambda **x: c.post("/settings", json=x, headers={"x-ultron-token": config.token()})  # noqa: E731
        assert post(look="clean").json()["look"] == "clean" and post(look="<script>").status_code == 400
        assert c.get("/home-data", headers={"x-ultron-token": config.token()}).json()["look"] == "clean"


def test_the_briefing_is_shown_in_rows(monkeypatch):
    settings.save({"city": "Pune", "call_me": "boss"})
    monkeypatch.setattr(TOOLS["get_weather"], "fn", lambda city: "Pune: 24°C.")
    monkeypatch.setattr(status, "_reminders", lambda now: "Reminders: call the bank at 5:00 PM.")
    monkeypatch.setattr(status, "_mail", lambda now: (_ for _ in ()).throw(OSError()))
    b, events = make()
    said = go(b.say("good morning"))
    shown = next(e for e in events if e["type"] == "panel")
    assert "Reminders: call the bank" in said and shown["panel"] == "briefing" and "boss" in shown["day"]
    assert ("Weather", "Pune: 24°C") in shown["rows"] and ("Reminders", "Call the bank at 5:00 PM") in shown["rows"] and not any(w == "Mail" for w, _ in shown["rows"])
