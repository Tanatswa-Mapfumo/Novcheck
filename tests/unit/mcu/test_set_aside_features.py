"""ADR-128 (Proposed): a candidate set aside by the structural scope has its features
carried onto the combination holding its text, so the comparison still checks them.
Opt-in (research rule set-aside-features-v1); nothing changes without it."""

import pytest

from novelty_harness.domain.mcu import MCUCombination, MCUFeature
from novelty_harness.evidence.mapping.dimensions import (
    build_combination_comparison_profile,
    build_proposition,
)
from novelty_harness.mcu.decomposition import (
    ANSWERED_COMBINATION_FEATURES,
    refuse_answered_combination_features,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.source_inventory import build_source_inventory
from novelty_harness.mcu.structural_scope import apply_structural_scope
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.reference_batch import identity_reference_plan, reference_inputs
from tests.unit.mcu.test_structural_scope import PARTS, G, L, W, combo, part, reading

WHOLE = "The gear and the widget work as one."


def _whole_case():
    a = reading(
        "INDEPENDENCE_FOCUSED",
        PARTS,
        [combo("comb_a", ["mcu_g", "mcu_w"], [WHOLE], [("mcu_g", "mcu_w")])],
    )
    b = reading(
        "RELATIONSHIP_FOCUSED",
        [
            part("mcu_all", [WHOLE], ["gear train", "widget housing"]),
            part("mcu_bg", [G], ["gear"]),
            part("mcu_bw", [W], ["widget"]),
        ],
        [
            combo(
                "comb_b", ["mcu_all", "mcu_bg", "mcu_bw"], [f"{WHOLE} {L}"], [("mcu_bg", "mcu_bw")]
            )
        ],
    )
    return a, b


def test_without_the_rule_nothing_is_carried() -> None:
    a, b = _whole_case()
    plain = apply_structural_scope(a, b)
    off = apply_structural_scope(a, b, carry_features=False)
    assert plain == off
    assert not any(k.combination.features for d in plain[:2] for k in d.combinations)


def test_the_whole_configurations_features_go_to_the_combination_holding_it() -> None:
    a, b = _whole_case()
    left, right, records = apply_structural_scope(a, b, carry_features=True)
    assert [(r.item_id, r.held_by_reading, r.held_by_combination) for r in records] == [
        ("mcu_all", "A", "comb_a")
    ]
    (held,) = left.combinations
    assert [(f.feature_id, f.concept) for f in held.combination.features] == [
        ("carried:B:mcu_all:F1", "gear train"),
        ("carried:B:mcu_all:F2", "widget housing"),
    ]
    assert not any(k.combination.features for k in right.combinations)
    # The comparison checks them as the combination's own feature commitments.
    profile = build_combination_comparison_profile(
        held.combination, tuple(c.mcu for c in left.candidates)
    )
    commitments = build_proposition(profile).commitments
    assert [c.text for c in commitments if c.commitment_id.startswith("feat:")] == [
        "gear train",
        "widget housing",
    ]


def test_an_empty_carry_serializes_as_before() -> None:
    a, _ = _whole_case()
    combination = a.combinations[0].combination
    assert "features" not in combination.model_dump()
    assert "features" not in combination.model_dump_json()
    legacy = {k: v for k, v in combination.model_dump(mode="json").items()}
    assert canonical_hash(combination) == canonical_hash(MCUCombination.model_validate(legacy))
    profile = build_combination_comparison_profile(combination, tuple(c.mcu for c in a.candidates))
    assert profile.features == ()


def test_an_answer_giving_a_combination_features_is_refused() -> None:
    a, _ = _whole_case()
    payload = a.model_dump(mode="json")
    payload["combinations"][0]["combination"]["features"] = [
        {"feature_id": "F9", "concept": "made up"}
    ]
    answered = MCUDecomposition.model_validate(payload)
    with pytest.raises(ValueError, match=ANSWERED_COMBINATION_FEATURES):
        refuse_answered_combination_features(answered.combinations)
    refuse_answered_combination_features(a.combinations)  # none given: accepted
    # The schema the model is shown has no such field.
    assert "features" not in str(
        MCUDecomposition.model_json_schema()["$defs"]["MCUCombination"]["properties"]
    )


def _carried(
    decomposition: MCUDecomposition, *concepts: str, source: str = "mcu_x"
) -> MCUDecomposition:
    (first, *rest) = decomposition.combinations
    features = tuple(
        MCUFeature(feature_id=f"carried:B:{source}:F{i}", concept=c)
        for i, c in enumerate(concepts, 1)
    )
    held = first.model_copy(
        update={"combination": first.combination.model_copy(update={"features": features})}
    )
    return decomposition.model_copy(update={"combinations": (held, *rest)})


def test_reconciliation_keeps_carried_features_on_the_built_combination() -> None:
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation

    idea, left, right = reference_inputs()
    left = _carried(left, "relay coil")
    inventory = build_source_inventory(idea, left, right)
    plan = ReconciliationPlanV1.model_validate(identity_reference_plan(inventory))
    built = construct_reconciliation(idea, inventory, plan)
    carried = [k for k in built.combinations if k.combination.features]
    assert len(carried) == 1
    assert [f.concept for f in carried[0].combination.features] == ["relay coil"]


def test_reconciliation_that_drops_carried_features_is_refused(monkeypatch) -> None:
    from novelty_harness.mcu import reference_reconciliation as module
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1

    real = module._combinations

    def dropping(*args, **kwargs):
        combinations, lineage = real(*args, **kwargs)
        stripped = tuple(
            k.model_copy(update={"combination": k.combination.model_copy(update={"features": ()})})
            for k in combinations
        )
        return stripped, lineage

    monkeypatch.setattr(module, "_combinations", dropping)
    idea, left, right = reference_inputs()
    inventory = build_source_inventory(idea, _carried(left, "relay coil"), right)
    plan = ReconciliationPlanV1.model_validate(identity_reference_plan(inventory))
    with pytest.raises(ValueError, match="combination relationship lost"):
        module.construct_reconciliation(idea, inventory, plan)
    # The same stripping changes nothing when no feature was carried.
    plain = build_source_inventory(idea, left, right)
    module.construct_reconciliation(
        idea, plain, ReconciliationPlanV1.model_validate(identity_reference_plan(plain))
    )


def test_two_copies_of_one_combination_keep_both_carried_sets() -> None:
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation

    idea, left, right = reference_inputs()
    inventory = build_source_inventory(
        idea, _carried(left, "relay coil"), _carried(right, "lamp socket", source="mcu_y")
    )
    plan = identity_reference_plan(inventory)
    # Merge each B candidate into A's group of the same id, so both readings' copies
    # of the combination become one.
    strategy = {r.ref_id: (r.strategy, r.owner_id) for r in inventory.references}
    group_of = {
        strategy[r["source_ref_id"]][1]: r["output_group_ids"]
        for r in plan["resolutions"]
        if strategy[r["source_ref_id"]][0] == "INDEPENDENCE_FOCUSED"
    }
    used = set()
    for r in plan["resolutions"]:
        kind, owner = strategy[r["source_ref_id"]]
        if kind == "RELATIONSHIP_FOCUSED":
            r["output_group_ids"] = group_of[owner]
        used.update(r["output_group_ids"])
    plan["groups"] = [g for g in plan["groups"] if g["group_id"] in used]
    built = construct_reconciliation(idea, inventory, ReconciliationPlanV1.model_validate(plan))
    (merged,) = built.combinations
    assert sorted(f.concept for f in merged.combination.features) == ["lamp socket", "relay coil"]


def test_the_pipeline_carries_only_with_the_structural_scope() -> None:
    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="carried features need the structural scope"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            alignment_rule="call-confirmed-v1",
            carry_set_aside_features=True,
        )


def test_the_report_lists_each_carried_feature_and_names_the_rule(tmp_path) -> None:
    from novelty_harness.adjudication.disagreement_scope import SET_ASIDE_FEATURES
    from novelty_harness.domain.mcu import MCUGraph
    from novelty_harness.reporting.background_notice import (
        SET_ASIDE_FEATURES as REPORT_NAME,
    )
    from novelty_harness.reporting.background_notice import (
        BackgroundNotice,
        _carried,
    )
    from novelty_harness.reporting.reader import _carried_lines, _verdict_rule_lines

    assert REPORT_NAME == SET_ASIDE_FEATURES
    a, b = _whole_case()
    left, _, _ = apply_structural_scope(a, b, carry_features=True)
    graph = MCUGraph(
        idea_id="idea_x",
        mcus=tuple(c.mcu for c in left.candidates),
        combinations=tuple(k.combination for k in left.combinations),
        provenance=left.combinations[0].combination.provenance,
    )
    (tmp_path / "mcu_graph.json").write_text(graph.model_dump_json())
    rows = _carried(tmp_path)
    assert rows == (
        ("comb_a", "Together", (("B:mcu_all", "gear train"), ("B:mcu_all", "widget housing"))),
    )
    notice = BackgroundNotice(items=(), carried=rows, verdict_rules=(SET_ASIDE_FEATURES,))
    said = "\n".join(_carried_lines(notice))
    assert "gear train" in said and "reading B's mcu\\_all" in said
    assert "set-aside-features-v1" in "\n".join(_verdict_rule_lines(notice))
    assert _carried_lines(BackgroundNotice(items=())) == []
