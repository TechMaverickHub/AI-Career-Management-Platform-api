"""Actions a recruiter's message asks of the user, found by local rules.

Deterministic on purpose: interaction messages are private conversations and are never sent
to an LLM provider (CLAUDE.md). Each action type is found at most once (its first matching
sentence); a due date is read from that same sentence, relative to the interaction's date.
"""

import re
from datetime import date, timedelta
from typing import Any

ACTION_TYPES = ("send_resume", "schedule_call", "share_details", "apply", "follow_up")
MAX_EVIDENCE_LENGTH = 200

_PATTERNS: dict[str, re.Pattern[str]] = {
    "send_resume": re.compile(
        r"\b(send|share|forward|mail|email)\b[^.?!]{0,30}\b(resume|cv|profile)\b", re.I
    ),
    "schedule_call": re.compile(
        r"\b(schedule|set up|arrange|book|available for|free for|slot for)\b[^.?!]{0,30}"
        r"\b(call|chat|meeting|discussion|interview)\b",
        re.I,
    ),
    "share_details": re.compile(
        r"\b(current|expected)\s+(ctc|salary|compensation)\b|\bnotice period\b", re.I
    ),
    "apply": re.compile(r"\bapply\b[^.?!]{0,30}\b(link|portal|online|here)\b", re.I),
    "follow_up": re.compile(
        r"\b(get back|revert|follow up|circle back|let me know|confirm)\b", re.I
    ),
}
_SENTENCE = re.compile(r"[^.?!\n]+[.?!]?")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_SAME_DAY = re.compile(r"\b(today|tonight|eod|end of (the )?day)\b", re.I)
_TOMORROW = re.compile(r"\btomorrow\b", re.I)
_NEXT_WEEK = re.compile(r"\bnext week\b", re.I)
_WEEKDAY = re.compile(r"\b(" + "|".join(_WEEKDAYS) + r")\b", re.I)
_MONTH = "(" + "|".join(_MONTHS) + r")[a-z]*"
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH}\b", re.I)
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)


def extract(message: str | None, on: date) -> list[dict[str, Any]]:
    """`[{type, due_date (ISO) | None, evidence}]` in ACTION_TYPES order."""
    if not message:
        return []
    sentences = [" ".join(s.split()) for s in _SENTENCE.findall(message)]
    actions = []
    for action_type in ACTION_TYPES:
        sentence = next((s for s in sentences if _PATTERNS[action_type].search(s)), None)
        if sentence is None:
            continue
        due = due_date(sentence, on)
        actions.append(
            {
                "type": action_type,
                "due_date": due.isoformat() if due else None,
                "evidence": sentence[:MAX_EVIDENCE_LENGTH],
            }
        )
    return actions


def due_date(sentence: str, on: date) -> date | None:
    """The first date the sentence names, relative to `on`; None if it names none."""
    if _SAME_DAY.search(sentence):
        return on
    if _TOMORROW.search(sentence):
        return on + timedelta(days=1)
    if _NEXT_WEEK.search(sentence):
        return on + timedelta(days=7)
    if weekday := _WEEKDAY.search(sentence):
        ahead = (_WEEKDAYS.index(weekday.group(1).lower()) - on.weekday()) % 7
        return on + timedelta(days=ahead or 7)  # "by Friday" said on a Friday: next week's
    return _calendar_date(sentence, on)


def _calendar_date(sentence: str, on: date) -> date | None:
    if found := _DAY_MONTH.search(sentence):
        day, month = int(found.group(1)), found.group(2)
    elif found := _MONTH_DAY.search(sentence):
        month, day = found.group(1), int(found.group(2))
    else:
        return None
    month_number = _MONTHS.index(month[:3].lower()) + 1
    for year in (on.year, on.year + 1):  # a date already past means next year's
        try:
            candidate = date(year, month_number, day)
        except ValueError:  # "31 Feb": not a date
            return None
        if candidate >= on:
            return candidate
    return None
