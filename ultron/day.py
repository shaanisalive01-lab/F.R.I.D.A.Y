"""Your day: Google Calendar, Gmail and the morning brief."""

from __future__ import annotations

import email
import email.policy
import html
import imaplib
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parseaddr
from typing import Any
from urllib.parse import quote

import httpx

from ultron import store
from ultron.tools import ToolError, get_weather, spoken_time, tool, webbrowser

_cache: dict[str, Any] = {"at": 0.0, "url": "", "calendar": None}
_lock = threading.Lock()


def _calendar() -> Any:
    from icalendar import Calendar

    url = os.environ.get("GOOGLE_CALENDAR_ICS", "").strip()
    if not url:
        raise ToolError("Your calendar isn't connected. Add GOOGLE_CALENDAR_ICS to the .env file; the README shows where to find it.")
    with _lock:
        if _cache["url"] != url or time.time() - _cache["at"] > 300:
            r = httpx.get(url, timeout=20, follow_redirects=True)
            if r.status_code != 200:
                raise ToolError("Google didn't accept the calendar link. Copy the secret iCal address again.")
            _cache.update(at=time.time(), url=url, calendar=Calendar.from_ical(r.content))
        return _cache["calendar"]


def _day(text: str) -> date:
    today, text = date.today(), text.strip().lower()
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if text in ("", "today", "tonight"):
        return today
    if text == "tomorrow":
        return today + timedelta(1)
    if text.removeprefix("next ") in names:
        return today + timedelta((names.index(text.removeprefix("next ")) - today.weekday() - 1) % 7 + 1)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolError(f"I didn't understand the day {text}.") from None


@tool("The user's Google Calendar. day is today, tomorrow, a weekday or YYYY-MM-DD; days is how many to cover.",
      {"day": "string?", "days": "number?"}, untrusted=True)
def calendar_events(day: str = "today", days: float = 1) -> str:
    import recurring_ical_events

    first = _day(day)
    start = datetime.combine(first, datetime.min.time()).astimezone()
    end = datetime.combine(first + timedelta(int(min(max(days, 1), 31))), datetime.min.time()).astimezone()
    found = []
    for e in recurring_ical_events.of(_calendar()).between(start, end):
        if str(e.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s = e["DTSTART"].dt
        whole_day = not isinstance(s, datetime)
        local = datetime.combine(s, datetime.min.time()).astimezone() if whole_day else s.astimezone()
        when = f"{local:%A %d %B}" + ("" if whole_day else f" at {local.strftime('%I:%M %p').lstrip('0')}")
        place = f" ({e['LOCATION']})" if e.get("LOCATION") else ""
        found.append((local, f"{when}: {e.get('SUMMARY', 'Busy')}{place}"))
    return "\n".join(t for _, t in sorted(found, key=lambda f: f[0])[:30]) or f"Nothing on the calendar for {day}."


@tool("Add an event to Google Calendar. start is local 'YYYY-MM-DD HH:MM'. It opens filled in; the user presses Save.",
      {"title": "string", "start": "string", "minutes": "number?"}, effect=True)
def add_calendar_event(title: str, start: str, minutes: float = 60) -> str:
    try:
        begin = datetime.fromisoformat(start)
    except ValueError:
        raise ToolError("I need a date and time for that.") from None
    end = begin + timedelta(minutes=minutes)
    webbrowser.open("https://calendar.google.com/calendar/render?action=TEMPLATE"
                    f"&text={quote(title)}&dates={begin:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}")
    return f"{title} {spoken_time(begin.timestamp())} is ready in Google Calendar. Press Save there."


def _snippet(msg: Any) -> str:
    part = msg.get_body(("plain", "html"))
    try:
        text = part.get_content() if part else ""
    except (LookupError, UnicodeError):
        return ""
    if part and part.get_content_type() == "text/html":
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script).*?</\1>", "", text)))
    return re.sub(r"\s+", " ", text).strip()[:300]


@tool("Read the newest unread Gmail messages. sender (optional) filters by name or address.", {"sender": "string?", "count": "number?"}, untrusted=True)
def check_email(sender: str = "", count: float = 5) -> str:
    user, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not password:
        raise ToolError("Email isn't set up. Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD to the .env file.")
    sender = re.sub(r'[^\w@.+ -]', "", sender, flags=re.ASCII)
    try:
        with imaplib.IMAP4_SSL("imap.gmail.com", timeout=20) as box:
            box.login(user, password.replace(" ", ""))
            box.select("INBOX", readonly=True)  # reading here never marks anything as read
            _, data = box.search(None, *(["UNSEEN", "FROM", f'"{sender}"'] if sender else ["UNSEEN"]))
            ids = data[0].split()
            out = []
            for i in reversed(ids[-int(min(max(count, 1), 10)):]):
                _, got = box.fetch(i, "(BODY.PEEK[]<0.60000>)")
                msg = email.message_from_bytes(got[0][1], policy=email.policy.default)
                name, address = parseaddr(str(msg.get("From", "")))
                out.append(f"From {name or address}: {msg.get('Subject', '(no subject)')}. {_snippet(msg)}")
    except imaplib.IMAP4.error:
        raise ToolError("Gmail didn't accept the login. Check the address and the app password.") from None
    whose = f" from {sender}" if sender else ""
    return f"{len(ids)} unread{whose}. Newest first:\n" + "\n".join(out) if out else f"No unread mail{whose}."


def _news() -> str:
    from ddgs import DDGS

    return "; ".join(n["title"] for n in DDGS(timeout=10).news(os.environ.get("ULTRON_NEWS", "top news today"), max_results=4))


@tool("Everything for a morning brief: weather, calendar, unread mail, reminders and news.", {}, untrusted=True)
def morning_brief() -> str:
    midnight = datetime.combine(date.today() + timedelta(1), datetime.min.time()).timestamp()
    city = os.environ.get("ULTRON_CITY", "")
    parts = {
        "Weather": (lambda: get_weather(city)) if city else None,
        "Calendar": lambda: calendar_events("today"),
        "Mail": lambda: check_email("", 3),
        "Reminders": lambda: "; ".join(f"{r['text']} {spoken_time(r['due'])}" for r in store.query(
            "SELECT * FROM reminders WHERE done=0 AND kind='reminder' AND due<? ORDER BY due", midnight)) or "none",
        "News": _news,
    }
    with ThreadPoolExecutor(5) as pool:
        jobs = {k: pool.submit(fn) for k, fn in parts.items() if fn}
        out = []
        for name, job in jobs.items():
            try:
                out.append(f"{name}: {job.result()}")
            except ToolError as exc:
                out.append(f"{name}: not available ({exc})")
            except Exception:
                out.append(f"{name}: couldn't be reached")
    return "\n".join(out)
