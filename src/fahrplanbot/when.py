"""Typed times: a fixed small grammar, no free phrasing.

``18:30`` / ``18.30`` / ``18 Uhr`` (leave then), ``an 18:30`` / ``arrive 18:30`` /
``bis 18:30`` (arrive by), with ``heute``, ``morgen``, ``übermorgen``, a weekday (``Fr``,
``Freitag``, ``fri``) or a date (``24.12.``, ``24.12.2027``); ``in 20 min`` / ``in 2 h``;
``jetzt`` / ``now``. Greek too: ``άφιξη 18:30``, ``στις 9:00``, ``αύριο``, ``Παρ``,
``σε 20 λεπτά``, ``τώρα``. Accents don't matter (folded away before matching).
"""

import re
import unicodedata
from datetime import date, datetime, timedelta

from fahrplanbot.transit import BERLIN

ARRIVE = (
    "an ",
    "ankunft ",
    "arrive by ",
    "arrive ",
    "arr ",
    "bis ",
    "αφιξη εως ",
    "αφιξη ",
    "εως ",
)
LEAVE = ("ab ", "abfahrt ", "um ", "leave at ", "leave ", "dep ", "at ", "αναχωρηση ", "στις ")
_WEEKDAYS = (
    ("mo", "montag", "mon", "monday"),
    ("di", "dienstag", "tue", "tuesday"),
    ("mi", "mittwoch", "wed", "wednesday"),
    ("do", "donnerstag", "thu", "thursday"),
    ("fr", "freitag", "fri", "friday"),
    ("sa", "samstag", "sat", "saturday"),
    ("so", "sonntag", "sun", "sunday"),
)
WEEKDAY_WORDS: tuple[tuple[str, ...], ...] = tuple(
    (*words, *greek)
    for words, greek in zip(
        _WEEKDAYS,
        (
            ("δευ", "δευτερα"),
            ("τρι", "τριτη"),
            ("τετ", "τεταρτη"),
            ("πεμ", "πεμπτη"),
            ("παρ", "παρασκευη"),
            ("σαβ", "σαββατο"),
            ("κυρ", "κυριακη"),
        ),
        strict=True,
    )
)
DAY_WORDS = {"heute": 0, "today": 0, "morgen": 1, "tomorrow": 1, "ubermorgen": 2}
DAY_WORDS |= {"σημερα": 0, "αυριο": 1, "μεθαυριο": 2}
NOW_WORDS = ("jetzt", "now", "sofort", "heute", "today", "τωρα", "σημερα")
RELATIVE = re.compile(
    r"(?:in|σε) (\d{1,3})\s*"
    r"(min|mins|minute|minuten|m|h|std|stunde|stunden|hours?|λεπτα|λεπτο|λεπ|λ|ωρα|ωρες)"
)
DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})?(?=\s|$)")
CLOCK = re.compile(r"\b(\d{1,2})[:.](\d{2})\b(?:\s*uhr)?|\b(\d{1,2})\s*(?:uhr|h)\b")
PAST_GRACE = timedelta(minutes=5)


def parse_when(text: str, now: datetime) -> tuple[datetime, str] | None:
    """(time, "dep" or "arr") from a typed time; None if it isn't one."""
    s = " ".join(_fold(text).replace(",", " ").split()) + " "
    mode = "dep"
    for prefix in ARRIVE:
        if s.startswith(prefix):
            mode, s = "arr", s[len(prefix) :]
            break
    else:
        for prefix in LEAVE:
            if s.startswith(prefix):
                s = s[len(prefix) :]
                break
    s = s.strip()
    if s in NOW_WORDS:
        return now, mode
    if match := RELATIVE.fullmatch(s):
        amount, unit = int(match.group(1)), match.group(2)
        minutes = amount if unit.startswith(("m", "λ")) else amount * 60
        return now + timedelta(minutes=minutes), mode
    return _absolute(s, now, mode)


def _fold(text: str) -> str:
    """Lower case without accents ("Übermorgen" -> "ubermorgen"; Greek likewise)."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _absolute(s: str, now: datetime, mode: str) -> tuple[datetime, str] | None:
    parsed = _parts(s, now.astimezone(BERLIN).date())
    if parsed is None:
        return None
    when, kind = parsed
    if when >= now - PAST_GRACE:
        return when, mode
    if kind == "weekday":
        return when + timedelta(days=7), mode  # "Fr 7:00" on Friday afternoon: next week
    if kind == "time":
        return when + timedelta(days=1), mode  # just a time that's gone today: tomorrow
    return None  # a day that's over


def _parts(s: str, today: date) -> tuple[datetime, str] | None:
    """The time typed, and what fixed its day: "date", "day", "weekday" or just "time"."""
    day: date | None = None
    if match := DATE.search(s):
        day = _date(match, today)
        if day is None:
            return None
        s = s[: match.start()] + s[match.end() :]
    match = CLOCK.search(s)
    words = _day_words((s[: match.start()] + s[match.end() :]).split()) if match else None
    if match is None or words is None:
        return None
    hour, minute = int(match.group(1) or match.group(3)), int(match.group(2) or 0)
    offset, weekday = words
    if hour > 23 or minute > 59 or (day is not None and words != (None, None)):
        return None
    if day is not None:
        return _at(day, hour, minute), "date"
    kind = "weekday" if weekday is not None else "day" if offset is not None else "time"
    return _at(_relative_day(today, offset, weekday), hour, minute), kind


def _day_words(words: list[str]) -> tuple[int | None, int | None] | None:
    """(days from today, weekday) from words like "morgen" or "Fr"; None if other words."""
    offset: int | None = None
    weekday: int | None = None
    for raw in words:
        word = raw.rstrip(".")
        if word in ("um", "at", "uhr", "στις"):
            continue
        if offset is not None or weekday is not None:
            return None
        if word in DAY_WORDS:
            offset = DAY_WORDS[word]
        elif (found := _weekday(word)) is not None:
            weekday = found
        else:
            return None
    return offset, weekday


def _relative_day(today: date, offset: int | None, weekday: int | None) -> date:
    if weekday is not None:
        return today + timedelta(days=(weekday - today.weekday()) % 7)
    return today + timedelta(days=offset or 0)


def _at(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BERLIN)


def _date(match: re.Match[str], today: date) -> date | None:
    day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
    try:
        if year:
            return date(int(year) + (2000 if len(year) == 2 else 0), month, day)
        result = date(today.year, month, day)
    except ValueError:
        return None
    return result if result >= today else result.replace(year=today.year + 1)


def _weekday(word: str) -> int | None:
    word = word.rstrip(".")
    return next((i for i, words in enumerate(WEEKDAY_WORDS) if word in words), None)
