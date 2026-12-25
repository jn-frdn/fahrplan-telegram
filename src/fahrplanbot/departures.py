"""🚏 Departures: the next departures at a stop nearby or at any stop, for one person.

Start: 📍 the closest stop (a shared location), saved stops, favourites that are stops, or
a typed name / maps link. Near a point: the 3 closest stops with the walk there and the
closest one's board. A board: the next 10 departures with live delay, platform and
cancellations; it changes only on 🔄.

Callback data (all ``dp:…``):
    dp              start screen            dp:loc        ask for the location
    dp:s:<i>        stop i of the start screen            dp:n:<i>  nearby stop i
    dp:c:<i>        search result i         dp:at:<lat>:<lon>  stops near a point
    dp:u            update                  dp:l          later
    dp:sv           save / unsave           dp:b          back to the start

The screen's state is in the person's meta (``board``), deleted after a day like an open
trip; saved stops in the place lists (``stops``). Never log places or searches.
"""

import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

from fahrplanbot.journey import hm, mode_icon, platform_name
from fahrplanbot.labels import ICONS, place_name, shorten, spot_label
from fahrplanbot.live import Context
from fahrplanbot.maps_link import Fetch, LinkError, find_link, resolve
from fahrplanbot.place_lists import Lists, ListsError, PlaceLists
from fahrplanbot.pois import OSM, PoiIndex, find_places, is_ours
from fahrplanbot.stats import BOARDS, FAILED, Count, ignore
from fahrplanbot.telegram import LIVE, Keyboard
from fahrplanbot.texts import Lang, tr
from fahrplanbot.transit import (
    LONG_DISTANCE_NAME,
    Departure,
    NearbyStop,
    Place,
    TransitError,
    place_from_json,
    place_json,
)

log = logging.getLogger(__name__)

BOARD_KEY = "board"
FRESH = timedelta(minutes=30)  # typed text or a location answers the question this long
NEARBY = 3
MAX_SAVED = 8
BOARD_SIZE = 10
ASKING = ("ask", "choose")  # steps where a typed stop answers

NEAR_LABEL = 25  # characters, with the distance behind it


class Boards(Protocol):
    def find_places(self, query: str, near: Place | None = None) -> list[Place]: ...
    def stops_near(self, place: Place) -> list[NearbyStop]: ...
    def board(
        self, stop: Place, after: datetime | None = None, limit: int = 10
    ) -> list[Departure]: ...


class Meta(Protocol):
    def get_meta(self, key: str) -> str | None: ...
    def set_meta(self, key: str, value: str) -> None: ...
    def delete_meta(self, key: str) -> None: ...


class Show(Protocol):
    def __call__(
        self, message_id: int | None, text: str, keyboard: Keyboard | None, /
    ) -> int | None: ...


def _key(d: Departure) -> str:
    """Tells departures in the same minute apart."""
    return f"{d.planned.isoformat()}|{d.line}|{d.direction}|{d.platform}"


def departure_line(lang: Lang, d: Departure) -> str:
    """'11:18 (+3)  🚌 95 → Jahnplatz · Steig 2'."""
    late = f" ({d.delay_minutes:+d})" if d.delay_minutes else ""
    icon = mode_icon(d.mode, long_distance=bool(LONG_DISTANCE_NAME.match(d.line)))
    where = f"{icon} {d.line} → {d.direction}"
    if d.other_stop:
        where += tr(lang, "board_from", x=d.other_stop)
    if d.cancelled:
        return f"{hm(d.planned)} ❌  {where} · {tr(lang, 'cancelled')}"
    platform = f" · {platform_name(lang, d.platform, d.mode)}" if d.platform else ""
    return f"{hm(d.planned)}{late}  {where}{platform}"


class DepartureBoard:
    def __init__(
        self,
        transit: Boards,
        links: Fetch | None,
        store: Meta,
        lists: PlaceLists,
        show: Show,
        *,
        now: Callable[[], datetime],
        lang: Lang,
        ask_location: Callable[[], None],
        count: Count = ignore,
        pois: PoiIndex | None = None,
        live: bool = False,
    ) -> None:
        self._live = live  # a 🔎 button for the search as you type (live.py)
        self._transit = transit
        self._links = links
        self._store = store
        self._lists = lists
        self._show = show
        self._now = now
        self._lang = lang
        self._ask_location = ask_location
        self._count = count
        self._pois = pois

    def _t(self, key: str, **values: object) -> str:
        return tr(self._lang, key, **values)

    @property
    def _end(self) -> list[tuple[str, str]]:
        return [(self._t("back"), "dp:b"), (self._t("menu"), "menu")]

    # -- state ---------------------------------------------------------------------------

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self._store.get_meta(BOARD_KEY) or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, state: dict[str, Any]) -> None:
        state["at"] = self._now().isoformat()
        self._store.set_meta(BOARD_KEY, json.dumps(state))

    def _waiting(self, *steps: str) -> bool:
        state = self._state()
        if state.get("step") not in steps:
            return False
        return self._now() - datetime.fromisoformat(state["at"]) <= FRESH

    def close(self) -> None:
        """Another screen opened: typed text and locations aren't for this one anymore."""
        if self._state():
            self._store.delete_meta(BOARD_KEY)

    def _choices(self) -> list[dict[str, Any]]:
        """Saved stops, then favourites that are stops."""
        lists = self._lists.load()
        found = {
            s["place"]["id"]: s for s in lists["favourites"] if s["place"].get("kind") == "stop"
        }
        saved = {s["place"]["id"]: s for s in lists["stops"]}
        return [*saved.values(), *(s for i, s in found.items() if i not in saved)]

    # -- entry points ----------------------------------------------------------------------

    def start(self, message_id: int | None, query: str = "") -> None:
        self._save({"step": "ask"})
        if query:
            self._search(message_id, query)
            return
        stops = [
            [(f"🚏 {spot_label(s).lstrip(ICONS + ' ')}", f"dp:s:{i}")]
            for i, s in enumerate(self._choices())
        ]
        rows: Keyboard = [[(self._t("live"), LIVE)]] if self._live else []
        rows.append([(self._t("b_nearby"), "dp:loc")])
        rows += stops
        rows.append([(self._t("menu"), "menu")])
        self._show(message_id, f"{self._t('tile_departures')}\n\n{self._t('b_ask')}", rows)

    def on_text(self, text: str) -> bool:
        """A typed stop or maps link, if the screen asked for one (False: not for us)."""
        if not self._waiting(*ASKING):
            return False
        url = find_link(text)
        if url is None:
            self._search(None, text)
            return True
        try:
            target = resolve(url, self._links or (lambda _: None))
        except LinkError as e:
            self._show(None, self._t("bad_link", e=e), [self._end])
            return True
        if target.lat is not None and target.lon is not None:
            self.nearby(None, target.lat, target.lon)
        else:
            self._search(None, target.name)
        return True

    def on_place(self, spot: dict[str, Any]) -> bool:
        """A result of the live search, if the screen asked for a stop (False: not for us)."""
        if not self._waiting(*ASKING):
            return False
        self._pick(None, place_from_json(spot["place"]))
        return True

    def live_context(self) -> Context | None:
        """None: this screen isn't asking."""
        if not self._waiting(*ASKING):
            return None
        stops = self._choices()
        near = place_from_json(stops[0]["place"]) if stops else None
        return Context(saved=[("🚏", s) for s in stops], near=near)

    def on_location(self, lat: float, lon: float) -> bool:
        """A shared location, if the screen asked for a stop (False: not for us)."""
        if not self._waiting("loc", *ASKING):
            return False
        self.nearby(None, lat, lon)
        return True

    def nearby(self, message_id: int | None, lat: float, lon: float) -> None:
        """The stops closest to a point, and the closest one's board."""
        shown = self._show(message_id, self._t("searching"), None)
        try:
            near = self._transit.stops_near(Place.at(lat, lon, ""))[:NEARBY]
        except TransitError as e:
            log.warning("Departures: stops nearby failed: %s", e)
            self._count(FAILED)
            self._show(shown, self._t("search_failed", e=e), [self._end])
            return
        if not near:
            self._save({"step": "ask"})
            self._show(shown, self._t("b_no_stops"), [self._end])
            return
        stops = [
            {"place": place_json(s.place), "metres": s.metres, "walk": s.walk_minutes} for s in near
        ]
        self._board(shown, {"near": stops, "stop": stops[0]["place"]})

    # -- buttons -------------------------------------------------------------------------

    def handle(self, parts: list[str], message_id: int | None) -> None:
        state = self._state()
        action, args = (parts[0], parts[1:]) if parts else ("", [])
        actions: dict[str, Callable[[], None]] = {
            "loc": self._location,
            "s": lambda: self._board(message_id, {"stop": self._choices()[int(args[0])]["place"]}),
            "n": lambda: self._board(
                message_id, {"near": state["near"], "stop": state["near"][int(args[0])]["place"]}
            ),
            "c": lambda: self._pick(message_id, place_from_json(state["found"][int(args[0])])),
            "at": lambda: self.nearby(message_id, float(args[0]), float(args[1])),
            "u": lambda: self._board(message_id, {**state, "after": None, "skip": []}),
            "l": lambda: self._board(
                message_id, {**state, "after": state["last"], "skip": state["edge"]}
            ),
            "sv": lambda: self._toggle_saved(message_id, state),
        }
        try:
            if action in actions:
                actions[action]()
                return
        except (IndexError, KeyError, TypeError, ValueError):
            pass  # an old button whose list is gone
        self.start(message_id)

    def _location(self) -> None:
        self._save({"step": "loc"})
        self._ask_location()

    def _toggle_saved(self, message_id: int | None, state: dict[str, Any]) -> None:
        stop = state["stop"]

        def change(lists: Lists) -> None:
            kept = [s for s in lists["stops"] if s["place"]["id"] != stop["id"]]
            if len(kept) == len(lists["stops"]):
                kept.append({"label": f"🚏 {stop['name']}", "place": stop})
            lists["stops"] = kept[-MAX_SAVED:]

        try:
            self._lists.update(change)
        except ListsError as e:
            log.warning("Departures: saved stops not changed (%s)", e)
            self._show(
                message_id, self._t("save_failed"), [[(self._t("update"), "dp:u")], self._end]
            )
            return
        self._board(message_id, {**state, "after": None, "skip": []})

    # -- search ------------------------------------------------------------------------

    def _search(self, message_id: int | None, query: str) -> None:
        query = " ".join(query.split())[:100]
        shown = self._show(message_id, self._t("searching"), None)
        choices = self._choices()
        near = place_from_json(choices[0]["place"]) if choices else None
        try:
            found = find_places(self._transit, self._pois, query, near)
        except TransitError as e:
            log.warning("Departures: search failed: %s", e)
            self._count(FAILED)
            self._show(shown, self._t("search_failed", e=e), [self._end])
            return
        if not found:
            self._show(shown, self._t("nothing_found", q=shorten(query)), [self._end])
            return
        if len(found) == 1:
            self._pick(shown, found[0])
            return
        self._save({"step": "choose", "found": [place_json(p) for p in found]})
        rows: Keyboard = [
            [(f"{'🚏' if p.kind == 'stop' else '📍'} {place_name(p.name)}", f"dp:c:{i}")]
            for i, p in enumerate(found)
        ]
        text = self._t("b_which") + (f"\n\n{OSM}" if any(is_ours(p) for p in found) else "")
        self._show(shown, text, [*rows, self._end])

    def _pick(self, message_id: int | None, place: Place) -> None:
        if place.kind == "stop":
            self._board(message_id, {"stop": place_json(place)})
        else:  # an address or a point: the stops near it
            self.nearby(message_id, place.lat, place.lon)

    # -- the board -----------------------------------------------------------------------

    def _board(self, message_id: int | None, state: dict[str, Any]) -> None:
        stop = place_from_json(state["stop"])
        after = datetime.fromisoformat(state["after"]) if state.get("after") else None
        state = {"step": "board", "stop": state["stop"], "near": state.get("near") or []} | {
            "after": state.get("after"),
            "skip": state.get("skip") or [],
        }
        again = [(self._t("update"), "dp:u")]
        try:
            departures = self._fetch(stop, after, set(state["skip"]))
        except TransitError as e:
            log.warning("Departures: board failed: %s", e)
            self._count(FAILED)
            self._save(state)
            self._show(message_id, self._t("b_failed", e=e), [again, self._end])
            return
        if departures:
            last = departures[-1].planned
            state["last"] = last.isoformat()
            shown = state["skip"] if after == last else []  # still the same busy minute
            state["edge"] = [*shown, *(_key(d) for d in departures if d.planned == last)]
            again.append((self._t("later"), "dp:l"))
        self._save(state)
        self._count(BOARDS)
        lines = [f"🚏 {stop.name}"]
        for near in state["near"]:
            if near["place"]["id"] == stop.efa_id:
                lines.append(self._t("b_walk", m=near["metres"], n=near["walk"]))
        lines.append("")
        lines += [departure_line(self._lang, d) for d in departures] or [self._t("b_none")]
        saved = any(s["place"]["id"] == stop.efa_id for s in self._lists.load()["stops"])
        rows: Keyboard = [
            [(f"🚏 {place_name(n['place']['name'], NEAR_LABEL)} · {n['metres']} m", f"dp:n:{i}")]
            for i, n in enumerate(state["near"])
            if n["place"]["id"] != stop.efa_id
        ]
        rows += [
            again,
            [(self._t("b_unsave" if saved else "b_save"), "dp:sv")],
            self._end,
        ]
        self._show(message_id, "\n".join(lines), rows)

    def _fetch(self, stop: Place, after: datetime | None, skip: set[str]) -> list[Departure]:
        """The board from ``after``, without the departures in ``skip`` (shown already): a busy
        minute with more departures than fit on one board isn't skipped."""
        found = self._transit.board(stop, after, BOARD_SIZE + len(skip))
        fresh = [d for d in found if _key(d) not in skip][:BOARD_SIZE]
        if not fresh and found and after is not None:  # all shown already: move on
            return self._transit.board(stop, after + timedelta(minutes=1), BOARD_SIZE)
        return fresh
