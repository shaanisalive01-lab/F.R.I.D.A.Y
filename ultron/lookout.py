"""Keeping watch: tell you when a program is finished, a download is done, or a web page changes. Kept across restarts."""

from __future__ import annotations

import asyncio
import difflib
import html
import ipaddress
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import psutil

from ultron import settings, store, undo
from ultron.system import likeness
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
MOST = 8
PAGE_EVERY = 300  # seconds, to be kind to the website
DAYS = 7  # then it gives up
UNFINISHED = (".crdownload", ".part", ".partial", ".download", ".opdownload")


def _running(app: str) -> list[str]:
    names = {p.info["name"].removesuffix(".exe") for p in psutil.process_iter(["name"]) if p.info["name"]}
    return sorted(n for n in names if likeness(app, n) >= 0.8)


def _downloads() -> list[str]:
    folder = Path.home() / "Downloads"
    return sorted(p.name.removesuffix(p.suffix) for p in folder.iterdir() if p.suffix.lower() in UNFINISHED) if folder.is_dir() else []


def _public(url: str) -> str:
    """Only real websites: never this computer or something else at home."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise ToolError("I can only watch web pages.")
    try:
        found = {ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(parts.hostname, None)}
    except (OSError, ValueError):
        raise ToolError(f"I can't reach {parts.hostname}.") from None
    if not all(ip.is_global for ip in found):
        raise ToolError("I only watch pages on the internet.")
    return url


def read_page(url: str) -> str:
    with httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0 (compatible; page watcher)"}) as http:
        for _ in range(5):
            with http.stream("GET", _public(url)) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > 2_000_000:
                        break
                text = body.decode(r.encoding or "utf-8", "replace")
                break
        else:
            raise ToolError("That page keeps sending me somewhere else.")
    text = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>|<!--.*?-->|<[^>]+>", "\n", text)
    return "\n".join(line for raw in html.unescape(text).splitlines() if (line := " ".join(raw.split())))


def _address() -> str:
    """The page in the browser in front."""
    from ultron import look

    def work() -> str:
        desk, win = look._window("")
        if hasattr(desk, "address") and (said := desk.address(win)):
            return said
        for box, text in desk.boxes(win):
            if re.search(r"address|url|search with", box.name, re.I) and re.match(r"(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:[/?#:]\S*)?$", text.strip()):
                return text.strip() if "://" in text else f"https://{text.strip()}"
        return ""

    return look.screen.THREAD.submit(work).result()


@tool("Keep watch and tell the user when something happens. kind is 'app' (target: a program; tells when it closes or finishes), 'download' (when downloads are done) "
      "or 'page' (target: a web address, or empty for the page in front; tells when it changes, or when the words in until appear on it).",
      {"kind": "string", "target": "string?", "until": "string?"}, effect=True)
def keep_watch(kind: str, target: str = "", until: str = "") -> str:
    kind, target, until = kind.strip().lower(), target.strip(), until.strip()
    if len(store.query("SELECT id FROM watches")) >= MOST:
        raise ToolError(f"I'm already watching {MOST} things. Tell me which to stop.")
    if kind == "app":
        running = _running(target) if target else []
        if not running:
            raise ToolError(f"{target or 'That'} isn't running.")
        before, said = running[0], f"I'll tell you when {target} is done."
    elif kind == "download":
        going = _downloads()
        if not going:
            raise ToolError("I don't see a download in your Downloads folder.")
        target, said = "download", "I'll tell you when it's downloaded."
        before = going[0] if len(going) == 1 else f"{len(going)} files"
    elif kind == "page":
        target = target or _address()
        if not target:
            raise ToolError("Which page? Tell me its address.")
        target = target if "://" in target else f"https://{target}"
        try:
            before = read_page(target)
        except httpx.HTTPError:
            raise ToolError("I couldn't open that page. It may need you to sign in.") from None
        if until and until.lower() in before.lower():
            raise ToolError(f'"{until}" is already on that page.')
        if len(before) < 40:
            raise ToolError("That page shows me no text, so I can't watch it.")
        before = before[:60000]
        said = f"I'll watch {urlsplit(target).hostname}" + (f" for {until}." if until else " and tell you when it changes.")
    else:
        raise ToolError("I can watch an app, a download or a web page.")
    number = store.run("INSERT INTO watches (kind, target, until, before, made) VALUES (?,?,?,?,?)", kind, target, until, before, time.time())
    undo.can("I'm not watching that any more", lambda: store.run("DELETE FROM watches WHERE id=?", number))
    return said


def _name(w: dict[str, Any]) -> str:
    return "your download" if w["kind"] == "download" else urlsplit(w["target"]).hostname or w["target"] if w["kind"] == "page" else w["target"]


@tool("What Ultron is keeping watch on.", when=r"watch|eye|look ?out|tell me when|monitor")
def list_watches() -> str:
    rows = store.query("SELECT * FROM watches")
    return "I'm watching " + ", ".join(map(_name, rows)) + "." if rows else "I'm not watching anything."


@tool("Stop keeping watch. words says on what; empty stops all.", {"words": "string?"}, effect=True, when=r"watch|eye|look ?out|monitor|stop")
def stop_watching(words: str = "") -> str:
    gone = [w for w in store.query("SELECT * FROM watches") if words.strip().lower() in f"{_name(w)} {w['target']} {w['kind']}".lower()]
    for w in gone:
        store.run("DELETE FROM watches WHERE id=?", w["id"])
    return f"I stopped watching {', '.join(map(_name, gone))}." if gone else "I wasn't watching that."


def check(w: dict[str, Any]) -> str:
    """What to say when it happened, or nothing. Never the page's own words: anyone may have written them."""
    if w["kind"] == "app":
        return "" if _running(w["target"]) else f"{w['target'].capitalize()} is done."
    if w["kind"] == "download":
        return "" if _downloads() else f"Your download is finished: {w['before']}."
    now = read_page(w["target"])
    host = urlsplit(w["target"]).hostname
    if w["until"]:
        return f"{w['until']} is on {host} now." if w["until"].lower() in now.lower() else ""
    plain = lambda t: [x for x in re.sub(r"\d+", "", t[:60000]).splitlines() if len(x) > 3]  # noqa: E731  # counters and clocks always change
    a, b = plain(w["before"]), plain(now)
    return f"The page on {host} has changed." if a and difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() < 0.97 else ""


async def watch(emit: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
    looked: dict[int, float] = {}
    while True:
        await asyncio.sleep(settings.pace(10))
        for w in await asyncio.to_thread(store.query, "SELECT * FROM watches"):
            try:
                if time.time() - w["made"] > DAYS * 86400:
                    said = f"I've watched {_name(w)} for a week and nothing happened, so I stopped."
                elif w["kind"] == "page" and w["id"] in looked and time.monotonic() - looked[w["id"]] < PAGE_EVERY:
                    continue
                else:
                    looked[w["id"]] = time.monotonic()
                    said = await asyncio.to_thread(check, w)
            except Exception as exc:  # no internet for a moment: look again later
                log.info("Couldn't check a watch: %s", type(exc).__name__)
                continue
            if said and store.run("DELETE FROM watches WHERE id=?", w["id"]):  # unless you just stopped it
                await emit({"type": "alert", "title": "Keeping watch", "text": said, "speech": said})
