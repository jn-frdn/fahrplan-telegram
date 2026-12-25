import copy
from datetime import datetime, timedelta
from typing import Any

import pytest

from fahrplanbot.maps_link import LinkError, MapsTarget, find_link, parse_url, resolve
from fahrplanbot.place_lists import Lists
from fahrplanbot.store import Store
from fahrplanbot.texts import DE, EL, EN
from fahrplanbot.transit import BERLIN, Place, place_json
from fahrplanbot.trip_planner import TripPlanner, TripSetup
from fahrplanbot.when import parse_when
from tests.helpers import CAFE, JAHNPLATZ, NOW, TRIPS, Clock, FakeTransit, Screen

SHORT = "https://maps.app.goo.gl/AbC123"
FULL = (
    "https://www.google.com/maps/place/Kunsthalle+Bielefeld/@52.0150,8.5250,17z/"
    "data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d52.0155!4d8.5264"
)


# -- typed times -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("18:30", ("2026-12-18 18:30", "dep")),
        ("18.30", ("2026-12-18 18:30", "dep")),
        ("18 Uhr", ("2026-12-18 18:00", "dep")),
        ("an 18:30", ("2026-12-18 18:30", "arr")),
        ("Arrive 9:15", ("2026-12-19 09:15", "arr")),  # gone today: tomorrow
        ("bis 20.15", ("2026-12-18 20:15", "arr")),
        ("7:45", ("2026-12-19 07:45", "dep")),
        ("morgen 7:45", ("2026-12-19 07:45", "dep")),
        ("morgen um 8:00", ("2026-12-19 08:00", "dep")),
        ("übermorgen 6h", ("2026-12-20 06:00", "dep")),
        ("Fr 18:00", ("2026-12-18 18:00", "dep")),
        ("Fr 7:00", ("2026-12-25 07:00", "dep")),  # this Friday's is over: next week
        ("sa 9 uhr", ("2026-12-19 09:00", "dep")),
        ("monday 8:00", ("2026-12-21 08:00", "dep")),
        ("24.12. 9:00", ("2026-12-24 09:00", "dep")),
        ("1.1. 10:00", ("2027-01-01 10:00", "dep")),
        ("in 20 min", ("2026-12-18 11:20", "dep")),
        ("in 2 h", ("2026-12-18 13:00", "dep")),
        ("jetzt", ("2026-12-18 11:00", "dep")),
        ("Übermorgen 6h", ("2026-12-20 06:00", "dep")),
        ("άφιξη 12:30", ("2026-12-18 12:30", "arr")),
        ("αύριο 7:45", ("2026-12-19 07:45", "dep")),
        ("Κυριακή 10:00", ("2026-12-20 10:00", "dep")),
        ("σε 20 λεπτά", ("2026-12-18 11:20", "dep")),
        ("τώρα", ("2026-12-18 11:00", "dep")),
    ],
)
def test_parse_when(typed: str, expected: tuple[str, str]) -> None:
    result = parse_when(typed, NOW)
    assert result is not None
    assert (f"{result[0]:%Y-%m-%d %H:%M}", result[1]) == expected


@pytest.mark.parametrize(
    "typed", ["hallo", "Jahnplatz 5", "25:00", "10.12.2026 8:00", "morgen Fr 8:00", "18:30 bitte"]
)
def test_parse_when_rejects(typed: str) -> None:
    assert parse_when(typed, NOW) is None


# -- maps links -------------------------------------------------------------------------


def test_find_link() -> None:
    assert find_link(f"Kunsthalle Bielefeld\n{SHORT}") == SHORT
    assert find_link(f"({FULL}).") == FULL
    assert find_link("https://maps.apple.com/?ll=52.0,8.5&q=Pin") is not None
    assert find_link("https://example.com/maps/place/x") is None
    assert find_link("https://www.google.com/search?q=maps") is None
    assert find_link("https://maps.google.co.uk/?q=52.0,8.5") is not None
    assert find_link("https://maps.google.evil.com/?q=52.0,8.5") is None  # look-alikes
    assert find_link("https://google.example.org/maps/place/x") is None
    assert find_link("no link here") is None


@pytest.mark.parametrize(
    ("url", "target"),
    [
        (FULL, MapsTarget(52.0155, 8.5264, "Kunsthalle Bielefeld")),  # the pin wins
        ("https://www.google.com/maps/@52.01,8.52,15z", MapsTarget(52.01, 8.52, "")),
        ("https://maps.google.com/?q=52.03,8.54", MapsTarget(52.03, 8.54, "")),
        (
            "https://www.google.com/maps/dir/?api=1&destination=52.04%2C8.55",
            MapsTarget(52.04, 8.55, ""),
        ),
        (
            "https://maps.google.com/maps?q=Musterstra%C3%9Fe+10,+Bielefeld&ftid=0x1",
            MapsTarget(None, None, "Musterstraße 10, Bielefeld"),
        ),
        ("https://maps.apple.com/?ll=52.05,8.56&q=Park", MapsTarget(52.05, 8.56, "Park")),
        ("https://maps.apple.com/?coordinate=52.06,8.57", MapsTarget(52.06, 8.57, "")),
    ],
)
def test_parse_url(url: str, target: MapsTarget) -> None:
    assert parse_url(url) == target


def test_parse_url_without_a_place() -> None:
    assert parse_url("https://www.google.com/maps") is None


def test_resolve_follows_short_links_to_maps_only() -> None:
    asked: list[str] = []

    def fetch(url: str) -> str | None:
        asked.append(url)
        return FULL

    assert resolve(SHORT, fetch).name == "Kunsthalle Bielefeld"
    assert asked == [SHORT]
    assert resolve(FULL, fetch).has_point  # full links aren't fetched
    assert asked == [SHORT]
    with pytest.raises(LinkError, match="doesn't lead to a map"):
        resolve(SHORT, lambda _: "https://evil.example/maps/place/x")
    with pytest.raises(LinkError, match="didn't lead anywhere"):
        resolve(SHORT, lambda _: None)


def test_texts_have_all_languages() -> None:
    assert DE.keys() == EN.keys() == EL.keys()


# -- the planner -------------------------------------------------------------------------


def make(store: Store, transit: FakeTransit, screen: Screen, clock: Clock, *, user: int = 1,
         lang: str = "en") -> TripPlanner:  # fmt: skip
    setup = TripSetup(transit, links=lambda _: FULL)
    return TripPlanner(
        setup,
        transit,
        store.person(user),
        store.places(user),
        screen,
        now=clock,
        lang=lang,  # type: ignore[arg-type]
    )


@pytest.fixture
def planner(store: Store, transit: FakeTransit, screen: Screen, clock: Clock) -> TripPlanner:
    return make(store, transit, screen, clock)


def tap(planner: TripPlanner, screen: Screen, label: str) -> None:
    data = screen.buttons()[label]
    assert data.startswith("tp")
    planner.handle(data.split(":")[1:], 1)


def test_search_pick_and_buttons(
    planner: TripPlanner, screen: Screen, transit: FakeTransit, clock: Clock
) -> None:
    planner.start(None)
    assert screen.text.startswith("🚆 Where to?\n\nType an address")
    planner.on_text("Jahnplatz")  # typed while asking: searched
    assert transit.searches == [("Jahnplatz", None)]
    assert screen.text == "🔍 Where to: which one?"
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    assert screen.text.startswith("🚆 To 🚏 Bielefeld, Jahnplatz\n\nWhere from?")
    planner.on_text("cafe street")  # one match: taken right away
    assert transit.searches[-1] == ("cafe street", JAHNPLATZ)  # ranked near the other end
    assert screen.text.startswith("🚆 📍 Bielefeld, Cafe street 3 → 🚏 Bielefeld, Jahnplatz\n🕐")
    assert "① 11:12 → 11:47 · 35 min · direct · leave in 12 min" in screen.text
    assert "② 11:31 → 12:01 · 30 min · 1 change · leave in 31 min" in screen.text
    assert "③" not in screen.text
    assert "🚶 3 min to Stop A" in screen.text
    assert transit.trips[-1] == ("dep", CAFE, JAHNPLATZ, NOW, False)

    tap(planner, screen, "⏩ Later")
    assert transit.trips[-1][3] == datetime(2026, 12, 18, 11, 32, tzinfo=BERLIN)
    assert "① 12:00 → 12:20 · 20 min · direct · leave in 1 h 00 min" in screen.text
    tap(planner, screen, "⏪ Earlier")
    assert transit.trips[-1][0] == "arr"
    tap(planner, screen, "🔁 Way back")
    assert screen.text.startswith(
        "🚆 🚏 Bielefeld, Jahnplatz → 📍 Bielefeld, Cafe street 3\n🕐 Leave now"
    )

    tap(planner, screen, "🕐 Time")
    assert screen.text.startswith("🕐 When?")
    planner.on_text("an 12:30")
    assert "🏁 Arrive by 12:30" in screen.text
    planner.on_text("morgen 7:45")  # typed on the results: another time
    assert "🕐 Leave from Sat 19.12. 07:45" in screen.text
    tap(planner, screen, "🕐 Time")
    tap(planner, screen, "+30 min")
    assert "🕐 Leave from 11:30" in screen.text

    planner.start(None)  # recent places are offered next time
    assert "🕘 🚏 Jahnplatz, Bielefeld" in screen.buttons()

    clock.now = NOW + timedelta(minutes=31)
    planner.on_text("cafe street")  # too old for the trip: a new destination
    assert screen.text.startswith("🚆 To 📍 Bielefeld, Cafe street 3\n\nWhere from?")


def test_deutschlandticket_switch(
    planner: TripPlanner, screen: Screen, transit: FakeTransit, store: Store
) -> None:
    planner.start(None, "stuttgart")
    planner.on_text("jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    assert transit.trips[-1][4] is False
    tap(planner, screen, "🎫 D-Ticket only ☐")
    assert transit.trips[-1][4] is True
    assert "🎫 Deutschlandticket only" in screen.text
    planner.start(None, "cafe street")  # remembered for the next trip
    tap(planner, screen, "🕘 🚏 Jahnplatz, Bielefeld")
    assert transit.trips[-1][4] is True
    tap(planner, screen, "🎫 D-Ticket only ✅")
    assert transit.trips[-1][4] is False
    assert store.get_meta(1, "dt") is None


def test_german(store: Store, transit: FakeTransit, screen: Screen, clock: Clock) -> None:
    planner = make(store, transit, screen, clock, lang="de")
    planner.start(None, "cafe street")
    assert screen.text.startswith("🚆 Nach 📍 Bielefeld, Cafe street 3\n\nVon wo?")
    planner.on_text("Jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    assert "① 11:12 → 11:47 · 35 min · direkt · los in 12 min" in screen.text
    assert "🚶 3 min zu Stop A" in screen.text
    assert "🎫 Nur D-Ticket ☐" in screen.buttons()
    planner.on_text("morgen 7:45")
    assert "🕐 Abfahrt ab Sa 19.12. 07:45" in screen.text


def test_greek(store: Store, transit: FakeTransit, screen: Screen, clock: Clock) -> None:
    planner = make(store, transit, screen, clock, lang="el")
    planner.start(None, "cafe street")
    assert screen.text.startswith("🚆 Προς 📍 Bielefeld, Cafe street 3\n\nΑπό πού;")
    planner.on_text("Jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    assert "① 11:12 → 11:47 · 35 λεπ. · απευθείας · φεύγεις σε 12 λεπ." in screen.text
    planner.on_text("αύριο 7:45")
    assert "🕐 Αναχώρηση από Σαβ 19.12. 07:45" in screen.text
    assert "☰ Μενού" in screen.buttons()


def test_favourites_are_per_person(
    planner: TripPlanner, screen: Screen, transit: FakeTransit, store: Store, clock: Clock
) -> None:
    planner.start(None, "Jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    planner.on_text("cafe street")
    planner.handle(["sw"], 1)  # way back: Jahnplatz → Cafe
    tap(planner, screen, "⭐ Save")
    assert screen.text.startswith("⭐ Saved as “Bielefeld, Cafe street 3”.")
    planner.on_text("Grandma")
    assert screen.text.startswith("🚆 🚏 Bielefeld, Jahnplatz → Grandma")
    assert "⭐ Save" not in screen.buttons()
    planner.start(None)
    assert "⭐ Grandma" in screen.buttons()

    other = make(store, transit, screen, clock, user=2)
    other.start(None)
    assert not any(label.startswith(("⭐", "🕘")) for label in screen.buttons())

    planner.start(None)
    tap(planner, screen, "✏️ Favourites")
    tap(planner, screen, "🗑 Grandma")
    assert screen.text == "No favourites yet."
    store.forget(1, keep_access=False)
    planner.start(None)
    assert not any(label.startswith("🕘") for label in screen.buttons())


def test_maps_link_and_location(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    planner.on_text(f"Kunsthalle Bielefeld {SHORT}")
    assert screen.text.startswith("🚆 To 📍 Kunsthalle Bielefeld\n\nWhere from?")
    planner.on_location(52.0, 8.4)  # the answer to "where from?"
    assert screen.text.startswith("🚆 📍 Your location → 📍 Kunsthalle Bielefeld")
    origin, destination = transit.trips[-1][1:3]
    assert origin.efa_id == "8.40000:52.00000:WGS84[dd.ddddd]"
    assert destination.efa_id == "8.52640:52.01550:WGS84[dd.ddddd]"

    planner.on_location(52.0, 8.4)  # outside a question: from or to here?
    assert screen.text == "📍 Got the location. From here, or to here?"
    tap(planner, screen, "🏁 To here")
    assert screen.text.startswith("🚆 To 📍 Your location\n\nWhere from?")


def test_errors(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    planner.start(None, "nowhere")
    assert screen.text.startswith("Nothing found for “nowhere”.")
    planner.on_text("cafe street")  # still asking where to
    transit.fail = True
    planner.on_text("jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")
    assert screen.text == "Couldn't load connections (planner down)."
    assert "🔄 Update" in screen.buttons()
    transit.fail = False
    tap(planner, screen, "🔄 Update")  # now it works, and the places are remembered
    planner.handle(["nonsense"], 1)  # unknown buttons start over
    assert screen.text.startswith("🚆 Where to?")
    planner.start(None, "cafe street")
    tap(planner, screen, "🕘 📍 Cafe street 3, Bielefeld")
    assert screen.text == "Start and destination are the same place."


def test_own_location_is_no_recent_place(
    planner: TripPlanner, screen: Screen, transit: FakeTransit, store: Store
) -> None:
    old = {"label": "📍 Dein Standort", "place": place_json(Place.at(52.0, 8.3, "Dein Standort"))}

    def add_old(lists: Lists) -> None:  # from before, in another language
        lists["recent"] = [old]

    store.places(1).update(add_old)
    planner.start(None)
    assert not any(label.startswith("🕘") for label in screen.buttons())
    planner.on_text("cafe street")
    planner.on_location(52.0, 8.4)
    assert len(transit.trips) == 1
    assert [r["label"] for r in store.places(1).load()["recent"]] == ["📍 Bielefeld, Cafe street 3"]
    planner.start(None, "cafe street")
    planner.on_location(52.0, 8.4, "Zoo")  # a place with a name is remembered
    planner.start(None)
    assert [label for label in screen.buttons() if label.startswith("🕘")] == [
        "🕘 📍 Cafe street 3, Bielefeld",
        "🕘 📍 Zoo",
    ]


# -- home and work, one connection, notices ---------------------------------------------------


def test_home_from_the_menu(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    planner.go(1, "home")  # not set yet: asks
    assert "Type the address" in screen.text
    planner.on_text("cafe street")
    assert screen.text == "✅ 🏠 Home saved: Bielefeld, Cafe street 3"
    tap(planner, screen, "🏠 Go home")
    assert screen.text.startswith("🚆 To 🏠 Home")
    planner.on_location(52.0, 8.4)
    assert screen.text.startswith("🚆 📍 Your location → 🏠 Home\n")
    assert transit.trips[-1][2] == CAFE
    planner.start(1)
    assert screen.buttons()["🏠 Home"] == "tp:h:home"
    assert not [d for d in screen.buttons().values() if d.startswith("tp:r")]  # not in 🕘 too
    tap(planner, screen, "🏠 Home")
    assert "🏠 Home" not in screen.buttons()  # not from home to home


def test_change_and_delete_home(planner: TripPlanner, screen: Screen) -> None:
    planner.go(1, "work")
    planner.on_text("jahnplatz")
    tap(planner, screen, "🚏 Jahnplatz, Bielefeld")  # one of several matches
    assert "💼 Work saved: Bielefeld, Jahnplatz" in screen.text
    planner.handle(["fv"], 1)
    tap(planner, screen, "✏️ 💼 Work")
    assert screen.text.startswith("💼 Work: Bielefeld, Jahnplatz")
    tap(planner, screen, "🗑 Delete it")
    planner.start(1)
    assert "💼 Work" not in screen.buttons()


def test_leaving_the_home_question(planner: TripPlanner, screen: Screen) -> None:
    planner.go(1, "home")
    tap(planner, screen, "◀ Back")
    planner.on_text("cafe street")  # a destination again, not home
    assert screen.text.startswith("🚆 To 📍 Bielefeld, Cafe street 3")


def shown(planner: TripPlanner) -> None:
    planner.start(None, "cafe street")
    planner.on_location(52.0, 8.4)


def test_share(planner: TripPlanner, screen: Screen) -> None:
    shown(planner)
    assert "📤 Share" not in screen.buttons()
    sent: list[str] = []
    planner._beside = sent.append
    planner.handle(["u"], 1)
    results = screen.text
    tap(planner, screen, "📤 Share")
    tap(planner, screen, "① 11:12 → 11:47")
    assert "Forward the message below" in screen.text
    [text] = sent
    assert text.startswith("🚆 Stop A → Stop D\nFri 18.12.\n\n🕐 11:15 → 11:44")
    assert "Cafe" not in text  # no address and no location
    assert "Your location" not in text
    tap(planner, screen, "◀ Back")
    assert screen.text == results


class FakeAlerts:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, datetime]] = []

    def follow(self, message_id, origin, dest, journey, *, dt_only) -> None:  # type: ignore[no-untyped-def]
        self.calls.append(("follow", origin["label"], dest["label"], journey.departure))

    def add_regular(self, message_id, origin, dest, journey, *, dt_only) -> None:  # type: ignore[no-untyped-def]
        self.calls.append(("regular", origin["label"], dest["label"], journey.departure))


def test_remind_and_regular(planner: TripPlanner, screen: Screen) -> None:
    alerts = FakeAlerts()
    planner.alerts = alerts
    shown(planner)
    tap(planner, screen, "🔔 ②")
    planner.handle(["m", "0"], 1)
    tap(planner, screen, "📆 Regular")
    assert "take regularly" in screen.text
    tap(planner, screen, "① 11:12 → 11:47")
    ends = ("📍 Your location", "📍 Bielefeld, Cafe street 3")
    assert [c[:3] for c in alerts.calls] == [("follow", *ends), ("regular", *ends)]
    assert [f"{c[3].astimezone(BERLIN):%H:%M}" for c in alerts.calls] == ["11:31", "11:12"]
    planner.handle(["n", "7"], 1)  # an old button: the connections again
    assert screen.text.startswith("🚆 📍 Your location")


def test_notices_button(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    link = {"title": "Roadworks", "content": "Until May", "url": "https://example.com/a"}
    info = {"id": "1", "type": "lineInfo", "infoLinks": [link]}
    data: dict[str, Any] = copy.deepcopy(TRIPS)
    transit.data = data
    for journey in data["journeys"][:2]:
        for part in journey["legs"]:
            part["infos"] = [info]
    shown(planner)
    tap(planner, screen, "⚠️ Notices (1)")
    assert "⚠️ 🚌 94, 🚌 44, 🚊 1, 🚌 95: Roadworks\nUntil May\nhttps://example.com/a" in screen.text


def test_search_from_an_alert(planner: TripPlanner, screen: Screen, transit: FakeTransit) -> None:
    spots = [{"label": p.name, "place": place_json(p)} for p in (JAHNPLATZ, CAFE)]
    planner.search(1, spots[0], spots[1], NOW + timedelta(minutes=20))
    assert transit.trips[-1][3] == NOW + timedelta(minutes=20)
    assert "Leave from 11:20" in screen.text
