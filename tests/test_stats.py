import sqlite3
from datetime import timedelta

import pytest

from fahrplanbot.bot import Bot
from fahrplanbot.stats import SEARCHES, Usage
from fahrplanbot.store import Store
from fahrplanbot.trip_planner import TripSetup
from tests.helpers import NOW, Clock, FakeTransit
from tests.test_bot import ADMIN, AUNT, FakeTelegram, message, press


@pytest.fixture
def rig(
    store: Store, transit: FakeTransit, clock: Clock
) -> tuple[Bot, FakeTelegram, Store, Clock, FakeTransit]:
    telegram = FakeTelegram()
    bot = Bot(
        telegram, store, TripSetup(transit), admin=ADMIN, now=clock, proxy_area=lambda: "Germany"
    )
    for user in (ADMIN, AUNT):
        store.set_meta(user, "lang", "en")
        store.set_meta(user, "lang_asked", "1")
    store.set_user(AUNT, "allowed", NOW.date() - timedelta(days=9))
    return bot, telegram, store, clock, transit


def search(bot: Bot, user: int) -> None:
    bot.handle(message(user, "/trip cafe street"))
    bot.handle(message(user, location={"latitude": 52.0, "longitude": 8.4}))


def stats(bot: Bot, telegram: FakeTelegram) -> list[str]:
    bot.handle(message(ADMIN, "/stats"))
    return telegram.sent[-1][1].splitlines()


def test_totals(rig: tuple[Bot, FakeTelegram, Store, Clock, FakeTransit]) -> None:
    bot, telegram, store, clock, transit = rig
    assert "Active: 0 today · 0 in 7 days · 1 in 30 days" in stats(bot, telegram)
    search(bot, AUNT)
    bot.handle(press(AUNT, "tp:n:0"))
    bot.handle(press(AUNT, "tp:n:0"))  # the same one again: not a second reminder
    bot.handle(press(AUNT, "tp:g:0"))
    bot.handle(press(AUNT, "tp:e:0"))
    transit.fail = True
    search(bot, ADMIN)
    text = stats(bot, telegram)
    assert "👥 People besides you: 1 allowed · 0 waiting · 0 blocked" in text
    assert "Active: 1 today · 1 in 7 days · 1 in 30 days" in text
    assert "🚆 Searches: 1 · 1 · 1" in text
    assert "🔔 Reminders set: 1 · 1 · 1" in text
    assert "📆 Regular trips added: 1 · 1 · 1" in text
    assert "📤 Trips shared: 1 · 1 · 1" in text
    assert "⚠️ Failed lookups: 1 · 1 · 1" in text
    assert "Active now: 🔔 1 · 📆 1" in text
    assert "🌍 Proxies: Germany" in text

    clock.now = NOW + timedelta(days=6)
    assert "🚆 Searches: 0 · 1 · 1" in stats(bot, telegram)
    clock.now = NOW + timedelta(days=7)
    assert "🚆 Searches: 0 · 0 · 1" in stats(bot, telegram)
    clock.now = NOW + timedelta(days=29)
    bot.cleanup()
    assert "🚆 Searches: 0 · 0 · 1" in stats(bot, telegram)
    clock.now = NOW + timedelta(days=30)
    bot.cleanup()
    assert store.usage(NOW.date()) == {}


def test_only_for_the_admin(rig: tuple[Bot, FakeTelegram, Store, Clock, FakeTransit]) -> None:
    bot, telegram, *_ = rig
    bot.handle(message(AUNT, "/start"))
    assert "ad:st" not in telegram.last(AUNT)[1].values()
    bot.handle(message(AUNT, "/stats"))
    bot.handle(press(AUNT, "ad:st"))
    assert not [text for _, text, _ in telegram.sent if text.startswith("📊")]
    assert not [e for e in telegram.edits if e[2].startswith("📊")]
    bot.handle(message(ADMIN, "/start"))
    bot.handle(press(ADMIN, "ad:st"))
    text, buttons = telegram.last(ADMIN)
    assert text.startswith("📊 Stats")
    assert buttons == {"🔄 Update": "ad:st", "👥 Users": "ad:ls", "☰ Menu": "menu"}


def test_totals_name_nobody(rig: tuple[Bot, FakeTelegram, Store, Clock, FakeTransit]) -> None:
    bot, _, store, *_ = rig
    search(bot, AUNT)
    with store.connect() as db:
        rows = db.execute("SELECT * FROM usage").fetchall()
    assert rows == [(NOW.date().isoformat(), "searches", 1)]


def test_a_failed_count_breaks_nothing(store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(*args: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "count", locked)
    Usage(store, lambda: NOW)(SEARCHES)
