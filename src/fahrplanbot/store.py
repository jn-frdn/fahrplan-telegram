"""The bot's SQLite database: who may use it, each person's small state, their places.

Tables: ``users`` (Telegram ID, status: pending / allowed / blocked, the day last seen;
never names), ``meta`` (per person: language, the trip being planned, the
Deutschlandticket switch), ``trip_places`` (favourites and recent places, see
place_lists.py), ``jobs`` (followed connections and regular trips, see reminders.py) and
``sent`` (IDs, never texts, of the bot's messages to delete later, see
tidy.py). ``usage`` holds daily totals, never who (stats.py). Each call opens its own
short connection, so the bot's worker threads can share one ``Store``.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from fahrplanbot.place_lists import SqlLists

Status = Literal["pending", "allowed", "blocked"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    status TEXT NOT NULL,
    seen TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta (
    user INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user, key)
);
CREATE TABLE IF NOT EXISTS trip_places (
    person TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sent (
    user INTEGER NOT NULL,
    message INTEGER NOT NULL,
    kind TEXT NOT NULL,
    at TEXT NOT NULL,
    PRIMARY KEY (user, message)
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user INTEGER NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL,
    due REAL,
    version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jobs_due ON jobs (due);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    what TEXT NOT NULL,
    n INTEGER NOT NULL,
    PRIMARY KEY (day, what)
);
"""
JOB_COLUMNS = "id, user, kind, data, due, version"


@dataclass(frozen=True, slots=True)
class User:
    id: int
    status: Status
    seen: str  # ISO day, e.g. "2026-12-22"


@dataclass(frozen=True, slots=True)
class Sent:
    user: int
    message: int
    kind: str  # see tidy.py
    at: datetime


@dataclass(frozen=True, slots=True)
class Job:
    id: int
    user: int
    kind: str  # see reminders.py
    data: dict[str, Any]
    due: float | None  # when to look at it next (Unix time); None: never
    version: int


def _job(row: Any) -> Job:
    return Job(int(row[0]), int(row[1]), str(row[2]), json.loads(row[3]), row[4], int(row[5]))


class Store:
    def __init__(self, path: Path) -> None:
        self._path = path
        had_names = False
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
            if "name" in columns:  # version 1 kept Telegram names: not any more
                db.execute("ALTER TABLE users DROP COLUMN name")
                had_names = True
            if "seen" not in columns:
                db.execute("ALTER TABLE users ADD COLUMN seen TEXT NOT NULL DEFAULT ''")
                db.execute("UPDATE users SET seen = ?", (date.today().isoformat(),))

        if had_names:  # rewrite the file, so the old names are really gone
            with closing(self.connect()) as db:
                db.execute("VACUUM")
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=10)
        db.execute("PRAGMA secure_delete = ON")  # deleted data is overwritten, not just unlinked
        return db

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with closing(self.connect()) as db, db:
            yield db

    # -- users ---------------------------------------------------------------------------

    def user(self, user_id: int) -> User | None:
        with self._db() as db:
            row = db.execute("SELECT id, status, seen FROM users WHERE id = ?", (user_id,))
            found = row.fetchone()
        return User(int(found[0]), found[1], str(found[2])) if found else None

    def users(self, status: Status) -> list[User]:
        with self._db() as db:
            rows = db.execute(
                "SELECT id, status, seen FROM users WHERE status = ? ORDER BY id", (status,)
            ).fetchall()
        return [User(int(r[0]), r[1], str(r[2])) for r in rows]

    def count_users(self, status: Status) -> int:
        with self._db() as db:
            row = db.execute("SELECT COUNT(*) FROM users WHERE status = ?", (status,))
            return int(row.fetchone()[0])

    def set_user(self, user_id: int, status: Status, seen: date) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO users (id, status, seen) VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET status = excluded.status, seen = excluded.seen",
                (user_id, status, seen.isoformat()),
            )

    def seen(self, user_id: int, day: date) -> None:
        """Notes the day someone last used the bot (inactive people's data gets deleted)."""
        with self._db() as db:
            db.execute(
                "UPDATE users SET seen = ? WHERE id = ? AND seen <> ?",
                (day.isoformat(), user_id, day.isoformat()),
            )

    def set_status(self, user_id: int, status: Status) -> bool:
        with self._db() as db:
            changed = db.execute("UPDATE users SET status = ? WHERE id = ?", (status, user_id))
            return changed.rowcount == 1

    # -- one person's data ----------------------------------------------------------------

    def person(self, user_id: int) -> "PersonStore":
        return PersonStore(self, user_id)

    def places(self, user_id: int) -> SqlLists:
        return SqlLists(self.connect, str(user_id), errors=(sqlite3.Error,), placeholder="?")

    def get_meta(self, user_id: int, key: str) -> str | None:
        with self._db() as db:
            row = db.execute(
                "SELECT value FROM meta WHERE user = ? AND key = ?", (user_id, key)
            ).fetchone()
        return str(row[0]) if row else None

    def set_meta(self, user_id: int, key: str, value: str) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO meta (user, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT (user, key) DO UPDATE SET value = excluded.value",
                (user_id, key, value),
            )

    def delete_meta(self, user_id: int, key: str) -> None:
        with self._db() as db:
            db.execute("DELETE FROM meta WHERE user = ? AND key = ?", (user_id, key))

    def forget(self, user_id: int, *, keep_access: bool) -> None:
        """Everything about a person; with ``keep_access`` their row in ``users`` (ID, status,
        day) stays, so an allow list still knows them."""
        with self._db() as db:
            self._forget(db, user_id, keep_access=keep_access)

    @staticmethod
    def _forget(db: sqlite3.Connection, user_id: int, *, keep_access: bool) -> None:
        db.execute("DELETE FROM meta WHERE user = ?", (user_id,))
        db.execute("DELETE FROM trip_places WHERE person = ?", (str(user_id),))
        db.execute("DELETE FROM sent WHERE user = ?", (user_id,))
        db.execute("DELETE FROM jobs WHERE user = ?", (user_id,))
        if not keep_access:
            db.execute("DELETE FROM users WHERE id = ? AND status <> 'blocked'", (user_id,))

    # -- followed connections and regular trips (reminders.py) --------------------------------

    def add_job(self, user_id: int, kind: str, data: dict[str, Any], due: float | None) -> Job:
        with self._db() as db:
            row = db.execute(
                "INSERT INTO jobs (user, kind, data, due) VALUES (?, ?, ?, ?)",
                (user_id, kind, json.dumps(data), due),
            )
            return Job(int(row.lastrowid or 0), user_id, kind, data, due, 0)

    def jobs(self, user_id: int, kind: str) -> list[Job]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {JOB_COLUMNS} FROM jobs WHERE user = ? AND kind = ? ORDER BY id",  # noqa: S608
                (user_id, kind),
            ).fetchall()
        return [_job(row) for row in rows]

    def job(self, user_id: int, job_id: int) -> Job | None:
        """One of this person's jobs (never someone else's)."""
        with self._db() as db:
            row = db.execute(
                f"SELECT {JOB_COLUMNS} FROM jobs WHERE user = ? AND id = ?",  # noqa: S608
                (user_id, job_id),
            ).fetchone()
        return _job(row) if row else None

    def due_jobs(self, now: float) -> list[Job]:
        with self._db() as db:
            rows = db.execute(
                f"SELECT {JOB_COLUMNS} FROM jobs WHERE due <= ? ORDER BY due",  # noqa: S608
                (now,),
            ).fetchall()
        return [_job(row) for row in rows]

    def save_job(self, job: Job, data: dict[str, Any], due: float | None) -> Job | None:
        """The job as saved, or None if it was changed or deleted since ``job`` was read."""
        with self._db() as db:
            changed = db.execute(
                "UPDATE jobs SET data = ?, due = ?, version = version + 1 "
                "WHERE id = ? AND version = ?",
                (json.dumps(data), due, job.id, job.version),
            )
            if changed.rowcount != 1:
                return None
        return Job(job.id, job.user, job.kind, data, due, job.version + 1)

    def delete_job(self, job: Job) -> None:
        with self._db() as db:
            db.execute("DELETE FROM jobs WHERE id = ?", (job.id,))

    def delete_jobs(self, user_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM jobs WHERE user = ?", (user_id,))

    def inactive_with_jobs(self, before: date, kind: str) -> list[int]:
        """People ``expire_people`` is about to forget who have a job of this kind."""
        with self._db() as db:
            rows = db.execute(
                "SELECT DISTINCT users.id FROM users JOIN jobs ON jobs.user = users.id "
                "WHERE users.seen < ? AND users.status = 'allowed' AND jobs.kind = ?",
                (before.isoformat(), kind),
            ).fetchall()
        return [int(row[0]) for row in rows]

    # -- totals for the admin (stats.py) ------------------------------------------------------

    def count(self, what: str, day: date) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO usage (day, what, n) VALUES (?, ?, 1) "
                "ON CONFLICT (day, what) DO UPDATE SET n = n + 1",
                (day.isoformat(), what),
            )

    def usage(self, since: date) -> dict[str, int]:
        """The totals from ``since`` on."""
        with self._db() as db:
            rows = db.execute(
                "SELECT what, SUM(n) FROM usage WHERE day >= ? GROUP BY what", (since.isoformat(),)
            ).fetchall()
        return {str(what): int(n) for what, n in rows}

    def expire_usage(self, before: date) -> None:
        with self._db() as db:
            db.execute("DELETE FROM usage WHERE day < ?", (before.isoformat(),))

    def count_active(self, since: date) -> int:
        """How many allowed people used the bot on ``since`` or later."""
        with self._db() as db:
            row = db.execute(
                "SELECT COUNT(*) FROM users WHERE status = 'allowed' AND seen >= ?",
                (since.isoformat(),),
            )
            return int(row.fetchone()[0])

    def count_jobs(self, kind: str) -> int:
        with self._db() as db:
            row = db.execute("SELECT COUNT(*) FROM jobs WHERE kind = ?", (kind,))
            return int(row.fetchone()[0])

    def size(self) -> int:
        """The database's size in bytes."""
        with self._db() as db:
            pages = int(db.execute("PRAGMA page_count").fetchone()[0])
            return pages * int(db.execute("PRAGMA page_size").fetchone()[0])

    # -- messages to delete later (tidy.py) -------------------------------------------------

    def track(self, user_id: int, message_id: int, kind: str, at: datetime) -> None:
        """Remembers a message; one that's known already keeps its time."""
        with self._db() as db:
            db.execute(
                "INSERT INTO sent (user, message, kind, at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (user, message) DO UPDATE SET kind = excluded.kind",
                (user_id, message_id, kind, at.isoformat()),
            )

    def untrack(self, user_id: int, message_id: int) -> None:
        with self._db() as db:
            db.execute("DELETE FROM sent WHERE user = ? AND message = ?", (user_id, message_id))

    def tracked(self, user_id: int | None = None) -> list[Sent]:
        """One person's messages, or everyone's, oldest first."""
        with self._db() as db:
            rows = db.execute(
                "SELECT user, message, kind, at FROM sent WHERE ? IS NULL OR user = ? "
                "ORDER BY message",
                (user_id, user_id),
            ).fetchall()
        return [Sent(int(r[0]), int(r[1]), str(r[2]), datetime.fromisoformat(r[3])) for r in rows]

    def expire_people(self, before: date, *, keep_access: bool) -> int:
        """Forgets everyone last seen before ``before``. Pending requests go entirely; with
        ``keep_access`` allowed people keep their row. Blocked rows (ID only) stay. Returns
        the number of rows deleted."""
        with self._db() as db:
            start = db.total_changes
            rows = db.execute(
                "SELECT id, status FROM users WHERE seen < ?", (before.isoformat(),)
            ).fetchall()
            for user_id, status in rows:
                self._forget(db, int(user_id), keep_access=keep_access and status == "allowed")
            return db.total_changes - start

    def expire_trips(self, key: str, before: datetime) -> int:
        """Deletes trips (meta ``key``, JSON with an ISO "at") saved before ``before``."""
        removed = 0
        with self._db() as db:
            for user_id, value in db.execute(
                "SELECT user, value FROM meta WHERE key = ?", (key,)
            ).fetchall():
                try:
                    at = datetime.fromisoformat(str(json.loads(value)["at"]))
                    old = at < before
                except (ValueError, KeyError, TypeError):
                    old = True  # unreadable: nothing to keep
                if old:
                    removed += db.execute(  # the same value: not one saved just now
                        "DELETE FROM meta WHERE user = ? AND key = ? AND value = ?",
                        (user_id, key, value),
                    ).rowcount
        return removed


class PersonStore:
    """One person's meta, as the trip planner wants it."""

    def __init__(self, store: Store, user_id: int) -> None:
        self._store = store
        self._user = user_id

    def get_meta(self, key: str) -> str | None:
        return self._store.get_meta(self._user, key)

    def set_meta(self, key: str, value: str) -> None:
        self._store.set_meta(self._user, key, value)

    def delete_meta(self, key: str) -> None:
        self._store.delete_meta(self._user, key)
