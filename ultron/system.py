"""The few things that differ per operating system."""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path

log = logging.getLogger(__name__)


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


def likeness(said: str, name: str) -> float:
    """How well a name on the computer fits what you said: 1 is exactly it, below 0.6 is something else."""
    a, b = (" ".join(re.findall(r"[^\W_]+", t.lower())) for t in (said, name))
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a.replace(" ", "") == b.replace(" ", ""):  # "whats app"
        return 0.98
    if f" {a} " in f" {b} ":
        return 0.9
    if len(a) > 2 and a.replace(" ", "") in b.replace(" ", ""):
        return 0.8
    if len(b) > 3 and f" {b} " in f" {a} ":  # "claude desktop" for Claude
        return 0.75
    alike = difflib.SequenceMatcher(None, a, b).ratio()
    return alike * 0.8 if min(len(a), len(b)) > 3 and alike >= 0.8 else 0.0


SETTLED = 600  # seconds the list of apps is trusted before it is made again
_apps: tuple[float, dict[str, str]] = (-SETTLED, {})
_BUILT_IN = {"notepad": "notepad.exe", "calculator": "calc.exe", "settings": "ms-settings:", "explorer": "explorer.exe",
             "file explorer": "explorer.exe", "microsoft store": "ms-windows-store:"}
# How people say it, and how speech to text mishears it -> the name on the computer
_CALLED = {
    "vs code": "visual studio code", "vscode": "visual studio code", "edge": "microsoft edge", "files": "file explorer",
    **dict.fromkeys(("store", "the store", "app store", "ms store", "windows store", "microsoft", "microsoft apps"), "microsoft store"),
    **dict.fromkeys(("cloud", "cloud ai", "clawed", "clod", "claud", "claude ai"), "claude")}
_NOT_APPS = re.compile(r"\b(?:un ?install\w*|read ?me|release notes)\b", re.I)


def installed(fresh: bool = False) -> dict[str, str]:
    """Every app on this Windows computer: its name, and what to start."""
    global _apps
    if not fresh and time.monotonic() - _apps[0] < SETTLED:
        return _apps[1]
    found: dict[str, str] = {}
    for part in (_start_apps, _shortcuts, _registered):  # the first one that knows a name wins
        try:
            for name, start in part():
                if name and start and not _NOT_APPS.search(name) and name.lower() not in {n.lower() for n in found}:
                    found[name] = start
        except Exception as exc:  # one way may be blocked on this computer: the others still count
            log.warning("Couldn't list apps with %s: %s", part.__name__, type(exc).__name__)
    _apps = (time.monotonic(), found)
    return found


def warm_up() -> None:
    """Make the list before you first ask: Windows takes a few seconds for it."""
    if sys.platform == "win32":
        installed()


def _start_apps() -> list[tuple[str, str]]:
    """What the Start menu lists, apps from the Microsoft Store included. Those have no shortcut file."""
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)"],
        capture_output=True, timeout=30, check=True, creationflags=0x08000000)
    return start_apps(done.stdout.decode("utf-8-sig", "replace"))


def start_apps(listed: str) -> list[tuple[str, str]]:
    rows = json.loads(listed or "[]")
    return [(r["Name"], "shell:AppsFolder\\" + r["AppID"]) for r in rows if r.get("Name") and r.get("AppID")]


def _shortcuts() -> list[tuple[str, str]]:
    places = [Path(os.environ[base]) / "Microsoft/Windows/Start Menu/Programs" for base in ("APPDATA", "PROGRAMDATA") if os.environ.get(base)]
    places += [Path(os.environ[base]) / "Desktop" for base in ("USERPROFILE", "PUBLIC") if os.environ.get(base)]
    return [(p.stem, str(p)) for place in places for p in place.rglob("*.lnk")]


def _registered() -> list[tuple[str, str]]:
    """Programs that told Windows where they are, even without a shortcut."""
    import winreg

    out = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    exe = winreg.EnumKey(key, i)
                    out.append((exe.lower().removesuffix(".exe"), exe))
        except OSError:
            continue
    return out


def pick(name: str, apps: Iterable[str]) -> tuple[str, list[str]]:
    """The app somebody means, or '' and the names that come closest."""
    apps = list(apps)
    want = re.sub(r"^(?:the|my) | (?:app|application|program)$", "", " ".join(name.lower().split()))
    exact = next((a for a in apps if a.lower() == want), "")
    if exact:
        return exact, []
    want = _CALLED.get(want, want)
    fit = {a: likeness(want, a) for a in apps}
    best = max(apps, key=lambda a: (fit[a], -len(a)), default="")
    if best and fit[best] >= 0.6:
        return best, []
    near = difflib.get_close_matches(want, [a.lower() for a in apps], 3, 0.5)
    return "", [next(a for a in apps if a.lower() == n) for n in near]


def open_app(name: str) -> str:
    if sys.platform == "win32":
        real, near = pick(name, [*_BUILT_IN, *installed()])
        if not real and time.monotonic() - _apps[0] > 5:  # it may have been installed since
            real, near = pick(name, [*_BUILT_IN, *installed(fresh=True)])
        if not real:
            raise CantDo(f"I couldn't find an app called {name}." + (f" The closest I have: {', '.join(near)}." if near else ""))
        start = _BUILT_IN.get(real) or installed()[real]
        try:
            os.startfile(start)  # type: ignore[attr-defined]
        except OSError:
            if not start.startswith("shell:"):
                raise CantDo(f"Windows couldn't open {real}.") from None
            subprocess.Popen(["explorer.exe", start])
        return f"Opening {real if real not in _BUILT_IN else real.title()}."
    want = name.lower().strip()
    cmd = ["open", "-a", name] if sys.platform == "darwin" else ["gtk-launch", want]
    try:
        ok = subprocess.run(cmd, capture_output=True, timeout=10).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        raise CantDo(f"I couldn't find an app called {name}.")
    return f"Opening {name}."
