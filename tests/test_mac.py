"""What can be checked about the Mac without one. The rest is in tests/mac_desktop.py."""

import pytest

from ultron import mac


@pytest.mark.parametrize("combo,want", [("ctrl+c", ["cmd", "c"]), ("ctrl+shift+t", ["cmd", "shift", "t"]), ("ctrl+pagedown", ["ctrl", "tab"]), ("alt+left", ["cmd", "["]), ("f5", ["cmd", "r"]), ("enter", ["enter"]), ("ctrl+home", ["cmd", "up"])])
def test_shortcuts_the_mac_way(combo, want):
    assert mac.keys(combo) == want


def test_every_key_ultron_uses_exists_there():
    from ultron import pilot, quick

    for combo in {*pilot.KEYS, *filter(None, quick.KEYS.values())}:
        assert all(k in mac.CODES for k in mac.keys(combo)), combo
    assert [mac.CODES[c] for c in "aszqo0p["] == [0, 1, 6, 12, 31, 29, 35, 33]


def test_the_song():
    song = mac.parse("Lofi\nSomebody\nplaying\n12,5\n180000\nhttps://i.scdn.co/image/x\n", "Spotify")
    assert song == {"title": "Lofi", "artist": "Somebody", "art": "https://i.scdn.co/image/x", "playing": True, "position": 12.5, "length": 180.0}
    assert mac.parse("Lofi\nSomebody\npaused\n1\n180\n", "Music")["length"] == 180 and mac.parse("", "Music") is None
    assert mac.parse("A\nB\nplaying\n1\n2\nhttps://evil.example/x\n", "Spotify")["art"] == ""
