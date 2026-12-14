"""ADR-062: one named lifecycle skip and a retrieval gate that needs a bound failure."""

from datetime import UTC, date, datetime

import httpx
import pytest
from pydantic import ValidationError

from novelty_harness.domain.assessment import AssessmentRecord, AssessmentRequest, LifecycleEvent
from novelty_harness.domain.enums import AssessmentStage as Stage
from novelty_harness.domain.enums import AssessmentStatus as Status
from novelty_harness.domain.state_machine import (
    InvalidLifecycleTransition,
    advance_past_failed_plan_review,
    advance_stage,
)
from novelty_harness.research.adaptive.pipeline import run_adaptive_research
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
from novelty_harness.research.review_failure import record_review_failure
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase4 import assessment, registry, stop_policy
from tests.unit.research.test_strategist import build

NOW = datetime(2026, 9, 26, 12, tzinfo=UTC)
PLAN_HASH = "ab" * 32
LABEL = "search-review-failure:" + PLAN_HASH


def record(stage: Stage, status: Status = Status.ACTIVE) -> AssessmentRecord:
    return AssessmentRecord(
        assessment_id="asm_test",
        request=AssessmentRequest(idea_id="idea_test", input_text="x", as_of=date(2026, 9, 26)),
        stage=stage,
        status=status,
        created_at=NOW,
        updated_at=NOW,
    )


def test_skip_moves_search_planned_to_screening_and_names_the_failure() -> None:
    after, event = advance_past_failed_plan_review(
        record(Stage.SEARCH_PLANNED),
        plan_hash=PLAN_HASH,
        actor="phase3_research",
        reason="review failed",
    )
    assert after.stage == Stage.SCREENING
    assert (event.from_value, event.to_value) == ("SEARCH_PLANNED", "SCREENING")
    # F3: the label binds the recorded failure's plan hash, not a fixed word.
    assert event.skipped_for == LABEL
    assert event.model_dump()["skipped_for"] == LABEL
    assert LifecycleEvent.model_validate_json(event.model_dump_json()) == event


@pytest.mark.parametrize("stage", [s for s in Stage if s != Stage.SEARCH_PLANNED])
def test_skip_is_refused_from_any_other_stage(stage: Stage) -> None:
    with pytest.raises(InvalidLifecycleTransition):
        advance_past_failed_plan_review(record(stage), plan_hash=PLAN_HASH, actor="a", reason="r")


def test_skip_is_refused_for_a_non_reportable_status() -> None:
    with pytest.raises(InvalidLifecycleTransition):
        advance_past_failed_plan_review(
            record(Stage.SEARCH_PLANNED, Status.BLOCKED),
            plan_hash=PLAN_HASH,
            actor="a",
            reason="r",
        )


def test_unnamed_skip_and_misplaced_name_are_invalid_artifacts() -> None:
    base = {
        "event_id": "evt_" + "0" * 32,
        "assessment_id": "asm_test",
        "event_type": "STAGE_TRANSITION",
        "actor": "a",
        "reason": "r",
        "occurred_at": NOW,
    }
    with pytest.raises(ValidationError):
        LifecycleEvent.model_validate(
            {**base, "from_value": "SEARCH_PLANNED", "to_value": "SCREENING"}
        )
    with pytest.raises(ValidationError):
        LifecycleEvent.model_validate(
            {
                **base,
                "from_value": "SEARCH_PLANNED",
                "to_value": "SEARCH_PLAN_REVIEWED",
                "skipped_for": LABEL,
            }
        )
    for label in ("SEARCH_PLAN_REVIEW_FAILURE", "search-review-failure:xyz", PLAN_HASH):
        with pytest.raises(ValidationError):
            LifecycleEvent.model_validate(
                {
                    **base,
                    "from_value": "SEARCH_PLANNED",
                    "to_value": "SCREENING",
                    "skipped_for": label,
                }
            )


def test_skip_requires_a_sha256_plan_hash() -> None:
    with pytest.raises(ValueError):
        advance_past_failed_plan_review(
            record(Stage.SEARCH_PLANNED), plan_hash="not-a-hash", actor="a", reason="r"
        )


def test_ordinary_transitions_serialize_exactly_as_before() -> None:
    _, event = advance_stage(
        record(Stage.SEARCH_PLANNED), Stage.SEARCH_PLAN_REVIEWED, actor="a", reason="r"
    )
    dumped = event.model_dump(mode="json")
    assert "skipped_for" not in dumped
    assert set(dumped) == {
        "schema_version",
        "event_id",
        "assessment_id",
        "event_type",
        "from_value",
        "to_value",
        "actor",
        "reason",
        "occurred_at",
    }


def _blocked(plan):
    issue = SearchPlanIssue(
        issue_id="m1", category="TERMINOLOGY_GAP", severity="MATERIAL", explanation="Missing"
    )
    reviews = tuple(
        SearchPlanReview(
            review_id=f"r{i}",
            plan_hash=plan.content_hash(),
            status="BLOCKED" if i == 2 else "REVISE",
            issues=(issue,),
            critic_prompt_version="search-critic-v2",
        )
        for i in range(3)
    )
    return record_review_failure(plan, reviews, max_revisions=2, permission_id="owner-run-11")


async def _adaptive(plan, failure):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: pytest.fail("must not request"))
    ) as client:
        providers, _ = registry(client)
        await run_adaptive_research(
            assessment=assessment(),
            mcus=make_fixture().graph.mcus,
            reviewed_plan=plan,
            provider_registry=providers,
            coverage_policy=CoveragePolicy.standard(),
            budget_controller=BudgetController(),
            budget_limits=BudgetLimits(),
            stopping_policy=stop_policy(),
            trace_sink=InMemoryTraceSink(),
            review_failure=failure,
        )


async def test_retrieval_refuses_an_unreviewed_plan_without_a_bound_failure() -> None:
    plan, _ = await build()
    plan = plan.model_copy(update={"assessment_id": assessment().assessment_id})
    with pytest.raises(ValueError, match="PASS plan"):
        await _adaptive(plan, None)
    other = plan.model_copy(update={"intents": plan.intents[:-1]})
    with pytest.raises(ValueError, match="PASS plan"):
        await _adaptive(plan, _blocked(other))
