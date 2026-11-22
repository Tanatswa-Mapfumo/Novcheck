"""Lossless construction rejects unsupported or unbound reference plans."""

from copy import deepcopy
from importlib.util import find_spec

import pytest

from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.mcu.source_inventory import build_source_inventory
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.reference_batch import (
    identity_reference_plan,
    load_saved_harness_case,
    reference_inputs,
)


def construct(idea, inventory, payload):
    assert find_spec("novelty_harness.mcu.reference_reconciliation"), "Constructor not implemented"
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation

    return construct_reconciliation(idea, inventory, ReconciliationPlanV1.model_validate(payload))


def sample():
    idea, left, right = reference_inputs()
    inventory = build_source_inventory(idea, left, right)
    return idea, inventory, identity_reference_plan(inventory)


def actual_graph(idea, construction):
    return MCUGraph(
        idea_id=idea.idea_id,
        mcus=tuple(c.mcu for c in construction.candidates),
        combinations=tuple(c.combination for c in construction.combinations),
        provenance=idea.provenance,
    )


def test_single_group_copies_all_features_edges_and_same_owner_support():
    idea, inventory, plan = sample()
    before = canonical_hash((idea, inventory, plan))
    result = construct(idea, inventory, plan)
    first, second = result.candidates[:2]
    assert {f.concept for f in first.mcu.features} == {"Sensor", "relay"}
    assert {f.concept for f in second.mcu.features} == {"Timer", "lamp"}
    concepts = {f.feature_id: f.concept for f in first.mcu.features}
    edge = first.mcu.relationships[0]
    assert (concepts[edge.subject], edge.relation, concepts[edge.object]) == (
        "Sensor",
        "CONTROLS",
        "relay",
    )
    assert first.mcu.context == second.mcu.context == "Only indoors."
    assert len(result.feature_lineage) == 8
    assert canonical_hash((idea, inventory, plan)) == before
    assert construct(idea, inventory, deepcopy(plan)) == result


@pytest.mark.parametrize(
    "change",
    [
        "inventory",
        "missing_resolution",
        "duplicate_resolution",
        "unbound_group",
        "foreign_ref",
        "foreign_label_owner",
        "duplicate_material",
        "swapped_feature_attachment",
        "tampered_inventory",
    ],
)
def test_foreign_missing_duplicate_or_unused_binding_rejected(change):
    idea, inventory, plan = sample()
    if change == "inventory":
        plan["inventory_id"] = "foreign"
    elif change == "missing_resolution":
        plan["resolutions"].pop()
    elif change == "duplicate_resolution":
        plan["resolutions"].append(plan["resolutions"][0])
    elif change == "unbound_group":
        plan["groups"].append({**plan["groups"][0], "group_id": "unused"})
    elif change == "foreign_ref":
        plan["groups"][0]["materials"][0]["source"]["ref_id"] = "missing"
    elif change == "foreign_label_owner":
        plan["groups"][0]["label_ref"] = plan["groups"][1]["label_ref"]
    elif change == "duplicate_material":
        plan["groups"][0]["materials"].append(plan["groups"][0]["materials"][0])
    elif change == "swapped_feature_attachment":
        feature = next(
            r for r in inventory.references if r.kind == "FEATURE" and r.owner_id == "mcu_timer"
        )
        plan["feature_attachments"] = [{"source_ref_id": feature.ref_id, "group_id": "group_0"}]
    else:
        ref = inventory.references[0]
        inventory = inventory.model_copy(
            update={
                "references": (
                    ref.model_copy(update={"owner_id": "foreign"}),
                    *inventory.references[1:],
                )
            }
        )
    with pytest.raises(ValueError):
        construct(idea, inventory, plan)


def test_remap_preserves_exact_members_statement_and_links():
    idea, inventory, plan = sample()
    result = construct(idea, inventory, plan)
    assert len(result.combinations) == 2
    for combo in result.combinations:
        assert combo.combination.statement == "Sensor enables Timer."
        assert len(combo.combination.member_ids) == 2
        link = combo.combination.relationships[0]
        assert link.relation == "ENABLES"
        assert link.subject in combo.combination.member_ids
        assert link.object in combo.combination.member_ids
        assert link.subject != link.object
    assert len(result.combination_lineage) == 2


def test_single_member_combination_collapse_is_rejected():
    idea, inventory, plan = sample()
    # Merge both independently meaningful members; no invented replacement member is allowed.
    for resolution in plan["resolutions"]:
        resolution["output_group_ids"] = ["group_0"]
    plan["groups"] = [plan["groups"][0]]
    timer_statement = next(
        r
        for r in inventory.references
        if r.strategy == "INDEPENDENCE_FOCUSED"
        and r.owner_id == "mcu_timer"
        and r.kind == "MATERIAL"
        and r.path == ("statement",)
    )
    plan["groups"][0]["materials"].append(
        {"field": "purpose", "source": {"kind": "SOURCE_FIELD", "ref_id": timer_statement.ref_id}}
    )
    with pytest.raises(ValueError, match="collapse|fewer than two"):
        construct(idea, inventory, plan)


@pytest.mark.parametrize("offsets", [(0, 0), (-1, 3), (0, 100000), (True, 5), (0.5, 5)])
def test_unsupported_empty_or_noninteger_literal_span_is_rejected(offsets):
    idea, inventory, plan = sample()
    plan["groups"][0]["materials"][0]["source"] = {
        "kind": "INPUT_SPAN",
        "start": offsets[0],
        "end": offsets[1],
    }
    with pytest.raises(ValueError):
        construct(idea, inventory, plan)


def test_literal_span_uses_unicode_codepoints_without_rewriting_source():
    idea, left, right = reference_inputs()
    text = "🧲e\u0301 " + idea.original_input
    idea = idea.model_copy(update={"original_input": text})
    inventory = build_source_inventory(idea, left, right)
    plan = identity_reference_plan(inventory)
    statement = "Sensor controls relay."
    start = text.index(statement)
    plan["groups"][0]["materials"][0]["source"] = {
        "kind": "INPUT_SPAN",
        "start": start,
        "end": start + len(statement),
    }
    result = construct(idea, inventory, plan)
    assert result.candidates[0].mcu.statement == statement
    assert idea.original_input == text


def test_disjoint_text_cannot_be_joined_into_one_material_scalar():
    idea, inventory, plan = sample()
    source = plan["groups"][0]["materials"][0]["source"]
    source["ref_ids"] = [source["ref_id"], plan["groups"][1]["materials"][0]["source"]["ref_id"]]
    with pytest.raises(ValueError):
        construct(idea, inventory, plan)


def context_sample():
    from novelty_harness.mcu.models import MCUCandidate

    idea, left, right = reference_inputs()
    candidate = MCUCandidate.model_validate(
        {
            "mcu": {
                "mcu_id": "mcu_context_only",
                "label": "Scope",
                "statement": "Only indoors.",
                "features": [{"feature_id": "F1", "concept": "indoors"}],
                "provenance": idea.provenance.model_dump(),
            },
            "source_support": [idea.original_input],
            "rationale": "Scope limitation",
        }
    )
    left = left.model_copy(update={"candidates": (*left.candidates, candidate)})
    inventory = build_source_inventory(idea, left, right)
    plan = identity_reference_plan(inventory)
    ctx = next(
        r
        for r in inventory.references
        if r.owner_id == "mcu_context_only" and r.kind == "CANDIDATE"
    )
    ctx_resolution = next(r for r in plan["resolutions"] if r["source_ref_id"] == ctx.ref_id)
    removed = ctx_resolution["output_group_ids"][0]
    ctx_resolution.update(disposition="CONTEXT_ONLY", output_group_ids=[])
    plan["groups"] = [g for g in plan["groups"] if g["group_id"] != removed]
    material = next(
        r for r in inventory.references if r.owner_id == "mcu_context_only" and r.kind == "MATERIAL"
    )
    feature = next(
        r for r in inventory.references if r.owner_id == "mcu_context_only" and r.kind == "FEATURE"
    )
    plan["context_bindings"] = [
        {
            "source_ref_id": material.ref_id,
            "destination": {"kind": "CIR", "field": "constraints", "index": 0},
            "scope": "GLOBAL",
            "target_group_ids": [],
        }
    ]
    plan["feature_attachments"] = [{"source_ref_id": feature.ref_id, "group_id": "group_0"}]
    return idea, inventory, plan


@pytest.mark.parametrize(
    "change", ["no_carrier", "no_feature", "raw_input", "wrong_scope", "foreign_index"]
)
def test_context_only_cannot_erase_sole_limitation_or_structured_feature(change):
    idea, inventory, plan = context_sample()
    if change == "no_carrier":
        plan["context_bindings"] = []
    elif change == "no_feature":
        plan["feature_attachments"] = []
    elif change == "raw_input":
        plan["context_bindings"][0]["destination"]["field"] = "original_input"
    elif change == "wrong_scope":
        plan["context_bindings"][0]["scope"] = "TARGET"
    else:
        plan["context_bindings"][0]["destination"]["index"] = 2
    with pytest.raises(ValueError):
        construct(idea, inventory, plan)


def test_correct_construction_cannot_authorize_missing_realized_destination():
    idea, inventory, plan = context_sample()
    result = construct(idea, inventory, plan)
    from novelty_harness.mcu.context_retention import validate_context_retention

    graph = actual_graph(idea, result)
    validate_context_retention(idea, graph, result)
    with pytest.raises(ValueError):
        validate_context_retention(idea.model_copy(update={"constraints": ()}), graph, result)
    altered = graph.mcus[0].model_copy(
        update={"features": tuple(f for f in graph.mcus[0].features if f.concept != "indoors")}
    )
    with pytest.raises(ValueError):
        validate_context_retention(
            idea, graph.model_copy(update={"mcus": (altered, *graph.mcus[1:])}), result
        )


def test_saved_case_construction_retains_all_fourteen_combinations_and_comparative_feature():
    case = load_saved_harness_case()
    inventory = build_source_inventory(case.cir, case.left, case.right)
    plan = identity_reference_plan(inventory)
    result = construct(case.cir, inventory, plan)
    assert len(result.candidates) == 50
    assert len(result.combinations) == 14
    assert any(
        f.concept == "comparative improvement" for c in result.candidates for f in c.mcu.features
    )
    assert all(c.mcu.statement in case.cir.original_input for c in result.candidates)


def split_sample():
    idea, inventory, plan = sample()
    resolution = plan["resolutions"][0]
    source = next(r for r in inventory.references if r.ref_id == resolution["source_ref_id"])
    owned = [
        r
        for r in inventory.references
        if r.strategy == source.strategy and r.owner_id == source.owner_id
    ]
    plan["groups"].append({**deepcopy(plan["groups"][0]), "group_id": "split_part"})
    groups = ["group_0", "split_part"]
    resolution["output_group_ids"] = groups
    for field, kind in [("feature_routes", "FEATURE"), ("edge_routes", "EDGE")]:
        resolution[field] = [
            {"source_ref_id": r.ref_id, "group_ids": groups} for r in owned if r.kind == kind
        ]
    resolution["material_routes"] = [
        {"source_ref_id": r.ref_id, "group_ids": groups, "shared": r.path == ("context",)}
        for r in owned
        if r.kind == "MATERIAL"
    ]
    return idea, inventory, plan


def test_split_routes_and_shared_qualifiers_are_exhaustive():
    idea, inventory, plan = split_sample()
    result = construct(idea, inventory, plan)
    assert len(result.candidates) == 5
    assert result.candidates[0].mcu.context == result.candidates[-1].mcu.context == "Only indoors."
    assert result.candidates[0].mcu.relationships
    assert result.candidates[-1].mcu.relationships


@pytest.mark.parametrize("change", ["feature", "edge", "material", "qualifier", "foreign_route"])
def test_split_cannot_omit_routes_or_put_qualifier_only_on_sibling(change):
    idea, inventory, plan = split_sample()
    resolution = plan["resolutions"][0]
    if change in {"feature", "edge", "material"}:
        resolution[change + "_routes"].pop()
    elif change == "qualifier":
        plan["groups"][-1]["materials"] = [
            m for m in plan["groups"][-1]["materials"] if m["field"] != "context"
        ]
    else:
        resolution["feature_routes"][0]["group_ids"] = ["group_1"]
    with pytest.raises(ValueError):
        construct(idea, inventory, plan)


def test_exact_combination_dedup_retains_both_source_lineages():
    idea, inventory, plan = sample()
    for index, resolution in enumerate(plan["resolutions"]):
        resolution["output_group_ids"] = ["group_" + str(index % 2)]
    plan["groups"] = plan["groups"][:2]
    result = construct(idea, inventory, plan)
    assert len(result.candidates) == 2
    assert len(result.combinations) == 1
    assert len(result.combination_lineage) == 2
    assert len(result.feature_lineage) == 8
    assert all(len(c.mcu.features) == 2 for c in result.candidates)


def test_context_feature_cannot_move_outside_the_declared_material_scope():
    idea, inventory, plan = context_sample()
    plan["context_bindings"][0].update(scope="TARGET", target_group_ids=["group_0"])
    plan["feature_attachments"][0]["group_id"] = "group_1"
    with pytest.raises(ValueError, match="scope"):
        construct(idea, inventory, plan)
