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

from ultron import config, settings

log = logging.getLogger(__name__)
_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
_KWS = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
_STT = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
# file: (release, bytes, sha256)
FILES = {
    "silero_vad.onnx": ("asr-models", 643854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    f"{_KWS}.tar.bz2": ("kws-models", 17626723, "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"),
    "wespeaker_en_voxceleb_resnet34_LM.onnx": (
        "speaker-recongition-models", 26530589, "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
    f"{_STT}.tar.bz2": ("asr-models", 488251891, "a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1"),
}
# name: (accent, bytes, sha256). Public-domain recordings, except alba (CC BY 4.0).
VOICES = {
    # male
    "norman": ("en_US", 67203672, "1f32065d480abe9abc7c7f91442125d0b34c1cc065d1e600466cac408eabf3b8"),
    "john": ("en_US", 67249181, "d90362cfa48e429d3096f644785184446145b6e38216f2eaf4c0601b8aad5a36"),
    "bryce": ("en_US", 67278133, "f35bb77ddecdf229798e850d1c77ded839d4179879be8b90da5f82e7beb538f2"),
    # female
    "kristin": ("en_US", 67259230, "c2206f572df2956c50b1ae3367eebce3853c663e890cba8048cd62b1e4dbe6c7"),
    "ljspeech": ("en_US", 67169893, "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba"),
    "cori": ("en_GB", 67257412, "49c9a5361bbdd95d7ca9687c4de11e5908481f65e7c7c368960df79949fdac2b"),
    "alba": ("en_GB", 67212349, "fcd45962906933eec4431d3688f7d74aaac8713c87c6717f91fd3b23463aa1a1"),
}


def voice_name() -> str:
    name = settings.load()["voice"] or os.environ.get("ULTRON_VOICE", "").strip().lower() or "norman"
    if name not in VOICES:
        log.warning("There is no voice called %r. Using norman; the others are %s", name, ", ".join(VOICES))
        return "norman"
    return name


def folder() -> Path:
    return config.HOME / "models"


def kws() -> Path:
    return folder() / _KWS


def stt() -> Path:
    return folder() / _STT


def tts() -> Path:
    name = voice_name()
    return folder() / f"vits-piper-{VOICES[name][0]}-{name}-medium"


def ensure(progress: Callable[[int], None] = lambda pct: None) -> None:
    """Fetch whatever is missing. progress gets 0-100 as it goes."""
    wanted = {**FILES, f"{tts().name}.tar.bz2": ("tts-models", *VOICES[voice_name()][1:])}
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
    progress(100)
