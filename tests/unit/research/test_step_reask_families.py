"""ADR-056: one guarded fixed-note re-ask of assess_families (reference profile only)."""

import json

import pytest

from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.research import applicability as module
from novelty_harness.research.applicability import EvidenceFamilyApplicabilityAssessor
from novelty_harness.research.prompts import APPLICABILITY, APPLICABILITY_VERSION
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase3 import applicability_response
from tests.fixtures.step_reask import SRC, QueuedLLM, blocks, instruction, raised_messages

MATRIX = "applicability must assess all families exactly once per known MCU"
EXCLUSION = "exclusion is required only for NOT_APPLICABLE"


def missing_row():
    data = applicability_response()
    data["assessments"].pop()
    return data


def flipped(data=None):
    data = data or applicability_response()
    data["assessments"][0].update(
        applicability="NOT_APPLICABLE", exclusion_reason="Not relevant here"
    )
    return data


async def assess(*queued, reask_on=True, deny_after=None):
    fixture = make_fixture()
    provider = QueuedLLM(
        {"assess_families": applicability_response()},
        {"assess_families": list(queued)},
        deny_after=deny_after,
    )
    log = reask.StepReask() if reask_on else None
    assessor = EvidenceFamilyApplicabilityAssessor(SemanticRunner(provider), reask=log)
    result = await assessor.assess(idea=fixture.idea, mcus=fixture.graph.mcus)
    return result, provider, log


async def test_incomplete_matrix_is_reasked_once_with_fixed_note():
    result, provider, log = await assess(missing_row())
    assert len(provider.requests) == 2 and len(result) == 18
    first, retry = provider.requests
    assert instruction(first) == APPLICABILITY
    text = instruction(retry)
    category, note = module.FAMILY_NOTES[MATRIX]
    assert text.startswith(APPLICABILITY) and category in text and note in text
    assert reask.STEP_POLICY in text and MATRIX not in text
    assert retry[3].metadata["prompt_version"] == APPLICABILITY_VERSION
    rejected = json.loads(blocks(retry)[reask.STEP_REJECTED_LABEL])
    assert len(rejected["assessments"]) == 17
    assert not any(b.trusted_instruction for b in retry[2] if b.label != "system_instruction")
    assert [(r.task, r.attempt, r.category, r.message, r.will_retry) for r in log.records] == [
        ("assess_families", 1, category, MATRIX, True)
    ]


async def test_second_rejection_is_terminal_after_two_calls():
    with pytest.raises(ValueError, match="exactly once"):
        await assess(missing_row(), missing_row())


async def test_schema_level_exclusion_message_is_unwrapped_to_its_note():
    bad = applicability_response()
    bad["assessments"][0]["exclusion_reason"] = "stray reason"
    _, provider, log = await assess(bad)
    assert len(provider.requests) == 2
    category, note = module.FAMILY_NOTES[EXCLUSION]
    assert note in instruction(provider.requests[1])
    assert reask.STEP_REJECTED_LABEL not in blocks(provider.requests[1])
    assert [(r.category, r.message) for r in log.records] == [(category, EXCLUSION)]


async def test_other_schema_rejection_gets_generic_note_with_sanitized_paths():
    bad = applicability_response()
    bad["assessments"][0]["exclusion_support"] = "SECRET-TEXT"
    _, provider, log = await assess(bad)
    text = instruction(provider.requests[1])
    assert reask.SCHEMA_NOTE in text and '"exclusion_support"' in text
    assert "SECRET-TEXT" not in text
    assert [r.category for r in log.records] == [reask.SCHEMA_CATEGORY]


async def test_guard_journals_the_flip_and_stops_after_two_calls():
    fixture = make_fixture()
    provider = QueuedLLM(
        {"assess_families": applicability_response()},
        {"assess_families": [missing_row(), flipped()]},
    )
    log = reask.StepReask()
    with pytest.raises(reask.StepVerdictChanged):
        await EvidenceFamilyApplicabilityAssessor(SemanticRunner(provider), reask=log).assess(
            idea=fixture.idea, mcus=fixture.graph.mcus
        )
    assert len(provider.requests) == 2
    assert [(r.category, r.will_retry) for r in log.records] == [
        (module.FAMILY_NOTES[MATRIX][0], True),
        (reask.STEP_VERDICT_CATEGORY, False),
    ]


async def test_guard_lets_the_retry_add_the_missing_row_with_any_verdict():
    data = missing_row()
    removed = applicability_response()["assessments"][-1]
    retry = applicability_response()
    retry["assessments"][-1] = {**removed, "applicability": "APPLICABLE"}
    result, provider, _ = await assess(data, retry)
    assert len(provider.requests) == 2
    assert result[-1].applicability.value == "APPLICABLE"


async def test_budget_denial_on_the_reask_is_terminal():
    with pytest.raises(BudgetExhausted):
        await assess(missing_row(), deny_after=1)


async def test_legacy_profile_never_reasks_and_request_is_byte_identical():
    _, legacy, _ = await assess(applicability_response(), reask_on=False)
    _, reference, _ = await assess(applicability_response())
    assert legacy.requests[0][2] == reference.requests[0][2]
    with pytest.raises(ValueError, match="exactly once"):
        await assess(missing_row(), reask_on=False)


def test_every_family_message_is_classified_exactly_once():
    messages = raised_messages(
        SRC / "research" / "applicability.py", "assess", "_check"
    ) | raised_messages(SRC / "research" / "models.py", "EvidenceFamilyAssessment")
    assert MATRIX in messages and EXCLUSION in messages
    assert messages == set(module.FAMILY_NOTES) | module.FAMILY_TERMINAL
    assert not set(module.FAMILY_NOTES) & module.FAMILY_TERMINAL
    for message, (category, note) in module.FAMILY_NOTES.items():
        assert message not in note and category.startswith("FAMILY_")


# --- review B1: a validator-rejected first answer still has verdicts to keep ---


async def test_flipped_applicability_after_a_validator_rejection_is_caught():
    bad = applicability_response()
    bad["assessments"][0]["exclusion_reason"] = "stray reason"  # validator rejection
    retry = applicability_response()
    retry["assessments"][1]["applicability"] = "APPLICABLE"
    with pytest.raises(reask.StepVerdictChanged):
        await assess(bad, retry)


async def test_unreadable_applicability_is_terminal_without_a_retry():
    bad = applicability_response()
    bad["assessments"][0]["applicability"] = "MAYBE"
    with pytest.raises(ValueError, match="invalid structured semantic output"):
        await assess(bad)


# --- second review: unmatched IDs and conflicting duplicates are unreadable ---


@pytest.mark.parametrize("change", [lambda m: m + " ", str.upper])
async def test_unmatched_mcu_id_in_a_rejected_answer_is_terminal(change):
    bad = applicability_response()
    bad["assessments"][0]["mcu_id"] = change(bad["assessments"][0]["mcu_id"])
    bad["assessments"][1]["exclusion_reason"] = "stray reason"
    retry = applicability_response()
    retry["assessments"][0]["applicability"] = "APPLICABLE"
    with pytest.raises(ValueError) as caught:
        _, provider, _ = await assess(bad, retry)
    assert not isinstance(caught.value, reask.StepVerdictChanged)


async def test_conflicting_duplicate_rows_are_terminal():
    bad = applicability_response()
    row = dict(bad["assessments"][0])
    row["applicability"] = "APPLICABLE" if row["applicability"] != "APPLICABLE" else "UNRESOLVED"
    row.pop("exclusion_reason", None)
    bad["assessments"].append(row)
    with pytest.raises(ValueError, match="assess all families exactly once"):
        await assess(bad)
