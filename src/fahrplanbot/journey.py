"""A connection as text: one header line, then one line per thing to do."""

import re
from datetime import datetime, timedelta

from fahrplanbot.texts import Lang, tr
from fahrplanbot.transit import BERLIN, Journey, Leg

NUMBERS = "①②③④⑤⑥⑦⑧⑨"
BARE_PLATFORM = re.compile(r"\d{1,3}[a-z]?( ?[A-Z](-[A-Z])?| (Nord|Süd|Ost|West))?|[A-Z]")


def hm(moment: datetime) -> str:
    return f"{moment.astimezone(BERLIN):%H:%M}"


def duration(lang: Lang, delta: timedelta) -> str:
    minutes = max(0, round(delta.total_seconds() / 60))
    if minutes >= 60:
        return tr(lang, "hours", h=minutes // 60, m=minutes % 60)
    return tr(lang, "minutes", n=minutes)


def mode_icon(mode: str, *, long_distance: bool = False) -> str:
    mode = mode.lower()
    if any(w in mode for w in ("stadtbahn", "tram", "straßenbahn", "u-bahn")):
        return "🚊"
    if "bus" in mode:
        return "🚌"
    if "fähre" in mode or "schiff" in mode:
        return "⛴"
    if long_distance or any(w in mode for w in ("zug", "bahn", "regional", "ice", "ic")):
        return "🚆"
    return "🚍"


def platform_name(lang: Lang, name: str, mode: str) -> str:
    """'8' -> 'Gl. 8' (a bus: 'Steig 8'); 'Gleis 2' or 'Steig D' stay as signposted."""
    if not BARE_PLATFORM.fullmatch(name):
        return name
    return tr(lang, "stand" if "bus" in mode.lower() else "platform", x=name)


def _platform(lang: Lang, leg: Leg) -> str:
    """' · Gl. 9 (statt 8)', or '' if unknown."""
    if not leg.platform:
        return ""
    text = f" · {platform_name(lang, leg.platform, leg.mode)}"
    if leg.platform_planned and leg.platform_planned != leg.platform:
        text += tr(lang, "platform_was", x=leg.platform_planned)
    return text


def vehicle(leg: Leg) -> str:
    return f"{mode_icon(leg.mode, long_distance=leg.long_distance)} {leg.line}".rstrip()


def line_name(leg: Leg) -> str:
    name = vehicle(leg)
    return f"{name} → {leg.direction}" if leg.direction else name


def _board_line(lang: Lang, leg: Leg, previous: Leg | None) -> str:
    late = f" (+{leg.delay_minutes})" if leg.delay_minutes > 0 else ""
    cancelled = " ❌" if leg.cancelled else ""
    line = f"{hm(leg.departure)}{late}{cancelled}  {line_name(leg)}"
    if previous is None or (previous.ride and previous.destination != leg.origin):
        line += tr(lang, "board_from", x=leg.origin)
    return line + _platform(lang, leg)


def changes(lang: Lang, journey: Journey) -> str:
    n = journey.interchanges
    if n == 0:
        return tr(lang, "direct")
    return tr(lang, "change") if n == 1 else tr(lang, "changes", n=n)


def journey_lines(
    lang: Lang, journey: Journey, *, number: int, last_walk: str, suffix: str = ""
) -> list[str]:
    total = duration(lang, journey.arrival - journey.departure)
    mark = NUMBERS[number - 1] if 0 < number <= len(NUMBERS) else "🕐"
    lines = [
        f"{mark} {hm(journey.departure)} → {hm(journey.arrival)} · {total}"
        f" · {changes(lang, journey)}{suffix}"
    ]
    steps = journey.steps()
    for i, step in enumerate(steps):
        previous = steps[i - 1] if i else None
        following = steps[i + 1] if i + 1 < len(steps) else None
        if step.ride:
            if step.change_missed:
                lines.append(tr(lang, "change_missed"))
            if previous is None or previous.kind != "stay":
                lines.append(_board_line(lang, step, previous))
            if following is None or following.kind != "stay":
                arrival = step.arrival_estimated or step.arrival
                text = f"{hm(arrival)}  {tr(lang, 'get_off', x=step.destination)}"
                if step.arrival_platform:
                    text += f" · {platform_name(lang, step.arrival_platform, step.mode)}"
                lines.append(text)
        elif step.kind == "stay" and following is not None and following.ride:
            wait = tr(lang, "waits", n=step.minutes) if step.minutes > 0 else ""
            text = tr(lang, "stay_on", x=step.origin, line=line_name(following), wait=wait)
            lines.append(f"{hm(following.departure)}  {text}")
        elif step.kind == "walk" and step.minutes > 0 and following is not None:
            text = tr(lang, "walk_to", n=step.minutes, x=step.destination)
            lines.append(f"{hm(step.departure)}  {text}")
    last = steps[-1] if steps else None
    walk = last.minutes if last is not None and last.kind == "walk" else 0
    end = tr(lang, "walk_end", n=walk) if walk else ""
    lines.append(f"{hm(journey.arrival)}  🏁 {last_walk}{end}")
    return lines
