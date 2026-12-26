"""Download the speech models once, into ~/.ultron/models. Every file is checked against
its known fingerprint, so a broken or tampered download is never loaded."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx

from ultron import config, languages, settings

log = logging.getLogger(__name__)
_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
_KWS = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
_STT = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
_WHISPER = "sherpa-onnx-whisper-turbo"  # only for languages the usual model doesn't know
WHISPER = {f"{_WHISPER}.tar.bz2": ("asr-models", 563790207, "b11acbbcd660b44a8e0df33724feb5aaa709cf65668f2823d59f656312544f22")}
_LIGHT = "sherpa-onnx-nemo-parakeet_tdt_ctc_110m-en-36000-int8"  # light mode's, for English only
LIGHT = {f"{_LIGHT}.tar.bz2": ("asr-models", 104337827, "17f945007b52ccd8b7200ffc7c5652e9e8e961dfdf479cefcabd06cf5703630b")}
SPEAKER = "wespeaker_en_voxceleb_resnet34_LM.onnx"  # the best of four on recordings of 77 real people
# file: (release, bytes, sha256)
FILES = {
    "silero_vad.onnx": ("asr-models", 643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    f"{_KWS}.tar.bz2": ("kws-models", 17626723, "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"),
    SPEAKER: ("speaker-recongition-models", 26530589, "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
    f"{_STT}.tar.bz2": ("asr-models", 488251891, "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1"),
}
# The natural voices: one model for all of them, in every language. The number is the voice in it.
_NATURAL = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
NATURAL = {"atlas": 9, "leo": 5, "max": 6, "theo": 7, "sam": 8, "maya": 0, "zoe": 1, "clara": 2, "lily": 3, "ruth": 4}
# The most human ones, English only. Its own smaller edition is slower on a normal processor, so this is the full one.
_HUMAN = "kokoro-multi-lang-v1_0"
HUMAN = {"michael": 16, "fenrir": 14, "puck": 18, "george": 26, "heart": 3, "bella": 2}
# name: (accent, bytes, sha256). Public-domain recordings, except alba (CC BY 4.0).
VOICES = {
    **{n: ("natural", 128774318, "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427") for n in NATURAL},
    **{n: ("en_GB_human" if n == "george" else "en_US_human", 349886476, "60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4") for n in HUMAN},
    # male
    "norman": ("en_US", 67203672, "1f32065d480abe9abc7c7f91442125d0b34c1cc065d1e600466cac408eabf3b8"),
    "john": ("en_US", 67249181, "d90362cfa48e429d3096f644785184446145b6e38216f2eaf4c0601b8aad5a36"),
    "bryce": ("en_US", 67278133, "f35bb77ddecdf229798e850d1c77ded839d4179879be8b90da5f82e7beb538f2"),
    # female
    "kristin": ("en_US", 67259230, "c2206f572df2956c50b1ae3367eebce3853c663e890cba8048cd62b1e4dbe6c7"),
    "ljspeech": ("en_US", 67169893, "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba"),
    "cori": ("en_GB", 67257412, "49c9a5361bbdd95d7ca9687c4de11e5908481f65e7c7c368960df79949fdac2b"),
    "alba": ("en_GB", 67212349, "fcd45962906933eec4431d3688f7d74aaac8713c87c6717f91fd3b23463aa1a1"),
    # other languages. The Hindi ones are for non-commercial use (CC BY-NC-SA 4.0).
    "pratham": ("hi_IN", 67238438, "2084d321e1d2752f2b64ed3012ba27751df01a80da46f52920098cdcb7e35648"),
    "priyamvada": ("hi_IN", 67240610, "399d91cc97eb288725633261f26b715f9a971e3bf7ec4fa1d7910cd0080d37eb"),
    "davefx": ("es_ES", 67184952, "a3f6beb54a9cb893279f72978a22f807a4d9fc9c7848157b524d5cc7b7f58b22"),
    "siwis": ("fr_FR", 67207459, "375909aa30842b3a4efa10b1beb1d761af792960ae6873b4d53889f96c66195b"),
    "thorsten": ("de_DE", 67214254, "50487d9c95fdf2191f31d2588569381063ba1591dcd4c7d4bdd30f12b2191714"),
    "faber": ("pt_BR", 67183065, "7add3f923ad6bc25ca8a192805fd1a64d1b3893e4611c4a9719545a825039a83"),
}
CALL_VOICE = "norman"
MALE = {"michael", "fenrir", "puck", "george", "atlas", "leo", "max", "theo", "sam", "norman", "john", "bryce", "pratham", "davefx", "thorsten", "faber"}


def voices() -> dict[str, tuple[str, int, str]]:
    """The voices that speak the chosen language. The good ones are too much work for light mode."""
    heavy = {*NATURAL, *HUMAN} if light() else set()
    return {n: v for n, v in VOICES.items() if v[0].startswith((languages.code(), "natural")) and n not in heavy}


def light() -> bool:
    return settings.load()["light"]


def more_natural() -> None:
    """Once, for people who picked an English voice before there were human ones: the same gender, but better."""
    now = settings.load()
    if not now["human"]:
        old = now["voice"]
        better = old in VOICES and old not in HUMAN and VOICES[old][0].startswith(("en", "natural"))
        settings.save({"natural": True, "human": True, **({"voice": "michael" if old in MALE else "heart"} if better else {})})


stand_in = ""  # the voice that speaks while a better one is still downloading


def use_stand_in() -> bool:
    """After an update the new voice takes minutes to arrive. Talk with the one that is here until then."""
    global stand_in
    name = voice_name()
    if name in HUMAN and not tts(name).exists() and (folder() / _NATURAL).exists():
        stand_in = "atlas" if name in MALE else "maya"
    return bool(stand_in)


def end_stand_in() -> None:
    global stand_in
    stand_in = ""


def _usual() -> str:
    name = languages.now().voice
    return name if name in voices() else CALL_VOICE


def voice_name() -> str:
    if stand_in:
        return stand_in
    name = settings.load()["voice"] or os.environ.get("ULTRON_VOICE", "").strip().lower() or "michael"
    if name in HUMAN and languages.code() != "en" and not light():
        return "atlas" if name in MALE else "maya"  # these speak every language
    if (name in NATURAL or name in HUMAN) and light() and languages.code() == "en":
        return "norman" if name in MALE else "kristin"  # the nearest one; yours is back when light mode is off
    if name in VOICES and name not in voices():
        return _usual()  # it speaks another language
    if name not in VOICES:
        log.warning("There is no voice called %r. Using michael; the others are %s", name, ", ".join(VOICES))
        return _usual()
    return name


def folder() -> Path:
    return config.HOME / "models"


def kws() -> Path:
    return folder() / _KWS


def small() -> bool:
    """Whether the small listening model is in use."""
    return light() and languages.code() == "en"


def stt() -> Path:
    return folder() / (_LIGHT if small() else _STT)


def whisper() -> Path:
    return folder() / _WHISPER


def needs_call_voice() -> bool:
    return languages.code() != "en" and voice_name() not in NATURAL and bool(os.environ.get("ULTRON_SIP_SERVER"))


def tts(name: str = "") -> Path:
    name = name or voice_name()
    if name in NATURAL:
        return folder() / _NATURAL
    if name in HUMAN:
        return folder() / _HUMAN
    return folder() / f"vits-piper-{VOICES[name][0]}-{name}-medium"


def ensure(progress: Callable[[int], None] = lambda pct: None) -> None:
    """Fetch whatever is missing. progress gets 0-100 as it goes."""
    speak = [voice_name(), *([CALL_VOICE] if needs_call_voice() else [])]
    listen = {k: v for k, v in FILES.items() if not (small() and k.startswith(_STT))}
    wanted = {**listen, **(LIGHT if small() else {}), **{f"{tts(n).name}.tar.bz2": ("tts-models", *VOICES[n][1:]) for n in speak},
              **(WHISPER if languages.now().whisper else {})}
    root = folder()
    root.mkdir(parents=True, exist_ok=True)
    missing = {f: w for f, w in wanted.items() if not (root / f.removesuffix(".tar.bz2")).exists()}
    total, done = sum(w[1] for w in missing.values()), 0
    for name, (release, _size, sha) in missing.items():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            file, digest = Path(tmp) / name, hashlib.sha256()
            with httpx.stream("GET", f"{_BASE}/{release}/{name}", follow_redirects=True, timeout=30) as r, file.open("wb") as out:
                r.raise_for_status()
                for chunk in r.iter_bytes(1 << 18):
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    progress(min(99, done * 100 // total))
            if digest.hexdigest() != sha:
                raise RuntimeError(f"{name} did not download correctly")
            if name.endswith(".tar.bz2"):
                inner = name.removesuffix(".tar.bz2")
                with tarfile.open(file) as tar:
                    tar.extractall(tmp, filter="data")
                # Moved in one step at the end: a half-unpacked model never looks finished.
                shutil.move(Path(tmp) / inner, root / inner)
            else:
                shutil.move(file, root / name)
    shutil.rmtree(root / "sherpa-onnx-whisper-base.en", ignore_errors=True)  # used before, replaced by a better one
    (root / "nemo_en_titanet_small.onnx").unlink(missing_ok=True)
    progress(100)
