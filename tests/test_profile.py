import json

import httpx

from fahrplanbot.profile import MAX_SHORT, PHOTO, SHORT
from fahrplanbot.texts import TEXTS
from tests.test_telegram import client


def test_texts_fit_in_every_language() -> None:
    assert SHORT.keys() == TEXTS.keys()
    # Telegram may count an emoji as two characters
    assert all(len(t.encode("utf-16-le")) // 2 <= MAX_SHORT for t in SHORT.values())


def test_requests() -> None:
    seen: list[httpx.Request] = []
    telegram = client([{"ok": True, "result": True}] * 5, seen)
    telegram.set_description("long", "short")
    telegram.set_description("long", "short", "el")
    telegram.set_photo(PHOTO.read_bytes())
    assert [json.loads(r.content) for r in seen[:4]] == [
        {"description": "long"},
        {"short_description": "short"},
        {"description": "long", "language_code": "el"},
        {"short_description": "short", "language_code": "el"},
    ]
    assert seen[4].url.path == "/setMyProfilePhoto"
    assert b'"photo": "attach://picture"' in seen[4].content
    assert PHOTO.read_bytes() in seen[4].content
