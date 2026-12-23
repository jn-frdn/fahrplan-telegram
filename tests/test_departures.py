from datetime import datetime, timedelta

import pytest

from fahrplanbot.departures import DepartureBoard, departure_line
from fahrplanbot.store import Store
from fahrplanbot.transit import Departure
from tests.helpers import CAFE, JAHNPLATZ, NOW, Clock, FakeTransit, Screen


def dep(minutes: int, line: str, late: int | None = 0, platform: str = "2") -> Departure:
    planned = NOW + timedelta(minutes=minutes)
    live = None if late is None else planned + timedelta(minutes=late)
    return Departure(planned, live, line, f"End of {line}", platform, "Stadtbahn", False)


class Rig:
    def __init__(self, transit: FakeTransit, store: Store, screen: Screen, clock: Clock) -> None:
        self.transit, self.screen, self.clock = transit, screen, clock
        self.asked = 0
        self.lists = store.places(7)
        self.board = DepartureBoard(
            transit,
            None,
            store.person(7),
            self.lists,
            screen,
            now=clock,
            lang="en",
            ask_location=self.ask,
        )
        transit.events = [dep(i, str(i)) for i in range(1, 13)]

    def ask(self) -> None:
        self.asked += 1

    def press(self, label: str) -> None:
        self.board.handle(self.screen.buttons()[label].split(":")[1:], 1)


@pytest.fixture
def rig(transit: FakeTransit, store: Store, screen: Screen, clock: Clock) -> Rig:
    return Rig(transit, store, screen, clock)


def test_lines() -> None:
    assert departure_line("de", dep(5, "1", 3)) == "11:05 (+3)  🚊 1 → End of 1 · Gl. 2"
    assert departure_line("en", dep(5, "1", None, "")) == "11:05  🚊 1 → End of 1"
    gone = Departure(NOW, None, "95", "Work", "Steig B", "Stadtbus", True)
    assert departure_line("en", gone) == "11:00 ❌  🚌 95 → Work · cancelled"


def test_nearby(rig: Rig) -> None:
    rig.board.start(1)
    rig.press("📍 Closest stop")
    assert rig.asked == 1
    assert rig.board.on_location(52.0, 8.5)
    assert rig.screen.text.startswith("🚏 Bielefeld, Jahnplatz\n🚶 1 min (90 m)\n\n11:01  🚊 1")
    rig.press("🚏 Jahnplatz, Bad Sassendorf · 400 m")
    assert rig.screen.text.startswith("🚏 Bad Sassendorf, Jahnplatz\n🚶 6 min")
    assert not rig.board.on_location(52.0, 8.5)  # nothing asked now: for the trip planner
    assert not rig.board.on_text("jahnplatz")


def test_search_save_and_later(rig: Rig) -> None:
    rig.board.start(1)
    assert rig.board.on_text("jahnplatz")
    rig.press("🚏 Jahnplatz, Bielefeld")
    assert rig.screen.text.count("🚊") == 10
    rig.press("⏩ Later")
    assert "🚊 10 " not in rig.screen.text  # shown already
    assert "🚊 11 " in rig.screen.text
    rig.press("🔄 Update")
    assert "🚊 1 " in rig.screen.text
    rig.press("⭐ Save stop")
    rig.press("◀ Back")
    assert rig.screen.buttons()["🚏 Jahnplatz, Bielefeld"] == "dp:s:0"
    rig.press("🚏 Jahnplatz, Bielefeld")
    rig.press("✖ Remove saved stop")
    assert rig.lists.load()["stops"] == []


def test_more_departures_in_a_minute_than_fit(rig: Rig) -> None:
    rig.transit.events = [dep(1, str(i)) for i in range(25)] + [dep(2, "x")]
    rig.board.start(1, "stuttgart")
    seen = []
    for _ in range(3):
        seen += [line.split()[2] for line in rig.screen.text.splitlines()[2:]]
        rig.press("⏩ Later")
    assert seen == [*(str(i) for i in range(25)), "x"]  # each once


def test_address_shows_its_stops(rig: Rig) -> None:
    rig.board.start(1, "cafe street")
    assert rig.screen.text.startswith("🚏 Bielefeld, Jahnplatz")


def test_favourite_stops_are_offered(rig: Rig) -> None:
    def add(lists: dict) -> None:  # type: ignore[type-arg]
        for place in (JAHNPLATZ, CAFE):
            entry = {"id": place.efa_id, "name": place.name, "lat": 52.0, "lon": 8.5}
            lists["favourites"].append({"label": "X", "place": entry | {"kind": place.kind}})

    rig.lists.update(add)
    rig.board.start(1)
    assert [d for d in rig.screen.buttons().values() if d.startswith("dp:s")] == ["dp:s:0"]


def test_failures_and_old_buttons(rig: Rig) -> None:
    rig.transit.fail = True
    rig.board.start(1, "stuttgart")
    assert "Couldn't load departures" in rig.screen.text
    rig.transit.fail = False
    rig.press("🔄 Update")
    assert rig.screen.text.startswith("🚏 Stuttgart")
    rig.board.close()
    for old in (["n", "1"], ["u"], ["l"], ["c", "9"], ["s", "4"], ["at", "x", "y"], ["sv"]):
        rig.board.handle(old, 1)
        assert "Which stop?" in rig.screen.text
    rig.transit.near = []
    rig.board.on_location(1.0, 2.0)
    assert "No stops found" in rig.screen.text


def test_question_expires(rig: Rig) -> None:
    rig.board.start(1)
    rig.clock.now = datetime(2026, 12, 18, 12, 0, tzinfo=NOW.tzinfo)
    assert not rig.board.on_text("jahnplatz")
