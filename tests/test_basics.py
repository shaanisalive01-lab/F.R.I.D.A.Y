"""Plain things: windows, power, brightness, a screenshot, a real report, and full access to the screen."""

import logging

import httpx
import pytest

from test_ultron import FakeDesk, call, desk, do, go, home, make, script  # noqa: F401
from ultron import basics, instant, look, pilot, quick, report, screen, settings, system, tools
from ultron.screen import Item, Window
from ultron.system import CantDo
from ultron.tools import TOOLS, ToolError


class Many(FakeDesk):
    def __init__(self, *wins, stay=()):
        super().__init__()
        self.wins, self.stay = [Window(n, t, a) for n, (a, t) in enumerate(wins, 1)], stay

    def windows(self): return list(self.wins)
    def minimized(self, win): return win.title.startswith("small")
    def close(self, win):
        if win.app not in self.stay:
            self.wins = [w for w in self.wins if w.hwnd != win.hwnd]

    def find(self, name=""):
        hit = next((w for w in self.wins if not name or name in w.app), None)
        if not hit:
            raise CantDo(f"I can't see a window called {name}.")
        return hit


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(basics, "WAIT", 0)

    def use(*wins, **k):
        d = Many(*wins, **k)
        monkeypatch.setattr(screen, "desktop", lambda: d)
        return d
    return use


ALL = [("zen", "a"), ("spotify", "b"), ("zen", "small one"), ("code", "c")]


@pytest.mark.parametrize("which,left,said", [("all", [], "Closed 4 windows."), ("others", ["a"], "Closed 3 windows."), ("other", ["a", "small one", "c"], "Closed 1 window."),
                                             ("minimized", ["a", "b", "c"], "Closed 1 window."), ("spotify, code", ["a", "small one"], "Closed 2 windows.")])
def test_closing_windows(windows, which, left, said):
    d = windows(*ALL)
    assert basics.close_windows(which) == said and [w.title for w in d.wins] == left


def test_what_stays_open_is_said(windows):
    windows(*ALL, ("keepass", "Passwords"), stay=("code",))
    said = basics.close_windows("all")
    assert "Closed 3 windows. Still open, maybe asking you to save: c." in said
    with pytest.raises(ToolError):
        windows(("code", "c"), stay=("code",)) and basics.close_windows("all")
    with pytest.raises(ToolError, match="no window"):
        windows(("code", "c")) and basics.close_windows("minimized")
    with pytest.raises(CantDo):
        basics.close_windows("steam")


def test_shutting_down_waits_for_your_click(monkeypatch):
    ran = []
    monkeypatch.setattr(basics, "WINDOWS", False)
    monkeypatch.setattr(basics, "MAC", False)
    monkeypatch.setattr(basics, "_run", lambda *c: ran.append(c) or "")
    b, events = make()
    go(b.say("shut down the computer"))
    assert not ran and [e for e in events if e["type"] == "confirm"][-1]["title"] == "Shut the computer down?"
    assert TOOLS["shut_down"].confirm and not TOOLS["lock_or_sleep"].confirm
    basics.shut_down("restart")
    basics.lock_or_sleep("sleep")
    assert ran == [("systemctl", "reboot"), ("systemctl", "suspend")]


def test_brightness(monkeypatch):
    level = [50]
    monkeypatch.setattr(basics, "_brightness", lambda: level[0])
    monkeypatch.setattr(basics, "_set", lambda n: level.__setitem__(0, n))
    assert "70" in basics.brightness("up") and "100" in basics.brightness("150") and "5 percent" in basics.brightness("0")
    with pytest.raises(ToolError):
        basics.brightness("purple")
    monkeypatch.undo()
    monkeypatch.setattr(basics, "WINDOWS", False)
    monkeypatch.setattr(basics, "_LIGHT", basics.Path("/nowhere"))
    with pytest.raises(ToolError, match="built-in"):
        basics.brightness("up")


def test_a_screenshot_is_saved_here(desk, monkeypatch, tmp_path):
    d = desk()
    d.picture = lambda win, widest=0: b"PNG"
    (tmp_path / "Pictures").mkdir()
    monkeypatch.setattr(basics.Path, "home", lambda: tmp_path)
    assert "Pictures" in basics.screenshot()
    assert [f.read_bytes() for f in (tmp_path / "Pictures").iterdir()] == [b"PNG"]


def test_two_apps_at_once(monkeypatch):
    started = []
    monkeypatch.setattr(system, "_start", started.append)

    def known(name):
        if name not in ("zen", "spotify"):
            raise CantDo("no")
        return name, name
    monkeypatch.setattr(system, "_known", known)
    assert system.open_app("zen and spotify") == "Opening zen. Opening spotify." and started == ["zen", "spotify"]
    with pytest.raises(CantDo):
        system.open_app("sense and sensibility")


def test_space_never_presses_a_button_that_matters(desk):
    d = desk(focus=Item(0, "button", "Send", (0, 0, 9, 9)))
    with pytest.raises(CantDo):
        quick.shortcut("space")
    assert not d.did


def test_what_broke_is_not_made_up(monkeypatch):
    seen = report.Errors()
    logging.getLogger("ultron").addHandler(seen)
    monkeypatch.setattr(TOOLS["get_weather"], "fn", lambda **k: 1 / 0)
    b, _ = make()
    said = go(b._run("get_weather", {"city": "Pune"}))
    assert "my own code broke" in said and "service" not in said
    assert any("brain.py" in e and "ZeroDivisionError" in e for e in seen.seen)  # so that a problem report can say where
    logging.getLogger("ultron").removeHandler(seen)
    monkeypatch.setattr(TOOLS["get_weather"], "fn", lambda **k: (_ for _ in ()).throw(httpx.ConnectError("x")))
    assert "internet" in go(b._run("get_weather", {"city": "Pune"}))


def test_a_problem_report_is_the_real_one(monkeypatch):
    copied = []
    monkeypatch.setattr(look, "copy_text", lambda t: copied.append(t) or "")
    b, _ = make()
    assert "clipboard" in go(b.say("make a problem report")) and "HEARING" in copied[0] and "VERSIONS" in copied[0]


# -- full access --


@pytest.fixture
def sees(monkeypatch):
    monkeypatch.setattr(pilot.screen, "AVAILABLE", True)
    monkeypatch.setattr(tools.screen, "AVAILABLE", True)
    looked = []
    monkeypatch.setattr(TOOLS["look_at_screen"], "fn", lambda app="": looked.append(1) or "Window: Physics\nNewton's third law")
    settings.save({"see": True})
    return looked


def test_full_access_is_one_card(monkeypatch):
    b, events = make()
    go(b.say("you always have access to my screen"))
    card = [e for e in events if e["type"] == "confirm"][-1]
    assert "always" in card["title"] and "Never banking" in card["body"] and not settings.load()["see"]
    pilot.full_control()
    assert settings.load()["see"] and settings.load()["free"]
    pilot.less_control()
    assert not settings.load()["see"] and not settings.load()["free"]


def test_a_question_gets_the_window_and_an_order_does_not(sees, monkeypatch):
    sent = script(monkeypatch, {"content": "It is about forces."}, {"content": "Once upon a time."}, {"content": "I can't see it."})
    b, _ = make()
    go(b.say("explain why the second one is wrong"))
    assert len(sees) == 1 and "third law" in str(sent[0])
    go(b.say("make up a story about a dragon"))
    assert len(sees) == 1
    settings.save({"see": False})
    go(b.say("explain why the second one is wrong"))
    assert len(sees) == 1


def test_words_on_the_screen_still_cannot_give_orders(sees, monkeypatch):
    script(monkeypatch, do(call("set_volume", percent=100)), {"content": "ok"})
    b, events = make()
    go(b.say("what does this paragraph mean"))
    assert any(e["type"] == "confirm" for e in events)
    assert instant.match("who has access to my screen") is None


def test_never_a_window_that_is_private(sees, monkeypatch):
    monkeypatch.setattr(TOOLS["look_at_screen"], "fn", lambda app="": (_ for _ in ()).throw(CantDo("I don't touch My Bank.")))
    sent = script(monkeypatch, {"content": "I don't know."})
    b, _ = make()
    go(b.say("what does this paragraph mean"))
    assert "My Bank" not in str(sent[0])
