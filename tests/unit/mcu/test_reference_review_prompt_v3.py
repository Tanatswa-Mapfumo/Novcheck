"""Live smoke run 03 structural review: every verdict needs literal evidence.

Fixture: the exact CIR, construction, plan, alignment and model review saved by
live-smoke-04 (job f2af9fe9, 2026-12-12). All six structural tests had passed
true/false with empty source_support; with literal excerpts the same review validates.
"""

import json
from pathlib import Path

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.alignment import DecompositionAlignment
from novelty_harness.mcu.reference_critic import (
    StructuralReviewV2,
    _validate_review,
    review_constructed_reconciliation,
)
from novelty_harness.mcu.reference_models import (
    ReconciliationConstructionV1,
    ReconciliationPlanV1,
)
from novelty_harness.mcu.reference_prompts import (
    REFERENCE_REVIEW_INSTRUCTION,
    REFERENCE_REVIEW_VERSION,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "live_smoke_04"


def load(name):
    return (FIXTURE / name).read_text()


def saved():
    idea = CanonicalIdeaRepresentation.model_validate_json(load("cir.json"))
    construction = ReconciliationConstructionV1.model_validate_json(load("construction.json"))
    review = json.loads(load("structural_review.json"))
    review["prompt_version"] = REFERENCE_REVIEW_VERSION
    return idea, construction, review


def validate(idea, construction, review):
    left, right = construction.inventory.left, construction.inventory.right
    _validate_review(idea, left, right, construction, StructuralReviewV2.model_validate(review))


def test_live_review_without_evidence_is_rejected():
    idea, construction, review = saved()
    assert all(
        t["passed"] is not None and not t["source_support"] for t in review["structural_tests"]
    )
    with pytest.raises(
        ValueError, match="meaning-level structural judgment requires input support"
    ):
        validate(idea, construction, review)


def test_same_verdicts_with_literal_evidence_validate():
    idea, construction, review = saved()
    excerpt = idea.original_input.split(".")[0]
    for test in review["structural_tests"]:
        test["source_support"] = [excerpt]
    validate(idea, construction, review)


def test_prompt_v3_puts_the_evidence_rule_beside_the_output_format():
    assert REFERENCE_REVIEW_VERSION == "mcu-structural-review-v3"
    text = " ".join(REFERENCE_REVIEW_INSTRUCTION.split())
    assert '"source_support": ["<exact excerpt copied from original_input>"]' in text
    assert "passed true or false requires at least one source_support excerpt" in text
    assert "An empty source_support is allowed only when passed is null" in text


@pytest.mark.asyncio
async def test_review_context_shows_the_exact_original_input():
    idea, construction, _ = saved()
    plan = ReconciliationPlanV1.model_validate_json(load("reconciliation_plan.json"))
    alignment = DecompositionAlignment.model_validate_json(load("alignment.json"))
    seen = {}

    class Capture:
        async def run(self, spec, instruction, context):
            seen.update({block.label: block.text for block in context})
            return None

    left, right = construction.inventory.left, construction.inventory.right
    await review_constructed_reconciliation(
        idea, left, right, alignment, plan, construction, runner=Capture()
    )
    assert seen["original_input"] == idea.original_input
