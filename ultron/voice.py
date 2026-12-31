"""Ears and mouth, joined to the rest of Ultron. All on this computer: no audio ever leaves it.

  Microphone -> Ears: wake word -> one request -> text -> brain
  brain      -> Mouth: sentence by sentence, stops the moment you interrupt

Hearing is in listening.py, talking in speaking.py, and knowing your voice in voiceid.py.
`Ears` never touches the microphone itself. It is fed 80 ms blocks, so tests can feed
it recordings and exercise exactly what runs on your desk.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import sys
import threading
import time
from typing import Any

import numpy as np

from ultron import config, dictate, llm, languages, models, settings, stopwatch
from ultron.listening import (  # noqa: F401
    AHEAD, BLOCK, FILLER, IN_A_ROW, RATE, SEC, Ears, Engine, Gain, Microphone, _mics, after_name, own_names, pick_mic, split_wake)
from ultron.speaking import Mouth, clauses, effect, sentences  # noqa: F401
from ultron.voiceid import LINES, SAME, Owner  # noqa: F401

log = logging.getLogger(__name__)
PLAYS = {"open_website", "media", "search_site", "play_tabs", "play_course"}  # may make the computer talk
CHOICES = ("voice", "language", "light", "quick")  # settings that need other models


class Voice:
    """Joins the pieces to the rest of Ultron."""

    def __init__(self, hub: Any, brain: Any, loop: asyncio.AbstractEventLoop):
        self.hub, self.brain, self.loop = hub, brain, loop
        self.alive = True
        self.talking_to = brain  # yours, or a guest's
        self.owner = Owner()
        self.engine: Engine | None = None
        self.ears: Ears | None = None
        self.mouth = Mouth(self._emit)
        self.orders: queue.Queue[str] = queue.Queue()
        self.listening = settings.load()["listening"]
        self.changed = threading.Event()  # microphone or mute changed: reopen it
        self.ready = False
        self.asleep = False  # it keeps quiet, and only listens for "Ultron, wake up"
        self.changing = threading.Lock()  # one change of voice at a time
        self.quiet = False  # you cut in: say nothing more of that answer
        self.mouth.on_cut = self._cut_in
        hub.listeners.append(self._on_event)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="voice").start()
        threading.Thread(target=dictate.run, args=(self,), daemon=True, name="dictation key").start()

    def stop(self) -> None:
        self.alive = False
        self.mouth.stop()

    def _emit(self, **event: Any) -> None:
        if event.get("state") == "listening":  # by the time you have asked, the line to the AI is open
            asyncio.run_coroutine_threadsafe(llm.warm_up(), self.loop)
        asyncio.run_coroutine_threadsafe(self.hub.emit(event), self.loop)

    def _status(self, text: str, problem: bool = False) -> None:
        (log.warning if problem else log.info)("%s", text or "Listening")
        self._emit(type="voice_status", text=text, problem=problem)

    def _on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "heard" or (kind == "voice" and event["action"] == "hush"):
            self.mouth.stop()
            self.quiet = False
        elif kind == "voice" and event["action"] in ("mute", "unmute"):
            self.apply({"listening": event["action"] == "unmute"})
        elif kind == "voice" and event["action"] in ("quick", "good"):
            self.apply({"quick": event["action"] == "quick"})
        elif kind == "voice" and event["action"] == "listen":
            self.sleep(False)  # you pressed the key
            self._listen_now()
        elif kind == "voice" and event["action"] in ("sleep", "wake"):
            self.sleep(event["action"] == "sleep")
        elif kind == "voice" and event["action"] != "hangup":
            self.orders.put(event["action"])
        if self.ears:  # it has asked you something, so it mustn't go deaf before you answer
            if kind in ("confirm", "suggest"):
                self.ears.asked = True
            elif kind in ("heard", "clear"):
                self.ears.asked = False
            elif kind == "reply" and str(event.get("text", "")).rstrip().endswith("?"):
                self.ears.asked = True
            if kind in ("heard", "reply"):
                self.ears.busy = kind == "heard"
        if kind == "tool" and event["name"] in PLAYS and self.ears:
            self.ears.nameless, self.ears.noisy = IN_A_ROW, True  # a video may start now: the next request needs the name, or your voice
        if kind in ("partial", "reply", "alert") and self.ready:
            quiet = self.quiet and kind != "alert"
            if event.get("speech") and not quiet:
                self.mouth.say(event["speech"])
            self.mouth.beat = time.monotonic()
            self.mouth.more = kind == "partial" and not quiet
            if kind == "reply" and event.get("text") and self.ears and (quiet or not event.get("speech")) and not self.mouth.speaking:
                self.ears.invite = True  # nothing is said out loud, but you can go on talking all the same
        if kind == "reply":
            self.quiet = False
            if stopwatch.slow_voice() and languages.code() == "en" and not (now := settings.load())["quick"] and not now["quick_told"] and not now["light"]:
                settings.save({"quick_told": True})  # said once, not every day
                self.loop.call_later(12, self._tell_slow)

    def _tell_slow(self) -> None:
        if not self.mouth.speaking and self.brain.idle:
            text = f"Making my voice takes about {stopwatch.slow_voice():.0f} seconds on this computer. If you say: use the fast voice, I answer sooner, with a simpler voice."
            self._emit(type="alert", title="I could be quicker", text=text, speech=text)
        else:
            settings.save({"quick_told": False})  # another time

    def sleep(self, on: bool) -> None:
        if on != self.asleep:
            self.asleep = on
            if self.ears:
                self.ears.sleep(on)
            self._emit(type="asleep", on=on)

    def _listen_now(self) -> None:
        if not self.ready:
            self._emit(type="missed", text="My voice isn't ready yet")
        elif not self.listening:
            self._emit(type="missed", text="The microphone is off")
        else:
            self.mouth.stop()
            self.orders.put("listen")

    def dictate(self, what: str) -> None:
        """The key went down (start), up (stop), or was part of a shortcut (cancel)."""
        if what == "start" and not (self.ready and self.listening):
            self._emit(type="missed", text="The microphone is off" if self.ready else "My voice isn't ready yet")
        elif self.ready:
            if what == "start":
                self.mouth.stop()
            self.orders.put(f"dictate {what}")

    def _cut_in(self) -> None:
        self.quiet = True
        self.loop.call_soon_threadsafe(self.talking_to.interrupt)

    def apply(self, changes: dict[str, Any]) -> None:
        """Save settings and use them straight away."""
        before = settings.load()
        now = settings.save(changes)
        self.listening = now["listening"]
        if any(now[k] != before[k] for k in CHOICES) and self.ready:
            threading.Thread(target=self._new_voice, args=({k: before[k] for k in CHOICES},), daemon=True).start()
        if now["mic"] != before["mic"] or now["listening"] != before["listening"]:
            self.changed.set()

    def _new_voice(self, before: dict[str, Any]) -> None:
        with self.changing:
            try:
                models.ensure(self._progress)
                self.engine.load_language()
                self.mouth.load()
                self._status("" if self.listening else "Microphone off")
                self.mouth.say(f"This is {models.voice_name().capitalize()}." if languages.code() == "en" else languages.now().name)
            except Exception:
                log.exception("Couldn't change the voice")
                settings.save(before)
                self._status("Couldn't get that voice", problem=True)

    def _say(self, text: str, owner: bool | None) -> None:
        who = self.ears.who if self.ears else ""
        if who and not self.brain.idle:  # you go first, and a question to you stays yours
            self._emit(type="state", state="idle")
            return
        brain = self.brain.for_guest(who) if who else self.brain
        if self.talking_to is not brain and self.talking_to is not self.brain:
            self.loop.call_soon_threadsafe(self.talking_to.interrupt)
        self.talking_to = brain
        asyncio.run_coroutine_threadsafe(brain.say(text, owner, spoken=True), self.loop)

    def _progress(self, pct: int) -> None:
        if pct != getattr(self, "_shown", -1):
            self._shown = pct
            self._emit(type="voice_status", text=f"Getting my voice {pct}%", problem=False)

    def _run(self) -> None:
        chosen = lambda: (models.voice_name(), languages.code(), models.light(), models.quick())  # noqa: E731
        try:
            loaded, waiting = None, models.use_stand_in()
            while loaded != chosen():  # another voice or language may be picked while this one downloads
                loaded = chosen()
                models.ensure(self._progress)
            self._status("Waking up")
            engine = Engine()
            self.mouth.load()
        except Exception:
            log.exception("Voice couldn't start")
            self._status("Voice couldn't start", problem=True)
            return
        threading.Thread(target=self.mouth.run, daemon=True, name="mouth").start()
        self.engine = engine
        self.ready = True
        threading.Thread(target=self.mouth.warm, daemon=True, name="voice-warm").start()
        if waiting:
            models.end_stand_in()
            now = settings.load()
            threading.Thread(target=self._new_voice, args=({k: now[k] for k in CHOICES},), daemon=True).start()
        elif loaded != chosen():
            threading.Thread(target=self._new_voice, args=({"voice": "", "language": "en", "light": False, "quick": False},), daemon=True).start()
        while self.alive:
            self.changed.clear()
            if not self.listening:  # muted: the microphone is really closed, not just ignored
                self._status("Microphone off", problem=True)
                self.changed.wait()
                continue
            self.ears = ears = Ears(engine, self.owner, self._say, self._emit, self.mouth)
            ears.asleep = self.asleep
            mic = None
            try:
                mic = Microphone()
                if self.owner.outdated:
                    self.owner.outdated = False
                    text = "I know voices better now, but I need to learn yours again. Until then I'll answer anyone. Say: learn my voice."
                    self._emit(type="alert", title="Voice ID", text=text, speech=text)
                log.info("Microphone: %s at %d Hz", mic.name, mic.rate)
                self._status("")
                self._listen(ears, mic)
            except Exception:
                log.exception("Microphone problem, trying again in 5 s")
                self._status("No microphone", problem=True)
                time.sleep(5)
                self._reset_audio()
            finally:
                if mic:
                    mic.close()

    def _listen(self, ears: Ears, mic: Microphone) -> None:
        silent, limit, alive = 0, int(8 * SEC), False
        while self.alive and not self.changed.is_set():
            block = mic.read()
            # A blocked or muted microphone gives perfect zeros from the start. (Zeros later
            # on are normal: many headsets cut the sound between words.)
            if not alive and float(np.abs(block).max()) > 1e-5:
                alive = True
                if silent >= limit:
                    self._status("")
            elif not alive:
                silent += 1
                if silent == limit:
                    self._status("Microphone is silent", problem=True)
            while not self.orders.empty():
                self._order(ears, self.orders.get())
            ears.feed(block, mic.ended)

    def _order(self, ears: Ears, action: str) -> None:
        if action == "dictate start":
            ears.dictate(dictate.Take(list(ears.recent)[-3:], ears.e.full, AHEAD, 1 / SEC))
            self._emit(type="state", state="listening")
            self._emit(type="dictating")
        elif action.startswith("dictate"):
            take = ears.dictate(None)
            if take and action == "dictate stop":
                self._emit(type="state", state="thinking")
                dictate.begin(take, self)
            elif take:
                self._emit(type="state", state="idle")
        elif action == "listen":
            ears.listen()
        elif action == "bell:learn":
            ears.bell.start()
        elif action == "bell:forget":
            ears.bell.forget()
        elif action.startswith("learn"):
            ears.learn(action.partition(":")[2])
        elif action.startswith("forget:"):
            ears.guests.forget(action.partition(":")[2])
        elif action == "cancel":
            ears.cancel_learning()
        elif action == "forget":
            self.owner.forget()

    def _reset_audio(self) -> None:
        """Notice microphones plugged in since we started."""
        if self.mouth.speaking:
            return
        import sounddevice as sd

        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            log.exception("Audio reset failed")


def mic_test(seconds: int = 25) -> None:
    """`ultron --mic-test`: checks every part of voice in order and says which one fails."""
    from importlib.metadata import version

    import httpx
    import sounddevice as sd

    facts, found = [], []

    def note(text: str) -> None:
        facts.append(text)
        print(text, flush=True)

    now = settings.load()
    note(f"System: {sys.platform}, Python {sys.version.split()[0]}, sherpa-onnx {version('sherpa-onnx')}")
    if not now["listening"]:
        found.append("Ultron is MUTED. Right-click its tray icon and tick Listen for \"Ultron\".")
    owner = Owner()
    note(f"Listening: {'on' if now['listening'] else 'OFF'}   Voice ID: {'on' if owner.known else 'off'}   Names learned: {', '.join(own_names()) or 'none'}")
    try:
        old = httpx.get(f"http://127.0.0.1:{config.PORT}/health", timeout=1).json()
        note(f"Ultron is running at the same time (process {old.get('pid')}). Quit it first for a clean test.")
    except Exception:
        pass
    names = [n for _, n in _mics()]
    note("Microphones: " + (", ".join(names) or "NONE"))
    if not names:
        print("\nRESULT: Windows has no microphone. Plug one in or turn it on in Settings > System > Sound.")
        return
    print("Loading the speech models. The first time this downloads about 700 MB...")
    shown = [-10]

    def progress(pct: int) -> None:
        if pct >= shown[0] + 10:
            shown[0] = pct
            print(f"  {pct}%", flush=True)

    models.ensure(progress)
    engine = Engine()

    try:
        mouth = Mouth(lambda **_: None)
        mouth.load()
        note(f"Speaker: {sd.query_devices(None, 'output')['name']}. You should hear a sentence now.")
        mouth._play(*mouth.sound("Hello. If you can hear this, my voice works."), mouth.turn)
        mouth._close()
    except Exception as exc:
        note(f"Speaker FAILED: {exc}")
        found.append("The speaker failed. Pick a working output in Settings > System > Sound.")

    said, woke, missed = [], [0], []

    def show(**e: Any) -> None:
        if e.get("state") == "listening":
            woke[0] += 1
            print("\n  >> Heard my name", flush=True)
        elif e["type"] == "missed":
            missed.append(e["text"])
            print(f"\n  >> {e['text']}", flush=True)

    class Quiet:
        speaking, saying = False, ""

    class Log(logging.Handler):
        def emit(self, r: logging.LogRecord) -> None:
            facts.append(r.getMessage())

    log.addHandler(Log())
    log.setLevel(logging.INFO)

    def got(text: str, _owner: bool | None) -> None:
        said.append(text)
        print(f"\n  >> You said: {text}", flush=True)

    ears = Ears(engine, owner, got, show, Quiet())
    try:
        mic = Microphone()
    except Exception as exc:
        print(f"\nRESULT: the microphone wouldn't open ({exc}). Close other apps using it, or pick another in the tray menu.")
        return
    note(f"Using microphone: {mic.name} at {mic.rate} Hz")
    print(f"\nSay \"Ultron, what time is it?\" two or three times ({seconds} seconds)")
    levels, speech, busy = [], 0, 0.0
    for _ in range(int(seconds * SEC)):
        block = mic.read()
        levels.append(float(np.sqrt(np.mean(block * block))))
        print(f"\r  level {'#' * min(40, int(levels[-1] * 400)):<40}", end="", flush=True)
        began = time.monotonic()
        ears.feed(block)
        busy += time.monotonic() - began
        speech += ears.speech[-1] if ears.speech else 0
    behind = mic.q.qsize() / SEC
    mic.close()
    print()
    note(f"Loudest {max(levels):.4f}, usual {float(np.median(levels)):.4f}, speech {speech / SEC:.1f} s, work {100 * busy / seconds:.0f}%, behind {behind:.1f} s")
    if max(levels) < 1e-5:
        found.append("The microphone sends pure silence. In Settings > Privacy & security > Microphone turn on "
                     "\"Let desktop apps access your microphone\", and check for a mute key on the laptop or headset.")
    elif not said and speech < 0.5 * SEC:
        found.append("There is sound but no speech in it. This may be the wrong microphone: choose another in the tray menu, or turn its volume up.")
    elif not said and "That didn't sound like you" in missed:
        found.append("Voice ID doesn't recognise you. Say \"forget my voice\" by typing it to Ultron, then \"learn my voice\" again.")
    elif not said and behind > 3:
        found.append("This computer can't keep up with the speech models. Close heavy apps and try again.")
    elif not said:
        found.append("It hears you talking but doesn't make out \"Ultron\". Say \"learn my voice\" by typing it to Ultron, or press Ctrl+Shift+U and just talk.")
    result = " ".join(found) or "Voice works. If Ultron still doesn't answer in the app, the problem is after hearing: check your AI key."
    facts.append(f"RESULT: {result}")
    file = config.HOME / "voice-check.txt"
    file.write_text("\n".join(facts), encoding="utf-8")
    print(f"\nRESULT: {result}\n(Saved to {file})")
