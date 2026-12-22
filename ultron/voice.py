"""Ears and mouth, all on this computer: no audio ever leaves it.

  Microphone -> Ears: wake word -> one request -> text -> brain
  brain      -> Mouth: sentence by sentence, stops the moment you interrupt

`Ears` never touches the microphone itself. It is fed 80 ms blocks, so tests can feed
it recordings and exercise exactly what runs on your desk.
"""

from __future__ import annotations

import asyncio
import collections
import difflib
import logging
import os
import queue
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from ultron import config, models, settings

log = logging.getLogger(__name__)
RATE = 16000
BLOCK = 1280  # 80 ms
SEC = RATE / BLOCK  # blocks per second
FOLLOW_UP = 7.0  # after an answer, this long without needing the wake word
PRE_ROLL = 1.3  # seconds kept from before the wake word fired
SAME = 0.38  # voices less alike than this are never the same person
SURE_SECONDS = 1.0  # shorter speech can't be told apart reliably

# Ways the small wake model may hear "Ultron", as its word pieces. It is tuned to be
# eager; the bigger speech model then decides whether you really said it.
_NAMES = ["▁ UL T RO N", "▁A L T RO N", "▁ UL T RA N", "▁ UL T RA ▁ON", "▁O L T RO N", "▁ALL ▁T RO N",
          "▁ UL T RI N", "▁ UL T RU N", "▁E L T RO N"]
KEYWORDS = "\n".join([*(f"{n} :2.5 #0.1 @ULTRON" for n in _NAMES), "▁ST O P :1.5 #0.25 @STOP"])

LINES = [
    "Ultron, what's on my calendar for tomorrow morning?",
    "Ultron, send my friend a message and say I'm on my way.",
    "Ultron, set a timer for ten minutes and play some music.",
]


def split_wake(text: str, need: float = 0.72) -> tuple[bool, str]:
    """('Hey Ultron, play music') -> (True, 'play music'). Forgives near misses like 'Altron'
    or 'Old Tron', but only where someone is being called: at the start of what was said, or
    of a later sentence. A bare 'ultra' counts as the very first word only. `need` is how
    close the match must be; the wake model agreeing is a reason to ask for less."""
    words = [(m.start(), m.end(), re.sub(r"\W", "", m[0]).lower()) for m in re.finditer(r"\S+", text)]
    starts = [0, *(i + 1 for i, w in enumerate(words[:-1]) if text[w[1] - 1] in ".!?")]
    best, end = 0.0, 0
    for i in sorted({s + k for s in starts for k in range(3) if s + k < len(words)}):
        for n in (1, 2):
            part = words[i:i + n]
            name = "".join(w[2] for w in part)
            if len(part) == n and len(name) <= 9 and not (name == "ultra" and i > 0):  # not "ultrasound"
                score = difflib.SequenceMatcher(None, name, "ultron").ratio()
                if score > best:
                    best, end = score, part[-1][1]
    return (True, text[end:].strip(" ,.!?")) if best >= need else (False, text.strip())


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if re.search(r"\w", s)]


class Gain:
    """Turns a quiet microphone up, so the models hear every microphone at a similar level."""

    def __init__(self) -> None:
        self.peak = 0.02

    def __call__(self, block: np.ndarray) -> np.ndarray:
        rms = float(np.sqrt(np.mean(block * block)))
        self.peak = max(rms, self.peak * 0.995, 0.003)  # forgets a loud moment over ~20 s
        return np.clip(block * min(0.07 / self.peak, 20), -1, 1)


class Engine:
    """The four listening models."""

    def __init__(self) -> None:
        import sherpa_onnx as so

        k, w = models.kws(), models.stt()
        kw_file = models.folder() / "keywords.txt"
        kw_file.write_text(KEYWORDS, encoding="utf-8")
        p = "epoch-12-avg-2-chunk-16-left-64"
        self.kws = so.KeywordSpotter(
            tokens=str(k / "tokens.txt"), encoder=str(k / f"encoder-{p}.int8.onnx"), decoder=str(k / f"decoder-{p}.onnx"),
            joiner=str(k / f"joiner-{p}.int8.onnx"), keywords_file=str(kw_file), num_threads=1)
        self.stt = so.OfflineRecognizer.from_whisper(
            encoder=str(w / "base.en-encoder.int8.onnx"), decoder=str(w / "base.en-decoder.int8.onnx"),
            tokens=str(w / "base.en-tokens.txt"), num_threads=max(2, min(4, (os.cpu_count() or 4) // 2)))
        self.speaker = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
            model=str(models.folder() / "wespeaker_en_voxceleb_resnet34_LM.onnx"), num_threads=1))
        self._one = threading.Lock()  # a phone call and the room can both need this at once
        self._vad = self._make_vad()
        self.stream = self.kws.create_stream()

    @staticmethod
    def _make_vad() -> Any:
        import sherpa_onnx as so

        vad = so.VadModelConfig()
        vad.silero_vad.model = str(models.folder() / "silero_vad.onnx")
        vad.silero_vad.min_silence_duration = 0.1
        vad.silero_vad.min_speech_duration = 0.1
        vad.sample_rate = RATE
        return so.VoiceActivityDetector(vad, buffer_size_in_seconds=60)

    def new_vad(self) -> Callable[[np.ndarray], bool]:
        """A separate "is someone talking" check, for the other end of a phone call."""
        vad = self._make_vad()
        return lambda block: self._speech(vad, block)

    def keyword(self, block: np.ndarray) -> str:
        self.stream.accept_waveform(RATE, block)
        found = ""
        while self.kws.is_ready(self.stream):
            self.kws.decode_stream(self.stream)
            if hit := self.kws.get_result(self.stream):
                found = hit
                self.kws.reset_stream(self.stream)
        return found

    def is_speech(self, block: np.ndarray) -> bool:
        return self._speech(self._vad, block)

    @staticmethod
    def _speech(vad: Any, block: np.ndarray) -> bool:
        vad.accept_waveform(block)
        while not vad.empty():  # only the live answer is needed, not its recordings
            vad.pop()
        return vad.is_speech_detected()

    def text(self, audio: np.ndarray) -> str:
        with self._one:
            s = self.stt.create_stream()
            s.accept_waveform(RATE, audio)
            self.stt.decode_stream(s)
            return s.result.text.strip()

    def voiceprint(self, audio: np.ndarray) -> np.ndarray:
        s = self.speaker.create_stream()
        s.accept_waveform(RATE, audio)
        s.input_finished()
        v = np.array(self.speaker.compute(s), dtype=np.float32)
        return v / (np.linalg.norm(v) + 1e-9)


class Owner:
    """Voice ID: one small file of numbers describing how you sound."""

    def __init__(self) -> None:
        self.file = config.HOME / "voice.npz"
        self.print: np.ndarray | None = None
        self.limit = SAME
        if self.file.exists():
            with np.load(self.file) as saved:
                self.print, self.limit = saved["print"], float(saved["limit"])

    @property
    def known(self) -> bool:
        return self.print is not None

    def match(self, other: np.ndarray) -> float:
        return float(other @ self.print) if self.print is not None else 1.0

    def learn(self, prints: list[np.ndarray]) -> None:
        """How strict to be depends on how much your own voice varies between lines."""
        def mean(vs: list[np.ndarray]) -> np.ndarray:
            v = np.mean(vs, axis=0)
            return v / np.linalg.norm(v)

        own = np.mean([p @ mean(prints[:i] + prints[i + 1:]) for i, p in enumerate(prints)])
        self.print = mean(prints)
        self.limit = float(np.clip(own - 0.25, SAME, 0.5))
        np.savez(self.file, print=self.print, limit=self.limit)

    def forget(self) -> None:
        self.print, self.limit = None, SAME
        self.file.unlink(missing_ok=True)


class Ears:
    """Turns blocks of sound into requests.

    say(text, owner): owner is True when the voice matched, False when it was too short to
    tell, None when Voice ID is off. Voices that don't match never get that far.
    """

    def __init__(self, engine: Engine, owner: Owner, say: Callable[[str, bool | None], None],
                 emit: Callable[..., None], mouth: Any):
        self.e, self.owner, self.say, self.emit, self.mouth = engine, owner, say, emit, mouth
        self.gain = Gain()
        self.recent: collections.deque = collections.deque(maxlen=int(PRE_ROLL * SEC))
        self.speech: collections.deque = collections.deque(maxlen=int(PRE_ROLL * SEC))
        self.take: list[np.ndarray] | None = None  # the request being recorded
        self.voiced: list[bool] = []
        self.near: list[bool] = []
        self.need_name = True
        self.follow_until = 0.0  # in blocks heard, not clock time, so slow computers don't lose it
        self.n = 0
        self.was_speaking = False
        self.quiet_until = 0.0
        self.next_look = 0.0
        self.lessons: list[np.ndarray] | None = None  # voiceprints while learning a voice

    def feed(self, raw: np.ndarray) -> None:
        self.n += 1
        block = self.gain(raw)
        talking = self.e.is_speech(block)
        if self.mouth.speaking:
            self.was_speaking = True
            self._interrupted(block, talking)
            return
        if self.was_speaking:  # let the room's echo die down, then listen for a follow-up
            self.was_speaking = False
            self.recent.clear()
            self.speech.clear()
            self.follow_until = self.n + FOLLOW_UP * SEC
            self.quiet_until = self.n + 0.3 * SEC
        if self.n < self.quiet_until:
            return
        self.recent.append(block)
        self.speech.append(talking)
        if self.take is not None:
            self._record(block, talking)
            return
        hit = self.e.keyword(block)
        if self.lessons is not None:
            if talking:
                self._begin(need_name=False)
        elif hit == "ULTRON":
            self._begin(need_name=True)
        elif talking:
            follow_up = self.n < self.follow_until
            self._begin(need_name=not follow_up, shown=follow_up)

    def _interrupted(self, block: np.ndarray, talking: bool) -> None:
        """Ultron is talking, and its own voice is in the microphone. Three things cut in:
        its name, "stop", or (with Voice ID) you simply talking over it."""
        self.recent.append(block)
        self.speech.append(talking)
        if self.lessons is not None:
            return
        hit = self.e.keyword(block)
        now = self.mouth.saying.lower()
        if not hit and not self.owner.known:
            hit = self._named_over_speech()
        if hit and hit.lower() not in now:
            log.info("Interrupted by %r", hit)
            self.mouth.cut()
            self.was_speaking = False
            if hit == "ULTRON":
                self._begin(need_name=True)
            return
        if self.owner.known and self.n % 5 == 0 and len(self.recent) == self.recent.maxlen and sum(self.speech) > SEC:
            if self.owner.match(self.e.voiceprint(np.concatenate(self.recent))) >= self.owner.limit:
                log.info("Interrupted by the owner talking")
                self.mouth.cut()
                self.was_speaking = False
                self._begin(need_name=False)

    def _named_over_speech(self) -> str:
        """The wake model struggles while Ultron's own voice is in the room; the bigger one
        doesn't. It rests twice as long as it works, so a slow computer keeps up."""
        if time.monotonic() < self.next_look or len(self.recent) < self.recent.maxlen or not any(self.speech):
            return ""
        began = time.monotonic()
        words = re.findall(r"[a-z]+", self.e.text(np.concatenate(self.recent)).lower())
        self.next_look = time.monotonic() + 2 * (time.monotonic() - began)
        if any(difflib.SequenceMatcher(None, w, "ultron").ratio() >= 0.8 and len(w) <= 8 for w in words):
            return "ULTRON"
        return "STOP" if "stop" in words else ""

    def _begin(self, need_name: bool, shown: bool = True) -> None:
        """Start recording. Not `shown`: someone is talking, maybe not to us, so the island
        stays closed. The wake model may still open it, and _finish has the last word."""
        self.take, self.voiced = list(self.recent), list(self.speech)
        self.near = list(self.voiced)  # like voiced, but only the main voice
        self.need_name, self.shown = need_name, shown
        self.started = len(self.take) if shown else 0
        self.follow_until = 0
        self.jumped = self.peeked = False
        if shown:
            self.emit(type="state", state="listening")

    def _keep_last(self, n: int) -> None:
        self.take, self.voiced, self.near = self.take[-n:], self.voiced[-n:], self.near[-n:]

    def _record(self, block: np.ndarray, talking: bool) -> None:
        self.voiced.append(talking)
        # A TV or other people never fall silent, so "finished talking" means the main
        # voice stopped: anything far quieter than it is background.
        loud = float(np.sqrt(np.mean(block * block)))
        levels = [float(np.sqrt(np.mean(b * b))) for b in self.take[-int(6 * SEC):]]
        if not self.shown and len(self.take) > SEC and loud > 2.5 * np.median(levels) and talking and not self.jumped:
            keep = int(PRE_ROLL * SEC)  # someone close spoke up over the background: start there
            self._keep_last(keep)
            self.jumped = True
        if levels and loud < 0.35 * np.percentile(levels, 90):
            talking = False
        self.take.append(block)
        self.near.append(talking)
        if not self.shown:
            if self.e.keyword(block) == "ULTRON":
                if len(self.take) > 4 * SEC:  # deep into other talk: keep only the end of it
                    keep = int(PRE_ROLL * SEC)
                    self._keep_last(keep)
                self.shown, self.started = True, len(self.take)
                self.emit(type="state", state="listening")
        else:
            self.emit(type="level", value=round(min(1.0, float(np.sqrt(np.mean(block * block))) * 6), 2))
        after = self.near[self.started:]
        silent = next((i for i, v in enumerate(reversed(self.near)) if v), len(self.near))
        # Just the name and then a pause: wait longer for the request itself. A short one
        # ("open maps") looks the same by length, so read it once per pause to tell.
        spoke = not self.shown or not self.need_name or sum(after) > 0.8 * SEC
        if talking:
            self.peeked = False
        elif not spoke and silent > 0.8 * SEC and not self.peeked:
            self.peeked = True
            spoke = bool(split_wake(self.e.text(np.concatenate(self.take)), 0.5)[1])
        if silent > (0.8 if spoke else 3.5) * SEC or len(after) > (15 if self.shown else 8) * SEC:
            audio, voiced = np.concatenate(self.take), sum(self.voiced) / SEC
            self.take = None
            self.recent.clear()
            self.speech.clear()
            self._finish(audio, voiced)

    def _finish(self, audio: np.ndarray, voiced: float) -> None:
        if self.lessons is not None:
            self._lesson(audio, voiced)
            return
        shown = self.shown
        long = not shown and len(audio) > 6 * RATE
        text = self.e.text(audio[:4 * RATE] if long else audio)
        if not shown and not split_wake(text)[0]:
            return  # people talking to each other: not logged, not shown, forgotten
        if long:
            text = self.e.text(audio)
        named, request = split_wake(text, 0.5 if shown else 0.72)
        score = self.owner.match(self.e.voiceprint(audio)) if self.owner.known else None
        log.info("Heard %r (named: %s, voice match: %s, %.1f s)", text, named, score and round(score, 2), voiced)
        if score is not None and score < self.owner.limit and voiced >= SURE_SECONDS:
            log.info("Ignored: not the owner's voice")
        elif self.need_name and not named and (score is None or score < self.owner.limit):
            log.info("Ignored: that wasn't my name")
            self.emit(type="missed", text="Didn't catch that")
            return
        elif not re.search(r"\w", request) or re.fullmatch(r"[\[(].*[\])]", request):
            if self.need_name:  # only the name: stay open for the request
                self.follow_until = self.n + FOLLOW_UP * SEC
                self.emit(type="state", state="listening")
                return
        else:
            sure = None if score is None else score >= self.owner.limit and voiced >= SURE_SECONDS
            if not shown:
                self.emit(type="state", state="listening")
            self.say(request, sure)
            return
        self.emit(type="state", state="idle")

    # -- learning a voice -----------------------------------------------------

    def learn(self) -> None:
        self.lessons, self.take = [], None
        self._next_line("Read this out loud so I know your voice.")

    def cancel_learning(self) -> None:
        if self.lessons is not None:
            self.lessons = self.take = None
            self.emit(type="enroll", step=0)

    def _next_line(self, intro: str) -> None:
        i = len(self.lessons)
        self.emit(type="enroll", step=i + 1, total=len(LINES), line=LINES[i], hint=intro)

    def _lesson(self, audio: np.ndarray, voiced: float) -> None:
        new = self.e.voiceprint(audio)
        self.emit(type="state", state="idle")
        if voiced < 1.5:
            self._next_line("That was a little short. Once more?")
        elif self.lessons and float(new @ self.lessons[0]) < SAME:
            self._next_line("That sounded different. Once more, just you?")
        else:
            self.lessons.append(new)
            if len(self.lessons) < len(LINES):
                self._next_line("Good. Now this one.")
                return
            self.owner.learn(self.lessons)
            self.lessons = None
            self.emit(type="enroll", step=0)
            self.emit(type="alert", title="Voice ID", text="Got it. I'll only answer you now.",
                      speech="Got it. I'll only answer you now.")


class Mouth:
    """Speaks sentence by sentence; stop() silences it within a tenth of a second."""

    def __init__(self, emit: Callable[..., None]):
        self.emit = emit
        self.q: queue.Queue = queue.Queue()
        self.turn = 0
        self.waiting = 0
        self.saying = ""
        self.more = False  # the brain is still writing: a pause now is not the end
        self.on_cut: Callable[[], None] = lambda: None
        self.tts: Any = None
        self._lock = threading.Lock()
        self._making = threading.Lock()

    @property
    def speaking(self) -> bool:
        return self.waiting > 0 or self.more

    def load(self) -> None:
        import sherpa_onnx as so

        d = models.tts()
        self.tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            vits=so.OfflineTtsVitsModelConfig(
                model=str(next(d.glob("*.onnx"))), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")),
            num_threads=2)))

    def say(self, text: str) -> None:
        with self._lock:
            for s in sentences(text):
                self.waiting += 1
                self.q.put((self.turn, s))

    def cut(self) -> None:
        """You interrupted: stop talking, and stop writing the rest of the answer too."""
        self.stop()
        self.on_cut()

    def stop(self) -> None:
        with self._lock:
            self.more = False
            if not self.waiting:
                return
            self.turn += 1  # everything queued before now is skipped
            self.waiting = 0
            self.saying = ""
        self.emit(type="state", state="idle")

    def sound(self, text: str, plain: bool = False) -> tuple[np.ndarray, int]:
        with self._making:
            audio = self.tts.generate(text, sid=0, speed=float(os.environ.get("ULTRON_SPEED", "1.0")))
        x = np.array(audio.samples, dtype=np.float32)
        return x if plain else effect(x, audio.sample_rate), audio.sample_rate  # plain on the phone: easier to follow

    def run(self) -> None:
        while True:
            turn, text = self.q.get()
            try:
                if turn == self.turn:
                    self.saying = text
                    self.emit(type="state", state="speaking")
                    self._play(*self.sound(text), turn)
            except Exception:
                log.exception("Couldn't speak")
            finally:  # whatever happens, never leave the ears closed
                with self._lock:
                    finished = turn == self.turn and self.waiting == 1
                    if turn == self.turn:
                        self.waiting -= 1
                    if finished:
                        self.saying = ""
                if finished and not self.more:
                    self.emit(type="state", state="idle")

    def _play(self, audio: np.ndarray, rate: int, turn: int) -> None:
        import sounddevice as sd

        step = rate // 20
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low") as out:
            for i in range(0, len(audio), step):
                if turn != self.turn:
                    out.abort()
                    return
                out.write(audio[i:i + step].reshape(-1, 1))


def effect(x: np.ndarray, rate: int) -> np.ndarray:
    """A light metallic edge. ULTRON_FX: 0 is a plain voice, 1 the default, 2 heavy."""
    k = float(os.environ.get("ULTRON_FX", "1"))
    if k <= 0 or not len(x):
        return x
    out = x.copy()
    for ms, amount in ((7, 0.28), (13, 0.18)):  # short echoes: a hollow, metal-body sound
        d = int(rate * ms / 1000)
        out[d:] += amount * k * x[:-d]
    buzz = x * np.sin(2 * np.pi * 55 * np.arange(len(x)) / rate, dtype=np.float32)
    out += 0.2 * k * buzz
    return (out / max(1.0, float(np.abs(out).max()) / 0.95)).astype(np.float32)


def pick_mic() -> int | None:
    """The chosen microphone (tray menu, else ULTRON_MIC), or the system's default."""
    want = (settings.load()["mic"] or os.environ.get("ULTRON_MIC", "")).lower()
    if want:
        for i, name in _mics():
            if want in name.lower():
                return i
        log.warning("No microphone matches %r; using the default", want)
    return None


def _mics() -> list[tuple[int, str]]:
    """Windows lists every microphone once per sound system: keep the default system's."""
    import sounddevice as sd

    try:
        api = sd.query_hostapis(sd.default.hostapi)["name"] if sd.default.hostapi >= 0 else None
        found = [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                 if d["max_input_channels"] > 0 and (api is None or sd.query_hostapis(d["hostapi"])["name"] == api)]
    except Exception:
        log.warning("Couldn't list the microphones", exc_info=True)
        return []
    return list({name: (i, name) for i, name in reversed(found)}.values())[::-1]


class Microphone:
    """Blocks of 16 kHz sound. Recording happens on its own thread, so a busy moment in
    the speech models can't make it drop what you are saying."""

    def __init__(self) -> None:
        import sounddevice as sd

        self.q: queue.Queue = queue.Queue(maxsize=int(30 * SEC))
        self.device = pick_mic()
        info = sd.query_devices(self.device, "input")
        self.name = info["name"]
        self.rest = np.zeros(0, np.float32)
        try:
            self.rate = RATE
            self.stream = self._open(sd)
        except Exception:  # some devices only record at their own rate
            self.rate = int(info["default_samplerate"])
            self.stream = self._open(sd)
        self.stream.start()

    def _open(self, sd: Any) -> Any:
        return sd.InputStream(samplerate=self.rate, device=self.device, channels=1, dtype="float32",
                              blocksize=int(self.rate * BLOCK / RATE), callback=self._heard)

    def _heard(self, data: np.ndarray, _frames: int, _time: Any, _status: Any) -> None:
        try:
            self.q.put_nowait(data[:, 0].copy())
        except queue.Full:
            pass

    def read(self) -> np.ndarray:
        while len(self.rest) < BLOCK:
            x = self.q.get(timeout=3)  # nothing for 3 s means the device is gone
            if self.rate != RATE:
                n = round(len(x) * RATE / self.rate)
                x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
            self.rest = np.concatenate([self.rest, x])
        block, self.rest = self.rest[:BLOCK], self.rest[BLOCK:]
        return block

    def close(self) -> None:
        self.stream.close(ignore_errors=True)


class Voice:
    """Joins the pieces to the rest of Ultron."""

    def __init__(self, hub: Any, brain: Any, loop: asyncio.AbstractEventLoop):
        self.hub, self.brain, self.loop = hub, brain, loop
        self.alive = True
        self.owner = Owner()
        self.engine: Engine | None = None
        self.mouth = Mouth(self._emit)
        self.orders: queue.Queue[str] = queue.Queue()
        self.listening = settings.load()["listening"]
        self.changed = threading.Event()  # microphone or mute changed: reopen it
        self.ready = False
        self.quiet = False  # you cut in: say nothing more of that answer
        self.mouth.on_cut = self._cut_in
        hub.listeners.append(self._on_event)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="voice").start()

    def stop(self) -> None:
        self.alive = False
        self.mouth.stop()

    def _emit(self, **event: Any) -> None:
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
        elif kind == "voice" and event["action"] != "hangup":
            self.orders.put(event["action"])
        if kind in ("partial", "reply", "alert") and self.ready:
            quiet = self.quiet and kind != "alert"
            if event.get("speech") and not quiet:
                self.mouth.say(event["speech"])
            self.mouth.more = kind == "partial" and not quiet
        if kind == "reply":
            self.quiet = False

    def _cut_in(self) -> None:
        self.quiet = True
        self.loop.call_soon_threadsafe(self.brain.interrupt)

    def apply(self, changes: dict[str, Any]) -> None:
        """Save settings and use them straight away."""
        before = settings.load()
        now = settings.save(changes)
        self.listening = now["listening"]
        if now["voice"] != before["voice"]:
            threading.Thread(target=self._new_voice, args=(before["voice"],), daemon=True).start()
        if now["mic"] != before["mic"] or now["listening"] != before["listening"]:
            self.changed.set()

    def _new_voice(self, before: str) -> None:
        try:
            models.ensure(self._progress)
            self.mouth.load()
            self._status("" if self.listening else "Microphone off")
            self.mouth.say(f"This is {models.voice_name().capitalize()}.")
        except Exception:
            log.exception("Couldn't change the voice")
            settings.save({"voice": before})
            self._status("Couldn't get that voice", problem=True)

    def _say(self, text: str, owner: bool | None) -> None:
        asyncio.run_coroutine_threadsafe(self.brain.say(text, owner), self.loop)

    def _progress(self, pct: int) -> None:
        if pct != getattr(self, "_shown", -1):
            self._shown = pct
            self._emit(type="voice_status", text=f"Getting my voice {pct}%", problem=False)

    def _run(self) -> None:
        try:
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
        while self.alive:
            self.changed.clear()
            if not self.listening:  # muted: the microphone is really closed, not just ignored
                self._status("Microphone off", problem=True)
                self.changed.wait()
                continue
            ears = Ears(engine, self.owner, self._say, self._emit, self.mouth)
            mic = None
            try:
                mic = Microphone()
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
            ears.feed(block)

    def _order(self, ears: Ears, action: str) -> None:
        if action == "learn":
            ears.learn()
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


def mic_test(seconds: int = 20) -> None:
    """`ultron --mic-test`: shows what the microphone hears and what the models make of it."""
    import sounddevice as sd

    print("Microphones (choose one with ULTRON_MIC=part of its name in ~/.ultron/.env):")
    for d in sd.query_devices():
        if d["max_input_channels"] > 0:
            print("  -", d["name"])
    print("Loading the speech models...")
    models.ensure()

    class Quiet:
        speaking, saying = False, ""

    def show(**e: Any) -> None:
        if e.get("state") == "listening":
            print("\n  >> Heard my name")

    logging.getLogger("ultron.voice").setLevel(logging.INFO)
    ears = Ears(Engine(), Owner(), lambda text, _o: print(f"\n  >> You said: {text}"), show, Quiet())
    mic = Microphone()
    print(f"Using: {mic.name} at {mic.rate} Hz\nSay 'Ultron, what time is it?' ({seconds} seconds)")
    loudest = 0.0
    for _ in range(int(seconds * SEC)):
        block = mic.read()
        rms = float(np.sqrt(np.mean(block * block)))
        loudest = max(loudest, rms)
        print(f"\r  level {'#' * min(40, int(rms * 400)):<40}", end="", flush=True)
        ears.feed(block)
    mic.close()
    print()
    if loudest < 1e-5:
        print("The microphone sent pure silence. On Windows check Settings > Privacy & security > Microphone,\n"
              "and that 'Let desktop apps access your microphone' is on.")
    elif loudest < 0.004:
        print("Very quiet. Turn the microphone's input volume up, or try another one with ULTRON_MIC.")
    else:
        print("The microphone level looks fine.")
