"""ADR-139: one retry of an unreadable decomposition answer, inside the three attempts."""

import json
from typing import Any

import pytest

from novelty_harness.intake.sufficiency import SufficiencyReasoning
from novelty_harness.mcu.alignment import ALIGNMENT_V3_VERSION, AlignmentProposal
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.reask import UNREADABLE_CATEGORY, UNREADABLE_NOTE
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticTaskSpec,
)
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.step_reask import Cut, TruncatingLLM
from tests.unit.web.test_part_scope_reask import answer, idea

VERSION = "decomposition-a-v4"
SECRET_CUT = '{"strategy":"INDEPENDENCE_FOCUSED","prompt_version":"x","prompt_version":"x"'


def good() -> dict[str, Any]:
    return answer(VERSION, trimmed=True)


def ungrounded() -> dict[str, Any]:
    data = json.loads(json.dumps(good()))
    data["candidates"][0]["source_support"] = ["a sentence that is not in the original input"]
    return data


async def run(tmp_path, replies: list[Any], *, retry: bool = True, task: str = "decompose_a"):
    provider = TruncatingLLM({}, {task: replies})
    runner = AlphaSemanticRunner(
        provider, recovery_dir=tmp_path, step_guards=True, decomposition_unreadable_retry=retry
    )
    spec = SemanticTaskSpec(task, VERSION.replace("-a-", f"-{task[-1]}-"), MCUDecomposition)
    try:
        result: Any = await runner.run(
            spec,
            "Decompose.",
            [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
        )
    except SemanticOutputValidationError as error:
        result = error
    rows_path = tmp_path / "recovery-attempts.jsonl"
    rows = [json.loads(x) for x in rows_path.read_text().splitlines()] if rows_path.exists() else []
    return result, provider.requests, rows


def trusted(request: tuple[Any, ...]) -> str:
    return "\n".join(b.text for b in request[2] if b.trusted_instruction)


def untrusted(request: tuple[Any, ...]) -> str:
    return "\n".join(b.text for b in request[2] if not b.trusted_instruction)


@pytest.mark.asyncio
async def test_an_unparsable_answer_is_retried_once_with_the_error_named(tmp_path):
    result, requests, rows = await run(tmp_path, [Cut(SECRET_CUT, "UNPARSABLE"), good()])
    assert isinstance(result, MCUDecomposition) and len(requests) == 2
    assert UNREADABLE_NOTE in trusted(requests[1]) and UNREADABLE_CATEGORY in trusted(requests[1])
    assert SECRET_CUT not in untrusted(requests[1])  # the unreadable answer is never shown
    assert [(r["attempt"], r["native_category"], r["unreadable_kind"]) for r in rows] == [
        (1, UNREADABLE_CATEGORY, "UNPARSABLE")
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("task", ["decompose_a", "decompose_b"])
async def test_a_cut_off_answer_is_retried_on_both_decompositions(tmp_path, task):
    result, requests, _ = await run(tmp_path, [Cut(SECRET_CUT), good()], task=task)
    assert isinstance(result, MCUDecomposition) and len(requests) == 2


@pytest.mark.asyncio
async def test_without_the_rule_an_unreadable_answer_still_ends_the_step(tmp_path):
    result, requests, rows = await run(
        tmp_path, [Cut(SECRET_CUT, "UNPARSABLE"), good()], retry=False
    )
    assert isinstance(result, SemanticOutputValidationError) and len(requests) == 1
    assert result.audit.validation_state == "PROVIDER_FAILURE" and rows == []


@pytest.mark.asyncio
async def test_sample_3_order_grounding_reask_then_unreadable_then_accepted(tmp_path):
    result, requests, rows = await run(
        tmp_path, [ungrounded(), Cut(SECRET_CUT, "UNPARSABLE"), good()]
    )
    assert isinstance(result, MCUDecomposition) and len(requests) == 3
    third = requests[2]
    # The first rejection's feedback and rejected proposal stay for the last attempt.
    assert "alpha_rejected_proposal" in {b.label for b in third[2]}
    assert "a sentence that is not in the original input" in untrusted(third)
    assert UNREADABLE_NOTE in trusted(third)
    assert [r["error_type"] for r in rows] == ["GroundingError", "SemanticOutputValidationError"]
    assert rows[1]["native_category"] == UNREADABLE_CATEGORY


@pytest.mark.asyncio
async def test_only_one_unreadable_retry_per_step(tmp_path):
    result, requests, _ = await run(tmp_path, [Cut(SECRET_CUT), Cut(SECRET_CUT), good()])
    assert isinstance(result, SemanticOutputValidationError) and len(requests) == 2


@pytest.mark.asyncio
async def test_the_three_attempt_limit_holds(tmp_path):
    result, requests, _ = await run(
        tmp_path, [ungrounded(), ungrounded(), Cut(SECRET_CUT, "UNPARSABLE"), good()]
    )
    assert isinstance(result, SemanticOutputValidationError) and len(requests) == 3
    assert result.audit.validation_state == "PROVIDER_FAILURE"


@pytest.mark.asyncio
async def test_other_kinds_of_provider_failure_are_not_retried(tmp_path):
    result, requests, _ = await run(tmp_path, [Cut(SECRET_CUT, "OTHER"), good()])
    assert isinstance(result, SemanticOutputValidationError) and len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("task", "version", "model"),
    [
        ("assess_sufficiency", "sufficiency-v2", SufficiencyReasoning),
        ("align_decompositions", ALIGNMENT_V3_VERSION, AlignmentProposal),
    ],
)
async def test_the_rule_on_another_step_ends_at_once_and_leaves_the_kept_answer(
    tmp_path, task, version, model
):
    """Mac review m1: with the rule named, only the two decomposition steps read a kept
    unreadable answer; any other step ends at once and its entry stays unconsumed."""
    provider = TruncatingLLM({}, {task: [Cut(SECRET_CUT, "UNPARSABLE"), Cut(SECRET_CUT)]})
    runner = AlphaSemanticRunner(
        provider, recovery_dir=tmp_path, step_guards=True, decomposition_unreadable_retry=True
    )
    with pytest.raises(SemanticOutputValidationError) as caught:
        await runner.run(SemanticTaskSpec(task, version, model), "Do it.", [])
    assert len(provider.requests) == 1
    assert caught.value.audit.validation_state == "PROVIDER_FAILURE"
    assert caught.value.unreadable is None
    assert list(provider.kept) == ["cut-1"]  # never read, so never consumed


@pytest.mark.asyncio
@pytest.mark.parametrize("task", ["decompose_a", "decompose_b"])
async def test_a_cut_off_typed_answer_is_retried_too(tmp_path, task):
    """The Mac's review S1 (stacked ref): with ADR-140's typed answer (v5) a cut-off
    answer gets ADR-139's retry and recovery row, exactly as a v4 answer does."""
    from novelty_harness.mcu.typed_decomposition import (
        TYPED_A_VERSION,
        TYPED_B_VERSION,
        TypedDecomposition,
    )
    from tests.unit.mcu import test_typed_decomposition as typed_case

    version = TYPED_A_VERSION if task == "decompose_a" else TYPED_B_VERSION
    strategy = "INDEPENDENCE_FOCUSED" if task == "decompose_a" else "RELATIONSHIP_FOCUSED"
    reply = typed_case.answer(strategy=strategy, prompt_version=version)
    provider = TruncatingLLM({}, {task: [Cut(SECRET_CUT), reply]})
    runner = AlphaSemanticRunner(
        provider, recovery_dir=tmp_path, step_guards=True, decomposition_unreadable_retry=True
    )
    result = await runner.run(
        SemanticTaskSpec(task, version, TypedDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=typed_case.idea().model_dump_json())],
    )
    assert isinstance(result, TypedDecomposition) and len(provider.requests) == 2
    rows = [json.loads(x) for x in (tmp_path / "recovery-attempts.jsonl").read_text().splitlines()]
    assert [(r["attempt"], r["native_category"], r["unreadable_kind"]) for r in rows] == [
        (1, UNREADABLE_CATEGORY, "OUTPUT_LIMIT")
    ]
