"""Public transport connections from a timetable service of our own, over a Unix socket.

An alternative to ``EfaClient`` (transit.py) with the same functions. The service speaks JSON
(``POST /v1/…``); it plans by itself, asks several providers for live times, and says for each
time whether there is live data. A time without it stays planned only: never "on time".

It limits nobody: that is the bot's work (ratelimit.py). It isn't told who asks. Nothing
that is sent or answered is ever logged.
"""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import httpx

from fahrplanbot.httpbase import HttpClient
from fahrplanbot.transit import (
    BERLIN,
    MAX_MERGED,
    NOTICE_NOISE,
    NOTICE_TEXT,
    Departure,
    Journey,
    Leg,
    NearbyStop,
    Notice,
    Place,
    Point,
    TransitError,
    plain_text,
)

TIMEOUT = 20.0  # seconds
TRIP_TIMEOUT = 65.0  # it may take 45 s, after waiting for its turn
KEEP_OPEN = 2.0  # seconds; the service closes unused connections after 5
MAX_NAME = 200
MAX_ID = 300
MAX_STOP_ID = 120
BOARD_PAGES = 10  # of 20 departures each
TICKET_MODES = ("regional", "sbahn", "tram", "bus", "onDemand")  # the Deutschlandticket's
KINDS = {
    "stop": "stop",
    "platform": "stop",
    "address": "address",
    "singlehouse": "address",
    "poi": "poi",
    "street": "street",
    "coord": "coord",
}
# What it calls the kinds of transport: the German name (journey.py reads the icon off it) and
# EFA's product class (route_map.py: colour and vehicle).
MODES = {
    "regional": ("Regionalzug", 13),
    "longDistance": ("Fernzug", 14),
    "sbahn": ("S-Bahn", 1),
    "tram": ("Stadtbahn", 4),
    "bus": ("Bus", 5),
    "onDemand": ("Rufbus", 10),
}
FERRY = re.compile(r"fähre|schiff|ferry", re.IGNORECASE)
SHORT_PLATFORM = re.compile(r"^G(?=\d)")
COACH = re.compile(r"flixbus", re.IGNORECASE)


class ServiceClient(HttpClient):
    def __init__(self, socket: str = "", transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url="http://timetable",
            timeout=TIMEOUT,
            transport=transport
            or httpx.HTTPTransport(
                uds=socket, retries=1, limits=httpx.Limits(keepalive_expiry=KEEP_OPEN)
            ),
            trust_env=False,
        )

    def _ask[T](
        self, call: str, body: dict[str, Any], read: Callable[[Any], T], timeout: float = TIMEOUT
    ) -> T:
        try:
            response = self._http.post(f"/v1/{call}", json=body, timeout=timeout)
        except httpx.TimeoutException:
            raise TransitError("the timetable server took too long") from None
        except httpx.HTTPError as e:
            raise TransitError(f"{call}: {type(e).__name__}") from None
        try:
            if response.status_code != httpx.codes.OK:
                raise TransitError(_problem(call, response))
            return read(response.json())
        except (AttributeError, KeyError, TypeError, ValueError, IndexError) as e:
            raise TransitError(f"{call}: unexpected answer ({type(e).__name__})") from None

    # -- the same as EfaClient ---------------------------------------------------------------

    def takes_long(self, origin: Place, destination: Place) -> bool:
        return False

    def find_places(self, query: str, near: Place | None = None) -> list[Place]:
        body: dict[str, Any] = {"text": query[:MAX_NAME]}
        if near is not None:
            body["near"] = {"lat": near.lat, "lon": near.lon}
        return self._ask("places", body, lambda a: [_place(p) for p in a["places"]])[:MAX_MERGED]

    def journeys(
        self, origin: Place, destination: Place, arrive_by: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        """Journeys that arrive by ``arrive_by``, latest departure first."""
        found = self._trips(origin, destination, arrive_by, arrive=True, dt_only=dt_only)
        return sorted(
            (j for j in found if j.arrival <= arrive_by), key=lambda j: j.departure, reverse=True
        )

    def departures(
        self, origin: Place, destination: Place, leave_at: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        """Journeys that leave at ``leave_at`` or later, earliest first."""
        found = self._trips(origin, destination, leave_at, arrive=False, dt_only=dt_only)
        return sorted((j for j in found if j.departure >= leave_at), key=lambda j: j.departure)

    def _trips(
        self, origin: Place, destination: Place, when: datetime, *, arrive: bool, dt_only: bool
    ) -> list[Journey]:
        body = {
            "from": _place_json(origin),
            "to": _place_json(destination),
            "time": when.astimezone(BERLIN).isoformat(),
            "arrive": arrive,
            "options": {"modes": list(TICKET_MODES)} if dt_only else {},
            "wait": True,  # for the live times
        }

        def read(answer: Any) -> list[Journey]:
            if answer.get("outside"):
                raise TransitError("there is no timetable for that day yet")
            return [_journey(trip) for trip in answer["trips"]]

        return self._ask("trips", body, read, TRIP_TIMEOUT)

    def refresh(self, journey: Journey) -> Journey:
        """The journey with its rides as they are now, found by its ``ref``."""

        def read(answer: Any) -> Journey:
            trip = answer["trips"][0]
            if trip.get("failed"):
                raise TransitError("the timetable server took too long")
            if trip.get("gone"):
                raise TransitError("the trip isn't in the timetable any more")
            return _journey(trip)

        rides = list(self._ask("trips/live", {"refs": [journey.ref]}, read, TRIP_TIMEOUT).rides)
        if len(rides) != len(journey.rides):
            raise TransitError("the trip has changed")
        legs = tuple(rides.pop(0) if leg.ride else leg for leg in journey.legs)
        return replace(journey, legs=legs)

    def ride(self, leg: Leg) -> Leg:
        raise TransitError("this ride can't be followed by itself")  # see refresh

    def stops_near(self, place: Place) -> list[NearbyStop]:
        """Stops near a point, closest first (with the walk there)."""

        def read(answer: Any) -> list[NearbyStop]:
            return [
                NearbyStop(_place(s["place"]), int(s["metres"]), int(s["walkMinutes"]))
                for s in answer["stops"]
            ]

        return self._ask("nearby", {"lat": place.lat, "lon": place.lon}, read)

    def board(self, stop: Place, after: datetime | None = None, limit: int = 10) -> list[Departure]:
        """The next departures at a stop (from ``after``, else from now), with live times."""

        def read(answer: Any) -> tuple[list[Departure], str | None]:
            return [_departure(d) for d in answer["departures"]], answer["later"]

        found: list[Departure] = []
        body: dict[str, Any] = {"stop": _place_json(stop)}
        for _ in range(BOARD_PAGES):  # it always begins now
            page, later = self._ask("departures", body, read)
            found += [d for d in page if after is None or d.planned >= after]
            if len(found) >= limit or later is None:
                break
            body = {"cursor": later}
        return found[:limit]


def _problem(call: str, response: httpx.Response) -> str:
    try:
        word = response.json()["error"]
    except (KeyError, TypeError, ValueError):
        word = ""
    if word == "busy":
        return "the timetable server is busy, please try again in a moment"
    if word == "no_source":
        return "the timetable server got no answer"
    return f"{call}: HTTP {response.status_code}"


# -- places ----------------------------------------------------------------------------------


def _place_json(place: Place) -> dict[str, Any]:
    kind = KINDS.get(place.kind, "other")
    longest = MAX_STOP_ID if kind == "stop" else MAX_ID
    if not 0 < len(place.efa_id) <= longest or (kind == "stop" and "/" in place.efa_id):
        place, kind = Place.at(place.lat, place.lon, place.name), "coord"
    return {
        "id": place.efa_id,
        "name": place.name[:MAX_NAME],
        "lat": place.lat,
        "lon": place.lon,
        "kind": kind,
    }


def _place(data: Any) -> Place:
    lat, lon = _point(data)
    return Place(str(data["id"]), str(data["name"]), lat, lon, str(data["kind"]))


def _point(data: Any) -> Point:
    return float(data["lat"]), float(data["lon"])


# -- trips -----------------------------------------------------------------------------------


def _planned(time: Any) -> datetime | None:
    return datetime.fromisoformat(time["planned"]) if time else None


def _live(time: Any) -> datetime | None:
    """The expected time, only where there is live data."""
    return datetime.fromisoformat(time["live"]) if time and time["state"] == "live" else None


def _platform(name: Any) -> str:
    """'G5', as some timetables write it, is '5': journey.py adds the word."""
    return SHORT_PLATFORM.sub("", str(name or ""))


def _path(points: Any) -> tuple[Point, ...]:
    return tuple((float(lat), float(lon)) for lat, lon in points or ())


def _mode(data: Any) -> tuple[str, int]:
    words = f"{data.get('name') or ''} {data.get('operator') or ''}"
    if data["mode"] == "longDistance" and COACH.search(words):
        return "Fernbus", 5
    if data["mode"] not in MODES and FERRY.search(words):
        return "Fähre", 9
    return MODES.get(data["mode"], ("", -1))


def _notices(notes: Any) -> tuple[Notice, ...]:
    found: dict[str, Notice] = {}
    for note in notes or ():
        title, text = plain_text(note["title"]), plain_text(note["html"])
        if not title or NOTICE_NOISE.search(title):
            continue
        if len(text) > NOTICE_TEXT:
            text = text[: NOTICE_TEXT - 1].rstrip() + "…"
        url = str(note["url"] or "")
        found.setdefault(
            title, Notice(str(note["id"]), title, text, url if url.startswith("https://") else "")
        )
    return tuple(found.values())


def _leg(data: Any) -> Leg:
    start, end = data["from"], data["to"]
    departure, arrival = _planned(start.get("departure")), _planned(end.get("arrival"))
    if data["kind"] == "walk":
        way = timedelta(minutes=int(data["minutes"]))
        departure = departure or (arrival - way if arrival else None)
        arrival = arrival or (departure + way if departure else None)
    if departure is None or arrival is None:
        raise ValueError("a leg without times")
    leg = Leg(
        mode="footpath",
        line="",
        origin=str(start["name"]),
        destination=str(end["name"]),
        departure=departure,
        arrival=arrival,
        departure_estimated=_live(start.get("departure")),
        arrival_estimated=_live(end.get("arrival")),
        kind="walk",
        origin_id=str(start["id"]),
        destination_id=str(end["id"]),
        origin_coord=_point(start),
        destination_coord=_point(end),
        product_class=100,
        path=_path(data["path"]),
        platform=_platform(start.get("platform")),
        platform_planned=_platform(start.get("platformPlanned")),
        arrival_platform=_platform(end.get("platform")),
        backend="service",
    )
    if data["kind"] == "walk":
        return leg
    mode, product_class = _mode(data)
    return replace(
        leg,
        kind="ride",
        mode=mode,
        product_class=product_class,
        line=str(data["name"] or data["line"] or ""),
        direction=str(data["direction"] or ""),
        cancelled=bool(data["cancelled"]),
        long_distance=bool(data["longDistance"]),
        transfer=_path(data["transferPath"]),
        notices=_notices(data["notes"]),
        change_missed=bool(data["changeMissed"]),
    )


def _stay(before: Leg, after: Leg) -> Leg:
    """The vehicle goes on as ``after``: stay on board."""
    return replace(
        before,
        kind="stay",
        mode="nicht umsteigen",
        line="",
        direction="",
        origin=before.destination,
        origin_id=before.destination_id,
        origin_coord=before.destination_coord,
        departure=before.arrival,
        arrival=after.departure,
        departure_estimated=None,
        arrival_estimated=None,
        cancelled=False,
        long_distance=False,
        change_missed=False,
        product_class=97,
        path=(),
        transfer=(),
        platform="",
        platform_planned="",
        arrival_platform="",
        notices=(),
    )


def _journey(data: Any) -> Journey:
    legs: list[Leg] = []
    for raw in data["legs"]:
        leg = _leg(raw)
        if raw.get("stayOnBoard") and legs and legs[-1].ride:
            legs.append(_stay(legs[-1], leg))
        elif leg.kind == "walk" and legs and legs[-1].arrival_estimated is not None:
            # the way after a late ride is late, too
            late = legs[-1].arrival_estimated - legs[-1].arrival
            leg = replace(leg, arrival_estimated=leg.arrival_estimated or leg.arrival + late)
        legs.append(leg)
    if not legs:
        raise ValueError("a trip without legs")
    return Journey(tuple(legs), int(data["changes"]), str(data["ref"]))


def _departure(data: Any) -> Departure:
    time = data["time"]
    planned = _planned(time)
    if planned is None:
        raise ValueError("a departure without a time")
    return Departure(
        planned=planned,
        estimated=_live(time),
        line=str(data["name"] or data["line"] or ""),
        direction=str(data["direction"] or ""),
        platform=_platform(data["platform"]),
        mode=_mode(data)[0],
        cancelled=time["state"] == "cancelled",
        other_stop="" if data["sameStation"] else str(data["stopName"] or ""),
    )
