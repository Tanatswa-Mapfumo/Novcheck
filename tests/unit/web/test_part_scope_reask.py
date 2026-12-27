"""ADR-114: a framing candidate gets one named re-ask on a part-scope decomposition only."""

import json

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticTaskSpec
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_reference_plan_faults import FIXTURES
from tests.unit.web.test_semantic_recovery import SequentialProvider

ROOT = FIXTURES / "live_smoke_04"


def idea() -> CanonicalIdeaRepresentation:
    return CanonicalIdeaRepresentation.model_validate_json((ROOT / "cir.json").read_text())


def answer(version: str, *, trimmed: bool) -> dict[str, object]:
    data = json.loads((ROOT / "mcu_candidates_A.json").read_text())
    data["prompt_version"] = version
    if trimmed:
        removed = {c["mcu"]["mcu_id"] for c in data["candidates"][3:5]}
        data["candidates"] = data["candidates"][:3]
        data["combinations"] = [
            c for c in data["combinations"] if not removed & set(c["combination"]["member_ids"])
        ]
    return data


async def run(tmp_path, version: str, answers: list[dict[str, object]]):
    provider = SequentialProvider(answers)
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_a", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    texts = [
        "\n".join(b.text for b in r["context"] if b.trusted_instruction) for r in provider.requests
    ]
    return result, texts


@pytest.mark.asyncio
async def test_framing_candidates_are_named_and_the_trimmed_answer_is_accepted(tmp_path):
    version = "decomposition-a-v3"
    result, texts = await run(
        tmp_path, version, [answer(version, trimmed=False), answer(version, trimmed=True)]
    )
    assert len(result.candidates) == 3
    first, retry = texts
    assert "PART_SCOPE_FRAMING" not in first.split("Native validation contract")[0]
    assert "Never delete a component, mechanism or step." in first
    assert "Native rejection category PART_SCOPE_FRAMING" in retry
    assert "candidates[3]: its statement only restates the idea's constraints[0]" in retry
    assert "candidates[4]: its statement only restates the idea's claimed_advantages[0]" in retry
    assert "Only indoors" not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_the_earlier_version_accepts_the_same_answer_and_keeps_its_bytes(tmp_path):
    version = "decomposition-a-v2"
    result, texts = await run(tmp_path, version, [answer(version, trimmed=False)])
    assert len(result.candidates) == 5 and len(texts) == 1
    assert "Never delete a component, mechanism or step." not in texts[0]


def side(name: str, version: str, *, trimmed: bool) -> dict[str, object]:
    data = json.loads((ROOT / f"mcu_candidates_{name}.json").read_text())
    data["prompt_version"] = version
    if trimmed:
        removed = {c["mcu"]["mcu_id"] for c in data["candidates"][3:5]}
        data["candidates"] = data["candidates"][:3]
        data["combinations"] = [
            c for c in data["combinations"] if not removed & set(c["combination"]["member_ids"])
        ]
    return data


@pytest.mark.asyncio
async def test_decomposition_b_gets_the_same_named_reask(tmp_path):
    version = "decomposition-b-v3"
    provider = SequentialProvider(
        [side("B", version, trimmed=False), side("B", version, trimmed=True)]
    )
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_b", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert len(result.candidates) == 3 and len(provider.requests) == 2


class _Fixed:
    """A runner that returns one fixed answer, for the native decomposer's own check."""

    def __init__(self, data: dict[str, object]) -> None:
        self.data = data
        self.specs: list[SemanticTaskSpec[MCUDecomposition]] = []

    async def run(self, spec, instruction, context):  # noqa: ANN001, ANN201
        self.specs.append(spec)
        return MCUDecomposition.model_validate(self.data)


@pytest.mark.asyncio
async def test_the_native_decomposer_applies_the_same_check():
    from novelty_harness.mcu.decomposition import (
        ReferenceIndependenceFocusedDecomposer,
        ReferenceRelationshipFocusedDecomposer,
    )

    framing = _Fixed(answer("decomposition-a-v3", trimmed=False))
    with pytest.raises(ValueError, match="candidate restates idea framing"):
        await ReferenceIndependenceFocusedDecomposer(framing, part_scope=True).decompose_result(
            idea()
        )
    assert framing.specs[0].prompt_version == "decomposition-a-v3"
    trimmed = _Fixed(side("B", "decomposition-b-v3", trimmed=True))
    result = await ReferenceRelationshipFocusedDecomposer(
        trimmed, part_scope=True
    ).decompose_result(idea())
    assert len(result.candidates) == 3
    earlier = _Fixed(answer("decomposition-a-v2", trimmed=False))
    result = await ReferenceIndependenceFocusedDecomposer(earlier).decompose_result(idea())
    assert len(result.candidates) == 5 and earlier.specs[0].prompt_version == "decomposition-a-v2"


def summary_answer(version: str) -> dict[str, object]:
    """Candidates 0 and 1 are two adjacent input sentences; candidate 2 states both."""
    import re as _re

    data = answer(version, trimmed=True)
    original = idea().original_input
    sentences = [s for s in _re.split(r"(?<=[.!?])\s+", " ".join(original.split())) if s]
    pair = next(
        (a, b)
        for a, b in zip(sentences, sentences[1:], strict=False)
        if f"{a} {b}" in original and a.endswith(".") and b.endswith(".")
    )
    texts = (pair[0], pair[1], f"{pair[0]} {pair[1]}")
    candidates = data["candidates"]
    assert isinstance(candidates, list)
    for candidate, text in zip(candidates, texts, strict=True):
        mcu = candidate["mcu"]
        mcu.update(statement=text, features=[], relationships=[])
        for field in ("mechanism", "purpose", "object_or_target", "intended_effect", "context"):
            mcu[field] = None
        candidate["source_support"] = [text]
    data["combinations"] = []
    return data


@pytest.mark.asyncio
async def test_a_summary_candidate_is_reasked_as_a_combination(tmp_path):
    version = "decomposition-a-v3"
    fixed = summary_answer(version)
    candidates = fixed["candidates"]
    assert isinstance(candidates, list)
    fixed["candidates"] = candidates[:2]
    provider = SequentialProvider([summary_answer(version), fixed])
    runner = AlphaSemanticRunner(provider, recovery_dir=tmp_path, step_guards=True)
    result = await runner.run(
        SemanticTaskSpec("decompose_a", version, MCUDecomposition),
        "Decompose.",
        [ContextBlock(label="canonical_idea", text=idea().model_dump_json())],
    )
    assert len(result.candidates) == 2
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    assert "Native rejection category PART_SCOPE_SUMMARY" in retry
    assert (
        "candidates[2]: every sentence of its statement is a sentence of candidates[0], "
        "candidates[1]; state candidates[2] as a combination of them instead"
    ) in retry
