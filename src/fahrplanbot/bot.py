"""The Telegram bot: long polling, access, a tile menu, one trip planner per person.

Only private chats. The admin (``ADMIN_ID``) is always allowed. Access (``ACCESS``):

- ``allowlist``: anyone else who writes gets "private bot" and the admin gets ✅ Allow /
  🚫 Block buttons (callback ``ad:y:<id>`` / ``ad:n:<id>``); 👥 Users (``ad:ls``,
  ``/users``) lists who's allowed, with 🗑 to remove (``ad:rm:<id>``); 📊 Stats (``ad:st``,
  ``/stats``) shows totals (stats.py).
- ``public``: anyone who isn't blocked; 👥 Users shows only how many people there are.

Stored about a person: Telegram ID, status and the day last seen (no names: the admin's
screens look names up live), language, settings, places, the open trip. ``cleanup`` deletes
everything about people inactive for ``INACTIVE`` and trips older than ``TRIP_AGE``.
``/forget`` deletes it all now (on an allow list, the ID and status stay). Each person may
do ``ratelimit.LIMITS`` actions; more get a "slow down" note.

Language: German until the person picks one. The first time, the bot asks (in all three
languages) with a 📱 share-number button and a button per language; a shared number
sets it by its country code (+49 German, +30 Greek, else English). Only the language is
kept, never the number. ⚙️ Settings change it later.

The chat stays short (tidy.py): a new screen deletes the previous one, and what a person
sends is deleted once it's handled. ✅ Allow / 🚫 Block requests stay until answered.

Callback data: ``menu`` (the tiles), ``hp`` help, ``pv`` privacy, ``st`` settings
(``st:l:<lang>``, ``st:ph`` ask for the number, ``st:dt`` Deutschlandticket only, ``st:v`` the
admin switches between the timetable clients, see versions.py,
``st:mp`` light or dark maps, ``st:ld`` / ``st:ld:<min>`` how long before leaving to
remind, ``st:fg`` / ``st:fg:y`` delete my data), ``tp…`` the trip planner
(trip_planner.py), ``dp…`` departures (departures.py), ``rm…`` / ``rg…`` reminders and
regular trips (reminders.py).

Reminders come from a background thread (``reminders.Runner``) as new messages with sound.

Each update runs in a worker thread (a trip across Germany can take a minute), one at a
time per person. Never log what people search, send or save, nor phone numbers.
"""

import logging
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Protocol

from fahrplanbot.departures import BOARD_KEY, DepartureBoard
from fahrplanbot.labels import ICONS
from fahrplanbot.live import START, Context, LiveSearch
from fahrplanbot.ratelimit import RateLimit
from fahrplanbot.reminders import LEAD_KEY, LEADS, REGULAR, Reminders, Runner, lead_of
from fahrplanbot.stats import KEEP_DAYS, Usage, stats_text
from fahrplanbot.store import Store
from fahrplanbot.telegram import MAX_MESSAGE_LENGTH, Keyboard, Picture, TelegramError
from fahrplanbot.texts import (
    LANG_NAMES,
    LANG_PROMPT,
    SHARE_BUTTON,
    TEXTS,
    Lang,
    as_lang,
    lang_from_phone,
    lang_named,
    tr,
)
from fahrplanbot.tidy import ALERT, PROMPT, SCREEN, Tidy
from fahrplanbot.trip_planner import DT_KEY, MAP_KEY, TRIP_KEY, Planner, TripPlanner, TripSetup
from fahrplanbot.versions import VERSION_KEY, Version, Versions

log = logging.getLogger(__name__)

WORKERS = 16  # mostly waiting for the timetable servers: up to a minute for a long trip
LIVE_WORKERS = 4  # for searches while typing, so those never hold up anything else
MAX_WAITING = 3  # one person's updates in work or waiting, so nobody takes all the workers
# Telegram unreachable this long: exit, so Docker restarts the bot. Sharing gluetun's network,
# it loses its connection when gluetun restarts and gets it back only by restarting too.
OFFLINE_EXIT = 300.0  # seconds
INACTIVE = timedelta(days=183)  # about 6 months without using the bot: delete their data
TRIP_AGE = timedelta(days=1)  # an open trip older than this is deleted
CLEANUP_EVERY = 3600.0  # seconds
INLINE_CHECK = {False: 60.0, True: 600.0}  # seconds until looking again if inline mode is on
LANG_KEY = "lang"
ASKED_KEY = "lang_asked"
COMMANDS: dict[Lang, dict[str, str]] = {
    "de": {
        "menu": "Menü",
        "trip": "Neue Suche",
        "departures": "Abfahrten an einer Haltestelle",
        "reminders": "Erinnerungen und regelmäßige Fahrten",
        "settings": "Einstellungen",
        "help": "So geht's",
        "privacy": "Was der Bot speichert",
    },
    "en": {
        "menu": "Menu",
        "trip": "New trip",
        "departures": "Departures at a stop",
        "reminders": "Reminders and regular trips",
        "settings": "Settings",
        "help": "How it works",
        "privacy": "What the bot stores",
    },
    "el": {
        "menu": "Μενού",
        "trip": "Νέα αναζήτηση",
        "departures": "Αναχωρήσεις από μια στάση",
        "reminders": "Υπενθυμίσεις και τακτικές διαδρομές",
        "settings": "Ρυθμίσεις",
        "help": "Πώς λειτουργεί",
        "privacy": "Τι αποθηκεύει το bot",
    },
}
APPROVED = "✅ Freigeschaltet! · Εγκρίθηκες! · You're in!"


class Telegram(Protocol):
    def get_updates(self, offset: int | None, timeout: int = ...) -> list[dict[str, Any]]: ...
    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, *, silent: bool = False
    ) -> int: ...
    def show_picture(
        self,
        chat_id: int,
        message_id: int | None,
        picture: Picture,
        text: str,
        keyboard: Keyboard | None = None,
    ) -> int: ...
    def send_reply_keyboard(
        self, chat_id: int, text: str, rows: list[list[dict[str, Any]]] | None
    ) -> int: ...
    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None: ...
    def answer_callback(self, callback_id: str, text: str | None = None) -> None: ...
    def delete_message(self, chat_id: int, message_id: int) -> None: ...
    def chat_name(self, chat_id: int) -> str: ...
    def set_commands(self, commands: dict[str, str], language: str | None = None) -> None: ...
    def inline_mode(self) -> bool: ...
    def answer_inline(
        self,
        query_id: str,
        results: list[dict[str, Any]],
        *,
        cache: int = 0,
        button: tuple[str, str] | None = None,
    ) -> None: ...


def grid(buttons: Sequence[tuple[str, str]]) -> Keyboard:
    """Tiles in rows of 3; where that would leave one alone, the last rows of 2
    (4 → 2+2, 7 → 3+2+2)."""
    items = list(buttons)
    if len(items) % 3 == 1 and len(items) > 1:
        head, tail = items[:-4], items[-4:]
        return [*grid(head), tail[:2], tail[2:]]
    return [items[i : i + 3] for i in range(0, len(items), 3)]


def _name(person: dict[str, Any]) -> str:
    first, last = person.get("first_name") or "", person.get("last_name") or ""
    name = f"{first} {last}".strip() or "?"
    if person.get("username"):
        name += f" (@{person['username']})"
    return name[:80]


def _language_keyboard() -> list[list[dict[str, Any]]]:
    return [
        [{"text": SHARE_BUTTON, "request_contact": True}],
        [{"text": name} for name in LANG_NAMES.values()],
    ]


class Bot:
    def __init__(
        self,
        telegram: Telegram,
        store: Store,
        trip: TripSetup,
        *,
        admin: int,
        now: Callable[[], datetime],
        public: bool = False,
        limits: RateLimit | None = None,
        proxy_area: Callable[[], str] | None = None,
        standard: Version = "efa",
    ) -> None:
        self._telegram = telegram
        self._store = store
        self._trip = trip
        self._admin = admin
        self._now = now
        self._versions = Versions[Planner](
            trip.transit, trip.service, standard=standard, picked=self._picked_version
        )
        self._public = public
        self._limits = limits or RateLimit()
        self._proxy_area = proxy_area  # for 📊 Stats; None: no proxies
        self._since = now()
        self._count = Usage(store, now)
        self._warned: set[int] = set()
        self._tidy = Tidy(telegram, store, now)
        self._locks: defaultdict[int, threading.Lock] = defaultdict(threading.Lock)
        self._waiting: defaultdict[int, int] = defaultdict(int)
        self._locks_lock = threading.Lock()
        self._inline = False  # inline mode is on: show the 🔎 buttons
        self.live = LiveSearch(
            telegram,
            self._versions.of,
            trip.pois,
            lang=self.lang,
            allowed=self._may_use,
            context=self._live_context,
        )
        self.reminders = Runner(
            self._versions.of,
            store,
            self._alert,
            self._release,
            lang=self.lang,
            allowed=self._may_use,
            now=now,
            count=self._count,
            ride=trip.transit.ride,
            refresh=trip.service.refresh if trip.service is not None else None,
        )

    def _picked_version(self, user: int) -> str | None:
        """Only the admin may try another version than everybody's."""
        return self._store.get_meta(user, VERSION_KEY) if user == self._admin else None

    # -- running -------------------------------------------------------------------------

    def run(self) -> None:
        for lang, commands in COMMANDS.items():
            try:  # German is the default list; the others for phones set to that language
                self._telegram.set_commands(commands, None if lang == "de" else lang)
            except TelegramError as e:
                log.warning("Couldn't set the command list: %s", e)
        threading.Thread(target=self._cleanup_loop, name="cleanup", daemon=True).start()
        threading.Thread(target=self._inline_loop, name="inline", daemon=True).start()
        threading.Thread(
            target=self.reminders.run, args=(threading.Event(),), name="reminders", daemon=True
        ).start()
        offset: int | None = None
        with (
            ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="update") as pool,
            ThreadPoolExecutor(max_workers=LIVE_WORKERS, thread_name_prefix="live") as typing,
        ):
            offline_since: float | None = None
            while True:
                try:
                    updates = self._telegram.get_updates(offset)
                except TelegramError as e:
                    log.warning("getUpdates failed: %s", e)
                    offline_since = offline_since or time.monotonic()
                    if time.monotonic() - offline_since >= OFFLINE_EXIT:
                        log.error("Telegram unreachable for %d s: exiting", OFFLINE_EXIT)
                        raise SystemExit(1) from e
                    threading.Event().wait(5)
                    continue
                offline_since = None
                for update in updates:
                    offset = int(update["update_id"]) + 1
                    if "inline_query" in update:
                        self.live.note(update["inline_query"])
                        typing.submit(self.handle_safely, update)
                    else:
                        pool.submit(self.handle_safely, update)

    def _cleanup_loop(self) -> None:
        while True:
            try:
                self.cleanup()
            except Exception:
                log.exception("Cleanup failed")
            time.sleep(CLEANUP_EVERY)

    def _inline_loop(self) -> None:
        while True:
            self.check_inline()
            time.sleep(INLINE_CHECK[self._inline])

    def check_inline(self) -> None:
        """Telegram refuses a message with a 🔎 button while inline mode is off."""
        try:
            on = self._telegram.inline_mode()
        except TelegramError as e:
            log.info("Couldn't check inline mode: %s", e)
            return
        if on != self._inline:
            log.info("Search as you type: %s", "on" if on else "off")
        self._inline = on

    def cleanup(self) -> None:
        """Deletes old screens, the data of people inactive for ``INACTIVE`` and trips older
        than ``TRIP_AGE``."""
        self._tidy.sweep()
        self.live.expire()
        now = self._now()
        for user in self._store.inactive_with_jobs(now.date() - INACTIVE, REGULAR):
            try:  # else they'd think no message means "on time"; stays, so it isn't tracked
                self._telegram.send_message(user, tr(self.lang(user), "g_ended"))
            except TelegramError as e:
                log.info("Couldn't say that regular trips ended: %s", e)
        people = self._store.expire_people(now.date() - INACTIVE, keep_access=not self._public)
        trips = sum(self._store.expire_trips(k, now - TRIP_AGE) for k in (TRIP_KEY, BOARD_KEY))
        self._store.expire_usage(now.date() - timedelta(days=KEEP_DAYS - 1))
        if people or trips:
            log.info("Cleanup: %d rows of inactive people, %d old trips deleted", people, trips)

    def handle_safely(self, update: dict[str, Any]) -> None:
        try:
            self.handle(update)
        except Exception:
            log.exception("Update failed")  # the type and trace only: no message contents

    def _enter(self, user: int) -> "threading.Lock | None":
        """The person's lock, or None when too many of their updates are waiting already."""
        with self._locks_lock:
            if user != self._admin and self._waiting[user] >= MAX_WAITING:
                return None
            self._waiting[user] += 1
            return self._locks[user]

    def _leave(self, user: int) -> None:
        with self._locks_lock:
            self._waiting[user] -= 1
            if not self._waiting[user]:
                del self._waiting[user], self._locks[user]

    def handle(self, update: dict[str, Any]) -> None:
        if isinstance(update.get("inline_query"), dict):
            self.live.handle(update["inline_query"])
            return
        message, query = update.get("message"), update.get("callback_query")
        source = message or query
        if not isinstance(source, dict):
            return
        person = source.get("from") or {}
        chat = (message or (query or {}).get("message") or {}).get("chat") or {}
        user = person.get("id")
        if not isinstance(user, int) or chat.get("type") != "private":
            return
        if user != self._admin and not self._limits.allow(user):
            self._slow_down(user, query)
            return
        lock = self._enter(user)
        if lock is None:
            self._slow_down(user, query)
            return
        try:
            with lock:
                self._warned.discard(user)
                if query is not None:
                    self._callback(user, person, query)
                elif message is not None and self._message(user, person, message):
                    incoming = message.get("message_id")
                    if isinstance(incoming, int):
                        self._tidy.drop_incoming(user, incoming)
        finally:
            self._leave(user)

    def _slow_down(self, user: int, query: dict[str, Any] | None) -> None:
        text = tr(self.lang(user), "slow_down")
        try:
            if query is not None:
                self._telegram.answer_callback(str(query.get("id")), text)
            elif user not in self._warned:  # once, not for every message of a flood
                self._tidy.add(user, self._telegram.send_message(user, text))
        except TelegramError as e:
            log.info("Slow-down note failed: %s", e)
        self._warned.add(user)

    # -- language ------------------------------------------------------------------------

    def lang(self, user: int) -> Lang:
        return as_lang(self._store.get_meta(user, LANG_KEY))

    def _ask_language(self, user: int, header: str = "") -> None:
        self._store.set_meta(user, ASKED_KEY, "1")
        text = f"{header}\n\n{LANG_PROMPT}" if header else LANG_PROMPT
        question = self._telegram.send_reply_keyboard(user, text, _language_keyboard())
        self._tidy.clear(user, PROMPT)
        self._tidy.add(user, question, PROMPT)

    def _set_language(self, user: int, lang: Lang) -> None:
        self._store.set_meta(user, LANG_KEY, lang)
        self._store.set_meta(user, ASKED_KEY, "1")
        text = f"{tr(lang, 'lang_set', lang=LANG_NAMES[lang])}\n\n{tr(lang, 'welcome')}"
        welcome = self._telegram.send_reply_keyboard(user, text, None)  # also hides the buttons
        self._tidy.clear(user, PROMPT)
        self._menu(user, None)
        self._tidy.add(user, welcome)  # after the menu, so they stay together until the next screen

    def _contact(self, user: int, contact: dict[str, Any]) -> None:
        if contact.get("user_id") != user:  # someone else's card: not theirs to go by
            text = tr(self.lang(user), "not_own_number")
            self._tidy.add(user, self._telegram.send_message(user, text))
            return
        log.info("Language set from a shared number")  # never the number
        self._set_language(user, lang_from_phone(str(contact.get("phone_number") or "")))

    # -- access --------------------------------------------------------------------------

    def _allowed(self, user: int, person: dict[str, Any]) -> bool:
        if user == self._admin:
            return True
        known = self._store.user(user)
        today = self._now().date()
        if known is not None and known.status == "blocked":
            return False
        if known is not None and known.status == "allowed":
            self._store.seen(user, today)
            return True
        if self._public:
            self._store.set_user(user, "allowed", today)
            log.info("A new user")
            return True
        lang = self.lang(user)
        if known is None:
            self._store.set_user(user, "pending", today)
            log.info("Access requested by a new user")
            self._show(user, None, tr(lang, "private"), None)
            buttons = [[("✅ Allow", f"ad:y:{user}"), ("🚫 Block", f"ad:n:{user}")]]
            self._telegram.send_message(  # the name only in this message, never stored
                self._admin, f"🔔 {_name(person)} (ID {user}) wants to use the trip bot.", buttons
            )
        else:
            self._show(user, None, tr(lang, "still_waiting"), None)
        return False

    def _may_use(self, user: int) -> bool:
        known = self._store.user(user)
        return user == self._admin or (known is not None and known.status == "allowed")

    def _display(self, user: int) -> str:
        try:
            return self._telegram.chat_name(user)
        except TelegramError:
            return f"ID {user}"

    def _admin_action(self, parts: list[str], message_id: int) -> None:
        action = parts[0] if parts else ""
        if action == "ls":
            self._users(message_id)
            return
        if action == "st":
            self._stats(message_id)
            return
        target = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else None
        if target is None:
            return
        name = self._display(target)
        if action == "y" and self._store.set_status(target, "allowed"):
            self._telegram.edit_message(self._admin, message_id, f"✅ {name} can use the bot.")
            self._tidy.add(self._admin, message_id)  # answered: goes with the next screen
            self._ask_language(target, APPROVED)
            self._tidy.clear(target, SCREEN)  # "private bot"
        elif action == "n" and self._store.set_status(target, "blocked"):
            self._telegram.edit_message(self._admin, message_id, f"🚫 {name} is blocked.")
            self._tidy.add(self._admin, message_id)
        elif action == "rm" and self._store.set_status(target, "blocked"):
            self._store.delete_jobs(target)
            self._users(message_id)

    def _stats(self, message_id: int | None) -> None:
        area = self._proxy_area() if self._proxy_area is not None else None
        text = stats_text(self._store, self._now(), since=self._since, area=area)
        lang = self.lang(self._admin)
        rows: Keyboard = [
            [(tr(lang, "update"), "ad:st"), (tr(lang, "tile_users"), "ad:ls")],
            [(tr(lang, "menu"), "menu")],
        ]
        self._show(self._admin, message_id, text, rows)

    def _users(self, message_id: int | None) -> None:
        rows: Keyboard = []
        if self._public:
            text = (
                f"👥 Public bot: {self._store.count_users('allowed')} people "
                f"(data deleted after {INACTIVE.days} days without use), "
                f"{self._store.count_users('blocked')} blocked."
            )
        else:
            allowed = self._store.users("allowed")
            rows = [[(f"🗑 {self._display(u.id)}", f"ad:rm:{u.id}")] for u in allowed]
            text = "👥 Allowed (tap to remove):" if allowed else "👥 Nobody else is allowed yet."
            pending = self._store.users("pending")
            if pending:
                text += "\n\nWaiting: " + ", ".join(self._display(u.id) for u in pending)
        rows.append([(tr(self.lang(self._admin), "menu"), "menu")])
        self._show(self._admin, message_id, text, rows)

    # -- messages and buttons --------------------------------------------------------------

    def _screens(self, user: int) -> tuple[TripPlanner, DepartureBoard, Reminders]:
        lang = self.lang(user)
        planner = self._planner(user, lang)
        board = DepartureBoard(
            self._versions.of(user),
            self._trip.links,
            self._store.person(user),
            self._store.places(user),
            lambda message_id, text, keyboard: self._show(user, message_id, text, keyboard),
            now=self._now,
            lang=lang,
            ask_location=lambda: self._ask_location(user, lang),
            count=self._count,
            pois=self._trip.pois,
            live=self._inline,
        )
        reminders = Reminders(
            self._store,
            user,
            lambda message_id, text, keyboard: self._show(user, message_id, text, keyboard),
            now=self._now,
            lang=lang,
            search=planner.search,
            release=self._release,
            count=self._count,
        )
        planner.alerts = reminders
        return planner, board, reminders

    def _planner(self, user: int, lang: Lang) -> TripPlanner:
        return TripPlanner(
            self._trip,
            self._versions.of(user),
            self._store.person(user),
            self._store.places(user),
            lambda message_id, text, keyboard, picture=None: self._show(
                user, message_id, text, keyboard, picture
            ),
            now=self._now,
            lang=lang,
            ask_location=lambda: self._ask_location(user, lang),
            beside=lambda text: self._beside(user, text),
            count=self._count,
            live=self._inline,
        )

    def _live_context(self, user: int) -> Context:
        planner, board, _ = self._screens(user)
        return board.live_context() or planner.live_context()

    def _message(self, user: int, person: dict[str, Any], message: dict[str, Any]) -> bool:
        """Handles a message; False if it wasn't for the bot to answer (then it stays)."""
        if not self._allowed(user, person):
            known = self._store.user(user)
            return known is not None and known.status == "pending"
        contact = message.get("contact")
        if isinstance(contact, dict):
            self._contact(user, contact)
            return True
        text = str(message.get("text") or "").strip()
        picked = lang_named(text)
        if picked is not None:
            self._set_language(user, picked)
            return True
        first_time = self._store.get_meta(user, ASKED_KEY) is None
        if first_time:
            self._ask_language(user)
        planner, board, _ = self._screens(user)
        location = message.get("location")
        if isinstance(location, dict):
            venue = message.get("venue") or {}
            try:
                lat, lon = float(location["latitude"]), float(location["longitude"])
            except (KeyError, TypeError, ValueError):
                return False
            if not board.on_location(lat, lon):
                planner.on_location(lat, lon, str(venue.get("title") or ""))
        elif text.startswith("/"):
            command, _, args = text[1:].partition(" ")
            self._command(user, command.split("@")[0].lower(), args.strip(), first_time)
        elif text:
            self._text(user, text, planner, board, tapped=bool(message.get("via_bot")))
        else:
            return False  # a photo, a sticker, …
        return True

    def _text(
        self, user: int, text: str, planner: TripPlanner, board: DepartureBoard, *, tapped: bool
    ) -> None:
        """Something typed, or a ``tapped`` result of the live search."""
        spot = self.live.taken(user, text) if tapped else None
        if spot is not None:
            if not board.on_place(spot):
                planner.on_place(spot)
            return
        if tapped:  # too long ago: search for it
            text = text.lstrip(ICONS + "🏠💼⭐🕘 ")
        if not board.on_text(text):
            planner.on_text(text)

    def _command(self, user: int, command: str, args: str, first_time: bool) -> None:
        lang = self.lang(user)
        planner, board, reminders = self._screens(user)
        if command in ("departures", "abfahrten"):
            planner.cancel()
            board.start(None, args)
            return
        board.close()
        if command in ("help", "hilfe"):
            self._show(user, None, tr(lang, "help"), [[(tr(lang, "menu"), "menu")]])
        elif command in ("privacy", "datenschutz"):
            self._show(user, None, self._privacy(user, lang), [[(tr(lang, "menu"), "menu")]])
        elif command in ("settings", "einstellungen"):
            self._settings(user, None)
        elif command in ("forget", "vergessen"):
            self._forget(user, None)
        elif command in ("reminders", "erinnerungen"):
            reminders.overview(None)
        elif command == "users" and user == self._admin:
            self._users(None)
        elif command == "stats" and user == self._admin:
            self._stats(None)
        elif command == "trip" or (command == "start" and args not in ("", START)):
            planner.start(None, args)
        elif not first_time:  # /menu, /start, anything else (the first time: the question)
            self._menu(user, None)

    def _callback(self, user: int, person: dict[str, Any], query: dict[str, Any]) -> None:
        callback_id = str(query.get("id"))
        message_id = (query.get("message") or {}).get("message_id")
        data = str(query.get("data") or "")
        try:
            self._telegram.answer_callback(callback_id)
        except TelegramError as e:
            log.info("answerCallbackQuery failed: %s", e)
        if not isinstance(message_id, int):
            return
        action, _, rest = data.partition(":")
        parts = rest.split(":") if rest else []
        if action == "ad":
            if user == self._admin:
                self._admin_action(parts, message_id)
            return
        if not self._allowed(user, person):
            return
        lang = self.lang(user)
        menu_row = [(tr(lang, "menu"), "menu")]
        planner, board, reminders = self._screens(user)
        if action == "dp":
            planner.cancel()
            board.handle(parts, message_id)
            return
        board.close()
        if action == "tp":
            planner.handle(parts, message_id)
        elif action in ("rm", "rg"):
            reminders.handle(action, parts, message_id)
        elif action == "st":
            self._settings_action(user, parts, message_id)
        elif action == "hp":
            self._show(user, message_id, tr(lang, "help"), [menu_row])
        elif action == "pv":
            self._show(user, message_id, self._privacy(user, lang), [menu_row])
        else:
            self._menu(user, message_id)

    # -- screens -------------------------------------------------------------------------

    def _privacy(self, user: int, lang: Lang) -> str:
        text = tr(lang, "privacy", servers=tr(lang, f"privacy_{self._versions.name(user)}"))
        return text if self._public else f"{text}\n\n{tr(lang, 'privacy_private')}"

    def _menu(self, user: int, message_id: int | None) -> None:
        lang = self.lang(user)
        dt = tr(lang, "on" if self._store.get_meta(user, DT_KEY) == "1" else "off")
        text = (
            f"{tr(lang, 'menu_title')}\n\n{tr(lang, 'menu_status', dt=dt, lang=LANG_NAMES[lang])}"
        )
        tiles = [
            (tr(lang, "tile_trip"), "tp"),
            (tr(lang, "tile_departures"), "dp"),
            (tr(lang, "tile_reminders"), "rm"),
            (tr(lang, "tile_favourites"), "tp:fv"),
            (tr(lang, "tile_settings"), "st"),
            (tr(lang, "tile_help"), "hp"),
            (tr(lang, "tile_privacy"), "pv"),
        ]
        if user == self._admin:
            text += self._version_line(user, lang)
            tiles += [(tr(lang, "tile_users"), "ad:ls"), (tr(lang, "tile_stats"), "ad:st")]
        if message_id is not None:
            self._store.delete_meta(user, TRIP_KEY)  # the menu closes an open question
        quick = [(tr(lang, "go_home"), "tp:go:home"), (tr(lang, "go_work"), "tp:go:work")]
        self._show(user, message_id, text, [quick, *grid(tiles)])

    def _version_line(self, user: int, lang: Lang) -> str:
        """Which version the admin has, if there are two."""
        if user != self._admin or not self._versions.two:
            return ""
        return "\n" + tr(lang, "version", x=tr(lang, f"version_{self._versions.name(user)}"))

    def _switch_version(self, user: int) -> None:
        if user == self._admin and self._versions.two:
            other = "efa" if self._versions.name(user) == "service" else "service"
            self._store.set_meta(user, VERSION_KEY, other)

    def _settings(self, user: int, message_id: int | None) -> None:
        lang = self.lang(user)
        dt_on = self._store.get_meta(user, DT_KEY) == "1"
        dark = self._store.get_meta(user, MAP_KEY) == "dark"
        text = "\n".join(
            (
                tr(lang, "settings_title"),
                "",
                tr(lang, "settings_lang", lang=LANG_NAMES[lang]),
                tr(lang, "settings_dt", dt=tr(lang, "on" if dt_on else "off")),
                tr(lang, "settings_map", x=tr(lang, "map_dark" if dark else "map_light")),
                tr(lang, "r_lead", n=self._lead(user)),
            )
        )
        text += self._version_line(user, lang)
        languages = [
            (f"{name} ✅" if code == lang else name, f"st:l:{code}")
            for code, name in LANG_NAMES.items()
        ]
        rows: Keyboard = [
            languages,
            [(tr(lang, "detect_lang"), "st:ph")],
            [(tr(lang, "dt_setting_on" if dt_on else "dt_setting_off"), "st:dt")],
            [
                (tr(lang, "map_setting_dark" if dark else "map_setting_light"), "st:mp"),
                (tr(lang, "r_lead_button", n=self._lead(user)), "st:ld"),
            ],
            [(tr(lang, "edit_favourites"), "tp:fv"), (tr(lang, "forget_button"), "st:fg")],
            [(tr(lang, "menu"), "menu")],
        ]
        if user == self._admin and self._versions.two:
            now = self._versions.name(user)
            rows.insert(-1, [(tr(lang, f"version_{now}_button"), "st:v")])
        self._show(user, message_id, text, rows)

    def _lead(self, user: int) -> int:
        return round(lead_of(self._store, user).total_seconds() / 60)

    def _set_lead(self, user: int, arg: str, message_id: int) -> None:
        """How long before leaving reminders come: the choices, or ``arg`` picked."""
        lang, reminders = self.lang(user), self._screens(user)[2]
        if arg.isdigit() and int(arg) in LEADS:
            self._store.set_meta(user, LEAD_KEY, arg)
            reminders.reschedule()
            reminders.overview(message_id)
            return
        now = self._lead(user)
        choices = [
            (tr(lang, "minutes", n=n) + (" ✅" if n == now else ""), f"st:ld:{n}") for n in LEADS
        ]
        rows = [*grid(choices), [(tr(lang, "tile_reminders"), "rm"), (tr(lang, "menu"), "menu")]]
        self._show(user, message_id, tr(lang, "r_lead_ask"), rows)

    def _settings_action(self, user: int, parts: list[str], message_id: int) -> None:
        action, arg = [*parts, "", ""][:2]
        lang = self.lang(user)
        if action == "l" and arg in TEXTS:
            self._store.set_meta(user, LANG_KEY, arg)
            self._store.set_meta(user, ASKED_KEY, "1")
            self._tidy.clear(user, PROMPT)  # answered here instead
        elif action == "v":
            self._switch_version(user)
        elif action == "ph":
            self._ask_language(user)
            return
        elif action == "dt":
            if self._store.get_meta(user, DT_KEY) == "1":
                self._store.delete_meta(user, DT_KEY)
            else:
                self._store.set_meta(user, DT_KEY, "1")
        elif action == "mp":
            if self._store.get_meta(user, MAP_KEY) == "dark":
                self._store.delete_meta(user, MAP_KEY)
            else:
                self._store.set_meta(user, MAP_KEY, "dark")
        elif action == "ld":
            self._set_lead(user, arg, message_id)
            return
        elif action == "fg" and arg == "y":
            self._forget(user, message_id)
            return
        elif action == "fg":
            rows: Keyboard = [[(tr(lang, "forget_yes"), "st:fg:y"), (tr(lang, "back"), "st")]]
            self._show(user, message_id, tr(lang, "forget_confirm"), rows)
            return
        self._settings(user, message_id)

    def _forget(self, user: int, message_id: int | None) -> None:
        lang = self.lang(user)
        self._show(user, message_id, tr(lang, "forgotten"), [[(tr(lang, "menu"), "menu")]])
        self._tidy.clear(user, PROMPT)
        self._tidy.clear(user, ALERT)
        self.live.forget(user)
        self._store.forget(user, keep_access=not self._public)  # last: also the message IDs

    # -- output --------------------------------------------------------------------------

    def _show(
        self,
        chat: int,
        message_id: int | None,
        text: str,
        keyboard: Keyboard | None,
        picture: Picture | None = None,
    ) -> int | None:
        """Edit ``message_id`` in place (button flows), or send a new message. Either way it's
        the one live screen: the previous one is deleted. Without its ``picture`` if Telegram
        doesn't take that."""
        text = text[:MAX_MESSAGE_LENGTH]
        if message_id is not None and self._tidy.outdated(chat, message_id):
            message_id = None
        if picture is not None:
            try:
                shown = self._telegram.show_picture(chat, message_id, picture, text, keyboard)
                self._tidy.show(chat, shown)
                return shown
            except TelegramError as e:
                log.warning("Showing a picture failed, text only: %s", e)
        if message_id is not None:
            try:
                self._telegram.edit_message(chat, message_id, text, keyboard)
                self._tidy.show(chat, message_id)
                return message_id
            except TelegramError as e:
                log.info("Edit failed, sending a new message: %s", e)
        shown = self._telegram.send_message(chat, text, keyboard)
        self._tidy.show(chat, shown)
        return shown

    def _beside(self, user: int, text: str) -> None:
        """A plain message next to the current screen; goes with the next screen."""
        self._tidy.add(user, self._telegram.send_message(user, text[:MAX_MESSAGE_LENGTH]))

    def _alert(self, user: int, text: str, keyboard: Keyboard, replaces: int | None) -> int:
        """A new message with sound for a reminder, instead of its previous one."""
        shown = self._telegram.send_message(user, text[:MAX_MESSAGE_LENGTH], keyboard)
        self._tidy.add(user, shown, ALERT)
        if replaces is not None:
            self._tidy.remove(user, replaces)
        return shown

    def _release(self, user: int, message_id: int) -> None:
        """An alert whose trip is over: it goes with the next screen."""
        if self._tidy.tracks(user, message_id):
            self._tidy.add(user, message_id)

    def _ask_location(self, user: int, lang: Lang) -> None:
        button = {"text": tr(lang, "send_location_button"), "request_location": True}
        prompt = self._telegram.send_reply_keyboard(user, tr(lang, "send_location"), [[button]])
        self._tidy.add(user, prompt)  # next to the trip; goes with the next screen
