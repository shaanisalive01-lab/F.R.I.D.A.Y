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
assert len(words(wanted) & words(heard)) >= 0.85 * len(words(wanted)), "Not understood"
