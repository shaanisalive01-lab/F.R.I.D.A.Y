"""Playing the video in every tab of your browser, as a background job. It needs no AI, so it is quick: it goes to each tab, finds
the player's own button by name and presses play. Later, when you leave the mouse alone, it goes round again: a video that is
over gets its Next button pressed. It only ever presses play and next. Questions, tests and anything else are left to you."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

from ultron import jobs, pilot, screen, settings, undo
from ultron.screen import Item, Stopped, Watch, Window
from ultron.system import CantDo
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
MOST = 120  # tabs
HOURS = 12
AGAIN = 180  # seconds between rounds
ALONE = 45  # seconds without you touching anything before it takes the mouse again
WAIT = 1.0  # makes the tests quick
BROWSERS = {"zen", "zen-browser", "firefox", "librewolf", "waterfox", "floorp", "chrome", "google-chrome", "chromium", "chromium-browser", "msedge", "microsoft-edge",
            "brave", "brave-browser", "opera", "vivaldi", "arc"}
_VIDEO = r"(?: (?:the )?(?:video|lecture|lesson|clip|media))?"
_KEY = r"(?:,? (?:\(\w\)|keyboard shortcut \w))?"
PLAY = re.compile(rf"(?:play|resume){_VIDEO}{_KEY}|(?:start|watch) (?:the )?(?:video|lecture|lesson)", re.I)
PAUSE = re.compile(rf"pause{_VIDEO}{_KEY}", re.I)
OVER = re.compile(rf"(?:replay|watch again|play again|restart){_VIDEO}{_KEY}", re.I)
NEXT = re.compile(r"(?:go to )?(?:the )?next(?: (?:video|lesson|lecture|item|up|chapter|page))?(?: ?[→›»>])?", re.I)
PRESSED = {"button", "link", "image", "item", "menu item"}


@dataclass
class Page:
    address: str
    title: str
    play: Item | None = None
    pause: Item | None = None
    over: Item | None = None
    next: Item | None = None
    tabs: int = 0  # how many the browser shows

    @property
    def key(self) -> str:
        """Which tab this is."""
        return self.address or self.title

    def same(self, other: Page) -> bool:
        """A browser doesn't always give the address the first time it is asked."""
        return self.address == other.address if self.address and other.address else self.title == other.title

    @property
    def known(self) -> bool:
        return bool(self.play or self.pause or self.over)


def inside(items: list[Item]) -> list[Item]:
    """What belongs to the page, not to the browser: Zen has a play button of its own in the sidebar."""
    size = lambda i: (i.rect[2] - i.rect[0]) * (i.rect[3] - i.rect[1])  # noqa: E731
    page = max((i for i in items if i.kind == "document"), key=size, default=None)
    if not page:
        return items
    l, t, r, b = page.rect
    return [i for i in items if l <= i.middle[0] <= r and t <= i.middle[1] <= b]


def _address(desk: Any, win: Window) -> str:
    try:
        return desk.address(win) if hasattr(desk, "address") else ""
    except Exception:  # then the address bar has to do
        return ""


def look(desk: Any, win: Window) -> Page:
    items = desk.items(win, 1500)
    address = _address(desk, win) or next((text for box, text in desk.boxes(win) if re.search(r"address|url|search with", box.name, re.I) and "." in text), "")
    page = Page(address.strip(), win.title, tabs=sum(i.kind == "tab" for i in items))
    usable = [i for i in inside(items) if i.enabled and i.kind in PRESSED]
    size = lambda i: (i.rect[2] - i.rect[0]) * (i.rect[3] - i.rect[1])  # noqa: E731
    for name, words in (("play", PLAY), ("pause", PAUSE), ("over", OVER), ("next", NEXT)):
        setattr(page, name, max((i for i in usable if words.fullmatch(i.name.strip())), key=size, default=None))
    return page


def own(desk: Any, win: Window) -> bool:
    """Ultron's own browser, which "my tabs" never means."""
    from ultron.browser import running

    return bool((b := running()) and hasattr(desk, "pid") and desk.pid(win) == b.pipe.pid)


def browser(desk: Any, name: str = "") -> Window:
    """The browser you name, or the one nearest to the front."""
    if name:
        win = desk.find(name)
        if own(desk, win):
            win = next((w for w in desk.windows() if w.app == win.app and not own(desk, w)), None)
            if not win:
                raise ToolError(f"The only {name} window open is my own.")
        if win.app not in BROWSERS:
            raise ToolError(f"{name} isn't a browser I know.")
        return win
    win = next((w for w in desk.windows() if w.app in BROWSERS and not own(desk, w)), None)
    if not win:
        raise ToolError("I don't see a browser window. Open the one with your tabs first.")
    return win


class Rounds:
    """One browser window with many tabs."""

    def __init__(self, job: jobs.Job, name: str, count: int) -> None:
        self.job, self.name, self.count = job, name, count
        self.win: Window | None = None
        self.state: dict[str, str] = {}  # which tab -> playing, over, yours
        self.titles: dict[str, str] = {}
        self.seen = 0

    async def _on(self, fn: Any, *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(screen.THREAD, lambda: fn(*args))

    async def _look(self, desk: Any) -> Page:
        """A tab that was asleep needs a moment before it shows its player."""
        for n in range(5):
            win = await self._on(desk.find, "")
            if win.hwnd != self.win.hwnd:
                raise Stopped("Another window came to the front.")
            self.win = win
            page = await self._on(look, desk, win)
            if page.known or pilot.OFF_TITLE.search(win.title):
                break
            await asyncio.sleep(0.5 * WAIT)
        return page

    async def _press(self, desk: Any, watch: Watch, item: Item, mouse: bool = False) -> None:
        await jobs.brain.emit({"type": "pointer", "x": item.middle[0], "y": item.middle[1]})
        await self._on(watch.act, screen.tap, desk, item, False, False, mouse)

    async def _tab(self, desk: Any, watch: Watch) -> tuple[Page, str]:
        page = await self._look(desk)
        if pilot.OFF_TITLE.search(page.title):  # banking and passwords: not even read further
            return page, "yours"
        found = page
        if page.over and not page.pause:
            if not page.next:
                return page, "over"
            await self._press(desk, watch, page.next)
            await asyncio.sleep(2.5 * WAIT)
            found = await self._look(desk)
            page = Page(found.address, found.title)
            if found.over and not found.pause:  # it didn't go anywhere, or that one was watched before
                return page, "over"
        if found.pause:
            return page, "playing"
        if not found.play:
            return page, "yours"
        for mouse in (False, True):  # some players only listen to a real mouse
            await self._press(desk, watch, found.play, mouse)
            for _ in range(4):
                await asyncio.sleep(0.25 * WAIT)
                after = await self._on(look, desk, await self._on(desk.find, ""))
                if after.pause or not after.play:  # players hide their buttons once they run
                    return page, "playing"
            found = after
        return page, "yours"  # it was pressed, and still asks to be played

    async def once(self) -> bool:
        """Every tab once. False when you needed the computer yourself."""
        self.job.aside, self.job.hands = False, True
        try:
            async with pilot.HANDS:
                desk = await self._on(screen.desktop)
                self.win = self.win or await self._on(browser, desk, self.name)
                await self._on(desk.focus, self.win)
                with await self._on(Watch, desk) as watch:
                    return await self._round(desk, watch)
        finally:
            self.job.hands = False
            await jobs.brain.emit({"type": "driving", "text": ""})

    async def _round(self, desk: Any, watch: Watch) -> bool:
        state, titles, first = {}, {}, None
        of = self.count or self.seen
        for n in range(self.count or MOST):
            if watch.why:
                raise Stopped(watch.why)
            if self.job.aside:
                return False
            if n:
                await self._on(watch.act, desk.press, "ctrl+pagedown")
                await asyncio.sleep(0.3 * WAIT)
            await jobs.brain.emit({"type": "driving", "text": f"Tab {n + 1}" + (f" of {of}" if of else ""), "step": n + 1, "esc": True})
            if n and not self.count and first.same(await self._on(look, desk, await self._on(desk.find, ""))):
                break  # all the way round
            page, how = await self._tab(desk, watch)
            first = first or page
            key = page.key if page.key not in state else f"{page.key} ({n + 1})"  # the same page open twice
            state[key], titles[key] = how, page.title
            await self.job.tell("Starting videos", n + 1, of)
        else:
            await self._on(watch.act, desk.press, "ctrl+pagedown")  # back to where it began
        self.state, self.titles, self.seen = state, titles, len(state)
        return True

    def report(self) -> str:
        n = Counter(self.state.values())
        said = [f"I went through {self.seen} tab{'s' * (self.seen != 1)}."]
        if n["playing"]:
            said.append(f"{n['playing']} video{'s are' if n['playing'] != 1 else ' is'} playing.")
        if n["over"]:
            said.append(f"{n['over']} {'are' if n['over'] != 1 else 'is'} finished.")
        if n["yours"]:
            names = [re.split(r" [-—|] ", self.titles[k])[0][:50] for k, v in self.state.items() if v == "yours"]
            said.append(f"{n['yours']} {'need' if n['yours'] != 1 else 'needs'} you, because I found no video I could play: {', '.join(names[:4])}"
                        + (f" and {len(names) - 4} more." if len(names) > 4 else "."))
        return " ".join(said)


async def play(job: jobs.Job, name: str, count: int) -> str:
    rounds, until, told = Rounds(job, name, count), time.monotonic() + HOURS * 3600, False
    while time.monotonic() < until:
        try:
            whole = await rounds.once()
        except Stopped as exc:
            if "Esc" in str(exc):
                return "Stopped. The videos that were playing go on."
            whole = False  # you took the mouse: go on when you leave it alone
        if whole:
            n = Counter(rounds.state.values())
            if not n["playing"]:
                return rounds.report()
            if not told:
                told = True
                await job.say(rounds.report() + " I'll look again when you're away from the mouse.")
        n = Counter(rounds.state.values())
        await job.tell(f"{n['playing']} playing" if told else "Waiting until you leave the mouse alone", n["over"], len(rounds.state))
        await asyncio.sleep((AGAIN if whole else 5) * WAIT)
        desk = await rounds._on(screen.desktop)
        while not jobs.brain.idle or await rounds._on(desk.idle) < ALONE * WAIT:
            await asyncio.sleep(5 * WAIT)
    return f"I stopped after {HOURS} hours. {rounds.report()}"


@tool("Press play on the video in every tab of the browser, in the background, and go on to the next video when one is over. For 'play the videos in all my tabs'. "
      "It only presses play and next: never use it for quizzes, tests or assignments. tabs is how many there are, if they said so.",
      {"tabs": "number?", "browser": "string?"}, effect=True)
def play_tabs(tabs: float = 0, browser: str = "") -> str:
    if not settings.load()["screen"]:
        raise ToolError("Screen control is switched off in the tray menu.")

    def ready() -> None:
        desk = screen.desktop()
        if not getattr(desk, "ESC", True):
            raise CantDo("On Wayland I can't switch tabs. Log in with an X11 session for this.")
        globals()["browser"](desk, browser)

    screen.THREAD.submit(ready).result()
    jobs.start("Playing your tabs", lambda job: play(job, browser, min(MOST, int(tabs))))
    return "Starting the videos in your tabs. Leave the mouse alone for a moment, or press Esc twice to stop."


# -- closing them -----------------------------------------------------------------

AWAY = "Another window came to the front."
halt = threading.Event()  # you said something new: stop where it is
EMPTY = re.compile(r"(?:new tab|blank page|about:blank|start page|zen browser|zen|mozilla firefox|firefox|google chrome|chrome|microsoft edge|brave|)(?: [-—] .{0,40})?", re.I)


def _on(fn: Any, *args: Any) -> Any:
    return screen.THREAD.submit(fn, *args).result()


def _close(desk: Any, watch: Watch, win: Window, wanted: Any, most: int) -> tuple[int, str]:
    """Close what is wanted in this window. Returns how many, and why it stopped early. One that won't close is left, and it goes on with the rest."""
    closed, stuck, kept, since, refused = 0, 0, None, 0, set()
    left = lambda: f"{len(refused)} won't close: pinned, or asking whether you want to leave." if refused else ""  # noqa: E731
    for _ in range(3 * MOST):
        if halt.is_set() or watch.why:
            return closed, watch.why or "Stopped."
        if closed >= most:
            return closed, left()
        now = _on(desk.find, "")
        if now.hwnd != win.hwnd:  # never close anything in another window
            still = any(w.hwnd == win.hwnd for w in _on(desk.windows))
            return closed, AWAY if still else left()
        page = _on(look, desk, now)
        if page.key in refused or not wanted(page):
            if kept and page.same(kept) and closed == since:
                return closed, left()  # all the way round without finding another
            if not kept or page.same(kept):
                kept, since = kept or page, closed
            _on(watch.act, desk.press, "ctrl+pagedown")
            time.sleep(0.15 * WAIT)
            continue
        blank, count = bool(EMPTY.fullmatch(page.title.strip()) and not page.address), page.tabs
        _on(watch.act, desk.press, "ctrl+w")
        for _wait in range(6):  # until it is really gone
            time.sleep(0.1 * WAIT)
            if not any(w.hwnd == win.hwnd for w in _on(desk.windows)):
                return closed + (not blank), left()  # that was the last one, and the browser closed with it
            after = _on(desk.find, "")
            if after.hwnd != win.hwnd or after.title != page.title:
                break
            new = _on(look, desk, after)
            if new.address != page.address or new.tabs != count:
                break
        else:
            if blank:
                return closed, left()  # Zen stays open with nothing in it
            stuck += 1
            if stuck >= 2:
                refused.add(page.key)
                stuck = 0
            continue
        closed, stuck = closed + (not blank), 0
    return closed, left()


def addresses(name: str = "", count: int = 0) -> list[str]:
    """The address of every tab in your browser, read one by one."""
    halt.clear()
    desk = _on(screen.desktop)
    if not getattr(desk, "ESC", True):
        raise CantDo("On Wayland I can't switch tabs, so I can't read their addresses.")
    win, out, first = _on(browser, desk, name), [], None
    _on(desk.focus, win)
    with _on(Watch, desk) as watch:
        for n in range(count or MOST):
            if halt.is_set() or watch.why:
                raise ToolError(watch.why or "Stopped.")
            for _ in range(5):
                now = _on(desk.find, "")
                if now.hwnd != win.hwnd:
                    raise ToolError("Another window came to the front.")
                page = _on(look, desk, now)
                if page.address:
                    break
                time.sleep(0.2 * WAIT)
            if first and not count and page.same(first):
                break
            first = first or page
            if page.address and not pilot.OFF_TITLE.search(page.title):
                out.append(page.address if "://" in page.address else f"https://{page.address}")
            _on(watch.act, desk.press, "ctrl+pagedown")
            time.sleep(0.15 * WAIT)
    return list(dict.fromkeys(out))


@tool("Close browser tabs, straight away and without asking. which is all, this, other (all but the one in front), or words from the title or address of the ones to close, e.g. youtube. "
      "All looks in every window of the browser. browser is only for a named browser. count is only for 'close 3 tabs'.", {"which": "string", "browser": "string?", "count": "number?"}, effect=True)
def close_tabs(which: str = "all", browser: str = "", count: float = 0) -> str:
    if not settings.load()["screen"]:
        raise ToolError("Screen control is switched off in the tray menu.")
    which, find = which.strip().lower(), globals()["browser"]
    halt.clear()
    desk = _on(screen.desktop)
    if not getattr(desk, "ESC", True):
        raise CantDo("On Wayland I can't press keys, so I can't close tabs. Log in with an X11 session for this.")
    win = _on(find, desk, browser)
    _on(desk.focus, win)
    front, total, why, last = _on(look, desk, _on(desk.find, "")), 0, "", (win, 0)
    most = int(count) or (1 if which == "this" else 3 * MOST)
    wanted = {"all": lambda p: True, "this": lambda p: True, "other": lambda p: not p.same(front)}.get(
        which, lambda p: which in f"{p.title} {p.address}".lower())
    # All its windows, also behind others or minimized. "This", "other" and "3 tabs" are about the one in front.
    todo = [win] if which in ("this", "other") or count else [win, *(w for w in _on(desk.windows) if w.app == win.app and w.hwnd != win.hwnd and not _on(own, desk, w))]
    whys = []
    with _on(Watch, desk) as watch:
        for win in todo:
            for _again in range(2):  # a window that is just closing, or a question that came up, may get in the way once
                n = 0
                try:
                    if not any(w.hwnd == win.hwnd for w in _on(desk.windows)):
                        break
                    _on(desk.focus, win)
                    n, why = _close(desk, watch, win, wanted, most - total)
                except Stopped as exc:
                    why = str(exc)
                except CantDo as exc:
                    why = str(exc)
                except Exception:  # the browser broke off while it was being read
                    log.warning("Closing tabs in one window failed", exc_info=True)
                    why = "One window stopped answering me."
                total += n
                last = (win, n) if n else last
                if not why or watch.why or halt.is_set() or total >= most or "won't close" in why:
                    break
            if watch.why or halt.is_set():
                whys = [watch.why or why or "Stopped."]
                break
            whys += [why] if why else []
            if total >= most:
                break
    why, (win, here) = " ".join(dict.fromkeys(whys)), last
    if here and any(w.hwnd == win.hwnd for w in _on(desk.windows)):
        def back() -> None:
            _on(desk.focus, win)
            for _ in range(here):
                _on(desk.press, "ctrl+shift+t")
                time.sleep(0.15 * WAIT)

        undo.can(f"{here} tab{'s are' if here != 1 else ' is'} back", back)
    if not total:
        raise ToolError(why or ("There's nothing to close." if which in ("all", "this", "other") else f"I found no tab about {which}."))
    return f"Closed {total} tab{'s' * (total != 1)}." + (f" {why}" if why else "")
