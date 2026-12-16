"""ADR-074: the reconciliation plan re-ask names the plan items at fault.

Saved live plans of runs 1 and 2 (live_smoke_02, live_smoke_03) and the public
reference fixtures. Plan items by position; inventory references by their
application-generated ``mcuref_`` ID; never model text.
"""

from pathlib import Path

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.reference_models import (
    MCUSourceInventoryV1,
    ReconciliationConstructionV1,
    ReconciliationPlanV1,
)
from novelty_harness.mcu.reference_plan_faults import plan_faults
from novelty_harness.mcu.reference_reask import PLAN_NOTES
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from tests.unit.mcu.test_reference_reask import alpha, calls, instruction, plan_sequence, reconcile
from tests.unit.mcu.test_reference_understanding import ReferenceLLM

FIXTURES = Path(__file__).parents[2] / "fixtures"


def saved(name):
    root = FIXTURES / name
    idea = CanonicalIdeaRepresentation.model_validate_json((root / "cir.json").read_text())
    inventory = MCUSourceInventoryV1.model_validate_json(
        (root / "source_inventory.json").read_text()
    )
    plan = ReconciliationPlanV1.model_validate_json((root / "reconciliation_plan.json").read_text())
    return idea, inventory, plan


def valid():
    root = FIXTURES / "live_smoke_04"
    idea = CanonicalIdeaRepresentation.model_validate_json((root / "cir.json").read_text())
    construction = ReconciliationConstructionV1.model_validate_json(
        (root / "mcu_reconciliation_construction_v1.json").read_text()
    )
    return idea, construction.inventory, construction.plan


def rejection(idea, inventory, plan):
    with pytest.raises(ValueError) as caught:
        construct_reconciliation(idea, inventory, plan)
    return str(caught.value)


def test_a_valid_plan_blames_nothing_for_any_message():
    idea, inventory, plan = valid()
    construct_reconciliation(idea, inventory, plan)
    for message in PLAN_NOTES:
        assert plan_faults(message, idea, inventory, plan) == ()


def test_run_1_saved_plan_names_every_misused_feature_attachment():
    idea, inventory, plan = saved("live_smoke_02")
    message = rejection(idea, inventory, plan)
    found = plan_faults(message, idea, inventory, plan)
    assert len(found) == len(plan.feature_attachments) == 18
    assert found[0] == (
        "feature_attachments[0]: its source is not a FEATURE of a CONTEXT_ONLY source; "
        "features of REPRESENTED sources go in feature_routes"
    )


def test_run_2_saved_plan_names_resolutions_of_non_candidates():
    idea, inventory, plan = saved("live_smoke_03")
    message = rejection(idea, inventory, plan)
    found = plan_faults(message, idea, inventory, plan)
    candidates = {r.ref_id for r in inventory.references if r.kind == "CANDIDATE"}
    expected = [i for i, r in enumerate(plan.resolutions) if r.source_ref_id not in candidates]
    assert [f.split(":")[0] for f in found] == [f"resolutions[{i}]" for i in expected]


def change(plan, **update):
    return plan.model_copy(update=update)


def test_group_rules_name_positions():
    idea, inventory, plan = valid()
    groups = list(plan.groups)
    doubled = change(plan, groups=(*groups, groups[0]))
    assert rejection(idea, inventory, doubled) == "duplicate output group"
    assert plan_faults("duplicate output group", idea, inventory, doubled) == (
        "groups[0]: its group_id repeats another group's",
        f"groups[{len(groups)}]: its group_id repeats another group's",
    )
    no_statement = [
        groups[0].model_copy(
            update={"materials": tuple(m for m in groups[0].materials if m.field != "statement")}
        ),
        *groups[1:],
    ]
    bad = change(plan, groups=tuple(no_statement))
    message = rejection(idea, inventory, bad)
    assert message == "output group requires one supported statement"
    assert plan_faults(message, idea, inventory, bad) == ("groups[0]: binds no statement field",)


def test_a_missing_resolution_names_the_inventory_candidate():
    idea, inventory, plan = valid()
    dropped = plan.resolutions[0]
    bad = change(plan, resolutions=plan.resolutions[1:])
    message = rejection(idea, inventory, bad)
    assert message == "every source candidate requires exactly one resolution"
    assert plan_faults(message, idea, inventory, bad) == (
        f"CANDIDATE reference {dropped.source_ref_id}: has no resolution",
    )
    assert dropped.source_ref_id.startswith("mcuref_")


@pytest.mark.asyncio
async def test_plan_reask_names_items_and_first_request_is_unchanged(tmp_path):
    def drop_first(plan):
        plan["resolutions"] = plan["resolutions"][1:]

    provider = ReferenceLLM(plan_factory=plan_sequence(drop_first, None))
    await reconcile(provider, alpha(provider, tmp_path))
    first, retry = calls(provider, "plan_mcu_reconciliation")
    assert "Items at fault" not in instruction(first)
    assert "Items at fault: CANDIDATE reference mcuref_" in instruction(retry)
    assert "has no resolution." in instruction(retry)


def mutate_group(plan, k, **update):
    groups = list(plan.groups)
    groups[k] = groups[k].model_copy(update=update)
    return change(plan, groups=tuple(groups))


def mutate_material(plan, k, j, source):
    materials = list(plan.groups[k].materials)
    materials[j] = materials[j].model_copy(update={"source": source})
    return mutate_group(plan, k, materials=tuple(materials))


def mutate_resolution(plan, i, **update):
    items = list(plan.resolutions)
    items[i] = items[i].model_copy(update=update)
    return change(plan, resolutions=tuple(items))


def cases():
    from novelty_harness.mcu.reference_models import LiteralInputSpanV1, SourceFieldBindingV1

    idea, inventory, plan = valid()
    feature = next(r.ref_id for r in inventory.references if r.kind == "FEATURE")
    return [
        (
            mutate_resolution(
                plan, 0, output_group_ids=(*plan.resolutions[0].output_group_ids, "g_nope")
            ),
            "resolution contains duplicate or foreign output groups",
            ("resolutions[0]: output_group_ids repeats a group or names an undeclared one",),
        ),
        (
            change(
                plan,
                groups=(*plan.groups, plan.groups[0].model_copy(update={"group_id": "g_extra"})),
            ),
            "unbound output group",
            (f"groups[{len(plan.groups)}]: no REPRESENTED resolution selects it",),
        ),
        (
            mutate_group(plan, 1, label_ref=plan.groups[0].label_ref),
            "label source is foreign to its represented group",
            ("groups[1].label_ref: not a LABEL reference of a source that selects this group",),
        ),
        (
            mutate_material(plan, 0, 0, LiteralInputSpanV1(start=5, end=2)),
            "literal source span is not a nonempty input interval",
            ("groups[0].materials[0]: start and end are not 0 <= start < end <= input length",),
        ),
        (
            mutate_material(plan, 0, 0, SourceFieldBindingV1(ref_id=feature)),
            "material reference is missing or foreign to its group",
            (
                "groups[0].materials[0]: not a MATERIAL reference of a source that selects "
                "this group",
            ),
        ),
    ]


@pytest.mark.parametrize("index", range(5))
def test_each_group_and_resolution_rule_names_exactly_the_mutated_item(index):
    idea, inventory, _ = valid()
    bad, message, expected = cases()[index]
    assert rejection(idea, inventory, bad) == message
    assert plan_faults(message, idea, inventory, bad) == expected


def test_run_2_rendering_caps_the_list():
    from novelty_harness.mcu.reference_plan_faults import RULE
    from novelty_harness.runtime.semantic.fault_text import describe

    idea, inventory, plan = saved("live_smoke_03")
    found = plan_faults(rejection(idea, inventory, plan), idea, inventory, plan)
    assert len(found) == 46
    assert describe(found, RULE).endswith("; and 34 more." + RULE)
