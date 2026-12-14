"""ADR-062: a recorded search-plan review failure that the owner allowed the run past.

When the bounded review loop ends BLOCKED at its revision limit with MATERIAL issues
still open, the reference profile may continue only if the job carries the owner's
per-run permission. The run then records this artifact. It never marks the plan as
reviewed: the plan keeps ``reviewed=False`` and no review, so every consumer that reads
the review status (Gate B in particular) treats it as an unreviewed plan.
"""

import re
from collections.abc import Sequence
from typing import Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily, FailureClass
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import AssessmentId, MCUId, QueryId
from novelty_harness.research.models import (
    ResearchPlan,
    SearchPlanIssueCategory,
    SearchPlanReview,
)

REVIEW_FAILURE_CONTRACT = "search-plan-review-failure-v1"
REVIEW_FAILURE_PATH = "phase3/search_plan_review_failure.json"
REVIEW_FAILURE_PERMISSION_SOURCE = "live-smoke per-run owner permission (ADR-062)"
# The owner's permission identity: a short, non-secret label that the approval record,
# the overlay and the job record all name exactly.
PERMISSION_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{2,63}$"
_PERMISSION_ID = re.compile(PERMISSION_ID_PATTERN)


def valid_permission_id(value: str) -> bool:
    return _PERMISSION_ID.fullmatch(value) is not None


class OpenMaterialIssue(ContractModel):
    model_config = ConfigDict(frozen=True)
    issue_id: NonBlankText
    category: SearchPlanIssueCategory
    explanation: NonBlankText
    required_correction: NonBlankText | None = None
    mcu_id: MCUId | None = None
    evidence_family: EvidenceFamily | None = None
    query_ids: tuple[QueryId, ...] = ()


class SearchPlanReviewFailure(ContractModel):
    """Bound by ``plan_hash`` (the sha256 of the final plan's canonical JSON, the same
    hash its reviews bind) to the exact plan that failed review."""

    model_config = ConfigDict(frozen=True)
    contract_kind: Literal["search-plan-review-failure-v1"] = REVIEW_FAILURE_CONTRACT
    failure_class: Literal[FailureClass.SEARCH_PLAN_REVIEW_FAILURE] = (
        FailureClass.SEARCH_PLAN_REVIEW_FAILURE
    )
    assessment_id: AssessmentId
    plan_hash: NonBlankText
    final_review_id: NonBlankText
    review_ids: tuple[NonBlankText, ...]
    review_rounds: int = Field(ge=1)
    max_revisions: int = Field(ge=0)
    critic_prompt_version: NonBlankText
    open_material_issues: tuple[OpenMaterialIssue, ...]
    unlisted_material_count: int = Field(default=0, ge=0)
    plan_reviewed: Literal[False] = False
    permission_id: NonBlankText
    permission_source: Literal["live-smoke per-run owner permission (ADR-062)"] = (
        REVIEW_FAILURE_PERMISSION_SOURCE
    )
    consequence: Literal["RUN_CONTINUED_WITH_UNREVIEWED_PLAN"] = (
        "RUN_CONTINUED_WITH_UNREVIEWED_PLAN"
    )

    @field_validator("permission_id")
    @classmethod
    def _permission_identity(cls, value: str) -> str:
        if not valid_permission_id(value):
            raise ValueError("permission identity must match " + PERMISSION_ID_PATTERN)
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.open_material_issues and not self.unlisted_material_count:
            raise ValueError("a review failure requires at least one open MATERIAL issue")
        if self.review_rounds != len(self.review_ids) or self.review_rounds != (
            self.max_revisions + 1
        ):
            raise ValueError("a review failure requires the full bounded review loop")
        if self.review_ids[-1] != self.final_review_id:
            raise ValueError("final review must be the last review round")
        if len({i.issue_id for i in self.open_material_issues}) != len(self.open_material_issues):
            raise ValueError("duplicate open MATERIAL issue")
        return self

    def binds(self, plan: ResearchPlan) -> bool:
        """True only for the exact, still-unreviewed plan this failure was recorded for."""
        return (
            not plan.reviewed
            and plan.review is None
            and plan.review_id is None
            and plan.assessment_id == self.assessment_id
            and plan.content_hash() == self.plan_hash
        )


def continuable_plan(plan: ResearchPlan, review_failure: SearchPlanReviewFailure | None) -> bool:
    """A plan retrieval may run: its own PASS review, or a bound recorded failure."""
    if plan.reviewed:
        return plan.review is not None and plan.review.status == "PASS"
    return review_failure is not None and review_failure.binds(plan)


def record_review_failure(
    plan: ResearchPlan,
    reviews: Sequence[SearchPlanReview],
    *,
    max_revisions: int,
    permission_id: str,
) -> SearchPlanReviewFailure | None:
    """The failure record, or None when this outcome is not one the permission covers.

    Covered: the loop ran every round (``max_revisions + 1`` reviews), the final review
    is BLOCKED and binds this unreviewed plan, and MATERIAL issues remain open (listed
    or unlisted). An early BLOCKED (the critic's own "cannot be corrected by revising")
    is not covered and still stops the run.
    """
    if plan.reviewed or plan.review is not None or not reviews or len(reviews) != max_revisions + 1:
        return None
    final = reviews[-1]
    if final.status != "BLOCKED" or final.plan_hash != plan.content_hash():
        return None
    material = tuple(i for i in final.issues if i.severity == "MATERIAL")
    if not material and not final.unlisted_material:
        return None
    return SearchPlanReviewFailure(
        assessment_id=plan.assessment_id,
        plan_hash=plan.content_hash(),
        final_review_id=final.review_id,
        review_ids=tuple(r.review_id for r in reviews),
        review_rounds=len(reviews),
        max_revisions=max_revisions,
        critic_prompt_version=final.critic_prompt_version,
        open_material_issues=tuple(
            OpenMaterialIssue(
                issue_id=i.issue_id,
                category=i.category,
                explanation=i.explanation,
                required_correction=i.required_correction,
                mcu_id=i.mcu_id,
                evidence_family=i.evidence_family,
                query_ids=i.query_ids,
            )
            for i in material
        ),
        unlisted_material_count=final.unlisted_material,
        permission_id=permission_id,
    )
