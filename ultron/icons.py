"""Icons without words: what a small picture on a button means, worked out on this computer. A network of 200 KB, trained on ten
free icon sets and tried on four it had never seen (docs/research.md). What isn't clear stays unnamed."""

from __future__ import annotations

import functools
import logging
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)
SIDE = 28
SURE = 0.8
MOST = 40  # in one window
# Pressing one of these does no harm if the guess is wrong or right. Every other icon asks you first.
HARMLESS = {"search", "menu", "settings", "back", "forward", "refresh", "home", "play", "pause", "next", "previous", "sound", "mute", "more", "filter", "folder", "info", "help", "full screen", "calendar", "bell", "user", "star", "bookmark"}
ICON = " icon"


def is_harmless(name: str) -> bool:
    return name.removesuffix(ICON) in HARMLESS


@functools.lru_cache(1)
def _net() -> dict[str, Any] | None:
    try:
        import numpy as np
    except ImportError:  # a light installation
        return None
    with np.load(Path(__file__).parent / "data" / "icons.npz") as f:
        return {k: f[k].astype(np.float32) if f[k].dtype == np.float16 else f[k] for k in f.files}


def pixels(png: bytes) -> Any:
    """Brightness of every pixel of a picture, 0 to 1. None for the kinds of PNG that only other programs write."""
    import numpy as np

    if sys.platform == "darwin":  # its pictures are packed in a way that is slow to undo here
        with tempfile.TemporaryDirectory() as d:
            file, plain = Path(d, "a.png"), Path(d, "a.bmp")
            file.write_bytes(png)
            subprocess.run(["sips", "-s", "format", "bmp", str(file), "--out", str(plain)], capture_output=True, timeout=10)
            b = plain.read_bytes()
        start, (w, h), bits = struct.unpack("<I", b[10:14])[0], struct.unpack("<ii", b[18:26]), struct.unpack("<H", b[28:30])[0] // 8
        row = (w * bits + 3) // 4 * 4
        a = np.frombuffer(b, np.uint8, row * abs(h), start).reshape(abs(h), row)[:, :w * bits].reshape(abs(h), w, bits)[..., :3]
        return (a[::-1] if h > 0 else a).astype(np.float32).mean(-1) / 255
    at, data, (w, h, depth, colour) = 8, b"", struct.unpack(">IIBB", png[16:26])
    while at < len(png):
        size = struct.unpack(">I", png[at:at + 4])[0]
        if png[at + 4:at + 8] == b"IDAT":
            data += png[at + 8:at + 8 + size]
        at += size + 12
    if depth != 8 or colour not in (2, 6):
        return None
    n = 3 if colour == 2 else 4
    a = np.frombuffer(zlib.decompress(data), np.uint8).reshape(h, 1 + w * n)
    if a[:, 0].any():
        return None
    return a[:, 1:].reshape(h, w, n)[..., :3].astype(np.float32).mean(-1) / 255


def _resize(a: Any, h: int, w: int) -> Any:
    import numpy as np

    def line(n: int, m: int) -> tuple[Any, Any, Any]:
        x = np.clip((np.arange(m) + 0.5) * n / m - 0.5, 0, n - 1)
        i = np.minimum(x.astype(int), max(0, n - 2))
        return i, np.minimum(i + 1, n - 1), (x - i).astype(np.float32)

    if a.shape[0] > 2 * h or a.shape[1] > 2 * w:  # average first, or thin lines get lost
        k = max(1, min(a.shape[0] // max(1, h), a.shape[1] // max(1, w)))
        if k > 1:
            a = a[:a.shape[0] // k * k, :a.shape[1] // k * k]
            a = a.reshape(a.shape[0] // k, k, a.shape[1] // k, k).mean((1, 3))
    i, j, f = line(a.shape[0], h)
    a = a[i] * (1 - f[:, None]) + a[j] * f[:, None]
    i, j, f = line(a.shape[1], w)
    return a[:, i] * (1 - f) + a[:, j] * f


def ink(a: Any) -> Any:
    """The drawing itself, whatever its colour and background, in the middle of a small square."""
    import numpy as np

    edge = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    a = np.abs(a - np.median(edge))
    if a.max() < 0.12:
        return None  # nothing is drawn there
    a = np.clip(a / a.max(), 0, 1)
    on = a > 0.25
    # A frame around the button isn't part of the icon.
    r, c = np.where(on.any(1))[0], np.where(on.any(0))[0]
    a = a[r[0]:r[-1] + 1, c[0]:c[-1] + 1]
    h, w = a.shape
    if max(h, w) < 6:
        return None
    k = (SIDE - 4) / max(h, w)
    b = _resize(a, max(1, round(h * k)), max(1, round(w * k)))
    out = np.zeros((SIDE, SIDE), np.float32)
    y, x = (SIDE - b.shape[0]) // 2, (SIDE - b.shape[1]) // 2
    out[y:y + b.shape[0], x:x + b.shape[1]] = b
    return out / max(float(out.max()), 0.3)


def name(a: Any) -> str:
    """What the icon in this piece of a picture is, or nothing when that isn't clear."""
    import numpy as np

    net = _net()
    x = ink(a) if net else None
    if x is None:
        return ""
    x = x[None]
    for layer in "abc":
        p = np.pad(x, ((0, 0), (1, 1), (1, 1)))
        seen = np.lib.stride_tricks.sliding_window_view(p, (3, 3), axis=(1, 2))
        x = np.maximum(0, np.einsum("chwij,ocij->ohw", seen, net[f"{layer}.weight"], optimize=True) + net[f"{layer}.bias"][:, None, None])
        h, w = x.shape[1] // 2, x.shape[2] // 2
        x = x[:, :h * 2, :w * 2].reshape(x.shape[0], h, 2, w, 2).max((2, 4))
    v = np.maximum(0, net["f.weight"] @ x.reshape(-1) + net["f.bias"])
    v = net["o.weight"] @ v + net["o.bias"]
    p = np.exp(v - v.max())
    p /= p.sum()
    best = int(p.argmax())
    return str(net["names"][best]) if best < len(net["names"]) and p[best] >= SURE else ""


def add(desk: Any, win: Any, items: list[Any]) -> list[Any]:
    """Name the buttons that an app only drew a picture on."""
    from ultron import screen

    some = [i for i in getattr(desk, "unnamed", []) if 9 <= i.rect[2] - i.rect[0] <= 90 and 9 <= i.rect[3] - i.rect[1] <= 90][:MOST]
    if not some or not _net():
        return items
    try:
        box = desk.rect(win.hwnd)
        shot = pixels(desk.picture(win, 2600))
        if shot is None:
            return items
        k = shot.shape[1] / max(1, box[2] - box[0])
        out = []
        for i in some:
            l, t, r, b = (round((v - o) * k) for v, o in zip(i.rect, (box[0], box[1], box[0], box[1])))
            part = shot[max(0, t):b, max(0, l):r]
            inset = max(1, min(part.shape) // 12) if min(part.shape or (0,)) else 0  # the button's own edge
            if min(part.shape) >= 9 and (said := name(part[inset:-inset, inset:-inset])):
                i.name = said + ICON
                out.append(i)
    except Exception:
        log.info("Couldn't look at the icons", exc_info=True)
        return items
    every = [*items, *out][:screen.MOST + MOST]
    for n, i in enumerate(every, 1):
        i.id = n
    return every
