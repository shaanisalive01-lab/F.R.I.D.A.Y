"""The local server: the island page and one WebSocket. Listens on 127.0.0.1 only."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from ultron import calls, config, models, screen, settings, store
from ultron.brain import Brain, timers

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"


class Hub:
    """Sends every event to each open island and to the voice loop."""

    def __init__(self) -> None:
        self.sockets: set[WebSocket] = set()
        self.listeners: list[Callable[[dict[str, Any]], None]] = []
        self.voice_status: dict[str, Any] | None = None  # shown to islands that open later

    async def emit(self, event: dict[str, Any]) -> None:
        if event["type"] == "voice_status":
            self.voice_status = event
        for fn in self.listeners:
            fn(event)
        for ws in list(self.sockets):
            try:
                await ws.send_json(event)
            except Exception:
                self.sockets.discard(ws)


async def _watch_reminders(hub: Hub) -> None:
    while True:
        try:
            due = await asyncio.to_thread(store.take_due)
            for r in due:
                text = f"{r['text']} is done." if r["kind"] == "timer" else r["text"]
                await hub.emit({"type": "alert", "title": "Time's up" if r["kind"] == "timer" else "Reminder",
                                "text": text, "speech": text})
            if due:
                await hub.emit(timers())
        except Exception:
            log.exception("Reminder check failed")
        await asyncio.sleep(1)


def create_app(voice: bool = False, voice_problem: str = "") -> FastAPI:
    hub = Hub()
    if voice_problem:
        hub.voice_status = {"type": "voice_status", "text": voice_problem, "problem": True}
    brain = Brain(hub.emit)
    token = config.token()
    started = time.time()

    @asynccontextmanager
    async def life(_app: FastAPI):
        jobs = [asyncio.create_task(_watch_reminders(hub))]
        helping = lambda: settings.load()["calls"]  # noqa: E731
        if screen.AVAILABLE:
            jobs.append(asyncio.create_task(calls.watch_ringing(brain, helping)))
        ears = None
        if voice:
            from ultron.voice import Voice

            ears = Voice(hub, brain, asyncio.get_running_loop())
            ears.start()
            if all(os.environ.get(f"ULTRON_SIP_{k}") for k in ("SERVER", "USER", "PASSWORD")):
                calls.line = calls.Line(brain, ears, asyncio.get_running_loop(), hub.emit, helping)
        _app.state.ears = ears
        yield
        if calls.line:
            await asyncio.to_thread(calls.line.stop)
            calls.line = None
        if ears:
            ears.stop()
        for job in jobs:
            job.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await job

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub, app.state.brain = hub, brain

    @app.get("/island")
    def island() -> FileResponse:
        return FileResponse(WEB / "island.html")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"app": "ultron", "pid": os.getpid(), "started": started}

    def check(request: Request) -> None:
        given = request.headers.get("x-ultron-token", "")
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(403)

    def menu() -> dict[str, Any]:
        """Everything the tray menu shows."""
        ears = app.state.ears
        mics: list[str] = []
        if ears and ears.ready:
            from ultron.voice import _mics

            mics = [name for _, name in _mics()]
        return {**settings.load(), "screen_available": screen.AVAILABLE, "calls_available": screen.AVAILABLE or calls.line is not None, "voice": models.voice_name(), "available": ears is not None, "status": (hub.voice_status or {}).get("text") or "Listening for \"Ultron\"",
                "mics": mics, "voices": {n: v[0] for n, v in models.VOICES.items()}}

    @app.get("/settings")
    def get_settings(request: Request) -> dict[str, Any]:
        check(request)
        return menu()

    @app.post("/settings")
    async def set_settings(request: Request) -> dict[str, Any]:
        check(request)
        changes = await request.json()
        if not isinstance(changes, dict) or changes.get("voice", "norman") not in models.VOICES:
            raise HTTPException(400)
        ears = app.state.ears
        await asyncio.to_thread(ears.apply if ears else settings.save, changes)
        return await asyncio.to_thread(menu)

    @app.websocket("/ws")
    async def ws(sock: WebSocket) -> None:
        origins = {f"http://127.0.0.1:{config.PORT}", f"http://localhost:{config.PORT}"}
        given = sock.query_params.get("token", "")
        if sock.headers.get("origin") not in origins or not hmac.compare_digest(given.encode(), token.encode()):
            await sock.close(code=4403)
            return
        await sock.accept()
        hub.sockets.add(sock)
        running: set[asyncio.Task] = set()
        try:
            await sock.send_json(timers())
            if hub.voice_status:
                await sock.send_json(hub.voice_status)
            while True:
                msg = await sock.receive_json()
                kind = msg.get("type") if isinstance(msg, dict) else None
                if kind == "say":
                    job = brain.say(str(msg.get("text", ""))[:2000])
                elif kind == "press":
                    edited = msg.get("edited")
                    job = brain.press(str(msg.get("id")), msg.get("accept") is True,
                                      None if edited is None else str(edited)[:4000])
                elif kind == "hangup":
                    if calls.line:
                        calls.line.hang_up()
                    continue
                elif kind == "voice" and msg.get("action") in ("cancel", "hush", "listen"):
                    if msg["action"] == "listen" and not app.state.ears:
                        await sock.send_json({"type": "missed", "text": "Voice is off"})
                        continue
                    if msg["action"] != "cancel":
                        brain.interrupt()
                    job = hub.emit({"type": "voice", "action": msg["action"]})
                else:
                    continue
                task = asyncio.create_task(job)
                running.add(task)
                task.add_done_callback(running.discard)
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            hub.sockets.discard(sock)

    return app
