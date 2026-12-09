import pytest

from app.utils.sanitization import sanitize_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Mail me at jane.doe+jobs@example.co.in.", "Mail me at [email]."),
        ("See https://linkedin.com/in/jane-doe?x=1 now", "See [url] now"),
        ("Portfolio: www.janedoe.dev", "Portfolio: [url]"),
        ("Call +91 98765 43210 today", "Call [phone] today"),
        ("Call 9876543210", "Call [phone]"),
        ("Office (080) 4123-4567", "Office [phone]"),
        ("US: +1-415-555-0132", "US: [phone]"),
    ],
    ids=["email", "url", "www", "indian-mobile-spaced", "indian-mobile", "landline", "us"],
)
def test_contact_details_are_masked(text: str, expected: str) -> None:
    assert sanitize_text(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Lead a team of 12 by 2027",
        "Worked 2019-2024 at a fintech",
        "Target 45 LPA or 4500000 per year",
        "Python 3.12, FastAPI 0.166",
        "Released on 2024-01-15",
    ],
    ids=["small-numbers", "year-range", "salary", "versions", "date"],
)
def test_ordinary_numbers_are_left_alone(text: str) -> None:
    assert sanitize_text(text) == text
