"""Finding any app, pointing at the right thing, and having ideas without acting on them."""

import json
import struct
import time

import pytest

from test_ultron import FINISH, FakeDesk, call, desk, do, go, home, make, script  # noqa: F401
from ultron import checks, ideas, instant, llm, look, screen, settings, store, system
from ultron.screen import Item, Window
from ultron.tools import TOOLS, ToolError

APPS = ["Zen Browser", "Claude", "Microsoft Store", "Microsoft Edge", "Microsoft Edge WebView", "Visual Studio Code", "WhatsApp",
        "Adobe Creative Cloud", "Discord", "Spotify", "Word", "WordPad", "Phone Link"]


# -- apps --


@pytest.mark.parametrize("said,app", [
    ("claude", "Claude"), ("Claude app", "Claude"), ("the claude app", "Claude"), ("cloud", "Claude"), ("claude desktop", "Claude"),
    ("zen", "Zen Browser"), ("microsoft store", "Microsoft Store"), ("Microsoft app", "Microsoft Store"), ("store", "Microsoft Store"),
    ("edge", "Microsoft Edge"), ("vs code", "Visual Studio Code"), ("whats app", "WhatsApp"), ("creative cloud", "Adobe Creative Cloud"),
    ("discard", "Discord"), ("word", "Word"), ("phone link", "Phone Link"), ("photoshop", ""), ("the", ""),
])
def test_the_app_people_mean(said, app):
    assert system.pick(said, APPS)[0] == app


def test_store_apps_are_listed_and_opened(monkeypatch):
    found = system.start_apps(json.dumps([{"Name": "Claude", "AppID": "Claude_pzs8sxrjxfjjc!Claude"}, {"Name": None, "AppID": "x"}]))
    assert found == [("Claude", "shell:AppsFolder\\Claude_pzs8sxrjxfjjc!Claude")]

    def blocked():
        raise OSError

    opened = []
    monkeypatch.setattr(system.sys, "platform", "win32")
    monkeypatch.setattr(system, "_start_apps", lambda: found)
    monkeypatch.setattr(system, "_shortcuts", lambda: [("claude", "C:\\old.lnk"), ("Uninstall Zen", "C:\\un.lnk"), ("Zen", "C:\\zen.lnk")])
    monkeypatch.setattr(system, "_registered", blocked)
    monkeypatch.setattr(system.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(system, "_apps", (-1e9, {}))
    assert system.installed() == {"Claude": found[0][1], "Zen": "C:\\zen.lnk"}  # one blocked way doesn't stop the others
    assert system.open_app("claude app") == "Opening Claude." and system.open_app("microsoft store") == "Opening Microsoft Store."
    assert opened == [found[0][1], "ms-windows-store:"]
    with pytest.raises(system.CantDo, match="closest I have: Claude"):
        system.open_app("clyde")
    assert checks.finding_apps()[0] == checks.WORKS


@pytest.mark.parametrize("said,want", [
    ("open the Claude app", ("open_app", {"name": "Claude"})), ("open the microsoft store", ("open_app", {"name": "microsoft store"})),
    ("click on Export", ("control_screen", {"task": "click on Export"})), ("press the Next button", ("control_screen", {"task": "click the Next button"})),
    ("show me the export button", ("point_at", {"what": "export button"})), ("where is the volume slider on my screen", ("point_at", {"what": "volume slider"})),
    ("think for yourself", ("voice", {"action": "ideas"})), ("stop thinking for yourself", ("voice", {"action": "no_ideas"})),
    ("where is the Eiffel Tower", None), ("find a good biology book", None), ("open the invoice", None),
])
def test_what_is_understood_at_once(said, want):
    assert instant.match(said) == want


@pytest.mark.parametrize("said", ["what am I pointing at", "what's this button under my mouse", "what does this button do"])
def test_questions_about_the_mouse(said):
    assert instant.lookup(said) == ("look_at_screen", {})


# -- pointing --


def test_click_by_name_needs_no_model(monkeypatch, desk):
    d = desk(("button", "Export"), ("button", "Export as PDF"), ("text", "Export"))
    script(monkeypatch)  # any call to the model would fail
    assert go(make()[0].say("click Export")) == 'I clicked "Export".' and d.did == [("click", (14, 14))]


def test_a_named_click_keeps_the_rules(monkeypatch, desk):
    d = desk(("button", "Delete"))
    script(monkeypatch)
    b, _ = make()
    assert "Delete" in go(b.say("click delete")) and d.did == []
    assert go(b.say("yes")) == 'I clicked "Delete".' and d.did == [("click", (14, 14))]
    d = desk(("button", "OK"), app="1password")
    go(make()[0].say("click OK"))
    assert d.did == []


def test_two_that_fit_are_left_to_the_model_which_knows_the_mouse(monkeypatch, desk):
    d = desk(("button", "Open"), ("button", "Open"))
    d.at = (24, 24)
    sent = script(monkeypatch, do(call("click", id=2)), FINISH)
    go(make()[0].say("click Open"))
    assert d.did == [("click", (24, 24))] and "mouse is on: #2" in sent[0][-1]["content"]


def test_this_is_what_the_mouse_is_on():
    big, small = Item(1, "item", "Card", (0, 0, 100, 100)), Item(2, "button", "Like", (10, 10, 20, 20))
    assert screen.pinpoint([big, small], "this", (15, 15)) == [small] and screen.pinpoint([big, small], "this", (500, 5)) == []
    assert screen.pinpoint([big, small], "like button") == [small] and screen.pinpoint([big, small], "export") == []


class Drawn(FakeDesk):
    """An app that draws its own buttons and says nothing about them."""

    def picture(self, win, widest=0):
        return screen.png(200, 100, bytes(200 * 100 * 4))

    def rect(self, hwnd):
        return 1000, 500, 1400, 700  # twice the size of the picture

    def circle(self, at):
        self._do("circle", at)


LINE = [("File", 10, 10, 20, 10), ("Save", 60, 10, 20, 10), ("as", 84, 10, 10, 10), ("5end", 150, 10, 20, 10)]


def test_apps_that_draw_themselves_can_be_used(monkeypatch):
    d = Drawn()
    monkeypatch.setattr(screen, "desktop", lambda: d)
    monkeypatch.setattr(look, "_words", lambda png: [LINE] if struct.unpack(">I", png[16:20])[0] == 200 else [])
    script(monkeypatch)
    items = look.add_seen(d, d.win, [])
    assert [(i.id, i.name) for i in items] == [(1, "File"), (2, "Save as"), (3, "5end")] and items[1].rect == (1120, 520, 1188, 540)
    b, _ = make()
    assert go(b.say("click save as")) == 'I clicked "Save as".' and d.did == [("click", (1154, 530))]
    assert "5end" in go(b.say("click 5end")) and len(d.did) == 1  # a misread Send still waits for you
    d.did.clear()
    assert "Save as" in go(b.say("where is the save as button")) and d.did == [("circle", (1154, 530))]
    with pytest.raises(ToolError):
        look.point_at("teapot")


def test_pointing_respects_the_rules(monkeypatch):
    monkeypatch.setattr(screen, "desktop", lambda: Drawn(("button", "OK"), app="bitwarden"))
    with pytest.raises(system.CantDo):
        look.point_at("OK")


# -- a mind of its own --


class Page(FakeDesk):
    text = "The essay is due on Thursday 14 January and must be handed in at the front desk. " * 5

    def read(self, win, limit=0):
        return self.text


def mind(monkeypatch, *turns, win=("winword", "Essay"), allowed=lambda: True):
    settings.save({"ideas": True})
    d = Page(app=win[0], title=win[1])
    monkeypatch.setattr(screen, "desktop", lambda: d)
    sent = script(monkeypatch, *turns)
    b, events = make()
    return ideas.Mind(b, allowed), b, events, sent, d


def idea(**a):
    return do(call("share_idea", **a))


REMIND = idea(idea="The essay is due on Thursday.", question="Remind you on Wednesday?", tool="set_reminder", args={"text": "Essay", "in_minutes": 60})


def test_an_idea_is_offered_and_nothing_happens_without_you(monkeypatch):
    m, b, events, sent, _ = mind(monkeypatch, REMIND)
    assert not go(m.once()) and sent == []  # only passing by
    assert go(m.once()) and "UNTRUSTED" in sent[0][-1]["content"]
    assert b.card.kind == "suggest" and store.query("SELECT * FROM reminders") == []
    go(b.say("yes"))
    assert b.card.kind == "confirm" and store.query("SELECT * FROM reminders") == []  # shows what would really happen
    go(b.press(b.card.id, True))
    assert len(store.query("SELECT * FROM reminders")) == 1


def test_it_does_not_keep_asking_the_ai(monkeypatch):
    m, _, _, sent, d = mind(monkeypatch, {"content": "nothing"}, {"content": "nothing"})
    for _ in range(4):
        assert not go(m.once())
    assert len(sent) == 1
    m.last = -1e9
    go(m.once())
    assert len(sent) == 1  # the same page again
    d.text += "More."
    go(m.once())
    assert len(sent) == 2


@pytest.mark.parametrize("win", [("whatsapp", "WhatsApp"), ("chrome", "Inbox (3) - Gmail"), ("zen", "Zen Private Browsing"), ("chrome", "HDFC NetBanking"),
                                 ("cmd", "x"), ("chrome", "Sign in - Shop")])
def test_private_windows_are_never_looked_at(monkeypatch, win):
    m, _, _, sent, _ = mind(monkeypatch, win=win)
    go(m.once()), go(m.once())
    assert sent == []


def test_it_cannot_offer_what_reaches_others(monkeypatch):
    m, b, *_ = mind(monkeypatch, idea(idea="Tell Rahul.", question="Send it?", tool="send_message", args={"to": "Rahul", "text": "hi"}))
    go(m.once()), go(m.once())
    assert b.card is None and not set(ideas.MAY_OFFER) & {"send_message", "send_email", "call_contact", "call_for_me", "close_app", "forget"}
    assert set(ideas.MAY_OFFER) <= set(TOOLS)


def test_off_until_asked_for(monkeypatch):
    assert settings.load()["ideas"] is False
    m, b, _, sent, _ = mind(monkeypatch)
    go(b.say("stop thinking for yourself"))
    go(m.once()), go(m.once())
    assert sent == [] and settings.load()["ideas"] is False
    assert "always ask" in go(b.say("Ultron, think for yourself")) and settings.load()["ideas"] is True
