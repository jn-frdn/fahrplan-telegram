"""Entry point: ``fahrplanbot`` runs the bot (settings from the environment / .env)."""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from fahrplanbot.bot import Bot
from fahrplanbot.maps_link import ShortLinks
from fahrplanbot.pois import open_index
from fahrplanbot.proxies import LIST_URL, ProxyPool, RotatingTransport, keep_fresh
from fahrplanbot.route_map import MapRenderer
from fahrplanbot.service import ServiceClient
from fahrplanbot.store import Store
from fahrplanbot.telegram import TelegramClient
from fahrplanbot.transit import BERLIN, EfaClient
from fahrplanbot.trip_planner import TripSetup
from fahrplanbot.versions import VERSIONS


def env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.strip()] = value.strip().strip("\"'")
    return values


def main() -> int:
    os.umask(0o077)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its lines carry the token
    settings = {**env_file(Path(os.environ.get("ENV_FILE", ".env"))), **os.environ}
    token, admin = settings.get("TELEGRAM_TOKEN", ""), settings.get("ADMIN_ID", "")
    if not token or not admin.lstrip("-").isdigit():
        print("Set TELEGRAM_TOKEN and ADMIN_ID (in .env).", file=sys.stderr)
        return 2
    access = settings.get("ACCESS", "allowlist")
    if access not in {"allowlist", "public"}:
        print("ACCESS must be allowlist or public.", file=sys.stderr)
        return 2
    proxies = settings.get("PROXIES", "off")
    if proxies not in {"off", "mullvad"}:
        print("PROXIES must be off or mullvad.", file=sys.stderr)
        return 2
    service_socket = settings.get("SERVICE_SOCKET", "")
    standard = next((v for v in VERSIONS if v == settings.get("TIMETABLE", "efa")), None)
    if standard is None or (standard == "service" and not service_socket):
        print("TIMETABLE must be efa, or service with a SERVICE_SOCKET.", file=sys.stderr)
        return 2
    state = Path(settings.get("STATE_DIR", "state"))
    state.mkdir(parents=True, exist_ok=True)
    store = Store(state / "bot.sqlite3")
    transport, pool = None, None
    if proxies == "mullvad":  # needs a Mullvad tunnel: see proxies.py
        pool = ProxyPool()
        keep_fresh(pool, settings.get("SOCKS_LIST_URL", LIST_URL), state / "socks-list.txt")
        transport = RotatingTransport(pool)
    with TelegramClient(token) as telegram, EfaClient(transport) as efa:
        service = ServiceClient(service_socket) if service_socket else None
        links = ShortLinks()
        map_url = settings.get("MAP_URL", "")  # the renderer (compose service "map")
        maps = MapRenderer(map_url) if map_url else None
        pois = open_index(state / "poi.sqlite3")
        try:
            bot = Bot(
                telegram,
                store,
                TripSetup(efa, service, links=links, maps=maps, pois=pois),
                admin=int(admin),
                now=lambda: datetime.now(BERLIN),
                public=access == "public",
                standard=standard,
                proxy_area=(lambda: pool.area) if pool is not None else None,
            )
            logging.getLogger(__name__).info("Bot running (%s)", access)
            bot.run()
        finally:
            links.close()
            if service is not None:
                service.close()
            if maps is not None:
                maps.close()
    return 0
