"""The Linux eyes and hands, as far as they can be tried without a desktop. tests/linux_desktop.py does the rest."""

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from test_ultron import home  # noqa: F401
from ultron import linux, look, notice, pilot, playing, screen, system
from ultron.linux import EDITABLE, ENABLED, FOCUSED, MULTI_LINE, Node
from ultron.screen import Window
from ultron.system import CantDo


def node(role, name="", *states, at=(0, 0, 50, 20), number=0):
    return Node(("x", f"/{role}{name}"), role, name, sum(1 << s for s in (ENABLED, *states)), number == 40 or role == "password text", at)


def test_passwords_are_never_read():
    nodes = [node("label", "Your password", at=(0, 0, 50, 20)), node("entry", "", EDITABLE, at=(0, 30, 50, 50)), node("entry", "Name", EDITABLE, at=(0, 60, 50, 80)),
             node("text box", "Anything", EDITABLE, at=(0, 90, 50, 110)), node("text box", "Notes", EDITABLE, MULTI_LINE, at=(0, 120, 50, 140)),
             node("text box", "", EDITABLE, at=(0, 150, 50, 170), number=40), node("entry", "Contraseña", EDITABLE, at=(0, 180, 50, 200))]
    linux.hide_secrets(nodes)
    assert [n.secret for n in nodes] == [False, True, False, False, False, True, True]
    assert [linux.readable(n) for n in nodes] == [True, False, True, False, True, False, False]  # GTK 4 doesn't say when a one-line box is hidden

    asked = []
    r = linux.Reader()
    r._bus = lambda: SimpleNamespace(ask=lambda calls: asked.append(len(calls)) or ["text"] * len(calls))
    assert r.texts(nodes) == ["text", "", "text", "", "text", "", ""] and asked == [3]


class Eyes(linux.Eyes):
    def __init__(self, *nodes):
        super().__init__()
        self.nodes = list(nodes)
        self.reader = SimpleNamespace(texts=lambda ns, _limit=0: ["x" if n.role == "entry" else "" for n in ns], chosen=lambda _ns: "")

    def find(self, _name=""):
        return Window(1, "Form", "form")

    def _inside(self, _win, reading=False):
        return self.nodes


def test_what_is_in_a_window():
    e = Eyes(node("push button", "Send", at=(0, 40, 50, 60)), node("entry", "To", EDITABLE, FOCUSED, at=(0, 0, 50, 20)), node("panel", "Nothing"), node("password text", "", EDITABLE, at=(0, 20, 50, 38)))
    items = e.items(e.find())
    assert [(i.id, i.kind, i.name, i.password) for i in items] == [(1, "textbox", "To", False), (2, "textbox", "", True), (3, "button", "Send", False)]
    assert e.focused().kind == "textbox" and [b.name for b, _ in e.boxes(e.find())] == ["To"]


def test_places_that_make_no_sense_are_not_used():
    assert linux.in_one_heap([node("button", str(i)) for i in range(4)])
    assert not linux.in_one_heap([node("button", str(i), at=(0, 30 * i, 50, 30 * i + 20)) for i in range(4)]) and not linux.in_one_heap([node("button")])


@pytest.mark.parametrize("names,app", [(["org.gnome.Terminal"], "terminal"), (["Navigator", "firefox"], "navigator"), (["harmless", "keepassxc"], "keepassxc"), (["python3.12"], "python3.12")])
def test_an_app_cannot_hide_behind_another_name(names, app):
    assert linux._app_name([linux._short(n) for n in names]) == app


@pytest.mark.parametrize("app", ["terminal", "konsole", "xterm", "ptyxis", "gcr-prompter", "polkit-gnome-authentication-agent-1", "keepassxc"])
def test_off_limits_on_linux_too(app):
    with pytest.raises(pilot.NotAllowed):
        pilot.allowed_window(Window(1, "x", app))


def test_wayland_says_what_it_cannot_do():
    w = linux.Wayland()
    for ask in (lambda: w.press("enter"), lambda: w.place(None, "left"), lambda: w.close(None), lambda: w.drag((0, 0), (1, 1)), lambda: w.click((1, 1), right=True)):
        with pytest.raises(CantDo, match="Wayland"):
            ask()
    done = []
    w.reader = SimpleNamespace(_bus=lambda: SimpleNamespace(one=lambda *a: done.append(a[1]) or True))
    w.last = [node("button", "Export", at=(0, 0, 100, 30)), node("label", "Export", at=(10, 5, 60, 20))]
    w.click((30, 10))
    assert done == ["/buttonExport"]  # the button, not the words on it


def test_tesseract_words_and_places():
    head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
    rows = ["1\t1\t0\t0\t0\t0\t0\t0\t900\t500\t-1\t", "5\t1\t1\t1\t1\t1\t10\t10\t40\t12\t96\tSave", "5\t1\t1\t1\t1\t2\t55\t10\t15\t12\t91\tas", "5\t1\t1\t1\t2\t1\t10\t40\t9\t12\t12\t~~"]
    assert linux.tsv("\n".join([head, *rows])) == [[("Save", 10, 10, 40, 12), ("as", 55, 10, 15, 12)]]
    small = screen.png(30, 10, bytes(range(200)) * 6)
    big, times = linux.enlarge(small)
    assert times == 2 and big[16:24] == (60).to_bytes(4, "big") + (20).to_bytes(4, "big") and linux.enlarge(b"\x89PNG not really") == (b"\x89PNG not really", 1)


def test_without_tesseract_nothing_breaks(monkeypatch):
    monkeypatch.setattr(linux.shutil, "which", lambda _n: None)
    assert linux.words(b"png") == []


def test_other_programs_get_their_own_libraries(monkeypatch):
    monkeypatch.setenv("APPDIR", "/tmp/.mount_Ultron")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/.mount_Ultron/usr/lib:/opt/mine")
    monkeypatch.setenv("PATH", "/tmp/.mount_Ultron:/usr/bin")
    assert system.clean_env()["LD_LIBRARY_PATH"] == "/opt/mine" and system.clean_env()["PATH"] == "/usr/bin"


@pytest.mark.skipif(screen.WINDOWS, reason="file addresses look different there")
def test_the_song_on_linux(monkeypatch, tmp_path):
    cover = tmp_path / "a b.png"
    cover.write_bytes(b"\x89PNG\r\n")
    v = lambda x: ("v", x)  # noqa: E731
    said = {"PlaybackStatus": v("Playing"), "Position": v(5_000_000), "Metadata": v({"xesam:title": v("Drive"), "xesam:artist": v(["A", "B"]), "mpris:length": v(9_000_000),
                                                                                      "mpris:artUrl": v(cover.as_uri())})}
    idle = {"PlaybackStatus": v("Stopped"), "Metadata": v({})}
    did = []
    bus = SimpleNamespace(one=lambda *a: did.append(a) or ["org.mpris.MediaPlayer2.idle", "org.mpris.MediaPlayer2.x", "other"], ask=lambda calls, _t=0: [idle, said])
    m = playing.LinuxMusic()
    m.players.bus = bus
    song = asyncio.run(m.now())
    assert (song["title"], song["artist"], song["playing"], song["position"], song["length"]) == ("Drive", "A, B", True, 5, 9) and song["art"].startswith("data:image/png")
    assert m.players.do("next") and did[-1][0] == "org.mpris.MediaPlayer2.x" and did[-1][3] == "Next"
    cover.write_text("<svg onload=alert(1)>")
    assert linux.art(cover.as_uri(), 1000) == "" and linux.art("http://192.168.1.1/x.png", 1000) == ""


def test_battery_without_windows(monkeypatch):
    import psutil

    monkeypatch.setattr(psutil, "sensors_battery", lambda: SimpleNamespace(percent=41.6, power_plugged=False), raising=False)
    monkeypatch.setattr(notice.sys, "platform", "linux")
    assert notice.power() == (42, False)


@pytest.mark.skipif(not screen.sys.platform.startswith("linux"), reason="uses the Linux clipboard")
def test_copying(monkeypatch):
    got = []
    monkeypatch.setattr(linux, "wayland", lambda: False)
    monkeypatch.setattr(linux.shutil, "which", lambda n: n if n == "xsel" else None)
    monkeypatch.setattr(linux.subprocess, "run", lambda cmd, **k: got.append((cmd[0], k["input"])) or subprocess.CompletedProcess(cmd, 0))
    assert look.copy_text("Übung").startswith("Copied") and got == [("xsel", "Übung".encode())]
