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
    f"{_STT}.tar.bz2": ("asr-models", 488140948, "45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d"),
}
# Few voices, but good ones. Michael, George and Heart speak English. The number is the voice in the model.
# The model's own smaller edition is slower on a normal processor, so this is the full one.
_HUMAN = "kokoro-multi-lang-v1_0"
HUMAN = {"michael": 16, "george": 26, "heart": 3}
# One man and one woman for every other language, from one model.
_NATURAL = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
NATURAL = {"atlas": 9, "maya": 0}
# name: (accent, bytes, sha256). The small ones are for light mode; Hindi ones are for non-commercial use (CC BY-NC-SA 4.0).
VOICES = {
    **{n: ("en_GB_human" if n == "george" else "en_US_human", 349894751, "554078e536e7f426be00f3bda601307dbc26b3baa3607af962abe61fe167c25c") for n in HUMAN},
    **{n: ("natural", 128774318, "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427") for n in NATURAL},
    "norman": ("en_US", 67203672, "1f32065d480abe9abc7c7f91442125d0b34c1cc065d1e600466cac408eabf3b8"),
    "kristin": ("en_US", 67259230, "c2206f572df2956c50b1ae3367eebce3853c663e890cba8048cd62b1e4dbe6c7"),
    "pratham": ("hi_IN", 67238438, "2084d321e1d2752f2b64ed3012ba27751df01a80da46f52920098cdcb7e35648"),
    "priyamvada": ("hi_IN", 67240610, "399d91cc97eb288725633261f26b715f9a971e3bf7ec4fa1d7910cd0080d37eb"),
    "davefx": ("es_ES", 67184952, "a3f6beb54a9cb893279f72978a22f807a4d9fc9c7848157b524d5cc7b7f58b22"),
    "siwis": ("fr_FR", 67207459, "375909aa30842b3a4efa10b1beb1d761af792960ae6873b4d53889f96c66195b"),
    "thorsten": ("de_DE", 67214254, "50487d9c95fdf2191f31d2588569381063ba1591dcd4c7d4bdd30f12b2191714"),
    "faber": ("pt_BR", 67183065, "7add3f923ad6bc25ca8a192805fd1a64d1b3893e4611c4a9719545a825039a83"),
}
# The people who make the models sometimes pack them anew. What counts is that the parts used here are the same.
PARTS = {
    _STT: {
        "encoder.int8.onnx": "d3b34b1c10a55f1346d8d7d9ab20e162ecda65dc128c3eb46cc80580d5e126ec",
        "encoder.int8.weights": "20ae5418d9d0a91e0ebe711d1c308dc01b63995aa7e46da42ab2b4e53106e98f",
        "decoder.int8.onnx": "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5",
        "joiner.int8.onnx": "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98",
        "tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
    },
    _HUMAN: {
        "model.onnx": "b40f62b166ac8164b0627ef48a0b358eda0985e272fb03ef5252e7206305da11",
        "voices.bin": "1c5a5b983d3d50d8586d437a51f3faa2da7919ce76a013c081e65671a3447c29",
        "tokens.txt": "6ebb6bb288f20f3ae8d004d3c2ca27697da27c037d75e81a60e2a6a663f95425",
        "lexicon-us-en.txt": "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14",
        "lexicon-gb-en.txt": "c4cbb37316f62210dff52718a7afcaae24f50c032cc75ab47ae67b831d1049e7",
        "espeak-ng-data": "90386dbde93e96bf69a01319c241ffd033c8c737e4ac3651f28421665a76d3e8",
    },
}
CALL_VOICE = "norman"
MALE = {"michael", "george", "atlas", "norman", "pratham", "davefx", "thorsten", "faber"}
# Voices there used to be. Who had one of these gets a woman's voice again; everybody else a man's.
WOMEN_BEFORE = {"bella", "zoe", "clara", "lily", "ruth", "ljspeech", "cori", "alba"}


def voices() -> dict[str, tuple[str, int, str]]:
    """The voices to choose from in this language: two or three. The good ones are too much work for light mode."""
    code = languages.code()
    if light() or quick():
        return {n: v for n, v in VOICES.items() if v[0].startswith(code) and n not in HUMAN}
    if code == "en":
        return {n: VOICES[n] for n in HUMAN}
    return {n: v for n, v in VOICES.items() if n in NATURAL or v[0].startswith("hi") and code == "hi"}


def light() -> bool:
    return settings.load()["light"]


def quick() -> bool:
    """You chose the simpler voice, which a slow laptop makes some ten times as fast. The hearing stays the good one."""
    return settings.load()["quick"] and languages.code() == "en"


def is_woman(name: str) -> bool:
    return name in WOMEN_BEFORE or name in VOICES and name not in MALE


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


def voice_name() -> str:
    """Your voice, or the nearest one there is for this language and mode."""
    if stand_in:
        return stand_in
    name = settings.load()["voice"] or os.environ.get("ULTRON_VOICE", "").strip().lower() or "michael"
    here = voices()
    if name in here:
        return name
    return next((n for n in here if (n not in MALE) == is_woman(name)), next(iter(here)))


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


def fingerprint(path: Path) -> str:
    """Of a file, or of a folder with everything in it."""
    if path.is_dir():
        inside = sorted((p.relative_to(path).as_posix(), p) for p in path.rglob("*") if p.is_file())
        return hashlib.sha256("".join(f"{name} {fingerprint(p)}\n" for name, p in inside).encode()).hexdigest()
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def same_parts(folder: Path) -> bool:
    """Whether a package that was packed anew holds the parts we know. Whatever else is in it is thrown away."""
    known = PARTS.get(folder.name)
    if not known or not all((folder / name).exists() and fingerprint(folder / name) == sha for name, sha in known.items()):
        return False
    for other in [p for p in folder.iterdir() if p.name not in known]:
        shutil.rmtree(other) if other.is_dir() else other.unlink()
    return True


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
            inner = name.removesuffix(".tar.bz2")
            exact = digest.hexdigest() == sha
            if not exact and inner not in PARTS:
                raise RuntimeError(f"{name} did not download correctly")
            if name.endswith(".tar.bz2"):
                with tarfile.open(file) as tar:
                    tar.extractall(tmp, filter="data")
                if not exact and not same_parts(Path(tmp) / inner):
                    raise RuntimeError(f"{name} did not download correctly")
                # Moved in one step at the end: a half-unpacked model never looks finished.
                shutil.move(Path(tmp) / inner, root / inner)
            else:
                shutil.move(file, root / name)
    shutil.rmtree(root / "sherpa-onnx-whisper-base.en", ignore_errors=True)  # used before, replaced by a better one
    (root / "nemo_en_titanet_small.onnx").unlink(missing_ok=True)
    progress(100)
