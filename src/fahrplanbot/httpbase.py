"""Shared base for the HTTP clients: one ``httpx.Client`` in ``_http``, closed on exit."""

from types import TracebackType
from typing import Self

import httpx

USER_AGENT = "fahrplan-bot"


class HttpClient:
    _http: httpx.Client

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()
