"""Ears and mouth, all on this computer: no audio ever leaves it.

  Microphone -> Ears: wake word -> one request -> text -> brain
  brain      -> Mouth: sentence by sentence, stops the moment you interrupt

`Ears` never touches the microphone itself. It is fed 80 ms blocks, so tests can feed
it recordings and exercise exactly what runs on your desk.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import difflib
import json
import logging
import os
import queue
import re
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from ultron import config, echo, instant, languages, models, settings

log = logging.getLogger(__name__)
RATE = 16000
BLOCK = 1280  # 80 ms
SEC = RATE / BLOCK  # blocks per second
FOLLOW_UP = 7.0  # after an answer, this long without needing the wake word
PRE_ROLL = 1.3  # seconds kept from before the wake word fired
# How alike two voices must be. Chosen on 39 real people and tried on 38 others (LibriSpeech, with the echo and
# noise of a desk added): you are turned away 6 times in 100, a stranger gets in 3 times in 1000.
SAME = 0.44
LONGER = 2.5  # after this many seconds of speech your voice is clearer, so more is asked of it
MORE = 0.06  # this much
# Words that cut in on their own; anything else needs at least two that aren't Ultron's.
CUT_IN = {"stop", "wait", "no", "hey", "quiet", "enough", "hold", "sorry", "actually", "okay", "pause", "listen", "excuse"}
UNLIKE = 0.45  # what is left of the echo is more alike than this; see Echo.likeness
GAP = (0.45, 0.95)  # seconds after Ultron goes silent: its last sounds have arrived by then, even over Bluetooth
SCRAPS = {"no", "hey", "okay"}  # but a scrap of echo often sounds like these, so they need a second look
FILLER = {"mm", "mhm", "hmm", "uh", "um", "ah", "oh", "yeah", "the", "a", "and", "of", "to", "in", "it", "is", "i", "with"}
SURE_SECONDS = 1.0  # shorter speech can't be told apart reliably

# Ways the small wake model may hear "Ultron", as its word pieces. It is tuned to be
# eager; the bigger speech model then decides whether you really said it.
_NAMES = ["▁ UL T RO N", "▁A L T RO N", "▁ UL T RA N", "▁ UL T RA ▁ON", "▁O L T RO N", "▁ALL ▁T RO N",
          "▁ UL T RI N", "▁ UL T RU N", "▁E L T RO N"]
KEYWORDS = "\n".join([*(f"{n} :2.5 #0.1 @ULTRON" for n in _NAMES), "▁ST O P :1.5 #0.25 @STOP"])

ULTRA_WORDS = {"sound", "sounds", "violet", "clear", "wide", "thin", "light", "high", "low", "marathon", "hd", "pro"}

LINES = [
    "Ultron, what's on my calendar for tomorrow morning?",
    "Ultron, send my friend a message and say I'm on my way.",
    "Ultron, set a timer for ten minutes and play some music.",
    "Ultron, what do my notes say about the project we started?",
    "Ultron, open the browser and find a good place for dinner tonight.",
]


def own_names() -> set[str]:
    """How the speech model writes "Ultron" when you say it, picked up while learning your voice."""
    try:
        return {languages.sound(n) for n in json.loads((config.HOME / "names.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return set()


def after_name(full: str, tail: str) -> str:
    """The wake model heard the name, but the text spells it as something else. `tail` is what
    was said from about then on: keep the part of the full text that it confirms."""
    a, b = full.split(), tail.split()
    m = difflib.SequenceMatcher(None, [w.lower().strip(",.?!") for w in a], [w.lower().strip(",.?!") for w in b], autojunk=False)
    first = next((x for x in m.get_matching_blocks() if x.size), None)
    rest = " ".join(a[first.a:]).strip(" ,.!?") if first else ""
    if first and first.a == 0 and not (instant.match(rest) or instant.lookup(rest)):
        return ""  # no word stands where the name should be: more likely a false alarm
    return rest


def split_wake(text: str, need: float = 0.72) -> tuple[bool, str]:
    """('Hey Ultron, play music') -> (True, 'play music'). Forgives near misses like 'Altron'
    or 'Old Tron', but only where someone is being called: at the start of what was said, or
    of a later sentence. A bare 'ultra' counts as the very first word only. `need` is how
    close the match must be; the wake model agreeing is a reason to ask for less."""
    words = [(m.start(), m.end(), languages.sound(m[0])) for m in re.finditer(r"\S+", text)]
    starts = [0, *(i + 1 for i, w in enumerate(words[:-1]) if text[w[1] - 1] in ".!?।")]
    best, end, mine = 0.0, 0, own_names()
    for i in sorted({s + k for s in starts for k in range(3) if s + k < len(words)}):
        for n in (1, 2):
            part = words[i:i + n]
            name = "".join(w[2] for w in part)
            if len(part) == n and len(name) <= 9 and not (name == "ultra" and (i > 0 or words[1:] and words[1][2] in ULTRA_WORDS)):
                score = 1.0 if i in starts and name in mine else difflib.SequenceMatcher(None, name, "ultron").ratio()
                if score > best:
                    best, end = score, part[-1][1]
    rest = text[end:].strip(" ,.!?।")
    # A poor match still counts when a plain command follows: "Aldrin, set a timer for 10 minutes".
    if best >= need or (best >= 0.5 and rest and (instant.match(rest) or instant.lookup(rest))):
        return True, rest
    return False, text.strip()


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+|\n+", text.strip()) if re.search(r"\w", s)]


def clauses(sentence: str, longest: int = 160) -> list[str]:
    """A very long sentence in parts, so it starts sooner."""
    out = [""]
    for part in re.split(r"(?<=[,;:])\s+", sentence):
        if out[-1] and len(out[-1]) + len(part) > longest:
            out.append(part)
        else:
            out[-1] = f"{out[-1]} {part}".strip()
    return out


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

    loaded: Path | None = None

    def __init__(self) -> None:
        import sherpa_onnx as so

        k = models.kws()
        kw_file = models.folder() / "keywords.txt"
        kw_file.write_text(KEYWORDS, encoding="utf-8")
        p = "epoch-12-avg-2-chunk-16-left-64"
        self.kws = so.KeywordSpotter(
            tokens=str(k / "tokens.txt"), encoder=str(k / f"encoder-{p}.int8.onnx"), decoder=str(k / f"decoder-{p}.onnx"),
            joiner=str(k / f"joiner-{p}.int8.onnx"), keywords_file=str(kw_file), num_threads=1)
        self.speaker = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
            model=str(models.folder() / models.SPEAKER), num_threads=1))
        self._one = threading.Lock()  # a phone call and the room can both need this at once
        self.big: Any = None
        self.load_language()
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
            pad = np.zeros(RATE // 4, np.float32)  # it misses words that touch the very start or end
            s.accept_waveform(RATE, np.concatenate([pad, audio, pad]))
            self.stt.decode_stream(s)
            return s.result.text.strip()

    def load_language(self) -> None:
        """The speech model, and a second, larger one for languages the usual one doesn't know."""
        import sherpa_onnx as so

        w = models.stt()
        if self.loaded != w:
            if models.small():
                new = so.OfflineRecognizer.from_nemo_ctc(model=str(w / "model.int8.onnx"), tokens=str(w / "tokens.txt"), num_threads=2)
            else:
                new = so.OfflineRecognizer.from_transducer(
                    encoder=str(w / "encoder.int8.onnx"), decoder=str(w / "decoder.int8.onnx"), joiner=str(w / "joiner.int8.onnx"),
                    tokens=str(w / "tokens.txt"), model_type="nemo_transducer", num_threads=max(2, min(4, (os.cpu_count() or 4) // 2)))
            with self._one:
                self.stt, self.loaded = new, w
        if not languages.now().whisper:
            self.big = None
            return
        d = models.whisper()
        # This version of the library drops letters that are split over two word pieces, which
        # is most of Hindi. Written as hexadecimal every piece is whole; `full` puts them back.
        plain = d / "tokens-hex.txt"
        if not plain.exists():
            self._spell_out(d / "turbo-tokens.txt", plain)
        self.big = so.OfflineRecognizer.from_whisper(
            encoder=str(d / "turbo-encoder.int8.onnx"), decoder=str(d / "turbo-decoder.int8.onnx"), tokens=str(plain),
            num_threads=max(2, min(4, (os.cpu_count() or 4) // 2)), language=languages.code(), task="transcribe")

    @staticmethod
    def _spell_out(source: Path, target: Path) -> None:
        pieces = [line.rsplit(" ", 1) for line in source.read_text(encoding="utf-8").splitlines() if " " in line]
        fd, tmp = tempfile.mkstemp(dir=target.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(f"{base64.b64encode(base64.b64decode(t).hex().encode()).decode()} {i}\n" for t, i in pieces))
        os.replace(tmp, target)  # in one step: another Ultron may be starting too

    def full(self, audio: np.ndarray) -> str:
        """The request in the chosen language, from the larger model when it needs one."""
        big = self.big
        if not big:
            return self.text(audio)
        audio = audio[:20 * RATE]  # it takes 30 s at most, and cuts the text short without silence after it
        after = min(RATE + int(1.1 * len(audio)), 29 * RATE - len(audio))
        with self._one:
            s = big.create_stream()
            s.accept_waveform(RATE, np.concatenate([np.zeros(3 * RATE // 10, np.float32), audio, np.zeros(after, np.float32)]))
            big.decode_stream(s)
            letters = re.sub(r"[^0-9a-f]", "", s.result.text)
        return bytes.fromhex(letters[:len(letters) // 2 * 2]).decode("utf-8", "ignore").strip()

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
        self.outdated = False
        if self.file.exists():
            with np.load(self.file) as saved:
                if str(saved.get("model", "")) == models.SPEAKER:
                    self.print, self.limit = saved["print"], float(saved["limit"])
                else:
                    self.outdated = True  # measured by an older model: can't be compared, so it has to be learned again

    @property
    def known(self) -> bool:
        return self.print is not None

    def match(self, other: np.ndarray) -> float:
        return float(other @ self.print) if self.print is not None else 1.0

    def is_me(self, score: float, voiced: float) -> bool:
        return score >= self.limit + (MORE if voiced >= LONGER else 0)

    def learn(self, prints: list[np.ndarray]) -> None:
        v = np.mean(prints, axis=0)
        self.print, self.limit = v / np.linalg.norm(v), SAME
        self.outdated = False
        np.savez(self.file, print=self.print, limit=self.limit, model=models.SPEAKER)

    def forget(self) -> None:
        self.print, self.limit, self.outdated = None, SAME, False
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
        self.levels: list[float] = []  # how loud it really was, before the automatic volume
        self.recent_levels: collections.deque = collections.deque(maxlen=int(PRE_ROLL * SEC))
        self.near: list[bool] = []
        self.need_name = True
        self.pressed = False  # you asked it to listen with a key or button
        self.follow_until = 0.0  # in blocks heard, not clock time, so slow computers don't lose it
        self.n = 0
        self.was_speaking = False
        self.quiet_until = 0.0
        self.next_look = 0.0
        self.was_someone = False
        self.level, self.hiss = 0.0, 0.01
        self.gap: list[bool] = []  # whether there was speech in the current gap
        self.gap_from = self.next_gap = self.sure_until = 0.0
        self.still, self.gap_wait = 0, 2.0
        self.unlike = 0  # blocks in a row that didn't move with the echo
        self.maybe = 0.0  # when words that weren't Ultron's were first heard over it
        self.heard: set[str] = set()  # those words
        self.echo = getattr(mouth, "echo", None)
        self.lessons: list[np.ndarray] | None = None  # voiceprints while learning a voice

    def feed(self, raw: np.ndarray, when: float | None = None) -> None:
        self.n += 1
        self.level = float(np.sqrt(np.mean(raw * raw)))
        self.hiss = max(1e-5, min(self.level, self.hiss * 1.005))  # the quietest it gets here
        if self.echo:
            raw = self.echo.clean(raw, time.monotonic() if when is None else when)
        block = self.gain(raw)
        self.recent_levels.append(float(np.sqrt(np.mean(raw * raw))))
        talking = self.e.is_speech(block)
        if self.mouth.speaking:
            self.was_speaking = True
            self._interrupted(block, talking)
            return
        if self.was_speaking:  # let the room's echo die down, then listen for a follow-up
            self.was_speaking = False
            self.next_gap, self.gap_wait = 0.0, 2.0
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
        """Ultron is talking. Its name and "stop" cut in, and so does simply talking over it."""
        self.recent.append(block)
        self.speech.append(talking and (not self.echo or self.echo.someone or self.was_someone or time.monotonic() < self.sure_until))
        self.was_someone = bool(self.echo and self.echo.someone)  # a quiet voice comes and goes
        if self.lessons is not None:
            return
        hit = self.e.keyword(block)
        now = self.mouth.saying.lower()
        if not hit and self.echo:
            self._talked_over(talking)
            return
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

    def _talked_over(self, talking: bool) -> None:
        """Its own voice has been taken out of the sound, so speech that is left should be yours.
        The words settle it: what is left of the echo says what Ultron is saying."""
        voiced = sum(self.speech) / SEC
        like = self.echo.likeness()
        # A quiet voice under the echo rarely passes for speech, but what is left stops moving with the echo.
        self.unlike = self.unlike + 1 if like < UNLIKE else 0
        maybe = sum(list(self.speech)[-4:]) >= 3
        someone = self._gap(talking, maybe or self.unlike >= 3)
        if maybe:  # maybe you: speak softly until it is clear, as people do
            self.mouth.soft_until = time.monotonic() + 1.0
        if time.monotonic() < self.next_look or not someone and (voiced < 0.3 or sum(list(self.speech)[-5:]) < 3):
            return
        audio, began = np.concatenate(self.recent), time.monotonic()
        words = re.findall(r"[^\W\d_]+", self.e.text(audio).lower())
        self.next_look = time.monotonic() + 1.5 * (time.monotonic() - began)
        mine = set(re.findall(r"[^\W\d_]+", " ".join(self.mouth.lately).lower()))
        new = [w for w in words if len(w) > 1 and w not in FILLER and w not in mine and not difflib.get_close_matches(w, mine, 1, 0.7)]
        asked = [w for w in new if self._is_name(w) or (w in CUT_IN and (w not in SCRAPS or like < 0.4 and self._twice(w)))]
        if self.e.big:  # it can't spell your language, so go by how much more there is than echo
            if voiced < 0.6:
                return
        elif not asked:
            told = [w for w in words if w not in FILLER and len(w) > 1]
            if someone and any(len(w) > 2 for w in new):
                like = 0.0  # heard while Ultron was silent: these are a person's words
            if like < 0.4 and len(new) == 1 and new[0] in SCRAPS:
                self.maybe, self.heard = time.monotonic(), set(new)
                self.soft_look()
                return
            if like > 0.5 or len(new) < (1 if someone else 2) or len(new) < 0.5 * len(told):
                self.maybe = 0.0
                return
            clear = someone or like < 0.25 and len(new) >= 3 and len(new) >= 0.75 * len(told)
            again = any(len(w) > 2 and self._twice(w) for w in new)
            if not clear and not again:  # a word or two, or mixed with Ultron's own. Look again while it
                # speaks softly: a scrap of echo won't be heard as the same word twice.
                self.maybe, self.heard = time.monotonic(), set(new)
                self.soft_look()
                return
        if self.owner.known and not asked:
            if voiced < 0.8:
                return  # too little to know a voice by; there will be more in a moment
            if self.owner.match(self.e.voiceprint(audio)) < self.owner.limit - 0.1:  # talking over each other blurs it
                self.next_look += 0.5
                return
        log.info("Interrupted: you said %r", " ".join(words))
        self.mouth.cut()
        self.was_speaking = False
        self._begin(need_name=False)

    @staticmethod
    def _is_name(word: str) -> bool:
        return len(word) <= 8 and difflib.SequenceMatcher(None, word, "ultron").ratio() >= 0.8

    def _twice(self, word: str) -> bool:
        return word in self.heard and time.monotonic() - self.maybe < 1.5

    def _gap(self, talking: bool, suspicious: bool) -> bool:
        """Under Ultron's own voice a quiet one can't be told from echo. So when in doubt it does what people
        do: it stops for a moment and listens. Echo is gone then; a person isn't. True for a while
        after somebody was heard in such a gap."""
        now = time.monotonic()
        if self.gap_from <= now < self.gap_from + GAP[1]:
            sound = self.level > 4 * self.hiss  # the detector goes on for a moment after sound ends
            self.still = 0 if sound else self.still + 1
            if now >= self.gap_from + GAP[0]:
                self.gap.append(talking and sound)
            if self.still >= 2:  # the room went quiet, so that was only echo: go straight on
                self.mouth.hush_until = self.gap_from = 0.0
                self.next_gap = now + self.gap_wait
                self.gap_wait = min(8.0, self.gap_wait * 1.5)  # don't keep stopping for nothing
            elif len(self.gap) >= 5 and sum(self.gap) >= 4:
                self.sure_until, self.next_look = now + 1.5, 0.0
                for i in range(1, min(len(self.gap), len(self.speech)) + 1):
                    self.speech[-i] = True
                self.mouth.soft_until, self.mouth.hush_until = now + 1.5, 0.0
                self.gap_from, self.next_gap = 0.0, now + 1.5 + self.gap_wait
                self.gap_wait = min(8.0, self.gap_wait * 1.5)  # a TV would otherwise stop it again and again
        elif suspicious and now >= max(self.next_gap, self.sure_until):
            self.gap_from, self.gap, self.still = now, [], 0
            self.mouth.hush_until = now + GAP[1]
            self.next_gap = now + GAP[1] + self.gap_wait
        return now < self.sure_until

    def soft_look(self) -> None:
        self.mouth.soft_until = time.monotonic() + 1.0
        self.next_look = max(self.next_look, time.monotonic() + 0.3)

    def _named_over_speech(self) -> str:
        """The wake model struggles while Ultron's own voice is in the room; the bigger one
        doesn't. It rests twice as long as it works, so a slow computer keeps up."""
        if time.monotonic() < self.next_look or len(self.recent) < self.recent.maxlen or not any(self.speech):
            return ""
        began = time.monotonic()
        words = re.findall(r"[a-z]+", self.e.text(np.concatenate(self.recent)).lower())
        self.next_look = time.monotonic() + 2 * (time.monotonic() - began)
        if any(map(self._is_name, words)):
            return "ULTRON"
        return "STOP" if "stop" in words else ""

    def _begin(self, need_name: bool, shown: bool = True) -> None:
        """Start recording. Not `shown`: someone is talking, maybe not to us, so the island
        stays closed. The wake model may still open it, and _finish has the last word."""
        self.take, self.voiced = list(self.recent), list(self.speech)
        self.levels = (list(self.recent_levels)[-len(self.take):] if self.take else [])
        self.near = list(self.voiced)  # like voiced, but only the main voice
        self.need_name, self.shown = need_name, shown
        self.started = len(self.take) if shown else 0
        self.follow_until = 0
        self.jumped = self.peeked = self.pressed = self.deep = False
        if shown:
            self.emit(type="state", state="listening")

    def listen(self) -> None:
        """Listen now, without the name."""
        self.recent.clear()
        self.speech.clear()
        self.was_speaking, self.quiet_until, self.lessons = False, 0, None
        self._begin(need_name=False)
        self.pressed = True

    def _keep_last(self, n: int) -> None:
        self.take, self.voiced, self.near, self.levels = self.take[-n:], self.voiced[-n:], self.near[-n:], self.levels[-n:]

    def _record(self, block: np.ndarray, talking: bool) -> None:
        self.voiced.append(talking)
        # A TV or other people never fall silent, so "finished talking" means the main
        # voice stopped: anything far quieter than it is background.
        loud, levels = self.recent_levels[-1], self.levels[-int(6 * SEC):]
        # Someone close speaks up over steady background talk: start again there. (Your own
        # pause after "Ultron" isn't that: a pause has no talk in it.)
        steady = sum(self.voiced[-int(SEC):]) > 0.8 * SEC
        if self.need_name and len(self.take) > SEC and loud > 2.5 * np.median(levels) and talking and not self.jumped and (steady or not self.shown):
            self._keep_last(int((0.3 if steady else PRE_ROLL) * SEC))
            self.jumped, self.started = True, 0
        if levels and loud < 0.35 * np.percentile(levels, 90):
            talking = False
        self.take.append(block)
        self.levels.append(loud)
        self.near.append(talking)
        if (self.need_name or not self.shown) and self.e.keyword(block) == "ULTRON":
            if len(self.take) > (2.5 if self.shown else 4) * SEC:  # deep into other talk: keep only the end of it
                self._keep_last(int(PRE_ROLL * SEC))
                self.deep = True
            if not self.shown:
                self.emit(type="state", state="listening")
            self.shown, self.started = True, len(self.take)
        elif self.shown:
            self.emit(type="level", value=round(min(1.0, float(np.sqrt(np.mean(block * block))) * 6), 2))
        after = self.near[self.started:]
        silent = next((i for i, v in enumerate(reversed(self.near)) if v), len(self.near))
        # Just the name and then a pause: wait longer for the request itself. A short one
        # ("open maps") looks the same by length, so read it once per pause to tell.
        spoke = not self.shown or sum(after) > 0.8 * SEC or (not self.need_name and (any(after) or not self.pressed))
        if talking:
            self.peeked = False
        elif not spoke and self.need_name and silent > 0.8 * SEC and not self.peeked:
            self.peeked = True
            spoke = bool(split_wake(self.e.text(np.concatenate(self.take)), 0.65)[1])
        if silent > (0.8 if spoke else 3.5) * SEC or len(after) > (15 if self.shown else 8) * SEC:
            audio, voiced = np.concatenate(self.take), sum(self.voiced) / SEC
            # Where the name ended, if the wake model heard it near the start of what was said.
            early = self.shown and self.need_name and self.started and not self.deep and sum(self.voiced[:self.started]) < 1.6 * SEC
            self.name_at = max(0, self.started - 1) * BLOCK if early else None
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
        # The usual model garbles a language it doesn't know, so there it only sorts out what
        # is surely not for us, and the larger one decides.
        if not shown and not split_wake(text, 0.45 if self.e.big else 0.72)[0]:
            return  # people talking to each other: not logged, not shown, forgotten
        read = ""
        if self.e.big and not shown:
            read = self.e.full(audio[:4 * RATE] if long else audio)
            if not split_wake(read)[0]:
                return
        if long:
            text = self.e.text(audio)
        named, request = split_wake(text, 0.65 if shown else 0.72)
        if self.e.big and re.search(r"\w", text):  # the usual model heard speech; now read it in your language
            lookalike = not named and re.search(r"\bultra", text, re.I)  # "ultrasound": it does know that one
            text = read if read and not long else self.e.full(audio)
            again, request = split_wake(text, 0.5 if named else 0.65)
            named = named or (again and not lookalike)
        if shown and not named and (clear := list(re.finditer(r"\b[ua]ltr[oau]n\b[,.!?]*", text, re.I))):
            named, request = True, text[clear[-1].end():].strip(" ,.!?")  # after somebody else's words
        if shown and self.need_name and not named and self.name_at is not None and not self.e.big:
            request = after_name(text, self.e.text(audio[self.name_at:]))
            before = text[:text.rfind(request)].lower()  # stands where the name was said
            named = len(request.split()) > 1 and len(before.split()) <= 3 and not re.search(r"\bultra", before)
            request = request if named else text
        known = self.owner.known and not self.pressed  # whoever presses the key is at your computer
        score = self.owner.match(self.e.voiceprint(audio)) if known else None
        log.info("Heard %r (named: %s, voice match: %s, %.1f s)", text, named, score and round(score, 2), voiced)
        me = score is not None and self.owner.is_me(score, voiced)
        if score is not None and not me and voiced >= SURE_SECONDS:
            log.info("Ignored: not the owner's voice")
            if shown or named:
                self.emit(type="missed", text="That didn't sound like you")
                return
        elif self.need_name and not named and (score is None or not me):
            log.info("Ignored: that wasn't my name")
            self.emit(type="missed", text="Didn't catch that")
            return
        elif not re.search(r"\w", request) or re.fullmatch(r"[\[(].*[\])]", request):
            if self.need_name:  # only the name: stay open for the request
                self.follow_until = self.n + FOLLOW_UP * SEC
                self.emit(type="state", state="listening")
                return
        else:
            sure = None if score is None else me and voiced >= SURE_SECONDS
            if not shown:
                self.emit(type="state", state="listening")
            self.say(request, sure)
            return
        self.emit(type="state", state="idle")

    # -- learning a voice -----------------------------------------------------

    def learn(self) -> None:
        self.lessons, self.take, self.names = [], None, set()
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
            text, verb = self.e.text(audio), LINES[len(self.lessons) - 1].split()[1].lower()
            before = re.split(rf"\b{re.escape(verb)}", text.lower().replace("\u2019", "'"), maxsplit=1)
            name = re.sub(r"\W", "", before[0])
            if len(before) == 2 and 4 <= len(name) <= 11:
                self.names.add(name)
            if len(self.lessons) < len(LINES):
                self._next_line("Good. Now this one.")
                return
            self.owner.learn(self.lessons)
            (config.HOME / "names.json").write_text(json.dumps(sorted(self.names)), encoding="utf-8")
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
        self.lately: collections.deque = collections.deque(maxlen=3)  # the last sentences, to know its own words by
        self.echo = echo.Echo()
        self.made: queue.Queue = queue.Queue(maxsize=1)  # the next sentence, ready before this one ends
        self.soft_until = 0.0
        self.hush_until = 0.0  # silent for a moment, to hear whether somebody is talking
        self.rate = 0
        self.out: Any = None  # the open speaker, while an answer lasts
        self.more = False  # the brain is still writing: a pause now is not the end
        self.on_cut: Callable[[], None] = lambda: None
        self.tts: Any = None
        self.person: int | None = None  # which of the natural voices
        self.for_calls: Any = None  # phone calls stay in English, whatever you speak with it
        self._lock = threading.Lock()
        self._making = threading.Lock()
        self.beat = 0.0  # when it last got anywhere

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
            return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                vits=so.OfflineTtsVitsModelConfig(
                    model=str(next(d.glob("*.onnx"))), tokens=str(d / "tokens.txt"), data_dir=str(d / "espeak-ng-data")),
                num_threads=2)))

        with self._making:  # never change it halfway through a sentence
            self.tts, self.person = voice(models.tts()), models.NATURAL.get(models.voice_name())
        self.for_calls = voice(models.tts(models.CALL_VOICE)) if models.needs_call_voice() else None

    def say(self, text: str) -> None:
        self.beat = time.monotonic()
        with self._lock:
            for s in (part for whole in sentences(text) for part in clauses(whole)):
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
        speed = float(os.environ.get("ULTRON_SPEED", "1.0"))
        with self._making:
            natural = self.person is not None and not (plain and self.for_calls)
            if natural:
                import sherpa_onnx as so

                how = so.GenerationConfig()
                how.sid, how.speed, how.num_steps = self.person, speed, 8
                how.extra = {"lang": "en" if plain else languages.code()}  # phone calls stay in English
                audio = self.tts.generate(text, how)
            else:
                audio = (plain and self.for_calls or self.tts).generate(text, sid=0, speed=speed)
        x = np.array(audio.samples, dtype=np.float32)
        if natural and len(x):  # these are recorded softly
            x *= min(3.0, 0.8 / max(1e-3, float(np.abs(x).max())))
        return x if plain else effect(x, audio.sample_rate, 0 if natural else 1), audio.sample_rate  # plain on the phone: easier to follow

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
        import sounddevice as sd

        def ready() -> None:  # one stream for the whole answer: opening it again would shift the echo in time
            if not self.out or self.rate != rate:
                self._close()
                self.out, self.rate = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low"), rate
                self.out.start()

        step, heard, volume, failed = rate // 20, echo.to_16k(audio, rate), 1.0, 0
        ready()
        for i in range(0, len(audio), step):
            if turn != self.turn:
                self._close(now=True)
                return
            now = time.monotonic()
            was, volume = volume, 0.0 if now < self.hush_until else 0.2 if now < self.soft_until else min(1.0, volume + 0.2)
            fade = lambda x: x * np.linspace(was, volume, len(x), dtype=np.float32)  # noqa: B023,E731
            self.echo.play(fade(heard[i * RATE // rate:(i + step) * RATE // rate]))
            piece = fade(audio[i:i + step]).reshape(-1, 1)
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


def effect(x: np.ndarray, rate: int, usual: float = 1) -> np.ndarray:
    """A light metallic edge. ULTRON_FX: 0 is a plain voice, 1 a light one, 2 heavy. Natural voices have none unless asked."""
    k = float(os.environ.get("ULTRON_FX", usual))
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
            self.q.put_nowait((data[:, 0].copy(), time.monotonic()))
        except queue.Full:
            pass

    def read(self) -> np.ndarray:
        while len(self.rest) < BLOCK:
            x, self.when = self.q.get(timeout=3)  # nothing for 3 s means the device is gone
            if self.rate != RATE:
                n = round(len(x) * RATE / self.rate)
                x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
            self.rest = np.concatenate([self.rest, x])
        block, self.rest = self.rest[:BLOCK], self.rest[BLOCK:]
        self.ended = self.when - len(self.rest) / RATE  # the moment this block ended
        return block

    def close(self) -> None:
        self.stream.close(ignore_errors=True)


CHOICES = ("voice", "language", "light")  # settings that need other models


class Voice:
    """Joins the pieces to the rest of Ultron."""

    def __init__(self, hub: Any, brain: Any, loop: asyncio.AbstractEventLoop):
        self.hub, self.brain, self.loop = hub, brain, loop
        self.alive = True
        models.more_natural()
        self.owner = Owner()
        self.engine: Engine | None = None
        self.mouth = Mouth(self._emit)
        self.orders: queue.Queue[str] = queue.Queue()
        self.listening = settings.load()["listening"]
        self.changed = threading.Event()  # microphone or mute changed: reopen it
        self.ready = False
        self.changing = threading.Lock()  # one change of voice at a time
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
        elif kind == "voice" and event["action"] == "listen":
            self._listen_now()
        elif kind == "voice" and event["action"] != "hangup":
            self.orders.put(event["action"])
        if kind in ("partial", "reply", "alert") and self.ready:
            quiet = self.quiet and kind != "alert"
            if event.get("speech") and not quiet:
                self.mouth.say(event["speech"])
            self.mouth.beat = time.monotonic()
            self.mouth.more = kind == "partial" and not quiet
        if kind == "reply":
            self.quiet = False

    def _listen_now(self) -> None:
        if not self.ready:
            self._emit(type="missed", text="My voice isn't ready yet")
        elif not self.listening:
            self._emit(type="missed", text="The microphone is off")
        else:
            self.mouth.stop()
            self.orders.put("listen")

    def _cut_in(self) -> None:
        self.quiet = True
        self.loop.call_soon_threadsafe(self.brain.interrupt)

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
        asyncio.run_coroutine_threadsafe(self.brain.say(text, owner, spoken=True), self.loop)

    def _progress(self, pct: int) -> None:
        if pct != getattr(self, "_shown", -1):
            self._shown = pct
            self._emit(type="voice_status", text=f"Getting my voice {pct}%", problem=False)

    def _run(self) -> None:
        chosen = lambda: (models.voice_name(), languages.code(), models.light())  # noqa: E731
        try:
            loaded = None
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
        if loaded != chosen():
            threading.Thread(target=self._new_voice, args=({"voice": "", "language": "en", "light": False},), daemon=True).start()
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
        if action == "listen":
            ears.listen()
        elif action == "learn":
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
