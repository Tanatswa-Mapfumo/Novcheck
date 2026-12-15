"""ADR-066: an offline, lexical diagnostic for the idea-context rule (reference only).

Policy ``idea-context-terms-v1``. It is a recorded diagnostic, never a rejection: the
rule's meaning ("a term that ties the query to the idea as a whole") cannot be decided
from words alone, so a check that rejected would re-ask or stop runs on lexical noise.

For each MCU the idea-context vocabulary is the set of words in the idea's title,
problem statement, target users or context, domains and application setting, in the
other MCUs' labels and statements and in the statements of the combinations the MCU
belongs to, minus the MCU's own words (its label and feature concepts). A query carries
context when its text shares at least one word with its MCU's vocabulary. Words are
letter/digit runs of 3 or more characters, case-folded, with a plural ``s`` dropped
(not after s, u or i) and a short stop list removed. The check is permissive (a generic
idea word counts), so it under-reports: a flagged query certainly shares no idea word
beyond its unit's own.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU, MCUCombination
from novelty_harness.research.models import ResearchPlan

CONTEXT_DIAGNOSTIC_POLICY = "idea-context-terms-v1"
CONTEXT_DIAGNOSTIC_PATH = "phase3/query_context_diagnostics.jsonl"

_WORD = re.compile(r"[^\W_]+")
_STOP = frozenset(
    {
        "and",
        "the",
        "for",
        "with",
        "its",
        "that",
        "this",
        "from",
        "into",
        "using",
        "use",
        "via",
        "are",
        "was",
        "has",
        "have",
        "not",
        "can",
        "per",
        "than",
        "their",
        "which",
        "when",
        "while",
        "each",
        "any",
        "all",
        "other",
    }
)


def words(text: str | None) -> frozenset[str]:
    """The normalised content words of ``text``."""
    found: set[str] = set()
    for raw in _WORD.findall((text or "").casefold()):
        plural = len(raw) > 3 and raw.endswith("s") and not raw.endswith(("ss", "us", "is"))
        word = raw[:-1] if plural else raw
        if len(word) >= 3 and word not in _STOP:
            found.add(word)
    return frozenset(found)


def _union(texts: Iterable[str | None]) -> frozenset[str]:
    found: set[str] = set()
    for text in texts:
        found |= words(text)
    return frozenset(found)


def idea_context_terms(
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    combinations: Sequence[MCUCombination],
) -> Mapping[str, frozenset[str]]:
    """Per MCU: the idea's words that are not the MCU's own words."""
    idea_words = _union(
        (
            idea.title,
            idea.problem.statement,
            idea.problem.target_users_or_context,
            idea.context.application_setting,
            *idea.context.domains,
        )
    )
    terms: dict[str, frozenset[str]] = {}
    for mcu in mcus:
        own = _union((mcu.label, *(f.concept for f in mcu.features)))
        related = _union(
            (
                *(t for m in mcus if m.mcu_id != mcu.mcu_id for t in (m.label, m.statement)),
                *(c.statement for c in combinations if mcu.mcu_id in c.member_ids),
            )
        )
        terms[mcu.mcu_id] = (idea_words | related) - own
    return terms


class QueryContextDiagnostic(ContractModel):
    """One row of ``phase3/query_context_diagnostics.jsonl`` (recorded, not enforced)."""

    model_config = ConfigDict(frozen=True)
    policy: Literal["idea-context-terms-v1"] = "idea-context-terms-v1"
    stage: Literal["strategist", "final"]
    plan_hash: str
    query_count: int
    with_context_count: int
    missing_query_ids: tuple[str, ...]


def context_diagnostic(
    plan: ResearchPlan,
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    combinations: Sequence[MCUCombination],
    *,
    stage: Literal["strategist", "final"],
) -> QueryContextDiagnostic:
    terms = idea_context_terms(idea, mcus, combinations)
    missing = tuple(
        q.query_id for q in plan.intents if not words(q.text) & terms.get(q.mcu_id, frozenset())
    )
    return QueryContextDiagnostic(
        stage=stage,
        plan_hash=plan.content_hash(),
        query_count=len(plan.intents),
        with_context_count=len(plan.intents) - len(missing),
        missing_query_ids=missing,
    )
