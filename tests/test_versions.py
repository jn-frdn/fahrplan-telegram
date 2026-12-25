"""Old and new timetable client side by side: only the admin can pick."""

from dataclasses import replace

import pytest

from fahrplanbot.bot import Bot
from fahrplanbot.reminders import TRIP, trip_data
from fahrplanbot.store import Store
from fahrplanbot.transit import Journey, TransitError, parse_journeys, place_json
from fahrplanbot.trip_planner import TripSetup
from fahrplanbot.versions import Version
from tests.helpers import CAFE, JAHNPLATZ, Clock, FakeTransit
from tests.test_bot import ADMIN, AUNT, FakeTelegram, message, press
from tests.test_reminders import at, on_time, trips

SWITCH = "🧪 Zur neuen Version wechseln"


class FakeService(FakeTransit):
    def __init__(self) -> None:
        super().__init__()
        self.refreshed: list[str] = []

    def refresh(self, journey: Journey) -> Journey:
        self.refreshed.append(journey.ref)
        if self.fail:
            raise TransitError("down")
        live = on_time()
        legs = tuple(replace(leg, **live[leg.line]) for leg in journey.legs)
        return replace(journey, legs=legs)


@pytest.fixture
def service() -> FakeService:
    return FakeService()


def make(  # noqa: PLR0917
    telegram: FakeTelegram,
    store: Store,
    transit: FakeTransit,
    service: FakeService | None,
    clock: Clock,
    standard: Version = "efa",
) -> Bot:
    return Bot(
        telegram,
        store,
        TripSetup(transit, service),
        admin=ADMIN,
        now=clock,
        public=True,
        standard=standard,
    )


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def bot(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, service: FakeService, clock: Clock
) -> Bot:
    return make(telegram, store, transit, service, clock)


def test_only_the_admin_switches(
    bot: Bot, telegram: FakeTelegram, transit: FakeTransit, service: FakeService
) -> None:
    for user in (ADMIN, AUNT):
        bot.handle(message(user, "/start"))
        bot.handle(press(user, "st"))
    assert "🧪 Version: alt" in telegram.last(ADMIN)[0]
    assert telegram.last(ADMIN)[1][SWITCH] == "st:v"
    assert "🧪" not in telegram.last(AUNT)[0] + "".join(telegram.last(AUNT)[1])
    for user in (ADMIN, AUNT):
        bot.handle(press(user, "st:v"))
        bot.handle(message(user, "Jahnplatz"))
    assert [q for q, _ in service.searches] == ["Jahnplatz"]
    assert [q for q, _ in transit.searches] == ["Jahnplatz"]
    bot.handle(press(ADMIN, "menu"))
    assert "🧪 Version: neu" in telegram.last(ADMIN)[0]
    bot.handle(press(ADMIN, "st:v"))
    bot.handle(message(ADMIN, "Jahnplatz"))
    assert (len(service.searches), len(transit.searches)) == (1, 2)


def test_a_stored_pick_of_somebody_else_counts_for_nothing(
    bot: Bot, store: Store, service: FakeService
) -> None:
    store.set_meta(AUNT, "version", "service")
    bot.handle(message(AUNT, "Jahnplatz"))
    assert service.searches == []


def test_departures_and_the_live_search_follow_the_pick(
    bot: Bot, transit: FakeTransit, service: FakeService
) -> None:
    bot.handle(message(ADMIN, "/start"))
    bot.handle(press(ADMIN, "st:v"))
    bot.handle(message(ADMIN, "/departures Jahnplatz"))
    bot.handle(press(ADMIN, "dp:c:0"))
    query = {"id": "1", "from": {"id": ADMIN}, "chat_type": "sender", "query": "stutt"}
    bot.handle({"update_id": 1, "inline_query": query})
    assert service.boards[0][0] == JAHNPLATZ.efa_id
    assert service.searches[-1][0] == "stutt"
    assert (transit.boards, transit.searches) == ([], [])


def test_everybody_has_the_new_one_once_it_is_the_standard(
    telegram: FakeTelegram,
    store: Store,
    transit: FakeTransit,
    service: FakeService,
    clock: Clock,
) -> None:
    bot = make(telegram, store, transit, service, clock, "service")
    bot.handle(message(AUNT, "Jahnplatz"))
    assert (len(service.searches), len(transit.searches)) == (1, 0)
    bot.handle(message(ADMIN, "/start"))
    bot.handle(press(ADMIN, "st:v"))  # and the admin can go back
    bot.handle(message(ADMIN, "Jahnplatz"))
    assert (len(service.searches), len(transit.searches)) == (1, 1)


def test_without_a_service_there_is_nothing_to_switch(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock
) -> None:
    store.set_meta(ADMIN, "version", "service")
    bot = make(telegram, store, transit, None, clock)
    bot.handle(message(ADMIN, "/start"))
    bot.handle(press(ADMIN, "st"))
    assert "🧪" not in telegram.last(ADMIN)[0] + "".join(telegram.last(ADMIN)[1])
    bot.handle(message(ADMIN, "Jahnplatz"))
    assert len(transit.searches) == 1


def test_the_privacy_text_names_the_servers_of_the_version(
    bot: Bot, telegram: FakeTelegram
) -> None:
    bot.handle(message(ADMIN, "/start"))
    bot.handle(press(ADMIN, "st:v"))
    for user in (ADMIN, AUNT):
        bot.handle(press(user, "pv"))
    assert "vvo-online.de" in telegram.last(ADMIN)[0]
    assert "vvo-online.de" not in telegram.last(AUNT)[0]
    for user in (ADMIN, AUNT):
        assert "efa-bw.de" in telegram.last(user)[0]
        assert "{" not in telegram.last(user)[0]
        assert telegram.last(user)[0].endswith("ogle-dish-observer@duck.com")


def test_a_reminder_stays_with_the_version_that_found_the_trip(  # noqa: PLR0917
    bot: Bot,
    telegram: FakeTelegram,
    store: Store,
    transit: FakeTransit,
    service: FakeService,
    clock: Clock,
) -> None:
    found = replace(parse_journeys(trips())[0], ref="1abc")
    home, work = (
        {"label": "Home", "place": place_json(CAFE)},
        {"label": "Work", "place": place_json(JAHNPLATZ)},
    )
    store.add_job(ADMIN, TRIP, trip_data(home, work, found, dt_only=False), 0)
    clock.now = at(11, 16)
    bot.reminders.tick()  # the admin has the old version now
    assert service.refreshed == ["1abc"]
    assert transit.rides == []
    assert "pünktlich" in telegram.last(ADMIN)[0]
    service.fail = True
    clock.now = at(11, 20)
    before = len(telegram.sent)
    bot.reminders.tick()
    assert len(service.refreshed) == 2
    assert len(telegram.sent) == before  # nothing new is known, nothing is made up


def test_a_reminder_without_live_times_does_not_say_on_time(
    bot: Bot, telegram: FakeTelegram, store: Store, service: FakeService, clock: Clock
) -> None:
    service.fail = True
    found = replace(parse_journeys(trips())[0], ref="1abc")
    spot = {"label": "Work", "place": place_json(JAHNPLATZ)}
    store.add_job(ADMIN, TRIP, trip_data(spot, spot, found, dt_only=False), 0)
    clock.now = at(11, 16)
    bot.reminders.tick()
    assert "pünktlich" not in telegram.last(ADMIN)[0]


def test_a_reminder_of_the_old_version_goes_on_after_the_switch(
    bot: Bot,
    telegram: FakeTelegram,
    store: Store,
    transit: FakeTransit,
    clock: Clock,
) -> None:
    transit.live = on_time()
    spot = {"label": "Work", "place": place_json(JAHNPLATZ)}
    found = parse_journeys(trips())[0]
    store.add_job(ADMIN, TRIP, trip_data(spot, spot, found, dt_only=False), 0)
    store.set_meta(ADMIN, "version", "service")
    clock.now = at(11, 16)
    bot.reminders.tick()
    assert transit.rides
    assert "pünktlich" in telegram.last(ADMIN)[0]
