"""ADR-062 step 1: a plan that FAILED its search-plan review is driven through
retrieval, Phase 5, Phase 6 and the real Phase 7 gates, and strong novelty is refused.

The run continues only because the owner's per-run permission is present. The plan is
never marked reviewed anywhere, so Gate B withholds STRONG_POSITIVE_COVERAGE and the
verdict policy cannot reach STRONG_EVIDENCE_OF_NOVELTY.
"""

import json
from dataclasses import replace

import httpx
import pytest

from novelty_harness.adjudication.frozen import LanguagePermissionClass
from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
from novelty_harness.application.research import Phase3ResearchComponents
from novelty_harness.application.research_phase4 import Phase4ResearchComponents
from novelty_harness.application.vertical_slice import (
    Phase7VerticalSliceResult,
    run_vertical_slice,
)
from novelty_harness.domain.enums import (
    AssessmentStage,
    FailureClass,
    VerdictState,
)
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.coverage import CoveragePolicy
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.revision import SearchPlanReviser
from novelty_harness.research.screening import ScreeningExecutor
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.config.models import BudgetLimits
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.sinks import InMemoryTraceSink
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses
from tests.fixtures.phase3 import applicability_response, planning_response
from tests.fixtures.phase4 import registry, stop_policy, wire
from tests.fixtures.phase5 import SyntheticContentResolver
from tests.fixtures.phase6 import StubLLMProvider, map_evidence_response
from tests.integration.test_phase5_slice_with_phase6_evidence import (
    CombinationReconciler,
    ExpandedPhase5EvidenceComponents,
    verify_expanded_response,
)
from tests.unit.research.test_search_critique import critic_response

PERMISSION = "owner-continue-test-001"


def material_critic_response():
    data = critic_response()
    data["status"] = "REVISE"
    data["issues"] = [
        {
            "issue_id": "i_material_terms",
            "category": "TERMINOLOGY_GAP",
            "severity": "MATERIAL",
            "explanation": "Historical synonyms for the relay control are missing",
            "required_correction": "Add the historical synonyms",
        },
        {
            "issue_id": "i_info_note",
            "category": "SPELLING_OR_SYNTAX",
            "severity": "INFO",
            "explanation": "A query has a redundant word",
        },
    ]
    return data


def _phase7_ports():
    from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase
    from novelty_harness.ports.adjudication import Phase7Ports
    from tests.unit.adjudication.test_roles import scope

    class Roles:
        def __init__(self, prosecution):
            self.prosecution = prosecution
            self.calls = 0

        async def propose(self, packet):
            target_id = sorted(packet.target_ids)[self.calls % len(packet.target_ids)]
            self.calls += 1
            if self.prosecution:
                return ProsecutionCase(
                    **scope(packet, target_id), case_id=f"p7pro_rac_{target_id}", challenges=()
                )
            return DefenseCase(
                **scope(packet, target_id), case_id=f"p7def_rac_{target_id}", points=()
            )

    class Unused:
        model_config_id = "unused"

        async def propose(self, *args, **_kwargs):
            raise AssertionError("No disputed arguments")

    class NeutralJudge:
        model_config_id = "neutral-rac-v1"

        async def judge(self, packet, arguments, *, order, rubric_version):
            from novelty_harness.adjudication.gates import evaluate_gate_c, evaluate_gate_d
            from novelty_harness.adjudication.judge import JudgeFinding
            from novelty_harness.adjudication.models import TargetRef

            profile = next(
                p for p in packet.target_profiles if p.target_id == arguments[0].target_id
            )
            target = TargetRef(kind=profile.target_kind, id=profile.target_id)
            gate_c = evaluate_gate_c(packet, target, None)
            gate_d = evaluate_gate_d(packet, target, None, None)
            return JudgeFinding(
                **scope(packet, arguments[0].target_id),
                finding_id="p7judge_rac_" + arguments[0].target_id,
                phase6_basis_ids=gate_c.comparison_ids,
                proposed_gate_c=gate_c.state,
                proposed_gate_d=gate_d.state,
                reason="The packet supports these scoped states",
            )

    return Phase7Ports(Roles(True), Roles(False), Unused(), Unused(), NeutralJudge())


async def _run(tmp_path, *, permission, critic=None):
    f = make_fixture()
    understanding = UnderstandingComponents(
        SemanticRunner(RecordedLLM(understanding_responses())), clock=f.clock
    )
    revised = planning_response()
    revised["prompt_version"] = "search-reviser-v2"
    runner = SemanticRunner(
        RecordedLLM(
            {
                "assess_families": applicability_response(),
                "plan_research": planning_response(),
                "criticize_search": critic or material_critic_response(),
                "revise_search": revised,
            }
        )
    )
    components = replace(
        f.components,
        normalizer=understanding,
        sufficiency_analyzer=understanding,
        decomposer=understanding,
        reconciler=CombinationReconciler(understanding),
    )
    sink = InMemoryTraceSink()
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        providers, _ = registry(client, clock=f.clock)
        policy = CoveragePolicy.standard()
        research = Phase3ResearchComponents(
            EvidenceFamilyApplicabilityAssessor(runner),
            SearchStrategist(runner),
            SearchPlanCritic(runner),
            SearchPlanReviser(runner),
            ScreeningExecutor(providers, policy),
            review_failure_permission=permission,
        )
        adaptive = Phase4ResearchComponents(
            providers, policy, BudgetLimits(max_deep_search_rounds=80), stop_policy()
        )
        result = await run_vertical_slice(
            request=f.request,
            components=components,
            search_provider=f.search_provider,
            content_resolver=SyntheticContentResolver(),
            trace_sink=sink,
            artifact_writer=RunArtifactWriter(tmp_path),
            clock=f.clock,
            research=research,
            adaptive_research=adaptive,
            evidence=ExpandedPhase5EvidenceComponents(),
            phase6=Phase6EvidenceComponents(
                SemanticRunner(
                    StubLLMProvider(
                        {
                            "map_evidence": map_evidence_response,
                            "verify_support": verify_expanded_response,
                        }
                    )
                )
            ),
            phase7=_phase7_ports(),
        )
    return result, sink


async def test_failed_review_with_permission_continues_and_strong_novelty_is_refused(
    tmp_path,
) -> None:
    result, sink = await _run(tmp_path, permission=PERMISSION)
    assert isinstance(result, Phase7VerticalSliceResult)

    # The failure is recorded beside the reviews and bound to the final plan.
    phase3 = result.run_dir / "phase3"
    reviews = [
        json.loads(line) for line in (phase3 / "search_plan_reviews.jsonl").read_text().splitlines()
    ]
    assert len(reviews) == 3  # max_revisions=2: three critic rounds, unchanged
    assert reviews[-1]["status"] == "BLOCKED"
    record = json.loads((phase3 / "search_plan_review_failure.json").read_text())
    plan = json.loads((phase3 / "search_plan.json").read_text())
    assert plan["reviewed"] is False and plan["review"] is None
    assert record["failure_class"] == FailureClass.SEARCH_PLAN_REVIEW_FAILURE.value
    assert record["plan_hash"] == reviews[-1]["plan_hash"]
    assert record["final_review_id"] == reviews[-1]["review_id"]
    assert record["permission_id"] == PERMISSION
    assert [i["issue_id"] for i in record["open_material_issues"]] == ["i_material_terms"]
    assert record["open_material_issues"][0]["category"] == "TERMINOLOGY_GAP"
    assert "synonyms" in record["open_material_issues"][0]["explanation"]

    # The legacy projection is not approved, and the trace never claims a PASS review.
    legacy_review = json.loads((result.run_dir / "search_plan_review.json").read_text())
    assert legacy_review["approved"] is False
    reached = [
        event.data["lifecycle"]["to_value"]
        for event in sink.events
        if event.reason_code == "STAGE_TRANSITION"
    ]
    assert AssessmentStage.SEARCH_PLAN_REVIEWED.value not in reached
    skips = [
        event.data["lifecycle"]
        for event in sink.events
        if event.reason_code == "STAGE_TRANSITION"
        and event.data["lifecycle"]["to_value"] == AssessmentStage.SCREENING.value
    ]
    assert [skip["skipped_for"] for skip in skips] == [
        "search-review-failure:" + record["plan_hash"]
    ]
    assert AssessmentStage.SCREENING.value in reached
    failures = [e for e in sink.events if e.reason_code == "SEARCH_PLAN_REVIEW_FAILURE"]
    assert len(failures) == 1 and failures[0].status.value == "FAILURE"
    assert failures[0].data["permission_id"] == PERMISSION

    # The sealed Phase 7 input carries the unreviewed plan; the gates read it.
    repository = SqlAlchemyEvidenceGraphRepository(
        result.run_dir / "phase5" / "evidence_graph.sqlite3"
    )
    try:
        context = repository.load_phase7_context(
            result.record.assessment_id, context_id=result.adjudication.assessment_context_id
        )
        sealed_plan = context.manifest.research_plan
        assert sealed_plan is not None
        assert not sealed_plan.reviewed and sealed_plan.review is None
        assert sealed_plan.content_hash() == record["plan_hash"]
        from novelty_harness.adjudication.gates import evaluate_gate_b
        from novelty_harness.adjudication.models import TargetRef
        from novelty_harness.adjudication.packet import build_adjudication_case

        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(
                result.record.assessment_id, snapshot_id=context.snapshot_id
            ),
        )
        for profile in packet.target_profiles:
            gate_b = evaluate_gate_b(
                packet, TargetRef(kind=profile.target_kind, id=profile.target_id)
            )
            assert "STRONG_POSITIVE_COVERAGE" not in gate_b.permissions
            assert "research_plan_unreviewed" in gate_b.limiting_factors
    finally:
        repository.close()

    findings = result.adjudication.target_findings
    assert findings
    for finding in findings:
        assert finding.verdict != VerdictState.STRONG_EVIDENCE_OF_NOVELTY
        assert LanguagePermissionClass.QUALIFIED_STRONG_POSITIVE not in finding.language_permission
        assert "research_plan_unreviewed" in finding.limiting_factors
    assert result.adjudication.overall_finding.verdict != VerdictState.STRONG_EVIDENCE_OF_NOVELTY
    assert (
        LanguagePermissionClass.QUALIFIED_STRONG_POSITIVE
        not in result.adjudication.permitted_language
    )


async def test_without_permission_a_blocked_review_still_stops_the_run(tmp_path) -> None:
    with pytest.raises(ValueError, match="review blocked"):
        await _run(tmp_path, permission=None)
    assert not list(tmp_path.rglob("search_plan_review_failure.json"))
    assert not list(tmp_path.rglob("phase4"))
    [reviews] = tmp_path.rglob("search_plan_reviews.jsonl")
    assert len(reviews.read_text().splitlines()) == 3


def _gate_b_by_target(result):
    from novelty_harness.adjudication.gates import evaluate_gate_b
    from novelty_harness.adjudication.models import TargetRef
    from novelty_harness.adjudication.packet import build_adjudication_case

    repository = SqlAlchemyEvidenceGraphRepository(
        result.run_dir / "phase5" / "evidence_graph.sqlite3"
    )
    try:
        context = repository.load_phase7_context(
            result.record.assessment_id, context_id=result.adjudication.assessment_context_id
        )
        packet = build_adjudication_case(
            context,
            repository.load_phase6_assessment(
                result.record.assessment_id, snapshot_id=context.snapshot_id
            ),
        )
        out = {}
        for profile in packet.target_profiles:
            gate_b = evaluate_gate_b(
                packet, TargetRef(kind=profile.target_kind, id=profile.target_id)
            )
            out[profile.target_id] = (gate_b.permissions, gate_b.limiting_factors)
        return context.manifest.research_plan, out
    finally:
        repository.close()


async def test_positive_control_a_pass_plan_on_the_same_fixture_differs_only_by_review(
    tmp_path,
) -> None:
    """F2 control: the same fixture with a PASS review. This fixture's evidence keeps
    other limits (unassessed candidates, coverage, access, gaps), so neither run reaches
    STRONG here; the control proves the failed run's extra refusal is the review status
    alone. Reaching STRONG with a PASS plan, and losing it with the failed plan, is
    shown on a saturated packet in tests/unit/adjudication/test_review_failure_gates.py."""
    passed, passed_sink = await _run(tmp_path / "pass", permission=None, critic=critic_response())
    failed, _ = await _run(tmp_path / "fail", permission=PERMISSION)
    assert not list((tmp_path / "pass").rglob("search_plan_review_failure.json"))
    reached = [
        event.data["lifecycle"]["to_value"]
        for event in passed_sink.events
        if event.reason_code == "STAGE_TRANSITION"
    ]
    assert AssessmentStage.SEARCH_PLAN_REVIEWED.value in reached
    pass_plan, pass_gates = _gate_b_by_target(passed)
    fail_plan, fail_gates = _gate_b_by_target(failed)
    assert pass_plan is not None and pass_plan.reviewed
    assert fail_plan is not None and not fail_plan.reviewed
    assert pass_gates.keys() == fail_gates.keys()
    for target, (permissions, limits) in pass_gates.items():
        fail_permissions, fail_limits = fail_gates[target]
        assert "research_plan_unreviewed" not in limits
        assert "research_plan_unreviewed" in fail_limits
        assert fail_permissions == permissions
        assert [code for code in fail_limits if code != "research_plan_unreviewed"] == list(limits)
