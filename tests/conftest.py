from pathlib import Path

import pytest

from fahrplanbot.store import Store
from tests.helpers import Clock, FakeTransit, Screen


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "bot.sqlite3")


@pytest.fixture
def transit() -> FakeTransit:
    return FakeTransit()


@pytest.fixture
def screen() -> Screen:
    return Screen()


@pytest.fixture
def clock() -> Clock:
    return Clock()
