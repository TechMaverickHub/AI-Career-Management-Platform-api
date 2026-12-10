"""Skills recognised in job descriptions, versioned with the scoring model.

The user's own skills always count, listed here or not. This list is what lets a score name
the skills a job asks for that the user lacks (`missing_skills`). Terms that are also everyday
words ("go", "r", "c") are left out, since they would match ordinary prose. Each canonical
name maps to its aliases.
"""

import re
from collections.abc import Iterable

from app.utils.deduplication import normalise_text

SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    # Languages
    "Python": (),
    "Java": (),
    "JavaScript": ("JS",),
    "TypeScript": ("TS",),
    "C++": ("CPP",),
    "C#": (),
    "Rust": (),
    "Scala": (),
    "Kotlin": (),
    "SQL": (),
    # Back end and APIs
    "FastAPI": (),
    "Django": (),
    "Flask": (),
    "Node.js": ("NodeJS",),
    "Spring Boot": (),
    "REST": ("RESTful",),
    "GraphQL": (),
    "gRPC": (),
    # Data stores and messaging
    "PostgreSQL": ("Postgres",),
    "MySQL": (),
    "SQLite": (),
    "MongoDB": ("Mongo",),
    "Redis": (),
    "Elasticsearch": (),
    "Kafka": (),
    "RabbitMQ": (),
    # Cloud and operations
    "AWS": ("Amazon Web Services",),
    "Azure": (),
    "GCP": ("Google Cloud",),
    "Docker": (),
    "Kubernetes": ("K8s",),
    "Terraform": (),
    "Linux": (),
    "Git": (),
    "CI/CD": (),
    # Data and machine learning
    "Pandas": (),
    "NumPy": (),
    "scikit-learn": ("sklearn",),
    "PyTorch": (),
    "TensorFlow": (),
    "Spark": ("PySpark",),
    "Airflow": (),
    "Machine Learning": ("ML",),
    "Deep Learning": (),
    "NLP": ("Natural Language Processing",),
    "Computer Vision": (),
    # Generative AI
    "LLM": ("LLMs", "Large Language Models"),
    "RAG": ("Retrieval-Augmented Generation",),
    "LangChain": (),
    "LangGraph": (),
    "Prompt Engineering": (),
    "Vector Databases": ("Vector Database", "Vector DB"),
    "Hugging Face": ("HuggingFace",),
    "Fine-tuning": ("Fine tuning",),
    # Front end
    "React": ("ReactJS", "React.js"),
}

# Spellings that are also ordinary words ("the rest of", "react quickly") match only with
# this exact case.
_EXACT_CASE = frozenset({"REST", "React", "Rust", "Spark"})

# Every spelling (canonical or alias), in comparison form, mapped to the canonical name.
_CANONICAL: dict[str, str] = {
    normalise_text(spelling): canonical
    for canonical, aliases in SKILL_ALIASES.items()
    for spelling in (canonical, *aliases)
}


def canonical_key(name: str) -> str:
    """The comparison key of a skill name: its canonical spelling's, when it is an alias."""
    key = normalise_text(name)
    return normalise_text(_CANONICAL.get(key, name))


def mentions(text: str, spelling: str) -> bool:
    """Whether `spelling` appears in `text` as a whole term, ignoring case (except for the
    ordinary-word spellings in _EXACT_CASE).

    Neighbouring letters, digits, `+`, `#` and `.` count as part of a term, so "Java" is not
    found in "JavaScript", nor "SQL" in "PostgreSQL".
    """
    pattern = rf"(?<![\w+#.]){re.escape(spelling)}(?![\w+#])"
    flags = 0 if spelling in _EXACT_CASE else re.IGNORECASE
    return re.search(pattern, text, flags=flags) is not None


def skills_in(text: str) -> set[str]:
    """Canonical names of the vocabulary skills the text mentions."""
    return {
        canonical
        for canonical, aliases in SKILL_ALIASES.items()
        if any(mentions(text, spelling) for spelling in (canonical, *aliases))
    }


def user_skills_in(text: str, skill_names: Iterable[str]) -> dict[str, str]:
    """The user's skills the text mentions, by canonical key, with the user's own spelling.

    A user skill in the vocabulary also matches its aliases ("Kubernetes" matches "K8s").
    """
    found: dict[str, str] = {}
    for name in skill_names:
        key = canonical_key(name)
        canonical = _CANONICAL.get(key)
        spellings = (name, canonical, *SKILL_ALIASES[canonical]) if canonical else (name,)
        if any(mentions(text, spelling) for spelling in spellings):
            found.setdefault(key, name)
    return found
