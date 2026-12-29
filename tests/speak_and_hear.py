"""Run by the build, with the Python inside the finished app: fetches the real models, speaks, and checks that it understands itself."""

import re
import time

from ultron.__main__ import bring_sound

bring_sound()
from ultron import echo, listening, models, speaking  # noqa: E402

models.ensure()
print("Models are here.", flush=True)
mouth, engine = speaking.Mouth(lambda **_: None), listening.Engine()
mouth.load()
wanted = "Good morning. The biology report is due on Thursday, so I would start today."
began = time.monotonic()
sound, rate = mouth.sound(wanted)
spoke = time.monotonic() - began
heard = engine.text(echo.to_16k(sound, rate))
print(f"{models.voice_name()} took {spoke:.1f} s for {len(sound) / rate:.1f} s of speech, and was understood as: {heard}")
words = lambda t: set(re.findall(r"[a-z]+", t.lower()))  # noqa: E731
from ultron import abilities, meaning  # noqa: E402

meaning.ensure()
began = time.monotonic()
abilities.scores("hello")
first = time.monotonic() - began
near = meaning.closest("How do cells divide?", ["Mitosis splits one cell into two.", "The rent is due on the first."])
some = {q: abilities.fitting(q) for q in ("get us a table at the Italian place", "poke me in two hours to take my tablet", "why is this laptop so sluggish")}
print(f"Meaning: {near[0]:.2f} against {near[1]:.2f}, {first:.1f} s to get ready, and {[len(s) for s in some.values()]} abilities shown")
assert near[0] > near[1] + 0.2 and all(n in s for n, s in zip(("book_table", "set_reminder", "diagnose"), some.values()))
assert len(words(wanted) & words(heard)) >= 0.85 * len(words(wanted)), "Not understood"
