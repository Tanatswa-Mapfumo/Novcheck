"""Live smoke run 06 alignment: the request must name the unresolved pairs.

Fixture: the exact MCU decompositions A/B and the align_mcus model answer saved by
live-smoke-02 on 2026-12-13 (run 6). alignment-v1 sent the whole decompositions but
never said which pairs were unresolved; the model mapped all five same-meaning pairs,
including (mcu_only_indoors, mcu_only_indoors), which was already EQUIVALENT
deterministically, and the strict reference check failed the run.
"""

import json
from pathlib import Path

import pytest

from novelty_harness.mcu.alignment import ALIGNMENT_VERSION, align_decompositions
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM

FIXTURE = Path(__file__).parents[2] / "fixtures" / "live_smoke_06"
EQUIVALENT_PAIR = ("mcu_only_indoors", "mcu_only_indoors")
UNRESOLVED_PAIRS = [
    ("mcu_sensor_controls_relay", "mcu_sensor_controls_relay"),
    ("mcu_sensor_controls_relay", "mcu_sensor_enables_timer"),
    ("mcu_timer_controls_lamp", "mcu_timer_controls_lamp"),
    ("mcu_timer_controls_lamp", "mcu_sensor_enables_timer"),
    ("mcu_sensor_enables_timer", "mcu_sensor_controls_relay"),
    ("mcu_sensor_enables_timer", "mcu_timer_controls_lamp"),
    ("mcu_sensor_enables_timer", "mcu_sensor_enables_timer"),
    ("mcu_relay_controller_less_energy", "mcu_energy_comparison"),
]


def decompositions():
    return tuple(
        MCUDecomposition.model_validate_json((FIXTURE / name).read_text())
        for name in ("mcu_candidates_A.json", "mcu_candidates_B.json")
    )


def live_answer():
    answer = json.loads((FIXTURE / "alignment_v1_answer.json").read_text())
    assert answer["prompt_version"] == "alignment-v1"
    answer["prompt_version"] = ALIGNMENT_VERSION
    return answer


async def run(answer):
    llm = RecordedLLM({"align_mcus": answer})
    result = await align_decompositions(*decompositions(), runner=SemanticRunner(llm))
    return llm, result


async def test_request_lists_exactly_the_unresolved_pairs_asked_about():
    answer = live_answer()
    answer["mappings"] = []
    llm, _ = await run(answer)
    [(task, _, context, _)] = llm.requests
    assert task == "align_mcus"
    blocks = {b.label: b.text for b in context}
    listed = [(p["left_mcu_id"], p["right_mcu_id"]) for p in json.loads(blocks["unresolved_pairs"])]
    assert listed == UNRESOLVED_PAIRS
    assert EQUIVALENT_PAIR not in listed


async def test_instruction_is_v2_and_restricts_mappings_to_listed_pairs():
    answer = live_answer()
    answer["mappings"] = []
    llm, _ = await run(answer)
    [(_, _, context, _)] = llm.requests
    instruction = next(b.text for b in context if b.label == "system_instruction")
    assert ALIGNMENT_VERSION == "alignment-v2"
    assert "prompt_version: alignment-v2" in instruction
    assert "only for pairs listed in unresolved_pairs" in instruction
    assert "at most one mapping per listed pair" in instruction
    assert "Never infer equivalence from text similarity or topology alone" in instruction


async def test_mapping_for_an_already_equivalent_pair_still_fails_strictly():
    answer = live_answer()
    assert EQUIVALENT_PAIR in {(m["left_mcu_id"], m["right_mcu_id"]) for m in answer["mappings"]}
    with pytest.raises(ValueError, match="invalid semantic alignment references"):
        await run(answer)


async def test_v2_answer_omitting_the_equivalent_pair_is_accepted():
    answer = live_answer()
    answer["mappings"] = [
        m for m in answer["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    mapped = {(m["left_mcu_id"], m["right_mcu_id"]) for m in answer["mappings"]}
    assert len(mapped) == 4 and mapped <= set(UNRESOLVED_PAIRS)
    _, result = await run(answer)
    relations = {(p.left_mcu_id, p.right_mcu_id): p for p in result.pairs}
    assert {k for k, p in relations.items() if p.relation == "EQUIVALENT"} == {EQUIVALENT_PAIR}
    # Decomposition B fills `mechanism` with the predicate while A leaves it null, so the
    # existing material-scope rule keeps these model mappings from upgrading the pairs.
    for key in mapped:
        assert relations[key].relation == "UNRESOLVED"
        assert relations[key].relationship_differences == (
            "Material mechanism/purpose/effect/context differs",
        )
