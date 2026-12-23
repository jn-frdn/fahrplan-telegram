import json
from email.parser import BytesParser
from email.policy import HTTP
from typing import Any

import httpx
import pytest

from fahrplanbot.telegram import Picture, TelegramClient, TelegramError


def client(answers: list[dict[str, Any]], seen: list[httpx.Request]) -> TelegramClient:
    def answer(request: httpx.Request) -> httpx.Response:
        request.read()
        seen.append(request)
        return httpx.Response(200, json=answers.pop(0))

    telegram = TelegramClient("123:token")
    telegram._http = httpx.Client(
        base_url="https://telegram.test/", transport=httpx.MockTransport(answer)
    )
    return telegram


def test_show_picture() -> None:
    seen: list[httpx.Request] = []
    same = {"ok": False, "description": "Bad Request: message is not modified"}
    bad = {"ok": False, "description": "Bad Request: chat not found"}
    ok = {"ok": True, "result": {"message_id": 7}}
    telegram = client([ok, ok, same, bad], seen)
    picture = Picture(b"jpeg", "Map 1")
    assert (
        telegram.show_picture(5, None, picture, "Title\nnow\n\n1. bus", [[("Menu", "menu")]]) == 7
    )
    assert telegram.show_picture(5, 7, picture, "x") == 7
    assert telegram.show_picture(5, 7, picture, "x") == 7
    with pytest.raises(TelegramError, match="chat not found"):
        telegram.show_picture(5, 7, picture, "x")
    assert [r.url.path for r in seen[:2]] == ["/sendRichMessage", "/editMessageText"]

    head = f"Content-Type: {seen[0].headers['content-type']}\r\n\r\n".encode()
    form = BytesParser(policy=HTTP).parsebytes(head + seen[0].content)
    fields: dict[Any, Any] = {
        part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
        for part in form.iter_parts()
    }
    assert fields["picture"] == b"jpeg"
    assert json.loads(fields["rich_message"])["blocks"] == [
        {
            "type": "photo",
            "photo": {"type": "photo", "media": "attach://picture"},
            "caption": {"text": "Map 1"},
        },
        {"type": "paragraph", "text": "\u00a0"},
        {"type": "paragraph", "text": "Title\nnow"},
        {"type": "paragraph", "text": "1. bus"},
    ]
    assert json.loads(fields["reply_markup"])["inline_keyboard"][0][0]["text"] == "Menu"
