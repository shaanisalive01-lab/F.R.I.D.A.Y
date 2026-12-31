"""Reach Ultron from your phone through your own Telegram bot. Only the one chat you pair with a
code shown on this computer is ever answered. Your computer has to be on."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import secrets
import time
from typing import Any

import httpx

from ultron import store
from ultron.brain import Brain
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
API = "https://api.telegram.org"
# Things you must be at the computer for: to watch, stop or speak into.
AT_THE_COMPUTER = {"control_screen", "point_at", "call_contact", "book_table", "send_message", "copy_text", "connect_phone", "connect_app", "play_tabs", "full_control", "type_here", "close_tabs", "shortcut", "google_translate", "search_site", "write_document", "open_here", "own_browser", "command_centre", "island_look", "learn_person", "doorbell", "look_at_camera", "close_windows", "screenshot", "brightness", "problem_report"}
link: Link | None = None


class Link:
    APP = "Telegram"

    def __init__(self, token: str):
        self.token = token
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(20, read=70))
        self.brain = Brain(self.emit, blocked=AT_THE_COMPUTER, card_seconds=1800)  # you may look at your phone later
        self.card: dict[str, Any] | None = None
        self.code, self.code_until, self.tries = "", 0.0, 0
        self.name = ""
        self.jobs: set[asyncio.Task] = set()

    @property
    def chat(self) -> int | None:
        saved = store.note(self.APP.lower())
        return int(saved) if saved else None

    def new_code(self) -> str:
        self.code, self.code_until, self.tries = f"{secrets.randbelow(10**6):06}", time.time() + 600, 0
        return self.code

    async def call(self, method: str, **body: Any) -> Any:
        r = await self.http.post(f"{API}/bot{self.token}/{method}", json=body)
        data = r.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('error_code')} {data.get('description')}")
        return data["result"]

    async def typing(self) -> None:
        await self.call("sendChatAction", chat_id=self.chat, action="typing")

    async def send(self, chat: int, text: str, card: dict[str, Any] | None = None) -> None:
        body: dict[str, Any] = {"chat_id": chat, "text": text[:4000]}
        if card:
            yes = "Yes" if card["type"] == "suggest" else card.get("action", "Yes")
            body["reply_markup"] = {"inline_keyboard": [[{"text": yes, "callback_data": f"y{card['id']}"},
                                                         {"text": "No", "callback_data": f"n{card['id']}"}]]}
        await self.call("sendMessage", **body)

    async def emit(self, event: dict[str, Any]) -> None:
        """What the phone's brain says. Cards become buttons under the reply."""
        if event["type"] == "state" and event["state"] == "thinking" and self.chat:
            self._later(self.typing())
        elif event["type"] in ("confirm", "suggest"):
            self.card = event
        elif event["type"] == "clear":
            self.card = None
        elif event["type"] == "reply" and self.chat:
            card, self.card = self.card, None
            text = event["text"]
            if card and card["title"].rstrip("?") not in text:
                text = "\n\n".join(filter(None, [text, card["title"], card.get("body")]))
            if text:
                try:
                    await self.send(self.chat, text, card)
                except Exception as exc:
                    log.warning("Couldn't answer on %s: %s", self.APP, self._safe(exc))

    def heard(self, event: dict[str, Any]) -> None:
        """Reminders and finished calls also go to the phone."""
        if event.get("type") == "alert" and event.get("title") in ("Reminder", "Time's up", "Call finished", "Keeping watch", "Doorbell") and self.chat:
            self._later(self.send(self.chat, f"{event['title']}: {event['text']}"))

    def _later(self, coro: Any) -> None:
        async def safely() -> None:
            try:
                await coro
            except Exception as exc:
                log.warning("%s: %s", self.APP, self._safe(exc))

        job = asyncio.get_running_loop().create_task(safely())
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    def _safe(self, exc: BaseException) -> str:
        return f"{type(exc).__name__}: {exc}".replace(self.token, "[token]")

    async def run(self) -> None:
        offset, wait = 0, 5
        while True:
            try:
                if not self.name:
                    self.name = (await self.call("getMe"))["username"]
                    log.info("Telegram bot @%s is ready%s", self.name, "" if self.chat else ", not paired yet")
                for u in await self.call("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"]):
                    offset = u["update_id"] + 1
                    self._later(self.handle(u))
                wait = 5
            except asyncio.CancelledError:
                await self.http.aclose()
                raise
            except Exception as exc:
                log.warning("Telegram: %s", self._safe(exc))
                await asyncio.sleep(wait)
                wait = min(wait * 2, 300)

    async def handle(self, update: dict[str, Any]) -> None:
        if press := update.get("callback_query"):
            chat = (press.get("message") or {}).get("chat", {}).get("id")
            if chat is not None and chat == self.chat and press["from"]["id"] == self.chat:
                # Only looks: if these fail, your answer must still count.
                self._later(self.call("answerCallbackQuery", callback_query_id=press["id"]))
                self._later(self.call("editMessageReplyMarkup", chat_id=chat, message_id=press["message"]["message_id"]))
                data = press.get("data", "")
                await self.brain.press(data[1:], data[:1] == "y")
            return
        msg = update.get("message") or {}
        chat, text = msg.get("chat") or {}, (msg.get("text") or "").strip()
        if chat.get("type") != "private":
            return
        if chat["id"] != self.chat:
            await self._pair(chat["id"], text)
        elif not text:
            await self.send(chat["id"], "I can only read text here for now.")
        elif text == "/start":
            await self.send(chat["id"], "I'm here. Ask me anything.")
        elif time.time() - msg.get("date", 0) > 900:
            await self.send(chat["id"], f"I was offline when you sent \"{text[:80]}\". Send it again if you still want it.")
        else:
            await self.brain.say(text)

    async def _pair(self, chat: int, text: str) -> None:
        """Strangers get no answer at all, and only a few guesses."""
        if not self.code or time.time() > self.code_until or self.tries >= 5:
            return
        text = re.sub(r"\s", "", text)
        if text.isascii() and hmac.compare_digest(text, self.code):
            old, self.code = self.chat, ""
            store.note(self.APP.lower(), str(chat))
            await self.send(chat, "Hello! This phone is connected. Ask me anything, or tell me what to do.")
            if old and old != chat:
                await self.send(old, "Another phone was connected, so this one is not any more.")
        elif text.isdigit():
            self.tries += 1


HOW = {"telegram": "First make a bot: message BotFather on Telegram, send /newbot, and put the token in the settings file as TELEGRAM_BOT_TOKEN. The README shows how.",
       "discord": "First make a bot on discord.com/developers and put its token in the settings file as DISCORD_BOT_TOKEN. The README shows how."}


def links() -> dict[str, Link]:
    """The phone links that are set up."""
    from ultron import discord

    return {name: x for name, x in (("telegram", link), ("discord", discord.link)) if x}


@tool("Connect the user's phone through Telegram or Discord: gives a code to send to the bot. app is telegram or discord, only when they say which.", {"app": "string?"}, effect=True, when="phone|telegram|discord|mobile")
def connect_phone(app: str = "") -> str:
    app, have = app.strip().lower(), links()
    if app and app not in HOW:
        raise ToolError("I can connect Telegram or Discord.")
    app = app or next(iter(have), "telegram")
    if app not in have:
        raise ToolError(HOW[app])
    bot = have[app]
    if not bot.name:
        raise ToolError(f"I can't reach {bot.APP}. Check the token and your internet.")
    code = bot.new_code()
    return f"On your phone, open {bot.APP}, find {'@' if app == 'telegram' else ''}{bot.name} and send it this code within ten minutes: {code[:3]} {code[3:]}"


@tool("Disconnect the phone from Ultron. app is telegram or discord; empty for both.", {"app": "string?"}, effect=True, when="phone|telegram|discord|mobile")
def disconnect_phone(app: str = "") -> str:
    app = app.strip().lower()
    for name in HOW:
        if app in ("", name):
            store.run("DELETE FROM notes WHERE name=?", name)
    return f"{app.capitalize()} is disconnected." if app else "Your phone is disconnected."


def from_env() -> Link | None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    return Link(token) if token else None
