import pytest

from fahrplanbot.labels import BUTTON, place_name, spot_label


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("Bielefeld, Jahnplatz", "Jahnplatz, Bielefeld"),
        ("Testdorf, Lange Musterallee 12", "Lange Musterallee 12, Testdorf"),
        ("Musterstadt, Breite Musterstraße 200", "Breite Musterstraße 200, Musters…"),
        ("Musterstadt, Sehr Breite Musterstraße 200", "Sehr Breite Musterstraße 200"),
        ("X, Johann-Sebastian-Mustermann-Straße 112a", "Johann-Sebastian-Musterm…aße 112a"),
        ("Paderborn, Paderborn Hbf", "Paderborn Hbf"),
        ("Münster (Westf), Münster Hbf", "Münster Hbf"),
        ("Testdorf, Testdorfer Straße 5", "Testdorfer Straße 5, Testdorf"),
        ("Musterstadt, MU-Musterwede, Breite Musterstraße", "Breite Musterstraße, Musterstadt…"),
        ("Zoo", "Zoo"),
        ("Testdorf, Neuer Zoo Testdorf", "Neuer Zoo Testdorf"),
        ("Testdorf, Dom-Apotheke (Lange Musterstraßen)", "Dom-Apotheke (Lange Musterstraß…)"),
        ("Testdorf, Apotheke am alten Markt (Lange Musterallee)", "Apotheke am alten Markt"),
    ],
)
def test_street_and_number_first(name: str, label: str) -> None:
    short = place_name(name)
    assert len(short) <= BUTTON
    assert short == label


def test_labels_people_chose_stay() -> None:
    place = {"name": "Testdorf, Lange Musterallee 12", "kind": "singlehouse"}
    assert spot_label({"label": "Oma, hinten", "place": place}) == "Oma, hinten"
    assert (
        spot_label({"label": "📍 Testdorf, Lange Musterallee 12", "place": place})
        == "📍 Lange Musterallee 12, Testdorf"
    )
    # saved cut off by an older version
    assert (
        spot_label({"label": "Testdorf, Lange Muster…", "place": place})
        == "Lange Musterallee 12, Testdorf"
    )
    link = {"name": "Cafe, Musterweg 3", "kind": "coord"}
    assert spot_label({"label": "📍 Cafe, Musterweg 3", "place": link}) == "📍 Cafe, Musterweg 3"
