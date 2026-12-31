"""Everything Ultron can do. Add a tool by writing a function with @tool above it.

Three flags keep the model in check, and plain code enforces them:
  effect     it changes something (opens, saves, sends)
  confirm    it always waits for your yes; `preview` builds the card you see
  untrusted  its result was written by strangers. For the rest of that request,
             every tool with an effect needs your yes too.
"""

from __future__ import annotations

import os
import re
import smtplib
import sys
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from ultron import screen, store, system, whatsapp


class ToolError(Exception):
    """A problem worth telling the user about, in plain words."""


PROBLEMS = (ToolError, system.CantDo)


@dataclass
class Tool:
    name: str
    about: str
    params: dict[str, str]  # name -> JSON type; a trailing "?" means optional
    fn: Callable[..., str]
    effect: bool = False
    confirm: bool = False
    untrusted: bool = False
    preview: Callable[..., dict[str, str]] | None = None
    raw: dict[str, Any] | None = None  # a full JSON schema, for what `params` can't say
    app: str = ""  # the connected app it belongs to
    when: str = ""  # rarely needed: only shown to the model when the request matches this
    required: list[str] = field(init=False)
    same: dict[str, dict[str, set[str]]] = field(default_factory=dict)  # other words an AI uses for a choice

    def __post_init__(self) -> None:
        if self.raw:
            self.required = [k for k in self.raw.get("required") or [] if isinstance(k, str)]
            return
        self.required = [k for k, t in self.params.items() if not t.endswith("?")]

    def schema(self) -> dict[str, Any]:
        props = {k: {"type": t.rstrip("?")} for k, t in self.params.items()}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.about,
                "parameters": self.raw or {"type": "object", "properties": props, "required": self.required},
            },
        }

    def tidy(self, args: Any) -> Any:
        """Other words for the same choice: "split screen" for "side by side"."""
        if not isinstance(args, dict):
            return args
        out = dict(args)
        strange = [k for k in out if k not in self.params]
        if not self.raw and len(self.required) == 1 and self.required[0] not in out and len(out) == 1 and strange:
            out = {self.required[0]: out[strange[0]]}  # {"name": "chrome"} for the only thing it needs, which is called app
        for k, others in self.same.items():
            if isinstance(v := out.get(k), str):
                plain = re.sub(r"[\s_-]+", " ", v.strip().lower())
                out[k] = next((right for right, words in others.items() if plain in words), v)
        return out

    def check(self, args: Any) -> dict[str, Any]:
        """Known arguments only, all required ones present, each of a sane type."""
        if not isinstance(args, dict):
            raise ToolError(f"{self.name} got arguments it can't read.")
        args = self.tidy(args)
        if self.raw:
            known = self.raw.get("properties") or {}
            args = {k: v for k, v in args.items() if v is not None and (k in known or self.raw.get("additionalProperties"))}
            if missing := [k for k in self.required if k not in args]:
                raise ToolError(f"{self.name} needs: {', '.join(missing)}.")
            return args
        clean = {k: v for k, v in args.items() if k in self.params and v not in (None, "")}
        missing = [k for k in self.required if k not in clean]
        if missing:
            raise ToolError(f"{self.name} needs: {', '.join(missing)}.")
        for k, v in clean.items():
            if self.params[k].startswith("number"):
                try:
                    clean[k] = float(v)
                except (TypeError, ValueError):
                    raise ToolError(f"{k} must be a number.") from None
            else:
                clean[k] = str(v)
        return clean

    def card(self, args: dict[str, Any]) -> dict[str, str]:
        if self.preview:
            return self.preview(**args)
        return {"title": self.name.replace("_", " ").capitalize() + "?", "body": ", ".join(map(str, args.values())), "action": "Yes"}


TOOLS: dict[str, Tool] = {}


def tool(about: str, params: dict[str, str] | None = None, **flags: Any):
    def wrap(fn: Callable[..., str]) -> Callable[..., str]:
        TOOLS[fn.__name__] = Tool(fn.__name__, about, params or {}, fn, **flags)
        return fn

    return wrap


# -- memory -------------------------------------------------------------------


@tool("Save a fact the user explicitly asked you to remember.", {"fact": "string"}, effect=True)
def remember(fact: str) -> str:
    from ultron import memory, undo

    if memory.add(fact):
        text = store.query("SELECT text FROM facts ORDER BY id DESC LIMIT 1")[0]["text"]
        undo.can("I no longer remember that", lambda: store.run("DELETE FROM facts WHERE text=?", text))
    return "I'll remember that."


@tool("Forget remembered facts containing these words.", {"words": "string"}, effect=True)
def forget(words: str) -> str:
    from ultron import undo

    gone = store.query("SELECT text, learned FROM facts WHERE instr(lower(text), lower(?))", words.strip())
    n = store.run("DELETE FROM facts WHERE instr(lower(text), lower(?))", words.strip())
    if gone:
        store.drop_backups()
        undo.can("I know that again", lambda: [store.run("INSERT OR IGNORE INTO facts (text, learned) VALUES (?,?)", g["text"], g["learned"]) for g in gone])
    return f"Forgot {n} thing{'s' * (n != 1)}." if n else "I had nothing saved about that."


# -- time ---------------------------------------------------------------------


@tool(
    "Set a reminder. Give in_minutes, or at as local 'YYYY-MM-DD HH:MM'. every is hour, day, weekday (Monday to Friday) or week, only when it must repeat.",
    {"text": "string", "in_minutes": "number?", "at": "string?", "every": "string?"},
    effect=True,
)
def set_reminder(text: str, in_minutes: float | None = None, at: str | None = None, every: str = "") -> str:
    every = every.strip().lower()
    if every and every not in store.EVERY:
        raise ToolError("It can repeat every hour, day, weekday or week.")
    if in_minutes is not None:
        due = time.time() + in_minutes * 60
    elif at:
        try:
            due = datetime.fromisoformat(at).timestamp()
        except ValueError:
            raise ToolError("I didn't understand that time.") from None
    else:
        raise ToolError("When should I remind you?")
    if every:
        due = store.next_time(due, every)
    if due <= time.time():
        raise ToolError("That time has already passed.")
    _undo_reminder(store.add_reminder(text, due, every=every), "the reminder is gone")
    return f"I'll remind you {f'every {every}, starting ' if every else ''}{spoken_time(due)}: {text}"


def _undo_reminder(number: int, what: str) -> None:
    from ultron import undo

    undo.can(what, lambda: store.run("UPDATE reminders SET done=1 WHERE id=?", number))


@tool("Start a countdown timer.", {"minutes": "number", "label": "string?"}, effect=True)
def set_timer(minutes: float, label: str = "Timer") -> str:
    if not 0 < minutes <= 24 * 60:
        raise ToolError("A timer can run from a second to a day.")
    _undo_reminder(store.add_reminder(label, time.time() + minutes * 60, "timer"), "the timer is stopped")
    amount, unit = (round(minutes * 60), "second") if minutes < 1 else (round(minutes, 1), "minute")
    return f"Timer set for {amount:g} {unit}{'s' * (amount != 1)}."


@tool("List upcoming reminders and timers.")
def list_reminders() -> str:
    rows = store.query("SELECT * FROM reminders WHERE done=0 ORDER BY due")
    return "; ".join(f"{r['text']} {spoken_time(r['due'])}{f', every ' + r['every'] if r['every'] else ''}" for r in rows) or "Nothing coming up."


@tool("Cancel reminders or timers containing these words.", {"words": "string"}, effect=True)
def cancel_reminder(words: str) -> str:
    from ultron import undo

    gone = store.query("SELECT id FROM reminders WHERE done=0 AND instr(lower(text), lower(?))", words.strip())
    n = store.run("UPDATE reminders SET done=1 WHERE done=0 AND instr(lower(text), lower(?))", words.strip())
    if gone:
        undo.can("it's back on", lambda: [store.run("UPDATE reminders SET done=0 WHERE id=? AND due>?", g["id"], time.time()) for g in gone])
    return f"Cancelled {n}." if n else "I couldn't find that reminder."


def spoken_time(ts: float) -> str:
    then, now = datetime.fromtimestamp(ts), datetime.now()
    days = (then.date() - now.date()).days
    day = "" if days == 0 else "tomorrow " if days == 1 else f"on {then:%A %d %B} "
    return f"{day}at {then.strftime('%I:%M %p').lstrip('0')}"


# -- people -------------------------------------------------------------------


def _person(name: str, needs: str) -> dict[str, Any]:
    found = store.find_contacts(name)
    if not found:
        raise ToolError(f"I don't have {name} in your contacts. What's their {needs}?")
    if len(found) > 1:
        raise ToolError(f"Which one: {', '.join(c['name'] for c in found)}?")
    if not found[0][needs]:
        raise ToolError(f"I don't have {found[0]['name']}'s {needs} yet. What is it?")
    return found[0]


def _message_card(to: str, text: str) -> dict[str, str]:
    c = _person(to, "phone")
    return {"title": f"WhatsApp to {c['name']}", "body": text, "action": "Send" if whatsapp.ready() else "Open chat", "edit": "text"}


def _email_card(to: str, subject: str, text: str) -> dict[str, str]:
    c = _person(to, "email")
    return {"title": f"Email {c['name']}: {subject}", "body": text, "action": "Send", "edit": "text"}


@tool(
    "Save or update a contact. phone must include the country code.",
    {"name": "string", "phone": "string?", "email": "string?"},
    effect=True,
    confirm=True,
    preview=lambda name, phone="", email="": {
        "title": f"Save {name}?", "body": " · ".join(filter(None, [phone, email])), "action": "Save"},
)
def save_contact(name: str, phone: str = "", email: str = "") -> str:
    digits = re.sub(r"\D", "", phone)
    if phone and not (phone.strip().startswith("+") and 8 <= len(digits) <= 15):
        raise ToolError("I need the number with its country code, like +91 98765 43210.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ToolError("That email address doesn't look right.")
    if not digits and not email:
        raise ToolError(f"What's {name}'s number or email?")
    store.run("INSERT OR IGNORE INTO contacts (name) VALUES (?)", name.strip())
    store.run(
        "UPDATE contacts SET phone=COALESCE(NULLIF(?,''),phone), email=COALESCE(NULLIF(?,''),email) WHERE name=?",
        digits, email, name.strip(),
    )
    return f"Saved {name}."


@tool(
    "Message someone in the user's contacts on WhatsApp. Write text in the user's own voice.",
    {"to": "string", "text": "string"},
    effect=True, confirm=True, preview=_message_card,
)
def send_message(to: str, text: str) -> str:
    c = _person(to, "phone")
    if whatsapp.ready():
        how = whatsapp.send(c["phone"], text)
        if how == "sent":
            return f"Sent to {c['name']} on WhatsApp."
        if how == "typed":
            return f"I pressed send for {c['name']}, but your message still shows in the box. Check WhatsApp."
        return f"The chat with {c['name']} is open, but I couldn't press send. Check the message and press it yourself."
    # WhatsApp's own click-to-chat link: no unofficial client, so no risk to the account.
    webbrowser.open(f"https://wa.me/{c['phone']}?text={quote(text)}")
    return f"The chat with {c['name']} is open with your message ready. Press send."


@tool(
    "Email someone in the user's contacts.",
    {"to": "string", "subject": "string", "text": "string"},
    effect=True, confirm=True, preview=_email_card,
)
def send_email(to: str, subject: str, text: str) -> str:
    c = _person(to, "email")
    user, password = os.environ.get("GMAIL_ADDRESS"), os.environ.get("GMAIL_APP_PASSWORD")
    if not user or not password:
        raise ToolError("Email isn't set up. Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD to ~/.ultron/.env.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, c["email"], subject.replace("\n", " ")
    msg.set_content(text)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as s:
        s.login(user, password)
        s.send_message(msg)
    return f"Email sent to {c['name']}."


# -- the world ----------------------------------------------------------------


@tool("Current weather and today's rain chance for a city.", {"city": "string"})
def get_weather(city: str) -> str:
    with httpx.Client(timeout=10) as http:
        geo = http.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1})
        geo.raise_for_status()
        if not geo.json().get("results"):
            raise ToolError(f"I couldn't find {city}.")
        place = geo.json()["results"][0]
        r = http.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 1,
                "current": "temperature_2m,apparent_temperature",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            },
        )
        r.raise_for_status()
    now, day = r.json()["current"], r.json()["daily"]
    return (
        f"{place['name']}: {now['temperature_2m']:.0f}°C, feels like {now['apparent_temperature']:.0f}. "
        f"Today {day['temperature_2m_min'][0]:.0f} to {day['temperature_2m_max'][0]:.0f}, "
        f"{day['precipitation_probability_max'][0]}% chance of rain."
    )


@tool("Search the web for current facts.", {"query": "string"}, untrusted=True)
def web_search(query: str) -> str:
    from ddgs import DDGS

    hits = DDGS(timeout=10).text(query, max_results=5)
    return "\n".join(f"{h['title']}: {h['body']} ({h['href']})" for h in hits) or "No results."


@tool("Open a web page in the user's browser.", {"url": "string"}, effect=True)
def open_website(url: str) -> str:
    url = url if "://" in url else f"https://{url}"
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        raise ToolError("I can only open web addresses.")
    webbrowser.open(url)
    return f"Opening {urlsplit(url).hostname}."


@tool("Open an app installed on this computer.", {"name": "string"}, effect=True)
def open_app(name: str) -> str:
    return system.open_app(name)


@tool("Control sound: play_pause, next, previous, mute, volume_up or volume_down.", {"action": "string"}, effect=True,
      same={"action": {"play_pause": {"play", "pause", "resume", "stop", "play pause", "toggle", "playpause", "unpause"}, "next": {"skip", "next track", "next song"}, "previous": {"back", "previous track", "previous song", "last"},
                       "mute": {"unmute", "silence", "mute toggle"}, "volume_up": {"volume up", "louder", "up"}, "volume_down": {"volume down", "quieter", "down"}}})
def media(action: str) -> str:
    return system.media(action)


@tool("Set the sound to a level. percent is 0 to 100.", {"percent": "number"}, effect=True)
def set_volume(percent: float) -> str:
    from ultron import undo

    before = system.volume_now()
    said = system.volume(int(min(100, max(0, percent))))
    if before is not None:
        undo.can(f"the volume is back at {before}", lambda: system.volume(before))
    return said


@tool("Switch Windows between dark and light. look is dark or light.", {"look": "string"}, effect=True)
def set_theme(look: str) -> str:
    look = look.strip().lower()
    if look not in ("dark", "light"):
        raise ToolError("It can be dark or light.")
    from ultron import undo

    said = system.theme(look == "dark")
    undo.can("the look is back", lambda: system.theme(look != "dark"))
    return said


# -- windows on the screen ------------------------------------------------------


@tool(
    "Move, resize, minimize or bring up a window. place: left, right, top, bottom, a corner like 'top left', center, "
    "left third, middle third, right third, maximize, minimize, restore, front, other screen, or side by side, also for 'split screen' (app goes left, other_app right; they are opened if needed). "
    "app is empty for the window in front, or 'everything' to minimize all.",
    {"place": "string", "app": "string?", "other_app": "string?"}, effect=True,
    same={"place": {"side by side": {"split screen", "split", "splitscreen", "side by side", "half", "half each", "both halves"}, "minimize": {"hide", "minimise", "minimized", "down", "hidden"},
                    "maximize": {"maximise", "full screen", "fullscreen", "bigger", "maximized"}, "left": {"left half", "left side"}, "right": {"right half", "right side", "other side"}, "front": {"bring up", "bring to front", "focus", "switch"}}},
)
def arrange_window(place: str, app: str = "", other_app: str = "") -> str:
    if place.strip().lower() == "side by side":
        return _side_by_side(app, other_app)
    return screen.THREAD.submit(_arrange, place.strip().lower(), app, other_app).result()


def _side_by_side(app: str, other_app: str) -> str:
    """Two windows, half the screen each. One that isn't open yet is opened first."""
    from ultron import undo

    names, until = [app, other_app], 0.0
    while True:
        desk = screen.THREAD.submit(screen.desktop).result()
        found = screen.THREAD.submit(screen.two, desk, *names).result()
        if all(found):
            break
        if not until:
            until = time.monotonic() + 15
            for i, (name, win) in enumerate(zip(names, found)):
                if win:
                    continue
                if not name:
                    raise ToolError("There's no second window open to put beside it.")
                try:
                    opened = system.open_app(name)
                except system.CantDo as exc:
                    raise ToolError(f"{exc} If it's a tab in your browser, drag the tab out into its own window first.") from None
                names[i] = opened.removeprefix("Opening ").rstrip(".") if opened.startswith("Opening ") else name
        elif time.monotonic() > until:
            raise ToolError(f"I opened {names[0 if not found[0] else 1]}, but its window didn't show up in time. Ask me again in a moment.")
        time.sleep(0.4)
    win, other = found

    def work() -> list[tuple[Any, Any]]:
        were = [(w, _where(desk, w)) for w in (other, win)]
        desk.pair(win, other)
        return were

    were = screen.THREAD.submit(work).result()
    undo.can("the windows are back", lambda: screen.THREAD.submit(lambda: [desk._put(w.hwnd, r) for w, r in were if r]).result())
    return "Side by side."


def _arrange(place: str, app: str, _other: str) -> str:
    from ultron import undo

    desk = screen.desktop()

    def back(*moves: Callable[[], object]) -> None:
        undo.can("the windows are back", lambda: screen.THREAD.submit(lambda: [m() for m in moves]).result())

    if app.lower() in ("everything", "all", "all windows"):
        shown = list(reversed(desk.windows()))
        desk.minimize_all()
        back(*(lambda w=w: desk.place(w, "restore") for w in shown))
        return "Everything's minimized."
    win = desk.find(app)
    if place not in screen.PLACES and place not in screen.STATES:
        raise ToolError(f"I don't know how to put a window {place}.")
    was = _where(desk, win)
    desk.place(win, place)
    if place in ("minimize", "maximize"):
        back(lambda: desk.place(win, "restore"))
    elif was and place not in ("front", "restore"):
        back(lambda: desk._put(win.hwnd, was))
    return "Done."


def _where(desk: Any, win: Any) -> Any:
    try:
        return desk.rect(win.hwnd)
    except Exception:  # a desktop that doesn't tell
        return None


@tool("Close an app's window.", {"app": "string"}, effect=True, confirm=True,
      preview=lambda app: {"title": f"Close {app}?", "body": "It may ask you to save first.", "action": "Close"})
def close_app(app: str) -> str:
    if sys.platform == "darwin":
        return system.quit_app(app)

    def work() -> str:
        desk = screen.desktop()
        win = desk.find(app)
        desk.close(win)
        return f"Closing {app}."

    return screen.THREAD.submit(work).result()


@tool(
    "Use the mouse and keyboard in apps and websites for the user: click, type, drag files, fill in forms, change settings. "
    "Give the whole task in one sentence with every detail. Only when they ask for something to be done on their screen.",
    {"task": "string"}, effect=True, untrusted=True,  # what it reads on the screen came from anyone
)
def control_screen(task: str) -> str:
    raise ToolError("Screen control runs through the brain.")  # see Brain._drive
