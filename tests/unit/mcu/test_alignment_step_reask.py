"""ADR-056: the align_mcus reference check is visible to AlphaSemanticRunner on the
reference profile, so "invalid semantic alignment references" gets the runner's
fixed-note recovery: exactly one retry, guarded so it cannot add mappings for pairs
the first answer left out or change the feature pairs it gave (review M1)."""

import json
from copy import deepcopy

import pytest

from novelty_harness.mcu import alignment
from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CATEGORY, StepVerdictChanged
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase2 import candidate
from tests.unit.mcu.test_alignment import pair
from tests.unit.web.test_semantic_recovery import SequentialProvider

REFERENCES = "invalid semantic alignment references"


def unresolved():
    c = candidate("mcu_b")
    c["mcu"]["features"][0]["concept"] = "probe"
    c["mcu"]["features"][1]["concept"] = "switch"
    return pair(right=c)


VALID = {
    "prompt_version": "alignment-v2",
    "mappings": [
        {
            "left_mcu_id": "mcu_control",
            "right_mcu_id": "mcu_b",
            "feature_pairs": [
                {"left_feature_id": "F1", "right_feature_id": "F1"},
                {"left_feature_id": "F2", "right_feature_id": "F2"},
            ],
            "explanation": "Aliases for the same supplied mechanism",
        }
    ],
}


def foreign():
    data = deepcopy(VALID)
    data["mappings"].append({**data["mappings"][0], "right_mcu_id": "mcu_absent"})
    return data


async def test_foreign_pair_is_renoted_inside_the_runner_and_then_aligned(tmp_path):
    provider = SequentialProvider([foreign(), VALID])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await align_decompositions(*unresolved(), runner=runner)
    assert result.pairs[0].relation == "EQUIVALENT"
    assert len(provider.requests) == 2
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    category, note = alignment.ALIGNMENT_NOTES[REFERENCES]
    assert [r["native_category"] for r in rows] == [category]
    text = next(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    assert note in text and REFERENCES not in text


def rows(tmp_path):
    lines = (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()
    return [json.loads(x) for x in lines]


async def test_repeated_foreign_pair_is_terminal_after_exactly_one_retry(tmp_path):
    provider = SequentialProvider([foreign(), foreign(), VALID])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(ValueError):
        await align_decompositions(*unresolved(), runner=runner)
    assert len(provider.requests) == 2
    assert [r["will_retry"] for r in rows(tmp_path)] == [True, False]


def only_foreign():
    data = foreign()
    data["mappings"] = data["mappings"][1:]
    return data


def swapped_features():
    data = foreign()
    data["mappings"][0]["feature_pairs"] = [
        {"left_feature_id": "F1", "right_feature_id": "F2"},
        {"left_feature_id": "F2", "right_feature_id": "F1"},
    ]
    return data


@pytest.mark.parametrize("first", [only_foreign, swapped_features])
async def test_retry_may_not_add_pairs_or_change_feature_pairs(tmp_path, first):
    provider = SequentialProvider([first(), VALID])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    with pytest.raises(StepVerdictChanged):
        await align_decompositions(*unresolved(), runner=runner)
    assert len(provider.requests) == 2
    assert [r["native_category"] for r in rows(tmp_path)][-1] == STEP_VERDICT_CATEGORY


async def test_legacy_runner_is_unchanged(tmp_path):
    provider = SequentialProvider([foreign(), VALID])
    with pytest.raises(ValueError, match=REFERENCES):
        await align_decompositions(
            *unresolved(), runner=AlphaSemanticRunner(provider, recovery_dir=tmp_path)
        )
    assert len(provider.requests) == 1


def test_every_alignment_check_message_is_classified():
    import ast
    from pathlib import Path

    tree = ast.parse(Path(alignment.__file__).read_text())
    found = {
        node.exc.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Raise)
        and isinstance(node.exc, ast.Call)
        and getattr(node.exc.func, "id", None) == "ValueError"
        and node.exc.args
        and isinstance(node.exc.args[0], ast.Constant)
    }
    assert found == set(alignment.ALIGNMENT_NOTES) | alignment.ALIGNMENT_TERMINAL
