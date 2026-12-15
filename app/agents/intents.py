"""Deterministic intent classification and the context each intent needs.

Keywords, not an LLM: routing a question this way is free, instant and testable, and a wrong
guess only narrows the context (the "general" intent sends every section).
"""

import re

CONTEXT_SECTIONS = ("profile", "skills", "jobs", "applications", "learning", "interviews")

# Checked in order: the first intent with a matching keyword wins.
INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "interviews": ("interview",),
    "applications": ("application", "applied", "apply", "follow-up", "follow up"),
    "learning": ("learn", "course", "study", "roadmap", "certification"),
    "skills": ("skill", "proficien", "verified", "evidence"),
    "jobs": ("job", "role", "opening", "vacanc", "match", "recommend", "position"),
}
INTENT_SECTIONS: dict[str, tuple[str, ...]] = {
    "interviews": ("interviews", "applications", "profile"),
    "applications": ("applications", "jobs", "profile"),
    "learning": ("learning", "skills", "profile"),
    "skills": ("skills", "profile", "jobs"),
    "jobs": ("jobs", "skills", "profile"),
    "general": CONTEXT_SECTIONS,
}


def classify(question: str) -> str:
    words = question.casefold()
    for intent, keywords in INTENT_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(keyword)}", words) for keyword in keywords):
            return intent
    return "general"


def sections_for(intent: str) -> tuple[str, ...]:
    return INTENT_SECTIONS.get(intent, CONTEXT_SECTIONS)
