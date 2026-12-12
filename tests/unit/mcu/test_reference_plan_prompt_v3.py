"""Live smoke run 02 reconciliation plan: one resolution per CANDIDATE reference only.

Fixture: the exact CIR, source inventory and model plan saved by live-smoke-03
(job 109b9b8a, 2026-12-12). The model resolved every inventory reference (56)
instead of only the 10 CANDIDATE references; restricted to candidates it constructs.
"""

import json
from pathlib import Path

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.reference_critic import reference_plan_context
from novelty_harness.mcu.reference_models import ReconciliationPlanV1
from novelty_harness.mcu.reference_prompts import (
    REFERENCE_PLAN_INSTRUCTION,
    REFERENCE_PLAN_VERSION,
)
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.mcu.source_inventory import MCUSourceInventoryV1

FIXTURE = Path(__file__).parents[2] / "fixtures" / "live_smoke_03"


def saved():
    idea = CanonicalIdeaRepresentation.model_validate_json((FIXTURE / "cir.json").read_text())
    inventory = MCUSourceInventoryV1.model_validate_json(
        (FIXTURE / "source_inventory.json").read_text()
    )
    plan = json.loads((FIXTURE / "reconciliation_plan.json").read_text())
    return idea, inventory, plan


def candidates(inventory):
    return [r.ref_id for r in inventory.references if r.kind == "CANDIDATE"]


def test_live_plan_resolving_every_reference_is_rejected():
    idea, inventory, plan = saved()
    assert len(plan["resolutions"]) > len(candidates(inventory))
    with pytest.raises(ValueError, match="every source candidate requires exactly one resolution"):
        construct_reconciliation(idea, inventory, ReconciliationPlanV1.model_validate(plan))


def test_live_plan_restricted_to_candidate_references_constructs():
    idea, inventory, plan = saved()
    keep = set(candidates(inventory))
    plan["resolutions"] = [r for r in plan["resolutions"] if r["source_ref_id"] in keep]
    construct_reconciliation(idea, inventory, ReconciliationPlanV1.model_validate(plan))


def test_prompt_v3_states_resolutions_are_for_candidate_references_only():
    assert REFERENCE_PLAN_VERSION == "mcu-reference-plan-v3"
    text = " ".join(REFERENCE_PLAN_INSTRUCTION.split())
    assert "resolutions has exactly one entry per ID in source_candidate_ref_ids" in text
    assert "never for FEATURE, LABEL, MATERIAL, EDGE or COMBINATION references" in text


def test_plan_context_lists_exactly_the_candidate_references_to_resolve():
    _, inventory, _ = saved()
    blocks = {b.label: b.text for b in reference_plan_context(inventory, alignment_json="{}")}
    assert json.loads(blocks["source_candidate_ref_ids"]) == candidates(inventory)
    assert blocks["alignment"] == "{}"
    assert blocks["source_inventory"] == inventory.model_dump_json()
