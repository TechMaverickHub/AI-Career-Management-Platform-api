from dataclasses import replace

import pytest

from app.utils import scoring
from app.utils.scoring import MatchInput
from app.utils.skill_vocabulary import mentions, skills_in, user_skills_in

BASE = MatchInput(job_title="AI Engineer", job_description="Build things.")


# --- vocabulary ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "spelling", "found"),
    [
        ("We use Python daily", "python", True),
        ("Strong JavaScript skills", "Java", False),
        ("PostgreSQL and MySQL", "SQL", False),
        ("Write SQL and PL/SQL", "SQL", True),
        ("Modern C++ (C++17)", "C++", True),
        ("C# and .NET", "C#", True),
        ("Node.js services.", "Node.js", True),
        ("Python.", "Python", True),
        ("the rest of the team", "REST", False),
        ("Design REST APIs", "REST", True),
        ("react quickly to incidents", "React", False),
        ("React and TypeScript", "React", True),
    ],
)
def test_mentions_matches_whole_terms(text: str, spelling: str, found: bool) -> None:
    assert mentions(text, spelling) is found


def test_skills_in_finds_canonical_names_through_aliases() -> None:
    text = "Deploy on K8s with Postgres; RAG pipelines using LLMs."

    assert skills_in(text) == {"Kubernetes", "PostgreSQL", "RAG", "LLM"}


def test_user_skills_match_their_aliases_and_keep_the_users_spelling() -> None:
    text = "Experience with k8s and fastapi."

    found = user_skills_in(text, ["Kubernetes", "FastAPI", "Haskell", "kubernetes"])

    assert found == {"kubernetes": "Kubernetes", "fastapi": "FastAPI"}


# --- factors ------------------------------------------------------------------------------


def test_technical_fit_is_the_share_of_named_skills_the_user_has() -> None:
    data = replace(
        BASE,
        job_description="Python, FastAPI, Docker and Kubernetes. Bonus: Erlang.",
        skills=("python", "FastAPI", "Erlang", "Terraform"),
    )

    matched, missing = scoring.skill_overlap(data)

    assert matched == ["Erlang", "FastAPI", "python"]  # the user's own skills count too
    assert missing == ["Docker", "Kubernetes"]
    assert scoring.technical_fit(data) == scoring.FactorResult(60)


def test_technical_fit_is_neutral_when_no_skill_is_named() -> None:
    data = replace(BASE, job_description="A great team.", skills=("Python",))

    assert scoring.technical_fit(data) == scoring.FactorResult(50, "no_skills_detected")


@pytest.mark.parametrize(
    ("years", "low", "high", "expected"),
    [
        (4.0, 3.0, 6.0, 100),
        (4.0, 3.0, None, 100),
        (4.0, None, 5.0, 100),
        (2.0, 3.0, 6.0, 75),
        (1.5, 3.0, 6.0, 63),  # 62.5 rounds half up
        (0.0, 5.0, None, 0),
        (8.0, 3.0, 6.0, 80),
        (20.0, 3.0, 6.0, 50),
    ],
)
def test_experience_fit(years: float, low: float | None, high: float | None, expected: int) -> None:
    data = replace(BASE, experience_years=years, experience_min=low, experience_max=high)

    assert scoring.experience_fit(data).score == expected


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (replace(BASE, experience_min=2.0), "profile_experience_missing"),
        (replace(BASE, experience_years=3.0), "job_experience_missing"),
    ],
)
def test_experience_fit_is_neutral_without_data(data: MatchInput, reason: str) -> None:
    assert scoring.experience_fit(data) == scoring.FactorResult(50, reason)


@pytest.mark.parametrize(
    ("title", "roles", "expected"),
    [
        ("Senior AI/ML Engineer", ("AI Engineer",), 100),
        ("Backend Engineer", ("AI Engineer", "Backend Developer"), 50),
        ("Head of Data", ("Data Scientist",), 50),
        ("Sales Manager", ("AI Engineer",), 0),
        ("Machine Learning Engineer", ("machine learning engineer",), 100),
    ],
)
def test_role_relevance(title: str, roles: tuple[str, ...], expected: int) -> None:
    data = replace(BASE, job_title=title, target_roles=roles)

    assert scoring.role_relevance(data).score == expected


def test_role_relevance_is_neutral_without_target_roles() -> None:
    assert scoring.role_relevance(BASE) == scoring.FactorResult(50, "profile_roles_missing")


@pytest.mark.parametrize(
    ("location", "preferred", "expected"),
    [
        ("Bengaluru, Karnataka", ("bengaluru",), 100),
        ("Remote (India)", ("Pune", "Remote"), 100),
        ("Pune", ("Pune, Maharashtra",), 100),
        ("Hyderabad", ("Pune", "Remote"), 0),
    ],
)
def test_location_fit(location: str, preferred: tuple[str, ...], expected: int) -> None:
    data = replace(BASE, job_location=location, preferred_locations=preferred)

    assert scoring.location_fit(data).score == expected


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (replace(BASE, preferred_locations=("Pune",)), "job_location_missing"),
        (replace(BASE, job_location="Pune"), "profile_locations_missing"),
    ],
)
def test_location_fit_is_neutral_without_data(data: MatchInput, reason: str) -> None:
    assert scoring.location_fit(data) == scoring.FactorResult(50, reason)


@pytest.mark.parametrize(
    ("low", "high", "kind", "expected_salary", "expected"),
    [
        (2_000_000, 3_000_000, "annual", 2_500_000, 100),
        (1_000_000, 2_000_000, "annual", 2_500_000, 80),
        (1_500_000, None, "annual", 3_000_000, 50),
        (150_000, 200_000, "monthly", 2_000_000, 100),
        (100_000, None, "monthly", 2_400_000, 50),
        (500_000, None, "annual", 0, 100),
    ],
)
def test_salary_fit(
    low: int, high: int | None, kind: str, expected_salary: int, expected: int
) -> None:
    data = replace(
        BASE, salary_min=low, salary_max=high, salary_type=kind, expected_salary=expected_salary
    )

    assert scoring.salary_fit(data).score == expected


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (replace(BASE, expected_salary=2_000_000), "job_salary_missing"),
        (replace(BASE, salary_min=1, salary_type="annual"), "profile_salary_missing"),
    ],
)
def test_salary_fit_is_neutral_without_data(data: MatchInput, reason: str) -> None:
    assert scoring.salary_fit(data) == scoring.FactorResult(50, reason)


@pytest.mark.parametrize(
    ("credibility", "watchlist", "expected"),
    [
        ("verified", "none", scoring.FactorResult(100)),
        ("unknown", "watching", scoring.FactorResult(50, "company_unverified")),
        ("suspicious", "none", scoring.FactorResult(0)),
        ("verified", "excluded", scoring.FactorResult(0)),
    ],
)
def test_company_quality(credibility: str, watchlist: str, expected: scoring.FactorResult) -> None:
    data = replace(BASE, company_credibility=credibility, company_watchlist=watchlist)

    assert scoring.company_quality(data) == expected


# --- the model ----------------------------------------------------------------------------


def test_weights_cover_every_factor_and_sum_to_one() -> None:
    weights = scoring.SCORING_MODEL.weights

    assert set(weights) == set(scoring.FACTORS)
    assert sum(weights.values()) == 100


def test_score_combines_factors_by_weight() -> None:
    data = MatchInput(
        job_title="Senior AI Engineer",
        job_description="Python, LangGraph and Kubernetes.",
        job_location="Bengaluru",
        experience_min=3.0,
        experience_max=6.0,
        salary_max=3_000_000,
        salary_type="annual",
        company_credibility="verified",
        target_roles=("AI Engineer",),
        experience_years=4.0,
        preferred_locations=("Bengaluru",),
        expected_salary=3_000_000,
        skills=("Python", "LangGraph"),
    )

    result = scoring.score(data)

    # technical 67 (2 of 3); every other factor 100.
    assert result.factors == {
        "technical_fit": 67,
        "experience_fit": 100,
        "role_relevance": 100,
        "location_fit": 100,
        "salary_fit": 100,
        "company_quality": 100,
    }
    assert result.overall_score == 88  # (67 * 35 + 100 * 65) / 100 = 88.45
    assert (result.matched_skills, result.missing_skills) == (
        ["LangGraph", "Python"],
        ["Kubernetes"],
    )
    assert result.uncertainty == []
    assert result.scoring_model_version == "1.0"
    assert scoring.band(result.overall_score) == "strong"


def test_missing_data_is_neutral_and_listed_as_uncertainty() -> None:
    result = scoring.score(BASE)

    assert result.overall_score == 50
    assert [u["factor"] for u in result.uncertainty] == list(scoring.FACTORS)
    assert {u["reason"] for u in result.uncertainty} >= {"job_salary_missing"}


@pytest.mark.parametrize(
    ("years", "low", "stretch"),
    [(2.0, 3.0, True), (1.0, 4.0, True), (0.5, 4.0, False), (3.0, 3.0, False), (None, 3.0, False)],
)
def test_stretch_is_one_to_three_years_under_the_minimum(
    years: float | None, low: float, stretch: bool
) -> None:
    data = replace(BASE, experience_years=years, experience_min=low)

    assert scoring.is_stretch(data) is stretch


def test_an_exact_half_overall_rounds_up() -> None:
    # The live case: 50*35 + 75*20 + 50*15 + 100*10 + 75*10 + 50*10 = 6250, so 62.5.
    data = MatchInput(
        job_title="GenAI Engineer",
        job_description="LangGraph, FastAPI and Python. Docker, AWS and Kubernetes a plus.",
        job_location="Remote (India)",
        experience_min=4.0,
        salary_max=150_000,
        salary_type="monthly",
        target_roles=("AI Engineer",),
        experience_years=3.0,
        preferred_locations=("Remote",),
        expected_salary=2_400_000,
        skills=("Python", "FastAPI", "LangGraph"),
    )

    result = scoring.score(data)

    assert list(result.factors.values()) == [50, 75, 50, 100, 75, 50]
    assert result.overall_score == 63


@pytest.mark.parametrize(
    ("overall", "label"),
    [(100, "strong"), (80, "strong"), (79, "suitable"), (60, "suitable"), (59, "secondary")],
)
def test_bands(overall: int, label: str) -> None:
    assert scoring.band(overall) == label
