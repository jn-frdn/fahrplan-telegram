import random
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from fahrplanbot import proxies as px
from fahrplanbot.proxies import Proxy, ProxyPool, RotatingTransport, load_list, parse_list

LIST = """\
Date: 2026-12-22 14-37-19 UTC
Total active proxies: 6
 flag  country         city       socks5      ipv4         speed  owned  hostname
 🇩🇪    Germany         Frankfurt  10.124.0.1  192.0.2.1    10     ❌     de-fra-wg-001
 🇩🇪    Germany         Berlin     10.124.0.2  192.0.2.2    10     ✔️     de-ber-wg-001
 🇳🇱    Netherlands     Amsterdam  10.124.0.3  192.0.2.3    10     ❌     nl-ams-wg-001
 🇬🇧    United Kingdom  London     10.124.0.4  192.0.2.4    10     ❌     gb-lon-wg-001
 🇺🇸    USA             New York   10.124.0.5  192.0.2.5    10     ❌     us-nyc-wg-001
 🇺🇸    USA             Evil       192.0.2.66  10.124.0.9   10     ❌     us-bad-wg-001
"""


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def pool(clock: Clock | None = None) -> ProxyPool:
    return ProxyPool(parse_list(LIST), clock=clock or Clock(), rng=random.Random(1))


def countries(p: ProxyPool, n: int = 30) -> set[str]:
    return {proxy.country if proxy else "direct" for proxy in (p.pick() for _ in range(n))}


def test_parse_list() -> None:
    found = parse_list(LIST)
    assert [p.name for p in found] == [
        "de-fra-wg-001",
        "de-ber-wg-001",
        "nl-ams-wg-001",
        "gb-lon-wg-001",
        "us-nyc-wg-001",
    ]  # the last line's SOCKS column isn't a Mullvad address: dropped
    assert found[0] == Proxy("de-fra-wg-001", "10.124.0.1")
    assert found[0].url == "socks5h://10.124.0.1:1080"
    assert parse_list("<html>not a list</html>") == []


def test_germany_first_and_random() -> None:
    p = pool()
    assert countries(p) == {"de"}
    assert {p.pick().name for _ in range(30)} == {"de-fra-wg-001", "de-ber-wg-001"}  # type: ignore[union-attr]
    assert p.area == "Germany"


def test_too_many_failures_move_on_then_come_back() -> None:
    clock = Clock()
    p = pool(clock)
    for _ in range(px.MAX_FAILS):
        p.failed(None)
    assert p.area == "Europe"
    assert countries(p) == {"de", "nl", "gb"}
    for _ in range(px.MAX_FAILS):
        p.failed(None)
    assert p.area == "anywhere"
    assert countries(p, 60) == {"de", "nl", "gb", "us"}
    for _ in range(px.MAX_FAILS):
        p.failed(None)
    assert p.area == px.DIRECT
    p.failed(None)  # nothing further to fall back to
    assert p.area == px.DIRECT
    clock.now += px.FALLBACK_TIME
    assert p.area == "Germany"


def test_a_success_resets_the_count() -> None:
    p = pool()
    for _ in range(px.MAX_FAILS - 1):
        p.failed(None)
    p.worked(None)
    for _ in range(px.MAX_FAILS - 1):
        p.failed(None)
    assert p.area == "Germany"


def test_failed_proxies_rest() -> None:
    clock = Clock()
    p = pool(clock)
    fra, ber = parse_list(LIST)[:2]
    p.failed(fra)
    assert {p.pick() for _ in range(20)} == {ber}
    p.failed(ber)  # Germany used up: the next area that has any
    assert countries(p) == {"nl", "gb"}
    assert p.area == "Germany"
    clock.now += px.REST_TIME
    assert countries(p) == {"de"}


def test_exclude_and_empty() -> None:
    p = pool()
    assert p.pick(["de-fra-wg-001"]) == Proxy("de-ber-wg-001", "10.124.0.2")
    assert ProxyPool().pick() is None


Handler = Callable[[str | None, httpx.Request], httpx.Response]


def transport(p: ProxyPool, handler: Handler) -> tuple[RotatingTransport, list[str | None]]:
    used: list[str | None] = []

    def make(url: str | None) -> httpx.BaseTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            used.append(url)
            return handler(url, request)

        return httpx.MockTransport(handle)

    return RotatingTransport(p, make), used


def test_transport_goes_through_a_proxy() -> None:
    seen: dict[str, object] = {}

    def ok(url: str | None, request: httpx.Request) -> httpx.Response:
        seen.update(request.extensions["timeout"])
        return httpx.Response(200, text="hi")

    t, used = transport(pool(), ok)
    with httpx.Client(transport=t, timeout=20.0) as client:
        assert client.get("https://example.test/x").text == "hi"
    assert used[0] in {"socks5h://10.124.0.1:1080", "socks5h://10.124.0.2:1080"}
    assert seen["connect"] == px.CONNECT_TIMEOUT
    assert seen["read"] == 20.0


def test_transport_tries_other_proxies() -> None:
    def first_fails(url: str | None, request: httpx.Request) -> httpx.Response:
        if url == "socks5h://10.124.0.1:1080":
            raise httpx.ProxyError("no")
        return httpx.Response(200)

    p = ProxyPool(parse_list(LIST), rng=random.Random(0))
    t, used = transport(p, first_fails)
    with httpx.Client(transport=t) as client:
        for _ in range(5):
            assert client.get("https://example.test/").status_code == 200
    assert used.count("socks5h://10.124.0.1:1080") == 1  # resting after its failure


def test_transport_blocked_answers_count_as_failures() -> None:
    t, used = transport(pool(), lambda url, request: httpx.Response(429))
    with httpx.Client(transport=t) as client:
        assert client.get("https://example.test/").status_code == 429
    assert len(used) == px.ATTEMPTS
    assert len(set(used)) == px.ATTEMPTS


def test_transport_gives_up() -> None:
    def down(url: str | None, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    t, used = transport(pool(), down)
    with httpx.Client(transport=t) as client, pytest.raises(httpx.ConnectError):
        client.get("https://example.test/")
    assert len(used) == px.ATTEMPTS


def test_transport_doesnt_retry_slow_answers() -> None:
    def slow(url: str | None, request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    t, used = transport(pool(), slow)
    with httpx.Client(transport=t) as client, pytest.raises(httpx.ReadTimeout):
        client.get("https://example.test/")
    assert len(used) == 1


def test_transport_without_proxies_goes_direct() -> None:
    t, used = transport(ProxyPool(), lambda url, request: httpx.Response(200))
    with httpx.Client(transport=t) as client:
        client.get("https://example.test/")
    assert used == [None]


def test_load_list_keeps_a_copy(tmp_path: Path) -> None:
    cache = tmp_path / "socks.txt"
    up = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=LIST)))
    assert len(load_list(up, "https://example.test/list", cache)) == 5
    down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert len(load_list(down, "https://example.test/list", cache)) == 5  # from the copy
    junk = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="x")))
    assert len(load_list(junk, "https://example.test/list", cache)) == 5
    assert cache.read_text() == LIST
    assert load_list(down, "https://example.test/list", tmp_path / "none.txt") == []
