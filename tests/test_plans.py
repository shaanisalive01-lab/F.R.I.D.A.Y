"""Whole plans on the screen: all steps from one answer of the AI, each checked again when it is its turn."""

import json
import sys

import pytest

from test_ultron import FakeDesk, call, do, go, home, script  # noqa: F401
from ultron import pilot, store
from ultron.screen import Item, Window


def item(n, kind, name, ref=None, enabled=True, focused=False, password=False, high=8):
    return Item(n, kind, name, (n * 100, n * 10, n * 100 + 80, n * 10 + high), password, focused, enabled, ref)


class App(FakeDesk):
    """Windows that change with what is done: `then` says which screen comes after what."""

    def __init__(self, screens, then, start="main", title="Notes", app="mousepad"):
        super().__init__()
        self.screens, self.then, self.now, self.titles, self.app = screens, then, start, {start: title}, app
        self.texts, self.focus_item = {}, None

    @property
    def win(self): return Window(1 + sorted({self.titles.get(s, s) for s in self.screens}).index(self.titles.get(self.now, self.now)), self.titles.get(self.now, self.now), self.app)
    @win.setter
    def win(self, _w): pass
    @property
    def list(self): return [Item(i.id, i.kind, i.name, i.rect, i.password, i.focused, i.enabled, i.ref) for i in self.screens[self.now]]
    @list.setter
    def list(self, _l): pass
    def focused(self): return next((i for i in self.list if i.focused), None)
    def boxes(self, win): return [(i, self.texts.get((self.now, i.id), "")) for i in self.list if i.kind == "textbox" and not i.password]

    def _do(self, *what):
        self.did.append(what)
        self.now = self.then.get((self.now, *what[:2]), self.now)

    def click(self, at, double=False, right=False):
        hit = next((i for i in self.list if i.middle == at), None)
        self.at = at
        self._do("click", hit.name if hit else at)

    def type(self, text):
        box = self.focused() or next((i for i in self.list if i.kind == "textbox"), None)
        if box:
            self.texts[self.now, box.id] = self.texts.get((self.now, box.id), "") + text
        self._do("type", text)


def steps(*some, complete=True, summary="It is done."):
    keys = ("do", "on", "text")
    return do(call("do", steps=[dict(zip(keys, s)) for s in some], complete=complete, summary=summary))


def select(did):
    """Everything in the box is selected just before something is typed."""
    want = [("press", "ctrl+a")] if sys.platform == "darwin" else [("press", "home"), ("press", "shift+end")]
    return any(did[i:i + len(want)] == want and did[i + len(want)][0] == "type" for i in range(len(did) - len(want)))


FINISH = do(call("finish", success=True, summary="It is really done."))
MAIN = [item(1, "menu item", "File"), item(2, "textbox", "", high=300), item(3, "button", "Send"), item(4, "button", "Next")]
MENU = [*MAIN, item(5, "menu item", "Save As...")]
BOX = [item(1, "text", "Name:"), item(2, "textbox", "", focused=True), item(3, "button", "Save")]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(pilot, "PAUSE", 0.001)
    monkeypatch.setattr(pilot, "SOON", 0)
    monkeypatch.setattr(pilot, "OPENING", 0.05)

    def use(*a, **k):
        d = App(*a, **k)
        monkeypatch.setattr(pilot.screen, "desktop", lambda: d)
        return d
    return use


def run(task, cut=lambda: False, job=None, approved=None):
    async def quiet(_e): pass
    job = job or pilot.Job(task)
    return job, go(pilot.Pilot(quiet, cut).run(job, approved))


def test_a_whole_task_with_one_question_to_the_ai(app, monkeypatch):
    d = app({"main": MAIN, "menu": MENU, "box": BOX, "saved": MAIN}, {("main", "click", "File"): "menu", ("menu", "click", "Save As..."): "box", ("box", "click", "Save"): "saved"})
    sent = script(monkeypatch, steps(("type", "", "Dear diary"), ("click", "File"), ("click", "Save As..."), ("type", "Name", "diary"), ("click", "Save"), summary="Saved as diary."))
    job, out = run("write dear diary and save it as diary")
    assert (out.kind, out.text) == ("done", "Saved as diary.") and len(sent) == 1
    assert d.texts["box", 2] == "diary" and d.now == "saved" and select(d.did)  # a name takes the place of the old one


def test_it_stops_in_the_middle_for_your_yes(app, monkeypatch):
    d = app({"main": MAIN}, {})
    script(monkeypatch, steps(("type", "", "Hi Rahul"), ("click", "Send"), ("click", "Next")))
    job, out = run("write hi and send it")
    assert out.kind == "ask" and "Send" in out.text and ("click", "Send") not in d.did
    sent = script(monkeypatch, FINISH)
    _, out = run("", job=job, approved=out.step)
    assert out.kind == "done" and d.did.count(("click", "Send")) == 1 and len(sent) == 1


def test_nothing_is_typed_when_the_box_did_not_open(app, monkeypatch):
    """On 31 December it typed the search words into the document and saved it."""
    d = app({"main": MAIN}, {})
    script(monkeypatch, steps(("keys", "", "ctrl+h"), ("type", "Find what", "cat"), ("type", "Replace with", "dog"), ("keys", "", "ctrl+s")), do(call("finish", success=False, summary="I can't find it.")))
    _, out = run("replace cat with dog")
    assert out.kind == "failed" and not d.texts and [x for x in d.did if x[0] == "type" or x[1] == "ctrl+s"] == []


def test_it_types_where_the_opened_box_is(app, monkeypatch):
    d = app({"main": [*MAIN[:1], item(2, "item", "notes.txt")], "box": BOX, "end": MAIN}, {("main", "press", "f2"): "box", ("box", "press", "enter"): "end"})
    script(monkeypatch, steps(("click", "notes.txt"), ("keys", "", "f2"), ("type", "notes.txt", "ideas.txt"), ("keys", "", "enter")), FINISH, FINISH)
    _, out = run("rename notes.txt to ideas.txt")
    assert out.kind in ("done", "ask") and d.texts == {("box", 2): "ideas.txt"}


def test_after_other_windows_it_looks_before_it_says_done(app, monkeypatch):
    app({"main": MAIN, "box": BOX, "end": MAIN}, {("main", "press", "ctrl+f"): "box", ("box", "click", "Save"): "end"})
    sent = script(monkeypatch, steps(("keys", "", "ctrl+f"), ("type", "", "x"), ("click", "Save"), summary="All fine!"), FINISH)
    _, out = run("do it")
    assert out.text == "It is really done." and len(sent) == 2 and "Look at this screen" in sent[1][1]["content"]


def test_passwords_and_banking_also_in_the_middle(app, monkeypatch):
    d = app({"main": MAIN, "login": [item(1, "textbox", "Password", password=True, focused=True)]}, {("main", "click", "Next"): "login"})
    script(monkeypatch, steps(("click", "Next"), ("type", "Password", "hello")), FINISH, FINISH)
    _, out = run("go on")
    assert out.kind == "failed" and not d.texts and ("type", "hello") not in d.did
    d = app({"main": MAIN, "bank": MAIN}, {("main", "click", "Next"): "bank"})
    d.titles["bank"] = "My Bank - Online Banking"
    script(monkeypatch, steps(("click", "Next"), ("type", "", "hello")), FINISH)
    _, out = run("go on")
    assert out.kind == "failed" and "don't touch" in out.text and ("type", "hello") not in d.did


def test_you_can_stop_a_plan(app, monkeypatch):
    d = app({"main": MAIN}, {})
    script(monkeypatch, steps(*[("click", "Next")] * 9))
    _, out = run("go on", cut=lambda: len(d.did) >= 2)
    assert out.kind == "stopped" and len(d.did) == 2


def test_other_ways_an_ai_writes_a_plan():
    f = lambda a: pilot.spread([{"function": {"name": "do", "arguments": a if isinstance(a, str) else json.dumps(a)}}])  # noqa: E731
    assert f({"steps": json.dumps([{"do": "click", "on": "OK"}]), "complete": "true"})[:2] == ([("click", {"on": "OK"})], True)
    assert f({"steps": [{"do": "keys", "keys": "ctrl+s"}, {"do": "keys", "on": "enter"}]})[0] == [("press_keys", {"keys": "ctrl+s"}), ("press_keys", {"keys": "enter"})]
    assert f({"steps": [{"do": "place", "text": "the left half"}]})[0] == [("place_window", {"place": "left"})]
    for rubbish in ("{", "[]", {"steps": "x"}, {"steps": [1, {"do": "explode"}, {"do": "keys"}]}, {}):
        assert f(rubbish)[0] == []
    assert len(f({"steps": [{"do": "click", "on": "a"}] * 99})[0]) == pilot.LONGEST_PLAN


def test_which_control_is_meant():
    calc = [item(n, "button", x) for n, x in enumerate(["<-", "*", "=", "7", "1"], 1)]
    assert [pilot.locate(r, calc, calc).name for r in ("*", "=", "7", "c5", "#5", "button c5")] == ["*", "=", "7", "1", "1", "1"]
    grey = [item(1, "button", "Replace", enabled=False), item(2, "textbox", "Replace with")]
    with pytest.raises(pilot.CantDo, match="greyed out"):
        pilot.locate("Replace", grey, grey)
    with pytest.raises(pilot.CantDo):
        pilot.locate("Pay now", calc, calc)


def test_a_box_is_called_what_stands_beside_it():
    items = pilot.name_boxes([Item(1, "text", "Search for:", (0, 0, 80, 20)), Item(2, "textbox", "", (90, 0, 300, 20)), Item(3, "textbox", "", (0, 100, 900, 700)), Item(4, "textbox", "Mail", (90, 30, 300, 50))])
    assert [i.name for i in items] == ["Search for:", "Search for", "", "Mail"]


def test_what_worked_is_remembered_without_your_words(app, monkeypatch):
    app({"main": MAIN}, {})
    script(monkeypatch, steps(("type", "", "my secret plan"), ("keys", "", "ctrl+s")))
    run("write something and save it")
    row = store.query("SELECT * FROM ways")[0]
    assert json.loads(row["way"]) == ["Type the text", "Press ctrl+s"] and "secret" not in str(row)
    app({"main": MAIN}, {})
    sent = script(monkeypatch, FINISH)
    run("write something and save it please")
    assert "This worked before" in sent[0][1]["content"] and "Press ctrl+s" in sent[0][1]["content"]
    sent = script(monkeypatch, FINISH)
    run("zoom")
    assert "This worked before" not in sent[0][1]["content"]


def test_a_suggested_name_is_replaced_as_a_whole(app, monkeypatch):
    d = app({"main": MAIN, "box": BOX}, {("main", "press", "ctrl+shift+s"): "box"})
    script(monkeypatch, steps(("keys", "", "ctrl+shift+s"), ("type", "", "copy.txt")), FINISH)
    run("save as copy.txt")
    assert d.did[0] == ("press", "ctrl+shift+s") and select(d.did[1:]) and ("type", "copy.txt") in d.did[1:]


def test_the_same_failure_is_not_tried_for_ever(app, monkeypatch):
    app({"main": MAIN}, {})
    sent = script(monkeypatch, *[steps(("click", "Export as PDF"))] * 30)
    _, out = run("export it")
    assert out.kind == "failed" and "Export as PDF" in out.text and len(sent) == 3


def test_a_box_that_takes_a_moment(app, monkeypatch):
    """The closing menu isn't the box yet: nothing may be typed before that is there."""
    d = app({"main": MAIN, "menu": MENU, "closed": MAIN, "box": BOX}, {("main", "click", "File"): "menu", ("menu", "click", "Save As..."): "closed"})
    d.titles["menu"] = d.titles["closed"] = "Notes"
    monkeypatch.setattr(pilot, "OPENING", 1.6)  # as in real use
    looks, real = [], d.find

    def find(name=""):
        looks.append(d.now)
        if looks.count("closed") > 2:
            d.now = "box"
        return real(name)

    d.find = find
    script(monkeypatch, steps(("click", "File"), ("click", "Save As..."), ("type", "", "copy.txt")), FINISH)
    run("save as copy.txt")
    assert d.texts == {("box", 2): "copy.txt"}
