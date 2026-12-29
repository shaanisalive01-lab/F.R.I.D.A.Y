"""Reach Ultron from your phone through your own Discord bot: the same pairing and the same rules as Telegram. It answers one
private chat only, never a server, and connects outwards, so nothing on your computer is opened to the internet."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from typing import Any

import websockets

from ultron import telegram

log = logging.getLogger(__name__)
API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
PRIVATE_MESSAGES = 1 << 12
REFUSED = {4004, 4010, 4011, 4012, 4013, 4014}  # trying again won't help
link: Link | None = None


class Link(telegram.Link):
    APP = "Discord"
    seq: int | None = None

    async def call(self, method: str, path: str = "", **body: Any) -> Any:
        for _ in range(3):
            r = await self.http.request(method, f"{API}{path}", json=body or None, headers={"Authorization": f"Bot {self.token}"})
            if r.status_code != 429:
                break
            await asyncio.sleep(min(10.0, float(r.json().get("retry_after", 1))))
        if r.status_code >= 400:
            raise RuntimeError(f"Discord {method} {path.split('/')[1]}: {r.status_code}")
        return r.json() if r.content else {}

    async def typing(self) -> None:
        await self.call("POST", f"/channels/{self.chat}/typing")

    async def send(self, chat: int, text: str, card: dict[str, Any] | None = None) -> None:
        body: dict[str, Any] = {"content": text[:1950], "allowed_mentions": {"parse": []}}
        if card:
            yes = "Yes" if card["type"] == "suggest" else card.get("action", "Yes")
            body["components"] = [{"type": 1, "components": [{"type": 2, "style": 3, "label": yes[:80], "custom_id": f"y{card['id']}"},
                                                            {"type": 2, "style": 2, "label": "No", "custom_id": f"n{card['id']}"}]}]
        await self.call("POST", f"/channels/{chat}/messages", **body)

    async def handle(self, event: dict[str, Any]) -> None:
        d, kind = event.get("d") or {}, event.get("t")
        if d.get("guild_id"):  # somebody in a server
            return
        chat = int(d.get("channel_id") or 0)
        if kind == "INTERACTION_CREATE" and d.get("type") == 3 and chat and chat == self.chat:
            # Take the buttons away. Only looks: if it fails, your answer must still count.
            self._later(self.call("POST", f"/interactions/{d['id']}/{d['token']}/callback", type=7, data={"components": []}))
            data = str((d.get("data") or {}).get("custom_id", ""))
            await self.brain.press(data[1:], data[:1] == "y")
        elif kind == "MESSAGE_CREATE" and chat and not (d.get("author") or {}).get("bot"):
            text = str(d.get("content") or "").strip()
            if chat != self.chat:
                await self._pair(chat, text)
            elif text:
                await self.brain.say(text[:2000])
            else:
                await self.send(chat, "I can only read text here for now.")

    async def _beat(self, ws: Any, every: float) -> None:
        await asyncio.sleep(every * random.random())
        while True:
            await ws.send(json.dumps({"op": 1, "d": self.seq}))
            await asyncio.sleep(every)

    async def _session(self) -> None:
        async with websockets.connect(GATEWAY, max_size=1 << 22) as ws:
            beat = None
            try:
                async for raw in ws:
                    event = json.loads(raw)
                    self.seq = event.get("s") or self.seq
                    if event["op"] == 10:
                        beat = asyncio.create_task(self._beat(ws, event["d"]["heartbeat_interval"] / 1000))
                        await ws.send(json.dumps({"op": 2, "d": {"token": self.token, "intents": PRIVATE_MESSAGES, "properties": {"os": "computer", "browser": "ultron", "device": "ultron"}}}))
                    elif event["op"] == 1:
                        await ws.send(json.dumps({"op": 1, "d": self.seq}))
                    elif event["op"] in (7, 9):  # it wants us to connect again
                        return
                    elif event["op"] == 0 and event.get("t") == "READY":
                        self.name = event["d"]["user"]["username"]
                        log.info("Discord bot %s is ready%s", self.name, "" if self.chat else ", not paired yet")
                    elif event["op"] == 0:
                        self._later(self.handle(event))
            finally:
                if beat:
                    beat.cancel()

    async def run(self) -> None:
        wait = 5
        while True:
            began = asyncio.get_running_loop().time()
            try:
                await self._session()
            except asyncio.CancelledError:
                await self.http.aclose()
                raise
            except websockets.ConnectionClosed as exc:
                if exc.rcvd and exc.rcvd.code in REFUSED:
                    log.warning("Discord refused the bot (%s). Check DISCORD_BOT_TOKEN.", exc.rcvd.code)
                    self.name = ""
                    return
            except Exception as exc:
                log.warning("Discord: %s", self._safe(exc))
            wait = 5 if asyncio.get_running_loop().time() - began > 60 else min(wait * 2, 300)
            await asyncio.sleep(wait)


def from_env() -> Link | None:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    return Link(token) if token else None
