"""Telegram: a reminder digest out, approval commands in (task 017).

What is sent is sanitized by construction: reminder counts, pending approvals by short
reference and section, and for profile sections the suggestion through `sanitize_text`.
Commands are accepted only from the configured user in the configured chat, not forwarded,
and at most MAX_COMMAND_AGE old; anything else is ignored and counted.
"""

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ConflictError, IntegrationError
from app.integrations.telegram.client import IncomingMessage, TelegramError, TelegramLink
from app.models.base import utc_now
from app.models.notification import Notification
from app.models.profile_optimizer import ProfileRecommendation
from app.models.telegram import TelegramState
from app.repositories import notifications_repository, profile_optimizer_repository
from app.repositories.profile_optimizer_repository import RecommendationFilters
from app.services import audit_service, profile_optimizer_service, profile_recommendation_service
from app.utils.sanitization import sanitize_text

DIGEST_WINDOW = timedelta(days=7)
MAX_COMMAND_AGE = timedelta(minutes=10)
CLOCK_SKEW = timedelta(minutes=1)
REF_LENGTH = 8
MAX_LISTED = 20
PREVIEW_LENGTH = 200
# The user's own profile wording; career memory may hold personal constraints: never sent.
PREVIEW_SECTIONS = ("headline", "key_skills", "verified_skill")
_REF = re.compile(r"^[0-9a-f-]{4,36}$")
_REMINDER_LABELS = {
    "follow_up_due": ("follow-up due", "follow-ups due"),
    "interview_upcoming": ("interview in the next 24 hours", "interviews in the next 24 hours"),
}
HELP = (
    "Commands:\n/pending - approvals waiting for you\n/approve <ref> - approve one\n"
    "/reject <ref> - reject one"
)


@dataclass(frozen=True)
class Status:
    configured: bool
    last_polled_at: datetime | None
    last_delivered_at: datetime | None


@dataclass(frozen=True)
class Delivery:
    sent: bool
    notifications: int


@dataclass(frozen=True)
class PollResult:
    received: int
    accepted: int
    ignored: int


def status(session: Session, link: TelegramLink | None) -> Status:
    state = session.scalar(select(TelegramState))
    return Status(
        configured=link is not None,
        last_polled_at=state.last_polled_at if state else None,
        last_delivered_at=state.last_delivered_at if state else None,
    )


def deliver_reminders(session: Session, link: TelegramLink | None) -> Delivery:
    """One digest of the unread reminders no digest has carried yet. Counts only."""
    link = _configured(link)
    notifications = notifications_repository.undelivered_to_telegram(
        session, utc_now() - DIGEST_WINDOW
    )
    if not notifications:
        return Delivery(sent=False, notifications=0)
    _send(link, _digest(notifications, len(_pending(session))))
    now = utc_now()
    for notification in notifications:
        notification.telegram_sent_at = now
    _state(session).last_delivered_at = now
    audit_service.record_event(
        session,
        "telegram.delivered",
        "Reminder digest sent to Telegram.",
        metadata={"notifications": len(notifications)},
    )
    session.commit()
    return Delivery(sent=True, notifications=len(notifications))


def poll(session: Session, link: TelegramLink | None) -> PollResult:
    """Handle new messages once each: the offset is committed before a command runs."""
    link = _configured(link)
    state = _state(session)
    try:
        messages = link.gateway.get_updates(state.update_offset)
    except TelegramError as exc:
        raise IntegrationError("telegram", exc.kind) from exc
    accepted, commands = 0, Counter[str]()
    for message in messages:
        state.update_offset = max(state.update_offset, message.update_id + 1)
        session.commit()
        if not _verified(message, link):
            continue
        accepted += 1
        command, reply = _handle(session, message.text)
        commands[command] += 1
        _send(link, reply)
    state.last_polled_at = utc_now()
    ignored = len(messages) - accepted
    audit_service.record_event(
        session,
        "telegram.polled",
        "Telegram messages handled.",
        metadata={
            "received": len(messages),
            "accepted": accepted,
            "ignored": ignored,
            "commands": dict(commands),
        },
    )
    session.commit()
    return PollResult(len(messages), accepted, ignored)


def _verified(message: IncomingMessage, link: TelegramLink) -> bool:
    return (
        message.chat_id == link.chat_id
        and message.sender_id == link.user_id
        and not message.forwarded
        and _is_recent(message.date)
    )


def _is_recent(unix_time: int) -> bool:
    """Sent in the last MAX_COMMAND_AGE (a minute of clock skew allowed): an old or replayed
    command is not acted on."""
    age = utc_now() - datetime.fromtimestamp(unix_time, tz=UTC)
    return -CLOCK_SKEW <= age <= MAX_COMMAND_AGE


def _handle(session: Session, text: str) -> tuple[str, str]:
    """(command name for the audit, reply). Unknown text gets the help."""
    parts = text.split()
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    handler = _COMMANDS.get(command)
    if handler is None:
        return "unknown", HELP
    return command.lstrip("/"), handler(session, parts[1:])


def _list_pending(session: Session, _: list[str]) -> str:
    pending = _pending(session)
    if not pending:
        return "No approvals are waiting."
    lines = [_line(recommendation) for recommendation in pending[:MAX_LISTED]]
    more = len(pending) - MAX_LISTED
    if more > 0:
        lines.append(f"...and {more} more in the app.")
    return "Waiting for approval:\n" + "\n".join(lines)


def _line(recommendation: ProfileRecommendation) -> str:
    ref, section = recommendation.id[:REF_LENGTH], recommendation.section
    if section not in PREVIEW_SECTIONS:
        return f"{ref} {section}: open the app to review"
    return f"{ref} {section}: {sanitize_text(recommendation.suggested_content)[:PREVIEW_LENGTH]}"


def _approve(session: Session, args: list[str]) -> str:
    return _decide(session, args, profile_optimizer_service.approve, "approved")


def _reject(session: Session, args: list[str]) -> str:
    return _decide(session, args, profile_optimizer_service.reject, "rejected")


def _decide(session: Session, args: list[str], decide: Callable[..., object], verb: str) -> str:
    ref = args[0].lower() if args else ""
    if not _REF.match(ref):
        return "Give the reference from /pending, e.g. /approve 1a2b3c4d."
    matches = [r for r in _pending(session) if r.id.startswith(ref)]
    if len(matches) != 1:
        return "No single pending approval has that reference. Send /pending."
    try:
        decide(session, matches[0].id, decided_by="telegram")
    except AppError as exc:
        session.rollback()
        return f"Not {verb}: {exc.message}"
    return f"{matches[0].section} {verb}."


_COMMANDS: dict[str, Callable[[Session, list[str]], str]] = {
    "/pending": _list_pending,
    "/approve": _approve,
    "/reject": _reject,
    "/help": lambda _session, _args: HELP,
    "/start": lambda _session, _args: HELP,
}


def _digest(notifications: Sequence[Notification], pending: int) -> str:
    counts = Counter(notification.notification_type for notification in notifications)
    parts = []
    for notification_type, count in sorted(counts.items()):
        singular, plural = _REMINDER_LABELS.get(notification_type, ("reminder", "reminders"))
        parts.append(f"{count} {singular if count == 1 else plural}")
    text = "Career reminders: " + ", ".join(parts) + ". Open the app for details."
    if pending:
        text += f"\n{pending} approval(s) waiting: send /pending."
    return text


def _pending(session: Session) -> Sequence[ProfileRecommendation]:
    profile_recommendation_service.expire_stale(session)
    return profile_optimizer_repository.search(
        session, RecommendationFilters(status="pending"), 0, 1000
    )


def _send(link: TelegramLink, text: str) -> None:
    try:
        link.gateway.send_message(link.chat_id, text)
    except TelegramError as exc:
        raise IntegrationError("telegram", exc.kind) from exc


def _state(session: Session) -> TelegramState:
    state = session.scalar(select(TelegramState))
    if state is None:
        state = TelegramState()
        session.add(state)
        session.flush()
    return state


def _configured(link: TelegramLink | None) -> TelegramLink:
    if link is None:
        raise ConflictError(
            "Telegram is not configured: set TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and "
            "TELEGRAM_USER_ID in .env."
        )
    return link
