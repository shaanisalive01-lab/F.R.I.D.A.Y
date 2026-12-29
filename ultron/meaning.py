"""What a sentence means, as numbers: sentences that mean something similar get similar numbers. Used to pick the abilities
that fit a request, and to find things in your files, facts and old conversations when the words differ.

The model is all-MiniLM-L6-v2, a small one for English. It is computed here with numpy alone. The usual engine for it would be
larger than the model, and its library has the same name as the one the speech models bring along."""

from __future__ import annotations

import functools
import hashlib
import logging
import re
import sqlite3
import struct
import tarfile
import tempfile
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ultron import config, languages, settings

log = logging.getLogger(__name__)
URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
SHA = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
SIZE = 83178821
LAYERS, HEADS, WIDTH, LONGEST = 6, 12, 384, 256


def folder() -> Path:
    return config.HOME / "models" / "all-MiniLM-L6-v2"


# -- reading the model file: ONNX is a list of numbered fields --


def _number(data: memoryview, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, at
        shift += 7


def _fields(data: memoryview) -> Iterator[tuple[int, Any]]:
    at = 0
    while at < len(data):
        key, at = _number(data, at)
        kind = key & 7
        if kind == 0:
            value, at = _number(data, at)
        elif kind == 2:
            size, at = _number(data, at)
            value, at = data[at:at + size], at + size
        else:
            size = {1: 8, 5: 4}[kind]
            value, at = data[at:at + size], at + size
        yield key >> 3, value


def _tensors(file: Path) -> dict[str, Any]:
    """The weights by name. Large tables without a name of their own go by the step that uses them."""
    import numpy as np

    out: dict[str, Any] = {}
    uses: dict[str, str] = {}
    graph = next(v for n, v in _fields(memoryview(file.read_bytes())) if n == 7)
    for n, value in _fields(graph):
        if n == 5:  # a tensor
            dims, name, raw, kind = [], "", b"", 0
            for m, v in _fields(value):
                if m == 1:
                    dims += [v] if isinstance(v, int) else list(_packed(v))
                elif m == 2:
                    kind = v
                elif m == 8:
                    name = bytes(v).decode()
                elif m == 9:
                    raw = v
            if kind == 1 and len(raw):
                out[name] = np.frombuffer(raw, "<f4").reshape(dims)
        elif n == 1:  # a step
            inputs, step = [], ""
            for m, v in _fields(value):
                if m == 1:
                    inputs.append(bytes(v).decode())
                elif m == 3:
                    step = bytes(v).decode()
            for i in inputs:
                uses.setdefault(i, step)
    return {(uses.get(k, k).strip("/").replace("/", ".").replace(".MatMul", ".weight") if "::" in k else k): v for k, v in out.items()}


def _packed(data: memoryview) -> Iterator[int]:
    at = 0
    while at < len(data):
        value, at = _number(data, at)
        yield value


# -- words to numbers --


class Words:
    """The word pieces the model knows."""

    def __init__(self, file: Path) -> None:
        self.ids = {w: i for i, w in enumerate(file.read_text(encoding="utf-8").splitlines())}
        self.piece = functools.lru_cache(20000)(self._piece)

    def __call__(self, text: str) -> list[int]:
        text = unicodedata.normalize("NFD", text.lower())
        text = "".join(c for c in text if unicodedata.category(c) != "Mn")
        found = [i for word in re.findall(r"\w+|[^\w\s]", text.replace("_", " _ ")) for i in self.piece(word)]
        return [self.ids["[CLS]"], *found[:LONGEST - 2], self.ids["[SEP]"]]

    def _piece(self, word: str) -> tuple[int, ...]:
        out, at = [], 0
        while at < len(word):
            for end in range(len(word), at, -1):
                part = ("##" if at else "") + word[at:end]
                if part in self.ids:
                    out.append(self.ids[part])
                    at = end
                    break
            else:
                return (self.ids["[UNK]"],)
        return tuple(out)


def _gelu(x: Any) -> Any:
    """The exact curve; the error function comes from a well-known short formula (Abramowitz and Stegun 7.1.26)."""
    import numpy as np

    z = np.abs(x) * np.float32(0.70710678)
    k = 1 / (1 + np.float32(0.3275911) * z)
    tail = ((((np.float32(1.061405429) * k - np.float32(1.453152027)) * k + np.float32(1.421413741)) * k - np.float32(0.284496736)) * k + np.float32(0.254829592)) * k * np.exp(-z * z)
    return 0.5 * x * (1 + np.sign(x) * (1 - tail))


class Model:
    def __init__(self, where: Path) -> None:
        t = _tensors(where / "model.onnx")
        self.words = Words(where / "vocab.txt")
        self.t = t
        self.lock = threading.Lock()

    def __call__(self, texts: list[str]) -> Any:
        """A row of numbers for each text, all of length 1."""
        import numpy as np

        ids = [self.words(t) for t in texts]
        out = np.zeros((len(texts), WIDTH), np.float32)
        order = sorted(range(len(ids)), key=lambda i: len(ids[i]))
        for start in range(0, len(order), 16):  # similar lengths together, so little is wasted on filling up
            some = order[start:start + 16]
            longest = max(len(ids[i]) for i in some)
            table = np.zeros((len(some), longest), np.int64)
            mask = np.zeros((len(some), longest), np.float32)
            for row, i in enumerate(some):
                table[row, :len(ids[i])], mask[row, :len(ids[i])] = ids[i], 1
            out[some] = self._run(table, mask)
        return out

    def _run(self, ids: Any, mask: Any) -> Any:
        import numpy as np

        t, (many, long) = self.t, ids.shape

        def norm(x: Any, name: str) -> Any:
            x = x - x.mean(-1, keepdims=True)
            return x / np.sqrt((x * x).mean(-1, keepdims=True) + 1e-12) * t[f"{name}.weight"] + t[f"{name}.bias"]

        def through(x: Any, name: str) -> Any:
            return x @ t[f"{name}.weight"] + t[f"{name}.bias"]

        x = t["embeddings.word_embeddings.weight"][ids] + t["embeddings.position_embeddings.weight"][:long] + t["embeddings.token_type_embeddings.weight"][0]
        x = norm(x, "embeddings.LayerNorm")
        hide = (1 - mask)[:, None, None, :] * -1e9
        for n in range(LAYERS):
            at = f"encoder.layer.{n}"
            q, k, v = (through(x, f"{at}.attention.self.{part}").reshape(many, long, HEADS, -1).transpose(0, 2, 1, 3) for part in ("query", "key", "value"))
            a = q @ k.transpose(0, 1, 3, 2) / np.float32(np.sqrt(WIDTH / HEADS)) + hide
            a = np.exp(a - a.max(-1, keepdims=True))
            a /= a.sum(-1, keepdims=True)
            x = norm(x + through((a @ v).transpose(0, 2, 1, 3).reshape(many, long, WIDTH), f"{at}.attention.output.dense"), f"{at}.attention.output.LayerNorm")
            h = through(x, f"{at}.intermediate.dense")
            x = norm(x + through(_gelu(h), f"{at}.output.dense"), f"{at}.output.LayerNorm")
        x = (x * mask[..., None]).sum(1) / mask.sum(1, keepdims=True)
        return x / np.linalg.norm(x, axis=1, keepdims=True)


_model: Model | None = None
_loading = threading.Lock()


def ready() -> bool:
    return (folder() / "model.onnx").exists()


def model() -> Model | None:
    """None in light mode, while it isn't here, or in a light installation without numpy. Everything works without it, only less well."""
    global _model
    if settings.load()["light"] or languages.code() != "en":
        return None  # it only knows English
    with _loading:
        if not _model and ready():
            try:
                _model = Model(folder())
            except Exception as exc:
                log.warning("The meaning model couldn't start: %s", type(exc).__name__)
                return None
    return _model


def ensure(progress: Callable[[int], None] = lambda pct: None) -> None:
    """Fetch it once, and check it like every other model."""
    import shutil

    import httpx

    if ready():
        return
    folder().parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder().parent) as tmp:
        file, digest, done = Path(tmp) / "model.tar.gz", hashlib.sha256(), 0
        with httpx.stream("GET", URL, follow_redirects=True, timeout=30) as r, file.open("wb") as out:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 18):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(min(99, done * 100 // SIZE))
        if digest.hexdigest() != SHA:
            raise RuntimeError("The meaning model did not download correctly")
        with tarfile.open(file) as tar:
            tar.extractall(tmp, filter="data")
        shutil.move(Path(tmp) / "onnx", folder())


_known: dict[str, Any] = {}


def numbers(texts: list[str]) -> list[Any]:
    """The numbers for each text, kept for next time. Empty without the model."""
    m = model()
    if not m:
        return []
    new = [t for t in dict.fromkeys(texts) if t not in _known]
    if new:
        if len(_known) > 5000:
            _known.clear()
            new = list(dict.fromkeys(texts))
        _known.update(zip(new, m(new)))
    return [_known[t] for t in texts]


def closest(text: str, others: Iterable[str]) -> list[float]:
    """How near each of the others is in meaning, from -1 to 1. Empty without the model."""
    others = list(others)
    if not others or not (got := numbers([text, *others])):
        return []
    return [float(got[0] @ o) for o in got[1:]]


class Shelf:
    """The numbers for many texts, kept in a file, so they are worked out only once. The texts themselves are not in it."""

    def __init__(self, name: str) -> None:
        self.name = name

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        config.HOME.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(config.HOME / "meaning.db", timeout=20)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS numbers (shelf TEXT, mark BLOB, value BLOB, PRIMARY KEY (shelf, mark)) WITHOUT ROWID")
            with con:
                yield con
        finally:
            con.close()

    @staticmethod
    def _mark(text: str) -> bytes:
        return hashlib.sha1(text.encode("utf-8", "replace")).digest()

    def _stored(self) -> dict[bytes, bytes]:
        with self._db() as con:
            return dict(con.execute("SELECT mark, value FROM numbers WHERE shelf=?", (self.name,)).fetchall())

    def fill(self, texts: list[str], gently: bool = True) -> int:
        """Work out what is missing, and throw away what belongs to texts that are gone. Returns how many were new."""
        import numpy as np

        have, want = self._stored(), {self._mark(t): t for t in texts}
        if gone := [m for m in have if m not in want]:
            with self._db() as con:
                con.executemany("DELETE FROM numbers WHERE shelf=? AND mark=?", [(self.name, m) for m in gone])
        m = model()
        missing = [(k, t) for k, t in want.items() if k not in have]
        if not m or not missing:
            return 0
        for start in range(0, len(missing), 16):
            some, began = missing[start:start + 16], time.monotonic()
            values = m([t for _, t in some]).astype(np.float16)
            with self._db() as con:
                con.executemany("INSERT OR REPLACE INTO numbers VALUES (?,?,?)", [(self.name, k, v.tobytes()) for (k, _), v in zip(some, values)])
            if gently:  # it rests longer than it works: nobody is waiting for this
                time.sleep(2 * (time.monotonic() - began))
        return len(missing)

    def nearest(self, text: str, texts: list[str], many: int, least: float = 0.3) -> list[tuple[int, float]]:
        """(place in texts, how near) for the ones that fit best, among those already worked out."""
        import numpy as np

        mine = numbers([text])
        have = self._stored() if mine else {}
        places = [(i, have[k]) for i, t in enumerate(texts) if (k := self._mark(t)) in have]
        if not places:
            return []
        table = np.frombuffer(b"".join(v for _, v in places), np.float16).reshape(len(places), WIDTH).astype(np.float32)
        near = table @ mine[0]
        return [(places[i][0], float(near[i])) for i in np.argsort(-near)[:many] if near[i] >= least]

    def clear(self) -> None:
        with self._db() as con:
            con.execute("DELETE FROM numbers WHERE shelf=?", (self.name,))
