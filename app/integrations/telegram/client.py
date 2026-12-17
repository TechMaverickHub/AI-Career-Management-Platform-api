"""Telegram Bot API client (https://core.telegram.org/bots/api): sendMessage and getUpdates.

The bot token is part of the URL path, so it must never be logged: errors carry fixed text
only, and httpx's own request log (which prints URLs) is raised to WARNING in
`app.core.logging`.
"""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings

API_URL = "https://api.telegram.org"
TIMEOUT_SECONDS = 20.0
# Telegram's limit for one message.
MAX_MESSAGE_LENGTH = 4096

ErrorKind = Literal["unauthorized", "rate_limited", "rejected", "unavailable", "malformed"]


class TelegramError(Exception):
    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


@dataclass(frozen=True)
class IncomingMessage:
    update_id: int
    chat_id: int | None
    sender_id: int | None
    date: int  # Unix time
    text: str
    forwarded: bool


class TelegramGateway(Protocol):
    def send_message(self, chat_id: int, text: str) -> None: ...

    def get_updates(self, offset: int) -> list[IncomingMessage]: ...


class TelegramClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            base_url=f"{API_URL}/bot{token}/",
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            follow_redirects=False,
        )

    def send_message(self, chat_id: int, text: str) -> None:
        self._call("sendMessage", {"chat_id": chat_id, "text": text[:MAX_MESSAGE_LENGTH]})

    def get_updates(self, offset: int) -> list[IncomingMessage]:
        """New updates from `offset` on. Updates that are not messages still advance it."""
        body = {"offset": offset, "timeout": 0, "allowed_updates": ["message"]}
        result = self._call("getUpdates", body)
        if not isinstance(result, list):
            raise TelegramError("malformed", "Telegram's reply had no update list.")
        return [_message(update) for update in result if isinstance(update, dict)]

    def _call(self, method: str, body: dict[str, Any]) -> Any:
        try:
            response = self._client.post(method, json=body)
        except httpx.HTTPError:
            # `from None`: the httpx error carries the request, whose URL holds the bot token;
            # a chained traceback in a log would print it (security review, 020).
            raise TelegramError("unavailable", "Telegram could not be reached.") from None
        try:
            payload = response.json()
        except ValueError as exc:
            raise TelegramError("malformed", "Telegram's reply was not JSON.") from exc
        if isinstance(payload, dict) and payload.get("ok") is True:
            return payload.get("result")
        raise TelegramError(
            _kind(response.status_code), f"Telegram answered {response.status_code}."
        )


def _kind(status_code: int) -> ErrorKind:
    if status_code in (401, 404):  # a wrong token is 401 or 404
        return "unauthorized"
    if status_code == 429:
        return "rate_limited"
    if 400 <= status_code < 500:
        return "rejected"
    return "unavailable"


def _message(update: dict[str, Any]) -> IncomingMessage:
    message = update.get("message") if isinstance(update.get("message"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    sender = message.get("from") if isinstance(message.get("from"), dict) else {}
    return IncomingMessage(
        update_id=int(update.get("update_id", 0)),
        chat_id=chat.get("id") if isinstance(chat.get("id"), int) else None,
        sender_id=sender.get("id") if isinstance(sender.get("id"), int) else None,
        date=int(message.get("date") or 0),
        text=str(message.get("text") or ""),
        forwarded="forward_origin" in message or "forward_date" in message,
    )


@dataclass(frozen=True)
class TelegramLink:
    """A configured bot and the one chat and user it serves."""

    gateway: TelegramGateway
    chat_id: int
    user_id: int


def build_telegram(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> TelegramLink | None:
    """None unless the token, chat id and user id are all set."""
    token = settings.telegram_bot_token
    if token is None or settings.telegram_chat_id is None or settings.telegram_user_id is None:
        return None
    client = TelegramClient(token.get_secret_value(), transport)
    return TelegramLink(client, settings.telegram_chat_id, settings.telegram_user_id)
