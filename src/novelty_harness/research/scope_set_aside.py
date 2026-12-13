"""ADR-058: set aside a critic MATERIAL issue whose whole scope is unsearchable.

Reference profile only (``search-critic-v3`` / ``search-critic-changed-mcus-v3``) and
only for a research-plan-v2 plan (a v1 plan has no unsearchable branch). A model
MATERIAL issue that names ``evidence_family`` is scoped to ``(mcu_id, evidence_family)``,
or to every plausible ``(m, evidence_family)`` of the plan when it names no MCU. When the
scope is not empty and every branch of it has no wired provider, the issue is not a plan
defect the reviser could fix (intents may not target such a branch): it is recorded
unchanged except for ``issue_id`` ``unsearchable_<id>`` and severity WARNING, and one
log row is written. The branch itself stays reported as BLOCKED_NO_PROVIDER.

Every other issue stands as filed: no ``evidence_family``, an empty scope (for example an
unknown or excluded branch), a scope with any searchable branch, or a severity other than
MATERIAL, or an issue that cites any query. The decision reads only ``severity``,
``mcu_id``, ``evidence_family`` and whether ``query_ids`` is empty (all pinned by the v3
retry guard) and the plan; prose is never read.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research.models import (
    FamilyApplicability,
    ResearchPlan,
    SearchPlanIssue,
)
from novelty_harness.research.models import (
    SearchPlanIssueCategory as Category,
)

SET_ASIDE_POLICY = "unsearchable-scope-set-aside-v1"
SET_ASIDE_PREFIX = "unsearchable_"
RESERVED_PREFIXES = ("guard_", "carried_", SET_ASIDE_PREFIX)
RESERVED_ID = "critic issue ID uses a reserved prefix"


class ScopeSetAside(ContractModel):
    """One set-aside model issue (``phase3/critic_set_asides.jsonl``)."""

    model_config = ConfigDict(frozen=True)
    policy: Literal["unsearchable-scope-set-aside-v1"] = "unsearchable-scope-set-aside-v1"
    review_round: int
    critic_prompt_version: str
    issue_id: str
    recorded_issue_id: str
    category: Category
    mcu_id: str | None
    evidence_family: EvidenceFamily
    unsearchable_branches: tuple[str, ...]
    # Set after the review is built.
    review_id: str | None = None


def unsearchable_scope(plan: ResearchPlan, issue: SearchPlanIssue) -> tuple[str, ...]:
    """The issue's branches if it cites no query and its non-empty scope is wholly
    unsearchable. Unsearchable branches hold no queries, so an issue citing any query is
    about the plan as written and always stands (the v3 retry guard pins citing)."""
    family = issue.evidence_family
    if family is None or issue.query_ids:
        return ()
    if issue.mcu_id is not None:
        scope = [(issue.mcu_id, family)]
    else:
        scope = [
            (a.mcu_id, a.evidence_family)
            for a in plan.family_assessments
            if a.evidence_family == family and a.applicability != FamilyApplicability.NOT_APPLICABLE
        ]
    if not scope or any(b not in plan.unsearchable for b in scope):
        return ()
    return tuple(f"{m}/{f.value}" for m, f in scope)


def set_aside(
    plan: ResearchPlan,
    issues: Sequence[SearchPlanIssue],
    *,
    review_round: int,
    version: str,
) -> tuple[tuple[SearchPlanIssue, ...], tuple[ScopeSetAside, ...]]:
    """The model issues as recorded, and a log row per set-aside issue."""
    recorded: list[SearchPlanIssue] = []
    log: list[ScopeSetAside] = []
    for issue in issues:
        branches = unsearchable_scope(plan, issue) if issue.severity == "MATERIAL" else ()
        if not branches or issue.evidence_family is None:
            recorded.append(issue)
            continue
        kept = issue.model_copy(
            update={"issue_id": SET_ASIDE_PREFIX + issue.issue_id, "severity": "WARNING"}
        )
        recorded.append(kept)
        log.append(
            ScopeSetAside(
                review_round=review_round,
                critic_prompt_version=version,
                issue_id=issue.issue_id,
                recorded_issue_id=kept.issue_id,
                category=issue.category,
                mcu_id=issue.mcu_id,
                evidence_family=issue.evidence_family,
                unsearchable_branches=branches,
            )
        )
    return tuple(recorded), tuple(log)
