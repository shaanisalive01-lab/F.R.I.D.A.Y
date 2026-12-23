"""The few things that differ per operating system."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


class CantDo(Exception):
    """This computer couldn't do it; the text says why."""


_WIN_KEYS = {"mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "next": 0xB0, "previous": 0xB1, "play_pause": 0xB3}
_MAC = {
    "mute": "set volume output muted (not (output muted of (get volume settings)))",
    "volume_up": "set volume output volume ((output volume of (get volume settings)) + 10)",
    "volume_down": "set volume output volume ((output volume of (get volume settings)) - 10)",
}


def media(action: str) -> str:
    if sys.platform == "win32" and action in _WIN_KEYS:
        import ctypes

        for _ in range(5 if action.startswith("volume") else 1):  # one press is only 2%
            ctypes.windll.user32.keybd_event(_WIN_KEYS[action], 0, 0, 0)
            ctypes.windll.user32.keybd_event(_WIN_KEYS[action], 0, 2, 0)
        return "Done."
    if sys.platform == "darwin" and action in _MAC:
        subprocess.run(["osascript", "-e", _MAC[action]], check=True, timeout=10)
        return "Done."
    raise CantDo(f"I can't do {action.replace('_', ' ')} on this computer yet.")


def volume(percent: int) -> str:
    """The volume keys move it 2% at a time, so go to silence first and count up."""
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", f"set volume output volume {percent}"], check=True, timeout=10)
        return f"Volume at {percent}."
    if sys.platform != "win32":
        raise CantDo("I can't set the volume on this computer yet.")
    import ctypes

    for key, times in (("volume_down", 50), ("volume_up", round(percent / 2))):
        for _ in range(times):
            ctypes.windll.user32.keybd_event(_WIN_KEYS[key], 0, 0, 0)
            ctypes.windll.user32.keybd_event(_WIN_KEYS[key], 0, 2, 0)
    return f"Volume at {percent}."


def theme(dark: bool) -> str:
    if sys.platform != "win32":
        raise CantDo("I can only change that on Windows.")
    import ctypes
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(not dark))
    # Tell every open window, without waiting for one that hangs.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 500, None)
    return "Dark mode is on." if dark else "Light mode is on."


def open_link(url: str) -> None:
    """Hand a link such as tel:, or a document, to whichever app this computer uses for it."""
    if sys.platform == "win32":
        os.startfile(url)  # type: ignore[attr-defined]
        return
    try:
        ok = subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", url], capture_output=True, timeout=10).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        raise CantDo("This computer has no app for that.")


def open_app(name: str) -> str:
    want = name.lower().strip()
    if sys.platform == "win32":
        links = [
            p
            for base in ("APPDATA", "PROGRAMDATA")
            for p in Path(os.environ.get(base, "")).joinpath("Microsoft/Windows/Start Menu/Programs").rglob("*.lnk")
            if want in p.stem.lower() and "uninstall" not in p.stem.lower()
        ]
        builtin = {"notepad": "notepad.exe", "calculator": "calc.exe", "settings": "ms-settings:", "explorer": "explorer.exe"}
        if want in builtin:
            os.startfile(builtin[want])  # type: ignore[attr-defined]
        elif links:
            os.startfile(min(links, key=lambda p: len(p.stem)))  # type: ignore[attr-defined]
        else:
            raise CantDo(f"I couldn't find an app called {name}.")
        return f"Opening {name}."
    cmd = ["open", "-a", name] if sys.platform == "darwin" else ["gtk-launch", want]
    try:
        ok = subprocess.run(cmd, capture_output=True, timeout=10).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        raise CantDo(f"I couldn't find an app called {name}.")
    return f"Opening {name}."
