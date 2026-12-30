"""The vision board, and one look through the webcam."""

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

from test_ultron import go, home, make  # noqa: F401
from ultron import board, camera, config, look, schedule, server, store, telegram, undo
from ultron.brain import FOR_GUESTS
from ultron.tools import TOOLS, ToolError

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 50
JPG = b"\xff\xd8\xff" + b"x" * 50


def test_the_board_by_voice():
    b, events = make()
    assert "still empty" in go(b.say("what's on my vision board"))
    go(b.say("add run a marathon to my vision board"))
    go(b.say("put on my vision board: an internship"))
    assert [t["text"] for t in board.every()] == ["run a marathon", "an internship"]
    assert "run a marathon; an internship" in go(b.say("what's on my vision board"))
    go(b.say("mark marathon as done on my vision board"))
    assert board.every()[0]["done"]
    undo.undo_last()
    assert not board.every()[0]["done"]
    go(b.say("open my vision board"))
    go(b.say("close my vision board"))
    assert [e["open"] for e in events if e["type"] == "board" and e["open"] is not None] == [True, False]


def test_taking_something_off_waits_for_your_click():
    b, events = make()
    board.add("run a marathon")
    go(b.say("take the marathon off my vision board"))
    card = [e for e in events if e["type"] == "confirm"][-1]
    assert "run a marathon" in card["body"] and len(board.every()) == 1
    assert TOOLS["off_the_board"].confirm
    assert "took off" in board.off_the_board("marathon") and not board.every()
    with pytest.raises(ToolError):
        board.off_the_board("marathon")


def test_unclear_names_change_nothing():
    board.add("learn to surf")
    board.add("learn Spanish")
    with pytest.raises(ToolError, match="Which one"):
        board.vision_board("done", "learn")
    with pytest.raises(ToolError):
        board.vision_board("done", "")
    assert not any(t["done"] for t in board.every())


def test_the_page():
    with TestClient(server.create_app()) as c:
        good = {"x-ultron-token": config.token()}
        assert c.get("/board").status_code == 200
        for path in ("/board-data", "/board-picture/1"):
            assert c.get(path).status_code == 403
        for path in ("/board-data", "/board-new", "/camera"):
            assert c.post(path, content=b"{}").status_code == 403
        new = lambda text, data=b"": c.post("/board-new", params={"text": text}, content=data, headers=good).json()  # noqa: E731
        assert new("a <b>car</b>")["things"][0]["text"] == "a <b>car</b>"
        assert [t["picture"] for t in new("", PNG)["things"]] == [False, True]
        assert new("")["error"] and new("x", b"<svg onload=alert(1)>")["error"] and new("x", PNG + b"x" * board.LARGEST)["error"]
        assert len(board.every()) == 2
        got = c.get("/board-picture/2", headers=good)
        assert got.content == PNG and got.headers["content-type"] == "image/png"
        do = lambda **x: c.post("/board-data", json=x, headers=good)  # noqa: E731
        assert [t["id"] for t in do(do="move", id=2, by=-1).json()["things"]] == [2, 1]
        assert do(do="done", id=2, done=True).json()["things"][0]["done"]
        assert do(do="nonsense", id=2).status_code == 400 and do(do="remove").status_code == 400
        assert [t["id"] for t in do(do="remove", id=2).json()["things"]] == [1]
        assert not (config.HOME / "board" / "2").exists() and c.get("/board-picture/2", headers=good).status_code == 404
        new("", PNG)
        assert board.every()[-1]["id"] == 3  # a number is never used again, so no old picture turns up


def test_it_is_full_at_some_point(monkeypatch):
    monkeypatch.setattr(board, "MOST", 1)
    board.add("one")
    with pytest.raises(ToolError, match="full"):
        board.add("two")
    assert len(store.query("SELECT * FROM board")) == 1


# -- the camera --


@pytest.fixture
def island(monkeypatch):
    """An island that answers with a picture, or with what went wrong."""
    answer, asked = {"picture": JPG, "problem": "", "at_all": True}, []
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()

    async def emit(event):
        asked.append(event)
        if answer["at_all"]:
            camera.got(event["ticket"], answer["picture"], answer["problem"])

    monkeypatch.setattr(camera, "emit", emit)
    monkeypatch.setattr(camera, "loop", loop)
    monkeypatch.setattr(camera, "WAIT", 0.5)
    yield answer, asked
    loop.call_soon_threadsafe(loop.stop)


def test_nothing_is_taken_before_your_click(island):
    b, events = make()
    go(b.say("what am I holding"))
    card = [e for e in events if e["type"] == "confirm"][-1]
    assert "camera" in card["title"] and "isn't saved" in card["body"] and not island[1]
    assert TOOLS["look_at_camera"].confirm and TOOLS["look_at_camera"].untrusted


def test_one_picture_and_an_answer(island, monkeypatch):
    seen = []
    monkeypatch.setattr(look, "ask_about", lambda *a: seen.append(a) or "A blue mug.")
    assert camera.look_at_camera("what am I holding") == "A blue mug."
    assert seen[0][:2] == (JPG, "image/jpeg") and len(island[1]) == 1 and not camera._asked
    assert not list(config.HOME.rglob("*.jpg"))
    monkeypatch.setattr(look, "ask_about", lambda *a: "")
    with pytest.raises(ToolError):
        camera.look_at_camera("what am I holding")


@pytest.mark.parametrize("change,words", [({"problem": "NotAllowedError"}, "not allowed"), ({"problem": "NotFoundError"}, "find a camera"), ({"problem": "NotReadableError"}, "busy"),
                                          ({"picture": b""}, "didn't give"), ({"picture": PNG}, "didn't give"), ({"at_all": False}, "didn't answer")])
def test_what_can_go_wrong(island, change, words):
    island[0].update(change)
    with pytest.raises(ToolError, match=words):
        camera.look_at_camera("what am I holding")
    assert not camera._asked


def test_a_picture_nobody_asked_for_is_ignored():
    assert not camera.got("made-up", JPG)
    with pytest.raises(ToolError, match="island is open"):
        camera.look_at_camera("x")


def test_only_you_at_the_computer():
    assert "look_at_camera" in telegram.AT_THE_COMPUTER and "look_at_camera" in schedule.NOT_ALONE
    assert not FOR_GUESTS & {"look_at_camera", "vision_board", "off_the_board"}
