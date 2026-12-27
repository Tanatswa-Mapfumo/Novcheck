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
    assert "A candidate is only something the idea is or does." in first
    assert "Native rejection category PART_SCOPE_FRAMING" in retry
    assert "candidates[3]: its statement only restates the idea's constraints[0]" in retry
    assert "candidates[4]: its statement only restates the idea's claimed_advantages[0]" in retry
    assert "Only indoors" not in retry.split("Native rejection category")[1]


@pytest.mark.asyncio
async def test_the_earlier_version_accepts_the_same_answer_and_keeps_its_bytes(tmp_path):
    version = "decomposition-a-v2"
    result, texts = await run(tmp_path, version, [answer(version, trimmed=False)])
    assert len(result.candidates) == 5 and len(texts) == 1
    assert "A candidate is only something the idea is or does." not in texts[0]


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
