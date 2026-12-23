"""Google Maps / Apple Maps links -> a point on the map, or a place name to search for.

Short links (maps.app.goo.gl/…) are resolved by asking the short link service where it
redirects to (one request each, without following it); only redirects to known map hosts
are accepted. Nothing else about a link is fetched. Coordinates come from the URL:

    …/maps/place/Name/@52.02,8.53,17z/data=…!3d52.0213!4d8.5341   (the pin: !3d!4d)
    …/maps?q=52.02,8.53 · …/maps/dir/?api=1&destination=52.02,8.53
    maps.apple.com/?ll=52.02,8.53&q=Name · maps.apple.com/?coordinate=52.02,8.53

Without coordinates, the place name (``/maps/place/<name>``, ``q=<name>``) is returned,
to be looked up in the journey planner.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote_plus, urljoin, urlsplit

import httpx

log = logging.getLogger(__name__)

URL = re.compile(r"https?://[^\s<>\"']+")
SHORT_HOSTS = {"maps.app.goo.gl", "goo.gl", "g.co"}
MAX_HOPS = 4
PIN = re.compile(r"!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)")
VIEW = re.compile(r"@(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)")
LAT_LON = re.compile(r"^\s*(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*$")
COORD_PARAMS = ("q", "query", "ll", "sll", "daddr", "destination", "coordinate", "center")
NAME_PARAMS = ("q", "query", "daddr", "destination", "address", "name")
NAME_PATH = re.compile(r"/maps/(?:place|search)/([^/@]+)")
TLD = r"(?:com|[a-z]{2}|co\.[a-z]{2}|com\.[a-z]{2})"  # google.de, google.co.uk, …
MAPS_GOOGLE = re.compile(rf"maps\.google\.{TLD}")
GOOGLE = re.compile(rf"(?:www\.)?google\.{TLD}")

Fetch = Callable[[str], str | None]  # short link -> where it redirects to (Location)


class LinkError(RuntimeError):
    """A maps link couldn't be read. The message is safe to show and log."""


@dataclass(frozen=True, slots=True)
class MapsTarget:
    lat: float | None
    lon: float | None
    name: str  # may be "" when only coordinates are known

    @property
    def has_point(self) -> bool:
        return self.lat is not None and self.lon is not None


def _is_map_host(host: str, path: str) -> bool:
    """maps.apple.com, maps.google.<tld>, or (www.)google.<tld>/maps…"""
    if host == "maps.apple.com" or MAPS_GOOGLE.fullmatch(host):
        return True
    return bool(GOOGLE.fullmatch(host)) and path.startswith("/maps")


def _is_short(host: str, path: str) -> bool:
    return host == "maps.app.goo.gl" or (host in SHORT_HOSTS and path.startswith("/maps"))


def find_link(text: str) -> str | None:
    """The first Google/Apple Maps link in a message, if any."""
    for match in URL.finditer(text):
        url = match.group(0).rstrip(".,;)")
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if _is_map_host(host, parts.path) or _is_short(host, parts.path):
            return url
    return None


def _valid(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0)


def parse_url(url: str) -> MapsTarget | None:
    """Coordinates and/or a name from a full maps URL; None if it has neither."""
    parts = urlsplit(url)
    query = {k.lower(): v[0] for k, v in parse_qs(parts.query).items() if v}
    path = unquote_plus(parts.path)
    whole = unquote_plus(url)
    point: tuple[float, float] | None = None
    for pattern in (PIN, VIEW):
        if match := pattern.search(whole):
            point = float(match.group(1)), float(match.group(2))
            break
    if point is None:
        for key in COORD_PARAMS:
            if key in query and (match := LAT_LON.match(query[key])):
                point = float(match.group(1)), float(match.group(2))
                break
    name = ""
    if match := NAME_PATH.search(path):
        name = match.group(1).replace("+", " ").strip()
    else:
        for key in NAME_PARAMS:
            if key in query and not LAT_LON.match(query[key]):
                name = query[key].strip()
                break
    if point is not None and not _valid(*point):
        point = None
    if point is None and not name:
        return None
    lat, lon = point if point is not None else (None, None)
    return MapsTarget(lat, lon, " ".join(name.split())[:120])


def resolve(url: str, fetch: Fetch) -> MapsTarget:
    """Follow short links (to map hosts only), then read the URL."""
    for _ in range(MAX_HOPS):
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if not _is_short(host, parts.path):
            break
        location = fetch(url)
        if not location:
            raise LinkError("the short link didn't lead anywhere")
        url = urljoin(url, location)
        nxt = urlsplit(url)
        nxt_host = (nxt.hostname or "").lower()
        if not (_is_short(nxt_host, nxt.path) or _is_map_host(nxt_host, nxt.path)):
            raise LinkError("the short link doesn't lead to a map")
    target = parse_url(url)
    if target is None:
        raise LinkError("no place found in the link")
    return target


class ShortLinks:
    """Asks a short link service where a link redirects to (without going there)."""

    def __init__(self, *, timeout: float = 10) -> None:
        self._http = httpx.Client(
            timeout=timeout, follow_redirects=False, headers={"User-Agent": "Mozilla/5.0"}
        )

    def __call__(self, url: str) -> str | None:
        try:
            response = self._http.get(url)
        except httpx.HTTPError as e:
            raise LinkError(f"couldn't open the short link ({type(e).__name__})") from None
        location = response.headers.get("location") if response.is_redirect else None
        return str(location) if location else None

    def close(self) -> None:
        self._http.close()
