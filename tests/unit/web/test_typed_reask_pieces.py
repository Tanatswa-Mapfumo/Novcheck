"""ADR-146 pieces 1, 2 and 4, each opt-in: a typed re-ask lists every check's faults at
once (positions, ids and fixed reasons, a stated limit, never answer text), shows the
baseline answer beside the last one with what was not kept by kind and id, and names
the two combination grounding messages with notes of their own. Off, every request is
byte-identical to the runner without them."""

import json

import pytest

from novelty_harness.mcu.reask_faults import ITEM_LIMIT, all_typed_faults, describe_all
from novelty_harness.mcu.typed_decomposition import (
    CARRIER_UNKNOWN,
    TYPED_A_VERSION,
    TYPED_NOT_KEPT,
    TypedDecomposition,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import (
    _COMBINATION_GROUNDING_NOTES,
    _TYPED_NOTES,
    ALL_FAULTS,
    BASELINE_SHOWN,
    COMBINATION_NOTES,
    AlphaSemanticRunner,
)
from tests.unit.mcu.test_typed_decomposition import answer, idea, typed, with_draw
from tests.unit.web.test_semantic_recovery import SequentialProvider

BAD_QUOTE = "a sentence that is not in the input at all"


async def run(tmp_path, answers, rules=frozenset()):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(
        provider, recovery_dir=tmp_path, step_guards=True, reask_rules=rules
    )
    result = await runner.run(
        SemanticTaskSpec("decompose_a", TYPED_A_VERSION, TypedDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    return result, provider.requests


def trusted(request) -> str:
    return "\n".join(b.text for b in request["context"] if b.trusted_instruction)


def labels(request) -> list[str]:
    return [b.label for b in request["context"]]


def _two_faults():
    """A grounding fault (a quote not in the input) and a typed fault (an unknown
    carrier) in one answer: the runner refuses the first only."""
    data = with_draw(answer(), carried_by=("mcu_ghost",))
    data["candidates"][1]["source_support"].append(BAD_QUOTE)
    return data


def _good():
    return with_draw(answer(), carried_by=("mcu_pump",))


def same(a, b) -> bool:
    return json.dumps(a, default=str, sort_keys=True) == json.dumps(b, default=str, sort_keys=True)


@pytest.mark.asyncio
async def test_off_every_request_is_byte_identical_to_the_runner_without_the_rules(tmp_path):
    answers = [_two_faults(), _good()]
    _, plain = await run(tmp_path / "a", answers)
    _, off = await run(tmp_path / "b", answers, frozenset({"not-a-rule"}))
    assert same(plain, off)
    assert "Every check on the rejected proposal" not in trusted(plain[1])


@pytest.mark.asyncio
async def test_piece_1_lists_every_check_at_once_without_answer_text(tmp_path):
    _, off = await run(tmp_path / "off", [_two_faults(), _good()])
    _, on = await run(tmp_path / "on", [_two_faults(), _good()], frozenset({ALL_FAULTS}))
    carrier = _TYPED_NOTES[CARRIER_UNKNOWN][0]
    assert carrier not in trusted(off[1])
    text = trusted(on[1])
    assert "[grounding and graph] candidates[1].source_support[1]:" in text
    assert f"[typed structure] {carrier} at candidates[9].carried_by." in text
    assert "[part scope] no fault." in text
    assert f"Rule {carrier}: " + _TYPED_NOTES[CARRIER_UNKNOWN][1] in text
    assert BAD_QUOTE not in text and "mcu_ghost" not in text
    # the first request is the same: the rule changes only what a re-ask says
    assert same(off[0], on[0])


def test_piece_1_states_its_limit_and_counts_what_it_does_not_show():
    data = answer()
    for c in data["candidates"]:
        c["source_support"] += [f"{BAD_QUOTE} {n}" for n in range(6)]
    faults = all_typed_faults(typed(data), idea())
    text = describe_all(faults, {})
    assert f"at most {ITEM_LIMIT} items are listed" in text
    total = sum(len(x or ()) for x in (faults.grounding, faults.scope, faults.typed))
    assert total > ITEM_LIMIT and f"{total - ITEM_LIMIT} more item(s) are not shown" in text


def test_piece_1_a_check_whose_needs_do_not_stand_is_not_guessed():
    # An unknown carrier: the checks that read where each carrier stands do not run.
    data = with_draw(answer(), carried_by=("mcu_ghost",))
    data["candidates"][0]["parent_id"] = "mcu_nowhere"
    faults = all_typed_faults(typed(data), idea())
    assert [m for m, _ in faults.typed or ()] == [CARRIER_UNKNOWN]


def _question_dropped():
    data = _good()
    data["candidates"][-1]["unresolved_questions"] = []
    return data


@pytest.mark.asyncio
async def test_piece_2_shows_the_baseline_and_what_was_not_kept_by_kind_and_id(tmp_path):
    first = with_draw(answer(), carried_by=("mcu_ghost",))
    answers = [first, _question_dropped(), _good()]
    _, off = await run(tmp_path / "off", answers)
    result, on = await run(tmp_path / "on", answers, frozenset({BASELINE_SHOWN}))
    assert isinstance(result, TypedDecomposition) and len(on) == 3
    kept = _TYPED_NOTES[TYPED_NOT_KEPT][0]
    assert kept in trusted(off[2]) and kept in trusted(on[2])
    assert "alpha_typed_baseline_proposal" not in labels(off[2])
    assert "alpha_typed_baseline_proposal" in labels(on[2])
    baseline = next(b for b in on[2]["context"] if b.label == "alpha_typed_baseline_proposal")
    assert not baseline.trusted_instruction
    assert json.loads(baseline.text)["candidates"][-1]["carried_by"] == ["mcu_ghost"]
    assert "Not kept (kind and id): QUESTION mcu_draw." in trusted(on[2])
    # not shown after a refusal of another kind
    assert "alpha_typed_baseline_proposal" not in labels(on[1])
    assert same(off[:2], on[:2])


def _combination_support_invented():
    data = answer()
    data["combinations"][0]["source_support"] = [BAD_QUOTE]
    data["combinations"][0]["combination"]["statement"] = BAD_QUOTE
    return data


@pytest.mark.asyncio
async def test_piece_4_names_the_combination_grounding_message(tmp_path):
    answers = [_combination_support_invented(), answer()]
    _, off = await run(tmp_path / "off", answers)
    _, on = await run(tmp_path / "on", answers, frozenset({COMBINATION_NOTES}))
    assert "Native rejection category NATIVE_GROUNDING_REJECTED" in trusted(off[1])
    assert "Native rejection category COMBINATION_NOT_IN_SUPPORT" in trusted(on[1])
    assert "the combination statement must occur verbatim" in trusted(on[0])
    assert "the combination statement must occur verbatim" not in trusted(off[0])


@pytest.mark.asyncio
async def test_all_three_together_and_a_good_answer_costs_nothing_more(tmp_path):
    _, off = await run(tmp_path / "off", [answer()])
    _, on = await run(
        tmp_path / "on", [answer()], frozenset({ALL_FAULTS, BASELINE_SHOWN, COMBINATION_NOTES})
    )
    assert len(on) == 1
    # On a first request the two combination notes, at the contract's end, are the
    # only difference.
    notes = " ".join(note for _, note in _COMBINATION_GROUNDING_NOTES.values())
    head, tail = trusted(off[0]).split("\nRequired native protocol")
    assert trusted(on[0]) == head + " " + notes + "\nRequired native protocol" + tail
