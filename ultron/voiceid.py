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


GUESTS = 5
APART = 0.05  # how much more it must sound like one person than like the next


class Guests:
    """The other people whose voice it knows, by name: one small file of numbers for each. No recording is kept."""

    def __init__(self) -> None:
        self.file = config.HOME / "guests.npz"
        self.prints: dict[str, np.ndarray] = {}
        if self.file.exists():
            with np.load(self.file) as saved:
                if str(saved.get("model", "")) == models.SPEAKER:
                    self.prints = {str(n): p for n, p in zip(saved["names"], saved["prints"])}

    def _save(self) -> None:
        if self.prints:
            np.savez(self.file, names=np.array(list(self.prints)), prints=np.stack(list(self.prints.values())), model=models.SPEAKER)
        else:
            self.file.unlink(missing_ok=True)

    def named(self, name: str) -> str:
        """The name as it was saved."""
        return next((n for n in self.prints if n.lower() == name.strip().lower()), "")

    def learn(self, name: str, prints: list[np.ndarray]) -> None:
        v = np.mean(prints, axis=0)
        self.prints = {**{n: p for n, p in self.prints.items() if n.lower() != name.lower()}, name: v / np.linalg.norm(v)}
        self._save()

    def forget(self, name: str) -> bool:
        known = self.named(name)
        if known:
            self.prints = {n: p for n, p in self.prints.items() if n != known}
            self._save()
        return bool(known)

    def who(self, voice: np.ndarray, owner: Owner, voiced: float) -> tuple[str, bool]:
        """(the guest who is talking, whether it may be you). In doubt it is neither."""
        every = sorted(((float(voice @ p), n) for n, p in self.prints.items()), reverse=True)
        mine = owner.match(voice)
        best, name = every[0] if every else (-1.0, "")
        if mine >= best + APART or not every:
            return "", True
        rest = max([mine, *(s for s, _ in every[1:])])
        return (name if best >= SAME + (MORE if voiced >= LONGER else 0) and best - rest >= APART else ""), False
