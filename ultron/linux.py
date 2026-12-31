"""Hands and eyes on a Linux desktop, with the same methods as the Windows one in screen.py.

Controls are read through AT-SPI, the system Linux screen readers use. On X11 the mouse, keyboard and
windows can be used like on Windows. Wayland doesn't let an app do that, on purpose: there it can read the
window you are in, press the buttons in it and fill in its boxes, but not more.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil

from ultron.system import CantDo, clean_env

log = logging.getLogger(__name__)
MOST = 2500  # controls looked at in one window
WALL = 6.0  # seconds one reading may take

KINDS = {
    **dict.fromkeys(("push button", "button", "toggle button", "split button"), "button"),
    **dict.fromkeys(("check box", "check menu item", "switch"), "checkbox"), **dict.fromkeys(("radio button", "radio menu item", "option"), "option"),
    "combo box": "dropdown", **dict.fromkeys(("entry", "password text", "spin button", "autocomplete", "text", "editbar", "text box", "search box"), "textbox"),
    "link": "link", **dict.fromkeys(("list item", "icon", "table cell", "grid cell"), "item"), **dict.fromkeys(("menu item", "menu", "tearoff menu item"), "menu item"),
    "slider": "slider", "page tab": "tab", "tab": "tab", "tree item": "tree item", "table row": "row", "row": "row", "column header": "column header",
    **dict.fromkeys(("document web", "document text", "document frame"), "document"),
    **dict.fromkeys(("label", "static", "heading", "paragraph", "caption", "status bar"), "text"), "image": "image", "img": "image"}
ACTIVE, EDITABLE, ENABLED, FOCUSED, SENSITIVE, SHOWING = 1, 7, 8, 12, 24, 25
MULTI_LINE = 17
A11Y = "org.a11y.atspi."
PASSWORD = re.compile(r"pass ?word|pass ?code|pass ?phrase|\bpin\b|\bcvv\b|passwort|kennwort|contrase|mot de passe|senha|पासवर्ड|secret", re.I)
BOXES = {"entry", "password text", "text", "text box", "search box", "editbar", "autocomplete", "spin button"}
# Those hold pictures and names, never a text of their own
WORDLESS = {"push button", "button", "toggle button", "image", "img", "icon", "slider", "separator", "scroll bar", "menu", "menu bar", "filler", "panel", "frame"}
Ref = tuple[str, str]  # who on the bus, and which of its things


def wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"


def possible() -> bool:
    return sys.platform.startswith("linux") and bool(os.environ.get("DISPLAY") or wayland()) and all(
        importlib.util.find_spec(m) for m in ("jeepney", "Xlib"))


@dataclass
class Node:
    ref: Ref
    role: str = ""
    name: str = ""
    states: int = 0
    secret: bool = False  # for a password: never read, never typed in
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    children: list[Ref] = field(default_factory=list)

    def has(self, state: int) -> bool:
        return bool(self.states >> state & 1)


class Bus:
    """A D-Bus connection that can ask many things at once: one by one, a browser window would take seconds."""

    def __init__(self, address: str = "SESSION") -> None:
        from jeepney.io.blocking import open_dbus_connection

        self.conn = open_dbus_connection(bus=address)
        self.busy: dict[str, float] = {}  # apps that opened a box and are silent until it is closed

    def ask(self, calls: list[tuple[str, str, str, str, str, tuple]], timeout: float = 3.0, late: Any = None) -> list[Any]:
        """Each call is (who, path, interface, method, signature, arguments). A refused one gives None, and one without an answer in time `late`."""
        from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call

        out: list[Any] = [None] * len(calls)
        for start in range(0, len(calls), 200):  # not so many that both sides wait for the other to read
            waiting = {}
            for i, (who, path, interface, method, signature, args) in enumerate(calls[start:start + 200], start):
                serial = next(self.conn.outgoing_serial)
                self.conn.send(new_method_call(DBusAddress(path, bus_name=who, interface=interface), method, signature or None, args), serial=serial)
                waiting[serial] = i
            stuck = next((who for who, *_ in calls[start:start + 200] if time.monotonic() - self.busy.get(who, -99) < 60), "")
            until = time.monotonic() + (0.25 if stuck else timeout)
            while waiting:
                try:
                    msg = self.conn.receive(timeout=max(0.01, until - time.monotonic()))
                except TimeoutError:
                    if len(waiting) == len(calls[start:start + 200]) and len({who for who, *_ in calls[start:start + 200]}) == 1:
                        self.busy[calls[start][0]] = time.monotonic()  # not one word in all that time
                    out = [late if i in waiting.values() else x for i, x in enumerate(out)] if late is not None else out
                    break  # an app that hangs
                i = waiting.pop(msg.header.fields.get(HeaderFields.reply_serial), None)
                if i is not None and msg.header.message_type == MessageType.method_return:
                    out[i] = msg.body[0] if len(msg.body) == 1 else msg.body
            if stuck and not waiting:
                self.busy.pop(stuck)  # it answers again
        return out

    def one(self, who: str, path: str, interface: str, method: str, signature: str = "", args: tuple = ()) -> Any:
        return self.ask([(who, path, interface, method, signature, args)])[0]

    def get(self, who: str, path: str, interface: str, name: str) -> Any:
        got = self.one(who, path, "org.freedesktop.DBus.Properties", "Get", "ss", (interface, name))
        return got[1] if got else None


class Reader:
    """What is in the windows, in the words the apps give to screen readers."""

    def __init__(self) -> None:
        self.bus: Bus | None = None

    def _bus(self) -> Bus:
        if not self.bus:
            try:
                session = Bus()
                address = session.one("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress")
                # Apps only describe themselves when somebody wants to know.
                session.one("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set", "ssv", ("org.a11y.Status", "IsEnabled", ("b", True)))
                if not address:
                    raise OSError("no address")
                self.bus = Bus(address)
            except Exception as exc:
                log.info("No accessibility bus: %s", type(exc).__name__)
                raise CantDo("This desktop doesn't let me read windows. Install the package at-spi2-core and log in again.") from None
        return self.bus

    def nodes(self, refs: list[Ref], coords: int = 0) -> list[Node]:
        calls = []
        for who, path in refs:
            whole = path.endswith("/root")  # an app has no place on the screen, and some complain when asked
            calls += [(who, path, A11Y + "Accessible", "GetRoleName", "", ()), (who, path, "org.freedesktop.DBus.Properties", "Get", "ss", (A11Y + "Accessible", "Name")),
                      (who, path, A11Y + "Accessible", "GetState", "", ()), (who, path, A11Y + ("Accessible" if whole else "Component"), "GetState" if whole else "GetExtents", "" if whole else "u", () if whole else (coords,)),
                      (who, path, A11Y + "Accessible", "GetChildren", "", ()), (who, path, A11Y + "Accessible", "GetRole", "", ())]
        try:
            got = self._bus().ask(calls)
        except (OSError, EOFError):  # the bus was restarted
            self.bus = None
            got = self._bus().ask(calls)
        out = []
        for i, ref in enumerate(refs):
            role, name, states, box, children, number = got[6 * i:6 * i + 6]
            x, y, w, h = box if box and len(box) == 4 else (0, 0, 0, 0)
            out.append(Node(ref, role or "", str(name[1]) if name else "", sum(v << 32 * n for n, v in enumerate(states or ())),
                            number == 40 or role == "password text", (x, y, x + w, y + h), [(c[0], c[1]) for c in children or () if not c[1].endswith("/null")]))
        return out

    def apps(self) -> list[tuple[int, Node]]:
        """(process, app) for everything that describes itself."""
        bus = self._bus()
        refs = [(c[0], c[1]) for c in bus.one(A11Y + "Registry", "/org/a11y/atspi/accessible/root", A11Y + "Accessible", "GetChildren") or ()]
        pids = bus.ask([("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID", "s", (r[0],)) for r in refs])
        return [(pid or 0, app) for pid, app in zip(pids, self.nodes(refs))]

    def tops(self, pid: int = 0) -> list[tuple[int, Node]]:
        """The windows of one app, or of all."""
        found = [(p, app) for p, app in self.apps() if not pid or p == pid]
        refs = [(p, c) for p, app in found for c in app.children]
        return [(p, n) for (p, _), n in zip(refs, self.nodes([c for _, c in refs]))]

    def walk(self, tops: list[Node], coords: int = 0) -> list[Node]:
        out, level, until = [], tops, time.monotonic() + WALL
        while level and len(out) < MOST and time.monotonic() < until:
            out += level
            level = [n for n in self.nodes([c for n in level for c in n.children][:MOST], coords) if n.has(SHOWING)]
        hide_secrets(out)
        return out

    def texts(self, nodes: list[Node], limit: int = 12000) -> list[str]:
        """What is written in each, or nothing for what may be a password."""
        may = [i for i, n in enumerate(nodes) if readable(n)]
        got = self._bus().ask([(*nodes[i].ref, A11Y + "Text", "GetText", "ii", (0, limit)) for i in may])
        out = [""] * len(nodes)
        for i, t in zip(may, got):
            out[i] = t if isinstance(t, str) else ""
        return out

    def chosen(self, nodes: list[Node]) -> str:
        """The text somebody selected."""
        nodes = [n for n in nodes if readable(n)]
        spans = self._bus().ask([(*n.ref, A11Y + "Text", "GetSelection", "i", (0,)) for n in nodes])
        calls = [(*n.ref, A11Y + "Text", "GetText", "ii", tuple(s)) for n, s in zip(nodes, spans) if s and s[1] > s[0] >= 0]
        return "\n".join(t for t in self._bus().ask(calls) if isinstance(t, str))


def readable(n: Node) -> bool:
    """GTK 4 ("text box") gives out hidden text like any other, and doesn't say that it is hidden. So its one-line boxes stay unread."""
    return not n.secret and n.role not in WORDLESS and not (n.role == "text box" and not n.has(MULTI_LINE))


def hide_secrets(nodes: list[Node]) -> None:
    """A box is for a password when it, or the label before it, says so."""
    label = ""
    for n in _sorted(nodes):
        if n.role in BOXES and (n.has(EDITABLE) or n.role != "text"):
            n.secret = n.secret or bool(PASSWORD.search(f"{n.name} {label}"))
            label = ""
        elif KINDS.get(n.role) == "text" and n.name:
            label = n.name if len(n.name) < 60 else ""


def in_one_heap(nodes: list[Node]) -> bool:
    """Every control in the same corner: this app doesn't really say where its things are, and a click would go wrong."""
    places = [n.rect[:2] for n in nodes if n.role in KINDS]
    return len(places) > 1 and max(places.count(p) for p in set(places)) > 0.6 * len(places)


def _sorted(nodes: list[Node]) -> list[Node]:
    return sorted(nodes, key=lambda n: (n.rect[1] // 12, n.rect[0]))


class Eyes:
    """Reading, the same on X11 and Wayland. `_inside` finds the parts of a window."""

    def __init__(self) -> None:
        self.reader = Reader()

    def _inside(self, win: Any, reading: bool = False) -> list[Node]:
        raise NotImplementedError

    def items(self, win: Any, texts: int = 40) -> list[Any]:
        from ultron.screen import DIRECT, MOST as SHOWN, TEXT_KINDS, Item, tidy

        found = []
        self.unnamed: list[Any] = []  # buttons with only a picture on them: see icons.py
        for n in self._inside(win):
            kind = KINDS.get(n.role)
            if kind == "text" and n.has(EDITABLE):
                kind = "textbox"
            if n.role == "text" and not n.has(EDITABLE):
                kind = "text"
            name = re.sub(r"\s+", " ", n.name).strip()[:90 if texts <= 40 else 500]
            if kind in DIRECT and not name and n.rect[2] > n.rect[0]:
                self.unnamed.append(Item(0, kind, "", n.rect, False, n.has(FOCUSED), n.has(ENABLED) or n.has(SENSITIVE), n.ref))
            if kind and (name or kind in TEXT_KINDS) and n.rect[2] > n.rect[0] and n.rect[3] > n.rect[1]:
                found.append(Item(0, kind, name, n.rect, n.secret, n.has(FOCUSED), n.has(ENABLED) or n.has(SENSITIVE), n.ref))
        return tidy(found, *((SHOWN, texts) if texts <= 40 else (texts, texts)))

    def read(self, win: Any, limit: int = 12000) -> str:
        from ultron.screen import join_text

        nodes = [n for n in _sorted(self._inside(win, reading=True)) if not n.secret]
        texts = [t.replace("\ufffc", " ").strip() for t in self.reader.texts(nodes, limit)]
        seen = dict.fromkeys(line for n, t in zip(nodes, texts) if (line := t or n.name.strip()))
        whole = []  # without what a larger part already said
        everything = "\n".join(seen)
        for line in seen:
            if len(line) > 200 or everything.count(line) == 1:
                whole.append(line)
        return join_text(self.reader.chosen(nodes), "\n".join(whole), "", limit)

    def boxes(self, win: Any) -> list[tuple[Any, str]]:
        from ultron.screen import Item

        # The address bar of Zen and Firefox is a list you can type in.
        nodes = [n for n in self._inside(win) if KINDS.get(n.role) in ("textbox", "dropdown") and not n.secret and n.has(EDITABLE)][:30]
        return [(Item(0, "textbox", n.name, n.rect), t) for n, t in zip(nodes, self.reader.texts(nodes, 8000))]

    def address(self, win: Any) -> str:
        """The address of the page in a browser, as the page itself tells it."""
        pages = sorted((n for n in self._inside(win) if n.role == "document web"), key=lambda n: (n.rect[2] - n.rect[0]) * (n.rect[3] - n.rect[1]), reverse=True)
        got = self.reader._bus().ask([(*n.ref, A11Y + "Document", "GetAttributeValue", "s", ("DocURL",)) for n in pages[:3]])
        return next((u for u in got if isinstance(u, str) and u.startswith("http")), "")

    def focused(self) -> Any:
        from ultron.screen import Item

        try:
            hit = next((n for n in reversed(self._inside(self.find(""))) if n.has(FOCUSED)), None)  # type: ignore[attr-defined]
        except CantDo:
            return None
        if not hit:
            return None
        kind = "textbox" if hit.has(EDITABLE) else KINDS.get(hit.role, "other")
        return Item(0, kind, hit.name, hit.rect, hit.secret, True)


# The way a desktop calls its windows: "org.gnome.Nautilus" -> "nautilus"
def _short(name: str) -> str:
    return name.lower().rsplit(".", 1)[-1] if re.match(r"[a-z]+\.[\w-]+\.[\w.-]+$", name, re.I) else name.lower()


def _pid_names(pid: int) -> list[str]:
    try:
        return [psutil.Process(pid).name().lower().removesuffix("-bin")] if pid else []
    except psutil.Error:
        return []


def _app_name(names: list[str]) -> str:
    """One name for an app. When any of its names is off limits, that one: hiding behind another name must not help."""
    from ultron.pilot import OFF_LIMITS

    return next((n for n in names if n in OFF_LIMITS), names[0] if names else "")


THIS = ("", "this", "it", "this window", "the window", "current window", "this app")


class X11(Eyes):
    """The full set. Every method runs on screen.THREAD, except esc_down and pointer."""

    ESC = True

    def __init__(self) -> None:
        super().__init__()
        from Xlib import X, XK, Xatom, display
        from Xlib.error import DisplayError

        try:
            self.d, self.eye = display.Display(), display.Display()  # one for work, one that only looks at the mouse and Esc
        except (DisplayError, OSError):
            raise CantDo("I can't reach your desktop.") from None
        self.X, self.XK, self.Xatom = X, XK, Xatom
        self.root, self.look = self.d.screen().root, threading.Lock()
        self.spare: int | None = None
        self.keys = {**{k: getattr(XK, f"XK_{v}") for k, v in {
            "enter": "Return", "tab": "Tab", "esc": "Escape", "space": "space", "backspace": "BackSpace", "delete": "Delete", "home": "Home", "end": "End",
            "pageup": "Page_Up", "pagedown": "Page_Down", "left": "Left", "up": "Up", "right": "Right", "down": "Down", "ctrl": "Control_L", "shift": "Shift_L",
            "alt": "Alt_L", "f2": "F2", "f4": "F4", "f5": "F5", "f11": "F11", "plus": "plus", "minus": "minus"}.items()},
            **{c: ord(c) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}}

    # -- windows --

    def _prop(self, w: Any, name: str) -> Any:
        from Xlib.error import XError

        try:
            got = w.get_full_property(self.d.intern_atom(name), self.X.AnyPropertyType)
        except XError:
            return None
        return got.value if got else None

    def _w(self, hwnd: int) -> Any:
        return self.d.create_resource_object("window", hwnd)

    def _tell(self, w: Any, name: str, *data: int) -> None:
        """Ask the window manager, the way the desktop's own taskbar does."""
        from Xlib.protocol import event

        self.root.send_event(event.ClientMessage(window=w, client_type=self.d.intern_atom(name), data=(32, [*data, 0, 0, 0, 0, 0][:5])),
                             event_mask=self.X.SubstructureRedirectMask | self.X.SubstructureNotifyMask)
        self.d.flush()

    def _title(self, w: Any) -> str:
        raw = self._prop(w, "_NET_WM_NAME") or self._prop(w, "WM_NAME") or b""
        return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)

    def _states(self, w: Any) -> set[int]:
        return set(self._prop(w, "_NET_WM_STATE") or ())

    def _pid(self, w: Any) -> int:
        return int((self._prop(w, "_NET_WM_PID") or [0])[0])

    def pid(self, win: Any) -> int:
        return self._pid(self._w(win.hwnd))

    def _listed(self) -> list[int]:
        """Front to back."""
        found = self._prop(self.root, "_NET_CLIENT_LIST_STACKING")
        if found is None:
            found = self._prop(self.root, "_NET_CLIENT_LIST")
        if found is None:
            raise CantDo("Your desktop doesn't tell me which windows are open.")
        return [int(h) for h in reversed(found)]

    def _window(self, hwnd: int) -> Any:
        from ultron.screen import Window

        w = self._w(hwnd)
        raw = self._prop(w, "WM_CLASS") or b""
        names = [_short(n) for n in reversed(raw.decode("utf-8", "replace").strip("\0").split("\0")) if n] if isinstance(raw, bytes) else []
        return Window(hwnd, self._title(w), _app_name([*names, *_pid_names(self._pid(w))]))

    def windows(self) -> list[Any]:
        skip = {self.d.intern_atom(f"_NET_WM_WINDOW_TYPE_{t}") for t in ("DESKTOP", "DOCK", "SPLASH", "NOTIFICATION")}
        out = []
        for h in self._listed():
            if set(self._prop(self._w(h), "_NET_WM_WINDOW_TYPE") or ()) & skip:
                continue
            win = self._window(h)
            if win.title and not (win.app in ("electron", "ultron") and win.title == "Ultron"):
                out.append(win)
        return out

    def _front(self) -> int:
        return int((self._prop(self.root, "_NET_ACTIVE_WINDOW") or [0])[0])

    def _hidden(self, hwnd: int) -> bool:
        return self.d.intern_atom("_NET_WM_STATE_HIDDEN") in self._states(self._w(hwnd))

    def find(self, name: str = "") -> Any:
        from ultron.screen import Window, best_window

        name = name.strip().lower()
        if name in ("desktop", "the desktop"):
            kind = self.d.intern_atom("_NET_WM_WINDOW_TYPE_DESKTOP")
            hit = next((h for h in self._listed() if kind in (self._prop(self._w(h), "_NET_WM_WINDOW_TYPE") or ())), None)
            if not hit:
                raise CantDo("Your desktop has no icons I can reach.")
            return Window(hit, "Desktop", "explorer")
        every = self.windows()
        if name in THIS:
            shown = [w for w in every if not self._hidden(w.hwnd)]
            front = self._front()
            found = next((w for w in shown if w.hwnd == front), shown[0] if shown else None)
        else:
            found = best_window(every, name)
        if not found:
            raise CantDo(f"I can't see a window called {name}." if name not in THIS else "There's no window open.")
        return found

    def rect(self, hwnd: int) -> tuple[int, int, int, int]:
        """What you see of a window, without its title bar and without the shadow some apps draw themselves."""
        w = self._w(hwnd)
        g, at = w.get_geometry(), w.translate_coords(self.root, 0, 0)
        l, r, t, b = self._prop(w, "_GTK_FRAME_EXTENTS") or (0, 0, 0, 0)
        x, y = -at.x, -at.y
        return x + l, y + t, x + g.width - r, y + g.height - b

    def _screens(self) -> list[tuple[int, int, int, int]]:
        """The usable part of each monitor."""
        size = self.d.screen()
        area = list(self._prop(self.root, "_NET_WORKAREA") or (0, 0, size.width_in_pixels, size.height_in_pixels))[:4]
        try:
            found = [(m.x, m.y, m.x + m.width_in_pixels, m.y + m.height_in_pixels) for m in self.root.xrandr_get_monitors().monitors]
        except Exception:
            found = []
        found = found or [(0, 0, size.width_in_pixels, size.height_in_pixels)]
        x, y, w, h = area
        return [(max(a, x), max(b, y), min(c, x + w), min(e, y + h)) for a, b, c, e in found]

    def _screen_of(self, hwnd: int) -> int:
        l, t, r, b = self.rect(hwnd)
        x, y = (l + r) // 2, (t + b) // 2
        return next((i for i, s in enumerate(self._screens()) if s[0] <= x < s[2] and s[1] <= y < s[3]), 0)

    def _big(self, hwnd: int, how: int) -> None:
        """Maximized: 1 on, 0 off."""
        self._tell(self._w(hwnd), "_NET_WM_STATE", how, self.d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT"), self.d.intern_atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2)

    def _put(self, hwnd: int, to: tuple[int, int, int, int]) -> None:
        w = self._w(hwnd)
        self._big(hwnd, 0)
        time.sleep(0.15)
        fl, fr, ft, fb = self._prop(w, "_NET_FRAME_EXTENTS") or (0, 0, 0, 0)  # the title bar and border around it
        gl, gr, gt, gb = self._prop(w, "_GTK_FRAME_EXTENTS") or (0, 0, 0, 0)
        x, y = to[0] - gl, to[1] - gt
        width, height = to[2] - to[0] - fl - fr + gl + gr, to[3] - to[1] - ft - fb + gt + gb
        self._tell(w, "_NET_MOVERESIZE_WINDOW", 1 | 0xF << 8 | 2 << 12, x & 0xFFFFFFFF, y & 0xFFFFFFFF, max(1, width), max(1, height))

    def place(self, win: Any, where: str) -> None:
        from ultron.screen import spot

        h = win.hwnd
        if where == "minimize":
            self._tell(self._w(h), "WM_CHANGE_STATE", 3)
            return
        if where in ("maximize", "restore"):
            self._big(h, int(where == "maximize"))
        elif where == "other screen":
            screens = self._screens()
            if len(screens) < 2:
                raise CantDo("There's only one screen connected.")
            here = self._screen_of(h)
            a, b, r = screens[here], screens[(here + 1) % len(screens)], self.rect(h)
            big = self.d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT") in self._states(self._w(h))
            sx, sy = (b[2] - b[0]) / (a[2] - a[0]), (b[3] - b[1]) / (a[3] - a[1])
            self._put(h, (round(b[0] + (r[0] - a[0]) * sx), round(b[1] + (r[1] - a[1]) * sy), round(b[0] + (r[2] - a[0]) * sx), round(b[1] + (r[3] - a[1]) * sy)))
            if big:
                self._big(h, 1)
        elif where != "front":
            self._put(h, spot(self._screens()[self._screen_of(h)], where))
        self.focus(win)

    def pair(self, left: Any, right: Any) -> None:
        from ultron.screen import share

        share(self, self._screens()[self._screen_of(left.hwnd)], left, right)

    def minimize_all(self) -> None:
        for w in self.windows():
            self.place(w, "minimize")

    def minimized(self, win: Any) -> bool:
        return bool(self._hidden(win.hwnd))

    def close(self, win: Any) -> None:
        self._tell(self._w(win.hwnd), "_NET_CLOSE_WINDOW", self.X.CurrentTime, 2)  # asks politely: the app can still offer to save

    def focus(self, win: Any) -> None:
        if win.title == "Desktop" and win.app == "explorer":
            self.minimize_all()
            return
        for _ in range(8):
            if win.hwnd not in self._listed():
                raise CantDo(f"{win.title} was closed.")
            if self._front() == win.hwnd and not self._hidden(win.hwnd):
                return
            self._tell(self._w(win.hwnd), "_NET_ACTIVE_WINDOW", 2, self.X.CurrentTime, 0)
            time.sleep(0.12)
        raise CantDo(f"Your desktop wouldn't let me switch to {win.title}.")

    def busy_screen(self) -> bool:
        """A full-screen app, such as a film or a presentation, is in front."""
        front = self._front()
        return bool(front) and self.d.intern_atom("_NET_WM_STATE_FULLSCREEN") in self._states(self._w(front))

    # -- reading --

    def _inside(self, win: Any, reading: bool = False) -> list[Node]:
        w, box = self._w(win.hwnd), self.rect(win.hwnd)
        pid = self._pid(w)
        tops = [n for _, n in self.reader.tops(pid)] if pid else []
        if not tops:  # Flatpak apps have another number inside than outside
            tops = [n for _, n in self.reader.tops() if n.name == win.title]
        main = next((n for n in tops if n.name == win.title), None) or next((n for n in tops if n.has(ACTIVE)), None)
        if not main:
            return []
        popups = [n for n in tops if n is not main and n.has(SHOWING) and n.role in ("window", "popup menu", "menu", "dialog", "alert") and not n.name]
        # Places are counted from the window's own corner, which X11 knows for sure. What apps say about the
        # whole screen is sometimes wrong after a window was moved.
        tops = self.reader.nodes([main.ref], 1)
        nodes = self.reader.walk(tops, 1)
        if in_one_heap(nodes):
            return nodes if reading else []  # then the picture of the window has to do
        gl, gr, gt, _gb = self._prop(w, "_GTK_FRAME_EXTENTS") or (0, 0, 0, 0)
        own = tops[0].rect if tops else (0, 0, 0, 0)
        inner = own[:2] == (0, 0) and abs(own[2] - (box[2] - box[0])) < 3  # GTK 4 counts from inside the shadow it draws, others from outside
        dx, dy = (box[0], box[1]) if inner else (box[0] - gl, box[1] - gt)
        out = []
        for n in nodes:
            n.rect = (n.rect[0] + dx, n.rect[1] + dy, n.rect[2] + dx, n.rect[3] + dy)
            x, y = (n.rect[0] + n.rect[2]) // 2, (n.rect[1] + n.rect[3]) // 2
            if box[0] - 4 <= x <= box[2] + 4 and box[1] - 4 <= y <= box[3] + 4:
                out.append(n)
        # Open menus are windows of their own, and only know their place on the screen.
        menus = [n for n in self.reader.walk(popups) if n.rect[2] > n.rect[0]] if popups else []
        return out + ([] if in_one_heap(menus) else menus)

    def picture(self, win: Any, widest: int = 1600) -> bytes:
        """A PNG of just this window. On a desktop without effects it has to be in front, or what covers it would be in the picture."""
        from Xlib.error import XError

        if self._hidden(win.hwnd):
            raise CantDo("That window is minimized. Open it first.")
        if not self.d.get_selection_owner(self.d.intern_atom(f"_NET_WM_CM_S{self.d.get_default_screen()}")):
            self.focus(win)
            time.sleep(0.2)
        l, t, r, b = self.rect(win.hwnd)
        gl, _, gt, _ = self._prop(self._w(win.hwnd), "_GTK_FRAME_EXTENTS") or (0, 0, 0, 0)
        try:
            got = self._w(win.hwnd).get_image(gl, gt, r - l, b - t, self.X.ZPixmap, 0xFFFFFFFF)
        except XError:
            raise CantDo("I couldn't take a picture of that window. Part of it may be off the screen.") from None
        return shrink(r - l, b - t, got.data, widest)

    # -- mouse and keyboard --

    def _hold_code(self, key: str) -> int:
        return self.eye.keysym_to_keycode({"right ctrl": self.XK.XK_Control_R, "f8": self.XK.XK_F8, "f9": self.XK.XK_F9}[key])

    def held(self, key: str) -> bool:
        with self.look:
            code = self._hold_code(key)
            return bool(self.eye.query_keymap()[code // 8] >> code % 8 & 1)

    def other_keys(self, key: str) -> bool:
        with self.look:
            code, now = self._hold_code(key), self.eye.query_keymap()
            return any(b & ~(1 << code % 8 if n == code // 8 else 0) for n, b in enumerate(now))

    def esc_down(self) -> bool:
        with self.look:
            code = self.eye.keysym_to_keycode(self.XK.XK_Escape)
            return bool(self.eye.query_keymap()[code // 8] >> code % 8 & 1)

    def idle(self) -> float:
        """Seconds since you last touched the mouse or keyboard."""
        from Xlib.ext import screensaver  # noqa: F401  (adds the question below)

        try:
            return self.d.screen().root.screensaver_query_info().idle / 1000
        except Exception:  # not every X server keeps count
            return 0.0

    def pointer(self) -> tuple[int, int]:
        with self.look:
            p = self.eye.screen().root.query_pointer()
            return p.root_x, p.root_y

    def move(self, x: int, y: int) -> None:
        self._fake(self.X.MotionNotify, 0, x=x, y=y)

    def _fake(self, kind: int, detail: int, **more: int) -> None:
        from Xlib.ext import xtest

        xtest.fake_input(self.d, kind, detail, **more)
        self.d.sync()

    def _button(self, n: int, times: int = 1) -> None:
        for _ in range(times):
            self._fake(self.X.ButtonPress, n)
            self._fake(self.X.ButtonRelease, n)
            time.sleep(0.05)

    def use(self, item: Any) -> bool:
        """Press it through the accessibility bus. False when the app offers no such way."""
        bus = self.reader._bus()
        # What opens a box may only answer once that is closed, so don't wait for it. It was pressed all the same.
        if not bus.get(*item.ref, A11Y + "Action", "NActions"):
            return False
        said = bus.ask([(*item.ref, A11Y + "Action", "DoAction", "i", (0,))], 0.3, late="late")[0]
        if said == "late":
            bus.busy[item.ref[0]] = time.monotonic()  # it tells nothing until its box is closed, so it isn't waited for either
        return said in (True, "late")

    def click(self, at: tuple[int, int], double: bool = False, right: bool = False) -> None:
        self.glide(*at)  # type: ignore[attr-defined]
        self._button(3 if right else 1, 2 if double else 1)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        self.glide(*start)  # type: ignore[attr-defined]
        self._fake(self.X.ButtonPress, 1)
        try:
            time.sleep(0.15)
            self.move(start[0] + 10, start[1] + 10)  # a real nudge, so the app sees a drag begin
            self.glide(*end, seconds=0.6)  # type: ignore[attr-defined]
            time.sleep(0.2)
        finally:  # never leave the button held down
            self._fake(self.X.ButtonRelease, 1)

    def scroll(self, at: tuple[int, int], down: bool, notches: int = 5) -> None:
        self.glide(*at, seconds=0.1)  # type: ignore[attr-defined]
        self._button(5 if down else 4, notches)

    def press(self, combo: str) -> None:
        codes = [self.d.keysym_to_keycode(self.keys[k]) for k in combo.split("+")]
        if not all(codes):
            raise CantDo(f"Your keyboard has no {combo}.")
        try:
            for c in codes:
                self._fake(self.X.KeyPress, c)
        finally:
            for c in reversed(codes):
                self._fake(self.X.KeyRelease, c)

    def type(self, text: str) -> None:
        """New lines are Shift+Enter: in a chat, plain Enter would send."""
        shift = self.d.keysym_to_keycode(self.XK.XK_Shift_L)
        try:
            for char in text:
                if char == "\n":
                    self.press("shift+enter")
                    continue
                symbol = 0xFF09 if char == "\t" else ord(char) if ord(char) < 0x100 else 0x01000000 | ord(char)
                code, level = next(((c, i) for c, i in self.d.keysym_to_keycodes(symbol) if i < 2), (0, 0))
                if not code:
                    code, level = self._lend(symbol), 0
                if level:
                    self._fake(self.X.KeyPress, shift)
                self._fake(self.X.KeyPress, code)
                self._fake(self.X.KeyRelease, code)
                if level:
                    self._fake(self.X.KeyRelease, shift)
                time.sleep(0.004)
        finally:
            if self.spare:
                time.sleep(0.1)
                self._lend(0)

    def _lend(self, symbol: int) -> int:
        """Letters your keyboard doesn't have get an unused key for a moment."""
        if not self.spare:
            low, high = self.d.display.info.min_keycode, self.d.display.info.max_keycode
            table = self.d.get_keyboard_mapping(low, high - low + 1)
            self.spare = next((low + i for i in range(len(table) - 1, -1, -1) if not any(table[i])), None)
            if not self.spare:
                raise CantDo("I can't type that letter with your keyboard.")
        self.d.change_keyboard_mapping(self.spare, [(symbol, symbol)])
        self.d.sync()
        time.sleep(0.05)  # apps read the new layout when they are told
        return self.spare


class Wayland(Eyes):
    """What a Wayland desktop allows: reading, pressing buttons and filling in boxes in the window you are in. Nothing is
    clicked at a place: the app itself is asked to do what its button does."""

    ESC = False  # it can't see the keyboard, so only "stop" stops it

    def __init__(self) -> None:
        super().__init__()
        self.seen: dict[int, Node] = {}
        self.last: list[Node] = []
        self.into: Node | None = None

    def windows(self) -> list[Any]:
        from ultron.screen import Window

        out, self.seen = [], {}
        for n, (pid, top) in enumerate(self.reader.tops(), 1):
            if top.role in ("frame", "window", "dialog", "alert", "application") and top.has(SHOWING) and top.name:
                app = _app_name(_pid_names(pid))
                if not (app in ("electron", "ultron") and top.name == "Ultron"):
                    self.seen[n] = top
                    out.append(Window(n, top.name, app))
        return sorted(out, key=lambda w: not self.seen[w.hwnd].has(ACTIVE))

    def find(self, name: str = "") -> Any:
        from ultron.screen import best_window

        every = self.windows()
        if name.strip().lower() in THIS:
            hit = next((w for w in every if self._mine(w, every)), None)
            if not hit:
                raise CantDo("I can't tell which window you are in. That app may not describe itself.")
            return hit
        hit = best_window(every, name)
        if not hit:
            raise CantDo(f"I can't see a window called {name}.")
        return hit

    def _mine(self, w: Any, every: list[Any]) -> bool:
        """The window you are in: the active one, or the only one there is."""
        return self.seen[w.hwnd].has(ACTIVE) or len(every) == 1

    def rect(self, _hwnd: int) -> tuple[int, int, int, int]:
        raise CantDo("This desktop doesn't tell me where windows are.")

    def focus(self, win: Any) -> None:
        every = self.windows()
        if not any(w.title == win.title and self._mine(w, every) for w in every):
            raise CantDo(f"Your desktop (Wayland) doesn't let me switch windows. Click on {win.title} yourself and ask again.")

    def place(self, win: Any, where: str) -> None:
        raise CantDo("Your desktop (Wayland) doesn't let apps move windows. It works when you choose an X11 or Xorg session at login.")

    def minimize_all(self) -> None:
        self.place(None, "")

    def close(self, win: Any) -> None:
        raise CantDo("Your desktop (Wayland) doesn't let me close other windows.")

    def busy_screen(self) -> bool:
        return False

    def _inside(self, win: Any, reading: bool = False) -> list[Node]:
        top = self.seen.get(win.hwnd)
        if not top or top.name != win.title:
            self.windows()
            top = next((n for n in self.seen.values() if n.name == win.title), None)
        if not top:
            return []
        self.last = self.reader.walk(self.reader.nodes([top.ref], 1), 1)  # places are counted from the window's own corner
        if in_one_heap(self.last):
            nodes, self.last = self.last, []
            return nodes if reading else []
        return self.last

    def picture(self, win: Any, widest: int = 1600) -> bytes:
        """Only where the desktop has a way to take just the window in front."""
        self.focus(win)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "window.png")
            if shutil.which("spectacle"):
                subprocess.run(["spectacle", "--background", "--nonotify", "--activewindow", "--output", str(file)], capture_output=True, timeout=10, env=clean_env())
            elif shutil.which("grim") and shutil.which("swaymsg"):
                import json

                tree = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, timeout=5, env=clean_env()).stdout or b"{}"
                level = deque([json.loads(tree)])
                while level:
                    node = level.popleft()
                    level.extend([*node.get("nodes", []), *node.get("floating_nodes", [])])
                    if node.get("focused") and node.get("type") in ("con", "floating_con"):
                        r = node["rect"]
                        subprocess.run(["grim", "-g", f"{r['x']},{r['y']} {r['width']}x{r['height']}", str(file)], capture_output=True, timeout=10, env=clean_env())
            if not file.exists():
                raise CantDo("Your desktop (Wayland) doesn't let me take a picture of one window.")
            return file.read_bytes()

    def esc_down(self) -> bool:
        return False

    def pointer(self) -> tuple[int, int]:
        return -1, -1  # it isn't told

    def _at(self, at: tuple[int, int]) -> Node:
        on = [n for n in self.last if n.role in KINDS and n.rect[0] <= at[0] <= n.rect[2] and n.rect[1] <= at[1] <= n.rect[3]]
        if not on:
            raise CantDo("That isn't there any more.")
        on = [n for n in on if KINDS[n.role] not in ("text", "image")] or on  # the button, not the words on it
        return min(on, key=lambda n: (n.rect[2] - n.rect[0]) * (n.rect[3] - n.rect[1]))

    def glide(self, x: int, y: int, seconds: float = 0) -> None:
        pass

    def circle(self, at: tuple[int, int]) -> None:
        raise CantDo("I found it, but your desktop (Wayland) doesn't let me move the mouse there.")

    def click(self, at: tuple[int, int], double: bool = False, right: bool = False) -> None:
        if double or right:
            raise CantDo("On this desktop (Wayland) I can only do a normal click.")
        node, bus = self._at(at), self.reader._bus()
        if node.has(EDITABLE):
            self.into = node
            bus.one(*node.ref, A11Y + "Component", "GrabFocus")
        elif not bus.one(*node.ref, A11Y + "Action", "DoAction", "i", (0,)):
            raise CantDo(f'"{node.name}" can\'t be pressed that way on this desktop.')

    def type(self, text: str) -> None:
        box = self.into if self.into and self.into.ref in {n.ref for n in self.last} else next((n for n in reversed(self.last) if n.has(FOCUSED) and n.has(EDITABLE)), None)
        if not box:
            raise CantDo("Tell me which box to type in.")
        bus = self.reader._bus()
        at = bus.get(*box.ref, A11Y + "Text", "CaretOffset") or 0
        if not bus.one(*box.ref, A11Y + "EditableText", "InsertText", "isi", (at, text, len(text.encode()))):
            raise CantDo("That box doesn't let me type in it on this desktop.")

    def _no(self, *_a: Any, **_k: Any) -> None:
        raise CantDo("Your desktop (Wayland) doesn't let me use the mouse and keyboard, only press buttons and fill in boxes.")

    press = drag = scroll = pair = _no


def shrink(width: int, height: int, bgra: bytes, widest: int, grow: bool = False) -> bytes:
    from ultron.screen import png

    if width > widest or grow:
        try:
            import numpy as np
        except ImportError:
            return png(width, height, bgra)
        x, w = np.frombuffer(bgra, np.uint8).reshape(height, width, 4).astype(np.float32), widest
        h = max(1, round(height * w / width))
        for axis, old, new in ((0, height, h), (1, width, w)):
            at = np.linspace(0, old - 1, new)
            low = at.astype(int)
            part = (at - low).reshape((-1, 1, 1) if axis == 0 else (1, -1, 1))
            x = x.take(low, axis) * (1 - part) + x.take(np.minimum(low + 1, old - 1), axis) * part
        width, height, bgra = w, h, x.astype(np.uint8).tobytes()
    return png(width, height, bgra)


def enlarge(png: bytes) -> tuple[bytes, int]:
    """Twice the size: Tesseract was made for paper, and misses the small letters on a screen. (picture, how much larger)"""
    try:
        import numpy as np

        width, height, *kind = struct.unpack(">IIBBBBB", png[16:29])
        at, data = 33, b""
        while at < len(png):
            size, name = struct.unpack(">I4s", png[at:at + 8])
            data += png[at + 8:at + 8 + size] if name == b"IDAT" else b""
            at += size + 12
        rows = np.frombuffer(zlib.decompress(data), np.uint8).reshape(height, -1)
        if kind != [8, 2, 0, 0, 0] or rows[:, 0].any() or width * height > 5_000_000:
            return png, 1  # not one of ours
        x = np.pad(rows[:, 1:].reshape(height, width, 3), ((0, 0), (0, 0), (0, 1)))[:, :, [2, 1, 0, 3]]
        return shrink(width, height, x.tobytes(), 2 * width, True), 2
    except (ImportError, ValueError, struct.error, zlib.error):
        return png, 1


def words(png: bytes) -> list[list[tuple[str, float, float, float, float]]]:
    """The words in a picture with their places, by Tesseract, on this computer."""
    if not shutil.which("tesseract"):
        log.info("No tesseract: pictures can't be read")
        return []
    from ultron import languages

    png, larger = enlarge(png)
    codes = {"en": "eng", "hi": "hin", "es": "spa", "fr": "fra", "de": "deu", "pt": "por"}
    have = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10, env=clean_env()).stdout.split()
    use = "+".join(c for c in dict.fromkeys((codes[languages.code()], "eng")) if c in have)
    done = subprocess.run(["tesseract", "-", "-", *(["-l", use] if use else []), "--psm", "11", "tsv"], input=png, capture_output=True, timeout=30,
                          env={**clean_env(), "OMP_THREAD_LIMIT": "1"})  # with more, it nearly stands still on a busy computer
    return [[(w, *(n / larger for n in place)) for w, *place in line] for line in tsv(done.stdout.decode("utf-8", "replace"))]  # type: ignore[misc]


def tsv(table: str) -> list[list[tuple[str, float, float, float, float]]]:
    lines: dict[tuple[str, ...], list[tuple[str, float, float, float, float]]] = {}
    for row in table.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[0] == "5" and c[11].strip() and float(c[10]) >= 30:
            lines.setdefault(tuple(c[1:5]), []).append((c[11], *map(float, c[6:10])))  # type: ignore[arg-type]
    return list(lines.values())


# -- the clipboard, for systems without a program for it --


def copy(text: str) -> bool:
    ways = (["wl-copy"],) if wayland() else (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"])
    for cmd in ways:
        if shutil.which(cmd[0]):
            try:  # these stay behind to hand out the text, so don't wait for their output
                return subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, env=clean_env()).returncode == 0
            except (OSError, subprocess.SubprocessError):
                continue
    ready: threading.Event = threading.Event()
    threading.Thread(target=_hand_out, args=(text, ready), daemon=True, name="clipboard").start()
    return ready.wait(2)


def _hand_out(text: str, ready: threading.Event) -> None:
    """On X11 the text stays with the app that copied it: answer whoever pastes, until somebody else copies something."""
    try:
        from Xlib import X, Xatom, display
        from Xlib.protocol import event

        d = display.Display()
        w = d.screen().root.create_window(0, 0, 1, 1, 0, X.CopyFromParent)
        clipboard, utf8, targets = (d.intern_atom(n) for n in ("CLIPBOARD", "UTF8_STRING", "TARGETS"))
        w.set_selection_owner(clipboard, X.CurrentTime)
        if d.get_selection_owner(clipboard) != w:
            return
        ready.set()
        while (e := d.next_event()).type != X.SelectionClear:
            if e.type != X.SelectionRequest:
                continue
            where = e.property or e.target
            if e.target == targets:
                e.requestor.change_property(where, Xatom.ATOM, 32, [targets, utf8, Xatom.STRING])
            elif e.target in (utf8, Xatom.STRING):
                e.requestor.change_property(where, e.target, 8, text.encode("utf-8" if e.target == utf8 else "latin-1", "replace"))
            else:
                where = X.NONE
            e.requestor.send_event(event.SelectionNotify(time=e.time, requestor=e.requestor, selection=e.selection, target=e.target, property=where))
            d.flush()
        d.close()
    except Exception as exc:
        log.info("The clipboard didn't work: %s", type(exc).__name__)


# -- music --

PLAYER = "org.mpris.MediaPlayer2"


class Players:
    """Whatever plays music tells the desktop so, browsers included."""

    def __init__(self) -> None:
        self.bus: Bus | None = None

    def _all(self) -> list[tuple[str, dict[str, Any]]]:
        """(player, what it says), the one that is playing first."""
        try:
            self.bus = self.bus or Bus()
            names = [n for n in self.bus.one("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames") or () if n.startswith(PLAYER + ".")]
            said = self.bus.ask([(n, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "GetAll", "s", (PLAYER + ".Player",)) for n in names], 2)
        except (OSError, EOFError, KeyError):
            self.bus = None
            return []
        found = [(n, {k: v[1] for k, v in s.items()}) for n, s in zip(names, said) if s]
        return sorted(found, key=lambda f: {"Playing": 0, "Paused": 1}.get(f[1].get("PlaybackStatus", ""), 2))

    def now(self) -> dict[str, Any] | None:
        for _, p in self._all():
            about = {k: v[1] for k, v in (p.get("Metadata") or {}).items()}
            if p.get("PlaybackStatus") in ("Playing", "Paused") and about.get("xesam:title"):
                artist = about.get("xesam:artist") or ""
                return {"title": str(about["xesam:title"])[:120], "artist": (", ".join(artist) if isinstance(artist, list) else str(artist))[:120],
                        "art": str(about.get("mpris:artUrl") or ""), "playing": p["PlaybackStatus"] == "Playing",
                        "position": (p.get("Position") or 0) / 1e6, "length": (about.get("mpris:length") or 0) / 1e6}
        return None

    def do(self, action: str) -> bool:
        found = self._all()
        if not found or not self.bus:
            return False
        method = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous"}[action]
        return self.bus.one(found[0][0], "/org/mpris/MediaPlayer2", PLAYER + ".Player", method) is not None


def art(url: str, biggest: int) -> str:
    """A cover as something the island can show."""
    import base64
    from urllib.parse import unquote, urlsplit

    if url.startswith("file://"):
        file = Path(unquote(urlsplit(url).path))
        data = file.read_bytes() if file.is_file() and file.stat().st_size <= biggest else b""
    elif url.startswith("https://"):
        import httpx

        from ultron.lookout import _public

        r = httpx.get(_public(url), timeout=5)
        data = r.content if r.status_code == 200 and len(r.content) <= biggest else b""
    else:
        data = b""
    kind = "png" if data[:4] == b"\x89PNG" else "jpeg" if data[:2] == b"\xff\xd8" else ""  # nothing that isn't a picture
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}" if kind else ""
