"""Plain things a computer should do when you say so: close windows, lock, sleep, restart, brightness, a screenshot, a real problem report."""

from __future__ import annotations

import ctypes
import logging
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from ultron import pilot, screen, settings
from ultron.system import CantDo
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
WAIT = 1.0  # makes the tests quick
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"


def _run(*cmd: str) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15, **({"creationflags": 0x08000000} if WINDOWS else {}))
    except (OSError, subprocess.SubprocessError):
        raise ToolError("This computer didn't let me do that.") from None
    if r.returncode:
        log.warning("A command of the system failed: %d", r.returncode)
        raise ToolError("This computer didn't let me do that.")
    return r.stdout.strip()


# -- windows --


def _small(desk: Any, win: Any) -> bool:
    return bool(hasattr(desk, "minimized") and desk.minimized(win))


@tool("Close whole windows, at once and without asking; an app with unsaved work still asks to save it. which is all, others (all but the one in front), other (the one behind it), minimized, "
      "or names of apps with commas between them, e.g. spotify, discord. For tabs in a browser use close_tabs.", {"which": "string"}, effect=True)
def close_windows(which: str = "all") -> str:
    from ultron.tabs import own

    if not settings.load()["screen"]:
        raise ToolError("Screen control is switched off in the tray menu.")
    which = which.strip().lower()

    def work() -> tuple[int, list[str], list[str]]:
        desk = screen.desktop()
        every = [w for w in desk.windows() if not own(desk, w)]
        if which == "all":
            wanted = every
        elif which == "others":
            wanted = [w for w in every if w.hwnd != desk.find("").hwnd]
        elif which == "other":
            wanted = [w for w in every if w.hwnd != desk.find("").hwnd and not _small(desk, w)][:1]
        elif which == "minimized":
            wanted = [w for w in every if _small(desk, w)]
        else:
            wanted = []
            for name in filter(None, re.split(r"\s*(?:,|\band\b|&)\s*", which)):
                wanted.append(desk.find(name))
        left, asked = [], []
        for w in {w.hwnd: w for w in wanted}.values():
            try:
                pilot.allowed_window(w)
                desk.close(w)
                asked.append(w)
            except CantDo:
                left.append(w.title[:40])
        for _ in range(12):  # until they are really gone
            open_ = {w.hwnd for w in desk.windows()}
            if not any(w.hwnd in open_ for w in asked):
                break
            time.sleep(0.25 * WAIT)
        still = [w.title[:40] for w in asked if w.hwnd in open_]
        return len(asked) - len(still), still, left

    closed, still, left = screen.THREAD.submit(work).result()
    if not (closed or still or left):
        raise ToolError("There's no window like that to close.")
    said = [f"Closed {closed} window{'s' * (closed != 1)}."] if closed else []
    if still:
        said.append(f"Still open, maybe asking you to save: {', '.join(still[:4])}.")
    if left:
        said.append(f"I left these alone: {', '.join(left[:4])}.")
    if not closed:
        raise ToolError(" ".join(said))
    return " ".join(said)


# -- lock, sleep, off --


@tool("Lock the computer or put it to sleep, at once. action is lock or sleep.", {"action": "string"}, effect=True)
def lock_or_sleep(action: str = "lock") -> str:
    action = action.strip().lower()
    if action not in ("lock", "sleep"):
        raise ToolError("I can lock it or put it to sleep.")
    if WINDOWS:
        done = ctypes.windll.user32.LockWorkStation() if action == "lock" else ctypes.WinDLL("powrprof").SetSuspendState(0, 0, 0)
        if not done:
            raise ToolError("Windows didn't let me do that.")
    elif MAC:
        _run("pmset", "displaysleepnow" if action == "lock" else "sleepnow")
    else:
        _run("loginctl", "lock-session") if action == "lock" else _run("systemctl", "suspend")
    return "Locked." if action == "lock" else "Good night."


def _off_card(action: str) -> dict[str, str]:
    again = "restart" in action.lower()
    return {"title": "Restart the computer?" if again else "Shut the computer down?", "body": "Save your work first: open apps are closed.", "action": "Restart" if again else "Shut down"}


@tool("Shut the computer down or restart it. action is shut down or restart.", {"action": "string"}, confirm=True, preview=_off_card)
def shut_down(action: str = "shut down") -> str:
    again = "restart" in action.lower()
    if WINDOWS:
        _run("shutdown", "/r" if again else "/s", "/t", "5")
    elif MAC:
        _run("osascript", "-e", f'tell application "System Events" to {"restart" if again else "shut down"}')
    else:
        _run("systemctl", "reboot" if again else "poweroff")
    return "Restarting in a moment." if again else "Shutting down in a moment."


# -- brightness --

_LIGHT = Path("/sys/class/backlight")


def _brightness() -> int:
    if WINDOWS:
        got = re.search(r"\d+", _run("powershell", "-NoProfile", "-Command", "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop).CurrentBrightness"))
        if got:
            return int(got[0])
    elif not MAC and (lamp := next(iter(sorted(_LIGHT.glob("*"))), None)):
        return round(100 * int((lamp / "brightness").read_text()) / int((lamp / "max_brightness").read_text()))
    raise ToolError("I can't change the brightness of this screen. That only works on the built-in screen of a laptop.")


@tool("Make the laptop's screen brighter or darker. change is a percentage such as 50, or up or down.", {"change": "string"}, effect=True)
def brightness(change: str) -> str:
    from ultron import undo

    change = change.strip().lower().rstrip("%")
    if change not in ("up", "down") and not re.fullmatch(r"\d{1,3}", change):
        raise ToolError("Say brighter, darker, or a number up to 100.")
    now = _brightness()
    new = max(5, min(100, now + 20 if change == "up" else now - 20 if change == "down" else int(change)))  # never quite dark: you couldn't see how to undo it
    _set(new)
    undo.can("the brightness is back", lambda: _set(now))
    return f"Brightness is at {new} percent."


def _set(percent: int) -> None:
    if WINDOWS:
        _run("powershell", "-NoProfile", "-Command", "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
             f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={int(percent)}}} -ErrorAction Stop")
        return
    lamp = next(iter(sorted(_LIGHT.glob("*"))))
    most = int((lamp / "max_brightness").read_text())
    _run("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", lamp.name, str(most * percent // 100))


# -- a picture of the window, and a report --


@tool("Take a screenshot of the window in front and save it as a picture on this computer. To answer a question about the screen use look_at_screen.", effect=True)
def screenshot() -> str:
    from ultron import undo

    def work() -> bytes:
        desk = screen.desktop()
        win = desk.find("")
        pilot.allowed_window(win)
        return desk.picture(win, 4000)

    if not settings.load()["screen"]:
        raise ToolError("Looking at your screen is switched off in the tray menu.")
    png = screen.THREAD.submit(work).result()
    home = next((p for p in (Path.home() / "OneDrive" / "Pictures", Path.home() / "Pictures") if p.is_dir()), Path.home())
    file = home / f"Screenshot {datetime.now():%Y-%m-%d %H.%M.%S}.png"
    file.write_bytes(png)
    undo.can("the screenshot is gone", lambda: file.unlink(missing_ok=True))
    return f"Saved in your {home.name if home != Path.home() else 'home'} folder."


@tool("Make a real problem report about Ultron itself, from what its code noted, and put it on the clipboard. Use it whenever the user wants a problem, bug or debug report about you. Never write one yourself.", effect=True)
def problem_report() -> str:
    from ultron import look, report

    look.copy_text(report.text())
    return "The real report is on your clipboard. Paste it to whoever is helping you. It holds nothing you said, and no names."
