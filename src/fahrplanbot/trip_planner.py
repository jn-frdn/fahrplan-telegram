"""🚆 Trip: connections between any two places in Germany, for one person.

Where to? and Where from? take a ⭐ favourite, a 🕘 recent place, a Google/Apple Maps link,
a shared location, or a typed address or stop (several matches: pick one). Then the next 2
connections, step by step, with ⏪ Earlier, ⏩ Later, 🕐 Time (leave now / in 15, 30, 60 min,
or a typed time, see when.py), 🔁 Way back, ⭐ Save and 🎫 Deutschlandticket only. The
first connection's route is a map picture above the text (route_map.py), 🗺 switches to
another one's. A location sent outside a trip asks: from here, to here, or departures?

🏠 Home and 💼 Work (the place lists' ``home`` and ``work``) are answers like favourites,
and from the menu a trip there: only the start is missing, so the location button comes
right away. For each connection: 🔔 remind me, 📆 I take this regularly (both reminders.py),
📤 a plain message to forward, ⚠️ what the operators say about its lines.

The trip being planned is kept in the person's store (meta ``trip``, JSON; with the text
and map requests of the connections shown, so another map needs no new search), the
Deutschlandticket switch in meta ``dt``, dark maps in meta ``map``;
⭐ favourites and 🕘 recent places in a ``PlaceLists``. Nothing about places is logged.

Callback data (all ``tp:…``):
    tp              new trip                tp:f:<i>      favourite i
    tp:r:<i>        recent place i          tp:c:<i>      search result i
    tp:b            back to the question    tp:loc        ask for the location
    tp:cl           the closest of what was searched (asks for the location)
    tp:lh:<o|d>     the sent location: from / to here
    tp:w:<minutes>  leave in … (0 = now)    tp:time       the time screen
    tp:x:<e|l>      earlier / later         tp:u          update
    tp:sw           way back                tp:sv         ⭐ save the destination
    tp:fv           edit favourites         tp:fd:<i>     delete favourite i
    tp:dt           Deutschlandticket only on/off
    tp:m:<i>        map of connection i     tp:n:<i>      remind me of connection i
    tp:g[:<i>]      take i regularly        tp:e[:<i>]    a message to forward
    tp:i            notices                 tp:go:<home|work>  go there
    tp:h:<home|work>  as the answer         tp:hs:<home|work>  set it
    tp:hd:<home|work>  delete it
"""

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from fahrplanbot.journey import NUMBERS, duration, hm, journey_lines, vehicle
from fahrplanbot.labels import ICONS, place_name, shorten, spot_label
from fahrplanbot.live import Context
from fahrplanbot.maps_link import Fetch, LinkError, find_link, resolve
from fahrplanbot.place_lists import Lists, ListsError, PlaceLists
from fahrplanbot.pois import OSM, PoiIndex, distance, find_places, is_ours
from fahrplanbot.route_map import DARK, LIGHT, MapError, route_request
from fahrplanbot.stats import FAILED, SEARCHES, SHARES, Count, ignore
from fahrplanbot.telegram import LIVE, Keyboard, Picture
from fahrplanbot.texts import TEXTS, Lang, fmt_day, tr
from fahrplanbot.transit import (
    BERLIN,
    Departure,
    Journey,
    Leg,
    NearbyStop,
    Place,
    TransitError,
    journey_from_json,
    journey_json,
)
from fahrplanbot.transit import place_from_json as _place
from fahrplanbot.transit import place_json as _place_json
from fahrplanbot.when import parse_when

log = logging.getLogger(__name__)

TRIP_KEY = "trip"
DT_KEY = "dt"
MAP_KEY = "map"  # "dark", else light
FRESH = timedelta(minutes=30)  # typed text/locations belong to a trip this long
MAX_FAVOURITES = 8
MAX_RECENT = 5
SHOWN = 2  # connections per search
LEAVE_IN_UNTIL = timedelta(hours=3)  # "leave in …" only for connections this soon
QUICK_MINUTES = (15, 30, 60)
CHOICES = ("choose", "closest")  # steps after a search
FAR_LABEL = 26  # characters of a place on a button that also says how far it is
QUESTIONS = ("dest", "origin", "home", "work")  # steps a place answers
OWN = {"home": "🏠", "work": "💼"}  # places with a button of their own
MAX_NOTICES = 8
OWN_LOCATION = {f"📍 {texts['your_location']}" for texts in TEXTS.values()}


class Show(Protocol):
    """A screen: edit message_id (None: send a new one); returns the message shown."""

    def __call__(
        self,
        message_id: int | None,
        text: str,
        keyboard: Keyboard | None,
        picture: Picture | None = None,
        /,
    ) -> int | None: ...


class Planner(Protocol):
    def find_places(self, query: str, near: Place | None = None) -> list[Place]: ...
    def takes_long(self, origin: Place, destination: Place) -> bool: ...
    def journeys(
        self, origin: Place, destination: Place, arrive_by: datetime, *, dt_only: bool = False
    ) -> list[Journey]: ...
    def departures(
        self, origin: Place, destination: Place, leave_at: datetime, *, dt_only: bool = False
    ) -> list[Journey]: ...

    # for departures.py and reminders.py
    def ride(self, leg: Leg) -> Leg: ...
    def stops_near(self, place: Place) -> list[NearbyStop]: ...
    def board(
        self, stop: Place, after: datetime | None = None, limit: int = 10
    ) -> list[Departure]: ...


class Service(Planner, Protocol):
    def refresh(self, journey: Journey) -> Journey: ...


class Maps(Protocol):
    def draw(self, request: str) -> bytes: ...


class Alerts(Protocol):
    """Reminders and regular trips (reminders.py)."""

    def follow(
        self,
        message_id: int | None,
        origin: dict[str, Any],
        dest: dict[str, Any],
        journey: Journey,
        *,
        dt_only: bool,
    ) -> None: ...
    def add_regular(
        self,
        message_id: int | None,
        origin: dict[str, Any],
        dest: dict[str, Any],
        journey: Journey,
        *,
        dt_only: bool,
    ) -> None: ...


class Meta(Protocol):
    """One person's small key/value state."""

    def get_meta(self, key: str) -> str | None: ...
    def set_meta(self, key: str, value: str) -> None: ...
    def delete_meta(self, key: str) -> None: ...


@dataclass(frozen=True, slots=True)
class TripSetup:
    transit: Planner
    service: "Service | None" = None  # the other version (versions.py)
    links: Fetch | None = None  # resolves short maps links; None = only full links
    maps: Maps | None = None  # draws routes; None = no map buttons
    pois: PoiIndex | None = None  # shops and the like; None = only the timetable servers' places


def _icon(place: Place) -> str:
    return "🚏" if place.kind == "stop" else "📍"


def _own_location(spot: dict[str, Any]) -> bool:
    """A shared location without a name: not worth a 🕘 entry (they'd all look the same)."""
    return spot["place"].get("kind") == "coord" and spot["label"] in OWN_LOCATION


class TripPlanner:
    def __init__(
        self,
        setup: TripSetup,
        transit: Planner,
        store: Meta,
        lists: PlaceLists,
        show: Show,
        *,
        now: Callable[[], datetime],
        lang: Lang = "de",
        ask_location: Callable[[], None] | None = None,
        beside: Callable[[str], None] | None = None,
        count: Count = ignore,
        live: bool = False,
    ) -> None:
        self._live = live  # 🔎 buttons for the search as you type (live.py)
        self.alerts: Alerts | None = None  # None: no 🔔 and 📆
        self._beside = beside  # sends a plain message next to the screen; None: no 📤
        self._maps = setup.maps
        self._pois = setup.pois
        self._transit = transit
        self._links = setup.links
        self._lists = lists
        self._store = store
        self._show = show
        self._now = now
        self.lang = lang
        self._ask_location = ask_location
        self._count = count

    def _t(self, key: str, **values: object) -> str:
        return tr(self.lang, key, **values)

    @property
    def _new(self) -> tuple[str, str]:
        return (self._t("new_trip"), "tp")

    @property
    def _menu(self) -> tuple[str, str]:
        return (self._t("menu"), "menu")

    def _live_row(self) -> Keyboard:
        return [[(self._t("live"), LIVE)]] if self._live else []

    @property
    def _back(self) -> tuple[str, str]:
        return (self._t("back"), "tp:b")

    # -- state ---------------------------------------------------------------------------

    def _draft(self) -> dict[str, Any] | None:
        raw = self._store.get_meta(TRIP_KEY)
        if raw is None:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def _save(self, draft: dict[str, Any]) -> None:
        draft["at"] = self._now().isoformat()
        self._store.set_meta(TRIP_KEY, json.dumps(draft))

    def _fresh(self) -> dict[str, Any] | None:
        draft = self._draft()
        if draft is None:
            return None
        try:
            at = datetime.fromisoformat(str(draft.get("at")))
        except ValueError:
            return None
        return draft if self._now() - at <= FRESH else None

    def cancel(self) -> None:
        self._store.delete_meta(TRIP_KEY)

    @property
    def dt_only(self) -> bool:
        return self._store.get_meta(DT_KEY) == "1"

    def _favourites(self) -> list[dict[str, Any]]:
        return self._lists.load()["favourites"]

    def _recent(self) -> list[dict[str, Any]]:
        return [r for r in self._lists.load()["recent"] if not _own_location(r)]

    def _change(self, change: Callable[[Lists], None]) -> bool:
        try:
            self._lists.update(change)
        except ListsError as e:
            log.warning("Trip: favourites or recent places not saved (%s)", e)
            return False
        return True

    def _remember(self, spots: Sequence[dict[str, Any] | None]) -> None:
        places = [s for s in spots if s and "place" in s and not _own_location(s)]

        def change(lists: Lists) -> None:
            favourite_ids = {f["place"]["id"] for f in lists["favourites"]}
            recent = [r for r in lists["recent"] if not _own_location(r)]
            favourite_ids |= {s["place"]["id"] for own in OWN for s in lists[own]}
            for spot in places:
                if spot["place"]["id"] in favourite_ids:
                    continue
                recent = [r for r in recent if r["place"]["id"] != spot["place"]["id"]]
                recent.insert(0, {"label": spot["label"], "place": spot["place"]})
            lists["recent"] = recent[:MAX_RECENT]

        if places:
            self._change(change)

    # -- labels and places ----------------------------------------------------------------

    @staticmethod
    def _label(spot: dict[str, Any]) -> str:
        return str(spot.get("label") or "?")

    def _near(self, draft: dict[str, Any]) -> Place | None:
        """Where to rank search results from: the trip's other end, else the newest place."""
        for spot in (draft.get("origin"), draft.get("dest")):
            if isinstance(spot, dict) and "place" in spot:
                return _place(spot["place"])
        recent = self._recent() or self._favourites()
        return _place(recent[0]["place"]) if recent else None

    @staticmethod
    def _spot(place: Place, label: str | None = None) -> dict[str, Any]:
        return {"place": _place_json(place), "label": label or f"{_icon(place)} {place.name}"}

    def _own(self, kind: str) -> dict[str, Any] | None:
        """🏠 or 💼 as an answer, named in the person's language."""
        spots = self._lists.load()[kind]
        label = f"{OWN[kind]} {self._t(kind)}"
        return {"label": label, "place": spots[0]["place"]} if spots else None

    # -- entry points ----------------------------------------------------------------------

    def search(
        self, message_id: int | None, origin: dict[str, Any], dest: dict[str, Any], when: datetime
    ) -> None:
        """Connections between two places right away."""
        at = when.isoformat() if when > self._now() else None
        self._results(message_id, {"origin": origin, "dest": dest, "mode": "dep", "when": at})

    def go(self, message_id: int | None, kind: str) -> None:
        """A trip 🏠 or 💼; asks for that place first if it isn't set."""
        dest = self._own(kind)
        if dest is None:
            self._ask_own(message_id, kind)
            return
        draft = {"step": "origin", "mode": "dep", "when": None, "dest": dest}
        self._ask(message_id, draft)
        if self._ask_location is not None:
            self._ask_location()

    def start(self, message_id: int | None, query: str = "") -> None:
        """A new trip: where to? (``query``: search for it right away)."""
        draft: dict[str, Any] = {"step": "dest", "mode": "dep", "when": None}
        self._save(draft)
        if query:
            self._search(message_id, draft, query)
        else:
            self._ask(message_id, draft)

    def on_text(self, text: str) -> None:
        """Typed text: an answer to the trip being planned, else a new destination."""
        if find_link(text) is not None:
            self.on_link(text)
            return
        draft = self._fresh()
        step = draft.get("step") if draft else None
        known = (*QUESTIONS, *CHOICES, "name", "time", "shown")
        if draft is None or step not in known:
            self.start(None, text)
        elif step in (*QUESTIONS, *CHOICES):
            draft["step"] = draft.get("target", step) if step in CHOICES else step
            self._search(None, draft, text)
        elif step == "name":
            self._rename(draft, text)
        else:
            when = parse_when(text, self._now())
            if when is not None:
                draft["when"], draft["mode"] = when[0].isoformat(), when[1]
                self._results(None, draft)
            elif step == "time":
                help_text = f"{self._t('bad_time')}\n\n{self._t('time_help')}"
                self._show(None, help_text, self._time_keyboard())
            else:
                self.start(None, text)  # a new destination

    def on_place(self, spot: dict[str, Any]) -> None:
        """A result of the live search: the answer to the current question, else where to."""
        draft = self._fresh()
        step = draft.get("step") if draft else None
        if draft is not None and step in CHOICES:
            draft["step"] = draft.get("target", "dest")
            draft.pop("query", None)
        elif draft is None or step not in QUESTIONS:
            draft = {"step": "dest", "mode": "dep", "when": None}
        self._set(None, draft, spot)

    def live_context(self) -> Context:
        draft = self._fresh()
        if draft is None or draft.get("step") not in (*QUESTIONS, *CHOICES):
            draft = {}
        own = [(OWN[kind], spot) for kind in OWN if (spot := self._own(kind))]
        saved = [
            *own,
            *(("⭐", spot) for spot in self._favourites()),
            *(("🕘", spot) for spot in self._recent()),
        ]
        ends = [e["place"]["id"] for e in (draft.get("origin"), draft.get("dest")) if e]
        origin = draft.get("origin")
        return Context(
            saved=[(icon, spot) for icon, spot in saved if spot["place"]["id"] not in ends],
            near=self._near(draft),
            start=_place(origin["place"]) if origin else None,
        )

    def on_link(self, text: str) -> None:
        url = find_link(text)
        if url is None:
            return
        draft = self._fresh()
        if draft is None or draft.get("step") not in QUESTIONS:
            draft = {"step": "dest", "mode": "dep", "when": None}
            self._save(draft)
        shown = self._show(None, self._t("reading_link"), None)
        try:
            target = resolve(url, self._links or _no_short_links)
        except LinkError as e:
            self._show(shown, self._t("bad_link", e=e), [[self._new, self._menu]])
            return
        if target.has_point:
            assert target.lat is not None  # noqa: S101 (has_point)
            assert target.lon is not None  # noqa: S101
            name = target.name or self._t("pin")
            self._set(
                shown, draft, self._spot(Place.at(target.lat, target.lon, name), f"📍 {name}")
            )
        else:
            self._search(shown, draft, target.name)

    def on_location(self, lat: float, lon: float, name: str = "") -> None:
        """A shared location: the answer to the current question, or ask from/to."""
        name = name or self._t("your_location")
        spot = self._spot(Place.at(lat, lon, name), f"📍 {name}")
        draft = self._fresh()
        if draft is not None and draft.get("step") in QUESTIONS:
            self._set(None, draft, spot)
            return
        if draft is not None and draft.get("step") == "closest" and self._pois is not None:
            draft["origin"] = spot
            query = str(draft.pop("query", ""))
            found = [h.place for h in self._pois.closest(query, _place(spot["place"]))]
            self._choose(None, draft, "dest", found, query)
            return
        draft = {"step": "where", "mode": "dep", "when": None, "pending": spot}
        self._save(draft)
        rows: Keyboard = [
            [(self._t("from_here"), "tp:lh:o"), (self._t("to_here"), "tp:lh:d")],
            [(self._t("departures_here"), f"dp:at:{lat:.5f}:{lon:.5f}")],
            [self._menu],
        ]
        self._show(None, self._t("got_location"), rows)

    # -- buttons -------------------------------------------------------------------------

    def handle(self, parts: list[str], message_id: int | None) -> None:
        if parts[:1] == ["fv"] or (parts[:1] == ["fd"] and parts[1:2] and parts[1].isdigit()):
            if parts[0] == "fv":  # also from the menu, without a trip
                self._edit_favourites(message_id)
            else:
                self._delete_favourite(message_id, int(parts[1]))
            return
        if parts[:1] in (["go"], ["hs"], ["hd"]) and parts[1:2] and parts[1] in OWN:
            {"go": self.go, "hs": self._ask_own, "hd": self._delete_own}[parts[0]](
                message_id, parts[1]
            )
            return
        draft = self._draft() if parts else None
        if draft is None:
            self.start(message_id)
            return
        action, arg = parts[0], parts[1] if len(parts) > 1 else ""
        simple: dict[str, Callable[[], None]] = {
            "b": lambda: self._ask(message_id, draft),
            "loc": lambda: self._location(message_id, draft),
            "time": lambda: self._time(message_id, draft),
            "u": lambda: self._results(message_id, draft),
            "sw": lambda: self._swap(message_id, draft),
            "sv": lambda: self._favourite(message_id, draft),
            "dt": lambda: self._toggle_dt(message_id, draft),
            "i": lambda: self._notices(message_id, draft),
            "cl": lambda: self._closest(message_id, draft),
        }
        if action in simple:
            simple[action]()
        elif action in ("f", "r", "c", "lh", "h"):
            self._pick(message_id, draft, action, arg)
        elif action == "w" and arg.isdigit():
            when = self._now() + timedelta(minutes=int(arg))
            draft["when"], draft["mode"] = (when.isoformat() if int(arg) else None), "dep"
            self._results(message_id, draft)
        elif action == "x":
            self._shift(message_id, draft, later=arg == "l")
        elif action == "m" and arg.isdigit():
            self._map(message_id, draft, int(arg))
        elif action in ("n", "g", "e"):
            self._with_journey(message_id, draft, action, arg)
        else:
            self.start(message_id)

    def _pick(self, message_id: int | None, draft: dict[str, Any], action: str, arg: str) -> None:
        spot: dict[str, Any] | None = None
        if action in ("f", "r", "c") and arg.isdigit():
            choices: list[dict[str, Any]] = [{"place": c} for c in draft.get("choices", [])]
            items = {"f": self._favourites(), "r": self._recent(), "c": choices}[action]
            index = int(arg)
            if 0 <= index < len(items):
                item = items[index]
                spot = (
                    self._spot(_place(item["place"]))
                    if action == "c"
                    else {"place": item["place"], "label": item["label"]}
                )
            if action == "c":
                draft["step"] = draft.get("target", "dest")
        elif action == "h" and arg in OWN:
            spot = self._own(arg)
        elif action == "lh" and isinstance(draft.get("pending"), dict):
            draft["step"] = "origin" if arg == "o" else "dest"
            spot = draft.pop("pending")
        if spot is None:
            self._show(message_id, self._t("gone"), [[self._new, self._menu]])
            return
        self._set(message_id, draft, spot)

    # -- steps ---------------------------------------------------------------------------

    def _set(self, message_id: int | None, draft: dict[str, Any], spot: dict[str, Any]) -> None:
        """The answer to the current question; then the next question or the results."""
        if draft.get("step") in OWN:
            self._save_own(message_id, str(draft["step"]), spot)
            return
        end = "origin" if draft.get("step") == "origin" else "dest"
        draft[end] = spot
        draft.pop("choices", None)
        if draft.get("dest") is None:
            draft["step"] = "dest"
            self._ask(message_id, draft)
        elif draft.get("origin") is None:
            draft["step"] = "origin"
            self._ask(message_id, draft)
        else:
            self._results(message_id, draft)

    def _ask(self, message_id: int | None, draft: dict[str, Any]) -> None:
        step = "origin" if draft.get("step") == "origin" else "dest"
        draft["step"] = step
        self._save(draft)
        other = draft.get("dest" if step == "origin" else "origin")
        if step == "dest":
            lines = [self._t("where_to")]
            if other:
                lines.append(self._t("from_x", x=self._label(other)))
        else:
            first = self._t("to_x", x=self._label(other)) if other else self._t("trip")
            lines = [first, "", self._t("where_from")]
        lines += ["", self._t("search_help")]
        favourites = [
            (f"⭐ {spot_label(f)}", f"tp:f:{i}") for i, f in enumerate(self._favourites())
        ]
        taken = (other or {}).get("place", {}).get("id")
        own = [
            (spot["label"], f"tp:h:{kind}")
            for kind in OWN
            if (spot := self._own(kind)) and spot["place"]["id"] != taken
        ]
        rows: Keyboard = self._live_row()
        rows += [own] if own else []
        rows += [favourites[i : i + 2] for i in range(0, len(favourites), 2)]
        rows += [[(f"🕘 {spot_label(r)}", f"tp:r:{i}")] for i, r in enumerate(self._recent())]
        last = [(self._t("my_location"), "tp:loc")]
        if favourites or own:
            last.append((self._t("edit_favourites"), "tp:fv"))
        rows += [last, [self._menu]]
        self._show(message_id, "\n".join(lines), rows)

    def _location(self, message_id: int | None, draft: dict[str, Any]) -> None:
        self._save(draft)
        if self._ask_location is not None:
            self._ask_location()
        else:
            self._show(message_id, self._t("location_help"), [[self._back, self._menu]])

    def _search(self, message_id: int | None, draft: dict[str, Any], query: str) -> None:
        query = " ".join(query.split())[:100]
        target = draft["step"] if draft.get("step") in QUESTIONS else "dest"
        shown = self._show(message_id, self._t("searching"), None)
        try:
            found = find_places(self._transit, self._pois, query, self._near(draft))
        except TransitError as e:
            log.warning("Trip: search failed: %s", e)
            self._count(FAILED)
            self._show(shown, self._t("search_failed", e=e), [[self._back, self._menu]])
            return
        self._choose(shown, draft, target, found, query)

    def _choose(
        self,
        message_id: int | None,
        draft: dict[str, Any],
        target: str,
        found: list[Place],
        query: str,
    ) -> None:
        """Takes the only match, or asks which one; for shops with several branches also offers
        the closest ones to the person."""
        draft.pop("query", None)
        origin = _place(draft["origin"]["place"]) if draft.get("origin") else None
        closest = (
            target == "dest"
            and origin is None
            and self._pois is not None
            and self._pois.knows(query)
        )
        if not found and not closest:
            draft["step"] = target
            self._save(draft)
            text = self._t("nothing_found", q=shorten(query))
            self._show(message_id, text, [[self._back, self._menu]])
            return
        if len(found) == 1 and not closest:
            draft["step"] = target
            self._set(message_id, draft, self._spot(found[0]))
            return
        draft.update(step="choose", target=target, choices=[_place_json(p) for p in found])
        rows: Keyboard = []
        if closest:
            draft["query"] = query
            rows.append([(self._t("closest"), "tp:cl")])
        self._save(draft)
        for i, p in enumerate(found):
            label = place_name(p.name)
            if origin is not None and p.kind == "poi":  # how far from the start
                label = f"{place_name(p.name, FAR_LABEL)} · {distance(self.lang, p.km_to(origin))}"
            rows.append([(f"{_icon(p)} {label}", f"tp:c:{i}")])
        rows.append([self._back, self._menu])
        which = {"origin": "which_from", "dest": "which_to"}.get(target, "which_own")
        text = self._t(which)
        if any(is_ours(p) for p in found):
            text += f"\n\n{OSM}"
        self._show(message_id, text, rows)

    def _closest(self, message_id: int | None, draft: dict[str, Any]) -> None:
        """Asks for the location, to find the closest of what was searched."""
        if not draft.get("query"):
            self._show(message_id, self._t("gone"), [[self._new, self._menu]])
            return
        draft.update(step="closest", target="dest")
        self._location(message_id, draft)

    def _time(self, message_id: int | None, draft: dict[str, Any]) -> None:
        draft["step"] = "time"
        self._save(draft)
        self._show(
            message_id, f"{self._t('when')}\n\n{self._t('time_help')}", self._time_keyboard()
        )

    def _time_keyboard(self) -> Keyboard:
        quick = [
            (self._t("plus_min", m=m) if m < 60 else self._t("plus_hour"), f"tp:w:{m}")
            for m in QUICK_MINUTES
        ]
        return [[(self._t("now"), "tp:w:0"), *quick], [(self._t("back"), "tp:u"), self._menu]]

    def _swap(self, message_id: int | None, draft: dict[str, Any]) -> None:
        draft["origin"], draft["dest"] = draft.get("dest"), draft.get("origin")
        draft["when"], draft["mode"] = None, "dep"
        if draft.get("origin") and draft.get("dest"):
            self._results(message_id, draft)
        else:
            self._ask(message_id, draft)

    def _toggle_dt(self, message_id: int | None, draft: dict[str, Any]) -> None:
        if self.dt_only:
            self._store.delete_meta(DT_KEY)
        else:
            self._store.set_meta(DT_KEY, "1")
        self._results(message_id, draft)

    def _shift(self, message_id: int | None, draft: dict[str, Any], *, later: bool) -> None:
        """⏩ the ones after the last shown, ⏪ the ones arriving before the first shown
        (with none shown: an hour later, or the ones arriving by the time asked)."""
        shown = draft.get("shown") or []
        asked = datetime.fromisoformat(draft["when"]) if draft.get("when") else self._now()
        if later:
            last = datetime.fromisoformat(shown[-1][0]) if shown else asked + timedelta(hours=1)
            draft["when"], draft["mode"] = (last + timedelta(minutes=1)).isoformat(), "dep"
        else:
            first = datetime.fromisoformat(shown[0][1]) if shown else asked + timedelta(minutes=1)
            draft["when"], draft["mode"] = (first - timedelta(minutes=1)).isoformat(), "arr"
        self._results(message_id, draft)

    # -- results -------------------------------------------------------------------------

    def _results(self, message_id: int | None, draft: dict[str, Any]) -> None:
        origin, dest = draft.get("origin"), draft.get("dest")
        if not origin or not dest or "place" not in origin or "place" not in dest:
            self._ask(message_id, draft)
            return
        draft["step"] = "shown"
        for key in ("maps", "journeys", "notices"):
            draft.pop(key, None)
        now = self._now()
        when = datetime.fromisoformat(draft["when"]) if draft.get("when") else now
        arrive = draft.get("mode") == "arr"
        dt_only = self.dt_only
        keyboard = self._results_keyboard(draft, dt_only=dt_only)
        start, goal = _place(origin["place"]), _place(dest["place"])
        far = self._transit.takes_long(start, goal)
        shown = self._show(message_id, self._t("looking_up_far" if far else "looking_up"), None)
        try:
            if start.efa_id == goal.efa_id:
                self._save(draft)
                self._show(shown, self._t("same_place"), keyboard)
                return
            if arrive:
                found = self._transit.journeys(start, goal, when, dt_only=dt_only)[:SHOWN]
                journeys = sorted(found, key=lambda j: j.departure)
            else:
                journeys = self._transit.departures(start, goal, when, dt_only=dt_only)[:SHOWN]
        except TransitError as e:
            log.warning("Trip: connections failed: %s", e)
            self._count(FAILED)
            self._save(draft)
            self._show(shown, self._t("load_failed", e=e), keyboard)
            return
        draft["shown"] = [[j.departure.isoformat(), j.arrival.isoformat()] for j in journeys]
        draft["text"] = self._results_text(draft, journeys, when, now, dt_only=dt_only)
        draft["journeys"] = [journey_json(j) for j in journeys]
        draft["notices"] = _all_notices(journeys)
        if self._maps is not None:
            theme = DARK if self._store.get_meta(MAP_KEY) == "dark" else LIGHT
            draft["maps"] = [route_request(j, theme) for j in journeys]
        self._save(draft)
        self._count(SEARCHES)
        self._remember([origin, dest])
        self._show_results(shown, draft, 0)

    def _show_results(self, message_id: int | None, draft: dict[str, Any], index: int) -> None:
        """The connections, with the map of connection ``index`` above them."""
        requests: list[str | None] = draft.get("maps") or []
        keyboard = self._results_keyboard(draft, dt_only=self.dt_only)
        maps = [
            (f"🗺 {NUMBERS[i]}", f"tp:m:{i}")
            for i, request in enumerate(requests)
            if request is not None
        ]
        request = requests[index] if index < len(requests) else None
        picture = None
        if request is not None and self._maps is not None:
            try:
                caption = self._t("map", n=NUMBERS[index])
                picture = Picture(self._maps.draw(request), caption)
            except MapError as e:
                log.warning("Trip: no map: %s", e)
        if self.alerts is not None:
            maps += [(f"🔔 {NUMBERS[i]}", f"tp:n:{i}") for i in range(len(draft["journeys"]))]
        self._show(message_id, draft["text"], [maps, *keyboard] if maps else keyboard, picture)

    def _map(self, message_id: int | None, draft: dict[str, Any], index: int) -> None:
        if index < len(draft.get("journeys") or []) and "text" in draft:
            draft["step"] = "shown"
            self._save(draft)
            self._show_results(message_id, draft, index)
        else:
            self._results(message_id, draft)

    # -- one connection: 🔔 📆 📤, and the notices ⚠️ ------------------------------------------

    def _with_journey(
        self, message_id: int | None, draft: dict[str, Any], action: str, arg: str
    ) -> None:
        """Does it for connection ``arg``; asks which one if that's open."""
        journeys = [journey_from_json(j) for j in draft.get("journeys") or []]
        if not arg and len(journeys) == 1:
            arg = "0"
        if not journeys or (arg and not (arg.isdigit() and int(arg) < len(journeys))):
            self._results(message_id, draft)
            return
        if not arg:
            rows: Keyboard = [
                [
                    (
                        f"{NUMBERS[i]} {hm(j.departure)} → {hm(j.arrival)}",
                        f"tp:{action}:{i}",
                    )
                ]
                for i, j in enumerate(journeys)
            ]
            rows.append([(self._t("back"), "tp:m:0"), self._menu])
            self._show(message_id, self._t("which_regular" if action == "g" else "which"), rows)
            return
        journey = journeys[int(arg)]
        if action == "e":
            self._share(message_id, draft, journey)
        elif self.alerts is not None:
            do = self.alerts.follow if action == "n" else self.alerts.add_regular
            do(message_id, draft["origin"], draft["dest"], journey, dt_only=self.dt_only)

    def _share(self, message_id: int | None, draft: dict[str, Any], journey: Journey) -> None:
        """A message without buttons, to forward. It starts at the first stop, so it doesn't
        give away an address or the person's location."""
        if self._beside is None or not journey.rides:
            self._map(message_id, draft, 0)
            return
        rows: Keyboard = [[(self._t("back"), "tp:m:0"), self._menu]]
        self._show(message_id, self._t("share_how"), rows)
        rides = journey.rides
        first = next(i for i, leg in enumerate(journey.legs) if leg.ride)
        last = max(i for i, leg in enumerate(journey.legs) if leg.ride)
        public = Journey(journey.legs[first : last + 1], journey.interchanges)
        day = fmt_day(self.lang, public.departure.astimezone(BERLIN).date())
        lines = [f"🚆 {rides[0].origin} → {rides[-1].destination}", day, ""]
        lines += journey_lines(self.lang, public, number=0, last_walk=rides[-1].destination)
        self._beside("\n".join(lines))
        self._count(SHARES)

    def _notices(self, message_id: int | None, draft: dict[str, Any]) -> None:
        lines = [self._t("notices_title")]
        for notice in draft.get("notices") or []:
            lines += ["", f"⚠️ {notice['lines']}: {notice['title']}"]
            if notice["text"] and notice["text"] != notice["title"]:
                lines.append(notice["text"])
            if notice["url"]:
                lines.append(notice["url"])
        rows: Keyboard = [[(self._t("back"), "tp:m:0"), self._menu]]
        self._show(message_id, "\n".join(lines), rows)

    def _results_text(
        self,
        draft: dict[str, Any],
        journeys: Sequence[Journey],
        when: datetime,
        now: datetime,
        *,
        dt_only: bool,
    ) -> str:
        dest_label = self._label(draft["dest"])
        lines = [f"🚆 {self._label(draft['origin'])} → {dest_label}"]
        day = when.astimezone(BERLIN).date()
        on = "" if day == now.astimezone(BERLIN).date() else f"{fmt_day(self.lang, day)} "
        if draft.get("mode") == "arr":
            lines.append(self._t("arrive_by", on=on, t=hm(when)))
        elif draft.get("when"):
            lines.append(self._t("leave_from", on=on, t=hm(when)))
        else:
            lines.append(self._t("leave_now"))
        if dt_only:
            lines.append(self._t("dt_line"))
        if not journeys:
            lines += ["", self._t("no_connections")]
        for number, journey in enumerate(journeys, 1):
            suffix = ""
            departs = journey.departure.astimezone(BERLIN).date()
            if now <= journey.departure <= now + LEAVE_IN_UNTIL:
                suffix = self._t("leave_in", x=duration(self.lang, journey.departure - now))
            elif departs != now.astimezone(BERLIN).date():
                suffix = f" · {fmt_day(self.lang, departs)}"
            lines += [
                "",
                *journey_lines(
                    self.lang, journey, number=number, last_walk=dest_label, suffix=suffix
                ),
            ]
        return "\n".join(lines)

    def _results_keyboard(self, draft: dict[str, Any], *, dt_only: bool) -> Keyboard:
        rows: Keyboard = [
            [(self._t("earlier"), "tp:x:e"), (self._t("later"), "tp:x:l")],
            [(self._t("time"), "tp:time"), (self._t("way_back"), "tp:sw")],
        ]
        dest = draft.get("dest") or {}
        favourite_ids = {f["place"]["id"] for f in self._favourites()}
        third = [(self._t("update"), "tp:u")]
        if "place" in dest and dest["place"]["id"] not in favourite_ids:
            third.insert(0, (self._t("save"), "tp:sv"))
        extra = []
        if draft.get("journeys"):
            if self.alerts is not None:
                extra.append((self._t("regular"), "tp:g"))
            if self._beside is not None:
                extra.append((self._t("share"), "tp:e"))
            if draft.get("notices"):
                extra.append((self._t("notices", n=len(draft["notices"])), "tp:i"))
        rows += [
            third,
            *([extra] if extra else []),
            [(self._t("dt_on" if dt_only else "dt_off"), "tp:dt")],
            [self._new, self._menu],
        ]
        return rows

    # -- favourites ------------------------------------------------------------------------

    def _favourite(self, message_id: int | None, draft: dict[str, Any]) -> None:
        dest = draft.get("dest") or {}
        if "place" not in dest:
            self._results(message_id, draft)
            return
        if len(self._favourites()) >= MAX_FAVOURITES:
            text = self._t("too_many", n=MAX_FAVOURITES)
            keyboard = [[(self._t("edit_favourites"), "tp:fv"), (self._t("back"), "tp:u")]]
            self._show(message_id, text, keyboard)
            return
        label = str(dest["label"]).lstrip(ICONS + " ").strip() or self._t("favourite")
        place_id = dest["place"]["id"]

        def change(lists: Lists) -> None:
            if place_id not in {f["place"]["id"] for f in lists["favourites"]}:
                lists["favourites"].append({"label": label, "place": dest["place"]})
            lists["recent"] = [r for r in lists["recent"] if r["place"]["id"] != place_id]

        if not self._change(change):
            keyboard = [[(self._t("back"), "tp:u"), self._menu]]
            self._show(message_id, self._t("save_failed"), keyboard)
            return
        draft.update(step="name", fav=place_id)
        self._save(draft)
        keyboard = [[(self._t("keep_it"), "tp:u"), self._menu]]
        self._show(message_id, self._t("saved_as", label=label), keyboard)

    def _rename(self, draft: dict[str, Any], text: str) -> None:
        place_id, name = draft.get("fav"), shorten(" ".join(text.split()))

        def change(lists: Lists) -> None:
            for favourite in lists["favourites"]:
                if favourite["place"]["id"] == place_id:
                    favourite["label"] = name

        is_dest = (draft.get("dest") or {}).get("place", {}).get("id") == place_id
        if name and self._change(change) and is_dest:
            draft["dest"]["label"] = name
        self._results(None, draft)

    def _ask_own(self, message_id: int | None, kind: str) -> None:
        """Where 🏠 or 💼 is."""
        self._save({"step": kind, "mode": "dep", "when": None})
        spot = self._own(kind)
        name = f"{OWN[kind]} {self._t(kind)}"
        lines = [f"{name}: {spot['place']['name']}" if spot else name, "", self._t("own_ask")]
        rows: Keyboard = [*self._live_row(), [(self._t("my_location"), "tp:loc")]]
        if spot:
            rows.append([(self._t("own_delete"), f"tp:hd:{kind}")])
        rows.append([(self._t("back"), "tp:fv"), self._menu])
        self._show(message_id, "\n".join(lines), rows)

    def _save_own(self, message_id: int | None, kind: str, spot: dict[str, Any]) -> None:
        def change(lists: Lists) -> None:
            lists[kind] = [{"label": kind, "place": spot["place"]}]
            place_id = spot["place"]["id"]
            lists["recent"] = [r for r in lists["recent"] if r["place"]["id"] != place_id]

        self.cancel()
        name = f"{OWN[kind]} {self._t(kind)}"
        if not self._change(change):
            self._show(message_id, self._t("save_failed"), [[self._menu]])
            return
        rows: Keyboard = [[(self._t(f"go_{kind}"), f"tp:go:{kind}"), self._menu]]
        self._show(message_id, self._t("own_saved", x=name, p=spot["place"]["name"]), rows)

    def _delete_own(self, message_id: int | None, kind: str) -> None:
        def change(lists: Lists) -> None:
            lists[kind] = []

        self._change(change)
        self._edit_favourites(message_id)

    def _edit_favourites(self, message_id: int | None) -> None:
        self.cancel()  # an address typed now isn't for an open 🏠 question
        favourites = self._favourites()
        rows: Keyboard = [[(f"✏️ {OWN[k]} {self._t(k)}", f"tp:hs:{k}") for k in OWN]]
        rows += [[(f"🗑 {spot_label(f)}", f"tp:fd:{i}")] for i, f in enumerate(favourites)]
        rows.append([self._back, self._menu])
        text = self._t("favourites_edit") if favourites else self._t("no_favourites")
        self._show(message_id, text, rows)

    def _delete_favourite(self, message_id: int | None, index: int) -> None:
        favourites = self._favourites()
        if 0 <= index < len(favourites):
            place_id = favourites[index]["place"]["id"]

            def change(lists: Lists) -> None:
                lists["favourites"] = [
                    f for f in lists["favourites"] if f["place"]["id"] != place_id
                ]

            self._change(change)
        self._edit_favourites(message_id)


def _all_notices(journeys: Sequence[Journey]) -> list[dict[str, str]]:
    """What's said about the rides, each notice once with the lines it's about."""
    found: dict[str, dict[str, str]] = {}
    for ride in (ride for journey in journeys for ride in journey.rides):
        for notice in ride.notices:
            entry = found.setdefault(
                notice.title,
                {"title": notice.title, "text": notice.text, "url": notice.url, "lines": ""},
            )
            lines = entry["lines"].split(", ") if entry["lines"] else []
            if vehicle(ride) not in lines:
                entry["lines"] = ", ".join([*lines, vehicle(ride)])
    return list(found.values())[:MAX_NOTICES]


def _no_short_links(url: str) -> str | None:
    raise LinkError("short links aren't set up")
