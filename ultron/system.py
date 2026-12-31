"""The few things that differ per operating system."""

from __future__ import annotations

import difflib
import importlib.util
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


def clean_env() -> dict[str, str]:
    """For other programs: an AppImage tells its own to use the libraries it carries, and those would break theirs."""
    env, inside = dict(os.environ), os.environ.get("APPDIR")
    if inside:
        for name in ("LD_LIBRARY_PATH", "PATH", "XDG_DATA_DIRS", "GSETTINGS_SCHEMA_DIR"):
            kept = [p for p in env.pop(name, "").split(":") if p and not p.startswith(inside)]
            if kept:
                env[name] = ":".join(kept)
    return env


def _first(*commands: list[str], more: dict[str, str] | None = None) -> bool:
    """Run the first of these that exists here and works."""
    for cmd in commands:
        try:
            if subprocess.run(cmd, capture_output=True, timeout=10, env={**clean_env(), **(more or {})}).returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            continue
    return False


_PLAYER = {"play_pause": ("playpause", "play-pause"), "next": ("next track", "next"), "previous": ("previous track", "previous")}


def media(action: str) -> str:
    if sys.platform == "win32" and action in _WIN_KEYS:
        import ctypes

        for _ in range(5 if action.startswith("volume") else 1):  # one press is only 2%
            ctypes.windll.user32.keybd_event(_WIN_KEYS[action], 0, 0, 0)
            ctypes.windll.user32.keybd_event(_WIN_KEYS[action], 0, 2, 0)
        return "Done."
    if sys.platform == "darwin":
        if action in _MAC and _first(["osascript", "-e", _MAC[action]]):
            return "Done."
        if action in _PLAYER:
            for app in ("Spotify", "Music"):
                say = f'if application "{app}" is running then\ntell application "{app}" to {_PLAYER[action][0]}\nelse\nerror\nend if'
                if _first(["osascript", "-e", say]):
                    return "Done."
            raise CantDo("Neither Spotify nor Music is open.")
    if sys.platform.startswith("linux"):
        step = {"volume_up": ("10%+", "+10%"), "volume_down": ("10%-", "-10%")}.get(action)
        if step and _first(["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", step[0]], ["pactl", "set-sink-volume", "@DEFAULT_SINK@", step[1]]):
            return "Done."
        if action == "mute" and _first(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"], ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]):
            return "Done."
        if action in _PLAYER:
            from ultron import linux

            if importlib.util.find_spec("jeepney") and linux.Players().do(action) or _first(["playerctl", _PLAYER[action][1]]):
                return "Done."
            raise CantDo("I can't see a music player. Is one open?")
    raise CantDo(f"I can't do {action.replace('_', ' ')} on this computer yet.")


def volume_now() -> int | None:
    """How loud it is, where the computer says so."""
    try:
        if sys.platform == "darwin":
            return int(subprocess.run(["osascript", "-e", "output volume of (get volume settings)"], capture_output=True, text=True, timeout=5).stdout)
        if sys.platform.startswith("linux"):
            said = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True, timeout=5, env=clean_env()).stdout
            return round(float(said.split()[1]) * 100)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return None


def volume(percent: int) -> str:
    """On Windows the volume keys move it 2% at a time, so go to silence first and count up."""
    if sys.platform == "win32":
        import ctypes

        for key, times in (("volume_down", 50), ("volume_up", round(percent / 2))):
            for _ in range(times):
                ctypes.windll.user32.keybd_event(_WIN_KEYS[key], 0, 0, 0)
                ctypes.windll.user32.keybd_event(_WIN_KEYS[key], 0, 2, 0)
    elif not (_first(["osascript", "-e", f"set volume output volume {percent}"]) if sys.platform == "darwin" else
              _first(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{percent}%"], ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%"])):
        raise CantDo("I can't set the volume on this computer.")
    return f"Volume at {percent}."


def theme(dark: bool) -> str:
    done = "Dark mode is on." if dark else "Light mode is on."
    if sys.platform != "win32":
        if _first(["osascript", "-e", f'tell application "System Events" to tell appearance preferences to set dark mode to {str(dark).lower()}']
                  if sys.platform == "darwin" else
                  ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark" if dark else "default"]):
            return done
        raise CantDo("I couldn't change that on this computer.")
    import ctypes
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(not dark))
    # Tell every open window, without waiting for one that hangs.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 500, None)
    return done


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
_WINDOWS = {"notepad": "notepad.exe", "calculator": "calc.exe", "settings": "ms-settings:", "explorer": "explorer.exe",
             "file explorer": "explorer.exe", "microsoft store": "ms-windows-store:"}
_FINDER = "/System/Library/CoreServices/Finder.app"


def built_in() -> dict[str, str]:
    """What isn't in the list of apps but goes by a name everybody uses."""
    if sys.platform == "darwin":
        return {"finder": _FINDER, "file explorer": _FINDER}
    return _WINDOWS if sys.platform == "win32" else {}


# How people say it, and how speech to text mishears it -> the name on the computer
CALLED = {
    "vs code": "visual studio code", "vscode": "visual studio code", "edge": "microsoft edge", "files": "file explorer",
    **dict.fromkeys(("store", "the store", "app store", "ms store", "windows store", "microsoft", "microsoft apps"), "microsoft store"),
    **dict.fromkeys(("cloud", "cloud ai", "clawed", "clod", "claud", "claude ai"), "claude"),
    **dict.fromkeys(("then", "zenn", "zan", "xen", "zend", "send", "zen browser"), "zen")}
_NOT_APPS = re.compile(r"\b(?:un ?install\w*|read ?me|release notes)\b", re.I)


def installed(fresh: bool = False) -> dict[str, str]:
    """Every app on this computer: its name, and what to start."""
    global _apps
    if not fresh and time.monotonic() - _apps[0] < SETTLED:
        return _apps[1]
    found: dict[str, str] = {}
    ways = {"win32": (_start_apps, _shortcuts, _registered), "darwin": (_bundles,)}.get(sys.platform, (_menu,))
    for part in ways:  # the first one that knows a name wins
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


def _bundles() -> list[tuple[str, str]]:
    """Apps on a Mac."""
    places = [Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")]
    return [(p.stem, str(p)) for place in places for deep in ("*.app", "*/*.app") for p in place.glob(deep) if ".app/" not in str(p.parent) + "/"]


def _menu() -> list[tuple[str, str]]:
    """The apps in the menu of a Linux desktop, Flatpak and Snap ones included."""
    share = [os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share"),
             *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"),
             str(Path.home() / ".local/share/flatpak/exports/share"), "/var/lib/flatpak/exports/share", "/var/lib/snapd/desktop"]
    out = []
    for file in (f for place in dict.fromkeys(share) for f in sorted(Path(place, "applications").glob("*.desktop"))):
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        entry = dict(line.split("=", 1) for line in text.partition("[Desktop Entry]")[2].partition("\n[")[0].splitlines() if "=" in line)
        if entry.get("Type", "").strip() == "Application" and "true" not in (entry.get("NoDisplay", "").strip(), entry.get("Hidden", "").strip()):
            out.append((entry.get("Name", "").strip(), str(file)))
    return out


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
    want = CALLED.get(want, want)
    fit = {a: likeness(want, a) for a in apps}
    best = max(apps, key=lambda a: (fit[a], -len(a)), default="")
    if best and fit[best] >= 0.6:
        return best, []
    near = difflib.get_close_matches(want, [a.lower() for a in apps], 3, 0.5)
    return "", [next(a for a in apps if a.lower() == n) for n in near]


def _start(where: str) -> None:
    if sys.platform == "win32":
        try:
            os.startfile(where)  # type: ignore[attr-defined]
        except OSError:
            if not where.startswith("shell:"):
                raise
            subprocess.Popen(["explorer.exe", where])
    elif sys.platform == "darwin":
        if not _first(["open", where]):
            raise OSError
    # Firefox, Zen and Qt apps only say what is in their windows when they are asked to at the start.
    elif not _first(["gtk-launch", Path(where).stem], ["gio", "launch", where],
                    more={"GNOME_ACCESSIBILITY": "1", "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1"}):
        raise OSError


def _known(name: str) -> tuple[str, str]:
    """An app's real name and what starts it."""
    names = [*built_in(), *installed()]
    real, near = pick(name, names)
    if not real and time.monotonic() - _apps[0] > 5:  # it may have been installed since
        real, near = pick(name, [*built_in(), *installed(fresh=True)])
    if not real:
        raise CantDo(f"I couldn't find an app called {name}." + (f" The closest I have: {', '.join(near)}." if near else ""))
    return (real.title(), built_in()[real]) if real in built_in() else (real, installed()[real])


def open_app(name: str) -> str:
    try:
        real, where = _known(name)
    except CantDo:
        parts = [p for p in re.split(r"\s*(?:,|&|\band\b)\s*", name) if p]
        if len(parts) < 2:
            raise
        return " ".join(open_app(p) for p in parts[:4])  # "open zen and spotify"
    try:
        _start(where)
    except OSError:
        raise CantDo(f"This computer couldn't open {real}.") from None
    return f"Opening {real}."


def quit_app(name: str) -> str:
    """On a Mac: asks politely, so the app can still offer to save."""
    real, _ = _known(name)
    subprocess.Popen(["osascript", "-e", 'on run a\nquit application (item 1 of a)\nend run', real])
    return f"Closing {real}."
