"""Puts everything the backend needs into shell/build/backend, so the installed app needs neither
Python nor uv nor the internet to start. Works from any system:  uv run --no-project shell/bundle.py"""

import compileall
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "shell" / "build" / "backend"
PYTHON = "3.13"


def run(*cmd: str, **env: str) -> str:
    return subprocess.run(cmd, check=True, cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.PIPE, text=True).stdout


def main() -> None:
    if sys.version_info[:2] != tuple(map(int, PYTHON.split("."))):
        sys.exit(f"Run this with Python {PYTHON}, so the compiled files fit.")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    fetched = OUT / "fetched"
    run("uv", "python", "install", f"cpython-{PYTHON}-windows-x86_64-none", "--no-bin", UV_PYTHON_INSTALL_DIR=str(fetched))
    # The full version number: the shorter name beside it is only a link to this folder.
    shutil.move(next(p for p in fetched.iterdir() if re.match(r"cpython-3\.\d+\.\d+-", p.name)), OUT / "python")
    shutil.rmtree(fetched)
    site = OUT / "python" / "Lib" / "site-packages"
    wanted = OUT / "requirements.txt"  # exact versions with their fingerprints, from uv.lock
    wanted.write_text(run("uv", "export", "-q", "--frozen", "--extra", "voice", "--no-dev", "--no-emit-project"), encoding="utf-8")
    run("uv", "pip", "install", "-q", "--python-platform", "x86_64-pc-windows-msvc", "--python-version", PYTHON,
        "--only-binary", ":all:", "--require-hashes", "--target", str(site), "-r", str(wanted))
    wanted.unlink()
    shutil.copytree(ROOT / "ultron", site / "ultron", ignore=shutil.ignore_patterns("__pycache__"))
    for extra in ("tcl", "include", "libs", "Scripts", "Lib/test", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/ensurepip",
                  "Lib/site-packages/pip", "Lib/site-packages/bin", "Lib/site-packages/Scripts"):
        shutil.rmtree(OUT / "python" / extra, ignore_errors=True)
    for link in [p for p in OUT.rglob("*") if p.is_symlink()]:  # none is needed, and the packer stops at a broken one
        link.unlink()
    # Compiled once here, so the first start on a slow laptop isn't spent on it.
    compileall.compile_dir(OUT / "python" / "Lib", quiet=2, workers=0, invalidation_mode=compileall.py_compile.PycInvalidationMode.UNCHECKED_HASH)
    print(f"{sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.0f} MB in {OUT}")


if __name__ == "__main__":
    main()
