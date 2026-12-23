import base64
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from fahrplanbot.route_map import (
    DARK,
    FERRY,
    MAX_REQUEST,
    MapError,
    MapRenderer,
    encode_polyline,
    route_lines,
    route_marks,
    route_request,
    short_name,
)
from fahrplanbot.transit import Journey, parse_journeys
from tests.helpers import leg

HOME, STOP_A, STOP_B, STOP_C = (52.0, 8.5), (52.001, 8.501), (52.01, 8.52), (52.0101, 8.5201)
WORK = (52.02, 8.56)


def on_map(raw: dict[str, Any], *points: tuple[float, float], **more: Any) -> dict[str, Any]:
    raw["origin"]["coord"], raw["destination"]["coord"] = list(points[0]), list(points[-1])
    return {**raw, "coords": [list(p) for p in points], **more}


def journey(*legs: dict[str, Any]) -> Journey:
    return parse_journeys({"journeys": [{"interchanges": 1, "legs": list(legs)}]})[0]


def with_change(**more: Any) -> Journey:
    """Walk, tram, change on foot, bus."""
    walk = leg(100, "footpath", "", ("Bielefeld, Home", "10:12"), ("Bielefeld, A", "10:15"))
    tram = leg(3, "Stadtbahn", "1", ("Bielefeld, A", "10:15"), ("Bielefeld, B", "10:27"))
    bus = leg(6, "Regionalbus", "95", ("Bielefeld, C", "10:33"), ("Bielefeld, Work", "10:44"))
    return journey(
        on_map(walk, HOME, STOP_A),
        on_map(tram, STOP_A, (52.005, 8.51), STOP_B, **more),
        on_map(bus, STOP_C, WORK),
    )


def badge(marker: str) -> tuple[str, str] | None:
    """(colour, number) of a marker that is a line badge."""
    icon = marker.split("|")[1]
    if not icon.startswith("data:"):
        return None
    svg = base64.b64decode(icon.partition(",")[2]).decode()
    found = re.search(r'<rect .*fill="(#\w+)".*<path .*<text [^>]*>([^<]*)<', svg)
    return (found[1], found[2]) if found else None


def badges(request: str | None) -> list[tuple[str, str]]:
    assert request is not None
    return [b for m in parse_qs(urlsplit(request).query)["marker"] if (b := badge(m))]


def test_badges() -> None:
    assert badges(route_request(with_change())) == [("#a84700", "1"), ("#6b3fa0", "95")]
    ice = leg(16, "Zug", "ICE 654 <&>", ("A", "10:33"), ("B", "10:44"))
    far = journey(on_map(ice, (52.0, 8.0), (52.0, 12.0)))
    assert badges(route_request(far)) == [("#3949ab", "ICE 654 &lt;&amp;")]  # cut, and escaped
    ferry = journey(on_map(leg(9, "Fähre", "", ("A", "10:33"), ("B", "10:44")), HOME, WORK))
    assert badges(route_request(ferry)) == [("#5a6270", "")]  # no number: only the vehicle
    assert FERRY in str(route_lines(ferry)[0])


def test_badge_beside_a_short_ride() -> None:
    tram = leg(3, "Stadtbahn", "1", ("Here", "10:15"), ("There", "10:27"))
    train = leg(13, "Regionalzug", "RE6", ("There", "10:33"), ("Far", "11:44"))
    trip = journey(on_map(tram, HOME, STOP_A), on_map(train, STOP_A, (52.0, 10.5)))
    assert badges(route_request(trip)) == [("#a84700", "1"), ("#a1233a", "RE6")]


def test_encode_polyline() -> None:  # the example of Google's format description
    points = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert encode_polyline(points) == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"


def test_lines_and_marks() -> None:
    found = with_change()
    assert [(line.colour, line.points) for line in route_lines(found)] == [
        ("walk", (HOME, STOP_A)),
        ("walk", (STOP_B, STOP_C)),  # the change: a straight line between the stops
        ("#a84700", (STOP_A, (52.005, 8.51), STOP_B)),
        ("#6b3fa0", (STOP_C, WORK)),
    ]
    assert [(m.icon, m.name, m.at) for m in route_marks(found)] == [
        ("start", "Bielefeld, Home", HOME),
        ("end", "Bielefeld, Work", WORK),
        ("change", "Bielefeld, C", STOP_C),
    ]
    path = [list(STOP_B), [52.0099, 8.5202], list(STOP_C)]  # the server's own footpath
    walked = route_lines(with_change(interchange={"coords": path}))[1]
    assert walked.points == (STOP_B, (52.0099, 8.5202), STOP_C)


def test_staying_on_board_is_no_change() -> None:
    first = leg(6, "Regionalbus", "44", ("A", "10:15"), ("B", "10:27"))
    stay = leg(97, "nicht umsteigen", "", ("B", "10:27"), ("B", "10:28"))
    same = leg(6, "Regionalbus", "44", ("B", "10:28"), ("C", "10:44"))
    other = leg(6, "Regionalbus", "95", ("B", "10:28"), ("C", "10:44"))
    merged = journey(on_map(first, HOME, STOP_B), stay, on_map(same, STOP_B, WORK))
    assert [line.points for line in route_lines(merged)] == [(HOME, STOP_B, STOP_B, WORK)]
    renamed = journey(on_map(first, HOME, STOP_B), stay, on_map(other, STOP_B, WORK))
    assert len(route_lines(renamed)) == 2
    for found in (merged, renamed):
        assert [m.icon for m in route_marks(found)] == ["start", "end"]


def test_request() -> None:
    request = route_request(with_change())
    assert request is not None
    url = urlsplit(request)
    assert url.path.startswith("/styles/light/static/8.530000,52.01")
    assert url.path.endswith("/648x432@2x.jpg")
    query = parse_qs(url.query)
    assert len(query["path"]) == 4
    assert query["path"][2].startswith("stroke:#a84700|width:5|border:#ffffff|borderwidth:2|enc:")
    icons = [m.split("|")[1] for m in query["marker"] if not badge(m)]
    assert icons[:3] == ["change.svg", "end.svg", "start.svg"]  # the start on top
    assert all(icon.startswith("data:image/svg+xml;base64,") for icon in icons[3:])
    assert 2 <= len(icons[3:]) <= 3


def test_always_3_to_2() -> None:
    train = leg(16, "Zug", "1", ("A", "10:33"), ("B", "10:44"))
    request = route_request(journey(on_map(train, (53.55, 10.0), (48.14, 11.56))))  # north-south
    assert request is not None
    assert "/648x432@2x.jpg?" in request


def test_dark_request() -> None:
    request = route_request(with_change(), DARK)
    assert request is not None
    assert request.startswith("/styles/dark/static/")
    query = parse_qs(urlsplit(request).query)
    assert query["path"][0].startswith("stroke:#a3abb7|width:4|border:#e8eaed|")
    assert query["path"][2].startswith("stroke:#a84700|")
    assert "|start-dark.svg|" in query["marker"][2]


def test_request_without_coordinates_or_distance() -> None:
    bus = leg(6, "Regionalbus", "95", ("A", "10:33"), ("B", "10:44"))
    assert route_request(journey(bus)) is None
    assert route_request(journey(on_map(bus, HOME, HOME))) is None


def test_long_routes_stay_short_enough() -> None:
    zigzag = [(48 + i / 4000, 9 + (i % 7) / 5) for i in range(20_000)]
    train = leg(16, "Zug", "1", ("A", "10:33"), ("B", "10:44"))
    request = route_request(journey(on_map(train, *zigzag)))
    assert request is None or len(request) <= MAX_REQUEST
    smooth = [(48 + i / 4000, 9 + (i / 20_000) ** 2) for i in range(20_000)]
    request = route_request(journey(on_map(train, *smooth)))
    assert request is not None
    assert len(request) < 2500


def test_short_name() -> None:
    assert short_name("Paderborn, Paderborn Hbf") == "Paderborn Hbf"
    assert short_name("Stuttgart, Hauptbahnhof") == "Stuttgart, Hbf"
    assert short_name("Bielefeld, Jahnplatz", one_town=True) == "Jahnplatz"
    assert short_name("Altenbeken", one_town=True) == "Altenbeken"
    assert len(short_name("Bielefeld, Mustermannstraße 25")) == 26


def test_renderer_errors_hide_the_route() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if "broken" in str(request.url):
            raise httpx.ConnectError(f"no route to {request.url}")
        return httpx.Response(500 if "bad" in str(request.url) else 200, content=b"jpeg")

    with MapRenderer("http://map", httpx.MockTransport(answer)) as renderer:
        assert renderer.draw("/ok?path=1") == b"jpeg"
        for path, message in (("/bad?secret", "HTTP 500"), ("/broken?secret", "ConnectError")):
            with pytest.raises(MapError) as error:
                renderer.draw(path)
            assert str(error.value) == message
