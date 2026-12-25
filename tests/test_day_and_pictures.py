"""Connecting a calendar, and pictures of the screen when nobody can look at them."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_features import Desk
from test_ultron import home  # noqa: F401

from ultron import checks, config, day, instant, look, screen
from ultron.server import create_app
from ultron.tools import ToolError

LINK = "https://calendar.google.com/calendar/ical/me%40gmail.com/private-0123456789abcdef/basic.ics"


def google(*events):
    """What Google really sends: its own time zone block, times in that zone, and Windows line ends."""
    zone = "BEGIN:VTIMEZONE\nTZID:Asia/Kolkata\nX-LIC-LOCATION:Asia/Kolkata\nBEGIN:STANDARD\nTZOFFSETFROM:+0530\nTZOFFSETTO:+0530\nTZNAME:GMT+5:30\nDTSTART:19700101T000000\nEND:STANDARD\nEND:VTIMEZONE\n"
    return ("BEGIN:VCALENDAR\nPRODID:-//Google Inc//Google Calendar 70.9054//EN\nVERSION:2.0\nCALSCALE:GREGORIAN\nX-WR-CALNAME:me\nX-WR-TIMEZONE:Asia/Kolkata\n"
            + zone + "".join(events) + "END:VCALENDAR\n").replace("\n", "\r\n").encode()


def event(title, hours, extra=""):
    ist = timezone(timedelta(hours=5, minutes=30))
    t = datetime.now(ist) + timedelta(hours=hours)
    return (f"BEGIN:VEVENT\nDTSTART;TZID=Asia/Kolkata:{t:%Y%m%dT%H%M%S}\nDTEND;TZID=Asia/Kolkata:{t + timedelta(hours=1):%Y%m%dT%H%M%S}\n"
            f"DTSTAMP:20260101T000000Z\nUID:{title}@google.com\nSUMMARY:{title}\nSTATUS:CONFIRMED\n{extra}END:VEVENT\n")


@pytest.fixture
def web(monkeypatch):
    monkeypatch.delenv("GOOGLE_CALENDAR_ICS", raising=False)
    monkeypatch.setitem(day._cache, "url", "")
    answer = SimpleNamespace(status_code=200, content=google(event("Physics exam", 26), event("Lab", 3, "RRULE:FREQ=DAILY;COUNT=3\n")))
    monkeypatch.setattr(day.httpx, "get", lambda *a, **k: answer)
    yield answer
    day.os.environ.pop("GOOGLE_CALENDAR_ICS", None)


def test_connecting_a_calendar_in_the_window(web):
    (config.HOME / ".env").write_text("NVIDIA_API_KEY=keep\n")
    with TestClient(create_app()) as c:
        def do(**ask):
            return c.post("/home-data", json=ask, headers={"x-ultron-token": config.token()}).json()

        assert not do(do="disconnect calendar")["calendar"]
        out = do(do="connect calendar", link=f"  {LINK} ")
        assert out["calendar"] and out["note"] == "Connected. 4 events in the next 7 days." and not out["error"] and "private-" not in str(out)
        kept = (config.HOME / ".env").read_text()
        assert f"GOOGLE_CALENDAR_ICS={LINK}" in kept and "NVIDIA_API_KEY=keep" in kept
        assert "Physics exam" in day.calendar_events("today", 3) and checks.calendar()[0] == checks.WORKS
        assert not do(do="disconnect calendar")["calendar"] and "ICS" not in (config.HOME / ".env").read_text()
    with pytest.raises(ToolError, match="Connect my calendar"):
        day.calendar_events()
    assert checks.calendar()[0] == checks.MISSING


@pytest.mark.parametrize("link,says", [
    ("https://calendar.google.com/calendar/u/0/r", "another link"), ("hello", "doesn't look like"), ("", "doesn't look like"),
    ("https://calendar.google.com/calendar/ical/me%40gmail.com/public/basic.ics", "public address"),
])
def test_wrong_links_are_explained_and_not_kept(web, link, says):
    with pytest.raises(ToolError, match=says):
        day.connect_calendar(link)
    assert "GOOGLE_CALENDAR_ICS" not in day.os.environ


def test_a_link_that_fails_leaves_the_old_one(web):
    day.connect_calendar(LINK)
    for status, content, says in ((404, b"", "didn't accept"), (200, b"<html>Sign in</html>", "doesn't lead to a calendar")):
        web.status_code, web.content = status, content
        with pytest.raises(ToolError, match=says):
            day.connect_calendar(LINK.replace("abcdef", "ffffff"))
        assert day.os.environ["GOOGLE_CALENDAR_ICS"] == LINK
    assert checks.calendar()[0] == checks.WORKS  # still in memory
    day._cache["at"] = 0
    assert checks.calendar()[0] == checks.BROKEN


@pytest.fixture
def photo(monkeypatch):
    for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "ULTRON_VISION_MODEL", "ULTRON_ORDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ULTRON_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    desk = Desk()
    desk.picture = lambda _win: b"photo"
    desk.windows = lambda: [desk.win]
    monkeypatch.setattr(screen, "desktop", lambda: desk)
    look._picture_card("what is it")


def test_without_a_model_that_sees_the_words_are_still_read(monkeypatch, photo):
    def refused(*_a, **_k):
        raise look.httpx.ConnectError("no Ollama here")

    monkeypatch.setattr(look.httpx, "post", refused)
    monkeypatch.setattr(look, "read_picture", lambda png: "25-01 Monday Engineering Mechanics" if png == b"photo" else "")
    assert "Engineering Mechanics" in look.look_at_picture("what is it")
    look._picture_card("what is it")
    monkeypatch.setattr(look, "read_picture", lambda _png: "")
    with pytest.raises(ToolError, match="Gemini key"):
        look.look_at_picture("what is it")


def test_a_second_provider_that_sees_gets_the_picture(monkeypatch, photo):
    assert config.vision().local
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert "googleapis.com" in config.vision().base_url and config.models()[0].host == "integrate.api.nvidia.com"


@pytest.mark.parametrize("said,reads", [
    ("Ultron, take a picture of my screen and read it", True), ("take a screenshot and tell me what it says", True), ("can you see my screen", True),
    ("take a photo of my computer screen and read it", True), ("take a screenshot and send it to Rahul", False), ("take a picture of the sunset", False),
])
def test_asking_for_a_picture_to_read(said, reads):
    assert (instant.lookup(said) == ("look_at_screen", {})) is reads
