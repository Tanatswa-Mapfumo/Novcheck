"""ADR-062: the gate input for a plan that FAILED review can never permit strong novelty.

The same saturated packet that earns STRONG_POSITIVE_COVERAGE with its PASS-reviewed plan
loses it when the sealed plan is the unreviewed plan a recorded failure binds, and the
verdict policy then cannot reach STRONG_EVIDENCE_OF_NOVELTY even with every other
input (including validated qualifications) at its strongest.
"""

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.adjudication.frozen import LanguagePermissionClass
from novelty_harness.adjudication.gates import evaluate_gate_a, evaluate_gate_b
from novelty_harness.adjudication.judge import JudgeStability
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.packet import AdjudicationCasePacket, build_adjudication_case
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.domain.enums import VerdictState
from novelty_harness.research.models import SearchPlanIssue, SearchPlanReview
from novelty_harness.research.review_failure import record_review_failure
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_gates import _gate_b_saturated_packet
from tests.unit.adjudication.test_gates import packet as _packet
from tests.unit.adjudication.test_policy import _qualifications, _strong_candidate_fixture

packet = _packet
TARGET = TargetRef(kind="MCU", id="mcu_control")


def _failed(plan):
    """The unreviewed draft of ``plan`` and a recorded failure bound to it."""
    draft = plan.model_copy(update={"reviewed": False, "review_id": None, "review": None})
    issue = SearchPlanIssue(
        issue_id="i_material",
        category="TERMINOLOGY_GAP",
        severity="MATERIAL",
        explanation="Historical synonyms are missing",
    )
    reviews = tuple(
        SearchPlanReview(
            review_id=f"review_{i}",
            plan_hash=draft.content_hash(),
            status="BLOCKED" if i == 2 else "REVISE",
            issues=(issue,),
            critic_prompt_version="test-review-v1",
        )
        for i in range(3)
    )
    failure = record_review_failure(draft, reviews, max_revisions=2, permission_id="owner-run-11")
    assert failure is not None and failure.binds(draft)
    return draft, failure


def _with_plan(local: AdjudicationCasePacket, plan) -> AdjudicationCasePacket:
    manifest = local.manifest.model_copy(update={"research_plan": plan})
    context = SealedAssessmentContext(
        context_id="p7ctx_fixture_failed_review",
        assessment_id=local.assessment_id,
        snapshot_id=local.phase6_snapshot_id,
        phase6_view_digest=canonical_hash(local.phase6_view),
        manifest_id="p7manifest_" + manifest.content_digest(),
        manifest_digest=manifest.content_digest(),
        manifest=manifest,
    )
    return build_adjudication_case(context, local.phase6_view)


def test_failed_review_plan_withholds_strong_coverage_that_a_pass_plan_earns(packet) -> None:
    reviewed = _gate_b_saturated_packet(packet, complete_families=True)
    assert reviewed.manifest.research_plan is not None
    control = evaluate_gate_b(reviewed, TARGET)
    assert "STRONG_POSITIVE_COVERAGE" in control.permissions  # the only difference below

    draft, _ = _failed(reviewed.manifest.research_plan)
    failed = _with_plan(reviewed, draft)
    finding = evaluate_gate_b(failed, TARGET)
    assert "STRONG_POSITIVE_COVERAGE" not in finding.permissions
    assert "research_plan_unreviewed" in finding.limiting_factors
    assert "strong_coverage_not_established" in finding.limiting_factors
    # Bounded and negative permissions are untouched by the plan's review status.
    assert set(finding.permissions) == set(control.permissions) - {"STRONG_POSITIVE_COVERAGE"}


def test_verdict_policy_cannot_reach_strong_novelty_without_the_gate_b_permission(
    tmp_path,
) -> None:
    case, target, judge, localization, strong_gate_b = _strong_candidate_fixture(tmp_path)
    from novelty_harness.adjudication.gates import evaluate_gate_c, evaluate_gate_d

    gate_a, _ = evaluate_gate_a(case, target)
    robustness, domain = _qualifications(case, target)
    robustness = robustness.model_copy(
        update={
            "status": "QUALIFIED",
            "issuer": "fixture:validated",
            "method_version": "fixture-robustness-v1",
            "validation_artifact_id": "p7fixture_robustness",
        }
    )
    domain = domain.model_copy(
        update={
            "status": "QUALIFIED",
            "issuer": "fixture:validated",
            "method_version": "fixture-domain-v1",
            "evidence_ref": "p7fixture_domain",
        }
    )

    def verdict(gate_b):
        return VerdictPermissionPolicy().evaluate(
            packet=case,
            gate_a=gate_a,
            gate_b=gate_b,
            gate_c=evaluate_gate_c(case, target, judge),
            gate_d=evaluate_gate_d(case, target, judge, localization),
            stability=JudgeStability.STABLE,
            robustness=robustness,
            domain=domain,
        )

    # Control: with the strong permission and no limitation the policy grants strong.
    assert verdict(strong_gate_b).verdict == VerdictState.STRONG_EVIDENCE_OF_NOVELTY
    # What Gate B emits for an unreviewed (failed-review) plan: no strong permission,
    # the unreviewed limitation.
    failed_gate_b = strong_gate_b.model_copy(
        update={
            "permissions": ("MEANINGFUL_BOUNDED_POSITIVE_COMPARISON",),
            "limiting_factors": ("research_plan_unreviewed", "strong_coverage_not_established"),
        }
    )
    finding = verdict(failed_gate_b)
    assert finding.verdict == VerdictState.POTENTIALLY_NOVEL
    assert LanguagePermissionClass.QUALIFIED_STRONG_POSITIVE not in finding.language_permission
    assert "research_plan_unreviewed" in finding.limiting_factors
    # Even a forged strong permission is refused while the unreviewed limit is present.
    forged = strong_gate_b.model_copy(update={"limiting_factors": ("research_plan_unreviewed",)})
    assert verdict(forged).verdict != VerdictState.STRONG_EVIDENCE_OF_NOVELTY
