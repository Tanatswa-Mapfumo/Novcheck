"""One transition policy for both operations and serialized lifecycle artifacts."""

from novelty_harness.domain.enums import AssessmentStage, AssessmentStatus

_STAGES = tuple(AssessmentStage)
REPORTABLE_STATUSES = frozenset(
    {
        AssessmentStatus.ACTIVE,
        AssessmentStatus.PARTIAL,
        AssessmentStatus.ABSTAINED,
    }
)
_STATUS_TARGETS: dict[AssessmentStatus, set[AssessmentStatus]] = {
    AssessmentStatus.ACTIVE: {
        AssessmentStatus.PARTIAL,
        AssessmentStatus.ABSTAINED,
        AssessmentStatus.BLOCKED,
        AssessmentStatus.FAILED,
    },
    AssessmentStatus.PARTIAL: {
        AssessmentStatus.ACTIVE,
        AssessmentStatus.ABSTAINED,
        AssessmentStatus.BLOCKED,
        AssessmentStatus.FAILED,
    },
    AssessmentStatus.ABSTAINED: {
        AssessmentStatus.ACTIVE,
        AssessmentStatus.PARTIAL,
        AssessmentStatus.BLOCKED,
        AssessmentStatus.FAILED,
    },
    AssessmentStatus.BLOCKED: {AssessmentStatus.ACTIVE, AssessmentStatus.FAILED},
    AssessmentStatus.FAILED: set(),
    AssessmentStatus.COMPLETED: set(),
}


def can_advance_stage(current: AssessmentStage, target: AssessmentStage) -> bool:
    return _STAGES.index(target) == _STAGES.index(current) + 1


def can_skip_failed_plan_review(current: AssessmentStage, target: AssessmentStage) -> bool:
    """ADR-062: the one permitted skip, SEARCH_PLANNED -> SCREENING, and only for a
    transition that names a recorded SEARCH_PLAN_REVIEW_FAILURE. The plan was reviewed
    and failed, so SEARCH_PLAN_REVIEWED is never claimed."""
    return current == AssessmentStage.SEARCH_PLANNED and target == AssessmentStage.SCREENING


def can_change_status(current: AssessmentStatus, target: AssessmentStatus) -> bool:
    return target in _STATUS_TARGETS[current]
