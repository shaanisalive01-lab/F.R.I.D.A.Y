"""Hands and eyes on the Windows desktop: move windows, read what is on them, use the mouse
and keyboard. This file only knows *how*; what is allowed is decided in pilot.py.

Controls are read by name through UI Automation, the system screen readers use. A picture is
only taken by `picture`, for look_at_picture, which waits for your yes.
"""

from __future__ import annotations

import ctypes
import difflib
import logging
import math
import re
import struct
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from ultron import linux, mac
from ultron.system import CALLED, CantDo, likeness

log = logging.getLogger(__name__)
WINDOWS = sys.platform == "win32"
AVAILABLE = WINDOWS or linux.possible() or mac.possible()
# Windows' accessibility objects belong to the thread that made them: use one, always.
THREAD = ThreadPoolExecutor(max_workers=1, thread_name_prefix="screen")

Rect = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass
class Window:
    hwnd: int
    title: str
    app: str  # program name without .exe, lower case


@dataclass
class Item:
    id: int
    kind: str
    name: str
    rect: Rect
    password: bool = False
    focused: bool = False
    enabled: bool = True
    ref: Any = field(default=None, repr=False, compare=False)  # the thing itself, to press it without the mouse

    @property
    def middle(self) -> tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2


KINDS = {
    50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "textbox", 50005: "link", 50007: "item",
    50011: "menu item", 50013: "option", 50015: "slider", 50019: "tab", 50024: "tree item", 50029: "row",
    50030: "document", 50031: "button", 50035: "column header", 50020: "text", 50006: "image"}
MOST = 130  # things in one look: more only confuses the AI
TEXT_KINDS = {"textbox", "document", "dropdown"}
SEEN = "seen text"  # read from a picture of the window, because the app doesn't describe it

# How people say it -> the program's own name
ON_WINDOWS = {
    "edge": "msedge", "vs code": "code", "vscode": "code", "visual studio code": "code", "word": "winword",
    "powerpoint": "powerpnt", "file explorer": "explorer", "files": "explorer", "folder": "explorer",
    "terminal": "windowsterminal", "command prompt": "cmd", "teams": "ms-teams", "calculator": "calculatorapp",
}

ALIASES = ON_WINDOWS if WINDOWS else {
    **dict.fromkeys(("vs code", "vscode", "visual studio code"), "code"), "files": "nautilus", "file explorer": "nautilus", "edge": "microsoft-edge"}

PLACES = {
    "left": (0, 0, .5, 1), "right": (.5, 0, 1, 1), "top": (0, 0, 1, .5), "bottom": (0, .5, 1, 1),
    "top left": (0, 0, .5, .5), "top right": (.5, 0, 1, .5), "bottom left": (0, .5, .5, 1), "bottom right": (.5, .5, 1, 1),
    "center": (.15, .1, .85, .9), "left third": (0, 0, 1 / 3, 1), "middle third": (1 / 3, 0, 2 / 3, 1), "right third": (2 / 3, 0, 1, 1),
}
STATES = ("maximize", "minimize", "restore", "other screen", "front")


def spot(area: Rect, place: str) -> Rect:
    """Where a window goes for a place like 'left' in this part of the screen."""
    l, t, r, b = area
    x1, y1, x2, y2 = PLACES[place]
    return round(l + (r - l) * x1), round(t + (b - t) * y1), round(l + (r - l) * x2), round(t + (b - t) * y2)


def best_window(windows: list[Window], name: str) -> Window | None:
    """The window people mean by a name. Windows come front to back, so ties go to the front."""
    want = re.sub(r"^(?:the|my) | (?:window|app|browser|tab)$", "", name.strip().lower())
    for heard in dict.fromkeys((want, CALLED.get(want, want))):  # what was said, then what that often means: "cloud" for Claude
        top = max(windows, key=lambda w: fits(w, heard), default=None)
        if top and fits(top, heard) >= 0.65:
            return top
    return None


def fits(w: Window, want: str) -> float:
    """How well a window goes with a name: its program first, then its title."""
    want = want.strip().lower()
    if ALIASES.get(want, want) == w.app:
        return 1.0
    if re.search(rf"(?<!\w){re.escape(want)}(?!\w)", w.title.lower()):
        return 0.9
    if len(want) > 3 and (want in w.app or want.replace(" ", "") in w.app):
        return 0.8
    return difflib.SequenceMatcher(None, want, w.app).ratio() * 0.8


def two(desk: Any, one: str, other: str) -> tuple[Window | None, Window | None]:
    """The two windows people mean, never the same one twice. A browser with a page about Claude isn't Claude when both are asked for."""
    every = desk.windows()

    def look(name: str, taken: Window | None = None) -> Window | None:
        left = [w for w in every if not taken or w.hwnd != taken.hwnd]
        if name.strip().lower() not in ("", "this", "it", "this window"):
            return best_window(left, name)
        front = desk.find("") if every else None
        return next((w for w in left if front and w.hwnd == front.hwnd), left[0] if left else None)

    a, b = look(one), look(other)
    if a and b and a.hwnd == b.hwnd:
        if one.strip() == "" or (other.strip() and fits(b, other) > fits(a, one)):
            a = look(one, b)
        else:
            b = look(other, a)
    return a, b


def share(desk: Any, area: Rect, left: Window, right: Window) -> None:
    """Half the screen each. An app that won't go that narrow keeps what it needs and the other gets the rest."""
    l, t, r, b = area
    middle = (l + r) // 2
    desk._put(left.hwnd, (l, t, middle, b))
    desk._put(right.hwnd, (middle, t, r, b))
    time.sleep(0.3)
    a, c = desk.rect(left.hwnd), desk.rect(right.hwnd)
    if a[2] > middle + 12:
        desk._put(right.hwnd, (min(a[2], r - (r - l) // 4), t, r, b))
    elif c[2] > r + 12:
        middle = max(l + (r - l) // 4, r - (c[2] - c[0]))
        desk._put(left.hwnd, (l, t, middle, b))
        desk._put(right.hwnd, (middle, t, r, b))
    for w in (right, left):
        try:
            desk.focus(w)
        except CantDo:  # both are in place, which is what counts
            log.info("Couldn't bring one of two windows to the front")


THIS = re.compile(r"(?:this|that|it|here|this one|that one)", re.I)
_KIND_WORDS = r"button|link|icon|tab|box|field|menu|option|item|checkbox|key"


def under(items: list[Item], at: tuple[int, int]) -> Item | None:
    """What the mouse is on: the smallest thing there."""
    on = [i for i in items if i.name and i.rect[0] <= at[0] <= i.rect[2] and i.rect[1] <= at[1] <= i.rect[3]]
    return min(on, key=lambda i: (i.rect[2] - i.rect[0]) * (i.rect[3] - i.rect[1]), default=None)


def pinpoint(items: list[Item], what: str, at: tuple[int, int] | None = None, sure: float = 0.6) -> list[Item]:
    """The things that fit a name best. More than one means the name isn't enough to choose.
    sure is how well they must fit: before clicking, more is asked than before pointing."""
    if THIS.fullmatch(what.strip()):
        hit = under(items, at) if at else None
        return [hit] if hit else []
    want = re.sub(rf"^(?:the|my|a) | (?:{_KIND_WORDS})$", "", what.strip().lower())
    # A button wins from a line of text that says the same.
    whole = re.sub(r"^(?:the|my|a) ", "", what.strip().lower())  # "the delete icon" is that one, not "Delete everything"
    fit = [(max(likeness(want, i.name), likeness(whole, i.name)) - 0.01 * (i.kind in ("text", "image", SEEN)), i) for i in items if i.name]
    top = max((f for f, _ in fit), default=0)
    return [i for f, i in fit if f == top] if top >= sure else []


VK = {
    "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "f2": 0x71, "f4": 0x73, "f5": 0x74, "f11": 0x7A,
    "plus": 0xBB, "minus": 0xBD, **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}
_EXTENDED = {0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28}


DIRECT = {"button", "link", "checkbox", "tab", "menu item", "option"}


def tap(desk: Any, item: Item, double: bool = False, right: bool = False, mouse: bool = False) -> str:
    """Press something: by asking the app itself, which is instant and leaves your mouse alone, or else with the mouse."""
    if not (double or right or mouse) and item.kind in DIRECT and item.ref is not None and hasattr(desk, "use"):
        try:
            if desk.use(item):
                return "direct"
        except Exception as exc:  # the app went away, or doesn't know how
            log.info("Pressing it directly didn't work: %s", type(exc).__name__)
    desk.click(item.middle, double, right)
    return "mouse"


class Pointer:
    """Moving the mouse so that you can follow it."""

    def glide(self, x: int, y: int, seconds: float = 0.08) -> None:
        """Move the pointer so you can see where it is going."""
        x0, y0 = self.pointer()
        steps = max(1, int(seconds / 0.012))
        for i in range(1, steps + 1):
            f = i / steps
            f = f * f * (3 - 2 * f)
            self.move(round(x0 + (x - x0) * f), round(y0 + (y - y0) * f))
            time.sleep(0.012)

    def circle(self, at: tuple[int, int]) -> None:
        """Point at something: go there and draw a small circle with the pointer. Nothing is pressed."""
        self.glide(*at, seconds=0.5)
        for i in range(73):
            a = i / 36 * 2 * math.pi
            self.move(round(at[0] + 24 * math.cos(a)), round(at[1] + 24 * math.sin(a)))
            time.sleep(0.012)
        self.move(*at)


PATIENT = 3000  # milliseconds for an app to answer


class Desktop(Pointer):
    """The real thing. Every method runs on THREAD."""

    def __init__(self) -> None:
        from ctypes import wintypes as w

        self.w = w
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi")
        try:  # real pixels, also on scaled and mixed screens
            self.u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            self.u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        ulong_ptr = ctypes.c_size_t

        class Mouse(ctypes.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ulong_ptr)]

        class Key(ctypes.Structure):
            _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", ulong_ptr)]

        class Either(ctypes.Union):
            _fields_ = [("mouse", Mouse), ("key", Key)]

        class Input(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", Either)]

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", w.DWORD), ("all", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]

        self.Input, self.MonitorInfo = Input, MonitorInfo
        h, b, i, dw = w.HWND, w.BOOL, ctypes.c_int, w.DWORD
        self.EnumProc = ctypes.WINFUNCTYPE(b, h, w.LPARAM)
        self.MonitorProc = ctypes.WINFUNCTYPE(b, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
        for name, res, args in [
            ("EnumWindows", b, [self.EnumProc, w.LPARAM]), ("IsWindow", b, [h]), ("IsWindowVisible", b, [h]), ("IsIconic", b, [h]), ("IsZoomed", b, [h]),
            ("GetWindowTextLengthW", i, [h]), ("GetWindowTextW", i, [h, w.LPWSTR, i]), ("GetClassNameW", i, [h, w.LPWSTR, i]),
            ("GetWindowThreadProcessId", dw, [h, ctypes.POINTER(dw)]), ("GetForegroundWindow", h, []), ("SetForegroundWindow", b, [h]),
            ("BringWindowToTop", b, [h]), ("ShowWindow", b, [h, i]), ("SetWindowPos", b, [h, h, i, i, i, i, w.UINT]),
            ("GetWindowRect", b, [h, ctypes.POINTER(w.RECT)]), ("MonitorFromWindow", w.HMONITOR, [h, dw]),
            ("GetMonitorInfoW", b, [w.HMONITOR, ctypes.POINTER(MonitorInfo)]), ("EnumDisplayMonitors", b, [w.HDC, ctypes.c_void_p, self.MonitorProc, w.LPARAM]),
            ("SendInput", w.UINT, [w.UINT, ctypes.POINTER(Input), i]), ("SetCursorPos", b, [i, i]), ("GetCursorPos", b, [ctypes.POINTER(w.POINT)]),
            ("FindWindowW", h, [w.LPCWSTR, w.LPCWSTR]), ("FindWindowExW", h, [h, h, w.LPCWSTR, w.LPCWSTR]), ("PostMessageW", b, [h, w.UINT, w.WPARAM, w.LPARAM]),
            ("AttachThreadInput", b, [dw, dw, b]), ("GetAsyncKeyState", ctypes.c_short, [i]), ("GetWindowLongW", w.LONG, [h, i]),
        ]:
            fn = getattr(self.u, name)
            fn.restype, fn.argtypes = res, args
        self.k.OpenProcess.restype = w.HANDLE
        self.k.OpenProcess.argtypes = [dw, b, dw]
        self.k.CloseHandle.argtypes = [w.HANDLE]
        self.k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, dw, w.LPWSTR, ctypes.POINTER(dw)]
        self.dwm.DwmGetWindowAttribute.argtypes = [h, dw, ctypes.c_void_p, dw]
        self.uia: Any = None

    # -- windows --------------------------------------------------------------

    def _text(self, hwnd: int, fn: str = "GetWindowTextW") -> str:
        buf = ctypes.create_unicode_buffer(512)
        getattr(self.u, fn)(hwnd, buf, 512)
        return buf.value

    def _pid(self, hwnd: int) -> int:
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def pid(self, win: Window) -> int:
        return self._pid(win.hwnd)

    def behind(self, pid: int) -> None:
        """Put a program's windows behind everything else, without touching the keyboard."""
        for win in self.windows():
            if self._pid(win.hwnd) == pid:
                self.u.SetWindowPos(win.hwnd, 1, 0, 0, 0, 0, 0x0013)

    def _app(self, hwnd: int) -> str:
        handle = self.k.OpenProcess(0x1000, False, self._pid(hwnd))
        if not handle:
            return ""
        buf, size = ctypes.create_unicode_buffer(1024), self.w.DWORD(1024)
        ok = self.k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        self.k.CloseHandle(handle)
        return re.split(r"[\\/]", buf.value)[-1].lower().removesuffix(".exe") if ok else ""

    def _all(self) -> list[int]:
        found: list[int] = []

        def add(hwnd: int, _l: int) -> bool:
            hidden = self.w.DWORD()
            self.dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(hidden), 4)  # other virtual desktops, suspended apps
            if self.u.IsWindowVisible(hwnd) and not hidden.value:
                found.append(hwnd)
            return True

        self.u.EnumWindows(self.EnumProc(add), 0)
        return found

    def windows(self) -> list[Window]:
        """Normal windows, front to back, without Ultron's own island."""
        out = []
        for h in self._all():
            title = self._text(h)
            if title and self._text(h, "GetClassNameW") not in ("Progman", "WorkerW", "Shell_TrayWnd") \
                    and not self.u.GetWindowLongW(h, -20) & 0x80:  # tool windows
                app = self._app(h)
                if not (app in ("electron", "ultron") and title == "Ultron"):
                    out.append(Window(h, title, app))
        return out

    def find(self, name: str = "") -> Window:
        """The named window; the one in front for '' or 'this'."""
        name = name.strip().lower()
        if name in ("taskbar", "the taskbar"):
            return Window(self.u.FindWindowW("Shell_TrayWnd", None), "Taskbar", "explorer")
        if name in ("desktop", "the desktop"):
            return self._desktop()
        every = self.windows()
        if name in ("", "this", "it", "this window", "the window", "current window", "this app"):
            shown = [x for x in every if not self.u.IsIconic(x.hwnd)]
            front = self.u.GetForegroundWindow()
            if not shown or self._text(front, "GetClassNameW") in ("Progman", "WorkerW"):
                return self._desktop()
            hit = next((x for x in shown if x.hwnd == front), shown[0])
        else:
            hit = best_window(every, name)
        if not hit:
            raise CantDo(f"I can't see a window called {name}." if name else "There's no window open.")
        return hit

    def _desktop(self) -> Window:
        """The window that holds the desktop icons; which one it is varies by Windows version."""
        behind = [h for h in self._all() if self._text(h, "GetClassNameW") == "WorkerW"]
        first = self.u.FindWindowW("Progman", None)
        icons = next((h for h in (first, *behind) if h and self.u.FindWindowExW(h, None, "SHELLDLL_DefView", None)), first)
        return Window(icons, "Desktop", "explorer")

    def rect(self, hwnd: int) -> Rect:
        """What you see of a window, without the invisible border Windows adds around it."""
        r = self.w.RECT()
        if self.dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)):
            self.u.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def _work(self, monitor: int) -> Rect:
        info = self.MonitorInfo(size=ctypes.sizeof(self.MonitorInfo))
        self.u.GetMonitorInfoW(monitor, ctypes.byref(info))
        return info.work.left, info.work.top, info.work.right, info.work.bottom

    def _put(self, hwnd: int, to: Rect) -> None:
        for _ in range(3):  # a window that is still opening or growing back may not listen the first time
            if self.u.IsIconic(hwnd) or self.u.IsZoomed(hwnd):  # neither can be moved
                self.u.ShowWindow(hwnd, 9)
                if self.u.IsZoomed(hwnd):  # it was maximized before it was minimized
                    self.u.ShowWindow(hwnd, 9)
                time.sleep(0.15)
            r = self.w.RECT()
            self.u.GetWindowRect(hwnd, ctypes.byref(r))
            seen = self.rect(hwnd)
            l, t = to[0] - (seen[0] - r.left), to[1] - (seen[1] - r.top)
            right, bottom = to[2] + (r.right - seen[2]), to[3] + (r.bottom - seen[3])
            if not self.u.SetWindowPos(hwnd, 0, l, t, right - l, bottom - t, 0x0004 | 0x0010):
                raise CantDo("Windows wouldn't let me move that. It may be running as administrator.")
            time.sleep(0.05)
            if max(abs(a - b) for a, b in zip(self.rect(hwnd), to)) <= 3:
                break

    def place(self, win: Window, where: str) -> None:
        h = win.hwnd
        if where == "minimize":
            self.u.ShowWindow(h, 6)
        elif where == "maximize":
            self.u.ShowWindow(h, 3)
        elif where == "restore":
            self.u.ShowWindow(h, 9)
        elif where == "other screen":
            here, screens = self.u.MonitorFromWindow(h, 2), []

            def add(m: int, _dc: int, _r: Any, _l: int) -> bool:
                screens.append(m)
                return True

            self.u.EnumDisplayMonitors(None, None, self.MonitorProc(add), 0)
            if len(screens) < 2:
                raise CantDo("There's only one screen connected.")
            big = self.u.IsZoomed(h)
            a, b = self._work(here), self._work(screens[(screens.index(here) + 1) % len(screens)])
            r = self.rect(h)
            sx, sy = (b[2] - b[0]) / (a[2] - a[0]), (b[3] - b[1]) / (a[3] - a[1])
            self._put(h, (round(b[0] + (r[0] - a[0]) * sx), round(b[1] + (r[1] - a[1]) * sy),
                          round(b[0] + (r[2] - a[0]) * sx), round(b[1] + (r[3] - a[1]) * sy)))
            if big:
                self.u.ShowWindow(h, 3)
        elif where != "front":
            self._put(h, spot(self._work(self.u.MonitorFromWindow(h, 2)), where))
        if where != "minimize":
            try:
                self.focus(win)
            except CantDo:  # it did move, and that was the point
                if where == "front":
                    raise

    def pair(self, left: Window, right: Window) -> None:
        share(self, self._work(self.u.MonitorFromWindow(left.hwnd, 2)), left, right)

    def minimize_all(self) -> None:
        for x in self.windows():
            self.u.ShowWindow(x.hwnd, 6)

    def minimized(self, win: Window) -> bool:
        return bool(self.u.IsIconic(win.hwnd))

    def close(self, win: Window) -> None:
        self.u.PostMessageW(win.hwnd, 0x0010, 0, 0)  # asks politely: the app can still offer to save

    def focus(self, win: Window) -> None:
        h = win.hwnd
        if not self.u.IsWindow(h):
            raise CantDo(f"{win.title} was closed.")
        if win.title == "Desktop" and win.app == "explorer":
            self.minimize_all()
            self.u.SetForegroundWindow(h)
            return
        if self.u.IsIconic(h):
            self.u.ShowWindow(h, 9)
        for attempt in range(3):
            if self.u.GetForegroundWindow() == h:
                return
            self._send([self._mouse(0, 0, 0x0001)])  # Windows only lets the app with the latest input switch
            front, me = self.u.GetForegroundWindow(), self.k.GetCurrentThreadId()
            other = self.u.GetWindowThreadProcessId(front, None) if front and attempt else 0
            if other:
                self.u.AttachThreadInput(me, other, True)
            self.u.BringWindowToTop(h)
            self.u.SetForegroundWindow(h)
            if other:
                self.u.AttachThreadInput(me, other, False)
            time.sleep(0.12)
        if self.u.GetForegroundWindow() != h:
            raise CantDo(f"Windows wouldn't let me switch to {win.title}.")

    # -- reading --------------------------------------------------------------

    def _automation(self) -> Any:
        if not self.uia:
            sys.coinit_flags = 0  # type: ignore[attr-defined]  # not a user interface thread
            import comtypes
            from comtypes.client import CreateObject, GetModule

            try:  # importing only starts COM on the thread that happened to import first
                comtypes.CoInitializeEx(0)
            except OSError:
                pass  # already running here in another mode, which works too
            GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as U

            self.uia = CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
            try:  # Windows itself waits up to 20 seconds for an app that is busy, for every single question
                newer = CreateObject(U.CUIAutomation8, interface=U.IUIAutomation2)
                newer.ConnectionTimeout, newer.TransactionTimeout = 1500, PATIENT
                self.uia = newer
            except Exception:
                log.info("Windows doesn't let me choose how long to wait for an app", exc_info=True)
        return self.uia

    def _parts(self, win: Window) -> list[int]:
        """The window plus any menus or lists it has popped up, which are separate windows."""
        pid, extra = self._pid(win.hwnd), []
        for h in self._all():  # front to back
            if h == win.hwnd:
                break
            if self._pid(h) == pid and (not self._text(h) or self._text(h, "GetClassNameW") == "#32770"):
                extra.append(h)
        return [*extra[:4], win.hwnd]

    def items(self, win: Window, texts: int = 40) -> list[Item]:
        """What can be used or read in the window, in reading order, numbered."""
        uia = self._automation()
        want = uia.CreateCacheRequest()
        for prop in (30005, 30003, 30001, 30010, 30019, 30008):
            want.AddProperty(prop)
        visible = uia.CreatePropertyCondition(30022, False)
        found: list[Item] = []
        self.unnamed: list[Item] = []  # buttons with only a picture on them: see icons.py
        for attempt in range(2):
            self.unnamed.clear()
            for hwnd in self._parts(win):
                got = uia.ElementFromHandle(hwnd).FindAllBuildCache(4, visible, want)
                l, t, r, b = self.rect(hwnd)
                for i in range(min(got.Length, 3000) if got else 0):
                    e = got.GetElement(i)
                    kind, box = KINDS.get(e.CachedControlType), e.CachedBoundingRectangle
                    name = re.sub(r"\s+", " ", e.CachedName or "").strip()[:90 if texts <= 40 else 500]
                    x, y = (box.left + box.right) // 2, (box.top + box.bottom) // 2
                    if kind in DIRECT and not name and box.right > box.left and l <= x <= r and t <= y <= b:
                        self.unnamed.append(Item(0, kind, "", (box.left, box.top, box.right, box.bottom), False, bool(e.CachedHasKeyboardFocus), bool(e.CachedIsEnabled), e))
                    if kind and (name or kind in TEXT_KINDS) and box.right > box.left and l <= x <= r and t <= y <= b:
                        found.append(Item(0, kind, name, (box.left, box.top, box.right, box.bottom),
                                          bool(e.CachedIsPassword), bool(e.CachedHasKeyboardFocus), bool(e.CachedIsEnabled), e))
            if len(found) > 6 or attempt:
                break
            time.sleep(0.6)  # browsers build this list only once somebody asks for it
        return tidy(found, *((MOST, texts) if texts <= 40 else (texts, texts)))

    def read(self, win: Window, limit: int = 12000) -> str:
        """All the text in the window. What is selected or visible comes first, then the rest of the document."""
        uia = self._automation()
        from comtypes.gen import UIAutomationClient as U

        kinds = uia.CreateOrCondition(uia.CreatePropertyCondition(30003, 50030), uia.CreatePropertyCondition(30003, 50004))
        shown = uia.CreateAndCondition(uia.CreatePropertyCondition(30022, False), kinds)
        found = ""
        for attempt in range(2):
            chosen, seen, whole = [], [], []
            got = uia.ElementFromHandle(win.hwnd).FindAll(4, shown)
            for i in range(min(got.Length, 12) if got else 0):
                e = got.GetElement(i)
                if e.CurrentIsPassword:
                    continue
                try:
                    raw = e.GetCurrentPattern(10014)
                    if not raw:
                        continue
                    text = raw.QueryInterface(U.IUIAutomationTextPattern)
                    for ranges, into in ((text.GetSelection(), chosen), (text.GetVisibleRanges(), seen)):
                        into += [ranges.GetElement(n).GetText(limit) for n in range(min(ranges.Length, 200) if ranges else 0)]
                    whole.append(text.DocumentRange.GetText(limit))
                except Exception:
                    log.info("Couldn't read one part of the window", exc_info=True)
            found = join_text("\n".join(chosen), "\n".join(seen), "\n".join(whole), limit)
            if len(found) > 200:
                return found
            if attempt:
                break
            time.sleep(0.6)  # browsers build this only once somebody asks for it
        lines = dict.fromkeys(i.name for i in self.items(win, 1500) if i.name and not i.password)
        return "\n".join(filter(None, [found, *lines]))[:limit]

    def boxes(self, win: Window) -> list[tuple[Item, str]]:
        """Every text box in the window with what is written in it, passwords left out."""
        uia = self._automation()
        from comtypes.gen import UIAutomationClient as U

        # The address bar of Zen and Firefox may be a list you can type in.
        kinds = uia.CreateOrCondition(uia.CreatePropertyCondition(30003, 50004), uia.CreatePropertyCondition(30003, 50003))
        edits = uia.CreateAndCondition(uia.CreatePropertyCondition(30022, False), kinds)
        got, out = uia.ElementFromHandle(win.hwnd).FindAll(4, edits), []
        for i in range(min(got.Length, 30) if got else 0):
            e = got.GetElement(i)
            if e.CurrentIsPassword:
                continue
            text = ""
            for pattern, kind in ((10014, "Text"), (10002, "Value")):
                try:
                    raw = e.GetCurrentPattern(pattern)
                    if raw and not text:
                        p = raw.QueryInterface(getattr(U, f"IUIAutomation{kind}Pattern"))
                        text = p.DocumentRange.GetText(8000) if kind == "Text" else p.CurrentValue or ""
                except Exception:
                    log.debug("A text box couldn't be read", exc_info=True)
            if e.CurrentControlType == 50003 and not text:
                continue
            r = e.CurrentBoundingRectangle
            out.append((Item(0, "textbox", e.CurrentName or "", (r.left, r.top, r.right, r.bottom)), text))
        return out

    def address(self, win: Window) -> str:
        """The address of the page in a browser, as the page itself tells it."""
        uia = self._automation()
        from comtypes.gen import UIAutomationClient as U

        shown = uia.CreateAndCondition(uia.CreatePropertyCondition(30022, False), uia.CreatePropertyCondition(30003, 50030))
        got = uia.ElementFromHandle(win.hwnd).FindAll(4, shown)
        for i in range(min(got.Length, 5) if got else 0):
            raw = got.GetElement(i).GetCurrentPattern(10002)
            value = (raw.QueryInterface(U.IUIAutomationValuePattern).CurrentValue or "") if raw else ""
            if value.startswith("http"):
                return value
        return ""

    def picture(self, win: Window, widest: int = 1600) -> bytes:
        """A PNG of just this window, even if another one covers part of it."""
        u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # our own copies: these need other argument types
        handle = ctypes.c_void_p
        for lib, name, args in ((u, "GetWindowDC", 1), (u, "GetDC", 1), (g, "CreateCompatibleDC", 1), (g, "CreateCompatibleBitmap", 3), (g, "SelectObject", 2)):
            getattr(lib, name).restype = handle
            getattr(lib, name).argtypes = [handle, *([handle] if name == "SelectObject" else [ctypes.c_int] * (args - 1))]
        l, t, r, b = self.rect(win.hwnd)
        w, h = r - l, b - t
        if self.u.IsIconic(win.hwnd) or w < 10 or h < 10:
            raise CantDo("That window is minimized. Open it first.")
        k = min(1.0, widest / w)
        sw, sh = max(1, int(w * k)), max(1, int(h * k))
        dc = u.GetWindowDC(handle(win.hwnd))
        made: list[Any] = []
        try:
            def canvas(width: int, height: int) -> tuple[Any, Any]:
                mem, bmp = g.CreateCompatibleDC(dc), g.CreateCompatibleBitmap(dc, width, height)
                old = g.SelectObject(mem, bmp)
                made.append((mem, bmp, old))
                return mem, bmp

            full, _ = canvas(w, h)
            if not u.PrintWindow(handle(win.hwnd), handle(full), 2):  # 2: also apps drawn by the graphics card
                raise CantDo("That window doesn't let me take a picture.")
            if handle(self.u.GetForegroundWindow()).value == handle(win.hwnd).value and all(
                    g.GetPixel(handle(full), w * i // 8, h * j // 8) == 0 for i in range(1, 8) for j in range(1, 8)):
                # Some apps only hand over black. In front, it can be copied from the screen instead.
                front = u.GetDC(None)
                g.BitBlt(handle(full), 0, 0, w, h, handle(front), l, t, 0x00CC0020)
                u.ReleaseDC(None, handle(front))
            small, bmp = canvas(sw, sh)
            g.SetStretchBltMode(handle(small), 4)
            g.StretchBlt(handle(small), 0, 0, sw, sh, handle(full), 0, 0, w, h, 0x00CC0020)
            head = struct.pack("<IiiHHIIiiII", 40, sw, -sh, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = ctypes.create_string_buffer(sw * sh * 4)
            mem, _, old = made[-1]
            g.SelectObject(mem, old)  # its pixels can't be read while it is in use
            if g.GetDIBits(handle(small), handle(bmp), 0, sh, pixels, ctypes.create_string_buffer(head, 64), 0) != sh:
                raise CantDo("I couldn't take a picture of that window.")
        finally:
            for mem, bmp, old in made:
                g.SelectObject(mem, old)
                g.DeleteObject(handle(bmp))
                g.DeleteDC(handle(mem))
            u.ReleaseDC(handle(win.hwnd), handle(dc))
        return png(sw, sh, pixels.raw)

    def focused(self) -> Item | None:
        try:
            e = self._automation().GetFocusedElement()
            r = e.CurrentBoundingRectangle
            return Item(0, KINDS.get(e.CurrentControlType, "other"), e.CurrentName or "", (r.left, r.top, r.right, r.bottom),
                        bool(e.CurrentIsPassword), True)
        except Exception:
            log.info("Couldn't tell what has the keyboard", exc_info=True)
            return None

    # -- mouse and keyboard ---------------------------------------------------

    def _mouse(self, dx: int, dy: int, flags: int, data: int = 0) -> Any:
        x = self.Input(type=0)
        x.u.mouse.dx, x.u.mouse.dy, x.u.mouse.flags, x.u.mouse.data = dx, dy, flags, data & 0xFFFFFFFF
        return x

    def _key(self, vk: int, up: bool, char: int = 0) -> Any:
        x = self.Input(type=1)
        x.u.key.vk, x.u.key.scan = vk, char
        x.u.key.flags = (2 if up else 0) | (4 if char else 0) | (1 if vk in _EXTENDED else 0)
        return x

    def _send(self, inputs: list[Any]) -> None:
        if self.u.SendInput(len(inputs), (self.Input * len(inputs))(*inputs), ctypes.sizeof(self.Input)) != len(inputs):
            raise CantDo("Windows blocked the mouse and keyboard there. That app may be running as administrator.")

    def idle(self) -> float:
        """Seconds since you last touched the mouse or keyboard."""
        class Last(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]

        last = Last(size=ctypes.sizeof(Last))
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
            return 0.0
        return ((ctypes.windll.kernel32.GetTickCount() - last.time) & 0xFFFFFFFF) / 1000

    def held(self, key: str) -> bool:
        """Whether the key for dictation is down."""
        from ultron.dictate import KEYS

        return bool(self.u.GetAsyncKeyState(KEYS[key]) & 0x8000)

    def other_keys(self, key: str) -> bool:
        """Any other key or mouse button. Ctrl also counts as its left and right one."""
        from ultron.dictate import KEYS

        mine = {KEYS[key], *((0x11,) if "ctrl" in key else ())}
        return any(self.u.GetAsyncKeyState(k) & 0x8000 for k in range(1, 0xFF) if k not in mine)

    def esc_down(self) -> bool:
        return bool(self.u.GetAsyncKeyState(VK["esc"]) & 0x8000)

    def pointer(self) -> tuple[int, int]:
        p = self.w.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def move(self, x: int, y: int) -> None:
        self.u.SetCursorPos(x, y)

    def use(self, item: Item) -> bool:
        """Press it through UI Automation, the way a screen reader does. False when the app offers no such way."""
        from comtypes.gen import UIAutomationClient as U

        ways = [(10010, "SelectionItem", "Select")] if item.kind == "tab" else [(10000, "Invoke", "Invoke"), (10015, "Toggle", "Toggle"), (10010, "SelectionItem", "Select")]
        for number, name, verb in ways:
            raw = item.ref.GetCurrentPattern(number)
            if not raw:
                continue
            act = getattr(raw.QueryInterface(getattr(U, f"IUIAutomation{name}Pattern")), verb)
            wrong: list[Exception] = []

            def go() -> None:
                import comtypes

                comtypes.CoInitializeEx(0)
                try:
                    act()
                except Exception as exc:
                    wrong.append(exc)
                finally:
                    comtypes.CoUninitialize()

            # A button that opens a question may only answer once that is closed, so don't wait for it.
            helper = threading.Thread(target=go, daemon=True, name="press")
            helper.start()
            helper.join(0.25)
            if wrong:
                raise wrong[0]
            return True
        return False

    def click(self, at: tuple[int, int], double: bool = False, right: bool = False) -> None:
        self.glide(*at)
        down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
        for _ in range(2 if double else 1):
            self._send([self._mouse(0, 0, down), self._mouse(0, 0, up)])
            time.sleep(0.05)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self.glide(*start)
        self._send([self._mouse(0, 0, 0x0002)])
        try:
            time.sleep(0.15)
            self._send([self._mouse(6, 6, 0x0001)])  # a real nudge, so the app sees a drag begin
            self.glide(*end, seconds=0.6)
            self._send([self._mouse(1, 0, 0x0001), self._mouse(-1, 0, 0x0001)])
            time.sleep(0.2)
        finally:  # never leave the button held down
            self._send([self._mouse(0, 0, 0x0004)])

    def scroll(self, at: tuple[int, int], down: bool, notches: int = 5) -> None:
        self.glide(*at, seconds=0.1)
        self._send([self._mouse(0, 0, 0x0800, -120 * notches if down else 120 * notches)])

    def press(self, combo: str) -> None:
        keys = [VK[k] for k in combo.split("+")]
        self._send([*(self._key(k, False) for k in keys), *(self._key(k, True) for k in reversed(keys))])

    def type(self, text: str) -> None:
        """New lines are Shift+Enter: in a chat, plain Enter would send."""
        for line_no, line in enumerate(text.split("\n")):
            if line_no:
                self.press("shift+enter")
            data = line.encode("utf-16-le")
            chars = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
            for start in range(0, len(chars), 24):  # many at a time; more at once and slow apps drop some
                self._send([k for c in chars[start:start + 24] for k in (self._key(0, False, c), self._key(0, True, c))])
                time.sleep(0.012)


def join_text(chosen: str, seen: str, whole: str, limit: int) -> str:
    def clean(text: str) -> str:
        return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t\xa0\ufffc]+", " ", text.replace("\r", "\n"))).strip()

    chosen, seen, whole = clean(chosen), clean(seen), clean(whole)
    if whole and len(whole) <= 1.3 * len(seen):  # it all fits on the screen: say it once
        seen = ""
    parts = [("Selected", chosen), ("On the screen now", seen), ("The whole text", whole)]
    return "\n\n".join(f"{name}:\n{text}" for name, text in parts if text)[:limit]


def png(width: int, height: int, bgra: bytes) -> bytes:
    """The smallest PNG file that holds these pixels."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    row = width * 3
    data = zlib.compress(b"".join(b"\0" + bytes(rgb[y * row:(y + 1) * row]) for y in range(height)), 6)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def tidy(found: list[Item], limit: int = MOST, texts: int = 40) -> list[Item]:
    """Drop repeats (a button and the label inside it), keep reading order, number the rest."""
    usable = [i for i in found if i.kind not in ("text", "image")]
    names = {i.name for i in usable}
    out, seen, words = [], set(), 0
    for i in sorted(found, key=lambda i: (i.rect[1] // 12, i.rect[0])):
        plain = i.kind in ("text", "image")
        if (i.name, i.rect) in seen or (plain and (i.name in names or words >= texts)) or len(out) >= limit:
            continue
        seen.add((i.name, i.rect))
        words += plain
        i.id = len(out) + 1
        out.append(i)
    return out


class Watch:
    """You are always in charge: pressing Esc twice, or taking the mouse while Ultron is using
    it, stops everything. Moving the mouse while it is only thinking is fine."""

    MOVED = 45  # pixels

    def __init__(self, desk: Any) -> None:
        self.desk, self.why, self.busy, self.done = desk, "", False, False
        self.at = desk.pointer()
        self.thread = threading.Thread(target=self._run, daemon=True, name="watch")

    def __enter__(self) -> Watch:
        self.thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.done = True

    def _run(self) -> None:
        last, was_down = 0.0, False
        while not self.done and not self.why:
            time.sleep(0.02)
            down = self.desk.esc_down()
            if down and not was_down and not self.busy:
                if time.monotonic() - last < 1:
                    self.why = "Stopped. You pressed Esc twice."
                last = time.monotonic()
            was_down = down

    def settle(self) -> None:
        self.at = self.desk.pointer()

    def act(self, fn: Any, *args: Any) -> Any:
        """Do one thing, unless you have stepped in since the last one."""
        x, y = self.desk.pointer()
        if not self.why and max(abs(x - self.at[0]), abs(y - self.at[1])) > self.MOVED:
            self.why = "Stopped. You took the mouse."
        if self.why:
            raise Stopped(self.why)
        self.busy = True
        try:
            return fn(*args)
        finally:
            self.at, self.busy = self.desk.pointer(), False


class Stopped(Exception):
    """You took over."""


_desk: Any = None


def desktop() -> Desktop:
    global _desk
    if not AVAILABLE:
        raise CantDo("Seeing and using the screen doesn't work on this computer yet.")
    if not _desk:
        _desk = Desktop() if WINDOWS else type("MacDesktop", (mac.Mac, Pointer), {})() if mac.possible() else type("LinuxDesktop", (linux.Wayland,) if linux.wayland() else (linux.X11, Pointer), {})()
    return _desk


def screen_test() -> None:
    """Nothing is clicked, and nothing leaves this computer."""
    try:
        desk = THREAD.submit(desktop).result()
        print("Click on the window you want to test. Reading it in 5 seconds...", flush=True)
        time.sleep(5)
        win = THREAD.submit(desk.find, "").result()
        items = THREAD.submit(desk.items, win).result()
    except CantDo as exc:
        print(exc)
        return
    print(f"Window: {win.title} ({win.app}). I can read {len(items)} things in it.")
    for i in items[:25]:
        print(f"  #{i.id} {i.kind}: {i.name}")
