import sqlite3
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from fahrplanbot.bot import MAX_WAITING, Bot
from fahrplanbot.ratelimit import RateLimit
from fahrplanbot.route_map import MapError
from fahrplanbot.store import Store
from fahrplanbot.telegram import Keyboard, Picture, TelegramError
from fahrplanbot.trip_planner import TripSetup
from tests.helpers import NOW, Clock, FakeTransit, trips_on_map

ADMIN = 100
AUNT = 200
INCOMING = 5000  # ID of what a person sends


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str, Keyboard | None]] = []
        self.edits: list[tuple[int, int, str, Keyboard | None]] = []
        self.reply_keyboards: list[tuple[int, str, list[list[dict[str, Any]]] | None]] = []
        self.toasts: list[str] = []
        self.pictures: list[tuple[int | None, Picture, str]] = []
        self.picture_error = ""
        self.chat: dict[int, list[int]] = {}  # the bot's messages still visible
        self.deleted: list[tuple[int, int]] = []
        self.delete_error = ""
        self.fail_edits = False
        self.inline = False
        self.inline_answers: list[tuple[str, list[dict[str, Any]], tuple[str, str] | None]] = []

    def get_updates(self, offset: int | None, timeout: int = 30) -> list[dict[str, Any]]:
        return []

    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, *, silent: bool = False
    ) -> int:
        self.sent.append((chat_id, text, keyboard))
        self.chat.setdefault(chat_id, []).append(len(self.sent))
        return len(self.sent)

    def send_reply_keyboard(
        self, chat_id: int, text: str, rows: list[list[dict[str, Any]]] | None
    ) -> int:
        self.reply_keyboards.append((chat_id, text, rows))
        self.chat.setdefault(chat_id, []).append(900 + len(self.reply_keyboards))
        return 900 + len(self.reply_keyboards)

    def show_picture(
        self,
        chat_id: int,
        message_id: int | None,
        picture: Picture,
        text: str,
        keyboard: Keyboard | None = None,
    ) -> int:
        if self.picture_error:
            raise TelegramError(self.picture_error)
        self.pictures.append((message_id, picture, text))
        if message_id is None:
            return self.send_message(chat_id, text, keyboard)
        self.edit_message(chat_id, message_id, text, keyboard)
        return message_id

    def delete_message(self, chat_id: int, message_id: int) -> None:
        if self.delete_error:
            raise TelegramError(self.delete_error)
        self.deleted.append((chat_id, message_id))
        if message_id in self.chat.get(chat_id, []):
            self.chat[chat_id].remove(message_id)

    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None:
        if self.fail_edits:
            raise TelegramError("editMessageText: message to edit not found")
        self.edits.append((chat_id, message_id, text, keyboard))

    def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        if text:
            self.toasts.append(text)

    def chat_name(self, chat_id: int) -> str:
        return f"Test {chat_id}"

    def inline_mode(self) -> bool:
        return self.inline

    def answer_inline(
        self,
        query_id: str,
        results: list[dict[str, Any]],
        *,
        cache: int = 0,
        button: tuple[str, str] | None = None,
    ) -> None:
        self.inline_answers.append((query_id, results, button))

    def set_commands(self, commands: dict[str, str], language: str | None = None) -> None:
        pass

    def last(self, chat: int) -> tuple[str, dict[str, str]]:
        """The newest text shown in a chat (sent or edited) and its buttons."""
        newest = max(
            [(i, t, k) for i, (c, t, k) in enumerate(self.sent) if c == chat]
            + [(1000 + i, t, k) for i, (c, _, t, k) in enumerate(self.edits) if c == chat]
        )
        text, keyboard = newest[1], newest[2]
        return text, {label: data for row in keyboard or [] for label, data in row}


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def bot(telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock) -> Bot:
    return Bot(telegram, store, TripSetup(transit), admin=ADMIN, now=clock)


def person(user: int, lang: str = "de") -> dict[str, Any]:
    return {"id": user, "first_name": "Test", "last_name": str(user), "language_code": lang}


def message(user: int, text: str = "", lang: str = "de", **extra: Any) -> dict[str, Any]:
    body = {
        "message_id": INCOMING,
        "from": person(user, lang),
        "chat": {"id": user, "type": "private"},
        **extra,
    }
    if text:
        body["text"] = text
    return {"update_id": 1, "message": body}


def press(user: int, data: str, message_id: int = 5, lang: str = "de") -> dict[str, Any]:
    chat = {"id": user, "type": "private"}
    query = {"id": "q", "from": person(user, lang), "data": data,
             "message": {"message_id": message_id, "chat": chat}}  # fmt: skip
    return {"update_id": 2, "callback_query": query}


def contact(user: int, phone: str, owner: int | None = None) -> dict[str, Any]:
    card = {"phone_number": phone, "first_name": "Test", "user_id": owner or user}
    return message(user, contact=card)


def test_strangers_wait_for_the_admin(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    bot.handle(message(AUNT, "Jahnplatz", lang="en"))
    assert telegram.sent[0][0] == AUNT
    assert telegram.sent[0][1].startswith("🔒 Das ist ein privater Bot.")  # German by default
    admin_chat, text, buttons = telegram.sent[1]
    assert admin_chat == ADMIN
    assert text == f"🔔 Test {AUNT} (ID {AUNT}) wants to use the trip bot."
    assert buttons == [[("✅ Allow", f"ad:y:{AUNT}"), ("🚫 Block", f"ad:n:{AUNT}")]]

    bot.handle(message(AUNT, "Jahnplatz"))
    assert telegram.sent[-1][1].startswith("🔒 Warte noch")
    bot.handle(press(AUNT, f"ad:y:{AUNT}"))  # only the admin can allow
    assert store.user(AUNT).status == "pending"  # type: ignore[union-attr]

    bot.handle(press(ADMIN, f"ad:y:{AUNT}", message_id=2))
    assert telegram.edits[-1][:3] == (ADMIN, 2, f"✅ Test {AUNT} can use the bot.")
    chat, text, rows = telegram.reply_keyboards[-1]  # asked for the language at once
    assert chat == AUNT
    assert text.startswith("✅ Freigeschaltet! · Εγκρίθηκες! · You're in!\n\n🌐 Welche Sprache?")
    assert rows == [
        [{"text": "📱 Nummer teilen · Αριθμός · Share number", "request_contact": True}],
        [{"text": "🇩🇪 Deutsch"}, {"text": "🇬🇷 Ελληνικά"}, {"text": "🇬🇧 English"}],
    ]

    bot.handle(contact(AUNT, "+30 690 000 0000"))  # a Greek number: Greek
    assert telegram.reply_keyboards[-1] == (
        AUNT,
        "🌐 Γλώσσα: 🇬🇷 Ελληνικά ✅\n\n✅ Μπήκες! Γράψε πού θέλεις να πας, π.χ. Bielefeld Hbf, "
        "ή άνοιξε το ☰ Μενού.",
        None,  # the buttons go away
    )
    text, shown = telegram.last(AUNT)
    assert text.startswith("🚆 Fahrplan – τι θέλεις να κάνεις;")
    assert store.get_meta(AUNT, "lang") == "el"
    bot.handle(message(AUNT, "jahnplatz"))
    text, shown = telegram.last(AUNT)
    assert text == "🔍 Προς τα πού: ποιο από αυτά;"
    assert "🚏 Jahnplatz, Bielefeld" in shown


@pytest.mark.parametrize(
    ("phone", "lang"),
    [("4915112345678", "de"), ("+30 2101234567", "el"), ("+44 7700 900000", "en"),
     ("0049 151 1", "de")],
)  # fmt: skip
def test_language_from_the_number(bot: Bot, store: Store, phone: str, lang: str) -> None:
    bot.handle(contact(ADMIN, phone))
    assert store.get_meta(ADMIN, "lang") == lang


def test_someone_elses_number_doesnt_count(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    bot.handle(contact(ADMIN, "+30 690 000 0000", owner=AUNT))
    assert store.get_meta(ADMIN, "lang") is None
    assert telegram.sent[-1][1] == "📱 Bitte teile deine eigene Nummer mit dem Knopf."


def test_first_time_asks_then_language_buttons(
    bot: Bot, telegram: FakeTelegram, store: Store
) -> None:
    bot.handle(message(ADMIN, "/start"))
    assert telegram.reply_keyboards[-1][1].startswith("🌐 Welche Sprache?")
    assert telegram.sent == []  # just the question the first time
    bot.handle(message(ADMIN, "🇬🇧 English"))
    assert store.get_meta(ADMIN, "lang") == "en"
    text, _ = telegram.last(ADMIN)
    assert text == (
        "🚆 Fahrplan – what would you like to do?\n\n🎫 Deutschlandticket only: off · 🌐 🇬🇧 English"
    )
    rows = telegram.sent[-1][2]
    assert rows == [
        [("🏠 Go home", "tp:go:home"), ("💼 Go to work", "tp:go:work")],
        [("🚆 Trip", "tp"), ("🚏 Departures", "dp"), ("🔔 Reminders", "rm")],
        [("⭐ Favourites", "tp:fv"), ("⚙️ Settings", "st"), ("❓ Help", "hp")],
        [("🔒 Privacy", "pv"), ("👥 Users", "ad:ls"), ("📊 Stats", "ad:st")],
    ]
    count = len(telegram.reply_keyboards)
    bot.handle(message(ADMIN, "/menu"))  # asked once only
    assert len(telegram.reply_keyboards) == count


def test_settings(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/settings"))
    text, buttons = telegram.last(ADMIN)
    assert text == (
        "⚙️ Einstellungen\n\n🌐 Sprache: 🇩🇪 Deutsch\n🎫 Nur Deutschlandticket: aus\n🗺 Karten: hell"
        "\n⏰ Ich schreibe dir 15 min, bevor du los musst."
    )
    assert list(buttons)[:3] == ["🇩🇪 Deutsch ✅", "🇬🇷 Ελληνικά", "🇬🇧 English"]
    bot.handle(press(ADMIN, "st:dt"))
    assert store.get_meta(ADMIN, "dt") == "1"
    assert "🎫 Nur D-Ticket: an ✅" in telegram.last(ADMIN)[1]
    bot.handle(press(ADMIN, "st:l:el"))
    assert telegram.last(ADMIN)[0].startswith("⚙️ Ρυθμίσεις\n\n🌐 Γλώσσα: 🇬🇷 Ελληνικά")
    bot.handle(press(ADMIN, "st:ph"))
    assert telegram.reply_keyboards[-1][2][0][0]["request_contact"] is True  # type: ignore[index]
    bot.handle(press(ADMIN, "st:fg"))
    assert telegram.last(ADMIN)[0].startswith("🗑 Να διαγραφούν")
    bot.handle(press(ADMIN, "st:fg:y"))
    assert store.get_meta(ADMIN, "dt") is None
    assert store.get_meta(ADMIN, "lang") is None  # back to German


def test_admin_removes_and_blocks(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_user(AUNT, "allowed", NOW.date())
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(press(ADMIN, "ad:ls"))
    text, buttons = telegram.last(ADMIN)
    assert text == "👥 Allowed (tap to remove):"
    assert buttons == {f"🗑 Test {AUNT}": f"ad:rm:{AUNT}", "☰ Menü": "menu"}
    bot.handle(press(ADMIN, f"ad:rm:{AUNT}"))
    assert store.user(AUNT).status == "blocked"  # type: ignore[union-attr]
    count = len(telegram.sent)
    bot.handle(message(AUNT, "Jahnplatz"))  # blocked: no answer at all
    assert len(telegram.sent) == count
    bot.handle(message(AUNT, "/users"))  # not the admin
    assert len(telegram.sent) == count


def test_trip_from_the_menu(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang", "en")
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/trip cafe street"))
    assert telegram.last(ADMIN)[0].startswith("🚆 To 📍 Bielefeld, Cafe street 3")
    bot.handle(press(ADMIN, "tp:loc"))
    assert telegram.reply_keyboards[-1] == (
        ADMIN,
        "📍 Tap the button below to send your location.",
        [[{"text": "📍 Send my location", "request_location": True}]],
    )
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    text, buttons = telegram.last(ADMIN)
    assert text.startswith("🚆 📍 Your location → 📍 Bielefeld, Cafe street 3")
    assert "🎫 D-Ticket only ☐" in buttons
    assert buttons["☰ Menu"] == "menu"
    bot.handle(press(ADMIN, "menu"))
    assert telegram.last(ADMIN)[0].startswith("🚆 Fahrplan")
    bot.handle(press(ADMIN, "tp:fv"))  # the favourites tile, with no trip open
    assert telegram.last(ADMIN)[0] == "No favourites yet."
    bot.handle(press(ADMIN, "pv"))
    assert "efa-bw.de (NVBW)" in telegram.last(ADMIN)[0]


def test_groups_are_ignored_and_failed_edits_send_anew(
    bot: Bot, telegram: FakeTelegram, store: Store
) -> None:
    update = message(ADMIN, "Jahnplatz")
    update["message"]["chat"]["type"] = "group"
    bot.handle(update)
    assert telegram.sent == []
    telegram.fail_edits = True
    bot.handle(press(ADMIN, "tp"))
    assert telegram.sent[-1][1].startswith("🚆 Wohin?")


def test_exits_when_telegram_stays_unreachable(
    bot: Bot, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int | None] = []

    def offline(offset: int | None, timeout: int = 30) -> list[dict[str, Any]]:
        calls.append(offset)
        raise TelegramError("getUpdates: ConnectError")

    monkeypatch.setattr(telegram, "get_updates", offline)
    monkeypatch.setattr("fahrplanbot.bot.OFFLINE_EXIT", 0.0)
    with pytest.raises(SystemExit) as exited:
        bot.run()
    assert exited.value.code == 1
    assert len(calls) == 1


@pytest.fixture
def public(telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock) -> Bot:
    return Bot(telegram, store, TripSetup(transit), admin=ADMIN, now=clock, public=True)


def test_public_lets_anyone_in(public: Bot, telegram: FakeTelegram, store: Store) -> None:
    public.handle(message(AUNT, "Jahnplatz"))
    assert telegram.reply_keyboards[-1][0] == AUNT  # the language question
    assert telegram.last(AUNT)[0].startswith("🔍")
    assert all(chat != ADMIN for chat, _, _ in telegram.sent)
    public.handle(message(ADMIN, "/users"))
    assert telegram.last(ADMIN)[0].startswith("👥 Public bot: 1 people")
    store.set_status(AUNT, "blocked")
    count = len(telegram.sent)
    public.handle(message(AUNT, "Jahnplatz"))
    assert len(telegram.sent) == count


def test_forget_deletes_the_user_only_in_public_mode(
    bot: Bot, public: Bot, telegram: FakeTelegram, store: Store
) -> None:
    store.set_user(AUNT, "allowed", NOW.date())
    store.set_meta(AUNT, "lang", "en")
    bot.handle(message(AUNT, "/privacy"))
    assert "allow list" in telegram.last(AUNT)[0]
    bot.handle(message(AUNT, "/forget"))
    assert store.get_meta(AUNT, "lang") is None
    assert store.user(AUNT) is not None
    public.handle(message(AUNT, "/privacy"))
    assert "Freigabeliste" not in telegram.last(AUNT)[0]
    public.handle(message(AUNT, "/forget"))
    assert store.user(AUNT) is None
    assert store.get_meta(AUNT, "lang_asked") is None


@pytest.mark.parametrize("is_public", [True, False])
def test_cleanup(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock, is_public: bool
) -> None:
    bot = Bot(telegram, store, TripSetup(transit), admin=ADMIN, now=clock, public=is_public)
    other = AUNT + 1
    for user in (AUNT, other):
        store.set_user(user, "allowed", NOW.date())
        bot.handle(message(user, "Jahnplatz"))
        bot.handle(press(user, "st:dt"))
    clock.now = NOW + timedelta(hours=23)
    bot.cleanup()
    assert store.get_meta(AUNT, "trip") is not None
    clock.now = NOW + timedelta(hours=25)
    bot.cleanup()
    assert store.get_meta(AUNT, "trip") is None  # a day old
    assert store.get_meta(AUNT, "dt") == "1"
    clock.now = NOW + timedelta(days=100)
    bot.handle(press(other, "menu"))  # still around
    clock.now = NOW + timedelta(days=184)
    bot.cleanup()
    assert store.get_meta(AUNT, "dt") is None
    assert (store.user(AUNT) is None) == is_public  # the allow list still knows them
    assert store.get_meta(other, "dt") == "1"


def test_rate_limit(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock
) -> None:
    ticks = [0.0]
    limits = RateLimit(((60.0, 2),), lambda: ticks[0])
    bot = Bot(
        telegram, store, TripSetup(transit), admin=ADMIN, now=clock, public=True, limits=limits
    )
    for _ in range(5):
        bot.handle(message(AUNT, "/menu"))
    notes = [text for chat, text, _ in telegram.sent if text.startswith("⏳")]
    assert len(notes) == 1  # told once
    bot.handle(press(AUNT, "menu"))
    assert len(telegram.toasts) == 1
    count = len(telegram.sent)
    for _ in range(5):
        bot.handle(message(ADMIN, "/menu"))  # the admin has no limit
    assert len(telegram.sent) > count + 3
    ticks[0] = 60.0
    count = len(telegram.sent)
    bot.handle(message(AUNT, "/menu"))
    assert not telegram.sent[count][1].startswith("⏳")


def test_one_person_cant_take_all_workers(public: Bot) -> None:
    locks = [public._enter(AUNT) for _ in range(MAX_WAITING + 1)]
    assert locks[-1] is None
    assert all(lock is locks[0] is not None for lock in locks[:-1])
    assert public._enter(AUNT + 1) is not None  # others aren't affected
    for _ in range(MAX_WAITING):
        public._leave(AUNT)
    assert public._enter(AUNT) is not None


def test_old_database_loses_its_names(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, status TEXT)")
    db.execute("INSERT INTO users VALUES (?, 'Findable Name', 'allowed')", (AUNT,))
    db.commit()
    db.close()
    user = Store(path).user(AUNT)
    assert user is not None
    assert user.status == "allowed"
    assert user.seen
    assert Store(path).user(AUNT) == user  # opening it again changes nothing
    assert all(b"Findable" not in f.read_bytes() for f in tmp_path.iterdir())


def test_one_live_screen(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    chat = telegram.chat.setdefault(ADMIN, [])
    bot.handle(message(ADMIN, "/menu"))
    assert chat == [1]
    assert telegram.deleted == [(ADMIN, INCOMING)]  # the command is gone
    bot.handle(message(ADMIN, "cafe street"))
    assert len(chat) == 1
    assert chat != [1]
    trip = chat[0]
    bot.handle(press(ADMIN, "tp:loc", trip))
    assert chat == [trip, 901]  # the location question joins the trip
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    assert len(chat) == 1
    assert chat[0] not in (trip, 901)
    screen = chat[0]
    bot.handle(press(ADMIN, "menu", screen))
    assert chat == [screen]  # edited in place
    before = len(telegram.deleted)
    bot.handle(message(ADMIN, photo=[]))  # nothing the bot understands: left alone
    assert len(telegram.deleted) == before


def test_language_question_stays_until_answered(public: Bot, telegram: FakeTelegram) -> None:
    public.handle(message(AUNT, "Jahnplatz"))
    chat = telegram.chat[AUNT]
    assert 901 in chat
    public.handle(message(AUNT, "Jahnplatz"))
    assert 901 in chat
    assert len(chat) == 2
    public.handle(contact(AUNT, "+30 690 000 0000"))
    assert 901 not in chat
    assert len(chat) == 2  # the welcome and the menu
    assert telegram.deleted[-1] == (AUNT, INCOMING)  # the shared number too
    public.handle(message(AUNT, "/help"))
    assert len(chat) == 1


def test_requests_stay_until_answered(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(AUNT, "hi"))
    assert telegram.chat[AUNT] == [1]
    bot.handle(message(ADMIN, "/menu"))
    bot.handle(message(ADMIN, "/help"))
    assert telegram.chat[ADMIN] == [2, 4]  # the request and the help
    bot.handle(press(ADMIN, f"ad:y:{AUNT}", 2))
    assert telegram.chat[ADMIN] == [2, 4]
    assert telegram.chat[AUNT] == [901]  # "private bot" is gone
    bot.handle(message(ADMIN, "/menu"))
    assert telegram.chat[ADMIN] == [5]


def test_blocked_messages_are_left_alone(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_user(AUNT, "blocked", NOW.date())
    bot.handle(message(AUNT, "hi"))
    assert telegram.deleted == []


def test_old_screens_go_before_telegrams_limit(
    bot: Bot, telegram: FakeTelegram, store: Store, clock: Clock
) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/menu"))
    clock.now = NOW + timedelta(hours=25)
    bot.cleanup()
    assert telegram.chat[ADMIN] == [1]
    bot.handle(press(ADMIN, "hp", 1))  # still in use: sent anew
    assert telegram.chat[ADMIN] == [2]
    clock.now += timedelta(hours=46)
    bot.cleanup()
    assert telegram.chat[ADMIN] == []
    assert store.tracked() == []


def test_failed_deletes(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/menu"))
    telegram.delete_error = "deleteMessage: ConnectError"
    bot.handle(message(ADMIN, "/help"))
    assert [s.message for s in store.tracked(ADMIN)] == [1, 2]  # tried again later
    telegram.delete_error = "deleteMessage: Bad Request: message can't be deleted for everyone"
    bot.handle(message(ADMIN, "/menu"))
    assert [s.message for s in store.tracked(ADMIN)] == [3]
    assert {edit[1:3] for edit in telegram.edits} == {(1, "·"), (2, "·")}


def test_forget_leaves_no_message_ids(public: Bot, telegram: FakeTelegram, store: Store) -> None:
    public.handle(message(AUNT, "Jahnplatz"))
    public.handle(message(AUNT, "/forget"))
    assert len(telegram.chat[AUNT]) == 1
    assert store.tracked() == []
    assert store.user(AUNT) is None


class FakeMaps:
    def __init__(self) -> None:
        self.requests: list[str] = []
        self.fail = False

    def draw(self, request: str) -> bytes:
        self.requests.append(request)
        if self.fail:
            raise MapError("HTTP 500")
        return b"jpeg"


def test_map_above_the_connections(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock
) -> None:
    maps = FakeMaps()
    transit.data = trips_on_map()
    bot = Bot(telegram, store, TripSetup(transit, maps=maps), admin=ADMIN, now=clock)
    store.set_meta(ADMIN, "lang", "en")
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "cafe street"))
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    results, buttons = telegram.last(ADMIN)
    assert results.startswith("🚆 📍 Your location → 📍 Bielefeld, Cafe street 3\n")
    assert buttons["🗺 ①"] == "tp:m:0"
    assert buttons["🗺 ②"] == "tp:m:1"
    searches, (trip,) = len(transit.trips), telegram.chat[ADMIN]  # one message with it all
    assert telegram.pictures == [(trip, Picture(b"jpeg", "🗺 Map ①"), results)]

    bot.handle(press(ADMIN, "tp:m:1", trip))  # the other map, the same text and buttons
    assert telegram.pictures[1] == (trip, Picture(b"jpeg", "🗺 Map ②"), results)
    assert telegram.last(ADMIN) == (results, buttons)
    assert maps.requests[0] != maps.requests[1]
    assert telegram.chat[ADMIN] == [trip]
    assert len(transit.trips) == searches  # no new search

    maps.fail = True  # the connections matter more than the map
    bot.handle(press(ADMIN, "tp:u", trip))
    maps.fail = False
    telegram.picture_error = "editMessageText: Bad Request: no pictures today"
    bot.handle(press(ADMIN, "tp:u", trip))
    assert len(telegram.pictures) == 2
    assert telegram.last(ADMIN) == (results, buttons)
    telegram.picture_error = ""
    bot.handle(press(ADMIN, "tp:m:7", trip))  # an old button: the connections again
    assert len(telegram.pictures) == 3
    assert telegram.chat[ADMIN] == [trip]
    bot.handle(press(ADMIN, "tp:x:l", trip))  # a connection without coordinates
    assert len(telegram.pictures) == 3
    assert "🗺 Map ①" not in telegram.last(ADMIN)[1]


def test_dark_maps(
    telegram: FakeTelegram, store: Store, transit: FakeTransit, clock: Clock
) -> None:
    maps = FakeMaps()
    transit.data = trips_on_map()
    bot = Bot(telegram, store, TripSetup(transit, maps=maps), admin=ADMIN, now=clock)
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/settings"))
    text, buttons = telegram.last(ADMIN)
    assert "🗺 Karten: hell" in text
    bot.handle(press(ADMIN, buttons["🗺 Karten: hell ☀️"], telegram.chat[ADMIN][0]))
    text, buttons = telegram.last(ADMIN)
    assert "🗺 Karten: dunkel" in text
    bot.handle(message(ADMIN, "cafe street"))
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    assert maps.requests[-1].startswith("/styles/dark/static/")
    bot.handle(press(ADMIN, buttons["🗺 Karten: dunkel 🌙"], telegram.chat[ADMIN][0]))
    bot.handle(press(ADMIN, "tp:u", telegram.chat[ADMIN][0]))
    assert maps.requests[-1].startswith("/styles/light/static/")


def test_no_map_buttons_without_a_renderer(
    bot: Bot, telegram: FakeTelegram, store: Store, transit: FakeTransit
) -> None:
    transit.data = trips_on_map()
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "cafe street"))
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    buttons = telegram.last(ADMIN)[1]
    assert "🔄 Aktualisieren" in buttons
    assert not any(label.startswith("🗺") for label in buttons)


def test_reminder_next_to_the_screen(
    bot: Bot, telegram: FakeTelegram, store: Store, clock: Clock
) -> None:
    store.set_meta(ADMIN, "lang", "en")
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "cafe street"))
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    [trip] = telegram.chat[ADMIN]
    assert telegram.last(ADMIN)[1]["🔔 ②"] == "tp:n:1"
    bot.handle(press(ADMIN, "tp:n:1", trip))
    text, buttons = telegram.last(ADMIN)
    assert text.startswith("🔔 I'll write to you at 11:16, before you have to leave at 11:31.")
    bot.handle(press(ADMIN, buttons["◀ Back"], trip))
    assert telegram.last(ADMIN)[0].startswith("🚆 📍 Your location →")

    clock.now += timedelta(minutes=16)
    bot.reminders.tick()
    reminder = telegram.chat[ADMIN][-1]
    assert telegram.sent[-1][1].startswith("🔔 Leave at 11:31 (in 15 min)")
    bot.handle(message(ADMIN, "/menu"))  # a new screen, but the reminder stays
    menu = telegram.chat[ADMIN][-1]
    assert telegram.chat[ADMIN] == [reminder, menu]
    clock.now += timedelta(hours=2)
    bot.reminders.tick()  # arrived: it goes with the next screen
    assert telegram.chat[ADMIN] == [reminder, menu]
    bot.handle(message(ADMIN, "/help"))
    assert telegram.chat[ADMIN] == [telegram.chat[ADMIN][-1]]


def test_lead_time_setting(bot: Bot, telegram: FakeTelegram, store: Store) -> None:
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(press(ADMIN, "st:ld"))
    buttons = telegram.last(ADMIN)[1]
    assert buttons["15 min ✅"] == "st:ld:15"
    bot.handle(press(ADMIN, "st:ld:30"))
    assert store.get_meta(ADMIN, "lead") == "30"
    assert "⏰ Ich schreibe dir 30 min" in telegram.last(ADMIN)[0]
    bot.handle(press(ADMIN, "st:ld:9999"))
    assert store.get_meta(ADMIN, "lead") == "30"


def test_deleted_with_the_rest(
    bot: Bot, telegram: FakeTelegram, store: Store, clock: Clock
) -> None:
    store.set_user(AUNT, "allowed", NOW.date())
    for user in (ADMIN, AUNT):
        store.add_job(user, "regular", {"message": None}, None)
    bot.handle(press(ADMIN, f"ad:rm:{AUNT}"))
    assert store.jobs(AUNT, "regular") == []
    bot.handle(press(ADMIN, "st:fg:y"))
    assert store.jobs(ADMIN, "regular") == []


def test_inactive_people_hear_that_regular_trips_ended(
    bot: Bot, telegram: FakeTelegram, store: Store, clock: Clock
) -> None:
    store.set_user(AUNT, "allowed", NOW.date())
    store.add_job(AUNT, "regular", {"message": None}, None)
    bot.cleanup()
    assert telegram.sent == []
    clock.now += timedelta(days=200)
    bot.cleanup()
    assert telegram.last(AUNT)[0].startswith("📆 Deine regelmäßigen Fahrten sind beendet")
    assert store.jobs(AUNT, "regular") == []
    bot.cleanup()
    assert len(telegram.sent) == 1


def test_departures_and_trips_dont_mix(
    bot: Bot, telegram: FakeTelegram, store: Store, transit: FakeTransit
) -> None:
    store.set_meta(ADMIN, "lang", "en")
    store.set_meta(ADMIN, "lang_asked", "1")
    bot.handle(message(ADMIN, "/departures"))
    bot.handle(message(ADMIN, location={"latitude": 52.0, "longitude": 8.4}))
    assert telegram.last(ADMIN)[0].startswith("🚏 Bielefeld, Jahnplatz")
    bot.handle(message(ADMIN, "/departures"))
    bot.handle(message(ADMIN, "/trip"))  # now text is for the trip
    bot.handle(message(ADMIN, "cafe street"))
    assert "To 📍 Bielefeld, Cafe street 3" in telegram.last(ADMIN)[0]
    bot.handle(message(ADMIN, "/menu"))
    bot.handle(press(ADMIN, "tp:go:home"))
    assert "Type the address" in telegram.last(ADMIN)[0]
