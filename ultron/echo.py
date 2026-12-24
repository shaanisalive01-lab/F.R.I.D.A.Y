"""Takes Ultron's own voice out of what the microphone hears, so you can talk over it.

It has to know what the speaker played at each moment, so both sides are kept on one clock."""

from __future__ import annotations

import collections
import threading
import time

import numpy as np

RATE = 16000
KEEP = 12 * RATE
MORE = 1.8  # this many times the usual leftovers is somebody, in one band of pitch
NEED = 4  # and in this many of the bands at once
TAIL = 1.0  # seconds that the room and the sound system may still ring after the last word


def to_16k(x: np.ndarray, rate: int) -> np.ndarray:
    """Without the filter, sounds too high for 16 kHz would fold back as noise."""
    if rate == RATE:
        return x.astype(np.float32)
    n = 8 * max(1, rate // RATE) + 1
    t = np.arange(n) - n // 2
    kernel = np.sinc(t * 0.9 * RATE / rate) * np.hanning(n + 2)[1:-1]
    x = np.convolve(x, kernel / kernel.sum(), "same")
    return np.interp(np.arange(int(len(x) * RATE / rate)) * rate / RATE, np.arange(len(x)), x).astype(np.float32)


class Echo:
    """Learns how the speaker sounds at the microphone (delay, room, loudness) and subtracts just
    that. A partitioned-block frequency-domain Kalman filter: unlike what video calls use, it leaves
    you intact while both talk, because its step shrinks when what is left isn't echo."""

    HOP = 320  # 20 ms
    PARTS = 30  # it covers 0.6 s of delay and echo

    def __init__(self) -> None:
        bins = self.HOP + 1
        self._w = np.zeros((self.PARTS, bins), np.complex64)  # the learned path
        self._p = np.full((self.PARTS, bins), 1.0, np.float32)  # how unsure it is of each part
        self._x = np.zeros((self.PARTS, bins), np.complex64)  # what was played lately
        self._last = np.zeros(self.HOP, np.float32)
        self._noise = np.full(bins, 1e-3, np.float32)
        self._worse = 0  # blocks in a row that taking the echo out didn't help
        # Per band of pitch: a quiet voice drowns in the whole, but stands out where the echo happens to be weak.
        edges = np.geomspace(200, 4500, 19) / (RATE / 2 / self.HOP)
        self._bands = [slice(int(a), max(int(a) + 1, int(b))) for a, b in zip(edges, edges[1:])]
        self._usual = np.ones(len(self._bands))  # how much of the echo is normally left over; at first it can't remove any
        self._lately = np.zeros(len(self._bands))  # how loud the echo was a moment ago, as rooms ring on
        self._before = np.zeros((2, self.HOP), np.float32)
        self._shapes: collections.deque = collections.deque(maxlen=16)  # the loudness of both, lately
        self._floor = np.full(len(self._bands), 1e-3)  # the hiss of the room and the microphone
        self.someone = False  # what is left is clearly more than leftovers
        self._played = np.zeros(KEEP, np.float32)  # a ring, indexed by the clock
        self._mic: float | None = None  # up to which moment the microphone has been heard, in samples
        self._off = 0.0
        self._end = 0  # the moment, in samples, up to which sound has been handed to the speaker
        self._lock = threading.Lock()

    def play(self, x: np.ndarray, now: float | None = None) -> None:
        """This 16 kHz sound is being handed to the speaker now, after whatever was handed over before."""
        with self._lock:
            at = max(self._end, int((time.monotonic() if now is None else now) * RATE))
            if at > self._end:  # silence in between
                gap = min(at - self._end, KEEP)
                self._played[np.arange(at - gap, at) % KEEP] = 0
            x = x[-KEEP:]
            self._played[np.arange(at, at + len(x)) % KEEP] = x
            self._end = at + len(x)

    def cut(self, now: float | None = None) -> None:
        """The speaker was silenced: what it hadn't played yet never sounded."""
        with self._lock:
            self._end = min(self._end, int((time.monotonic() if now is None else now) * RATE))

    def active(self, when: float) -> bool:
        return when * RATE < self._end + TAIL * RATE

    def _reference(self, start: int, n: int) -> np.ndarray:
        with self._lock:
            at = np.arange(start, start + n)
            return np.where((at < self._end) & (at >= self._end - KEEP), self._played[at % KEEP], 0).astype(np.float32)

    def clean(self, block: np.ndarray, when: float) -> np.ndarray:
        """`when` is the moment the block ended. Untouched while Ultron is silent, so ordinary listening is as before."""
        at = self._steady(when, len(block))
        if not self.active(at / RATE):
            self.someone = True  # nothing is playing, so any speech is a person's
            self._shapes.clear()
            return block
        far = self._reference(at, len(block))
        out = np.concatenate([self._hop(far[i:i + self.HOP], block[i:i + self.HOP]) for i in range(0, len(block), self.HOP)])
        before, after = float(np.sum(block * block)), float(np.sum(out * out))
        if self._loud(far):
            self._worse = self._worse + 1 if after > 0.85 * before else max(0, self._worse - 2)
            if self._worse >= 4:  # the sound now comes at another moment, or another speaker is on: learn afresh
                self._worse = 0
                self._w[:] = 0
                self._p[:] = 1.0
                self._usual[:] = 1.0
        if after > before:
            out = block
        history = np.concatenate([self._before, np.stack([out, block - out])], axis=1)
        self._before = history[:, -self.HOP:]
        left, echo = self._loudness(history[0]), self._loudness(history[1])
        self._shapes.append((np.sqrt(left), np.sqrt(echo)))
        left, echo = np.sqrt(left.mean(0)), np.sqrt(echo.mean(0))
        self._lately = np.maximum(echo, 0.6 * self._lately)
        more = left > MORE * self._usual * self._lately + 2.5 * self._floor
        self.someone = int(more.sum()) >= NEED
        heard = echo > 4 * self._floor
        part = np.minimum(1.0, left / np.maximum(echo, 1e-9))
        self._usual += np.where(heard, (part - self._usual) * np.where(part < self._usual, 0.12, 0.012), 0)
        self._floor = np.where(left < self._floor, 0.7 * self._floor + 0.3 * left, self._floor * 1.01) + 1e-7
        return out

    def _loudness(self, x: np.ndarray) -> np.ndarray:
        """The power in each band, every 20 ms."""
        n = 2 * self.HOP
        x = np.lib.stride_tricks.sliding_window_view(x, n)[::self.HOP] * np.hanning(n)
        power = np.abs(np.fft.rfft(x, axis=1)) ** 2 / self.HOP
        return np.stack([power[:, b].mean(1) for b in self._bands], axis=1)

    def likeness(self) -> float:
        """How much what is left rises and falls with the echo, over the last second or so: leftovers do,
        whatever their loudness, and a person doesn't. Around 0.6 for leftovers, under 0.4 for a person."""
        if len(self._shapes) < 8:
            return 1.0
        left, echo = (np.concatenate(x) for x in zip(*self._shapes))
        if echo.max() < 0.003:  # nothing was playing
            return 0.0
        a, b, weight = left - left.mean(0), echo - echo.mean(0), left.sum(0)
        same = (a * b).sum(0) / np.sqrt((a * a).sum(0) * (b * b).sum(0) + 1e-12)
        return float((same * weight).sum() / (weight.sum() + 1e-9))

    @staticmethod
    def _loud(far: np.ndarray) -> bool:
        return float(np.sqrt(np.mean(far * far))) > 0.02

    def _steady(self, when: float, n: int) -> int:
        """Where this block starts. Sound arrives in uneven bursts but was recorded evenly, so count
        samples, and only trust the clock again when the two have really come apart."""
        now = when * RATE
        if self._mic is None or abs(now - self._mic - n) > 0.25 * RATE:
            self._mic, self._off = now - n, 0.0
        self._off += 0.02 * (now - self._mic - n - self._off)
        if abs(self._off) > 0.04 * RATE:
            self._mic, self._off = self._mic + self._off, 0.0
        start = int(self._mic)
        self._mic += n
        return start

    def _hop(self, far: np.ndarray, near: np.ndarray) -> np.ndarray:
        n = self.HOP
        self._x = np.roll(self._x, 1, axis=0)
        self._x[0] = np.fft.rfft(np.concatenate([self._last, far]))
        self._last = far
        left = near - np.fft.irfft((self._w * self._x).sum(0))[n:].astype(np.float32)
        if (self._x[:, 1:-1].real ** 2).sum() < 1e-4:  # nothing played: nothing to learn
            return left
        e = np.fft.rfft(np.concatenate([np.zeros(n, np.float32), left]))
        power = np.abs(self._x) ** 2
        self._noise = 0.8 * self._noise + 0.2 * np.abs(e) ** 2
        gain = self._p / ((power * self._p).sum(0) + 2 * self._noise + 1e-6)
        step = np.fft.irfft(gain * np.conj(self._x) * e, axis=1)
        step[:, n:] = 0  # only the part that belongs to this stretch of time
        self._w = (self._w + np.fft.rfft(step, axis=1)).astype(np.complex64)
        keep = 0.9999
        self._p = np.clip(keep ** 2 * (1 - 0.5 * gain * power) * self._p + (1 - keep ** 2) * np.abs(self._w) ** 2, 1e-8, 10).astype(np.float32)
        return left
