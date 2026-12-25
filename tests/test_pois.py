from datetime import timedelta
from pathlib import Path

import pytest

from fahrplanbot.pois import (
    OSM,
    Hit,
    PoiIndex,
    distance,
    find_places,
    fold,
    merge_pois,
    open_index,
    write_index,
)
from fahrplanbot.store import Store
from fahrplanbot.transit import Place, TransitError
from fahrplanbot.trip_planner import TripPlanner, TripSetup
from tests.helpers import NOW, Clock, FakeTransit, Screen

BIG = (52.0, 8.5)  # Musterstadt's centre
HERE = Place.at(52.02, 8.5, "")  # 2.2 km north of it


@pytest.fixture
def index(tmp_path: Path) -> PoiIndex:
    pois = [
        ("Kaffeehaus", "cafe", 52.001, 8.5, "Marktweg", "Musterstadt"),
        ("Kaffeehaus", "cafe", 52.0012, 8.5, "Marktweg", "Musterstadt"),  # its building
        ("Kaffeehaus", "cafe", 52.021, 8.5, "Nordweg", "Musterstadt"),
        ("Kaffeehaus", "cafe", 51.0, 7.0, "Kaffeehausweg", "Anderswo"),
        ("Neues Kaffeehaus", "cafe", 52.0001, 8.5, "", "Musterstadt"),
        ("McTest's", "fast_food", 52.01, 8.5, "Ringweg", "Musterstadt"),
        ("Rosen-Apotheke", "pharmacy", 52.03, 8.5, "Nordweg", "Musterstadt"),
        ("Jahnplatz Apotheke", "pharmacy", 52.0, 8.5, "", "Musterstadt"),
        ("Kaffeehaus Garten", "cafe", 52.0215, 8.5, "", "Musterstadt"),  # part of the northern one
        *(("Lindenplatz", "park", 50.0 + i, 8.0, "", "Anderswo") for i in range(4)),
    ]
    towns = [
        ("Musterstadt am Testfluss", "city", *BIG, 300_000),
        ("Musterstadt", "village", 48.0, 11.0, 500),
        ("Anderswo", "town", 51.0, 7.0, 20_000),
    ]
    path = tmp_path / "poi.sqlite3"
    assert write_index(path, pois, towns) == 12
    return PoiIndex(path)


def names(hits: list[Hit]) -> list[str]:
    return [h.place.name for h in hits]


def test_fold() -> None:
    assert fold("McDonald’s") == fold("mcdonalds")
    assert fold("Düsseldorf") == fold("Duesseldorf")
    assert fold("H & M") == fold("H&M") == "hm"
    assert fold("Φαρμακείο") == "φαρμακειο"


@pytest.mark.parametrize(
    "query", ["Kaffeehaus Musterstadt", "musterstadt kaffeehaus", "kaffeehaus in Musterstadt"]
)
def test_in_a_town(index: PoiIndex, query: str) -> None:
    assert names(index.search(query)) == [  # from the centre; names that only contain it last
        "Musterstadt, Kaffeehaus (Marktweg)",
        "Musterstadt, Kaffeehaus (Nordweg)",
        "Musterstadt, Neues Kaffeehaus",
    ]
    assert names(index.search(query, HERE))[0] == "Musterstadt, Kaffeehaus (Nordweg)"


def test_spellings_and_types(index: PoiIndex) -> None:
    assert names(index.search("mc tests musterstadt")) == ["Musterstadt, McTest's (Ringweg)"]
    assert names(index.search("mctest musterstadt")) == ["Musterstadt, McTest's (Ringweg)"]
    for word in ("Apotheke", "pharmacy", "φαρμακείο"):
        assert names(index.search(f"{word} Musterstadt")) == [
            "Musterstadt, Jahnplatz Apotheke",
            "Musterstadt, Rosen-Apotheke (Nordweg)",
        ]
    assert index.search("Nirgendwo Musterstadt") == []
    assert index.search("Kaffeehaus") == []  # where?
    assert index.search('"* OR', HERE) == []
    assert index.search("", HERE) == []


def test_closest(index: PoiIndex) -> None:
    hits = index.closest("Kaffeehaus", HERE)
    assert (hits[0].place.name, hits[0].metres) == ("Musterstadt, Kaffeehaus (Nordweg)", 111)
    assert names(index.closest("Kaffeehaus Anderswo", HERE)) == names(hits)  # near me anyway
    assert index.knows("kaffeehaus")
    assert index.knows("Kaffeehaus Musterstadt")
    assert index.knows("apotheke")
    assert not index.knows("McTest's")  # just one
    assert not index.knows("Musterstadt")
    assert not index.knows("Lindenplatz")  # "the closest" would be odd


def test_stops_and_addresses_come_first(index: PoiIndex) -> None:
    stop = Place("de:1:1", "Musterstadt, Jahnplatz", 52.0, 8.5, "stop")
    street = Place("s:1", "Musterstadt, Kaffernweg", 52.0, 8.5, "street")
    same = Place("poiID:1", "Musterstadt, Kaffeehaus", 52.001, 8.5, "poi")
    hits = index.search("Jahnplatz Musterstadt")
    merged = merge_pois("Jahnplatz Musterstadt", [stop], hits, 8)
    assert [p.name for p in merged] == ["Musterstadt, Jahnplatz", "Musterstadt, Jahnplatz Apotheke"]
    query = "Kaffeehaus Musterstadt"
    merged = merge_pois(query, [street, same], index.search(query), 8)
    assert [p.name for p in merged] == names(index.search(query))  # no odd street, nothing twice
    assert merge_pois("x", [street], [], 8) == [street]


def test_half_a_word(index: PoiIndex) -> None:
    stop = Place("de:1:1", "Musterstadt, Kaffeeplatz", 52.0, 8.5, "stop")
    hits = index.search("kaffee", HERE)
    assert merge_pois("kaffee", [stop], hits, 8, typing=True)[0] == stop
    assert merge_pois("kaffee", [stop], hits, 8)[0] != stop


def test_shops_nearby_before_stops_far_away(index: PoiIndex, transit: FakeTransit) -> None:
    far = Place("de:1:1", "Anderswo, Kaffeehaus", 51.0, 7.0, "stop")
    near = Place("de:1:2", "Musterstadt, Kaffeehaus", 52.005, 8.5, "stop")
    transit.results["kaffeehaus"] = [far, near]
    found = find_places(transit, index, "kaffeehaus", HERE)
    assert (found[0], found[-1]) == (near, far)


def test_distance() -> None:
    assert [distance("en", km) for km in (0.111, 1.24, 12.4)] == ["110 m", "1.2 km", "12 km"]
    assert distance("de", 1.24) == "1,2 km"


def test_new_index_without_a_restart(index: PoiIndex, tmp_path: Path) -> None:
    town = ("Musterstadt", "city", *BIG, 300_000)
    new = ("Neuladen", "clothes", *BIG, "", "Musterstadt")
    write_index(tmp_path / "poi.sqlite3", [new], [town])  # the nightly update
    assert names(index.search("Neuladen Musterstadt")) == ["Musterstadt, Neuladen"]
    assert index.search("Kaffeehaus Musterstadt") == []


def test_without_an_index(tmp_path: Path) -> None:
    assert open_index(tmp_path / "missing.sqlite3") is None


@pytest.fixture
def planner(
    store: Store, transit: FakeTransit, screen: Screen, clock: Clock, index: PoiIndex
) -> TripPlanner:
    return TripPlanner(
        TripSetup(transit, pois=index),
        transit,
        store.person(1),
        store.places(1),
        screen,
        now=clock,
        lang="en",
        ask_location=lambda: None,
    )


def test_closest_to_me(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    planner.on_text("kaffeehaus")  # no town, no idea where: only the button
    assert list(screen.buttons()) == ["📍 Closest to me", "◀ Back", "☰ Menu"]
    planner.handle(["cl"], 1)
    planner.on_location(HERE.lat, HERE.lon)
    assert OSM in screen.text
    buttons = screen.buttons()
    assert list(buttons)[:2] == [
        "📍 Kaffeehaus (Nordweg), Mus… · 110 m",
        "📍 Kaffeehaus (Marktweg) · 2.1 km",
    ]
    planner.handle(["c", "0"], 1)  # the location is the start: straight to the connections
    assert screen.text.startswith("🚆 📍 Your location → 📍 Musterstadt, Kaffeehaus (Nordweg)")
    _, origin, dest, when, _ = transit.trips[-1]
    assert (origin.lat, dest.lat, when - NOW) == (HERE.lat, 52.021, timedelta(0))


def test_typing_on_after_the_button(planner: TripPlanner, screen: Screen) -> None:
    planner.on_text("kaffeehaus musterstadt")
    assert list(screen.buttons())[:2] == [
        "📍 Closest to me",
        "📍 Kaffeehaus (Marktweg), Mustersta…",
    ]
    planner.handle(["cl"], 1)
    planner.on_text("cafe street")  # changed their mind
    assert screen.text.startswith("🚆 To 📍 Bielefeld, Cafe street 3")


def test_nothing_close(planner: TripPlanner, screen: Screen) -> None:
    planner.on_text("kaffeehaus")
    planner.handle(["cl"], 1)
    planner.on_location(54.0, 13.0)
    assert screen.text.startswith("Nothing found for “kaffeehaus”")


def test_servers_down(
    planner: TripPlanner, screen: Screen, transit: FakeTransit, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: object) -> list[Place]:
        raise TransitError("planner down")

    monkeypatch.setattr(transit, "find_places", down)
    planner.on_text("kaffeehaus musterstadt")
    assert "📍 Kaffeehaus (Marktweg), Mustersta…" in screen.buttons()
    planner.on_text("jahnplatzz")
    assert "planner down" in screen.text
