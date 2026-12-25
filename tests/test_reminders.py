"""Reminders and regular trips, played through with a clock and made-up live data.

The connection used (local time): 🚊 1 from Stop A 11:31 to Stop E 11:50, then 🚌 95 at 11:52
to Work 12:01."""

import copy
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest

from fahrplanbot.reminders import LEAD_KEY, REGULAR, TRIP, Reminders, Runner, days_text
from fahrplanbot.store import Store
from fahrplanbot.telegram import Keyboard, TelegramError
from fahrplanbot.transit import BERLIN, Journey, parse_journeys, place_json
from tests.helpers import CAFE, JAHNPLATZ, NOW, TRIPS, Clock, FakeTransit, Screen

ME = 7
HOME = {"label": "🏠 Home", "place": place_json(CAFE)}
WORK = {"label": "💼 Work", "place": place_json(JAHNPLATZ)}


def at(hour: int, minute: int, day: int = 18) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=BERLIN)


def on_time() -> dict[str, dict[str, Any]]:
    return {
        "1": {"departure_estimated": at(11, 31), "arrival_estimated": at(11, 50)},
        "95": {"departure_estimated": at(11, 52), "arrival_estimated": at(12, 1)},
    }


def trips(day: int = 18) -> dict[str, Any]:
    """The connection above, on another day of December, with stops and coordinates."""
    data: dict[str, Any] = copy.deepcopy(TRIPS)
    data["journeys"] = data["journeys"][1:2]
    for leg in data["journeys"][0]["legs"]:
        for end in ("origin", "destination"):
            stop = leg[end]
            stop["id"], stop["coord"] = f"de:05711:{len(stop['name'])}:1:1", [52.0, 8.5]
            for key in ("departureTimePlanned", "arrivalTimePlanned"):
                if key in stop:
                    stop[key] = stop[key].replace("12-18", f"12-{day}")
    return data


class World:
    def __init__(self, store: Store, transit: FakeTransit, clock: Clock) -> None:
        self.store, self.transit, self.clock = store, transit, clock
        self.screen = Screen()
        self.alerts: list[tuple[str, Keyboard, int | None]] = []
        self.released: list[int] = []
        self.searches: list[tuple[str, str, datetime]] = []
        self.error = ""
        self.during_send: Callable[[], None] | None = None
        self.allowed = True
        transit.data, transit.live = trips(), on_time()
        self.runner = Runner(
            lambda user: transit,
            store,
            self.send,
            lambda user, message: self.released.append(message),
            lang=lambda user: "en",
            allowed=lambda user: self.allowed,
            now=clock,
            ride=transit.ride,
        )
        self.me = Reminders(
            store,
            ME,
            self.screen,
            now=clock,
            lang="en",
            search=lambda m, a, b, when: self.searches.append((a["label"], b["label"], when)),
            release=lambda user, message: self.released.append(message),
        )

    def send(self, user: int, text: str, keyboard: Keyboard, replaces: int | None) -> int:
        assert user == ME
        if self.error:
            raise TelegramError(self.error)
        self.alerts.append((text, keyboard, replaces))
        return len(self.alerts)

    @property
    def journey(self) -> Journey:
        return parse_journeys(self.transit.data)[0]

    def follow(self) -> None:
        self.me.follow(1, HOME, WORK, self.journey, dt_only=False)

    def regular(self) -> None:
        self.me.add_regular(1, HOME, WORK, self.journey, dt_only=True)

    def go(self, hour: int, minute: int, day: int = 18) -> list[str]:
        """Time passes minute by minute until then; the texts of the alerts sent."""
        before = len(self.alerts)
        while self.clock.now < at(hour, minute, day):
            self.clock.now += timedelta(minutes=1)
            self.runner.tick()
        self.runner.tick()
        return [text for text, _, _ in self.alerts[before:]]


@pytest.fixture
def world(store: Store, transit: FakeTransit, clock: Clock) -> World:
    store.set_user(ME, "allowed", NOW.date())
    return World(store, transit, clock)


def test_on_time(world: World) -> None:
    world.follow()
    assert "at 11:16" in world.screen.text
    assert "leave at 11:31" in world.screen.text
    assert world.go(11, 15) == []
    assert world.transit.rides == []  # nobody is asked before it's time
    [text] = world.go(11, 16)
    assert text.startswith("🔔 Leave at 11:31 (in 15 min)\n🏠 Home → 💼 Work")
    assert "✅ 🚊 1 is on time." in text
    assert "🚌 95" in text
    assert world.go(12, 10) == []  # nothing changed: nothing more
    assert world.store.jobs(ME, TRIP) == []  # arrived: deleted
    assert world.released == [1]


def test_own_lead_time(world: World) -> None:
    world.follow()
    world.store.set_meta(ME, LEAD_KEY, "30")
    world.me.reschedule()
    assert world.go(11, 0) == []
    assert world.go(11, 1)[0].startswith("🔔 Leave at 11:31 (in 30 min)")


def test_late_then_later_then_recovered(world: World) -> None:
    world.follow()
    world.transit.live["1"]["departure_estimated"] = at(11, 34)
    world.transit.live["95"]["departure_estimated"] = at(11, 58)
    [text] = world.go(11, 16)
    assert "Leave at 11:34 (in 18 min)" in text
    assert "⏱ 🚊 1 is 3 min late (11:34)" in text
    world.transit.live["1"]["departure_estimated"] = at(11, 38)
    assert world.go(11, 17) == []  # 4 minutes more: not worth a message
    world.transit.live["1"]["departure_estimated"] = at(11, 39)
    [text] = world.go(11, 18)
    assert "🚊 1 leaves at 11:39 instead of 11:31." in text
    assert "Leave at 11:39 instead of 11:34." in text
    assert world.alerts[-1][2] == 1  # replaces the previous one
    world.transit.live["1"]["departure_estimated"] = at(11, 32)
    [text] = world.go(11, 19)
    assert "Leave at 11:32 instead of 11:39." in text


def test_later_arrival_and_new_platform(world: World) -> None:
    world.transit.live["95"]["platform"] = "Steig B"
    world.follow()
    world.go(11, 16)
    world.transit.live["95"] |= {"arrival_estimated": at(12, 7), "platform": "Steig C"}
    [text] = world.go(11, 40)
    assert "You arrive at 12:07 instead of 12:01." in text
    assert "🚌 95 at Stop E: Steig C instead of Steig B." in text


def test_no_live_data_is_not_on_time(world: World) -> None:
    world.follow()
    world.transit.live = {}
    [text] = world.go(11, 16)
    assert "No live data" in text
    assert "on time" not in text


def test_live_time_that_disappears_changes_nothing(world: World) -> None:
    world.follow()
    world.transit.live["95"]["arrival_estimated"] = at(12, 8)
    world.go(11, 16)
    world.transit.live["95"]["arrival_estimated"] = None
    assert world.go(11, 50) == []


def test_missed_change(world: World) -> None:
    world.follow()
    world.go(11, 35)
    world.transit.live["1"]["arrival_estimated"] = at(11, 56)
    world.transit.trips.clear()
    [text] = world.go(11, 38)
    assert "Your change at Stop E won't work: 🚊 1 arrives 11:56 (+6), 🚌 95 leaves 11:52" in text
    _, origin, dest, when, _ = world.transit.trips[-1]
    assert (origin.name, dest, when) == ("Stop E", JAHNPLATZ, at(11, 56))  # from where you'd be
    assert world.go(11, 50) == []  # said once
    [button] = [d for row in world.alerts[-1][1] for _, d in row if d.startswith("rm:o:")]
    world.me.handle("rm", button.split(":")[1:], 5)
    assert world.searches == [("🚏 Stop E", "💼 Work", at(11, 56))]
    world.go(13, 0)
    assert world.store.jobs(ME, TRIP) == []


def test_cancelled_before_leaving(world: World) -> None:
    world.follow()
    world.transit.live["1"]["cancelled"] = True
    [text] = world.go(11, 16)
    assert "❌ 🚊 1 at 11:31 is cancelled." in text
    assert world.transit.trips[-1][1] == CAFE  # from the start, not from a stop on the way


def test_stop(world: World) -> None:
    world.follow()
    world.go(11, 16)
    [job] = world.store.jobs(ME, TRIP)
    world.me.handle("rm", ["s", str(job.id)], 1)
    assert "Stopped" in world.screen.text
    world.transit.live["1"]["cancelled"] = True
    assert world.go(11, 30) == []
    world.me.handle("rm", ["s", str(job.id)], 1)
    assert "ended already" in world.screen.text


def test_stopped_while_it_was_looked_up(world: World) -> None:
    world.follow()
    world.clock.now = at(11, 16)
    [job] = world.runner.claim()
    world.store.delete_job(job)
    world.runner.work(job)
    assert world.alerts == []


def test_someone_elses_job(world: World) -> None:
    world.follow()
    [job] = world.store.jobs(ME, TRIP)
    assert world.store.job(8, job.id) is None


def test_message_not_sent_is_tried_again(world: World) -> None:
    world.follow()
    world.error = "sendMessage: ConnectError"
    world.go(11, 17)
    world.error = ""
    [text] = world.go(11, 20)
    assert "Leave at 11:31" in text


def test_blocked_bot_and_removed_person(world: World) -> None:
    world.follow()
    world.regular()
    world.error = "sendMessage: Forbidden: bot was blocked by the user"
    world.go(11, 16)
    assert world.store.jobs(ME, TRIP) + world.store.jobs(ME, REGULAR) == []
    world.clock.now = NOW
    world.follow()
    world.allowed, world.error = False, ""
    assert world.go(11, 20) == []
    assert world.store.jobs(ME, TRIP) == []


def test_set_shortly_before_leaving_and_twice(world: World) -> None:
    world.clock.now = at(11, 25)
    world.follow()
    world.follow()
    assert len(world.store.jobs(ME, TRIP)) == 1
    assert "I'm following this connection" in world.screen.text
    [text] = world.go(11, 25)
    assert "in 6 min" in text


def test_limit_and_past(world: World) -> None:
    for day in (19, 20, 21, 22):
        world.transit.data = trips(day)
        world.follow()
    assert "3 reminders already" in world.screen.text
    assert len(world.store.jobs(ME, TRIP)) == 3
    world.transit.data = trips(17)
    world.follow()
    assert "over already" in world.screen.text


# -- regular trips -------------------------------------------------------------------------


def monday(world: World) -> None:
    world.regular()  # on a Friday: Mon-Fri, and today's is still to come
    world.go(12, 30)
    world.transit.data = trips(21)
    for ride in world.transit.live.values():
        for key in ("departure_estimated", "arrival_estimated"):
            ride[key] += timedelta(days=3)
    world.clock.now = at(11, 0, 21)


def test_regular_trip_as_usual_is_silent(world: World) -> None:
    monday(world)
    world.transit.trips.clear()
    assert world.go(12, 30, 21) == []
    assert [t[3:] for t in world.transit.trips] == [(at(11, 31, 21), True)]  # looked up once
    assert "1" in world.transit.rides
    assert world.alerts == []


def test_regular_trip_late(world: World) -> None:
    monday(world)
    world.transit.live["1"]["departure_estimated"] = at(11, 36, 21)
    world.transit.live["95"]["departure_estimated"] = at(11, 58, 21)
    [text] = world.go(11, 16, 21)
    assert "🚊 1 leaves at 11:36 instead of 11:31." in text


def test_regular_trip_not_today(world: World) -> None:
    monday(world)
    world.transit.data = TRIPS | {"journeys": []}
    [text] = world.go(12, 30, 21)
    assert "📆 11:31 🏠 Home → 💼 Work" in text
    assert "doesn't run as usual today" in text


def test_regular_trip_that_cant_be_checked(world: World) -> None:
    monday(world)
    world.transit.fail = True
    [text] = world.go(11, 25, 21)
    assert "couldn't check" in text
    world.transit.fail = False
    world.transit.live["1"]["cancelled"] = True
    [text] = world.go(11, 30, 21)  # it kept trying
    assert "is cancelled" in text


def test_good_news_after_it_couldnt_be_checked(world: World) -> None:
    monday(world)
    world.transit.fail = True
    world.go(11, 18, 21)
    world.transit.fail = False
    [text] = world.go(12, 30, 21)
    assert "✅ 🚊 1 is on time." in text
    assert world.alerts[-1][2] == 1  # instead of the warning


def test_regular_trip_days_pause_delete(world: World) -> None:
    world.regular()
    [job] = world.store.jobs(ME, REGULAR)
    assert "Mon–Fri 11:31" in world.screen.text

    def rg(*parts: str) -> None:
        world.me.handle("rg", [str(job.id), *parts], 1)

    rg("d", "4")  # not on Fridays
    assert "Mon–Thu 11:31" in world.screen.text
    world.go(12, 30)
    assert world.transit.trips == []
    rg("d", "4")
    rg("p")
    assert "⏸" in world.screen.text
    assert world.store.jobs(ME, REGULAR)[0].due is None
    rg("p")
    assert world.store.jobs(ME, REGULAR)[0].due == at(11, 16, 21).timestamp()
    rg("x")
    assert world.store.jobs(ME, REGULAR) == []
    assert "None yet" in world.screen.text


def test_pausing_stops_todays_ride_too(world: World) -> None:
    world.regular()
    world.go(11, 20)
    assert len(world.store.jobs(ME, TRIP)) == 1
    [job] = world.store.jobs(ME, REGULAR)
    world.me.handle("rg", [str(job.id), "p"], 1)
    assert world.store.jobs(ME, TRIP) == []


def test_all_days_off(world: World) -> None:
    world.regular()
    [job] = world.store.jobs(ME, REGULAR)
    for day in range(5):
        world.me.handle("rg", [str(job.id), "d", str(day)], 1)
    assert world.store.jobs(ME, REGULAR)[0].due is None


def test_after_downtime_the_missed_day_is_skipped(world: World) -> None:
    world.regular()
    world.clock.now = at(15, 0)  # nothing ran since 11:00
    world.runner.tick()
    assert world.alerts == []
    assert world.store.jobs(ME, REGULAR)[0].due == at(11, 16, 21).timestamp()


def test_overview(world: World) -> None:
    world.follow()
    world.regular()
    world.me.overview(1)
    assert "• 11:31 🏠 Home → 💼 Work" in world.screen.text
    assert "• Mon–Fri 11:31 🏠 Home → 💼 Work" in world.screen.text


def test_days_text() -> None:
    assert days_text("de", [4, 0, 1, 2, 3]) == "Mo–Fr"
    assert days_text("de", [5, 6]) == "Sa, So"
    assert days_text("de", [0, 2]) == "Mo, Mi"
    assert days_text("de", []) == "–"
