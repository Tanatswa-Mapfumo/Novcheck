from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import JsonValue

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCU
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchPlanIssue,
    SearchPlanReview,
)
from novelty_harness.research.models import (
    SearchPlanIssueCategory as Category,
)
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.query_validation import (
    distinct_query_texts,
    terms_add_perspective,
    validate_mcu_context,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

CRITIC_VERSION = "search-critic-v1"
CRITIC = """Independently critique this persisted plan using every checklist category.
Examine translation, concepts, synonyms/acronyms/spelling, functional/mechanistic coverage,
relationships, historical terminology, adjacent disciplines, overly broad/narrow terms,
Boolean/proximity assumptions and syntax, date/language/filter overrestriction, family omissions,
and overreliance on user terminology (including renamed established concepts).
Record structured issues and actionable corrections. Do not reason about novelty.
You receive no strategist private context or call history."""

# ADR-055 part B: re-critique of only the MCUs a slice revision changed. The first
# critique of every plan is always the full CRITIC call above.
CRITIC_SCOPED_VERSION = "search-critic-changed-mcus-v1"
CRITIC_SCOPED = (
    CRITIC
    + """
This is a re-critique after a revision changed only some MCUs, listed in critique_scope.
The plan block holds the complete current slices of those changed MCUs; critique them
against every checklist category. The plan_context block lists the current queries of
every other MCU. Those MCUs did not change, were already critiqued, and keep their open
issues. Use plan_context to find problems that involve a changed MCU together with
another MCU, such as duplicated, conflicting or inconsistent queries, and cite the
affected query IDs from both blocks. Do not repeat problems that concern only unchanged
MCUs."""
)


class CriticProposal(ContractModel):
    prompt_version: Literal["search-critic-v1"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


class ScopedCriticProposal(ContractModel):
    prompt_version: Literal["search-critic-changed-mcus-v1"]
    status: Literal["PASS", "REVISE", "BLOCKED"]
    issues: tuple[SearchPlanIssue, ...]
    checked_categories: tuple[Category, ...]


def deterministic_issues(
    plan: ResearchPlan,
    idea: CanonicalIdeaRepresentation,
    mcus: Sequence[MCU],
    applicability: Sequence[EvidenceFamilyAssessment],
) -> list[SearchPlanIssue]:
    validate_mcu_context(plan, mcus)
    issues: list[SearchPlanIssue] = []

    def add(
        category: Category,
        explanation: str,
        mcu: MCU | None = None,
        family: EvidenceFamily | None = None,
    ) -> None:
        issues.append(
            SearchPlanIssue(
                issue_id=f"guard_{len(issues)}",
                category=category,
                severity="MATERIAL",
                mcu_id=mcu.mcu_id if mcu else None,
                evidence_family=family,
                explanation=explanation,
                required_correction=explanation,
            )
        )

    expected = {(m.mcu_id, f) for m in mcus for f in EvidenceFamily}
    actual = {(a.mcu_id, a.evidence_family) for a in applicability}
    if actual != expected or len(actual) != len(applicability):
        add(Category.FAMILY_OMISSION, "Assess every evidence family per MCU")
    if tuple(applicability) != plan.family_assessments:
        add(Category.FAMILY_OMISSION, "Plan applicability must match the assessed matrix")
    for mcu in mcus:
        for a in applicability:
            if a.mcu_id != mcu.mcu_id or a.applicability == FamilyApplicability.NOT_APPLICABLE:
                continue
            queries = [
                q
                for q in plan.intents
                if (q.mcu_id, q.evidence_family) == (a.mcu_id, a.evidence_family)
            ]
            families = {q.query_family for q in queries}
            omitted = {
                o.query_family
                for o in plan.omissions
                if (o.mcu_id, o.evidence_family) == (a.mcu_id, a.evidence_family)
            }
            if not queries:
                add(
                    Category.FAMILY_OMISSION,
                    "Search this plausible evidence branch",
                    mcu,
                    a.evidence_family,
                )
            if (
                len(families) < 2
                or len(distinct_query_texts(queries)) < 2
                or families | omitted != set(QueryFamily)
            ):
                add(
                    Category.QUERY_FAMILY_GAP,
                    "Diversify queries and explain omissions",
                    mcu,
                    a.evidence_family,
                )
            for query_family, category in (
                (QueryFamily.HISTORICAL_TERMINOLOGY, Category.HISTORICAL_GAP),
                (QueryFamily.ADJACENT_DOMAIN, Category.ADJACENT_DOMAIN_GAP),
            ):
                if query_family not in families | omitted:
                    add(
                        category,
                        "Search this perspective or justify its omission",
                        mcu,
                        a.evidence_family,
                    )
            canonical = [q for q in queries if q.query_family == QueryFamily.DIRECT_CANONICAL]
            for q in queries:
                if (
                    q.query_family == QueryFamily.HISTORICAL_TERMINOLOGY
                    and not terms_add_perspective(q, canonical)
                ):
                    add(
                        Category.HISTORICAL_GAP,
                        "Use changed historical terminology",
                        mcu,
                        a.evidence_family,
                    )
            if mcu.relationships and not any(
                q.query_family == QueryFamily.RELATIONSHIP
                and terms_add_perspective(q, canonical, mcu=mcu)
                for q in queries
            ):
                add(
                    Category.RELATIONSHIP_GAP,
                    "Search contribution-bearing relationships",
                    mcu,
                    a.evidence_family,
                )
    for q in plan.intents:
        for key, value in q.filters.items():
            invalid = str(value) not in idea.constraints
            if key in {"to_date", "from_date"}:
                try:
                    invalid |= date.fromisoformat(str(value)) > plan.as_of
                except ValueError:
                    invalid = True
            if invalid:
                add(Category.LIMIT_OR_FILTER, "Remove or justify restrictive filters")
    return issues


class SearchPlanCritic:
    def __init__(self, runner: SemanticRunner) -> None:
        self.runner = runner

    async def review(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        applicability: Sequence[EvidenceFamilyAssessment],
        plan: ResearchPlan,
    ) -> SearchPlanReview:
        validate_mcu_context(plan, mcus)
        proposal = await self.runner.run(
            SemanticTaskSpec("criticize_search", CRITIC_VERSION, CriticProposal),
            CRITIC,
            [
                ContextBlock(label="idea", text=idea.model_dump_json()),
                ContextBlock(
                    label="mcus", text=canonical_json([m.model_dump(mode="json") for m in mcus])
                ),
                ContextBlock(
                    label="applicability",
                    text=canonical_json([a.model_dump(mode="json") for a in applicability]),
                ),
                ContextBlock(label="plan", text=plan.model_dump_json()),
            ],
        )
        _check_proposal(plan, proposal.checked_categories, proposal.issues)
        issues = (*proposal.issues, *deterministic_issues(plan, idea, mcus, applicability))
        return _review(plan, proposal.status, issues, CRITIC_VERSION)

    async def review_changed(
        self,
        *,
        idea: CanonicalIdeaRepresentation,
        mcus: Sequence[MCU],
        applicability: Sequence[EvidenceFamilyAssessment],
        plan: ResearchPlan,
        changed: Sequence[str],
        prior_plan: ResearchPlan,
        prior_review: SearchPlanReview,
    ) -> SearchPlanReview:
        """ADR-055 part B: critique only the changed MCUs' slices.

        The critic sees the changed slices in full and every other MCU's queries as
        ``plan_context``. Issues may reference any MCU or query of the whole plan. The
        prior review's issues scoped only to unchanged MCUs are carried forward with
        their severity; the deterministic guards run on the whole plan; the same
        MATERIAL rule decides the status.
        """
        validate_mcu_context(plan, mcus)
        scope = set(changed)
        if not scope or not scope <= set(plan.mcu_ids) or prior_plan.mcu_ids != plan.mcu_ids:
            raise ValueError("scoped re-critique requires changed MCUs of the same plan")
        piece = plan.model_dump(mode="json", exclude={"reviewed", "review_id", "review"})
        changed_ids: list[JsonValue] = [m for m in plan.mcu_ids if m in scope]
        piece["mcu_ids"] = changed_ids
        for key in ("family_assessments", "intents", "omissions"):
            piece[key] = [item for item in piece[key] if item["mcu_id"] in scope]
        others: list[JsonValue] = [
            {
                "query_id": q.query_id,
                "mcu_id": q.mcu_id,
                "evidence_family": q.evidence_family.value,
                "query_family": q.query_family.value,
                "text": q.text,
            }
            for q in plan.intents
            if q.mcu_id not in scope
        ]
        proposal = await self.runner.run(
            SemanticTaskSpec("criticize_search", CRITIC_SCOPED_VERSION, ScopedCriticProposal),
            CRITIC_SCOPED,
            [
                ContextBlock(label="idea", text=idea.model_dump_json()),
                ContextBlock(
                    label="critique_scope",
                    text=canonical_json(
                        {
                            "changed_mcu_ids": changed_ids,
                            "mcu_count": len(plan.mcu_ids),
                        }
                    ),
                ),
                ContextBlock(
                    label="mcus",
                    text=canonical_json(
                        [m.model_dump(mode="json") for m in mcus if m.mcu_id in scope]
                    ),
                ),
                ContextBlock(
                    label="applicability",
                    text=canonical_json(
                        [a.model_dump(mode="json") for a in applicability if a.mcu_id in scope]
                    ),
                ),
                ContextBlock(label="plan", text=canonical_json(piece)),
                ContextBlock(label="plan_context", text=canonical_json(others)),
            ],
        )
        _check_proposal(plan, proposal.checked_categories, proposal.issues)
        prior_guards = deterministic_issues(prior_plan, idea, mcus, applicability)
        owner = {q.query_id: q.mcu_id for q in prior_plan.intents}
        carried: list[SearchPlanIssue] = []
        for issue in prior_review.issues:
            if issue in prior_guards:
                continue  # recomputed on the whole current plan below
            touched = {owner[q] for q in issue.query_ids if q in owner}
            if issue.mcu_id is not None:
                touched.add(issue.mcu_id)
            if touched and not touched & scope:
                carried.append(issue.model_copy(update={"issue_id": "carried_" + issue.issue_id}))
        issues = (
            *proposal.issues,
            *carried,
            *deterministic_issues(plan, idea, mcus, applicability),
        )
        return _review(plan, proposal.status, issues, CRITIC_SCOPED_VERSION)


def _check_proposal(
    plan: ResearchPlan,
    checked_categories: Sequence[Category],
    issues: Sequence[SearchPlanIssue],
) -> None:
    if set(checked_categories) != set(Category) or len(checked_categories) != len(Category):
        raise ValueError("critic must examine the complete checklist")
    known_queries = {q.query_id for q in plan.intents}
    for issue in issues:
        if (
            issue.mcu_id is not None
            and issue.mcu_id not in plan.mcu_ids
            or issue.evidence_family is not None
            and issue.evidence_family not in EvidenceFamily
            or not set(issue.query_ids) <= known_queries
        ):
            raise ValueError("critic issue has unknown references")


def _review(
    plan: ResearchPlan,
    status: Literal["PASS", "REVISE", "BLOCKED"],
    issues: tuple[SearchPlanIssue, ...],
    version: str,
) -> SearchPlanReview:
    if status == "PASS" and any(i.severity == "MATERIAL" for i in issues):
        status = "REVISE"
    return SearchPlanReview(
        review_id="review_"
        + canonical_hash(
            [plan.content_hash(), [i.model_dump(mode="json") for i in issues], status]
        ),
        plan_hash=plan.content_hash(),
        status=status,
        issues=issues,
        critic_prompt_version=version,
    )


def bind_review(plan: ResearchPlan, review: SearchPlanReview) -> ResearchPlan:
    if review.status != "PASS":
        raise ValueError("only PASS can authorize screening")
    return ResearchPlan.model_validate(
        {**plan.model_dump(), "reviewed": True, "review_id": review.review_id, "review": review}
    )
