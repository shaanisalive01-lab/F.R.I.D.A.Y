"""Buttons with only a picture: named when it is clear, and never pressed on a guess that could do harm."""

import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

from test_ultron import FakeDesk, home  # noqa: F401
from ultron import icons, look, pilot, screen
from ultron.screen import Item

HERE = Path(__file__).parent


def drawing(name, back=1.0, ink=0.1, size=40):
    raw = (HERE / f"{name}.png").read_bytes()
    data, at = b"", 8
    while at < len(raw):
        n = struct.unpack(">I", raw[at:at + 4])[0]
        data += raw[at + 8:at + 8 + n] if raw[at + 4:at + 8] == b"IDAT" else b""
        at += n + 12
    rows, out, before = zlib.decompress(data), [], np.zeros(96, int)
    for y in range(24):  # undo what other programs do to a PNG
        kind, line = rows[y * 97], np.frombuffer(rows, np.uint8, 96, y * 97 + 1).astype(int).copy()
        for x in range(96):
            a, b, c = line[x - 4] if x > 3 else 0, before[x], before[x - 4] if x > 3 else 0
            p = a + b - c
            line[x] = (line[x] + (0, a, b, (a + b) // 2, min((a, b, c), key=lambda v: abs(p - v)))[kind]) % 256
        out.append(line)
        before = line
    alpha = np.stack(out).reshape(24, 24, 4)[..., 3] / 255
    full = np.zeros((size, size), np.float32)
    o = (size - 24) // 2
    full[o:o + 24, o:o + 24] = alpha
    return back + (ink - back) * full


@pytest.mark.parametrize("back,ink", [(1.0, 0.1), (0.1, 0.95), (0.9, 0.4)])
def test_icons_in_any_colour(back, ink):
    assert icons.name(drawing("search", back, ink)) == "search" and icons.name(drawing("trash", back, ink)) == "delete"


def test_nothing_or_scribbles_get_no_name():
    assert icons.name(np.ones((30, 30), np.float32)) == ""
    r = np.random.default_rng(1)
    assert sum(bool(icons.name(r.random((24, 24)).astype(np.float32))) for _ in range(30)) <= 1


def window(monkeypatch):
    shot = np.ones((100, 200), np.float32)
    shot[10:50, 10:50], shot[10:50, 60:100] = drawing("search"), drawing("trash")
    grey = (shot * 255).astype(np.uint8)
    d = FakeDesk(("button", "Export"))
    d.rect = lambda h: (0, 0, 200, 100)
    d.picture = lambda win, widest=0: screen.png(200, 100, np.dstack([grey, grey, grey, grey]).tobytes())
    d.unnamed = [Item(0, "button", "", (10, 10, 50, 50), ref="a"), Item(0, "button", "", (60, 10, 100, 50), ref="b"), Item(0, "button", "", (120, 10, 160, 50), ref="c")]
    monkeypatch.setattr(icons.sys, "platform", "win32")
    return d


def test_unnamed_buttons_get_the_name_of_their_picture(monkeypatch):
    d = window(monkeypatch)
    every = icons.add(d, d.win, list(d.list))
    assert [(i.id, i.name) for i in every] == [(1, "Export"), (2, "search icon"), (3, "delete icon")]
    assert not pilot.risky(every[1]) and pilot.risky(every[2]) and [i.name for i in screen.pinpoint(every, "the search icon", sure=0.89)] == ["search icon"]
    d.picture = lambda *a, **k: (_ for _ in ()).throw(OSError())
    assert icons.add(window_without_picture(d), d.win, list(d.list)) == d.list


def window_without_picture(d):
    return d


@pytest.mark.parametrize("name,asks", [("send icon", True), ("close icon", True), ("cart icon", True), ("check icon", True), ("upload icon", True), ("menu icon", False), ("play icon", False)])
def test_what_an_icon_may_do_without_asking(name, asks):
    assert pilot.risky(Item(1, "button", name, (0, 0, 9, 9))) is asks


def test_without_numpy_nothing_changes(monkeypatch):
    d = window(monkeypatch)
    monkeypatch.setattr(icons, "_net", lambda: None)
    assert icons.add(d, d.win, list(d.list)) == d.list and look.icons is icons
