"""Ask your own files. Text from the folders you choose is kept in a local index; only the few
passages that match a question go to the AI model."""

from __future__ import annotations

import html
import logging
import os
import re
import sqlite3
import threading
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from ultron import config, meaning, settings, system
from ultron.tools import ToolError, tool

log = logging.getLogger(__name__)
KINDS = {".pdf", ".docx", ".pptx", ".txt", ".md", ".rtf", ".html", ".htm", ".csv"}
BIGGEST = 40_000_000
MOST_FILES = 20_000
PIECE = 900  # characters
SKIP = re.compile(r"^[.~$]|^(?:node_modules|__pycache__|venv|appdata|windows|program files.*|\$recycle\.bin)$", re.I)
PRIVATE = re.compile(r"password|passwd|secret|credential|recovery.?(?:code|key)|seed.?phrase|private.?key", re.I)
COMMON = set("a an the of to in on for and or is are was were be been do does did what which who whom whose when where why how my your our me i you it its "
             "this that these those about say said says tell from with by as at notes note file files document documents pdf according find search".split())
SHELF = meaning.Shelf("files")
MOST_PIECES = 20_000  # by meaning; words are searched in all of them
_busy = threading.Lock()
_again = threading.Event()
status = {"files": 0, "working": False}


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    config.HOME.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.HOME / "files.db", timeout=20)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS seen (path TEXT PRIMARY KEY, changed REAL, size INTEGER)")
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS pieces USING fts5(path UNINDEXED, page UNINDEXED, name, text, tokenize='porter unicode61')")
        with con:
            yield con
    finally:
        con.close()


# -- reading files -------------------------------------------------------------


def _xml_text(z: zipfile.ZipFile, name: str) -> str:
    if z.getinfo(name).file_size > 60_000_000:  # a tiny file that unpacks to something huge
        return ""
    out = []
    with z.open(name) as f:
        for _, e in ElementTree.iterparse(f):
            tag = e.tag.rsplit("}", 1)[-1]
            if tag == "t" and e.text:
                out.append(e.text)
            elif tag == "p":
                out.append("\n")
            e.clear()
    return "".join(out)


def read(path: Path) -> list[tuple[str, str]]:
    """(page or slide, text) for each part of a document."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            return []
        return [(f"page {i}", p.extract_text() or "") for i, p in enumerate(reader.pages[:600], 1)]
    if kind == ".docx":
        with zipfile.ZipFile(path) as z:
            return [("", _xml_text(z, "word/document.xml"))]
    if kind == ".pptx":
        with zipfile.ZipFile(path) as z:
            slides = sorted((int(m[1]), n) for n in z.namelist() if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)))
            return [(f"slide {i}", _xml_text(z, n)) for i, n in slides[:600]]
    raw = path.read_bytes()[:5_000_000]
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
    if kind in (".html", ".htm"):
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", text)))
    elif kind == ".rtf":
        text = re.sub(r"\\'[0-9a-f]{2}|\\[a-z]+-?\d* ?|[{}]", " ", text)
    return [("", text)]


def pieces(text: str) -> Iterator[str]:
    """Overlapping passages that begin and end between words."""
    text = re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\s*\n\s*", "\n", text)).strip()
    at = 0
    while at < len(text):
        end = min(len(text), at + PIECE)
        if end < len(text):
            cut = max(text.rfind("\n", at + PIECE // 2, end), text.rfind(". ", at + PIECE // 2, end) + 1, text.rfind(" ", at + PIECE // 2, end))
            end = cut if cut > at else end
        yield text[at:end].strip()
        at = end if end == len(text) else max(at + 1, end - 120)


# -- the index -------------------------------------------------------------------


def folders() -> list[Path]:
    return [Path(f) for f in settings.load()["folders"]]


def _candidates() -> Iterator[os.DirEntry]:
    count, stack = 0, folders()
    while stack:
        here = stack.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for e in entries:
            try:
                if SKIP.search(e.name) or e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                    continue
                if e.is_dir():
                    stack.append(Path(e.path))
                elif Path(e.name).suffix.lower() in KINDS and not PRIVATE.search(e.name):
                    s = e.stat()
                    if getattr(s, "st_file_attributes", 0) & 0x400000:  # only in the cloud: reading would download it
                        continue
                    if s.st_size <= BIGGEST:
                        count += 1
                        yield e
                        if count >= MOST_FILES:
                            log.warning("More than %d files: the rest are left out", MOST_FILES)
                            return
            except OSError:
                continue


def refresh() -> int:
    """Take in new and changed files, and forget ones that are gone. Returns how many are known."""
    _again.set()  # a pass that is under way goes round once more, for folders added since
    while _again.is_set() and _busy.acquire(blocking=False):
        status["working"] = True
        try:
            while _again.is_set():
                _again.clear()
                _pass()
        finally:
            status["working"] = False
            _busy.release()
    return status["files"]


def _pass() -> None:
    with _db() as con:
        known = {p: (c, s) for p, c, s in con.execute("SELECT * FROM seen")}
    found = set()
    for e in _candidates():
        s = e.stat()
        found.add(e.path)
        if known.get(e.path) == (s.st_mtime, s.st_size):
            continue
        try:
            parts = read(Path(e.path))
        except OSError:  # open in Word, perhaps: keep what we had and try again next time
            continue
        except Exception as exc:
            log.info("Couldn't read %s: %s", Path(e.path).suffix, type(exc).__name__)
            parts = []
        rows = [(e.path, where, Path(e.path).stem, p) for where, text in parts for p in pieces(text) if p]
        with _db() as con:
            con.execute("DELETE FROM pieces WHERE path=?", (e.path,))
            con.executemany("INSERT INTO pieces VALUES (?,?,?,?)", rows)
            con.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?)", (e.path, s.st_mtime, s.st_size))
        status["files"] = len(found)
    gone = set(known) - found
    if gone:
        with _db() as con:
            con.executemany("DELETE FROM pieces WHERE path=?", [(p,) for p in gone])
            con.executemany("DELETE FROM seen WHERE path=?", [(p,) for p in gone])
    status["files"] = len(found)


def keep_fresh() -> None:
    """Runs in the background while Ultron does."""
    while True:
        try:
            if folders() or (config.HOME / "files.db").exists():
                refresh()
                with _db() as con:
                    texts = [t for (t,) in con.execute("SELECT text FROM pieces LIMIT ?", (MOST_PIECES,))]
                SHELF.fill(texts)
        except Exception:
            log.exception("Couldn't update the file index")
        time.sleep(settings.pace(600))


def search(question: str, limit: int = 6) -> list[dict[str, Any]]:
    # Not \w: it would cut Hindi words at every vowel sign.
    words = [w for w in re.findall(r"[^\s.,;:!?\"'()\[\]{}<>/\\।…-]+", question.lower()) if w not in COMMON and len(w) > 1]
    with _db() as con:
        rows = [] if not words else con.execute("SELECT path, page, text, bm25(pieces, 0, 0, 4, 1) FROM pieces WHERE pieces MATCH ? ORDER BY 4 LIMIT 40",
                           (" OR ".join(f'"{w}"' for w in dict.fromkeys(words)),)).fetchall()
        every = con.execute("SELECT path, page, text FROM pieces LIMIT ?", (MOST_PIECES,)).fetchall() if meaning.model() else []
    rows = _together([tuple(r[:3]) for r in rows], [every[i] for i, _ in SHELF.nearest(question, [r[2] for r in every], 20, 0.25)])
    inside = [str(f) for f in folders()]
    out: list[dict[str, Any]] = []
    for path, page, text in rows:
        same = sum(r["path"] == path for r in out)
        if same < 3 and any(_within(path, f) for f in inside):  # a folder you removed stops counting at once
            out.append({"path": path, "page": page, "text": text})
        if len(out) == limit:
            break
    return out


def _together(by_words: list[Any], by_meaning: list[Any]) -> list[Any]:
    """What is high on either list comes first, and what is on both before that."""
    points: dict[Any, float] = {}
    for found in (by_words, by_meaning):
        for place, row in enumerate(found):
            points[row] = points.get(row, 0.0) + 1 / (20 + place)
    return sorted(points, key=lambda r: -points[r])


def _within(path: str, folder: str) -> bool:
    try:
        return Path(path).is_relative_to(folder)
    except ValueError:
        return False


# -- tools -----------------------------------------------------------------------


@tool("Search the user's own files (notes, PDFs, documents) for an answer. query is the key words. Say which file the answer came from.",
      {"query": "string"}, untrusted=True)
def search_files(query: str) -> str:
    if not folders():
        raise ToolError("I don't know where your files are yet. Right-click my tray icon, choose My files, and add a folder.")
    hits = search(query)
    if not hits:
        return "Still reading the files; try again in a minute." if status["working"] else "Nothing in the files matches that."
    return "\n\n".join(f"[{Path(h['path']).name}{', ' + h['page'] if h['page'] else ''}]\n{h['text']}" for h in hits)


@tool("Open one of the user's files by name, from the folders they chose.", {"name": "string"}, effect=True)
def open_file(name: str) -> str:
    with _db() as con:
        paths = [p for (p,) in con.execute("SELECT path FROM seen")]
    paths = [p for p in paths if any(_within(p, str(f)) for f in folders())]
    want = name.lower().strip()
    exact = [p for p in paths if want in (Path(p).name.lower(), Path(p).stem.lower())]
    near = exact or [p for p in paths if all(w in Path(p).name.lower() for w in re.findall(r"\w+", want))]
    if not near:
        raise ToolError(f"I can't find a file called {name}.")
    if len(near) > 1 and not exact:
        raise ToolError(f"Which one: {', '.join(Path(p).name for p in near[:4])}?")
    path = Path(near[0])
    if path.suffix.lower() not in KINDS or not path.exists():
        raise ToolError("That file isn't there any more.")
    system.open_link(str(path))
    return f"Opening {path.name}."
