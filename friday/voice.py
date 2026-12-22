"""Ears and mouth. Audio never leaves this computer.

Wake word: while someone is speaking, a tiny Whisper model checks the last moments
every WAKE_EVERY seconds instead of waiting for a pause, so the island can open while
you are still talking. A bigger Whisper model then writes down the request.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import re
import threading
import time
from typing import Any

import numpy as np

log = logging.getLogger(__name__)
RATE = 16000
BLOCK = 1280  # 80 ms
WAKE_EVERY = 0.4
WAKE_WINDOW = 1.6
FOLLOW_UP = 7.0  # seconds after an answer when no wake word is needed
# "Friday" is also a day, so the name only counts when someone is being addressed:
# after "hey", or at the start of a sentence and not followed by words that make it a date.
_NAME = r"(?:friday|fryday|fri day|f\.?r\.?i\.?d\.?a\.?y\b)"
_DATE = (
    r"(?!\s+(?:night|morning|afternoon|evening|the|is|was|will|works?|at|and|or|to|then|\d))"
    r"(?!['\u2019]s\b)"
)
WAKE = re.compile(
    rf"(?:\b(?:hey|hi|ok(?:ay)?),?\s+{_NAME}\b|(?:^|[.!?]\s)\W*{_NAME}\b{_DATE})[\s,.!?]*", re.I)


def split_wake(text: str) -> tuple[bool, str]:
    """('hey Friday, play music') -> (True, 'play music')"""
    m = WAKE.search(text)
    return (True, text[m.end():].strip()) if m else (False, text.strip())


class Level:
    """Loudness against the room's own noise."""

    def __init__(self) -> None:
        self.noise = 250.0

    def speech(self, block: np.ndarray) -> tuple[bool, float]:
        rms = float(np.sqrt(np.mean(block.astype(np.float32) ** 2)))
        loud = rms > max(self.noise * 2.5, 350)
        if not loud:
            self.noise = self.noise * 0.97 + rms * 0.03
        return loud, min(rms / 4000, 1.0)


class Voice:
    def __init__(self, hub: Any, brain: Any, loop: asyncio.AbstractEventLoop):
        self.hub, self.brain, self.loop = hub, brain, loop
        self.alive = True
        self.to_say: queue.Queue[str | None] = queue.Queue()
        self.speaking = False
        self.quiet_since = 0.0  # when Friday last finished talking
        hub.listeners.append(self._on_event)

    def start(self) -> None:
        threading.Thread(target=self._listen, daemon=True, name="ears").start()
        threading.Thread(target=self._speak, daemon=True, name="mouth").start()

    def stop(self) -> None:
        self.alive = False
        self.to_say.put(None)

    def _on_event(self, event: dict[str, Any]) -> None:
        if event.get("speech"):
            self.speaking = True  # close the ears before the first sound comes out
            self.to_say.put(event["speech"])

    def _emit(self, **event: Any) -> None:
        asyncio.run_coroutine_threadsafe(self.hub.emit(event), self.loop)

    # -- mouth ----------------------------------------------------------------

    def _speak(self) -> None:
        import pyttsx3

        while (text := self.to_say.get()) is not None:
            self._emit(type="state", state="speaking")
            try:
                engine = pyttsx3.init()  # a fresh engine: reused ones go silent on Windows
                engine.setProperty("rate", int(os.environ.get("FRIDAY_SPEECH_RATE", "180")))
                engine.say(text)
                engine.runAndWait()
                del engine
            except Exception:
                log.exception("Couldn't speak")
            if self.to_say.empty():
                self.quiet_since = time.time()
                self.speaking = False
                self._emit(type="state", state="idle")

    # -- ears -----------------------------------------------------------------

    def _listen(self) -> None:
        try:
            import sounddevice as sd
            from faster_whisper import WhisperModel

            tiny = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=2)
            full = WhisperModel(os.environ.get("FRIDAY_STT", "base.en"), device="cpu", compute_type="int8")
        except Exception:
            log.exception("Voice is off: the speech models or the microphone library didn't load")
            return

        def hear(model: Any, audio: np.ndarray, beam: int) -> str:
            segments, _ = model.transcribe(
                audio.astype(np.float32) / 32768, language="en", beam_size=beam, hotwords="Friday")
            return " ".join(s.text for s in segments).strip()

        while self.alive:
            try:
                with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK) as mic:
                    log.info("Listening for 'Friday'")
                    self.loop_audio(lambda: mic.read(BLOCK)[0][:, 0], lambda a: hear(tiny, a, 1), lambda a: hear(full, a, 5))
            except Exception:
                log.exception("Microphone problem, trying again in 5 s")
                time.sleep(5)

    def loop_audio(self, read: Any, wake_text: Any, full_text: Any) -> None:
        """Wait for the wake word (or a follow-up), then take one request. Repeats."""
        level = Level()
        recent: list[np.ndarray] = []
        last_check = 0
        blocks = 0
        keep = int(WAKE_WINDOW * RATE / BLOCK)
        step = max(1, int(WAKE_EVERY * RATE / BLOCK))
        while self.alive:
            block = read()
            if self.speaking:  # don't answer ourselves
                recent.clear()
                continue
            blocks += 1
            loud, _ = level.speech(block)
            recent = [*recent, block][-keep:]
            if loud and time.time() - self.quiet_since < FOLLOW_UP:
                self._take(read, level, recent, full_text, follow_up=True)
                recent = []
            elif (loud or blocks - last_check < 2 * step) and blocks - last_check >= step:
                last_check = blocks
                if split_wake(wake_text(np.concatenate(recent)))[0]:
                    self._take(read, level, recent, full_text, follow_up=False)
                    recent = []

    def _take(self, read: Any, level: Level, frames: list[np.ndarray], full_text: Any, follow_up: bool) -> None:
        self._emit(type="state", state="listening")
        frames, silence, said_more = list(frames), 0, follow_up
        for i in range(int(20 * RATE / BLOCK)):  # 20 s at most
            block = read()
            frames.append(block)
            loud, amount = level.speech(block)
            self._emit(type="level", value=round(amount, 2))
            silence = 0 if loud else silence + 1
            said_more = said_more or (loud and i > 3)
            if silence > (12 if said_more else 40):  # 1 s after speech, 3 s if only the wake word
                break
        text = full_text(np.concatenate(frames))
        woke, rest = split_wake(text)
        # The better model has the last word: "see you Friday" may have fooled the tiny one.
        request = rest if woke else text.strip() if follow_up else ""
        if not re.search(r"\w", request):
            self._emit(type="state", state="idle")
            self.quiet_since = 0.0
            return
        self.quiet_since = 0.0
        asyncio.run_coroutine_threadsafe(self.brain.say(request), self.loop)
