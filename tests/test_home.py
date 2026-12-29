"""Memory, modes from the My Ultron window, WhatsApp, the island's live activities, and the installer."""

import asyncio
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from test_ultron import call, go, home, make, script  # noqa: F401
from ultron import config, instant, llm, memory, models, playing, routines, screen, settings, store, tools, voice, whatsapp
from ultron.server import create_app
from ultron.tools import TOOLS

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def fresh_memory():
    memory._heard.clear()
    yield
    memory._heard.clear()


def texts():
    return [f["text"] for f in memory.facts()]


# -- memory --


def test_learns_from_your_words_only(monkeypatch):
    sent = script(monkeypatch, {"content": "Sure."},
                  {"content": '```json\n{"add": ["Rahul is the user\'s project partner."], "drop": []}\n```'})
    b, _ = make()
    go(b.say("Rahul is my project partner, my key is sk-abcdefghijklmnopqrstuvwxyz123456"))
    assert go(memory.look_back()) == ["Rahul is the user's project partner."] and texts() == ["Rahul is the user's project partner."]
    asked = json.dumps(sent[-1])
    assert "Sure." not in asked and "sk-abcdefghijkl" not in asked
    assert not memory._heard and "Rahul is the user's project partner" in memory.for_prompt("hi")


def test_strangers_teach_it_nothing(monkeypatch):
    script(monkeypatch, {"content": "ok"}, {"content": "ok"})
    b, _ = make()
    go(b.say("the user loves scams", False))
    assert not memory._heard
    settings.save({"learn": False})
    go(b.say("I study at night"))
    assert not memory._heard


def test_what_the_model_may_change():
    memory.add("I take the 8 am bus")
    memory.add("The user works at Acme", learned=True)
    told, learned = (f["id"] for f in memory.facts())
    out = memory.take(json.dumps({"add": ["The user works at Globex", "The user has depression", "short", 5, "The user's password is hunter2",
                                          "The user works at globex."], "drop": [told, learned, "x"]}))
    assert out == ["The user works at Globex"] and texts() == ["I take the 8 am bus", "The user works at Globex"]
    for junk in ("", "no", "[1]", '{"add": "x", "drop": 3}', "{broken"):
        assert memory.take(junk) == []


def test_many_facts_send_only_what_fits():
    memory.add("The user's sister Priya lives in Pune")
    for i in range(memory.IN_PROMPT + 20):
        memory.add(f"Fact number {i} about thing{i}", learned=True)
    assert "Priya" in memory.for_prompt("when is Priya coming") and memory.for_prompt("x").count("; ") == memory.IN_PROMPT - 1


def test_old_memory_is_kept_after_the_update():
    con = sqlite3.connect(config.HOME / "ultron.db")
    con.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY, text TEXT UNIQUE)")
    con.execute("INSERT INTO facts (text) VALUES ('likes tea')")
    con.commit()
    con.close()
    assert memory.facts() == [{"id": 1, "text": "likes tea", "learned": 0}]


def test_asking_and_forgetting(monkeypatch):
    memory.add("The user likes tea")
    b, _ = make()
    assert "likes tea" in go(b.say("what do you know about me?"))
    go(b.say("forget everything about me"))
    assert b.card.kind == "confirm" and texts()
    go(b.press(b.card.id, True))
    assert not texts()


# -- modes and the window --


def test_mode_commands():
    assert instant.match("set the volume to 30%") == ("set_volume", {"percent": 30.0})
    assert instant.match("dark mode") == ("set_theme", {"look": "dark"})


def test_mode_steps(monkeypatch):
    done = []
    monkeypatch.setattr(TOOLS["set_volume"], "fn", lambda percent: done.append(percent))

    def missing(app):
        raise screen.CantDo(f"I can't see a window called {app}.")

    monkeypatch.setattr(TOOLS["close_app"], "fn", missing)
    routines.save_routine("night mode", [{"tool": "close_app", "args": {"app": "Discord"}}, {"tool": "set_volume", "args": {"percent": 10}}])
    assert routines.run_routine("night") == "Night mode is on." and done == [10]


def test_the_window(monkeypatch):
    monkeypatch.setattr(llm, "try_key", lambda: asyncio.sleep(0, ""))
    for _, env, _ in config.PROVIDERS.values():
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv("ULTRON_PROVIDER", "nvidia")
    monkeypatch.setenv("ULTRON_MODEL", "old/model")
    with TestClient(create_app()) as c:
        good = {"x-ultron-token": config.token()}
        assert c.get("/home").status_code == 200
        assert c.get("/home-data").status_code == 403 and c.post("/home-data", json={"do": "forget all"}).status_code == 403

        def do(**ask):
            return c.post("/home-data", json=ask, headers=good).json()

        steps = [{"tool": "open_app", "args": {"name": "Notion"}}, {"tool": "set_volume", "args": {"percent": 20}}]
        assert do(do="save mode", name="study mode", steps=steps)["modes"][0]["words"] == ["Open Notion", "Volume to 20%"]
        assert [m["name"] for m in do(do="save mode", name="focus mode", old="study mode", steps=steps)["modes"]] == ["focus mode"]
        assert do(do="save mode", name="x mode", steps=[{"tool": "send_message", "args": {}}])["error"]
        assert do(do="save mode", name="x mode", steps=[{"tool": "open_app", "args": {}}])["error"]
        do(do="save mode", name="work mode", steps=steps)
        assert "already" in do(do="save mode", name="work mode", old="focus mode", steps=steps)["error"]
        assert len(do(do="nonsense")["modes"]) == 2
        assert c.get("/settings", headers=good).json()["modes"] == ["focus mode", "work mode"]

        assert do(do="add fact", text="I like tea")["facts"][0]["text"] == "I like tea"
        assert do(do="add fact", text="i like tea.")["error"]
        assert do(do="delete fact", id=1)["facts"] == []

        assert "key" in do(do="save key", provider="gemini", key="bad key\nX=1")["error"]
        (config.HOME / ".env").write_text("TELEGRAM_BOT_TOKEN=1:x\nULTRON_MODEL=old/model\n")
        out = do(do="save key", provider="gemini", key="AIzaTestTestTestTest")
        kept = (config.HOME / ".env").read_text()
        assert out["providers"]["gemini"] and "AIza" not in json.dumps(out) and config.models()[0].key == "AIzaTestTestTestTest"
        assert "TELEGRAM_BOT_TOKEN=1:x" in kept and "ULTRON_MODEL" not in kept and config.models()[0].name != "old/model"


def test_window_offers_only_steps_a_mode_can_have():
    page = (ROOT / "ultron/web/home.html").read_text(encoding="utf-8")
    listed = set(re.findall(r"^  (\w+): \['", page.split("const ACTIONS")[1].split("const STARTERS")[0], re.M))
    assert listed == routines.ALLOWED


# -- WhatsApp --


class Phone:
    """A pretend WhatsApp window: what the message box says, and what was pressed."""

    def __init__(self, box="", opens="", button=True, stuck=False):
        self.box, self.opens, self.button, self.stuck, self.pressed = box, opens, button, stuck, []

    def windows(self):
        return [screen.Window(1, "Ultron", "ultron"), screen.Window(2, "WhatsApp", "whatsapp.root")]

    def boxes(self, win):
        assert win.hwnd == 2
        return [(screen.Item(0, "textbox", "Search", (0, 0, 10, 10)), ""), (screen.Item(0, "textbox", "Type a message", (0, 90, 80, 100)), self.box)]

    def items(self, win):
        return [screen.Item(1, "button", "Send", (90, 90, 100, 100))] if self.button else []

    def focus(self, win):
        pass

    def click(self, at, *a):
        self.pressed.append(tuple(at))
        if at[0] > 85 and not self.stuck:
            self.box = ""

    def press(self, keys):
        self.pressed.append(keys)
        self.box = ""


@pytest.fixture
def phone(monkeypatch):
    def use(**k):
        p = Phone(**k)
        monkeypatch.setattr(screen, "desktop", lambda: p)
        monkeypatch.setattr(whatsapp, "ready", lambda: True)
        monkeypatch.setattr(whatsapp, "PATIENCE", 0.2)
        monkeypatch.setattr(whatsapp.time, "sleep", lambda s: None)

        def link(url):
            p.link = url
            p.box = p.opens or p.box
        monkeypatch.setattr(whatsapp.system, "open_link", link)
        store.run("INSERT INTO contacts (name, phone) VALUES ('Rahul', '919876543210')")
        return p
    return use


def test_whatsapp_sends_after_a_yes(monkeypatch, phone):
    p = phone(opens="On my way\u200b")
    script(monkeypatch, {"tool_calls": [call("send_message", to="Rahul", text="On my way")]})
    b, _ = make()
    go(b.say("text rahul on my way"))
    assert b.card.view["action"] == "Send" and not p.pressed
    assert go(b.press(b.card.id, True)) == "Sent to Rahul on WhatsApp."
    assert p.pressed == [(95, 95)] and p.link == "whatsapp://send?phone=919876543210&text=On%20my%20way"


def test_whatsapp_presses_nothing_it_is_not_sure_of(phone):
    p = phone(opens="Something else")
    assert "couldn't press send" in tools.send_message("Rahul", "Hi") and not p.pressed


def test_whatsapp_same_words_waiting_in_another_chat(phone):
    p = phone(box="Hi")
    assert "couldn't press send" in tools.send_message("Rahul", "Hi") and not p.pressed


def test_whatsapp_without_a_send_button_and_when_stuck(phone):
    p = phone(opens="Hi", button=False)
    assert tools.send_message("Rahul", "Hi") == "Sent to Rahul on WhatsApp." and p.pressed[-1] == "enter"
    store.run("DELETE FROM contacts")
    phone(opens="Hi", stuck=True)
    assert "still shows" in tools.send_message("Rahul", "Hi")


# -- the island --


def test_music_and_charging(monkeypatch):
    songs = [{"title": "A", "artist": "", "art": "", "playing": True, "position": p, "length": 90} for p in (1, 2, 3, 40)] + [None]
    power, seen = iter([(50, True), (50, True), (50, False), (50, False), (50, False)]), []

    class Music:
        async def now(self):
            return songs.pop(0)

    async def emit(e):
        seen.append(e)

    async def nap(_s):
        if not songs:
            raise asyncio.CancelledError

    monkeypatch.setattr(playing.notice, "power", lambda: next(power))
    monkeypatch.setattr(playing.asyncio, "sleep", nap)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(playing.watch(emit, lambda: True, Music()))
    assert [e.get("text") or (e["song"] or {}).get("position") for e in seen] == [1, "On battery", 40, None]


def test_timer_can_be_stopped_from_the_island():
    with TestClient(create_app()) as c, c.websocket_connect(f"/ws?token={config.token()}", headers={"origin": f"http://127.0.0.1:{config.PORT}"}) as ws:
        tools.TOOLS["set_timer"].fn(minutes=5)
        assert [ws.receive_json()["type"] for _ in range(2)] == ["timers", "look"]
        ws.send_json({"type": "stop_timer", "id": store.query("SELECT id FROM reminders")[0]["id"]})
        assert ws.receive_json() == {"type": "timers", "timers": []}


# -- voice ID --


def test_voice_from_the_old_model_is_learned_again():
    config.HOME.mkdir(exist_ok=True)
    np.savez(config.HOME / "voice.npz", print=np.ones(4), limit=0.4)
    old = voice.Owner()
    assert not old.known and old.outdated
    old.learn([np.array([1, 0, 0, 0], np.float32)] * 5)
    assert voice.Owner().known and not voice.Owner().outdated


def test_more_is_asked_of_longer_speech():
    o = voice.Owner()
    o.limit = 0.6
    assert o.is_me(0.62, 1.5) and not o.is_me(0.62, 5) and o.is_me(0.75, 5)


# -- the installer --


def test_installer_and_backend_agree():
    shell = json.loads((ROOT / "shell/package.json").read_text())
    assert f'version = "{shell["version"]}"' in (ROOT / "pyproject.toml").read_text()
    packed = set(shell["build"]["files"])
    assert set(re.findall(r"path\.join\(DIR, '([^']+)'\)|require\('\./([^']+)'\)", (ROOT / "shell/main.js").read_text())) and {"main.js", "preload.js", "icon.png"} <= packed
    assert all((ROOT / "shell" / f).exists() for f in packed) and models.SPEAKER in models.FILES


def test_the_installed_app_never_ends_without_a_word():
    main = (ROOT / "shell/main.js").read_text(encoding="utf-8")
    assert main.index("setPath('userData'") < main.index("requestSingleInstanceLock")  # not the lock of a copy run from the code
    assert "stdio: ['ignore', log, log]" in main and "lastWords()" in main
    assert set(re.findall(r"loadFile\('([^']+)'\)", main)) <= set(json.loads((ROOT / "shell/package.json").read_text())["build"]["files"])


def test_light_mode_uses_smaller_models_and_gives_your_voice_back(monkeypatch):
    fetched = []

    def get(_method, url, **_k):
        fetched.append(url.rsplit("/", 1)[-1])
        raise OSError("offline")

    monkeypatch.setattr(models.httpx, "stream", get)
    settings.save({"voice": "heart", "light": True})
    assert models.small() and "110m" in models.stt().name and models.voice_name() == "kristin" and "heart" not in models.voices()
    for name in models.FILES:  # everything but the two that light mode replaces
        if "parakeet" not in name:
            (models.folder() / name.removesuffix(".tar.bz2")).mkdir(parents=True, exist_ok=True)
    with pytest.raises(OSError):
        models.ensure()
    assert "110m" in fetched[0] and settings.pace(30) == 120
    settings.save({"language": "hi"})
    assert not models.small() and "0.6b" in models.stt().name  # the small one only knows English
    settings.save({"language": "en", "light": False})
    assert models.voice_name() == "heart" and "0.6b" in models.stt().name and settings.pace(30) == 30
