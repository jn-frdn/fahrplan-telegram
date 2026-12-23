"""Makes the bot's index of shops and other places (see src/fahrplanbot/pois.py) from the
Germany map tiles (README.md says where to get them). Takes about 10 minutes; the bot uses a new
index right away, without a restart:

    nice uv run --group tools python tools/build_pois.py
"""

import gzip
import math
import os
import sqlite3
import sys
import time
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
from mapbox_vector_tile.Mapbox import vector_tile_pb2 as pb
from pmtiles import reader as pmtiles_reader
from pmtiles.reader import MmapSource, Reader

from fahrplanbot.pois import write_index
from fahrplanbot.transit import Place

# The reader parses the file's directories again for every tile: 20 times slower
pmtiles_reader.deserialize_directory = lru_cache(64)(pmtiles_reader.deserialize_directory)

STATE = Path.home() / ".local/state"  # the same folders as in compose.yaml
TILES = Path(os.environ.get("FAHRPLAN_TILES", STATE / "fahrplan/tiles")) / "germany.pmtiles"
OUT = Path(os.environ.get("FAHRPLAN_BOT_STATE", STATE / "fahrplan-bot")) / "poi.sqlite3"
Z = 15
BOX = (5.8, 47.2, 15.1, 55.1)  # Germany: west, south, east, north
STREET_METRES = 80
# Named things nobody travels to, or that the timetable servers know better
SKIP = set(
    """
    bus_stop tram_stop platform stop stop_position stop_area subway_entrance station halt
    bus_station information memorial parking parking_space parking_entrance bicycle_parking
    motorway_junction switch signal level_crossing crossing tree flowerbed street_lamp bench
    speed_camera residential industrial commercial farmyard farmland meadow forest wood grass
    scrub administrative proposed construction building pedestrian outdoor_seating
    charging_station recycling vending_machine water spring stream drain ditch tower mast pole
    power substation transformer generator milestone boundary_stone hunting_stand gate bollard
    tram_level_crossing tram_crossing navigationaid turning_circle traffic_signals elevator
    entrance locality isolated_dwelling waste_basket waste_disposal hydrant fire_hydrant manhole
    surveillance street_cabinet post_box clock guidepost map board
    """.split()
)
TOWNS = {"city", "town", "village", "suburb", "quarter", "borough"}


def value(v: Any) -> Any:
    for _, x in v.ListFields():
        return x
    return None


def lines(geometry: Any) -> list[tuple[int, int, int, int]]:
    """The segments of a line feature, or its points as empty segments."""
    out, x, y, i = [], 0, 0, 0
    while i < len(geometry):
        command, count = geometry[i] & 7, geometry[i] >> 3
        i += 1
        if command == 7:
            continue
        for _ in range(count):
            dx, dy = geometry[i], geometry[i + 1]
            i += 2
            nx, ny = x + ((dx >> 1) ^ -(dx & 1)), y + ((dy >> 1) ^ -(dy & 1))
            out.append((nx, ny, nx, ny) if command == 1 else (x, y, nx, ny))
            x, y = nx, ny
    return out


def column(x: int) -> tuple[list[Any], list[Any]]:
    """Places and towns of one column of tiles."""
    with open(TILES, "rb") as file:
        reader = Reader(MmapSource(file))
        pois, towns = [], []
        for y in range(tile_y(BOX[3]), tile_y(BOX[1]) + 1):
            data = reader.get(Z, x, y)
            if data:
                tile = pb.tile()
                tile.ParseFromString(gzip.decompress(data))
                read(tile, x, y, pois, towns)
        return pois, towns


def read(tile: Any, tx: int, ty: int, pois: list[Any], towns: list[Any]) -> None:
    found, segments, names = [], [], []
    for layer in tile.layers:
        if layer.name not in {"pois", "places", "roads"}:
            continue
        keys, values, extent = list(layer.keys), [value(v) for v in layer.values], layer.extent
        for feature in layer.features:
            tags = feature.tags
            p = {keys[tags[i]]: values[tags[i + 1]] for i in range(0, len(tags), 2)}
            name = p.get("name")
            if not name:
                continue
            if layer.name == "roads":
                if p.get("kind") not in {"rail", "ferry", "aeroway"}:
                    for segment in lines(feature.geometry):
                        segments.append(segment)
                        names.append(name)
                continue
            px, py = lines(feature.geometry)[0][:2]
            if not (0 <= px < extent and 0 <= py < extent):
                continue  # in the margin: the next tile has it too
            n = 2**Z
            lon = (tx + px / extent) / n * 360 - 180
            lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (ty + py / extent) / n))))
            if layer.name == "places":
                if p.get("kind_detail") in TOWNS:
                    towns.append((name, p["kind_detail"], lat, lon, int(p.get("population") or 0)))
            elif p.get("kind") not in SKIP:
                found.append((name, p.get("kind") or "", lat, lon, px, py, extent))
    if not found:
        return
    s = np.array(segments, float) if segments else None
    for name, kind, lat, lon, px, py, extent in found:
        street = ""
        if s is not None:
            ax, ay, dx, dy = s[:, 0], s[:, 1], s[:, 2] - s[:, 0], s[:, 3] - s[:, 1]
            length = np.maximum(dx * dx + dy * dy, 1e-9)
            t = np.clip(((px - ax) * dx + (py - ay) * dy) / length, 0, 1)
            far = np.hypot(ax + t * dx - px, ay + t * dy - py)
            best = int(far.argmin())
            metres = far[best] / extent * 40_075_000 * math.cos(math.radians(lat)) / 2**Z
            street = names[best] if metres <= STREET_METRES else ""
        pois.append((name, kind, lat, lon, street))


def tile_x(lon: float) -> int:
    return int((lon + 180) / 360 * 2**Z)


def tile_y(lat: float) -> int:
    return int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**Z)


def main() -> None:
    start = time.time()
    pois, towns = [], []
    columns = range(tile_x(BOX[0]), tile_x(BOX[2]) + 1)
    with Pool(max(1, (os.cpu_count() or 2) - 2)) as pool:
        for i, (p, t) in enumerate(pool.imap_unordered(column, columns), 1):
            pois += p
            towns += t
            if i % 100 == 0:
                print(f"{i}/{len(columns)} columns, {len(pois)} places", flush=True)
    towns = list(set(towns))

    grid = defaultdict(list)  # which town a place is in: the closest for the town's size
    for name, kind, lat, lon, people in towns:
        if kind in {"city", "town", "village"}:
            size = 0.5 + 0.012 * math.sqrt(people)
            town = (name, Place.at(lat, lon, ""), size)
            reach = 1 + int(size / 10)
            for gy in range(int(lat * 10) - reach, int(lat * 10) + reach + 1):
                for gx in range(int(lon * 10) - 2 * reach, int(lon * 10) + 2 * reach + 1):
                    grid[gy, gx].append(town)

    def town_of(lat: float, lon: float) -> str:
        here = Place.at(lat, lon, "")
        near = grid.get((int(lat * 10), int(lon * 10)), [])
        return min(near, key=lambda t: here.km_to(t[1]) / t[2], default=("",))[0]

    try:
        with closing(sqlite3.connect(f"file:{OUT}?mode=ro", uri=True)) as db:
            before = db.execute("SELECT count(*) FROM poi").fetchone()[0]
    except sqlite3.Error:
        before = 0
    if len(pois) < before * 0.8:
        sys.exit(f"Only {len(pois)} places instead of {before}: the old index stays")
    os.umask(0o077)
    count = write_index(OUT, ((*p, town_of(p[2], p[3])) for p in sorted(pois)), towns)
    print(
        f"{count} places, {len(towns)} towns, {OUT.stat().st_size / 1e6:.0f} MB, "
        f"{time.time() - start:.0f} s"
    )


if __name__ == "__main__":
    sys.exit(main())
