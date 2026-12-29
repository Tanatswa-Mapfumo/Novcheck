"""ADR-133 (Proposed): core targets. A reading's combination made only of steps (its
operating sequence) folds into its one device combination; the steps become elements
whose features are checked there. Anything else stays as it was."""

import pytest

from novelty_harness.mcu.core_targets import apply_core_targets
from novelty_harness.reporting.background_notice import BackgroundNotice, _elements
from novelty_harness.reporting.reader import _element_lines
from tests.unit.mcu.test_structural_scope import combo, ids, part, reading

PUMP = "The pump fills the tank."
VALVE = "The valve drains the tank."
S1 = "First the pump runs until the float rises."
S2 = "Then the valve opens for one minute."
SEQ = f"{S1} {S2}"


def _step(mcu_id, text, concepts, label=None):
    c = part(mcu_id, [text], concepts)
    c["mcu"]["label"] = label or mcu_id.removeprefix("mcu_")
    return c


def _named(c, label):
    c["mcu"]["label"] = label
    return c


PARTS = [
    _named(part("mcu_pump", [PUMP], ["pump"]), "Pump"),
    _named(part("mcu_valve", [VALVE], ["valve"]), "Valve"),
]
# Steps tell what the device does, so they name its members (review round 3).
STEPS = [
    _step("mcu_s1", S1, ["run until float"], "Step 1 pump runs"),
    _step("mcu_s2", S2, ["open one minute"], "Step 2 valve opens"),
]
DEVICE = combo(
    "comb_device", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"], [("mcu_pump", "mcu_valve")]
)
SEQUENCE = combo("comb_steps", ["mcu_s1", "mcu_s2"], [SEQ])


def _b(parts=None, combos=None):
    return reading(
        "RELATIONSHIP_FOCUSED",
        parts if parts is not None else [*PARTS, *STEPS],
        combos if combos is not None else [DEVICE, SEQUENCE],
    )


def _a():
    return reading("INDEPENDENCE_FOCUSED", PARTS, [DEVICE])


def test_a_sequence_folds_into_the_device_and_nothing_is_dropped() -> None:
    a, b, rows = apply_core_targets(_a(), _b())
    assert ids(b) == (["mcu_pump", "mcu_valve"], [("comb_device", ("mcu_pump", "mcu_valve"))])
    (device,) = b.combinations
    assert [f.feature_id for f in device.combination.features] == [
        "seq:B:mcu_s1:F1",
        "seq:B:mcu_s2:F1",
    ]
    assert [f.concept for f in device.combination.features] == [
        "run until float",
        "open one minute",
    ]
    assert [(r.reading, r.item_id, r.sequence_id, r.device_id, r.features) for r in rows] == [
        ("B", "mcu_s1", "comb_steps", "comb_device", 1),
        ("B", "mcu_s2", "comb_steps", "comb_device", 1),
    ]
    assert a == _a()


def test_nothing_folded_returns_the_same_objects() -> None:
    a, b = _a(), _b(combos=[DEVICE])
    left, right, rows = apply_core_targets(a, b)
    assert left is a and right is b and rows == ()


def test_no_single_device_keeps_the_steps() -> None:
    other = combo("comb_other", ["mcu_pump", "mcu_valve"], [PUMP])
    for combos in ([SEQUENCE], [DEVICE, other, SEQUENCE]):
        _, b, rows = apply_core_targets(_a(), _b(combos=combos))
        assert "mcu_s1" in ids(b)[0] and rows == ()


def test_a_step_a_link_names_keeps_the_sequence() -> None:
    linked = combo("comb_steps", ["mcu_s1", "mcu_s2"], [SEQ], [("mcu_s1", "mcu_s2")])
    _, b, rows = apply_core_targets(_a(), _b(combos=[DEVICE, linked]))
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_a_step_quoting_outside_the_sequence_keeps_it() -> None:
    wide = _step("mcu_s1", PUMP, ["pump"])
    _, b, rows = apply_core_targets(_a(), _b(parts=[*PARTS, wide, STEPS[1]]))
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_a_step_with_an_open_question_keeps_the_sequence() -> None:
    asked = _step("mcu_s1", S1, ["run until float"])
    asked["unresolved_questions"] = ["How long?"]
    _, b, rows = apply_core_targets(_a(), _b(parts=[*PARTS, asked, STEPS[1]]))
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_a_sentence_the_other_reading_makes_a_part_keeps_the_steps() -> None:
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, part("mcu_float", [S1], ["float"])], [DEVICE])
    _, b, rows = apply_core_targets(a, _b())
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_both_readings_fold_their_own_sequences() -> None:
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, *STEPS], [DEVICE, SEQUENCE])
    left, right, rows = apply_core_targets(a, _b())
    assert ids(left)[0] == ids(right)[0] == ["mcu_pump", "mcu_valve"]
    assert {r.reading for r in rows} == {"A", "B"}


def test_the_report_lists_each_element_and_refuses_a_malformed_row() -> None:
    _, _, rows = apply_core_targets(_a(), _b())
    parsed = _elements({"core_elements": [r.record() for r in rows]})
    assert parsed[0] == ("B", "mcu_s1", "Step 1 pump runs", "comb_steps", "comb_device", 1)
    lines = _element_lines(BackgroundNotice(items=(), elements=parsed))
    assert any(r"mcu\_s1" in line and r"comb\_device" in line for line in lines)
    assert any("Steps kept as elements: 2" in line for line in lines)
    for bad in (
        {"core_elements": [{"reading": "C"}]},
        {},
        {"core_elements": [{**rows[0].record(), "features": True}]},
    ):
        with pytest.raises(ValueError):
            _elements(bad)


def test_the_pipeline_refuses_core_targets_without_the_structural_scope() -> None:
    from novelty_harness.intake.pipeline import UnderstandingComponents
    from novelty_harness.runtime.semantic.structured import SemanticRunner
    from tests.fixtures.phase2 import RecordedLLM

    with pytest.raises(ValueError, match="core targets need the structural scope"):
        UnderstandingComponents(
            SemanticRunner(RecordedLLM({})),
            reconciliation_profile="mcu-reference-plan-v1",
            part_scope=True,
            alignment_rule="call-confirmed-v1",
            on_core_elements=lambda rows: None,
        )


def test_a_sequence_folds_only_when_the_other_reading_folds_its_own() -> None:
    """Review F1: when the other reading keeps the same steps (it has two device-like
    combinations), this reading keeps them too, so the true pairs still meet."""
    other = combo("comb_other", ["mcu_pump", "mcu_valve"], [PUMP])
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, *STEPS], [DEVICE, SEQUENCE])
    b = _b(combos=[DEVICE, other, SEQUENCE])
    left, right, rows = apply_core_targets(a, b)
    assert rows == () and left is a and right is b


def test_steps_with_no_features_stay_parts() -> None:
    """Review F2: a step with nothing to carry would be judged nowhere."""
    bare = [_step("mcu_s1", S1, []), _step("mcu_s2", S2, ["open one minute"])]
    _, b, rows = apply_core_targets(_a(), _b(parts=[*PARTS, *bare]))
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_features_already_on_the_sequence_go_to_the_device() -> None:
    """Review F3: a feature carried onto the sequence (ADR-128 or ADR-130) is kept."""
    sequence = combo("comb_steps", ["mcu_s1", "mcu_s2"], [SEQ])
    sequence["combination"]["features"] = [{"feature_id": "typed:B:mcu_c:F1", "concept": "dry"}]
    _, b, _ = apply_core_targets(_a(), _b(combos=[DEVICE, sequence]))
    (device,) = b.combinations
    assert "typed:B:mcu_c:F1" in [f.feature_id for f in device.combination.features]


def test_components_never_fold_into_a_linked_step_combination() -> None:
    """Review round 2 (H1): with no link in the device and a link between the steps,
    the shape test alone would fold the components into the steps. The device must be
    what the other reading lists as parts, so nothing folds here."""
    bare_device = combo("comb_device", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"])
    linked_steps = combo("comb_steps", ["mcu_s1", "mcu_s2"], [SEQ], [("mcu_s1", "mcu_s2")])
    for a_parts in ([part("mcu_tank", ["The tank is steel."], ["tank"])], [*PARTS, *STEPS]):
        a = reading("INDEPENDENCE_FOCUSED", a_parts, [])
        _, b, rows = apply_core_targets(a, _b(combos=[bare_device, linked_steps]))
        assert set(ids(b)[0]) >= {"mcu_pump", "mcu_valve"} and rows == ()


def test_a_device_without_a_link_of_its_own_folds_nothing() -> None:
    bare_device = combo("comb_device", ["mcu_pump", "mcu_valve"], [f"{PUMP} {VALVE}"])
    _, b, rows = apply_core_targets(_a(), _b(combos=[bare_device, SEQUENCE]))
    assert "mcu_s1" in ids(b)[0] and rows == ()


def test_a_partial_overlap_with_a_part_of_the_other_reading_keeps_the_steps() -> None:
    """Review round 2: a partial overlap with a part of the other reading."""
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [*PARTS, part("mcu_float", ["The pump runs until the float"], ["float"])],
        [DEVICE],
    )
    _, b, rows = apply_core_targets(a, _b())
    assert "mcu_s1" in ids(b)[0] and rows == ()


# Review round 3: shape alone cannot tell steps from components.
BAT = "A battery is charged by the solar panel."
PANEL = "The panel sits on the lid."


def test_a_component_combination_the_other_reading_paraphrases_is_kept() -> None:
    power = [
        _step("mcu_bat", BAT, ["charged by panel"], "Battery"),
        _step("mcu_pan", PANEL, ["on lid"], "Solar panel"),
    ]
    b = _b(
        parts=[*PARTS, *power],
        combos=[DEVICE, combo("comb_power", ["mcu_bat", "mcu_pan"], [f"{BAT} {PANEL}"])],
    )
    a_bat = _named(part("mcu_a_bat", ["The battery powers the pump at night."], ["b"]), "Battery")
    a = reading("INDEPENDENCE_FOCUSED", [*PARTS, a_bat], [DEVICE])
    _, right, rows = apply_core_targets(a, b)
    assert "mcu_bat" in ids(right)[0] and rows == ()
    # Even when the other reading leaves the power parts out, steps that never name a
    # device member are not taken for steps.
    _, right, rows = apply_core_targets(_a(), b)
    assert "mcu_bat" in ids(right)[0] and rows == ()


def test_a_paraphrased_supply_among_the_steps_keeps_the_sequence() -> None:
    supply = _step("mcu_sup", "A power supply feeds the pump.", ["feeds"], "Power supply")
    text = f"{SEQ} A power supply feeds the pump."
    seq = combo("comb_steps", ["mcu_s1", "mcu_s2", "mcu_sup"], [text])
    b = _b(parts=[*PARTS, *STEPS, supply], combos=[DEVICE, seq])
    a_sup = _named(part("mcu_a_sup", ["The pump is fed from a 24 V supply."], ["v"]), "Supply")
    _, right, rows = apply_core_targets(
        reading("INDEPENDENCE_FOCUSED", [*PARTS, a_sup], [DEVICE]), b
    )
    assert "mcu_sup" in ids(right)[0] and rows == ()


def test_a_quote_differing_only_in_a_name_does_not_stand_for_a_device_member() -> None:
    a = reading(
        "INDEPENDENCE_FOCUSED",
        [
            _named(part("mcu_t", ["The pump opens the tank."], ["t"]), "Tank"),
            _named(part("mcu_p", [PUMP], ["p"]), "Pump"),
        ],
        [],
    )
    valve = _named(part("mcu_valve", ["The pump opens the valve."], ["valve"]), "Valve")
    _, right, rows = apply_core_targets(a, _b(parts=[PARTS[0], valve, *STEPS]))
    assert "mcu_s1" in ids(right)[0] and rows == ()


def test_one_whole_device_part_cannot_stand_for_every_member() -> None:
    whole = _named(part("mcu_sys", [f"{PUMP} {VALVE}"], ["s"]), "Tank system")
    a = reading("INDEPENDENCE_FOCUSED", [whole], [])
    _, right, rows = apply_core_targets(a, _b())
    assert "mcu_s1" in ids(right)[0] and rows == ()
