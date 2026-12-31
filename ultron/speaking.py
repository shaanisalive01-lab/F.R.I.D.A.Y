"""Ultron's mouth: turns its answers into sound, and stops at once when you cut in."""

from __future__ import annotations

import collections
import logging
import os
import queue
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from ultron import echo, languages, models, spoken, stopwatch
from ultron.listening import RATE
from ultron.spoken import sentences

log = logging.getLogger("ultron.voice")
LOUDNESS = 0.16  # of every sentence, where 1 is the loudest a speaker can do
BREATH = 0.18  # seconds of rest after a sentence, on top of the little the voice leaves itself


def clauses(sentence: str, longest: int = 160) -> list[str]:
    """A very long sentence in parts, so it starts sooner."""
    out = [""]
    for part in re.split(r"(?<=[,;:])\s+", sentence):
        if out[-1] and len(out[-1]) + len(part) > longest:
            out.append(part)
        else:
            out[-1] = f"{out[-1]} {part}".strip()
    return out


FIRST = 45  # letters: enough to start with, while the rest is being made


def opening(sentence: str) -> list[str]:
    """The first sentence of an answer. When it is long, its first few words go ahead, so you hear something sooner."""
    parts = clauses(sentence)
    if len(parts[0]) > 2 * FIRST and (m := re.match(rf".{{12,{FIRST + 25}}}?[,;:]\s+(?=.{{15,}})", parts[0])):
        parts[:1] = [m[0].strip(), parts[0][m.end():]]
    return parts


KEEP, KEEP_SHORT = 120, 60  # sentences, and their length: at most some 30 MB
OFTEN = ("Done.", "Okay.", "Got it.", "Closed.", "Side by side.", "On it.", "Anything else?", "Okay. Volume up.", "Sorry about that.", "What did you mean?")


class Mouth:
    """Speaks sentence by sentence; stop() silences it within a tenth of a second."""

    def __init__(self, emit: Callable[..., None]):
        self.emit = emit
        self.q: queue.Queue = queue.Queue()
        self.turn = 0
        self.waiting = 0
        self.saying = ""
        self.lately: collections.deque = collections.deque(maxlen=3)  # the last sentences, to know its own words by
        self.echo = echo.Echo()
        self.made: queue.Queue = queue.Queue(maxsize=1)  # the next sentence, ready before this one ends
        self.rate = 0
        self.out: Any = None  # the open speaker, while an answer lasts
        self.more = False  # the brain is still writing: a pause now is not the end
        self.on_cut: Callable[[], None] = lambda: None
        self.tts: Any = None
        self.person: int | None = None  # which of the natural voices
        self.human = 0  # which of the human ones
        self.for_calls: Any = None  # phone calls stay in English, whatever you speak with it
        self._lock = threading.Lock()
        self._making = threading.Lock()
        self.beat = 0.0  # when it last got anywhere
        self._made_before: collections.OrderedDict[tuple, tuple[np.ndarray, int]] = collections.OrderedDict()

    @property
    def speaking(self) -> bool:
        if not (self.waiting > 0 or self.more):
            return False
        if time.monotonic() - self.beat > 20:  # a stuck speaker must never leave it deaf
            log.warning("The speaker seems stuck, listening anyway")
            self.stop()
            return False
        return True

    def load(self) -> None:
        import sherpa_onnx as so

        def voice(d: Path) -> Any:
            if (d / "voice.bin").exists():
                return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                    supertonic=so.OfflineTtsSupertonicModelConfig(
                        **{k: str(d / f"{k}.int8.onnx") for k in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")},
                        tts_json=str(d / "tts.json"), unicode_indexer=str(d / "unicode_indexer.bin"), voice_style=str(d / "voice.bin")),
                    num_threads=max(2, min(4, (os.cpu_count() or 4) // 2)))))
            if (d / "voices.bin").exists():
                words = "lexicon-gb-en.txt" if models.VOICES[models.voice_name()][0].startswith("en_GB") else "lexicon-us-en.txt"
                return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                    kokoro=so.OfflineTtsKokoroModelConfig(
                        model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
                        lexicon=str(d / words), data_dir=str(d / "espeak-ng-data")),
                    num_threads=max(2, min(4, (os.cpu_count() or 4) // 2)))))
            return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                vits=so.OfflineTtsVitsModelConfig(
                    model=str(next(d.glob("*.onnx"))), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")),
                num_threads=2)))

        with self._making:  # never change it halfway through a sentence
            name = models.voice_name()
            self.tts, self.person, self.human = voice(models.tts()), models.NATURAL.get(name), models.HUMAN.get(name, 0)
        self.for_calls = voice(models.tts(models.CALL_VOICE)) if models.needs_call_voice() else None

    def say(self, text: str) -> None:
        self.beat = time.monotonic()
        stopwatch.mark("answered")
        with self._lock:
            whole = sentences(text)
            for s in (part for i, one in enumerate(whole) for part in (clauses(one) if i or self.waiting else opening(one))):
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
        """The sentence as sound. Short ones are kept while Ultron runs: making them is what takes longest on a slow laptop."""
        key = (text, plain, id(self.for_calls if plain and self.for_calls else self.tts), self.person, self.human, languages.code(), os.environ.get("ULTRON_SPEED"))
        with self._lock:
            if key in self._made_before:
                self._made_before.move_to_end(key)
                return self._made_before[key]
        out = self._sound(text, plain)
        if len(text) <= KEEP_SHORT:
            with self._lock:
                self._made_before[key] = out
                while len(self._made_before) > KEEP:
                    self._made_before.popitem(last=False)
        return out

    def warm(self) -> None:
        """Make what it says most often while nobody is waiting."""
        for text in OFTEN if languages.code() == "en" else ():
            while self.speaking:
                time.sleep(1)
            try:
                self.sound(text)
            except Exception:
                log.info("Couldn't prepare a sentence", exc_info=True)
                return

    def _sound(self, text: str, plain: bool = False) -> tuple[np.ndarray, int]:
        speed = float(os.environ.get("ULTRON_SPEED", "1.0"))
        if plain or languages.code() == "en":
            text = spoken.aloud(text)
        with self._making:
            natural = self.person is not None and not (plain and self.for_calls)
            if natural:
                import sherpa_onnx as so

                how = so.GenerationConfig()
                how.sid, how.speed, how.num_steps = self.person, speed, 8
                how.extra = {"lang": "en" if plain else languages.code()}  # phone calls stay in English
                audio = self.tts.generate(text, how)
            else:
                calls = plain and self.for_calls
                audio = (calls or self.tts).generate(text, sid=0 if calls else self.human, speed=speed)
        x = np.array(audio.samples, dtype=np.float32)
        x = x if plain else effect(x, audio.sample_rate)  # plain on the phone: easier to follow
        x = level(x, audio.sample_rate)
        if not plain and re.search(r"[.!?।]\W*$", text):  # people breathe between sentences
            x = np.concatenate([x, np.zeros(int(BREATH * audio.sample_rate), np.float32)])
        return x, audio.sample_rate

    def _make(self) -> None:
        while True:
            turn, text = self.q.get()
            made: Any = None
            try:
                if turn == self.turn:
                    self.beat = time.monotonic()
                    made = self.sound(text)
            except Exception as exc:
                made = exc
            self.made.put((turn, text, made))

    def run(self) -> None:
        threading.Thread(target=self._make, daemon=True, name="voice-maker").start()
        while True:
            try:
                turn, text, made = self.made.get(timeout=0.5 if self.out else None)
            except queue.Empty:  # the answer is over, or the brain is still thinking
                self._close()
                continue
            try:
                if turn == self.turn and made is not None:
                    if isinstance(made, Exception):
                        raise made
                    self.saying = text
                    self.lately.append(text)
                    self.emit(type="state", state="speaking")
                    stopwatch.mark("sound")
                    self._play(*made, turn)
            except Exception:
                log.exception("Couldn't speak")
                self._close(now=True)
                self.emit(type="voice_status", text="Can't use the speaker", problem=True)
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
        # Some sound is kept ready (latency), or a busy laptop makes it stutter. A stop throws that away, so it is still instant.
        import sounddevice as sd

        def ready() -> None:  # one stream for the whole answer: opening it again would shift the echo in time
            if not self.out or self.rate != rate:
                self._close()
                self.out, self.rate = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency=0.15), rate
                self.out.start()

        step, heard, failed = rate // 20, echo.to_16k(audio, rate), 0
        ready()
        for i in range(0, len(audio), step):
            if turn != self.turn:
                self._close(now=True)
                return
            piece = audio[i:i + step].reshape(-1, 1)
            self.echo.play(heard[i * RATE // rate:(i + step) * RATE // rate])
            try:
                self.out.write(piece)
            except sd.PortAudioError:  # a headset was switched off, for one: go on with what is there now
                failed += 1
                if failed > 2:
                    raise
                self._close(now=True)
                ready()
                self.out.write(piece)
            self.beat = time.monotonic()

    def _close(self, now: bool = False) -> None:
        out, self.out = self.out, None
        if out:
            if now:
                out.abort(ignore_errors=True)
                self.echo.cut()
            else:
                out.stop(ignore_errors=True)  # lets the last of it play
            out.close(ignore_errors=True)


def level(x: np.ndarray, rate: int) -> np.ndarray:
    """Every sentence equally loud. The voices make some of them, short ones above all, much softer than others."""
    step = rate // 20
    if len(x) < step:
        return x
    parts = np.sqrt(np.mean(x[:len(x) // step * step].reshape(-1, step) ** 2, axis=1))
    loud = float(np.sqrt(np.mean(parts[parts > 0.1 * parts.max()] ** 2))) if parts.max() > 0 else 0.0
    if loud < 1e-4:
        return x
    y = x * min(8.0, LOUDNESS / loud)
    return np.where(np.abs(y) > 0.7, np.sign(y) * (0.7 + 0.28 * np.tanh((np.abs(y) - 0.7) / 0.28)), y).astype(np.float32)  # round off the peaks


def effect(x: np.ndarray, rate: int) -> np.ndarray:
    """A metallic edge, only for who asks for it. ULTRON_FX: 0 is a plain voice, 1 a light edge, 2 heavy."""
    k = float(os.environ.get("ULTRON_FX", 0))
    if k <= 0 or not len(x):
        return x
    out = x.copy()
    for ms, amount in ((7, 0.28), (13, 0.18)):  # short echoes: a hollow, metal-body sound
        d = int(rate * ms / 1000)
        out[d:] += amount * k * x[:-d]
    buzz = x * np.sin(2 * np.pi * 55 * np.arange(len(x)) / rate, dtype=np.float32)
    out += 0.2 * k * buzz
    return (out / max(1.0, float(np.abs(out).max()) / 0.95)).astype(np.float32)
