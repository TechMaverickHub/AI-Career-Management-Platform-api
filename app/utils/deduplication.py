"""Keys that make the same listing compare equal: normalised URLs and text fingerprints."""

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Parameters that identify a click, not a listing.
_TRACKING_PARAMS = {"gclid", "fbclid", "ref", "src", "source", "trk", "trackingid"}
_WHITESPACE = re.compile(r"\s+")


def normalise_text(text: str) -> str:
    """Case-folded with whitespace collapsed: the comparison form of names and titles."""
    return _WHITESPACE.sub(" ", text).strip().casefold()


def normalise_url(url: str) -> str:
    """The same listing reached through different links gives the same string.

    Lower-cases scheme and host, drops the fragment, tracking parameters (`utm_*` and
    common click ids) and the trailing slash, and sorts the remaining query parameters.
    """
    parts = urlsplit(url.strip())
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
    )
    path = parts.path.rstrip("/") or ""
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def fingerprint(*fields: str) -> str:
    """SHA-256 of the normalised fields, so a JD pasted twice is recognised."""
    joined = "\x1f".join(normalise_text(field) for field in fields)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
