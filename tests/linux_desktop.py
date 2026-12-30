"""Tries Ultron's eyes and hands on a real Linux desktop, with the Python inside the finished app:

    xvfb-run -a dbus-run-session -- sh -c 'openbox & sleep 1; python tests/linux_desktop.py'

On Wayland it checks the smaller set that is possible there. Needs a window manager, GTK for the system's Python and Tesseract."""

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["ULTRON_HOME"] = tempfile.mkdtemp()
from ultron import linux, look, pilot, screen, spoken  # noqa: E402, F401
from ultron.system import CantDo  # noqa: E402

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
PYTHON = next(p for p in ("/usr/bin/python3", *sorted(map(str, Path("/usr/bin").glob("python3.1?")))) if shutil.which(p) and
              subprocess.run([p, "-c", "import gi"], capture_output=True).returncode == 0)
run = lambda f: screen.THREAD.submit(f).result()  # noqa: E731


def ask(task: str, approved=None, job=None):
    """The real rules, without any AI: a clear click doesn't need one."""
    async def emit(_e): pass
    job = job or pilot.Job(task)
    return job, asyncio.run(pilot.Pilot(emit, lambda: False).run(job, approved))


def refused(fn) -> bool:
    try:
        fn()
    except CantDo as exc:
        print("  as it should:", exc)
        return True
    return False


def try_app(version: str) -> None:
    log = Path(os.environ["ULTRON_HOME"], f"log{version}")
    log.touch()
    app = subprocess.Popen([PYTHON, str(HERE / "linux_app.py"), version, str(log)], stderr=subprocess.DEVNULL)
    try:
        desk = run(screen.desktop)
        for _ in range(40):
            time.sleep(0.25)
            if any(w.title == "Test form" for w in run(desk.windows)):
                break
        time.sleep(0.7)
        win = run(lambda: desk.find("test form"))
        items, text = run(lambda: desk.items(win)), run(lambda: desk.read(win))
        print(f"GTK {version}, {type(desk).__mro__[1].__name__}: {[(i.kind, i.name[:20]) for i in items]}")
        if "due on Thursday" not in text:  # an old GTK 4 tells next to nothing: what you get then is what the picture says
            assert not items and version == "4.0", (text, items)
            if linux.wayland():
                print("  this app can't be read on Wayland")
                return
            for _ in range(8):  # a busy computer may still be drawing the window
                text = look.look_at_screen()
                if "due on Thursday" in text:
                    break
                time.sleep(0.5)
            print("  read from the picture")
        assert "due on Thursday" in text and "hunter2" not in text + str(run(lambda: desk.boxes(win)))
        places = bool(items)
        if not places:  # an older GTK 4 doesn't say where anything is: then it goes by the picture, which only X11 gives
            print("  no places, so it goes by the picture")
            assert version == "4.0"
            if linux.wayland():
                return
        else:
            assert [i.password for i in items if i.kind == "textbox"] == [False, True]
        out = ask("click Export")[1]
        assert out.kind == "done", out
        time.sleep(0.3)
        assert "clicked Export" in log.read_text()
        job, out = ask("click Delete everything")
        assert out.kind == "ask" and "Delete" not in log.read_text(), "A risky button must wait for a yes"
        job, out = ask("", out.step, job)
        time.sleep(0.3)
        assert out.kind == "done" and "clicked Delete everything" in log.read_text()
        if not places:
            return
        box = next(i for i in run(lambda: desk.items(win)) if i.kind == "textbox")
        run(lambda: desk.click(box.middle))
        time.sleep(0.2)
        run(lambda: desk.type("Übung नमस्ते 5€!"))
        time.sleep(0.4)
        assert "text Übung नमस्ते 5€!" in log.read_text(), log.read_text()[-200:]
        if linux.wayland():
            assert refused(lambda: run(lambda: desk.place(win, "left"))) and refused(lambda: run(lambda: desk.press("enter")))
            return
        x11(desk, win)
        run(lambda: desk.close(win))
        app.wait(5)
    finally:
        app.kill()


def holding(desk) -> None:
    """The key for dictation, alone and as part of a shortcut."""
    from ultron import dictate

    said, code, c = [], desk.d.keysym_to_keycode(desk.XK.XK_Control_R), desk.d.keysym_to_keycode(desk.XK.XK_c)
    hold = dictate.Hold(type("V", (), {"dictate": lambda s, what: said.append(what)})())
    for other in (False, True):
        run(lambda: desk._fake(desk.X.KeyPress, code))
        began = time.monotonic()
        while time.monotonic() - began < 0.4:
            hold.look(desk, "right ctrl", time.monotonic())
            time.sleep(0.01)
        if other:
            run(lambda: desk._fake(desk.X.KeyPress, c))
            time.sleep(0.05)
            hold.look(desk, "right ctrl", time.monotonic())
            run(lambda: desk._fake(desk.X.KeyRelease, c))
        run(lambda: desk._fake(desk.X.KeyRelease, code))
        time.sleep(0.05)
        hold.look(desk, "right ctrl", time.monotonic())
    assert said == ["start", "stop", "start", "cancel"], said


def pictures(win) -> None:
    """Buttons with only a picture on them."""
    log = Path(os.environ["ULTRON_HOME"], "log3.0")
    began = time.perf_counter()
    seen = [i.name for i in run(lambda: look.add_seen(desk_now(), win, desk_now().items(win))) if i.name.endswith(" icon")]
    print(f"  pictures on buttons: {seen}, {1000 * (time.perf_counter() - began):.0f} ms")
    assert seen == ["search icon", "delete icon"]
    assert ask("click the search icon")[1].kind == "done"
    job, out = ask("click the delete icon")
    assert out.kind == "ask" and "trash" not in log.read_text(), "a bin must wait for a yes"
    ask("", out.step, job)
    time.sleep(0.4)
    assert "clicked the search picture" in log.read_text() and "clicked the trash picture" in log.read_text()


def desk_now():
    return screen.desktop()


def x11(desk, win) -> None:
    holding(desk)
    if sys.argv[1:] != ["4.0"] and os.path.exists(Path(os.environ["ULTRON_HOME"], "log3.0")) and "4.0" not in win.title:
        pictures(win) if any(i for i in getattr(desk, "unnamed", [])) else print("  this app says nothing about its picture buttons")
    before = run(lambda: desk.rect(win.hwnd))
    run(lambda: desk.place(win, "left"))
    time.sleep(0.4)
    l, _t, r, _b = run(lambda: desk.rect(win.hwnd))
    wide = run(desk._screens)[0]
    assert (l, r) != (before[0], before[2]) and abs(l - wide[0]) < 5 and abs(r - (wide[0] + wide[2]) / 2) < 8, (l, r, wide)
    seen = look.read_picture(run(lambda: desk.picture(win)))
    assert "Export" in seen and "hunter2" not in seen, seen
    assert "Export" in look.point_at("export")
    at = next(i for i in run(lambda: desk.items(win)) if i.name == "Export")
    x, y = desk.pointer()
    assert at.rect[0] <= x <= at.rect[2] and at.rect[1] <= y <= at.rect[3]
    drawn = look.add_seen(desk, win, [])  # an app that doesn't describe itself
    place = next(i for i in drawn if "Export" in i.name).middle
    assert at.rect[1] <= place[1] <= at.rect[3], (place, at.rect)
    run(lambda: desk.place(win, "minimize"))
    time.sleep(0.4)
    assert run(lambda: desk._hidden(win.hwnd))
    run(lambda: desk.focus(win))
    assert run(lambda: desk.find("")).title == "Test form" and not desk.busy_screen()
    if shutil.which("xterm"):
        term = subprocess.Popen(["xterm"], stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        assert refused(lambda: pilot.allowed_window(run(lambda: desk.find("xterm")))), "Terminals are off limits"
        term.kill()


def own_browser() -> None:
    """Hiding and showing Ultron's own browser needs a real window manager."""
    from ultron import browser, errands
    from website import Site

    if linux.wayland() or not browser.find():
        return
    if os.geteuid() == 0:
        browser.EXTRA.append("--no-sandbox")
    site, errands.LOCAL = Site(), True
    try:
        errands.open_here(f"{site.url}/form")
        state = lambda: browser.get().send("Browser.getWindowForTarget", {"targetId": next(iter(browser.get().targets))})["bounds"]["windowState"]  # noqa: E731
        for how, want in (("hide", "minimized"), ("show", "normal")):
            errands.own_browser(how)
            for _ in range(50):
                if state() == want:
                    break
                time.sleep(0.1)
            assert state() == want, how
        print("Its own browser:", browser.get().name)
    finally:
        browser.stop()
        site.close()


assert screen.AVAILABLE
for v in sys.argv[1:] or ("3.0", "4.0"):
    try_app(v)
own_browser()
assert linux.copy("Übung")
print("All good.")
