"""ADR-078: a judge's NOT_APPLICABLE_TO_DIRECT proposal on a target without a Phase 6
direct chain is an unproved claim, recorded as UNRESOLVED with
judge_gate_d_claim_unproved (as ADR-082 records judge_gate_c_claim_unproved), instead
of ending the run in the final gate pass. The
judge retry guard pins proposed_gate_d, so no re-ask could have corrected it."""

from __future__ import annotations

import pytest

from novelty_harness.adjudication.counterfactual import CounterfactualLocalization
from novelty_harness.adjudication.gates import evaluate_gate_a, evaluate_gate_c, evaluate_gate_d
from novelty_harness.adjudication.judge import JudgeFinding, validate_judge_finding
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.roles import RoleArgument
from tests.unit.adjudication.test_gates import _matrix_packet


def _findings(packet, gate_d="NOT_APPLICABLE_TO_DIRECT"):
    for profile in packet.target_profiles:
        target = TargetRef(kind=profile.target_kind, id=profile.target_id)
        scope = dict(
            assessment_id=packet.assessment_id,
            assessment_context_id=packet.assessment_context_id,
            phase6_snapshot_id=packet.phase6_snapshot_id,
            target_id=target.id,
        )
        arguments = (
            RoleArgument(**scope, argument_id="a1", thesis="t", effect="UNRESOLVED_CHALLENGE"),
            RoleArgument(**scope, argument_id="a2", thesis="t", effect="NO_MATERIAL_CHALLENGE"),
        )
        for item in packet.comparisons:
            cl = item.comparison.classification
            if cl.mcu_id != target.id:
                continue
            diffs = (
                *cl.missing_elements,
                *cl.missing_relationships,
                *((cl.configuration_gap,) if cl.configuration_gap else ()),
            )
            for index, removed in enumerate(diffs):
                for gate_c in (
                    None,
                    "DISPUTED",
                    "UNASSESSABLE",
                    "NO_DIRECT_IN_REVIEWED_SCOPE",
                    "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA",
                ):
                    yield (
                        target,
                        arguments,
                        JudgeFinding(
                            **scope,
                            finding_id="p7judge_adr078",
                            proposed_gate_c=gate_c,
                            proposed_gate_d=gate_d,
                            phase6_basis_ids=(str(cl.classification_id),),
                            counterfactual=CounterfactualLocalization(
                                **scope,
                                localization_id="p7cf_adr078",
                                nearest_comparison_id=str(cl.classification_id),
                                removed_element=removed,
                                remaining_differences=tuple(
                                    d for j, d in enumerate(diffs) if j != index
                                ),
                                substantial_equivalence_after_removal=True,
                                reason="r",
                            ),
                            reason="r",
                        ),
                    )


def _accepted(packet, gate_d="NOT_APPLICABLE_TO_DIRECT"):
    for target, arguments, finding in _findings(packet, gate_d):
        try:
            yield target, validate_judge_finding(finding, packet, arguments)
        except ValueError:
            continue


@pytest.mark.parametrize("case", ["STRONG_PARTIAL_PRECEDENT", "SCOPED_PARTIAL"])
def test_unproved_direct_applicability_is_unresolved_not_fatal(tmp_path, case) -> None:
    packet = _matrix_packet(tmp_path, case)
    count = named = 0
    for target, finding in _accepted(packet):
        gate_a, needs = evaluate_gate_a(packet, target)
        assert gate_a.state != "INSUFFICIENT" and not needs  # the path that used to raise
        gate_c = evaluate_gate_c(packet, target, finding)
        assert gate_c.state != "DIRECT_ESTABLISHED"
        gate_d = evaluate_gate_d(packet, target, finding, finding.counterfactual)
        assert gate_d.state == "UNRESOLVED"
        assert gate_d.accepted_judge_finding_ids == ()
        count += 1
        if "judge_gate_c_claim_unproved" in gate_c.limiting_factors:
            # ADR-082 comes first: nothing is taken from a judge whose Gate C claim is
            # itself unproved, and that claim is the one the report states.
            assert "judge_contribution_unresolved" in gate_d.limiting_factors
            assert "judge_gate_d_claim_unproved" not in gate_d.limiting_factors
            continue
        assert "judge_gate_d_claim_unproved" in gate_d.limiting_factors
        assert "judge_contribution_unresolved" not in gate_d.limiting_factors
        named += 1
    assert count > 0 and named > 0


def test_same_outcome_as_a_null_gate_d_proposal_but_named(tmp_path) -> None:
    """The unproved claim gets the treatment of a judge that proposed no Gate D; only the
    recorded reason differs, so the report can say what the judge claimed."""
    packet = _matrix_packet(tmp_path, "STRONG_PARTIAL_PRECEDENT")
    unproved = list(_accepted(packet))
    plain = list(_accepted(packet, gate_d=None))
    assert unproved and len(unproved) == len(plain)
    for (target, a), (_, b) in zip(unproved, plain, strict=True):
        da = evaluate_gate_d(packet, target, a, a.counterfactual)
        db = evaluate_gate_d(packet, target, b, b.counterfactual)
        named = tuple(
            "judge_contribution_unresolved" if code == "judge_gate_d_claim_unproved" else code
            for code in da.limiting_factors
        )
        assert named == db.limiting_factors
        assert (da.state, da.nearest_comparison_ids, da.counterfactual_id, da.basis_ids) == (
            db.state,
            db.nearest_comparison_ids,
            db.counterfactual_id,
            db.basis_ids,
        )
        assert da.accepted_judge_finding_ids == db.accepted_judge_finding_ids == ()
