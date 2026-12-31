"""Ultron's ears: the microphone, its name, what you said, and noticing that you talk over it."""

from __future__ import annotations

import base64
import collections
import difflib
import functools
import json
import logging
import os
import queue
import re
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from ultron import config, doorbell, instant, languages, models, settings, stopwatch, system
from ultron.voiceid import LINES, SAME, SURE_SECONDS, Guests, Owner

log = logging.getLogger("ultron.voice")
RATE = 16000
BLOCK = 1280  # 80 ms
SEC = RATE / BLOCK  # blocks per second
FOLLOW_UP = 7.0  # after an answer, this long without needing the wake word
ANSWER = 15.0  # and this long when it asked you something
# A video, a TV or other people must not count as follow-ups, or Ultron keeps answering them.
CHATTER = 0.3  # more talk than this in the last 15 seconds, not for Ultron, and it wants its name every time
IN_A_ROW = 2  # follow-ups from a voice it can't check, before it wants its name again
PRE_ROLL = 1.3  # seconds kept from before the wake word fired
# Words that cut in on their own; anything else needs at least two that aren't Ultron's.
CUT_IN = {"stop", "wait", "no", "hey", "quiet", "enough", "hold", "sorry", "actually", "okay", "pause", "listen", "excuse"}
UNLIKE = 0.45  # what is left of the echo is more alike than this; see Echo.likeness
PERSON = 0.27  # and less than this is only ever a person
SCRAPS = {"no", "hey", "okay"}  # but a scrap of echo often sounds like these, so they need a second look
FILLER = {"mm", "mhm", "hmm", "uh", "um", "ah", "oh", "yeah", "the", "a", "and", "of", "to", "in", "it", "is", "i", "with"}

# How long a silence means you are done, in seconds. Your words are read during the silence, so they can decide.
DONE = 0.8  # when the words say nothing about it
COMPLETE = 0.36  # "volume up": nothing can follow
PERHAPS = 0.55  # "open visual ...": more words would still fit
SENTENCE = 0.6
HANGING = 1.7  # "remind me to ...": you are only thinking
_HANGS = re.compile(r"\b(?:and|or|but|so|because|that|which|if|when|then|to|the|a|an|my|your|his|her|their|our|for|with|in|on|at|of|from|by|about|"
                    r"into|is|are|was|like|than|as|um+|uh+|hmm|er+|please tell|can you|could you|i want|i need|let's)\W*$", re.I)
_MORE_FITS = {"open_app", "open_website", "control_screen", "point_at", "call_contact", "arrange_window", "run_routine"}
AHEAD = ThreadPoolExecutor(1, thread_name_prefix="read-ahead")


_WELL = re.compile(r"(?:[,.] ?(?:well|you know|i mean|so|like)|^(?:well|so|like))[,.]?\W*$", re.I)  # "the problem is, well"


def patience(request: str, heard: str = "") -> float:
    """How much silence to wait for after these words. heard is the same as the speech model wrote it: it hears from the tone whether a
    sentence is over, and only then puts a full stop. Measured on real people: docs/research.md."""
    if languages.code() != "en" or not request:
        return DONE
    if _HANGS.search(request) or (heard or request).rstrip().endswith(",") or _WELL.search(heard):
        return HANGING
    if quick := instant.match(request):
        more = isinstance(quick, tuple) and (quick[0] in _MORE_FITS or quick[1].get("action") == "play_pause")  # "play ... some jazz"
        return PERHAPS if more else COMPLETE
    return HANGING if heard and not re.search(r"[.!?][\"')]*$", heard.rstrip()) else SENTENCE


# Commands that work without the name when you switched that on and it is your voice. In 47,000 lines of real and written talk
# not one of these came up by accident (docs/research.md); guessing from the meaning was wrong far too often.
ALONE = {"set_timer", "set_volume", "set_theme", "open_website", "open_app", "media"}


def alone(text: str) -> bool:
    """Whether this is so clearly a command that it needs no name."""
    text = text.strip(" ,.!?")
    found = instant.match(text)
    if not isinstance(found, tuple) or found[0] not in ALONE or len(text.split()) < 2:
        return False
    name, args = found
    if name == "media":
        return args["action"].startswith("volume") or bool(re.search(r"\b(?:music|song|video|track)\b", text, re.I))
    if name in ("open_app", "open_website"):
        if not re.match(r"(?:(?:please|can you|could you|hey|okay|ok|bro) )*(?:open|launch)\b", text, re.I):
            return False
        return name == "open_website" or bool(system.pick(args["name"], [*system.built_in(), *system.installed()])[0])
    return True


# While it works on what you asked, these need no name either: you are putting it right, or stopping it.
FIXES = re.compile(r"\W*(?:no|nope|nah|wait|stop|hold on|actually|sorry|not (?:that|this|the|like)|(?:that'?s|this is) (?:wrong|not)|wrong|i (?:meant|said|didn'?t)|don'?t|cancel|never ?mind)\b", re.I)
JUST_STOP = re.compile(r"\W*(?:(?:no|stop|wait|cancel|hold on|never ?mind)\W*)+", re.I)
counts: collections.Counter[str] = collections.Counter()  # how hearing went since the start, for the problem report: numbers only

# Ways the small wake model may hear "Ultron", as its word pieces. It is tuned to be
# eager; the bigger speech model then decides whether you really said it.
_NAMES = ["▁ UL T RO N", "▁A L T RO N", "▁ UL T RA N", "▁ UL T RA ▁ON", "▁O L T RO N", "▁ALL ▁T RO N",
          "▁ UL T RI N", "▁ UL T RU N", "▁E L T RO N"]
KEYWORDS = "\n".join([*(f"{n} :2.5 #0.1 @ULTRON" for n in _NAMES), "▁ST O P :1.5 #0.25 @STOP"])
ULTRA_WORDS = {"sound", "sounds", "violet", "clear", "wide", "thin", "light", "high", "low", "marathon", "hd", "pro"}


def own_names() -> set[str]:
    """How the speech model writes "Ultron" when you say it, picked up while learning your voice."""
    try:
        return {languages.sound(n) for n in json.loads((config.HOME / "names.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return set()


def _alike(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def in_noise(audio: np.ndarray, seed: int = 0) -> list[np.ndarray]:
    """The same recording in a noisy room: hissing and rumbling, from light to heavy."""
    rng, out = np.random.default_rng(seed), []
    for db in (10, 5, 0):
        for deep in (0, 1):
            f = np.fft.rfft(rng.standard_normal(len(audio)))
            noise = np.fft.irfft(f / np.maximum(np.arange(len(f)), 1.0) ** (deep / 2), len(audio))
            loud = np.sqrt((audio * audio).mean() / max(float((noise * noise).mean()), 1e-12) / 10 ** (db / 10))
            out.append(np.clip(audio + noise * loud, -1, 1).astype(np.float32))
    return out


def spelled(text: str) -> str:
    """What stands where the name was said, when it is anything like it: "Old Tron, open maps" -> "oldtron"."""
    words = [languages.sound(w) for w in text.split()[:2]]
    # Two words need to be closer to it: "hold on" must never call it.
    fit = {w: _alike(w, "ultron") for w, least in (("".join(words[:1]), 0.5), ("".join(words[:2]), 0.65)) if 4 <= len(w) <= 11 and _alike(w, "ultron") >= least and w not in _everyday()}
    return max(fit, key=lambda w: fit[w], default="")


@functools.lru_cache(1)
def _everyday() -> set[str]:
    """Words people use in requests: none of these can become its name."""
    from ultron.exam import DATA

    text = "".join((DATA / f).read_text(encoding="utf-8") for f in ("abilities.txt", "exam.txt"))
    return {languages.sound(w) for w in re.findall(r"\w+", text)} - {"ultron"} | {"ultra", "control", "patrol", "electron", "neutron"}


def learn_names(engine: Any, takes: list[np.ndarray]) -> None:
    """How the speech model misspells the name when you say it and the room is noisy, from what you have just read out loud.
    On recordings of 43 people calling a name, this caught it 82 times in 100 in a noisy room instead of 76: docs/research.md."""
    file = config.HOME / "names.json"
    try:
        found = {s for n, take in enumerate(takes) for noisy in in_noise(take, n) if (s := spelled(engine.text(noisy)))}
        known = set(json.loads(file.read_text(encoding="utf-8")))
        file.write_text(json.dumps(sorted(known | found)), encoding="utf-8")
        log.info("Your name for it is also written: %s", ", ".join(sorted(found - known)) or "nothing new")
    except Exception:  # it only makes hearing better
        log.exception("Learning the name in noise failed")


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
                if i == 0 and score < need and len(name) > 3 and name not in _everyday() and any(_alike(name, m) >= 0.8 for m in mine):
                    score = need  # nearly the way it is spelled when you say it
                if score > best:
                    best, end = score, part[-1][1]
    rest = text[end:].strip(" ,.!?।")
    # A poor match still counts when a plain command follows: "Aldrin, set a timer for 10 minutes".
    # But "turn the volume up" is a command from its first word on, and "turn" is not the name.
    if best >= need or (best >= 0.5 and rest and (instant.match(rest) or instant.lookup(rest)) and not instant.match(text.strip(" ,.!?"))):
        return True, rest
    return False, text.strip()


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
        self.asleep = False  # only "Ultron, wake up" counts
        self.others = collections.deque([False] * int(15 * SEC), maxlen=int(15 * SEC))  # talk in the room that wasn't for Ultron
        self.nameless = 0  # follow-ups in a row
        self.noisy = False  # it just started a video or music: a voice it can't check may be that
        self.busy = False  # it is working on what you asked
        self.invite = False  # it answered without speaking, so nothing else says when the follow-up may come
        self.asked = False  # Ultron waits for your answer: what you say now is for it
        self.called = False  # you said only its name, so the request itself comes without it
        self.quiet_until = 0.0
        self.next_look = 0.0
        self.was_someone = False
        self.talked: collections.deque = collections.deque(maxlen=int(PRE_ROLL * SEC))  # any speech, whoever's
        self.unlike = 0  # blocks in a row that didn't move with the echo
        self.maybe = 0.0  # when words that weren't Ultron's were first heard over it
        self.heard: set[str] = set()  # those words
        self.echo = getattr(mouth, "echo", None)
        self.lessons: list[np.ndarray] | None = None  # voiceprints while learning a voice
        self.guests, self.who, self.pupil = Guests(), "", ""  # who else it knows, who just spoke, and who it is learning now
        self.bell = doorbell.Bell(emit)
        self.dictation: Any = None  # you are holding the key: all of this goes on the page

    def feed(self, raw: np.ndarray, when: float | None = None) -> None:
        self.n += 1
        if self.echo:
            raw = self.echo.clean(raw, time.monotonic() if when is None else when)
        block = self.gain(raw)
        self.recent_levels.append(float(np.sqrt(np.mean(raw * raw))))
        talking = self.e.is_speech(block)
        self.bell.feed(raw, self.mouth.speaking, talking)
        if self.dictation:
            self.dictation.add(block, talking)
            self.emit(type="level", value=round(min(1.0, float(np.sqrt(np.mean(block * block))) * 6), 2))
            return
        if self.mouth.speaking:
            self.was_speaking = True
            self._interrupted(block, talking)
            return
        if self.was_speaking:  # let the room's echo die down, then listen for a follow-up
            self.was_speaking = False
            self.recent.clear()
            self.speech.clear()
            self.follow_until = self.n + (ANSWER if self.asked else FOLLOW_UP) * SEC
            self.quiet_until = self.n + 0.3 * SEC
        if self.invite:
            self.invite = False
            self.follow_until = max(self.follow_until, self.n + (ANSWER if self.asked else FOLLOW_UP) * SEC)
        if self.n < self.quiet_until:
            return
        self.recent.append(block)
        self.speech.append(talking)
        if self.take is None or not (self.shown and self.need_name):  # what follows its name is for Ultron
            self.others.append(talking)
        if self.take is not None:
            self._record(block, talking)
            return
        hit = self.e.keyword(block)
        if self.lessons is not None:
            if talking:
                self._begin(need_name=False)
        elif hit == "ULTRON":
            self._begin(need_name=True, shown=not self.asleep)
        elif talking:
            follow_up = self.n < self.follow_until and not self.asleep and (self.called or self.asked or self.owner.known or not self.chatter and self.nameless < IN_A_ROW)
            self._begin(need_name=not follow_up, shown=follow_up)

    @property
    def chatter(self) -> bool:
        """Somebody keeps talking here, and not to Ultron."""
        return sum(self.others) > CHATTER * len(self.others)

    def _interrupted(self, block: np.ndarray, talking: bool) -> None:
        """Ultron is talking. Its name and "stop" cut in, and so does simply talking over it."""
        self.recent.append(block)
        self.speech.append(talking and (not self.echo or self.echo.someone or self.was_someone))
        self.talked.append(talking)
        self.was_someone = bool(self.echo and self.echo.someone)  # a quiet voice comes and goes
        if self.lessons is not None:
            return
        hit = self.e.keyword(block)
        now = self.mouth.saying.lower()
        if not hit and not self.owner.known and (self.chatter or self.noisy):
            return  # a video would cut in all the time, so here only its name and "stop" do
        if not hit and self.echo:
            self._talked_over(talking, strict=not self.owner.known and self.nameless >= IN_A_ROW)
            return
        if not hit and not self.owner.known:
            hit = self._named_over_speech()
        if hit and hit.lower() not in now:  # "stop" and its name always work
            log.info("Interrupted by %r", hit)
            self._cut()
            if hit == "ULTRON":
                self._begin(need_name=True)
            return
        if self.owner.known and self.n % 5 == 0 and len(self.recent) == self.recent.maxlen and sum(self.speech) > SEC:
            if self.owner.match(self.e.voiceprint(np.concatenate(self.recent))) >= self.owner.limit:
                log.info("Interrupted by the owner talking")
                self.mouth.cut()
                self.was_speaking = False
                self._begin(need_name=False)

    def _cut(self) -> None:
        self.mouth.cut()
        self.was_speaking = False

    def _talked_over(self, talking: bool, strict: bool = False) -> None:
        """Its own voice has been taken out of the sound, so speech that is left should be yours.
        The words settle it: what is left of the echo says what Ultron is saying."""
        voiced = sum(self.speech) / SEC
        like = self.echo.likeness()
        # A quiet voice under the echo rarely passes for speech, but what is left stops moving with the echo.
        self.unlike = self.unlike + 1 if like < UNLIKE else 0
        # It made out words that may be yours, and now what is left has nothing in common with the echo: you.
        # Its voice stays steady meanwhile: turning it down to listen better was heard as a fault.
        sure = like < PERSON and time.monotonic() - self.maybe < 1.5 and len("".join(self.heard)) >= 7
        if not sure and (time.monotonic() < self.next_look or self.unlike < 5 and (voiced < 0.3 or sum(list(self.speech)[-5:]) < 3)):
            return
        audio, began = np.concatenate(self.recent), time.monotonic()
        words = re.findall(r"[^\W\d_]+", self.e.text(audio).lower())
        self.next_look = time.monotonic() + max(0.35, 1.5 * (time.monotonic() - began))
        mine = set(re.findall(r"[^\W\d_]+", " ".join(self.mouth.lately).lower()))
        new = [w for w in words if len(w) > 1 and w not in FILLER and w not in mine and not difflib.get_close_matches(w, mine, 1, 0.7)]
        asked = [w for w in new if self._is_name(w) or (w in CUT_IN and (w not in SCRAPS or like < 0.4 and self._twice(w)))]
        if strict and not asked:
            return  # it had many follow-ups without its name: now only "no", "wait" and the like cut in
        if self.e.big:  # it can't spell your language, so go by how much more there is than echo
            if voiced < 0.6:
                return
        elif not asked and sure:
            if not any(len(w) > 2 and w not in FILLER for w in words):
                return  # only a noise after all
        elif not asked:
            told = [w for w in words if w not in FILLER and len(w) > 1]
            if like < 0.4 and len(new) == 1 and new[0] in SCRAPS:
                self.maybe, self.heard = time.monotonic(), set(new)
                return
            if like > 0.5 or len(new) < 2 or len(new) < 0.5 * len(told):
                return
            clear = like < PERSON and len("".join(new)) >= 7 and len(new) >= 0.75 * len(told)
            again = sum(self.talked) >= 3 and any(len(w) > 2 and self._twice(w) for w in new)
            self.maybe, self.heard = time.monotonic(), set(new)
            if not clear and not again:  # a word or two, or mixed with Ultron's own. Look again:
                return  # a scrap of echo won't be heard as the same word twice
        if self.owner.known and not asked:
            if (sum(self.talked) / SEC if like < PERSON else voiced) < 0.8:
                return  # too little to know a voice by; there will be more in a moment
            if self.owner.match(self.e.voiceprint(audio)) < self.owner.limit - 0.1:  # talking over each other blurs it
                self.next_look += 0.5
                return
        log.info("Interrupted: you said %r", " ".join(words))
        counts["times you talked over it"] += 1
        self.mouth.cut()
        self.was_speaking = False
        self._begin(need_name=False)

    @staticmethod
    def _is_name(word: str) -> bool:
        return len(word) <= 8 and difflib.SequenceMatcher(None, word, "ultron").ratio() >= 0.8

    def _twice(self, word: str) -> bool:
        return word in self.heard and time.monotonic() - self.maybe < 1.5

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
        self.ahead: Future | None = None
        self.wait = 0.0
        self.yours = False  # its name and the start of a request were already read
        if shown:
            self.emit(type="state", state="listening")

    def sleep(self, on: bool) -> None:
        self.asleep, self.nameless = on, 0
        self.others.extend([False] * len(self.others))  # start afresh

    def listen(self) -> None:
        """Listen now, without the name."""
        self.recent.clear()
        self.speech.clear()
        self.was_speaking, self.quiet_until, self.lessons = False, 0, None
        self._begin(need_name=False)
        self.pressed = True

    def dictate(self, take: Any) -> Any:
        """Start or stop taking down everything, without a name and without answering. Returns what was going on."""
        before, self.dictation = self.dictation, take
        self.take, self.was_speaking = None, False
        self.recent.clear()
        self.speech.clear()
        return before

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
        if self.need_name and not self.yours and len(self.take) > SEC and loud > 2.5 * np.median(levels) and talking and not self.jumped and (steady or not self.shown):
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
            if not self.shown and not self.asleep:
                self.emit(type="state", state="listening")
            self.shown, self.started = not self.asleep, len(self.take)
        elif self.shown:
            self.emit(type="level", value=round(min(1.0, float(np.sqrt(np.mean(block * block))) * 6), 2))
        after = self.near[self.started:]
        silent = next((i for i, v in enumerate(reversed(self.near)) if v), len(self.near))
        # Just the name and then a pause: wait longer for the request itself. A short one
        # ("open maps") looks the same by length, so read it once per pause to tell.
        spoke = not self.shown or sum(after) > 0.8 * SEC or (not self.need_name and (any(after) or not self.pressed))
        if talking:
            self.peeked, self.ahead, self.wait = False, None, 0.0  # not done after all: read it again at the next pause
        elif self.shown and not self.ahead and silent >= 3 and any(after) and self.lessons is None and not self.e.big:
            self.ahead = AHEAD.submit(self._read, np.concatenate(self.take))
        wait = DONE
        if self.ahead and self.ahead.done() and not self.ahead.exception():
            named, request = split_wake(self.ahead.result()[0], 0.65)
            if request and (named or not self.need_name):
                self.wait = wait = self.wait or patience(request, "" if models.small() else self.ahead.result()[0])  # the small model writes no full stops
                spoke = self.yours = True
        if talking:
            pass
        elif not spoke and self.need_name and silent > 0.8 * SEC and not self.peeked:
            self.peeked = True
            spoke = bool(split_wake(self.e.text(np.concatenate(self.take)), 0.65)[1])
        if silent > (wait if spoke else 3.5) * SEC or len(after) > (15 if self.shown else 8) * SEC:
            audio, voiced = np.concatenate(self.take), sum(self.voiced) / SEC
            # Where the name ended, if the wake model heard it near the start of what was said.
            early = self.shown and self.need_name and self.started and not self.deep and sum(self.voiced[:self.started]) < 1.6 * SEC
            self.name_at = max(0, self.started - 1) * BLOCK if early else None
            self.take = None
            self.recent.clear()
            self.speech.clear()
            self.ended = time.monotonic() - silent / SEC
            self._finish(audio, voiced)

    def _read(self, audio: np.ndarray) -> tuple[str, np.ndarray | None]:
        """The words and the voice, while the silence that ends a request is still going on."""
        return self.e.text(audio), self.e.voiceprint(audio) if self.owner.known and not self.pressed else None

    def _finish(self, audio: np.ndarray, voiced: float) -> None:
        if self.lessons is not None:
            self._lesson(audio, voiced)
            return
        shown, endless, called = self.shown, len(audio) > 14.5 * RATE, self.called
        self.called = False
        long = not shown and len(audio) > 6 * RATE
        ahead, print_ = self.ahead, None
        if ahead and not ahead.exception():  # waits for it if it isn't done
            text, print_ = ahead.result()
        else:
            text = self.e.text(audio[:4 * RATE] if long else audio)
        # The usual model garbles a language it doesn't know, so there it only sorts out what
        # is surely not for us, and the larger one decides.
        if not shown and not split_wake(text, 0.45 if self.e.big else 0.72)[0]:
            if self.owner.known and not self.asleep and not self.e.big and voiced >= SURE_SECONDS / 2 and settings.load()["alone"] and alone(text):
                mine = self.e.voiceprint(audio)
                if self.guests.who(mine, self.owner, voiced)[1] and self.owner.is_me(self.owner.match(mine), voiced):
                    log.info("A command without the name: %r", text)
                    self.nameless = 0
                    self.emit(type="state", state="listening")
                    self.who = ""
                    stopwatch.begin(self.ended)
                    self.say(text.strip(" ,.!?"), True)
            elif self._puts_right(text, audio, voiced):
                log.info("Putting it right while it works: %r", text)
                counts["corrections while it worked"] += 1
                self.who = ""
                self.nameless += 1
                self.emit(type="state", state="listening")
                stopwatch.begin(self.ended)
                self.say(text.strip(" ,.!?"), None if not self.owner.known else voiced >= SURE_SECONDS)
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
        if shown and self.need_name and not named and self.name_at is not None and not self.e.big and not self.chatter:
            request = after_name(text, self.e.text(audio[self.name_at:]))
            before = text[:text.rfind(request)].lower()  # stands where the name was said
            named = len(request.split()) > 1 and len(before.split()) <= 3 and not re.search(r"\bultra", before)
            request = request if named else text
        if self.asleep:
            if named and instant.WAKE.search(request):
                self.say(request, None)
            elif named and not self.chatter:
                self.emit(type="missed", text='Asleep. Say "Ultron, wake up"')
            return
        known = self.owner.known and not self.pressed  # whoever presses the key is at your computer
        if known and print_ is None:
            print_ = self.e.voiceprint(audio)
        score = self.owner.match(print_) if known else None
        guest, maybe_me = self.guests.who(print_, self.owner, voiced) if known else ("", True)
        guest = guest if voiced >= SURE_SECONDS and not self.asleep else ""
        log.info("Heard %r (named: %s, voice match: %s, %.1f s)", text, named, score and round(score, 2), voiced)
        me = score is not None and maybe_me and self.owner.is_me(score, voiced)
        if not named and not self.need_name and not self.pressed and not me and not guest and not called and not instant.SHORT.fullmatch(request.strip()) and (
                known and voiced < SURE_SECONDS or not known and (endless or self.chatter)):
            counts["ignored: maybe a video or somebody else"] += 1
            log.info("Ignored: may be a video or somebody else")  # a scrap too short to know your voice by, or talk that never stops
            self.emit(type="state", state="idle")
            return
        if named or called or self.pressed:
            self.nameless, self.noisy = 0, False
        elif not self.need_name:
            self.nameless += 1
        if score is not None and not me and not guest and voiced >= SURE_SECONDS:
            counts["ignored: didn't sound like you"] += 1
            log.info("Ignored: not the owner's voice")
            if shown or named:
                self.emit(type="missed", text="That didn't sound like you")
                return
        elif self.need_name and not named and (score is None or not (me or guest)):
            counts["ignored: didn't hear its name"] += 1
            log.info("Ignored: that wasn't my name")
            self.emit(type="missed", text="Didn't catch that")
            return
        elif not re.search(r"\w", request) or re.fullmatch(r"[\[(].*[\])]", request):
            if self.need_name:  # only the name: stay open for the request
                self.called = True
                self.follow_until = self.n + FOLLOW_UP * SEC
                self.emit(type="state", state="listening")
                return
        else:
            sure = None if score is None else me and voiced >= SURE_SECONDS
            if not shown:
                self.emit(type="state", state="listening")
            self.who = guest
            counts["requests heard"] += 1
            stopwatch.begin(self.ended)
            self.say(request, sure)
            return
        self.emit(type="state", state="idle")

    def _puts_right(self, text: str, audio: np.ndarray, voiced: float) -> bool:
        """"No, the other one", said while it is working on it. Other talk in the room must not stop its work, so only words like these count."""
        if not self.busy or self.asleep or self.e.big or self.noisy or not FIXES.match(text) or len(audio) > 8 * RATE:
            return False
        if JUST_STOP.fullmatch(text) and voiced < SURE_SECONDS:
            return not self.chatter
        if self.owner.known:
            return voiced >= SURE_SECONDS / 2 and self.owner.match(self.e.voiceprint(audio)) >= self.owner.limit - (0 if voiced >= SURE_SECONDS else 0.1)
        return not self.chatter and self.nameless < IN_A_ROW

    # -- learning a voice -----------------------------------------------------

    def learn(self, name: str = "") -> None:
        """Your voice, or with a name somebody else's."""
        self.pupil = name
        self.lessons, self.take, self.names, self.takes = [], None, set(), []
        self._next_line(f"{name}, read this out loud so I know your voice." if name else "Read this out loud so I know your voice.")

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
            self.takes.append(audio)
            text, verb = self.e.text(audio), LINES[len(self.lessons) - 1].split()[1].lower()
            before = re.split(rf"\b{re.escape(verb)}", text.lower().replace("\u2019", "'"), maxsplit=1)
            name = re.sub(r"\W", "", before[0])
            if len(before) == 2 and 4 <= len(name) <= 11:
                self.names.add(name)
            if len(self.lessons) < len(LINES):
                self._next_line("Good. Now this one.")
                return
            if self.pupil:
                self._know(self.pupil)
                return
            self.owner.learn(self.lessons)
            (config.HOME / "names.json").write_text(json.dumps(sorted(self.names)), encoding="utf-8")
            self.lessons = None
            threading.Thread(target=learn_names, args=(self.e, self.takes), daemon=True, name="names").start()
            self.takes = []  # the recordings themselves are never kept
            self.emit(type="enroll", step=0)
            self.emit(type="alert", title="Voice ID", text="Got it. I'll only answer you now.",
                      speech="Got it. I'll only answer you now.")


    def _know(self, name: str) -> None:
        """Somebody else has read the lines."""
        prints, self.lessons, takes, self.takes = self.lessons, None, self.takes, []
        self.emit(type="enroll", step=0)
        voice = np.mean(prints, axis=0)
        voice = voice / np.linalg.norm(voice)
        if self.owner.match(voice) >= self.owner.limit:
            text = f"That sounds like you, not like {name}. Let {name} read the lines."
        elif any(float(voice @ p) >= SAME for n, p in self.guests.prints.items() if n.lower() != name.lower()):
            text = "I know that voice under another name already, so I didn't save it."
        else:
            self.guests.learn(name, prints)
            threading.Thread(target=learn_names, args=(self.e, takes), daemon=True, name="names").start()
            text = f"Hello {name}. You can ask me things now. What is private stays private."
        self.emit(type="alert", title="Voice ID", text=text, speech=text)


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
