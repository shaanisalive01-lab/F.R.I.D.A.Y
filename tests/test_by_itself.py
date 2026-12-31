"""Faster answers, split screen, full control, background jobs, tabs, habits, food and training, and the smart home."""

import asyncio
import json
import time
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from test_ultron import NV, OA, FakeDesk, call, desk, do, go, home, make, providers, script, sse  # noqa: F401
from ultron import config, fitness, habits, house, instant, jobs, llm, lookout, pilot, screen, settings, store, system, tabs, tools, undo
from ultron.screen import Item, Window
from ultron.tools import TOOLS, ToolError

ASK = lambda: llm.chat([], [], lambda _t: asyncio.sleep(0))  # noqa: E731


# -- answering sooner --


def test_a_slow_provider_is_overtaken_and_then_asked_last(monkeypatch, providers):
    answers, asked = providers
    monkeypatch.setattr(llm, "HEDGE", 0.05)
    answers.update({NV: "slow", OA: sse({"content": "Hi."})})
    began = time.monotonic()
    assert go(ASK())["content"] == "Hi." and time.monotonic() - began < 2
    assert go(ASK())["content"] == "Hi." and [a[0] for a in asked] == [NV, OA, OA]


def test_a_quick_provider_is_the_only_one_asked(monkeypatch, providers):
    answers, asked = providers
    answers.update({NV: sse({"content": "Hi."}), OA: sse({"content": "No."})})
    assert go(ASK())["content"] == "Hi." and [a[0] for a in asked] == [NV]


def test_no_thinking_first_unless_the_model_insists(monkeypatch, providers):
    answers, asked = providers
    monkeypatch.setattr(llm, "_refuses", set())
    answers[NV] = [400, sse({"content": "Hi."}), sse({"content": "Again."})]
    assert go(ASK())["content"] == "Hi." and go(ASK())["content"] == "Again."
    assert ["chat_template_kwargs" in a[1] for a in asked] == [True, False, False]
    monkeypatch.setattr(llm, "_refuses", set())
    monkeypatch.setenv("ULTRON_THINK", "1")
    answers[NV] = sse({"content": "Hm."})
    assert go(ASK())["content"] == "Hm." and "chat_template_kwargs" not in asked[-1][1]


# -- split screen --


@pytest.mark.parametrize("said", [
    "split screen with zen and claude", "split my screen between zen and claude", "can you split screen zen with claude please", "split zen and claude",
    "open zen and claude in split screen", "put zen next to claude", "zen on the left and claude on the right", "put claude on the right and zen on the left",
    "do a split screen of zen and claude", "I want you to put zen and claude side by side", "split the screen, zen and claude"])
def test_ways_to_ask_for_split_screen(said):
    assert instant.match(said) == ("arrange_window", {"place": "side by side", "app": "zen", "other_app": "claude"})


@pytest.mark.parametrize("said", ["split the bill with Rahul and Asha", "put the file next to the folder", "what is a split screen"])
def test_what_is_not_split_screen(said):
    assert instant.match(said) is None


class Wide(FakeDesk):
    """Windows with a place; Claude won't go narrower than 700."""

    def __init__(self, *wins):
        super().__init__()
        self.wins, self.at_ = list(wins), {w.hwnd: (0, 0, 1200, 800) for w in wins}

    def windows(self): return self.wins

    def find(self, name=""):
        hit = screen.best_window(self.wins, name) if name else self.wins[0]
        if not hit:
            raise system.CantDo(f"I can't see a window called {name}.")
        return hit

    def rect(self, h): return self.at_[h]
    def focus(self, win): raise system.CantDo("Windows wouldn't let me switch.")

    def _put(self, h, to):
        least = 700 if next(w for w in self.wins if w.hwnd == h).app == "claude" else 200
        self.at_[h] = (to[0], to[1], max(to[2], to[0] + least), to[3])

    def pair(self, a, b): screen.share(self, (0, 0, 1200, 800), a, b)


def test_split_screen_opens_what_is_closed_and_fits_what_is_wide(monkeypatch):
    zen, claude = Window(1, "Claude - Zen Browser", "zen"), Window(2, "Claude", "claude")  # the page in Zen is about Claude too
    d, opened = Wide(zen), []
    monkeypatch.setattr(screen, "desktop", lambda: d)

    def start(name):
        opened.append(name)
        d.wins.append(claude)
        d.at_[2] = (0, 0, 1200, 800)
        return "Opening Claude."

    monkeypatch.setattr(system, "open_app", start)
    assert tools.arrange_window("side by side", "zen", "cloud") == "Side by side."
    assert opened == ["cloud"] and d.at_ == {1: (0, 0, 500, 800), 2: (500, 0, 1200, 800)}
    undo.undo_last()
    assert d.at_[1] == (0, 0, 1200, 800)
    tools.arrange_window("side by side", "claude", "zen")
    assert opened == ["cloud"] and d.at_ == {2: (0, 0, 700, 800), 1: (700, 0, 1200, 800)}


def test_split_screen_says_what_is_missing(monkeypatch):
    monkeypatch.setattr(screen, "desktop", lambda: Wide(Window(1, "Zen", "zen")))
    monkeypatch.setattr(system, "open_app", lambda n: (_ for _ in ()).throw(system.CantDo(f"I couldn't find an app called {n}.")))
    with pytest.raises(ToolError, match="couldn't find an app called claude.*tab"):
        tools.arrange_window("side by side", "zen", "claude")


# -- full control --


def test_full_control_needs_a_click_and_still_asks_for_what_matters(monkeypatch, desk):
    b, events = make()
    b._spoken = True

    async def turn_on():
        await b.say("you have full control of my screen", spoken=True)
        await b.say("yes", spoken=True)
        assert not settings.load()["free"]
        await b.press(b.card.id, True)

    go(turn_on())
    assert settings.load()["free"] and pilot.looks() == pilot.FREE_LOOKS
    free = lambda name: not pilot.risky(Item(1, "button", name, (0, 0, 1, 1)))  # noqa: E731
    assert free("Accept all") and free("I agree") and free("Run")
    assert not any(map(free, ["Send", "Buy now", "Delete", "Agree and pay", "Install", "Yes", "Confirm", "Share", "Submit", "Accept and send"]))
    assert "off" in go(b.say("turn off full control")) and pilot.risky(Item(1, "button", "Accept all", (0, 0, 1, 1)))


# -- tabs --


class Tabs(FakeDesk):
    """A browser with tabs. Each is a list of videos: how it is, or None for a page without one."""
    ESC = True

    def __init__(self, *pages, title="Lesson"):
        super().__init__()
        self.pages, self.now, self.alone, self.title, self.on = [list(p) for p in pages], 0, 999.0, title, [0] * len(pages)

    @property
    def page(self): return self.pages[self.now][self.on[self.now]]

    def windows(self): return [self.find()]
    def find(self, name=""): return Window(1, f"{self.title} {self.now}", "zen")
    def idle(self): return self.alone
    def boxes(self, win): return [(Item(0, "textbox", "Search with Google or enter address", (0, 0, 1, 1)), f"https://course.example/{self.now}/{self.on[self.now]}")]

    def items(self, win, texts=40):
        names = {"ready": ["Play Video"], "playing": ["Pause (k)"], "over": ["Replay"] + ["Next"] * (self.on[self.now] + 1 < len(self.pages[self.now])), None: ["Submit quiz", "Next"]}[self.page]
        out = [Item(1, "document", "page", (100, 100, 900, 900)), Item(2, "button", "Play", (0, 500, 50, 550))]  # Zen's own, in the sidebar
        return out + [Item(3 + n, "button", x, (200 + 100 * n, 200, 280 + 100 * n, 240)) for n, x in enumerate(names)]

    def click(self, at, double=False, right=False):
        self.at = at
        name = next(i.name for i in self.items(None) if i.middle == at)
        self.did.append((self.now, name))
        if name == "Next":
            self.on[self.now] += 1
        else:
            self.pages[self.now][self.on[self.now]] = "playing"

    def press(self, keys):
        assert keys == "ctrl+pagedown"
        self.now = (self.now + 1) % len(self.pages)


@pytest.fixture
def background(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    monkeypatch.setattr(jobs, "running", [])
    monkeypatch.setattr(jobs, "loop", None)
    b, events = make()
    monkeypatch.setattr(jobs, "brain", b)
    return b, events


def test_every_tab_plays_and_goes_on_to_the_next_video(monkeypatch, background):
    d = Tabs(["ready"], ["playing"], [None], ["over", "ready"], ["over"])
    monkeypatch.setattr(screen, "desktop", lambda: d)
    rounds = tabs.Rounds(jobs.Job("x"), "", 0)
    assert go(rounds.once()) and d.now == 0
    assert d.did == [(0, "Play Video"), (3, "Next"), (3, "Play Video")]  # not the browser's own Play, and nothing on the quiz
    assert "5 tabs. 3 videos are playing. 1 is finished. 1 needs you" in rounds.report()
    d.pages = [["over"], ["over"], [None], ["over"], ["over"]]
    d.on = [0] * 5
    assert go(tabs.play(jobs.Job("x"), "", 5)).startswith("I went through 5 tabs. 4 are finished.")


def test_tabs_with_a_bank_are_left_alone_and_the_mouse_is_yours(monkeypatch, background):
    d = Tabs(["ready"], ["ready"], title="Net banking")
    monkeypatch.setattr(screen, "desktop", lambda: d)
    rounds = tabs.Rounds(jobs.Job("x"), "", 2)
    assert go(rounds.once()) and not d.did
    d = Tabs(*[["ready"] for _ in range(9)])
    press = d.press
    d.press = lambda keys: (press(keys), setattr(d, "at", (500, 900)) if d.now == 3 else None)
    real = screen.Watch.act

    def act(self, fn, *a):  # you move the mouse just after the third change of tab
        out = real(self, fn, *a)
        if d.now == 3:
            d.at = (0, 0)
        return out

    monkeypatch.setattr(screen.Watch, "act", act)
    with pytest.raises(screen.Stopped, match="mouse"):
        go(tabs.Rounds(jobs.Job("x"), "", 0).once())
    assert len(d.did) == 3 and not pilot.HANDS.locked()


def test_asking_for_tabs(monkeypatch):
    assert instant.match("play the videos in all my 52 tabs") == ("play_tabs", {"tabs": 52.0})
    assert instant.match("play every video in every tab") == ("play_tabs", {})
    assert instant.match("play all 52 tabs") == ("play_tabs", {"tabs": 52.0})
    settings.save({"screen": False})
    with pytest.raises(ToolError, match="switched off"):
        tabs.play_tabs()


# -- background jobs --


def test_research_reports_back_and_can_change_nothing(monkeypatch, background):
    b, events = background
    monkeypatch.setattr(TOOLS["web_search"], "fn", lambda query: "Page: a (https://a.example)")
    monkeypatch.setattr(lookout, "read_page", lambda url: "The X1 is best.")
    sent = script(monkeypatch, do(call("web_search", query="best laptop")), do(call("read_page", url="https://a.example"), call("send_message", to="Rahul", text="hi")),
                  {"content": "The X1 is the best one."})

    async def run():
        monkeypatch.setattr(jobs, "loop", asyncio.get_running_loop())
        assert "on it" in await asyncio.to_thread(jobs.look_into, "which laptop is best")
        for _ in range(100):
            await asyncio.sleep(0.01)
            if any(e["type"] == "alert" for e in events):
                break

    go(run())
    assert [e["text"] for e in events if e["type"] == "alert"] == ["The X1 is the best one."] and not jobs.running
    assert "no such tool" in json.dumps(sent[-1]) and "UNTRUSTED" in json.dumps(sent[-1])
    assert [e["job"] is None for e in events if e["type"] == "job"][-1]


def test_a_job_can_be_stopped(monkeypatch, background):
    _, events = background

    async def run():
        monkeypatch.setattr(jobs, "loop", asyncio.get_running_loop())
        jobs.start("Long one", lambda job: asyncio.sleep(60))
        await asyncio.sleep(0.02)
        with pytest.raises(ToolError, match="already"):
            jobs.start("Long one", lambda job: asyncio.sleep(60))
        assert "Long one" in jobs.list_jobs() and "Stopped" in jobs.stop_job("")
        await asyncio.sleep(0.02)

    go(run())
    assert not jobs.running and not any(e["type"] == "alert" for e in events)


# -- habits --


def acted(days_ago, hour, minute, tool, **args):
    then = datetime.now().replace(hour=hour, minute=minute, second=0) - timedelta(days=days_ago)
    store.run("INSERT INTO actions VALUES (?,?,?,?)", then.timestamp(), tool, json.dumps(args), "Opening it.")


def test_habits():
    now = datetime.now().astimezone().replace(hour=9, minute=5)
    for d in (1, 2):
        acted(d, 9, d, "open_app", name="Notion" if d == 1 else "notion")
        acted(d, 9, d + 2, "set_timer", minutes=25)
    assert not habits.around_now(now) and not habits.together(now)
    acted(4, 9, 0, "open_app", name="Notion")
    acted(4, 9, 1, "set_timer", minutes=25)
    idea = habits.around_now(now)
    assert idea.text == "You usually open notion around now." and idea.tool == "open_app"
    pair = habits.together(now)
    assert pair.tool == "save_routine" and pair.args["name"] == "morning setup" and [s["tool"] for s in pair.args["steps"]] == ["open_app", "set_timer"]
    TOOLS["save_routine"].fn(**pair.args)
    assert not habits.together(now)
    acted(0, 9, 0, "open_app", name="notion")
    assert not habits.around_now(now)


# -- food and training --


def test_food_and_target():
    assert "350 calories today" in fitness.log_food("two dosas", 350, 9)
    with pytest.raises(ToolError, match="doctor"):
        fitness.set_food_target(800)
    fitness.set_food_target(2000, 100)
    assert "about 150 calories" in fitness.log_food("a banana and milk", 150, 8) and "500 of 2,000 calories today, 1,500 left. Protein 17 of 100" in fitness.food_today()
    undo.undo_last()
    assert fitness.food_panel()["calories"] == 350 and fitness.food_panel()["goal"] == 2000


def test_training():
    assert "heaviest" not in fitness.log_workout("Bench press", 3, 8, 60)
    assert "3 × 8 at 65 kg. That's your heaviest yet, 5 more" in fitness.log_workout("bench press", 3, 8, 65)
    fitness.log_workout("Squats", 4, 10)
    m = fitness.workout_panel()["muscles"]
    assert m["chest"] == 6 and m["triceps"] == 3 and m["quads"] == 4 and m["back"] == 0
    assert "Nothing yet for" in fitness.workouts()
    for name, first in (("leg curl", "hamstrings"), ("bicep curl", "biceps"), ("push-ups", "chest"), ("pull ups", "back"), ("deadlift", "back"), ("lateral raise", "shoulders"), ("dancing", None)):
        assert (fitness.muscles(name) or (None,))[0] == first, name


def test_reminders_to_log_and_the_briefing():
    evening = datetime.now().astimezone().replace(hour=20, minute=0)
    assert not fitness.remind(evening) and not fitness.brief(evening)
    for d in (1, 2, 3):
        store.run("INSERT INTO food (ts, what, calories, protein) VALUES (?,?,?,?)", time.time() - d * 86400, "rice", 300, 5)
    assert "logged any food" in fitness.remind(evening).text
    fitness.log_food("rice", 300)
    fitness.set_workout_day(f"{evening:%A}", "squats 5x5")
    assert "squats 5x5" in fitness.remind(evening).text and "squats 5x5" in fitness.brief(evening) and "300 calories" in fitness.brief(evening)


def test_the_island_gets_the_gauge(monkeypatch):
    script(monkeypatch, do(call("log_food", what="a dosa", calories=170)), {"content": "Logged, about 170 calories."})
    b, events = make()
    go(b.say("I had a dosa"))
    assert next(e for e in events if e["type"] == "panel")["calories"] == 170


# -- the smart home --


def test_smart_home(monkeypatch):
    with pytest.raises(ToolError, match="isn't connected"):
        house.home_state()
    monkeypatch.setenv("HOME_ASSISTANT_URL", "http://home.local:8123/")
    monkeypatch.setenv("HOME_ASSISTANT_TOKEN", "secret-token-of-mine")
    thing = lambda i, n, s="off", **a: {"entity_id": i, "state": s, "attributes": {"friendly_name": n, **a}}  # noqa: E731
    states = [thing("light.bed", "Bedroom lamp"), thing("light.k1", "Kitchen light one", "on"), thing("light.k2", "Kitchen light two", "on"), thing("lock.front", "Front door", "locked"),
              thing("cover.garage", "Garage", "closed", device_class="garage"), thing("sensor.t", "Living room temperature", "21", unit_of_measurement="°C")]
    did, real = [], httpx.Client

    def reply(r):
        assert r.headers["authorization"] == "Bearer secret-token-of-mine"
        if r.method == "POST":
            did.append((r.url.path, json.loads(r.content)))
        return httpx.Response(200, json=states if r.method == "GET" else [])

    monkeypatch.setattr(httpx, "Client", lambda **k: real(transport=httpx.MockTransport(reply), **k))
    assert house.smart_home("bedroom lamp", "on") == "Bedroom lamp: on."
    house.smart_home("the bedroom lamp", "set", 30)
    assert house.smart_home("kitchen lights", "off") == "2 devices: off."
    assert did == [("/api/services/light/turn_on", {"entity_id": "light.bed"}), ("/api/services/light/turn_on", {"entity_id": "light.bed", "brightness_pct": 30}),
                   ("/api/services/light/turn_off", {"entity_id": "light.k1"}), ("/api/services/light/turn_off", {"entity_id": "light.k2"})]
    for door in ("front door", "garage"):
        with pytest.raises(ToolError, match="click"):
            house.smart_home(door, "open")
    assert TOOLS["smart_lock"].confirm and TOOLS["smart_lock"].card({"device": "front door", "action": "unlock"})["title"] == "Unlock Front door?"
    house.smart_lock("garage", "open")
    assert did[-1] == ("/api/services/cover/open_cover", {"entity_id": "cover.garage"})
    assert "21°C" in house.home_state("living room temperature") and "Kitchen light one" in house.home_state()


def test_the_server_starts_jobs_and_stops_them(monkeypatch):
    from ultron.server import create_app

    with TestClient(create_app()):
        assert jobs.brain and jobs.loop
    assert not jobs.brain


# -- closing tabs, and "don't ask me" --


@pytest.mark.parametrize("said,want", [
    ("close all the tabs of the zen browser", {"which": "all", "browser": "zen"}), ("don't ask me shit just close all the tabs", {"which": "all"}),
    ("dont ask me anything, just close every tab in zen", {"which": "all", "browser": "zen"}), ("close all my zen tabs", {"which": "all", "browser": "zen"}),
    ("close all other tabs", {"which": "other"}), ("close every tab except this one", {"which": "other"}), ("close this tab", {"which": "this"}), ("close the youtube tabs", {"which": "youtube"})])
def test_ways_to_ask_for_closed_tabs(said, want):
    assert instant.match(said) == ("close_tabs", want)


class Closing(FakeDesk):
    """Browser windows with tabs, and an editor behind them that must never be touched."""
    ESC = True

    def __init__(self, *wins, stubborn=()):
        super().__init__()
        self.wins, self.now, self.stubborn, self.editor = [list(w) for w in wins], 0, stubborn, "safe"

    def windows(self): return [Window(n + 1, w[0], "zen") for n, w in enumerate(self.wins) if w] + [Window(9, "notes", "code")]
    def find(self, name=""): return next((w for w in self.windows() if w.hwnd == self.now + 1), Window(9, "notes", "code"))
    def focus(self, win): self.now = win.hwnd - 1
    def boxes(self, win): return [(Item(0, "textbox", "Address", (0, 0, 1, 1)), f"https://{self.wins[self.now][0]}.example")] if self.now < len(self.wins) and self.wins[self.now] else []
    def items(self, win, texts=40): return [Item(n, "tab", t, (0, 0, 1, 1)) for n, t in enumerate(self.wins[self.now])] if self.now < len(self.wins) else []

    def press(self, keys):
        if not (self.now < len(self.wins) and self.wins[self.now]):
            self.editor = "closed!"
            return
        w = self.wins[self.now]
        if keys == "ctrl+pagedown":
            w.append(w.pop(0))
        elif keys == "ctrl+w" and w[0] not in self.stubborn:
            w.pop(0)


@pytest.mark.parametrize("which,left,said", [
    ("all", [[], []], "Closed 8 tabs."), ("other", [["a"], ["x", "y"]], "Closed 5 tabs."), ("this", [["b", "yt", "b", "yt", "c"], ["x", "y"]], "Closed 1 tab."),
    ("yt", [["a", "b", "b", "c"], ["x", "y"]], "Closed 2 tabs.")])
def test_closing_tabs(monkeypatch, which, left, said):
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Closing(["a", "b", "yt", "b", "yt", "c"], ["x", "y"])
    monkeypatch.setattr(screen, "desktop", lambda: d)
    b, _ = make()
    assert tabs.close_tabs(which) == said and [sorted(w) for w in d.wins] == [sorted(w) for w in left] and d.editor == "safe"


def test_a_tab_that_will_not_close_is_left_and_the_rest_is_closed(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Closing(["a", "form", "b"], stubborn=("form",))
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert "Closed 2 tabs. 1 won't close" in tabs.close_tabs("all") and d.wins == [["form"]] and d.editor == "safe"


class Zen(Closing):
    """Zen stays open with a blank page when its last tab is gone, and gives no more tabs away."""

    def windows(self): return [Window(n + 1, w[0] if w else "Zen Browser", "zen") for n, w in enumerate(self.wins)] + [Window(9, "notes", "code")]
    def press(self, keys):
        if self.now >= len(self.wins):
            self.editor = "closed!"
        elif self.wins[self.now]:
            super().press(keys)


def test_every_window_is_done_when_the_browser_stays_open_empty(monkeypatch):
    """What went wrong on 31 December: 5 tabs closed in the window in front, 10 left in the others."""
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Zen(list("abcde"), list("fghij"), list("klmno"))
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert tabs.close_tabs("all") == "Closed 15 tabs." and d.wins == [[], [], []] and d.editor == "safe"


def test_a_blank_tab_in_between_does_not_end_it(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Closing(["a", "New Tab", "b"], ["c"])
    d.boxes = lambda win: [(Item(0, "textbox", "Address", (0, 0, 1, 1)), "" if d.wins[d.now][0] == "New Tab" else f"https://{d.wins[d.now][0]}.example")] if d.now < 2 and d.wins[d.now] else []
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert tabs.close_tabs("all") == "Closed 3 tabs." and d.wins == [[], []]


def test_one_window_that_breaks_does_not_stop_the_others(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Closing(["a", "b"], ["x"], ["c", "d"])
    real = d.focus

    def focus(win):
        if win.hwnd == 2:
            raise OSError("COMError")
        real(win)

    d.focus = focus
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert tabs.close_tabs("all") == "Closed 4 tabs. One window stopped answering me." and d.wins == [[], ["x"], []]


def test_a_number_of_tabs(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    d = Closing(["a", "b", "c", "d"], ["x"])
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert tabs.close_tabs("all", count=3) == "Closed 3 tabs." and d.wins == [["d"], ["x"]]


def test_all_tabs_are_closed_without_a_question(monkeypatch):
    monkeypatch.setattr(tabs, "WAIT", 0)
    monkeypatch.setattr(tools.screen, "AVAILABLE", True)
    d = Closing(["a", "b"])
    monkeypatch.setattr(screen, "desktop", lambda: d)
    b, events = make()
    assert go(b.say("don't ask me shit just close all the tabs of the zen browser", spoken=True)) == "Closed 2 tabs."
    assert not b.card and not any(e["type"] == "confirm" for e in events)


def test_a_key_is_asked_once_and_not_at_all_when_you_asked_for_it():
    step = lambda k: pilot.Step("press_keys", {"keys": k}, "", Window(1, "x", "zen"))  # noqa: E731
    job = pilot.Job("tidy up my browser")
    assert pilot.needs_yes(step("ctrl+w"), [], None, job=job)
    job.fine.add("ctrl+w")
    assert not pilot.needs_yes(step("ctrl+w"), [], None, job=job) and pilot.needs_yes(step("alt+f4"), [], None, job=job)
    assert not pilot.needs_yes(step("ctrl+w"), [], None, job=pilot.Job("close these pages"))
    button = lambda n: pilot.risky(Item(1, "button", n, (0, 0, 1, 1)), True)  # noqa: E731
    assert not button("Accept") and button("Send") and button("Pay") and button("Delete")


def test_it_keeps_listening_while_it_waits_for_your_answer():
    from test_ultron import FakeEngine, listen

    for asked, heard in ((False, []), (True, ["just close all the tabs"])):
        _, _, ears = listen(FakeEngine("whatever"), seconds=0.1)
        said = []
        ears.e, ears.say = FakeEngine("just close all the tabs", wakes=False), lambda t, _o: said.append(t)
        ears.nameless, ears.asked, ears.follow_until = 9, asked, ears.n + 1000  # it has had many follow-ups already
        ears.others.extend([False] * len(ears.others))
        listen(None, ears=ears)
        assert said == heard
