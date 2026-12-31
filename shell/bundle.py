"""Puts everything the backend needs into shell/build/backend, so the installed app needs neither
Python nor uv nor the internet to start. For this computer, or for the system you name:

    uv run --no-project shell/bundle.py [windows-x64 | mac-arm64 | linux-x64]
"""

import compileall
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "shell" / "build" / "backend"
PYTHON = "3.13"
# name: (Python for it, packages for it)
SYSTEMS = {
    "windows-x64": ("windows-x86_64-none", "x86_64-pc-windows-msvc"),
    "mac-arm64": ("macos-aarch64-none", "aarch64-apple-darwin"),
    "linux-x64": ("linux-x86_64-gnu", "x86_64-manylinux_2_28"),
}


def here() -> str:
    if sys.platform == "darwin":
        return "mac-arm64" if platform.machine() == "arm64" else "an Apple chip: Intel Macs aren't supported"
    return "windows-x64" if sys.platform == "win32" else "linux-x64"


def run(*cmd: str, **env: str) -> str:
    return subprocess.run(cmd, check=True, cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.PIPE, text=True).stdout


def bring_sound() -> None:
    """Linux has no sound library of its own in the packages, and many computers don't have it. Taken from this one."""
    (OUT / "python" / "sound").mkdir()
    for name in ("libportaudio.so.2", "libjack.so.0"):
        found = next((p for d in ("/usr/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib") if (p := Path(d, name)).exists()), None)
        if not found:
            sys.exit(f"{name} is missing here. On Ubuntu:  sudo apt-get install libportaudio2")
        shutil.copy(found.resolve(), OUT / "python" / "sound" / name)


def privacy() -> str:
    """PRIVACY.md as plain text, for the installer to show."""
    out = []
    for line in (ROOT / "PRIVACY.md").read_text(encoding="utf-8").splitlines():
        line = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: f"{m[1]} ({m[2]})" if m[2].startswith("http") else m[1], line).replace("`", "")
        if line.startswith("|"):
            what, where, when, stop = [c.strip() for c in line.strip("|").split("|")] if line.count("|") == 5 else sys.exit(f"PRIVACY.md: four columns are expected here: {line}")
            if what != "What" and not set(what) <= {"-"}:
                out.append(f"- {what}.\n  Goes to: {where}.\n  When: {when}." + (f"\n  To stop it: {stop}." if stop else ""))
        else:
            out.append(line.lstrip("# "))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def main() -> None:
    system = sys.argv[1] if len(sys.argv) > 1 else here()
    if system not in SYSTEMS:
        sys.exit(f"Choose one of: {', '.join(SYSTEMS)}")
    build, packages = SYSTEMS[system]
    (ROOT / "shell" / "build").mkdir(exist_ok=True)
    (ROOT / "shell" / "build" / "privacy.txt").write_bytes(privacy().replace("\n", "\r\n").encode("utf-16"))
    if sys.version_info[:2] != tuple(map(int, PYTHON.split("."))):
        sys.exit(f"Run this with Python {PYTHON}, so the compiled files fit.")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    fetched = OUT / "fetched"
    run("uv", "python", "install", f"cpython-{PYTHON}-{build}", "--no-bin", UV_PYTHON_INSTALL_DIR=str(fetched))
    # The full version number: the shorter name beside it is only a link to this folder.
    shutil.move(next(p for p in fetched.iterdir() if re.match(r"cpython-3\.\d+\.\d+-", p.name)), OUT / "python")
    shutil.rmtree(fetched)
    windows = system.startswith("windows")
    lib = OUT / "python" / ("Lib" if windows else f"lib/python{PYTHON}")
    site = lib / "site-packages"
    wanted = OUT / "requirements.txt"  # exact versions with their fingerprints, from uv.lock
    wanted.write_text(run("uv", "export", "-q", "--frozen", "--extra", "voice", "--no-dev", "--no-emit-project"), encoding="utf-8")
    run("uv", "pip", "install", "-q", "--python-platform", packages, "--python-version", PYTHON,
        "--only-binary", ":all:", "--require-hashes", "--target", str(site), "-r", str(wanted))
    wanted.unlink()
    shutil.copytree(ROOT / "ultron", site / "ultron", ignore=shutil.ignore_patterns("__pycache__"))
    for extra in ("tcl", "include", "libs", "Scripts", "share"):
        shutil.rmtree(OUT / "python" / extra, ignore_errors=True)
    for extra in ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages/pip", "site-packages/bin", "site-packages/Scripts"):
        shutil.rmtree(lib / extra, ignore_errors=True)
    if not windows:
        python = OUT / "python" / "bin"
        (python / "python3").unlink()
        (python / f"python{PYTHON}").rename(python / "python3")
        for other in [p for p in python.iterdir() if p.name != "python3"]:
            other.unlink()
    if system == "linux-x64":
        bring_sound()
    for link in [p for p in OUT.rglob("*") if p.is_symlink()]:  # none is needed, and the packer stops at a broken one
        link.unlink()
    # Compiled once here, so the first start on a slow laptop isn't spent on it.
    compileall.compile_dir(lib, quiet=2, workers=0, invalidation_mode=compileall.py_compile.PycInvalidationMode.UNCHECKED_HASH)
    print(f"{sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.0f} MB for {system} in {OUT}")


if __name__ == "__main__":
    main()
