"""Timetable requests through a random Mullvad SOCKS5 proxy, Germany first.

Mullvad's SOCKS5 proxies (10.124.x.x, port 1080) answer only inside a Mullvad WireGuard
tunnel, so the bot runs in a gluetun container's network. Each request goes through a random
proxy of the current area: Germany, then the rest of Europe, then anywhere, then the tunnel's
own exit. ``MAX_FAILS`` failures in a row move on to the next area; after ``FALLBACK_TIME``
the bot tries Germany again. A proxy that failed rests for ``REST_TIME``.

Logs name proxies (Mullvad relay names) and areas only, never what was requested.
"""

import ipaddress
import logging
import random
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

LIST_URL = (
    "https://raw.githubusercontent.com/maximko/mullvad-socks-list/list/mullvad-socks-list.txt"
)
PORT = 1080
MULLVAD_SOCKS_NET = ipaddress.ip_network("10.124.0.0/16")
EUROPE = frozenset(
    {
        "al",
        "ad",
        "at",
        "ba",
        "be",
        "bg",
        "by",
        "ch",
        "cy",
        "cz",
        "de",
        "dk",
        "ee",
        "es",
        "fi",
        "fr",
        "gb",
        "gr",
        "hr",
        "hu",
        "ie",
        "is",
        "it",
        "li",
        "lt",
        "lu",
        "lv",
        "mc",
        "md",
        "me",
        "mk",
        "mt",
        "nl",
        "no",
        "pl",
        "pt",
        "ro",
        "rs",
        "se",
        "si",
        "sk",
        "sm",
        "ua",
        "va",
        "xk",
    }
)
AREAS: tuple[tuple[str, frozenset[str] | None], ...] = (
    ("Germany", frozenset({"de"})),
    ("Europe", EUROPE),
    ("anywhere", None),
)
DIRECT = "the tunnel's own exit"
MAX_FAILS = 5  # failures in a row before moving on to the next area
FALLBACK_TIME = 15 * 60.0  # seconds in a fallback area before trying Germany again
REST_TIME = 30 * 60.0  # seconds a failed proxy isn't used
ATTEMPTS = 3  # proxies tried per request
CONNECT_TIMEOUT = 5.0  # a proxy that doesn't connect by then counts as failed
REFRESH = 24 * 3600.0  # seconds between list downloads
RETRY_LIST = 10 * 60.0  # seconds before trying again after a failed download
BLOCKED = {403, 429}  # answers that mean the server is refusing this address
FAILURES = (httpx.ProxyError, httpx.ConnectError, httpx.ConnectTimeout)
IPV4 = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}")
RELAY = re.compile(r"[a-z]{2}-[a-z]{3}-[a-z0-9-]+")


@dataclass(frozen=True)
class Proxy:
    name: str  # the Mullvad relay, e.g. "de-fra-wg-001"
    address: str  # its SOCKS5 address inside the tunnel, e.g. "10.124.0.53"

    @property
    def country(self) -> str:
        return self.name.split("-", 1)[0]

    @property
    def url(self) -> str:
        return f"socks5h://{self.address}:{PORT}"


def parse_list(text: str) -> list[Proxy]:
    """The proxies in the list's table. Only Mullvad's SOCKS addresses (10.124.0.0/16) count,
    whatever else the downloaded file says."""
    proxies: dict[str, Proxy] = {}
    for line in text.splitlines():
        fields = line.split()
        socks = next((f for f in fields if IPV4.fullmatch(f)), None)  # the first address column
        if socks is None or not RELAY.fullmatch(fields[-1]):
            continue
        try:
            address = ipaddress.ip_address(socks)
        except ValueError:
            continue
        if address in MULLVAD_SOCKS_NET:
            proxies.setdefault(fields[-1], Proxy(fields[-1], str(address)))
    return list(proxies.values())


class ProxyPool:
    """Picks proxies and keeps score. Thread-safe."""

    def __init__(
        self,
        proxies: Iterable[Proxy] = (),
        *,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self._proxies = list(proxies)
        self._clock = clock
        self._rng = rng or random.Random()  # noqa: S311  # spreading load, not security
        self._lock = threading.Lock()
        self._level = 0  # index into AREAS; len(AREAS) means the tunnel's own exit
        self._fails = 0
        self._since = 0.0
        self._resting: dict[str, float] = {}  # proxy name -> when it may be used again

    def set_proxies(self, proxies: Iterable[Proxy]) -> None:
        with self._lock:
            self._proxies = list(proxies)

    @property
    def area(self) -> str:
        with self._lock:
            return self._area(self._current())

    def pick(self, exclude: Iterable[str] = ()) -> Proxy | None:
        """A random usable proxy from the current area, or from the next one that has any;
        None for the tunnel's own exit."""
        skip = set(exclude)
        with self._lock:
            now = self._clock()
            self._resting = {n: t for n, t in self._resting.items() if t > now}
            for _, countries in AREAS[self._current() :]:
                choices = [
                    p
                    for p in self._proxies
                    if (countries is None or p.country in countries)
                    and p.name not in self._resting
                    and p.name not in skip
                ]
                if choices:
                    return self._rng.choice(choices)
            return None

    def failed(self, proxy: Proxy | None) -> None:
        with self._lock:
            now = self._clock()
            if proxy is not None:
                self._resting[proxy.name] = now + REST_TIME
            level = self._current()
            if level == len(AREAS):
                return  # nothing left to move on to
            self._fails += 1
            if self._fails >= MAX_FAILS:
                self._level, self._fails, self._since = level + 1, 0, now
                log.warning("%d proxy failures in a row: using %s", MAX_FAILS, self._area())

    def worked(self, proxy: Proxy | None) -> None:
        with self._lock:
            self._fails = 0

    def _current(self) -> int:
        if self._level and self._clock() - self._since >= FALLBACK_TIME:
            self._level, self._fails = 0, 0
            log.info("Trying proxies in %s again", self._area())
        return self._level

    def _area(self, level: int | None = None) -> str:
        level = self._level if level is None else level
        return AREAS[level][0] if level < len(AREAS) else DIRECT


class RotatingTransport(httpx.BaseTransport):
    """Sends each request through ``pool.pick()``, trying up to ``ATTEMPTS`` proxies when one
    can't connect or is refused (403/429). Slow answers aren't retried: the request may have
    reached the server."""

    def __init__(
        self,
        pool: ProxyPool,
        make: Callable[[str | None], httpx.BaseTransport] | None = None,
    ) -> None:
        self._pool = pool
        self._make = make or (lambda url: httpx.HTTPTransport(proxy=url))
        self._transports: dict[str | None, httpx.BaseTransport] = {}
        self._lock = threading.Lock()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        timeout = dict(request.extensions.get("timeout") or {})
        timeout["connect"] = min(timeout.get("connect") or CONNECT_TIMEOUT, CONNECT_TIMEOUT)
        request.extensions["timeout"] = timeout
        tried: list[str] = []
        for attempt in range(1, ATTEMPTS + 1):
            proxy = self._pool.pick(tried)
            last = attempt == ATTEMPTS or proxy is None
            try:
                response = self._transport(proxy).handle_request(request)
            except FAILURES as e:
                self._pool.failed(proxy)
                log.info("%s failed: %s", _name(proxy), type(e).__name__)
                if last:
                    raise
            else:
                if response.status_code not in BLOCKED:
                    self._pool.worked(proxy)
                    return response
                self._pool.failed(proxy)
                log.info("%s refused: HTTP %d", _name(proxy), response.status_code)
                if last:
                    return response
                response.close()
            if proxy is not None:
                tried.append(proxy.name)
        raise AssertionError("unreachable")  # pragma: no cover

    def _transport(self, proxy: Proxy | None) -> httpx.BaseTransport:
        url = proxy.url if proxy else None
        with self._lock:
            if url not in self._transports:
                self._transports[url] = self._make(url)
            return self._transports[url]

    def close(self) -> None:
        with self._lock:
            for transport in self._transports.values():
                transport.close()
            self._transports.clear()


def _name(proxy: Proxy | None) -> str:
    return proxy.name if proxy else DIRECT


def load_list(http: httpx.Client, url: str, cache: Path) -> list[Proxy]:
    """Downloads the list (keeping a copy in ``cache``); falls back to that copy."""
    try:
        response = http.get(url, timeout=30.0)
        response.raise_for_status()
        proxies = parse_list(response.text)
        if proxies:
            cache.write_text(response.text)
            return proxies
        log.warning("The proxy list had no proxies")
    except httpx.HTTPError as e:
        log.warning("Couldn't download the proxy list: %s", type(e).__name__)
    try:
        return parse_list(cache.read_text())
    except OSError:
        return []


def keep_fresh(pool: ProxyPool, url: str, cache: Path) -> threading.Thread:
    """Loads the list now, then refreshes it daily in a background thread."""

    def refresh(http: httpx.Client) -> bool:
        proxies = load_list(http, url, cache)
        if proxies:
            pool.set_proxies(proxies)
            german = sum(p.country == "de" for p in proxies)
            log.info("%d proxies, %d in Germany", len(proxies), german)
        return bool(proxies)

    http = httpx.Client(headers={"User-Agent": "fahrplan-bot"})
    ok = refresh(http)

    def loop() -> None:
        nonlocal ok
        while True:
            time.sleep(REFRESH if ok else RETRY_LIST)
            ok = refresh(http)

    thread = threading.Thread(target=loop, name="proxy-list", daemon=True)
    thread.start()
    return thread
