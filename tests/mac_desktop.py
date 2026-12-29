"""Tries Ultron's eyes and hands on a real Mac desktop. It says so when this Mac doesn't allow that, instead of pretending."""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
os.environ["ULTRON_HOME"] = tempfile.mkdtemp()
import ApplicationServices  # noqa: E402

from ultron import dictate, look, mac, pilot, screen  # noqa: E402

run = lambda f: screen.THREAD.submit(f).result()  # noqa: E731
print("macOS", subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip())
if not ApplicationServices.AXIsProcessTrusted():
    print("NOT TESTED: this Mac doesn't allow programs to use the screen.")
    sys.exit(0)


def until(what, seconds=15.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := what():
            return got
        time.sleep(0.2)
    raise AssertionError(f"It took too long. Windows: {[(w.app, w.title) for w in run(desk.windows)]}; log: {log.read_text()!r}")


def ask(task, approved=None, job=None):
    async def emit(_e): pass
    job = job or pilot.Job(task)
    return job, asyncio.run(pilot.Pilot(emit, lambda: False).run(job, approved))


log = Path(os.environ["ULTRON_HOME"], "log")
log.touch()
desk = run(screen.desktop)
app = subprocess.Popen([sys.executable, str(HERE / "mac_app.py"), str(log)])
try:
    win = until(lambda: next((w for w in run(desk.windows) if w.title == "Test form"), None), 30)
    run(lambda: desk.focus(win))
    items = run(lambda: desk.items(win))
    print([(i.kind, i.name, i.password) for i in items])
    text = run(lambda: desk.read(win))
    assert "due on Thursday" in text and "hunter2" not in text + str(run(lambda: desk.boxes(win)))
    assert [i.password for i in items if i.kind == "textbox"] == [False, True]
    job, out = ask("click Export")
    assert out.kind == "done", out
    until(lambda: "clicked Export" in log.read_text())
    job, out = ask("click Delete everything")
    assert out.kind == "ask" and "Delete" not in log.read_text(), "A risky button must wait for a yes"
    ask("", out.step, job)
    until(lambda: "clicked Delete everything" in log.read_text())
    before = run(lambda: desk.rect(win.hwnd))
    run(lambda: desk.place(win, "left"))
    after, area = run(lambda: desk.rect(win.hwnd)), run(desk._screens)[0]
    print("moved from", before, "to", after, "on", area)
    assert abs(after[0] - area[0]) < 6 and after != before
    box = next(i for i in run(lambda: desk.items(win)) if i.kind == "textbox" and not i.password)
    run(lambda: desk.click(box.middle))
    time.sleep(0.4)
    assert dictate.put("Übung नमस्ते 5€! ") == ""
    until(lambda: "text Übung नमस्ते 5€!" in log.read_text())
    run(lambda: desk.press("ctrl+a"))
    run(lambda: desk.type("again"))
    until(lambda: log.read_text().rstrip().endswith("text again"))
    try:
        print("in the picture:", look.read_picture(run(lambda: desk.picture(win)))[:120])
    except screen.CantDo as exc:
        print("NOT TESTED, a picture of the window:", exc)
    run(lambda: desk.close(win))
    until(lambda: not any(w.title == "Test form" for w in run(desk.windows)))
    print("All good on this Mac.", mac.possible())
finally:
    app.kill()
