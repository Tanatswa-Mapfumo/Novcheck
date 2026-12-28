"""ADR-116: one decomposition re-ask names the items of every rule, on v4 prompts only."""

import pytest

from novelty_harness.mcu.decomposition import validate_decomposition
from novelty_harness.mcu.decomposition_faults import (
    COMBINATION_RELATION_RULE,
    RULE,
    VALIDATOR_ORDER,
    all_decomposition_faults,
    decomposition_faults,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.reference_prompts import (
    PART_SCOPE_A_INSTRUCTION,
    PART_SCOPE_A_VERSION,
    PART_SCOPE_B_INSTRUCTION,
    PART_SCOPE_B_VERSION,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.web.test_part_scope_reask import answer, idea
from tests.unit.web.test_semantic_recovery import SequentialProvider

MECHANISM = "candidates[1].mcu.mechanism: not copied exactly"
FEATURE = "candidates[0].mcu.features[0].concept: does not occur"
ENDPOINTS = "candidates[0].mcu.relationships[0]: no source_support excerpt contains both"
LINK = "combinations[0].combination.relationships[0]: its relation words do not appear"


def three_layers(version: str) -> dict[str, object]:
    """A valid answer broken in three rules at once, like the paid test's B answer 1."""
    data = answer(version, trimmed=True)
    candidates = data["candidates"]
    candidates[1]["mcu"]["mechanism"] = "an invented mechanism"  # type: ignore[index]
    candidates[0]["mcu"]["features"][0]["concept"] = "invented concept"  # type: ignore[index]
    combination = data["combinations"][0]["combination"]  # type: ignore[index]
    first, second = combination["member_ids"]
    combination["relationships"] = [{"subject": second, "relation": "starts", "object": first}]
    return data


def test_the_order_covers_every_rule_the_validator_raises() -> None:
    assert len(set(VALIDATOR_ORDER)) == len(VALIDATOR_ORDER) == 13
    assert VALIDATOR_ORDER[0] == "candidate support absent from original"
    assert VALIDATOR_ORDER[-1] == "combination relationship predicate lacks input support"


def test_every_rules_items_are_named_once_in_validator_order() -> None:
    result = MCUDecomposition.model_validate(three_layers(PART_SCOPE_A_VERSION))
    original = idea().original_input
    with pytest.raises(ValueError, match="unsupported feature concept"):
        validate_decomposition(result, original)  # candidate 0 is checked first
    first_rule = decomposition_faults("unsupported feature concept", result, original)
    assert len(first_rule) == 1 and first_rule[0].startswith(FEATURE)
    items, rule = all_decomposition_faults(result, original)
    assert [i.split(":")[0] for i in items] == [
        "candidates[1].mcu.mechanism",
        "candidates[0].mcu.features[0].concept",
        "candidates[0].mcu.relationships[0]",  # its endpoint concept was changed too
        "combinations[0].combination.relationships[0]",
    ]
    assert rule == RULE + COMBINATION_RELATION_RULE
    assert "invented" not in " ".join(items)


def test_the_endpoint_sentence_rides_only_with_a_combination_item() -> None:
    data = three_layers(PART_SCOPE_A_VERSION)
    data["combinations"][0]["combination"]["relationships"] = []  # type: ignore[index]
    items, rule = all_decomposition_faults(
        MCUDecomposition.model_validate(data), idea().original_input
    )
    assert len(items) == 3 and rule == RULE


def test_a_valid_answer_names_nothing() -> None:
    result = MCUDecomposition.model_validate(answer(PART_SCOPE_A_VERSION, trimmed=True))
    assert all_decomposition_faults(result, idea().original_input) == ((), RULE)


async def retry_text(tmp_path, version: str) -> str:
    provider = SequentialProvider([three_layers(version), answer(version, trimmed=True)])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    await runner.run(
        SemanticTaskSpec("decompose_a", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert len(provider.requests) == 2
    retry = provider.requests[1]
    return "\n".join(b.text for b in retry["context"] if b.trusted_instruction)


@pytest.mark.asyncio
async def test_a_v4_reask_names_all_three_rules_and_the_endpoint_sentence(tmp_path):
    retry = await retry_text(tmp_path, PART_SCOPE_A_VERSION)
    for item in (MECHANISM, FEATURE, ENDPOINTS, LINK):
        assert item in retry
    assert COMBINATION_RELATION_RULE in retry
    assert "invented" not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_an_earlier_version_still_names_only_the_first_rule(tmp_path):
    retry = await retry_text(tmp_path, "decomposition-a-v2")
    assert FEATURE in retry
    assert MECHANISM not in retry and LINK not in retry
    assert COMBINATION_RELATION_RULE not in retry


def test_v4_keeps_steps_in_the_statement_and_names_the_endpoint_rule() -> None:
    assert (PART_SCOPE_A_VERSION, PART_SCOPE_B_VERSION) == (
        "decomposition-a-v4",
        "decomposition-b-v4",
    )
    for text in (PART_SCOPE_A_INSTRUCTION, PART_SCOPE_B_INSTRUCTION):
        assert "steps as relationships" not in text
        assert "do not turn the steps into\ncombination relationships" in text
        assert "add that name,\nexactly as written, as a feature of the member" in text


def test_the_counted_disagreement_opening_is_the_reconciliation_text() -> None:
    """ADR-116: the finish check counts combination-link disagreements by this opening."""
    from novelty_harness.mcu.alignment import DecompositionAlignment
    from novelty_harness.mcu.critic import ReconciliationProposal
    from novelty_harness.mcu.reconciliation import (
        COMBINATION_DISAGREEMENT,
        derive_reconciliation_result,
    )

    left = MCUDecomposition.model_validate(answer(PART_SCOPE_A_VERSION, trimmed=True))
    data = answer(PART_SCOPE_A_VERSION, trimmed=True)
    data["strategy"] = "RELATIONSHIP_FOCUSED"
    combination = data["combinations"][0]["combination"]  # type: ignore[index]
    first, second = combination["member_ids"]
    combination["relationships"] = [{"subject": second, "relation": "enables", "object": first}]
    right = MCUDecomposition.model_validate(data)
    ids = [c.mcu.mcu_id for c in left.candidates]
    proposal = ReconciliationProposal.model_validate(
        {
            "candidates": [c.model_dump() for c in left.candidates],
            "combinations": [c.model_dump() for c in left.combinations],
            "resolutions": [
                {"strategy": s, "input_mcu_id": i, "output_mcu_ids": [i], "reason": "kept"}
                for s in (left.strategy, right.strategy)
                for i in ids
            ],
            "structural_tests": [],
            "unresolved_disagreements": [],
            "prompt_version": "critic-v1",
        }
    )
    alignment = DecompositionAlignment.model_validate(
        {"pairs": [], "unmatched_left": [], "unmatched_right": []}
    )
    result = derive_reconciliation_result(left, right, alignment, proposal)
    assert [d for d in result.unresolved_disagreements if d.startswith(COMBINATION_DISAGREEMENT)]
    assert result.decomposition_stability == "MATERIAL_DISAGREEMENT"
    # ADR-122 stem-v1: a reading that gives no links (the left one here) never
    # disagrees; the other reading's link stands.
    assert not left.combinations[0].combination.relationships
    stem = derive_reconciliation_result(
        left, right, alignment, proposal, combination_links="stem-v1"
    )
    assert not [d for d in stem.unresolved_disagreements if d.startswith(COMBINATION_DISAGREEMENT)]

    def reading(strategy: str, links: list[tuple[str, str, str]]) -> MCUDecomposition:
        data = answer(PART_SCOPE_A_VERSION, trimmed=True)
        data["strategy"] = strategy
        data["combinations"][0]["combination"]["relationships"] = [  # type: ignore[index]
            {"subject": s, "relation": r, "object": o} for s, r, o in links
        ]
        return MCUDecomposition.model_validate(data)

    def disagrees(a_links, b_links, rule) -> bool:
        result = derive_reconciliation_result(
            reading("INDEPENDENCE_FOCUSED", a_links),
            reading("RELATIONSHIP_FOCUSED", b_links),
            alignment,
            proposal,
            combination_links=rule,
        )
        return any(d.startswith(COMBINATION_DISAGREEMENT) for d in result.unresolved_disagreements)

    a_links = [(second, "activates", first), (first, "signals", second)]
    reworded = [(second, "triggers", first), (first, "notifies", second)]
    assert disagrees(a_links, reworded, "exact-v1")
    assert not disagrees(a_links, reworded, "stem-v1")
    # Opposite directions, and different known stems, still disagree.
    assert disagrees([(second, "activates", first)], [(first, "activates", second)], "stem-v1")
    assert disagrees([(second, "powers", first)], [(second, "measures", first)], "stem-v1")


def test_the_order_is_exactly_the_messages_the_validator_raises() -> None:
    """A new validator rule must join VALIDATOR_ORDER (review minor 6)."""
    import ast
    import inspect

    from novelty_harness.mcu import decomposition

    raised: list[str] = []
    for function in (
        decomposition.validate_candidate,
        decomposition.validate_graph,
        decomposition.validate_decomposition,
    ):
        for node in ast.walk(ast.parse(inspect.getsource(function))):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                raised += [a.value for a in node.exc.args if isinstance(a, ast.Constant)]
    assert set(raised) == set(VALIDATOR_ORDER)


def _malformed(change) -> MCUDecomposition:  # noqa: ANN001
    data = answer(PART_SCOPE_A_VERSION, trimmed=True)
    change(data)
    return MCUDecomposition.model_validate(data)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["candidates"][1]["mcu"].update(mcu_id=d["candidates"][0]["mcu"]["mcu_id"]),
        lambda d: d["candidates"].pop(),
        lambda d: d["candidates"][0]["mcu"]["features"][1].update(
            feature_id=d["candidates"][0]["mcu"]["features"][0]["feature_id"]
        ),
        lambda d: d["combinations"][0]["combination"].update(
            combination_id=d["candidates"][0]["mcu"]["mcu_id"]
        ),
        lambda d: d["combinations"][0]["combination"]["relationships"].append(
            {"subject": "unknown", "relation": "starts", "object": "other"}
        ),
    ],
)
def test_malformed_answers_are_named_without_raising(change) -> None:  # noqa: ANN001
    result = _malformed(change)
    with pytest.raises(ValueError):
        validate_decomposition(result, idea().original_input)
    items, _ = all_decomposition_faults(result, idea().original_input)
    assert items and all(
        item.split(":")[0].startswith(("candidates[", "combinations[")) for item in items
    )


def test_a_dangling_link_does_not_bring_the_endpoint_sentence() -> None:
    result = _malformed(
        lambda d: d["combinations"][0]["combination"]["relationships"].append(
            {"subject": "unknown", "relation": "starts", "object": "other"}
        )
    )
    items, rule = all_decomposition_faults(result, idea().original_input)
    assert any("is not one of its member_ids" in i for i in items) and rule == RULE


@pytest.mark.asyncio
async def test_the_earlier_version_reask_detail_is_the_first_rule_text_exactly(tmp_path):
    from novelty_harness.runtime.semantic.fault_text import describe

    version = "decomposition-a-v2"
    retry = await retry_text(tmp_path, version)
    result = MCUDecomposition.model_validate(three_layers(version))
    expected = describe(
        decomposition_faults("unsupported feature concept", result, idea().original_input), RULE
    )
    assert expected and expected in retry
