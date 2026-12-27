"""ADR-107: under judge rubric v8 the order check counts a counterfactual difference
only when one of the two counterfactuals could set Gate D. Rubric v7 is unchanged."""

import pytest

from novelty_harness.adjudication.counterfactual import (
    CounterfactualLocalization,
    counterfactual_can_set_gate_d,
)
from novelty_harness.adjudication.judge import (
    CounterbalanceRun,
    JudgeFinding,
    JudgeStability,
    compare_counterbalance,
    resolve_judge_comparisons,
)
from novelty_harness.adjudication.method_registry import registered_method
from novelty_harness.adjudication.prompts import (
    JUDGE_INSTRUCTION_V7,
    JUDGE_INSTRUCTION_V8,
    JUDGE_RUBRIC_VERSION_V7,
    JUDGE_RUBRIC_VERSION_V8,
)

SCOPES = dict(
    assessment_id="asm_pair",
    assessment_context_id="p7ctx_pair",
    phase6_snapshot_id="p6snapshot_pair",
    target_id="mcu_pair",
)


def counterfactual(*, equivalent=True, nearest="cls_actual", remaining=(), element="choice"):
    return CounterfactualLocalization(
        **SCOPES,
        localization_id="p7cf_" + element,
        nearest_comparison_id=nearest,
        removed_element=element,
        remaining_differences=remaining,
        substantial_equivalence_after_removal=equivalent,
        reason="why",
    )


def pair(first_cf, second_cf, *, rubric=JUDGE_RUBRIC_VERSION_V8, gate_d="SUBSTANTIVE", **extra):
    findings = [
        JudgeFinding(
            **{
                **SCOPES,
                "finding_id": f"p7finding_{index}",
                "accepted_challenge_ids": ("arg_a",),
                "phase6_basis_ids": ("cls_actual",),
                "proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE",
                "proposed_gate_d": gate_d,
                "reason": "Scoped semantic finding",
                "counterfactual": cf,
                **(extra if index == 1 else {}),
            }
        )
        for index, cf in ((0, first_cf), (1, second_cf))
    ]
    return tuple(
        CounterbalanceRun(
            **SCOPES,
            run_id=f"p7judge_{index}",
            dispute_id="p7dispute_pair",
            packet_id="p7case_pair",
            argument_ids=("arg_a", "arg_b"),
            order=order,
            evidence_digest="sealed_digest",
            rubric_version=rubric,
            model_config_id="primary",
            finding=finding,
        )
        for index, finding, order in zip((0, 1), findings, (("A", "B"), ("B", "A")), strict=True)
    )


NOT_CAPABLE = [
    ("blank vs no equivalence", counterfactual(equivalent=None), counterfactual(equivalent=False)),
    ("none vs not equivalent", None, counterfactual(equivalent=False)),
    (
        "remaining differences on both",
        counterfactual(remaining=("x",), element="one"),
        counterfactual(remaining=("y",), element="two"),
    ),
    ("nearest not cited", counterfactual(nearest="cls_other"), counterfactual(equivalent=None)),
]


@pytest.mark.parametrize(("label", "first", "second"), NOT_CAPABLE)
def test_v8_ignores_a_counterfactual_difference_neither_run_could_use(label, first, second):
    comparison = compare_counterbalance(*pair(first, second))
    assert comparison.materially_disputed_dimensions == (), label
    assert comparison.stability is JudgeStability.MINOR_ORDER_VARIATION
    assert comparison.resolution_if_stable is not None
    assert comparison.resolution_if_stable.counterfactual_digest is None
    resolution = resolve_judge_comparisons(comparison, None)
    assert resolution.resolved_semantics is not None


@pytest.mark.parametrize(("label", "first", "second"), NOT_CAPABLE)
def test_v7_still_counts_every_counterfactual_difference(label, first, second):
    comparison = compare_counterbalance(*pair(first, second, rubric=JUDGE_RUBRIC_VERSION_V7))
    assert comparison.materially_disputed_dimensions == ("counterfactual",), label
    assert comparison.stability is JudgeStability.MATERIAL_ORDER_INSTABILITY


def test_v8_counts_a_difference_when_one_run_could_set_gate_d():
    comparison = compare_counterbalance(*pair(counterfactual(), counterfactual(equivalent=None)))
    assert comparison.materially_disputed_dimensions == ("counterfactual",)
    assert comparison.stability is JudgeStability.MATERIAL_ORDER_INSTABILITY


def test_v8_counts_two_different_gate_capable_counterfactuals():
    comparison = compare_counterbalance(
        *pair(counterfactual(element="one"), counterfactual(element="two"))
    )
    assert comparison.materially_disputed_dimensions == ("counterfactual",)


def test_v8_keeps_two_equal_gate_capable_counterfactuals_in_the_resolution():
    comparison = compare_counterbalance(*pair(counterfactual(), counterfactual()))
    assert comparison.stability is JudgeStability.STABLE
    assert comparison.resolution_if_stable is not None
    assert comparison.resolution_if_stable.counterfactual_digest is not None


def test_without_a_gate_d_proposal_no_counterfactual_could_set_gate_d():
    comparison = compare_counterbalance(
        *pair(counterfactual(element="one"), counterfactual(element="two"), gate_d="UNRESOLVED")
    )
    assert comparison.materially_disputed_dimensions == ()


@pytest.mark.parametrize(
    ("extra", "dimension"),
    [
        ({"accepted_challenge_ids": ()}, "accepted_challenge_ids"),
        ({"phase6_basis_ids": ("cls_actual", "cls_more")}, "decisive_phase6_ids"),
        ({"proposed_gate_c": "DISPUTED"}, "gate_c"),
        ({"proposed_gate_d": "NON_SUBSTANTIVE"}, "gate_d"),
    ],
)
def test_v8_compares_the_other_four_fields_as_before(extra, dimension):
    comparison = compare_counterbalance(
        *pair(counterfactual(equivalent=None), counterfactual(equivalent=False), **extra)
    )
    assert dimension in comparison.materially_disputed_dimensions


def test_the_shared_condition_is_the_gate_d_condition():
    assert counterfactual_can_set_gate_d("SUBSTANTIVE", ("cls_actual",), counterfactual())
    assert counterfactual_can_set_gate_d("NON_SUBSTANTIVE", ("cls_actual",), counterfactual())
    assert not counterfactual_can_set_gate_d("UNRESOLVED", ("cls_actual",), counterfactual())
    assert not counterfactual_can_set_gate_d(None, ("cls_actual",), counterfactual())
    assert not counterfactual_can_set_gate_d("SUBSTANTIVE", (), counterfactual())
    assert not counterfactual_can_set_gate_d("SUBSTANTIVE", ("cls_actual",), None)
    assert not counterfactual_can_set_gate_d(
        "SUBSTANTIVE", ("cls_actual",), counterfactual(remaining=("x",))
    )
    assert not counterfactual_can_set_gate_d(
        "SUBSTANTIVE", ("cls_actual",), counterfactual(nearest=None)
    )


def test_v8_asks_exactly_what_v7_asks():
    v7 = registered_method("JUDGE_RUN", JUDGE_RUBRIC_VERSION_V7)
    v8 = registered_method("JUDGE_RUN", JUDGE_RUBRIC_VERSION_V8)
    assert v7 is not None and v8 is not None
    assert JUDGE_INSTRUCTION_V8 == JUDGE_INSTRUCTION_V7
    assert (v8.instruction, v8.instruction_hash, v8.output_schema_hash, v8.rule_set_id) == (
        v7.instruction,
        v7.instruction_hash,
        v7.output_schema_hash,
        v7.rule_set_id,
    )
