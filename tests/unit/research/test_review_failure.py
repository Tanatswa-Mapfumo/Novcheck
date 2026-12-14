"""ADR-062: a recorded search-plan review failure, bound to the exact unreviewed plan."""

import json

import httpx
import pytest
from pydantic import ValidationError

from novelty_harness.application.research import Phase3ResearchComponents
from novelty_harness.domain.enums import FailureClass
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.coverage import CoveragePolicy, CoverageState, evaluate_coverage
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.review_failure import (
    REVIEW_FAILURE_PATH,
    SearchPlanReviewFailure,
    continuable_plan,
    record_review_failure,
)
from novelty_harness.research.revision import SearchPlanReviser, bind_review
from novelty_harness.research.screening import ScreeningExecutor
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.fixtures.phase3 import applicability_response, planning_response
from tests.fixtures.phase4 import registry, wire
from tests.unit.research.test_search_critique import critic_response
from tests.unit.research.test_strategist import build

PERMISSION = "owner-run-11"


def _issue(issue_id, severity="MATERIAL", **extra):
    return SearchPlanIssue(
        issue_id=issue_id,
        category="TERMINOLOGY_GAP",
        severity=severity,
        explanation=f"Problem {issue_id}",
        required_correction="Fix it",
        **extra,
    )


def _review(plan, review_id, status="BLOCKED", issues=(), **extra):
    return SearchPlanReview(
        review_id=review_id,
        plan_hash=plan.content_hash(),
        status=status,
        issues=tuple(issues),
        critic_prompt_version="search-critic-v4",
        **extra,
    )


def _loop(plan, *, issues, rounds=3, **extra):
    earlier = [_review(plan, f"r{i}", "REVISE", issues) for i in range(rounds - 1)]
    return (*earlier, _review(plan, f"r{rounds - 1}", "BLOCKED", issues, **extra))


async def test_record_lists_open_material_issues_and_binds_the_plan():
    plan, _ = await build()
    reviews = _loop(
        plan,
        issues=[_issue("m1", mcu_id="mcu_control"), _issue("w1", "WARNING"), _issue("m2")],
    )
    record = record_review_failure(plan, reviews, max_revisions=2, permission_id=PERMISSION)
    assert record is not None
    assert record.failure_class == FailureClass.SEARCH_PLAN_REVIEW_FAILURE
    assert record.plan_hash == plan.content_hash() == reviews[-1].plan_hash
    assert record.final_review_id == "r2" and record.review_ids == ("r0", "r1", "r2")
    assert [(i.issue_id, i.category.value) for i in record.open_material_issues] == [
        ("m1", "TERMINOLOGY_GAP"),
        ("m2", "TERMINOLOGY_GAP"),
    ]
    assert record.open_material_issues[0].explanation == "Problem m1"
    assert record.open_material_issues[0].mcu_id == "mcu_control"
    assert record.permission_id == PERMISSION and record.plan_reviewed is False
    assert record.binds(plan) and continuable_plan(plan, record)
    assert not plan.reviewed  # recording never marks the plan reviewed


async def test_unlisted_material_problems_alone_are_covered_and_recorded():
    plan, _ = await build()
    reviews = _loop(
        plan, issues=[_issue("w1", "WARNING")], unlisted_material_count=2, unlisted_warning_count=0
    )
    record = record_review_failure(plan, reviews, max_revisions=2, permission_id=PERMISSION)
    assert record is not None
    assert record.open_material_issues == () and record.unlisted_material_count == 2


async def test_outcomes_the_permission_does_not_cover_return_none():
    plan, _ = await build()
    material = [_issue("m1")]
    # An early BLOCKED (the critic's own "revising cannot fix this") still stops.
    assert (
        record_review_failure(
            plan, _loop(plan, issues=material, rounds=1), max_revisions=2, permission_id=PERMISSION
        )
        is None
    )
    # No MATERIAL issue open.
    assert (
        record_review_failure(
            plan,
            _loop(plan, issues=[_issue("w1", "WARNING")]),
            max_revisions=2,
            permission_id=PERMISSION,
        )
        is None
    )
    # The final review binds another plan.
    other = plan.model_copy(update={"intents": plan.intents[:-1]})
    assert (
        record_review_failure(
            plan, _loop(other, issues=material), max_revisions=2, permission_id=PERMISSION
        )
        is None
    )
    # A plan that passed review has nothing to record.
    passed = bind_review(plan, _review(plan, "rp", "PASS"))
    assert (
        record_review_failure(
            passed, _loop(plan, issues=material), max_revisions=2, permission_id=PERMISSION
        )
        is None
    )


async def test_record_never_binds_another_or_a_reviewed_plan():
    plan, _ = await build()
    record = record_review_failure(
        plan, _loop(plan, issues=[_issue("m1")]), max_revisions=2, permission_id=PERMISSION
    )
    assert record is not None
    other = plan.model_copy(update={"intents": plan.intents[:-1]})
    assert not record.binds(other) and not continuable_plan(other, record)
    foreign = plan.model_copy(update={"assessment_id": "asm_other"})
    assert not record.binds(foreign)
    assert not continuable_plan(plan, None)


@pytest.mark.parametrize(
    "change",
    [
        {"permission_id": "Has Spaces"},
        {"permission_id": "x"},
        {"open_material_issues": (), "unlisted_material_count": 0},
        {"review_rounds": 2},
        {"final_review_id": "r0"},
        {"plan_reviewed": True},
    ],
)
async def test_contract_rejects_inconsistent_records(change):
    plan, _ = await build()
    record = record_review_failure(
        plan, _loop(plan, issues=[_issue("m1")]), max_revisions=2, permission_id=PERMISSION
    )
    assert record is not None
    with pytest.raises(ValidationError):
        SearchPlanReviewFailure.model_validate({**record.model_dump(), **change})


async def test_coverage_stays_planned_unless_a_bound_failure_is_presented():
    plan, _ = await build()
    record = record_review_failure(
        plan, _loop(plan, issues=[_issue("m1")]), max_revisions=2, permission_id=PERMISSION
    )
    names = {
        f: ("provider-a", "provider-b")
        for f in {a.evidence_family for a in plan.family_assessments}
    }
    policy = CoveragePolicy.standard()
    plain = evaluate_coverage(plan, policy, names)
    bound = evaluate_coverage(plan, policy, names, review_failure=record)
    other = plan.model_copy(update={"intents": plan.intents[:-1]})
    foreign = evaluate_coverage(other, policy, names, review_failure=record)
    assert CoverageState.PLANNED in {c.state for c in plain}
    assert CoverageState.PLANNED not in {c.state for c in bound}
    assert {c.state for c in foreign} == {c.state for c in evaluate_coverage(other, policy, names)}


def _material_critic():
    data = critic_response()
    data["status"] = "REVISE"
    data["issues"] = [
        {
            "issue_id": "i_terms",
            "category": "TERMINOLOGY_GAP",
            "severity": "MATERIAL",
            "explanation": "Historical synonyms are missing",
            "required_correction": "Add synonyms",
        }
    ]
    return data


async def _prepare(tmp_path, *, permission):
    fixture = make_fixture()
    revised = planning_response()
    revised["prompt_version"] = "search-reviser-v2"
    llm = RecordedLLM(
        {
            "assess_families": applicability_response(),
            "plan_research": planning_response(),
            "criticize_search": _material_critic(),
            "revise_search": revised,
        }
    )
    runner = SemanticRunner(llm)
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        providers, _ = registry(client, clock=fixture.clock)
        research = Phase3ResearchComponents(
            EvidenceFamilyApplicabilityAssessor(runner),
            SearchStrategist(runner),
            SearchPlanCritic(runner),
            SearchPlanReviser(runner),
            ScreeningExecutor(providers, CoveragePolicy.standard()),
            review_failure_permission=permission,
        )
        prepared = await research.prepare(
            assessment_id="asm_research",
            idea=fixture.idea,
            graph=fixture.graph,
            writer=RunArtifactWriter(tmp_path),
        )
    return prepared, llm


async def test_prepare_without_permission_still_stops_and_records_nothing(tmp_path):
    with pytest.raises(ValueError, match="review blocked"):
        await _prepare(tmp_path, permission=None)
    assert not list(tmp_path.rglob("search_plan_review_failure.json"))
    [reviews] = tmp_path.rglob("search_plan_reviews.jsonl")
    assert len(reviews.read_text().splitlines()) == 3


async def test_prepare_with_permission_records_the_failure_and_keeps_two_revisions(tmp_path):
    prepared, llm = await _prepare(tmp_path, permission=PERMISSION)
    tasks = [request[0] for request in llm.requests]
    assert tasks.count("criticize_search") == 3 and tasks.count("revise_search") == 2
    failure = prepared.review_failure
    assert failure is not None and failure.binds(prepared.plan)
    assert not prepared.plan.reviewed and prepared.plan.review is None
    assert prepared.legacy_review.approved is False
    assert prepared.legacy_review.corrections == ("i_terms: Add synonyms",)
    assert "FAILED" in prepared.legacy_review.provenance.detail
    [path] = tmp_path.rglob("search_plan_review_failure.json")
    assert path.as_posix().endswith(REVIEW_FAILURE_PATH)
    assert path.parent == next(tmp_path.rglob("search_plan_reviews.jsonl")).parent
    assert SearchPlanReviewFailure.model_validate(json.loads(path.read_text())) == failure


def test_invalid_permission_identity_is_refused_at_composition():
    with pytest.raises(ValueError, match="permission identity"):
        Phase3ResearchComponents(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            review_failure_permission="Not Valid",
        )
