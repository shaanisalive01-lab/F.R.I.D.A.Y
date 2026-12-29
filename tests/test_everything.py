"""Everything people may ask: phrases.txt holds a few hundred requests in everyday words. And the quick things that need no AI."""

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_ultron import FakeDesk, call, desk, do, go, home, make, script  # noqa: F401
from ultron import instant, look, pilot, quick, screen, settings, store, system, telegram, tools, undo  # noqa: F401  (telegram adds its tools)
from ultron.screen import Item, Window
from ultron.system import CantDo
from ultron.tools import TOOLS, ToolError


def phrases():
    for line in (Path(__file__).parent / "phrases.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            want, _, said = line.partition(" | ")
            tool, *details = want.lstrip("!").split()
            yield pytest.param(want.startswith("!"), tool, [d.partition("~")[::2] for d in details], said, id=said)


@pytest.mark.parametrize("must,tool,details,said", list(phrases()))
def test_what_people_say(must, tool, details, said):
    got = instant.match(said) or instant.lookup(said)
    if tool.startswith("~"):
        assert isinstance(got, str)
    elif tool == "-":
        assert got is None, "just talking, and a command took it"
    elif got is None:
        assert not must and tool in TOOLS  # the AI chooses
    else:
        assert got[0] == tool
        for key, words in details:
            assert any(w.replace("_", " ").lower() in str(got[1].get(key, "")).replace("_", " ").lower() for w in words.split("/")), (key, got)
        if tool != "voice":
            TOOLS[tool].check(got[1])


# -- in writing --


@pytest.mark.parametrize("said,rest", [
    ("don't speak, just give it to me in writing: what is photosynthesis", "what is photosynthesis"), ("explain gravity in writing", "explain gravity"),
    ("explain gravity but don't speak", "explain gravity"), ("tell me about Rome, no talking", "tell me about Rome")])
def test_an_answer_in_writing_is_never_spoken(monkeypatch, said, rest):
    sent = script(monkeypatch, {"content": "First. Second."}, {"content": "Aloud."})
    b, events = make()

    async def run():
        await b.say(said, spoken=True)
        assert not "".join(e.get("speech", "") for e in events) and events[-1]["silent"] and events[-1]["text"] == "First. Second."
        await b.say("and what else", spoken=True)

    go(run())
    assert sent[0][-1]["content"] == rest and "is read, not heard" in sent[0][0]["content"]
    assert events[-1]["speech"] or any(e.get("speech") for e in events)  # only that one was silent


def test_writing_only_until_you_want_the_voice_back(monkeypatch):
    script(monkeypatch, {"content": "Quiet."}, {"content": "Loud."})
    b, events = make()

    async def run():
        await b.say("stop talking and just write to me", spoken=True)
        await b.say("who are you", spoken=True)
        assert not any(e.get("speech") for e in events)
        await b.say("speak again", spoken=True)
        await b.say("who are you", spoken=True)

    go(run())
    assert any(e.get("speech") for e in events) and settings.load()["aloud"]


# -- sites, Google Translate, documents --


def test_searching_and_translating_open_the_right_page(home):
    b, _ = make()
    go(b.say("bro search lofi beats & rain on youtube"))
    go(b.say("open google translate and type good morning, how are you? in spanish"))
    go(b.say("open google translate"))
    assert home == ["https://www.youtube.com/results?search_query=lofi%20beats%20%26%20rain",
                    "https://translate.google.com/?sl=auto&tl=es&op=translate&text=good%20morning%2C%20how%20are%20you%3F", "https://translate.google.com/?sl=auto&tl=en&op=translate&text="]
    with pytest.raises(ToolError):
        quick.google_translate("hello", "klingon")


def test_documents_are_written_opened_and_never_over_an_older_one(monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(quick, "_folder", lambda: tmp_path / "Ultron")
    monkeypatch.setattr(system, "open_link", opened.append)
    quick.write_document("Leave: application?", "Dear Sir,\nनमस्ते")
    quick.write_document("Leave: application?", "Second")
    first, second = sorted((tmp_path / "Ultron").iterdir(), key=lambda p: len(p.name))
    assert first.read_text(encoding="utf-8") == "Dear Sir,\nनमस्ते" and second.read_text(encoding="utf-8") == "Second" and opened == [str(first), str(second)]
    undo.undo_last()
    assert first.exists() and not second.exists()


def test_a_google_doc_is_only_pasted_into_when_it_is_in_front(monkeypatch, home):
    copied = []
    monkeypatch.setattr(look, "copy_text", lambda text: copied.append(text))
    monkeypatch.setattr(quick.screen, "AVAILABLE", True)
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(quick, "time", SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0))  # only its own clock, never everybody's
    d = FakeDesk(title="Untitled document - Google Docs")
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert "is in a new Google Doc" in quick.write_document("Essay", "Words", "docs") and d.did == [("press", "ctrl+v")] and copied == ["Words"]
    d = FakeDesk(title="Bank")
    quick.time.monotonic = clock.__next__
    assert "press Control V" in quick.write_document("Essay", "Words", "docs") and not d.did


# -- keys --


def test_shortcuts(monkeypatch):
    d = FakeDesk()
    d.scroll, d.rect = lambda at, down, notches=5: d.did.append(("scroll", down)), lambda h: (0, 0, 100, 100)
    monkeypatch.setattr(screen, "desktop", lambda: d)
    b, _ = make()
    for said in ("bro go back", "scroll down", "copy this for me", "find mitosis on this page"):
        go(b.say(said))
    assert d.did == [("press", "alt+left"), ("scroll", True), ("press", "ctrl+c"), ("press", "ctrl+f"), ("type", "mitosis")]
    d = FakeDesk(app="cmd")
    with pytest.raises(CantDo):
        quick.shortcut("paste")
    assert not d.did and not any(k in ("ctrl+w", "alt+f4", "delete", "enter") for k in quick.KEYS.values())


@pytest.mark.skipif(sys.platform == "darwin", reason="there it would really quit Chrome")
def test_closing_an_app_you_name_does_not_ask(monkeypatch):
    d = FakeDesk()
    monkeypatch.setattr(screen, "desktop", lambda: d)
    b, events = make()
    assert go(b.say("bro close chrome")) == "Closing chrome." and d.did == [("close",)] and not b.card
    script(monkeypatch, do(call("close_app", app="chrome")), {"content": "Shall I?"})  # the AI's own idea still asks
    go(b.say("my laptop is slow, do something"))
    assert b.card and len(d.did) == 1


# -- pressing without the mouse --


class Direct(FakeDesk):
    works = True

    def use(self, item):
        self.did.append(("use", item.name))
        return self.works


def test_buttons_are_pressed_directly_and_the_mouse_is_the_backup():
    d, b = Direct(), Item(1, "button", "Export", (0, 0, 10, 10), ref="it")
    assert screen.tap(d, b) == "direct" and d.did == [("use", "Export")] and d.at == (0, 0)
    assert screen.tap(d, b, right=True) == "mouse" and screen.tap(d, b, mouse=True) == "mouse"
    d.works = False
    assert screen.tap(d, b) == "mouse"
    assert screen.tap(Direct(), Item(1, "textbox", "Name", (0, 0, 10, 10), ref="it")) == "mouse"


def test_an_app_that_ignores_the_direct_way_gets_the_mouse(monkeypatch):
    monkeypatch.setattr(pilot, "PAUSE", 0)
    d = Direct(("button", "Next"))
    d.list[0].ref = "it"
    d.after = {("click", (14, 14)): []}
    monkeypatch.setattr(screen, "desktop", lambda: d)
    script(monkeypatch, do(call("control_screen", task="go on to the end")), do(call("click", id=1)), do(call("click", id=1)), do(call("finish", success=True, summary="Done it.")), {"content": "Done it."})
    b, events = make()
    go(b.say("go on to the end of this"))
    assert d.did == [("use", "Next"), ("click", (14, 14))] and [e for e in events if e["type"] == "pointer"][0]["x"] == 14


# -- reminders that repeat --


def test_a_reminder_comes_back(monkeypatch):
    tools.set_reminder("water", at="2020-01-01 09:00", every="day")
    first = store.query("SELECT * FROM reminders")[0]
    then = datetime.fromtimestamp(first["due"])
    assert first["due"] > time.time() and (then.hour, then.minute) == (9, 0) and "every day" in tools.list_reminders()
    store.run("UPDATE reminders SET due=?", time.time() - 5)
    assert [r["text"] for r in store.take_due()] == ["water"] and not store.take_due()
    assert store.query("SELECT * FROM reminders WHERE done=0")[0]["due"] > time.time()
    friday = datetime(2030, 1, 4, 7, 0).timestamp()
    monkeypatch.setattr(store, "time", SimpleNamespace(time=lambda: friday + 1))
    assert datetime.fromtimestamp(store.next_time(friday, "weekday")).strftime("%a %H:%M") == "Mon 07:00"
    with pytest.raises(ToolError):
        tools.set_reminder("x", in_minutes=5, every="full moon")
