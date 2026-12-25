"""🔎 Search as you type: Telegram's inline mode, only in the person's own chat with the bot.

A 🔎 button on the question screens puts ``@bot`` into the text field; from then on Telegram
sends what's typed as inline queries, and the bot answers with a list above the field. Tapping
a result sends it as a message (``via_bot``), which the bot takes as the answer to its question
and deletes like anything else sent to it. Needs inline mode switched on at @BotFather
(``/setinline``); until then there are no 🔎 buttons.

Nothing typed: 🏠 💼 ⭐ 🕘. From ``MIN_QUERY`` characters on: the ones of those that match,
then the usual search. Typing is fast: only the newest query of a person is worked on, and
``LIMITS`` caps how many reach the timetable servers.

What was offered is kept in memory only, for ``KEEP`` seconds, to know which place a tapped
result is. Never log queries or results.
"""

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from fahrplanbot.labels import ICONS
from fahrplanbot.pois import PoiIndex, distance, find_places, fold, is_ours
from fahrplanbot.ratelimit import RateLimit
from fahrplanbot.telegram import TelegramError
from fahrplanbot.texts import Lang, tr
from fahrplanbot.transit import Place, TransitError, place_json

log = logging.getLogger(__name__)

MIN_QUERY = 3  # characters; shorter ones match everything
MAX_QUERY = 100
MAX_SAVED = 12
KEEP = 600.0  # seconds a result can still be tapped
MAX_OFFERS = 100  # per person
CACHE = 20  # seconds Telegram may show the same answer again to the same person
LIMITS: tuple[tuple[float, int], ...] = ((60.0, 60), (3600.0, 600))
START = "menu"  # /start menu: the button for people who haven't opened the bot

Spot = dict[str, Any]  # {"label", "place"}


class Telegram(Protocol):
    def answer_inline(
        self,
        query_id: str,
        results: list[dict[str, Any]],
        *,
        cache: int = 0,
        button: tuple[str, str] | None = None,
    ) -> None: ...


class Transit(Protocol):
    def find_places(self, query: str, near: Place | None = None) -> list[Place]: ...


@dataclass(frozen=True, slots=True)
class Context:
    """What the person is being asked just now."""

    saved: Sequence[tuple[str, Spot]] = ()  # (icon, place)
    near: Place | None = None  # rank from here
    start: Place | None = None  # where the trip starts, if known: say how far it is


class LiveSearch:
    def __init__(
        self,
        telegram: Telegram,
        transit: Callable[[int], Transit],  # a person's (versions.py)
        pois: PoiIndex | None,
        *,
        lang: Callable[[int], Lang],
        allowed: Callable[[int], bool],
        context: Callable[[int], Context],
        limits: RateLimit | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._telegram = telegram
        self._transit = transit
        self._pois = pois
        self._lang = lang
        self._allowed = allowed
        self._context = context
        self._limits = limits or RateLimit(LIMITS)
        self._clock = clock
        self._newest: dict[int, str] = {}
        self._offers: dict[int, OrderedDict[str, tuple[float, Spot]]] = {}
        self._lock = threading.Lock()

    def note(self, query: dict[str, Any]) -> None:
        """Called in the order the queries arrive, before they wait for a worker."""
        user = (query.get("from") or {}).get("id")
        if isinstance(user, int):
            with self._lock:
                self._newest[user] = str(query.get("id"))

    def handle(self, query: dict[str, Any]) -> None:
        user, query_id = (query.get("from") or {}).get("id"), str(query.get("id"))
        if not isinstance(user, int) or self._old(user, query_id):
            return
        try:
            if query.get("chat_type") != "sender" or not self._allowed(user):
                # another chat, or someone who hasn't opened the bot: only the way there
                label = tr(self._lang(user), "live_open")
                self._telegram.answer_inline(query_id, [], button=(label, START))
                return
            text = " ".join(str(query.get("query") or "").split())[:MAX_QUERY]
            results = self._results(user, text)
            if self._old(user, query_id):
                return
            self._telegram.answer_inline(query_id, results, cache=CACHE if text else 0)
        except TelegramError as e:  # e.g. too late: the person has typed on
            log.info("answerInlineQuery failed: %s", e)
        finally:
            with self._lock:
                if self._newest.get(user) == query_id:
                    del self._newest[user]

    def taken(self, user: int, text: str) -> Spot | None:
        """The place behind a tapped result (its message text), if it's still known."""
        with self._lock:
            offer = self._offers.get(user, OrderedDict()).get(text)
        return offer[1] if offer is not None and self._clock() - offer[0] < KEEP else None

    def forget(self, user: int) -> None:
        with self._lock:
            self._offers.pop(user, None)

    def _old(self, user: int, query_id: str) -> bool:
        with self._lock:
            return self._newest.get(user, query_id) != query_id

    # -- results -------------------------------------------------------------------------

    def _results(self, user: int, text: str) -> list[dict[str, Any]]:
        lang, context = self._lang(user), self._context(user)
        words = fold(text).split()
        offers: dict[str, Spot] = {}
        results: list[dict[str, Any]] = []

        def offer(message: str, spot: Spot, title: str, description: str) -> None:
            if message not in offers:
                offers[message] = spot
                results.append(_article(len(results), message, title, description))

        for icon, spot in context.saved:
            name = str(spot["place"]["name"])
            label = str(spot["label"]).lstrip(ICONS + "🏠💼 ")
            known = fold(f"{label} {name}")
            if all(w in known for w in words) and len(results) < MAX_SAVED:
                title, where = (label, name) if label != name else _halves(name)
                offer(f"{icon} {label}", spot, title, f"{icon} {where}".strip())
        if len(text) >= MIN_QUERY and self._limits.allow(user):
            saved = {spot["place"]["id"] for spot in offers.values()}
            found = [p for p in self._search(user, text, context.near) if p.efa_id not in saved]
            ours = [p for p in found if is_ours(p)]
            for place in found:
                icon = "🚏" if place.kind == "stop" else "📍"
                title, where = _halves(place.name)
                if place in ours and title.endswith(")") and " (" in title:
                    title, _, street = title[:-1].partition(" (")  # "Starbucks (Marktweg)"
                    where = f"{street}, {where}"
                about = [f"{icon} {where}".strip()]
                if context.start is not None:
                    about.append(distance(lang, place.km_to(context.start)))
                if ours and place is ours[-1]:
                    about.append("© OpenStreetMap")
                spot = {"label": f"{icon} {place.name}", "place": place_json(place)}
                offer(f"{icon} {place.name}", spot, title, " · ".join(about))
        self._keep(user, offers)
        return results

    def _search(self, user: int, text: str, near: Place | None) -> list[Place]:
        words = text.split()
        if len(words) > 1 and len(words[-1]) == 1 and words[-1].isalpha():
            text = " ".join(words[:-1])  # "Paderborn h": the servers would look for an "H"
        if self._pois is not None:
            text = self._pois.complete(text, near)
        try:
            return find_places(self._transit(user), self._pois, text, near, typing=True)
        except TransitError as e:
            log.warning("Live search failed: %s", e)
            return []

    def _keep(self, user: int, offers: dict[str, Spot]) -> None:
        now = self._clock()
        with self._lock:
            mine = self._offers.setdefault(user, OrderedDict())
            for message, spot in offers.items():
                mine[message] = (now, spot)
                mine.move_to_end(message)
            while len(mine) > MAX_OFFERS:
                mine.popitem(last=False)

    def expire(self) -> None:
        """Drops offers nobody can tap any more."""
        old = self._clock() - KEEP
        with self._lock:
            for user, mine in list(self._offers.items()):
                kept = OrderedDict((m, o) for m, o in mine.items() if o[0] > old)
                if kept:
                    self._offers[user] = kept
                else:
                    del self._offers[user]


def _halves(name: str) -> tuple[str, str]:
    """ "Bielefeld, Jahnplatz" → ("Jahnplatz", "Bielefeld")."""
    town, _, rest = name.partition(", ")
    return (rest, town) if rest else (name, "")


def _article(number: int, message: str, title: str, description: str) -> dict[str, Any]:
    return {
        "type": "article",
        "id": str(number),
        "title": title,
        "description": description,
        "input_message_content": {"message_text": message},
    }
