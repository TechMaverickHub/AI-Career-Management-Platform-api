from app.utils import profile_rules
from app.utils.profile_rules import SkillFact

SKILLS = [
    SkillFact("Docker", verified=False, demand=5),
    SkillFact("python", verified=True, demand=2),
    SkillFact("LangGraph", verified=True, demand=4),
    SkillFact("FastAPI", verified=False, demand=5),
    SkillFact("Airflow", verified=False, demand=0),
]


def test_skills_rank_verified_first_then_demand_then_name() -> None:
    ranked = [s.name for s in profile_rules.rank_skills(SKILLS)]

    assert ranked == ["LangGraph", "python", "Docker", "FastAPI", "Airflow"]


def test_key_skills_lists_only_the_users_skills() -> None:
    suggestion = profile_rules.key_skills(SKILLS)

    assert suggestion is not None
    assert suggestion.section == "key_skills"
    assert suggestion.content == "LangGraph, python, Docker, FastAPI, Airflow"
    assert suggestion.confidence == 40  # 2 of 5 verified
    assert suggestion.evidence[0] == {"skill": "LangGraph", "verified": True, "demand": 4}


def test_key_skills_is_capped_and_needs_a_skill() -> None:
    many = [SkillFact(f"skill{i:02}", verified=True) for i in range(25)]

    capped = profile_rules.key_skills(many)

    assert capped is not None
    assert len(capped.content.split(", ")) == profile_rules.MAX_KEY_SKILLS
    assert profile_rules.key_skills([]) is None


def test_headline_names_only_verified_skills() -> None:
    suggestion = profile_rules.headline(["AI Engineer", "ML Engineer"], 4.0, SKILLS)

    assert suggestion is not None
    assert suggestion.content == "AI Engineer | 4 years | LangGraph, python"
    assert suggestion.confidence == 100
    assert {"skill": "Docker", "verified": True, "demand": 5} not in suggestion.evidence


def test_headline_without_experience_or_verified_skills() -> None:
    unverified = [SkillFact("Docker", verified=False)]

    plain = profile_rules.headline(["Data Engineer"], None, unverified)
    one_year = profile_rules.headline(["Data Engineer"], 1.0, [])
    half = profile_rules.headline(["Data Engineer"], 2.5, [])

    assert plain is not None and (plain.content, plain.confidence) == ("Data Engineer", 50)
    assert one_year is not None and one_year.content == "Data Engineer | 1 year"
    assert half is not None and half.content == "Data Engineer | 2.5 years"


def test_headline_needs_a_target_role() -> None:
    assert profile_rules.headline([], 4.0, SKILLS) is None


def test_a_long_headline_drops_skills_to_fit() -> None:
    long_skills = [SkillFact("x" * 120 + str(i), verified=True, demand=3 - i) for i in range(3)]

    suggestion = profile_rules.headline(["AI Engineer"], 4.0, long_skills)

    assert suggestion is not None
    assert len(suggestion.content) <= profile_rules.MAX_HEADLINE_LENGTH
    assert suggestion.content == "AI Engineer | 4 years | " + "x" * 120 + "0"
