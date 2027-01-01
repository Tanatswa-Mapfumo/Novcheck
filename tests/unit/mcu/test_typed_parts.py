"""ADR-130 (Proposed): typed parts. A candidate that only restates a constraint, claimed
benefit or context of the idea becomes an attribute of the parts it names, never judged
alone; a constraint is carried onto the combinations; anything else stays a part."""

import json

from novelty_harness.domain.idea import ClaimedAdvantage
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.typed_parts import WHOLE_IDEA, apply_typed_parts
from novelty_harness.reporting.background_notice import _typed
from tests.fixtures.phase1 import make_fixture
from tests.unit.mcu.test_structural_scope import combo, ids, part, reading

PUMP = "The pump fills the tank."
VALVE = "The valve drains the tank."
DRY = "It is used only in dry rooms."
SAVES = "It uses less water than a float valve."
ROOMS = "Shared washrooms waste water."


def _idea():
    base = make_fixture().idea
    return base.model_copy(
        update={
            "original_input": f"{PUMP} {VALVE} {DRY} {SAVES}",
            "constraints": (DRY,),
            "claimed_advantages": (ClaimedAdvantage(dimension="water", statement=SAVES),),
            "problem": base.problem.model_copy(update={"statement": ROOMS}),
        }
    )


def _plain(mcu_id, text, concepts=()):
    """A featureful candidate with no mechanism (as the run 15 readings gave)."""
    c = part(mcu_id, [text], concepts)
    c["mcu"]["mechanism"] = None
    c["mcu"]["label"] = mcu_id.removeprefix("mcu_").replace("_", " ")
    return c


def _with_mechanism(mcu_id, text, concepts=()):
    c = part(mcu_id, [text], concepts)
    c["mcu"]["mechanism"] = text
    c["mcu"]["label"] = mcu_id.removeprefix("mcu_").replace("_", " ")
    return c


PARTS = [
    _with_mechanism("mcu_pump", PUMP, ["pump"]),
    _with_mechanism("mcu_valve", VALVE, ["valve"]),
]
COMBO = combo("comb_tank", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"])


def _reading(extra, combos=(COMBO,), strategy="INDEPENDENCE_FOCUSED") -> MCUDecomposition:
    return reading(strategy, [*PARTS, *extra], list(combos))


def _b() -> MCUDecomposition:
    return _reading([], strategy="RELATIONSHIP_FOCUSED")


def test_a_constraint_becomes_an_attribute_carried_onto_the_combination() -> None:
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])])
    left, right, rows = apply_typed_parts(a, _b(), _idea())
    assert ids(left)[0] == ["mcu_pump", "mcu_valve"]
    (row,) = rows
    assert (row.reading, row.kind, row.item_id, row.framing_field) == (
        "A",
        "constraint",
        "mcu_dry",
        "constraints[0]",
    )
    assert row.attached_to == (WHOLE_IDEA,)
    assert row.carried_onto == ("comb_tank",)
    (k,) = left.combinations
    assert [f.concept for f in k.combination.features] == ["dry rooms"]
    assert k.combination.features[0].feature_id == "typed:A:mcu_dry:F1"
    assert right == _b()


def test_a_benefit_and_context_are_listed_not_checked() -> None:
    a = _reading(
        [_plain("mcu_saves", SAVES, ["water use"]), _plain("mcu_rooms", ROOMS, ["washrooms"])]
    )
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert ids(left)[0] == ["mcu_pump", "mcu_valve"]
    assert {(r.item_id, r.kind) for r in rows} == {
        ("mcu_saves", "benefit"),
        ("mcu_rooms", "context"),
    }
    assert all(r.carried_onto == () for r in rows)
    assert not left.combinations[0].combination.features


def test_a_constraint_naming_a_part_attaches_to_it_and_its_combinations() -> None:
    text = "The pump runs only in dry rooms."
    idea = _idea().model_copy(update={"constraints": (text,)})
    a = _reading([_plain("mcu_dry_pump", text, ["pump in dry rooms"])])
    _, _, (row,) = apply_typed_parts(a, _b(), idea)
    assert row.attached_to == ("mcu_pump",)
    assert row.carried_onto == ("comb_tank",)


def test_a_candidate_with_a_mechanism_stays_a_part() -> None:
    a = _reading([_with_mechanism("mcu_dry", DRY, ["dry rooms"])])
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_candidate_with_an_open_question_stays_a_part() -> None:
    c = _plain("mcu_dry", DRY, ["dry rooms"])
    c["unresolved_questions"] = ["Which rooms?"]
    a = _reading([c])
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_candidate_saying_more_than_the_framing_stays_a_part() -> None:
    a = _reading([_plain("mcu_dry", f"{DRY} A sensor checks the humidity.", ["dry rooms"])])
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_the_users_evidence_and_unknowns_are_never_typed() -> None:
    text = "A test at home cut water use by half."
    idea = _idea().model_copy(update={"user_supplied_evidence": (text,), "unknowns": (text,)})
    a = _reading([_plain("mcu_test", text, ["home test"])])
    left, _, rows = apply_typed_parts(a, _b(), idea)
    assert "mcu_test" in ids(left)[0] and rows == ()


def test_a_constraint_a_link_names_stays_a_part() -> None:
    linked = combo(
        "comb_tank",
        ["mcu_pump", "mcu_valve", "mcu_dry"],
        [f"{PUMP} {VALVE} {DRY}"],
        [("mcu_dry", "mcu_pump")],
    )
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])], combos=(linked,))
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_combination_never_falls_below_two_members() -> None:
    small = combo("comb_small", ["mcu_pump", "mcu_dry"], [f"{PUMP} {DRY}"])
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])], combos=(COMBO, small))
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_constraint_with_no_combination_to_carry_it_stays_a_part() -> None:
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])], combos=())
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_benefit_needs_no_combination() -> None:
    a = _reading([_plain("mcu_saves", SAVES, ["water use"])], combos=())
    left, _, (row,) = apply_typed_parts(a, _b(), _idea())
    assert ids(left)[0] == ["mcu_pump", "mcu_valve"]
    assert row.kind == "benefit"


def test_both_readings_are_typed_on_their_own() -> None:
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])])
    b = _reading(
        [_plain("mcu_b_dry", DRY, ["dry rooms"])],
        combos=(combo("comb_b", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"]),),
        strategy="RELATIONSHIP_FOCUSED",
    )
    _, right, rows = apply_typed_parts(a, b, _idea())
    assert [(r.reading, r.item_id) for r in rows] == [("A", "mcu_dry"), ("B", "mcu_b_dry")]
    assert ids(right)[0] == ["mcu_pump", "mcu_valve"]


def test_nothing_to_type_returns_the_same_readings() -> None:
    a, b = _reading([]), _b()
    left, right, rows = apply_typed_parts(a, b, _idea())
    assert left is a and right is b and rows == ()


def test_the_report_reads_the_records_and_refuses_a_malformed_one() -> None:
    a = _reading([_plain("mcu_dry", DRY, ["dry rooms"])])
    _, _, rows = apply_typed_parts(a, _b(), _idea())
    record = json.loads(json.dumps({"typed_attributes": [r.record() for r in rows]}))
    assert _typed(record) == (
        (
            "A",
            "constraint",
            "mcu_dry",
            "dry",
            "constraints[0]",
            (WHOLE_IDEA,),
            ("comb_tank",),
        ),
    )
    record["typed_attributes"][0]["kind"] = "feature"
    try:
        _typed(record)
    except ValueError:
        pass
    else:
        raise AssertionError("a malformed typed row was read")


def test_the_reader_lists_each_attribute_and_names_the_rule() -> None:
    from novelty_harness.reporting.background_notice import BackgroundNotice
    from novelty_harness.reporting.reader import _typed_lines

    assert _typed_lines(None) == []
    assert _typed_lines(BackgroundNotice(items=())) == []
    rows = (
        ("A", "constraint", "mcu_dry", "dry", "constraints[0]", (WHOLE_IDEA,), ("comb_tank",)),
        (
            "B",
            "benefit",
            "mcu_saves",
            "saves",
            "claimed_advantages[0].statement",
            ("mcu_pump",),
            (),
        ),
    )
    lines = _typed_lines(BackgroundNotice(items=(), typed=rows))
    text = "\n".join(lines)
    assert (
        "a constraint of your idea as a whole; checked as a condition of the device with "
        "combinations comb\\_tank (a component named only here was not judged as a part "
        "of its own)." in text
    )
    assert "a claimed benefit of parts mcu\\_pump; not checked against sources." in text
    unreadable = _typed_lines(BackgroundNotice(items=(), typed=(), typed_unreadable=True))
    assert unreadable[-1] == "- The record of these items could not be read."


def test_the_pipeline_refuses_typed_parts_without_the_structural_scope() -> None:
    import pytest

    from novelty_harness.intake.pipeline import UnderstandingComponents

    with pytest.raises(ValueError, match="typed parts need the structural scope"):
        UnderstandingComponents(
            object(),  # type: ignore[arg-type]
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            on_typed_attributes=lambda rows: None,
        )


def _linked(c, subject, obj):
    c["mcu"]["relationships"] = [{"subject": subject, "relation": "DRIVES", "object": obj}]
    return c


def test_a_candidate_another_part_links_to_stays_a_part() -> None:
    pump = _linked(_with_mechanism("mcu_pump", PUMP, ["pump"]), "mcu_pump", "mcu_dry")
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [pump, PARTS[1], _plain("mcu_dry", DRY, ["dry rooms"])],
        [COMBO],
    )
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_constraint_with_a_link_of_its_own_stays_a_part() -> None:
    dry = _linked(_plain("mcu_dry", DRY, ["dry rooms"]), "mcu_dry", "mcu_pump")
    left, _, rows = apply_typed_parts(_reading([dry]), _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_a_candidate_given_a_role_stays_a_part() -> None:
    for field, value in (
        ("purpose", "relieve pressure"),
        ("intended_effect", "less water"),
        ("object_or_target", "the tank"),
        ("types", ["component"]),
    ):
        c = _plain("mcu_dry", DRY, ["dry rooms"])
        c["mcu"][field] = value
        left, _, rows = apply_typed_parts(_reading([c]), _b(), _idea())
        assert "mcu_dry" in ids(left)[0] and rows == (), field


def test_a_constraint_with_no_features_stays_a_part() -> None:
    left, _, rows = apply_typed_parts(_reading([_plain("mcu_dry", DRY)]), _b(), _idea())
    assert "mcu_dry" in ids(left)[0] and rows == ()


def test_sentences_of_two_kinds_keep_it_a_part_in_either_order() -> None:
    for text in (f"{DRY} {SAVES}", f"{SAVES} {DRY}"):
        left, _, rows = apply_typed_parts(
            _reading([_plain("mcu_mixed", text, ["dry rooms"])]), _b(), _idea()
        )
        assert "mcu_mixed" in ids(left)[0] and rows == (), text


def test_a_combination_that_held_a_constraint_is_never_loosened() -> None:
    """Review round 2: a constraint naming a part of another combination was carried
    only there, so the combination that held it lost a member and gained nothing."""
    text = "The valve works only in dry rooms."
    idea = _idea().model_copy(update={"constraints": (text,)})
    extra = [
        _with_mechanism("mcu_heater", "The heater warms the tank.", ["heater"]),
        _with_mechanism("mcu_mixer", "The mixer stirs the tank.", ["mixer"]),
        _plain("mcu_dry", text, ["valve housing"]),
    ]
    x = combo("comb_x", ["mcu_pump", "mcu_heater", "mcu_dry"], [PUMP])
    y = combo("comb_y", ["mcu_valve", "mcu_mixer"], [VALVE])
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, *extra], [x, y])
    left, _, (row,) = apply_typed_parts(a, _b(), idea)
    assert set(row.carried_onto) == {"comb_x", "comb_y"}
    held = {k.combination.combination_id: k.combination for k in left.combinations}
    assert [f.concept for f in held["comb_x"].features] == ["valve housing"]


def test_a_benefit_inside_a_combination_stays_a_part() -> None:
    saves = _plain("mcu_saves", SAVES, ["water use"])
    x = combo("comb_x", ["mcu_pump", "mcu_valve", "mcu_saves"], [PUMP])
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, saves], [x])
    left, _, rows = apply_typed_parts(a, _b(), _idea())
    assert "mcu_saves" in ids(left)[0] and rows == ()
