"""What's playing and whether you're charging, for the island, on every system. Anything that
goes wrong here just means the island doesn't show it."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import logging
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from ultron import linux, mac, notice, settings

log = logging.getLogger(__name__)
BIGGEST_ART = 400_000


async def _art(properties: Any) -> str:
    from winrt.windows.storage.streams import DataReader

    if not properties.thumbnail:
        return ""
    stream = await properties.thumbnail.open_read_async()
    size = stream.size
    if not 0 < size <= BIGGEST_ART:
        return ""
    reader = DataReader(stream.get_input_stream_at(0))
    await reader.load_async(size)
    data = bytearray(size)
    reader.read_bytes(data)
    kind = "png" if data[:4] == b"\x89PNG" else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"


class Music:
    """The song Windows itself shows on its volume pop-up, whichever app plays it."""

    def __init__(self) -> None:
        self.manager: Any = None
        self.song: tuple[str, str] = ("", "")
        self.art = ""

    async def now(self) -> dict[str, Any] | None:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

        self.manager = self.manager or await Manager.request_async()
        session = self.manager.get_current_session()
        if not session:
            return None
        info, line = session.get_playback_info(), session.get_timeline_properties()
        p = await session.try_get_media_properties_async()
        if not p or not p.title:
            return None
        song = (p.title, p.artist or "")
        if song != self.song:
            self.song, self.art = song, ""
            try:
                self.art = await _art(p)
            except Exception:
                log.debug("No cover", exc_info=True)
        return {"title": song[0][:120], "artist": song[1][:120], "art": self.art, "playing": int(info.playback_status) == 4,
                "position": line.position.total_seconds(), "length": line.end_time.total_seconds()}


class LinuxMusic:
    """What any player, or a browser, tells the desktop it is playing."""

    def __init__(self) -> None:
        self.players = linux.Players()
        self.cover, self.shown = "", ""

    async def now(self) -> dict[str, Any] | None:
        song = await asyncio.to_thread(self.players.now)
        if song and song["art"] != self.cover:
            self.cover, self.shown = song["art"], ""
            try:
                self.shown = await asyncio.to_thread(linux.art, self.cover, BIGGEST_ART)
            except Exception:
                log.debug("No cover", exc_info=True)
        return song and {**song, "art": self.shown}


def changed(old: dict[str, Any] | None, new: dict[str, Any] | None) -> bool:
    """The island counts the seconds itself; only tell it when something else happens."""
    if not old or not new:
        return old != new
    return any(old[k] != new[k] for k in ("title", "artist", "art", "playing", "length")) or not 0 <= new["position"] - old["position"] < 6


current: dict[str, Any] | None = None  # for "what am I listening to" and the like


async def watch(emit: Callable[[dict[str, Any]], Awaitable[None]], allowed: Callable[[], bool], music: Any = None) -> None:
    if not music and not (sys.platform in ("win32", "darwin") or sys.platform.startswith("linux") and importlib.util.find_spec("jeepney")):
        return
    music = music or (Music() if sys.platform == "win32" else mac.Music() if sys.platform == "darwin" else LinuxMusic())
    shown, plugged, broken = None, None, 0
    while True:
        try:
            power = notice.power()
            if power and plugged is not None and power[1] != plugged:
                await emit({"type": "flash", "kind": "power", "on": power[1], "text": f"{'Charging' if power[1] else 'On battery'}", "value": power[0]})
            plugged = power[1] if power else None
            if broken < 5:
                new = await asyncio.wait_for(music.now(), 5) if allowed() else None
                broken = 0
                global current
                current = new
                if changed(shown, new):
                    await emit({"type": "playing", "song": new})
                shown = new
        except Exception as exc:
            broken += 1
            if broken == 5:
                log.info("Can't see what's playing: %s", type(exc).__name__)
        await asyncio.sleep(settings.pace(3 if sys.platform == "darwin" else 1))
