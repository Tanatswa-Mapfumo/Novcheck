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
    ONE_PARENT_NO_WHOLE,
    ONE_PARENT_TOO_MANY,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    QUOTE_NOT_IN_INPUT,
    RESERVED_FEATURE_ID,
    TOO_MANY_TOP_LEVEL,
    TYPED_A_VERSION,
    TYPED_B_VERSION,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    Shape,
    TypedDecomposition,
    fold,
    fold_with_notes,
    idea_kind_note,
    plain,
    reshape,
    shape_of,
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
    never = "The valve never opens while the pump runs."
    # The Mac's review M3: a behaviour is the whole idea's, never its part's (the part
    # keeps its own statement and features; nothing else of it cites the sentence).
    assert [(f.feature_id, f.concept) for f in valve.mcu.features] == [("f_valve", "valve")]
    assert never not in valve.source_support
    filt = by_id["mcu_filter"]
    assert "The carbon layer is made of coconut shell." in filt.source_support
    assert {"sub:mcu_carbon", "sub:mcu_carbon:f_shell"} <= {f.feature_id for f in filt.mcu.features}
    (whole,) = folded.combinations
    assert [(f.feature_id, f.concept) for f in whole.combination.features] == [
        ("step:A:1", DRAW),
        ("behaviour:A:mcu_valve:1", never),
    ]
    assert never in whole.source_support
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
    assert notes[0].record() == {
        "item_id": "mcu_draw",
        "carried_by": ["mcu_pump"],
        "went_to": "comb_whole",
        "features": 5,
        "links_carried": [["f_draw", "f_tank"]],
        "same_as": None,
    }
    # The Mac's review m2: the step's own link is a feature in the words of the excerpt
    # that grounds it; condition (c): those words are the step's sentence, so it is that
    # one feature, as is its stated mechanism, each merge recorded.
    merged = {(n.item_id, n.went_to, n.same_as) for n in notes[1:]}
    assert ("step:A:link:mcu_draw:1", "comb_whole", "step:A:mcu_draw") in merged
    assert ("step:A:mcu_draw:field:mechanism", "comb_whole", "step:A:mcu_draw") in merged
    assert "step:A:link:mcu_draw:1" not in features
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


def test_f2_with_one_component_its_tied_step_stays_a_part_and_nothing_lands_on_it():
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
    folded, rows, notes = fold_with_notes(model)
    # Was MAT-1 (the step and operation stayed on the one part). Review of the delta F2:
    # the tied step stays a part, the whole idea is a combination of the two, and
    # nothing of the step or the operation lands on the component.
    assert ids(folded) == ["mcu_pump", "mcu_draw"] and not notes
    (whole,) = folded.combinations
    assert set(whole.combination.member_ids) == {"mcu_pump", "mcu_draw"}
    assert {f.feature_id: f.concept for f in whole.combination.features} == {
        "step:A:1": "A lid covers the tank."
    }
    pump = folded.candidates[0]
    assert [f.feature_id for f in pump.mcu.features] == ["f_pump"]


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
    # The Mac's review m2: the link that ends inside one part is a feature of the
    # combination that stands, and the fold record names it.
    assert ("mcu_filter", "mcu_carbon") in notes[0].links_carried
    assert "assembly:A:link:comb_two:1" in {f.feature_id for f in two.features}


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
    assert "The carbon layer is made of coconut shell." in filt.source_support
    assert {r.item_id: (r.depth, r.parent) for r in rows}["comb_inner"] == (2, "mcu_filter")
    # Condition (c): its quote and statement are the carbon layer's sentence, already a
    # feature of the filter, so they are that one feature, each merge recorded.
    notes = fold_with_notes(typed(data))[2]
    merged = {(n.item_id, n.same_as) for n in notes if n.same_as}
    assert {
        ("assembly:A:comb_inner:statement", "sub:mcu_carbon"),
        ("assembly:A:comb_inner:1", "sub:mcu_carbon"),
    } <= merged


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
    # The Mac's review m2: the merged combination's statement stays something to show.
    concepts = {f.feature_id: f.concept for f in whole.combination.features}
    assert concepts["assembly:A:comb_again:statement"] == "The filter holds a carbon layer."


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
    assert [(r.subject, r.object) for r in filt.mcu.relationships] == [
        ("sub:mcu_carbon:f_layer", "sub:mcu_carbon:f_shell")
    ]
    assert "How thick is the layer?" in filt.unresolved_questions
    # Condition (c): the stated mechanism is the sub-part's own sentence, so it is that
    # one feature, recorded. The sub-part's own "mechanism" feature has the shell's words
    # but is the model's own, and a link end: kept as answered (review of the delta F4).
    merged = {(n.item_id, n.same_as) for n in fold_with_notes(model)[2] if n.same_as}
    assert merged == {("sub:mcu_carbon:field:mechanism", "sub:mcu_carbon")}
    assert "sub:mcu_carbon:mechanism" in {f.feature_id for f in filt.mcu.features}


def test_step_ids_are_named_by_reading_and_two_readings_merge():
    from novelty_harness.domain.mcu import MCUCombination

    a, _ = fold(typed(answer()))
    data = answer(strategy="RELATIONSHIP_FOCUSED")
    data["combinations"][0]["operation"] = [
        {"quote": "Step 2: rinse the carbon layer with clean water.", "involves": ["mcu_rinse"]}
    ]
    b, _ = fold(typed(data))
    fa, fb = a.combinations[0].combination.features, b.combinations[0].combination.features
    assert [f.feature_id for f in fa] == ["step:A:1", "behaviour:A:mcu_valve:1"]
    assert [f.feature_id for f in fb] == ["step:B:1", "behaviour:B:mcu_valve:1"]
    merged = a.combinations[0].combination.model_dump()
    merged["features"] = [f.model_dump() for f in (*fa, *fb)]
    MCUCombination.model_validate(merged)


def test_f2_one_component_and_a_step_tied_to_it_are_two_parts_needing_the_whole_idea():
    """Was: one top-level part took its attached step. Review of the delta F2: a step
    never lands on a component, so with one other candidate the tied step stays a part
    and the two need the whole-idea combination."""
    text = "A pump moves water. Step 1: the pump draws water from the tank."
    step = part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_pump",))
    data = answer(
        candidates=[
            part("mcu_pump", "Pump", ["A pump moves water."], features=(("f_pump", "pump"),)),
            step,
        ],
        combinations=[],
    )
    assert refused(data, text) == WHOLE_IDEA_COUNT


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


def test_m2_one_part_with_sub_parts_and_no_whole_idea_is_refused():
    """Was option A review round 2 NEW-MAT-1 (the one part kept its sub-parts). The Mac's
    review M1, M2: one top-level part holding the others is never accepted."""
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
    assert refused(data, text) == ONE_PARENT_NO_WHOLE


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


def test_lift_review_mat1_the_whole_idea_holds_every_part_after_the_lift():
    """Lift review MAT-1, repro 1: the whole-idea combination named the sub-part in place
    of its parent; after the lift it holds every part, answered and lifted."""
    data = answer()
    data["candidates"] = [c for c in data["candidates"] if c["mcu"]["mcu_id"] not in FILLER_IDS]
    data["combinations"][0]["combination"]["member_ids"] = [
        "mcu_pump",
        "mcu_carbon",
        "mcu_valve",
        "mcu_rinse",
    ]
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _, _ = fold_with_notes(model)
    (whole,) = folded.combinations
    assert (
        set(whole.combination.member_ids)
        == set(ids(folded))
        == {
            "mcu_pump",
            "mcu_filter",
            "mcu_carbon",
            "mcu_valve",
            "mcu_rinse",
        }
    )
    assert shape_of(model).kind == "LIFTED"


def test_lift_review_mat1_a_step_tied_to_a_lifted_part_stays_on_the_whole_idea():
    """Lift review MAT-1, repro 2: one answered part, its sub-part, a step tied to the
    sub-part and a whole-idea combination naming only those: after the lift the whole
    idea is a combination of both parts, and the step and operation sentence are its
    features, never a component's (condition 3)."""
    text = (
        "The filter holds a carbon layer. The carbon layer is made of coconut shell. "
        "Step 1: the pump draws water from the tank. A lid covers the tank."
    )
    data = answer(
        candidates=[
            part("mcu_filter", "Filter", ["The filter holds a carbon layer."]),
            part(
                "mcu_carbon",
                "Carbon",
                ["The carbon layer is made of coconut shell."],
                parent="mcu_filter",
            ),
            part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_carbon",)),
        ],
        combinations=[
            combo(
                "comb_whole",
                ["mcu_carbon", "mcu_draw"],
                ["The filter holds a carbon layer."],
                whole=True,
                operation=(("A lid covers the tank.", ("mcu_filter",)),),
            )
        ],
    )
    model = typed(data)
    validate_typed(model, text)
    folded, rows, notes = fold_with_notes(model)
    assert ids(folded) == ["mcu_filter", "mcu_carbon"]
    (whole,) = folded.combinations
    assert set(whole.combination.member_ids) == {"mcu_filter", "mcu_carbon"}
    fids = {f.feature_id for f in whole.combination.features}
    assert {"step:A:1", "step:A:mcu_draw"} <= fids
    assert not any(
        f.feature_id.startswith(("step:", "assembly:"))
        for c in folded.candidates
        for f in c.mcu.features
    )
    assert notes[0].went_to == "comb_whole"
    assert ("mcu_carbon", "COMPONENT", 1, "mcu_filter") in {
        (r.item_id, r.kind, r.depth, r.parent) for r in rows
    }


WRAP_TEXT = (
    "The purifier cleans water at home. A pump moves water through a filter. "
    "The filter holds a carbon layer. The purifier never runs dry. "
    "Step 1: the pump draws water from the tank."
)


def _wrapped(**kw: Any) -> dict[str, Any]:
    wrapper = part(
        "mcu_purifier",
        "Purifier",
        ["The purifier cleans water at home."],
        features=(("f_clean", "cleans water"), ("f_home", "home")),
        behaviours=("The purifier never runs dry.",),
    )
    wrapper["mcu"]["relationships"] = [{"subject": "f_clean", "relation": "at", "object": "f_home"}]
    wrapper["unresolved_questions"] = ["What flow rate?"]
    step = part("mcu_draw", "Draw", [DRAW], kind="METHOD_STEP", carried_by=("mcu_purifier",))
    step["unresolved_questions"] = ["How fast does it draw?"]
    return answer(
        candidates=[
            wrapper,
            part(
                "mcu_pump",
                "Pump",
                ["A pump moves water through a filter."],
                parent="mcu_purifier",
                features=(("f_pump", "pump"),),
            ),
            part(
                "mcu_filter",
                "Filter",
                ["The filter holds a carbon layer."],
                parent="mcu_purifier",
                features=(("f_filter", "filter"),),
            ),
            step,
        ],
        combinations=[],
        **kw,
    )


def test_without_sub_parts_or_above_8_the_answer_is_read_as_answered():
    assert shape_of(typed(answer())) == Shape("AS_ANSWERED")  # 9 parts in total
    plain_answer = answer()
    plain_answer["candidates"] = [
        c for c in plain_answer["candidates"] if c["mcu"]["mcu_id"] != "mcu_carbon"
    ]
    model = typed(plain_answer)
    assert reshape(model) == (model, Shape("AS_ANSWERED"))


def test_lift_review_m2_m3_lifted_parts_keep_the_parents_questions_and_counts_are_exact():
    data = _wrapped()
    data["candidates"][3]["carried_by"] = ["mcu_filter"]
    data["combinations"] = [
        combo(
            "comb_w",
            ["mcu_purifier", "mcu_pump"],
            ["The purifier cleans water at home."],
            whole=True,
        )
    ]
    model = typed(data)
    validate_typed(model, WRAP_TEXT)
    assert shape_of(model).kind == "LIFTED"
    folded, _ = fold(model)
    questions = {c.mcu.mcu_id: c.unresolved_questions for c in folded.candidates}
    assert (
        "What flow rate?" in questions["mcu_pump"] and "What flow rate?" in questions["mcu_filter"]
    )


def _shape(kind: str, strategy: str) -> dict[str, Any]:
    """The same idea answered in three shapes; each ends with the pump and the filter as
    parts and one whole-idea combination."""
    version = TYPED_A_VERSION if strategy == "INDEPENDENCE_FOCUSED" else TYPED_B_VERSION
    pump = part(
        "mcu_pump", "Pump", ["A pump moves water through a filter."], features=(("f_pump", "pump"),)
    )
    filt = part(
        "mcu_filter",
        "Filter",
        ["The filter holds a carbon layer."],
        features=(("f_filter", "filter"),),
    )
    whole = ["The purifier cleans water at home."]
    if kind == "LIFTED":
        filt["parent_id"] = "mcu_pump"  # the whole idea names the sub-part: read as its parent
    members = ["mcu_pump", "mcu_filter"]
    return answer(
        strategy=strategy,
        prompt_version=version,
        candidates=[pump, filt],
        combinations=[combo("comb_whole", members, whole, whole=True)],
    )


@pytest.mark.parametrize(
    "left,right",
    [("LIFTED", "AS_ANSWERED"), ("AS_ANSWERED", "LIFTED")],
)
def test_mixed_shapes_reconcile_to_the_same_parts_and_one_whole_idea(left, right):
    """Build thread: two readings of one idea in different shapes reach reference
    reconciliation with the same parts and one whole-idea combination each, and merge
    with no id collision."""
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
    from novelty_harness.mcu.source_inventory import build_source_inventory
    from tests.fixtures.reference_batch import identity_reference_plan

    readings = []
    for kind, strategy in ((left, "INDEPENDENCE_FOCUSED"), (right, "RELATIONSHIP_FOCUSED")):
        model = typed(_shape(kind, strategy))
        validate_typed(model, WRAP_TEXT)
        assert shape_of(model).kind == kind
        folded = fold(model)[0]
        assert ids(folded) == ["mcu_pump", "mcu_filter"]
        (whole,) = folded.combinations
        assert set(whole.combination.member_ids) == {"mcu_pump", "mcu_filter"}
        readings.append(folded)
    cir = idea(WRAP_TEXT)
    inventory = build_source_inventory(cir, *readings)
    plan = identity_reference_plan(inventory)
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
    built = construct_reconciliation(cir, inventory, ReconciliationPlanV1.model_validate(plan))
    assert len(built.candidates) == 2
    (merged,) = built.combinations
    fids = [f.feature_id for f in merged.combination.features]
    assert len(fids) == len(set(fids))


def test_m1_a_component_holding_sub_parts_needs_the_whole_idea_and_then_stays_a_target():
    """The Mac's review M1 (the pump probe): one component holding the others is refused,
    with a note that moves nothing; once the whole-idea combination is added the lift
    applies and the component stays a part (a target). Build thread condition 1: a
    whole-idea combination naming only the sub-parts holds every part after the lift,
    recorded (one naming only the wrapper cannot exist: a combination has 2 members)."""
    data = _wrapped()
    assert refused(data, WRAP_TEXT) == ONE_PARENT_NO_WHOLE
    data["combinations"] = [
        combo(
            "comb_w",
            ["mcu_pump", "mcu_filter"],
            ["The purifier cleans water at home."],
            whole=True,
        )
    ]
    model = typed(data)
    validate_typed(model, WRAP_TEXT)
    folded, rows, notes = fold_with_notes(model)
    assert ids(folded) == ["mcu_purifier", "mcu_pump", "mcu_filter"]
    (whole,) = folded.combinations
    assert set(whole.combination.member_ids) == {"mcu_purifier", "mcu_pump", "mcu_filter"}
    record = typed_record(model, rows, notes)
    assert record["shape"] == "LIFTED"
    assert record["lifted_sub_parts"] == ["mcu_pump", "mcu_filter"]
    assert "wrapper" not in record and record["top_level_parts"] == 3


def _one_holding(subs: int) -> dict[str, Any]:
    data = _wrapped()
    data["candidates"] = data["candidates"][:1] + [
        part(f"mcu_s{n}", f"S{n}", ["A pump moves water through a filter."], parent="mcu_purifier")
        for n in range(subs)
    ]
    return data


@pytest.mark.parametrize("whole", [False, True])
def test_m2_one_part_holding_more_than_8_is_refused_whatever_else(whole):
    """The Mac's review M2: one top-level part with 8 sub-parts (9 in all) was accepted as
    answered; it is now refused by name, with or without a whole-idea combination."""
    data = _one_holding(8)
    if whole:
        data["combinations"] = [
            combo(
                "comb_w", ["mcu_s0", "mcu_s1"], ["The purifier cleans water at home."], whole=True
            )
        ]
    assert refused(data, WRAP_TEXT) == ONE_PARENT_TOO_MANY
    assert refused(_one_holding(7), WRAP_TEXT) == ONE_PARENT_NO_WHOLE  # 8 in all


def test_m3_a_sub_parts_behaviour_goes_to_the_whole_idea_named_by_reading_and_part():
    data = answer(strategy="RELATIONSHIP_FOCUSED", prompt_version=TYPED_B_VERSION)
    data["candidates"][2]["behaviours"] = ["Only indoors."]
    folded, _ = fold(typed(data))
    (whole,) = folded.combinations
    fids = [f.feature_id for f in whole.combination.features]
    assert fids == ["step:B:1", "behaviour:B:mcu_carbon:1", "behaviour:B:mcu_valve:1"]
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    assert not any("behaviour" in f.feature_id for f in filt.mcu.features)


def test_m3_a_part_whose_only_quote_is_its_behaviour_keeps_it():
    """Build thread condition (a): a behaviour sentence leaves a part's support only when
    nothing else of the part cites it; no part ends with empty support."""
    never = "The valve never opens while the pump runs."
    data = answer()
    data["candidates"][3] = part(
        "mcu_valve", "Valve", [never], features=(("f_valve", "valve"),), behaviours=(never,)
    )
    model = typed(data)
    validate_typed(model, TEXT)
    folded, _ = fold(model)
    valve = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_valve")
    assert valve.source_support == (never,)
    (whole,) = folded.combinations
    assert never in whole.source_support
    assert ("behaviour:A:mcu_valve:1", never) in {
        (f.feature_id, f.concept) for f in whole.combination.features
    }


def test_m3_with_a_single_part_and_no_whole_idea_its_behaviour_stays_on_it():
    text = "A valve opens when the tank is full. The valve never opens while the pump runs."
    never = "The valve never opens while the pump runs."
    data = answer(
        candidates=[
            part(
                "mcu_valve",
                "Valve",
                ["A valve opens when the tank is full."],
                features=(("f_valve", "valve"),),
                behaviours=(never,),
            )
        ],
        combinations=[],
    )
    model = typed(data)
    validate_typed(model, text)
    (valve,) = fold(model)[0].candidates
    assert ("behaviour:A:mcu_valve:1", never) in {
        (f.feature_id, f.concept) for f in valve.mcu.features
    }
    assert never in valve.source_support


def test_m2_a_link_inside_one_part_is_a_feature_in_the_words_that_ground_it():
    data = answer()
    data["candidates"][2]["mcu"]["features"].append(
        {"feature_id": "f_layer", "concept": "carbon layer"}
    )
    extra = combo(
        "comb_two",
        ["mcu_pump", "mcu_filter", "mcu_carbon"],
        ["A pump moves water through a filter.", "The filter holds a carbon layer."],
    )
    extra["combination"]["relationships"] = [
        {"subject": "mcu_filter", "relation": "holds", "object": "mcu_carbon"}
    ]
    data["combinations"].append(extra)
    model = typed(data)
    validate_decomposition(plain(model), TEXT)  # the v4 check grounds the link
    validate_typed(model, TEXT)
    two = fold(model)[0].combinations[1].combination
    concepts = {f.feature_id: f.concept for f in two.features}
    assert concepts["assembly:A:link:comb_two:1"] == "The filter holds a carbon layer."


def _reconciled(a: TypedDecomposition, b: TypedDecomposition):
    from novelty_harness.mcu.reference_models import ReconciliationPlanV1
    from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
    from novelty_harness.mcu.source_inventory import build_source_inventory
    from tests.fixtures.reference_batch import identity_reference_plan

    readings = [fold(m)[0] for m in (a, b)]
    cir = idea(WRAP_TEXT)
    inventory = build_source_inventory(cir, *readings)
    plan = identity_reference_plan(inventory)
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
    return construct_reconciliation(cir, inventory, ReconciliationPlanV1.model_validate(plan))


@pytest.mark.parametrize("differ", ["step", "behaviour"])
def test_behaviour_differences_reconcile_exactly_as_step_differences(differ):
    """Build thread condition (b): ids named by reading never collide, and a difference
    between the readings' behaviour features is handled as one in step features: both
    readings' features stand on the one whole-idea combination, nothing else moves."""
    sentence = "The purifier never runs dry."
    a = _shape("AS_ANSWERED", "INDEPENDENCE_FOCUSED")
    b = _shape("LIFTED", "RELATIONSHIP_FOCUSED")
    if differ == "step":
        b["combinations"][0]["operation"] = [{"quote": sentence, "involves": ["mcu_pump"]}]
        expect = "step:B:1"
    else:
        b["candidates"][0]["behaviours"] = [sentence]
        expect = "behaviour:B:mcu_pump:1"
    built = _reconciled(typed(a), typed(b))
    assert len(built.candidates) == 2
    (merged,) = built.combinations
    concepts = {f.feature_id: f.concept for f in merged.combination.features}
    assert concepts == {expect: sentence}
    assert sentence in merged.source_support


def test_f1_fold_features_of_two_readings_never_collide_in_reconciliation():
    """Review of the delta F1: two readings each merge a combination into the whole idea
    with a different statement; the assembly features are named by reading, so
    reference reconciliation's merge of the two whole-idea combinations holds both."""
    pump, filt = "A pump moves water through a filter.", "The filter holds a carbon layer."
    a = _shape("AS_ANSWERED", "INDEPENDENCE_FOCUSED")
    b = _shape("AS_ANSWERED", "RELATIONSHIP_FOCUSED")
    a["combinations"].append(combo("comb_2", ["mcu_pump", "mcu_filter"], [pump]))
    b["combinations"].append(combo("comb_2", ["mcu_pump", "mcu_filter"], [filt]))
    built = _reconciled(typed(a), typed(b))
    (merged,) = built.combinations
    concepts = {f.feature_id: f.concept for f in merged.combination.features}
    assert concepts["assembly:A:comb_2:statement"] == pump
    assert concepts["assembly:B:comb_2:statement"] == filt


def test_f4_a_link_end_is_never_merged_away():
    """Review of the delta F4: a sub-part's two features worded alike, joined by a link,
    stay two features (the model's own, and link ends); the link is kept as answered."""
    data = answer()
    sub = data["candidates"][2]
    sub["mcu"]["features"] = [
        {"feature_id": "f_a", "concept": "carbon layer"},
        {"feature_id": "f_b", "concept": "Carbon layer"},
    ]
    sub["mcu"]["relationships"] = [{"subject": "f_a", "relation": "holds", "object": "f_b"}]
    folded = fold(typed(data))[0]
    filt = next(c for c in folded.candidates if c.mcu.mcu_id == "mcu_filter")
    assert {"sub:mcu_carbon:f_a", "sub:mcu_carbon:f_b"} <= {f.feature_id for f in filt.mcu.features}
    assert [(r.subject, r.object) for r in filt.mcu.relationships] == [
        ("sub:mcu_carbon:f_a", "sub:mcu_carbon:f_b")
    ]


def test_an_operation_sentence_merged_into_a_statement_still_counts_as_a_step():
    """Confirmation minor: the whole idea's step count is taken before the same-words
    merge, so mark 3b and the reader still see the step."""
    data = answer()
    data["combinations"].append(combo("comb_again", list(BASE), [DRAW]))
    folded, rows, notes = fold_with_notes(typed(data))
    assert ("step:A:1", "assembly:A:comb_again:statement") in {
        (n.item_id, n.same_as) for n in notes if n.same_as
    }
    whole = next(r for r in rows if r.item_id == "comb_whole")
    assert (whole.steps, whole.behaviours) == (1, 1)
