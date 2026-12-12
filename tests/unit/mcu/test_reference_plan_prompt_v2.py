"""Live smoke run 01 reconciliation plan: pin both constructor rejections and the prompt fix.

Fixture: the exact CIR, source inventory and model plan saved by live-smoke-02
(job 032d52f7, 2026-12-12). The plan passed schema validation but the deterministic
constructor rejected it; with two prompt-stated rules corrected it constructs.
"""

import json
from pathlib import Path

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.reference_models import ReconciliationPlanV1
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.mcu.source_inventory import MCUSourceInventoryV1

FIXTURE = Path(__file__).parents[2] / "fixtures" / "live_smoke_02"


def saved():
    idea = CanonicalIdeaRepresentation.model_validate_json((FIXTURE / "cir.json").read_text())
    inventory = MCUSourceInventoryV1.model_validate_json(
        (FIXTURE / "source_inventory.json").read_text()
    )
    plan = json.loads((FIXTURE / "reconciliation_plan.json").read_text())
    return idea, inventory, plan


def build(idea, inventory, plan):
    return construct_reconciliation(idea, inventory, ReconciliationPlanV1.model_validate(plan))


def test_live_plan_is_rejected_for_attachments_of_represented_features():
    idea, inventory, plan = saved()
    assert plan["feature_attachments"]
    assert not any(r["disposition"] == "CONTEXT_ONLY" for r in plan["resolutions"])
    with pytest.raises(ValueError, match="context feature requires an exact actual output"):
        build(idea, inventory, plan)


def test_live_plan_then_fails_on_a_field_bound_twice_in_one_group():
    idea, inventory, plan = saved()
    plan["feature_attachments"] = []
    with pytest.raises(ValueError, match="duplicate output material binding"):
        build(idea, inventory, plan)


@pytest.mark.parametrize("keep", [0, 1])
def test_live_plan_constructs_once_both_prompt_stated_rules_hold(keep):
    idea, inventory, plan = saved()
    plan["feature_attachments"] = []
    for group in plan["groups"]:
        assert [m["field"] for m in group["materials"]] == ["statement", "statement"]
        group["materials"] = [group["materials"][keep]]
    construction = build(idea, inventory, plan)
    assert construction is not None


def test_plan_prompt_v2_states_both_constructor_rules():
    from novelty_harness.mcu import reference_prompts as prompts

    assert prompts.REFERENCE_PLAN_VERSION == "mcu-reference-plan-v2"
    text = " ".join(prompts.REFERENCE_PLAN_INSTRUCTION.split())
    assert (
        "feature_attachments lists only features owned by CONTEXT_ONLY sources; "
        "with no CONTEXT_ONLY source it is empty." in text
    )
    assert "Each group binds each material field at most once" in text
    assert "context_bindings lists only, and all of, the material facts of CONTEXT_ONLY" in text
    assert "Every group needs a statement binding" in text
    assert "must map to at least two distinct groups" in text


def corrected_construction():
    idea, inventory, plan = saved()
    plan["feature_attachments"] = []
    for group in plan["groups"]:
        group["materials"] = group["materials"][:1]
    return idea, build(idea, inventory, plan), ReconciliationPlanV1.model_validate(plan)


@pytest.mark.asyncio
async def test_review_context_shows_the_construction_digest_the_validator_requires():
    from novelty_harness.mcu.reference_critic import review_constructed_reconciliation
    from novelty_harness.runtime.tracing.hashing import canonical_hash

    idea, construction, plan = corrected_construction()
    seen = {}

    class Capture:
        async def run(self, spec, instruction, context):
            seen["context"] = {block.label: block.text for block in context}
            seen["version"] = spec.prompt_version
            return None

    from novelty_harness.mcu.alignment import DecompositionAlignment

    alignment = DecompositionAlignment.model_validate_json((FIXTURE / "alignment.json").read_text())
    left, right = construction.inventory.left, construction.inventory.right
    await review_constructed_reconciliation(
        idea, left, right, alignment, plan, construction, runner=Capture()
    )
    digest = canonical_hash(construction)
    # The validator requires review.construction_digest == canonical_hash(construction);
    # the model can only copy it if the context shows it verbatim.
    assert seen["context"]["construction_digest"] == digest
    assert digest not in seen["context"]["construction"]
