"""ADR-140: the typed decomposition answer (v5), its native checks and the fold."""

import json
from typing import Any

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.decomposition import validate_decomposition
from novelty_harness.mcu.part_scope import validate_part_scope
from novelty_harness.mcu.typed_decomposition import (
    BAD_PARENT,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    QUOTE_NOT_IN_INPUT,
    STEP_CARRIED,
    STEP_NOT_TYPED,
    TOO_MANY_TOP_LEVEL,
    TYPED_A_VERSION,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    WHOLE_IDEA_REPEATED,
    TypedDecomposition,
    fold,
    idea_kind_note,
    plain,
    typed_record,
    validate_typed,
)
from tests.unit.mcu.test_reference_plan_faults import FIXTURES

TEXT = (
    "A pump moves water through a filter. The filter holds a carbon layer. "
    "The carbon layer is made of coconut shell. A valve opens when the tank is full. "
    "The valve never opens while the pump runs. "
    "Step 1: the pump draws water from the tank. "
    "Step 2: rinse the carbon layer with clean water. Only indoors."
)


def idea(text: str = TEXT) -> CanonicalIdeaRepresentation:
    data = json.loads((FIXTURES / "live_smoke_04" / "cir.json").read_text())
    data.update(original_input=text, claimed_advantages=[], constraints=["Only indoors."])
    return CanonicalIdeaRepresentation.model_validate(data)


def part(
    mcu_id: str,
    label: str,
    support: list[str],
    *,
    kind: str = "COMPONENT",
    features: tuple[tuple[str, str], ...] = (),
    behaviours: tuple[str, ...] = (),
    parent: str | None = None,
) -> dict[str, Any]:
    return {
        "mcu": {
            "mcu_id": mcu_id,
            "label": label,
            "statement": support[0],
            "mechanism": support[0],
            "features": [{"feature_id": f, "concept": c} for f, c in features],
            "relationships": [],
            "provenance": {"kind": "implemented", "component": "decompose_a", "detail": "x"},
        },
        "source_support": support,
        "rationale": "Named by the input.",
        "unresolved_questions": [],
        "kind": kind,
        "behaviours": list(behaviours),
        "parent_id": parent,
    }


def combo(
    cid: str,
    members: list[str],
    support: list[str],
    *,
    whole: bool = False,
    operation: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> dict[str, Any]:
    return {
        "combination": {
            "combination_id": cid,
            "label": cid,
            "statement": support[0],
            "member_ids": members,
            "relationships": [],
            "provenance": {"kind": "implemented", "component": "decompose_a", "detail": "x"},
        },
        "source_support": support,
        "whole_idea": whole,
        "operation": [{"quote": q, "involves": list(i)} for q, i in operation],
    }


def answer(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "strategy": "INDEPENDENCE_FOCUSED",
        "prompt_version": TYPED_A_VERSION,
        "idea_kind": "DEVICE",
        "candidates": [
            part(
                "mcu_pump",
                "Pump",
                ["A pump moves water through a filter."],
                features=(("f_pump", "pump"),),
            ),
            part(
                "mcu_filter",
                "Filter",
                ["The filter holds a carbon layer."],
                features=(("f_filter", "filter"),),
            ),
            part(
                "mcu_carbon",
                "Coconut carbon",
                ["The carbon layer is made of coconut shell."],
                kind="CONTENT",
                parent="mcu_filter",
                features=(("f_shell", "coconut shell"),),
            ),
            part(
                "mcu_valve",
                "Valve",
                ["A valve opens when the tank is full."],
                features=(("f_valve", "valve"),),
                behaviours=("The valve never opens while the pump runs.",),
            ),
            part(
                "mcu_rinse",
                "Rinse",
                ["Step 2: rinse the carbon layer with clean water."],
                kind="METHOD_STEP",
            ),
        ],
        "global_unknowns": [],
        "combinations": [
            combo(
                "comb_whole",
                ["mcu_pump", "mcu_filter", "mcu_valve", "mcu_rinse"],
                ["A pump moves water through a filter."],
                whole=True,
                operation=(("Step 1: the pump draws water from the tank.", ("mcu_pump",)),),
            ),
        ],
    }
    data.update(changes)
    return data


def typed(data: dict[str, Any]) -> TypedDecomposition:
    return TypedDecomposition.model_validate_json(json.dumps(data))


def refused(data: dict[str, Any]) -> str:
    with pytest.raises(ValueError) as caught:
        validate_typed(typed(data), TEXT)
    return str(caught.value)


def test_a_good_answer_passes_v4_checks_and_the_typed_checks():
    model = typed(answer())
    flat = plain(model)
    validate_decomposition(flat, TEXT)
    validate_part_scope(flat, idea())
    validate_typed(model, TEXT)
    assert [c.mcu.mcu_id for c in flat.candidates] == [
        "mcu_pump",
        "mcu_filter",
        "mcu_carbon",
        "mcu_valve",
        "mcu_rinse",
    ]  # positions match the answer, so re-asks name the right items


def test_the_fold_keeps_every_quote_and_lists_depth():
    folded, rows = fold(typed(answer()))
    validate_decomposition(folded, TEXT)
    ids = [c.mcu.mcu_id for c in folded.candidates]
    assert ids == ["mcu_pump", "mcu_filter", "mcu_valve", "mcu_rinse"]
    by_id = {c.mcu.mcu_id: c for c in folded.candidates}
    # A behaviour is a feature a source must show; its sentence joins the support.
    valve = by_id["mcu_valve"]
    assert ("behaviour:1", "The valve never opens while the pump runs.") in {
        (f.feature_id, f.concept) for f in valve.mcu.features
    }
    assert "The valve never opens while the pump runs." in valve.source_support
    # The sub-part's quote and features stay, on its parent.
    filt = by_id["mcu_filter"]
    assert "The carbon layer is made of coconut shell." in filt.source_support
    assert {"sub:mcu_carbon", "sub:mcu_carbon:f_shell"} <= {f.feature_id for f in filt.mcu.features}
    # The carried step is a feature of the whole-idea combination.
    (whole,) = folded.combinations
    assert [(f.feature_id, f.concept) for f in whole.combination.features] == [
        ("step:A:1", "Step 1: the pump draws water from the tank.")
    ]
    assert "Step 1: the pump draws water from the tank." in whole.source_support
    depth = {r.item_id: (r.depth, r.parent, r.kind) for r in rows}
    assert depth["mcu_carbon"] == (2, "mcu_filter", "CONTENT")
    assert depth["mcu_rinse"] == (1, "", "METHOD_STEP")
    assert depth["comb_whole"] == (1, "", "WHOLE_IDEA")


def test_a_step_no_component_names_stays_a_part():
    """Design change 1: the step rule is local and keyed on COMPONENT only."""
    data = answer()
    # The rinse step names the carbon layer; as CONTENT it is no carrier.
    data["candidates"][2]["parent_id"] = None
    data["candidates"][2]["mcu"]["label"] = "Carbon layer"
    data["combinations"][0]["combination"]["member_ids"].append("mcu_carbon")
    validate_typed(typed(data), TEXT)


def test_a_step_a_component_carries_is_refused_as_a_part():
    data = answer()
    data["candidates"].append(
        part(
            "mcu_draw", "Draw", ["Step 1: the pump draws water from the tank."], kind="METHOD_STEP"
        )
    )
    data["combinations"][0]["combination"]["member_ids"].append("mcu_draw")
    assert refused(data) == STEP_CARRIED


def test_a_step_worded_candidate_must_be_typed_a_step():
    data = answer()
    data["candidates"][4]["kind"] = "COMPONENT"
    assert refused(data) == STEP_NOT_TYPED


def test_functions_stand_as_parts():
    """Design change 2: separate functions are parts, never folded into one part."""
    text = (
        "The tool reads a claim. The tool splits the claim into features. "
        "The tool searches each feature. The tool scores each match. "
        "The tool writes a chart. The tool flags missing features. "
        "The model never sees the score."
    )
    sentences = [s.strip() + "." for s in text.split(".") if s.strip()]
    names = ["read", "split", "search", "score", "chart", "flag"]
    candidates = [
        part(f"mcu_{n}", n.title(), [s], kind="FUNCTION", features=((f"f_{n}", n),))
        for n, s in zip(names, sentences[:6], strict=True)
    ]
    data = answer(
        idea_kind="SOFTWARE",
        candidates=candidates,
        combinations=[combo("comb_whole", [f"mcu_{n}" for n in names], [sentences[0]], whole=True)],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, rows = fold(model)
    validate_decomposition(folded, text)
    assert len(folded.candidates) == 6
    assert {r.kind for r in rows if r.depth == 1 and r.item_id.startswith("mcu_")} == {"FUNCTION"}


def test_the_limit_of_8_has_sub_parts_as_its_way_out():
    extra = [
        part(
            f"mcu_x{n}",
            f"Extra {n}",
            ["A pump moves water through a filter."],
            features=((f"f_x{n}", "pump"),),
        )
        for n in range(5)
    ]
    data = answer()
    data["candidates"] += extra
    data["combinations"][0]["combination"]["member_ids"] += [f"mcu_x{n}" for n in range(5)]
    assert refused(data) == TOO_MANY_TOP_LEVEL  # 9 top-level
    data = answer()
    for c in extra:
        c["parent_id"] = "mcu_pump"
    data["candidates"] += extra
    model = typed(data)
    validate_typed(model, TEXT)  # 4 top-level, 6 sub-parts
    folded, rows = fold(model)
    assert len(folded.candidates) == 4
    assert sum(1 for r in rows if r.depth == 2) == 6


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["candidates"][2].update(parent_id="mcu_none"), BAD_PARENT),
        (lambda d: d["candidates"][0].update(parent_id="mcu_carbon"), BAD_PARENT),
        (lambda d: d["combinations"][0].update(whole_idea=False), WHOLE_IDEA_COUNT),
        (
            lambda d: d["combinations"][0]["combination"]["member_ids"].remove("mcu_rinse"),
            WHOLE_IDEA_MEMBERS,
        ),
        (
            lambda d: d["combinations"].append(
                combo(
                    "comb_again",
                    ["mcu_pump", "mcu_filter", "mcu_valve", "mcu_rinse"],
                    ["The filter holds a carbon layer."],
                )
            ),
            WHOLE_IDEA_REPEATED,
        ),
        (
            lambda d: d["combinations"].append(
                combo(
                    "comb_two",
                    ["mcu_pump", "mcu_valve"],
                    ["The filter holds a carbon layer."],
                    operation=(("Step 1: the pump draws water from the tank.", ("mcu_pump",)),),
                )
            ),
            OPERATION_ELSEWHERE,
        ),
        (
            lambda d: d["combinations"][0]["operation"][0].update(involves=["mcu_ghost"]),
            OPERATION_UNKNOWN_ID,
        ),
        (
            lambda d: d["candidates"][3].update(behaviours=["The valve is always open."]),
            QUOTE_NOT_IN_INPUT,
        ),
        (
            lambda d: d["combinations"][0]["operation"][0].update(quote="Step 9: wait."),
            QUOTE_NOT_IN_INPUT,
        ),
    ],
)
def test_each_typed_check_refuses_by_name(change, message):
    data = answer()
    change(data)
    assert refused(data) == message


def test_a_combination_inside_one_parent_folds_into_it():
    data = answer()
    data["candidates"].append(
        part(
            "mcu_mesh",
            "Mesh",
            ["The filter holds a carbon layer."],
            parent="mcu_filter",
            features=(("f_mesh", "filter"),),
        )
    )
    data["combinations"].append(
        combo("comb_inner", ["mcu_carbon", "mcu_mesh"], ["The filter holds a carbon layer."])
    )
    folded, rows = fold(typed(data))
    assert [k.combination.combination_id for k in folded.combinations] == ["comb_whole"]


def test_the_record_holds_kinds_and_counts_and_the_idea_kind_note_counts_disagreement():
    model = typed(answer())
    _, rows = fold(model)
    record = typed_record(model, rows)
    assert record["idea_kind"] == "DEVICE" and record["top_level_parts"] == 4
    assert record["sub_parts"] == 1
    text = json.dumps(record)
    assert "pump moves" not in text  # ids and counts only, never idea text
    other = dict(record, idea_kind="METHOD")
    assert idea_kind_note({"decompose_a": record, "decompose_b": other}) == {
        "idea_kinds": {"decompose_a": "DEVICE", "decompose_b": "METHOD"},
        "idea_kind_differs": True,
    }
    assert (
        idea_kind_note({"decompose_a": record, "decompose_b": record})["idea_kind_differs"] is False
    )


# Review round 1 (cloud, NOT CONFORMING): each finding's case.


def test_m1_reserved_feature_ids_are_refused_by_name():
    from novelty_harness.mcu.typed_decomposition import RESERVED_FEATURE_ID

    for owner in (3, 2):  # a part with a behaviour; a sub-part with a behaviour
        data = answer()
        data["candidates"][owner]["mcu"]["features"].append(
            {"feature_id": "behaviour:1", "concept": "valve"}
        )
        data["candidates"][owner]["behaviours"] = ["The valve never opens while the pump runs."]
        assert refused(data) == RESERVED_FEATURE_ID


def test_m1_m4_a_combination_naming_a_sub_part_is_refused_by_name():
    from novelty_harness.mcu.typed_decomposition import SUB_PART_IN_COMBINATION

    data = answer()
    data["combinations"].append(
        combo("comb_two", ["mcu_pump", "mcu_carbon"], ["The filter holds a carbon layer."])
    )
    assert refused(data) == SUB_PART_IN_COMBINATION
    data = answer()
    data["combinations"][0]["combination"]["relationships"] = [
        {"subject": "mcu_pump", "relation": "feeds", "object": "mcu_carbon"}
    ]
    assert refused(data) == SUB_PART_IN_COMBINATION


def test_m2_step_ids_are_named_by_reading_and_two_readings_merge():
    from novelty_harness.domain.mcu import MCUCombination

    a, _ = fold(typed(answer()))
    data = answer(strategy="RELATIONSHIP_FOCUSED")
    data["combinations"][0]["operation"] = [
        {"quote": "Step 2: rinse the carbon layer with clean water.", "involves": ["mcu_rinse"]}
    ]
    b, _ = fold(typed(data))
    fa, fb = a.combinations[0].combination.features, b.combinations[0].combination.features
    assert [f.feature_id for f in fa] == ["step:A:1"] and [f.feature_id for f in fb] == ["step:B:1"]
    merged = a.combinations[0].combination.model_dump()
    merged["features"] = [f.model_dump() for f in (*fa, *fb)]
    MCUCombination.model_validate(merged)  # reconciliation's merge re-validates this


def test_m4_a_sub_parts_stated_fields_links_and_questions_stay():
    data = answer()
    sub = data["candidates"][2]
    sub["mcu"]["features"].append({"feature_id": "f_layer", "concept": "carbon layer"})
    sub["mcu"]["relationships"] = [
        {"subject": "f_layer", "relation": "made of", "object": "f_shell"}
    ]
    sub["unresolved_questions"] = ["How thick is the layer?"]
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _ = fold(model)
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    ids = {f.feature_id for f in filt.mcu.features}
    assert "sub:mcu_carbon:field:mechanism" in ids
    assert [(r.subject, r.object) for r in filt.mcu.relationships] == [
        ("sub:mcu_carbon:f_layer", "sub:mcu_carbon:f_shell")
    ]
    assert "How thick is the layer?" in filt.unresolved_questions


def test_m1_one_top_level_part_keeps_its_steps_as_behaviours():
    text = "A pump moves water. Step 1: the pump draws water from the tank."
    data = answer(
        candidates=[
            part(
                "mcu_pump",
                "Pump",
                ["A pump moves water."],
                features=(("f_pump", "pump"),),
                behaviours=("Step 1: the pump draws water from the tank.",),
            )
        ],
        combinations=[],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, _ = fold(model)
    assert "Step 1: the pump draws water from the tank." in folded.candidates[0].source_support


# Review round 2 (cloud, NOT CONFORMING): each finding's case.


def _snapshot(data):
    from novelty_harness.mcu.part_scope import answer_snapshot, combination_snapshot

    flat = plain(typed(data))
    return answer_snapshot(flat, idea()), combination_snapshot(flat, idea())


def _faults(earlier, later):
    from novelty_harness.mcu.part_scope import retention_faults
    from novelty_harness.mcu.typed_decomposition import moved_to_operation, retention_view

    flags, combos = _snapshot(earlier)
    model = typed(later)
    return retention_faults(moved_to_operation(flags, model), retention_view(model), combos)


def test_r2_mat1_a_component_sent_to_the_operation_list_is_still_lost():
    later = answer()
    later["candidates"] = [c for c in later["candidates"] if c["mcu"]["mcu_id"] != "mcu_valve"]
    whole = later["combinations"][0]
    whole["combination"]["member_ids"].remove("mcu_valve")
    whole["operation"] += [
        {"quote": "A valve opens when the tank is full.", "involves": ["mcu_pump"]},
        {"quote": "The valve never opens while the pump runs.", "involves": ["mcu_pump"]},
    ]
    validate_typed(typed(later), TEXT)
    assert _faults(answer(), later)  # not excused: never worded as a step


def test_r2_mat1_a_moved_step_must_keep_its_features_in_the_sentence():
    earlier = answer()
    earlier["candidates"].append(
        part(
            "mcu_draw",
            "Draw",
            ["Step 1: the pump draws water from the tank."],
            kind="METHOD_STEP",
            features=(("f_x", "suction hose"),),
        )
    )
    earlier["combinations"][0]["combination"]["member_ids"].append("mcu_draw")
    earlier["combinations"][0]["operation"] = []
    assert _faults(earlier, answer())  # "suction hose" is in no sentence it moved to
    earlier["candidates"][-1]["mcu"]["features"] = [{"feature_id": "f_x", "concept": "draws water"}]
    assert _faults(earlier, answer()) == ()


def test_r2_mat2_one_top_level_part_holds_its_moved_step_as_a_behaviour():
    text = "A pump moves water. Step 1: the pump draws water from the tank."
    step = "Step 1: the pump draws water from the tank."
    earlier = answer(
        candidates=[
            part("mcu_pump", "Pump", ["A pump moves water."], features=(("f_pump", "pump"),)),
            part("mcu_draw", "Draw", [step], kind="METHOD_STEP"),
        ],
        combinations=[
            combo("comb_whole", ["mcu_pump", "mcu_draw"], ["A pump moves water."], whole=True)
        ],
    )
    later = answer(
        candidates=[
            part(
                "mcu_pump",
                "Pump",
                ["A pump moves water."],
                features=(("f_pump", "pump"),),
                behaviours=(step,),
            )
        ],
        combinations=[],
    )
    validate_typed(typed(later), text)
    from novelty_harness.mcu.part_scope import answer_snapshot, retention_faults
    from novelty_harness.mcu.typed_decomposition import moved_to_operation, retention_view

    cir = idea(text)
    flags = answer_snapshot(plain(typed(earlier)), cir)
    model = typed(later)
    assert retention_faults(moved_to_operation(flags, model), retention_view(model)) == ()


def test_r2_mat3_a_member_made_a_sub_part_still_states_the_earlier_combination():
    earlier = answer()
    later = answer()
    later["candidates"][3]["parent_id"] = "mcu_pump"  # the valve becomes a sub-part
    later["combinations"][0]["combination"]["member_ids"].remove("mcu_valve")
    validate_typed(typed(later), TEXT)
    assert _faults(earlier, later) == ()


def test_r2_minor1_a_sub_part_feature_named_like_a_field_folds():
    data = answer()
    data["candidates"][2]["mcu"]["features"].append(
        {"feature_id": "mechanism", "concept": "coconut shell"}
    )
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _ = fold(model)
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    ids = [f.feature_id for f in filt.mcu.features]
    assert "sub:mcu_carbon:mechanism" in ids and "sub:mcu_carbon:field:mechanism" in ids
