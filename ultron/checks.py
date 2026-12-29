"""Check Ultron: tries each part and says whether it works, isn't working or isn't installed, and
what to do about it. It opens WhatsApp and Phone Link to look, but never presses anything in them,
so it can't send a message or make a call. Nothing private ends up in a result: no names, titles or text."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ultron import config, languages, llm, meaning, screen, settings, system

log = logging.getLogger(__name__)
WORKS, BROKEN, MISSING = "working", "not working", "not installed"
PATIENCE = 12  # seconds for an app to open
Result = tuple[str, str, str]  # state, what was found, how to fix it
WINDOWS_ONLY: Result = (MISSING, "This part only exists on Windows.", "")
SOUND = "Settings > System > Sound"


def microphone(seconds: float = 1.5) -> Result:
    if not settings.load()["listening"]:
        return BROKEN, "Ultron is muted.", 'Right-click the tray icon and tick Listen for "Ultron".'
    try:
        import numpy as np

        from ultron import voice
    except ImportError:
        return MISSING, "The voice part isn't installed.", "Install Ultron again with Ultron-Setup.exe."
    if not voice._mics():
        return MISSING, "Windows has no microphone.", f"Plug one in, or turn it on in {SOUND}."
    mic, peak = None, 0.0
    try:
        mic = voice.Microphone()
        for _ in range(int(seconds * voice.SEC)):
            peak = max(peak, float(np.abs(mic.read()).max()))
    except Exception as exc:
        log.warning("Check: microphone failed: %r", exc)
        return BROKEN, "The microphone wouldn't open.", "Close other apps that use it, or pick another one in the tray menu."
    finally:
        if mic:
            mic.close()
    if peak < 1e-5:
        return BROKEN, "The microphone only gives silence.", ("In Settings > Privacy & security > Microphone, turn on \"Let desktop apps access your "
                                                              "microphone\". Also look for a mute key on the laptop or headset.")
    return WORKS, "Sound is coming in.", ""


def speaker() -> Result:
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        return MISSING, "The voice part isn't installed.", "Install Ultron again with Ultron-Setup.exe."
    try:
        info = sd.query_devices(None, "output")
    except Exception:
        return MISSING, "Windows has no speaker.", f"Plug one in, or turn it on in {SOUND}."
    try:
        rate = int(info["default_samplerate"])
        t = np.arange(int(0.5 * rate)) / rate
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
            out.write((0.2 * np.sin(2 * np.pi * 660 * t) * np.sin(np.pi * t / t[-1])).astype(np.float32).reshape(-1, 1))
    except Exception as exc:
        log.warning("Check: speaker failed: %r", exc)
        return BROKEN, "The speaker wouldn't play.", f"Pick a working output in {SOUND}."
    return WORKS, f"A short tone was played. If you didn't hear it, turn the volume up or pick another output in {SOUND}.", ""


async def ai() -> Result:
    cloud = [m for m in config.models() if not m.local]
    problems, good = [], []
    for model in cloud:
        problem = re.sub(r"^Saved, but (.)", lambda m: m[1].upper(), await llm.try_key(model))
        (problems.append(problem) if problem else good.append(model.host))
    if good:
        rest = f" Not working: {' '.join(problems)}" if problems else ""
        return WORKS, f"{' and '.join(good)} answered.{rest}", ""
    local = config.models()[-1]
    if not await llm.try_key(local):
        return WORKS, "Your local Ollama model answered." + (f" Not working: {' '.join(problems)}" if problems else ""), ""
    if not cloud:
        return MISSING, "There is no AI key yet.", "Open the AI tab, choose a provider and paste a key. NVIDIA, OpenRouter and Gemini have free ones."
    return BROKEN, " ".join(problems), "Open the AI tab and save the key again, or add a second provider as a backup."


def screen_reading() -> Result:
    from ultron import look

    if not screen.AVAILABLE:
        return WINDOWS_ONLY
    if not settings.load()["screen"]:
        return BROKEN, "Looking at your screen is switched off.", "Right-click the tray icon and tick Let Ultron use my screen."
    try:
        desk = screen.desktop()
        found = sum(len(desk.items(w)) for w in desk.windows()[:3])
    except Exception as exc:
        log.warning("Check: screen failed: %r", exc)
        found = 0
    if not found:
        return BROKEN, "Ultron can't read the windows on your screen.", "Restart Ultron. If the app in front runs as administrator, close it and check again."
    if "ultron" not in look.read_picture((Path(__file__).parent / "web" / "check.png").read_bytes()).lower():
        if not screen.WINDOWS:
            return BROKEN, "Windows with text can be read, but pictures and scans can't.", "Install Tesseract, on Ubuntu with: sudo apt install tesseract-ocr"
        return BROKEN, "Windows with text can be read, but pictures and scans can't.", (
            "In Settings > Time & language > Language & region, open your language's options and install its optical character recognition.")
    return WORKS, "Text in windows and in pictures can be read.", ""


def finding_apps() -> Result:
    found = system.installed(fresh=True)
    if sys.platform != "win32":
        return (WORKS, f"I can open {len(found)} apps.", "") if found else (BROKEN, "I can't see any apps.", "Restart Ultron.")
    store_apps = sum("!" in start for start in found.values())  # their address has a ! in it
    if not store_apps:
        return BROKEN, f"I can see {len(found)} apps, but none from the Microsoft Store.", "Restart Ultron. If it stays like this, PowerShell may be blocked on this computer."
    return WORKS, f"I can open {len(found)} apps, {store_apps} of them Windows or Microsoft Store apps.", ""


def understanding() -> Result:
    if settings.load()["light"]:
        return MISSING, "Not used in light mode.", ""
    if languages.code() != "en":
        return MISSING, "The meaning model only knows English. Ultron works without it.", ""
    near = meaning.closest("How do cells divide?", ["Mitosis splits one cell into two.", "The rent is due on the first."])
    if not near:
        return BROKEN, "The meaning model isn't here yet, so searching your files and old conversations goes by words only.", "It downloads by itself (83 MB). Leave Ultron on for a few minutes with internet."
    return (WORKS, "Ultron can search by meaning.", "") if near[0] > near[1] + 0.1 else (BROKEN, "The meaning model gives strange answers.", "Install Ultron again.")


def phone_link_installed() -> bool:
    """Whether Windows knows the app, by the kind of link it opens or by its package."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "ms-phone"))
        return True
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                                                      r"\CurrentVersion\AppModel\Repository\Packages") as key:
            return any("microsoft.yourphone" in winreg.EnumKey(key, i).lower() for i in range(winreg.QueryInfoKey(key)[0]))
    except OSError:
        return False


def _opened(link: str, find: Callable[[Any], Any], signed_in: Callable[[Any, Any], bool]) -> str:
    """Open the app and only look at it: "ready", "signed out" or "closed"."""
    desk = screen.desktop()
    if not find(desk):
        system.open_link(link)
    until, win = time.monotonic() + PATIENCE, None
    while time.monotonic() < until:
        win = find(desk)
        if win and signed_in(desk, win):
            return "ready"
        time.sleep(0.5)
    return "signed out" if win else "closed"


def whatsapp() -> Result:
    from ultron import whatsapp as app

    if not screen.WINDOWS:
        return WINDOWS_ONLY
    if not app.installed():
        return MISSING, "The WhatsApp app isn't on this computer.", "Get WhatsApp from the Microsoft Store and link your phone."
    now = settings.load()
    if not (now["screen"] and now["whatsapp"]):
        return BROKEN, "Pressing send in WhatsApp is switched off.", "Right-click the tray icon and tick Press send in WhatsApp after my click, and Let Ultron use my screen."
    state = _opened("whatsapp://", app._window, lambda desk, win: bool(desk.boxes(win)))  # its search box is there once you're signed in
    if state == "ready":
        return WORKS, "WhatsApp is open and Ultron can read it. No message was sent.", ""
    if state == "closed":
        return BROKEN, "WhatsApp didn't open.", "Open WhatsApp yourself, then check again."
    return BROKEN, "WhatsApp is open, but Ultron can't find a place to type.", "Sign in to WhatsApp by linking your phone, then check again."


def phone_link() -> Result:
    if not screen.WINDOWS:
        return WINDOWS_ONLY
    if not phone_link_installed():
        return MISSING, "Phone Link isn't on this computer.", "Get Phone Link from the Microsoft Store and link your phone."
    if not settings.load()["screen"]:
        return BROKEN, "Looking at your screen is switched off.", "Right-click the tray icon and tick Let Ultron use my screen."
    find = lambda desk: next((w for w in desk.windows() if w.app in ("phoneexperiencehost", "yourphone")), None)  # noqa: E731
    state = _opened("ms-phone:", find, lambda desk, win: any(re.match(r"calls\b", i.name, re.I) for i in desk.items(win)))
    if state == "ready":
        return WORKS, "Phone Link is open and has your calls. No call was made.", ""
    if state == "closed":
        return BROKEN, "Phone Link didn't open.", "Open Phone Link yourself, then check again."
    return BROKEN, "Phone Link is open, but shows no Calls page.", "Finish linking your phone, turn Bluetooth on on both, and allow calls in Phone Link's settings."


async def music(player: Any = None) -> Result:
    from ultron import playing

    if sys.platform == "darwin" and not player:
        return WINDOWS_ONLY
    try:
        song = await asyncio.wait_for((player or playing.Music()).now(), 5)
    except ImportError:
        return MISSING, "The part that sees your music isn't installed.", "Install Ultron again with Ultron-Setup.exe."
    except Exception as exc:
        log.warning("Check: music failed: %r", exc)
        return BROKEN, "Windows won't say what is playing.", "Restart your computer, then check again."
    if not settings.load()["playing"]:
        return BROKEN, "Showing music is switched off.", "Right-click the tray icon and tick Show music on the island."
    return WORKS, "Ultron can see the song that is playing." if song else "Ready, but nothing is playing. Play a song and check again to be sure.", ""


def calendar() -> Result:
    from datetime import datetime, timedelta

    from ultron import day

    if not os.environ.get("GOOGLE_CALENDAR_ICS"):
        return MISSING, "No calendar is connected.", "Open the Calendar tab and paste your calendar's secret address."
    try:
        now = datetime.now().astimezone()
        found = day.events(now, now + timedelta(7))
    except Exception as exc:
        log.warning("Check: calendar failed: %s", type(exc).__name__)  # not its words: they may hold the address
        return BROKEN, "The calendar didn't open.", "Check your internet. If that's fine, open the Calendar tab and paste the secret address again."
    return WORKS, f"Your calendar opens. {len(found)} coming up in the next 7 days.", ""


def _on_screen(fn: Callable[[], Result]) -> Callable[[], Any]:
    return lambda: asyncio.wrap_future(screen.THREAD.submit(fn))


CHECKS: dict[str, Callable[[], Any]] = {
    "Microphone": lambda: asyncio.to_thread(microphone),
    "Speaker": lambda: asyncio.to_thread(speaker),
    "AI": lambda: ai(),
    "Calendar": lambda: asyncio.to_thread(calendar),
    "Screen reading": _on_screen(lambda: screen_reading()),
    "Finding apps": lambda: asyncio.to_thread(finding_apps),
    "Understanding": lambda: asyncio.to_thread(understanding),
    "WhatsApp": _on_screen(lambda: whatsapp()),
    "Phone Link": _on_screen(lambda: phone_link()),
    "Music": lambda: music(),
}
last: list[dict[str, str]] = []  # for the problem report


async def run() -> list[dict[str, str]]:
    """One after the other: two of them use the screen, and the tone shouldn't reach the microphone check."""
    out = []
    for name, check in CHECKS.items():
        try:
            state, found, fix = await asyncio.wait_for(check(), 90)
        except Exception as exc:
            log.warning("Check: %s could not finish: %r", name, exc)
            state, found, fix = BROKEN, "The check itself failed.", "Restart Ultron and check again."
        out.append({"name": name, "state": state, "found": found, "fix": fix})
    last[:] = out
    return out
