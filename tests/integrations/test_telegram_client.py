"""Telegram Bot API client against httpx.MockTransport: no network."""

import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from app.core.logging import configure_logging
from app.integrations.telegram.client import TelegramClient, TelegramError, build_telegram
from tests.conftest import make_settings

TOKEN = "123456:test-token"


def _client(handler, seen: list[httpx.Request] | None = None) -> TelegramClient:
    def record(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return handler(request)

    return TelegramClient(TOKEN, httpx.MockTransport(record))


def test_send_message_posts_to_the_bot_method() -> None:
    seen: list[httpx.Request] = []
    client = _client(lambda _: httpx.Response(200, json={"ok": True, "result": {}}), seen)

    client.send_message(42, "x" * 5000)

    assert str(seen[0].url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    body = json.loads(seen[0].content)
    assert body["chat_id"] == 42
    assert len(body["text"]) == 4096  # Telegram's message limit


def test_get_updates_maps_messages() -> None:
    updates = [
        {
            "update_id": 7,
            "message": {
                "date": 1700000000,
                "chat": {"id": 42, "type": "private"},
                "from": {"id": 99},
                "text": "/pending",
            },
        },
        {"update_id": 8, "message": {"date": 1, "forward_origin": {}, "chat": {"id": 42}}},
        {"update_id": 9, "edited_message": {}},
    ]
    seen: list[httpx.Request] = []
    client = _client(lambda _: httpx.Response(200, json={"ok": True, "result": updates}), seen)

    messages = client.get_updates(7)

    assert json.loads(seen[0].content) == {
        "offset": 7,
        "timeout": 0,
        "allowed_updates": ["message"],
    }
    first, forwarded, other = messages
    assert (first.update_id, first.chat_id, first.sender_id, first.text) == (7, 42, 99, "/pending")
    assert not first.forwarded
    assert forwarded.forwarded and forwarded.sender_id is None
    assert (other.update_id, other.chat_id, other.text) == (9, None, "")


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(401, json={"ok": False, "error_code": 401}), "unauthorized"),
        (httpx.Response(404, json={"ok": False, "error_code": 404}), "unauthorized"),
        (httpx.Response(429, json={"ok": False, "error_code": 429}), "rate_limited"),
        (httpx.Response(400, json={"ok": False, "error_code": 400}), "rejected"),
        (httpx.Response(502, json={"ok": False}), "unavailable"),
        (httpx.Response(200, text="<html>"), "malformed"),
    ],
)
def test_errors_are_translated_without_the_token(response: httpx.Response, kind: str) -> None:
    with pytest.raises(TelegramError) as caught:
        _client(lambda _: response).send_message(1, "hi")

    assert caught.value.kind == kind
    assert TOKEN not in str(caught.value)


def test_a_connection_failure_is_unavailable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(TelegramError) as caught:
        _client(fail).get_updates(0)

    assert caught.value.kind == "unavailable"
    assert TOKEN not in str(caught.value)


def test_a_non_list_result_is_malformed() -> None:
    with pytest.raises(TelegramError) as caught:
        _client(lambda _: httpx.Response(200, json={"ok": True, "result": {}})).get_updates(0)

    assert caught.value.kind == "malformed"


def test_configured_only_with_token_chat_and_user() -> None:
    full = {"telegram_bot_token": SecretStr(TOKEN), "telegram_chat_id": 1, "telegram_user_id": 2}

    assert build_telegram(make_settings(**full)) is not None
    for missing in full:
        assert build_telegram(make_settings(**{**full, missing: None})) is None


def test_httpx_request_urls_are_not_logged() -> None:
    configure_logging("INFO")

    assert logging.getLogger("httpx").getEffectiveLevel() == logging.WARNING
