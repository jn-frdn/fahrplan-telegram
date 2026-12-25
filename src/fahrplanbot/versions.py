"""Which timetable client a person has: ``efa`` (transit.py) or ``service`` (service.py).

``TIMETABLE`` says it for everybody. The admin can pick the other one for themselves in ⚙️
Settings, to try it before everybody gets it. Without a service everybody has ``efa``.

An error of one is never answered by the other. A connection found by the service carries
its ``ref`` and is looked up there, whatever the person has picked since (reminders.py).
"""

from collections.abc import Callable
from typing import Literal, get_args

Version = Literal["efa", "service"]
VERSIONS: tuple[Version, ...] = get_args(Version)
VERSION_KEY = "version"  # meta: what the admin picked


class Versions[T]:
    def __init__(
        self,
        efa: T,
        service: T | None = None,
        *,
        standard: Version = "efa",
        picked: Callable[[int], str | None] = lambda _: None,
    ) -> None:
        self._efa = efa
        self._service = service
        self._standard = standard
        self._picked = picked

    @property
    def two(self) -> bool:
        """Whether there is anything to choose."""
        return self._service is not None

    def name(self, user: int) -> Version:
        if self._service is None:
            return "efa"
        picked = self._picked(user)
        return next((v for v in VERSIONS if v == picked), self._standard)

    def of(self, user: int) -> T:
        if self._service is not None and self.name(user) == "service":
            return self._service
        return self._efa
