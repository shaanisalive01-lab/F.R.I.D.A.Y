"""Tries the tab features in the real Zen browser:  zen_desktop.py <path to zen>. On Linux under X11 with at-spi, or on Windows."""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
HOME = Path(tempfile.mkdtemp())
os.environ["ULTRON_HOME"] = str(HOME)
from ultron import brain, jobs, screen, tabs, tools, undo  # noqa: E402
from website import Site  # noqa: E402

run = lambda f, *a: screen.THREAD.submit(f, *a).result()  # noqa: E731
wrong = []


def check(name, fn, want):
    began = time.perf_counter()
    try:
        got = fn()
    except Exception as exc:
        got = f"{type(exc).__name__}: {exc}"
    fine = want(got)
    if not fine:
        wrong.append(name)
    print(f"  {'ok ' if fine else 'NOT'} {name}: {time.perf_counter() - began:.1f} s -> {str(got)[:300]}", flush=True)
    return got


site, profile = Site(), HOME / "zen"
# Typed into new tabs, as you would: Zen puts what other programs open into small windows of its own.
pages = [f"{site.url}/{p}" for p in ("lesson/1?long", "lesson/2?long", "quiz/1", "button", "lesson/4?long")]
profile.mkdir()
(profile / "user.js").write_text("".join(f"user_pref({k}, {v});\n" for k, v in (
    ('"browser.shell.checkDefaultBrowser"', "false"), ('"zen.welcome-screen.seen"', "true"), ('"browser.aboutwelcome.enabled"', "false"), ('"datareporting.policy.dataSubmissionEnabled"', "false"),
    ('"browser.sessionstore.resume_from_crash"', "false"), ('"browser.tabs.warnOnClose"', "false"), ('"app.update.enabled"', "false"))), encoding="utf-8")
app = subprocess.Popen([sys.argv[1], "--no-remote", "--profile", str(profile)], env={**os.environ, "GNOME_ACCESSIBILITY": "1", "MOZ_ENABLE_WAYLAND": "0"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    desk = run(screen.desktop)
    end, there = time.monotonic() + 100, 0.0
    while time.monotonic() < end and not (there and time.monotonic() - there > 4):  # its window has to stay: on the first start it may close and open again
        if not any(w.app in tabs.BROWSERS for w in run(desk.windows)):
            there = 0.0
        elif not there:
            there = time.monotonic()
        time.sleep(0.5)
    print("Zen is there" if there else f"Zen didn't open: it {'is running' if app.poll() is None else f'ended with {app.returncode}'}, windows {[(w.app, w.title) for w in run(desk.windows)]}", flush=True)
    run(desk.focus, run(tabs.browser, desk, ""))
    for address in pages:
        for _ in range(3):  # a slow computer may miss the first letters
            run(desk.press, "ctrl+t")
            time.sleep(0.8)
            run(desk.type, address)
            run(desk.press, "enter")
            end = time.monotonic() + 8
            while time.monotonic() < end and not (there := run(tabs._address, desk, run(desk.find, "")) == address):
                time.sleep(0.3)
            if there:
                break
        else:
            raise SystemExit(f"The test couldn't open {address}")
    print("On screen:", [(w.app, w.title) for w in run(desk.windows)])
    win = run(tabs.browser, desk, "")
    run(desk.focus, win)
    page = run(tabs.look, desk, win)
    print("  the tab in front:", page.address, "|", page.title, "| tabs:", page.tabs, "| play:", page.play and page.play.name)
    if "--list" in sys.argv:
        print([(i.kind, i.name) for i in run(desk.items, win)])

    async def videos():
        async def emit(_e): pass
        jobs.brain = brain.Brain(emit)
        rounds = tabs.Rounds(jobs.Job("test"), "", 0)
        await rounds.once()
        return sorted(rounds.state.values()), rounds.report()

    check("the addresses of the tabs", lambda: tabs.addresses(), lambda got: len(got) >= 5 and sum(site.url.removeprefix("http://") in a for a in got) == 5)
    check("playing the videos", lambda: asyncio.run(videos()), lambda got: isinstance(got, tuple) and got[0].count("playing") == 4 and got[0].count("yours") >= 1)
    check("closing the quiz tab by name", lambda: tabs.close_tabs("quiz"), lambda got: got == "Closed 1 tab.")
    check("closing the others", lambda: tabs.close_tabs("other"), lambda got: str(got).startswith("Closed "))
    check("bringing them back", lambda: undo.undo_last(), lambda got: "back" in str(got))
    time.sleep(3)
    check("half the screen", lambda: tools.arrange_window("left", "zen"), lambda got: got == "Done.")
    # A second window with tabs of its own, minimized: they were left open on 31 December.
    def second():
        run(desk.focus, run(tabs.browser, desk, ""))
        before = {w.hwnd for w in run(desk.windows)}
        run(desk.press, "ctrl+n")
        for _ in range(30):
            time.sleep(0.5)
            if new := next((w for w in run(desk.windows) if w.hwnd not in before and w.app in tabs.BROWSERS), None):
                break
        else:
            return "no second window"
        time.sleep(2)
        run(desk.focus, new)
        for n in (7, 8, 9):
            run(desk.press, "ctrl+t")
            time.sleep(0.8)
            run(desk.type, f"{site.url}/lesson/{n}?long")
            run(desk.press, "enter")
            time.sleep(2)
        run(desk.place, new, "minimize")
        time.sleep(1)
        return [w.title for w in run(desk.windows) if w.app in tabs.BROWSERS]

    check("a second window, minimized", second, lambda got: len(got) == 2)
    check("closing everything", lambda: tabs.close_tabs("all"), lambda got: str(got).startswith("Closed "))  # how many differs: Zen shows the same tabs in both windows
    time.sleep(2)
    check("nothing is left in any window", lambda: [w.title for w in run(desk.windows) if w.app in tabs.BROWSERS and not tabs.EMPTY.fullmatch(w.title)], lambda got: got == [])
    print("  left on screen:", [(w.app, w.title) for w in run(desk.windows)])
    print("All good in Zen." if not wrong else f"Not right in Zen: {', '.join(wrong)}")
finally:
    app.kill()
    site.close()
sys.exit(bool(wrong))
