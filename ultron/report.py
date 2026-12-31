"""A problem report that is safe to share.

ultron.log holds what you said, so nothing is ever copied from it. While Ultron runs, `Errors` notes
only what the code itself wrote: the fixed wording of a warning, before anything is filled in, the kind
of error, and the line of code. The report is made of that, versions, switches and check results."""

from __future__ import annotations

import collections
import logging
import os
import platform
import sys
import time
import traceback
from importlib import metadata
from pathlib import Path

from ultron import checks, config, settings, stopwatch

HERE = Path(__file__).parent
SWITCHES = ("listening", "screen", "free", "see", "alone", "quick", "aloud", "calls", "nudges", "ideas", "learn", "whatsapp", "playing", "light", "language")


class Errors(logging.Handler):
    """The last warnings and errors, without what was filled in."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.seen: collections.deque[str] = collections.deque(maxlen=60)

    def emit(self, r: logging.LogRecord) -> None:
        if r.levelno < logging.WARNING and not r.exc_info:
            return
        ours = r.name == "ultron" or r.name.startswith("ultron.")
        # Another library may build its message from anything, so of those only the name counts.
        text = str(r.msg) if ours and isinstance(r.msg, str) else "(message left out)"
        line = f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(r.created))}  {r.levelname}  {r.name}: {text}"
        kinds = [_kind(type(a)) for a in (r.args if isinstance(r.args, tuple) else ()) if isinstance(a, BaseException)]
        if r.exc_info and r.exc_info[0]:
            kinds.append(_kind(r.exc_info[0]))
            for f in traceback.extract_tb(r.exc_info[2])[-8:]:
                where = Path(f.filename)
                own = where.is_relative_to(HERE)
                line += f"\n    {where.relative_to(HERE.parent).as_posix() if own else 'elsewhere'}, line {f.lineno}" + (f", {f.name}" if own else "")
        self.seen.append(line + (f"  [{', '.join(kinds)}]" if kinds else ""))


def _kind(t: type) -> str:
    """Its name, if it is a kind of error that is written down in some code rather than made up on the spot."""
    return t.__name__ if getattr(sys.modules.get(t.__module__), t.__name__, None) is t else "error"


errors = Errors()


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


def _hearing() -> collections.Counter[str]:
    try:
        from ultron.listening import counts
    except ImportError:  # without the voice part
        return collections.Counter()
    return counts


def text() -> str:
    now = settings.load()
    first = config.models()[0]
    known = {host for url, _, _ in config.PROVIDERS.values() if (host := config.Model(url, "").host)}
    lines = [
        "Ultron problem report",
        f"Made {time.strftime('%Y-%m-%d %H:%M')}",
        "",
        "VERSIONS",
        f"Ultron {os.environ.get('ULTRON_VERSION') or 'from the code'}",
        f"{platform.system()} {platform.release()} ({platform.version()}), {platform.machine()}, {os.cpu_count()} processor cores",
        f"Python {sys.version.split()[0]}",
        *(f"{p} {_version(p)}" for p in ("sherpa-onnx", "sounddevice", "numpy", "winrt-runtime")),
        "",
        "SETTINGS",
        *(f"{k}: {'on' if now[k] is True else 'off' if now[k] is False else now[k] if len(now[k]) == 2 else '?'}" for k in SWITCHES),
        f"AI: {'Ollama on this computer' if first.local else first.host if first.host in known else 'another provider'}, {len(config.order())} saved",
        "",
        "CHECK ULTRON",
        # Only the state: the explanations are for you.
        *([f"{c['name']}: {c['state']}" for c in checks.last] or ["Not run since Ultron started."]),
        "",
        "HEARING (how often, since the start)",
        *([f"{what}: {n}" for what, n in _hearing().most_common()] or ["Nothing yet."]),
        f"Knows your voice: {'yes' if (config.HOME / 'voice.npz').exists() else 'no'}",
        "",
        "SPEED",
        *stopwatch.usual(),
        "",
        "ERRORS (newest last, without any names or words of yours)",
        *(list(errors.seen) or ["None since Ultron started."]),
    ]
    return "\n".join(lines) + "\n"
