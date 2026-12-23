"""How much the bot is used: daily totals, and the admin's 📊 Stats screen (``ad:st``, ``/stats``).

``Usage`` adds one to a total for the day (table ``usage``: day, what, number). Never who,
where to or when exactly. Totals older than ``KEEP_DAYS`` are deleted.
"""

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

from fahrplanbot.store import Store

log = logging.getLogger(__name__)

Count = Callable[[str], None]

KEEP_DAYS = 30
SEARCHES, BOARDS, REMINDERS, REGULARS, ALERTS, SHARES, FAILED = (
    "searches",
    "boards",
    "reminders",
    "regulars",
    "alerts",
    "shares",
    "failed",
)
LABELS = {
    SEARCHES: "🚆 Searches",
    BOARDS: "🚏 Departure boards",
    REMINDERS: "🔔 Reminders set",
    REGULARS: "📆 Regular trips added",
    ALERTS: "💬 Alerts sent",
    SHARES: "📤 Trips shared",
    FAILED: "⚠️ Failed lookups",
}


def ignore(what: str) -> None:
    """Counts nothing."""


class Usage:
    def __init__(self, store: Store, now: Callable[[], datetime]) -> None:
        self._store = store
        self._now = now

    def __call__(self, what: str) -> None:
        try:
            self._store.count(what, self._now().date())
        except sqlite3.Error as e:  # a missing number is no reason to break someone's search
            log.warning("Couldn't count: %s", type(e).__name__)


def _size(size: int) -> str:
    return f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1024 / 1024:.1f} MB"


def stats_text(store: Store, now: datetime, *, since: datetime, area: str | None) -> str:
    """The screen: people, usage, running reminders and the bot's state. ``area``: which
    proxies are in use (None: no proxies)."""
    today = now.date()
    starts = [today - timedelta(days=days - 1) for days in (1, 7, KEEP_DAYS)]
    day, week, month = (store.count_active(start) for start in starts)
    totals = [store.usage(start) for start in starts]
    lines = [
        "📊 Stats",
        "",
        f"👥 People besides you: {store.count_users('allowed')} allowed · "
        f"{store.count_users('pending')} waiting · {store.count_users('blocked')} blocked",
        f"Active: {day} today · {week} in 7 days · {month} in {KEEP_DAYS} days",
        "",
        f"Used (today · 7 days · {KEEP_DAYS} days, you included):",
        *(
            f"{label}: " + " · ".join(str(total.get(what, 0)) for total in totals)
            for what, label in LABELS.items()
        ),
        "",
        f"Active now: 🔔 {store.count_jobs('trip')} · 📆 {store.count_jobs('regular')}",
        f"💾 Database: {_size(store.size())}",
        f"⏱ Running since {since:%d.%m. %H:%M}",
    ]
    if area is not None:
        lines.append(f"🌍 Proxies: {area}")
    return "\n".join(lines)
