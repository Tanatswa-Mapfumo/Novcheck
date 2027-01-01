"""ADR-142: after a v4 part-scope re-ask, the next answer keeps every open question and
input quote of the rejected answers (opt-in; off, nothing changes)."""

import copy
import json
from typing import Any

import pytest

from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.scope_kept import KEPT_CATEGORY, HeldProposal, kept_faults
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.web.test_part_scope_reask import answer, idea
from tests.unit.web.test_semantic_recovery import SequentialProvider

V4 = "decomposition-a-v4"
QUESTION = "Which kind is it?"
UNKNOWN = "Power source not stated."
EXTRA = "Sensor controls relay"  # an exact excerpt of the input, not the statement


def _rich(*, trimmed: bool) -> dict[str, Any]:
    data = answer(V4, trimmed=trimmed)
    first = data["candidates"][0]
    first["unresolved_questions"] = [QUESTION]
    first["source_support"] = [*first["source_support"], EXTRA]
    data["global_unknowns"] = [*data["global_unknowns"], UNKNOWN]
    return data


def _without(data: dict[str, Any], what: str) -> dict[str, Any]:
    data = copy.deepcopy(data)
    first = data["candidates"][0]
    if what == "question":
        first["unresolved_questions"] = []
    elif what == "unknown":
        data["global_unknowns"] = [u for u in data["global_unknowns"] if u != UNKNOWN]
    elif what == "quote":
        first["source_support"] = [q for q in first["source_support"] if q != EXTRA]
    return data


async def _run(tmp_path, answers: list[dict[str, Any]], *, on: bool | None):
    provider = SequentialProvider(answers)
    extra = {} if on is None else {"scope_kept": on}
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True, **extra)
    try:
        result: Any = await runner.run(
            SemanticTaskSpec("decompose_a", V4, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    except (IndexError, ValueError) as error:  # refused, with no answer left to give
        result = error
    texts = [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]
    return result, texts


def test_the_extra_quote_is_an_excerpt_of_the_input() -> None:
    assert EXTRA in idea().original_input


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["question", "unknown", "quote"])
async def test_off_the_gap_stays_and_every_request_keeps_its_bytes(tmp_path, what):
    answers = [_rich(trimmed=False), _without(_rich(trimmed=True), what)]
    default, default_texts = await _run(tmp_path / "d", answers, on=None)
    off, off_texts = await _run(tmp_path / "o", answers, on=False)
    assert isinstance(default, MCUDecomposition) and default == off
    assert default_texts == off_texts and len(off_texts) == 2  # the loss is accepted


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["question", "unknown", "quote"])
async def test_on_a_dropped_question_unknown_or_quote_is_reasked(tmp_path, what):
    answers = [
        _rich(trimmed=False),
        _without(_rich(trimmed=True), what),
        _rich(trimmed=True),
    ]
    result, texts = await _run(tmp_path, answers, on=True)
    assert isinstance(result, MCUDecomposition) and len(texts) == 3
    assert f"Native rejection category {KEPT_CATEGORY}" in texts[2]
    assert "held proposal 1" in texts[2]
    shown = texts[2].split("Native rejection category")[1]
    assert QUESTION not in shown and UNKNOWN not in shown and EXTRA + '"' not in shown
    assert "Never drop an open question" in texts[0]  # the contract states the rule


@pytest.mark.asyncio
async def test_on_the_honest_answer_is_accepted_at_once(tmp_path):
    result, texts = await _run(tmp_path, [_rich(trimmed=False), _rich(trimmed=True)], on=True)
    assert isinstance(result, MCUDecomposition) and len(texts) == 2


@pytest.mark.asyncio
async def test_on_a_loss_never_fixed_ends_the_step_after_three_attempts(tmp_path):
    lossy = _without(_rich(trimmed=True), "question")
    result, texts = await _run(tmp_path, [_rich(trimmed=False), lossy, lossy], on=True)
    assert isinstance(result, ValueError) and len(texts) == 3


def test_a_framing_candidate_may_take_its_quotes_with_it() -> None:
    held = MCUDecomposition.model_validate(_rich(trimmed=False))
    framing = frozenset({3, 4})
    trimmed = MCUDecomposition.model_validate(_rich(trimmed=True))
    original = idea().original_input
    assert kept_faults([HeldProposal(1, held, framing)], trimmed, original) == ()
    # Without the framing naming, the same loss is a fault.
    assert kept_faults([HeldProposal(1, held, frozenset())], trimmed, original)


def test_faults_name_positions_never_text() -> None:
    held = MCUDecomposition.model_validate(_rich(trimmed=False))
    framing = frozenset({3, 4})
    lossy = MCUDecomposition.model_validate(_without(_rich(trimmed=True), "quote"))
    faults = kept_faults([HeldProposal(1, held, framing)], lossy, idea().original_input)
    assert faults == (
        "candidates[0] of held proposal 1: source_support 1 are no quote of this answer",
    )


async def _run_full(tmp_path, answers: list[dict[str, Any]], *, on: bool | None):
    """As _run, with every request whole (trusted and untrusted blocks, labels)."""
    provider = SequentialProvider(answers)
    extra = {} if on is None else {"scope_kept": on}
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True, **extra)
    try:
        result: Any = await runner.run(
            SemanticTaskSpec("decompose_a", V4, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    except (IndexError, ValueError) as error:
        result = error
    requests = [
        [(b.label, b.text, b.trusted_instruction) for b in r["context"]] for r in provider.requests
    ]
    return result, requests, runner


@pytest.mark.asyncio
async def test_off_whole_requests_and_records_are_byte_identical(tmp_path):
    answers = [_rich(trimmed=False), _without(_rich(trimmed=True), "question")]
    _, default, _ = await _run_full(tmp_path / "d", answers, on=None)
    _, off, _ = await _run_full(tmp_path / "o", answers, on=False)
    assert default == off
    for name in ("recovery-attempts.jsonl", "part-scope-v1.json"):
        assert (tmp_path / "d" / name).read_bytes() == (tmp_path / "o" / name).read_bytes()


@pytest.mark.asyncio
async def test_on_the_row_the_held_block_and_its_untrusted_sentence(tmp_path):
    answers = [
        _rich(trimmed=False),
        _without(_rich(trimmed=True), "quote"),
        _rich(trimmed=True),
    ]
    result, requests, _ = await _run_full(tmp_path, answers, on=True)
    assert isinstance(result, MCUDecomposition)
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert [r["native_category"] for r in rows] == ["PART_SCOPE_FRAMING", KEPT_CATEGORY]
    labels = [label for label, _, _ in requests[2]]
    assert "alpha_part_scope_held_proposal_1" in labels
    trusted = " ".join(t for _, t, trusted in requests[2] if trusted)
    assert "alpha_part_scope_held_proposal blocks" in trusted
    assert "copy each listed question" in trusted


@pytest.mark.asyncio
async def test_on_a_grounding_refusal_in_between_keeps_the_held_proposal(tmp_path):
    ungrounded = _without(_rich(trimmed=True), "question")
    ungrounded["candidates"][1]["source_support"] = ["Words that are not in the input."]
    answers = [
        _rich(trimmed=False),
        ungrounded,
        _without(_rich(trimmed=True), "question"),
    ]
    result, _, _ = await _run_full(tmp_path, answers, on=True)
    assert isinstance(result, ValueError)  # the last answer still lost the question
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert rows[-1]["native_category"] == KEPT_CATEGORY


@pytest.mark.asyncio
async def test_on_a_part_loss_and_a_question_loss_are_named_in_one_reask(tmp_path):
    lossy = _without(_rich(trimmed=True), "question")
    lossy["candidates"] = lossy["candidates"][1:]  # also loses an unnamed part
    lossy["combinations"] = [
        c
        for c in lossy["combinations"]
        if "mcu_sensor_controls_relay" not in c["combination"]["member_ids"]
    ]
    answers = [_rich(trimmed=False), lossy, _rich(trimmed=True)]
    result, requests, _ = await _run_full(tmp_path, answers, on=True)
    assert isinstance(result, MCUDecomposition)
    trusted = " ".join(t for _, t, trusted in requests[2] if trusted)
    assert (
        "PART_SCOPE_RETENTION" in trusted and "held proposal 1: unresolved_questions 0" in trusted
    )


def test_a_combination_quote_and_a_second_held_proposal_are_numbered() -> None:
    first = MCUDecomposition.model_validate(_rich(trimmed=False))
    second_data = _rich(trimmed=False)
    second_data["combinations"][0]["source_support"].append("Timer controls lamp")
    second = MCUDecomposition.model_validate(second_data)
    final = MCUDecomposition.model_validate(_rich(trimmed=True))
    held = [HeldProposal(1, first, frozenset({3, 4})), HeldProposal(2, second, frozenset({3, 4}))]
    faults = kept_faults(held, final, idea().original_input)
    assert faults == (
        "combinations[0] of held proposal 2: source_support 1 are no quote of this answer",
    )


def test_a_summary_candidate_keeps_its_quotes() -> None:
    held = MCUDecomposition.model_validate(_rich(trimmed=False))
    final = _rich(trimmed=True)
    final["candidates"][0]["source_support"] = [final["candidates"][0]["source_support"][0]]
    faults = kept_faults(
        [HeldProposal(1, held, frozenset())],
        MCUDecomposition.model_validate(final),
        idea().original_input,
    )
    assert any("candidates[0] of held proposal 1: source_support 1" in f for f in faults)


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["decomposition-a-v2", "decomposition-a-v3"])
async def test_on_a_run_without_part_scope_is_unchanged(tmp_path, version):
    answers = [answer(version, trimmed=False)]
    for ans in answers:
        ans["prompt_version"] = version
    results = []
    for on in (None, True):
        provider = SequentialProvider(copy.deepcopy(answers))
        extra = {} if on is None else {"scope_kept": on}
        runner = AlphaSemanticRunner(
            provider, recovery_dir=tmp_path / str(on), step_guards=True, **extra
        )
        result = await runner.run(
            SemanticTaskSpec("decompose_a", version, MCUDecomposition),
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
        results.append(
            (result, [[(b.label, b.text) for b in r["context"]] for r in provider.requests])
        )
    assert results[0] == results[1]
