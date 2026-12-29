"""A browser of Ultron's own: Edge or Chrome as it is already on this computer, in a separate profile and a window you can watch.
It is controlled through a private pipe, not through a network port, so no other program can take it over. When Ultron
closes, the pipe closes, and the browser with it. This file only knows *how*; errands.py decides what is allowed.

Websites are told honestly that this browser is controlled (navigator.webdriver). Nothing here hides that."""

from __future__ import annotations

import atexit
import itertools
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as TooSlow
from pathlib import Path
from typing import Any

from ultron import config, settings, store
from ultron.screen import MOST, Item
from ultron.system import CantDo, clean_env

log = logging.getLogger(__name__)
JS = (Path(__file__).parent / "web" / "page.js").read_text(encoding="utf-8")
FRAMES = 12  # parts of one page: the rest is advertising
WAIT = 15.0
EXTRA: list[str] = []  # for the tests


def find() -> str:
    """The browser it can use. On Windows Edge first: every laptop has it."""
    if named := os.environ.get("ULTRON_BROWSER", "").strip():
        return named if Path(named).is_file() else ""
    if sys.platform == "win32":
        bases = [os.environ[k] for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if os.environ.get(k)]
        places = [Path(b, p) for p in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe") for b in bases]
    elif sys.platform == "darwin":
        places = [Path(b, f"{n}.app/Contents/MacOS/{n}") for n in ("Microsoft Edge", "Google Chrome", "Chromium") for b in ("/Applications", Path.home() / "Applications")]
    else:
        places = [Path(p) for n in ("google-chrome", "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable", "chromium", "chromium-browser") if (p := shutil.which(n))]
    return next((str(p) for p in places if p.is_file()), "")


class Pipe:
    """The browser's process and the two pipes that only it and Ultron hold."""

    def __init__(self, exe: str, args: list[str]) -> None:
        self.said = config.HOME / "browser-start.log"  # why it didn't start, if it doesn't
        down, up = os.pipe(), os.pipe()  # what Ultron says, what the browser says; each (read, write)
        if sys.platform == "win32":
            import msvcrt

            theirs = [msvcrt.get_osfhandle(down[0]), msvcrt.get_osfhandle(up[1])]
            for h in theirs:
                os.set_handle_inheritable(h, True)
            info = subprocess.STARTUPINFO(lpAttributeList={"handle_list": theirs})  # these two and nothing else
            self.process: Any = subprocess.Popen([exe, f"--remote-debugging-io-pipes={theirs[0]},{theirs[1]}", *args], startupinfo=info, close_fds=True)
            self.pid = self.process.pid
        else:
            import fcntl

            def high(fd: int) -> int:  # out of the way of 3 and 4, where the browser looks for them
                new = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 20)
                os.close(fd)
                return new

            down, up = tuple(map(high, down)), tuple(map(high, up))
            self.process = None
            words = (os.POSIX_SPAWN_OPEN, 2, str(self.said), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            self.pid = os.posix_spawn(exe, [exe, *args], clean_env(), file_actions=[(os.POSIX_SPAWN_DUP2, down[0], 3), (os.POSIX_SPAWN_DUP2, up[1], 4), words])
        os.close(down[0])
        os.close(up[1])
        self.writer, self.reader = open(down[1], "wb", 0), open(up[0], "rb", 0)

    def close(self) -> None:
        try:
            self.writer.close()
        except OSError:
            pass
        # Give it time: what it remembers is written at the very end.
        if self.process:
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()
        else:
            for _ in range(200):
                try:
                    if os.waitpid(self.pid, os.WNOHANG)[0]:
                        return
                except ChildProcessError:
                    return
                time.sleep(0.1)
            os.kill(self.pid, 9)


class Browser:
    """One running browser. Every method may be called from any thread."""

    def __init__(self) -> None:
        exe = find()
        if not exe:
            raise CantDo("I need Microsoft Edge or Google Chrome for a browser of my own, and found neither.")
        profile = config.HOME / "browser"
        profile.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            profile.chmod(0o700)  # your sign-ins are in here
        self._ids, self._lock, self._waiting = itertools.count(1), threading.Lock(), {}
        self.targets: dict[str, dict[str, Any]] = {}  # every tab: its address, title, and who opened it
        self.inside: dict[str, list[str]] = {}  # a page -> the frames of other sites in it
        self.asked: dict[str, str] = {}  # a page -> what its last question box said
        self.tabs: dict[str, Tab] = {}
        self.loading: set[str] = set()  # pages on their way, where a task works
        self.files: dict[str, dict[str, Any]] = {}
        self.fetching = 0  # how many tasks may download now
        self.gone = False
        # The last switch: a window behind yours is still open, so what plays in it goes on.
        self.pipe = Pipe(exe, [f"--user-data-dir={profile}", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
                               "--no-startup-window", "--disable-sync", "--hide-crash-restore-bubble",
                               "--disable-backgrounding-occluded-windows", *EXTRA])
        threading.Thread(target=self._listen, daemon=True, name="browser").start()
        try:
            self.name = self.send("Browser.getVersion", wait=40)["product"]
        except CantDo as exc:
            why = "".join(f.read_text(encoding="utf-8", errors="replace")[-1500:] for f in (self.pipe.said, profile / "chrome_debug.log") if f.exists())
            log.warning("The browser didn't start: %s %s %s %s", exe, exc, self.pipe.process and self.pipe.process.poll(), why)
            self.close()
            raise CantDo("My browser didn't start. If a window of it is still open, close that and ask me again. A computer managed by a school or company may also forbid it.") from None
        self.send("Target.setDiscoverTargets", {"discover": True})
        for old in [t for t in self.send("Target.getTargets")["targetInfos"] if t["type"] == "page"]:
            self.ask("Target.closeTarget", {"targetId": old["targetId"]})  # only what they remembered is needed

    # -- talking to it --------------------------------------------------------

    def _listen(self) -> None:
        rest = b""
        try:
            while chunk := self.pipe.reader.read(1 << 16):
                *whole, rest = (rest + chunk).split(b"\0")
                for m in whole:
                    self._got(json.loads(m))
        except (OSError, ValueError):
            pass
        self.gone = True
        with self._lock:
            waiting, self._waiting = self._waiting, {}
        for f in waiting.values():
            f.set_exception(CantDo("My browser was closed."))

    def _got(self, m: dict[str, Any]) -> None:
        if "id" in m:
            with self._lock:
                f = self._waiting.pop(m["id"], None)
            if f and "error" in m:
                f.set_exception(CantDo(f"The page didn't let me: {m['error'].get('message', '')}"))
            elif f:
                f.set_result(m.get("result") or {})
            return
        p, what, session = m.get("params") or {}, m["method"], m.get("sessionId", "")
        if what in ("Target.targetCreated", "Target.targetInfoChanged") and p["targetInfo"]["type"] == "page":
            self.targets[p["targetInfo"]["targetId"]] = p["targetInfo"]
        elif what == "Target.targetDestroyed":
            self.targets.pop(p["targetId"], None)
            self.tabs.pop(p["targetId"], None)
        elif what == "Target.attachedToTarget" and p["targetInfo"]["type"] == "iframe":
            self.inside.setdefault(session, []).append(p["sessionId"])
            self.ask("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}, p["sessionId"])
        elif what == "Target.detachedFromTarget":
            for frames in self.inside.values():
                if p["sessionId"] in frames:
                    frames.remove(p["sessionId"])
        elif what == "Page.javascriptDialogOpening":  # a question box stops the page: say no, or OK when that is all there is
            self.asked[session] = f"{p.get('type')}: {p.get('message', '')[:200]}"
            self.ask("Page.handleJavaScriptDialog", {"accept": p.get("type") in ("alert", "beforeunload")}, session)
        elif what == "Page.frameStartedLoading":
            self.loading.add(p["frameId"])  # the page itself has the number of its tab
        elif what in ("Page.frameStoppedLoading", "Page.frameDetached"):
            self.loading.discard(p["frameId"])
        elif what == "Browser.downloadWillBegin":
            self.files[p["guid"]] = {"name": p.get("suggestedFilename") or "download", "state": "inProgress", "url": p.get("url", "")}
        elif what == "Browser.downloadProgress" and p["guid"] in self.files:
            self.files[p["guid"]]["state"] = p["state"]

    def ask(self, method: str, params: dict[str, Any] | None = None, session: str = "") -> Future:
        """Send it without waiting for the answer."""
        f: Future = Future()
        body = {"id": next(self._ids), "method": method, "params": params or {}, **({"sessionId": session} if session else {})}
        with self._lock:
            if self.gone:
                f.set_exception(CantDo("My browser was closed."))
                return f
            self._waiting[body["id"]] = f
            data = json.dumps(body).encode() + b"\0"
            try:
                while data:
                    data = data[self.pipe.writer.write(data):]
            except (OSError, ValueError):
                self._waiting.pop(body["id"], None)
                f.set_exception(CantDo("My browser was closed."))
        return f

    def send(self, method: str, params: dict[str, Any] | None = None, session: str = "", wait: float = WAIT) -> dict[str, Any]:
        return answer(self.ask(method, params, session), wait)

    # -- tabs and the window --------------------------------------------------

    def open(self, address: str = "about:blank", place: tuple[int, int, int, int] | None = None) -> Tab:
        """A new tab, without taking the keyboard from you. With a place (left, top, width, height) it gets a window of its own:
        a video in a tab that nobody can see is not loaded, and paused when it has no sound."""
        how: dict[str, Any] = {}
        if place:
            how = {"newWindow": True, **dict(zip(("left", "top", "width", "height"), place))}
        elif not self.targets:
            how = {"newWindow": True, "windowState": "minimized" if store.note("browser hidden") else "normal"}
        tab = self.tab(self.send("Target.createTarget", {"url": address, "background": True, **how})["targetId"])
        tab.blank = address != "about:blank"
        return tab

    def tab(self, target: str) -> Tab:
        if target not in self.tabs:
            session = self.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            self.tabs[target] = Tab(self, target, session)
        return self.tabs[target]

    def front(self) -> Tab | None:
        """The tab you see, or the newest one."""
        for t in reversed(list(self.targets)):
            try:
                if self.tab(t).run("document.visibilityState") == "visible":
                    return self.tab(t)
            except CantDo:
                continue
        return self.tab(next(reversed(self.targets))) if self.targets else None

    def window(self, state: str) -> None:
        """normal or minimized"""
        for w in {self.send("Browser.getWindowForTarget", {"targetId": t})["windowId"] for t in list(self.targets)}:
            self.send("Browser.setWindowBounds", {"windowId": w, "bounds": {"windowState": state}})

    def stay_signed_in(self) -> None:
        """Some sites only remember you until the window closes. The browser then keeps that for a month, in its own encrypted
        place, the way it does when you let it go on where you left off. The site itself can still sign you out."""
        keep = ("name", "value", "domain", "path", "secure", "httpOnly", "sameSite", "priority", "sourceScheme", "sourcePort", "partitionKey")
        some = [{**{k: c[k] for k in keep if k in c}, "expires": time.time() + 30 * 86400} for c in self.send("Storage.getCookies")["cookies"] if c.get("session")]
        for c in some:
            self.ask("Storage.setCookies", {"cookies": [c]})  # one by one: a strange one mustn't stop the rest

    # -- files ----------------------------------------------------------------

    def downloads(self, allowed: bool) -> None:
        """Files may only come in while a task may fetch them. When nothing runs, the window is yours and works as usual."""
        self.send("Browser.setDownloadBehavior", {"behavior": "allowAndName", "downloadPath": str(folder()), "eventsEnabled": True} if allowed else {"behavior": "default"})

    def close(self) -> None:
        if not self.gone:
            try:
                self.stay_signed_in()
                self.send("Browser.close", wait=5)  # saves what it remembers
            except (CantDo, AttributeError):
                pass
        self.gone = True
        self.pipe.close()


def folder() -> Path:
    home = Path.home()
    place = home / "Downloads"
    return place if place.is_dir() else home


def answer(f: Future, wait: float = WAIT) -> dict[str, Any]:
    try:
        return f.result(wait)
    except TooSlow:
        raise CantDo("The page doesn't answer.") from None


class Tab:
    def __init__(self, browser: Browser, target: str, session: str) -> None:
        self.browser, self.target, self.session = browser, target, session
        self.blank = False  # just opened: it is an empty page until the real one arrives
        self.address, self.title = browser.targets.get(target, {}).get("url", ""), ""  # as the page itself said at the last look
        browser.ask("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}, session)

    @property
    def open(self) -> bool:
        return not self.browser.gone and self.target in self.browser.targets

    def answers_questions(self, on: bool) -> None:
        """While a task works here, "Are you sure?" boxes are answered with no. In your own hands they stay on the screen."""
        self.browser.send("Page.enable" if on else "Page.disable", session=self.session)
        self.browser.loading.discard(self.target)

    def worlds(self) -> list[tuple[str, int]]:
        """The page and the frames in it, each with a place for our own script."""
        sessions = [self.session]
        for s in sessions:
            sessions += self.browser.inside.get(s, [])
        trees = [(s, self.browser.ask("Page.getFrameTree", session=s)) for s in sessions[:FRAMES]]
        frames: list[tuple[str, str]] = []

        def walk(s: str, tree: dict[str, Any]) -> None:
            frames.append((s, tree["frame"]["id"]))
            for child in tree.get("childFrames", []):
                walk(s, child)

        for n, (s, f) in enumerate(trees):
            try:
                walk(s, answer(f)["frameTree"])
            except CantDo:
                if not n:
                    raise
        made = [(s, self.browser.ask("Page.createIsolatedWorld", {"frameId": f, "worldName": "ultron"}, s)) for s, f in frames[:FRAMES]]
        out = []
        for n, (s, f) in enumerate(made):
            try:
                out.append((s, answer(f)["executionContextId"]))
            except CantDo:  # a frame that went away meanwhile
                if not n:
                    raise
        return out

    def _ask(self, world: tuple[str, int], code: str) -> Future:
        return self.browser.ask("Runtime.evaluate", {"expression": f"{JS};(async () => ({{ v: await ({code}), title: document.title, address: location.href }}))()", "contextId": world[1], "returnByValue": True, "awaitPromise": True, "userGesture": True}, world[0])

    def _value(self, got: dict[str, Any], main: bool) -> Any:
        if "exceptionDetails" in got:
            raise CantDo("That didn't work on this page.")
        said = got.get("result", {}).get("value") or {}
        if main:
            self.address, self.title = said.get("address", ""), said.get("title", "")
        return said.get("v")

    def run(self, code: str, world: tuple[str, int] | None = None) -> Any:
        return self._value(answer(self._ask(world or self.worlds()[0], code)), not world)

    def each(self, code: str) -> list[tuple[tuple[str, int], Any]]:
        """The same question to the page and every frame in it, at once."""
        out = []
        for n, (w, f) in enumerate([(w, self._ask(w, code)) for w in self.worlds()]):
            try:
                out.append((w, self._value(answer(f, WAIT if not n else 5), not n)))
            except CantDo:
                if not n:
                    raise
        return out

    def ready(self, seconds: float = 20) -> None:
        """Until the page has loaded, or enough of it to go on."""
        until, address = time.monotonic() + seconds, None
        while time.monotonic() < until:
            try:
                state = self.run("document.readyState")
                if (state == "complete" and self.target not in self.browser.loading) or (state == "interactive" and until - time.monotonic() < seconds - 4):
                    if self.address == address and not (self.blank and address in ("", "about:blank")):
                        self.blank = False
                        return
                    address = self.address
            except CantDo:
                if not self.open:
                    raise
            time.sleep(0.03)

    def go(self, address: str) -> None:
        got = self.browser.send("Page.navigate", {"url": address}, self.session, wait=30)
        if got.get("errorText") and got["errorText"] != "net::ERR_ABORTED":  # that one is a download
            raise CantDo("I couldn't open that page. Is the address right, and the internet on?")
        self.ready()

    def back(self) -> bool:
        h = self.browser.send("Page.getNavigationHistory", session=self.session)
        if h["currentIndex"] < 1:
            return False
        self.browser.send("Page.navigateToHistoryEntry", {"entryId": h["entries"][h["currentIndex"] - 1]["id"]}, self.session)
        time.sleep(0.1)
        self.ready()
        return True

    def items(self) -> list[Item]:
        out: list[Item] = []
        for world, got in self.each(f"ultron.look({MOST})"):
            for n, i in enumerate(got["items"] if got else []):
                if len(out) < MOST:
                    out.append(Item(len(out) + 1, i["kind"], i["name"], tuple(i["rect"]), i["password"], i["focused"], i["enabled"], ref=(world, n, i)))
        return out

    def _touch(self, item: Item, code: str) -> None:
        said = self.run(code, item.ref[0])
        if said == "secret":
            raise CantDo("That's a password box, so I'll leave it to you.")
        if said != "ok":
            raise CantDo(f'"{item.name}": {said}.' if said != "gone" else f'"{item.name}" isn\'t on the page any more.')

    def click(self, item: Item) -> None:
        try:
            self._touch(item, f"ultron.click({item.ref[1]})")
        except CantDo as exc:
            if "context" not in str(exc) and "navigated" not in str(exc) and "target closed" not in str(exc).lower():  # the page left at once: it worked
                raise

    def fill(self, item: Item, text: str) -> None:
        self._touch(item, f"ultron.fill({item.ref[1]}, {json.dumps(text)})")

    def press(self, key: str) -> None:
        name, code, letter = KEYS[key]
        if key == "enter":
            try:
                if self.run("ultron.enter()") == "done":
                    return
            except CantDo as exc:
                if "navigated" in str(exc) or "context" in str(exc) or "closed" in str(exc):  # the page left at once: it worked
                    return
                raise
        for kind in ("keyDown", "keyUp"):
            self.browser.send("Input.dispatchKeyEvent", {"type": kind, "key": name, "code": name if name != " " else "Space", "windowsVirtualKeyCode": code,
                                                         **({"text": letter} if letter and kind == "keyDown" else {})}, self.session)

    def text(self) -> str:
        return "\n".join(t for _, t in self.each("ultron.text()") if t)

    def show(self) -> None:
        self.browser.send("Target.activateTarget", {"targetId": self.target})

    def close(self) -> None:
        if self.open:
            self.browser.ask("Target.closeTarget", {"targetId": self.target})


KEYS = {"enter": ("Enter", 13, "\r"), "tab": ("Tab", 9, ""), "esc": ("Escape", 27, ""), "space": (" ", 32, " "), "backspace": ("Backspace", 8, ""), "up": ("ArrowUp", 38, ""), "down": ("ArrowDown", 40, ""),
        "left": ("ArrowLeft", 37, ""), "right": ("ArrowRight", 39, ""), "pageup": ("PageUp", 33, ""), "pagedown": ("PageDown", 34, ""), "home": ("Home", 36, ""), "end": ("End", 35, "")}

_now: Browser | None = None
paused = threading.Event()  # you took the window over: tasks in it wait
_starting = threading.Lock()
POOL = ThreadPoolExecutor(12, thread_name_prefix="pages")


def running() -> Browser | None:
    return _now if _now and not _now.gone else None


def get() -> Browser:
    """The browser, started when it isn't running."""
    global _now
    with _starting:
        if not running():
            if not settings.load()["screen"]:
                raise CantDo("Screen control is switched off in the tray menu, and my browser with it.")
            if _now:
                _now.pipe.close()
            paused.clear()
            _now = Browser()
        return _now


def stop() -> None:
    global _now
    with _starting:
        if _now:
            _now.close()
        _now = None


atexit.register(stop)
