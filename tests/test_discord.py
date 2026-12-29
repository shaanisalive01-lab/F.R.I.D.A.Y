"""Ultron on Discord: pairing, buttons, and a pretend gateway that speaks the real protocol."""

import asyncio
import json

import pytest
import websockets

from test_ultron import call, go, home, script  # noqa: F401
from ultron import discord, store, telegram
from ultron.tools import ToolError


@pytest.fixture
def bot():
    sent = []

    def start():
        link = discord.Link("SECRET.TOKEN")

        async def api(method, path="", **body):
            sent.append((method, path, body))
            return {}

        link.call = api
        return link

    return start, sent


def message(channel, text, **more):
    return {"op": 0, "s": 5, "t": "MESSAGE_CREATE", "d": {"channel_id": str(channel), "content": text, "author": {"id": "1"}, **more}}


def press(channel, what, **more):
    return {"op": 0, "s": 6, "t": "INTERACTION_CREATE", "d": {"type": 3, "id": "9", "token": "t", "channel_id": str(channel), "data": {"custom_id": what}, **more}}


def said(sent):
    return [(p, b["content"]) for _, p, b in sent if p.endswith("/messages")]


def test_only_the_paired_chat_is_answered(bot):
    start, sent = bot

    async def run():
        link = start()
        code = link.new_code()
        for m in (message(7, "hello"), message(7, code, guild_id="55"), message(7, code, author={"id": "2", "bot": True})):
            await link.handle(m)
        assert link.chat is None and not sent
        await link.handle(message(7, code))
        assert link.chat == 7 and said(sent)[0][0] == "/channels/7/messages"
        sent.clear()
        await link.handle(message(8, "what time is it"))
        await link.handle(message(7, "what time is it", guild_id="55"))
        assert not sent
        await link.handle(message(7, "what time is it"))
        assert said(sent)[0][1].startswith("It's ")
        assert store.note("telegram") is None  # each app has its own pairing

    go(run())


def test_sending_needs_the_button_of_the_right_person(bot, monkeypatch):
    start, sent = bot
    store.note("discord", "7")
    script(monkeypatch, {"tool_calls": [call("save_contact", name="Asha", phone="+91 98765 43210")]})

    async def run():
        link = start()
        await link.handle(message(7, "save Asha's number"))
        body = sent[-1][2]
        yes = body["components"][0]["components"][0]["custom_id"]
        assert body["allowed_mentions"] == {"parse": []}
        await link.handle(press(8, yes))
        await link.handle(press(7, yes, guild_id="55"))
        assert not store.query("SELECT * FROM contacts")
        await link.handle(press(7, yes))
        await asyncio.sleep(0)
        assert store.query("SELECT * FROM contacts")[0]["name"] == "Asha"
        assert any(p.endswith("/callback") for _, p, _ in sent)

    go(run())


def test_it_speaks_with_the_gateway(bot, monkeypatch):
    start, sent = bot
    store.note("discord", "7")
    got = []

    async def gateway(ws):
        await ws.send(json.dumps({"op": 10, "d": {"heartbeat_interval": 50}}))
        got.append(json.loads(await ws.recv()))
        while got[-1]["op"] != 2:
            got.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"op": 0, "s": 1, "t": "READY", "d": {"user": {"username": "my_bot"}}}))
        await ws.send(json.dumps(message(7, "what time is it")))
        got.append(json.loads(await ws.recv()))
        while not (got[-1]["op"] == 1 and got[-1]["d"] == 5):
            got.append(json.loads(await ws.recv()))
        await ws.close(4004)

    async def run():
        async with websockets.serve(gateway, "127.0.0.1", 0) as server:
            monkeypatch.setattr(discord, "GATEWAY", f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}")
            link = start()
            await asyncio.wait_for(link.run(), 10)  # a wrong token is no reason to go on trying

    go(run())
    assert next(g for g in got if g["op"] == 2)["d"]["intents"] == 4096 and said(sent)[0][1].startswith("It's ")


def test_connecting_says_what_is_missing(monkeypatch, bot):
    with pytest.raises(ToolError, match="developers"):
        telegram.connect_phone("discord")
    monkeypatch.setattr(discord, "link", bot[0]())
    with pytest.raises(ToolError, match="can't reach Discord"):
        telegram.connect_phone()
    discord.link.name = "my_bot"
    assert "open Discord, find my_bot" in telegram.connect_phone()
    store.note("discord", "7"), store.note("telegram", "8")
    telegram.disconnect_phone("discord")
    assert store.note("discord") is None and store.note("telegram") == "8"
