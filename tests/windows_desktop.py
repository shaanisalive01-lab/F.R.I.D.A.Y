"""Tries Ultron's eyes and hands on a real Windows desktop: a small form, two windows side by side, and real tabs in Edge."""

import functools
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path(tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).parent))
os.environ["ULTRON_HOME"] = str(HOME)
import asyncio  # noqa: E402

from ultron import brain, jobs, quick, screen, tabs, tools, undo  # noqa: E402

run = lambda f, *a: screen.THREAD.submit(f, *a).result()  # noqa: E731
LOG = HOME / "log.txt"
FORM = rf"""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form; $f.Text = 'Test form'; $f.Width = 500; $f.Height = 300
$log = {{ param($t) for ($k = 0; $k -lt 100; $k++) {{ try {{  # shared with who reads it, and once more when it is taken for a moment
  $s = [IO.File]::Open('{LOG}', 'Append', 'Write', 'ReadWrite'); $w = New-Object IO.StreamWriter($s, (New-Object Text.UTF8Encoding $false)); $w.WriteLine($t); $w.Close(); break }} catch {{ Start-Sleep -Milliseconds 20 }} }} }}
$b = New-Object Windows.Forms.Button; $b.Text = 'Export'; $b.Top = 20; $b.Left = 20; $b.Add_Click({{ & $log 'clicked Export' }})
$q = New-Object Windows.Forms.Button; $q.Text = 'Ask me'; $q.Top = 60; $q.Left = 20; $q.Add_Click({{ & $log 'asked'; [Windows.Forms.MessageBox]::Show('Really?', 'Question') }})
$c = New-Object Windows.Forms.CheckBox; $c.Text = 'Remember this'; $c.Top = 100; $c.Left = 20; $c.Width = 200; $c.Add_CheckedChanged({{ & $log 'ticked' }})
$t = New-Object Windows.Forms.TextBox; $t.AccessibleName = 'Note'; $t.Top = 140; $t.Left = 20; $t.Width = 300; $t.Add_TextChanged({{ & $log ('text ' + $t.Text) }})
$n = 0; foreach ($p in 'search', 'trash') {{ $i = New-Object Windows.Forms.Button; $i.Image = [Drawing.Image]::FromFile('{Path(__file__).resolve().parent}\' + $p + '.png'); $i.Tag = $p; $i.Top = 180; $i.Left = 20 + 60 * $n; $i.Width = 44; $i.Height = 40; $i.Add_Click({{ & $log ('clicked the ' + $this.Tag + ' picture') }}); $f.Controls.Add($i); $n++ }}
$f.Controls.AddRange(@($b, $q, $c, $t)); [Windows.Forms.Application]::Run($f)
"""


def read_log() -> str:
    try:
        return log()
    except OSError as exc:
        return f"can't be read: {exc}"


def log() -> str:
    return LOG.read_text(encoding="utf-8-sig") if LOG.exists() else ""


def until(what, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if got := what():
                return got
        except Exception as exc:
            last = exc  # noqa: F841
        time.sleep(0.2)
    raise AssertionError(f"It took too long. Windows: {[(w.app, w.title) for w in run(screen.desktop().windows)]}; log: {read_log()!r}")


def timed(name, fn, *args):
    began = time.perf_counter()
    out = fn(*args)
    print(f"  {name}: {1000 * (time.perf_counter() - began):.0f} ms -> {out}", flush=True)
    return out


def form(desk) -> None:
    (HOME / "form.ps1").write_text(FORM, encoding="utf-8-sig")
    app = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-STA", "-File", str(HOME / "form.ps1")], creationflags=0x08000000)
    try:
        win = until(lambda: next((w for w in run(desk.windows) if w.title == "Test form"), None), 40)
        run(desk.focus, win)
        items = timed("reading the form", run, desk.items, win)
        thing = {i.name: i for i in items}
        before = desk.pointer()
        assert timed("pressing directly", run, screen.tap, desk, thing["Export"]) == "direct"
        until(lambda: "clicked Export" in log())
        assert run(screen.tap, desk, thing["Remember this"]) == "direct"
        until(lambda: "ticked" in log())
        assert desk.pointer() == before, "your mouse must stay where it is"
        assert timed("a button that opens a question", run, screen.tap, desk, thing["Ask me"]) == "direct"
        until(lambda: "asked" in log())
        question = until(lambda: next((w for w in run(desk.windows) if w.title == "Question"), None))
        run(desk.close, question)
        until(lambda: not any(w.title == "Question" for w in run(desk.windows)))
        run(desk.focus, win)
        timed("pressing with the mouse", run, functools.partial(screen.tap, desk, thing["Note"]))
        time.sleep(0.2)
        said = "Übung नमस्ते 5€! The quick brown fox jumps over the lazy dog, twice and then once more."
        timed(f"typing {len(said)} letters", run, desk.type, said)
        until(lambda: f"text {said}" in log())
        whole_plan(desk)
        holding(desk)
        pictures(desk, win)  # last: pressing them takes the focus out of the box that is dictated into
        run(desk.close, win)
    finally:
        app.kill()


def whole_plan(desk) -> None:
    """Several steps from one answer, as the AI gives them, carried out on the real form. Then the cursor is back in the box."""
    import json

    from ultron import llm, pilot

    asked, real = [], llm.chat

    async def chat(messages, *_a, **_k):
        asked.append(messages[-1]["content"])
        plan = {"steps": [{"do": "type", "on": "Note", "text": "milk and eggs"}, {"do": "click", "on": "Export"}, {"do": "click", "on": "Remember this"}, {"do": "click", "on": "Note"}], "complete": True, "summary": "All done."}
        return {"content": "", "model": "x", "tool_calls": [{"id": "1", "function": {"name": "do", "arguments": json.dumps(plan)}}]}

    async def quiet(_e): pass

    task = pilot.Job("write milk and eggs, export it and tick remember")
    refused = asyncio.run(pilot.Pilot(quiet, lambda: False).run(task))
    assert refused.kind == "failed" and "don't touch" in refused.text and not asked, "this form runs in PowerShell, and that is a terminal"
    waits = run(lambda: getattr(desk._automation(), "TransactionTimeout", None))
    print("  a busy app gets", waits, "ms to answer")
    assert waits == screen.PATIENT
    llm.chat, before = chat, log()
    pilot.OFF_LIMITS.discard("powershell")  # now it stands for any other app
    try:
        out = timed("a plan of four steps", lambda: asyncio.run(pilot.Pilot(quiet, lambda: False).run(pilot.Job("write milk and eggs, export it and tick remember"))))
    finally:
        llm.chat = real
        pilot.OFF_LIMITS.add("powershell")
    until(lambda: "ticked" in log()[len(before):])
    new = log()[len(before):]
    assert out.kind == "done" and len(asked) == 1, (out, asked)
    assert "text milk and eggs\n" in new and "clicked Export" in new, new
    assert "contains:" in asked[0] and "quick brown fox" in asked[0], "it has to see what is in the box"


def pictures(desk, win) -> None:
    """Buttons with only a picture on them."""
    from ultron import look, pilot

    items = timed("reading the pictures on buttons", run, lambda: [i for i in look.add_seen(desk, win, desk.items(win)) if i.name.endswith(" icon")])
    assert [i.name for i in items] == ["search icon", "delete icon"], items
    assert not pilot.risky(items[0]) and pilot.risky(items[1]), "a bin must wait for a yes"
    run(screen.tap, desk, items[0])
    until(lambda: "clicked the search picture" in log())


def holding(desk) -> None:
    """The key for dictation, and what is said goes into the box."""
    from ultron import dictate

    said = []
    hold = dictate.Hold(type("V", (), {"dictate": lambda s, what: said.append(what)})())
    key = lambda vk, up: desk.u.keybd_event(vk, 0, 1 | (2 if up else 0), 0)  # noqa: E731
    try:
        for what in ("alone", "with C"):
            key(0xA3, False)
            began = time.monotonic()
            while time.monotonic() - began < 0.5:
                if what == "with C" and time.monotonic() - began > 0.3:
                    key(0x43, False)
                hold.look(desk, "right ctrl", time.monotonic())
                time.sleep(0.01)
            key(0x43, True)
            key(0xA3, True)
            time.sleep(0.05)
            hold.look(desk, "right ctrl", time.monotonic())
    finally:
        key(0xA3, True)
    print("  holding right Ctrl:", said)
    assert said == ["start", "stop", "start", "cancel"]
    began = time.perf_counter()
    for _ in range(100):
        desk.other_keys("right ctrl")
    print(f"  looking at every key: {10 * (time.perf_counter() - began):.2f} ms")
    assert "don't touch" in dictate.put("Dictated text. ") and "Dictated" not in log(), "this form runs in PowerShell, and that is a terminal"
    dictate.pilot.OFF_LIMITS.discard("powershell")  # now it stands for any other app
    try:
        assert dictate.put("Dictated text. ") == ""
    finally:
        dictate.pilot.OFF_LIMITS.add("powershell")
    until(lambda: "Dictated text." in log())


def browser(desk) -> None:
    site = HOME / "site"
    site.mkdir()
    for n in range(1, 6):
        body = "<button>Submit quiz</button><button>Next</button>" if n == 4 else (
            "<button style='margin:90px;width:200px;height:60px' onclick=\"this.textContent=this.textContent=='Play'?'Pause':'Play'\">Play</button>")
        (site / f"{n}.html").write_text(f"<!doctype html><title>Lesson {n} - My Course</title><h1>Lesson {n}</h1>{body}", encoding="utf-8")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_a): pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    edge = next(p for p in (Path(os.environ[k]) / "Microsoft/Edge/Application/msedge.exe" for k in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())
    subprocess.Popen([str(edge), "--no-first-run", "--no-default-browser-check", f"--user-data-dir={HOME / 'edge'}", *(f"http://127.0.0.1:{server.server_port}/{n}.html" for n in range(1, 6))])
    note = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-Command", "Add-Type -AssemblyName System.Windows.Forms; $f=New-Object Windows.Forms.Form; $f.Text='Claude'; [Windows.Forms.Application]::Run($f)"], creationflags=0x08000000)
    try:
        win = until(lambda: next((w for w in run(desk.windows) if w.app == "msedge" and "Lesson" in w.title), None), 60)
        until(lambda: next((w for w in run(desk.windows) if w.title == "Claude"), None), 40)
        time.sleep(3)
        assert timed("split screen", tools.arrange_window, "side by side", "edge", "claude") == "Side by side."
        area = run(desk._work, desk.u.MonitorFromWindow(win.hwnd, 2))
        l, r = run(desk.rect, win.hwnd), run(desk.rect, next(w.hwnd for w in run(desk.windows) if w.title == "Claude"))
        print("  ", l, r, "of", area)
        assert abs(l[0] - area[0]) <= 4 and abs(l[2] - r[0]) <= 8 and abs(r[2] - area[2]) <= 8

        async def emit(_e): pass

        async def videos():
            jobs.brain = brain.Brain(emit)
            rounds = tabs.Rounds(jobs.Job("test"), "", 0)
            began = time.perf_counter()
            assert await rounds.once(), "it was interrupted"
            print(f"  playing 5 tabs: {time.perf_counter() - began:.1f} s. {rounds.report()}")
            assert sorted(rounds.state.values()) == ["playing"] * 4 + ["yours"], rounds.state

        asyncio.run(videos())
        assert timed("a shortcut", quick.shortcut, "zoom in") == "Done."
        assert timed("closing the others", tabs.close_tabs, "other") == "Closed 4 tabs."
        undo.undo_last()
        time.sleep(3)
        # A second window with tabs, minimized: those were left open on 31 December.
        subprocess.Popen([str(edge), f"--user-data-dir={HOME / 'edge'}", "--new-window", *(f"http://127.0.0.1:{server.server_port}/{n}.html" for n in (1, 2, 3))])
        both = until(lambda: (got := [w for w in run(desk.windows) if w.app == "msedge" and "Lesson" in w.title]) and len(got) == 2 and got, 30)
        time.sleep(3)
        run(desk.place, both[0], "minimize")
        assert run(desk.minimized, both[0]) and not run(desk.minimized, both[1])
        assert timed("closing all, in two windows", tabs.close_tabs, "all") == "Closed 8 tabs."
        until(lambda: not any(w.app == "msedge" for w in run(desk.windows)))
        assert any(w.title == "Claude" for w in run(desk.windows)), "the window behind must stay"
    finally:
        note.kill()
        subprocess.run(["taskkill", "/im", "msedge.exe", "/f"], capture_output=True)


def own_browser(desk) -> None:
    """A browser of its own: Edge without any download, controlled through a pipe, its windows behind yours."""
    from ultron import browser as own, errands
    from website import Site

    site, errands.LOCAL = Site(), True
    note = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-Command", "Add-Type -AssemblyName System.Windows.Forms; $f=New-Object Windows.Forms.Form; $f.Text='My work'; [Windows.Forms.Application]::Run($f)"], creationflags=0x08000000)
    try:
        mine = until(lambda: next((w for w in run(desk.windows) if w.title == "My work"), None), 40)
        run(desk.focus, mine)
        b = timed("starting its own browser", own.get)
        print("  ", b.name, own.find())
        assert not (own.config.HOME / "browser" / "DevToolsActivePort").exists() and not [c for c in own_connections(b.pipe.pid) if c.status == "LISTEN"], "no door for other programs"

        def lesson(n):
            tab = b.open(f"{site.url}/lesson/{n}?long", errands._places(5)[n])
            tab.ready()
            return tab, tab.run("ultron.play(true)")

        began = time.perf_counter()
        five = list(own.POOL.map(lesson, range(5)))
        print(f"  5 lessons playing in its own browser: {time.perf_counter() - began:.2f} s")
        assert [how for _, how in five] == ["ok"] * 5
        print("  in front:", run(desk.find, "").title)
        run(desk.behind, b.pipe.pid)
        run(desk.focus, mine)
        time.sleep(2)
        assert run(desk.windows)[0].title == "My work"
        at = [t.run("ultron.video()")["at"] for t, _ in five]
        time.sleep(1)
        assert all(t.run("ultron.video()")["at"] > a for t, a in zip([t for t, _ in five], at)), "what plays behind your window goes on"
        form = b.open(f"{site.url}/form")
        form.ready()
        name = next(i for i in form.items() if i.name == "Your name")
        form.fill(name, "Asha नमस्ते")
        form.press("enter")
        until(lambda: site.sent == [("/join", {"name": "Asha नमस्ते", "city": "Pune"})])
        assert run(desk.find, "").title == "My work", "it must never take the keyboard"
        assert tabs.own(desk, next(w for w in run(desk.windows) if w.app == "msedge"))
        timed("closing it", own.stop)
        until(lambda: not any(w.app == "msedge" for w in run(desk.windows)))
    finally:
        own.stop()
        note.kill()
        site.close()


def own_connections(pid):
    import psutil

    return [c for p in [psutil.Process(pid), *psutil.Process(pid).children(recursive=True)] for c in p.net_connections()]


def memory() -> None:
    from ultron import store

    timed("making the database", store.query, "SELECT 1 AS one")
    for name, act in (("read", lambda: store.query("SELECT * FROM notes")), ("write", lambda: store.note("x", "y"))):
        began = time.perf_counter()
        for _ in range(100):
            act()
        print(f"  one {name}: {10 * (time.perf_counter() - began):.1f} ms", flush=True)


if __name__ == "__main__":
    memory()
    desk = run(screen.desktop)
    print("On screen:", [(w.app, w.title) for w in run(desk.windows)])
    form(desk)
    own_browser(desk)
    browser(desk)
    print("Everything works on Windows", sys.getwindowsversion()[:3])
