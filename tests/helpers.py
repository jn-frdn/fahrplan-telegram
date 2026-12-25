"""Made-up timetable data and fakes shared by the tests."""

import copy
from dataclasses import replace
from datetime import datetime
from typing import Any

from fahrplanbot.telegram import Keyboard, Picture
from fahrplanbot.transit import (
    BERLIN,
    Departure,
    Journey,
    Leg,
    NearbyStop,
    Place,
    TransitError,
    parse_journeys,
)

NOW = datetime(2026, 12, 18, 11, 0, tzinfo=BERLIN)  # a Friday
CAFE = Place("cafe-id", "Bielefeld, Cafe street 3", 52.02, 8.53, "address")
JAHNPLATZ = Place("de:05711:5500", "Bielefeld, Jahnplatz", 52.021, 8.534, "stop")
SASSENDORF = Place("de:05974:1", "Bad Sassendorf, Jahnplatz", 51.58, 8.17, "stop")
STUTTGART = Place("de:08111:6118", "Stuttgart, Hauptbahnhof", 48.784, 9.182, "stop")


def stop(name: str, dep: str | None = None, arr: str | None = None) -> dict[str, Any]:
    point: dict[str, Any] = {"name": name}
    if dep:
        point["departureTimePlanned"] = f"2026-12-18T{dep}:00Z"
    if arr:
        point["arrivalTimePlanned"] = f"2026-12-18T{arr}:00Z"
    return point


def leg(
    cls: int,
    product: str,
    line: str | None,
    a: tuple[str, str],
    b: tuple[str, str],
    *,
    name: str = "",
    number: str = "",
) -> dict[str, Any]:
    transport: dict[str, Any] = {
        "product": {"class": cls, "name": product},
        "disassembledName": line,
        "destination": {"name": f"End of {line or number}"} if line or number else {},
    }
    if name:
        transport["name"] = name
    if number:
        transport["number"] = number
    return {"origin": stop(a[0], dep=a[1]), "destination": stop(b[0], arr=b[1]),
            "transportation": transport}  # fmt: skip


TRIPS = {
    "journeys": [
        {  # bus that continues as another line, without changing
            "interchanges": 0,
            "legs": [
                leg(100, "footpath", "", ("Home", "10:12"), ("Stop A", "10:15")),
                leg(6, "Regionalbus", "94", ("Stop A", "10:15"), ("Stop B", "10:27")),
                leg(97, "nicht umsteigen", "", ("Stop B", "10:27"), ("Stop B", "10:33")),
                leg(6, "Regionalbus", "44", ("Stop B", "10:33"), ("Stop C", "10:38")),
                leg(97, "nicht umsteigen", "", ("Stop C", "10:38"), ("Stop C", "10:38")),
                leg(6, "Regionalbus", "44", ("Stop C", "10:38"), ("Stop D", "10:44")),
                leg(100, "footpath", "", ("Stop D", "10:44"), ("Work", "10:47")),
            ],
        },
        {  # tram with a change
            "interchanges": 1,
            "legs": [
                leg(4, "Stadtbahn", "1", ("Stop A", "10:31"), ("Stop E", "10:50")),
                leg(6, "Regionalbus", "95", ("Stop E", "10:52"), ("Work", "11:01")),
            ],
        },
        {
            "interchanges": 0,
            "legs": [leg(6, "Regionalbus", "87", ("Stop A", "11:00"), ("Work", "11:20"))],
        },
    ]
}


def trips_on_map() -> dict[str, Any]:
    """``TRIPS`` with coordinates, except for the last connection."""
    data: dict[str, Any] = copy.deepcopy(TRIPS)
    for journey in data["journeys"][:2]:
        for i, part in enumerate(journey["legs"]):
            ends = [[52 + i / 100, 8.5], [52.01 + i / 100, 8.52]]
            part["origin"]["coord"], part["destination"]["coord"] = ends
            part["coords"] = ends
    return data


class FakeTransit:
    def __init__(self) -> None:
        self.searches: list[tuple[str, Place | None]] = []
        self.results: dict[str, list[Place]] = {
            "jahnplatz": [JAHNPLATZ, SASSENDORF],
            "cafe street": [CAFE],
            "stuttgart": [STUTTGART],
        }
        self.trips: list[tuple[str, Place, Place, datetime, bool]] = []
        self.fail = False
        self.data: dict[str, Any] = TRIPS
        self.live: dict[str, dict[str, Any]] = {}  # line -> what its vehicle says now
        self.rides: list[str] = []
        self.boards: list[tuple[str, datetime | None, int]] = []
        self.events: list[Departure] = []
        self.near: list[NearbyStop] = [
            NearbyStop(JAHNPLATZ, 90, 1),
            NearbyStop(SASSENDORF, 400, 6),
        ]

    def ride(self, leg: Leg) -> Leg:
        self.rides.append(leg.line)
        if leg.line not in self.live:
            raise TransitError("no such ride")
        return replace(leg, **self.live[leg.line])

    def takes_long(self, origin: Place, destination: Place) -> bool:
        return False

    def stops_near(self, place: Place) -> list[NearbyStop]:
        return self.near

    def board(self, stop: Place, after: datetime | None = None, limit: int = 10) -> list[Departure]:
        if self.fail:
            raise TransitError("planner down")
        self.boards.append((stop.efa_id, after, limit))
        return [e for e in self.events if after is None or e.planned >= after][:limit]

    def find_places(self, query: str, near: Place | None = None) -> list[Place]:
        self.searches.append((query, near))
        return self.results.get(query.lower(), [])

    def journeys(
        self, origin: Place, destination: Place, arrive_by: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        self.trips.append(("arr", origin, destination, arrive_by, dt_only))
        found = [j for j in parse_journeys(self.data) if j.arrival <= arrive_by]
        return sorted(found, key=lambda j: j.departure, reverse=True)

    def departures(
        self, origin: Place, destination: Place, leave_at: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        if self.fail:
            raise TransitError("planner down")
        self.trips.append(("dep", origin, destination, leave_at, dt_only))
        return [j for j in parse_journeys(self.data) if j.departure >= leave_at]


class Screen:
    """The planner's Show: keeps the newest text and buttons."""

    def __init__(self) -> None:
        self.text = ""
        self.keyboard: Keyboard = []
        self.count = 0

    def __call__(
        self,
        message_id: int | None,
        text: str,
        keyboard: Keyboard | None,
        picture: Picture | None = None,
    ) -> int:
        self.count += 1
        self.text, self.keyboard = text, keyboard or []
        return message_id or self.count

    def buttons(self) -> dict[str, str]:
        return {label: data for row in self.keyboard for label, data in row}


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now
