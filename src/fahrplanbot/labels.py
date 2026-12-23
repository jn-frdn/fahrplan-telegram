"""Place names on buttons. A button has room for about 35 characters, and Telegram cuts off the
end, so the street with its number or the stop comes first and the town last so that
even "Musterstadt, Lange Musterstraße 200" can be told from its neighbours.
"""

from typing import Any

BUTTON = 33  # characters, next to one or two icons
TAIL = 8  # kept at the end when even the street is too long: its number
MIN_TOWN = 3  # a shorter piece of the town says nothing
ICONS = "🚏📍"


def shorten(text: str, limit: int = BUTTON) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def place_name(name: str, limit: int = BUTTON) -> str:
    """A server's "town, street or stop" for a button."""
    town, _, rest = name.partition(", ")
    if not rest:
        return shorten(name, limit)
    if f" {town.split(' (')[0].lower()} " in f" {rest.lower()} ":
        town = ""  # "Paderborn, Paderborn Hbf"
    if len(rest) > limit and ", " in rest:  # "Musterstadt, Ortsteil, Lange Musterstraße"
        town, _, rest = name.rpartition(", ")
    shop, bracket, street = rest.partition(" (")  # "Dom Apotheke (Bahnhofsvorplatz)"
    if len(rest) > limit and bracket and street.endswith(")"):
        room = limit - len(shop) - 3
        return f"{shop} ({street[: room - 1].rstrip()}…)" if room > TAIL else shorten(shop, limit)
    if len(rest) > limit:
        return f"{rest[: limit - 1 - TAIL].rstrip()}…{rest[-TAIL:].lstrip()}"
    room = limit - len(rest) - 2
    if len(town) <= room:
        return f"{rest}, {town}" if town else rest
    return f"{rest}, {town[: room - 1].rstrip()}…" if room > MIN_TOWN else rest


def spot_label(spot: dict[str, Any], limit: int = BUTTON) -> str:
    """The same for a place with a label ({"label", "place"}). A name the person chose, or one
    from a maps link, stays as it is."""
    label, place = str(spot["label"]), spot["place"]
    text = label.lstrip(ICONS + " ")
    icon = label[: len(label) - len(text)]
    name = str(place["name"])
    # Favourites saved by an early version were cut off
    same = text == name or (text.endswith("…") and name.startswith(text[:-1]))
    if same and place.get("kind") != "coord":
        return icon + place_name(name, limit)
    return icon + shorten(text, limit)
