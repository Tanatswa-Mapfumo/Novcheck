"""ADR-082: a judge's DIRECT_ESTABLISHED or SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA
Gate C proposal without its Phase 6 chain is an unusable contribution, recorded by name
(judge_gate_c_claim_unproved), instead of a validation error that the retry guard makes
terminal (it pins proposed_gate_c). Gate C keeps the Phase 6 baseline, the finding is not
accepted, nothing else the judge proposes for that target is used, and the report states
the unproved claim in plain words."""

from __future__ import annotations

import pytest

from novelty_harness.adjudication.counterfactual import CounterfactualLocalization
from novelty_harness.adjudication.gates import (
    JUDGE_GATE_C_UNPROVED,
    evaluate_gate_a,
    evaluate_gate_c,
    evaluate_gate_d,
)
from novelty_harness.adjudication.judge import JudgeFinding, validate_judge_finding
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.output_rules import OUTPUT_RULES
from novelty_harness.adjudication.roles import RoleArgument
from novelty_harness.reporting import reader
from tests.unit.adjudication.test_gates import _matrix_packet

CASES = (
    "NO_MATCH",
    "CONTRADICTS",
    "UNRESOLVED",
    "COMPONENT_PRECEDENT",
    "SCOPED_PARTIAL",
    "STRONG_PARTIAL_PRECEDENT",
    "DIRECT_PRECEDENT",
)
POSITIVE = ("DIRECT_ESTABLISHED", "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA")
GATE_D = (None, "SUBSTANTIVE", "NON_SUBSTANTIVE", "UNRESOLVED")


def _target(packet) -> TargetRef:
    profile = packet.target_profiles[0]
    return TargetRef(kind=profile.target_kind, id=profile.target_id)


def _findings(packet, gate_c, gate_d):
    """Every judge finding shape on the packet's target: with and without a
    counterfactual on each of its comparisons' differences."""
    target = _target(packet)
    scope = dict(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
    )
    for item in packet.comparisons:
        cl = item.comparison.classification
        if cl.mcu_id != target.id:
            continue
        basis = (str(cl.classification_id),)
        yield JudgeFinding(
            **scope,
            finding_id="p7judge_adr082",
            proposed_gate_c=gate_c,
            proposed_gate_d=gate_d,
            phase6_basis_ids=basis,
            reason="r",
        )
        diffs = (
            *cl.missing_elements,
            *cl.missing_relationships,
            *((cl.configuration_gap,) if cl.configuration_gap else ()),
        )
        for index, removed in enumerate(diffs):
            yield JudgeFinding(
                **scope,
                finding_id="p7judge_adr082",
                proposed_gate_c=gate_c,
                proposed_gate_d=gate_d,
                phase6_basis_ids=basis,
                counterfactual=CounterfactualLocalization(
                    **scope,
                    localization_id="p7cf_adr082",
                    nearest_comparison_id=str(cl.classification_id),
                    removed_element=removed,
                    remaining_differences=tuple(d for j, d in enumerate(diffs) if j != index),
                    substantial_equivalence_after_removal=True,
                    reason="r",
                ),
                reason="r",
            )


def _arguments(packet):
    target = _target(packet)
    scope = dict(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
    )
    return (
        RoleArgument(**scope, argument_id="a1", thesis="t", effect="UNRESOLVED_CHALLENGE"),
        RoleArgument(**scope, argument_id="a2", thesis="t", effect="NO_MATERIAL_CHALLENGE"),
    )


def _accepted(packet, gate_c, gate_d):
    arguments = _arguments(packet)
    for finding in _findings(packet, gate_c, gate_d):
        try:
            yield validate_judge_finding(finding, packet, arguments)
        except ValueError:
            continue


def _baseline_view(gate):
    return (gate.state, gate.comparison_ids, gate.passage_ids, gate.residual_delta)


NO_CHAIN = ("NO_MATCH", "CONTRADICTS", "UNRESOLVED", "COMPONENT_PRECEDENT", "SCOPED_PARTIAL")


@pytest.mark.parametrize("case", CASES)
def test_an_unproved_gate_c_claim_is_recorded_and_unused(tmp_path, case) -> None:
    packet = _matrix_packet(tmp_path, case)
    target = _target(packet)
    baseline = evaluate_gate_c(packet, target, None)
    no_chain = baseline.state not in POSITIVE
    assert no_chain == (case in NO_CHAIN), baseline.state
    seen = 0
    for gate_c in POSITIVE:
        for gate_d in GATE_D:
            for finding in _accepted(packet, gate_c, gate_d):
                gate = evaluate_gate_c(packet, target, finding)
                gate_d_finding = evaluate_gate_d(packet, target, finding, finding.counterfactual)
                if gate_c == baseline.state:
                    # The claim has its own chain: proved, unchanged by ADR-082.
                    assert JUDGE_GATE_C_UNPROVED not in gate.limiting_factors
                    assert gate.accepted_judge_finding_ids == (finding.finding_id,)
                    continue
                # Its own chain kind is not held (no chain at all, or only the other
                # positive chain): recorded as unproved and not used, never DISPUTED
                # (Mac review of 18 Dec: the approved case covers both).
                assert "judge_scope_disagrees_with_phase6_chain" not in gate.limiting_factors
                seen += 1
                assert JUDGE_GATE_C_UNPROVED in gate.limiting_factors
                # The Phase 6 baseline, as for a judge with no Gate C proposal.
                assert _baseline_view(gate) == _baseline_view(baseline)
                assert gate.accepted_judge_finding_ids == ()
                # No gate takes anything else from this judge for this target.
                assert gate_d_finding.accepted_judge_finding_ids == ()
                # Gate D follows the evidence alone: a Phase 6 direct baseline still
                # makes it not applicable; otherwise the judge leaves it unresolved.
                assert gate_d_finding.state == (
                    "NOT_APPLICABLE_TO_DIRECT"
                    if baseline.state == "DIRECT_ESTABLISHED"
                    else "UNRESOLVED"
                )
    assert seen > 0, case


@pytest.mark.parametrize("case", ["SCOPED_PARTIAL", "STRONG_PARTIAL_PRECEDENT"])
def test_gate_d_takes_nothing_from_a_judge_with_an_unproved_gate_c(tmp_path, case) -> None:
    """On packets where Gate A is sufficient, a judge whose Gate C claim lacks its chain
    gets judge_contribution_unresolved for Gate D, whatever its counterfactual says."""
    packet = _matrix_packet(tmp_path, case)
    target = _target(packet)
    gate_a, needs = evaluate_gate_a(packet, target)
    assert gate_a.state != "INSUFFICIENT" and not needs
    count = 0
    # DIRECT_ESTABLISHED is unproved on both: on SCOPED_PARTIAL there is no chain, and
    # on STRONG_PARTIAL_PRECEDENT only the other positive chain. Either way Gate D (even
    # NOT_APPLICABLE_TO_DIRECT, which would raise in the final pass) takes nothing.
    for gate_d_claim in GATE_D + ("NOT_APPLICABLE_TO_DIRECT",):
        for finding in _accepted(packet, "DIRECT_ESTABLISHED", gate_d_claim):
            if finding.counterfactual is None:
                continue
            gate_d = evaluate_gate_d(packet, target, finding, finding.counterfactual)
            assert gate_d.state == "UNRESOLVED"
            assert "judge_contribution_unresolved" in gate_d.limiting_factors
            assert gate_d.accepted_judge_finding_ids == ()
            count += 1
    assert count > 0


def test_a_proved_direct_claim_is_unchanged(tmp_path) -> None:
    packet = _matrix_packet(tmp_path, "DIRECT_PRECEDENT")
    target = _target(packet)
    assert evaluate_gate_c(packet, target, None).state == "DIRECT_ESTABLISHED"
    accepted = list(_accepted(packet, "DIRECT_ESTABLISHED", None))
    assert accepted
    for finding in accepted:
        gate = evaluate_gate_c(packet, target, finding)
        assert gate.state == "DIRECT_ESTABLISHED"
        assert gate.accepted_judge_finding_ids == (finding.finding_id,)
        assert JUDGE_GATE_C_UNPROVED not in gate.limiting_factors


def test_the_report_states_the_unproved_claim_and_the_rule_text_is_kept() -> None:
    words = reader.LIMITATION_WORDS[JUDGE_GATE_C_UNPROVED]
    assert "does not show" in words and "not used" in words
    (rule,) = (r for r in OUTPUT_RULES if r.rule_id == "judge-gates")
    assert "DIRECT_ESTABLISHED" in rule.text  # the prompt still states the rule
    assert not any("Judge cannot establish" in m for m in rule.messages)


def test_unproved_means_its_own_chain_kind_is_missing() -> None:
    from novelty_harness.adjudication.gates import judge_gate_c_unproved

    direct, partial = "DIRECT_ESTABLISHED", "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA"
    for has_direct in (False, True):
        for has_partial in (False, True):
            assert judge_gate_c_unproved(direct, has_direct, has_partial) is (not has_direct)
            assert judge_gate_c_unproved(partial, has_direct, has_partial) is (not has_partial)
    for other in (None, "DISPUTED", "NO_DIRECT_IN_REVIEWED_SCOPE", "UNASSESSABLE"):
        assert not judge_gate_c_unproved(other, False, False)  # type: ignore[arg-type]
