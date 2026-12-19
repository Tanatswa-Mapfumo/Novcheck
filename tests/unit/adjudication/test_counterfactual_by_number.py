"""ADR-101 (rubric v7): the judge names its counterfactual by number; the application
writes the text, and the unchanged validator reads the result."""

import json

import pytest

from novelty_harness.adjudication.counterfactual import (
    COUNTERFACTUAL_CHOICE_UNLISTED,
    counterfactual_choices,
    resolve_counterfactual_choice,
    validate_counterfactual,
)
from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.method_registry import PHASE7_METHODS
from novelty_harness.adjudication.prompts import (
    JUDGE_COUNTERFACTUAL_SENTENCE_V6,
    JUDGE_COUNTERFACTUAL_SENTENCE_V7,
    JUDGE_INSTRUCTION_V6,
    JUDGE_INSTRUCTION_V7,
    JUDGE_RUBRIC_VERSION_V6,
    JUDGE_RUBRIC_VERSION_V7,
)
from novelty_harness.application.phase7_model_adapter import (
    counterfactual_choices_block,
    resolve_judge_choices,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_counterfactual_choices import _with_differences
from tests.unit.adjudication.test_gates import _partial_gate_d_inputs

LONG_GAP = "Missing contribution-bearing relationships/configuration: " + "; ".join(
    f"ref_feature_{i:024x} controls ref_feature_{i + 1:024x}" for i in range(7)
)


@pytest.fixture
def case(tmp_path):
    packet, target, judge, localization = _partial_gate_d_inputs(tmp_path, "SUBSTANTIVE")
    packet = _with_differences(
        packet,
        elements=("Timer", "lamp", "Timer", "Sensor enables Timer: Sensor enables Timer."),
        relationships=("ref_feature_aaa enables ref_feature_bbb",),
        gap=LONG_GAP,
    )
    choices = counterfactual_choices(packet, target.id)[localization.nearest_comparison_id]
    return packet, target, judge, localization, choices


def _finding(judge: JudgeFinding, localization, removed: str, remaining=()) -> JudgeFinding:
    return judge.model_copy(
        update={
            "counterfactual": localization.model_copy(
                update={"removed_element": removed, "remaining_differences": tuple(remaining)}
            )
        }
    )


def test_choice_n_writes_the_entry_and_every_other_entry(case) -> None:
    packet, target, judge, localization, choices = case
    assert len(LONG_GAP) > 500 and LONG_GAP in choices
    for number, text in enumerate(choices, start=1):
        resolved = resolve_counterfactual_choice(
            _finding(judge, localization, f"choice {number}"), packet
        )
        assert resolved.counterfactual is not None
        assert resolved.counterfactual.removed_element == text
        assert set(resolved.counterfactual.remaining_differences) == set(choices) - {text}
        assert validate_counterfactual(packet, target, resolved.counterfactual) is not None


def test_the_509_character_entry_is_written_exactly(case) -> None:
    packet, _, judge, localization, choices = case
    number = choices.index(LONG_GAP) + 1
    resolved = resolve_counterfactual_choice(
        _finding(judge, localization, f"choice {number}", ["anything", "the app overwrites"]),
        packet,
    )
    assert resolved.counterfactual is not None
    assert resolved.counterfactual.removed_element == LONG_GAP
    assert LONG_GAP not in resolved.counterfactual.remaining_differences


def test_verbatim_text_under_v7_is_unchanged_and_still_accepted(case) -> None:
    packet, target, judge, localization, choices = case
    verbatim = _finding(judge, localization, choices[2], [c for c in choices if c != choices[2]])
    resolved = resolve_judge_choices(JUDGE_RUBRIC_VERSION_V7, verbatim, packet)
    assert resolved == verbatim
    assert resolved.counterfactual is not None
    assert validate_counterfactual(packet, target, resolved.counterfactual) is not None


def test_a_null_counterfactual_is_unchanged(case) -> None:
    packet, _, judge, _, _ = case
    assert judge.counterfactual is None
    assert resolve_judge_choices(JUDGE_RUBRIC_VERSION_V7, judge, packet) == judge


def test_a_number_outside_the_list_is_a_named_refusal(case) -> None:
    packet, _, judge, localization, choices = case
    with pytest.raises(ValueError, match=COUNTERFACTUAL_CHOICE_UNLISTED):
        resolve_counterfactual_choice(
            _finding(judge, localization, f"choice {len(choices) + 1}"), packet
        )


def test_v6_reads_choice_n_as_text_so_the_validator_refuses_it(case) -> None:
    packet, target, judge, localization, _ = case
    numbered = _finding(judge, localization, "choice 1")
    assert resolve_judge_choices(JUDGE_RUBRIC_VERSION_V6, numbered, packet) == numbered
    with pytest.raises(ValueError, match="localized Phase 6 difference"):
        validate_counterfactual(
            packet, target, localization.model_copy(update={"removed_element": "choice 1"})
        )


def test_resolution_is_idempotent(case) -> None:
    packet, _, judge, localization, _ = case
    once = resolve_counterfactual_choice(_finding(judge, localization, "choice 3"), packet)
    assert resolve_counterfactual_choice(once, packet) == once
    assert canonical_hash(once) == canonical_hash(resolve_counterfactual_choice(once, packet))


def test_the_v7_block_numbers_every_choice(case) -> None:
    packet, target, _, localization, choices = case
    shown = json.loads(counterfactual_choices_block(packet, target.id, numbered=True).text)
    (entry,) = [
        c
        for c in shown["comparisons"]
        if c["nearest_comparison_id"] == localization.nearest_comparison_id
    ]
    assert entry["choices"] == [
        {"number": f"choice {n}", "text": text} for n, text in enumerate(choices, start=1)
    ]
    plain = json.loads(counterfactual_choices_block(packet, target.id).text)
    assert all(isinstance(c, str) for item in plain["comparisons"] for c in item["choices"])


def test_v7_is_v6_with_only_the_counterfactual_sentence_replaced() -> None:
    assert JUDGE_INSTRUCTION_V7 == JUDGE_INSTRUCTION_V6.replace(
        JUDGE_COUNTERFACTUAL_SENTENCE_V6, JUDGE_COUNTERFACTUAL_SENTENCE_V7
    )
    for version in (JUDGE_RUBRIC_VERSION_V6, JUDGE_RUBRIC_VERSION_V7):
        method = PHASE7_METHODS.lookup("JUDGE_RUN", version)
        assert method is not None
        assert method.instruction_hash == canonical_hash(method.instruction)
