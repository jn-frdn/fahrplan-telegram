"""Keeps each chat short: one live screen.

Kinds of messages (table ``sent``: IDs only, never texts):

- ``SCREEN``: what the person is working with. A new screen deletes the previous one.
- ``ALERT``: a reminder (reminders.py). Stays next to the screen until the next one about the
  same trip or the trip's end.
- ``PROMPT``: the language question. Stays until it's answered or asked again.

Telegram lets a bot delete messages for 48 hours only, so ``sweep`` deletes them once
they're ``MAX_AGE`` old, and a screen older than ``RENEW_AGE`` is sent anew instead of
edited (``outdated``), so one in use doesn't vanish. A message that can't be deleted any
more is shrunk to a stub without buttons.
"""

import contextlib
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from fahrplanbot.store import Store
from fahrplanbot.telegram import Keyboard, TelegramError

log = logging.getLogger(__name__)

SCREEN = "screen"
PROMPT = "prompt"
ALERT = "alert"
RENEW_AGE = timedelta(hours=24)
MAX_AGE = timedelta(hours=46)  # Telegram's limit is 48; leaves room for downtime
STUB = "·"


class Messenger(Protocol):
    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None: ...
    def delete_message(self, chat_id: int, message_id: int) -> None: ...


class Tidy:
    def __init__(self, messenger: Messenger, store: Store, now: Callable[[], datetime]) -> None:
        self._messenger = messenger
        self._store = store
        self._now = now

    def add(self, user: int, message_id: int, kind: str = SCREEN) -> None:
        """Track a message next to the current screen."""
        self._store.track(user, message_id, kind, self._now())

    def show(self, user: int, message_id: int) -> None:
        """``message_id`` is the screen now: delete the previous one."""
        self.add(user, message_id)
        self.clear(user, SCREEN, keep=message_id)

    def clear(self, user: int, kind: str, keep: int | None = None) -> None:
        for sent in self._store.tracked(user):
            if sent.kind == kind and sent.message != keep:
                self._delete(user, sent.message)

    def tracks(self, user: int, message_id: int) -> bool:
        return any(s.message == message_id for s in self._store.tracked(user))

    def remove(self, user: int, message_id: int) -> None:
        if self.tracks(user, message_id):
            self._delete(user, message_id)

    def outdated(self, user: int, message_id: int) -> bool:
        old = self._now() - RENEW_AGE
        return any(s.message == message_id and s.at <= old for s in self._store.tracked(user))

    def drop_incoming(self, user: int, message_id: int) -> None:
        """Delete what the person sent, once it's handled."""
        try:
            self._messenger.delete_message(user, message_id)
        except TelegramError as e:
            log.info("Couldn't delete a handled message: %s", e)

    def sweep(self) -> None:
        """Delete messages before Telegram stops allowing it."""
        old = self._now() - MAX_AGE
        for sent in self._store.tracked():
            if sent.at <= old:
                self._delete(sent.user, sent.message)

    def _delete(self, user: int, message_id: int) -> None:
        try:
            self._messenger.delete_message(user, message_id)
        except TelegramError as e:
            reason = str(e)
            if "Bad Request" not in reason and "Forbidden" not in reason:
                log.info("Couldn't delete a message, trying again later: %s", e)
                return  # e.g. no connection: still tracked, so the next screen or sweep retries
            if "not found" not in reason:
                with contextlib.suppress(TelegramError):
                    self._messenger.edit_message(user, message_id, STUB)
        self._store.untrack(user, message_id)
