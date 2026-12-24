"""Voice ID: tells your voice from everybody else's."""

from __future__ import annotations



import numpy as np

from ultron import config, models

# How alike two voices must be. Chosen on 39 real people and tried on 38 others (LibriSpeech, with the echo and
# noise of a desk added): you are turned away 6 times in 100, a stranger gets in 3 times in 1000.
SAME = 0.44
LONGER = 2.5  # after this many seconds of speech your voice is clearer, so more is asked of it
MORE = 0.06  # this much
SURE_SECONDS = 1.0  # shorter speech can't be told apart reliably
LINES = [
    "Ultron, what's on my calendar for tomorrow morning?",
    "Ultron, send my friend a message and say I'm on my way.",
    "Ultron, set a timer for ten minutes and play some music.",
    "Ultron, what do my notes say about the project we started?",
    "Ultron, open the browser and find a good place for dinner tonight.",
]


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
