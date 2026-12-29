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


def test_asking_shows_a_panel(monkeypatch):
    from ultron import tools

    tools.set_reminder("Library books", in_minutes=5)
    monkeypatch.setattr(panels, "computer", lambda: {"processor": 12, "memory": 71, "disk": 40, "free": 200, "battery": None, "plugged": True})
    monkeypatch.setattr(TOOLS["diagnose"], "fn", lambda: "All systems are fine.")
    b, events = make()
    go(b.say("run a diagnostic"))
    go(b._run("list_reminders", {}))
    health, soon = [e for e in events if e["type"] == "panel"]
    assert health["time"] == "71%" and ("Disk", "40% full, 200 GB free") in health["rows"] and not any(w == "Battery" for w, _ in health["rows"])
    assert soon["time"] == "1 reminder" and soon["rows"][0][1] == "Library books"
    assert panels.fits("calendar_events", {}) and not panels.fits("calendar_events", {"day": "tomorrow"}) and not panels.fits("calendar_events", {"days": 7.0})


def test_the_command_centre(monkeypatch):
    from ultron import jobs, schedule, tools

    tools.set_reminder("Library books", in_minutes=5)
    schedule.schedule_task("Look up jobs", "2030-01-07 09:00", every="week")
    monkeypatch.setattr(jobs, "running", [jobs.Job("Comparing laptops", "Reading", 3, 8)])
    monkeypatch.setitem(panels._slow, "at", -1e9)
    b, events = make()
    go(b.say("open the command centre"))
    go(b.say("close the command centre"))
    assert [e["open"] for e in events if e["type"] == "centre"] == [True, False]
    with TestClient(server.create_app()) as c:
        assert c.get("/centre-data").status_code == 403 and c.get("/centre").status_code == 200
        got = c.get("/centre-data", headers={"x-ultron-token": config.token()}).json()
    assert got["jobs"][0]["done"] == 3 and got["reminders"][0]["text"] == "Library books" and got["schedules"][0]["often"] == "every Monday at 9:00 AM"
    assert 0 <= got["computer"]["memory"] <= 100 and "calendar" in got["problem"]
