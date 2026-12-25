"""The client of the timetable service, against made-up answers in its format."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from fahrplanbot.departures import departure_line
from fahrplanbot.journey import journey_lines
from fahrplanbot.service import ServiceClient
from fahrplanbot.transit import (
    BERLIN,
    EfaClient,
    Place,
    TransitError,
    journey_from_json,
    journey_json,
)
from tests.helpers import CAFE, JAHNPLATZ, NOW, STUTTGART

T = "2026-12-18T{}:00+01:00"
Answer = Callable[[str, dict[str, Any]], Any]


def time(planned: str, live: str | None = None, *, state: str = "") -> dict[str, Any]:
    found = {"planned": T.format(planned), "state": state or ("live" if live else "unknown")}
    return found | ({"live": T.format(live)} if live else {})


def stop(name: str, **times: Any) -> dict[str, Any]:
    return {
        "id": f"de:05711:{len(name)}:1:1",
        "name": name,
        "lat": 52.0,
        "lon": 8.5,
        "platform": "3",
        "platformPlanned": "G2",
        "cancelled": False,
        **times,
    }


def ride(name: str, start: dict[str, Any], end: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "kind": "ride",
        "mode": "tram",
        "line": name,
        "number": None,
        "name": name,
        "operator": None,
        "direction": f"End of {name}",
        "longDistance": False,
        "from": start,
        "to": end,
        "stops": [],
        "path": [[52.0, 8.5], [52.1, 8.6]],
        "notes": [],
        "cancelled": False,
        "rideRef": "1r",
        "transferPath": [],
        "stayOnBoard": False,
        "changeMissed": False,
        **more,
    }


def walk(start: dict[str, Any], end: dict[str, Any], minutes: int) -> dict[str, Any]:
    return {"kind": "walk", "from": start, "to": end, "minutes": minutes, "path": []}


def trip(*legs: dict[str, Any], ref: str = "1abc") -> dict[str, Any]:
    return {"ref": ref, "legs": list(legs), "changes": 0, "status": "ok", "live": "complete"}


def late_trip() -> dict[str, Any]:
    return trip(
        walk(stop("Home", departure=time("11:10")), stop("A", arrival=time("11:15")), 5),
        ride(
            "1",
            stop("A", departure=time("11:15", "11:18")),
            stop("BB", arrival=time("11:30", "11:36")),
        ),
        walk(stop("BB", departure=time("11:30")), stop("Work", arrival=time("11:34")), 4),
    )


class Service:
    """Answers with ``answer`` and keeps what was asked."""

    def __init__(self, answer: Answer) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self._answer = answer
        self.client = ServiceClient(transport=httpx.MockTransport(self._reply))

    def _reply(self, request: httpx.Request) -> httpx.Response:
        call, body = request.url.path.removeprefix("/v1/"), json.loads(request.content)
        self.asked.append((call, body))
        answer = self._answer(call, body)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)


def gives(*trips: dict[str, Any]) -> Service:
    return Service(lambda *_: {"trips": list(trips), "outside": False})


def test_a_trip() -> None:
    service = gives(late_trip())
    found = service.client.departures(CAFE, STUTTGART, NOW, dt_only=True)
    call, body = service.asked[0]
    assert call == "trips"
    assert body["from"] == {
        "id": "cafe-id",
        "name": "Bielefeld, Cafe street 3",
        "lat": 52.02,
        "lon": 8.53,
        "kind": "address",
    }
    assert body["time"] == "2026-12-18T11:00:00+01:00"
    assert (body["arrive"], body["wait"]) == (False, True)
    assert "longDistance" not in body["options"]["modes"]
    (journey,) = found
    (first,) = journey.rides
    assert (first.line, first.delay_minutes, first.platform, first.platform_planned) == (
        "1",
        3,
        "3",
        "2",
    )
    # the walk after the late tram is late, too
    assert journey.arrival == datetime(2026, 12, 18, 11, 40, tzinfo=BERLIN)
    lines = journey_lines("en", journey, number=1, last_walk="Work")
    assert "11:15 (+3)  🚊 1 → End of 1" in lines[2]


def test_a_time_without_live_data_is_only_planned() -> None:
    start = stop("A", departure=time("11:15"))
    journey = gives(trip(ride("1", start, stop("BB", arrival=time("11:30"))))).client.departures(
        CAFE, STUTTGART, NOW
    )[0]
    assert journey.rides[0].departure_estimated is None
    assert journey.rides[0].arrival_estimated is None


def test_arriving_and_leaving_keep_to_the_time() -> None:
    service = gives(late_trip())
    assert service.client.departures(CAFE, STUTTGART, NOW + timedelta(minutes=11)) == []
    assert service.client.journeys(CAFE, STUTTGART, NOW + timedelta(minutes=39)) == []
    assert len(service.client.journeys(CAFE, STUTTGART, NOW + timedelta(minutes=40))) == 1
    assert service.asked[-1][1]["arrive"] is True


def test_staying_on_board_and_a_missed_change() -> None:
    legs = [
        ride("94", stop("A", departure=time("11:15")), stop("BB", arrival=time("11:30"))),
        ride(
            "44",
            stop("BB", departure=time("11:33")),
            stop("CCC", arrival=time("11:40")),
            stayOnBoard=True,
        ),
        ride(
            "RE6",
            stop("CCC", departure=time("11:41")),
            stop("Work", arrival=time("12:00")),
            changeMissed=True,
            mode="regional",
        ),
    ]
    journey = gives(trip(*legs)).client.departures(CAFE, STUTTGART, NOW)[0]
    assert [leg.kind for leg in journey.legs] == ["ride", "stay", "ride", "ride"]
    text = "\n".join(journey_lines("en", journey, number=1, last_walk="Work"))
    assert "stay" in text.lower()
    assert "⚠️ You'll probably miss this change:\n11:41  🚆 RE6" in text
    assert journey_from_json(journey_json(journey)).rides[2].change_missed


def test_notices_and_kinds_of_transport() -> None:
    note = {"id": "x", "title": "Works", "html": "<b>No</b> trams", "url": "http://nohost"}
    leg = ride(
        "FlixBus 9",
        stop("A", departure=time("11:15")),
        stop("BB", arrival=time("11:30")),
        mode="longDistance",
        longDistance=True,
        notes=[note, {**note, "title": "WLAN im Zug"}],
    )
    (found,) = gives(trip(leg)).client.departures(CAFE, STUTTGART, NOW)[0].rides
    assert (found.mode, found.long_distance) == ("Fernbus", True)
    (notice,) = found.notices
    assert (notice.title, notice.text, notice.url) == ("Works", "No trams", "")


def test_looking_a_trip_up_again() -> None:
    found = gives(late_trip()).client.departures(CAFE, STUTTGART, NOW)[0]
    kept = journey_from_json(journey_json(found))
    assert kept.ref == "1abc"
    now = late_trip()
    now["legs"] = now["legs"][1:]  # put together anew: another way there
    now["legs"][0]["from"]["departure"] = time("11:15", "11:25")
    service = gives(now)
    renewed = service.client.refresh(kept)
    assert service.asked == [("trips/live", {"refs": ["1abc"]})]
    assert [leg.kind for leg in renewed.legs] == ["walk", "ride", "walk"]
    assert renewed.rides[0].delay_minutes == 10
    for word in ("gone", "failed"):
        with pytest.raises(TransitError):
            gives({"ref": "1abc", word: True}).client.refresh(kept)
    with pytest.raises(TransitError):
        gives(trip(*[late_trip()["legs"][1]] * 2)).client.refresh(kept)


def test_places_and_stops_nearby() -> None:
    place = {"id": "vvo~streetID:1", "name": "Platz", "lat": 51.0, "lon": 13.7, "kind": "street"}
    service = Service(
        lambda call, _: (
            {"places": [place] * 8}
            if call == "places"
            else {"stops": [{"place": place, "metres": 40, "walkMinutes": 1}]}
        )
    )
    found = service.client.find_places("platz", JAHNPLATZ)
    assert len(found) == 6
    assert service.asked[0][1] == {"text": "platz", "near": {"lat": 52.021, "lon": 8.534}}
    assert service.client.stops_near(CAFE)[0].metres == 40


def departure(name: str, at: str, **more: Any) -> dict[str, Any]:
    return {
        "time": time(at, at),
        "line": name,
        "name": name,
        "mode": "bus",
        "direction": "End",
        "platform": "2",
        "longDistance": False,
        "stopName": "Next door",
        "sameStation": True,
        **more,
    }


def test_a_board_page_by_page() -> None:
    pages = {
        None: ([departure("1", "11:01"), departure("2", "11:05")], "p2"),
        "p2": ([departure("3", "11:05"), departure("4", "11:09", sameStation=False)], "p3"),
        "p3": ([departure("5", "11:20", time=time("11:20", state="cancelled"))], None),
    }

    def answer(_: str, body: dict[str, Any]) -> Any:
        found, later = pages[body.get("cursor")]
        return {"departures": found, "later": later}

    service = Service(answer)
    assert [d.line for d in service.client.board(JAHNPLATZ, limit=2)] == ["1", "2"]
    assert len(service.asked) == 1
    after = NOW + timedelta(minutes=5)
    found = service.client.board(JAHNPLATZ, after)
    assert [d.line for d in found] == ["2", "3", "4", "5"]
    assert departure_line("en", found[2]) == "11:09  🚌 4 → End from Next door · Bay 2"
    assert found[3].cancelled


def test_a_place_with_an_id_the_service_refuses_goes_by_its_point() -> None:
    service = Service(lambda *_: {"departures": [], "later": None})
    service.client.board(Place("a/b", "Odd", 52.0, 8.5, "stop"))
    assert service.asked[0][1]["stop"]["id"] == "8.50000:52.00000:WGS84[dd.ddddd]"
    assert service.asked[0][1]["stop"]["kind"] == "coord"


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        (httpx.Response(429, json={"error": "busy"}), "busy"),
        (httpx.Response(503, json={"error": "no_source"}), "got no answer"),
        (httpx.Response(500, text="oh"), "HTTP 500"),
        ({"trips": [{}]}, "unexpected answer"),
        ({"trips": [], "outside": True}, "no timetable for that day"),
    ],
)
def test_errors_say_nothing_about_the_search(answer: Any, text: str) -> None:
    with pytest.raises(TransitError, match=text) as error:
        Service(lambda *_: answer).client.departures(CAFE, STUTTGART, NOW)
    assert "Cafe" not in str(error.value)


def test_the_old_client_takes_places_only_the_service_knows() -> None:
    asked: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"journeys": []})

    efa = EfaClient(httpx.MockTransport(reply))
    for own in ("vvo~streetID:1", "160010000123"):
        place = Place(own, "Somewhere", 52.0, 8.5, "stop")
        efa.departures(place, JAHNPLATZ, NOW)
        assert asked[-1].url.params["name_origin"] == "8.50000:52.00000:WGS84[dd.ddddd]"
        with pytest.raises(TransitError, match="search for it again"):
            efa.board(place)
