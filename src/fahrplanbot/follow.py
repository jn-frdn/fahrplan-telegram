"""Whether a connection still works: when to leave, when you arrive, what broke. No I/O."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from fahrplanbot.journey import hm, vehicle
from fahrplanbot.texts import Lang, tr
from fahrplanbot.transit import Journey, Leg, Place

GONE = timedelta(minutes=10)  # a ride that left this long ago: you're on it, or past it


def leave_time(journey: Journey) -> datetime:
    """When to set off: the first ride's departure (live) minus the way to it."""
    if not journey.rides:
        return journey.departure
    first = journey.rides[0]
    return first.leaves - (first.departure - journey.legs[0].departure)


def arrive_time(journey: Journey) -> datetime:
    """When you arrive: the last ride's arrival (live) plus the way after it."""
    if not journey.rides:
        return journey.arrival
    last = journey.rides[-1]
    return last.arrives + (journey.legs[-1].arrival - last.arrival)


def updated(old: Leg, new: Leg) -> Leg:
    """``new``, but a live time the server stopped sending (the stop is passed) stays known."""
    return replace(
        new,
        departure_estimated=new.departure_estimated or old.departure_estimated,
        arrival_estimated=new.arrival_estimated or old.arrival_estimated,
    )


def _late(leg: Leg, *, arriving: bool) -> str:
    planned, live = (leg.arrival, leg.arrives) if arriving else (leg.departure, leg.leaves)
    minutes = round((live - planned).total_seconds() / 60)
    return f" ({minutes:+d})" if minutes else ""


def _walk(legs: Sequence[Leg]) -> timedelta:
    return sum((leg.arrival - leg.departure for leg in legs if leg.kind == "walk"), timedelta())


@dataclass(frozen=True, slots=True)
class Problem:
    """Something that breaks a connection, and where to look for others from."""

    text: str
    origin: Place | None  # None: from the trip's start
    at: datetime


def find_problem(lang: Lang, journey: Journey, now: datetime) -> Problem | None:
    """A cancelled ride ahead, or a change that can't work anymore."""
    started = now >= leave_time(journey)
    legs = journey.legs
    rides = [(i, leg) for i, leg in enumerate(legs) if leg.ride]
    for n, (i, leg) in enumerate(rides):
        if leg.leaves < now - GONE:
            continue
        previous = rides[n - 1] if n else None
        if leg.cancelled:
            text = tr(lang, "p_cancelled", line=vehicle(leg), t=hm(leg.departure))
        elif previous is None or any(x.kind in ("stay", "none") for x in legs[previous[0] : i]):
            continue  # the same vehicle goes on, or the change is guaranteed
        else:
            before = previous[1]
            if before.arrives + _walk(legs[previous[0] + 1 : i]) <= leg.leaves:
                continue
            text = tr(
                lang,
                "p_change",
                stop=before.destination,
                a=vehicle(before),
                ta=hm(before.arrives) + _late(before, arriving=True),
                b=vehicle(leg),
                tb=hm(leg.leaves) + _late(leg, arriving=False),
            )
        if previous is None or not started:
            return Problem(text, None, now)
        return Problem(text, previous[1].stop("destination"), max(now, previous[1].arrives))
    return None
