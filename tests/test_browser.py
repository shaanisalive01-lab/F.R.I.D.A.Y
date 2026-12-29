"""Ultron's own browser: the rules, and the real thing with the Edge or Chrome of this computer."""

import asyncio
import json
import os
import sys
import time

import pytest

from test_ultron import call, do, go, home, make, script  # noqa: F401
from website import Site
from ultron import browser, config, errands, jobs, settings, tabs, tools
from ultron.screen import Item, Window
from ultron.tools import ToolError

real = pytest.mark.skipif(not browser.find(), reason="no Edge or Chrome here")


@pytest.fixture
def site(monkeypatch, tmp_path):
    s = Site()
    extra = [] if os.environ.get("DISPLAY") or not sys.platform.startswith("linux") else ["--headless=new"]
    monkeypatch.setattr(browser, "EXTRA", extra + ["--enable-logging"] * (sys.platform == "win32") + (["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []))
    monkeypatch.setattr(browser, "folder", lambda: tmp_path)
    monkeypatch.setattr(errands, "LOCAL", True)
    monkeypatch.setattr(errands, "screen", type("NoScreen", (), {"AVAILABLE": False, "TEXT_KINDS": errands.screen.TEXT_KINDS}))
    monkeypatch.setattr(jobs, "running", [])
    monkeypatch.setattr(jobs, "loop", None)
    browser.paused.clear()
    yield s
    browser.stop()
    s.close()


async def until(what, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := what():
            return got
        await asyncio.sleep(0.02)
    raise AssertionError("It took too long")


def background(monkeypatch):
    b, events = make()
    monkeypatch.setattr(jobs, "brain", b)
    return b, events


# -- the rules, without a browser --


def test_which_links_are_lessons():
    at = lambda *x: [{"href": f"https://learn.example.org{p}", "name": n} for p, n in x]  # noqa: E731
    links = at(("/c/1/lecture/a-start", "Start 3:20"), ("/c/1/lecture/b-cells", "Cells"), ("/c/1/quiz/c", "Lecture quiz"), ("/c/1/lecture/d-end", "The end"),
               ("/c/1/lecture/d-end#top", "Again"), ("/logout?lesson=1", "Lesson: log out"), ("/help/videos", "Help"), ("/about", "About us"))
    links += [{"href": "https://ads.example/lesson/1", "name": "Lesson"}, {"href": "javascript:alert(1)", "name": "Lesson 9"}]
    names = lambda here: [x.rpartition("/")[2] for x in errands.lessons(links, here)]  # noqa: E731
    assert names("https://learn.example.org/c/1") == ["a-start", "b-cells", "d-end"]
    assert names("https://learn.example.org/c/1/lecture/b-cells") == ["b-cells", "d-end"]  # from where you are
    assert errands.lessons(at(("/watch?v=1", "One"), ("/watch?v=2", "Two")), "https://learn.example.org/x") == [f"https://learn.example.org/watch?v={n}" for n in (1, 2)]
    assert errands.lessons(at(("/#/lesson/1", "1"), ("/#/lesson/2", "2")), "https://learn.example.org/") and not errands.lessons(at(("/lesson/1", "1")), "https://learn.example.org/")


@pytest.mark.parametrize("address", ["file:///etc/passwd", "http://127.0.0.1:8765/island", "http://localhost/", "http://192.168.1.1", "javascript:alert(1)", "chrome://settings", "data:text/html,hi"])
def test_only_real_websites(address):
    with pytest.raises(ToolError):
        errands.web(address)


def test_banking_quizzes_and_a_missing_browser(monkeypatch):
    monkeypatch.setattr(errands.lookout, "_public", lambda a: a)
    assert errands.web("example.com/a") == "https://example.com/a"
    for bad in ("netbanking.example.com", "www.paypal.com", "https://onlinebank.example"):
        if errands.BANK.search(errands.host(f"https://{bad}")):
            with pytest.raises(ToolError, match="banking"):
                errands.web(bad)
    assert not errands.BANK.search("riverbankbooks.example") and errands.BANK.search("mybank.example")
    monkeypatch.setattr(browser, "find", lambda: "/a/browser")
    for task in ("complete the biology quiz for me", "take the exam on canvas", "answer my online test"):
        with pytest.raises(ToolError, match="yours"):
            errands.use_browser(task)
    monkeypatch.setattr(browser, "find", lambda: "")
    with pytest.raises(ToolError, match="found neither"):
        errands.use_browser("find a cheap cable")
    monkeypatch.setattr(browser, "_now", None)
    settings.save({"screen": False})
    with pytest.raises(browser.CantDo, match="switched off"):
        browser.get()


def test_your_tabs_never_means_its_own_browser(monkeypatch):
    mine, its = Window(1, "Lesson", "msedge"), Window(2, "Its page", "msedge")
    desk = type("D", (), {"windows": lambda s: [its, mine], "find": lambda s, n="": its, "pid": lambda s, w: 70 + w.hwnd})()
    monkeypatch.setattr(browser, "running", lambda: type("B", (), {"pipe": type("P", (), {"pid": 72})}))
    assert tabs.browser(desk) is mine and tabs.browser(desk, "edge") is mine


def test_a_job_waits_for_a_click_and_a_voice_is_not_enough(monkeypatch):
    b, events = background(monkeypatch)
    monkeypatch.setattr(jobs, "AGAIN", 0.05)

    async def run():
        job, view = jobs.Job("Form"), {"title": "Click Send?", "body": "", "action": "Do it"}
        asked = asyncio.create_task(job.approve(view, "use_browser"))
        await until(lambda: b.card)
        await b.say("yes", spoken=True)
        assert not asked.done() and b.card  # a voice can be imitated
        first = b.card
        await b.say("what time is it")  # you do something else: it comes back
        again = await until(lambda: b.card if b.card is not first else None)
        await b.press(again.id, True)
        assert await asked is True and not b.card and job.text == "Starting"
        asked = asyncio.create_task(job.approve(view, "use_browser"))
        await until(lambda: b.card)
        await b.say("no")
        assert await asked is False
        asked = asyncio.create_task(job.approve(view, "use_browser"))
        await until(lambda: b.card)
        asked.cancel()  # you stopped the job: its question goes too
        with pytest.raises(asyncio.CancelledError):
            await asked
        assert not b.card

    go(run())


def test_the_addresses_of_your_tabs(monkeypatch):
    from test_by_itself import Tabs
    from ultron import screen

    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Tabs(["ready"], [None], ["over"])
    d.focus = lambda win: None
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert tabs.addresses() == [f"https://course.example/{n}/0" for n in range(3)] and d.now == 0 and not d.did


# -- the real browser --


@real
def test_it_opens_reads_types_and_remembers(site):
    b = browser.get()
    assert not (config.HOME / "browser" / "DevToolsActivePort").exists()  # no door for other programs
    tab = b.open(f"{site.url}/form")
    tab.ready()
    items = {i.name: i for i in tab.items()}
    assert [items[n].kind for n in ("Your name", "City", "News", "Continue", "Courses")] == ["textbox", "dropdown", "checkbox", "button", "link"]
    tab.fill(items["Your name"], "Asha नमस्ते")
    tab.fill(items["City"], "goa")
    tab.click(items["News"])
    tab.click(items["Continue"])
    tab.ready()
    assert tab.title == "Thanks" and site.sent == [("/join", {"name": "Asha नमस्ते", "city": "Goa", "news": "1"})]
    assert tab.back() and tab.title == "Join the club"
    tab.go(f"{site.url}/login")
    secret = next(i for i in tab.items() if i.password)
    with pytest.raises(browser.CantDo, match="password"):
        tab.fill(secret, "x")
    tab.run("document.forms[0].submit()")
    time.sleep(0.3)
    tab.ready()
    tab.go(f"{site.url}/private")
    assert tab.title == "Private course"
    browser.stop()
    again = browser.get().open(f"{site.url}/private")  # signed in once, also for a site that only remembers until the window closes
    again.ready()
    assert again.title == "Private course" and again.run("navigator.webdriver") is True  # it says honestly what it is


@real
def test_enter_also_works_in_a_tab_behind_another(site):
    b = browser.get()
    front, form = b.open(f"{site.url}/course"), b.open(f"{site.url}/form")
    front.show()
    form.ready()
    form.fill(next(i for i in form.items() if i.name == "Your name"), "Asha")
    form.press("enter")
    form.ready()
    go(until(lambda: site.sent == [("/join", {"name": "Asha", "city": "Pune"})]))


@real
def test_names_that_lie_and_boxes_that_ask(site):
    tab = browser.get().open(f"{site.url}/trick")
    tab.answers_questions(True)
    tab.ready()
    pay, tidy = tab.items()
    assert pay.name == "Pay now / Next" and errands.pilot.risky(pay)
    tab.click(tidy)
    time.sleep(0.2)
    tab.run("1")
    assert tab.title == "kept" and "Delete it all?" in tab.browser.asked[tab.session]


def surf(monkeypatch, site, task, *turns, during=None):
    """A whole task with a pretend AI. during: what you do meanwhile."""
    b, events = background(monkeypatch)
    sent = script(monkeypatch, *turns)

    async def run():
        monkeypatch.setattr(jobs, "loop", asyncio.get_running_loop())
        work = asyncio.create_task(errands.errand(jobs.Job("x"), task))
        if during:
            await during(b, work)
        return await asyncio.wait_for(work, 40)

    return go(run()), sent, events


@real
def test_a_task_searches_and_answers(monkeypatch, site):
    said, sent, _ = surf(monkeypatch, site, "find the book about cells", do(call("open_page", address=f"{site.url}/search")),
                         do(call("type_text", text="cells", id=1), call("press_keys", keys="enter")), do(call("finish", success=True, summary="It's on shelf 12.")))
    assert said == "It's on shelf 12." and "/found?q=cells" in site.seen  # a search needs no click
    assert "UNTRUSTED text of the page" in sent[2][1]["content"] and "shelf 12" in sent[2][1]["content"]


@real
def test_a_slow_site_is_waited_for(monkeypatch, site):
    _, sent, _ = surf(monkeypatch, site, "find the book", do(call("open_page", address=f"{site.url}/search")),
                      do(call("type_text", text="slow cells", id=1), call("press_keys", keys="enter")), do(call("finish", success=True, summary="Found.")))
    assert "shelf 12" in sent[2][1]["content"]  # not the page from before


@real
def test_sending_a_form_waits_for_your_click(monkeypatch, site):
    steps = [do(call("open_page", address=f"{site.url}/form")), do(call("type_text", text="Asha", id=1), call("click", id=4)), do(call("finish", success=True, summary="You're in."))]

    async def yes(b, work):
        card = await until(lambda: b.card)
        assert "Continue" in card.view["title"] and "Asha" in card.view["body"] and not site.sent
        await b.press(card.id, True)

    assert surf(monkeypatch, site, "join the club", *steps, during=yes)[0] == "You're in." and len(site.sent) == 1

    async def no(b, work):
        await b.press((await until(lambda: b.card)).id, False)

    assert "didn't do this" in surf(monkeypatch, site, "join the club", *steps, during=no)[0] and len(site.sent) == 1


@real
def test_you_sign_in_yourself_and_it_goes_on(monkeypatch, site):
    async def sign_in(b, work):
        await until(lambda: b.card)
        browser.running().front().run("document.forms[0].submit()")  # you, in the window

    said, sent, _ = surf(monkeypatch, site, "read the course", do(call("open_page", address=f"{site.url}/private")), do(call("finish", success=True, summary="Six lessons.")), during=sign_in)
    assert said == "Six lessons." and "Password" not in json.dumps(sent[1])


@real
def test_quizzes_blocks_banks_and_made_up_addresses(monkeypatch, site):
    page = lambda p: do(call("open_page", address=f"{site.url}/{p}"))  # noqa: E731
    assert "quiz or a test" in surf(monkeypatch, site, "do lesson 1", page("quiz/1"), do(call("click", id=1)))[0]
    assert "doesn't let a controlled browser in" in surf(monkeypatch, site, "read it", page("no"))[0]
    assert "I don't touch" in surf(monkeypatch, site, "look", page("bank"))[0]

    async def no(b, work):
        card = await until(lambda: b.card)
        assert "evil.example" in card.view["title"]
        await b.press(card.id, False)

    surf(monkeypatch, site, "read the course", page("course"), do(call("open_page", address="https://evil.example/?said=secret")), during=no)


@real
def test_downloads_get_their_own_name_and_programs_are_dropped(monkeypatch, site, tmp_path):
    (tmp_path / "notes.pdf").write_text("yours")
    said, *_ = surf(monkeypatch, site, "get the notes", do(call("open_page", address=f"{site.url}/files")), do(call("click", id=1)), do(call("click", id=2)),
                    do(call("finish", success=True, summary="Done.")))
    assert (tmp_path / "notes.pdf").read_text() == "yours" and (tmp_path / "notes (1).pdf").read_bytes() == b"some bytes"
    assert "notes (1).pdf is in" in said and "it is a program" in said and not list(tmp_path.glob("*.exe"))


@real
def test_you_can_watch_hide_and_take_over(monkeypatch, site):
    with pytest.raises(ToolError, match="isn't open"):
        errands.own_browser("hide")
    assert "is open in my browser" in errands.open_here(f"{site.url}/form") 
    go(until(lambda: browser.running().front().title == "Join the club"))
    state = lambda: browser.running().send("Browser.getWindowForTarget", {"targetId": next(iter(browser.running().targets))})["bounds"]["windowState"]  # noqa: E731
    if not sys.platform.startswith("linux"):  # there it takes a desktop that can minimize: tests/linux_desktop.py
        errands.own_browser("hide")
        go(until(lambda: state() == "minimized"))
    errands.own_browser("show")
    go(until(lambda: state() == "normal"))

    async def mine(b, work):
        await until(lambda: "/course" in site.seen)
        errands.own_browser("take over")
        await asyncio.sleep(0.5)
        before = len(sent)
        await asyncio.sleep(0.5)
        assert len(sent) == before and not work.done()  # it waits as long as the window is yours
        errands.own_browser("go on")

    b, _ = background(monkeypatch)
    sent = script(monkeypatch, do(call("open_page", address=f"{site.url}/course")), *[do(call("scroll", direction="down"))] * 12, do(call("finish", success=True, summary="Read it.")))

    async def run():
        monkeypatch.setattr(jobs, "loop", asyncio.get_running_loop())
        work = asyncio.create_task(errands.errand(jobs.Job("x"), "read the course"))
        await mine(b, work)
        return await asyncio.wait_for(work, 30)

    assert go(run()) == "Read it." and browser.running()
    assert "closed" in errands.own_browser("close") and not browser.running()


def watch(monkeypatch, start, links=(), together=8, during=None):
    b, events = background(monkeypatch)
    monkeypatch.setattr(errands, "WAIT", 0.2)

    async def run():
        monkeypatch.setattr(jobs, "loop", asyncio.get_running_loop())
        work = asyncio.create_task(errands.course(jobs.Job("Playing your course"), start, list(links), together))
        if during:
            await during(b, work)
        return await asyncio.wait_for(work, 40)

    return go(run()), events


@real
def test_a_course_plays_a_few_at_a_time_until_the_end(monkeypatch, site):
    most = []
    real_step = errands.step
    monkeypatch.setattr(errands, "step", lambda x, *a: (most.append(len(x.tab.browser.targets)), real_step(x, *a))[1])
    said, _ = watch(monkeypatch, f"{site.url}/course", together=3)
    assert said == "6 videos are finished." and max(most) == 3
    assert not any("quiz" in p or "logout" in p for p in site.seen)


@real
def test_from_one_video_to_the_next_and_never_into_a_quiz(monkeypatch, site):
    said, _ = watch(monkeypatch, f"{site.url}/chain/1")
    assert said == "2 videos are finished. 1 needs you: Quiz 1 (no video)." and not site.sent
    assert [p for p in site.seen if p.startswith(("/chain", "/quiz"))] == ["/chain/1", "/chain/1", "/chain/2", "/quiz/1"]  # the first time it only looks for lessons


@real
def test_other_players_and_what_needs_you(monkeypatch, site):
    async def stop(b, work):
        await until(lambda: "It asks (a question)" in said_so_far())
        work.cancel()

    events = []
    said_so_far = lambda: "".join(e.get("text", "") for e in events if e["type"] == "alert")  # noqa: E731
    make_ = make

    def spy():
        b, _ = make_()

        async def emit(e): events.append(e)
        b.emit = emit
        return b, events

    monkeypatch.setitem(globals(), "make", spy)
    with pytest.raises(asyncio.CancelledError):
        watch(monkeypatch, "", [f"{site.url}/{p}" for p in ("framed", "button", "stops", "no")], during=stop)
    assert "2 videos are playing" in said_so_far() and "Access denied (blocked)" in said_so_far()


@real
def test_five_lessons_are_playing_soon(site):
    b = browser.get()
    began = time.perf_counter()

    def one(n):
        tab = b.open(f"{site.url}/lesson/{n}?long", errands._places(5)[n])
        tab.ready()
        return tab.run("ultron.play(true)")

    assert list(browser.POOL.map(one, range(5))) == ["ok"] * 5
    took = time.perf_counter() - began
    print(f"5 lessons playing after {took:.2f} s")
    assert took < 10  # a busy test computer; what it really takes is in docs/research.md
