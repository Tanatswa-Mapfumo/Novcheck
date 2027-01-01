"""ADR-131 (Proposed): research rule direct-match-thin-description-v1. When the idea-wide
sufficiency check (A1) is the only thing Gate A misses, a part that one verified source
shows with every stated feature may be found to exist already; never new. Needs
typed-parts-v1; a role's or judge's request for input still blocks."""

import pytest

from novelty_harness.adjudication.disagreement_scope import (
    DIRECT_MATCH_THIN,
    DIRECT_MATCH_THIN_LIMIT,
    TYPED_PARTS,
    DisagreementScope,
)
from novelty_harness.adjudication.gates import (
    evaluate_gate_a_with_needs,
    evaluate_gate_b,
    evaluate_gate_c,
    evaluate_gate_d,
)
from novelty_harness.adjudication.judge import JudgeStability
from novelty_harness.adjudication.models import TargetRef
from novelty_harness.adjudication.needs import InputClarificationNeed
from novelty_harness.adjudication.policy import VerdictPermissionPolicy
from novelty_harness.domain.enums import SufficiencyState, VerdictState
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.web.config import read_private_settings
from scripts import live_smoke
from tests.unit.adjudication.test_disagreement_scope import DISPUTED, _disputed, _item
from tests.unit.adjudication.test_gates import _reseal
from tests.unit.adjudication.test_policy import _qualifications
from tests.unit.adjudication.test_roles import build_packet
from tests.unit.web.test_live_smoke_kit import BASE_TEXT, private

CONTROL = TargetRef(kind="MCU", id="mcu_control")  # the fixture's direct match
STATUS = TargetRef(kind="MCU", id="mcu_status")  # the fixture's part with no mechanism
RULES = (DIRECT_MATCH_THIN, TYPED_PARTS)


@pytest.fixture(scope="module")
def thin(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("thin")
    packet = build_packet(tmp)
    insufficient = packet.manifest.sufficiency.model_copy(
        update={"state": SufficiencyState.INSUFFICIENT}
    )
    return _reseal(packet, tmp, sufficiency=insufficient)


def _scope(packet, rules=(), items=()) -> DisagreementScope:
    return DisagreementScope.model_validate(
        {
            "graph_digest": canonical_hash(packet.manifest.mcu_graph),
            "items": items,
            "rules": tuple(sorted(rules)),
        }
    )


def _role_need(packet, target) -> InputClarificationNeed:
    return InputClarificationNeed(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        need_id="prosecution-need-1",
        reason="The role asks what the part is for",
        missing_input_fields=("PURPOSE",),
        resolution_requirement="Clarify the purpose",
    )


def _run(packet, target, scope, needs=()):
    gate_a, _ = evaluate_gate_a_with_needs(packet, target, needs, disagreement_scope=scope)
    gate_c = evaluate_gate_c(packet, target, None)
    gate_d = evaluate_gate_d(
        packet, target, None, None, disagreement_scope=scope, proposed_needs=needs
    )
    robustness, domain = _qualifications(packet, target)
    finding = VerdictPermissionPolicy().evaluate(
        packet=packet,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(packet, target),
        gate_c=gate_c,
        gate_d=gate_d,
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
    )
    return gate_a, gate_c, gate_d, finding.verdict


def test_without_the_rule_a_thin_idea_stays_undecided(thin) -> None:
    gate_a, gate_c, gate_d, verdict = _run(thin, CONTROL, _scope(thin))
    assert gate_a.missing_fields == ("phase2_sufficiency",)
    assert gate_c.state == "DIRECT_ESTABLISHED"
    assert gate_d.state == "UNRESOLVED"
    assert DIRECT_MATCH_THIN_LIMIT not in gate_d.limiting_factors
    assert verdict == VerdictState.UNASSESSABLE


def test_the_rule_lets_a_full_direct_match_stand(thin) -> None:
    _, _, gate_d, verdict = _run(thin, CONTROL, _scope(thin, RULES))
    assert gate_d.state == "NOT_APPLICABLE_TO_DIRECT"
    assert DIRECT_MATCH_THIN_LIMIT in gate_d.limiting_factors
    assert verdict == VerdictState.NOT_NOVEL_AT_CLAIMED_LEVEL


def test_a_role_request_for_input_still_blocks(thin) -> None:
    need = _role_need(thin, CONTROL)
    _, _, gate_d, verdict = _run(thin, CONTROL, _scope(thin, RULES), (need,))
    assert gate_d.state == "UNRESOLVED"  # no "not applicable" beside an Undecided part
    assert verdict == VerdictState.UNASSESSABLE


def test_the_policy_refuses_it_beside_an_open_request_whatever_gate_d_saw(thin) -> None:
    """The Mac's review: a role need naming only the sufficiency field leaves Gate A's
    missing fields unchanged, and Gate D may be evaluated without the needs; the policy
    still gives no verdict while the request is open."""
    scope = _scope(thin, RULES)
    need = _role_need(thin, CONTROL).model_copy(
        update={"missing_input_fields": ("phase2_sufficiency",)}
    )
    gate_a, _ = evaluate_gate_a_with_needs(thin, CONTROL, (need,), disagreement_scope=scope)
    assert gate_a.missing_fields == ("phase2_sufficiency",)
    assert "role_or_judge_input_clarification_required" in gate_a.limiting_factors
    gate_d = evaluate_gate_d(thin, CONTROL, None, None, disagreement_scope=scope)
    assert DIRECT_MATCH_THIN_LIMIT in gate_d.limiting_factors  # shown no needs
    robustness, domain = _qualifications(thin, CONTROL)
    finding = VerdictPermissionPolicy().evaluate(
        packet=thin,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(thin, CONTROL),
        gate_c=evaluate_gate_c(thin, CONTROL, None),
        gate_d=gate_d,
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
    )
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_another_missing_field_still_blocks(thin) -> None:
    gate_a, _, gate_d, verdict = _run(thin, STATUS, _scope(thin, RULES))
    assert gate_a.missing_fields != ("phase2_sufficiency",)
    assert DIRECT_MATCH_THIN_LIMIT not in gate_d.limiting_factors
    assert verdict == VerdictState.UNASSESSABLE


def test_the_limit_never_opens_a_new_verdict(thin) -> None:
    """A forged Gate D with the limit, on a part that has no direct match, gives nothing."""
    scope = _scope(thin, RULES)
    gate_a, _ = evaluate_gate_a_with_needs(thin, CONTROL, (), disagreement_scope=scope)
    gate_c = evaluate_gate_c(thin, CONTROL, None)
    gate_d = evaluate_gate_d(thin, CONTROL, None, None, disagreement_scope=scope)
    forged_c = gate_c.model_copy(
        update={"state": "NO_DIRECT_IN_REVIEWED_SCOPE", "comparison_ids": ()}
    )
    forged_d = gate_d.model_copy(update={"state": "SUBSTANTIVE"})
    robustness, domain = _qualifications(thin, CONTROL)
    finding = VerdictPermissionPolicy().evaluate(
        packet=thin,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(thin, CONTROL),
        gate_c=forged_c,
        gate_d=forged_d,
        stability=JudgeStability.STABLE,
        robustness=robustness,
        domain=domain,
    )
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_unstable_judges_still_block(thin) -> None:
    scope = _scope(thin, RULES)
    gate_a, _ = evaluate_gate_a_with_needs(thin, CONTROL, (), disagreement_scope=scope)
    robustness, domain = _qualifications(thin, CONTROL)
    finding = VerdictPermissionPolicy().evaluate(
        packet=thin,
        gate_a=gate_a,
        gate_b=evaluate_gate_b(thin, CONTROL),
        gate_c=evaluate_gate_c(thin, CONTROL, None),
        gate_d=evaluate_gate_d(thin, CONTROL, None, None, disagreement_scope=scope),
        stability=JudgeStability.MATERIAL_ORDER_INSTABILITY,
        robustness=robustness,
        domain=domain,
    )
    assert finding.verdict == VerdictState.UNASSESSABLE


def test_the_rule_is_refused_without_typed_parts(thin) -> None:
    with pytest.raises(ValueError, match="needs typed-parts-v1"):
        _scope(thin, (DIRECT_MATCH_THIN,))
    assert live_smoke._rules_conflict([DIRECT_MATCH_THIN])
    assert not live_smoke._rules_conflict(sorted(RULES))


def test_the_kit_and_settings_refuse_the_rule_without_typed_parts(tmp_path) -> None:
    run = {"max_targets": 8, "decomposition_scope": "part-scope-v3"}
    plain = live_smoke.overrides(33, 5400, **run, disagreement_scope="scoped-v1")
    with pytest.raises(ValueError, match="verdict rules"):
        live_smoke.overrides(
            33, 5400, **run, disagreement_scope="scoped-v1", verdict_rules=(DIRECT_MATCH_THIN,)
        )
    named = live_smoke.overrides(
        33, 5400, **run, disagreement_scope="scoped-v1", verdict_rules=RULES
    )
    assert named[live_smoke.VERDICT_RULES_KEY] == ",".join(sorted(RULES))
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    hand = tmp_path / "hand.env"
    live_smoke.write_smoke_overlay(
        base, hand, {**plain, live_smoke.VERDICT_RULES_KEY: DIRECT_MATCH_THIN}
    )
    with pytest.raises(ValueError):
        read_private_settings(hand)


def test_a_sufficient_idea_is_unchanged_by_the_rule(tmp_path) -> None:
    packet = build_packet(tmp_path)
    plain = _run(packet, CONTROL, _scope(packet))
    ruled = _run(packet, CONTROL, _scope(packet, RULES))
    assert plain[3] == ruled[3]
    assert plain[2].state == ruled[2].state


def test_a_disagreement_reaching_the_part_still_blocks(tmp_path) -> None:
    """Review finding: beside the missing sufficiency field, Gate A used to drop the
    mark of a disagreement reaching a part, so the direct match would have stood."""
    disputed = _disputed(tmp_path)
    insufficient = disputed.manifest.sufficiency.model_copy(
        update={"state": SufficiencyState.INSUFFICIENT}
    )
    packet = _reseal(disputed, tmp_path, sufficiency=insufficient)
    items = (_item(DISPUTED[0], "STATED_UNKNOWN"), _item(DISPUTED[1], "PARTS", "mcu_control"))
    gate_a, _, gate_d, verdict = _run(packet, CONTROL, _scope(packet, RULES, items))
    assert "unresolved_graph_decomposition" in gate_a.limiting_factors
    assert DIRECT_MATCH_THIN_LIMIT not in gate_d.limiting_factors
    assert verdict == VerdictState.UNASSESSABLE
    plain, _, _, _ = _run(packet, CONTROL, _scope(packet, (), items))
    assert "unresolved_graph_decomposition" not in plain.limiting_factors  # unchanged


def test_a_part_that_only_restates_a_constraint_never_gets_it(tmp_path) -> None:
    """Review finding: the typed step keeps a bare constraint as a part in a few cases
    (a link names it, nothing carries it). Such a part never gets this verdict."""
    base = build_packet(tmp_path)
    control = next(m for m in base.manifest.mcu_graph.mcus if m.mcu_id == CONTROL.id)
    cir = base.manifest.cir.model_copy(
        update={"constraints": (*base.manifest.cir.constraints, control.statement)}
    )
    insufficient = base.manifest.sufficiency.model_copy(
        update={"state": SufficiencyState.INSUFFICIENT}
    )
    packet = _reseal(base, tmp_path, sufficiency=insufficient, cir=cir)
    _, gate_c, gate_d, verdict = _run(packet, CONTROL, _scope(packet, RULES))
    assert gate_c.state == "DIRECT_ESTABLISHED"
    assert DIRECT_MATCH_THIN_LIMIT not in gate_d.limiting_factors
    assert verdict == VerdictState.UNASSESSABLE
