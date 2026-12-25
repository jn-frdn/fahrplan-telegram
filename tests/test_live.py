from pathlib import Path
from typing import Any

import pytest

from fahrplanbot.bot import Bot
from fahrplanbot.live import KEEP, START, Context, LiveSearch
from fahrplanbot.pois import PoiIndex, write_index
from fahrplanbot.ratelimit import RateLimit
from fahrplanbot.store import Store
from fahrplanbot.telegram import LIVE, markup
from fahrplanbot.transit import Place, TransitError, place_json
from fahrplanbot.trip_planner import TripSetup
from tests.helpers import CAFE, JAHNPLATZ, Clock, FakeTransit
from tests.test_bot import ADMIN, AUNT, INCOMING, FakeTelegram, message, person, press

QUESTION = "🔎 Suche mit Vorschlägen"


def typed(user: int, text: str, query_id: str = "i1", chat: str = "sender") -> dict[str, Any]:
    query = {"id": query_id, "from": person(user), "query": text, "chat_type": chat}
    return {"update_id": 1, "inline_query": query}


def tap(user: int, text: str) -> dict[str, Any]:
    return message(user, text, via_bot={"id": 1, "is_bot": True})


def texts(results: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(r["title"], r["description"]) for r in results]


def sent(result: dict[str, Any]) -> str:
    return str(result["input_message_content"]["message_text"])


@pytest.fixture
def telegram() -> FakeTelegram:
    fake = FakeTelegram()
    fake.inline = True
    return fake


@pytest.fixture
def index(tmp_path: Path) -> PoiIndex:
    path = tmp_path / "poi.sqlite3"
    pois = [("Kaffeehaus", "cafe", 52.03, 8.53, "Marktweg", "Musterstadt")]
    write_index(path, pois, [("Musterstadt", "city", 52.02, 8.53, 300_000)])
    return PoiIndex(path)


@pytest.fixture
def bot(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock, index: PoiIndex
) -> Bot:
    bot = Bot(telegram, store, TripSetup(transit, pois=index), admin=ADMIN, now=clock)
    bot.check_inline()
    return bot


def test_button() -> None:
    button = markup([[("🔎", LIVE)]])["inline_keyboard"][0][0]
    assert button == {"text": "🔎", "switch_inline_query_current_chat": ""}


def test_button_only_with_inline_mode(bot: Bot, telegram: FakeTelegram) -> None:
    bot.handle(message(ADMIN, "/trip"))
    assert telegram.sent[-1][2] is not None
    assert telegram.sent[-1][2][0] == [(QUESTION, LIVE)]
    bot.handle(message(ADMIN, "/departures"))
    assert telegram.sent[-1][2] is not None
    assert telegram.sent[-1][2][0] == [(QUESTION, LIVE)]
    telegram.inline = False  # Telegram would refuse the button
    bot.check_inline()
    bot.handle(message(ADMIN, "/trip"))
    assert QUESTION not in telegram.last(ADMIN)[1]


def test_a_whole_trip(bot: Bot, telegram: FakeTelegram, transit: FakeTransit) -> None:
    bot.handle(message(ADMIN, "/trip"))
    bot.handle(typed(ADMIN, "jahnplatz"))
    results = telegram.inline_answers[-1][1]
    assert texts(results) == [("Jahnplatz", "🚏 Bielefeld"), ("Jahnplatz", "🚏 Bad Sassendorf")]
    bot.handle(tap(ADMIN, sent(results[1])))
    assert telegram.sent[-1][1].startswith("🚆 Nach 🚏 Bad Sassendorf, Jahnplatz")
    assert (ADMIN, INCOMING) in telegram.deleted  # the tapped result, like anything sent
    bot.handle(typed(ADMIN, "cafe street"))
    bot.handle(tap(ADMIN, sent(telegram.inline_answers[-1][1][0])))
    _, origin, dest, _, _ = transit.trips[-1]
    assert (origin.efa_id, dest.name) == (CAFE.efa_id, "Bad Sassendorf, Jahnplatz")
    bot.handle(typed(ADMIN, ""))  # next time: the places used last
    assert texts(telegram.inline_answers[-1][1]) == [
        ("Jahnplatz", "🕘 Bad Sassendorf"),
        ("Cafe street 3", "🕘 Bielefeld"),
    ]


def test_shops_and_half_typed_towns(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    bot.handle(message(ADMIN, "/trip"))
    bot.handle(typed(ADMIN, "kaffeehaus must"))
    (result,) = telegram.inline_answers[-1][1]
    assert texts([result]) == [("Kaffeehaus", "📍 Marktweg, Musterstadt · © OpenStreetMap")]
    assert sent(result) == "📍 Musterstadt, Kaffeehaus (Marktweg)"


def test_departures(bot: Bot, telegram: FakeTelegram, transit: FakeTransit) -> None:
    bot.handle(message(ADMIN, "/departures"))
    bot.handle(typed(ADMIN, "jahnplatz"))
    bot.handle(tap(ADMIN, sent(telegram.inline_answers[-1][1][0])))
    assert transit.boards[-1][0] == JAHNPLATZ.efa_id


def test_other_chats_and_strangers(bot: Bot, telegram: FakeTelegram, transit: FakeTransit) -> None:
    bot.handle(typed(ADMIN, "jahnplatz", chat="group"))
    bot.handle(typed(AUNT, "jahnplatz"))  # not allowed (yet)
    way_in = ("Fahrplan-Bot öffnen", START)
    assert [a[1:] for a in telegram.inline_answers] == [([], way_in), ([], way_in)]
    assert transit.searches == []
    bot.handle(press(ADMIN, "menu"))
    bot.handle(message(ADMIN, f"/start {START}"))  # what that button sends
    assert transit.searches == []


def test_tapped_after_a_restart(bot: Bot, telegram: FakeTelegram, transit: FakeTransit) -> None:
    bot.handle(message(ADMIN, "/trip"))
    bot.handle(tap(ADMIN, "🚏 Cafe street"))  # not known any more: searched for
    assert transit.searches[-1][0] == "Cafe street"


class Time:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def search(
    telegram: FakeTelegram, transit: FakeTransit, context: Context, **more: Any
) -> LiveSearch:
    return LiveSearch(
        telegram,
        lambda _: transit,
        None,
        lang=lambda _: "en",
        allowed=lambda _: True,
        context=lambda _: context,
        **more,
    )


def test_saved_places(telegram: FakeTelegram, transit: FakeTransit) -> None:
    home = {"label": "🏠 Home", "place": place_json(CAFE)}
    gym = {"label": "Gym", "place": place_json(Place("g", "Testdorf, Hall 2", 52.1, 8.5))}
    context = Context(saved=[("🏠", home), ("⭐", gym)], start=JAHNPLATZ, near=JAHNPLATZ)
    live = search(telegram, transit, context)
    live.handle(typed(1, "")["inline_query"])
    assert texts(telegram.inline_answers[-1][1]) == [
        ("Home", "🏠 Bielefeld, Cafe street 3"),
        ("Gym", "⭐ Testdorf, Hall 2"),
    ]
    live.handle(typed(1, "gy")["inline_query"])  # too short for the servers
    assert texts(telegram.inline_answers[-1][1]) == [("Gym", "⭐ Testdorf, Hall 2")]
    assert transit.searches == []
    live.handle(typed(1, "stuttgart")["inline_query"])  # with the way from the start
    assert texts(telegram.inline_answers[-1][1]) == [("Hauptbahnhof", "🚏 Stuttgart · 363 km")]
    assert live.taken(1, "⭐ Gym") == gym  # an older list may still be on screen
    assert live.taken(2, "⭐ Gym") is None


def test_only_the_newest_query(telegram: FakeTelegram, transit: FakeTransit) -> None:
    live = search(telegram, transit, Context())
    first, second = typed(1, "jahnp", "a")["inline_query"], typed(1, "jahnplatz", "b")
    live.note(first)
    live.note(second["inline_query"])
    live.handle(first)
    assert (transit.searches, telegram.inline_answers) == ([], [])
    live.handle(second["inline_query"])
    assert [a[0] for a in telegram.inline_answers] == ["b"]


def test_limits_failures_and_forgetting(
    telegram: FakeTelegram, transit: FakeTransit, monkeypatch: pytest.MonkeyPatch
) -> None:
    time = Time()
    live = search(telegram, transit, Context(), limits=RateLimit(((60.0, 2),)), clock=time)
    for _ in range(3):
        live.handle(typed(1, "jahnplatz")["inline_query"])
    assert len(transit.searches) == 2
    text = sent(telegram.inline_answers[0][1][0])
    assert live.taken(1, text) is not None
    time.now = KEEP + 1
    assert live.taken(1, text) is None
    live.expire()
    assert live._offers == {}

    def down(*args: object) -> list[Place]:
        raise TransitError("planner down")

    monkeypatch.setattr(transit, "find_places", down)
    live.handle(typed(2, "jahnplatz")["inline_query"])
    assert telegram.inline_answers[-1][1] == []
