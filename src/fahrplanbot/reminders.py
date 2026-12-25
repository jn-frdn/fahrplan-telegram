"""🔔 Reminders for one connection, and 📆 regular trips.

A reminder follows one connection: ``lead`` minutes (15, or what the person set) before
they have to leave, a message with sound says when to go and whether it's on time. From
then until the arrival, the rides still ahead are looked up by their vehicle, and a new
message comes only when

- leaving or arriving moves by ``NOTABLE`` or more, or a platform changes;
- a ride is cancelled or a change can't work anymore: then with other connections from
  where the person would be, and following ends.

A regular trip ("Mon-Fri 07:40") is looked up again on each of its days, ``lead`` minutes
before leaving. If it runs as usual, it's followed without the first message, so nothing is
written unless something changes. It also writes when it doesn't run that day or couldn't
be checked: silence has to mean "on time".

Both are rows in the store's ``jobs``: ``trip`` (deleted on arrival) and ``regular``.
``Runner`` works through the due ones in the background; ``Reminders`` is the screens.
A job is saved only if nobody changed it meanwhile (its version), and a message is sent only
if the job is still there. Never log places, times or lines.

Callback data:
    rm              overview                rm:s:<id>     stop following
    rm:o:<id>       search other connections
    rg:<id>         a regular trip          rg:<id>:d:<n> weekday n on/off
    rg:<id>:p       pause / resume          rg:<id>:x     delete
"""

import logging
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

from fahrplanbot.follow import Problem, arrive_time, find_problem, leave_time, updated
from fahrplanbot.journey import duration, hm, journey_lines, platform_name, vehicle
from fahrplanbot.labels import spot_label
from fahrplanbot.stats import ALERTS, FAILED, REGULARS, REMINDERS, Count, ignore
from fahrplanbot.store import Job, Store
from fahrplanbot.telegram import Keyboard, TelegramError
from fahrplanbot.texts import WEEKDAYS, Lang, fmt_day, tr
from fahrplanbot.transit import (
    BERLIN,
    Journey,
    Leg,
    Place,
    TransitError,
    journey_from_json,
    journey_json,
    place_from_json,
    place_json,
)

log = logging.getLogger(__name__)

TRIP = "trip"
REGULAR = "regular"
LEAD_KEY = "lead"
LEAD = 15  # minutes before leaving by default, each person can change it
LEADS = (5, 10, 15, 20, 30, 45, 60)
NOTABLE = timedelta(minutes=5)
MAX_TRIPS = 3
DEST_LABEL = 20  # characters on a button that also says when
MAX_REGULAR = 5
ALTERNATIVES = 2
SHIFTED = timedelta(minutes=10)  # the usual ride today leaves up to this much off
DONE_AFTER = timedelta(minutes=2)  # after the arrival
TICK_SECONDS = 5.0
BEFORE_LEAVING = timedelta(minutes=1)  # between two looks
ON_THE_WAY = timedelta(minutes=2)
RETRY = timedelta(minutes=2)
CLAIM = timedelta(minutes=4)  # nobody else looks at a job this long: a lookup can take 90 s
WORKERS = 4

Spot = dict[str, Any]  # {"label": …, "place": {…}}, as in trip_planner.py


class Transit(Protocol):
    def ride(self, leg: Leg) -> Leg: ...
    def departures(
        self, origin: Place, destination: Place, leave_at: datetime, *, dt_only: bool = False
    ) -> list[Journey]: ...


class Send(Protocol):
    """Sends an alert with sound, which stays until the next one or the trip's end."""

    def __call__(
        self, user: int, text: str, keyboard: Keyboard, replaces: int | None, /
    ) -> int: ...


class Meta(Protocol):
    def get_meta(self, user_id: int, key: str) -> str | None: ...


def lead_of(store: Meta, user: int) -> timedelta:
    raw = store.get_meta(user, LEAD_KEY) or ""
    return timedelta(minutes=int(raw) if raw.isdigit() and int(raw) in LEADS else LEAD)


def title(data: dict[str, Any]) -> str:
    return f"{data['origin']['label']} → {data['dest']['label']}"


def days_text(lang: Lang, days: Sequence[int]) -> str:
    """'Mo-Fr', 'Sa, So', …"""
    names, days = WEEKDAYS[lang], sorted(days)
    if len(days) > 2 and days[-1] - days[0] == len(days) - 1:
        return f"{names[days[0]]}–{names[days[-1]]}"
    return ", ".join(names[d] for d in days) or "–"


def next_leave(data: dict[str, Any], after: datetime) -> datetime | None:
    """The next time a regular trip leaves after ``after``; None without days or paused."""
    if data.get("paused"):
        return None
    hour, minute = (int(x) for x in str(data["time"]).split(":"))
    today = after.astimezone(BERLIN).date()
    for offset in range(8):
        day: date = today + timedelta(days=offset)
        leave = datetime.combine(day, time(hour, minute), BERLIN)
        if day.weekday() in data["days"] and leave > after:
            return leave
    return None


def plan_regular(data: dict[str, Any], after: datetime, lead: timedelta) -> float | None:
    """Sets the next day (``next``) in ``data``; returns when to look at it."""
    leave = next_leave(data, after)
    data["next"] = leave.isoformat() if leave else None
    data["failed"] = False
    return (leave - lead).timestamp() if leave else None


def trip_data(origin: Spot, dest: Spot, journey: Journey, *, dt_only: bool) -> dict[str, Any]:
    return {
        "origin": {"label": origin["label"], "place": origin["place"]},
        "dest": {"label": dest["label"], "place": dest["place"]},
        "dt": dt_only,
        "journey": journey_json(journey),
        "told": False,  # the first message is sent
        "message": None,  # the alert in the chat
        "alt": None,  # after a problem: where and when to search from
    }


def _first_ride(journey: Journey) -> str:
    return journey.rides[0].line if journey.rides else ""


class Runner:
    """Looks at the due jobs of everybody, in the background."""

    def __init__(
        self,
        transit: Callable[[int], Transit],  # a person's (versions.py)
        store: Store,
        send: Send,
        release: Callable[[int, int], None],
        *,
        lang: Callable[[int], Lang],
        allowed: Callable[[int], bool],
        now: Callable[[], datetime],
        count: Count = ignore,
        ride: Callable[[Leg], Leg],
        refresh: Callable[[Journey], Journey] | None = None,
    ) -> None:
        self._count = count
        self._transit = transit
        self._ride = ride  # for connections the old client found, whatever the person has now
        self._refresh = refresh  # for connections the service found; None: no service
        self._store = store
        self._send = send
        self._release = release  # an alert whose trip is over: goes with the next screen
        self._lang = lang
        self._allowed = allowed
        self._now = now

    def run(self, stop: threading.Event) -> None:
        with ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="reminder") as pool:
            while not stop.wait(TICK_SECONDS):
                try:
                    for job in self.claim():
                        pool.submit(self.work, job)
                except Exception:
                    log.exception("Reminders: couldn't look for due ones")

    def tick(self) -> None:
        """One round without threads (tests)."""
        for job in self.claim():
            self.work(job)

    def claim(self) -> list[Job]:
        now = self._now()
        later = (now + CLAIM).timestamp()
        claimed = (
            self._store.save_job(j, j.data, later) for j in self._store.due_jobs(now.timestamp())
        )
        return [job for job in claimed if job is not None]

    def work(self, job: Job) -> None:
        try:
            if not self._allowed(job.user):
                self._store.delete_jobs(job.user)
            elif job.kind == REGULAR:
                self._regular(job)
            else:
                self._trip(job)
        except TelegramError as e:
            if "Forbidden" in str(e):  # they blocked the bot
                self._store.delete_jobs(job.user)
                log.info("Reminders: someone blocked the bot, theirs are deleted")
            else:
                log.warning("Reminders: a message couldn't be sent: %s", e)
                self._store.save_job(job, job.data, (self._now() + RETRY).timestamp())
        except Exception:
            log.exception("Reminders: a job failed")

    def _still_there(self, job: Job) -> bool:
        now = self._store.job(job.user, job.id)
        return now is not None and now.version == job.version

    def _alert(self, job: Job, data: dict[str, Any], text: str, keyboard: Keyboard) -> bool:
        """Sends the job's next message (it replaces the previous one), unless it was stopped."""
        if not self._still_there(job):
            return False
        menu = [(tr(self._lang(job.user), "menu"), "menu")]
        data["message"] = self._send(job.user, text, [*keyboard, menu], data.get("message"))
        self._count(ALERTS)
        return True

    # -- one connection ----------------------------------------------------------------------

    def _trip(self, job: Job) -> None:
        now, data = self._now(), dict(job.data)
        lang, lead = self._lang(job.user), lead_of(self._store, job.user)
        journey = journey_from_json(data["journey"])
        if now > arrive_time(journey) + DONE_AFTER:
            if data["message"] is not None:
                self._release(job.user, data["message"])
            self._store.delete_job(job)
            return
        end = (arrive_time(journey) + DONE_AFTER + timedelta(seconds=1)).timestamp()
        if data["alt"] is not None:  # broken: kept only for its "other connections" button
            self._store.save_job(job, data, end)
            return
        start = journey.departure - lead  # as planned: a delay can shrink again
        if not data["told"] and now < start:
            self._store.save_job(job, data, start.timestamp())
            return
        before = journey
        journey, live = self._look(journey, now)
        data["journey"] = journey_json(journey)
        problem = find_problem(lang, journey, now)
        if problem is not None:
            self._broken(job, data, problem, now, end)
            return
        if not data["told"]:
            text = self._reminder(lang, data, journey, now, live=live)
        else:
            text = self._changes(lang, data, before, journey, now)
        if text:
            stop = [(tr(lang, "stop_reminder"), f"rm:s:{job.id}")]
            if not self._alert(job, data, text, [stop]):
                return
            data["told"] = True
            data["leave"] = leave_time(journey).isoformat()
            data["arrive"] = arrive_time(journey).isoformat()
        pause = ON_THE_WAY if now >= leave_time(journey) else BEFORE_LEAVING
        self._store.save_job(job, data, (now + pause).timestamp())

    def _look(self, journey: Journey, now: datetime) -> tuple[Journey, bool]:
        """The connection with what's known now, and whether the first ride has live times."""
        if journey.ref:
            return self._look_up(journey)
        legs, live = list(journey.legs), False
        first = next((i for i, leg in enumerate(legs) if leg.ride), None)
        for i, leg in enumerate(legs):
            if not leg.ride or leg.arrives < now - DONE_AFTER:
                continue
            try:
                new = self._ride(leg)
            except TransitError as e:
                log.info("Reminders: a ride couldn't be looked up: %s", e)
                self._count(FAILED)
                continue
            legs[i] = updated(leg, new)
            if i == first:
                live = new.departure_estimated is not None
        return Journey(tuple(legs), journey.interchanges), live

    def _look_up(self, journey: Journey) -> tuple[Journey, bool]:
        """The same for one the service found: all of its rides at once."""
        try:
            if self._refresh is None:
                raise TransitError("the service isn't set up any more")
            new = self._refresh(journey)
        except TransitError as e:
            log.info("Reminders: a connection couldn't be looked up: %s", e)
            self._count(FAILED)
            return journey, False
        legs = tuple(updated(a, b) for a, b in zip(journey.legs, new.legs, strict=True))
        live = bool(new.rides) and new.rides[0].departure_estimated is not None
        return Journey(legs, journey.interchanges, journey.ref), live

    def _reminder(
        self, lang: Lang, data: dict[str, Any], journey: Journey, now: datetime, *, live: bool
    ) -> str:
        leave = leave_time(journey)
        if leave > now:
            head = tr(lang, "r_leave", t=hm(leave), x=duration(lang, leave - now))
        else:
            head = tr(lang, "r_leave_now")
        lines = [head, title(data), ""]
        if journey.rides:
            ride = journey.rides[0]
            if not live:
                lines.append(tr(lang, "r_no_live"))
            elif ride.delay_minutes > 0:
                late = tr(lang, "r_late", line=vehicle(ride), n=ride.delay_minutes)
                lines.append(f"{late} ({hm(ride.leaves)})")
            else:
                lines.append(tr(lang, "r_on_time", line=vehicle(ride)))
            lines.append("")
        lines += journey_lines(lang, journey, number=0, last_walk=data["dest"]["label"])
        return "\n".join([*lines, "", tr(lang, "r_following")])

    def _changes(
        self, lang: Lang, data: dict[str, Any], before: Journey, journey: Journey, now: datetime
    ) -> str:
        """What moved by ``NOTABLE`` or more since the last message, and new platforms."""
        lines = []
        leave, arrive = leave_time(journey), arrive_time(journey)
        old_leave = datetime.fromisoformat(data["leave"])
        old_arrive = datetime.fromisoformat(data["arrive"])
        if journey.rides and now < journey.rides[0].leaves and abs(leave - old_leave) >= NOTABLE:
            first = journey.rides[0]
            lines.append(
                tr(
                    lang,
                    "c_departs",
                    line=vehicle(first),
                    t=hm(first.leaves),
                    old=hm(first.departure),
                )
            )
            lines.append(tr(lang, "c_leave", t=hm(leave), old=hm(old_leave)))
        if abs(arrive - old_arrive) >= NOTABLE:
            lines.append(tr(lang, "c_arrive", t=hm(arrive), old=hm(old_arrive)))
        for old, new in zip(before.rides, journey.rides, strict=True):
            if new.platform and old.platform and new.platform != old.platform and new.leaves > now:
                lines.append(
                    tr(
                        lang,
                        "c_platform",
                        line=vehicle(new),
                        stop=new.origin,
                        x=platform_name(lang, new.platform, new.mode),
                        old=platform_name(lang, old.platform, old.mode),
                    )
                )
        return "\n".join([f"⏱ {title(data)}", "", *lines]) if lines else ""

    def _broken(
        self, job: Job, data: dict[str, Any], problem: Problem, now: datetime, end: float
    ) -> None:
        origin = data["origin"]
        if problem.origin is not None:
            origin = {"label": f"🚏 {problem.origin.name}", "place": place_json(problem.origin)}
        text = f"🚨 {title(data)}\n\n{problem.text}"
        if self._others(job, data, text, origin, problem.at):
            keep = max(end, (now + timedelta(hours=1)).timestamp())
            self._store.save_job(job, data, keep)

    def _others(
        self, job: Job, data: dict[str, Any], text: str, origin: Spot, at: datetime
    ) -> bool:
        """An alert with the next connections that work, and a button to search for more."""
        lang = self._lang(job.user)
        dest = data["dest"]
        lines = [text, ""]
        try:
            found = self._transit(job.user).departures(
                place_from_json(origin["place"]),
                place_from_json(dest["place"]),
                at,
                dt_only=data["dt"],
            )
        except TransitError as e:
            log.warning("Reminders: other connections failed: %s", e)
            self._count(FAILED)
            lines.append(tr(lang, "load_failed", e=e))
        else:
            good = [j for j in found if j.rides and find_problem(lang, j, self._now()) is None]
            lines.append(
                tr(lang, "others_from", x=origin["label"]) if good else tr(lang, "no_connections")
            )
            for number, journey in enumerate(good[:ALTERNATIVES], 1):
                lines += ["", *journey_lines(lang, journey, number=number, last_walk=dest["label"])]
        data["alt"] = {"origin": origin, "dest": dest, "when": at.isoformat()}
        search = [(tr(lang, "others"), f"rm:o:{job.id}")]
        return self._alert(job, data, "\n".join(lines), [search])

    # -- regular trips -----------------------------------------------------------------------

    def _regular(self, job: Job) -> None:
        now, data = self._now(), dict(job.data)
        lang, lead = self._lang(job.user), lead_of(self._store, job.user)
        leave = datetime.fromisoformat(data["next"]) if data.get("next") else None
        if leave is None or now >= leave:  # e.g. the bot was off: too late to help
            self._store.save_job(job, data, plan_regular(data, now, lead))
            return
        if now < leave - lead:  # the person wants to know later now
            self._store.save_job(job, data, (leave - lead).timestamp())
            return
        name = f"📆 {data['time']} {title(data)}"
        try:
            today = self._today(job.user, data, leave)
        except TransitError as e:
            log.warning("Reminders: a regular trip couldn't be looked up: %s", e)
            self._count(FAILED)
            if not data.get("failed"):
                text = f"⚠️ {name}\n\n{tr(lang, 'g_unchecked')}"
                if not self._alert(job, data, text, [[(tr(lang, "g_manage"), f"rg:{job.id}")]]):
                    return
                data["failed"] = True
            self._store.save_job(job, data, (now + RETRY).timestamp())
            return
        if today is None:
            text = f"⚠️ {name}\n\n{tr(lang, 'g_not_today')}"
            if self._others(job, data, text, data["origin"], now):
                self._store.save_job(job, data, plan_regular(data, leave, lead))
            return
        trip = trip_data(data["origin"], data["dest"], today, dt_only=data["dt"])
        if data["failed"]:  # they were told it couldn't be checked: now say how it is
            trip["message"], data["message"] = data["message"], None
        elif today.departure == leave:  # as usual: write only when something changes
            arrive = today.legs[-1].arrival.isoformat()
            trip |= {"told": True, "leave": leave.isoformat(), "arrive": arrive}
        trip["regular"] = job.id
        already = any(_same_trip(j.data, trip) for j in self._store.jobs(job.user, TRIP))
        saved = self._store.save_job(job, data, plan_regular(data, leave, lead))
        if saved is not None and not already:
            self._store.add_job(job.user, TRIP, trip, now.timestamp())

    def _today(self, user: int, data: dict[str, Any], leave: datetime) -> Journey | None:
        """The regular trip on this day: leaving at its time, else its line close to it."""
        origin, dest = (place_from_json(data[end]["place"]) for end in ("origin", "dest"))
        for start in (leave, leave - SHIFTED):
            found = [
                j
                for j in self._transit(user).departures(origin, dest, start, dt_only=data["dt"])
                if j.departure == leave
                or (_first_ride(j) == data["line"] and abs(j.departure - leave) <= SHIFTED)
            ]
            if found:
                line = data["line"]
                return min(found, key=lambda j: (abs(j.departure - leave), _first_ride(j) != line))
        return None


class Show(Protocol):
    def __call__(
        self, message_id: int | None, text: str, keyboard: Keyboard | None, /
    ) -> int | None: ...


class Reminders:
    """One person's screens."""

    def __init__(
        self,
        store: Store,
        user: int,
        show: Show,
        *,
        now: Callable[[], datetime],
        lang: Lang,
        search: Callable[[int | None, Spot, Spot, datetime], None],
        release: Callable[[int, int], None],
        count: Count = ignore,
    ) -> None:
        self._count = count
        self._store = store
        self._user = user
        self._show = show
        self._now = now
        self._lang = lang
        self._search = search
        self._release = release

    def _t(self, key: str, **values: object) -> str:
        return tr(self._lang, key, **values)

    @property
    def _menu(self) -> tuple[str, str]:
        return (self._t("menu"), "menu")

    @property
    def _overview_button(self) -> tuple[str, str]:
        return (self._t("tile_reminders"), "rm")

    @property
    def _lead(self) -> timedelta:
        return lead_of(self._store, self._user)

    def _followed(self) -> list[Job]:
        return [j for j in self._store.jobs(self._user, TRIP) if j.data["alt"] is None]

    def _end(self, job: Job) -> None:
        self._store.delete_job(job)
        if job.data["message"] is not None:
            self._release(self._user, job.data["message"])

    def _end_today(self, regular: Job) -> None:
        """Stop following today's ride of a regular trip."""
        for job in self._store.jobs(self._user, TRIP):
            if job.data.get("regular") == regular.id:
                self._end(job)

    # -- buttons -----------------------------------------------------------------------------

    def handle(self, action: str, parts: list[str], message_id: int | None) -> None:
        number = parts[0] if action == "rg" else (parts[1] if len(parts) > 1 else "")
        if not number:
            self.overview(message_id)
            return
        job = self._store.job(self._user, int(number)) if number.isdigit() else None
        if job is None:
            self._show(message_id, self._t("r_ended"), [[self._overview_button, self._menu]])
        elif action == "rg" and job.kind == REGULAR:
            self._regular(message_id, job, parts[1:])
        elif parts[0] == "o" and job.data.get("alt"):
            alt = job.data["alt"]
            at = max(self._now(), datetime.fromisoformat(alt["when"]))
            self._search(message_id, alt["origin"], alt["dest"], at)
        elif parts[0] == "s" and job.kind == TRIP:
            self._end(job)
            text = self._t("r_stopped", x=title(job.data))
            self._show(message_id, text, [[self._overview_button, self._menu]])
        else:
            self.overview(message_id)

    def overview(self, message_id: int | None) -> None:
        followed, regular = self._followed(), self._store.jobs(self._user, REGULAR)
        lines = [self._t("tile_reminders"), "", self._t("r_lead", n=self._minutes())]
        rows: Keyboard = []
        if followed:
            lines += ["", self._t("r_active")]
        for job in followed:
            leave = leave_time(journey_from_json(job.data["journey"])).astimezone(BERLIN)
            today = leave.date() == self._now().astimezone(BERLIN).date()
            when = hm(leave) if today else f"{fmt_day(self._lang, leave.date())} {hm(leave)}"
            lines.append(f"• {when} {title(job.data)}")
            dest = spot_label(job.data["dest"], DEST_LABEL)
            rows.append([(f"⏹ {when} → {dest}", f"rm:s:{job.id}")])
        if regular:
            lines += ["", self._t("g_title")]
        for job in regular:
            line = self._regular_line(job.data)
            lines.append(f"• {line} {title(job.data)}")
            dest = spot_label(job.data["dest"], DEST_LABEL)
            rows.append([(f"📆 {line} → {dest}", f"rg:{job.id}")])
        if not followed and not regular:
            lines += ["", self._t("r_none")]
        rows.append([(self._t("r_lead_button", n=self._minutes()), "st:ld"), self._menu])
        self._show(message_id, "\n".join(lines), rows)

    def _minutes(self) -> int:
        return round(self._lead.total_seconds() / 60)

    def _regular_line(self, data: dict[str, Any]) -> str:
        paused = "⏸ " if data.get("paused") else ""
        return f"{paused}{days_text(self._lang, data['days'])} {data['time']}"

    # -- following one connection ------------------------------------------------------------

    def follow(
        self, message_id: int | None, origin: Spot, dest: Spot, journey: Journey, *, dt_only: bool
    ) -> None:
        back = (self._t("back"), "tp:m:0")
        now, leave = self._now(), journey.departure
        followed = self._followed()
        own = [j for j in followed if "regular" not in j.data]
        data = trip_data(origin, dest, journey, dt_only=dt_only)
        same = next((j for j in followed if _same_trip(j.data, data)), None)
        if arrive_time(journey) <= now or not journey.rides:
            self._show(message_id, self._t("r_over"), [[back, self._menu]])
            return
        if same is None and len(own) >= MAX_TRIPS:
            text = self._t("r_too_many", n=MAX_TRIPS)
            self._show(message_id, text, [[self._overview_button, back]])
            return
        start = (leave - self._lead).astimezone(BERLIN)
        job = same or self._store.add_job(self._user, TRIP, data, max(start, now).timestamp())
        if same is None:
            self._count(REMINDERS)
        if start > now:
            on = (
                ""
                if start.date() == now.astimezone(BERLIN).date()
                else f"{fmt_day(self._lang, start.date())} "
            )
            text = self._t("r_set", on=on, t=hm(start), x=title(data), leave=hm(leave))
        else:
            text = self._t("r_set_now", x=title(data), leave=hm(leave))
        rows: Keyboard = [
            [(self._t("stop_reminder"), f"rm:s:{job.id}")],
            [back, self._menu],
        ]
        self._show(message_id, text, rows)

    def reschedule(self) -> None:
        """The person changed how long before leaving they want to know."""
        now = self._now()
        for job in self._store.jobs(self._user, TRIP):
            if not job.data["told"] and job.data["alt"] is None:
                due = journey_from_json(job.data["journey"]).departure - self._lead
                self._store.save_job(job, job.data, max(due, now).timestamp())
        for job in self._store.jobs(self._user, REGULAR):
            data = dict(job.data)
            after = now
            if data.get("next"):  # not today's again if it has been looked at already
                after = max(now, datetime.fromisoformat(data["next"]) - timedelta(minutes=1))
            self._store.save_job(job, data, plan_regular(data, after, self._lead))

    # -- regular trips -----------------------------------------------------------------------

    def add_regular(
        self, message_id: int | None, origin: Spot, dest: Spot, journey: Journey, *, dt_only: bool
    ) -> None:
        regular = self._store.jobs(self._user, REGULAR)
        leave = journey.departure.astimezone(BERLIN)
        data = trip_data(origin, dest, journey, dt_only=dt_only)
        del data["journey"], data["told"]
        weekday = leave.weekday()
        data |= {
            "time": hm(leave),
            "line": _first_ride(journey),
            "days": list(range(5)) if weekday < 5 else [weekday],
            "paused": False,
        }
        same = next((j for j in regular if _same_regular(j.data, data)), None)
        if same is None and len(regular) >= MAX_REGULAR:
            text = self._t("g_too_many", n=MAX_REGULAR)
            back = (self._t("back"), "tp:m:0")
            self._show(message_id, text, [[self._overview_button, back]])
            return
        due = plan_regular(data, self._now(), self._lead)
        job = same or self._store.add_job(self._user, REGULAR, data, due)
        if same is None:
            self._count(REGULARS)
        self._regular(message_id, job, [])

    def _regular(self, message_id: int | None, job: Job, parts: list[str]) -> None:
        data = dict(job.data)
        action = parts[0] if parts else ""
        if action == "x":
            self._end_today(job)
            self._end(job)
            self.overview(message_id)
            return
        if action == "p":
            data["paused"] = not data.get("paused")
        elif action == "d" and len(parts) > 1 and parts[1] in tuple("0123456"):
            data["days"] = sorted({*data["days"]} ^ {int(parts[1])})
        if data["paused"]:
            self._end_today(job)
        if action in ("p", "d"):
            self._store.save_job(job, data, plan_regular(data, self._now(), self._lead))
        names = [
            (f"{name} ✅" if i in data["days"] else name, f"rg:{job.id}:d:{i}")
            for i, name in enumerate(WEEKDAYS[self._lang])
        ]
        pause = self._t("g_resume" if data["paused"] else "g_pause")
        rows: Keyboard = [
            names[:4],
            names[4:],
            [(pause, f"rg:{job.id}:p"), (self._t("g_delete"), f"rg:{job.id}:x")],
            [self._overview_button, self._menu],
        ]
        lines = [
            f"📆 {self._regular_line(data)}",
            title(data),
            "",
            self._t("g_explain", n=self._minutes()),
        ]
        self._show(message_id, "\n".join(lines), rows)


def _same_trip(a: dict[str, Any], b: dict[str, Any]) -> bool:
    def key(data: dict[str, Any]) -> list[tuple[str, str]]:
        return [(leg["line"], leg["departure"]) for leg in data["journey"]["legs"]]

    return key(a) == key(b)


def _same_regular(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(a[k] == b[k] for k in ("time", "line")) and all(
        a[end]["place"]["id"] == b[end]["place"]["id"] for end in ("origin", "dest")
    )
