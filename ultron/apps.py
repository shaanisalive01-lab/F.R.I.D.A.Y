"""Connected apps through MCP, the standard plug for AI assistants. Servers are listed in
~/.ultron/mcp.json, in the same format other assistants use.

Whatever an app returns counts as untrusted text. Anything it doesn't mark as read-only waits
for your yes, every time."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from concurrent.futures import TimeoutError as TooSlow
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ultron import config, languages
from ultron.tools import TOOLS, Tool, ToolError, tool, webbrowser

log = logging.getLogger(__name__)
KNOWN = {"notion": "https://mcp.notion.com/mcp", "linear": "https://mcp.linear.app/mcp"}  # sign in with your browser
MOST = 60  # tools per app
apps: Apps | None = None


class NeedsSignIn(Exception):
    pass


def file() -> Path:
    return config.HOME / "mcp.json"


def listed() -> dict[str, dict[str, Any]] | None:
    """The apps in the file, or None while it can't be read, e.g. half edited."""
    try:
        found = json.loads(file().read_text(encoding="utf-8-sig")).get("mcpServers", {})
        return {k: v for k, v in found.items() if isinstance(v, dict) and (v.get("command") or v.get("url")) and not v.get("disabled")}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def servers() -> dict[str, dict[str, Any]]:
    return listed() or {}


def template() -> Path:
    if not file().exists():
        config.HOME.mkdir(parents=True, exist_ok=True)
        file().write_text('{\n  "mcpServers": {\n  }\n}\n', encoding="utf-8")
    return file()


def write(data: dict[str, Any]) -> None:
    tmp = file().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(file())


class Apps:
    """Keeps every listed app connected, and follows changes to the file while running."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.clients: dict[str, Any] = {}
        self.state: dict[str, str] = {}
        self.jobs: dict[str, asyncio.Task] = {}
        self.specs: dict[str, dict[str, Any]] = {}
        self.broken: dict[str, asyncio.Event] = {}
        self.signing_in: set[str] = set()
        self._auth: Any = None

    async def run(self) -> None:
        warned = False
        try:
            while True:
                now = await asyncio.to_thread(listed)
                if now is None and not warned:
                    log.warning("mcp.json has a mistake in it, so I'm keeping the apps as they were. It must be JSON with an mcpServers section.")
                warned = now is None
                for name in {*self.specs, *now} if now is not None else ():
                    if self.specs.get(name) != now.get(name):
                        await self._drop(name)
                        if name in now:
                            self.specs[name] = now[name]
                            self.connect(name)
                await asyncio.sleep(3)
        finally:
            for name in list(self.jobs):
                await self._drop(name)

    async def _drop(self, name: str) -> None:
        self.specs.pop(name, None)
        self.state.pop(name, None)
        if job := self.jobs.pop(name, None):
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    def connect(self, name: str) -> None:
        self.state[name] = "connecting"
        self.jobs[name] = self.loop.create_task(self._stay(name))

    async def sign_in(self, name: str) -> None:
        self.signing_in.add(name)
        if spec := self.specs.get(name):  # otherwise run() is about to find it in the file
            await self._drop(name)
            self.specs[name] = spec
            self.connect(name)

    async def _stay(self, name: str) -> None:
        wait = 5
        while True:
            began = time.monotonic()
            try:
                await self._session(name, self.specs[name])
                wait = 5
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if _find(exc, NeedsSignIn) or "NeedsSignIn" in _short(exc):
                    self.state[name] = "needs sign-in"
                    log.info("%s needs you to sign in. Say: connect %s", name, name)
                    return
                if name in self.signing_in:  # one try each time you ask
                    self.signing_in.discard(name)
                    self.state[name] = "sign-in didn't finish"
                    log.warning("App %s: %s", name, _short(exc))
                    return
                if time.monotonic() - began > 120:  # it did work for a while: a new problem, not the same one again
                    wait = 5
                self.state[name] = "not reachable"
                log.warning("App %s: %s", name, _short(exc))
            finally:
                self.clients.pop(name, None)
                for t in [t for t, v in TOOLS.items() if v.app == name]:
                    del TOOLS[t]
            await asyncio.sleep(wait)
            wait = min(wait * 2, 600)

    async def _session(self, name: str, spec: dict[str, Any]) -> None:
        from mcp import Client

        async with self._client(Client, name, spec) as client:
            self.broken[name] = asyncio.Event()
            self.clients[name] = client
            while not self.broken[name].is_set():  # asking again now and then also notices a server that went away
                await self._list(name, client)
                self.signing_in.discard(name)
                try:
                    await asyncio.wait_for(self.broken[name].wait(), 300)
                except TimeoutError:
                    pass

    async def _list(self, name: str, client: Any) -> None:
        found, cursor = [], None
        while len(found) < MOST:
            page = await client.list_tools(cursor=cursor, cache_mode="refresh")
            found += page.tools
            cursor = page.next_cursor
            if not cursor:
                break
        made = {t.name: t for t in (self._tool(name, t) for t in found[:MOST])}
        for old in [t for t, v in TOOLS.items() if v.app == name and t not in made]:
            del TOOLS[old]
        TOOLS.update({k: t for k, t in made.items() if k not in TOOLS or TOOLS[k].app == name})
        if not self.state.get(name, "").endswith("tools"):
            log.info("App %s is connected with %d tools", name, len(made))
        self.state[name] = f"{len(made)} tools"

    def _client(self, Client: Any, name: str, spec: dict[str, Any]) -> Any:
        if spec.get("command"):
            from mcp import StdioServerParameters

            return Client(StdioServerParameters(command=spec["command"], args=[str(a) for a in spec.get("args", [])],
                                                env={k: str(v) for k, v in (spec.get("env") or {}).items()}), read_timeout_seconds=90)
        url = urlsplit(spec["url"])
        if url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("the address must start with https")
        if spec.get("headers"):
            from mcp.client.streamable_http import streamable_http_client
            from mcp.shared._httpx_utils import create_mcp_http_client

            http = create_mcp_http_client(headers={k: str(v) for k, v in spec["headers"].items()})
            return Client(streamable_http_client(spec["url"], http_client=http), read_timeout_seconds=90)
        return Client(spec["url"], auth=self._sign_in(name), read_timeout_seconds=90 if name not in self.signing_in else 330)

    def _sign_in(self, name: str) -> Any:
        from mcp.client.oauth import BrowserAuth, FileOAuthStore

        async def open_browser(address: str) -> None:
            if name not in self.signing_in:  # never pop up a browser you didn't ask for
                raise NeedsSignIn("NeedsSignIn")
            webbrowser.open(address)

        return BrowserAuth("Ultron", store=FileOAuthStore(config.HOME / "apps", encryption_key=None), open_url=open_browser)

    def _tool(self, app: str, t: Any) -> Tool:
        short = re.sub(r"\W+", "_", f"{app}__{t.name}", flags=re.ASCII)[:64]
        notes = t.annotations
        reads = bool(notes and notes.read_only_hint is True and not notes.destructive_hint)
        schema = t.input_schema if isinstance(t.input_schema, dict) and t.input_schema.get("type") == "object" else {"type": "object", "properties": {}}

        def run(**args: Any) -> str:
            return self.call(app, t.name, args)

        def card(**args: Any) -> dict[str, str]:
            lines = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
            more = f"\n… and {len(lines) - 3000} more characters" if len(lines) > 3000 else ""
            return {"title": f"{app.capitalize()}: {re.sub(r'[_-]+', ' ', t.name)}?", "body": lines[:3000] + more, "action": "Do it"}

        return Tool(short, f"[{app}] {(t.description or t.name)[:400]}", {}, run, effect=not reads, confirm=not reads,
                    untrusted=True, preview=card, raw=schema, app=app)

    def call(self, app: str, name: str, args: dict[str, Any]) -> str:
        """From a tool's own thread."""
        client = self.clients.get(app)
        if not client:
            raise ToolError(f"{app.capitalize()} isn't connected right now.")
        job = asyncio.run_coroutine_threadsafe(client.call_tool(name, args), self.loop)
        try:
            out = job.result(90)
        except TooSlow:
            job.cancel()
            raise ToolError(f"{app.capitalize()} took too long. Check there whether it worked.") from None
        except Exception as exc:
            log.warning("App %s: %s", app, _short(exc))
            if type(exc).__name__ in ("ConnectionClosedError", "SessionNotFoundError", "ClosedResourceError", "BrokenResourceError"):
                self.loop.call_soon_threadsafe(self.broken[app].set)
                raise ToolError(f"I lost the connection to {app.capitalize()}. Check there whether it worked, or ask again in a moment.") from None
            raise ToolError(f"{app.capitalize()} couldn't do that: {str(exc)[:200]}") from None
        text = "\n".join(c.text for c in out.content if getattr(c, "type", "") == "text")[:12000]
        if out.is_error:
            raise ToolError(f"{app.capitalize()} said no: {text[:300] or 'no reason given'}")
        return text or "Done."


def _find(exc: BaseException, kind: type) -> bool:
    return isinstance(exc, kind) or any(_find(e, kind) for e in getattr(exc, "exceptions", ()))


def _short(exc: BaseException) -> str:
    while getattr(exc, "exceptions", None):
        exc = exc.exceptions[0]  # type: ignore[attr-defined]
    return f"{type(exc).__name__}: {str(exc)[:200]}"


def relevant(said: str, limit: int = 10) -> list[Tool]:
    """The connected apps' tools worth showing the model for this request; a small model drowns in hundreds."""
    words = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", said.lower())}
    scored = []
    for t in list(TOOLS.values()):
        if t.app:
            about = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", f"{t.name.replace('_', ' ')} {t.about}".lower())}
            score = len(words & about) + 5 * (t.app.lower() in said.lower())
            if score:
                scored.append((score, t))
    best = [t for _, t in sorted(scored, key=lambda s: -s[0])[:limit]]
    if languages.code() != "en":  # the descriptions are in English, so words can't be compared: a few of each app
        turn: dict[str, int] = {}
        rest = []
        for t in list(TOOLS.values()):
            if t.app and t not in best:
                turn[t.app] = turn.get(t.app, 0) + 1
                rest.append((turn[t.app], t))
        best += [t for _, t in sorted(rest, key=lambda r: r[0])[:max(0, 2 * limit - len(best))]]
    return best


@tool("Connect an app such as Notion or Linear. The user signs in with their browser.", {"name": "string"}, effect=True,
      when=r"\bconnect|\bapps?\b|sign ?in|notion|linear")
def connect_app(name: str) -> str:
    if not apps:
        raise ToolError("Connected apps aren't ready yet.")
    want = name.strip().lower()
    real = next((k for k in servers() if k.lower() == want), "")
    if not real:
        if want not in KNOWN:
            raise ToolError(f"I can connect {' and '.join(k.capitalize() for k in KNOWN)} by myself. For {name}, add its MCP server to the connected apps file, from my tray menu.")
        try:
            data = json.loads(template().read_text(encoding="utf-8-sig"))
            data.setdefault("mcpServers", {})[want] = {"url": KNOWN[want]}
        except (ValueError, AttributeError):
            raise ToolError("The connected apps file has a mistake in it, so I didn't touch it.") from None
        write(data)
        real = want
    if servers()[real].get("url") and not servers()[real].get("headers"):
        asyncio.run_coroutine_threadsafe(apps.sign_in(real), apps.loop)
        return f"Connecting {name}. If your browser opens, sign in there."
    return f"{name} is {apps.state.get(real, 'starting')}."


@tool("Which apps are connected and whether they work.", when=r"\bconnect|\bapps?\b")
def list_apps() -> str:
    state = apps.state if apps else {}
    return "; ".join(f"{k}: {state.get(k, 'not started')}" for k in servers()) or "No apps are connected."
