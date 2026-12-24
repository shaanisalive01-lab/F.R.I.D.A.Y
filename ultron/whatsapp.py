"""Sends a WhatsApp message through the WhatsApp app on this computer, after your yes.

It opens the chat with WhatsApp's own link, and presses Send only once it has read your exact
words in the message box, so it can't send into the wrong chat or send half a message."""

from __future__ import annotations

import logging
import re
import sys
import time
from typing import Any
from urllib.parse import quote

from ultron import screen, settings, system

log = logging.getLogger(__name__)
PATIENCE = 20  # seconds for the app to start and open the chat


def ready() -> bool:
    """Whether the app is installed and Ultron may use it."""
    now = settings.load()
    return bool(screen.AVAILABLE and now["screen"] and now["whatsapp"]) and installed()


def installed() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "whatsapp"))
        return True
    except OSError:
        return False


def same(a: str, b: str) -> bool:
    """The app may show line breaks and joined emoji a little differently."""
    plain = lambda t: re.sub(r"[\s\u200b-\u200f\u2060\ufe0f\ufeff]+", "", t)  # noqa: E731
    return bool(plain(a)) and plain(a) == plain(b)


def _window(desk: Any) -> Any:
    return next((w for w in desk.windows() if w.app.startswith("whatsapp") or
                 (w.app == "applicationframehost" and "whatsapp" in w.title.lower())), None)


def _press(desk: Any, text: str) -> str:
    """"sent", "typed" when it was pressed but still shows, or "waiting" when the box never matched."""
    until = time.monotonic() + PATIENCE
    while time.monotonic() < until:
        time.sleep(0.5)
        win = _window(desk)
        if not win or not any(same(t, text) for _, t in desk.boxes(win)):
            continue
        desk.focus(win)
        time.sleep(0.3)
        box = next((b for b, t in desk.boxes(win) if same(t, text)), None)  # still there now that it's in front?
        if not box:
            continue
        send = next((i for i in desk.items(win) if i.kind == "button" and i.enabled and re.fullmatch(r"send(?: message)?", i.name, re.I)), None)
        desk.click(send.middle if send else box.middle)
        if not send:
            desk.press("enter")
        for _ in range(10):
            time.sleep(0.4)
            if not any(same(t, text) for _, t in desk.boxes(win)):
                return "sent"
        return "typed"
    return "waiting"


def _already(text: str) -> bool:
    desk = screen.desktop()
    win = _window(desk)
    return bool(win) and any(same(t, text) for _, t in desk.boxes(win))


def send(phone: str, text: str) -> str:
    """The same words already waiting in some other chat would look just like ours: leave that to the user."""
    try:
        already = screen.THREAD.submit(_already, text).result()
    except Exception:
        already = True
    system.open_link(f"whatsapp://send?phone={phone}&text={quote(text)}")

    if already:
        return "waiting"

    def work() -> str:
        try:
            return _press(screen.desktop(), text)
        except Exception:
            log.info("Couldn't press Send in WhatsApp", exc_info=True)
            return "waiting"

    return screen.THREAD.submit(work).result()
