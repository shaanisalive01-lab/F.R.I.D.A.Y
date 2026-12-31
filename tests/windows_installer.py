"""The Windows installer for real: its page, both answers, an update, and removing it.  windows_installer.py <Ultron-Setup.exe> <picture.png>"""

import base64
import ctypes
import os
import subprocess
import sys
import time
import urllib.request
import winreg
from pathlib import Path

from ultron import screen

SETUP, PICTURE = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
HOME = Path(os.environ["LOCALAPPDATA"], "Programs", "ultron")
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
run = lambda f, *a: screen.THREAD.submit(f, *a).result()  # noqa: E731


def until(what, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if got := what():
                return got
        except Exception as exc:  # noqa: F841
            pass
        time.sleep(0.5)
    raise AssertionError(f"It took too long. Windows: {[(w.app, w.title) for w in run(run(screen.desktop).windows)]}; files: {[p.name for p in HOME.glob('*')][:40]}")


def starts() -> dict:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        return {n: v for i in range(winreg.QueryInfoKey(k)[1]) for n, v, _ in [winreg.EnumValue(k, i)] if "ultron" in (n + str(v)).lower()}


def answers() -> bool:
    return urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=2).status == 200


def close() -> None:
    subprocess.run(["taskkill", "/im", "Ultron.exe", "/f", "/t"], capture_output=True)
    time.sleep(3)


def in_box(window: int) -> str:
    """What the box to read in holds, asked from the box itself."""
    u = ctypes.windll.user32
    u.FindWindowExW.restype = ctypes.c_void_p
    u.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
    inner, box = None, None
    while not box and (inner := u.FindWindowExW(window, inner, "#32770", None)):
        box = u.FindWindowExW(inner, None, "Edit", None)
    if not box:
        return ""
    size = u.SendMessageW(box, 0x000E, 0, None) + 1
    text = ctypes.create_unicode_buffer(size)
    u.SendMessageW(box, 0x000D, size, ctypes.cast(text, ctypes.c_void_p))
    return text.value


def page(desk):
    return until(lambda: next((w for w in run(desk.windows) if w.title.startswith("Ultron Setup")), None), 60)


def ended(setup, after: str) -> None:
    """The installer itself has to end: while one runs, Windows doesn't open another, and no update either."""
    began = time.monotonic()
    try:
        code = setup.wait(90)
    except subprocess.TimeoutExpired:
        show = "Get-CimInstance Win32_Process | ? { $_.Name -match 'ultron|setup|Au_' } | Select ProcessId, ParentProcessId, Name, CommandLine | Format-List"
        print(subprocess.run(["powershell", "-NoProfile", "-Command", show], capture_output=True, text=True).stdout)
        raise AssertionError(f"the installer still runs {after}") from None
    print(f"  the installer ended with {code}, {time.monotonic() - began:.1f} s after Ultron answered")


def install(desk, tick: bool) -> None:
    setup = subprocess.Popen([str(SETUP)])
    win = page(desk)
    run(desk.focus, win)
    items = until(lambda: (got := run(desk.items, win)) and any(i.kind == "checkbox" for i in got) and got, 20)
    if not PICTURE.exists():
        PICTURE.write_bytes(png := run(desk.picture, win))
        print("PICTURE", base64.b64encode(png).decode(), "END")
    text = in_box(win.hwnd)
    print("  on the page:", [(i.kind, i.name[:60]) for i in items], len(text), "letters in the box")
    assert "There is no Ultron server" in text and "Goes to:" in text and "To stop it:" in text and "open an issue" in text, text[:800]
    if not tick:  # it is ticked at first
        run(screen.tap, desk, next(i for i in items if i.kind == "checkbox"))
        time.sleep(0.5)
    run(screen.tap, desk, next(i for i in items if i.kind == "button" and "install" in i.name.lower()))
    until(answers, 240)
    ended(setup, "after installing")
    time.sleep(4)
    assert not (HOME / "resources" / "start-with-windows").exists(), "the answer is used once"


desk = run(screen.desktop)
assert not starts(), starts()
began = time.monotonic()
install(desk, tick=False)
print(f"  installed in {time.monotonic() - began:.0f} s, not starting with Windows:", starts())
assert not starts()
close()

install(desk, tick=True)
print("  starting with Windows:", starts())
assert len(starts()) == 1 and "--at-login" in next(iter(starts().values()))
close()

made = (HOME / "Ultron.exe").stat().st_ctime
setup = subprocess.Popen([str(SETUP), "--updated", "--force-run"])  # the way an update runs: nothing to click
until(lambda: (HOME / "Ultron.exe").stat().st_ctime != made and answers(), 240)
ended(setup, "after an update")
print("  updated without a question, still starting with Windows:", starts())
assert len(starts()) == 1
close()

subprocess.run([str(next(HOME.glob("Uninstall*.exe"))), "/S"], check=True)
until(lambda: not (HOME / "Ultron.exe").exists(), 90)
time.sleep(2)
print("  removed, and in the list of what starts with Windows:", starts())
assert not starts()
print("All good with the installer.")
