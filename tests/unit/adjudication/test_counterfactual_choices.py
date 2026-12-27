"""Rubric v6: the judge request lists exactly the differences a counterfactual may use."""

import json

import pytest

from novelty_harness.adjudication.counterfactual import (
    counterfactual_choices,
    validate_counterfactual,
)
from novelty_harness.adjudication.method_registry import COMPACT_METHOD_SET, current_method
from novelty_harness.adjudication.prompts import (
    JUDGE_COUNTERFACTUAL_SENTENCE_V5,
    JUDGE_COUNTERFACTUAL_SENTENCE_V6,
    JUDGE_INSTRUCTION_V5,
    JUDGE_INSTRUCTION_V6,
)
from novelty_harness.adjudication.reask_guard import judge_basis_ids
from novelty_harness.application.phase7_model_adapter import (
    basis_choices_block,
    counterfactual_choices_block,
)
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs


def _with_differences(packet, *, elements, relationships, gap):
    item = packet.comparisons[0]
    classification = item.comparison.classification.model_copy(
        update={
            "missing_elements": elements,
            "missing_relationships": relationships,
            "configuration_gap": gap,
        }
    )
    comparison = item.comparison.model_copy(update={"classification": classification})
    first = item.model_copy(update={"comparison": comparison})
    # Test-only copy (no revalidation): the view's first comparison gets the given
    # differences; the validator reads only scope IDs and these comparison fields.
    view = packet.phase6_view.model_copy(
        update={"committed_comparisons": (first, *packet.comparisons[1:])}
    )
    return packet.model_copy(update={"phase6_view": view})


@pytest.fixture
def messy(tmp_path):
    # The shapes of 19 Dec: a repeated element, an "X: X." element, relationships in
    # feature-ID form and one joined configuration gap.
    packet, target, _, localization = _partial_gate_d_inputs(tmp_path, "SUBSTANTIVE")
    packet = _with_differences(
        packet,
        elements=("Timer", "lamp", "Timer", "Sensor enables Timer: Sensor enables Timer."),
        relationships=("ref_feature_aaa enables ref_feature_bbb",),
        gap="Missing contribution-bearing relationships/configuration: a; b",
    )
    return packet, target, localization


def test_every_listed_choice_with_all_others_remaining_passes_the_validator(messy) -> None:
    packet, target, localization = messy
    choices = counterfactual_choices(packet, target.id)
    nearest = localization.nearest_comparison_id
    assert nearest in choices
    listed = choices[nearest]
    assert len(listed) == len(set(listed)) == 5  # the repeated "Timer" is listed once
    for chosen in listed:
        proposal = localization.model_copy(
            update={
                "removed_element": chosen,
                "remaining_differences": tuple(c for c in listed if c != chosen),
            }
        )
        assert validate_counterfactual(packet, target, proposal) is not None


def test_a_reworded_choice_is_still_refused(messy) -> None:
    # The validator is unchanged: the readable form of a listed choice is not a choice.
    packet, target, localization = messy
    listed = counterfactual_choices(packet, target.id)[localization.nearest_comparison_id]
    reworded = localization.model_copy(
        update={
            "removed_element": "Sensor enables Timer.",
            "remaining_differences": listed,
        }
    )
    with pytest.raises(ValueError, match="localized Phase 6 difference"):
        validate_counterfactual(packet, target, reworded)


def test_only_comparisons_of_the_target_are_listed(messy) -> None:
    packet, target, _ = messy
    assert counterfactual_choices(packet, "mcu_not_in_packet") == {}
    mine = {
        str(item.comparison.classification.classification_id)
        for item in packet.comparisons
        if item.comparison.classification.mcu_id == target.id
    }
    assert set(counterfactual_choices(packet, target.id)) == mine


def test_the_block_is_plain_json_with_every_choice(messy) -> None:
    packet, target, localization = messy
    block = counterfactual_choices_block(packet, target.id)
    assert block.label == "counterfactual_choices"
    shown = json.loads(block.text)
    assert shown["target_id"] == target.id
    by_id = {c["nearest_comparison_id"]: c["choices"] for c in shown["comparisons"]}
    assert (
        tuple(by_id[localization.nearest_comparison_id])
        == counterfactual_choices(packet, target.id)[localization.nearest_comparison_id]
    )


def test_v6_states_the_copy_rule_and_v5_is_unchanged() -> None:
    assert JUDGE_COUNTERFACTUAL_SENTENCE_V5 in JUDGE_INSTRUCTION_V5
    assert JUDGE_COUNTERFACTUAL_SENTENCE_V5 not in JUDGE_INSTRUCTION_V6
    assert JUDGE_COUNTERFACTUAL_SENTENCE_V6 in JUDGE_INSTRUCTION_V6
    assert "counterfactual_choices" in JUDGE_INSTRUCTION_V6
    assert "counterfactual null" in JUDGE_COUNTERFACTUAL_SENTENCE_V6
    # The compact set selects v6 or, with the ADR-101 switch, v7 (v6 plus numbering).
    assert current_method("JUDGE_RUN", COMPACT_METHOD_SET).version in {
        "p7-judge-rubric-v6",
        "p7-judge-rubric-v7",
        "p7-judge-rubric-v8",
    }


def test_the_basis_block_lists_exactly_the_ids_the_validator_and_guard_allow(messy) -> None:
    packet, target, localization = messy
    shown = json.loads(basis_choices_block(packet, target.id).text)
    assert shown["target_id"] == target.id
    assert shown["phase6_basis_ids"] == sorted(judge_basis_ids(packet, target.id))
    assert localization.nearest_comparison_id in shown["phase6_basis_ids"]
    assert "basis_choices" in JUDGE_INSTRUCTION_V6
