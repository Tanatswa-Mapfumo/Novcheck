"""Actual source scope and preservation controls for reference reconciliation."""

import hashlib
from pathlib import Path

import pytest

from novelty_harness.mcu.critic import validate_criticism
from novelty_harness.mcu.decomposition import validate_decomposition


def test_saved_case_fixture_preserves_original_critic_failures():
    fixture = Path(__file__).parents[2] / "fixtures/alpha_harness_reference_recording.json"
    assert fixture.is_file(), "The source-bound saved harness fixture must be preserved"
    from tests.fixtures.reference_batch import load_saved_harness_case

    case = load_saved_harness_case()
    assert hashlib.sha256(case.input_text.encode()).hexdigest() == (
        "f7aaf733e0f6bb1ba97debfe506853059df28737f862696086dab42271dad0fd"
    )
    assert case.cir.original_input == case.input_text.rstrip("\n")
    assert (len(case.left.candidates), len(case.left.combinations)) == (29, 8)
    assert (len(case.right.candidates), len(case.right.combinations)) == (21, 6)
    validate_decomposition(case.left, case.input_text)
    validate_decomposition(case.right, case.input_text)
    assert any(
        feature.concept == "comparative improvement"
        for candidate in case.right.candidates
        for feature in candidate.mcu.features
    )
    expected = (
        "meaningful combination relationship lost during reconciliation",
        "reconciliation loses material statement or qualifier",
        "reconciliation loses supported feature",
    )
    assert len(case.legacy_proposals) == 3
    for proposal, failure in zip(case.legacy_proposals, expected, strict=True):
        with pytest.raises(ValueError) as error:
            validate_criticism(proposal, case.cir, case.left, case.right)
        assert str(error.value) == failure
    assert set(case.provenance_sha256) == {
        "input",
        "normalization",
        "decomposition_a",
        "decomposition_b",
        "model_results",
    }


def inventory_builder():
    from importlib.util import find_spec

    assert find_spec("novelty_harness.mcu.source_inventory"), "Source inventory is not implemented"
    from novelty_harness.mcu.source_inventory import build_source_inventory

    return build_source_inventory


def test_inventory_binds_actual_cir_and_both_versions():
    from novelty_harness.runtime.tracing.hashing import canonical_hash
    from tests.fixtures.reference_batch import reference_inputs

    idea, left, right = reference_inputs()
    before = canonical_hash((idea, left, right))
    inventory = inventory_builder()(idea, left, right)
    assert inventory.cir_digest == canonical_hash(idea)
    assert inventory.left_digest == canonical_hash(left)
    assert inventory.right_digest == canonical_hash(right)
    assert canonical_hash((idea, left, right)) == before
    altered = idea.model_copy(update={"unknowns": ("Validation not established",)})
    changed = inventory_builder()(altered, left, right)
    assert inventory.inventory_id != changed.inventory_id
    assert not {r.ref_id for r in inventory.references} & {r.ref_id for r in changed.references}


def test_equal_ids_in_a_and_b_remain_distinct():
    from tests.fixtures.reference_batch import reference_inputs

    inventory = inventory_builder()(*reference_inputs())
    candidates = [r for r in inventory.references if r.kind == "CANDIDATE"]
    assert len(candidates) == 4
    same_owner = [r for r in candidates if r.owner_id == "mcu_control"]
    assert len(same_owner) == 2
    assert len({r.ref_id for r in same_owner}) == 2
    assert {r.strategy for r in same_owner} == {"INDEPENDENCE_FOCUSED", "RELATIONSHIP_FOCUSED"}
    assert len({r.ref_id for r in inventory.references}) == len(inventory.references)


def test_same_strategy_feature_ids_are_scoped_to_their_owning_mcu():
    from tests.fixtures.reference_batch import reference_inputs

    inventory = inventory_builder()(*reference_inputs())
    features = [
        r
        for r in inventory.references
        if r.kind == "FEATURE"
        and r.strategy == "INDEPENDENCE_FOCUSED"
        and r.value.feature_id == "F1"
    ]
    assert {(r.owner_id, r.value.concept) for r in features} == {
        ("mcu_control", "Sensor"),
        ("mcu_timer", "Timer"),
    }
    assert len({r.ref_id for r in features}) == 2
    assert all(r.owner_kind == "MCU" and r.path == ("features", 0) for r in features)


@pytest.mark.parametrize("change", ["unsupported", "duplicate", "swapped_strategies"])
def test_inventory_requires_actual_validated_decompositions(change):
    from tests.fixtures.reference_batch import reference_inputs

    build = inventory_builder()
    idea, left, right = reference_inputs()
    if change == "swapped_strategies":
        left, right = right, left
    elif change == "duplicate":
        left = left.model_copy(update={"candidates": (*left.candidates, left.candidates[0])})
    else:
        bad = left.candidates[0]
        left = left.model_copy(
            update={
                "candidates": (
                    bad.model_copy(
                        update={"mcu": bad.mcu.model_copy(update={"mechanism": "invented"})}
                    ),
                    *left.candidates[1:],
                )
            }
        )
    with pytest.raises(ValueError):
        build(idea, left, right)


def test_inventory_keeps_exact_material_values_support_and_directed_edges():
    from tests.fixtures.reference_batch import reference_inputs

    inventory = inventory_builder()(*reference_inputs())
    refs = [
        r
        for r in inventory.references
        if r.strategy == "INDEPENDENCE_FOCUSED" and r.owner_id == "mcu_control"
    ]
    field = next(r for r in refs if r.kind == "MATERIAL" and r.path == ("context",))
    edge = next(r for r in refs if r.kind == "EDGE")
    assert field.value == "Only indoors."
    assert edge.path == ("relationships", 0)
    assert (edge.value.subject, edge.value.relation, edge.value.object) == ("F1", "CONTROLS", "F2")
    assert all("Sensor controls relay." in excerpt for excerpt in edge.source_support)
