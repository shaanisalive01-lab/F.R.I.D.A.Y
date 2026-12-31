"""Hands and eyes on a Mac, through the accessibility system that VoiceOver uses. macOS asks you once to allow it, under
System Settings, Privacy & Security, Accessibility. A picture of a window also needs Screen Recording there.

On a Mac most shortcuts use Command where Windows uses Control, so the usual names are translated here."""

from __future__ import annotations

import importlib.util
import logging
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ultron.system import CantDo

log = logging.getLogger(__name__)
ALLOW = "macOS doesn't let me use your screen yet. Open System Settings, Privacy & Security, Accessibility, switch Ultron on there, and ask me again."
ROLES = {"AXButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button", "AXPopUpButton": "dropdown", "AXComboBox": "dropdown", "AXCheckBox": "checkbox", "AXSwitch": "checkbox",
         "AXRadioButton": "option", "AXTextField": "textbox", "AXTextArea": "textbox", "AXSearchField": "textbox", "AXLink": "link", "AXMenuItem": "menu item", "AXMenuBarItem": "menu item",
         "AXStaticText": "text", "AXHeading": "text", "AXImage": "image", "AXSlider": "slider", "AXRow": "row", "AXWebArea": "document"}
WANT = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXPosition", "AXSize", "AXEnabled", "AXFocused", "AXChildren", "AXHelp"]
CODES = {"enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
         "f2": 120, "f4": 118, "f5": 96, "f11": 103, "cmd": 55, "shift": 56, "alt": 58, "ctrl": 59, "plus": 24, "minus": 27, "[": 33, "]": 30,
         **dict(zip("asdfhgzxcvbqweryt123465=97-80ouip", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 31, 32, 34, 35])),
         "l": 37, "j": 38, "k": 40, "n": 45, "m": 46}
HERE = {"ctrl+pagedown": "ctrl+tab", "ctrl+pageup": "ctrl+shift+tab", "alt+left": "cmd+[", "alt+right": "cmd+]", "f5": "cmd+r", "ctrl+home": "cmd+up", "ctrl+end": "cmd+down", "f11": "ctrl+cmd+f",
        "ctrl+y": "cmd+shift+z", "alt+f4": "cmd+w", "ctrl+tab": "ctrl+tab", "ctrl+shift+tab": "ctrl+shift+tab", "home": "cmd+left", "end": "cmd+right"}
FLAGS = {"cmd": 1 << 20, "shift": 1 << 17, "alt": 1 << 19, "ctrl": 1 << 18}
HOLD = {"right ctrl": 61, "f8": 100, "f9": 101}  # MacBooks have no right Control: there it is right Option


def possible() -> bool:
    return sys.platform == "darwin" and importlib.util.find_spec("ApplicationServices") is not None


def keys(combo: str) -> list[str]:
    """What Windows calls ctrl+c is cmd+c here."""
    return HERE.get(combo, combo.replace("ctrl", "cmd")).split("+")


class Mac:
    ESC = True

    def __init__(self) -> None:
        import AppKit
        import ApplicationServices as A
        import Quartz as Q

        self.A, self.Q, self.K = A, Q, AppKit
        self.known: dict[int, tuple[Any, int]] = {}  # a window's number -> itself, and its program
        self.before: dict[int, Any] = {}

    def _allowed(self) -> None:
        if not self.A.AXIsProcessTrustedWithOptions({self.A.kAXTrustedCheckOptionPrompt: True}):
            raise CantDo(ALLOW)

    def _get(self, element: Any, what: str) -> Any:
        wrong, value = self.A.AXUIElementCopyAttributeValue(element, what, None)
        return None if wrong else value

    def _set(self, element: Any, what: str, value: Any) -> bool:
        return not self.A.AXUIElementSetAttributeValue(element, what, value)

    # -- windows --

    def _front(self) -> int:
        """The program with the keyboard."""
        app = self._get(self.A.AXUIElementCreateSystemWide(), "AXFocusedApplication")
        return 0 if app is None else int(self.A.AXUIElementGetPid(app, None)[1])

    def _programs(self) -> list[int]:
        """The programs with a window, front to back."""
        got = self.Q.CGWindowListCopyWindowInfo(self.Q.kCGWindowListOptionOnScreenOnly | self.Q.kCGWindowListExcludeDesktopElements, self.Q.kCGNullWindowID) or []
        front = self._front()
        pids = [front] if front else []
        return list(dict.fromkeys(pids + [int(w["kCGWindowOwnerPID"]) for w in got if not w.get("kCGWindowLayer")]))

    def windows(self) -> list[Any]:
        from ultron.screen import Window

        self._allowed()
        out = []
        for pid in self._programs():
            app = self.K.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if not app or app.activationPolicy() == 2:
                continue
            name, program = str(app.localizedName() or "").lower(), self.A.AXUIElementCreateApplication(pid)
            self.A.AXUIElementSetMessagingTimeout(program, 1.5)
            front = self._get(program, "AXFocusedWindow")
            found = list(self._get(program, "AXWindows") or [])
            for w in ([front] if front is not None else []) + [x for x in found if x != front]:
                title = str(self._get(w, "AXTitle") or "") or name
                if self._get(w, "AXMinimized") or (name in ("electron", "ultron") and title == "Ultron"):
                    continue
                number = hash(w)
                self.known[number] = (w, pid)
                out.append(Window(number, title, name))
        return out

    def find(self, name: str = "") -> Any:
        from ultron.screen import best_window

        every = self.windows()
        if name.strip().lower() in ("", "this", "it", "this window", "that"):
            if not every:
                raise CantDo("There's no window open.")
            return every[0]
        if hit := best_window(every, name):
            return hit
        raise CantDo(f"I can't see a window called {name}.")

    def pid(self, win: Any) -> int:
        return self._window(win.hwnd)[1]

    def _window(self, hwnd: int) -> tuple[Any, int]:
        if hwnd not in self.known:
            raise CantDo("That window was closed.")
        return self.known[hwnd]

    def _frame(self, element: Any) -> tuple[int, int, int, int] | None:
        return self._box(self._get(element, "AXPosition"), self._get(element, "AXSize"))

    def _box(self, at: Any, size: Any) -> tuple[int, int, int, int] | None:
        try:
            _, p = self.A.AXValueGetValue(at, self.A.kAXValueCGPointType, None)
            _, s = self.A.AXValueGetValue(size, self.A.kAXValueCGSizeType, None)
            return round(p.x), round(p.y), round(p.x + s.width), round(p.y + s.height)
        except Exception:  # it has no place
            return None

    def rect(self, hwnd: int) -> tuple[int, int, int, int]:
        if not (box := self._frame(self._window(hwnd)[0])):
            raise CantDo("That window was closed.")
        return box

    def _put(self, hwnd: int, to: tuple[int, int, int, int]) -> None:
        w, pid = self._window(hwnd)
        program = self.A.AXUIElementCreateApplication(pid)
        told = self._get(program, "AXEnhancedUserInterface") is True
        if told:  # while a program describes itself that thoroughly, macOS lets its windows glide, and they end up in the wrong place
            self._set(program, "AXEnhancedUserInterface", False)
        point, size = self.Q.CGPointMake(to[0], to[1]), self.Q.CGSizeMake(to[2] - to[0], to[3] - to[1])
        for what, kind, value in (("AXSize", self.A.kAXValueCGSizeType, size), ("AXPosition", self.A.kAXValueCGPointType, point), ("AXSize", self.A.kAXValueCGSizeType, size)):
            self._set(w, what, self.A.AXValueCreate(kind, value))  # smaller first, or it doesn't fit where it goes
        for _ in range(10):
            now = self._frame(w)
            if not now or max(abs(now[0] - to[0]), abs(now[1] - to[1])) < 4:
                break
            time.sleep(0.05)
            self._set(w, "AXPosition", self.A.AXValueCreate(self.A.kAXValueCGPointType, point))
        if told:
            self._set(program, "AXEnhancedUserInterface", True)

    def _screens(self) -> list[tuple[int, int, int, int]]:
        """What is left of each screen beside the menu bar and the Dock, counted from the top like everything else here."""
        every = self.K.NSScreen.screens()
        top = every[0].frame().size.height
        out = []
        for s in every:
            f = s.visibleFrame()
            out.append((round(f.origin.x), round(top - f.origin.y - f.size.height), round(f.origin.x + f.size.width), round(top - f.origin.y)))
        return out

    def _screen(self, hwnd: int) -> tuple[int, int, int, int]:
        l, t, r, b = self.rect(hwnd)
        x, y = (l + r) // 2, (t + b) // 2
        every = self._screens()
        return next((s for s in every if s[0] <= x <= s[2] and s[1] <= y <= s[3]), every[0])

    def place(self, win: Any, where: str) -> None:
        from ultron.screen import spot

        h, w = win.hwnd, self._window(win.hwnd)[0]
        if where == "minimize":
            self._set(w, "AXMinimized", True)
            return
        if where == "restore":
            self._set(w, "AXMinimized", False)
            if h in self.before:
                self._put(h, self.before.pop(h))
        elif where == "maximize":
            self.before[h] = self.rect(h)
            self._put(h, self._screen(h))
        elif where == "other screen":
            every, here = self._screens(), self._screen(h)
            if len(every) < 2:
                raise CantDo("There's only one screen connected.")
            a, b, r = here, every[(every.index(here) + 1) % len(every)], self.rect(h)
            self._put(h, (b[0] + r[0] - a[0], b[1] + r[1] - a[1], b[0] + r[2] - a[0], b[1] + r[3] - a[1]))
        elif where != "front":
            self._put(h, spot(self._screen(h), where))
        self.focus(win)

    def pair(self, left: Any, right: Any) -> None:
        from ultron.screen import share

        share(self, self._screen(left.hwnd), left, right)

    def minimize_all(self) -> None:
        for w in self.windows():
            self._set(self._window(w.hwnd)[0], "AXMinimized", True)

    def minimized(self, win: Any) -> bool:
        return bool(self._get(self._window(win.hwnd)[0], "AXMinimized"))

    def close(self, win: Any) -> None:
        button = self._get(self._window(win.hwnd)[0], "AXCloseButton")
        if button is None or self.A.AXUIElementPerformAction(button, "AXPress"):
            raise CantDo(f"{win.title} has no close button.")

    def focus(self, win: Any) -> None:
        w, pid = self._window(win.hwnd)
        self._set(w, "AXMinimized", False)
        app = self.K.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        for _ in range(8):
            self._set(w, "AXMain", True)
            self.A.AXUIElementPerformAction(w, "AXRaise")
            if app:
                app.activateWithOptions_(2)
            self._set(self.A.AXUIElementCreateApplication(pid), "AXFrontmost", True)
            time.sleep(0.08)
            if self._front() == pid:
                return
        raise CantDo(f"macOS wouldn't let me switch to {win.title}.")

    # -- reading --

    def _walk(self, win: Any, most: int = 3000) -> list[dict[str, Any]]:
        """Everything in the window, from the outside in."""
        w, pid = self._window(win.hwnd)
        program = self.A.AXUIElementCreateApplication(pid)
        for switch in ("AXManualAccessibility", "AXEnhancedUserInterface"):  # Chrome, Electron and the like only describe a page when asked
            if self._get(program, switch) is False:
                self._set(program, switch, True)
        out, line, until = [], [w], time.monotonic() + 4
        while line and len(out) < most and time.monotonic() < until:
            e = line.pop(0)
            wrong, got = self.A.AXUIElementCopyMultipleAttributeValues(e, WANT, 0, None)
            if wrong or not got:
                continue
            d = {k: None if self._missing(v) else v for k, v in zip(WANT, got)}
            d["ref"] = e
            out.append(d)
            line += list(d["AXChildren"] or [])
        return out

    def _missing(self, value: Any) -> bool:
        try:
            return self.A.AXValueGetType(value) == self.A.kAXValueAXErrorType
        except Exception:  # an ordinary value
            return False

    def _item(self, d: dict[str, Any], long: int = 90) -> Any:
        from ultron.screen import Item

        kind = "tab" if d["AXSubrole"] == "AXTabButton" else ROLES.get(str(d["AXRole"]))
        box = self._box(d["AXPosition"], d["AXSize"])
        if not kind or not box:
            return None
        written = d["AXValue"] if kind == "text" and isinstance(d["AXValue"], str) else ""
        name = next((str(v) for v in (d["AXTitle"], d["AXDescription"], written, d["AXPlaceholderValue"], d["AXHelp"]) if v and isinstance(v, str)), "")
        return Item(0, kind, re.sub(r"\s+", " ", name).strip()[:long], box, d["AXSubrole"] == "AXSecureTextField", bool(d["AXFocused"]), d["AXEnabled"] is not False, d["ref"])

    def items(self, win: Any, texts: int = 40) -> list[Any]:
        from ultron.screen import DIRECT, MOST, TEXT_KINDS, tidy

        l, t, r, b = self.rect(win.hwnd)
        found = []
        self.unnamed: list[Any] = []  # buttons with only a picture on them: see icons.py
        for attempt in range(2):
            every = [i for d in self._walk(win) if (i := self._item(d, 90 if texts <= 40 else 500))]
            self.unnamed = [i for i in every if i.kind in DIRECT and not i.name and i.rect[2] > i.rect[0]]
            found = [i for i in every if (i.name or i.kind in TEXT_KINDS)
                     and i.rect[2] > i.rect[0] and l <= i.middle[0] <= r and t <= i.middle[1] <= b]
            if len(found) > 6 or attempt:
                break
            time.sleep(0.5)  # a browser builds this only once somebody asks for it
        return tidy(found, *((MOST, texts) if texts <= 40 else (texts, texts)))

    def read(self, win: Any, limit: int = 12000) -> str:
        from ultron.screen import join_text

        focus = self._get(self.A.AXUIElementCreateSystemWide(), "AXFocusedUIElement")
        chosen = "" if focus is None or self._get(focus, "AXSubrole") == "AXSecureTextField" else str(self._get(focus, "AXSelectedText") or "")
        lines = []
        for d in self._walk(win):
            if d["AXSubrole"] == "AXSecureTextField":
                continue
            for v in (d["AXTitle"], d["AXValue"] if d["AXRole"] in ("AXStaticText", "AXTextArea", "AXTextField", "AXHeading") else None, d["AXDescription"]):
                if isinstance(v, str) and v.strip():
                    lines.append(v.strip())
                    break
        return join_text(chosen, "\n".join(dict.fromkeys(lines)), "", limit)

    def boxes(self, win: Any) -> list[tuple[Any, str]]:
        return [(i, str(d["AXValue"] or "")) for d in self._walk(win) if d["AXSubrole"] != "AXSecureTextField" and (i := self._item(d)) and i.kind == "textbox"][:30]

    def address(self, win: Any) -> str:
        """The address of the page in a browser, as the page itself tells it."""
        for d in self._walk(win):
            if d["AXRole"] == "AXWebArea" and (url := str(self._get(d["ref"], "AXURL") or "")).startswith("http"):
                return url
        return ""

    def focused(self) -> Any:
        e = self._get(self.A.AXUIElementCreateSystemWide(), "AXFocusedUIElement")
        if e is None:
            return None
        d = {k: self._get(e, k) for k in WANT if k != "AXChildren"}
        item = self._item({**d, "ref": e})
        if item:
            item.focused = True
        return item

    def picture(self, win: Any, widest: int = 1600) -> bytes:
        l, t, r, b = self.rect(win.hwnd)
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "window.png"
            subprocess.run(["screencapture", "-x", "-R", f"{l},{t},{r - l},{b - t}", str(file)], capture_output=True, timeout=10)
            if not file.exists():
                raise CantDo("macOS doesn't let me take a picture. Switch Ultron on under System Settings, Privacy & Security, Screen Recording.")
            subprocess.run(["sips", "--resampleWidth", str(min(widest, 2 * (r - l))), str(file)], capture_output=True, timeout=10)
            return file.read_bytes()

    def busy_screen(self) -> bool:
        try:
            w = self._window(self.find("").hwnd)[0]
        except CantDo:
            return False
        return bool(self._get(w, "AXFullScreen"))

    # -- mouse and keyboard --

    def _post(self, event: Any) -> None:
        self.Q.CGEventPost(self.Q.kCGHIDEventTap, event)

    def pointer(self) -> tuple[int, int]:
        at = self.Q.CGEventGetLocation(self.Q.CGEventCreate(None))
        return round(at.x), round(at.y)

    def _mouse(self, kind: int, at: tuple[int, int], button: int = 0, count: int = 1) -> None:
        e = self.Q.CGEventCreateMouseEvent(None, kind, self.Q.CGPointMake(*at), button)
        self.Q.CGEventSetIntegerValueField(e, self.Q.kCGMouseEventClickState, count)
        self._post(e)

    def move(self, x: int, y: int) -> None:
        self._mouse(self.Q.kCGEventMouseMoved, (x, y))

    def click(self, at: tuple[int, int], double: bool = False, right: bool = False) -> None:
        self._allowed()
        self.glide(*at)
        down, up, button = (self.Q.kCGEventRightMouseDown, self.Q.kCGEventRightMouseUp, 1) if right else (self.Q.kCGEventLeftMouseDown, self.Q.kCGEventLeftMouseUp, 0)
        for n in range(2 if double else 1):
            self._mouse(down, at, button, n + 1)
            self._mouse(up, at, button, n + 1)
            time.sleep(0.05)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self._allowed()
        self.glide(*start)
        self._mouse(self.Q.kCGEventLeftMouseDown, start)
        try:
            time.sleep(0.15)
            for i in range(1, 31):
                self._mouse(self.Q.kCGEventLeftMouseDragged, (round(start[0] + (end[0] - start[0]) * i / 30), round(start[1] + (end[1] - start[1]) * i / 30)))
                time.sleep(0.015)
            time.sleep(0.2)
        finally:  # never leave the button held down
            self._mouse(self.Q.kCGEventLeftMouseUp, end)

    def scroll(self, at: tuple[int, int], down: bool, notches: int = 5) -> None:
        self._allowed()
        self.glide(*at, seconds=0.1)
        self._post(self.Q.CGEventCreateScrollWheelEvent(None, self.Q.kCGScrollEventUnitLine, 1, -3 * notches if down else 3 * notches))

    def press(self, combo: str) -> None:
        self._allowed()
        names = keys(combo)
        if any(k not in CODES for k in names):
            raise CantDo(f"I can't press {combo} on a Mac.")
        flags = sum(FLAGS[k] for k in names if k in FLAGS)
        for up in (False, True):
            e = self.Q.CGEventCreateKeyboardEvent(None, CODES[names[-1]], not up)
            self.Q.CGEventSetFlags(e, flags)
            self._post(e)
            time.sleep(0.01)

    def type(self, text: str) -> None:
        """New lines are Shift+Enter: in a chat, plain Enter would send."""
        self._allowed()
        for n, line in enumerate(text.split("\n")):
            if n:
                self.press("shift+enter")
            for i in range(0, len(line), 16):
                part = line[i:i + 16]
                for down in (True, False):
                    e = self.Q.CGEventCreateKeyboardEvent(None, 0, down)
                    self.Q.CGEventSetFlags(e, 0)
                    self.Q.CGEventKeyboardSetUnicodeString(e, len(part.encode("utf-16-le")) // 2, part)
                    self._post(e)
                time.sleep(0.012)

    def use(self, item: Any) -> bool:
        return not self.A.AXUIElementPerformAction(item.ref, "AXPress")

    def _down(self, code: int) -> bool:
        return bool(self.Q.CGEventSourceKeyState(self.Q.kCGEventSourceStateHIDSystemState, code))

    def esc_down(self) -> bool:
        return self._down(CODES["esc"])

    def held(self, key: str) -> bool:
        return self._down(HOLD[key])

    def other_keys(self, key: str) -> bool:
        return any(self._down(c) for c in range(128) if c != HOLD[key]) or any(self.Q.CGEventSourceButtonState(self.Q.kCGEventSourceStateHIDSystemState, b) for b in (0, 1))

    def idle(self) -> float:
        return float(self.Q.CGEventSourceSecondsSinceLastEventType(self.Q.kCGEventSourceStateHIDSystemState, 0xFFFFFFFF))


def words(png: bytes) -> list[list[tuple[str, float, float, float, float]]]:
    """The lines in a picture, by the reader that is part of macOS."""
    import Vision
    from Foundation import NSData

    wide, high = struct.unpack(">II", png[16:24])
    ask = Vision.VNRecognizeTextRequest.alloc().init()
    Vision.VNImageRequestHandler.alloc().initWithData_options_(NSData.dataWithBytes_length_(png, len(png)), None).performRequests_error_([ask], None)
    out = []
    for seen in ask.results() or []:
        best, box = seen.topCandidates_(1), seen.boundingBox()
        if best:
            out.append([(str(best[0].string()), box.origin.x * wide, (1 - box.origin.y - box.size.height) * high, box.size.width * wide, box.size.height * high)])
    return sorted(out, key=lambda line: (line[0][2] // 12, line[0][1]))


SONG = '''tell application "%s"
if player state is stopped then return ""
set t to current track
return (name of t) & linefeed & (artist of t) & linefeed & (player state as text) & linefeed & (player position as text) & linefeed & (duration of t as text)%s
end tell'''


class Music:
    """The song in Spotify or Music. macOS keeps what other apps play to itself."""

    async def now(self) -> dict[str, Any] | None:
        import asyncio

        return await asyncio.to_thread(self._now)

    def _now(self) -> dict[str, Any] | None:
        import psutil

        open_ = {p.info["name"] for p in psutil.process_iter(["name"])}
        for app in ("Spotify", "Music"):
            if app not in open_:
                continue
            said = subprocess.run(["osascript", "-e", SONG % (app, " & linefeed & (artwork url of t)" if app == "Spotify" else "")], capture_output=True, text=True, timeout=4).stdout
            if song := parse(said, app):
                return song
        return None


def parse(said: str, app: str) -> dict[str, Any] | None:
    rows = said.strip("\n").split("\n")
    if len(rows) < 5 or not rows[0]:
        return None
    number = lambda t: float(t.strip().replace(",", ".") or 0)  # noqa: E731  # it writes numbers the way your country does
    try:
        at, length = number(rows[3]), number(rows[4])
    except ValueError:
        at = length = 0.0
    return {"title": rows[0][:120], "artist": rows[1][:120], "art": rows[5] if len(rows) > 5 and rows[5].startswith("https://i.scdn.co/") else "", "playing": rows[2] == "playing", "position": at,
            "length": length / 1000 if app == "Spotify" else length}
