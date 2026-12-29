"""ADR-140: the typed decomposition answer (v5), its native checks and the fold
(option A: the application attaches a step the model tied to components)."""

import json
from typing import Any

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.decomposition import validate_decomposition
from novelty_harness.mcu.part_scope import validate_part_scope
from novelty_harness.mcu.typed_decomposition import (
    BAD_PARENT,
    CARRIER_MISPLACED,
    CARRIER_UNKNOWN,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    QUOTE_NOT_IN_INPUT,
    RESERVED_FEATURE_ID,
    TOO_MANY_TOP_LEVEL,
    TYPED_A_VERSION,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    TypedDecomposition,
    fold,
    fold_with_notes,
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
    "Step 2: rinse the carbon layer with clean water. "
    "First sensor reads the tank level. A tank holds the water. A hose links the pump. "
    "A lid covers the tank. A meter shows the flow. Only indoors."
)
# Four more top-level parts, so the base answer stands at the limit of 8 and its
# sub-part stays a sub-part (option A review MAT-2: below 8 a sub-part is promoted).
FILLERS = (
    ("mcu_tank", "Tank", "A tank holds the water.", "tank"),
    ("mcu_hose", "Hose", "A hose links the pump.", "hose"),
    ("mcu_lid", "Lid", "A lid covers the tank.", "lid"),
    ("mcu_meter", "Meter", "A meter shows the flow.", "meter"),
)
FILLER_IDS = [f[0] for f in FILLERS]
BASE = ["mcu_pump", "mcu_filter", "mcu_valve", "mcu_rinse", *FILLER_IDS]
DRAW = "Step 1: the pump draws water from the tank."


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
    carried_by: tuple[str, ...] = (),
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
        "carried_by": list(carried_by),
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
            *(part(i, label, [text], features=((f"f_{w}", w),)) for i, label, text, w in FILLERS),
        ],
        "global_unknowns": [],
        "combinations": [
            combo(
                "comb_whole",
                list(BASE),
                ["A pump moves water through a filter."],
                whole=True,
                operation=((DRAW, ("mcu_pump",)),),
            ),
        ],
    }
    data.update(changes)
    return data


def with_draw(data: dict[str, Any], **kw: Any) -> dict[str, Any]:
    """The draw step given as a METHOD_STEP the model tied to the pump."""
    step = part(
        "mcu_draw",
        "Draw",
        [DRAW],
        kind="METHOD_STEP",
        features=(("f_draw", "draws water"), ("f_tank", "tank")),
        **kw,
    )
    step["mcu"]["relationships"] = [{"subject": "f_draw", "relation": "from", "object": "f_tank"}]
    step["unresolved_questions"] = ["How fast does it draw?"]
    data["candidates"].append(step)
    data["combinations"][0]["operation"] = []
    data["combinations"][0]["combination"]["member_ids"].append("mcu_draw")
    return data


def typed(data: dict[str, Any]) -> TypedDecomposition:
    return TypedDecomposition.model_validate_json(json.dumps(data))


def refused(data: dict[str, Any], text: str = TEXT) -> str:
    with pytest.raises(ValueError) as caught:
        validate_typed(typed(data), text)
    return str(caught.value)


def ids(folded) -> list[str]:
    return [c.mcu.mcu_id for c in folded.candidates]


def test_a_good_answer_passes_v4_checks_and_the_typed_checks():
    model = typed(answer())
    flat = plain(model)
    validate_decomposition(flat, TEXT)
    validate_part_scope(flat, idea())
    validate_typed(model, TEXT)
    assert ids(flat) == [
        "mcu_pump",
        "mcu_filter",
        "mcu_carbon",
        "mcu_valve",
        "mcu_rinse",
        *FILLER_IDS,
    ]


def test_the_fold_keeps_every_quote_and_lists_depth():
    folded, rows = fold(typed(answer()))
    validate_decomposition(folded, TEXT)
    assert ids(folded) == BASE
    by_id = {c.mcu.mcu_id: c for c in folded.candidates}
    valve = by_id["mcu_valve"]
    assert ("behaviour:1", "The valve never opens while the pump runs.") in {
        (f.feature_id, f.concept) for f in valve.mcu.features
    }
    assert "The valve never opens while the pump runs." in valve.source_support
    filt = by_id["mcu_filter"]
    assert "The carbon layer is made of coconut shell." in filt.source_support
    assert {"sub:mcu_carbon", "sub:mcu_carbon:f_shell"} <= {f.feature_id for f in filt.mcu.features}
    (whole,) = folded.combinations
    assert [(f.feature_id, f.concept) for f in whole.combination.features] == [("step:A:1", DRAW)]
    depth = {r.item_id: (r.depth, r.parent, r.kind) for r in rows}
    assert depth["mcu_carbon"] == (2, "mcu_filter", "CONTENT")
    assert depth["comb_whole"] == (1, "", "WHOLE_IDEA")


def test_c4_a_step_tied_to_nothing_stays_a_part():
    """Condition 4 and design change 1: the rinse step names the carbon layer but the
    model tied it to no component, so it stays a part whatever its wording."""
    folded, rows = fold(typed(answer()))
    assert "mcu_rinse" in ids(folded)
    assert {r.item_id: r.depth for r in rows}["mcu_rinse"] == 1


def test_c1_c2_c3_a_step_the_model_tied_is_attached_with_everything_it_states():
    model = typed(with_draw(answer(), carried_by=("mcu_pump",)))
    validate_typed(model, TEXT)
    folded, rows, notes = fold_with_notes(model)
    validate_decomposition(folded, TEXT)
    assert "mcu_draw" not in ids(folded)
    (whole,) = folded.combinations
    features = {f.feature_id: f.concept for f in whole.combination.features}
    assert features["step:A:mcu_draw"] == DRAW
    assert features["step:A:mcu_draw:f_draw"] == "draws water"
    assert features["step:A:mcu_draw:f_tank"] == "tank"
    assert DRAW in whole.source_support
    assert set(whole.combination.member_ids) == set(BASE)
    # Condition 3: the step's facts go to the whole idea, never onto the component.
    pump = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_pump")
    assert [f.feature_id for f in pump.mcu.features] == ["f_pump"]
    assert "How fast does it draw?" in pump.unresolved_questions  # its question blocks there
    (note,) = notes
    assert note.record() == {
        "item_id": "mcu_draw",
        "carried_by": ["mcu_pump"],
        "went_to": "comb_whole",
        "features": 4,
        "links_in_record": [["f_draw", "f_tank"]],
    }
    row = next(r for r in rows if r.item_id == "mcu_draw")
    assert (row.kind, row.depth, row.parent) == ("ATTACHED_STEP", 2, "comb_whole")


@pytest.mark.parametrize("kind", ["COMPONENT", "CONTENT", "FUNCTION", "SERVICE_ELEMENT"])
def test_c1_only_a_method_step_can_be_tied(kind):
    data = answer()
    data["candidates"][3]["kind"] = kind
    data["candidates"][3]["carried_by"] = ["mcu_pump"]
    assert refused(data) == CARRIER_MISPLACED


def test_c1_a_component_worded_as_a_step_is_never_folded():
    """Round 3 NEW-1: a component whose sentences all read like steps stays a part."""
    data = answer()
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] != "mcu_meter"]
    data["combinations"][0]["combination"]["member_ids"].remove("mcu_meter")
    data["candidates"].append(
        part(
            "mcu_sensor",
            "Level sensor",
            ["First sensor reads the tank level."],
            features=(("f_level", "tank level"),),
        )
    )
    data["combinations"][0]["combination"]["member_ids"].append("mcu_sensor")
    model = typed(data)
    validate_typed(model, TEXT)
    assert "mcu_sensor" in ids(fold(model)[0])


def test_c1_a_sub_part_step_cannot_be_tied():
    data = with_draw(answer(), carried_by=("mcu_pump",))
    data["candidates"][-1]["parent_id"] = "mcu_pump"
    data["combinations"][0]["combination"]["member_ids"].remove("mcu_draw")
    assert refused(data) == CARRIER_MISPLACED


@pytest.mark.parametrize("tie", [("mcu_ghost",), ("mcu_carbon",), ("mcu_rinse",)])
def test_c4_a_tie_to_an_unknown_id_or_a_non_component_is_refused(tie):
    assert refused(with_draw(answer(), carried_by=tie)) == CARRIER_UNKNOWN


def test_c5_the_fold_is_deterministic_and_replayable_from_the_saved_answer():
    data = with_draw(answer(), carried_by=("mcu_pump", "mcu_valve"))
    first = fold_with_notes(typed(data))
    saved = typed(data).model_dump_json()
    again = fold_with_notes(TypedDecomposition.model_validate_json(saved))
    assert first[0].model_dump_json() == again[0].model_dump_json()
    assert [r.record() for r in first[1]] == [r.record() for r in again[1]]
    assert [n.record() for n in first[2]] == [n.record() for n in again[2]]


def test_functions_stand_as_parts():
    """Design change 2: separate functions are parts, never folded into one part."""
    text = (
        "The tool reads a claim. The tool splits the claim into features. "
        "The tool searches each feature. The tool scores each match. "
        "The tool writes a chart. The tool flags missing features."
    )
    sentences = [s.strip() + "." for s in text.split(".") if s.strip()]
    names = ["read", "split", "search", "score", "chart", "flag"]
    candidates = [
        part(f"mcu_{n}", n.title(), [s], kind="FUNCTION", features=((f"f_{n}", n),))
        for n, s in zip(names, sentences, strict=True)
    ]
    data = answer(
        idea_kind="SOFTWARE",
        candidates=candidates,
        combinations=[combo("comb_whole", [f"mcu_{n}" for n in names], [sentences[0]], whole=True)],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, _ = fold(model)
    validate_decomposition(folded, text)
    assert ids(folded) == [f"mcu_{n}" for n in names]


def test_the_limit_of_8_has_sub_parts_as_its_way_out_and_attached_steps_do_not_count():
    extra = part(
        "mcu_x", "Extra", ["A pump moves water through a filter."], features=(("f_x", "pump"),)
    )
    data = answer()
    data["candidates"].append(extra)
    data["combinations"][0]["combination"]["member_ids"].append("mcu_x")
    assert refused(data) == TOO_MANY_TOP_LEVEL  # 9 top-level
    data = with_draw(answer(), carried_by=("mcu_pump",))
    validate_typed(typed(data), TEXT)  # 9 top-level listed, one attached: 8
    data = answer()
    extra["parent_id"] = "mcu_pump"
    data["candidates"].append(extra)
    model = typed(data)
    validate_typed(model, TEXT)
    folded, rows = fold(model)
    assert ids(folded) == BASE and sum(1 for r in rows if r.depth == 2) == 2


def _with_subs(drops: tuple[str, ...]) -> dict[str, Any]:
    data = answer()
    for drop in drops:
        data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] != drop]
        data["combinations"][0]["combination"]["member_ids"].remove(drop)
    data["candidates"] += [
        part(
            "mcu_sense",
            "Sense",
            ["First sensor reads the tank level."],
            kind="FUNCTION",
            parent="mcu_valve",
            features=(("f_sense", "tank level"),),
        ),
        part(
            "mcu_cap",
            "Cap",
            ["A lid covers the tank."],
            parent="mcu_pump",
            features=(("f_cap", "lid"),),
        ),
    ]
    return data


def test_the_lift_8_or_fewer_parts_in_total_are_all_top_level():
    """The build thread's lift: with 8 parts or fewer in total every parent_id is lifted
    (all or nothing), each lifted part joins the whole-idea combination, recorded."""
    data = _with_subs(("mcu_lid", "mcu_meter", "mcu_tank", "mcu_hose"))
    model = typed(data)
    validate_typed(model, TEXT)  # 4 top-level as answered, 3 sub-parts: 7 in total
    folded, rows, _ = fold_with_notes(model)
    assert ids(folded) == [
        "mcu_pump",
        "mcu_filter",
        "mcu_carbon",
        "mcu_valve",
        "mcu_rinse",
        "mcu_sense",
        "mcu_cap",
    ]
    (whole,) = folded.combinations
    assert {"mcu_carbon", "mcu_sense", "mcu_cap"} <= set(whole.combination.member_ids)
    assert all(r.depth == 1 for r in rows if r.item_id.startswith("mcu_"))
    assert typed_record(model, rows)["lifted_sub_parts"] == ["mcu_carbon", "mcu_sense", "mcu_cap"]


def test_the_lift_more_than_8_in_total_honours_the_hierarchy_whatever_the_room():
    data = _with_subs(("mcu_lid", "mcu_meter"))
    model = typed(data)
    validate_typed(model, TEXT)  # 6 top-level, 3 sub-parts: 9 in total
    folded, rows, _ = fold_with_notes(model)
    assert ids(folded) == [
        "mcu_pump",
        "mcu_filter",
        "mcu_valve",
        "mcu_rinse",
        "mcu_tank",
        "mcu_hose",
    ]
    depth = {r.item_id: (r.depth, r.parent) for r in rows}
    assert depth["mcu_sense"] == (2, "mcu_valve") and depth["mcu_cap"] == (2, "mcu_pump")
    assert typed_record(model, rows)["lifted_sub_parts"] == []


def test_the_lift_attached_steps_are_not_counted_and_follow_a_lifted_carrier():
    data = _with_subs(("mcu_lid", "mcu_meter", "mcu_tank", "mcu_hose"))
    data = with_draw(data, carried_by=("mcu_cap",))  # 7 parts plus one attached step
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _, notes = fold_with_notes(model)
    assert "mcu_cap" in ids(folded) and "mcu_draw" not in ids(folded)
    assert notes[0].went_to == "comb_whole"


def test_mat1_with_one_part_the_whole_ideas_step_and_operation_stay_on_it():
    text = "A pump moves water. Step 1: the pump draws water from the tank. A lid covers the tank."
    step = part(
        "mcu_draw",
        "Draw",
        [DRAW],
        kind="METHOD_STEP",
        carried_by=("mcu_pump",),
        features=(("f_draw", "draws water"),),
    )
    data = answer(
        candidates=[
            part("mcu_pump", "Pump", ["A pump moves water."], features=(("f_pump", "pump"),)),
            step,
        ],
        combinations=[
            combo(
                "comb_whole",
                ["mcu_pump", "mcu_draw"],
                ["A pump moves water."],
                whole=True,
                operation=(("A lid covers the tank.", ("mcu_pump",)),),
            )
        ],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, _, notes = fold_with_notes(model)
    (pump,) = folded.candidates
    fids = {f.feature_id: f.concept for f in pump.mcu.features}
    assert fids["step:A:mcu_draw"] == DRAW and fids["step:A:mcu_draw:f_draw"] == "draws water"
    assert fids["step:A:1"] == "A lid covers the tank."
    assert {DRAW, "A lid covers the tank."} <= set(pump.source_support)
    assert notes[0].went_to == "mcu_pump"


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
                    "comb_two",
                    ["mcu_pump", "mcu_valve"],
                    ["The filter holds a carbon layer."],
                    operation=((DRAW, ("mcu_pump",)),),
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
        (
            lambda d: d["candidates"][3]["mcu"]["features"].append(
                {"feature_id": "behaviour:1", "concept": "valve"}
            ),
            RESERVED_FEATURE_ID,
        ),
    ],
)
def test_each_typed_check_refuses_by_name(change, message):
    data = answer()
    change(data)
    assert refused(data) == message


def test_a_parent_cannot_be_an_attached_step():
    data = with_draw(answer(), carried_by=("mcu_pump",))
    data["candidates"].append(
        part(
            "mcu_tankpart",
            "Tank",
            ["A valve opens when the tank is full."],
            parent="mcu_draw",
            features=(("f_t", "tank"),),
        )
    )
    assert refused(data) == BAD_PARENT


def test_a_combination_naming_a_sub_part_reads_it_as_its_parent():
    data = answer()
    extra = combo(
        "comb_two",
        ["mcu_pump", "mcu_carbon"],
        ["A pump moves water through a filter.", "The filter holds a carbon layer."],
    )
    extra["combination"]["relationships"] = [
        {"subject": "mcu_pump", "relation": "moves", "object": "mcu_carbon"},
        {"subject": "mcu_filter", "relation": "holds", "object": "mcu_carbon"},
    ]
    data["combinations"].append(extra)
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _, notes = fold_with_notes(model)
    two = folded.combinations[1].combination
    assert two.member_ids == ("mcu_pump", "mcu_filter")
    assert [(r.subject, r.object) for r in two.relationships] == [("mcu_pump", "mcu_filter")]
    # The link that ends inside one part is kept in the fold record, not dropped silently.
    assert ("mcu_filter", "mcu_carbon") in notes[0].links_in_record


def test_a_combination_inside_one_part_gives_that_part_its_quotes():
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
        combo(
            "comb_inner", ["mcu_carbon", "mcu_mesh"], ["The carbon layer is made of coconut shell."]
        )
    )
    folded, rows = fold(typed(data))
    assert [k.combination.combination_id for k in folded.combinations] == ["comb_whole"]
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    assert "assembly:comb_inner:1" in {f.feature_id for f in filt.mcu.features}
    assert {r.item_id: (r.depth, r.parent) for r in rows}["comb_inner"] == (2, "mcu_filter")


def test_a_combination_that_becomes_a_copy_is_merged_with_its_quotes():
    data = answer()
    data["combinations"].append(
        combo(
            "comb_again",
            list(BASE),
            ["The filter holds a carbon layer."],
        )
    )
    folded, rows = fold(typed(data))
    (whole,) = folded.combinations
    assert "The filter holds a carbon layer." in whole.source_support
    assert {r.item_id: (r.depth, r.parent) for r in rows}["comb_again"] == (2, "comb_whole")


def test_sub_parts_stated_fields_links_and_questions_stay():
    data = answer()
    sub = data["candidates"][2]
    sub["mcu"]["features"].append({"feature_id": "f_layer", "concept": "carbon layer"})
    sub["mcu"]["features"].append({"feature_id": "mechanism", "concept": "coconut shell"})
    sub["mcu"]["relationships"] = [
        {"subject": "f_layer", "relation": "made of", "object": "f_shell"}
    ]
    sub["unresolved_questions"] = ["How thick is the layer?"]
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _ = fold(model)
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    fids = {f.feature_id for f in filt.mcu.features}
    assert {"sub:mcu_carbon:field:mechanism", "sub:mcu_carbon:mechanism"} <= fids
    assert [(r.subject, r.object) for r in filt.mcu.relationships] == [
        ("sub:mcu_carbon:f_layer", "sub:mcu_carbon:f_shell")
    ]
    assert "How thick is the layer?" in filt.unresolved_questions


def test_step_ids_are_named_by_reading_and_two_readings_merge():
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
    MCUCombination.model_validate(merged)


def test_one_top_level_part_takes_its_attached_step():
    text = "A pump moves water. Step 1: the pump draws water from the tank."
    step = part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_pump",))
    data = answer(
        candidates=[
            part("mcu_pump", "Pump", ["A pump moves water."], features=(("f_pump", "pump"),)),
            step,
        ],
        combinations=[],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, _ = fold(model)
    (pump,) = folded.candidates
    assert DRAW in pump.source_support
    assert "step:A:mcu_draw" in {f.feature_id for f in pump.mcu.features}


def test_the_record_holds_ids_and_counts_only_and_the_idea_kind_note_counts_disagreement():
    model = typed(with_draw(answer(), carried_by=("mcu_pump",)))
    _, rows = fold(model)
    record = typed_record(model, rows)
    assert record["idea_kind"] == "DEVICE" and record["top_level_parts"] == 8
    assert record["fold_notes"][0]["item_id"] == "mcu_draw"
    text = json.dumps(record)
    assert "pump moves" not in text and "draws water" not in text
    other = dict(record, idea_kind="METHOD")
    assert idea_kind_note({"decompose_a": record, "decompose_b": other}) == {
        "idea_kinds": {"decompose_a": "DEVICE", "decompose_b": "METHOD"},
        "idea_kind_differs": True,
    }
    assert not idea_kind_note({"decompose_a": record, "decompose_b": record})["idea_kind_differs"]


def test_r2_one_part_with_sub_parts_and_no_whole_idea_is_not_split_up():
    """Option A review round 2 NEW-MAT-1: with no whole-idea combination the one part
    keeps its sub-parts, and a step tied to a sub-part lands on that one part."""
    text = (
        "A pump moves water through a filter. The filter holds a carbon layer. "
        "Step 1: the pump draws water from the tank."
    )
    data = answer(
        candidates=[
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
                parent="mcu_pump",
                features=(("f_filter", "filter"),),
            ),
            part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_filter",)),
        ],
        combinations=[],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, _, notes = fold_with_notes(model)
    assert ids(folded) == ["mcu_pump"] and not folded.combinations
    assert notes[0].went_to == "mcu_pump"


def test_r2_a_step_note_names_the_combination_that_stands():
    data = answer()
    data["combinations"].insert(
        0, combo("comb_first", list(BASE), ["The filter holds a carbon layer."])
    )
    data = with_draw(data, carried_by=("mcu_pump",))
    data["combinations"][0]["combination"]["member_ids"].remove("mcu_draw")
    data["combinations"][1]["combination"]["member_ids"].append("mcu_draw")
    data["combinations"][1]["operation"] = []
    model = typed(data)
    folded, rows, notes = fold_with_notes(model)
    (kept,) = folded.combinations
    assert kept.combination.combination_id == "comb_first"
    assert notes[0].went_to == "comb_first"
    assert "step:A:mcu_draw" in {f.feature_id for f in kept.combination.features}
