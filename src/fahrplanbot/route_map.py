"""A connection drawn on a map: what to draw, and the client of our own map renderer.

The renderer is tileserver-gl (compose service ``map``, only reachable from this bot) with
the Fahrplan website's map style and its Germany tiles. ``route_request`` turns a journey
into one request (path and query): a line per ride in the website's colours, with a badge
showing its vehicle and number, walks in grey, and named marks for start, changes and end.
It has to stay short enough for a URL, so lines are thinned to what's visible at the
picture's zoom. A request is a person's trip: never log one.
"""

import base64
import math
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from itertools import pairwise
from urllib.parse import urlencode

import httpx

from fahrplanbot.httpbase import HttpClient
from fahrplanbot.transit import Journey, Leg, Point

SIZE = (648, 432)  # 3:2, in map pixels; the picture has twice that
MARGIN = (56, 42)  # pixels between the route and the sides, top and bottom (room for the names)
MAX_ZOOM = 16.5  # the renderer's zoom: one more than the website's (MapLibre's)
MAX_REQUEST = 12_000  # the renderer takes about 16 kB of request line and headers
PIECE = 250  # points of a line thinned at once
TILE = 256  # the world at the renderer's zoom 0, in pixels
WALK = "walk"  # Line.colour of a walk: the theme's grey
OTHER_COLOUR = "#5a6270"
LONG_DISTANCE_COLOUR = "#3949ab"
# The website's line colours by EFA product class (its options.ts and app.css).
COLOURS = {
    **dict.fromkeys((13,), "#a1233a"),  # regional trains
    **dict.fromkeys((14, 15, 16), LONG_DISTANCE_COLOUR),
    **dict.fromkeys((1,), "#137547"),  # S-Bahn
    **dict.fromkeys((2, 3, 4), "#a84700"),  # U-Bahn, Stadtbahn, tram
    **dict.fromkeys((5, 6, 7, 19), "#6b3fa0"),  # buses
    **dict.fromkeys((10,), "#0e6b75"),  # on demand
}
# Vehicles seen from the front, drawn for this bot: white shapes on a 24 x 24 grid
# (even-odd: windows and lights are holes).
TRAIN = (
    "M12 2C7 2 5 3 5 7v8a3 3 0 0 0 3 3h8a3 3 0 0 0 3-3V7c0-4-2-5-7-5zM7 7h10v4H7z"
    "M12 13a1.5 1.5 0 1 0 0 3a1.5 1.5 0 1 0 0-3zM8 19h2.5L8.5 22H6zM13.5 19H16l2 3h-2.5z"
)
TRAM = (
    "M7 1h10v1.5h-4V5h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h3V2.5H7z"
    "M8 8h8v5H8zM12 14.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 1 0 0-3zM5 20.5h14V22H5z"
)
BUS = (
    "M6 3h12a3 3 0 0 1 3 3v12h-1v3h-4v-3H8v3H4v-3H3V6a3 3 0 0 1 3-3zM5.5 7v5.5h13V7z"
    "M7 14a1.3 1.3 0 1 0 0 2.6a1.3 1.3 0 1 0 0-2.6z"
    "M17 14a1.3 1.3 0 1 0 0 2.6a1.3 1.3 0 1 0 0-2.6z"
)
FERRY = "M11 2h2v3h4v5l4 1.5L18.5 18h-13L3 11.5 7 10V5h4zM9 7v2.3l3-1.1 3 1.1V7zM3 20h18v2H3z"
VEHICLES = {
    **dict.fromkeys((0, 1, 13, 14, 15, 16), TRAIN),
    **dict.fromkeys((2, 3, 4), TRAM),
    **dict.fromkeys((5, 6, 7, 10, 19), BUS),
    9: FERRY,
}
BADGE_HEIGHT = 22
BADGE_MAX = 10  # characters
BADGE_SPOTS = (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8)  # how far along the ride, best first
LABEL_HEIGHT = 20
LABEL_MAX = 26  # characters
CREDIT = (170, 24)  # size of the map credit, bottom right: no names there

Pixel = tuple[float, float]
Box = tuple[float, float, float, float]  # left, top, right, bottom


@dataclass(frozen=True, slots=True)
class Theme:
    """A map style in map/config.json and what's drawn over it (the website's colours)."""

    style: str
    walk: str
    outline: str
    text: str
    icon: str  # appended to the names of the marks' icons


LIGHT = Theme("light", "#59616d", "#ffffff", "#15181d", "")
DARK = Theme("dark", "#a3abb7", "#e8eaed", "#e8eaed", "-dark")


class MapError(RuntimeError):
    """No map picture. The message is safe to log (no route in it)."""


@dataclass(frozen=True, slots=True)
class Line:
    points: tuple[Point, ...]
    colour: str
    width: int
    vehicle: str = ""  # for the badge of a ride: an SVG path
    number: str = ""


@dataclass(frozen=True, slots=True)
class Mark:
    at: Point
    icon: str  # a file in map/icons: start, change, end
    name: str


class MapRenderer(HttpClient):
    def __init__(self, base_url: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url=base_url, timeout=5, transport=transport, trust_env=False
        )

    def draw(self, request: str) -> bytes:
        """The JPEG for a ``route_request``."""
        try:
            response = self._http.get(request)
        except httpx.HTTPError as e:
            raise MapError(type(e).__name__) from None
        if response.status_code != httpx.codes.OK:
            raise MapError(f"HTTP {response.status_code}")
        return response.content


# -- what to draw ------------------------------------------------------------------------


def _ride_colour(leg: Leg) -> str:
    if leg.long_distance:
        return LONG_DISTANCE_COLOUR
    return COLOURS.get(leg.product_class, OTHER_COLOUR)


def _path(leg: Leg) -> tuple[Point, ...]:
    """The way itself, else a straight line between the ends."""
    if len(leg.path) >= 2:
        return leg.path
    return tuple(p for p in (leg.origin_coord, leg.destination_coord) if p is not None)


def route_lines(journey: Journey) -> list[Line]:
    """Rides, walks, and the walks between two rides at a change (as on the website)."""
    lines = []
    steps = journey.steps()
    for i, step in enumerate(steps):
        if step.kind == "walk":
            lines.append(Line(_path(step), WALK, 4))
        elif step.ride:
            following = steps[i + 1] if i + 1 < len(steps) else None
            if following is not None and following.ride:
                ends = (step.destination_coord, following.origin_coord)
                walk = step.transfer or tuple(p for p in ends if p is not None)
                lines.append(Line(walk, WALK, 4))
            vehicle = VEHICLES.get(step.product_class, "")
            lines.append(Line(_path(step), _ride_colour(step), 5, vehicle, step.line))
    return [line for line in lines if len(set(line.points)) >= 2]


def route_marks(journey: Journey) -> list[Mark]:
    """Start and end first (their names matter most), then where to change."""
    first, last = journey.legs[0], journey.legs[-1]
    marks = [
        Mark(at, icon, name)
        for at, icon, name in (
            (first.origin_coord, "start", first.origin),
            (last.destination_coord, "end", last.destination),
        )
        if at is not None
    ]
    steps = journey.steps()
    rode = False
    for i, step in enumerate(steps):
        if not step.ride:
            continue
        if rode and steps[i - 1].kind != "stay" and step.origin_coord is not None:
            marks.append(Mark(step.origin_coord, "change", step.origin))
        rode = True
    return marks


# -- geometry ----------------------------------------------------------------------------


def _world(point: Point) -> Pixel:
    """Web Mercator, the whole world being 0..1 in both directions."""
    lat, lon = point
    sin = math.sin(math.radians(max(-85.0, min(85.0, lat))))
    return (lon + 180) / 360, 0.5 - math.log((1 + sin) / (1 - sin)) / (4 * math.pi)


def _off_line(point: Pixel, start: Pixel, end: Pixel) -> float:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    along = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length if length else 0.0
    along = max(0.0, min(1.0, along))
    return math.hypot(point[0] - start[0] - along * dx, point[1] - start[1] - along * dy)


def _thin(points: Sequence[Point], pixels: Sequence[Pixel], tolerance: float) -> list[Point]:
    """The points needed to stay within ``tolerance`` pixels (Douglas-Peucker)."""
    kept = [0]  # first drop points on top of each other: cheap, and most of them
    for i in range(1, len(points) - 1):
        if math.dist(pixels[i], pixels[kept[-1]]) >= tolerance:
            kept.append(i)
    kept.append(len(points) - 1)
    # In pieces of PIECE points, so odd data can't take long (the cost grows with the square).
    ends = [*range(0, len(kept) - 1, PIECE), len(kept) - 1]
    needed = set(ends)
    spans = list(pairwise(ends))
    while spans:
        start, end = spans.pop()
        worst, off = 0, tolerance
        for i in range(start + 1, end):
            distance = _off_line(pixels[kept[i]], pixels[kept[start]], pixels[kept[end]])
            if distance > off:
                worst, off = i, distance
        if worst:
            needed.add(worst)
            spans += [(start, worst), (worst, end)]
    return [points[kept[i]] for i in sorted(needed)]


def encode_polyline(points: Sequence[Point]) -> str:
    """Google's encoded polyline format (5 decimals)."""
    out = []
    previous = (0, 0)
    for point in points:
        current = (round(point[0] * 1e5), round(point[1] * 1e5))
        for new, old in zip(current, previous, strict=True):
            value = (new - old) << 1
            value = ~value if new < old else value
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        previous = current
    return "".join(out)


# -- names -------------------------------------------------------------------------------


def short_name(name: str, *, one_town: bool = False) -> str:
    """A stop's name for the map: "Paderborn, Paderborn Hbf" -> "Paderborn Hbf". Without the
    town if every name has the same one (``one_town``); long names are cut."""
    town, _, rest = name.partition(", ")
    if rest and (one_town or rest.startswith(town)):
        name = rest
    name = name.replace("Hauptbahnhof", "Hbf")
    return name if len(name) <= LABEL_MAX else name[: LABEL_MAX - 1].rstrip() + "…"


def _overlap(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place_name(
    at: Pixel,
    width: float,
    size: tuple[int, int],
    taken: Sequence[Box],
    h: float = LABEL_HEIGHT,
) -> Box | None:
    """A free spot for a name: above, below, right or left of its mark."""
    x, y = at
    for left, top in (
        (x - width / 2, y - 12 - h),
        (x - width / 2, y + 12),
        (x + 13, y - h / 2),
        (x - 13 - width, y - h / 2),
    ):
        inside = min(max(left, 4.0), size[0] - width - 4)  # moved in from the edge if needed
        box = (inside, top, inside + width, top + h)
        if (
            inside >= 4
            and top >= 4
            and box[3] <= size[1] - 4
            and not any(_overlap(box, other) for other in taken)
        ):
            return box
    return None


def _name_icon(text: str, width: float, theme: Theme) -> str:
    """The name as an SVG with an outline, like the map's own names."""
    halo = "#171a20" if theme is DARK else "#fff"
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{LABEL_HEIGHT}">'
        f'<text x="{width / 2:.0f}" y="15" text-anchor="middle" font-family="sans-serif" '
        f'font-size="13" font-weight="bold" fill="{theme.text}" stroke="{halo}" stroke-width="4" '
        f'stroke-linejoin="round" paint-order="stroke">{escape(text)}</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# -- badges ------------------------------------------------------------------------------


def _along(pixels: Sequence[Pixel], part: float) -> Pixel:
    """The point after ``part`` (0..1) of a line's length."""
    left = part * sum(math.dist(a, b) for a, b in pairwise(pixels))
    for a, b in pairwise(pixels):
        step = math.dist(a, b)
        if step >= left and step > 0:
            return a[0] + (b[0] - a[0]) * left / step, a[1] + (b[1] - a[1]) * left / step
        left -= step
    return pixels[-1]


def _place_badge(
    pixels: Sequence[Pixel], width: float, size: tuple[int, int], taken: Sequence[Box]
) -> Box | None:
    """A free spot on the ride's line; next to it where the ride is too short on the map."""
    if sum(math.dist(a, b) for a, b in pairwise(pixels)) > width + 20:
        for part in BADGE_SPOTS:
            x, y = _along(pixels, part)
            box = (x - width / 2, y - BADGE_HEIGHT / 2, x + width / 2, y + BADGE_HEIGHT / 2)
            inside = box[0] >= 4 and box[1] >= 4 and box[2] <= size[0] - 4 and box[3] <= size[1] - 4
            if inside and not any(_overlap(box, other) for other in taken):
                return box
    beside = (
        _place_name(_along(pixels, part), width, size, taken, BADGE_HEIGHT) for part in BADGE_SPOTS
    )
    return next((box for box in beside if box is not None), None)


def _badge(line: Line, text: str, width: float, theme: Theme) -> str:
    """Vehicle and number, white on the line's colour."""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{BADGE_HEIGHT}">'
        f'<rect x="1" y="1" width="{width - 2:.0f}" height="{BADGE_HEIGHT - 2}" rx="5" '
        f'fill="{line.colour}" stroke="{theme.outline}" stroke-width="1.5"/>'
        f'<path transform="translate(4 3.5) scale(.62)" fill="#fff" fill-rule="evenodd" '
        f'd="{line.vehicle}"/>'
        f'<text x="{22 if line.vehicle else 7}" y="15.5" font-family="sans-serif" font-size="13" '
        f'font-weight="bold" fill="#fff">{escape(text)}</text></svg>'
    )
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def _badges(
    lines: Sequence[tuple[Line, Sequence[Pixel]]],
    size: tuple[int, int],
    theme: Theme,
    taken: list[Box],
) -> list[str]:
    """A badge for every ride there's room for."""
    badges = []
    for line, pixels in lines:
        text = line.number[:BADGE_MAX]
        if line.colour == WALK or not (text or line.vehicle):
            continue
        width = round((22 if line.vehicle else 7) + (8.8 * len(text) + 5 if text else 0))
        box = _place_badge(pixels, width, size, taken)
        if box is None:
            continue
        taken.append(box)
        (lat, lon), (x, y) = line.points[0], pixels[0]
        offset = f"{(box[0] + box[2]) / 2 - x:.0f},{box[3] - y:.0f}"
        badges.append(f"{lon:.6f},{lat:.6f}|{_badge(line, text, width, theme)}|offset:{offset}")
    return badges


# -- the request -------------------------------------------------------------------------


def route_request(journey: Journey, theme: Theme = LIGHT) -> str | None:
    """The renderer's path and query for a journey's map, or None without coordinates."""
    lines, marks = route_lines(journey), route_marks(journey)
    if not lines:
        return None
    everything = [p for line in lines for p in line.points] + [m.at for m in marks]
    world = [_world(p) for p in everything]
    left, right = min(x for x, _ in world), max(x for x, _ in world)
    top, bottom = min(y for _, y in world), max(y for _, y in world)
    size = SIZE
    fits = max(
        (right - left) / (size[0] - 2 * MARGIN[0]),
        (bottom - top) / (size[1] - 2 * MARGIN[1]),
        1e-9,
    )
    zoom = math.floor(min(MAX_ZOOM, math.log2(1 / (fits * TILE))) * 100) / 100
    scale = TILE * 2**zoom
    middle = ((left + right) / 2, (top + bottom) / 2)

    def pixel(point: Point) -> Pixel:
        x, y = _world(point)
        return (x - middle[0]) * scale + size[0] / 2, (y - middle[1]) * scale + size[1] / 2

    pixels = [[pixel(p) for p in line.points] for line in lines]
    credit = (size[0] - CREDIT[0], size[1] - CREDIT[1], size[0], size[1])
    taken: list[Box] = [credit]
    markers = _markers([(m, pixel(m.at)) for m in marks], size, theme, taken)
    markers += _badges(list(zip(lines, pixels, strict=True)), size, theme, taken)
    lon = middle[0] * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * middle[1]))))
    base = f"/styles/{theme.style}/static/{lon:.6f},{lat:.6f},{zoom}/{size[0]}x{size[1]}@2x.jpg?"
    tolerance = 0.5
    while True:
        paths = [
            f"stroke:{theme.walk if line.colour == WALK else line.colour}|width:{line.width}|"
            f"border:{theme.outline}|borderwidth:2|"
            f"enc:{encode_polyline(_thin(line.points, at, tolerance))}"
            for line, at in zip(lines, pixels, strict=True)
        ]
        query = [("path", p) for p in paths] + [("marker", m) for m in markers]
        request = base + urlencode([*query, ("linecap", "round"), ("linejoin", "round")])
        if len(request) <= MAX_REQUEST:
            return request
        if tolerance > 8:
            return None
        tolerance *= 2


def _markers(
    marks: Sequence[tuple[Mark, Pixel]],
    size: tuple[int, int],
    theme: Theme,
    taken: list[Box],
) -> list[str]:
    """The marks (start and end on top) and the names there's room for."""
    icons: list[str] = []
    names: list[str] = []
    one_town = len({mark.name.partition(", ")[0] for mark, _ in marks}) == 1
    taken += [(x - 9, y - 9, x + 9, y + 9) for _, (x, y) in marks]
    for mark, (x, y) in marks:
        where = f"{mark.at[1]:.6f},{mark.at[0]:.6f}"
        half = 9 if mark.icon == "change" else 11  # icons stand on their point: centre them
        icons.insert(0, f"{where}|{mark.icon}{theme.icon}.svg|offset:0,{half}")
        text = short_name(mark.name, one_town=one_town)
        width = 8.2 * len(text) + 10
        box = _place_name((x, y), width, size, taken) if text else None
        if box is not None:
            taken.append(box)
            offset = f"{(box[0] + box[2]) / 2 - x:.0f},{box[3] - y:.0f}"
            names.append(f"{where}|{_name_icon(text, width, theme)}|offset:{offset}")
    return icons + names
