import pytest

from app.utils.deduplication import fingerprint, normalise_text, normalise_url

CANONICAL = "https://jobs.example.com/view/123?a=1&b=2"


@pytest.mark.parametrize(
    "url",
    [
        CANONICAL,
        "HTTPS://Jobs.Example.com/view/123?b=2&a=1",
        "https://jobs.example.com/view/123/?a=1&b=2#apply",
        "https://jobs.example.com/view/123?a=1&utm_source=x&b=2&utm_medium=y&gclid=z",
        "  https://jobs.example.com/view/123?a=1&b=2  ",
    ],
    ids=["canonical", "case-and-order", "slash-and-fragment", "tracking", "whitespace"],
)
def test_url_variants_of_one_listing_normalise_equal(url: str) -> None:
    assert normalise_url(url) == CANONICAL


def test_different_listings_stay_different() -> None:
    assert normalise_url("https://jobs.example.com/view/124") != normalise_url(CANONICAL)
    # Path case can matter on the server, so it is kept.
    assert normalise_url("https://x.com/Job/A") != normalise_url("https://x.com/job/a")


def test_text_normalisation_collapses_whitespace_and_case() -> None:
    assert normalise_text("  Acme\tCorp \n Ltd ") == "acme corp ltd"


def test_fingerprint_ignores_case_and_spacing_but_not_content() -> None:
    base = fingerprint("Acme", "AI Engineer", "Build RAG systems.")

    assert fingerprint("ACME", "ai  engineer", "Build RAG\nsystems.") == base
    assert fingerprint("Acme", "AI Engineer", "Build agents.") != base
    # Field boundaries matter: moving a word between fields is a different listing.
    assert fingerprint("Acme AI", "Engineer", "Build RAG systems.") != base
