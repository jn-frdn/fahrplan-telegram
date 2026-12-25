"""Public transport connections from two EFA journey planners (rapidJSON interface).

Both speak the same EFA language. westfalenfahrplan.de (NWL) has live times for NRW;
efa-bw.de (NVBW) plans across all of Germany. Which one answers is decided from the places
picked, never from where the person is (same rules as the Fahrplan website):

- a stop ID like ``de:05711:5272`` names its state (05 = NRW); other places go by coordinates;
- a trip goes to NWL only when both ends are in NRW, else to NVBW;
- a place search asks both and merges (NWL knows addresses only in its own region).

IDs only NVBW understands are marked with ``BW_MARK`` so they keep their server in saved
places. Only addresses, stop IDs, search texts and coordinates are sent; times in requests
are Europe/Berlin.
"""

import html
import logging
import math
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

from fahrplanbot.httpbase import HttpClient
from fahrplanbot.region import in_nrw

log = logging.getLogger(__name__)

BERLIN = ZoneInfo("Europe/Berlin")
Backend = Literal["nwl", "bw"]
Finder = Literal["nwl", "bw", "service"]  # service: service.py
Point = tuple[float, float]  # (lat, lon)
BASES: dict[Backend, str] = {
    "nwl": "https://www.westfalenfahrplan.de/nwl-efa/",
    "bw": "https://www.efa-bw.de/nvbw/",
}
USER_AGENT = "fahrplan-bot (hobby trip planner)"
EFA_WORKERS = 40  # two per place search, for all of the bot's workers at once
TIMEOUT = 20.0  # seconds
BW_TRIP_TIMEOUT = 90.0  # NVBW plans across Germany; Stuttgart-Bielefeld D-Ticket only: 37-50 s
SECOND_SEARCH_TIMEOUT = 4.0  # NVBW's part of a place search
BW_MARK = "bw~"
# IDs only the service (service.py) understands: VVO's own, DELFI's numbers without a DHID.
SERVICE_ID = re.compile(r"^(vvo~|\d{12}$)")
DHID = re.compile(r"^de:(\d{2})\d{3}:")
NRW_STATE = "05"
# EFA product classes that aren't a ride.
STAY_ON_BOARD = {97}  # "nicht umsteigen": the vehicle continues as another line
NO_MOVE = {98}  # "gesicherter Anschluss": a guaranteed connection, no movement
WALK = {99, 100, 105}  # footpaths
# Not covered by the Deutschlandticket: long-distance trains (classes 14-16) and special
# fares. NVBW sends some (e.g. "ICE 1282", Flixbus) as other classes, so names count too.
LONG_DISTANCE_CLASSES = {14, 15, 16}
LONG_DISTANCE_NAME = re.compile(r"^(ICE?|ECE?|EN|NJ|RJX?|TGV|FLX|ES|THA) \S+")
SPECIAL_FARE = "Sondertarif"
COORD_SUFFIX = ":WGS84[dd.ddddd]"
MAX_CANDIDATES = 5
MAX_MERGED = 6
CLOSE_QUALITY = 30  # search results this close to the best match are ranked by distance
# Notices worth showing with a connection: the line, this trip, a closed stop. Others are about
# lifts, station halls and the like.
NOTICE_TYPES = {
    "lineInfo",
    "routeInfo",
    "tripMessage",
    "lineBlocking",
    "routeBlocking",
    "stopBlocking",
}
NOTICE_NOISE = re.compile(r"\bWC\b|WLAN|Klimaanlage|Bordbistro|Reservierung", re.IGNORECASE)
NOTICE_TEXT = 400  # characters


class TransitError(RuntimeError):
    """The journey planner failed or answered unexpectedly."""


@dataclass(frozen=True, slots=True)
class Place:
    """A resolved address or stop."""

    efa_id: str
    name: str
    lat: float
    lon: float
    kind: str = ""  # stop, address, poi, street, coord, ...

    @classmethod
    def at(cls, lat: float, lon: float, name: str) -> "Place":
        """A point on the map (e.g. a shared location), routed by its coordinates."""
        return cls(f"{lon:.5f}:{lat:.5f}{COORD_SUFFIX}", name, lat, lon, "coord")

    def km_to(self, other: "Place") -> float:
        """Rough distance (equirectangular; fine for ranking nearby places)."""
        x = math.radians(other.lon - self.lon) * math.cos(math.radians((self.lat + other.lat) / 2))
        y = math.radians(other.lat - self.lat)
        return 6371 * math.hypot(x, y)


@dataclass(frozen=True, slots=True)
class Notice:
    """Something the operator says about a line or trip: roadworks, a strike, …"""

    id: str
    title: str
    text: str = ""
    url: str = ""


@dataclass(frozen=True, slots=True)
class Leg:
    mode: str  # e.g. "Regionalbus", "Stadtbahn", "footpath"
    line: str  # e.g. "95", "" for walks
    origin: str
    destination: str
    departure: datetime  # planned
    arrival: datetime  # planned
    departure_estimated: datetime | None = None
    arrival_estimated: datetime | None = None
    kind: str = "ride"  # "ride", "walk", "stay" (stay on board) or "none"
    direction: str = ""  # the vehicle's final stop, as shown on it
    # to follow the vehicle (delay tracker): stop points, coordinates, vehicle and trip
    origin_id: str = ""
    destination_id: str = ""
    origin_coord: tuple[float, float] | None = None
    destination_coord: tuple[float, float] | None = None
    vehicle: str = ""  # the EFA line ID, e.g. "owl:31004: :R:6_0"
    trip_code: str = ""  # with ``vehicle`` and the planned departure: this one trip
    cancelled: bool = False
    long_distance: bool = False  # not covered by the Deutschlandticket
    # for the map: EFA's product class, the way driven or walked, the walk to the next ride
    product_class: int = -1
    path: tuple[Point, ...] = ()
    transfer: tuple[Point, ...] = ()
    platform: str = ""  # as signposted: "8", "Gleis 2", "Steig D", "4 A-C"
    platform_planned: str = ""
    arrival_platform: str = ""
    notices: tuple[Notice, ...] = ()
    backend: Finder = "nwl"  # who found it: vehicle and trip_code mean nothing to the other
    change_missed: bool = False  # the ride before arrives too late for this one

    @property
    def ride(self) -> bool:
        return self.kind == "ride"

    @property
    def minutes(self) -> int:
        return round((self.arrival - self.departure).total_seconds() / 60)

    @property
    def delay_minutes(self) -> int:
        if self.departure_estimated is None:
            return 0
        return round((self.departure_estimated - self.departure).total_seconds() / 60)

    @property
    def leaves(self) -> datetime:
        """Departure, live if known."""
        return self.departure_estimated or self.departure

    @property
    def arrives(self) -> datetime:
        """Arrival, live if known."""
        return self.arrival_estimated or self.arrival

    def stop(self, end: str) -> "Place | None":
        """The stop where this leg starts ("origin") or ends ("destination"), to search from."""
        stop_id = self.origin_id if end == "origin" else self.destination_id
        coord = self.origin_coord if end == "origin" else self.destination_coord
        if not stop_id or coord is None:
            return None
        name = self.origin if end == "origin" else self.destination
        stop_id = mark_id(self.backend, parent_stop(stop_id))
        return Place(stop_id, name, coord[0], coord[1], "stop")


@dataclass(frozen=True, slots=True)
class Journey:
    legs: tuple[Leg, ...]
    interchanges: int
    ref: str = ""  # the service finds it again by this

    @property
    def departure(self) -> datetime:
        return self.legs[0].departure

    @property
    def arrival(self) -> datetime:
        last = self.legs[-1]
        return last.arrival_estimated or last.arrival

    @property
    def rides(self) -> tuple[Leg, ...]:
        return tuple(leg for leg in self.legs if leg.ride)

    def steps(self) -> list[Leg]:
        """Rides, walks and "stay on board" points to show.

        Where the vehicle continues with the same line and direction, the rides are
        merged; where its line or direction changes, the "stay" leg is kept between them.
        """
        steps: list[Leg] = []
        stay: Leg | None = None
        for leg in self.legs:
            if leg.kind == "stay":
                stay = leg
            elif leg.kind == "ride" and stay is not None and steps and steps[-1].ride:
                if (leg.line, leg.direction) == (steps[-1].line, steps[-1].direction):
                    steps[-1] = replace(
                        steps[-1],
                        destination=leg.destination,
                        arrival=leg.arrival,
                        arrival_estimated=leg.arrival_estimated,
                        destination_id=leg.destination_id,
                        destination_coord=leg.destination_coord,
                        arrival_platform=leg.arrival_platform,
                        path=steps[-1].path + leg.path,
                        transfer=leg.transfer,
                    )
                else:
                    steps += [stay, leg]
                stay = None
            elif leg.kind in ("ride", "walk"):
                steps.append(leg)
                stay = None
        return steps


@dataclass(frozen=True, slots=True)
class NearbyStop:
    """A stop near a point, with the walk there (from the planner)."""

    place: Place
    metres: int
    walk_minutes: int


@dataclass(frozen=True, slots=True)
class Departure:
    """One departure on a stop's board."""

    planned: datetime
    estimated: datetime | None  # None: no live data for this ride
    line: str
    direction: str
    platform: str  # "" if unknown
    mode: str  # e.g. "Regionalbus"
    cancelled: bool
    other_stop: str = ""  # leaves from this stop next to the one asked for

    @property
    def delay_minutes(self) -> int:
        if self.estimated is None:
            return 0
        return round((self.estimated - self.planned).total_seconds() / 60)


def mark_id(backend: Finder, efa_id: str) -> str:
    """An ID as a server gave it, marked when only NVBW knows it."""
    if (
        backend != "bw"
        or DHID.match(efa_id)
        or efa_id.startswith(BW_MARK)
        or efa_id.endswith(COORD_SUFFIX)
    ):
        return efa_id
    return BW_MARK + efa_id


def raw_id(efa_id: str) -> str:
    """The ID to send, without the mark."""
    return efa_id.removeprefix(BW_MARK)


def is_nrw(place: Place) -> bool:
    match = DHID.match(raw_id(place.efa_id))
    return match.group(1) == NRW_STATE if match else in_nrw(place.lat, place.lon)


def backend_for_trip(origin: Place, destination: Place) -> Backend:
    return "nwl" if is_nrw(origin) and is_nrw(destination) else "bw"


def backend_for_stop(efa_id: str) -> Backend:
    """Who has a stop's departures: NWL in NRW and for its own IDs, else NVBW."""
    match = DHID.match(efa_id)
    if efa_id.startswith(BW_MARK) or (match and match.group(1) != NRW_STATE):
        return "bw"
    return "nwl"


def place_ref(backend: Backend, place: Place) -> tuple[str, str]:
    """(type, name) to name a place to a server: its own ID where that server knows it,
    else its coordinate."""
    efa_id = raw_id(place.efa_id)
    if SERVICE_ID.match(efa_id):
        return "coord", f"{place.lon:.5f}:{place.lat:.5f}{COORD_SUFFIX}"
    marked = place.efa_id.startswith(BW_MARK)
    portable = bool(DHID.match(efa_id)) or efa_id.endswith(COORD_SUFFIX)
    if portable or (backend == "bw") == marked:
        return ("coord" if efa_id.endswith(COORD_SUFFIX) else "any"), efa_id
    return "coord", f"{place.lon:.5f}:{place.lat:.5f}{COORD_SUFFIX}"


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _town_named(query: str, place: Place | None) -> bool:
    """Does the query name the place's town ("Dresden, Frauenkirche" for "dresden frauenk")?"""
    comma = place.name.find(", ") if place else -1
    if place is None or comma <= 0:
        return False
    town = re.split(r"[\s/(]", _fold(place.name[:comma]))[0]
    return len(town) >= 3 and town in re.split(r"[\s,]+", _fold(query))


SAME_SPOT_KM = 0.1


def merge_places(query: str, nwl: list[Place], bw: list[Place]) -> list[Place]:
    """One list from both servers' (each already ranked). NWL first, unless the query names
    the town of NVBW's best match but not of NWL's. NWL's guesses outside NRW other than stops
    are dropped when NVBW has answers (NWL has no addresses there and would offer a similar
    street in its own region instead). A place both know is listed once: the IDs of addresses
    differ, so the same name at the same spot counts too."""
    if not bw:
        return nwl[:MAX_MERGED]
    if not nwl:
        return bw[:MAX_MERGED]
    own = [p for p in nwl if p.kind == "stop" or is_nrw(p)]
    bw_first = _town_named(query, bw[0]) and not _town_named(query, own[0] if own else None)
    seen: set[str] = set()
    out: list[Place] = []
    for place in [*bw, *own] if bw_first else [*own, *bw]:
        key = raw_id(place.efa_id)
        known = any(p.name == place.name and p.km_to(place) < SAME_SPOT_KM for p in out)
        if key not in seen and not known:
            seen.add(key)
            out.append(place)
    return out[:MAX_MERGED]


class EfaClient(HttpClient):
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, transport=transport
        )
        self._pool = ThreadPoolExecutor(max_workers=EFA_WORKERS, thread_name_prefix="efa")

    def close(self) -> None:
        self._pool.shutdown(wait=False)
        self._http.close()

    def _get(
        self, endpoint: str, params: dict[str, str], backend: Backend, timeout: float = TIMEOUT
    ) -> Any:
        query = {
            "outputFormat": "rapidJSON",
            "coordOutputFormat": "WGS84[dd.ddddd]",
            "locationServerActive": "1",
            **params,
        }
        try:
            response = self._http.get(BASES[backend] + endpoint, params=query, timeout=timeout)
        except httpx.TimeoutException as e:
            raise TransitError("the timetable server took too long") from e
        except httpx.HTTPError as e:
            raise TransitError(f"{endpoint}: {type(e).__name__}") from e
        if response.status_code != httpx.codes.OK:
            raise TransitError(f"{endpoint}: HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as e:
            raise TransitError(f"{endpoint}: invalid JSON") from e

    def takes_long(self, origin: Place, destination: Place) -> bool:
        """Whether a search can take up to a minute."""
        return backend_for_trip(origin, destination) == "bw"

    def find_place(self, query: str) -> Place:
        """The best match for an address or stop name."""
        found = self.find_places(query)
        if not found:
            raise TransitError("address not found")  # not the address: it's logged
        return found[0]

    def find_places(self, query: str, near: Place | None = None) -> list[Place]:
        """Matches for an address, stop or place name from both servers; among similarly
        good matches, the ones closest to ``near`` first."""
        params = {"type_sf": "any", "name_sf": query}
        nwl = self._pool.submit(self._get, "XML_STOPFINDER_REQUEST", params, "nwl")
        bw = self._pool.submit(
            self._get, "XML_STOPFINDER_REQUEST", params, "bw", SECOND_SEARCH_TIMEOUT
        )
        nwl_error = nwl.exception()
        bw_error = bw.exception()
        if nwl_error is not None and bw_error is not None:
            raise nwl_error
        nwl_places = rank_places(nwl.result(), near) if nwl_error is None else []
        bw_places = (
            [replace(p, efa_id=mark_id("bw", p.efa_id)) for p in rank_places(bw.result(), near)]
            if bw_error is None
            else []
        )
        return merge_places(query, nwl_places, bw_places)

    def _trips(
        self, origin: Place, destination: Place, when: datetime, mode: str, *, dt_only: bool
    ) -> list[Journey]:
        backend = backend_for_trip(origin, destination)
        local = when.astimezone(BERLIN)
        from_type, from_name = place_ref(backend, origin)
        to_type, to_name = place_ref(backend, destination)
        params = {
            "type_origin": from_type,
            "name_origin": from_name,
            "type_destination": to_type,
            "name_destination": to_name,
            "itdDate": f"{local:%Y%m%d}",
            "itdTime": f"{local:%H%M}",
            "itdTripDateTimeDepArr": mode,
            "calcNumberOfTrips": "5",
            "useRealtime": "1",
        }
        if dt_only:
            params["excludedMeans"] = "checkbox"
            params |= {f"exclMOT_{c}": "1" for c in sorted(LONG_DISTANCE_CLASSES)}
        timeout = BW_TRIP_TIMEOUT if backend == "bw" else TIMEOUT
        answer = self._get("XML_TRIP_REQUEST2", params, backend, timeout)
        journeys = parse_journeys(answer, backend)
        if dt_only:  # the server plans some anyway (see LONG_DISTANCE_NAME)
            journeys = [j for j in journeys if not any(leg.long_distance for leg in j.legs)]
        unique = {
            (j.departure, tuple((leg.line, leg.origin) for leg in j.rides)): j for j in journeys
        }
        return list(unique.values())

    def journeys(
        self, origin: Place, destination: Place, arrive_by: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        """Journeys that arrive by ``arrive_by``, latest departure first."""
        found = self._trips(origin, destination, arrive_by, "arr", dt_only=dt_only)
        return sorted(
            (j for j in found if j.arrival <= arrive_by), key=lambda j: j.departure, reverse=True
        )

    def departures(
        self, origin: Place, destination: Place, leave_at: datetime, *, dt_only: bool = False
    ) -> list[Journey]:
        """Journeys that leave at ``leave_at`` or later, earliest first."""
        found = self._trips(origin, destination, leave_at, "dep", dt_only=dt_only)
        return sorted((j for j in found if j.departure >= leave_at), key=lambda j: j.departure)

    def ride(self, leg: Leg) -> Leg:
        """The ride with live times and platforms from its vehicle's stop list."""
        if leg.backend == "service" or not (
            leg.vehicle and leg.trip_code and leg.origin_id and leg.destination_id
        ):
            raise TransitError("this ride can't be followed")
        local = leg.departure.astimezone(BERLIN)
        params = {
            "line": leg.vehicle,
            "stop": leg.origin_id,
            "tripCode": leg.trip_code,
            "date": f"{local:%Y%m%d}",
            "time": f"{local:%H%M}",
            "tStOTType": "all",
            "useRealtime": "1",
        }
        return parse_ride(self._get("XML_STOPSEQCOORD_REQUEST", params, leg.backend), leg)

    def stops_near(self, place: Place) -> list[NearbyStop]:
        """Stops near a point, closest first (with the walk there)."""
        backend: Backend = "nwl" if in_nrw(place.lat, place.lon) else "bw"
        name = f"{place.lon:.5f}:{place.lat:.5f}{COORD_SUFFIX}"
        params = {"type_sf": "coord", "name_sf": name}
        return parse_nearby(self._get("XML_STOPFINDER_REQUEST", params, backend), backend)

    def board(self, stop: Place, after: datetime | None = None, limit: int = 10) -> list[Departure]:
        """The next departures at a stop (from ``after``, else from now), with live times."""
        if SERVICE_ID.match(stop.efa_id):
            raise TransitError("this stop isn't known here, please search for it again")
        params = {
            "type_dm": "stop",
            "name_dm": raw_id(stop.efa_id),
            "mode": "direct",
            "useRealtime": "1",  # without it, "estimated" is planned - 1 s
            "limit": str(limit),
        }
        if after is not None:
            local = after.astimezone(BERLIN)
            params |= {
                "itdDate": f"{local:%Y%m%d}",
                "itdTime": f"{local:%H%M}",
                "itdDateTimeDepArr": "dep",
            }
        return parse_board(self._get("XML_DM_REQUEST", params, backend_for_stop(stop.efa_id)))


def place_json(place: Place) -> dict[str, Any]:
    return {
        "id": place.efa_id,
        "name": place.name,
        "lat": place.lat,
        "lon": place.lon,
        "kind": place.kind,
    }


def place_from_json(data: dict[str, Any]) -> Place:
    return Place(
        str(data["id"]),
        str(data["name"]),
        float(data["lat"]),
        float(data["lon"]),
        str(data.get("kind", "")),
    )


LEG_TIMES = ("departure", "arrival", "departure_estimated", "arrival_estimated")


def journey_json(journey: Journey) -> dict[str, Any]:
    """To keep a connection; without the way on the map and the notices, which are long."""
    legs = []
    for leg in journey.legs:
        data = asdict(replace(leg, path=(), transfer=(), notices=()))
        for key in LEG_TIMES:
            data[key] = data[key].isoformat() if data[key] is not None else None
        if not leg.change_missed:
            del data["change_missed"]
        legs.append(data)
    saved = {"legs": legs, "changes": journey.interchanges}
    return saved | ({"ref": journey.ref} if journey.ref else {})


def journey_from_json(data: dict[str, Any]) -> Journey:
    legs = []
    for leg in data["legs"]:
        values = {**leg, "path": (), "transfer": (), "notices": ()}
        for key in LEG_TIMES:
            values[key] = _time(values.get(key))
        for key in ("origin_coord", "destination_coord"):
            values[key] = tuple(values[key]) if values.get(key) else None
        legs.append(Leg(**values))
    return Journey(tuple(legs), int(data["changes"]), str(data.get("ref", "")))


def parent_stop(stop_id: str) -> str:
    """'de:05711:5500:72:74' (a platform) -> 'de:05711:5500' (the stop)."""
    parts = stop_id.split(":")
    return ":".join(parts[:3]) if len(parts) > 3 and parts[0].isalpha() else stop_id


def rank_places(data: Any, near: Place | None) -> list[Place]:
    """Places from a stop finder answer: good matches first, nearby ones among equals."""
    found: list[tuple[int, Place]] = []
    for loc in (data.get("locations") if isinstance(data, dict) else None) or []:
        try:
            lat, lon = loc["coord"]
            place = Place(
                str(loc["id"]), str(loc["name"]), float(lat), float(lon), str(loc.get("type", ""))
            )
            quality = int(loc.get("matchQuality") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if place.efa_id not in {p.efa_id for _, p in found}:
            found.append((quality, place))
    if not found:
        return []
    best = max(q for q, _ in found)

    def key(item: tuple[int, Place]) -> tuple[bool, float, int]:
        quality, place = item
        far = place.km_to(near) if near is not None else 0.0
        return (quality < best - CLOSE_QUALITY, far, -quality)

    return [place for _, place in sorted(found, key=key)[:MAX_CANDIDATES]]


def _kind(product_class: Any) -> str:
    if product_class in STAY_ON_BOARD:
        return "stay"
    if product_class in NO_MOVE:
        return "none"
    if product_class in WALK:
        return "walk"
    return "ride"


def _time(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _coord(stop: Any) -> tuple[float, float] | None:
    coord = stop.get("coord") if isinstance(stop, dict) else None
    try:
        return (float(coord[0]), float(coord[1])) if coord else None
    except (IndexError, TypeError, ValueError):
        return None


def _path(coords: Any) -> tuple[Point, ...]:
    """A line on the map ([[lat, lon], …]); points that aren't numbers are left out."""
    points = (_coord({"coord": c}) for c in coords) if isinstance(coords, list) else ()
    return tuple(p for p in points if p is not None)


def _cancelled(*parts: Any) -> bool:
    """Whether a leg or stop says it's cancelled (realtimeStatus, isCancelled)."""
    for part in parts:
        if not isinstance(part, dict):
            continue
        status = part.get("realtimeStatus") or []
        if part.get("isCancelled") or any("CANCEL" in str(s).upper() for s in status):
            return True
    return False


def _line(transport: dict[str, Any]) -> tuple[str, bool]:
    """(what the vehicle is called, whether its name says long-distance)."""
    name = LONG_DISTANCE_NAME.match(str(transport.get("name") or ""))
    long_name = name.group(0) if name else ""
    line = transport.get("disassembledName") or long_name or transport.get("number") or ""
    return str(line), bool(long_name)


def _platforms(stop: dict[str, Any]) -> tuple[str, str]:
    """(platform now, platform planned), "" where unknown."""
    properties = stop.get("properties") or {}
    now = str(properties.get("platformName") or "").strip()
    return now, str(properties.get("plannedPlatformName") or "").strip()


def plain_text(text: Any) -> str:
    """HTML as one line of plain text."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())


def parse_notices(infos: Any) -> tuple[Notice, ...]:
    """The notices about a line or trip in a leg's ``infos``."""
    found: dict[str, Notice] = {}
    for info in infos if isinstance(infos, list) else []:
        links = info.get("infoLinks") if isinstance(info, dict) else None
        if not isinstance(links, list) or not links or info.get("type") not in NOTICE_TYPES:
            continue
        link = links[0] if isinstance(links[0], dict) else {}
        title = plain_text(link.get("title") or link.get("urlText") or link.get("subtitle"))
        if not title or NOTICE_NOISE.search(title):
            continue
        text = plain_text(link.get("content"))
        if len(text) > NOTICE_TEXT:
            text = text[: NOTICE_TEXT - 1].rstrip() + "…"
        url = str(link.get("url") or "")
        if not url.startswith("https://"):  # some are "http://nohost"
            url = ""
        found.setdefault(title, Notice(str(info.get("id") or title), title, text, url))
    return tuple(found.values())


def _find_stop(stops: list[Any], stop_id: str, field: str, planned: datetime) -> Any:
    """The stop in a vehicle's list: by ID and time (a ring line comes by twice), else its
    station at that time (another platform now), else by ID alone."""
    at = [s for s in stops if _time(s.get(field)) == planned]
    for stop in at:
        if stop.get("id") == stop_id:
            return stop
    for stop in at:
        if parent_stop(str(stop.get("id") or "")) == parent_stop(stop_id):
            return stop
    return next((s for s in stops if s.get("id") == stop_id), None)


def parse_ride(data: Any, leg: Leg) -> Leg:
    """``leg`` with what its vehicle's stop list says now."""
    try:
        raw = data["leg"]
        stops = raw.get("stopSequence") or []
        start = _find_stop(stops, leg.origin_id, "departureTimePlanned", leg.departure)
        end = _find_stop(stops, leg.destination_id, "arrivalTimePlanned", leg.arrival)
        if start is None or end is None:
            raise TransitError("the ride's stops weren't in its stop list")
        platform, planned = _platforms(start)
        return replace(
            leg,
            departure_estimated=_time(start.get("departureTimeEstimated")),
            arrival_estimated=_time(end.get("arrivalTimeEstimated")),
            cancelled=_cancelled(raw, start, end),
            platform=platform or leg.platform,
            platform_planned=planned or leg.platform_planned,
            arrival_platform=_platforms(end)[0] or leg.arrival_platform,
        )
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise TransitError(f"Unexpected ride data: {type(e).__name__}") from e


def parse_nearby(data: Any, backend: Backend) -> list[NearbyStop]:
    """The stops the planner assigns to a coordinate, closest first."""
    locations = data.get("locations") if isinstance(data, dict) else None
    first = locations[0] if isinstance(locations, list) and locations else {}
    found = []
    for stop in (first.get("assignedStops") if isinstance(first, dict) else None) or []:
        try:
            lat, lon = stop["coord"]
            stop_id = mark_id(backend, str(stop["id"]))
            place = Place(stop_id, str(stop["name"]), float(lat), float(lon), "stop")
            found.append(NearbyStop(place, int(stop["distance"]), int(stop.get("duration") or 0)))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(found, key=lambda s: s.metres)


def parse_board(data: Any) -> list[Departure]:
    """Departures from a board's answer (events without a planned time are skipped)."""
    events = data.get("stopEvents") if isinstance(data, dict) else None
    found = []
    for item in events or []:
        try:
            planned = _time(item.get("departureTimePlanned"))
            if planned is None:
                continue
            transport = item.get("transportation") or {}
            found.append(
                Departure(
                    planned=planned,
                    estimated=_time(item.get("departureTimeEstimated")),
                    line=_line(transport)[0],
                    direction=str((transport.get("destination") or {}).get("name") or ""),
                    platform=_platforms(item.get("location") or {})[0],
                    mode=str((transport.get("product") or {}).get("name") or ""),
                    cancelled=_cancelled(item),
                )
            )
        except (AttributeError, TypeError, ValueError):
            continue
    return found


def parse_journeys(data: Any, backend: Backend = "nwl") -> list[Journey]:
    journeys = []
    try:
        for raw in data.get("journeys") or []:
            legs = []
            for leg in raw.get("legs") or []:
                origin, dest = leg["origin"], leg["destination"]
                transport = leg.get("transportation") or {}
                product = transport.get("product") or {}
                line, long_name = _line(transport)
                platform, platform_planned = _platforms(origin)
                departure = _time(origin.get("departureTimePlanned"))
                arrival = _time(dest.get("arrivalTimePlanned"))
                if departure is None or arrival is None:
                    continue
                legs.append(
                    Leg(
                        mode=str(product.get("name") or ""),
                        line=line,
                        origin=str(origin.get("name") or ""),
                        destination=str(dest.get("name") or ""),
                        departure=departure,
                        arrival=arrival,
                        departure_estimated=_time(origin.get("departureTimeEstimated")),
                        arrival_estimated=_time(dest.get("arrivalTimeEstimated")),
                        kind=_kind(product.get("class")),
                        direction=str((transport.get("destination") or {}).get("name") or ""),
                        origin_id=str(origin.get("id") or ""),
                        destination_id=str(dest.get("id") or ""),
                        origin_coord=_coord(origin),
                        destination_coord=_coord(dest),
                        vehicle=str(transport.get("id") or ""),
                        trip_code=str((transport.get("properties") or {}).get("tripCode") or ""),
                        cancelled=_cancelled(leg, origin, dest),
                        long_distance=long_name
                        or product.get("class") in LONG_DISTANCE_CLASSES
                        or SPECIAL_FARE in str(product.get("name") or ""),
                        product_class=int(product.get("class") or 0),
                        path=_path(leg.get("coords")),
                        transfer=_path((leg.get("interchange") or {}).get("coords")),
                        platform=platform,
                        platform_planned=platform_planned,
                        arrival_platform=_platforms(dest)[0],
                        notices=parse_notices(leg.get("infos")),
                        backend=backend,
                    )
                )
            if legs:
                journeys.append(Journey(tuple(legs), int(raw.get("interchanges") or 0)))
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise TransitError(f"Unexpected journey data: {e}") from e
    return journeys
