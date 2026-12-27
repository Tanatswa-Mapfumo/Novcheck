"""ADR-114: the part-scope plan uses plan v4 and re-asks a group standing beside a group
whose statement it contains, once, by position, through the unchanged ADR-053 loop."""

import json

import pytest

from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.part_scope import CONTAINED_MESSAGE
from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions
from novelty_harness.mcu.reference_prompts import _PART_SCOPE as PART_SCOPE_TEXT
from novelty_harness.mcu.reference_reask import PLAN_NOTES
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs
from tests.unit.mcu.test_reference_reask import calls, instruction
from tests.unit.mcu.test_reference_understanding import ReferenceLLM, merged_fixture_plan


def answers(*plans):
    """Each plan in turn: "identity" keeps decomposition A and B's identical parts as
    separate groups (a group beside a group with the same statement); "merged" folds them."""
    pending = list(plans)

    def factory(inventory):
        kind = pending.pop(0) if pending else "merged"
        return (
            identity_reference_plan(inventory)
            if kind == "identity"
            else merged_fixture_plan(inventory)
        )

    return factory


async def reconcile(tmp_path, *plans, part_scope):
    provider = ReferenceLLM(plan_factory=answers(*plans))
    idea, left, right = reference_inputs()
    alignment = await align_decompositions(left, right)
    result = await reconcile_reference_decompositions(
        idea,
        left,
        right,
        alignment,
        runner=AlphaSemanticRunner(provider, recovery_dir=tmp_path),
        part_scope=part_scope,
    )
    return result, calls(provider, "plan_mcu_reconciliation")


@pytest.mark.asyncio
async def test_a_summary_beside_its_contents_is_reasked_once_by_position(tmp_path):
    result, plans = await reconcile(tmp_path, "identity", "merged", part_scope=True)
    assert len(plans) == 2 and len(result.mcus) == 2
    first, retry = instruction(plans[0]), instruction(plans[1])
    assert "Part scope (ADR-114)" in first
    assert plans[0][3].metadata["prompt_version"] == "mcu-reference-plan-v4"
    category, note = PLAN_NOTES[CONTAINED_MESSAGE]
    assert category in retry and note in retry and CONTAINED_MESSAGE not in retry
    assert "its statement contains the statement of groups[" in retry
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert [r["native_category"] for r in rows] == [category]


@pytest.mark.asyncio
async def test_without_the_selector_the_same_answer_is_accepted_with_the_v3_text(tmp_path):
    result, plans = await reconcile(tmp_path, "identity", part_scope=False)
    assert len(plans) == 1 and len(result.mcus) == 4
    text = instruction(plans[0])
    assert plans[0][3].metadata["prompt_version"] == "mcu-reference-plan-v3"
    assert PART_SCOPE_TEXT.strip()[:40] not in text
    assert "Part scope (ADR-114)" not in text
