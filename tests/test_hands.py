"""Using the screen without going round in circles. On 31 December "type milk and eggs, then press Export" took 35 looks: the AI never saw that its text was in the box."""

import asyncio

import pytest

from test_ultron import FakeDesk, call, desk, do, go, home, script  # noqa: F401
from ultron import llm, pilot
from ultron.screen import Item


class Form(FakeDesk):
    """A box that shows what is typed, a password, and a button that shows nothing when it is pressed."""

    def __init__(self, readable=True):
        super().__init__(("textbox", ""), ("textbox", "Password"), ("button", "Export"))
        self.list[1].password, self.text, self.readable = True, "", readable

    def boxes(self, win):
        if not self.readable:
            raise OSError
        return [(Item(0, "textbox", "", self.list[0].rect), self.text), (Item(0, "textbox", "Password", self.list[1].rect), "hunter2hunter2")]

    def type(self, text):
        super().type(text)
        self.text += text


async def quiet(_e):
    pass


def run(task):
    job = pilot.Job(task)
    return job, go(pilot.Pilot(quiet, lambda: False).run(job))


@pytest.fixture
def form(monkeypatch):
    def use(**k):
        d = Form(**k)
        monkeypatch.setattr(pilot.screen, "desktop", lambda: d)
        monkeypatch.setattr(pilot, "PAUSE", 0)
        monkeypatch.setattr(pilot, "BUSY", (0, 0))
        return d
    return use


def test_the_ai_sees_what_it_typed_and_never_a_password(form, monkeypatch):
    form()
    sent = script(monkeypatch, do(call("type_text", text="milk and eggs", id=1)), do(call("finish", success=True, summary="Written.")))
    _, out = run("write milk and eggs in the box")
    seen = [m[1]["content"] for m in sent]
    assert out.kind == "done" and "c1 is empty" in seen[0] and 'c1 contains: "milk and eggs"' in seen[1]
    assert "nothing changed" not in seen[1].lower() and "hunter2" not in str(sent)


def test_a_box_that_cannot_be_read_does_not_make_it_type_again(form, monkeypatch):
    form(readable=False)
    sent = script(monkeypatch, do(call("type_text", text="milk", id=1)), do(call("finish", success=True, summary="Written.")))
    run("write milk in the box")
    assert "take it as done" in sent[1][1]["content"]


def test_the_same_step_is_not_done_for_ever(form, monkeypatch):
    d = form()
    sent = script(monkeypatch, *[do(call("click", id=3))] * 30)
    job, out = run("export this")
    assert len([x for x in d.did if x[0] == "click"]) == 1, "pressing it again could send or buy something twice"
    assert out.kind == "done" and "have a look" in out.text and "Export" in out.text and len(sent) <= 4


def test_the_mouse_is_only_mentioned_when_you_mean_it(form, monkeypatch):
    d = form()
    d.at = (34, 34)  # on Export
    for task, said in (("write milk in the first box", False), ("click this", True)):
        sent = script(monkeypatch, do(call("finish", success=True, summary="ok")))
        run(task + " and more")
        assert ("mouse is on" in sent[0][1]["content"]) is said


def test_a_used_up_limit_is_waited_for_in_the_middle_of_a_task(form, monkeypatch):
    form()
    turns = [llm.NoModel("error 429"), do(call("finish", success=True, summary="ok"))]

    async def chat(*_a, **_k):
        t = turns.pop(0)
        if isinstance(t, Exception):
            raise t
        return t

    monkeypatch.setattr(llm, "chat", chat)
    assert run("write milk in the box")[1].kind == "done"
    turns[:] = [llm.NoModel("error 401")]
    assert run("write milk in the box")[1].kind == "failed" and not turns
    turns[:] = [llm.NoModel("error 429")] * 3
    assert run("write milk in the box")[1].kind == "failed" and asyncio
