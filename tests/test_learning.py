"""What Ultron trains by itself, its copies of the memory, and typing for you."""

import random
import sqlite3
import time
from datetime import datetime, timedelta

import numpy as np
import pytest

from test_ultron import FakeDesk, call, do, go, home, make, script  # noqa: F401
from ultron import abilities, config, exam, instant, learning, llm, meaning, memory, pilot, screen, settings, store, tools
from ultron.screen import Item
from ultron.system import CantDo


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(learning, "_reflex", None)
    monkeypatch.setattr(learning, "_made", ())


def words(texts):
    """A stand-in for the meaning model: which words are in it."""
    out = []
    for t in texts:
        v = np.zeros(256, np.float32)
        for w in t.lower().split():
            v[sum(map(ord, w)) * 7 % 256] += 1
        out.append(v / max(1e-6, np.linalg.norm(v)))
    return out


def test_the_network_learns():
    said = ["play a song", "play music", "some music please", "set a timer", "a timer for ten minutes", "start the timer"]
    net = learning.Reflex(words(said), ["media"] * 3 + ["set_timer"] * 3)
    p = net(words(["please play some music", "timer for five minutes"]))
    assert [net.names[i] for i in p.argmax(1)] == ["media", "set_timer"] and np.allclose(p.sum(1), 1)


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(meaning, "model", lambda: words)
    monkeypatch.setattr(meaning, "_known", {})


def test_it_goes_on_learning_from_you_but_never_gets_worse(monkeypatch, model):
    first = learning.train()
    assert learning.train() is first  # nothing new: nothing to do
    assert abilities.scores("zorp the flimflam")["set_timer"] < 0.5
    for n in range(4):
        learning.teach(f"zorp the flimflam {n}", "set_timer")
    learning.train()
    said = abilities.scores("zorp the flimflam")
    assert max(said, key=said.get) == "set_timer" and "set_timer" in abilities.fitting("zorp the flimflam")
    good = learning.recall(learning._reflex)
    for q in exam.questions()[:80]:  # nonsense lessons that would make it forget what it knew
        learning.teach(q.said, "forget_everything")
    learning.train()
    assert learning.recall(learning._reflex) >= good - 2 * learning.WORSE - 1e-9
    learning.forget()
    assert not learning.guess("anything") and not store.query("SELECT * FROM taught")


def test_what_goes_well_is_kept_and_what_was_wrong_is_not(monkeypatch):
    b, _ = make()
    script(monkeypatch, do(call("set_reminder", text="tea", in_minutes=5)), {"content": "I'll remind you."})
    go(b.say("poke me about the tea in five"))
    assert [(r["said"], r["tool"]) for r in store.query("SELECT * FROM taught")] == [("poke me about the tea in five", "set_reminder")]
    go(b.say("that's wrong"))
    assert not store.query("SELECT * FROM taught")
    settings.save({"learn": False})
    script(monkeypatch, do(call("set_reminder", text="tea", in_minutes=5)), {"content": "I'll remind you."})
    go(b.say("nudge me about the kettle in five"))
    assert not store.query("SELECT * FROM taught")


# -- the tree --


def offers(rule, many=60, today=None):
    for n in range(many):
        then = ((today or datetime.now()) - timedelta(days=many - n)).replace(hour=(8, 14, 21)[n % 3], minute=0)
        store.run("INSERT INTO offers VALUES (?,?,?)", then.timestamp(), "habit:open_notion>open_app", int(rule(then, n)))


def test_the_tree_learns_when_you_want_offers(monkeypatch):
    monkeypatch.setattr(random, "random", lambda: 0.5)
    at = lambda h: datetime.now().replace(hour=h, minute=0)  # noqa: E731
    assert learning.welcome("habit:open_notion>open_app", at(21))  # knows nothing yet
    offers(lambda then, _n: then.hour < 12)
    assert learning.welcome("habit:open_notion>open_app", at(8)) and not learning.welcome("habit:open_notion>open_app", at(21))
    monkeypatch.setattr(random, "random", lambda: 0.01)
    assert learning.welcome("habit:open_notion>open_app", at(21))  # now and then it tries again


def test_the_tree_stays_out_when_there_is_no_pattern():
    for weekday in range(7):  # by chance the weekends can look special
        store.run("DELETE FROM offers")
        r = random.Random(3)
        offers(lambda _t, _n: r.random() < 0.6, today=datetime.now() - timedelta(days=weekday))
        assert learning.timing() is None, weekday


# -- waiting for a provider --


def test_a_quick_provider_is_given_less_time(monkeypatch):
    monkeypatch.setattr(llm, "_waits", {})
    quick, slow = config.Model("https://a.example", "a"), config.Model("https://b.example", "b")
    assert llm._patience(quick) == llm.HEDGE
    llm._waits.update({quick: [0.4] * 19 + [9.0], slow: [6.0] * 20})
    assert llm._patience(quick) == llm.SOONEST and llm._patience(slow) == llm.HEDGE


# -- the memory --


def test_a_copy_a_day_and_back_from_damage(caplog):
    memory.add("Rahul is my project partner")
    store.look_after()
    copy, = store._backups()
    for day in range(5):
        (config.HOME / f"ultron-2020-01-0{day + 1}.backup").write_bytes(copy.read_bytes())
    store.look_after()
    assert len(store._backups()) == store.BACKUPS and store._backups()[0] == copy
    (config.HOME / "ultron.db").write_bytes(b"this is not a database at all" * 200)
    store.look_after()
    assert memory.facts()[0]["text"] == "Rahul is my project partner" and "damaged" in caplog.text
    memory.forget_all()
    assert not store._backups() and not (config.HOME / "ultron.damaged").exists()


def test_a_busy_memory_is_not_a_damaged_one():
    memory.add("I like tea")
    con = sqlite3.connect(config.HOME / "ultron.db", timeout=0)
    con.execute("BEGIN EXCLUSIVE")
    began = time.monotonic()
    assert store._sound(config.HOME / "ultron.db") and time.monotonic() - began < 8
    con.close()


# -- typing for you --


def test_typing_where_the_cursor_is(monkeypatch):
    assert instant.match("type this: see you at five") == ("type_here", {"text": "see you at five"})
    assert instant.match("type a letter to my boss") is None
    box = lambda **k: Item(1, k.pop("kind", "textbox"), "Message", (0, 0, 9, 9), **k)  # noqa: E731
    d = FakeDesk(focus=box())
    monkeypatch.setattr(screen, "desktop", lambda: d)
    assert pilot.type_here("see you at five") == "Typed." and d.did == [("type", "see you at five")]
    for focus, app, text in ((box(password=True), "chrome", "hi there"), (box(kind="button"), "chrome", "hi there"), (None, "chrome", "hi there"), (box(), "cmd", "hi there"), (box(), "chrome", "my password is hunter22")):
        d = FakeDesk(focus=focus, app=app)
        with pytest.raises(CantDo):
            pilot.type_here(text)
        assert not d.did
