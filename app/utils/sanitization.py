"""The single gate for free text that may leave the machine (snapshots, LLMs, GitHub).

Masks contact details that regular expressions can find reliably: emails, URLs and phone
numbers. It is a floor, not a guarantee: names and addresses are not detected.
"""

import re

EMAIL_MASK = "[email]"
URL_MASK = "[url]"
PHONE_MASK = "[phone]"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
# A digit, then at least nine more, each after up to two separators (as in "(080) 4123").
# Ten digits is the shortest phone number (Indian mobile); years and salaries are shorter.
_PHONE = re.compile(r"\+?\(?\d(?:[\s.\-()]{0,2}\d){9,}")


def sanitize_text(text: str) -> str:
    """Return `text` with emails, URLs and phone numbers replaced by fixed masks."""
    # Emails first: an email domain would otherwise be read as part of a URL.
    masked = _EMAIL.sub(EMAIL_MASK, text)
    masked = _URL.sub(URL_MASK, masked)
    return _PHONE.sub(PHONE_MASK, masked)
