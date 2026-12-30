"""The local server: the island page and one WebSocket. Listens on 127.0.0.1 only."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response

from ultron import apps, board, browser, calls, camera, checks, config, day, dictate, discord, exam, files, ideas, jobs as background, languages, learning, lessons, llm, lookout, meaning, memory, models, notice, panels, playing, recall, report, routines, schedule, screen, settings, store, system, telegram, voices
from ultron.brain import Brain, timers
from ultron.tools import PROBLEMS, ToolError

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"
FRESH = {"Cache-Control": "no-store"}  # or the window keeps showing the page of the version before an update


class Hub:
    """Sends every event to each open island and to the voice loop."""

    def __init__(self) -> None:
        self.sockets: set[WebSocket] = set()
        self.listeners: list[Callable[[dict[str, Any]], None]] = []
        self.voice_status: dict[str, Any] | None = None  # shown to islands that open later
        self.song: dict[str, Any] | None = None
        self.asleep: dict[str, Any] | None = None

    async def emit(self, event: dict[str, Any]) -> None:
        if event["type"] == "playing":
            self.song = event
        if event["type"] == "asleep":
            self.asleep = event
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


def _learn_meaning() -> None:
    """Fetch the meaning model once, after the speech models had their turn, and get the short lists ready."""
    while True:
        if not settings.load()["light"] and languages.code() == "en":
            try:
                meaning.ensure()
                learning.train()
                recall.refresh()
            except Exception as exc:
                log.info("No meaning model yet: %s", type(exc).__name__)
        time.sleep(600 if meaning.ready() else 1800)


def create_app(voice: bool = False, voice_problem: str = "") -> FastAPI:
    hub = Hub()
    if voice_problem:
        hub.voice_status = {"type": "voice_status", "text": voice_problem, "problem": True}
    brain = Brain(hub.emit)
    token = config.token()
    running: set[asyncio.Task] = set()
    started = time.time()

    @asynccontextmanager
    async def life(_app: FastAPI):
        await asyncio.to_thread(store.look_after)
        jobs = [asyncio.create_task(_watch_reminders(hub))]
        helping = lambda: settings.load()["calls"]  # noqa: E731
        background.brain, background.loop = brain, asyncio.get_running_loop()
        camera.emit, camera.loop = hub.emit, asyncio.get_running_loop()
        apps.apps = apps.Apps()
        jobs.append(asyncio.create_task(apps.apps.run()))
        jobs.append(asyncio.create_task(notice.watch(
            brain, lambda: settings.load()["nudges"] and not (hub.asleep and hub.asleep["on"]) and not (calls.line and calls.line.phone.call))))
        jobs.append(asyncio.create_task(ideas.watch(
            brain, lambda: not (hub.asleep and hub.asleep["on"]) and not (calls.line and calls.line.phone.call))))
        jobs.append(asyncio.create_task(asyncio.to_thread(system.warm_up)))
        jobs.append(asyncio.create_task(lookout.watch(hub.emit)))
        jobs.append(asyncio.create_task(schedule.watch()))
        jobs.append(asyncio.create_task(memory.watch(lambda: brain.idle)))
        jobs.append(asyncio.create_task(playing.watch(hub.emit, lambda: settings.load()["playing"] and not notice.presenting())))
        for app in (telegram, discord):
            if link := app.from_env():
                app.link = link
                hub.listeners.append(link.heard)
                jobs.append(asyncio.create_task(link.run()))
        threading.Thread(target=files.keep_fresh, daemon=True, name="files").start()
        if voice or os.environ.get("ULTRON_VERSION"):
            threading.Thread(target=_learn_meaning, daemon=True, name="meaning").start()
        if screen.WINDOWS:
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
        await asyncio.to_thread(browser.stop)
        telegram.link = discord.link = None
        for b in list(background.running):
            if b.task:
                b.task.cancel()
        background.brain = background.loop = None
        camera.emit = camera.loop = None
        for job in jobs:
            job.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await job

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub, app.state.brain = hub, brain

    @app.get("/island")
    def island() -> FileResponse:
        return FileResponse(WEB / "island.html", headers=FRESH)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"app": "ultron", "pid": os.getpid(), "started": started, "version": os.environ.get("ULTRON_VERSION", "")}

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
        return {**settings.load(), "screen_available": screen.AVAILABLE, "dictate_available": dictate.available(), "whatsapp_available": screen.WINDOWS, "calls_available": screen.WINDOWS or calls.line is not None, "voice": models.voice_name(), "available": ears is not None, "asleep": bool(ears and ears.asleep), "status": (hub.voice_status or {}).get("text") or "Listening for \"Ultron\"",
                "mics": mics, "voices": {n: v[0] for n, v in models.voices().items()}, "male": sorted(models.MALE),
                "languages": {k: v.name for k, v in languages.ALL.items()}, "language": languages.code(),
                # Not while it is still counting: every change rebuilds the menu, which closes it.
                "files_known": 0 if files.status["working"] else files.status["files"], "files_working": files.status["working"],
                "modes": [r["name"] for r in store.query("SELECT name FROM routines ORDER BY name")],
                "apps": dict(apps.apps.state) if apps.apps else {},
                "phone": {"bot": " and ".join(x.name for x in phones.values()), "paired": any(x.chat is not None for x in phones.values())} if (phones := telegram.links()) else None,
                "phones": {n: x.chat is not None for n, x in phones.items()}}

    @app.get("/settings")
    def get_settings(request: Request) -> dict[str, Any]:
        check(request)
        return menu()

    @app.post("/settings")
    async def set_settings(request: Request) -> dict[str, Any]:
        check(request)
        changes = await request.json()
        if not isinstance(changes, dict) or changes.get("voice") not in (None, "", *models.VOICES) or changes.get("language", "en") not in languages.ALL or changes.get("dictate", "off") not in ("off", *dictate.KEYS) or changes.get("look", "red") not in panels.LOOKS:
            raise HTTPException(400)
        if "folders" in changes and not (isinstance(changes["folders"], list) and all(
                isinstance(f, str) and (f in settings.load()["folders"] or os.path.isdir(f)) for f in changes["folders"])):
            raise HTTPException(400)
        ears = app.state.ears
        if ears and isinstance(changes.get("asleep"), bool):
            ears.sleep(changes["asleep"])
        if ears and changes.get("learn_voice") is True:  # the tray's button, for when saying it isn't understood
            ears.sleep(False)
            if not ears.listening:
                changes["listening"] = True
            await hub.emit({"type": "voice", "action": "learn"})
        await asyncio.to_thread(ears.apply if ears else settings.save, changes)
        if {"look", "sounds"} & set(changes):
            await hub.emit(panels.look())
        if "folders" in changes:
            threading.Thread(target=files.refresh, daemon=True).start()
        return await asyncio.to_thread(menu)

    @app.post("/connect")
    async def connect(request: Request) -> dict[str, Any]:
        """The tray menu's version of "connect Notion" and "connect my phone"."""
        check(request)
        name = (await request.json()).get("name")
        fn = (lambda: telegram.connect_phone(name.removeprefix("phone").strip())) if str(name).startswith("phone") else telegram.disconnect_phone if name == "no phone" else lambda: apps.connect_app(str(name))
        try:
            text = await asyncio.to_thread(fn)
        except ToolError as exc:
            text = str(exc)
        await hub.emit({"type": "alert", "title": "Phone" if "phone" in str(name) else str(name).capitalize(), "text": text, "speech": ""})
        return {}

    @app.get("/home")
    def home() -> FileResponse:
        return FileResponse(WEB / "home.html", headers=FRESH)

    def home_data() -> dict[str, Any]:
        """Everything the My Ultron window shows. Keys are never sent back, only whether there is one."""
        first = config.models()[0]
        return {"modes": [{"name": r["name"], "steps": routines.check(r["steps"]), "words": [routines.words(s) for s in routines.check(r["steps"])]}
                          for r in store.query("SELECT * FROM routines ORDER BY name")],
                "mistakes": [{"id": x["id"], "said": x["said"], "meant": x["meant"]} for x in lessons.every()],
                "facts": memory.facts()[::-1], "voices": voice_names(), "learn": settings.load()["learn"], "look": panels.look()["look"], "sounds": panels.look()["sounds"], "ai": "" if first.local else first.host,
                "providers": {k: bool(os.environ.get(v[1])) for k, v in config.PROVIDERS.items()},
                "calendar": bool(os.environ.get("GOOGLE_CALENDAR_ICS")),
                "schedules": [{k: r[k] for k in ("id", "task", "every", "due", "paused", "often")} for r in schedule.every_one()],
                "order": [] if first.local else config.order()}

    def voice_names() -> list[str]:
        try:
            return sorted(voices._guests().prints)
        except ToolError:
            return []

    @app.get("/home-data")
    def get_home(request: Request) -> dict[str, Any]:
        check(request)
        return home_data()

    @app.post("/home-data")
    async def change_home(request: Request) -> dict[str, Any]:
        check(request)
        ask = await request.json()
        what, said, forgotten = ask.get("do"), [], []

        def act() -> None:
            if what == "save mode":
                args = routines.TOOLS["save_routine"].check({"name": str(ask.get("name", "")).strip(), "steps": ask.get("steps")})
                old = str(ask.get("old") or "")
                routines._card(**args)
                if old and routines.key(old) != routines.key(args["name"]):
                    if routines.find(args["name"]):
                        raise ToolError(f"There is already a mode called {args['name']}.")
                    store.run("DELETE FROM routines WHERE name=?", old)
                routines.save_routine(**args)
            elif what == "delete mode":
                store.run("DELETE FROM routines WHERE name=?", str(ask.get("name")))
            elif what == "save schedule":
                every, at = str(ask.get("every") or "once"), str(ask.get("at", ""))
                if old := store.query("SELECT * FROM schedules WHERE id=?", int(ask.get("id") or 0)):
                    if not str(ask.get("task", "")).strip():
                        raise ToolError("What should I do then?")
                    schedule.change(old[0], "change", str(ask["task"]), at, every)
                else:
                    schedule.schedule_task(str(ask.get("task", "")), at, every=every)
            elif what in ("pause schedule", "resume schedule", "delete schedule", "run schedule"):
                for r in store.query("SELECT * FROM schedules WHERE id=?", int(ask.get("id") or 0)):
                    schedule.change(r, what.split()[0])
            elif what == "add fact":
                if not memory.add(str(ask.get("text", ""))):
                    raise ToolError("I know that already, or it was empty.")
            elif what == "delete fact":
                store.run("DELETE FROM facts WHERE id=?", int(ask.get("id", 0)))
                store.drop_backups()
            elif what == "forget voice":
                voices.forget_person(str(ask.get("name")))
                forgotten.append(str(ask.get("name")))
            elif what == "delete mistake":
                store.run("DELETE FROM lessons WHERE id=?", int(ask.get("id", 0)))
            elif what == "forget all":
                memory.forget_all()
            elif what == "save key":
                config.save_key(str(ask.get("provider")), str(ask.get("key", "")), str(ask.get("url", "")), str(ask.get("model", "")))
            elif what == "connect calendar":
                said.append(day.connect_calendar(str(ask.get("link", ""))))
            elif what == "disconnect calendar":
                day.disconnect_calendar()
            elif what == "order":
                config.save_order([str(x) for x in ask.get("order") or []])
            else:
                raise ToolError("I don't know how to do that.")

        try:
            if what == "run mode":
                task = asyncio.create_task(brain.say(f"start {ask.get('name')}"))
                running.add(task)
                task.add_done_callback(running.discard)
            else:
                await asyncio.to_thread(act)
                for name in forgotten:
                    await hub.emit({"type": "voice", "action": f"forget:{name}"})  # the ears have their own copy
            if what == "save key":
                await llm.find_model(str(ask.get("provider")))
            note = await llm.try_key() if what == "save key" else ""
        except (*PROBLEMS, ValueError) as exc:
            return {**await asyncio.to_thread(home_data), "error": str(exc)}
        return {**await asyncio.to_thread(home_data), "error": note, "note": "".join(said)}

    async def body(request: Request, most: int) -> bytes:
        """A picture, without ever holding more of it than allowed."""
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > most:
                raise HTTPException(413)
        return bytes(data)

    @app.post("/camera")
    async def from_camera(request: Request, ticket: str = "", problem: str = "") -> dict[str, Any]:
        check(request)
        return {"used": camera.got(ticket, await body(request, camera.LARGEST), problem)}

    @app.get("/board")
    def vision_board() -> FileResponse:
        return FileResponse(WEB / "board.html", headers=FRESH)

    @app.get("/board-data")
    def get_board(request: Request) -> dict[str, Any]:
        check(request)
        return board.show()

    @app.post("/board-data")
    async def change_board(request: Request) -> dict[str, Any]:
        check(request)
        ask = await request.json()
        try:
            at = int(ask["id"])
            if ask.get("do") == "remove":
                await asyncio.to_thread(board.remove, at)
            elif ask.get("do") == "done":
                await asyncio.to_thread(board.change, at, done=bool(ask.get("done")))
            elif ask.get("do") == "move":
                await asyncio.to_thread(board.change, at, by=1 if ask.get("by", 1) > 0 else -1)
            else:
                raise HTTPException(400)
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400) from None
        return board.show()

    @app.post("/board-new")
    async def new_on_board(request: Request, text: str = "") -> dict[str, Any]:
        check(request)
        try:
            await asyncio.to_thread(board.add, text, await body(request, board.LARGEST + 1))
        except ToolError as exc:
            return {**board.show(), "error": str(exc)}
        except HTTPException:
            return {**board.show(), "error": "That picture is too big. 12 MB is the most."}
        return board.show()

    @app.get("/board-picture/{at}")
    def board_picture(request: Request, at: int) -> Response:
        check(request)
        data, kind = board.picture(at)
        if not kind:
            raise HTTPException(404)
        return Response(data, media_type=kind, headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/centre")
    def centre() -> FileResponse:
        return FileResponse(WEB / "centre.html", headers=FRESH)

    @app.get("/centre-data")
    def centre_data(request: Request) -> dict[str, Any]:
        check(request)
        return panels.centre()

    @app.get("/report")
    def get_report(request: Request) -> dict[str, str]:
        check(request)
        return {"text": report.text()}

    checking = asyncio.Lock()

    @app.post("/check")
    async def check_ultron(request: Request) -> dict[str, Any]:
        """Check Ultron: every part in turn. Never sends or calls."""
        check(request)
        if checking.locked():
            raise HTTPException(409)
        async with checking:
            return {"checks": await checks.run()}

    @app.get("/exam")
    def exam_now(request: Request) -> dict[str, Any]:
        check(request)
        now = exam.state
        return {k: now[k] for k in ("running", "done", "of", "problem")} | {"text": exam.summary(now["results"]) if now["results"] else "",
                                                                            "shared": exam.summary(now["results"], shared=True) if now["results"] else ""}

    @app.post("/exam")
    async def take_exam(request: Request) -> dict[str, Any]:
        """Start it for the first provider or for all, or stop it."""
        check(request)
        ask = await request.json()
        if ask.get("stop"):
            exam.stop()
        elif not exam.state["running"]:
            exam.state["running"] = True
            job = asyncio.create_task(exam.take(None if ask.get("all") else config.order()[:1] or None))
            running.add(job)
            job.add_done_callback(running.discard)
        return {}

    @app.post("/apps-file")
    def apps_file(request: Request) -> dict[str, str]:
        check(request)
        return {"path": str(apps.template())}

    @app.websocket("/ws")
    async def ws(sock: WebSocket) -> None:
        origins = {f"http://127.0.0.1:{config.PORT}", f"http://localhost:{config.PORT}"}
        given = sock.query_params.get("token", "")
        if sock.headers.get("origin") not in origins or not hmac.compare_digest(given.encode(), token.encode()):
            await sock.close(code=4403)
            return
        await sock.accept()
        hub.sockets.add(sock)
        try:
            await sock.send_json(timers())
            await sock.send_json(panels.look())
            if hub.voice_status:
                await sock.send_json(hub.voice_status)
            if hub.asleep:
                await sock.send_json(hub.asleep)
            if hub.song:
                await sock.send_json(hub.song)
            if background.running:
                await sock.send_json(background.event())
            while True:
                msg = await sock.receive_json()
                kind = msg.get("type") if isinstance(msg, dict) else None
                if kind == "say":
                    job = brain.say(str(msg.get("text", ""))[:2000])
                elif kind == "press":
                    edited = msg.get("edited")
                    job = brain.press(str(msg.get("id")), msg.get("accept") is True,
                                      None if edited is None else str(edited)[:4000])
                elif kind == "media" and msg.get("action") in ("play_pause", "next", "previous"):
                    with contextlib.suppress(*PROBLEMS):
                        await asyncio.to_thread(system.media, msg["action"])
                    continue
                elif kind == "stop_timer" and isinstance(msg.get("id"), int):
                    store.run("UPDATE reminders SET done=1 WHERE id=? AND kind='timer'", msg["id"])
                    job = hub.emit(timers())
                elif kind == "stop_job":
                    title = msg.get("title")  # the command centre shows all of them, the island the newest
                    background.stop([j for j in background.running if j.title == title] if title else background.running[-1:])
                    continue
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
