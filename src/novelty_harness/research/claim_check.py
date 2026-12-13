"""ADR-058 part 1: deterministic check of a critic's structural absence claims.

Reference profile only (``search-critic-v3`` / ``search-critic-changed-mcus-v3``).
A model MATERIAL issue may claim that something is absent from the plan: an evidence
family, a branch (MCU x evidence family), a whole unit, a query family of a unit's
branches, or the words of a reading. When the claim is structural it is checked in
code against the critiqued plan. If the plan disproves it, the issue is kept in the
review record as a WARNING under ``rejected_claim_<issue_id>`` and the check is logged;
anything the code cannot verify stands as MATERIAL.

The claim is identified only from structured fields, never from prose:

- ``absence_claim`` (v3 schema): ``kind``, ``query_family``, ``reading_terms``; the
  scope is the issue's own ``mcu_id`` and ``evidence_family``;
- otherwise, a ``FAMILY_OMISSION`` issue's own scope: ``mcu_id`` and
  ``evidence_family`` -> BRANCH, ``evidence_family`` only -> EVIDENCE_FAMILY,
  ``mcu_id`` only -> UNIT, neither -> not checkable.

The decision reads only ``category``, ``severity``, ``mcu_id``, ``evidence_family``
and ``absence_claim`` of the issue, plus the plan. The v3 ADR-056 guard pins exactly
these facts of every non-INFO issue, so a retry cannot change a verdict through this
check. ``query_ids`` and prose are never read (a retry may change them).
"""

import re
from collections.abc import Sequence
from typing import Any, Literal, Self, cast

from pydantic import ConfigDict, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.research.models import (
    FamilyApplicability,
    ResearchPlan,
    SearchPlanIssue,
)
from novelty_harness.research.models import (
    SearchPlanIssueCategory as Category,
)
from novelty_harness.research.query_taxonomy import QueryFamily

CLAIM_CHECK_POLICY = "critic-claim-check-v1"
REJECTED_PREFIX = "rejected_claim_"
RESERVED_PREFIXES = ("guard_", "carried_", REJECTED_PREFIX)

ClaimSource = Literal["absence_claim"]
ClaimKind = Literal["EVIDENCE_FAMILY", "BRANCH", "UNIT", "QUERY_FAMILY", "READING"]


class AbsenceClaim(ContractModel):
    """What a MATERIAL issue claims is absent; scoped by the issue's own fields."""

    model_config = ConfigDict(frozen=True)
    kind: ClaimKind
    query_family: QueryFamily | None = None
    reading_terms: tuple[NonBlankText, ...] = ()


class CriticIssueV3(SearchPlanIssue):
    """A v3 critic issue: a SearchPlanIssue plus an optional structured claim."""

    absence_claim: AbsenceClaim | None = None


RESERVED_ID = "critic issue ID uses a reserved prefix"

# Review finding 1: each claim kind is valid only on the categories whose meaning it
# states. A missing evidence family, branch or unit is a FAMILY_OMISSION; a missing
# query family is a QUERY_FAMILY_GAP. READING (a missing reading of a relationship, the
# declared-ambiguity case) is valid only on RELATIONSHIP_GAP: CONCEPT_COVERAGE and the
# terminology categories also cover "the term is missing from some queries", which a
# phrase-presence check cannot judge, so they are left to the critic (conservative).
KIND_CATEGORIES: dict[str, frozenset[str]] = {
    "EVIDENCE_FAMILY": frozenset({"FAMILY_OMISSION"}),
    "BRANCH": frozenset({"FAMILY_OMISSION"}),
    "UNIT": frozenset({"FAMILY_OMISSION"}),
    "QUERY_FAMILY": frozenset({"QUERY_FAMILY_GAP"}),
    "READING": frozenset({"RELATIONSHIP_GAP"}),
}
MIN_READING_WORDS = 2


def scope_complete(
    kind: str,
    category: str,
    mcu_id: str | None,
    evidence_family: str | None,
    query_family: str | None,
    reading_terms: Sequence[str],
) -> bool:
    """Whether a claim fits its kind and its issue's category and scope (also read from
    plain JSON by the guard). An incomplete claim is not checked: the issue stands."""
    scope_ok = {
        "EVIDENCE_FAMILY": evidence_family is not None,
        "BRANCH": mcu_id is not None and evidence_family is not None,
        "UNIT": mcu_id is not None and evidence_family is None,
        "QUERY_FAMILY": mcu_id is not None,
        # READING is always judged over every searchable branch of the unit.
        "READING": mcu_id is not None and evidence_family is None,
    }.get(kind, False)
    return (
        scope_ok
        and category in KIND_CATEGORIES.get(kind, frozenset())
        and (query_family is not None) == (kind == "QUERY_FAMILY")
        and bool(reading_terms) == (kind == "READING")
        and all(len(_words(t)) >= MIN_READING_WORDS for t in reading_terms)
    )


def claim_complete(issue: CriticIssueV3) -> bool:
    claim = issue.absence_claim
    return claim is None or scope_complete(
        claim.kind,
        issue.category.value,
        issue.mcu_id,
        issue.evidence_family,
        claim.query_family,
        claim.reading_terms,
    )


class ClaimCheck(ContractModel):
    """One logged check of a model MATERIAL issue (``phase3/critic_claim_checks.jsonl``)."""

    model_config = ConfigDict(frozen=True)
    policy: Literal["critic-claim-check-v1"] = "critic-claim-check-v1"
    review_round: int
    critic_prompt_version: str
    issue_id: str
    recorded_issue_id: str
    category: Category
    mcu_id: str | None
    evidence_family: EvidenceFamily | None
    claim_kind: ClaimKind | None
    claim_source: ClaimSource | None
    query_family: QueryFamily | None = None
    reading_terms: tuple[str, ...] = ()
    # The claim exactly as stated (also when it does not fit and is not checked).
    absence_claim: AbsenceClaim | None = None
    outcome: Literal["REJECTED", "STANDS", "NOT_CHECKABLE"]
    reason: str
    checked_branches: tuple[str, ...] = ()
    unmet_branches: tuple[str, ...] = ()
    unsearchable_branches: tuple[str, ...] = ()
    evidence_query_ids: tuple[str, ...] = ()
    # Set after the review is built; the review ID hashes the rows with this unset.
    review_id: str | None = None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.outcome == "NOT_CHECKABLE") != (self.claim_kind is None):
            raise ValueError("only an unidentified claim is not checkable")
        if (self.outcome == "REJECTED") != (self.recorded_issue_id != self.issue_id):
            raise ValueError("only a rejected claim is recorded under a new ID")
        return self


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


def _contains(text: str, term: str) -> bool:
    words, needle = _words(text), _words(term)
    return any(words[i : i + len(needle)] == needle for i in range(len(words) - len(needle) + 1))


def identify(issue: SearchPlanIssue) -> tuple[ClaimKind, ClaimSource] | None:
    """Only an explicit, complete ``absence_claim`` is checkable (review finding 2: no
    fallback from the category; an issue without a usable claim stands)."""
    claim = issue.absence_claim if isinstance(issue, CriticIssueV3) else None
    if claim is None or not claim_complete(cast(CriticIssueV3, issue)):
        return None
    return claim.kind, "absence_claim"


def _label(branch: tuple[str, EvidenceFamily]) -> str:
    return f"{branch[0]}/{branch[1].value}"


def check_issue(
    plan: ResearchPlan, issue: SearchPlanIssue, *, review_round: int, version: str
) -> tuple[SearchPlanIssue, ClaimCheck]:
    """The recorded issue (rejected -> WARNING ``rejected_claim_<id>``) and its log row."""
    plain = SearchPlanIssue.model_validate(issue.model_dump(exclude={"absence_claim"}))
    claim = issue.absence_claim if isinstance(issue, CriticIssueV3) else None

    def row(**outcome: Any) -> ClaimCheck:
        return ClaimCheck(
            review_round=review_round,
            critic_prompt_version=version,
            issue_id=issue.issue_id,
            category=issue.category,
            mcu_id=issue.mcu_id,
            evidence_family=issue.evidence_family,
            query_family=claim.query_family if claim else None,
            reading_terms=claim.reading_terms if claim else (),
            absence_claim=claim,
            **outcome,
        )

    found = identify(issue)
    if found is None:
        return plain, row(
            recorded_issue_id=issue.issue_id,
            claim_kind=None,
            claim_source=None,
            outcome="NOT_CHECKABLE",
            reason="no absence claim"
            if claim is None
            else "absence claim does not fit its category or scope (not checked)",
        )
    kind, source = found
    plausible = {
        (a.mcu_id, a.evidence_family): a
        for a in plan.family_assessments
        if a.applicability != FamilyApplicability.NOT_APPLICABLE
    }
    if kind in ("BRANCH",):
        scope = [(str(issue.mcu_id), issue.evidence_family)]
    elif kind == "EVIDENCE_FAMILY" and issue.mcu_id is not None:
        scope = [(issue.mcu_id, issue.evidence_family)]
    elif kind == "EVIDENCE_FAMILY":
        scope = [b for b in plausible if b[1] == issue.evidence_family]
    elif issue.evidence_family is not None:
        scope = [(str(issue.mcu_id), issue.evidence_family)]
    else:
        scope = [b for b in plausible if b[0] == issue.mcu_id]
    # ADR-058 part 2: a branch with no wired provider (research-plan-v2) is a recorded
    # coverage limitation (BLOCKED_NO_PROVIDER), not a plan defect the reviser can fix.
    limited = [(m, f) for m, f in scope if f is not None and (m, f) in plan.unsearchable]
    typed = [(m, f) for m, f in scope if f is not None and (m, f) not in plan.unsearchable]
    unmet: list[str] = []
    evidence: list[str] = []
    for branch in typed:
        if branch not in plausible:
            unmet.append(_label(branch))
            continue
        queries = [q for q in plan.intents if (q.mcu_id, q.evidence_family) == branch]
        if kind == "QUERY_FAMILY" and claim is not None:
            queries = [q for q in queries if q.query_family == claim.query_family]
        if kind == "READING" and claim is not None:
            hits = [
                next((q for q in queries if _contains(q.text, t)), None)
                for t in claim.reading_terms
            ]
            if any(h is None for h in hits):
                unmet.append(_label(branch))
            else:
                evidence.extend(h.query_id for h in hits if h is not None)
            continue
        if queries:
            evidence.append(queries[0].query_id)
        else:
            unmet.append(_label(branch))
    rejected = bool(typed or limited) and not unmet
    if rejected:
        reason = (
            "the plan disproves the claim in every branch of its scope"
            if typed
            else "every branch of the claim's scope has no search provider (recorded limitation)"
        )
        recorded = plain.model_copy(
            update={"issue_id": REJECTED_PREFIX + issue.issue_id, "severity": "WARNING"}
        )
    else:
        reason = (
            "the claim holds in at least one branch of its scope"
            if typed
            else "the claim's scope holds no branch"
        )
        recorded = plain
    return recorded, row(
        recorded_issue_id=recorded.issue_id,
        claim_kind=kind,
        claim_source=source,
        outcome="REJECTED" if rejected else "STANDS",
        reason=reason,
        checked_branches=tuple(_label(b) for b in typed),
        unmet_branches=tuple(unmet),
        unsearchable_branches=tuple(_label(b) for b in limited),
        evidence_query_ids=tuple(dict.fromkeys(evidence)),
    )


def check_claims(
    plan: ResearchPlan,
    issues: Sequence[SearchPlanIssue],
    *,
    review_round: int,
    version: str,
) -> tuple[tuple[SearchPlanIssue, ...], tuple[ClaimCheck, ...]]:
    """Check every MATERIAL model issue; other issues are only stripped of the claim."""
    recorded: list[SearchPlanIssue] = []
    log: list[ClaimCheck] = []
    for issue in issues:
        if issue.severity != "MATERIAL":
            recorded.append(
                SearchPlanIssue.model_validate(issue.model_dump(exclude={"absence_claim"}))
            )
            continue
        kept, row = check_issue(plan, issue, review_round=review_round, version=version)
        recorded.append(kept)
        log.append(row)
    return tuple(recorded), tuple(log)
