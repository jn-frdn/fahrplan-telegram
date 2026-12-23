"""Where 🚆 Trip keeps a person's ⭐ favourites and 🕘 recent places.

One row per person (Telegram ID) in the bot's SQLite database (``SqlLists``), the lists as
JSON::

    {
      "favourites": [{"label": "Gym", "place": {"id": …, "name": …, "lat": …, "lon": …}}],
      "recent": [{"label": "🚏 Bielefeld, Jahnplatz", "place": {…}}],
      "stops": [{"label": "🚏 Bielefeld, Jahnplatz", "place": {…}}],
      "home": [{…}], "work": [{…}]
    }

``stops`` are saved in 🚏 Departures; ``home`` and ``work`` have one entry or none. Rows
written before a list existed load with an empty one.

Every change reads the row again, applies the change and writes it back only if it's
unchanged since (a version number); on a clash it's tried once more.
"""

import json
import logging
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")
Lists = dict[str, list[dict[str, Any]]]
ATTEMPTS = 2


class ListsError(RuntimeError):
    """The lists couldn't be saved. The message is safe to show and log."""


class PlaceLists(Protocol):
    def load(self) -> Lists: ...
    def update(self, change: Callable[[Lists], None]) -> None: ...


def _empty() -> Lists:
    return {"favourites": [], "recent": [], "stops": [], "home": [], "work": []}


def _clean(data: Any) -> Lists:
    """Only well-formed entries: {"label": str, "place": {"id", "name", "lat", "lon"}}."""
    result = _empty()
    if not isinstance(data, dict):
        return result
    for key, items in result.items():
        for item in data.get(key) or []:
            place = item.get("place") if isinstance(item, dict) else None
            if (
                isinstance(place, dict)
                and isinstance(item.get("label"), str)
                and all(k in place for k in ("id", "name", "lat", "lon"))
            ):
                items.append({"label": item["label"], "place": place})
    return result


class MemoryLists:
    """Kept in memory only (tests, or no database)."""

    def __init__(self) -> None:
        self._data = _empty()

    def load(self) -> Lists:
        return json.loads(json.dumps(self._data))  # type: ignore[no-any-return]

    def update(self, change: Callable[[Lists], None]) -> None:
        data = self.load()
        change(data)
        self._data = _clean(data)


class SqlLists:
    """One row per person in a database (the bot's SQLite).

    Table ``trip_places``: ``person``, ``data`` (the JSON above), ``version``. A change
    reads the row, applies the change and writes it only if ``version`` is unchanged
    since (so two updates or a hand edit can't overwrite each other); on a clash it's
    tried once more. Each call opens its own short connection.
    """

    def __init__(
        self,
        connect: Callable[[], Any],
        person: str,
        *,
        errors: tuple[type[Exception], ...],
        placeholder: str = "%s",
    ) -> None:
        self._connect = connect
        self._person = person
        self._errors: tuple[type[Exception], ...] = (*errors, ValueError)
        self._p = placeholder
        self._ready = False

    def _sql(self, query: str) -> str:
        return query.replace("?", self._p)

    def _run(self, work: Callable[[Any], T]) -> T:
        connection = self._connect()
        try:
            cursor = connection.cursor()
            if not self._ready:
                cursor.execute(SCHEMA)
                self._ready = True
            result = work(cursor)
            connection.commit()
            return result
        finally:
            connection.close()

    def _read(self, cursor: Any) -> tuple[Lists, int | None]:
        cursor.execute(self._sql(SELECT), (self._person,))
        row = cursor.fetchone()
        if row is None:
            return _empty(), None
        return _clean(json.loads(row[0])), int(row[1])

    def load(self) -> Lists:
        try:
            data, _ = self._run(self._read)
        except self._errors as e:
            log.warning("Trip places: couldn't read them from the database (%s)", type(e).__name__)
            return _empty()
        return data

    def update(self, change: Callable[[Lists], None]) -> None:
        def attempt(cursor: Any) -> bool:
            data, version = self._read(cursor)
            change(data)
            text = json.dumps(_clean(data), ensure_ascii=False)
            if version is None:
                cursor.execute(self._sql(INSERT), (self._person, text))
            else:
                cursor.execute(self._sql(UPDATE), (text, self._person, version))
            return bool(cursor.rowcount == 1)

        for _ in range(ATTEMPTS):
            try:
                if self._run(attempt):
                    return
            except self._errors as e:
                log.warning("Trip places: couldn't save them (%s)", type(e).__name__)
                raise ListsError("couldn't save to the database") from None
        raise ListsError("the places changed at the same time; try again")


SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_places (
    person TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0
)
"""
SELECT = "SELECT data, version FROM trip_places WHERE person = ?"
INSERT = "INSERT INTO trip_places (person, data) VALUES (?, ?) ON CONFLICT (person) DO NOTHING"
UPDATE = "UPDATE trip_places SET data = ?, version = version + 1 WHERE person = ? AND version = ?"
