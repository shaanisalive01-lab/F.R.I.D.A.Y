"""Local memory: facts, contacts, reminders, action log and what suggestions you like."""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime, timedelta
from contextlib import contextmanager
from typing import Any

from ultron import config

log = logging.getLogger(__name__)
BACKUPS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, text TEXT UNIQUE, learned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, name TEXT COLLATE NOCASE UNIQUE, phone TEXT, email TEXT);
CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY, due REAL, text TEXT, kind TEXT, done INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS actions (ts REAL, tool TEXT, args TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS chat (ts REAL, user TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS calls (ts REAL, who TEXT, number TEXT, made INTEGER, summary TEXT, words TEXT);
CREATE TABLE IF NOT EXISTS notes (name TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS routines (name TEXT PRIMARY KEY, steps TEXT);
CREATE TABLE IF NOT EXISTS watches (id INTEGER PRIMARY KEY, kind TEXT, target TEXT, until TEXT, before TEXT, made REAL);
CREATE TABLE IF NOT EXISTS people (role TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY, ts REAL, said TEXT, meant TEXT, tool TEXT, args TEXT, times INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS habits (kind TEXT PRIMARY KEY, accepted INTEGER DEFAULT 0, misses INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ways (id INTEGER PRIMARY KEY AUTOINCREMENT, app TEXT, task TEXT, way TEXT);
CREATE TABLE IF NOT EXISTS board (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, picture INTEGER DEFAULT 0, done INTEGER DEFAULT 0, place INTEGER);
"""


_prepared: set[tuple[str, int]] = set()  # databases whose tables are known to be there


def _prepare(con: sqlite3.Connection) -> None:
    """All tables in one go: one by one, each is a separate wait for the disk, which adds up on Windows."""
    con.executescript(f"BEGIN;{SCHEMA}COMMIT;")
    for table, column in (("facts", "learned INTEGER DEFAULT 0"), ("reminders", "every TEXT DEFAULT ''")):  # from before these were there
        if not any(c["name"] == column.split()[0] for c in con.execute(f"PRAGMA table_info({table})")):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


@contextmanager
def _db():
    file = config.HOME / "ultron.db"
    mark = (str(file), len(SCHEMA))  # other parts of Ultron add their tables when they are loaded
    new = mark not in _prepared or not file.exists()
    if new:
        config.HOME.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(file, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        if new:
            _prepare(con)
            _prepared.add(mark)
        with con:
            yield con
    finally:
        con.close()


def _backups() -> list[Any]:
    """The copies of the database, the newest first."""
    return sorted(config.HOME.glob("ultron-*.backup"), reverse=True)


def drop_backups() -> None:
    """What you want forgotten must not live on in a copy."""
    for f in (*_backups(), config.HOME / "ultron.damaged"):
        f.unlink(missing_ok=True)


def _sound(file: Any) -> bool:
    try:
        con = sqlite3.connect(file, timeout=1)
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.OperationalError:  # busy or not readable right now: that is no damage
        return True
    except sqlite3.DatabaseError:
        return False


def look_after() -> None:
    """When Ultron starts: put a broken database aside for the newest good copy, and make one copy a day."""
    file = config.HOME / "ultron.db"
    if not file.exists():
        return
    if not _sound(file):
        _prepared.clear()
        good = next((b for b in _backups() if _sound(b)), None)
        log.warning("The memory was damaged, so I went back to %s", "the last copy" if good else "an empty one")
        for part in ("-wal", "-shm", "-journal"):
            file.with_name(file.name + part).unlink(missing_ok=True)
        file.replace(config.HOME / "ultron.damaged")
        if good:
            file.write_bytes(good.read_bytes())
        return
    copy = config.HOME / f"ultron-{time.strftime('%Y-%m-%d')}.backup"
    if not copy.exists():
        tmp = copy.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        old, new = sqlite3.connect(file), sqlite3.connect(tmp)
        try:
            old.backup(new)  # also right while something is being written, which copying the file isn't
        finally:
            old.close()
            new.close()
        tmp.replace(copy)
    for f in _backups()[BACKUPS:]:
        f.unlink(missing_ok=True)


def query(sql: str, *args: Any) -> list[dict[str, Any]]:
    with _db() as con:
        return [dict(r) for r in con.execute(sql, args)]


def run(sql: str, *args: Any) -> int:
    """Execute a write; returns the new row id for INSERT, else the rows changed."""
    with _db() as con:
        cur = con.execute(sql, args)
        return (cur.lastrowid or 0) if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


def find_contacts(name: str) -> list[dict[str, Any]]:
    """An exact name wins; otherwise everyone with a name part starting with it; otherwise who it sounds like.
    "my brother" is whoever you said that is."""
    from ultron import people

    want = (people.who(name) or name).strip().lower()
    if not want:
        return []
    everyone = query("SELECT * FROM contacts ORDER BY name")
    exact = [c for c in everyone if c["name"].lower() == want]
    return exact or [c for c in everyone if any(p.startswith(want) for p in c["name"].lower().split())] or people.heard_as(want, everyone)


def add_reminder(text: str, due: float, kind: str = "reminder", every: str = "") -> int:
    return run("INSERT INTO reminders (due, text, kind, every) VALUES (?,?,?,?)", due, text, kind, every)


EVERY = {"hour": timedelta(hours=1), "day": timedelta(days=1), "weekday": timedelta(days=1), "week": timedelta(days=7)}


def next_time(due: float, every: str) -> float:
    """The first time after now. In local time, so eight o'clock stays eight o'clock when the clocks change."""
    then = datetime.fromtimestamp(due)
    while then.timestamp() <= time.time() or (every == "weekday" and then.weekday() > 4):
        then += EVERY[every]
    return then.timestamp()


def take_due() -> list[dict[str, Any]]:
    due = query("SELECT * FROM reminders WHERE done=0 AND due<=? ORDER BY due", time.time())
    for r in due:
        run("UPDATE reminders SET done=1 WHERE id=?", r["id"])
        if r["every"] in EVERY:
            add_reminder(r["text"], next_time(r["due"], r["every"]), r["kind"], r["every"])
    return due


def note(name: str, value: str | None = None) -> str | None:
    """Remember one small thing by name; without a value, read it."""
    if value is not None:
        run("INSERT OR REPLACE INTO notes VALUES (?,?)", name, value)
        return value
    rows = query("SELECT value FROM notes WHERE name=?", name)
    return rows[0]["value"] if rows else None


def save_chat(user: str, answer: str) -> None:
    run("INSERT INTO chat VALUES (?,?,?)", time.time(), user, answer)
    run("DELETE FROM chat WHERE ts < (SELECT ts FROM chat ORDER BY ts DESC LIMIT 1 OFFSET 2000)")


def recent_chat() -> list[dict[str, Any]]:
    """The last few exchanges from the past day, so a restart doesn't lose the thread."""
    rows = query("SELECT user, answer FROM chat WHERE ts > ? ORDER BY ts DESC LIMIT 10", time.time() - 86400)
    return rows[::-1]


def record_habit(kind: str, accepted: bool) -> None:
    run("INSERT OR IGNORE INTO habits (kind) VALUES (?)", kind)
    if accepted:
        run("UPDATE habits SET accepted=accepted+1, misses=0 WHERE kind=?", kind)
    else:
        run("UPDATE habits SET misses=misses+1 WHERE kind=?", kind)


def is_unwanted(kind: str) -> bool:
    """Turned down or ignored three times in a row: stop offering it."""
    rows = query("SELECT misses FROM habits WHERE kind=?", kind)
    return bool(rows) and rows[0]["misses"] >= 3
