"""ADR-071 wiring: intake-v2 on the reference profile only; product bytes unchanged."""

import hashlib
import json
from datetime import date

import httpx
import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.intake import prompts
from novelty_harness.intake.models import NormalizationDraft
from novelty_harness.intake.normalization import FaithfulIdeaNormalizer, GroundingError
from novelty_harness.intake.sufficiency import StructuralSufficiencyAnalyzer
from novelty_harness.ports.models import ContextBlock, LLMCallConfig
from novelty_harness.providers.deepseek import DeepSeekProvider
from novelty_harness.web import semantic
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.fixtures.phase2 import normalization_draft

TEXT = "A beeswax coating seals the maple cutting board and is renewed every month."
CIR = {
    "idea_id": "idea_bytes",
    "original_input": TEXT,
    "original_input_ref": "request.json#/input_text",
    "problem": {"statement": "Problem unspecified in supplied input."},
    "context": {"temporal_cutoff": "2026-12-01"},
    "unknowns": ["Problem unspecified in supplied input."],
    "provenance": {
        "kind": "implemented",
        "component": "FaithfulIdeaNormalizer",
        "detail": "Extractive grounding; prompt normalization-v1; model-assisted.",
    },
}
# sha256 of the DeepSeek request bodies the product path sent at main 1fd7ca8,
# measured offline with the same code below run against that tree.
PRODUCT_BODY_SHA256 = [
    "c8c809b57458a2eeaea87862d1d2b6496a0a3bf21bac7b6743b01cf3440392b6",
    "7c07f9cd74ea9bb66ba12c013fc4b1a943964115bd280f576b45ebaa99e5b146",
]


async def _bodies(tmp_path, **switch) -> list[bytes]:
    bodies: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(400, json={"error": "offline"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = DeepSeekProvider(client, api_key="offline-placeholder", model="deepseek-v4-pro")
        config = LLMCallConfig(
            model="deepseek-v4-pro",
            metadata={"deepseek_thinking": "enabled", "deepseek_reasoning_effort": "low"},
        )
        runner = AlphaSemanticRunner(provider, config=config, recovery_dir=tmp_path)
        request = AssessmentRequest(idea_id="idea_bytes", input_text=TEXT, as_of=date(2026, 12, 1))
        for call in (
            FaithfulIdeaNormalizer(runner, **switch).normalize_result(request),
            StructuralSufficiencyAnalyzer(runner, **switch).analyze(
                CanonicalIdeaRepresentation.model_validate(CIR)
            ),
        ):
            with pytest.raises(Exception):  # noqa: B017 - the offline 400 is terminal
                await call
    return bodies


async def test_product_path_requests_are_byte_identical_to_main(tmp_path):
    default = await _bodies(tmp_path / "default")
    explicit = await _bodies(tmp_path / "v1", intake_prompts="intake-v1")
    assert [hashlib.sha256(b).hexdigest() for b in default] == PRODUCT_BODY_SHA256
    assert explicit == default


async def test_reference_switch_sends_the_v2_instructions(tmp_path):
    bodies = await _bodies(tmp_path, intake_prompts="intake-v2")
    systems = [json.loads(b)["messages"][0]["content"] for b in bodies]
    assert prompts.NORMALIZATION_V2_INSTRUCTION in systems[0]
    assert "\nprompt_version: normalization-v2\n" in systems[0]
    assert prompts.SUFFICIENCY_V2_INSTRUCTION in systems[1]
    assert "\nprompt_version: sufficiency-v2\n" in systems[1]


def test_alpha_grounding_guard_checks_the_instructed_v2_version_only():
    unsupported = NormalizationDraft.model_validate(
        normalization_draft(prompt_version="normalization-v2", mechanism="Invented text")
    )
    context = [ContextBlock(label="original_input", text=TEXT)]
    with pytest.raises(GroundingError):
        semantic._check_native_grounding(
            "normalize_idea", unsupported, context, prompt_version="normalization-v2"
        )
    # A v2 answer to a v1 instruction stays a protocol mismatch for the native owner.
    semantic._check_native_grounding(
        "normalize_idea", unsupported, context, prompt_version="normalization-v1"
    )
