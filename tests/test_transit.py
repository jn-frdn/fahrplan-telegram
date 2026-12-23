from dataclasses import replace
from datetime import datetime
from typing import Any

import httpx
import pytest

from fahrplanbot.region import in_nrw
from fahrplanbot.transit import (
    BERLIN,
    BW_MARK,
    EfaClient,
    Notice,
    Place,
    TransitError,
    backend_for_stop,
    backend_for_trip,
    journey_from_json,
    journey_json,
    mark_id,
    merge_places,
    parse_board,
    parse_journeys,
    parse_nearby,
    parse_notices,
    parse_ride,
    place_ref,
    rank_places,
    raw_id,
)
from tests.helpers import CAFE, JAHNPLATZ, STUTTGART, TRIPS, leg


@pytest.mark.parametrize(
    ("lat", "lon", "inside"),
    [
        (52.03, 8.53, True),  # Bielefeld
        (50.94, 6.96, True),  # Köln
        (51.51, 7.47, True),  # Dortmund
        (52.27, 8.05, False),  # Osnabrück (Lower Saxony)
        (48.78, 9.18, False),  # Stuttgart
        (52.52, 13.40, False),  # Berlin
        (50.11, 8.68, False),  # Frankfurt
    ],
)
def test_in_nrw(lat: float, lon: float, inside: bool) -> None:
    assert in_nrw(lat, lon) is inside


def test_backend_choice() -> None:
    assert backend_for_trip(JAHNPLATZ, CAFE) == "nwl"
    assert backend_for_trip(JAHNPLATZ, STUTTGART) == "bw"
    assert backend_for_trip(STUTTGART, JAHNPLATZ) == "bw"
    # a stop ID names its state, whatever the coordinates say
    odd = Place("de:08111:1", "Somewhere", 52.03, 8.53, "stop")
    assert backend_for_trip(JAHNPLATZ, odd) == "bw"


def test_ids_keep_their_server() -> None:
    assert mark_id("bw", "streetID:123") == f"{BW_MARK}streetID:123"
    assert mark_id("bw", "de:08111:6118") == "de:08111:6118"  # stop IDs work on both
    assert mark_id("nwl", "streetID:1") == "streetID:1"
    assert raw_id(f"{BW_MARK}x") == "x"
    bw_street = Place(f"{BW_MARK}streetID:9", "Stuttgart, Some street", 48.8, 9.2, "street")
    assert place_ref("bw", bw_street) == ("any", "streetID:9")
    nwl_street = Place("streetID:7", "Bielefeld, Cafe street", 52.0, 8.5, "street")
    assert place_ref("bw", nwl_street) == ("coord", "8.50000:52.00000:WGS84[dd.ddddd]")
    assert place_ref("nwl", nwl_street) == ("any", "streetID:7")
    assert place_ref("bw", JAHNPLATZ) == ("any", "de:05711:5500")


def test_merge_places() -> None:
    nwl_guess = Place("streetID:1", "Bielefeld, Frauenkirchstraße", 52.0, 8.5, "street")
    nwl_far = Place("poiID:2", "Dresden, Frauenkirche", 51.05, 13.74, "poi")
    dresden = Place(f"{BW_MARK}poiID:3", "Dresden, Frauenkirche", 51.05, 13.74, "poi")
    merged = merge_places("dresden frauenk", [nwl_guess, nwl_far], [dresden])
    assert merged == [dresden, nwl_guess]  # NWL's far-away guess dropped, town named: NVBW first
    assert merge_places("jahnplatz", [JAHNPLATZ], [JAHNPLATZ]) == [JAHNPLATZ]
    assert merge_places("x", [], [dresden]) == [dresden]
    house = Place("streetID:1:NWL", "Testdorf, Musterweg 3", 52.0, 8.5, "singlehouse")
    same = replace(house, efa_id=f"{BW_MARK}streetID:1:b_w")
    other = replace(same, efa_id=f"{BW_MARK}streetID:2:b_w", lat=52.1)  # a namesake elsewhere
    assert merge_places("musterweg 3", [house], [same, other]) == [house, other]


def test_long_distance_rides_are_marked() -> None:
    data = {
        "journeys": [
            {
                "interchanges": 1,
                "legs": [
                    leg(0, "Zug", None, ("A", "10:00"), ("B", "11:00"),
                        name="ICE 1282 Wilder Kaiser", number="1282"),
                    leg(7, "Flixbus (Sondertarif)", "027", ("B", "11:10"), ("C", "12:00")),
                    leg(13, "R-Bahn", "RE4", ("C", "12:10"), ("D", "13:00"), name="R-Bahn RE4"),
                ],
            }
        ]
    }  # fmt: skip
    ice, flix, regional = parse_journeys(data)[0].legs
    assert (ice.line, ice.long_distance) == ("ICE 1282", True)
    assert (flix.line, flix.long_distance) == ("027", True)
    assert (regional.line, regional.long_distance) == ("RE4", False)


def trip_answer(*legs: dict[str, Any]) -> dict[str, Any]:
    return {"journeys": [{"interchanges": 0, "legs": [lg]} for lg in legs]}


def test_trips_pick_the_server_and_filter_for_the_deutschlandticket() -> None:
    asked: list[httpx.URL] = []
    answer = trip_answer(
        leg(0, "Zug", None, ("A", "10:00"), ("B", "11:00"), name="IC 2049 InterCity"),
        leg(13, "R-Bahn", "RE4", ("A", "10:05"), ("B", "11:30")),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url)
        return httpx.Response(200, json=answer)

    when = datetime(2026, 12, 18, 10, 0, tzinfo=BERLIN)
    with EfaClient(httpx.MockTransport(handler)) as efa:
        assert len(efa.departures(STUTTGART, JAHNPLATZ, when)) == 2
        assert asked[-1].host == "www.efa-bw.de"
        assert "exclMOT_14" not in asked[-1].params
        found = efa.departures(STUTTGART, JAHNPLATZ, when, dt_only=True)
        assert [j.rides[0].line for j in found] == ["RE4"]
        assert asked[-1].params["exclMOT_15"] == "1"
        efa.departures(JAHNPLATZ, CAFE, when)
        assert asked[-1].host == "www.westfalenfahrplan.de"
        assert asked[-1].params["name_origin"] == "de:05711:5500"


def test_search_asks_both_servers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.efa-bw.de":
            return httpx.Response(200, json={"locations": [
                {"id": "streetID:5", "name": "Stuttgart, Königstraße", "type": "street",
                 "coord": [48.78, 9.18], "matchQuality": 900}]})  # fmt: skip
        return httpx.Response(503)

    with EfaClient(httpx.MockTransport(handler)) as efa:
        (found,) = efa.find_places("Königstraße Stuttgart")
        assert found.efa_id == f"{BW_MARK}streetID:5"
        with pytest.raises(TransitError):
            EfaClient(httpx.MockTransport(lambda _: httpx.Response(500))).find_places("x")


def test_rank_places_prefers_good_and_nearby_matches() -> None:
    def location(place: Place, quality: int) -> dict[str, Any]:
        return {"id": place.efa_id, "name": place.name, "type": place.kind,
                "coord": [place.lat, place.lon], "matchQuality": quality}  # fmt: skip

    far = Place("de:3", "Gelsenkirchen, Hbf", 51.5, 7.1, "stop")
    near = Place("de:4", "Bielefeld, Hbf", 52.03, 8.53, "stop")
    poor = Place("de:5", "Bielefeld, Hbf/Nord", 52.03, 8.53, "stop")
    data = {"locations": [location(far, 992), location(poor, 900), location(near, 980)]}
    assert rank_places(data, CAFE) == [near, far, poor]
    assert rank_places(data, None) == [far, near, poor]


# -- platforms, notices, boards, one vehicle ---------------------------------------------------


def platform(now: str, planned: str) -> dict[str, Any]:
    return {"platform": "91", "platformName": now, "plannedPlatformName": planned}


def test_platforms_and_keeping_a_journey() -> None:
    raw = leg(13, "Regionalzug", "RE82", ("A", "10:33"), ("B", "10:44"))
    raw["origin"]["properties"] = platform("9", "8")
    raw["destination"]["properties"] = platform("1", "1")
    raw["coords"] = [[52.0, 8.5], [52.1, 8.6]]
    raw["origin"]["coord"] = [52.0, 8.5]
    [journey] = parse_journeys({"journeys": [{"legs": [raw]}]}, "bw")
    [ride] = journey.legs
    assert (ride.platform, ride.platform_planned, ride.arrival_platform) == ("9", "8", "1")
    kept = journey_from_json(journey_json(journey))
    assert kept.legs[0].path == ()
    assert kept.legs[0].origin_coord == (52.0, 8.5)
    assert kept.legs[0].backend == "bw"
    assert (kept.departure, kept.arrival) == (journey.departure, journey.arrival)
    for other in parse_journeys(TRIPS):
        assert journey_from_json(journey_json(other)) == other


def test_notices() -> None:
    def info(kind: str, title: str, content: str = "", url: str = "") -> dict[str, Any]:
        link = {"title": title, "content": content, "url": url}
        return {"id": title, "type": kind, "infoLinks": [link]}

    found = parse_notices(
        [
            info(
                "lineInfo",
                "Roadworks &amp; more",
                "<div><b>Until</b>&nbsp;May</div>",
                "https://x.de/a",
            ),
            info("lineInfo", "Roadworks &amp; more"),  # twice
            info("tripMessage", "Repairs", "x" * 900, "http://nohost"),
            info("tripMessage", "Kein behindertengerechtes WC im Zug."),
            info("infrastructure", "Lift 3 is out of order"),
            {"type": "lineInfo"},
            "odd",
        ]
    )
    assert found[0] == Notice(
        "Roadworks &amp; more", "Roadworks & more", "Until May", "https://x.de/a"
    )
    assert [n.title for n in found] == ["Roadworks & more", "Repairs"]
    assert found[1].url == ""
    assert len(found[1].text) == 400
    assert parse_notices(None) == ()


def test_board_and_nearby() -> None:
    event = {
        "departureTimePlanned": "2026-12-18T10:00:00Z",
        "departureTimeEstimated": "2026-12-18T10:04:00Z",
        "location": {"properties": platform("6", "6")},
        "transportation": {
            "name": "ICE 615 InterCityExpress",
            "number": "615",
            "product": {"name": "Zug"},
            "destination": {"name": "München"},
        },
    }
    [found] = parse_board({"stopEvents": [event, {"no": "time"}, None]})
    assert (found.line, found.delay_minutes, found.platform) == ("ICE 615", 4, "6")
    assert parse_board({}) == []
    stops = [
        {"id": "42", "name": "Far", "coord": [48.0, 9.0], "distance": 300, "duration": 4},
        {"id": "de:08111:1", "name": "Near", "coord": [48.0, 9.0], "distance": 20},
        {"id": "broken"},
    ]
    near = parse_nearby({"locations": [{"assignedStops": stops}]}, "bw")
    assert [n.place.efa_id for n in near] == ["de:08111:1", "bw~42"]


def test_whose_board() -> None:
    assert backend_for_stop("de:05711:5272") == "nwl"
    assert backend_for_stop("23005711") == "nwl"
    assert backend_for_stop("de:08111:6115") == "bw"
    assert backend_for_stop("bw~42") == "bw"


def test_ride_asks_the_server_that_found_it() -> None:
    asked: list[httpx.URL] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url)
        start = {
            "id": "de:05315:1:2:9",  # another platform now
            "departureTimePlanned": "2026-12-18T10:33:00Z",
            "departureTimeEstimated": "2026-12-18T10:40:00Z",
            "properties": platform("9", "8"),
        }
        end = {"id": "de:06412:1:1:1", "arrivalTimePlanned": "2026-12-18T10:44:00Z"}
        return httpx.Response(200, json={"leg": {"stopSequence": [start, end]}})

    raw = leg(16, "Zug", "", ("A", "10:33"), ("B", "10:44"), name="ICE 1")
    raw["origin"]["id"], raw["destination"]["id"] = "de:05315:1:2:8", "de:06412:1:1:1"
    raw["transportation"] |= {"id": "ddb:1", "properties": {"tripCode": 5}}
    [journey] = parse_journeys({"journeys": [{"legs": [raw]}]}, "bw")
    with EfaClient(httpx.MockTransport(answer)) as client:
        ride = client.ride(journey.legs[0])
        with pytest.raises(TransitError):
            client.ride(parse_journeys(TRIPS)[0].rides[0])  # nothing to follow it by
    assert ride.delay_minutes == 7
    assert (ride.platform, ride.arrival_estimated, ride.cancelled) == ("9", None, False)
    [url] = asked
    assert (url.host, url.params["time"], url.params["tripCode"]) == ("www.efa-bw.de", "1133", "5")
    with pytest.raises(TransitError):
        parse_ride({"leg": {"stopSequence": []}}, journey.legs[0])
