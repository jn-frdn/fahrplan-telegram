"""Minimal Telegram Bot API client (long polling, plain text messages).

The bot token is part of every request URL, so errors raised here never include the
URL or the underlying httpx exception text, and httpx request logging stays off
(see cli.main).
"""

import json
from dataclasses import dataclass
from typing import Any

import httpx

from fahrplanbot.httpbase import HttpClient

API_BASE = "https://api.telegram.org"
POLL_TIMEOUT = 30  # seconds a getUpdates call may wait for new messages
MAX_MESSAGE_LENGTH = 4096
MAX_CALLBACK_DATA = 64  # bytes
LIVE = "live:"

# An inline keyboard: rows of (label, callback data). Data starting with https:// makes
# a link button instead; ``LIVE`` plus a text puts "@bot text" into the text field (live.py).
Keyboard = list[list[tuple[str, str]]]


def markup(keyboard: Keyboard | None) -> dict[str, Any]:
    if keyboard is None:
        return {"inline_keyboard": []}
    rows = []
    for row in keyboard:
        buttons = []
        for label, data in row:
            if data.startswith("https://"):
                buttons.append({"text": label, "url": data})
            elif data.startswith(LIVE):
                start = data.removeprefix(LIVE)
                buttons.append({"text": label, "switch_inline_query_current_chat": start})
            else:
                if len(data.encode()) > MAX_CALLBACK_DATA:
                    raise ValueError(f"callback data too long: {data!r}")
                buttons.append({"text": label, "callback_data": data})
        rows.append(buttons)
    return {"inline_keyboard": rows}


@dataclass(frozen=True, slots=True)
class Picture:
    jpeg: bytes
    caption: str


class TelegramError(RuntimeError):
    """A Bot API call failed. The message is safe to log."""


class TelegramClient(HttpClient):
    def __init__(self, token: str, *, timeout: float = 30) -> None:
        self._http = httpx.Client(
            base_url=f"{API_BASE}/bot{token}/",
            timeout=httpx.Timeout(timeout, read=POLL_TIMEOUT + 15),
            transport=httpx.HTTPTransport(retries=3),
        )

    def _call(self, method: str, files: dict[str, Any] | None = None, **params: Any) -> Any:
        try:
            if files:
                data = {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
                response = self._http.post(method, data=data, files=files)
            else:
                response = self._http.post(method, json=params)
        except httpx.HTTPError as e:
            # `from None`: the chained exception would carry the URL with the token.
            raise TelegramError(f"{method}: {type(e).__name__}") from None
        try:
            data = response.json()
        except ValueError:
            raise TelegramError(f"{method}: HTTP {response.status_code}") from None
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', response.status_code)}")
        return data["result"]

    def get_updates(self, offset: int | None, timeout: int = POLL_TIMEOUT) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query", "inline_query"],
        }
        if offset is not None:
            params["offset"] = offset
        result: list[dict[str, Any]] = self._call("getUpdates", **params)
        return result

    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, *, silent: bool = False
    ) -> int:
        """Send a message; returns its message ID. ``silent``: no notification sound."""
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        if keyboard is not None:
            params["reply_markup"] = markup(keyboard)
        if silent:
            params["disable_notification"] = True
        result: dict[str, Any] = self._call("sendMessage", **params)
        return int(result["message_id"])

    def show_picture(
        self,
        chat_id: int,
        message_id: int | None,
        picture: Picture,
        text: str,
        keyboard: Keyboard | None = None,
    ) -> int:
        """One message with a picture above the text (a "rich message", which has room for more
        text than a photo's caption): sent, or ``message_id`` changed into it. Returns its ID."""
        photo = {"type": "photo", "media": "attach://picture"}
        blocks: list[dict[str, Any]] = [
            {"type": "photo", "photo": photo, "caption": {"text": picture.caption}},
            {"type": "paragraph", "text": "\u00a0"},  # an empty line
            *({"type": "paragraph", "text": part} for part in text.split("\n\n") if part),
        ]
        params: dict[str, Any] = {
            "chat_id": chat_id,
            "rich_message": {"blocks": blocks, "skip_entity_detection": True},
            "reply_markup": markup(keyboard),
        }
        if message_id is not None:
            params["message_id"] = message_id
        try:
            result: dict[str, Any] = self._call(
                "sendRichMessage" if message_id is None else "editMessageText",
                files={"picture": ("map.jpg", picture.jpeg, "image/jpeg")},
                **params,
            )
        except TelegramError as e:
            if message_id is not None and "message is not modified" in str(e):
                return message_id
            raise
        return int(result["message_id"])

    def send_reply_keyboard(
        self, chat_id: int, text: str, rows: list[list[dict[str, Any]]] | None
    ) -> int:
        """A message with keyboard buttons under the text field (e.g. ``{"text": "📍",
        "request_location": True}``), or, with None, one that removes such a keyboard."""
        reply_markup: dict[str, Any] = (
            {"keyboard": rows, "resize_keyboard": True, "one_time_keyboard": True}
            if rows
            else {"remove_keyboard": True}
        )
        result: dict[str, Any] = self._call(
            "sendMessage", chat_id=chat_id, text=text, reply_markup=reply_markup
        )
        return int(result["message_id"])

    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None:
        """Replace a message's text and buttons (no keyboard removes the buttons)."""
        try:
            self._call(
                "editMessageText",
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=markup(keyboard),
                link_preview_options={"is_disabled": True},
            )
        except TelegramError as e:
            if "message is not modified" not in str(e):
                raise

    def delete_message(self, chat_id: int, message_id: int) -> None:
        """Delete a message (Telegram allows it for 48 hours after sending)."""
        self._call("deleteMessage", chat_id=chat_id, message_id=message_id)

    def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        """Acknowledge a button press (stops the spinner; ``text`` shows as a toast)."""
        params: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            params["text"] = text
        self._call("answerCallbackQuery", **params)

    def inline_mode(self) -> bool:
        """Whether inline mode is switched on for the bot (at @BotFather)."""
        return bool(self._call("getMe").get("supports_inline_queries"))

    def answer_inline(
        self,
        query_id: str,
        results: list[dict[str, Any]],
        *,
        cache: int = 0,
        button: tuple[str, str] | None = None,
    ) -> None:
        """The list above the text field. ``button`` (label, /start parameter) opens the chat
        with the bot."""
        params: dict[str, Any] = {
            "inline_query_id": query_id,
            "results": results,
            "cache_time": cache,
            "is_personal": True,
        }
        if button is not None:
            params["button"] = {"text": button[0], "start_parameter": button[1]}
        self._call("answerInlineQuery", **params)

    def chat_name(self, chat_id: int) -> str:
        """A person's current Telegram name, looked up live (the bot stores no names)."""
        chat: dict[str, Any] = self._call("getChat", chat_id=chat_id)
        name = " ".join(str(chat.get(k) or "") for k in ("first_name", "last_name")).strip()
        if chat.get("username"):
            name += f" (@{chat['username']})"
        return name or str(chat_id)

    def set_commands(self, commands: dict[str, str], language: str | None = None) -> None:
        params: dict[str, Any] = {
            "commands": [{"command": c, "description": d} for c, d in commands.items()]
        }
        if language:
            params["language_code"] = language
        self._call("setMyCommands", **params)

    def set_description(self, text: str, short: str, language: str | None = None) -> None:
        """The text at the top of the chat (``text``; "" for none) and on the profile page."""
        which: dict[str, Any] = {"language_code": language} if language else {}
        self._call("setMyDescription", description=text, **which)
        self._call("setMyShortDescription", short_description=short, **which)

    def set_photo(self, jpeg: bytes) -> None:
        self._call(
            "setMyProfilePhoto",
            files={"picture": ("profile.jpg", jpeg, "image/jpeg")},
            photo={"type": "static", "photo": "attach://picture"},
        )
