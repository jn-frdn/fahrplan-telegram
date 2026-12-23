"""Shops, restaurants, sights and other named places in Germany, searched on our own server.

The index (SQLite with full-text search, ``poi.sqlite3`` in the state folder) is made from the
Germany map's tiles (OpenStreetMap data) by ``tools/build_pois.py``. Queries never leave the
server and are never logged. "Starbucks Bielefeld", "Apotheke in Köln" (``CATEGORIES``), or
without a town: the closest ones to a point.
"""

import logging
import math
import re
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from fahrplanbot.texts import Lang
from fahrplanbot.transit import COORD_SUFFIX, Place, TransitError

log = logging.getLogger(__name__)

MAX_HITS = 8
MAX_ROWS = 40_000  # more matches than any chain has; keeps odd searches quick
NEAR_KM = (3.0, 15.0, 60.0)  # how far to look around a point, one after the other
LOOKALIKE_KM = 0.5  # two buttons with the same text would only confuse (a zoo's entrances)
AROUND_KM = 15.0
PART_KM = 0.2  # "IKEA Restaurant" this close to an "IKEA" is a part of it
SAME_KM = 0.15  # the same name this close is the same place (its building and its entrance)
OSM = "© OpenStreetMap"  # the data's licence asks for this next to it
FILLERS = {"in", "bei", "nahe", "near", "at", "σε", "στο", "στη", "στην"}

# Of these there can be a closest one; a name most often used otherwise (Jahnplatz) has none.
BUSINESS = set(
    """
    restaurant fast_food cafe bar pub biergarten ice_cream supermarket convenience bakery butcher
    beverages chemist pharmacy clothes shoes jewelry optician hearing_aids furniture electronics
    mobile_phone doityourself garden_centre books stationery toys sports bicycle department_store
    variety_store cosmetics perfumery beauty hairdresser fabric interior_decoration pet tobacco
    kiosk coffee deli confectionery second_hand laundry dry_cleaning travel_agency car car_parts
    car_repair car_wash car_rental fuel bank atm post_office parcel_locker hotel hostel motel
    fitness_centre cinema bookmaker houseware bed wholesale trade florist gift photo tailor
    copyshop hifi computer
    """.split()
)
CATEGORIES: dict[str, tuple[str, ...]] = {}
for _words, _kinds in (
    ("apotheke apotheken pharmacy φαρμακειο", "pharmacy"),
    ("supermarkt supermarket grocery σουπερμαρκετ", "supermarket"),
    ("backerei backer bakery φουρνος αρτοποιειο", "bakery"),
    ("drogerie drugstore", "chemist"),
    ("cafe coffee kaffee καφε καφετερια", "cafe coffee"),
    ("restaurant restaurants εστιατοριο", "restaurant"),
    ("imbiss schnellrestaurant fast-food", "fast_food"),
    ("bar bars μπαρ", "bar"),
    ("kneipe pub", "pub"),
    ("biergarten", "biergarten"),
    ("eisdiele eis ice-cream παγωτο", "ice_cream"),
    ("krankenhaus hospital νοσοκομειο", "hospital"),
    ("zahnarzt dentist οδοντιατρος", "dentist"),
    ("arzt doctor γιατρος", "doctors"),
    ("tierarzt vet κτηνιατρος", "veterinary"),
    ("tankstelle petrol-station gas-station βενζιναδικο", "fuel"),
    ("bank τραπεζα", "bank"),
    ("post postfiliale post-office ταχυδρομειο", "post_office"),
    ("polizei police αστυνομια", "police"),
    ("hotel hotels ξενοδοχειο", "hotel"),
    ("kino cinema κινημα σινεμα", "cinema"),
    ("theater theatre θεατρο", "theatre"),
    ("museum museen μουσειο", "museum"),
    ("bibliothek bucherei library βιβλιοθηκη", "library"),
    ("schwimmbad freibad hallenbad swimming-pool πισινα", "water_park swimming_pool"),
    ("fitnessstudio gym γυμναστηριο", "fitness_centre"),
    ("friseur hairdresser κομμωτηριο", "hairdresser"),
    ("baumarkt diy", "doityourself"),
    ("kiosk spati περιπτερο", "kiosk"),
    ("rathaus town-hall δημαρχειο", "townhall"),
    ("spielplatz playground παιδικη-χαρα", "playground"),
    ("zoo ζωολογικος-κηπος", "zoo"),
):
    for _word in _words.split():
        CATEGORIES[_word.replace("-", " ")] = tuple(_kinds.split())


def fold(text: str) -> str:
    """For comparing names: "McDonald's" = "mcdonalds", "Düsseldorf" = "Duesseldorf"."""
    text = text.casefold()
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = re.sub(r"['’`´]", "", text)
    text = re.sub(r"\b(\w) ?& ?(\w)\b", r"\1\2", text)  # H&M, C&A
    text = re.sub(r"([aou])e", r"\1", text)
    return " ".join(re.findall(r"\w+", text))


# The words above as fold() leaves them
CATEGORIES = {fold(word): kinds for word, kinds in CATEGORIES.items()}


@dataclass(frozen=True, slots=True)
class Town:
    name: str
    lat: float
    lon: float
    km: float  # about how far it reaches from its centre


@dataclass(frozen=True, slots=True)
class Hit:
    place: Place
    metres: int  # from the point searched around, as the crow flies


def town_km(kind: str, population: int) -> float:
    if kind not in {"city", "town", "village"}:
        return 3.0  # a part of a town
    return 2.0 + 0.017 * math.sqrt(population)


class PoiIndex:
    def __init__(self, path: Path) -> None:
        self._uri = f"file:{path}?mode=ro&immutable=1"
        with closing(self._connect()) as db:
            db.execute("SELECT id FROM poi LIMIT 1").fetchone()  # fails early if unusable

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._uri, uri=True, timeout=5)

    def search(self, query: str, near: Place | None = None, limit: int = MAX_HITS) -> list[Hit]:
        """In the town the query names (closest to ``near`` first if that's there, else to the
        centre); without a town, the closest to ``near``."""
        with closing(self._connect()) as db:
            what, town = self._split(db, fold(query), near)
            if town is not None:
                centre = Place.at(town.lat, town.lon, "")
                around = near if near is not None and near.km_to(centre) <= town.km else centre
                hits = self._find(db, what, centre, town.km, around)
                if hits:
                    return hits[:limit]
            return self._closest(db, fold(query), near)[:limit] if near is not None else []

    def complete(self, query: str, near: Place | None = None) -> str:
        """ "starbucks bie" → "starbucks Bielefeld": finishes a town that's still being typed,
        if that finds something and the query as it is doesn't."""
        words = query.split()
        start = fold(words[-1]) if len(words) > 1 else ""
        if len(start) < 3 or self.search(query, near):
            return query
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT name FROM town WHERE fold > ? AND fold < ? AND kind IN ('city', 'town') "
                "ORDER BY population DESC LIMIT 1",
                (start, start + "\uffff"),
            ).fetchone()
        if row is None:
            return query
        whole = " ".join([*words[:-1], row[0]])
        return whole if self.search(whole, near) else query

    def closest(self, query: str, near: Place, limit: int = MAX_HITS) -> list[Hit]:
        """The closest ones to a point, whatever town the query names."""
        with closing(self._connect()) as db:
            what, _ = self._split(db, fold(query), near)
            return (self._closest(db, fold(query), near) or self._closest(db, what, near))[:limit]

    def knows(self, query: str) -> bool:
        """Whether there are several of these, so that "the closest one" makes sense."""
        with closing(self._connect()) as db:
            whole = fold(query)
            what, town = self._split(db, whole, None)
            names = {whole, what} if town is not None else {whole}
            return any(self._common(db, name) for name in names if name)

    def _common(self, db: sqlite3.Connection, what: str) -> bool:
        if what in CATEGORIES:
            return True
        rows = db.execute("SELECT kind FROM poi WHERE fold = ? LIMIT 500", (what,)).fetchall()
        shops = sum(kind in BUSINESS for (kind,) in rows)
        return shops >= 3 and shops * 2 > len(rows)

    def _split(
        self, db: sqlite3.Connection, query: str, near: Place | None
    ) -> tuple[str, Town | None]:
        """("starbucks", Bielefeld) from "starbucks in bielefeld" or "bielefeld starbucks"."""
        words = query.split()
        cuts = [(words[:i], words[i:]) for i in range(1, len(words))]
        cuts += [(words[i:], words[:i]) for i in range(len(words) - 1, 0, -1)]
        for what, name in cuts:
            town = self._town(db, " ".join(name), near)
            if town is None:
                continue
            if len(what) > 1 and what[-1] in FILLERS:
                return " ".join(what[:-1]), town
            return " ".join(what), town
        return query, None

    @staticmethod
    def _town(db: sqlite3.Connection, name: str, near: Place | None) -> Town | None:
        rows = db.execute(
            "SELECT name, kind, lat, lon, population FROM town WHERE fold = ? "
            "ORDER BY kind IN ('city', 'town', 'village') DESC, population DESC LIMIT 20",
            (name,),
        ).fetchall()
        towns = [Town(r[0], r[2], r[3], town_km(r[1], r[4])) for r in rows]
        if near is not None:  # the namesake they're in, if any
            here = [t for t in towns if near.km_to(Place.at(t.lat, t.lon, "")) <= t.km]
            towns = here or towns
        return towns[0] if towns else None

    def _closest(self, db: sqlite3.Connection, what: str, near: Place) -> list[Hit]:
        for km in NEAR_KM:
            hits = self._find(db, what, near, km, near)
            if len(hits) >= 3 or (hits and km == NEAR_KM[-1]):
                return hits
        return []

    def _find(
        self, db: sqlite3.Connection, what: str, centre: Place, km: float, around: Place
    ) -> list[Hit]:
        """Matches within ``km`` of ``centre``: names starting with ``what`` first, then the
        closest to ``around``."""
        if not what:
            return []
        lat, lon = km / 111.2, km / (111.2 * math.cos(math.radians(centre.lat)))
        box = (centre.lat - lat, centre.lat + lat, centre.lon - lon, centre.lon + lon)
        rows: list[Any] = []
        for condition, values in _conditions(what):
            rows = db.execute(
                "SELECT name, fold, lat, lon, street, town FROM poi "  # noqa: S608  # fixed texts
                f"WHERE {condition} AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? LIMIT ?",
                (*values, *box, MAX_ROWS),
            ).fetchall()
            if rows:
                break
        found: list[tuple[bool, float, str, Place]] = []
        for name, folded, y, x, street, town in rows:
            place = Place(f"{x:.5f}:{y:.5f}{COORD_SUFFIX}", _label(name, street, town), y, x, "poi")
            if place.km_to(centre) <= km:
                other = what not in CATEGORIES and not f"{folded} ".startswith(f"{what} ")
                found.append((other, place.km_to(around), folded, place))
        found.sort(key=lambda f: f[:3])
        exact = [place for _, _, folded, place in found if folded == what]
        kept: list[tuple[str, Place]] = []
        hits: list[Hit] = []
        for _, far, folded, place in found:
            if any(
                (f == folded and p.km_to(place) < SAME_KM)
                or (p.name == place.name and p.km_to(place) < LOOKALIKE_KM)
                for f, p in kept
            ):
                continue
            part = folded.startswith(f"{what} ")
            if part and any(p.km_to(place) < PART_KM for p in exact):
                continue
            kept.append((folded, place))
            hits.append(Hit(place, round(far * 1000)))
            if len(hits) == MAX_HITS:
                break
        return hits


def is_ours(place: Place) -> bool:
    return place.kind == "poi" and place.efa_id.endswith(COORD_SUFFIX)


def distance(lang: Lang, km: float) -> str:
    if km < 1:
        return f"{round(km * 1000, -1):.0f} m"
    text = f"{km:.1f} km" if km < 10 else f"{km:.0f} km"
    return text if lang == "en" else text.replace(".", ",")


def _label(name: str, street: str, town: str) -> str:
    """Like the timetable servers' names, e.g. "Bielefeld, Starbucks (Bahnhofstraße)"."""
    name = f"{name} ({street})" if street and fold(street) not in fold(name) else name
    return f"{town}, {name}" if town else name


def _conditions(what: str) -> Iterable[tuple[str, tuple[str, ...]]]:
    """Ways to match, best first."""
    kinds = CATEGORIES.get(what)
    if kinds:
        yield f"kind IN ({','.join('?' * len(kinds))})", kinds
        return
    match = "id IN (SELECT rowid FROM poi_fts WHERE poi_fts MATCH ?)"
    words = what.split()  # only letters and digits, see fold()
    yield match, (" ".join(f'"{w}"' for w in words),)
    if len(words) > 1:
        yield match, (f'"{"".join(words)}"',)  # "mc donalds"
    if len(words[-1]) >= 3:
        yield match, (" ".join(f'"{w}"' for w in words) + "*",)


def _aliases(town: str) -> set[str]:
    """ "Frankfurt am Main" is also "Frankfurt"."""
    short = town.split(" (", maxsplit=1)[0]
    for word in (" am ", " an der ", " im ", " in ", " bei ", " ob der ", " vor der "):
        short = short.split(word)[0]
    return {fold(town), fold(short)} - {""}


def write_index(
    path: Path,
    pois: Iterable[tuple[str, str, float, float, str, str]],
    towns: Iterable[tuple[str, str, float, float, int]],
) -> int:
    """Writes a new index in one go. ``pois``: name, kind, lat, lon, street, town; ``towns``:
    name, kind, lat, lon, population. Returns the number of places."""
    new = path.with_suffix(".new")
    new.unlink(missing_ok=True)
    count = 0
    with closing(sqlite3.connect(new)) as db:
        db.executescript(
            "PRAGMA journal_mode = OFF;"
            "CREATE TABLE poi (id INTEGER PRIMARY KEY, name TEXT, fold TEXT, kind TEXT, lat REAL, "
            "lon REAL, street TEXT, town TEXT);"
            "CREATE VIRTUAL TABLE poi_fts USING fts5(fold, content='', detail=none);"
            "CREATE TABLE town (name TEXT, fold TEXT, kind TEXT, lat REAL, lon REAL, "
            "population INTEGER);"
        )
        last: defaultdict[tuple[str, str], list[Place]] = defaultdict(list)
        for name, kind, lat, lon, street, town in pois:
            folded, here = fold(name), Place.at(lat, lon, "")
            same = last[folded, kind]
            if not folded or any(here.km_to(p) < SAME_KM for p in same[-20:]):
                continue
            same.append(here)
            count += 1
            row = (count, name, folded, kind, round(lat, 5), round(lon, 5), street, town)
            db.execute("INSERT INTO poi VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
            db.execute("INSERT INTO poi_fts (rowid, fold) VALUES (?, ?)", (count, folded))
        for name, kind, lat, lon, people in towns:
            for alias in _aliases(name):
                values = (name, alias, kind, lat, lon, people)
                db.execute("INSERT INTO town VALUES (?, ?, ?, ?, ?, ?)", values)
        db.executescript(
            "CREATE INDEX poi_kind ON poi (kind, lat); CREATE INDEX poi_name ON poi (fold);"
            "CREATE INDEX town_name ON town (fold); ANALYZE;"
        )
        db.commit()
    new.replace(path)
    return count


def open_index(path: Path) -> PoiIndex | None:
    try:
        return PoiIndex(path)
    except sqlite3.Error as e:
        log.warning("No index of shops and other places (%s): see tools/build_pois.py", e)
        return None


class Search(Protocol):
    def find_places(self, query: str, near: Place | None = None) -> list[Place]: ...


def find_places(
    transit: Search,
    pois: PoiIndex | None,
    query: str,
    near: Place | None,
    *,
    typing: bool = False,
) -> list[Place]:
    """Stops and addresses from the timetable servers, with the places from our index. If the
    servers fail but we know some, those. ``typing``: the last word may be unfinished."""
    hits = pois.search(query, near) if pois is not None else []
    try:
        efa = transit.find_places(query, near)
    except TransitError as e:
        if not hits:
            raise
        log.warning("Place search failed, only our own places: %s", e)
        efa = []
    if not hits and pois is not None and pois.knows(query):  # a shop, but where? No guesses
        words = [w for w in fold(query).split() if len(w) >= 3]
        efa = [p for p in efa if any(w in fold(p.name) for w in words)]
    found = merge_pois(query, efa, hits, MAX_HITS, typing=typing)
    if near is None or pois is None or not pois.knows(query):
        return found
    # a shop: one around the corner before a stop called the same far away
    return sorted(found, key=lambda p: not is_ours(p) and near.km_to(p) > AROUND_KM)


def _stop_begins(place: Place, words: list[str]) -> bool:
    """ "jah" or "bielefeld jahnp": a stop's name with the last word unfinished."""
    name = fold(place.name).split()
    return (
        place.kind == "stop"
        and set(words[:-1]) <= set(name)
        and any(w.startswith(words[-1]) for w in name)
    )


def merge_pois(
    query: str, efa: list[Place], hits: list[Hit], limit: int, *, typing: bool = False
) -> list[Place]:
    """The timetable servers' places and ours: stops and addresses that say all of the query
    first, then ours, then what else has something to do with it."""
    if not hits:
        return efa
    words = set(fold(query).split())
    exact = [p for p in efa if p.kind != "poi" and words <= set(fold(p.name).split())]
    if typing:
        spelled = fold(query).split()
        exact += [p for p in efa if p not in exact and _stop_begins(p, spelled)]
    ours = [h.place for h in hits]
    if exact and not words & CATEGORIES.keys():  # ours only if the name begins like the query
        first = fold(query).split()[0]
        ours = [p for p in ours if fold(p.name.partition(", ")[2]).startswith(first)][:3]
    towns = {w for p in ours for w in fold(p.name.partition(", ")[0]).split()}
    telling = {w for w in words - towns if len(w) >= 3}
    rest = [
        p
        for p in efa
        if p not in exact
        and any(w in fold(p.name) for w in telling)
        and not (p.kind == "poi" and any(p.km_to(o) < SAME_KM for o in ours))
    ]
    return [*exact, *ours, *rest][:limit]
